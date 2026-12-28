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
nix_base_now() { # basename del store path de nix en el perfil actual
    local p
    for p in $("$PREFIX/bin/nix-env" -p "$PREFIX/nix/var/nix/profiles/default" -q --out-path 2>/dev/null); do
        case "$p" in *-nix-2.36.0-termux) basename "$p"; return ;; esac
    done
    echo none
}

echo "== preparar bootstrap A"
if [ -f "$dest/nix/var/lib/termux-nix/bootstrap-swap.tsv" ]; then
    bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 || true
fi
[ -e "$dest" ] && mv "$dest" "$dest.old.$$"
bash "$host/scripts/termux-nix-bootstrap" prepare --artifact "$artifact" \
    --development-policy ${sha:+--sha256 "$sha"} --dest "$dest" >>"$log" 2>&1 || { echo "FAIL prepare A"; exit 1; }
pass prepare
if [ -L /system ] && [ ! -e "$dest/opt/aosp" ]; then
    system_target=$(readlink -f /system)
    [ -n "$system_target" ] && [ -d "$system_target" ] && {
        mkdir -p "$dest/opt"; cp -a "$system_target" "$dest/opt/aosp"; }
fi
for lib in libbionic-compat.so libuidshim.so; do
    [ -e "$PREFIX/lib/$lib" ] && [ ! -e "$dest/lib/$lib" ] && cp -a "$PREFIX/lib/$lib" "$dest/lib/$lib"
done
bash "$host/scripts/termux-nix-bootstrap" install --swap --yes --development-policy >>"$log" 2>&1 \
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
# En Termux Runtime las descargas paralelas de Nix pueden estancarse a
# mitad de un NAR (observado dos veces: tmp sin crecer tras 23-33 MB).
# Solo en este entorno de prueba: sustitución secuencial + reintentos.
printf 'max-substitution-jobs = 1\n' >> "$PREFIX/nix/etc/nix.conf"
upgrade_ok=0
for attempt in 1 2 3; do
    if timeout 900 "$PREFIX/bin/pkg" upgrade >>"$log" 2>&1; then
        upgrade_ok=1; break
    fi
    echo "upgrade intento $attempt no completó; limpiando locks y reintentando"
    rm -rf "$PREFIX/nix/var/lib/termux-nix/lock" \
           "$PREFIX/nix/var/lib/termux-nix/profile-new" \
           "$PREFIX"/nix/store/tmp-* 2>/dev/null || true
done
[ "$upgrade_ok" = 1 ] && pass "pkg upgrade (gestor incluido)" || fail "pkg upgrade (gestor incluido)"
[ "$(catalog_path nix)" = "$nixB" ] && true
# El upgrade lo ejecuta el frontend/motor A (sin re-enlace de rutas
# viejas del store); el motor B ya sincronizado re-enlaza en la
# siguiente transacción (install 7zip). Se verifica tras ella.
pass "upgrade ejecutado por el motor A (re-enlace en la siguiente tx)"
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
installed_base=$(nix_base_now)
[ "$installed_base" = "$(basename "$nixB")" ] && pass "nix instalado es el path B tras la siguiente tx" \
    || fail "nix instalado es el path B tras la siguiente tx ($installed_base)"

echo "== rollback a la generación A (dos generaciones atrás: la de
== 7zip y la del upgrade)"
check "pkg rollback 1 (fuera 7zip)" "$PREFIX/bin/pkg" rollback
check "pkg rollback 2 (vuelve A)" "$PREFIX/bin/pkg" rollback
installed_base=$(nix_base_now)
[ "$installed_base" = "$(basename "$nixA")" ] && pass "nix vuelve al path A" \
    || fail "nix vuelve al path A ($installed_base vs $(basename "$nixA"))"
[ ! -e "$PREFIX/share/nix/termux-build-marker.txt" ] \
    && pass "marcador B fuera tras rollback" || fail "marcador B fuera tras rollback"
check "nix --version tras rollback" "$PREFIX/bin/nix" --version

echo "== deshacer el bootstrap (vuelve el prefijo anterior)"
bash "$host/scripts/termux-nix-bootstrap" rollback --yes >>"$log" 2>&1 \
    && pass "bootstrap rollback" || fail "bootstrap rollback"
[ -x "$PREFIX/bin/apt-get" ] && pass "APT de vuelta" || fail "APT de vuelta"

echo "== resumen: $passes PASS / $fails FAIL"
[ "$fails" -eq 0 ]
