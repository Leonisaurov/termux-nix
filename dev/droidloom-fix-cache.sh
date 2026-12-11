#!/data/data/com.termux/files/usr/bin/bash
# Prepara el Termux de DroidLoom (modo coexistencia M8) para el E2E del
# bootstrap: apunta nix.conf a la cache HTTPS publicada, refresca el catalogo
# e instala python3 (necesario para renameat2 en el intercambio).
set -uo pipefail
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
CONF=$PREFIX/nix/etc/nix.conf
KEY="termux-catalog:uBAnBNJofT62+/hOuvI1ZWMc8s7+RSJLK2U2TbEqtIw="
say() { echo "FIX $*"; /system/bin/log -t E2E "FIX $*" 2>/dev/null || true; }

mkdir -p "$(dirname "$CONF")"
[ -f "$CONF" ] && grep -q '^substituters' "$CONF" \
  && sed -i 's|^substituters = .*|substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64|' "$CONF" \
  || printf 'substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64\n' >> "$CONF"
grep -q '^trusted-public-keys' "$CONF" \
  && sed -i "s|^trusted-public-keys = .*|trusted-public-keys = $KEY|" "$CONF" \
  || printf 'trusted-public-keys = %s\n' "$KEY" >> "$CONF"
grep -q '^require-sigs' "$CONF" || printf 'require-sigs = true\n' >> "$CONF"
printf 'connect-timeout = 10\nstalled-download-timeout = 60\nfiletransfer-retry-attempts = 3\n' >> "$CONF"
say "nix.conf actualizado"

say "pkg update"
"$PREFIX/nix/bin/termux-nix" pkg update || { say "FAIL update"; exit 1; }
say "pkg install python"
"$PREFIX/nix/bin/termux-nix" pkg install python || { say "FAIL install python"; exit 1; }
say "python3 listo: $(command -v python3 || echo ninguno)"
