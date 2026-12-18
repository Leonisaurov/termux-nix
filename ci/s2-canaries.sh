#!/usr/bin/env bash
# Canarios S2 en runner Linux/CI con Nix real y cache firmada (M14).
#
# Materializa SOLO un conjunto pequeño de canarios desde la binary cache
# publicada (substituters + trusted-public-keys de public.key + require-sigs
# true), descarga catalog.tsv, y ejecuta scripts/classify-autonomy.py en modo
# catálogo sobre los canarios presentes. No ejecuta payloads ni construye
# nada localmente: solo sustituye paths ya firmados y analiza estáticamente.
#
# Uso:
#   ci/s2-canaries.sh [--out FILE] [--arch ARCH] [--store-dir STORE_DIR]
#       [--catalog-url URL] [--catalog-tsv FILE] [--public-key FILE]
#       [--prefix PREFIX] [--work-dir DIR] [--run ID] [--date ISO8601]
#       [--candidates FILE | --candidates-csv LISTA] [--dry-list]
#       [--keep-work] [--nix PATH] [--nix-store PATH]
#
# Defaults: --arch x86_64; --store-dir ${PREFIX:-/data/data/com.termux/files/usr}/nix/store;
# --catalog-url https://leonisaurov.github.io/termux-nix/cache/<arch>;
# --run ${GITHUB_RUN_ID:-} (opcional); --date vacío (opcional).
# --catalog-tsv FILE usa un catalog.tsv local en vez de descargarlo.
# --candidates FILE (JSON/TSV/lista) o --candidates-csv LISTA sustituyen la
# lista de canarios por defecto; sin ellos el comportamiento no cambia.
#
# Salida: JSON determinista en stdout (y en --out si se indica); resumen y logs
# van a stderr. --dry-list lista presencia en catalog.tsv sin materializar.
# Códigos: 0 ok (o dry-list); 1 error o ningún canario clasificado; 2 uso.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
classifier="$script_dir/../scripts/classify-autonomy.py"
# Canarios base M14 + lote pequeño M20 de compresión/utilidades para
# clasificación estática (no declara verified-s2 ni activa recetas).
CANARIES=(hello ripgrep jq nano curl git neovim python libiconv zlib openssl coreutils bash
          zstd liblzma xz-utils pcre2 gzip bzip2)
prefix=${TERMUX_PREFIX:-/data/data/com.termux/files/usr}
arch=x86_64
store_dir=""
catalog_url=""
catalog_tsv=""
catalog_tsv_set=0
candidates_file=""
candidates_file_set=0
candidates_csv=""
candidates_csv_set=0
public_key=""
out=""
work_dir=""
run_id="${GITHUB_RUN_ID:-}"
date_s=""
dry_list=0
keep_work=0
nix_bin=nix
nix_store_bin=nix-store

usage() {
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' \
        "${BASH_SOURCE[0]}"
}

while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --out)
            [ $# -ge 2 ] || { echo "falta valor para --out" >&2; exit 2; }
            out=$2; shift 2 ;;
        --arch)
            [ $# -ge 2 ] || { echo "falta valor para --arch" >&2; exit 2; }
            arch=$2; shift 2 ;;
        --store-dir)
            [ $# -ge 2 ] || { echo "falta valor para --store-dir" >&2; exit 2; }
            store_dir=$2; shift 2 ;;
        --catalog-url)
            [ $# -ge 2 ] || { echo "falta valor para --catalog-url" >&2; exit 2; }
            catalog_url=$2; shift 2 ;;
        --catalog-tsv)
            [ $# -ge 2 ] && [ -n "$2" ] || {
                echo "falta valor no vacío para --catalog-tsv" >&2
                exit 2
            }
            catalog_tsv=$2; catalog_tsv_set=1; shift 2 ;;
        --candidates)
            [ $# -ge 2 ] && [ -n "$2" ] || {
                echo "falta valor no vacío para --candidates" >&2
                exit 2
            }
            candidates_file=$2; candidates_file_set=1; shift 2 ;;
        --candidates-csv)
            [ $# -ge 2 ] && [ -n "$2" ] || {
                echo "falta valor no vacío para --candidates-csv" >&2
                exit 2
            }
            candidates_csv=$2; candidates_csv_set=1; shift 2 ;;
        --public-key)
            [ $# -ge 2 ] || { echo "falta valor para --public-key" >&2; exit 2; }
            public_key=$2; shift 2 ;;
        --prefix)
            [ $# -ge 2 ] || { echo "falta valor para --prefix" >&2; exit 2; }
            prefix=$2; shift 2 ;;
        --work-dir)
            [ $# -ge 2 ] || { echo "falta valor para --work-dir" >&2; exit 2; }
            work_dir=$2; shift 2 ;;
        --run)
            [ $# -ge 2 ] || { echo "falta valor para --run" >&2; exit 2; }
            run_id=$2; shift 2 ;;
        --date)
            [ $# -ge 2 ] || { echo "falta valor para --date" >&2; exit 2; }
            date_s=$2; shift 2 ;;
        --nix)
            [ $# -ge 2 ] || { echo "falta valor para --nix" >&2; exit 2; }
            nix_bin=$2; shift 2 ;;
        --nix-store)
            [ $# -ge 2 ] || { echo "falta valor para --nix-store" >&2; exit 2; }
            nix_store_bin=$2; shift 2 ;;
        --dry-list) dry_list=1; shift ;;
        --keep-work) keep_work=1; shift ;;
        *) echo "argumento desconocido: $1" >&2; usage >&2; exit 2 ;;
    esac
done

[ -n "$store_dir" ] || store_dir="$prefix/nix/store"
[ -n "$catalog_url" ] || catalog_url="https://leonisaurov.github.io/termux-nix/cache/$arch"
catalog_url=${catalog_url%/}

die() { printf 's2-canaries: error: %s\n' "$1" >&2; exit 1; }

command -v python3 >/dev/null 2>&1 || die "python3 no disponible"
[ -f "$classifier" ] || die "clasificador inexistente: $classifier"

if [ "$candidates_file_set" -eq 1 ] && [ "$candidates_csv_set" -eq 1 ]; then
    echo "s2-canaries: --candidates y --candidates-csv son excluyentes" >&2
    exit 2
fi
if [ "$candidates_file_set" -eq 1 ]; then
    [ -f "$candidates_file" ] || {
        echo "s2-canaries: error: candidates inexistente: $candidates_file" >&2
        exit 2
    }
    if ! candidates_out=$(python3 - "$candidates_file" <<'PY'
import json
import sys
from pathlib import Path


def valid_name(value):
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or any(ch.isspace() or ch in ",;" for ch in name):
        return None
    return name


def from_json(doc):
    if isinstance(doc, list):
        items = doc
    elif isinstance(doc, dict) and "candidates" in doc:
        items = doc["candidates"]
    elif isinstance(doc, dict):
        items = [{"name": key} for key in doc]
    else:
        raise ValueError("JSON de candidatos debe ser lista u objeto")
    if isinstance(items, dict):
        items = [
            {"name": key, **(value if isinstance(value, dict) else {})}
            for key, value in items.items()
        ]
    if not isinstance(items, list):
        raise ValueError("'candidates' debe ser una lista")
    names = []
    for item in items:
        if isinstance(item, str):
            raw = item
        elif isinstance(item, dict):
            raw = item.get("name") or item.get("package") or item.get("pkg")
        else:
            raise ValueError("candidato inválido en JSON")
        name = valid_name(raw)
        if name is None:
            raise ValueError(f"candidato inválido en JSON: {raw!r}")
        names.append(name)
    return names


path = Path(sys.argv[1])
try:
    text = path.read_text(encoding="utf-8")
except OSError as exc:
    print(f"s2-canaries: no se pudo leer {path}: {exc}", file=sys.stderr)
    sys.exit(2)
suffix = path.suffix.lower()
stripped = text.lstrip()
if suffix == ".json" or (
    suffix not in (".tsv", ".txt", ".list")
    and stripped.startswith(("{", "["))
):
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"s2-canaries: candidatos JSON inválido: {exc}", file=sys.stderr)
        sys.exit(2)
    try:
        names = from_json(doc)
    except ValueError as exc:
        print(f"s2-canaries: {exc}", file=sys.stderr)
        sys.exit(2)
else:
    lines = [
        (lineno, line)
        for lineno, line in enumerate(text.splitlines(), 1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if lines and lines[0][1].split("\t")[0].strip().lower() in (
        "name", "package", "pkg"
    ):
        lines = lines[1:]
    names = []
    for lineno, line in lines:
        raw = line.split("\t")[0]
        name = valid_name(raw)
        if name is None:
            print(
                f"s2-canaries: candidato inválido en línea {lineno}: {raw!r}",
                file=sys.stderr,
            )
            sys.exit(2)
        names.append(name)
seen = set()
for name in names:
    if name in seen:
        print(f"s2-canaries: candidato duplicado: {name}", file=sys.stderr)
        sys.exit(2)
    seen.add(name)
if not names:
    print("s2-canaries: lista de candidatos vacía", file=sys.stderr)
    sys.exit(2)
print("\n".join(names))
PY
    ); then
        exit 2
    fi
    [ -n "$candidates_out" ] || {
        echo "s2-canaries: lista de candidatos vacía" >&2
        exit 2
    }
    mapfile -t CANARIES <<< "$candidates_out"
fi
if [ "$candidates_csv_set" -eq 1 ]; then
    if ! candidates_out=$(python3 - "$candidates_csv" <<'PY'
import sys

raw = sys.argv[1]
if not raw.strip():
    print("s2-canaries: --candidates-csv vacío", file=sys.stderr)
    sys.exit(2)
if "," in raw:
    tokens = [token.strip() for token in raw.split(",")]
    if any(not token for token in tokens):
        print("s2-canaries: --candidates-csv con elemento vacío",
              file=sys.stderr)
        sys.exit(2)
else:
    tokens = raw.split()
names = []
for token in tokens:
    if not token or any(ch.isspace() for ch in token) or "," in token:
        print(f"s2-canaries: candidato inválido: {token!r}", file=sys.stderr)
        sys.exit(2)
    names.append(token)
seen = set()
for name in names:
    if name in seen:
        print(f"s2-canaries: candidato duplicado: {name}", file=sys.stderr)
        sys.exit(2)
    seen.add(name)
if not names:
    print("s2-canaries: lista de candidatos vacía", file=sys.stderr)
    sys.exit(2)
print("\n".join(names))
PY
    ); then
        exit 2
    fi
    [ -n "$candidates_out" ] || {
        echo "s2-canaries: lista de candidatos vacía" >&2
        exit 2
    }
    mapfile -t CANARIES <<< "$candidates_out"
fi

created_work=0
if [ -z "$work_dir" ]; then
    base_tmp=${RUNNER_TEMP:-${TMPDIR:-/tmp}}
    mkdir -p "$base_tmp"
    work_dir=$(mktemp -d "$base_tmp/s2-canaries.XXXXXX")
    created_work=1
else
    mkdir -p "$work_dir"
fi
cleanup() {
    if [ "$created_work" -eq 1 ] && [ "$keep_work" -eq 0 ]; then
        rm -rf "$work_dir"
    fi
}
trap cleanup EXIT

echo "== s2-canaries: arch=$arch store=$store_dir cache=$catalog_url" >&2

if [ "$catalog_tsv_set" -eq 1 ]; then
    if [ ! -f "$catalog_tsv" ] || [ ! -s "$catalog_tsv" ]; then
        echo "s2-canaries: error: --catalog-tsv inexistente o vacío: $catalog_tsv" >&2
        exit 2
    fi
    if ! cp "$catalog_tsv" "$work_dir/catalog.tsv"; then
        echo "s2-canaries: error: no se pudo leer --catalog-tsv: $catalog_tsv" >&2
        exit 2
    fi
else
    command -v curl >/dev/null 2>&1 || die "curl no disponible"
    if ! curl -fsSL --retry 3 --connect-timeout 15 --max-time 120 \
            -o "$work_dir/catalog.tsv" "$catalog_url/catalog.tsv"; then
        die "no se pudo descargar $catalog_url/catalog.tsv"
    fi
fi

python3 - "$work_dir/catalog.tsv" "$work_dir/canaries.tsv" \
    "$work_dir/absent.txt" "${CANARIES[@]}" <<'PY'
import sys
from pathlib import Path

catalog, canaries_tsv, absent_txt = sys.argv[1:4]
wanted = sys.argv[4:]
rows = {}
for line in Path(catalog).read_text(encoding="utf-8", errors="replace").splitlines():
    if not line.strip():
        continue
    parts = line.split("\t")
    if len(parts) < 3:
        continue
    name, version, store_path = parts[0].strip(), parts[1], parts[2].strip()
    if not name or not store_path:
        continue
    rows[name] = (version, store_path)

present = []
absent = []
with open(canaries_tsv, "w", encoding="utf-8", newline="\n") as fh:
    for name in wanted:
        row = rows.get(name)
        if row is None:
            absent.append(name)
            continue
        present.append((name, row))
        fh.write(f"{name}\t{row[0]}\t{row[1]}\n")
Path(absent_txt).write_text(
    "".join(f"{n}\n" for n in absent), encoding="utf-8")
for name, (_, store_path) in present:
    print(f"catalog: {name} -> {store_path}", file=sys.stderr)
for name in absent:
    print(f"catalog: {name} ausente (se omite)", file=sys.stderr)
PY

if [ "$dry_list" -eq 1 ]; then
    python3 - "$work_dir/catalog.tsv" "${CANARIES[@]}" <<'PY'
import sys
from pathlib import Path

rows = {}
for line in Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines():
    if not line.strip():
        continue
    parts = line.split("\t")
    if len(parts) >= 3 and parts[0].strip() and parts[2].strip():
        rows[parts[0].strip()] = parts[1].strip(), parts[2].strip()
for name in sys.argv[2:]:
    row = rows.get(name)
    if row is None:
        print(f"missing\t{name}\t-")
    else:
        print(f"present\t{name}\t{row[1]}")
PY
    exit 0
fi

command -v "$nix_bin" >/dev/null 2>&1 || die "nix no disponible: $nix_bin"
command -v "$nix_store_bin" >/dev/null 2>&1 || die "nix-store no disponible: $nix_store_bin"

if [ -n "$public_key" ]; then
    [ -s "$public_key" ] || die "public key inexistente o vacío: $public_key"
    cp "$public_key" "$work_dir/public.key"
else
    command -v curl >/dev/null 2>&1 || die "curl no disponible"
    if ! curl -fsSL --retry 3 --connect-timeout 15 --max-time 120 \
            -o "$work_dir/public.key" "$catalog_url/public.key"; then
        die "no se pudo descargar $catalog_url/public.key"
    fi
fi
[ -s "$work_dir/public.key" ] || die "public.key vacío"
key=$(awk 'NF { printf "%s ", $0 }' "$work_dir/public.key" | sed 's/ *$//')
[ -n "$key" ] || die "public.key sin clave utilizable"

mkdir -p "$store_dir"
# Si el llamador (p.ej. flake-eval.yml) ya preparó el store lógico y su
# estado/config Nix, reutilizalos: NO se crea una DB nueva sobre un store ya
# poblado ni se sobrescribe su nix.conf. En ejecución aislada se crea un
# work_dir propio con store/estado/config nuevos.
reuse_state=0
if [ -n "${NIX_STATE_DIR:-}" ] && [ -n "${NIX_CONF_DIR:-}" ] \
        && [ -f "$NIX_CONF_DIR/nix.conf" ] && [ -d "$NIX_STATE_DIR" ] \
        && [ -n "${NIX_STORE_DIR:-}" ] \
        && [ "$(cd "$NIX_STORE_DIR" 2>/dev/null && pwd -P)" = "$(cd "$store_dir" && pwd -P)" ]; then
    reuse_state=1
fi
if [ "$reuse_state" -eq 1 ]; then
    export NIX_STORE_DIR="$store_dir"
    export NIX_STATE_DIR="${NIX_STATE_DIR}"
    export NIX_LOG_DIR="${NIX_LOG_DIR:-$work_dir/nix-log}"
    export NIX_CONF_DIR="${NIX_CONF_DIR}"
    mkdir -p "$NIX_LOG_DIR"
    echo "s2-canaries: reutiliza NIX_STATE_DIR/NIX_CONF_DIR heredados (store compartido)" >&2
else
    mkdir -p "$work_dir/nix-conf" "$work_dir/nix-state" "$work_dir/nix-log"
    cat > "$work_dir/nix-conf/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
allow-symlinked-store = true
auto-optimise-store = false
substituters = $catalog_url
trusted-public-keys = $key
require-sigs = true
http-connections = 4
max-substitution-jobs = 4
connect-timeout = 10
stalled-download-timeout = 60
filetransfer-retry-attempts = 3
EOF
    export NIX_STORE_DIR="$store_dir"
    export NIX_STATE_DIR="$work_dir/nix-state"
    export NIX_LOG_DIR="$work_dir/nix-log"
    export NIX_CONF_DIR="$work_dir/nix-conf"
    if ! timeout 120 "$nix_store_bin" --init > "$work_dir/init.log" 2>&1; then
        cat "$work_dir/init.log" >&2 || true
        die "nix-store --init falló"
    fi
fi

status_file="$work_dir/status.tsv"
: > "$status_file"
while IFS=$'\t' read -r name version store_path; do
    [ -n "$name" ] || continue
    base=${store_path##*/}
    if [ -e "$store_dir/$base" ]; then
        printf '%s\tok\texists\n' "$name" >> "$status_file"
        echo "materialize: $name ya presente en $store_dir/$base" >&2
        continue
    fi
    log="$work_dir/materialize-$name.log"
    if timeout 900 "$nix_bin" copy --from "$catalog_url" \
            --option substituters "$catalog_url" \
            --option trusted-public-keys "$key" \
            --option require-sigs true \
            "$store_path" > "$log" 2>&1 && [ -e "$store_dir/$base" ]; then
        printf '%s\tok\tcopied\n' "$name" >> "$status_file"
        echo "materialize: $name -> $store_dir/$base" >&2
        continue
    fi
    rc=$?
    # Alternativa: realización clásica (substitución con las mismas firmas).
    if timeout 600 "$nix_store_bin" --realise \
            --option substituters "$catalog_url" \
            --option trusted-public-keys "$key" \
            --option require-sigs true \
            "$store_path" >> "$log" 2>&1 && [ -e "$store_dir/$base" ]; then
        printf '%s\tok\trealised\n' "$name" >> "$status_file"
        echo "materialize: $name -> $store_dir/$base (realise)" >&2
        continue
    fi
    msg=$(tail -n 1 "$log" 2>/dev/null | tr '\n\t' '  ' | cut -c1-200)
    [ -n "$msg" ] || msg="rc=$rc"
    printf '%s\tfailed\t%s\n' "$name" "$msg" >> "$status_file"
    echo "materialize: $name FALLÓ: $msg" >&2
done < "$work_dir/canaries.tsv"

if ! timeout 600 python3 "$classifier" \
        --catalog-tsv "$work_dir/canaries.tsv" \
        --store-dir "$store_dir" \
        --arch "$arch" --prefix "$prefix" \
        --json --out "$work_dir/classify.json" \
        > "$work_dir/classify.stdout" 2> "$work_dir/classify.stderr"; then
    cat "$work_dir/classify.stderr" >&2 || true
    die "classify-autonomy.py falló"
fi

python3 - "$work_dir/classify.json" "$work_dir/absent.txt" "$work_dir/status.tsv" \
    "$work_dir/canaries.tsv" "$arch" "$store_dir" "$catalog_url" "$prefix" \
    "$run_id" "$date_s" "$out" "${CANARIES[@]}" <<'PY'
import json
import sys
from pathlib import Path

(classify_path, absent_path, status_path, canaries_tsv, arch, store_dir,
 catalog_url, prefix, run_id, date_s, out_path) = sys.argv[1:12]
requested = sys.argv[12:]

doc = json.loads(Path(classify_path).read_text(encoding="utf-8"))
classes = doc.get("classes") or [
    "autonomous", "path-adaptable", "wrapper", "rebuild-required", "special",
]
packages = doc.get("packages") or {}
omitted = dict(doc.get("omitted") or {})
absent = {ln.strip() for ln in Path(absent_path).read_text(
    encoding="utf-8").splitlines() if ln.strip()}
statuses = {}
for ln in Path(status_path).read_text(encoding="utf-8").splitlines():
    parts = ln.split("\t")
    if len(parts) >= 3:
        statuses[parts[0]] = (parts[1], parts[2])
rows_in_catalog = 0
for ln in Path(canaries_tsv).read_text(encoding="utf-8").splitlines():
    if ln.strip():
        rows_in_catalog += 1

for name in requested:
    if name in packages:
        continue
    if name in absent:
        omitted[name] = "ausente del catálogo"
    elif name in statuses and statuses[name][0] != "ok":
        omitted[name] = "no materializado desde la cache: " + (
            statuses[name][1] or "error desconocido")
    elif name not in omitted:
        omitted[name] = "no clasificado (store path ausente en --store-dir)"

counts = {c: 0 for c in classes}
for entry in packages.values():
    cls = entry.get("class")
    if cls in counts:
        counts[cls] += 1

final = {
    "schema": 1,
    "mode": "canaries",
    "arch": arch,
    "prefix": prefix,
    "cacheUrl": catalog_url,
    "storeDir": store_dir,
    "canaries": requested,
    "classes": classes,
    "packages": {k: packages[k] for k in sorted(packages)},
    "omitted": {k: omitted[k] for k in sorted(omitted)},
    "summary": {
        "requested": len(requested),
        "catalog": rows_in_catalog,
        "classified": len(packages),
        "omitted": len(omitted),
        "by_class": counts,
    },
}
if run_id:
    final["run"] = run_id
if date_s:
    final["date"] = date_s
text = json.dumps(final, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
if out_path:
    out_p = Path(out_path)
    if str(out_p.parent) not in ("", "."):
        out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(text, encoding="utf-8")
sys.stdout.write(text)
if not packages:
    print("s2-canaries: ningún canario clasificado", file=sys.stderr)
    sys.exit(1)
PY
