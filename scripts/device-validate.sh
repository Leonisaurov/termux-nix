#!/usr/bin/env bash
# Recolecta en UNA ejecución la información necesaria para validar Nix for
# Termux en un dispositivo Android real. No requiere root.
#
# Uso (dentro de Termux):
#   bash device-validate.sh [--json] [--out FILE]
#
# No modifica el sistema: solo crea archivos temporales bajo $TMPDIR y los
# borra al finalizar. Pensado para adjuntar su salida a un informe.
set -u

JSON=0
OUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --json) JSON=1; shift ;;
        --out) OUT="$2"; shift 2 ;;
        -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
        *) echo "opción desconocida: $1" >&2; exit 2 ;;
    esac
done

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
WORK=$(mktemp -d "${TMPDIR:-$PREFIX/tmp}/nix-validate.XXXXXX" 2>/dev/null || mktemp -d)
trap 'rm -rf "$WORK"' EXIT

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
    kv TERMUX_VERSION "$(prop com.termux app.version 2>/dev/null; have apt && apt-cache policy termux-tools 2>/dev/null | head -2 | tr '\n' ' ')"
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
    local base="$WORK/shebang" p i script len
    mkdir -p "$base"
    p="$base"
    i=0
    while [ $(( ${#p} + 17 )) -le 280 ]; do
        p="$p/0123456789abcdef"
        i=$((i + 1))
    done
    mkdir -p "$p"
    ln -sf /system/bin/sh "$p/sh"
    len=${#p}
    script="$WORK/shebang-script"
    printf '#!%s/sh\necho shebang-ok\n' "$p" > "$script"
    chmod +x "$script"
    if "$script" >/dev/null 2>&1; then
        echo "ok (interpreter ${len} chars)"
    else
        echo "failed (interpreter ${len} chars)"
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
    echo "== system =="
    info
    echo "== capabilities =="
    kv HARDLINK "$(probe_hardlink)"
    kv EXEC_FROM_APP_DATA "$(probe_exec)"
    echo "== user namespaces =="
    probe_userns
    kv SHEBANG_LONG "$(probe_shebang)"
    echo "== nix =="
    probe_nix
}

raw=$(report)
if [ "$JSON" = 1 ]; then
    # Salida JSON simple (sin dependencias externas más allá de sed).
    rendered=$(printf '%s\n' "$raw" | sed 's/\\/\\\\/g; s/"/\\"/g; s/^/  "/; s/$/",/')
    rendered="{\"lines\": [\n${rendered%?}\n]}"
else
    rendered=$raw
fi

printf '%s\n' "$rendered"
if [ -n "$OUT" ]; then
    printf '%s\n' "$rendered" > "$OUT"
    echo "informe guardado en $OUT" >&2
fi
