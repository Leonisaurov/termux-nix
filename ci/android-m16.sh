#!/data/data/com.termux/files/usr/bin/bash
# M16: validación en Android (Termux x86_64) del flake remoto multiarch
# oficial (`termux-multiarch`) consumido EXCLUSIVAMENTE por tarball+https
# publicado en Pages, sin registro local `termux` ni copia del repo:
#   - descarga latest.json y verifica el tarball (sha256/narHash declarados);
#   - nix flake metadata/show --all-systems con registro de flakes vacío;
#   - eval/build de hello desde la cache firmada y ejecución real en env -i;
#   - proyecto externo con inputs.termux.url apuntando al agregador remoto:
#     nix flake lock fija URLs inmutables por sid y narHash, y eval coincide.
# No publica nada ni declara PASS si la red/descarga falla: FAIL claro.
# Variables: RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_* (android-full.sh),
#   M16_PAGES_URL (opcional; default Pages del repo).
# Salida: PASS/FAIL/SKIP, "RESULTADO: FAILS=N"; exit=FAILS.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${M16_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta \$HOME/android-full.sh para instalar el bootstrap"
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
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        M16_PAGES_URL="${M16_PAGES_URL:-}" M16_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

arch=$(uname -m)
sys="${arch}-android"
work="$HOME/android-m16-work"
rm -rf "$work" 2>/dev/null || true
mkdir -p "$work"
cleanup() { rm -rf "$work" 2>/dev/null || true; }
trap cleanup EXIT

if [ -z "${NIX_CONFIG:-}" ]; then
    export NIX_CONFIG="http-connections = 2
max-substitution-jobs = 1
max-jobs = 1
http2 = false
connect-timeout = 10
stalled-download-timeout = 30
filetransfer-retry-attempts = 3"
fi

PAGES_BASE="${M16_PAGES_URL:-https://leonisaurov.github.io/termux-nix/cache}"
AGG_BASE="${PAGES_BASE%/}/termux-multiarch"
AGG_URL="tarball+${AGG_BASE}/termux-multiarch.tar.gz"
empty_registry="$work/empty-registry.json"
printf '%s\n' '{"version": 2, "flakes": []}' > "$empty_registry"

run_nix() {
    local secs=$1
    shift
    timeout -k 10 "$secs" nix --option flake-registry "$empty_registry" "$@"
}

echo "== M16 flake remoto en Android: uid=$(id -u 2>/dev/null) arch=$arch system=$sys agg=$AGG_URL"
[ -x "$PREFIX/bin/nix" ] || [ -L "$PREFIX/bin/nix" ] || [ -n "$(command -v nix || true)" ] || {
    bad "nix no disponible en el prefijo"; finish
}

echo "== descargar latest.json y tarball del agregador"
latest="$work/latest.json"
agg_tar="$work/termux-multiarch.tar.gz"
agg_sig="$work/termux-multiarch.tar.gz.sig"
if timeout 120 curl -fsSL --retry 3 --connect-timeout 15 --max-time 100 \
        -o "$latest" "$AGG_BASE/latest.json" 2> "$work/latest.err"; then
    ok "descargado latest.json del agregador ($AGG_BASE/latest.json)"
else
    bad "no se pudo descargar latest.json ($(tail -n 1 "$work/latest.err" 2>/dev/null || true))"
    finish
fi
timeout 120 curl -fsSL --retry 3 --connect-timeout 15 --max-time 100 \
    -o "$agg_tar" "$AGG_BASE/termux-multiarch.tar.gz" 2> "$work/tar.err" || true
timeout 60 curl -fsSL --retry 3 --connect-timeout 15 --max-time 40 \
    -o "$agg_sig" "$AGG_BASE/termux-multiarch.tar.gz.sig" 2>/dev/null || true
if [ -s "$agg_tar" ]; then
    ok "descargado termux-multiarch.tar.gz ($(wc -c < "$agg_tar") bytes)"
else
    bad "no se pudo descargar termux-multiarch.tar.gz ($(tail -n 1 "$work/tar.err" 2>/dev/null || true))"
    finish
fi
if python3 - "$latest" "$agg_tar" "$sys" <<'PY'
import hashlib
import json
import os
import sys

latest_path, tarball_path, system = sys.argv[1:4]
doc = json.load(open(latest_path, encoding="utf-8"))
if doc.get("schema") != 1:
    raise SystemExit(f"schema inesperado: {doc.get('schema')!r}")
if doc.get("name") != "termux-multiarch":
    raise SystemExit(f"name inesperado: {doc.get('name')!r}")
tarball = doc.get("tarball") or {}
declared = tarball.get("sha256")
actual = hashlib.sha256(open(tarball_path, "rb").read()).hexdigest()
if not declared or actual != declared:
    raise SystemExit(f"sha256 del tarball no coincide: {actual} != {declared}")
if not tarball.get("narHash"):
    raise SystemExit("tarball sin narHash en latest.json")
inputs = doc.get("inputs") or {}
for want in ("x86_64", "aarch64"):
    entry = inputs.get(want) or {}
    if entry.get("arch") != want or not entry.get("snapshot"):
        raise SystemExit(f"input {want} ausente o incompleto en latest.json")
arch = system[:-len("-android")] if system.endswith("-android") else system
if arch not in inputs:
    raise SystemExit(f"latest.json no incluye la arquitectura {arch}")
print(f"latest id={doc.get('id','')} sha256={actual} inputs="
      + ",".join(sorted(inputs)))
PY
then
    ok "latest.json coherente y sha256 del tarball verificado"
else
    bad "latest.json/tarball incoherente"
fi

echo "== nix flake metadata/show del agregador remoto (sin registro local)"
meta_json="$work/meta.json"
if run_nix 300 flake metadata --json --no-write-lock-file "$AGG_URL" \
        > "$meta_json" 2> "$work/meta.err"; then
    if python3 - "$meta_json" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
if not data.get("path"):
    raise SystemExit("metadata sin campo path")
urls = json.dumps(data)
for needle in ("flake-x86_64-", "flake-aarch64-", "catalog-snapshots"):
    if needle not in urls:
        raise SystemExit(f"metadata/locks no fija URL inmutable esperada: {needle}")
print(f"metadata path={data.get('path')} locks_ok=si")
PY
    then
        ok "nix flake metadata del agregador remoto (locks inmutables)"
    else
        bad "nix flake metadata del agregador sin path/locks esperados"
    fi
else
    bad "nix flake metadata $AGG_URL falló/timeout"
    tail -n 20 "$work/meta.err" 2>/dev/null || true
fi
archive_json="$work/archive.json"
if run_nix 300 flake archive --json "$AGG_URL" \
        > "$archive_json" 2> "$work/archive.err"; then
    if python3 - "$archive_json" <<'PY'
import json
import os
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
path = data.get("path")
if not isinstance(path, str) or not path or not os.path.isdir(path):
    raise SystemExit(f"archive sin path materializado: {path!r}")
if not os.path.isfile(os.path.join(path, "flake.nix")):
    raise SystemExit(f"path sin flake.nix: {path}")
print(f"archive path={path}")
PY
    then
        ok "nix flake archive materializó el agregador remoto en store"
    else
        bad "nix flake archive del agregador sin path materializado"
    fi
else
    bad "nix flake archive $AGG_URL falló/timeout"
    tail -n 20 "$work/archive.err" 2>/dev/null || true
fi

show_json="$work/show.json"
if run_nix 300 flake show --all-systems --json --no-write-lock-file "$AGG_URL" \
        > "$show_json" 2> "$work/show.err"; then
    if python3 - "$show_json" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
problems = []
for system in ("x86_64-android", "aarch64-android"):
    # nix flake show --json no lista legacyPackages (comportamiento de Nix);
    # el agregador los expone igualmente y se validan con flake eval/lock.
    for section in ("packages", "apps", "devShells", "checks"):
        cur = data
        for key in (section, system):
            if isinstance(cur, dict):
                cur = cur.get(key)
            else:
                cur = None
        if not isinstance(cur, dict) or not cur:
            problems.append(f"{section}.{system}")
for section in ("packages", "apps"):
    for system in ("x86_64-android", "aarch64-android"):
        if "hello" not in ((data.get(section) or {}).get(system) or {}):
            problems.append(f"{section}.{system}.hello")
if "templates" not in data:
    problems.append("templates")
if problems:
    raise SystemExit("salidas ausentes: " + ", ".join(problems))
print("x86_64-android + aarch64-android presentes (packages/apps/devShells/checks/templates)")
PY
    then
        ok "nix flake show --all-systems del agregador remoto (ambas arquitecturas)"
    else
        bad "nix flake show del agregador incompleto"
    fi
else
    bad "nix flake show --all-systems $AGG_URL falló/timeout"
    tail -n 20 "$work/show.err" 2>/dev/null || true
fi

echo "== eval/build/ejecución de hello x86_64 desde el agregador"
hello_out=$(run_nix 120 eval --raw \
    "$AGG_URL#packages.${sys}.hello.outPath" 2> "$work/eval.err" || true)
if printf '%s\n' "$hello_out" | grep -Eq "^${PREFIX}/nix/store/[0-9a-z]{32}-"; then
    ok "nix eval outPath del agregador: $hello_out"
else
    bad "nix eval packages.${sys}.hello.outPath falló ('${hello_out:-vacío}')"
    tail -n 10 "$work/eval.err" 2>/dev/null || true
fi
if [ -n "$hello_out" ]; then
    build_out=$(run_nix 300 build --no-link --print-out-paths \
        "$AGG_URL#packages.${sys}.hello" 2> "$work/build.err" || true)
    build_out=$(printf '%s\n' "$build_out" | grep -E '/nix/store/[0-9a-z]{32}-' | tail -n 1 | tr -d '\r' || true)
    if [ "$build_out" = "$hello_out" ] && [ -x "$hello_out/bin/hello" ]; then
        ok "nix build del agregador -> $hello_out"
    else
        bad "nix build del agregador falló (got '${build_out:-vacío}' esperado '$hello_out')"
        tail -n 20 "$work/build.err" 2>/dev/null || true
    fi
    if [ -x "$hello_out/bin/hello" ]; then
        run_home="$work/home"; run_tmp="$work/tmp"
        mkdir -p "$run_home" "$run_tmp"
        hello_log="$work/hello.out"
        hello_rc=0
        timeout 60 env -i HOME="$run_home" TMPDIR="$run_tmp" \
            PATH=/system/bin "$hello_out/bin/hello" > "$hello_log" 2>&1 || hello_rc=$?
        if [ "$hello_rc" -eq 0 ] && grep -q 'Hello, world!' "$hello_log"; then
            ok "hello del agregador ejecuta en env -i: $(head -n 1 "$hello_log")"
        else
            bad "hello del agregador no ejecutó (rc=$hello_rc)"
            tail -n 10 "$hello_log" || true
        fi
    fi
    if timeout 30 nix store verify --help > "$work/verify-help.log" 2>&1; then
        sig_rc=0
        timeout 60 nix store verify --sigs-needed 1 "$hello_out" \
            > "$work/verify.log" 2>&1 || sig_rc=$?
        if [ "$sig_rc" -eq 0 ]; then
            ok "firma de cache del hello del agregador verificada (--sigs-needed 1)"
        else
            bad "nix store verify --sigs-needed 1 falló (rc=$sig_rc)"
            tail -n 10 "$work/verify.log" || true
        fi
    else
        skip "nix store verify no disponible en este Nix/AVD"
    fi
fi

echo "== proyecto externo con el agregador remoto y flake.lock"
proj="$work/proj"
mkdir -p "$proj"
cat > "$proj/flake.nix" <<EOF
{
  description = "M16 external project consuming termux-multiarch";
  inputs.termux.url = "$AGG_URL";
  outputs = { self, termux }: {
    packages."x86_64-android".hello = termux.packages."x86_64-android".hello;
    packages."aarch64-android".hello = termux.packages."aarch64-android".hello;
  };
}
EOF
if (cd "$proj" && run_nix 300 flake lock > "$work/lock.log" 2>&1); then
    if python3 - "$proj/flake.lock" <<'PY'
import json
import sys

raw = open(sys.argv[1], encoding="utf-8").read()
data = json.loads(raw)
if "tarball" not in raw or "narHash" not in raw:
    raise SystemExit("flake.lock sin tarball/narHash")
for needle in ("termux-multiarch", "flake-x86_64-", "flake-aarch64-"):
    if needle not in raw:
        raise SystemExit(f"flake.lock no fija {needle}")
if "/data/data/com.termux/files/usr/nix/etc/termux-flake" in raw:
    raise SystemExit("flake.lock usa el flake local del registro")
stack = [data]
found = 0
while stack:
    cur = stack.pop()
    if isinstance(cur, dict):
        if "narHash" in cur:
            found += 1
        stack.extend(cur.values())
    elif isinstance(cur, list):
        stack.extend(cur)
if found < 2:
    raise SystemExit(f"flake.lock con pocos narHash ({found})")
print(f"nodes con narHash={found}")
PY
    then
        ok "nix flake lock del proyecto externo fija agregador y snapshots por narHash"
    else
        bad "flake.lock del proyecto externo no fija los inputs esperados"
    fi
    proj_out=$(cd "$proj" && run_nix 120 eval --raw \
        "path:$proj#packages.${sys}.hello.outPath" 2> "$work/proj-eval.err" || true)
    if [ -n "$hello_out" ] && [ "$proj_out" = "$hello_out" ]; then
        ok "eval del proyecto externo coincide con el outPath del agregador ($proj_out)"
    else
        bad "eval del proyecto externo difiere ('${proj_out:-vacío}' != '${hello_out:-vacío}')"
        tail -n 10 "$work/proj-eval.err" 2>/dev/null || true
    fi
else
    bad "nix flake lock del proyecto externo falló/timeout"
    tail -n 20 "$work/lock.log" 2>/dev/null || true
fi

echo "== resumen M16: FAILS=$FAIL"
finish
