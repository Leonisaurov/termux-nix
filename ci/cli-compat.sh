#!/usr/bin/env bash
# Matriz de compatibilidad CLI de Nix 2.36 en runner Linux con el store lógico
# de Termux (misma configuración que ci/flake-eval.sh). No construye paquetes
# del catálogo ni ejecuta payload Android: usa archivos temporales y
# derivaciones triviales con /bin/sh del runner.
#
# Entorno esperado (lo fija el workflow; ver docs/ANDROID-VALIDATION.md):
#   NIX_STORE_DIR   store lógico de Termux, p.ej. $PREFIX/nix/store
#   NIX_STATE_DIR   estado SQLite/gcroots del store local
#   NIX_CONF_DIR    nix.conf con:
#                     experimental-features = nix-command flakes
#                     sandbox = false
#                     system = <arch>-android (o el host)
#   NIX_LOG_DIR     logs de build locales (si falta se usa uno temporal)
#   python3, curl, timeout (coreutils), git (opcional, para upgrade de flake;
#   si falta ese caso es SKIP honesto) y /bin/sh para las derivaciones
#   triviales.
#
# Salida: una línea PASS/FAIL/SKIP por caso, y "RESULTADO: FAILS=N"; exit
# code = FAILS. PASS exige comportamiento esperado con salida/efecto real
# (no basta rc=0 con salida vacía). SKIP lleva motivo explícito (red/ssh/
# servicio no disponible o limitación del entorno).
set -uo pipefail

: "${NIX_STORE_DIR:?falta NIX_STORE_DIR del store lógico Termux}"
: "${NIX_STATE_DIR:?falta NIX_STATE_DIR}"
: "${NIX_CONF_DIR:?falta NIX_CONF_DIR}"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
OUT="$tmp/.out"
ERR="$tmp/.err"
RC=0
work="$tmp/work"
mkdir -p "$work" "$tmp/nix-config-home" "$tmp/nix-cache" "$tmp/nix-log"

# Aislar registro de usuario y caché de fetchers del runner; el registro del
# sistema (NIX_CONF_DIR) y el store/estado de Termux se respetan.
export NIX_CONFIG_HOME="$tmp/nix-config-home"
export NIX_CACHE_HOME="$tmp/nix-cache"
if [ -z "${NIX_LOG_DIR:-}" ]; then
    export NIX_LOG_DIR="$tmp/nix-log"
fi
mkdir -p "$NIX_LOG_DIR"

passes=0
skips=0
fails=0
pass() { printf 'PASS: %s\n' "$1"; passes=$((passes + 1)); }
fail() {
    printf 'FAIL: %s\n' "$1"
    if [ -n "${2:-}" ]; then printf '      %s\n' "$2"; fi
    fails=$((fails + 1))
}
skip() {
    printf 'SKIP: %s\n' "$1"
    if [ -n "${2:-}" ]; then printf '      motivo: %s\n' "$2"; fi
    skips=$((skips + 1))
}

# run SEGUNDOS comando...: cada comando de la matriz se ejecuta con timeout y
# se captura rc/stdout/stderr (OUT/ERR/RC).
run() {
    local t=$1; shift
    : > "$OUT"
    : > "$ERR"
    timeout "$t" "$@" > "$OUT" 2> "$ERR"
    RC=$?
    return "$RC"
}

last_diag() {
    local d
    d=$(head -n 2 "$ERR" 2>/dev/null | tr '\n' ' ' | cut -c1-260)
    [ -n "$d" ] || d=$(head -n 2 "$OUT" 2>/dev/null | tr '\n' ' ' | cut -c1-260)
    printf '%s' "$d"
}

# Inicializa el store local si el workflow aún no lo hizo (idempotente).
timeout 60 nix-store --init > /dev/null 2>&1 || true

# ---------------------------------------------------------------------------
# Contexto / versión
# ---------------------------------------------------------------------------
if run 60 nix --version && grep -q 'nix (Nix) 2\.36' "$OUT"; then
    pass "nix --version 2.36 ($(head -n 1 "$OUT"))"
else
    fail "nix --version no corresponde a Nix 2.36 oficial" "$(last_diag); $(head -n 1 "$OUT" 2>/dev/null)"
fi

system=""
if run 60 nix --extra-experimental-features 'nix-command flakes' eval --impure \
        --raw --expr 'builtins.currentSystem'; then
    system=$(tr -d '\r\n' < "$OUT")
fi
if [ -z "$system" ]; then
    echo "FAIL: no se pudo resolver builtins.currentSystem ($(last_diag))"
    echo "RESULTADO: FAILS=$((fails + 1))"
    exit $((fails + 1))
fi
echo "# entorno: NIX_STORE_DIR=$NIX_STORE_DIR NIX_STATE_DIR=$NIX_STATE_DIR system=$system"
echo "# nix=$(timeout 60 nix --version 2>/dev/null | head -n 1 || true)"

# ---------------------------------------------------------------------------
# Fixtures temporales
# ---------------------------------------------------------------------------
printf 'cli-compat-add-file\n' > "$work/addfile.txt"
mkdir -p "$work/adddir/sub"
printf 'cli-compat-inner\n' > "$work/adddir/inner.txt"
printf 'cli-compat-sub\n' > "$work/adddir/sub/data.txt"
printf 'cli-compat-hash\n' > "$work/hash.txt"
mkdir -p "$work/hist-a.txt" "$work/hist-b.txt"
printf 'hist-a\n' > "$work/hist-a.txt/a.txt"
printf 'hist-b\n' > "$work/hist-b.txt/b.txt"
printf 'cli-compat-export\n' > "$work/exp.txt"
printf 'cli-compat-delete\n' > "$work/del.txt"
mkdir -p "$work/narsrc/dir"
printf 'nar-content\n' > "$work/narsrc/dir/file.txt"

add_file_path=""
add_dir_path=""
pextra=""
main_out=""
main_drv=""
dep_out=""
repair_out=""
have_trivial=0
have_gitflake=0
gitdir="$work/gitflake"
iprof="$tmp/profile-flake-upgrade"

# ---------------------------------------------------------------------------
# nix store add / add-file / add-path / cat / ls / path-from-hash-part
# ---------------------------------------------------------------------------
if run 120 nix store add-file "$work/addfile.txt"; then
    add_file_path=$(head -n 1 "$OUT")
    if [ -n "$add_file_path" ] && [ -f "$add_file_path" ] \
            && [ "$(cat "$add_file_path")" = "cli-compat-add-file" ]; then
        pass "nix store add-file ($add_file_path)"
    else
        fail "nix store add-file no produjo el archivo esperado ($add_file_path)" "$(last_diag)"
    fi
else
    fail "nix store add-file (rc=$RC)" "$(last_diag)"
fi

if run 120 nix store add-path "$work/adddir"; then
    add_dir_path=$(head -n 1 "$OUT")
    if [ -n "$add_dir_path" ] && [ -d "$add_dir_path" ] \
            && [ "$(cat "$add_dir_path/inner.txt" 2>/dev/null)" = "cli-compat-inner" ] \
            && [ "$(cat "$add_dir_path/sub/data.txt" 2>/dev/null)" = "cli-compat-sub" ]; then
        pass "nix store add-path ($add_dir_path)"
    else
        fail "nix store add-path no produjo el directorio esperado ($add_dir_path)" "$(last_diag)"
    fi
else
    fail "nix store add-path (rc=$RC)" "$(last_diag)"
fi

if [ -n "$add_dir_path" ]; then
    if run 120 nix store add "$work/adddir"; then
        p=$(head -n 1 "$OUT")
        if [ "$p" = "$add_dir_path" ]; then
            pass "nix store add coincide con add-path ($p)"
        else
            fail "nix store add devolvió '$p' (esperado $add_dir_path)" "$(last_diag)"
        fi
    else
        fail "nix store add (rc=$RC)" "$(last_diag)"
    fi

    if run 120 nix-store --add "$work/adddir"; then
        p=$(head -n 1 "$OUT")
        if [ "$p" = "$add_dir_path" ]; then
            pass "nix-store --add coincide con nix store add-path ($p)"
        else
            fail "nix-store --add devolvió '$p' (esperado $add_dir_path)" "$(last_diag)"
        fi
    else
        fail "nix-store --add (rc=$RC)" "$(last_diag)"
    fi

    if run 120 nix-store --add-fixed sha256 --recursive "$work/adddir"; then
        p=$(head -n 1 "$OUT")
        if [ "$p" = "$add_dir_path" ]; then
            pass "nix-store --add-fixed sha256 --recursive coincide ($p)"
        else
            fail "nix-store --add-fixed devolvió '$p' (esperado $add_dir_path)" "$(last_diag)"
        fi
    else
        fail "nix-store --add-fixed (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix store cat "$add_dir_path/inner.txt"; then
        if [ "$(cat "$OUT")" = "cli-compat-inner" ]; then
            pass "nix store cat devuelve el contenido del archivo"
        else
            fail "nix store cat devolvió contenido inesperado" "$(last_diag)"
        fi
    else
        fail "nix store cat (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix store ls --json "$add_dir_path"; then
        if python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
entries = data.get("entries", {})
if data.get("type") != "directory":
    raise SystemExit(f"type inesperado: {data.get('type')}")
if "inner.txt" not in entries or "sub" not in entries:
    raise SystemExit(f"entradas inesperadas: {sorted(entries)}")
PY
        then
            pass "nix store ls --json lista inner.txt y sub/"
        else
            fail "nix store ls --json con formato inesperado" "$(last_diag)"
        fi
    else
        fail "nix store ls --json (rc=$RC)" "$(last_diag)"
    fi

    hash_part=$(basename "$add_dir_path")
    hash_part=${hash_part:0:32}
    if run 60 nix store path-from-hash-part "$hash_part"; then
        p=$(tr -d '\r\n' < "$OUT")
        if [ "$p" = "$add_dir_path" ]; then
            pass "nix store path-from-hash-part $hash_part -> $p"
        else
            fail "nix store path-from-hash-part devolvió '$p'" "$(last_diag)"
        fi
    else
        fail "nix store path-from-hash-part (rc=$RC)" "$(last_diag)"
    fi

    if run 120 nix store delete "$add_file_path"; then
        if [ -e "$add_file_path" ] || [ -L "$add_file_path" ]; then
            fail "nix store delete no eliminó $add_file_path" "$(last_diag)"
        else
            pass "nix store delete de path sin roots ($add_file_path)"
        fi
    else
        fail "nix store delete (rc=$RC)" "$(last_diag)"
    fi
fi

# ---------------------------------------------------------------------------
# nix hash (file / to-sri / to-base32 / convert / path)
# ---------------------------------------------------------------------------
expected_hex=$(python3 - "$work/hash.txt" <<'PY'
import hashlib
import sys

data = open(sys.argv[1], "rb").read()
print(hashlib.sha256(data).hexdigest())
PY
)
expected_sri=$(python3 - "$work/hash.txt" <<'PY'
import base64
import hashlib
import sys

data = open(sys.argv[1], "rb").read()
print("sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode())
PY
)

if run 60 nix hash file --type sha256 --base16 "$work/hash.txt"; then
    got=$(tr -d '\r\n' < "$OUT")
    if [ "$got" = "$expected_hex" ]; then
        pass "nix hash file --type sha256 --base16 ($got)"
    else
        fail "nix hash file base16 '$got' != '$expected_hex'" "$(last_diag)"
    fi
else
    fail "nix hash file --type sha256 --base16 (rc=$RC)" "$(last_diag)"
fi

if run 60 nix hash file "$work/hash.txt"; then
    got=$(tr -d '\r\n' < "$OUT")
    if [ "$got" = "$expected_sri" ]; then
        pass "nix hash file SRI por defecto ($got)"
    else
        fail "nix hash file SRI '$got' != '$expected_sri'" "$(last_diag)"
    fi
else
    fail "nix hash file (SRI) (rc=$RC)" "$(last_diag)"
fi

if run 60 nix hash to-sri --type sha256 "$expected_hex"; then
    got=$(tr -d '\r\n' < "$OUT")
    if [ "$got" = "$expected_sri" ]; then
        pass "nix hash to-sri --type sha256 (deprecated) convierte a SRI"
    else
        fail "nix hash to-sri '$got' != '$expected_sri'" "$(last_diag)"
    fi
else
    fail "nix hash to-sri (rc=$RC)" "$(last_diag)"
fi

if run 60 nix hash to-base32 --type sha256 "$expected_hex"; then
    b32=$(tr -d '\r\n' < "$OUT")
    if [ -n "$b32" ] && run 60 nix hash convert --to base32 "$expected_sri"; then
        b32c=$(tr -d '\r\n' < "$OUT")
        if [ "$b32" = "$b32c" ]; then
            pass "nix hash to-base32 coincide con nix hash convert --to base32 ($b32)"
        else
            fail "nix hash to-base32 '$b32' != convert '$b32c'" "$(last_diag)"
        fi
    else
        fail "nix hash to-base32 / convert sin salida" "$(last_diag)"
    fi
else
    fail "nix hash to-base32 (rc=$RC)" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# nix nar pack / ls / cat / dump-path
# ---------------------------------------------------------------------------
nar="$work/narsrc.nar"
if run 60 nix nar pack "$work/narsrc"; then
    cp "$OUT" "$nar"
    if [ -s "$nar" ]; then
        pass "nix nar pack ($(wc -c < "$nar") bytes)"
    else
        fail "nix nar pack produjo NAR vacío" "$(last_diag)"
    fi
else
    fail "nix nar pack (rc=$RC)" "$(last_diag)"
fi

if [ -s "$nar" ]; then
    if run 60 nix nar ls --json "$nar" /dir; then
        if python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
entries = data.get("entries", {})
if data.get("type") != "directory" or "file.txt" not in entries:
    raise SystemExit(f"listado NAR inesperado: {data}")
PY
        then
            pass "nix nar ls --json lista /dir/file.txt"
        else
            fail "nix nar ls --json con formato inesperado" "$(last_diag)"
        fi
    else
        fail "nix nar ls --json (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix nar cat "$nar" /dir/file.txt; then
        if [ "$(cat "$OUT")" = "nar-content" ]; then
            pass "nix nar cat extrae /dir/file.txt"
        else
            fail "nix nar cat devolvió contenido inesperado" "$(last_diag)"
        fi
    else
        fail "nix nar cat (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix nar dump-path "$work/narsrc"; then
        if cmp -s "$OUT" "$nar"; then
            pass "nix nar dump-path (alias deprecated) coincide con nar pack"
        else
            fail "nix nar dump-path difiere de nar pack" "$(last_diag)"
        fi
    else
        fail "nix nar dump-path (rc=$RC)" "$(last_diag)"
    fi
fi

# nix hash path == sha256 del NAR (verifica la ruta NAR de hash path).
if [ -s "$nar" ] && run 60 nix hash path --format base16 --algo sha256 "$work/narsrc"; then
    got=$(tr -d '\r\n' < "$OUT")
    nar_hex=$(python3 - "$nar" <<'PY'
import hashlib
import sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PY
)
    if [ "$got" = "$nar_hex" ]; then
        pass "nix hash path --format base16 coincide con sha256(NAR)"
    else
        fail "nix hash path '$got' != sha256(NAR) '$nar_hex'" "$(last_diag)"
    fi
else
    fail "nix hash path (rc=$RC)" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# nix store dump-path / nix-store --dump / --restore
# ---------------------------------------------------------------------------
if [ -n "$add_dir_path" ]; then
    if run 60 nix store dump-path "$add_dir_path"; then
        cp "$OUT" "$work/store-dump.nar"
        if [ -s "$work/store-dump.nar" ]; then
            pass "nix store dump-path ($(wc -c < "$work/store-dump.nar") bytes)"
        else
            fail "nix store dump-path produjo NAR vacío" "$(last_diag)"
        fi
    else
        fail "nix store dump-path (rc=$RC)" "$(last_diag)"
    fi

    if [ -s "$work/store-dump.nar" ]; then
        if run 60 nix-store --restore "$work/restored-pipe" < "$work/store-dump.nar"; then
            if [ "$(cat "$work/restored-pipe/inner.txt" 2>/dev/null)" = "cli-compat-inner" ]; then
                pass "nix-store --restore restaura el NAR de nix store dump-path"
            else
                fail "nix-store --restore restauró contenido inesperado" "$(last_diag)"
            fi
        else
            fail "nix-store --restore (rc=$RC)" "$(last_diag)"
        fi
    fi

    if run 60 nix-store --dump "$add_dir_path"; then
        cp "$OUT" "$work/legacy-dump.nar"
        if cmp -s "$work/legacy-dump.nar" "$work/store-dump.nar"; then
            pass "nix-store --dump coincide con nix store dump-path"
        else
            fail "nix-store --dump difiere de nix store dump-path" "$(last_diag)"
        fi
    else
        fail "nix-store --dump (rc=$RC)" "$(last_diag)"
    fi

    if [ -s "$work/legacy-dump.nar" ]; then
        if run 60 nix-store --restore "$work/restored-legacy" < "$work/legacy-dump.nar"; then
            if [ "$(cat "$work/restored-legacy/inner.txt" 2>/dev/null)" = "cli-compat-inner" ]; then
                pass "nix-store --restore restaura el NAR de nix-store --dump"
            else
                fail "nix-store --restore (legacy) restauró contenido inesperado" "$(last_diag)"
            fi
        else
            fail "nix-store --restore (legacy dump) (rc=$RC)" "$(last_diag)"
        fi
    fi

    # Pipe directo: nix store dump-path | nix-store --restore.
    if timeout 60 nix store dump-path "$add_dir_path" 2> "$ERR" \
            | timeout 60 nix-store --restore "$work/restored-direct" 2>> "$ERR"; then
        if [ "$(cat "$work/restored-direct/inner.txt" 2>/dev/null)" = "cli-compat-inner" ]; then
            pass "pipe nix store dump-path | nix-store --restore"
        else
            fail "pipe dump-path|restore restauró contenido inesperado" "$(last_diag)"
        fi
    else
        fail "pipe nix store dump-path | nix-store --restore (rc=$RC)" "$(last_diag)"
    fi
fi

# ---------------------------------------------------------------------------
# nix-store --export / --import (delete + restore en el mismo store)
# ---------------------------------------------------------------------------
if run 120 nix store add-file "$work/exp.txt"; then
    pextra=$(head -n 1 "$OUT")
else
    pextra=""
fi
if [ -n "$pextra" ]; then
    if run 60 nix-store --export "$pextra"; then
        cp "$OUT" "$work/export.bin"
        if [ -s "$work/export.bin" ]; then
            pass "nix-store --export ($(wc -c < "$work/export.bin") bytes)"
        else
            fail "nix-store --export produjo salida vacía" "$(last_diag)"
        fi
    else
        fail "nix-store --export (rc=$RC)" "$(last_diag)"
    fi

    if run 120 nix store delete "$pextra"; then
        if [ -e "$pextra" ]; then
            fail "no se pudo borrar $pextra antes de --import" "$(last_diag)"
        elif [ -s "$work/export.bin" ]; then
            if run 60 nix-store --import < "$work/export.bin"; then
                if [ -f "$pextra" ] && [ "$(cat "$pextra")" = "cli-compat-export" ] \
                        && grep -qF "$pextra" "$OUT"; then
                    pass "nix-store --import restaura $pextra tras delete"
                else
                    fail "nix-store --import no restauró el path esperado" "$(last_diag)"
                fi
            else
                fail "nix-store --import (rc=$RC)" "$(last_diag)"
            fi
        fi
    else
        fail "nix store delete para --import (rc=$RC)" "$(last_diag)"
    fi
else
    fail "no se pudo preparar fixture para nix-store --export" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# Derivaciones triviales (host /bin/sh, sandbox=false): derivation show,
# why-depends, log, copy-log, build-trace, repair, make-content-addressed.
# ---------------------------------------------------------------------------
if [ ! -x /bin/sh ]; then
    skip "derivaciones triviales: falta /bin/sh en el runner" "el runner necesita /bin/sh y sandbox=false"
else
    cat > "$work/dep.nix" <<EOF
builtins.derivation {
  name = "cli-compat-dep";
  system = "$system";
  builder = "/bin/sh";
  PATH = "/usr/bin:/bin";
  args = [ "-c" "mkdir -p \$out; echo dep-ok > \$out/dep.txt" ];
}
EOF
    cat > "$work/main.nix" <<EOF
let
  dep = import ./dep.nix;
in
builtins.derivation {
  name = "cli-compat-main";
  system = "$system";
  builder = "/bin/sh";
  PATH = "/usr/bin:/bin";
  args = [
    "-c"
    "echo cli-compat-log-marker; mkdir -p \$out; echo \${dep} > \$out/ref.txt; echo main-ok > \$out/main.txt"
  ];
}
EOF
    cat > "$work/repair.nix" <<EOF
builtins.derivation {
  name = "cli-compat-repair";
  system = "$system";
  builder = "/bin/sh";
  PATH = "/usr/bin:/bin";
  args = [ "-c" "mkdir -p \$out; echo repair-ok > \$out/repair.txt" ];
}
EOF

    if run 180 nix build --impure --no-link --print-out-paths \
            --option sandbox false --option substituters '' --file "$work/dep.nix"; then
        dep_out=$(head -n 1 "$OUT")
    else
        dep_out=""
    fi

    if [ -n "$dep_out" ] && [ -f "$dep_out/dep.txt" ] \
            && [ "$(cat "$dep_out/dep.txt")" = "dep-ok" ]; then
        pass "derivación trivial dep construida ($dep_out)"
    else
        fail "derivación trivial dep no se construyó" "$(last_diag)"
        sed -n '1,12p' "$ERR" | sed 's/^/      /' >&2
        dep_out=""
    fi

    if [ -n "$dep_out" ] && run 180 nix build --impure --no-link --print-out-paths \
            --option sandbox false --option substituters '' --file "$work/main.nix"; then
        main_out=$(head -n 1 "$OUT")
    else
        main_out=""
    fi

    if [ -n "$main_out" ] && [ -f "$main_out/ref.txt" ] && [ -f "$main_out/main.txt" ]; then
        pass "derivación trivial main construida ($main_out)"
        have_trivial=1
    else
        fail "derivación trivial main no se construyó" "$(last_diag)"
        sed -n '1,12p' "$ERR" | sed 's/^/      /' >&2
        main_out=""
    fi

    if run 180 nix build --impure --no-link --print-out-paths \
            --option sandbox false --option substituters '' --file "$work/repair.nix"; then
        repair_out=$(head -n 1 "$OUT")
    else
        repair_out=""
    fi
    if [ -n "$repair_out" ] && [ -f "$repair_out/repair.txt" ] \
            && [ "$(cat "$repair_out/repair.txt")" = "repair-ok" ]; then
        pass "derivación trivial repair construida ($repair_out)"
    else
        fail "derivación trivial repair no se construyó" "$(last_diag)"
        sed -n '1,12p' "$ERR" | sed 's/^/      /' >&2
        repair_out=""
    fi

    if [ "$have_trivial" -eq 1 ]; then
        if run 60 nix-store -qd "$main_out"; then
            main_drv=$(head -n 1 "$OUT")
        else
            main_drv=""
        fi
        if [ -n "$main_drv" ]; then
            if run 60 nix derivation show "$main_drv"; then
                if python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
derivations = data.get("derivations", {})
if not isinstance(derivations, dict) or not derivations:
    raise SystemExit(f"sin derivaciones: {list(data)}")
values = list(derivations.values())
if not any(v.get("name") == "cli-compat-main" for v in values):
    raise SystemExit(f"names: {[v.get('name') for v in values]}")
if not any(v.get("builder") == "/bin/sh" for v in values):
    raise SystemExit("builder /bin/sh ausente")
PY
                then
                    pass "nix derivation show $main_drv (JSON con cli-compat-main)"
                else
                    fail "nix derivation show con estructura inesperada" "$(last_diag)"
                fi
            else
                fail "nix derivation show (rc=$RC)" "$(last_diag)"
            fi
        else
            fail "no se obtuvo el .drv de main con nix-store -qd" "$(last_diag)"
        fi

        if run 120 nix why-depends "$main_out" "$dep_out"; then
            if grep -qF "$dep_out" "$OUT" && grep -qF "$main_out" "$OUT"; then
                pass "nix why-depends muestra main -> dep"
            else
                fail "nix why-depends sin main/dep en la salida" "$(last_diag)"
            fi
        else
            fail "nix why-depends (rc=$RC)" "$(last_diag)"
        fi

        if run 60 nix log "$main_out"; then
            if grep -qF 'cli-compat-log-marker' "$OUT"; then
                pass "nix log devuelve el log del build local"
            else
                fail "nix log sin marcador de build" "$(last_diag)"
            fi
        else
            fail "nix log (rc=$RC)" "$(last_diag)"
        fi

        if run 120 nix store copy-log --to "file://$work/log-cache" "$main_drv"; then
            if run 60 nix log --store "file://$work/log-cache" "$main_drv"; then
                if grep -qF 'cli-compat-log-marker' "$OUT"; then
                    pass "nix store copy-log + nix log --store file://"
                else
                    fail "nix log desde cache file:// sin marcador" "$(last_diag)"
                fi
            else
                fail "nix log --store file:// tras copy-log (rc=$RC)" "$(last_diag)"
            fi
        else
            fail "nix store copy-log --to file:// (rc=$RC)" "$(last_diag)"
        fi

        if run 60 nix --extra-experimental-features ca-derivations \
                store build-trace info --json "$main_out"; then
            if python3 - "$OUT" "$main_out" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
if not isinstance(data, list):
    raise SystemExit("build-trace info no devolvió lista")
paths = [e.get("opaquePath") for e in data if isinstance(e, dict)]
if sys.argv[2] not in paths:
    raise SystemExit(f"opaquePath {sys.argv[2]} ausente en {paths}")
PY
            then
                pass "nix store build-trace info --json (opaquePath)"
            else
                fail "nix store build-trace info con salida inesperada" "$(last_diag)"
            fi
        else
            if grep -qiE "experimental Nix feature .*disabled|not supported|daemon" "$ERR"; then
                skip "nix store build-trace info" "requiere ca-derivations/daemon no disponible: $(last_diag)"
            else
                fail "nix store build-trace info (rc=$RC)" "$(last_diag)"
            fi
        fi

        if run 120 nix --extra-experimental-features ca-derivations \
                store make-content-addressed --json "$main_out"; then
            if python3 - "$OUT" "$main_out" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
rewrites = data.get("rewrites", {})
if sys.argv[2] not in rewrites:
    raise SystemExit(f"sin rewrite para {sys.argv[2]}: {list(rewrites)}")
new = rewrites[sys.argv[2]]
if not new or new == sys.argv[2]:
    raise SystemExit(f"rewrite trivial o vacío: {new}")
print(new)
PY
            then
                new_ca=$(python3 - "$OUT" "$main_out" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["rewrites"][sys.argv[2]])
PY
)
                if [ -e "$new_ca" ]; then
                    pass "nix store make-content-addressed reescribe main -> $new_ca"
                else
                    fail "make-content-addressed devolvió path inexistente $new_ca" "$(last_diag)"
                fi
            else
                fail "nix store make-content-addressed con JSON inesperado" "$(last_diag)"
            fi
        else
            fail "nix store make-content-addressed (rc=$RC)" "$(last_diag)"
        fi
    else
        skip "nix derivation show / why-depends / log / copy-log / build-trace / make-content-addressed" \
            "la derivación trivial main no está disponible"
    fi

    if [ -n "$repair_out" ]; then
        if chmod u+w "$repair_out" 2>/dev/null || true; then :; fi
        chmod u+w "$repair_out/repair.txt" 2>/dev/null || true
        printf 'corrupt\n' > "$repair_out/repair.txt" 2>/dev/null || true
        if run 180 nix store repair --option substituters '' --option sandbox false "$repair_out"; then
            if [ "$(cat "$repair_out/repair.txt" 2>/dev/null)" = "repair-ok" ] \
                    && run 60 nix store verify --no-trust "$repair_out"; then
                pass "nix store repair repara el path trivial desde su deriver"
            else
                fail "nix store repair no restauró el contenido o verify falló" "$(last_diag)"
            fi
        else
            if grep -qiE "cannot repair|permission denied|read-only|operation not supported|daemon|root" "$ERR"; then
                skip "nix store repair" "no posible sin root/daemon/sustituto: $(last_diag)"
            else
                fail "nix store repair (rc=$RC)" "$(last_diag)"
            fi
        fi
    else
        skip "nix store repair" "no se construyó la derivación trivial de repair"
    fi
fi

skip "nix store copy-sigs" \
    "requiere un substituter/binary cache con firmas y no hay cache firmada accesible en el runner"

# ---------------------------------------------------------------------------
# nix profile: history / diff-closures / wipe-history / upgrade
# (perfiles temporales con paths triviales y flake git local)
# ---------------------------------------------------------------------------
prof="$tmp/profile-storepaths"
p_ha=""
p_hb=""
if run 120 nix store add-path "$work/hist-a.txt"; then
    p_ha=$(head -n 1 "$OUT")
fi
if run 120 nix store add-path "$work/hist-b.txt"; then
    p_hb=$(head -n 1 "$OUT")
fi
if [ -n "$p_ha" ] && [ -n "$p_hb" ]; then
    if run 120 nix profile add --profile "$prof" "$p_ha" \
            && run 120 nix profile add --profile "$prof" "$p_hb"; then
        pass "nix profile add de dos store paths en perfil temporal"
    else
        fail "nix profile add de store paths (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix profile list --profile "$prof" --json; then
        if python3 - "$OUT" "$p_ha" "$p_hb" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
if not isinstance(data.get("elements"), dict):
    raise SystemExit("elements no es dict")
paths = []
for el in data["elements"].values():
    paths.extend(el.get("storePaths", []) or [])
for want in sys.argv[2:]:
    if want not in paths:
        raise SystemExit(f"falta {want} en {paths}")
PY
        then
            pass "nix profile list --json contiene los dos paths"
        else
            fail "nix profile list --json sin los paths añadidos" "$(last_diag)"
        fi
    else
        fail "nix profile list --profile --json (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix profile history --profile "$prof"; then
        if grep -q '^Version 1' "$OUT" && grep -q '^Version 2' "$OUT" \
                && grep -qF 'hist-a.txt' "$OUT" && grep -qF 'hist-b.txt' "$OUT"; then
            pass "nix profile history (Version 1/2, hist-a.txt/hist-b.txt)"
        else
            fail "nix profile history con formato inesperado" "$(head -n 10 "$OUT" 2>/dev/null | tr '\n' ' ')"
        fi
    else
        fail "nix profile history (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix profile diff-closures --profile "$prof"; then
        if grep -q '^Version 1 -> 2:' "$OUT" && grep -qF 'hist-b.txt' "$OUT"; then
            pass "nix profile diff-closures (Version 1 -> 2: hist-b.txt)"
        else
            fail "nix profile diff-closures con formato inesperado" "$(head -n 10 "$OUT" 2>/dev/null | tr '\n' ' ')"
        fi
    else
        fail "nix profile diff-closures (rc=$RC)" "$(last_diag)"
    fi

    # upgrade sobre paths no-flake: debe avisar y no fallar (comportamiento
    # documentado de Nix 2.36; el upgrade real se prueba con flake git abajo).
    if run 120 nix profile upgrade --profile "$prof" --all; then
        if grep -qE "could be upgraded|can't be checked for upgrades|no packages" "$ERR" "$OUT"; then
            pass "nix profile upgrade --all sobre paths no-flake avisa y no falla"
        else
            fail "nix profile upgrade --all sobre paths no-flake sin aviso esperado" "$(last_diag)"
        fi
    else
        fail "nix profile upgrade --all sobre paths no-flake (rc=$RC)" "$(last_diag)"
    fi

    if run 60 nix profile wipe-history --profile "$prof"; then
        if run 60 nix profile history --profile "$prof" \
                && [ "$(grep -c '^Version' "$OUT")" -eq 1 ]; then
            pass "nix profile wipe-history deja solo la generación actual"
        else
            fail "nix profile wipe-history no dejó una sola generación" "$(last_diag)"
        fi
    else
        fail "nix profile wipe-history (rc=$RC)" "$(last_diag)"
    fi
else
    fail "no se pudieron añadir paths triviales para probar nix profile" "$(last_diag)"
fi

# Fixture de flake git local para upgrade real (unlocked, cambia versión).
if command -v git > /dev/null 2>&1; then
    mkdir -p "$gitdir"
    write_gitflake() {
        local ver=$1
        cat > "$gitdir/flake.nix" <<EOF
{
  description = "cli-compat profile upgrade fixture";
  outputs = { self }: {
    packages."$system".default = builtins.derivation {
      name = "cli-compat-prof-$ver";
      system = "$system";
      builder = "/bin/sh";
      PATH = "/usr/bin:/bin";
      args = [ "-c" "mkdir -p \$out; echo $ver > \$out/version" ];
    };
  };
}
EOF
    }
    write_gitflake 1.0
    if timeout 30 git -C "$gitdir" init -q > /dev/null 2>&1 \
            && timeout 30 git -C "$gitdir" config user.email cli-compat@example.invalid > /dev/null 2>&1 \
            && timeout 30 git -C "$gitdir" config user.name cli-compat > /dev/null 2>&1 \
            && timeout 30 git -C "$gitdir" add flake.nix > /dev/null 2>&1 \
            && timeout 30 git -C "$gitdir" -c commit.gpgsign=false commit -q -m v1 > /dev/null 2>&1; then
        have_gitflake=1
    fi
fi

if [ "$have_gitflake" -eq 1 ] && [ -x /bin/sh ]; then
    if run 180 nix profile add --profile "$iprof" --option sandbox false \
            --option substituters '' "git+file://$gitdir"; then
        old_ipath=""
        if run 60 nix profile list --profile "$iprof" --json; then
            old_ipath=$(python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
paths = []
for el in data.get("elements", {}).values():
    paths.extend(el.get("storePaths", []) or [])
print(paths[0] if paths else "")
PY
)
        fi
        if [ -n "$old_ipath" ] && [ -f "$old_ipath/version" ] \
                && [ "$(cat "$old_ipath/version")" = "1.0" ]; then
            write_gitflake 2.0
            if timeout 30 git -C "$gitdir" add flake.nix > /dev/null 2>&1 \
                    && timeout 30 git -C "$gitdir" -c commit.gpgsign=false commit -q -m v2 > /dev/null 2>&1 \
                    && run 180 nix profile upgrade --profile "$iprof" --all \
                        --option sandbox false --option substituters ''; then
                new_ipath=""
                if run 60 nix profile list --profile "$iprof" --json; then
                    new_ipath=$(python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
paths = []
for el in data.get("elements", {}).values():
    paths.extend(el.get("storePaths", []) or [])
print(paths[0] if paths else "")
PY
)
                fi
                if [ -n "$new_ipath" ] && [ "$new_ipath" != "$old_ipath" ] \
                        && [ -f "$new_ipath/version" ] \
                        && [ "$(cat "$new_ipath/version")" = "2.0" ]; then
                    pass "nix profile upgrade --all actualiza flake git 1.0 -> 2.0 ($new_ipath)"
                else
                    fail "nix profile upgrade no actualizó el path (old=$old_ipath new=$new_ipath)" "$(last_diag)"
                fi
            else
                fail "nix profile upgrade --all del flake git (rc=$RC)" "$(last_diag)"
            fi
        else
            fail "nix profile add del flake git no produjo la versión 1.0 ($old_ipath)" "$(last_diag)"
        fi
    else
        fail "nix profile add del flake git (rc=$RC)" "$(last_diag)"
        sed -n '1,12p' "$ERR" | sed 's/^/      /' >&2
    fi

    if run 60 nix profile history --profile "$iprof"; then
        if grep -q '1\.0' "$OUT" && grep -q '2\.0' "$OUT"; then
            pass "nix profile history del flake git muestra 1.0 y 2.0"
        else
            fail "nix profile history del flake git sin versiones 1.0/2.0" "$(head -n 10 "$OUT" 2>/dev/null | tr '\n' ' ')"
        fi
    else
        fail "nix profile history del flake git (rc=$RC)" "$(last_diag)"
    fi
else
    skip "nix profile upgrade real (flake git)" \
        "falta git o /bin/sh en el runner; no se puede crear el fixture git+file"
fi

# ---------------------------------------------------------------------------
# nix registry add / list / pin / resolve / remove en registro temporal
# ---------------------------------------------------------------------------
reg="$work/flake-registry.json"
regflake="$work/regflake"
mkdir -p "$regflake"
printf '{ description = "registry fixture"; outputs = { self }: {}; }\n' > "$regflake/flake.nix"

if run 60 nix registry add --registry "$reg" cli-compat-reg "path:$regflake"; then
    if grep -q 'cli-compat-reg' "$reg"; then
        pass "nix registry add --registry escribe entrada en registro temporal"
    else
        fail "nix registry add no escribió cli-compat-reg en $reg" "$(last_diag)"
    fi
else
    fail "nix registry add --registry (rc=$RC)" "$(last_diag)"
fi

if run 60 nix registry list --flake-registry "$reg"; then
    if grep -q '^global' "$OUT" && grep -q 'cli-compat-reg' "$OUT" \
            && grep -q 'path:' "$OUT"; then
        pass "nix registry list --flake-registry muestra la entrada global"
    else
        fail "nix registry list no muestra la entrada esperada" "$(head -n 5 "$OUT" 2>/dev/null | tr '\n' ' ')"
    fi
else
    fail "nix registry list --flake-registry (rc=$RC)" "$(last_diag)"
fi

if run 60 nix registry resolve --flake-registry "$reg" cli-compat-reg; then
    if grep -qF "path:$regflake" "$OUT"; then
        pass "nix registry resolve resuelve cli-compat-reg -> path:$regflake"
    else
        fail "nix registry resolve devolvió '$(head -n 1 "$OUT")'" "$(last_diag)"
    fi
else
    fail "nix registry resolve (rc=$RC)" "$(last_diag)"
fi

pin_url="path:$regflake"
pin_scheme="path:"
if [ "$have_gitflake" -eq 1 ]; then
    pin_url="git+file://$gitdir"
    pin_scheme="git+file://"
fi
if run 120 nix registry pin --registry "$reg" cli-compat-pin "$pin_url"; then
    if run 60 nix registry resolve --flake-registry "$reg" cli-compat-pin; then
        if grep -qF "$pin_scheme" "$OUT" && grep -qE 'rev=[0-9a-f]{40}|[0-9a-f]{40}|path:' "$OUT"; then
            pass "nix registry pin fija cli-compat-pin ($pin_scheme...)"
        else
            fail "nix registry pin/resolve sin URL fijada esperada" "$(head -n 1 "$OUT" 2>/dev/null)"
        fi
    else
        fail "nix registry resolve tras pin (rc=$RC)" "$(last_diag)"
    fi
else
    fail "nix registry pin --registry (rc=$RC)" "$(last_diag)"
fi

if run 60 nix registry remove --registry "$reg" cli-compat-reg; then
    if run 60 nix registry list --flake-registry "$reg"; then
        if grep -q 'cli-compat-reg' "$OUT"; then
            fail "nix registry remove no eliminó cli-compat-reg"
        else
            pass "nix registry remove elimina la entrada del registro temporal"
        fi
    else
        fail "nix registry list tras remove (rc=$RC)" "$(last_diag)"
    fi
else
    fail "nix registry remove --registry (rc=$RC)" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# nix config show / nix doctor (alias de config check) / nix config check
# ---------------------------------------------------------------------------
if run 60 nix config show; then
    if grep -q '^experimental-features =' "$OUT" && grep -q 'nix-command' "$OUT"; then
        pass "nix config show incluye experimental-features con nix-command"
    else
        fail "nix config show sin experimental-features esperado" "$(head -n 3 "$OUT" 2>/dev/null | tr '\n' ' ')"
    fi
else
    fail "nix config show (rc=$RC)" "$(last_diag)"
fi

if run 60 nix config show --json; then
    if python3 - "$OUT" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
if not isinstance(data, dict):
    raise SystemExit("config show --json no es objeto")
for key in ("experimental-features", "store", "sandbox"):
    if key not in data:
        raise SystemExit(f"falta setting {key}")
PY
    then
        pass "nix config show --json es objeto con experimental-features/store/sandbox"
    else
        fail "nix config show --json sin settings esperados" "$(last_diag)"
    fi
else
    fail "nix config show --json (rc=$RC)" "$(last_diag)"
fi

if run 60 nix config show sandbox; then
    got=$(tr -d '\r\n' < "$OUT")
    if [ "$got" = "true" ] || [ "$got" = "false" ]; then
        pass "nix config show sandbox -> $got"
    else
        fail "nix config show sandbox devolvió '$got'" "$(last_diag)"
    fi
else
    fail "nix config show sandbox (rc=$RC)" "$(last_diag)"
fi

if run 120 nix doctor; then
    if grep -q '\[PASS\]' "$ERR" "$OUT" && ! grep -q '\[FAIL\]' "$ERR" "$OUT"; then
        pass "nix doctor (alias deprecated de config check) con checks [PASS]"
    else
        fail "nix doctor sin checks [PASS]" "$(last_diag)"
    fi
else
    fail "nix doctor (rc=$RC)" "$(last_diag)"
fi

if run 120 nix config check; then
    if grep -q '\[PASS\]' "$ERR" "$OUT" && ! grep -q '\[FAIL\]' "$ERR" "$OUT"; then
        pass "nix config check con checks [PASS]"
    else
        fail "nix config check sin checks [PASS]" "$(last_diag)"
    fi
else
    fail "nix config check (rc=$RC)" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# Compatibilidad legacy: default.nix, shell.nix, NIX_PATH, nix-build, nix-env
# ---------------------------------------------------------------------------
legacy_dir="$work/legacy"
mkdir -p "$legacy_dir"
cat > "$legacy_dir/default.nix" <<EOF
{ system ? "$system" }:
builtins.derivation {
  name = "cli-compat-legacy-build";
  inherit system;
  builder = "/bin/sh";
  PATH = "/usr/bin:/bin";
  args = [ "-c" "mkdir -p \$out; echo legacy-build-ok > \$out/out.txt" ];
}
EOF
if run 120 nix-build --no-out-link --option sandbox false \
        --option substituters '' "$legacy_dir/default.nix"; then
    if [ -s "$OUT" ]; then
        legacy_out=$(tail -n 1 "$OUT")
        if [ -f "$legacy_out/out.txt" ] \
                && [ "$(cat "$legacy_out/out.txt")" = "legacy-build-ok" ]; then
            pass "nix-build default.nix construye y ejecuta derivación trivial ($legacy_out)"
        else
            fail "nix-build no produjo out.txt esperado" "$(last_diag)"
        fi
    else
        fail "nix-build no imprimió el output path" "$(last_diag)"
    fi
else
    fail "nix-build default.nix (rc=$RC)" "$(last_diag)"
fi
cat > "$legacy_dir/shell.nix" <<EOF
{ system ? "$system" }:
builtins.derivation {
  name = "cli-compat-legacy-shell";
  inherit system;
  builder = "/bin/sh";
  PATH = "/usr/bin:/bin";
  args = [ "-c" "mkdir -p \$out" ];
}
EOF
if run 120 env -i HOME="$tmp" PATH="$PATH" NIX_STORE_DIR="$NIX_STORE_DIR" \
        NIX_STATE_DIR="$NIX_STATE_DIR" NIX_CONF_DIR="$NIX_CONF_DIR" \
        NIX_LOG_DIR="${NIX_LOG_DIR:-$tmp/nix-log}" \
        nix-shell "$legacy_dir/shell.nix" --run \
        'printf "%s" "$IN_NIX_SHELL"' \
        && grep -q 'impure' "$OUT"; then
    pass "nix-shell shell.nix ejecuta --run con IN_NIX_SHELL"
else
    fail "nix-shell shell.nix --run (rc=$RC)" "$(last_diag)"
fi
nixpath_dir="$work/nixpath/legacy"
mkdir -p "$nixpath_dir"
printf '"nixpath-ok"\n' > "$nixpath_dir/default.nix"
if run 60 env NIX_PATH="legacy=$nixpath_dir" nix-instantiate \
        --eval --strict -E 'import <legacy>' \
        && grep -q 'nixpath-ok' "$OUT"; then
    pass "NIX_PATH resuelve import <legacy> (nix-instantiate)"
else
    fail "NIX_PATH import <legacy> (rc=$RC)" "$(last_diag)"
fi
legacy_profile="$tmp/legacy-profile"
if [ -n "$add_dir_path" ] \
        && run 120 nix-env -p "$legacy_profile" --set "$add_dir_path" \
        && [ "$(readlink -f "$legacy_profile" 2>/dev/null || true)" = "$add_dir_path" ]; then
    pass "nix-env --set fija un perfil legacy a store path"
else
    fail "nix-env --set perfil legacy (rc=$RC)" "$(last_diag)"
fi
cat > "$work/env-pkg.nix" <<EOF
{
  envpkg = builtins.derivation {
    name = "cli-compat-env-pkg";
    system = "$system";
    builder = "/bin/sh";
    PATH = "/usr/bin:/bin";
    args = [ "-c" "mkdir -p \$out; echo env-pkg-ok > \$out/pkg.txt" ];
  };
}
EOF
legacy_q_profile="$tmp/legacy-q-profile"
if run 180 nix-env -p "$legacy_q_profile" --option sandbox false \
        --option substituters '' -f "$work/env-pkg.nix" -i envpkg \
        && run 60 nix-env -p "$legacy_q_profile" -q --out-path \
        && grep -q 'cli-compat-env-pkg' "$OUT"; then
    pass "nix-env -q --out-path lista el paquete del perfil legacy"
else
    fail "nix-env -q perfil legacy (rc=$RC)" "$(last_diag)"
    echo "DEBUG nix-env-q out=$(tr '\n' '|' < "$OUT" 2>/dev/null | head -c 600) err=$(tr '\n' '|' < "$ERR" 2>/dev/null | head -c 1200)" >&2
fi
printf '1+41\n:q\n' | NIX_STORE_DIR="$NIX_STORE_DIR" \
    NIX_STATE_DIR="$NIX_STATE_DIR" NIX_CONF_DIR="$NIX_CONF_DIR" \
    NIX_LOG_DIR="${NIX_LOG_DIR:-$tmp/nix-log}" \
    timeout 120 nix repl > "$OUT" 2> "$ERR"
RC=$?
if grep -q '42' "$OUT"; then
    pass "nix repl no interactivo evalúa 1+41 -> 42"
else
    fail "nix repl no interactivo (rc=$RC)" "$(last_diag)"
fi

# ---------------------------------------------------------------------------
# nix-copy-closure / ssh: no aplicable sin segundo host ni servicio ssh
# ---------------------------------------------------------------------------
if command -v nix-copy-closure > /dev/null 2>&1; then
    skip "nix-copy-closure" \
        "requiere ssh y un segundo host/store remoto; no hay ssh/daemon remoto en el runner (no se ejecuta ssh falso)"
else
    skip "nix-copy-closure" "binario nix-copy-closure no instalado en el runner"
fi

echo "# resumen: PASS=$passes SKIP=$skips FAIL=$fails"
printf 'RESULTADO: FAILS=%s\n' "$fails"
exit "$fails"
