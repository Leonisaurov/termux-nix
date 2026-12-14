#!/data/data/com.termux/files/usr/bin/bash
# Prepara el Termux de la APK debug dentro del AVD para el bootstrap de Nix:
# instala libsqlite3 (el binario nix la necesita con ruta absoluta) y curl, y
# muestra el marcador del bootstrap extraído. Se ejecuta con
#   adb shell run-as com.termux files/usr/bin/bash files/home/termux-prepare.sh
export PATH=/data/data/com.termux/files/usr/bin:$PATH
set -u
yes | pkg update || true
pkg install -y sqlite curl
lib=/data/data/com.termux/files/usr/lib/libsqlite3.so
[ -e "$lib" ] && echo "libsqlite3: $(ls -l "$lib" | awk '{print $NF}')" || { echo "falta $lib"; exit 1; }
command -v curl >/dev/null && echo "curl: $(curl --version | head -1)"
marker=$(ls /data/data/com.termux/files/home/nixboot/usr/nix/store/*-nix-2.36.0-termux/share/nix/termux-build-marker.txt 2>/dev/null | head -1)
if [ -n "$marker" ]; then echo "marker: $(cat "$marker")"; else echo "marker: ausente"; fi
