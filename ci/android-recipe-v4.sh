#!/data/data/com.termux/files/usr/bin/bash
# Piloto privado Recipe v4 en un AVD Android (Termux real, run-as).
#
# Entrada: $HOME/recipe-v4-bundle/ con default.nix, packages.json,
# recipe-v4-toolchain.json, toolchain-export.nar, expected.json, parity.json y
# provenance.json (generados por ci/recipe-v4-host.sh).
#
# Comprueba:
#   - importación integra del toolchain inmutable fijado (54 componentes);
#   - construcción real de los 7 paquetes del piloto con Nix 2.36;
#   - builder = bash del store, PATH/LD_LIBRARY_PATH solo de store, inputDrvs
#     exactos (toolchain + dependencias de paquete), sin $PREFIX/bin mutable;
#   - payload, metadata, normalización de symlinks y scripts;
#   - reconstrucción independiente (2º build) con $PREFIX/bin/dpkg-deb oculto y
#     NAR hash/outPath/referencias idénticos;
#   - fallos cerrados: bash mutable rechazado, toolchainDigest incorrecto,
#     builder inmutable ausente.
# No publica nada ni modifica el perfil del usuario.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${RECIPE_V4_IN_LOGIN:-0}" != 1 ]; then
  export PATH="$PREFIX/bin:/system/bin:/system/xbin"
  export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
  mkdir -p "$TMPDIR" 2>/dev/null || true
  if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
      && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
    [ -f "$HOME/android-full.sh" ] || {
      echo "FAIL: falta $HOME/android-full.sh para instalar el bootstrap"
      echo "RESULTADO: FAILS=1"
      exit 1
    }
    if ! "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
      echo "FAIL: instalación normal del bootstrap falló"
      echo "RESULTADO: FAILS=1"
      exit 1
    fi
  fi
  exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
    TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
    PATH="$PREFIX/bin:/system/bin:/system/xbin" \
    RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
    BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
    BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
    BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
    RV4_BACKEND_LABEL="${RV4_BACKEND_LABEL:-android-avd-x86_64}" \
    RECIPE_V4_BUNDLE="${RECIPE_V4_BUNDLE:-$HOME/recipe-v4-bundle}" \
    RECIPE_V4_BUNDLE_TAR="${RECIPE_V4_BUNDLE_TAR:-}" \
    RECIPE_V4_IN_LOGIN=1 \
    "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

BUNDLE=${RECIPE_V4_BUNDLE:-$HOME/recipe-v4-bundle}
EVID="$HOME/rv4-evidence"
export RV4_BACKEND_LABEL="${RV4_BACKEND_LABEL:-android-avd-x86_64}"
mkdir -p "$EVID"
echo "== Recipe v4 en Android: uid=$(id -u) arch=$(uname -m) prefix=$PREFIX"
if [ -n "${RECIPE_V4_BUNDLE_TAR:-}" ] && [ -f "$RECIPE_V4_BUNDLE_TAR" ] \
    && [ ! -f "$BUNDLE/default.nix" ]; then
  echo "== extrayendo bundle Recipe v4 desde $RECIPE_V4_BUNDLE_TAR"
  mkdir -p "$BUNDLE"
  tar -xzf "$RECIPE_V4_BUNDLE_TAR" -C "$BUNDLE" || {
    echo "FAIL: no se pudo extraer $RECIPE_V4_BUNDLE_TAR" >&2
    echo "RESULTADO: FAILS=1"
    exit 1
  }
fi

for f in default.nix packages.json recipe-v4-toolchain.json \
         toolchain-export.nar expected.json parity.json provenance.json; do
  if [ -f "$BUNDLE/$f" ]; then
    ok "bundle: $f presente"
  else
    bad "bundle: falta $f"
  fi
done
[ "$FAIL" -eq 0 ] || finish

if ! command -v python3 >/dev/null 2>&1; then
  echo "== instalando python3 en Termux (AVD efímero)"
  export TERMUX_PKG_NO_MIRROR_SELECT=1
  printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
    > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
  (yes | timeout 600 pkg update) >/dev/null 2>&1 || true
  DEBIAN_FRONTEND=noninteractive timeout 900 pkg install -y python \
    </dev/null >/dev/null 2>&1 || true
fi
if command -v python3 >/dev/null 2>&1; then
  ok "python3 disponible"
else
  bad "python3 no disponible para el piloto"
  finish
fi

NIX=$(command -v nix || true)
[ -n "$NIX" ] || NIX="$PREFIX/nix/bin/nix"
NIX_STORE_CMD=$(command -v nix-store || true)
[ -n "$NIX_STORE_CMD" ] || NIX_STORE_CMD="$PREFIX/nix/bin/nix-store"
NIX_INSTANTIATE=$(command -v nix-instantiate || true)
[ -n "$NIX_INSTANTIATE" ] || NIX_INSTANTIATE="$PREFIX/nix/bin/nix-instantiate"
for b in "$NIX" "$NIX_STORE_CMD" "$NIX_INSTANTIATE"; do
  [ -x "$b" ] || { bad "falta binario Nix: $b"; finish; }
done

export NIX_STORE_DIR="$PREFIX/nix/store"
export NIX_STATE_DIR="$PREFIX/nix/var/nix"
export NIX_LOG_DIR="$PREFIX/nix/var/log/nix"
export NIX_CONF_DIR="$HOME/rv4-nix-conf"
mkdir -p "$NIX_STORE_DIR" "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"
[ -f "$NIX_STATE_DIR/db/db.sqlite" ] || {
  bad "no existe la base del store del bootstrap en $NIX_STATE_DIR/db/db.sqlite"
  finish
}
ssl_line=""
if [ -f "$PREFIX/etc/tls/cert.pem" ]; then
  ssl_line="ssl-cert-file = $PREFIX/etc/tls/cert.pem"
fi
arch_guest=$(python3 - "$BUNDLE/expected.json" <<'PY' 2>/dev/null || true
import json, sys
print(json.load(open(sys.argv[1]))["arch"])
PY
)
case "$arch_guest" in
  x86_64|aarch64) ;;
  *) arch_guest=$(uname -m) ;;
esac
case "$arch_guest" in
  x86_64|aarch64) ;;
  *) echo "FAIL: arquitectura no soportada: $arch_guest" >&2; exit 1 ;;
esac
echo "== sistema Nix del piloto: ${arch_guest}-android"
cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = ${arch_guest}-android
max-jobs = 1
substituters =
require-sigs = true
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
$ssl_line
EOF
"$NIX_STORE_CMD" --init >/dev/null 2>&1 || true

echo "== importar toolchain inmutable"
if "$NIX_STORE_CMD" --import < "$BUNDLE/toolchain-export.nar" \
    > "$EVID/import.log" 2>&1; then
  ok "nix-store --import del toolchain"
else
  bad "nix-store --import del toolchain"
  tail -n 40 "$EVID/import.log" || true
  finish
fi

echo "== validar y construir el piloto con Nix real"
if python3 - "$BUNDLE" "$EVID" "$PREFIX" \
    "$NIX" "$NIX_STORE_CMD" "$NIX_INSTANTIATE" <<'PY'
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

bundle = Path(sys.argv[1])
evid_dir = Path(sys.argv[2])
prefix = sys.argv[3]
nix = sys.argv[4]
nix_store = sys.argv[5]
nix_instantiate = sys.argv[6]
store_dir = os.environ["NIX_STORE_DIR"]

manifest = json.loads((bundle / "recipe-v4-toolchain.json").read_text())
expected = json.loads((bundle / "expected.json").read_text())
parity = json.loads((bundle / "parity.json").read_text())
packages = json.loads((bundle / "packages.json").read_text())

fails = []
def fail(msg):
    fails.append(msg)
    print("FAIL: " + msg)
def ok(msg):
    print("PASS: " + msg)

def run(cmd, env=None, check=False):
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(
            f"comando falló (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
    return proc

comps = manifest["components"]
tool_bash = comps[manifest["tools"]["bash"]]["outPath"] + "/bin/bash"
tool_path = ":".join(comps[n]["outPath"] + "/bin" for n in sorted(comps))
tool_lib = ":".join(comps[n]["outPath"] + "/lib" for n in sorted(comps))

# 1. Validar que los 54 componentes del toolchain están en el store real.
missing = []
bad_verify = []
for name in sorted(comps):
    c = comps[name]
    for key in ("outPath", "drvPath"):
        physical = os.path.join(store_dir, c[key].rsplit("/", 1)[-1])
        if not os.path.exists(physical):
            missing.append(f"{name}:{key}:{c[key]}")
    if not missing:
        proc = run([nix_store, "--verify-path", c["outPath"]])
        if proc.returncode != 0:
            bad_verify.append({"package": name, "outPath": c["outPath"],
                                "stderr": proc.stderr.strip()[-400:]})
if missing:
    fail("faltan paths del toolchain: " + ", ".join(missing[:5]))
else:
    ok(f"toolchain: {len(comps)} componentes presentes en {store_dir}")
if bad_verify:
    fail(f"nix-store --verify-path falló en {len(bad_verify)} componentes")
else:
    ok(f"toolchain: nix-store --verify-path OK ({len(comps)})")

def parse_meta(path):
    data = {}
    for line in Path(path).read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k] = v
    return data

def build_and_inspect(name, attempt, ambient_env=None):
    exp = expected["packages"][name]
    pkg = packages[name]
    proc = run([nix_instantiate, str(bundle / "default.nix"), "-A", name],
               env=ambient_env)
    if proc.returncode != 0:
        return {"ok": False, "stage": "instantiate",
                "stderr": proc.stderr.strip()[-2000:]}
    drv = proc.stdout.strip().splitlines()[-1].strip()
    drv_ok = drv == exp["publishedDrvPath"]
    build = run([nix_store, "--realise", drv], env=ambient_env)
    if build.returncode != 0:
        return {"ok": False, "stage": "realise", "drvPath": drv,
                "expectedDrvPath": exp["publishedDrvPath"],
                "stderr": build.stderr.strip()[-2000:]}
    out = exp["outPath"]
    out_ok = out in build.stdout.splitlines() and os.path.isdir(out)
    show = run([nix, "derivation", "show", drv], env=ambient_env)
    if show.returncode != 0:
        return {"ok": False, "stage": "show", "stderr": show.stderr.strip()}
    show_data = json.loads(show.stdout)
    if isinstance(show_data, dict) and isinstance(
            show_data.get("derivations"), dict):
        der_map = show_data["derivations"]
    else:
        der_map = show_data
    entry = der_map.get(drv) or next(iter(der_map.values()))
    def full_path(p):
        if not isinstance(p, str) or not p:
            return p
        return p if p.startswith("/") else store_dir.rstrip("/") + "/" + p
    if isinstance(entry.get("inputs"), dict):
        drvs_raw = entry["inputs"].get("drvs") or {}
    else:
        drvs_raw = entry.get("inputDrvs") or {}
    nix_input_drvs = {}
    for p, val in drvs_raw.items():
        key = full_path(p)
        nix_input_drvs[key] = (list(val.get("outputs") or [])
                               if isinstance(val, dict) else list(val))
    parity_pkg = parity["packages"][name]
    expected_input_drvs = parity_pkg["inputDrvs"]
    path_parts = str(entry.get("env", {}).get("PATH", "")).split(":")
    lib_parts = str(entry.get("env", {}).get("LD_LIBRARY_PATH", "")).split(":")
    builder_ok = entry.get("builder") == tool_bash
    path_ok = entry.get("env", {}).get("PATH") == tool_path
    lib_ok = entry.get("env", {}).get("LD_LIBRARY_PATH") == tool_lib
    no_mutable = (
        "/data/data/com.termux/files/usr/bin"
        not in str(entry.get("builder", "")).split(":")
        and all(p.startswith(store_dir + "/") for p in path_parts if p)
        and all(p.startswith(store_dir + "/") for p in lib_parts if p))
    input_drvs_ok = nix_input_drvs == expected_input_drvs
    refs_proc = run([nix_store, "--query", "--references", drv],
                     env=ambient_env)
    refs = sorted(x.strip() for x in refs_proc.stdout.splitlines()
                   if x.strip())
    refs_ok = refs == sorted(parity_pkg["registeredReferences"])
    nar = run([nix, "hash", "path", "--format", "base16",
                "--algo", "sha256", out], env=ambient_env)
    nar_hash = nar.stdout.strip() if nar.returncode == 0 else ""
    meta = parse_meta(Path(out) / "nix-support" / "termux-meta")
    meta_ok = (
        meta.get("pkg") == pkg["pname"]
        and meta.get("version") == pkg["version"]
        and meta.get("arch") == pkg["arch"]
        and meta.get("url") == pkg["url"]
        and meta.get("sha256") == pkg["sha256"])
    control_ok = (Path(out) / "nix-support" / "control" / "control").is_file()
    deps_file = Path(out) / "nix-support" / "termux-deps"
    deps_ok = deps_file.is_file()
    files = []
    if os.path.isdir(out):
        for dp, dns, fns in os.walk(out):
            for dn in sorted(dns):
                p = Path(dp) / dn
                files.append(str(p.relative_to(out)) + "/")
            for fn in sorted(fns):
                p = Path(dp) / fn
                rel = str(p.relative_to(out))
                if p.is_symlink():
                    files.append(f"{rel} -> {os.readlink(p)}")
                else:
                    files.append(rel)
    checks = {
        "drvPath": drv_ok,
        "outPath": out_ok,
        "builder": builder_ok,
        "PATH": path_ok,
        "LD_LIBRARY_PATH": lib_ok,
        "noMutablePrefixTools": no_mutable,
        "inputDrvs": input_drvs_ok,
        "registeredReferences": refs_ok,
        "metadata": meta_ok,
        "control": control_ok,
        "termuxDeps": deps_ok,
    }
    artifact = {
        "attempt": attempt,
        "ok": all(checks.values()),
        "checks": checks,
        "drvPath": drv,
        "outPath": out,
        "narHash": nar_hash,
        "registeredReferences": refs,
        "builder": entry.get("builder"),
        "args": entry.get("args"),
        "env": entry.get("env"),
        "inputDrvs": nix_input_drvs,
        "meta": meta,
        "termuxDeps": deps_file.read_text()
        if deps_file.is_file() else "",
        "termuxMetaSha256": hashlib.sha256(
            (Path(out) / "nix-support" / "termux-meta").read_bytes()).hexdigest()
        if (Path(out) / "nix-support" / "termux-meta").is_file() else "",
        "files": files,
        "fileCount": len([f for f in files if not f.endswith("/")]),
    }
    # Comprobaciones específicas del piloto.
    extra = {}
    if name == "hello":
        p = Path(out) / "share/doc/hello/copyright"
        extra["symlinkCopyright"] = os.readlink(p) if p.is_symlink() else None
    if name == "bzip2":
        for rel in ("bin/bzless", "bin/bzcat", "bin/bzmore", "bin/bzgrep"):
            p = Path(out) / rel
            extra[rel] = (os.readlink(p) if p.is_symlink()
                           else ("file" if p.is_file() else None))
    if name == "readline":
        p = Path(out) / "lib/libreadline.so.8"
        extra["libreadline.so.8"] = (os.readlink(p)
                                       if p.is_symlink() else None)
    artifact["pilotChecks"] = extra
    return artifact

results = {}
for name in sorted(expected["packages"]):
    a1 = build_and_inspect(name, 1)
    results[name] = {"attempt1": a1}
    if a1.get("ok"):
        ok(f"build {name} drv={a1['drvPath']} out={a1['outPath']} "
           f"nar={a1['narHash']}")
    else:
        fail(f"build {name}: {a1.get('stage')} {a1.get('checks')} "
             f"{a1.get('stderr', '')[-500:]}")

# 2. Comprobaciones semánticas y de payload.
if results["hello"]["attempt1"].get("ok"):
    got = results["hello"]["attempt1"]["pilotChecks"].get("symlinkCopyright")
    if got == prefix + "/share/LICENSES/GPL-3.0.txt":
        ok("hello: symlink relativo colgante normalizado a $PREFIX lógico")
    else:
        fail(f"hello: symlink copyright inesperado: {got!r}")
if results["bzip2"]["attempt1"].get("ok"):
    pc = results["bzip2"]["attempt1"]["pilotChecks"]
    if pc.get("bin/bzless") == "bzmore" and pc.get("bin/bzcat") == "bzip2":
        ok("bzip2: symlinks absolutos internos normalizados a relativos")
    else:
        fail(f"bzip2: symlinks inesperados: {pc}")
    if pc.get("bin/bzmore") == "file" and pc.get("bin/bzgrep") == "file":
        ok("bzip2: payload de scripts presente (bin/bzmore, bin/bzgrep)")
    else:
        fail(f"bzip2: scripts ausentes: {pc}")
if results["readline"]["attempt1"].get("ok"):
    pc = results["readline"]["attempt1"]["pilotChecks"]
    if pc.get("libreadline.so.8") == "libreadline.so.8.3":
        ok("readline: symlink de librería preservado")
    else:
        fail(f"readline: symlink lib inesperado: {pc}")

# 3. Segundo build independiente: borrar salidas y ocultar dpkg-deb mutable.
mutable_dpkg = Path(prefix) / "bin" / "dpkg-deb"
hidden_dpkg = Path(prefix) / "bin" / ".dpkg-deb.rv4-hidden"
hidden_moved = False
hidden_note = "absent"
try:
    if mutable_dpkg.exists() or mutable_dpkg.is_symlink():
        try:
            if hidden_dpkg.exists() or hidden_dpkg.is_symlink():
                hidden_dpkg.unlink()
            os.rename(mutable_dpkg, hidden_dpkg)
            hidden_moved = True
            hidden_note = "renamed"
        except OSError as exc:
            hidden_note = f"not-hidden:{exc.__class__.__name__}"
    # Borrar en orden inverso a las dependencias (primero quien referencia,
    # después las dependencias): Nix no permite borrar un output mientras
    # otro output vigente lo referencia en su base de datos.
    names = sorted(expected["packages"])
    deps = {}
    for n in names:
        raw = (packages[n].get("nixInputDepends")
               if packages[n].get("nixInputDepends") is not None
               else packages[n].get("depends")) or []
        deps[n] = [d for d in raw if d in expected["packages"]]
    remaining = set(names)
    delete_order = []
    while remaining:
        ready = [n for n in sorted(remaining)
                 if not any(n in deps[o] for o in remaining if o != n)]
        if not ready:
            ready = sorted(remaining)
        for n in ready:
            delete_order.append(n)
            remaining.discard(n)
    for name in delete_order:
        out = expected["packages"][name]["outPath"]
        dele = run([nix_store, "--delete", "--ignore-liveness", out])
        if dele.returncode != 0:
            fail(f"no se pudo borrar {name} para reconstrucción: "
                 f"{dele.stderr.strip()[-300:]}")
    for name in sorted(expected["packages"]):
        a2 = build_and_inspect(name, 2)
        results[name]["attempt2"] = a2
        a1 = results[name]["attempt1"]
        if not a2.get("ok"):
            fail(f"rebuild {name}: {a2.get('stage')} {a2.get('checks')} "
                 f"{a2.get('stderr', '')[-400:]}")
            continue
        same = (
            a2["drvPath"] == a1["drvPath"]
            and a2["outPath"] == a1["outPath"]
            and a2["narHash"] == a1["narHash"]
            and a2["registeredReferences"] == a1["registeredReferences"]
            and a2["termuxMetaSha256"] == a1["termuxMetaSha256"]
            and a2["files"] == a1["files"]
            and a2["builder"] == a1["builder"]
            and a2["args"] == a1["args"]
            and a2["env"] == a1["env"])
        results[name]["reproducible"] = same
        if same:
            ok(f"reproducible {name} nar={a2['narHash']} (dpkg-deb mutable "
               "oculto)")
        else:
            fail(f"reproducible {name}: diferencias entre builds")
finally:
    if hidden_moved:
        os.rename(hidden_dpkg, mutable_dpkg)
print(f"PASS: reconstrucción intento 2 (dpkg-deb mutable: {hidden_note})"
      if all(r.get("reproducible") for r in results.values())
      else f"FAIL: dpkg-deb mutable: {hidden_note}")

# 4. Fallos cerrados reales.
negative = {}
# 4a. script v4 ejecutado con bash mutable del prefijo debe rechazarse.
hello_env = results["hello"]["attempt1"].get("env") or {}
hello_args = results["hello"]["attempt1"].get("args") or []
script = hello_args[-1] if hello_args else ""
neg_tmp = Path(tempfile.mkdtemp(prefix="rv4-neg-"))
try:
    neg_out = neg_tmp / "out"
    proc = subprocess.run(
        [str(Path(prefix) / "bin/bash"), "-c", script],
        env={"PATH": f"{prefix}/bin:/system/bin:/system/xbin",
             "out": str(neg_out), "HOME": os.environ.get("HOME", "/")},
        capture_output=True, text=True)
    negative["mutableBashRejected"] = {
        "rc": proc.returncode,
        "stderr": proc.stderr.strip()[-1000:],
        "outCreated": neg_out.exists(),
        "ok": proc.returncode != 0
        and "bash no es del store inmutable" in proc.stderr
        and not neg_out.exists(),
    }
    if negative["mutableBashRejected"]["ok"]:
        ok("negativo: builder con bash mutable rechazado sin fallback")
    else:
        fail(f"negativo: bash mutable no fue rechazado: "
             f"{negative['mutableBashRejected']}")
    # 4b. toolchainDigest incorrecto en packages.json -> fallo de evaluación.
    bad_dir = neg_tmp / "bad-digest"
    bad_dir.mkdir()
    for f in ("default.nix", "packages.json"):
        (bad_dir / f).write_bytes((bundle / f).read_bytes())
    bad_pkgs = json.loads((bad_dir / "packages.json").read_text())
    for p in bad_pkgs.values():
        if isinstance(p, dict) and p.get("recipe_version") == 4:
            p["toolchainDigest"] = "sha256:" + "0" * 64
    (bad_dir / "packages.json").write_text(json.dumps(bad_pkgs))
    proc = run([nix_instantiate, str(bad_dir / "default.nix"), "-A", "hello"])
    negative["wrongToolchainDigest"] = {
        "rc": proc.returncode,
        "stderr": proc.stderr.strip()[-1500:],
        "ok": proc.returncode != 0
        and "toolchainDigest" in proc.stderr,
    }
    if negative["wrongToolchainDigest"]["ok"]:
        ok("negativo: toolchainDigest incorrecto falla en evaluación")
    else:
        fail(f"negativo: toolchainDigest incorrecto no falló: "
             f"{negative['wrongToolchainDigest']}")
    # 4c. builder inmutable ausente (ruta de store inexistente) -> fallo,
    # nunca fallback a $PREFIX/bin/bash.
    bad_builder = neg_tmp / "bad-builder"
    bad_builder.mkdir()
    for f in ("default.nix", "packages.json"):
        (bad_builder / f).write_bytes((bundle / f).read_bytes())
    orig_bash_out = comps[manifest["tools"]["bash"]]["outPath"]
    fake_bash_out = (store_dir + "/" +
                      "0" * 32 + "-termux-bash-missing-pilot")
    text = (bad_builder / "default.nix").read_text()
    if orig_bash_out not in text:
        fail("no se encontró outPath de bash en default.nix")
    else:
        (bad_builder / "default.nix").write_text(
            text.replace(orig_bash_out, fake_bash_out))
        inst = run([nix_instantiate, str(bad_builder / "default.nix"),
                     "-A", "hello"])
        if inst.returncode != 0:
            negative["missingBuilder"] = {
                "stage": "instantiate", "rc": inst.returncode,
                "stderr": inst.stderr.strip()[-1500:], "ok": True}
        else:
            bdrv = inst.stdout.strip().splitlines()[-1].strip()
            proc = run([nix_store, "--realise", bdrv])
            negative["missingBuilder"] = {
                "stage": "realise", "rc": proc.returncode,
                "stderr": proc.stderr.strip()[-1500:],
                "ok": proc.returncode != 0
                and not (Path(fake_bash_out) / "bin/bash").exists()}
        if negative["missingBuilder"]["ok"]:
            ok("negativo: builder inmutable ausente falla cerrado")
        else:
            fail(f"negativo: builder ausente no falló cerrado: "
                 f"{negative['missingBuilder']}")
finally:
    shutil.rmtree(neg_tmp, ignore_errors=True)

# 5. Evidencia JSON final.
evidence = {
    "schema": 1,
    "classification": "private-pilot-android-x86_64",
    "runtimeBackend": os.environ.get("RV4_BACKEND_LABEL", ""),
    "arch": expected["arch"],
    "system": expected["system"],
    "termux_prefix": prefix,
    "toolchainId": manifest["toolchainId"],
    "toolchainDigest": manifest["toolchainDigest"],
    "toolchainComponents": len(comps),
    "toolchainVerifiedPaths": len(comps) - len(bad_verify)
    if not missing else 0,
    "toolchainHashes": {
        name: {
            "drvPath": comps[name]["drvPath"],
            "outPath": comps[name]["outPath"],
        } for name in sorted(comps)
    },
    "packages": results,
    "negative": negative,
    "ok": not fails,
    "failures": fails,
}
(evid_dir / "evidence.json").write_text(
    json.dumps(evidence, indent=2, sort_keys=True) + "\n")
with (evid_dir / "artifacts-list.txt").open("w") as fh:
    for name in sorted(expected["packages"]):
        fh.write(expected["packages"][name]["outPath"]
                 .rsplit("/", 1)[-1] + "\n")
print(json.dumps({
    "ok": not fails,
    "packages": sorted(expected["packages"]),
    "failures": fails,
}, indent=2, sort_keys=True))
sys.exit(1 if fails else 0)
PY
then
  ok "construcción y verificación Recipe v4 en Android"
else
  bad "construcción y verificación Recipe v4 en Android"
fi

if [ -f "$EVID/artifacts-list.txt" ]; then
  echo "== empaquetar artefactos construidos"
  if tar -czf "$HOME/rv4-artifacts.tar.gz" -C "$NIX_STORE_DIR" \
      -T "$EVID/artifacts-list.txt"; then
    sha256sum "$HOME/rv4-artifacts.tar.gz" > "$EVID/artifacts.tar.gz.sha256"
    ok "artefactos empaquetados: $(cat "$EVID/artifacts.tar.gz.sha256")"
  else
    bad "no se pudieron empaquetar los artefactos"
  fi
fi

if [ -f "$EVID/evidence.json" ]; then
  python3 - "$EVID/evidence.json" "$HOME/rv4-artifacts.tar.gz" <<'PY'
import hashlib, json, os, sys
ev = json.load(open(sys.argv[1]))
art = sys.argv[2]
pkgs = {}
for name, rec in sorted(ev.get("packages", {}).items()):
    a1 = rec.get("attempt1") or {}
    a2 = rec.get("attempt2") or {}
    pkgs[name] = {
        "ok": bool(a1.get("ok")),
        "reproducible": bool(rec.get("reproducible")),
        "drvPath": a1.get("drvPath"),
        "outPath": a1.get("outPath"),
        "narHash": a1.get("narHash"),
        "narHash2": a2.get("narHash"),
        "fileCount": a1.get("fileCount"),
        "checks": a1.get("checks"),
        "pilotChecks": a1.get("pilotChecks"),
        "meta": a1.get("meta"),
    }
summary = {
    "ok": bool(ev.get("ok")),
    "runtimeBackend": ev.get("runtimeBackend", ""),
    "arch": ev.get("arch"),
    "system": ev.get("system"),
    "toolchainId": ev.get("toolchainId"),
    "toolchainDigest": ev.get("toolchainDigest"),
    "toolchainComponents": ev.get("toolchainComponents"),
    "packages": pkgs,
    "negative": {
        k: {"ok": bool(v.get("ok")), "rc": v.get("rc"),
            "stage": v.get("stage")}
        for k, v in sorted((ev.get("negative") or {}).items())
    },
    "failures": ev.get("failures") or [],
    "artifactsSha256": hashlib.sha256(open(art, "rb").read()).hexdigest()
    if os.path.isfile(art) else "",
}
print("RECIPE_V4_SUMMARY_JSON=" + json.dumps(
    summary, sort_keys=True, separators=(",", ":")))
PY
fi

finish
