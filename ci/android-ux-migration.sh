#!/data/data/com.termux/files/usr/bin/bash
# Migración real m19 -> m20 en Android (AVD), sin staging ni copia de scripts:
#   1. instala el bootstrap m19 real desde la release oficial (firma y sha
#      verificados por android-full.sh --install-only);
#   2. crea estado m19 representativo: hello instalado y funcionando, proyecto
#      legado con ruta absoluta + flake.lock real, HOME con permisos propios,
#      entrada personalizada en nix.conf y, si se puede, vim (alternatives);
#   3. guarda una instantánea (hashes/modos, perfil/generaciones, lista del
#      store, sha del gestor) antes de tocar nada;
#   4. actualiza de verdad contra Pages oficial:
#        pkg update             (gestor m19 descarga el snapshot m20 firmado)
#        pkg upgrade termux-nix (gestor nuevo desde el catálogo, sin copiar)
#        pkg update             (gestor nuevo sincroniza ruta estable, registro,
#                                plantillas y configuración distribuida)
#   5. verifica preservación de HOME/store/perfil/generaciones/lockfile,
#      doctor/reconcile idempotentes, plantillas, alternatives/coexistencia y
#      rollback del perfil;
#   6. termina con el estado migrado sano y "RESULTADO: FAILS=N".
#
# Variables: M19_RELEASE_TAG (default m19; RELEASE_TAG se acepta como alias
# histórico), RELEASE_REPO, BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/BOOTSTRAP_SHA256.
# No hay URL de staging: el catálogo sale de
# https://leonisaurov.github.io/termux-nix/cache/<arch> y el bootstrap de la
# release oficial, sin overrides manuales de red.
set -uo pipefail
SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX
M19_TAG=${M19_RELEASE_TAG:-${RELEASE_TAG:-m19}}

if [ "${UX_MIG_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta $HOME/android-full.sh para instalar el bootstrap m19"
            echo "RESULTADO: FAILS=1"
            exit 1
        }
        if ! RELEASE_TAG="$M19_TAG" \
                RELEASE_REPO="${RELEASE_REPO:-}" \
                BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
                BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
                BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
                "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: instalación del bootstrap m19 (release $M19_TAG)"
            echo "RESULTADO: FAILS=1"
            exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        M19_RELEASE_TAG="$M19_TAG" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        UX_MIG_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

arch=$(uname -m)
case "$arch" in
    x86_64|aarch64) ;;
    *) echo "FAIL: arquitectura no soportada: $arch"; echo "RESULTADO: FAILS=1"; exit 1 ;;
esac
PAGES_CACHE="https://leonisaurov.github.io/termux-nix/cache/$arch"
CONF_DIR="$PREFIX/nix/etc"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
OLD_PROJ="$HOME/ux-mig-proyecto"
STATE_BEFORE="$HOME/ux-mig-before"
mkdir -p "$STATE_BEFORE"
echo "== migración real m19 -> m20: uid=$(id -u 2>/dev/null) arch=$arch m19=$M19_TAG cache=$PAGES_CACHE"
[ -x "$PREFIX/bin/nix" ] || [ -L "$PREFIX/bin/nix" ] || {
    bad "nix no disponible en el prefijo"; finish
}
[ -f "$PREFIX/nix/bin/termux-nix" ] || {
    bad "no existe el gestor en $PREFIX/nix/bin/termux-nix"; finish
}
if grep -q 'nix/bin/termux-nix' "$PREFIX/bin/pkg" 2>/dev/null; then
    ok "bin/pkg es el shim de termux-nix (despacha a Nix)"
else
    bad "bin/pkg no parece el shim de termux-nix"
fi

export TERMUX_PKG_NO_MIRROR_SELECT=1

resolve_profile() {
    local link=$PROFILE target
    while [ -L "$link" ]; do
        target=$(readlink "$link") || return 1
        case "$target" in
            /*) link=$target ;;
            *) link=$(dirname "$link")/$target ;;
        esac
    done
    printf '%s\n' "$link"
}

link_target() { # enlace -> destino resuelto
    local link=$1 target
    while [ -L "$link" ]; do
        target=$(readlink "$link") || return 1
        case "$target" in
            /*) link=$target ;;
            *) link=$(dirname "$link")/$target ;;
        esac
    done
    printf '%s\n' "$link"
}

normalize_path() { # ruta -> ruta normalizada sin //, ./ ni ..
    local p=$1 part out=''
    local -a parts=() stack=()
    IFS='/' read -r -a parts <<< "$p"
    for part in "${parts[@]}"; do
        case "$part" in
            ''|'.') continue ;;
            '..')
                if [ "${#stack[@]}" -gt 0 ]; then
                    local last=$(( ${#stack[@]} - 1 ))
                    stack=("${stack[@]:0:$last}")
                fi
                ;;
            *) stack+=("$part") ;;
        esac
    done
    for part in "${stack[@]}"; do
        out="$out/$part"
    done
    printf '%s\n' "${out:-/}"
}

# Enumerador común: imprime "nombre<TAB>destino" por cada enlace de generación
# del perfil (PROFILE, incluido perfil alterno). Enumera por glob/array sin
# seguir enlaces (nada de `ls` sobre el glob, que listaría el contenido del
# directorio destino) y normaliza el destino sin exigir que exista para poder
# detectar enlaces colgantes.
profile_generation_links() {
    local dir base entry name target
    dir=$(dirname "$PROFILE")
    base=$(basename "$PROFILE")
    local -a entries=() names=()
    shopt -s nullglob
    entries=("$dir/$base"-*-link)
    shopt -u nullglob
    [ "${#entries[@]}" -gt 0 ] || return 0
    for entry in "${entries[@]}"; do
        [ -L "$entry" ] || continue
        names+=("${entry##*/}")
    done
    [ "${#names[@]}" -gt 0 ] || return 0
    printf '%s\n' "${names[@]}" | LC_ALL=C sort | while IFS= read -r name; do
        target=$(link_target "$dir/$name" 2>/dev/null || true)
        [ -n "$target" ] || target="<ilegible>"
        printf '%s\t%s\n' "$name" "$(normalize_path "$target")"
    done
}

dump_generations() { # etiqueta (diagnóstico: no puntúa)
    local label=$1 name target n=0
    echo "-- generaciones [$label] perfil=$(resolve_profile 2>/dev/null || echo '?')"
    while IFS=$'\t' read -r name target; do
        [ -n "$name" ] || continue
        echo "   $name -> ${target##*/}"
        n=$((n+1))
    done < <(profile_generation_links)
    echo "   total=$n"
}

# "modo sha256" de un fichero, "modo dir" de un directorio o AUSENTE.
file_sig() {
    if [ -f "$1" ]; then
        printf '%s %s\n' "$(stat -c '%a' "$1" 2>/dev/null)" \
            "$(sha256sum "$1" | awk '{print $1}')"
    elif [ -d "$1" ]; then
        printf '%s dir\n' "$(stat -c '%a' "$1" 2>/dev/null)"
    else
        printf 'AUSENTE\n'
    fi
}

USER_PATHS=(
    "$HOME/ux-mig-home-marker.txt"
    "$HOME/ux-mig-dir"
    "$HOME/ux-mig-dir/inner.txt"
    "$HOME/.config/ux-mig"
    "$HOME/.config/ux-mig/config.txt"
)
user_manifest() {
    local p
    for p in "${USER_PATHS[@]}"; do
        printf '%s\t%s\n' "$p" "$(file_sig "$p")"
    done
}
project_manifest() {
    local f
    for f in "$OLD_PROJ/flake.nix" "$OLD_PROJ/flake.lock" "$OLD_PROJ/README.txt"; do
        printf '%s\t%s\n' "$f" "$(file_sig "$f")"
    done
}

# Path de store del elemento termux-nix del perfil (independiente de la
# versión del gestor: se identifica por nix-support/termux-meta).
manager_store_path() {
    NIX_CONF_DIR="$CONF_DIR" timeout -k 10 120 nix profile list \
        --profile "$PROFILE" --json 2>/dev/null | python3 -c '
import json, os, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
elements = data.get("elements") or {}
for _name, el in elements.items():
    candidates = []
    if isinstance(el, dict):
        if el.get("path"):
            candidates.append(el["path"])
        for p in el.get("storePaths") or []:
            if p not in candidates:
                candidates.append(p)
    for path in candidates:
        if not path:
            continue
        meta = os.path.join(path, "nix-support", "termux-meta")
        try:
            lines = open(meta, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        if "pkg=termux-nix" in lines:
            print(path)
            raise SystemExit(0)
'
}

nix_conf_val() { # key -> valor de nix config show (última línea, tras '=')
    timeout -k 10 60 nix config show "$1" 2>/dev/null | tr -d '\r' \
        | tail -n 1 | sed -E 's/^[^=]*=[[:space:]]*//; s/^[[:space:]]+//; s/[[:space:]]+$//'
}

first_cache_url() { # nix.conf -> primer substituter http(s) (como cache_base_url)
    sed -n 's/^substituters *= *//p' "$1" 2>/dev/null \
        | tr ' ' '\n' | grep -E '^https?://' | head -1 | sed 's:/*$::'
}

catalog_has() {
    awk -F'\t' -v n="$1" '$1 == n { found=1 } END { exit(found ? 0 : 1) }' \
        "$CONF_DIR/catalog.tsv" 2>/dev/null
}

# --------------------------------------------------------- estado m19 real ---
subs_m19=$(first_cache_url "$CONF_DIR/nix.conf")
if [ "$subs_m19" = "$PAGES_CACHE" ]; then
    ok "m19 apunta a Pages oficial ($subs_m19)"
else
    bad "m19 no apunta a Pages oficial: '${subs_m19:-<vacío>}' (el test no inyecta red)"
    finish
fi

if timeout -k 15 600 pkg install hello > "$HOME/ux-mig-install-hello.log" 2>&1; then
    ok "m19: pkg install hello"
else
    bad "m19: pkg install hello falló/timeout"
    tail -n 20 "$HOME/ux-mig-install-hello.log" 2>/dev/null || true
fi
if command -v hello >/dev/null 2>&1 \
        && timeout 60 hello 2>/dev/null | grep -q 'Hello, world!'; then
    ok "m19: hello ejecuta"
else
    bad "m19: hello no ejecuta antes de migrar"
fi

# Proyecto legado con la ruta absoluta antigua y lockfile real.
mkdir -p "$OLD_PROJ"
cat > "$OLD_PROJ/flake.nix" <<EOF
{
  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";
  outputs = { self, termux }:
    let
      system = "${arch}-android";
      pkgs = termux.packages.\${system};
    in {
      packages.\${system}.default = pkgs.hello;
    };
}
EOF
if (cd "$OLD_PROJ" && timeout -k 10 240 nix flake lock --offline \
        > "$HOME/ux-mig-old-lock.log" 2>&1) \
        && [ -f "$OLD_PROJ/flake.lock" ]; then
    ok "proyecto legado m19 con flake.lock real"
else
    bad "no se pudo crear el flake.lock real del proyecto legado m19"
    tail -n 20 "$HOME/ux-mig-old-lock.log" 2>/dev/null || true
fi
echo "contenido-usuario" > "$OLD_PROJ/README.txt"
chmod 644 "$OLD_PROJ/README.txt"
old_flake_before=$(sha256sum "$OLD_PROJ/flake.nix" | awk '{print $1}')
old_lock_before=$(sha256sum "$OLD_PROJ/flake.lock" | awk '{print $1}')
old_readme_before=$(sha256sum "$OLD_PROJ/README.txt" | awk '{print $1}')

# Permisos propios del usuario y marcador en HOME (700/600/700/640/750).
chmod 700 "$HOME"
printf 'home-marker-ux\n' > "$HOME/ux-mig-home-marker.txt"
chmod 600 "$HOME/ux-mig-home-marker.txt"
mkdir -p "$HOME/ux-mig-dir"
chmod 700 "$HOME/ux-mig-dir"
printf 'inner-ux\n' > "$HOME/ux-mig-dir/inner.txt"
chmod 640 "$HOME/ux-mig-dir/inner.txt"
mkdir -p "$HOME/.config/ux-mig"
chmod 750 "$HOME/.config/ux-mig"
printf 'config-ux\n' > "$HOME/.config/ux-mig/config.txt"
chmod 640 "$HOME/.config/ux-mig/config.txt"

# Configuración personalizada del usuario en nix.conf (se conserva el modo).
if ! grep -q '^# marcador-usuario-ux' "$CONF_DIR/nix.conf" 2>/dev/null; then
    printf '\n# marcador-usuario-ux\nmax-jobs = 2\n' >> "$CONF_DIR/nix.conf"
fi
nix_conf_mode_before=$(stat -c '%a' "$CONF_DIR/nix.conf" 2>/dev/null || true)
if grep -Eq '^[[:space:]]*http2[[:space:]]*=' "$CONF_DIR/nix.conf" 2>/dev/null; then
    http2_existed=1
    http2_before=$(grep -E '^[[:space:]]*http2[[:space:]]*=' "$CONF_DIR/nix.conf" | head -n1)
else
    http2_existed=0
    http2_before=''
fi

# Vim bajo m19: opcional, solo para reproducir alternatives heredadas. Si m19
# falla se registra la observación (SKIP visible), no se oculta, y el estado a
# preservar sigue siendo válido (sin vim).
if timeout -k 15 600 pkg install vim > "$HOME/ux-mig-m19-vim.log" 2>&1; then
    if timeout 120 vim --version >/dev/null 2>&1; then
        ok "m19: vim instalado y ejecuta (alternatives heredadas)"
    else
        skip "OBSERVACIÓN m19: pkg install vim dejó vim no ejecutable (ver ux-mig-m19-vim.log)"
    fi
else
    skip "OBSERVACIÓN m19: pkg install vim falló (bug de m19; ver ux-mig-m19-vim.log)"
fi

# ------------------------------------------------- instantánea antes de ir ---
profile_before=$(resolve_profile || true)
if [ -n "$profile_before" ] && [ -d "$profile_before" ]; then
    ok "perfil m19 resuelto: $profile_before"
else
    bad "no se pudo resolver el perfil m19"
fi
profile_generation_links > "$STATE_BEFORE/generations.txt"
ls -1 "$PREFIX/nix/store" 2>/dev/null > "$STATE_BEFORE/store.txt"
user_manifest > "$STATE_BEFORE/user.txt"
project_manifest > "$STATE_BEFORE/project.txt"
home_mode_before=$(stat -c '%a' "$HOME")
manager_sha_before=$(sha256sum "$PREFIX/nix/bin/termux-nix" | awk '{print $1}')
manager_path_before=$(manager_store_path)
pkg info termux-nix > "$STATE_BEFORE/termux-nix-info.txt" 2>&1 || true
current_before=$(readlink "$CONF_DIR/current" 2>/dev/null || true)
echo "antes: perfil=${profile_before:-?} generaciones=$(grep -c . "$STATE_BEFORE/generations.txt" || true) store=$(grep -c . "$STATE_BEFORE/store.txt" || true) gestor=${manager_path_before:-?}"
if [ -n "$manager_path_before" ]; then
    ok "gestor m19 instalado en el perfil: $manager_path_before"
else
    bad "no se pudo resolver el path de store de termux-nix en el perfil m19"
fi

# ------------------------------------------------------- actualización real --
dump_generations "antes-update-m19"
echo "== pkg update con el gestor m19 (snapshot oficial m20)"
if timeout -k 15 900 pkg update > "$HOME/ux-mig-update-m19.log" 2>&1; then
    ok "pkg update (m19) completa"
else
    bad "pkg update (m19) falló/timeout"
    tail -n 30 "$HOME/ux-mig-update-m19.log" 2>/dev/null || true
    finish
fi
dump_generations "tras-update-m19"
current_after_update=$(readlink "$CONF_DIR/current" 2>/dev/null || true)
if [ -n "$current_after_update" ] && [ "$current_after_update" != "$current_before" ]; then
    ok "snapshot activo cambió: ${current_before:-<legacy>} -> $current_after_update"
else
    bad "el snapshot activo no cambió (${current_before:-<vacío>} -> ${current_after_update:-<vacío>}); no hay upgrade real que validar"
fi
catalog_manager_path=$(awk -F'\t' '$1 == "termux-nix" { print $3; exit }' "$CONF_DIR/catalog.tsv" 2>/dev/null || true)
if [ -n "$catalog_manager_path" ] && [ "$catalog_manager_path" != "$manager_path_before" ]; then
    ok "el catálogo oficial trae un termux-nix nuevo: ${manager_path_before:-?} -> $catalog_manager_path"
else
    bad "el catálogo no trae un termux-nix distinto del instalado (${catalog_manager_path:-ausente} vs ${manager_path_before:-?})"
fi

echo "== pkg upgrade termux-nix (sin copiar scripts)"
if timeout -k 15 1800 pkg upgrade termux-nix > "$HOME/ux-mig-upgrade.log" 2>&1; then
    ok "pkg upgrade termux-nix completa"
else
    bad "pkg upgrade termux-nix falló/timeout"
    tail -n 30 "$HOME/ux-mig-upgrade.log" 2>/dev/null || true
fi
manager_sha_after=$(sha256sum "$PREFIX/nix/bin/termux-nix" | awk '{print $1}')
manager_path_after=$(manager_store_path)
pkg info termux-nix > "$HOME/ux-mig-termux-nix-info-after.txt" 2>&1 || true
pkg list-installed > "$HOME/ux-mig-list-installed.txt" 2>&1 || true
if { [ -n "$manager_sha_after" ] && [ "$manager_sha_after" != "$manager_sha_before" ]; } \
        || { [ -n "$manager_path_after" ] && [ "$manager_path_after" != "$manager_path_before" ]; }; then
    ok "el gestor cambió de verdad: sha ${manager_sha_before:0:12}… -> ${manager_sha_after:0:12}… path ${manager_path_before:-?} -> ${manager_path_after:-?}"
else
    bad "el gestor NO cambió tras pkg upgrade (sha/path iguales: ${manager_sha_before:0:12}… ${manager_path_before:-?})"
fi
if [ -n "$catalog_manager_path" ] && [ "$manager_path_after" = "$catalog_manager_path" ]; then
    ok "el gestor activo es el termux-nix del catálogo ($manager_path_after)"
else
    bad "el gestor activo no coincide con el catálogo (${manager_path_after:-?} != ${catalog_manager_path:-?})"
fi
if [ -n "$manager_path_after" ] \
        && cmp -s "$PREFIX/nix/bin/termux-nix" "$manager_path_after/nix/bin/termux-nix"; then
    ok "\$PREFIX/nix/bin/termux-nix es la copia del gestor instalado"
else
    bad "\$PREFIX/nix/bin/termux-nix no coincide con el gestor instalado (${manager_path_after:-?})"
fi
dump_generations "tras-upgrade"

echo "== pkg update con el gestor nuevo (ruta estable, registro, plantillas, config)"
if timeout -k 15 900 pkg update > "$HOME/ux-mig-update-m20.log" 2>&1; then
    ok "pkg update (gestor nuevo) completa"
else
    bad "pkg update (gestor nuevo) falló/timeout"
    tail -n 30 "$HOME/ux-mig-update-m20.log" 2>/dev/null || true
fi
dump_generations "tras-update-m20"

# ------------------------------------------- estado de snapshot/registro ------
check_snapshot_state() { # etiqueta
    local label=$1
    if [ -L "$CONF_DIR/current" ] && [ -d "$CONF_DIR/current" ] \
            && [ -f "$CONF_DIR/current/snapshot.json" ]; then
        ok "$label: snapshot current activo: $(basename "$(readlink "$CONF_DIR/current")")"
    else
        bad "$label: snapshot current ausente/roto tras pkg update"
    fi
    if [ -d "$CONF_DIR/termux-flake" ] && [ ! -L "$CONF_DIR/termux-flake" ] \
            && [ -f "$CONF_DIR/termux-flake/flake.nix" ] \
            && cmp -s "$CONF_DIR/termux-flake/flake.nix" \
                "$CONF_DIR/current/termux-flake/flake.nix"; then
        ok "$label: ruta estable termux-flake es directorio real sincronizado con current/termux-flake"
    else
        bad "$label: ruta estable termux-flake no es copia real de current/termux-flake"
    fi
    if python3 - "$CONF_DIR/termux-flake" "$CONF_DIR/current/termux-flake" <<'PY'
import hashlib, os, sys

def digest(root):
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            p = os.path.join(dirpath, name)
            rel = os.path.relpath(p, root)
            h.update(rel.encode())
            h.update(b"\0")
            if os.path.islink(p):
                h.update(b"link:" + os.readlink(p).encode())
            else:
                h.update(open(p, "rb").read())
            h.update(b"\0")
    return h.hexdigest()

a, b = digest(sys.argv[1]), digest(sys.argv[2])
if a != b:
    raise SystemExit(f"árbol distinto: {a} != {b}")
PY
    then
        ok "$label: árbol completo de la ruta estable idéntico a current/termux-flake"
    else
        bad "$label: árbol de la ruta estable difiere de current/termux-flake"
    fi
    if python3 - "$CONF_DIR/flake-registry.json" "$CONF_DIR/termux-flake" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
entries = {e["from"]["id"]: e["to"].get("path")
           for e in data.get("flakes", [])
           if isinstance(e, dict) and isinstance(e.get("from"), dict)}
for fid in ("termux", "templates"):
    if entries.get(fid) != sys.argv[2]:
        raise SystemExit(f"{fid}: {entries.get(fid)!r} != {sys.argv[2]!r}")
PY
    then
        ok "$label: registro local apunta termux y templates a la ruta estable"
    else
        bad "$label: registro de flakes inconsistente"
    fi
    if [ -f "$CONF_DIR/termux-flake/templates/default/flake.nix" ] \
            && grep -q 'inputs.termux.url = "flake:termux";' \
                "$CONF_DIR/termux-flake/templates/default/flake.nix" \
            && grep -q 'inputs.nixpkgs.follows = "termux";' \
                "$CONF_DIR/termux-flake/templates/default/flake.nix"; then
        ok "$label: plantillas nuevas usan flake:termux + inputs.nixpkgs.follows"
    else
        bad "$label: plantillas del flake estable no son las nuevas"
    fi
}

check_distributed_config() { # etiqueta
    local label=$1 http2 conn sig subs first
    http2=$(nix_conf_val http2)
    conn=$(nix_conf_val http-connections)
    sig=$(nix_conf_val require-sigs)
    subs=$(nix_conf_val substituters)
    first=$(printf '%s\n' "$subs" | tr ' ' '\n' | grep -E '^https?://' | head -1 | sed 's:/*$::')
    if [ "$http2" = "false" ] && [ "$conn" = "2" ] \
            && { [ "$sig" = "true" ] || [ "$sig" = "1" ]; } \
            && [ "$first" = "$PAGES_CACHE" ]; then
        ok "$label: config distribuida http2=false http-connections=2 require-sigs=$sig substituter=$first"
    else
        bad "$label: config distribuida inesperada http2='$http2' http-connections='$conn' require-sigs='$sig' primer-substituter='$first' (esperado false/2/true/$PAGES_CACHE)"
    fi
    case "$subs" in
        *staging*) bad "$label: substituter de staging activo: $subs" ;;
        *) ok "$label: sin substituter de staging" ;;
    esac
}

check_store_kept() { # etiqueta fichero
    local label=$1 list=$2 name missing=0 total=0
    while IFS= read -r name; do
        [ -n "$name" ] || continue
        total=$((total + 1))
        if [ ! -e "$PREFIX/nix/store/$name" ]; then
            missing=$((missing + 1))
            [ "$missing" -le 5 ] && echo "falta del store: $name" >&2
        fi
    done < "$list"
    if [ "$missing" -eq 0 ] && [ "$total" -gt 0 ]; then
        ok "$label: store conserva los $total paths previos"
    elif [ "$total" -eq 0 ]; then
        bad "$label: no hay paths previos que comparar (lista vacía)"
    else
        bad "$label: el store perdió $missing de $total paths previos"
    fi
}

check_generations_kept() { # etiqueta fichero (nombre<TAB>destino)
    local label=$1 list=$2 name expected actual dir missing=0 total=0
    local -A current=()
    dir=$(dirname "$PROFILE")
    while IFS=$'\t' read -r name expected; do
        [ -n "$name" ] || continue
        current[$name]=$expected
    done < <(profile_generation_links)
    while IFS=$'\t' read -r name expected; do
        [ -n "$name" ] || continue
        total=$((total + 1))
        if [ -z "$expected" ]; then
            missing=$((missing + 1))
            echo "generación con registro inválido (sin destino): $name" >&2
        elif [ -z "${current[$name]+set}" ]; then
            missing=$((missing + 1))
            echo "generación perdida: $name (destino $expected)" >&2
        elif [ "${current[$name]}" != "$expected" ]; then
            missing=$((missing + 1))
            echo "generación reutilizada con otro destino: $name (esperado $expected, actual ${current[$name]})" >&2
        elif [ ! -L "$dir/$name" ] || [ ! -d "$dir/$name" ] \
                || [ ! -e "$dir/$name" ]; then
            missing=$((missing + 1))
            echo "generación no válida (enlace roto o destino inexistente): $name -> $expected" >&2
        fi
    done < "$list"
    if [ "$missing" -eq 0 ] && [ "$total" -gt 0 ]; then
        ok "$label: se conservan las $total generaciones previas del perfil (nombre y destino)"
    elif [ "$total" -eq 0 ]; then
        bad "$label: no hay generaciones previas que comparar (lista vacía)"
    else
        bad "$label: se perdieron o cambiaron $missing de $total generaciones previas"
    fi
}

check_snapshot_state "tras pkg update"
check_distributed_config "tras pkg update"

if grep -q '^# marcador-usuario-ux$' "$CONF_DIR/nix.conf" \
        && grep -q '^max-jobs = 2$' "$CONF_DIR/nix.conf"; then
    ok "configuración personalizada (marcador y max-jobs) preservada por pkg update"
else
    bad "pkg update pisó configuración personalizada de nix.conf"
fi
if [ "$(stat -c '%a' "$CONF_DIR/nix.conf" 2>/dev/null || true)" = "$nix_conf_mode_before" ]; then
    ok "nix.conf conserva permisos ($nix_conf_mode_before)"
else
    bad "nix.conf cambió de permisos ($nix_conf_mode_before -> $(stat -c '%a' "$CONF_DIR/nix.conf" 2>/dev/null || true))"
fi
if [ "$http2_existed" -eq 1 ]; then
    if grep -Fqx "$http2_before" "$CONF_DIR/nix.conf"; then
        ok "http2 personalizado existente preservado ($http2_before)"
    else
        bad "http2 personalizado fue modificado"
    fi
fi

# ------------------------------------------------------ preservación HOME ----
user_manifest > "$HOME/ux-mig-user-after.txt"
if cmp -s "$STATE_BEFORE/user.txt" "$HOME/ux-mig-user-after.txt"; then
    ok "archivos/dirs de HOME intactos (hash y modo exactos)"
else
    bad "pkg update modificó archivos o modos de HOME"
    diff -u "$STATE_BEFORE/user.txt" "$HOME/ux-mig-user-after.txt" 2>/dev/null | tail -n 20 >&2 || true
fi
if [ "$(stat -c '%a' "$HOME")" = "$home_mode_before" ] && [ "$home_mode_before" = "700" ]; then
    ok "HOME conserva modo 700"
else
    bad "HOME cambió de modo ($home_mode_before -> $(stat -c '%a' "$HOME"))"
fi
project_manifest > "$HOME/ux-mig-project-after.txt"
if cmp -s "$STATE_BEFORE/project.txt" "$HOME/ux-mig-project-after.txt"; then
    ok "proyecto legado, flake.nix/lock y README intactos hasta reconcile"
else
    bad "pkg update modificó el proyecto legado antes de reconcile"
    diff -u "$STATE_BEFORE/project.txt" "$HOME/ux-mig-project-after.txt" 2>/dev/null | tail -n 20 >&2 || true
fi
check_store_kept "tras pkg update" "$STATE_BEFORE/store.txt"
check_generations_kept "tras pkg update" "$STATE_BEFORE/generations.txt"
profile_after=$(resolve_profile || true)
if [ "$profile_after" != "$profile_before" ] && [ -n "$profile_after" ]; then
    ok "el perfil avanzó a una generación nueva ($profile_before -> $profile_after)"
else
    bad "el perfil no avanzó tras el upgrade (${profile_after:-?})"
fi
if [ -d "$profile_before" ] \
        && NIX_CONF_DIR="$CONF_DIR" nix path-info "$profile_before" >/dev/null 2>&1; then
    ok "la generación previa sigue siendo válida: $profile_before"
else
    bad "la generación previa ya no es válida: $profile_before"
fi
if command -v hello >/dev/null 2>&1 \
        && timeout 60 hello 2>/dev/null | grep -q 'Hello, world!'; then
    ok "hello sigue ejecutando tras pkg update/upgrade"
else
    bad "hello dejó de ejecutar tras pkg update/upgrade"
fi

# ---------------------------------------- doctor/reconcile del proyecto -------
if timeout -k 15 120 termux-nix doctor --json \
        > "$HOME/ux-mig-doctor.json" 2> "$HOME/ux-mig-doctor.log"; then
    if python3 - "$HOME/ux-mig-doctor.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
codes = [i.get("code") for i in data.get("items", [])]
if "plantilla-obsoleta" not in codes:
    raise SystemExit(f"doctor no detectó plantilla-obsoleta: {codes}")
print("doctor codes:", ",".join(str(c) for c in codes))
PY
    then
        ok "doctor detecta proyecto legado (y reporta estado de la instalación)"
    else
        bad "doctor no detectó el proyecto legado"
    fi
else
    bad "termux-nix doctor falló en instalación migrada"
    tail -n 20 "$HOME/ux-mig-doctor.log" 2>/dev/null || true
fi

check_reconcile_fixed() { # fichero json etiqueta
    python3 - "$1" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("reconcile no ok")
fixed = [i.get("code") for i in data.get("items", []) if i.get("status") == "fixed"]
if "plantilla-obsoleta" not in fixed:
    raise SystemExit(f"reconcile no migró plantilla-obsoleta: {fixed}")
print("reconcile fixed:", ",".join(str(c) for c in fixed))
PY
}

if timeout -k 15 120 termux-nix reconcile --json \
        > "$HOME/ux-mig-reconcile.json" 2> "$HOME/ux-mig-reconcile.log"; then
    if check_reconcile_fixed "$HOME/ux-mig-reconcile.json"; then
        ok "reconcile migra el proyecto legado"
    else
        bad "reconcile no migró el proyecto legado"
    fi
else
    bad "termux-nix reconcile falló"
    tail -n 20 "$HOME/ux-mig-reconcile.log" 2>/dev/null || true
fi
if grep -q 'inputs.termux.url = "flake:termux";' "$OLD_PROJ/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$OLD_PROJ/flake.nix" \
        && grep -q 'outputs = { self, termux, nixpkgs }:' "$OLD_PROJ/flake.nix" \
        && [ -f "$OLD_PROJ/flake.nix.termux-nix.bak" ] \
        && [ "$(sha256sum "$OLD_PROJ/flake.lock" | awk '{print $1}')" = "$old_lock_before" ]; then
    ok "reconcile actualiza flake.nix legado con backup y conserva el lockfile"
else
    bad "estado del proyecto legado incorrecto tras reconcile"
    sed -n '1,15p' "$OLD_PROJ/flake.nix" 2>/dev/null || true
fi
if timeout -k 15 120 termux-nix reconcile --json \
        > "$HOME/ux-mig-reconcile2.json" 2> "$HOME/ux-mig-reconcile2.log" \
        && python3 - "$HOME/ux-mig-reconcile2.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
fixed = [i for i in data.get("items", []) if i.get("status") == "fixed"]
if fixed:
    raise SystemExit(f"segunda reconciliación no idempotente: {fixed[:5]}")
PY
then
    ok "reconcile es idempotente en la instalación migrada"
else
    bad "segunda pasada de reconcile no idempotente"
    python3 - "$HOME/ux-mig-reconcile2.json" >&2 <<'PY' || true
import json, sys
data = json.load(open(sys.argv[1]))
for it in data.get("items", []):
    if it.get("status") in ("fixed", "error", "issue"):
        print("reconcile2:", it.get("status"), it.get("code"), it.get("detail"))
PY
    tail -n 20 "$HOME/ux-mig-reconcile2.log" 2>/dev/null || true
fi
if timeout -k 15 120 termux-nix doctor --no-scan-home --json \
        > "$HOME/ux-mig-doctor2.json" 2> "$HOME/ux-mig-doctor2.log" \
        && python3 - "$HOME/ux-mig-doctor2.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("doctor posterior no ok")
errors = [i for i in data.get("items", []) if i.get("status") == "error"]
if errors:
    raise SystemExit(f"errores tras reconciliar: {errors[:3]}")
PY
then
    ok "doctor --no-scan-home posterior a reconcile sin errores"
else
    bad "doctor posterior a reconcile reporta errores"
    tail -n 20 "$HOME/ux-mig-doctor2.log" 2>/dev/null || true
fi

# ---------------------------------------- flujos nuevos en la migración ------
mig_init="$HOME/ux-mig-init"
rm -rf "$mig_init"; mkdir -p "$mig_init"
if (cd "$mig_init" && timeout -k 10 60 nix flake init \
        > "$HOME/ux-mig-init.log" 2>&1) \
        && [ -f "$mig_init/flake.nix" ] \
        && grep -q 'inputs.termux.url = "flake:termux";' "$mig_init/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$mig_init/flake.nix"; then
    ok "nix flake init (sin argumentos) usa la plantilla nueva"
else
    bad "nix flake init sin argumentos falló en la instalación migrada"
    tail -n 20 "$HOME/ux-mig-init.log" 2>/dev/null || true
fi
mig_init_t="$HOME/ux-mig-init-t"
rm -rf "$mig_init_t"; mkdir -p "$mig_init_t"
if (cd "$mig_init_t" && timeout -k 10 60 nix flake init -t termux#default \
        > "$HOME/ux-mig-init-t.log" 2>&1) \
        && [ -f "$mig_init_t/flake.nix" ] \
        && cmp -s "$mig_init_t/flake.nix" "$mig_init/flake.nix"; then
    ok "nix flake init -t termux#default funciona en la instalación migrada"
else
    bad "nix flake init -t termux#default falló en la instalación migrada"
    tail -n 20 "$HOME/ux-mig-init-t.log" 2>/dev/null || true
fi

# El proyecto legado migrado vuelve a bloquear/resolver y construye hello.
if (cd "$OLD_PROJ" && timeout -k 15 240 nix flake lock \
        > "$HOME/ux-mig-relock.log" 2>&1); then
    ok "proyecto legado migrado: nix flake lock con flake:termux"
    if out=$(timeout -k 15 300 nix build --no-link --print-out-paths \
            "path:$OLD_PROJ#default" 2> "$HOME/ux-mig-build.log") \
            && [ -x "$out/bin/hello" ] \
            && timeout 60 "$out/bin/hello" 2>/dev/null | grep -q 'Hello, world!'; then
        ok "proyecto legado migrado construye y ejecuta hello ($out)"
    else
        bad "proyecto legado migrado no construye/ejecuta hello"
        tail -n 20 "$HOME/ux-mig-build.log" 2>/dev/null || true
    fi
else
    bad "nix flake lock del proyecto legado migrado falló"
    tail -n 20 "$HOME/ux-mig-relock.log" 2>/dev/null || true
fi
skip "nix develop del proyecto migrado: el proyecto legado no define devShells; M15 cubre develop (aquí lock/build/hello)"

# --------------------------------------- alternatives y coexistencia Vim -----
if catalog_has vim; then
    vim_log="$HOME/ux-mig-vim.log"
    if timeout -k 15 600 pkg install vim > "$vim_log" 2>&1; then
        if command -v vim >/dev/null 2>&1 \
                && timeout 120 vim --version > "$HOME/ux-mig-vim-version.log" 2>&1 \
                && grep -qi '^VIM' "$HOME/ux-mig-vim-version.log"; then
            ok "vim del catálogo migrado ejecuta ($(head -n 1 "$HOME/ux-mig-vim-version.log"))"
            vim_missing=""
            for b in vim ex view vimdiff vimtutor; do
                if [ ! -L "$PREFIX/bin/$b" ] || [ ! -x "$PREFIX/bin/$b" ]; then
                    vim_missing="$vim_missing $b"
                fi
            done
            if [ -z "$vim_missing" ]; then
                ok "alternatives tras migrar: maestros/secundarios enlazados (vim/ex/view/vimdiff/vimtutor)"
            else
                bad "alternatives tras migrar: faltan enlaces$vim_missing"
            fi
            alt_missing=""
            for m in vim ex view editor vi; do
                timeout 60 update-alternatives --query "$m" \
                    > "$HOME/ux-mig-alt-$m.log" 2>&1 \
                    || alt_missing="$alt_missing $m"
            done
            if [ -z "$alt_missing" ] \
                    && grep -q '^Name: vim$' "$HOME/ux-mig-alt-vim.log" \
                    && grep -q 'vi\.1\.gz' "$HOME/ux-mig-alt-vi.log" \
                    && grep -q 'editor\.1\.gz' "$HOME/ux-mig-alt-editor.log"; then
                ok "alternatives tras migrar: --query responde y esclavos de man (vi/editor) registrados"
            else
                bad "alternatives tras migrar: --query falló para:$alt_missing o esclavos ausentes"
            fi
            vim_test="$HOME/ux-mig-vim-edit.txt"
            rm -f "$vim_test"
            if timeout 120 vim -Nu NONE -Es \
                    -c 'call setline(1, "hola-mig")' -c 'wq' "$vim_test" \
                    >/dev/null 2>&1 && grep -q 'hola-mig' "$vim_test"; then
                ok "vim edita un archivo real tras la migración"
            else
                bad "vim no pudo editar un archivo real tras la migración"
            fi
            # Romper enlaces gestionados: doctor debe diagnosticar y reconcile
            # reparar e ser idempotente.
            rm -f "$PREFIX/bin/view" "$PREFIX/etc/alternatives/ex"
            hash -r
            doctor_rc=0
            timeout -k 10 120 termux-nix doctor --no-scan-home --json \
                    > "$HOME/ux-mig-doctor-alt.json" \
                    2> "$HOME/ux-mig-doctor-alt.log" || doctor_rc=$?
            if python3 - "$HOME/ux-mig-doctor-alt.json" "$doctor_rc" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
rc = int(sys.argv[2])
codes = [i.get("code") for i in data.get("items", [])]
if "alternatives-enlaces" not in codes:
    raise SystemExit(f"doctor no detectó alternatives-enlaces: {codes}")
if rc == 0 or data.get("ok") is not False:
    raise SystemExit(f"doctor no marcó error con enlaces rotos: rc={rc} ok={data.get('ok')!r}")
PY
            then
                ok "doctor detecta enlaces de alternatives rotos (diagnóstico con error)"
            else
                bad "doctor no reportó alternatives-enlaces con error"
                tail -n 20 "$HOME/ux-mig-doctor-alt.log" 2>/dev/null || true
            fi
            if timeout -k 10 120 termux-nix reconcile --json \
                    > "$HOME/ux-mig-reconcile-alt.json" 2> "$HOME/ux-mig-reconcile-alt.log" \
                    && python3 - "$HOME/ux-mig-reconcile-alt.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("reconcile no ok")
fixed = [i.get("code") for i in data.get("items", []) if i.get("status") == "fixed"]
if "alternatives-enlaces" not in fixed:
    raise SystemExit(f"reconcile no reparó alternatives-enlaces: {fixed}")
PY
            then
                ok "reconcile repara enlaces de alternatives"
            else
                bad "reconcile no reparó alternatives-enlaces"
                tail -n 20 "$HOME/ux-mig-reconcile-alt.log" 2>/dev/null || true
            fi
            if [ -L "$PREFIX/bin/view" ] && [ -L "$PREFIX/etc/alternatives/ex" ] \
                    && timeout 60 ex --version >/dev/null 2>&1; then
                ok "reconcile restaura view/ex y ex vuelve a ejecutar"
            else
                bad "reconcile no restauró los enlaces view/ex"
            fi
            if timeout -k 10 120 termux-nix reconcile --json \
                    > "$HOME/ux-mig-reconcile-alt2.json" 2> "$HOME/ux-mig-reconcile-alt2.log" \
                    && python3 - "$HOME/ux-mig-reconcile-alt2.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
fixed = [i for i in data.get("items", []) if i.get("status") == "fixed"]
if fixed:
    raise SystemExit(f"segunda reconciliación no idempotente: {fixed[:3]}")
PY
            then
                ok "reconcile es idempotente tras reparar alternatives"
            else
                bad "segunda pasada de reconcile no idempotente (alternatives)"
            fi
        else
            bad "pkg install vim no dejó vim ejecutable tras la migración"
        fi
    else
        bad "pkg install vim falló/timeout tras la migración"
        tail -n 20 "$vim_log" 2>/dev/null || true
    fi

    # Coexistencia sin tocar el perfil: construir el envoltorio termux#vim
    # mientras el vim base está activo y comprobar que ambos ejecutan y que el
    # resultado no tiene enlaces colgantes. `nix profile add termux#vim` con el
    # vim base instalado colisiona en buildEnv (mismo bin/vim); M15 ya cubre el
    # profile add tras retirar el vim base, así que aquí no se duplica.
    vim_prof_log="$HOME/ux-mig-vim-build.log"
    if vim_prof_out=$(timeout -k 15 600 nix build --no-link --print-out-paths \
            termux#vim 2> "$vim_prof_log"); then
        vim_prof_dangling=$(python3 - "$vim_prof_out/bin" <<'PY'
import os, sys
root = sys.argv[1]
found = []
for dirpath, dirnames, filenames in os.walk(root):
    for name in dirnames + filenames:
        p = os.path.join(dirpath, name)
        if os.path.islink(p) and not os.path.exists(p):
            found.append(p)
print(" ".join(found[:5]))
PY
)
        if [ -x "$vim_prof_out/bin/vim" ] && [ -z "$vim_prof_dangling" ] \
                && timeout 120 "$vim_prof_out/bin/vim" --version >/dev/null 2>&1 \
                && timeout 120 vim --version >/dev/null 2>&1; then
            ok "nix build termux#vim coexiste con el vim base activo (sin enlaces colgantes; $vim_prof_out)"
        else
            bad "nix build termux#vim produjo enlaces colgantes o no ejecuta (colgantes: ${vim_prof_dangling:-ninguno})"
            tail -n 30 "$vim_prof_log" 2>/dev/null || true
        fi
    else
        bad "nix build termux#vim falló/timeout"
        tail -n 30 "$vim_prof_log" 2>/dev/null || true
    fi
    # Limpieza del vim base para dejar el estado final sin residuos.
    if timeout -k 15 300 pkg remove vim > "$HOME/ux-mig-vim-remove.log" 2>&1; then
        hash -r
        vim_left=""
        for b in vim ex view vimdiff vimtutor; do
            [ -e "$PREFIX/bin/$b" ] || [ -L "$PREFIX/bin/$b" ] && vim_left="$vim_left $b"
        done
        if [ -z "$vim_left" ]; then
            ok "pkg remove vim limpia enlaces y alternatives"
        else
            bad "pkg remove vim dejó enlaces:$vim_left"
        fi
    else
        bad "pkg remove vim falló/timeout"
        tail -n 20 "$HOME/ux-mig-vim-remove.log" 2>/dev/null || true
    fi
else
    skip "Vim/alternatives: vim ausente del catálogo publicado"
fi

# ------------------------------------------------- rollback del perfil ------
echo "== rollback: pkg remove hello + pkg rollback"
dump_generations "antes-remove-hello"
profile_rb_before=$(resolve_profile || true)
profile_generation_links > "$STATE_BEFORE/generations-rb.txt"
ls -1 "$PREFIX/nix/store" 2>/dev/null > "$STATE_BEFORE/store-rb.txt"
user_manifest > "$STATE_BEFORE/user-rb.txt"
project_manifest > "$STATE_BEFORE/project-rb.txt"
nix_conf_rb=$(sha256sum "$CONF_DIR/nix.conf" | awk '{print $1}')
if timeout -k 15 600 pkg remove hello > "$HOME/ux-mig-remove-hello.log" 2>&1; then
    ok "pkg remove hello (cambio reversible)"
else
    bad "pkg remove hello falló/timeout"
    tail -n 20 "$HOME/ux-mig-remove-hello.log" 2>/dev/null || true
fi
if command -v hello >/dev/null 2>&1; then
    bad "hello sigue en PATH tras pkg remove"
else
    ok "hello retirado del perfil antes del rollback"
fi
if timeout -k 15 600 pkg rollback > "$HOME/ux-mig-rollback.log" 2>&1; then
    ok "pkg rollback completa"
else
    bad "pkg rollback falló/timeout"
    tail -n 20 "$HOME/ux-mig-rollback.log" 2>/dev/null || true
fi
hash -r
dump_generations "tras-rollback"
profile_rb_after=$(resolve_profile || true)
if [ -n "$profile_rb_before" ] && [ "$profile_rb_after" = "$profile_rb_before" ]; then
    ok "pkg rollback restauró la generación previa ($profile_rb_before)"
else
    bad "pkg rollback no volvió a la generación previa (${profile_rb_after:-?} != ${profile_rb_before:-?})"
fi
if command -v hello >/dev/null 2>&1 \
        && timeout 60 hello 2>/dev/null | grep -q 'Hello, world!'; then
    ok "hello vuelve a ejecutar tras rollback"
else
    bad "hello no ejecuta tras rollback"
fi
if [ "$(sha256sum "$CONF_DIR/nix.conf" | awk '{print $1}')" = "$nix_conf_rb" ]; then
    ok "nix.conf (config personalizada) intacto tras rollback"
else
    bad "nix.conf cambió tras rollback"
fi
user_manifest > "$HOME/ux-mig-user-rb-after.txt"
if cmp -s "$STATE_BEFORE/user-rb.txt" "$HOME/ux-mig-user-rb-after.txt"; then
    ok "HOME conserva hashes/modos tras rollback"
else
    bad "HOME cambió tras rollback"
    diff -u "$STATE_BEFORE/user-rb.txt" "$HOME/ux-mig-user-rb-after.txt" 2>/dev/null | tail -n 20 >&2 || true
fi
project_manifest > "$HOME/ux-mig-project-rb-after.txt"
if cmp -s "$STATE_BEFORE/project-rb.txt" "$HOME/ux-mig-project-rb-after.txt"; then
    ok "proyecto migrado y lockfile intactos tras rollback"
else
    bad "proyecto/lockfile cambiaron tras rollback"
fi
check_store_kept "tras rollback" "$STATE_BEFORE/store-rb.txt"
check_generations_kept "tras rollback" "$STATE_BEFORE/generations-rb.txt"
if [ -d "$profile_before" ]; then
    ok "la generación original del perfil sigue presente: $profile_before"
else
    bad "la generación original del perfil desapareció: $profile_before"
fi
check_snapshot_state "tras rollback"
if timeout -k 15 120 termux-nix doctor --no-scan-home --json \
        > "$HOME/ux-mig-doctor-final.json" 2> "$HOME/ux-mig-doctor-final.log" \
        && python3 - "$HOME/ux-mig-doctor-final.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("doctor final no ok")
errors = [i for i in data.get("items", []) if i.get("status") == "error"]
if errors:
    raise SystemExit(f"errores finales: {errors[:3]}")
PY
then
    ok "doctor --no-scan-home final sin errores (estado migrado sano)"
else
    bad "doctor final reporta errores"
    tail -n 20 "$HOME/ux-mig-doctor-final.log" 2>/dev/null || true
fi
skip "termux-nix-bootstrap rollback no se ejecuta: revierte el prefijo completo (swap) y dejaría el AVD en m19; el rollback del perfil se valida con pkg rollback"

finish
