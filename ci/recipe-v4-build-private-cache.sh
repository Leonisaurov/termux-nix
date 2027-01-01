#!/data/data/com.termux/files/usr/bin/bash
# Construye la binary cache privada firmada de un subconjunto representativo
# del catálogo Recipe v4 completo, ejecutándose DENTRO de Termux Runtime
# (Android/Bionic) con Nix real. Construye derivaciones v4 reales del flake
# privado (no reutiliza outputs históricos públicos) y exporta los paths
# necesarios para bootstrap y cualificación.
#
# Entradas (bajo $INPUT_DIR):
#   scripts/recipe-v4-toolchain-seed.py
#   scripts/termux-recipe-v4.py
#   scripts/prefetch-debs.py, gen-flake.py, failure-policy.py
#   flake/                       flake privado extraído
#   convert/packages.json
#   recipe-v4-toolchain.json
#   toolchain-export.nar
#   recipe-v4-toolchain-seed.json
#   keys/catalog-metadata.pub.pem
#   cache-secret.key            clave Nix de firma de la cache privada
#   cache-public.key            clave pública correspondiente
#
# Variables:
#   CACHE_SEEDS      paquetes a construir y cachear (espacio)
#   BUILD_ONLY_DEBS  .deb a cachear SIN construir su output (prueba de build real)
#   OUT_DIR           salida: binary-cache/ + build-report.json + logs/
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"

INPUT_DIR=${INPUT_DIR:-$HOME/rv4-private-input}
OUT_DIR=${OUT_DIR:-$HOME/rv4-private-cache-out}
CACHE_SEEDS=${CACHE_SEEDS:-"python python-pip python-yt-dlp python-ensurepip-wheels python-msgpack vim neovim hello git ripgrep sl"}
BUILD_ONLY_DEBS=${BUILD_ONLY_DEBS:-"bzip2 libbz2"}
CACHE_JOBS=${CACHE_JOBS:-4}
ARCH=${ARCH:-$(uname -m)}
SYSTEM="$ARCH-android"
CACHE_DIR="$OUT_DIR/binary-cache"
LOGS="$OUT_DIR/logs"
mkdir -p "$OUT_DIR" "$LOGS" "$CACHE_DIR"

die() { echo "cache-build: $*" >&2; exit 1; }

for f in flake/flake.nix convert/packages.json recipe-v4-toolchain.json \
         recipe-v4-toolchain.json.sig \
         toolchain-export.nar recipe-v4-toolchain-seed.json \
         recipe-v4-toolchain-seed.json.sig \
         keys/catalog-metadata.pub.pem cache-secret.key cache-public.key \
         scripts/recipe-v4-toolchain-seed.py scripts/prefetch-debs.py \
         scripts/gen-flake.py; do
  [ -e "$INPUT_DIR/$f" ] || die "falta $INPUT_DIR/$f"
done
[ -x "$PREFIX/bin/nix" ] || [ -x "$PREFIX/nix/bin/nix" ] \
  || die "falta nix real en el prefijo"
command -v python3 >/dev/null 2>&1 || die "falta python3"

NIX_CONF_DIR="$OUT_DIR/nix-conf"
mkdir -p "$NIX_CONF_DIR"
ssl_line=""
if [ -f "$PREFIX/etc/tls/cert.pem" ]; then
  ssl_line="ssl-cert-file = $PREFIX/etc/tls/cert.pem"
fi
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = $SYSTEM
max-jobs = $CACHE_JOBS
substituters =
require-sigs = false
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
$ssl_line
EOF
export NIX_CONF_DIR
export NIX_STORE_DIR="$PREFIX/nix/store"
export NIX_STATE_DIR="$PREFIX/nix/var/nix"
export NIX_LOG_DIR="$PREFIX/nix/var/log/nix"

echo "== [$ARCH] importar seed autenticado del toolchain"
python3 "$INPUT_DIR/scripts/recipe-v4-toolchain-seed.py" import \
  --manifest "$INPUT_DIR/recipe-v4-toolchain.json" \
  --export "$INPUT_DIR/toolchain-export.nar" \
  --descriptor "$INPUT_DIR/recipe-v4-toolchain-seed.json" \
  --store-dir "$NIX_STORE_DIR" \
  --pubkey "$INPUT_DIR/keys/catalog-metadata.pub.pem" \
  --require-signature --nix-store nix-store \
  > "$OUT_DIR/toolchain-import.json" \
  || die "falló el import del seed del toolchain"

echo "== [$ARCH] calcular cierre de paquetes y .deb a prefetchear"
python3 - "$INPUT_DIR/flake/catalog.json" "$INPUT_DIR/convert/packages.json" \
    "$CACHE_SEEDS" "$BUILD_ONLY_DEBS" "$OUT_DIR" "$SYSTEM" <<'PY' \
  || die "no se pudo calcular el cierre de paquetes"
import json, os, sys
catalog = json.load(open(sys.argv[1], encoding="utf-8"))
conv = json.load(open(sys.argv[2], encoding="utf-8"))
seeds_raw = sys.argv[3].split()
build_only_raw = sys.argv[4].split()
out_dir = sys.argv[5]
system = sys.argv[6]
pkgs = catalog.get("packages") or {}
apt_to_attr = {}
attr_to_apt = {}
for attr, p in pkgs.items():
    if not isinstance(p, dict):
        continue
    apt = p.get("aptName") or attr
    apt_to_attr[apt] = attr
    attr_to_apt[attr] = apt

def resolve(sel):
    if sel in pkgs:
        return sel
    if sel in apt_to_attr:
        return apt_to_attr[sel]
    raise SystemExit(f"paquete no encontrado en catálogo: {sel!r}")

def closure(roots):
    seen = []
    seen_set = set()
    stack = list(roots)
    while stack:
        attr = stack.pop()
        if attr in seen_set:
            continue
        seen_set.add(attr)
        seen.append(attr)
        p = pkgs.get(attr) or {}
        for dep in p.get("deps") or []:
            if dep in pkgs and dep not in seen_set:
                stack.append(dep)
    return sorted(seen)

seed_attrs = [resolve(s) for s in seeds_raw]
build_only_attrs = [resolve(s) for s in build_only_raw]
all_attrs = closure(seed_attrs + build_only_attrs)
deb_apt = sorted(attr_to_apt[a] for a in all_attrs)
missing_conv = [a for a in deb_apt if a not in conv]
if missing_conv:
    raise SystemExit(f"paquetes sin entrada en convert/packages.json: {missing_conv[:5]}")
with open(os.path.join(out_dir, "closure-packages.tsv"), "w", encoding="utf-8") as fh:
    for a in all_attrs:
        p = pkgs[a]
        fh.write("\t".join([a, attr_to_apt[a], str(p.get("recipeVersion")),
                            str(p.get("outPath")), str(p.get("drvPath")),
                            str(p.get("publishedDrvPath"))]) + "\n")
with open(os.path.join(out_dir, "deb-packages.txt"), "w", encoding="utf-8") as fh:
    for a in deb_apt:
        fh.write(a + "\n")
with open(os.path.join(out_dir, "cache-seeds.json"), "w", encoding="utf-8") as fh:
    json.dump({"system": system, "seeds": seed_attrs,
               "buildOnlyDebs": build_only_attrs,
               "closure": all_attrs, "debAptNames": deb_apt,
               "target": {a: {
                   "aptName": attr_to_apt[a],
                   "recipeVersion": pkgs[a].get("recipeVersion"),
                   "outPath": pkgs[a].get("outPath"),
                   "drvPath": pkgs[a].get("drvPath"),
                   "publishedDrvPath": pkgs[a].get("publishedDrvPath"),
               } for a in all_attrs}}, fh, indent=2, sort_keys=True)
print(f"cierre paquetes={len(all_attrs)} debs={len(deb_apt)}")
PY

echo "== [$ARCH] prefetch de .deb del cierre"
python3 "$INPUT_DIR/scripts/prefetch-debs.py" \
  --packages-json "$INPUT_DIR/convert/packages.json" \
  --arch "$ARCH" \
  --batch-file "$OUT_DIR/deb-packages.txt" \
  --jobs 4 --timeout 300 --retries 2 \
  --store-dir "$NIX_STORE_DIR" \
  --metrics-out "$OUT_DIR/prefetch-debs.json" \
  > "$LOGS/prefetch-debs.log" 2>&1 \
  || { cat "$LOGS/prefetch-debs.log" >&2; die "falló el prefetch de .deb"; }

echo "== [$ARCH] construir derivaciones v4 reales del flake privado"
: > "$OUT_DIR/built-seeds.tsv"
FLAKE_DIR="$INPUT_DIR/flake"
for sel in $CACHE_SEEDS; do
  attr=$(python3 - "$FLAKE_DIR/catalog.json" "$sel" <<'PY'
import json, sys
c = json.load(open(sys.argv[1], encoding="utf-8"))
sel = sys.argv[2]
pkgs = c.get("packages") or {}
if sel in pkgs:
    print(sel)
else:
    for a, p in pkgs.items():
        if isinstance(p, dict) and p.get("aptName") == sel:
            print(a); break
PY
)
  [ -n "$attr" ] || die "no se resolvió el attr de $sel"
  out=$(timeout -k 30 1800 nix --extra-experimental-features 'nix-command flakes' \
      build --no-link --keep-going --print-out-paths \
      --option substituters '' --option require-sigs false \
      "path:$FLAKE_DIR#packages.$SYSTEM.$attr" \
      2> "$LOGS/build-$attr.log") \
    || { tail -n 80 "$LOGS/build-$attr.log" >&2; die "falló nix build de $attr"; }
  out=$(printf '%s\n' "$out" | tail -n 1)
  [ -n "$out" ] && [ -e "$out" ] || die "sin salida construida para $attr"
  printf '%s\t%s\n' "$attr" "$out" >> "$OUT_DIR/built-seeds.tsv"
  echo "PASS build $attr out=$out"
done

echo "== [$ARCH] cierre de referencias runtime de lo construido"
mapfile -t built_outs < <(cut -f2 "$OUT_DIR/built-seeds.tsv")
[ ${#built_outs[@]} -gt 0 ] || die "sin outputs construidos"
nix-store --query --requisites "${built_outs[@]}" \
  | sort -u > "$OUT_DIR/runtime-requisites.txt" \
  || die "falló nix-store --query --requisites"

echo "== [$ARCH] reunir paths, firmar y exportar binary cache privada"
python3 - "$OUT_DIR" "$INPUT_DIR/flake/catalog.json" \
    "$INPUT_DIR/convert/packages.json" "$INPUT_DIR/scripts/gen-flake.py" \
    "$NIX_STORE_DIR" <<'PY' > "$OUT_DIR/paths-to-cache.txt" \
  || die "no se pudieron reunir los paths de la cache"
import importlib.util, json, os, sys
from pathlib import Path
out_dir, catalog_path, packages_path, gen_flake_path, store_dir = sys.argv[1:6]
spec = importlib.util.spec_from_file_location("gen_flake_cache", gen_flake_path)
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
conv = json.load(open(packages_path, encoding="utf-8"))
closure = []
for line in open(os.path.join(out_dir, "closure-packages.tsv"), encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) >= 6:
        closure.append(parts)
seed_info = json.load(open(os.path.join(out_dir, "cache-seeds.json"), encoding="utf-8"))
build_only = set(seed_info["buildOnlyDebs"])
paths = []
def add(p):
    if p and p not in paths:
        paths.append(p)
# outputs de paquetes construidos (no build-only)
for attr, apt, rv, out_path, drv_path, pub_drv in closure:
    if attr in build_only:
        continue
    if os.path.exists(os.path.join(store_dir, Path(out_path).name)):
        add(out_path)
# outputs de las seeds construidas (wrappers vim/neovim incluidos)
for line in open(os.path.join(out_dir, "built-seeds.tsv"), encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 2:
        add(parts[1])
# cierre de referencias runtime real de lo construido
for line in open(os.path.join(out_dir, "runtime-requisites.txt"), encoding="utf-8"):
    p = line.strip()
    if p:
        add(p)
# .deb fijados de TODO el cierre (incluye build-only)
for apt in seed_info["debAptNames"]:
    pkg = conv[apt]
    safe = pkg["version"].replace(":", "_").replace("~", "_")
    name = f"termux-{pkg['pname']}-{safe}-{pkg['arch']}.deb"
    p = gen.fixed_flat_path(name, pkg["sha256"], store_dir)
    if os.path.exists(os.path.join(store_dir, Path(p).name)):
        add(p)
    else:
        sys.stderr.write(f"AVISO: falta .deb prefetched {p}\n")
for p in sorted(paths):
    print(p)
print(f"paths={len(paths)}", file=sys.stderr)
PY

mapfile -t sign_paths < "$OUT_DIR/paths-to-cache.txt"
[ ${#sign_paths[@]} -gt 0 ] || die "sin paths para la cache"
echo "== [$ARCH] firmar ${#sign_paths[@]} paths con clave privada de cache"
nix store sign --key-file "$INPUT_DIR/cache-secret.key" "${sign_paths[@]}" \
  > "$LOGS/sign.log" 2>&1 \
  || { tail -n 60 "$LOGS/sign.log" >&2; die "falló nix store sign"; }
echo "== [$ARCH] nix copy a binary cache file://$CACHE_DIR"
nix copy --to "file://$CACHE_DIR" "${sign_paths[@]}" \
  > "$LOGS/copy.log" 2>&1 \
  || { tail -n 60 "$LOGS/copy.log" >&2; die "falló nix copy a la cache"; }
echo "== [$ARCH] verificar firmas de la cache"
nix store verify --store "file://$CACHE_DIR" --all --sigs-needed 1 \
  --trusted-public-keys "$(cat "$INPUT_DIR/cache-public.key")" \
  > "$LOGS/verify-cache.log" 2>&1 \
  || { cat "$LOGS/verify-cache.log" >&2; die "la cache no verifica firmas"; }

echo "== [$ARCH] informe de construcción"
python3 - "$OUT_DIR" "$INPUT_DIR/flake/catalog.json" "$ARCH" "$SYSTEM" \
    "$CACHE_SEEDS" "$BUILD_ONLY_DEBS" <<'PY'
import json, sys
from pathlib import Path
out_dir, catalog_path, arch, system, seeds, build_only = sys.argv[1:7]
out = Path(out_dir)
cache = out / "binary-cache"
infos = sorted(cache.glob("*.narinfo"))
nars = sorted((cache / "nar").glob("*")) if (cache / "nar").is_dir() else []
built = {}
for line in (out / "built-seeds.tsv").read_text(encoding="utf-8").splitlines():
    parts = line.split("\t")
    if len(parts) == 2:
        built[parts[0]] = {"outPath": parts[1], "name": Path(parts[1]).name}
prefetch = json.loads((out / "prefetch-debs.json").read_text())
seed_info = json.loads((out / "cache-seeds.json").read_text())
catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
contract = catalog.get("recipeV4Contract") or {}
report = {
    "schema": 1,
    "kind": "termux-nix-recipe-v4-private-cache",
    "privateOnly": True,
    "published": False,
    "arch": arch,
    "system": system,
    "seeds": seeds.split(),
    "buildOnlyDebs": build_only.split(),
    "closurePackages": len(seed_info["closure"]),
    "builtSeeds": built,
    "cacheNarinfos": len(infos),
    "cacheNarFiles": len(nars),
    "cacheBytes": sum(p.stat().st_size for p in cache.rglob("*") if p.is_file()),
    "prefetch": {k: prefetch[k] for k in ("packages", "ok", "failed", "bytes")},
    "catalogId": (catalog.get("provenance") or {}).get("catalogId", ""),
    "toolchainId": contract.get("toolchainId") or "",
    "toolchainDigest": contract.get("toolchainDigest") or "",
}
(out / "build-report.json").write_text(
    json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps({k: report[k] for k in (
    "arch", "closurePackages", "cacheNarinfos", "cacheNarFiles",
    "cacheBytes", "catalogId", "toolchainId")}, indent=2, sort_keys=True))
PY
echo "RESULTADO: PASS cache privada Recipe v4 $ARCH"
