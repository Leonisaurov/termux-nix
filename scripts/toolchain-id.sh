#!/usr/bin/env bash
# Identidad determinista del toolchain de build.yml (termux-packages + imagen
# del builder + NDK/LLVM). Se usa en las claves de cache por receta: cambia
# solo si cambia la revisión fijada, la imagen o la identidad del toolchain.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
rev_file=$root/ci/termux-packages.rev
env_file=$root/ci/toolchain.conf

[ -f "$rev_file" ] || { echo "falta $rev_file" >&2; exit 1; }
[ -f "$env_file" ] || { echo "falta $env_file" >&2; exit 1; }

rev=$(tr -d '[:space:]' < "$rev_file")
case "$rev" in
  *[!0-9a-f]*|'') echo "revisión inválida en $rev_file: $rev" >&2; exit 1 ;;
esac
[ ${#rev} -eq 40 ] || { echo "revisión no es un SHA de 40 hex: $rev" >&2; exit 1; }

# shellcheck disable=SC1090
. "$env_file"
: "${TERMUX_BUILDER_IMAGE_NAME:?falta TERMUX_BUILDER_IMAGE_NAME en ci/toolchain.conf}"
: "${TERMUX_NDK_VERSION:?falta TERMUX_NDK_VERSION en ci/toolchain.conf}"
: "${TERMUX_HOST_LLVM_MAJOR_VERSION:?falta TERMUX_HOST_LLVM_MAJOR_VERSION en ci/toolchain.conf}"

digest=${TERMUX_BUILDER_IMAGE_NAME##*@sha256:}
case "$digest" in
  *[!0-9a-f]*|'') echo "TERMUX_BUILDER_IMAGE_NAME sin digest sha256: $TERMUX_BUILDER_IMAGE_NAME" >&2; exit 1 ;;
esac

printf 'tp%s-img%s-ndk%s-llvm%s\n' \
  "${rev:0:12}" "${digest:0:12}" "$TERMUX_NDK_VERSION" "$TERMUX_HOST_LLVM_MAJOR_VERSION"
