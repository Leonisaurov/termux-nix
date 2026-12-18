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

# Flake agregador remoto multiarch vigente (si ya está publicado en
# catalog-snapshots): se sirve en cache/termux-multiarch/ con su flake.nix,
# flake.lock, latest.json firmado y tarball `termux-multiarch.tar.gz`.
mkdir -p "$dest/cache/termux-multiarch"
hist_tag=catalog-snapshots
if gh release download "$hist_tag" --repo "$repo" --dir "$tmp" --clobber \
    --pattern "termux-multiarch-latest.json" 2>/dev/null; then
  cp "$tmp/termux-multiarch-latest.json" "$dest/cache/termux-multiarch/latest.json"
  rm -f "$tmp/termux-multiarch-latest.json"
  gh release download "$hist_tag" --repo "$repo" --dir "$tmp" --clobber \
    --pattern "termux-multiarch-latest.json.sig" 2>/dev/null \
    && cp "$tmp/termux-multiarch-latest.json.sig" \
      "$dest/cache/termux-multiarch/latest.json.sig" || true
  agg_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' \
    "$dest/cache/termux-multiarch/latest.json" 2>/dev/null || true)
  if [ -n "$agg_id" ] && gh release download "$hist_tag" --repo "$repo" \
      --dir "$tmp" --clobber --pattern "termux-multiarch-$agg_id.tar.gz" \
      2>/dev/null; then
    cp "$tmp/termux-multiarch-$agg_id.tar.gz" \
      "$dest/cache/termux-multiarch/termux-multiarch.tar.gz"
    rm -f "$tmp/termux-multiarch-$agg_id.tar.gz"
    gh release download "$hist_tag" --repo "$repo" --dir "$tmp" --clobber \
      --pattern "termux-multiarch-$agg_id.tar.gz.sig" 2>/dev/null \
      && cp "$tmp/termux-multiarch-$agg_id.tar.gz.sig" \
        "$dest/cache/termux-multiarch/termux-multiarch.tar.gz.sig" || true
    mkdir -p "$dest/cache/termux-multiarch/flake"
    tar -xzf "$dest/cache/termux-multiarch/termux-multiarch.tar.gz" \
      -C "$dest/cache/termux-multiarch/flake"
    echo "pages: cache/termux-multiarch con flake agregador $agg_id" >&2
  else
    echo "pages: latest.json sin tarball del agregador" >&2
  fi
else
  echo "pages: sin flake agregador remoto todavía" >&2
fi

# Datos variables del sitio (versión estable, bootstraps, Nix, catálogo,
# plantillas, compatibilidad) desde las fuentes publicadas y el árbol de
# cache recién montado. Se escribe después de la caché para no pisarla y
# solo se reemplaza data.json si la generación termina bien.
if python3 "$root/scripts/site-data.py" --repo-root "$root" --repo "$repo" \
    --cache-dir "$dest/cache" --out "$dest/.data.json.tmp"; then
  mv "$dest/.data.json.tmp" "$dest/data.json"
  echo "pages: data.json del sitio actualizado" >&2
else
  rm -f "$dest/.data.json.tmp"
  echo "pages: AVISO: no se regeneró data.json; se conserva site/data.json" >&2
fi
