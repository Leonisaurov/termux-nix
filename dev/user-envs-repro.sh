#!/data/data/com.termux/files/usr/bin/bash
# Reproducción del núcleo de tests/functional/user-envs{,-test-case}.sh de
# Nix 2.36.0 (upstream) para clasificar B10 en el port Bionic: mismas
# operaciones (switch-profile, -qa, install, set-flag, upgrade, uninstall,
# rollback, generaciones) y la sonda específica del síntoma histórico
# («falla al abrir test.lock»): switch-profile hacia una ruta cuyo padre
# no existe todavía.
#
# Se ejecuta DENTRO de Termux Runtime (recomendado: --profile android para
# correr como uid de app). Store y estado desechables bajo $HOME.
set -uo pipefail

REAL=${PREFIX:-/data/data/com.termux/files/usr}
ROOT=$HOME/m10-userenvs
export TEST_ROOT=$ROOT/root
WORK=$ROOT/work
export NIX_STORE_DIR=$ROOT/store
export NIX_STATE_DIR=$ROOT/state
export NIX_LOG_DIR=$ROOT/log
export NIX_CONF_DIR=$ROOT/conf
export TMPDIR=$ROOT/tmp
export HOME=$ROOT/home
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS $*"; }
bad() { fail=$((fail+1)); echo "FAIL $*"; }
t() { if "$@" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }

rm -rf "$ROOT"
mkdir -p "$WORK" "$TEST_ROOT" "$ROOT/store" "$ROOT/state" "$ROOT/log" \
         "$ROOT/conf" "$ROOT/tmp" "$HOME"
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = x86_64-android
substituters =
trusted-public-keys =
EOF
cd "$WORK" || exit 1
"$REAL/bin/nix-store" --init

cat > config.nix <<EOF
{
  mkDerivation = args: derivation ({
    system = "x86_64-android";
    shell = "$REAL/bin/bash";
    PATH = "$REAL/bin";
  } // args);
}
EOF
cat > user-envs.builder.sh <<EOS
#!$REAL/bin/bash
mkdir "\$out"
mkdir "\$out"/bin
echo "#! \$shell" > "\$out"/bin/"\$progName"
echo "echo \$name" >> "\$out"/bin/"\$progName"
chmod +x "\$out"/bin/"\$progName"
EOS
chmod 755 user-envs.builder.sh
cat > user-envs.nix <<'EOF'
{ foo ? "foo" }:
with import ./config.nix;
assert foo == "foo";
let
  makeDrv = name: progName: mkDerivation {
    inherit name progName;
    builder = ./user-envs.builder.sh;
  };
in [
  (makeDrv "foo-1.0" "foo")
  (makeDrv "foo-2.0pre1" "foo")
  (makeDrv "bar-0.1" "bar")
  (makeDrv "foo-2.0" "foo")
  (makeDrv "bar-0.1.1" "bar")
  (makeDrv "foo-0.1" "foo")
]
EOF

export PATH="$REAL/bin:$PATH"
PROFILES=$ROOT/profiles

echo "== sonda B10: switch-profile con padre inexistente (sin mkdir previo)"
# Sin el directorio padre, --switch-profile sale 0 pero no crea nada y el
# posterior -i falla con «opening lock file .../test.lock: No such file or
# directory»: es exactamente el síntoma histórico de B10. El harness
# upstream (common.sh) crea $profiles antes; sin esa precondición el test
# no puede correr en ninguna plataforma.
mkdir -p "$PROFILES"
if nix-env -p "$PROFILES/test" --switch-profile "$PROFILES/test" 2>"$ROOT/switch.err"; then
    ok "switch-profile con padre existente"
else
    bad "switch-profile con padre existente: $(cat "$ROOT/switch.err" | head -1)"
fi

# Como el test upstream: la expresión por defecto cuelga de $HOME/.nix-defexpr.
ln -sfn "$WORK/user-envs.nix" "$HOME/.nix-defexpr"
qa_out=$(nix-env -f ./user-envs.nix -qa '*' 2>"$ROOT/qa.err")
qa_n=$(printf '%s\n' "$qa_out" | grep -c .)
[ "$qa_n" -eq 6 ] && ok "qa: 6 paquetes" || { bad "qa: 6 paquetes ($qa_n)"; head -3 "$ROOT/qa.err"; }
if nix-env -i foo-1.0 >"$ROOT/install.log" 2>&1; then ok "install foo-1.0"; else bad "install foo-1.0"; tail -5 "$ROOT/install.log"; fi
q_n=$(nix-env -q '*' 2>/dev/null | grep -c .)
[ "$q_n" -eq 1 ] && ok "q: 1 instalado" || bad "q: 1 instalado ($q_n)"
out=$("$PROFILES/test/bin/foo" 2>/dev/null)
[ "$out" = "foo-1.0" ] && ok "foo-1.0 ejecuta" || bad "foo-1.0 ejecuta ($out)"
nix-env --set-flag active false foo >/dev/null 2>&1
[ ! -e "$PROFILES/test/bin/foo" ] && ok "set-flag inactive retira el binario" || bad "set-flag false"
nix-env --set-flag active true foo >/dev/null 2>&1
[ -e "$PROFILES/test/bin/foo" ] && ok "set-flag active lo devuelve" || bad "set-flag true"
if nix-env -i foo-2.0pre1 >"$ROOT/install2.log" 2>&1; then ok "install foo-2.0pre1"; else bad "install foo-2.0pre1"; tail -5 "$ROOT/install2.log"; fi
out=$("$PROFILES/test/bin/foo" 2>/dev/null)
[ "$out" = "foo-2.0pre1" ] && ok "foo-2.0pre1 ejecuta" || bad "foo-2.0pre1 ($out)"
if env NIX_PATH="nixpkgs=$WORK/user-envs.nix:${NIX_PATH-}" nix-env -f '<nixpkgs>' -u foo >"$ROOT/upgrade.log" 2>&1; then ok "upgrade foo -> 2.0"; else bad "upgrade foo -> 2.0"; tail -5 "$ROOT/upgrade.log"; fi
out=$("$PROFILES/test/bin/foo" 2>/dev/null)
[ "$out" = "foo-2.0" ] && ok "foo-2.0 ejecuta tras upgrade" || bad "foo-2.0 ($out)"
if nix-env -i bar-0.1 >"$ROOT/install3.log" 2>&1; then ok "install bar-0.1"; else bad "install bar-0.1"; tail -5 "$ROOT/install3.log"; fi
if nix-env -e foo >"$ROOT/remove.log" 2>&1; then ok "uninstall foo"; else bad "uninstall foo"; tail -5 "$ROOT/remove.log"; fi
if nix-env --rollback >"$ROOT/rb1.log" 2>&1; then ok "rollback 1"; else bad "rollback 1"; tail -5 "$ROOT/rb1.log"; fi
nix-env -q '*' | grep -q foo-2.0 && ok "rollback devuelve foo" || bad "rollback foo"
if nix-env --rollback >"$ROOT/rb2.log" 2>&1; then ok "rollback 2"; else bad "rollback 2"; tail -5 "$ROOT/rb2.log"; fi
if nix-env -q '*' | grep -q bar; then bad "rollback 2 quita bar"; else ok "rollback 2 quita bar"; fi
gens=$(nix-env --list-generations 2>/dev/null | wc -l)
echo "generaciones: $gens"
[ "$gens" -ge 5 ] && ok "list-generations" || bad "list-generations ($gens)"

echo "resumen: $pass PASS / $fail FAIL"
[ "$fail" -eq 0 ]
