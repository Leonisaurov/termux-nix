#!/usr/bin/env bash
# Clasificación estática de autonomía S2 (herramienta ligera para CI futuro).
#
# No compila, no ejecuta binarios del payload y no lanza builds: solo llama a
# scripts/classify-autonomy.py (Python stdlib) sobre store paths ya extraídos
# o sobre un directorio store. Los resultados son un JSON determinista.
#
# Uso:
#   ci/s2-classify.sh STORE_PATH [STORE_PATH...]
#   ci/s2-classify.sh [--prefix PREFIX] [--out FILE] [--human] STORE_DIR
#   ci/s2-classify.sh --root ROOT --pname NOMBRE
#   ci/s2-classify.sh --catalog-tsv CATALOG.tsv --store-dir STORE \
#       [--arch ARCH] [--out FILE] [--json]
#
# Un argumento posicional se trata como directorio store (--scan-dir) si se
# llama `store` o contiene hijos con nombre <32>-<resto>; si no, como raíz
# individual (--root).
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
classifier="$script_dir/../scripts/classify-autonomy.py"
prefix=${TERMUX_PREFIX:-/data/data/com.termux/files/usr}
out=""
pname=""
catalog_tsv=""
store_dir=""
arch=""
json_only=1
extra=()
roots=()

usage() {
    sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

is_store_dir() {
    local path=$1
    [ -d "$path" ] || return 1
    [ "$(basename -- "$path")" = "store" ] && return 0
    local entry
    for entry in "$path"/????????????????????????????????-*; do
        [ -e "$entry" ] && return 0
    done
    return 1
}

while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --prefix)
            [ $# -ge 2 ] || { echo "falta valor para --prefix" >&2; exit 2; }
            prefix=$2
            shift 2
            ;;
        --out)
            [ $# -ge 2 ] || { echo "falta valor para --out" >&2; exit 2; }
            out=$2
            shift 2
            ;;
        --pname)
            [ $# -ge 2 ] || { echo "falta valor para --pname" >&2; exit 2; }
            pname=$2
            shift 2
            ;;
        --root)
            [ $# -ge 2 ] || { echo "falta valor para --root" >&2; exit 2; }
            roots+=(--root "$2")
            shift 2
            ;;
        --catalog-tsv)
            [ $# -ge 2 ] || { echo "falta valor para --catalog-tsv" >&2; exit 2; }
            catalog_tsv=$2
            shift 2
            ;;
        --store-dir)
            [ $# -ge 2 ] || { echo "falta valor para --store-dir" >&2; exit 2; }
            store_dir=$2
            shift 2
            ;;
        --arch)
            [ $# -ge 2 ] || { echo "falta valor para --arch" >&2; exit 2; }
            arch=$2
            shift 2
            ;;
        --scan-dir)
            [ $# -ge 2 ] || { echo "falta valor para --scan-dir" >&2; exit 2; }
            roots+=(--scan-dir "$2")
            shift 2
            ;;
        --human)
            json_only=0
            shift
            ;;
        --json)
            json_only=1
            shift
            ;;
        --)
            shift
            while [ $# -gt 0 ]; do
                if is_store_dir "$1"; then
                    roots+=(--scan-dir "$1")
                else
                    roots+=(--root "$1")
                fi
                shift
            done
            ;;
        -*)
            extra+=("$1")
            shift
            ;;
        *)
            if is_store_dir "$1"; then
                roots+=(--scan-dir "$1")
            else
                roots+=(--root "$1")
            fi
            shift
            ;;
    esac
done

if [ -n "$catalog_tsv" ]; then
    if [ -z "$store_dir" ]; then
        echo "error: --catalog-tsv requiere --store-dir" >&2
        usage >&2
        exit 2
    fi
    if [ ${#roots[@]} -gt 0 ] || [ -n "$pname" ]; then
        echo "error: --catalog-tsv no admite raíces ni --pname" >&2
        usage >&2
        exit 2
    fi
elif [ ${#roots[@]} -eq 0 ]; then
    echo "error: no hay store paths ni directorio store" >&2
    usage >&2
    exit 2
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 no disponible" >&2
    exit 1
fi

args=(--prefix "$prefix")
if [ -n "$out" ]; then
    args+=(--out "$out")
fi
if [ -n "$pname" ]; then
    args+=(--pname "$pname")
fi
if [ -n "$catalog_tsv" ]; then
    args+=(--catalog-tsv "$catalog_tsv" --store-dir "$store_dir")
    if [ -n "$arch" ]; then
        args+=(--arch "$arch")
    fi
elif [ -n "$arch" ]; then
    echo "error: --arch solo aplica con --catalog-tsv" >&2
    usage >&2
    exit 2
fi
if [ "$json_only" -eq 1 ]; then
    args+=(--json)
fi
if [ ${#extra[@]} -gt 0 ]; then
    args+=("${extra[@]}")
fi

exec python3 "$classifier" "${args[@]}" "${roots[@]}"
