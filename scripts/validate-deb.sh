#!/usr/bin/env bash
# Valida un .deb de Termux producido por nuestro overlay:
#   - ELF de la arquitectura esperada
#   - PT_INTERP de Android
#   - sin dependencias glibc
#   - sin RPATH/RUNPATH hacia el host o /nix/store ajeno
#
# Uso: scripts/validate-deb.sh [--require-rpath] --arch aarch64|x86_64 pkg.deb
set -euo pipefail

ARCH=""
DEB=""
REQUIRE_RPATH=0
while [ $# -gt 0 ]; do
    case "$1" in
        --arch) ARCH="$2"; shift 2 ;;
        --arch=*) ARCH="${1#--arch=}"; shift ;;
        --require-rpath) REQUIRE_RPATH=1; shift ;;
        -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
        *) DEB="$1"; shift ;;
    esac
done
[ -n "$ARCH" ] && [ -n "$DEB" ] || { echo "usage: $0 --arch ARCH pkg.deb" >&2; exit 2; }
[ -f "$DEB" ] || { echo "no existe: $DEB" >&2; exit 2; }

case "$ARCH" in
    aarch64) MACHINE_RE='AArch64' ;;
    x86_64)  MACHINE_RE='X86-64' ;;
    *) echo "arquitectura no soportada: $ARCH" >&2; exit 2 ;;
esac

TMP=$(mktemp -d -p "${TMPDIR:-/tmp}" nix-deb-check.XXXXXX)
trap 'rm -rf "$TMP"' EXIT
ar x "$DEB" --output="$TMP"
DATA=$(find "$TMP" -maxdepth 1 -name 'data.tar.*' | head -1)
tar -xf "$DATA" -C "$TMP"

FAIL=0
COUNT=0
while IFS= read -r -d '' f; do
    [ "$(head -c4 "$f" | od -An -tx1 | tr -d ' \n')" = "7f454c46" ] || continue
    COUNT=$((COUNT + 1))
    hdr=$(readelf -h "$f")
    # El path del intérprete aparece en la línea "[Requesting program
    # interpreter: ...]", no necesariamente en la línea siguiente a INTERP.
    interp=$(readelf -l "$f" | grep -o '/system/bin/linker[0-9]*' | head -1 || true)
    dyn=$(readelf -d "$f" 2>/dev/null || true)
    if ! grep -q "$MACHINE_RE" <<<"$hdr"; then
        echo "ERROR arch: $f"; grep Machine <<<"$hdr"; FAIL=1
    fi
    # Ejecutable: ET_EXEC, o ET_DYN sin SONAME y que no es una extensión
    # compartida (*.so). Las librerías no llevan PT_INTERP.
    is_exe=0
    if grep -qE 'Type:[[:space:]]+EXEC' <<<"$hdr"; then
        is_exe=1
    elif grep -qE 'Type:[[:space:]]+DYN' <<<"$hdr" \
        && ! grep -q 'SONAME' <<<"$dyn" && [[ "$f" != *.so* ]]; then
        is_exe=1
    fi
    if [ "$is_exe" = 1 ] && [ -z "$interp" ]; then
        echo "ERROR sin PT_INTERP Android: $f"
        readelf -h "$f" | grep -E 'Type|Machine' || true
        readelf -l "$f" | head -20 || true
        file "$f" 2>/dev/null || true
        head -c 64 "$f" | od -An -tx1 | head -2 || true
        FAIL=1
    fi
    # Android 15+ / Google Play: binarios de 64 bits alineados a 16 KiB.
    if grep -q 'ELF64' <<<"$hdr"; then
        while IFS= read -r align; do
            [ -n "$align" ] || continue
            if [ $((align)) -lt 16384 ]; then
                echo "ERROR alineación LOAD < 16 KiB ($align): $f"; FAIL=1
            fi
        done < <(readelf -lW "$f" | awk '/^  LOAD/{print $NF}' | sort -u)
    fi
    if grep -qE 'Shared library: \[(libc\.so\.6|ld-linux|libpthread\.so\.0|libdl\.so\.2)\]' <<<"$dyn"; then
        echo "ERROR dependencia glibc: $f"; grep -E 'NEEDED' <<<"$dyn" | head; FAIL=1
    fi
    if [ "$REQUIRE_RPATH" = 1 ] && [ "$is_exe" = 1 ] \
        && ! grep -qE '(RPATH|RUNPATH)' <<<"$dyn"; then
        echo "ERROR ejecutable sin RPATH/RUNPATH: $f"; FAIL=1
    fi
    if grep -qE '(RPATH|RUNPATH)' <<<"$dyn"; then
        while IFS= read -r entry; do
            [ -n "$entry" ] || continue
            case "$entry" in
                *com.termux/files/usr*|*ORIGIN*) ;;
                *) echo "ERROR RPATH/RUNPATH sospechoso: $f -> $entry"; FAIL=1 ;;
            esac
        done < <(grep -E '(RPATH|RUNPATH)' <<<"$dyn" | grep -oE '\[[^]]*\]' | tr -d '[]' | tr ':' '\n')
    fi
done < <(find "$TMP" -type f -print0)

echo "ELF analizados: $COUNT"
[ "$COUNT" -gt 0 ] || { echo "ERROR: no se encontró ningún ELF" >&2; exit 1; }
if [ "$FAIL" -ne 0 ]; then
    echo "RESULTADO: FAIL"
    exit 1
fi
echo "RESULTADO: PASS"
