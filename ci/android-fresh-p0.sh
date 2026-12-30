#!/data/data/com.termux/files/usr/bin/bash
# P0.D: gate fresco e2e sobre Termux oficial (AVD x86_64 4 KiB y MicroVM
# aarch64 con rootfs Termux real). Instala un bootstrap firmado del Release,
# ejecuta la matriz P0/E1-E7 y los controles negativos aislados, y vuelve a
# APT con rollback + reinstalación fresca. No inyecta scripts del checkout en
# el prefijo Nix (solo usa Release firmado; el harness aporta este test).
#
# Variables: RELEASE_TAG (release bootstrap, p.ej. v0.3.1-m21),
# RELEASE_REPO, BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/BOOTSTRAP_SHA256 opcionales,
# TERMUX_HOME (HOME aislado), P0_ANDROID_FULL (ruta de android-full.sh).
# Salida: PASS/FAIL/SKIP y "RESULTADO: FAILS=N"; exit = FAILS.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export PREFIX
export HOME="$TERMUX_HOME"
mkdir -p "$HOME" "$PREFIX/tmp" 2>/dev/null || true
export TMPDIR="$PREFIX/tmp"

# rc3: los defaults de descarga (connect=60, stalled=300, retries=5,
# narinfo negativo 0) y http2=false ya vienen en el nix.conf del bootstrap.
# El gate fresco NO inyecta NIX_CONFIG: valida el producto tal cual (y si el
# operador define NIX_CONFIG explícito, se respeta).

P0_FAIL=0
P0_PASS=0
P0_SKIP=0
ok()   { P0_PASS=$((P0_PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad()  { P0_FAIL=$((P0_FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
skip() { P0_SKIP=$((P0_SKIP + 1)); printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s (PASS=%s SKIP=%s)\n' "$P0_FAIL" "$P0_PASS" "$P0_SKIP"; exit "$P0_FAIL"; }

find_helper() { # nombre ruta_extra...
    local name=$1; shift
    local cand
    for cand in "$@"; do
        [ -n "$cand" ] && [ -f "$cand" ] && { printf '%s\n' "$cand"; return 0; }
    done
    for cand in "$PREFIX/bin/$name" /data/data/com.termux/files/home/"$name" "$HOME/$name"; do
        [ -f "$cand" ] && { printf '%s\n' "$cand"; return 0; }
    done
    return 1
}

# ---------------------------------------------------------------------------
# Fase 0 (fuera de login): sentinelas + instalación bootstrap del Release +
# re-exec a shell de login normal con HOME aislado.
# ---------------------------------------------------------------------------
if [ "${P0_FRESH_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    mkdir -p "$HOME/nix-bootstrap-download" "$HOME/.config/nix" \
        "$HOME/p0-logs" 2>/dev/null || true
    # En MicroVM el harness se inyecta en usr/bin (prefijo que el swap mueve
    # a usr-n); copiarlo a HOME para poder re-ejecutar el login tras el swap.
    self_dir=${SELF%/*}; self_base=${SELF##*/}
    if [ "$SELF" != "$HOME/$self_base" ] \
            && cp -f "$SELF" "$HOME/$self_base" 2>/dev/null; then
        SELF="$HOME/$self_base"
    fi
    if [ ! -f "$HOME/android-full.sh" ] \
            && [ -f "$self_dir/android-full.sh" ]; then
        cp -f "$self_dir/android-full.sh" "$HOME/android-full.sh" 2>/dev/null || true
        P0_ANDROID_FULL="$HOME/android-full.sh"
    fi
    printf 'home-sentinel-p0\n' > "$HOME/p0-home-sentinel.txt"
    printf '# config personal del usuario P0\nmax-jobs = 2\n' \
        > "$HOME/.config/nix/nix.conf"
    if [ -d "$PREFIX/etc" ]; then
        printf 'apt-sentinel-p0\n' > "$PREFIX/etc/p0-apt-sentinel"
        sha256sum "$PREFIX/etc/p0-apt-sentinel" | cut -d' ' -f1 \
            > "$HOME/p0-apt-sentinel.sha256"
    fi
    full=$(find_helper android-full.sh "${P0_ANDROID_FULL:-}") || {
        bad "falta android-full.sh para instalar el bootstrap"
        finish
    }
    install_log="$HOME/p0-install.log"
    emit_tail() { # fichero [n]: imprime las últimas n líneas sin depender de coreutils
        local f=$1 n=${2:-60} line
        local -a lines=()
        [ -r "$f" ] || { printf '(log inexistente: %s)\n' "$f"; return 0; }
        while IFS= read -r line || [ -n "$line" ]; do
            lines+=("$line")
        done < "$f"
        local start=0
        if [ "${#lines[@]}" -gt "$n" ]; then
            start=$(( ${#lines[@]} - n ))
        fi
        local i
        for ((i = start; i < ${#lines[@]}; i++)); do
            printf '%s\n' "${lines[$i]}"
        done
        printf '(log %s: %s líneas, %s bytes)\n' "$f" "${#lines[@]}" \
            "$(wc -c < "$f" 2>/dev/null || printf '?')"
    }
    if ! timeout -k 20 14400 env \
            RELEASE_TAG="${RELEASE_TAG:-v0.3.1-m21-rc4}" \
            RELEASE_REPO="${RELEASE_REPO:-Leonisaurov/termux-nix}" \
            BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
            BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
            BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
            P0_PREPARE_TIMEOUT="${P0_PREPARE_TIMEOUT:-5400}" \
            P0_INSTALL_TIMEOUT="${P0_INSTALL_TIMEOUT:-7200}" \
            "$PREFIX/bin/bash" "$full" --install-only \
            > "$install_log" 2>&1; then
        bad "instalación bootstrap firmado (ver cola abajo)"
        emit_tail "$install_log" 60
        finish
    fi
    if [ ! -x "$PREFIX/nix/bin/termux-nix" ] || [ ! -x "$PREFIX/bin/bash" ]; then
        bad "prefijo Nix incompleto tras install --swap"
        emit_tail "$install_log" 40
        finish
    fi
    if ! grep -qx 'home-sentinel-p0' "$HOME/p0-home-sentinel.txt" \
            || ! grep -q 'max-jobs = 2' "$HOME/.config/nix/nix.conf"; then
        bad "sentinelas de HOME/config no preservadas tras instalar"
        finish
    fi
    arch=$(uname -m)
    script="$HOME/nix-bootstrap-download/termux-nix-bootstrap"
    artifact="$HOME/nix-bootstrap-download/bootstrap-$arch.tar.gz"
    manifest="$artifact.json"
    [ -x "$script" ] || script="$PREFIX/nix/bin/termux-nix-bootstrap"
    if [ ! -x "$script" ] || [ ! -f "$artifact" ] || [ ! -f "$manifest" ]; then
        bad "faltan artefacto/manifiesto/script del bootstrap en HOME"
        ls -la "$HOME/nix-bootstrap-download" 2>/dev/null || true
        finish
    fi
    exec env -i \
        HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$TMPDIR" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        P0_FRESH_LOGIN=1 \
        P0_BOOTSTRAP_SCRIPT="$script" \
        P0_BOOTSTRAP_ARTIFACT="$artifact" \
        P0_BOOTSTRAP_MANIFEST="$manifest" \
        P0_RELEASE_REPO="${RELEASE_REPO:-Leonisaurov/termux-nix}" \
        P0_RELEASE_TAG="${RELEASE_TAG:-v0.3.1-m21-rc4}" \
        NIX_CONFIG="${NIX_CONFIG:-}" \
        "$PREFIX/bin/bash" -l "$SELF"
fi

# ---------------------------------------------------------------------------
# Fase 1 (login normal): matriz P0 sobre el producto distribuido.
# ---------------------------------------------------------------------------
CONF_DIR="$PREFIX/nix/etc"
STATE_DIR="$PREFIX/nix/var/lib/termux-nix"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
BOOT_SCRIPT=${P0_BOOTSTRAP_SCRIPT:-$PREFIX/nix/bin/termux-nix-bootstrap}
BOOT_ARTIFACT=${P0_BOOTSTRAP_ARTIFACT:-$HOME/nix-bootstrap-download/bootstrap-$(uname -m).tar.gz}
BOOT_MANIFEST=${P0_BOOTSTRAP_MANIFEST:-$BOOT_ARTIFACT.json}
LOGS="$HOME/p0-logs"
mkdir -p "$LOGS"

run_pkg() { local t=$1; shift; timeout -k 15 "$t" pkg "$@"; }
run_nix() { local t=$1; shift; timeout -k 15 "$t" nix "$@"; }
run_boot() { local t=$1; shift; timeout -k 20 "$t" "$BOOT_SCRIPT" "$@"; }
current_gen() { readlink -f "$PROFILE" 2>/dev/null || true; }
profile_json() { run_nix 60 profile list --profile "$PROFILE" --json 2>/dev/null; }
json_has_pkg() { # json name
    printf '%s' "$1" | python3 -c '
import json, sys
name = sys.argv[1]
try: d = json.load(sys.stdin)
except Exception: sys.exit(2)
for k, el in d.get("elements", {}).items():
    paths = el.get("storePaths", []) or []
    if k == name or (("-" + name + "-") in " ".join(paths)):
        sys.exit(0)
sys.exit(1)' "$2"
}

echo "== P0 gate fresco: arch=$(uname -m) uid=$(id -u) HOME=$HOME"
echo "guest memoria: $(awk '/^(MemTotal|MemAvailable|SwapTotal):/{printf "%s=%s%s ",$1,$2,$3}' /proc/meminfo)"
if printf '%s' "$P0_FAIL" >/dev/null; then :; fi
if [ -n "$(ls -A "$LOGS" 2>/dev/null)" ]; then
    echo "AVISO: LOGS no estaba vacío (se conservan logs previos)"
fi

# 1. Sentinelas de HOME/config y configuración efectiva sin NIX_CONF_DIR.
if grep -qx 'home-sentinel-p0' "$HOME/p0-home-sentinel.txt" 2>/dev/null \
        && grep -q 'max-jobs = 2' "$HOME/.config/nix/nix.conf" 2>/dev/null; then
    ok "HOME y config personal preservados tras bootstrap"
else
    bad "HOME/config personal no preservados tras bootstrap"
fi
if [ -z "${NIX_CONF_DIR:-}" ]; then
    ok "login sin NIX_CONF_DIR (config efectiva nativa)"
else
    bad "NIX_CONF_DIR inyectado en sesión normal: $NIX_CONF_DIR"
fi
if [ -z "${NIX_CONFIG:-}" ]; then
    ok "sin NIX_CONFIG inyectado (se validan defaults del bootstrap)"
else
    bad "NIX_CONFIG presente en gate fresco: $NIX_CONFIG"
fi
cfg_log="$LOGS/nix-config-show.log"
if timeout 60 nix config show > "$cfg_log" 2>&1; then
    if grep -Eq '^require-sigs = true$' "$cfg_log" \
            && grep -Eq 'substituters = .*https://' "$cfg_log" \
            && grep -Eq '^connect-timeout = 60$' "$cfg_log" \
            && grep -Eq '^stalled-download-timeout = 300$' "$cfg_log" \
            && grep -Eq '^filetransfer-retry-attempts = 5$' "$cfg_log" \
            && grep -Eq '^narinfo-cache-negative-ttl = 0$' "$cfg_log" \
            && grep -Eq '^http2 = false$' "$cfg_log" \
            && grep -Eq '^http-connections = 2$' "$cfg_log" \
            && grep -Eq '^max-jobs = 2$' "$cfg_log"; then
        ok "nix config show: defaults rc3 (60/300/5/0, http2/2), require-sigs, override usuario"
    else
        bad "nix config show incompleto/incorrecto"
        grep -E 'substituters|require-sigs|max-jobs|connect-timeout|stalled-download|filetransfer-retry|narinfo-cache|http2|http-connections' "$cfg_log" | head -20 || true
    fi
else
    bad "nix config show falló en login normal"
fi
reg_log="$LOGS/nix-registry-list-initial.log"
if timeout 60 nix registry list > "$reg_log" 2>&1 \
        && grep -Eq '^global[[:space:]]+flake:termux[[:space:]]+path:' "$reg_log" \
        && grep -Eq '^global[[:space:]]+flake:templates[[:space:]]+path:' "$reg_log"; then
    ok "nix registry list global incluye termux y templates"
else
    bad "nix registry list inicial sin termux/templates globales"
    cat "$reg_log" 2>/dev/null | head -20 || true
fi
if timeout 120 nix search --json termux hello > "$LOGS/nix-search-initial.json" 2> "$LOGS/nix-search-initial.err" \
        && python3 - "$LOGS/nix-search-initial.json" <<'PY'
import json, sys
try: d = json.load(open(sys.argv[1]))
except Exception: sys.exit(1)
sys.exit(0 if any("hello" in k for k in d) else 1)
PY
then
    ok "nix search termux hello (registro/flake)"
else
    bad "nix search termux hello falló"
    tail -n 5 "$LOGS/nix-search-initial.err" 2>/dev/null || true
fi
if timeout 300 nix shell termux#hello --command hello \
        > "$LOGS/nix-shell-hello.log" 2>&1 \
        && grep -q '^Hello, world!$' "$LOGS/nix-shell-hello.log"; then
    ok "nix shell termux#hello --command hello"
else
    bad "nix shell termux#hello --command hello"
    tail -n 10 "$LOGS/nix-shell-hello.log" 2>/dev/null || true
fi
if timeout 300 nix run termux#hello > "$LOGS/nix-run-hello.log" 2>&1 \
        && grep -qx 'Hello, world!' "$LOGS/nix-run-hello.log"; then
    ok "nix run termux#hello"
else
    bad "nix run termux#hello"
    tail -n 10 "$LOGS/nix-run-hello.log" 2>/dev/null || true
fi

# 2. Primera operación en instalación fresca: pkg install hello (mantenimiento
#    inicial diferido de Python/dpkg).
first_log="$LOGS/first-install-hello.log"
if run_pkg 1800 install hello > "$first_log" 2>&1; then
    ok "primera operación: pkg install hello"
else
    bad "primera operación: pkg install hello"
    tail -n 40 "$first_log" || true
fi
if [ -x "$PREFIX/bin/hello" ] && [ "$("$PREFIX/bin/hello" 2>/dev/null)" = "Hello, world!" ]; then
    ok "hello ejecuta tras primera operación"
else
    bad "hello ausente/no ejecuta tras primera operación"
fi
mlog="$STATE_DIR/maintenance.log.tsv"
if [ -f "$mlog" ]; then
    ok "maintenance.log.tsv existe"
    if grep -Eq $'\tok\tpython\t.*\tpostinst\tconfigure\t' "$mlog"; then
        ok "mantenimiento postinst configure de python registrado ok"
    else
        bad "mantenimiento postinst de python no figura ok"
        tail -n 10 "$mlog" || true
    fi
    if grep -Eq $'\tfailed(-masked)?\t' "$mlog"; then
        bad "hay mantenimiento failed/failed-masked en instalación fresca"
        grep -E $'\tfailed(-masked)?\t' "$mlog" | head -10 || true
    else
        ok "mantenimiento sin fallos ni errores enmascarados"
    fi
else
    bad "falta maintenance.log.tsv tras la primera operación"
fi
if [ -x "$PREFIX/bin/python3" ] \
        && timeout 60 "$PREFIX/bin/python3" -c 'import ssl, ctypes, sqlite3; print("py-ok")' \
            > "$LOGS/python-imports.log" 2>&1 \
        && grep -qx 'py-ok' "$LOGS/python-imports.log"; then
    ok "python3 ejecuta e importa ssl/ctypes/sqlite3"
else
    bad "python3 imports ssl/ctypes/sqlite3"
    tail -n 10 "$LOGS/python-imports.log" 2>/dev/null || true
fi
if grep -q 'termux-nix maint compat shim: py3compile' "$PREFIX/bin/py3compile" 2>/dev/null \
        && grep -q 'termux-nix maint compat shim: dpkg' "$PREFIX/bin/dpkg" 2>/dev/null; then
    ok "shims de mantenimiento py3compile/dpkg instalados"
else
    bad "shims de mantenimiento no instalados"
fi
if [ ! -e "$PREFIX/var/lib/dpkg" ]; then
    ok "sin base dpkg ficticia"
else
    bad "se creó base dpkg ficticia en \$PREFIX/var/lib/dpkg"
fi
helper_bin="$PREFIX/nix/bin/termux-nix-maint-compat.py"
helper_state="$STATE_DIR/termux-nix-maint-compat.py"
if [ -f "$helper_bin" ] && [ -f "$helper_state" ] \
        && grep -q 'def dpkg_compare_versions' "$helper_bin" \
        && grep -q 'def dpkg_compare_versions' "$helper_state" \
        && cmp -s "$helper_bin" "$helper_state"; then
    ok "helper termux-nix-maint-compat instalado con --compare-versions (sha256 $(sha256sum "$helper_bin" | awk '{print $1}'))"
else
    bad "helper termux-nix-maint-compat ausente/sin --compare-versions"
fi
TERMUX_VERSION=0.118.0
rc_cmp_old=0
timeout 30 "$PREFIX/bin/dpkg" \
    --compare-versions "$TERMUX_VERSION" lt 0.119.0 \
    > "$LOGS/dpkg-compare-old.log" 2>&1 || rc_cmp_old=$?
if [ "$rc_cmp_old" -eq 0 ]; then
    ok "fachada dpkg --compare-versions 0.118.0 lt 0.119.0 (rc=0)"
else
    bad "fachada dpkg --compare-versions 0.118.0 lt 0.119.0 (rc=$rc_cmp_old)"
    cat "$LOGS/dpkg-compare-old.log" 2>/dev/null | head -10 || true
fi
TERMUX_VERSION=0.119.0-beta.3
rc_cmp_beta=0
timeout 30 "$PREFIX/bin/dpkg" \
    --compare-versions "$TERMUX_VERSION" lt 0.119.0 \
    > "$LOGS/dpkg-compare-beta.log" 2>&1 || rc_cmp_beta=$?
if [ "$rc_cmp_beta" -eq 1 ]; then
    ok "fachada dpkg --compare-versions 0.119.0-beta.3 lt 0.119.0 (rc=1, sin error)"
else
    bad "fachada dpkg --compare-versions 0.119.0-beta.3 lt 0.119.0 (rc=$rc_cmp_beta)"
    cat "$LOGS/dpkg-compare-beta.log" 2>/dev/null | head -10 || true
fi
unset TERMUX_VERSION
if grep -Eq 'operación no soportada por la fachada.*--compare-versions|compare-versions.*no soportada' \
        "$first_log" "$mlog" "$HOME/p0-install.log" 2>/dev/null; then
    bad "error de compatibilidad --compare-versions en logs de instalación fresca"
    grep -Eh 'operación no soportada por la fachada.*--compare-versions|compare-versions.*no soportada' \
        "$first_log" "$mlog" "$HOME/p0-install.log" 2>/dev/null | head -5 || true
else
    ok "instalación fresca sin error de compatibilidad --compare-versions"
fi

# 3. pkg update/upgrade + nix profile upgrade --all (idempotencia básica).
if run_pkg 900 update > "$LOGS/pkg-update-1.log" 2>&1; then
    ok "pkg update inicial"
else
    bad "pkg update inicial"; tail -n 30 "$LOGS/pkg-update-1.log" || true
fi
if run_pkg 900 upgrade > "$LOGS/pkg-upgrade-1.log" 2>&1; then
    ok "pkg upgrade"
else
    bad "pkg upgrade"; tail -n 30 "$LOGS/pkg-upgrade-1.log" || true
fi
if run_nix 1800 profile upgrade --all > "$LOGS/nix-profile-upgrade-1.log" 2>&1; then
    ok "nix profile upgrade --all"
else
    bad "nix profile upgrade --all"; tail -n 20 "$LOGS/nix-profile-upgrade-1.log" || true
fi

# 4. Rollback de generación: ripgrep pkg install -> pkg rollback -> desaparece.
gen_before_rg=$(current_gen)
if run_pkg 3600 install ripgrep > "$LOGS/pkg-install-rg.log" 2>&1; then
    ok "pkg install ripgrep (generación intermedia)"
else
    bad "pkg install ripgrep"; tail -n 30 "$LOGS/pkg-install-rg.log" || true
fi
if [ -x "$PREFIX/bin/rg" ] && timeout 60 "$PREFIX/bin/rg" --version >/dev/null 2>&1; then
    ok "ripgrep ejecuta antes de rollback"
else
    bad "ripgrep no ejecuta antes de rollback"
fi
if run_pkg 1800 rollback > "$LOGS/pkg-rollback.log" 2>&1; then
    ok "pkg rollback"
else
    bad "pkg rollback"; tail -n 20 "$LOGS/pkg-rollback.log" || true
fi
gen_after_rb=$(current_gen)
if [ -n "$gen_before_rg" ] && [ "$gen_after_rb" = "$gen_before_rg" ]; then
    ok "pkg rollback restaura la generación previa"
else
    bad "pkg rollback no restauró generación ($gen_before_rg -> $gen_after_rb)"
fi
if [ ! -e "$PREFIX/bin/rg" ] || [ ! -L "$PREFIX/bin/rg" ] || \
        ! timeout 30 "$PREFIX/bin/rg" --version >/dev/null 2>&1; then
    ok "ripgrep retirado del prefijo tras rollback"
else
    bad "enlace ripgrep residual tras rollback"
fi
if [ "$("$PREFIX/bin/hello" 2>/dev/null)" = "Hello, world!" ]; then
    ok "hello sigue tras rollback"
else
    bad "hello roto tras rollback"
fi

# 5. Paquetes E2/E5/E6: Vim/Fish/Neovim/Git/ripgrep por pkg y por Nix nativo.
if run_pkg 3600 install vim neovim git ripgrep > "$LOGS/pkg-install-tools.log" 2>&1; then
    ok "pkg install vim neovim git ripgrep (E2 libsodium/cierre S1)"
else
    bad "pkg install vim neovim git ripgrep (E2)"
    tail -n 50 "$LOGS/pkg-install-tools.log" || true
fi
if timeout 30 "$PREFIX/bin/vim" --version >/dev/null 2>&1; then ok "vim --version"; else bad "vim --version"; fi
if timeout 30 "$PREFIX/bin/nvim" --version >/dev/null 2>&1; then ok "nvim --version"; else bad "nvim --version"; fi
if timeout 30 "$PREFIX/bin/git" --version >/dev/null 2>&1; then ok "git --version"; else bad "git --version"; fi
if timeout 30 "$PREFIX/bin/rg" --version >/dev/null 2>&1; then ok "rg --version"; else bad "rg --version"; fi
# Neovim por flake en el perfil por defecto (flujo de release) y arranque real.
if run_pkg 1200 remove neovim > "$LOGS/remove-neovim.log" 2>&1; then
    ok "pkg remove neovim (para probar nix profile add)"
else
    bad "pkg remove neovim"; tail -n 30 "$LOGS/remove-neovim.log" || true
fi
if run_nix 3600 profile add termux#neovim > "$LOGS/nix-profile-add-neovim.log" 2>&1; then
    ok "nix profile add termux#neovim"
else
    bad "nix profile add termux#neovim"; tail -n 60 "$LOGS/nix-profile-add-neovim.log" || true
fi
if timeout 30 "$PREFIX/bin/nvim" --version > "$LOGS/nvim-version-flake.log" 2>&1; then
    ok "nvim --version tras nix profile add termux#neovim"
else
    bad "nvim --version tras nix profile add termux#neovim"
    cat "$LOGS/nvim-version-flake.log" 2>/dev/null | head -10 || true
fi
printf 'initial\n' > "$HOME/p0-nvim-startup.txt"
if timeout 90 "$PREFIX/bin/nvim" --headless -u NONE \
        -c '%s/initial/nvim-ok/' -c 'wq' "$HOME/p0-nvim-startup.txt" \
        > "$LOGS/nvim-startup.log" 2>&1 \
        && grep -qx 'nvim-ok' "$HOME/p0-nvim-startup.txt"; then
    ok "nvim arranque real (headless edita fichero)"
else
    bad "nvim arranque real (headless)"
    cat "$LOGS/nvim-startup.log" 2>/dev/null | head -20 || true
fi
# Gate funcional finito de Neovim (CI-010): no basta --version.
nvim_gate="$(dirname "$SELF")/android-neovim-functional-gate.sh"
[ -f "$nvim_gate" ] || nvim_gate="$PREFIX/bin/android-neovim-functional-gate.sh"
if timeout 120 bash "$nvim_gate" "$PREFIX/bin/nvim" \
        > "$LOGS/neovim-functional-gate.json" 2> \
        "$LOGS/neovim-functional-gate.err"; then
    ok "gate funcional Neovim (runtime/Lua/LPeg/edición/ejecución)"
else
    bad "gate funcional Neovim (CI-010)"
    cat "$LOGS/neovim-functional-gate.err" 2>/dev/null | head -20 || true
fi
# Fish está en las semillas: se retira y se reañade por Nix nativo para
# exponer la colisión flex 2.7.24/2.7.23 (E2) mediante el hook.
prof_json=$(profile_json || true)
if [ -n "$prof_json" ] && json_has_pkg "$prof_json" fish; then
    if run_pkg 1200 remove fish > "$LOGS/remove-fish.log" 2>&1; then
        ok "pkg remove fish (para probar alta nativa)"
    else
        bad "pkg remove fish"; tail -n 20 "$LOGS/remove-fish.log" || true
    fi
elif [ -n "$prof_json" ]; then
    bad "perfil sin fish esperado tras bootstrap (no se omite prueba E2)"
else
    bad "no se pudo leer el perfil JSON para comprobar fish"
fi
fish_store=$(awk -F'\t' '$1 == "fish" { print $3; exit }' "$CONF_DIR/catalog.tsv" 2>/dev/null || true)
if [ -n "$fish_store" ] \
        && run_nix 3600 profile add --profile "$PROFILE" termux#fish \
            > "$LOGS/nix-profile-add-fish.log" 2>&1; then
    ok "nix profile add termux#fish (E2 flex/cierre S1 nativo)"
else
    bad "nix profile add fish nativo (E2)"
    tail -n 50 "$LOGS/nix-profile-add-fish.log" 2>/dev/null || true
fi
prof_fish=$(profile_json || true)
if [ -n "$fish_store" ] && [ -n "$prof_fish" ] \
        && python3 - "$prof_fish" "$fish_store" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
want = sys.argv[2]
el = (data.get("elements") or {}).get("fish")
if not isinstance(el, dict) or not el.get("active", True):
    sys.exit(2)
if (el.get("storePaths") or []) != [want]:
    sys.exit(3)
attr = str(el.get("attrPath", ""))
if not attr.endswith(".fish"):
    sys.exit(4)
if el.get("originalUrl") not in ("flake:termux", "termux"):
    sys.exit(5)
PY
then
    ok "fish del perfil coincide con outPath del catálogo (paridad derivación)"
else
    bad "fish del perfil no coincide con el catálogo/attr del flake"
fi
if [ -x "$PREFIX/bin/fish" ] \
        && [ "$(timeout 30 "$PREFIX/bin/fish" -c 'echo fish-ok' 2>/dev/null)" = "fish-ok" ]; then
    ok "fish -c 'echo fish-ok'"
else
    bad "fish no ejecuta tras alta nativa"
fi
# Vim nativo: retirar por pkg y reañadir por `nix profile add`.
if run_pkg 1200 remove vim > "$LOGS/remove-vim.log" 2>&1; then
    if run_nix 3600 profile add --profile "$PROFILE" termux#vim \
            > "$LOGS/nix-profile-add-vim.log" 2>&1; then
        ok "nix profile add termux#vim (E2 libsodium nativo)"
    else
        bad "nix profile add termux#vim"; tail -n 50 "$LOGS/nix-profile-add-vim.log" || true
    fi
    if timeout 30 "$PREFIX/bin/vim" --version >/dev/null 2>&1; then
        ok "vim ejecuta tras alta nativa"
    else
        bad "vim no ejecuta tras alta nativa"
    fi
else
    bad "pkg remove vim"; tail -n 20 "$LOGS/remove-vim.log" || true
fi

# 6. E3/E4: alias personalizados, fuentes opt-in, registro/config unificados.
if run_nix 120 registry add p0-custom "path:$PREFIX/nix/etc/termux-flake" \
        > "$LOGS/registry-add-custom.log" 2>&1; then
    ok "alias personalizado de registro añadido"
else
    bad "nix registry add p0-custom"
fi
if run_nix 120 registry add termux "path:$PREFIX/nix/etc/termux-flake" \
        > "$LOGS/registry-add-user-termux.log" 2>&1; then
    ok "alias temporal de usuario termux añadido (caso E3)"
else
    bad "nix registry add usuario termux"
fi
for src in termux-glibc termux-x11 termux-root termux-tur termux-tur-on-device \
           termux-tur-continuous termux-tur-multilib termux-tur-hacking termux-tur-nightly; do
    if run_pkg 120 repo enable "$src" > "$LOGS/repo-enable-$src.log" 2>&1; then
        ok "pkg repo enable $src"
    else
        bad "pkg repo enable $src"; tail -n 10 "$LOGS/repo-enable-$src.log" || true
    fi
done
if run_pkg 1200 update > "$LOGS/pkg-update-sources.log" 2>&1; then
    ok "pkg update con todas las fuentes opt-in (catálogos/flakes firmados)"
else
    bad "pkg update fuentes"; tail -n 60 "$LOGS/pkg-update-sources.log" || true
fi
reg_json="$CONF_DIR/flake-registry.json"
if python3 - "$reg_json" <<'PY'
import json, sys
try: d = json.load(open(sys.argv[1]))
except Exception: raise SystemExit(1)
ids = {e.get("from", {}).get("id") for e in d.get("flakes", [])}
need = {"termux", "templates",
        "termux-glibc", "termux-x11", "termux-root", "termux-tur",
        "termux-tur-on-device", "termux-tur-continuous",
        "termux-tur-multilib", "termux-tur-hacking", "termux-tur-nightly"}
missing = sorted(need - ids)
if missing:
    sys.stderr.write("faltan ids: %s\n" % missing)
    raise SystemExit(1)
for fid in need:
    for e in d["flakes"]:
        if e.get("from", {}).get("id") == fid:
            p = e.get("to", {}).get("path", "")
            if not p:
                sys.stderr.write("id sin path: %s\n" % fid); raise SystemExit(1)
PY
then
    ok "flake-registry global conserva termux/templates/fuentes (alias p0-custom vive en registro user)"
else
    bad "flake-registry incompleto tras pkg update"
    python3 -m json.tool "$reg_json" 2>/dev/null | head -40 || true
fi
for conf in "$CONF_DIR/nix.conf" "$PREFIX/etc/nix/nix.conf"; do
    if [ -f "$conf" ] && grep -Eq '^require-sigs = true$' "$conf" \
            && grep -q 'extra-substituters = .*repos/termux-glibc/' "$conf" \
            && grep -q 'repos/termux-x11/' "$conf" \
            && grep -q 'repos/termux-root/' "$conf" \
            && grep -q 'repos/termux-tur/' "$conf"; then
        ok "nix.conf unificado: $conf (main+fuentes+require-sigs)"
    else
        bad "nix.conf desincronizado o incompleto: $conf"
        cat "$conf" 2>/dev/null | tail -20 || true
    fi
done
if timeout 60 nix config show > "$LOGS/nix-config-sources.log" 2>&1 \
        && grep -q 'repos/termux-glibc/' "$LOGS/nix-config-sources.log" \
        && grep -q 'require-sigs = true' "$LOGS/nix-config-sources.log"; then
    ok "nix config show efectivo ve substituters por fuente y require-sigs"
else
    bad "nix config show no ve config de fuentes"
    grep -E 'substituters|require-sigs' "$LOGS/nix-config-sources.log" | head -10 || true
fi
if timeout 60 nix registry list > "$LOGS/nix-registry-list-sources.log" 2>&1 \
        && grep -Eq '^global[[:space:]]+flake:termux-glibc[[:space:]]+path:' "$LOGS/nix-registry-list-sources.log" \
        && grep -Eq '^user[[:space:]]+flake:p0-custom[[:space:]]+path:' "$LOGS/nix-registry-list-sources.log"; then
    ok "nix registry list global+user tras sincronizar fuentes"
else
    bad "nix registry list sin fuentes globales/alias usuario"
    cat "$LOGS/nix-registry-list-sources.log" 2>/dev/null | head -30 || true
fi
# Quitar SOLO el alias temporal de usuario de termux; el global sigue.
if run_nix 120 registry remove termux > "$LOGS/registry-remove-user-termux.log" 2>&1; then
    if timeout 60 nix registry list > "$LOGS/nix-registry-list-after-remove.log" 2>&1 \
            && grep -Eq '^global[[:space:]]+flake:termux[[:space:]]+path:' "$LOGS/nix-registry-list-after-remove.log" \
            && grep -Eq '^user[[:space:]]+flake:p0-custom[[:space:]]+path:' "$LOGS/nix-registry-list-after-remove.log" \
            && ! grep -Eq '^user[[:space:]]+flake:termux[[:space:]]+path:' "$LOGS/nix-registry-list-after-remove.log"; then
        ok "retirar alias temporal de usuario no toca global termux ni p0-custom"
    else
        bad "estado de registro incorrecto tras quitar alias temporal"
    fi
else
    bad "nix registry remove termux (alias usuario)"
fi
# Disable/reenable: solo quita/restaura ese ID conservando snapshot.
if run_pkg 120 repo disable termux-x11 > "$LOGS/repo-disable-x11.log" 2>&1; then
    ok "pkg repo disable termux-x11"
else
    bad "pkg repo disable termux-x11"
fi
if python3 - "$reg_json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
ids = {e.get("from", {}).get("id") for e in d.get("flakes", [])}
assert "termux-x11" not in ids, ids
assert {"termux", "templates", "termux-glibc", "termux-root"} <= ids, ids
PY
then
    ok "disable termux-x11: solo retira ese ID (resto y alias conservados)"
else
    bad "disable termux-x11 alteró otros IDs/alias"
fi
if run_pkg 120 repo enable termux-x11 > "$LOGS/repo-reenable-x11.log" 2>&1; then
    ok "pkg repo enable termux-x11 sin update (restaura snapshot)"
else
    bad "pkg repo enable termux-x11"
fi
if python3 - "$reg_json" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
for e in d.get("flakes", []):
    if e.get("from", {}).get("id") == "termux-x11":
        p = e.get("to", {}).get("path", "")
        assert os.path.isfile(os.path.join(p, "flake.nix")), p
        assert os.path.isfile(os.path.join(p, "flake.lock")), p
        break
else:
    raise SystemExit("termux-x11 no restaurado")
PY
then
    ok "reenable termux-x11 restaura registro con snapshot local válido"
else
    bad "reenable termux-x11 no restauró registro/snapshot"
fi

# Canarios inocuos de fuentes y ejecución de glibc-runner (E5/E6).
run_nix 1800 build --no-link --print-out-paths --max-jobs 0 termux-x11#xeyes \
    > "$LOGS/build-xeyes.log" 2>&1 \
    && ok "nix build --max-jobs 0 termux-x11#xeyes" \
    || { bad "nix build termux-x11#xeyes"; tail -n 20 "$LOGS/build-xeyes.log" || true; }
run_nix 1800 build --no-link --print-out-paths --max-jobs 0 termux-root#btop \
    > "$LOGS/build-btop.log" 2>&1 \
    && ok "nix build --max-jobs 0 termux-root#btop" \
    || { bad "nix build termux-root#btop"; tail -n 20 "$LOGS/build-btop.log" || true; }
run_nix 1800 build --no-link --print-out-paths --max-jobs 0 termux-tur-on-device#nqp \
    > "$LOGS/build-nqp.log" 2>&1 \
    && ok "nix build --max-jobs 0 termux-tur-on-device#nqp (cimiento cruzado)" \
    || { bad "nix build termux-tur-on-device#nqp"; tail -n 20 "$LOGS/build-nqp.log" || true; }
if run_nix 1800 profile add --profile "$PROFILE" --option max-jobs 0 \
        termux-glibc#glibc termux-glibc#glibc-runner termux-glibc#binutils-glibc \
        > "$LOGS/nix-profile-add-glibc-runner.log" 2>&1; then
    ok "nix profile add termux-glibc (glibc/glibc-runner/binutils, solo sustitución)"
else
    bad "nix profile add termux-glibc (glibc/glibc-runner/binutils)"
    tail -n 60 "$LOGS/nix-profile-add-glibc-runner.log" || true
fi
for rel in bin/grun glibc/bin/grun glibc/etc/glibc-runner.bashrc; do
    if [ -e "$PREFIX/$rel" ] && [ -e "$(readlink -f "$PREFIX/$rel" 2>/dev/null)" ]; then
        ok "enlace E6 resuelve: $rel"
    else
        bad "enlace E6 ausente/colgante: $rel"
    fi
done
if [ -x "$PREFIX/bin/grun" ] && [ -x "$PREFIX/glibc/bin/bash" ] \
        && SHELL="$PREFIX/glibc/bin/bash" timeout 90 "$PREFIX/bin/grun" -s -t 'echo grun-ok' \
            > "$LOGS/grun-run.log" 2>&1 \
        && grep -qx 'grun-ok' "$LOGS/grun-run.log"; then
    ok "grun -s -t ejecuta shell glibc real (E6)"
else
    bad "grun no ejecuta shell glibc real (E6)"
    tail -n 20 "$LOGS/grun-run.log" 2>/dev/null || true
fi
if [ -e "$PREFIX/glibc/bin/ld.bfd" ] \
        && [ -e "$(readlink -f "$PREFIX/glibc/bin/ld.bfd" 2>/dev/null)" ] \
        && timeout 60 "$PREFIX/glibc/bin/ld.bfd" --version \
            > "$LOGS/ld-bfd-version.log" 2>&1 \
        && grep -qi 'GNU ld' "$LOGS/ld-bfd-version.log"; then
    ok "alias glibc/bin/ld.bfd resuelve y ejecuta GNU ld (E6)"
else
    bad "alias glibc/bin/ld.bfd ausente/colgante/no ejecuta (E6)"
    tail -n 20 "$LOGS/ld-bfd-version.log" 2>/dev/null || true
fi
if [ -x "$PREFIX/glibc/bin/gencat" ]; then
    # con stdin en PTY (MicroVM --pty) gencat sin argumentos lee stdin y se
    # cuelga hasta el timeout; </dev/null garantiza EOF y prueba solo el ELF.
    if timeout 60 "$PREFIX/glibc/bin/gencat" </dev/null >/dev/null 2>&1; then
        ok "glibc/bin/gencat ejecuta"
    else
        # gencat sin argumentos devuelve uso no-cero; comprobar que no es fallo de loader.
        if timeout 60 "$PREFIX/glibc/bin/gencat" </dev/null 2>&1 | grep -Eiq 'usage|gencat'; then
            ok "glibc/bin/gencat ejecuta (muestra uso)"
        else
            bad "glibc/bin/gencat no ejecuta"
        fi
    fi
else
    if run_nix 3600 profile add --profile "$PROFILE" --option max-jobs 0 termux-glibc#glibc \
            > "$LOGS/nix-profile-add-glibc.log" 2>&1 && [ -x "$PREFIX/glibc/bin/gencat" ]; then
        ok "termux-glibc#glibc materializa glibc/bin/gencat"
    else
        bad "gencat de glibc ausente (E6)"
        tail -n 30 "$LOGS/nix-profile-add-glibc.log" 2>/dev/null || true
    fi
fi
if [ "$("$PREFIX/bin/hello" 2>/dev/null)" = "Hello, world!" ] \
        && timeout 30 "$PREFIX/bin/vim" --version >/dev/null 2>&1; then
    ok "coexistencia Bionic (hello/vim) con glibc-runner"
else
    bad "coexistencia Bionic rota tras glibc"
fi

# 7. Perfil alternativo, idempotencia y GC conservando generaciones.
alt_prof="$HOME/p0-alt-profile"
def_gen=$(current_gen)
if run_nix 2400 profile add --profile "$alt_prof" --option max-jobs 0 termux#hello \
        > "$LOGS/alt-profile-add.log" 2>&1 \
        && run_nix 60 profile list --profile "$alt_prof" --json \
            > "$LOGS/alt-profile-list.json" 2>/dev/null \
        && grep -q -- '-hello-' "$LOGS/alt-profile-list.json"; then
    ok "perfil alternativo aislado (nix profile add --profile)"
else
    bad "perfil alternativo falló"; tail -n 20 "$LOGS/alt-profile-add.log" 2>/dev/null || true
fi
if [ "$(current_gen)" = "$def_gen" ]; then
    ok "perfil alternativo no altera generación por defecto"
else
    bad "perfil alternativo alteró perfil por defecto"
fi
if run_pkg 1800 upgrade > "$LOGS/pkg-upgrade-noop.log" 2>&1 \
        && grep -q 'todo está ya en la versión del catálogo' "$LOGS/pkg-upgrade-noop.log"; then
    ok "pkg upgrade idempotente (no-op honesto)"
else
    # Un update firmado pudo cambiar una versión recién; repetir una vez.
    if run_pkg 1800 upgrade > "$LOGS/pkg-upgrade-noop2.log" 2>&1 \
            && grep -q 'todo está ya en la versión del catálogo' "$LOGS/pkg-upgrade-noop2.log"; then
        ok "pkg upgrade idempotente (no-op honesto tras converger)"
    else
        bad "pkg upgrade no es no-op idempotente"
        tail -n 20 "$LOGS/pkg-upgrade-noop2.log" 2>/dev/null || true
    fi
fi
profile_paths() {
    run_nix 60 profile list --profile "$PROFILE" --json 2>/dev/null \
        | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except Exception: raise SystemExit(1)
out = set()
for el in d.get("elements", {}).values():
    if el.get("active", True):
        out.update(el.get("storePaths", []) or [])
for p in sorted(out): print(p)
' | sort -u
}
profile_paths > "$LOGS/profile-paths-before.txt" 2>/dev/null || true
links_before=$(readlink "$PROFILE" 2>/dev/null || true)
if run_nix 1800 profile upgrade --all > "$LOGS/nix-profile-upgrade.log" 2>&1 \
        && profile_paths > "$LOGS/profile-paths-after.txt" \
        && cmp -s "$LOGS/profile-paths-before.txt" "$LOGS/profile-paths-after.txt" \
        && [ -d "$(readlink -f "$PROFILE" 2>/dev/null)" ]; then
    ok "nix profile upgrade --all rc=0 conserva package set y activación"
else
    bad "nix profile upgrade --all alteró el package set o falló"
    tail -n 60 "$LOGS/nix-profile-upgrade.log" 2>/dev/null || true
    diff -u "$LOGS/profile-paths-before.txt" "$LOGS/profile-paths-after.txt" 2>/dev/null | head -40 || true
fi
links_mid=$(readlink "$PROFILE" 2>/dev/null || true)
if run_nix 1800 profile upgrade --all > "$LOGS/nix-profile-upgrade-noop.log" 2>&1 \
        && [ "$(readlink "$PROFILE" 2>/dev/null || true)" = "$links_mid" ]; then
    ok "segunda ejecución nix profile upgrade --all no-op (generación estable)"
else
    bad "segunda ejecución nix profile upgrade --all no fue no-op"
    echo "links: before=$links_before mid=$links_mid after=$(readlink "$PROFILE" 2>/dev/null || true)" \
        >> "$LOGS/nix-profile-upgrade-noop.log"
    tail -n 60 "$LOGS/nix-profile-upgrade-noop.log" 2>/dev/null || true
fi
gens_before=$(find "$(dirname "$PROFILE")" -maxdepth 1 -name "$(basename "$PROFILE")-*-link" -type l 2>/dev/null | wc -l)
if timeout 300 nix-store --gc > "$LOGS/nix-gc.log" 2>&1; then
    ok "nix-store --gc"
else
    bad "nix-store --gc"; tail -n 20 "$LOGS/nix-gc.log" || true
fi
gens_after=$(find "$(dirname "$PROFILE")" -maxdepth 1 -name "$(basename "$PROFILE")-*-link" -type l 2>/dev/null | wc -l)
if [ "$gens_after" -ge "$gens_before" ] && [ -x "$PREFIX/bin/hello" ] \
        && [ "$("$PREFIX/bin/hello" 2>/dev/null)" = "Hello, world!" ]; then
    ok "GC conserva generaciones y hello ejecuta"
else
    bad "GC perdió generaciones o rompió hello ($gens_before -> $gens_after)"
fi

# 8. Controles negativos aislados con el motor real (no tocan \$PREFIX).
neg="$HOME/p0-neg-$$"
neg_prefix="$neg/prefix"
neg_store="$neg/store"
neg_journal="$neg/activation.tsv"
rm -rf "$neg" 2>/dev/null || true
mkdir -p "$neg_prefix/bin" "$neg_store"
engine="$PREFIX/nix/bin/termux-nix-activate"
make_neg_pkg() { # dirname pkgname version [postinst]
    local d=$1 name=$2 ver=$3 post=${4-}
    mkdir -p "$neg_store/$d/bin" "$neg_store/$d/nix-support/control"
    printf '#!/bin/sh\necho %s\n' "$name" > "$neg_store/$d/bin/$name"
    chmod 755 "$neg_store/$d/bin/$name"
    printf 'pkg=%s\nversion=%s\narch=%s\n' "$name" "$ver" "$(uname -m)" \
        > "$neg_store/$d/nix-support/termux-meta"
    if [ -n "$post" ]; then
        printf '%s\n' "$post" > "$neg_store/$d/nix-support/control/postinst"
        chmod 755 "$neg_store/$d/nix-support/control/postinst"
    fi
}
make_neg_gen() { # gen_name pkgdir...
    local g=$1; shift
    local pkg rel
    rm -rf "$neg_store/$g"; mkdir -p "$neg_store/$g"
    for pkg in "$@"; do
        [ -d "$pkg/bin" ] || continue
        mkdir -p "$neg_store/$g/bin"
        for f in "$pkg"/bin/*; do
            [ -f "$f" ] && ln -sf "$f" "$neg_store/$g/bin/$(basename "$f")"
        done
        # también enlazar ficheros .py privados/públicos para pruebas py3
        while IFS= read -r rel; do
            [ -n "$rel" ] || continue
            mkdir -p "$neg_store/$g/$(dirname "$rel")"
            ln -sf "$pkg/$rel" "$neg_store/$g/$rel"
        done < <(cd "$pkg" && find . -type f ! -path './nix-support/*' | sed 's|^\./||')
    done
}
run_engine() { # prefix journal args...
    local pfx=$1 j=$2; shift 2
    timeout -k 10 600 env PREFIX="$pfx" \
        TERMUX_NIX_STATE_DIR="$(dirname "$j")" "$engine" \
        --prefix "$pfx" --store "$neg_store" --journal "$j" "$@"
}

# 8a. Error enmascarado (traceback con rc=0) revierte y no deja journal.
make_neg_pkg aaa-good good 1.0
make_neg_pkg bbb-bad bad 1.0 '#!/bin/sh
echo "Traceback (most recent call last):" >&2
echo "  fake debpython" >&2
exit 0'
make_neg_gen ngen-good "$neg_store/aaa-good"
make_neg_gen ngen-bad "$neg_store/bbb-bad"
mkdir -p "$neg_prefix/bin"
printf 'orig-py3compile\n' > "$neg_prefix/bin/py3compile"
printf 'orig-dpkg\n' > "$neg_prefix/bin/dpkg"
printf 'orig-alternatives\n' > "$neg_prefix/bin/update-alternatives"
if run_engine "$neg_prefix" "$neg_journal" --generation "$neg_store/ngen-good" \
        > "$LOGS/neg-good.log" 2>&1 \
        && [ -L "$neg_prefix/bin/good" ] \
        && grep -q 'termux-nix maint compat shim: py3compile' "$neg_prefix/bin/py3compile" \
        && grep -q 'termux-nix maint compat shim: dpkg' "$neg_prefix/bin/dpkg"; then
    ok "fixture aislado: activación correcta + shims instalados"
else
    bad "fixture aislado: activación inicial falló"
    tail -n 20 "$LOGS/neg-good.log" || true
fi
# En una instalación fresca el postinst es obligatorio (required=1):
# traceback con rc=0 debe abortar y revertir sin dejar enlaces.
bad_pref="$neg/prefix-masked"
bad_journal="$neg/activation-masked.tsv"
rm -rf "$bad_pref" "$neg/state-masked"
mkdir -p "$bad_pref/bin" "$neg/state-masked"
if ! run_engine "$bad_pref" "$bad_journal" --generation "$neg_store/ngen-bad" \
        > "$LOGS/neg-masked.log" 2>&1; then
    if [ ! -e "$bad_pref/bin/bad" ] \
            && grep -Eqi 'error enmascarado|falló postinst' "$LOGS/neg-masked.log"; then
        ok "fixture aislado: traceback rc=0 obligatorio detectado como failed-masked y revertido"
    else
        bad "fixture aislado: fallo enmascarado sin rollback/mensaje esperado"
        tail -n 20 "$LOGS/neg-masked.log" || true
    fi
else
    bad "fixture aislado: traceback rc=0 pasó como éxito"
fi
# Fixture dpkg-query fallando e ignorado con rc=0 (instalación fresca).
make_neg_pkg ccc-dq dq 1.0 '#!/bin/sh
dpkg-query -s noexiste || true
exit 0'
make_neg_gen ngen-dq "$neg_store/ccc-dq"
dq_pref="$neg/prefix-dq"
dq_journal="$neg/activation-dq.tsv"
rm -rf "$dq_pref" "$neg/state-dq"
mkdir -p "$dq_pref/bin" "$neg/state-dq"
if ! run_engine "$dq_pref" "$dq_journal" --generation "$neg_store/ngen-dq" \
        > "$LOGS/neg-dpkgquery.log" 2>&1 \
        && grep -Eqi 'error enmascarado|falló postinst' "$LOGS/neg-dpkgquery.log" \
        && [ ! -e "$dq_pref/bin/dq" ]; then
    ok "fixture aislado: error de dpkg-query rc=0 detectado y revertido"
else
    bad "fixture aislado: dpkg-query enmascarado no detectado"
    tail -n 20 "$LOGS/neg-dpkgquery.log" || true
fi
# Mantenimiento opcional en upgrade (required=0): fallo enmascarado queda
# pendiente y se reintenta idempotentemente cuando se arregla el script.
opt_pref="$neg/prefix-opt"
opt_journal="$neg/activation-opt.tsv"
opt_marker="$neg/opt-fixed"
opt_log="$neg/opt-run.log"
rm -rf "$opt_pref" "$neg/state-opt" "$opt_marker" "$opt_log"
mkdir -p "$opt_pref/bin" "$neg/state-opt"
make_neg_pkg eee-optbase optbase 1.0
make_neg_gen ngen-optbase "$neg_store/eee-optbase"
if ! run_engine "$opt_pref" "$opt_journal" --generation "$neg_store/ngen-optbase" \
        > "$LOGS/neg-opt-base.log" 2>&1; then
    bad "fixture aislado: base de pending opcional falló"
fi
make_neg_pkg fff-optpkg optpkg 1.0 "#!/bin/sh
if [ ! -f '$opt_marker' ]; then
  echo 'Traceback (most recent call last):' >&2
  exit 0
fi
echo retried >> '$opt_log'"
make_neg_gen ngen-optpkg "$neg_store/fff-optpkg"
if run_engine "$opt_pref" "$opt_journal" --generation "$neg_store/ngen-optpkg" \
        --upgrade-from "$neg_store/ngen-optbase" > "$LOGS/neg-opt.log" 2>&1 \
        && grep -q 'se continúa y queda pendiente' "$LOGS/neg-opt.log" \
        && grep -q 'failed-masked' "$(dirname "$opt_journal")/maintenance.log.tsv" 2>/dev/null; then
    : > "$opt_marker"
    make_neg_pkg ggg-optnext optnext 1.0
    make_neg_gen ngen-optnext "$neg_store/ggg-optnext"
    if run_engine "$opt_pref" "$opt_journal" --generation "$neg_store/ngen-optnext" \
            --upgrade-from "$neg_store/ngen-optpkg" > "$LOGS/neg-opt-retry.log" 2>&1 \
            && grep -qx 'retried' "$opt_log" \
            && grep -q 'reintento de postinst' "$LOGS/neg-opt-retry.log"; then
        ok "fixture aislado: pending opcional reintentado idempotentemente"
    else
        bad "fixture aislado: pending opcional no se reintentó"
        tail -n 20 "$LOGS/neg-opt-retry.log" || true
    fi
else
    bad "fixture aislado: fallo opcional no quedó pendiente"
    tail -n 20 "$LOGS/neg-opt.log" || true
fi
# Rollback explícito restaura binarios previos (dpkg/py3compile/alternatives).
if run_engine "$neg_prefix" "$neg_journal" --rollback \
        > "$LOGS/neg-rollback-shims.log" 2>&1; then
    if grep -qx 'orig-dpkg' "$neg_prefix/bin/dpkg" \
            && grep -qx 'orig-py3compile' "$neg_prefix/bin/py3compile" \
            && grep -qx 'orig-alternatives' "$neg_prefix/bin/update-alternatives"; then
        ok "rollback/deactivate restaura shims previos de mantenimiento/alternatives"
    else
        bad "rollback no restauró shims previos"
        ls -l "$neg_prefix/bin" || true
    fi
else
    bad "rollback del fixture aislado falló"
    tail -n 20 "$LOGS/neg-rollback-shims.log" || true
fi
# 8b. py3compile -p solo módulos públicos + -f/-V/py3clean.
make_neg_pkg ddd-pyp pyp 1.0 '#!/bin/sh
py3compile -p pyp
exit 0'
printf '%s\n' '#!/bin/sh
py3clean -p pyp || true' > "$neg_store/ddd-pyp/nix-support/control/prerm"
chmod 755 "$neg_store/ddd-pyp/nix-support/control/prerm"
mkdir -p "$neg_store/ddd-pyp/lib/python3.14/site-packages" "$neg_store/ddd-pyp/bin"
printf 'value = 1\n' > "$neg_store/ddd-pyp/lib/python3.14/site-packages/pub.py"
printf 'private = 1\n' > "$neg_store/ddd-pyp/bin/priv.py"
if [ -x "$PREFIX/bin/python3" ]; then
    ln -sf "$PREFIX/bin/python3" "$neg_prefix/bin/python3.14"
    ln -sf "$PREFIX/bin/python3" "$neg_prefix/bin/python3"
fi
make_neg_gen ngen-pyp "$neg_store/ddd-pyp"
rm -f "$neg_journal"
if run_engine "$neg_prefix" "$neg_journal" --generation "$neg_store/ngen-pyp" \
        > "$LOGS/neg-py3compile.log" 2>&1; then
    if ls "$neg_prefix"/lib/python3.14/site-packages/__pycache__/pub.*.pyc \
            >/dev/null 2>&1 \
            && [ ! -d "$neg_prefix/bin/__pycache__" ] \
            && [ ! -e "$neg_store/ddd-pyp/lib/python3.14/site-packages/__pycache__" ]; then
        ok "py3compile -p compila solo público en \$PREFIX y nunca en store"
    else
        bad "py3compile -p alcance/bytecode incorrecto"
        find "$neg_prefix" -name '*.pyc' -o -name '__pycache__' | head -20 || true
    fi
else
    bad "fixture py3compile falló"; tail -n 20 "$LOGS/neg-py3compile.log" || true
fi
if run_engine "$neg_prefix" "$neg_journal" --rollback > "$LOGS/neg-py3clean-rb.log" 2>&1 \
        && [ ! -d "$neg_prefix/lib/python3.14/site-packages/__pycache__" ]; then
    ok "py3clean en prerm de rollback limpia bytecode del prefijo"
else
    bad "py3clean no limpió bytecode en rollback"
    tail -n 20 "$LOGS/neg-py3clean-rb.log" 2>/dev/null || true
fi
# 8b-bis. E5: dos store paths del mismo paquete/versión/sha con distinto
# termux-deps en el cierre; el planificador P0.A elige uno y omite el duplicado.
e5="$neg/e5"
e5_store="$e5/store"
e5_prefix="$e5/prefix"
rm -rf "$e5" 2>/dev/null || true
mkdir -p "$e5_prefix/bin" "$e5_store/dupA/bin" "$e5_store/dupA/nix-support" \
    "$e5_store/dupB/bin" "$e5_store/dupB/nix-support" \
    "$e5_store/app/bin" "$e5_store/app/nix-support/control"
for d in dupA dupB; do
    printf '#!/bin/sh\necho dup\n' > "$e5_store/$d/bin/dup"
    chmod 755 "$e5_store/$d/bin/dup"
    printf 'pkg=dup\nversion=1.0\narch=%s\nurl=https://example.invalid/dup.deb\nsha256=deadbeef\n' \
        "$(uname -m)" > "$e5_store/$d/nix-support/termux-meta"
done
printf '/store/curlA\n' > "$e5_store/dupA/nix-support/termux-deps"
printf '/store/curlB\n' > "$e5_store/dupB/nix-support/termux-deps"
printf '#!/bin/sh\necho app\n' > "$e5_store/app/bin/app"
chmod 755 "$e5_store/app/bin/app"
printf 'pkg=app\nversion=1.0\narch=%s\n' "$(uname -m)" > "$e5_store/app/nix-support/termux-meta"
printf 'dup\n' > "$e5_store/app/nix-support/control/depends"
printf 'app\t1.0\t%s\n' "$e5_store/app" > "$e5/catalog.tsv"
: > "$e5/base.tsv"
printf '%s\n' "$e5_store/app" > "$e5/req.txt"
printf '%s\n' "$e5_store/app" "$e5_store/dupA" "$e5_store/dupB" > "$e5/clo.txt"
e5_helper="$PREFIX/nix/bin/termux-nix-closure.py"
if [ -f "$e5_helper" ] \
        && python3 "$e5_helper" plan --prefix "$e5_prefix" --store "$e5_store" \
            --catalog "$e5/catalog.tsv" --base "$e5/base.tsv" \
            --requested-file "$e5/req.txt" --closure-file "$e5/clo.txt" \
            --out "$e5/plan.json" > "$LOGS/neg-e5-plan.log" 2>&1 \
        && python3 - "$e5/plan.json" "$e5_store/dupA" "$e5_store/dupB" <<'PY'
import json, sys
plan = json.load(open(sys.argv[1]))
adds = set(plan.get("add") or [])
dups = [p for p in (sys.argv[2], sys.argv[3]) if p in adds]
if len(dups) != 1:
    raise SystemExit(f"se esperaba 1 duplicado seleccionado, hay {dups}")
if not any((s.get("reason", "").startswith("equivalente"))
           for s in plan.get("skipped") or []):
    raise SystemExit("no se registró el duplicado equivalente como skipped")
PY
then
    ok "fixture E5: dos store paths mismo paquete/versión con distinto cierre -> plan elige uno y omite duplicado"
else
    bad "fixture E5: planificador no deduplicó dos store paths equivalentes"
    tail -n 20 "$LOGS/neg-e5-plan.log" 2>/dev/null || true
fi

# 8c. Interrupción SIGKILL después de enlazar + recuperación de journal.
for point in before-link after-link before-maint-script; do
    fp="$neg/fault-$point"
    f_prefix="$fp/prefix"; f_journal="$fp/activation.tsv"
    rm -rf "$fp" 2>/dev/null || true
    mkdir -p "$f_prefix/bin"
    f_pkg="fff-fault-$point"
    make_neg_pkg "$f_pkg" "faultok" 1.0
    make_neg_gen "ngen-$point" "$neg_store/$f_pkg"
    TERMUX_NIX_FAULT_AT="$point" timeout -k 5 120 env PREFIX="$f_prefix" \
        TERMUX_NIX_STATE_DIR="$fp" "$engine" --prefix "$f_prefix" \
        --store "$neg_store" --journal "$f_journal" \
        --generation "$neg_store/ngen-$point" > "$LOGS/neg-fault-$point.log" 2>&1 || true
    if [ -f "$f_journal" ]; then
        if env PREFIX="$f_prefix" TERMUX_NIX_STATE_DIR="$fp" "$engine" \
                --prefix "$f_prefix" --store "$neg_store" \
                --journal "$f_journal" --rollback > "$LOGS/neg-fault-$point-rb.log" 2>&1 \
                && [ ! -e "$f_prefix/bin/faultok" ] && [ ! -e "$f_journal" ]; then
            ok "SIGKILL en $point: rollback recupera journal sin enlaces residuales"
        else
            bad "SIGKILL en $point: recuperación dejó residuos/journal"
            tail -n 20 "$LOGS/neg-fault-$point-rb.log" 2>/dev/null || true
        fi
    else
        # Puede morir antes de crear journal; no debe quedar enlace/en resto.
        if [ ! -e "$f_prefix/bin/faultok" ]; then
            ok "SIGKILL en $point: sin journal ni efectos residuales"
        else
            bad "SIGKILL en $point: enlace residual sin journal"
        fi
    fi
done

# 9. Bootstrap: firma/manifiesto negativo en destino aislado (nunca toca el
# respaldo APT en $PREFIX-n), protecciones cleanup, rollback a APT real,
# cleanup y reinstalación fresca.
tamper_man="$HOME/p0-tampered-manifest.json"
python3 - "$BOOT_MANIFEST" "$tamper_man" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
d["tampered"] = True
open(sys.argv[2], "w").write(json.dumps(d, sort_keys=True) + "\n")
PY
cp "$BOOT_MANIFEST.sig" "$tamper_man.sig" 2>/dev/null || :
neg_dest="$HOME/p0-neg-prepare-$$"
rm -rf "$neg_dest" "$neg_dest.sha256" 2>/dev/null || true
if run_boot 120 prepare --dest "$neg_dest" --artifact "$BOOT_ARTIFACT" \
        --manifest "$tamper_man" --sha256 "$(sha256sum "$BOOT_ARTIFACT" | awk '{print $1}')" \
        > "$LOGS/prepare-tampered.log" 2>&1; then
    bad "bootstrap prepare aceptó manifiesto alterado"
else
    ok "bootstrap prepare rechaza manifiesto/firma alterados"
fi
[ ! -e "$neg_dest" ] || { bad "prepare negativo dejó $neg_dest"; rm -rf "$neg_dest" || true; }
rm -rf "$neg_dest.sha256" 2>/dev/null || true
if run_boot 60 cleanup --dest "$PREFIX" --yes > "$LOGS/cleanup-active.log" 2>&1; then
    bad "cleanup aceptó borrar el prefijo activo"
else
    ok "cleanup rechaza el prefijo activo"
fi
if run_boot 60 cleanup --dest "$HOME" --yes > "$LOGS/cleanup-home.log" 2>&1; then
    bad "cleanup aceptó borrar HOME"
else
    ok "cleanup rechaza HOME"
fi
if [ -d "$PREFIX-n" ]; then
    if run_boot 60 cleanup --dest "$PREFIX-n" --yes > "$LOGS/cleanup-backup.log" 2>&1; then
        bad "cleanup aceptó borrar el respaldo APT del swap activo"
    else
        ok "cleanup rechaza el respaldo APT/old_prefix activo"
    fi
fi
if run_boot 3000 rollback --yes > "$LOGS/bootstrap-rollback.log" 2>&1; then
    ok "termux-nix-bootstrap rollback --yes (vuelta a APT)"
else
    bad "termux-nix-bootstrap rollback --yes"
    tail -n 30 "$LOGS/bootstrap-rollback.log" || true
fi
if [ -x "$PREFIX/bin/apt-get" ] && timeout 30 "$PREFIX/bin/apt-get" --version >/dev/null 2>&1; then
    ok "APT real operativo tras rollback"
else
    bad "APT real no operativo tras rollback"
fi
if grep -qx 'home-sentinel-p0' "$HOME/p0-home-sentinel.txt" 2>/dev/null \
        && grep -q 'max-jobs = 2' "$HOME/.config/nix/nix.conf" 2>/dev/null \
        && [ -f "$PREFIX/etc/p0-apt-sentinel" ] \
        && [ "$(sha256sum "$PREFIX/etc/p0-apt-sentinel" | cut -d' ' -f1)" = \
             "$(cat "$HOME/p0-apt-sentinel.sha256" 2>/dev/null)" ]; then
    ok "rollback preserva HOME, config personal y prefijo APT (sentinelas)"
else
    bad "rollback perdió sentinelas de HOME/config/APT"
fi
if [ -d "$PREFIX-n" ]; then
    if run_boot 1800 cleanup --dest "$PREFIX-n" --yes > "$LOGS/cleanup-old-nix.log" 2>&1 \
            && [ ! -e "$PREFIX-n" ]; then
        ok "cleanup elimina el prefijo Nix inactivo tras rollback"
    else
        bad "cleanup del prefijo Nix inactivo falló"
        tail -n 20 "$LOGS/cleanup-old-nix.log" || true
    fi
else
    bad "no quedó prefijo Nix inactivo en \$PREFIX-n tras rollback"
fi
if run_boot "${P0_PREPARE_TIMEOUT:-5400}" prepare --artifact "$BOOT_ARTIFACT" --manifest "$BOOT_MANIFEST" \
        > "$LOGS/bootstrap-reprepare.log" 2>&1 \
        && run_boot "${P0_INSTALL_TIMEOUT:-7200}" install --swap --yes > "$LOGS/bootstrap-reinstall.log" 2>&1; then
    ok "reinstalación fresca desde el mismo artefacto/manifiesto firmado"
else
    bad "reinstalación fresca del bootstrap falló"
    tail -n 30 "$LOGS/bootstrap-reprepare.log" 2>/dev/null || true
    tail -n 30 "$LOGS/bootstrap-reinstall.log" 2>/dev/null || true
fi
if [ -x "$PREFIX/nix/bin/termux-nix" ] \
        && timeout 60 nix --version 2>/dev/null | grep -q 'nix (Nix)' \
        && grep -qx 'home-sentinel-p0' "$HOME/p0-home-sentinel.txt" 2>/dev/null; then
    ok "Nix reinstalado ejecuta y HOME preservado"
else
    bad "Nix reinstalado incompleto o HOME perdido"
fi
if [ -f "$PREFIX-n/etc/p0-apt-sentinel" ] \
        && grep -qx 'apt-sentinel-p0' "$PREFIX-n/etc/p0-apt-sentinel" 2>/dev/null; then
    ok "prefijo APT anterior conservado como respaldo del swap"
else
    bad "sentinela del prefijo APT anterior ausente en respaldo"
fi

finish
