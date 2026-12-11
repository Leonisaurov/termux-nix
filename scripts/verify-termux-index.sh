#!/usr/bin/env bash
# Verifica un índice Packages de Termux contra el InRelease firmado del repo:
#   1. la clave embarcada en keys/termux-autobuilds.gpg tiene el fingerprint
#      fijado (TERMUX_INDEX_FPR),
#   2. InRelease tiene una firma buena de esa clave,
#   3. el SHA256 del Packages descargado coincide con el declarado en el
#      InRelease firmado para main/binary-<arch>/Packages.
# Uso: verify-termux-index.sh <arch> <fichero-Packages> [directorio-trabajo]
# Imprime el sha256 verificado. Sale !=0 si algo no cuadra (fail closed).
set -euo pipefail

ARCH=${1:?uso: verify-termux-index.sh <arch> <packages> [workdir]}
PACKAGES=${2:?uso: verify-termux-index.sh <arch> <packages> [workdir]}
REPO=${TERMUX_REPO_URL:-https://packages-cf.termux.dev/apt/termux-main}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
KEY_FILE=${TERMUX_INDEX_KEY:-$SCRIPT_DIR/../keys/termux-autobuilds.gpg}
# Termux Releases (Termux automatic builds), firmante del InRelease de
# termux-main. Si Termux rota la clave, hay que actualizar esto y la clave
# embarcada a la vez (verificado el 2026-12-11 contra el keyring 3.15).
TERMUX_INDEX_FPR=${TERMUX_INDEX_FPR:-CC72CF8BA7DBFA0182877D045A897D96E57CF20C}

die() { echo "verify-termux-index: $*" >&2; exit 1; }
command -v gpg >/dev/null || die "falta gpg"
command -v curl >/dev/null || die "falta curl"
[ -f "$PACKAGES" ] || die "no existe $PACKAGES"
[ -f "$KEY_FILE" ] || die "falta la clave pública: $KEY_FILE"

WORK=${3:-$(mktemp -d)}
mkdir -p "$WORK/gnupg"
chmod 700 "$WORK/gnupg"
export GNUPGHOME="$WORK/gnupg"

# 1. Fingerprint fijado de la clave embarcada.
fpr=$(gpg --show-keys --with-fingerprint --with-colons "$KEY_FILE" 2>/dev/null \
    | awk -F: '$1 == "fpr" { print $10; exit }')
[ "$fpr" = "$TERMUX_INDEX_FPR" ] \
    || die "fingerprint de $KEY_FILE es $fpr, esperado $TERMUX_INDEX_FPR"

# 2. Firma del InRelease.
curl -fsSL --retry 3 -o "$WORK/InRelease" "$REPO/dists/stable/InRelease"
gpg --import "$KEY_FILE" >/dev/null 2>&1
gpg --verify "$WORK/InRelease" >/dev/null 2>&1 \
    || die "firma de InRelease no válida para la clave fijada"

# 3. SHA256 del Packages contra el InRelease firmado.
expected=$(awk '
    /^SHA256:/ { in_sha = 1; next }
    /^[A-Z][A-Za-z0-9]*:/ { in_sha = 0 }
    in_sha && $3 == "main/binary-'"$ARCH"'/Packages" { print $1; exit }
' "$WORK/InRelease")
[ -n "$expected" ] || die "InRelease no declara SHA256 para binary-$ARCH/Packages"
actual=$(sha256sum "$PACKAGES" | cut -d' ' -f1)
[ "$actual" = "$expected" ] \
    || die "SHA256 de Packages ($actual) != el del InRelease firmado ($expected)"
printf '%s\n' "$actual"
