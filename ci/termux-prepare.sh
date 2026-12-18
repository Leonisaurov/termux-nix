#!/data/data/com.termux/files/usr/bin/bash
# Prepara el Termux de la APK debug dentro del AVD para el bootstrap de Nix:
# instala libsqlite3 (el binario nix la necesita con ruta absoluta) y curl, y
# muestra el marcador del bootstrap extraído. Se ejecuta con
#   adb shell run-as com.termux files/usr/bin/bash files/home/termux-prepare.sh
export PATH=/data/data/com.termux/files/usr/bin:$PATH
set -u
# Los mirrors aleatorios de Termux sufren desincronización (Medido en CI:
# "Mirror sync in progress?" y el pkg install falla). Se fija el oficial.
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
  > /data/data/com.termux/files/usr/etc/apt/sources.list
export TERMUX_PKG_NO_MIRROR_SELECT=1
# apt-get update devuelve 0 aunque falle la resolución DNS; comprobar que no
# quedan líneas Err:/W: Failed to fetch antes de dar por bueno el índice.
updated=0
for intento in 1 2 3 4; do
  log=/data/data/com.termux/files/home/termux-prepare-update.log
  yes | apt-get update > "$log" 2>&1 || true
  if ! grep -qE '^(Err:|W: Failed to fetch)' "$log"; then
    updated=1
    break
  fi
  echo "apt-get update falló (intento $intento); reintentando"
  cat "$log" | tail -n 5
  sleep 10
done
if [ "$updated" -ne 1 ]; then
  echo "apt-get update no pudo resolver/descargar el índice tras varios intentos"
  exit 1
fi
# dpkg abre un prompt de conffile para openssl.cnf (medido en CI y en
# M10.1/DroidLoom): sin esto el install muere con "end of file on stdin".
export DEBIAN_FRONTEND=noninteractive
apt-get -y -o Dpkg::Options::="--force-confold" install libsqlite curl < /dev/null \
  || { echo "instalación de sqlite/curl falló"; exit 1; }
lib=/data/data/com.termux/files/usr/lib/libsqlite3.so
[ -e "$lib" ] && echo "libsqlite3: $(ls -l "$lib" | awk '{print $NF}')" || { echo "falta $lib"; exit 1; }
command -v curl >/dev/null && echo "curl: $(curl --version | head -1)"
marker=$(ls /data/data/com.termux/files/home/nixboot/usr/nix/store/*-nix-2.36.0-termux/share/nix/termux-build-marker.txt 2>/dev/null | head -1)
if [ -n "$marker" ]; then echo "marker: $(cat "$marker")"; else echo "marker: ausente"; fi
