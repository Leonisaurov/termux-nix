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
EXPECTED_MARKER=${RV4_EXPECTED_NIX_MARKER:-termux-nix-build m13 revision 5 patch0008-lock-fd}
NIX_DEB_VERSION=${RV4_NIX_DEB_VERSION:-2.36.0-5}
NIX_ARCH=${RV4_NIX_ARCH:-$(uname -m)}

die() { printf 'install-test-nix: FAIL: %s\n' "$*" >&2; exit 1; }

[ -f "$PAYLOAD_TAR" ] || die "falta payload $PAYLOAD_TAR"
old_bin=$(readlink -f "$PREFIX/bin/nix" 2>/dev/null || true)
[ -n "$old_bin" ] && [ -x "$old_bin" ] \
    || die "no se encontró el nix del bootstrap en $PREFIX/bin/nix"
old_store=${old_bin%/bin/nix}
nix_store_bin="$old_store/bin/nix-store"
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

# Reapunta symlinks del prefijo, del perfil y de los manifiestos de generación
# al store path reconstruido. Modifica solo el rootfs efímero de la prueba.
python3 - "$PREFIX" "$old_store" "$new_store" <<'PY'
import json
import os
import stat
import sys

prefix, old, new = sys.argv[1:4]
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
            if target == old or target.startswith(old + "/"):
                new_target = new + target[len(old):]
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
old_b = old.encode()
new_b = new.encode()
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
                data = open(q, "rb").read()
            except OSError:
                continue
            if old_b not in data:
                continue
            try:
                os.chmod(q, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
            with open(q, "wb") as fh:
                fh.write(data.replace(old_b, new_b))
            changed_files += 1

print(json.dumps({
    "old_store": old,
    "new_store": new,
    "changed_links": changed_links,
    "changed_profile_manifests": changed_files,
}, sort_keys=True))
PY

new_bin=$(readlink -f "$PREFIX/bin/nix")
case "$new_bin" in
    "$new_store"/*) ;;
    *) die "PREFIX/bin/nix sigue en $new_bin (esperado bajo $new_store)" ;;
esac
marker=$(cat "$new_store/share/nix/termux-build-marker.txt" 2>/dev/null || true)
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
