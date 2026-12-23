#!/data/data/com.termux/files/usr/bin/bash
# M22.3 + M22.4 en Android (AVD x86_64 4 KiB o MicroVM aarch64 4 KiB):
#   - proyectos declarativos con flake.lock portable inmutable (multiarch y
#     fixture S2 legacy), build/run/shell/develop/print-dev-env/check/init/new;
#   - dos versiones reales del paquete S2 zlib (1.4 actual y 1.3.2 legacy) en
#     proyectos/perfiles distintos, actualizacion selectiva, rollback, GC y
#     convivencia con el perfil compartido;
#   - termux-nix env (plan/apply/rollback/show/run/list) desde el bootstrap;
#   - proyecto externo adaptado cJSON 1.7.18 y plantillas publicadas C++ y
#     Python desde el flake Pages.
# Salida PASS/FAIL/SKIP y "RESULTADO: FAILS=N"; exit = FAILS.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
M22_EXAMPLES=${M22_EXAMPLES}
export HOME="$TERMUX_HOME" PREFIX

if [ "${M22_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$HOME" "$TMPDIR" 2>/dev/null || true
    # En MicroVM el harness vive en usr/bin (prefijo que el swap renombra);
    # copiarlo a HOME evita perderlo antes del re-exec de login.
    self_dir=${SELF%/*}; self_base=${SELF##*/}
    if [ "$SELF" != "$HOME/$self_base" ] \
            && cp -f "$SELF" "$HOME/$self_base" 2>/dev/null; then
        SELF="$HOME/$self_base"
    fi
    if [ ! -f "$HOME/android-full.sh" ] \
            && [ -f "$self_dir/android-full.sh" ]; then
        cp -f "$self_dir/android-full.sh" "$HOME/android-full.sh" 2>/dev/null || true
    fi
    if [ ! -d "$M22_EXAMPLES" ] && [ -f "$PREFIX/bin/m22-examples.tar.gz" ]; then
        mkdir -p "$M22_EXAMPLES"
        tar -xzf "$PREFIX/bin/m22-examples.tar.gz" -C "$M22_EXAMPLES"
    fi
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        full=""
        for cand in "$HOME/android-full.sh" "$PREFIX/bin/android-full.sh"; do
            [ -f "$cand" ] && { full=$cand; break; }
        done
        [ -n "$full" ] || {
            echo "FAIL: falta android-full.sh"; echo "RESULTADO: FAILS=1"; exit 1; }
        if ! timeout -k 20 14400 "$PREFIX/bin/bash" "$full" --install-only; then
            echo "FAIL: instalación bootstrap falló"; echo "RESULTADO: FAILS=1"; exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        M22_EXAMPLES="${M22_EXAMPLES}" \
        M22_EXPECT_TERMUXPKGS_SHA256="${M22_EXPECT_TERMUXPKGS_SHA256:-}" \
        M22_OLD_AGG_URL="${M22_OLD_AGG_URL:-https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots/termux-multiarch-cc0e26b4ba82f7add2895623db41e4335bb370c78772a5741107229aa91cc24d.tar.gz}" \
        NIX_CONFIG="${NIX_CONFIG:-}" \
        M22_TCG_NIX_CONFIG="${M22_TCG_NIX_CONFIG:-0}" \
        TERMUX_NIX_ENV_BUILD_TIMEOUT="${TERMUX_NIX_ENV_BUILD_TIMEOUT:-}" \
        TERMUX_NIX_ENV_TIMEOUT="${TERMUX_NIX_ENV_TIMEOUT:-}" \
        M22_IN_LOGIN=1 "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok()  { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip(){ printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

# Overrides de NIX_CONFIG solo para el MicroVM TCG (el workflow los activa
# con M22_TCG_NIX_CONFIG=1); AVD/Android real usan el nix.conf distribuido.
if [ -z "${NIX_CONFIG:-}" ] && [ "${M22_TCG_NIX_CONFIG:-0}" = 1 ]; then
    export NIX_CONFIG="http-connections = 2
max-substitution-jobs = 1
max-jobs = 1
http2 = false
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5"
fi
export TERMUX_NIX_ENV_BUILD_TIMEOUT="${TERMUX_NIX_ENV_BUILD_TIMEOUT:-2400}"
export TERMUX_NIX_ENV_TIMEOUT="${TERMUX_NIX_ENV_TIMEOUT:-900}"

arch=$(uname -m)
sys="${arch}-android"
EXAMPLES=${M22_EXAMPLES:-$HOME/m22-examples}
work="$HOME/android-m22-declarative-work"
run_home="$work/run-home"; run_tmp="$work/run-tmp"
rm -rf "$work"; mkdir -p "$work" "$run_home" "$run_tmp"
export HOME="$TERMUX_HOME"
PROFILE_SHARED="$PREFIX/nix/var/nix/profiles/default"

echo "== M22.3/M22.4 declarativo en Android: arch=$arch sys=$sys"
echo "guest memoria: $(awk '/^(MemTotal|MemAvailable|SwapTotal):/{printf "%s=%s%s ",$1,$2,$3}' /proc/meminfo)"
for d in declarative-a declarative-b external-cjson; do
    [ -f "$EXAMPLES/$d/flake.nix" ] && [ -f "$EXAMPLES/$d/flake.lock" ] \
        && [ -f "$EXAMPLES/$d/zdemo.c" -o -f "$EXAMPLES/$d/jsontest.c" ] || {
        bad "faltan fuentes del ejemplo $d en $EXAMPLES/$d"; finish; }
done
ok "ejemplos declarativos presentes en $EXAMPLES"

if timeout 1200 pkg update > "$work/pkg-update.log" 2>&1; then
    ok "pkg update (snapshot/flake/registro actuales)"
else
    bad "pkg update"; tail -n 15 "$work/pkg-update.log" || true; finish
fi
command -v termux-nix >/dev/null 2>&1 || {
    bad "falta termux-nix en PATH"; finish; }
if [ ! -f "$PREFIX/nix/bin/termux-nix-env.py" ]; then
    bad "bootstrap sin termux-nix-env.py (se requiere candidato M22 actualizado)"
    finish
fi
ok "bootstrap incluye termux-nix-env.py"

flake_local=""
for cand in "$PREFIX/nix/etc/current/termux-flake" "$PREFIX/nix/etc/termux-flake"; do
    [ -f "$cand/flake.nix" ] && { flake_local=$cand; break; }
done
[ -n "$flake_local" ] || { bad "flake local ausente"; finish; }
if [ -f "$flake_local/termuxpkgs.sha256" ]; then
    got_tp=$(cat "$flake_local/termuxpkgs.sha256")
    if [ -n "${M22_EXPECT_TERMUXPKGS_SHA256:-}" ]; then
        if [ "$got_tp" = "$M22_EXPECT_TERMUXPKGS_SHA256" ]; then
            ok "termuxpkgs publicado coincide con el commit ($got_tp)"
        else
            bad "termuxpkgs publicado $got_tp != esperado $M22_EXPECT_TERMUXPKGS_SHA256"
        fi
    else
        skip "M22_EXPECT_TERMUXPKGS_SHA256 no definido; hash publicado=$got_tp"
    fi
    [ -f "$flake_local/termuxpkgs/default.nix" ] \
        && ok "biblioteca termuxpkgs empaquetada en el flake local" \
        || bad "falta termuxpkgs/default.nix en el flake local"
else
    bad "falta termuxpkgs.sha256 en el flake local"
fi

# ---------------------------------------------------------------------------
# Utilidades de comprobación
# ---------------------------------------------------------------------------
check_lock() { # dir label expected_extra_inputs_csv
    local dir=$1 label=$2 extra=${3:-}
    if python3 - "$dir/flake.lock" "$dir/flake.nix" "$label" "$extra" <<'PY'
import json, sys
lock_path, flake_path, label, extra = sys.argv[1:5]
raw = open(lock_path, encoding="utf-8").read()
if "/data/data" in raw or '"path"' in raw or "flake:termux" in raw:
    raise SystemExit(f"{label}: lock con ruta local/registro indirecto")
data = json.loads(raw)
if data.get("version") != 7 or data.get("root") != "root":
    raise SystemExit(f"{label}: lock version/root inesperado")
nodes = data.get("nodes") or {}
root = nodes.get("root") or {}
inputs = root.get("inputs") or {}
for need in ("termux", "nixpkgs"):
    if need not in inputs:
        raise SystemExit(f"{label}: root.inputs sin {need}: {list(inputs)}")
if inputs.get("nixpkgs") != ["termux"]:
    raise SystemExit(f"{label}: nixpkgs no sigue a termux: {inputs.get('nixpkgs')!r}")
wanted = ["termux"] + [x for x in extra.split(",") if x]
for name in wanted:
    if name not in inputs:
        raise SystemExit(f"{label}: root.inputs sin {name}")
    node = nodes.get(inputs[name]) or {}
    locked = node.get("locked") or {}
    original = node.get("original") or {}
    if locked.get("type") != "tarball" or not str(locked.get("url", "")).startswith("https://"):
        raise SystemExit(f"{label}: input {name} no es tarball https: {locked}")
    if not str(locked.get("narHash", "")).startswith("sha256-"):
        raise SystemExit(f"{label}: input {name} sin narHash SRI: {locked}")
    if original.get("type") != "tarball" or original.get("url") != locked.get("url"):
        raise SystemExit(f"{label}: original de {name} no coincide")
if "github.com/Leonisaurov/termux-nix/releases/download/" not in raw:
    raise SystemExit(f"{label}: URLs no apuntan a snapshots publicados")
flake = open(flake_path, encoding="utf-8").read()
if "flake:termux" in flake or "path:" in flake or "/data/data" in flake:
    raise SystemExit(f"{label}: flake.nix con ruta local/registro")
if 'nixpkgs.follows = "termux"' not in flake:
    raise SystemExit(f"{label}: flake.nix sin nixpkgs.follows")
for needle in ("packages = forAll", "apps = forAll", "devShells = forAll"):
    if needle not in flake:
        raise SystemExit(f"{label}: flake.nix sin {needle}")
print(f"{label}: lock portable con inputs {wanted}")
PY
    then ok "$(python3 - "$dir/flake.lock" "$label" <<'PY'
import json,sys
d=json.load(open(sys.argv[1])); n=d["nodes"]; r=d["nodes"][d["root"]]["inputs"]
print(f"{sys.argv[2]}: lock v7 portable (termux narHash=" + n[r["termux"]]["locked"]["narHash"][:24] + "...)")
PY
)"
    else bad "$label: flake.lock no portable/coherente"; return 1
    fi
}

prep_flake_meta() { # dir label
    local dir=$1 label=$2 meta="$work/meta-$2.json" log="$work/meta-$2.log"
    if timeout -k 10 300 nix flake metadata --json "path:$dir" \
            > "$meta" 2> "$log"; then
        if python3 - "$meta" "$PREFIX/nix/store" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
p = d.get("path", "")
if not p.startswith(sys.argv[2].rstrip("/") + "/"):
    raise SystemExit(f"metadata.path fuera del store: {p!r}")
if not os.path.isdir(p):
    raise SystemExit(f"metadata.path no materializado: {p}")
locks = d.get("locks") or {}
if "nodes" not in locks or "root" not in locks:
    raise SystemExit("metadata.locks sin nodes/root")
if not d.get("description"):
    raise SystemExit("metadata sin description")
PY
        then ok "$label: nix flake metadata resuelve snapshot publicado en store"
        else bad "$label: metadata con path/locks inválidos"; return 1
        fi
    else
        bad "$label: nix flake metadata falló/timeout"
        tail -n 20 "$log" || true
        return 1
    fi
}

check_show() { # dir label expected_attrs_csv
    local dir=$1 label=$2 attrs=$3 out="$work/show-$2.json" log="$work/show-$2.log"
    if timeout -k 10 300 nix flake show --all-systems --json \
            --no-write-lock-file "path:$dir" > "$out" 2> "$log"; then
        if python3 - "$out" "$attrs" "$label" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
attrs = [a for a in sys.argv[2].split(",") if a]
systems = ("x86_64-android", "aarch64-android")
for system in systems:
    pkgs = ((data.get("packages") or {}).get(system)) or {}
    for attr in attrs:
        if attr not in pkgs:
            raise SystemExit(f"{sys.argv[3]}: falta packages.{system}.{attr}")
for key in ("apps", "devShells"):
    if not isinstance(data.get(key), dict):
        raise SystemExit(f"{sys.argv[3]}: falta {key} en show")
PY
        then ok "$label: nix flake show expone packages/apps/devShells multiarch"
        else bad "$label: flake show sin atributos esperados"; return 1
        fi
    else
        bad "$label: nix flake show falló/timeout"
        tail -n 20 "$log" || true
        return 1
    fi
}

run_app_binary() { # label bin pattern
    local label=$1 bin=$2 pat=$3 log="$work/run-$1.log"
    if timeout 90 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
            "$bin" > "$log" 2>&1 && grep -qF "$pat" "$log"; then
        ok "$label ejecuta en env limpio: $(head -n 1 "$log")"
    else
        bad "$label no ejecuta o salida inesperada"
        tail -n 8 "$log" || true
        return 1
    fi
}

build_project() { # dir attr outvar pattern label
    local dir=$1 attr=$2 var=$3 pat=$4 label=$5 build_log="$work/build-$5.log"
    local out="" attempt
    for attempt in 1 2 3; do
        : > "$work/out-$label.txt"
        if timeout -k 15 3600 nix build --no-link --print-out-paths \
                --option timeout 0 --option max-silent-time 0 \
                "path:$dir#$attr" > "$work/out-$label.txt" 2> "$build_log"; then
            out=$(tail -n 1 "$work/out-$label.txt" | tr -d '\r')
            break
        fi
        if [ "$attempt" -lt 3 ] && grep -Eqi 'timed out|Timeout was reached|could not download|cannot build.*network|failed to download' "$build_log"; then
            echo "aviso: fallo transitorio de red en $label (intento $attempt); reintentando" >&2
            sleep $((attempt * 5))
            continue
        fi
        break
    done
    if [ -z "$out" ] || [ ! -x "$out/bin/${6:-zdemo}" ]; then
        bad "$label: nix build falló o sin binario"
        tail -n 25 "$build_log" || true
        return 1
    fi
    ok "$label: nix build -> $out"
    eval "$var=$(printf '%q' "$out")"
    run_app_binary "$label" "$out/bin/${6:-zdemo}" "$pat"
}

template_build() { # tpl expected_output label
    local tpl=$1 expected=$2 label=$3 dir="$work/tpl-$1"
    rm -rf "$dir"; mkdir -p "$dir"
    if ! (cd "$dir" && timeout 300 nix flake init -t "termux#$tpl" \
            > "$work/init-$tpl.log" 2>&1) || [ ! -f "$dir/flake.nix" ]; then
        bad "plantilla $tpl: nix flake init falló"
        tail -n 15 "$work/init-$tpl.log" || true
        return 1
    fi
    if ! (cd "$dir" && timeout 900 nix flake lock > "$work/lock-$tpl.log" 2>&1); then
        bad "plantilla $tpl: nix flake lock falló"
        tail -n 15 "$work/lock-$tpl.log" || true
        return 1
    fi
    local out="" attempt
    for attempt in 1 2 3; do
        if timeout -k 15 3600 nix build --no-link --print-out-paths \
                --option timeout 0 --option max-silent-time 0 \
                "path:$dir" > "$work/out-tpl-$tpl.txt" 2> "$work/build-tpl-$tpl.log"; then
            out=$(tail -n 1 "$work/out-tpl-$tpl.txt" | tr -d '\r')
            break
        fi
        if [ "$attempt" -lt 3 ] && grep -Eqi 'timed out|Timeout was reached|could not download|cannot build.*network|failed to download|Operation timed out' "$work/build-tpl-$tpl.log"; then
            echo "aviso: fallo transitorio de red en plantilla $tpl (intento $attempt); reintentando" >&2
            sleep $((attempt * 10))
            continue
        fi
        break
    done
    local bin
    case "$tpl" in
        cxx) bin="$out/bin/tp-cxx" ;;
        python) bin="$out/bin/tp-python" ;;
        *) bin="$out/bin/tp-c" ;;
    esac
    if [ -z "$out" ] || [ ! -x "$bin" ]; then
        bad "plantilla $tpl: build sin binario"
        tail -n 25 "$work/build-tpl-$tpl.log" || true
        return 1
    fi
    local rlog="$work/run-tpl-$tpl.log"
    if timeout 90 env -i HOME="$run_home" TMPDIR="$run_tmp" PATH=/system/bin \
            "$bin" > "$rlog" 2>&1 && grep -qF "$expected" "$rlog"; then
        ok "plantilla publicada $tpl ($label): build y ejecución -> $(head -n 1 "$rlog")"
    else
        bad "plantilla $tpl no ejecuta/salida inesperada"
        tail -n 8 "$rlog" || true
    fi
}

# ---------------------------------------------------------------------------
# 1. Locks y metadata de los proyectos declarativos
# ---------------------------------------------------------------------------
proj_a="$EXAMPLES/declarative-a"
proj_b="$EXAMPLES/declarative-b"
proj_c="$EXAMPLES/external-cjson"

check_lock "$proj_a" "declarative-a" ""
check_lock "$proj_b" "declarative-b" "legacy-x86,legacy-aarch64"
check_lock "$proj_c" "external-cjson" ""

for pair in "$proj_a:A" "$proj_b:B" "$proj_c:CJSON"; do
    dir=${pair%%:*}; label=${pair#*:}
    prep_flake_meta "$dir" "$label"
done
check_show "$proj_a" "declarative-a" "demo,s2-zlib,hello"
check_show "$proj_b" "declarative-b" "demo,s2-zlib-legacy,hello"
check_show "$proj_c" "external-cjson" "demo,cjson"

# init/new desde el registro local instalado por pkg update.
init_dir="$work/init-default"; mkdir -p "$init_dir"
if (cd "$init_dir" && timeout 120 nix flake init -t termux#default \
        > "$work/init-termux.log" 2>&1) \
        && grep -q 'inputs.termux.url = "flake:termux";' "$init_dir/flake.nix"; then
    ok "nix flake init -t termux#default (registro local)"
else
    bad "nix flake init -t termux#default"; tail -n 15 "$work/init-termux.log" || true
fi
new_dir="$work/new-default"
if timeout 120 nix flake new -t termux#default "$new_dir" \
        > "$work/new-termux.log" 2>&1 \
        && grep -q 'inputs.termux.url = "flake:termux";' "$new_dir/flake.nix"; then
    ok "nix flake new -t termux#default (registro local)"
else
    bad "nix flake new -t termux#default"; tail -n 15 "$work/new-termux.log" || true
fi

# ---------------------------------------------------------------------------
# 2. Store limpio para el fixture y builds A/B/CJSON
# ---------------------------------------------------------------------------
s2z_a=$(timeout 120 nix eval --raw "path:$proj_a#packages.$sys.s2-zlib.outPath" 2> "$work/eval-a.log" || true)
s2z_b=$(timeout 120 nix eval --raw "path:$proj_b#packages.$sys.s2-zlib-legacy.outPath" 2> "$work/eval-b.log" || true)
demo_a_pre=$(timeout 120 nix eval --raw "path:$proj_a#packages.$sys.demo.outPath" 2>/dev/null || true)
demo_b_pre=$(timeout 120 nix eval --raw "path:$proj_b#packages.$sys.demo.outPath" 2>/dev/null || true)
demo_c_pre=$(timeout 120 nix eval --raw "path:$proj_c#packages.$sys.demo.outPath" 2>/dev/null || true)
if [ -z "$s2z_a" ] || [ -z "$s2z_b" ]; then
    bad "no se pudieron evaluar los outPath S2 de A/B"
    tail -n 20 "$work/eval-a.log" "$work/eval-b.log" 2>/dev/null || true
    finish
fi
if [ "$s2z_a" = "$s2z_b" ]; then
    bad "las dos versiones S2 comparten outPath ($s2z_a)"
fi
clean=1
for p in "$s2z_a" "$s2z_b" "$demo_a_pre" "$demo_b_pre" "$demo_c_pre"; do
    [ -n "$p" ] || continue
    if [ -e "$p" ]; then
        clean=0
        bad "store no limpio para fixture: ya existe $p"
    fi
done
[ "$clean" = 1 ] && ok "store limpio para el fixture (outPaths S2/demo ausentes antes de construir)"

# DIAG temporal (se retira tras el diagnostico de signal 9 en builders Nix)
{
    echo "== DIAG inicio fecha=$(date -u +%FT%TZ)"
    echo "-- ulimit -a"; ulimit -a || true
    echo "-- /proc/self/limits"; cat /proc/self/limits || true
    echo "-- diff nix.conf (nix/etc vs etc)"; diff -u "$PREFIX/nix/etc/nix.conf" "$PREFIX/etc/nix/nix.conf" || true
    echo "-- nix/etc/nix.conf"; grep -vE '^[[:space:]]*(#|$)' "$PREFIX/nix/etc/nix.conf" || true
    echo "-- user config"; ls -la "$HOME/.config/nix" 2>&1 || true; cat "$HOME/.config/nix/nix.conf" 2>/dev/null || true
    echo "-- env Nix/HOME/TMPDIR"; env | grep -E '^(NIX|HOME|TMPDIR|PREFIX|TERMUX_NIX)' | sort || true
    echo "-- nix config show"
    nix config show 2>&1 | grep -E '^(max-jobs|timeout|max-silent-time|max-build-log-size|build-hook|build-users-group|sandbox|filter-syscalls|use-cgroups|cores|keep-failed|auto-optimise-store|substituters|require-sigs|http2|http-connections|stalled-download-timeout|connect-timeout|system|extra-platforms|extra-substituters|pre-build-hook|post-build-hook|build-poll-interval|eval-cache|log-lines)' || true
} > "$work/diag.txt" 2>&1
cat "$work/diag.txt"

_time_diag() { python3 -c 'import time; print(f"{time.time():.3f}")' 2>/dev/null || date +%s; }
_t0=$(_time_diag)
if timeout -k 15 600 nix build -vvvv --no-link --print-out-paths "path:$proj_a#demo" \
        > "$work/diag-direct.out" 2> "$work/diag-direct.log"; then
    _t1=$(_time_diag)
    echo "DIAG direct build OK duracion=$(python3 -c "print(f'{$_t1-$_t0:.2f}')" 2>/dev/null || echo '?')s"
    grep -nE "building '|executing builder|using builder args|killing process|builder process|got EOF|finished|success|succeeded" \
        "$work/diag-direct.log" | tail -n 40 || true
else
    rc=$?
    _t1=$(_time_diag)
    echo "DIAG direct build FAIL rc=$rc duracion=$(python3 -c "print(f'{$_t1-$_t0:.2f}')" 2>/dev/null || echo '?')s"
    grep -nE "building '|executing builder|using builder args|killing process|builder process|got EOF|failed due to signal|error:" \
        "$work/diag-direct.log" | tail -n 80 || true
    echo "-- tail diag-direct.log"; tail -n 25 "$work/diag-direct.log" || true
fi
if NIX_CONF_DIR="$PREFIX/nix/etc" timeout -k 15 600 nix build -vvvv --no-link --print-out-paths "path:$proj_a#demo" \
        > "$work/diag-confdir.out" 2> "$work/diag-confdir.log"; then
    echo "DIAG confdir build OK"
    grep -nE "building '|killing process|failed due to signal|error:" "$work/diag-confdir.log" | tail -n 20 || true
else
    echo "DIAG confdir build FAIL rc=$?"
    grep -nE "building '|killing process|failed due to signal|error:" "$work/diag-confdir.log" | tail -n 30 || true
fi
if [ -x "$PREFIX/bin/mkdir" ] && [ -x "$PREFIX/bin/ln" ] && [ -x "$PREFIX/bin/bash" ]; then
    for _i in 1 2 3; do
        if timeout -k 15 120 nix build --impure --no-link -vvvv \
                --expr "builtins.derivation { name = \"diag-tiny-$_i\"; system = \"$sys\"; builder = \"$PREFIX/bin/bash\"; PATH = \"$PREFIX/bin\"; args = [ \"-c\" \"mkdir -p \\\"\$out\\\"; ln -s /etc \\\"\$out/etc\\\"; echo hi > \\\"\$out/x\\\"\" ]; }" \
                > "$work/diag-tiny-$_i.out" 2> "$work/diag-tiny-$_i.log"; then
            echo "DIAG tiny $_i OK"
        else
            echo "DIAG tiny $_i FAIL rc=$?"
            grep -nE "killing process|failed due to signal|error:" "$work/diag-tiny-$_i.log" | tail -n 8 || true
        fi
    done
else
    echo "DIAG tiny omitido: faltan bash/mkdir/ln en $PREFIX/bin"
fi

demo_a_out=""; demo_b_out=""; demo_c_out=""
build_project "$proj_a" "demo" demo_a_out "zlibVersion=1.4 roundtrip=ok" "A-demo" "zdemo" || true
build_project "$proj_b" "demo" demo_b_out "zlibVersion=1.3.2 roundtrip=ok" "B-demo" "zdemo" || true
build_project "$proj_c" "demo" demo_c_out "cjson-project=termux-nix n=42 ok=true" "CJSON-demo" "jsontest" || true

if [ -n "$demo_a_out" ] && [ -n "$demo_b_out" ]; then
    if [ -n "$s2z_a" ] && [ -n "$s2z_b" ] && [ -d "$s2z_a" ] && [ -d "$s2z_b" ] \
            && [ "$s2z_a" != "$s2z_b" ]; then
        ok "dos versiones S2 coexisten en el store: 1.4 y 1.3.2"
    else
        bad "las dos versiones S2 no coexisten como se esperaba"
    fi
fi
for pair in "A:$s2z_a" "B:$s2z_b"; do
    label=${pair%%:*}; path=${pair#*:}
    if [ -n "$path" ] && timeout 90 nix store verify --sigs-needed 1 "$path" \
            > "$work/verify-$label.log" 2>&1; then
        ok "$label: S2 zlib verificado con firma de cache (--sigs-needed 1)"
    else
        bad "$label: nix store verify --sigs-needed 1 falló"
        tail -n 8 "$work/verify-$label.log" 2>/dev/null || true
    fi
    if [ -n "$path" ] && timeout 90 nix-store -q --requisites "$path" \
            > "$work/req-$label.txt" 2>/dev/null \
            && grep -q -- '-termux-zlib-' "$work/req-$label.txt" \
            && ! grep -q '\.deb$' "$work/req-$label.txt"; then
        ok "$label: cierre S2 incluye origen S1 zlib y no .deb"
    else
        bad "$label: cierre S2 sin origen S1 o con .deb"
    fi
done

# nix run/shell/develop/print-dev-env sobre el proyecto A
if timeout -k 15 900 nix run "path:$proj_a#demo" \
        > "$work/nix-run-a.log" 2>&1 \
        && grep -qF "zlibVersion=1.4 roundtrip=ok" "$work/nix-run-a.log"; then
    ok "nix run path:proyectoA#demo ejecuta zlib 1.4"
else
    bad "nix run proyectoA#demo falló"
    tail -n 15 "$work/nix-run-a.log" 2>/dev/null || true
fi
if timeout -k 15 900 nix shell "path:$proj_a#hello" -c hello \
        > "$work/nix-shell-a.log" 2>&1 \
        && grep -qF "Hello, world!" "$work/nix-shell-a.log"; then
    ok "nix shell path:proyectoA#hello -c hello"
else
    bad "nix shell proyectoA#hello falló"
    tail -n 15 "$work/nix-shell-a.log" 2>/dev/null || true
fi
if timeout -k 15 1800 nix develop "path:$proj_a" --command bash -c \
        'printf "hook=%s cc=%s\n" "${M22_DECL_A:-}" "${CC:-}"' \
        > "$work/devshell-a.log" 2>&1 \
        && grep -q 'hook=1' "$work/devshell-a.log" \
        && grep -q 'cc=.*nix/store/' "$work/devshell-a.log"; then
    ok "nix develop proyectoA (mkShell hook y CC del store)"
else
    bad "nix develop proyectoA falló"
    tail -n 20 "$work/devshell-a.log" 2>/dev/null || true
fi
if timeout -k 15 600 nix print-dev-env --json "path:$proj_a" \
        > "$work/print-dev-env-a.json" 2> "$work/print-dev-env-a.log" \
        && python3 - "$work/print-dev-env-a.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
vars_ = data.get("variables") or {}
path = vars_.get("PATH") or {}
path_val = path.get("value", "") if isinstance(path, dict) else str(path)
if "nix/store/" not in path_val:
    raise SystemExit("PATH sin store")
if not vars_:
    raise SystemExit("variables vacías")
PY
then
    ok "nix print-dev-env --json proyectoA (variables con rutas del store)"
else
    bad "nix print-dev-env --json proyectoA falló"
    tail -n 15 "$work/print-dev-env-a.log" 2>/dev/null || true
fi
if timeout -k 15 1800 nix flake check "path:$proj_a" \
        > "$work/flake-check-a.log" 2>&1; then
    ok "nix flake check proyectoA (check demo real ya construido)"
else
    bad "nix flake check proyectoA falló"
    tail -n 20 "$work/flake-check-a.log" 2>/dev/null || true
fi

# Actualización selectiva: cambiar el lock de una copia de A no toca B.
cp -r "$proj_a" "$work/update-a"
sha_a_before=$(sha256sum "$work/update-a/flake.lock" | awk '{print $1}')
sha_b_before=$(sha256sum "$proj_b/flake.lock" | awk '{print $1}')
if (cd "$work/update-a" && timeout 900 nix flake lock \
        --override-input termux "tarball+$M22_OLD_AGG_URL" \
        > "$work/update-a.log" 2>&1); then
    sha_a_after=$(sha256sum "$work/update-a/flake.lock" | awk '{print $1}')
    sha_b_after=$(sha256sum "$proj_b/flake.lock" | awk '{print $1}')
    if [ "$sha_a_after" != "$sha_a_before" ] && [ "$sha_b_after" = "$sha_b_before" ] \
            && grep -q "$(basename "$M22_OLD_AGG_URL")" "$work/update-a/flake.lock"; then
        ok "actualización selectiva: lock de A cambia al snapshot anterior; lock de B intacto"
    else
        bad "actualización selectiva no cumplió independencia de locks"
    fi
else
    bad "nix flake lock --override-input en copia A falló"
    tail -n 15 "$work/update-a.log" 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# 3. Perfiles declarativos termux-nix env: dos versiones, rollback, GC
# ---------------------------------------------------------------------------
spec_a1="$work/spec-a1.json"; spec_a2="$work/spec-a2.json"; spec_b="$work/spec-b.json"
cat > "$spec_a1.json" <<EOF
{"schema":1,"flake":"path:$proj_a","packages":["demo","s2-zlib"],"variables":{"M22_ENV":"A1"}}
EOF
cat > "$spec_a2.json" <<EOF
{"schema":1,"flake":"path:$proj_a","packages":["demo"],"variables":{"M22_ENV":"A2"}}
EOF
cat > "$spec_b.json" <<EOF
{"schema":1,"flake":"path:$proj_b","packages":["demo","s2-zlib-legacy"],"variables":{"M22_ENV":"B"}}
EOF

env_ok=1
if timeout 300 termux-nix env plan --profile a --spec "$spec_a1.json" \
        > "$work/plan-a1.log" 2>&1 && grep -q "ADD" "$work/plan-a1.log"; then
    ok "termux-nix env plan (A1) muestra ADD sin aplicar"
else
    bad "termux-nix env plan (A1) falló"; tail -n 15 "$work/plan-a1.log" || true; env_ok=0
fi
if timeout 1800 termux-nix env apply --profile a --spec "$spec_a1.json" --yes \
        > "$work/apply-a1.log" 2>&1; then
    ok "termux-nix env apply (A1) aplicado"
else
    bad "termux-nix env apply (A1) falló"; tail -n 20 "$work/apply-a1.log" || true; env_ok=0
fi
if [ "$env_ok" = 1 ] && timeout 120 termux-nix env run --profile a -- sh -c \
        'zdemo; printf "env=%s\n" "$M22_ENV"' \
        > "$work/env-run-a1.log" 2>&1 \
        && grep -qF "zlibVersion=1.4 roundtrip=ok" "$work/env-run-a1.log" \
        && grep -qF "env=A1" "$work/env-run-a1.log"; then
    ok "termux-nix env run (A1): zlib 1.4 y variable M22_ENV=A1"
else
    bad "termux-nix env run (A1) falló"; tail -n 15 "$work/env-run-a1.log" 2>/dev/null || true
fi
# apply A2 (cambia conjunto y variables) y comprobar generación declarativa
if timeout 1800 termux-nix env apply --profile a --spec "$spec_a2.json" --yes \
        > "$work/apply-a2.log" 2>&1; then
    ok "termux-nix env apply (A2) cambia conjunto/variables"
else
    bad "termux-nix env apply (A2) falló"; tail -n 20 "$work/apply-a2.log" || true
fi
if timeout 60 termux-nix env show --profile a --json > "$work/show-a.json" 2>/dev/null \
        && python3 - "$work/show-a.json" "$demo_a_out" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
if d.get("historyGenerations") != 2:
    raise SystemExit(f"historyGenerations={d.get('historyGenerations')}")
if d.get("paths") != [sys.argv[2]]:
    raise SystemExit(f"paths={d.get('paths')} != {[sys.argv[2]]}")
if (d.get("spec") or {}).get("variables", {}).get("M22_ENV") != "A2":
    raise SystemExit("variables no actualizadas a A2")
PY
then
    ok "termux-nix env show (A2): 2 generaciones declarativas y spec actualizada"
else
    bad "termux-nix env show (A2) inesperado"; cat "$work/show-a.json" 2>/dev/null | head -c 300 || true
fi
# Perfil B coexistente
if timeout 1800 termux-nix env apply --profile b --spec "$spec_b.json" --yes \
        > "$work/apply-b.log" 2>&1 \
        && timeout 120 termux-nix env run --profile b -- sh -c \
            'zdemo; printf "env=%s\n" "$M22_ENV"' \
            > "$work/env-run-b.log" 2>&1 \
        && grep -qF "zlibVersion=1.3.2 roundtrip=ok" "$work/env-run-b.log" \
        && grep -qF "env=B" "$work/env-run-b.log"; then
    ok "perfil declarativo B coexistente: zlib 1.3.2 legacy y M22_ENV=B"
else
    bad "perfil declarativo B falló"; tail -n 20 "$work/apply-b.log" "$work/env-run-b.log" 2>/dev/null || true
fi
if timeout 60 termux-nix env list --json > "$work/env-list.json" 2>/dev/null \
        && python3 - "$work/env-list.json" <<'PY'
import json, sys
names = {p.get("name") for p in json.load(open(sys.argv[1])).get("profiles", [])}
if not {"a", "b"} <= names:
    raise SystemExit(f"perfiles ausentes: {names}")
PY
then
    ok "termux-nix env list muestra perfiles a y b"
else
    bad "termux-nix env list no muestra a/b"
fi

# Cambiar la generación del perfil compartido no afecta al entorno S2 A.
timeout 90 nix profile list --profile "$PROFILE_SHARED" --json \
    > "$work/shared-before.json" 2> /dev/null || echo '{"elements":{}}' > "$work/shared-before.json"
hello_out=""
if timeout -k 15 1800 nix build --no-link --print-out-paths "path:$proj_a#hello" \
        > "$work/out-hello.txt" 2> "$work/build-hello.log"; then
    hello_out=$(tail -n 1 "$work/out-hello.txt" | tr -d '\r')
fi
if [ -n "$hello_out" ] && timeout 1800 nix profile add --profile "$PROFILE_SHARED" \
        "$hello_out" > "$work/shared-add.log" 2>&1; then
    if timeout 120 termux-nix env run --profile a -- sh -c \
            'zdemo; printf "still-A2=%s\n" "$M22_ENV"' \
            > "$work/env-run-a2-shared.log" 2>&1 \
            && grep -qF "zlibVersion=1.4 roundtrip=ok" "$work/env-run-a2-shared.log" \
            && grep -qF "still-A2=A2" "$work/env-run-a2-shared.log"; then
        ok "entorno S2 A sigue funcionando tras cambiar generación del perfil compartido"
    else
        bad "entorno S2 A dejó de funcionar tras cambio del perfil compartido"
        tail -n 10 "$work/env-run-a2-shared.log" || true
    fi
    # Bajo TCG la activación tras rollback puede incluir el reintento de
    # mantenimiento heredado (timeout interno 600 s) más el enlazado del
    # perfil; 1200 s resultó insuficiente en MicroVM (no en AVD/KVM).
    if timeout 3000 nix profile rollback --profile "$PROFILE_SHARED" \
            > "$work/shared-rollback.log" 2>&1; then
        timeout 90 nix profile list --profile "$PROFILE_SHARED" --json \
            > "$work/shared-after.json" 2>/dev/null || true
        if python3 - "$work/shared-before.json" "$work/shared-after.json" <<'PY'
import json, sys
def paths(path):
    d = json.load(open(path))
    out = set()
    for el in (d.get("elements") or {}).values():
        for p in el.get("storePaths") or []:
            out.add(p)
    return out
if paths(sys.argv[1]) != paths(sys.argv[2]):
    raise SystemExit("perfil compartido no restaurado")
PY
        then
            ok "perfil compartido restaurado (rollback, mismos storePaths)"
        else
            bad "perfil compartido no restaurado tras rollback"
        fi
    else
        bad "nix profile rollback del perfil compartido falló"
        tail -n 15 "$work/shared-rollback.log" || true
    fi
else
    bad "no se pudo añadir hello al perfil compartido para la prueba"
    tail -n 15 "$work/shared-add.log" 2>/dev/null || true
fi

# GC con perfiles activos, rollback declarativo y ejecución posterior.
if timeout 1800 nix store gc > "$work/gc.log" 2>&1; then
    ok "nix store gc ejecutado"
else
    bad "nix store gc falló/timeout"; tail -n 20 "$work/gc.log" || true
fi
gc_ok=1
for p in "$s2z_a" "$s2z_b" "$demo_a_out" "$demo_b_out"; do
    if [ -n "$p" ] && [ ! -e "$p" ]; then
        bad "GC eliminó path activo/necesario: $p"; gc_ok=0
    fi
done
# demo de A2 sigue en perfil A activo (demo_a_out); B activo
[ "$gc_ok" = 1 ] && ok "GC conserva cierres de los perfiles declarativos activos"
if timeout 300 termux-nix env rollback --profile a --yes \
        > "$work/env-rollback-a.log" 2>&1 \
        && timeout 120 termux-nix env run --profile a -- sh -c \
            'zdemo; printf "rolled=%s\n" "$M22_ENV"' \
            > "$work/env-run-rolled.log" 2>&1 \
        && grep -qF "zlibVersion=1.4 roundtrip=ok" "$work/env-run-rolled.log" \
        && grep -qF "rolled=A1" "$work/env-run-rolled.log"; then
    ok "rollback declarativo A -> A1 tras GC: zlib 1.4 y M22_ENV=A1"
else
    bad "rollback declarativo A tras GC falló"
    tail -n 15 "$work/env-rollback-a.log" "$work/env-run-rolled.log" 2>/dev/null || true
fi
if timeout 120 termux-nix env run --profile b -- sh -c \
        'zdemo; printf "stillB=%s\n" "$M22_ENV"' \
        > "$work/env-run-b-after.log" 2>&1 \
        && grep -qF "zlibVersion=1.3.2 roundtrip=ok" "$work/env-run-b-after.log" \
        && grep -qF "stillB=B" "$work/env-run-b-after.log"; then
    ok "perfil B sigue operativo tras GC y rollback de A"
else
    bad "perfil B no operativo tras GC/rollback"
    tail -n 10 "$work/env-run-b-after.log" || true
fi
if [ -n "$s2z_a" ] && timeout 90 env -i HOME="$run_home" TMPDIR="$run_tmp" \
        PATH=/system/bin "$s2z_a/bin/nonexistent" >/dev/null 2>&1; then :; fi

# ---------------------------------------------------------------------------
# 4. Plantillas publicadas C++ y Python (M22.4, foco aarch64)
# ---------------------------------------------------------------------------
template_build "cxx" "termuxpkgs-cxx-ok" "C++/libc++"
template_build "python" "termuxpkgs-python-ok" "Python/Bionic"

finish
