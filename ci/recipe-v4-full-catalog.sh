#!/usr/bin/env bash
# Genera un catálogo privado Recipe v4 completo (sin publicar nada).
#
# Entradas:
#   --arch ARCH          x86_64 | aarch64
#   --index PACKAGES    índice APT Packages ya verificado
#   --out-dir DIR       directorio de salida
#   --manifest FILE     manifiesto del toolchain (default toolchains/recipe-v4/ARCH.json)
#   --toolchain-export FILE  export NAR del cierre del toolchain (opcional;
#                         si existe se verifican/empaquetan seed y manifiesto)
#   --key-file FILE     clave ed25519 de metadatos para firmar (OBLIGATORIA)
#   --pubkey FILE       clave pública Ed25519 de verificación (default
#                         keys/catalog-metadata.pub.pem)
#   --generated TS     timestamp del catálogo (default: fecha UTC actual)
#   --source-commit SHA  commit fuente de la procedencia del candidato
#   --source-ref REF     referencia fuente (default: git describe)
#   --nix-parity       ejecuta la comparación Nix batcheada completa
#
# Salida:
#   convert/              packages.json + default.nix + report.json
#   flake/                flake.nix + catalog.json + packages.tsv + ...
#   catalog.tsv          catálogo canónico (name<TAB>version<TAB>outPath)
#   catalog-summary.json inventario, reconstrucción, exclusiones y motivos
#   termux-flake.tar.gz  flake empaquetado
#   snapshot.json         snapshot firmado con TODOS los componentes (.sig)
#   candidate-info.json  procedencia schema 2 firmada
#   recipe-v4-toolchain-seed.json  descriptor firmado del toolchain
#   *.sig                 firmas Ed25519
#   nix-eval-parity.json comparación Nix completa (con --nix-parity)
#   SHA256SUMS           hashes de los artefactos de salida
# No escribe en main, Releases, tags, Pages, S2 bindings ni binary cache públicas.
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
arch=
index=
out_dir=
manifest=
toolchain_export=
key_file=
pubkey=
generated=
source_commit=
source_ref=
nix_parity=0
while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch=${2-}; shift 2 ;;
    --index) index=${2-}; shift 2 ;;
    --out-dir) out_dir=${2-}; shift 2 ;;
    --manifest) manifest=${2-}; shift 2 ;;
    --toolchain-export) toolchain_export=${2-}; shift 2 ;;
    --key-file) key_file=${2-}; shift 2 ;;
    --pubkey) pubkey=${2-}; shift 2 ;;
    --generated) generated=${2-}; shift 2 ;;
    --source-commit) source_commit=${2-}; shift 2 ;;
    --source-ref) source_ref=${2-}; shift 2 ;;
    --nix-parity) nix_parity=1; shift ;;
    *) echo "argumento desconocido: $1" >&2; exit 2 ;;
  esac
done
case "$arch" in x86_64|aarch64) ;; *) echo "falta/arquitectura inválida: ${arch:-}" >&2; exit 2 ;; esac
[ -n "$index" ] && [ -f "$index" ] || { echo "falta --index Packages" >&2; exit 2; }
[ -n "$out_dir" ] || { echo "falta --out-dir" >&2; exit 2; }
[ -n "$key_file" ] || { echo "falta --key-file (catálogo privado firmado)" >&2; exit 2; }
[ -f "$key_file" ] || { echo "no existe la clave: $key_file" >&2; exit 1; }
pubkey=${pubkey:-$repo_root/keys/catalog-metadata.pub.pem}
[ -f "$pubkey" ] || { echo "no existe la clave pública: $pubkey" >&2; exit 1; }
manifest=${manifest:-$repo_root/toolchains/recipe-v4/$arch.json}
[ -f "$manifest" ] || { echo "falta manifiesto: $manifest" >&2; exit 1; }
[ -n "$toolchain_export" ] || { echo "falta --toolchain-export" >&2; exit 2; }
[ -f "$toolchain_export" ] || { echo "no existe --toolchain-export: $toolchain_export" >&2; exit 1; }
if [ -z "$generated" ]; then
  generated=$(date -u +%Y-%m-%dT%H:%M:%SZ)
fi
start_ts=$(date +%s)
out_dir=$(mkdir -p "$out_dir" && cd "$out_dir" && pwd)
convert_dir="$out_dir/convert"
flake_dir="$out_dir/flake"
rm -rf "$convert_dir" "$flake_dir"
mkdir -p "$convert_dir" "$flake_dir"

echo "== [$arch] verificar toolchain"
python3 "$repo_root/scripts/recipe-v4-toolchain.py" verify \
  --manifest "$manifest" --arch "$arch" \
  > "$out_dir/toolchain-verify.json"

echo "== [$arch] convertir catálogo completo Recipe v4"
python3 "$repo_root/scripts/termux-apt-to-nix.py" \
  --index "$index" --arch "$arch" --all --recipe-version 4 \
  --toolchain-manifest "$manifest" --out-dir "$convert_dir" \
  > "$out_dir/convert.stdout"

echo "== [$arch] reconstruir derivaciones y generar flake privado"
converter_rev=$(python3 "$repo_root/scripts/termux-apt-to-nix.py" --semantics-rev)
python3 "$repo_root/scripts/gen-flake.py" \
  --packages-json "$convert_dir/packages.json" --arch "$arch" \
  --out-dir "$flake_dir" --generated "$generated" \
  --converter-rev "$converter_rev" --recipe-version 4 \
  --recipe-v4-toolchain "$manifest" \
  --report "$out_dir/gen-flake-report.json" \
  > "$out_dir/gen-flake.stdout"

echo "== [$arch] catálogo canónico y verificación de paridad"
python3 "$repo_root/scripts/termux-catalog-parity.py" write-catalog \
  --flake-dir "$flake_dir" --out "$out_dir/catalog.tsv"
python3 "$repo_root/scripts/termux-catalog-parity.py" verify \
  --flake-dir "$flake_dir" --catalog-tsv "$out_dir/catalog.tsv" \
  --arch "$arch" --store-dir /data/data/com.termux/files/usr/nix/store \
  --strict-catalog --require-provenance \
  > "$out_dir/catalog-parity.log"

echo "== [$arch] empaquetar flake"
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
  -czf "$out_dir/termux-flake.tar.gz" -C "$flake_dir" .

if [ -n "$toolchain_export" ]; then
  cp -f "$toolchain_export" "$out_dir/toolchain-export.nar"
  cp -f "$manifest" "$out_dir/recipe-v4-toolchain.json"
  python3 "$repo_root/scripts/recipe-v4-toolchain-seed.py" descriptor \
    --manifest "$out_dir/recipe-v4-toolchain.json" \
    --export "$out_dir/toolchain-export.nar" \
    --out "$out_dir/recipe-v4-toolchain-seed.json" \
    > "$out_dir/seed-descriptor.stdout"
fi

echo "== [$arch] resumen de cobertura, reconstrucción, exclusiones y motivos"
python3 - "$repo_root" "$arch" "$index" "$out_dir" "$manifest" \
    "$generated" "$converter_rev" <<'PY'
import hashlib, importlib.util, json, os, sys
from pathlib import Path
repo = Path(sys.argv[1]); arch = sys.argv[2]; index = Path(sys.argv[3])
out = Path(sys.argv[4]); manifest_path = Path(sys.argv[5])
generated = sys.argv[6]; converter_rev = sys.argv[7]

def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, repo / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

conv = load("rv4_report_conv", "scripts/termux-apt-to-nix.py")
rv4 = load("rv4_report_rv4", "scripts/termux-recipe-v4.py")
converter_report = json.loads((out / "convert" / "report.json").read_text())
gen_report = json.loads((out / "gen-flake-report.json").read_text())
catalog = json.loads((out / "flake" / "catalog.json").read_text())
manifest = rv4.load_toolchain(manifest_path, arch=arch)
stanzas = conv.parse_packages(index)
selected = len(catalog.get("packages") or {})
reconstruction_ok = sum(
    1 for p in (catalog.get("packages") or {}).values()
    if isinstance(p, dict) and p.get("outPath") and p.get("drvPath")
    and p.get("publishedDrvPath") and p.get("recipeVersion") == 4
    and p.get("toolchainDigest") == manifest["toolchainDigest"])
exclusions = gen_report.get("skipped_detail") or {}
counts = {"1": 0, "2": 0, "3": 0, "4": 0}
for p in catalog.get("packages", {}).values():
    rv = str(p.get("recipeVersion", 1))
    counts[rv] = counts.get(rv, 0) + 1
index_sha = hashlib.sha256(index.read_bytes()).hexdigest()
summary = {
    "schema": 1,
    "kind": "termux-nix-recipe-v4-private-catalog-summary",
    "privateOnly": True,
    "published": False,
    "arch": arch,
    "system": f"{arch}-android",
    "generated": generated,
    "sourceIndexSha256": index_sha,
    "converterRev": converter_rev,
    "inventory": {
        "aptStanzas": len(stanzas),
        "converterSelected": converter_report.get("selected", 0),
        "exposedPackages": selected,
        "derivationReconstructionOk": reconstruction_ok,
        "excluded": len(exclusions),
    },
    "recipeGenerations": counts,
    "toolchain": {
        "recipeVersion": 4,
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "components": len(manifest["components"]),
        "hiddenDrvs": len(catalog.get("hiddenDrvs") or {}),
        "bootstrapBoundary": manifest.get("bootstrapBoundary", {}),
    },
    "catalogId": catalog.get("provenance", {}).get("catalogId", ""),
    "catalogSummary": {
        "packages": catalog.get("count", 0),
        "skipped": gen_report.get("skipped", 0),
        "recipeSelection": catalog.get("recipeSelection", {}),
    },
    "exclusions": exclusions,
    "explicitFailureReasons": {
        "converterUnresolved": converter_report.get("unresolved", []),
        "missingDependencies": converter_report.get(
            "missing_dependencies", []),
        "versionViolations": converter_report.get("version_violations", []),
        "closureConflicts": converter_report.get("closure_conflicts", []),
        "cycles": converter_report.get("cycles", []),
        "buildCycles": converter_report.get("build_cycles", []),
        "genFlakeSkipped": exclusions,
    },
}
(out / "catalog-summary.json").write_text(
    json.dumps(summary, indent=2, sort_keys=True) + "\n")
print(json.dumps({
    "arch": arch,
    "aptStanzas": len(stanzas),
    "exposedPackages": selected,
    "derivationReconstructionOk": reconstruction_ok,
    "excluded": len(exclusions),
    "hiddenDrvs": summary["toolchain"]["hiddenDrvs"],
    "catalogId": summary["catalogId"],
    "toolchainId": manifest["toolchainId"],
    "toolchainDigest": manifest["toolchainDigest"],
}, indent=2, sort_keys=True))
PY

echo "== [$arch] verificación Nix completa del catálogo expuesto"
if [ "$nix_parity" -eq 1 ]; then
  python3 "$repo_root/scripts/verify-recipe-v4-full-parity.py" \
    --flake-dir "$flake_dir" \
    --arch "$arch" \
    --catalog-json "$flake_dir/catalog.json" \
    --catalog-summary "$out_dir/catalog-summary.json" \
    --index "$index" \
    --out "$out_dir/nix-eval-parity.json" \
    | tee "$out_dir/nix-eval-parity.log"
fi

echo "== [$arch] firmar catálogo/flake/toolchain, snapshot y procedencia schema 2"
finalize_args=(--arch "$arch" --out-dir "$out_dir"
  --key-file "$key_file" --pubkey "$pubkey"
  --generated "$generated"
  --toolchain-manifest "$out_dir/recipe-v4-toolchain.json"
  --toolchain-export "$out_dir/toolchain-export.nar"
  --toolchain-seed "$out_dir/recipe-v4-toolchain-seed.json")
if [ -n "$source_commit" ]; then
  finalize_args+=(--source-commit "$source_commit")
fi
if [ -n "$source_ref" ]; then
  finalize_args+=(--source-ref "$source_ref")
fi
python3 "$repo_root/scripts/recipe-v4-private-catalog.py" \
  finalize "${finalize_args[@]}" \
  > "$out_dir/private-catalog-finalize.log"

echo "== [$arch] verificación independiente de consumidores de producción"
python3 "$repo_root/scripts/recipe-v4-private-catalog.py" \
  verify --arch "$arch" --out-dir "$out_dir" --pubkey "$pubkey" \
  ${source_commit:+--source-commit "$source_commit"} \
  > "$out_dir/private-catalog-verify.json"

(
  cd "$out_dir"
  files=(convert/packages.json convert/default.nix convert/report.json
         flake/flake.nix flake/catalog.json flake/packages.tsv
         termux-flake.tar.gz termux-flake.tar.gz.sig
         catalog.tsv catalog.tsv.sig
         catalog-summary.json snapshot.json snapshot.json.sig
         candidate-info.json candidate-info.json.sig
         private-catalog-verification.json
         recipe-v4-toolchain.json recipe-v4-toolchain.json.sig
         toolchain-export.nar toolchain-export.nar.sig
         recipe-v4-toolchain-seed.json recipe-v4-toolchain-seed.json.sig)
  for extra in nix-eval-parity.json nix-eval-parity.log; do
    [ -f "$extra" ] && files+=("$extra")
  done
  sha256sum "${files[@]}" > SHA256SUMS
)
end_ts=$(date +%s)
echo "== [$arch] OK en $((end_ts - start_ts))s: $out_dir"
