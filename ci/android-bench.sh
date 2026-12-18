#!/data/data/com.termux/files/usr/bin/bash
# Benchmarks reales de Termux-Nix dentro de un AVD (o teléfono) con
# TERMUX_NIX_TIMING=1. Idealmente se ejecuta tras una instalación normal; si el
# prefijo aún no tiene el bootstrap instalado, invoca a android-full.sh
# --install-only (flujo normal prepare/install --swap) y después entra en una
# sesión de login normal de Termux para medir.
#
# Uso: android-bench.sh [OPCIONES]
#   -h, --help     esta ayuda
#   -o, --out FILE TSV de salida (default $HOME/android-bench.tsv)
#
# Variables de entorno:
#   RELEASE_TAG, RELEASE_REPO, BOOTSTRAP_URL, BOOTSTRAP_MANIFEST,
#   BOOTSTRAP_SHA256   se pasan a android-full.sh --install-only si hace falta
#   BENCH_TSV           alternativa a --out
#   TERMUX_NIX_TIMING   se fuerza a 1 en cada operación medida
#
# Salida: TSV "operation<TAB>seconds<TAB>notes" (notas con las líneas
# "timing: <fase> <seg>" de termux-nix/termux-nix-activate) y un resumen
# legible; termina con "RESULTADO: BENCH OK" o "RESULTADO: BENCH FAILS=N".

usage() {
    sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
}

OUT_TSV=${BENCH_TSV:-$HOME/android-bench.tsv}
case "${1:-}" in
    -h|--help) usage; exit 0 ;;
esac
while getopts ":ho:" opt; do
    case "$opt" in
        h) usage; exit 0 ;;
        o) OUT_TSV=$OPTARG ;;
        :) echo "falta argumento para -$OPTARG" >&2; usage >&2; exit 2 ;;
        \?) echo "opción desconocida: -$OPTARG" >&2; usage >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
if [ $# -gt 0 ]; then
    echo "argumento inesperado: $1" >&2
    usage >&2
    exit 2
fi

TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in
    /*) ;;
    *) SELF="$(pwd)/$SELF" ;;
esac

# Primer arranque (posible Termux base antes del swap): garantizar una
# instalación normal y entrar en una sesión de login de Termux. El re-exec con
# env -i evita arrastrar PATH/TMPDIR de run-as o del proceso anterior.
if [ "${BENCH_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        if [ ! -f "$HOME/android-full.sh" ]; then
            echo "FAIL: falta $HOME/android-full.sh para instalar el bootstrap"
            echo "RESULTADO: BENCH FAILS=1"
            exit 1
        fi
        echo "== instalación normal previa: android-full.sh --install-only"
        if ! "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: la instalación normal del bootstrap falló"
            echo "RESULTADO: BENCH FAILS=1"
            exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        BENCH_IN_LOGIN=1 BENCH_TSV="$OUT_TSV" \
        "$PREFIX/bin/bash" -l "$SELF"
fi

OUT_TSV=${BENCH_TSV:-$HOME/android-bench.tsv}
WORK="$HOME/android-bench-work"
mkdir -p "$WORK"
: > "$OUT_TSV"
printf 'operation\tseconds\tnotes\n' > "$OUT_TSV"

FAIL=0
TSV_LINES=()

now_ms() {
    if [ -n "${EPOCHREALTIME:-}" ]; then
        local s=$EPOCHREALTIME frac
        s=${s/,/.}
        frac=${s#*.}
        frac=${frac}000
        printf '%s\n' $(( ${s%%.*} * 1000 + 10#${frac:0:3} ))
    else
        local ns
        ns=$(date +%s%N)
        printf '%s\n' $(( ns / 1000000 ))
    fi
}

sanitize() {
    printf '%s' "$1" | tr '\t\r\n' '   ' | sed 's/  */ /g; s/^ //; s/ $//'
}

record_tsv() { # name seconds notes
    local name=$1 secs=$2 notes
    notes=$(sanitize "$3")
    local line
    line=$(printf '%s\t%s\t%s' "$name" "$secs" "$notes")
    TSV_LINES+=("$line")
    printf '%s\n' "$line" >> "$OUT_TSV"
}

skip_bench() { # name reason
    local name=$1 reason=$2 notes line
    notes=$(sanitize "SKIP: $reason")
    line=$(printf '%s\t%s\t%s' "$name" "0.000" "$notes")
    TSV_LINES+=("$line")
    printf '%s\n' "$line" >> "$OUT_TSV"
    echo "== SKIP: $name: $reason"
}

catalog_has() { # name (catálogo activo)
    local name=$1
    [ -f "$PREFIX/nix/etc/catalog.tsv" ] || return 1
    grep -q -- "^${name}"$'\t' "$PREFIX/nix/etc/catalog.tsv" 2>/dev/null
}

# --- Fixture local v1/v2 para medir un upgrade real y su rollback ----------
# Mismo patrón que la fase D de ci/android-full.sh, sin reconstruir el
# catálogo: dos snapshots temporales con foo/foo-dep v1 y v2 y el catálogo
# base como input del flake; se restaura `current` y se retira foo al final.
bench_fx_write_flake() { # flake_dir system version build_bash coreutils_bin orig_flake
    local flake=$1 sys=$2 ver=$3 build_bash=$4 core_bin=$5 orig_flake=${6:-}
    mkdir -p "$flake"
    python3 - "$flake/flake.nix" "$sys" "$ver" "$PREFIX" "$build_bash" "$core_bin" "$orig_flake" <<'PY'
import sys
out, system, version, prefix, bash, corebin, orig = sys.argv[1:8]
arch = system.split("-", 1)[0]
if orig:
    header = '''{
  description = "termux-nix bench fixture foo v__VERSION__ (con catalogo base)";
  inputs.orig.url = "path:__ORIG__";
  outputs = { self, orig }:
    let'''
    footer = '''      base = orig.packages.${system} or {};
    in {
      packages.${system} = base // { foo = foo; "foo-dep" = dep; };
      legacyPackages.${system} = base // { foo = foo; "foo-dep" = dep; };
    };
}
'''
else:
    header = '''{
  description = "termux-nix bench fixture foo v__VERSION__";
  outputs = { self }:
    let'''
    footer = '''    in {
      packages.${system} = { foo = foo; "foo-dep" = dep; };
      legacyPackages.${system} = { foo = foo; "foo-dep" = dep; };
    };
}
'''
text = header + """
      system = "__SYSTEM__";
      version = "__VERSION__";
      prefix = "__PREFIX__";
      depScript = builtins.toFile "build-foo-dep-1.0.sh" ''
        set -eu
        mkdir -p "$out/bin" "$out/lib" "$out/nix-support"
        echo '#!${prefix}/bin/bash' > "$out/bin/foo-dep"
        echo 'echo foo-dep-1.0' >> "$out/bin/foo-dep"
        chmod 755 "$out/bin/foo-dep"
        echo 'foo-dep-1.0' > "$out/lib/libfoo.txt"
        echo 'pkg=foo-dep' > "$out/nix-support/termux-meta"
        echo 'version=1.0' >> "$out/nix-support/termux-meta"
        echo 'arch=__ARCH__' >> "$out/nix-support/termux-meta"
      '';
      dep = builtins.derivation {
        name = "termux-foo-dep-1.0";
        system = system;
        builder = "__BASH__";
        args = [ depScript ];
        PATH = "__COREUTILS__";
      };
      buildScript = builtins.toFile "build-foo-${version}.sh" ''
        set -eu
        mkdir -p "$out/bin" "$out/etc" "$out/nix-support/control"
        echo '#!${prefix}/bin/bash' > "$out/bin/foo"
        echo 'echo foo-${builtins.head (builtins.splitVersion version)}' >> "$out/bin/foo"
        chmod 755 "$out/bin/foo"
        echo 'foo-conf-${version}' > "$out/etc/foo.conf"
        printf '%s\\n' "$1" > "$out/etc/foo.dep"
        echo '${prefix}/etc/foo.conf' > "$out/nix-support/control/conffiles"
        echo 'pkg=foo' > "$out/nix-support/termux-meta"
        echo 'version=${version}' >> "$out/nix-support/termux-meta"
        echo 'arch=__ARCH__' >> "$out/nix-support/termux-meta"
      '';
      foo = builtins.derivation {
        name = "termux-foo-${version}";
        system = system;
        builder = "__BASH__";
        args = [ buildScript "${dep}" ];
        PATH = "__COREUTILS__";
      };
""" + footer
text = (text.replace("__SYSTEM__", system)
        .replace("__VERSION__", version)
        .replace("__PREFIX__", prefix)
        .replace("__BASH__", bash)
        .replace("__COREUTILS__", corebin)
        .replace("__ARCH__", arch)
        .replace("__ORIG__", orig))
with open(out, "w") as fh:
    fh.write(text)
PY
}

bench_fx_write_snapshot() { # snap_dir catalog_src name version out_path [dep_name dep_version dep_out_path]
    local snap=$1 cat_src=$2 name=$3 ver=$4 out_path=$5
    local dep_name=${6:-} dep_ver=${7:-} dep_path=${8:-}
    mkdir -p "$snap/termux-flake"
    python3 - "$cat_src" "$snap" "$name" "$ver" "$out_path" \
        "$dep_name" "$dep_ver" "$dep_path" <<'PY'
import os, sys
src, snap, name, ver, path, dep_name, dep_ver, dep_path = sys.argv[1:9]
lines = []
if src and os.path.isfile(src):
    lines = open(src, encoding="utf-8", errors="replace").read().splitlines()
names = {name}
rows = [(name, ver, path)]
pkg_rows = [(name, name, path)]
if dep_name:
    names.add(dep_name)
    rows.append((dep_name, dep_ver, dep_path))
    pkg_rows.append((dep_name, dep_name, dep_path))
lines = [l for l in lines if l.strip() and l.split("\t", 1)[0] not in names]
lines.extend(f"{n}\t{v}\t{p}" for n, v, p in rows)
with open(os.path.join(snap, "catalog.tsv"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
with open(os.path.join(snap, "termux-flake", "packages.tsv"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(f"{n}\t{a}\t{p}" for n, a, p in pkg_rows) + "\n")
PY
}

bench_fx_set_current() { # target (relativo a $PREFIX/nix/etc o absoluto)
    local target=$1 link="$PREFIX/nix/etc/current" tmp="$PREFIX/nix/etc/.current.bench.$$"
    ln -s "$target" "$tmp" || return 1
    mv -Tf "$tmp" "$link"
}

bench_fixture_restore() {
    # Restaura current y retira foo aunque el fixture falle o se interrumpa.
    if [ "${fx_switched:-0}" -eq 1 ]; then
        bench_fx_set_current "${orig_current:-}" 2>/dev/null || true
        if timeout 60 pkg list-installed 2>/dev/null \
                | grep -Eq '(^|[[:space:]])foo(-|$)'; then
            echo "== limpieza fixture: pkg remove foo (no medida)"
            timeout 900 pkg remove foo > "$WORK/fixture-remove.log" 2>&1 || true
        fi
        fx_switched=0
    fi
    if [ -n "${fx_dir:-}" ] && [ -d "$fx_dir" ]; then
        rm -rf "$fx_dir" 2>/dev/null || true
        fx_dir=''
    fi
}

bench_op() { # name timeout label command...
    local name=$1 tmo=$2 label=$3
    shift 3
    local log="$WORK/$name.log"
    local start end ms rc secs timing notes
    echo "== bench: $name: $*"
    start=$(now_ms)
    TERMUX_NIX_TIMING=1 timeout "$tmo" "$@" > "$log" 2>&1
    rc=$?
    end=$(now_ms)
    ms=$((end - start))
    secs=$(printf '%d.%03d' $((ms / 1000)) $((ms % 1000)))
    timing=$(grep -E '^timing: ' "$log" 2>/dev/null | tr '\n' ';' \
        | sed 's/;[[:space:]]*$//; s/;[[:space:]]*/; /g')
    notes="$label"
    if [ -n "$timing" ]; then
        echo "  $timing"
        notes="${notes:+$notes; }$timing"
    fi
    if [ "$rc" -eq 0 ]; then
        echo "  rc=0 ${secs}s"
    else
        echo "  rc=$rc ${secs}s (FAIL)"
        tail -n 15 "$log" | sed 's/^/    | /'
        FAIL=$((FAIL + 1))
        notes="rc=$rc${notes:+; $notes}"
    fi
    record_tsv "$name" "$secs" "$notes"
    return "$rc"
}

verify_out() { # desc pattern timeout command...
    local desc=$1 pat=$2 t=$3
    shift 3
    local out rc
    out=$(timeout "$t" "$@" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -qF -- "$pat"; then
        echo "PASS: $desc"
    else
        echo "FAIL: $desc (rc=$rc, se esperaba '$pat')"
        printf '%s\n' "$out" | tail -n 8 | sed 's/^/    | /'
        FAIL=$((FAIL + 1))
    fi
}

verify_cmd() { # desc timeout command...
    local desc=$1 t=$2
    shift 2
    if timeout "$t" "$@" >/dev/null 2>&1; then
        echo "PASS: $desc"
    else
        echo "FAIL: $desc (rc=$?)"
        FAIL=$((FAIL + 1))
    fi
}

verify_absent() { # desc bin
    local desc=$1 bin=$2
    hash -r 2>/dev/null || true
    if command -v "$bin" >/dev/null 2>&1 || [ -e "$PREFIX/bin/$bin" ] \
            || [ -L "$PREFIX/bin/$bin" ]; then
        echo "FAIL: $desc ($bin sigue presente)"
        FAIL=$((FAIL + 1))
    else
        echo "PASS: $desc"
    fi
}

pkg_has() { # name
    local out
    out=$(timeout 60 pkg list-installed 2>/dev/null) || return 1
    grep -Eq "(^|[[:space:]])$1(-|$)" <<< "$out"
}

echo "== benchmark Termux-Nix: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"
if command -v nix >/dev/null 2>&1; then
    echo "nix: $(timeout 30 nix --version 2>&1 | head -n1)"
fi
echo "tsv: $OUT_TSV"

# Precondición (no medida): dejar el perfil sin los paquetes de las pruebas si
# quedaron de una ejecución anterior en el mismo prefijo.
if timeout 60 pkg list-installed > "$WORK/precondition.log" 2>&1; then
    for p in hello ripgrep git; do
        if grep -Eq "(^|[[:space:]])$p(-|$)" "$WORK/precondition.log"; then
            echo "== precondición: retirando $p de una ejecución anterior"
            timeout 600 pkg remove "$p" >/dev/null 2>&1 || true
        fi
    done
else
    echo "AVISO: no se pudo leer pkg list-installed en la precondición"
fi

bench_op "pkg_update" 600 "pkg update (firma/descarga catálogo)" pkg update
check_rc=$?
[ "$check_rc" -eq 0 ] || echo "AVISO: pkg update falló (rc=$check_rc); se continúa para medir el resto"

bench_op "pkg_install_hello_cold" 1200 \
    "cold: primera instalación de hello en el AVD" pkg install hello
verify_out "hello ejecuta" "Hello, world!" 60 hello

bench_op "pkg_install_ripgrep_cold" 1200 \
    "cold: primera instalación de ripgrep en el AVD" pkg install ripgrep
verify_cmd "ripgrep ejecuta" 60 rg --version

bench_op "pkg_install_git_deps_cold" 1200 \
    "cold: git (paquete con dependencias)" pkg install git
verify_out "git ejecuta" "git version" 60 git --version

bench_op "pkg_upgrade_noop" 600 "no-op: pkg upgrade sin cambios" pkg upgrade
bench_op "pkg_upgrade_noop_warm" 600 \
    "no-op caliente: pkg upgrade sin cambios (2ª medición)" pkg upgrade
bench_op "resolve_flake_hello" 600 \
    "resolución caliente del flake termux#hello (sin descarga)" \
    nix build --no-link --print-out-paths termux#hello

bench_op "pkg_reinstall_hello" 900 "reinstall: pkg reinstall hello" pkg reinstall hello
verify_out "hello ejecuta tras reinstall" "Hello, world!" 60 hello

bench_op "pkg_remove_ripgrep" 900 "remove: pkg remove ripgrep" pkg remove ripgrep
verify_absent "rg ausente tras pkg remove" rg

bench_op "pkg_install_ripgrep_warm" 1200 \
    "warm: reinstalación de ripgrep tras remove (mismo store/narinfo)" pkg install ripgrep
verify_cmd "ripgrep ejecuta tras reinstall warm" 60 rg --version

bench_op "pkg_remove_hello" 900 "remove: pkg remove hello" pkg remove hello
verify_absent "hello ausente tras pkg remove" hello

bench_op "pkg_rollback" 900 \
    "rollback/activación de generación existente: pkg rollback restaura hello" pkg rollback
verify_out "hello ejecuta tras pkg rollback" "Hello, world!" 60 hello

# nix profile add equivalente a pkg: dejar ripgrep fuera del perfil primero
# (operación no medida) para medir la instalación desde el flake.
if timeout 120 pkg list-installed 2>/dev/null | grep -Eq '(^|[[:space:]])ripgrep(-|$)'; then
    echo "== preparación de nix profile add: retirando ripgrep del perfil"
    timeout 600 pkg remove ripgrep >/dev/null 2>&1 || true
fi
bench_op "nix_profile_add_ripgrep" 1200 \
    "instalación directa equivalente: nix profile add termux#ripgrep + activación" \
    nix profile add termux#ripgrep
verify_cmd "ripgrep ejecuta tras nix profile add" 60 rg --version

if command -v termux-nix >/dev/null 2>&1; then
    bench_op "activation_activate" 600 \
        "activación de la generación actual (motor termux-nix-activate)" \
        env TERMUX_NIX_NOOP_DEBUG=1 termux-nix activate --on-collision keep
    bench_op "activation_noop" 600 \
        "activación sin cambios 2ª vez (fast-path no-op con prefijo intacto)" \
        env TERMUX_NIX_NOOP_DEBUG=1 termux-nix activate --on-collision keep
else
    echo "SKIP: termux-nix no está en PATH; no se mide activation_activate"
fi

# --- Foco: perfil grande y paquete con muchos ficheros (neovim) -----------
# Preparación no medida: añadir paquetes pequeños disponibles que falten para
# que las transacciones medidas recorran un perfil realmente grande.
LARGE_REASON=''
LARGE_COUNT=0
large_pkgs=()
for p in jq nano tree zip unzip less patch which curl; do
    if ! pkg_has "$p"; then
        large_pkgs+=("$p")
    fi
done
if [ ${#large_pkgs[@]} -gt 0 ]; then
    echo "== preparación perfil grande: pkg install ${large_pkgs[*]} (no medida)"
    if ! timeout 1800 pkg install "${large_pkgs[@]}" \
            > "$WORK/large-profile-prep.log" 2>&1; then
        LARGE_REASON="no se pudo preparar el perfil grande (pkg install ${large_pkgs[*]})"
        tail -n 5 "$WORK/large-profile-prep.log" | sed 's/^/    | /'
    fi
fi
if timeout 60 pkg list-installed > "$WORK/large-profile-list.log" 2>&1; then
    LARGE_COUNT=$(wc -l < "$WORK/large-profile-list.log")
    LARGE_COUNT=${LARGE_COUNT//[[:space:]]/}
else
    LARGE_REASON=${LARGE_REASON:-"no se pudo leer pkg list-installed"}
fi
case "$LARGE_COUNT" in ''|*[!0-9]*) LARGE_COUNT=0 ;; esac
if [ -z "$LARGE_REASON" ] && [ "$LARGE_COUNT" -lt 5 ]; then
    LARGE_REASON="perfil insuficiente para benchmark grande ($LARGE_COUNT paquetes)"
fi
if [ -n "$LARGE_REASON" ]; then
    skip_bench "pkg_upgrade_noop_large_profile" "$LARGE_REASON"
else
    bench_op "pkg_upgrade_noop_large_profile" 600 \
        "no-op con perfil grande ($LARGE_COUNT paquetes)" pkg upgrade
fi

if [ -n "$LARGE_REASON" ]; then
    skip_bench "pkg_install_neovim_large_profile" "$LARGE_REASON"
    skip_bench "pkg_remove_neovim_large_profile" "$LARGE_REASON"
    skip_bench "pkg_rollback_large_profile" "$LARGE_REASON"
    skip_bench "activation_large_profile" "$LARGE_REASON"
elif ! catalog_has neovim; then
    skip_bench "pkg_install_neovim_large_profile" "neovim no está en el catálogo activo"
    skip_bench "pkg_remove_neovim_large_profile" "neovim no está en el catálogo activo"
    skip_bench "pkg_rollback_large_profile" "neovim no está en el catálogo activo"
    skip_bench "activation_large_profile" "neovim no está en el catálogo activo"
else
    bench_op "pkg_install_neovim_large_profile" 1800 \
        "cold: neovim (muchos ficheros) con perfil grande ($LARGE_COUNT paquetes)" \
        pkg install neovim
    verify_cmd "neovim ejecuta" 60 nvim --version
    if bench_op "pkg_remove_neovim_large_profile" 900 \
            "remove: neovim (muchos ficheros) con perfil grande" \
            pkg remove neovim; then
        bench_op "pkg_rollback_large_profile" 900 \
            "rollback: restaura neovim (generación grande existente)" pkg rollback
        verify_cmd "neovim ejecuta tras rollback (perfil grande)" 60 nvim --version
        if command -v termux-nix >/dev/null 2>&1; then
            bench_op "activation_large_profile" 600 \
                "activación sin cambios con perfil grande (fast-path no-op)" \
                env TERMUX_NIX_NOOP_DEBUG=1 termux-nix activate --on-collision keep
        else
            skip_bench "activation_large_profile" "termux-nix no está en PATH"
        fi
    else
        skip_bench "pkg_rollback_large_profile" "falló pkg remove neovim"
        skip_bench "activation_large_profile" "falló pkg remove neovim"
    fi
fi

# --- Foco: S2 rápido (si el flake publicado expone el atributo S2) --------
S2_ATTR=s2-ripgrep
if timeout 60 nix eval --raw "termux#${S2_ATTR}.name" \
        > "$WORK/s2-eval.log" 2>&1; then
    cat > "$WORK/s2-quick.sh" <<'S2SH'
set -euo pipefail
out=$(nix build --no-link --print-out-paths "termux#s2-ripgrep" 2>/dev/null)
p=$(printf '%s\n' "$out" | tail -n 1)
bin=''
for cand in "$p/bin/rg" "$p/bin/ripgrep"; do
    if [ -x "$cand" ]; then bin=$cand; break; fi
done
[ -n "$bin" ] || exit 111
printf '%s\n' "$bin" > "$1"
env -i PATH=/system/bin "$bin" --version >/dev/null
S2SH
    if bench_op "s2_ripgrep_build_run" 900 \
            "S2 rápido: resolver termux#s2-ripgrep y ejecutar autónomo (env -i PATH=/system/bin)" \
            bash "$WORK/s2-quick.sh" "$WORK/s2-ripgrep-bin"; then
        if [ -s "$WORK/s2-ripgrep-bin" ]; then
            verify_out "s2-ripgrep autónomo ejecuta" "ripgrep" 60 \
                env -i PATH=/system/bin "$(cat "$WORK/s2-ripgrep-bin")" --version
        fi
    fi
else
    skip_bench "s2_ripgrep_build_run" \
        "termux#${S2_ATTR} no expuesto en el flake publicado"
fi

# --- Foco: upgrade real v1->v2 y rollback con fixture local ---------------
orig_current=$(readlink "$PREFIX/nix/etc/current" 2>/dev/null || true)
orig_snapshot=$(readlink -f "$PREFIX/nix/etc/current" 2>/dev/null || true)
fixture_reason=''
fx_dir=''
fx_switched=0
trap 'bench_fixture_restore' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
if [ -z "$orig_current" ] || [ -z "$orig_snapshot" ] \
        || [ ! -f "$orig_snapshot/catalog.tsv" ] \
        || [ ! -f "$orig_snapshot/termux-flake/flake.nix" ]; then
    fixture_reason="snapshot current original ausente"
else
    sys="$(uname -m)-android"
    build_bash=''
    coreutils_bin=''
    build_out=''
    if build_out=$(timeout 300 nix build --no-link --print-out-paths \
            termux#bash termux#coreutils 2>/dev/null); then
        while IFS= read -r bp; do
            [ -n "$bp" ] || continue
            case "${bp##*/}" in
                *-bash-*) build_bash="$bp/bin/bash" ;;
                *-coreutils-*) coreutils_bin="$bp/bin" ;;
            esac
        done <<< "$build_out"
    fi
    if [ ! -x "$build_bash" ] || [ ! -x "$coreutils_bin/mkdir" ]; then
        fixture_reason="sin builder bash/coreutils del store"
    fi
fi
if [ -z "$fixture_reason" ]; then
    fx_dir=$(mktemp -d "$WORK/fixture.XXXXXX") || {
        fixture_reason="no se pudo crear directorio temporal del fixture"
        fx_dir=''
    }
fi
if [ -z "$fixture_reason" ]; then
    snap1="$fx_dir/snap1"
    snap2="$fx_dir/snap2"
    bench_fx_write_flake "$snap1/termux-flake" "$sys" "1.0" \
        "$build_bash" "$coreutils_bin" "$orig_snapshot/termux-flake"
    bench_fx_write_flake "$snap2/termux-flake" "$sys" "2.0" \
        "$build_bash" "$coreutils_bin" "$orig_snapshot/termux-flake"
    foo_v1=''
    foo_v2=''
    if ! foo_v1=$(timeout 900 nix build --no-link --print-out-paths \
            "path:$snap1/termux-flake#foo" 2>"$fx_dir/build-v1.err"); then
        fixture_reason="build fixture v1 falló"
        tail -n 5 "$fx_dir/build-v1.err" | sed 's/^/    | /'
    else
        foo_v1=$(printf '%s\n' "$foo_v1" | tail -n 1)
    fi
    if [ -z "$fixture_reason" ]; then
        if ! foo_v2=$(timeout 900 nix build --no-link --print-out-paths \
                "path:$snap2/termux-flake#foo" 2>"$fx_dir/build-v2.err"); then
            fixture_reason="build fixture v2 falló"
            tail -n 5 "$fx_dir/build-v2.err" | sed 's/^/    | /'
        else
            foo_v2=$(printf '%s\n' "$foo_v2" | tail -n 1)
        fi
    fi
    if [ -z "$fixture_reason" ]; then
        dep_v1=''
        dep_v2=''
        dep_v1=$(head -n 1 "$foo_v1/etc/foo.dep" 2>/dev/null || true)
        dep_v2=$(head -n 1 "$foo_v2/etc/foo.dep" 2>/dev/null || true)
        if [ -z "$dep_v1" ] || [ -z "$dep_v2" ]; then
            fixture_reason="fixture foo sin dependencia foo-dep"
        else
            bench_fx_write_snapshot "$snap1" "$orig_snapshot/catalog.tsv" \
                "foo" "1.0" "$foo_v1" "foo-dep" "1.0" "$dep_v1"
            bench_fx_write_snapshot "$snap2" "$orig_snapshot/catalog.tsv" \
                "foo" "2.0" "$foo_v2" "foo-dep" "1.0" "$dep_v2"
        fi
    fi
fi
if [ -n "$fixture_reason" ]; then
    skip_bench "pkg_upgrade_real_fixture" "$fixture_reason"
    skip_bench "pkg_rollback_fixture" "$fixture_reason"
else
    if bench_fx_set_current "$snap1"; then
        fx_switched=1
        echo "== preparación fixture: pkg install foo (v1, no medida)"
        if timeout 900 pkg install foo > "$WORK/fixture-install.log" 2>&1; then
            if bench_fx_set_current "$snap2"; then
                if bench_op "pkg_upgrade_real_fixture" 900 \
                        "upgrade real v1->v2 (fixture local foo + conffile)" \
                        pkg upgrade; then
                    verify_out "foo v2 ejecuta tras upgrade real" "foo-2" 60 foo
                fi
                if bench_op "pkg_rollback_fixture" 900 \
                        "rollback real v2->v1 (fixture local foo)" \
                        pkg rollback; then
                    verify_out "foo v1 ejecuta tras rollback real" "foo-1" 60 foo
                fi
            else
                skip_bench "pkg_upgrade_real_fixture" "no se pudo activar snapshot v2"
                skip_bench "pkg_rollback_fixture" "no se pudo activar snapshot v2"
            fi
        else
            skip_bench "pkg_upgrade_real_fixture" "no se pudo instalar fixture foo v1"
            skip_bench "pkg_rollback_fixture" "no se pudo instalar fixture foo v1"
            tail -n 5 "$WORK/fixture-install.log" | sed 's/^/    | /'
        fi
    else
        skip_bench "pkg_upgrade_real_fixture" "no se pudo activar snapshot v1"
        skip_bench "pkg_rollback_fixture" "no se pudo activar snapshot v1"
    fi
fi
bench_fixture_restore

bench_op "nix_store_gc" 1200 "nix store gc conservando raíces" nix store gc
verify_out "hello sigue ejecutando tras GC" "Hello, world!" 60 hello
verify_out "nix sigue ejecutando tras GC" "nix (Nix)" 60 nix --version

echo "== TSV (operation<TAB>seconds<TAB>notes)"
for line in "${TSV_LINES[@]}"; do
    printf '%s\n' "$line"
done
echo "== resumen"
printf '%-28s %10s  %s\n' "operation" "seconds" "notes"
for line in "${TSV_LINES[@]}"; do
    name=${line%%$'\t'*}
    rest=${line#*$'\t'}
    secs=${rest%%$'\t'*}
    notes=${rest#*$'\t'}
    printf '%-28s %10s  %s\n' "$name" "$secs" "$notes"
done
echo "tsv: $OUT_TSV"

if [ "$FAIL" -eq 0 ]; then
    echo "RESULTADO: BENCH OK"
    exit 0
fi
echo "RESULTADO: BENCH FAILS=$FAIL"
exit "$FAIL"
