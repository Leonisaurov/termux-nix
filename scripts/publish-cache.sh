#!/usr/bin/env bash
# Publica la binary cache HTTP plana del catálogo a partir de los tars
# acumulados en un Release: firma con la clave de producción, verifica,
# indexa (narinfo + NAR individual) y sube los NAR como assets de Releases
# por shards. Reanudable por estado: cada tar procesado se anota y no se
# repite.
#
# Requisitos: nix con soporte de binary cache, gh autenticado (GH_TOKEN),
# python3, curl, tar. Pensado para el runner de GitHub Actions.
#
# Variables:
#   ARCH              arquitectura (x86_64|aarch64)
#   REPO              owner/repo
#   SOURCE_TAG        Release con catalog-done/state/index (default catalog-cache)
#   RUN_ID            identificador del run para los shards (default: número)
#   NAR_TAG_PREFIX    prefijo de los Releases de NAR (default nar-$ARCH-$RUN_ID)
#   MAX_TARS          tars a procesar en esta ejecución (default 1)
#   MAX_ASSETS        NARs por shard (default 900)
#   NARINFO_INDEX_TAR índice acumulado (tar.gz de narinfos)
#   STATE_FILE        estado JSON de publicación
#   WORK              directorio de trabajo
#   KEY_FILE          clave secreta de producción
#   PUBLIC_KEY_FILE   clave pública de producción
#   METADATA_KEY_FILE clave ed25519 para firmar catalog.tsv/manifest.json
#                     (si está definida, la firma es obligatoria)
#   PACKAGES_JSON     packages.json del conversor: si existe se genera y
#                     publica el flake perezoso (termux-flake.tar.gz firmado)
#   REUSE_FLAKE_TAR   flake.tar.gz previo con catalog.json/S2 completos:
#                     opcional, para regenerar el flake si el índice APT en
#                     vivo derivó y no permite reconstruir los .drv exactos.
#   S2_PACKAGES       receta S2 (default: s2/packages.json del repo si existe)
#                     que gen-flake.py incorpora al flake; no altera catalog.tsv
set -euo pipefail
export LC_ALL=C
# nix store sign/verify son comandos de nix-command.
export NIX_CONFIG="${NIX_CONFIG:-experimental-features = nix-command flakes}"

: "${ARCH:?}" "${REPO:?}" "${WORK:?}" "${KEY_FILE:?}" "${PUBLIC_KEY_FILE:?}"
SOURCE_TAG=${SOURCE_TAG:-catalog-cache}
# Índices mutables (snapshots-<arch>.json, remote-state, latest) viven en
# INDEX_TAG. Los assets inmutables de snapshots nuevos y el tarball agregador
# pueden ir a SNAPSHOT_TAG cuando INDEX_TAG alcanzó el tope de 1000 assets
# (B13/B14); los snapshots históricos permanecen en su Release de origen.
INDEX_TAG=${INDEX_TAG:-catalog-snapshots}
SNAPSHOT_TAG=${SNAPSHOT_TAG:-$INDEX_TAG}
RUN_ID=${RUN_ID:-local}
NAR_TAG_PREFIX=${NAR_TAG_PREFIX:-nar-$ARCH}
MAX_TARS=${MAX_TARS:-1}
MAX_ASSETS=${MAX_ASSETS:-900}
NARINFO_INDEX_TAR=${NARINFO_INDEX_TAR:-$WORK/narinfo-index-$ARCH.tar.gz}
STATE_FILE=${STATE_FILE:-$WORK/cache-publish-state-$ARCH.json}
DONE_FILE=${DONE_FILE:-$WORK/catalog-done-$ARCH.tsv}
CATALOG_OUT=${CATALOG_OUT:-$WORK/catalog.tsv}
MANIFEST_OUT=${MANIFEST_OUT:-$WORK/publish-manifest-$ARCH.json}
NAR_URL_TEMPLATE=${NAR_URL_TEMPLATE:-https://github.com/$REPO/releases/download/$NAR_TAG_PREFIX-{shard}}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

die() { echo "publish-cache: $*" >&2; exit 1; }
# Fallo de transporte/API tras agotar reintentos: el workflow puede reintentar
# el paso de forma controlada solo con este código (75), nunca enmascarando
# errores de lógica/integridad (que salen con 1).
die_net() { echo "publish-cache: error transitorio de red/API tras reintentos: $*" >&2; exit 75; }
note() { echo "publish-cache: $*" >&2; }

# --- Descarga/subida robusta ------------------------------------------------
# Cada asset se descarga a un temporal y solo se mueve a su destino si su
# tamaño (y sha256 si la API lo publica en `digest`) coincide con los
# metadatos del Release. Un reset de conexión, timeout o fichero truncado se
# reintenta con backoff; nunca se procesa ni se marca estado con un parcial.
RELEASE_META_DIR=""
fetch_release_assets_json() { # tag outfile
  local tag=$1 out=$2 attempt tmp="$2.tmp.$$"
  for attempt in 1 2 3; do
    if gh release view "$tag" --repo "$REPO" --json assets > "$tmp" 2>/dev/null \
        && mv -f "$tmp" "$out"; then
      return 0
    fi
    rm -f "$tmp"
    note "no se pudo leer el Release $tag (intento $attempt); reintentando"
    sleep $((attempt * 5))
  done
  return 1
}

refresh_release_meta() { # tag
  local tag=$1 json
  json="$RELEASE_META_DIR/${tag//\//_}.json"
  rm -f "$json"
  fetch_release_assets_json "$tag" "$json"
}

asset_meta_for() { # tag name -> "size<TAB>digest" (rc 0) | rc 1 ausente | rc 2 sin meta
  local tag=$1 name=$2 json
  json="$RELEASE_META_DIR/${tag//\//_}.json"
  if [ ! -f "$json" ]; then
    fetch_release_assets_json "$tag" "$json" || return 2
  fi
  python3 - "$json" "$name" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(2)
asset = next((a for a in data.get("assets", [])
              if isinstance(a, dict) and a.get("name") == sys.argv[2]), None)
if asset is None:
    sys.exit(1)
print(f"{asset.get('size', 0)}\t{asset.get('digest') or ''}")
PY
}

release_asset_names() { # tag outfile
  local tag=$1 out=$2 json
  json="$RELEASE_META_DIR/${tag//\//_}.json"
  refresh_release_meta "$tag" || return 1
  python3 - "$json" <<'PY' > "$out"
import json, sys
data = json.load(open(sys.argv[1]))
for asset in data.get("assets", []):
    if isinstance(asset, dict) and asset.get("name"):
        print(asset["name"])
PY
}

verify_local_asset() { # path name tag
  local path=$1 name=$2 tag=$3 meta size digest actual_size actual_hash
  [ -f "$path" ] || return 1
  meta=$(asset_meta_for "$tag" "$name") || return 1
  size=${meta%%$'\t'*}
  digest=${meta#*$'\t'}
  actual_size=$(wc -c < "$path" | tr -d ' ')
  if [ -n "$size" ] && [ "$size" != 0 ] && [ "$actual_size" != "$size" ]; then
    note "tamaño de $name no coincide: $actual_size != $size"
    return 1
  fi
  case "${digest:-}" in
    sha256:*)
      actual_hash="sha256:$(sha256sum "$path" | awk '{print $1}')"
      if [ "$actual_hash" != "$digest" ]; then
        note "sha256 de $name no coincide con el del Release"
        return 1
      fi
      ;;
  esac
  return 0
}

download_release_asset() { # name dest [attempts] [tag]
  local name=$1 dest=$2 attempts=${3:-4} tag=${4:-$SOURCE_TAG} attempt tmpdir tmpfile
  tmpdir=$(mktemp -d "$WORK/dl.XXXXXX")
  for attempt in $(seq 1 "$attempts"); do
    tmpfile=$tmpdir/$(basename "$name")
    rm -f "$tmpfile"
    if gh release download "$tag" --repo "$REPO" --dir "$tmpdir" \
        --pattern "$name" --clobber 2>/dev/null; then
      if ! verify_local_asset "$tmpfile" "$name" "$tag"; then
        # Metadatos posiblemente obsoletos (asset nuevo de otro run): refresca.
        refresh_release_meta "$tag" || true
      fi
      if verify_local_asset "$tmpfile" "$name" "$tag"; then
        mkdir -p "$(dirname "$dest")"
        mv -f "$tmpfile" "$dest"
        rm -rf "$tmpdir"
        return 0
      fi
      note "descarga incompleta o corrupta de $name (intento $attempt); reintentando"
    else
      note "fallo de red al descargar $name (intento $attempt); reintentando"
    fi
    sleep $((attempt * 5))
  done
  rm -rf "$tmpdir"
  return 1
}

upload_release_assets() { # tag file...
  local tag=$1 attempt
  shift
  [ $# -gt 0 ] || return 0
  for attempt in 1 2 3 4; do
    if gh release upload "$tag" "$@" --repo "$REPO" --clobber; then
      rm -f "$RELEASE_META_DIR/${tag//\//_}.json"
      return 0
    fi
    note "reintento de subida a $tag ($attempt)"
    sleep $((attempt * 10))
  done
  return 1
}

verify_uploaded_assets() { # tag file...
  local tag=$1 attempt file ok
  shift
  for attempt in 1 2 3; do
    refresh_release_meta "$tag" || { sleep $((attempt * 5)); continue; }
    ok=1
    for file in "$@"; do
      if ! verify_local_asset "$file" "$(basename "$file")" "$tag"; then
        ok=0
        break
      fi
    done
    [ "$ok" -eq 1 ] && return 0
    note "assets de $tag aún no verificables (intento $attempt); reintentando"
    sleep $((attempt * 5))
  done
  return 1
}

release_lookup_state() { # tag -> present|absent; rc!=0 si error/ambiguo
  local tag=$1 out rc=0
  out=$(python3 "$SCRIPT_DIR/gh-release-state.py" --repo "$REPO" --tag "$tag" 2>/dev/null) || rc=$?
  [ "$rc" -eq 0 ] || return 1
  printf '%s' "$out" | python3 -c \
    'import json,sys; print(json.load(sys.stdin)["state"])' 2>/dev/null
}

ensure_release() { # tag title notes  (lookup fail-closed, CI-006)
  local tag=$1 title=$2 notes=$3 attempt state
  for attempt in 1 2 3 4 5; do
    if state=$(release_lookup_state "$tag"); then
      case "$state" in
        present) return 0 ;;
        absent)
          if gh release create "$tag" --repo "$REPO" --title "$title" \
              --latest=false --notes "$notes" >/dev/null 2>&1; then
            return 0
          fi
          # Otro run (otra arquitectura) pudo crearlo en paralelo; re-lookup
          # fail-closed (un error de auth/red nunca se interpreta como ausencia).
          state=$(release_lookup_state "$tag") || return 1
          [ "$state" = present ] && return 0
          ;;
        *) return 1 ;;
      esac
    else
      return 1
    fi
    note "no se pudo crear el Release $tag (intento $attempt); reintentando"
    sleep $((attempt * 5))
  done
  return 1
}

release_id_for() { # tag
  local tag=$1 attempt id
  for attempt in 1 2 3 4 5; do
    if id=$(gh release view "$tag" --repo "$REPO" --json databaseId \
        --jq .databaseId 2>/dev/null) && [ -n "$id" ]; then
      printf '%s\n' "$id"
      return 0
    fi
    sleep $((attempt * 5))
  done
  return 1
}

# El GITHUB_TOKEN de Actions tiene un límite por hora; si quedan pocas
# peticiones, se espera al reset en vez de fallar a mitad de subida.
wait_for_rate_limit() {
  local need=${1:-100} line remaining reset wait now
  line=$(curl -fsS -H "Authorization: token ${GH_TOKEN:-}" \
    https://api.github.com/rate_limit 2>/dev/null \
    | python3 -c 'import json,sys; c=json.load(sys.stdin)["resources"]["core"]; print(c["remaining"], c["reset"])' 2>/dev/null) || return 0
  read -r remaining reset <<< "$line"
  note "límite de API: ${remaining} peticiones restantes"
  if [ "${remaining:-0}" -lt "$need" ]; then
    now=$(date +%s)
    wait=$((reset - now + 15))
    [ "$wait" -gt 0 ] || wait=15
    [ "$wait" -le 3900 ] || wait=3900
    note "esperando ${wait}s al reset del límite (necesarias $need)"
    sleep "$wait"
  fi
}

CACHE_ROOT=$WORK/cache-root
INDEX=$WORK/narinfo-index
mkdir -p "$WORK"
# Un reintento del paso en el mismo runner reutiliza $WORK: se parte siempre
# del estado publicado en el Release, nunca de restos de un intento fallido
# (un índice local a medias con narinfos sin NAR subido corrompería el lote).
rm -rf "$CACHE_ROOT" "$INDEX" "$WORK/parts" "$WORK/root-assets-$ARCH" \
  "$WORK/snapshot-assets" "$WORK/termux-flake" "$WORK/remote-flake" "$WORK/pins"
rm -f "$NARINFO_INDEX_TAR" "$NARINFO_INDEX_TAR.tmp" "$STATE_FILE" \
  "$DONE_FILE" "$CATALOG_OUT" "$CATALOG_OUT.sig" \
  "$MANIFEST_OUT" "$MANIFEST_OUT.sig" "$WORK/checkpoint-changed" \
  "$WORK/catalog-done-$ARCH.tsv" "$WORK/catalog-state-$ARCH.json" \
  "$WORK/trusted-public-keys.txt"
mkdir -p "$INDEX" "$CACHE_ROOT" "$WORK/release-meta"
RELEASE_META_DIR=$WORK/release-meta
rm -f "$RELEASE_META_DIR"/*.json 2>/dev/null || true

# El store lógico de los narinfos es el de Termux: sin esto, `nix store
# sign/verify --store file://...` rechaza los StorePath del catálogo.
export NIX_STORE_DIR=${NIX_STORE_DIR:-/data/data/com.termux/files/usr/nix/store}
export NIX_CONF_DIR=${NIX_CONF_DIR:-$WORK/nix-conf}
mkdir -p "$NIX_CONF_DIR"
printf '%s\n' 'experimental-features = nix-command flakes' \
  > "$NIX_CONF_DIR/nix.conf"

# Descarga un asset con reintentos y verificación: 0 si se descargó o si el
# Release no lo tiene todavía (primera ejecución); 1 si el Release lo lista
# pero no se pudo bajar íntegro.
fetch_asset() {
  local name=$1 attempt meta_rc
  for attempt in 1 2 3; do
    if refresh_release_meta "$SOURCE_TAG"; then
      meta_rc=0
      asset_meta_for "$SOURCE_TAG" "$name" >/dev/null 2>&1 || meta_rc=$?
      if [ "$meta_rc" -eq 0 ]; then
        if download_release_asset "$name" "$WORK/$name" 3; then
          return 0
        fi
        note "asset $name aún no descargable íntegro (intento $attempt); reintentando"
      elif [ "$meta_rc" -eq 1 ]; then
        # El Release no lo tiene todavía: primera ejecución.
        return 0
      else
        note "metadatos del Release ilegibles para $name (intento $attempt); reintentando"
      fi
    fi
    sleep $((attempt * 10))
  done
  return 1
}

# Estado, checkpoint e índice previos. Si no existen es la primera ejecución.
# El Release se reescribe con --clobber mientras otro run publica: se reintenta
# hasta tener el checkpoint.
for attempt in $(seq 1 15); do
  for name in "catalog-done-$ARCH.tsv" "catalog-state-$ARCH.json" \
              "trusted-public-keys.txt"; do
    [ -f "$WORK/$name" ] || fetch_asset "$name" || true
  done
  [ -f "$DONE_FILE" ] && break
  note "checkpoint aún no disponible (intento $attempt); reintentando"
  sleep 20
done
fetch_asset "$(basename "$NARINFO_INDEX_TAR")" \
  || die_net "no se pudo descargar el índice acumulado tras reintentos"
fetch_asset "$(basename "$STATE_FILE")" \
  || die_net "no se pudo descargar el estado tras reintentos"
[ -f "$DONE_FILE" ] || die "falta el checkpoint $DONE_FILE"
if [ -f "$STATE_FILE" ]; then
  if ! python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d, dict)' \
      "$STATE_FILE" 2>/dev/null; then
    note "estado descargado ilegible; reintentando descarga"
    rm -f "$STATE_FILE"
    refresh_release_meta "$SOURCE_TAG" || true
    fetch_asset "$(basename "$STATE_FILE")" \
      || die_net "no se pudo redescargar el estado"
    python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d, dict)' \
      "$STATE_FILE" 2>/dev/null || die "estado de publicación ilegible: $STATE_FILE"
  fi
fi
if [ -f "$NARINFO_INDEX_TAR" ]; then
  if ! tar -tzf "$NARINFO_INDEX_TAR" >/dev/null 2>&1; then
    note "índice acumulado ilegible tras descarga; reintentando"
    rm -f "$NARINFO_INDEX_TAR"
    refresh_release_meta "$SOURCE_TAG" || true
    fetch_asset "$(basename "$NARINFO_INDEX_TAR")" \
      || die_net "no se pudo redescargar el índice acumulado"
    tar -tzf "$NARINFO_INDEX_TAR" >/dev/null 2>&1 \
      || die "índice acumulado corrupto: $NARINFO_INDEX_TAR"
  fi
  tar -xzf "$NARINFO_INDEX_TAR" -C "$INDEX"
  note "índice previo: $(find "$INDEX" -name '*.narinfo' | wc -l) narinfos"
  # En un run sin tars nuevos, el catálogo reutilizable es el del índice
  # previo (subirlo vacío da HTTP 400 en la API de assets).
  if [ -s "$INDEX/catalog.tsv" ]; then
    cp "$INDEX/catalog.tsv" "$CATALOG_OUT"
  fi
fi

shard_next=1
processed_json='[]'
if [ -f "$STATE_FILE" ]; then
  shard_next=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("shard_next",1))' "$STATE_FILE")
  processed_json=$(python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])).get("processed_tars",[])))' "$STATE_FILE")
fi
note "estado: shard_next=$shard_next tars procesados=$(python3 -c 'import json,sys; print(len(json.loads(sys.argv[1])))' "$processed_json")"

assets_text=''
if refresh_release_meta "$SOURCE_TAG"; then
  assets_text=$(python3 - "$RELEASE_META_DIR/${SOURCE_TAG//\//_}.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
for asset in data.get("assets", []):
    if isinstance(asset, dict) and asset.get("name"):
        print(asset["name"])
PY
)
fi
[ -n "$assets_text" ] || die_net "no se pudo leer el Release $SOURCE_TAG tras reintentos"
mapfile -t all_tars < <(printf '%s\n' "$assets_text" \
  | grep -E "^catalog-cache-$ARCH-[0-9]+\.tar(\.gz)?(\.part-[0-9]+)?$|^own-cache-$ARCH-[0-9]+\.tar(\.gz)?$" | sort -V || true)
if [ ${#all_tars[@]} -eq 0 ]; then
  note "el Release no tiene tars del catálogo para $ARCH; nada que publicar"
  exit 0
fi
# Bases en orden: cada tar troceado se trata como una sola unidad.
assets_ordered=()
declare -A emitted=()
for asset in "${all_tars[@]}"; do
  case "$asset" in
    *.part-*) base=${asset%.part-*} ;;
    *) base=$asset ;;
  esac
  if [ -z "${emitted[$base]:-}" ]; then
    assets_ordered+=("$base")
    emitted[$base]=1
  fi
done

processed_count=0
wait_for_rate_limit 200
for base in "${assets_ordered[@]}"; do
  [ "$processed_count" -lt "$MAX_TARS" ] || break
  if python3 -c 'import json,sys; sys.exit(0 if sys.argv[2] in json.loads(sys.argv[1]) else 1)' \
      "$processed_json" "$base"; then
    continue
  fi
  note "== tar $base"
  rm -rf "$CACHE_ROOT" && mkdir -p "$CACHE_ROOT"
  mapfile -t tar_parts < <(printf '%s\n' "${all_tars[@]}" | grep -E "^${base//./\\.}(\.part-[0-9]+)?$" | sort -V)
  out=$WORK/$base
  parts_dir=$WORK/parts
  downloaded=0
  # Cada parte se verifica contra su asset (tamaño/digest); el tar completo se
  # valida con gzip/tar antes de extraerlo. Ante corrupción se reintenta la
  # descarga completa; nunca se procesa un tar a medias.
  for attempt in 1 2 3; do
    rm -rf "$parts_dir" && mkdir -p "$parts_dir"
    : > "$out"
    ok_parts=1
    for part in "${tar_parts[@]}"; do
      if ! download_release_asset "$part" "$parts_dir/$part"; then
        note "no se pudo descargar $part íntegro (intento $attempt de $base)"
        ok_parts=0
        break
      fi
      cat "$parts_dir/$part" >> "$out"
      rm -f "$parts_dir/$part"
    done
    if [ "$ok_parts" -eq 1 ]; then
      case "$base" in
        *.tar.gz)
          if tar -tzf "$out" >/dev/null 2>&1; then
            downloaded=1
            break
          fi
          ;;
        *)
          if tar -tf "$out" >/dev/null 2>&1; then
            downloaded=1
            break
          fi
          ;;
      esac
    fi
    note "$base incompleto o corrupto (intento $attempt); se reintenta la descarga completa"
    sleep $((attempt * 10))
  done
  rm -rf "$parts_dir"
  [ "$downloaded" -eq 1 ] || die_net "no se pudo descargar el tar $base íntegro tras reintentos"
  case "$base" in
    *.tar.gz) tar -xzf "$out" -C "$CACHE_ROOT" ;;
    *) tar -xf "$out" -C "$CACHE_ROOT" ;;
  esac
  rm -f "$out"
  CACHE_DIR=$CACHE_ROOT/cache
  if [ ! -d "$CACHE_DIR" ]; then
    # Lote sin paths nuevos: solo checkpoint/claves.
    note "$base no trae cache; se marca procesado"
    processed_json=$(python3 -c 'import json,sys; l=json.loads(sys.argv[1]); l.append(sys.argv[2]); print(json.dumps(sorted(set(l))))' "$processed_json" "$base")
    processed_count=$((processed_count + 1))
    python3 - "$STATE_FILE" "$shard_next" "$processed_json" "$ARCH" <<'PY'
import json, sys, time
path, shard, processed, arch = sys.argv[1], int(sys.argv[2]), json.loads(sys.argv[3]), sys.argv[4]
json.dump({"arch": arch, "shard_next": shard, "processed_tars": processed,
           "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
          open(path, "w"), indent=2, sort_keys=True)
PY
    # Solo se confirma el estado tras subirlo y verificarlo en el Release.
    upload_release_assets "$SOURCE_TAG" "$STATE_FILE" \
      && verify_uploaded_assets "$SOURCE_TAG" "$STATE_FILE" \
      || die_net "no se pudo confirmar el estado tras procesar $base"
    continue
  fi

  # Valida cada NAR antes de firmar: descarta duplicados ya publicados y
  # NAR truncados/corruptos (B19); si el path no estaba publicado retira su
  # hash del checkpoint para que el próximo run lo reconstruya y sube el
  # checkpoint corregido.
  python3 "$SCRIPT_DIR/cache-validate.py" \
    --cache-dir "$CACHE_DIR" --index-dir "$INDEX" \
    --checkpoint "$DONE_FILE" --marker "$WORK/checkpoint-changed" \
    --report "$WORK/cache-validate-$processed_count.json"
  if [ -f "$WORK/checkpoint-changed" ]; then
    # El checkpoint publicado debe dejar de declarar hechos los paths roto:
    # el próximo run de catalog los verá pendientes y los reconstruirá.
    upload_release_assets "$SOURCE_TAG" "$DONE_FILE" \
      && verify_uploaded_assets "$SOURCE_TAG" "$DONE_FILE" \
      || die_net "no se pudo subir/verificar el checkpoint corregido"
    rm -f "$WORK/checkpoint-changed"
  fi
  if ls "$CACHE_DIR"/*.narinfo >/dev/null 2>&1; then
    note "firmando con la clave de producción"
    nix store sign --store "file://$CACHE_DIR" --all --key-file "$KEY_FILE"
    note "verificando firmas y contenido"
    # En Nix 2.36 la verificación de contenido es el comportamiento por defecto
    # (existe --no-contents); las claves van como setting, no como flag.
    nix store verify --store "file://$CACHE_DIR" --all --sigs-needed 1 \
      --option trusted-public-keys "$(cat "$PUBLIC_KEY_FILE")"
  else
    note "lote sin narinfos válidos nuevos; nada que firmar/verificar"
  fi

  shards_out=$WORK/shards-$processed_count.tsv
  : > "$shards_out"
  note "indexando"
  python3 "$SCRIPT_DIR/cache-index.py" \
    --cache-dir "$CACHE_DIR" --index-dir "$INDEX" \
    --arch "$ARCH" --nar-base-template "$NAR_URL_TEMPLATE" \
    --run "$RUN_ID" --shard-start "$shard_next" \
    --max-assets-per-shard "$MAX_ASSETS" \
    --checkpoint "$DONE_FILE" \
    --shards-out "$shards_out" \
    --catalog-out "$CATALOG_OUT" \
    --manifest "$WORK/manifest-$processed_count.json" \
    --source "$base"
  # Paquetes propios (nix/libblake3/termux-nix): el tar del bootstrap trae
  # own-packages.tsv en su raíz. Persiste en el índice y se fusiona abajo.
  if [ -f "$CACHE_ROOT/own-packages.tsv" ]; then
    cp "$CACHE_ROOT/own-packages.tsv" "$INDEX/own-catalog.tsv"
    note "paquetes propios actualizados desde $base"
  fi

  # Sube los NAR de este tar a sus shards antes de dar el tar por procesado.
  if [ -s "$shards_out" ]; then
    while read -r shard; do
      tag=$NAR_TAG_PREFIX-$shard
      ensure_release "$tag" "$tag" \
        "NAR de la binary cache termux-nix ($ARCH). Assets individuales: Nix descarga solo los NAR necesarios." \
        || die_net "no se pudo crear ni leer el Release $tag"
      mapfile -t shard_files < <(awk -F'\t' -v s="$shard" '$1 == s { print $3 }' "$shards_out")
      # Lo ya subido en un intento anterior no se repite (el run puede haberse
      # cortado por límite de API): el estado real es el del Release.
      uploaded=$WORK/uploaded-$tag.txt
      release_asset_names "$tag" "$uploaded" \
        || die_net "no se pudo listar los assets de $tag"
      mapfile -t todo < <(for f in "${shard_files[@]}"; do
        grep -qxF "$(basename "$f")" "$uploaded" || printf '%s\n' "$f"
      done)
      if [ ${#todo[@]} -gt 0 ]; then
        release_id=$(release_id_for "$tag") \
          || die_net "no se pudo leer el id del Release $tag"
        export GH_TOKEN REPO TAG=$tag release_id UPLOADED=$uploaded
        # Subidas en paralelo con la API de assets (curl directo al endpoint de
        # uploads): es el cuello de botella del catálogo completo. Cada fallo
        # se reintenta con backoff y, si la conexión se cortó tras subir el
        # asset, se comprueba su presencia antes de reintentar. Si persiste,
        # el run muere y el siguiente reanuda porque el estado real es la
        # lista de assets del Release.
        if printf '%s\0' "${todo[@]}" | xargs -0 -r -n1 -P4 bash -c '
            f=$1; name=$(basename "$f")
            for a in 1 2 3 4 5; do
              if curl -fsS --connect-timeout 20 --max-time 1800 \
                   --retry 2 --retry-delay 5 --retry-all-errors -X POST \
                   -H "Authorization: token $GH_TOKEN" \
                   -H "Content-Type: application/octet-stream" \
                   --data-binary @"$f" \
                   "https://uploads.github.com/repos/$REPO/releases/$release_id/assets?name=$name" \
                   >/dev/null; then
                printf "%s\n" "$name" >> "$UPLOADED"
                exit 0
              fi
              if gh release view "$TAG" --repo "$REPO" --json assets \
                   --jq ".assets[].name" 2>/dev/null | grep -qxF "$name"; then
                printf "%s\n" "$name" >> "$UPLOADED"
                exit 0
              fi
              sleep $((a * 10))
            done
            echo "falló la subida de $name" >&2
            exit 1' _; then
          note "NAR subidos a $tag: ${#todo[@]}"
        else
          die_net "no se pudieron subir todos los NAR a $tag"
        fi
      fi
      note "shard $tag: ${#shard_files[@]} NAR"
    done < <(cut -f1 "$shards_out" | sort -un)
    # Antes de confirmar el índice: cada NAR listado debe existir de verdad en
    # su Release. Una subida perdida no puede quedar como narinfo válido.
    while read -r shard; do
      tag=$NAR_TAG_PREFIX-$shard
      assets_file=$WORK/assets-$tag.txt
      release_asset_names "$tag" "$assets_file" \
        || die_net "no se pudo listar los assets de $tag para verificarlos"
      missing_assets=$(awk -F'\t' -v s="$shard" '$1 == s { print $3 }' "$shards_out" \
        | while read -r f; do
            b=$(basename "$f")
            grep -qxF "$b" "$assets_file" || printf '%s\n' "$b"
          done)
      if [ -n "$missing_assets" ]; then
        printf '%s\n' "$missing_assets" >&2
        die "hay NAR del lote que no están en $tag"
      fi
    done < <(cut -f1 "$shards_out" | sort -un)
    shard_next=$(python3 - "$shards_out" "$shard_next" <<'PY'
import sys
shards = [int(l.split("\t")[0]) for l in open(sys.argv[1]) if l.strip()]
print(max(shards + [int(sys.argv[2])]) + 1)
PY
)
  fi

  processed_json=$(python3 -c 'import json,sys; l=json.loads(sys.argv[1]); l.append(sys.argv[2]); print(json.dumps(sorted(set(l))))' "$processed_json" "$base")
  processed_count=$((processed_count + 1))
  # Estado tras cada tar: si el run muere después, no se repite lo publicado.
  python3 - "$STATE_FILE" "$shard_next" "$processed_json" "$ARCH" <<'PY'
import json, sys, time
path, shard, processed, arch = sys.argv[1], int(sys.argv[2]), json.loads(sys.argv[3]), sys.argv[4]
json.dump({"arch": arch, "shard_next": shard, "processed_tars": processed,
           "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
          open(path, "w"), indent=2, sort_keys=True)
PY
  tar -czf "$NARINFO_INDEX_TAR.tmp" -C "$INDEX" .
  mv "$NARINFO_INDEX_TAR.tmp" "$NARINFO_INDEX_TAR"
  # Orden transaccional: primero el índice y solo cuando está verificado en el
  # Release se confirma el estado que marca el tar como procesado.
  upload_release_assets "$SOURCE_TAG" "$NARINFO_INDEX_TAR" \
    && verify_uploaded_assets "$SOURCE_TAG" "$NARINFO_INDEX_TAR" \
    || die_net "no se pudo subir/verificar el índice acumulado"
  upload_release_assets "$SOURCE_TAG" "$STATE_FILE" \
    && verify_uploaded_assets "$SOURCE_TAG" "$STATE_FILE" \
    || die_net "no se pudo confirmar el estado tras procesar $base"
  rm -rf "$CACHE_ROOT" && mkdir -p "$CACHE_ROOT"
done

# Índice y metadatos finales.
# Si ya se procesaron todos los tars, el índice debe cubrir el checkpoint
# entero: ningún paquete marcado como convertido puede quedarse sin narinfo.
all_processed=1
for base in "${assets_ordered[@]}"; do
  python3 -c 'import json,sys; sys.exit(0 if sys.argv[2] in json.loads(sys.argv[1]) else 1)' \
    "$processed_json" "$base" || all_processed=0
done
[ ${#assets_ordered[@]} -gt 0 ] || all_processed=0
if [ "$all_processed" -eq 1 ]; then
  note "todos los tars procesados: verificando checkpoint y referencias"
  # Protección de cierres retenidos para prune-index: descarga los índices
  # narinfo archivados de los snapshots fijados por pins vigentes (repo o
  # assets pin-*.json) y de los inputs del agregador vigente, y los pasa a
  # prune-index para que conserve lo alcanzable por ellos. Sin GH_TOKEN
  # (desarrollo local) no hay Release que consultar y se omite con aviso.
  prune_index_protect_args=()
  if [ -n "${GH_TOKEN:-}" ]; then
    hist_tag=$SNAPSHOT_TAG
    idx_tag=$INDEX_TAG
    pin_tags=("$idx_tag")
    [ "$hist_tag" = "$idx_tag" ] || pin_tags+=("$hist_tag")
    ensure_release "$idx_tag" "$idx_tag" \
      "Snapshots históricos del catálogo termux-nix (snapshot, catálogo, flake perezoso, manifest, índice de narinfos y firmas direccionados por id; los NAR se comparten por store path)." \
      || die_net "no se pudo crear ni leer el Release $idx_tag"
    if [ "$hist_tag" != "$idx_tag" ]; then
      ensure_release "$hist_tag" "$hist_tag" \
        "Snapshots inmutables del catálogo termux-nix (segundo Release de metadatos por tope de 1000 assets de catalog-snapshots; B13/B14)." \
        || die_net "no se pudo crear ni leer el Release $hist_tag"
    fi
    prot_dir=$WORK/prune-index-protected
    rm -rf "$prot_dir" && mkdir -p "$prot_dir/pins"
    pins_src=${PINS_DIR:-$SCRIPT_DIR/../pins}
    if [ -d "$pins_src" ]; then
      for pin_file in "$pins_src"/*.json; do
        [ -f "$pin_file" ] || continue
        cp "$pin_file" "$prot_dir/pins/$(basename "$pin_file")"
      done
    fi
    for _pin_tag in "${pin_tags[@]}"; do
      refresh_release_meta "$_pin_tag" \
        || die_net "no se pudieron leer los assets de $_pin_tag para proteger prune-index"
      while IFS= read -r pin_asset; do
        [ -n "$pin_asset" ] || continue
        pin_dest=$prot_dir/pins/${pin_asset#pin-}
        [ -f "$pin_dest" ] || download_release_asset "$pin_asset" "$pin_dest" 3 "$_pin_tag" \
          || die_net "no se pudo descargar el pin $pin_asset para proteger prune-index"
      done < <(python3 - "$RELEASE_META_DIR/${_pin_tag//\//_}.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
for a in data.get("assets", []):
    name = a.get("name", "") if isinstance(a, dict) else ""
    if name.startswith("pin-") and name.endswith(".json"):
        print(name)
PY
)
    done
    prot_agg=$prot_dir/termux-multiarch-latest.json
    agg_meta_rc=0
    asset_meta_for "$idx_tag" "termux-multiarch-latest.json" >/dev/null 2>&1 || agg_meta_rc=$?
    if [ "$agg_meta_rc" -eq 0 ]; then
      download_release_asset "termux-multiarch-latest.json" "$prot_agg" 3 "$idx_tag" \
        || die_net "no se pudo descargar termux-multiarch-latest.json para proteger prune-index"
    elif [ "$agg_meta_rc" -ne 1 ]; then
      die_net "no se pudieron leer los assets de $idx_tag para proteger prune-index"
    fi
    prot_sids_file=$prot_dir/sids.txt
    python3 - "$prot_dir/pins" "$ARCH" "$prot_agg" "$SCRIPT_DIR" \
        > "$prot_sids_file" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[4])
import remote_flake_lib as rfl
pins_dir, arch, agg_path = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
seen = set()
try:
    docs = rfl.load_pins(sorted(pins_dir.glob("*.json")))
except rfl.FlakeError as exc:
    print(f"PIN_INVALID:{exc}", file=sys.stderr)
    raise SystemExit(4)
for sid in rfl.active_pin_sids(docs, arch):
    if sid not in seen:
        print(sid); seen.add(sid)
if agg_path.is_file():
    try:
        doc = json.loads(agg_path.read_text(encoding="utf-8"))
        sid = rfl.aggregator_sids(doc)[arch]
        if sid not in seen:
            print(sid); seen.add(sid)
    except (rfl.FlakeError, ValueError) as exc:
        print(f"AGG_INVALID:{exc}", file=sys.stderr)
        raise SystemExit(4)
PY
    map_rc=$?
    [ "$map_rc" -eq 0 ] || die "pin/agregador inválido al calcular cierres retenidos para prune-index"
    mapfile -t protect_sids < "$prot_sids_file"
    for psid in "${protect_sids[@]}"; do
      [ -n "$psid" ] || continue
      pname="narinfo-index-$ARCH-$psid.tar.gz"
      found_tag=''
      net_err=0
      for _ptag in "${pin_tags[@]}"; do
        pmeta=0
        asset_meta_for "$_ptag" "$pname" >/dev/null 2>&1 || pmeta=$?
        if [ "$pmeta" -eq 0 ]; then found_tag=$_ptag; break; fi
        [ "$pmeta" -eq 1 ] || net_err=1
      done
      if [ -n "$found_tag" ]; then
        download_release_asset "$pname" "$prot_dir/$pname" 3 "$found_tag" \
          || die_net "no se pudo descargar $pname para proteger prune-index"
        prune_index_protect_args+=(--protected-narinfo-index "$prot_dir/$pname")
      elif [ "$net_err" -eq 1 ]; then
        die_net "no se pudieron leer los assets de $idx_tag para $pname"
      else
        die "falta $pname archivado para el snapshot retenido $ARCH/$psid; no se puede proteger el cierre en prune-index"
      fi
    done
  else
    note "aviso: sin GH_TOKEN; prune-index sin índices archivados de pins/agregador"
  fi
  # Poda de narinfos históricos con referencias colgantes (restos B19);
  # si un path del checkpoint vigente o de un snapshot pinneado/agregador
  # retenido las tiene, falla (rc=2) para no perder cierres retenidos.
  python3 "$SCRIPT_DIR/prune-index.py" \
    --index-dir "$INDEX" --checkpoint "$DONE_FILE" --arch "$ARCH" \
    "${prune_index_protect_args[@]}" \
    || die "hay paquetes del checkpoint o cierres retenidos con referencias sin narinfo; reconstruir antes de publicar"
  python3 - "$DONE_FILE" "$INDEX" "$ARCH" <<'PY'
import sys
from pathlib import Path
done, index, arch = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
infos = {}
for p in index.glob("*.narinfo"):
    path = refs = None
    for line in p.read_text().splitlines():
        if line.startswith("StorePath: "):
            path = line.split(": ", 1)[1]
        elif line.startswith("References: "):
            refs = line.split(": ", 1)[1].split()
    if path:
        infos[path.rsplit("/", 1)[-1]] = refs or []
missing = []
covered = 0
for line in done.read_text().splitlines():
    parts = line.split("\t")
    if len(parts) < 3 or parts[2] != arch:
        continue
    h = parts[1].rsplit("/", 1)[-1].split("-", 1)[0]
    if h in {k.split("-", 1)[0] for k in infos}:
        covered += 1
    else:
        missing.append(f"{parts[0]}: {parts[1]}")
dangling = [(n, r) for n, refs in infos.items() for r in refs
            if r != n and r not in infos]
if missing:
    print(f"ERROR: {len(missing)} paquetes del checkpoint sin narinfo", file=sys.stderr)
    for m in missing[:20]:
        print("  " + m, file=sys.stderr)
if dangling:
    print(f"ERROR: {len(dangling)} referencias sin narinfo en el índice", file=sys.stderr)
    for n, r in dangling[:20]:
        print(f"  {n} -> {r}", file=sys.stderr)
if missing or dangling:
    sys.exit(1)
print(f"índice completo: {covered} paquetes del checkpoint, {len(infos)} paths, referencias cerradas")
PY
  if [ "${VERIFY_ASSETS:-1}" = 1 ]; then
    note "auditando los NAR publicados de todos los shards"
    tags_ok=0
    for attempt in 1 2 3 4 5; do
      if gh release list --repo "$REPO" --limit 500 --json tagName \
          --jq '.[].tagName' > "$WORK/all-release-tags.txt" 2>/dev/null; then
        # Incluye los shards S2 (nar-s2-<arch>-N) y de reparación
        # (nar-repair-<arch>-N) que publish-s2.sh fusiona en el índice
        # acumulado; sin ellos la auditoría los cree ausentes.
        grep -E "^($NAR_TAG_PREFIX|nar-s2-$ARCH|nar-repair-$ARCH)(-[0-9]+)+$" \
          "$WORK/all-release-tags.txt" \
          | sort -V > "$WORK/nar-tags.txt" || true
        tags_ok=1
        break
      fi
      note "no se pudo listar los Releases de NAR (intento $attempt); reintentando"
      sleep $((attempt * 5))
    done
    [ "$tags_ok" -eq 1 ] || die_net "no se pudieron listar los Releases de NAR"
    : > "$WORK/published-assets.txt"
    while read -r tag; do
      [ -n "$tag" ] || continue
      assets_file=$WORK/audit-$tag.txt
      release_asset_names "$tag" "$assets_file" \
        || die_net "no se pudieron listar los assets de $tag en la auditoría"
      sed "s|^|$tag/|" "$assets_file" >> "$WORK/published-assets.txt"
    done < "$WORK/nar-tags.txt"
    sort -u -o "$WORK/published-assets.txt" "$WORK/published-assets.txt"
    python3 - "$INDEX" "$WORK/published-assets.txt" <<'PY'
import sys
from pathlib import Path
index, assets = Path(sys.argv[1]), set(Path(sys.argv[2]).read_text().splitlines())
missing = []
for p in index.glob("*.narinfo"):
    for line in p.read_text().splitlines():
        if line.startswith("URL: "):
            url = line.split(": ", 1)[1]
            marker = "/releases/download/"
            if marker not in url:
                missing.append(f"{p.name}: URL no publicada {url}")
                continue
            tag_name = url.split(marker, 1)[1]
            if tag_name not in assets:
                missing.append(f"{p.name}: {tag_name}")
if missing:
    print(f"ERROR: {len(missing)} NAR referenciados sin asset", file=sys.stderr)
    for m in missing[:30]:
        print("  " + m, file=sys.stderr)
    sys.exit(1)
print(f"assets verificados: {len(assets)} NAR publicados, todas las URLs presentes")
PY
  fi
fi
store_dir=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("store_dir","/data/data/com.termux/files/usr/nix/store"))' "$WORK/catalog-state-$ARCH.json" 2>/dev/null || echo /data/data/com.termux/files/usr/nix/store)
cat > "$INDEX/nix-cache-info" <<EOF
StoreDir: $store_dir
WantMassQuery: 1
Priority: 40
EOF
cp "$PUBLIC_KEY_FILE" "$INDEX/public.key"
[ -f "$CATALOG_OUT" ] || : > "$CATALOG_OUT"
# El catálogo pkg sale del checkpoint vigente, también cuando no hay tars
# nuevos que procesar en este run (p.ej. reintento tras un fallo en el
# cierre): así catalog.tsv y el flake reflejan el último checkpoint.
if [ "$all_processed" -eq 1 ] && [ -n "${PACKAGES_JSON:-}" ] \
    && [ -f "$PACKAGES_JSON" ] && [ -f "$DONE_FILE" ]; then
  python3 "$SCRIPT_DIR/catalog-checkpoint.py" catalog \
    --done-file "$DONE_FILE" --packages-json "$PACKAGES_JSON" \
    --output "$CATALOG_OUT" >/dev/null
fi
if [ "$all_processed" -eq 1 ]; then
  cp "$CATALOG_OUT" "$INDEX/catalog.tsv"
else
  # Índice parcial: no publicar catálogo/flake/snapshot que prometan paths sin
  # narinfo todavía; se regeneran cuando el índice esté completo.
  rm -f "$INDEX/catalog.tsv" "$INDEX/catalog.tsv.sig" \
        "$INDEX/termux-flake.tar.gz" "$INDEX/termux-flake.tar.gz.sig" \
        "$INDEX/snapshot.json" "$INDEX/snapshot.json.sig"
fi
# Fusionar paquetes propios en el catálogo (sustituyen su fila si existía).
if [ "$all_processed" -eq 1 ] && [ -s "$INDEX/own-catalog.tsv" ]; then
  python3 - "$INDEX/catalog.tsv" "$INDEX/own-catalog.tsv" <<'PY'
import sys
from pathlib import Path
catalog, own = Path(sys.argv[1]), Path(sys.argv[2])
own_rows = {}
for line in own.read_text().splitlines():
    parts = line.split("\t")
    if len(parts) == 3:
        own_rows[parts[0]] = line
rows = [r for r in catalog.read_text().splitlines()
        if r.split("\t")[0] not in own_rows]
rows.extend(own_rows[k] for k in sorted(own_rows))
catalog.write_text("".join(r + "\n" for r in rows))
PY
  cp "$INDEX/catalog.tsv" "$CATALOG_OUT"
  note "catálogo con paquetes propios fusionado ($(wc -l < "$INDEX/catalog.tsv") filas)"
fi
# Flake perezoso del catálogo: se genera desde packages.json y el catalog.tsv
# ya fusionado; solo expone paquetes cuya salida reconstruida coincide con la
# publicada. Se sirve como tarball (y se firma con la clave de metadatos).
if [ "$all_processed" -eq 1 ] && [ -n "${PACKAGES_JSON:-}" ] \
    && [ -f "$PACKAGES_JSON" ]; then
  flake_dir=$WORK/termux-flake
  rm -rf "$flake_dir"
  # Reutiliza el `generated` del flake previo (si lo hay) para que un re-run
  # sin cambios produzca un termux-flake.tar.gz idéntico y no cambie el id
  # del snapshot; si el contenido funcional cambió, el hash cambia igual.
  flake_generated=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  if [ -f "$INDEX/termux-flake.tar.gz" ]; then
    prev_generated=$(tar -xOzf "$INDEX/termux-flake.tar.gz" ./catalog.json 2>/dev/null \
      | python3 -c 'import json,sys; print(json.load(sys.stdin).get("generated",""))' 2>/dev/null || true)
    if [ -z "$prev_generated" ] && tar -tzf "$INDEX/termux-flake.tar.gz" 2>/dev/null \
        | grep -qx 'catalog.json'; then
      prev_generated=$(tar -xOzf "$INDEX/termux-flake.tar.gz" catalog.json 2>/dev/null \
        | python3 -c 'import json,sys; print(json.load(sys.stdin).get("generated",""))' 2>/dev/null || true)
    fi
    if [ -n "$prev_generated" ]; then
      flake_generated=$prev_generated
    fi
  fi
  s2_args=()
  s2_recipe=${S2_PACKAGES:-}
  if [ -z "$s2_recipe" ] && [ -f "$SCRIPT_DIR/../s2/packages.json" ]; then
    s2_recipe=$SCRIPT_DIR/../s2/packages.json
  fi
  if [ -n "$s2_recipe" ]; then
    [ -f "$s2_recipe" ] || die "falta la receta S2: $s2_recipe"
    s2_args=(--s2-packages "$s2_recipe")
  fi
  reuse_args=()
  if [ -n "${REUSE_FLAKE_TAR:-}" ]; then
    [ -s "$REUSE_FLAKE_TAR" ] || die "REUSE_FLAKE_TAR no existe o está vacío: $REUSE_FLAKE_TAR"
    reuse_args=(--reuse-flake-tar "$REUSE_FLAKE_TAR")
    [ -f "$DONE_FILE" ] && reuse_args+=(--checkpoint-tsv "$DONE_FILE")
  fi
  state_json="$WORK/catalog-state-$ARCH.json"
  converter_rev=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("converter_rev",""))' "$state_json" 2>/dev/null || true)
  recipe_version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("recipe_version",""))' "$state_json" 2>/dev/null || true)
  [ -n "$converter_rev" ] || die "estado del catálogo sin converter_rev: $state_json"
  [ -n "$recipe_version" ] || die "estado del catálogo sin recipe_version: $state_json"
  recipe_v4_args=()
  if [ "$recipe_version" = 4 ]; then
    tc_manifest=${RECIPE_V4_TOOLCHAIN_MANIFEST:-$SCRIPT_DIR/../toolchains/recipe-v4/$ARCH.json}
    [ -f "$tc_manifest" ] \
      || die "recipe v4 requiere RECIPE_V4_TOOLCHAIN_MANIFEST o $tc_manifest"
    recipe_v4_args=(--recipe-v4-toolchain "$tc_manifest")
  fi
  python3 "$SCRIPT_DIR/gen-flake.py" \
    --packages-json "$PACKAGES_JSON" \
    --catalog-tsv "$INDEX/catalog.tsv" \
    --arch "$ARCH" \
    --out-dir "$flake_dir" \
    --generated "$flake_generated" \
    --report "$WORK/flake-report-$ARCH.json" \
    --converter-rev "$converter_rev" \
    --recipe-version "$recipe_version" \
    "${recipe_v4_args[@]}" \
    "${s2_args[@]}" "${reuse_args[@]}"
  if [ -z "${REUSE_FLAKE_TAR:-}" ]; then
    # Fail-closed: nunca sustituir un flake completo por uno parcial porque
    # el índice APT en vivo haya derivado respecto al catálogo congelado.
    python3 - "$WORK/flake-report-$ARCH.json" <<'PY' \
      || die "gen-flake omitió paquetes del catálogo (índice APT derivado); reutiliza un flake base con REUSE_FLAKE_TAR/base_flake_url"
import json, sys
data = json.load(open(sys.argv[1]))
skipped = data.get("skipped", 0)
if skipped:
    sys.stderr.write(f"gen-flake: skipped={skipped} sin flake base; abortando\n")
    raise SystemExit(1)
PY
  fi
  # Coherencia catálogo<->flake: catalog.tsv se deriva del catálogo ya
  # expuesto por el flake firmado (+ paquetes propios) y se valida contra
  # packages.tsv, provenance y semillas. Nunca se publican filas de una
  # generación distinta (versiones/outPaths divergentes u omitidas).
  parity_own_args=()
  if [ -s "$INDEX/own-catalog.tsv" ]; then
    parity_own_args=(--own-paths "$INDEX/own-catalog.tsv")
  fi
  python3 "$SCRIPT_DIR/termux-catalog-parity.py" write-catalog \
    --flake-dir "$flake_dir" "${parity_own_args[@]}" \
    --out "$INDEX/catalog.tsv.canonical" \
    || die "no se pudo derivar catalog.tsv del flake"
  python3 "$SCRIPT_DIR/termux-catalog-parity.py" verify \
    --flake-dir "$flake_dir" \
    --catalog-tsv "$INDEX/catalog.tsv.canonical" \
    --arch "$ARCH" --store-dir "$store_dir" \
    "${parity_own_args[@]}" \
    --seeds-file "$SCRIPT_DIR/system-seeds.txt" --seed python \
    --strict-catalog --require-provenance \
    || die "catálogo y flake no son coherentes (fail-closed)"
  mv -f "$INDEX/catalog.tsv.canonical" "$INDEX/catalog.tsv"
  cp "$INDEX/catalog.tsv" "$CATALOG_OUT"
  note "catalog.tsv derivado del flake: $(wc -l < "$INDEX/catalog.tsv") filas coherentes"
  tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -czf "$INDEX/termux-flake.tar.gz" -C "$flake_dir" .
  rm -rf "$flake_dir"
fi

python3 - "$MANIFEST_OUT" "$ARCH" "$INDEX" "$CATALOG_OUT" "$NAR_TAG_PREFIX" "$PUBLIC_KEY_FILE" <<'PY'
import hashlib, json, sys, time
from pathlib import Path
out, arch, index, catalog, nar_prefix, pub = sys.argv[1:7]
index = Path(index)
h = hashlib.sha256()
for p in sorted(index.glob("*.narinfo")):
    h.update(p.read_bytes())
manifest = {
    "arch": arch,
    "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "narinfos": len(list(index.glob("*.narinfo"))),
    "catalog_rows": len(Path(catalog).read_text().splitlines()) if Path(catalog).exists() else 0,
    "index_sha256": h.hexdigest(),
    "nar_release_prefix": nar_prefix,
    "public_key": Path(pub).read_text().strip(),
}
# Idempotencia: si el contenido funcional no cambió, se conserva el
# `generated` del manifest previo (ya en el índice descargado) para que sus
# bytes sean idénticos. Así el id del snapshot (que hashea los componentes)
# no cambia por un simple re-run sin cambios.
prev_path = index / "manifest.json"
prev = None
if prev_path.is_file():
    try:
        prev = json.loads(prev_path.read_text())
    except Exception:
        prev = None
if (isinstance(prev, dict) and set(prev) == set(manifest)
        and isinstance(prev.get("generated"), str)
        and all(prev.get(k) == manifest[k] for k in manifest
                if k != "generated")):
    manifest["generated"] = prev["generated"]
text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
Path(out).write_text(text)
prev_path.write_text(text)
print(json.dumps(manifest, indent=2, sort_keys=True))
PY
# Firma de metadatos: el cliente verifica catalog.tsv/manifest.json contra
# la clave pública embarcada (keys/catalog-metadata.pub.pem) antes de usarlos.
SNAPSHOT_ID=''
if [ -n "${METADATA_KEY_FILE:-}" ] && [ "$all_processed" -eq 1 ]; then
  [ -f "$METADATA_KEY_FILE" ] || die "falta METADATA_KEY_FILE: $METADATA_KEY_FILE"
  meta_files=("$INDEX/catalog.tsv" "$INDEX/manifest.json" "$MANIFEST_OUT")
  if [ -f "$INDEX/termux-flake.tar.gz" ]; then
    meta_files+=("$INDEX/termux-flake.tar.gz")
  fi
  bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" "${meta_files[@]}"
  cp "$INDEX/catalog.tsv.sig" "$CATALOG_OUT.sig"
  cp "$INDEX/manifest.json.sig" "$MANIFEST_OUT.sig"
  # Snapshot firmado: ata catálogo, flake y manifiesto de esta publicación
  # (una firma por archivo no garantiza que pertenezcan al mismo snapshot).
  # Si el snapshot existente del índice tiene exactamente el mismo id y
  # componentes (re-run sin cambios), se conserva su snapshot.json y firma:
  # no se re-firma ni se cambia el id por un timestamp.
  python3 - "$INDEX" "$ARCH" "$WORK/snapshot-$ARCH.id" "$WORK/snapshot-$ARCH.action" <<'PY'
import hashlib, json, sys, time
from pathlib import Path
index = Path(sys.argv[1])
arch, sid_out, action_out = sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
names = ["catalog.tsv", "catalog.tsv.sig", "termux-flake.tar.gz",
         "termux-flake.tar.gz.sig", "manifest.json", "manifest.json.sig",
         "nix-cache-info"]
comps = {}
for name in names:
    path = index / name
    if not path.is_file():
        continue
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    comps[name] = {"sha256": h.hexdigest(), "size": size}
required = ["catalog.tsv", "catalog.tsv.sig", "termux-flake.tar.gz",
            "termux-flake.tar.gz.sig"]
missing = [n for n in required if n not in comps]
if missing:
    raise SystemExit(f"snapshot incompleto: faltan {missing}")
canonical = {
    "arch": arch,
    "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                   for k, v in sorted(comps.items())},
}
sid = hashlib.sha256(
    json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
snapshot_path = index / "snapshot.json"
reuse = False
if snapshot_path.is_file():
    try:
        existing = json.loads(snapshot_path.read_text())
    except Exception:
        existing = None
    if (isinstance(existing, dict) and existing.get("schema") == 1
            and existing.get("arch") == arch
            and existing.get("snapshot") == sid
            and existing.get("components") == comps):
        reuse = True
if reuse:
    action = "unchanged"
else:
    snap = {
        "schema": 1,
        "arch": arch,
        "snapshot": sid,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "components": comps,
    }
    snapshot_path.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n")
    action = "new"
sid_out.write_text(sid + "\n")
action_out.write_text(action + "\n")
PY
  SNAPSHOT_ID=$(cat "$WORK/snapshot-$ARCH.id")
  snapshot_action=$(cat "$WORK/snapshot-$ARCH.action")
  snapshot_sig_ok=0
  meta_pub=${CATALOG_METADATA_PUB_FILE:-$SCRIPT_DIR/../keys/catalog-metadata.pub.pem}
  if [ "$snapshot_action" = unchanged ] && [ -f "$INDEX/snapshot.json.sig" ] \
      && [ -f "$meta_pub" ] \
      && openssl pkeyutl -verify -pubin -inkey "$meta_pub" -rawin \
           -in "$INDEX/snapshot.json" -sigfile "$INDEX/snapshot.json.sig" \
           >/dev/null 2>&1; then
    snapshot_sig_ok=1
  fi
  if [ "$snapshot_action" = new ] || [ "$snapshot_sig_ok" -ne 1 ]; then
    bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" "$INDEX/snapshot.json"
  fi
  if [ "$snapshot_action" = unchanged ] && [ "$snapshot_sig_ok" -eq 1 ]; then
    note "snapshot sin cambios funcionales: $SNAPSHOT_ID (se conserva snapshot.json y su firma)"
  else
    note "snapshot firmado: $SNAPSHOT_ID (catalog.tsv + termux-flake.tar.gz + manifest.json)"
  fi
  note "metadatos firmados: catalog.tsv, manifest.json${meta_files[3]:+, termux-flake.tar.gz}, snapshot.json"
elif [ "$all_processed" -eq 1 ]; then
  [ "${ALLOW_UNSIGNED_DEV:-0}" = 1 ] || \
    die "publicación de producción exige METADATA_KEY_FILE (CI-005); para desarrollo local aislado usa ALLOW_UNSIGNED_DEV=1"
  note "AVISO: sin METADATA_KEY_FILE; catalog.tsv/manifest.json/snapshot sin firmar (ALLOW_UNSIGNED_DEV=1)"
  rm -f "$INDEX/snapshot.json" "$INDEX/snapshot.json.sig"
else
  note "índice parcial: sin firma de metadatos hasta completar los tars"
fi
inventory_file=''
inventory_uploaded=0
if [ "$all_processed" -eq 1 ]; then
  # Inventario compacto firmado de paths publicados (M21/perf): build-catalog
  # lo descarga una vez y evita cientos/miles de GET narinfo.
  inventory_file=$WORK/inventory-$ARCH.json
  rm -f "$inventory_file" "$inventory_file.sig"
  python3 "$SCRIPT_DIR/cache-inventory.py" build \
    --index-dir "$INDEX" --arch "$ARCH" --out "$inventory_file" >/dev/null \
    || die "no se pudo construir el inventario de la cache"
  if [ -n "${METADATA_KEY_FILE:-}" ]; then
    bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" "$inventory_file"
  else
    [ "${ALLOW_UNSIGNED_DEV:-0}" = 1 ] || \
      die "inventario sin firmar en publicación de producción (CI-005)"
    note "AVISO: sin METADATA_KEY_FILE; inventario sin firmar (ALLOW_UNSIGNED_DEV=1)"
  fi
fi
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -czf "$NARINFO_INDEX_TAR.tmp" -C "$INDEX" .
if [ -f "$NARINFO_INDEX_TAR" ] && cmp -s "$NARINFO_INDEX_TAR.tmp" "$NARINFO_INDEX_TAR"; then
  note "el índice no cambió; no se re-publica"
  rm -f "$NARINFO_INDEX_TAR.tmp"
else
  mv "$NARINFO_INDEX_TAR.tmp" "$NARINFO_INDEX_TAR"
  upload_files=("$NARINFO_INDEX_TAR" "$STATE_FILE")
  if [ "$all_processed" -eq 1 ]; then
    if [ -n "$inventory_file" ] && [ -f "$inventory_file.sig" ]; then
      upload_files+=("$inventory_file" "$inventory_file.sig")
      inventory_uploaded=1
    fi
    # Los assets del Release son compartidos por las dos arquitecturas:
    # catálogo y snapshot deben llevar $ARCH en el nombre o una publicación
    # concurrente de x86_64 y aarch64 se pisa y falla (HTTP 404/422).
    upload_files+=("$MANIFEST_OUT")
    assets_dir=$WORK/root-assets-$ARCH
    rm -rf "$assets_dir" && mkdir -p "$assets_dir"
    if [ -s "$CATALOG_OUT" ]; then
      # Un catalog.tsv vacío rompe la subida (HTTP 400): solo con contenido.
      cp "$CATALOG_OUT" "$assets_dir/catalog-$ARCH.tsv"
      upload_files+=("$assets_dir/catalog-$ARCH.tsv")
      if [ -f "$CATALOG_OUT.sig" ]; then
        cp "$CATALOG_OUT.sig" "$assets_dir/catalog-$ARCH.tsv.sig"
        upload_files+=("$assets_dir/catalog-$ARCH.tsv.sig")
      fi
    fi
    if [ -f "$MANIFEST_OUT.sig" ]; then
      upload_files+=("$MANIFEST_OUT.sig")
    fi
    if [ -f "$INDEX/snapshot.json" ]; then
      cp "$INDEX/snapshot.json" "$assets_dir/snapshot-$ARCH.json"
      upload_files+=("$assets_dir/snapshot-$ARCH.json")
      if [ -f "$INDEX/snapshot.json.sig" ]; then
        cp "$INDEX/snapshot.json.sig" "$assets_dir/snapshot-$ARCH.json.sig"
        upload_files+=("$assets_dir/snapshot-$ARCH.json.sig")
      fi
    fi
  fi
  ok=0
  for attempt in 1 2 3; do
    if upload_release_assets "$SOURCE_TAG" "${upload_files[@]}" \
        && verify_uploaded_assets "$SOURCE_TAG" "${upload_files[@]}"; then
      ok=1
      break
    fi
    note "reintento de subida/verificación del índice ($attempt)"
    sleep $((attempt * 10))
  done
  [ "$ok" -eq 1 ] || die_net "no se pudo subir/verificar el índice acumulado"
fi
# Si el índice no cambió pero faltaba el inventario firmado (rollout o
# re-ejecución), se sube igualmente para que Pages lo sirva de forma atómica.
if [ "$all_processed" -eq 1 ] && [ "$inventory_uploaded" -eq 0 ] \
    && [ -n "$inventory_file" ] && [ -f "$inventory_file.sig" ]; then
  upload_release_assets "$SOURCE_TAG" "$inventory_file" "$inventory_file.sig" \
    && verify_uploaded_assets "$SOURCE_TAG" "$inventory_file" "$inventory_file.sig" \
    || die_net "no se pudo publicar/verificar inventory-$ARCH.json"
fi

# Histórico reproducible: se guarda una copia direccionada por id del
# snapshot en SNAPSHOT_TAG (por defecto catalog-snapshots) y el índice
# snapshots-<arch>.json en INDEX_TAG. La entrada nueva registra su release para
# que candidate-manifest y la retención direccionen cada asset sin ambigüedad.
# Retención explícita: índice de los últimos 20 snapshots por arquitectura;
# los assets de los retirados se borran de su Release. Los NAR son
# inmutables/compartidos por store path y no se duplican ni se borran aquí.
if [ "$all_processed" -eq 1 ] && [ -n "$SNAPSHOT_ID" ] && [ -f "$INDEX/snapshot.json" ]; then
  if [ -n "${GH_TOKEN:-}" ]; then
    hist_tag=$SNAPSHOT_TAG
    idx_tag=$INDEX_TAG
    ensure_release "$idx_tag" "$idx_tag" \
      "Snapshots históricos del catálogo termux-nix (snapshot, catálogo, flake perezoso, manifest, índice de narinfos y firmas direccionados por id; los NAR se comparten por store path)." \
      || die_net "no se pudo crear ni leer el Release $idx_tag"
    if [ "$hist_tag" != "$idx_tag" ]; then
      ensure_release "$hist_tag" "$hist_tag" \
        "Snapshots inmutables del catálogo termux-nix (segundo Release de metadatos por tope de 1000 assets de catalog-snapshots; B13/B14)." \
        || die_net "no se pudo crear ni leer el Release $hist_tag"
    fi
    hist_idx=$WORK/snapshots-$ARCH.json
    rm -f "$hist_idx" "$hist_idx.removed"
    # Si el índice existe pero no baja íntegro, se falla: sobrescribirlo como
    # nuevo perdería el índice y la retención de snapshots previos.
    meta_rc=0
    asset_meta_for "$idx_tag" "snapshots-$ARCH.json" >/dev/null 2>&1 || meta_rc=$?
    if [ "$meta_rc" -eq 0 ]; then
      download_release_asset "snapshots-$ARCH.json" "$hist_idx" 4 "$idx_tag" \
        || die_net "no se pudo descargar snapshots-$ARCH.json del histórico"
    elif [ "$meta_rc" -ne 1 ]; then
      die_net "no se pudieron leer los assets de $idx_tag"
    fi
    # Pins: protegen snapshots de la poda. Se combinan los pins versionados
    # del repo (pins/*.json o PINS_DIR) con los assets `pin-*.json` de los
    # Releases de metadatos. La poda (ventana de 20 + pins vigentes) y la
    # verificación de referencias viven en scripts/prune-snapshots.py.
    pins_dir=$WORK/pins
    rm -rf "$pins_dir" && mkdir -p "$pins_dir"
    pins_src=${PINS_DIR:-$SCRIPT_DIR/../pins}
    if [ -d "$pins_src" ]; then
      for pin_file in "$pins_src"/*.json; do
        [ -f "$pin_file" ] || continue
        cp "$pin_file" "$pins_dir/$(basename "$pin_file")"
      done
    fi
    pin_tags=("$idx_tag")
    [ "$hist_tag" = "$idx_tag" ] || pin_tags+=("$hist_tag")
    for _pin_tag in "${pin_tags[@]}"; do
      if refresh_release_meta "$_pin_tag"; then
        while IFS= read -r pin_asset; do
          [ -n "$pin_asset" ] || continue
          pin_dest=$pins_dir/${pin_asset#pin-}
          [ -f "$pin_dest" ] || download_release_asset "$pin_asset" "$pin_dest" 3 "$_pin_tag" \
            || die_net "no se pudo descargar el pin $pin_asset"
        done < <(python3 - "$RELEASE_META_DIR/${_pin_tag//\//_}.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
for a in data.get("assets", []):
    name = a.get("name", "") if isinstance(a, dict) else ""
    if name.startswith("pin-") and name.endswith(".json"):
        print(name)
PY
)
      fi
    done
    # El agregador vigente (termux-multiarch-latest.json) también es una
    # referencia retenida: sus inputs x86_64/aarch64 no se podan y un
    # agregador que apunte a un snapshot ausente aborta la publicación.
    prune_args=(--index "$hist_idx" --arch "$ARCH" --retention 20
      --snapshot-json "$INDEX/snapshot.json" --sid "$SNAPSHOT_ID"
      --release-tag "$hist_tag"
      --pins-dir "$pins_dir" --removed-out "$hist_idx.removed")
    retained_agg=$WORK/retained-aggregator-latest.json
    rm -f "$retained_agg"
    agg_meta_rc=0
    asset_meta_for "$idx_tag" "termux-multiarch-latest.json" >/dev/null 2>&1       || agg_meta_rc=$?
    if [ "$agg_meta_rc" -eq 0 ]; then
      download_release_asset "termux-multiarch-latest.json" "$retained_agg" 3 "$idx_tag" \
        || die_net "no se pudo descargar termux-multiarch-latest.json para protección de retención"
      prune_args+=(--aggregator-file "$retained_agg")
    elif [ "$agg_meta_rc" -ne 1 ]; then
      die_net "no se pudieron leer los assets de $idx_tag para proteger el agregador vigente"
    fi
    rc=0
    python3 "$SCRIPT_DIR/prune-snapshots.py" "${prune_args[@]}" || rc=$?
    case "$rc" in
      0)
        snapshot_assets_dir=$WORK/snapshot-assets
        rm -rf "$snapshot_assets_dir" && mkdir -p "$snapshot_assets_dir"
        cp "$INDEX/snapshot.json" "$snapshot_assets_dir/snapshot-$ARCH-$SNAPSHOT_ID.json"
        cp "$INDEX/snapshot.json.sig" "$snapshot_assets_dir/snapshot-$ARCH-$SNAPSHOT_ID.json.sig"
        cp "$INDEX/catalog.tsv" "$snapshot_assets_dir/catalog-$ARCH-$SNAPSHOT_ID.tsv"
        cp "$INDEX/catalog.tsv.sig" "$snapshot_assets_dir/catalog-$ARCH-$SNAPSHOT_ID.tsv.sig"
        cp "$INDEX/termux-flake.tar.gz" "$snapshot_assets_dir/flake-$ARCH-$SNAPSHOT_ID.tar.gz"
        cp "$INDEX/termux-flake.tar.gz.sig" "$snapshot_assets_dir/flake-$ARCH-$SNAPSHOT_ID.tar.gz.sig"
        cp "$INDEX/manifest.json" "$snapshot_assets_dir/manifest-$ARCH-$SNAPSHOT_ID.json"
        cp "$INDEX/manifest.json.sig" "$snapshot_assets_dir/manifest-$ARCH-$SNAPSHOT_ID.json.sig"
        cp "$INDEX/nix-cache-info" "$snapshot_assets_dir/nix-cache-info-$ARCH-$SNAPSHOT_ID.txt"
        cp "$NARINFO_INDEX_TAR" "$snapshot_assets_dir/narinfo-index-$ARCH-$SNAPSHOT_ID.tar.gz"
        # Primero todos los assets del snapshot; solo cuando están verificados
        # en su Release se publica el índice que los declara.
        upload_release_assets "$hist_tag" "$snapshot_assets_dir"/* \
          && verify_uploaded_assets "$hist_tag" "$snapshot_assets_dir"/* \
          || die_net "no se pudieron archivar/verificar los assets del snapshot $SNAPSHOT_ID"
        upload_release_assets "$idx_tag" "$hist_idx" \
          && verify_uploaded_assets "$idx_tag" "$hist_idx" \
          || die_net "no se pudo actualizar/verificar snapshots-$ARCH.json"
        if [ -f "$hist_idx.removed" ]; then
          while IFS=$'\t' read -r old_tag old_asset; do
            [ -n "$old_asset" ] || continue
            [ -n "$old_tag" ] || old_tag=$idx_tag
            deleted=0
            for attempt in 1 2 3; do
              if gh release delete-asset "$old_tag" "$old_asset" --repo "$REPO" --yes \
                  >/dev/null 2>&1; then
                deleted=1
                break
              fi
              sleep $((attempt * 5))
            done
            [ "$deleted" -eq 1 ] \
              || note "aviso: no se pudo borrar el asset retirado $old_asset de $old_tag"
          done < "$hist_idx.removed"
        fi
        note "snapshot histórico publicado: $hist_tag/$SNAPSHOT_ID (índice $idx_tag)"
        ;;
      3)
        note "snapshot $SNAPSHOT_ID ya estaba en el histórico de $ARCH; sin cambios"
        ;;
      4)
        die "pin vigente inválido o referenciando un snapshot ausente en snapshots-$ARCH.json; no se actualiza el histórico"
        ;;
      5)
        die "NAR de un snapshot pinneado no disponible; no se actualiza el histórico"
        ;;
      *)
        die "snapshots-$ARCH.json ilegible o inconsistente; no se actualiza el histórico (rc=$rc)"
        ;;
    esac
  else
    note "aviso: sin GH_TOKEN; snapshot histórico no archivado"
  fi
fi

# Flake agregador remoto multiarch (`termux-multiarch`): cada publicación
# registra su estado por arquitectura (remote-state-<arch>.json: sid, sha256,
# narHash y URL inmutable flake-<arch>-<sid>.tar.gz). Cuando están los dos
# estados se regenera de forma determinista el flake agregador con flake.nix
# (inputs x86_64/aarch64) y flake.lock (narHash por input), se firma con la
# clave de metadatos y se publica `termux-multiarch-<id>.tar.gz` (inmutable) y
# `termux-multiarch-latest.json` en el Release catalog-snapshots. Pages copia
# el vigente en cache/termux-multiarch/.
if [ "$all_processed" -eq 1 ] && [ -f "$INDEX/snapshot.json" ] \
    && [ -f "$INDEX/termux-flake.tar.gz" ] && [ -n "${SNAPSHOT_ID:-}" ]; then
  if [ -n "${GH_TOKEN:-}" ]; then
    hist_tag=$SNAPSHOT_TAG
    idx_tag=$INDEX_TAG
    remote_state=$WORK/remote-state-$ARCH.json
    rm -f "$remote_state"
    state_args=()
    if [ -n "${REMOTE_FLAKE_URL_TEMPLATE:-}" ]; then
      state_args+=(--flake-url-template "$REMOTE_FLAKE_URL_TEMPLATE")
    fi
    python3 "$SCRIPT_DIR/gen-remote-flake.py" state \
      --arch "$ARCH" --snapshot-json "$INDEX/snapshot.json" \
      --flake-tar "$INDEX/termux-flake.tar.gz" --repo "$REPO" \
      "${state_args[@]}" --out "$remote_state" >/dev/null
    ensure_release "$idx_tag" "$idx_tag" \
      "Snapshots históricos del catálogo termux-nix (snapshot, catálogo, flake perezoso, manifest, índice de narinfos y firmas direccionados por id; los NAR se comparten por store path)." \
      || die_net "no se pudo crear ni leer el Release $idx_tag"
    if [ "$hist_tag" != "$idx_tag" ]; then
      ensure_release "$hist_tag" "$hist_tag" \
        "Snapshots inmutables del catálogo termux-nix (segundo Release de metadatos por tope de 1000 assets de catalog-snapshots; B13/B14)." \
        || die_net "no se pudo crear ni leer el Release $hist_tag"
    fi
    upload_release_assets "$idx_tag" "$remote_state" \
      && verify_uploaded_assets "$idx_tag" "$remote_state" \
      || die_net "no se pudo publicar remote-state-$ARCH.json"
    have_all=1
    for ra in x86_64 aarch64; do
      st=$WORK/remote-state-$ra.json
      rm -f "$st"
      meta_rc=0
      asset_meta_for "$idx_tag" "remote-state-$ra.json" >/dev/null 2>&1 || meta_rc=$?
      if [ "$meta_rc" -eq 0 ]; then
        download_release_asset "remote-state-$ra.json" "$st" 4 "$idx_tag" \
          || die_net "no se pudo descargar remote-state-$ra.json"
      elif [ "$meta_rc" -eq 1 ]; then
        have_all=0
      else
        die_net "no se pudieron leer los assets de $idx_tag"
      fi
    done
    if [ "$have_all" -eq 1 ]; then
      agg_dir=$WORK/remote-flake
      rm -rf "$agg_dir"
      python3 "$SCRIPT_DIR/gen-remote-flake.py" generate \
        --x86-state "$WORK/remote-state-x86_64.json" \
        --aarch-state "$WORK/remote-state-aarch64.json" \
        --out-dir "$agg_dir" > "$WORK/remote-flake-report.json"
      agg_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$agg_dir/remote-flake.json")
      agg_tar=$WORK/termux-multiarch-$agg_id.tar.gz
      rm -f "$agg_tar" "$agg_tar.sig"
      tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
        -czf "$agg_tar" -C "$agg_dir" .
      latest_json=$WORK/termux-multiarch-latest.json
      rm -f "$latest_json" "$latest_json.sig"
      latest_args=(--dir "$agg_dir" --tar "$agg_tar" --repo "$REPO" --out "$latest_json")
      if [ -n "${REMOTE_FLAKE_ASSET_URL_TEMPLATE:-}" ]; then
        latest_args+=(--aggregator-url-template "$REMOTE_FLAKE_ASSET_URL_TEMPLATE")
      fi
      agg_generated=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("generated",""))' "$INDEX/snapshot.json")
      python3 "$SCRIPT_DIR/gen-remote-flake.py" latest \
        "${latest_args[@]}" --generated "$agg_generated" >/dev/null
      agg_tar_files=("$agg_tar")
      agg_latest_files=("$latest_json")
      if [ -n "${METADATA_KEY_FILE:-}" ]; then
        bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" \
          "$agg_tar" "$latest_json"
        agg_tar_files+=("$agg_tar.sig")
        agg_latest_files+=("$latest_json.sig")
      fi
      upload_release_assets "$hist_tag" "${agg_tar_files[@]}" \
        && verify_uploaded_assets "$hist_tag" "${agg_tar_files[@]}" \
        || die_net "no se pudieron publicar los assets inmutables del flake agregador remoto"
      upload_release_assets "$idx_tag" "${agg_latest_files[@]}" \
        && verify_uploaded_assets "$idx_tag" "${agg_latest_files[@]}" \
        || die_net "no se pudo publicar termux-multiarch-latest.json"
      note "flake agregador remoto publicado: $hist_tag/termux-multiarch-$agg_id.tar.gz (latest en $idx_tag)"
    else
      note "aviso: falta remote-state de alguna arquitectura; agregador remoto no regenerado todavía"
    fi
  else
    note "aviso: sin GH_TOKEN; flake agregador remoto no publicado"
  fi
fi

note "publicación terminada: $(find "$INDEX" -name '*.narinfo' | wc -l) narinfos, shard_next=$shard_next"
# Solo un índice auditado completo puede desplegarse en Pages (lo lee el job
# `pages` del workflow de publicación).
if [ "$all_processed" -eq 1 ] && [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "complete=true" >> "$GITHUB_OUTPUT"
fi
