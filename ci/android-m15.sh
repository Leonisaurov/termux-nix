#!/data/data/com.termux/files/usr/bin/bash
# M15: validación en Android de derivaciones nativas de termuxpkgs y build C
# real con el toolchain del catálogo.
#
# Instala el bootstrap normal si hace falta (android-full.sh --install-only),
# actualiza el snapshot/flake (pkg update), materializa del catálogo bash,
# coreutils y el cierre de runtime del toolchain (clang, binutils, make,
# pkg-config, patchelf + deps), y construye con `mkDerivation`:
#   - una derivación nativa trivial (`#native`);
#   - un proyecto C real con Makefile (`default`/`#c-smoke`) que imprime
#     `termuxpkgs-c-ok` y se ejecuta sin LD_LIBRARY_PATH extra;
#   - `mkShell`/`nix develop`.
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

# La biblioteca termuxpkgs que se valida debe ser la del commit bajo prueba,
# no la copia de un snapshot publicado anterior (que podría no tener los
# cambios). El workflow empuja nix/termuxpkgs del repo a esta ruta.
tp_src="$HOME/android-m15-termuxpkgs"
if [ ! -f "$tp_src/default.nix" ]; then
    bad "falta $tp_src/default.nix (copia de nix/termuxpkgs del repo); no se valida la del flake publicado"
    finish
fi
if ! grep -q 'LD_LIBRARY_PATH = ldLibraryPath;' "$tp_src/default.nix"; then
    bad "termuxpkgs del repo no contiene el export LD_LIBRARY_PATH esperado ($tp_src)"
    finish
fi
ok "termuxpkgs del repositorio: $tp_src"
rm -rf "$HOME/android-m15-flake"

# Herramientas del catálogo: se materializan desde la cache firmada. El
# builder y coreutils bastan para la derivación de humo (las rutas del
# derivación son las outPath reales del flake, no fachadas inventadas).
tools_log="$HOME/android-m15-tools.log"
if timeout 600 nix build --no-link --print-out-paths \
        termux#bash termux#coreutils > "$tools_log" 2>&1; then
    n_tools=$(grep -c '^/data/data/com.termux/files/usr/nix/store/' "$tools_log" || true)
    [ "$n_tools" -ge 2 ] && ok "nix build termux#bash termux#coreutils ($n_tools salidas)" \
        || bad "salidas inesperadas de termux#bash/coreutils: $(cat "$tools_log")"
else
    bad "nix build termux#bash termux#coreutils"
    tail -n 20 "$tools_log"
    finish
fi

# Cierre de runtime del toolchain. Los paquetes S1 conservan RUNPATH hacia
# $PREFIX/lib; en store-only hay que tener el cierre en el store (termuxpkgs
# exporta LD_LIBRARY_PATH con sus <outPath>/lib). Se calcula transitivamente
# desde `deps` de catalog.json (nombres de atributo del flake) y se cae a la
# lista medida del catálogo x86_64 si catalog.json no expone `deps`.
tool_names_file="$HOME/android-m15-toolchain-names.txt"
tool_log="$HOME/android-m15-toolchain.log"
tool_names_err="$HOME/android-m15-toolchain-names.err"
python3 - "$flake/catalog.json" > "$tool_names_file" 2> "$tool_names_err" <<'PY'
import json
import sys

catalog_path = sys.argv[1]
roots = ["clang", "binutils", "make", "pkg-config", "patchelf"]
fallback = [
    "clang", "binutils", "make", "pkg-config", "patchelf", "libc++",
    "libllvm", "lld", "llvm", "ndk-sysroot", "libcompiler-rt", "zlib",
    "zstd", "libffi", "ncurses", "ncurses-ui-libs", "libxml2",
    "libandroid-glob", "libiconv", "liblzma", "libandroid-support",
    "libandroid-posix-semaphore", "glib", "pcre2", "libcrypt",
    "openssl", "openssl3", "ca-certificates", "readline", "libsqlite",
    "libexpat", "libbz2", "gdbm", "python", "resolv-conf",
]
try:
    data = json.load(open(catalog_path))
    packages = data.get("packages") or {}
    if not isinstance(packages, dict) or not packages:
        raise ValueError("catalog.json sin paquetes")
    has_deps = any(isinstance(v, dict) and "deps" in v
                   for v in packages.values())
    if not has_deps:
        raise ValueError("catalog.json sin campo deps")
    missing_roots = [r for r in roots if r not in packages]
    if missing_roots:
        raise ValueError("raíces ausentes del catálogo: "
                         + ", ".join(missing_roots))
    seen = set()
    stack = [r for r in roots if r in packages]
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        for dep in packages.get(name, {}).get("deps", []) or []:
            if dep in packages and dep not in seen:
                stack.append(dep)
    if not seen:
        raise ValueError("cierre vacío desde las raíces")
    names = sorted(seen)
except Exception as exc:  # sin catalog.json/deps: fallback medido
    print(f"aviso: usando cierre de fallback ({exc})", file=sys.stderr)
    try:
        cat_pkgs = json.load(open(catalog_path)).get("packages") or {}
    except Exception:
        cat_pkgs = {}
    names = sorted(n for n in set(fallback) if n in cat_pkgs)
for name in names:
    print(name)
PY
if [ ! -s "$tool_names_file" ]; then
    bad "no se pudo calcular el cierre del toolchain"
    tail -n 10 "$tool_names_err" 2>/dev/null || true
    finish
fi
mapfile -t tool_names < "$tool_names_file"
tool_installables=()
for n in "${tool_names[@]}"; do tool_installables+=("termux#$n"); done

# Prefetch explícito con curl en una cache local file://: en el AVD la
# sustitución directa del cierre grande (clang/libllvm/lld, ~91 MiB) se ha
# quedado colgada sin progreso; curl desde el mismo dispositivo sí completa.
# Se descargan narinfo+NAR firmados de la cache publicada y Nix los importa
# localmente (file://) verificando firmas/hashes como cualquier cache.
cache_url=$(sed -n 's/^substituters *= *//p' \
    "$PREFIX/etc/nix/nix.conf" "$PREFIX/nix/etc/nix.conf" 2>/dev/null \
    | tr ' ' '\n' | grep -E '^https?://' | head -1 || true)
if [ -z "$cache_url" ]; then
    bad "no se encontró substituter en nix.conf para prefetch"
    finish
fi
local_cache="$HOME/android-m15-localcache"
rm -rf "$local_cache"
mkdir -p "$local_cache/nar"
prefetch_log="$HOME/android-m15-prefetch.log"
: > "$prefetch_log"
if ! curl -fsSL --retry 3 --connect-timeout 10 --max-time 60 \
        "$cache_url/nix-cache-info" -o "$local_cache/nix-cache-info" \
        >> "$prefetch_log" 2>&1; then
    bad "no se pudo descargar nix-cache-info de $cache_url"
    tail -n 10 "$prefetch_log"; finish
fi
if ! python3 - "$flake/catalog.json" "$tool_names_file" "$PREFIX/nix/store" \
        > "$HOME/android-m15-prefetch.tsv" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1]))
pkgs = data.get("packages") or {}
names = [l.strip() for l in open(sys.argv[2]) if l.strip()]
store = sys.argv[3]
for name in names:
    info = pkgs.get(name)
    if not isinstance(info, dict) or not info.get("outPath"):
        continue
    sp = info["outPath"]
    base = sp.rstrip("/").rsplit("/", 1)[-1]
    if not os.path.exists(os.path.join(store, base)):
        print(f"{name}\t{sp}")
PY
then
    bad "no se pudo calcular la lista de prefetch"
    finish
fi
mapfile -t prefetch_rows < "$HOME/android-m15-prefetch.tsv"
n_prefetched=0
for row in "${prefetch_rows[@]}"; do
    [ -n "$row" ] || continue
    sp=${row#*$'\t'}
    base=${sp##*/}
    h=${base%%-*}
    ni="$local_cache/$h.narinfo"
    if ! curl -fsSL --retry 3 --connect-timeout 10 --max-time 60 \
            "$cache_url/$h.narinfo" -o "$ni" >> "$prefetch_log" 2>&1; then
        bad "prefetch narinfo falló: $base"
        tail -n 10 "$prefetch_log"; finish
    fi
    url=$(sed -n 's/^URL: //p' "$ni" | head -1)
    nar=${url##*/}
    [ -n "$nar" ] || { bad "narinfo sin URL: $base"; finish; }
    if ! curl -fsSL --retry 3 --connect-timeout 10 --max-time 600 \
            "$url" -o "$local_cache/nar/$nar" >> "$prefetch_log" 2>&1; then
        bad "prefetch NAR falló: $base"
        tail -n 10 "$prefetch_log"; finish
    fi
    sed -i "s|^URL: .*|URL: nar/$nar|" "$ni"
    n_prefetched=$((n_prefetched + 1))
done
ok "prefetch local de cierre toolchain ($n_prefetched NARs; cache $cache_url)"
printf '== cierre toolchain (%s): %s\n' "${#tool_names[@]}" "${tool_names[*]}" > "$tool_log"
if timeout -k 15 600 nix build --no-link --print-out-paths \
        --option substituters "file://$local_cache" \
        --option connect-timeout 10 --option stalled-download-timeout 30 \
        --option filetransfer-retry-attempts 2 --option fallback false \
        "${tool_installables[@]}" >> "$tool_log" 2>&1; then
    n_tool_paths=$(grep -Ec '^/.*/nix/store/[0-9a-z]{32}-' "$tool_log" || true)
    if [ "$n_tool_paths" -ge "${#tool_names[@]}" ]; then
        ok "nix build cierre toolchain (${#tool_names[@]} paquetes, $n_tool_paths salidas)"
    else
        bad "salidas inesperadas del cierre toolchain ($n_tool_paths < ${#tool_names[@]}); ver $tool_log"
        finish
    fi
else
    bad "nix build termux#<cierre toolchain>"
    echo "--- ultimas lineas de $tool_log ---"
    tail -n 40 "$tool_log" || true
    echo "--- paquetes pedidos (${#tool_names[@]}): ${tool_names[*]}"
    ls "$PREFIX/nix/store" 2>/dev/null | wc -l || true
    finish
fi

# Clang de Termux asume su sysroot relativo al binario (DEFAULT_SYSROOT) y el
# resource dir en <clang>/lib/clang/<ver>. En store-only el sysroot apunta al
# store y libcompiler-rt (builtins) vive en otro store path. Se preparan en
# $HOME dos directorios fusionados (symlinks a store, sin escribir en el
# store): sysroot/usr/{include,lib} -> ndk-sysroot y resource/{include,lib} ->
# clang/libcompiler-rt. Se pasan con --sysroot y -resource-dir; el driver lleva
# -rpath=$sysroot/usr/lib por defecto, así que el build usa -fno-termux-rpath
# para que el binario final no dependa de esta ruta transitoria.
cenv="$HOME/android-m15-c-env.json"
cenv_err="$HOME/android-m15-c-env.err"
if python3 - "$flake/catalog.json" "$tool_log" "$HOME/android-m15-sysroot" \
        "$HOME/android-m15-resource" "$cenv" > "$cenv_err" 2>&1 <<'PY'
import json
import os
import shutil
import sys
from pathlib import Path

catalog_path, log_path, sysroot_s, resource_s, out_json = sys.argv[1:6]
data = json.load(open(catalog_path))
pkgs = data.get("packages") or {}

materialized = []
for line in open(log_path):
    line = line.strip()
    if line.startswith("/") and "/nix/store/" in line:
        materialized.append(line)


def out_of(attr):
    info = pkgs.get(attr)
    if not info or not info.get("outPath"):
        raise SystemExit(f"falta {attr} con outPath en catalog.json")
    return Path(info["outPath"])


ndk = out_of("ndk-sysroot")
clang = out_of("clang")
crt = out_of("libcompiler-rt")
lld = out_of("lld")
if not ndk.is_dir():
    raise SystemExit(f"ndk-sysroot no materializado en el store: {ndk}")
inc = ndk / "include"
lib = ndk / "lib"
if not (inc / "stdio.h").is_file():
    raise SystemExit(f"ndk-sysroot sin include/stdio.h: {ndk}")
if not lib.is_dir():
    raise SystemExit(f"ndk-sysroot sin lib/: {ndk}")
if not (clang / "bin" / "clang").exists():
    found = list((clang / "bin").glob("clang*")) if (clang / "bin").is_dir() else []
    raise SystemExit(f"clang sin bin/clang en {clang}; encontrados: {found}")
if not (lld / "bin" / "ld.lld").exists():
    # lld puede exponer lbin/ld.lld; buscar como diagnóstico
    found = list(lld.glob("bin/*lld*"))
    raise SystemExit(f"lld sin bin/ld.lld en {lld}; encontrados: {found}")

sysroot = Path(sysroot_s)
if sysroot.exists():
    shutil.rmtree(sysroot)
usr = sysroot / "usr"
usr.mkdir(parents=True)
(usr / "include").symlink_to(inc)
(usr / "lib").symlink_to(lib)


def find_resource_include(root):
    base = root / "lib" / "clang"
    if base.is_dir():
        for cand in sorted(base.glob("*/include")):
            if (cand / "stddef.h").is_file():
                return cand
    return None


def find_compiler_rt_lib(root):
    base = root / "lib" / "clang"
    if base.is_dir():
        for cand in sorted(base.glob("*/lib")):
            linux = cand / "linux"
            if linux.is_dir() and any(linux.glob("libclang_rt.builtins-*.a")):
                return cand
    return None


inc_dir = find_resource_include(clang)
lib_dir = find_compiler_rt_lib(crt)
if inc_dir is None:
    for p in materialized:
        inc_dir = find_resource_include(Path(p))
        if inc_dir is not None:
            break
if lib_dir is None:
    for p in materialized:
        lib_dir = find_compiler_rt_lib(Path(p))
        if lib_dir is not None:
            break
if inc_dir is None:
    raise SystemExit(f"no se encontró lib/clang/*/include con stddef.h en {clang}")
if lib_dir is None:
    raise SystemExit(
        f"no se encontró lib/clang/*/lib/linux/libclang_rt.builtins-*.a en {crt}")

resource = Path(resource_s)
if resource.exists():
    shutil.rmtree(resource)
resource.mkdir(parents=True)
(resource / "include").symlink_to(inc_dir)
(resource / "lib").symlink_to(lib_dir)

json.dump({
    "sysroot": str(sysroot),
    "resource_dir": str(resource),
    "ndk_sysroot": str(ndk),
    "clang_resource_include": str(inc_dir),
    "compiler_rt_lib": str(lib_dir),
    "lld_bin": str(lld / "bin" / "ld.lld"),
}, open(out_json, "w"), indent=2, sort_keys=True)
print(f"sysroot={sysroot} resource={resource} ndk={ndk}")
PY
then
    ok "sysroot/resource C preparados ($(cat "$cenv_err"))"
else
    bad "no se pudo preparar sysroot/resource C (ver $cenv_err)"
    tail -n 10 "$cenv_err" 2>/dev/null || true
    finish
fi

proj="$HOME/android-m15-flake"
sys="$(uname -m)-android"
rm -rf "$proj"
mkdir -p "$proj/src"
cp -r "$tp_src" "$proj/tp"
rm -rf "$proj/tp/tests"

cat > "$proj/src/hello.c" <<'EOF'
#include <stdio.h>

int main(void) {
    puts("termuxpkgs-c-ok");
    return 0;
}
EOF

cat > "$proj/src/Makefile" <<'EOF'
CC ?= cc
CFLAGS ?= -O2
PREFIX ?= /data/data/com.termux/files/usr

all: tp-c

tp-c: hello.c
	$(CC) $(CFLAGS) -o $@ hello.c $(LDFLAGS)

install: tp-c
	mkdir -p $(PREFIX)/bin
	install -m 0755 tp-c $(PREFIX)/bin/tp-c

clean:
	rm -f tp-c

.PHONY: all install clean
EOF

python3 - "$proj/flake.nix" "$flake" "$sys" "$cenv" <<'PY'
import json
import sys

out, flake, system, cenv_path = sys.argv[1:5]
cenv = json.load(open(cenv_path))
text = '''{
  description = "Termux-Nix M15 native smoke (termuxpkgs)";

  inputs.termux.url = "path:__FLAKE__";

  outputs = { self, termux }:
    let
      system = "__SYSTEM__";
      pkgs = termux.packages.${system};
      tp = import ./tp/default.nix {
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

      # Paquetes del cierre que aportan binarios (lld para el enlazador por
      # defecto de clang) o libs al builder. Se filtran por si faltan.
      runtimeNames = builtins.filter (n: builtins.hasAttr n pkgs) [
        "lld" "llvm" "ndk-sysroot" "libcompiler-rt" "libc++"
      ];
      runtimePkgs = map (n: pkgs.${n}) runtimeNames;

      sysroot = "__SYSROOT__";
      resourceDir = "__RESOURCE__";

      cHello = tp.mkDerivation {
        pname = "termuxpkgs-c-smoke";
        version = "1.0";
        src = ./src;
        dontConfigure = true;
        nativeBuildInputs = runtimePkgs;
        installFlags = "PREFIX=${placeholder "out"}";
        env = {
          CFLAGS = "--sysroot=${sysroot} -resource-dir=${resourceDir} -O2";
          LDFLAGS = "--sysroot=${sysroot} -resource-dir=${resourceDir} -fuse-ld=lld -fno-termux-rpath";
        };
        preBuild = ''
          echo "DBG uid=$(id -u) pwd=$PWD TMPDIR=${TMPDIR:-unset} HOME=${HOME:-unset} NIX_BUILD_TOP=${NIX_BUILD_TOP:-unset}"
          ls -ld "$PWD" "${TMPDIR:-/nonexistent}" 2>&1 || true
          ( touch "${TMPDIR:-/nonexistent}/.probe" && echo "DBG touch ok" ) 2>&1 || true
          ( mkfifo "${TMPDIR:-/nonexistent}/.probe-fifo" && echo "DBG mkfifo ok" ) 2>&1 || true
        '';
        meta = {
          description = "Build C real (Bionic) con el toolchain del catálogo";
          mainProgram = "tp-c";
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
      # Un solo attrset por clave dinámica: Nix rechaza repetir
      # `packages.${system}` como atributo dinámico anidado.
      packages.${system} = {
        default = cHello;
        c-smoke = cHello;
        native = native;
      };
      devShells.${system} = {
        default = shell;
      };
      apps.${system} = {
        default = {
          type = "app";
          program = "${cHello}/bin/tp-c";
        };
      };
      checks.${system} = { native = native; c-smoke = cHello; };
    };
}
'''
text = (text.replace("__FLAKE__", flake)
            .replace("__SYSTEM__", system)
            .replace("__SYSROOT__", cenv["sysroot"])
            .replace("__RESOURCE__", cenv["resource_dir"]))
open(out, "w").write(text)
PY
if [ -f "$proj/flake.nix" ]; then ok "proyecto flake creado ($sys)"; else bad "no se creó $proj/flake.nix"; finish; fi

build_log="$HOME/android-m15-build.log"
out=$(timeout 600 nix build --no-link --print-out-paths "path:$proj#native" 2> "$build_log") \
    || { bad "nix build path:$proj#native (mkDerivation nativa)"; tail -n 30 "$build_log"; out=""; }
if [ -n "$out" ] && [ -x "$out/bin/tp-smoke" ]; then
    if "$out/bin/tp-smoke" | grep -q 'termuxpkgs-native-ok'; then
        ok "nix build termuxpkgs/mkDerivation ejecuta ($out)"
    else
        bad "salida de tp-smoke inesperada"
    fi
else
    [ -n "$out" ] && bad "nix build no produjo $out/bin/tp-smoke"
fi

# Build C real: Makefile + clang/binutils del catálogo, ELF Bionic ejecutable
# sin LD_LIBRARY_PATH extra y sin RUNPATH hacia $PREFIX/lib.
c_log="$HOME/android-m15-c-build.log"
c_out=$(timeout 900 nix build --no-link --print-out-paths "path:$proj" 2> "$c_log") \
    || { bad "nix build path:$proj (C con toolchain del catálogo)"; tail -n 80 "$c_log"; c_out=""; }
if [ -n "$c_out" ] && [ -x "$c_out/bin/tp-c" ]; then
    c_bin="$c_out/bin/tp-c"
    magic=$(od -An -tx1 -N4 "$c_bin" | tr -d ' \n')
    if [ "$magic" = "7f454c46" ]; then
        ok "build C produce ELF ejecutable ($c_bin)"
    else
        bad "tp-c no es ELF (magic=$magic)"
    fi
    if c_run=$(env -u LD_LIBRARY_PATH "$c_bin" 2>&1) \
            && printf '%s\n' "$c_run" | grep -q 'termuxpkgs-c-ok'; then
        ok "tp-c ejecuta sin LD_LIBRARY_PATH extra: $c_run"
    else
        bad "tp-c no ejecuta o salida inesperada: $c_run"
    fi
    if python3 - "$c_bin" "$PREFIX/lib" "${cenv}" "$HOME/android-m15-sysroot" \
            "$HOME/android-m15-resource" <<'PY'
import json
import struct
import sys

path, prefix_lib, cenv_path = sys.argv[1], sys.argv[2], sys.argv[3]
forbidden = [prefix_lib.encode()]
try:
    cenv = json.load(open(cenv_path))
    for key in ("sysroot", "resource_dir"):
        if cenv.get(key):
            forbidden.append(str(cenv[key]).encode())
except Exception:
    pass
for extra in sys.argv[4:]:
    if extra:
        forbidden.append(extra.encode())
data = open(path, "rb").read()
for needle in forbidden:
    if needle and needle in data:
        raise SystemExit(
            f"referencia prohibida en el binario: {needle.decode(errors='replace')}")
if data[:4] != b"\x7fELF":
    raise SystemExit("no es ELF")
if data[4] != 2 or data[5] != 1:
    raise SystemExit(f"ELF no soportado (class={data[4]} data={data[5]})")
e_phoff = struct.unpack_from("<Q", data, 32)[0]
e_phentsize = struct.unpack_from("<H", data, 54)[0]
e_phnum = struct.unpack_from("<H", data, 56)[0]
loads = []
dyn = None
for i in range(e_phnum):
    off = e_phoff + i * e_phentsize
    p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = \
        struct.unpack_from("<IIQQQQQQ", data, off)
    if p_type == 1:
        loads.append((p_vaddr, p_offset, p_filesz))
    elif p_type == 2:
        dyn = (p_offset, p_filesz)

def v2o(addr):
    for v, o, sz in loads:
        if v <= addr < v + sz:
            return o + (addr - v)
    return None

rpaths = []
if dyn is not None:
    doff, dsz = dyn
    strtab = None
    entries = []
    for pos in range(doff, doff + dsz, 16):
        if pos + 16 > len(data):
            break
        tag, val = struct.unpack_from("<QQ", data, pos)
        if tag == 0:
            break
        entries.append((tag, val))
    for tag, val in entries:
        if tag == 5:
            strtab = val
    if strtab is not None:
        soff = v2o(strtab)
        if soff is not None:
            for tag, val in entries:
                if tag in (15, 29):  # DT_RPATH, DT_RUNPATH
                    start = soff + val
                    end = data.find(b"\0", start)
                    if end < 0:
                        end = len(data)
                    rpaths.append(data[start:end].decode(errors="replace"))
for rp in rpaths:
    for e in [x for x in rp.split(":") if x]:
        if not e.startswith("$ORIGIN"):
            raise SystemExit(f"RUNPATH/RPATH no permitido en el binario: {rp}")
print("RUNPATH=" + (":".join(rpaths) if rpaths else "(ninguno)"))
PY
    then
        ok "tp-c sin RUNPATH/rpath hacia $PREFIX/lib/sysroot (ELF dynamic verificado)"
    else
        bad "tp-c con rpath/runpath o referencia prohibida (ver mensaje)"
    fi
else
    if [ -n "$c_out" ]; then
        bad "nix build no produjo $c_out/bin/tp-c"
    else
        bad "sin salida del build C (ver $c_log)"
        tail -n 40 "$c_log" 2>/dev/null || true
    fi
fi

dfile="$HOME/android-m15-devshell.log"
if timeout 600 nix develop "path:$proj" --command bash -c \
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
