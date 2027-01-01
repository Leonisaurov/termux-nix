#!/data/data/com.termux/files/usr/bin/bash
# Cualificación runtime (Termux Runtime Fast/PRoot y MicroVM) de las
# correcciones base:
#   - locks de perfil compatibles con Nix 2.36 PathLocks (ficheros vacíos,
#     inodo verificado, recuperación de locks contaminados, interop pkg/nix);
#   - integración Python del perfil activo (wrapper PYTHONHOME, módulos,
#     extensiones nativas, .pth, venv, rollback, aislamiento del store).
# Se ejecuta DENTRO del rootfs Termux. Los scripts corregidos del checkout se
# copian a $PREFIX/nix/bin antes de cada operación para que sync_own_tools no
# los sustituya por los del bootstrap público durante la prueba.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"
FIXED_TOOLS=${FIXED_TOOLS:-$HOME/rv4-fixed-tools}
EVID=${EVID:-$HOME/rv4-baseline-evidence}
LOGS="$EVID/logs"
mkdir -p "$EVID" "$LOGS" "$HOME/rv4-work"
RESULTS="$EVID/results.tsv"
printf 'id\trc\tdetail\n' > "$RESULTS"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$RESULTS"; }

install_fixed_tools() {
    local f
    for f in termux-nix termux-nix-activate termux-nix-profile-hook \
             termux-nix-bootstrap nix-bootstrap-init \
             termux-nix-closure.py; do
        [ -f "$FIXED_TOOLS/$f" ] || {
            echo "FAIL: falta fixed tool $FIXED_TOOLS/$f" >&2
            return 1
        }
        install -m 755 "$FIXED_TOOLS/$f" "$PREFIX/nix/bin/$f" || return 1
    done
}

run_cmd() { # id timeout cmd...
    local id=$1 t=$2
    shift 2
    local log="$LOGS/$id.log" rc
    install_fixed_tools || return 1
    timeout -k 10 "$t" "$@" > "$log" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
        ok "$id"
    else
        bad "$id (rc=$rc)"
    fi
    record "$id" "$rc" "$*"
    return "$rc"
}

check_lock_empty() { # id file
    local id=$1 lock=$2 size
    if [ ! -e "$lock" ]; then
        ok "$id (ausente)"
        record "$id" 0 "absent:$lock"
        return 0
    fi
    size=$(stat -c %s "$lock" 2>/dev/null || echo -1)
    if [ "$size" = 0 ]; then
        ok "$id (size=0)"
        record "$id" 0 "size=0:$lock"
        return 0
    fi
    bad "$id (size=$size content=$(head -c 60 "$lock" | tr '\n' ' '))"
    record "$id" 1 "size=$size:$lock"
    return 1
}

check_fail_zero() { # id logfile regex
    local id=$1 log=$2 pat=$3
    if grep -Eq -- "$pat" "$log"; then
        ok "$id"
        record "$id" 0 "matched:$pat"
        return 0
    fi
    bad "$id (no coincide /$pat/ en $log)"
    record "$id" 1 "missing:$pat"
    return 1
}

echo "== baseline regressions runtime: uid=$(id -u) arch=$(uname -m) prefix=$PREFIX"
install_fixed_tools || { echo "no se pudieron instalar herramientas fijadas" >&2; exit 1; }

profile_lock="$PREFIX/nix/var/nix/profiles/default.lock"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
EXT_LOCK="$(dirname "$PREFIX")/.$(basename "$PREFIX").bootstrap.lock"
alt="$HOME/rv4-alt-profile"
native="$HOME/rv4-native-profile"
conc="$HOME/rv4-conc-profile"

# Instalar el Nix reconstruido de la rama (revisión 6, parche 0008 con recuperación nativa y orden de liberación)
# antes de cualquier prueba; nunca el binario antiguo del bootstrap público.
if [ -f "$HOME/install-test-nix.sh" ] && [ -f "$HOME/rv4-nix-payload.tar.gz" ]; then
    if timeout -k 10 300 bash "$HOME/install-test-nix.sh" \
            > "$LOGS/install_test_nix.log" 2>&1; then
        ok "install_test_nix"
        record install_test_nix 0 "rebuilt nix installed"
    else
        bad "install_test_nix"
        record install_test_nix 1 "ver $LOGS/install_test_nix.log"
    fi
    cat "$LOGS/install_test_nix.log"
    if [ -f "$HOME/rv4-nix-identity.json" ]; then
        cp "$HOME/rv4-nix-identity.json" "$EVID/nix-identity.json"
    fi
else
    bad "install_test_nix (payload ausente)"
    record install_test_nix 1 "payload ausente"
fi

run_cmd nix_version 60 nix --version
check_fail_zero nix_version_236 "$LOGS/nix_version.log" '^nix \(Nix\) 2\.36\.0$'
rebuilt_bin=$(readlink -f "$PREFIX/bin/nix" 2>/dev/null || true)
rebuilt_root=${rebuilt_bin%/bin/nix}
rebuilt_marker=$(cat "$rebuilt_root/share/nix/termux-build-marker.txt" 2>/dev/null || true)
if [ -n "$rebuilt_bin" ] && [ -x "$rebuilt_bin" ] \
        && [ "$rebuilt_marker" = "termux-nix-build m13 revision 6 patch0008-native-lock-recovery" ] \
        && grep -aq 'TERMUX_NIX_PROFILE_LOCKED_FD' "$rebuilt_bin" \
        && grep -aq 'TERMUX_NIX_BOOTSTRAP_LOCKED_FD' "$rebuilt_bin" \
        && [ "$(readlink -f "$PROFILE/bin/nix" 2>/dev/null || true)" = "$rebuilt_bin" ]; then
    ok "nix_rebuilt_binary_identity"
    record nix_rebuilt_binary_identity 0 "marker=$rebuilt_marker bin=$rebuilt_bin"
else
    bad "nix_rebuilt_binary_identity (bin=$rebuilt_bin marker=$rebuilt_marker)"
    record nix_rebuilt_binary_identity 1 "bin=$rebuilt_bin marker=$rebuilt_marker"
fi

# ---------------------------------------------------------------------------
# 0. Recuperación segura DIRECTA de default.lock contaminado (PID legacy) con
#    `nix profile add/remove/rollback` a secas: sin `pkg` y sin limpieza
#    manual del lock. El nativo debe mantener flock exclusivo e identidad
#    pathname/inodo antes de truncar.
# ---------------------------------------------------------------------------
printf '12345\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_add_direct 900 \
    nix profile add --profile "$PROFILE" termux#hello
if timeout 60 nix profile list --profile "$PROFILE" --json \
        2>/dev/null | grep -q -- '-hello-'; then
    ok "native_default_contaminated_add_direct_visible"
    record native_default_contaminated_add_visible_ok 0 "hello en default"
else
    bad "native_default_contaminated_add_direct_visible"
    record native_default_contaminated_add_visible_ok 1 "hello ausente"
fi
check_lock_empty lock_empty_after_native_direct_add "$profile_lock"
check_fail_zero native_default_contaminated_add_recovered \
    "$LOGS/native_default_contaminated_add_direct.log" \
    'truncating non-empty lock file'

printf '23456\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_remove_direct 900 \
    nix profile remove --profile "$PROFILE" hello
if ! timeout 60 nix profile list --profile "$PROFILE" --json \
        2>/dev/null | grep -q -- '-hello-'; then
    ok "native_default_contaminated_remove_direct_absent"
    record native_default_contaminated_remove_ok 0 "hello ausente"
else
    bad "native_default_contaminated_remove_direct_absent"
    record native_default_contaminated_remove_ok 1 "hello presente"
fi
check_lock_empty lock_empty_after_native_direct_remove "$profile_lock"
check_fail_zero native_default_contaminated_remove_recovered \
    "$LOGS/native_default_contaminated_remove_direct.log" \
    'truncating non-empty lock file'

printf '34567\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_rollback_direct 900 \
    nix profile rollback --profile "$PROFILE"
if timeout 60 nix profile list --profile "$PROFILE" --json \
        2>/dev/null | grep -q -- '-hello-'; then
    ok "native_default_contaminated_rollback_direct_restored"
    record native_default_contaminated_rollback_ok 0 "hello restaurado"
else
    bad "native_default_contaminated_rollback_direct_restored"
    record native_default_contaminated_rollback_ok 1 "hello ausente"
fi
check_lock_empty lock_empty_after_native_direct_rollback "$profile_lock"
check_fail_zero native_default_contaminated_rollback_recovered \
    "$LOGS/native_default_contaminated_rollback_direct.log" \
    'truncating non-empty lock file'

# ---------------------------------------------------------------------------
# 1. Lock contaminado con PID: pkg debe truncarlo con flock y Nix nativo
#    debe poder usarlo inmediatamente después (sin limpieza manual).
# ---------------------------------------------------------------------------
mkdir -p "$(dirname "$profile_lock")"
printf '12345\n' > "$profile_lock"
install_fixed_tools
run_cmd pkg_install_hello_contaminated 900 pkg install hello
check_lock_empty lock_empty_after_pkg_contaminated "$profile_lock"
check_fail_zero lock_recovered_message \
    "$LOGS/pkg_install_hello_contaminated.log" 'contaminado recuperado'
run_cmd hello_after_install 60 "$PREFIX/bin/hello"
run_cmd native_add_after_pkg 300 \
    nix profile add --profile "$alt" termux#hello
check_lock_empty alt_lock_after_native_add "$alt.lock"

# ---------------------------------------------------------------------------
# 2. Nix nativo directo: add, add, upgrade, remove, rollback y concurrencia.
# ---------------------------------------------------------------------------
run_cmd native_add_second 300 \
    nix profile add --profile "$alt" termux#readline
run_cmd native_upgrade_all 300 \
    nix profile upgrade --profile "$alt" --all
hello_out=$(install_fixed_tools >/dev/null 2>&1; \
    timeout -k 10 300 nix build --no-link --print-out-paths termux#hello \
    2> "$LOGS/native_build_hello.log" | tail -n 1)
if [ -n "$hello_out" ] && [ -e "$hello_out" ]; then
    ok "native_build_hello"
    record native_build_hello 0 "$hello_out"
else
    bad "native_build_hello"
    record native_build_hello 1 "sin salida"
fi
run_cmd native_remove 300 nix profile remove --profile "$alt" "$hello_out"
run_cmd native_rollback 300 nix profile rollback --profile "$alt"
check_lock_empty alt_lock_after_native_ops "$alt.lock"

# Un lock ACTIVO (flock exclusivo retenido por otro proceso) nunca se trunca
# ni se desenlaza: la vía nativa espera, conserva el contenido del titular y
# solo lo recupera/elimina cuando el titular libera.
active_profile="$HOME/rv4-native-active-lock-profile"
rm -f "$active_profile" "$active_profile.lock" "$active_profile"-*-link
active_ready=$HOME/rv4-active-lock.ready
active_release=$HOME/rv4-active-lock.release
rm -f "$active_ready" "$active_release"
( exec 6>>"$active_profile.lock"; flock 6
  printf '424242\n' >&6; : > "$active_ready"
  while [ ! -f "$active_release" ]; do sleep 0.1 6>&-; done ) &
active_holder=$!
for _i in $(seq 1 100); do [ -f "$active_ready" ] && break; sleep 0.1; done
active_rcfile=$HOME/rv4-active-lock.rc
rm -f "$active_rcfile"
install_fixed_tools
( timeout -k 10 300 nix profile add --profile "$active_profile" \
    termux#hello > "$LOGS/native_waits_for_active_lock.log" 2>&1
  echo $? > "$active_rcfile" ) &
active_nixpid=$!
sleep 2
active_content=$(cat "$active_profile.lock" 2>/dev/null || true)
active_alive=0
kill -0 "$active_nixpid" 2>/dev/null && active_alive=1
: > "$active_release"
wait "$active_holder" 2>/dev/null || true
wait "$active_nixpid" 2>/dev/null || true
active_rc=$(cat "$active_rcfile" 2>/dev/null || echo 99)
if [ "$active_content" = "424242" ] && [ "$active_alive" = 1 ] \
        && [ "$active_rc" = 0 ] \
        && timeout 60 nix profile list --profile "$active_profile" --json \
            2>/dev/null | grep -q -- '-hello-'; then
    ok "native_does_not_truncate_active_lock"
    record native_does_not_truncate_active_lock 0 \
        "content_preserved=1 blocked=1 rc=0"
else
    bad "native_does_not_truncate_active_lock (content=$active_content alive=$active_alive rc=$active_rc)"
    record native_does_not_truncate_active_lock 1 \
        "content=$active_content alive=$active_alive rc=$active_rc"
fi
check_lock_empty native_active_lock_release_clean "$active_profile.lock"

# ---------------------------------------------------------------------------
# 2b. Contención entre perfiles alternativos, operación nativa y una
#     transacción bootstrap competidora (EXT_LOCK). Al liberar la transacción,
#     cada operación nativa debe completar y el EXT_LOCK solo quedar libre
#     cuando los locks de perfil ya se han limpiado.
# ---------------------------------------------------------------------------
alt_c1="$HOME/rv4-contention-profile-1"
alt_c2="$HOME/rv4-contention-profile-2"
rm -f "$alt_c1" "$alt_c1.lock" "$alt_c1"-*-link \
      "$alt_c2" "$alt_c2.lock" "$alt_c2"-*-link
c_ext_ready=$HOME/rv4-contention-ext.ready
c_ext_release=$HOME/rv4-contention-ext.release
rm -f "$c_ext_ready" "$c_ext_release"
mkdir -p "$(dirname "$EXT_LOCK")"
( exec 6>>"$EXT_LOCK"; flock 6; : > "$c_ext_ready"
  while [ ! -f "$c_ext_release" ]; do sleep 0.1 6>&-; done ) &
c_ext_holder=$!
for _i in $(seq 1 100); do [ -f "$c_ext_ready" ] && break; sleep 0.1; done
c1_rcfile=$HOME/rv4-contention-1.rc
c2_rcfile=$HOME/rv4-contention-2.rc
rm -f "$c1_rcfile" "$c2_rcfile"
install_fixed_tools
( timeout -k 10 300 nix profile add --profile "$alt_c1" termux#hello \
    > "$LOGS/native_contention_alt1.log" 2>&1; echo $? > "$c1_rcfile" ) &
c1_pid=$!
( timeout -k 10 300 nix profile add --profile "$alt_c2" termux#bzip2 \
    > "$LOGS/native_contention_alt2.log" 2>&1; echo $? > "$c2_rcfile" ) &
c2_pid=$!
sleep 3
c1_alive=0; c2_alive=0
kill -0 "$c1_pid" 2>/dev/null && c1_alive=1
kill -0 "$c2_pid" 2>/dev/null && c2_alive=1
c1_prof_held=0; c2_prof_held=0
flock -n "$alt_c1.lock" -c true 2>/dev/null || c1_prof_held=1
flock -n "$alt_c2.lock" -c true 2>/dev/null || c2_prof_held=1
: > "$c_ext_release"
wait "$c_ext_holder" 2>/dev/null || true
wait "$c1_pid" "$c2_pid" 2>/dev/null || true
c1_rc=$(cat "$c1_rcfile" 2>/dev/null || echo 99)
c2_rc=$(cat "$c2_rcfile" 2>/dev/null || echo 99)
if [ "$c1_alive" = 1 ] && [ "$c2_alive" = 1 ] \
        && [ "$c1_prof_held" = 0 ] && [ "$c2_prof_held" = 0 ] \
        && [ "$c1_rc" = 0 ] && [ "$c2_rc" = 0 ] \
        && timeout 60 nix profile list --profile "$alt_c1" --json \
            2>/dev/null | grep -q -- '-hello-' \
        && timeout 60 nix profile list --profile "$alt_c2" --json \
            2>/dev/null | grep -q -- '-bzip2-'; then
    ok "native_contention_alternate_profiles_and_bootstrap"
    record native_contention_alternate_profiles_and_bootstrap 0 \
        "blocked=1 no_profile_lock_before_ext=1 rc1=$c1_rc rc2=$c2_rc"
else
    bad "native_contention_alternate_profiles_and_bootstrap (alive=$c1_alive/$c2_alive prof_held=$c1_prof_held/$c2_prof_held rc=$c1_rc/$c2_rc)"
    record native_contention_alternate_profiles_and_bootstrap 1 \
        "alive=$c1_alive/$c2_alive prof_held=$c1_prof_held/$c2_prof_held rc=$c1_rc/$c2_rc"
fi
check_lock_empty native_contention_alt1_lock "$alt_c1.lock"
check_lock_empty native_contention_alt2_lock "$alt_c2.lock"

# Competidor que adquiere EXT_LOCK en cuanto la operación nativa lo libera:
# en ese instante el lock de perfil debe estar ya liberado y limpio.
order_profile="$HOME/rv4-release-order-profile"
rm -f "$order_profile" "$order_profile.lock" "$order_profile"-*-link
install_fixed_tools
order_comp_acquired=$HOME/rv4-order-comp.ready
rm -f "$order_comp_acquired"
( nix profile add --profile "$order_profile" termux#hello \
    > "$LOGS/native_release_order.log" 2>&1 ) &
order_nixpid=$!
( while ! flock -w 0.2 "$EXT_LOCK" -c \
    "if flock -n '$order_profile.lock' -c true 2>/dev/null; then
       echo acquired_profile_free > '$order_comp_acquired'
     else
       echo acquired_profile_busy > '$order_comp_acquired'
     fi"; do
    kill -0 "$order_nixpid" 2>/dev/null || break
  done ) &
order_comppid=$!
wait "$order_nixpid" 2>/dev/null
order_nix_rc=$?
wait "$order_comppid" 2>/dev/null || true
order_comp_result=$(cat "$order_comp_acquired" 2>/dev/null || true)
if [ "$order_nix_rc" = 0 ] \
        && [ "$order_comp_result" = "acquired_profile_free" ] \
        && ( flock -n "$order_profile.lock" -c true 2>/dev/null ); then
    ok "native_releases_profile_lock_before_ext_lock"
    record native_releases_profile_lock_before_ext_lock 0 \
        "competitor_acquired_ext=1 profile_lock_free_at_ext_release=1"
else
    bad "native_releases_profile_lock_before_ext_lock (rc=$order_nix_rc comp=$order_comp_result)"
    record native_releases_profile_lock_before_ext_lock 1 \
        "rc=$order_nix_rc comp=$order_comp_result"
fi
check_lock_empty native_release_order_profile_lock "$order_profile.lock"

# Concurrencia de dos `nix profile add` sobre el mismo perfil: deben
# serializarse con PathLocks y dejar ambos paquetes.
install_fixed_tools
( timeout -k 10 300 nix profile add --profile "$conc" termux#hello \
    > "$LOGS/conc1.log" 2>&1; echo $? > "$LOGS/conc1.rc" ) &
p1=$!
( timeout -k 10 300 nix profile add --profile "$conc" termux#bzip2 \
    > "$LOGS/conc2.log" 2>&1; echo $? > "$LOGS/conc2.rc" ) &
p2=$!
wait "$p1" "$p2"
rc1=$(cat "$LOGS/conc1.rc" 2>/dev/null || echo 99)
rc2=$(cat "$LOGS/conc2.rc" 2>/dev/null || echo 99)
if [ "$rc1" = 0 ] && [ "$rc2" = 0 ] \
        && timeout 60 nix profile list --profile "$conc" --json \
           2>/dev/null | grep -q -- '-hello-' \
        && timeout 60 nix profile list --profile "$conc" --json \
           2>/dev/null | grep -q -- '-bzip2-'; then
    ok "native_concurrent_same_profile"
    record native_concurrent_same_profile 0 "rc1=$rc1 rc2=$rc2"
else
    bad "native_concurrent_same_profile (rc1=$rc1 rc2=$rc2)"
    record native_concurrent_same_profile 1 "rc1=$rc1 rc2=$rc2"
fi
check_lock_empty conc_lock_after_concurrent "$conc.lock"

# ---------------------------------------------------------------------------
# 2b. Interop sobre el MISMO perfil default activado:
#     pkg -> nix profile (remove) -> pkg -> nix profile rollback -> pkg.
#     Verifica desactivación/activación real del hook y que el binario
#     reconstruido (revisión 6) siga siendo el usado en cada mutación.
# ---------------------------------------------------------------------------
profile_target() { readlink -f "$PROFILE" 2>/dev/null || true; }
profile_gens() { ls "$PROFILE"-*-link 2>/dev/null | sort | tr '\n' ' '; }
profile_nix_is_rebuilt() {
    local bin
    bin=$(readlink -f "$PROFILE/bin/nix" 2>/dev/null || true)
    [ -n "$bin" ] && [ "$bin" = "$rebuilt_bin" ]
}

run_cmd native_default_remove_hello 900 \
    nix profile remove --profile "$PROFILE" hello
if [ ! -e "$PREFIX/bin/hello" ] && [ ! -L "$PREFIX/bin/hello" ] \
        && profile_nix_is_rebuilt; then
    ok "native_default_remove_deactivated"
    record native_default_remove_deactivated 0 "hello ausente; nix revisión 6"
else
    bad "native_default_remove_deactivated"
    record native_default_remove_deactivated 1 "hello o nix inesperado"
fi
check_lock_empty lock_empty_after_native_default_remove "$profile_lock"
run_cmd pkg_install_hello_after_native 900 pkg install hello
run_cmd hello_after_pkg_followup 60 "$PREFIX/bin/hello"
if profile_nix_is_rebuilt; then
    ok "profile_nix_rebuilt_after_pkg_followup"
    record profile_nix_rebuilt_after_pkg_followup 0 "$rebuilt_bin"
else
    bad "profile_nix_rebuilt_after_pkg_followup"
    record profile_nix_rebuilt_after_pkg_followup 1 "ver log"
fi
check_lock_empty lock_empty_after_pkg_followup "$profile_lock"
run_cmd native_default_rollback 900 \
    nix profile rollback --profile "$PROFILE"
if [ ! -e "$PREFIX/bin/hello" ] && [ ! -L "$PREFIX/bin/hello" ] \
        && profile_nix_is_rebuilt; then
    ok "native_default_rollback_deactivated"
    record native_default_rollback_deactivated 0 "hello ausente; nix revisión 6"
else
    bad "native_default_rollback_deactivated"
    record native_default_rollback_deactivated 1 "hello o nix inesperado"
fi
check_lock_empty lock_empty_after_native_default_rollback "$profile_lock"
run_cmd pkg_install_hello_after_native_rollback 900 pkg install hello
run_cmd hello_after_native_rollback 60 "$PREFIX/bin/hello"

# ---------------------------------------------------------------------------
# 2c. Orden real EXT_LOCK -> perfil y posesión heredada verificada.
# ---------------------------------------------------------------------------
# Un bucket de EXT_LOCK retenido por otro proceso impide cualquier mutación
# nativa (perfil y generaciones intactos) hasta liberarlo.
ext_ready=$HOME/rv4-ext-hold.ready
ext_release=$HOME/rv4-ext-hold.release
rm -f "$ext_ready" "$ext_release"
mkdir -p "$(dirname "$EXT_LOCK")"
( exec 6>>"$EXT_LOCK"; flock 6; : > "$ext_ready"
  while [ ! -f "$ext_release" ]; do sleep 0.1 6>&-; done ) &
ext_holder=$!
for _i in $(seq 1 100); do [ -f "$ext_ready" ] && break; sleep 0.1; done
ext_profile_before=$(profile_target)
ext_gens_before=$(profile_gens)
ext_rcfile=$HOME/rv4-ext-native.rc
rm -f "$ext_rcfile"
install_fixed_tools
( timeout -k 10 300 nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_blocked_by_ext_lock.log" 2>&1; echo $? > "$ext_rcfile" ) &
ext_nixpid=$!
sleep 3
ext_alive=0
kill -0 "$ext_nixpid" 2>/dev/null && ext_alive=1
ext_profile_during=$(profile_target)
ext_gens_during=$(profile_gens)
: > "$ext_release"
wait "$ext_holder" 2>/dev/null || true
wait "$ext_nixpid" 2>/dev/null || true
ext_rc=$(cat "$ext_rcfile" 2>/dev/null || echo 99)
if [ "$ext_alive" = 1 ] \
        && [ "$ext_profile_during" = "$ext_profile_before" ] \
        && [ "$ext_gens_during" = "$ext_gens_before" ] \
        && [ "$ext_rc" = 0 ] \
        && [ ! -e "$PREFIX/bin/hello" ] \
        && [ ! -L "$PREFIX/bin/hello" ]; then
    ok "native_waits_for_external_bootstrap_lock_before_mutation"
    record native_waits_for_external_bootstrap_lock_before_mutation 0 \
        "blocked=1 rc=0 profile_unchanged=1"
else
    bad "native_waits_for_external_bootstrap_lock_before_mutation (alive=$ext_alive rc=$ext_rc)"
    record native_waits_for_external_bootstrap_lock_before_mutation 1 \
        "alive=$ext_alive rc=$ext_rc before=$ext_profile_before during=$ext_profile_during"
fi
check_lock_empty lock_empty_after_ext_order "$profile_lock"
run_cmd pkg_install_hello_after_ext_order 900 pkg install hello

# Reteniendo <profile>.lock, una mutación nativa adquiere primero EXT_LOCK y
# espera sin tocar el perfil.
prof_ready=$HOME/rv4-prof-hold.ready
prof_release=$HOME/rv4-prof-hold.release
rm -f "$prof_ready" "$prof_release"
( exec 6>>"$profile_lock"; flock 6; : > "$prof_ready"
  while [ ! -f "$prof_release" ]; do sleep 0.1 6>&-; done ) &
prof_holder=$!
for _i in $(seq 1 100); do [ -f "$prof_ready" ] && break; sleep 0.1; done
prof_profile_before=$(profile_target)
prof_gens_before=$(profile_gens)
prof_rcfile=$HOME/rv4-prof-native.rc
rm -f "$prof_rcfile"
install_fixed_tools
( timeout -k 10 300 nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_blocked_by_profile_lock.log" 2>&1; echo $? > "$prof_rcfile" ) &
prof_nixpid=$!
sleep 3
prof_alive=0
kill -0 "$prof_nixpid" 2>/dev/null && prof_alive=1
prof_profile_during=$(profile_target)
prof_gens_during=$(profile_gens)
if ! flock -n "$EXT_LOCK" -c true 2>/dev/null; then
    ext_held_by_native=1
else
    ext_held_by_native=0
fi
: > "$prof_release"
wait "$prof_holder" 2>/dev/null || true
wait "$prof_nixpid" 2>/dev/null || true
prof_rc=$(cat "$prof_rcfile" 2>/dev/null || echo 99)
if [ "$prof_alive" = 1 ] \
        && [ "$ext_held_by_native" = 1 ] \
        && [ "$prof_profile_during" = "$prof_profile_before" ] \
        && [ "$prof_gens_during" = "$prof_gens_before" ] \
        && [ "$prof_rc" = 0 ] \
        && [ ! -e "$PREFIX/bin/hello" ]; then
    ok "native_takes_ext_lock_before_profile_lock"
    record native_takes_ext_lock_before_profile_lock 0 \
        "blocked=1 ext_held=1 profile_unchanged=1 rc=0"
else
    bad "native_takes_ext_lock_before_profile_lock (alive=$prof_alive ext_held=$ext_held_by_native rc=$prof_rc)"
    record native_takes_ext_lock_before_profile_lock 1 \
        "alive=$prof_alive ext_held=$ext_held_by_native rc=$prof_rc"
fi
check_lock_empty lock_empty_after_profile_order "$profile_lock"

# Flag de bootstrap heredado sin fd válido tampoco autoriza la mutación.
boot_before=$(profile_target)
timeout -k 10 60 env TERMUX_NIX_BOOTSTRAP_LOCKED=1 \
    nix profile add --profile "$PROFILE" termux#hello \
    > "$LOGS/native_bootstrap_flag_without_fd.log" 2>&1
boot_nofd_rc=$?
if [ "$boot_nofd_rc" != 0 ] \
        && [ "$(profile_target)" = "$boot_before" ] \
        && grep -q 'TERMUX_NIX_BOOTSTRAP_LOCKED_FD' "$LOGS/native_bootstrap_flag_without_fd.log"; then
    ok "native_rejects_unverified_bootstrap_flag"
    record native_rejects_unverified_bootstrap_flag 0 "rc=$boot_nofd_rc profile_unchanged=1"
else
    bad "native_rejects_unverified_bootstrap_flag (rc=$boot_nofd_rc)"
    record native_rejects_unverified_bootstrap_flag 1 "rc=$boot_nofd_rc"
fi
run_cmd pkg_install_hello_after_profile_order 900 pkg install hello

# Flags/path heredados SIN descriptor válido no autorizan omitir el lock.
prof2_ready=$HOME/rv4-prof2-hold.ready
prof2_release=$HOME/rv4-prof2-hold.release
rm -f "$prof2_ready" "$prof2_release"
( exec 6>>"$profile_lock"; flock 6; : > "$prof2_ready"
  while [ ! -f "$prof2_release" ]; do sleep 0.1 6>&-; done ) &
prof2_holder=$!
for _i in $(seq 1 100); do [ -f "$prof2_ready" ] && break; sleep 0.1; done
prof2_before=$(profile_target)
install_fixed_tools
timeout -k 10 60 env TERMUX_NIX_PROFILE_LOCKED=1 \
    TERMUX_NIX_PROFILE_LOCKED_PATH="$PROFILE" \
    nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_flag_without_fd.log" 2>&1
nofd_rc=$?
timeout -k 10 60 env TERMUX_NIX_PROFILE_LOCKED=1 \
    TERMUX_NIX_PROFILE_LOCKED_PATH="$PROFILE" \
    TERMUX_NIX_PROFILE_LOCKED_FD=99 \
    nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_bad_fd.log" 2>&1
badfd_rc=$?
prof2_during=$(profile_target)
: > "$prof2_release"
wait "$prof2_holder" 2>/dev/null || true
if [ "$nofd_rc" != 0 ] && [ "$badfd_rc" != 0 ] \
        && [ "$prof2_during" = "$prof2_before" ] \
        && grep -q 'TERMUX_NIX_PROFILE_LOCKED_FD' "$LOGS/native_flag_without_fd.log" \
        && grep -q 'lock del perfil heredado inválido' "$LOGS/native_bad_fd.log" \
        && [ -e "$PREFIX/bin/hello" ]; then
    ok "native_rejects_unverified_inherited_flags"
    record native_rejects_unverified_inherited_flags 0 \
        "nofd_rc=$nofd_rc badfd_rc=$badfd_rc profile_unchanged=1"
else
    bad "native_rejects_unverified_inherited_flags (nofd_rc=$nofd_rc badfd_rc=$badfd_rc)"
    record native_rejects_unverified_inherited_flags 1 \
        "nofd_rc=$nofd_rc badfd_rc=$badfd_rc"
fi
check_lock_empty lock_empty_after_invalid_inherited "$profile_lock"

# Un descriptor heredado que sí sujeta el flock real sí permite continuar y
# además atraviesa hook y Nix anidado sin autointerbloqueo.
inherited_rcfile=$HOME/rv4-inherited-fd.rc
rm -f "$inherited_rcfile"
install_fixed_tools
( exec 8>>"$profile_lock"; flock 8
  env TERMUX_NIX_PROFILE_LOCKED=1 \
      TERMUX_NIX_PROFILE_LOCKED_PATH="$PROFILE" \
      TERMUX_NIX_PROFILE_LOCKED_FD=8 \
      timeout -k 10 300 nix profile remove --profile "$PROFILE" hello \
      > "$LOGS/native_inherited_profile_fd.log" 2>&1
  echo $? > "$inherited_rcfile" )
inherited_rc=$(cat "$inherited_rcfile" 2>/dev/null || echo 99)
if [ "$inherited_rc" = 0 ] \
        && [ ! -e "$PREFIX/bin/hello" ] \
        && [ ! -L "$PREFIX/bin/hello" ] \
        && profile_nix_is_rebuilt; then
    ok "native_accepts_verified_inherited_profile_fd"
    record native_accepts_verified_inherited_profile_fd 0 "rc=0 hello ausente"
else
    bad "native_accepts_verified_inherited_profile_fd (rc=$inherited_rc)"
    record native_accepts_verified_inherited_profile_fd 1 "rc=$inherited_rc"
fi
check_lock_empty lock_empty_after_valid_inherited "$profile_lock"
run_cmd pkg_install_hello_after_inherited 900 pkg install hello

# ---------------------------------------------------------------------------
# 3. Python: instalar python-yt-dlp con el motor corregido; módulo, CLI,
#    extensión nativa, .pth, venv, aislamiento del store y rollback.
# ---------------------------------------------------------------------------
run_cmd pkg_install_python_ytdlp 1800 pkg install python-yt-dlp
check_lock_empty lock_empty_after_python_install "$profile_lock"
run_cmd python_pip_profile 120 python3 -m pip --version
run_cmd python_wrapper_cleans_env 120 python3 -c \
    'import os, sys; assert not os.environ.get("PYTHONHOME"), os.environ.get("PYTHONHOME"); assert not any("python-wrappers" in p for p in sys.path), sys.path'
run_cmd python_isolated_env_clean 120 python3 -I -c \
    'import os, sys; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; assert not any("python-wrappers" in p for p in sys.path); print(sys.prefix)'
run_cmd python_grouped_BS_isolated 120 python3 -BS -c \
    'import os, sys; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; assert "/nix/store/" in sys.prefix; assert sys.prefix != "'"$PREFIX"'"; print(sys.prefix)'
run_cmd python_option_arg_then_I_isolated 120 python3 -W ignore -I -c \
    'import os; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; print("isolated-ok")'
run_cmd python_option_arg_then_E_isolated 120 python3 -X dev -E -c \
    'import os; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; print("isolated-ok")'
run_cmd python_grouped_Wattach_S_isolated 120 python3 -Wignore -BS -c \
    'import os; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; print("isolated-ok")'
run_cmd python_option_arg_then_c_profile_compat 120 python3 -W ignore -c \
    'import os, sys, yt_dlp; assert "PYTHONHOME" not in os.environ; assert sys.prefix == "/data/data/com.termux/files/usr"; print(yt_dlp.__file__)'
run_cmd python_subprocess_isolated_no_inherit 180 python3 -c \
    'import subprocess, sys
code = "import os, sys; assert \"PYTHONHOME\" not in os.environ; assert \"PYTHONPATH\" not in os.environ; assert \"/nix/store/\" in sys.prefix; print(\"isolated-ok\")"
for flags in (["-I"], ["-BS"], ["-W", "ignore", "-I"]):
    r = subprocess.run([sys.executable, *flags, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, (flags, r.stderr)
    assert r.stdout.strip() == "isolated-ok", (flags, r.stdout)
print("subprocess-isolated-ok")
'
run_cmd python_subprocess_shell_env_clean 120 python3 -c \
    'import subprocess
r = subprocess.run(["sh", "-c", "env"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr
lines = r.stdout.splitlines()
assert not any(l.startswith(("PYTHONHOME=", "PYTHONPATH=")) for l in lines), lines
print("subprocess-env-clean")
'
run_cmd python_pip_show_ytdlp 120 python3 -m pip show yt-dlp

pyver=$(install_fixed_tools >/dev/null 2>&1; \
    python3 -c 'import sys; print("python%d.%d" % sys.version_info[:2])' \
    2> "$LOGS/pyver.err")
site_dir="$PREFIX/lib/$pyver/site-packages"
echo "pyver=$pyver site_dir=$site_dir"
if [ -n "$pyver" ]; then
    ok "python_version=$pyver"
    record python_version 0 "$pyver"
else
    bad "python_version"
    record python_version 1 "sin versión"
fi

install_fixed_tools
timeout -k 10 120 python3 -c \
    'import json, os, sys; print(json.dumps({"executable": sys.executable, "prefix": sys.prefix, "base_prefix": sys.base_prefix, "path": sys.path}))' \
    > "$LOGS/python_info.json" 2> "$LOGS/python_info.err"
pyinfo_rc=$?
if [ "$pyinfo_rc" = 0 ] \
        && python3 - "$LOGS/python_info.json" "$PREFIX" "$site_dir" <<'PY'
import json, sys
info = json.load(open(sys.argv[1]))
prefix, site = sys.argv[2], sys.argv[3]
assert info["prefix"] == prefix, (info["prefix"], prefix)
assert site in info["path"], (site, info["path"])
assert not info["prefix"].startswith(prefix + "/nix/store/"), info["prefix"]
print("sys.prefix OK:", info["prefix"])
print("site-packages en sys.path OK:", site)
PY
then
    ok "python_sys_prefix_and_sys_path"
    record python_sys_prefix_and_sys_path 0 "prefix=$PREFIX"
else
    bad "python_sys_prefix_and_sys_path"
    cat "$LOGS/python_info.err" 2>/dev/null || true
    record python_sys_prefix_and_sys_path 1 "ver log"
fi

run_cmd python_import_yt_dlp 120 python3 -c \
    'import yt_dlp; print(yt_dlp.__file__); assert yt_dlp.__file__.startswith("/data/data/com.termux/files/usr/lib/")'
run_cmd ytdlp_cli 120 yt-dlp --version
run_cmd ytdlp_module_cli 120 python3 -m yt_dlp --version
run_cmd python_metadata_yt_dlp 120 python3 -c \
    'import importlib.metadata as m; print(m.version("yt-dlp"))'
run_cmd python_compiled_extensions 120 python3 -c \
    'import Cryptodome, brotli; print(Cryptodome.__file__, brotli.__file__)'
run_cmd profile_has_yt_dlp 60 bash -c \
    'test -e "$1/yt_dlp/__init__.py"' _ "$site_dir"
run_cmd store_has_yt_dlp 60 bash -c \
    'find "$1/nix/store" -path "*-python-yt-dlp-*/lib/python*/site-packages/yt_dlp/__init__.py" | grep -q .' _ "$PREFIX"

# Distinción explícita: compatibilidad del perfil activo (arriba) frente a
# ejecución autónoma `nix run`, que usa el intérprete inmutable del store.
run_cmd nix_run_python_standalone 300 nix run termux#python -- -c \
    'import os, sys; print(sys.prefix); assert "/nix/store/" in sys.prefix; assert sys.prefix != "/data/data/com.termux/files/usr"; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ'
timeout -k 10 300 nix run termux#python -- -c 'import yt_dlp' \
    > "$LOGS/nix_run_python_ytdlp.log" 2>&1
nix_run_ytdlp_rc=$?
if [ "$nix_run_ytdlp_rc" != 0 ] \
        && grep -q 'No module named' "$LOGS/nix_run_python_ytdlp.log"; then
    ok "nix_run_python_isolated_from_profile"
    record nix_run_python_isolated_from_profile 0 \
        "rc=$nix_run_ytdlp_rc No module named"
else
    bad "nix_run_python_isolated_from_profile (rc=$nix_run_ytdlp_rc)"
    record nix_run_python_isolated_from_profile 1 "rc=$nix_run_ytdlp_rc"
fi

# Dos operaciones pkg concurrentes sobre el perfil default con paquetes que
# no están en el bootstrap: python-ensurepip-wheels (necesario para venv/pip)
# y python-msgpack (extensión nativa).
install_fixed_tools
( timeout -k 10 1200 pkg install python-ensurepip-wheels \
    > "$LOGS/pkg_conc1.log" 2>&1; echo $? > "$LOGS/pkg_conc1.rc" ) &
q1=$!
( timeout -k 10 1200 pkg install python-msgpack \
    > "$LOGS/pkg_conc2.log" 2>&1; echo $? > "$LOGS/pkg_conc2.rc" ) &
q2=$!
wait "$q1" "$q2"
prc1=$(cat "$LOGS/pkg_conc1.rc" 2>/dev/null || echo 99)
prc2=$(cat "$LOGS/pkg_conc2.rc" 2>/dev/null || echo 99)
if [ "$prc1" = 0 ] && [ "$prc2" = 0 ] \
        && timeout 120 python3 -c 'import msgpack; print(msgpack.__file__)' \
            > "$LOGS/python_import_msgpack.log" 2>&1 \
        && ls "$PREFIX/lib/$pyver/ensurepip/_bundled"/*.whl \
            > "$LOGS/ensurepip_wheels.log" 2>&1; then
    ok "pkg_concurrent_same_profile"
    record pkg_concurrent_same_profile 0 "rc1=$prc1 rc2=$prc2"
else
    bad "pkg_concurrent_same_profile (rc1=$prc1 rc2=$prc2)"
    record pkg_concurrent_same_profile 1 "rc1=$prc1 rc2=$prc2"
fi
check_lock_empty lock_empty_after_concurrent_pkg "$profile_lock"

# .pth en site-packages del perfil activo
pth_dir="$site_dir/_rv4_pth_dir"
mkdir -p "$pth_dir"
printf 'VALUE = "pth-ok"\n' > "$pth_dir/rv4pthmod.py"
printf '%s\n' "$pth_dir" > "$site_dir/rv4_pth_test.pth"
run_cmd python_pth_handling 120 python3 -c \
    'import rv4pthmod; print(rv4pthmod.VALUE); assert rv4pthmod.VALUE == "pth-ok"'
rm -rf "$pth_dir" "$site_dir/rv4_pth_test.pth"

# venv: prefijo propio, pip disponible, sin ver el site-packages del perfil
run_cmd venv_create 300 python3 -m venv "$HOME/rv4-venv"
run_cmd venv_python_prefix 120 "$HOME/rv4-venv/bin/python" -c \
    'import sys; print(sys.prefix); assert sys.prefix == "/data/data/com.termux/files/home/rv4-venv"'
run_cmd venv_pip 120 "$HOME/rv4-venv/bin/python" -m pip --version
run_cmd venv_isolated_from_profile 120 bash -c \
    'if "$HOME/rv4-venv/bin/python" -c "import yt_dlp" >/dev/null 2>&1; then echo "venv ve yt_dlp del perfil" >&2; exit 1; fi'

# Intérprete del store directo: su sys.prefix sigue siendo el store y no ve
# módulos mutables del perfil (semántica Nix aislada).
wrapper_real=$(install_fixed_tools >/dev/null 2>&1; \
    readlink -f "$PREFIX/bin/python3" 2>/dev/null || true)
store_py=$(sed -n 's/^exec -a "\$0" "\([^"]*\)" "\$@"$/\1/p' "$wrapper_real" 2>/dev/null | head -1)
if [ -z "$store_py" ]; then
    store_py=$(sed -n 's/^exec "\([^"]*\)" "\$@"$/\1/p' "$wrapper_real" 2>/dev/null | head -1)
fi
echo "store_py=$store_py"
if [ -n "$store_py" ] && [ -x "$store_py" ]; then
    timeout -k 10 120 "$store_py" -c \
        'import sys; print(sys.prefix); assert sys.prefix.startswith(("/data/data/com.termux/files/usr/nix/store/", "/data/com.termux/files/usr/nix/store/")), sys.prefix' \
        > "$LOGS/store_python.json" 2> "$LOGS/store_python.err"
    rc_store_prefix=$?
    timeout -k 10 120 "$store_py" -c 'import yt_dlp' \
        > "$LOGS/store_python_ytdlp.out" 2> "$LOGS/store_python_ytdlp.err"
    rc_store_import=$?
    if [ "$rc_store_prefix" = 0 ] && [ "$rc_store_import" != 0 ] \
            && grep -q "No module named" "$LOGS/store_python_ytdlp.err"; then
        ok "store_python_isolated_from_profile"
        record store_python_isolated_from_profile 0 \
            "prefix=$(cat "$LOGS/store_python.json") rc_import=$rc_store_import"
    else
        bad "store_python_isolated_from_profile (prefix_rc=$rc_store_prefix import_rc=$rc_store_import)"
        record store_python_isolated_from_profile 1 \
            "prefix_rc=$rc_store_prefix import_rc=$rc_store_import"
    fi
else
    bad "store_python_isolated_from_profile (wrapper sin exec real)"
    record store_python_isolated_from_profile 1 "sin store_py"
fi

# Rollback de la instalación de Python: remove y rollback restauran.
run_cmd pkg_remove_python_ytdlp 1200 pkg remove python-yt-dlp
run_cmd ytdlp_absent_after_remove 120 bash -c \
    'if [ -e "$1/bin/yt-dlp" ] || [ -L "$1/bin/yt-dlp" ]; then exit 1; fi; if python3 -c "import yt_dlp" >/dev/null 2>&1; then exit 1; fi' _ "$PREFIX"
run_cmd pkg_rollback_restores_python 1200 pkg rollback
run_cmd ytdlp_after_rollback 120 yt-dlp --version
run_cmd python_import_after_rollback 120 python3 -c \
    'import yt_dlp; print(yt_dlp.__file__)'
run_cmd python_pip_after_rollback 120 python3 -m pip --version
check_lock_empty lock_empty_after_python_rollback "$profile_lock"

# ---------------------------------------------------------------------------
# 4. Interop repetido pkg -> Nix nativo -> pkg y bootstrap lock.
# ---------------------------------------------------------------------------
run_cmd pkg_reinstall_hello 600 pkg install hello
run_cmd native_add_after_python 300 \
    nix profile add --profile "$HOME/rv4-alt2-profile" termux#hello
run_cmd pkg_upgrade_noop 600 pkg upgrade
check_lock_empty lock_empty_after_repeated_ops "$profile_lock"

# Lock externo del bootstrap ocupado: pkg debe fallar cerrado sin mutar.
install_fixed_tools
ext_lock="$(dirname "$PREFIX")/.$(basename "$PREFIX").bootstrap.lock"
mkdir -p "$(dirname "$ext_lock")"
flock "$ext_lock" -c 'sleep 4' &
hpid=$!
sleep 0.3
timeout -k 5 30 env TERMUX_NIX_BOOTSTRAP_LOCK_TIMEOUT=1 \
    pkg install hello > "$LOGS/ext_lock_contended.log" 2>&1
ext_rc=$?
wait "$hpid" 2>/dev/null || true
if [ "$ext_rc" != 0 ] \
        && grep -q "operando sobre el bootstrap" "$LOGS/ext_lock_contended.log"; then
    ok "external_bootstrap_lock_fails_closed"
    record external_bootstrap_lock_fails_closed 0 "rc=$ext_rc"
else
    bad "external_bootstrap_lock_fails_closed (rc=$ext_rc)"
    record external_bootstrap_lock_fails_closed 1 "rc=$ext_rc"
fi
check_lock_empty lock_empty_after_ext_lock "$profile_lock"

# ---------------------------------------------------------------------------
# Contrato de locks con el código real de termux-nix en un prefijo aislado:
# fichero vacío, inodo vigente, concurrencia, herencia a subprocesos y
# liberación automática tras SIGKILL.
# ---------------------------------------------------------------------------
sim_home="$HOME/rv4-lock-sim"
sim_prefix="$sim_home/usr"
rm -rf "$sim_home"
mkdir -p "$sim_prefix/bin"
lock_lib="$sim_home/termux-nix-lib.sh"
sed '/^main() {/,$d' "$FIXED_TOOLS/termux-nix" > "$lock_lib"
sim_lock="$sim_prefix/nix/var/nix/profiles/default.lock"
sim_marker="$sim_home/order.tsv"

sim_run() { # body
    env PREFIX="$sim_prefix" NIX_ROOT="$sim_prefix/nix" HOME="$HOME" \
        bash -c "source '$lock_lib'; $1"
}

# (a) lock vacío, concurrente, se libera al morir por SIGKILL.
# `sleep` cierra los fds heredados para que solo el bash titular conserve el flock.
env PREFIX="$sim_prefix" NIX_ROOT="$sim_prefix/nix" HOME="$HOME" \
    bash -c "source '$lock_lib'; lock_acquire; echo READY > '$sim_home/ready'; sleep 30 7>&- 8>&- 9>&-" \
    > "$LOGS/sim_kill.out" 2> "$LOGS/sim_kill.err" &
sim_pid=$!
for _ in $(seq 1 100); do [ -f "$sim_home/ready" ] && break; sleep 0.1; done
if [ -f "$sim_home/ready" ] && [ -f "$sim_lock" ] \
        && [ "$(stat -c %s "$sim_lock")" = 0 ] \
        && ! flock -n "$sim_lock" -c true 2>/dev/null; then
    ok "sim_lock_empty_while_held"
    record sim_lock_empty_while_held 0 "size=0"
else
    bad "sim_lock_empty_while_held"
    record sim_lock_empty_while_held 1 "estado inesperado"
fi
kill -9 "$sim_pid" 2>/dev/null || true
wait "$sim_pid" 2>/dev/null || true
timeout 5 flock -n "$sim_lock" -c true 2>/dev/null
if [ $? -eq 0 ] && [ "$(stat -c %s "$sim_lock")" = 0 ]; then
    ok "sim_lock_released_after_sigkill"
    record sim_lock_released_after_sigkill 0 "rc=0 size=0"
else
    bad "sim_lock_released_after_sigkill"
    record sim_lock_released_after_sigkill 1 "lock no liberado"
fi

# (b) adquisición concurrente serializada (A antes de B)
sim_run 'lock_acquire; echo A >> "'"$sim_marker"'"; sleep 1; echo A_END >> "'"$sim_marker"'"; lock_release' \
    > "$LOGS/sim_conc1.out" 2> "$LOGS/sim_conc1.err" &
sc1=$!
sleep 0.2
sim_run 'lock_acquire; echo B >> "'"$sim_marker"'"; lock_release' \
    > "$LOGS/sim_conc2.out" 2> "$LOGS/sim_conc2.err" &
sc2=$!
wait "$sc1" "$sc2"
if [ "$(tr '\n' ' ' < "$sim_marker" 2>/dev/null)" = "A A_END B " ] \
        && [ "$(stat -c %s "$sim_lock")" = 0 ]; then
    ok "sim_lock_concurrent_serialized"
    record sim_lock_concurrent_serialized 0 "order=A,A_END,B"
else
    bad "sim_lock_concurrent_serialized"
    record sim_lock_concurrent_serialized 1 "order=$(tr '\n' ' ' < "$sim_marker" 2>/dev/null)"
fi

# (c) herencia de fd a subproceso: el lock sigue vivo hasta que termina el hijo
sim_run 'lock_acquire; bash -c "sleep 2" >/dev/null 2>&1 & echo PARENT_EXIT; exit 0' \
    > "$LOGS/sim_inherit.out" 2> "$LOGS/sim_inherit.err"
if ! flock -n "$sim_lock" -c true 2>/dev/null; then
    ok "sim_lock_inherited_by_child"
    record sim_lock_inherited_by_child 0 "held_by_child"
else
    bad "sim_lock_inherited_by_child"
    record sim_lock_inherited_by_child 1 "libre_prematuro"
fi
sleep 2.5
if flock -n "$sim_lock" -c true 2>/dev/null \
        && [ "$(stat -c %s "$sim_lock")" = 0 ]; then
    ok "sim_lock_released_when_child_exits"
    record sim_lock_released_when_child_exits 0 "free_after_child"
else
    bad "sim_lock_released_when_child_exits"
    record sim_lock_released_when_child_exits 1 "sigue_bloqueado"
fi

# (d) inodo obsoleto: si Nix desenlaza el lock mientras el shell espera, se
# reintenta con el inodo vigente y no se acepta el viejo.
sim_run 'lock_acquire; echo FIRST > "'"$sim_home/first.ready"'"; sleep 2; lock_release' \
    > "$LOGS/sim_stale1.out" 2> "$LOGS/sim_stale1.err" &
ss1=$!
for _ in $(seq 1 100); do [ -f "$sim_home/first.ready" ] && break; sleep 0.1; done
sim_run 'lock_acquire; echo SECOND_DONE >> "'"$sim_home/stale_order"'"; lock_release' \
    > "$LOGS/sim_stale2.out" 2> "$LOGS/sim_stale2.err" &
ss2=$!
sleep 0.3
rm -f "$sim_lock"
flock "$sim_lock" -c 'sleep 2' &
ss3=$!
sleep 0.3
if [ ! -f "$sim_home/stale_order" ]; then
    ok "sim_lock_stale_inode_waits"
    record sim_lock_stale_inode_waits 0 "waiting"
else
    bad "sim_lock_stale_inode_waits"
    record sim_lock_stale_inode_waits 1 "no esperó"
fi
wait "$ss1" "$ss2" "$ss3"
if grep -q SECOND_DONE "$sim_home/stale_order" 2>/dev/null \
        && [ "$(stat -c %s "$sim_lock")" = 0 ]; then
    ok "sim_lock_stale_inode_recovers_new_path"
    record sim_lock_stale_inode_recovers_new_path 0 "recovered"
else
    bad "sim_lock_stale_inode_recovers_new_path"
    record sim_lock_stale_inode_recovers_new_path 1 "no recuperó"
fi

# ---------------------------------------------------------------------------
# Evidencia JSON
# ---------------------------------------------------------------------------
python3 - "$EVID" "$RESULTS" <<'PY'
import json, os, sys
evid, results = sys.argv[1], sys.argv[2]
rows = []
for line in open(results, encoding="utf-8").read().splitlines()[1:]:
    parts = line.split("\t", 2)
    if len(parts) == 3:
        rows.append({"id": parts[0], "rc": int(parts[1]),
                     "detail": parts[2]})
doc = {
    "schema": 1,
    "test": "baseline-locks-python-runtime",
    "backend": os.environ.get("RV4_BACKEND_LABEL", ""),
    "prefix": os.environ.get("PREFIX", ""),
    "ok": all(r["rc"] == 0 for r in rows) and bool(rows),
    "failures": [r for r in rows if r["rc"] != 0],
    "results": rows,
    "python_info": json.load(open(os.path.join(evid, "logs/python_info.json")))
    if os.path.isfile(os.path.join(evid, "logs/python_info.json")) else {},
    "nix_identity": json.load(open(os.path.join(evid, "nix-identity.json")))
    if os.path.isfile(os.path.join(evid, "nix-identity.json")) else {},
    "fixed_tools": sorted(os.listdir(os.path.join(
        os.environ.get("HOME", "/data/data/com.termux/files/home"),
        "rv4-fixed-tools")))
    if os.path.isdir(os.path.join(
        os.environ.get("HOME", "/data/data/com.termux/files/home"),
        "rv4-fixed-tools")) else [],
}
open(os.path.join(evid, "evidence.json"), "w").write(
    json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("RESULTADO: FAILS=%d PASS=%d" % (
    len(doc["failures"]), len(rows) - len(doc["failures"])))
print("BASELINE_REGRESSION_SUMMARY_JSON=" + json.dumps({
    "ok": doc["ok"], "backend": doc["backend"],
    "failed": [r["id"] for r in doc["failures"]],
    "passed": len(rows) - len(doc["failures"]),
    "total": len(rows),
}, sort_keys=True, separators=(",", ":")))
sys.exit(0 if doc["ok"] else 1)
PY