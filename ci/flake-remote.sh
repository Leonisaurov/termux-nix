#!/usr/bin/env bash
# Flujo remoto/multiarch de flakes con Nix 2.36 oficial (sin publicar nada).
#
# Crea flake fixtures locales con:
#   - inputs git+file:// (repo git local con commit) y tarball+file:// (tar.gz
#     local con flake.nix);
#   - un flake combinado que despacha packages."x86_64-android" y
#     packages."aarch64-android" desde inputs distintos, evaluable en un
#     runner x86_64 host sin construir ni descargar paquetes;
#   - flake.lock con rev/narHash, metadata --json, show --all-systems,
#     lock/update y reproducción de outPath pinneado offline;
#   - un pin opcional github: a un repo público pequeño (si falla la red se
#     reporta SKIP honesto, no FAIL).
#
# Entorno esperado (igual que ci/flake-eval.sh): Nix 2.36 en PATH (o NIX_BIN),
# NIX_STORE_DIR/NIX_CONF_DIR del runner CI. No publica releases ni usa
# secretos, y no depende de paquetes GNU/Linux del host.
set -euo pipefail

store_dir=${NIX_STORE_DIR:-}
nix_bin=${NIX_BIN:-nix}
for tool in "$nix_bin" python3 git tar timeout; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "no se encontró '$tool'" >&2
        exit 1
    }
done

cmd_timeout=${FLAKE_CMD_TIMEOUT:-300}
github_timeout=${FLAKE_GITHUB_TIMEOUT:-240}
github_repo=${FLAKE_REMOTE_GITHUB_REPO:-github:NixOS/templates}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fails=0
skips=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }
skip() { echo "SKIP: $*"; skips=$((skips + 1)); }
nix_cmd() {
    local secs=$1
    shift
    timeout "$secs" "$nix_bin" "$@"
}

echo "flake remoto multiarch (github opcional: $github_repo)"

# ---------------------------------------------------------------------------
# 1. Inputs locales: git+file:// (x86_64-android) y tarball+file:// (aarch64)
# ---------------------------------------------------------------------------
x86_repo=$tmp/x86-dep
arm_src=$tmp/arm-src
arm_tar=$tmp/arm-dep.tar.gz
combined=$tmp/combined-flake
mkdir -p "$x86_repo" "$arm_src" "$combined"

write_arch_flake() { # dir system valor nombre
    local dir=$1 system=$2 value=$3 name=$4
    cat > "$dir/flake.nix" <<EOF
{
  description = "termux-nix fixture input ($system)";
  outputs = { self }: {
    packages."$system".fixture = builtins.derivation {
      name = "$name";
      system = "$system";
      builder = "/bin/sh";
      args = [ "-c" "echo $value > \$out" ];
    };
  };
}
EOF
}

write_arch_flake "$x86_repo" "x86_64-android" "x86-v1" "termux-fixture-x86_64-android"
git -C "$x86_repo" init -q
git -C "$x86_repo" add flake.nix
git -C "$x86_repo" \
    -c user.email=fixture@example.invalid -c user.name=fixture \
    commit -q -m "x86 v1"

write_arch_flake "$arm_src" "aarch64-android" "arm-v1" "termux-fixture-aarch64-android"
tar -czf "$arm_tar" -C "$(dirname "$arm_src")" "$(basename "$arm_src")"

cat > "$combined/flake.nix" <<EOF
{
  description = "termux-nix multiarch fixture (x86_64-android + aarch64-android)";
  inputs = {
    x86dep.url = "git+file://$x86_repo";
    armdep.url = "tarball+file://$arm_tar";
  };
  outputs = { self, x86dep, armdep }: {
    packages = {
      "x86_64-android" = x86dep.packages."x86_64-android";
      "aarch64-android" = armdep.packages."aarch64-android";
    };
  };
}
EOF

if (cd "$combined" && nix_cmd "$cmd_timeout" flake lock --offline) \
        > "$tmp/lock.out" 2> "$tmp/lock.err"; then
    pass "nix flake lock del flake multiarch (git+file/tarball+file)"
else
    fail "nix flake lock del flake multiarch"
    cat "$tmp/lock.err" >&2
fi
if [ -f "$combined/flake.lock" ] && python3 - "$combined/flake.lock" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
for name in ("x86dep", "armdep"):
    if name not in root:
        raise SystemExit(f"falta input {name} en root.inputs: {list(root)}")
x = nodes[root["x86dep"]]["locked"]
if x.get("type") != "git" or not re.fullmatch(r"[0-9a-f]{40}", str(x.get("rev", ""))):
    raise SystemExit(f"x86dep locked inesperado: {x!r}")
if not str(x.get("narHash", "")).startswith("sha256-"):
    raise SystemExit(f"x86dep sin narHash: {x!r}")
if "file://" not in str(x.get("url", "")):
    raise SystemExit(f"x86dep url inesperada: {x!r}")
a = nodes[root["armdep"]]["locked"]
if a.get("type") != "tarball":
    raise SystemExit(f"armdep locked inesperado: {a!r}")
if not str(a.get("narHash", "")).startswith("sha256-"):
    raise SystemExit(f"armdep sin narHash: {a!r}")
if "file://" not in str(a.get("url", "")):
    raise SystemExit(f"armdep url inesperada: {a!r}")
PY
then
    pass "lock del multiarch registra rev/narHash y urls file://"
else
    fail "flake.lock multiarch sin rev/narHash esperados"
fi

# ---------------------------------------------------------------------------
# 2. show --all-systems y evaluación de ambos sistemas en runner x86_64
# ---------------------------------------------------------------------------
if nix_cmd "$cmd_timeout" flake show --offline --all-systems --json \
        "path:$combined" > "$tmp/show.json" 2> "$tmp/show.err"; then
    if python3 - "$tmp/show.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
packages = data.get("packages")
if not isinstance(packages, dict):
    raise SystemExit(f"show sin packages: {data!r}")
for system, name in (("x86_64-android", "termux-fixture-x86_64-android"),
                     ("aarch64-android", "termux-fixture-aarch64-android")):
    entry = packages.get(system, {}).get("fixture")
    if not isinstance(entry, dict):
        raise SystemExit(f"show sin packages.{system}.fixture: {list(packages)}")
    if entry.get("type") != "derivation" or entry.get("name") != name:
        raise SystemExit(f"show packages.{system}.fixture inesperado: {entry!r}")
PY
    then
        pass "nix flake show --all-systems despacha x86_64-android y aarch64-android"
    else
        fail "flake show --all-systems sin ambos sistemas/derivaciones"
    fi
else
    fail "nix flake show --all-systems del flake multiarch"
    cat "$tmp/show.err" >&2
fi

x86_name=""
arm_name=""
if x86_name=$(nix_cmd "$cmd_timeout" eval --offline --raw \
        "path:$combined#packages.x86_64-android.fixture.name" 2> "$tmp/eval-x86.err") \
        && arm_name=$(nix_cmd "$cmd_timeout" eval --offline --raw \
        "path:$combined#packages.aarch64-android.fixture.name" 2> "$tmp/eval-arm.err"); then
    if [ "$x86_name" = "termux-fixture-x86_64-android" ] \
            && [ "$arm_name" = "termux-fixture-aarch64-android" ]; then
        pass "nix eval offline despacha cada sistema a su derivación"
    else
        fail "nix eval multiarch nombres inesperados: '$x86_name' / '$arm_name'"
    fi
else
    fail "nix eval multiarch (ambos sistemas)"
    cat "$tmp/eval-x86.err" "$tmp/eval-arm.err" 2>/dev/null >&2 || true
fi

if nix_cmd "$cmd_timeout" flake metadata --json --offline "path:$combined" \
        > "$tmp/meta.json" 2> "$tmp/meta.err"; then
    if python3 - "$tmp/meta.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
for key in ("url", "description", "resolved", "locked", "locks", "path"):
    if key not in data:
        raise SystemExit(f"metadata sin campo {key}")
if not data.get("description", "").strip():
    raise SystemExit("metadata sin description")
locks = data.get("locks")
if not isinstance(locks, dict):
    raise SystemExit("metadata sin locks")
nodes = locks.get("nodes", {})
root_inputs = nodes.get(locks.get("root", "root"), {}).get("inputs", {})
for name in ("x86dep", "armdep"):
    if name not in root_inputs:
        raise SystemExit(f"locks sin input {name}")
PY
    then
        pass "nix flake metadata --json del multiarch (locks/inputs)"
    else
        fail "metadata JSON del multiarch inesperada"
    fi
else
    fail "nix flake metadata --json del flake multiarch"
    cat "$tmp/meta.err" >&2
fi

# Pin por rev/narHash: outPath estable offline; avanzar el repo git del input
# no cambia la evaluación mientras el lock siga apuntando a la rev anterior.
x86_out1=""
arm_out1=""
if x86_out1=$(nix_cmd "$cmd_timeout" eval --offline --raw \
        "path:$combined#packages.x86_64-android.fixture.outPath" 2> "$tmp/out1.err") \
        && arm_out1=$(nix_cmd "$cmd_timeout" eval --offline --raw \
        "path:$combined#packages.aarch64-android.fixture.outPath" 2>> "$tmp/out1.err"); then
    if python3 - "$x86_out1" "$arm_out1" "$store_dir" <<'PY'
import re, sys
x86, arm, store_dir = sys.argv[1], sys.argv[2], sys.argv[3]
for label, value, system in (("x86", x86, "x86_64-android"),
                              ("arm", arm, "aarch64-android")):
    if not re.search(rf"/store/[0-9a-z]{{32}}-termux-fixture-{re.escape(system)}$", value):
        raise SystemExit(f"outPath {label} inesperado: {value!r}")
    if store_dir and not value.startswith(store_dir.rstrip("/") + "/"):
        raise SystemExit(f"outPath {label} fuera del store lógico {store_dir}: {value!r}")
PY
    then
        pass "outPath offline de ambos sistemas es un store path válido"
    else
        fail "outPath offline inesperado: x86='$x86_out1' arm='$arm_out1'"
    fi
else
    fail "nix eval offline de outPath multiarch"
    cat "$tmp/out1.err" >&2
fi

write_arch_flake "$x86_repo" "x86_64-android" "x86-v2" "termux-fixture-x86_64-android"
git -C "$x86_repo" add flake.nix
git -C "$x86_repo" \
    -c user.email=fixture@example.invalid -c user.name=fixture \
    commit -q -m "x86 v2"
x86_out_pin=$(nix_cmd "$cmd_timeout" eval --offline --raw \
    "path:$combined#packages.x86_64-android.fixture.outPath" 2> "$tmp/out-pin.err" || true)
if [ -n "$x86_out_pin" ] && [ "$x86_out_pin" = "$x86_out1" ]; then
    pass "pin por rev/narHash reproduce el mismo outPath tras avanzar el input"
else
    fail "pin por rev/narHash no reprodujo outPath ('$x86_out_pin' vs '$x86_out1')"
    cat "$tmp/out-pin.err" >&2
fi

# Actualizar solo x86dep via nix flake update.
if (cd "$combined" && nix_cmd "$cmd_timeout" flake update --offline x86dep) \
        > "$tmp/update-x86.out" 2> "$tmp/update-x86.err"; then
    pass "nix flake update x86dep en flake multiarch"
else
    fail "nix flake update x86dep"
    cat "$tmp/update-x86.err" >&2
fi
x86_out2=$(nix_cmd "$cmd_timeout" eval --offline --raw \
    "path:$combined#packages.x86_64-android.fixture.outPath" 2> "$tmp/out2.err" || true)
if [ -n "$x86_out2" ] && [ "$x86_out2" != "$x86_out1" ]; then
    pass "outPath de x86_64-android cambia al actualizar su input"
else
    fail "outPath de x86_64-android no cambió tras update ('$x86_out2')"
    cat "$tmp/out2.err" >&2
fi

# Cambiar el tarball arm y actualizar todos los inputs.
write_arch_flake "$arm_src" "aarch64-android" "arm-v2" "termux-fixture-aarch64-android"
tar -czf "$arm_tar" -C "$(dirname "$arm_src")" "$(basename "$arm_src")"
old_arm_nar=""
if [ -f "$combined/flake.lock" ]; then
    old_arm_nar=$(python3 - "$combined/flake.lock" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
print(nodes[nodes[data["root"]]["inputs"]["armdep"]]["locked"]["narHash"])
PY
)
fi
if (cd "$combined" && nix_cmd "$cmd_timeout" flake update --offline) \
        > "$tmp/update-all.out" 2> "$tmp/update-all.err"; then
    pass "nix flake update (todos) del flake multiarch"
else
    fail "nix flake update (todos)"
    cat "$tmp/update-all.err" >&2
fi
if [ -f "$combined/flake.lock" ] && [ -n "$old_arm_nar" ] \
        && python3 - "$combined/flake.lock" "$old_arm_nar" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
nar = nodes[nodes[data["root"]]["inputs"]["armdep"]]["locked"]["narHash"]
if nar == sys.argv[2]:
    raise SystemExit(f"armdep narHash sin cambios: {nar}")
PY
then
    pass "lock de armdep actualiza narHash"
else
    fail "lock de armdep no actualizó narHash"
fi
arm_out2=$(nix_cmd "$cmd_timeout" eval --offline --raw \
    "path:$combined#packages.aarch64-android.fixture.outPath" 2> "$tmp/arm2.err" || true)
if [ -n "$arm_out2" ] && [ "$arm_out2" != "$arm_out1" ]; then
    pass "outPath de aarch64-android cambia al actualizar su input"
else
    fail "outPath de aarch64-android no cambió tras update ('$arm_out2')"
    cat "$tmp/arm2.err" >&2
fi

# ---------------------------------------------------------------------------
# 3. Input github: opcional; red caída = SKIP honesto (no FAIL falso)
# ---------------------------------------------------------------------------
gh_fixture=$tmp/github-fixture
mkdir -p "$gh_fixture"
cat > "$gh_fixture/flake.nix" <<EOF
{
  description = "termux-nix fixture optional github input";
  inputs.remote.url = "$github_repo";
  outputs = { self, remote }: { };
}
EOF
gh_rc=0
if (cd "$gh_fixture" && nix_cmd "$github_timeout" flake lock) \
        > "$tmp/github.out" 2> "$tmp/github.err"; then
    gh_rc=0
else
    gh_rc=$?
fi
if [ "$gh_rc" -eq 0 ]; then
    if [ -f "$gh_fixture/flake.lock" ] \
            && python3 - "$gh_fixture/flake.lock" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
remote = nodes[root["remote"]]["locked"]
if remote.get("type") != "github":
    raise SystemExit(f"remote no es github: {remote!r}")
if not re.fullmatch(r"[0-9a-f]{40}", str(remote.get("rev", ""))):
    raise SystemExit(f"remote sin rev: {remote!r}")
if not str(remote.get("narHash", "")).startswith("sha256-"):
    raise SystemExit(f"remote sin narHash: {remote!r}")
PY
    then
        pass "input github:$github_repo resuelve a lock con rev/narHash"
    else
        fail "lock del input github sin rev/narHash esperados"
    fi
else
    gh_reason=$(head -n 3 "$tmp/github.err" | tr '\n' ' ' | cut -c1-200)
    if [ "$gh_rc" -eq 124 ] || grep -qiE \
            'could not resolve host|failed to connect|connection timed out|network is unreachable|unable to access|tls|ssl|proxy|http error [0-9]{3}|api rate limit exceeded|rate limit|failed to download|connection reset|timed out|no route to host' \
            "$tmp/github.err"; then
        skip "input github ($github_repo) omitido por red/tiempo (rc=$gh_rc): $gh_reason"
    else
        fail "input github falló sin error de red reconocible (rc=$gh_rc): $gh_reason"
        head -n 20 "$tmp/github.err" >&2
    fi
fi

if [ -n "$store_dir" ] && [ -d "$store_dir" ]; then
    deb_count=$(find "$store_dir" -mindepth 1 -maxdepth 1 \
        -name '????????????????????????????????-*' 2>/dev/null \
        | grep -c -- '-termux-.*\.deb$' || true)
    [ "$deb_count" -eq 0 ] \
        && pass "sin .deb en el store del runner" \
        || fail "aparecieron .deb en el store ($deb_count)"
fi

echo "RESULTADO: FAILS=$fails SKIPS=$skips"
[ "$fails" -eq 0 ]
