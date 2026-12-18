#!/data/data/com.termux/files/usr/bin/bash
# Validación agrupada y reanudable de M13/M18 en teléfono físico aarch64
# (Termux oficial + bootstrap m18; incluye M13 pkg/nix profile, upgrade del
# perfil compartido, flake remoto firmado, caché firmada y tiempos).
#
# Se ejecuta DENTRO del dispositivo como uid de la app, sin root, sin
# `pm clear`, sin desinstalar Termux y sin tocar SELinux/seccomp:
#   bash dev/device-validate-m13.sh [--with-interrupt]
#
# Características:
#   - Una sola transacción agrupada; el script se re-ejecuta con `setsid` y
#     deja salida y log en disco ($HOME/m13-validate/validate.log). El usuario
#     puede desconectar el teléfono: al relanzar, los pasos ya completados se
#     saltan (SKIP por reanudación) y los incompletos se detectan/reintentan.
#   - Cada paso registra un marcador en $STATE_DIR/done; el estado se detecta
#     además sobre el perfil/PATH (idempotente y reanudable).
#   - Timeout en toda operación pkg/nix; no se ejecutan builds.
#   - Snapshot antes/después (uid, arch, SELinux, Seccomp, perfil, store).
#   - El test de interrupción (SIGKILL a `pkg install git`) es destructivo/
#     interrumpible y solo se ejecuta con --with-interrupt; sin la opción se
#     registra SKIP honesto.
#
# Variables de entorno:
#   TERMUX_HOME       HOME de Termux (default $HOME o /data/data/com.termux/files/home)
#   PREFIX            prefijo de Termux (default /data/data/com.termux/files/usr)
#   VALIDATE_LOG      log en disco (default $TERMUX_HOME/m13-validate/validate.log)
#   VALIDATE_STATE    estado/snapshots (default $TERMUX_HOME/m13-validate/state)
#   INTERRUPT_DELAY   segundos antes del SIGKILL (default 3)
#   M13_VALIDATE_DETACHED  interno (1 = ya re-ejecutado bajo setsid/log)
#
# Salida: PASS/FAIL/SKIP y "RESULTADO: FAILS=N"; exit code = FAILS.
# No usa rutas del host, ni root, ni `rm -rf`; solo `rm -f` de pid temporal.
set -uo pipefail

TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export HOME="$TERMUX_HOME"
export PREFIX

WITH_INTERRUPT=0
FORCE=0
LOG=${VALIDATE_LOG:-$TERMUX_HOME/m13-validate/validate.log}
STATE_DIR=${VALIDATE_STATE:-$TERMUX_HOME/m13-validate/state}
ORIG_ARGS=("$@")

usage() {
    sed -n '2,37p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        --with-interrupt) WITH_INTERRUPT=1; shift ;;
        --force) FORCE=1; shift ;;
        --log)
            [ $# -ge 2 ] || { echo "falta valor para --log" >&2; exit 2; }
            LOG=$2; shift 2 ;;
        --state-dir)
            [ $# -ge 2 ] || { echo "falta valor para --state-dir" >&2; exit 2; }
            STATE_DIR=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "argumento desconocido: $1" >&2; exit 2 ;;
    esac
done

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in
    /*) ;;
    *) SELF="$(pwd)/$SELF" ;;
esac

# Re-ejecución desacoplada bajo setsid con log append en disco. El proceso
# padre (adb/tx) puede desaparecer sin matar la validación.
if [ "${M13_VALIDATE_DETACHED:-0}" != 1 ]; then
    mkdir -p "$(dirname "$LOG")" "$STATE_DIR" 2>/dev/null || true
    if command -v setsid > /dev/null 2>&1; then
        exec env M13_VALIDATE_DETACHED=1 \
            HOME="$HOME" PREFIX="$PREFIX" TERMUX_HOME="$TERMUX_HOME" \
            VALIDATE_LOG="$LOG" VALIDATE_STATE="$STATE_DIR" \
            INTERRUPT_DELAY="${INTERRUPT_DELAY:-3}" \
            setsid "$PREFIX/bin/bash" "$SELF" "${ORIG_ARGS[@]}" >> "$LOG" 2>&1 < /dev/null
    else
        exec env M13_VALIDATE_DETACHED=1 \
            HOME="$HOME" PREFIX="$PREFIX" TERMUX_HOME="$TERMUX_HOME" \
            VALIDATE_LOG="$LOG" VALIDATE_STATE="$STATE_DIR" \
            INTERRUPT_DELAY="${INTERRUPT_DELAY:-3}" \
            "$PREFIX/bin/bash" "$SELF" "${ORIG_ARGS[@]}" >> "$LOG" 2>&1 < /dev/null
    fi
fi

mkdir -p "$STATE_DIR" 2>/dev/null || true
export PATH="$PREFIX/bin:/system/bin:/system/xbin:${PATH:-}"
export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
mkdir -p "$TMPDIR" 2>/dev/null || true

# Entorno Nix del prefijo (si no venía exportado por el login de Termux).
export NIX_STORE_DIR="${NIX_STORE_DIR:-$PREFIX/nix/store}"
export NIX_STATE_DIR="${NIX_STATE_DIR:-$PREFIX/nix/var/nix}"
export NIX_LOG_DIR="${NIX_LOG_DIR:-$PREFIX/nix/var/log/nix}"
if [ -d "$PREFIX/nix/etc" ]; then
    export NIX_CONF_DIR="${NIX_CONF_DIR:-$PREFIX/nix/etc}"
fi

PROFILE="$PREFIX/nix/var/nix/profiles/default"
ALT_PROFILE="$HOME/alt-profile"
DONE_FILE="$STATE_DIR/done"
INTERRUPT_DELAY=${INTERRUPT_DELAY:-3}
PID_FILE="$STATE_DIR/pid"

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() {
    printf 'FAIL: %s\n' "$1"
    if [ -n "${2:-}" ]; then printf '      %s\n' "$2"; fi
    FAIL=$((FAIL + 1))
}
skip() {
    printf 'SKIP: %s\n' "$1"
    if [ -n "${2:-}" ]; then printf '      motivo: %s\n' "$2"; fi
}
finish() {
    printf 'RESULTADO: FAILS=%s\n' "$FAIL"
    exit "$FAIL"
}

now_ms() {
    python3 -c 'import time; print(int(time.time() * 1000))'
}
record_timing() { # operation ms notes
    printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$STATE_DIR/timings.tsv"
}

printf '\n## inicio M13 %s pid=%s uid=%s arch=%s\n' \
    "$(date -u +%FT%TZ 2>/dev/null)" "$$" "$(id -u 2>/dev/null)" "$(uname -m 2>/dev/null)"
printf '%s\n' "$$" > "$PID_FILE" 2>/dev/null || true

touch "$DONE_FILE" 2>/dev/null || true
if [ "$FORCE" -eq 1 ]; then : > "$DONE_FILE"; fi
if [ ! -s "$STATE_DIR/timings.tsv" ] || [ "$FORCE" -eq 1 ]; then
    printf 'operation\tms\tnotes\n' > "$STATE_DIR/timings.tsv"
fi
step_done() { grep -qxF "$1" "$DONE_FILE" 2>/dev/null; }
mark_done() { printf '%s\n' "$1" >> "$DONE_FILE"; }
skip_done() { skip "$1 (reanudación: paso ya completado en ejecución previa)"; }

manager_value() {
    local f="$PREFIX/nix/var/lib/termux-nix/manager" tn=""
    if [ -f "$f" ]; then
        head -n 1 "$f" 2>/dev/null
        return 0
    fi
    if [ -x "$PREFIX/bin/termux-nix" ]; then
        tn="$PREFIX/bin/termux-nix"
    elif [ -x "$PREFIX/nix/bin/termux-nix" ]; then
        tn="$PREFIX/nix/bin/termux-nix"
    fi
    if [ -n "$tn" ]; then
        timeout 60 "$tn" status 2>/dev/null \
            | sed -n 's/^gestor:[[:space:]]*//p' | head -n 1
    fi
}

profile_has() { # pat [profile]
    local pat=$1 prof=${2:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, sys
pat = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for name, el in data.get("elements", {}).items():
    paths = el.get("storePaths", []) or []
    if pat in name or any(pat in p.rsplit("/", 1)[-1] for p in paths):
        sys.exit(0)
sys.exit(1)
' "$pat"
}

pkg_has() { # name
    # Captura la salida antes de grep: con pipefail, grep -q cierra el pipe
    # al primer match y pkg recibe SIGPIPE (rc=1) si aún le quedan líneas.
    local out
    out=$(timeout 60 pkg list-installed 2>/dev/null) || return 1
    grep -Eq "(^|[[:space:]])$1(-|$)" <<< "$out"
}

path_present() { [ -e "$1" ] || [ -L "$1" ]; }

hello_ok() {
    local out
    out=$(timeout 60 hello 2>&1) || return 1
    printf '%s' "$out" | grep -qF 'Hello, world!'
}

ripgrep_bin() {
    local c
    for c in rg ripgrep; do
        if command -v "$c" > /dev/null 2>&1; then
            command -v "$c"
            return 0
        fi
    done
    for c in "$PREFIX/bin/rg" "$PREFIX/bin/ripgrep"; do
        if [ -x "$c" ] || [ -L "$c" ]; then
            printf '%s\n' "$c"
            return 0
        fi
    done
    return 1
}

ripgrep_ok() {
    local bin out
    bin=$(ripgrep_bin 2>/dev/null) || return 1
    out=$(timeout 60 "$bin" --version 2>&1) || return 1
    printf '%s' "$out" | grep -qi 'ripgrep'
}

snapshot() { # salida
    local f=$1 selinux
    if command -v getenforce > /dev/null 2>&1; then
        selinux=$(getenforce 2>/dev/null)
    elif [ -r /sys/fs/selinux/enforce ]; then
        if [ "$(cat /sys/fs/selinux/enforce 2>/dev/null)" = 1 ]; then
            selinux=Enforcing
        else
            selinux=Permissive
        fi
    else
        selinux="(no disponible)"
    fi
    {
        printf 'timestamp=%s\n' "$(date -u +%FT%TZ 2>/dev/null)"
        printf 'uid=%s\n' "$(id -u 2>/dev/null)"
        printf 'arch=%s\n' "$(uname -m 2>/dev/null)"
        printf 'selinux=%s\n' "$selinux"
        printf 'seccomp=%s\n' "$(awk -F: '/^Seccomp:/{gsub(/[ \t]/,"",$2); print $2}' /proc/self/status 2>/dev/null)"
        printf 'nix=%s\n' "$(timeout 60 nix --version 2>/dev/null | head -n 1)"
        printf 'manager=%s\n' "$(manager_value)"
        printf 'profile_json_sha=%s\n' "$(timeout 60 nix profile list --profile "$PROFILE" --json 2>/dev/null | sha256sum 2>/dev/null | cut -d' ' -f1)"
        printf 'store_size=%s\n' "$(timeout 60 du -sh "$PREFIX/nix/store" 2>/dev/null | cut -f 1)"
        printf 'pkg_installed:\n'
        timeout 60 pkg list-installed 2>/dev/null | sort
    } > "$f" 2>&1
}

# ---------------------------------------------------------------------------
# Contexto e invariantes (siempre se verifican para que el log sea completo)
# ---------------------------------------------------------------------------
uid=$(id -u 2>/dev/null || true)
if [ -n "$uid" ] && [ "$uid" != 0 ]; then
    ok "uid de app (uid=$uid)"
else
    bad "uid inesperado ('${uid:-vacío}'); debe ser la app sin root"
fi

arch=$(uname -m 2>/dev/null || true)
if [ "$arch" = aarch64 ]; then
    ok "arquitectura aarch64"
else
    bad "arquitectura '$arch' (se espera aarch64 de teléfono físico)"
fi

selinux=""
if command -v getenforce > /dev/null 2>&1; then
    selinux=$(getenforce 2>/dev/null || true)
elif [ -r /sys/fs/selinux/enforce ]; then
    if [ "$(cat /sys/fs/selinux/enforce 2>/dev/null)" = 1 ]; then
        selinux=Enforcing
    else
        selinux=Permissive
    fi
fi
if [ -z "$selinux" ]; then
    skip "SELinux" "getenforce y /sys/fs/selinux/enforce no disponibles"
elif [ "$selinux" = Enforcing ]; then
    ok "SELinux Enforcing"
else
    bad "SELinux $selinux (se espera Enforcing)"
fi

seccomp=$(awk -F: '/^Seccomp:/{gsub(/[ \t]/,"",$2); print $2}' /proc/self/status 2>/dev/null || true)
if [ -z "$seccomp" ]; then
    skip "Seccomp" "/proc/self/status sin campo Seccomp"
elif [ "$seccomp" = 2 ]; then
    ok "Seccomp: 2"
else
    bad "Seccomp: $seccomp (se espera 2)"
fi

nix_out=$(timeout 60 nix --version 2>&1 || true)
if printf '%s' "$nix_out" | grep -q 'nix (Nix)'; then
    ok "nix --version ($(printf '%s' "$nix_out" | head -n 1))"
else
    bad "nix --version ('$nix_out')"
    snapshot "$STATE_DIR/snapshot-after.txt"
    finish
fi

mgr=$(manager_value 2>/dev/null || true)
if [ "$mgr" = nix ]; then
    ok "prefijo Nix activo (manager=nix)"
elif [ -z "$mgr" ]; then
    skip "manager=nix" "termux-nix y archivo manager ausentes"
else
    bad "manager='$mgr' (se espera nix)"
fi

pkg_path=$(command -v pkg 2>/dev/null || true)
if [ "$pkg_path" = "$PREFIX/bin/pkg" ]; then
    ok "pkg resuelve al shim $PREFIX/bin/pkg"
elif [ -x "$PREFIX/bin/pkg" ]; then
    skip "pkg shim" "command -v pkg='${pkg_path:-vacío}' (existe $PREFIX/bin/pkg)"
else
    bad "bin/pkg ausente en $PREFIX"
fi

if [ ! -s "$STATE_DIR/snapshot-before.txt" ] || [ "$FORCE" -eq 1 ]; then
    snapshot "$STATE_DIR/snapshot-before.txt"
fi
if [ -s "$STATE_DIR/snapshot-before.txt" ]; then
    ok "snapshot antes: $STATE_DIR/snapshot-before.txt"
else
    bad "no se pudo escribir snapshot antes"
fi

# ---------------------------------------------------------------------------
# Identidad del bootstrap m18 y enlace ~/.nix-profile -> perfil compartido
# ---------------------------------------------------------------------------
if step_done "m18-bootstrap"; then
    skip_done "bootstrap m18 (sha256 del artefacto y ~/.nix-profile)"
else
    f0=$FAIL
    swap_journal="$PREFIX/nix/var/lib/termux-nix/bootstrap-swap.tsv"
    artifact_sha=$(sed -n 's/^artifact_sha256=//p' "$swap_journal" 2>/dev/null | tail -n 1)
    want_sha=${M18_EXPECT_SHA256:-2d9bb67ea29fcc5d23a2048b787dde27f5d6f432544f128062ab3e5749921094}
    if [ "$artifact_sha" = "$want_sha" ]; then
        ok "bootstrap m18: artifact_sha256=$artifact_sha"
    else
        bad "bootstrap artifact_sha256='${artifact_sha:-?}' (se espera m18 $want_sha)"
    fi
    link_target=$(readlink "$HOME/.nix-profile" 2>/dev/null || true)
    if [ "$link_target" = "$PROFILE" ]; then
        ok "~/.nix-profile apunta al perfil compartido ($PROFILE)"
    else
        bad "~/.nix-profile='${link_target:-?}' (se espera $PROFILE)"
    fi
    if [ -s "$PREFIX/nix/etc/catalog-metadata.pub.pem" ]; then
        ok "clave pública de metadatos presente en el prefijo"
    else
        bad "falta $PREFIX/nix/etc/catalog-metadata.pub.pem"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "m18-bootstrap"
fi

# ---------------------------------------------------------------------------
# pkg update / pkg install hello / perfil compartido
# ---------------------------------------------------------------------------
if step_done "pkg-update"; then
    skip_done "pkg update"
else
    t0=$(now_ms)
    yes | timeout 900 pkg update
    rc=${PIPESTATUS[1]}
    record_timing pkg_update "$(( $(now_ms) - t0 ))" "rc=$rc"
    if [ "$rc" -eq 0 ]; then
        ok "pkg update (rc=0)"
        mark_done "pkg-update"
    else
        bad "pkg update (rc=$rc)"
    fi
fi

if step_done "pkg-install-hello"; then
    skip_done "pkg install hello + ejecución"
else
    f0=$FAIL
    t0=$(now_ms)
    timeout 1800 pkg install hello
    rc=$?
    record_timing pkg_install_hello_cold "$(( $(now_ms) - t0 ))" "rc=$rc"
    if [ "$rc" -ne 0 ]; then
        bad "pkg install hello (rc=$rc)"
    else
        ok "pkg install hello"
    fi
    if hello_ok; then
        ok "hello ejecuta (Hello, world!)"
    else
        bad "hello no ejecuta tras pkg install"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-install-hello"
fi

if step_done "profile-list-hello"; then
    skip_done "nix profile list / --json compartido"
else
    f0=$FAIL
    out=$(timeout 60 nix profile list 2>&1 || true)
    if printf '%s' "$out" | grep -qi 'hello'; then
        ok "nix profile list (sin --profile) muestra hello"
    else
        bad "nix profile list no muestra hello"
    fi
    if timeout 60 nix profile list --json > "$STATE_DIR/profile.json" 2>>"$LOG" \
            && python3 - "$STATE_DIR/profile.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
els = data.get("elements", {})
if not isinstance(els, dict):
    raise SystemExit("elements no es dict")
found = False
for name, el in els.items():
    paths = el.get("storePaths", []) or []
    if "hello" in name or any("-hello-" in p.rsplit("/", 1)[-1] for p in paths):
        found = True
        break
if not found:
    raise SystemExit(f"hello ausente de {list(els)}")
PY
    then
        ok "nix profile list --json válido e incluye hello"
    else
        bad "nix profile list --json inválido o sin hello"
    fi
    if profile_has '-hello-' "$PROFILE"; then
        ok "nix profile --profile $PROFILE contiene hello (perfil compartido)"
    else
        bad "perfil por defecto $PROFILE sin hello"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "profile-list-hello"
fi

# ---------------------------------------------------------------------------
# pkg remove / pkg rollback cruzados con nix profile
# ---------------------------------------------------------------------------
if step_done "pkg-remove-hello"; then
    skip_done "pkg remove hello"
else
    f0=$FAIL
    if ! profile_has '-hello-' && ! pkg_has hello && ! path_present "$PREFIX/bin/hello"; then
        ok "hello ya ausente (estado de reanudación)"
    else
        timeout 900 pkg remove hello
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "pkg remove hello (rc=$rc)"
        else
            ok "pkg remove hello"
        fi
        hash -r 2>/dev/null || true
        if pkg_has hello || profile_has '-hello-' || path_present "$PREFIX/bin/hello"; then
            bad "hello sigue presente tras pkg remove"
        else
            ok "hello ausente del perfil, pkg y PATH tras pkg remove"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-remove-hello"
fi

if step_done "pkg-rollback-hello"; then
    skip_done "pkg rollback"
else
    f0=$FAIL
    if profile_has '-hello-' && pkg_has hello && hello_ok; then
        ok "hello ya restaurado (estado de reanudación)"
    else
        timeout 900 pkg rollback
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "pkg rollback (rc=$rc)"
        else
            ok "pkg rollback"
        fi
        hash -r 2>/dev/null || true
        if profile_has '-hello-' && pkg_has hello; then
            ok "hello vuelve al perfil y a pkg list-installed"
        else
            bad "hello no vuelve al perfil tras pkg rollback"
        fi
        if hello_ok; then
            ok "hello ejecuta tras pkg rollback"
        else
            bad "hello no ejecuta tras pkg rollback"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-rollback-hello"
fi

# ---------------------------------------------------------------------------
# nix profile add / remove / rollback termux#ripgrep (ejecución inmediata)
# ---------------------------------------------------------------------------
if step_done "nix-add-ripgrep"; then
    skip_done "nix profile add termux#ripgrep + ejecución inmediata"
else
    f0=$FAIL
    if profile_has '-ripgrep-'; then
        hash -r 2>/dev/null || true
        if ripgrep_ok; then
            ok "ripgrep ya presente en el perfil y ejecuta (reanudación)"
        else
            bad "ripgrep está en el perfil pero no ejecuta en PATH"
        fi
    else
        t0=$(now_ms)
        timeout 1800 nix profile add termux#ripgrep
        rc=$?
        record_timing nix_profile_add_ripgrep "$(( $(now_ms) - t0 ))" "rc=$rc"
        if [ "$rc" -ne 0 ]; then
            bad "nix profile add termux#ripgrep (rc=$rc)"
        else
            ok "nix profile add termux#ripgrep"
        fi
        hash -r 2>/dev/null || true
        if ripgrep_ok; then
            ok "ripgrep ejecuta inmediatamente en la misma sesión"
        else
            bad "ripgrep no ejecuta inmediatamente tras nix profile add"
        fi
        if pkg_has ripgrep; then
            ok "pkg list-installed muestra ripgrep tras nix profile add"
        else
            bad "pkg list-installed no muestra ripgrep"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "nix-add-ripgrep"
fi

if step_done "nix-remove-ripgrep"; then
    skip_done "nix profile remove ripgrep"
else
    f0=$FAIL
    if ! profile_has '-ripgrep-'; then
        hash -r 2>/dev/null || true
        if ripgrep_ok || path_present "$PREFIX/bin/rg" || path_present "$PREFIX/bin/ripgrep"; then
            bad "ripgrep ausente del perfil pero el binario sigue presente"
        else
            ok "ripgrep ya ausente (estado de reanudación)"
        fi
    else
        sel_file="$STATE_DIR/ripgrep-selectors.txt"
        timeout 60 nix profile list --json > "$STATE_DIR/profile.json" 2>>"$LOG"
        python3 - "$STATE_DIR/profile.json" > "$sel_file" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
cands = []
for name, el in data.get("elements", {}).items():
    paths = el.get("storePaths", []) or []
    bases = [p.rsplit("/", 1)[-1] for p in paths]
    if "ripgrep" in name or any("-ripgrep-" in b or "ripgrep" in b for b in bases):
        if name and name not in cands:
            cands.append(name)
        for p, b in zip(paths, bases):
            if ("ripgrep" in b) and p not in cands:
                cands.append(p)
print("\n".join(cands))
PY
        removed=0
        if [ -s "$sel_file" ]; then
            while IFS= read -r cand; do
                [ -n "$cand" ] || continue
                if timeout 900 nix profile remove "$cand"; then
                    removed=1
                    break
                fi
            done < "$sel_file"
        fi
        if [ "$removed" -eq 1 ]; then
            ok "nix profile remove ripgrep"
        else
            bad "nix profile remove ripgrep (sin selector válido o falló)"
        fi
        hash -r 2>/dev/null || true
        if profile_has '-ripgrep-' || pkg_has ripgrep \
                || path_present "$PREFIX/bin/rg" || path_present "$PREFIX/bin/ripgrep" \
                || ripgrep_ok; then
            bad "ripgrep sigue presente tras nix profile remove"
        else
            ok "ripgrep ausente del perfil, pkg y PATH tras nix profile remove"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "nix-remove-ripgrep"
fi

if step_done "nix-rollback-ripgrep"; then
    skip_done "nix profile rollback (ripgrep)"
else
    f0=$FAIL
    if profile_has '-ripgrep-' && ripgrep_ok; then
        ok "ripgrep ya restaurado (estado de reanudación)"
    else
        timeout 900 nix profile rollback
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "nix profile rollback (rc=$rc)"
        else
            ok "nix profile rollback"
        fi
        hash -r 2>/dev/null || true
        if profile_has '-ripgrep-' && ripgrep_ok; then
            ok "ripgrep vuelve al perfil y ejecuta tras nix profile rollback"
        else
            bad "ripgrep no vuelve/ejecuta tras nix profile rollback"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "nix-rollback-ripgrep"
fi

if step_done "pkg-remove-ripgrep"; then
    skip_done "pkg remove ripgrep"
else
    f0=$FAIL
    hash -r 2>/dev/null || true
    if ! profile_has '-ripgrep-' && ! pkg_has ripgrep && ! ripgrep_ok \
            && ! path_present "$PREFIX/bin/rg" && ! path_present "$PREFIX/bin/ripgrep"; then
        ok "ripgrep ya ausente (estado de reanudación)"
    else
        timeout 900 pkg remove ripgrep
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "pkg remove ripgrep (rc=$rc)"
        else
            ok "pkg remove ripgrep"
        fi
        hash -r 2>/dev/null || true
        if profile_has '-ripgrep-' || pkg_has ripgrep \
                || path_present "$PREFIX/bin/rg" || path_present "$PREFIX/bin/ripgrep" \
                || ripgrep_ok; then
            bad "ripgrep sigue presente tras pkg remove"
        else
            ok "ripgrep ausente del perfil, pkg y PATH tras pkg remove"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-remove-ripgrep"
fi

if step_done "pkg-rollback-ripgrep"; then
    skip_done "pkg rollback (ripgrep)"
else
    f0=$FAIL
    if profile_has '-ripgrep-' && pkg_has ripgrep && ripgrep_ok; then
        ok "ripgrep ya restaurado (estado de reanudación)"
    else
        timeout 900 pkg rollback
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "pkg rollback (ripgrep) (rc=$rc)"
        else
            ok "pkg rollback (ripgrep)"
        fi
        hash -r 2>/dev/null || true
        if profile_has '-ripgrep-' && pkg_has ripgrep && ripgrep_ok; then
            ok "ripgrep vuelve al perfil, pkg y ejecuta tras pkg rollback"
        else
            bad "ripgrep no vuelve/ejecuta tras pkg rollback"
        fi
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-rollback-ripgrep"
fi

# ---------------------------------------------------------------------------
# pkg upgrade (no-op) / perfil adicional / GC conservando lo instalado
# ---------------------------------------------------------------------------
if step_done "pkg-upgrade"; then
    skip_done "pkg upgrade"
else
    f0=$FAIL
    t0=$(now_ms)
    timeout 900 pkg upgrade
    rc=$?
    record_timing pkg_upgrade_noop "$(( $(now_ms) - t0 ))" "rc=$rc"
    if [ "$rc" -ne 0 ]; then
        bad "pkg upgrade (rc=$rc)"
    else
        ok "pkg upgrade (rc=0)"
    fi
    if hello_ok; then
        ok "hello sigue ejecutando tras pkg upgrade"
    else
        bad "hello no ejecuta tras pkg upgrade"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "pkg-upgrade"
fi

if step_done "alt-profile"; then
    skip_done "perfil adicional"
else
    f0=$FAIL
    alt_before="$STATE_DIR/alt-main-before.txt"
    if [ "$FORCE" -eq 1 ] || [ ! -s "$alt_before" ]; then
        {
            printf 'link=%s\n' "$(readlink "$PROFILE" 2>/dev/null || true)"
            printf 'json=%s\n' "$(timeout 60 nix profile list --profile "$PROFILE" --json 2>/dev/null | sha256sum | cut -d' ' -f1)"
            printf 'hello=%s\n' "$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)"
        } > "$alt_before"
    fi
    main_link_before=$(sed -n 's/^link=//p' "$alt_before" | head -n 1)
    main_json_before=$(sed -n 's/^json=//p' "$alt_before" | head -n 1)
    hello_link_before=$(sed -n 's/^hello=//p' "$alt_before" | head -n 1)
    if profile_has '-hello-' "$ALT_PROFILE"; then
        ok "perfil adicional ya contiene hello (reanudación)"
    else
        timeout 1800 nix profile add --profile "$ALT_PROFILE" termux#hello
        rc=$?
        if [ "$rc" -ne 0 ]; then
            bad "nix profile add --profile $ALT_PROFILE termux#hello (rc=$rc)"
        else
            ok "nix profile add --profile $ALT_PROFILE termux#hello"
        fi
    fi
    if profile_has '-hello-' "$ALT_PROFILE"; then
        ok "perfil adicional contiene hello"
    else
        bad "perfil adicional sin hello"
    fi
    if out=$(timeout 60 "$ALT_PROFILE/bin/hello" 2>&1) \
            && printf '%s' "$out" | grep -qF 'Hello, world!'; then
        ok "hello del perfil adicional ejecuta"
    else
        bad "hello del perfil adicional no ejecuta"
    fi
    main_link_after=$(readlink "$PROFILE" 2>/dev/null || true)
    main_json_after=$(timeout 60 nix profile list --profile "$PROFILE" --json 2>/dev/null | sha256sum | cut -d' ' -f1)
    hello_link_after=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    if [ "$main_link_before" = "$main_link_after" ] \
            && [ "$main_json_before" = "$main_json_after" ] \
            && [ "$hello_link_before" = "$hello_link_after" ]; then
        ok "perfil adicional no altera el perfil principal ni \$PREFIX"
    else
        bad "perfil adicional alteró el perfil principal o \$PREFIX"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "alt-profile"
fi

if step_done "store-gc"; then
    skip_done "nix store gc conservando lo instalado"
else
    f0=$FAIL
    hello_store_dir=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    if [ -n "$hello_store_dir" ]; then
        hello_store_dir=$(dirname "$(dirname "$hello_store_dir")")
    fi
    t0=$(now_ms)
    timeout 1200 nix store gc
    rc=$?
    record_timing nix_store_gc "$(( $(now_ms) - t0 ))" "rc=$rc"
    if [ "$rc" -ne 0 ]; then
        bad "nix store gc (rc=$rc)"
    else
        ok "nix store gc"
    fi
    hash -r 2>/dev/null || true
    if [ -n "$hello_store_dir" ] && [ -x "$hello_store_dir/bin/hello" ]; then
        ok "hello raíz conservado tras nix store gc"
    else
        bad "hello raíz borrado por nix store gc"
    fi
    if hello_ok; then
        ok "hello ejecuta tras nix store gc"
    else
        bad "hello no ejecuta tras nix store gc"
    fi
    if ripgrep_ok; then
        ok "ripgrep ejecuta tras nix store gc"
    else
        bad "ripgrep no ejecuta tras nix store gc"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "store-gc"
fi

# ---------------------------------------------------------------------------
# M18: nix profile upgrade sobre el perfil compartido por defecto
# ---------------------------------------------------------------------------
if step_done "nix-profile-upgrade"; then
    skip_done "nix profile upgrade --all en perfil compartido por defecto"
else
    f0=$FAIL
    gen_before=$(readlink -f "$PROFILE" 2>/dev/null || true)
    t0=$(now_ms)
    out=$(timeout 900 nix profile upgrade --all 2>&1)
    rc=$?
    record_timing nix_profile_upgrade_shared "$(( $(now_ms) - t0 ))" "rc=$rc"
    if [ "$rc" -eq 0 ]; then
        ok "nix profile upgrade --all sobre el perfil compartido por defecto (rc=0)"
        if printf '%s\n' "$out" | grep -q 'No packages to upgrade'; then
            ok "nix profile upgrade --all: sin actualizaciones pendientes (no-op coherente)"
        else
            ok "nix profile upgrade --all: salida sin error (actualizadas o al día)"
        fi
    else
        bad "nix profile upgrade --all sobre el perfil compartido (rc=$rc)"
        printf '%s\n' "$out" | tail -n 8
    fi
    if timeout 60 nix profile list --json > "$STATE_DIR/profile-upgrade.json" 2>>"$LOG" \
            && python3 - "$STATE_DIR/profile-upgrade.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
els = data.get("elements", {})
if not isinstance(els, dict) or not els:
    raise SystemExit("elements vacío o inválido")
PY
    then
        ok "nix profile list --json válido tras nix profile upgrade --all"
    else
        bad "nix profile list --json inválido tras nix profile upgrade --all"
    fi
    if hello_ok; then
        ok "hello ejecuta tras nix profile upgrade --all"
    else
        bad "hello no ejecuta tras nix profile upgrade --all"
    fi
    if ripgrep_ok; then
        ok "ripgrep ejecuta tras nix profile upgrade --all"
    else
        bad "ripgrep no ejecuta tras nix profile upgrade --all"
    fi
    gen_after=$(readlink -f "$PROFILE" 2>/dev/null || true)
    if [ -n "$gen_before" ] && [ -n "$gen_after" ]; then
        ok "generación del perfil compartido legible tras upgrade ($(basename "$gen_before") -> $(basename "$gen_after"))"
    else
        bad "no se pudo resolver la generación del perfil compartido"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "nix-profile-upgrade"
fi

# ---------------------------------------------------------------------------
# M18: caché firmada (require-sigs + verificación de firma de paquetes)
# ---------------------------------------------------------------------------
if step_done "signed-cache"; then
    skip_done "caché firmada de hello/ripgrep"
else
    f0=$FAIL
    hello_link=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    hello_pkg=${hello_link%/bin/*}
    if [ -n "$hello_link" ] && [ -d "$hello_pkg" ]; then
        if out=$(timeout 120 nix store verify --sigs-needed 1 "$hello_pkg" 2>&1); then
            ok "firma de caché verificada para hello ($hello_pkg)"
        else
            bad "firma de caché inválida para hello ($hello_pkg)"
            printf '%s\n' "$out" | tail -n 5
        fi
    else
        bad "no se encontró el store path de hello para verificar firma"
    fi
    rg_link=$(readlink -f "$PREFIX/bin/rg" 2>/dev/null || true)
    if [ -z "$rg_link" ]; then
        rg_link=$(readlink -f "$PREFIX/bin/ripgrep" 2>/dev/null || true)
    fi
    rg_pkg=${rg_link%/bin/*}
    if [ -n "$rg_link" ] && [ -d "$rg_pkg" ]; then
        if out=$(timeout 120 nix store verify --sigs-needed 1 "$rg_pkg" 2>&1); then
            ok "firma de caché verificada para ripgrep ($rg_pkg)"
        else
            bad "firma de caché inválida para ripgrep ($rg_pkg)"
            printf '%s\n' "$out" | tail -n 5
        fi
    else
        bad "no se encontró el store path de ripgrep para verificar firma"
    fi
    if timeout 30 nix config show require-sigs 2>/dev/null \
            | grep -Eq '(^|[[:space:]])(true|1)([[:space:]]|$)'; then
        ok "require-sigs activo en nix.conf"
    else
        bad "require-sigs no está activo en nix.conf"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "signed-cache"
fi

# ---------------------------------------------------------------------------
# M18: flake remoto publicado (tarball+https) y sustitución desde caché firmada
# ---------------------------------------------------------------------------
if step_done "remote-flake"; then
    skip_done "flake remoto publicado + caché firmada"
else
    f0=$FAIL
    arch_name=$(uname -m)
    pages_base=${M18_PAGES_BASE:-https://leonisaurov.github.io/termux-nix/cache}
    remote_url="tarball+${pages_base}/${arch_name}/termux-flake.tar.gz"
    meta_json="$STATE_DIR/remote-flake-meta.json"
    t0=$(now_ms)
    if timeout 300 nix flake metadata --json "$remote_url" \
            > "$meta_json" 2> "$STATE_DIR/remote-flake-meta.err"; then
        if python3 - "$meta_json" "$PREFIX/nix/store" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
path = data.get("path", "")
if not isinstance(path, str) or not path.startswith(sys.argv[2].rstrip("/") + "/"):
    raise SystemExit(f"path del flake fuera del store: {path!r}")
locked = data.get("locked") or {}
if locked.get("type") != "tarball" or not str(locked.get("url", "")).startswith("https://"):
    raise SystemExit(f"lock remoto no es tarball+https: {locked!r}")
if not str(locked.get("narHash", "")).startswith("sha256-"):
    raise SystemExit("falta narHash en el lock remoto")
PY
        then
            ok "flake remoto resuelto por tarball+https con narHash ($remote_url)"
        else
            bad "metadatos del flake remoto inválidos"
            tail -n 5 "$STATE_DIR/remote-flake-meta.err"
        fi
    else
        bad "nix flake metadata del flake remoto falló ($remote_url)"
        tail -n 8 "$STATE_DIR/remote-flake-meta.err"
    fi
    record_timing remote_flake_metadata "$(( $(now_ms) - t0 ))" "url=$remote_url"
    jq_out=''
    t0=$(now_ms)
    if jq_out=$(timeout 900 nix build --no-link --print-out-paths \
            "$remote_url#packages.${arch_name}-android.jq" \
            2> "$STATE_DIR/remote-flake-build.err"); then
        jq_out=$(printf '%s\n' "$jq_out" | tail -n 1)
        if [ -n "$jq_out" ] && [ -d "$jq_out" ]; then
            ok "jq materializado desde flake remoto y caché firmada ($jq_out)"
            if out=$(timeout 120 nix store verify --sigs-needed 1 "$jq_out" 2>&1); then
                ok "firma de caché verificada para jq del flake remoto"
            else
                bad "firma de caché inválida para jq del flake remoto"
                printf '%s\n' "$out" | tail -n 5
            fi
        else
            bad "salida inesperada al materializar jq remoto: '${jq_out:-vacío}'"
        fi
    else
        bad "nix build del flake remoto (jq) falló"
        tail -n 10 "$STATE_DIR/remote-flake-build.err"
    fi
    record_timing remote_flake_jq "$(( $(now_ms) - t0 ))" "rc=${?}"
    [ "$FAIL" -eq "$f0" ] && mark_done "remote-flake"
fi

# ---------------------------------------------------------------------------
# Interrupción (SIGKILL a pkg install git): destructivo, solo --with-interrupt
# ---------------------------------------------------------------------------
if [ "$WITH_INTERRUPT" -ne 1 ]; then
    skip "interrupción pkg install git (SIGKILL)" \
        "test destructivo/interrumpible no solicitado; usar --with-interrupt"
elif step_done "interrupt-git"; then
    skip_done "interrupción pkg install git (SIGKILL)"
else
    f0=$FAIL
    if pkg_has git || command -v git > /dev/null 2>&1; then
        timeout 900 pkg remove git
        rc=$?
        if [ "$rc" -eq 0 ]; then
            ok "pkg remove git (preparación de interrupción)"
        else
            bad "pkg remove git (preparación) (rc=$rc)"
        fi
        hash -r 2>/dev/null || true
    fi
    ilog="$STATE_DIR/interrupt.log"
    ipid="$STATE_DIR/interrupt.pid"
    : > "$ilog"
    rm -f "$ipid"
    if command -v setsid > /dev/null 2>&1; then
        setsid sh -c 'printf "%s\n" "$$" > "$1"; exec pkg install git' sh "$ipid" \
            >> "$ilog" 2>&1 &
    else
        sh -c 'printf "%s\n" "$$" > "$1"; exec pkg install git' sh "$ipid" \
            >> "$ilog" 2>&1 &
    fi
    launcher=$!
    i=0
    while [ ! -s "$ipid" ] && [ "$i" -lt 10 ]; do
        sleep 1
        i=$((i + 1))
    done
    sleep "$INTERRUPT_DELAY"
    ipid_val=$(cat "$ipid" 2>/dev/null || true)
    interrupted=0
    if [ -n "$ipid_val" ] && kill -0 "$ipid_val" 2>/dev/null; then
        if command -v setsid > /dev/null 2>&1; then
            kill -9 -- "-$ipid_val" 2>/dev/null || kill -9 "$ipid_val" 2>/dev/null || true
        else
            kill -9 "$ipid_val" 2>/dev/null || true
        fi
        interrupted=1
    fi
    wait "$launcher" 2>/dev/null || true
    if [ "$interrupted" -eq 1 ]; then
        ok "pkg install git interrumpido con SIGKILL (pid=$ipid_val, ${INTERRUPT_DELAY}s)"
    elif command -v git > /dev/null 2>&1; then
        skip "pkg install git se interrumpió" "terminó antes del SIGKILL (no se pudo probar la recuperación)"
    else
        bad "pkg install git terminó con error antes del SIGKILL" "$(tail -n 5 "$ilog" 2>/dev/null | tr '\n' ' ')"
    fi
    if out=$(timeout 600 nix-store --verify --check-contents 2>&1); then
        ok "nix-store --verify --check-contents tras interrupción"
    else
        bad "nix-store --verify --check-contents tras interrupción"
        printf '%s\n' "$out" | tail -n 10
    fi
    if timeout 120 pkg list-installed > "$STATE_DIR/pkg-after-interrupt.txt" 2>>"$LOG" \
            && [ -s "$STATE_DIR/pkg-after-interrupt.txt" ]; then
        ok "pkg list-installed legible tras interrupción"
    else
        bad "pkg list-installed ilegible tras interrupción"
    fi
    if timeout 60 nix profile list --json > "$STATE_DIR/profile-after-interrupt.json" 2>>"$LOG" \
            && python3 - "$STATE_DIR/profile-after-interrupt.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not isinstance(data.get("elements"), dict):
    raise SystemExit("elements no es dict")
PY
    then
        ok "nix profile list --json válido tras interrupción"
    else
        bad "nix profile list --json inválido tras interrupción"
    fi
    if ! command -v git > /dev/null 2>&1; then
        if timeout 1500 pkg install git; then
            ok "pkg install git (reintento tras interrupción)"
        else
            bad "pkg install git (reintento tras interrupción) (rc=$?)"
        fi
    else
        skip "pkg install git (reintento)" "git ya estaba instalado"
    fi
    out=$(timeout 60 git --version 2>&1 || true)
    if printf '%s' "$out" | grep -q 'git version'; then
        ok "git ejecuta tras la recuperación ($out)"
    else
        bad "git no ejecuta tras la recuperación ('$out')"
    fi
    [ "$FAIL" -eq "$f0" ] && mark_done "interrupt-git"
fi

# ---------------------------------------------------------------------------
# Snapshot después y coherencia de contexto
# ---------------------------------------------------------------------------
snapshot "$STATE_DIR/snapshot-after.txt"
if [ -s "$STATE_DIR/snapshot-after.txt" ]; then
    ok "snapshot después: $STATE_DIR/snapshot-after.txt"
else
    bad "no se pudo escribir snapshot después"
fi
if [ -s "$STATE_DIR/snapshot-before.txt" ] && [ -s "$STATE_DIR/snapshot-after.txt" ]; then
    ctx_before=$(grep -E '^(uid|arch|selinux|seccomp)=' "$STATE_DIR/snapshot-before.txt" | sort)
    ctx_after=$(grep -E '^(uid|arch|selinux|seccomp)=' "$STATE_DIR/snapshot-after.txt" | sort)
    if [ "$ctx_before" = "$ctx_after" ]; then
        ok "contexto uid/arch/SELinux/Seccomp coherente antes/después"
    else
        bad "contexto uid/arch/SELinux/Seccomp cambió entre snapshots"
    fi
else
    bad "faltan snapshots antes/después"
fi

if [ -s "$STATE_DIR/timings.tsv" ]; then
    ok "tiempos en $STATE_DIR/timings.tsv"
else
    bad "no se registraron tiempos en $STATE_DIR/timings.tsv"
fi

echo "== fin M13/M18 $(date -u +%FT%TZ 2>/dev/null) log=$LOG"
finish
