#!/data/data/com.termux/files/usr/bin/bash
# Instala un candidato local de termux-nix sobre el prefijo existente sin
# reconstruir Nix ni descargar el catálogo: actualiza scripts de nix/bin y
# regenera $PREFIX/nix/etc/termux-flake desde el flake base + repo fuente.
# Hace respaldo completo para restaurar con --restore.
#
# Uso:
#   device-candidate-install.sh SRC_DIR
#   device-candidate-install.sh --restore BACKUP_DIR
set -euo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
NIX_ROOT=$PREFIX/nix
FLAKE_DIR=$NIX_ROOT/etc/termux-flake
BIN_DIR=$NIX_ROOT/bin
SCRIPTS="termux-nix termux-nix-activate termux-nix-bootstrap nix-bootstrap-init termux-nix-profile-hook termux-nix-reconcile.py termux-nix-maint-compat.py termux-nix-closure.py termux-nix-env.py"

die() { printf 'candidate-install: %s\n' "$*" >&2; exit 1; }
note() { printf 'candidate-install: %s\n' "$*"; }

if [ "${1:-}" = "--restore" ]; then
  backup=${2:-}
  [ -n "$backup" ] && [ -d "$backup" ] || die "falta BACKUP_DIR"
  [ -d "$backup/termux-nix-bin" ] || die "backup sin termux-nix-bin"
  [ -d "$backup/termux-flake" ] || die "backup sin termux-flake"
  mkdir -p "$BIN_DIR"
  for name in $SCRIPTS; do
    if [ -f "$backup/termux-nix-bin/$name" ]; then
      tmp=$BIN_DIR/.restore.$$.tmp
      cp -p "$backup/termux-nix-bin/$name" "$tmp"
      mv -f "$tmp" "$BIN_DIR/$name"
    fi
  done
  rm -rf "$FLAKE_DIR.new"
  cp -a "$backup/termux-flake" "$FLAKE_DIR.new"
  rm -rf "$FLAKE_DIR"
  mv "$FLAKE_DIR.new" "$FLAKE_DIR"
  note "restaurado $backup"
  exit 0
fi

SRC=${1:-}
[ -n "$SRC" ] && [ -d "$SRC" ] || die "uso: $0 SRC_DIR | --restore BACKUP_DIR"
[ -f "$SRC/scripts/gen-flake.py" ] || die "SRC_DIR no parece checkout termux-nix"
[ -d "$SRC/nix/termuxpkgs" ] || die "SRC_DIR sin nix/termuxpkgs"
[ -d "$FLAKE_DIR" ] || die "no existe flake base $FLAKE_DIR"

ts=$(date -u +%Y%m%dT%H%M%SZ)
backup=$HOME/termux-nix-candidate-backup-$ts
mkdir -p "$backup"
cp -a "$BIN_DIR" "$backup/termux-nix-bin"
cp -a "$FLAKE_DIR" "$backup/termux-flake"
note "backup en $backup"

cand_store=$HOME/.termux-nix-candidate
mkdir -p "$cand_store/scripts"
for name in $SCRIPTS; do
  [ -f "$SRC/scripts/$name" ] || continue
  install -m 755 "$SRC/scripts/$name" "$cand_store/scripts/$name"
done
install -m 755 "$SRC/scripts/device-candidate-install.sh" \
  "$cand_store/device-candidate-install.sh"

cand=$HOME/termux-nix-candidate-flake
python3 "$SRC/scripts/build-candidate-flake.py" \
  --base-flake "$FLAKE_DIR" --out "$cand" --repo-root "$SRC" >/dev/null \
  || die "falló build-candidate-flake.py"

mkdir -p "$BIN_DIR"
for name in $SCRIPTS; do
  [ -f "$SRC/scripts/$name" ] || continue
  tmp=$BIN_DIR/.candidate.$$.tmp
  install -m 755 "$SRC/scripts/$name" "$tmp"
  mv -f "$tmp" "$BIN_DIR/$name"
done

rm -rf "$FLAKE_DIR.new"
cp -a "$cand" "$FLAKE_DIR.new"
if ! mv "$FLAKE_DIR" "$backup/termux-flake-live" \
    || ! mv "$FLAKE_DIR.new" "$FLAKE_DIR"; then
  rm -rf "$FLAKE_DIR"
  cp -a "$backup/termux-flake" "$FLAKE_DIR" || true
  die "falló el intercambio del flake; restaurado backup"
fi
printf '%s\n' "$backup" > "$HOME/.termux-nix-candidate-backup"
note "candidato instalado; backup=$backup"
note "restaurar: device-candidate-install.sh --restore $backup"
