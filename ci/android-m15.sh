#!/data/data/com.termux/files/usr/bin/bash
# M15: validación en Android de una derivación nativa de termuxpkgs.
#
# Instala el bootstrap normal si hace falta (android-full.sh --install-only),
# actualiza el snapshot/flake (pkg update), obtiene del catálogo el bash y
# coreutils usados como builder (rutas del flake) y construye con
# `mkDerivation` una derivación nativa real; comprueba la salida y `mkShell`/
# `nix develop`.
#
# Se ejecuta como uid de Termux (run-as) con HOME/PREFIX de Termux.
# Variables: RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/
# BOOTSTRAP_SHA256 (se pasan a android-full.sh si hay que instalar).
# Salida: PASS/FAIL/SKIP, "RESULTADO: FAILS=N"; exit=FAILS.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${M15_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        [ -f "$HOME/android-full.sh" ] || {
            echo "FAIL: falta $HOME/android-full.sh para instalar el bootstrap"
            echo "RESULTADO: FAILS=1"
            exit 1
        }
        if ! "$PREFIX/bin/bash" "$HOME/android-full.sh" --install-only; then
            echo "FAIL: instalación normal del bootstrap falló"
            echo "RESULTADO: FAILS=1"
            exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" M15_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

echo "== M15 termuxpkgs en Android: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"
[ -x "$PREFIX/bin/nix" ] || [ -L "$PREFIX/bin/nix" ] || [ -n "$(command -v nix || true)" ] || {
    bad "nix no disponible en el prefijo"; finish
}

if timeout 600 pkg update > "$HOME/android-m15-update.log" 2>&1; then
    ok "pkg update (snapshot/flake vigente)"
else
    bad "pkg update"; tail -n 10 "$HOME/android-m15-update.log"; finish
fi

flake=""
for cand in "$PREFIX/nix/etc/current/termux-flake" \
            "$PREFIX/nix/etc/termux-flake"; do
    if [ -f "$cand/flake.nix" ]; then flake=$cand; break; fi
done
if [ -z "$flake" ]; then
    bad "no se encontró el flake local del catálogo"; finish
fi
ok "flake local: $flake"

# Herramientas del catálogo: se materializan desde la cache firmada. El
# builder y coreutils bastan para la derivación de humo (las rutas del
# derivación son las outPath reales del flake, no fachadas inventadas).
tools_log="$HOME/android-m15-tools.log"
if timeout 900 nix build --no-link --print-out-paths \
        termux#bash termux#coreutils > "$tools_log" 2>&1; then
    n_tools=$(grep -c '^/data/data/com.termux/files/usr/nix/store/' "$tools_log" || true)
    [ "$n_tools" -ge 2 ] && ok "nix build termux#bash termux#coreutils ($n_tools salidas)" \
        || bad "salidas inesperadas de termux#bash/coreutils: $(cat "$tools_log")"
else
    bad "nix build termux#bash termux#coreutils"
    tail -n 20 "$tools_log"
    finish
fi

proj="$HOME/android-m15-flake"
sys="$(uname -m)-android"
rm -rf "$proj"
mkdir -p "$proj"
python3 - "$proj/flake.nix" "$flake" "$sys" <<'PY'
import sys
out, flake, system = sys.argv[1:4]
text = '''{
  description = "Termux-Nix M15 native smoke (termuxpkgs)";

  inputs.termux.url = "path:__FLAKE__";

  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import "${termux}/termuxpkgs/default.nix" {
        inherit pkgs system;
      };

      native = tp.mkDerivation {
        pname = "termuxpkgs-native-smoke";
        version = "1.0";
        dontUnpack = true;
        dontConfigure = true;
        dontBuild = true;
        dontFixup = true;
        phases = [ "installPhase" ];
        installPhase = ''
          mkdir -p "$out/bin"
          printf '#!/data/data/com.termux/files/usr/bin/bash\\necho termuxpkgs-native-ok\\n' > "$out/bin/tp-smoke"
          chmod 0755 "$out/bin/tp-smoke"
        '';
        meta = {
          description = "Derivación nativa mínima construida con termuxpkgs";
          mainProgram = "tp-smoke";
        };
      };

      shell = tp.mkShell {
        name = "termux-native-shell";
        packages = [ pkgs.bash pkgs.coreutils ];
        shellHook = ''
          echo termux-mkShell-ok
        '';
      };
    in {
      packages.${system}.default = native;
      devShells.${system}.default = shell;
      checks.${system} = { native = native; };
    };
}
'''
text = text.replace("__FLAKE__", flake).replace("__SYSTEM__", system)
open(out, "w").write(text)
PY
if [ -f "$proj/flake.nix" ]; then ok "proyecto flake creado ($sys)"; else bad "no se creó $proj/flake.nix"; finish; fi

build_log="$HOME/android-m15-build.log"
out=$(timeout 1200 nix build --no-link --print-out-paths "path:$proj" 2> "$build_log") \
    || { bad "nix build path:$proj (mkDerivation nativa)"; tail -n 30 "$build_log"; out=""; }
if [ -n "$out" ] && [ -x "$out/bin/tp-smoke" ]; then
    if "$out/bin/tp-smoke" | grep -q 'termuxpkgs-native-ok'; then
        ok "nix build termuxpkgs/mkDerivation ejecuta ($out)"
    else
        bad "salida de tp-smoke inesperada"
    fi
else
    [ -n "$out" ] && bad "nix build no produjo $out/bin/tp-smoke"
fi

dfile="$HOME/android-m15-devshell.log"
if timeout 900 nix develop "path:$proj" --command bash -c \
        'command -v mkdir >/dev/null && printf "M15_SHELL_HOOK=%s\n" "$shellHook"' \
        > "$dfile" 2>&1 \
        && grep -q 'M15_SHELL_HOOK=echo termux-mkShell-ok' "$dfile"; then
    ok "nix develop (mkShell: bash/coreutils en PATH y shellHook)"
else
    bad "nix develop (mkShell)"
    tail -n 20 "$dfile"
fi

echo "== resumen M15: FAILS=$FAIL"
finish
