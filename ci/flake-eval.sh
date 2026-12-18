#!/usr/bin/env bash
# Validación funcional del flake del catálogo con el Nix oficial de CI.
#
# Comprueba que:
#   - nix flake show y nix search no descargan .deb ni materializan el catálogo;
#   - el registro local `termux` resuelve el flake;
#   - nix build termux#hello realiza la MISMA salida que la cache firmada
#     (require-sigs) sin construir ni descargar el .deb;
#   - nix profile add funciona con el flake y registra el store path publicado.
#
# Entorno esperado: NIX_STORE_DIR lógico de Termux, NIX_CONF_DIR con
# substituter/trusted-public-keys/require-sigs, system = <arch>-android.
set -euo pipefail

flake_dir=${1:?uso: flake-eval.sh FLAKE_DIR}
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd "$script_dir/.." && pwd)
catalog_json=$flake_dir/catalog.json
[ -f "$flake_dir/flake.nix" ] || { echo "falta $flake_dir/flake.nix" >&2; exit 1; }
[ -f "$catalog_json" ] || { echo "falta $catalog_json" >&2; exit 1; }
store_dir=${NIX_STORE_DIR:?falta NIX_STORE_DIR}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fails=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }
expect() { # descripción comando...
    local desc=$1; shift
    if "$@"; then pass "$desc"; else fail "$desc"; fi
}

store_listing() {
    find "$store_dir" -mindepth 1 -maxdepth 1 -name '????????????????????????????????-*' \
        -printf '%f\n' 2>/dev/null | sort
}
deb_count() {
    store_listing | grep -c -- '-termux-.*\.deb$' || true
}

system=$(python3 - "$catalog_json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["system"])
PY
)
echo "flake: $flake_dir (system=$system)"
store_before=$(store_listing | wc -l)

# 1. nix flake show: no debe forzar drvPath ni bajar .deb.
t0=$(date +%s)
if nix flake show --all-systems "path:$flake_dir" > "$tmp/show.out" 2> "$tmp/show.err"; then
    pass "nix flake show"
else
    fail "nix flake show"
    cat "$tmp/show.err" >&2
fi
t1=$(date +%s)
echo "timing: flake-show $((t1 - t0))s"
grep -q "package 'termux-hello-" "$tmp/show.out" \
    && pass "flake show lista hello" || { fail "flake show no lista hello"; head -20 "$tmp/show.out" >&2; }

# 2. nix search con registro local `termux`: sin descargas masivas.
registry=$tmp/flake-registry.json
python3 - "$registry" "$flake_dir" <<'PY'
import json, sys
json.dump({
    "version": 2,
    "flakes": [
        {"from": {"type": "indirect", "id": fid},
         "to": {"type": "path", "path": sys.argv[2]}}
        for fid in ("termux", "templates")
    ],
}, open(sys.argv[1], "w"), indent=2)
PY
t0=$(date +%s)
if nix search --json --option flake-registry "$registry" termux "hello" \
        > "$tmp/search.json" 2> "$tmp/search.err"; then
    pass "nix search termux hello"
else
    fail "nix search termux hello"
    cat "$tmp/search.err" >&2
fi
t1=$(date +%s)
echo "timing: nix-search $((t1 - t0))s"
if python3 - "$tmp/search.json" "$system" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
matches = [k for k in data if k.endswith(".hello")]
if not matches:
    raise SystemExit(f"sin hello en {list(data)[:5]}")
entry = data[matches[0]]
if not entry.get("description"):
    raise SystemExit("description vacía")
PY
then
    pass "search devuelve hello con descripción"
else
    fail "search sin hello/description"
fi
store_after_search=$(store_listing | wc -l)
deb_after_search=$(deb_count)
[ "$deb_after_search" -eq 0 ] \
    && pass "search no descarga .deb" || fail "search descargó $deb_after_search .deb"
[ $((store_after_search - store_before)) -lt 20 ] \
    && pass "search no materializa el catálogo (+$((store_after_search - store_before)) paths)" \
    || fail "search materializó demasiados paths (+$((store_after_search - store_before)))"

# 3. nix eval de metadatos (el texto depende del índice APT vigente).
expected_desc=$(python3 - "$catalog_json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
print(data["packages"]["hello"]["meta"]["description"])
PY
)
eval_out=$(nix eval --raw "path:$flake_dir#packages.$system.hello.meta.description" 2>"$tmp/eval.err") \
    && [ -n "$eval_out" ] && [ "$eval_out" = "$expected_desc" ] \
    && pass "nix eval meta.description hello" \
    || { fail "nix eval meta.description hello (got '$eval_out', expected '$expected_desc')"; cat "$tmp/eval.err" >&2; }

# 4. nix build del paquete canario desde la cache firmada (mismo store path).
expected_hello=$(python3 - "$catalog_json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
print(data["packages"]["hello"]["outPath"])
PY
)
t0=$(date +%s)
if out=$(nix build --no-link --print-out-paths \
        --option flake-registry "$registry" termux#hello 2> "$tmp/build.err"); then
    pass "nix build termux#hello"
else
    fail "nix build termux#hello"
    cat "$tmp/build.err" >&2
    out=""
fi
t1=$(date +%s)
echo "timing: nix-build-hello $((t1 - t0))s"
if [ "$out" = "$expected_hello" ]; then
    pass "build reutiliza el store path publicado ($out)"
else
    fail "build devolvió '$out' (esperado $expected_hello)"
fi
[ -x "$expected_hello/bin/hello" ] \
    && pass "hello materializado en el store" || fail "hello ausente en el store"
[ "$(deb_count)" -eq 0 ] \
    && pass "build no descarga el .deb" || fail "build descargó el .deb"
store_after_build=$(store_listing | wc -l)
[ $((store_after_build - store_after_search)) -lt 20 ] \
    && pass "build solo añade el cierre del paquete (+$((store_after_build - store_after_search)))" \
    || fail "build añadió demasiados paths (+$((store_after_build - store_after_search)))"

# 5. nix profile add sobre un perfil temporal limpio.
profile=$tmp/profile
if nix profile add --profile "$profile" --option flake-registry "$registry" \
        termux#hello > "$tmp/profile.out" 2> "$tmp/profile.err"; then
    pass "nix profile add termux#hello"
else
    fail "nix profile add termux#hello"
    cat "$tmp/profile.err" >&2
fi
if nix profile list --profile "$profile" --json > "$tmp/profile.json" 2>/dev/null; then
    if python3 - "$tmp/profile.json" "$expected_hello" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
paths = []
for el in data.get("elements", {}).values():
    paths.extend(el.get("storePaths", []))
if sys.argv[2] not in paths:
    raise SystemExit(f"falta {sys.argv[2]} en {paths}")
PY
    then
        pass "nix profile list contiene el path publicado"
    else
        fail "perfil sin el path de hello"
    fi
else
    fail "nix profile list"
fi
if [ -f "$profile/manifest.json" ]; then
    pass "perfil moderno con manifest.json"
else
    fail "perfil sin manifest.json"
fi
# remove + rollback: dos generaciones para probar la vuelta a la anterior.
if nix profile remove --profile "$profile" "$expected_hello" > "$tmp/remove.out" 2> "$tmp/remove.err"; then
    pass "nix profile remove hello"
else
    fail "nix profile remove hello"
    cat "$tmp/remove.err" >&2
fi
if nix profile rollback --profile "$profile" > "$tmp/rollback.out" 2> "$tmp/rollback.err"; then
    pass "nix profile rollback"
else
    fail "nix profile rollback"
    cat "$tmp/rollback.err" >&2
fi
if nix profile list --profile "$profile" --json > "$tmp/profile2.json" 2>/dev/null; then
    if python3 - "$tmp/profile2.json" "$expected_hello" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
paths = []
for el in data.get("elements", {}).values():
    paths.extend(el.get("storePaths", []))
if sys.argv[2] not in paths:
    raise SystemExit(f"falta {sys.argv[2]} tras rollback en {paths}")
PY
    then
        pass "rollback restaura hello"
    else
        fail "rollback no restaura hello"
    fi
else
    fail "nix profile list tras rollback"
fi

# 6. nix shell (evaluación + build de entorno temporal, sin ejecutar payload).
if nix shell --option flake-registry "$registry" termux#hello \
        --command /bin/true > "$tmp/shell.out" 2> "$tmp/shell.err"; then
    pass "nix shell termux#hello --command /bin/true"
else
    fail "nix shell termux#hello --command /bin/true"
    cat "$tmp/shell.err" >&2
fi
[ "$(deb_count)" -eq 0 ] \
    && pass "sin .deb en todo el recorrido" || fail "aparecieron .deb en el store"

# 7. Smoke de evaluación de termuxpkgs (sin construir nada). Si el flake
# generado aún no incluye el bundle, eval-smoke usa $repo_root/nix/termuxpkgs.
smoke_script="$repo_root/nix/termuxpkgs/tests/eval-smoke.sh"
if [ -f "$smoke_script" ]; then
    if bash "$smoke_script" "$flake_dir" "$system"; then
        pass "termuxpkgs eval-smoke"
    else
        fail "termuxpkgs eval-smoke"
    fi
else
    fail "falta $smoke_script"
fi

echo "RESULTADO: FAILS=$fails"
[ "$fails" -eq 0 ]
