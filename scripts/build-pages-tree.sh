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
# cache/repos/<id>/<arch>/. Solo se copian si la firma ed25519 verifica con
# la clave pública embarcada; nunca pisan cache/<arch> de termux-main.
for src in termux-x11 termux-root termux-glibc termux-tur; do
  for arch in x86_64 aarch64; do
    rm -f "$tmp/catalog-$src-$arch.tsv" "$tmp/catalog-$src-$arch.tsv.sig"
    if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
        --pattern "catalog-$src-$arch.tsv" \
        --pattern "catalog-$src-$arch.tsv.sig" 2>/dev/null; then
      if openssl pkeyutl -verify -pubin \
          -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
          -in "$tmp/catalog-$src-$arch.tsv" \
          -sigfile "$tmp/catalog-$src-$arch.tsv.sig" >/dev/null 2>&1; then
        # Binary cache por fuente en la raíz cache/repos/<id>/<arch>/:
        # `repo-cache-…tar.gz` ya trae nix-cache-info, <hash>.narinfo y
        # nar/<hash>.nar.xz (caché completa de `nix copy`). Extraer el
        # narinfo-index suelto en narinfo/ dejaba URLs rotas y sin
        # nix-cache-info: Nix ignoraba la caché y el NAR no se resolvía.
        mkdir -p "$dest/cache/repos/$src/$arch"
        cp "$tmp/catalog-$src-$arch.tsv" "$dest/cache/repos/$src/$arch/catalog-$arch.tsv"
        cp "$tmp/catalog-$src-$arch.tsv.sig" "$dest/cache/repos/$src/$arch/catalog-$arch.tsv.sig"
        rm -f "$tmp/repo-cache-$src-$arch.tar.gz"
        if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
            --pattern "repo-cache-$src-$arch.tar.gz" 2>/dev/null; then
          # Fail-closed (M21): un tar corrupto aborta la publicación de la
          # fuente entera (antes `|| true` servía un catálogo firmado cuyas
          # URLs de NAR apuntaban a una caché incompleta). Se extrae a un
          # directorio temporal y solo se instala si es completo: cada fila
          # del catálogo tiene su narinfo servido.
          _rc_stage="$tmp/repo-cache-stage-$src-$arch"
          mkdir -p "$_rc_stage"
          if tar -xzf "$tmp/repo-cache-$src-$arch.tar.gz" -C "$_rc_stage"; then
            # El tar puede ser SOLO delta (solo NAR nuevos del lote): la
            # completitud se valida contra la unión de lo ya servido en
            # dest + lo que trae stage, y para cada fila del catálogo se
            # exige su <store basename>.narinfo y que el NAR referenciado
            # exista en alguno de los dos. Antes se contaba stage a secas:
            # un republicado sin delta nuevo (p.ej. solo el flake) tiraba
            # el catálogo firmado por "caché incompleta".
            if python3 - "$_rc_stage" "$dest/cache/repos/$src/$arch" \
                "$dest/cache/repos/$src/$arch/catalog-$arch.tsv" <<'PY'
import os, sys
stage, dest, catalog = sys.argv[1:4]

def narinfos(root):
    found = {}
    for base, _dirs, files in os.walk(root):
        for f in files:
            if f.endswith(".narinfo"):
                found[f] = os.path.join(base, f)
    return found

def nar_present(root, url):
    # URL de nix copy: nar/<filehash>.nar.<comp>
    return bool(url) and os.path.isfile(os.path.join(root, url))

have = narinfos(dest)
have.update(narinfos(stage))
missing = []
bad_nar = []
rows = 0
for line in open(catalog, encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) < 3 or not parts[2]:
        continue
    rows += 1
    # nix copy --to file:// nombra <hash32>.narinfo (no el basename entero).
    name = os.path.basename(parts[2]).split("-", 1)[0] + ".narinfo"
    p = have.get(name)
    if not p:
        missing.append(name)
        continue
    url = ""
    for raw in open(p, encoding="utf-8", errors="replace"):
        k, _, v = raw.partition(":")
        if k.strip() == "URL":
            url = v.strip()
            break
    if not url:
        bad_nar.append(name)
    elif not nar_present(stage, url) and not nar_present(dest, url):
        bad_nar.append(name)
if rows == 0:
    sys.stderr.write("catálogo vacío: no se publica\n"); raise SystemExit(1)
if missing:
    sys.stderr.write(
        f"caché incompleta: faltan {len(missing)} narinfos (p.ej. {missing[0]})\n")
    raise SystemExit(1)
if bad_nar:
    sys.stderr.write(
        f"caché incompleta: NAR ausente para {len(bad_nar)} paths (p.ej. {bad_nar[0]})\n")
    raise SystemExit(1)
PY
            then
              cp -a "$_rc_stage"/. "$dest/cache/repos/$src/$arch"/
            else
              echo "pages: AVISO: caché de $src/$arch incompleta; no se publica su catálogo" >&2
              rm -f "$dest/cache/repos/$src/$arch/catalog-$arch.tsv" \
                    "$dest/cache/repos/$src/$arch/catalog-$arch.tsv.sig"
            fi
          else
            echo "pages: AVISO: tar de caché de $src/$arch ilegible; no se publica" >&2
            rm -f "$dest/cache/repos/$src/$arch/catalog-$arch.tsv" \
                  "$dest/cache/repos/$src/$arch/catalog-$arch.tsv.sig"
          fi
        fi
        # Flake nativo por fuente (M21): tarball + firma ligeros junto al
        # catálogo (sin extraer en Pages). Solo se sirve si la firma
        # verifica; el cliente lo descarga y contrasta su coherencia.
        # $src ya incluye el prefijo (termux-x11): el asset es
        # termux-x11-flake.tar.gz, no termux-termux-x11-…
        _flake_tar="termux-${src#termux-}-flake.tar.gz"
        rm -f "$tmp/$_flake_tar" "$tmp/$_flake_tar.sig"
        if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
            --pattern "$_flake_tar" \
            --pattern "$_flake_tar.sig" 2>/dev/null; then
          if openssl pkeyutl -verify -pubin \
              -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
              -in "$tmp/$_flake_tar" \
              -sigfile "$tmp/$_flake_tar.sig" >/dev/null 2>&1; then
            cp "$tmp/$_flake_tar" "$dest/cache/repos/$src/$arch/"
            cp "$tmp/$_flake_tar.sig" "$dest/cache/repos/$src/$arch/"
            echo "pages: cache/repos/$src/$arch con flake nativo firmado" >&2
          else
            echo "pages: AVISO: flake de $src/$arch sin firma válida; no se sirve" >&2
          fi
        fi
        # Inventario firmado por fuente (incremental): Pages lo sirve
        # ligero para que build-catalog lo reutilice como fachada.
        rm -f "$tmp/inventory-$src-$arch.json" "$tmp/inventory-$src-$arch.json.sig"
        if gh release download repo-pilots --repo "$repo" --dir "$tmp" --clobber \
            --pattern "inventory-$src-$arch.json" \
            --pattern "inventory-$src-$arch.json.sig" 2>/dev/null; then
          if python3 "$root/scripts/cache-inventory.py" verify \
              --inventory "$tmp/inventory-$src-$arch.json" \
              --sig "$tmp/inventory-$src-$arch.json.sig" \
              --pubkey "$root/keys/catalog-metadata.pub.pem" \
              --arch "$arch" >/dev/null 2>&1; then
            cp "$tmp/inventory-$src-$arch.json" "$dest/cache/repos/$src/$arch/inventory.json"
            cp "$tmp/inventory-$src-$arch.json.sig" "$dest/cache/repos/$src/$arch/inventory.json.sig"
            echo "pages: cache/repos/$src/$arch con inventario firmado" >&2
          else
            echo "pages: AVISO: inventario de $src/$arch inválido; no se publica" >&2
          fi
        fi
        echo "pages: cache/repos/$src/$arch con catálogo firmado" >&2
      else
        echo "pages: AVISO: catálogo de $src/$arch sin firma válida; no se publica" >&2
      fi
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
