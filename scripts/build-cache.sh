#!/usr/bin/env bash
# Construye una binary cache firmada del catálogo Termux.
#
# Pensado para un host glibc (runner Ubuntu) con Nix 2.36 instalado: adopta el
# store-dir de Termux con NIX_STORE_DIR y usa un prefijo Termux falso para el
# builder ($PREFIX/bin/bash). Nada del payload Termux se ejecuta: los .deb
# solo se desempaquetan, así que sirve igual para aarch64 o x86_64.
#
# Uso:
#   scripts/build-cache.sh --arch x86_64 --index Packages --seed hello \
#       --out-dir build/cache-x86_64
#
# Requisitos:
#   - nix, nix-build, nix-instantiate, nix-store en PATH
#   - python3
#   - $PREFIX/bin con bash, dpkg-deb y coreutils (el workflow los crea)
#
# Salida ($out-dir):
#   cache/          binary cache (nix-cache-info, narinfo firmados, NAR)
#   public.key      clave pública de la cache
#   manifest.json   semillas, hashes, store paths y clave usada
#   work/           catálogo generado y estado local de Nix (no publicar)
#
# Clave: --key-file usa una clave existente; sin él se genera una efímera de
# prueba en work/keys/. Las claves reales nunca entran en el repo.

set -euo pipefail

prefix=/data/data/com.termux/files/usr
arch=
index=
out_dir=
seeds=()
key_file=
make_profile=0
make_catalog=0
extra_paths=()

usage() {
  cat >&2 <<'EOF'
uso: build-cache.sh --arch ARCH --index PACKAGES --seed PAQUETE [--seed ...] --out-dir DIR [opciones]

  --arch ARCH       x86_64 | aarch64 (arquitectura del catálogo Termux)
  --index FILE      índice Packages de Termux (APT)
  --seed PAQUETE    paquete semilla (repetible)
  --out-dir DIR     directorio de salida
  --prefix DIR      prefijo Termux (default /data/data/com.termux/files/usr)
  --key-file FILE   clave secreta ed25519 para firmar (default: efímera)
  --profile         crea un perfil por defecto con las salidas (+ --extra-path)
                    y lo exporta; es el perfil del bootstrap
  --catalog         escribe catalog.tsv (nombre, versión, store path) para pkg
  --extra-path PATH store path adicional dentro del perfil (repetible)
EOF
}

die() { echo "error: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch=${2-}; shift 2 ;;
    --index) index=${2-}; shift 2 ;;
    --seed) seeds+=("${2-}"); shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    --prefix) prefix=${2-}; shift 2 ;;
    --key-file) key_file=${2-}; shift 2 ;;
    --profile) make_profile=1; shift ;;
    --catalog) make_catalog=1; shift ;;
    --extra-path) extra_paths+=("${2-}"); shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "argumento desconocido: $1" ;;
  esac
done

[ -n "$arch" ] || { usage; die "falta --arch"; }
[ -n "$index" ] || { usage; die "falta --index"; }
[ -n "$out_dir" ] || { usage; die "falta --out-dir"; }
[ ${#seeds[@]} -gt 0 ] || { usage; die "falta al menos un --seed"; }
[ -f "$index" ] || die "no existe el índice: $index"
if [ -n "$key_file" ] && [ ! -f "$key_file" ]; then
  die "no existe la clave: $key_file"
fi
for tool in nix nix-build nix-instantiate nix-store nix-env python3; do
  command -v "$tool" >/dev/null || die "falta $tool en PATH"
done
for tool in bash dpkg-deb; do
  [ -x "$prefix/bin/$tool" ] || die "falta $prefix/bin/$tool (prefijo Termux falso)"
done

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mkdir -p "$out_dir"
out_dir=$(cd "$out_dir" && pwd)
work_dir=$out_dir/work
cache_dir=$out_dir/cache
mkdir -p "$work_dir"

# El store lógico es el de Termux; el físico vive en $prefix de este host.
export NIX_STORE_DIR=$prefix/nix/store
export NIX_STATE_DIR=$work_dir/nix-state
export NIX_LOG_DIR=$work_dir/nix-log
export NIX_CONF_DIR=$work_dir/nix-conf
mkdir -p "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
# El prefijo Termux contiene symlinks (/data/data -> /data/user/0 en Android).
allow-symlinked-store = true
# SELinux de Termux deniega link(2).
auto-optimise-store = false
system = $arch-android
EOF

echo "== catálogo ($arch): ${seeds[*]}"
seed_args=()
attr_args=()
for seed in "${seeds[@]}"; do
  seed_args+=(--seed "$seed")
  attr_args+=(-A "$seed")
done
python3 "$repo_root/scripts/termux-apt-to-nix.py" \
  --index "$index" --arch "$arch" "${seed_args[@]}" --out-dir "$work_dir/catalog"

echo "== store paths"
nix-store --init
nix-instantiate "$work_dir/catalog/default.nix" "${attr_args[@]}" > "$work_dir/drvs.txt"
# shellcheck disable=SC2046 # los drv paths no contienen espacios
nix-store --realise $(cat "$work_dir/drvs.txt") > "$work_dir/outputs.txt"
cat "$work_dir/drvs.txt" "$work_dir/outputs.txt"

profile_path=
if [ "$make_profile" -eq 1 ]; then
  echo "== perfil por defecto"
  for p in "${extra_paths[@]}"; do
    [ -e "$p" ] || die "no existe --extra-path: $p"
  done
  profile_root=$work_dir/profile/default
  mkdir -p "$(dirname "$profile_root")"
  # shellcheck disable=SC2046 # los paths no contienen espacios
  nix-env -p "$profile_root" -i $(cat "$work_dir/outputs.txt") "${extra_paths[@]}"
  # El perfil apunta a default-N-link y este al store path. Sin readlink -f:
  # $PREFIX contiene symlinks y Nix rechaza el path resuelto.
  link=$(readlink "$profile_root")
  case "$link" in /*) ;; *) link=$(dirname "$profile_root")/$link ;; esac
  profile_path=$(readlink "$link")
  echo "perfil: $profile_path"
fi

echo "== firma"
keys_dir=$work_dir/keys
mkdir -p "$keys_dir"
if [ -n "$key_file" ]; then
  secret_key=$key_file
else
  secret_key=$keys_dir/secret.key
  nix key generate-secret --key-name "termux-cache-test-$arch" > "$secret_key"
fi
public_key=$out_dir/public.key
nix key convert-secret-to-public < "$secret_key" > "$public_key"

mapfile -t sign_paths < <(
  {
    # shellcheck disable=SC2046
    nix-store --query --requisites $(cat "$work_dir/drvs.txt" "$work_dir/outputs.txt")
    [ -z "$profile_path" ] || printf '%s\n' "$profile_path"
  } | sort -u
)
nix store sign --key-file "$secret_key" "${sign_paths[@]}"

echo "== exportación"
nix copy --to "file://$cache_dir" "${sign_paths[@]}"

echo "== verificación de la cache exportada"
nix store verify --store "file://$cache_dir" --all --sigs-needed 1 \
  --trusted-public-keys "$(cat "$public_key")"

if [ "$make_catalog" -eq 1 ]; then
  echo "== catálogo pkg"
  : > "$work_dir/seed-outputs.tsv"
  for seed in "${seeds[@]}"; do
    drv=$(nix-instantiate "$work_dir/catalog/default.nix" -A "$seed")
    out=$(nix-store -q --outputs "$drv" | head -n1)
    printf '%s\t%s\n' "$seed" "$out" >> "$work_dir/seed-outputs.tsv"
  done
  python3 - "$work_dir/catalog/packages.json" "$work_dir/seed-outputs.tsv" \
      "$out_dir/catalog.tsv" <<'PY'
import json
import sys

spec = json.load(open(sys.argv[1]))
lines = []
with open(sys.argv[2]) as fh:
    for line in fh:
        name, path = line.rstrip("\n").split("\t")
        lines.append(f"{name}\t{spec[name]['version']}\t{path}")
with open(sys.argv[3], "w") as fh:
    fh.write("\n".join(lines) + ("\n" if lines else ""))
PY
fi

{
  [ -z "$profile_path" ] || printf 'PROFILE_PATH=%s\n' "$profile_path"
  printf 'PUBLIC_KEY=%s\n' "$(cat "$public_key")"
  printf 'STORE_DIR=%s\n' "$NIX_STORE_DIR"
  printf 'ARCH=%s\n' "$arch"
  printf 'GENERATED=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$out_dir/bootstrap.env"
# También dentro de la cache: el dispositivo puede pedirlos por HTTP.
cp "$out_dir/bootstrap.env" "$cache_dir/bootstrap.env"
[ "$make_catalog" -eq 0 ] || cp "$out_dir/catalog.tsv" "$cache_dir/catalog.tsv"

echo "== manifest"
export MANIFEST_ARCH=$arch MANIFEST_STORE_DIR=$NIX_STORE_DIR
export MANIFEST_PROFILE_PATH=$profile_path
export MANIFEST_CATALOG=$make_catalog
export MANIFEST_SEEDS="${seeds[*]}"
export MANIFEST_INDEX_SHA256
MANIFEST_INDEX_SHA256=$(sha256sum "$index" | cut -d' ' -f1)
export MANIFEST_PUBLIC_KEY
MANIFEST_PUBLIC_KEY=$(cat "$public_key")
export MANIFEST_NIX_VERSION
MANIFEST_NIX_VERSION=$(nix --version)
python3 - "$out_dir/manifest.json" "$work_dir/drvs.txt" "$work_dir/outputs.txt" <<'PY'
import json
import os
import sys

with open(sys.argv[1], "w") as f:
    json.dump(
        {
            "arch": os.environ["MANIFEST_ARCH"],
            "store_dir": os.environ["MANIFEST_STORE_DIR"],
            "seeds": os.environ["MANIFEST_SEEDS"].split(),
            "index_sha256": os.environ["MANIFEST_INDEX_SHA256"],
            "public_key": os.environ["MANIFEST_PUBLIC_KEY"],
            "nix_version": os.environ["MANIFEST_NIX_VERSION"],
            "profile_path": os.environ["MANIFEST_PROFILE_PATH"],
            "catalog": os.environ["MANIFEST_CATALOG"] == "1",
            "drvs": open(sys.argv[2]).read().split(),
            "outputs": open(sys.argv[3]).read().split(),
        },
        f,
        indent=2,
        sort_keys=True,
    )
    f.write("\n")
PY

echo
echo "cache lista: $cache_dir"
echo "clave pública: $(cat "$public_key")"
echo "en el dispositivo (CACHE = ruta o URL del artefacto):"
echo "  nix copy --from file://CACHE \\"
echo "    --option trusted-public-keys \"$(cat "$public_key")\" \\"
echo "    $(tr '\n' ' ' < "$work_dir/outputs.txt")"
