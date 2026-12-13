#!/data/data/com.termux/files/usr/bin/bash
# E2E del bootstrap independiente en DroidLoom (Android real emulado x86_64).
# Descarga el artefacto publicado, lo prepara, intercambia el prefijo,
# ejercita pkg contra la cache HTTPS y revierte al prefijo APT.
# Salida: ~/e2e-droidloom.log y tags de logcat E2E.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
TAG=termux-bootstrap
URL=https://github.com/Leonisaurov/termux-nix/releases/download/m10.1
SHA=525ef9c1462b662fc46a21afd74a5f35938beb0450027ef2e7d423cac0899914
ART=$HOME/bootstrap-x86_64.tar.gz
OUT=$HOME/e2e-droidloom.log
: > "$OUT"

say() {
  printf 'E2E %s\n' "$*" >> "$OUT"
  /system/bin/log -t E2E "$*" 2>/dev/null || true
}

say "inicio $(date)"
say "prefix=$PREFIX"
# Cierre M10.1: instalacion oficial limpia — APT/DPKG deben estar
# presentes ANTES de instalar Nix (y se reverifican tras el rollback
# en fase 2). Sin esto el E2E no vale como cero fallos.
if [ -x "$PREFIX/bin/apt-get" ] && [ -x "$PREFIX/bin/dpkg" ]; then
  say "PASS apt-get y dpkg presentes antes de Nix (instalacion limpia)"
else
  say "FAIL apt-get/dpkg ausentes antes de Nix"; exit 1
fi

cd "$HOME" || exit 1

# renameat2 se invoca por syscall desde python3 (Bionic no exporta el simbolo).
# openssl CLI: prerequisito documentado del manifiesto firmado (la
# instalacion limpia oficial no lo trae de serie).
if ! command -v python3 >/dev/null 2>&1 || ! command -v openssl >/dev/null 2>&1; then
  say "instalando python3/openssl-tool (antes del swap)"
  # En este dispositivo pkg ya puede ser el shim de Nix (sin flag -y); si no,
  # se usa apt-get directamente.
  # Instalacion limpia (pkg oficial interactivo): apt-get -y directo.
  # Coexistencia (pkg = shim de Nix sin -y): via pkg.
  if [ -x "$PREFIX/bin/apt-get" ] && ! grep -q 'pkg shim instalado por termux-nix' "$PREFIX/bin/pkg" 2>/dev/null; then
    apt-get update >> "$OUT" 2>&1
    apt-get install -y python openssl-tool >> "$OUT" 2>&1 < /dev/null \
      || { say "FAIL python3"; exit 1; }
    say "python3 via apt-get"
  elif pkg install python >> "$OUT" 2>&1; then
    say "python3 via pkg"
  else
    say "FAIL python3"; exit 1
  fi
fi
say "python3: $(command -v python3)"

say "descargando artefacto"
curl -fL --retry 3 -o "$ART" "$URL/bootstrap-x86_64.tar.gz" \
  || { say "FAIL descarga"; exit 1; }
actual=$(sha256sum "$ART" | cut -d' ' -f1)
[ "$actual" = "$SHA" ] || { say "FAIL sha256 ($actual != $SHA)"; exit 1; }
say "sha256 OK"

curl -fL --retry 3 -o "$HOME/termux-nix-bootstrap" \
  "$URL/termux-nix-bootstrap" || { say "FAIL instalador"; exit 1; }
chmod +x "$HOME/termux-nix-bootstrap"

say "descargando manifiesto firmado"
curl -fL --retry 3 -o "$HOME/bootstrap-x86_64.tar.gz.json" \
  "$URL/bootstrap-x86_64.tar.gz.json" || { say "FAIL manifiesto"; exit 1; }
curl -fL --retry 3 -o "$HOME/bootstrap-x86_64.tar.gz.json.sig" \
  "$URL/bootstrap-x86_64.tar.gz.json.sig" || { say "FAIL firma manifiesto"; exit 1; }

# Destino de sesiones anteriores (guardia del prepare).
if [ -e "$PREFIX-n" ]; then
  chmod -R u+w "$PREFIX-n" 2>/dev/null || true
  rm -rf "$PREFIX-n"
fi

say "prepare (manifiesto firmado obligatorio, flujo oficial M10.1)"
bash "$HOME/termux-nix-bootstrap" prepare --artifact "$ART" \
  --manifest "$HOME/bootstrap-x86_64.tar.gz.json" >> "$OUT" 2>&1 || { say "FAIL prepare"; exit 1; }
say "PASS prepare"

say "swap"
bash "$HOME/termux-nix-bootstrap" install --swap --yes >> "$OUT" 2>&1 \
  || { say "FAIL swap"; exit 1; }
say "PASS swap (esta sesion muere aqui: el prefijo cambio)"

# Si seguimos vivos tras el swap, el resto corre en la sesion nueva via
# un segundo script; este marcador lo indica.
say "SWAP-DONE"
