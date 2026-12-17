#!/data/data/com.termux/files/usr/bin/bash
# M15: validación en Android de derivaciones nativas de termuxpkgs y builds
# reales (C, C++, configure, CMake/Meson si están en el catálogo publicado)
# con el toolchain declarativo del catálogo.
#
# El bootstrap normal se instala si hace falta. Desde un store que NO contiene
# el toolchain, un único `nix build` de un proyecto que importa termuxpkgs debe
# resolver automáticamente sus dependencias desde la cache firmada
# (require-sigs activo): no hay descargas manuales, ni sysroot o resource-dir
# preparados en $HOME (los crean derivaciones reales de termuxpkgs).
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
if ! grep -q 'TERMUXPKGS_SYSROOT' "$tp_src/default.nix"; then
    bad "termuxpkgs del repo no contiene el toolchain declarativo esperado ($tp_src)"
    finish
fi
ok "termuxpkgs del repositorio: $tp_src"

# La cache firmada debe exigir firmas (require-sigs = true).
if timeout 60 "$PREFIX/bin/nix" config show require-sigs \
        > "$HOME/android-m15-conf.log" 2>&1 \
        && grep -Eq '(^|[[:space:]])(true|1)([[:space:]]|$)' "$HOME/android-m15-conf.log"; then
    ok "require-sigs activo en nix.conf"
else
    bad "require-sigs no está activo (ver $HOME/android-m15-conf.log)"
    tail -n 10 "$HOME/android-m15-conf.log" 2>/dev/null || true
fi

# Red de sustitución conservadora (misma lección que B15 en el catálogo y que
# flake-eval): menos conexiones concurrentes contra Pages/Releases evitan
# narinfos truncados y descargas colgadas en el AVD al resolver el toolchain.
# No sustituye la resolución declarativa: Nix sigue sustituyendo inputDrvs con
# require-sigs desde la cache firmada y sin descargas manuales.
export NIX_CONFIG="http-connections = 4
max-substitution-jobs = 4
http2 = false
connect-timeout = 10
stalled-download-timeout = 30
filetransfer-retry-attempts = 3"

rm -rf "$HOME/android-m15-flake"

catalog_has() {
    python3 - "$flake/catalog.json" "$1" <<'PY'
import json, sys
pkgs = json.load(open(sys.argv[1])).get("packages") or {}
sys.exit(0 if isinstance(pkgs.get(sys.argv[2]), dict) else 1)
PY
}

# Criterio fundamental: el store inicial NO debe traer el toolchain. Si ya
# estuviera, la prueba de resolución automática sería vacía (fail-closed).
store_check_log="$HOME/android-m15-store-check.log"
if python3 - "$flake/catalog.json" "$PREFIX/nix/store" \
        "$HOME/android-m15-debs-before.txt" > "$store_check_log" 2>&1 <<'PY'
import json
import os
import sys

catalog, store, deb_before = sys.argv[1], sys.argv[2], sys.argv[3]
# El bootstrap trae .deb de sus semillas como inputSrcs históricos: se
# registran para comprobar DESPUÉS que el build no materializa .deb nuevos.
debs = sorted(n for n in os.listdir(store) if n.endswith(".deb"))
with open(deb_before, "w", encoding="utf-8") as fh:
    fh.write("\n".join(debs) + ("\n" if debs else ""))
# libc++ viene como semilla del bootstrap (runtime), no es una raíz del
# toolchain de compilación que deba faltar en el store inicial.
roots = [
    "clang", "binutils", "make", "pkg-config", "patchelf", "lld",
    "llvm", "libcompiler-rt", "ndk-sysroot",
]
try:
    pkgs = json.load(open(catalog)).get("packages") or {}
except Exception as exc:
    raise SystemExit(f"no se pudo leer catalog.json: {exc}")
found = []
for name in roots:
    info = pkgs.get(name)
    if not isinstance(info, dict):
        continue
    sp = info.get("outPath")
    if sp and os.path.exists(os.path.join(store, os.path.basename(sp))):
        found.append(f"{name}={sp}")
if found:
    raise SystemExit("toolchain ya presente en el store inicial: "
                     + ", ".join(found))
print("store inicial sin toolchain (raíces comprobadas: "
      + ", ".join(roots) + "; .deb previos: " + str(len(debs)) + ")")
PY
then
    ok "$(cat "$store_check_log")"
else
    bad "store inicial ya contiene el toolchain: resolución nativa no comprobable ($(cat "$store_check_log"))"
    finish
fi

proj="$HOME/android-m15-flake"
sys="$(uname -m)-android"
rm -rf "$proj"
mkdir -p "$proj/src" "$proj/src-cxx" "$proj/src-configure" \
    "$proj/src-cmake" "$proj/src-meson"
cp -r "$tp_src" "$proj/tp"
rm -rf "$proj/tp/tests"

cat > "$proj/src/libmsg.c" <<'EOF'
const char *tp_msg(void) {
    return "termuxpkgs-c-ok";
}
EOF

cat > "$proj/src/hello.c" <<'EOF'
#include <stdio.h>

const char *tp_msg(void);

int main(void) {
    puts(tp_msg());
    return 0;
}
EOF

cat > "$proj/src/Makefile" <<'EOF'
CC ?= cc
CFLAGS ?= -O2
PREFIX ?= /data/data/com.termux/files/usr

all: libtpmsg.so tp-c

libtpmsg.so: libmsg.c
	$(CC) $(CFLAGS) -fPIC -shared -o $@ libmsg.c $(LDFLAGS)

tp-c: hello.c libtpmsg.so
	$(CC) $(CFLAGS) -o $@ hello.c -L. -ltpmsg -Wl,-rpath,'$$ORIGIN/../lib' $(LDFLAGS)

install: libtpmsg.so tp-c
	mkdir -p $(PREFIX)/bin $(PREFIX)/lib
	install -m 0755 tp-c $(PREFIX)/bin/tp-c
	install -m 0644 libtpmsg.so $(PREFIX)/lib/libtpmsg.so

clean:
	rm -f tp-c libtpmsg.so

.PHONY: all install clean
EOF

cat > "$proj/src-cxx/hello.cpp" <<'EOF'
#include <iostream>
#include <string>

int main() {
    std::string msg = "termuxpkgs-cxx-ok";
    std::cout << msg << std::endl;
    return 0;
}
EOF

cat > "$proj/src-cxx/Makefile" <<'EOF'
CXX ?= c++
CXXFLAGS ?= -O2
PREFIX ?= /data/data/com.termux/files/usr

all: tp-cxx

tp-cxx: hello.cpp
	$(CXX) $(CXXFLAGS) -o $@ hello.cpp $(LDFLAGS)

install: tp-cxx
	mkdir -p $(PREFIX)/bin
	install -m 0755 tp-cxx $(PREFIX)/bin/tp-cxx

clean:
	rm -f tp-cxx

.PHONY: all install clean
EOF

cat > "$proj/src-configure/hello.c" <<'EOF'
#include <stdio.h>

int main(void) {
    puts("termuxpkgs-configure-ok");
    return 0;
}
EOF

cat > "$proj/src-configure/configure" <<'EOF'
#!/bin/sh
prefix=/usr/local
for arg in "$@"; do
    case "$arg" in
        --prefix=*) prefix=${arg#--prefix=} ;;
    esac
done
cat > Makefile <<MAKEFILE
CC ?= cc
CFLAGS ?= -O2
prefix = $prefix

all: tp-configure

tp-configure: hello.c
	\$(CC) \$(CFLAGS) -o \$@ hello.c \$(LDFLAGS)

install: tp-configure
	mkdir -p \$(prefix)/bin
	install -m 0755 tp-configure \$(prefix)/bin/tp-configure

.PHONY: all install
MAKEFILE
EOF

cat > "$proj/src-cmake/hello.c" <<'EOF'
#include <stdio.h>

int main(void) {
    puts("termuxpkgs-cmake-ok");
    return 0;
}
EOF

cat > "$proj/src-cmake/CMakeLists.txt" <<'EOF'
cmake_minimum_required(VERSION 3.16)
project(termuxpkgs_cmake C)
add_executable(tp-cmake hello.c)
install(TARGETS tp-cmake RUNTIME DESTINATION bin)
EOF

cat > "$proj/src-meson/hello.c" <<'EOF'
#include <stdio.h>

int main(void) {
    puts("termuxpkgs-meson-ok");
    return 0;
}
EOF

cat > "$proj/src-meson/meson.build" <<'EOF'
project('termuxpkgs_meson', 'c')
executable('tp-meson', 'hello.c', install: true)
EOF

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
      tp = import ./tp/default.nix {
        inherit pkgs system;
      };
      optAttrs = cond: attrs: if cond then attrs else { };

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

      cHello = tp.mkDerivation {
        pname = "termuxpkgs-c-smoke";
        version = "1.0";
        src = ./src;
        dontConfigure = true;
        installFlags = "PREFIX=${builtins.placeholder "out"}";
        meta = {
          description = "Build C real (Bionic) con biblioteca dinámica y toolchain del catálogo";
          mainProgram = "tp-c";
        };
      };

      cxxHello = tp.mkDerivation {
        pname = "termuxpkgs-cxx-smoke";
        version = "1.0";
        src = ./src-cxx;
        dontConfigure = true;
        installFlags = "PREFIX=${builtins.placeholder "out"}";
        meta = {
          description = "Build C++ real (libc++/Bionic) con toolchain del catálogo";
          mainProgram = "tp-cxx";
        };
      };

      configureHello = tp.mkDerivation {
        pname = "termuxpkgs-configure-smoke";
        version = "1.0";
        src = ./src-configure;
        meta = {
          description = "Build con configure + Makefile (fases por defecto de termuxpkgs)";
          mainProgram = "tp-configure";
        };
      };

      cmakeHello = tp.mkDerivation {
        pname = "termuxpkgs-cmake-smoke";
        version = "1.0";
        src = ./src-cmake;
        nativeBuildInputs =
          (if builtins.hasAttr "cmake" pkgs then [ pkgs.cmake ] else [ ])
          ++ (if builtins.hasAttr "ninja" pkgs then [ pkgs.ninja ] else [ ]);
        meta = {
          description = "Build CMake (fase configurePhase de termuxpkgs)";
          mainProgram = "tp-cmake";
        };
      };

      mesonHello = tp.mkDerivation {
        pname = "termuxpkgs-meson-smoke";
        version = "1.0";
        src = ./src-meson;
        nativeBuildInputs =
          (if builtins.hasAttr "meson" pkgs then [ pkgs.meson ] else [ ])
          ++ (if builtins.hasAttr "ninja" pkgs then [ pkgs.ninja ] else [ ]);
        meta = {
          description = "Build Meson/Ninja (fase configurePhase de termuxpkgs)";
          mainProgram = "tp-meson";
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
      packages.${system} =
        {
          default = cHello;
          c-smoke = cHello;
          cxx-smoke = cxxHello;
          configure-smoke = configureHello;
          native = native;
        }
        // optAttrs (builtins.hasAttr "cmake" pkgs) { cmake-smoke = cmakeHello; }
        // optAttrs ((builtins.hasAttr "meson" pkgs) && (builtins.hasAttr "ninja" pkgs)) { meson-smoke = mesonHello; };
      devShells.${system} = {
        default = shell;
      };
      apps.${system} = {
        default = {
          type = "app";
          program = "${cHello}/bin/tp-c";
        };
        cxx = {
          type = "app";
          program = "${cxxHello}/bin/tp-cxx";
        };
      };
      checks.${system} = { native = native; c-smoke = cHello; };
    };
}
'''
text = (text.replace("__FLAKE__", flake)
            .replace("__SYSTEM__", system))
open(out, "w").write(text)
PY
if [ -f "$proj/flake.nix" ]; then ok "proyecto flake creado ($sys)"; else bad "no se creó $proj/flake.nix"; finish; fi

check_elf() {
    local label="$1"; shift
    local forbidden=("$PREFIX/lib")
    local bins=("$@")
    if python3 - "${forbidden[@]}" -- "${bins[@]}" <<'PY'
import os
import struct
import sys

args = sys.argv[1:]
sep = args.index("--")
forbidden = [a.encode() for a in args[:sep] if a]
paths = args[sep + 1:]
if not paths:
    raise SystemExit("sin binarios que comprobar")
for path in paths:
    data = open(path, "rb").read()
    for needle in forbidden:
        if needle and needle in data:
            raise SystemExit(
                f"referencia prohibida en {path}: {needle.decode(errors='replace')}")
    if data[:4] != b"\x7fELF":
        raise SystemExit(f"{path} no es ELF (magic={data[:4]!r})")
    if data[4] != 2 or data[5] != 1:
        raise SystemExit(f"{path}: ELF no soportado (class={data[4]} data={data[5]})")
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
    prefix = os.environ.get("PREFIX", "/data/data/com.termux/files/usr").rstrip("/")
    allowed_store = (prefix + "/nix/store/", "/nix/store/")
    for rp in rpaths:
        for e in [x for x in rp.split(":") if x]:
            if e.startswith("$ORIGIN") or e.startswith(allowed_store):
                continue
            raise SystemExit(f"RUNPATH/RPATH no permitido en {path}: {rp}")
    print(f"{path}: RUNPATH=" + (":".join(rpaths) if rpaths else "(ninguno)"))
PY
    then
        ok "$label sin RUNPATH/rpath ajeno a \$ORIGIN o al store (ELF dynamic verificado)"
    else
        bad "$label con rpath/runpath o referencia prohibida (ver mensaje)"
    fi
}

run_elf_output() {
    local label="$1" bin="$2" expected="$3"
    local out
    if [ -x "$bin" ] && out=$(env -u LD_LIBRARY_PATH "$bin" 2>&1) \
            && printf '%s\n' "$out" | grep -q "$expected"; then
        ok "$label ejecuta sin LD_LIBRARY_PATH extra: $out"
    else
        bad "$label no ejecuta o salida inesperada: ${out:-<sin salida>}"
    fi
}

# Comprobar que las opciones de red conservadoras se aplican de verdad y que
# la evaluación del flake (drvPath) termina antes de lanzar el build.
if timeout -k 10 60 nix config show http2 2>/dev/null | grep -Eqi '(^|[[:space:]])false([[:space:]]|$)'; then
    ok "Nix: http2=false (red conservadora aplicada)"
else
    bad "Nix: http2 no es false (NIX_CONFIG no aplicado)"
fi
eval_log="$HOME/android-m15-eval.log"
if timeout -k 10 180 nix eval --raw "path:$proj#packages.$sys.native.drvPath" \
        > "$eval_log" 2>&1; then
    ok "evaluación del flake y .drv nativo ($(head -c 120 "$eval_log"))"
else
    bad "evaluación del flake nativo falló/timeout"
    tail -n 20 "$eval_log" 2>/dev/null || true
fi

# ---------------------------------------------------------------- native ----
native_log="$HOME/android-m15-build-native.log"
native_out=$(timeout -k 15 600 nix build --no-link --print-out-paths \
    "path:$proj#native" 2> "$native_log") \
    || { bad "nix build path:$proj#native (mkDerivation nativa)"; tail -n 30 "$native_log"; native_out=""; }
if [ -n "$native_out" ] && [ -x "$native_out/bin/tp-smoke" ]; then
    if "$native_out/bin/tp-smoke" | grep -q 'termuxpkgs-native-ok'; then
        ok "nix build termuxpkgs/mkDerivation ejecuta ($native_out)"
    else
        bad "salida de tp-smoke inesperada"
    fi
else
    [ -n "$native_out" ] && bad "nix build no produjo $native_out/bin/tp-smoke"
fi

# --------------------------------------------------------------------- C ----
c_log="$HOME/android-m15-c-build.log"
c_out=$(timeout -k 15 900 nix build --no-link --print-out-paths \
    "path:$proj#c-smoke" 2> "$c_log") \
    || { bad "nix build path:$proj#c-smoke (C + lib dynamic + toolchain declarativo)"; tail -n 80 "$c_log"; c_out=""; }
if [ -n "$c_out" ] && [ -x "$c_out/bin/tp-c" ]; then
    magic=$(od -An -tx1 -N4 "$c_out/bin/tp-c" | tr -d ' \n')
    if [ "$magic" = "7f454c46" ]; then
        ok "build C produce ELF ejecutable ($c_out/bin/tp-c)"
    else
        bad "tp-c no es ELF (magic=$magic)"
    fi
    run_elf_output "tp-c" "$c_out/bin/tp-c" "termuxpkgs-c-ok"
    if [ -f "$c_out/lib/libtpmsg.so" ]; then
        check_elf "tp-c/libtpmsg.so" "$c_out/bin/tp-c" "$c_out/lib/libtpmsg.so"
    else
        bad "build C dinámico no instaló $c_out/lib/libtpmsg.so"
    fi
else
    if [ -n "$c_out" ]; then
        bad "nix build no produjo $c_out/bin/tp-c"
    else
        bad "sin salida del build C (ver $c_log)"
        tail -n 40 "$c_log" 2>/dev/null || true
    fi
fi

# El build anterior debió materializar el toolchain desde la cache firmada
# automáticamente y sin .deb en el store.
auto_resolve_log="$HOME/android-m15-autoresolve.log"
if python3 - "$flake/catalog.json" "$PREFIX/nix/store" \
        "$HOME/android-m15-debs-before.txt" > "$auto_resolve_log" 2>&1 <<'PY'
import json
import os
import sys

catalog, store, deb_before_path = sys.argv[1], sys.argv[2], sys.argv[3]
roots = ["clang", "binutils", "make", "pkg-config", "patchelf", "lld",
         "llvm", "libcompiler-rt", "ndk-sysroot"]
pkgs = (json.load(open(catalog)).get("packages") or {})
missing = []
for name in roots:
    info = pkgs.get(name)
    if not isinstance(info, dict):
        continue
    sp = info.get("outPath")
    if sp and not os.path.exists(os.path.join(store, os.path.basename(sp))):
        missing.append(name)
if missing:
    raise SystemExit("faltan en el store tras nix build: " + ", ".join(missing))
before = set()
if os.path.isfile(deb_before_path):
    before = {l for l in open(deb_before_path, encoding="utf-8").read().splitlines() if l}
new_debs = sorted(n for n in os.listdir(store)
                  if n.endswith(".deb") and n not in before)
if new_debs:
    raise SystemExit("el build materializó .deb nuevos en el store: "
                     + ", ".join(new_debs[:5]))
print("toolchain materializado por Nix desde la cache firmada (sin .deb nuevos)")
PY
then
    ok "$(cat "$auto_resolve_log")"
else
    bad "nix build no resolvió el toolchain automáticamente ($(cat "$auto_resolve_log"))"
fi

# ------------------------------------------------------------------- C++ ----
if catalog_has "libc++"; then
    cxx_log="$HOME/android-m15-cxx-build.log"
    cxx_out=$(timeout -k 15 900 nix build --no-link --print-out-paths \
        "path:$proj#cxx-smoke" 2> "$cxx_log") \
        || { bad "nix build path:$proj#cxx-smoke (C++ con libc++)"; tail -n 80 "$cxx_log"; cxx_out=""; }
    if [ -n "$cxx_out" ] && [ -x "$cxx_out/bin/tp-cxx" ]; then
        run_elf_output "tp-cxx" "$cxx_out/bin/tp-cxx" "termuxpkgs-cxx-ok"
        check_elf "tp-cxx" "$cxx_out/bin/tp-cxx"
    elif [ -n "$cxx_out" ]; then
        bad "nix build no produjo $cxx_out/bin/tp-cxx"
    fi
else
    skip "C++: libc++ ausente del catálogo publicado; no validado"
fi

# ------------------------------------------------------------- configure ----
conf_log="$HOME/android-m15-configure-build.log"
conf_out=$(timeout -k 15 600 nix build --no-link --print-out-paths \
    "path:$proj#configure-smoke" 2> "$conf_log") \
    || { bad "nix build path:$proj#configure-smoke (fases configure/Makefile)"; tail -n 80 "$conf_log"; conf_out=""; }
if [ -n "$conf_out" ] && [ -x "$conf_out/bin/tp-configure" ]; then
    run_elf_output "tp-configure" "$conf_out/bin/tp-configure" "termuxpkgs-configure-ok"
    check_elf "tp-configure" "$conf_out/bin/tp-configure"
elif [ -n "$conf_out" ]; then
    bad "nix build no produjo $conf_out/bin/tp-configure"
fi

# ------------------------------------------------------------------ CMake ----
if catalog_has "cmake"; then
    cmake_log="$HOME/android-m15-cmake-build.log"
    cmake_out=$(timeout -k 15 900 nix build --no-link --print-out-paths \
        "path:$proj#cmake-smoke" 2> "$cmake_log") \
        || { bad "nix build path:$proj#cmake-smoke (CMake)"; tail -n 80 "$cmake_log"; cmake_out=""; }
    if [ -n "$cmake_out" ] && [ -x "$cmake_out/bin/tp-cmake" ]; then
        run_elf_output "tp-cmake" "$cmake_out/bin/tp-cmake" "termuxpkgs-cmake-ok"
        check_elf "tp-cmake" "$cmake_out/bin/tp-cmake"
    elif [ -n "$cmake_out" ]; then
        bad "nix build no produjo $cmake_out/bin/tp-cmake"
    fi
else
    skip "CMake: paquete cmake ausente del catálogo publicado; no validado"
fi

# ------------------------------------------------------------ Meson/Ninja ----
if catalog_has "meson" && catalog_has "ninja"; then
    meson_log="$HOME/android-m15-meson-build.log"
    meson_out=$(timeout -k 15 900 nix build --no-link --print-out-paths \
        "path:$proj#meson-smoke" 2> "$meson_log") \
        || { bad "nix build path:$proj#meson-smoke (Meson/Ninja)"; tail -n 80 "$meson_log"; meson_out=""; }
    if [ -n "$meson_out" ] && [ -x "$meson_out/bin/tp-meson" ]; then
        run_elf_output "tp-meson" "$meson_out/bin/tp-meson" "termuxpkgs-meson-ok"
        check_elf "tp-meson" "$meson_out/bin/tp-meson"
    elif [ -n "$meson_out" ]; then
        bad "nix build no produjo $meson_out/bin/tp-meson"
    fi
elif catalog_has "meson"; then
    skip "Meson/Ninja: ninja ausente del catálogo publicado; no validado"
else
    skip "Meson/Ninja: paquete meson ausente del catálogo publicado; no validado"
fi

# --------------------------------------------------------------- devShell ----
dfile="$HOME/android-m15-devshell.log"
if timeout -k 15 600 nix develop "path:$proj" --command bash -c \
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
