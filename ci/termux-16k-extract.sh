#!/system/bin/sh
# Extrae el bootstrap de termux-nix directamente en $PREFIX (files/usr) bajo
# el uid de la app. Solo se usa como alternativa en AVD de 16 KiB cuando la
# APK oficial de Termux (v0.118.3) no puede cargar su propia libtermux-bootstrap
# (ELF alineado a 4 KiB). No lo usa el camino normal de Termux.
set -eu
cd /data/data/com.termux/files
/system/bin/mkdir -p usr/home usr/tmp
/system/bin/tar -xzf /data/local/tmp/bootstrap-device.tar.gz
test -x usr/bin/bash
test -x usr/bin/env
# El tar de dispositivo relaja los directorios para poder extraer como uid
# de app; se restaura 0555 en cada path de primer nivel del store (Nix).
# Limitación de este camino de validación: los directorios internos del store
# pueden quedar 0755 (no es un store inmutable para GC/instalación); solo se
# usa para ejecutar ELF/Nix en el AVD 16 KiB.
for d in usr/nix/store/*; do
  [ -d "$d" ] && /system/bin/chmod 0555 "$d"
done
echo "bootstrap extraido en $(pwd)/usr"
