#!/data/data/com.termux/files/usr/bin/bash
# Reproducción mínima del defecto de resolución de módulos Python en el
# perfil activo de Termux-Nix (bootstrap público v0.4.2-m22, scripts
# originales instalados). Se ejecuta dentro de Termux Runtime, no en el host.
# Comprueba que el módulo SÍ existe en el output del paquete y en el perfil
# activo, pero `yt-dlp` falla porque sys.prefix apunta al store del intérprete.
set -uo pipefail
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"
export TERMUX_PKG_NO_MIRROR_SELECT=1

OUT="$HOME/rv4-baseline-repro.json"
LOG="$HOME/rv4-baseline-repro.log"
: > "$LOG"
echo "== baseline Python repro: uid=$(id -u) arch=$(uname -m) prefix=$PREFIX" | tee -a "$LOG"

timeout -k 10 600 pkg update >> "$LOG" 2>&1
upd_rc=$?
echo "pkg update rc=$upd_rc" | tee -a "$LOG"
timeout -k 10 900 pkg install python-yt-dlp >> "$LOG" 2>&1
inst_rc=$?
echo "pkg install python-yt-dlp rc=$inst_rc" | tee -a "$LOG"
# python-yt-dlp puede abortar en el postinst de python-pip por el mismo
# defecto (pip no está en el site-packages del store). Instalamos también un
# paquete Python simple (python-brotli) para comprobar que, cuando la
# activación sí termina, el módulo queda en el perfil pero no se importa.
timeout -k 10 900 pkg install python-brotli >> "$LOG" 2>&1
brotli_inst_rc=$?
echo "pkg install python-brotli rc=$brotli_inst_rc" | tee -a "$LOG"
tail -n 60 "$LOG"

PYBIN=$(command -v python3 || true)
PYREAL=$(readlink -f "$PYBIN" 2>/dev/null || true)
PYINFO=$(timeout 60 "$PYBIN" -c 'import sys, json; print(json.dumps({"executable": sys.executable, "prefix": sys.prefix, "base_prefix": sys.base_prefix, "exec_prefix": sys.exec_prefix, "path": sys.path}))' 2>&1)
PYINFO_RC=$?
YT_OUT=$(timeout 120 yt-dlp --version 2>&1)
YT_RC=$?
PYM_OUT=$(timeout 120 "$PYBIN" -c 'import yt_dlp; print(yt_dlp.__file__)' 2>&1)
PYM_RC=$?
BROTLI_OUT=$(timeout 120 "$PYBIN" -c 'import brotli; print(brotli.__file__)' 2>&1)
BROTLI_RC=$?
STORE_MODS=$(find "$PREFIX/nix/store" -path '*-python-yt-dlp-*/lib/python*/site-packages/yt_dlp/__init__.py' 2>/dev/null | sort | head -5)
PROFILE_MODS=$(find "$PREFIX/lib" -path '*/site-packages/yt_dlp/__init__.py' 2>/dev/null | sort | head -5)
STORE_BROTLI=$(find "$PREFIX/nix/store" -path '*-python-brotli-*/lib/python*/site-packages/brotli.py' 2>/dev/null | sort | head -5)
PROFILE_BROTLI=$(find "$PREFIX/lib" -path '*/site-packages/brotli.py' 2>/dev/null | sort | head -5)
FILES_OUT=$(timeout 120 pkg files python-yt-dlp 2>&1 | head -n 40 || true)
echo "PYBIN=$PYBIN PYREAL=$PYREAL" | tee -a "$LOG"
echo "PYINFO_RC=$PYINFO_RC $PYINFO" | tee -a "$LOG"
echo "YT_RC=$YT_RC YT_OUT=$YT_OUT" | tee -a "$LOG"
echo "PYM_RC=$PYM_RC PYM_OUT=$PYM_OUT" | tee -a "$LOG"
echo "BROTLI_RC=$BROTLI_RC BROTLI_OUT=$BROTLI_OUT" | tee -a "$LOG"
echo "STORE_MODS=$STORE_MODS" | tee -a "$LOG"
echo "PROFILE_MODS=$PROFILE_MODS" | tee -a "$LOG"
echo "STORE_BROTLI=$STORE_BROTLI" | tee -a "$LOG"
echo "PROFILE_BROTLI=$PROFILE_BROTLI" | tee -a "$LOG"

python3 - "$OUT" "$PREFIX" "$PYBIN" "$PYREAL" "$PYINFO_RC" "$PYINFO" \
  "$YT_RC" "$YT_OUT" "$PYM_RC" "$PYM_OUT" "$STORE_MODS" "$PROFILE_MODS" \
  "$inst_rc" "$brotli_inst_rc" "$FILES_OUT" "$LOG" \
  "$BROTLI_RC" "$BROTLI_OUT" "$STORE_BROTLI" "$PROFILE_BROTLI" <<'PY'
import json, os, sys
(out, prefix, pybin, pyreal, pyinfo_rc, pyinfo, yt_rc, yt_out,
 pym_rc, pym_out, store_mods, profile_mods, inst_rc, brotli_inst_rc,
 files_out, log_path, brotli_rc, brotli_out, store_brotli,
 profile_brotli) = sys.argv[1:]
try:
    info = json.loads(pyinfo)
except Exception:
    info = {"raw": pyinfo}
store_mods = [x for x in store_mods.splitlines() if x.strip()]
profile_mods = [x for x in profile_mods.splitlines() if x.strip()]
store_brotli = [x for x in store_brotli.splitlines() if x.strip()]
profile_brotli = [x for x in profile_brotli.splitlines() if x.strip()]
store_present = bool(store_mods)
profile_present = bool(profile_mods) or bool(profile_brotli)
reproduced = (
    info.get("prefix") != prefix
    and isinstance(info.get("prefix"), str)
    and info["prefix"].startswith(prefix + "/nix/store/")
    and store_present
    and bool(store_brotli)
    and bool(profile_brotli)
    and int(brotli_rc) != 0
    and "No module named" in (yt_out + pym_out + brotli_out)
)
doc = {
    "schema": 1,
    "test": "python-yt-dlp-profile-module-resolution-baseline",
    "reproduced": reproduced,
    "install_rc": int(inst_rc),
    "brotli_install_rc": int(brotli_inst_rc),
    "python_bin": pybin,
    "python_real": pyreal,
    "python_info": info,
    "python_info_rc": int(pyinfo_rc),
    "yt_dlp_cli_rc": int(yt_rc),
    "yt_dlp_cli_output": yt_out,
    "python_import_rc": int(pym_rc),
    "python_import_output": pym_out,
    "brotli_import_rc": int(brotli_rc),
    "brotli_import_output": brotli_out,
    "store_module_paths": store_mods,
    "profile_module_paths": profile_mods,
    "store_brotli_paths": store_brotli,
    "profile_brotli_paths": profile_brotli,
    "module_exists_in_package_output": store_present,
    "module_exists_in_active_profile": profile_present,
    "pkg_files_head": files_out.splitlines()[:40],
    "log": log_path,
    "sys_prefix_is_termux_prefix": info.get("prefix") == prefix,
    "sys_prefix_is_store": isinstance(info.get("prefix"), str)
    and info["prefix"].startswith(prefix + "/nix/store/"),
}
open(out, "w").write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
print(json.dumps({
    "reproduced": reproduced,
    "sys_prefix": info.get("prefix"),
    "store_module_present": store_present,
    "profile_module_present": profile_present,
    "yt_dlp_install_rc": int(inst_rc),
    "brotli_install_rc": int(brotli_inst_rc),
    "brotli_import_rc": int(brotli_rc),
    "python_import_rc": int(pym_rc),
}, indent=2, sort_keys=True))
sys.exit(0 if reproduced else 1)
PY