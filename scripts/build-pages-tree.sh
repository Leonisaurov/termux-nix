#!/usr/bin/env bash
# Construye el árbol de GitHub Pages: el sitio + la binary cache plana
# (narinfos, nix-cache-info, catalog.tsv y manifest por arquitectura) que se
# publica en el Release del catálogo.
#
# Uso: build-pages-tree.sh DEST [REPO] [SOURCE_TAG]
# Requiere gh autenticado (GH_TOKEN) y no falla si aún no hay índice de un arch.
set -euo pipefail

dest=${1:?falta DEST}
repo=${2:-${GITHUB_REPOSITORY:-Leonisaurov/termux-nix}}
tag=${3:-catalog-cache}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
rm -rf "$dest"
mkdir -p "$dest"
cp -a "$root/site/." "$dest"/

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for arch in x86_64 aarch64; do
  mkdir -p "$dest/cache/$arch"
  if gh release download "$tag" --repo "$repo" --dir "$tmp" --clobber \
      --pattern "narinfo-index-$arch.tar.gz" 2>/dev/null; then
    tar -xzf "$tmp/narinfo-index-$arch.tar.gz" -C "$dest/cache/$arch"
    rm -f "$tmp/narinfo-index-$arch.tar.gz"
    echo "pages: cache/$arch con $(find "$dest/cache/$arch" -name '*.narinfo' | wc -l) narinfos" >&2
  else
    echo "pages: sin índice para $arch todavía" >&2
  fi
done
