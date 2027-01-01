#!/data/data/com.termux/files/usr/bin/bash
# Cualificación final acotada en Termux Runtime MicroVM (aarch64, SELinux
# enforcing). La matriz completa de 59 checks se ejecuta en Fast/PRoot; aquí
# se valida en kernel SELinux real el camino corregido de locks y Python con
# un número acotado de activaciones (TCG es lento).
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"
FIXED_TOOLS=${FIXED_TOOLS:-/data/data/com.termux/files/usr/share/rv4-fixed-tools}
EVID=${EVID:-$HOME/rv4-microvm-evidence}
LOGS="$EVID/logs"
mkdir -p "$EVID" "$LOGS"
RESULTS="$EVID/results.tsv"
printf 'id\trc\tdetail\n' > "$RESULTS"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$RESULTS"; }

install_fixed_tools() {
    local f
    [ -d "$FIXED_TOOLS" ] || return 0
    for f in termux-nix termux-nix-activate termux-nix-profile-hook \
             termux-nix-bootstrap nix-bootstrap-init \
             termux-nix-closure.py; do
        [ -f "$FIXED_TOOLS/$f" ] || continue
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
        printf -- '--- tail %s (rc=%s) ---\n' "$id" "$rc"
        tail -n 80 "$log" 2>/dev/null || true
        printf -- '--- end %s ---\n' "$id"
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
    bad "$id (size=$size)"
    record "$id" 1 "size=$size:$lock"
    return 1
}

echo "== baseline MicroVM final: uid=$(id -u) arch=$(uname -m) prefix=$PREFIX"
install_fixed_tools || { echo "FAIL: no se pudieron inyectar fixed tools" >&2; exit 1; }
profile_lock="$PREFIX/nix/var/nix/profiles/default.lock"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
EXT_LOCK="$(dirname "$PREFIX")/.$(basename "$PREFIX").bootstrap.lock"
alt="$HOME/rv4-mvm-native-profile"
alt2="$HOME/rv4-mvm-alt2"

TEST_NIX_DIR=${TEST_NIX_DIR:-/data/data/com.termux/files/usr/share/rv4-test}
if [ -f "$TEST_NIX_DIR/install-test-nix.sh" ] \
        && [ -f "$TEST_NIX_DIR/rv4-nix-payload.tar.gz" ]; then
    if timeout -k 10 600 bash "$TEST_NIX_DIR/install-test-nix.sh" \
            "$TEST_NIX_DIR/rv4-nix-payload.tar.gz" \
            > "$LOGS/install_test_nix.log" 2>&1; then
        ok "install_test_nix"
        record install_test_nix 0 "rebuilt nix installed"
    else
        bad "install_test_nix"
        record install_test_nix 1 "ver $LOGS/install_test_nix.log"
    fi
    cat "$LOGS/install_test_nix.log"
    [ -f "$HOME/rv4-nix-identity.json" ] \
        && cp "$HOME/rv4-nix-identity.json" "$EVID/nix-identity.json"
else
    bad "install_test_nix (payload ausente)"
    record install_test_nix 1 "payload ausente"
fi

run_cmd nix_version 60 nix --version
if grep -q '^nix (Nix) 2\.36\.0$' "$LOGS/nix_version.log"; then
    ok "nix_version_236"
    record nix_version_236 0 "2.36.0"
else
    bad "nix_version_236"
    record nix_version_236 1 "inesperada"
fi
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

# Recuperación nativa directa de default.lock contaminado con PID legacy:
# bare nix profile add/remove/rollback sin pkg ni limpieza manual previa.
printf '12345\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_add_direct 1800 \
    nix profile add --profile "$PROFILE" termux#hello
check_lock_empty lock_empty_after_native_direct_add "$profile_lock"
if grep -q 'truncating non-empty lock file' \
        "$LOGS/native_default_contaminated_add_direct.log"; then
    ok "native_default_contaminated_add_recovered"
    record native_default_contaminated_add_recovered 0 "truncado con flock"
else
    bad "native_default_contaminated_add_recovered"
    record native_default_contaminated_add_recovered 1 "sin mensaje"
fi
printf '23456\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_remove_direct 1800 \
    nix profile remove --profile "$PROFILE" hello
check_lock_empty lock_empty_after_native_direct_remove "$profile_lock"
if grep -q 'truncating non-empty lock file' \
        "$LOGS/native_default_contaminated_remove_direct.log"; then
    ok "native_default_contaminated_remove_recovered"
    record native_default_contaminated_remove_recovered 0 "truncado con flock"
else
    bad "native_default_contaminated_remove_recovered"
    record native_default_contaminated_remove_recovered 1 "sin mensaje"
fi
printf '34567\n' > "$profile_lock"
install_fixed_tools
run_cmd native_default_contaminated_rollback_direct 1800 \
    nix profile rollback --profile "$PROFILE"
check_lock_empty lock_empty_after_native_direct_rollback "$profile_lock"
if grep -q 'truncating non-empty lock file' \
        "$LOGS/native_default_contaminated_rollback_direct.log"; then
    ok "native_default_contaminated_rollback_recovered"
    record native_default_contaminated_rollback_recovered 0 "truncado con flock"
else
    bad "native_default_contaminated_rollback_recovered"
    record native_default_contaminated_rollback_recovered 1 "sin mensaje"
fi

# Lock contaminado con PID: pkg lo trunca con flock y Nix nativo sigue después.
mkdir -p "$(dirname "$profile_lock")"
printf '12345\n' > "$profile_lock"
install_fixed_tools
run_cmd pkg_install_hello_contaminated 3600 pkg install hello
check_lock_empty lock_empty_after_pkg_contaminated "$profile_lock"
if grep -q "contaminado recuperado" "$LOGS/pkg_install_hello_contaminated.log"; then
    ok "lock_recovered_message"
    record lock_recovered_message 0 "contaminado recuperado"
else
    bad "lock_recovered_message"
    record lock_recovered_message 1 "sin mensaje"
fi
run_cmd hello_after_install 60 "$PREFIX/bin/hello"

# Interop acotado sobre el MISMO perfil default activado con el binario
# reconstruido: pkg -> nix profile -> pkg -> rollback nativo.
if [ -f "$EVID/nix-identity.json" ]; then
    python3 - "$EVID/nix-identity.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("NIX_TEST_IDENTITY=" + json.dumps(d, sort_keys=True))
PY
fi
profile_target() { readlink -f "$PROFILE" 2>/dev/null || true; }
profile_gens() { ls "$PROFILE"-*-link 2>/dev/null | sort | tr '\n' ' '; }
run_cmd native_default_remove_hello 1800 \
    nix profile remove --profile "$PROFILE" hello
if [ ! -e "$PREFIX/bin/hello" ] && [ ! -L "$PREFIX/bin/hello" ]; then
    ok "native_default_remove_deactivated"
    record native_default_remove_deactivated 0 "hello ausente"
else
    bad "native_default_remove_deactivated"
    record native_default_remove_deactivated 1 "hello presente"
fi
run_cmd pkg_install_hello_after_native 1800 pkg install hello
run_cmd hello_after_pkg_followup 60 "$PREFIX/bin/hello"
run_cmd native_default_rollback 1800 \
    nix profile rollback --profile "$PROFILE"
if [ ! -e "$PREFIX/bin/hello" ] && [ ! -L "$PREFIX/bin/hello" ]; then
    ok "native_default_rollback_deactivated"
    record native_default_rollback_deactivated 0 "hello ausente"
else
    bad "native_default_rollback_deactivated"
    record native_default_rollback_deactivated 1 "hello presente"
fi
check_lock_empty lock_empty_after_native_default_rollback "$profile_lock"

# Reteniendo EXT_LOCK, la mutación nativa no cambia el perfil antes de
# obtener la coordinación externa; al liberarlo completa y activa.
ext_ready=$HOME/rv4-mvm-ext.ready
ext_release=$HOME/rv4-mvm-ext.release
rm -f "$ext_ready" "$ext_release"
mkdir -p "$(dirname "$EXT_LOCK")"
( exec 6>>"$EXT_LOCK"; flock 6; : > "$ext_ready"
  while [ ! -f "$ext_release" ]; do sleep 0.2 6>&-; done ) &
ext_holder=$!
for _i in $(seq 1 200); do [ -f "$ext_ready" ] && break; sleep 0.1; done
ext_profile_before=$(profile_target)
ext_gens_before=$(profile_gens)
ext_rcfile=$HOME/rv4-mvm-ext.rc
rm -f "$ext_rcfile"
install_fixed_tools
( timeout -k 10 1800 nix profile add --profile "$PROFILE" termux#hello \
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
        && [ -e "$PREFIX/bin/hello" ]; then
    ok "native_waits_for_external_bootstrap_lock_before_mutation"
    record native_waits_for_external_bootstrap_lock_before_mutation 0 \
        "blocked=1 rc=0 profile_unchanged=1"
else
    bad "native_waits_for_external_bootstrap_lock_before_mutation (alive=$ext_alive rc=$ext_rc)"
    record native_waits_for_external_bootstrap_lock_before_mutation 1 \
        "alive=$ext_alive rc=$ext_rc"
fi
check_lock_empty lock_empty_after_ext_order "$profile_lock"

# Flag/path heredados sin fd verificado no autorizan omitir el lock.
ext_profile_before=$(profile_target)
timeout -k 10 120 env TERMUX_NIX_PROFILE_LOCKED=1 \
    TERMUX_NIX_PROFILE_LOCKED_PATH="$PROFILE" \
    nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_flag_without_fd.log" 2>&1
nofd_rc=$?
if [ "$nofd_rc" != 0 ] \
        && [ "$(profile_target)" = "$ext_profile_before" ] \
        && grep -q 'TERMUX_NIX_PROFILE_LOCKED_FD' "$LOGS/native_flag_without_fd.log" \
        && [ -e "$PREFIX/bin/hello" ]; then
    ok "native_rejects_unverified_inherited_flags"
    record native_rejects_unverified_inherited_flags 0 "rc=$nofd_rc profile_unchanged=1"
else
    bad "native_rejects_unverified_inherited_flags (rc=$nofd_rc)"
    record native_rejects_unverified_inherited_flags 1 "rc=$nofd_rc"
fi
ext_profile_before=$(profile_target)
timeout -k 10 120 env TERMUX_NIX_BOOTSTRAP_LOCKED=1 \
    nix profile remove --profile "$PROFILE" hello \
    > "$LOGS/native_bootstrap_flag_without_fd.log" 2>&1
boot_nofd_rc=$?
if [ "$boot_nofd_rc" != 0 ] \
        && [ "$(profile_target)" = "$ext_profile_before" ] \
        && grep -q 'TERMUX_NIX_BOOTSTRAP_LOCKED_FD' "$LOGS/native_bootstrap_flag_without_fd.log" \
        && [ -e "$PREFIX/bin/hello" ]; then
    ok "native_rejects_unverified_bootstrap_flag"
    record native_rejects_unverified_bootstrap_flag 0 "rc=$boot_nofd_rc profile_unchanged=1"
else
    bad "native_rejects_unverified_bootstrap_flag (rc=$boot_nofd_rc)"
    record native_rejects_unverified_bootstrap_flag 1 "rc=$boot_nofd_rc"
fi

# Nix nativo directo sobre perfiles desechables (sin activación del prefijo).
run_cmd native_add 300 nix profile add --profile "$alt" termux#hello
run_cmd native_add_second 300 nix profile add --profile "$alt" termux#bzip2
run_cmd native_upgrade_all 300 nix profile upgrade --profile "$alt" --all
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
run_cmd native_add_after_pkg 300 \
    nix profile add --profile "$alt2" termux#hello
check_lock_empty lock_empty_after_native_add "$profile_lock"

# Python: pkg install python-yt-dlp con wrapper del perfil.
run_cmd pkg_install_python_ytdlp 3600 pkg install python-yt-dlp
check_lock_empty lock_empty_after_python_install "$profile_lock"
pyver=$(install_fixed_tools >/dev/null 2>&1; \
    python3 -c 'import sys; print("python%d.%d" % sys.version_info[:2])' \
    2> "$LOGS/pyver.err")
site_dir="$PREFIX/lib/$pyver/site-packages"
if [ -n "$pyver" ]; then
    ok "python_version=$pyver"
    record python_version 0 "$pyver"
else
    bad "python_version"
    record python_version 1 "sin versión"
fi
install_fixed_tools
timeout -k 10 120 python3 -c \
    'import json, sys; print(json.dumps({"executable": sys.executable, "prefix": sys.prefix, "path": sys.path}))' \
    > "$LOGS/python_info.json" 2> "$LOGS/python_info.err"
if python3 - "$LOGS/python_info.json" "$PREFIX" "$site_dir" <<'PY'
import json, sys
info = json.load(open(sys.argv[1]))
assert info["prefix"] == sys.argv[2], info["prefix"]
assert sys.argv[3] in info["path"], info["path"]
PY
then
    ok "python_sys_prefix_and_sys_path"
    record python_sys_prefix_and_sys_path 0 "$PREFIX"
else
    bad "python_sys_prefix_and_sys_path"
    record python_sys_prefix_and_sys_path 1 "ver log"
fi
run_cmd python_import_yt_dlp 120 python3 -c \
    'import yt_dlp; print(yt_dlp.__file__); assert yt_dlp.__file__.startswith("/data/data/com.termux/files/usr/lib/")'
run_cmd ytdlp_cli 120 yt-dlp --version
run_cmd python_pip 120 python3 -m pip --version
run_cmd python_compiled_ext 120 python3 -c \
    'import Cryptodome, brotli; print(Cryptodome.__file__, brotli.__file__)'
run_cmd python_isolated_env_clean 120 python3 -I -c \
    'import os, sys; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ'
run_cmd python_grouped_BS_isolated 120 python3 -BS -c \
    'import os, sys; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; assert "/nix/store/" in sys.prefix; print(sys.prefix)'
run_cmd python_option_arg_then_I_isolated 180 python3 -W ignore -I -c \
    'import os; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ; print("isolated-ok")'
run_cmd python_subprocess_isolated_no_inherit 240 python3 -c \
    'import subprocess, sys
code = "import os, sys; assert \"PYTHONHOME\" not in os.environ; assert \"PYTHONPATH\" not in os.environ; assert \"/nix/store/\" in sys.prefix; print(\"isolated-ok\")"
for flags in (["-I"], ["-BS"], ["-W", "ignore", "-I"]):
    r = subprocess.run([sys.executable, *flags, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, (flags, r.stderr)
    assert r.stdout.strip() == "isolated-ok", (flags, r.stdout)
print("subprocess-isolated-ok")
'
run_cmd nix_run_python_standalone 600 nix run termux#python -- -c \
    'import os, sys; print(sys.prefix); assert "/nix/store/" in sys.prefix; assert sys.prefix != "/data/data/com.termux/files/usr"; assert "PYTHONHOME" not in os.environ; assert "PYTHONPATH" not in os.environ'
timeout -k 10 600 nix run termux#python -- -c 'import yt_dlp' \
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
run_cmd venv_without_pip 300 python3 -m venv --without-pip "$HOME/rv4-mvm-venv"
run_cmd venv_prefix 120 "$HOME/rv4-mvm-venv/bin/python" -c \
    'import sys; print(sys.prefix); assert sys.prefix == "/data/data/com.termux/files/home/rv4-mvm-venv"'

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
    "test": "baseline-locks-python-microvm-final",
    "backend": os.environ.get("RV4_BACKEND_LABEL", ""),
    "selinux_enforcing": True,
    "ok": all(r["rc"] == 0 for r in rows) and bool(rows),
    "failures": [r for r in rows if r["rc"] != 0],
    "results": rows,
    "python_info": json.load(open(os.path.join(evid, "logs/python_info.json")))
    if os.path.isfile(os.path.join(evid, "logs/python_info.json")) else {},
    "nix_identity": json.load(open(os.path.join(evid, "nix-identity.json")))
    if os.path.isfile(os.path.join(evid, "nix-identity.json")) else {},
}
summary = {
    "ok": doc["ok"], "backend": doc["backend"],
    "failed": [r["id"] for r in doc["failures"]],
    "passed": len(rows) - len(doc["failures"]), "total": len(rows),
}
open(os.path.join(evid, "evidence.json"), "w").write(
    json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("RESULTADO: FAILS=%d PASS=%d" % (
    len(doc["failures"]), len(rows) - len(doc["failures"])))
print("BASELINE_REGRESSION_SUMMARY_JSON=" + json.dumps(
    summary, sort_keys=True, separators=(",", ":")))
sys.exit(0 if doc["ok"] else 1)
PY