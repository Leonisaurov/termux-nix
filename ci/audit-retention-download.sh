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

download_probe() { # name dest -> 0 ok |1 404/410 |2 red/otro
    local name=$1 out=$2 code
    mkdir -p "$(dirname "$out")"
    rm -f "$out"
    code=$(curl -sSL --retry 2 --retry-delay 5 --connect-timeout 20 \
        --max-time 300 -o "$out" -w '%{http_code}' \
        "https://github.com/$repo/releases/download/$tag/$name" \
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
if [ -z "${GH_TOKEN:-}" ] || ! command -v gh >/dev/null 2>&1; then
    echo "SKIP: sin GH_TOKEN/gh; no se puede verificar si hay pins remotos pin-*.json" >&2
    exit 3
fi
api_out=$dest/release-assets.txt
api_err=$dest/gh-api.err
if ! gh api "repos/$repo/releases/tags/$tag" --jq '.assets[].name' \
        > "$api_out" 2> "$api_err"; then
    if grep -qiE 'HTTP 404|Not Found' "$api_err"; then
        echo "FAIL: Release $tag inexistente al listar pins remotos (HTTP 404)" >&2
        exit 1
    fi
    echo "SKIP: no se pudo listar assets de $tag por red/rate limit: $(head -n 1 "$api_err" | cut -c1-200)"
    exit 3
fi
pin_names=$(grep -E '^pin-.*\.json$' "$api_out" || true)
for name in $pin_names; do
    rc=0
    download_probe "$name" "$dest/pins/${name#pin-}" || rc=$?
    if [ "$rc" -eq 1 ]; then
        echo "FAIL: $name listado en el Release pero ausente (HTTP 404/410)" >&2
        exit 1
    elif [ "$rc" -eq 2 ]; then
        echo "SKIP: descarga de $name omitida por red/rate limit"
        exit 3
    fi
done

# Snapshots cuyo índice narinfo es obligatorio para la auditoría: pins
# vigentes e inputs del agregador vigente (ambas arquitecturas).
python3 - "$dest/pins" "$root/pins" "$dest/termux-multiarch-latest.json" \
    "$root/scripts" <<'PY' > "$dest/required-sids.txt"
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[4])
import remote_flake_lib as rfl
dest_pins, repo_pins = Path(sys.argv[1]), Path(sys.argv[2])
pathspec = []
if repo_pins.is_dir():
    pathspec.extend(sorted(repo_pins.glob("*.json")))
pathspec.extend(sorted(dest_pins.glob("*.json")))
docs = rfl.load_pins(pathspec)
seen = set()
for arch in rfl.SUPPORTED_ARCHES:
    for sid in rfl.active_pin_sids(docs, arch):
        if (arch, sid) not in seen:
            print(f"{arch}\t{sid}"); seen.add((arch, sid))
latest = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
sids = rfl.aggregator_sids(latest)
for arch in rfl.SUPPORTED_ARCHES:
    sid = sids[arch]
    if (arch, sid) not in seen:
        print(f"{arch}\t{sid}"); seen.add((arch, sid))
PY
while IFS=$'\t' read -r arch sid; do
    [ -n "$arch" ] || continue
    name="narinfo-index-$arch-$sid.tar.gz"
    rc=0
    download_probe "$name" "$dest/narinfo/$name" || rc=$?
    if [ "$rc" -eq 1 ]; then
        echo "FAIL: $name esperado para snapshot retenido $arch/$sid ausente (HTTP 404/410)" >&2
        exit 1
    elif [ "$rc" -eq 2 ]; then
        echo "SKIP: descarga de $name omitida por red/rate limit"
        exit 3
    fi
done < "$dest/required-sids.txt"
echo "artefactos de auditoría descargados en $dest"
