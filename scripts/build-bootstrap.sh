#!/usr/bin/env bash
# Genera un bootstrap independiente de Termux con Nix como gestor: un prefijo
# `usr` completo (store con la base de datos, perfil por defecto, árbol
# activado, configuración con substituters y clave pública, catálogo y
# bin/pkg nativo) que se instala con `termux-nix bootstrap prepare/install`.
#
# Se ejecuta en un runner Ubuntu con Nix 2.36 oficial: el store lógico es el de
# Termux y el prefijo se ensambla directamente en su ruta final
# (/data/data/com.termux/files/usr), de modo que todos los enlaces del
# artefacto apuntan al prefijo que tendrá en el dispositivo. Nada del payload
# Termux se ejecuta en el runner.
#
# Variables:
#   ARCH            x86_64 | aarch64
#   PREFIX          prefijo Termux (default /data/data/com.termux/files/usr)
#   WORK            directorio de trabajo
#   OUT             tar.gz de salida
#   CACHE_URL       binary cache HTTP plana publicada
#   PUBLIC_KEY_FILE clave pública de la cache
#   PACKAGES_INDEX  índice Packages de Termux
#   NIX_DEB         .deb del port de Nix
#   LIBBLAKE3_DEB   .deb de libblake3 del overlay
#   SEEDS_FILE      paquetes semilla del perfil (default scripts/system-seeds.txt)
#   MAX_JOBS        builds en paralelo (default 2)
set -euo pipefail

: "${ARCH:?}" "${WORK:?}" "${OUT:?}" "${CACHE_URL:?}" "${PUBLIC_KEY_FILE:?}"
: "${PACKAGES_INDEX:?}" "${NIX_DEB:?}" "${LIBBLAKE3_DEB:?}"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
MAX_JOBS=${MAX_JOBS:-2}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
SEEDS_FILE=${SEEDS_FILE:-$REPO_ROOT/scripts/system-seeds.txt}

die() { echo "bootstrap: $*" >&2; exit 1; }
note() { echo "bootstrap: $*" >&2; }

for tool in nix nix-build nix-instantiate nix-store nix-env dpkg-deb python3; do
  command -v "$tool" >/dev/null || die "falta $tool en PATH"
done
[ -f "$PUBLIC_KEY_FILE" ] || die "falta la clave pública: $PUBLIC_KEY_FILE"
[ -f "$PACKAGES_INDEX" ] || die "falta el índice APT: $PACKAGES_INDEX"
[ -f "$NIX_DEB" ] || die "falta el .deb de Nix: $NIX_DEB"
[ -f "$LIBBLAKE3_DEB" ] || die "falta el .deb de libblake3: $LIBBLAKE3_DEB"

WORK=$(cd "$WORK" 2>/dev/null && pwd || { mkdir -p "$WORK"; cd "$WORK"; pwd; })
OUT_DIR=$(dirname "$OUT"); mkdir -p "$OUT_DIR"
OUT=$(cd "$OUT_DIR" && pwd)/$(basename "$OUT")
public_key=$(cat "$PUBLIC_KEY_FILE")

# El conversor fija el prefijo Termux; el prefijo físico del runner es el mismo
# para que los enlaces del artefacto sean los definitivos.
[ "$PREFIX" = "/data/data/com.termux/files/usr" ] \
  || die "PREFIX debe ser /data/data/com.termux/files/usr (el conversor lo fija)"

rm -rf "$PREFIX"
mkdir -p "$PREFIX" "$WORK"

export NIX_STORE_DIR=$PREFIX/nix/store
export NIX_STATE_DIR=$PREFIX/nix/var/nix
export NIX_LOG_DIR=$PREFIX/nix/var/log/nix
export NIX_CONF_DIR=$WORK/nix-conf
mkdir -p "$NIX_STORE_DIR" "$NIX_STATE_DIR" "$NIX_LOG_DIR" "$NIX_CONF_DIR"

cat > "$NIX_CONF_DIR/nix.conf" <<EOF
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = $ARCH-android
max-jobs = $MAX_JOBS
substituters = $CACHE_URL
trusted-public-keys = $public_key
require-sigs = true
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
narinfo-cache-negative-ttl = 0
EOF

# Prefijo Termux falso para el builder de las derivaciones y para los scripts
# de mantenimiento durante el ensamblado (bash, dpkg-deb y coreutils del host).
# Se retira después de activar: solo queda lo que el árbol real reemplazó.
fake_tools=(bash sh dpkg-deb mkdir cp rm find head printf cat sed grep tar xz
             gzip env ls mv chmod touch install dirname basename sort cut
             ln realpath readlink)
mkdir -p "$PREFIX/bin"
: > "$WORK/fake-links.tsv"
for tool in "${fake_tools[@]}"; do
  src=$(type -P "$tool" || true)
  if [ -n "$src" ]; then
    ln -sf "$src" "$PREFIX/bin/$tool"
    printf 'bin/%s\t%s\n' "$tool" "$src" >> "$WORK/fake-links.tsv"
  fi
done

cleanup_fakes() {
  local rel target
  [ -f "$WORK/fake-links.tsv" ] || return 0
  while IFS=$'\t' read -r rel target; do
    # Solo se borra el enlace falso: si la activación lo reemplazó por uno
    # del store, el destino ya no es la herramienta del host.
    if [ -L "$PREFIX/$rel" ] && [ "$(readlink "$PREFIX/$rel")" = "$target" ]; then
      rm -f "$PREFIX/$rel"
    fi
  done < "$WORK/fake-links.tsv"
}
trap cleanup_fakes EXIT

echo "== store"
nix-store --init

echo "== catálogo de semillas"
if [ -n "${SEEDS:-}" ]; then
  read -r -a seeds <<< "$SEEDS"
else
  mapfile -t seeds < <(grep -vE '^\s*(#|$)' "$SEEDS_FILE")
  # python3 hace falta en el prefijo para el intercambio atómico del rollback
  # en dispositivos sin renameat2 nativo desde otro binario.
  printf '%s\n' "${seeds[@]}" | grep -qxF python || seeds+=(python)
fi
seed_args=()
for seed in "${seeds[@]}"; do seed_args+=(--seed "$seed"); done
python3 "$REPO_ROOT/scripts/termux-apt-to-nix.py" \
  --index "$PACKAGES_INDEX" --arch "$ARCH" "${seed_args[@]}" \
  --out-dir "$WORK/catalog"

# Solo las semillas realmente resueltas por el conversor (alguna puede no
# existir o ser virtual en el índice).
mapfile -t seeds < <(python3 -c 'import json,sys; print("\n".join(sorted(json.load(open(sys.argv[1])))))' "$WORK/catalog/packages.json")
[ ${#seeds[@]} -gt 0 ] || die "el conversor no resolvió ninguna semilla"

echo "== derivaciones de semillas (${#seeds[@]})"
seed_expr='['
for seed in "${seeds[@]}"; do seed_expr+=" \"$seed\""; done
seed_expr+=' ]'
nix-instantiate --expr \
  "let c = import $WORK/catalog/default.nix; in map (n: c.\${n}) $seed_expr" \
  > "$WORK/seed-drvs.txt"
mapfile -t seed_drvs < "$WORK/seed-drvs.txt"
[ "${#seed_drvs[@]}" -gt 0 ] || die "sin derivaciones de semillas"

echo "== realizar cierre desde la cache (solo NAR necesarios)"
nix-store --realise "${seed_drvs[@]}" > "$WORK/seed-outputs.txt"
mapfile -t seed_outputs < "$WORK/seed-outputs.txt"
note "salidas de semillas: ${#seed_outputs[@]}"
: > "$WORK/seed-outputs.tsv"
for ((i = 0; i < ${#seeds[@]}; i++)); do
  printf '%s\t%s\n' "${seeds[$i]}" "${seed_outputs[$i]}" >> "$WORK/seed-outputs.tsv"
done

# Payloads de nuestros .deb como store paths: se activan como cualquier
# paquete y Nix los conoce (sin depender de APT/DPKG). Llevan termux-meta
# (pkg/version/arch) para que el catálogo los trate como paquetes propios
# actualizables (pkg upgrade nix/libblake3); la fila de catalog.tsv la
# publica publish-cache desde own-paths.tsv (ver bootstrap.yml).
add_deb_payload() { # deb pkgname version dir-name
  local deb=$1 pkg=$2 version=$3 name=$4 tmp out
  tmp=$(mktemp -d "$WORK/deb.XXXXXX")
  dpkg-deb -x "$deb" "$tmp/root"
  local payload=$tmp/root$PREFIX
  [ -d "$payload" ] || die "$deb no instala bajo $PREFIX"
  mkdir -p "$tmp/$name"
  cp -a "$payload/." "$tmp/$name/"
  mkdir -p "$tmp/$name/nix-support"
  printf 'pkg=%s\nversion=%s\narch=%s\n' "$pkg" "$version" "$ARCH" \
    > "$tmp/$name/nix-support/termux-meta"
  out=$(nix-store --add-fixed --recursive sha256 "$tmp/$name")
  rm -rf "$tmp"
  printf '%s\n' "$out"
}

# Paquete termux-nix: los scripts del gestor como store path con layout de
# prefijo (nix/bin/..., nix/etc/...), para que se actualicen con `pkg
# upgrade termux-nix` en vez de reinstalar el bootstrap.
add_tools_payload() { # version
  local version=$1 tmp out name
  tmp=$(mktemp -d "$WORK/tools.XXXXXX")
  name="termux-nix-$version"
  mkdir -p "$tmp/$name/nix/bin" "$tmp/$name/nix/etc" "$tmp/$name/nix-support"
  for script in termux-nix termux-nix-activate termux-nix-bootstrap nix-bootstrap-init termux-nix-profile-hook termux-nix-reconcile.py termux-nix-maint-compat.py termux-nix-closure.py termux-nix-env.py; do
    install -m 755 "$REPO_ROOT/scripts/$script" "$tmp/$name/nix/bin/$script"
  done
  install -m 644 "$REPO_ROOT/keys/catalog-metadata.pub.pem" \
    "$tmp/$name/nix/etc/catalog-metadata.pub.pem"
  install -m 644 "$REPO_ROOT/scripts/essential.txt" \
    "$tmp/$name/nix/etc/essential.txt"
  printf 'pkg=termux-nix\nversion=%s\narch=%s\n' "$version" "$ARCH" \
    > "$tmp/$name/nix-support/termux-meta"
  out=$(nix-store --add-fixed --recursive sha256 "$tmp/$name")
  rm -rf "$tmp"
  printf '%s\n' "$out"
}

echo "== Nix y libblake3 del overlay en el store"
nix_version=$(dpkg-deb -f "$NIX_DEB" Version)
blake3_version=$(dpkg-deb -f "$LIBBLAKE3_DEB" Version)
nix_store_path=$(add_deb_payload "$NIX_DEB" nix "$nix_version" "nix-2.36.0-termux")
blake3_store_path=$(add_deb_payload "$LIBBLAKE3_DEB" libblake3 "$blake3_version" "libblake3-termux")
# Versión monótona (nº de commits en la historia): un hash corto no
# ordena como versión Debian y `pkg upgrade` no subiría siempre.
tools_version=${TERMUX_NIX_VERSION:-$(git -C "$REPO_ROOT" rev-list --count HEAD 2>/dev/null || echo 0).$(git -C "$REPO_ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo m10)}
tools_store_path=$(add_tools_payload "$tools_version")
note "nix:    $nix_store_path ($nix_version)"
note "blake3: $blake3_store_path ($blake3_version)"
note "termux-nix: $tools_store_path ($tools_version)"
printf 'nix\t%s\t%s\nlibblake3\t%s\t%s\ntermux-nix\t%s\t%s\n' \
  "$nix_version" "$nix_store_path" \
  "$blake3_version" "$blake3_store_path" \
  "$tools_version" "$tools_store_path" > "$WORK/own-paths.tsv"
[ "${OWN_PATHS_OUT:-$WORK/own-paths.tsv}" = "$WORK/own-paths.tsv" ] || cp "$WORK/own-paths.tsv" "$OWN_PATHS_OUT"

echo "== perfil por defecto"
PROFILE=$PREFIX/nix/var/nix/profiles/default
mkdir -p "$(dirname "$PROFILE")"
nix-env -p "$PROFILE" -i "${seed_outputs[@]}" "$nix_store_path" "$blake3_store_path" "$tools_store_path"
link=$(readlink "$PROFILE")
case "$link" in /*) ;; *) link=$(dirname "$PROFILE")/$link ;; esac
generation=$(readlink "$link")
note "generación: $generation"

echo "== scripts de termux-nix"
# Copia directa: la generación de nix-env no incorpora el árbol nix/ del
# payload (gen/nix/ vacío), así que el perfil no puede activarlos. Quedan
# también como paquete propio instalado: tras cada cambio de perfil,
# `pkg` resincroniza estos archivos desde su store path (sync_own_tools).
mkdir -p "$PREFIX/nix/bin"
for name in termux-nix termux-nix-activate termux-nix-bootstrap nix-bootstrap-init termux-nix-profile-hook termux-nix-reconcile.py termux-nix-maint-compat.py termux-nix-closure.py termux-nix-env.py; do
  install -m 755 "$REPO_ROOT/scripts/$name" "$PREFIX/nix/bin/$name"
done

echo "== activación del cierre en el prefijo"
STATE_DIR=$PREFIX/nix/var/lib/termux-nix
mkdir -p "$STATE_DIR"
TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 bash "$PREFIX/nix/bin/termux-nix-activate" \
  --prefix "$PREFIX" --generation "$generation" \
  --journal "$STATE_DIR/activation.tsv" --on-collision replace \
  --skip-maint \
  --protect "$PREFIX/nix" \
  --protect "$PREFIX/var"
cleanup_fakes

echo "== configuración final"
ls -ld "$PREFIX/etc" "$PREFIX/etc/nix" "$PREFIX/etc/nix/nix.conf" 2>/dev/null || true
mkdir -p "$PREFIX/nix/etc" "$PREFIX/etc/nix"

# Verifica un componente contra snapshot.json (sha256+tamaño) si el
# publicador lo sirve; fail-closed ante discrepancia.
snapshot_check_file() { # snapshot.json archivo nombre_componente
  python3 - "$1" "$2" "$3" <<'SNAP'
import hashlib, json, os, sys
snap_path, path, name = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    snap = json.load(open(snap_path))
except Exception as exc:
    sys.exit(f"snapshot.json ilegible: {exc}")
meta = (snap.get("components") or {}).get(name)
if not isinstance(meta, dict):
    sys.exit(f"snapshot sin componente {name}")
if not os.path.isfile(path):
    sys.exit(f"falta {path}")
h = hashlib.sha256()
size = 0
with open(path, "rb") as fh:
    while True:
        b = fh.read(1 << 20)
        if not b:
            break
        h.update(b)
        size += len(b)
if h.hexdigest() != meta.get("sha256"):
    sys.exit(f"sha256 no coincide con snapshot para {name}")
if "size" in meta and int(meta["size"]) != size:
    sys.exit(f"tamaño no coincide con snapshot para {name}")
SNAP
}

snapshot_verified=0
snapshot_file=$WORK/snapshot.json
if curl -fsSL --retry 3 -o "$snapshot_file" "$CACHE_URL/snapshot.json"; then
  # Si snapshot.json existe, su firma es obligatoria: un .sig ausente o
  # inválido no degrada al modo legacy (fail-closed).
  curl -fsSL --retry 3 -o "$snapshot_file.sig" "$CACHE_URL/snapshot.json.sig" \
    || die "snapshot.json publicado sin firma (.sig)"
  openssl pkeyutl -verify -pubin -inkey "$REPO_ROOT/keys/catalog-metadata.pub.pem" \
    -rawin -in "$snapshot_file" -sigfile "$snapshot_file.sig" >/dev/null \
    || die "la firma de snapshot.json no es válida"
  python3 - "$snapshot_file" "$ARCH" <<'SNAP' \
    || die "snapshot.json no corresponde a la arquitectura $ARCH"
import json, sys
snap = json.load(open(sys.argv[1]))
if snap.get("schema") != 1 or snap.get("arch") != sys.argv[2]:
    sys.exit("snapshot arch/schema inesperado")
SNAP
  snapshot_verified=1
  note "snapshot publicado verificado (arch=$ARCH)"
else
  rm -f "$snapshot_file" "$snapshot_file.sig"
  note "AVISO: la cache no publica snapshot.json; bootstrap sin atado de snapshot"
fi

# Flake del catálogo (registro local `termux`): tarball firmado con la clave
# de metadatos. Si la cache aún no lo publica se omite con aviso (no rompe el
# bootstrap); si existe, la firma es obligatoria.
flake_registry_line=''
if curl -fsSL --retry 3 -o "$WORK/termux-flake.tar.gz" \
    "$CACHE_URL/termux-flake.tar.gz"; then
  curl -fsSL --retry 3 -o "$WORK/termux-flake.tar.gz.sig" \
    "$CACHE_URL/termux-flake.tar.gz.sig" \
    || die "termux-flake.tar.gz publicado sin firma (.sig)"
  openssl pkeyutl -verify -pubin -inkey "$REPO_ROOT/keys/catalog-metadata.pub.pem" \
    -rawin -in "$WORK/termux-flake.tar.gz" \
    -sigfile "$WORK/termux-flake.tar.gz.sig" >/dev/null \
    || die "la firma de termux-flake.tar.gz no es válida"
  if [ "$snapshot_verified" -eq 1 ]; then
    snapshot_check_file "$snapshot_file" "$WORK/termux-flake.tar.gz" \
      "termux-flake.tar.gz" \
      || die "termux-flake.tar.gz no pertenece al snapshot publicado"
  fi
  rm -rf "$PREFIX/nix/etc/termux-flake"
  mkdir -p "$PREFIX/nix/etc/termux-flake"
  tar -xzf "$WORK/termux-flake.tar.gz" -C "$PREFIX/nix/etc/termux-flake"
  [ -f "$PREFIX/nix/etc/termux-flake/flake.nix" ] \
    || die "termux-flake.tar.gz sin flake.nix"
  python3 - "$PREFIX/nix/etc/flake-registry.json" "$PREFIX/nix/etc/termux-flake" <<'PY'
import json, sys
catalog = sys.argv[2]
json.dump({
    "version": 2,
    "flakes": [
        {"from": {"type": "indirect", "id": fid},
         "to": {"type": "path", "path": catalog}}
        for fid in ("termux", "templates")
    ],
}, open(sys.argv[1], "w"), indent=2)
PY
  flake_registry_line="flake-registry = $PREFIX/nix/etc/flake-registry.json"
  note "flake del catálogo instalado en $PREFIX/nix/etc/termux-flake (registro termux y templates)"
else
  [ "$snapshot_verified" -ne 1 ] \
    || die "snapshot publicado sin termux-flake.tar.gz"
  note "AVISO: la cache no publica termux-flake.tar.gz; bootstrap sin flake local"
fi

write_conf() {
  # Si la activación dejó un enlace (o el directorio entero) del store, se
  # retira antes de escribir: escribir a través del enlace modificaría el
  # store (solo lectura).
  local dir
  dir=$(dirname "$1")
  if ! rm -f "$1" 2>/dev/null; then
    note "no se pudo retirar $1; se reemplaza $dir"
    rm -rf "$dir" 2>/dev/null || true
  fi
  mkdir -p "$dir"
  cat > "$1" <<EOF
# Nix for Termux: bootstrap independiente (termux-nix).
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
auto-optimise-store = false
system = ${ARCH}-android
ssl-cert-file = $PREFIX/etc/tls/cert.pem
substituters = $CACHE_URL
trusted-public-keys = $public_key
require-sigs = true
connect-timeout = 60
stalled-download-timeout = 300
filetransfer-retry-attempts = 5
narinfo-cache-negative-ttl = 0
# Red conservadora: HTTP/2 y muchas conexiones concurrentes se cuelgan o
# truncan contra los assets grandes de GitHub en Android (medido en AVD y
# telefono fisico). HTTP/1.1 con 2 conexiones es mas lento en redes ideales
# pero completa la descarga del toolchain sin reintentos manuales.
http2 = false
http-connections = 2
${flake_registry_line}
EOF
}
write_conf "$PREFIX/nix/etc/nix.conf"
write_conf "$PREFIX/etc/nix/nix.conf"
install -m 644 "$REPO_ROOT/keys/catalog-metadata.pub.pem" \
  "$PREFIX/nix/etc/catalog-metadata.pub.pem"
install -m 644 "$REPO_ROOT/scripts/essential.txt" \
  "$PREFIX/nix/etc/essential.txt"

# Catálogo pkg del bootstrap: el completo publicado para la arquitectura.
if curl -fsSL --retry 3 -o "$WORK/catalog.tsv" "$CACHE_URL/catalog.tsv"; then
  if [ "$snapshot_verified" -eq 1 ]; then
    snapshot_check_file "$snapshot_file" "$WORK/catalog.tsv" "catalog.tsv" \
      || die "catalog.tsv no pertenece al snapshot publicado"
  fi
  cp "$WORK/catalog.tsv" "$PREFIX/nix/etc/catalog.tsv"
elif [ "$snapshot_verified" -eq 1 ]; then
  die "snapshot publicado sin catalog.tsv"
else
  note "aviso: no se pudo descargar catalog.tsv; se usa solo el de semillas"
  python3 - "$WORK/catalog/packages.json" "$WORK/seed-outputs.tsv" \
      "$PREFIX/nix/etc/catalog.tsv" <<'PY'
import json, sys
spec = json.load(open(sys.argv[1]))
out = {}
for line in open(sys.argv[2]):
    name, path = line.rstrip("\n").split("\t")
    out[name] = path
with open(sys.argv[3], "w") as fh:
    for name in sorted(out):
        fh.write(f"{name}\t{spec[name]['version']}\t{out[name]}\n")
PY
fi
[ -s "$PREFIX/nix/etc/catalog.tsv" ] || die "catalog.tsv vacío"
# Filas de paquetes propios (nix/libblake3/termux-nix): sustituyen cualquier
# fila previa con ese nombre en el catálogo descargado.
python3 - "$PREFIX/nix/etc/catalog.tsv" "$WORK/own-paths.tsv" <<'PY'
import sys
from pathlib import Path
catalog, own = Path(sys.argv[1]), Path(sys.argv[2])
own_rows = {}
for line in own.read_text().splitlines():
    parts = line.split("\t")
    if len(parts) == 3:
        own_rows[parts[0]] = line
rows = [r for r in catalog.read_text().splitlines()
        if r.split("\t")[0] not in own_rows]
rows.extend(own_rows[k] for k in sorted(own_rows))
catalog.write_text("".join(r + "\n" for r in rows))
PY

# El perfil de Nix mete su bin/ (con el pkg de APT de termux-tools) delante
# de $PREFIX/bin en el login; sin esto `pkg install` ejecutaba APT.
mkdir -p "$PREFIX/etc/profile.d"
install -m 644 "$REPO_ROOT/scripts/profile-d-zz-termux-nix.sh" \
  "$PREFIX/etc/profile.d/zz-termux-nix.sh"

# bin/pkg nativo: no hay APT en este prefijo.
# termux-tools del cierre instala su propio bin/pkg: se sustituye.
rm -f "$PREFIX/bin/pkg"
cat > "$PREFIX/bin/pkg" <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
# pkg shim del bootstrap termux-nix: despacha al frontend Nix.
PREFIX=/data/data/com.termux/files/usr
TN="$PREFIX/nix/bin/termux-nix"
[ -x "$TN" ] || { echo "pkg: falta $TN" >&2; exit 1; }
exec "$TN" pkg "$@"
EOF
chmod 755 "$PREFIX/bin/pkg"

# En este prefijo no hay APT: el gestor es Nix desde el primer arranque. Sin
# este archivo `termux-nix status` reportaba `apt` (el default de coexistencia)
# y `switch --to nix` se negaba por no haber journal de switch.
printf 'nix\n' > "$STATE_DIR/manager"
# Acceso directo: los scripts viven en nix/bin (fuera de la activación) y la
# documentación invoca `termux-nix` directamente, así que debe estar en PATH.
chmod 755 "$STATE_DIR" 2>/dev/null || true
ln -sfn "$PREFIX/nix/bin/termux-nix" "$PREFIX/bin/termux-nix"

echo "== failsafe y limpieza del journal de ensamblado"
# El failsafe usa herramientas del host (tar, sha256sum): el bin del prefijo es
# payload Termux y no se ejecuta en el runner.
PREFIX="$PREFIX" bash "$PREFIX/nix/bin/termux-nix" failsafe
# El journal de la activación inicial se retira: la próxima operación de pkg
# crea uno nuevo con el inventario completo y ejecuta los scripts de
# mantenimiento en el dispositivo (aquí se omiten con --skip-maint porque el
# payload Termux no se ejecuta en el runner). El failsafe y las generaciones
# del perfil quedan como recuperación.
rm -f "$STATE_DIR/activation.tsv" "$STATE_DIR/activation.current"
rm -rf "$STATE_DIR/activation.backup"

echo "== verificación estructural"
[ -x "$PREFIX/bin/bash" ] || [ -L "$PREFIX/bin/bash" ] || die "falta bin/bash tras activar"
[ -e "$PREFIX/nix/var/nix/db/db.sqlite" ] || die "falta la base de datos del store"
[ -L "$PREFIX/nix/var/nix/profiles/default" ] || [ -e "$PREFIX/nix/var/nix/profiles/default" ] \
  || die "falta el perfil por defecto"
bad_links=$(find "$PREFIX" -type l -lname "$WORK/*" 2>/dev/null | wc -l)
[ "$bad_links" -eq 0 ] || die "$bad_links enlaces apuntan al directorio de trabajo"
for rel in bin/bash bin/sh bin/pkg nix/bin/termux-nix nix/etc/nix.conf \
           nix/etc/catalog.tsv nix/var/nix/db/db.sqlite; do
  [ -e "$PREFIX/$rel" ] || die "bootstrap incompleto: falta $rel"
done

echo "== comprobación de bibliotecas del payload de Nix"
# El binario es Bionic y no se ejecuta en el runner: se validan sus DT_NEEDED
# contra el árbol activado. Evita publicar un bootstrap que no pueda arrancar
# Nix (pasó con liblowdown.so.5 ausente del cierre de semillas).
missing_libs=()
while IFS= read -r -d '' f; do
  [ "$(head -c4 "$f" 2>/dev/null | od -An -tx1 | tr -d ' \n')" = 7f454c46 ] || continue
  while read -r lib; do
    [ -n "$lib" ] || continue
    case "$lib" in
      # Bibliotecas del sistema Android (no viven en el prefijo).
      libc.so|libdl.so|libm.so|liblog.so|libandroid.so|libstdc++.so) continue ;;
    esac
    if [ "${lib#/}" != "$lib" ]; then
      # NEEDED con ruta absoluta (p. ej. libsqlite3.so de Termux).
      [ -e "$lib" ] || missing_libs+=("$lib")
      continue
    fi
    [ -e "$PREFIX/lib/$lib" ] || [ -e "$nix_store_path/lib/$lib" ] \
      || [ -e "$blake3_store_path/lib/$lib" ] || missing_libs+=("$lib")
  done < <(readelf -d "$f" 2>/dev/null | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p')
done < <(find "$nix_store_path" -type f -print0)
if [ ${#missing_libs[@]} -gt 0 ]; then
  printf 'bootstrap: faltan bibliotecas para Nix:\n' >&2
  printf '%s\n' "${missing_libs[@]}" | sort -u >&2
  die "el cierre de semillas no cubre las dependencias de Nix"
fi

# TMPDIR de Termux: la app y termux-exec lo esperan en $PREFIX/tmp.
mkdir -p "$PREFIX/tmp"
chmod 700 "$PREFIX/tmp"

echo "== empaquetado"
tar --hard-dereference -czf "$OUT.tmp" -C "$(dirname "$PREFIX")" "$(basename "$PREFIX")"
mv "$OUT.tmp" "$OUT"
sha=$(sha256sum "$OUT" | cut -d' ' -f1)
printf '%s\n' "$sha" > "$OUT.sha256"
python3 - "$OUT" "$sha" "$ARCH" "$generation" "$CACHE_URL" "$public_key" "$WORK/own-paths.tsv" <<'PY'
import json, os, sys
out, sha, arch, generation, cache, key, own_file = sys.argv[1:8]
own = []
for line in open(own_file):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 3:
        own.append({"name": parts[0], "version": parts[1], "store_path": parts[2]})
manifest = {
    "artifact": os.path.basename(out),
    "sha256": sha,
    "size": os.path.getsize(out),
    "arch": arch,
    "generation": generation,
    "store_dir": "/data/data/com.termux/files/usr/nix/store",
    "substituter": cache,
    "public_key": key,
    "own_packages": own,
}
with open(out + ".json", "w") as fh:
    json.dump(manifest, fh, indent=2, sort_keys=True)
    fh.write("\n")
print(json.dumps(manifest, indent=2, sort_keys=True))
PY
# Firma del manifiesto (la verifica termux-nix-bootstrap prepare --manifest).
if [ -n "${METADATA_KEY_FILE:-}" ]; then
  [ -f "$METADATA_KEY_FILE" ] || die "falta METADATA_KEY_FILE: $METADATA_KEY_FILE"
  bash "$REPO_ROOT/scripts/sign-metadata.sh" "$METADATA_KEY_FILE" "$OUT.json"
  note "manifiesto firmado: $OUT.json.sig"
else
  note "AVISO: sin METADATA_KEY_FILE; el manifiesto queda sin firmar (solo desarrollo)"
fi
echo "bootstrap listo: $OUT"
