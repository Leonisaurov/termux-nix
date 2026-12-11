#!/data/data/com.termux/files/usr/bin/bash
# E2E del bootstrap independiente en DroidLoom (Android real emulado x86_64).
# Descarga el artefacto publicado, lo prepara, intercambia el prefijo,
# ejercita pkg contra la cache HTTPS y revierte al prefijo APT.
# Salida: ~/e2e-droidloom.log y tags de logcat E2E.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
TAG=termux-bootstrap
URL=https://github.com/Leonisaurov/termux-nix/releases/download/bootstrap
SHA=1b3dc3bd0f29724f133b99d0104d798af5769bfc043e8b7a6f71cd14047bdc97
ART=$HOME/bootstrap-x86_64.tar.gz
OUT=$HOME/e2e-droidloom.log
: > "$OUT"

say() {
  printf 'E2E %s\n' "$*" >> "$OUT"
  /system/bin/log -t E2E "$*" 2>/dev/null || true
}

say "inicio $(date)"
say "prefix=$PREFIX"

cd "$HOME" || exit 1

# renameat2 se invoca por syscall desde python3 (Bionic no exporta el simbolo).
if ! command -v python3 >/dev/null 2>&1; then
  say "instalando python3 (antes del swap)"
  # En este dispositivo pkg ya puede ser el shim de Nix (sin flag -y); si no,
  # se usa apt-get directamente.
  if pkg install python >> "$OUT" 2>&1; then
    say "python3 via pkg"
  else
    apt-get update >> "$OUT" 2>&1
    apt-get install -y python >> "$OUT" 2>&1 \
      || { say "FAIL python3"; exit 1; }
    say "python3 via apt-get"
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

say "prepare"
bash "$HOME/termux-nix-bootstrap" prepare --artifact "$ART" \
  --sha256 "$SHA" >> "$OUT" 2>&1 || { say "FAIL prepare"; exit 1; }
say "PASS prepare"

say "swap"
bash "$HOME/termux-nix-bootstrap" install --swap --yes >> "$OUT" 2>&1 \
  || { say "FAIL swap"; exit 1; }
say "PASS swap (esta sesion muere aqui: el prefijo cambio)"

# Si seguimos vivos tras el swap, el resto corre en la sesion nueva via
# un segundo script; este marcador lo indica.
say "SWAP-DONE"
