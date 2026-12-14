#!/data/data/com.termux/files/usr/bin/bash
# Matriz de validación M11 en teléfono físico (Termux + Nix instalado).
# Se ejecuta DENTRO del dispositivo; los tiempos son reales del hardware y
# documentan la latencia de nix-env+activación (ver PROGRESS.md, M11).
# Validación integral M11 en el prefijo Nix del teléfono físico.
# Se ejecuta en background: la activación de miles de entradas tarda minutos
# y un solo comando puede superar el timeout de cualquier cliente.
LOG=$HOME/m11-boot/validate.log
: > "$LOG"
FAIL=0
ok()  { echo "PASS: $1" >>"$LOG"; }
bad() { echo "FAIL: $1" >>"$LOG"; FAIL=$((FAIL+1)); }
run() { # descripcion comando...
  local desc="$1"; shift
  local t0=$(date +%s)
  echo "=== $desc: $*" >>"$LOG"
  timeout 1800 "$@" >>"$LOG" 2>&1
  local rc=$?
  local dt=$(( $(date +%s) - t0 ))
  if [ $rc -eq 0 ]; then ok "$desc (${dt}s)"; else bad "$desc (rc=$rc, ${dt}s)"; fi
  return $rc
}
exec 2>&1

echo "## contexto $(date -u +%FT%TZ)"
id; grep -E 'Seccomp' /proc/self/status; uname -m
cat "$PREFIX/nix/store"/*-nix-2.36.0-termux/share/nix/termux-build-marker.txt 2>/dev/null

run "nix --version" nix --version
run "nix eval" nix eval --expr '1+1'
run "store info" nix store info
run "pkg update (firma obligatoria)" pkg update

echo "## paquetes representativos"
run "pkg install ripgrep" pkg install ripgrep
run "rg --version" rg --version
run "pkg install git" pkg install git
run "git --version" git --version
run "pkg install python" pkg install python
run "python3 -c" python3 -c 'print(6*7)'
run "pkg install curl" pkg install curl
run "curl --version" curl --version
run "curl GET https" curl -fsS -o /dev/null https://leonisaurov.github.io/termux-nix/
run "pkg install openssl" pkg install openssl
run "openssl version" openssl version
run "pkg install 7zip" pkg install 7zip
run "7z --version" 7z --version

echo "## ciclo install/remove/reinstall/upgrade/rollback"
run "pkg remove ripgrep" pkg remove ripgrep
if command -v rg >/dev/null 2>&1; then bad "rg sigue presente tras remove"; else ok "rg ausente tras remove"; fi
run "pkg install ripgrep (de nuevo)" pkg install ripgrep
run "rg tras reinstalar" rg --version
run "pkg reinstall hello" pkg reinstall hello
run "hello tras reinstall" hello
run "pkg upgrade" pkg upgrade
run "pkg rollback" pkg rollback
run "hello tras rollback" hello

echo "## generaciones y GC"
run "nix-env --list-generations" nix-env -p "$PREFIX/nix/var/nix/profiles/default" --list-generations
run "pkg clean --dry-run" pkg clean --dry-run
run "pkg clean (GC real)" pkg clean
run "hello tras GC" hello

echo "## interrupción: matar una descarga a mitad y reintentar"
( pkg install ncurses >"$HOME/m11-boot/interrupt.log" 2>&1 & echo $! >"$HOME/m11-boot/interrupt.pid" )
sleep 8
kill -9 "$(cat "$HOME/m11-boot/interrupt.pid")" 2>/dev/null || true
echo "descarga interrumpida con SIGKILL" >>"$LOG"
run "nix store verify tras interrupción" nix store verify --no-contents
run "pkg install ncurses (reintento)" pkg install ncurses
run "tput tras reintento" tput cols </dev/null

echo "## estado final"
termux-nix status >>"$LOG" 2>&1
df -h "$PREFIX" >>"$LOG" 2>&1
du -sh "$PREFIX/nix/store" >>"$LOG" 2>&1
echo "RESULTADO: FAILS=$FAIL" >>"$LOG"
echo "VALIDACION-TERMINADA FAILS=$FAIL"
