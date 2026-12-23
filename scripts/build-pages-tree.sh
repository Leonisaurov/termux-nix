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

# Descarga assets de un Release con una sola llamada API (gh api por tag) y
# las URLs directas de cada asset (sin API). Devuelve 0 si descargó algo, 42
# si el Release/patrón no existe todavía (ausencia esperada) y aborta
# fail-closed ante cualquier otro error (p. ej. límite de API 403, B13).
gh_dl() {
  local dir=$1 tag=$2
  shift 2
  local pats=()
  while [ $# -gt 0 ]; do
    if [ "$1" = "--pattern" ]; then
      pats+=("$2"); shift 2
    else
      pats+=("$1"); shift
    fi
  done
  mkdir -p "$dir"
  local meta err list
  meta="$tmp/rel-$tag-${RANDOM}.json"
  err="$tmp/gh-err"
  list="$tmp/assets-$tag-${RANDOM}.tsv"
  if ! gh api "repos/$repo/releases/tags/$tag" >"$meta" 2>"$err"; then
    if grep -qiE 'rate limit|HTTP 403|HTTP 401|HTTP 5[0-9][0-9]' "$err"; then
      echo "pages: ERROR: API falló al leer Release $tag: $(tr '\n' ' ' < "$err" | cut -c1-300)" >&2
      exit 1
    fi
    if grep -qE 'HTTP 404|Not Found' "$err" || \
        grep -q '"status":"404"' "$meta" 2>/dev/null; then
      return 42
    fi
    echo "pages: ERROR: gh api falló para Release $tag: $(tr '\n' ' ' < "$err" | cut -c1-300)" >&2
    exit 1
  fi
  if ! python3 - "$meta" "$list" "${pats[@]}" <<'PY'
import fnmatch, json, sys
meta, out, *patterns = sys.argv[1:]
doc = json.load(open(meta, encoding="utf-8"))
assets = doc.get("assets") if isinstance(doc, dict) else None
if not isinstance(assets, list):
    raise SystemExit("Release sin lista de assets")
with open(out, "w", encoding="utf-8") as fh:
    for a in assets:
        if not isinstance(a, dict):
            continue
        name = a.get("name")
        url = a.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        if any(fnmatch.fnmatchcase(name, p) for p in patterns):
            fh.write(f"{url}\t{name}\n")
PY
  then
    echo "pages: ERROR: assets inválidos del Release $tag" >&2
    exit 1
  fi
  if [ ! -s "$list" ]; then
    return 42
  fi
  while IFS=$'\t' read -r url name; do
    [ -n "$url" ] || continue
    case "$name" in
      */../*|../*|*/*|.) echo "pages: ERROR: nombre de asset inválido: $name" >&2; exit 1;;
    esac
    # Cache-buster: un asset reemplazado en el Release puede servirse aún
    # obsoleto por CDN con la misma URL; cada descarga lleva query única.
    case "$url" in
      *\?*) sep='&' ;;
      *) sep='?' ;;
    esac
    curl -fsSL --retry 3 -o "$dir/$name" \
      "${url}${sep}cb=${GITHUB_RUN_ID:-0}-${GITHUB_RUN_ATTEMPT:-0}-${RANDOM}-${name}" || {
      echo "pages: ERROR: descarga falló: $name" >&2
      exit 1
    }
  done < "$list"
  return 0
}

for arch in x86_64 aarch64; do
  mkdir -p "$dest/cache/$arch"
done
# Índices e inventarios de main: una descarga para ambos arches y ambos
# grupos (evita ~4 llamadas API por run de Pages).
rc=0; gh_dl "$tmp/cc" "$tag" \
  --pattern "narinfo-index-*" --pattern "inventory-*" || rc=$?
if [ "$rc" = 0 ]; then
  for arch in x86_64 aarch64; do
    if [ -f "$tmp/cc/narinfo-index-$arch.tar.gz" ]; then
      tar -xzf "$tmp/cc/narinfo-index-$arch.tar.gz" -C "$dest/cache/$arch"
      echo "pages: cache/$arch con $(find "$dest/cache/$arch" -name '*.narinfo' | wc -l) narinfos" >&2
    else
      echo "pages: sin índice para $arch todavía" >&2
    fi
    # Inventario compacto firmado (M21/perf): build-catalog lo descarga una vez
    # desde Pages y sustituye las consultas HTTP narinfo individuales. Si la
    # publicación aún no lo ha subido, no se copia (el fallback de
    # prepare-remote-inventory.sh usa el manifest firmado + narinfo-index).
    if [ -f "$tmp/cc/inventory-$arch.json" ] && \
        [ -f "$tmp/cc/inventory-$arch.json.sig" ]; then
      if python3 "$root/scripts/cache-inventory.py" verify \
          --inventory "$tmp/cc/inventory-$arch.json" \
          --sig "$tmp/cc/inventory-$arch.json.sig" \
          --pubkey "$root/keys/catalog-metadata.pub.pem" --arch "$arch" \
          >/dev/null 2>&1; then
        cp "$tmp/cc/inventory-$arch.json" "$dest/cache/$arch/inventory.json"
        cp "$tmp/cc/inventory-$arch.json.sig" "$dest/cache/$arch/inventory.json.sig"
        echo "pages: cache/$arch con inventario firmado" >&2
      else
        echo "pages: AVISO: inventario-$arch.json inválido o sin firma válida; no se publica" >&2
      fi
    fi
  done
elif [ "$rc" = 42 ]; then
  for arch in x86_64 aarch64; do
    echo "pages: sin índice para $arch todavía" >&2
  done
else
  exit 1
fi

# Flake agregador remoto multiarch vigente (si ya está publicado en
# catalog-snapshots): se sirve en cache/termux-multiarch/ con su flake.nix,
# flake.lock, latest.json firmado y tarball `termux-multiarch.tar.gz`.
mkdir -p "$dest/cache/termux-multiarch"
hist_tag=catalog-snapshots
rc=0; gh_dl "$tmp/cs" "$hist_tag" --pattern "termux-multiarch-latest.json*" || rc=$?
if [ "$rc" = 0 ] && [ -f "$tmp/cs/termux-multiarch-latest.json" ]; then
  cp "$tmp/cs/termux-multiarch-latest.json" "$dest/cache/termux-multiarch/latest.json"
  if [ -f "$tmp/cs/termux-multiarch-latest.json.sig" ]; then
    cp "$tmp/cs/termux-multiarch-latest.json.sig" \
      "$dest/cache/termux-multiarch/latest.json.sig"
  fi
  agg_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' \
    "$dest/cache/termux-multiarch/latest.json" 2>/dev/null || true)
  rc=0
  # El tarball inmutable del agregador puede vivir en otro Release de
  # metadatos (p.ej. catalog-snapshots-2 por el tope de 1000 assets B13/B14):
  # se deriva el tag de la URL firmada de latest.json.
  agg_tag=$hist_tag
  if [ -n "$agg_id" ]; then
    agg_tag=$(python3 - "$dest/cache/termux-multiarch/latest.json" "$hist_tag" <<'PY'
import json, re, sys
try:
    doc = json.load(open(sys.argv[1]))
    url = str((doc.get("tarball") or {}).get("url", ""))
except Exception:
    url = ""
m = re.search(r"/releases/download/([^/]+)/", url)
print(m.group(1) if m else sys.argv[2])
PY
)
    gh_dl "$tmp/cs" "$agg_tag" \
      --pattern "termux-multiarch-$agg_id.tar.gz*" || rc=$?
  else
    rc=42
  fi
  if [ "$rc" = 0 ] && [ -f "$tmp/cs/termux-multiarch-$agg_id.tar.gz" ]; then
    cp "$tmp/cs/termux-multiarch-$agg_id.tar.gz" \
      "$dest/cache/termux-multiarch/termux-multiarch.tar.gz"
    if [ -f "$tmp/cs/termux-multiarch-$agg_id.tar.gz.sig" ]; then
      cp "$tmp/cs/termux-multiarch-$agg_id.tar.gz.sig" \
        "$dest/cache/termux-multiarch/termux-multiarch.tar.gz.sig"
    fi
    mkdir -p "$dest/cache/termux-multiarch/flake"
    tar -xzf "$dest/cache/termux-multiarch/termux-multiarch.tar.gz" \
      -C "$dest/cache/termux-multiarch/flake"
    echo "pages: cache/termux-multiarch con flake agregador $agg_id" >&2
  elif [ "$rc" = 0 ] || [ "$rc" = 42 ]; then
    echo "pages: latest.json sin tarball del agregador" >&2
  else
    exit 1
  fi
elif [ "$rc" = 0 ] || [ "$rc" = 42 ]; then
  echo "pages: sin flake agregador remoto todavía" >&2
else
  exit 1
fi

# Catálogos firmados por fuente (M21 pilots): del Release repo-pilots a
# cache/repos/<id>/<arch>/. Solo se publica si la firma ed25519 verifica y
# validate-pages-cache.py comprueba fail-closed que cada fila y su cierre
# tienen narinfo y NAR resoluble (local del repo-cache histórico o asset de
# un shard nar-pilot-<src>-<arch>-N en Releases).
asset_cache="$tmp/pages-assets"
mkdir -p "$asset_cache"
# Una sola descarga de repo-pilots para todos los catálogos/flakes/
# inventarios/índices de fuentes (antes eran ~64 llamadas API por run).
rp="$tmp/rp"
rc=0; gh_dl "$rp" repo-pilots \
  --pattern "catalog-*" --pattern "repo-cache-*" --pattern "narinfo-index-*" \
  --pattern "inventory-*" --pattern "*-flake.tar.gz*" || rc=$?
if [ "$rc" != 0 ] && [ "$rc" != 42 ]; then
  exit 1
fi
# Fuentes derivadas de los catálogos firmados presentes en repo-pilots:
# cualquier catalog-<src>-<arch>.tsv (incluidos los componentes extra TUR,
# p. ej. termux-tur-continuous) se publica sin lista fija. Un catálogo sin
# firma válida nunca se sirve (ver bucle inferior).
all_sources=()
for cat_file in "$rp"/catalog-*-x86_64.tsv "$rp"/catalog-*-aarch64.tsv; do
  [ -f "$cat_file" ] || continue
  cat_name=$(basename "$cat_file" .tsv)
  cat_name=${cat_name#catalog-}
  cat_src=${cat_name%-x86_64}
  cat_src=${cat_src%-aarch64}
  [ -n "$cat_src" ] || continue
  all_sources+=("$cat_src")
done
# Los orígenes base primero (x11/root/glibc/tur) para que sus cachés ya
# montadas sirvan de respaldo fail-closed a las deps cruzadas de los
# componentes extra (p. ej. on-device depende de termux-tur/moarvm).
sources=()
for base_src in termux-x11 termux-root termux-glibc termux-tur; do
  for seen_src in "${all_sources[@]}"; do
    if [ "$seen_src" = "$base_src" ]; then
      sources+=("$seen_src")
      break
    fi
  done
done
if [ "${#all_sources[@]}" -gt 0 ]; then
  while IFS= read -r extra_src; do
    [ -n "$extra_src" ] || continue
    case "$extra_src" in
      termux-x11|termux-root|termux-glibc|termux-tur) continue ;;
    esac
    sources+=("$extra_src")
  done < <(printf '%s\n' "${all_sources[@]}" | LC_ALL=C sort -u)
fi

staged=()
for src in "${sources[@]}"; do
  for arch in x86_64 aarch64; do
    cat_tsv="$rp/catalog-$src-$arch.tsv"
    cat_sig="$cat_tsv.sig"
    if [ ! -f "$cat_tsv" ] || [ ! -f "$cat_sig" ]; then
      continue
    fi
    if ! openssl pkeyutl -verify -pubin \
        -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
        -in "$cat_tsv" -sigfile "$cat_sig" >/dev/null 2>&1; then
      echo "pages: AVISO: catálogo de $src/$arch sin firma válida; no se publica" >&2
      continue
    fi
    stage="$tmp/src-stage-$src-$arch"
    rm -rf "$stage"
    mkdir -p "$stage"
    # 1) repo-cache histórico (si existe): NAR locales con URL relativa y
    #    nix-cache-info; se conserva para compatibilidad de paths antiguos.
    if [ -f "$rp/repo-cache-$src-$arch.tar.gz" ]; then
      if ! tar -xzf "$rp/repo-cache-$src-$arch.tar.gz" -C "$stage"; then
        echo "pages: AVISO: repo-cache histórico de $src/$arch corrupto; no se publica" >&2
        continue
      fi
    fi
    # 2) índice de narinfos acumulado (incluye URLs de shard de lotes nuevos).
    if [ -f "$rp/narinfo-index-$src-$arch.tar.gz" ]; then
      if ! tar -xzf "$rp/narinfo-index-$src-$arch.tar.gz" -C "$stage"; then
        echo "pages: AVISO: narinfo-index de $src/$arch corrupto; no se publica" >&2
        continue
      fi
    fi
    if [ ! -f "$stage/nix-cache-info" ]; then
      printf 'StoreDir: /data/data/com.termux/files/usr/nix/store\nWantMassQuery: 1\nPriority: 30\n' \
        > "$stage/nix-cache-info"
    fi
    cp "$cat_tsv" "$stage/catalog-$arch.tsv"
    cp "$cat_sig" "$stage/catalog-$arch.tsv.sig"
    # Flake nativo por fuente (M21): tarball + firma ligeros junto al
    # catálogo (sin extraer en Pages). Solo se sirve si la firma verifica.
    # En repo-pilots el asset lleva arquitectura (si no, un mismo nombre
    # para x86_64/aarch64 hacía que Pages sirviera en una arch el tarball
    # de la otra); en cache/repos/<id>/<arch>/ se conserva el nombre que
    # espera el cliente.
    _flake_asset="termux-${src#termux-}-${arch}-flake.tar.gz"
    _flake_tar="termux-${src#termux-}-flake.tar.gz"
    if [ -f "$rp/$_flake_asset" ] && [ -f "$rp/$_flake_asset.sig" ]; then
      if openssl pkeyutl -verify -pubin \
          -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
          -in "$rp/$_flake_asset" \
          -sigfile "$rp/$_flake_asset.sig" >/dev/null 2>&1; then
        cp "$rp/$_flake_asset" "$stage/$_flake_tar"
        cp "$rp/$_flake_asset.sig" "$stage/$_flake_tar.sig"
      else
        echo "pages: AVISO: flake de $src/$arch sin firma válida; no se sirve" >&2
      fi
    fi
    # Inventario firmado por fuente (incremental): Pages lo sirve ligero para
    # que build-catalog lo reutilice como fachada.
    inv_json="$rp/inventory-$src-$arch.json"
    inv_sig="$inv_json.sig"
    if [ -f "$inv_json" ] && [ -f "$inv_sig" ]; then
      if python3 "$root/scripts/cache-inventory.py" verify \
          --inventory "$inv_json" --sig "$inv_sig" \
          --pubkey "$root/keys/catalog-metadata.pub.pem" \
          --arch "$arch" >/dev/null 2>&1; then
        cp "$inv_json" "$stage/inventory.json"
        cp "$inv_sig" "$stage/inventory.json.sig"
      else
        echo "pages: AVISO: inventario de $src/$arch inválido; no se publica" >&2
      fi
    fi
    staged+=("$src:$arch")
  done
done

# Fail-closed en dos fases: todas las fuentes se montan en su stage antes de
# validar, de modo que dependencias cruzadas mutuas (termux-tur ->
# termux-tur-on-device/perl-net-ssleay y on-device -> termux-tur/moarvm)
# resuelvan contra el stage de la otra fuente. Las filas propias siguen
# exigiendo narinfo dentro de $stage; solo las referencias de cierre usan
# fallback (main en cache/<arch> y los demás stages de la misma arch).
for pair in "${staged[@]}"; do
  src=${pair%:*}; arch=${pair#*:}
  stage="$tmp/src-stage-$src-$arch"
  fallback_args=(--fallback-dir "$dest/cache/$arch")
  for other_pair in "${staged[@]}"; do
    other_src=${other_pair%:*}; other_arch=${other_pair#*:}
    [ "$other_arch" = "$arch" ] || continue
    [ "$other_src" = "$src" ] && continue
    fallback_args+=(--fallback-dir "$tmp/src-stage-$other_src-$arch")
  done
  if python3 "$root/scripts/validate-pages-cache.py" \
      --dest "$stage" --catalog "$stage/catalog-$arch.tsv" \
      --repo "$repo" --asset-cache "$asset_cache" \
      "${fallback_args[@]}" \
      > "$tmp/validate-$src-$arch.json" 2> "$tmp/validate-$src-$arch.err"; then
    mkdir -p "$dest/cache/repos/$src/$arch"
    cp -a "$stage"/. "$dest/cache/repos/$src/$arch"/
    echo "pages: cache/repos/$src/$arch con catálogo firmado y caché validada: $(cat "$tmp/validate-$src-$arch.json")" >&2
  else
    # Fail-closed de publicación: un catálogo firmado presente en
    # repo-pilots que no valida NO se omite en silencio (omitirlo pisaría
    # el despliegue anterior y dejaría de servir la fuente). Se aborta el
    # árbol completo para conservar el último Pages válido.
    echo "pages: ERROR: caché de $src/$arch no valida fail-closed; se aborta el despliegue: $(cat "$tmp/validate-$src-$arch.err")" >&2
    exit 1
  fi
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
