#!/data/data/com.termux/files/usr/bin/bash
# E2E del bootstrap independiente dentro de Termux Runtime (o DroidLoom).
#
# Instala el artefacto publicado con el mecanismo usr-n (prepare + swap),
# comprueba el prefijo nuevo y el ciclo de pkg, y vuelve al prefijo anterior.
#
# Uso:
#   termux-runtime run --env recipe-test -- bash /host/dev/bootstrap-e2e.sh \
#       /host/ruta/bootstrap-x86_64.tar.gz [sha256]
#
# Variables: PREFIX (default Termux), KEEP_PREFIX=1 para no deshacer al final.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
artifact=${1:?falta el artefacto}
sha=${2:-}
host=$(cd "$(dirname "$0")/.." && pwd)
dest=$PREFIX-n
passes=0
fails=0
log=/data/data/com.termux/files/home/bootstrap-e2e.log
: > "$log"

pass() { passes=$((passes + 1)); printf 'PASS %s\n' "$*"; }
fail() { fails=$((fails + 1)); printf 'FAIL %s\n' "$*"; }
check() { # nombre comando...
    local name=$1; shift
    if "$@" >>"$log" 2>&1; then pass "$name"; else fail "$name (ver $log)"; fi
}
check_out() { # nombre patrón comando...
    local name=$1 pat=$2; shift 2
    local out
    out=$("$@" 2>>"$log") || { fail "$name (falló)"; return; }
    if printf '%s' "$out" | grep -q "$pat"; then pass "$name"; else fail "$name (sin $pat: $out)"; fi
}

echo "== preparar $artifact en $dest"
if [ "${FORCE_MV:-0}" != 1 ]; then
    # El fallback de doble mv depende de que /system/bin/linker64 siga
    # resolviendo tras mover el prefijo; en Termux Runtime es un enlace al
    # prefijo, así que el intercambio debe ser renameat2 (python3).
    command -v python3 >/dev/null \
        || { echo "E2E requiere python3 para renameat2 (o FORCE_MV=1 en un entorno con linker real)" >&2; exit 1; }
fi
if [ -f "$dest/nix/var/lib/termux-nix/bootstrap-swap.tsv" ]; then
    bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 || true
fi
if [ -e "$dest" ]; then
    mv "$dest" "$dest.old.$$" || { echo "no se puede apartar $dest" >&2; exit 1; }
fi
if ! bash "$host/scripts/termux-nix-bootstrap" prepare --artifact "$artifact" \
        --development-policy ${sha:+--sha256 "$sha"} --dest "$dest"; then
    echo "FAIL prepare"
    exit 1
fi
pass prepare

# En Termux Runtime /system es un enlace DENTRO del prefijo
# (/system -> .../usr/opt/aosp), así que al intercambiar el prefijo el runtime
# se queda sin linker. En Android real /system es independiente. Para el E2E se
# copia opt/aosp al prefijo nuevo; no forma parte del artefacto de producto.
if [ -L /system ] && [ ! -e "$dest/opt/aosp" ]; then
    system_target=$(readlink -f /system)
    if [ -n "$system_target" ] && [ -d "$system_target" ]; then
        mkdir -p "$dest/opt"
        cp -a "$system_target" "$dest/opt/aosp"
        echo "copiado opt/aosp al prefijo nuevo (Termux Runtime)"
    fi
fi
# Los shims del runtime (libbionic-compat, libuidshim) viven en el prefijo
# base y no son paquetes del catálogo. En Android real no existen.
for lib in libbionic-compat.so libuidshim.so; do
    if [ -e "$PREFIX/lib/$lib" ] && [ ! -e "$dest/lib/$lib" ]; then
        cp -a "$PREFIX/lib/$lib" "$dest/lib/$lib"
        echo "copiado $lib al prefijo nuevo (Termux Runtime)"
    fi
done

echo "== swap"
if ! bash "$host/scripts/termux-nix-bootstrap" install --swap --yes --development-policy; then
    fail "install --swap (se intenta rescate)"
    bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 || true
    echo "== resumen: $passes PASS / $fails FAIL"
    exit 1
fi
pass "install --swap"

echo "== prefijo nuevo"
check_out "bash del prefijo nuevo" "bash-ok" "$PREFIX/bin/bash" -c 'echo bash-ok'
check_out "nix --version" "nix" "$PREFIX/bin/nix" --version
check_out "pkg help" "pkg" "$PREFIX/bin/pkg" help
[ ! -e "$PREFIX/bin/apt-get" ] && pass "sin apt-get" || fail "apt-get sigue en el prefijo"
check "perfil por defecto" test -e "$PREFIX/nix/var/nix/profiles/default"
check "base de datos del store" test -e "$PREFIX/nix/var/nix/db/db.sqlite"

echo "== configuración del repositorio remoto"
conf=$PREFIX/nix/etc/nix.conf
check "require-sigs en nix.conf" grep -q '^require-sigs = true' "$conf"
check "trusted-public-keys en nix.conf" grep -q '^trusted-public-keys = ' "$conf"
check "substituters en nix.conf" grep -q '^substituters = https://' "$conf"

echo "== ciclo pkg"
# Paquete NO incluido en el bootstrap y presente en la cache plana.
pkgname=${PACKAGE:-7zip}
pkgcmd=${PKG_BIN:-7zz}
check "pkg update" "$PREFIX/bin/pkg" update
check "pkg install $pkgname" "$PREFIX/bin/pkg" install "$pkgname"
check_out "$pkgname instalado" "$pkgname" "$PREFIX/bin/pkg" list-installed
check_out "$pkgname en PATH del perfil" "$pkgcmd" "$PREFIX/bin/pkg" run bash -c "command -v $pkgcmd"
check "pkg files $pkgname" "$PREFIX/bin/pkg" files "$pkgname"
check "pkg info $pkgname" "$PREFIX/bin/pkg" info "$pkgname"
check "pkg search $pkgname" "$PREFIX/bin/pkg" search "^$pkgname$"
gen1=$(readlink -f "$PREFIX/nix/var/nix/profiles/default" || true)
check "pkg reinstall $pkgname" "$PREFIX/bin/pkg" reinstall "$pkgname"
gen2=$(readlink -f "$PREFIX/nix/var/nix/profiles/default" || true)
[ "$gen1" != "$gen2" ] && pass "reinstall crea generación nueva" \
    || fail "reinstall no cambió la generación"
check "pkg rollback" "$PREFIX/bin/pkg" rollback
gen3=$(readlink -f "$PREFIX/nix/var/nix/profiles/default" || true)
[ "$gen3" = "$gen1" ] && pass "rollback vuelve a la generación anterior" \
    || fail "rollback no volvió ($gen3 != $gen1)"
check "pkg upgrade" "$PREFIX/bin/pkg" upgrade
check "pkg remove $pkgname" "$PREFIX/bin/pkg" remove "$pkgname"
check "pkg clean" "$PREFIX/bin/pkg" clean

if [ "${KEEP_PREFIX:-0}" != 1 ]; then
    echo "== deshacer el bootstrap"
    # El rollback mueve $PREFIX: se ejecuta con el bash del prefijo anterior
    # (el que quedó en $dest), no con el que se está moviendo.
    check "bootstrap rollback" env PREFIX="$PREFIX" \
        bash "$PREFIX/nix/bin/termux-nix-bootstrap" rollback --yes
    # apt-get se niega a correr como root (el backend ns del laboratorio es
    # root); se comprueba que el prefijo APT volvió.
    check "APT de vuelta" test -x "$PREFIX/bin/apt-get"
    check "dpkg de vuelta" test -x "$PREFIX/bin/dpkg"
fi

echo "== resumen: $passes PASS / $fails FAIL"
[ "$fails" -eq 0 ]
