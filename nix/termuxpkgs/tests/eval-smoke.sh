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
#   - fetchurl sin hash falla limpio (sin red);
#   - las fachadas exponen contexto de derivación en outPath (appendContext) y
#     meta/name no llevan contexto; un mkDerivation con buildInputs=[pkg]
#     declara el drvPath de la fachada en inputs.drvs (nix derivation show);
#   - hello se reconstruye desde la cache firmada con el mismo outPath y sin
#     materializar su .deb (si hello está en el catálogo).
#
# No construye derivaciones nuevas ni descarga fuentes; solo materializa .drv
# de evaluación y puede sustituir hello desde la cache. En CI lo llama
# ci/flake-eval.sh.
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
  probeName = if builtins.hasAttr "hello" pkgs then "hello"
    else builtins.head (builtins.attrNames pkgs);
  probePkg = pkgs.\${probeName};
in {
  inherit termux pkgs tp missing probeName probePkg;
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
  depDrv = c.tp.mkDerivation {
    pname = "termuxpkgs-dep-smoke";
    version = "1.0";
    dontUnpack = true;
    dontPatch = true;
    dontConfigure = true;
    dontBuild = true;
    dontFixup = true;
    phases = [ "installPhase" ];
    buildInputs = [ c.probePkg ];
    installPhase = ''
      mkdir -p "\$out"
      echo ok > "\$out/ok"
    '';
  };
  noCtx = v: if builtins.isString v then !(builtins.hasContext v) else true;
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
  probeName = c.probeName;
  probeOutPath = c.probePkg.outPath;
  probeDrvPath = c.probePkg.drvPath;
  probeContext = builtins.getContext c.probePkg.outPath;
  probeMetaNoContext = {
    name = noCtx c.probePkg.name;
    pname = noCtx c.probePkg.pname;
    version = noCtx c.probePkg.version;
    description = noCtx c.probePkg.meta.description;
    homepage = noCtx (c.probePkg.meta.homepage or "");
    mainProgram = noCtx (c.probePkg.meta.mainProgram or "");
    autonomy = noCtx (c.probePkg.meta.autonomy or "");
  };
  depDrvPath = depDrv.drvPath;
}
NIX

if "$nix_bin" eval --impure --json --expr "$(cat "$smoke")" \
        > "$tmp/smoke.json" 2> "$tmp/smoke.err"; then
    if python3 - "$tmp/smoke.json" "$flake_dir/catalog.json" <<'PY'
import json
import re
import sys

data = json.load(open(sys.argv[1]))
catalog = json.load(open(sys.argv[2]))
need_api = {
    "lib", "stdenv", "mkDerivation", "mkShell", "fetchurl", "fetchzip",
    "fetchTarball", "callPackage", "callPackages", "overlays", "templates",
    "termuxpkgs", "toolchain",
}
missing = need_api - set(data["api"])
if missing:
    raise SystemExit(f"faltan exports en termuxpkgs: {sorted(missing)}")

need_lib = {"callPackage", "writeText", "mapAttrs", "optionalAttrs",
            "splitVersion", "getExe", "escapeShellArg", "makeOverridable"}
missing_lib = need_lib - set(data["libKeys"])
if missing_lib:
    raise SystemExit(f"faltan utilidades en lib: {sorted(missing_lib)}")

for label in ("drvPath", "shellPath", "depDrvPath"):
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

# Contexto de derivación de las fachadas: outPath publicado sin cambios y
# contexto { "<drvPath de la fachada>" = { outputs = [ "out" ]; }; }.
probe = data["probeName"]
entry = (catalog.get("packages") or {}).get(probe)
if not isinstance(entry, dict):
    raise SystemExit(f"probe {probe!r} ausente en catalog.json")
if data["probeOutPath"] != entry.get("outPath"):
    raise SystemExit(
        f"outPath de {probe} cambió: {data['probeOutPath']!r} != {entry.get('outPath')!r}")
if data["probeDrvPath"] != entry.get("drvPath"):
    raise SystemExit(
        f"drvPath de fachada {probe} no coincide: {data['probeDrvPath']!r} != {entry.get('drvPath')!r}")
ctx = data["probeContext"]
if not isinstance(ctx, dict) or set(ctx) != {data["probeDrvPath"]}:
    raise SystemExit(f"contexto inesperado de outPath: {ctx!r}")
if ctx[data["probeDrvPath"]].get("outputs") != ["out"]:
    raise SystemExit(f"contexto sin outputs=[out]: {ctx!r}")

# meta/name/description/mainProgram no deben arrastrar contexto.
for key, value in data["probeMetaNoContext"].items():
    if value is not True:
        raise SystemExit(f"campo {key} de la fachada lleva contexto no deseado")
PY
    then
        pass "nix eval: import, mkDerivation .drvPath, mkShell, callPackage, overlays, contexto de fachadas"
    else
        fail "aserciones del smoke de evaluación"
    fi
else
    fail "nix eval del smoke de termuxpkgs"
    sed -n '1,60p' "$tmp/smoke.err" >&2
fi

# El .drv de un mkDerivation con buildInputs = [ probePkg ] debe declarar el
# .drv de la fachada en inputs.drvs (sin construir la derivación nueva).
if [ -s "$tmp/smoke.json" ]; then
    dep_drv=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["depDrvPath"])' "$tmp/smoke.json" 2>/dev/null || true)
    probe_drv=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["probeDrvPath"])' "$tmp/smoke.json" 2>/dev/null || true)
    if [ -n "$dep_drv" ] && [ -n "$probe_drv" ]; then
        if "$nix_bin" derivation show "$probe_drv" > "$tmp/probe-deriv.json" 2> "$tmp/probe-deriv.err"; then
            pass "nix derivation show de la fachada (checkInvariants/parse del .drv)"
        else
            fail "nix derivation show de la fachada $probe_drv"
            sed -n '1,40p' "$tmp/probe-deriv.err" >&2
        fi
        if "$nix_bin" derivation show "$dep_drv" > "$tmp/dep-deriv.json" 2> "$tmp/dep-deriv.err"; then
            if python3 - "$tmp/dep-deriv.json" "$dep_drv" "$probe_drv" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
dep_drv, probe_drv = sys.argv[2], sys.argv[3]
root = data.get("derivations", data) if isinstance(data, dict) else data
node = root.get(dep_drv) if isinstance(root, dict) else None
if node is None and isinstance(root, dict) and len(root) == 1:
    node = next(iter(root.values()))
if not isinstance(node, dict):
    raise SystemExit(f"derivación ausente en nix derivation show: {list(root)}")
inputs = node.get("inputs") or {}
drvs = inputs.get("drvs")
if drvs is None:
    drvs = node.get("inputDrvs") or {}
# Nix 2.36 serializa las claves de inputs.drvs como nombre de store path
# (sin store dir); acepta también la ruta completa por compatibilidad.
probe_key = probe_drv.rsplit("/", 1)[-1]
entry = drvs.get(probe_drv)
if entry is None:
    entry = drvs.get(probe_key)
if entry is None and isinstance(drvs, list):
    if probe_drv in drvs or probe_key in drvs:
        entry = {}
if entry is None:
    matched = [k for k in drvs
               if isinstance(k, str) and k.rsplit("/", 1)[-1] == probe_key]
    if matched:
        entry = drvs[matched[0]]
if entry is None:
    raise SystemExit(
        f"falta {probe_key} ({probe_drv}) en inputs.drvs: {list(drvs)}")
outs = entry.get("outputs") if isinstance(entry, dict) else None
if isinstance(outs, list) and "out" not in outs:
    raise SystemExit(f"inputDrv {probe_key} sin output 'out': {outs}")
PY
            then
                pass "mkDerivation con buildInputs propaga el drvPath de la fachada a inputDrvs"
            else
                fail "inputDrvs del mkDerivation con buildInputs no contiene la fachada"
            fi
        else
            fail "nix derivation show del mkDerivation con buildInputs"
            sed -n '1,40p' "$tmp/dep-deriv.err" >&2
        fi
    fi
fi

# nix build termux#hello debe reutilizar el outPath firmado sin descargar .deb
# (en flake-eval hello ya está construido; aquí solo se comprueba la reutilización).
hello_out=$(python3 - "$flake_dir/catalog.json" <<'PY'
import json, sys
pkgs = json.load(open(sys.argv[1])).get("packages") or {}
hello = pkgs.get("hello")
print(hello.get("outPath", "") if isinstance(hello, dict) else "")
PY
)
if [ -n "$hello_out" ]; then
    if "$nix_bin" build --no-link --print-out-paths \
            "path:$flake_dir#packages.$system.hello" > "$tmp/hello.out" 2> "$tmp/hello.err"; then
        built=$(head -n 1 "$tmp/hello.out")
        if [ "$built" = "$hello_out" ]; then
            pass "nix build hello reutiliza el outPath publicado"
        else
            fail "nix build hello devolvió '$built' (esperado $hello_out)"
        fi
        store_dir=$(dirname "$hello_out")
        # Cualquier .deb (el inputSrc de la derivación fachada es
        # <hash>-termux-hello-...deb) en el store indica que se descargó el
        # paquete en vez de sustituir el outPath firmado. Se comprueba todo el
        # store lógico, no solo un nombre concreto.
        if find "$store_dir" -maxdepth 1 \( -name '*.deb' -o -name '*-termux-*.deb' \) -print -quit 2>/dev/null | grep -q .; then
            fail "build de hello descargó un .deb en el store"
        else
            pass "build de hello sin ningún .deb en el store"
        fi
    else
        fail "nix build hello desde la cache firmada"
        sed -n '1,40p' "$tmp/hello.err" >&2
    fi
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
