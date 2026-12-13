#!/data/data/com.termux/files/usr/bin/bash
# Fase 2 del E2E en DroidLoom: se ejecuta en una SESION NUEVA tras el swap.
# El prefijo activo ya es el bootstrap de Nix. Ejercita pkg contra la cache
# HTTPS y revierte el bootstrap al prefijo APT anterior.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
OUT=$HOME/e2e-droidloom.log
pass=0; fail=0

say() { printf 'E2E %s\n' "$*" >> "$OUT"; /system/bin/log -t E2E "$*" 2>/dev/null || true; }
ok()  { pass=$((pass+1)); say "PASS $*"; }
bad() { fail=$((fail+1)); say "FAIL $*"; }
run() { # nombre comando...
  local name=$1; shift
  if "$@" >> "$OUT" 2>&1; then ok "$name"; else bad "$name"; fi
}

say "fase2 inicio"
run "bash del prefijo nuevo" "$PREFIX/bin/bash" -c 'echo bash-ok'
run "nix --version" "$PREFIX/bin/nix" --version
run "pkg help" "$PREFIX/bin/pkg" help
[ ! -e "$PREFIX/bin/apt-get" ] && ok "sin apt-get" || bad "apt-get sigue presente"
run "perfil por defecto" test -e "$PREFIX/nix/var/nix/profiles/default"
run "require-sigs" grep -q '^require-sigs = true' "$PREFIX/nix/etc/nix.conf"

# M10.1 (distinto de M9f): build B de CI (revisión 1 + marcador) y
# verificación de firma en pkg update (sin excepción 404).
run "M10.1 marcador build B" test -f "$PREFIX/share/nix/termux-build-marker.txt"
run "M10.1 catalogo trae nix 2.36.0-1" grep -Pq '^nix\t2\.36\.0-1\t' "$PREFIX/nix/etc/catalog.tsv"
run "M10.1 openssl CLI presente" "$PREFIX/bin/openssl" version

run "pkg update (firma obligatoria)" "$PREFIX/bin/pkg" update
run "M10.1 firma del catalogo guardada" test -s "$PREFIX/nix/etc/catalog.tsv.sig"
run "pkg install 7zip" "$PREFIX/bin/pkg" install 7zip
run "pkg list-installed" "$PREFIX/bin/pkg" list-installed
run "7zz en PATH del perfil" "$PREFIX/bin/pkg" run bash -c 'command -v 7zz'
run "pkg files 7zip" "$PREFIX/bin/pkg" files 7zip
run "pkg info 7zip" "$PREFIX/bin/pkg" info 7zip
run "pkg search 7zip" "$PREFIX/bin/pkg" search '^7zip$'
gen1=$(readlink -f "$PREFIX/nix/var/nix/profiles/default" || true)
run "pkg reinstall 7zip" "$PREFIX/bin/pkg" reinstall 7zip
gen2=$(readlink -f "$PREFIX/nix/var/nix/profiles/default" || true)
[ -n "$gen1" ] && [ "$gen1" != "$gen2" ] && ok "reinstall genera generacion nueva" \
  || bad "reinstall no cambio la generacion"
run "pkg rollback" "$PREFIX/bin/pkg" rollback
run "pkg upgrade" "$PREFIX/bin/pkg" upgrade
run "pkg remove 7zip" "$PREFIX/bin/pkg" remove 7zip
run "pkg clean" "$PREFIX/bin/pkg" clean

say "rollback del bootstrap"
bash "$PREFIX/nix/bin/termux-nix-bootstrap" rollback --yes >> "$OUT" 2>&1 \
  && ok "bootstrap rollback" || bad "bootstrap rollback"
[ -x "$PREFIX/bin/apt-get" ] && ok "APT de vuelta" || bad "APT no volvio"
[ -x "$PREFIX/bin/dpkg" ] && ok "DPKG de vuelta" || bad "DPKG no volvio"

say "resumen: $pass PASS / $fail FAIL"
