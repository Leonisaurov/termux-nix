#!/data/data/com.termux/files/usr/bin/bash
# Migración segura desde un bootstrap m19 existente a la rama UX:
#   1. instala m19 real (release m19, preparación/swap normal);
#   2. crea estado de usuario: hello instalado, proyecto legado con ruta
#      absoluta + flake.lock, marcador en HOME y configuracion personalizada;
#   3. despliega los scripts de la rama (equivalente a pkg upgrade termux-nix)
#      y apunta el substituter al staging prerelease;
#   4. ejecuta pkg update con el snapshot/plantillas de la rama;
#   5. verifica conservacion de HOME, store, perfil/generaciones, proyecto y
#      lockfile, migra el proyecto con doctor/reconcile y valida nix build.
#
# Variables: UX_STAGING_URL (obligatoria), RELEASE_TAG (default m19),
# RELEASE_REPO, BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/BOOTSTRAP_SHA256.
set -uo pipefail
SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${UX_MIG_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta $HOME/android-full.sh para instalar m19"
            echo "RESULTADO: FAILS=1"
            exit 1
        }
        if ! RELEASE_TAG="${RELEASE_TAG:-m19}" \
                RELEASE_REPO="${RELEASE_REPO:-}" \
                BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
                BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
                BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
                "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: instalación del bootstrap m19"
            echo "RESULTADO: FAILS=1"
            exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-m19}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        UX_STAGING_URL="${UX_STAGING_URL:-}" UX_MIG_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

echo "== migración UX desde m19: uid=$(id -u 2>/dev/null) arch=$(uname -m) staging=${UX_STAGING_URL:-<vacío>}"
[ -n "${UX_STAGING_URL:-}" ] || { bad "UX_STAGING_URL no definido"; finish; }
[ -x "$PREFIX/bin/nix" ] || [ -L "$PREFIX/bin/nix" ] || {
    bad "nix no disponible en el prefijo"; finish
}

export TERMUX_PKG_NO_MIRROR_SELECT=1
CONF_DIR="$PREFIX/nix/etc"
PROFILE_LINK="$PREFIX/nix/var/nix/profiles/default"

resolve_profile() {
    local link=$PROFILE_LINK target
    while [ -L "$link" ]; do
        target=$(readlink "$link") || return 1
        case "$target" in
            /*) link=$target ;;
            *) link=$(dirname "$link")/$target ;;
        esac
    done
    printf '%s\n' "$link"
}

# 1. Estado m19: instalar hello (crea generación de perfil de usuario).
mkdir -p "$PREFIX/etc/apt" 2>/dev/null || true
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
    > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
if timeout -k 15 300 pkg install hello > "$HOME/ux-mig-install-hello.log" 2>&1; then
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

# 2. Proyecto legado con la ruta absoluta antigua y lockfile real.
arch=$(uname -m)
old_proj="$HOME/ux-mig-proyecto"
rm -rf "$old_proj"
mkdir -p "$old_proj"
cat > "$old_proj/flake.nix" <<EOF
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
if (cd "$old_proj" && timeout -k 10 240 nix flake lock --offline \
        > "$HOME/ux-mig-old-lock.log" 2>&1) \
        && [ -f "$old_proj/flake.lock" ]; then
    ok "proyecto legado m19 con flake.lock real"
else
    bad "no se pudo crear el flake.lock real del proyecto legado m19"
    tail -n 20 "$HOME/ux-mig-old-lock.log" 2>/dev/null || true
fi
echo "contenido-usuario" > "$old_proj/README.txt"
old_flake_before=$(sha256sum "$old_proj/flake.nix" | awk '{print $1}')
old_lock_before=$(sha256sum "$old_proj/flake.lock" | awk '{print $1}')
old_readme_before=$(sha256sum "$old_proj/README.txt" | awk '{print $1}')

# Configuración personalizada del usuario y marcador en HOME.
if ! grep -q '^# marcador-usuario-ux' "$CONF_DIR/nix.conf" 2>/dev/null; then
    printf '\n# marcador-usuario-ux\nmax-jobs = 2\n' >> "$CONF_DIR/nix.conf"
fi
echo "home-marker-ux" > "$HOME/ux-mig-home-marker.txt"
home_marker_before=$(sha256sum "$HOME/ux-mig-home-marker.txt" | awk '{print $1}')
if grep -Eq '^[[:space:]]*http2[[:space:]]*=' "$CONF_DIR/nix.conf" 2>/dev/null; then
    http2_existed=1
    http2_before=$(grep -E '^[[:space:]]*http2[[:space:]]*=' "$CONF_DIR/nix.conf" | head -n1)
else
    http2_existed=0
    http2_before=''
fi

# Instantánea de estado a conservar.
profile_before=$(resolve_profile || true)
gen_links_before=$(ls -1 "$PREFIX/nix/var/nix/profiles/default"-*-link 2>/dev/null | sort)
store_count_before=$(ls -1 "$PREFIX/nix/store" 2>/dev/null | wc -l | tr -d ' ')
m19_flake_link=$( [ -L "$CONF_DIR/termux-flake" ] && readlink "$CONF_DIR/termux-flake" || true )
echo "perfil antes: ${profile_before:-?} generaciones=$(printf '%s\n' "$gen_links_before" | grep -c . || true) store=$store_count_before"
echo "termux-flake m19: ${m19_flake_link:-directorio}"

# 3. Desplegar scripts de la rama (simula pkg upgrade termux-nix).
branch_scripts="$HOME/branch-scripts/scripts"
[ -f "$branch_scripts/termux-nix" ] || {
    bad "faltan scripts de la rama en $branch_scripts"; finish
}
mkdir -p "$HOME/ux-mig-m19-scripts"
cp -p "$PREFIX/nix/bin/termux-nix"* "$HOME/ux-mig-m19-scripts/" 2>/dev/null || true
for f in termux-nix termux-nix-activate termux-nix-bootstrap nix-bootstrap-init \
         termux-nix-profile-hook termux-nix-reconcile.py audit-symlinks.py; do
    if [ -f "$branch_scripts/$f" ]; then
        cp "$branch_scripts/$f" "$PREFIX/nix/bin/$f.tmp"
        chmod 755 "$PREFIX/nix/bin/$f.tmp"
        mv -f "$PREFIX/nix/bin/$f.tmp" "$PREFIX/nix/bin/$f"
    elif [ "$f" != "audit-symlinks.py" ]; then
        bad "falta script de rama: $f"
    fi
done
ok "scripts de la rama desplegados en \$PREFIX/nix/bin (backup m19 en HOME)"

# Apuntar el substituter al staging temporal conservando el cache estable de
# respaldo (los narinfo de staging dan 404 y Nix cae al estable).
python3 - "$UX_STAGING_URL" "$CONF_DIR/nix.conf" "$PREFIX/etc/nix/nix.conf" <<'PY'
import os, sys
staging, *paths = sys.argv[1:]
staging = staging.rstrip("/")
for path in paths:
    if not os.path.isfile(path):
        continue
    lines = open(path, encoding="utf-8").read().splitlines()
    out = []
    found = False
    for line in lines:
        if line.strip().startswith("substituters") and "=" in line:
            urls = line.split("=", 1)[1].split()
            if staging not in urls:
                urls = [staging] + urls
            out.append("substituters = " + " ".join(urls))
            found = True
        else:
            out.append(line)
    if not found:
        out.append("substituters = " + staging)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
PY

if timeout -k 15 600 pkg update > "$HOME/ux-mig-update.log" 2>&1; then
    ok "pkg update con snapshot staging de la rama"
else
    bad "pkg update de migración falló/timeout"
    tail -n 30 "$HOME/ux-mig-update.log" 2>/dev/null || true
fi

# 4. Comprobaciones del estado y conservación.
if [ -L "$CONF_DIR/current" ] && [ -d "$CONF_DIR/current" ] \
        && [ -f "$CONF_DIR/current/snapshot.json" ]; then
    ok "snapshot current activo: $(basename "$(readlink "$CONF_DIR/current")")"
else
    bad "snapshot current ausente/roto tras pkg update"
fi
if [ -d "$CONF_DIR/termux-flake" ] && [ ! -L "$CONF_DIR/termux-flake" ] \
        && [ -f "$CONF_DIR/termux-flake/flake.nix" ] \
        && cmp -s "$CONF_DIR/termux-flake/flake.nix" \
            "$CONF_DIR/current/termux-flake/flake.nix"; then
    ok "ruta estable termux-flake es directorio real sincronizado con current/termux-flake"
else
    bad "ruta estable termux-flake no es copia real de current/termux-flake"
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
    ok "registro local conserva/actualiza termux y templates a la ruta estable"
else
    bad "registro de flakes inconsistente tras migración"
fi
if grep -q '^# marcador-usuario-ux$' "$CONF_DIR/nix.conf" \
        && grep -q '^max-jobs = 2$' "$CONF_DIR/nix.conf"; then
    ok "configuración personalizada (marcador y max-jobs) preservada por pkg update"
else
    bad "pkg update pisó configuración personalizada de nix.conf"
fi
if [ "$http2_existed" -eq 0 ]; then
    if grep -Eq '^[[:space:]]*http2[[:space:]]*=[[:space:]]*false[[:space:]]*$' "$CONF_DIR/nix.conf" \
            && grep -Eq '^[[:space:]]*http-connections[[:space:]]*=[[:space:]]*2[[:space:]]*$' "$CONF_DIR/nix.conf"; then
        ok "migración añadió red conservadora http2=false/http-connections=2"
    else
        bad "no se añadió la red conservadora en nix.conf"
    fi
else
    if grep -Fqx "$http2_before" "$CONF_DIR/nix.conf"; then
        ok "http2 personalizado existente preservado ($http2_before)"
    else
        bad "http2 personalizado fue modificado"
    fi
fi
if [ -d "$CONF_DIR/termux-flake" ] \
        && grep -q 'inputs.termux.url = "flake:termux";' "$CONF_DIR/termux-flake/templates/default/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$CONF_DIR/termux-flake/templates/default/flake.nix"; then
    ok "flake local migrado usa flake:termux y nixpkgs.follows en sus plantillas"
else
    bad "flake local tras pkg update no contiene las plantillas de la rama"
fi
if [ "$(sha256sum "$old_proj/flake.nix" | awk '{print $1}')" = "$old_flake_before" ] \
        && [ "$(sha256sum "$old_proj/flake.lock" | awk '{print $1}')" = "$old_lock_before" ] \
        && [ "$(sha256sum "$old_proj/README.txt" | awk '{print $1}')" = "$old_readme_before" ] \
        && [ "$(sha256sum "$HOME/ux-mig-home-marker.txt" | awk '{print $1}')" = "$home_marker_before" ]; then
    ok "pkg update conserva proyecto legado, lockfile y archivos de HOME"
else
    bad "pkg update modificó proyecto/lockfile/HOME"
fi
profile_after=$(resolve_profile || true)
gen_links_after=$(ls -1 "$PREFIX/nix/var/nix/profiles/default"-*-link 2>/dev/null | sort)
store_count_after=$(ls -1 "$PREFIX/nix/store" 2>/dev/null | wc -l | tr -d ' ')
if [ "$profile_after" = "$profile_before" ] && [ "$gen_links_after" = "$gen_links_before" ] \
        && [ -d "$profile_before" ] && [ "$store_count_after" -ge "$store_count_before" ]; then
    ok "perfil y generaciones intactos; store conserva todo ($store_count_before -> $store_count_after)"
else
    bad "perfil/generaciones/store cambiaron durante la migración"
fi
if command -v hello >/dev/null 2>&1 \
        && timeout 60 hello 2>/dev/null | grep -q 'Hello, world!'; then
    ok "hello sigue ejecutando tras pkg update"
else
    bad "hello dejó de ejecutar tras pkg update"
fi

# 5. doctor/reconcile reales sobre el proyecto legado.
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
if timeout -k 15 120 termux-nix reconcile --json \
        > "$HOME/ux-mig-reconcile.json" 2> "$HOME/ux-mig-reconcile.log"; then
    if python3 - "$HOME/ux-mig-reconcile.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("reconcile no ok")
fixed = [i.get("code") for i in data.get("items", []) if i.get("status") == "fixed"]
if "plantilla-obsoleta" not in fixed:
    raise SystemExit(f"reconcile no migró plantilla-obsoleta: {fixed}")
print("reconcile fixed:", ",".join(str(c) for c in fixed))
PY
    then
        ok "reconcile migra el proyecto legado"
    else
        bad "reconcile no migró el proyecto legado"
    fi
else
    bad "termux-nix reconcile falló"
    tail -n 20 "$HOME/ux-mig-reconcile.log" 2>/dev/null || true
fi
if grep -q 'inputs.termux.url = "flake:termux";' "$old_proj/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$old_proj/flake.nix" \
        && grep -q 'outputs = { self, termux, nixpkgs }:' "$old_proj/flake.nix" \
        && [ -f "$old_proj/flake.nix.termux-nix.bak" ] \
        && [ "$(sha256sum "$old_proj/flake.lock" | awk '{print $1}')" = "$old_lock_before" ]; then
    ok "reconcile actualiza flake.nix legado con backup y conserva el lockfile"
else
    bad "estado del proyecto legado incorrecto tras reconcile"
    sed -n '1,15p' "$old_proj/flake.nix" 2>/dev/null || true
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
if timeout -k 15 120 termux-nix doctor --json \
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
    ok "doctor posterior a reconcile sin errores"
else
    bad "doctor posterior a reconcile reporta errores"
    tail -n 20 "$HOME/ux-mig-doctor2.log" 2>/dev/null || true
fi

# 6. Flujos nuevos en la instalación migrada: init sin args y -t default.
mig_init="$HOME/ux-mig-init"
rm -rf "$mig_init"; mkdir -p "$mig_init"
if (cd "$mig_init" && timeout -k 10 60 nix flake init \
        > "$HOME/ux-mig-init.log" 2>&1) \
        && [ -f "$mig_init/flake.nix" ] \
        && grep -q 'inputs.termux.url = "flake:termux";' "$mig_init/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$mig_init/flake.nix"; then
    ok "nix flake init (sin argumentos) usa plantilla nueva en instalación migrada"
else
    bad "nix flake init sin argumentos falló en instalación migrada"
    tail -n 20 "$HOME/ux-mig-init.log" 2>/dev/null || true
fi
mig_init_t="$HOME/ux-mig-init-t"
rm -rf "$mig_init_t"; mkdir -p "$mig_init_t"
if (cd "$mig_init_t" && timeout -k 10 60 nix flake init -t termux#default \
        > "$HOME/ux-mig-init-t.log" 2>&1) \
        && [ -f "$mig_init_t/flake.nix" ] \
        && cmp -s "$mig_init_t/flake.nix" "$mig_init/flake.nix"; then
    ok "nix flake init -t termux#default funciona en instalación migrada"
else
    bad "nix flake init -t termux#default falló en instalación migrada"
    tail -n 20 "$HOME/ux-mig-init-t.log" 2>/dev/null || true
fi

# 7. El proyecto legado migrado vuelve a bloquear/resolver y construye hello.
if (cd "$old_proj" && timeout -k 15 240 nix flake lock \
        > "$HOME/ux-mig-relock.log" 2>&1); then
    ok "proyecto legado migrado: nix flake lock con flake:termux"
    if out=$(timeout -k 15 300 nix build --no-link --print-out-paths \
            "path:$old_proj#default" 2> "$HOME/ux-mig-build.log") \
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

finish
