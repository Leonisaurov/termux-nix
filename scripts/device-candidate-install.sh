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
import json, os, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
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
        if "pkg=termux-nix" in lines:
            print(path)
            raise SystemExit(0)
'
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
  # Verificación/fallback de scripts de nix/bin (sync_own_tools debería
  # haberlos restaurado desde el payload del perfil).
  if [ -d "$backup/termux-nix-bin" ]; then
    mkdir -p "$BIN_DIR"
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
readlink -f "$PROFILE" > "$backup/profile-prev" 2>/dev/null || true
note "backup en $backup"

old_tools=$(old_tools_path "$nix_bin" || true)
old_version=''
if [ -n "$old_tools" ] && [ -f "$old_tools/nix-support/termux-meta" ]; then
  old_version=$(sed -n 's/^version=//p' "$old_tools/nix-support/termux-meta" | head -n1)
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
  --version "$cand_version" --arch aarch64 \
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
if ! "$PREFIX/bin/pkg" install "$new_store" >"$backup/candidate-install.log" 2>&1; then
  "$PREFIX/bin/pkg" rollback >>"$backup/candidate-install.log" 2>&1 || true
  rm -rf "$FLAKE_DIR"
  cp -a "$backup/termux-flake" "$FLAKE_DIR" || true
  die "falló pkg install del payload; ver $backup/candidate-install.log"
fi
if ! cmp -s "$BIN_DIR/termux-nix" "$new_store/nix/bin/termux-nix"; then
  die "sync_own_tools no instaló el payload nuevo; ver $backup/candidate-install.log"
fi
printf '%s\n' "$backup" > "$HOME/.termux-nix-candidate-backup"
printf '%s\n' "$new_store" > "$HOME/.termux-nix-candidate-store"
note "candidato instalado; backup=$backup payload=$new_store"
note "restaurar: device-candidate-install.sh --restore $backup"
