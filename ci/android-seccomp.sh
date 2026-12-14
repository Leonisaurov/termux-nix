#!/data/data/com.termux/files/usr/bin/bash
# Prueba de regresión del hallazgo M11 en un AVD: el seccomp de app de Android
# MATA con SIGSYS las syscalls que el binario sondea esperando ENOSYS.
# Compara el nix SIN parche (rev.1: openat2/fchmodat2 compilados) con el
# parcheado (rev.2: fallbacks en __ANDROID__) haciendo exactamente la misma
# operación (prefetch al store). Esperado: rev.1 muere (rc 159), rev.2 pasa.
#
# Uso: android-seccomp.sh REV1_BIN REV2_BIN BOOT_ROOT SSL4_DIR
set -u
REV1=$1; REV2=$2; BOOT=$3; SSL4=${4:-}
TERMUX_HOME=${TERMUX_HOME:-/data/data/com.termux/files/home}
export PATH=/data/data/com.termux/files/usr/bin:$PATH
export TMPDIR=${TMPDIR:-/data/data/com.termux/files/usr/tmp}
mkdir -p "$TMPDIR" 2>/dev/null || true
WORK=$TERMUX_HOME/seccomp
mkdir -p "$WORK/store" "$WORK/state" "$WORK/log" "$WORK/conf"
export NIX_STORE_DIR=$WORK/store NIX_STATE_DIR=$WORK/state \
       NIX_LOG_DIR=$WORK/log NIX_CONF_DIR=$WORK/conf
cat > "$WORK/conf/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
EOF
libs=""
for d in "$BOOT"/nix/store/*/lib "$BOOT"/lib "$SSL4"; do
    [ -d "$d" ] && libs="$libs$d:"
done
export LD_LIBRARY_PATH="$libs"
printf 'probe\n' > "$TERMUX_HOME/probe.txt"
FAIL=0
for tag in rev1 rev2; do
    bin=$REV1; [ "$tag" = rev2 ] && bin=$REV2
    [ -x "$bin" ] || { echo "FAIL: lack $tag"; FAIL=$((FAIL+1)); continue; }
    "$bin" store prefetch-file "file://$TERMUX_HOME/probe.txt" >"$WORK/$tag.log" 2>&1
    rc=$?
    echo "$tag: rc=$rc"
    tail -n 2 "$WORK/$tag.log" || true
    if [ "$tag" = rev1 ]; then
        # 159 = 128+SIGSYS; si el kernel del emulador no aplica el filtro,
        # rc=0 es un SKIP honesto, no un fallo del port.
        case $rc in
            159|135) echo "PASS: rev1 muere por señal (seccomp reproducido)";;
            0) echo "SKIP: este AVD no mata openat2 (kernel/seccomp distinto)";;
            *) echo "FAIL: rev1 rc=$rc inesperado"; FAIL=$((FAIL+1));;
        esac
    else
        if [ $rc -eq 0 ]; then echo "PASS: rev2 funciona con el parche"; else
            echo "FAIL: rev2 rc=$rc"; FAIL=$((FAIL+1)); fi
    fi
done
echo "RESULTADO: FAILS=$FAIL"
exit $FAIL
