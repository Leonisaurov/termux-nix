#!/usr/bin/env bash
# Validación de subcomandos de flake de Nix 2.36 (metadata, check, lock,
# update, archive, init/new) sobre el flake del catálogo `termux` y flujos
# fixture. No construye paquetes del catálogo ni descarga .deb.
#
# Uso:
#   flake-commands.sh FLAKE_DIR
#
# Entorno esperado (igual que ci/flake-eval.sh): NIX_STORE_DIR lógico de
# Termux, NIX_CONF_DIR con system = <arch>-android, Nix 2.36 oficial en PATH
# (o NIX_BIN). Requiere python3, git, tar, timeout.
#
# Notas verificadas contra la fuente de Nix 2.36 (src/nix/flake.cc):
#   - `nix flake metadata --json` expone url/description/resolved/locked/path
#     y `locks` (contenido de flake.lock); NO hay un campo top-level
#     `inputs` (la salida humana imprime Inputs).
#   - `nix flake check` soporta --no-build (build=false) y --all-systems; se
#     usa --no-build para evaluar sin reconstruir el catálogo.
#   - `--offline` es flag global de nix (deshabilita sustituciones/red).
#   - `nix flake lock --update-input` es alias deprecado de `nix flake update`
#     (avisa por stderr, sigue funcionando en 2.36).
set -euo pipefail

if [ "$#" -lt 1 ] || [ -z "${1:-}" ]; then
    echo "uso: flake-commands.sh FLAKE_DIR" >&2
    exit 2
fi
flake_dir=$(cd "$1" && pwd)
[ -f "$flake_dir/flake.nix" ] || {
    echo "falta $flake_dir/flake.nix" >&2
    exit 1
}
[ -f "$flake_dir/catalog.json" ] || {
    echo "falta $flake_dir/catalog.json" >&2
    exit 1
}
store_dir=${NIX_STORE_DIR:?falta NIX_STORE_DIR}
nix_bin=${NIX_BIN:-nix}
for tool in "$nix_bin" python3 git tar timeout sha256sum; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "no se encontró '$tool'" >&2
        exit 1
    }
done

cmd_timeout=${FLAKE_CMD_TIMEOUT:-300}
catalog_check_timeout=${FLAKE_CHECK_TIMEOUT:-900}

script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd "$script_dir/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fails=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }
nix_cmd() {
    local secs=$1
    shift
    timeout "$secs" "$nix_bin" "$@"
}

store_listing() {
    find "$store_dir" -mindepth 1 -maxdepth 1 -name '????????????????????????????????-*' \
        -printf '%f\n' 2>/dev/null | sort
}
store_count() { store_listing | wc -l; }
deb_count() {
    store_listing | grep -c -- '-termux-.*\.deb$' || true
}

system=$(python3 - "$flake_dir/catalog.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
system = data["system"]
if not isinstance(system, str) or not system.endswith("-android"):
    raise SystemExit(f"system inesperado en catalog.json: {system!r}")
print(system)
PY
)
echo "flake: $flake_dir (system=$system)"
store_before_all=$(store_count)

# ---------------------------------------------------------------------------
# 1. nix flake metadata --json del catálogo y referencia indirecta `termux`
# ---------------------------------------------------------------------------
if nix_cmd "$cmd_timeout" flake metadata --json --offline "path:$flake_dir" \
        > "$tmp/meta.json" 2> "$tmp/meta.err"; then
    pass "nix flake metadata --json path:flake"
    if python3 - "$tmp/meta.json" "$flake_dir" <<'PY'
import json, sys
from pathlib import Path

data = json.load(open(sys.argv[1]))
flake_dir = str(Path(sys.argv[2]).resolve())
missing = [k for k in ("url", "description", "resolved", "locked", "locks", "path")
           if k not in data]
if missing:
    raise SystemExit(f"faltan campos en metadata --json: {missing}")
if not isinstance(data["url"], str) or not data["url"].startswith("path:"):
    raise SystemExit(f"url inesperada: {data['url']!r}")
if not isinstance(data["description"], str) or not data["description"].strip():
    raise SystemExit("description vacía")
if not isinstance(data["resolved"], dict) or data["resolved"].get("type") != "path":
    raise SystemExit(f"resolved inesperado: {data['resolved']!r}")
resolved_path = data["resolved"].get("path", "")
if not isinstance(resolved_path, str) or str(Path(resolved_path).resolve()) != flake_dir:
    raise SystemExit(f"resolved.path {resolved_path!r} != {flake_dir!r}")
if not isinstance(data["locked"], dict) or data["locked"].get("type") != "path":
    raise SystemExit(f"locked inesperado: {data['locked']!r}")
if not isinstance(data["locks"], dict) or "root" not in data["locks"]:
    # Nix 2.36: metadata --json expone `locks` (flake.lock), no `inputs`.
    raise SystemExit(f"locks inesperado: {type(data.get('locks')).__name__}")
if not isinstance(data["path"], str) or not data["path"].strip():
    raise SystemExit("path vacío")
if "resolvedUrl" in data and not isinstance(data["resolvedUrl"], str):
    raise SystemExit("resolvedUrl no es string")
PY
    then
        pass "metadata JSON: url/description/resolved/locked/locks/path"
    else
        fail "metadata JSON con campos/estructura inesperados"
    fi
else
    fail "nix flake metadata --json path:flake"
    cat "$tmp/meta.err" >&2
fi

registry=$tmp/flake-registry.json
python3 - "$registry" "$flake_dir" <<'PY'
import json, sys
entries = []
for fid in ("termux", "templates"):
    entries.append({
        "from": {"type": "indirect", "id": fid},
        "to": {"type": "path", "path": sys.argv[2]},
    })
json.dump({"version": 2, "flakes": entries},
          open(sys.argv[1], "w"), indent=2)
PY
if nix_cmd "$cmd_timeout" flake metadata --json --offline \
        --option flake-registry "$registry" termux \
        > "$tmp/meta-reg.json" 2> "$tmp/meta-reg.err"; then
    if python3 - "$tmp/meta-reg.json" "$flake_dir" <<'PY'
import json, sys
from pathlib import Path

data = json.load(open(sys.argv[1]))
flake_dir = str(Path(sys.argv[2]).resolve())
original = data.get("original", {})
if original.get("type") != "indirect" or original.get("id") != "termux":
    raise SystemExit(f"original inesperado: {original!r}")
resolved = data.get("resolved", {})
if resolved.get("type") != "path" or str(Path(resolved.get("path", "")).resolve()) != flake_dir:
    raise SystemExit(f"resolved inesperado: {resolved!r}")
if not isinstance(data.get("locks"), dict):
    raise SystemExit("sin locks en metadata de termux")
PY
    then
        pass "nix flake metadata --json termux (registro local)"
    else
        fail "metadata termux sin original/resolved/locks esperados"
    fi
else
    fail "nix flake metadata --json termux"
    cat "$tmp/meta-reg.err" >&2
fi

if nix_cmd "$cmd_timeout" flake metadata --offline \
        --option flake-registry "$registry" termux > "$tmp/meta.txt" 2> "$tmp/meta-txt.err"; then
    if grep -q "Resolved URL:" "$tmp/meta.txt" \
            && grep -q "Locked URL:" "$tmp/meta.txt" \
            && grep -q "Description:" "$tmp/meta.txt" \
            && grep -q "Path:" "$tmp/meta.txt"; then
        pass "nix flake metadata termux (salida humana)"
    else
        fail "metadata termux sin Resolved/Locked/Description/Path"
        head -20 "$tmp/meta.txt" >&2
    fi
else
    fail "nix flake metadata termux (texto)"
    cat "$tmp/meta-txt.err" >&2
fi

# ---------------------------------------------------------------------------
# 2. nix flake check del catálogo con --no-build y flake trivial local
# ---------------------------------------------------------------------------
store_before_check=$(store_count)
# DIAG temporal: comprobar si evaluar el envoltorio materializa sus .drv
python3 - "$flake_dir/catalog.json" "$store_dir" <<'PY' > "$tmp/diag-paths.env"
import json, os, sys
c = json.load(open(sys.argv[1]))["packages"]
for n in ("vim", "libsodium", "bash", "coreutils"):
    if n in c:
        p = c[n]["drvPath"]
        print(f"{n.upper()}_DRV={p}")
        print(f"{n.upper()}_BEFORE={'yes' if os.path.exists(p) else 'no'}")
PY
cat "$tmp/diag-paths.env" >&2
nix_cmd 60 eval --raw --offline "path:$flake_dir#packages.$system.vim.drvPath" \
    > "$tmp/diag-vim.drv" 2> "$tmp/diag-vim.err" || true
{
    . "$tmp/diag-paths.env"
    for v in VIM_DRV LIBSODIUM_DRV BASH_DRV COREUTILS_DRV; do
        p=${!v:-}
        [ -n "$p" ] || continue
        echo "DIAG AFTER $v exists=$([ -e "$p" ] && echo yes || echo no)" >&2
    done
} 2>/dev/null || true
t0=$(date +%s)
if nix_cmd "$catalog_check_timeout" flake check --no-build --offline "path:$flake_dir" \
        > "$tmp/check.out" 2> "$tmp/check.err"; then
    pass "nix flake check --no-build del catálogo"
else
    fail "nix flake check --no-build del catálogo"
    tail -40 "$tmp/check.err" >&2
    # Diagnóstico temporal: ¿los .drv de fachada se materializan al forzar
    # drvPath/outPath o el fallo es de contexto del envoltorio?
    for pkg in vim libsodium bash coreutils; do
        if nix_cmd 60 eval --raw --offline \
                "path:$flake_dir#packages.$system.$pkg.drvPath" \
                > "$tmp/dbg-$pkg.drv" 2> "$tmp/dbg-$pkg.err"; then
            drv=$(cat "$tmp/dbg-$pkg.drv")
            echo "DIAG $pkg drvPath=$drv exists=$([ -e "$drv" ] && echo yes || echo no)" >&2
        else
            echo "DIAG $pkg eval drvPath FAIL: $(tail -n 3 "$tmp/dbg-$pkg.err")" >&2
        fi
        if nix_cmd 60 eval --raw --offline \
                "path:$flake_dir#packages.$system.$pkg.outPath" \
                > "$tmp/dbg-$pkg.out" 2> "$tmp/dbg-$pkg.err"; then
            out=$(cat "$tmp/dbg-$pkg.out")
            echo "DIAG $pkg outPath=$out exists=$([ -e "$out" ] && echo yes || echo no)" >&2
        fi
    done
fi
t1=$(date +%s)
echo "timing: flake-check-catalog $((t1 - t0))s"
store_after_check=$(store_count)
check_delta=$((store_after_check - store_before_check))
echo "flake-check-catalog: store paths +$check_delta (evaluación, --no-build)"
[ "$(deb_count)" -eq 0 ] \
    && pass "flake check catálogo no descarga .deb" \
    || fail "flake check catálogo descargó $(deb_count) .deb"
[ "$check_delta" -lt 20000 ] \
    && pass "flake check catálogo acotado (+$check_delta paths)" \
    || fail "flake check catálogo materializó demasiados paths (+$check_delta)"

trivial=$tmp/trivial
mkdir -p "$trivial"
cat > "$trivial/flake.nix" <<EOF
{
  description = "termux-nix trivial flake check";
  outputs = { self }: {
    checks."$system" = {
      trivial = builtins.derivation {
        name = "termux-nix-trivial-command-check";
        system = "$system";
        builder = "/bin/sh";
        args = [ "-c" "echo ok > \$out" ];
      };
    };
  };
}
EOF
if nix_cmd "$cmd_timeout" flake check --no-build --offline "path:$trivial" \
        > "$tmp/trivial-nb.out" 2> "$tmp/trivial-nb.err"; then
    pass "nix flake check --no-build trivial local"
else
    fail "nix flake check --no-build trivial local"
    cat "$tmp/trivial-nb.err" >&2
fi
trivial_out=""
if trivial_out=$(nix_cmd "$cmd_timeout" flake check --offline --print-out-paths \
        "path:$trivial" 2> "$tmp/trivial-build.err"); then
    trivial_out=$(printf '%s\n' "$trivial_out" | tail -n 1)
    if [ -n "$trivial_out" ] && [ -e "$trivial_out" ] \
            && [ "$(cat "$trivial_out" 2>/dev/null || true)" = "ok" ]; then
        pass "nix flake check trivial construye su check ($trivial_out)"
    else
        fail "nix flake check trivial no produjo salida 'ok'"
        echo "out='$trivial_out'" >&2
    fi
else
    fail "nix flake check trivial (build del check local)"
    cat "$tmp/trivial-build.err" >&2
fi

# ---------------------------------------------------------------------------
# 3. Fixture de proyecto con inputs path:, git+file:// y tarball+file://
# ---------------------------------------------------------------------------
path_dep=$tmp/path-dep
git_dep=$tmp/git-dep
tar_src=$tmp/tar-src
tar_file=$tmp/tarball-dep.tar.gz
proj=$tmp/project
mkdir -p "$path_dep" "$git_dep" "$tar_src" "$proj"

write_dep_flake() { # dir valor descripción
    local dir=$1 value=$2 desc=$3
    cat > "$dir/flake.nix" <<EOF
{
  description = "$desc";
  outputs = { self }: {
    value = "$value";
  };
}
EOF
}

write_dep_flake "$path_dep" "path-v1" "termux-nix fixture path input"
write_dep_flake "$git_dep" "git-v1" "termux-nix fixture git input"
git -C "$git_dep" init -q
git -C "$git_dep" add flake.nix
git -C "$git_dep" \
    -c user.email=fixture@example.invalid -c user.name=fixture \
    commit -q -m "v1"
git_rev_v1=$(git -C "$git_dep" rev-parse HEAD)
write_dep_flake "$tar_src" "tar-v1" "termux-nix fixture tarball input"
tar -czf "$tar_file" -C "$(dirname "$tar_src")" "$(basename "$tar_src")"

cat > "$proj/flake.nix" <<EOF
{
  description = "termux-nix fixture project (lock/update/archive)";
  inputs = {
    pathdep.url = "path:$path_dep";
    gitdep.url = "git+file://$git_dep";
    tarballdep.url = "tarball+file://$tar_file";
  };
  outputs = { self, pathdep, gitdep, tarballdep }: {
    value = "\${pathdep.value}|\${gitdep.value}|\${tarballdep.value}";
    textPath = builtins.toFile "fixture.txt" "\${pathdep.value}|\${gitdep.value}|\${tarballdep.value}";
  };
}
EOF

if (cd "$proj" && nix_cmd "$cmd_timeout" flake lock --offline) \
        > "$tmp/lock1.out" 2> "$tmp/lock1.err"; then
    pass "nix flake lock crea flake.lock (path/git/tarball)"
else
    fail "nix flake lock del fixture"
    cat "$tmp/lock1.err" >&2
fi
if [ -f "$proj/flake.lock" ]; then
    pass "flake.lock creado en el fixture"
else
    fail "no se creó $proj/flake.lock"
fi
lock_valid=0
if [ -f "$proj/flake.lock" ] && python3 - "$proj/flake.lock" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1]))
if "root" not in data or "nodes" not in data or "version" not in data:
    raise SystemExit("flake.lock sin version/root/nodes")
nodes = data["nodes"]
root = nodes[data["root"]]
inputs = root.get("inputs", {})
for name in ("pathdep", "gitdep", "tarballdep"):
    if name not in inputs:
        raise SystemExit(f"falta input {name} en root.inputs: {list(inputs)}")
def locked(name):
    return nodes[inputs[name]]["locked"]
for name in ("pathdep", "gitdep", "tarballdep"):
    lk = locked(name)
    nh = lk.get("narHash", "")
    if not isinstance(nh, str) or not nh.startswith("sha256-"):
        raise SystemExit(f"{name} sin narHash sha256-: {nh!r}")
p = locked("pathdep")
if p.get("type") != "path":
    raise SystemExit(f"pathdep no es type path: {p!r}")
g = locked("gitdep")
if g.get("type") != "git":
    raise SystemExit(f"gitdep no es type git: {g!r}")
if not re.fullmatch(r"[0-9a-f]{40}", str(g.get("rev", ""))):
    raise SystemExit(f"gitdep rev inesperado: {g.get('rev')!r}")
if "file://" not in str(g.get("url", "")):
    raise SystemExit(f"gitdep url inesperada: {g.get('url')!r}")
t = locked("tarballdep")
if t.get("type") != "tarball":
    raise SystemExit(f"tarballdep no es type tarball: {t!r}")
if "file://" not in str(t.get("url", "")):
    raise SystemExit(f"tarballdep url inesperada: {t.get('url')!r}")
PY
then
    lock_valid=1
    pass "lock registra narHash/rev y urls file:// de los tres inputs"
else
    fail "flake.lock sin narHash/rev/urls esperados"
fi

lock_sha1=""
if [ -f "$proj/flake.lock" ]; then
    lock_sha1=$(sha256sum "$proj/flake.lock" | awk '{print $1}')
fi
if (cd "$proj" && nix_cmd "$cmd_timeout" flake lock --offline) \
        > "$tmp/lock2.out" 2> "$tmp/lock2.err"; then
    lock_sha2=""
    if [ -f "$proj/flake.lock" ]; then
        lock_sha2=$(sha256sum "$proj/flake.lock" | awk '{print $1}')
    fi
    if [ -n "$lock_sha1" ] && [ "$lock_sha1" = "$lock_sha2" ]; then
        pass "segundo nix flake lock no cambia flake.lock"
    else
        fail "segundo nix flake lock modificó flake.lock (o no había lock)"
    fi
else
    fail "segundo nix flake lock"
    cat "$tmp/lock2.err" >&2
fi

eval_value=""
eval_text=""
if eval_value=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#value" 2> "$tmp/eval1.err"); then
    if [ "$eval_value" = "path-v1|git-v1|tar-v1" ]; then
        pass "nix eval offline del fixture devuelve valores v1"
    else
        fail "nix eval offline devolvió '$eval_value'"
    fi
else
    fail "nix eval offline del fixture"
    cat "$tmp/eval1.err" >&2
fi
if eval_text=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#textPath" 2> "$tmp/eval-text.err"); then
    if [ -n "$eval_text" ]; then
        case "$eval_text" in
            "$store_dir"/*) pass "textPath evaluado offline apunta al store ($eval_text)" ;;
            *) fail "textPath fuera del store lógico: '$eval_text'" ;;
        esac
    else
        fail "textPath vacío"
    fi
else
    fail "nix eval offline de textPath"
    cat "$tmp/eval-text.err" >&2
fi
after_eval_sha=""
if [ -f "$proj/flake.lock" ]; then
    after_eval_sha=$(sha256sum "$proj/flake.lock" | awk '{print $1}')
fi
if [ -n "$lock_sha1" ] && [ "$after_eval_sha" = "$lock_sha1" ]; then
    pass "eval offline no modifica flake.lock"
else
    fail "eval offline modificó flake.lock (o no había lock)"
fi

# Pin por rev/narHash: avanzar el repo git del input no cambia la evaluación
# con el lock existente (git+file local, sin red por --offline).
write_dep_flake "$git_dep" "git-v2" "termux-nix fixture git input v2"
git -C "$git_dep" add flake.nix
git -C "$git_dep" \
    -c user.email=fixture@example.invalid -c user.name=fixture \
    commit -q -m "v2"
git_rev_v2=$(git -C "$git_dep" rev-parse HEAD)
if eval_value=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#value" 2> "$tmp/eval-pin.err"); then
    if [ "$eval_value" = "path-v1|git-v1|tar-v1" ]; then
        pass "pin por rev/narHash reproduce evaluación offline tras avanzar input"
    else
        fail "pin no reproducible: '$eval_value' (esperado v1)"
    fi
else
    fail "nix eval offline con lock pinneado"
    cat "$tmp/eval-pin.err" >&2
fi

# nix flake update de un input concreto (gitdep).
if (cd "$proj" && nix_cmd "$cmd_timeout" flake update --offline gitdep) \
        > "$tmp/update-git.out" 2> "$tmp/update-git.err"; then
    pass "nix flake update gitdep"
else
    fail "nix flake update gitdep"
    cat "$tmp/update-git.err" >&2
fi
if [ -f "$proj/flake.lock" ] && python3 - "$proj/flake.lock" "$git_rev_v1" "$git_rev_v2" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
rev = nodes[root["gitdep"]]["locked"]["rev"]
if rev == sys.argv[2]:
    raise SystemExit(f"gitdep sigue en rev v1 {rev}")
if rev != sys.argv[3]:
    raise SystemExit(f"gitdep rev {rev} != v2 {sys.argv[3]}")
PY
then
    pass "lock de gitdep actualizado a la rev nueva"
else
    fail "lock de gitdep no registró la rev nueva"
fi
if eval_value=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#value" 2> "$tmp/eval2.err"); then
    if [ "$eval_value" = "path-v1|git-v2|tar-v1" ]; then
        pass "evaluación refleja git-v2 tras update"
    else
        fail "evaluación tras update git inesperada: '$eval_value'"
    fi
else
    fail "nix eval offline tras update git"
    cat "$tmp/eval2.err" >&2
fi

# Cambiar input path y actualizar con el alias deprecado --update-input.
write_dep_flake "$path_dep" "path-v2" "termux-nix fixture path input v2"
old_path_nar=""
if [ -f "$proj/flake.lock" ]; then
    old_path_nar=$(python3 - "$proj/flake.lock" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
print(nodes[nodes[data["root"]]["inputs"]["pathdep"]]["locked"]["narHash"])
PY
)
fi
if (cd "$proj" && nix_cmd "$cmd_timeout" flake lock --offline --update-input pathdep) \
        > "$tmp/update-path.out" 2> "$tmp/update-path.err"; then
    pass "nix flake lock --update-input pathdep (alias 2.36)"
else
    fail "nix flake lock --update-input pathdep"
    cat "$tmp/update-path.err" >&2
fi
if [ -f "$proj/flake.lock" ] && [ -n "$old_path_nar" ] \
        && python3 - "$proj/flake.lock" "$old_path_nar" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
nar = nodes[nodes[data["root"]]["inputs"]["pathdep"]]["locked"]["narHash"]
if nar == sys.argv[2]:
    raise SystemExit(f"pathdep narHash sin cambios: {nar}")
PY
then
    pass "lock de pathdep actualiza narHash"
else
    fail "lock de pathdep no actualizó narHash"
fi
if eval_value=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#value" 2> "$tmp/eval3.err"); then
    if [ "$eval_value" = "path-v2|git-v2|tar-v1" ]; then
        pass "evaluación refleja path-v2 tras --update-input"
    else
        fail "evaluación tras update path inesperada: '$eval_value'"
    fi
else
    fail "nix eval offline tras update path"
    cat "$tmp/eval3.err" >&2
fi

# Cambiar input tarball y actualizar todos con nix flake update.
old_tar_nar=""
if [ -f "$proj/flake.lock" ]; then
    old_tar_nar=$(python3 - "$proj/flake.lock" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
print(nodes[nodes[data["root"]]["inputs"]["tarballdep"]]["locked"]["narHash"])
PY
)
fi
write_dep_flake "$tar_src" "tar-v2" "termux-nix fixture tarball input v2"
tar -czf "$tar_file" -C "$(dirname "$tar_src")" "$(basename "$tar_src")"
if (cd "$proj" && nix_cmd "$cmd_timeout" flake update --offline) \
        > "$tmp/update-all.out" 2> "$tmp/update-all.err"; then
    pass "nix flake update (todos los inputs)"
else
    fail "nix flake update (todos)"
    cat "$tmp/update-all.err" >&2
fi
if [ -f "$proj/flake.lock" ] && [ -n "$old_tar_nar" ] \
        && python3 - "$proj/flake.lock" "$old_tar_nar" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
nar = nodes[nodes[data["root"]]["inputs"]["tarballdep"]]["locked"]["narHash"]
if nar == sys.argv[2]:
    raise SystemExit(f"tarballdep narHash sin cambios: {nar}")
PY
then
    pass "lock de tarballdep actualiza narHash"
else
    fail "lock de tarballdep no actualizó narHash"
fi
eval_text2=""
if eval_value=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#value" 2> "$tmp/eval4.err") \
        && eval_text2=$(cd "$proj" && nix_cmd "$cmd_timeout" eval --offline --raw "path:$proj#textPath" 2>> "$tmp/eval4.err"); then
    if [ "$eval_value" = "path-v2|git-v2|tar-v2" ]; then
        pass "evaluación refleja v2 de los tres inputs"
    else
        fail "evaluación final inesperada: '$eval_value'"
    fi
    if [ -n "$eval_text" ] && [ -n "$eval_text2" ] \
            && [ "$eval_text2" != "$eval_text" ]; then
        pass "textPath cambia al cambiar el contenido pinneado"
    else
        fail "textPath no cambió tras actualizar inputs ('$eval_text2')"
    fi
else
    fail "nix eval offline final del fixture"
    cat "$tmp/eval4.err" >&2
fi

# Metadata JSON del fixture con flake.lock: valida locks/narHash/rev reales.
if nix_cmd "$cmd_timeout" flake metadata --json --offline "path:$proj" \
        > "$tmp/meta-proj.json" 2> "$tmp/meta-proj.err"; then
    if python3 - "$tmp/meta-proj.json" "$git_rev_v2" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1]))
for key in ("url", "description", "resolved", "locked", "locks", "path"):
    if key not in data:
        raise SystemExit(f"metadata fixture sin campo {key}")
if not str(data.get("description", "")).strip():
    raise SystemExit("metadata fixture sin description")
locks = data.get("locks")
if not isinstance(locks, dict) or "nodes" not in locks or "root" not in locks:
    raise SystemExit(f"metadata fixture sin locks root/nodes: {locks!r}")
nodes = locks["nodes"]
root_inputs = nodes[locks["root"]].get("inputs", {})
for name in ("pathdep", "gitdep", "tarballdep"):
    if name not in root_inputs:
        raise SystemExit(f"locks del fixture sin input {name}")
    locked = nodes[root_inputs[name]].get("locked", {})
    if not str(locked.get("narHash", "")).startswith("sha256-"):
        raise SystemExit(f"locks del fixture: {name} sin narHash")
git_locked = nodes[root_inputs["gitdep"]].get("locked", {})
if git_locked.get("rev") != sys.argv[2]:
    raise SystemExit(
        f"locks gitdep rev {git_locked.get('rev')!r} != {sys.argv[2]!r}")
if not re.fullmatch(r"[0-9a-f]{40}", str(git_locked.get("rev", ""))):
    raise SystemExit(f"locks gitdep rev inesperado: {git_locked!r}")
PY
    then
        pass "nix flake metadata --json del fixture con lock (locks/narHash/rev)"
    else
        fail "metadata JSON del fixture sin locks/narHash/rev esperados"
    fi
else
    fail "nix flake metadata --json del fixture con flake.lock"
    cat "$tmp/meta-proj.err" >&2
fi

# ---------------------------------------------------------------------------
# 4. nix flake archive (fixture y catálogo) con --to file://
# ---------------------------------------------------------------------------
store_before_archive=$(store_count)
archive_store=$tmp/archive-store
mkdir -p "$archive_store"
if nix_cmd "$cmd_timeout" flake archive --offline --json --to "file://$archive_store" \
        "path:$proj" > "$tmp/archive.json" 2> "$tmp/archive.err"; then
    if python3 - "$tmp/archive.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not isinstance(data.get("path"), str) or not data["path"].strip():
    raise SystemExit("archive sin path raíz")
inputs = data.get("inputs")
if not isinstance(inputs, dict):
    raise SystemExit("archive sin inputs")
for name in ("pathdep", "gitdep", "tarballdep"):
    entry = inputs.get(name)
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise SystemExit(f"archive sin path para {name}: {entry!r}")
PY
    then
        pass "nix flake archive --json del fixture incluye raíz e inputs"
    else
        fail "archive JSON del fixture sin paths esperados"
    fi
    if find "$archive_store" -name '*.narinfo' -print -quit | grep -q .; then
        pass "archive --to file:// copió narinfos al store destino"
    else
        fail "archive --to file:// no dejó narinfos en $archive_store"
    fi
else
    fail "nix flake archive del fixture"
    cat "$tmp/archive.err" >&2
fi
archive_delta=$(( $(store_count) - store_before_archive ))
echo "archive-fixture: store paths +$archive_delta"
[ "$archive_delta" -lt 20 ] \
    && pass "archive fixture acotado (+$archive_delta paths)" \
    || fail "archive fixture añadió demasiados paths (+$archive_delta)"
[ "$(deb_count)" -eq 0 ] \
    && pass "archive fixture sin .deb" || fail "archive fixture descargó .deb"

store_before_cat_archive=$(store_count)
cat_archive=$tmp/catalog-archive
mkdir -p "$cat_archive"
if nix_cmd "$cmd_timeout" flake archive --offline --json --to "file://$cat_archive" \
        "path:$flake_dir" > "$tmp/cat-archive.json" 2> "$tmp/cat-archive.err"; then
    if python3 - "$tmp/cat-archive.json" "$store_dir" "$flake_dir" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1]))
path = data.get("path")
if not isinstance(path, str) or not path.strip():
    raise SystemExit("archive catálogo sin path")
if not path.startswith(sys.argv[2].rstrip("/") + "/"):
    raise SystemExit(f"path de archive fuera del store lógico: {path!r}")
inputs = data.get("inputs")
if not isinstance(inputs, dict):
    raise SystemExit("archive catálogo sin inputs")
if not os.path.exists(os.path.join(sys.argv[3], "flake.lock")) and inputs:
    raise SystemExit(f"flake sin flake.lock pero archive reporta inputs: {inputs!r}")
PY
    then
        pass "nix flake archive del catálogo (solo fuente del flake)"
    else
        fail "archive JSON del catálogo inesperado"
    fi
    cat_archive_delta=$(( $(store_count) - store_before_cat_archive ))
    echo "archive-catalogo: store paths +$cat_archive_delta"
    [ "$cat_archive_delta" -lt 20 ] \
        && pass "archive catálogo acotado (+$cat_archive_delta paths)" \
        || fail "archive catálogo añadió demasiados paths (+$cat_archive_delta)"
    [ "$(deb_count)" -eq 0 ] \
        && pass "archive catálogo sin .deb" \
        || fail "archive catálogo descargó .deb"
else
    fail "nix flake archive del catálogo"
    cat "$tmp/cat-archive.err" >&2
fi

# ---------------------------------------------------------------------------
# 5. nix flake init / new con la plantilla publicada templates/default
# ---------------------------------------------------------------------------
template_src=$flake_dir/templates/default
if [ -f "$template_src/flake.nix" ]; then
    pass "plantilla disponible en templates/default"
else
    fail "falta $flake_dir/templates/default/flake.nix"
fi
if [ -d "$template_src" ] && python3 - "$template_src" "$repo_root" <<'PY'
import re, sys
from pathlib import Path

d = Path(sys.argv[1])
repo_root = sys.argv[2]
files = sorted(p for p in d.rglob("*") if p.is_file())
if not files:
    raise SystemExit("plantilla vacía")
flake = d / "flake.nix"
if not flake.is_file():
    raise SystemExit("plantilla sin flake.nix")
text = flake.read_text(errors="replace")
if "termux" not in text:
    raise SystemExit("plantilla sin input/referencia termux")
if "android" not in text.lower():
    raise SystemExit("plantilla sin system Android")
if 'inputs.termux.url = "flake:termux";' not in text:
    raise SystemExit("plantilla debe usar el registro local flake:termux")
if 'inputs.nixpkgs.follows = "termux";' not in text:
    raise SystemExit("plantilla sin inputs.nixpkgs.follows = termux")
if "/data/data/com.termux/files/usr/nix/etc/termux-flake" in text:
    raise SystemExit("plantilla con ruta absoluta obsoleta del flake local")
if "inputs.nixpkgs.url" in text:
    raise SystemExit("plantilla no debe fijar nixpkgs.url")
patterns = [
    ("glibc", re.compile(r"glibc", re.I)),
    ("ruta host", re.compile(r"/(?:home|root|tmp|Users|workspace|runner)(?:/|\b)")),
    ("tmp de shell", re.compile(r"\$\{?(?:tmp|TMPDIR|RUNNER_TEMP)\}?")),
    (".deb", re.compile(r"\.deb\b")),
    ("repo host", re.compile(re.escape(repo_root))) if repo_root else None,
]
problems = []
for p in files:
    body = p.read_text(errors="replace")
    for label, pat in patterns:
        if pat and pat.search(body):
            problems.append(f"{p.relative_to(d)}: {label}")
if problems:
    raise SystemExit("; ".join(problems))
PY
then
    pass "plantilla sin rutas del host, glibc ni .deb"
else
    fail "plantilla con rutas del host/glibc/.deb o estructura inesperada"
fi

init_dir=$tmp/init-proj
mkdir -p "$init_dir"
if (cd "$init_dir" && nix_cmd "$cmd_timeout" flake init --offline \
        -t "path:$flake_dir#default") > "$tmp/init.out" 2> "$tmp/init.err"; then
    pass "nix flake init -t path:flake#default"
else
    fail "nix flake init"
    cat "$tmp/init.err" >&2
fi
if [ -f "$init_dir/flake.nix" ] && [ -f "$template_src/flake.nix" ] \
        && cmp -s "$template_src/flake.nix" "$init_dir/flake.nix"; then
    pass "flake init copia la plantilla sin modificarla"
else
    fail "flake init no copió flake.nix idéntico a la plantilla"
fi

new_dir=$tmp/new-proj
if nix_cmd "$cmd_timeout" flake new --offline -t "path:$flake_dir#default" "$new_dir" \
        > "$tmp/new.out" 2> "$tmp/new.err"; then
    pass "nix flake new -t path:flake#default DIR"
else
    fail "nix flake new"
    cat "$tmp/new.err" >&2
fi
if [ -f "$new_dir/flake.nix" ] && [ -f "$template_src/flake.nix" ] \
        && cmp -s "$template_src/flake.nix" "$new_dir/flake.nix"; then
    pass "flake new copia la plantilla sin modificarla"
else
    fail "flake new no copió flake.nix idéntico a la plantilla"
fi
if python3 - "$template_src" "$init_dir" "$new_dir" <<'PY'
import sys
from pathlib import Path

tpl, init_dir, new_dir = (Path(p) for p in sys.argv[1:4])
files = sorted(p for p in tpl.rglob("*") if p.is_file())
if not files:
    raise SystemExit("plantilla sin ficheros")
for dest_label, dest in (("init", init_dir), ("new", new_dir)):
    for src in files:
        rel = src.relative_to(tpl)
        target = dest / rel
        if not target.is_file():
            raise SystemExit(f"{dest_label}: falta {rel}")
        if target.read_bytes() != src.read_bytes():
            raise SystemExit(f"{dest_label}: {rel} difiere de la plantilla")
PY
then
    pass "flake init/new copian todos los ficheros de la plantilla byte a byte"
else
    fail "flake init/new no copiaron todos los ficheros de la plantilla"
fi

# La plantilla publicada usa el input termux con ruta de dispositivo y consume
# termuxpkgs desde lib.termuxpkgs del propio flake; en CI se fija el input con
# --override-input (sin editar la plantilla publicada).
tmpl_pkgs=""
if tmpl_pkgs=$(nix_cmd "$cmd_timeout" eval --offline --json \
        --apply 'builtins.attrNames' \
        --override-input termux "path:$flake_dir" \
        "path:$new_dir#packages.$system" 2> "$tmp/tmpl-eval.err"); then
    if python3 - "$tmpl_pkgs" <<'PY'
import json, sys
names = json.loads(sys.argv[1])
if not isinstance(names, list) or not names:
    raise SystemExit(f"packages del proyecto de plantilla vacío: {names!r}")
PY
    then
        pass "nix eval offline de la plantilla con inputs locales (override-input)"
    else
        fail "proyecto de plantilla sin paquetes evaluables"
    fi
else
    fail "nix eval offline del proyecto creado por la plantilla"
    cat "$tmp/tmpl-eval.err" >&2
fi
if nix_cmd "$cmd_timeout" flake show --offline --no-write-lock-file --all-systems \
        --override-input termux "path:$flake_dir" \
        "path:$new_dir" > "$tmp/tmpl-show.out" 2> "$tmp/tmpl-show.err"; then
    if grep -q "catalog-hello\|hello" "$tmp/tmpl-show.out"; then
        pass "nix flake show offline del proyecto de plantilla"
    else
        fail "flake show de la plantilla no lista hello"
        head -30 "$tmp/tmpl-show.out" >&2
    fi
else
    fail "nix flake show offline de la plantilla"
    cat "$tmp/tmpl-show.err" >&2
fi
if [ ! -e "$new_dir/flake.lock" ] && [ ! -e "$init_dir/flake.lock" ]; then
    pass "override-input no escribe flake.lock en proyectos de plantilla"
else
    fail "apareció flake.lock en proyecto de plantilla"
fi

# 5b. Registro local: nix flake init (default), termux#cxx, nix flake new
# con el registro que instala Termux Nix (termux y templates).
reg_init=$tmp/reg-act
mkdir -p "$reg_init"
if (cd "$reg_init" && nix_cmd "$cmd_timeout" flake init --offline \
        --option flake-registry "$registry") > "$tmp/reg-init.out" 2> "$tmp/reg-init.err"; then
    if [ -f "$reg_init/flake.nix" ] \
            && cmp -s "$template_src/flake.nix" "$reg_init/flake.nix"; then
        pass "nix flake init (default via registro templates) copia templates/default"
    else
        fail "nix flake init default no copió la plantilla esperada"
    fi
else
    fail "nix flake init default via registro"
    cat "$tmp/reg-init.err" >&2
fi
reg_cxx=$tmp/reg-cxx
if (cd "$tmp" && nix_cmd "$cmd_timeout" flake new --offline \
        --option flake-registry "$registry" -t termux#cxx "$reg_cxx") \
        > "$tmp/reg-new.out" 2> "$tmp/reg-new.err"; then
    if [ -f "$reg_cxx/flake.nix" ] \
            && cmp -s "$flake_dir/templates/cxx/flake.nix" "$reg_cxx/flake.nix"; then
        pass "nix flake new DIR -t termux#cxx (registro local)"
    else
        fail "nix flake new -t termux#cxx no copió la plantilla"
    fi
else
    fail "nix flake new -t termux#cxx via registro"
    cat "$tmp/reg-new.err" >&2
fi
reg_init_cxx=$tmp/reg-init-cxx
mkdir -p "$reg_init_cxx"
if (cd "$reg_init_cxx" && nix_cmd "$cmd_timeout" flake init --offline \
        --option flake-registry "$registry" -t termux#cxx) \
        > "$tmp/reg-icxx.out" 2> "$tmp/reg-icxx.err"; then
    if [ -f "$reg_init_cxx/flake.nix" ] \
            && cmp -s "$flake_dir/templates/cxx/flake.nix" "$reg_init_cxx/flake.nix"; then
        pass "nix flake init -t termux#cxx (registro local)"
    else
        fail "nix flake init -t termux#cxx no copió la plantilla"
    fi
else
    fail "nix flake init -t termux#cxx via registro"
    cat "$tmp/reg-icxx.err" >&2
fi
# Lock local con el registro: original indirect + locked path del registro.
reg_lock=$tmp/reg-lock-proj
cp -a "$reg_init" "$reg_lock"
if (cd "$reg_lock" && nix_cmd "$cmd_timeout" flake lock --offline \
        --option flake-registry "$registry") > "$tmp/reg-lock.out" 2> "$tmp/reg-lock.err"; then
    if python3 - "$reg_lock/flake.lock" "$flake_dir" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
node = nodes[root["termux"]]
if node.get("original", {}).get("type") != "indirect" \
        or node.get("original", {}).get("id") != "termux":
    raise SystemExit(f"original inesperado: {node.get('original')!r}")
np = root.get("nixpkgs")
if isinstance(np, list):
    if "termux" not in np:
        raise SystemExit(f"nixpkgs follows inesperado: {np!r}")
elif not isinstance(np, str):
    raise SystemExit(f"nixpkgs sin follows al flake termux: {np!r}")
if node.get("locked", {}).get("type") != "path":
    raise SystemExit("termux locked no es path")
if not str(node.get("locked", {}).get("path", "")).endswith(
        sys.argv[2].rstrip("/")):
    raise SystemExit(f"locked.path inesperado: {node.get('locked')!r}")
PY
    then
        pass "flake.lock local: original indirect termux y sigue el registro"
    else
        fail "flake.lock local con estructura inesperada"
    fi
else
    fail "nix flake lock local via registro"
    cat "$tmp/reg-lock.err" >&2
fi
# Lock portable con snapshot remoto inmutable: --override-input sin editar
# la plantilla; el lock resultante no contiene rutas del dispositivo.
flake_tar=$tmp/flake-snapshot.tar.gz
tar -czf "$flake_tar" -C "$flake_dir" .
rem_lock=$tmp/reg-remote-lock
cp -a "$reg_init" "$rem_lock"
if (cd "$rem_lock" && nix_cmd "$cmd_timeout" flake lock --offline \
        --option flake-registry "$registry" \
        --override-input termux "tarball+file://$flake_tar") \
        > "$tmp/rem-lock.out" 2> "$tmp/rem-lock.err"; then
    if python3 - "$rem_lock/flake.lock" "$rem_lock/flake.nix" "$template_src/flake.nix" <<'PY'
import json, sys
raw = open(sys.argv[1]).read()
data = json.loads(raw)
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
node = nodes[root["termux"]]
if node.get("original", {}).get("type") != "indirect" \
        or node.get("original", {}).get("id") != "termux":
    raise SystemExit(f"original inesperado: {node.get('original')!r}")
locked = node.get("locked", {})
if locked.get("type") != "tarball" or "file://" not in str(locked.get("url")):
    raise SystemExit(f"locked remoto inesperado: {locked!r}")
if not str(locked.get("narHash", "")).startswith("sha256-"):
    raise SystemExit("locked remoto sin narHash")
if "/nix/etc/termux-flake" in raw or "/data/data/" in raw:
    raise SystemExit("flake.lock remoto contiene ruta local del dispositivo")
if open(sys.argv[2], "rb").read() != open(sys.argv[3], "rb").read():
    raise SystemExit("la plantilla fue editada durante el lock remoto")
PY
    then
        pass "flake.lock remoto inmutable portable sin editar la plantilla"
    else
        fail "flake.lock remoto con ruta local o plantilla editada"
    fi
else
    fail "nix flake lock remoto con --override-input"
    cat "$tmp/rem-lock.err" >&2
fi

# 5c. bashInteractive compatible en el flake (nix develop sin nixpkgs global).
if bash_name=$(nix_cmd "$cmd_timeout" eval --offline --raw \
        "path:$flake_dir#legacyPackages.$system.bashInteractive.name" \
        2> "$tmp/bashint.err"); then
    if printf '%s' "$bash_name" | grep -q 'bash'; then
        pass "legacyPackages.$system.bashInteractive expone bash del catálogo ($bash_name)"
    else
        fail "bashInteractive con nombre inesperado: $bash_name"
    fi
else
    fail "nix eval bashInteractive"
    cat "$tmp/bashint.err" >&2
fi
# Un input nixpkgs explícito del proyecto no se pisa con termux.
explicit=$tmp/explicit-nixpkgs
mkdir -p "$explicit"
cat > "$explicit/flake.nix" <<EOF
{
  description = "fixture nixpkgs explicito";
  inputs = {
    termux.url = "path:$flake_dir";
    nixpkgs.url = "path:$path_dep";
  };
  outputs = { self, termux, nixpkgs }: {
    value = nixpkgs.value;
  };
}
EOF
if (cd "$explicit" && nix_cmd "$cmd_timeout" flake lock --offline \
        --option flake-registry "$registry") > "$tmp/explicit.out" 2> "$tmp/explicit.err"; then
    if python3 - "$explicit/flake.lock" "$path_dep" "$flake_dir" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
t = nodes[root["termux"]]["locked"]
n = nodes[root["nixpkgs"]]["locked"]
if t.get("path", "").rstrip("/") != sys.argv[3].rstrip("/"):
    raise SystemExit(f"termux inesperado: {t!r}")
if n.get("path", "").rstrip("/") != sys.argv[2].rstrip("/"):
    raise SystemExit(f"nixpkgs explicito fue sustituido: {n!r}")
PY
    then
        pass "input nixpkgs explicito se respeta (no se confunde con termux)"
    else
        fail "input nixpkgs explicito alterado"
    fi
else
    fail "fixture de nixpkgs explicito"
    cat "$tmp/explicit.err" >&2
fi

# ---------------------------------------------------------------------------
# 6. Flake del catálogo sin inputs: nix flake update no falla (Nix 2.36)
# ---------------------------------------------------------------------------
if [ ! -e "$flake_dir/flake.lock" ]; then
    noinputs=$tmp/catalog-noinputs
    mkdir -p "$noinputs"
    cp "$flake_dir/flake.nix" "$noinputs/flake.nix"
    if (cd "$noinputs" && nix_cmd "$cmd_timeout" flake update --offline) \
            > "$tmp/noinputs.out" 2> "$tmp/noinputs.err"; then
        pass "nix flake update sobre flake sin inputs (copia del catálogo)"
        if [ -f "$noinputs/flake.lock" ]; then
            if python3 - "$noinputs/flake.lock" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
node = data["nodes"][data["root"]]
if node.get("inputs"):
    raise SystemExit(f"lock sin inputs esperado: {node!r}")
PY
            then
                pass "flake.lock sin inputs de nix flake update consistente"
            else
                fail "flake.lock de flake sin inputs inesperado"
            fi
        else
            pass "nix flake update sin inputs no crea flake.lock (Nix 2.36)"
        fi
    else
        fail "nix flake update sobre flake sin inputs"
        cat "$tmp/noinputs.err" >&2
    fi
else
    echo "nota: el flake del catálogo trae flake.lock; se omite la prueba de flake sin inputs"
fi

store_after_all=$(store_count)
echo "store paths catálogo: +$((store_after_all - store_before_all)) en total"
[ "$(deb_count)" -eq 0 ] \
    && pass "sin .deb en el store en todo el recorrido" \
    || fail "aparecieron $(deb_count) .deb en el store"

echo "RESULTADO: FAILS=$fails"
[ "$fails" -eq 0 ]
