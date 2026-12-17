#!/usr/bin/env bash
# Construye la binary cache del catálogo Termux completo por lotes.
#
# Igual que build-cache.sh, está pensado para un runner Ubuntu con Nix 2.36:
# adopta el store-dir lógico de Termux con NIX_STORE_DIR y usa un prefijo
# Termux falso para el builder ($PREFIX/bin/bash, dpkg-deb). Nada del payload
# Termux se ejecuta: los .deb solo se desempaquetan, así que sirve igual para
# aarch64 o x86_64.
#
# El store del catálogo completo (3049 paquetes en x86_64) no cabe en un
# runner, así que el trabajo es incremental y reanudable:
#   1. convierte el catálogo completo (termux-apt-to-nix.py --all)
#   2. elige los primeros --max-packages paquetes que no estén en el checkpoint
#   3. construye el lote; con --cache-url, Nix sustituye de la cache publicada
#      las dependencias ya convertidas en vez de reconstruirlas
#   4. firma y copia a la cache local solo los paths que no estén ya en la
#      cache remota
#   5. registra en el checkpoint TODO output realizado en el run (también las
#      dependencias nuevas), no solo los del lote, para no repetirlas
#
# Uso:
#   scripts/build-catalog.sh --arch x86_64 --index Packages \
#       --out-dir build/catalog-x86_64
#
# Requisitos (solo fuera de --dry-run):
#   - nix, nix-build, nix-instantiate, nix-store, nix-env en PATH
#   - python3 (también en --dry-run: el conversor es Python)
#   - $PREFIX/bin con bash, dpkg-deb y coreutils (el workflow los crea)
#   - curl si --cache-url es HTTP(S)
#
# Salida ($out-dir):
#   cache/                    binary cache de los paths nuevos
#   catalog-done.tsv          checkpoint nombre<TAB>store-path<TAB>arch
#   public.key                clave pública del run
#   trusted-public-keys.txt   claves públicas acumuladas (la descarga el workflow)
#   batch.env                 resumen del lote (ARCH, BATCH_*, CACHE_URL, ...)
#   work/                     catálogo generado y estado local de Nix (no publicar)
#
# Clave: --key-file usa una clave existente; sin él se genera una efímera de
# prueba en work/keys/. Las claves reales nunca entran en el repo.

set -euo pipefail

prefix=/data/data/com.termux/files/usr
arch=
index=
out_dir=
key_file=
cache_url=
done_file=
failed_file=
state_file=
retry_failed=0
reset_done=0
strict_legacy=0
verify_outputs=0
max_packages=100
max_jobs=2
offset=0
dry_run=0
package_names=()

usage() {
  cat >&2 <<'EOF'
uso: build-catalog.sh --arch ARCH --index PACKAGES --out-dir DIR [opciones]

  --arch ARCH        x86_64 | aarch64 (arquitectura del catálogo Termux)
  --index FILE       índice Packages de Termux (APT)
  --out-dir DIR      directorio de salida (cache, checkpoint y estado)
  --prefix DIR       prefijo Termux (default /data/data/com.termux/files/usr)
  --key-file FILE    clave secreta ed25519 para firmar (default: efímera)
  --cache-url URL    cache ya publicada (http(s)://, file:// o DIR) de la que
                     sustituir dependencias y que define los narinfos existentes
  --done-file FILE   checkpoint TSV (default DIR/catalog-done.tsv); cada
                     entrada guarda versión, sha256 del .deb, revisión del
                     conversor y store paths de dependencias
  --state-file FILE  estado global del checkpoint (default
                     DIR/catalog-state-ARCH.json): store-dir, conversor e índice
  --failed-file FILE paquetes que fallaron (default DIR/catalog-failed.tsv);
                     se saltan en lotes siguientes salvo --retry-failed
  --retry-failed     reintenta los paquetes fallidos
  --reset-done       ignora el checkpoint existente (empieza de cero)
  --strict-legacy    marca pendientes las entradas antiguas sin huella (en vez
                     de aceptarlas por versión y rellenarlas al reconstruir)
  --verify-outputs   reconstruye la salida esperada y marca pendientes los
                     paquetes (incluidas entradas legacy) cuyo store path
                     registrado no coincide con el catálogo actual
  --max-packages N   paquetes por lote (default 100)
  --offset N         salta los primeros N pendientes (muestreo de un lote
                     representativo en cualquier punto del catálogo)
  --max-jobs N       builds en paralelo (default 2)
  --package LISTA    construye explícitamente esos paquetes (repetible; acepta
                     comas o espacios), aunque el checkpoint los marque hechos:
                     sirve para probar una receta/canario. No construye el
                     resto. Ignora --max-packages/--offset.
  --dry-run          imprime el lote elegido y sale sin construir
EOF
}

die() { echo "error: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch=${2-}; shift 2 ;;
    --index) index=${2-}; shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    --prefix) prefix=${2-}; shift 2 ;;
    --key-file) key_file=${2-}; shift 2 ;;
    --cache-url) cache_url=${2-}; shift 2 ;;
    --done-file) done_file=${2-}; shift 2 ;;
    --state-file) state_file=${2-}; shift 2 ;;
    --failed-file) failed_file=${2-}; shift 2 ;;
    --retry-failed) retry_failed=1; shift ;;
    --reset-done) reset_done=1; shift ;;
    --strict-legacy) strict_legacy=1; shift ;;
    --verify-outputs) verify_outputs=1; shift ;;
    --max-packages) max_packages=${2-}; shift 2 ;;
    --offset) offset=${2-}; shift 2 ;;
    --max-jobs) max_jobs=${2-}; shift 2 ;;
    --package)
      raw=${2-}
      raw=${raw//,/ }
      read -r -a names <<< "$raw" || true
      package_names+=("${names[@]}")
      shift 2 ;;
    --dry-run) dry_run=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "argumento desconocido: $1" ;;
  esac
done

[ -n "$arch" ] || { usage; die "falta --arch"; }
case "$arch" in
  x86_64|aarch64) ;;
  *) die "arquitectura no soportada: $arch (x86_64 | aarch64)" ;;
esac
[ -n "$index" ] || { usage; die "falta --index"; }
[ -n "$out_dir" ] || { usage; die "falta --out-dir"; }
[ -f "$index" ] || die "no existe el índice: $index"
[[ "$max_packages" =~ ^[1-9][0-9]*$ ]] || die "--max-packages debe ser un entero positivo"
[[ "$offset" =~ ^[0-9]+$ ]] || die "--offset debe ser un entero no negativo"
[[ "$max_jobs" =~ ^[1-9][0-9]*$ ]] || die "--max-jobs debe ser un entero positivo"
if [ -n "$key_file" ] && [ ! -f "$key_file" ]; then
  die "no existe la clave: $key_file"
fi

command -v python3 >/dev/null || die "falta python3 en PATH"
# --dry-run solo convierte y elige lote: no toca el store ni el prefijo falso,
# así se puede ejecutar en un host sin Nix (los tests lo aprovechan).
if [ "$dry_run" -eq 0 ]; then
  for tool in nix nix-build nix-instantiate nix-store nix-env; do
    command -v "$tool" >/dev/null || die "falta $tool en PATH"
  done
  for tool in bash dpkg-deb; do
    [ -x "$prefix/bin/$tool" ] || die "falta $prefix/bin/$tool (prefijo Termux falso)"
  done
  case "$cache_url" in
    http://*|https://*) command -v curl >/dev/null || die "falta curl para --cache-url HTTP" ;;
  esac
fi

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mkdir -p "$out_dir"
out_dir=$(cd "$out_dir" && pwd)
work_dir=$out_dir/work
cache_dir=$out_dir/cache
catalog_dir=$work_dir/catalog
mkdir -p "$work_dir"
done_file=${done_file:-$out_dir/catalog-done.tsv}
failed_file=${failed_file:-$out_dir/catalog-failed.tsv}
state_file=${state_file:-$out_dir/catalog-state-$arch.json}
# Revisión de semántica del conversor (constante en el propio conversor):
# solo invalida el checkpoint cuando cambia la selección/resolución, no ante
# cualquier edición del archivo.
converter_rev=$(python3 "$repo_root/scripts/termux-apt-to-nix.py" --semantics-rev)

join_spaces() {
  local out= item
  for item in "$@"; do
    out+=${out:+ }$item
  done
  printf '%s' "$out"
}

new_paths=()

write_batch_env() {
  {
    printf 'ARCH=%s\n' "$arch"
    printf 'BATCH_SIZE=%s\n' "${#batch_names[@]}"
    printf 'BATCH_PACKAGES=%s\n' "$(join_spaces "${batch_names[@]}")"
    printf 'BATCH_NEW_PATHS=%s\n' "$(join_spaces "${new_paths[@]}")"
    printf 'FAILED_COUNT=%s\n' "$(wc -l < "$work_dir/batch-failed.txt" 2>/dev/null || echo 0)"
    printf 'FAILED_PACKAGES=%s\n' "$(tr '\n' ' ' < "$work_dir/batch-failed.txt" 2>/dev/null || true)"
    printf 'CACHE_URL=%s\n' "$cache_url"
    printf 'PUBLIC_KEY=%s\n' "$(cat "$out_dir/public.key")"
    printf 'GENERATED=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$out_dir/batch.env"
}

echo "== catálogo completo ($arch)"
python3 "$repo_root/scripts/termux-apt-to-nix.py" \
  --index "$index" --arch "$arch" --all --out-dir "$catalog_dir"

# Pendientes según huella (versión, sha256, conversor, store paths de
# dependencias) y estado global; el lote son los primeros --max-packages.
index_sha256=$(sha256sum "$index" | cut -d' ' -f1)
python3 - "$state_file" "$arch" "$prefix/nix/store" "$converter_rev" \
    "$index_sha256" <<'PY'
import json
import sys

path, arch, store_dir, conv, index_sha = sys.argv[1:6]
try:
    state = json.load(open(path))
except (OSError, ValueError):
    state = {}
state.update({"format": 2, "arch": arch, "store_dir": store_dir,
              "converter_rev": conv, "index_sha256": index_sha})
with open(path, "w") as fh:
    json.dump(state, fh, indent=2, sort_keys=True)
    fh.write("\n")
PY
select_args=()
[ "$retry_failed" -eq 0 ] || select_args+=(--retry-failed)
[ "$reset_done" -eq 0 ] || select_args+=(--reset-done)
[ "$strict_legacy" -eq 0 ] || select_args+=(--strict-legacy)
[ "$verify_outputs" -eq 0 ] || select_args+=(--verify-outputs)
if [ ${#package_names[@]} -gt 0 ]; then
  # Selección explícita (canarios): se construyen aunque el checkpoint los
  # marque hechos. No se toca el resto del catálogo.
  missing=$(python3 - "$catalog_dir/packages.json" "${package_names[@]}" <<'PY'
import json
import sys

spec = json.load(open(sys.argv[1]))
print(" ".join(name for name in sys.argv[2:] if name not in spec))
PY
)
  [ -z "$missing" ] || die "paquete(s) no presentes en el catálogo: $missing"
  echo "== selección explícita: ${package_names[*]}"
  batch_names=("${package_names[@]}")
  : > "$work_dir/batch-reasons.tsv"
else
  python3 "$repo_root/scripts/catalog-checkpoint.py" select \
    --packages-json "$catalog_dir/packages.json" \
    --done-file "$done_file" --arch "$arch" --state-file "$state_file" \
    --converter-rev "$converter_rev" \
    --store-dir "$prefix/nix/store" \
    --max-packages "$max_packages" --offset "$offset" \
    --failed-file "$failed_file" \
    --pending-out "$work_dir/pending-names.txt" \
    --batch-out "$work_dir/batch-names.txt" \
    --reasons-out "$work_dir/batch-reasons.tsv" \
    "${select_args[@]}"
  mapfile -t pending_names < "$work_dir/pending-names.txt"
  mapfile -t batch_names < "$work_dir/batch-names.txt"
fi
if [ -s "$work_dir/batch-reasons.tsv" ]; then
  echo "== motivos del lote (primeros 15)"
  head -15 "$work_dir/batch-reasons.tsv"
fi

if [ "$dry_run" -eq 1 ]; then
  echo "== dry-run: lote ($arch)"
  for name in "${batch_names[@]}"; do
    printf 'BATCH_PACKAGE=%s\n' "$name"
  done
  exit 0
fi

# El store lógico es el de Termux; el físico vive en $prefix de este host.
export NIX_STORE_DIR=$prefix/nix/store
export NIX_STATE_DIR=$work_dir/nix-state
export NIX_LOG_DIR=$work_dir/nix-log
export NIX_CONF_DIR=$work_dir/nix-conf
mkdir -p "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"

substituters_url=
if [ -n "$cache_url" ]; then
  case "$cache_url" in
    http://*|https://*|file://*) substituters_url=$cache_url ;;
    *) substituters_url=file://$cache_url ;;
  esac
fi

{
  cat <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
# El prefijo Termux contiene symlinks (/data/data -> /data/user/0 en Android).
allow-symlinked-store = true
# SELinux de Termux deniega link(2).
auto-optimise-store = false
system = $arch-android
# nix-store --realise no acepta --max-jobs como flag en 2.36: va como setting.
max-jobs = $max_jobs
# Descargas de narinfo/NAR acotadas: con el default (25 conexiones) y un lote
# de cientos de derivaciones, el CDN de Pages devuelve respuestas truncadas o
# vacías que Nix interpreta como narinfo corrupto ("StorePath missing") y
# aborta el lote entero aunque --keep-going esté activo. Medido en el run
# 49187493285: construidos 0/300 con un único error de narinfo.
http-connections = 4
max-substitution-jobs = 4
connect-timeout = 10
stalled-download-timeout = 60
filetransfer-retry-attempts = 3
EOF


  if [ -n "$substituters_url" ]; then
    printf 'substituters = %s\n' "$substituters_url"
    printf 'require-sigs = true\n'
    if [ -f "$out_dir/trusted-public-keys.txt" ]; then
      printf 'trusted-public-keys = %s\n' \
        "$(tr '\n' ' ' < "$out_dir/trusted-public-keys.txt")"
    fi
  fi
} > "$NIX_CONF_DIR/nix.conf"

# Inicializa el store lógico antes de tocar claves o derivaciones.
nix-store --init

# Clave de firma: la del secret si existe; si no, efímera de este run.
echo "== clave de firma"
keys_dir=$work_dir/keys
mkdir -p "$keys_dir"
if [ -n "$key_file" ]; then
  secret_key=$key_file
else
  secret_key=$keys_dir/secret.key
  nix key generate-secret --key-name "termux-catalog-$arch" > "$secret_key"
fi
public_key=$out_dir/public.key
nix key convert-secret-to-public < "$secret_key" > "$public_key"

if [ "${#batch_names[@]}" -eq 0 ]; then
  echo "== nada pendiente: el checkpoint está al día"
  write_batch_env
  exit 0
fi

echo "== instanciar lote (${#batch_names[@]})"
# Solo se instancia el lote: instanciar los 3049 pendientes tarda decenas de
# minutos en el runner. -A no vale para nombres con punto (aspnetcore-
# runtime-10.0 se interpretaría como selección anidada), así que se selecciona
# con builtins.getAttr desde una lista literal.
batch_expr='['
for name in "${batch_names[@]}"; do batch_expr+=" \"$name\""; done
batch_expr+=' ]'
nix-instantiate --expr \
  "let c = import $catalog_dir/default.nix; in map (n: c.\${n}) $batch_expr" \
  > "$work_dir/batch-drvs.txt"
mapfile -t batch_drvs < "$work_dir/batch-drvs.txt"
batch_size=${#batch_names[@]}
[ "${#batch_drvs[@]}" -eq "$batch_size" ] \
  || die "nix-instantiate devolvió ${#batch_drvs[@]} drvs para $batch_size paquetes"

# Una salida por derivación; el orden de --outputs preserva el de los drvs.
nix-store -q --outputs "${batch_drvs[@]}" > "$work_dir/batch-expected.txt"
mapfile -t pending_outputs < "$work_dir/batch-expected.txt"
[ "${#pending_outputs[@]}" -eq "$batch_size" ] \
  || die "cada drv debe tener una sola salida (${#pending_outputs[@]} outputs para $batch_size drvs)"

echo "== construir lote ($batch_size paquetes, max-jobs $max_jobs)"
# --keep-going: un paquete roto no debe impedir construir y publicar el resto,
# o el catálogo se quedaría bloqueado para siempre en el primero que falle.
nix-store --realise --keep-going "${batch_drvs[@]}" \
  > "$work_dir/batch-outputs.txt" || true
: > "$work_dir/batch-failed.txt"
: > "$work_dir/batch-realised.tsv"
built_outputs=()
for ((i = 0; i < batch_size; i++)); do
  out=${pending_outputs[$i]}
  if [ -n "$out" ] && [ -e "$out" ] && nix-store --check-validity "$out" 2>/dev/null; then
    built_outputs+=("$out")
    printf '%s\t%s\n' "${batch_names[$i]}" "$out" >> "$work_dir/batch-realised.tsv"
  else
    printf '%s\n' "${batch_names[$i]}" >> "$work_dir/batch-failed.txt"
  fi
done
echo "construidos ${#built_outputs[@]}/$batch_size (fallidos $(wc -l < "$work_dir/batch-failed.txt"))"
# Cierre completo de lo construido: outputs del lote, dependencias y .deb.
if [ ${#built_outputs[@]} -gt 0 ]; then
  nix-store --query --requisites "${built_outputs[@]}" | sort -u \
    > "$work_dir/requisites.txt"
else
  : > "$work_dir/requisites.txt"
fi

# Dependencias realizadas por el cierre (p.ej. un canario build focalizado):
# se registran también en el checkpoint si su termux-meta coincide con la
# versión/sha256 del catálogo actual. Sin esto, un build focalizado dejaba
# dependencias nuevas en la cache pero fuera de catalog.tsv/checkpoint.
if [ ${#built_outputs[@]} -gt 0 ]; then
  python3 - "$catalog_dir/packages.json" "$work_dir/requisites.txt" \
      "$prefix/nix/store" "$work_dir/batch-realised.tsv" <<'PY'
import json
import sys
from pathlib import Path

spec = json.load(open(sys.argv[1]))
requisites = Path(sys.argv[2]).read_text().splitlines()
store = Path(sys.argv[3])
realised = Path(sys.argv[4])
already = set()
if realised.exists():
    for line in realised.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            already.add(parts[0])
extra = []
for path in requisites:
    meta = store / path.rsplit("/", 1)[-1] / "nix-support" / "termux-meta"
    if not meta.is_file():
        continue
    fields = {}
    for line in meta.read_text(errors="replace").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            fields[k] = v
    name = fields.get("pkg", "")
    pkg = spec.get(name)
    if not pkg or name in already:
        continue
    if fields.get("version") != pkg.get("version"):
        continue
    # La huella completa exige el sha256 del .deb: sin él (p.ej. un payload
    # propio con la misma versión) no se marca como hecho.
    if not fields.get("sha256") or fields.get("sha256") != pkg.get("sha256"):
        continue
    extra.append(f"{name}\t{path}")
    already.add(name)
if extra:
    with open(realised, "a") as fh:
        for line in sorted(extra):
            fh.write(line + "\n")
    print(f"checkpoint: +{len(extra)} dependencias del cierre realizadas")
PY
fi

# Los fallidos se anotan para saltarlos en próximos lotes (--retry-failed los
# vuelve a intentar). Sin esto un paquete roto bloquearía el catálogo entero.
if [ -s "$work_dir/batch-failed.txt" ]; then
  while IFS= read -r name; do
    printf '%s\t%s\t%s\n' "$name" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$arch" \
      >> "$failed_file"
  done < "$work_dir/batch-failed.txt"
  sort -u -o "$failed_file" "$failed_file"
fi

echo "== checkpoint"
python3 "$repo_root/scripts/catalog-checkpoint.py" record \
  --packages-json "$catalog_dir/packages.json" \
  --done-file "$done_file" --arch "$arch" \
  --converter-rev "$converter_rev" \
  --realised "$work_dir/batch-realised.tsv"

# Cache remota: solo se firma y publica lo que aún no tiene narinfo allí.
# Para cache local se toma una foto ANTES de copiar nada: si --cache-url es el
# mismo directorio que la cache de salida (reanudación del workflow), consultar
# el directorio en vivo haría que la deduplicación borrase lo recién copiado.
remote_snapshot=
same_cache=0
if [ -n "$cache_url" ]; then
  case "$cache_url" in
    http://*|https://*) ;;
    *)
      remote_dir=${cache_url#file://}
      if [ -d "$remote_dir" ]; then
        # Si la "remota" es la cache de salida del propio run no hay nada
        # remoto: lo acumulado se publica entero y no se deduplica.
        if [ -d "$cache_dir" ] \
            && [ "$(cd "$remote_dir" && pwd -P)" = "$(cd "$cache_dir" && pwd -P)" ]; then
          same_cache=1
          echo "== cache remota = cache de salida: sin deduplicación"
        else
          remote_snapshot=$work_dir/remote-snapshot.txt
          find "$remote_dir" -maxdepth 1 -name '*.narinfo' -printf '%f\n' \
            | sed 's/\.narinfo$//' | sort > "$remote_snapshot"
          echo "== cache remota: $(wc -l < "$remote_snapshot") narinfos al inicio"
        fi
      fi
      ;;
  esac
fi
cache_has() {
  local hash=$1
  [ -n "$cache_url" ] || return 1
  if [ -n "$remote_snapshot" ]; then
    grep -qxF "$hash" "$remote_snapshot"
    return
  fi
  case "$cache_url" in
    http://*|https://*)
      curl -sf -o /dev/null --max-time 15 "$cache_url/$hash.narinfo" ;;
    file://*)
      [ -f "${cache_url#file://}/$hash.narinfo" ] ;;
    *)
      [ -f "$cache_url/$hash.narinfo" ] ;;
  esac
}

echo "== paths nuevos (fuera de la cache remota y del checkpoint)"
# El checkpoint también hace de cache: un path ya registrado (aunque la cache
# remota no esté materializada en el runner) no se re-firma ni se re-publica.
# Los outputs del lote sí se publican siempre (acaban de registrarse).
for out in "${built_outputs[@]}"; do basename "$out" | cut -d- -f1; done \
  | sort -u > "$work_dir/batch-hashes.txt"
awk -F'\t' '{ n=$2; sub(/.*\//, "", n); sub(/-.*/, "", n); print n }' \
  "$done_file" 2>/dev/null | sort -u > "$work_dir/done-hashes.txt"
while IFS= read -r path; do
  [ -n "$path" ] || continue
  hash=$(basename "$path" | cut -d- -f1)
  if ! grep -qxF "$hash" "$work_dir/batch-hashes.txt" \
      && grep -qxF "$hash" "$work_dir/done-hashes.txt"; then
    continue
  fi
  cache_has "$hash" && continue
  new_paths+=("$path")
done < "$work_dir/requisites.txt"

# No se borran los .deb con nix-store --delete: son inputs fetchurl compartidos
# por muchos paquetes y seguirían referenciados por drvs pendientes; forzarlo
# solo haría que el siguiente lote los re-descargue. El store del runner es
# efímero.
if [ "${#new_paths[@]}" -gt 0 ]; then
  echo "== firma y exportación (${#new_paths[@]} paths)"
  nix store sign --key-file "$secret_key" "${new_paths[@]}"
  nix copy --to "file://$cache_dir" "${new_paths[@]}"
else
  echo "== todo está ya en la cache remota; nada que firmar"
fi
# nix copy arrastra el cierre: puede haber copiado paths cuya firma ya estaba
# publicada. Se quitan de la cache local para no re-subirlos en cada lote.
if [ -d "$cache_dir" ] && [ -n "$cache_url" ] && [ "$same_cache" -eq 0 ]; then
  for info in "$cache_dir"/*.narinfo; do
    [ -e "$info" ] || continue
    hash=$(basename "$info" .narinfo)
    cache_has "$hash" || continue
    url=$(sed -n 's/^URL: //p' "$info")
    rm -f "$info"
    [ -z "$url" ] || rm -f "$cache_dir/$url"
  done
fi

# Ningún output del lote puede faltar en la cache: si el dedupe o la copia lo
# borran, el checkpoint diría "hecho" sin nada publicado (pasó en M9b).
for out in "${built_outputs[@]}"; do
  hash=$(basename "$out" | cut -d- -f1)
  # Ya publicado en una cache remota (tar local ya fusionado o cache plana
  # HTTP): no hace falta en la local.
  if [ "$same_cache" -eq 0 ] && [ -n "$remote_snapshot" ] \
      && grep -qxF "$hash" "$remote_snapshot"; then
    continue
  fi
  cache_has "$hash" && continue
  [ -f "$cache_dir/$hash.narinfo" ] \
    || die "output del lote sin narinfo en la cache: $out"
done
if [ ${#new_paths[@]} -gt 0 ]; then
  echo "== verificación de la cache exportada"
  # Solo los paths de este run: se firmaron con la clave actual. Los
  # históricos se firmaron en su run y con clave efímera no se pueden
  # verificar aquí; el archivo acumulado de claves se publica para los
  # consumidores (nix.conf con trusted-public-keys múltiples).
  nix store verify --store "file://$cache_dir" --sigs-needed 1 \
    --trusted-public-keys "$(cat "$public_key")" "${new_paths[@]}"
fi

write_batch_env
touch "$out_dir/trusted-public-keys.txt"
# Una clave por línea, siempre con salto final: el archivo se concatena luego
# con tr '\n' ' ' y sin separador dos claves se fundirían en una inválida.
if ! grep -qxF "$(cat "$public_key")" "$out_dir/trusted-public-keys.txt"; then
  printf '%s\n' "$(cat "$public_key")" >> "$out_dir/trusted-public-keys.txt"
fi

echo
echo "lote listo: $batch_size paquetes, ${#new_paths[@]} paths nuevos"
echo "cache: $cache_dir"
echo "checkpoint: $done_file"
echo "clave pública: $(cat "$public_key")"
