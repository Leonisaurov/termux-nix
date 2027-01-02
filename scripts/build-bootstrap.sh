#!/usr/bin/env bash
# Genera un bootstrap independiente de Termux con Nix como gestor: un prefijo
# `usr` completo (store con la base de datos, perfil por defecto, árbol
# activado, configuración con substituters y clave pública, catálogo y
# bin/pkg nativo) que se instala con `termux-nix bootstrap prepare/install`.
#
# Se ejecuta en un runner Ubuntu con Nix 2.36 oficial: el store lógico es el de
# Termux y el prefijo se ensambla directamente en su ruta final
# (/data/data/com.termux/files/usr), de modo que todos los enlaces del
# artefacto apuntan al prefijo que tendrá en el dispositivo. Nada del payload
# Termux se ejecuta en el runner.
#
# Variables:
#   ARCH            x86_64 | aarch64
#   PREFIX          prefijo Termux (default /data/data/com.termux/files/usr)
#   WORK            directorio de trabajo
#   OUT             tar.gz de salida
#   CACHE_URL       binary cache HTTP plana publicada
#   PUBLIC_KEY_FILE clave pública de la cache
#   PACKAGES_INDEX  índice Packages de Termux
#   NIX_DEB         .deb del port de Nix
#   LIBBLAKE3_DEB   .deb de libblake3 del overlay
#   SEEDS_FILE      paquetes semilla del perfil (default scripts/system-seeds.txt)
#   MAX_JOBS        builds en paralelo (default 2)
set -euo pipefail

: "${ARCH:?}" "${WORK:?}" "${OUT:?}" "${CACHE_URL:?}" "${PUBLIC_KEY_FILE:?}"
: "${PACKAGES_INDEX:?}" "${NIX_DEB:?}" "${LIBBLAKE3_DEB:?}"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
# URL de la cache que queda escrita en nix.conf y en el manifiesto firmado.
# Por defecto coincide con la usada para ensamblar; en candidatos staging se
# puede ensamblar contra un mirror local (CACHE_URL) y publicar la URL final.
CONFIG_CACHE_URL=${CONFIG_CACHE_URL:-$CACHE_URL}
MAX_JOBS=${MAX_JOBS:-2}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
SEEDS_FILE=${SEEDS_FILE:-$REPO_ROOT/scripts/system-seeds.txt}

die() { echo "bootstrap: $*" >&2; exit 1; }
note() { echo "bootstrap: $*" >&2; }

for tool in nix nix-build nix-instantiate nix-store nix-env dpkg-deb python3; do
  command -v "$tool" >/dev/null || die "falta $tool en PATH"
done
[ -f "$PUBLIC_KEY_FILE" ] || die "falta la clave pública: $PUBLIC_KEY_FILE"
[ -f "$PACKAGES_INDEX" ] || die "falta el índice APT: $PACKAGES_INDEX"
[ -f "$NIX_DEB" ] || die "falta el .deb de Nix: $NIX_DEB"
[ -f "$LIBBLAKE3_DEB" ] || die "falta el .deb de libblake3: $LIBBLAKE3_DEB"

WORK=$(cd "$WORK" 2>/dev/null && pwd || { mkdir -p "$WORK"; cd "$WORK"; pwd; })
OUT_DIR=$(dirname "$OUT"); mkdir -p "$OUT_DIR"
OUT=$(cd "$OUT_DIR" && pwd)/$(basename "$OUT")
public_key=$(cat "$PUBLIC_KEY_FILE")

# El conversor fija el prefijo Termux; el prefijo físico del runner es el mismo
# para que los enlaces del artefacto sean los definitivos.
[ "$PREFIX" = "/data/data/com.termux/files/usr" ] \
  || die "PREFIX debe ser /data/data/com.termux/files/usr (el conversor lo fija)"

rm -rf "$PREFIX"
mkdir -p "$PREFIX" "$WORK"

export NIX_STORE_DIR=$PREFIX/nix/store
export NIX_STATE_DIR=$PREFIX/nix/var/nix
export NIX_LOG_DIR=$PREFIX/nix/var/log/nix
export NIX_CONF_DIR=$WORK/nix-conf
mkdir -p "$NIX_STORE_DIR" "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"

cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = $ARCH-android
max-jobs = $MAX_JOBS
substituters = $CACHE_URL
trusted-public-keys = $public_key
require-sigs = true
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
narinfo-cache-negative-ttl = 0
EOF

# Prefijo Termux falso para el builder de las derivaciones y para los scripts
# de mantenimiento durante el ensamblado (bash, dpkg-deb y coreutils del host).
# Se retira después de activar: solo queda lo que el árbol real reemplazó.
fake_tools=(bash sh dpkg-deb mkdir cp rm find head printf cat sed grep tar xz
             gzip env ls mv chmod touch install dirname basename sort cut
             ln realpath readlink)
mkdir -p "$PREFIX/bin"
: > "$WORK/fake-links.tsv"
for tool in "${fake_tools[@]}"; do
  src=$(type -P "$tool" || true)
  if [ -n "$src" ]; then
    ln -sf "$src" "$PREFIX/bin/$tool"
    printf 'bin/%s\t%s\n' "$tool" "$src" >> "$WORK/fake-links.tsv"
  fi
done

cleanup_fakes() {
  local rel target
  [ -f "$WORK/fake-links.tsv" ] || return 0
  while IFS=$'\t' read -r rel target; do
    # Solo se borra el enlace falso: si la activación lo reemplazó por uno
    # del store, el destino ya no es la herramienta del host.
    if [ -L "$PREFIX/$rel" ] && [ "$(readlink "$PREFIX/$rel")" = "$target" ]; then
      rm -f "$PREFIX/$rel"
    fi
  done < "$WORK/fake-links.tsv"
}
trap cleanup_fakes EXIT

echo "== store"
nix-store --init

# Seed opcional del toolchain inmutable Recipe v4: si se aporta el descriptor
# firmado, se verifica su manifiesto/export/procedencia y se importa en el
# store antes de resolver las semillas. No hay dependencia circular: el
# toolchain se construye con la receta S1 histórica v1 y la confianza inicial
# es la clave de metadatos embarcada.
recipe_v4_seed=${RECIPE_V4_TOOLCHAIN_SEED:-}
recipe_v4_manifest=${RECIPE_V4_TOOLCHAIN_MANIFEST:-}
recipe_v4_export=${RECIPE_V4_TOOLCHAIN_EXPORT:-}
recipe_v4_pubkey=${RECIPE_V4_TOOLCHAIN_PUBKEY:-$REPO_ROOT/keys/catalog-metadata.pub.pem}
if [ -n "$recipe_v4_seed" ] || [ -n "$recipe_v4_manifest" ] \
    || [ -n "$recipe_v4_export" ]; then
  [ -n "$recipe_v4_seed" ] && [ -n "$recipe_v4_manifest" ] \
      && [ -n "$recipe_v4_export" ] \
    || die "RECIPE_V4_TOOLCHAIN_SEED, _MANIFEST y _EXPORT deben indicarse juntos"
  [ -f "$recipe_v4_seed" ] || die "no existe seed: $recipe_v4_seed"
  [ -f "$recipe_v4_manifest" ] || die "no existe manifiesto: $recipe_v4_manifest"
  [ -f "$recipe_v4_export" ] || die "no existe export NAR: $recipe_v4_export"
  [ -f "$recipe_v4_pubkey" ] || die "no existe clave pública: $recipe_v4_pubkey"
  echo "== importar seed autenticado del toolchain Recipe v4"
  python3 "$REPO_ROOT/scripts/recipe-v4-toolchain-seed.py" import \
    --manifest "$recipe_v4_manifest" \
    --export "$recipe_v4_export" \
    --descriptor "$recipe_v4_seed" \
    --store-dir "$PREFIX/nix/store" \
    --pubkey "$recipe_v4_pubkey" --require-signature \
    --nix-store nix-store \
    > "$WORK/recipe-v4-toolchain-seed-import.json" \
    || die "falló la verificación/importación del toolchain Recipe v4"
  note "toolchain Recipe v4 importado: $(python3 -c \
    'import json,sys; d=json.load(open(sys.argv[1])); print(d["toolchainId"], "componentes="+str(d["components"]))' \
    "$WORK/recipe-v4-toolchain-seed-import.json")"
  # Raíces GC: los inputs inmutables del builder (54 outputs + 54 .drv) deben
  # sobrevivir a `nix store gc` / `nix-collect-garbage` tras la instalación.
  python3 - "$recipe_v4_manifest" \
      "$PREFIX/nix/var/nix/gcroots/recipe-v4-toolchain" <<'GCROOTS'
import json, os, sys
manifest = json.load(open(sys.argv[1], encoding="utf-8"))
root_dir = sys.argv[2]
os.makedirs(root_dir, exist_ok=True)
count = 0
for name, comp in sorted((manifest.get("components") or {}).items()):
    for key in ("outPath", "drvPath"):
        target = comp.get(key)
        if not isinstance(target, str) or not target:
            continue
        link = os.path.join(root_dir, f"{name}-{key}")
        tmp = link + ".tmp"
        if os.path.lexists(tmp):
            os.unlink(tmp)
        os.symlink(target, tmp)
        os.replace(tmp, link)
        count += 1
print(count)
GCROOTS
fi

METADATA_PUBKEY_FILE=${METADATA_PUBKEY_FILE:-$REPO_ROOT/keys/catalog-metadata.pub.pem}
[ -f "$METADATA_PUBKEY_FILE" ] || die "falta la clave pública de metadatos: $METADATA_PUBKEY_FILE"

# Verifica un componente contra snapshot.json (sha256+tamaño) si el
# publicador lo sirve; fail-closed ante discrepancia.
snapshot_check_file() { # snapshot.json archivo nombre_componente
  python3 - "$1" "$2" "$3" <<'SNAP'
import hashlib, json, os, sys
snap_path, path, name = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    snap = json.load(open(snap_path))
except Exception as exc:
    sys.exit(f"snapshot.json ilegible: {exc}")
meta = (snap.get("components") or {}).get(name)
if not isinstance(meta, dict):
    sys.exit(f"snapshot sin componente {name}")
if not os.path.isfile(path):
    sys.exit(f"falta {path}")
h = hashlib.sha256()
size = 0
with open(path, "rb") as fh:
    while True:
        b = fh.read(1 << 20)
        if not b:
            break
        h.update(b)
        size += len(b)
if h.hexdigest() != meta.get("sha256"):
    sys.exit(f"sha256 no coincide con snapshot para {name}")
if "size" in meta and int(meta["size"]) != size:
    sys.exit(f"tamaño no coincide con snapshot para {name}")
SNAP
}

echo "== snapshot, flake y catálogo publicados (antes de sembrar el perfil)"
snapshot_verified=0
snapshot_file=$WORK/snapshot.json
if curl -fsSL --retry 3 -o "$snapshot_file" "$CACHE_URL/snapshot.json"; then
  # Si snapshot.json existe, su firma es obligatoria: un .sig ausente o
  # inválido no degrada al modo legacy (fail-closed).
  curl -fsSL --retry 3 -o "$snapshot_file.sig" "$CACHE_URL/snapshot.json.sig" \
    || die "snapshot.json publicado sin firma (.sig)"
  openssl pkeyutl -verify -pubin -inkey "$METADATA_PUBKEY_FILE" \
    -rawin -in "$snapshot_file" -sigfile "$snapshot_file.sig" >/dev/null \
    || die "la firma de snapshot.json no es válida"
  python3 - "$snapshot_file" "$ARCH" <<'SNAP' \
    || die "snapshot.json no corresponde a la arquitectura $ARCH"
import json, sys
snap = json.load(open(sys.argv[1]))
if snap.get("schema") != 1 or snap.get("arch") != sys.argv[2]:
    sys.exit("snapshot arch/schema inesperado")
SNAP
  snapshot_verified=1
  note "snapshot publicado verificado (arch=$ARCH)"
else
  rm -f "$snapshot_file" "$snapshot_file.sig"
  note "AVISO: la cache no publica snapshot.json; bootstrap sin atado de snapshot"
fi

# Flake del catálogo (registro local `termux`): tarball firmado con la clave
# de metadatos. Si existe, su firma y (cuando hay snapshot) su pertenencia al
# snapshot son obligatorias.
flake_registry_line=''
flake_dir=$PREFIX/nix/etc/termux-flake
if curl -fsSL --retry 3 -o "$WORK/termux-flake.tar.gz" \
    "$CACHE_URL/termux-flake.tar.gz"; then
  curl -fsSL --retry 3 -o "$WORK/termux-flake.tar.gz.sig" \
    "$CACHE_URL/termux-flake.tar.gz.sig" \
    || die "termux-flake.tar.gz publicado sin firma (.sig)"
  openssl pkeyutl -verify -pubin -inkey "$METADATA_PUBKEY_FILE" \
    -rawin -in "$WORK/termux-flake.tar.gz" \
    -sigfile "$WORK/termux-flake.tar.gz.sig" >/dev/null \
    || die "la firma de termux-flake.tar.gz no es válida"
  if [ "$snapshot_verified" -eq 1 ]; then
    snapshot_check_file "$snapshot_file" "$WORK/termux-flake.tar.gz" \
      "termux-flake.tar.gz" \
      || die "termux-flake.tar.gz no pertenece al snapshot publicado"
  fi
  rm -rf "$flake_dir"
  mkdir -p "$flake_dir"
  tar -xzf "$WORK/termux-flake.tar.gz" -C "$flake_dir"
  [ -f "$flake_dir/flake.nix" ] \
    || die "termux-flake.tar.gz sin flake.nix"
  python3 - "$PREFIX/nix/etc/flake-registry.json" "$flake_dir" <<'PY'
import json, sys
catalog = sys.argv[2]
json.dump({
    "version": 2,
    "flakes": [
        {"from": {"type": "indirect", "id": fid},
         "to": {"type": "path", "path": catalog}}
        for fid in ("termux", "templates")
    ],
}, open(sys.argv[1], "w"), indent=2)
PY
  flake_registry_line="flake-registry = $PREFIX/nix/etc/flake-registry.json"
  note "flake del catálogo instalado en $flake_dir (registro termux y templates)"
else
  [ "$snapshot_verified" -ne 1 ] \
    || die "snapshot publicado sin termux-flake.tar.gz"
  note "AVISO: la cache no publica termux-flake.tar.gz; bootstrap sin flake local"
fi

# Catálogo completo publicado. En modo snapshot/flake es obligatorio; en modo
# legacy (cache sin snapshot ni flake) puede generarse desde el conversor.
catalog_downloaded=0
if curl -fsSL --retry 3 -o "$WORK/catalog.tsv" "$CACHE_URL/catalog.tsv"; then
  if [ "$snapshot_verified" -eq 1 ]; then
    snapshot_check_file "$snapshot_file" "$WORK/catalog.tsv" "catalog.tsv" \
      || die "catalog.tsv no pertenece al snapshot publicado"
  fi
  if curl -fsSL --retry 3 -o "$WORK/catalog.tsv.sig" \
      "$CACHE_URL/catalog.tsv.sig"; then
    openssl pkeyutl -verify -pubin -inkey "$METADATA_PUBKEY_FILE" \
      -rawin -in "$WORK/catalog.tsv" \
      -sigfile "$WORK/catalog.tsv.sig" >/dev/null \
      || die "la firma de catalog.tsv no es válida"
  else
    rm -f "$WORK/catalog.tsv.sig"
    [ "$snapshot_verified" -ne 1 ] \
      || die "catalog.tsv publicado sin firma (.sig)"
  fi
  catalog_downloaded=1
elif [ "$snapshot_verified" -eq 1 ]; then
  die "snapshot publicado sin catalog.tsv"
fi
if [ -f "$flake_dir/flake.nix" ]; then
  [ "$catalog_downloaded" -eq 1 ] \
    || die "flake publicado sin catalog.tsv: no se puede verificar coherencia"
  bootstrap_mode=flake
else
  bootstrap_mode=legacy
  note "AVISO: sin flake publicado; se usa el flujo legacy de semillas por conversor"
fi

# Atadura Recipe v4 <-> toolchain autenticado. Un catálogo que declara Recipe
# v4 exige el seed firmado, y un seed presente con un catálogo no-v4 es un
# desajuste de generación: ambos casos fallan cerrados.
if [ -f "$flake_dir/catalog.json" ]; then
  recipe_v4_catalog_verdict=$(python3 - "$flake_dir/catalog.json" \
      "$recipe_v4_manifest" "$recipe_v4_seed" <<'PYV4'
import json, sys
catalog = json.load(open(sys.argv[1], encoding="utf-8"))
manifest_path, seed_path = sys.argv[2], sys.argv[3]
packages = catalog.get("packages") or {}
v4 = [a for a, p in packages.items()
      if isinstance(p, dict) and p.get("recipeVersion") == 4]
contract = catalog.get("recipeV4Contract")
has_v4 = bool(v4) or isinstance(contract, dict)
if not has_v4:
    print("no-v4")
    raise SystemExit(0)
if not manifest_path or not seed_path:
    sys.stderr.write(
        "el catálogo requiere Recipe v4 y falta el seed autenticado del "
        "toolchain (RECIPE_V4_TOOLCHAIN_SEED/MANIFEST/EXPORT)\n")
    raise SystemExit(1)
manifest = json.load(open(manifest_path, encoding="utf-8"))
if not isinstance(contract, dict) or not contract:
    sys.stderr.write("catalog.json Recipe v4 sin recipeV4Contract\n")
    raise SystemExit(1)
if contract.get("toolchainId") != manifest.get("toolchainId") \
        or contract.get("toolchainDigest") != manifest.get("toolchainDigest"):
    sys.stderr.write(
        "recipeV4Contract no coincide con el manifiesto del toolchain\n")
    raise SystemExit(1)
for attr in sorted(v4):
    p = packages[attr]
    if p.get("toolchainId") != manifest.get("toolchainId") \
            or p.get("toolchainDigest") != manifest.get("toolchainDigest"):
        sys.stderr.write(
            f"paquete Recipe v4 {attr} no coincide con el toolchain activo\n")
        raise SystemExit(1)
print("v4")
PYV4
  ) || die "catálogo/toolchain Recipe v4 incoherente o sin autenticación"
  if [ "$recipe_v4_catalog_verdict" = v4 ]; then
    [ -n "$recipe_v4_seed" ] && [ -n "$recipe_v4_manifest" ] \
        && [ -n "$recipe_v4_export" ] \
      || die "el catálogo requiere Recipe v4 y falta el seed autenticado del toolchain"
    python3 "$REPO_ROOT/scripts/recipe-v4-toolchain-seed.py" verify \
      --manifest "$recipe_v4_manifest" \
      --export "$recipe_v4_export" \
      --descriptor "$recipe_v4_seed" \
      --pubkey "$recipe_v4_pubkey" --require-signature \
      > "$WORK/recipe-v4-toolchain-seed-verify.json" \
      || die "seed del toolchain Recipe v4 no autenticado"
    note "catálogo Recipe v4 atado al toolchain autenticado"
  elif [ -n "$recipe_v4_seed" ] || [ -n "$recipe_v4_manifest" ] \
      || [ -n "$recipe_v4_export" ]; then
    die "seed Recipe v4 presente pero el catálogo publicado no requiere Recipe v4"
  fi
fi

echo "== catálogo de semillas y coherencia"
if [ -n "${SEEDS:-}" ]; then
  read -r -a seeds <<< "$SEEDS"
else
  mapfile -t seeds < <(grep -vE '^\s*(#|$)' "$SEEDS_FILE")
  # python3 hace falta en el prefijo para el intercambio atómico del rollback
  # en dispositivos sin renameat2 nativo desde otro binario.
  printf '%s\n' "${seeds[@]}" | grep -qxF python || seeds+=(python)
fi
[ ${#seeds[@]} -gt 0 ] || die "sin semillas"
seed_args=()
for seed in "${seeds[@]}"; do seed_args+=(--seed "$seed"); done

if [ "$bootstrap_mode" = flake ]; then
  parity_args=(--flake-dir "$flake_dir" --catalog-tsv "$WORK/catalog.tsv" \
               --arch "$ARCH" --store-dir "$PREFIX/nix/store" \
               --own-name nix --own-name libblake3 --own-name termux-nix)
  for seed in "${seeds[@]}"; do parity_args+=(--seed "$seed"); done
  python3 "$REPO_ROOT/scripts/termux-catalog-parity.py" verify \
    "${parity_args[@]}" \
    --strict-catalog --require-provenance \
    || die "catálogo publicado y flake no son coherentes (fail-closed)"
  resolve_args=(--flake-dir "$flake_dir" --out "$WORK/seed-resolved.tsv")
  for seed in "${seeds[@]}"; do resolve_args+=(--seed "$seed"); done
  python3 "$REPO_ROOT/scripts/termux-catalog-parity.py" resolve-seeds \
    "${resolve_args[@]}" \
    || die "no se pudieron resolver las semillas desde el flake firmado"
  # El Nix de ensamblado resuelve `termux#...` contra el flake extraído.
  printf '%s\n' "$flake_registry_line" >> "$NIX_CONF_DIR/nix.conf"
fi

# Payloads de nuestros .deb como store paths: se activan como cualquier
# paquete y Nix los conoce (sin depender de APT/DPKG). Llevan termux-meta
# (pkg/version/arch) para que el catálogo los trate como paquetes propios
# actualizables (pkg upgrade nix/libblake3); la fila de catalog.tsv la
# publica publish-cache desde own-paths.tsv (ver bootstrap.yml).
add_deb_payload() { # deb pkgname version dir-name
  local deb=$1 pkg=$2 version=$3 name=$4 tmp out
  tmp=$(mktemp -d "$WORK/deb.XXXXXX")
  dpkg-deb -x "$deb" "$tmp/root"
  local payload=$tmp/root$PREFIX
  [ -d "$payload" ] || die "$deb no instala bajo $PREFIX"
  mkdir -p "$tmp/$name"
  cp -a "$payload/." "$tmp/$name/"
  mkdir -p "$tmp/$name/nix-support"
  printf 'pkg=%s\nversion=%s\narch=%s\n' "$pkg" "$version" "$ARCH" \
    > "$tmp/$name/nix-support/termux-meta"
  out=$(nix-store --add-fixed --recursive sha256 "$tmp/$name")
  rm -rf "$tmp"
  printf '%s\n' "$out"
}

# Paquete termux-nix: los scripts del gestor como store path con layout de
# prefijo (nix/bin/..., nix/etc/...), para que se actualicen con `pkg
# upgrade termux-nix` en vez de reinstalar el bootstrap.
add_tools_payload() { # version
  local version=$1 tmp out name
  tmp=$(mktemp -d "$WORK/tools.XXXXXX")
  name="termux-nix-$version"
  # Lista y contenido del payload en una única fuente (scripts/tools-payload.py)
  # compartida con la instalación del candidato en dispositivo.
  python3 "$REPO_ROOT/scripts/tools-payload.py" \
    --repo-root "$REPO_ROOT" --out "$tmp/$name" \
    --version "$version" --arch "$ARCH" \
    || die "falló tools-payload.py"
  out=$(nix-store --add-fixed --recursive sha256 "$tmp/$name")
  rm -rf "$tmp"
  printf '%s\n' "$out"
}

echo "== Nix y libblake3 del overlay en el store"
nix_version=$(dpkg-deb -f "$NIX_DEB" Version)
blake3_version=$(dpkg-deb -f "$LIBBLAKE3_DEB" Version)
nix_store_path=$(add_deb_payload "$NIX_DEB" nix "$nix_version" "nix-2.36.0-termux")
blake3_store_path=$(add_deb_payload "$LIBBLAKE3_DEB" libblake3 "$blake3_version" "libblake3-termux")
# Versión monótona (nº de commits en la historia): un hash corto no
# ordena como versión Debian y `pkg upgrade` no subiría siempre.
tools_version=${TERMUX_NIX_VERSION:-$(git -C "$REPO_ROOT" rev-list --count HEAD 2>/dev/null || echo 0).$(git -C "$REPO_ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo m10)}
tools_store_path=$(add_tools_payload "$tools_version")
note "nix:    $nix_store_path ($nix_version)"
note "blake3: $blake3_store_path ($blake3_version)"
note "termux-nix: $tools_store_path ($tools_version)"
printf 'nix\t%s\t%s\nlibblake3\t%s\t%s\ntermux-nix\t%s\t%s\n' \
  "$nix_version" "$nix_store_path" \
  "$blake3_version" "$blake3_store_path" \
  "$tools_version" "$tools_store_path" > "$WORK/own-paths.tsv"
[ "${OWN_PATHS_OUT:-$WORK/own-paths.tsv}" = "$WORK/own-paths.tsv" ] || cp "$WORK/own-paths.tsv" "$OWN_PATHS_OUT"

PROFILE=$PREFIX/nix/var/nix/profiles/default
mkdir -p "$(dirname "$PROFILE")"
if [ "$bootstrap_mode" = flake ]; then
  echo "== perfil por defecto (elementos canónicos del flake firmado)"
  # El perfil contiene solo las semillas declaradas (no su cierre): el cierre
  # se sustituye al store como dependencias, igual que en el flujo anterior.
  python3 - "$WORK/seed-resolved.tsv" "$WORK/direct-seeds.tsv" "${seeds[@]}" <<'SEEDFILTER'
import sys
resolved_path, out_path = sys.argv[1], sys.argv[2]
seeds = set(sys.argv[3:])
rows = {}
for line in open(resolved_path, encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 6:
        rows[parts[0]] = line.rstrip("\n")
missing = sorted(s for s in seeds if s not in rows)
if missing:
    sys.exit("semillas no resueltas: " + ", ".join(missing))
with open(out_path, "w", encoding="utf-8") as fh:
    for s in sorted(seeds):
        fh.write(rows[s] + "\n")
SEEDFILTER
  : > "$WORK/expected-flake.tsv"
  installables=()
  while IFS=$'\t' read -r apt attr out_path drv_path pub_drv_path ver; do
    [ -n "$attr" ] || continue
    installables+=("termux#$attr")
    printf '%s\t%s\n' "$attr" "$out_path" >> "$WORK/expected-flake.tsv"
  done < "$WORK/direct-seeds.tsv"
  [ ${#installables[@]} -gt 0 ] || die "sin elementos de semillas resueltos"
  # Una sola generación: semillas como elementos de flake (misma identidad
  # que `nix profile add termux#<attr>`) + payloads propios.
  if ! NIX_CONF_DIR="$NIX_CONF_DIR" nix profile add --profile "$PROFILE" \
      --option max-jobs 0 "${installables[@]}" \
      "$nix_store_path" "$blake3_store_path" "$tools_store_path"; then
    die "nix profile add falló al sembrar el perfil"
  fi
  link=$(readlink "$PROFILE")
  case "$link" in /*) ;; *) link=$(dirname "$PROFILE")/$link ;; esac
  generation=$(readlink "$link")
  [ -n "$generation" ] || die "no se pudo determinar la generación del perfil"
  note "generación: $generation"
  python3 - "$generation/manifest.json" "$WORK/expected-flake.tsv" \
      "$nix_store_path" "$blake3_store_path" "$tools_store_path" "$flake_dir" \
      "$ARCH-android" <<'MN'
import json, os, sys
(manifest_path, expected_path, own_nix, own_blake3, own_tools, flake_dir,
 system) = sys.argv[1:8]
try:
    data = json.load(open(manifest_path))
except Exception as exc:
    sys.exit(f"manifest.json ilegible: {exc}")
if data.get("version") != 3 or not isinstance(data.get("elements"), dict):
    sys.exit("manifest.json no es v3")
elements = data["elements"]
expected = {}
for line in open(expected_path):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 2:
        expected[parts[0]] = parts[1]
if len(expected) < 1:
    sys.exit("sin elementos esperados")
# Nix usa como clave el nombre del attr, salvo caracteres como `+` donde
# coloca `flake:termux#packages.<sistema>.<attr>`; se empareja por attrPath.
by_attr = {}
for name, el in elements.items():
    if not isinstance(el, dict):
        continue
    attr_path = str(el.get("attrPath", "") or "")
    if not attr_path:
        continue
    attr = attr_path.rsplit(".", 1)[-1]
    if attr in by_attr:
        sys.exit(f"attr duplicado en perfil: {attr}")
    by_attr[attr] = (name, el)
for attr, out_path in sorted(expected.items()):
    found = by_attr.get(attr)
    if found is None:
        sys.exit(f"elemento de semilla ausente en perfil: {attr}")
    name, el = found
    if not el.get("active", True):
        sys.exit(f"elemento de semilla inactivo en perfil: {attr}")
    paths = el.get("storePaths") or []
    if paths != [out_path]:
        sys.exit(f"storePaths de {attr} difiere del flake: {paths} != {[out_path]}")
    attr_path = str(el.get("attrPath", ""))
    if attr_path != f"packages.{system}.{attr}":
        sys.exit(f"attrPath de {attr} inesperado: {attr_path!r}")
    if el.get("originalUrl") not in ("flake:termux", "termux"):
        sys.exit(f"originalUrl de {attr} inesperado: {el.get('originalUrl')!r}")
    url = str(el.get("url", ""))
    if not url.startswith("path:" + flake_dir):
        sys.exit(f"url de {attr} no apunta al flake local: {url!r}")
extra_attrs = sorted(set(by_attr) - set(expected))
if extra_attrs:
    sys.exit("elementos inesperados en perfil: " + ", ".join(extra_attrs))
expected_own = {
    "nix": own_nix,
    "libblake3-termux": own_blake3,
    "termux-nix": own_tools,
}
own_elems = {}
for name, el in elements.items():
    if not isinstance(el, dict) or el.get("attrPath"):
        continue
    paths = el.get("storePaths") or []
    if len(paths) != 1:
        sys.exit(f"elemento propio con storePaths inesperado: {name}: {paths}")
    if name in own_elems:
        sys.exit(f"elemento propio duplicado: {name}")
    own_elems[name] = paths[0]
if own_elems != expected_own:
    sys.exit(f"elementos propios del perfil inesperados: {own_elems} != {expected_own}")
expected_total = len(expected) + len(expected_own)
if len(elements) != expected_total:
    sys.exit(f"perfil con elementos extra: {len(elements)} != {expected_total}")
print("perfil verificado: %d semillas de flake + %d propios (%d elementos)" % (
    len(expected), len(expected_own), len(elements)))
MN
  manifest_sha=$(sha256sum "$generation/manifest.json" | cut -d' ' -f1)
  [ -n "$manifest_sha" ] || die "no se pudo hashear el manifest del perfil"
else
  python3 "$REPO_ROOT/scripts/termux-apt-to-nix.py" \
    --index "$PACKAGES_INDEX" --arch "$ARCH" "${seed_args[@]}" \
    --out-dir "$WORK/catalog"
  # Solo las semillas realmente resueltas por el conversor (alguna puede no
  # existir o ser virtual en el índice).
  mapfile -t seeds < <(python3 -c 'import json,sys; print("\n".join(sorted(json.load(open(sys.argv[1])))))' "$WORK/catalog/packages.json")
  [ ${#seeds[@]} -gt 0 ] || die "el conversor no resolvió ninguna semilla"
  echo "== derivaciones de semillas legacy (${#seeds[@]})"
  seed_expr='['
  for seed in "${seeds[@]}"; do seed_expr+=" \"$seed\""; done
  seed_expr+=' ]'
  seed_drvs_out=$(nix-instantiate --expr \
    "let c = import $WORK/catalog/default.nix; in map (n: c.\${n}) $seed_expr")
  mapfile -t seed_drvs <<< "$seed_drvs_out"
  [ "${#seed_drvs[@]}" -gt 0 ] || die "sin derivaciones de semillas"
  echo "== realizar cierre desde la cache (solo NAR necesarios)"
  mapfile -t seed_outputs < <(nix-store --realise "${seed_drvs[@]}")
  note "salidas de semillas: ${#seed_outputs[@]}"
  : > "$WORK/seed-outputs.tsv"
  for ((i = 0; i < ${#seeds[@]}; i++)); do
    printf '%s\t%s\n' "${seeds[$i]}" "${seed_outputs[$i]}" >> "$WORK/seed-outputs.tsv"
  done
  echo "== perfil por defecto (legacy nix-env)"
  nix-env -p "$PROFILE" -i "${seed_outputs[@]}" \
    "$nix_store_path" "$blake3_store_path" "$tools_store_path"
  link=$(readlink "$PROFILE")
  case "$link" in /*) ;; *) link=$(dirname "$PROFILE")/$link ;; esac
  generation=$(readlink "$link")
  [ -n "$generation" ] || die "no se pudo determinar la generación del perfil"
  note "generación: $generation"
fi

echo "== scripts de termux-nix"
# Copia directa: la generación del perfil no incorpora el árbol nix/ del
# payload, así que el perfil no puede activarlos. Quedan también como
# paquete propio instalado: tras cada cambio de perfil, `pkg` resincroniza
# estos archivos desde su store path (sync_own_tools).
mkdir -p "$PREFIX/nix/bin"
for src in "$tools_store_path"/nix/bin/*; do
  install -m 755 "$src" "$PREFIX/nix/bin/$(basename "$src")"
done

echo "== activación del cierre en el prefijo"
STATE_DIR=$PREFIX/nix/var/lib/termux-nix
mkdir -p "$STATE_DIR"
TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 bash "$PREFIX/nix/bin/termux-nix-activate" \
  --prefix "$PREFIX" --generation "$generation" \
  --journal "$STATE_DIR/activation.tsv" --on-collision replace \
  --skip-maint \
  --protect "$PREFIX/nix" \
  --protect "$PREFIX/var"
cleanup_fakes

if [ "$bootstrap_mode" = flake ]; then
  # Nix construye el árbol de enlaces del perfil en un store path cuyo NAR
  # incluye los symlinks internos de los paquetes que resuelven. Antes de
  # activar $PREFIX, symlinks absolutos de paquetes Termux (p. ej.
  # bin/bzless -> $PREFIX/bin/less) cuelgan y buildProfile los omite; tras
  # activar el prefijo dejan de colgar. Reconstruir la misma siembra con el
  # prefijo ya activo fija una generación estable cuyo árbol coincide con el
  # que producirá cualquier `nix profile add termux#<semilla>` repetido, sin
  # crear una generación nueva con el mismo manifest. Se activa el delta y se
  # exige que el manifest final sea byte-idéntico al ya verificado.
  # Solo se reañaden los elementos flake (se reconocen como ya añadidos); los
  # propios ya están en el manifest: readd de un store path plano no se
  # reconoce y crearía duplicados `nix-1`, `libblake3-termux-1`, etc.
  echo "== estabilizar perfil tras activar el prefijo"
  stable=0
  for _attempt in 1 2 3; do
    if ! NIX_CONF_DIR="$NIX_CONF_DIR" nix profile add --profile "$PROFILE" \
        --option max-jobs 0 "${installables[@]}"; then
      die "nix profile add falló al estabilizar el perfil"
    fi
    link=$(readlink "$PROFILE")
    case "$link" in /*) ;; *) link=$(dirname "$PROFILE")/$link ;; esac
    new_generation=$(readlink "$link")
    [ -n "$new_generation" ] \
      || die "no se pudo determinar la generación estabilizada del perfil"
    if [ "$new_generation" = "$generation" ]; then
      stable=1
      break
    fi
    TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 bash "$PREFIX/nix/bin/termux-nix-activate" \
      --prefix "$PREFIX" --generation "$new_generation" \
      --journal "$STATE_DIR/activation.tsv" --upgrade-from "$generation" \
      --on-collision replace --skip-maint \
      --protect "$PREFIX/nix" \
      --protect "$PREFIX/var" \
      || die "falló la activación delta de la generación estabilizada"
    generation=$new_generation
  done
  [ "$stable" -eq 1 ] \
    || die "el perfil no se estabilizó tras 3 reconstrucciones"
  final_manifest_sha=$(sha256sum "$generation/manifest.json" | cut -d' ' -f1)
  [ "$final_manifest_sha" = "$manifest_sha" ] \
    || die "la estabilización del perfil cambió el manifest verificado"
  note "generación final: $generation"
fi

write_conf() {
  # Si la activación dejó un enlace (o el directorio entero) del store, se
  # retira antes de escribir: escribir a través del enlace modificaría el
  # store (solo lectura).
  local dir
  dir=$(dirname "$1")
  if ! rm -f "$1" 2>/dev/null; then
    note "no se pudo retirar $1; se reemplaza $dir"
    rm -rf "$dir" 2>/dev/null || true
  fi
  mkdir -p "$dir"
  cat > "$1" <<EOF
# Nix for Termux: bootstrap independiente (termux-nix).
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = ${ARCH}-android
ssl-cert-file = $PREFIX/etc/tls/cert.pem
substituters = $CONFIG_CACHE_URL
trusted-public-keys = $public_key
require-sigs = true
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
narinfo-cache-negative-ttl = 0
# Red conservadora: HTTP/2 y muchas conexiones concurrentes se cuelgan o
# truncan contra los assets grandes de GitHub en Android (medido en AVD y
# telefono fisico). HTTP/1.1 con 2 conexiones es mas lento en redes ideales
# pero completa la descarga del toolchain sin reintentos manuales.
http2 = false
http-connections = 2
${flake_registry_line}
EOF
}
write_conf "$PREFIX/nix/etc/nix.conf"
write_conf "$PREFIX/etc/nix/nix.conf"
install -m 644 "$METADATA_PUBKEY_FILE" \
  "$PREFIX/nix/etc/catalog-metadata.pub.pem"
install -m 644 "$REPO_ROOT/scripts/essential.txt" \
  "$PREFIX/nix/etc/essential.txt"
if [ -n "$recipe_v4_seed" ]; then
  install -m 644 "$recipe_v4_manifest" \
    "$PREFIX/nix/etc/recipe-v4-toolchain.json"
  install -m 644 "$recipe_v4_seed" \
    "$PREFIX/nix/etc/recipe-v4-toolchain-seed.json"
  [ -f "$recipe_v4_manifest.sig" ] && install -m 644 \
    "$recipe_v4_manifest.sig" "$PREFIX/nix/etc/recipe-v4-toolchain.json.sig" || true
  [ -f "$recipe_v4_seed.sig" ] && install -m 644 \
    "$recipe_v4_seed.sig" "$PREFIX/nix/etc/recipe-v4-toolchain-seed.json.sig" || true
fi

# Catálogo pkg del bootstrap: en modo flake es el publicado y ya verificado
# contra el snapshot; en legacy se usa el descargado si existe o se genera
# desde el conversor de semillas.
if [ "$catalog_downloaded" -ne 1 ]; then
  [ "$bootstrap_mode" = legacy ] \
    || die "sin catalog.tsv publicado para el flake"
  note "aviso: no se pudo descargar catalog.tsv; se usa solo el de semillas"
  python3 - "$WORK/catalog/packages.json" "$WORK/seed-outputs.tsv" \
      "$WORK/catalog.tsv" <<'PY'
import json, sys
spec = json.load(open(sys.argv[1]))
out = {}
for line in open(sys.argv[2]):
    name, path = line.rstrip("\n").split("\t")
    out[name] = path
with open(sys.argv[3], "w") as fh:
    for name in sorted(out):
        fh.write(f"{name}\t{spec[name]['version']}\t{out[name]}\n")
PY
fi
cp "$WORK/catalog.tsv" "$PREFIX/nix/etc/catalog.tsv"
[ -s "$PREFIX/nix/etc/catalog.tsv" ] || die "catalog.tsv vacío"
# Filas de paquetes propios (nix/libblake3/termux-nix): sustituyen cualquier
# fila previa con ese nombre en el catálogo descargado.
python3 - "$PREFIX/nix/etc/catalog.tsv" "$WORK/own-paths.tsv" <<'PY'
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

# El perfil de Nix mete su bin/ (con el pkg de APT de termux-tools) delante
# de $PREFIX/bin en el login; sin esto `pkg install` ejecutaba APT.
mkdir -p "$PREFIX/etc/profile.d"
install -m 644 "$REPO_ROOT/scripts/profile-d-zz-termux-nix.sh" \
  "$PREFIX/etc/profile.d/zz-termux-nix.sh"

# bin/pkg nativo: no hay APT en este prefijo.
# termux-tools del cierre instala su propio bin/pkg: se sustituye.
rm -f "$PREFIX/bin/pkg"
cat > "$PREFIX/bin/pkg" <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
# pkg shim del bootstrap termux-nix: despacha al frontend Nix.
PREFIX=/data/data/com.termux/files/usr
TN="$PREFIX/nix/bin/termux-nix"
[ -x "$TN" ] || { echo "pkg: falta $TN" >&2; exit 1; }
exec "$TN" pkg "$@"
EOF
chmod 755 "$PREFIX/bin/pkg"

# En este prefijo no hay APT: el gestor es Nix desde el primer arranque. Sin
# este archivo `termux-nix status` reportaba `apt` (el default de coexistencia)
# y `switch --to nix` se negaba por no haber journal de switch.
printf 'nix\n' > "$STATE_DIR/manager"
# Acceso directo: los scripts viven en nix/bin (fuera de la activación) y la
# documentación invoca `termux-nix` directamente, así que debe estar en PATH.
chmod 755 "$STATE_DIR" 2>/dev/null || true
ln -sfn "$PREFIX/nix/bin/termux-nix" "$PREFIX/bin/termux-nix"

echo "== failsafe y limpieza del journal de ensamblado"
# El failsafe usa herramientas del host (tar, sha256sum): el bin del prefijo es
# payload Termux y no se ejecuta en el runner.
PREFIX="$PREFIX" bash "$PREFIX/nix/bin/termux-nix" failsafe
# El journal de la activación inicial se retira: la próxima operación de pkg
# crea uno nuevo con el inventario completo y ejecuta los scripts de
# mantenimiento en el dispositivo (aquí se omiten con --skip-maint porque el
# payload Termux no se ejecuta en el runner). El failsafe y las generaciones
# del perfil quedan como recuperación.
rm -f "$STATE_DIR/activation.tsv" "$STATE_DIR/activation.current"
rm -rf "$STATE_DIR/activation.backup"

echo "== verificación estructural"
[ -x "$PREFIX/bin/bash" ] || [ -L "$PREFIX/bin/bash" ] || die "falta bin/bash tras activar"
[ -e "$PREFIX/nix/var/nix/db/db.sqlite" ] || die "falta la base de datos del store"
[ -L "$PREFIX/nix/var/nix/profiles/default" ] || [ -e "$PREFIX/nix/var/nix/profiles/default" ] \
  || die "falta el perfil por defecto"
bad_links=$(find "$PREFIX" -type l -lname "$WORK/*" 2>/dev/null | wc -l)
[ "$bad_links" -eq 0 ] || die "$bad_links enlaces apuntan al directorio de trabajo"
for rel in bin/bash bin/sh bin/pkg nix/bin/termux-nix nix/etc/nix.conf \
           nix/etc/catalog.tsv nix/var/nix/db/db.sqlite; do
  [ -e "$PREFIX/$rel" ] || die "bootstrap incompleto: falta $rel"
done

echo "== comprobación de bibliotecas del payload de Nix"
# El binario es Bionic y no se ejecuta en el runner: se validan sus DT_NEEDED
# contra el árbol activado. Evita publicar un bootstrap que no pueda arrancar
# Nix (pasó con liblowdown.so.5 ausente del cierre de semillas).
missing_libs=()
while IFS= read -r -d '' f; do
  [ "$(head -c4 "$f" 2>/dev/null | od -An -tx1 | tr -d ' \n')" = 7f454c46 ] || continue
  while read -r lib; do
    [ -n "$lib" ] || continue
    case "$lib" in
      # Bibliotecas del sistema Android (no viven en el prefijo).
      libc.so|libdl.so|libm.so|liblog.so|libandroid.so|libstdc++.so) continue ;;
    esac
    if [ "${lib#/}" != "$lib" ]; then
      # NEEDED con ruta absoluta (p. ej. libsqlite3.so de Termux).
      [ -e "$lib" ] || missing_libs+=("$lib")
      continue
    fi
    [ -e "$PREFIX/lib/$lib" ] || [ -e "$nix_store_path/lib/$lib" ] \
      || [ -e "$blake3_store_path/lib/$lib" ] || missing_libs+=("$lib")
  done < <(readelf -d "$f" 2>/dev/null | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p')
done < <(find "$nix_store_path" -type f -print0)
if [ ${#missing_libs[@]} -gt 0 ]; then
  printf 'bootstrap: faltan bibliotecas para Nix:\n' >&2
  printf '%s\n' "${missing_libs[@]}" | sort -u >&2
  die "el cierre de semillas no cubre las dependencias de Nix"
fi

# TMPDIR de Termux: la app y termux-exec lo esperan en $PREFIX/tmp.
mkdir -p "$PREFIX/tmp"
chmod 700 "$PREFIX/tmp"

echo "== empaquetado"
tar --hard-dereference -czf "$OUT.tmp" -C "$(dirname "$PREFIX")" "$(basename "$PREFIX")"
mv "$OUT.tmp" "$OUT"
sha=$(sha256sum "$OUT" | cut -d' ' -f1)
printf '%s\n' "$sha" > "$OUT.sha256"
if [ -n "${SOURCE_DATE_EPOCH:-}" ]; then
  created_at=$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y-%m-%dT%H:%M:%SZ)
else
  created_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
fi
release_version=${BOOTSTRAP_RELEASE_VERSION:-}
if [ -z "$release_version" ]; then
  candidate=$(git -C "$REPO_ROOT" describe --tags --match 'v[0-9]*' --always 2>/dev/null || true)
  case "$candidate" in
    v[0-9]*|[0-9]*)
      if printf '%s\n' "$candidate" | grep -Eq '^v?[0-9]+(\.[0-9]+)+([-+][A-Za-z0-9.-]+)?$'; then
        release_version=$candidate
      fi
      ;;
  esac
  [ -n "$release_version" ] || release_version=0.0.0-dev
fi
uncompressed_size=$(gzip -l "$OUT" 2>/dev/null | awk 'NR == 2 { print $2 }')
case "$uncompressed_size" in
  ''|*[!0-9]*) uncompressed_size=0 ;;
esac
if [ "$uncompressed_size" -lt "$(stat -c %s "$OUT")" ] \
    || [ "$uncompressed_size" -ge 4294967295 ]; then
  uncompressed_size=0
fi
python3 - "$OUT" "$sha" "$ARCH" "$generation" "$CONFIG_CACHE_URL" "$public_key" \
  "$WORK/own-paths.tsv" "$created_at" "$release_version" "$uncompressed_size" <<'PY'
import json, os, sys
out, sha, arch, generation, cache, key, own_file = sys.argv[1:8]
created_at, release_version, uncompressed = sys.argv[8:11]
own = []
for line in open(own_file):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 3:
        own.append({"name": parts[0], "version": parts[1], "store_path": parts[2]})
manifest = {
    "schema_version": 1,
    "artifact": os.path.basename(out),
    "sha256": sha,
    "size": os.path.getsize(out),
    "arch": arch,
    "generation": generation,
    "store_dir": "/data/data/com.termux/files/usr/nix/store",
    "substituter": cache,
    "public_key": key,
    "own_packages": own,
    "created_at": created_at,
    "release_version": release_version,
}
if int(uncompressed) > 0:
    manifest["uncompressed_size"] = int(uncompressed)
with open(out + ".json", "w") as fh:
    json.dump(manifest, fh, indent=2, sort_keys=True)
    fh.write("\n")
print(json.dumps(manifest, indent=2, sort_keys=True))
PY
# Firma del manifiesto (la verifica termux-nix-bootstrap prepare --manifest).
if [ -n "${METADATA_KEY_FILE:-}" ]; then
  [ -f "$METADATA_KEY_FILE" ] || die "falta METADATA_KEY_FILE: $METADATA_KEY_FILE"
  bash "$REPO_ROOT/scripts/sign-metadata.sh" "$METADATA_KEY_FILE" "$OUT.json"
  note "manifiesto firmado: $OUT.json.sig"
else
  note "AVISO: sin METADATA_KEY_FILE; el manifiesto queda sin firmar (solo desarrollo)"
fi
echo "bootstrap listo: $OUT"
