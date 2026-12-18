#!/usr/bin/env bash
# Recolecta en UNA ejecución la información necesaria para validar Nix for
# Termux en un dispositivo Android real. No requiere root.
#
# Ejecutar con bash (Android no tiene /usr/bin/env): la APK oficial de
# Termux no es debuggable (propiedad upstream), así que NO usar run-as;
# transferir con
#   adb push scripts/device-validate.sh /data/local/tmp/device-validate.sh
# y copiar/ejecutar dentro de Termux con TX:
#   tx exec 'mkdir -p $HOME/b6-validate && cp /data/local/tmp/device-validate.sh $HOME/b6-validate/ && chmod 755 $HOME/b6-validate/device-validate.sh'
#   tx exec --timeout-ms 300000 'PREFIX=/data/data/com.termux/files/usr; TMPDIR=/data/data/com.termux/files/usr/tmp; PATH=/data/data/com.termux/files/usr/bin:/system/bin:/system/xbin:$PATH; export PREFIX TMPDIR PATH; bash $HOME/b6-validate/device-validate.sh --out $HOME/b6-validate/device-validate.txt'
# Uso local: bash device-validate.sh [--json] [--out FILE]
#
# No modifica el sistema: solo crea archivos temporales bajo $TMPDIR y los
# borra al finalizar. Pensado para adjuntar su salida a un informe.
# Las sondas de shebang usan python3 (os.execve directo, sin fallback de shell)
# con control negativo; sin python3 o sin ejecutor verificado reportan skip.
set -u

JSON=0
OUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --json) JSON=1; shift ;;
        --out)
            if [ $# -lt 2 ] || [ -z "$2" ]; then
                echo "error: --out requiere un archivo como argumento" >&2
                exit 2
            fi
            OUT="$2"; shift 2 ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        *) echo "opción desconocida: $1" >&2; exit 2 ;;
    esac
done

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
if [ -z "${TMPDIR:-}" ] || [ ! -d "$TMPDIR" ] || [ ! -w "$TMPDIR" ]; then
    TMPDIR="$PREFIX/tmp"
    if ! mkdir -p "$TMPDIR" 2>/dev/null || [ ! -w "$TMPDIR" ]; then
        echo "error: TMPDIR no utilizable y no se pudo crear $TMPDIR" >&2
        exit 1
    fi
fi
export TMPDIR
if ! WORK=$(mktemp -d "$TMPDIR/nix-validate.XXXXXX" 2>/dev/null); then
    echo "error: no se pudo crear un directorio temporal en $TMPDIR" >&2
    exit 1
fi
trap 'rm -rf "$WORK"' EXIT

SHEBANG_LIMIT_CAP=512

have() { command -v "$1" >/dev/null 2>&1; }
kv() { printf '%s=%s\n' "$1" "$2"; }
prop() { have getprop && getprop "$1" 2>/dev/null || true; }

info() {
    kv TERMUX_PREFIX "$PREFIX"
    kv PREFIX_REAL "$(readlink -f "$PREFIX" 2>/dev/null || echo '?')"
    kv ANDROID_SDK "$(prop ro.build.version.sdk)"
    kv ANDROID_RELEASE "$(prop ro.build.version.release)"
    kv ANDROID_ABI "$(prop ro.product.cpu.abi)"
    kv DEVICE_MODEL "$(prop ro.product.model)"
    kv DEVICE_MANUFACTURER "$(prop ro.product.manufacturer)"
    kv KERNEL "$(uname -r)"
    kv MACHINE "$(uname -m)"
    kv UID "$(id)"
    kv HOME "$HOME"
    kv SHELL "${SHELL:-}"
    kv PATH_MAX_DATA "$(getconf PATH_MAX /data 2>/dev/null || echo '?')"
    kv DISK_AVAILABLE "$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print $4 " KiB"}')"
    kv SELINUX "$(getenforce 2>/dev/null || cat /sys/fs/selinux/enforce 2>/dev/null || echo '?')"
    kv MOUNT_DATA "$(mount 2>/dev/null | grep -E ' /data ' | head -1)"
    kv TERMUX_TOOLS "$(have apt && apt-cache policy termux-tools 2>/dev/null | head -2 | tr '\n' ' ')"
}

probe_hardlink() {
    : > "$WORK/a"
    if ln "$WORK/a" "$WORK/b" 2>"$WORK/ln.err"; then
        echo "ok"
    else
        echo "denied: $(cat "$WORK/ln.err" | head -1)"
    fi
}

probe_exec() {
    local sh
    for sh in /system/bin/sh "$PREFIX/bin/sh"; do
        [ -x "$sh" ] || continue
        cp "$sh" "$WORK/exec-probe" 2>/dev/null || continue
        chmod 700 "$WORK/exec-probe"
        if "$WORK/exec-probe" -c 'exit 0' >/dev/null 2>&1; then
            echo "ok ($sh)"
        else
            echo "denied ($sh)"
        fi
        return
    done
    echo "skip: no hay shell para copiar"
}

probe_userns() {
    if have unshare; then
        if unshare -U true 2>"$WORK/u1.err"; then echo "user=ok"; else echo "user=denied: $(head -1 "$WORK/u1.err")"; fi
        if unshare -Urm true 2>"$WORK/u2.err"; then echo "user+mount=ok"; else echo "user+mount=denied: $(head -1 "$WORK/u2.err")"; fi
    elif have clang; then
        cat > "$WORK/u.c" <<'EOF'
#define _GNU_SOURCE
#include <sched.h>
#include <stdio.h>
#include <errno.h>
#include <string.h>
int main(void){ if(unshare(CLONE_NEWUSER|CLONE_NEWNS)==0){puts("ok");return 0;} printf("denied: %s\n",strerror(errno)); return 1; }
EOF
        if clang "$WORK/u.c" -o "$WORK/u" 2>"$WORK/u.err"; then
            echo "user+mount=$("$WORK/u")"
        else
            echo "skip: no se pudo compilar la sonda"
        fi
    else
        echo "skip: ni unshare ni clang"
    fi
}

probe_shebang() {
    local base="$WORK/shebang" p i script len shell
    if [ "${SHEBANG_EXECUTOR_OK:-0}" != 1 ]; then
        echo "skip: ejecutor directo no verificado (${SHEBANG_EXECUTOR:-?})"
        return
    fi
    shell=$(shebang_shell)
    if [ -z "$shell" ]; then
        echo "skip: no hay intérprete para la sonda"
        return
    fi
    mkdir -p "$base"
    p="$base"
    i=0
    while [ $(( ${#p} + 17 )) -le 280 ]; do
        p="$p/0123456789abcdef"
        i=$((i + 1))
    done
    mkdir -p "$p"
    ln -sf "$shell" "$p/sh"
    len=${#p}
    script="$WORK/shebang-script"
    printf '#!%s/sh\necho shebang-ok\n' "$p" > "$script"
    chmod +x "$script"
    if direct_exec_ok "$script" "shebang-ok"; then
        echo "ok (interpreter ${len} chars)"
    else
        echo "failed (interpreter ${len} chars)"
    fi
}

shebang_shell() {
    if [ -x /system/bin/sh ]; then
        printf '/system/bin/sh'
    elif [ -x /bin/sh ]; then
        # Host Linux sin /system/bin/sh; en el teléfono siempre es /system/bin/sh.
        printf '/bin/sh'
    elif [ -x "$PREFIX/bin/sh" ]; then
        printf '%s/bin/sh' "$PREFIX"
    fi
}

direct_exec_ok() {
    # Uso: direct_exec_ok SCRIPT [SALIDA_ESPERADA]
    # Ejecuta SCRIPT por execve directo desde python3 en un hijo (sin
    # /bin/sh, bash, env ni fallback POSIX de shell). Devuelve 0 solo si
    # execve tuvo exito y la salida coincide con SALIDA_ESPERADA.
    local script="$1" want="${2:-}"
    have python3 || return 1
    [ -x "$script" ] || return 1
    python3 - "$script" "$want" >/dev/null 2>&1 <<'PY'
import os, sys

script = sys.argv[1]
want = sys.argv[2] if len(sys.argv) > 2 else ""
r, w = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(r)
    try:
        os.dup2(w, 1)
        os.close(w)
        os.execve(script, [script], os.environ)
    except OSError:
        try:
            os.write(2, b"execve failed\n")
        except OSError:
            pass
        os._exit(127)
os.close(w)
out = b""
while True:
    chunk = os.read(r, 4096)
    if not chunk:
        break
    out += chunk
os.close(r)
_, status = os.waitpid(pid, 0)
ok = os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
if ok and out.decode("utf-8", "replace").strip() != want:
    ok = False
sys.exit(0 if ok else 1)
PY
}

init_shebang_executor() {
    local ctrl
    SHEBANG_EXECUTOR_OK=0
    if ! have python3; then
        SHEBANG_EXECUTOR="skip: python3 no disponible"
        return
    fi
    ctrl="$WORK/shebang-control-negative"
    printf '#!%s\necho ok\n' "/nonexistent-shebang-control/b6" > "$ctrl" 2>/dev/null || {
        SHEBANG_EXECUTOR="unavailable: no se pudo crear el control negativo"
        return
    }
    chmod +x "$ctrl" 2>/dev/null || {
        SHEBANG_EXECUTOR="unavailable: no se pudo marcar ejecutable el control negativo"
        return
    }
    if direct_exec_ok "$ctrl" "ok"; then
        SHEBANG_EXECUTOR="unavailable: el control negativo devolvio ok (posible fallback de shell)"
        return
    fi
    SHEBANG_EXECUTOR="direct:python3-os.execve (control negativo fallo como esperado)"
    SHEBANG_EXECUTOR_OK=1
}

find_store_bash() {
    local p
    local -a cands=()
    shopt -s nullglob
    cands=( "$PREFIX"/nix/store/*-termux-bash-*/bin/bash "$PREFIX"/nix/store/*-bash-*/bin/bash )
    shopt -u nullglob
    [ ${#cands[@]} -gt 0 ] || return 1
    for p in "${cands[@]}"; do
        if [ -x "$p" ]; then
            printf '%s' "$p"
            return 0
        fi
    done
    return 1
}

build_shebang_interp() {
    # Uso: build_shebang_interp BASE SHELL WANT_LEN
    # Crea bajo BASE un symlink ejecutable cuya ruta mida exactamente WANT_LEN
    # (sin escribir fuera de WORK) y devuelve esa ruta.
    local base="$1" shell="$2" want="$3" p fname flen interp
    p="$base"
    mkdir -p "$p" || return 1
    while [ $(( ${#p} + 34 )) -le "$want" ]; do
        p="$p/0123456789abcdef"
        mkdir -p "$p" || return 1
    done
    flen=$(( want - ${#p} - 1 ))
    [ "$flen" -ge 1 ] && [ "$flen" -le 255 ] || return 1
    printf -v fname '%*s' "$flen" ''
    fname=${fname// /x}
    interp="$p/$fname"
    [ "${#interp}" -eq "$want" ] || return 1
    ln -sf "$shell" "$interp" || return 1
    printf '%s' "$interp"
}

try_shebang_len() {
    local shell="$1" want="$2" interp script
    interp=$(build_shebang_interp "$WORK/lim" "$shell" "$want") || return 1
    [ "${#interp}" -eq "$want" ] || return 1
    script="$WORK/shebang-limit-script"
    printf '#!%s\necho ok\n' "$interp" > "$script" 2>/dev/null || return 1
    chmod +x "$script" 2>/dev/null || return 1
    direct_exec_ok "$script" "ok"
}

probe_shebang_limit() {
    # Longitud máxima de intérprete que el kernel ejecuta vía execve directo,
    # por búsqueda binaria sobre rutas sintéticas bajo $WORK (no toca el store).
    local shell base cap lo hi mid
    if [ "${SHEBANG_EXECUTOR_OK:-0}" != 1 ]; then
        echo "skip: ejecutor directo no verificado (${SHEBANG_EXECUTOR:-?})"
        return
    fi
    shell=$(shebang_shell)
    if [ -z "$shell" ]; then
        echo "skip: no hay /system/bin/sh, /bin/sh ni $PREFIX/bin/sh"
        return
    fi
    base="$WORK/lim"
    mkdir -p "$base" 2>/dev/null || { echo "skip: no se pudo crear $base"; return; }
    cap=$SHEBANG_LIMIT_CAP
    lo=$(( ${#base} + 2 ))
    if ! try_shebang_len "$shell" "$lo"; then
        echo "skip: no ejecuta por execve ni con intérprete de $lo chars"
        return
    fi
    if try_shebang_len "$shell" "$cap"; then
        echo "$cap"
        return
    fi
    hi=$cap
    while [ $(( hi - lo )) -gt 1 ]; do
        mid=$(( (lo + hi) / 2 ))
        if try_shebang_len "$shell" "$mid"; then
            lo=$mid
        else
            hi=$mid
        fi
    done
    echo "$lo"
}

SHEBANG_STORE_REAL_BASH=$(find_store_bash)
if [ -n "$SHEBANG_STORE_REAL_BASH" ]; then
    SHEBANG_STORE_TARGET="$SHEBANG_STORE_REAL_BASH"
else
    # Referencia realista sin tocar el store: mismo formato/longitud que
    # $PREFIX/nix/store/<32>-termux-bash-5.3.20-aarch64/bin/bash.
    SHEBANG_STORE_TARGET="$PREFIX/nix/store/00000000000000000000000000000000-termux-bash-5.3.20-aarch64/bin/bash"
fi
SHEBANG_STORE_LEN=${#SHEBANG_STORE_TARGET}

probe_shebang_store() {
    local interp shell script
    if [ "${SHEBANG_EXECUTOR_OK:-0}" != 1 ]; then
        echo "skip: ejecutor directo no verificado (${SHEBANG_EXECUTOR:-?})"
        return
    fi
    script="$WORK/shebang-store-script"
    if [ -n "$SHEBANG_STORE_REAL_BASH" ]; then
        interp="$SHEBANG_STORE_REAL_BASH"
        printf '#!%s\necho shebang-store-ok\n' "$interp" > "$script" 2>/dev/null || {
            echo "skip: no se pudo crear el script de sonda"
            return
        }
        chmod +x "$script" 2>/dev/null || {
            echo "skip: no se pudo marcar ejecutable el script de sonda"
            return
        }
        if direct_exec_ok "$script" "shebang-store-ok"; then
            echo "ok (real $interp, ${#interp} chars)"
        else
            echo "failed (real $interp, ${#interp} chars)"
        fi
        return
    fi
    shell=$(shebang_shell)
    if [ -z "$shell" ]; then
        echo "skip: sin termux-bash real en store ni /system/bin/sh ni /bin/sh ni $PREFIX/bin/sh (objetivo ${SHEBANG_STORE_LEN} chars)"
        return
    fi
    interp=$(build_shebang_interp "$WORK/sb" "$shell" "$SHEBANG_STORE_LEN") || {
        echo "skip: no se pudo construir ruta simulada de ${SHEBANG_STORE_LEN} chars"
        return
    }
    if [ "${#interp}" -ne "$SHEBANG_STORE_LEN" ]; then
        echo "skip: ruta simulada de ${#interp} chars != ${SHEBANG_STORE_LEN}"
        return
    fi
    printf '#!%s\necho shebang-store-ok\n' "$interp" > "$script" 2>/dev/null || {
        echo "skip: no se pudo crear el script de sonda"
        return
    }
    chmod +x "$script" 2>/dev/null || {
        echo "skip: no se pudo marcar ejecutable el script de sonda"
        return
    }
    if direct_exec_ok "$script" "shebang-store-ok"; then
        echo "ok (simulated $interp, ${#interp} chars; ref $SHEBANG_STORE_TARGET)"
    else
        echo "failed (simulated $interp, ${#interp} chars; ref $SHEBANG_STORE_TARGET)"
    fi
}

probe_nix() {
    if ! have nix; then
        echo "not-installed"
        return
    fi
    echo "version: $(nix --version 2>&1 | head -1)"
    nix doctor 2>&1 | head -20 || true
    for d in "$PREFIX/nix/store" "$PREFIX/nix/var/nix/db"; do
        [ -e "$d" ] && echo "$d: $([ -w "$d" ] && echo writable || echo not-writable)"
    done
    nix eval --expr '1+1' 2>&1 | head -1 || true
}

report() {
    local limit
    init_shebang_executor
    echo "== system =="
    info
    echo "== capabilities =="
    kv HARDLINK "$(probe_hardlink)"
    kv EXEC_FROM_APP_DATA "$(probe_exec)"
    echo "== user namespaces =="
    probe_userns
    kv SHEBANG_EXECUTOR "$SHEBANG_EXECUTOR"
    kv SHEBANG_LONG "$(probe_shebang)"
    limit=$(probe_shebang_limit)
    kv SHEBANG_LIMIT "$limit"
    if [ "$limit" = "$SHEBANG_LIMIT_CAP" ]; then
        kv SHEBANG_LIMIT_NOTE "tope de sondeo $SHEBANG_LIMIT_CAP alcanzado (limite real >= $SHEBANG_LIMIT_CAP)"
    fi
    kv SHEBANG_STORE_LEN "$SHEBANG_STORE_LEN"
    kv SHEBANG_STORE_SOURCE "$([ -n "$SHEBANG_STORE_REAL_BASH" ] && echo real || echo simulated)"
    kv SHEBANG_STORE_PATH "$SHEBANG_STORE_TARGET"
    kv SHEBANG_STORE "$(probe_shebang_store)"
    echo "== nix =="
    probe_nix
}

raw=$(report)
if [ "$JSON" = 1 ]; then
    # Salida JSON simple (sin dependencias externas más allá de sed).
    body=$(printf '%s\n' "$raw" | sed 's/\\/\\\\/g; s/"/\\"/g; s/^/    "/; s/$/",/')
    body=${body%?}
    rendered=$(printf '{\n  "lines": [\n%s\n  ]\n}' "$body")
else
    rendered=$raw
fi

printf '%s\n' "$rendered"
if [ -n "$OUT" ]; then
    out_dir=$(dirname "$OUT")
    out_tmp="${OUT}.tmp.$$"
    if ! mkdir -p "$out_dir" 2>"$WORK/out.err"; then
        echo "error: no se pudo crear el directorio $out_dir: $(head -1 "$WORK/out.err")" >&2
        exit 1
    fi
    if ! printf '%s\n' "$rendered" > "$out_tmp" 2>"$WORK/out.err"; then
        echo "error: no se pudo escribir $out_tmp: $(head -1 "$WORK/out.err")" >&2
        rm -f "$out_tmp"
        exit 1
    fi
    if ! mv -f "$out_tmp" "$OUT" 2>"$WORK/out.err"; then
        echo "error: no se pudo mover $out_tmp a $OUT: $(head -1 "$WORK/out.err")" >&2
        rm -f "$out_tmp"
        exit 1
    fi
    echo "informe guardado en $OUT" >&2
fi
