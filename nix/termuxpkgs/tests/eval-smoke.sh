#!/usr/bin/env bash
# Smoke de evaluación de termuxpkgs con Nix 2.36 real, SIN construir nada.
#
# Uso:
#   eval-smoke.sh [FLAKE_DIR] [SYSTEM]
# También acepta FLAKE_DIR, SYSTEM y NIX_BIN por entorno.
#
# Requiere un flake del catálogo en FLAKE_DIR (flake.nix + catalog.json) y
# evalúa la biblioteca:
#   - importa y expone la API;
#   - mkDerivation produce un .drvPath real (string ".../<hash>-....drv");
#   - mkShell evalúa como derivación;
#   - callPackage y overlays funcionan;
#   - fetchurl sin hash falla limpio (sin red).
#
# No ejecuta `nix build` ni descarga fuentes. En CI lo llama ci/flake-eval.sh.
set -euo pipefail

flake_dir="${1:-${FLAKE_DIR:-}}"
if [ -z "$flake_dir" ]; then
    echo "uso: eval-smoke.sh FLAKE_DIR [SYSTEM]" >&2
    exit 2
fi
flake_dir="$(cd "$flake_dir" && pwd)"
[ -f "$flake_dir/flake.nix" ] || {
    echo "termuxpkgs eval-smoke: falta $flake_dir/flake.nix" >&2
    exit 1
}

nix_bin="${NIX_BIN:-nix}"
if ! command -v "$nix_bin" >/dev/null 2>&1; then
    echo "termuxpkgs eval-smoke: no se encontró '$nix_bin' (NIX_BIN)" >&2
    exit 1
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$flake_dir/termuxpkgs/default.nix" ]; then
    lib_dir="$flake_dir/termuxpkgs"
else
    # Fallback: repositorio (el flake generado aún no lleva el bundle).
    lib_dir="$(cd "$script_dir/.." && pwd)"
fi
[ -f "$lib_dir/default.nix" ] || {
    echo "termuxpkgs eval-smoke: falta $lib_dir/default.nix" >&2
    exit 1
}

if [ -n "${2:-}" ]; then
    system="$2"
elif [ -n "${SYSTEM:-}" ]; then
    system="$SYSTEM"
elif [ -f "$flake_dir/catalog.json" ]; then
    system="$(python3 - "$flake_dir/catalog.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["system"])
PY
)"
else
    system="x86_64-android"
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fails=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }

common="$tmp/common.nix"
cat > "$common" <<NIX
let
  termux = (import (builtins.toPath "$flake_dir/flake.nix")).outputs { self = termux; };
  pkgs = termux.packages."$system";
  # Herramientas que exige stdenv; si el catálogo publicado aún no expone
  # alguna (paquete pendiente de sincronizar con el índice APT), el smoke de
  # SOLO EVALUACIÓN las sustituye por salidas simuladas para poder evaluar
  # .drvPath sin construir. En un build real no se pasan overrides y la
  # biblioteca falla con mensaje claro si falta toolchain.
  required = [
    "bash" "coreutils" "findutils" "gawk" "grep" "sed" "tar" "gzip"
    "bzip2" "xz-utils" "patch" "make" "binutils" "clang" "pkg-config"
    "patchelf" "git"
  ];
  missing = builtins.filter (n: !(builtins.hasAttr n pkgs)) required;
  mock = n: { outPath = "/nix/store/00000000000000000000000000000000-termux-\${n}"; };
  overrides = builtins.listToAttrs
    (map (n: { name = n; value = mock n; }) missing);
  tp = import (builtins.toPath "$lib_dir/default.nix") {
    inherit pkgs overrides;
    system = "$system";
  };
in {
  inherit termux pkgs tp missing;
}
NIX

smoke="$tmp/smoke.nix"
cat > "$smoke" <<NIX
let
  c = import (builtins.toPath "$common");
  drv = c.tp.mkDerivation {
    pname = "termuxpkgs-smoke";
    version = "1.0";
    dontUnpack = true;
    dontConfigure = true;
    dontBuild = true;
    dontFixup = true;
    phases = [ "installPhase" ];
    installPhase = ''
      mkdir -p "\$out/bin"
      echo ok > "\$out/bin/smoke"
    '';
    meta = {
      description = "smoke";
      mainProgram = "smoke";
    };
  };
  shell = c.tp.mkShell {
    name = "termuxpkgs-smoke-shell";
    packages = [ drv ];
    shellHook = ''
      echo smoke-shell
    '';
  };
  called = c.tp.callPackage ({ a, b ? 2 }: { sum = a + b; }) { a = 1; };
  overlay = final: prev: { foo = prev.bar + 1; extra = final.foo * 2; };
  merged = c.tp.overlays.applyOverlays { foo = 1; bar = 2; } [ overlay ];
in {
  api = builtins.attrNames c.tp;
  libKeys = builtins.attrNames c.tp.lib;
  drvPath = drv.drvPath;
  drvName = drv.name;
  shellPath = shell.drvPath;
  shellHook = shell.passthru.shellHook;
  callSum = called.sum;
  overlay = merged;
  splitVersion = c.tp.lib.splitVersion "1.2.3-1";
  fetchurlIsFunction = builtins.isFunction c.tp.fetchurl;
  stdenvSetup = toString c.tp.stdenv.setup;
}
NIX

if "$nix_bin" eval --impure --json --expr "$(cat "$smoke")" \
        > "$tmp/smoke.json" 2> "$tmp/smoke.err"; then
    if python3 - "$tmp/smoke.json" <<'PY'
import json
import re
import sys

data = json.load(open(sys.argv[1]))
need_api = {
    "lib", "stdenv", "mkDerivation", "mkShell", "fetchurl", "fetchzip",
    "fetchTarball", "callPackage", "callPackages", "overlays", "templates",
    "termuxpkgs",
}
missing = need_api - set(data["api"])
if missing:
    raise SystemExit(f"faltan exports en termuxpkgs: {sorted(missing)}")

need_lib = {"callPackage", "writeText", "mapAttrs", "optionalAttrs",
            "splitVersion", "getExe", "escapeShellArg", "makeOverridable"}
missing_lib = need_lib - set(data["libKeys"])
if missing_lib:
    raise SystemExit(f"faltan utilidades en lib: {sorted(missing_lib)}")

for label in ("drvPath", "shellPath"):
    value = data[label]
    if not isinstance(value, str) or not value.endswith(".drv"):
        raise SystemExit(f"{label} no es un .drv: {value!r}")
    if not re.search(r"/[0-9a-z]{32}-[^/]+\.drv$", value):
        raise SystemExit(f"{label} no parece store path de derivación: {value!r}")

if data["shellHook"].strip() != "echo smoke-shell":
    raise SystemExit(f"shellHook inesperado: {data['shellHook']!r}")
if data["callSum"] != 3:
    raise SystemExit(f"callPackage devolvió {data['callSum']!r}, esperado 3")
if data["overlay"] != {"foo": 3, "bar": 2, "extra": 6}:
    raise SystemExit(f"overlays devolvió {data['overlay']!r}")
if data["splitVersion"] != ["1", "2", "3", "1"]:
    raise SystemExit(f"splitVersion devolvió {data['splitVersion']!r}")
if not data["fetchurlIsFunction"]:
    raise SystemExit("fetchurl no es función")
if not data["stdenvSetup"].endswith("setup.sh"):
    raise SystemExit(f"stdenv.setup inesperado: {data['stdenvSetup']!r}")
PY
    then
        pass "nix eval: import, mkDerivation .drvPath, mkShell, callPackage, overlays"
    else
        fail "aserciones del smoke de evaluación"
    fi
else
    fail "nix eval del smoke de termuxpkgs"
    sed -n '1,60p' "$tmp/smoke.err" >&2
fi

# fetchurl sin hash debe fallar clean: throw de la biblioteca, sin red.
fetch_expr="let c = import (builtins.toPath \"$common\"); in c.tp.fetchurl { url = \"https://example.invalid/termuxpkgs-smoke.tar.gz\"; }"
if "$nix_bin" eval --impure --expr "$fetch_expr" \
        > "$tmp/fetch.out" 2> "$tmp/fetch.err"; then
    fail "fetchurl sin hash no falló"
else
    if grep -q "termuxpkgs.fetchurl" "$tmp/fetch.err" \
            && grep -q "falta el hash" "$tmp/fetch.err"; then
        pass "fetchurl sin hash falla limpio con mensaje de la biblioteca"
    else
        fail "fetchurl sin hash falló con un mensaje inesperado"
        sed -n '1,20p' "$tmp/fetch.err" >&2
    fi
fi

echo "RESULTADO termuxpkgs eval-smoke: FAILS=$fails"
[ "$fails" -eq 0 ]
