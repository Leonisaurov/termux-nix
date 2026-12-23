#!/usr/bin/env bash
# Descarga los artefactos publicados necesarios para auditar retención de
# referencias con scripts/audit-retention.py: agregador vigente, índices de
# snapshots retenidos, pins (repo + assets pin-*.json) e índices narinfo
# archivados de los snapshots fijados por pins y de los inputs del agregador.
#
# Uso: ci/audit-retention-download.sh DEST [REPO]
# Códigos: 0 listo para auditar; 3 SKIP honesto (agregador aún no publicado,
# red/rate limit); 1 FAIL (asset esperado ausente 404/410 o dato inválido).
set -euo pipefail

dest=${1:?falta DEST}
repo=${2:-${FLAKE_REMOTE_REPO:-${GITHUB_REPOSITORY:-Leonisaurov/termux-nix}}}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tag=catalog-snapshots
rm -rf "$dest"
mkdir -p "$dest/narinfo" "$dest/pins"

download_probe() { # name dest [tag] -> 0 ok |1 404/410 |2 red/otro
    local name=$1 out=$2 rtag=${3:-$tag} code
    mkdir -p "$(dirname "$out")"
    rm -f "$out"
    code=$(curl -sSL --retry 2 --retry-delay 5 --connect-timeout 20 \
        --max-time 300 -o "$out" -w '%{http_code}' \
        "https://github.com/$repo/releases/download/$rtag/$name" \
        2>/dev/null || true)
    if [ "$code" = "200" ] && [ -s "$out" ]; then
        return 0
    fi
    rm -f "$out"
    if [ "$code" = "404" ] || [ "$code" = "410" ]; then
        return 1
    fi
    return 2
}

rc=0
download_probe "termux-multiarch-latest.json" "$dest/termux-multiarch-latest.json" \
    || rc=$?
if [ "$rc" -eq 1 ]; then
    echo "SKIP: termux-multiarch-latest.json aún no publicado (HTTP 404/410)"
    exit 3
elif [ "$rc" -eq 2 ]; then
    echo "SKIP: descarga de termux-multiarch-latest.json omitida por red/rate limit"
    exit 3
fi
for arch in x86_64 aarch64; do
    rc=0
    download_probe "snapshots-$arch.json" "$dest/snapshots-$arch.json" || rc=$?
    if [ "$rc" -eq 1 ]; then
        echo "FAIL: snapshots-$arch.json esperado ausente (HTTP 404/410)" >&2
        exit 1
    elif [ "$rc" -eq 2 ]; then
        echo "SKIP: descarga de snapshots-$arch.json omitida por red/rate limit"
        exit 3
    fi
done

# Pins remotos (assets pin-*.json) además de pins/*.json versionados en el repo.
# Se escanean todos los Releases de metadatos referenciados por los índices
# de snapshots (catalog-snapshots y, si aplica, catalog-snapshots-2 por B13/B14).
if [ -z "${GH_TOKEN:-}" ] || ! command -v gh >/dev/null 2>&1; then
    echo "SKIP: sin GH_TOKEN/gh; no se puede verificar si hay pins remotos pin-*.json" >&2
    exit 3
fi
pin_tags=("$tag")
while IFS= read -r rtag; do
    [ -n "$rtag" ] || continue
    seen_tag=0
    for existing in "${pin_tags[@]}"; do
        [ "$existing" = "$rtag" ] && seen_tag=1
    done
    [ "$seen_tag" -eq 0 ] && pin_tags+=("$rtag")
done < <(python3 - "$dest" <<'PY'
import json, sys
from pathlib import Path
dest = Path(sys.argv[1])
for arch in ("x86_64", "aarch64"):
    try:
        doc = json.loads((dest / f"snapshots-{arch}.json").read_text())
    except Exception:
        continue
    for e in doc.get("snapshots") or []:
        if isinstance(e, dict) and e.get("release"):
            print(e["release"])
PY
)
for pin_tag in "${pin_tags[@]}"; do
    api_out=$dest/release-assets-$pin_tag.txt
    api_err=$dest/gh-api.err
    if ! gh api "repos/$repo/releases/tags/$pin_tag" --jq '.assets[].name' \
            > "$api_out" 2> "$api_err"; then
        if grep -qiE 'HTTP 404|Not Found' "$api_err"; then
            echo "FAIL: Release $pin_tag inexistente al listar pins remotos (HTTP 404)" >&2
            exit 1
        fi
        echo "SKIP: no se pudo listar assets de $pin_tag por red/rate limit: $(head -n 1 "$api_err" | cut -c1-200)"
        exit 3
    fi
    pin_names=$(grep -E '^pin-.*\.json$' "$api_out" || true)
    for name in $pin_names; do
        rc=0
        download_probe "$name" "$dest/pins/${name#pin-}" "$pin_tag" || rc=$?
        if [ "$rc" -eq 1 ]; then
            echo "FAIL: $name listado en el Release $pin_tag pero ausente (HTTP 404/410)" >&2
            exit 1
        elif [ "$rc" -eq 2 ]; then
            echo "SKIP: descarga de $name omitida por red/rate limit"
            exit 3
        fi
    done
done

# Agregadores inmutables fijados por pins: se descargan y verifican contra
# sha256/tamaño del pin; la auditoría exige que todo pin de agregador vigente
# tenga su documento retenido (fail-closed). Se extrae remote-flake.json.
mkdir -p "$dest/aggregators"
python3 - "$dest/pins" "$root/pins" <<'PY' > "$dest/pinned-aggregators.tsv"
import json, sys
from pathlib import Path
dest_pins, repo_pins = Path(sys.argv[1]), Path(sys.argv[2])
paths = []
if repo_pins.is_dir():
    paths.extend(sorted(repo_pins.glob("*.json")))
paths.extend(sorted(dest_pins.glob("*.json")))
seen = {}
for path in paths:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        continue
    if not isinstance(doc, dict):
        continue
    agg = doc.get("aggregator")
    if not isinstance(agg, dict) or not agg.get("id"):
        continue
    aid = str(agg.get("id"))
    sha = str(agg.get("sha256") or "")
    size = agg.get("size")
    url = str(agg.get("url") or "")
    rtag = "catalog-snapshots"
    marker = "/releases/download/"
    if marker in url:
        tail = url.split(marker, 1)[1]
        if "/" in tail and tail.split("/", 1)[0]:
            rtag = tail.split("/", 1)[0]
    if aid in seen:
        if seen[aid][0] != sha or seen[aid][1] != size:
            sys.exit(f"pin de agregador incoherente para {aid}")
        continue
    seen[aid] = (sha, size)
    print(f"{aid}\t{sha}\t{size if isinstance(size, int) else ''}\t{rtag}")
PY
while IFS=$'\t' read -r aid sha size agg_tag; do
    [ -n "$aid" ] || continue
    [ -n "$agg_tag" ] || agg_tag=$tag
    out_json="$dest/aggregators/$aid.json"
    [ -s "$out_json" ] && continue
    tar_path="$dest/aggregators/$aid.tar.gz"
    rc=0
    download_probe "termux-multiarch-$aid.tar.gz" "$tar_path" "$agg_tag" || rc=$?
    if [ "$rc" -eq 1 ]; then
        echo "FAIL: agregador fijado termux-multiarch-$aid.tar.gz ausente (HTTP 404/410)" >&2
        exit 1
    elif [ "$rc" -eq 2 ]; then
        echo "SKIP: descarga de termux-multiarch-$aid.tar.gz omitida por red/rate limit"
        exit 3
    fi
    got_sha=$(sha256sum "$tar_path" | awk '{print $1}')
    if [ -n "$sha" ] && [ "$got_sha" != "$sha" ]; then
        echo "FAIL: sha256 del agregador $aid no coincide con el pin" >&2
        exit 1
    fi
    if [ -n "$size" ]; then
        got_size=$(stat -c %s "$tar_path")
        if [ "$got_size" != "$size" ]; then
            echo "FAIL: tamaño del agregador $aid no coincide con el pin" >&2
            exit 1
        fi
    fi
    tar -xOzf "$tar_path" ./remote-flake.json > "$out_json.tmp" 2>/dev/null \
        || tar -xOzf "$tar_path" remote-flake.json > "$out_json.tmp" 2>/dev/null \
        || {
            rm -f "$out_json.tmp"
            echo "FAIL: agregador $aid sin remote-flake.json" >&2
            exit 1
        }
    python3 - "$out_json.tmp" "$aid" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
if doc.get("id") != sys.argv[2]:
    sys.exit(f"id del agregador extraído no coincide: {doc.get('id')} != {sys.argv[2]}")
PY
    mv -f "$out_json.tmp" "$out_json"
    rm -f "$tar_path"
done < "$dest/pinned-aggregators.tsv"

# Snapshots cuyo índice narinfo es obligatorio para la auditoría: pins
# vigentes, inputs del agregador vigente y de los agregadores fijados por pin
# (ambas arquitecturas).
python3 - "$dest/pins" "$root/pins" "$dest/termux-multiarch-latest.json" \
    "$root/scripts" "$dest/aggregators" "$dest" <<'PY' > "$dest/required-sids.txt"
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[4])
import remote_flake_lib as rfl
dest_pins, repo_pins = Path(sys.argv[1]), Path(sys.argv[2])
audit_dir = Path(sys.argv[6])
release_by_sid = {}
for arch in rfl.SUPPORTED_ARCHES:
    try:
        idx = json.loads((audit_dir / f"snapshots-{arch}.json").read_text())
    except Exception:
        continue
    for e in idx.get("snapshots") or []:
        if isinstance(e, dict) and e.get("snapshot"):
            release_by_sid[(arch, e["snapshot"])] = e.get("release") or "catalog-snapshots"
def rtag(arch, sid):
    return release_by_sid.get((arch, sid), "catalog-snapshots")
pathspec = []
if repo_pins.is_dir():
    pathspec.extend(sorted(repo_pins.glob("*.json")))
pathspec.extend(sorted(dest_pins.glob("*.json")))
docs = rfl.load_pins(pathspec)
seen = set()
for arch in rfl.SUPPORTED_ARCHES:
    for sid in rfl.active_pin_sids(docs, arch):
        if (arch, sid) not in seen:
            print(f"{arch}\t{sid}\t{rtag(arch, sid)}"); seen.add((arch, sid))
agg_docs = []
latest = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
agg_docs.append(latest)
agg_dir = Path(sys.argv[5])
if agg_dir.is_dir():
    for path in sorted(agg_dir.glob("*.json")):
        agg_docs.append(json.loads(path.read_text(encoding="utf-8")))
for agg in agg_docs:
    sids = rfl.aggregator_sids(agg)
    for arch in rfl.SUPPORTED_ARCHES:
        sid = sids[arch]
        if (arch, sid) not in seen:
            print(f"{arch}\t{sid}\t{rtag(arch, sid)}"); seen.add((arch, sid))
PY
while IFS=$'\t' read -r arch sid rtag; do
    [ -n "$arch" ] || continue
    [ -n "$rtag" ] || rtag=$tag
    name="narinfo-index-$arch-$sid.tar.gz"
    rc=0
    download_probe "$name" "$dest/narinfo/$name" "$rtag" || rc=$?
    if [ "$rc" -eq 1 ]; then
        echo "FAIL: $name esperado para snapshot retenido $arch/$sid ausente (HTTP 404/410)" >&2
        exit 1
    elif [ "$rc" -eq 2 ]; then
        echo "SKIP: descarga de $name omitida por red/rate limit"
        exit 3
    fi
done < "$dest/required-sids.txt"
echo "artefactos de auditoría descargados en $dest"
