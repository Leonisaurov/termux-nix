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
