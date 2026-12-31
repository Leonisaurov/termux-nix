#!/bin/bash
# Workstream G — validación física acotada en Termux real.
# Solo usa directorios temporales bajo $HOME/wg-qual/work; no toca $PREFIX real,
# el perfil real, el store real ni la distribución pública.
set -u
ROOT="$HOME/wg-qual/scripts"
WORK="$HOME/wg-qual/work"
PASS=0
FAIL=0
ok() { echo "PASS: $*"; PASS=$((PASS + 1)); }
bad() { echo "FAIL: $*"; FAIL=$((FAIL + 1)); }
check() { # descripción rc esperado
    if [ "$2" -eq "$3" ]; then ok "$1 (rc=$2)"; else bad "$1 (rc=$2, esperado $3)"; fi
}

REAL_PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
REAL_PROFILE_TARGET_BEFORE=$(readlink "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_PROFILE_STAT_BEFORE=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_MARKER_BEFORE=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/bin/termux-nix" 2>/dev/null || true)

rm -rf "$WORK"
mkdir -p "$WORK"
cleanup() {
    chmod -R u+rwX "$WORK" 2>/dev/null || true
    rm -rf "$WORK"
}
trap cleanup EXIT

echo "== entorno físico"
echo "uid=$(id -u) arch=$(uname -m) python=$(python3 --version 2>&1)"
echo "bash=$BASH_VERSION prefix_real=$REAL_PREFIX"
echo "perfil_real_antes=${REAL_PROFILE_TARGET_BEFORE:-none}"

echo "== GEN-001: PATH sin pathname expansion"
GLOB="$WORK/glob"
mkdir -p "$GLOB/dir with spaces"
: > "$GLOB/AA"; : > "$GLOB/AB"; : > "$GLOB/foo"
EXPECTED="/data/data/com.termux/files/usr/bin:$GLOB/*:$GLOB/A?:$GLOB/no-match-*:$GLOB/dir with spaces:$GLOB/foo:$GLOB/foo:/usr/bin"
for shell in bash sh; do
    command -v "$shell" >/dev/null 2>&1 || continue
    OUT=$(GEN_GLOB="$GLOB" GEN_ROOT="$ROOT" "$shell" -c '
        cd "$GEN_GLOB" || exit 2
        IFS=:
        PATH="/data/data/com.termux/files/usr/bin:$GEN_GLOB/*:$GEN_GLOB/A?::$GEN_GLOB/no-match-*:$GEN_GLOB/dir with spaces:$GEN_GLOB/foo:$GEN_GLOB/foo:/usr/bin:/data/data/com.termux/files/usr/bin"
        . "$GEN_ROOT/profile-d-zz-termux-nix.sh"
        printf "%s|%s" "$PATH" "$IFS"
    ' 2>"$WORK/gen001-$shell.err")
    RC=$?
    if [ "$RC" -eq 0 ] && [ "$OUT" = "$EXPECTED|:" ]; then
        ok "GEN-001 $shell PATH literal ($OUT)"
    else
        bad "GEN-001 $shell got rc=$RC out=[$OUT] err=[$(cat "$WORK/gen001-$shell.err")]"
    fi
done
for shell in bash sh; do
    command -v "$shell" >/dev/null 2>&1 || continue
    OUT=$(GEN_ROOT="$ROOT" "$shell" -c '
        set -f
        IFS=:
        PATH="/a:/b"
        . "$GEN_ROOT/profile-d-zz-termux-nix.sh"
        p1=$PATH
        . "$GEN_ROOT/profile-d-zz-termux-nix.sh"
        case $- in *f*) nf=on;; *) nf=off;; esac
        printf "%s|%s|%s" "$p1" "$PATH" "$nf"
    ' 2>&1)
    RC=$?
    if [ "$RC" -eq 0 ] && [ "$OUT" = "/data/data/com.termux/files/usr/bin:/a:/b|/data/data/com.termux/files/usr/bin:/a:/b|on" ]; then
        ok "GEN-001 $shell source repetido y set -f preservado"
    else
        bad "GEN-001 $shell repetido rc=$RC out=[$OUT]"
    fi
done

echo "== TN-002: termux-nix rechaza nix profile list --json inválido"
NP="$WORK/prefix-nix"
mkdir -p "$NP/bin" "$NP/nix/etc" "$WORK/home"
cat > "$NP/bin/nix" <<'PYNIX'
#!/bin/sh
if [ "$1" = "profile" ] && [ "$2" = "list" ]; then
    printf '%s' "${FAKE_PROFILE_JSON:-{malformado}"
    exit 0
fi
exit 2
PYNIX
chmod 755 "$NP/bin/nix"
for label in syntax top-list elements-list duplicate storepath-type; do
    case "$label" in
        syntax) js='{malformado' ;;
        top-list) js='[]' ;;
        elements-list) js='{"elements": []}' ;;
        duplicate) js='{"elements": {}, "elements": {}}' ;;
        storepath-type) js='{"elements": {"x": {"storePaths": [123]}}}' ;;
    esac
    OUT=$(FAKE_PROFILE_JSON="$js" PREFIX="$NP" HOME="$WORK/home" \
        bash "$ROOT/termux-nix" pkg list-installed 2>&1)
    RC=$?
    if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "respuesta inválida de nix profile list" \
            && ! printf '%s' "$OUT" | grep -q "Traceback"; then
        ok "TN-002 termux-nix JSON inválido ($label, rc=$RC)"
    else
        bad "TN-002 termux-nix JSON inválido ($label, rc=$RC) out=[$OUT]"
    fi
done
if [ ! -e "$NP/nix/var/nix/profiles/default" ]; then
    ok "TN-002 termux-nix no creó perfil al fallar"
else
    bad "TN-002 termux-nix creó perfil al fallar"
fi

echo "== TN-002: closure snapshot fail-closed"
CLOSURE="$ROOT/termux-nix-closure.py"
for label in syntax top-list version element storepaths missing-path; do
    case "$label" in
        syntax) body='{truncado' ;;
        top-list) body='[]' ;;
        version) body='{"version": 2, "elements": {}}' ;;
        element) body='{"version": 3, "elements": {"x": "no-dict"}}' ;;
        storepaths) body='{"version": 3, "elements": {"x": {"storePaths": "no-lista"}}}' ;;
        missing-path) body='{"version": 3, "elements": {"x": {"storePaths": ["/no/existe"]}}}' ;;
    esac
    M="$WORK/m-$label.json"; O="$WORK/out-$label.txt"
    printf '%s' "$body" > "$M"
    OUT=$(python3 "$CLOSURE" snapshot --manifest "$M" --out "$O" 2>&1)
    RC=$?
    if [ "$RC" -ne 0 ] && [ ! -e "$O" ] && ! printf '%s' "$OUT" | grep -q "Traceback"; then
        ok "TN-002 closure snapshot rechazado ($label, rc=$RC)"
    else
        bad "TN-002 closure snapshot ($label, rc=$RC, out_existe=$([ -e "$O" ] && echo si || echo no)) [$OUT]"
    fi
done
GOODSTORE="$WORK/store-demo"
mkdir -p "$GOODSTORE/nix-support" "$GOODSTORE/bin"
printf 'pkg=demo\nversion=1.0\narch=aarch64\n' > "$GOODSTORE/nix-support/termux-meta"
printf '{"version": 3, "elements": {"demo": {"active": true, "storePaths": ["%s"]}}}' "$GOODSTORE" > "$WORK/good-manifest.json"
OUT=$(python3 "$CLOSURE" snapshot --manifest "$WORK/good-manifest.json" --out "$WORK/good-out.txt" 2>&1)
RC=$?
if [ "$RC" -eq 0 ] && grep -q "$GOODSTORE" "$WORK/good-out.txt"; then
    ok "TN-002 closure snapshot válido"
else
    bad "TN-002 closure snapshot válido rc=$RC [$OUT]"
fi

echo "== TN-002: termux-nix-env spec/tx corruptos"
ENVP="$WORK/prefix-env"
mkdir -p "$ENVP/nix/var/lib/termux-nix/envs/dev" "$WORK/home"
printf '{truncado' > "$WORK/bad-spec.json"
OUT=$(PREFIX="$ENVP" NIX_ROOT="$ENVP/nix" python3 "$ROOT/termux-nix-env.py" plan --profile dev --spec "$WORK/bad-spec.json" 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "termux-nix env:" && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-002 env spec JSON inválido (rc=$RC)"
else
    bad "TN-002 env spec JSON inválido rc=$RC [$OUT]"
fi
printf '{"schema": 1, "flake": "tarball+https://example.invalid/x.tar.gz", "packages": ["pkgA"]}' > "$WORK/good-spec.json"
TX="$ENVP/nix/var/lib/termux-nix/envs/dev/tx.json"
printf '{truncado' > "$TX"
OUT=$(PREFIX="$ENVP" NIX_ROOT="$ENVP/nix" python3 "$ROOT/termux-nix-env.py" apply --profile dev --spec "$WORK/good-spec.json" --yes 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "transacción pendiente" \
        && [ "$(cat "$TX")" = "{truncado" ] && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-002 env tx corrupto conservado y error controlado (rc=$RC)"
else
    bad "TN-002 env tx corrupto rc=$RC contenido=[$(cat "$TX" 2>/dev/null)] [$OUT]"
fi
rm -f "$TX"
printf '{corrupto' > "$ENVP/nix/var/lib/termux-nix/envs/dev/spec.json"
OUT=$(PREFIX="$ENVP" NIX_ROOT="$ENVP/nix" python3 "$ROOT/termux-nix-env.py" show --profile dev 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "JSON inválido" \
        && ! printf '%s' "$OUT" | grep -q "sin spec"; then
    ok "TN-002 env show detecta spec guardada corrupta (rc=$RC)"
else
    bad "TN-002 env show spec corrupta rc=$RC [$OUT]"
fi

echo "== TN-002: bootstrap freshness con metadata instalada corrupta"
BOOTLIB="$WORK/bootstrap-lib.sh"
python3 - "$ROOT/termux-nix-bootstrap" "$BOOTLIB" <<'PYBOOT'
import sys
text = open(sys.argv[1], encoding="utf-8").read()
cut = text.index("\nwhile [ $# -gt 0 ]; do")
open(sys.argv[2], "w", encoding="utf-8").write(text[:cut] + "\n")
PYBOOT
printf '{"schema_version": 1, "sha256": "%064d", "release_version": "v2.0.0", "created_at": "2026-02-01T00:00:00Z"}' 0 > "$WORK/fresh-cand.json"
FRESH="$WORK/prefix-fresh"
mkdir -p "$FRESH/nix/var/lib/termux-nix"
printf '{truncado' > "$FRESH/nix/var/lib/termux-nix/bootstrap-artifact.json"
OUT=$(PREFIX="$FRESH" bash -c '. "$1"; freshness_classify "$2" "$3"' _ "$BOOTLIB" "$WORK/fresh-cand.json" "$FRESH/nix/var/lib/termux-nix/bootstrap-artifact.json" 2>"$WORK/fresh.err")
RC=$?
ERR=$(cat "$WORK/fresh.err")
if [ "$RC" -eq 0 ] && [ "$OUT" = "corrupt" ] && printf '%s' "$ERR" | grep -q "JSON inválido"; then
    ok "TN-002 freshness_classify corrupto -> corrupt"
else
    bad "TN-002 freshness_classify rc=$RC out=[$OUT] err=[$ERR]"
fi
OUT=$(PREFIX="$FRESH" ALLOW_DOWNGRADE=1 bash -c '. "$1"; enforce_freshness "$2" test' _ "$BOOTLIB" "$WORK/fresh-cand.json" 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "política de frescura" \
        && printf '%s' "$OUT" | grep -q "ilegibles"; then
    ok "TN-002 enforce_freshness rechaza corrupto incluso con ALLOW_DOWNGRADE (rc=$RC)"
else
    bad "TN-002 enforce_freshness rc=$RC [$OUT]"
fi

echo "== TN-004: recorrido ilegible en closure"
GEN="$WORK/tn4gen"
mkdir -p "$GEN/bin" "$GEN/secret"
printf 'x' > "$GEN/bin/tool"
printf 'x' > "$GEN/secret/x"
chmod 0 "$GEN/secret"
printf '%s\n' "$GEN" > "$WORK/candidates.txt"
: > "$WORK/prev.tsv"
OUT=$(python3 "$CLOSURE" verify --prefix "$WORK/p" --store "$WORK/store" \
    --catalog "$WORK/no-catalog.tsv" --prev "$WORK/prev.tsv" \
    --candidates-file "$WORK/candidates.txt" 2>&1)
RC=$?
chmod 755 "$GEN/secret"
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "no se pudo recorrer" \
        && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-004 closure verify falla con generación ilegible (rc=$RC)"
else
    bad "TN-004 closure verify generación ilegible rc=$RC [$OUT]"
fi

echo "== TN-004: closure cache desactivada si catálogo ilegible"
STORE="$WORK/cache-store"
PKG="$STORE/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-demo-1.0-aarch64"
mkdir -p "$PKG/nix-support" "$PKG/bin"
printf 'pkg=demo\nversion=1.0\narch=aarch64\n' > "$PKG/nix-support/termux-meta"
printf 'x' > "$PKG/bin/demo"
printf 'demo\t1.0\t%s\t1\n' "$PKG" > "$WORK/cur.snap"
: > "$WORK/prev.snap"
printf 'x' > "$WORK/catalog.tsv"
chmod 0 "$WORK/catalog.tsv"
cat > "$WORK/nix-store-fake" <<'PYNS'
#!/bin/sh
for a in "$@"; do
    case "$a" in
        /*) printf '%s\n' "$a" ;;
    esac
done
exit 0
PYNS
chmod 755 "$WORK/nix-store-fake"
OUT=$(python3 "$CLOSURE" closure --prev-snapshot "$WORK/prev.snap" \
    --cur-snapshot "$WORK/cur.snap" --out "$WORK/closure.txt" \
    --cache-dir "$WORK/closure-cache" --nix-store "$WORK/nix-store-fake" \
    --store "$STORE" --catalog "$WORK/catalog.tsv" \
    --stats-file "$WORK/stats.json" 2>&1)
RC=$?
chmod 644 "$WORK/catalog.tsv"
if [ "$RC" -eq 0 ] && grep -q '"mode": "full"' "$WORK/stats.json" \
        && [ -z "$(ls "$WORK/closure-cache"/closure-*.json 2>/dev/null)" ] \
        && grep -q "$PKG" "$WORK/closure.txt"; then
    ok "TN-004 closure no usa ni escribe caché con catálogo ilegible"
else
    bad "TN-004 closure cache catálogo ilegible rc=$RC stats=[$(cat "$WORK/stats.json" 2>/dev/null)] out=[$OUT]"
fi

echo "== TN-004: maint-compat y reconcile con manifest corrupto"
MP="$WORK/prefix-maint"
mkdir -p "$MP/nix/var/nix/profiles" "$MP/nix/store/gen" "$WORK/mstore/pkg/nix-support"
printf 'pkg=pkg\nversion=1.0\narch=aarch64\n' > "$WORK/mstore/pkg/nix-support/termux-meta"
printf '{truncado' > "$MP/nix/store/gen/manifest.json"
ln -s "$MP/nix/store/gen" "$MP/nix/var/nix/profiles/default"
OUT=$(PREFIX="$MP" TERMUX_NIX_STATE_DIR="$WORK/mstate" TERMUX_NIX_STORE="$WORK/mstore" \
    TERMUX_NIX_PROFILE="$MP/nix/var/nix/profiles/default" \
    python3 "$ROOT/termux-nix-maint-compat.py" dpkg -L noexiste 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "termux-nix maint error:" \
        && printf '%s' "$OUT" | grep -q "manifest.json" \
        && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-004 maint-compat manifest corrupto falla controlado (rc=$RC)"
else
    bad "TN-004 maint-compat rc=$RC [$OUT]"
fi

RP="$WORK/prefix-reconcile"
mkdir -p "$RP/nix/etc" "$RP/nix/store/gen" "$WORK/home"
printf '{truncado' > "$RP/nix/store/gen/manifest.json"
ln -s "$RP/nix/store/gen" "$RP/nix/var/nix/profiles/default" 2>/dev/null || { mkdir -p "$RP/nix/var/nix/profiles"; ln -s "$RP/nix/store/gen" "$RP/nix/var/nix/profiles/default"; }
OUT=$(PREFIX="$RP" HOME="$WORK/home" TERMUX_NIX_PROFILE="$RP/nix/var/nix/profiles/default" \
    TERMUX_NIX_ARCH=aarch64 python3 "$ROOT/termux-nix-reconcile.py" --json --no-scan-home 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "manifest-invalido" \
        && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-004 reconcile manifest corrupto se reporta como error (rc=$RC)"
else
    bad "TN-004 reconcile rc=$RC [$OUT]"
fi

echo "== TN-004: termux-link journal malformado"
printf '{truncado\n' > "$WORK/bad.journal"
OUT=$(python3 "$ROOT/termux-link.py" rollback --journal "$WORK/bad.journal" 2>&1)
RC=$?
if [ "$RC" -ne 0 ] && printf '%s' "$OUT" | grep -q "JSON inválido" \
        && [ "$(cat "$WORK/bad.journal")" = "{truncado" ] \
        && ! printf '%s' "$OUT" | grep -q "Traceback"; then
    ok "TN-004 termux-link journal malformado conservado (rc=$RC)"
else
    bad "TN-004 termux-link rc=$RC [$OUT]"
fi

echo "== comprobación de no mutación del prefijo/perfil real"
REAL_PROFILE_TARGET_AFTER=$(readlink "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_PROFILE_STAT_AFTER=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
REAL_MARKER_AFTER=$(stat -c '%d:%i:%s:%y' "$REAL_PREFIX/nix/bin/termux-nix" 2>/dev/null || true)
if [ "$REAL_PROFILE_TARGET_BEFORE" = "$REAL_PROFILE_TARGET_AFTER" ] \
        && [ "$REAL_PROFILE_STAT_BEFORE" = "$REAL_PROFILE_STAT_AFTER" ] \
        && [ "$REAL_MARKER_BEFORE" = "$REAL_MARKER_AFTER" ]; then
    ok "prefijo/perfil real sin cambios (profile=${REAL_PROFILE_TARGET_AFTER:-none})"
else
    bad "prefijo/perfil real cambió: antes=[$REAL_PROFILE_TARGET_BEFORE|$REAL_PROFILE_STAT_BEFORE|$REAL_MARKER_BEFORE] despues=[$REAL_PROFILE_TARGET_AFTER|$REAL_PROFILE_STAT_AFTER|$REAL_MARKER_AFTER]"
fi

echo "RESULTADO: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
