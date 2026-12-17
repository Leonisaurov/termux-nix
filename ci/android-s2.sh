#!/data/data/com.termux/files/usr/bin/bash
# M14: canarios S2 en AVD Android (Termux x86_64) — evidencia, sin verified-s2.
#
# Instala el bootstrap normal (android-full.sh --install-only) si falta y entra
# en shell de login. Después:
#   - pkg update;
#   - materializa canarios pequeños desde la cache firmada con
#     `nix build termux#hello termux#jq termux#patchelf` (si están);
#   - ejecuta classify-autonomy.py real sobre el store del AVD con catalog.tsv
#     (--arch x86_64) y guarda $HOME/android-s2-classify.json;
#   - intenta P1 parcial: adapta un canario ejecutable con scripts/s2-adapt.py
#     (patchelf del store + lib/ del cierre), verifica que el path original no
#     cambió, que el adaptado no referencia $PREFIX en RUNPATH/shebang, lo
#     ejecuta con `env -i` (solo HOME/TMPDIR temporales), comprueba que el
#     snapshot de $PREFIX no cambió y que GC conserva el adaptado si se pudo
#     crear un root Nix temporal.
# NO declara verified-s2: solo emite logs/JSON de evidencia.
#
# Se ejecuta como uid de Termux (run-as) con HOME/PREFIX de Termux.
# Variables: RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_* (para android-full.sh),
#   S2_CLASSIFY / S2_ADAPT (rutas de scripts), ANDROID_S2_EXTRA_ATTRS,
#   S2_KEEP_WORK=1 (conserva $HOME/android-s2-work).
# Presupuesto de timeouts (suma máxima por defecto <= 7200s):
#   pkg update 600 + builds 3x600 + classify 900 + closure 120 + adapt 600
#   + check 180 + classify-adapted 300 + exec 60 + gc-add 120
#   + print-roots 120 + gc 900 = 5700s.
# Salida: PASS/FAIL/SKIP, "RESULTADO: FAILS=N"; exit=FAILS.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
SELF_DIR=$(cd -- "$(dirname -- "$SELF")" && pwd)
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${S2_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta \$HOME/android-full.sh para instalar el bootstrap"
            echo "RESULTADO: FAILS=1"
            exit 1
        }
        if ! "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: instalación normal del bootstrap falló"
            echo "RESULTADO: FAILS=1"
            exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        S2_CLASSIFY="${S2_CLASSIFY:-}" S2_ADAPT="${S2_ADAPT:-}" \
        ANDROID_S2_EXTRA_ATTRS="${ANDROID_S2_EXTRA_ATTRS:-}" \
        S2_KEEP_WORK="${S2_KEEP_WORK:-0}" S2_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

work="$HOME/android-s2-work"
rm -rf "$work" 2>/dev/null || true
mkdir -p "$work"
cleanup() {
    if [ "${S2_KEEP_WORK:-0}" != 1 ]; then
        rm -rf "$work" 2>/dev/null || true
    fi
}
trap cleanup EXIT

echo "== M14 S2 en AVD: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"

resolve_script() { # name envval
    local name=$1 envval=$2 cand
    for cand in "$envval" "$SELF_DIR/../scripts/$name" "$SELF_DIR/$name" \
            "$HOME/scripts/$name" "$HOME/android-s2/$name" \
            "$HOME/android-s2-repo/scripts/$name" "$HOME/android-s2-repo/$name"; do
        [ -n "$cand" ] || continue
        if [ -f "$cand" ]; then
            printf '%s\n' "$cand"
            return 0
        fi
    done
    return 1
}

classify=$(resolve_script classify-autonomy.py "${S2_CLASSIFY:-}" || true)
adapt=$(resolve_script s2-adapt.py "${S2_ADAPT:-}" || true)
if [ -z "$classify" ] || [ -z "$adapt" ]; then
    bad "scripts S2 no disponibles (classify='${classify:-}', adapt='${adapt:-}')"
    finish
fi
ok "scripts S2: classify=$classify adapt=$adapt"

arch=$(uname -m)
store="${NIX_STORE_DIR:-$PREFIX/nix/store}"
[ -d "$store" ] || { bad "store inexistente: $store"; finish; }

if ! command -v nix >/dev/null 2>&1 && [ ! -x "$PREFIX/bin/nix" ]; then
    bad "nix no disponible en el prefijo"; finish
fi

echo "== pkg update"
if timeout 600 pkg update > "$HOME/android-s2-pkg-update.log" 2>&1; then
    ok "pkg update (snapshot/flake vigente)"
else
    bad "pkg update"
    tail -n 10 "$HOME/android-s2-pkg-update.log" || true
    finish
fi

flake=""
for cand in "$PREFIX/nix/etc/current/termux-flake" \
            "$PREFIX/nix/etc/termux-flake"; do
    if [ -f "$cand/flake.nix" ]; then flake=$cand; break; fi
done
if [ -z "$flake" ]; then
    bad "no se encontró el flake local del catálogo"
    finish
fi
ok "flake local: $flake"

catalog_tsv="$PREFIX/nix/etc/catalog.tsv"
if [ -s "$catalog_tsv" ]; then
    ok "catalog.tsv del bootstrap: $catalog_tsv"
else
    catalog_tsv="$work/catalog.tsv"
    if python3 - "$flake/catalog.json" "$catalog_tsv" <<'PY'
import json
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
pkgs = data.get("packages") or {}
lines = []
for name in sorted(pkgs):
    info = pkgs[name]
    if not isinstance(info, dict) or not info.get("outPath"):
        continue
    lines.append(f"{name}\t{info.get('version', '')}\t{info['outPath']}")
if not lines:
    raise SystemExit("catalog.json sin packages con outPath")
Path(sys.argv[2]).write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
    then
        ok "catalog.tsv generado desde catalog.json ($catalog_tsv)"
    else
        bad "no hay catalog.tsv ni se pudo generar desde catalog.json"
        finish
    fi
fi

attrs=(hello jq patchelf ripgrep)
for extra in ${ANDROID_S2_EXTRA_ATTRS:-}; do
    attrs+=("$extra")
done
declare -A built_attr_paths=()
for attr in "${attrs[@]}"; do
    log="$work/build-$attr.log"
    echo "== nix build termux#$attr"
    if timeout 600 nix build --no-link --print-out-paths "termux#$attr" \
            > "$log" 2>&1; then
        out=$(grep -E '/nix/store/[0-9a-z]{32}-' "$log" | tail -n 1 | tr -d '\r' || true)
        if [ -n "$out" ] && [ -d "$out" ]; then
            ok "nix build termux#$attr ($out)"
            built_attr_paths[$attr]=$out
        else
            bad "salida inesperada de nix build termux#$attr: $(tail -n 1 "$log")"
        fi
    else
        rc=$?
        bad "nix build termux#$attr (rc=$rc)"
        tail -n 10 "$log" || true
    fi
done

patchelf=""
if [ -n "${built_attr_paths[patchelf]:-}" ] \
        && [ -x "${built_attr_paths[patchelf]}/bin/patchelf" ]; then
    patchelf="${built_attr_paths[patchelf]}/bin/patchelf"
else
    for p in "$store"/*-termux-patchelf-*/bin/patchelf; do
        if [ -x "$p" ]; then patchelf=$p; break; fi
    done
fi
if [ -n "$patchelf" ]; then
    ok "patchelf disponible: $patchelf"
else
    skip "patchelf no disponible en el store; ELF con RUNPATH de prefijo fallará limpio"
fi

echo "== clasificación real del store AVD"
classify_json="$HOME/android-s2-classify.json"
rm -f "$classify_json"
if timeout 900 python3 "$classify" \
        --catalog-tsv "$catalog_tsv" --store-dir "$store" --arch "$arch" \
        --prefix "$PREFIX" --json --out "$classify_json" \
        > "$work/classify.stdout" 2> "$work/classify.err"; then
    if python3 - "$classify_json" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
if data.get("mode") != "catalog":
    sys.exit("modo inesperado")
if not isinstance(data.get("packages"), dict) or not data["packages"]:
    sys.exit("sin paquetes clasificados")
if data.get("summary", {}).get("classified", 0) <= 0:
    sys.exit("summary.classified <= 0")
print("clases:", json.dumps(data["summary"].get("by_class", {}), sort_keys=True))
PY
    then
        ok "clasificación real del store AVD (evidencia $classify_json)"
    else
        bad "classify-autonomy.py emitió JSON inválido/sin paquetes"
        tail -n 10 "$work/classify.err" || true
    fi
else
    rc=$?
    bad "classify-autonomy.py falló (rc=$rc)"
    tail -n 10 "$work/classify.err" || true
fi

# ---------------------------------------------------------------------------
# P1 parcial con un canario adaptado
# ---------------------------------------------------------------------------
store_path_of_attr() { # name -> path físico si existe en el store
    local name=$1 sp base
    sp=$(awk -F'\t' -v n="$name" '$1==n {print $3; exit}' "$catalog_tsv" 2>/dev/null || true)
    if [ -n "$sp" ]; then
        base=${sp##*/}
        if [ -d "$store/$base" ]; then
            printf '%s\n' "$store/$base"
            return 0
        fi
    fi
    if [ -n "${built_attr_paths[$name]:-}" ] && [ -d "${built_attr_paths[$name]}" ]; then
        printf '%s\n' "${built_attr_paths[$name]}"
        return 0
    fi
    return 1
}

set_exec_spec() { # name root -> EXEC_REL / EXEC_ARGS / EXEC_EXPECT
    local name=$1 root=$2
    EXEC_REL=""
    EXEC_ARGS=()
    EXEC_EXPECT=""
    case "$name" in
        hello) EXEC_REL="bin/hello"; EXEC_EXPECT="Hello, world!" ;;
        jq) EXEC_REL="bin/jq"; EXEC_ARGS=(--version); EXEC_EXPECT="jq-" ;;
        ripgrep)
            if [ -e "$root/bin/rg" ] || [ -L "$root/bin/rg" ]; then
                EXEC_REL="bin/rg"
            elif [ -e "$root/bin/ripgrep" ] || [ -L "$root/bin/ripgrep" ]; then
                EXEC_REL="bin/ripgrep"
            else
                return 1
            fi
            EXEC_ARGS=(--version); EXEC_EXPECT="ripgrep" ;;
        nano) EXEC_REL="bin/nano"; EXEC_ARGS=(--version); EXEC_EXPECT="GNU nano" ;;
        curl) EXEC_REL="bin/curl"; EXEC_ARGS=(--version); EXEC_EXPECT="curl" ;;
        git) EXEC_REL="bin/git"; EXEC_ARGS=(--version); EXEC_EXPECT="git version" ;;
        neovim) EXEC_REL="bin/nvim"; EXEC_ARGS=(--version); EXEC_EXPECT="NVIM" ;;
        python) EXEC_REL="bin/python3"; EXEC_ARGS=(--version); EXEC_EXPECT="Python" ;;
        openssl) EXEC_REL="bin/openssl"; EXEC_ARGS=(version); EXEC_EXPECT="OpenSSL" ;;
        bash) EXEC_REL="bin/bash"; EXEC_ARGS=(--version); EXEC_EXPECT="GNU bash" ;;
        coreutils) EXEC_REL="bin/true"; EXEC_ARGS=(); EXEC_EXPECT="" ;;
        *) return 1 ;;
    esac
    return 0
}

root=""
canary=""
# Preferir canarios que el clasificador real acaba de marcar como adaptables
# o autónomos. El fail-closed de symlinks puede marcar rebuild-required a
# binarios con symlinks colgantes de docs (p.ej. hello); no se fuerza su
# adaptación.
preferred=()
if [ -s "$classify_json" ]; then
    while IFS= read -r cname; do
        [ -n "$cname" ] && preferred+=("$cname")
    done < <(python3 - "$classify_json" <<'PYS2'
import json
import sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    raise SystemExit(0)
rank = {"path-adaptable": 0, "autonomous": 1, "wrapper": 2}
items = []
for name, info in (data.get("packages") or {}).items():
    if isinstance(info, dict) and info.get("class") in rank:
        items.append((rank[info["class"]], name))
items.sort()
for _r, name in items:
    print(name)
PYS2
)
fi
candidates=("${preferred[@]}" hello jq ripgrep nano curl git neovim python openssl bash coreutils)
for cand in "${candidates[@]}"; do
    cand_root=$(store_path_of_attr "$cand" || true)
    [ -n "$cand_root" ] || continue
    set_exec_spec "$cand" "$cand_root" || continue
    if [ -e "$cand_root/$EXEC_REL" ] || [ -L "$cand_root/$EXEC_REL" ]; then
        root=$cand_root
        canary=$cand
        break
    fi
done
if [ -z "$root" ]; then
    skip "P1 parcial: ningún canario ejecutable materializado en el store"
    finish
fi
ok "P1 canario seleccionado: $canary ($root, exec=$EXEC_REL)"

cat > "$work/manifest.py" <<'PY'
import hashlib
import os
import stat
import sys
from pathlib import Path

root = Path(sys.argv[1])
h = hashlib.sha256()


def walk(dirpath: Path, relbase: str) -> None:
    for entry in sorted(os.scandir(dirpath), key=lambda e: e.name):
        rel = f"{relbase}/{entry.name}" if relbase else entry.name
        st = entry.stat(follow_symlinks=False)
        mode = stat.S_IMODE(st.st_mode)
        if stat.S_ISLNK(st.st_mode):
            target = os.readlink(entry.path)
            h.update(f"L\0{rel}\0{mode:o}\0{target}\0".encode("utf-8", "surrogateescape"))
        elif stat.S_ISDIR(st.st_mode):
            h.update(f"D\0{rel}\0{mode:o}\0".encode())
            walk(Path(entry.path), rel)
        elif stat.S_ISREG(st.st_mode):
            d = hashlib.sha256()
            with open(entry.path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    d.update(chunk)
            h.update(f"F\0{rel}\0{mode:o}\0{d.hexdigest()}\0".encode())
        else:
            h.update(f"O\0{rel}\0{mode:o}\0{stat.S_IFMT(st.st_mode):o}\0".encode())


walk(root, "")
print(h.hexdigest())
PY

snapshot_prefix() { # out-file
    local out=$1 d f
    {
        echo "prefix=$PREFIX"
        for d in "$PREFIX" "$PREFIX/bin" "$PREFIX/lib" "$PREFIX/etc" \
                "$PREFIX/etc/profile.d" "$PREFIX/nix/var/nix/profiles"; do
            if [ -e "$d" ] || [ -L "$d" ]; then
                stat -c '%n|%F|%a|%u|%g|%s|%Y' "$d" 2>/dev/null || true
            else
                echo "missing|$d"
            fi
        done
        for f in "$PREFIX/bin/bash" "$PREFIX/bin/nix" "$PREFIX/bin/pkg" \
                "$PREFIX/etc/profile.d/zz-termux-nix.sh" \
                "$PREFIX/nix/var/nix/profiles/default"; do
            if [ -L "$f" ]; then
                printf 'link|%s|%s\n' "$f" "$(readlink "$f" 2>/dev/null || true)"
            elif [ -f "$f" ]; then
                printf 'file|%s|%s\n' "$f" "$(sha256sum "$f" 2>/dev/null | awk '{print $1}')"
            else
                printf 'missing|%s\n' "$f"
            fi
        done
        if [ -d "$PREFIX/bin" ]; then
            printf 'binlist|%s\n' "$(ls -1A "$PREFIX/bin" 2>/dev/null | sha256sum | awk '{print $1}')"
        fi
    } > "$out"
    LC_ALL=C sort -o "$out" "$out"
}

manifest_before=$(timeout 60 python3 "$work/manifest.py" "$root" 2> "$work/manifest.err" || true)
if [ -z "$manifest_before" ]; then
    bad "no se pudo calcular el manifiesto del path origen"
    tail -n 5 "$work/manifest.err" || true
    finish
fi
ok "manifiesto origen antes: $manifest_before"
snapshot_prefix "$work/prefix-before.txt"

echo "== cierre de librerías del canario"
declare -a closure_libs=()
declare -A seen_libs=()
paths_out="$work/closure.txt"
if timeout 120 nix path-info -R "$root" > "$paths_out" 2> "$work/closure.err"; then
    :
elif timeout 120 nix-store -qR "$root" > "$paths_out" 2>> "$work/closure.err"; then
    :
else
    skip "cierre no calculable con nix path-info -R / nix-store -qR"
    : > "$paths_out"
fi
while IFS= read -r p; do
    [ -n "$p" ] || continue
    [ -d "$p/lib" ] || continue
    [ "$p" = "$root" ] && continue
    lib="$p/lib"
    if [ -z "${seen_libs[$lib]:-}" ]; then
        seen_libs[$lib]=1
        closure_libs+=("$lib")
    fi
done < "$paths_out"
ok "cierre de librerías: ${#closure_libs[@]} directorio(s) lib/"

echo "== s2-adapt del canario $canary"
adapt_args=(--root "$root" --prefix "$PREFIX" --store-dir "$store" \
    --out "$HOME/android-s2-adapt.json")
nix_store_bin=$(command -v nix-store 2>/dev/null || true)
[ -n "$nix_store_bin" ] && adapt_args+=(--nix-store "$nix_store_bin")
[ -n "$patchelf" ] && adapt_args+=(--patchelf "$patchelf")
for lib in "${closure_libs[@]}"; do
    adapt_args+=(--closure-lib "$lib")
done
new_path=""
if timeout 600 python3 "$adapt" "${adapt_args[@]}" \
        > "$work/adapt.stdout" 2> "$work/adapt.log"; then
    new_path=$(tail -n 1 "$work/adapt.stdout" | tr -d '\r')
    if [ -n "$new_path" ] && [ -d "$new_path" ]; then
        ok "s2-adapt: nuevo store path $new_path (evidencia $HOME/android-s2-adapt.json)"
    else
        bad "s2-adapt no devolvió un store path válido"
        new_path=""
    fi
else
    rc=$?
    bad "s2-adapt falló (rc=$rc)"
    tail -n 20 "$work/adapt.log" || true
fi

manifest_after=$(timeout 60 python3 "$work/manifest.py" "$root" 2> "$work/manifest-after.err" || true)
if [ -n "$manifest_after" ] && [ "$manifest_before" = "$manifest_after" ]; then
    ok "path original del canario sin cambios ($manifest_after)"
else
    bad "path original del canario CAMBIÓ (antes=$manifest_before después=${manifest_after:-vacío})"
fi

if [ -z "$new_path" ]; then
    skip "P1: ejecución/verificación omitida porque la adaptación no produjo path"
    finish
fi

echo "== comprobación RUNPATH/shebang sin \$PREFIX en adaptado"
check_log="$work/check-s2.log"
if timeout 180 python3 - "$classify" "$new_path" "$PREFIX" "$patchelf" \
        > "$work/check-s2.json" 2> "$check_log" <<'PY'
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

classifier_path, root_s, prefix, patchelf = sys.argv[1:5]
prefix = prefix.rstrip("/")
store_prefix = prefix + "/nix/store"


def mutable_prefix(value: str) -> bool:
    """$PREFIX mutable (no una ruta del store Nix, que es válida)."""
    if value.startswith("/nix/store/") or value.startswith(store_prefix + "/"):
        return False
    return value == prefix or value.startswith(prefix + "/")


spec = importlib.util.spec_from_file_location("classify_autonomy", classifier_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
root = Path(root_s)
violations = []
elf_count = 0
script_count = 0
patchelf_checked = 0
for dirpath, dirnames, filenames in os.walk(root):
    dirnames.sort()
    filenames.sort()
    for name in filenames:
        p = Path(dirpath) / name
        if p.is_symlink():
            continue
        rel = str(p.relative_to(root))
        try:
            data = p.read_bytes()
        except OSError as exc:
            violations.append(f"{rel}: ilegible {exc}")
            continue
        if data.startswith(b"\x7fELF"):
            elf_count += 1
            info = mod.parse_elf(data)
            entries = []
            for tag in ("rpath", "runpath"):
                for value in info.get(tag) or []:
                    entries.extend(e.strip() for e in value.split(":") if e.strip())
            if patchelf:
                try:
                    proc = subprocess.run(
                        [patchelf, "--print-rpath", str(p)],
                        capture_output=True, text=True, timeout=30)
                    if proc.returncode == 0:
                        patchelf_checked += 1
                        printed = [e.strip() for e in proc.stdout.strip().split(":") if e.strip()]
                        if printed:
                            entries = printed
                except Exception:
                    pass
            for entry in entries:
                if mutable_prefix(entry):
                    violations.append(f"{rel}: RPATH/RUNPATH con prefijo: {entry}")
        elif b"\x00" not in data and data.startswith(b"#!"):
            script_count += 1
            first = data.split(b"\n", 1)[0].decode("utf-8", "replace")
            rest = first[2:].strip()
            interp = rest.split()[0] if rest else ""
            if mutable_prefix(interp):
                violations.append(f"{rel}: shebang con prefijo: {interp}")
print(json.dumps({
    "root": str(root),
    "elf": elf_count,
    "scripts": script_count,
    "patchelf_checked": patchelf_checked,
    "violations": violations,
    "ok": not violations,
}, sort_keys=True))
PY
then
    if python3 - "$work/check-s2.json" <<'PY'
import json
import sys

d = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"check: elf={d.get('elf')} scripts={d.get('scripts')} "
      f"patchelf_checked={d.get('patchelf_checked')} "
      f"violations={len(d.get('violations', []))}")
sys.exit(0 if d.get("ok") else 1)
PY
    then
        ok "adaptado sin RUNPATH/shebang con \$PREFIX"
    else
        bad "adaptado conserva RUNPATH/shebang con \$PREFIX"
        head -c 500 "$work/check-s2.json" 2>/dev/null || true
        echo
    fi
else
    rc=$?
    bad "comprobación de RUNPATH/shebang falló (rc=$rc)"
    tail -n 10 "$check_log" || true
fi

if timeout 300 python3 "$classify" --root "$new_path" --prefix "$PREFIX" \
        --json --out "$HOME/android-s2-adapted-classify.json" \
        > "$work/adapted-classify.stdout" 2> "$work/adapted-classify.err"; then
    acls=$(python3 - "$HOME/android-s2-adapted-classify.json" <<'PY'
import json
import sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    print(d["results"][0]["class"])
except Exception:
    print("?")
PY
    )
    ok "clasificación estática del adaptado: $acls (evidencia $HOME/android-s2-adapted-classify.json)"
else
    skip "clasificación estática del adaptado no disponible"
fi

echo "== ejecución aislada con env -i (solo HOME/TMPDIR temporales)"
run_home="$work/p1-home"
run_tmp="$work/p1-tmp"
mkdir -p "$run_home" "$run_tmp"
env_out="$work/run.out"
env_rc=0
timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
    "$new_path/$EXEC_REL" "${EXEC_ARGS[@]}" > "$env_out" 2>&1 || env_rc=$?
if [ "$env_rc" -eq 0 ] && { [ -z "$EXEC_EXPECT" ] || grep -qF -- "$EXEC_EXPECT" "$env_out"; }; then
    ok "P1 ejecución aislada env -i de $canary ($new_path/$EXEC_REL)"
else
    bad "P1 ejecución aislada env -i de $canary (rc=$env_rc, esperado '$EXEC_EXPECT')"
    tail -n 10 "$env_out" || true
fi

snapshot_prefix "$work/prefix-after.txt"
if cmp -s "$work/prefix-before.txt" "$work/prefix-after.txt"; then
    ok "snapshot de \$PREFIX sin cambios antes/después"
else
    bad "snapshot de \$PREFIX cambió"
    diff -u "$work/prefix-before.txt" "$work/prefix-after.txt" 2>/dev/null | head -n 20 || true
fi

echo "== GC conserva el adaptado con root temporal"
gc_link="$HOME/android-s2-p1-gcroot"
rm -f "$gc_link"
gc_add_log="$work/gc-add.log"
if timeout 120 nix-store --add-root "$gc_link" --realise "$new_path" \
        > "$gc_add_log" 2>&1; then
    ok "root Nix temporal creado: $gc_link"
    resolved_link=$(readlink -f "$gc_link" 2>/dev/null || true)
    if [ "$resolved_link" = "$new_path" ]; then
        ok "root apunta al adaptado"
    else
        skip "root no apunta exactamente al adaptado (got '${resolved_link:-vacío}')"
    fi
    if timeout 120 nix-store --gc --print-roots > "$work/gc-roots.txt" 2> "$work/gc-roots.err" \
            && grep -qF -- "$new_path" "$work/gc-roots.txt"; then
        ok "nix-store --gc --print-roots incluye el adaptado"
    else
        skip "no se pudo verificar --print-roots del adaptado"
    fi
    if timeout 900 nix store gc > "$work/gc.log" 2>&1; then
        if [ -x "$new_path/$EXEC_REL" ]; then
            ok "GC conserva el adaptado con root"
        else
            bad "GC borró el adaptado pese al root"
        fi
    else
        rc=$?
        skip "nix store gc falló o agotó timeout (rc=$rc)"
        tail -n 5 "$work/gc.log" || true
    fi
else
    rc=$?
    skip "no se pudo crear root Nix con nix-store --add-root (rc=$rc); GC no verificado: $(tail -n 1 "$gc_add_log" 2>/dev/null || true)"
fi

finish
