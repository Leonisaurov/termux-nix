#!/bin/bash
set -u
ROOT="$HOME/wg-qual/scripts"
WORK="$HOME/wg-qual/work-act"
PASS=0
FAIL=0
ok() { echo "PASS: $*"; PASS=$((PASS + 1)); }
bad() { echo "FAIL: $*"; FAIL=$((FAIL + 1)); }

REAL_PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
REAL_PROFILE_TARGET_BEFORE=$(readlink "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_MARKER_BEFORE=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/bin/termux-nix" 2>/dev/null || true)

rm -rf "$WORK"
mkdir -p "$WORK"
cleanup() {
    chmod -R u+rwX "$WORK" 2>/dev/null || true
    rm -rf "$WORK"
}
trap cleanup EXIT

echo "== TN-004: termux-nix-activate con generación ilegible"
ACT="$WORK/act"
GEN="$ACT/usr/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-demo-1.0-aarch64"
mkdir -p "$ACT/usr/bin" "$ACT/usr/nix/store" "$GEN/bin" "$GEN/secret"
printf '#!/bin/sh\necho demo\n' > "$GEN/bin/tool"
chmod 755 "$GEN/bin/tool"
printf 'x' > "$GEN/secret/x"
chmod 0 "$GEN/secret"
OUT=$(TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 PREFIX="$ACT/usr" \
    bash "$ROOT/termux-nix-activate" --prefix "$ACT/usr" \
    --journal "$ACT/usr/activation.tsv" --generation "$GEN" 2>&1)
RC=$?
chmod 755 "$GEN/secret"
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "no se pudo recorrer la generación" \
        && ! printf '%s' "$OUT" | grep -q "Traceback" \
        && [ ! -e "$ACT/usr/bin/tool" ] && [ ! -L "$ACT/usr/bin/tool" ]; then
    ok "TN-004 activate falla con generación ilegible sin enlazar en $ACT/usr (rc=$RC)"
else
    bad "TN-004 activate generación ilegible rc=$RC out=[$OUT]"
fi

echo "== TN-004: shim update-alternatives con registro ilegible"
# Usa el shim instalado en un prefijo temporal aislado por el motor.
ACT2="$WORK/act2"
GEN2="$ACT2/usr/nix/store/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-termux-base-1.0-aarch64"
mkdir -p "$ACT2/usr/bin" "$ACT2/usr/nix/store" "$GEN2/bin"
printf '#!/bin/sh\necho base\n' > "$GEN2/bin/tool"
chmod 755 "$GEN2/bin/tool"
OUT2=$(TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 PREFIX="$ACT2/usr" \
    bash "$ROOT/termux-nix-activate" --prefix "$ACT2/usr" \
    --journal "$ACT2/usr/activation.tsv" --generation "$GEN2" 2>&1)
RC2=$?
if [ "$RC2" -ne 0 ] || [ ! -x "$ACT2/usr/bin/update-alternatives" ]; then
    bad "TN-004 no se pudo instalar shim aislado rc=$RC2 out=[$OUT2]"
else
    REG="$ACT2/usr/var/lib/termux-nix/alternatives.tsv"
    mkdir -p "$(dirname "$REG")"
    printf 'editor\t%s/bin/editor\t%s/bin/tool\t10\n' "$ACT2/usr" "$GEN2" > "$REG"
    ORIG=$(cat "$REG")
    chmod 0 "$REG"
    OUT3=$(PREFIX="$ACT2/usr" "$ACT2/usr/bin/update-alternatives" --list editor 2>&1)
    RC3=$?
    chmod 644 "$REG"
    if [ "$RC3" -ne 0 ] && printf '%s' "$OUT3" | grep -q "no se pudo leer" \
            && ! printf '%s' "$OUT3" | grep -q "Traceback" \
            && [ "$(cat "$REG")" = "$ORIG" ]; then
        ok "TN-004 shim alternatives rechaza registro ilegible y lo conserva (rc=$RC3)"
    else
        bad "TN-004 shim alternatives registro ilegible rc=$RC3 out=[$OUT3] reg=[$(cat "$REG")]"
    fi
fi

REAL_PROFILE_TARGET_AFTER=$(readlink "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_MARKER_AFTER=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/bin/termux-nix" 2>/dev/null || true)
if [ "$REAL_PROFILE_TARGET_BEFORE" = "$REAL_PROFILE_TARGET_AFTER" ] \
        && [ "$REAL_MARKER_BEFORE" = "$REAL_MARKER_AFTER" ]; then
    ok "prefijo/perfil real sin cambios (profile=${REAL_PROFILE_TARGET_AFTER:-none})"
else
    bad "prefijo/perfil real cambió"
fi
echo "RESULTADO: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
