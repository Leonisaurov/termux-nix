#!/data/data/com.termux/files/usr/bin/bash
# M21: validación end-to-end por fuente (AVD x86_64 4 KiB).
#
# Instala el bootstrap publicado si falta, habilita una fuente opt-in,
# ejecuta `pkg update` (que debe sincronizar el catálogo firmado por fuente
# vía repo_sync_catalogs) y comprueba, fail-closed:
#   1. $CONF_DIR/repos/<src>/catalog-<arch>.tsv existe y contiene el paquete.
#   2. `pkg info <src>#<pkg>` resuelve el store path publicado.
#   3. `pkg install <src>#<pkg>` materializa el path (binary cache firmada
#      por fuente vía extra-substituters; solo sustitución, sin builds).
#   4. El binario esperado existe en el store.
# No toca el catálogo ni el snapshot de termux-main (identidad v1 intacta).
#
# Parametrizable por entorno (defaults = piloto X11 ya validado):
#   REPOFULL_SOURCE  fuente opt-in        (default termux-x11)
#   REPOFULL_PKG     paquete de la fuente (default xeyes)
#   REPOFULL_BIN     binario a localizar  (default = REPOFULL_PKG)
set -uo pipefail
export HOME="${HOME:-/data/data/com.termux/files/home}"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"; export PREFIX
export PATH="$PREFIX/bin:/system/bin:/system/xbin"
export TMPDIR="${TMPDIR:-$PREFIX/tmp}"; mkdir -p "$TMPDIR" 2>/dev/null || true
CONF_DIR="$PREFIX/nix/etc"
REPOFULL_SOURCE="${REPOFULL_SOURCE:-termux-x11}"
REPOFULL_PKG="${REPOFULL_PKG:-xeyes}"
REPOFULL_BIN="${REPOFULL_BIN:-$REPOFULL_PKG}"
ARCH="$(uname -m 2>/dev/null || echo x86_64)"
case "$ARCH" in x86_64|aarch64) ;; *) ARCH=x86_64 ;; esac
FAIL=0
ok()  { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL+1)); }
printf '== repofull: fuente=%s paquete=%s binario=%s arch=%s\n' \
  "$REPOFULL_SOURCE" "$REPOFULL_PKG" "$REPOFULL_BIN" "$ARCH"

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
SEL="$REPOFULL_SOURCE#$REPOFULL_PKG"
pkgx repo enable "$REPOFULL_SOURCE" >"$HOME/repofull-enable.log" 2>&1 \
  && ok "repo enable $REPOFULL_SOURCE" \
  || { bad "repo enable $REPOFULL_SOURCE"; cat "$HOME/repofull-enable.log" 2>/dev/null || true; }
if pkgx update >"$HOME/repofull-update.log" 2>&1; then ok "pkg update"; else
  bad "pkg update"; echo "== salida de pkg update"; cat "$HOME/repofull-update.log" 2>/dev/null || true
fi
CAT="$CONF_DIR/repos/$REPOFULL_SOURCE/catalog-$ARCH.tsv"
if [ -f "$CAT" ] && awk -F'\t' -v n="$REPOFULL_PKG" '$1==n{f=1} END{exit(!f)}' "$CAT"; then
  ok "catálogo por fuente sincronizado con $REPOFULL_PKG"
else
  bad "catálogo por fuente ausente o sin $REPOFULL_PKG: $CAT"
fi
INFO=$(pkgx info "$SEL" 2>/dev/null || true)
printf '%s\n' "$INFO" | grep -q "termux-$REPOFULL_PKG" && ok "pkg info $SEL" || bad "pkg info $SEL"
if pkgx install "$SEL" >"$HOME/repofull-install.log" 2>&1; then ok "pkg install $SEL"; else
  bad "pkg install $SEL"
  echo "== salida de pkg install (repofull-install.log)"; cat "$HOME/repofull-install.log" 2>/dev/null || true
fi
BINPATH=$(find "$PREFIX/nix/store" -path "*termux-$REPOFULL_PKG*/bin/$REPOFULL_BIN" 2>/dev/null | head -1)
[ -n "$BINPATH" ] || BINPATH=$(find "$PREFIX/nix/store" -path "*termux-$REPOFULL_PKG*/bin/*" 2>/dev/null | head -1)
[ -n "$BINPATH" ] || BINPATH=$(ls "$PREFIX/nix/store"/*termux-"$REPOFULL_PKG"*/bin/"$REPOFULL_BIN" 2>/dev/null | head -1)
if [ -n "$BINPATH" ] && [ -e "$BINPATH" ]; then
  ok "binario $REPOFULL_BIN materializado: $BINPATH"
elif [ "$REPOFULL_BIN" = none ]; then
  # Paquetes sin binario en bin/ (p. ej. glibc): basta el path del store.
  STOREPATH=$(ls -d "$PREFIX/nix/store"/*termux-"$REPOFULL_PKG"-* 2>/dev/null | head -1)
  if [ -n "$STOREPATH" ] && [ -d "$STOREPATH" ]; then
    ok "path del store materializado (sin binario): $STOREPATH"
  else
    bad "path del store de $REPOFULL_PKG no encontrado"
  fi
else
  bad "binario $REPOFULL_BIN no encontrado en el store"
fi
printf 'RESULTADO: FAILS=%s\n' "$FAIL"
exit "$FAIL"
