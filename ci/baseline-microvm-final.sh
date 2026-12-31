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
             termux-nix-bootstrap nix-bootstrap-init; do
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
alt="$HOME/rv4-mvm-native-profile"
alt2="$HOME/rv4-mvm-alt2"

run_cmd nix_version 60 nix --version
if grep -q '^nix (Nix) 2\.36\.0$' "$LOGS/nix_version.log"; then
    ok "nix_version_236"
    record nix_version_236 0 "2.36.0"
else
    bad "nix_version_236"
    record nix_version_236 1 "inesperada"
fi

# Lock contaminado con PID: pkg lo trunca con flock y Nix nativo sigue después.
mkdir -p "$(dirname "$profile_lock")"
printf '12345\n' > "$profile_lock"
install_fixed_tools
run_cmd pkg_install_hello_contaminated 1200 pkg install hello
check_lock_empty lock_empty_after_pkg_contaminated "$profile_lock"
if grep -q "contaminado recuperado" "$LOGS/pkg_install_hello_contaminated.log"; then
    ok "lock_recovered_message"
    record lock_recovered_message 0 "contaminado recuperado"
else
    bad "lock_recovered_message"
    record lock_recovered_message 1 "sin mensaje"
fi
run_cmd hello_after_install 60 "$PREFIX/bin/hello"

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
run_cmd pkg_install_python_ytdlp 2400 pkg install python-yt-dlp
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