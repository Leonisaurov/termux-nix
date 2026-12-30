#!/usr/bin/env bash
# Gate funcional representativo y finito de Neovim (CI-010).
# No basta `nvim --version`: verifica runtime, Lua/LPeg, dependencias nativas,
# edición real y ejecución. Uso:
#   neovim-functional-gate.sh <nvim-bin> [runtime-dir]
# Devuelve 0 solo si TODAS las comprobaciones pasan; imprime evidencia JSON.
set -euo pipefail
NVIM=${1:?falta binario nvim}
RT=${2:-}
fail() { echo "neovim-functional-gate: FAIL: $*" >&2; exit 1; }
[ -x "$NVIM" ] || fail "nvim no ejecutable: $NVIM"
if [ -z "$RT" ]; then
  for d in "$(dirname "$NVIM")/../share/nvim/runtime" \
           "$(dirname "$NVIM")/../share/nvim"; do
    [ -d "$d" ] && { RT=$d; break; }
  done
fi
[ -n "$RT" ] && [ -d "$RT" ] || fail "runtime de Neovim ausente"
VERSION=$("$NVIM" --version | head -n 1)
case "$VERSION" in NVIM\ v*) ;; *) fail "versión inesperada: $VERSION" ;; esac
# Recursos runtime representativos.
for rel in lua/vim/_init_packages.lua syntax/syntax.vim \
           parser/lua.so parser/c.so; do
  [ -e "$RT/$rel" ] || fail "runtime ausente: $rel"
done
# Dependencias nativas del binario real (si es ELF).
BIN="$NVIM"
if [ -f "$(dirname "$NVIM")/../libexec/nvim/nvim" ]; then
  BIN="$(dirname "$NVIM")/../libexec/nvim/nvim"
fi
if command -v readelf >/dev/null 2>&1 && head -c4 "$BIN" 2>/dev/null \
    | grep -q $'\x7fELF'; then
  missing=0
  while IFS= read -r need; do
    [ -n "$need" ] || continue
    case "$need" in
      libc.so*|libm.so*|libdl.so*|liblog.so*|libandroid.so*) continue ;;
    esac
    if ! find "$(dirname "$NVIM")/.." -name "$need" -print -quit 2>/dev/null \
          | grep -q .; then
      echo "neovim-functional-gate: dependencia nativa no resuelta: $need" >&2
      missing=1
    fi
  done < <(readelf -d "$BIN" 2>/dev/null \
    | awk -F'[][]' '/NEEDED/ {print $2}')
  [ "$missing" -eq 0 ] || fail "dependencias nativas sin resolver"
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/nvim-gate.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
# Lua + LPeg + ejecución.
"$NVIM" --headless -u NONE -i NONE \
  -c 'lua assert(vim ~= nil and _VERSION:find("Lua") ~= nil); local ok=pcall(require,"lpeg"); print("lua_ok=" .. tostring(ok))' \
  +qall > "$TMP/lua.log" 2>&1 || fail "Lua headless falló"
grep -q 'lua_ok=true' "$TMP/lua.log" || fail "Lua/LPeg no disponible"
# Edición real y guardado.
printf 'initial-line\nsecond-line\n' > "$TMP/edit.txt"
"$NVIM" --headless -u NONE -i NONE \
  -c '%s/initial-line/edited-by-gate/' -c 'wq' "$TMP/edit.txt" \
  > "$TMP/edit.log" 2>&1 || fail "edición headless falló"
grep -qx 'edited-by-gate' "$TMP/edit.txt" || fail "edición no persistió"
# Ejecución de comando externo desde Neovim (shell/Lua).
"$NVIM" --headless -u NONE -i NONE \
  -c 'lua vim.fn.system({"printf","exec-ok"})' \
  -c 'lua io.stderr:write("cmd_ok=" .. tostring(vim.v.shell_error == 0) .. "\n")' \
  +qall > "$TMP/exec.log" 2>&1 || fail "ejecución en Neovim falló"
grep -q 'cmd_ok=true' "$TMP/exec.log" || fail "ejecución shell falló"
python3 - "$VERSION" "$RT" <<'PY'
import json, sys
print(json.dumps({
    "gate": "neovim-functional", "version": sys.argv[1],
    "runtime": sys.argv[2], "checks": [
        "version-format", "runtime-resources", "native-dependencies",
        "lua-lpeg", "edit-save", "execute-command"],
    "status": "passed", "scope": "finite-representative",
}, sort_keys=True))
PY
