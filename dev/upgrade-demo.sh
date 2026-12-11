#!/data/data/com.termux/files/usr/bin/bash
# Demostración M10 (F5): actualización real entre versiones distintas de los
# paquetes propios nix/libblake3/termux-nix con `pkg upgrade` del gestor, y
# rollback a la generación anterior.
#
# Se ejecuta DENTRO de Termux Runtime (env recipe-test, que aporta el nix
# real) sobre un prefijo falso desechable: construye payloads v1 y v2 de
# cada paquete propio (add-fixed, con marcador visible), los instala desde
# un catalog.tsv local, actualiza el catálogo a v2, ejecuta `pkg upgrade`
# con el frontend real (scripts/termux-nix) y comprueba marcadores y que
# `nix --version` sigue funcionando; después `pkg rollback` a v1.
#
# Los payloads nix/libblake3 son fixtures de laboratorio (symlinks a los
# binarios reales del entorno + marcador): lo que se demuestra es el
# mecanismo de upgrade/rollback del gestor entre versiones, no un rebuild
# de Nix (eso es CI build.yml). No toca el prefijo real del entorno.
set -euo pipefail

HOST=$(cd "$(dirname "$0")/.." && pwd)
REAL=${PREFIX:-/data/data/com.termux/files/usr}
DEMO=$HOME/m10-demo
PFX=$DEMO/usr
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS $*"; }
bad() { fail=$((fail+1)); echo "FAIL $*"; }
chk() { if "$@" >/dev/null 2>&1; then ok "$1 $2 $3"; else bad "$1 $2 $3"; fi; }

rm -rf "$DEMO"
mkdir -p "$PFX/nix/store" "$PFX/nix/var/nix" "$PFX/nix/log" "$PFX/nix/etc" \
         "$PFX/bin" "$PFX/tmp" "$DEMO/build"
export PREFIX=$PFX
export NIX_STORE_DIR=$PFX/nix/store
export NIX_STATE_DIR=$PFX/nix/var/nix
export NIX_LOG_DIR=$PFX/nix/log
export NIX_CONF_DIR=$PFX/nix/etc
export TMPDIR=$PFX/tmp
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = x86_64-android
require-sigs = false
EOF
for t in nix nix-env nix-store nix-collect-garbage; do
    ln -sf "$REAL/bin/$t" "$PFX/bin/$t"
done
# Fixture de laboratorio: las herramientas copiadas por el motor buscan sus
# libs en $PFX/lib (RUNPATH roto al copiarlas fuera). En un prefijo real las
# aporta la propia generación; aquí se enlazan las del entorno para que el
# motor pueda trabajar. (No es ocultar una incompatibilidad: el escenario
# del dispositivo tiene esas libs en la generación activada.)
mkdir -p "$PFX/lib"
for f in "$REAL"/lib/*.so*; do
    [ -e "$f" ] && ln -sf "$f" "$PFX/lib/$(basename "$f")"
done
"$REAL/bin/nix-store" --init

# Payload propio: dir con marcador + meta; add-fixed -> store path.
mkpayload() { # name version marker extra-setup-fn
    local name=$1 version=$2 marker=$3 setup=$4 dir out
    dir=$DEMO/build/$name-$version
    mkdir -p "$dir/share" "$dir/nix-support"
    printf 'marker:%s:%s\n' "$name" "$marker" > "$dir/share/$name-marker.txt"
    printf 'pkg=%s\nversion=%s\narch=x86_64\n' "$name" "$version" \
        > "$dir/nix-support/termux-meta"
    "$setup" "$dir"
    out=$(nix-store --add-fixed --recursive sha256 "$dir")
    printf '%s\n' "$out"
}
setup_nix() {
    mkdir -p "$1/bin"
    for t in nix nix-env nix-store nix-collect-garbage; do
        ln -sf "$REAL/bin/$t" "$1/bin/$t"
    done
}
setup_lib() {
    mkdir -p "$1/lib"
    for f in "$REAL"/lib/libblake3.so*; do
        [ -e "$f" ] && ln -sf "$f" "$1/lib/$(basename "$f")"
    done
}
setup_hello() {
    mkdir -p "$1/bin"
    local ver
    ver=$(sed -n 's/^version=//p' "$1/nix-support/termux-meta" | cut -d= -f2)
    printf '#!/bin/sh\necho "hello %s (m10-demo)"\n' "$ver" > "$1/bin/hello"
    chmod 755 "$1/bin/hello"
}
setup_tools() {
    mkdir -p "$1/nix/bin" "$1/nix/etc"
    local ver marker
    ver=$(sed -n 's/^version=//p' "$1/nix-support/termux-meta" | cut -d= -f2)
    marker=$(cat "$1/share/termux-nix-marker.txt")
    install -m 755 "$HOST/scripts/termux-nix" "$1/nix/bin/termux-nix"
    printf '# m10-demo %s %s\n' "$ver" "$marker" >> "$1/nix/bin/termux-nix"
    install -m 755 "$HOST/scripts/termux-nix-activate" "$1/nix/bin/termux-nix-activate"
    install -m 755 "$HOST/scripts/termux-nix-bootstrap" "$1/nix/bin/termux-nix-bootstrap"
    install -m 755 "$HOST/scripts/nix-bootstrap-init" "$1/nix/bin/nix-bootstrap-init"
    install -m 644 "$HOST/scripts/essential.txt" "$1/nix/etc/essential.txt"
}

TN() { PREFIX=$PFX bash "$HOST/scripts/termux-nix" "$@"; }
OLDNIX=$REAL/bin/nix

declare -A V1 V2
for spec in "nix 2.36.0 2.36.1 setup_nix" \
            "libblake3 1.8.9 1.8.10 setup_lib" \
            "termux-nix m10v1 m10v2 setup_tools" \
            "hello 2.12.3 2.12.4 setup_hello"; do
    set -- $spec
    V1[$1]=$(mkpayload "$1" "$2" "v1-$3" "$4")
    V2[$1]=$(mkpayload "$1" "$3" "v2-$3" "$4")
done
# El motor de activación debe existir antes de la primera activación
# (igual que en el bootstrap, que lo copia y luego activa con replace);
# el frontend termux-nix NO se pre-copia: llega enlazado desde v1 y así el
# upgrade a v2 se ve en $PFX/nix/bin/termux-nix.
mkdir -p "$PFX/nix/bin"
for s in termux-nix-activate termux-nix-bootstrap nix-bootstrap-init; do
    install -m 755 "$HOST/scripts/$s" "$PFX/nix/bin/$s"
done
cp "$HOST/scripts/essential.txt" "$PFX/nix/etc/essential.txt"

write_catalog() { # version: 1|2
    local v=$1 out=$PFX/nix/etc/catalog.tsv
    : > "$out"
    if [ "$v" = 1 ]; then
        printf 'nix\t2.36.0\t%s\n' "${V1[nix]}" >> "$out"
        printf 'libblake3\t1.8.9\t%s\n' "${V1[libblake3]}" >> "$out"
        printf 'termux-nix\tm10v1\t%s\n' "${V1[termux-nix]}" >> "$out"
        printf 'hello\t2.12.3\t%s\n' "${V1[hello]}" >> "$out"
    else
        printf 'nix\t2.36.1\t%s\n' "${V2[nix]}" >> "$out"
        printf 'libblake3\t1.8.10\t%s\n' "${V2[libblake3]}" >> "$out"
        printf 'termux-nix\tm10v2\t%s\n' "${V2[termux-nix]}" >> "$out"
        printf 'hello\t2.12.4\t%s\n' "${V2[hello]}" >> "$out"
    fi
}
write_catalog 1

echo "== install v1"
TN pkg install nix libblake3 termux-nix hello || bad "pkg install v1"
chk test -f "$PFX/share/nix-marker.txt"
grep -q 'marker:nix:v1-2.36.1' "$PFX/share/nix-marker.txt" && ok "nix v1 instalado" || bad "nix v1"
grep -q 'marker:libblake3:v1-1.8.10' "$PFX/share/libblake3-marker.txt" && ok "libblake3 v1" || bad "libblake3 v1"
[ "$("$PFX/bin/hello")" = "hello 2.12.3 (m10-demo)" ] && ok "hello v1 ejecuta" || bad "hello v1"
"$OLDNIX" --version >/dev/null && ok "nix --version en v1"

echo "== catalog v2 + pkg upgrade (versiones distintas)"
write_catalog 2
TN pkg upgrade || bad "pkg upgrade a v2"
grep -q 'marker:nix:v2-2.36.1' "$PFX/share/nix-marker.txt" && ok "nix v2 tras upgrade" || bad "nix v2"
grep -q 'marker:libblake3:v2-1.8.10' "$PFX/share/libblake3-marker.txt" && ok "libblake3 v2" || bad "libblake3 v2"
grep -q '# m10-demo m10v2 ' "$PFX/nix/bin/termux-nix" && ok "termux-nix v2 en nix/bin" || bad "termux-nix v2"
[ "$("$PFX/bin/hello")" = "hello 2.12.4 (m10-demo)" ] && ok "hello v2 tras upgrade" || bad "hello v2"
"$PFX/bin/nix" --version >/dev/null 2>&1 && ok "nix ejecuta tras auto-upgrade" || bad "nix tras auto-upgrade"

echo "== no-op: segundo upgrade sin cambios de catálogo"
TN pkg upgrade > "$DEMO/noop.log" 2>&1
cat "$DEMO/noop.log"
grep -q 'versión del catálogo' "$DEMO/noop.log" && ok "upgrade no-op detectado" || bad "upgrade no-op"

echo "== rollback a v1"
TN pkg rollback || bad "pkg rollback"
grep -q 'marker:nix:v1-2.36.1' "$PFX/share/nix-marker.txt" && ok "nix de vuelta en v1" || bad "rollback nix"
grep -q 'marker:libblake3:v1-1.8.10' "$PFX/share/libblake3-marker.txt" && ok "libblake3 de vuelta en v1" || bad "rollback lib"
grep -q '# m10-demo m10v1 ' "$PFX/nix/bin/termux-nix" \
    && ok "termux-nix de vuelta en v1" || bad "rollback termux-nix"
[ "$("$PFX/bin/hello")" = "hello 2.12.3 (m10-demo)" ] && ok "hello de vuelta en v1" || bad "rollback hello"

echo "resumen: $pass PASS / $fail FAIL"
[ "$fail" -eq 0 ]
