#!/data/data/com.termux/files/usr/bin/bash
# M15: validación en Android del flujo real del usuario final usando
# EXCLUSIVAMENTE el flake publicado (tarball+https de la cache firmada), sin
# copia de nix/termuxpkgs del checkout de CI:
#   - pkg update para el bootstrap/registro oficiales;
#   - nix flake metadata/show/check/run del flake publicado;
#   - nix flake init -t <flake publicado>#<plantilla> (default/cxx/autotools/
#     cmake/meson), nix flake lock contra el tarball+https, nix build y
#     ejecución del binario real (C con biblioteca dinámica, C++, Autoconf/
#     Automake con autoreconf -fi + ./configure + make install, CMake y
#     Meson/Ninja con receta fijada de termuxpkgs);
#   - nix develop no interactivo, nix print-dev-env --json, y repetición de
#     build comprobando reutilización del store (mismo outPath, sin paths
#     nuevos, sin descargas, sin .deb nuevos).
#
# El flake publicado debe corresponder al commit bajo prueba: el workflow
# calcula M15_EXPECT_TERMUXPKGS_SHA256 con scripts/termuxpkgs-hash.py y este
# script compara el hash del árbol termuxpkgs publicado (termuxpkgs.sha256 /
# lib.termuxpkgsBundle). Si falta o no coincide, falla claro: publica un
# snapshot nuevo antes de lanzar el AVD.
#
# Se ejecuta como uid de Termux (run-as) con HOME/PREFIX de Termux.
# Variables: RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_URL/BOOTSTRAP_MANIFEST/
# BOOTSTRAP_SHA256 (se pasan a android-full.sh si hay que instalar),
# M15_EXPECT_TERMUXPKGS_SHA256 (obligatorio), M15_PAGES_URL (opcional).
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
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        M15_EXPECT_TERMUXPKGS_SHA256="${M15_EXPECT_TERMUXPKGS_SHA256:-}" \
        M15_PAGES_URL="${M15_PAGES_URL:-}" M15_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok() { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

echo "== M15 flujo publicado en Android: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"
[ -x "$PREFIX/bin/nix" ] || [ -L "$PREFIX/bin/nix" ] || [ -n "$(command -v nix || true)" ] || {
    bad "nix no disponible en el prefijo"; finish
}

# Mirror oficial fijo (misma lección que android-full.sh: mirrors aleatorios
# desincronizados devuelven 404) y pkg update para obtener flake/registro.
mkdir -p "$PREFIX/etc/apt" 2>/dev/null || true
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
    > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
export TERMUX_PKG_NO_MIRROR_SELECT=1
if timeout 600 pkg update > "$HOME/android-m15-update.log" 2>&1; then
    ok "pkg update (bootstrap/flake/registro oficiales)"
else
    bad "pkg update"; tail -n 10 "$HOME/android-m15-update.log"; finish
fi

# La red y los jobs vienen exclusivamente de la configuración distribuida
# (nix.conf del bootstrap) y de Pages oficial: no se inyecta configuración
# por entorno ni ninguna opción manual de red. Si el bootstrap no aplicó su
# configuración, las comprobaciones de abajo (http2/http-connections/timeouts)
# lo detectan.

nix_conf_val() { # key -> valor de nix config show (ultima linea, tras '=')
    timeout -k 10 60 nix config show "$1" 2>/dev/null | tr -d '\r' \
        | tail -n 1 | sed -E 's/^[^=]*=[[:space:]]*//; s/^[[:space:]]+//; s/[[:space:]]+$//'
}
http2_val=$(nix_conf_val http2)
conn_val=$(nix_conf_val http-connections)
if [ "$http2_val" = "false" ] && [ "$conn_val" = "2" ]; then
    ok "config distribuida: http2=false y http-connections=2 desde nix.conf"
else
    bad "config distribuida: http2='$http2_val' http-connections='$conn_val' (esperado false/2)"
fi
connect_timeout=$(nix_conf_val connect-timeout)
stalled_timeout=$(nix_conf_val stalled-download-timeout)
retry_val=$(nix_conf_val filetransfer-retry-attempts)
if [ "$connect_timeout" = "60" ] && [ "$stalled_timeout" = "300" ] \
        && [ "$retry_val" = "5" ]; then
    ok "config distribuida: timeouts connect=60 stalled=300 retry=5 desde nix.conf"
else
    bad "config distribuida: timeouts inesperados connect='$connect_timeout' stalled='$stalled_timeout' retry='$retry_val'"
fi

if timeout -k 10 60 nix config show require-sigs \
        > "$HOME/android-m15-conf.log" 2>&1 \
        && grep -Eq '(^|[[:space:]])(true|1)([[:space:]]|$)' "$HOME/android-m15-conf.log"; then
    ok "require-sigs activo en nix.conf"
else
    bad "require-sigs no está activo (ver $HOME/android-m15-conf.log)"
    tail -n 10 "$HOME/android-m15-conf.log" 2>/dev/null || true
fi

arch="$(uname -m)"
case "$arch" in
    x86_64|aarch64) ;;
    *) bad "arquitectura no soportada: $arch"; finish ;;
esac
sys="${arch}-android"
PAGES_URL="${M15_PAGES_URL:-https://leonisaurov.github.io/termux-nix/cache/$arch}"
FLAKE_URL="tarball+${PAGES_URL}/termux-flake.tar.gz"
echo "== flake publicado: $FLAKE_URL (system=$sys)"

# ------------------------------------------------- resolucion flake oficial ----
# Resuelve el flake publicado directamente por tarball+https (sin registro
# local ni copia del repo). Se registra su path de store y su metadato
# generated para que el log demuestre qué snapshot se validó.
meta_json="$HOME/android-m15-flake-metadata.json"
meta_log="$HOME/android-m15-flake-metadata.log"
flake_src=""
if timeout -k 10 240 nix flake metadata --json "$FLAKE_URL" \
        > "$meta_json" 2> "$meta_log"; then
    if flake_src=$(python3 - "$meta_json" "$PREFIX/nix/store" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1]))
path = data.get("path")
if not path:
    raise SystemExit("metadata sin campo 'path'")
if not path.startswith(sys.argv[2].rstrip("/") + "/"):
    raise SystemExit(f"path del flake no está en el store: {path}")
forbidden = "android-m15-" + "termuxpkgs"
if forbidden in json.dumps(data):
    raise SystemExit("metadata referencia una copia local prohibida")
print(path)
PY
    ); then
        ok "flake publicado resuelto por tarball+https: $flake_src"
    else
        bad "nix flake metadata del flake publicado (path/estructura inválidos)"
        tail -n 20 "$meta_log" 2>/dev/null || true
        flake_src=""
    fi
else
    bad "nix flake metadata $FLAKE_URL falló/timeout"
    tail -n 20 "$meta_log" 2>/dev/null || true
fi
[ -n "$flake_src" ] || { echo "== resumen M15: FAILS=$FAIL"; finish; }

# nix flake metadata devuelve el path lógico pero no materializa el árbol en
# el store (evaluación perezosa); nix flake archive lo copia/realiza. Sin esto
# el path del snapshot no existe como directorio todavía.
archive_json="$HOME/android-m15-flake-archive.json"
archive_log="$HOME/android-m15-flake-archive.log"
if timeout -k 10 240 nix flake archive --json "$FLAKE_URL" \
        > "$archive_json" 2> "$archive_log"; then
    if python3 - "$archive_json" "$flake_src" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1]))
path = data.get("path")
if not isinstance(path, str) or not path.strip():
    raise SystemExit("archive sin path")
if path != sys.argv[2]:
    raise SystemExit(f"archive path difiere del metadata: {path} != {sys.argv[2]}")
if not os.path.isdir(path):
    raise SystemExit(f"archive no materializó el directorio: {path}")
print(path)
PY
    then
        ok "flake publicado materializado en el store (nix flake archive)"
    else
        bad "nix flake archive no materializó el snapshot publicado"
        tail -n 10 "$archive_log" 2>/dev/null || true
        finish
    fi
else
    bad "nix flake archive $FLAKE_URL falló/timeout"
    tail -n 20 "$archive_log" 2>/dev/null || true
    finish
fi

# Verifica que el snapshot publicado trae el árbol termuxpkgs COMPLETO y que
# su hash corresponde al commit bajo prueba (fail-closed: nada de PASS con una
# biblioteca vieja o incompleta).
bundle_report="$HOME/android-m15-bundle-check.log"
if python3 - "$flake_src" "${M15_EXPECT_TERMUXPKGS_SHA256:-}" \
        > "$bundle_report" 2>&1 <<'PY'
import hashlib
import json
import os
import sys
from pathlib import Path

flake_src = Path(sys.argv[1])
expected = sys.argv[2].strip()
required = [
    "flake.nix",
    "catalog.json",
    "packages.tsv",
    "termuxpkgs.sha256",
    "termuxpkgs/default.nix",
    "termuxpkgs/lib.nix",
    "termuxpkgs/overlays.nix",
    "termuxpkgs/setup.sh",
    "termuxpkgs/README.md",
    "termuxpkgs/recipes/meson.nix",
    "termuxpkgs/templates/default/flake.nix",
    "termuxpkgs/templates/cxx/flake.nix",
    "termuxpkgs/templates/autotools/flake.nix",
    "termuxpkgs/templates/cmake/flake.nix",
    "termuxpkgs/templates/meson/flake.nix",
    "termuxpkgs/templates/python/flake.nix",
    "termuxpkgs/templates/python/tp_python.py",
    "termuxpkgs/templates/rust/flake.nix",
    "termuxpkgs/templates/rust/Cargo.toml",
    "termuxpkgs/templates/rust/Cargo.lock",
    "termuxpkgs/templates/rust/.cargo/config.toml",
    "termuxpkgs/templates/rust/src/main.rs",
    "termuxpkgs/templates/rust/vendor/cfg-if/.cargo-checksum.json",
    "termuxpkgs/templates/go/flake.nix",
    "termuxpkgs/templates/go/go.mod",
    "termuxpkgs/templates/go/go.sum",
    "termuxpkgs/templates/go/main.go",
    "termuxpkgs/templates/go/vendor/modules.txt",
    "termuxpkgs/templates/go/vendor/github.com/google/uuid/uuid.go",
    "termuxpkgs/templates/node/flake.nix",
    "termuxpkgs/templates/node/package.json",
    "termuxpkgs/templates/node/package-lock.json",
    "termuxpkgs/templates/node/index.js",
    "termuxpkgs/templates/node/verify.js",
    "termuxpkgs/templates/node/vendor/ms-2.1.3.tgz.b64",
    "termuxpkgs/templates/java/flake.nix",
    "termuxpkgs/templates/java/src/Main.java",
    "termuxpkgs/examples/hello-flake/flake.nix",
    "termuxpkgs/examples/hello-rust/flake.nix",
    "termuxpkgs/examples/hello-go/flake.nix",
    "termuxpkgs/examples/hello-node/flake.nix",
    "termuxpkgs/examples/hello-java/flake.nix",
    "templates/default/flake.nix",
    "templates/cxx/flake.nix",
    "templates/autotools/flake.nix",
    "templates/cmake/flake.nix",
    "templates/meson/flake.nix",
    "templates/python/flake.nix",
    "templates/python/tp_python.py",
    "templates/rust/flake.nix",
    "templates/rust/Cargo.toml",
    "templates/rust/Cargo.lock",
    "templates/rust/.cargo/config.toml",
    "templates/rust/src/main.rs",
    "templates/rust/vendor/cfg-if/.cargo-checksum.json",
    "templates/go/flake.nix",
    "templates/go/go.mod",
    "templates/go/go.sum",
    "templates/go/main.go",
    "templates/go/vendor/modules.txt",
    "templates/go/vendor/github.com/google/uuid/uuid.go",
    "templates/node/flake.nix",
    "templates/node/package.json",
    "templates/node/package-lock.json",
    "templates/node/index.js",
    "templates/node/verify.js",
    "templates/node/vendor/ms-2.1.3.tgz.b64",
    "templates/java/flake.nix",
    "templates/java/src/Main.java",
]
missing = [p for p in required if not (flake_src / p).is_file()]
if missing:
    detail = "inexistente"
    try:
        if flake_src.is_dir():
            entries = sorted(x.name for x in flake_src.iterdir())
            detail = "dir con " + str(len(entries)) + " entradas: " + ", ".join(entries[:12])
        elif flake_src.exists():
            detail = "existe pero no es directorio"
    except OSError as exc:
        detail = "error listando: " + str(exc)
    raise SystemExit(
        "flake publicado incompleto (snapshot anterior a este commit?): falta "
        + ", ".join(missing) + " [" + detail + "]")
if not (flake_src / "termuxpkgs" / "examples" / "hello-flake" / "hello.c").is_file():
    raise SystemExit("flake publicado sin fuentes completas del ejemplo")
if not (flake_src / "templates" / "default" / "hello.c").is_file():
    raise SystemExit("flake publicado sin fuentes completas de la plantilla default")
for example in ("hello-rust", "hello-go", "hello-node", "hello-java"):
    if not (flake_src / "termuxpkgs" / "examples" / example / "flake.nix").is_file():
        raise SystemExit("flake publicado sin el ejemplo " + example)


def bundle_sha256(root: Path) -> str:
    h = hashlib.sha256()
    files = sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and p.suffix != ".pyc"
    )
    for path in files:
        rel = path.relative_to(root).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


actual = bundle_sha256(flake_src / "termuxpkgs")
manifest = (flake_src / "termuxpkgs.sha256").read_text(encoding="utf-8").strip()
if manifest != actual:
    raise SystemExit(
        f"termuxpkgs.sha256 no coincide con el árbol empaquetado "
        f"({manifest} != {actual})")
if not expected:
    raise SystemExit(
        "M15_EXPECT_TERMUXPKGS_SHA256 no definido: no se puede verificar que "
        "el flake publicado corresponda al commit bajo prueba; publica un "
        "snapshot y pasa el hash de scripts/termuxpkgs-hash.py")
if actual != expected:
    raise SystemExit(
        "el flake publicado NO corresponde al commit bajo prueba: "
        f"publicado={actual} esperado={expected}. Publica un snapshot nuevo "
        "(publish-cache/flake) antes de lanzar mode=m15")
cat = json.load(open(flake_src / "catalog.json", encoding="utf-8"))
print(f"termuxpkgs publicado verificado: sha256={actual} "
      f"generated={cat.get('generated', '')} packages={cat.get('count')}")
PY
then
    ok "$(cat "$bundle_report")"
else
    bad "flake publicado no verificable: $(cat "$bundle_report")"
    finish
fi

# El flake debe exponer el mismo hash (lib.termuxpkgsBundle): verifica que la
# salida pública y termuxpkgs.sha256 corresponden al commit bajo prueba.
bundle_exposed_log="$HOME/android-m15-bundle-exposed.log"
if bundle_exposed=$(timeout -k 10 120 nix eval --raw "$FLAKE_URL#lib.termuxpkgsBundle" \
        2> "$bundle_exposed_log") \
        && [ -n "$bundle_exposed" ] \
        && [ "$bundle_exposed" = "${M15_EXPECT_TERMUXPKGS_SHA256:-}" ]; then
    ok "lib.termuxpkgsBundle del flake publicado coincide con el commit ($bundle_exposed)"
else
    bad "lib.termuxpkgsBundle ausente o no coincide con M15_EXPECT_TERMUXPKGS_SHA256 (ver $bundle_exposed_log)"
    tail -n 10 "$bundle_exposed_log" 2>/dev/null || true
    finish
fi

catalog_json="$flake_src/catalog.json"
catalog_has() {
    python3 - "$catalog_json" "$1" <<'PY'
import json, sys
pkgs = json.load(open(sys.argv[1])).get("packages") or {}
sys.exit(0 if isinstance(pkgs.get(sys.argv[2]), dict) else 1)
PY
}

# Criterio fundamental: el store inicial NO debe traer el toolchain. Si ya
# estuviera, la prueba de resolución automática sería vacía (fail-closed).
store_check_log="$HOME/android-m15-store-check.log"
if python3 - "$catalog_json" "$PREFIX/nix/store" \
        "$HOME/android-m15-debs-before.txt" > "$store_check_log" 2>&1 <<'PY'
import json
import os
import sys

catalog, store, deb_before = sys.argv[1], sys.argv[2], sys.argv[3]
# El bootstrap trae .deb de sus semillas como inputSrcs históricos: se
# registran para comprobar DESPUÉS que el flujo no materializa .deb nuevos.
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

# ------------------------------------------------- salidas del flake oficial --
show_json="$HOME/android-m15-flake-show.json"
if timeout -k 10 240 nix flake show --all-systems --json --no-write-lock-file "$FLAKE_URL" \
        > "$show_json" 2> "$HOME/android-m15-flake-show.log"; then
    if python3 - "$show_json" "$sys" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
sysname = sys.argv[2]

def get(*path):
    cur = data
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur

problems = []
for path in (("packages", sysname), ("apps", sysname),
             ("devShells", sysname), ("checks", sysname)):
    if not isinstance(get(*path), dict) or not get(*path):
        problems.append(".".join(path))
templates = data.get("templates")
if not isinstance(templates, dict):
    problems.append("templates")
else:
    for name in ("default", "cxx", "autotools", "cmake", "meson", "python"):
        if name not in templates:
            problems.append(f"templates.{name}")
show = get("packages", sysname) or {}
for name in ("hello", "bash", "coreutils", "clang", "binutils", "make"):
    if name not in show:
        problems.append(f"packages.{sysname}.{name}")
if problems:
    raise SystemExit("salidas ausentes: " + ", ".join(problems))
PY
    then
        ok "nix flake show --all-systems del flake publicado (packages/apps/devShells/checks/templates)"
    else
        bad "nix flake show del flake publicado sin las salidas esperadas"
    fi
else
    bad "nix flake show --all-systems $FLAKE_URL falló/timeout"
    tail -n 20 "$HOME/android-m15-flake-show.log" 2>/dev/null || true
fi

# Con build real: --no-build activa readOnlyMode en Nix y las fachadas
# perezosas (builtins.toFile de .drv) no se materializan; los checks son
# canarios de la cache firmada y se sustituyen sin compilar.
if timeout -k 15 300 nix flake check --no-write-lock-file "$FLAKE_URL" \
        > "$HOME/android-m15-flake-check.log" 2>&1; then
    ok "nix flake check del flake publicado (checks reales del sistema actual)"
else
    bad "nix flake check del flake publicado"
    tail -n 30 "$HOME/android-m15-flake-check.log" 2>/dev/null || true
fi

run_log="$HOME/android-m15-run-hello.log"
if timeout -k 15 240 nix run "$FLAKE_URL#hello" > "$run_log" 2>&1 \
        && grep -q 'Hello, world!' "$run_log"; then
    ok "nix run flake publicado #hello ejecuta: $(head -n 1 "$run_log")"
else
    bad "nix run $FLAKE_URL#hello falló o salida inesperada"
    tail -n 20 "$run_log" 2>/dev/null || true
fi

# nix flake init / new con el registro local (templates y termux) y plantilla
# predeterminada Android/Bionic; sin -t usa templates -> templates.default.
local_tpl_src="$PREFIX/nix/etc/current/termux-flake/templates"
[ -f "$local_tpl_src/default/flake.nix" ] \
    || local_tpl_src="$PREFIX/nix/etc/termux-flake/templates"
init_default="$HOME/android-m15-init-default"
rm -rf "$init_default"; mkdir -p "$init_default"
if (cd "$init_default" && timeout -k 10 60 nix flake init \
        > "$HOME/android-m15-init-default.log" 2>&1) \
        && [ -f "$init_default/flake.nix" ] \
        && [ -f "$local_tpl_src/default/flake.nix" ] \
        && cmp -s "$init_default/flake.nix" "$local_tpl_src/default/flake.nix"; then
    ok "nix flake init (sin -t) usa templates.default Android/Bionic del registro local"
else
    bad "nix flake init sin -t"
    tail -n 20 "$HOME/android-m15-init-default.log" 2>/dev/null || true
fi
new_default="$HOME/android-m15-new-default"
rm -rf "$new_default"
if timeout -k 10 60 nix flake new -t termux#default "$new_default" \
        > "$HOME/android-m15-new-default.log" 2>&1 \
        && [ -f "$new_default/flake.nix" ] \
        && [ -f "$local_tpl_src/default/flake.nix" ] \
        && cmp -s "$new_default/flake.nix" "$local_tpl_src/default/flake.nix"; then
    ok "nix flake new DIR -t termux#default (registro local)"
else
    bad "nix flake new -t termux#default"
    tail -n 20 "$HOME/android-m15-new-default.log" 2>/dev/null || true
fi
init_default_t="$HOME/android-m15-init-default-t"
rm -rf "$init_default_t"; mkdir -p "$init_default_t"
if (cd "$init_default_t" && timeout -k 10 60 nix flake init -t termux#default \
        > "$HOME/android-m15-init-default-t.log" 2>&1) \
        && [ -f "$init_default_t/flake.nix" ] \
        && [ -f "$local_tpl_src/default/flake.nix" ] \
        && cmp -s "$init_default_t/flake.nix" "$local_tpl_src/default/flake.nix"; then
    ok "nix flake init -t termux#default usa la plantilla local del registro"
else
    bad "nix flake init -t termux#default"
    tail -n 20 "$HOME/android-m15-init-default-t.log" 2>/dev/null || true
fi
init_cxx="$HOME/android-m15-init-cxx"
rm -rf "$init_cxx"; mkdir -p "$init_cxx"
if (cd "$init_cxx" && timeout -k 10 60 nix flake init -t termux#cxx \
        > "$HOME/android-m15-init-cxx.log" 2>&1) \
        && [ -f "$init_cxx/flake.nix" ] \
        && [ -f "$local_tpl_src/cxx/flake.nix" ] \
        && cmp -s "$init_cxx/flake.nix" "$local_tpl_src/cxx/flake.nix"; then
    ok "nix flake init -t termux#cxx (registro local)"
else
    bad "nix flake init -t termux#cxx"
    tail -n 20 "$HOME/android-m15-init-cxx.log" 2>/dev/null || true
fi

# termux-nix doctor sobre la instalación real (debe estar sana tras pkg update).
if ! termux-nix doctor --help >/dev/null 2>&1; then
    skip "termux-nix doctor no está en el bootstrap publicado (se valida en reconciliación/rama nueva)"
elif timeout -k 10 60 termux-nix doctor --no-scan-home --json \
        > "$HOME/android-m15-doctor.json" 2> "$HOME/android-m15-doctor.log"; then
    if python3 - "$HOME/android-m15-doctor.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("doctor no ok")
errors = [i for i in data.get("items", []) if i.get("status") == "error"]
if errors:
    raise SystemExit(f"errores: {errors[:3]}")
PY
    then
        ok "termux-nix doctor: registro, snapshot, stable y alternativas consistentes"
    else
        bad "termux-nix doctor reporta errores"
    fi
else
    bad "termux-nix doctor falló"
    tail -n 20 "$HOME/android-m15-doctor.log" 2>/dev/null || true
fi

# --------------------------------------------------------------- utilidades ---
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

# Prepara un proyecto con la plantilla TAL COMO SE ENTREGA (sin editar
# flake.nix). mode=local usa el registro local instalado por pkg update
# (inputs.termux.url = "flake:termux"); mode=remote fija el mismo input a la
# URL inmutable publicada con --override-input (sin tocar flake.nix), que es
# la forma portable de obtener un flake.lock sin rutas del dispositivo.
prep_template() {
    local tpl="$1" dir="$2" mode="${3:-local}"
    rm -rf "$dir"
    mkdir -p "$dir"
    local tpl_ref="$FLAKE_URL#$tpl"
    [ "$mode" = local ] && tpl_ref="termux#$tpl"
    if ! (cd "$dir" && timeout -k 10 120 nix flake init -t "$tpl_ref" \
            > "$dir.init.log" 2>&1); then
        bad "nix flake init -t $tpl_ref"
        tail -n 20 "$dir.init.log" 2>/dev/null || true
        return 1
    fi
    if [ ! -f "$dir/flake.nix" ]; then
        bad "nix flake init no creó $dir/flake.nix"
        return 1
    fi
    if ! python3 - "$dir/flake.nix" <<'PY'
import sys

text = open(sys.argv[1], encoding="utf-8").read()
if 'inputs.termux.url = "flake:termux";' not in text:
    raise SystemExit("la plantilla no usa el registro local flake:termux")
if 'inputs.nixpkgs.follows = "termux";' not in text:
    raise SystemExit("la plantilla no sigue nixpkgs -> termux (bashInteractive)")
if "/data/data/com.termux/files/usr/nix/etc/termux-flake" in text:
    raise SystemExit("la plantilla referencia la ruta absoluta obsoleta")
if ("android-m15-" + "termuxpkgs") in text or "path:../.." in text:
    raise SystemExit("la plantilla referencia una copia local prohibida")
PY
    then
        bad "plantilla $tpl inválida o modificada en $dir/flake.nix"
        return 1
    fi
    local lock_log="$dir.lock.log"
    if [ "$mode" = remote ]; then
        if ! (cd "$dir" && timeout -k 10 240 nix flake lock \
                --override-input termux "$FLAKE_URL" \
                > "$lock_log" 2>&1); then
            bad "nix flake lock remoto falló/timeout en $dir"
            tail -n 20 "$lock_log" 2>/dev/null || true
            return 1
        fi
    else
        if ! (cd "$dir" && timeout -k 10 120 nix flake metadata --json \
                --no-write-lock-file > "$dir.meta.json" 2> "$dir.meta.log") \
                || ! (cd "$dir" && timeout -k 10 240 nix flake lock \
                > "$lock_log" 2>&1); then
            bad "nix flake metadata/lock local falló/timeout en $dir"
            tail -n 20 "$dir.meta.log" "$lock_log" 2>/dev/null || true
            return 1
        fi
    fi
    if python3 - "$dir/flake.lock" "$FLAKE_URL" "$mode" <<'PY'
import json
import sys

raw = open(sys.argv[1], encoding="utf-8").read()
data = json.loads(raw)
mode = sys.argv[3]
root = data.get("nodes", {}).get(data.get("root", "root"), {}).get("inputs", {})
if "termux" not in root or "nixpkgs" not in root:
    raise SystemExit("flake.lock sin inputs termux/nixpkgs")
nodes = data.get("nodes", {})
node = nodes.get(root["termux"], {})
if node.get("original", {}).get("type") != "indirect" \
        or node.get("original", {}).get("id") != "termux":
    raise SystemExit("flake.lock original no es indirect termux")
if mode == "remote":
    if "tarball" not in raw or "https://" not in raw:
        raise SystemExit("flake.lock remoto sin input tarball+https")
    if "/data/data/com.termux/files/usr/nix/etc/termux-flake" in raw:
        raise SystemExit("flake.lock remoto con ruta local")
else:
    locked_path = str(node.get("locked", {}).get("path", ""))
    if not locked_path.endswith("/nix/etc/termux-flake"):
        raise SystemExit(f"flake.lock local sin ruta estable: {locked_path!r}")
if ("android-m15-" + "termuxpkgs") in raw:
    raise SystemExit("flake.lock referencia una copia local prohibida")
found = False
stack = [data]
while stack:
    cur = stack.pop()
    if isinstance(cur, dict):
        if "narHash" in cur:
            found = True
            break
        stack.extend(cur.values())
    elif isinstance(cur, list):
        stack.extend(cur)
if not found:
    raise SystemExit("flake.lock sin narHash")
# La plantilla no se editó para fijar el input remoto.
if 'inputs.termux.url = "flake:termux";' not in open(
        sys.argv[1].replace("flake.lock", "flake.nix"), encoding="utf-8").read():
    raise SystemExit("flake.nix fue editado durante la prueba")
PY
    then
        ok "plantilla $tpl ($mode): init sin editar + lock ($dir)"
    else
        bad "flake.lock de $tpl ($mode) inválido"
        return 1
    fi
    return 0
}

build_template() {
    local tpl="$1" dir="$2" bin_rel="$3" expected="$4" label="$5"
    local kind="${6:-elf}"
    local attr="${7:-default}"
    local mode="${8:-local}"
    prep_template "$tpl" "$dir" "$mode" || return 1
    local log="$HOME/android-m15-build-$tpl.log"
    local out_file="$HOME/android-m15-build-$tpl.out"
    [ "$attr" = "default" ] || {
        log="$HOME/android-m15-build-$tpl-$attr.log"
        out_file="$HOME/android-m15-build-$tpl-$attr.out"
    }
    local out='' attempt rc=0
    for attempt in 1 2; do
        : > "$out_file"
        timeout -k 15 600 nix build --no-link --print-out-paths \
            "path:$dir#${attr}" > "$out_file" 2> "$log"
        rc=$?
        if [ "$rc" -eq 0 ]; then
            out=$(cat "$out_file")
            break
        fi
        out=''
        if [ "$attempt" -eq 1 ] && grep -q 'signal 9 (Killed)' "$log" 2>/dev/null; then
            echo "aviso: builder de plantilla $tpl matado (señal 9); reintento único" >&2
            continue
        fi
        break
    done
    if [ -z "$out" ]; then
        bad "nix build plantilla $tpl ($label)"
        echo "diagnostico nix build $tpl attr=$attr rc=$rc (stderr=$(wc -c < "$log" 2>/dev/null || echo 0) bytes, stdout=$(wc -c < "$out_file" 2>/dev/null || echo 0) bytes)" >&2
        if [ "$rc" -ge 128 ]; then
            echo "diagnostico: exit $rc equivale a senal $((rc - 128)) (139=SIGSEGV, 137=SIGKILL)" >&2
        fi
        echo "--- stderr ($log) ---" >&2
        cat "$log" 2>&1 || true
        echo "--- fin stderr ---" >&2
        echo "--- stdout ($out_file) ---" >&2
        cat "$out_file" 2>&1 || true
        echo "--- fin stdout ---" >&2
        return 1
    fi
    if [ -z "$out" ] || [ ! -x "$out/$bin_rel" ]; then
        bad "nix build plantilla $tpl no produjo $out/$bin_rel"
        return 1
    fi
    if [ "$kind" = "elf" ]; then
        local magic magic_ok=0
        magic=$(od -An -tx1 -N4 "$out/$bin_rel" | tr -d ' \n' 2>/dev/null || true)
        [ "$magic" = "7f454c46" ] && magic_ok=1
        if [ "$magic_ok" != 1 ]; then
            bad "$label no es ELF (magic=$magic)"
            return 1
        fi
        run_elf_output "$label" "$out/$bin_rel" "$expected"
        check_elf "$label" "$out/$bin_rel"
    else
        # Apps interpretadas (p.ej. Python): el ejecutable es un wrapper con
        # bash/python del store, sin $PREFIX/lib ni shebang /usr/bin/env.
        if python3 - "$out/$bin_rel" "$PREFIX/lib" <<'PY'
import sys
data = open(sys.argv[1], "rb").read()
bad = sys.argv[2].encode()
if bad and bad in data:
    raise SystemExit(f"wrapper con ruta mutable prohibida: {bad.decode()}")
if b"nix/store/" not in data:
    raise SystemExit("wrapper sin rutas del store")
if data.startswith(b"#!/usr/bin/env"):
    raise SystemExit("wrapper con shebang /usr/bin/env")
PY
        then
            ok "$label wrapper con rutas del store y sin \$PREFIX/lib"
        else
            bad "$label wrapper inválido"
            return 1
        fi
        run_elf_output "$label" "$out/$bin_rel" "$expected"
    fi
    echo "$out" > "$dir.outpath"
    return 0
}

store_manifest() {
    python3 - "$PREFIX/nix/store" "$1" <<'PY'
import os
import sys
store, out = sys.argv[1], sys.argv[2]
names = sorted(os.listdir(store))
with open(out, "w", encoding="utf-8") as fh:
    fh.write("\n".join(names) + ("\n" if names else ""))
print(len(names))
PY
}

# -------------------------------------------------------- proyecto plantilla --
proj="$HOME/android-m15-project"
if build_template default "$proj" "bin/tp-c" "termuxpkgs-c-ok" "C/Bionic (plantilla default)"; then
    c_out=$(cat "$proj.outpath")
    if [ -f "$c_out/lib/libtpmsg.so" ]; then
        check_elf "tp-c/libtpmsg.so" "$c_out/bin/tp-c" "$c_out/lib/libtpmsg.so"
    else
        bad "plantilla default no instaló $c_out/lib/libtpmsg.so"
    fi
else
    bad "flujo principal de plantilla default falló; se continúa con el resto"
fi

# El primer build debió materializar el toolchain desde la cache firmada
# automáticamente y sin .deb en el store.
auto_resolve_log="$HOME/android-m15-autoresolve.log"
if python3 - "$catalog_json" "$PREFIX/nix/store" \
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

# devShell + print-dev-env del proyecto de plantilla (desde flake publicado).
dfile="$HOME/android-m15-devshell.log"
if timeout -k 15 300 nix develop "path:$proj" --command bash -c \
        'command -v mkdir >/dev/null && printf "M15_DEV_CC=%s\nM15_DEV_SYSROOT=%s\nM15_DEV_HOOK=%s\nM15_DEV_MKDIR=ok\nM15_DEV_SHELL=%s\n" "$CC" "$TERMUXPKGS_SYSROOT" "$shellHook" "$SHELL"' \
        > "$dfile" 2>&1 \
        && grep -q 'termux-mkShell-ok' "$dfile" \
        && grep -Eq 'M15_DEV_CC=.*nix/store/' "$dfile" \
        && grep -Eq 'M15_DEV_SYSROOT=.*nix/store/' "$dfile" \
        && grep -q 'M15_DEV_MKDIR=ok' "$dfile" \
        && grep -Eq 'M15_DEV_SHELL=.*nix/store/' "$dfile" \
        && ! grep -q "cannot find flake 'flake:nixpkgs'" "$dfile"; then
    ok "nix develop no interactivo (mkShell: bash del store, CC y sysroot, sin aviso nixpkgs)"
else
    bad "nix develop (mkShell) de la plantilla"
    tail -n 30 "$dfile" 2>/dev/null || true
fi

printdev_json="$HOME/android-m15-print-dev-env.json"
printdev_msg="$HOME/android-m15-print-dev-env-check.txt"
if timeout -k 10 120 nix print-dev-env --json "path:$proj" \
        > "$printdev_json" 2> "$HOME/android-m15-print-dev-env.log"; then
    if python3 - "$printdev_json" > "$printdev_msg" 2>&1 <<'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
variables = data.get("variables") or {}
if not isinstance(variables, dict):
    raise SystemExit("print-dev-env sin object variables")

def value(name):
    item = variables.get(name)
    if isinstance(item, dict):
        return str(item.get("value", ""))
    if item is None:
        return ""
    return str(item)

problems = []
for name in ("PATH", "CC", "LD_LIBRARY_PATH", "TERMUXPKGS_SYSROOT"):
    v = value(name)
    if "nix/store/" not in v:
        problems.append(f"{name} sin ruta del store ({v[:80]!r})")
# termuxpkgs.mkShell es una derivación propia (no stdenv de nixpkgs), así que
# print-dev-env puede no exponer bashFunctions; lo exigible son las variables
# del entorno con rutas del store.
if not variables:
    problems.append("variables vacías")
if problems:
    raise SystemExit("; ".join(problems))
print("print-dev-env --json válido: variables del entorno con rutas del store "
      f"({len(variables)} variables, {len(data.get('bashFunctions') or {})} funciones)")
PY
    then
        ok "$(cat "$printdev_msg")"
    else
        bad "nix print-dev-env --json sin variables/rutas del store esperadas ($(cat "$printdev_msg"))"
    fi
else
    bad "nix print-dev-env --json falló/timeout"
    tail -n 20 "$HOME/android-m15-print-dev-env.log" 2>/dev/null || true
fi

# Reutilización del store: repetir build/operación y comprobar mismo outPath,
# sin paths nuevos en el store, sin descargas y sin .deb nuevos.
if [ -n "${c_out:-}" ] && [ -d "$proj" ]; then
    before_store="$HOME/android-m15-store-before-reuse.txt"
    after_store="$HOME/android-m15-store-after-reuse.txt"
    store_manifest "$before_store" >/dev/null 2>&1 || true
    reuse_log="$HOME/android-m15-reuse.log"
    reuse_out=$(timeout -k 15 120 nix build --no-link --print-out-paths \
        "path:$proj#default" 2> "$reuse_log" || true)
    store_manifest "$after_store" >/dev/null 2>&1 || true
    reuse_ok=1
    [ "$reuse_out" = "$c_out" ] || reuse_ok=0
    if [ -s "$reuse_log" ] && grep -Eqi 'downloading|copying path' "$reuse_log"; then
        reuse_ok=0
        bad "build repetido intentó descargar/copiar paths (ver $reuse_log)"
    fi
    if ! cmp -s "$before_store" "$after_store"; then
        reuse_ok=0
        bad "build repetido añadió paths nuevos al store (manifiesto antes/después difiere)"
    fi
    if [ "$reuse_ok" = 1 ]; then
        ok "reutilización del store: mismo outPath ($reuse_out), store sin paths nuevos y sin descargas"
    elif [ "$reuse_out" != "$c_out" ]; then
        bad "build repetido devolvió otro outPath ($reuse_out != $c_out)"
    fi
    run_elf_output "tp-c (reutilizado)" "$c_out/bin/tp-c" "termuxpkgs-c-ok"
else
    skip "reutilización del store: no hubo outPath del build principal"
fi

# ------------------- conservación de proyectos + migración legacy ----------
legacy_proj="$HOME/android-m15-legacy-project"
rm -rf "$legacy_proj"; mkdir -p "$legacy_proj"
cat > "$legacy_proj/flake.nix" <<'EOF'
{
  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";
  outputs = { self, termux }:
    let
      system = termux.packages.x86_64-android;
    in {
      packages.${system}.default = system.hello;
    };
}
EOF
cat > "$legacy_proj/flake.lock" <<'EOF'
{"nodes":{"root":{"inputs":{"termux":"termux"}},"termux":{"locked":{"path":"/data/data/com.termux/files/usr/nix/etc/termux-flake","type":"path"}}},"root":"root","version":7}
EOF
proj_manifest_before="$HOME/android-m15-proj-before.sha256"
{
    [ -f "$proj/flake.nix" ] && sha256sum "$proj/flake.nix"
    [ -f "$proj/flake.lock" ] && sha256sum "$proj/flake.lock"
    sha256sum "$legacy_proj/flake.nix" "$legacy_proj/flake.lock"
} > "$proj_manifest_before"
legacy_lock_before=$(sha256sum "$legacy_proj/flake.lock" | awk '{print $1}')
if timeout -k 15 600 pkg update > "$HOME/android-m15-update2.log" 2>&1; then
    ok "segundo pkg update completa (idempotente)"
else
    bad "segundo pkg update falló/timeout"
    tail -n 20 "$HOME/android-m15-update2.log" 2>/dev/null || true
fi
if sha256sum -c "$proj_manifest_before" >/dev/null 2>&1; then
    ok "pkg update conserva flake.nix y flake.lock de proyectos existentes"
else
    bad "pkg update modificó proyectos/locks existentes"
    sha256sum -c "$proj_manifest_before" 2>&1 | tail -n 10 >&2 || true
fi
post_out=$(timeout -k 15 300 nix build --no-link --print-out-paths \
    "path:$proj#default" 2> "$HOME/android-m15-postsync-build.log" || true)
if [ -n "$post_out" ] && [ "$post_out" = "${c_out:-}" ] \
        && ! grep -Eqi 'downloading|copying path' "$HOME/android-m15-postsync-build.log"; then
    ok "proyecto local sigue construyendo tras pkg update (mismo outPath, sin descargas)"
else
    bad "proyecto local no reutiliza/reconstruye igual tras pkg update"
    tail -n 20 "$HOME/android-m15-postsync-build.log" 2>/dev/null || true
fi
# Doctor/reconcile reales sobre un proyecto legado en $HOME.
if timeout -k 15 120 termux-nix doctor --json \
        > "$HOME/android-m15-doctor-home.json" 2> "$HOME/android-m15-doctor-home.log"; then
    if python3 - "$HOME/android-m15-doctor-home.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
codes = [i.get("code") for i in data.get("items", [])]
for need in ("plantilla-obsoleta", "flake-lock-ruta-local"):
    if need not in codes:
        raise SystemExit(f"doctor sin {need}: {codes}")
PY
    then
        ok "termux-nix doctor detecta proyecto legado y lock con ruta local"
    else
        bad "termux-nix doctor no detectó el proyecto legado"
    fi
else
    bad "termux-nix doctor (scan HOME) falló"
    tail -n 20 "$HOME/android-m15-doctor-home.log" 2>/dev/null || true
fi
if timeout -k 15 120 termux-nix reconcile --json \
        > "$HOME/android-m15-reconcile-home.json" 2> "$HOME/android-m15-reconcile-home.log"; then
    if python3 - "$HOME/android-m15-reconcile-home.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("reconcile no ok")
fixed = [i.get("code") for i in data.get("items", []) if i.get("status") == "fixed"]
if "plantilla-obsoleta" not in fixed:
    raise SystemExit(f"reconcile no migró la plantilla legada: {fixed}")
PY
    then
        ok "termux-nix reconcile migra proyecto legado"
    else
        bad "termux-nix reconcile no migró el proyecto legado"
    fi
else
    bad "termux-nix reconcile --fix (HOME) falló"
    tail -n 20 "$HOME/android-m15-reconcile-home.log" 2>/dev/null || true
fi
if grep -q 'inputs.termux.url = "flake:termux";' "$legacy_proj/flake.nix" \
        && grep -q 'inputs.nixpkgs.follows = "termux";' "$legacy_proj/flake.nix" \
        && grep -q 'outputs = { self, termux, nixpkgs }:' "$legacy_proj/flake.nix" \
        && [ -f "$legacy_proj/flake.nix.termux-nix.bak" ] \
        && [ "$(sha256sum "$legacy_proj/flake.lock" | awk '{print $1}')" = "$legacy_lock_before" ]; then
    ok "reconcile conserva lock histórico y backup, y actualiza flake.nix legado"
else
    bad "reconcile no dejó el proyecto legado en el estado esperado"
    sed -n '1,20p' "$legacy_proj/flake.nix" 2>/dev/null >&2 || true
fi

# Proyecto remoto con lock inmutable, plantilla sin editar (override-input).
remote_proj="$HOME/android-m15-project-remote"
if prep_template default "$remote_proj" remote \
        && timeout -k 15 300 nix build --no-link --print-out-paths \
            "path:$remote_proj#default" > "$HOME/android-m15-remote.out" 2> "$HOME/android-m15-remote.log"; then
    remote_out=$(cat "$HOME/android-m15-remote.out")
    if [ -x "$remote_out/bin/tp-c" ] \
            && env -u LD_LIBRARY_PATH "$remote_out/bin/tp-c" 2>&1 | grep -q termuxpkgs-c-ok; then
        ok "plantilla remota inmutable (flake.lock tarball+https, sin editar flake.nix) ejecuta"
    else
        bad "plantilla remota inmutable no produjo binario ejecutable ($remote_out)"
    fi
else
    bad "plantilla remota inmutable no construye"
    tail -n 30 "$HOME/android-m15-remote.log" 2>/dev/null || true
fi

# ---------------------------------------------------------------- C++ real ----
if catalog_has "libc++"; then
    build_template cxx "$HOME/android-m15-cxx" "bin/tp-cxx" \
        "termuxpkgs-cxx-ok" "C++/libc++ (plantilla cxx)" \
        || true
else
    skip "C++: libc++ ausente del catálogo publicado; no validado"
fi

# ------------------------------------------------- Autoconf/Automake real ----
autotools_missing=""
for tool in autoconf automake m4 perl; do
    catalog_has "$tool" || autotools_missing="$autotools_missing $tool"
done
if [ -z "$autotools_missing" ]; then
    build_template autotools "$HOME/android-m15-autotools" \
        "bin/tp-autotools" "termuxpkgs-configure-ok" \
        "Autoconf/Automake (autoreconf -fi + ./configure + make install)" \
        || true
else
    skip "Autoconf/Automake: faltan del catálogo publicado:$autotools_missing"
fi

# ---------------------------------------------------------------- CMake ------
if catalog_has "cmake"; then
    build_template cmake "$HOME/android-m15-cmake" \
        "bin/tp-cmake" "termuxpkgs-cmake-ok" "CMake (plantilla cmake)" \
        || true
else
    skip "CMake: paquete cmake ausente del catálogo publicado; plantilla publicada y lista para cuando se publique"
fi

# ------------------------------------------------------------ Meson/Ninja -----
if ! catalog_has "ninja"; then
    skip "Meson/Ninja: ninja ausente del catálogo publicado; no validado"
elif catalog_has "meson"; then
    build_template meson "$HOME/android-m15-meson" \
        "bin/tp-meson" "termuxpkgs-meson-ok" "Meson/Ninja (meson del catálogo)" \
        || true
elif ! catalog_has "python"; then
    skip "Meson/Ninja: python ausente del catálogo publicado; receta meson no evaluable (meson no está en termux-main APT)"
else
    skip "Meson/Ninja: paquete meson ausente del flake publicado (no está en termux-main APT); se valida la receta reproducible termuxpkgs.recipes.meson (sdist PyPI 1.12.1, sha256 fijado, python del catálogo)"
    build_template meson "$HOME/android-m15-meson" \
        "bin/tp-meson" "termuxpkgs-meson-ok" \
        "Meson/Ninja (receta termuxpkgs recipes.meson 1.12.1, pin sha256; no paquete del catálogo APT)" \
        || true
fi

# ---------------------------------------------------------------- Python -----
if catalog_has "python"; then
    if build_template python "$HOME/android-m15-python" \
            "bin/tp-python" "termuxpkgs-python-ok" \
            "Python (plantilla python, buildPythonApplication)" script; then
        py_out=$(cat "$HOME/android-m15-python.outpath")
        ln -sf "$py_out/bin/tp-python" "$HOME/android-m15-python-link"
        run_elf_output "Python (wrapper por symlink)" \
            "$HOME/android-m15-python-link" "termuxpkgs-python-ok"
    fi
else
    skip "Python: python ausente del catálogo publicado; no validado"
fi

# ------------------------------------------------------------- Rust/Cargo ---
# rust y rust-std-* son paquetes separados en Termux; la plantilla fusiona
# ambos en un sysroot del store y compila Cargo offline con crate vendorizada.
std_pkg="rust-std-aarch64-linux-android"
[ "$arch" = "x86_64" ] && std_pkg="rust-std-x86-64-linux-android"
if catalog_has "rust" && catalog_has "$std_pkg"; then
    build_template rust "$HOME/android-m15-rust" \
        "bin/tp-rust" "termuxpkgs-rust-ok" \
        "Rust/Cargo (plantilla rust, crate cfg-if 1.0.5 vendorizada, sysroot rust+$std_pkg)" \
        elf || true
elif ! catalog_has "rust"; then
    skip "Rust/Cargo: paquete rust ausente del catálogo publicado; no validado"
else
    skip "Rust/Cargo: $std_pkg ausente del catálogo publicado; rustc sin std no validado"
fi

# ----------------------------------------------------------------- Go --------
if catalog_has "golang"; then
    build_template go "$HOME/android-m15-go" \
        "bin/tp-go" "termuxpkgs-go-ok" \
        "Go (plantilla go, módulo github.com/google/uuid v1.6.0 vendorizado)" \
        elf || true
else
    skip "Go: paquete golang ausente del catálogo publicado; no validado"
fi

# ------------------------------------------------------------- Node.js -------
if catalog_has "nodejs"; then
    build_template node "$HOME/android-m15-node" \
        "bin/tp-node" "termuxpkgs-node-ok" \
        "Node.js (plantilla node, dependencia npm ms 2.1.3 vendorizada y package-lock fijado)" \
        script || true
else
    skip "Node.js: paquete nodejs ausente del catálogo publicado; no validado"
fi
if catalog_has "npm"; then
    npm_log="$HOME/android-m15-npm-build.log"
    npm_out=""
    if npm_out=$(timeout -k 15 300 nix build --no-link --no-write-lock-file \
            --print-out-paths "$FLAKE_URL#npm" 2> "$npm_log"); then
        npm_out=$(printf '%s\n' "$npm_out" | grep -E '/nix/store/[0-9a-z]{32}-' | tail -n 1 | tr -d '\r')
        printf '%s\n' "$npm_out" > "$HOME/android-m15-npm-build.out"
        ok "nix build flake publicado #npm -> $npm_out"
    else
        bad "nix build flake publicado #npm"
        tail -n 20 "$npm_log" 2>/dev/null || true
        npm_out=""
    fi
    npm_node_log="$HOME/android-m15-npm-node-build.log"
    npm_node_out=""
    if [ -n "$npm_out" ] && npm_node_out=$(timeout -k 15 300 nix build --no-link \
            --no-write-lock-file --print-out-paths "$FLAKE_URL#nodejs" \
            2> "$npm_node_log"); then
        npm_node_out=$(printf '%s\n' "$npm_node_out" | grep -E '/nix/store/[0-9a-z]{32}-' | tail -n 1 | tr -d '\r')
        printf '%s\n' "$npm_node_out" > "$HOME/android-m15-npm-node-build.out"
        ok "nix build flake publicado #nodejs -> $npm_node_out"
    else
        [ -n "$npm_out" ] && {
            bad "nix build flake publicado #nodejs (dependencia de npm)"
            tail -n 20 "$npm_node_log" 2>/dev/null || true
        }
        npm_node_out=""
    fi
    if [ -n "$npm_out" ] && [ -n "$npm_node_out" ] \
            && { [ -x "$npm_out/bin/npm" ] || [ -L "$npm_out/bin/npm" ]; } \
            && { [ -x "$npm_node_out/bin/node" ] || [ -L "$npm_node_out/bin/node" ]; }; then
        npm_home="$HOME/android-m15-npm-home"
        npm_tmp="$npm_home/tmp"
        mkdir -p "$npm_home/proj" "$npm_tmp"
        # node del catálogo es un binario S1 con NEEDED a sus deps (c-ares,
        # libc++, etc.): hay que darle el cierre en LD_LIBRARY_PATH, igual que
        # hace el wrapper tp-node de la plantilla.
        npm_ld_path=""
        npm_node_paths=$(timeout 60 nix path-info -R "$npm_node_out" 2>/dev/null \
            || timeout 60 nix-store -qR "$npm_node_out" 2>/dev/null || true)
        for p in $npm_node_paths; do
            if [ -d "$p/lib" ]; then
                npm_ld_path="${npm_ld_path:+$npm_ld_path:}$p/lib"
            fi
        done
        npm_ver_out="$HOME/android-m15-npm-version.out"
        npm_ver_rc=0
        timeout 120 env -i HOME="$npm_home" TMPDIR="$npm_tmp" \
            PATH="$npm_node_out/bin:$npm_out/bin:/system/bin" \
            LD_LIBRARY_PATH="$npm_ld_path" \
            "$npm_out/bin/npm" --version > "$npm_ver_out" 2>&1 || npm_ver_rc=$?
        if [ "$npm_ver_rc" -eq 0 ] \
                && grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+' "$npm_ver_out"; then
            ok "npm del flake publicado ejecuta --version: $(head -n 1 "$npm_ver_out")"
        else
            bad "npm del flake publicado no ejecutó --version (rc=$npm_ver_rc)"
            tail -n 10 "$npm_ver_out" 2>/dev/null || true
        fi
        # Instalación offline real con el tarball vendorizado del flake
        # publicado (sin red): resuelve la dependencia ms 2.1.3 y la ejecuta
        # con node del catálogo.
        ms_tgz="$npm_home/ms-2.1.3.tgz"
        if python3 - "$flake_src/templates/node/vendor/ms-2.1.3.tgz.b64" "$ms_tgz" <<'PY'
import base64, pathlib, sys
src = pathlib.Path(sys.argv[1])
dst = pathlib.Path(sys.argv[2])
dst.write_bytes(base64.b64decode(src.read_text(encoding="ascii").strip()))
PY
        then
            cat > "$npm_home/proj/package.json" <<'JSON'
{ "name": "m15-npm-offline", "version": "1.0.0", "private": true }
JSON
            cat > "$npm_home/proj/check.js" <<'JS'
const ms = require("ms");
if (ms("2h") !== 7200000) { console.error("ms inesperado"); process.exit(1); }
console.log("npm-ms-ok");
JS
            npm_install_rc=0
            (cd "$npm_home/proj" && timeout 180 env -i HOME="$npm_home" \
                TMPDIR="$npm_tmp" \
                PATH="$npm_node_out/bin:$npm_out/bin:/system/bin" \
                LD_LIBRARY_PATH="$npm_ld_path" \
                "$npm_out/bin/npm" install --offline --no-audit --no-fund \
                --cache "$npm_home/npm-cache" "$ms_tgz" \
                > "$HOME/android-m15-npm-install.log" 2>&1) || npm_install_rc=$?
            if [ "$npm_install_rc" -eq 0 ] \
                    && (cd "$npm_home/proj" && timeout 60 env -i HOME="$npm_home" \
                        TMPDIR="$npm_tmp" \
                        PATH="$npm_node_out/bin:$npm_out/bin:/system/bin" \
                        LD_LIBRARY_PATH="$npm_ld_path" \
                        "$npm_node_out/bin/node" check.js \
                        > "$HOME/android-m15-npm-check.log" 2>&1) \
                    && grep -q '^npm-ms-ok$' "$HOME/android-m15-npm-check.log"; then
                ok "npm del flake publicado instaló ms 2.1.3 offline y ejecutó con node (npm-ms-ok)"
            else
                bad "npm del flake publicado no completó la instalación offline de ms 2.1.3 (rc=${npm_install_rc})"
                tail -n 20 "$HOME/android-m15-npm-install.log" 2>/dev/null || true
            fi
        else
            bad "no se pudo decodificar el tarball vendorizado ms-2.1.3.tgz.b64 del flake publicado"
        fi
    else
        [ -n "$npm_out" ] && skip "npm del flake publicado: falta bin/npm o dependencia nodejs no construida"
    fi
else
    skip "Node.js/npm: paquete npm ausente del flake publicado (mismatch en catalog.tsv; nodejs>=25.3 no bundlea npm); validado node con package.json/package-lock.json y ms 2.1.3 vendorizado"
fi

# ------------------------------------------------------------- Java/OpenJDK --
if catalog_has "openjdk-21" || catalog_has "openjdk-17"; then
    build_template java "$HOME/android-m15-java" \
        "bin/tp-java" "termuxpkgs-java-ok" \
        "Java/OpenJDK (plantilla java, javac+jar+java)" script || true
    if catalog_has "openjdk-17" && catalog_has "openjdk-21"; then
        build_template java "$HOME/android-m15-java17" \
            "bin/tp-java" "termuxpkgs-java-ok" \
            "Java/OpenJDK 17 (variante openjdk17 de la plantilla java)" \
            script openjdk17 || true
    fi
else
    skip "Java/OpenJDK: openjdk-17/openjdk-21 ausentes del catálogo publicado; no validado"
fi

# ------------------------------------------ Vim + alternatives + nix shell ----
vim_alt_clean() { # enlaces de vim ausentes tras remove/rollback
    local b bad=0
    for b in vim ex view vimdiff vimtutor; do
        if [ -e "$PREFIX/bin/$b" ] || [ -L "$PREFIX/bin/$b" ]; then
            echo "queda $PREFIX/bin/$b tras retirar vim" >&2
            bad=1
        fi
    done
    if [ -e "$PREFIX/etc/alternatives/vim" ] || [ -L "$PREFIX/etc/alternatives/vim" ]; then
        echo "queda $PREFIX/etc/alternatives/vim tras retirar vim" >&2
        bad=1
    fi
    return "$bad"
}
if catalog_has "vim"; then
    vim_log="$HOME/android-m15-vim.log"
    vim_ok=1
    if timeout -k 15 300 pkg install vim > "$vim_log" 2>&1; then
        if command -v vim >/dev/null 2>&1 \
                && timeout 120 vim --version > "$HOME/android-m15-vim-version.log" 2>&1 \
                && grep -qi '^VIM' "$HOME/android-m15-vim-version.log"; then
            ok "pkg install vim: vim --version responde ($(head -n 1 "$HOME/android-m15-vim-version.log"))"
        else
            bad "pkg install vim no dejó vim ejecutable"
            vim_ok=0
        fi
        if [ "$vim_ok" = 1 ]; then
            vim_missing=""
            for b in vim ex view vimdiff vimtutor; do
                if [ ! -L "$PREFIX/bin/$b" ] || [ ! -x "$PREFIX/bin/$b" ]; then
                    vim_missing="$vim_missing $b"
                fi
            done
            if [ -z "$vim_missing" ]; then
                ok "alternatives: maestros principales/secundarios enlazados (vim/ex/view/vimdiff/vimtutor)"
            else
                bad "alternatives: faltan enlaces$vim_missing"
            fi
            if timeout 60 ex --version > "$HOME/android-m15-ex-version.log" 2>&1 \
                    && grep -qi '^VIM' "$HOME/android-m15-ex-version.log"; then
                ok "alternatives: ejecutable secundario ex --version responde"
            else
                bad "alternatives: ex no disponible tras pkg install vim"
            fi
            alt_missing=""
            for m in vim ex view vimdiff vimtutor editor vi; do
                if ! timeout 60 update-alternatives --query "$m" \
                        > "$HOME/android-m15-alt-$m.log" 2>&1; then
                    alt_missing="$alt_missing $m"
                fi
            done
            if [ -z "$alt_missing" ] \
                    && grep -q '^Name: vim$' "$HOME/android-m15-alt-vim.log" \
                    && grep -q '^Name: ex$' "$HOME/android-m15-alt-ex.log"; then
                ok "alternatives: --query responde para vim/ex/view/vimdiff/vimtutor/editor/vi"
            else
                bad "alternatives: --query falló para:$alt_missing"
            fi
            if grep -q 'vi\.1\.gz' "$HOME/android-m15-alt-vi.log" \
                    && grep -q 'editor\.1\.gz' "$HOME/android-m15-alt-editor.log" \
                    && [ -e "$PREFIX/share/man/man1/vi.1.gz" ] \
                    && [ -e "$PREFIX/share/man/man1/editor.1.gz" ]; then
                ok "alternatives: esclavos de man (vi.1.gz/editor.1.gz) registrados y resolubles"
            else
                bad "alternatives: esclavos de man ausentes o sin resolver"
            fi
            vim_test="$HOME/android-m15-vim-edit.txt"
            rm -f "$vim_test"
            if timeout 120 vim -Nu NONE -Es \
                    -c 'call setline(1, "hola-nix")' -c 'wq' "$vim_test" \
                    >/dev/null 2>&1 && grep -q 'hola-nix' "$vim_test"; then
                ok "vim edita un archivo real (hola-nix)"
            else
                bad "vim no pudo editar un archivo real"
            fi
            # Reconciliación real: romper enlaces gestionados y repararlos.
            rm -f "$PREFIX/bin/view" "$PREFIX/etc/alternatives/ex"
            hash -r
            doctor_rc=0
            timeout -k 10 60 termux-nix doctor --no-scan-home --json \
                    > "$HOME/android-m15-doctor-broken.json" \
                    2> "$HOME/android-m15-doctor-broken.log" || doctor_rc=$?
            if python3 - "$HOME/android-m15-doctor-broken.json" "$doctor_rc" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
rc = int(sys.argv[2])
codes = [i.get("code") for i in data.get("items", [])]
if "alternatives-enlaces" not in codes:
    raise SystemExit(f"doctor no detectó alternatives-enlaces: {codes}")
if rc == 0 or data.get("ok") is not False:
    raise SystemExit(f"doctor no marcó error con enlaces alternatives rotos: rc={rc} ok={data.get('ok')!r}")
PY
            then
                ok "termux-nix doctor detecta enlaces de alternatives rotos (diagnóstico con error)"
            else
                bad "termux-nix doctor no reportó alternatives-enlaces con error"
                tail -n 20 "$HOME/android-m15-doctor-broken.log" 2>/dev/null || true
            fi
            if timeout -k 10 60 termux-nix reconcile --json \
                    > "$HOME/android-m15-reconcile.json" 2> "$HOME/android-m15-reconcile.log"; then
                if python3 - "$HOME/android-m15-reconcile.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data.get("ok"):
    raise SystemExit("reconcile no ok")
fixed = [i.get("code") for i in data.get("items", []) if i.get("status") == "fixed"]
if "alternatives-enlaces" not in fixed:
    raise SystemExit(f"reconcile no reparó alternatives-enlaces: {fixed}")
PY
                then
                    ok "termux-nix reconcile repara enlaces de alternatives"
                else
                    bad "termux-nix reconcile no reparó alternatives-enlaces"
                fi
            else
                bad "termux-nix reconcile falló"
                tail -n 20 "$HOME/android-m15-reconcile.log" 2>/dev/null || true
            fi
            if [ -L "$PREFIX/bin/view" ] && [ -L "$PREFIX/etc/alternatives/ex" ] \
                    && timeout 60 ex --version >/dev/null 2>&1; then
                ok "reconcile restaura view/ex y ex vuelve a ejecutar"
            else
                bad "reconcile no restauró los enlaces view/ex"
            fi
            if timeout -k 10 60 termux-nix reconcile --json \
                    > "$HOME/android-m15-reconcile2.json" 2> "$HOME/android-m15-reconcile2.log" \
                    && python3 - "$HOME/android-m15-reconcile2.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
fixed = [i for i in data.get("items", []) if i.get("status") == "fixed"]
if fixed:
    raise SystemExit(f"segunda reconciliación no idempotente: {fixed[:3]}")
PY
            then
                ok "termux-nix reconcile es idempotente tras reparar"
            else
                bad "segunda pasada de termux-nix reconcile no idempotente"
                tail -n 20 "$HOME/android-m15-reconcile2.log" 2>/dev/null || true
            fi
        fi
    else
        bad "pkg install vim falló/timeout"
        tail -n 20 "$vim_log" 2>/dev/null || true
        vim_ok=0
    fi
    if [ "$vim_ok" = 1 ]; then
        # Rollback de la instalación: debe retirar vim y limpiar alternatives.
        if timeout -k 15 300 pkg rollback \
                > "$HOME/android-m15-vim-rollback.log" 2>&1; then
            hash -r
            if ! command -v vim >/dev/null 2>&1 && vim_alt_clean; then
                ok "pkg rollback retira vim y limpia enlaces/alternatives"
            else
                bad "pkg rollback dejó vim o enlaces en alternatives"
                command -v vim 2>/dev/null || true
                tail -n 20 "$HOME/android-m15-vim-rollback.log" 2>/dev/null || true
            fi
        else
            bad "pkg rollback tras instalar vim falló/timeout"
            tail -n 20 "$HOME/android-m15-vim-rollback.log" 2>/dev/null || true
        fi
        # Reinstalar y eliminar: comprobar que la limpieza de alternatives funciona.
        if timeout -k 15 300 pkg install vim \
                > "$HOME/android-m15-vim-reinstall.log" 2>&1 \
                && timeout 120 vim --version >/dev/null 2>&1; then
            ok "pkg install vim tras rollback restaura vim ejecutable"
            if timeout -k 15 300 pkg remove vim \
                    > "$HOME/android-m15-vim-remove.log" 2>&1; then
                hash -r
                if vim_alt_clean; then
                    ok "pkg remove vim limpia enlaces y alternatives"
                else
                    bad "pkg remove vim dejó enlaces o alternatives"
                    tail -n 20 "$HOME/android-m15-vim-remove.log" 2>/dev/null || true
                fi
            else
                bad "pkg remove vim falló/timeout"
                tail -n 20 "$HOME/android-m15-vim-remove.log" 2>/dev/null || true
            fi
        else
            bad "pkg install vim tras rollback no restauró vim"
            tail -n 20 "$HOME/android-m15-vim-reinstall.log" 2>/dev/null || true
        fi
    else
        timeout -k 15 180 pkg remove vim >> "$vim_log" 2>&1 || true
    fi
    # La derivación reparada debe sustituirse de la cache firmada sin build
    # local (--max-jobs 0): evita copiar ~35 MB en cada dispositivo.
    vim_repair_log="$HOME/android-m15-vim-repair-cache.log"
    if vim_repair_out=$(timeout -k 15 240 nix build --max-jobs 0 --no-link \
            --print-out-paths termux#vim 2> "$vim_repair_log"); then
        if [ -x "$vim_repair_out/bin/vim" ] \
                && [ -z "$(python3 - "$vim_repair_out/bin" <<'PY'
import os, sys
root = sys.argv[1]
bad = []
for name in sorted(os.listdir(root)):
    p = os.path.join(root, name)
    if os.path.islink(p) and not os.path.exists(p):
        bad.append(name)
print(" ".join(bad))
PY
)" ] \
                && timeout 120 "$vim_repair_out/bin/vim" --version >/dev/null 2>&1; then
            ok "nix build --max-jobs 0 termux#vim se sustituye de la cache firmada (sin copia local)"
        else
            bad "termux#vim de la cache no ejecuta o tiene enlaces colgantes ($vim_repair_out)"
        fi
    else
        bad "nix build --max-jobs 0 termux#vim no está en la cache firmada (o falló)"
        tail -n 20 "$vim_repair_log" 2>/dev/null || true
    fi
    # nix profile add termux#vim (envoltorio sin enlaces colgantes).
    # El log se conserva completo para verificar si los avisos de buildenv
    # desaparecen o solo se permite ejecutar vim pese a ellos.
    vim_prof_log="$HOME/android-m15-vim-profile.log"
    if timeout -k 15 300 nix profile add termux#vim > "$vim_prof_log" 2>&1; then
        if command -v vim >/dev/null 2>&1 \
                && timeout 120 vim --version >/dev/null 2>&1 \
                && ! grep -Eqi 'dangling symlink' "$vim_prof_log"; then
            ok "nix profile add termux#vim activa vim sin avisos de enlace colgante"
        else
            if grep -Eqi 'dangling symlink' "$vim_prof_log"; then
                bad "nix profile add termux#vim aún muestra avisos de enlace colgante (ver $vim_prof_log)"
            else
                bad "nix profile add termux#vim dejó vim ausente o no ejecutable"
            fi
            tail -n 30 "$vim_prof_log" 2>/dev/null || true
        fi
        if timeout -k 15 180 nix profile remove vim >> "$vim_prof_log" 2>&1 || true; then :; fi
    else
        bad "nix profile add termux#vim falló/timeout"
        tail -n 30 "$vim_prof_log" 2>/dev/null || true
    fi
    # Standalone: nix run y nix shell no dependen del perfil activado.
    if timeout -k 15 240 nix run termux#vim -- --version \
            > "$HOME/android-m15-vim-run.log" 2>&1 \
            && grep -qi '^VIM' "$HOME/android-m15-vim-run.log"; then
        ok "nix run termux#vim -- --version ejecuta ($(head -n 1 "$HOME/android-m15-vim-run.log"))"
    else
        bad "nix run termux#vim -- --version falló"
        tail -n 20 "$HOME/android-m15-vim-run.log" 2>/dev/null || true
    fi
    if timeout -k 15 240 nix shell termux#vim --command vim --version \
            > "$HOME/android-m15-vim-shell.log" 2>&1 \
            && grep -qi '^VIM' "$HOME/android-m15-vim-shell.log"; then
        ok "nix shell termux#vim --command vim --version ejecuta"
    else
        bad "nix shell termux#vim --command vim --version falló"
        tail -n 20 "$HOME/android-m15-vim-shell.log" 2>/dev/null || true
    fi
else
    skip "Vim: paquete vim ausente del catálogo publicado"
fi

# ------------------------------------------------------- chequeo final .deb --
if python3 - "$PREFIX/nix/store" "$HOME/android-m15-debs-before.txt" \
        > "$HOME/android-m15-debs-final.log" 2>&1 <<'PY'
import os
import sys

store, before_path = sys.argv[1], sys.argv[2]
before = set()
if os.path.isfile(before_path):
    before = {l for l in open(before_path, encoding="utf-8").read().splitlines() if l}
new_debs = sorted(n for n in os.listdir(store)
                  if n.endswith(".deb") and n not in before)
if new_debs:
    raise SystemExit("aparecieron .deb nuevos en el store: " + ", ".join(new_debs[:5]))
print("sin .deb nuevos en el store durante el flujo publicado")
PY
then
    ok "$(cat "$HOME/android-m15-debs-final.log")"
else
    bad "el flujo materializó .deb nuevos ($(cat "$HOME/android-m15-debs-final.log"))"
fi

echo "== resumen M15: FAILS=$FAIL"
finish
