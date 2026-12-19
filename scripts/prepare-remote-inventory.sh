#!/usr/bin/env bash
# Prepara una sola descarga del inventario remoto de paths publicados para
# build-catalog.sh (M21/perf):
#   1. si Pages sirve inventory.json + .sig, verifica la firma Ed25519 con
#      keys/catalog-metadata.pub.pem y la estructura; sale con ese inventario;
#   2. si aún no existe (HTTP 404 en el rollout), usa el índice narinfo del
#      Release ($TAG) y lo ata al manifest.json firmado de Pages: verifica la
#      firma del manifest, extrae narinfos, recalcula el inventario y exige
#      index_sha256 == manifest.index_sha256.
# Distingue ausencia (404 -> fallback) de error de red/HTTP 5xx (falla).
#
# Uso: prepare-remote-inventory.sh --arch ARCH --out-dir DIR
#        [--pages-url URL] [--tag TAG] [--repo OWNER/REPO] [--pubkey FILE]
# Escribe en DIR: inventory-<arch>.json (y .sig si vino firmado),
#   inventory-source-<arch>.json con el origen y hashes para trazabilidad.
set -euo pipefail

ARCH=''
OUT_DIR=''
PAGES_URL=''
TAG=${TAG:-catalog-cache}
REPO=${REPO:-${GITHUB_REPOSITORY:-}}
PUBKEY=''

die() { echo "prepare-remote-inventory: $*" >&2; exit 1; }
note() { echo "prepare-remote-inventory: $*" >&2; }

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) ARCH=${2-}; shift 2 ;;
    --out-dir) OUT_DIR=${2-}; shift 2 ;;
    --pages-url) PAGES_URL=${2-}; shift 2 ;;
    --tag) TAG=${2-}; shift 2 ;;
    --repo) REPO=${2-}; shift 2 ;;
    --pubkey) PUBKEY=${2-}; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "argumento desconocido: $1" ;;
  esac
done

case "$ARCH" in x86_64|aarch64) ;; *) die "arch inválida: $ARCH" ;; esac
[ -n "$OUT_DIR" ] || die "falta --out-dir"
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
[ -n "$PUBKEY" ] || PUBKEY=$ROOT/keys/catalog-metadata.pub.pem
[ -f "$PUBKEY" ] || die "falta la clave pública: $PUBKEY"
[ -n "$REPO" ] || REPO=Leonisaurov/termux-nix
if [ -z "$PAGES_URL" ]; then
  owner=${REPO%%/*}
  name=${REPO#*/}
  PAGES_URL="https://$(printf '%s' "$owner" | tr 'A-Z' 'a-z').github.io/$name"
fi
PAGES_URL=${PAGES_URL%/}
mkdir -p "$OUT_DIR"
OUT_DIR=$(cd "$OUT_DIR" && pwd)
WORK=$(mktemp -d -p "$OUT_DIR" .inv.XXXXXX)
trap 'rm -rf "$WORK"' EXIT

HTTP_REQUESTS=0
HTTP_CODE=000
# http_get URL DEST -> deja el código HTTP en HTTP_CODE (return 2 si red)
http_get() {
  local url=$1 dest=$2 code err rc=0
  HTTP_REQUESTS=$((HTTP_REQUESTS + 1))
  err=$WORK/curl.err
  : > "$err"
  code=$(curl -sS -L --retry 3 --retry-delay 2 --retry-all-errors \
    --connect-timeout 15 --max-time 120 -o "$dest" -w '%{http_code}' \
    "$url" 2>"$err") || rc=$?
  if [ "$rc" -ne 0 ]; then
    note "error de red/descarga en $url: $(tr '\n' ' ' < "$err" | head -c 300)"
    HTTP_CODE=000
    return 2
  fi
  HTTP_CODE=$code
}

verify_sig() { # file sig pubkey label
  openssl pkeyutl -verify -pubin -inkey "$3" -rawin -in "$1" \
    -sigfile "$2" >/dev/null 2>&1 \
    || die "firma Ed25519 inválida para $4"
}

# 1) Inventario firmado servido por Pages.
inv_local=$OUT_DIR/inventory-$ARCH.json
inv_sig_local=$OUT_DIR/inventory-$ARCH.json.sig
src_meta=$OUT_DIR/inventory-source-$ARCH.json
rm -f "$inv_local" "$inv_sig_local" "$src_meta"

http_get "$PAGES_URL/cache/$ARCH/inventory.json" "$WORK/pages-inventory.json" || exit 2
code=$HTTP_CODE
if [ "$code" = 200 ]; then
  http_get "$PAGES_URL/cache/$ARCH/inventory.json.sig" "$WORK/pages-inventory.json.sig" || exit 2
  code_sig=$HTTP_CODE
  if [ "$code_sig" = 200 ]; then
    verify_sig "$WORK/pages-inventory.json" "$WORK/pages-inventory.json.sig" "$PUBKEY" "inventory.json"
    python3 "$SCRIPT_DIR/cache-inventory.py" verify \
      --inventory "$WORK/pages-inventory.json" \
      --sig "$WORK/pages-inventory.json.sig" --pubkey "$PUBKEY" \
      --arch "$ARCH" >/dev/null \
      || die "inventario de Pages inválido"
    cp "$WORK/pages-inventory.json" "$inv_local"
    cp "$WORK/pages-inventory.json.sig" "$inv_sig_local"
    python3 - "$src_meta" "$ARCH" "$inv_local" "$PAGES_URL" "$HTTP_REQUESTS" <<'PY'
import json, sys
from pathlib import Path
out, arch, inv, pages, requests = sys.argv[1:6]
doc = json.loads(Path(inv).read_text())
Path(out).write_text(json.dumps({
    "schema": 1, "arch": arch, "source": "pages-signed-inventory",
    "inventory": Path(inv).name, "signed": True,
    "index_sha256": doc["index_sha256"], "count": doc["count"],
    "pages_url": pages, "http_requests": int(requests),
}, indent=2, sort_keys=True) + "\n")
PY
    note "inventario firmado de Pages: $inv_local (${HTTP_REQUESTS} peticiones)"
    exit 0
  elif [ "$code_sig" != 404 ]; then
    die "HTTP $code_sig al descargar inventory.json.sig"
  fi
  note "inventory.json sin .sig en Pages; se usa el fallback firmado por manifest"
elif [ "$code" != 404 ]; then
  die "HTTP $code al descargar inventory.json de Pages"
fi

# 2) Fallback: manifest.json firmado de Pages + narinfo-index del Release.
http_get "$PAGES_URL/cache/$ARCH/manifest.json" "$WORK/manifest.json" || exit 2
code=$HTTP_CODE
[ "$code" = 200 ] || die "HTTP $code al descargar manifest.json de Pages"
http_get "$PAGES_URL/cache/$ARCH/manifest.json.sig" "$WORK/manifest.json.sig" || exit 2
code=$HTTP_CODE
[ "$code" = 200 ] || die "HTTP $code al descargar manifest.json.sig de Pages"
verify_sig "$WORK/manifest.json" "$WORK/manifest.json.sig" "$PUBKEY" "manifest.json"
python3 - "$WORK/manifest.json" "$ARCH" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
if m.get("arch") != sys.argv[2]:
    raise SystemExit(f"manifest arch {m.get('arch')!r} != {sys.argv[2]!r}")
for k in ("index_sha256",):
    v = m.get(k)
    if not isinstance(v, str) or len(v) != 64:
        raise SystemExit(f"manifest sin {k} válido")
PY
MANIFEST_SHA=$(sha256sum "$WORK/manifest.json" | cut -d' ' -f1)
INDEX_URL="https://github.com/$REPO/releases/download/$TAG/narinfo-index-$ARCH.tar.gz"
http_get "$INDEX_URL" "$WORK/narinfo-index.tar.gz" || exit 2
code=$HTTP_CODE
[ "$code" = 200 ] || die "HTTP $code al descargar $INDEX_URL"
mkdir -p "$WORK/index"
tar -xzf "$WORK/narinfo-index.tar.gz" -C "$WORK/index" 2>/dev/null \
  || die "narinfo-index-$ARCH corrupto"
python3 "$SCRIPT_DIR/cache-inventory.py" build \
  --index-dir "$WORK/index" --arch "$ARCH" --out "$WORK/inventory.json" >/dev/null \
  || die "no se pudo construir el inventario desde narinfo-index-$ARCH"
python3 "$SCRIPT_DIR/cache-inventory.py" verify \
  --inventory "$WORK/inventory.json" --arch "$ARCH" --unsigned \
  --manifest "$WORK/manifest.json" >/dev/null \
  || die "el inventario derivado no coincide con el manifest firmado"
cp "$WORK/inventory.json" "$inv_local"
python3 - "$src_meta" "$ARCH" "$inv_local" "$PAGES_URL" "$TAG" "$MANIFEST_SHA" "$INDEX_URL" "$HTTP_REQUESTS" <<'PY'
import json, sys
from pathlib import Path
out, arch, inv, pages, tag, msha, iurl, requests = sys.argv[1:9]
doc = json.loads(Path(inv).read_text())
Path(out).write_text(json.dumps({
    "schema": 1, "arch": arch,
    "source": "pages-signed-manifest+release-narinfo-index",
    "inventory": Path(inv).name, "signed": False,
    "verified_via": "signed-manifest",
    "index_sha256": doc["index_sha256"], "count": doc["count"],
    "manifest_sha256": msha, "index_url": iurl, "tag": tag,
    "pages_url": pages, "http_requests": int(requests),
}, indent=2, sort_keys=True) + "\n")
PY
note "inventario derivado del índice del Release atado a manifest firmado: $inv_local (${HTTP_REQUESTS} peticiones)"
