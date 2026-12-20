#!/usr/bin/env bash
# Firma un archivo de metadatos (catalog.tsv, manifest.json, ...) con la
# clave ed25519 de metadatos del catálogo. Uso:
#   sign-metadata.sh <clave-privada.pem> <fichero> [<fichero>...]
# Escribe <fichero>.sig junto a cada fichero (openssl pkeyutl, firma cruda).
# La verificación en cliente usa keys/catalog-metadata.pub.pem.
set -euo pipefail

key=${1:?uso: sign-metadata.sh <clave.pem> <fichero>...}
shift
[ $# -gt 0 ] || { echo "sign-metadata: falta fichero" >&2; exit 2; }
[ -f "$key" ] || { echo "sign-metadata: no existe la clave: $key" >&2; exit 1; }
command -v openssl >/dev/null || { echo "sign-metadata: falta openssl" >&2; exit 1; }
for f in "$@"; do
    [ -f "$f" ] || { echo "sign-metadata: no existe: $f" >&2; exit 1; }
    if [ ! -s "$f" ]; then
        # openssl pkeyutl no firma 0 bytes ("Could not allocate 0 bytes").
        # Convención: un fichero vacío (p. ej. checkpoint-failed sin fallidos)
        # lleva una firma vacía; los verificadores comprueban ambos vacíos.
        : > "$f.sig"
    else
        openssl pkeyutl -sign -inkey "$key" -rawin -in "$f" -out "$f.sig"
    fi
done
