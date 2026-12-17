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
set -euo pipefail
export LC_ALL=C
# nix store sign/verify son comandos de nix-command.
export NIX_CONFIG="${NIX_CONFIG:-experimental-features = nix-command flakes}"

: "${ARCH:?}" "${REPO:?}" "${WORK:?}" "${KEY_FILE:?}" "${PUBLIC_KEY_FILE:?}"
SOURCE_TAG=${SOURCE_TAG:-catalog-cache}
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
note() { echo "publish-cache: $*" >&2; }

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
mkdir -p "$WORK" "$INDEX" "$CACHE_ROOT"

# El store lógico de los narinfos es el de Termux: sin esto, `nix store
# sign/verify --store file://...` rechaza los StorePath del catálogo.
export NIX_STORE_DIR=${NIX_STORE_DIR:-/data/data/com.termux/files/usr/nix/store}
export NIX_CONF_DIR=${NIX_CONF_DIR:-$WORK/nix-conf}
mkdir -p "$NIX_CONF_DIR"
printf '%s\n' 'experimental-features = nix-command flakes' \
  > "$NIX_CONF_DIR/nix.conf"

# Estado, checkpoint e índice previos. Si no existen es la primera ejecución.
# El Release se reescribe con --clobber mientras otro run publica: se reintenta
# hasta tener el checkpoint.
for attempt in $(seq 1 15); do
  for pattern in "catalog-done-$ARCH.tsv" "catalog-state-$ARCH.json" \
                 "trusted-public-keys.txt"; do
    gh release download "$SOURCE_TAG" --repo "$REPO" --dir "$WORK" --clobber \
      --pattern "$pattern" || true
  done
  [ -f "$DONE_FILE" ] && break
  note "checkpoint aún no disponible (intento $attempt); reintentando"
  sleep 20
done
# Descarga un asset con reintentos: 0 si se descargó o si el Release no lo
# tiene todavía (primera ejecución); 1 si el Release lo lista pero no baja.
fetch_asset() {
  local name=$1 attempt assets
  for attempt in $(seq 1 10); do
    if gh release download "$SOURCE_TAG" --repo "$REPO" --dir "$WORK" \
        --clobber --pattern "$name" 2>/dev/null; then
      return 0
    fi
    assets=$(gh release view "$SOURCE_TAG" --repo "$REPO" --json assets \
      --jq '.assets[].name' 2>/dev/null) || { sleep 15; continue; }
    printf '%s\n' "$assets" | grep -qxF "$name" || return 0
    note "asset $name aún no descargable (intento $attempt); reintentando"
    sleep 15
  done
  return 1
}
fetch_asset "$(basename "$NARINFO_INDEX_TAR")" \
  || die "no se pudo descargar el índice acumulado"
fetch_asset "$(basename "$STATE_FILE")" || die "no se pudo descargar el estado"
[ -f "$DONE_FILE" ] || die "falta el checkpoint $DONE_FILE"
if [ -f "$NARINFO_INDEX_TAR" ]; then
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
for attempt in 1 2 3 4 5; do
  if assets_text=$(gh release view "$SOURCE_TAG" --repo "$REPO" --json assets \
      --jq '.assets[].name' 2>/dev/null); then
    break
  fi
  note "no se pudo leer el Release (intento $attempt); reintentando"
  sleep 15
done
[ -n "$assets_text" ] || die "no se pudo leer el Release $SOURCE_TAG tras 5 intentos"
mapfile -t all_tars < <(printf '%s\n' "$assets_text" \
  | grep -E "^catalog-cache-$ARCH-[0-9]+\.tar\.gz(\.part-[0-9]+)?$|^own-cache-$ARCH-[0-9]+\.tar\.gz$" | sort -V || true)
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
  : > "$out"
  parts_dir=$WORK/parts
  rm -rf "$parts_dir" && mkdir -p "$parts_dir"
  for part in "${tar_parts[@]}"; do
    gh release download "$SOURCE_TAG" --repo "$REPO" --dir "$parts_dir" --pattern "$part" --clobber
    cat "$parts_dir/$part" >> "$out"
    rm -f "$parts_dir/$part"
  done
  tar -xzf "$out" -C "$CACHE_ROOT"
  rm -f "$out"
  CACHE_DIR=$CACHE_ROOT/cache
  if [ ! -d "$CACHE_DIR" ]; then
    # Lote sin paths nuevos: solo checkpoint/claves.
    note "$base no trae cache; se marca procesado"
    processed_json=$(python3 -c 'import json,sys; l=json.loads(sys.argv[1]); l.append(sys.argv[2]); print(json.dumps(sorted(set(l))))' "$processed_json" "$base")
    processed_count=$((processed_count + 1))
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
    gh release upload "$SOURCE_TAG" "$DONE_FILE" --repo "$REPO" --clobber \
      || die "no se pudo subir el checkpoint corregido"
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
      if ! gh release view "$tag" --repo "$REPO" >/dev/null 2>&1; then
        gh release create "$tag" --repo "$REPO" --title "$tag" \
          --notes "NAR de la binary cache termux-nix ($ARCH). Assets individuales: Nix descarga solo los NAR necesarios."
      fi
      mapfile -t shard_files < <(awk -F'\t' -v s="$shard" '$1 == s { print $3 }' "$shards_out")
      # Lo ya subido en un intento anterior no se repite (el run puede haberse
      # cortado por límite de API): el estado real es el del Release.
      uploaded=$WORK/uploaded-$tag.txt
      gh release view "$tag" --repo "$REPO" --json assets --jq '.assets[].name' \
        > "$uploaded" 2>/dev/null || : > "$uploaded"
      mapfile -t todo < <(for f in "${shard_files[@]}"; do
        grep -qxF "$(basename "$f")" "$uploaded" || printf '%s\n' "$f"
      done)
      if [ ${#todo[@]} -gt 0 ]; then
        release_id=$(gh release view "$tag" --repo "$REPO" --json databaseId --jq .databaseId)
        export GH_TOKEN REPO release_id UPLOADED=$uploaded
        # Subidas en paralelo con la API de assets (curl directo al endpoint de
        # uploads): es el cuello de botella del catálogo completo. Un fallo se
        # reintenta; si persiste, el run muere y el siguiente reanuda porque el
        # estado real es la lista de assets del Release.
        if printf '%s\0' "${todo[@]}" | xargs -0 -r -n1 -P4 bash -c '
            f=$1; name=$(basename "$f")
            for a in 1 2 3; do
              if curl -fsS --retry 2 -X POST \
                   -H "Authorization: token $GH_TOKEN" \
                   -H "Content-Type: application/octet-stream" \
                   --data-binary @"$f" \
                   "https://uploads.github.com/repos/$REPO/releases/$release_id/assets?name=$name" \
                   >/dev/null; then
                printf "%s\n" "$name" >> "$UPLOADED"
                exit 0
              fi
              sleep $((a * 10))
            done
            echo "falló la subida de $name" >&2
            exit 1' _; then
          note "NAR subidos a $tag: ${#todo[@]}"
        else
          die "no se pudieron subir todos los NAR a $tag"
        fi
      fi
      note "shard $tag: ${#shard_files[@]} NAR"
    done < <(cut -f1 "$shards_out" | sort -un)
    # Antes de confirmar el índice: cada NAR listado debe existir de verdad en
    # su Release. Una subida perdida no puede quedar como narinfo válido.
    while read -r shard; do
      tag=$NAR_TAG_PREFIX-$shard
      assets_file=$WORK/assets-$tag.txt
      gh release view "$tag" --repo "$REPO" --json assets \
        --jq '.assets[].name' > "$assets_file"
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
  gh release upload "$SOURCE_TAG" --repo "$REPO" --clobber \
    "$NARINFO_INDEX_TAR" "$STATE_FILE"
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
  # Poda de narinfos históricos con referencias colgantes (restos B19);
  # si un path del checkpoint vigente las tiene, falla para reconstruirlo.
  python3 "$SCRIPT_DIR/prune-index.py" \
    --index-dir "$INDEX" --checkpoint "$DONE_FILE" --arch "$ARCH" \
    || die "hay paquetes del checkpoint con referencias sin narinfo; reconstruir antes de publicar"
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
    gh release list --repo "$REPO" --limit 500 --json tagName --jq '.[].tagName' \
      | grep -E "^$NAR_TAG_PREFIX(-[0-9]+)+$" | sort -V > "$WORK/nar-tags.txt" || true
    : > "$WORK/published-assets.txt"
    while read -r tag; do
      gh release view "$tag" --repo "$REPO" --json assets --jq '.assets[].name' \
        | sed "s|^|$tag/|" >> "$WORK/published-assets.txt"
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
  python3 "$SCRIPT_DIR/gen-flake.py" \
    --packages-json "$PACKAGES_JSON" \
    --catalog-tsv "$INDEX/catalog.tsv" \
    --arch "$ARCH" \
    --out-dir "$flake_dir" \
    --generated "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --report "$WORK/flake-report-$ARCH.json"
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
Path(out).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
Path(index, "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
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
  rm -f "$INDEX/snapshot.json" "$INDEX/snapshot.json.sig"
  python3 - "$INDEX" "$ARCH" "$WORK/snapshot-$ARCH.id" <<'PY'
import hashlib, json, sys, time
from pathlib import Path
index, arch, sid_out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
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
snap = {
    "schema": 1,
    "arch": arch,
    "snapshot": sid,
    "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "components": comps,
}
(index / "snapshot.json").write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n")
sid_out.write_text(sid + "\n")
PY
  SNAPSHOT_ID=$(cat "$WORK/snapshot-$ARCH.id")
  bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" "$INDEX/snapshot.json"
  note "snapshot firmado: $SNAPSHOT_ID (catalog.tsv + termux-flake.tar.gz + manifest.json)"
  note "metadatos firmados: catalog.tsv, manifest.json${meta_files[3]:+, termux-flake.tar.gz}, snapshot.json"
elif [ "$all_processed" -eq 1 ]; then
  note "AVISO: sin METADATA_KEY_FILE; catalog.tsv/manifest.json/snapshot quedan sin firmar (solo desarrollo)"
  rm -f "$INDEX/snapshot.json" "$INDEX/snapshot.json.sig"
else
  note "índice parcial: sin firma de metadatos hasta completar los tars"
fi
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -czf "$NARINFO_INDEX_TAR.tmp" -C "$INDEX" .
if [ -f "$NARINFO_INDEX_TAR" ] && cmp -s "$NARINFO_INDEX_TAR.tmp" "$NARINFO_INDEX_TAR"; then
  note "el índice no cambió; no se re-publica"
  rm -f "$NARINFO_INDEX_TAR.tmp"
else
  mv "$NARINFO_INDEX_TAR.tmp" "$NARINFO_INDEX_TAR"
  upload_files=("$NARINFO_INDEX_TAR" "$STATE_FILE")
  if [ "$all_processed" -eq 1 ]; then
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
    if gh release upload "$SOURCE_TAG" "${upload_files[@]}" \
        --repo "$REPO" --clobber; then
      ok=1
      break
    fi
    note "reintento de subida del índice ($attempt)"
    sleep 20
  done
  [ "$ok" -eq 1 ] || die "no se pudo subir el índice acumulado"
fi

# Histórico reproducible: se guarda una copia direccionada por id del
# snapshot (catálogo + flake + firma) en el Release `catalog-snapshots`.
# Retención explícita: índice de los últimos 20 snapshots; los NAR son
# inmutables/compartidos y no se duplican ni se borran aquí.
if [ "$all_processed" -eq 1 ] && [ -n "$SNAPSHOT_ID" ] && [ -f "$INDEX/snapshot.json" ]; then
  if [ -n "${GH_TOKEN:-}" ]; then
    hist_tag=catalog-snapshots
    if ! gh release view "$hist_tag" --repo "$REPO" >/dev/null 2>&1; then
      gh release create "$hist_tag" --repo "$REPO" --title "$hist_tag" \
        --notes "Snapshots históricos del catálogo termux-nix (catálogo, flake perezoso y firmas direccionados por id; los NAR se comparten por store path)." \
        || note "aviso: no se pudo crear el Release $hist_tag"
    fi
    hist_idx=$WORK/snapshots-$ARCH.json
    rm -f "$hist_idx"
    gh release download "$hist_tag" --repo "$REPO" --dir "$WORK" \
      --pattern "snapshots-$ARCH.json" --clobber 2>/dev/null || true
    if python3 - "$hist_idx" "$SNAPSHOT_ID" "$ARCH" "$INDEX/snapshot.json" <<'PY'
import json, sys
from pathlib import Path
idx_path, sid, arch, snap_path = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
snap = json.loads(snap_path.read_text())
entries = []
if idx_path.is_file():
    try:
        data = json.loads(idx_path.read_text())
        entries = data.get("snapshots", []) if isinstance(data, dict) else []
    except Exception:
        entries = []
if any(e.get("snapshot") == sid for e in entries if isinstance(e, dict)):
    raise SystemExit(3)
assets = {
    "snapshot.json": f"snapshot-{arch}-{sid}.json",
    "snapshot.json.sig": f"snapshot-{arch}-{sid}.json.sig",
    "catalog.tsv": f"catalog-{arch}-{sid}.tsv",
    "catalog.tsv.sig": f"catalog-{arch}-{sid}.tsv.sig",
    "termux-flake.tar.gz": f"flake-{arch}-{sid}.tar.gz",
    "termux-flake.tar.gz.sig": f"flake-{arch}-{sid}.tar.gz.sig",
}
entry = {
    "snapshot": sid,
    "arch": arch,
    "generated": snap.get("generated", ""),
    "components": snap.get("components", {}),
    "assets": assets,
}
entries.append(entry)
# Retención de metadatos: últimos 20; los assets de los retirados se borran.
entries.sort(key=lambda e: (e.get("generated", ""), e.get("snapshot", "")))
removed = entries[:-20]
entries = entries[-20:]
pruned = [name for e in removed for name in (e.get("assets") or {}).values()]
out = {"schema": 1, "arch": arch, "retention": 20,
       "note": "NARs compartidos por store path; no se duplican por snapshot.",
       "snapshots": entries}
idx_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
Path(str(idx_path) + ".removed").write_text("\n".join(pruned))
PY
    then
      mkdir -p "$WORK/snapshot-assets"
      cp "$INDEX/snapshot.json" "$WORK/snapshot-assets/snapshot-$ARCH-$SNAPSHOT_ID.json"
      cp "$INDEX/snapshot.json.sig" "$WORK/snapshot-assets/snapshot-$ARCH-$SNAPSHOT_ID.json.sig"
      cp "$INDEX/catalog.tsv" "$WORK/snapshot-assets/catalog-$ARCH-$SNAPSHOT_ID.tsv"
      cp "$INDEX/catalog.tsv.sig" "$WORK/snapshot-assets/catalog-$ARCH-$SNAPSHOT_ID.tsv.sig"
      cp "$INDEX/termux-flake.tar.gz" "$WORK/snapshot-assets/flake-$ARCH-$SNAPSHOT_ID.tar.gz"
      cp "$INDEX/termux-flake.tar.gz.sig" "$WORK/snapshot-assets/flake-$ARCH-$SNAPSHOT_ID.tar.gz.sig"
      gh release upload "$hist_tag" "$WORK"/snapshot-assets/* --repo "$REPO" --clobber \
        || note "aviso: falló subir assets del snapshot histórico"
      gh release upload "$hist_tag" "$hist_idx" --repo "$REPO" --clobber \
        || note "aviso: falló actualizar snapshots-$ARCH.json"
      if [ -f "$hist_idx.removed" ]; then
        while IFS= read -r old_asset; do
          [ -n "$old_asset" ] || continue
          gh release delete-asset "$hist_tag" "$old_asset" --repo "$REPO" --yes >/dev/null 2>&1 || true
        done < "$hist_idx.removed"
      fi
      note "snapshot histórico publicado: $hist_tag/$SNAPSHOT_ID"
    else
      note "snapshot $SNAPSHOT_ID ya estaba en el histórico de $ARCH"
    fi
  else
    note "aviso: sin GH_TOKEN; snapshot histórico no archivado"
  fi
fi

note "publicación terminada: $(find "$INDEX" -name '*.narinfo' | wc -l) narinfos, shard_next=$shard_next"
# Solo un índice auditado completo puede desplegarse en Pages (lo lee el job
# `pages` del workflow de publicación).
if [ "$all_processed" -eq 1 ] && [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "complete=true" >> "$GITHUB_OUTPUT"
fi
