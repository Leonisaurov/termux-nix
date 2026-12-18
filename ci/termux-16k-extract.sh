#!/system/bin/sh
# Extrae el bootstrap de termux-nix directamente en $PREFIX (files/usr) bajo
# el uid de la app. Solo se usa como alternativa en AVD de 16 KiB cuando la
# APK oficial de Termux (v0.118.3) no puede cargar su propia libtermux-bootstrap
# (ELF alineado a 4 KiB). No lo usa el camino normal de Termux.
set -eu
cd /data/data/com.termux/files
/system/bin/mkdir -p usr/home usr/tmp
/system/bin/tar -xzf /data/local/tmp/bootstrap.tar.gz
test -x usr/bin/bash
test -x usr/bin/env
echo "bootstrap extraido en $(pwd)/usr"
