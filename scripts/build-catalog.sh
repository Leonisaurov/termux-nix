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
substituter_args=()
remote_inventory=
remote_inventory_sig=
remote_inventory_pubkey=
extra_inventories=()
extra_inventory_pubkey=
prefetch_jobs=0
compression=xz
compression_level=''
parallel_compression=''
recipe_version=1
toolchain_manifest=
metrics_out=
done_file=
failed_file=
state_file=
manifest_dir=
retry_failed=0
retry_permanent=0
reset_done=0
strict_legacy=0
verify_outputs=0
max_packages=100
only_names_file=
max_seconds=0
max_bytes=0
max_jobs=2
offset=0
abi=
dry_run=0
package_names=()

usage() {
  cat >&2 <<'EOF'
uso: build-catalog.sh --arch ARCH --index PACKAGES --out-dir DIR [opciones]

  --arch ARCH        x86_64 | aarch64 (arquitectura del catálogo Termux)
  --index FILE       índice Packages de Termux (APT); omitible con
                     --manifest-dir (construcción piloto por fuente)
  --manifest-dir DIR directorio con packages.json + default.nix ya generados
                     (p. ej. repo-pilot.py manifest): no convierte el índice
                     ni toca el catálogo de main; el lote y su cierre se
                     evalúan con esa receta v1 (mismas identidades)
  --out-dir DIR      directorio de salida (cache, checkpoint y estado)
  --prefix DIR       prefijo Termux (default /data/data/com.termux/files/usr)
  --key-file FILE    clave secreta ed25519 para firmar (default: efímera)
  --cache-url URL    cache ya publicada (http(s)://, file:// o DIR) de la que
                     sustituir dependencias y que define los narinfos existentes
  --substituter URL  substituter adicional (repetible); se combina con
                     --cache-url en nix.conf sin perder la cache remota cuando
                     existe una cache local parcial del run
  --remote-inventory FILE
                     inventario firmado de paths publicados (cache-inventory.py)
                     descargado una vez; sustituye las consultas HTTP por
                     narinfo y permite exportar solo los paths nuevos con
                     nix copy --no-recursive (semilla temporal de narinfos
                     referenciados)
  --remote-inventory-sig FILE --remote-inventory-pubkey FILE
                     si se indican, verifican la firma Ed25519 del inventario
  --extra-inventory FILE
                     inventario firmado adicional (repetible; p. ej. el de
                     termux-main) para fachadas y deduplicación temprana.
                     Requiere FILE.sig junto al inventario y
                     --extra-inventory-pubkey
  --extra-inventory-pubkey FILE
                     clave pública Ed25519 para verificar --extra-inventory
  --prefetch-jobs N  prefetch paralelo de .deb del lote antes de instanciar
                     (0 desactiva; default 0)
  --compression xz|zstd
                     compresión de NAR nuevos al exportar a la cache local
                     (default xz; los NAR históricos no se recomprimen)
  --compression-level N
                     nivel de compresión Nix (0-9; -1 default)
  --parallel-compression true|false
                     parallel-compression de Nix 2.36 para zstd/xz
  --metrics-out FILE escribe métricas estructuradas JSON del lote
  --recipe-version 1|2|3|4
                     receta del conversor (default 1 histórica; 2 mueve en
                     vez de copiar y cambia store paths: solo catálogos nuevos;
                     4 es el piloto privado con builder inmutable)
  --toolchain-manifest FILE
                     manifiesto del toolchain inmutable (obligatorio con
                     --recipe-version 4)
  --only-names-file FILE
                     limitar el lote a estos nombres (p. ej. cierre del plan)
  --done-file FILE   checkpoint TSV (default DIR/catalog-done.tsv); cada
                     entrada guarda versión, sha256 del .deb, revisión del
                     conversor y store paths de dependencias
  --state-file FILE  estado global del checkpoint (default
                     DIR/catalog-state-ARCH.json): store-dir, conversor e índice
  --failed-file FILE paquetes que fallaron (default DIR/catalog-failed.tsv);
                     se saltan en lotes siguientes salvo --retry-failed
  --retry-failed     reintenta fallidos transitorios cuyo backoff venció
  --retry-permanent  con --retry-failed, reintenta también fallos permanentes
  --reset-done       ignora el checkpoint existente (empieza de cero)
  --strict-legacy    marca pendientes las entradas antiguas sin huella (en vez
                     de aceptarlas por versión y rellenarlas al reconstruir)
  --verify-outputs   reconstruye la salida esperada y marca pendientes los
                     paquetes (incluidas entradas legacy) cuyo store path
                     registrado no coincide con el catálogo actual
  --max-packages N   paquetes por lote (default 100)
  --max-seconds N    presupuesto de tiempo por ejecución (0 = sin límite):
                     recorta el lote con la estimación por paquete del estado
  --max-bytes N      presupuesto de almacenamiento/exportación por ejecución
                     (0 = sin límite), misma estimación adaptativa
  --abi NOMBRE       ABI de la fuente (bionic|glibc) para la huella del
                     checkpoint; en --manifest-dir se infiere si falta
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
    --manifest-dir) manifest_dir=${2-}; shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    --prefix) prefix=${2-}; shift 2 ;;
    --key-file) key_file=${2-}; shift 2 ;;
    --cache-url) cache_url=${2-}; shift 2 ;;
    --substituter) substituter_args+=("${2-}"); shift 2 ;;
    --remote-inventory) remote_inventory=${2-}; shift 2 ;;
    --remote-inventory-sig) remote_inventory_sig=${2-}; shift 2 ;;
    --remote-inventory-pubkey) remote_inventory_pubkey=${2-}; shift 2 ;;
    --extra-inventory) extra_inventories+=("${2-}"); shift 2 ;;
    --extra-inventory-pubkey) extra_inventory_pubkey=${2-}; shift 2 ;;
    --prefetch-jobs) prefetch_jobs=${2-}; shift 2 ;;
    --compression) compression=${2-}; shift 2 ;;
    --compression-level) compression_level=${2-}; shift 2 ;;
    --parallel-compression) parallel_compression=${2-}; shift 2 ;;
    --recipe-version) recipe_version=${2-}; shift 2 ;;
    --toolchain-manifest) toolchain_manifest=${2-}; shift 2 ;;
    --only-names-file) only_names_file=${2-}; shift 2 ;;
    --metrics-out) metrics_out=${2-}; shift 2 ;;
    --done-file) done_file=${2-}; shift 2 ;;
    --state-file) state_file=${2-}; shift 2 ;;
    --failed-file) failed_file=${2-}; shift 2 ;;
    --retry-failed) retry_failed=1; shift ;;
    --retry-permanent) retry_permanent=1; shift ;;
    --reset-done) reset_done=1; shift ;;
    --strict-legacy) strict_legacy=1; shift ;;
    --verify-outputs) verify_outputs=1; shift ;;
    --max-packages) max_packages=${2-}; shift 2 ;;
    --max-seconds) max_seconds=${2-}; shift 2 ;;
    --max-bytes) max_bytes=${2-}; shift 2 ;;
    --abi) abi=${2-}; shift 2 ;;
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
[ -n "$out_dir" ] || { usage; die "falta --out-dir"; }
if [ -n "$manifest_dir" ]; then
  [ -d "$manifest_dir" ] || die "no existe --manifest-dir: $manifest_dir"
  [ -f "$manifest_dir/packages.json" ] \
    || die "falta packages.json en --manifest-dir: $manifest_dir"
  [ -f "$manifest_dir/default.nix" ] \
    || die "falta default.nix en --manifest-dir: $manifest_dir"
else
  [ -n "$index" ] || { usage; die "falta --index"; }
  [ -f "$index" ] || die "no existe el índice: $index"
fi
[[ "$max_packages" =~ ^[1-9][0-9]*$ ]] || die "--max-packages debe ser un entero positivo"
[[ "$offset" =~ ^[0-9]+$ ]] || die "--offset debe ser un entero no negativo"
[[ "$max_seconds" =~ ^[0-9]+([.][0-9]+)?$ ]] || die "--max-seconds debe ser un número >= 0"
[[ "$max_bytes" =~ ^[0-9]+$ ]] || die "--max-bytes debe ser un entero >= 0"
[[ "$max_jobs" =~ ^[1-9][0-9]*$ ]] || die "--max-jobs debe ser un entero positivo"
[[ "$prefetch_jobs" =~ ^[0-9]+$ ]] || die "--prefetch-jobs debe ser un entero >= 0"
case "$recipe_version" in 1|2|3|4) ;; *) die "--recipe-version debe ser 1, 2, 3 o 4" ;; esac
if [ "$recipe_version" = 4 ]; then
  [ -n "$toolchain_manifest" ] && [ -f "$toolchain_manifest" ] \
    || die "--recipe-version 4 requiere --toolchain-manifest FILE existente"
elif [ -n "$toolchain_manifest" ]; then
  die "--toolchain-manifest solo se admite con --recipe-version 4"
fi
toolchain_args=()
checkpoint_toolchain_args=()
if [ -n "$toolchain_manifest" ]; then
  toolchain_args=(--toolchain-manifest "$toolchain_manifest")
  checkpoint_toolchain_args=(--toolchain-manifest "$toolchain_manifest")
fi
case "$compression" in xz|zstd) ;; *) die "--compression debe ser xz o zstd" ;; esac
if [ -n "$compression_level" ] && ! [[ "$compression_level" =~ ^-?[0-9]+$ ]]; then
  die "--compression-level debe ser un entero"
fi
if [ -n "$parallel_compression" ]; then
  case "$parallel_compression" in true|false) ;; *) die "--parallel-compression debe ser true o false" ;; esac
fi
if [ -n "$key_file" ] && [ ! -f "$key_file" ]; then
  die "no existe la clave: $key_file"
fi
if [ -n "$remote_inventory_sig" ] || [ -n "$remote_inventory_pubkey" ]; then
  [ -n "$remote_inventory" ] || die "--remote-inventory-sig/--remote-inventory-pubkey requieren --remote-inventory"
  [ -n "$remote_inventory_sig" ] && [ -n "$remote_inventory_pubkey" ] \
    || die "--remote-inventory-sig y --remote-inventory-pubkey van juntos"
fi
if [ -n "$remote_inventory" ] && [ ! -f "$remote_inventory" ]; then
  die "no existe --remote-inventory: $remote_inventory"
fi
if [ ${#extra_inventories[@]} -gt 0 ]; then
  [ -n "$extra_inventory_pubkey" ] \
    || die "--extra-inventory requiere --extra-inventory-pubkey"
  [ -f "$extra_inventory_pubkey" ] \
    || die "no existe --extra-inventory-pubkey: $extra_inventory_pubkey"
  for _einv in "${extra_inventories[@]}"; do
    [ -f "$_einv" ] || die "no existe --extra-inventory: $_einv"
    [ -f "$_einv.sig" ] || die "falta firma del inventario extra: $_einv.sig"
  done
elif [ -n "$extra_inventory_pubkey" ]; then
  die "--extra-inventory-pubkey requiere --extra-inventory"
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

# Inventario remoto: se valida una sola vez y se carga en memoria (hashPart ->
# path) para sustituir cientos/miles de GET narinfo por consultas locales.
declare -A REMOTE_INV=()
inventory_files=()
if [ -n "$remote_inventory" ]; then
  if [ -n "$remote_inventory_sig" ]; then
    python3 "$repo_root/scripts/cache-inventory.py" verify \
      --inventory "$remote_inventory" --sig "$remote_inventory_sig" \
      --pubkey "$remote_inventory_pubkey" --arch "$arch" >/dev/null \
      || die "inventario remoto inválido o firma incorrecta: $remote_inventory"
  else
    python3 "$repo_root/scripts/cache-inventory.py" verify \
      --inventory "$remote_inventory" --arch "$arch" --unsigned >/dev/null \
      || die "inventario remoto inválido (estructura): $remote_inventory"
  fi
  python3 "$repo_root/scripts/cache-inventory.py" paths \
    --inventory "$remote_inventory" --arch "$arch" \
    > "$work_dir/remote-inventory.tsv" \
    || die "no se pudo cargar el inventario remoto"
  inventory_files+=("$remote_inventory")
fi
for _einv in "${extra_inventories[@]}"; do
  python3 "$repo_root/scripts/cache-inventory.py" verify \
    --inventory "$_einv" --sig "$_einv.sig" \
    --pubkey "$extra_inventory_pubkey" --arch "$arch" >/dev/null \
    || die "inventario extra inválido o firma incorrecta: $_einv"
  python3 "$repo_root/scripts/cache-inventory.py" paths \
    --inventory "$_einv" --arch "$arch" \
    >> "$work_dir/remote-inventory.tsv" \
    || die "no se pudo cargar --extra-inventory: $_einv"
  inventory_files+=("$_einv")
done
if [ ${#inventory_files[@]} -gt 0 ]; then
  while IFS=$'\t' read -r h _p; do
    [ -n "$h" ] && REMOTE_INV[$h]=1
  done < "$work_dir/remote-inventory.tsv"
  echo "== inventarios remotos cargados: ${#REMOTE_INV[@]} paths publicados (${#inventory_files[@]} inventarios)"
fi

join_spaces() {
  local out= item
  for item in "$@"; do
    out+=${out:+ }$item
  done
  printf '%s' "$out"
}

new_paths=()
batch_names=()
built_outputs=()
batch_size=0
closure_paths=0
avoided_paths=0
prefetch_metrics_file=
prefetch_isolated_file=
seed_metrics_file=
cleanup_metrics_file=
facade_summary_file=
TOTAL_START_MS=$(date +%s%3N)
PHASES_FILE=$work_dir/metrics-phases.tsv
: > "$PHASES_FILE"
PHASE_T0=$TOTAL_START_MS
now_ms() { date +%s%3N; }
phase_mark() { # nombre
  local now ms
  now=$(now_ms)
  ms=$((now - PHASE_T0))
  printf '%s\t%s\n' "$1" "$ms" >> "$PHASES_FILE"
  PHASE_T0=$now
}

write_metrics() {
  [ -n "$metrics_out" ] || return 0
  local total_ms=$(( $(now_ms) - TOTAL_START_MS ))
  M_ARCH="$arch" \
  M_BATCH_SIZE="${#batch_names[@]}" \
  M_BUILT="${#built_outputs[@]}" \
  M_FAILED="$(( $( [ -f "$work_dir/batch-failed.txt" ] && wc -l < "$work_dir/batch-failed.txt" || echo 0) + $( [ -n "$prefetch_isolated_file" ] && [ -f "$prefetch_isolated_file" ] && wc -l < "$prefetch_isolated_file" || echo 0) ))" \
  M_CLOSURE="$closure_paths" \
  M_NEW="${#new_paths[@]}" \
  M_AVOIDED="$avoided_paths" \
  M_TOTAL_MS="$total_ms" \
  M_COMPRESSION="$compression" \
  M_COMPRESSION_LEVEL="${compression_level:--1}" \
  M_PARALLEL_COMPRESSION="${parallel_compression:-auto}" \
  M_PREFETCH_JOBS="$prefetch_jobs" \
  M_RECIPE_VERSION="$recipe_version" \
  M_ABI="$abi" \
  M_STATE_FILE="$state_file" \
  M_SELECTION_FILE="$work_dir/select-summary.json" \
  M_REMOTE_INVENTORY="$remote_inventory" \
  M_INVENTORY_COUNT="${#inventory_files[@]}" \
  M_EXTRA_INVENTORY_COUNT="${#extra_inventories[@]}" \
  M_CACHE_URL="$cache_url" \
  M_PREFETCH_FILE="$prefetch_metrics_file" \
  M_PREFETCH_ISOLATION_FILE="$work_dir/prefetch-isolation.json" \
  M_SEED_FILE="$seed_metrics_file" \
  M_CLEANUP_FILE="$cleanup_metrics_file" \
  M_FACADE_FILE="$facade_summary_file" \
  python3 - "$metrics_out" "$PHASES_FILE" "$cache_dir" "$arch" <<'PY'
import json, os, sys
from pathlib import Path

out, phases_file, cache_dir, arch = sys.argv[1:5]
env = os.environ

def load_json(path, default=None):
    if not path:
        return default
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default

phases = {}
p = Path(phases_file)
if p.is_file():
    for line in p.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].isdigit():
            phases[parts[0]] = int(parts[1])

def field(text, name):
    for line in text.splitlines():
        if line.startswith(name + ": "):
            return line[len(name) + 2:].strip()
    return ""

narinfos = 0
by_comp = {}
file_bytes = 0
cache_root = Path(cache_dir)
if cache_root.is_dir():
    for info in cache_root.glob("*.narinfo"):
        narinfos += 1
        text = info.read_text(errors="replace")
        comp = field(text, "Compression") or "bzip2"
        row = by_comp.setdefault(comp, {"paths": 0, "file_bytes": 0})
        row["paths"] += 1
        try:
            size = int(field(text, "FileSize") or 0)
        except ValueError:
            size = 0
        row["file_bytes"] += size
        file_bytes += size

inv = env.get("M_REMOTE_INVENTORY", "")
inv_source = None
if inv:
    sibling = Path(inv).with_name(f"inventory-source-{arch}.json")
    if not sibling.is_file():
        sibling = Path(inv).with_name("inventory-source.json")
    inv_source = load_json(str(sibling))

prefetch = load_json(env.get("M_PREFETCH_FILE", ""))
if prefetch:
    prefetch = {k: prefetch.get(k) for k in
                ("jobs", "packages", "ok", "failed", "reused", "seconds",
                 "sum_seconds", "bytes")}
doc = {
    "schema": 1,
    "arch": env.get("M_ARCH", arch),
    "batch_size": int(env.get("M_BATCH_SIZE", "0") or 0),
    "built": int(env.get("M_BUILT", "0") or 0),
    "failed": int(env.get("M_FAILED", "0") or 0),
    "closure_paths": int(env.get("M_CLOSURE", "0") or 0),
    "new_paths": int(env.get("M_NEW", "0") or 0),
    "dedup_avoided_paths": int(env.get("M_AVOIDED", "0") or 0),
    "remote_inventory_used": bool(inv) or int(env.get("M_INVENTORY_COUNT", "0") or 0) > 0,
    "remote_inventory_source": inv_source,
    "inventory_count": int(env.get("M_INVENTORY_COUNT", "0") or 0),
    "extra_inventory_count": int(env.get("M_EXTRA_INVENTORY_COUNT", "0") or 0),
    "cache_narinfos": narinfos,
    "cache_nar_file_bytes": file_bytes,
    "cache_by_compression": by_comp,
    "compression": env.get("M_COMPRESSION", "xz"),
    "compression_level": env.get("M_COMPRESSION_LEVEL", "-1"),
    "parallel_compression": env.get("M_PARALLEL_COMPRESSION", "auto"),
    "prefetch_jobs": int(env.get("M_PREFETCH_JOBS", "0") or 0),
    "recipe_version": int(env.get("M_RECIPE_VERSION", "1") or 1),
    "source": (load_json(env.get("M_STATE_FILE", "")) or {}).get("source", ""),
    "abi": env.get("M_ABI", "") or
           (load_json(env.get("M_STATE_FILE", "")) or {}).get("abi", ""),
    "selection": load_json(env.get("M_SELECTION_FILE", "")),
    "prefetch": prefetch,
    "prefetch_isolation": load_json(env.get("M_PREFETCH_ISOLATION_FILE", "")),
    "seed": load_json(env.get("M_SEED_FILE", "")),
    "cleanup": load_json(env.get("M_CLEANUP_FILE", "")),
    "facade": load_json(env.get("M_FACADE_FILE", "")),
    "phases_ms": phases,
    "total_ms": int(env.get("M_TOTAL_MS", "0") or 0),
    "cache_url": env.get("M_CACHE_URL", ""),
}
target = Path(out)
target.parent.mkdir(parents=True, exist_ok=True)
tmp = target.with_name(target.name + f".tmp.{os.getpid()}")
tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.replace(tmp, target)
PY
}

write_batch_env() {
  {
    printf 'ARCH=%s\n' "$arch"
    printf 'BATCH_SIZE=%s\n' "${#batch_names[@]}"
    printf 'BATCH_PACKAGES=%s\n' "$(join_spaces "${batch_names[@]}")"
    printf 'BATCH_NEW_PATHS=%s\n' "$(join_spaces "${new_paths[@]}")"
    printf 'FAILED_COUNT=%s\n' "$(wc -l < "$work_dir/batch-failed.txt" 2>/dev/null || echo 0)"
    printf 'FAILED_PACKAGES=%s\n' "$(tr '\n' ' ' < "$work_dir/batch-failed.txt" 2>/dev/null || true)"
    if [ -n "$prefetch_isolated_file" ] && [ -s "$prefetch_isolated_file" ]; then
      printf 'ISOLATED_COUNT=%s\n' "$(wc -l < "$prefetch_isolated_file" | tr -d ' ')"
      printf 'ISOLATED_PACKAGES=%s\n' "$(tr '\n' ' ' < "$prefetch_isolated_file")"
    fi
    printf 'CACHE_URL=%s\n' "$cache_url"
    printf 'PUBLIC_KEY=%s\n' "$(cat "$out_dir/public.key")"
    printf 'GENERATED=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$out_dir/batch.env"
}

if [ -n "$manifest_dir" ]; then
  echo "== manifiesto externo ($manifest_dir)"
  mkdir -p "$catalog_dir"
  cp -f "$manifest_dir/packages.json" "$catalog_dir/packages.json"
  cp -f "$manifest_dir/default.nix" "$catalog_dir/default.nix"
  if [ -f "$manifest_dir/recipe-v4-toolchain.json" ]; then
    cp -f "$manifest_dir/recipe-v4-toolchain.json" \
      "$catalog_dir/recipe-v4-toolchain.json"
  fi
  if [ -z "$abi" ]; then
    abi=$(python3 - "$catalog_dir/packages.json" <<'PY'
import json, sys
try:
    spec = json.load(open(sys.argv[1]))
except Exception:
    spec = {}
abis = sorted({str(p.get("abi")) for p in spec.values()
               if isinstance(p, dict) and p.get("abi")})
print(abis[0] if len(abis) == 1 else "")
PY
)
  fi
else
  echo "== catálogo completo ($arch)"
  python3 "$repo_root/scripts/termux-apt-to-nix.py" \
    --index "$index" --arch "$arch" --all --recipe-version "$recipe_version" \
    "${toolchain_args[@]}" --out-dir "$catalog_dir"
fi
phase_mark convert

# Pendientes según huella (versión, sha256, conversor, store paths de
# dependencias) y estado global; el lote son los primeros --max-packages.
if [ -n "$manifest_dir" ]; then
  index_sha256=$(sha256sum "$catalog_dir/packages.json" | cut -d' ' -f1)
else
  index_sha256=$(sha256sum "$index" | cut -d' ' -f1)
fi
python3 - "$state_file" "$arch" "$prefix/nix/store" "$converter_rev" \
    "$index_sha256" "$recipe_version" "$abi" "$manifest_dir" \
    "$catalog_dir/packages.json" "$repo_root/scripts/catalog-checkpoint.py" \
    "$toolchain_manifest" <<'PY'
import importlib.util
import json
import sys

(path, arch, store_dir, conv, index_sha, recipe_version, abi, manifest_dir,
 packages_json_path, checkpoint_script, toolchain_manifest) = sys.argv[1:12]
try:
    spec = importlib.util.spec_from_file_location(
        "catalog_checkpoint", checkpoint_script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    metadata_rev = mod.catalog_metadata_rev(json.load(open(packages_json_path)))
    toolchain_digest = mod.load_toolchain_digest(toolchain_manifest or None)
except Exception:
    metadata_rev = ""
    toolchain_digest = ""
try:
    state = json.load(open(path))
    if not isinstance(state, dict):
        state = {}
except (OSError, ValueError):
    state = {}
state["arch"] = arch
state["store_dir"] = store_dir
state["converter_rev"] = conv
state["recipe_version"] = recipe_version
if toolchain_digest:
    state["toolchain_digest"] = toolchain_digest
else:
    state.pop("toolchain_digest", None)
if metadata_rev:
    state["metadata_rev"] = metadata_rev
else:
    state.pop("metadata_rev", None)
if abi:
    state["abi"] = abi
if manifest_dir:
    # El manifiesto combinado del piloto tiene su propio sha256; el
    # index_sha256 del seed sigue siendo el del índice upstream.
    state["manifest_sha256"] = index_sha
    if not state.get("index_sha256"):
        state["index_sha256"] = index_sha
else:
    state["index_sha256"] = index_sha
# Preservar el formato 3 del checkpoint de piloto (vinculado a fuente/ABI).
state["format"] = 3 if state.get("format") == 3 or manifest_dir else 2
with open(path, "w") as fh:
    json.dump(state, fh, indent=2, sort_keys=True)
    fh.write("\n")
PY
select_args=()
[ "$retry_failed" -eq 0 ] || select_args+=(--retry-failed)
[ "$retry_permanent" -eq 0 ] || select_args+=(--retry-permanent)
[ -z "$only_names_file" ] || select_args+=(--only-names-file "$only_names_file")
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
    --recipe-version "$recipe_version" \
    --abi "$abi" \
    "${checkpoint_toolchain_args[@]}" \
    --max-packages "$max_packages" --offset "$offset" \
    --max-seconds "$max_seconds" --max-bytes "$max_bytes" \
    --failed-file "$failed_file" \
    --pending-out "$work_dir/pending-names.txt" \
    --batch-out "$work_dir/batch-names.txt" \
    --reasons-out "$work_dir/batch-reasons.tsv" \
    --summary-out "$work_dir/select-summary.json" \
    "${select_args[@]}"
  mapfile -t pending_names < "$work_dir/pending-names.txt"
  mapfile -t batch_names < "$work_dir/batch-names.txt"
fi
phase_mark select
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

substituters_list=()
if [ -n "$cache_url" ]; then
  case "$cache_url" in
    http://*|https://*|file://*) substituters_list+=("$cache_url") ;;
    *) substituters_list+=("file://$cache_url") ;;
  esac
fi
for _sub in "${substituter_args[@]}"; do
  [ -n "$_sub" ] || continue
  case "$_sub" in
    http://*|https://*|file://*) substituters_list+=("$_sub") ;;
    *) substituters_list+=("file://$_sub") ;;
  esac
done
substituters_url=$(join_spaces "${substituters_list[@]}")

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
  write_metrics
  exit 0
fi

# Prefetch paralelo de los .deb del lote: evita que builtins.fetchurl los
# descargue secuencialmente durante la evaluación. Solo afecta a rendimiento;
# el nombre y hash fijos del path son los mismos que usa fetchurl.
if [ "$prefetch_jobs" -gt 0 ]; then
  echo "== prefetch de .deb del lote (jobs=$prefetch_jobs)"
  printf '%s\n' "${batch_names[@]}" > "$work_dir/batch-names.txt"
  prefetch_metrics_file=$work_dir/prefetch-metrics.json
  prefetch_failed_file=$work_dir/prefetch-failed.txt
  : > "$prefetch_failed_file"
  prefetch_rc=0
  python3 "$repo_root/scripts/prefetch-debs.py" \
    --packages-json "$catalog_dir/packages.json" --arch "$arch" \
    --batch-file "$work_dir/batch-names.txt" --jobs "$prefetch_jobs" \
    --partial --failed-out "$prefetch_failed_file" \
    --metrics-out "$prefetch_metrics_file" || prefetch_rc=$?
  [ "$prefetch_rc" -eq 0 ] \
    || die "falló el prefetch paralelo de .deb (rc=$prefetch_rc)"
  if [ -s "$prefetch_failed_file" ]; then
    echo "== aislamiento de fallidos de prefetch ($(wc -l < "$prefetch_failed_file" | tr -d ' '))"
    prefetch_isolated_file=$work_dir/prefetch-isolated.txt
    # --prefetch-metrics conserva el error_class real (p. ej. permanent:http-404
    # de prefetch-debs.py); sin él los 404 se registraban como transient:unknown.
    python3 "$repo_root/scripts/isolate-prefetch-failures.py" \
      --packages-json "$catalog_dir/packages.json" \
      --batch-file "$work_dir/batch-names.txt" \
      --failed-names "$prefetch_failed_file" \
      --prefetch-metrics "$prefetch_metrics_file" \
      --out-batch "$work_dir/batch-healthy.txt" \
      --out-isolated "$prefetch_isolated_file" \
      --report "$work_dir/prefetch-isolation.json" \
      || die "no se pudo aislar los fallidos de prefetch"
    if [ -s "$prefetch_isolated_file" ]; then
      python3 - "$work_dir/prefetch-isolation.json" \
          "$work_dir/prefetch-failure-records.json" <<'PY'
import json
import sys
from pathlib import Path

report_path, out_path = sys.argv[1:3]
try:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    report = {}
details = report.get("failure_details") or {}
records = []
for name in report.get("isolated_packages") or []:
    detail = details.get(name) or {}
    record = {
        "name": name,
        "error_class": detail.get("error_class") or "transient:unknown",
        "reason": detail.get("reason") or "prefetch-failed",
    }
    if detail.get("rc") is not None:
        record["rc"] = detail.get("rc")
    records.append(record)
Path(out_path).write_text(
    json.dumps(records, sort_keys=True) + "\n", encoding="utf-8")
PY
      python3 "$repo_root/scripts/failure-policy.py" record \
        --failed-file "$failed_file" --arch "$arch" \
        --records-json "$work_dir/prefetch-failure-records.json" >/dev/null \
        || die "no se pudo registrar la política de fallos de prefetch"
    fi
    mapfile -t batch_names < "$work_dir/batch-healthy.txt"
    printf '%s\n' "${batch_names[@]}" > "$work_dir/batch-names.txt"
    if [ "${#batch_names[@]}" -eq 0 ]; then
      echo "== lote vacío tras aislar fallidos de prefetch: nada que construir"
      phase_mark prefetch
      write_batch_env
      write_metrics
      exit 0
    fi
  fi
  phase_mark prefetch
fi

echo "== instanciar lote (${#batch_names[@]})"
# Expresión híbrida: si hay inventario remoto, las dependencias ya publicadas
# se representan como fachadas perezosas (mismo outPath/hashInput que la
# derivación original) y solo el lote se evalúa con importDeb/fetchurl.
batch_nix_file=$catalog_dir/default.nix
if [ ${#inventory_files[@]} -gt 0 ]; then
  printf '%s\n' "${batch_names[@]}" > "$work_dir/batch-names.txt"
  mkdir -p "$work_dir/batch-nix"
  inventory_args=()
  for _inv in "${inventory_files[@]}"; do
    inventory_args+=(--inventory "$_inv")
  done
  python3 "$repo_root/scripts/gen-batch-nix.py" \
    --packages-json "$catalog_dir/packages.json" --arch "$arch" \
    "${toolchain_args[@]}" \
    "${inventory_args[@]}" --batch-file "$work_dir/batch-names.txt" \
    --out-dir "$work_dir/batch-nix" \
    > "$work_dir/batch-nix-summary.json" \
    || die "no se pudo generar la expresión híbrida del lote"
  cp "$work_dir/batch-nix-summary.json" "$work_dir/facade-summary.json"
  facade_summary_file=$work_dir/facade-summary.json
  batch_nix_file=$work_dir/batch-nix/hybrid.nix
  cat "$facade_summary_file"
fi
# Solo se instancia el lote: instanciar los 3049 pendientes tarda decenas de
# minutos en el runner. -A no vale para nombres con punto (aspnetcore-
# runtime-10.0 se interpretaría como selección anidada), así que se selecciona
# con builtins.getAttr desde una lista literal.
batch_expr='['
for name in "${batch_names[@]}"; do batch_expr+=" \"$name\""; done
batch_expr+=' ]'
nix-instantiate --expr \
  "let c = import $batch_nix_file; in map (n: c.\${n}) $batch_expr" \
  > "$work_dir/batch-drvs.txt"
phase_mark instantiate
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
  > "$work_dir/batch-outputs.txt" 2> "$work_dir/batch-errors.log" || true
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
phase_mark realise
echo "construidos ${#built_outputs[@]}/$batch_size (fallidos $(wc -l < "$work_dir/batch-failed.txt"))"
if [ "$(wc -l < "$work_dir/batch-failed.txt")" -gt 0 ] \
        && [ -s "$work_dir/batch-errors.log" ]; then
  echo "== errores de construcción (cola)"
  tail -n 80 "$work_dir/batch-errors.log"
fi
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
    pkgname = fields.get("pkg", "")
    version = fields.get("version", "")
    sha = fields.get("sha256", "")
    if not pkgname or not sha:
        continue
    # La huella completa exige el sha256 del .deb: sin él (p.ej. un payload
    # propio con la misma versión) no se marca como hecho. Se busca por
    # identidad (pname+versión+sha256) porque una colisión TUR/main puede
    # tener la clave calificada termux-main/<nombre> y no el nombre simple.
    matches = [
        key for key, cand in spec.items()
        if isinstance(cand, dict)
        and cand.get("pname", key) == pkgname
        and cand.get("version") == version
        and cand.get("sha256") == sha
    ]
    if len(matches) != 1:
        if len(matches) > 1:
            print(f"aviso: termux-meta {pkgname} {version} coincide con varias "
                  f"claves {sorted(matches)}; se omite", file=sys.stderr)
        continue
    name = matches[0]
    if name in already:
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
  python3 - "$work_dir/batch-failed.txt" \
      "$work_dir/batch-errors.log" \
      "$work_dir/build-failure-records.json" \
      "$repo_root/scripts/failure-policy.py" <<'PY'
import importlib.util
import json
import sys
from pathlib import Path

failed_path, errors_path, out_path, fp_path = sys.argv[1:5]
names = [l.strip() for l in Path(failed_path).read_text().splitlines() if l.strip()]
errors = ""
try:
    errors = Path(errors_path).read_text(encoding="utf-8", errors="replace")
except OSError:
    pass
detail = " ".join(errors.split())[-300:] or "nix-store --realise falló"
klass = "transient:build-failed"
# Si el lote es de un solo paquete, la salida de error permite clasificar
# permanente (hash mismatch, 404) frente a transitorio; con varios paquetes
# no se atribuye el error a uno concreto y se reintenta con backoff.
if len(names) == 1 and detail:
    spec = importlib.util.spec_from_file_location("failure_policy_build", fp_path)
    if spec is not None and spec.loader is not None:
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        klass, detail = mod.classify_error(errors, 1)
records = [{
    "name": name,
    "error_class": klass,
    "reason": detail,
} for name in names]
Path(out_path).write_text(
    json.dumps(records, sort_keys=True) + "\n", encoding="utf-8")
PY
  python3 "$repo_root/scripts/failure-policy.py" record \
    --failed-file "$failed_file" --arch "$arch" \
    --records-json "$work_dir/build-failure-records.json" >/dev/null \
    || die "no se pudo registrar la política de fallos de build"
fi
# Un paquete que ahora se construyó sale de fallidos (p. ej. tras
# --retry-failed): el archivo publicado no debe conservar entradas obsoletas.
if [ -s "$failed_file" ] && [ -s "$work_dir/batch-realised.tsv" ]; then
  tmp_failed="${failed_file}.tmp.$$"
  awk -F'\t' 'NR==FNR { ok[$1]=1; next } !($1 in ok)' \
    "$work_dir/batch-realised.tsv" "$failed_file" > "$tmp_failed"
  mv "$tmp_failed" "$failed_file"
fi

echo "== checkpoint"
python3 "$repo_root/scripts/catalog-checkpoint.py" record \
  --packages-json "$catalog_dir/packages.json" \
  --done-file "$done_file" --arch "$arch" \
  --converter-rev "$converter_rev" \
  --recipe-version "$recipe_version" \
  --abi "$abi" \
  --realised "$work_dir/batch-realised.tsv"
phase_mark checkpoint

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
  if [ ${#inventory_files[@]} -gt 0 ]; then
    [ -n "${REMOTE_INV[$hash]:-}" ]
    return
  fi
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
closure_paths=$(wc -l < "$work_dir/requisites.txt" 2>/dev/null || echo 0)
while IFS= read -r path; do
  [ -n "$path" ] || continue
  hash=$(basename "$path" | cut -d- -f1)
  if [ ${#inventory_files[@]} -gt 0 ]; then
    # Los inventarios firmados son la autoridad de paths publicados. Cualquier
    # path del cierre no publicado se exporta (aunque el checkpoint lo tenga
    # de un run anterior aún no publicado) para no dejar cierres abiertos.
    cache_has "$hash" && continue
    new_paths+=("$path")
    continue
  fi
  if ! grep -qxF "$hash" "$work_dir/batch-hashes.txt" \
      && grep -qxF "$hash" "$work_dir/done-hashes.txt"; then
    continue
  fi
  cache_has "$hash" && continue
  new_paths+=("$path")
done < "$work_dir/requisites.txt"
avoided_paths=$((closure_paths - ${#new_paths[@]}))
phase_mark new-paths

# No se borran los .deb con nix-store --delete: son inputs fetchurl compartidos
# por muchos paquetes y seguirían referenciados por drvs pendientes; forzarlo
# solo haría que el siguiente lote los re-descargue. El store del runner es
# efímero.
if [ "${#new_paths[@]}" -gt 0 ]; then
  echo "== firma y exportación (${#new_paths[@]} paths)"
  sign_paths=("${new_paths[@]}")
  if [ ${#inventory_files[@]} -gt 0 ]; then
    # Solo paths nuevos: se siembran temporalmente los narinfos publicados
    # (referencias para uploadNarInfo) y nix copy --no-recursive exporta
    # exactamente el conjunto nuevo, sin recomprimir el cierre histórico.
    : > "$work_dir/new-hashes.txt"
    for _p in "${new_paths[@]}"; do
      basename "$_p" | cut -d- -f1 >> "$work_dir/new-hashes.txt"
    done
    # Solo se siembran las referencias directas de los paths nuevos (lo que
    # uploadNarInfo valida en el destino): evita copiar miles de narinfos
    # históricos y hace la limpieza posterior O(paths del lote).
    nix-store --query --references "${new_paths[@]}" 2>/dev/null \
      | while IFS= read -r _rp; do
          [ -n "$_rp" ] && basename "$_rp" | cut -d- -f1
        done | sort -u > "$work_dir/new-ref-hashes.txt" || true
    # --include-hashes siempre (aunque esté vacío): un lote sin referencias
    # publicadas no debe sembrar todo el inventario en la cache temporal.
    seed_parts=()
    for _i in "${!inventory_files[@]}"; do
      _inv=${inventory_files[$_i]}
      _part=$work_dir/seed-metrics-$_i.json
      python3 "$repo_root/scripts/cache-inventory.py" seed-cache \
        --inventory "$_inv" --arch "$arch" \
        --cache-dir "$cache_dir" \
        --exclude-hashes "$work_dir/new-hashes.txt" \
        --include-hashes "$work_dir/new-ref-hashes.txt" \
        > "$_part" \
        || die "no se pudieron sembrar los narinfos publicados de $_inv"
      seed_parts+=("$_part")
    done
    seed_metrics_file=$work_dir/seed-metrics.json
    python3 - "$seed_metrics_file" "${seed_parts[@]}" <<'MERGESEED'
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
parts = [json.loads(Path(p).read_text()) for p in sys.argv[2:]]
doc = {
    "seeded": sum(int(p.get("seeded", 0)) for p in parts),
    "skipped": sum(int(p.get("skipped", 0)) for p in parts),
    "excluded": sum(int(p.get("excluded", 0)) for p in parts),
    "inventories": len(parts),
}
out.write_text(json.dumps(doc, sort_keys=True) + "\n")
MERGESEED
  else
    # Sin inventario remoto no hay --no-recursive: nix copy exporta el cierre
    # completo. Las dependencias construidas localmente en el runner no están
    # en ninguna caché publicada y llegarían sin firma (run 50647996479,
    # root/aarch64: 12 deps de main construidas -> 12 narinfos sin firma).
    # Se firma y verifica el cierre entero que se va a copiar, no solo los
    # outputs del lote, para mantener el invariante fail-closed de la cache
    # publicada (todo narinfo con Sig: termux-catalog).
    mapfile -t sign_paths < "$work_dir/requisites.txt"
  fi
  nix store sign --key-file "$secret_key" "${sign_paths[@]}"
  copy_uri="file://$cache_dir"
  copy_params=()
  if [ "$compression" != xz ] || [ -n "$compression_level" ] \
      || [ -n "$parallel_compression" ]; then
    copy_params+=("compression=$compression")
    [ -z "$compression_level" ] || copy_params+=("compression-level=$compression_level")
    [ -z "$parallel_compression" ] || copy_params+=("parallel-compression=$parallel_compression")
  fi
  if [ ${#copy_params[@]} -gt 0 ]; then
    copy_uri+="?$(IFS='&'; echo "${copy_params[*]}")"
  fi
  if [ ${#inventory_files[@]} -gt 0 ]; then
    copy_rc=0
    nix copy --no-recursive --to "$copy_uri" "${new_paths[@]}" || copy_rc=$?
    cleanup_parts=()
    cleanup_rc=0
    for _i in "${!inventory_files[@]}"; do
      _inv=${inventory_files[$_i]}
      _part=$work_dir/cleanup-metrics-$_i.json
      python3 "$repo_root/scripts/cache-inventory.py" cleanup-cache \
        --inventory "$_inv" --arch "$arch" \
        --cache-dir "$cache_dir" --keep-hashes "$work_dir/new-hashes.txt" \
        > "$_part" || cleanup_rc=$?
      [ "$cleanup_rc" -eq 0 ] || break
      cleanup_parts+=("$_part")
    done
    cleanup_metrics_file=$work_dir/cleanup-metrics.json
    if [ "$cleanup_rc" -eq 0 ]; then
      python3 - "$cleanup_metrics_file" "${cleanup_parts[@]}" <<'MERGECLEAN'
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
parts = [json.loads(Path(p).read_text()) for p in sys.argv[2:]]
doc = {
    "removed_narinfos": sum(int(p.get("removed_narinfos", 0)) for p in parts),
    "removed_nars": sum(int(p.get("removed_nars", 0)) for p in parts),
    "kept": int(parts[-1].get("kept", 0)) if parts else 0,
    "remote": sum(int(p.get("remote", 0)) for p in parts),
    "inventories": len(parts),
}
out.write_text(json.dumps(doc, sort_keys=True) + "\n")
MERGECLEAN
    fi
    [ "$copy_rc" -eq 0 ] || die "nix copy --no-recursive falló (rc=$copy_rc)"
    # Fail-closed: si quedaran narinfos sembrados de paths ya publicados se
    # empaquetarían de nuevo en el tar del lote; no se publica esa cache.
    [ "$cleanup_rc" -eq 0 ] \
      || die "no se pudo limpiar la cache temporal de narinfos sembrados (rc=$cleanup_rc)"
  else
    nix copy --to "$copy_uri" "${new_paths[@]}"
  fi
else
  echo "== todo está ya en la cache remota; nada que firmar"
fi
# nix copy arrastra el cierre: puede haber copiado paths cuya firma ya estaba
# publicada. Se quitan de la cache local para no re-subirlos en cada lote.
# Con inventario remoto la limpieza se hizo arriba sobre los narinfos
# sembrados y los duplicados preexistentes.
if [ ${#inventory_files[@]} -eq 0 ] && [ -d "$cache_dir" ] \
    && [ -n "$cache_url" ] && [ "$same_cache" -eq 0 ]; then
  for info in "$cache_dir"/*.narinfo; do
    [ -e "$info" ] || continue
    hash=$(basename "$info" .narinfo)
    cache_has "$hash" || continue
    url=$(sed -n 's/^URL: //p' "$info")
    rm -f "$info"
    [ -z "$url" ] || rm -f "$cache_dir/$url"
  done
fi
phase_mark sign-export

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
    --trusted-public-keys "$(cat "$public_key")" "${sign_paths[@]}"
fi
phase_mark verify

write_batch_env
write_metrics
# Estimaciones adaptativas para el presupuesto del próximo lote: tiempo de
# realización y bytes exportados por paquete construido (medidos en este run).
python3 - "$state_file" "$PHASES_FILE" "$cache_dir" "${#built_outputs[@]}" \
    "${#batch_names[@]}" "$(wc -l < "$work_dir/batch-failed.txt" 2>/dev/null || echo 0)" <<'PY'
import json, os, sys
from pathlib import Path

state_file, phases_file, cache_dir, built, batch_size, failed = sys.argv[1:7]
built_n = int(built)
try:
    state = json.load(open(state_file))
    if not isinstance(state, dict):
        state = {}
except (OSError, ValueError):
    state = {}
if not state:
    raise SystemExit(0)
phases = {}
if Path(phases_file).is_file():
    for line in Path(phases_file).read_text().splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].isdigit():
            phases[parts[0]] = int(parts[1])
realise_ms = phases.get("realise", 0) + phases.get("sign-export", 0)
export_bytes = 0
root = Path(cache_dir)
if root.is_dir():
    for p in root.rglob("*"):
        try:
            if p.is_file():
                export_bytes += p.stat().st_size
        except OSError:
            pass
if built_n > 0 and realise_ms > 0:
    state["est_seconds_per_package"] = round(
        max(realise_ms / 1000.0 / built_n, 0.1), 2)
    state["est_bytes_per_package"] = max(int(export_bytes / built_n), 1)
state["last_run"] = {
    "built": built_n,
    "batch_size": int(batch_size),
    "failed": int(failed or 0),
    "realise_ms": realise_ms,
    "export_bytes": export_bytes,
}
tmp = state_file + f".tmp.{os.getpid()}"
with open(tmp, "w") as fh:
    json.dump(state, fh, indent=2, sort_keys=True)
    fh.write("\n")
os.replace(tmp, state_file)
PY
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
