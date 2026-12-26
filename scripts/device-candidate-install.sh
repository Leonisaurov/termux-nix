#!/data/data/com.termux/files/usr/bin/bash
# Instala un candidato local de termux-nix sobre el prefijo existente sin
# reconstruir Nix ni descargar el catálogo. Los scripts viajan como un store
# path real del paquete termux-nix (misma fuente que el bootstrap:
# scripts/tools-payload.py) y se instalan con `pkg install <store-path>`, de
# modo que `sync_own_tools` los conserva tras cada cambio de perfil. El flake
# del catálogo se regenera desde el flake base + repo fuente.
# Hace respaldo completo para restaurar con --restore.
#
# Uso:
#   device-candidate-install.sh SRC_DIR
#   device-candidate-install.sh --restore BACKUP_DIR
set -euo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
NIX_ROOT=$PREFIX/nix
PROFILE=$NIX_ROOT/var/nix/profiles/default
FLAKE_DIR=$NIX_ROOT/etc/termux-flake
BIN_DIR=$NIX_ROOT/bin
CONF_DIR=$NIX_ROOT/etc

die() { printf 'candidate-install: %s\n' "$*" >&2; exit 1; }
note() { printf 'candidate-install: %s\n' "$*"; }

find_nix_tool() { # nombre -> ruta ejecutable
  local name=$1 cand
  for cand in "$PROFILE/bin/$name" "$PREFIX/bin/$name"; do
    if [ -x "$cand" ]; then printf '%s\n' "$cand"; return 0; fi
  done
  cand=$(command -v "$name" 2>/dev/null || true)
  [ -n "$cand" ] && [ -x "$cand" ] && { printf '%s\n' "$cand"; return 0; }
  for cand in "$NIX_ROOT"/store/*-nix-*/bin/"$name"; do
    if [ -x "$cand" ]; then printf '%s\n' "$cand"; return 0; fi
  done
  return 1
}

old_tools_path() {
  local nix=$1
  NIX_CONF_DIR="$CONF_DIR" "$nix" profile list --profile "$PROFILE" --json \
    2>/dev/null | python3 -c '
import json, os, re, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)

def vkey(ver):
    # Ordena versiones de termux-nix (numéricas y sufijos .candidate.<ts>)
    # igual que el planificador: nunca elige una entrada obsoleta por orden.
    out = []
    for tok in re.findall(r"[0-9]+|[A-Za-z]+", ver or ""):
        out.append((1, int(tok)) if tok.isdigit() else (0, tok))
    return tuple(out)

found = []
for _name, el in (data.get("elements") or {}).items():
    if not isinstance(el, dict):
        continue
    cands = []
    if el.get("path"):
        cands.append(el["path"])
    for p in el.get("storePaths") or []:
        if p not in cands:
            cands.append(p)
    for path in cands:
        meta = os.path.join(path, "nix-support", "termux-meta")
        try:
            lines = open(meta, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        if "pkg=termux-nix" not in lines:
            continue
        ver = ""
        for line in lines:
            if line.startswith("version="):
                ver = line.split("=", 1)[1]
        found.append((vkey(ver), path))
if found:
    found.sort()
    print(found[-1][1])
'
}

verify_installed_payload() { # store_path
  local store_path=$1
  python3 - "$store_path" "$BIN_DIR" "$CONF_DIR" <<'PY'
import hashlib, os, sys
store, bin_dir, conf_dir = sys.argv[1:4]
manifest = os.path.join(store, "nix-support", "payload-sha256")
try:
    lines = [l for l in open(manifest, encoding="utf-8").read().splitlines() if l]
except OSError:
    sys.stderr.write("candidate-install: falta nix-support/payload-sha256\n")
    raise SystemExit(1)
if not lines:
    sys.stderr.write("candidate-install: manifiesto de payload vacío\n")
    raise SystemExit(1)
checked = 0
for line in lines:
    try:
        digest, rel = line.split("  ", 1)
    except ValueError:
        sys.stderr.write("candidate-install: manifiesto mal formado: %r\n" % line)
        raise SystemExit(1)
    src = os.path.join(store, rel)
    try:
        data = open(src, "rb").read()
    except OSError:
        sys.stderr.write("candidate-install: falta en payload: %s\n" % rel)
        raise SystemExit(1)
    if hashlib.sha256(data).hexdigest() != digest:
        sys.stderr.write("candidate-install: hash de payload no coincide: %s\n" % rel)
        raise SystemExit(1)
    if rel.startswith("nix/bin/"):
        live = os.path.join(bin_dir, rel[len("nix/bin/"):])
    elif rel.startswith("nix/etc/"):
        live = os.path.join(conf_dir, rel[len("nix/etc/"):])
    else:
        continue
    try:
        installed = open(live, "rb").read()
    except OSError:
        sys.stderr.write("candidate-install: no instalado: %s\n" % live)
        raise SystemExit(1)
    if hashlib.sha256(installed).hexdigest() != digest:
        sys.stderr.write("candidate-install: instalado no coincide con manifiesto: %s\n" % live)
        raise SystemExit(1)
    checked += 1
if checked == 0:
    sys.stderr.write("candidate-install: manifiesto sin ficheros instalables\n")
    raise SystemExit(1)
PY
}

PREFIX_SHIM_NAMES=(
  py3compile py3compile.pre-termux-nix
  py3clean py3clean.pre-termux-nix
  dpkg dpkg.pre-termux-nix
  dpkg-query dpkg-query.pre-termux-nix
  update-alternatives update-alternatives.pre-termux-nix
)

restore_prefix_shims() {
  # Devuelve los shims de mantenimiento al estado exacto guardado en el
  # backup (o los retira si no existían). Sin prefix-shims (backups antiguos)
  # aplica la reparación conservadora: retira los shims de mantenimiento si
  # no había binario previo y conserva update-alternatives del motor M21.
  local name pub bak stale rec
  if [ -f "$backup/prefix-shims/manifest.tsv" ]; then
    while IFS=$'\t' read -r name rec; do
      [ -n "$name" ] || continue
      pub=$PREFIX/bin/$name
      if [ "$rec" = present ]; then
        tmp=$PREFIX/bin/.$name.restore.$$
        cp -a "$backup/prefix-shims/$name" "$tmp" \
          || die "no se pudo preparar $pub desde backup"
        mv -Tf "$tmp" "$pub" || die "no se pudo restaurar $pub"
      else
        rm -f "$pub" 2>/dev/null || die "no se pudo retirar $pub"
      fi
    done < "$backup/prefix-shims/manifest.tsv"
    note "shims del prefijo restaurados desde backup"
    return 0
  fi
  for name in py3compile py3clean dpkg dpkg-query; do
    pub=$PREFIX/bin/$name
    bak=$pub.pre-termux-nix
    if [ -f "$pub" ] && grep -q "termux-nix maint compat shim: $name" "$pub" 2>/dev/null; then
      if [ -e "$bak" ] || [ -L "$bak" ]; then
        mv -Tf "$bak" "$pub" || die "no se pudo restaurar $pub"
        note "$name previo restaurado"
      else
        rm -f "$pub" 2>/dev/null || die "no se pudo retirar el shim $pub"
        note "shim $name retirado"
      fi
    elif [ -e "$bak" ] || [ -L "$bak" ]; then
      if [ ! -e "$pub" ] && [ ! -L "$pub" ]; then
        mv -Tf "$bak" "$pub" || die "no se pudo restaurar $pub"
        note "$name previo restaurado"
      else
        stale="$bak.stale.$$"
        mv -Tf "$bak" "$stale" 2>/dev/null || true
        note "aviso: $name actual no es el shim; backup previo conservado en $stale"
      fi
    fi
  done
  pub=$PREFIX/bin/update-alternatives
  bak=$pub.pre-termux-nix
  if [ -e "$bak" ] || [ -L "$bak" ]; then
    if { [ -f "$pub" ] && grep -q "termux-nix update-alternatives" "$pub" 2>/dev/null; } \
            || { [ ! -e "$pub" ] && [ ! -L "$pub" ]; }; then
      mv -Tf "$bak" "$pub" || die "no se pudo restaurar $pub"
      note "update-alternatives previo restaurado"
    else
      stale="$bak.stale.$$"
      mv -Tf "$bak" "$stale" 2>/dev/null || true
      note "aviso: update-alternatives actual no es el shim; backup previo conservado en $stale"
    fi
  fi
}

restore_state_from_backup() {
  # Restaurar el estado de activación/mantenimiento previo al candidato
  # (journal, caché derivada, marcadores); locks se conservan del proceso vivo.
  # Siempre se limpia el estado actual, aunque el backup no tuviera state/
  # (prefijo sin estado previo): el candidato pudo crear journal/caché.
  local state_dir=$NIX_ROOT/var/lib/termux-nix
  if [ -d "$state_dir" ]; then
    find "$state_dir" -mindepth 1 -maxdepth 1 \
      ! -name 'lock.flock' ! -name 'activate.lock' \
      -exec rm -rf -- {} + 2>/dev/null || true
  fi
  if [ -d "$backup/state" ]; then
    mkdir -p "$state_dir"
    cp -a "$backup/state/." "$state_dir"/ 2>/dev/null || true
  fi
}

restore_payload_files_from_backup() {
  # Verificación/fallback de scripts de nix/bin y etc del payload
  # (sync_own_tools debería haberlos restaurado desde el payload del perfil).
  local f name tmp
  if [ -d "$backup/termux-nix-bin" ]; then
    mkdir -p "$BIN_DIR"
    # Retirar helpers del candidato que no existían en el backup (p. ej.
    # termux-nix-maint-compat.py precargado antes de pkg remove).
    for f in "$BIN_DIR"/*; do
      [ -f "$f" ] || continue
      name=$(basename "$f")
      [ -f "$backup/termux-nix-bin/$name" ] && continue
      rm -f "$f"
    done
    for f in "$backup"/termux-nix-bin/*; do
      [ -f "$f" ] || continue
      name=$(basename "$f")
      if ! cmp -s "$f" "$BIN_DIR/$name" 2>/dev/null; then
        note "AVISO: $name no coincidía tras rollback; restaurado desde backup"
        tmp=$BIN_DIR/.restore.$$.tmp
        cp -p "$f" "$tmp"
        mv -f "$tmp" "$BIN_DIR/$name"
      fi
    done
  fi
  if [ -d "$backup/termux-nix-etc" ]; then
    mkdir -p "$CONF_DIR"
    for f in "$backup"/termux-nix-etc/*; do
      [ -f "$f" ] || continue
      name=$(basename "$f")
      if ! cmp -s "$f" "$CONF_DIR/$name" 2>/dev/null; then
        note "AVISO: $name no coincidía tras rollback; restaurado desde backup"
        tmp=$CONF_DIR/.restore.$$.tmp
        cp -p "$f" "$tmp"
        mv -f "$tmp" "$CONF_DIR/$name"
      fi
    done
  fi
}

if [ "${1:-}" = "--restore" ]; then
  backup=${2:-}
  [ -n "$backup" ] && [ -d "$backup" ] || die "falta BACKUP_DIR"
  [ -d "$backup/termux-flake" ] || die "backup sin termux-flake"
  # Restaurar primero el flake y después el perfil (generación previa real),
  # para que la activación y sync_own_tools usen el flake y el payload
  # originales.
  rm -rf "$FLAKE_DIR.new"
  cp -a "$backup/termux-flake" "$FLAKE_DIR.new"
  rm -rf "$FLAKE_DIR"
  mv "$FLAKE_DIR.new" "$FLAKE_DIR"
  if [ -f "$backup/profile-prev" ]; then
    prev_target=$(cat "$backup/profile-prev")
    cur=$(readlink -f "$PROFILE" 2>/dev/null || true)
    tries=0
    while [ -n "$prev_target" ] && [ "$cur" != "$prev_target" ] && [ "$tries" -lt 6 ]; do
      "$PREFIX/bin/pkg" rollback >>"$backup/restore-rollback.log" 2>&1 || break
      tries=$((tries + 1))
      cur=$(readlink -f "$PROFILE" 2>/dev/null || true)
    done
    if [ -n "$prev_target" ] && [ "$cur" != "$prev_target" ]; then
      die "no se pudo volver a la generación previa ($cur != $prev_target)"
    fi
  fi
  restore_state_from_backup
  # Restaura exactamente los shims/ficheros previos del prefijo que la
  # migración de mantenimiento pudo sustituir (py3compile, py3clean, dpkg,
  # dpkg-query, update-alternatives y sus respaldos .pre-termux-nix).
  restore_prefix_shims
  restore_payload_files_from_backup
  note "restaurado $backup"
  exit 0
fi

SRC=${1:-}
[ -n "$SRC" ] && [ -d "$SRC" ] || die "uso: $0 SRC_DIR | --restore BACKUP_DIR"
[ -f "$SRC/scripts/gen-flake.py" ] || die "SRC_DIR no parece checkout termux-nix"
[ -d "$SRC/nix/termuxpkgs" ] || die "SRC_DIR sin nix/termuxpkgs"
[ -f "$SRC/scripts/tools-payload.py" ] || die "SRC_DIR sin scripts/tools-payload.py"
[ -d "$FLAKE_DIR" ] || die "no existe flake base $FLAKE_DIR"

nix_bin=$(find_nix_tool nix) || die "no se encontró nix"
nix_store=$(find_nix_tool nix-store) || die "no se encontró nix-store"

ts=$(date -u +%Y%m%dT%H%M%SZ)
backup=$HOME/termux-nix-candidate-backup-$ts
mkdir -p "$backup"
cp -a "$BIN_DIR" "$backup/termux-nix-bin"
cp -a "$FLAKE_DIR" "$backup/termux-flake"
mkdir -p "$backup/termux-nix-etc"
for f in "$CONF_DIR/catalog-metadata.pub.pem" "$CONF_DIR/essential.txt"; do
  [ -f "$f" ] && cp -a "$f" "$backup/termux-nix-etc/"
done
mkdir -p "$backup/prefix-shims"
: > "$backup/prefix-shims/manifest.tsv"
for name in "${PREFIX_SHIM_NAMES[@]}"; do
  p=$PREFIX/bin/$name
  if [ -e "$p" ] || [ -L "$p" ]; then
    printf '%s\tpresent\n' "$name" >> "$backup/prefix-shims/manifest.tsv"
    cp -a "$p" "$backup/prefix-shims/$name" \
      || die "no se pudo respaldar $p"
  else
    printf '%s\tabsent\n' "$name" >> "$backup/prefix-shims/manifest.tsv"
  fi
done
state_dir=$NIX_ROOT/var/lib/termux-nix
mkdir -p "$backup/state"
if [ -d "$state_dir" ]; then
  cp -a "$state_dir"/. "$backup/state"/ 2>/dev/null || true
  rm -f "$backup/state/lock.flock" "$backup/state/activate.lock" \
    "$backup/state"/.sync.* 2>/dev/null || true
fi
readlink -f "$PROFILE" > "$backup/profile-prev" 2>/dev/null || true
note "backup en $backup"

rollback_to_backup_profile() {
  local target cur tries=0
  target=$(cat "$backup/profile-prev" 2>/dev/null || true)
  [ -n "$target" ] || return 0
  cur=$(readlink -f "$PROFILE" 2>/dev/null || true)
  while [ "$cur" != "$target" ] && [ "$tries" -lt 6 ]; do
    "$PREFIX/bin/pkg" rollback >>"$backup/candidate-install.log" 2>&1 || return 1
    tries=$((tries + 1))
    cur=$(readlink -f "$PROFILE" 2>/dev/null || true)
  done
  [ "$cur" = "$target" ]
}

restore_live_flake() {
  rm -rf "$FLAKE_DIR"
  cp -a "$backup/termux-flake" "$FLAKE_DIR" || true
}

recover_after_failed_install() {
  # Mismo alcance que --restore: perfil/flake, estado, shims y scripts del
  # payload. Ante fallo de pkg/verificación no se deja residuo del candidato;
  # el backup se conserva para diagnóstico/restauración manual.
  rollback_to_backup_profile || true
  restore_live_flake || true
  restore_state_from_backup
  restore_prefix_shims
  restore_payload_files_from_backup
  rm -rf "$FLAKE_DIR.new" "$HOME/termux-nix-candidate-flake" \
    "$HOME/.termux-nix-candidate"
}

link_basename() {
  case "$1" in
    /*) basename "$1" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

old_tools=$(old_tools_path "$nix_bin" || true)
old_version=''
old_arch=''
if [ -n "$old_tools" ] && [ -f "$old_tools/nix-support/termux-meta" ]; then
  old_version=$(sed -n 's/^version=//p' "$old_tools/nix-support/termux-meta" | head -n1)
  old_arch=$(sed -n 's/^arch=//p' "$old_tools/nix-support/termux-meta" | head -n1)
fi
arch=${old_arch:-${TERMUX_NIX_ARCH:-$(uname -m 2>/dev/null || true)}}
case "$arch" in
  armv7l|armv8l) arch=arm ;;
  i386|i686) arch=i686 ;;
esac
[ -n "$arch" ] || arch=aarch64
legacy_replace=0
if [ -n "$old_tools" ]; then
  mgr_src=$BIN_DIR/termux-nix
  [ -f "$mgr_src" ] || mgr_src=$old_tools/nix/bin/termux-nix
  if [ -f "$mgr_src" ] && ! grep -q 's1_plan_run' "$mgr_src"; then
    # Gestor anterior (M21): su `pkg install` no retira la entrada previa de
    # termux-nix y `nix profile add` falla por conflicto de ficheros. Se
    # retira con el propio gestor antes de instalar el payload nuevo.
    legacy_replace=1
  fi
fi
if [ -n "$old_version" ]; then
  # Estrictamente posterior a la versión instalada (el planificador S1
  # rechaza downgrades/empates no equivalentes).
  cand_version="${old_version}.candidate.${ts}"
else
  count=$(git -C "$SRC" rev-list --count HEAD 2>/dev/null || echo 0)
  short=$(git -C "$SRC" rev-parse --short=12 HEAD 2>/dev/null || echo local)
  cand_version="${count}.${short}.candidate.${ts}"
fi

payload_root=$(mktemp -d "${TMPDIR:-$PREFIX/tmp}/tn-payload.XXXXXX")
payload=$payload_root/termux-nix-$cand_version
mkdir -p "$payload_root"
python3 "$SRC/scripts/tools-payload.py" \
  --repo-root "$SRC" --out "$payload" \
  --version "$cand_version" --arch "$arch" \
  || { rm -rf "$payload_root"; die "falló tools-payload.py"; }
new_store=$(NIX_CONF_DIR="$CONF_DIR" "$nix_store" --add-fixed --recursive \
  sha256 "$payload") || { rm -rf "$payload_root"; die "falló nix-store --add-fixed"; }
rm -rf "$payload_root"
note "payload termux-nix: $new_store ($cand_version)"

cand=$HOME/termux-nix-candidate-flake
python3 "$SRC/scripts/build-candidate-flake.py" \
  --base-flake "$FLAKE_DIR" --out "$cand" --repo-root "$SRC" >/dev/null \
  || die "falló build-candidate-flake.py"

rm -rf "$FLAKE_DIR.new"
cp -a "$cand" "$FLAKE_DIR.new"
if ! mv "$FLAKE_DIR" "$backup/termux-flake-live" \
    || ! mv "$FLAKE_DIR.new" "$FLAKE_DIR"; then
  rm -rf "$FLAKE_DIR"
  cp -a "$backup/termux-flake" "$FLAKE_DIR" || true
  die "falló el intercambio del flake; restaurado backup"
fi

# Instalación real: `pkg install` sustituye el store path termux-nix del
# perfil y tras el cambio ejecuta sync_own_tools desde el nuevo payload.
mkdir -p "$HOME/.termux-nix-candidate"
install -m 755 "$SRC/scripts/device-candidate-install.sh" \
  "$HOME/.termux-nix-candidate/device-candidate-install.sh"
pre_remove_link=''
after_remove_link=''
if [ "$legacy_replace" -eq 1 ]; then
  # El gestor M21 ejecuta la activación de su propia retirada con
  # $NIX_ROOT/bin/termux-nix-activate. Si se deja su motor M21 (sin
  # adaptador P0.1), los postinst de paquetes restantes (p. ej. python con
  # py3compile/debpython) fallan con FileNotFoundError de dpkg. Se precarga
  # el motor M22 y el helper compatible antes de invocar el pkg viejo; el
  # backup de nix/bin ya existe y se restaura si algo falla.
  for stage_name in termux-nix-activate termux-nix-maint-compat.py; do
    stage_src=$new_store/nix/bin/$stage_name
    [ -f "$stage_src" ] || die "falta $stage_name en el payload $new_store"
    stage_tmp=$BIN_DIR/.$stage_name.stage.$$
    cp "$stage_src" "$stage_tmp" \
      && chmod 755 "$stage_tmp" \
      && mv -f "$stage_tmp" "$BIN_DIR/$stage_name" \
      || { rm -f "$stage_tmp"; die "no se pudo precargar $stage_name"; }
  done
  note "motor M22 precargado para la activación de retirada M21"
  pre_remove_link=$(readlink "$PROFILE" 2>/dev/null || true)
  note "gestor anterior sin plan S1: retirando termux-nix previo con pkg remove"
  if ! env TERMUX_NIX_M21_HANDOFF=1 "$PREFIX/bin/pkg" remove --force termux-nix >>"$backup/candidate-install.log" 2>&1; then
    recover_after_failed_install
    die "falló pkg remove del termux-nix previo; ver $backup/candidate-install.log"
  fi
  after_remove_link=$(readlink "$PROFILE" 2>/dev/null || true)
fi
if [ "$legacy_replace" -eq 1 ]; then
  if ! env TERMUX_NIX_M21_HANDOFF=1 "$PREFIX/bin/pkg" install "$new_store" >>"$backup/candidate-install.log" 2>&1; then
    recover_after_failed_install
    die "falló pkg install del payload; ver $backup/candidate-install.log"
  fi
elif ! "$PREFIX/bin/pkg" install "$new_store" >>"$backup/candidate-install.log" 2>&1; then
  recover_after_failed_install
  die "falló pkg install del payload; ver $backup/candidate-install.log"
fi
if ! verify_installed_payload "$new_store"; then
  recover_after_failed_install
  die "el payload instalado no coincide con su manifiesto; ver $backup/candidate-install.log"
fi
if [ "$legacy_replace" -eq 1 ] && [ -n "$after_remove_link" ] \
    && [ "$after_remove_link" != "$pre_remove_link" ]; then
  # La retirada previa dejó una generación intermedia; se retira su enlace
  # para que `pkg rollback` vuelva directamente a la generación M21 original.
  cur_link=$(readlink "$PROFILE" 2>/dev/null || true)
  if [ "$(link_basename "$after_remove_link")" != "$(link_basename "$cur_link")" ]; then
    case "$after_remove_link" in
      /*) mid_path=$after_remove_link ;;
      *) mid_path=$(dirname "$PROFILE")/$after_remove_link ;;
    esac
    base=$(basename "$PROFILE")
    if [ -L "$mid_path" ] \
        && [ "$(dirname "$mid_path")" = "$(dirname "$PROFILE")" ]; then
      case "$(basename "$mid_path")" in
        "$base"-*-link) rm -f "$mid_path" ;;
      esac
    fi
  fi
fi
printf '%s\n' "$backup" > "$HOME/.termux-nix-candidate-backup"
printf '%s\n' "$new_store" > "$HOME/.termux-nix-candidate-store"
if [ "$legacy_replace" -eq 1 ]; then
  # El gestor M21 ya sincronizó el payload M22, pero su motor no conoce la
  # migración de mantenimiento ni la caché derivada. La primera activación
  # con el gestor/motor nuevos completa la migración M21 -> M22.
  if ! "$BIN_DIR/termux-nix" activate --on-collision keep \
      >>"$backup/candidate-install.log" 2>&1; then
    die "candidato instalado, pero la activación/migración M22 no completó; reintenta: termux-nix activate (ver $backup/candidate-install.log)"
  fi
fi
note "candidato instalado; backup=$backup payload=$new_store"
note "restaurar: device-candidate-install.sh --restore $backup"
