#!/data/data/com.termux/files/usr/bin/bash
# Comprueba el tamaño de página efectivo del kernel (4 KiB vs 16 KiB) y que
# los binarios de Nix del bootstrap (nix y nix-store) ejecutan en este entorno.
# Se ejecuta DENTRO de Termux como uid de la app; no hace builds ni modifica
# el prefijo.
#
# Variables:
#   EXPECTED_PAGE_SIZE  bytes esperados (default 16384)
#   TERMUX_HOME         HOME de Termux (default $HOME)
#   PREFIX              prefijo de Termux (default /data/data/com.termux/files/usr)
#   BOOT                raíz del bootstrap extraído (default $TERMUX_HOME/nixboot/usr)
#   SKIP_BOOTSTRAP      1 = sólo comprobar PAGE_SIZE (sin exigir binarios Nix)
#
# Salida: líneas PASS/FAIL/SKIP y "RESULTADO: FAILS=N"; exit code = FAILS.
set -u
FAIL=0
ok() { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; FAIL=$((FAIL + 1)); }
skip() {
    echo "SKIP: $1"
    if [ -n "${2:-}" ]; then echo "      motivo: $2"; fi
}

EXPECTED_PAGE_SIZE=${EXPECTED_PAGE_SIZE:-16384}
case "$EXPECTED_PAGE_SIZE" in
    4096|16384) ;;
    *)
        echo "FAIL: EXPECTED_PAGE_SIZE inválido: '$EXPECTED_PAGE_SIZE' (4096 o 16384)" >&2
        echo "RESULTADO: FAILS=1"
        exit 1
        ;;
esac

TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
BOOT=${BOOT:-$TERMUX_HOME/nixboot/usr}
export HOME="$TERMUX_HOME"
export PREFIX
export PATH="$PREFIX/bin:/system/bin:/system/xbin:${PATH:-}"
export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
mkdir -p "$TMPDIR" 2>/dev/null || true

sdk=$(getprop ro.build.version.sdk 2>/dev/null | tr -d '\r\n' || true)
release=$(getprop ro.build.version.release 2>/dev/null | tr -d '\r\n' || true)
echo "== contexto: uid=$(id -u 2>/dev/null || true) arch=$(uname -m 2>/dev/null || true) sdk=${sdk:-?} release=${release:-?}"

actual=""
if command -v getconf > /dev/null 2>&1; then
    actual=$(getconf PAGE_SIZE 2>/dev/null | tr -d '[:space:]')
fi
if [ -z "$actual" ] && command -v python3 > /dev/null 2>&1; then
    actual=$(python3 -c 'import os; print(os.sysconf("SC_PAGE_SIZE"))' 2>/dev/null || true)
fi
echo "PAGE_SIZE=$actual (esperado=$EXPECTED_PAGE_SIZE)"
if [ -z "$actual" ]; then
    bad "no se pudo leer PAGE_SIZE (getconf/python3)"
elif [ "$actual" = "$EXPECTED_PAGE_SIZE" ]; then
    ok "PAGE_SIZE=$actual"
else
    bad "PAGE_SIZE=$actual (se espera $EXPECTED_PAGE_SIZE)"
fi

if [ "${SKIP_BOOTSTRAP:-0}" = 1 ]; then
    skip "binarios de Nix del bootstrap" "SKIP_BOOTSTRAP=1"
    echo "RESULTADO: FAILS=$FAIL"
    exit "$FAIL"
fi

# Localizar el binario nix del bootstrap extraído ($HOME/nixboot/usr) o del
# prefijo instalado ($PREFIX/nix/store/...). Si no hay ninguno, FAIL honesto.
NIX=""
for cand in "$BOOT"/nix/store/*-nix-*/bin/nix \
            "$PREFIX/nix/store"/*-nix-*/bin/nix \
            "$PREFIX/nix/bin/nix" "$PREFIX/bin/nix"; do
    if [ -x "$cand" ]; then
        NIX=$cand
        break
    fi
done

if [ -z "$NIX" ]; then
    bad "bootstrap Nix ausente (sin binario nix en $BOOT ni $PREFIX)"
else
    echo "binario nix: $NIX"

    # Alineación ELF64 LOAD (Android 15+/16 KiB): comprobar los ELF del
    # bootstrap extraído o del paquete nix instalado. La ejecución real de
    # nix/nix-store sigue siendo obligatoria: si el linker rechaza un ELF por
    # alineación, el FAIL aparece abajo con su rc/salida.
    scan_root="$BOOT/nix/store"
    if [ ! -d "$scan_root" ]; then
        scan_root=$(dirname "$(dirname "$NIX")")
    fi
    if command -v python3 > /dev/null 2>&1; then
        python3 - "$scan_root" <<'PY'
import struct, sys
from pathlib import Path

root = Path(sys.argv[1])
checked = 0
bad = []
for path in sorted(root.rglob("*")):
    if not path.is_file() or path.is_symlink():
        continue
    try:
        with path.open("rb") as fh:
            ident = fh.read(16)
            if len(ident) < 16 or ident[:4] != b"\x7fELF":
                continue
            if ident[4] != 2 or ident[5] != 1:  # ELF64 little-endian
                continue
            fh.seek(32)
            phoff = struct.unpack("<Q", fh.read(8))[0]
            fh.seek(54)
            phentsize = struct.unpack("<H", fh.read(2))[0]
            phnum = struct.unpack("<H", fh.read(2))[0]
            if phentsize < 56:
                continue
            for i in range(phnum):
                fh.seek(phoff + i * phentsize)
                ph = fh.read(56)
                if len(ph) < 56:
                    break
                p_type, _flags, _off, _vaddr, _paddr, _filesz, _memsz, p_align = \
                    struct.unpack("<IIQQQQQQ", ph)
                if p_type != 1:  # PT_LOAD
                    continue
                checked += 1
                if p_align < 0x4000:
                    bad.append((str(path), p_align))
                    break
    except OSError:
        continue
if checked == 0:
    print(f"SKIP-ELF: sin ELF64 legibles bajo {root}")
    sys.exit(2)
if bad:
    print(f"ELF64 con LOAD alineado < 16 KiB: {len(bad)}/{checked} segmentos en {root}")
    for name, align in bad[:10]:
        print(f"  {name}: LOAD align=0x{align:x}")
    sys.exit(1)
print(f"ELF64 LOAD alineados >= 16 KiB: {checked} segmentos bajo {root}")
PY
        rc=$?
        case "$rc" in
            0) ok "alineación ELF64 LOAD >= 16 KiB bajo $scan_root" ;;
            2) skip "alineación ELF64 (16 KiB)" "sin ELF64 legibles bajo $scan_root" ;;
            *) bad "alineación ELF64 LOAD < 16 KiB bajo $scan_root (ver detalle arriba)" ;;
        esac
    else
        skip "alineación ELF64 (16 KiB)" "python3 no disponible; se valida por ejecución de nix/nix-store"
    fi

    # En bootstrap extraído sin activar las libs viven en el store: mismo
    # criterio que ci/android-smoke.sh. En prefijo instalado se prueba directo.
    libs=""
    if [ -d "$BOOT/nix/store" ] && [ -z "${LD_LIBRARY_PATH:-}" ]; then
        for d in "$BOOT"/nix/store/*/lib "$BOOT"/lib; do
            [ -d "$d" ] && libs="$libs$d:"
        done
    fi

    BIN_OUT=""
    BIN_RC=0
    run_bin() { # bin [args...]
        local bin=$1
        shift
        if [ -n "$libs" ]; then
            BIN_OUT=$(timeout 120 env \
                LD_LIBRARY_PATH="${libs}${LD_LIBRARY_PATH:-}" \
                "$bin" "$@" 2>&1)
        else
            BIN_OUT=$(timeout 120 "$bin" "$@" 2>&1)
        fi
        BIN_RC=$?
    }

    run_bin "$NIX" --version
    if [ "$BIN_RC" -eq 0 ] && printf '%s' "$BIN_OUT" | grep -q 'nix (Nix)'; then
        ok "nix --version ($(printf '%s' "$BIN_OUT" | head -n 1))"
    else
        bad "nix --version (rc=$BIN_RC)"
        printf '%s\n' "$BIN_OUT" | tail -n 5
        if [ "$actual" = 16384 ]; then
            echo "      pista: en 16 KiB el linker puede rechazar ELF con LOAD alineado a 4 KiB o libs no alineadas; revisar el error anterior"
        fi
    fi

    NIX_STORE_BIN="$(dirname "$NIX")/nix-store"
    if [ -x "$NIX_STORE_BIN" ]; then
        run_bin "$NIX_STORE_BIN" --version
        if [ "$BIN_RC" -eq 0 ] && printf '%s' "$BIN_OUT" | grep -q 'nix-store (Nix)'; then
            ok "nix-store --version ($(printf '%s' "$BIN_OUT" | head -n 1))"
        else
            bad "nix-store --version (rc=$BIN_RC)"
            printf '%s\n' "$BIN_OUT" | tail -n 5
        fi
    else
        bad "nix-store ausente junto a $NIX"
    fi
fi

echo "RESULTADO: FAILS=$FAIL"
exit "$FAIL"
