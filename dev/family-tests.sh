#!/data/data/com.termux/files/usr/bin/bash
# Pruebas funcionales representativas por familia (M10 F8) contra la binary
# cache HTTPS publicada. Se ejecuta DENTRO de Termux Runtime (env
# recipe-test) sobre un store falso desechable: descarga solo los NAR del
# cierre de cada familia (require-sigs=true, clave de producción) y ejecuta
# el binario real de cada paquete desde su store path.
#
# Uso dentro del entorno: bash /host/dev/family-tests.sh [catalog.tsv]
# (default: /host/build/m10-audit/catalog.tsv, el publicado en Pages).
set -uo pipefail

CATALOG=${1:-/host/build/m10-audit/catalog.tsv}
ARCH=${ARCH:-x86_64}
BASE="https://leonisaurov.github.io/termux-nix/cache/$ARCH"
PUB="termux-catalog:uBAnBNJofT62+/hOuvI1ZWMc8s7+RSJLK2U2TbEqtIw="
REAL=${PREFIX:-/data/data/com.termux/files/usr}
DEMO=$HOME/m10-family
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS $*"; }
bad() { fail=$((fail+1)); echo "FAIL $*"; }

fam_path() { awk -F'\t' -v n="$1" '$1 == n { print $3; exit }' "$CATALOG"; }

rm -rf "$DEMO"
mkdir -p "$DEMO/store" "$DEMO/state" "$DEMO/log" "$DEMO/conf" "$DEMO/tmp"
# El store debe ser el canónico del prefijo: los paths del catálogo solo
# son realizables con ese store-dir (exactamente como en el dispositivo).
export NIX_STORE_DIR=$REAL/nix/store
export NIX_STATE_DIR=$DEMO/state
export NIX_LOG_DIR=$DEMO/log
export NIX_CONF_DIR=$DEMO/conf
export TMPDIR=$DEMO/tmp
# Caché de narinfos aislada: la del entorno puede traer URLs viejas (hex).
export XDG_CACHE_HOME=$DEMO/cache
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = $ARCH-android
substituters = $BASE
trusted-public-keys = $PUB
require-sigs = true
narinfo-cache-negative-ttl = 0
narinfo-cache-positive-ttl = 0
connect-timeout = 10
stalled-download-timeout = 60
filetransfer-retry-attempts = 3
EOF
[ -f "$CATALOG" ] || { echo "FAIL falta el catalog.tsv: $CATALOG"; exit 1; }
"$REAL/bin/nix-store" --init

# Cada familia con su sonda real (salida esperada comprobada aparte).
t() { # nombre comando...
    local name=$1; shift
    if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi
}
expect() { # nombre esperado comando... (el binario debe existir)
    local name=$1 want=$2; shift 2
    [ -x "$1" ] || { bad "$name (binario ausente: $1)"; return; }
    local out
    out=$("$@" 2>&1 | head -1)
    case "$out" in *"$want"*) ok "$name ($out)" ;; *) bad "$name (esperado '$want', fue '$out')" ;; esac
}
expect_exact() { # nombre esperado comando... (salida exacta)
    local name=$1 want=$2; shift 2
    local out
    out=$("$@" 2>&1 | head -1)
    [ "$out" = "$want" ] && ok "$name ($out)" || bad "$name (esperado '$want', fue '$out')"
}

for pkg in hello bc python curl git openssl-tool 7zip coreutils libxml2-utils sqlite; do
    p=$(fam_path "$pkg")
    if [ -n "$p" ] && "$REAL/bin/nix-store" --realise "$p" >>"$DEMO/realise.log" 2>&1; then
        ok "$pkg realizado desde la cache HTTPS"
    else
        bad "$pkg realizado desde la cache HTTPS"
    fi
done

expect "hello: saludo" "Hello, world!" "$(fam_path hello)/bin/hello"
expect_exact "bc: 2+3" "5" bash -c "echo '2+3' | '$(fam_path bc)/bin/bc'"
expect "python: intérprete" "1024" "$(fam_path python)/bin/python3" -c 'print(2**10)'
expect "curl: versión" "curl" "$(fam_path curl)/bin/curl" --version
expect "git: versión" "git version" "$(fam_path git)/bin/git" --version
expect "openssl: versión" "OpenSSL" "$(fam_path openssl-tool)/bin/openssl" version
t "7zip: lista formatos" "$(fam_path 7zip)/bin/7zz" i
expect "coreutils: ls" "GNU coreutils" "$(fam_path coreutils)/bin/ls" --version
t "libxml2: xmllint" "$(fam_path libxml2-utils)/bin/xmllint" --version
expect "sqlite: versión" "3." "$(fam_path sqlite)/bin/sqlite3" --version

echo "resumen: $pass PASS / $fail FAIL"
[ "$fail" -eq 0 ]
