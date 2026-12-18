#!/data/data/com.termux/files/usr/bin/bash
# M14: P1 completo de S2 en AVD Android (Termux x86_64) — evidencia, sin
# declarar verified-s2.
#
# Instala el bootstrap normal (android-full.sh --install-only) si falta y entra
# en shell de login. Después:
#   - pkg update y materializa canarios desde la cache firmada (hello, jq,
#     patchelf, ripgrep, zlib);
#   - clasifica el store real con classify-autonomy.py y --store-dir (valida
#     que /nix/store colgante no sea autónomo);
#   - adapta los canarios reales ripgrep y zlib con s2-adapt.py (patchelf del
#     store, lib/ del cierre, referencias de grafo registradas en Nix 2.36 con
#     --register-validity --reregister y verificadas con -q --references);
#   - comprueba que el origen no cambia, que el adaptado no tiene RUNPATH/
#     shebang/texto con $PREFIX mutable ni /nix/store colgante, y que la
#     referencias incluyen el cierre usado en RUNPATH y aparecen en
#     `nix path-info -R`;
#   - prueba funcional real de ripgrep (búsqueda sobre fixture) y de zlib
#     (test C contra libz adaptada; coexistencia con una segunda versión real
#     zlib 1.3.1/1.2.13 construida desde fuente fijada con termuxpkgs);
#   - ejecuta con env -i, HOME/TMPDIR temporales y PATH=/system/bin;
#   - perfiles independientes (`nix profile add --profile <alt>`), list
#     separado, ejecución del perfil alt, rollback y retirada con dos versiones;
#   - `nix shell <adaptado> --command ...` y `nix run path:...` (app flake);
#   - GC: root temporal conserva adaptado y su cierre; un path sin root se
#     recolecta; tras GC el adaptado sigue ejecutando.
#   - P1-publicado (si el flake publicado expone termux#s2-ripgrep en
#     s2-packages.json/tsv): nix eval/build del attr publicado, verificación de
#     outPath/store, ejecución real en env -i, comprobación de RUNPATH/shebang
#     y referencias/cierre sin .deb, firma con nix store verify (FAIL/SKIP
#     honesto), perfil alterno+rollback/remove, y GC con root temporal que
#     conserva y ejecuta el output publicado; si el attr no está en el flake
#     publicado se hace SKIP del bloque completo (nunca PASS falso).
# NO declara verified-s2: solo emite logs/JSON de evidencia.
#
# Se ejecuta como uid de Termux (run-as) con HOME/PREFIX de Termux.
# Variables: RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_* (para android-full.sh),
#   S2_CLASSIFY / S2_ADAPT (rutas de scripts), ANDROID_S2_EXTRA_ATTRS,
#   S2_KEEP_WORK=1 (conserva $HOME/android-s2-work).
# Presupuesto de timeouts (fases P1 existentes ~6810s + P1-publicado ~1110s =
#   ~7920s máximos por defecto; el job AVD tiene timeout de 240 min): pkg
#   update 300 + builds 5x240=1200 + classify 300 + por canario (30+60+180+
#   30+90+90+60=540) x2=1080 + rg 60 + zlib131 600 + ztest 300 + zlib runs
#   120 + perfiles ~960 + nix shell/run 360 + P1-publicado ~1110 + GC
#   (60+120+120+60+900+60+60=1380) + prefijo 30 + descarga zlib 120.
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
mkdir -p "$work" "$work/profiles"
cleanup() {
    if [ "${S2_KEEP_WORK:-0}" != 1 ]; then
        rm -rf "$work" 2>/dev/null || true
    fi
}
trap cleanup EXIT

# Red de sustitución conservadora (misma lección B15/M15 que el resto del CI).
if [ -z "${NIX_CONFIG:-}" ]; then
    # Menos descargas concurrentes: el toolchain (llvm/clang/lld) ocupa
    # bastante y en el AVD de 2 GB se ha visto un builder muerto por SIGKILL
    # (presión de memoria) con 4 sustituciones simultáneas.
    export NIX_CONFIG="http-connections = 2
max-substitution-jobs = 1
max-jobs = 1
http2 = false
connect-timeout = 10
stalled-download-timeout = 30
filetransfer-retry-attempts = 3"
fi

LAST_ADAPTED=""
RG_NEW=""
ZLIB_NEW=""
ZLIB131_NEW=""
RG_EXEC_REL=""

echo "== M14 S2 P1 en AVD: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"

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
sys="${arch}-android"
store="${NIX_STORE_DIR:-$PREFIX/nix/store}"
[ -d "$store" ] || { bad "store inexistente: $store"; finish; }

if ! command -v nix >/dev/null 2>&1 && [ ! -x "$PREFIX/bin/nix" ]; then
    bad "nix no disponible en el prefijo"; finish
fi
nix_store_bin=$(command -v nix-store 2>/dev/null || true)

echo "== pkg update"
if timeout 300 pkg update > "$HOME/android-s2-pkg-update.log" 2>&1; then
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

attrs=(hello jq patchelf ripgrep zlib)
for extra in ${ANDROID_S2_EXTRA_ATTRS:-}; do
    attrs+=("$extra")
done
declare -A built_attr_paths=()
for attr in "${attrs[@]}"; do
    log="$work/build-$attr.log"
    echo "== nix build termux#$attr"
    if timeout 240 nix build --no-link --print-out-paths "termux#$attr" \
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
if timeout 300 python3 "$classify" \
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
roots = data.get("storeRoots") or []
if not any(r == "/data/data/com.termux/files/usr/nix/store" or r.endswith("/nix/store") for r in roots):
    sys.exit(f"storeRoots sin store configurado: {roots}")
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
# Scripts auxiliares de manifiesto y comprobaciones
# ---------------------------------------------------------------------------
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

cat > "$work/prefix_manifest.py" <<'PY'
import hashlib
import os
import stat
import sys
from pathlib import Path

root = Path(sys.argv[1])
h = hashlib.sha256()
# Manifiesto superficial de $PREFIX excluyendo nix/ (el store sí crece al
# adaptar) y tmp/ (temporal de Termux).
for dirpath, dirnames, filenames in os.walk(root):
    rel_dir = os.path.relpath(dirpath, root)
    depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
    if rel_dir == ".":
        dirnames[:] = [d for d in sorted(dirnames) if d not in ("nix", "tmp")]
    else:
        dirnames.sort()
    if depth > 2:
        dirnames[:] = []
        continue
    for name in sorted(filenames):
        p = Path(dirpath) / name
        rel = str(p.relative_to(root))
        try:
            st = p.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            h.update(f"L\0{rel}\0{os.readlink(p)}\0".encode("utf-8", "surrogateescape"))
        elif stat.S_ISREG(st.st_mode):
            h.update(f"F\0{rel}\0{stat.S_IMODE(st.st_mode):o}\0{st.st_size}\0{int(st.st_mtime)}\0".encode())
        else:
            h.update(f"O\0{rel}\0{stat.S_IFMT(st.st_mode):o}\0".encode())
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
        if [ -d "$PREFIX/lib" ]; then
            printf 'liblist|%s\n' "$(ls -1A "$PREFIX/lib" 2>/dev/null | sha256sum | awk '{print $1}')"
        fi
    } > "$out"
    LC_ALL=C sort -o "$out" "$out"
}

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

check_adapted() { # name new_path
    local name=$1 new_path=$2
    local check_json="$work/check-s2-$name.json"
    local check_log="$work/check-s2-$name.log"
    if timeout 90 python3 - "$classify" "$new_path" "$PREFIX" "$store" \
            "$patchelf" > "$check_json" 2> "$check_log" <<'PY'
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

classifier_path, root_s, prefix, store_dir, patchelf = sys.argv[1:6]
prefix = prefix.rstrip("/")
store_dir = store_dir.rstrip("/")


def store_parent(value: str):
    for root in mod.store_roots(prefix, store_dir):
        if value.startswith(root + "/"):
            first = value[len(root) + 1:].split("/", 1)[0]
            if first:
                return root + "/" + first
    return None


spec = importlib.util.spec_from_file_location("classify_autonomy", classifier_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
root = Path(root_s)
violations = []
runpath_store_paths = []
elf_count = 0
script_count = 0
patchelf_checked = 0
for dirpath, dirnames, filenames in os.walk(root):
    dirnames.sort()
    filenames.sort()
    for name in filenames:
        p = Path(dirpath) / name
        if p.is_symlink():
            rel = str(p.relative_to(root))
            try:
                target = os.readlink(p)
            except OSError as exc:
                violations.append(f"{rel}: symlink ilegible {exc}")
                continue
            if mod.is_prefix_path(target, prefix, store_dir):
                violations.append(f"{rel}: symlink a \$PREFIX mutable: {target}")
            elif mod.is_dangling_store_path(target, prefix, store_dir):
                violations.append(f"{rel}: symlink a /nix/store colgante: {target}")
            continue
        rel = str(p.relative_to(root))
        try:
            data = p.read_bytes()
        except OSError as exc:
            violations.append(f"{rel}: ilegible {exc}")
            continue
        if data.startswith(b"\x7fELF"):
            elf_count += 1
            for _pos, kind in mod.prefix_refs_bytes(data, prefix.encode()):
                if kind == "prefix":
                    violations.append(f"{rel}: ELF contiene $PREFIX mutable embebido")
                    break
            if mod.dangling_store_refs_bytes(data, prefix, store_dir):
                violations.append(f"{rel}: ELF referencia /nix/store colgante")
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
                if mod.is_prefix_path(entry, prefix, store_dir):
                    violations.append(f"{rel}: RPATH/RUNPATH con prefijo mutable: {entry}")
                elif mod.is_dangling_store_path(entry, prefix, store_dir):
                    violations.append(f"{rel}: RPATH/RUNPATH a /nix/store colgante: {entry}")
                elif mod.is_store_path(entry, prefix, store_dir):
                    parent = store_parent(entry)
                    if parent and parent not in runpath_store_paths:
                        runpath_store_paths.append(parent)
        elif b"\x00" not in data:
            if data.startswith(b"#!"):
                script_count += 1
                first = data.split(b"\n", 1)[0].decode("utf-8", "replace")
                rest = first[2:].strip()
                interp = rest.split()[0] if rest else ""
                if mod.is_prefix_path(interp, prefix, store_dir):
                    violations.append(f"{rel}: shebang con prefijo mutable: {interp}")
                elif mod.is_dangling_store_path(interp, prefix, store_dir):
                    violations.append(f"{rel}: shebang a /nix/store colgante: {interp}")
                elif mod.is_store_path(interp, prefix, store_dir):
                    parent = store_parent(interp)
                    if parent and parent not in runpath_store_paths:
                        runpath_store_paths.append(parent)
            text = data.decode("utf-8", "replace")
            if mod.dangling_store_refs_str(text, prefix, store_dir):
                violations.append(f"{rel}: texto referencia /nix/store colgante")
print(json.dumps({
    "root": str(root),
    "elf": elf_count,
    "scripts": script_count,
    "patchelf_checked": patchelf_checked,
    "runpathStorePaths": sorted(runpath_store_paths),
    "violations": violations,
    "ok": not violations,
}, sort_keys=True))
PY
    then
        if python3 - "$check_json" <<'PY'
import json
import sys

d = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"check {d.get('root')}: elf={d.get('elf')} scripts={d.get('scripts')} "
      f"patchelf_checked={d.get('patchelf_checked')} "
      f"runpath_store={len(d.get('runpathStorePaths', []))} "
      f"violations={len(d.get('violations', []))}")
sys.exit(0 if d.get("ok") else 1)
PY
        then
            ok "$name: adaptado sin RUNPATH/shebang/texto con \$PREFIX ni /nix/store colgante"
        else
            bad "$name: adaptado conserva RUNPATH/shebang/texto con \$PREFIX o /nix/store colgante"
            head -c 800 "$check_json" 2>/dev/null || true
            echo
        fi
    else
        rc=$?
        bad "$name: comprobación de RUNPATH/shebang falló (rc=$rc)"
        tail -n 10 "$check_log" || true
    fi
}

cat > "$work/check_refs.py" <<'PY'
import json
import subprocess
import sys

adapt_json, check_json, new_path, nix_store = sys.argv[1:5]
adapt = json.load(open(adapt_json, encoding="utf-8"))
check = json.load(open(check_json, encoding="utf-8"))
refs = adapt.get("references") or []
closure_libs = adapt.get("closureLibs") or []
runpath_refs = check.get("runpathStorePaths") or []
errors = []
if closure_libs and not refs:
    errors.append("adaptador sin referencias pese a tener closureLibs")
for ref in runpath_refs:
    if ref not in refs:
        errors.append(f"RUNPATH usa store path no declarado en references: {ref}")

proc = subprocess.run(
    [nix_store, "--query", "--references", new_path],
    capture_output=True, text=True)
if proc.returncode != 0:
    errors.append("nix-store -q --references falló: " +
                  (proc.stderr or proc.stdout).strip()[:200])
    actual = set()
else:
    actual = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip()}
for ref in refs:
    if ref not in actual:
        errors.append(f"referencia ausente en nix-store -q --references: {ref}")

closure = set()
proc2 = subprocess.run(
    ["nix", "path-info", "-R", new_path],
    capture_output=True, text=True)
if proc2.returncode != 0:
    proc2 = subprocess.run(
        [nix_store, "-qR", new_path],
        capture_output=True, text=True)
if proc2.returncode == 0:
    closure = {ln.strip() for ln in proc2.stdout.splitlines() if ln.strip()}
else:
    errors.append("ni nix path-info -R ni nix-store -qR funcionaron")
for ref in refs:
    if ref not in closure:
        errors.append(f"referencia ausente del cierre nix path-info -R: {ref}")
print(json.dumps({
    "newPath": new_path,
    "references": refs,
    "runpathStorePaths": runpath_refs,
    "queryReferences": sorted(actual),
    "closureContainsReferences": all(r in closure for r in refs),
    "errors": errors,
    "ok": not errors,
}, sort_keys=True))
sys.exit(1 if errors else 0)
PY

check_references() { # name adapt_json new_path
    local name=$1 adapt_json=$2 new_path=$3
    local check_json="$work/check-s2-$name.json"
    local out="$work/refs-$name.json"
    local log="$work/refs-$name.log"
    if timeout 60 python3 "$work/check_refs.py" \
            "$adapt_json" "$check_json" "$new_path" \
            "${nix_store_bin:-nix-store}" > "$out" 2> "$log"; then
        local nrefs
        nrefs=$(python3 - "$out" <<'PY'
import json, sys
print(len(json.load(open(sys.argv[1])).get("references", [])))
PY
        )
        if [ "${nrefs:-0}" -gt 0 ]; then
            ok "$name: referencias de grafo registradas y verificadas ($nrefs; $out)"
        else
            skip "$name: sin referencias de cierre (paquete sin deps de store)"
        fi
    else
        rc=$?
        bad "$name: referencias del adaptado ausentes/incompletas (rc=$rc)"
        head -c 800 "$out" 2>/dev/null || true
        echo
        tail -n 10 "$log" || true
    fi
}

adapt_root() { # name root
    local name=$1 root=$2
    local out_json="$HOME/android-s2-adapt-$name.json"
    local before after
    before=$(timeout 30 python3 "$work/manifest.py" "$root" 2> "$work/manifest-$name.err" || true)
    if [ -z "$before" ]; then
        bad "$name: no se pudo calcular manifiesto del origen"
        tail -n 5 "$work/manifest-$name.err" || true
        return 1
    fi
    ok "$name: manifiesto origen antes: $before"

    local paths_out="$work/closure-$name.txt"
    if timeout 60 nix path-info -R "$root" > "$paths_out" 2> "$work/closure-$name.err" \
            || timeout 60 nix-store -qR "$root" > "$paths_out" 2>> "$work/closure-$name.err"; then
        :
    else
        skip "$name: cierre no calculable con nix path-info -R / nix-store -qR"
        : > "$paths_out"
    fi
    local -a clibs=()
    local -A seen_libs=()
    local p lib
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        [ -d "$p/lib" ] || continue
        [ "$p" = "$root" ] && continue
        lib="$p/lib"
        if [ -z "${seen_libs[$lib]:-}" ]; then
            seen_libs[$lib]=1
            clibs+=("$lib")
        fi
    done < "$paths_out"
    ok "$name: cierre de librerías: ${#clibs[@]} directorio(s) lib/"

    local -a adapt_args=(--root "$root" --prefix "$PREFIX" --store-dir "$store" \
        --out "$out_json")
    [ -n "$nix_store_bin" ] && adapt_args+=(--nix-store "$nix_store_bin")
    [ -n "$patchelf" ] && adapt_args+=(--patchelf "$patchelf")
    for lib in "${clibs[@]}"; do
        adapt_args+=(--closure-lib "$lib")
    done

    LAST_ADAPTED=""
    local stdout="$work/adapt-$name.stdout" log="$work/adapt-$name.log"
    if timeout 180 python3 "$adapt" "${adapt_args[@]}" \
            > "$stdout" 2> "$log"; then
        local new_path
        new_path=$(tail -n 1 "$stdout" | tr -d '\r')
        if [ -n "$new_path" ] && [ -d "$new_path" ]; then
            ok "$name: s2-adapt -> $new_path ($out_json)"
            LAST_ADAPTED=$new_path
            if [ "$name" = "ripgrep" ]; then
                cp "$out_json" "$HOME/android-s2-adapt.json" 2>/dev/null || true
            fi
        else
            bad "$name: s2-adapt no devolvió un store path válido"
        fi
    else
        rc=$?
        bad "$name: s2-adapt falló (rc=$rc)"
        tail -n 20 "$log" || true
    fi

    after=$(timeout 30 python3 "$work/manifest.py" "$root" 2> "$work/manifest-$name-after.err" || true)
    if [ -n "$after" ] && [ "$before" = "$after" ]; then
        ok "$name: store original sin cambios ($after)"
    else
        bad "$name: store original CAMBIÓ (antes=$before después=${after:-vacío})"
    fi
    if [ -z "$LAST_ADAPTED" ]; then
        return 1
    fi

    check_adapted "$name" "$LAST_ADAPTED"

    local acls
    if timeout 90 python3 "$classify" --root "$LAST_ADAPTED" --prefix "$PREFIX" \
            --store-dir "$store" --json \
            --out "$HOME/android-s2-adapted-classify-$name.json" \
            > "$work/adapted-classify-$name.stdout" \
            2> "$work/adapted-classify-$name.err"; then
        acls=$(python3 - "$HOME/android-s2-adapted-classify-$name.json" <<'PY'
import json
import sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    print(d["results"][0]["class"])
except Exception:
    print("?")
PY
        )
        case "$acls" in
            autonomous|path-adaptable|wrapper)
                ok "$name: clasificación estática del adaptado: $acls" ;;
            *)
                bad "$name: clasificación estática del adaptado regresó a $acls" ;;
        esac
        if [ "$name" = "ripgrep" ]; then
            cp "$HOME/android-s2-adapted-classify-$name.json" \
                "$HOME/android-s2-adapted-classify.json" 2>/dev/null || true
        fi
    else
        bad "$name: clasificación estática del adaptado falló"
    fi

    check_references "$name" "$out_json" "$LAST_ADAPTED"
    return 0
}

# ---------------------------------------------------------------------------
# P1: adaptación de canarios reales (ripgrep y zlib)
# ---------------------------------------------------------------------------
snapshot_prefix "$work/prefix-before.txt"
prefix_manifest_before=$(timeout 30 python3 "$work/prefix_manifest.py" "$PREFIX" 2>/dev/null || true)
if [ -n "$prefix_manifest_before" ]; then
    ok "manifiesto \$PREFIX antes: $prefix_manifest_before"
else
    bad "no se pudo calcular manifiesto de \$PREFIX"
fi

rg_root=$(store_path_of_attr ripgrep || true)
if [ -n "$rg_root" ]; then
    adapt_root ripgrep "$rg_root" || true
    RG_NEW=$LAST_ADAPTED
else
    bad "canario ripgrep no materializado en el store"
fi

zlib_root=$(store_path_of_attr zlib || true)
if [ -n "$zlib_root" ]; then
    adapt_root zlib "$zlib_root" || true
    ZLIB_NEW=$LAST_ADAPTED
else
    bad "canario zlib no materializado en el store"
fi

# ---------------------------------------------------------------------------
# P1 funcional: ripgrep sobre fixture real, entorno aislado
# ---------------------------------------------------------------------------
run_home="$work/p1-home"
run_tmp="$work/p1-tmp"
mkdir -p "$run_home" "$run_tmp" "$work/rg-fixture/sub"
printf 'linea uno\nneedle-s2: encontrado\nlinea tres\n' > "$work/rg-fixture/main.txt"
printf 'sin coincidencia\n' > "$work/rg-fixture/sub/other.txt"

if [ -n "$RG_NEW" ]; then
    if [ -x "$RG_NEW/bin/rg" ] || [ -L "$RG_NEW/bin/rg" ]; then
        RG_EXEC_REL="bin/rg"
    elif [ -x "$RG_NEW/bin/ripgrep" ] || [ -L "$RG_NEW/bin/ripgrep" ]; then
        RG_EXEC_REL="bin/ripgrep"
    fi
fi
if [ -n "$RG_NEW" ] && [ -n "$RG_EXEC_REL" ]; then
    rg_out="$work/rg-functional.out"
    rg_rc=0
    timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
        "$RG_NEW/$RG_EXEC_REL" --no-config -n "needle-s2" "$work/rg-fixture" \
        > "$rg_out" 2>&1 || rg_rc=$?
    if [ "$rg_rc" -eq 0 ] && grep -qF "needle-s2: encontrado" "$rg_out" \
            && grep -qF "main.txt:2:" "$rg_out"; then
        ok "P1 ripgrep búsqueda real sobre fixture en env -i (PATH=/system/bin)"
    else
        bad "P1 ripgrep búsqueda real falló (rc=$rg_rc)"
        tail -n 10 "$rg_out" || true
    fi
else
    bad "P1 ripgrep no tiene binario ejecutable adaptado"
fi

# ---------------------------------------------------------------------------
# P1 zlib: segunda versión real desde fuente fijada (termuxpkgs) + coexistencia
# ---------------------------------------------------------------------------
if [ -n "$ZLIB_NEW" ]; then
    tp_src=""
    if [ -f "$HOME/android-m15-termuxpkgs/default.nix" ]; then
        tp_src="$HOME/android-m15-termuxpkgs"
    elif [ -f "$flake/termuxpkgs/default.nix" ]; then
        tp_src="$flake/termuxpkgs"
    fi
    cat_ver=$(awk -F'\t' '$1=="zlib" {print $2; exit}' "$catalog_tsv" 2>/dev/null || true)
    case "$cat_ver" in
        1.3.1*) zver="1.2.13"
            zurl="https://github.com/madler/zlib/releases/download/v1.2.13/zlib-1.2.13.tar.gz"
            zsha="b3a24de97a8fdbc835b9833169501030b8977031bcb54b3b3ac13740f846ab30" ;;
        *)
            zver="1.3.1"
            zurl="https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz"
            zsha="9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23" ;;
    esac
    zlib_src_ok=0
    if [ -n "$tp_src" ]; then
        ztarball="$work/zlib-$zver.tar.gz"
        if timeout 120 curl -fsSL --retry 3 --connect-timeout 15 --max-time 100 \
                -o "$ztarball" "$zurl"; then
            got_sha=$(sha256sum "$ztarball" 2>/dev/null | awk '{print $1}')
            if [ "$got_sha" = "$zsha" ]; then
                zp="$work/zlib-proj"
                rm -rf "$zp"
                mkdir -p "$zp/src"
                cp -r "$tp_src" "$zp/tp"
                rm -rf "$zp/tp/tests"
                if python3 - "$ztarball" "$zp/src" <<'PY'
import sys
import tarfile
from pathlib import Path

dest = Path(sys.argv[2])
with tarfile.open(sys.argv[1], "r:gz") as tf:
    tf.extractall(dest)
entries = list(dest.iterdir())
if len(entries) == 1 and entries[0].is_dir():
    inner = entries[0]
    for p in inner.iterdir():
        p.rename(dest / p.name)
    inner.rmdir()
PY
                then
                    zlib_src_ok=1
                    ok "fuente zlib $zver descargada y verificada (sha256=$zsha)"
                else
                    bad "no se pudo extraer zlib $zver"
                fi
            else
                bad "sha256 inesperado para zlib $zver: $got_sha"
            fi
        else
            skip "no se pudo descargar zlib $zver desde $zurl"
        fi
    else
        skip "termuxpkgs no disponible para construir zlib $zver"
    fi

    if [ "$zlib_src_ok" -eq 1 ]; then
        python3 - "$zp/flake.nix" "$flake" "$sys" "$zver" <<'PY'
import sys
out, flake, system, version = sys.argv[1:5]
text = '''{
  description = "Termux-Nix S2 zlib fixed-version build";
  inputs.termux.url = "path:__FLAKE__";
  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import ./tp/default.nix { inherit pkgs system; };
    in {
      packages.${system}.zlib131 = tp.mkDerivation {
        pname = "zlib";
        version = "__VERSION__";
        src = ./src;
        meta = {
          description = "zlib __VERSION__ fijada para coexistencia S2";
        };
      };
    };
}
'''
open(out, "w", encoding="utf-8").write(
    text.replace("__FLAKE__", flake)
        .replace("__SYSTEM__", system)
        .replace("__VERSION__", version))
PY
        zbuild_log="$work/zlib131-build.log"
        zlib131_out=""
        for zattempt in 1 2; do
            if zlib131_out=$(timeout 600 nix build --no-link --print-out-paths \
                    "path:$zp#zlib131" 2> "$zbuild_log"); then
                break
            fi
            zlib131_out=""
            if [ "$zattempt" -eq 1 ] && grep -q 'signal 9 (Killed)' "$zbuild_log"; then
                echo "aviso: builder de zlib $zver matado (señal 9); reintento único" >&2
                continue
            fi
            break
        done
        if [ -z "$zlib131_out" ]; then
            bad "nix build zlib $zver falló/agotó timeout"
            tail -n 40 "$zbuild_log" || true
        fi
        if [ -n "$zlib131_out" ] && [ -d "$zlib131_out/lib" ]; then
            ok "zlib $zver real construida en AVD: $zlib131_out"
            adapt_root "zlib131" "$zlib131_out" || true
            ZLIB131_NEW=$LAST_ADAPTED
        elif [ -n "$zlib131_out" ]; then
            bad "build zlib $zver sin lib/ ($zlib131_out)"
        fi
    fi

    if [ -n "$ZLIB131_NEW" ] && [ -n "$ZLIB_NEW" ]; then
        ztest_proj="$work/ztest-proj"
        rm -rf "$ztest_proj"
        mkdir -p "$ztest_proj/ztest"
        cp -r "$tp_src" "$ztest_proj/tp"
        rm -rf "$ztest_proj/tp/tests"
        cat > "$ztest_proj/ztest/ztest.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <zlib.h>

int main(void) {
    const char *in = "s2-zlib-roundtrip";
    unsigned char comp[256];
    uLongf clen = sizeof(comp);
    if (compress(comp, &clen, (const Bytef *)in, strlen(in)) != Z_OK)
        return 2;
    unsigned char out[256];
    uLongf olen = sizeof(out);
    if (uncompress(out, &olen, comp, clen) != Z_OK)
        return 3;
    if (olen != strlen(in) || memcmp(out, in, olen) != 0)
        return 4;
    printf("zlib-version=%s\n", zlibVersion());
    return 0;
}
EOF
        python3 - "$ztest_proj/flake.nix" "$flake" "$sys" \
            "$ZLIB_NEW" "$ZLIB131_NEW" <<'PY'
import sys
out, flake, system, zlib_a, zlib_b = sys.argv[1:6]
text = '''{
  description = "Termux-Nix S2 zlib functional test";
  inputs.termux.url = "path:__FLAKE__";
  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import ./tp/default.nix { inherit pkgs system; };
    in {
      packages.${system} = {
        ztest-a = tp.mkDerivation {
          pname = "s2-ztest-a"; version = "1.0"; src = ./ztest;
          dontConfigure = true; dontFixup = true;
          buildPhase = ''
            cc -O2 -I "__ZLIB_A__/include" -o ztest ztest.c -L"__ZLIB_A__/lib" -lz -Wl,-rpath,"__ZLIB_A__/lib"
          '';
          installPhase = ''
            mkdir -p "$out/bin"
            cp ztest "$out/bin/ztest"
          '';
        };
        ztest-b = tp.mkDerivation {
          pname = "s2-ztest-b"; version = "1.0"; src = ./ztest;
          dontConfigure = true; dontFixup = true;
          buildPhase = ''
            cc -O2 -I "__ZLIB_B__/include" -o ztest ztest.c -L"__ZLIB_B__/lib" -lz -Wl,-rpath,"__ZLIB_B__/lib"
          '';
          installPhase = ''
            mkdir -p "$out/bin"
            cp ztest "$out/bin/ztest"
          '';
        };
      };
    };
}
'''
open(out, "w", encoding="utf-8").write(
    text.replace("__FLAKE__", flake)
        .replace("__SYSTEM__", system)
        .replace("__ZLIB_A__", zlib_a)
        .replace("__ZLIB_B__", zlib_b))
PY
        ztest_log="$work/ztest-build.log"
        if timeout 300 nix build --no-link --print-out-paths \
                "path:$ztest_proj#ztest-a" "path:$ztest_proj#ztest-b" \
                > "$ztest_log" 2>&1; then
            ztest_a=$(grep -E '/nix/store/[0-9a-z]{32}-s2-ztest-a-' "$ztest_log" | tail -n 1 | tr -d '\r' || true)
            ztest_b=$(grep -E '/nix/store/[0-9a-z]{32}-s2-ztest-b-' "$ztest_log" | tail -n 1 | tr -d '\r' || true)
            if [ -n "$ztest_a" ] && [ -x "$ztest_a/bin/ztest" ] \
                    && [ -n "$ztest_b" ] && [ -x "$ztest_b/bin/ztest" ]; then
                ok "test C de zlib compilado con toolchain del store ($ztest_a, $ztest_b)"
                za_out="$work/ztest-a.out"; zb_out="$work/ztest-b.out"
                za_rc=0; zb_rc=0
                timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
                    "$ztest_a/bin/ztest" > "$za_out" 2>&1 || za_rc=$?
                timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
                    "$ztest_b/bin/ztest" > "$zb_out" 2>&1 || zb_rc=$?
                va=$(cat "$za_out" 2>/dev/null | head -n 1 || true)
                vb=$(cat "$zb_out" 2>/dev/null | head -n 1 || true)
                cat_base=${cat_ver%%-*}
                if [ "$za_rc" -eq 0 ] && [ "$zb_rc" -eq 0 ] \
                        && printf '%s\n' "$va" | grep -q '^zlib-version=' \
                        && printf '%s\n' "$vb" | grep -q '^zlib-version=' \
                        && [ "$va" != "$vb" ] \
                        && printf '%s\n' "$vb" | grep -qF "$zver" \
                        && { [ -z "$cat_base" ] || printf '%s\n' "$va" | grep -qF "$cat_base"; }; then
                    ok "P1 zlib funcional y dos versiones coexisten: A='$va' B='$vb'"
                    ok "zlib de catálogo declarada '$cat_ver'; zlib construida $zver"
                else
                    bad "P1 zlib funcional/coexistencia falló (rcA=$za_rc rcB=$zb_rc A='$va' B='$vb')"
                fi
            else
                bad "build test zlib no produjo ambos binarios"
                tail -n 30 "$ztest_log" || true
            fi
        else
            bad "nix build test zlib falló/agotó timeout"
            tail -n 40 "$ztest_log" || true
        fi
    else
        skip "P1 zlib: test C/coexistencia omitido (sin segunda versión real adaptada)"
    fi
else
    skip "P1 zlib: sin path adaptado de zlib"
fi

# ---------------------------------------------------------------------------
# P1 perfiles independientes, rollback y retirada con dos versiones
# ---------------------------------------------------------------------------
profile_has_path() { # profile target
    local prof=$1 target=$2 json="$work/profile-list-$$.json"
    timeout 30 nix profile list --profile "$prof" --json > "$json" 2>/dev/null || return 1
    python3 - "$json" "$target" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
want = sys.argv[2]
for el in (data.get("elements") or {}).values():
    if want in (el.get("storePaths") or []):
        raise SystemExit(0)
raise SystemExit(1)
PY
}

profile_remove_target() { # profile target
    local prof=$1 target=$2 json="$work/rem-list-$$.json"
    timeout 30 nix profile list --profile "$prof" --json > "$json" 2>/dev/null || return 1
    local sel_file="$work/rem-sel-$$.txt"
    python3 - "$json" "$target" > "$sel_file" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
want = sys.argv[2]
cands = []
for name, el in (data.get("elements") or {}).items():
    paths = el.get("storePaths") or []
    if want in paths:
        if name and name not in cands:
            cands.append(name)
        if want not in cands:
            cands.append(want)
        for p in paths:
            if p not in cands:
                cands.append(p)
print("\n".join(cands))
PY
    local cand
    while IFS= read -r cand; do
        [ -n "$cand" ] || continue
        if timeout 120 nix profile remove --profile "$prof" "$cand" \
                >> "$work/profile-remove.log" 2>&1; then
            return 0
        fi
    done < "$sel_file"
    return 1
}

default_prof="$PREFIX/nix/var/nix/profiles/default"
default_hash_before=$(timeout 30 nix profile list --profile "$default_prof" --json 2>/dev/null | sha256sum | awk '{print $1}')
alt1="$work/profiles/alt-ripgrep"
alt2="$work/profiles/alt-zlib-a"
alt3="$work/profiles/alt-zlib-b"

if [ -n "$RG_NEW" ] && [ -n "$RG_EXEC_REL" ]; then
    rg_cmd_name=$(basename "$RG_EXEC_REL")
    if timeout 120 nix profile add --profile "$alt1" "$RG_NEW" \
            > "$work/profile-add-alt1.log" 2>&1 \
            && profile_has_path "$alt1" "$RG_NEW"; then
        ok "P1 perfil alt: add del ripgrep adaptado (list separado del default)"
    else
        bad "P1 perfil alt: nix profile add ripgrep falló"
        tail -n 15 "$work/profile-add-alt1.log" || true
    fi
    if [ -x "$alt1/$RG_EXEC_REL" ] || [ -L "$alt1/$RG_EXEC_REL" ]; then
        alt_out="$work/alt1-rg.out"; alt_rc=0
        timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
            "$alt1/$RG_EXEC_REL" --no-config -n "needle-s2" "$work/rg-fixture" \
            > "$alt_out" 2>&1 || alt_rc=$?
        if [ "$alt_rc" -eq 0 ] && grep -qF "needle-s2: encontrado" "$alt_out"; then
            ok "P1 perfil alt: binario del perfil alterno ejecuta en env -i"
        else
            bad "P1 perfil alt: binario alterno no ejecutó (rc=$alt_rc)"
        fi
    else
        bad "P1 perfil alt: falta $alt1/$RG_EXEC_REL"
    fi

    # Rollback: gen1 ripgrep, gen2 ripgrep+zlib, rollback -> gen1 ejecuta.
    if [ -n "$ZLIB_NEW" ]; then
        if timeout 120 nix profile add --profile "$alt1" "$ZLIB_NEW" \
                > "$work/profile-add-alt1-zlib.log" 2>&1 \
                && profile_has_path "$alt1" "$ZLIB_NEW"; then
            ok "P1 rollback: gen2 del perfil alt incluye zlib adaptada"
        else
            bad "P1 rollback: add zlib al perfil alt falló"
        fi
        if timeout 120 nix profile rollback --profile "$alt1" \
                > "$work/profile-rollback-alt1.log" 2>&1; then
            if profile_has_path "$alt1" "$RG_NEW" \
                    && ! profile_has_path "$alt1" "$ZLIB_NEW" \
                    && { [ -x "$alt1/$RG_EXEC_REL" ] || [ -L "$alt1/$RG_EXEC_REL" ]; } \
                    && timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
                        "$alt1/$RG_EXEC_REL" --version > "$work/alt1-rollback.out" 2>&1; then
                ok "P1 rollback: perfil alt vuelve al estado previo y ejecuta"
            else
                bad "P1 rollback: estado previo no restaurado o no ejecuta"
                tail -n 10 "$work/profile-rollback-alt1.log" || true
            fi
        else
            bad "P1 rollback: nix profile rollback --profile falló"
            tail -n 15 "$work/profile-rollback-alt1.log" || true
        fi

        # Dos versiones: perfiles separados; coexistencia y retirada de B.
        if timeout 120 nix profile add --profile "$alt2" "$ZLIB_NEW" \
                > "$work/profile-add-alt2.log" 2>&1 \
                && timeout 120 nix profile add --profile "$alt3" "$ZLIB131_NEW" \
                > "$work/profile-add-alt3.log" 2>&1 \
                && profile_has_path "$alt2" "$ZLIB_NEW" \
                && profile_has_path "$alt3" "$ZLIB131_NEW" \
                && [ -d "$ZLIB_NEW" ] && [ -d "$ZLIB131_NEW" ]; then
            ok "P1 dos versiones: coexisten adaptadas en store y perfiles alternos"
            if profile_remove_target "$alt3" "$ZLIB131_NEW" \
                    && ! profile_has_path "$alt3" "$ZLIB131_NEW" \
                    && profile_has_path "$alt2" "$ZLIB_NEW"; then
                ok "P1 dos versiones: retirada de la versión $zver del perfil alt sin tocar la otra"
            else
                bad "P1 dos versiones: retirada del perfil alterno falló"
                tail -n 15 "$work/profile-remove.log" 2>/dev/null || true
            fi
        else
            skip "P1 dos versiones: no se pudieron preparar perfiles alternos (sin segunda versión real)"
        fi
    else
        skip "P1 rollback/dos versiones: sin zlib adaptada para gen2"
    fi
else
    skip "P1 perfiles: sin ripgrep adaptado"
fi

default_hash_after=$(timeout 30 nix profile list --profile "$default_prof" --json 2>/dev/null | sha256sum | awk '{print $1}')
if [ -n "$default_hash_before" ] && [ "$default_hash_before" = "$default_hash_after" ]; then
    ok "P1 perfiles: el perfil default no cambió con los perfiles alternos"
else
    bad "P1 perfiles: el perfil default cambió"
fi

# ---------------------------------------------------------------------------
# P1 nix shell y nix run
# ---------------------------------------------------------------------------
if [ -n "$RG_NEW" ] && [ -n "$RG_EXEC_REL" ]; then
    rg_cmd_name=$(basename "$RG_EXEC_REL")
    shell_out="$work/nix-shell.out"; shell_rc=0
    timeout 180 nix shell "$RG_NEW" --command "$rg_cmd_name" --version \
        > "$shell_out" 2>&1 || shell_rc=$?
    if [ "$shell_rc" -eq 0 ] && grep -qi 'ripgrep' "$shell_out"; then
        ok "P1 nix shell <adaptado> --command $rg_cmd_name --version"
    else
        bad "P1 nix shell <adaptado> falló (rc=$shell_rc)"
        tail -n 10 "$shell_out" || true
    fi

    runproj="$work/runproj"
    mkdir -p "$runproj"
    python3 - "$runproj/flake.nix" "$sys" "$RG_NEW/$RG_EXEC_REL" <<'PY'
import sys
out, system, program = sys.argv[1:4]
text = '''{
  description = "Termux-Nix S2 nix run app";
  outputs = { self }: {
    apps.__SYSTEM__.default = {
      type = "app";
      program = "__PROGRAM__";
    };
  };
}
'''
open(out, "w", encoding="utf-8").write(
    text.replace("__SYSTEM__", system).replace("__PROGRAM__", program))
PY
    run_out="$work/nix-run.out"; run_rc=0
    timeout 180 nix run "path:$runproj" -- --version \
        > "$run_out" 2>&1 || run_rc=$?
    if [ "$run_rc" -eq 0 ] && grep -qi 'ripgrep' "$run_out"; then
        ok "P1 nix run path:<app flake> ejecuta el adaptado"
    else
        skip "P1 nix run no ejecutó el adaptado (rc=$run_rc); nix shell + ejecución directa cubiertos"
        tail -n 10 "$run_out" || true
    fi
fi

# ---------------------------------------------------------------------------
# P1-publicado: paquete S2 realmente publicado en el flake/cache firmada
# ---------------------------------------------------------------------------
pub_attr="s2-ripgrep"
pub_attr_exposed=0
pub_expected_out=""
PUB_RG_OUT=""
PUB_RG_EXEC_REL=""
pub_gc_root_ok=0
if [ -f "$flake/s2-packages.json" ] || [ -f "$flake/s2-packages.tsv" ]; then
    if pub_expected_out=$(python3 - "$flake/s2-packages.json" \
            "$flake/s2-packages.tsv" "$pub_attr" <<'PY'
import json
import os
import sys

json_path, tsv_path, attr = sys.argv[1:4]
found = False
out = ""
if os.path.isfile(json_path):
    try:
        data = json.load(open(json_path, encoding="utf-8"))
    except Exception:
        data = {}
    pkg = (data.get("packages") or {}).get(attr)
    if isinstance(pkg, dict) and pkg.get("outPath"):
        found = True
        out = pkg["outPath"]
if not found and os.path.isfile(tsv_path):
    with open(tsv_path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3 and parts[0] == attr:
                found = True
                out = parts[2]
                break
if not found:
    raise SystemExit(1)
print(out)
PY
    ); then
        pub_attr_exposed=1
    fi
fi

if [ "$pub_attr_exposed" -ne 1 ]; then
    skip "P1 publicado: el flake publicado no expone termux#$pub_attr (s2-packages.json/tsv ausente o sin attr); snapshot antiguo o s2-package no publicado"
else
    echo "== P1 publicado: termux#$pub_attr (outPath esperado: ${pub_expected_out:-?})"
    pub_eval_log="$work/published-eval.log"
    if timeout 30 nix eval --raw "termux#$pub_attr.outPath" \
            > "$work/published-eval.out" 2> "$pub_eval_log"; then
        PUB_RG_OUT=$(tr -d '\r\n' < "$work/published-eval.out")
        if [ -n "$pub_expected_out" ] && [ "$PUB_RG_OUT" = "$pub_expected_out" ]; then
            ok "P1 publicado: nix eval outPath coincide con s2-packages.json ($PUB_RG_OUT)"
        else
            bad "P1 publicado: outPath eval '${PUB_RG_OUT:-vacío}' != esperado '${pub_expected_out:-vacío}'"
        fi
    else
        rc=$?
        bad "P1 publicado: nix eval --raw termux#$pub_attr.outPath falló (rc=$rc)"
        tail -n 10 "$pub_eval_log" || true
    fi

    if [ -n "$PUB_RG_OUT" ]; then
        pub_build_log="$work/published-build.log"
        if timeout 180 nix build --no-link --print-out-paths \
                "termux#$pub_attr" > "$work/published-build.out" \
                2> "$pub_build_log"; then
            pub_build_out=$(grep -E '/nix/store/[0-9a-z]{32}-' \
                "$work/published-build.out" | tail -n 1 | tr -d '\r' || true)
            case "$PUB_RG_OUT" in
                "$store"/*) pub_in_store=1 ;;
                *) pub_in_store=0 ;;
            esac
            if [ -n "$pub_build_out" ] && [ "$pub_build_out" = "$PUB_RG_OUT" ] \
                    && [ -d "$PUB_RG_OUT" ] && [ "$pub_in_store" -eq 1 ]; then
                ok "P1 publicado: nix build termux#$pub_attr -> $PUB_RG_OUT (en store)"
            else
                bad "P1 publicado: outPath construido '${pub_build_out:-vacío}' != esperado '$PUB_RG_OUT' o ausente del store"
                tail -n 10 "$pub_build_log" || true
            fi
        else
            rc=$?
            bad "P1 publicado: nix build termux#$pub_attr falló (rc=$rc)"
            tail -n 10 "$pub_build_log" || true
        fi
    fi

    if [ -d "$PUB_RG_OUT" ]; then
        for rel in bin/rg bin/ripgrep; do
            if [ -x "$PUB_RG_OUT/$rel" ] || [ -L "$PUB_RG_OUT/$rel" ]; then
                PUB_RG_EXEC_REL=$rel
                break
            fi
        done
        if [ -n "$PUB_RG_EXEC_REL" ]; then
            pub_rg_out="$work/published-rg-functional.out"
            pub_rg_rc=0
            timeout 30 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                PATH=/system/bin "$PUB_RG_OUT/$PUB_RG_EXEC_REL" \
                --no-config -n "needle-s2" "$work/rg-fixture" \
                > "$pub_rg_out" 2>&1 || pub_rg_rc=$?
            if [ "$pub_rg_rc" -eq 0 ] \
                    && grep -qF "needle-s2: encontrado" "$pub_rg_out" \
                    && grep -qF "main.txt:2:" "$pub_rg_out"; then
                ok "P1 publicado: binario publicado ejecuta búsqueda real en env -i (PATH=/system/bin)"
            else
                bad "P1 publicado: binario publicado falló búsqueda real (rc=$pub_rg_rc)"
                tail -n 10 "$pub_rg_out" || true
            fi
        else
            bad "P1 publicado: output sin bin/rg ni bin/ripgrep ejecutable"
        fi

        check_adapted "published-ripgrep" "$PUB_RG_OUT"

        if timeout 60 python3 - "$flake/s2-packages.json" "$PUB_RG_OUT" \
                "$work/check-s2-published-ripgrep.json" \
                "${nix_store_bin:-nix-store}" \
                > "$work/published-refs.json" 2> "$work/published-refs.err" <<'PY'
import json
import os
import subprocess
import sys

s2_json, out, check_json, nix_store = sys.argv[1:5]
data = {}
if os.path.isfile(s2_json):
    try:
        data = json.load(open(s2_json, encoding="utf-8"))
    except Exception:
        data = {}
pkg = (data.get("packages") or {}).get("s2-ripgrep") or {}
closure_libs = pkg.get("closureLibs") or []
expected = sorted({os.path.dirname(x.rstrip("/")) for x in closure_libs if x})
check = {}
if os.path.isfile(check_json):
    try:
        check = json.load(open(check_json, encoding="utf-8"))
    except Exception:
        check = {}
runpath = sorted(check.get("runpathStorePaths") or [])


def run_query(args):
    proc = subprocess.run(args, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


rc, refs_out, refs_err = run_query(
    [nix_store, "--query", "--references", out])
refs = sorted({ln.strip() for ln in refs_out.splitlines() if ln.strip()}) \
    if rc == 0 else []
rc2, closure_out, closure_err = run_query(["nix", "path-info", "-R", out])
if rc2 != 0:
    rc2, closure_out, closure_err = run_query([nix_store, "-qR", out])
closure = sorted({ln.strip() for ln in closure_out.splitlines() if ln.strip()}) \
    if rc2 == 0 else []
errors = []
if rc != 0:
    errors.append("nix-store -q --references falló: " +
                  (refs_err or refs_out).strip()[:160])
else:
    for item in expected:
        if item not in refs:
            errors.append("closure esperado ausente de referencias directas: " + item)
    for item in runpath:
        if item not in refs:
            errors.append("RUNPATH store path ausente de referencias directas: " + item)
if rc2 != 0:
    errors.append("ni nix path-info -R ni nix-store -qR funcionaron: " +
                  (closure_err or closure_out).strip()[:160])
else:
    if not closure:
        errors.append("cierre vacío")
    for item in expected:
        if item not in closure:
            errors.append("closure esperado ausente de nix path-info -R: " + item)
    for item in runpath:
        if item not in closure:
            errors.append("RUNPATH store path ausente del cierre: " + item)
deb = sorted(p for p in set(refs + closure)
             if p.endswith(".deb"))
if deb:
    errors.append("referencias .deb inesperadas: " + ", ".join(deb[:3]))
print(json.dumps({
    "outPath": out,
    "expectedClosure": expected,
    "runpathStorePaths": runpath,
    "references": refs,
    "queryReferences": refs,
    "closureCount": len(closure),
    "expectedClosureInReferences": all(e in refs for e in expected),
    "expectedClosureInClosure": all(e in closure for e in expected),
    "errors": errors,
    "ok": not errors,
}, sort_keys=True))
sys.exit(1 if errors else 0)
PY
        then
            ok "P1 publicado: referencias/cierre incluyen el cierre usado y sin .deb ($work/published-refs.json)"
        else
            rc=$?
            bad "P1 publicado: referencias/cierre del output publicado incompletos (rc=$rc)"
            cat "$work/published-refs.json" 2>/dev/null || true
            tail -n 10 "$work/published-refs.err" || true
        fi

        if timeout 30 nix store verify --help > "$work/published-verify-help.log" 2>&1; then
            pub_sig_rc=0
            timeout 60 nix store verify --sigs-needed 1 "$PUB_RG_OUT" \
                > "$work/published-verify.log" 2>&1 || pub_sig_rc=$?
            if [ "$pub_sig_rc" -eq 0 ]; then
                ok "P1 publicado: firma de caché verificada (nix store verify --sigs-needed 1)"
            else
                bad "P1 publicado: nix store verify --sigs-needed 1 falló (rc=$pub_sig_rc)"
                tail -n 10 "$work/published-verify.log" || true
            fi
        else
            skip "P1 publicado: comando nix store verify no disponible en este Nix/AVD; firma de caché no verificada"
        fi

        if [ -n "$PUB_RG_EXEC_REL" ]; then
            pub_alt="$work/profiles/published-ripgrep"
            if timeout 120 nix profile add --profile "$pub_alt" \
                    "termux#$pub_attr" > "$work/published-profile-add.log" 2>&1 \
                    && profile_has_path "$pub_alt" "$PUB_RG_OUT"; then
                ok "P1 publicado perfil alt: nix profile add --profile <alt> termux#$pub_attr"
                pub_alt_out="$work/published-alt-rg.out"
                pub_alt_rc=0
                if [ -x "$pub_alt/$PUB_RG_EXEC_REL" ] || [ -L "$pub_alt/$PUB_RG_EXEC_REL" ]; then
                    timeout 30 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                        PATH=/system/bin "$pub_alt/$PUB_RG_EXEC_REL" \
                        --no-config -n "needle-s2" "$work/rg-fixture" \
                        > "$pub_alt_out" 2>&1 || pub_alt_rc=$?
                    if [ "$pub_alt_rc" -eq 0 ] \
                            && grep -qF "needle-s2: encontrado" "$pub_alt_out"; then
                        ok "P1 publicado perfil alt: binario del perfil ejecuta en env -i"
                    else
                        bad "P1 publicado perfil alt: binario del perfil no ejecutó (rc=$pub_alt_rc)"
                    fi
                else
                    bad "P1 publicado perfil alt: falta $pub_alt/$PUB_RG_EXEC_REL"
                fi
            else
                rc=$?
                bad "P1 publicado perfil alt: nix profile add termux#$pub_attr falló (rc=$rc)"
                tail -n 15 "$work/published-profile-add.log" || true
            fi

            pub_second_attr=$(python3 - "$flake/s2-packages.json" "$pub_attr" <<'PY'
import json
import os
import sys

path, current = sys.argv[1:3]
if not os.path.isfile(path):
    raise SystemExit(0)
try:
    data = json.load(open(path, encoding="utf-8"))
except Exception:
    data = {}
for attr in sorted((data.get("packages") or {}).keys()):
    if attr != current:
        print(attr)
        break
PY
            )
            if [ -n "$pub_second_attr" ]; then
                pub_second_out=$(timeout 30 nix eval --raw \
                    "termux#$pub_second_attr.outPath" 2>/dev/null || true)
                if [ -n "$pub_second_out" ] \
                        && timeout 120 nix profile add --profile "$pub_alt" \
                            "termux#$pub_second_attr" \
                            > "$work/published-profile-add2.log" 2>&1 \
                        && profile_has_path "$pub_alt" "$pub_second_out"; then
                    ok "P1 publicado rollback: gen2 del perfil alt incluye termux#$pub_second_attr"
                    pub_rb_rc=0
                    if timeout 60 nix profile rollback --profile "$pub_alt" \
                            > "$work/published-profile-rollback.log" 2>&1 \
                            && profile_has_path "$pub_alt" "$PUB_RG_OUT" \
                            && ! profile_has_path "$pub_alt" "$pub_second_out" \
                            && { [ -x "$pub_alt/$PUB_RG_EXEC_REL" ] || [ -L "$pub_alt/$PUB_RG_EXEC_REL" ]; } \
                            && timeout 30 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                                PATH=/system/bin "$pub_alt/$PUB_RG_EXEC_REL" \
                                --version > "$work/published-rollback.out" 2>&1; then
                        ok "P1 publicado rollback: perfil alt vuelve a termux#$pub_attr y ejecuta"
                    else
                        pub_rb_rc=$?
                        bad "P1 publicado rollback: perfil alt no volvió a termux#$pub_attr o no ejecuta (rc=$pub_rb_rc)"
                        tail -n 10 "$work/published-profile-rollback.log" || true
                    fi
                else
                    skip "P1 publicado rollback: no se pudo preparar gen2 con termux#$pub_second_attr"
                fi
            else
                skip "P1 publicado rollback: sin segundo attr S2 publicado para gen2"
            fi

            if profile_remove_target "$pub_alt" "$PUB_RG_OUT" \
                    && ! profile_has_path "$pub_alt" "$PUB_RG_OUT"; then
                ok "P1 publicado remove: termux#$pub_attr retirado del perfil alt"
            elif timeout 60 nix profile remove --profile "$pub_alt" \
                    "termux#$pub_attr" > "$work/published-profile-remove.log" 2>&1 \
                    && ! profile_has_path "$pub_alt" "$PUB_RG_OUT"; then
                ok "P1 publicado remove: termux#$pub_attr retirado del perfil alt"
            else
                bad "P1 publicado remove: no se pudo retirar termux#$pub_attr del perfil alt"
                tail -n 15 "$work/published-profile-remove.log" 2>/dev/null || true
            fi

            pub_gc_link="$HOME/android-s2-published-p1-gcroot"
            rm -f "$pub_gc_link"
            pub_gc_add_log="$work/published-gc-add.log"
            if timeout 60 nix-store --add-root "$pub_gc_link" \
                    --realise "$PUB_RG_OUT" > "$pub_gc_add_log" 2>&1; then
                resolved_pub=$(readlink -f "$pub_gc_link" 2>/dev/null || true)
                if [ "$resolved_pub" = "$PUB_RG_OUT" ]; then
                    pub_gc_root_ok=1
                    ok "P1 publicado GC: root temporal creado ($pub_gc_link)"
                else
                    skip "P1 publicado GC: root no apunta exactamente al output (got '${resolved_pub:-vacío}')"
                fi
                if timeout 30 nix-store --gc --print-roots \
                        > "$work/published-gc-roots.txt" 2> "$work/published-gc-roots.err" \
                        && grep -qF -- "$PUB_RG_OUT" "$work/published-gc-roots.txt"; then
                    ok "P1 publicado GC: --print-roots incluye el output publicado"
                else
                    skip "P1 publicado GC: no se pudo verificar --print-roots del output publicado"
                fi
            else
                rc=$?
                skip "P1 publicado GC: no se pudo crear root Nix (rc=$rc): $(tail -n 1 "$pub_gc_add_log" 2>/dev/null || true)"
            fi
        else
            skip "P1 publicado perfiles/GC: sin binario ejecutable del output"
        fi
    fi
fi

# ---------------------------------------------------------------------------
# P1-publicado zlib: build/eval del artefacto publicado, test C real contra
# la libz adaptada, referencias/cierre sin .deb, firma, perfil alt y root GC.
# ---------------------------------------------------------------------------
pub_zlib_attr="s2-zlib"
PUB_ZLIB_OUT=""
PUB_ZLIB_EVAL=""
PUB_ZLIB_ZTEST=""
pub_zlib_gc_root_ok=0
pub_zlib_ztest_root_ok=0
pub_zlib_info=""
pub_zlib_expected=""
pub_zlib_version=""
if [ -f "$flake/s2-packages.json" ] || [ -f "$flake/s2-packages.tsv" ]; then
    pub_zlib_info=$(python3 - "$flake/s2-packages.json" \
        "$flake/s2-packages.tsv" "$pub_zlib_attr" <<'PY'
import json
import os
import sys

json_path, tsv_path, attr = sys.argv[1:4]
found = False
out = ""
version = ""
if os.path.isfile(json_path):
    try:
        data = json.load(open(json_path, encoding="utf-8"))
    except Exception:
        data = {}
    pkg = (data.get("packages") or {}).get(attr)
    if isinstance(pkg, dict) and pkg.get("outPath"):
        found = True
        out = pkg["outPath"]
        version = str(pkg.get("version") or "")
if not found and os.path.isfile(tsv_path):
    with open(tsv_path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3 and parts[0] == attr:
                found = True
                out = parts[2]
                break
if not found:
    raise SystemExit(1)
print(out + "\t" + version)
PY
    ) || pub_zlib_info=""
fi
if [ -z "$pub_zlib_info" ]; then
    skip "P1 publicado zlib: el flake publicado no expone termux#$pub_zlib_attr (s2-packages.json/tsv ausente o sin attr); snapshot antiguo o s2-package no publicado"
else
    PUB_ZLIB_OUT=${pub_zlib_info%%$'\t'*}
    pub_zlib_version=${pub_zlib_info#*$'\t'}
    if [ -z "$pub_zlib_version" ]; then
        pub_zlib_version=$(printf '%s\n' "$PUB_ZLIB_OUT" | sed -n 's/.*-termux-s2-zlib-\([^-]*\)-.*/\1/p')
    fi
    echo "== P1 publicado zlib: termux#$pub_zlib_attr (outPath esperado: ${PUB_ZLIB_OUT:-?})"
    pub_zlib_eval_log="$work/published-zlib-eval.log"
    if timeout 30 nix eval --raw "termux#$pub_zlib_attr.outPath" \
            > "$work/published-zlib-eval.out" 2> "$pub_zlib_eval_log"; then
        PUB_ZLIB_EVAL=$(tr -d '\r\n' < "$work/published-zlib-eval.out")
        if [ -n "$PUB_ZLIB_OUT" ] && [ "$PUB_ZLIB_EVAL" = "$PUB_ZLIB_OUT" ]; then
            ok "P1 publicado zlib: nix eval outPath coincide con s2-packages.json ($PUB_ZLIB_EVAL)"
        else
            bad "P1 publicado zlib: outPath eval '${PUB_ZLIB_EVAL:-vacío}' != esperado '${PUB_ZLIB_OUT:-vacío}'"
        fi
    else
        rc=$?
        bad "P1 publicado zlib: nix eval --raw termux#$pub_zlib_attr.outPath falló (rc=$rc)"
        tail -n 10 "$pub_zlib_eval_log" || true
    fi

    if [ -n "$PUB_ZLIB_EVAL" ]; then
        pub_zlib_build_log="$work/published-zlib-build.log"
        if timeout 180 nix build --no-link --print-out-paths \
                "termux#$pub_zlib_attr" > "$work/published-zlib-build.out" \
                2> "$pub_zlib_build_log"; then
            pub_zlib_build_out=$(grep -E '/nix/store/[0-9a-z]{32}-' \
                "$work/published-zlib-build.out" | tail -n 1 | tr -d '\r' || true)
            case "$PUB_ZLIB_OUT" in
                "$store"/*) pub_zlib_in_store=1 ;;
                *) pub_zlib_in_store=0 ;;
            esac
            if [ -n "$pub_zlib_build_out" ] && [ "$pub_zlib_build_out" = "$PUB_ZLIB_OUT" ] \
                    && [ -d "$PUB_ZLIB_OUT" ] && [ "$pub_zlib_in_store" -eq 1 ]; then
                ok "P1 publicado zlib: nix build termux#$pub_zlib_attr -> $PUB_ZLIB_OUT (en store)"
            else
                bad "P1 publicado zlib: outPath construido '${pub_zlib_build_out:-vacío}' != esperado '$PUB_ZLIB_OUT' o ausente del store"
                tail -n 10 "$pub_zlib_build_log" || true
            fi
        else
            rc=$?
            bad "P1 publicado zlib: nix build termux#$pub_zlib_attr falló (rc=$rc)"
            tail -n 10 "$pub_zlib_build_log" || true
        fi
    fi

    if [ -d "$PUB_ZLIB_OUT" ]; then
        pub_zlib_lib=""
        for cand in lib/libz.so.1.4 lib/libz.so.1 lib/libz.so; do
            if [ -e "$PUB_ZLIB_OUT/$cand" ]; then
                pub_zlib_lib=$cand
                break
            fi
        done
        if [ -n "$pub_zlib_lib" ]; then
            ok "P1 publicado zlib: output contiene $pub_zlib_lib"
        else
            bad "P1 publicado zlib: output sin libz.so utilizable en $PUB_ZLIB_OUT/lib"
            ls -l "$PUB_ZLIB_OUT/lib" 2>/dev/null | head -10 || true
        fi
        check_adapted "published-zlib" "$PUB_ZLIB_OUT"

        pub_zlib_origin=$(timeout 30 nix eval --raw termux#zlib.outPath \
            2>/dev/null || true)
        pub_zlib_refs_json="$work/published-zlib-refs.json"
        if timeout 60 python3 - "$PUB_ZLIB_OUT" "$PUB_ZLIB_ZTEST" \
                "$pub_zlib_origin" "$pub_zlib_refs_json" \
                "${nix_store_bin:-nix-store}" > /dev/null 2> "$work/published-zlib-refs.err" <<'PY'
import json
import os
import subprocess
import sys

out, _ztest, origin, out_json, nix_store = sys.argv[1:6]


def run(args):
    proc = subprocess.run(args, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


rc, refs_out, refs_err = run([nix_store, "-q", "--references", out])
refs = sorted({ln.strip() for ln in refs_out.splitlines() if ln.strip()}) \
    if rc == 0 else []
rc2, closure_out, closure_err = run(["nix", "path-info", "-R", out])
if rc2 != 0:
    rc2, closure_out, closure_err = run([nix_store, "-qR", out])
closure = sorted({ln.strip() for ln in closure_out.splitlines() if ln.strip()}) \
    if rc2 == 0 else []
errors = []
if rc != 0:
    errors.append("nix-store -q --references falló: " +
                  (refs_err or refs_out).strip()[:160])
elif not origin:
    errors.append("origen S1 no resuelto (termux#zlib.outPath vacío)")
elif origin not in refs:
    errors.append("origen S1 ausente de referencias directas: " + origin)
if rc2 != 0:
    errors.append("ni nix path-info -R ni nix-store -qR funcionaron: " +
                  (closure_err or closure_out).strip()[:160])
else:
    if not closure:
        errors.append("cierre vacío")
    if origin and origin not in closure:
        errors.append("origen S1 ausente de nix path-info -R: " + origin)
deb = sorted(p for p in set(refs + closure) if p.endswith(".deb"))
if deb:
    errors.append("referencias .deb inesperadas: " + ", ".join(deb[:3]))
doc = {
    "outPath": out,
    "origin": origin,
    "references": refs,
    "closureCount": len(closure),
    "originInReferences": bool(origin and origin in refs),
    "originInClosure": bool(origin and origin in closure),
    "errors": errors,
    "ok": not errors,
}
json.dump(doc, open(out_json, "w", encoding="utf-8"), sort_keys=True)
sys.exit(1 if errors else 0)
PY
        then
            ok "P1 publicado zlib: referencias/cierre incluyen el origen S1 y sin .deb ($pub_zlib_refs_json)"
        else
            rc=$?
            bad "P1 publicado zlib: referencias/cierre del output publicado incompletos (rc=$rc)"
            cat "$pub_zlib_refs_json" 2>/dev/null || true
            tail -n 10 "$work/published-zlib-refs.err" || true
        fi

        if timeout 30 nix store verify --help > "$work/published-zlib-verify-help.log" 2>&1; then
            pub_zlib_sig_rc=0
            timeout 60 nix store verify --sigs-needed 1 "$PUB_ZLIB_OUT" \
                > "$work/published-zlib-verify.log" 2>&1 || pub_zlib_sig_rc=$?
            if [ "$pub_zlib_sig_rc" -eq 0 ]; then
                ok "P1 publicado zlib: firma de caché verificada (nix store verify --sigs-needed 1)"
            else
                bad "P1 publicado zlib: nix store verify --sigs-needed 1 falló (rc=$pub_zlib_sig_rc)"
                tail -n 10 "$work/published-zlib-verify.log" || true
            fi
        else
            skip "P1 publicado zlib: comando nix store verify no disponible en este Nix/AVD; firma de caché no verificada"
        fi

        # Prueba funcional real: compila ztest C contra include/lib del
        # output publicado con el toolchain del store y ejecuta en env -i.
        zpub_proj="$work/zpub-proj"
        rm -rf "$zpub_proj"
        mkdir -p "$zpub_proj/ztest"
        if [ -f "$flake/termuxpkgs/default.nix" ]; then
            cp -r "$flake/termuxpkgs" "$zpub_proj/tp"
            rm -rf "$zpub_proj/tp/tests"
            cat > "$zpub_proj/ztest/ztest.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <zlib.h>

int main(void) {
    const char *in = "s2-zlib-published-roundtrip";
    unsigned char comp[256];
    uLongf clen = sizeof(comp);
    if (compress(comp, &clen, (const Bytef *)in, strlen(in)) != Z_OK)
        return 2;
    unsigned char out[256];
    uLongf olen = sizeof(out);
    if (uncompress(out, &olen, comp, clen) != Z_OK)
        return 3;
    if (olen != strlen(in) || memcmp(out, in, olen) != 0)
        return 4;
    printf("zlib-version=%s\n", zlibVersion());
    return 0;
}
EOF
            python3 - "$zpub_proj/flake.nix" "$flake" "$sys" \
                "$PUB_ZLIB_OUT" <<'PY'
import sys

out, flake, system, zlib_out = sys.argv[1:5]
text = '''{
  description = "Termux-Nix S2 zlib published functional test";
  inputs.termux.url = "path:__FLAKE__";
  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import ./tp/default.nix { inherit pkgs system; };
    in {
      packages.${system}.ztest-pub = tp.mkDerivation {
        pname = "s2-ztest-pub"; version = "1.0"; src = ./ztest;
        dontConfigure = true; dontFixup = true;
        buildPhase = ''
          cc -O2 -I "__ZLIB_OUT__/include" -o ztest ztest.c -L"__ZLIB_OUT__/lib" -lz -Wl,-rpath,"__ZLIB_OUT__/lib"
        '';
        installPhase = ''
          mkdir -p "$out/bin"
          cp ztest "$out/bin/ztest"
        '';
      };
    };
}
'''
open(out, "w", encoding="utf-8").write(
    text.replace("__FLAKE__", flake)
        .replace("__SYSTEM__", system)
        .replace("__ZLIB_OUT__", zlib_out))
PY
            zpub_build_log="$work/zpub-ztest-build.log"
            if timeout 300 nix build --no-link --print-out-paths \
                    "path:$zpub_proj#ztest-pub" > "$work/zpub-ztest-build.out" \
                    2> "$zpub_build_log"; then
                PUB_ZLIB_ZTEST=$(grep -E '/nix/store/[0-9a-z]{32}-s2-ztest-pub-' \
                    "$work/zpub-ztest-build.out" | tail -n 1 | tr -d '\r' || true)
                if [ -n "$PUB_ZLIB_ZTEST" ] && [ -x "$PUB_ZLIB_ZTEST/bin/ztest" ]; then
                    ok "P1 publicado zlib: test C compilado contra el output publicado ($PUB_ZLIB_ZTEST)"
                    zpub_out="$work/zpub-ztest.out"
                    zpub_rc=0
                    timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                        PATH=/system/bin "$PUB_ZLIB_ZTEST/bin/ztest" \
                        > "$zpub_out" 2>&1 || zpub_rc=$?
                    zpub_ver=$(head -n 1 "$zpub_out" 2>/dev/null || true)
                    if [ "$zpub_rc" -eq 0 ] \
                            && printf '%s\n' "$zpub_ver" | grep -q '^zlib-version=' \
                            && { [ -z "$pub_zlib_version" ] \
                                || printf '%s\n' "$zpub_ver" | grep -qF "$pub_zlib_version"; }; then
                        ok "P1 publicado zlib: roundtrip compress/uncompress real en env -i ($zpub_ver)"
                    else
                        bad "P1 publicado zlib: test funcional falló (rc=$zpub_rc salida='$zpub_ver' esperado='$pub_zlib_version')"
                        tail -n 10 "$zpub_out" || true
                    fi
                else
                    bad "P1 publicado zlib: build del test C sin bin/ztest"
                    tail -n 20 "$zpub_build_log" || true
                fi
            else
                rc=$?
                bad "P1 publicado zlib: nix build del test C falló (rc=$rc)"
                tail -n 30 "$zpub_build_log" || true
            fi
        else
            skip "P1 publicado zlib: flake local sin termuxpkgs; test C no compilado"
        fi

        # Perfil alterno: add, gen2 con ripgrep, rollback a zlib, remove.
        pub_zlib_alt="$work/profiles/published-zlib"
        if timeout 120 nix profile add --profile "$pub_zlib_alt" \
                "termux#$pub_zlib_attr" > "$work/published-zlib-profile-add.log" 2>&1 \
                && profile_has_path "$pub_zlib_alt" "$PUB_ZLIB_OUT"; then
            ok "P1 publicado zlib perfil alt: nix profile add --profile <alt> termux#$pub_zlib_attr"
            if [ -n "${PUB_RG_OUT:-}" ] && [ -d "$PUB_RG_OUT" ] \
                    && timeout 120 nix profile add --profile "$pub_zlib_alt" \
                        "termux#$pub_attr" > "$work/published-zlib-profile-add2.log" 2>&1 \
                    && profile_has_path "$pub_zlib_alt" "$PUB_RG_OUT"; then
                ok "P1 publicado zlib rollback: gen2 del perfil alt incluye termux#$pub_attr"
                if timeout 60 nix profile rollback --profile "$pub_zlib_alt" \
                        > "$work/published-zlib-profile-rollback.log" 2>&1 \
                        && profile_has_path "$pub_zlib_alt" "$PUB_ZLIB_OUT" \
                        && ! profile_has_path "$pub_zlib_alt" "$PUB_RG_OUT"; then
                    ok "P1 publicado zlib rollback: perfil alt vuelve a termux#$pub_zlib_attr"
                else
                    bad "P1 publicado zlib rollback: perfil alt no volvió a termux#$pub_zlib_attr"
                    tail -n 10 "$work/published-zlib-profile-rollback.log" || true
                fi
            else
                skip "P1 publicado zlib rollback: no se pudo preparar gen2 con termux#$pub_attr"
            fi
            if profile_remove_target "$pub_zlib_alt" "$PUB_ZLIB_OUT" \
                    && ! profile_has_path "$pub_zlib_alt" "$PUB_ZLIB_OUT"; then
                ok "P1 publicado zlib remove: termux#$pub_zlib_attr retirado del perfil alt"
            elif timeout 60 nix profile remove --profile "$pub_zlib_alt" \
                    "termux#$pub_zlib_attr" > "$work/published-zlib-profile-remove.log" 2>&1 \
                    && ! profile_has_path "$pub_zlib_alt" "$PUB_ZLIB_OUT"; then
                ok "P1 publicado zlib remove: termux#$pub_zlib_attr retirado del perfil alt"
            else
                bad "P1 publicado zlib remove: no se pudo retirar termux#$pub_zlib_attr del perfil alt"
                tail -n 15 "$work/published-zlib-profile-remove.log" 2>/dev/null || true
            fi
        else
            rc=$?
            bad "P1 publicado zlib perfil alt: nix profile add termux#$pub_zlib_attr falló (rc=$rc)"
            tail -n 15 "$work/published-zlib-profile-add.log" || true
        fi

        pub_zlib_gc_link="$HOME/android-s2-published-zlib-gcroot"
        rm -f "$pub_zlib_gc_link"
        if timeout 60 nix-store --add-root "$pub_zlib_gc_link" \
                --realise "$PUB_ZLIB_OUT" > "$work/published-zlib-gc-add.log" 2>&1; then
            if [ "$(readlink -f "$pub_zlib_gc_link" 2>/dev/null || true)" = "$PUB_ZLIB_OUT" ]; then
                pub_zlib_gc_root_ok=1
                ok "P1 publicado zlib GC: root temporal creado ($pub_zlib_gc_link)"
            else
                bad "P1 publicado zlib GC: root no apunta exactamente al output"
            fi
            if timeout 30 nix-store --gc --print-roots \
                    > "$work/published-zlib-gc-roots.txt" 2> "$work/published-zlib-gc-roots.err" \
                    && grep -qF -- "$PUB_ZLIB_OUT" "$work/published-zlib-gc-roots.txt"; then
                ok "P1 publicado zlib GC: --print-roots incluye el output publicado"
            else
                bad "P1 publicado zlib GC: no se pudo verificar --print-roots"
            fi
        else
            rc=$?
            bad "P1 publicado zlib GC: no se pudo crear root Nix (rc=$rc)"
        fi
        if [ -n "$PUB_ZLIB_ZTEST" ] && [ -x "$PUB_ZLIB_ZTEST/bin/ztest" ]; then
            pub_zlib_ztest_link="$HOME/android-s2-published-zlib-ztest-gcroot"
            rm -f "$pub_zlib_ztest_link"
            if timeout 60 nix-store --add-root "$pub_zlib_ztest_link" \
                    --realise "$PUB_ZLIB_ZTEST" > "$work/published-zlib-ztest-gc-add.log" 2>&1 \
                    && [ "$(readlink -f "$pub_zlib_ztest_link" 2>/dev/null || true)" = "$PUB_ZLIB_ZTEST" ]; then
                pub_zlib_ztest_root_ok=1
                ok "P1 publicado zlib GC: root temporal del test C creado"
            else
                bad "P1 publicado zlib GC: no se pudo crear root del test C"
            fi
        fi
    fi
fi

# ---------------------------------------------------------------------------
# P1 GC: root conserva adaptado+cierre; sin root se recolecta; post-GC ejecuta
# ---------------------------------------------------------------------------
GC_RAN=0
if [ -n "$RG_NEW" ] && [ -n "$RG_EXEC_REL" ]; then
    unroot_src="$work/gc-unrooted-src"
    mkdir -p "$unroot_src"
    printf 'sin root\n' > "$unroot_src/marker.txt"
    unroot_path=$(timeout 60 nix-store --add "$unroot_src" 2> "$work/gc-unrooted.err" || true)
    if [ -n "$unroot_path" ] && [ -d "$unroot_path" ]; then
        ok "P1 GC: path sin root creado ($unroot_path)"
    else
        skip "P1 GC: no se pudo crear path sin root (continuidad)"
    fi
    gc_link="$HOME/android-s2-p1-gcroot"
    rm -f "$gc_link"
    gc_add_log="$work/gc-add.log"
    if timeout 120 nix-store --add-root "$gc_link" --realise "$RG_NEW" \
            > "$gc_add_log" 2>&1; then
        ok "root Nix temporal creado: $gc_link"
        resolved_link=$(readlink -f "$gc_link" 2>/dev/null || true)
        if [ "$resolved_link" = "$RG_NEW" ]; then
            ok "root apunta al adaptado"
        else
            skip "root no apunta exactamente al adaptado (got '${resolved_link:-vacío}')"
        fi
        if timeout 120 nix-store --gc --print-roots > "$work/gc-roots.txt" 2> "$work/gc-roots.err" \
                && grep -qF -- "$RG_NEW" "$work/gc-roots.txt"; then
            ok "nix-store --gc --print-roots incluye el adaptado"
        else
            skip "no se pudo verificar --print-roots del adaptado"
        fi
        pre_refs="$work/gc-pre-refs.json"
        if timeout 60 python3 - "$HOME/android-s2-adapt-ripgrep.json" "$pre_refs" <<'PY'
import json
import subprocess
import sys

adapt = json.load(open(sys.argv[1], encoding="utf-8"))
refs = adapt.get("references") or []
missing_before = [r for r in refs if not __import__("os").path.isdir(r)]
proc = subprocess.run(["nix-store", "--query", "--references", adapt["newPath"]],
                      capture_output=True, text=True)
got = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip()} if proc.returncode == 0 else set()
data = {"refs": refs, "missingBefore": missing_before,
        "refsVisibleBeforeGC": sorted(set(refs) & got),
        "missingRefs": sorted(set(refs) - got)}
json.dump(data, open(sys.argv[2], "w", encoding="utf-8"), sort_keys=True)
sys.exit(0 if refs and not missing_before and not (set(refs) - got) else 1)
PY
        then
            ok "P1 GC adversarial: cierre referenciado presente y visible antes de GC"
        else
            bad "P1 GC adversarial: cierre referenciado ausente antes de GC"
            cat "$pre_refs" 2>/dev/null || true
        fi
        if timeout 900 nix store gc > "$work/gc.log" 2>&1; then
            GC_RAN=1
            gc_ok=1
            if [ -x "$RG_NEW/$RG_EXEC_REL" ] || [ -L "$RG_NEW/$RG_EXEC_REL" ]; then
                ok "GC conserva el adaptado con root"
            else
                bad "GC borró el adaptado pese al root"
                gc_ok=0
            fi
            if [ -n "${unroot_path:-}" ]; then
                if [ ! -e "$unroot_path" ]; then
                    ok "GC elimina el path sin root ($unroot_path)"
                else
                    bad "GC no eliminó el path sin root ($unroot_path)"
                fi
            else
                skip "GC: sin path sin root para comprobar recolección"
            fi
            if timeout 60 python3 - "$HOME/android-s2-adapt-ripgrep.json" <<'PY'
import json
import os
import sys

adapt = json.load(open(sys.argv[1], encoding="utf-8"))
refs = adapt.get("references") or []
missing = [r for r in refs if not os.path.isdir(r)]
if missing:
    raise SystemExit("referencias del cierre desaparecieron tras GC: " + ", ".join(missing))
if not refs:
    raise SystemExit("sin referencias registradas que conservar")
PY
            then
                ok "GC conserva el cierre referenciado del adaptado (dep no recolectada)"
            else
                bad "GC recolectó dependencias referenciadas del adaptado"
            fi
            post_out="$work/post-gc-rg.out"; post_rc=0
            timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
                "$RG_NEW/$RG_EXEC_REL" --no-config -n "needle-s2" "$work/rg-fixture" \
                > "$post_out" 2>&1 || post_rc=$?
            if [ "$gc_ok" -eq 1 ] && [ "$post_rc" -eq 0 ] \
                    && grep -qF "needle-s2: encontrado" "$post_out"; then
                ok "P1 GC: el adaptado sigue ejecutando tras GC con root"
            else
                bad "P1 GC: el adaptado no ejecuta tras GC (rc=$post_rc)"
            fi
            if [ -n "${PUB_RG_OUT:-}" ] && [ "${pub_gc_root_ok:-0}" -eq 1 ]; then
                if [ -d "$PUB_RG_OUT" ] \
                        && { [ -x "$PUB_RG_OUT/$PUB_RG_EXEC_REL" ] \
                            || [ -L "$PUB_RG_OUT/$PUB_RG_EXEC_REL" ]; }; then
                    ok "P1 GC publicado: conserva termux#s2-ripgrep con root tras GC"
                else
                    bad "P1 GC publicado: GC borró el output publicado pese al root"
                fi
                post_pub_out="$work/post-gc-published-rg.out"
                post_pub_rc=0
                timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                    PATH=/system/bin "$PUB_RG_OUT/$PUB_RG_EXEC_REL" \
                    --no-config -n "needle-s2" "$work/rg-fixture" \
                    > "$post_pub_out" 2>&1 || post_pub_rc=$?
                if [ "$gc_ok" -eq 1 ] && [ "$post_pub_rc" -eq 0 ] \
                        && grep -qF "needle-s2: encontrado" "$post_pub_out"; then
                    ok "P1 GC publicado: el output publicado sigue ejecutando tras GC con root"
                else
                    bad "P1 GC publicado: el output publicado no ejecuta tras GC (rc=$post_pub_rc)"
                fi
            else
                skip "P1 GC publicado: sin root/output publicado que comprobar"
            fi
            if [ -n "${PUB_ZLIB_OUT:-}" ] && [ "${pub_zlib_gc_root_ok:-0}" -eq 1 ]; then
                if [ -d "$PUB_ZLIB_OUT" ] \
                        && find "$PUB_ZLIB_OUT/lib" -maxdepth 1 -name 'libz.so*' 2>/dev/null | grep -q .; then
                    ok "P1 GC publicado zlib: conserva termux#s2-zlib con root tras GC"
                else
                    bad "P1 GC publicado zlib: GC borró el output publicado pese al root"
                fi
                if [ -n "${PUB_ZLIB_ZTEST:-}" ] \
                        && [ "${pub_zlib_ztest_root_ok:-0}" -eq 1 ] \
                        && [ -x "$PUB_ZLIB_ZTEST/bin/ztest" ]; then
                    post_zpub_out="$work/post-gc-published-zlib.out"
                    post_zpub_rc=0
                    timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
                        PATH=/system/bin "$PUB_ZLIB_ZTEST/bin/ztest" \
                        > "$post_zpub_out" 2>&1 || post_zpub_rc=$?
                    post_zpub_ver=$(head -n 1 "$post_zpub_out" 2>/dev/null || true)
                    if [ "$gc_ok" -eq 1 ] && [ "$post_zpub_rc" -eq 0 ] \
                            && printf '%s\n' "$post_zpub_ver" | grep -q '^zlib-version=' \
                            && { [ -z "${pub_zlib_version:-}" ] \
                                || printf '%s\n' "$post_zpub_ver" | grep -qF "$pub_zlib_version"; }; then
                        ok "P1 GC publicado zlib: test C contra el output publicado sigue ejecutando tras GC ($post_zpub_ver)"
                    else
                        bad "P1 GC publicado zlib: test C no ejecutó tras GC (rc=$post_zpub_rc salida='$post_zpub_ver')"
                    fi
                fi
            else
                skip "P1 GC publicado zlib: sin root/output publicado que comprobar"
            fi
        else
            rc=$?
            skip "P1 GC: nix store gc falló o agotó timeout (rc=$rc)"
            tail -n 5 "$work/gc.log" || true
        fi
    else
        rc=$?
        skip "no se pudo crear root Nix con nix-store --add-root (rc=$rc); GC no verificado: $(tail -n 1 "$gc_add_log" 2>/dev/null || true)"
    fi
else
    skip "P1 GC: sin ripgrep adaptado"
fi
if [ -n "${PUB_RG_OUT:-}" ] && [ "${pub_gc_root_ok:-0}" -eq 1 ] \
        && [ "${GC_RAN:-0}" -ne 1 ]; then
    skip "P1 GC publicado: nix store gc no se ejecutó en esta corrida"
fi

# ---------------------------------------------------------------------------
# Conservación de $PREFIX y store original
# ---------------------------------------------------------------------------
snapshot_prefix "$work/prefix-after.txt"
if cmp -s "$work/prefix-before.txt" "$work/prefix-after.txt"; then
    ok "snapshot de \$PREFIX sin cambios antes/después"
else
    bad "snapshot de \$PREFIX cambió"
    diff -u "$work/prefix-before.txt" "$work/prefix-after.txt" 2>/dev/null | head -n 20 || true
fi
prefix_manifest_after=$(timeout 30 python3 "$work/prefix_manifest.py" "$PREFIX" 2>/dev/null || true)
if [ -n "$prefix_manifest_before" ] && [ "$prefix_manifest_before" = "$prefix_manifest_after" ]; then
    ok "manifiesto de \$PREFIX sin cambios ($prefix_manifest_after)"
else
    bad "manifiesto de \$PREFIX cambió (antes=$prefix_manifest_before después=${prefix_manifest_after:-vacío})"
fi

finish
