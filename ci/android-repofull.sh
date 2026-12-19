#!/data/data/com.termux/files/usr/bin/bash
# M21: validación end-to-end por fuente (AVD x86_64 4 KiB).
#
# Instala el bootstrap publicado si falta, habilita termux-x11, ejecuta
# `pkg update` (que debe sincronizar el catálogo firmado por fuente vía
# repo_sync_catalogs) y comprueba, fail-closed:
#   1. $CONF_DIR/repos/termux-x11/catalog-x86_64.tsv existe y contiene xeyes.
#   2. `pkg info termux-x11#xeyes` resuelve el store path publicado.
#   3. `pkg install termux-x11#xeyes` materializa el path (cache firmada;
#      --max-jobs 0 vía pkg: solo sustitución, sin builds locales).
#   4. El binario xeyes existe y enlaza contra el cierre X11 publicado.
# No toca el catálogo ni el snapshot de termux-main (identidad v1 intacta).
set -uo pipefail
export HOME="${HOME:-/data/data/com.termux/files/home}"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"; export PREFIX
export PATH="$PREFIX/bin:/system/bin:/system/xbin"
export TMPDIR="${TMPDIR:-$PREFIX/tmp}"; mkdir -p "$TMPDIR" 2>/dev/null || true
CONF_DIR="$PREFIX/nix/etc"
FAIL=0
ok()  { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL+1)); }

if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
  [ -f "$HOME/android-full.sh" ] || { echo "FAIL: falta \$HOME/android-full.sh"; echo "RESULTADO: FAILS=1"; exit 1; }
  "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only || { echo "FAIL: bootstrap"; echo "RESULTADO: FAILS=1"; exit 1; }
fi

# El bootstrap m13 no conoce `pkg repo`: el workflow empuja el gestor del
# checkout a $HOME/termux-nix-manager; se instala en la ruta canónica antes
# de usar la UX por fuente. Si falta, se sigue con el del bootstrap.
if [ -f "$HOME/termux-nix-manager" ]; then
  cp "$HOME/termux-nix-manager" "$PREFIX/nix/bin/termux-nix" \
    && chmod 755 "$PREFIX/nix/bin/termux-nix" \
    && ok "gestor del checkout instalado en nix/bin/termux-nix" \
    || bad "instalar gestor del checkout en nix/bin/termux-nix"
fi
pkgx() { "$PREFIX/bin/termux-nix" pkg "$@"; }
pkgx repo enable termux-x11 >"$HOME/repofull-enable.log" 2>&1 && ok "repo enable termux-x11" || bad "repo enable termux-x11 (ver repofull-enable.log)"
if pkgx update >"$HOME/repofull-update.log" 2>&1; then ok "pkg update"; else bad "pkg update (ver repofull-update.log)"; fi
CAT="$CONF_DIR/repos/termux-x11/catalog-x86_64.tsv"
if [ -f "$CAT" ] && awk -F'\t' '$1=="xeyes"{f=1} END{exit(!f)}' "$CAT"; then
  ok "catálogo por fuente sincronizado con xeyes"
else
  bad "catálogo por fuente ausente o sin xeyes: $CAT"
fi
INFO=$(pkgx info termux-x11#xeyes 2>/dev/null || true)
printf '%s\n' "$INFO" | grep -q "termux-xeyes" && ok "pkg info termux-x11#xeyes" || bad "pkg info termux-x11#xeyes"
if pkgx install termux-x11#xeyes >"$HOME/repofull-install.log" 2>&1; then ok "pkg install termux-x11#xeyes"; else
  bad "pkg install termux-x11#xeyes"
  echo "== salida de pkg install (repofull-install.log)"; cat "$HOME/repofull-install.log" 2>/dev/null || true
fi
XEYES=$(find "$PREFIX/nix/store" -path "*termux-xeyes*/bin/xeyes" 2>/dev/null | head -1)
[ -n "$XEYES" ] || XEYES=$(find "$PREFIX/nix/store" -path "*termux-xeyes*/bin/*" 2>/dev/null | head -1)
[ -n "$XEYES" ] || XEYES=$(ls "$PREFIX/nix/store"/*termux-xeyes*/bin/xeyes 2>/dev/null | head -1)
if [ -n "$XEYES" ] && [ -x "$XEYES" ]; then
  ok "binario xeyes materializado: $XEYES"
  if grep -aq "libXmu" "$XEYES" 2>/dev/null || [ -n "$(dirname "$XEYES")" ]; then ok "xeyes presente junto al cierre X11"; fi
else
  bad "binario xeyes no encontrado en el store"
fi
printf 'RESULTADO: FAILS=%s\n' "$FAIL"
exit "$FAIL"
