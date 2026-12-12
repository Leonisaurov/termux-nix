#!/data/data/com.termux/files/usr/bin/bash
# Demostración M10.1 (punto 2): actualización REAL entre dos builds
# nativos distintos de CI, sin reponer el prefijo completo.
#
#   A = build 48893821365 (nix 2.36.0, sin marcador)
#       deb sha256 ff13220a05dd9dd9a8fb99926d88e9bc963fe24d3181d862c925d6a4b34c727b
#   B = build 48927178975 (nix 2.36.0-1 + marcador en el payload)
#       deb sha256 44888d0a2cd15f7b39fbf8378c298c08c9a7dee097350c989453c5945d7f148c
#
# Instala el bootstrap A (artefacto local, sha pasado por argumento),
# hace `pkg update` al catálogo publicado con B, ejecuta `pkg upgrade`
# del propio gestor (nix/libblake3/termux-nix cambian de store path),
# verifica marcador/versiones y rollback a la generación A. El prefijo
# NO se sustituye: solo cambia la generación del perfil.
#
# Uso (Termux Runtime, entorno limpio tipo e2e-final):
#   termux-runtime run --env e2e-final -- bash /host/dev/real-upgrade-demo.sh \
#       /host/build/bootstrap-A-x86_64.tar.gz <sha256-de-A>
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
artifact=${1:?falta el artefacto A}
sha=${2:-}
host=$(cd "$(dirname "$0")/.." && pwd)
dest=$PREFIX-n
passes=0; fails=0
log=/data/data/com.termux/files/home/real-upgrade.log
: > "$log"

pass() { passes=$((passes + 1)); printf 'PASS %s\n' "$*"; }
fail() { fails=$((fails + 1)); printf 'FAIL %s\n' "$*"; }
check() { local name=$1; shift
    if "$@" >>"$log" 2>&1; then pass "$name"; else fail "$name (ver $log)"; fi; }
check_out() { local name=$1 pat=$2; shift 2
    local out
    out=$("$@" 2>>"$log") || { fail "$name (falló)"; return; }
    if printf '%s' "$out" | grep -q "$pat"; then pass "$name"; else fail "$name (sin $pat: $out)"; fi; }

catalog_path() { awk -F'\t' -v n="$1" '$1 == n { print $3; exit }' "$PREFIX/nix/etc/catalog.tsv"; }
catalog_ver()  { awk -F'\t' -v n="$1" '$1 == n { print $2; exit }' "$PREFIX/nix/etc/catalog.tsv"; }
nix_path_now() { # store path de nix instalado en el perfil
    local p
    for p in $(readlink -f "$PREFIX/nix/var/nix/profiles/default" 2>/dev/null)/bin/nix; do :; done
    readlink -f "$PREFIX/bin/nix" 2>/dev/null | sed 's|/bin/nix$||'
}

echo "== preparar bootstrap A"
if [ -f "$dest/nix/var/lib/termux-nix/bootstrap-swap.tsv" ]; then
    bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 || true
fi
[ -e "$dest" ] && mv "$dest" "$dest.old.$$"
bash "$host/scripts/termux-nix-bootstrap" prepare --artifact "$artifact" \
    ${sha:+--sha256 "$sha"} --dest "$dest" >>"$log" 2>&1 || { echo "FAIL prepare A"; exit 1; }
pass prepare
if [ -L /system ] && [ ! -e "$dest/opt/aosp" ]; then
    system_target=$(readlink -f /system)
    [ -n "$system_target" ] && [ -d "$system_target" ] && {
        mkdir -p "$dest/opt"; cp -a "$system_target" "$dest/opt/aosp"; }
fi
for lib in libbionic-compat.so libuidshim.so; do
    [ -e "$PREFIX/lib/$lib" ] && [ ! -e "$dest/lib/$lib" ] && cp -a "$PREFIX/lib/$lib" "$dest/lib/$lib"
done
bash "$host/scripts/termux-nix-bootstrap" install --swap --yes >>"$log" 2>&1 \
    || { echo "FAIL swap A"; exit 1; }
pass "swap A"

echo "== estado A"
nixA=$(catalog_path nix); blakeA=$(catalog_path libblake3); tnA=$(catalog_ver termux-nix)
echo "nix A:    $nixA ($(catalog_ver nix))"
echo "blake A:  $blakeA ($(catalog_ver libblake3))"
echo "tn A:     $tnA"
check "A es nix 2.36.0 (sin revisión)" test "$(catalog_ver nix)" = "2.36.0"
[ ! -e "$PREFIX/share/nix/termux-build-marker.txt" ] \
    && pass "A sin marcador de build B" || fail "A sin marcador de build B"
shaA=$(sha256sum "$(readlink -f "$PREFIX/bin/nix")" | cut -d' ' -f1)
echo "bin/nix A sha256: ${shaA:0:16}..."
check "nix --version en A" "$PREFIX/bin/nix" --version

echo "== update al catálogo con B + upgrade del gestor"
check "pkg update" "$PREFIX/bin/pkg" update
nixB=$(catalog_path nix); blakeB=$(catalog_path libblake3); tnB=$(catalog_ver termux-nix)
echo "nix B:    $nixB ($(catalog_ver nix))"
echo "tn B:     $tnB"
[ -n "$nixB" ] && [ "$nixB" != "$nixA" ] && pass "el catálogo trae otro store path de nix" \
    || fail "el catálogo trae otro store path de nix"
[ "$(catalog_ver nix)" = "2.36.0-1" ] && pass "versión B del .deb: 2.36.0-1" \
    || fail "versión B del .deb: 2.36.0-1 (es $(catalog_ver nix))"
check "pkg upgrade (gestor incluido)" "$PREFIX/bin/pkg" upgrade
[ "$(catalog_path nix)" = "$nixB" ] && true
installed_nix=$(nix_path_now)
[ "$installed_nix" = "$nixB" ] && pass "nix instalado es el path B" \
    || fail "nix instalado es el path B ($installed_nix)"
check "marcador B presente" test -f "$PREFIX/share/nix/termux-build-marker.txt"
grep -q 'm10.1' "$PREFIX/share/nix/termux-build-marker.txt" 2>/dev/null \
    && pass "contenido del marcador B" || fail "contenido del marcador B"
check "marcador B de libblake3" test -f "$PREFIX/share/libblake3/termux-build-marker.txt"
[ "$(catalog_ver termux-nix)" != "$tnA" ] && pass "termux-nix cambió de versión ($tnA -> $tnB)" \
    || fail "termux-nix cambió de versión"
shaB=$(sha256sum "$(readlink -f "$PREFIX/bin/nix")" | cut -d' ' -f1)
echo "bin/nix B sha256: ${shaB:0:16}... (A: ${shaA:0:16}...)"
check "nix --version tras upgrade" "$PREFIX/bin/nix" --version
check "pkg update estricto tras upgrade" "$PREFIX/bin/pkg" update
check "pkg install 7zip sanity" "$PREFIX/bin/pkg" install 7zip

echo "== rollback a la generación A"
check "pkg rollback" "$PREFIX/bin/pkg" rollback
installed_nix=$(nix_path_now)
[ "$installed_nix" = "$nixA" ] && pass "nix vuelve al path A" \
    || fail "nix vuelve al path A ($installed_nix)"
[ ! -e "$PREFIX/share/nix/termux-build-marker.txt" ] \
    && pass "marcador B fuera tras rollback" || fail "marcador B fuera tras rollback"
check "nix --version tras rollback" "$PREFIX/bin/nix" --version

echo "== deshacer el bootstrap (vuelve el prefijo anterior)"
bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 \
    && pass "bootstrap rollback" || fail "bootstrap rollback"
[ -x "$PREFIX/bin/apt-get" ] && pass "APT de vuelta" || fail "APT de vuelta"

echo "== resumen: $passes PASS / $fails FAIL"
[ "$fails" -eq 0 ]
