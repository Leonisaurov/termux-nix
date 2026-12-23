#!/data/data/com.termux/files/usr/bin/bash
# M22.2: P1 focalizado en AVD x86_64 4 KiB sobre los artefactos S2 publicados
# (flake vigente termux#s2-*). NO declara verified-s2: solo emite evidencia
# PASS/FAIL/SKIP verificable. Requiere flake publicado con s2/packages.json.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
SELF_DIR=$(cd -- "$(dirname -- "$SELF")" && pwd)
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export HOME="$TERMUX_HOME" PREFIX

if [ "${S2_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$HOME" "$HOME/scripts" "$TMPDIR" 2>/dev/null || true
    # En MicroVM el harness se inyecta en usr/bin (dentro del prefijo que el
    # swap mueve a usr-n). Copiarlo a HOME (volumen persistente) permite el
    # re-exec de login tras instalar el bootstrap firmado.
    self_dir=${SELF%/*}; self_base=${SELF##*/}
    if [ "$SELF" != "$HOME/$self_base" ] \
            && cp -f "$SELF" "$HOME/$self_base" 2>/dev/null; then
        SELF="$HOME/$self_base"
    fi
    if [ ! -f "$HOME/android-full.sh" ] \
            && [ -f "$self_dir/android-full.sh" ]; then
        cp -f "$self_dir/android-full.sh" "$HOME/android-full.sh" 2>/dev/null || true
    fi
    if [ ! -f "$HOME/scripts/classify-autonomy.py" ] \
            && [ -f "$self_dir/classify-autonomy.py" ]; then
        cp -f "$self_dir/classify-autonomy.py" \
            "$HOME/scripts/classify-autonomy.py" 2>/dev/null || true
    fi
    SELF_DIR=$(cd -- "$(dirname -- "$SELF")" && pwd)
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        full=""
        for cand in "$HOME/android-full.sh" "$PREFIX/bin/android-full.sh"; do
            [ -f "$cand" ] && { full=$cand; break; }
        done
        [ -n "$full" ] || {
            echo "FAIL: falta android-full.sh"; echo "RESULTADO: FAILS=1"; exit 1; }
        if ! "$PREFIX/bin/bash" "$full" --install-only; then
            echo "FAIL: bootstrap falló"; echo "RESULTADO: FAILS=1"; exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        S2_M22_ATTRS="${S2_M22_ATTRS:-}" S2_KEEP_WORK="${S2_KEEP_WORK:-0}" \
        NIX_CONFIG="${NIX_CONFIG:-}" \
        M22_TCG_NIX_CONFIG="${M22_TCG_NIX_CONFIG:-0}" \
        ALLOW_NIX2176_RETRY="${ALLOW_NIX2176_RETRY:-0}" \
        S2_IN_LOGIN=1 "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
PARTIAL=0
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; FAIL=$((FAIL + 1)); }
finish() {
    _nix2176_summary
    if [ "$PARTIAL" = 1 ]; then
        printf 'RESULTADO: FAILS=%s (PARCIAL)\n' "$FAIL"
    else
        printf 'RESULTADO: FAILS=%s\n' "$FAIL"
    fi
    exit "$FAIL"
}
_nix2176_summary() {
    if [ -n "${NIX2176_RETRY_LOG:-}" ] && [ -s "$NIX2176_RETRY_LOG" ]; then
        local n=0 l
        while IFS= read -r l; do [ -n "$l" ] && n=$((n + 1)); done < "$NIX2176_RETRY_LOG"
        printf 'AVISO: NixOS/nix#2176 reintentos harness=%s (limite conocido Nix 2.36 upstream)\n' "$n"
        while IFS= read -r l; do printf 'AVISO-NIX2176: %s\n' "$l"; done < "$NIX2176_RETRY_LOG"
    fi
}

# Mitigacion de harness para NixOS/nix#2176 (Nix 2.36): builder `bash -c
# '...; coreutils'` puede recibir SIGKILL de Nix tras EOF prematuro de
# coreutils; se reintenta SOLO ese error textual (max 5), registrandolo.
setup_nix_retry_2176() {
    local dir=$1 attempts=${2:-5} real
    # Los reintentos son solo una protección diagnóstica explícita para
    # NixOS/nix#2176; en rc3 el fix de producto está en termuxpkgs y los gates
    # corren SIN wrapper salvo que se pida ALLOW_NIX2176_RETRY=1.
    if [ "${ALLOW_NIX2176_RETRY:-0}" != 1 ]; then
        export NIX2176_RETRY_LOG=""
        return 0
    fi
    real=$(command -v nix 2>/dev/null || true)
    [ -n "$real" ] || return 0
    mkdir -p "$dir" || return 0
    cat > "$dir/nix" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
_real="$real"
_attempts=$attempts
_attempt=1
while :; do
    _tmp="\${TMPDIR:-/data/data/com.termux/files/usr/tmp}"
    _err="\$_tmp/nix2176.\$\$.\$_attempt"
    "\$_real" "\$@" 2>"\$_err"
    _rc=\$?
    cat "\$_err" >&2
    if [ \$_rc -eq 0 ]; then rm -f "\$_err"; exit 0; fi
    if [ \$_attempt -lt \$_attempts ] \
            && grep -q "builder failed due to signal 9 (Killed)" "\$_err" \
            && grep -Eq "Cannot build '/[^']*termuxpkgs-(sysroot|resource-dir|cc-wrapper)\\.drv'" "\$_err"; then
        _drv=\$(grep -Eo "[^']*termuxpkgs-(sysroot|resource-dir|cc-wrapper)\\.drv" "\$_err" | head -n1)
        _msg="AVISO: NixOS/nix#2176 builder signal 9 (intento \$_attempt/\$_attempts; \${_drv:-drv}); reintentando"
        printf '%s\\n' "\$_msg" >&2
        if [ -n "\${NIX2176_RETRY_LOG:-}" ]; then
            printf '%s %s\\n' "\$(date -u +%Y-%m-%dT%H:%M:%SZ)" "\$_msg" >> "\$NIX2176_RETRY_LOG" 2>/dev/null || true
        fi
        rm -f "\$_err"
        _attempt=\$((_attempt + 1))
        sleep 1
        continue
    fi
    rm -f "\$_err"
    exit \$_rc
done
EOF
    chmod 755 "$dir/nix" || return 0
    case ":$PATH:" in
        *":$dir:"*) ;;
        *) PATH="$dir:$PATH"; export PATH ;;
    esac
    export NIX2176_RETRY_LOG="${NIX2176_RETRY_LOG:-$HOME/.nix2176-retry.log}"
    : > "$NIX2176_RETRY_LOG" 2>/dev/null || true
}

work="$HOME/android-s2-m22-work"
rm -rf "$work" 2>/dev/null || true
mkdir -p "$work" "$work/profiles"
setup_nix_retry_2176 "$work/nix-retry" 5
cleanup() { [ "${S2_KEEP_WORK:-0}" = 1 ] || rm -rf "$work" 2>/dev/null || true; }
trap cleanup EXIT

# Overrides de NIX_CONFIG solo para el MicroVM TCG (el workflow los activa
# con M22_TCG_NIX_CONFIG=1); AVD/Android real usan el nix.conf distribuido.
if [ -z "${NIX_CONFIG:-}" ] && [ "${M22_TCG_NIX_CONFIG:-0}" = 1 ]; then
    export NIX_CONFIG="http-connections = 2
max-substitution-jobs = 1
max-jobs = 1
http2 = false
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5"
fi

arch=$(uname -m)
sys="${arch}-android"
store="${NIX_STORE_DIR:-$PREFIX/nix/store}"
[ -d "$store" ] || { bad "store inexistente: $store"; finish; }
echo "== M22.2 S2 P1 en AVD: uid=$(id -u) arch=$arch"
echo "guest memoria: $(awk '/^(MemTotal|MemAvailable|SwapTotal):/{printf "%s=%s%s ",$1,$2,$3}' /proc/meminfo)"

if ! timeout 300 pkg update > "$HOME/android-m22-pkg-update.log" 2>&1; then
    bad "pkg update"
    tail -n 10 "$HOME/android-m22-pkg-update.log" || true
    finish
fi
ok "pkg update"

flake=""
for cand in "$PREFIX/nix/etc/current/termux-flake" "$PREFIX/nix/etc/termux-flake"; do
    if [ -f "$cand/flake.nix" ]; then flake=$cand; break; fi
done
[ -n "$flake" ] || { bad "flake local ausente"; finish; }
ok "flake local: $flake"
s2_json="$flake/s2-packages.json"
[ -f "$s2_json" ] || { bad "flake publicado sin s2-packages.json"; finish; }

# La receta publicada debe corresponder exactamente a la arquitectura y al
# sistema del dispositivo; nunca se acredita una arch con artefactos de otra.
if ! meta_err=$(timeout 30 python3 - "$s2_json" "$arch" "$sys" <<'PY' 2>&1
import json, sys
path, arch, system = sys.argv[1:4]
data = json.load(open(path, encoding="utf-8"))
if not isinstance(data, dict):
    raise SystemExit("s2-packages.json no es objeto")
if data.get("arch") != arch:
    raise SystemExit(f"arch publicado {data.get('arch')!r} != {arch!r}")
if data.get("system") != system:
    raise SystemExit(f"system publicado {data.get('system')!r} != {system!r}")
pkgs = data.get("packages")
if not isinstance(pkgs, dict):
    raise SystemExit("packages S2 ausente o inválido")
if len(pkgs) < 8:
    raise SystemExit(f"solo {len(pkgs)} paquetes S2 (<8)")
PY
); then
    bad "s2-packages.json incompatible: $meta_err"
    finish
fi
ok "s2-packages.json es para $arch/$sys y contiene >=8 paquetes"

classify=""
for cand in "$HOME/scripts/classify-autonomy.py" \
            "$PREFIX/bin/classify-autonomy.py" \
            "$SELF_DIR/classify-autonomy.py" \
            "$SELF_DIR/../scripts/classify-autonomy.py"; do
    [ -f "$cand" ] && { classify=$cand; break; }
done
[ -n "$classify" ] || { bad "falta classify-autonomy.py"; finish; }

mapfile -t expected_attrs < <(python3 - "$s2_json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
for attr in sorted((data.get("packages") or {}).keys()):
    print(attr)
PY
)
[ "${#expected_attrs[@]}" -ge 8 ] || {
    bad "s2-packages.json publica menos de 8 atributos"; finish; }
attrs=()
if [ -n "${S2_M22_ATTRS:-}" ]; then
    read -r -a attrs <<< "${S2_M22_ATTRS}"
    PARTIAL=1
else
    attrs=("${expected_attrs[@]}")
fi
expected_csv=$(printf '%s\n' "${expected_attrs[@]}" | sort -u | paste -sd, -)
attrs_csv=$(printf '%s\n' "${attrs[@]}" | sort -u | paste -sd, -)
if [ "$attrs_csv" != "$expected_csv" ]; then
    bad "conjunto probado difiere de s2-packages.json (esperado $expected_csv; recibido $attrs_csv); se marca PARCIAL"
    PARTIAL=1
fi

run_home="$work/run-home"; run_tmp="$work/run-tmp"
mkdir -p "$run_home" "$run_tmp"

# Snapshot de $PREFIX para comprobar inmutabilidad (excluye store dinámico).
prefix_snapshot() { # out
    (cd "$PREFIX" 2>/dev/null && \
        find . -path ./nix/store -prune -o -path ./tmp -prune -o \
            -path ./nix/var -prune -o -printf '%y %p %m\n' 2>/dev/null | sort) > "$1"
}
prefix_snapshot "$work/prefix-before.txt"

declare -A OUTS=()
for attr in "${attrs[@]}"; do
    info=$(timeout 30 python3 - "$s2_json" "$attr" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
p = (data.get("packages") or {}).get(sys.argv[2])
if not isinstance(p, dict):
    raise SystemExit(1)
print("\t".join([
    p.get("outPath", ""), p.get("origin", ""),
    str(p.get("version", "")), str((p.get("meta") or {}).get("autonomy", "")),
    str(p.get("expectedClass", "")), str(p.get("arch", "")),
    str(p.get("system", "")), p.get("name", ""),
    json.dumps(p.get("binding") or {}, sort_keys=True),
]))
PY
    ) || info=""
    if [ -z "$info" ]; then
        bad "$attr: ausente de s2-packages.json publicado"
        continue
    fi
    IFS=$'\t' read -r expected_out origin version autonomy expected_class \
        pkg_arch pkg_system pkg_name binding_json <<< "$info"
    echo "== $attr: expected=$expected_out origin=$origin version=$version autonomy=$autonomy"
    if [ -n "$expected_class" ] && [ "$expected_class" != "autonomous" ]; then
        bad "$attr: expectedClass inesperada '$expected_class'"
        continue
    fi
    if ! check_err=$(timeout 30 python3 - "$attr" "$arch" "$sys" \
            "$expected_out" "$version" "$autonomy" "$pkg_arch" "$pkg_system" \
            "$pkg_name" "$binding_json" <<'PY' 2>&1
import json, sys
(attr, arch, system, out, version, autonomy, p_arch, p_sys,
 name, binding_raw) = sys.argv[1:11]
reasons = []
if p_arch != arch:
    reasons.append(f"arch del paquete {p_arch!r} != {arch!r}")
if p_sys != system:
    reasons.append(f"system del paquete {p_sys!r} != {system!r}")
if not out.startswith("/") or not out.endswith(f"-{arch}"):
    reasons.append(f"outPath no termina en -{arch}: {out!r}")
if name and not name.endswith(f"-{arch}"):
    reasons.append(f"name no termina en -{arch}: {name!r}")
try:
    binding = json.loads(binding_raw)
except Exception:
    binding = None
if not isinstance(binding, dict):
    reasons.append("binding no es objeto")
    binding = {}
if binding:
    if binding.get("arch") != arch:
        reasons.append(f"binding.arch {binding.get('arch')!r} != {arch!r}")
    if binding.get("outPath") != out:
        reasons.append("binding.outPath no coincide con outPath")
    if binding.get("version") != version:
        reasons.append("binding.version no coincide con la versión")
if autonomy == "verified-s2":
    for field in ("outPath", "narHash", "arch", "version", "recipeHash",
                  "transformHash", "scripts", "tools"):
        if not binding.get(field):
            reasons.append(f"verified-s2 sin binding.{field}")
if reasons:
    print("; ".join(reasons))
    raise SystemExit(1)
PY
    ); then
        bad "$attr: identidad/arch/binding inválidos: $check_err"
        continue
    fi
    ok "$attr: identidad arch/system/outPath/binding coherente ($arch)"
    eval_out=$(timeout 30 nix eval --raw "termux#$attr.outPath" 2>"$work/eval-$attr.err" || true)
    if [ -n "$eval_out" ] && [ "$eval_out" = "$expected_out" ]; then
        ok "$attr: nix eval outPath coincide ($eval_out)"
    else
        bad "$attr: nix eval outPath '${eval_out:-vacío}' != '${expected_out:-vacío}'"
        continue
    fi
    build_log="$work/build-$attr.log"
    if timeout 300 nix build --no-link --print-out-paths "termux#$attr" > "$build_log" 2>&1; then
        # Anclar al inicio: stderr (copying path...) puede reordenarse al
        # capturarse/reproducirse con el wrapper NixOS/nix#2176; stdout de
        # --print-out-paths es una ruta absoluta sola al inicio de línea.
        built=$(grep -E '^/[^ ]*nix/store/[0-9a-z]{32}-' "$build_log" | tail -n 1 | tr -d '\r' || true)
        if [ "$built" = "$expected_out" ] && [ -d "$built" ]; then
            ok "$attr: nix build publicado -> $built"
            OUTS[$attr]=$built
        else
            bad "$attr: nix build devolvió '${built:-vacío}' != '$expected_out'"
            continue
        fi
    else
        bad "$attr: nix build falló (rc=$?)"
        tail -n 15 "$build_log" || true
        continue
    fi
    out=${OUTS[$attr]}

    if elf_err=$(timeout 60 python3 - "$out" "$arch" <<'PY' 2>&1
import os, struct, sys
root, arch = sys.argv[1:3]
expected = {"x86_64": 62, "aarch64": 183}[arch]
count = 0
bad = []
for base, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
    for name in files:
        path = os.path.join(base, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                head = fh.read(20)
        except OSError as exc:
            bad.append(f"{path}: {exc}")
            continue
        if len(head) < 20 or head[:4] != b"\x7fELF":
            continue
        count += 1
        endian = "<" if head[5] == 1 else ">"
        machine = struct.unpack(endian + "H", head[18:20])[0]
        if machine != expected:
            bad.append(f"{path}: e_machine={machine} != {expected}")
if count == 0:
    bad.append("sin ficheros ELF en el output")
if bad:
    print("; ".join(bad[:4]))
    raise SystemExit(1)
print(count)
PY
    ); then
        ok "$attr: $elf_err ELF reales de arquitectura $arch"
    else
        bad "$attr: ELF/arquitectura inválidos: $elf_err"
    fi

    if timeout 60 nix store verify --sigs-needed 1 "$out" > "$work/sig-$attr.log" 2>&1; then
        ok "$attr: firma de cache verificada (--sigs-needed 1)"
    else
        bad "$attr: nix store verify --sigs-needed 1 falló"
        tail -n 5 "$work/sig-$attr.log" || true
    fi

    if timeout 90 python3 "$classify" --root "$out" --json > "$work/class-$attr.json" 2> "$work/class-$attr.err"; then
        cls=$(python3 - "$work/class-$attr.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
r = (d.get("results") or [{}])[0]
print(r.get("class", ""))
PY
)
        if [ "$cls" = "autonomous" ]; then
            ok "$attr: clasificación real del output publicado = autonomous"
        else
            bad "$attr: clasificación real '$cls' != autonomous"
        fi
    else
        bad "$attr: classify-autonomy.py falló sobre $out"
        tail -n 5 "$work/class-$attr.err" || true
    fi

    origin_out=$(timeout 30 nix eval --raw "termux#$origin.outPath" 2>/dev/null || true)
    refs_json="$work/refs-$attr.json"
    if timeout 90 python3 - "$out" "$origin_out" "$refs_json" "${nix_store_bin:-nix-store}" <<'PY'
import json, subprocess, sys
out, origin, out_json, nix_store = sys.argv[1:5]
def run(args):
    p = subprocess.run(args, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr
rc, ro, re_ = run([nix_store, "-q", "--references", out])
refs = sorted({l.strip() for l in ro.splitlines() if l.strip()}) if rc == 0 else []
rc2, co, ce = run([nix_store, "-q", "--requisites", out])
closure = sorted({l.strip() for l in co.splitlines() if l.strip()}) if rc2 == 0 else []
errors = []
if rc != 0: errors.append("nix-store -q --references falló")
if not origin: errors.append("origen S1 no resuelto")
elif origin not in refs: errors.append("origen S1 ausente de referencias directas")
if rc2 != 0 or not closure: errors.append("cierre nix-store -q --requisites vacío/falló")
if origin and origin not in closure: errors.append("origen S1 ausente del cierre")
if any(p.endswith(".deb") for p in set(refs + closure)):
    errors.append("referencias .deb inesperadas")
json.dump({"outPath": out, "origin": origin, "references": refs,
           "closureCount": len(closure), "errors": errors, "ok": not errors},
          open(out_json, "w", encoding="utf-8"), sort_keys=True)
sys.exit(1 if errors else 0)
PY
    then
        ok "$attr: referencias/cierre incluyen origen S1 y sin .deb"
    else
        bad "$attr: referencias/cierre incompletos"
        cat "$refs_json" 2>/dev/null || true
    fi
done

# ---------------------------------------------------------------------------
# Pruebas funcionales CLI (env -i, PATH=/system/bin, solo cierre store)
# ---------------------------------------------------------------------------
cli_run() { # bin args...
    local bin=$1; shift
    timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin "$bin" "$@"
}

if [ -n "${OUTS[s2-pigz]:-}" ]; then
    out=${OUTS[s2-pigz]}
    printf 'm22-pigz-roundtrip-data\n%.0s' 1 2 3 4 5 > "$work/pigz.in"
    if cli_run "$out/bin/pigz" -c "$work/pigz.in" > "$work/pigz.gz" 2> "$work/pigz.err" \
            && [ "$(head -c 2 "$work/pigz.gz" | od -An -tx1 | tr -d ' \n')" = "1f8b" ] \
            && cli_run "$out/bin/pigz" -dc "$work/pigz.gz" > "$work/pigz.out" 2>> "$work/pigz.err" \
            && cmp -s "$work/pigz.in" "$work/pigz.out"; then
        ok "s2-pigz: gzip real ida/vuelta (magic 1f8b y contenido idéntico)"
    else
        bad "s2-pigz: roundtrip falló"; tail -n 5 "$work/pigz.err" || true
    fi
fi

if [ -n "${OUTS[s2-brotli]:-}" ]; then
    out=${OUTS[s2-brotli]}
    if cli_run "$out/bin/brotli" -c "$work/pigz.in" > "$work/brotli.br" 2> "$work/brotli.err" \
            && [ -s "$work/brotli.br" ] \
            && cli_run "$out/bin/brotli" -dc "$work/brotli.br" > "$work/brotli.out" 2>> "$work/brotli.err" \
            && cmp -s "$work/pigz.in" "$work/brotli.out"; then
        ok "s2-brotli: compresión/descompresión real roundtrip"
    else
        bad "s2-brotli: roundtrip falló"; tail -n 5 "$work/brotli.err" || true
    fi
fi

if [ -n "${OUTS[s2-zip]:-}" ]; then
    out=${OUTS[s2-zip]}
    rm -rf "$work/zipfix" && mkdir -p "$work/zipfix/sub"
    printf 'zipped-m22-a\n' > "$work/zipfix/a.txt"
    printf 'zipped-m22-b\n' > "$work/zipfix/sub/b.txt"
    if (cd "$work/zipfix" && timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
            PATH=/system/bin "$out/bin/zip" -q -r archive.zip a.txt sub) \
            > "$work/zip.log" 2>&1 \
            && [ -s "$work/zipfix/archive.zip" ] \
            && cli_run "$out/bin/zip" -sf "$work/zipfix/archive.zip" \
                > "$work/zip-list.out" 2>> "$work/zip.log" \
            && grep -q 'a.txt' "$work/zip-list.out" \
            && grep -q 'sub/b.txt' "$work/zip-list.out"; then
        ok "s2-zip: archivo zip real creado y listado con sus dos entradas"
    else
        bad "s2-zip: operación zip falló"; tail -n 8 "$work/zip.log" || true
    fi
fi

if [ -n "${OUTS[s2-dos2unix]:-}" ]; then
    out=${OUTS[s2-dos2unix]}
    printf 'linea1\r\nlinea2\r\n' > "$work/dos.txt"
    if cli_run "$out/bin/dos2unix" -q "$work/dos.txt" > "$work/dos.log" 2>&1 \
            && [ "$(python3 -c 'import sys;d=open(sys.argv[1],"rb").read();print("ok" if d==b"linea1\nlinea2\n" else "bad")' "$work/dos.txt")" = ok ]; then
        ok "s2-dos2unix: conversión CRLF->LF real verificada"
    else
        bad "s2-dos2unix: conversión falló"; tail -n 5 "$work/dos.log" || true
    fi
fi

# ---------------------------------------------------------------------------
# Pruebas funcionales C para bibliotecas (compiladas con termuxpkgs del flake)
# ---------------------------------------------------------------------------
tp_src=""
if [ -f "$flake/termuxpkgs/default.nix" ]; then
    tp_src="$flake/termuxpkgs"
elif [ -f "$HOME/android-m15-termuxpkgs/default.nix" ]; then
    tp_src="$HOME/android-m15-termuxpkgs"
fi
libs_ok=0
if [ -n "$tp_src" ] && [ -n "${OUTS[s2-liblzma]:-}" ] \
        && [ -n "${OUTS[s2-libbz2]:-}" ] && [ -n "${OUTS[s2-libexpat]:-}" ]; then
    proj="$work/ctests"
    rm -rf "$proj" && mkdir -p "$proj/lzma" "$proj/bz2" "$proj/expat"
    cp -r "$tp_src" "$proj/tp"; rm -rf "$proj/tp/tests"
    cat > "$proj/lzma/t.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <lzma.h>
int main(void) {
    const uint8_t in[] = "m22-liblzma-roundtrip-payload";
    uint8_t comp[512], dec[512];
    size_t cpos = 0, ipos = 0, dpos = 0;
    uint64_t memlimit = UINT64_MAX;
    lzma_ret r = lzma_easy_buffer_encode(6, LZMA_CHECK_CRC64, NULL,
        in, sizeof(in), comp, &cpos, sizeof(comp));
    if (r != LZMA_OK || cpos == 0) return 2;
    r = lzma_stream_buffer_decode(&memlimit, 0, NULL, comp, &ipos, cpos,
        dec, &dpos, sizeof(dec));
    if (r != LZMA_OK || dpos != sizeof(in) || memcmp(dec, in, sizeof(in)) != 0)
        return 3;
    printf("liblzma-roundtrip-ok cpos=%zu\n", cpos);
    return 0;
}
EOF
    cat > "$proj/bz2/t.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <bzlib.h>
int main(void) {
    const char *in = "m22-libbz2-roundtrip-payload";
    char comp[512], out[512];
    unsigned int clen = sizeof(comp), olen = sizeof(out);
    int r = BZ2_bzBuffToBuffCompress(comp, &clen, (char *)in,
        strlen(in) + 1, 9, 0, 30);
    if (r != BZ_OK || clen == 0) return 2;
    r = BZ2_bzBuffToBuffDecompress(out, &olen, comp, clen, 0, 0);
    if (r != BZ_OK || strcmp(out, in) != 0) return 3;
    printf("libbz2-roundtrip-ok clen=%u\n", clen);
    return 0;
}
EOF
    cat > "$proj/expat/t.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <expat.h>
int main(void) {
    XML_Parser p = XML_ParserCreate(NULL);
    const char *xml = "<root><v>m22</v></root>";
    if (!p) return 2;
    if (XML_Parse(p, xml, (int)strlen(xml), XML_TRUE) == XML_STATUS_ERROR) {
        XML_ParserFree(p); return 3;
    }
    printf("libexpat-parse-ok version=%s\n", XML_ExpatVersion());
    XML_ParserFree(p);
    return 0;
}
EOF
    python3 - "$proj/flake.nix" "$flake" "$sys" \
        "${OUTS[s2-liblzma]}" "${OUTS[s2-libbz2]}" "${OUTS[s2-libexpat]}" <<'PY'
import sys
out, flake, system, lzma, bz2, expat = sys.argv[1:7]
text = '''{
  description = "Termux-Nix M22 S2 library functional tests";
  inputs.termux.url = "path:__FLAKE__";
  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import ./tp/default.nix { inherit pkgs system; };
    in {
      packages.${system} = {
        lzma-test = tp.mkDerivation {
          pname = "s2-lzma-test"; version = "1.0"; src = ./lzma;
          dontConfigure = true; dontFixup = true;
          buildPhase = ''
            cc -O2 -I "__LZMA__/include" -o t t.c -L"__LZMA__/lib" -llzma -Wl,-rpath,"__LZMA__/lib"
          '';
          installPhase = ''mkdir -p "$out/bin"; cp t "$out/bin/t"'';
        };
        bz2-test = tp.mkDerivation {
          pname = "s2-bz2-test"; version = "1.0"; src = ./bz2;
          dontConfigure = true; dontFixup = true;
          buildPhase = ''
            cc -O2 -I "__BZ2__/include" -o t t.c -L"__BZ2__/lib" -lbz2 -Wl,-rpath,"__BZ2__/lib"
          '';
          installPhase = ''mkdir -p "$out/bin"; cp t "$out/bin/t"'';
        };
        expat-test = tp.mkDerivation {
          pname = "s2-expat-test"; version = "1.0"; src = ./expat;
          dontConfigure = true; dontFixup = true;
          buildPhase = ''
            cc -O2 -I "__EXPAT__/include" -o t t.c -L"__EXPAT__/lib" -lexpat -Wl,-rpath,"__EXPAT__/lib"
          '';
          installPhase = ''mkdir -p "$out/bin"; cp t "$out/bin/t"'';
        };
      };
    };
}
'''
open(out, "w", encoding="utf-8").write(
    text.replace("__FLAKE__", flake).replace("__SYSTEM__", system)
        .replace("__LZMA__", lzma).replace("__BZ2__", bz2)
        .replace("__EXPAT__", expat))
PY
    ctest_log="$work/ctest-build.log"
    if timeout 7200 nix build --no-link --print-out-paths \
            "path:$proj#lzma-test" "path:$proj#bz2-test" "path:$proj#expat-test" \
            > "$ctest_log" 2>&1; then
        libs_ok=1
        for pair in "liblzma:lzma-test:liblzma-roundtrip-ok" \
                    "libbz2:bz2-test:libbz2-roundtrip-ok" \
                    "libexpat:expat-test:libexpat-parse-ok"; do
            lib=${pair%%:*}; rest=${pair#*:}; name=${rest%%:*}; pat=${rest#*:}
            # Anclado a inicio de linea: ignora lineas stderr de copying path.
            bin=$(grep -E "^/[^ ]*nix/store/[0-9a-z]{32}-s2-${name}-" "$ctest_log" | tail -n 1 | tr -d '\r' || true)
            if [ -n "$bin" ] && [ -x "$bin/bin/t" ]; then
                runlog="$work/ctest-$lib.out"; rc=0
                timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
                    "$bin/bin/t" > "$runlog" 2>&1 || rc=$?
                if [ "$rc" -eq 0 ] && grep -qF "$pat" "$runlog"; then
                    ok "$lib: test C real enlazado al output S2 ($(head -n1 "$runlog"))"
                else
                    bad "$lib: test C falló (rc=$rc) $(head -n1 "$runlog" 2>/dev/null || true)"
                fi
            else
                bad "$lib: no se produjo binario de test C"
            fi
        done
    else
        bad "tests C de bibliotecas: nix build falló/agotó timeout"
        tail -n 25 "$ctest_log" || true
    fi
elif [ -n "${OUTS[s2-liblzma]:-}" ]; then
    bad "tests C: termuxpkgs no disponible en el flake publicado"
fi

# Perfil alterno + rollback/remove sobre un artefacto nuevo (si hay CLI).
prof_attr=""
for cand in s2-pigz s2-dos2unix s2-zip; do
    [ -n "${OUTS[$cand]:-}" ] && { prof_attr=$cand; break; }
done
if [ -n "$prof_attr" ]; then
    alt="$work/profiles/alt-m22"
    out=${OUTS[$prof_attr]}
    if timeout 120 nix profile add --profile "$alt" "$out" > "$work/prof-add.log" 2>&1; then
        ok "perfil alt M22: add $prof_attr ($out)"
        if [ -L "$alt" ] || [ -d "$alt" ]; then
            ok "perfil alt M22: perfil aislado creado ($alt)"
        fi
        if timeout 120 nix profile remove --profile "$alt" "$out" > "$work/prof-rem.log" 2>&1 \
                || timeout 120 nix profile remove --profile "$alt" "$prof_attr" > "$work/prof-rem.log" 2>&1; then
            ok "perfil alt M22: remove $prof_attr"
        else
            bad "perfil alt M22: remove falló"
            tail -n 8 "$work/prof-rem.log" || true
        fi
    else
        bad "perfil alt M22: nix profile add falló"
        tail -n 8 "$work/prof-add.log" || true
    fi
fi

# GC con root temporal conserva un output S2 nuevo; sin root se recolecta.
if [ -n "${OUTS[s2-liblzma]:-}" ]; then
    rootlink="$work/gcroot-liblzma"
    out=${OUTS[s2-liblzma]}
    if timeout 60 nix-store --add-root "$rootlink" --realise "$out" > "$work/gc-root.log" 2>&1; then
        if timeout 900 nix store gc > "$work/gc.log" 2>&1; then
            if [ -d "$out" ] && [ -e "$rootlink" ]; then
                ok "GC M22: conserva s2-liblzma con root temporal"
            else
                bad "GC M22: borró s2-liblzma pese al root"
            fi
        else
            bad "GC M22: nix store gc falló/agotó timeout"
        fi
    else
        bad "GC M22: no se pudo crear root"
    fi
else
    bad "GC M22: sin output s2-liblzma para probar GC"
fi

prefix_snapshot "$work/prefix-after.txt"
if cmp -s "$work/prefix-before.txt" "$work/prefix-after.txt"; then
    ok "snapshot de \$PREFIX sin cambios antes/después"
else
    bad "snapshot de \$PREFIX cambió"
    diff -u "$work/prefix-before.txt" "$work/prefix-after.txt" 2>/dev/null | head -n 20 || true
fi

finish
