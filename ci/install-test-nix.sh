#!/data/data/com.termux/files/usr/bin/bash
# Instala un Nix reconstruido (artefacto de CI del PR) en un rootfs efímero
# de Termux Runtime. No toca ningún store real ni publica nada.
#
# Uso: install-test-nix.sh [payload.tar.gz]
#   payload.tar.gz contiene nix-2.36.0-termux/{bin,lib,share,...} extraído del
#   .deb de Nix del commit de la rama. Se añade al store con el nix-store
#   existente, se reapuntan los symlinks del prefijo y de las generaciones
#   del perfil al nuevo store path, y se actualiza el manifiesto del perfil
#   para que las mutaciones nativas posteriores conserven el binario nuevo.
set -euo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"
export PATH
export NIX_CONF_DIR=${NIX_CONF_DIR:-$PREFIX/nix/etc}

PAYLOAD_TAR=${1:-$HOME/rv4-nix-payload.tar.gz}
EXPECTED_MARKER=${RV4_EXPECTED_NIX_MARKER:-termux-nix-build m13 revision 6 patch0008-native-lock-recovery}
NIX_DEB_VERSION=${RV4_NIX_DEB_VERSION:-2.36.0-5}
NIX_ARCH=${RV4_NIX_ARCH:-$(uname -m)}

die() { printf 'install-test-nix: FAIL: %s\n' "$*" >&2; exit 1; }

[ -f "$PAYLOAD_TAR" ] || die "falta payload $PAYLOAD_TAR"
canon_prefix=$(readlink -f "$PREFIX" 2>/dev/null || printf '%s\n' "$PREFIX")
old_bin=$(readlink -f "$PREFIX/bin/nix" 2>/dev/null || true)
[ -n "$old_bin" ] && [ -x "$old_bin" ] \
    || die "no se encontró el nix del bootstrap en $PREFIX/bin/nix"
old_store_canon=${old_bin%/bin/nix}
old_store=''
raw_old=$(readlink "$PREFIX/bin/nix" 2>/dev/null || true)
case "$raw_old" in
    */bin/nix) old_store=${raw_old%/bin/nix} ;;
esac
if [ -z "$old_store" ]; then
    case "$old_store_canon" in
        "$canon_prefix"/*)
            old_store="$PREFIX/${old_store_canon#"$canon_prefix"/}" ;;
        *) old_store=$old_store_canon ;;
    esac
fi
nix_store_bin="$old_store_canon/bin/nix-store"
[ -x "$nix_store_bin" ] || die "falta $nix_store_bin"

work=$(mktemp -d "$HOME/rv4-nix-install.XXXXXX")
trap 'rm -rf "$work"' EXIT
tar -xzf "$PAYLOAD_TAR" -C "$work" \
    || die "no se pudo extraer $PAYLOAD_TAR"
payload="$work/nix-2.36.0-termux"
[ -x "$payload/bin/nix" ] || die "payload sin nix-2.36.0-termux/bin/nix"
# Misma metadata que add_deb_payload de scripts/build-bootstrap.sh: el store
# path del Nix reconstruido se identifica como paquete propio `nix`.
mkdir -p "$payload/nix-support"
printf 'pkg=nix\nversion=%s\narch=%s\n' \
    "$NIX_DEB_VERSION" "$NIX_ARCH" > "$payload/nix-support/termux-meta"

new_store=$("$nix_store_bin" --add-fixed --recursive sha256 "$payload") \
    || die "nix-store --add-fixed falló"
[ -x "$new_store/bin/nix" ] || die "store nuevo sin bin/nix: $new_store"
[ "$new_store" != "$old_store" ] \
    || die "el store path reconstruido coincide con el antiguo: $old_store"
new_store_canon=$(readlink -f "$new_store/bin/nix" 2>/dev/null || true)
new_store_canon=${new_store_canon%/bin/nix}
[ -n "$new_store_canon" ] || new_store_canon=$new_store

# Reapunta symlinks del prefijo, del perfil y de los manifiestos de generación
# al store path reconstruido. Modifica solo el rootfs efímero de la prueba.
# Se manejan las dos formas del prefijo (lógica /data/data/... y canónica
# /data/...): Nix emite la lógica pero readlink -f resuelve el symlink.
python3 - "$PREFIX" "$old_store" "$old_store_canon" \
    "$new_store" "$new_store_canon" <<'PY'
import json
import os
import re
import stat
import sys

prefix, old_logical, old_canon, new_logical, new_canon = sys.argv[1:6]
mapping = {}
for old, new in ((old_logical, new_logical),
                  (old_canon, new_canon)):
    if old and old != "/" and old not in mapping:
        mapping[old] = new
pairs = sorted(mapping.items(), key=lambda kv: len(kv[0]), reverse=True)
store = os.path.join(prefix, "nix", "store")
roots = [
    os.path.join(prefix, "bin"),
    os.path.join(prefix, "lib"),
    os.path.join(prefix, "share"),
    os.path.join(prefix, "nix", "var", "nix", "profiles"),
]
if os.path.isdir(store):
    for entry in os.listdir(store):
        if entry.endswith("-user-environment"):
            roots.append(os.path.join(store, entry))

def rewrite_target(target):
    for old, new in pairs:
        if target == old or target.startswith(old + "/"):
            return new + target[len(old):]
    return None

changed_links = 0
for root in roots:
    if not os.path.exists(root) and not os.path.islink(root):
        continue
    for dp, dns, fns in os.walk(root, followlinks=False):
        for name in list(dns) + fns:
            p = os.path.join(dp, name)
            if not os.path.islink(p):
                continue
            try:
                target = os.readlink(p)
            except OSError:
                continue
            new_target = rewrite_target(target)
            if new_target is None:
                continue
            tmp = p + ".rv4tmp." + str(os.getpid())
            if os.path.lexists(tmp):
                os.unlink(tmp)
            try:
                os.symlink(new_target, tmp)
                os.replace(tmp, p)
            except OSError:
                try:
                    os.chmod(dp, os.stat(dp).st_mode | stat.S_IWUSR)
                except OSError:
                    pass
                if os.path.lexists(tmp):
                    os.unlink(tmp)
                os.symlink(new_target, tmp)
                os.replace(tmp, p)
            changed_links += 1

changed_files = 0
old_alts = "|".join(re.escape(old) for old, _new in pairs)
pattern = re.compile(r"(?:" + old_alts + r")(?=/|[\"'\s]|$)")

def rewrite_text(text):
    return pattern.sub(lambda m: mapping[m.group(0)], text)

if os.path.isdir(store):
    for entry in os.listdir(store):
        p = os.path.join(store, entry)
        candidates = []
        if entry.endswith("-env-manifest.nix") and os.path.isfile(p):
            candidates.append(p)
        elif entry.endswith("-user-environment") and os.path.isdir(p):
            for name in ("manifest.json", "manifest.nix"):
                q = os.path.join(p, name)
                if os.path.isfile(q) and not os.path.islink(q):
                    candidates.append(q)
        for q in candidates:
            try:
                text = open(q, "r", encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            new_text = rewrite_text(text)
            if new_text == text:
                continue
            try:
                os.chmod(q, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
            with open(q, "w", encoding="utf-8") as fh:
                fh.write(new_text)
            changed_files += 1

print(json.dumps({
    "old_store": old_logical,
    "new_store": new_logical,
    "changed_links": changed_links,
    "changed_profile_manifests": changed_files,
}, sort_keys=True))
PY

new_bin=$(readlink -f "$PREFIX/bin/nix")
case "$new_bin" in
    "$new_store"/*|"$new_store_canon"/*) ;;
    *) die "PREFIX/bin/nix sigue en $new_bin (esperado bajo $new_store)" ;;
esac
marker=$(cat "$new_store_canon/share/nix/termux-build-marker.txt" 2>/dev/null || true)
[ "$marker" = "$EXPECTED_MARKER" ] \
    || die "marker inesperado: '$marker' (esperado '$EXPECTED_MARKER')"
grep -aq 'TERMUX_NIX_PROFILE_LOCKED_FD' "$new_bin" \
    || die "el binario nuevo no contiene TERMUX_NIX_PROFILE_LOCKED_FD"
grep -aq 'TERMUX_NIX_BOOTSTRAP_LOCKED_FD' "$new_bin" \
    || die "el binario nuevo no contiene TERMUX_NIX_BOOTSTRAP_LOCKED_FD"
sha=$(sha256sum "$new_bin" | cut -d' ' -f1)
identity=$(printf '{"binary":"%s","marker":"%s","new_store":"%s","old_store":"%s","sha256":"%s"}' \
    "$new_bin" "$marker" "$new_store" "$old_store" "$sha")
printf '%s\n' "$identity" > "$HOME/rv4-nix-identity.json"
printf 'NIX_TEST_IDENTITY_JSON=%s\n' "$identity"
printf 'install-test-nix: OK bin=%s marker=%s\n' "$new_bin" "$marker"
