#!/data/data/com.termux/files/usr/bin/bash
# Smoke de swap real en MicroVM aarch64 sobre el prefijo Termux base, sin
# extraer el bootstrap completo: valida el camino mv portable (sin python3 en
# el prefijo base) y el swap con un prefijo sintético que satisface
# require_structure. La cobertura de libs del prefijo movido para un mv de
# coreutils (dinámico) está en tests/test_bootstrap_prefix.py.
set -uo pipefail
FAIL=0
ok() { echo "PASS: $*"; }
bad() { echo "FAIL: $*"; FAIL=$((FAIL + 1)); }
finish() { echo "RESULTADO: FAILS=$FAIL"; exit "$FAIL"; }

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
DEST=${PREFIX}-n
export PREFIX
# Sonda de memoria/entorno del guest (diagnóstico de RAM y límites del banco).
echo "MEMINFO: $(awk '/^(MemTotal|MemFree|MemAvailable|SwapTotal):/{printf "%s=%s%s ",$1,$2,$3}' /proc/meminfo)"
echo "MEMLIMIT: cgroup=$(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo n/a) self=$(tr '\n' ' ' < /proc/self/cgroup 2>/dev/null)"
command -v bash >/dev/null 2>&1 || { bad "prefijo base sin bash"; finish; }
[ -x "$PREFIX/bin/mv" ] || [ -x /system/bin/mv ] || { bad "sin mv base"; finish; }
ok "base Termux: Python=$(command -v python3 || echo ausente) mv=$(command -v mv || true) system/sh=$([ -x /system/bin/sh ] && echo si || echo no)"
if (exec 3<>/dev/ptmx) 2>/dev/null; then
    ok "pty: /dev/ptmx accesible desde untrusted_app (devpts montado en --pty)"
else
    bad "pty: /dev/ptmx no accesible; los builds locales de Nix fallarian"
fi
for c in /system/bin/mv /system/bin/xbin/mv /system/bin/linker64 /system/bin/sh; do
    if [ -x "$c" ]; then ok "binario base presente y ejecutable: $c"
    elif [ -e "$c" ]; then ok "binario base presente no ejecutable: $c"
    else ok "binario base ausente: $c"; fi
done

# Prefijo sintético (estructura bootstrap, binarios /system/bin/sh).
rm -rf "$DEST" "$DEST.sha256" "$DEST.provenance"
mkdir -p "$DEST/bin" "$DEST/nix/bin" "$DEST/nix/etc" \
    "$DEST/nix/store/00000000000000000000000000000000-nix-2.36.0/bin" \
    "$DEST/nix/var/nix/db" "$DEST/nix/var/nix/profiles"
printf 'nuevo\n' > "$DEST/marker-synthetic"
printf 'viejo\n' > "$PREFIX/marker-old"
if [ -x /system/bin/sh ]; then
    ln -s /system/bin/sh "$DEST/bin/bash"
    ln -s /system/bin/sh "$DEST/bin/sh"
else
    # Fallback: copia bash real + libs en lib del prefijo sintetico.
    cp -aL "$PREFIX/bin/bash" "$DEST/bin/bash" 2>/dev/null || true
    cp -aL "$PREFIX/lib" "$DEST/lib" 2>/dev/null || true
fi
cat > "$DEST/bin/nix" <<'EOS'
#!/system/bin/sh
echo "nix (Nix) 2.36.0"
exit 0
EOS
cat > "$DEST/bin/pkg" <<'EOS'
#!/system/bin/sh
exit 0
EOS
cat > "$DEST/nix/store/00000000000000000000000000000000-nix-2.36.0/bin/nix" <<'EOS'
#!/system/bin/sh
echo "nix (Nix) 2.36.0"
exit 0
EOS
chmod 755 "$DEST/bin/nix" "$DEST/bin/pkg" \
    "$DEST/nix/store/00000000000000000000000000000000-nix-2.36.0/bin/nix"
# El prefijo sintético debe poder ejecutar el journal/verificación tras el
# intercambio (cuando /data/.../usr/bin ya apunta al nuevo prefijo). En el
# MicroVM /system es real y sus herramientas (toybox) no viven en el prefijo.
for tool in dirname mkdir chmod grep mv date timeout rm rmdir ln cat cp stat \
        readlink sed tail basename mktemp sha256sum; do
    if [ -x "/system/bin/$tool" ]; then
        ln -sf "/system/bin/$tool" "$DEST/bin/$tool"
    fi
done
: > "$DEST/nix/bin/termux-nix"
: > "$DEST/nix/var/nix/db/db.sqlite"
: > "$DEST/nix/var/nix/profiles/default"
printf 'sandbox = false\n' > "$DEST/nix/etc/nix.conf"
# Procedencia de desarrollo coherente con el fixture sintético (no se
# ejecutó prepare, pero install revalida la procedencia antes del swap).
state="$DEST/nix/var/lib/termux-nix"
mkdir -p "$state"
chmod 700 "$state"
sha0=$(printf '%064d' 0)
arch=$(uname -m)
cat > "$state/bootstrap-artifact.json" <<EOF
{
  "arch": "$arch",
  "artifact": "bootstrap-$arch.tar.gz",
  "sha256": "$sha0",
  "size": 1
}
EOF
msha=$(sha256sum "$state/bootstrap-artifact.json" | awk '{print $1}')
{
    printf 'provenance_version=1\n'
    printf 'auth_policy=development\n'
    printf 'artifact=bootstrap-%s.tar.gz\n' "$arch"
    printf 'artifact_sha256=%s\n' "$sha0"
    printf 'artifact_size=1\n'
    printf 'manifest_sha256=%s\n' "$msha"
    printf 'signature_sha256=\n'
    printf 'manifest_schema=0\n'
    printf 'generation=\n'
    printf 'created_at=\n'
    printf 'release_version=\n'
    printf 'freshness=development-unverified\n'
} > "$state/bootstrap-provenance.tsv"
chmod 600 "$state/bootstrap-provenance.tsv"
cp "$state/bootstrap-provenance.tsv" "$DEST.provenance"
printf '%s\n' "$sha0" > "$DEST.sha256"
chmod 600 "$DEST.provenance" "$DEST.sha256"

BOOT=/data/data/com.termux/files/usr/bin/termux-nix-bootstrap
[ -f "$BOOT" ] || { bad "falta $BOOT"; finish; }
export HOME=/data/data/com.termux/files/home
mkdir -p "$HOME"
# TERMUX_NIX_FORCE_MV=1 reproduce el dispositivo sin renameat2/python3.
if timeout 300 env TERMUX_NIX_FORCE_MV=1 "$PREFIX/bin/bash" "$BOOT" \
        install --swap --yes --development-policy --dest "$DEST" > "$HOME/swap-smoke.log" 2>&1; then
    ok "bootstrap install --swap (mv portable) rc=0"
else
    bad "bootstrap install --swap falló"
    while IFS= read -r line; do printf 'LOG: %s\n' "$line"; done < "$HOME/swap-smoke.log"
    finish
fi
if [ "$(cat "$PREFIX/marker-synthetic" 2>/dev/null)" = nuevo ] \
        && [ "$(cat "$DEST/marker-old" 2>/dev/null)" = viejo ]; then
    ok "swap real: prefijo nuevo activo y anterior en $DEST"
else
    bad "estado tras swap inesperado"
fi
if "$PREFIX/bin/bash" -c 'echo shell-ok' | grep -q shell-ok; then
    ok "nuevo prefijo ejecuta bin/bash"
else
    bad "nuevo prefijo no ejecuta bin/bash"
fi
if compgen -G '/data/data/com.termux/files/.termux-nix-mv.*' >/dev/null; then
    bad "quedaron helpers mv temporales"
else
    ok "sin helpers mv temporales"
fi
finish
