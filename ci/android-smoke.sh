#!/data/data/com.termux/files/usr/bin/bash
# Smoke de Nix for Termux dentro de un AVD de CI (Termux debug APK, run-as).
# Se ejecuta como el uid de la app, con el bootstrap extraído en ~/nixboot/usr.
# No hace swap: valida el binario y la cache igual que se hizo en el teléfono
# en staging, sin tocar el prefijo de Termux.
#
# Variables:
#   BOOT      raíz del bootstrap (default $TERMUX_HOME/nixboot/usr)
#   SSL4      directorio con libcrypto.so.4/libssl.so.4 del .deb de Termux
#   EXTRA_LIB directorio extra de libs (para el binario rev.1/rev.2 suelto)
set -u
FAIL=0
ok()  { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }
skip() { echo "SKIP: $1"; }

TERMUX_HOME=${TERMUX_HOME:-/data/data/com.termux/files/home}
# Bajo `run-as` no hay PATH ni TMPDIR de Termux: sin esto nix busca /tmp y
# curl/pgrep no se encuentran (medido en CI).
export PATH=/data/data/com.termux/files/usr/bin:$PATH
export TMPDIR=${TMPDIR:-/data/data/com.termux/files/usr/tmp}
mkdir -p "$TMPDIR" 2>/dev/null || true
BOOT=${BOOT:-$TERMUX_HOME/nixboot/usr}
NIX=$(ls -d "$BOOT"/nix/store/*-nix-2.36.0-termux/bin/nix 2>/dev/null | head -1)
[ -x "$NIX" ] || { echo "no hay binario nix en $BOOT"; exit 1; }
echo "binario: $NIX"
cat "$BOOT"/nix/store/*-nix-2.36.0-termux/share/nix/termux-build-marker.txt 2>/dev/null || true

libs=""
for d in "$BOOT"/nix/store/*/lib "$BOOT"/lib ${SSL4:-} ${EXTRA_LIB:-}; do
    [ -d "$d" ] && libs="$libs$d:"
done
export LD_LIBRARY_PATH="$libs"

# El store lógico DEBE ser el del narinfo publicado
# ($PREFIX/nix/store); el estado sí puede ser temporal.
STORE=${NIX_STORE_DIR:-/data/data/com.termux/files/usr/nix/store}
export NIX_STORE_DIR="$STORE"
export NIX_STATE_DIR=${NIX_STATE_DIR:-$TERMUX_HOME/smoke/state}
export NIX_LOG_DIR=${NIX_LOG_DIR:-$TERMUX_HOME/smoke/log}
export NIX_CONF_DIR=${NIX_CONF_DIR:-$TERMUX_HOME/smoke/conf}
mkdir -p "$NIX_STORE_DIR" "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = x86_64-android
substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64
require-sigs = true
trusted-public-keys = termux-catalog:uBAnBNJofT62+/hOuvI1ZWMc8s7+RSJLK2U2TbEqtIw=
http-connections = 4
connect-timeout = 10
stalled-download-timeout = 60
filetransfer-retry-attempts = 3
EOF

echo "== nix --version"
if "$NIX" --version; then ok "nix --version"; else bad "nix --version"; fi

echo "== prefetch local (añade al store; aquí moría el SIGSYS)"
printf 'hola desde el AVD\n' > "$TERMUX_HOME/fichero.txt"
if "$NIX" store prefetch-file "file://$TERMUX_HOME/fichero.txt"; then ok "prefetch local"; else bad "prefetch local"; fi

P=""
if [ "${SMOKE_LOCAL_ONLY:-0}" = 1 ]; then
    skip "copy de hello desde cache (SMOKE_LOCAL_ONLY=1: uid de app sin red en AVD 16 KiB)"
    skip "flake build/run termux#hello (SMOKE_LOCAL_ONLY=1)"
    echo "== eval local (sin red)"
    if [ "$("$NIX" eval --expr '1 + 1' 2>"$TERMUX_HOME/smoke/eval.err")" = "2" ]; then
        ok "nix eval local (1 + 1 = 2)"
    else
        bad "nix eval local"
        cat "$TERMUX_HOME/smoke/eval.err"
    fi
    if "$NIX" eval --raw --expr 'builtins.currentSystem' 2>"$TERMUX_HOME/smoke/system.err" \
            | grep -qx 'x86_64-android'; then
        ok "nix eval currentSystem=x86_64-android"
    else
        bad "nix eval currentSystem"
        cat "$TERMUX_HOME/smoke/system.err"
    fi
else
    echo "== copy de hello desde la cache publicada"
    P=$(curl -fsSL https://leonisaurov.github.io/termux-nix/cache/x86_64/catalog.tsv \
        | awk -F'\t' '$1=="hello"{print $3; exit}')
    echo "hello: ${P:-no encontrado}"
    if [ -n "${P:-}" ] && "$NIX" copy --from https://leonisaurov.github.io/termux-nix/cache/x86_64 "$P"; then
        ok "copy desde cache"
        H="$STORE/$(basename "$P")/bin/hello"
        if [ -x "$H" ] && "$H" | grep -q 'Hello, world!'; then ok "hello ejecuta"; else bad "hello ejecuta"; fi
    else
        bad "copy desde cache"
    fi
fi

# Flake del catálogo (si el bootstrap lo incluye): registro local `termux`,
# búsqueda sin descargas y build del canario con el MISMO store path.
FLAKE=$BOOT/nix/etc/termux-flake
if [ -f "$FLAKE/flake.nix" ]; then
    REG=$TERMUX_HOME/smoke/flake-registry.json
    mkdir -p "$TERMUX_HOME/smoke"
    printf '{"version":2,"flakes":[{"from":{"type":"indirect","id":"termux"},"to":{"type":"path","path":"%s"}}]}\n' \
        "$FLAKE" > "$REG"
    if "$NIX" search --json --option flake-registry "$REG" termux hello \
            > "$TERMUX_HOME/smoke/search.json" 2>"$TERMUX_HOME/smoke/search.err" \
            && grep -q '"description"' "$TERMUX_HOME/smoke/search.json"; then
        ok "flake search termux hello"
    else
        bad "flake search termux hello"
        cat "$TERMUX_HOME/smoke/search.err"
    fi
    if [ -n "${P:-}" ]; then
        exp=$STORE/${P##*/}
        if out=$("$NIX" build --no-link --print-out-paths \
                --option flake-registry "$REG" termux#hello 2>"$TERMUX_HOME/smoke/flakebuild.err") \
                && [ "$out" = "$exp" ]; then
            ok "flake build termux#hello reutiliza el path publicado"
        else
            bad "flake build termux#hello (got '$out', expected '$exp')"
            cat "$TERMUX_HOME/smoke/flakebuild.err"
        fi
    fi
    if [ "${SMOKE_LOCAL_ONLY:-0}" != 1 ]; then
        if "$NIX" run --option flake-registry "$REG" termux#hello \
                > "$TERMUX_HOME/smoke/flakerun.out" 2>"$TERMUX_HOME/smoke/flakerun.err" \
                && grep -q 'Hello, world!' "$TERMUX_HOME/smoke/flakerun.out"; then
            ok "flake run termux#hello"
        else
            bad "flake run termux#hello"
            cat "$TERMUX_HOME/smoke/flakerun.err"
        fi
    fi
else
    echo "SKIP: el bootstrap no incluye termux-flake (bootstrap anterior a M12)"
fi

echo "RESULTADO: FAILS=$FAIL"
exit $FAIL
