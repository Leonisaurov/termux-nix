#!/data/data/com.termux/files/usr/bin/bash
# Cualificación runtime del candidato Recipe v4 integrado (bootstrap privado +
# caché privada firmada + Nix revisión 6 + catálogo v4 completo).
#
# Se ejecuta DENTRO de Termux Runtime (fast/proot/MicroVM) con Nix real.
# Ejerce:
#   - identidad del bootstrap privado (Nix revisión 6, seed/toolchain firmado,
#     catálogo v4 privado, firma de metadatos);
#   - instalación fresca y correspondencia perfil <-> catálogo v4;
#   - Python, python-pip, python-yt-dlp; paquetes compilados (git, ripgrep);
#   - Vim y Neovim funcionales (wrapper de reparación);
#   - sustitución autenticada desde la substituter privada firmada;
#   - ejecución real de una derivación v4 (figlet) sin output en la cache;
#   - pkg/nix interop, reinstalación, y supervivencia de los inputs inmutables
#     del builder tras una recolección de basura.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"

EVID=${EVID:-$HOME/rv4-integrated-evidence}
export EVID
LOGS="$EVID/logs"
mkdir -p "$EVID" "$LOGS"
RESULTS="$EVID/results.tsv"
printf 'id\trc\tdetail\n' > "$RESULTS"
PASS=0
FAIL=0
SKIPPED=0

ok() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
skip() { SKIPPED=$((SKIPPED + 1)); printf 'SKIP: %s (%s)\n' "$1" "$2"; printf '%s\t0\tSKIP:%s\n' "$1" "$2" >> "$RESULTS"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$RESULTS"; }
check() { # id condition_cmd_desc?
  local id=$1
  shift
  if "$@"; then ok "$id"; record "$id" 0 "ok"; return 0; fi
  bad "$id"; record "$id" 1 "condition failed"; return 1
}
run_cmd() { # id timeout cmd...
  local id=$1 t=$2
  shift 2
  local log="$LOGS/$id.log" rc
  timeout -k 15 "$t" "$@" > "$log" 2>&1
  rc=$?
  if [ "$rc" -eq 0 ]; then
    ok "$id"
  else
    bad "$id (rc=$rc)"
    printf -- '--- tail %s (rc=%s) ---\n' "$id" "$rc"
    tail -n 60 "$log" 2>/dev/null || true
    printf -- '--- end %s ---\n' "$id"
  fi
  record "$id" "$rc" "$*"
  return "$rc"
}

EXPECTED=${EXPECTED:-$HOME/rv4-expected-v4.json}
CACHE_DIR=${RV4_PRIVATE_CACHE_DIR:-$HOME/rv4-private-cache}
CACHE_PORT=${RV4_PRIVATE_CACHE_PORT:-18080}
PROFILE=${TERMUX_NIX_PROFILE:-$PREFIX/nix/var/nix/profiles/default}
PROFILE_LOCK="$PROFILE.lock"
SYSTEM="${TERMUX_NIX_ARCH:-$(uname -m)}-android"
ARCH="${TERMUX_NIX_ARCH:-$(uname -m)}"
LOW_MEMORY=${RV4_LOW_MEMORY:-0}
export NIX_CONF_DIR="$PREFIX/nix/etc"

echo "== Recipe v4 integrado: backend=${RV4_BACKEND_LABEL:-} arch=$ARCH prefix=$PREFIX"
[ -f "$EXPECTED" ] || { echo "FAIL: falta $EXPECTED" >&2; exit 1; }
[ -d "$CACHE_DIR" ] || { echo "FAIL: falta cache $CACHE_DIR" >&2; exit 1; }

# Servir la cache privada en 127.0.0.1:18080 dentro del propio entorno.
# En MicroVM (256 MB, sin loopback configurado) el modo low-memory no levanta
# servidor y omite las pruebas que requieren evaluar el flake completo.
CACHE_PID=''
if [ "$LOW_MEMORY" = 1 ]; then
  skip private_cache_http_server_ready "MicroVM low-memory sin loopback"
else
  ( cd "$CACHE_DIR" && exec "$PREFIX/bin/python3" -m http.server "$CACHE_PORT" \
      --bind 127.0.0.1 ) > "$LOGS/cache-server.log" 2>&1 &
  CACHE_PID=$!
  trap 'kill "${CACHE_PID:-}" 2>/dev/null || true' EXIT
  cache_ready=0
  for _i in $(seq 1 100); do
    if "$PREFIX/bin/python3" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$CACHE_PORT/nix-cache-info', timeout=2).read()" \
        >/dev/null 2>&1; then
      cache_ready=1
      break
    fi
    sleep 0.2
  done
  if [ "$cache_ready" = 1 ]; then
    ok "private_cache_http_server_ready"
    record private_cache_http_server_ready 0 "http://127.0.0.1:$CACHE_PORT"
  else
    bad "private_cache_http_server_ready"
    record private_cache_http_server_ready 1 "no responde"
    cat "$LOGS/cache-server.log" 2>/dev/null || true
  fi
fi

# Algunos backends (PRoot) no permiten a Nix crear su socket GC local; en ese
# caso se marca SKIP explícito para las pruebas que dependen de borrar/GC y no
# se falsea el resultado. El resto de la cualificación sigue siendo obligatoria.
GC_SUPPORTED=1
GC_UNSUPPORTED_REASON=''
if timeout 60 nix-store --gc --print-dead > "$LOGS/gc_probe.log" 2>&1; then
  ok "gc_socket_probe"
  record gc_socket_probe 0 "available"
else
  if grep -q 'cannot bind to socket' "$LOGS/gc_probe.log"; then
    GC_SUPPORTED=0
    GC_UNSUPPORTED_REASON=$(tail -n 1 "$LOGS/gc_probe.log")
    skip gc_socket_probe "backend sin socket GC: $GC_UNSUPPORTED_REASON"
  else
    bad "gc_socket_probe (fallo inesperado)"
    printf -- '--- tail gc_probe ---\n'
    tail -n 20 "$LOGS/gc_probe.log" || true
    record gc_socket_probe 1 "$(tail -n 1 "$LOGS/gc_probe.log")"
  fi
fi

# ---------------------------------------------------------------------------
# 1. Identidad del Nix revisión 6 y del bootstrap privado Recipe v4.
# ---------------------------------------------------------------------------
run_cmd nix_version 60 nix --version
check nix_version_236 grep -qx 'nix (Nix) 2.36.0' "$LOGS/nix_version.log"
nix_bin=$(readlink -f "$PREFIX/bin/nix" 2>/dev/null || true)
[ -n "$nix_bin" ] || nix_bin=$(readlink -f "$PROFILE/bin/nix" 2>/dev/null || true)
nix_root=${nix_bin%/bin/nix}
nix_marker=$(cat "$nix_root/share/nix/termux-build-marker.txt" 2>/dev/null || true)
if [ -n "$nix_bin" ] && [ -x "$nix_bin" ] \
    && [ "$nix_marker" = "termux-nix-build m13 revision 6 patch0008-native-lock-recovery" ] \
    && grep -aq 'TERMUX_NIX_PROFILE_LOCKED_FD' "$nix_bin" \
    && grep -aq 'TERMUX_NIX_BOOTSTRAP_LOCKED_FD' "$nix_bin"; then
  ok "nix_revision6_identity"
  record nix_revision6_identity 0 "bin=$nix_bin marker=$nix_marker"
else
  bad "nix_revision6_identity (bin=$nix_bin marker=$nix_marker)"
  record nix_revision6_identity 1 "bin=$nix_bin marker=$nix_marker"
fi

for f in catalog-metadata.pub.pem recipe-v4-toolchain.json \
         recipe-v4-toolchain.json.sig \
         recipe-v4-toolchain-seed.json recipe-v4-toolchain-seed.json.sig; do
  if [ -f "$PREFIX/nix/etc/$f" ]; then
    ok "bootstrap_metadata:$f"
    record "bootstrap_metadata:$f" 0 "present"
  else
    bad "bootstrap_metadata:$f"
    record "bootstrap_metadata:$f" 1 "missing"
  fi
done

run_cmd verify_toolchain_manifest_signature 60 openssl pkeyutl -verify \
  -pubin -inkey "$PREFIX/nix/etc/catalog-metadata.pub.pem" -rawin \
  -in "$PREFIX/nix/etc/recipe-v4-toolchain.json" \
  -sigfile "$PREFIX/nix/etc/recipe-v4-toolchain.json.sig"
run_cmd verify_toolchain_seed_signature 60 openssl pkeyutl -verify \
  -pubin -inkey "$PREFIX/nix/etc/catalog-metadata.pub.pem" -rawin \
  -in "$PREFIX/nix/etc/recipe-v4-toolchain-seed.json" \
  -sigfile "$PREFIX/nix/etc/recipe-v4-toolchain-seed.json.sig"

run_cmd verify_bootstrap_generation_binding 120 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$PREFIX" "$CACHE_DIR/cache-public.key" <<'PY'
import hashlib, json, os, sys
expected = json.load(open(sys.argv[1], encoding="utf-8"))
prefix = sys.argv[2]
cache_pub = sys.argv[3]
manifest_path = os.path.join(prefix, "nix/etc/recipe-v4-toolchain.json")
seed_path = os.path.join(prefix, "nix/etc/recipe-v4-toolchain-seed.json")
catalog_path = os.path.join(prefix, "nix/etc/termux-flake/catalog.json")
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
manifest = json.load(open(manifest_path, encoding="utf-8"))
seed = json.load(open(seed_path, encoding="utf-8"))
assert sha256_file(catalog_path) == expected["catalogJsonSha256"], "catalogJsonSha256"
assert sha256_file(os.path.join(prefix, "nix/etc/termux-flake/packages.tsv")) \
    == expected["packagesTsvSha256"], "packagesTsvSha256"
assert manifest["toolchainId"] == expected["toolchainId"], manifest["toolchainId"]
assert manifest["toolchainDigest"] == expected["toolchainDigest"], manifest["toolchainDigest"]
assert manifest["arch"] == expected["arch"], manifest["arch"]
assert seed["toolchainId"] == expected["toolchainId"], seed["toolchainId"]
assert seed["toolchainDigest"] == expected["toolchainDigest"], seed["toolchainDigest"]
assert seed["manifestSha256"] == hashlib.sha256(
    open(manifest_path, "rb").read()).hexdigest(), "manifestSha256"
assert seed["privateOnly"] is True and seed["published"] is False
assert seed["bootstrapBoundary"]["independentOfRecipeV4"] is True
if os.path.isfile(cache_pub):
    assert open(cache_pub).read().strip() == expected["cachePublicKey"].strip()
print("binding OK catalogId=" + expected["catalogId"] +
      " toolchainId=" + manifest["toolchainId"])
PY

# Los 54 componentes (108 paths) del toolchain siguen presentes y válidos.
run_cmd verify_toolchain_store_paths 300 "$PREFIX/bin/python3" - \
  "$PREFIX/nix/etc/recipe-v4-toolchain.json" "$PREFIX/nix/store" <<'PY'
import json, os, subprocess, sys
manifest = json.load(open(sys.argv[1], encoding="utf-8"))
store = sys.argv[2]
paths = []
for name, comp in sorted(manifest["components"].items()):
    for key in ("outPath", "drvPath"):
        p = comp[key]
        assert p.startswith(store.rstrip("/") + "/"), p
        assert os.path.exists(os.path.join(store, os.path.basename(p))), p
        paths.append(p)
assert len(paths) == 108, len(paths)
for p in paths:
    r = subprocess.run(["nix-store", "--verify-path", p],
                        capture_output=True, text=True)
    assert r.returncode == 0, (p, r.stderr[-200:])
print(f"toolchain paths verificados={len(paths)}")
PY

# Catálogo v4: metadata obligatoria y correspondencia con expected.
run_cmd verify_catalog_v4_identities 120 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$PREFIX" <<'PY'
import hashlib, json, os, sys
expected = json.load(open(sys.argv[1], encoding="utf-8"))
prefix = sys.argv[2]
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
flake = os.path.join(prefix, "nix/etc/termux-flake")
assert sha256_file(os.path.join(flake, "catalog.json")) \
    == expected["catalogJsonSha256"]
assert sha256_file(os.path.join(flake, "packages.tsv")) \
    == expected["packagesTsvSha256"]
pkgs_tsv = {}
for line in open(os.path.join(flake, "packages.tsv"), encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 3:
        pkgs_tsv[parts[0]] = (parts[1], parts[2])
tsv = {}
for line in open(os.path.join(prefix, "nix/etc/catalog.tsv"), encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 3:
        tsv[parts[0]] = (parts[1], parts[2])
checked = 0
for attr, exp in sorted(expected["packages"].items()):
    apt = exp["aptName"]
    assert apt in pkgs_tsv, f"falta {apt} en packages.tsv"
    got_attr, got_out = pkgs_tsv[apt]
    assert got_attr == attr, (apt, got_attr, attr)
    assert got_out == exp["outPath"], (apt, got_out, exp["outPath"])
    assert apt in tsv, f"falta {apt} en catalog.tsv"
    assert tsv[apt][1] == exp["outPath"], (apt, tsv[apt][1], exp["outPath"])
    assert exp["outPath"].startswith(
        "/data/data/com.termux/files/usr/nix/store/"), exp["outPath"]
    checked += 1
print(f"identidades de catálogo v4 verificadas={checked}")
PY

# ---------------------------------------------------------------------------
# 2. Instalación fresca: perfil sembrado coincide con el catálogo privado v4.
# ---------------------------------------------------------------------------
run_cmd pkg_list_installed 120 pkg list-installed
run_cmd profile_list_json 120 nix profile list --profile "$PROFILE" --json
run_cmd verify_fresh_profile_matches_catalog 120 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$PROFILE" "$PREFIX/bin/python3" <<'PY'
import json, subprocess, sys
expected = json.load(open(sys.argv[1], encoding="utf-8"))
profile = sys.argv[2]
py = sys.argv[3]
proc = subprocess.run(["nix", "profile", "list", "--profile", profile, "--json"],
                       capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
manifest = json.loads(proc.stdout)
elements = manifest.get("elements") or {}
by_attr = {}
for name, el in elements.items():
    attr_path = el.get("attrPath") or ""
    if attr_path.startswith("packages." + expected["system"] + "."):
        by_attr[attr_path.rsplit(".", 1)[-1]] = el
for seed in expected["profileSeeds"]:
    attr = seed
    el = by_attr.get(attr)
    assert el is not None, f"semilla ausente en perfil: {attr}"
    p = expected["packages"][attr]
    wanted = p.get("flakeOutPath") or p["outPath"]
    assert el.get("storePaths") == [wanted], (
        attr, el.get("storePaths"), wanted)
    assert el.get("originalUrl") in ("flake:termux", "termux"), el
for own in ("nix", "libblake3-termux", "termux-nix"):
    assert own in elements, f"propio ausente: {own}"
# El perfil fresco no debe contener elementos planos legacy termux-*.
assert not [n for n in elements if n.startswith("termux-pkg")], list(elements)
print(f"perfil fresco OK: semillas={len(expected['profileSeeds'])} "
      f"elementos={len(elements)}")
PY

run_cmd profile_nix_is_revision6 60 "$PREFIX/bin/python3" - \
  "$PROFILE" <<'PY'
import os, subprocess, sys
profile = sys.argv[1]
target = os.path.realpath(profile)
bin_path = os.path.join(target, "bin/nix")
real = os.path.realpath(bin_path)
marker = open(os.path.join(real.rsplit("/bin/", 1)[0],
                           "share/nix/termux-build-marker.txt"),
               encoding="utf-8").read().strip()
assert marker == "termux-nix-build m13 revision 6 patch0008-native-lock-recovery", marker
assert "/nix/store/" in real, real
print("profile nix revision6:", real)
PY

# ---------------------------------------------------------------------------
# 3. Python, python-pip, python-yt-dlp, compilados, Vim y Neovim.
# ---------------------------------------------------------------------------
run_cmd hello_runs 60 "$PREFIX/bin/hello"
run_cmd python_version 60 python3 --version
run_cmd python_pip_version 120 python3 -m pip --version
run_cmd ytdlp_version 120 yt-dlp --version
run_cmd python_imports 120 python3 -c \
  'import importlib.metadata, yt_dlp, msgpack, ssl, sqlite3, zlib, bz2, lzma; print(importlib.metadata.version("yt-dlp"), msgpack.version)'
run_cmd python_sys_prefix 120 python3 -c \
  'import sys; print(sys.prefix); assert sys.prefix == "/data/data/com.termux/files/usr", sys.prefix'
run_cmd git_version 60 git --version
run_cmd rg_version 60 rg --version
if [ "$LOW_MEMORY" != 1 ]; then
# Vim y Neovim se instalan por `pkg` (envoltorios de reparación reales del
# flake v4) para ejercitar también la sustitución privada de esos outputs.
run_cmd pkg_install_vim_neovim 1800 pkg install vim neovim
run_cmd verify_vim_neovim_profile_outpaths 120 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$PROFILE" <<'PY'
import json, subprocess, sys
expected = json.load(open(sys.argv[1], encoding="utf-8"))
proc = subprocess.run(["nix", "profile", "list", "--profile", sys.argv[2],
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
elements = json.loads(proc.stdout)["elements"]
by_attr = {}
for name, el in elements.items():
    ap = el.get("attrPath") or ""
    if ap.startswith("packages." + expected["system"] + "."):
        by_attr[ap.rsplit(".", 1)[-1]] = el
for attr in ("vim", "neovim"):
    el = by_attr.get(attr)
    assert el is not None, f"falta {attr} en el perfil"
    want = expected["packages"][attr]["flakeOutPath"]
    base = expected["packages"][attr]["outPath"]
    assert el["storePaths"] == [want], (attr, el["storePaths"], want)
    assert el["storePaths"] != [base], (attr, "no es el wrapper de reparación")
print("vim/neovim instalados como wrappers v4 del catálogo privado")
PY
run_cmd vim_version 60 vim --version
run_cmd vim_functional_edit 120 bash -c \
  'set -e; f="$HOME/rv4-vim-edit.txt"; printf "initial\n" > "$f"; vim -Nu NONE -n -es -c "s/initial/vim-v4-ok/" -c "wq" "$f"; grep -qx "vim-v4-ok" "$f"; echo vim-functional-ok'
NEOVIM_GATE=${RV4_NEOVIM_GATE:-$HOME/android-neovim-functional-gate.sh}
run_cmd neovim_functional_gate 300 bash "$NEOVIM_GATE" "$PREFIX/bin/nvim"

# Correspondencia de las identidades evaluadas con el catálogo v4 privado.
run_cmd verify_tested_flake_identities 300 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$PREFIX" <<'PY'
import json, os, subprocess, sys
expected = json.load(open(sys.argv[1], encoding="utf-8"))
prefix = sys.argv[2]
flake = os.path.join(prefix, "nix/etc/termux-flake")
tested = {}
for attr in expected["runtimeTestedPackages"]:
    p = expected["packages"][attr]
    out = subprocess.run(
        ["nix", "--extra-experimental-features", "nix-command flakes",
         "eval", "--json", "--apply",
         "p: { drv = p.drvPath; out = p.outPath; }",
         f"path:{flake}#packages.{expected['system']}.{attr}"],
        capture_output=True, text=True)
    assert out.returncode == 0, (attr, out.stderr[-500:])
    got = json.loads(out.stdout)
    drv = got["drv"]
    if p.get("flakeOutPath"):
        assert drv != p["drvPath"], (attr, "wrapper drv no difiere de base")
        assert got["out"] == p["flakeOutPath"], (
            attr, got["out"], p["flakeOutPath"])
        tested[attr] = {"drvPath": drv, "outPath": got["out"],
                         "baseDrvPath": p["drvPath"],
                         "baseOutPath": p["outPath"],
                         "repairWrapper": True}
    else:
        assert drv == p["drvPath"], (attr, drv, p["drvPath"])
        assert got["out"] == p["outPath"], (
            attr, got["out"], p["outPath"])
        tested[attr] = {"drvPath": drv, "outPath": got["out"],
                         "publishedDrvPath": p["publishedDrvPath"],
                         "repairWrapper": False}
open(os.path.join(os.environ.get("EVID", "."),
                   "tested-v4-identities.json"), "w").write(
    json.dumps(tested, indent=2, sort_keys=True) + "\n")
print(f"identidades flake v4 verificadas={len(tested)}")
PY
else
  for _id in pkg_install_vim_neovim verify_vim_neovim_profile_outpaths \
             vim_version vim_functional_edit neovim_functional_gate \
             verify_tested_flake_identities; do
    skip "$_id" "MicroVM low-memory: evaluación/instalación del flake completo excede 256 MB; cubierto en fast/proot/fast-selinux-sim"
  done
fi

# ---------------------------------------------------------------------------
# 4. Sustitución autenticada desde la cache privada firmada.
# ---------------------------------------------------------------------------
if [ "$LOW_MEMORY" != 1 ]; then
run_cmd substitute_sl_from_private_cache 600 nix --extra-experimental-features \
  'nix-command flakes' build --no-link --print-out-paths \
  --option substituters "http://127.0.0.1:$CACHE_PORT" \
  --option require-sigs true termux#sl
sl_out=$(cat "$LOGS/substitute_sl_from_private_cache.log" 2>/dev/null | tail -n 1)
run_cmd verify_sl_outpath 60 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$sl_out" <<'PY'
import json, sys
exp = json.load(open(sys.argv[1], encoding="utf-8"))
got = sys.argv[2].strip()
want = exp["packages"]["sl"]["outPath"]
assert got == want, (got, want)
print("sl outPath coincide con catálogo v4:", got)
PY

run_unsigned_cache_negative() {
  # Cache privada alterada (narinfos sin firma y sin el .deb de sl): Nix no
  # acepta la sustitución no firmada y la construcción no puede completarse.
  run_cmd tamper_private_cache 120 "$PREFIX/bin/python3" - \
    "$CACHE_DIR" "$HOME/rv4-tampered-cache" "$EXPECTED" <<'PY'
import json, os, shutil, sys
from pathlib import Path
cache, tampered, expected_path = map(Path, sys.argv[1:4])
if tampered.exists():
    shutil.rmtree(tampered)
shutil.copytree(cache, tampered)
found = 0
for f in sorted(tampered.glob("*.narinfo")):
    lines = f.read_text(encoding="utf-8").splitlines()
    if any(l.startswith("Sig:") for l in lines):
        f.write_text("\n".join(
            l for l in lines if not l.startswith("Sig:")) + "\n",
            encoding="utf-8")
        found += 1
assert found > 0
exp = json.load(open(expected_path, encoding="utf-8"))
deb = exp["packages"]["sl"]["debPath"]
deb_hash = os.path.basename(deb)[:32]
deb_info = tampered / f"{deb_hash}.narinfo"
removed = 0
if deb_info.exists():
    deb_info.unlink()
    removed = 1
print(f"narinfos sin firma: {found}; narinfo .deb sl retirado: {removed}")
PY
  ( cd "$HOME/rv4-tampered-cache" && exec "$PREFIX/bin/python3" -m http.server 18081 \
      --bind 127.0.0.1 ) > "$LOGS/tampered-cache-server.log" 2>&1 &
  TAMPER_PID=$!
  trap 'kill "$CACHE_PID" "${TAMPER_PID:-}" 2>/dev/null || true' EXIT
  for _i in $(seq 1 100); do
    if "$PREFIX/bin/python3" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18081/nix-cache-info', timeout=2).read()" \
        >/dev/null 2>&1; then break; fi
    sleep 0.2
  done
  nix-store --delete --ignore-liveness "$sl_out" > "$LOGS/delete_sl.log" 2>&1 || true
  if [ -e "$sl_out" ]; then
    bad "sl output no se pudo retirar para prueba negativa"
    record unsigned_cache_precondition 1 "sl output sigue presente"
  else
    ok "sl output retirado para prueba negativa"
    record unsigned_cache_precondition 0 "absent"
  fi
  timeout -k 15 600 nix --extra-experimental-features 'nix-command flakes' \
    build --no-link --print-out-paths \
    --option substituters "http://127.0.0.1:18081" \
    --option require-sigs true termux#sl \
    > "$LOGS/unsigned_cache_rejected.log" 2>&1
  unsigned_rc=$?
  if [ "$unsigned_rc" != 0 ] \
      && [ ! -e "$sl_out" ] \
      && grep -Eqi 'signature|not signed|trusted public key' "$LOGS/unsigned_cache_rejected.log"; then
    ok "unsigned_private_cache_rejected"
    record unsigned_private_cache_rejected 0 "rc=$unsigned_rc"
  else
    bad "unsigned_private_cache_rejected (rc=$unsigned_rc)"
    record unsigned_private_cache_rejected 1 "rc=$unsigned_rc"
    tail -n 30 "$LOGS/unsigned_cache_rejected.log" 2>/dev/null || true
  fi
  kill "$TAMPER_PID" 2>/dev/null || true
  trap 'kill "$CACHE_PID" 2>/dev/null || true' EXIT
}

if [ "$GC_SUPPORTED" = 1 ]; then
  run_unsigned_cache_negative
else
  skip tamper_private_cache "$GC_UNSUPPORTED_REASON"
  skip unsigned_cache_precondition "$GC_UNSUPPORTED_REASON"
  skip unsigned_private_cache_rejected "$GC_UNSUPPORTED_REASON"
fi

# ---------------------------------------------------------------------------
# 5. Ejecución REAL de una derivación v4 (figlet) con solo su .deb en la cache.
# ---------------------------------------------------------------------------
run_cmd real_v4_build_figlet 1200 nix --extra-experimental-features \
  'nix-command flakes' build --no-link --print-out-paths \
  --option substituters "http://127.0.0.1:$CACHE_PORT" \
  --option require-sigs true termux#figlet
figlet_out=$(tail -n 1 "$LOGS/real_v4_build_figlet.log" 2>/dev/null || true)
run_cmd verify_real_v4_build_figlet 180 "$PREFIX/bin/python3" - \
  "$EXPECTED" "$figlet_out" "$PREFIX" <<'PY'
import json, os, subprocess, sys
exp = json.load(open(sys.argv[1], encoding="utf-8"))
out = sys.argv[2].strip()
prefix = sys.argv[3]
p = exp["packages"]["figlet"]
assert out == p["outPath"], (out, p["outPath"])
meta_path = os.path.join(out, "nix-support/termux-meta")
assert os.path.isfile(meta_path), meta_path
meta = {}
for line in open(meta_path, encoding="utf-8"):
    if "=" in line:
        k, v = line.rstrip("\n").split("=", 1)
        meta[k] = v
assert meta.get("pkg") == "figlet", meta
# El .deb fijado se obtuvo de la cache privada y está en el store.
deb = p["debPath"]
assert os.path.exists(deb), f"falta inputSrc .deb en store: {deb}"
r = subprocess.run(["nix-store", "--verify-path", deb],
                    capture_output=True, text=True)
assert r.returncode == 0, r.stderr[-300:]
# drvPath de la fachada coincide con el catálogo v4.
flake = os.path.join(prefix, "nix/etc/termux-flake")
ev = subprocess.run(
    ["nix", "--extra-experimental-features", "nix-command flakes",
     "eval", "--raw", f"path:{flake}#packages.{exp['system']}.figlet.drvPath"],
    capture_output=True, text=True)
assert ev.returncode == 0, ev.stderr[-500:]
assert ev.stdout.strip() == p["drvPath"], (ev.stdout.strip(), p["drvPath"])
show = subprocess.run(
    ["nix", "--extra-experimental-features", "nix-command flakes",
     "derivation", "show", p["drvPath"]], capture_output=True, text=True)
assert show.returncode == 0, show.stderr[-500:]
doc = json.loads(show.stdout)
der_map = doc.get("derivations") if isinstance(doc, dict) and "derivations" in doc else doc
entry = der_map.get(p["drvPath"]) or next(iter(der_map.values()))
builder = entry.get("builder", "")
path_parts = [x for x in str((entry.get("env") or {}).get("PATH", "")).split(":") if x]
assert "/data/data/com.termux/files/usr/bin/bash" not in builder, builder
assert builder.startswith("/data/data/com.termux/files/usr/nix/store/"), builder
assert builder == exp["toolchainBashBuilder"], (
    builder, exp["toolchainBashBuilder"])
assert all(x.startswith("/data/data/com.termux/files/usr/nix/store/")
           for x in path_parts), path_parts[:3]
assert "/data/data/com.termux/files/usr/bin" not in path_parts
figlet_bin = os.path.join(out, "bin", "figlet")
assert os.path.isfile(figlet_bin) and os.access(figlet_bin, os.X_OK), figlet_bin
font_dir = os.path.join(out, "share", "figlet")
cmd = [figlet_bin] + (["-d", font_dir] if os.path.isdir(font_dir) else [])     + ["RV4"]
proc = subprocess.run(cmd, capture_output=True, text=True)
assert proc.returncode == 0 and proc.stdout.strip(), (
    proc.returncode, proc.stderr[-300:])
print("figlet v4 real OK builder=" + builder)
PY
else
  for _id in substitute_sl_from_private_cache verify_sl_outpath \
             tamper_private_cache unsigned_cache_precondition \
             unsigned_private_cache_rejected real_v4_build_figlet \
             verify_real_v4_build_figlet; do
    skip "$_id" "MicroVM low-memory: sin loopback y evaluación del flake completo excede 256 MB; cubierto en fast/proot/fast-selinux-sim"
  done
fi

# ---------------------------------------------------------------------------
# 6. pkg/nix interop y reinstalación.
# ---------------------------------------------------------------------------
if [ "$LOW_MEMORY" != 1 ]; then
run_cmd pkg_remove_hello 900 pkg remove hello
run_cmd hello_absent_after_remove 60 bash -c \
  'if [ -e "/data/data/com.termux/files/usr/bin/hello" ] || [ -L "/data/data/com.termux/files/usr/bin/hello" ]; then exit 1; fi'
run_cmd pkg_install_hello 900 pkg install hello
run_cmd hello_after_reinstall 60 "$PREFIX/bin/hello"
run_cmd native_add_sl_profile 600 nix profile add --profile "$HOME/rv4-alt-profile" termux#sl
run_cmd native_remove_sl_profile 600 nix profile remove --profile "$HOME/rv4-alt-profile" sl
run_cmd native_rollback_sl_profile 600 nix profile rollback --profile "$HOME/rv4-alt-profile"
else
  for _id in pkg_remove_hello hello_absent_after_remove pkg_install_hello \
             hello_after_reinstall native_add_sl_profile native_remove_sl_profile \
             native_rollback_sl_profile; do
    skip "$_id" "MicroVM low-memory: mutaciones de perfil que evaluan el flake completo exceden 256 MB; cubierto en fast/proot/fast-selinux-sim"
  done
fi

run_cmd verify_hello_still_catalog_v4 60 "$PREFIX/bin/python3" - \
  "$EXPECTED" <<'PY'
import json, os, sys
exp = json.load(open(sys.argv[1], encoding="utf-8"))
el = exp["packages"]["hello"]
assert os.path.exists(el["outPath"]), el["outPath"]
print("hello v4 presente:", el["outPath"])
PY

# ---------------------------------------------------------------------------
# 7. Raíces GC: los inputs inmutables del builder sobreviven a la recolección.
# ---------------------------------------------------------------------------
if [ "$GC_SUPPORTED" = 1 ]; then
  run_cmd nix_collect_garbage 600 nix-collect-garbage -d
  run_cmd verify_toolchain_after_gc 300 "$PREFIX/bin/python3" - \
    "$PREFIX/nix/etc/recipe-v4-toolchain.json" "$PREFIX/nix/store" \
    "$PREFIX/nix/var/nix/gcroots/recipe-v4-toolchain" <<'PY'
import json, os, subprocess, sys
manifest = json.load(open(sys.argv[1], encoding="utf-8"))
store = sys.argv[2]
roots_dir = sys.argv[3]
paths = []
for name, comp in sorted(manifest["components"].items()):
    for key in ("outPath", "drvPath"):
        p = comp[key]
        assert os.path.exists(os.path.join(store, os.path.basename(p))), (
            "input inmutable eliminado por GC:", p)
        paths.append(p)
assert os.path.isdir(roots_dir), roots_dir
assert len(list(os.listdir(roots_dir))) >= 108, len(os.listdir(roots_dir))
for p in paths[:10] + paths[-10:]:
    r = subprocess.run(["nix-store", "--verify-path", p],
                        capture_output=True, text=True)
    assert r.returncode == 0, (p, r.stderr[-300:])
print(f"inputs inmutables tras GC={len(paths)} roots={len(os.listdir(roots_dir))}")
PY
else
  skip nix_collect_garbage "$GC_UNSUPPORTED_REASON"
  skip verify_toolchain_after_gc "$GC_UNSUPPORTED_REASON"
fi
run_cmd hello_after_gc 60 "$PREFIX/bin/hello"
run_cmd python_after_gc 120 python3 -c \
  'import yt_dlp, msgpack; print("python-after-gc-ok")'

# ---------------------------------------------------------------------------
# Evidencia JSON final.
# ---------------------------------------------------------------------------
"$PREFIX/bin/python3" - "$EVID" "$RESULTS" "$EXPECTED" <<'PY'
import json, os, sys
evid, results_path, expected_path = sys.argv[1], sys.argv[2], sys.argv[3]
rows = []
for line in open(results_path, encoding="utf-8").read().splitlines()[1:]:
    parts = line.split("\t", 2)
    if len(parts) == 3:
        rows.append({"id": parts[0], "rc": int(parts[1]),
                     "detail": parts[2]})
expected = json.load(open(expected_path, encoding="utf-8"))
tested_path = os.path.join(evid, "tested-v4-identities.json")
doc = {
    "schema": 1,
    "test": "recipe-v4-integrated-runtime",
    "backend": os.environ.get("RV4_BACKEND_LABEL", ""),
    "arch": expected.get("arch"),
    "system": expected.get("system"),
    "privateOnly": True,
    "published": False,
    "catalogId": expected.get("catalogId"),
    "snapshotId": expected.get("snapshotId"),
    "toolchainId": expected.get("toolchainId"),
    "toolchainDigest": expected.get("toolchainDigest"),
    "bootstrapSubstituter": expected.get("configCacheUrl"),
    "ok": all(r["rc"] == 0 for r in rows) and bool(rows),
    "failures": [r for r in rows if r["rc"] != 0],
    "skipped": [r["id"] for r in rows if r["detail"].startswith("SKIP:")],
    "results": rows,
    "testedIdentities": json.load(open(tested_path))
    if os.path.isfile(tested_path) else {},
    "installabilityClaimedForCompleteCatalog": False,
}
open(os.path.join(evid, "evidence.json"), "w", encoding="utf-8").write(
    json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("RESULTADO: FAILS=%d PASS=%d SKIPPED=%d" % (
    len(doc["failures"]),
    len(rows) - len(doc["failures"]) - len(doc["skipped"]),
    len(doc["skipped"])))
print("RV4_INTEGRATED_SUMMARY_JSON=" + json.dumps({
    "ok": doc["ok"], "backend": doc["backend"],
    "failed": [r["id"] for r in doc["failures"]],
    "skipped": doc["skipped"],
    "passed": len(rows) - len(doc["failures"]) - len(doc["skipped"]),
    "total": len(rows),
}, sort_keys=True, separators=(",", ":")))
sys.exit(0 if doc["ok"] else 1)
PY
