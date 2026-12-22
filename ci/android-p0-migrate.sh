#!/data/data/com.termux/files/usr/bin/bash
# P0.4: migración real de una instalación M21 estable existente al gestor
# candidato por el canal distribuido (Pages), sin copiar scripts del checkout
# ni reinstalar el bootstrap. Ejecuta baseline M21 (fixture/operación fija),
# migra con `pkg update` + `pkg upgrade termux-nix` + `pkg update`, verifica
# el gestor corregido (marcadores P0.A/P0.B), primera operación/mantenimiento
# Python tras migrar, fuentes opt-in y registro/config unificados, y vuelve a
# APT con rollback + cleanup preservando HOME/sentinelas.
#
# Variables: BASE_RELEASE_TAG (default v0.3.0-m21), RELEASE_REPO,
# TERMUX_HOME, PREFIX, P0_ANDROID_FULL. Salida PASS/FAIL/SKIP y
# "RESULTADO: FAILS=N (PASS=P SKIP=S)".
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export PREFIX HOME="$TERMUX_HOME"
mkdir -p "$HOME" "$PREFIX/tmp" 2>/dev/null || true
export TMPDIR="$PREFIX/tmp"

P0_FAIL=0
P0_PASS=0
P0_SKIP=0
ok()   { P0_PASS=$((P0_PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad()  { P0_FAIL=$((P0_FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
skip() { P0_SKIP=$((P0_SKIP + 1)); printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s (PASS=%s SKIP=%s)\n' "$P0_FAIL" "$P0_PASS" "$P0_SKIP"; exit "$P0_FAIL"; }

find_helper() { # nombre ruta_extra...
    local name=$1; shift cand
    for cand in "$@"; do
        [ -n "$cand" ] && [ -f "$cand" ] && { printf '%s\n' "$cand"; return 0; }
    done
    for cand in "$PREFIX/bin/$name" /data/data/com.termux/files/home/"$name" "$HOME/$name"; do
        [ -f "$cand" ] && { printf '%s\n' "$cand"; return 0; }
    done
    return 1
}

if [ "${P0_MIG_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    mkdir -p "$HOME/nix-bootstrap-download" "$HOME/.config/nix" "$HOME/p0-mig-logs" 2>/dev/null || true
    printf 'home-sentinel-p0mig\n' > "$HOME/p0mig-home-sentinel.txt"
    printf '# config personal del usuario P0 migración\nmax-jobs = 3\n' \
        > "$HOME/.config/nix/nix.conf"
    if [ -d "$PREFIX/etc" ]; then
        printf 'apt-sentinel-p0mig\n' > "$PREFIX/etc/p0mig-apt-sentinel"
        sha256sum "$PREFIX/etc/p0mig-apt-sentinel" | cut -d' ' -f1 \
            > "$HOME/p0mig-apt-sentinel.sha256"
    fi
    full=$(find_helper android-full.sh "${P0_ANDROID_FULL:-}") || {
        bad "falta android-full.sh para instalar M21 estable"
        finish
    }
    install_log="$HOME/p0mig-install.log"
    if ! timeout -k 20 3600 env \
            RELEASE_TAG="${BASE_RELEASE_TAG:-v0.3.0-m21}" \
            RELEASE_REPO="${RELEASE_REPO:-Leonisaurov/termux-nix}" \
            "$PREFIX/bin/bash" "$full" --install-only \
            > "$install_log" 2>&1; then
        bad "instalación bootstrap M21 estable (ver cola abajo)"
        tail -n 60 "$install_log" 2>/dev/null || true
        finish
    fi
    if [ ! -x "$PREFIX/nix/bin/termux-nix" ] || [ ! -x "$PREFIX/bin/bash" ]; then
        bad "prefijo M21 incompleto tras install --swap"
        tail -n 40 "$install_log" 2>/dev/null || true
        finish
    fi
    if ! grep -qx 'home-sentinel-p0mig' "$HOME/p0mig-home-sentinel.txt" \
            || ! grep -q 'max-jobs = 3' "$HOME/.config/nix/nix.conf"; then
        bad "sentinelas HOME/config no preservadas tras instalar M21"
        finish
    fi
    exec env -i \
        HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$TMPDIR" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        P0_MIG_LOGIN=1 \
        P0_RELEASE_REPO="${RELEASE_REPO:-Leonisaurov/termux-nix}" \
        "$PREFIX/bin/bash" -l "$SELF"
fi

CONF_DIR="$PREFIX/nix/etc"
STATE_DIR="$PREFIX/nix/var/lib/termux-nix"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
LOGS="$HOME/p0-mig-logs"
mkdir -p "$LOGS"

run_pkg() { local t=$1; shift; timeout -k 15 "$t" pkg "$@"; }
run_nix() { local t=$1; shift; timeout -k 15 "$t" nix "$@"; }
run_boot() { local t=$1; shift; timeout -k 20 "$t" "$PREFIX/nix/bin/termux-nix-bootstrap" "$@"; }

echo "== P0 migración M21->candidato: arch=$(uname -m) uid=$(id -u) HOME=$HOME"
if grep -qx 'home-sentinel-p0mig' "$HOME/p0mig-home-sentinel.txt" 2>/dev/null \
        && grep -q 'max-jobs = 3' "$HOME/.config/nix/nix.conf" 2>/dev/null; then
    ok "HOME/config personal preservados tras instalar M21 estable"
else
    bad "HOME/config personal no preservados tras instalar M21"
fi
if [ -z "${NIX_CONF_DIR:-}" ]; then
    ok "login sin NIX_CONF_DIR (config efectiva)"
else
    bad "NIX_CONF_DIR inyectado en login: $NIX_CONF_DIR"
fi

# 1. Estado M21 estable: el gestor anterior NO tiene los marcadores P0.A/P0.B.
old_mgr="$PREFIX/nix/bin/termux-nix"
old_sha=$(sha256sum "$old_mgr" 2>/dev/null | cut -d' ' -f1 || true)
echo "-- gestor M21 inicial sha256=$old_sha"
if [ -n "$old_sha" ] && ! grep -q 's1_plan_for_active' "$old_mgr" 2>/dev/null; then
    ok "baseline M21 estable sin planificador S1 P0.A (gestor previo confirmado)"
else
    bad "gestor inicial no parece M21 estable previo a P0 (¿tag base incorrecto?)"
fi
# Baseline fijo: primera operación con el gestor M21 previo. El fallo es el
# esperado en la regresión E1 (postinst Python/py3compile); se conserva log.
base_log="$LOGS/baseline-pkg-install-hello.log"
if run_pkg 1200 install hello > "$base_log" 2>&1; then
    skip "baseline M21 pkg install hello no falló en este AVD (log conservado)"
else
    ok "baseline M21: pkg install hello falló como en la regresión E1 (log conservado)"
fi

# 2. Migración por canal distribuido (Pages): update + upgrade termux-nix.
gen_before=$(readlink -f "$PROFILE" 2>/dev/null || true)
if run_pkg 900 update > "$LOGS/mig-update-1.log" 2>&1; then
    ok "migración: pkg update (gestor M21->catálogo candidato firmado)"
else
    bad "migración: pkg update inicial"; tail -n 40 "$LOGS/mig-update-1.log" || true
fi
if run_pkg 1200 upgrade termux-nix > "$LOGS/mig-upgrade-termux-nix.log" 2>&1; then
    ok "migración: pkg upgrade termux-nix (gestor candidato desde catálogo)"
else
    bad "migración: pkg upgrade termux-nix"
    tail -n 50 "$LOGS/mig-upgrade-termux-nix.log" || true
fi
if run_pkg 900 update > "$LOGS/mig-update-2.log" 2>&1; then
    ok "migración: pkg update posterior con gestor candidato"
else
    bad "migración: pkg update posterior"; tail -n 40 "$LOGS/mig-update-2.log" || true
fi
new_sha=$(sha256sum "$old_mgr" 2>/dev/null | cut -d' ' -f1 || true)
if [ -n "$new_sha" ] && [ "$new_sha" != "$old_sha" ] \
        && grep -q 's1_plan_for_active' "$old_mgr" 2>/dev/null \
        && grep -q '_flake_registry_write' "$old_mgr" 2>/dev/null; then
    ok "migración: gestor candidato P0 instalado y sincronizado en nix/bin"
else
    bad "migración: gestor en nix/bin no es el candidato P0 (sha=$new_sha)"
fi
if grep -q 's1_active_requests' "$PREFIX/nix/bin/termux-nix-profile-hook" 2>/dev/null \
        || grep -q 'run_closure_plan' "$PREFIX/nix/bin/termux-nix-profile-hook" 2>/dev/null; then
    ok "migración: hook de perfil candidato P0 actualizado"
else
    bad "migración: hook de perfil sin planificador P0"
fi
if [ -x "$PREFIX/nix/bin/termux-nix-bootstrap" ] \
        && grep -q 'find "$dest" -type d -exec chmod u+w' "$PREFIX/nix/bin/termux-nix-bootstrap" 2>/dev/null; then
    ok "migración: bootstrap candidato con cleanup de store 0555 actualizado"
else
    bad "migración: bootstrap en nix/bin no actualizado al candidato"
fi

# 3. Primera operación real tras migrar: mantenimiento Python + hello.
if run_pkg 1800 install hello > "$LOGS/mig-install-hello.log" 2>&1 \
        && [ -x "$PREFIX/bin/hello" ] \
        && [ "$("$PREFIX/bin/hello" 2>/dev/null)" = "Hello, world!" ]; then
    ok "tras migrar: pkg install hello + ejecución real"
else
    bad "tras migrar: pkg install hello/ejecución"
    tail -n 60 "$LOGS/mig-install-hello.log" 2>/dev/null || true
fi
mlog="$STATE_DIR/maintenance.log.tsv"
if [ -f "$mlog" ] && grep -Eq $'\tok\tpython\t.*\tpostinst\tconfigure\t' "$mlog" \
        && ! grep -Eq $'\tfailed(-masked)?\t' "$mlog"; then
    ok "tras migrar: mantenimiento Python registrado ok sin fallos"
else
    bad "tras migrar: maintenance.log.tsv sin ok de python o con fallos"
    tail -n 12 "$mlog" 2>/dev/null || true
fi
if [ -x "$PREFIX/bin/python3" ] \
        && timeout 60 "$PREFIX/bin/python3" -c 'import ssl, ctypes, sqlite3; print("mig-py-ok")' \
            > "$LOGS/mig-python.log" 2>&1 \
        && grep -qx 'mig-py-ok' "$LOGS/mig-python.log"; then
    ok "tras migrar: python3 importa ssl/ctypes/sqlite3"
else
    bad "tras migrar: python3 imports"
fi

# 4. Fuentes opt-in + registro/config unificados con el gestor migrado.
for src in termux-glibc termux-x11 termux-root termux-tur termux-tur-on-device \
           termux-tur-continuous termux-tur-multilib termux-tur-hacking termux-tur-nightly; do
    if run_pkg 120 repo enable "$src" > "$LOGS/mig-enable-$src.log" 2>&1; then
        ok "tras migrar: pkg repo enable $src"
    else
        bad "tras migrar: pkg repo enable $src"
    fi
done
if run_pkg 1200 update > "$LOGS/mig-update-sources.log" 2>&1; then
    ok "tras migrar: pkg update con fuentes opt-in firmadas"
else
    bad "tras migrar: pkg update fuentes"; tail -n 50 "$LOGS/mig-update-sources.log" || true
fi
if python3 - "$CONF_DIR/flake-registry.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
ids = {e.get("from", {}).get("id") for e in d.get("flakes", [])}
need = {"termux", "templates", "termux-glibc", "termux-x11", "termux-root",
        "termux-tur", "termux-tur-on-device", "termux-tur-continuous",
        "termux-tur-multilib", "termux-tur-hacking", "termux-tur-nightly"}
missing = sorted(need - ids)
if missing:
    sys.stderr.write("faltan ids: %s\n" % missing); raise SystemExit(1)
PY
then
    ok "tras migrar: registro global conserva termux/templates/fuentes"
else
    bad "tras migrar: registro global incompleto"
fi
for conf in "$CONF_DIR/nix.conf" "$PREFIX/etc/nix/nix.conf"; do
    if [ -f "$conf" ] && grep -Eq '^require-sigs = true$' "$conf" \
            && grep -q 'extra-substituters = .*repos/termux-glibc/' "$conf" \
            && grep -q 'repos/termux-tur/' "$conf"; then
        ok "tras migrar: nix.conf unificado $conf"
    else
        bad "tras migrar: nix.conf incompleto $conf"
    fi
done
if timeout 60 nix config show > "$LOGS/mig-nix-config.log" 2>&1 \
        && grep -q 'repos/termux-glibc/' "$LOGS/mig-nix-config.log" \
        && grep -q 'require-sigs = true' "$LOGS/mig-nix-config.log"; then
    ok "tras migrar: nix config show efectivo ve fuentes y require-sigs"
else
    bad "tras migrar: nix config show incompleto"
fi
if timeout 60 nix registry list > "$LOGS/mig-registry.log" 2>&1 \
        && grep -Eq '^global[[:space:]]+flake:termux-glibc[[:space:]]+path:' "$LOGS/mig-registry.log"; then
    ok "tras migrar: nix registry list global incluye fuentes"
else
    bad "tras migrar: nix registry list sin fuentes"
fi

# 5. Vuelta a APT y preservación de HOME/prefijo/sentinela.
if run_boot 600 rollback --yes > "$LOGS/mig-rollback.log" 2>&1; then
    ok "migración: rollback del bootstrap a APT"
else
    bad "migración: rollback a APT"; tail -n 30 "$LOGS/mig-rollback.log" || true
fi
if [ -x "$PREFIX/bin/apt-get" ] && timeout 30 "$PREFIX/bin/apt-get" --version >/dev/null 2>&1; then
    ok "migración: APT real operativo tras rollback"
else
    bad "migración: APT no operativo tras rollback"
fi
if grep -qx 'home-sentinel-p0mig' "$HOME/p0mig-home-sentinel.txt" 2>/dev/null \
        && grep -q 'max-jobs = 3' "$HOME/.config/nix/nix.conf" 2>/dev/null \
        && [ -f "$PREFIX/etc/p0mig-apt-sentinel" ] \
        && [ "$(sha256sum "$PREFIX/etc/p0mig-apt-sentinel" | cut -d' ' -f1)" = \
             "$(cat "$HOME/p0mig-apt-sentinel.sha256" 2>/dev/null)" ]; then
    ok "migración: HOME/config/APT preservados tras rollback"
else
    bad "migración: sentinelas perdidas tras rollback"
fi
if [ -d "$PREFIX-n" ]; then
    # Tras el rollback el prefijo Nix (y el bootstrap candidato instalado)
    # está en $PREFIX-n; se usa ese script ya instalado, nunca una copia del
    # checkout, para limpiar el propio prefijo inactivo.
    inactive_boot="$PREFIX-n/nix/bin/termux-nix-bootstrap"
    if [ -x "$inactive_boot" ] \
            && timeout -k 20 120 "$inactive_boot" cleanup --dest "$PREFIX-n" --yes \
                > "$LOGS/mig-cleanup.log" 2>&1 \
            && [ ! -e "$PREFIX-n" ]; then
        ok "migración: cleanup del prefijo Nix inactivo"
    else
        bad "migración: cleanup del prefijo inactivo"
        tail -n 20 "$LOGS/mig-cleanup.log" || true
    fi
fi

finish
