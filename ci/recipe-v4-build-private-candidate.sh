#!/usr/bin/env bash
# Construye un candidato privado Recipe v4 coherente (sin publicar nada):
#   1. toolchain S1 v1 fijado por manifiesto;
#   2. catálogo privado completo firmado + snapshot + candidate-info schema 2;
#   3. cache binaria privada firmada con derivaciones v4 REALES construidas en
#      Termux Runtime (Android/Bionic);
#   4. bootstrap privado con Nix revisión 6, scripts actuales, seed autenticado
#      del toolchain, catálogo/flake/snapshot v4 firmados y perfil sembrado.
set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
arch=
nix_deb=
blake3_deb=
index=
metadata_key=
cache_key=
cache_pubkey=
termux_runtime=
public_bootstrap=
public_bootstrap_sha=
out_dir=
work_dir=
runtime_backend=fast
# Semillas del perfil = conjunto de referencia del bootstrap (system-seeds.txt,
# que cubre las bibliotecas del payload de Nix) + paquetes representativos de
# Python/compilados. vim/neovim se instalan luego por pkg (wrappers de
# reparación), sl solo se cachea para prueba de sustitución, y figlet solo
# aporta su .deb a la cache para construir su derivación v4 en runtime.
_system_seeds=$(grep -vE '^[[:space:]]*(#|$)' "$repo_root/scripts/system-seeds.txt" | tr '\n' ' ')
profile_seeds="${_system_seeds} python-pip python-yt-dlp python-ensurepip-wheels python-msgpack git ripgrep hello"
cache_seeds="${profile_seeds} vim neovim sl fortune"
build_only_debs="figlet"
source_commit=
source_ref=
generated=

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch=${2-}; shift 2 ;;
    --nix-deb) nix_deb=${2-}; shift 2 ;;
    --libblake3-deb) blake3_deb=${2-}; shift 2 ;;
    --index) index=${2-}; shift 2 ;;
    --metadata-key) metadata_key=${2-}; shift 2 ;;
    --cache-key) cache_key=${2-}; shift 2 ;;
    --cache-pubkey) cache_pubkey=${2-}; shift 2 ;;
    --termux-runtime) termux_runtime=${2-}; shift 2 ;;
    --public-bootstrap) public_bootstrap=${2-}; shift 2 ;;
    --public-bootstrap-sha256) public_bootstrap_sha=${2-}; shift 2 ;;
    --runtime-backend) runtime_backend=${2-}; shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    --work-dir) work_dir=${2-}; shift 2 ;;
    --cache-seeds) cache_seeds=${2-}; shift 2 ;;
    --profile-seeds) profile_seeds=${2-}; shift 2 ;;
    --build-only-debs) build_only_debs=${2-}; shift 2 ;;
    --source-commit) source_commit=${2-}; shift 2 ;;
    --source-ref) source_ref=${2-}; shift 2 ;;
    --generated) generated=${2-}; shift 2 ;;
    *) echo "argumento desconocido: $1" >&2; exit 2 ;;
  esac
done

die() { echo "private-candidate: $*" >&2; exit 1; }
note() { echo "private-candidate: $*" >&2; }

case "$arch" in x86_64|aarch64) ;; *) die "falta/arquitectura inválida: ${arch:-}" ;; esac
for f_desc in "nix_deb:$nix_deb" "blake3_deb:$blake3_deb" \
              "index:$index" "metadata_key:$metadata_key" \
              "cache_key:$cache_key" "cache_pubkey:$cache_pubkey" \
              "termux_runtime:$termux_runtime" \
              "public_bootstrap:$public_bootstrap"; do
  name=${f_desc%%:*}; path=${f_desc#*:}
  [ -n "$path" ] && [ -e "$path" ] || die "falta --${name//_/-}: ${path:-}"
done
[ -n "$out_dir" ] || die "falta --out-dir"
[ -n "$work_dir" ] || die "falta --work-dir"
[ -n "$public_bootstrap_sha" ] || die "falta --public-bootstrap-sha256"
generated=${generated:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}
system="${arch}-android"
prefix=/data/data/com.termux/files/usr
export PREFIX="$prefix"
mkdir -p "$out_dir" "$work_dir"
out_dir=$(cd "$out_dir" && pwd)
work_dir=$(cd "$work_dir" && pwd)

# ---------------------------------------------------------------------------
# 1. Prefijo lógico y herramientas de host + Nix store local.
# ---------------------------------------------------------------------------
if [ ! -d /data/data ]; then
  sudo -n mkdir -p /data/data 2>/dev/null || mkdir -p /data/data
fi
sudo -n chown -R "$(id -u):$(id -g)" /data/data 2>/dev/null || true
rm -rf "$prefix"
mkdir -p "$prefix/bin"
for tool in bash sh dpkg-deb mkdir cp rm find head printf cat sed grep tar xz \
            gzip env ls mv chmod touch install dirname basename sort cut ln \
            realpath readlink readelf patchelf; do
  src=$(type -P "$tool" || true)
  [ -n "$src" ] && ln -sfn "$src" "$prefix/bin/$tool"
done
[ -x "$prefix/bin/dpkg-deb" ] || die "falta dpkg-deb en el host"

tc_work="$work_dir/toolchain-$arch"
mkdir -p "$tc_work/nix-state" "$tc_work/nix-log" "$tc_work/nix-conf"
export NIX_STORE_DIR="$prefix/nix/store"
export NIX_STATE_DIR="$tc_work/nix-state"
export NIX_LOG_DIR="$tc_work/nix-log"
export NIX_CONF_DIR="$tc_work/nix-conf"
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = $system
max-jobs = 4
substituters =
require-sigs = true
EOF
mkdir -p "$NIX_STORE_DIR"
nix-store --init

echo "== [$arch] construir toolchain S1 v1"
python3 "$repo_root/scripts/recipe-v4-toolchain.py" write-toolchain-packages \
  --manifest "$repo_root/toolchains/recipe-v4/$arch.json" \
  --out-dir "$tc_work/toolchain-build"
python3 "$repo_root/scripts/recipe-v4-toolchain-build.py" \
  --manifest "$repo_root/toolchains/recipe-v4/$arch.json" \
  --default-nix "$tc_work/toolchain-build/default.nix" \
  --out-dir "$tc_work" \
  | tee "$out_dir/toolchain-build.log"

# ---------------------------------------------------------------------------
# 2. Catálogo privado completo firmado (incluye snapshot y candidate-info).
# ---------------------------------------------------------------------------
catalog_out="$out_dir/catalog-$arch"
echo "== [$arch] generar catálogo privado Recipe v4 completo firmado"
bash "$repo_root/ci/recipe-v4-full-catalog.sh" \
  --arch "$arch" \
  --index "$index" \
  --manifest "$repo_root/toolchains/recipe-v4/$arch.json" \
  --toolchain-export "$tc_work/toolchain-export.nar" \
  --key-file "$metadata_key" \
  --pubkey "$repo_root/keys/catalog-metadata.pub.pem" \
  --generated "$generated" \
  ${source_commit:+--source-commit "$source_commit"} \
  ${source_ref:+--source-ref "$source_ref"} \
  --out-dir "$catalog_out" \
  > "$out_dir/full-catalog.log" 2>&1 \
  || { tail -n 100 "$out_dir/full-catalog.log" >&2; die "falló catálogo privado v4"; }

# ----------------------------------------------------------------------
# 2b. Fixture v1 congelada (perfil pre-v4 canónico para migración real).
# ---------------------------------------------------------------------------
v1_out="$out_dir/v1-fixture-$arch"
rm -rf "$v1_out"
mkdir -p "$v1_out"
echo "== [$arch] preparar fixture v1 pre-v4"
python3 "$repo_root/scripts/termux-apt-to-nix.py" \
  --index "$index" \
  --arch "$arch" --seed fortune \
  --recipe-version 1 --out-dir "$v1_out/convert" \
  > "$v1_out/convert.stdout"
mapfile -t v1_attrs < <(python3 -c \
  'import json,sys; sys.stdout.write(chr(10).join(sorted(json.load(open(sys.argv[1])))) + chr(10))' \
  "$v1_out/convert/packages.json")
v1_drvs=()
for attr in "${v1_attrs[@]}"; do
  drv=$(nix-instantiate "$v1_out/convert/default.nix" -A "$attr" \
    | tail -n 1)
  [ -n "$drv" ] || die "sin drv v1 para $attr"
  v1_drvs+=("$drv")
done
nix-store --realise "${v1_drvs[@]}" > "$v1_out/v1-outputs.txt" \
  || die "falló la construcción de la fixture v1"
python3 "$repo_root/scripts/gen-flake.py" \
  --packages-json "$v1_out/convert/packages.json" \
  --arch "$arch" --out-dir "$v1_out/flake" \
  --generated "$generated" --converter-rev apt-semantics-3 \
  --recipe-version 1 \
  > "$v1_out/gen-flake.stdout"
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
  -czf "$v1_out/termux-flake-v1.tar.gz" -C "$v1_out/flake" .
mapfile -t v1_outputs < "$v1_out/v1-outputs.txt"
mapfile -t v1_export_paths < <(
  nix-store --query --requisites "${v1_drvs[@]}" "${v1_outputs[@]}" | sort -u)
nix-store --export "${v1_export_paths[@]}" > "$v1_out/v1-export.nar"
printf '%s\n' "${v1_attrs[@]}" > "$v1_out/packages.txt"

# ---------------------------------------------------------------------------
# 3. Construir cache privada firmada dentro de Termux Runtime.
# ---------------------------------------------------------------------------
echo "== [$arch] preparar Termux Runtime para construir la cache"
trvm="$termux_runtime/termux"
[ -x "$trvm" ] || die "no existe $trvm"
env_name="rv4-cache-$arch"
bash "$trvm" setup --arch "$arch"
bash "$trvm" env create "$env_name" --arch "$arch"
rootfs="$HOME/.termux-runtime/envs/$arch/$env_name/rootfs"
python3 "$termux_runtime/scripts/prepare-nix-rootfs.py" \
  --base-rootfs "$HOME/.termux-runtime/rootfs" \
  --bootstrap "$public_bootstrap" \
  --out "$rootfs" \
  --sha256 "$public_bootstrap_sha" \
  --termux-nix-repo "$repo_root" >/dev/null
mkdir -p "$rootfs/data/com.termux/files/usr/bin"
rm -f "$rootfs/data/com.termux/files/usr/bin/getprop"
printf '#!/system/bin/sh\nexit 0\n' \
  > "$rootfs/data/com.termux/files/usr/bin/getprop"
chmod 755 "$rootfs/data/com.termux/files/usr/bin/getprop"
mkdir -p "$rootfs/dev"
if [ ! -e "$rootfs/dev/ptmx" ] && [ ! -L "$rootfs/dev/ptmx" ]; then
  sudo mknod "$rootfs/dev/ptmx" c 5 2 || true
  sudo chmod 666 "$rootfs/dev/ptmx" || true
fi
inp="$rootfs/data/com.termux/files/home/rv4-private-input"
rm -rf "$inp"
mkdir -p "$inp/convert" "$inp/keys" "$inp/scripts"
cp -a "$catalog_out/flake" "$inp/flake"
cp -a "$catalog_out/convert/packages.json" "$inp/convert/packages.json"
cp -a "$catalog_out/recipe-v4-toolchain.json" "$inp/"
cp -a "$catalog_out/recipe-v4-toolchain.json.sig" "$inp/"
cp -a "$catalog_out/toolchain-export.nar" "$inp/"
cp -a "$catalog_out/recipe-v4-toolchain-seed.json" "$inp/"
cp -a "$catalog_out/recipe-v4-toolchain-seed.json.sig" "$inp/"
cp -a "$repo_root/keys/catalog-metadata.pub.pem" "$inp/keys/"
cp -a "$cache_key" "$inp/cache-secret.key"
cp -a "$cache_pubkey" "$inp/cache-public.key"
for f in recipe-v4-toolchain-seed.py termux-recipe-v4.py \
         prefetch-debs.py gen-flake.py failure-policy.py; do
  cp -a "$repo_root/scripts/$f" "$inp/scripts/$f"
done
cp -a "$repo_root/ci/recipe-v4-build-private-cache.sh" \
  "$rootfs/data/com.termux/files/home/rv4-build-private-cache.sh"
chmod 755 "$rootfs/data/com.termux/files/home/rv4-build-private-cache.sh"

case "$runtime_backend" in
  fast)
    runtime_args=(--env "$env_name" --profile android --fidelity fast)
    ;;
  proot)
    runtime_args=(--env "$env_name" --backend proot)
    ;;
  *) die "runtime-backend inválido: $runtime_backend" ;;
esac
echo "== [$arch] construir derivaciones v4 y cache privada en Termux Runtime ($runtime_backend)"
set +e
timeout 3600 bash "$trvm" run "${runtime_args[@]}" -- \
  env INPUT_DIR=/data/data/com.termux/files/home/rv4-private-input \
      OUT_DIR=/data/data/com.termux/files/home/rv4-private-cache-out \
      CACHE_SEEDS="$cache_seeds" \
      BUILD_ONLY_DEBS="$build_only_debs" \
      bash /data/data/com.termux/files/home/rv4-build-private-cache.sh \
  > "$out_dir/cache-build-$arch.log" 2>&1
cache_rc=$?
set -e
if [ "$cache_rc" -ne 0 ]; then
  tail -n 120 "$out_dir/cache-build-$arch.log" >&2
  die "falló la construcción de la cache privada (rc=$cache_rc)"
fi
tail -n 40 "$out_dir/cache-build-$arch.log"
rm -rf "$out_dir/private-cache-$arch"
cp -a "$rootfs/data/com.termux/files/home/rv4-private-cache-out" \
  "$out_dir/private-cache-$arch"
[ -f "$out_dir/private-cache-$arch/build-report.json" ] \
  || die "cache privada sin build-report.json"

# ---------------------------------------------------------------------------
# 4. Servir cache + catálogo y construir el bootstrap privado.
# ---------------------------------------------------------------------------
echo "== [$arch] preparar servidor local de bootstrap"
stage="$work_dir/stage-cache-$arch"
rm -rf "$stage"
mkdir -p "$stage"
cp -a "$out_dir/private-cache-$arch/binary-cache/." "$stage/"
for f in catalog.tsv catalog.tsv.sig termux-flake.tar.gz termux-flake.tar.gz.sig \
         snapshot.json snapshot.json.sig; do
  cp -a "$catalog_out/$f" "$stage/$f"
done
port=18080
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$stage" \
  > "$out_dir/bootstrap-cache-server.log" 2>&1 &
server_pid=$!
cleanup_server() {
  kill "$server_pid" 2>/dev/null || true
}
trap cleanup_server EXIT
ready=0
for _i in $(seq 1 100); do
  if curl -fsS "http://127.0.0.1:$port/nix-cache-info" >/dev/null 2>&1; then
    ready=1; break
  fi
  sleep 0.1
done
[ "$ready" -eq 1 ] || die "servidor local de cache no respondió"

echo "== [$arch] construir bootstrap privado con build-bootstrap.sh"
# El store de la fase de catálogo/fixture tiene directorios de solo lectura;
# build-bootstrap comienza recreando $PREFIX desde cero.
chmod -R u+w "$prefix" 2>/dev/null || true
rm -rf "$prefix" 2>/dev/null || true
boot_out="$out_dir/bootstrap-$arch.tar.gz"
boot_work="$work_dir/bootstrap-work-$arch"
rm -rf "$boot_work"
set +e
(
  env ARCH="$arch" \
    PREFIX="$prefix" \
    WORK="$boot_work" \
    OUT="$boot_out" \
    CACHE_URL="http://127.0.0.1:$port" \
    CONFIG_CACHE_URL="http://127.0.0.1:18080" \
    PUBLIC_KEY_FILE="$cache_pubkey" \
    METADATA_PUBKEY_FILE="$repo_root/keys/catalog-metadata.pub.pem" \
    METADATA_KEY_FILE="$metadata_key" \
    PACKAGES_INDEX="$index" \
    NIX_DEB="$nix_deb" \
    LIBBLAKE3_DEB="$blake3_deb" \
    SEEDS="$profile_seeds" \
    RECIPE_V4_TOOLCHAIN_SEED="$catalog_out/recipe-v4-toolchain-seed.json" \
    RECIPE_V4_TOOLCHAIN_MANIFEST="$catalog_out/recipe-v4-toolchain.json" \
    RECIPE_V4_TOOLCHAIN_EXPORT="$catalog_out/toolchain-export.nar" \
    RECIPE_V4_TOOLCHAIN_PUBKEY="$repo_root/keys/catalog-metadata.pub.pem" \
    TERMUX_NIX_VERSION="1000.$(git -C "$repo_root" rev-list --count HEAD 2>/dev/null || echo 0).$(git -C "$repo_root" rev-parse --short=12 HEAD 2>/dev/null || echo private)" \
    bash "$repo_root/scripts/build-bootstrap.sh"
) > "$out_dir/bootstrap-build-$arch.log" 2>&1
boot_rc=$?
set -e
if [ "$boot_rc" -ne 0 ]; then
  tail -n 120 "$out_dir/bootstrap-build-$arch.log" >&2
  die "falló build-bootstrap.sh (rc=$boot_rc)"
fi
tail -n 40 "$out_dir/bootstrap-build-$arch.log"

# Verificar el prefijo ensamblado antes de descartarlo.
echo "== [$arch] verificar bootstrap privado ensamblado"
built_nix=$(readlink -f "$prefix/bin/nix" 2>/dev/null || true)
[ -n "$built_nix" ] || die "bootstrap sin bin/nix"
marker=$(cat "${built_nix%/bin/nix}/share/nix/termux-build-marker.txt" 2>/dev/null || true)
[ "$marker" = "termux-nix-build m13 revision 6 patch0008-native-lock-recovery" ] \
  || die "Nix del bootstrap no es revisión 6: '$marker'"
grep -aq 'TERMUX_NIX_PROFILE_LOCKED_FD' "$built_nix" \
  || die "Nix del bootstrap sin TERMUX_NIX_PROFILE_LOCKED_FD"
for f in recipe-v4-toolchain.json recipe-v4-toolchain.json.sig \
         recipe-v4-toolchain-seed.json recipe-v4-toolchain-seed.json.sig; do
  [ -f "$prefix/nix/etc/$f" ] \
    || die "bootstrap sin metadatos de toolchain: $f"
done
roots=$(ls "$prefix/nix/var/nix/gcroots/recipe-v4-toolchain" 2>/dev/null | wc -l)
[ "$roots" -ge 108 ] || die "bootstrap con raíces GC insuficientes: $roots"
python3 - "$prefix/nix/etc/termux-flake/catalog.json" "$catalog_out" <<'PY' \
  || die "bootstrap con catálogo v4 incoherente"
import json, sys
bootstrap = json.load(open(sys.argv[1], encoding="utf-8"))
out = sys.argv[2]
ref = json.load(open(out + "/flake/catalog.json", encoding="utf-8"))
assert bootstrap["provenance"]["catalogId"] == ref["provenance"]["catalogId"]
assert bootstrap["recipeV4Contract"] == ref["recipeV4Contract"]
print("bootstrap catalogId=" + bootstrap["provenance"]["catalogId"])
PY

openssl pkeyutl -verify -pubin \
  -inkey "$repo_root/keys/catalog-metadata.pub.pem" -rawin \
  -in "$boot_out.json" -sigfile "$boot_out.json.sig" >/dev/null \
  || die "firma del manifiesto de bootstrap inválida"
kill "$server_pid" 2>/dev/null || true
server_pid=''

# ---------------------------------------------------------------------------
# 5. expected-v4.json + artefacto final.
# ---------------------------------------------------------------------------
echo "== [$arch] generar expected-v4.json"
python3 - "$repo_root" "$arch" "$system" "$catalog_out" \
    "$out_dir/private-cache-$arch" "$out_dir" "$cache_seeds" \
    "$build_only_debs" "$cache_pubkey" "$profile_seeds" \
    <<'PY'
import hashlib, importlib.util, json, os, sys
from pathlib import Path
(repo_root, arch, system, catalog_out, cache_out, out_dir, cache_seeds,
 build_only, cache_pubkey, profile_seeds) = sys.argv[1:12]

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
repo = Path(repo_root)
catalog_out = Path(catalog_out)
cache_out = Path(cache_out)
out_dir = Path(out_dir)
catalog = json.loads(
    (catalog_out / "flake" / "catalog.json").read_text(encoding="utf-8"))
pkgs = catalog["packages"]
manifest = json.loads(
    (catalog_out / "recipe-v4-toolchain.json").read_text(encoding="utf-8"))
conv = json.loads(
    (catalog_out / "convert" / "packages.json").read_text(encoding="utf-8"))
seed_info = json.loads(
    (cache_out / "cache-seeds.json").read_text(encoding="utf-8"))
build_report = json.loads(
    (cache_out / "build-report.json").read_text(encoding="utf-8"))
snapshot = json.loads(
    (catalog_out / "snapshot.json").read_text(encoding="utf-8"))
spec = importlib.util.spec_from_file_location(
    "gen_flake_expected", repo / "scripts" / "gen-flake.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

apt_to_attr = {p.get("aptName") or a: a for a, p in pkgs.items()}
def resolve(sel):
    return sel if sel in pkgs else apt_to_attr[sel]
seeds = [resolve(s) for s in profile_seeds.split()]
built = build_report.get("builtSeeds") or {}
packages = {}
for attr in seed_info["closure"]:
    p = pkgs[attr]
    apt = p.get("aptName") or attr
    c = conv[apt]
    safe = c["version"].replace(":", "_").replace("~", "_")
    deb_name = f"termux-{c['pname']}-{safe}-{c['arch']}.deb"
    deb_path = gen.fixed_flat_path(deb_name, c["sha256"])
    entry = {
        "aptName": apt,
        "version": p.get("version"),
        "recipeVersion": p.get("recipeVersion"),
        "outPath": p.get("outPath"),
        "drvPath": p.get("drvPath"),
        "publishedDrvPath": p.get("publishedDrvPath"),
        "debPath": deb_path,
        "repair": bool((p.get("meta") or {}).get("repair")),
    }
    if attr in built and built[attr].get("outPath") != p.get("outPath"):
        entry["flakeOutPath"] = built[attr]["outPath"]
        entry["repairWrapper"] = True
    packages[attr] = entry
runtime_tested = []
for name in ["hello", "python", "python-pip", "python-yt-dlp",
             "python-msgpack", "python-ensurepip-wheels", "git", "ripgrep",
             "vim", "neovim", "sl", "bzip2", "figlet"]:
    attr = resolve(name)
    assert attr in packages, attr
    if attr not in runtime_tested:
        runtime_tested.append(attr)
comps = manifest.get("components") or {}
expected = {
    "schema": 1,
    "privateOnly": True,
    "published": False,
    "arch": arch,
    "system": system,
    "catalogId": snapshot["catalogId"],
    "snapshotId": snapshot["snapshot"],
    "snapshotComponents": sorted(snapshot["components"]),
    "catalogJsonSha256": sha256_file(
        Path(catalog_out) / "flake" / "catalog.json"),
    "packagesTsvSha256": sha256_file(
        Path(catalog_out) / "flake" / "packages.tsv"),
    "toolchainId": manifest["toolchainId"],
    "toolchainDigest": manifest["toolchainDigest"],
    "toolchainBashOutPath": comps["bash"]["outPath"],
    "toolchainBashBuilder": comps["bash"]["outPath"].rstrip("/") + "/bin/bash",
    "cachePublicKey": Path(cache_pubkey).read_text(encoding="utf-8").strip(),
    "configCacheUrl": "http://127.0.0.1:18080",
    "profileSeeds": seeds,
    "runtimeTestedPackages": runtime_tested,
    "buildOnlyDebs": build_only.split(),
    "packages": packages,
    "cache": {
        "narinfos": build_report.get("cacheNarinfos"),
        "narFiles": build_report.get("cacheNarFiles"),
        "bytes": build_report.get("cacheBytes"),
        "closurePackages": build_report.get("closurePackages"),
    },
}
(out_dir / "expected-v4.json").write_text(
    json.dumps(expected, indent=2, sort_keys=True) + "\n",
    encoding="utf-8")
print(json.dumps({
    "arch": arch, "catalogId": expected["catalogId"],
    "snapshotId": expected["snapshotId"],
    "toolchainId": expected["toolchainId"],
    "profileSeeds": len(seeds),
    "packagesInCacheClosure": len(packages),
    "cacheNarinfos": expected["cache"]["narinfos"],
}, indent=2, sort_keys=True))
PY
cp -f "$cache_pubkey" \
  "$out_dir/private-cache-$arch/binary-cache/cache-public.key"
echo "== [$arch] candidato privado Recipe v4 listo en $out_dir"
