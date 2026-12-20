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
  # Inventario compacto firmado (M21/perf): build-catalog lo descarga una vez
  # desde Pages y sustituye las consultas HTTP narinfo individuales. Si la
  # publicación aún no lo ha subido, no se copia (el fallback de
  # prepare-remote-inventory.sh usa el manifest firmado + narinfo-index).
  rm -f "$tmp/inventory-$arch.json" "$tmp/inventory-$arch.json.sig"
  if gh release download "$tag" --repo "$repo" --dir "$tmp" --clobber \
      --pattern "inventory-$arch.json" \
      --pattern "inventory-$arch.json.sig" 2>/dev/null; then
    if python3 "$root/scripts/cache-inventory.py" verify \
        --inventory "$tmp/inventory-$arch.json" \
        --sig "$tmp/inventory-$arch.json.sig" \
        --pubkey "$root/keys/catalog-metadata.pub.pem" --arch "$arch" \
        >/dev/null 2>&1; then
      cp "$tmp/inventory-$arch.json" "$dest/cache/$arch/inventory.json"
      cp "$tmp/inventory-$arch.json.sig" "$dest/cache/$arch/inventory.json.sig"
      echo "pages: cache/$arch con inventario firmado" >&2
    else
      echo "pages: AVISO: inventario-$arch.json inválido o sin firma válida; no se publica" >&2
    fi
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

# Catálogos firmados por fuente (M21 pilots): del Release repo-pilots a
# cache/repos/<id>/<arch>/. Solo se publica si la firma ed25519 verifica y
# validate-pages-cache.py comprueba fail-closed que cada fila y su cierre
# tienen narinfo y NAR resoluble (local del repo-cache histórico o asset de
# un shard nar-pilot-<src>-<arch>-N en Releases).
asset_cache="$tmp/pages-assets"
mkdir -p "$asset_cache"
for src in termux-x11 termux-root termux-glibc termux-tur; do
  for arch in x86_64 aarch64; do
    rm -f "$tmp/catalog-$src-$arch.tsv" "$tmp/catalog-$src-$arch.tsv.sig"
    if ! gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "catalog-$src-$arch.tsv" \
        --pattern "catalog-$src-$arch.tsv.sig" 2>/dev/null; then
      continue
    fi
    if ! openssl pkeyutl -verify -pubin \
        -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
        -in "$tmp/catalog-$src-$arch.tsv" \
        -sigfile "$tmp/catalog-$src-$arch.tsv.sig" >/dev/null 2>&1; then
      echo "pages: AVISO: catálogo de $src/$arch sin firma válida; no se publica" >&2
      continue
    fi
    stage="$tmp/src-stage-$src-$arch"
    rm -rf "$stage"
    mkdir -p "$stage"
    # 1) repo-cache histórico (si existe): NAR locales con URL relativa y
    #    nix-cache-info; se conserva para compatibilidad de paths antiguos.
    rm -f "$tmp/repo-cache-$src-$arch.tar.gz"
    if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "repo-cache-$src-$arch.tar.gz" 2>/dev/null; then
      if ! tar -xzf "$tmp/repo-cache-$src-$arch.tar.gz" -C "$stage"; then
        echo "pages: AVISO: repo-cache histórico de $src/$arch corrupto; no se publica" >&2
        continue
      fi
    fi
    # 2) índice de narinfos acumulado (incluye URLs de shard de lotes nuevos).
    rm -f "$tmp/narinfo-index-$src-$arch.tar.gz"
    if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "narinfo-index-$src-$arch.tar.gz" 2>/dev/null; then
      if ! tar -xzf "$tmp/narinfo-index-$src-$arch.tar.gz" -C "$stage"; then
        echo "pages: AVISO: narinfo-index de $src/$arch corrupto; no se publica" >&2
        continue
      fi
    fi
    if [ ! -f "$stage/nix-cache-info" ]; then
      printf 'StoreDir: /data/data/com.termux/files/usr/nix/store\nWantMassQuery: 1\nPriority: 30\n' \
        > "$stage/nix-cache-info"
    fi
    cp "$tmp/catalog-$src-$arch.tsv" "$stage/catalog-$arch.tsv"
    cp "$tmp/catalog-$src-$arch.tsv.sig" "$stage/catalog-$arch.tsv.sig"
    # Flake nativo por fuente (M21): tarball + firma ligeros junto al
    # catálogo (sin extraer en Pages). Solo se sirve si la firma verifica.
    _flake_tar="termux-${src#termux-}-flake.tar.gz"
    rm -f "$tmp/$_flake_tar" "$tmp/$_flake_tar.sig"
    if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "$_flake_tar" \
        --pattern "$_flake_tar.sig" 2>/dev/null; then
      if openssl pkeyutl -verify -pubin \
          -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
          -in "$tmp/$_flake_tar" \
          -sigfile "$tmp/$_flake_tar.sig" >/dev/null 2>&1; then
        cp "$tmp/$_flake_tar" "$stage/$_flake_tar"
        cp "$tmp/$_flake_tar.sig" "$stage/$_flake_tar.sig"
      else
        echo "pages: AVISO: flake de $src/$arch sin firma válida; no se sirve" >&2
      fi
    fi
    # Inventario firmado por fuente (incremental): Pages lo sirve ligero para
    # que build-catalog lo reutilice como fachada.
    rm -f "$tmp/inventory-$src-$arch.json" "$tmp/inventory-$src-$arch.json.sig"
    if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "inventory-$src-$arch.json" \
        --pattern "inventory-$src-$arch.json.sig" 2>/dev/null; then
      if python3 "$root/scripts/cache-inventory.py" verify \
          --inventory "$tmp/inventory-$src-$arch.json" \
          --sig "$tmp/inventory-$src-$arch.json.sig" \
          --pubkey "$root/keys/catalog-metadata.pub.pem" \
          --arch "$arch" >/dev/null 2>&1; then
        cp "$tmp/inventory-$src-$arch.json" "$stage/inventory.json"
        cp "$tmp/inventory-$src-$arch.json.sig" "$stage/inventory.json.sig"
      else
        echo "pages: AVISO: inventario de $src/$arch inválido; no se publica" >&2
      fi
    fi
    # Fail-closed: ninguna fila ni referencia de cierre sin narinfo+NAR real.
    # Las dependencias de termux-main pueden resolverse desde la caché de
    # main ya montada en cache/<arch> (el cliente la tiene como substituter
    # acumulativo); así no se duplican NARs de main en los shards de la fuente.
    if python3 "$root/scripts/validate-pages-cache.py" \
        --dest "$stage" --catalog "$stage/catalog-$arch.tsv" \
        --repo "$repo" --asset-cache "$asset_cache" \
        --fallback-dir "$dest/cache/$arch" \
        > "$tmp/validate-$src-$arch.json"; then
      mkdir -p "$dest/cache/repos/$src/$arch"
      cp -a "$stage"/. "$dest/cache/repos/$src/$arch"/
      echo "pages: cache/repos/$src/$arch con catálogo firmado y caché validada: $(cat "$tmp/validate-$src-$arch.json")" >&2
    else
      echo "pages: AVISO: caché de $src/$arch no valida fail-closed; no se publica su catálogo" >&2
    fi
  done
done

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
