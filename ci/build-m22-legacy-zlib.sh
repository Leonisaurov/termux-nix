#!/usr/bin/env bash
# Construye el fixture S2 legacy zlib 1.3.2 (dos arquitecturas por invocación)
# en un runner Linux con Nix 2.36, store lógico de Termux y prefijo falso.
# Se usa solo para el gate M22.3 (dos versiones reales de un paquete S2);
# no toca el catálogo principal ni el flake publicado de Pages.
#
# Requiere el entorno que prepara .github/workflows/m22-legacy-zlib.yml:
#   ARCH, PREFIX, NIX_STORE_DIR, NIX_STATE_DIR, NIX_LOG_DIR, NIX_CONF_DIR,
#   PATCHELF_HOST, WORK
# Salida: $WORK/flake-$ARCH/, $WORK/bundle-$ARCH.json
set -euo pipefail

: "${ARCH:?falta ARCH}" "${PREFIX:?falta PREFIX}" "${WORK:?falta WORK}"
: "${NIX_STORE_DIR:?falta NIX_STORE_DIR}" "${NIX_CONF_DIR:?falta NIX_CONF_DIR}"
NIX_STATE_DIR=${NIX_STATE_DIR:?falta NIX_STATE_DIR}
NIX_LOG_DIR=${NIX_LOG_DIR:?falta NIX_LOG_DIR}
REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FIXTURE_DIR=$REPO_ROOT/examples/m22/legacy-zlib
[ -f "$FIXTURE_DIR/packages-$ARCH.json" ] || {
    echo "falta $FIXTURE_DIR/packages-$ARCH.json" >&2; exit 1; }
[ -f "$FIXTURE_DIR/recipe.json" ] || {
    echo "falta $FIXTURE_DIR/recipe.json" >&2; exit 1; }

note() { echo "m22-legacy[$ARCH]: $*" >&2; }

# 1) .deb archivado con sha256 fijado y path de fuente exacto de gen-flake.
deb_url=$(python3 - "$FIXTURE_DIR/packages-$ARCH.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["zlib"]["url"])
PY
)
deb_sha=$(python3 - "$FIXTURE_DIR/packages-$ARCH.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["zlib"]["sha256"])
PY
)
deb="$WORK/termux-zlib-1.3.2-$ARCH.deb"
mkdir -p "$WORK"
curl -fsSL --retry 3 --connect-timeout 20 -o "$deb" "$deb_url"
got=$(sha256sum "$deb" | awk '{print $1}')
[ "$got" = "$deb_sha" ] || {
    echo "sha256 del .deb legacy no coincide: $got != $deb_sha" >&2; exit 1; }
note "deb legacy verificado sha256=$got"

expected_src=$(python3 - "$REPO_ROOT/scripts/gen-flake.py" \
    "$FIXTURE_DIR/packages-$ARCH.json" "$ARCH" <<'PY'
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("gf", sys.argv[1])
gf = importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
pkgs = json.load(open(sys.argv[2]))
system = f"{sys.argv[3]}-android"
drvs = gf.reconstruct(pkgs, system)
print(drvs["zlib"]["input_src"])
PY
)
add_deb_to_store() {
    local out
    out=$(nix-store --add-fixed sha256 "$deb")
    [ "$out" = "$expected_src" ] || {
        echo "path de fuente .deb inesperado: $out != $expected_src" >&2
        exit 1
    }
    printf '%s\n' "$out"
}
src_path=$(add_deb_to_store)
note "fuente .deb en store: $src_path"

# 2) Flake fixture (S1 zlib 1.3.2 + S2 legacy) determinista.
flake="$WORK/flake-$ARCH"
rm -rf "$flake"
python3 "$REPO_ROOT/scripts/gen-flake.py" \
    --packages-json "$FIXTURE_DIR/packages-$ARCH.json" \
    --arch "$ARCH" \
    --out-dir "$flake" \
    --generated "2026-12-22T00:00:00Z" \
    --report "$WORK/flake-report-$ARCH.json" \
    --s2-packages "$FIXTURE_DIR/recipe.json" >/dev/null
python3 - "$flake" "$ARCH" <<'PY'
import json, sys
from pathlib import Path
flake, arch = Path(sys.argv[1]), sys.argv[2]
s2 = json.loads((flake / "s2-packages.json").read_text())
pkgs = s2.get("packages") or {}
if "s2-zlib-legacy" not in pkgs:
    raise SystemExit(f"flake fixture sin s2-zlib-legacy: {list(pkgs)}")
for attr, pkg in pkgs.items():
    if pkg.get("arch") != arch or pkg.get("system") != f"{arch}-android":
        raise SystemExit(f"arch/system inesperado para {attr}: {pkg.get('arch')}/{pkg.get('system')}")
    if pkg.get("version") != "1.3.2":
        raise SystemExit(f"versión legacy inesperada para {attr}: {pkg.get('version')}")
cat = json.loads((flake / "catalog.json").read_text())
if "zlib" not in (cat.get("packages") or {}):
    raise SystemExit("flake fixture sin S1 zlib")
print(f"fixture flake OK: S2={pkgs['s2-zlib-legacy']['outPath']}")
PY

# 3) Construcción reproducible (dos stores/estados independientes).
build_once() { # store_target state_dir log_dir tag
    local store_target=$1 state_dir=$2 log_dir=$3 tag=$4
    local env_store="NIX_STORE_DIR=$store_target"
    rm -rf "$state_dir" "$log_dir"
    mkdir -p "$state_dir" "$log_dir" "$store_target"
    env NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        nix-store --init
    local new_src
    new_src=$(NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        nix-store --add-fixed sha256 "$deb")
    [ "$new_src" = "$expected_src" ] || {
        echo "store $tag: fuente .deb en path inesperado $new_src" >&2; exit 1; }
    local s1_out s2_out
    s1_out=$(NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        timeout 600 nix build --no-link --print-out-paths \
        --option substitute false --option substituters '' \
        "path:$flake#packages.$ARCH-android.zlib")
    local expected_s1
    expected_s1=$(python3 - "$flake/s2-packages.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print(d["packages"]["s2-zlib-legacy"]["originOutPath"])
PY
    )
    [ "$s1_out" = "$expected_s1" ] || {
        echo "store $tag: S1 outPath $s1_out != $expected_s1" >&2; exit 1; }
    local expected_s2
    expected_s2=$(python3 - "$flake/s2-packages.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print(d["packages"]["s2-zlib-legacy"]["outPath"])
PY
    )
    [ ! -e "$expected_s2" ] || {
        echo "store $tag: outPath S2 legacy ya existía antes del build: $expected_s2" >&2
        exit 1; }
    s2_out=$(NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        timeout 600 nix build --no-link --print-out-paths \
        --option substitute false --option substituters '' \
        "path:$flake#packages.$ARCH-android.s2-zlib-legacy")
    [ "$s2_out" = "$expected_s2" ] || {
        echo "store $tag: S2 outPath $s2_out != $expected_s2" >&2; exit 1; }
    local drv
    drv=$(NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        nix eval --raw "path:$flake#packages.$ARCH-android.s2-zlib-legacy.drvPath")
    NIX_STORE_DIR="$store_target" NIX_STATE_DIR="$state_dir" \
        NIX_LOG_DIR="$log_dir" NIX_CONF_DIR="$NIX_CONF_DIR" \
        python3 "$REPO_ROOT/scripts/s2-verify.py" \
        --s2-packages-json "$flake/s2-packages.json" \
        --attr s2-zlib-legacy \
        --out-path "$s2_out" \
        --drv-path "$drv" \
        --prefix "$PREFIX" \
        --classify-script "$REPO_ROOT/scripts/classify-autonomy.py" \
        --require-class autonomous \
        --report-out "$WORK/verify-$ARCH-$tag.json"
    printf '%s\n' "$s2_out"
}

# En la primera pasada el store es el principal del workflow; después se
# aparta y la segunda pasada usa un store nuevo limpio.
store1="$WORK/store-run1-$ARCH"
rm -rf "$store1"
if [ -d "$PREFIX/nix/store" ]; then
    mv "$PREFIX/nix/store" "$store1"
fi
s2_out1=$(build_once "$PREFIX/nix/store" \
    "$WORK/state1-$ARCH" "$WORK/log1-$ARCH" run1)
mv "$PREFIX/nix/store" "$store1"
s2_out2=$(build_once "$PREFIX/nix/store" \
    "$WORK/state2-$ARCH" "$WORK/log2-$ARCH" run2)
# El store activo queda con la segunda construcción (idéntica) para publicar.
chmod -R u+w "$store1" 2>/dev/null || true
rm -rf "$store1"

python3 - "$WORK/verify-$ARCH-run1.json" "$WORK/verify-$ARCH-run2.json" \
    "$WORK/repro-$ARCH.json" "$ARCH" "$flake/s2-packages.json" <<'PY'
import json, sys
first = json.load(open(sys.argv[1]))
second = json.load(open(sys.argv[2]))
arch = sys.argv[4]
s2 = json.load(open(sys.argv[5]))["packages"]["s2-zlib-legacy"]
fields = ("outPath", "drvPath", "narHash", "class", "references",
          "recipeHash", "transformHash", "scriptSha256", "hostTools")
diffs = [f for f in fields if first.get(f) != second.get(f)]
if diffs:
    raise SystemExit(f"fixture legacy no reproducible: difieren {diffs}")
if first.get("outPath") != s2.get("outPath"):
    raise SystemExit("verify outPath difiere de s2-packages.json")
if first.get("class") != "autonomous":
    raise SystemExit(f"clase inesperada: {first.get('class')!r}")
doc = {
    "schema": 1,
    "mode": "m22-legacy-zlib",
    "arch": arch,
    "name": "s2-zlib-legacy",
    "origin": "zlib",
    "version": "1.3.2",
    "builds": 2,
    "independentStores": True,
    "reproducible": True,
    "outPath": first["outPath"],
    "originOutPath": s2["originOutPath"],
    "drvPath": first["drvPath"],
    "narHash": first["narHash"],
    "class": first["class"],
    "references": first.get("references", []),
    "recipeHash": first.get("recipeHash"),
    "transformHash": first.get("transformHash"),
    "scriptSha256": first.get("scriptSha256"),
    "hostTools": first.get("hostTools"),
}
json.dump(doc, open(sys.argv[3], "w"), indent=2, sort_keys=True)
open(sys.argv[3], "a").write("\n")
print(json.dumps({"arch": arch, "outPath": first["outPath"],
                  "narHash": first["narHash"], "reproducible": True}))
PY

# 4) Bundle para publicación (sin secretos).
python3 - "$WORK/bundle-$ARCH.json" "$flake" "$ARCH" "$WORK/repro-$ARCH.json" <<'PY'
import json, sys
from pathlib import Path
out, flake, arch, repro_file = sys.argv[1:5]
repro = json.load(open(repro_file))
bundle = {
    "schema": 1,
    "arch": arch,
    "flakeDir": str(Path(flake).resolve()),
    "s1OutPath": repro["originOutPath"],
    "s2OutPath": repro["outPath"],
    "version": "1.3.2",
    "reproducible": repro,
}
json.dump(bundle, open(out, "w"), indent=2, sort_keys=True)
open(out, "a").write("\n")
PY
note "fixture construido y verificado: $(cat "$WORK/repro-$ARCH.json" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["outPath"])')"
