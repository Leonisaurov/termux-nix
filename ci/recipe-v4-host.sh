#!/usr/bin/env bash
# Preparación de host (Ubuntu + Nix 2.36) del piloto privado Recipe v4:
#   1. valida el manifiesto de toolchain fijado y el índice APT de origen;
#   2. construye el toolchain inmutable con la receta S1 histórica v1
#      (bootstrap boundary independiente de Recipe v4) y verifica drvPath/outPath;
#   3. convierte y genera el flake privado del piloto con Recipe v4;
#   4. compara las derivaciones Python contra Nix real (nix-instantiate + show);
#   5. evalúa el flake offline sin descargar .deb;
#   6. produce procedencia y el bundle para la ejecución en AVD Android.
#
# Uso: ci/recipe-v4-host.sh --arch x86_64 --index Packages --out-dir DIR
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
arch=
index=
live_index=
out_dir=
while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch=${2-}; shift 2 ;;
    --index) index=${2-}; shift 2 ;;
    --live-index) live_index=${2-}; shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    *) echo "argumento desconocido: $1" >&2; exit 2 ;;
  esac
done
case "$arch" in x86_64|aarch64) ;; *) echo "falta/arquitectura inválida: ${arch:-}" >&2; exit 2 ;; esac
[ -n "$index" ] && [ -f "$index" ] || { echo "falta --index Packages" >&2; exit 2; }
[ -n "$out_dir" ] || { echo "falta --out-dir" >&2; exit 2; }

prefix=/data/data/com.termux/files/usr
system="$arch-android"
manifest="$repo_root/toolchains/recipe-v4/$arch.json"
[ -f "$manifest" ] || { echo "falta manifiesto $manifest" >&2; exit 1; }
mkdir -p "$out_dir" "$prefix/nix/store" "$prefix/bin"
[ -w "$prefix/nix/store" ] || { echo "store no escribible: $prefix/nix/store" >&2; exit 1; }

echo "== verificar manifiesto de toolchain ($arch)"
python3 "$repo_root/scripts/recipe-v4-toolchain.py" verify \
  --manifest "$manifest" --arch "$arch" \
  > "$out_dir/manifest-verify-$arch.json"
cat "$out_dir/manifest-verify-$arch.json"

echo "== verificar índice congelado del piloto"
if [ -n "$live_index" ]; then
  [ -f "$live_index" ] || {
    echo "no existe --live-index: $live_index" >&2; exit 2; }
  python3 "$repo_root/scripts/recipe-v4-toolchain.py" verify-pilot-index \
    --arch "$arch" --frozen "$index" --live "$live_index" \
    > "$out_dir/pilot-index-verify-$arch.json"
  cat "$out_dir/pilot-index-verify-$arch.json"
else
  echo "AVISO: sin --live-index; se usa el índice congelado tal cual" >&2
fi

echo "== prefijo Termux falso para el bootstrap S1 v1"
fake_tools=(bash sh dpkg-deb mkdir cp rm find head printf cat sed grep tar xz
             gzip env ls mv chmod touch install dirname basename sort cut
             ln realpath readlink)
for tool in "${fake_tools[@]}"; do
  src=$(type -P "$tool" || true)
  if [ -n "$src" ]; then
    ln -sfn "$src" "$prefix/bin/$tool"
  fi
done
[ -x "$prefix/bin/dpkg-deb" ] || {
  echo "el runner no tiene dpkg-deb en PATH" >&2; exit 1; }

export NIX_STORE_DIR="$prefix/nix/store"
export NIX_STATE_DIR="$out_dir/nix-state"
export NIX_LOG_DIR="$out_dir/nix-log"
export NIX_CONF_DIR="$out_dir/nix-conf"
mkdir -p "$NIX_STORE_DIR" "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"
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
http-connections = 4
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
EOF
nix-store --init

echo "== escribir expresión S1 v1 del toolchain"
python3 "$repo_root/scripts/recipe-v4-toolchain.py" write-toolchain-packages \
  --manifest "$manifest" --out-dir "$out_dir/toolchain-build"

echo "== construir toolchain inmutable con S1 v1"
python3 "$repo_root/scripts/recipe-v4-toolchain-build.py" \
  --manifest "$manifest" \
  --default-nix "$out_dir/toolchain-build/default.nix" \
  --out-dir "$out_dir" \
  | tee "$out_dir/toolchain-build.log"

echo "== convertir piloto privado Recipe v4 (hello, bzip2, readline)"
python3 "$repo_root/scripts/termux-apt-to-nix.py" \
  --index "$index" --arch "$arch" \
  --seed hello --seed bzip2 --seed readline \
  --recipe-version 4 --toolchain-manifest "$manifest" \
  --out-dir "$out_dir/pilot-convert" \
  > "$out_dir/pilot-convert.stdout"

echo "== generar flake privado Recipe v4"
converter_rev=${CONVERTER_REV:-local}
generated=${PILOT_GENERATED:-1970-01-01T00:00:00Z}
python3 "$repo_root/scripts/gen-flake.py" \
  --packages-json "$out_dir/pilot-convert/packages.json" \
  --arch "$arch" \
  --out-dir "$out_dir/pilot-flake" \
  --generated "$generated" \
  --converter-rev "$converter_rev" \
  --recipe-version 4 \
  --recipe-v4-toolchain "$manifest" \
  > "$out_dir/pilot-flake.stdout"

echo "== paridad real contra Nix 2.36"
python3 "$repo_root/scripts/verify-recipe-v4-parity.py" \
  --packages-json "$out_dir/pilot-convert/packages.json" \
  --toolchain-manifest "$manifest" \
  --arch "$arch" \
  --default-nix "$out_dir/pilot-convert/default.nix" \
  --report "$out_dir/parity-$arch.json" \
  | tee "$out_dir/parity-$arch.log"

echo "== evaluar flake offline (sin descargar .deb)"
deb_before=$(find "$NIX_STORE_DIR" -maxdepth 1 -name '*-termux-*.deb' | wc -l)
nix flake show --offline --all-systems "path:$out_dir/pilot-flake" \
  > "$out_dir/flake-show-$arch.log" 2>&1
grep -q "termux-hello-" "$out_dir/flake-show-$arch.log" || {
  echo "flake show no expone hello" >&2; exit 1; }
nix eval --offline --raw \
  "path:$out_dir/pilot-flake#packages.$system.hello.meta.description" \
  > "$out_dir/flake-eval-hello-description-$arch.txt"
nix eval --offline --raw \
  "path:$out_dir/pilot-flake#packages.$system.hello.drvPath" \
  > "$out_dir/flake-eval-hello-drvPath-$arch.txt"
nix eval --offline --raw \
  "path:$out_dir/pilot-flake#packages.$system.hello.outPath" \
  > "$out_dir/flake-eval-hello-outPath-$arch.txt"
deb_after=$(find "$NIX_STORE_DIR" -maxdepth 1 -name '*-termux-*.deb' | wc -l)
if [ "$deb_after" -ne "$deb_before" ]; then
  echo "la evaluación del flake descargó .deb ($deb_before -> $deb_after)" >&2
  exit 1
fi

echo "== procedencia del piloto y bundle Android"
python3 - "$repo_root" "$arch" "$manifest" "$out_dir" "$index" <<'PY'
import hashlib, importlib.util, json, os, sys
from pathlib import Path
repo_root = Path(sys.argv[1]); arch = sys.argv[2]
manifest_path = Path(sys.argv[3]); out_dir = Path(sys.argv[4])
pilot_index_path = Path(sys.argv[5])
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod
gen = load("gen_flake_prov", repo_root / "scripts" / "gen-flake.py")
rv4 = load("rv4_prov", repo_root / "scripts" / "termux-recipe-v4.py")
manifest = rv4.load_toolchain(manifest_path, arch=arch)
packages = json.loads((out_dir / "pilot-convert" / "packages.json").read_text())
drvs = gen.reconstruct(packages, f"{arch}-android", toolchain=manifest)
parity = json.loads((out_dir / f"parity-{arch}.json").read_text())
tc_ev = json.loads((out_dir / "toolchain-build-evidence.json").read_text())
if not parity.get("ok"):
    raise SystemExit("paridad Nix no OK")
expected_drv = (out_dir / f"flake-eval-hello-drvPath-{arch}.txt").read_text()
expected_out = (out_dir / f"flake-eval-hello-outPath-{arch}.txt").read_text()
if expected_drv != drvs["hello"]["drv_path"]:
    raise SystemExit(f"flake hello.drvPath {expected_drv!r} != {drvs['hello']['drv_path']!r}")
if expected_out != drvs["hello"]["out_path"]:
    raise SystemExit(f"flake hello.outPath {expected_out!r} != {drvs['hello']['out_path']!r}")
source_commit = os.environ.get("SOURCE_COMMIT") or ""
if not source_commit:
    try:
        import subprocess
        source_commit = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            text=True).strip()
    except Exception:
        source_commit = ""
entries = {}
for name in sorted(packages):
    p = packages[name]; d = drvs[name]
    entries[name] = {
        "pname": p["pname"], "version": p["version"], "arch": p["arch"],
        "url": p["url"], "debSha256": p["sha256"],
        "recipeVersion": 4,
        "outPath": d["out_path"],
        "publishedDrvPath": d["published_drv_path"],
        "facadeDrvPath": d["drv_path"],
        "hashInput": d["hash_input"],
        "publishedDrvReferences": d.get("published_drv_refs", []),
    }
provenance = {
    "schema": 1,
    "classification": "private-pilot-host-qualified",
    "pilotIndexSha256": hashlib.sha256(
        pilot_index_path.read_bytes()).hexdigest(),
    "sourceCommit": source_commit,
    "recipeVersion": 4,
    "arch": arch,
    "system": f"{arch}-android",
    "toolchainId": manifest["toolchainId"],
    "toolchainDigest": manifest["toolchainDigest"],
    "toolchainComponents": len(manifest["components"]),
    "bootstrapBoundary": manifest["bootstrapBoundary"],
    "toolchainExportSha256": tc_ev.get("export", {}).get("sha256", ""),
    "toolchainExportSize": tc_ev.get("export", {}).get("size", 0),
    "toolchainSeedDescriptorSha256": hashlib.sha256(
        (out_dir / "recipe-v4-toolchain-seed.json").read_bytes()).hexdigest()
        if (out_dir / "recipe-v4-toolchain-seed.json").is_file() else "",
    "packages": entries,
    "hostQualification": {
        "toolchainBuiltWithS1V1": True,
        "nixDerivationParity": True,
        "parityReportSha256": hashlib.sha256(
            (out_dir / f"parity-{arch}.json").read_bytes()).hexdigest(),
        "flakeOfflineEval": True,
        "flakeHelloDrvPath": expected_drv,
        "flakeHelloOutPath": expected_out,
        "nativeAndroidBuildQualified": False,
    },
    "toolchainEvidence": tc_ev,
}
(out_dir / f"pilot-provenance-{arch}.json").write_text(
    json.dumps(provenance, indent=2, sort_keys=True) + "\n")

bundle = out_dir / "android-bundle"
bundle.mkdir(parents=True, exist_ok=True)
for src_name, dst_name in (
        ("pilot-convert/default.nix", "default.nix"),
        ("pilot-convert/packages.json", "packages.json"),
        ("pilot-convert/recipe-v4-toolchain.json", "recipe-v4-toolchain.json"),
        ("toolchain-export.nar", "toolchain-export.nar"),
        ("recipe-v4-toolchain-seed.json", "recipe-v4-toolchain-seed.json"),
        (f"parity-{arch}.json", "parity.json"),
        (f"pilot-provenance-{arch}.json", "provenance.json")):
    dst = bundle / dst_name
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    if (out_dir / src_name).is_file():
        dst.write_bytes((out_dir / src_name).read_bytes())
(bundle / "expected.json").write_text(json.dumps({
    "arch": arch, "system": f"{arch}-android",
    "toolchainId": manifest["toolchainId"],
    "toolchainDigest": manifest["toolchainDigest"],
    "packages": {n: {"outPath": e["outPath"],
                      "publishedDrvPath": e["publishedDrvPath"]}
                  for n, e in entries.items()},
}, indent=2, sort_keys=True) + "\n")
print("procedencia:", out_dir / f"pilot-provenance-{arch}.json")
print("bundle:", bundle)
PY

tar -czf "$out_dir/recipe-v4-android-$arch.tar.gz" \
  -C "$out_dir/android-bundle" .
sha256sum "$out_dir/recipe-v4-android-$arch.tar.gz" \
  > "$out_dir/recipe-v4-android-$arch.tar.gz.sha256"
echo "== host Recipe v4 OK ($arch)"
