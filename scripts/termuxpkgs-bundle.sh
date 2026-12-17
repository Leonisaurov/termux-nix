#!/usr/bin/env bash
# Copia la biblioteca termuxpkgs al directorio de un flake generado.
#
# Uso:
#   scripts/termuxpkgs-bundle.sh DEST_DIR
#
# Crea/actualiza DEST_DIR/termuxpkgs/ con el contenido de nix/termuxpkgs/
# (default.nix, lib.nix, overlays.nix, setup.sh, README.md, examples/ y
# tests/). No toca gen-flake.py ni sobrescribe flake.nix/catalog.json: está
# pensado para ejecutarse junto a gen-flake.py antes de empaquetar el flake
# (ver docs/TERMUXPKGS.md).
#
# Variable opcional: TERMUXPKGS_SRC para usar otra copia de la biblioteca.
set -euo pipefail

dest="${1:?uso: termuxpkgs-bundle.sh DEST_DIR}"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
src="${TERMUXPKGS_SRC:-$repo_root/nix/termuxpkgs}"

[ -f "$src/default.nix" ] || {
    echo "termuxpkgs-bundle: falta $src/default.nix" >&2
    exit 1
}

mkdir -p "$dest/termuxpkgs"

src_real="$(cd "$src" && pwd -P)"
dest_real="$(cd "$dest/termuxpkgs" && pwd -P)"
if [ "$src_real" = "$dest_real" ]; then
    echo "termuxpkgs-bundle: origen y destino son el mismo directorio ($src_real)" >&2
    exit 0
fi

cp -a "$src/." "$dest/termuxpkgs/"
echo "termuxpkgs-bundle: copiado $src -> $dest/termuxpkgs"
