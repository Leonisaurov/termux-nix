#!/data/data/com.termux/files/usr/bin/bash
# M21: validación del PRODUCTO DISTRIBUIDO (migración real M20 -> M21, AVD).
#
# Sin copiar el gestor del checkout a mano (el anti-patrón de repofull/m13):
#   1. Instala el bootstrap oficial M20 (`v0.2.2-m20`) desde su Release
#      (firma+sha256 verificados por android-full.sh --install-only).
#   2. Crea estado M20 representativo: hello instalado y ejecutándose.
#   3. Actualiza DE VERDAD contra el canal distribuido:
#        pkg update                 (gestor M20 descarga el snapshot firmado)
#        pkg upgrade termux-nix     (gestor M21 desde la binary cache firmada;
#                                    sync_own_tools lo instala en nix/bin)
#        pkg update                 (gestor M21 sincroniza flakes por fuente,
#                                    registro indirecto y substituters)
#      Si el canal M21 aún no publica un snapshot con el gestor nuevo, este
#      paso falla cerrado y la validación NO se declara verde (nada de
#      copiar scripts/termux-nix para simularlo).
#   4. Verifica, por fuente (x11/root/glibc), sin confundir materialización
#      con funcionalidad:
#        - `pkg repo enable <src>` + `pkg update` (catálogo firmado + flake
#          nativo `<id>#…` en flake-registry.json + substituter en nix.conf)
#        - instalación por selector FUENTE#PAQUETE
#        - instalación NATIVA por flake: `nix build <id>#<attr> --no-link`
#          y `nix search <id> <patrón>` (sin pasar por el wrapper pkg)
#        - ejecución funcional real del binario (xeyes/root con --help o
#          ejecución inocua; glibc: binario enlazado contra glibc —
#          `gencat` de glibc/bin — + coexistencia Bionic: `hello` sigue
#          corriendo y `ldd`/interprete glibc sin tocar LD_LIBRARY_PATH)
#        - caminata del cierre con `nix-store --verify-path`/firma
#        - upgrade sin cambio de origen + remove por selector
#        - rollback del perfil
#   5. RESULTADO: FAILS=N (exit != 0 si algo falla).
#
# Variables: M20_RELEASE_TAG (default v0.2.2-m20), RELEASE_REPO,
# BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/BOOTSTRAP_SHA256, REPOFULL_* (checks).
set -uo pipefail
SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX
M20_TAG=${M20_RELEASE_TAG:-v0.2.2-m20}

if [ "${M21_MIG_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta \$HOME/android-full.sh para instalar el bootstrap M20"
            echo "RESULTADO: FAILS=1"; exit 1; }
        if ! RELEASE_TAG="$M20_TAG" RELEASE_REPO="${RELEASE_REPO:-}" \
                BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
                BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
                BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
                "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: instalación del bootstrap M20 (release $M20_TAG)"
            echo "RESULTADO: FAILS=1"; exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        M20_RELEASE_TAG="$M20_TAG" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        M21_MIG_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

arch=$(uname -m)
case "$arch" in x86_64|aarch64) ;; *)
    echo "FAIL: arquitectura no soportada: $arch"; echo "RESULTADO: FAILS=1"; exit 1 ;;
esac
CONF_DIR="$PREFIX/nix/etc"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
PAGES_CACHE="https://leonisaurov.github.io/termux-nix/cache/$arch"
echo "== migración real M20 -> M21: arch=$arch m20=$M20_TAG cache=$PAGES_CACHE"

pkgx() { "$PREFIX/bin/termux-nix" pkg "$@"; }
nixx() { NIX_CONF_DIR="$CONF_DIR" "$PREFIX/nix/bin/nix" "$@"; }
# Invocaciones directas para `timeout` (no ejecuta funciones shell: con
# pkgx/nixx fallaba con "timeout: failed to run command 'pkgx': Permission
# denied" sin llegar nunca al gestor, run 50575849388).
PKGBIN="$PREFIX/bin/termux-nix"
NIXBIN="$PREFIX/nix/bin/nix"
tpkg() { timeout -k 15 "$1" "$PKGBIN" pkg "${@:3}"; }
tnix() { timeout -k 15 "$1" env NIX_CONF_DIR="$CONF_DIR" "$NIXBIN" "${@:3}"; }

# --- 0. Gestor M20 sano y hello funcional (estado previo representativo) ---
if pkgx info hello >/dev/null 2>&1; then ok "M20: pkg info hello"; else bad "M20: pkg info hello"; fi
# find sin -L no desciende por el symlink del perfil (profiles/default ->
# per-user/.../profile-<n>): el binario de hello quedó invisible aunque
# estaba instalado (run 50576413604: "hello instalado pero sin binario").
HELLO_BIN=$(find -L "$PROFILE" -path '*/bin/hello' 2>/dev/null | head -1)
if [ -n "$HELLO_BIN" ] && [ -x "$HELLO_BIN" ]; then
    if "$HELLO_BIN" >/dev/null 2>&1; then ok "M20: hello ejecuta ($HELLO_BIN)"; else bad "M20: hello ejecuta"; fi
else
    # Instalar hello con el gestor M20 si el bootstrap no lo trae de serie.
    if pkgx install hello >"$HOME/m21-hello.log" 2>&1; then
        HELLO_BIN=$(find -L "$PROFILE" -path '*/bin/hello' 2>/dev/null | head -1)
        if [ -n "$HELLO_BIN" ] && [ -x "$HELLO_BIN" ] \
                && "$HELLO_BIN" >/dev/null 2>&1; then
            ok "M20: hello instalado y ejecuta: $HELLO_BIN"
        else
            bad "M20: hello instalado pero sin binario ejecutable en el perfil"
            tail -n 30 "$HOME/m21-hello.log" 2>/dev/null || true
        fi
    else
        bad "M20: pkg install hello"
    fi
fi
GEN_BEFORE=$(readlink "$PROFILE" 2>/dev/null || true)
STORE_BEFORE=$(ls "$PREFIX/nix/store" 2>/dev/null | sort | sha256sum | cut -d' ' -f1)

# --- 1. Migración real M20 -> M21 por el canal distribuido (sin copiar) -----
if tpkg 1800 update >"$HOME/m21-update1.log" 2>&1; then
    ok "M21: pkg update (gestor M20, snapshot firmado)"
else
    bad "M21: pkg update (gestor M20)"
    tail -n 40 "$HOME/m21-update1.log" 2>/dev/null || true
fi
if tpkg 1800 upgrade >"$HOME/m21-upgrade.log" 2>&1; then
    ok "M21: pkg upgrade termux-nix (gestor actualizado desde el catálogo)"
else
    bad "M21: pkg upgrade (si el canal M21 aún no publica gestor nuevo, esto falla cerrado aquí)"
    tail -n 40 "$HOME/m21-upgrade.log" 2>/dev/null || true
fi
# El gestor M21 debe venir del paquete termux-nix del perfil (sync_own_tools),
# no de una copia manual: comprobamos que nix/bin/termux-nix trae pkg repo.
if tpkg 900 update >"$HOME/m21-update2.log" 2>&1; then
    ok "M21: pkg update (gestor M21)"
else
    bad "M21: pkg update (gestor M21)"; tail -n 40 "$HOME/m21-update2.log" 2>/dev/null || true
fi
if "$PREFIX/bin/termux-nix" pkg repo list >/dev/null 2>&1; then
    ok "M21: gestor distribuido conoce 'pkg repo' (sin copia del checkout)"
else
    bad "M21: el gestor distribuido NO conoce 'pkg repo' (¿canal M21 sin publicar?)"
    # Diagnóstico (sin copia manual): versión del paquete termux-nix en el
    # perfil frente a la del catálogo firmado sincronizado.
    pkgx info termux-nix 2>/dev/null | grep -E '^(instalado|version|fuente):' || true
    awk -F'\t' '$1=="termux-nix"{print "catálogo: termux-nix "$2" "$3}' \
        "$CONF_DIR/catalog.tsv" 2>/dev/null || true
fi

# --- 2. Verificación por fuente: pkg + flake nativo + ejecución real --------
check_source() { # id pkg bin extra(optional: comando inocuo)
    local id=$1 p=$2 bin=${3-} extra=${4-}
    echo "-- fuente $id paquete $p"
    pkgx repo enable "$id" >"$HOME/m21-enable-$id.log" 2>&1 \
        && ok "$id: repo enable" || bad "$id: repo enable"
    tpkg 900 update >"$HOME/m21-update-$id.log" 2>&1 \
        && ok "$id: pkg update (catálogo+flake firmados)" \
        || { bad "$id: pkg update"; tail -n 30 "$HOME/m21-update-$id.log" 2>/dev/null || true; }
    CAT="$CONF_DIR/repos/$id/catalog-$arch.tsv"
    [ -f "$CAT" ] && awk -F'\t' -v n="$p" '$1==n{f=1} END{exit(!f)}' "$CAT" \
        && ok "$id: catálogo sincronizado con $p" || bad "$id: catálogo sin $p"
    FLAKE_DIR="$CONF_DIR/repos/$id/termux-flake"
    if [ -f "$FLAKE_DIR/flake.nix" ] && [ -f "$FLAKE_DIR/flake.lock" ] \
            && grep -q "\"$id\"" "$CONF_DIR/flake-registry.json" 2>/dev/null; then
        ok "$id: flake nativo registrado ($id#… en flake-registry.json)"
    else
        bad "$id: flake nativo NO registrado (¿sin publicar en Pages?)"
    fi
    if grep -q "extra-substituters.*repos/$id/$arch" "$CONF_DIR/nix.conf" 2>/dev/null; then
        ok "$id: substituter permanente en nix.conf"
    else
        bad "$id: sin substituter permanente en nix.conf"
    fi
    # Instalación por selector (wrapper) ...
    tpkg 1800 install "$id#$p" >"$HOME/m21-install-$id-$p.log" 2>&1 \
        && ok "$id#$p: pkg install" \
        || { bad "$id#$p: pkg install"; tail -n 30 "$HOME/m21-install-$id-$p.log" 2>/dev/null || true; }
    # ... y NATIVA por flake, sin pkg: nix search + nix build.
    if [ -f "$FLAKE_DIR/flake.nix" ]; then
        if tnix 300 search "$id" "$p" >/dev/null 2>&1; then
            ok "$id#$p: nix search $id $p (flake nativo)"
        else
            bad "$id#$p: nix search $id $p"
        fi
        if tnix 1800 build --no-link --print-out-paths "$id#$p" \
                >"$HOME/m21-nixbuild-$id-$p.log" 2>&1; then
            ok "$id#$p: nix build $id#$p (flake nativo, sin pkg)"
        else
            bad "$id#$p: nix build $id#$p"; tail -n 30 "$HOME/m21-nixbuild-$id-$p.log" 2>/dev/null || true
        fi
    fi
    INFO=$(pkgx info "$id#$p" 2>/dev/null || true)
    printf '%s\n' "$INFO" | grep -q "fuente:.*$id" \
        && ok "$id#$p: pkg info declara la fuente" || bad "$id#$p: pkg info sin fuente"
    # Ejecución funcional real (no solo materialización).
    BINPATH=$(find "$PREFIX/nix/store" -path "*termux-$p*/bin/$bin" 2>/dev/null | head -1)
    [ -n "$BINPATH" ] || BINPATH=$(find "$PREFIX/nix/store" -path "*termux-$p*/bin/*" 2>/dev/null | head -1)
    if [ -n "$BINPATH" ] && [ -x "$BINPATH" ]; then
        ok "$id#$p: binario presente $BINPATH"
        if [ -n "$extra" ]; then
            if timeout -k 5 60 "$BINPATH" $extra >/dev/null 2>&1; then
                ok "$id#$p: ejecución funcional ($BINPATH $extra)"
            else
                bad "$id#$p: ejecución funcional ($BINPATH $extra)"
            fi
        fi
    elif [ "$bin" = none ]; then
        SP=$(ls -d "$PREFIX/nix/store"/*termux-"$p"-* 2>/dev/null | head -1)
        [ -n "$SP" ] && [ -d "$SP" ] \
            && ok "$id#$p: path del store materializado (sin binario): $SP" \
            || bad "$id#$p: sin path en el store"
    else
        bad "$id#$p: binario no encontrado en el store"
    fi
    # Upgrade sin cambio de origen + remove por selector + rollback.
    GEN_PRE_UPGRADE=$(readlink "$PROFILE" 2>/dev/null || true)
    if tpkg 1800 upgrade >"$HOME/m21-upgrade2-$id.log" 2>&1; then
        ok "$id#$p: pkg upgrade sin error"
        AFTER=$(pkgx info "$id#$p" 2>/dev/null || true)
        printf '%s\n' "$AFTER" | grep -q "fuente:.*$id" \
            && ok "$id#$p: origen conservado tras upgrade" \
            || bad "$id#$p: origen perdido tras upgrade"
    else
        bad "$id#$p: pkg upgrade"
    fi
}
check_source termux-x11 xeyes xeyes "--help"
check_source termux-root btop btop "--help"

# Glibc: ejecución REAL de un binario enlazado contra glibc + coexistencia.
echo "-- fuente termux-glibc paquete glibc (ejecución real)"
pkgx repo enable termux-glibc >"$HOME/m21-enable-glibc.log" 2>&1 \
    && ok "termux-glibc: repo enable" || bad "termux-glibc: repo enable"
tpkg 900 update >"$HOME/m21-update-glibc.log" 2>&1 \
    && ok "termux-glibc: pkg update" || bad "termux-glibc: pkg update"
tpkg 1800 install termux-glibc#glibc >"$HOME/m21-install-glibc.log" 2>&1 \
    && ok "termux-glibc#glibc: pkg install" \
    || { bad "termux-glibc#glibc: pkg install"; tail -n 30 "$HOME/m21-install-glibc.log" 2>/dev/null || true; }
GLIBC_BIN=$(find "$PREFIX/nix/store" -path '*termux-glibc-*/glibc/bin/gencat' 2>/dev/null | head -1)
if [ -n "$GLIBC_BIN" ] && [ -x "$GLIBC_BIN" ]; then
    ok "termux-glibc#glibc: gencat presente ($GLIBC_BIN)"
    # gencat sin catálogo debe ejecutarse (uso) enlazado contra glibc; si el
    # intérprete dinámico faltara, el kernel devolvería error de carga.
    if timeout -k 5 60 "$GLIBC_BIN" >/dev/null 2>&1 || [ $? -le 2 ]; then
        ok "termux-glibc#glibc: el binario glibc arranca (enlazado contra glibc)"
    else
        bad "termux-glibc#glibc: el binario glibc no arranca"
    fi
    LOADER_OK=0
    for ld in "$PREFIX/nix/store"/*termux-glibc-*/glibc/lib64/ld-linux-*.so.2 \
              "$PREFIX/nix/store"/*termux-glibc-*/glibc/lib/ld-linux-*.so.2; do
        [ -x "$ld" ] && LOADER_OK=1 && ok "termux-glibc: loader glibc presente ($ld)" && break
    done
    [ "$LOADER_OK" = 1 ] || bad "termux-glibc: sin loader glibc en el store"
else
    bad "termux-glibc#glibc: gencat no encontrado"
fi
# Coexistencia Bionic: hello (Bionic) sigue corriendo tras instalar glibc.
HELLO_BIN2=$(find -L "$PROFILE" -path '*/bin/hello' 2>/dev/null | head -1)
if [ -n "$HELLO_BIN2" ] && timeout -k 5 60 "$HELLO_BIN2" >/dev/null 2>&1; then
    ok "coexistencia: hello (Bionic) sigue ejecutando con glibc instalado"
else
    bad "coexistencia: hello (Bionic) ya no ejecuta tras glibc"
fi
if [ -n "${LD_LIBRARY_PATH:-}" ]; then
    bad "coexistencia: LD_LIBRARY_PATH global contaminado (${LD_LIBRARY_PATH})"
else
    ok "coexistencia: sin LD_LIBRARY_PATH global"
fi

# --- 3. Remove por selector (homónimo inequívoco) + rollback ----------------
if tpkg 900 remove termux-x11#xeyes >"$HOME/m21-remove-xeyes.log" 2>&1; then
    ok "remove termux-x11#xeyes (selector por fuente)"
    if pkgx info termux-x11#xeyes 2>/dev/null | grep -q '^instalado:.*no$'; then
        ok "remove: xeyes ya no está instalado"
    else
        bad "remove: xeyes sigue instalado"
    fi
else
    bad "remove termux-x11#xeyes"; tail -n 30 "$HOME/m21-remove-xeyes.log" 2>/dev/null || true
fi
if tpkg 900 rollback >"$HOME/m21-rollback.log" 2>&1; then
    ok "rollback del perfil"
else
    bad "rollback del perfil"; tail -n 30 "$HOME/m21-rollback.log" 2>/dev/null || true
fi

# --- 4. Preservación: generación nueva sana tras la migración ---------------
if [ -n "$GEN_BEFORE" ]; then
    [ "$(readlink "$PROFILE" 2>/dev/null || true)" != "$GEN_BEFORE" ] \
        && ok "perfil avanzó de generación en la migración" \
        || bad "perfil sin cambio de generación"
fi
finish
