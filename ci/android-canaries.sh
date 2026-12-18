#!/data/data/com.termux/files/usr/bin/bash
# M20: canarios ejecutables/funcionales del catálogo publicado en AVD x86_64.
#
# Materializa desde el flake/cache publicados (registro `termux` del bootstrap
# normal; sin reconstruir el catálogo y con --max-jobs 0 para impedir builds
# locales) un subconjunto representativo de canarios reales de
# catalog/canaries.json y emite un manifiesto de evidencia compatible con
# scripts/validate-catalog.py --evidence:
#   $HOME/android-canaries-evidence.json
#   $HOME/android-canaries-logs/<pkg>.log
#
# Selección final (22 canarios, 2-3 por familia, 8 familias):
#   bibliotecas: libiconv, openssl, zlib
#   cli: hello, jq, git
#   compiladores: clang, cmake, ninja
#   editores: nano, vim, neovim
#   lenguajes: python, nodejs, openjdk-21
#   multimedia: ffmpeg, mpv
#   red: curl, wget, openssh
#   shells: bash, zsh
# Motivo: cubre las 8 familias con los binarios/consumidores más
# representativos y verificables offline en AVD; excluye coreutils/ripgrep
# (dependencias y canarios ya cubiertos por m15/s2), emacs/npm/openjdk-17/
# golang/rust (M15 valida plantillas y el presupuesto del primer run se
# reserva a la ejecución real de las familias). La lista se valida contra
# catalog/canaries.json copiado al AVD ($HOME/canaries.json).
#
# Por canario:
#   - `nix eval --raw termux#<attr>.outPath` obtiene el outPath publicado
#     esperado; `nix build --no-link --no-write-lock-file --max-jobs 0
#     --print-out-paths termux#<attr>` materializa SOLO por sustitución de la
#     cache firmada. Se exige outPath no vacío, dentro del store, igual al
#     esperado y existente como directorio; si no, FAIL cerrado (nunca PASS).
#   - `executable`: ejecución real del binario/consumidor en `env -i` con
#     HOME/TMPDIR temporales, PATH acotado al output+$PREFIX+/system/bin y
#     LD_LIBRARY_PATH al cierre del output; rc=0 + salida esperada. Para
#     bibliotecas se carga el `.so` del output con un consumidor Python
#     (ctypes), se verifica en /proc/self/maps que la biblioteca real quedó
#     mapeada y se captura `LD_DEBUG=libs` en el log; no se da PASS de una
#     biblioteca sin carga/uso real.
#   - `functional`: operación representativa rc=0 (digest/roundtrip, edición
#     headless, compilación/ejecución C, configure+build, HTTP loopback
#     offline, ssh-keygen/ssh -G, WAV+mpv null, etc.). Si no hay operación
#     headless aplicable (p. ej. nano) se registra `skip` honesto. Un
#     functional PASS solo se emite si executable también es PASS.
#   - Los fallos de build/ejecución se registran `fail` honestos y el script
#     termina con exit=FAILS; no se inventa evidencia.
#
# Salida: PASS/FAIL/SKIP por canario y tipo, "RESULTADO: FAILS=N"; exit=FAILS.
# Variables: CANARIES_RUN (o GITHUB_RUN_ID), CANARIES_DATE (default fecha UTC),
#   CANARIES_REGISTRY (default $HOME/canaries.json), CANARIES_KEEP_WORK=1,
#   RELEASE_TAG/RELEASE_REPO/BOOTSTRAP_* (para android-full.sh --install-only).
# Modos auxiliares offline (tests): --list-canaries, --render-manifest.
set -uo pipefail

# familia|nombre|attr|tipo
CANARY_SPECS=(
  "bibliotecas|libiconv|libiconv|library"
  "bibliotecas|openssl|openssl|library"
  "bibliotecas|zlib|zlib|library"
  "cli|hello|hello|binary"
  "cli|jq|jq|binary"
  "cli|git|git|binary"
  "compiladores|clang|clang|binary"
  "compiladores|cmake|cmake|binary"
  "compiladores|ninja|ninja|binary"
  "editores|nano|nano|binary"
  "editores|vim|vim|binary"
  "editores|neovim|neovim|binary"
  "lenguajes|python|python|binary"
  "lenguajes|nodejs|nodejs|binary"
  "lenguajes|openjdk-21|openjdk-21|binary"
  "multimedia|ffmpeg|ffmpeg|binary"
  "multimedia|mpv|mpv|binary"
  "red|curl|curl|binary"
  "red|wget|wget|binary"
  "red|openssh|openssh|binary"
  "shells|bash|bash|binary"
  "shells|zsh|zsh|binary"
)

render_manifest() { # records out run date arch [store]
    local records=$1 out=$2 run_id=$3 run_date=$4 arch=$5 store=${6:-}
    local py="${PYBIN:-python3}"
    "$py" - "$records" "$out" "$run_id" "$run_date" "$arch" "$store" <<'PY'
import json
import os
import posixpath
import re
import sys
from pathlib import Path


def die(msg):
    raise SystemExit(f"android-canaries: manifiesto fail-closed: {msg}")


records, out_path, run_id, run_date, arch, store = sys.argv[1:7]
run_id = run_id.strip()
run_date = run_date.strip()
arch = arch.strip()
if not run_id:
    die("run vacío")
if not run_date:
    die("date vacío")
if arch not in ("x86_64", "aarch64"):
    die(f"arch inválida: {arch!r}")
store = (store.strip() or os.environ.get("CANARIES_STORE", "").strip()
         or "/data/data/com.termux/files/usr/nix/store")
store = store.rstrip("/")
if not store.startswith("/") or store == "/":
    die(f"store configurado inválido: {store!r}")
store_prefix = store + "/"
STORE_PATH_RE = re.compile(r"^[0-9a-z]{32}-[^/]+$")


def valid_store_path(value):
    if not isinstance(value, str) or not value:
        return False
    if value != posixpath.normpath(value):
        return False
    if not value.startswith(store_prefix):
        return False
    tail = value[len(store_prefix):]
    if "/" in tail:
        return False
    return bool(STORE_PATH_RE.fullmatch(tail))


allowed_status = {"pass", "fail", "skip"}
allowed_kinds = {"executable", "functional"}
entries = {}
seen = set()
for lineno, raw in enumerate(
        Path(records).read_text(encoding="utf-8").splitlines(), 1):
    if not raw.strip():
        continue
    parts = raw.split("\t")
    if len(parts) != 9:
        die(f"línea {lineno}: se esperaban 9 columnas, hay {len(parts)}")
    pkg, kind, status, rc, out, expected, op, note, logfile = [
        p.strip() for p in parts]
    if not pkg:
        die(f"línea {lineno}: paquete vacío")
    if kind not in allowed_kinds:
        die(f"línea {lineno}: tipo inválido {kind!r}")
    if status not in allowed_status:
        die(f"línea {lineno}: status inválido {status!r}")
    if (pkg, kind) in seen:
        die(f"entrada duplicada {pkg}.{kind}")
    seen.add((pkg, kind))
    evidence = (f"docs/evidence/m20/canaries-{arch}-{run_id}.log"
                f"#{pkg}.{kind}")
    logfile = logfile or f"android-canaries-logs/{pkg}.log"
    entry = {
        "status": status,
        "run": run_id,
        "date": run_date,
        "evidence": evidence,
        "arch": arch,
        "outPath": out,
        "expectedOutPath": expected,
        "rc": rc,
        "operation": op,
        "note": note,
        "log": logfile,
    }
    if status == "pass":
        missing = [f for f in ("run", "date", "arch", "evidence",
                               "outPath", "expectedOutPath", "operation",
                               "log") if not entry[f]]
        if missing:
            die(f"{pkg}.{kind} pass sin campos obligatorios: "
                + ",".join(missing))
        if rc != "0":
            die(f"{pkg}.{kind} pass con rc={rc!r}")
        if out != expected:
            die(f"{pkg}.{kind} pass con outPath != expectedOutPath")
        if not valid_store_path(out):
            die(f"{pkg}.{kind} pass con outPath inválido/fuera del store "
                f"{store}: {out!r}")
        if not valid_store_path(expected):
            die(f"{pkg}.{kind} pass con expectedOutPath inválido/fuera del "
                f"store {store}: {expected!r}")
    else:
        if out and not valid_store_path(out):
            die(f"{pkg}.{kind} con outPath inválido/fuera del store "
                f"{store}: {out!r}")
        if expected and not valid_store_path(expected):
            die(f"{pkg}.{kind} con expectedOutPath inválido/fuera del store "
                f"{store}: {expected!r}")
        if out and expected and out != expected:
            die(f"{pkg}.{kind} con outPath != expectedOutPath")
    entries.setdefault(pkg, {})[kind] = entry

if not entries:
    die("manifiesto sin entradas")
for pkg, kinds in sorted(entries.items()):
    for kind in sorted(allowed_kinds):
        if kind not in kinds:
            die(f"{pkg}: falta entrada {kind}")
    exec_entry = kinds["executable"]
    func_entry = kinds["functional"]
    if func_entry["status"] == "pass" and exec_entry["status"] != "pass":
        die(f"{pkg}: functional PASS contradictorio con executable "
            f"{exec_entry['status']}")

doc = {
    "schema": 1,
    "id": f"canaries-{arch}-{run_id}",
    "arch": arch,
    "run": run_id,
    "date": run_date,
    "entries": entries,
}
text = json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
tmp = Path(str(out_path) + ".tmp")
tmp.write_text(text, encoding="utf-8")
os.replace(tmp, out_path)
PY
}

check_preflight_binding() { # tpk_file subs_file expected_key_file expected_url
    local tpk=$1 subs=$2 key_file=$3 expected_url=$4
    local py="${PYBIN:-python3}"
    "$py" - "$tpk" "$subs" "$key_file" "$expected_url" <<'PY'
import sys
from pathlib import Path

tpk_path, subs_path, key_path, expected_url = sys.argv[1:5]


def parse_tokens(text, setting):
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if "=" in s:
            lhs, rhs = s.split("=", 1)
            if lhs.strip() in ("trusted-public-keys", "substituters"):
                s = rhs.strip()
        lines.append(s)
    raw = " ".join(lines)
    tokens = []
    cur = []
    quote = None
    esc = False
    for ch in raw:
        if esc:
            cur.append(ch)
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch.isspace():
                if cur:
                    tokens.append("".join(cur))
                    cur = []
            else:
                cur.append(ch)
    if esc or quote:
        raise ValueError(f"{setting}: comillas/escape sin cerrar en config Nix")
    if cur:
        tokens.append("".join(cur))
    return tokens


try:
    key_text = Path(key_path).read_text(encoding="utf-8")
    expected_keys = parse_tokens(key_text, "expected-key")
    if not expected_keys:
        raise ValueError(f"clave pública esperada vacía: {key_path}")
    got_keys = parse_tokens(Path(tpk_path).read_text(encoding="utf-8"),
                            "trusted-public-keys")
    if sorted(set(got_keys)) != sorted(set(expected_keys)):
        raise ValueError(
            "trusted-public-keys no coincide exactamente con "
            f"{key_path}: got={got_keys} expected={expected_keys}")
    expected = expected_url.strip().rstrip("/")
    if not expected:
        raise ValueError("URL de cache esperada vacía")
    got_subs = [t.rstrip("/") for t in parse_tokens(
        Path(subs_path).read_text(encoding="utf-8"), "substituters")]
    if expected not in got_subs:
        raise ValueError(
            f"substituters no incluye la cache esperada {expected}: "
            f"got={got_subs}")
except Exception as exc:
    print(f"preflight: binding cache/clave falló: {exc}")
    raise SystemExit(1)
print(f"preflight: trusted-public-keys coincide con {key_path}")
print(f"preflight: substituters incluye {expected}")
PY
}

write_lib_probe() { # dest
    cat > "$1" <<'PY'
import ctypes
import hashlib
import os
import sys
from pathlib import Path

mode, kind, out = sys.argv[1:4]
extra_libs = [Path(x) for x in sys.argv[4:]]
libdir = Path(out) / "lib"
RTLD_FLAGS = (getattr(os, "RTLD_NOW", 2)
              | getattr(os, "RTLD_GLOBAL", 256))


def fail(msg):
    sys.stderr.write(f"lib_probe: {msg}\n")
    raise SystemExit(1)


def find_one(prefix):
    cands = [p for p in sorted(libdir.glob(prefix + ".so*"))
             if p.exists()]
    if not cands:
        fail(f"no existe {prefix}.so* en {libdir}")
    cands.sort(key=lambda p: (len(p.name), p.name))
    return cands[0]


def load_libs(paths):
    loaded = []
    for p in paths:
        real = str(p.resolve())
        try:
            lib = ctypes.CDLL(str(p), mode=RTLD_FLAGS)
        except OSError as exc:
            fail(f"dlopen {p}: {exc}")
        loaded.append((p, lib, real))
    maps = Path("/proc/self/maps").read_text(errors="replace")
    for p, _lib, real in loaded:
        if real not in maps:
            fail(f"{p} no aparece en /proc/self/maps (real={real})")
        print(f"loaded={p} real={real} maps=ok")
    return loaded


def pick_symbol(lib, names):
    for name in names:
        if hasattr(lib, name):
            return getattr(lib, name), name
    fail(f"no existe ninguno de los símbolos {names}")


try:
    if extra_libs:
        for p in extra_libs:
            if not p.exists():
                fail(f"biblioteca inexistente: {p}")
        paths = extra_libs
    elif kind == "zlib":
        paths = [find_one("libz")]
    elif kind == "openssl":
        paths = [find_one("libcrypto"), find_one("libssl")]
    elif kind == "libiconv":
        paths = [find_one("libiconv")]
    else:
        fail(f"tipo de biblioteca desconocido: {kind}")
    loaded = load_libs(paths)
    lib = loaded[0][1]

    if kind == "zlib":
        lib.zlibVersion.restype = ctypes.c_char_p
        version = lib.zlibVersion().decode("utf-8", "replace")
        if mode == "exec":
            print(f"exec-ok zlib version={version}")
        else:
            data = b"canary-zlib-roundtrip"
            lib.compress.argtypes = [ctypes.c_void_p,
                                     ctypes.POINTER(ctypes.c_ulong),
                                     ctypes.c_void_p, ctypes.c_ulong]
            lib.compress.restype = ctypes.c_int
            lib.uncompress.argtypes = [ctypes.c_void_p,
                                       ctypes.POINTER(ctypes.c_ulong),
                                       ctypes.c_void_p, ctypes.c_ulong]
            lib.uncompress.restype = ctypes.c_int
            cbuf = ctypes.create_string_buffer(1024)
            clen = ctypes.c_ulong(1024)
            src = ctypes.create_string_buffer(data, len(data))
            rc = lib.compress(cbuf, ctypes.byref(clen),
                              ctypes.cast(src, ctypes.c_void_p),
                              ctypes.c_ulong(len(data)))
            if rc != 0:
                fail(f"compress rc={rc}")
            ubuf = ctypes.create_string_buffer(1024)
            ulen = ctypes.c_ulong(1024)
            rc = lib.uncompress(ubuf, ctypes.byref(ulen),
                                ctypes.cast(cbuf, ctypes.c_void_p), clen)
            if rc != 0:
                fail(f"uncompress rc={rc}")
            got = ubuf.raw[:ulen.value]
            if got != data:
                fail(f"roundtrip distinto: {got!r}")
            print(f"functional-ok zlib version={version} roundtrip=ok")

    elif kind == "openssl":
        crypto = loaded[0][1]
        crypto.OpenSSL_version_num.restype = ctypes.c_ulong
        crypto.OpenSSL_version.argtypes = [ctypes.c_int]
        crypto.OpenSSL_version.restype = ctypes.c_char_p
        num = crypto.OpenSSL_version_num()
        version = crypto.OpenSSL_version(0).decode("utf-8", "replace")
        if mode == "exec":
            print(f"exec-ok openssl version_num={num} version={version} "
                  f"loaded={len(loaded)} maps=ok")
        else:
            crypto.EVP_MD_CTX_new.restype = ctypes.c_void_p
            crypto.EVP_sha256.restype = ctypes.c_void_p
            crypto.EVP_DigestInit_ex.argtypes = [ctypes.c_void_p,
                                                 ctypes.c_void_p,
                                                 ctypes.c_void_p]
            crypto.EVP_DigestInit_ex.restype = ctypes.c_int
            crypto.EVP_DigestUpdate.argtypes = [ctypes.c_void_p,
                                                ctypes.c_void_p,
                                                ctypes.c_size_t]
            crypto.EVP_DigestUpdate.restype = ctypes.c_int
            crypto.EVP_DigestFinal_ex.argtypes = [
                ctypes.c_void_p, ctypes.c_char_p,
                ctypes.POINTER(ctypes.c_uint)]
            crypto.EVP_DigestFinal_ex.restype = ctypes.c_int
            crypto.EVP_MD_CTX_free.argtypes = [ctypes.c_void_p]
            data = b"canary-openssl-functional"
            ctx = crypto.EVP_MD_CTX_new()
            if not ctx:
                fail("EVP_MD_CTX_new devolvió NULL")
            try:
                md = crypto.EVP_sha256()
                if not md:
                    fail("EVP_sha256 devolvió NULL")
                if crypto.EVP_DigestInit_ex(ctx, md, None) != 1:
                    fail("EVP_DigestInit_ex falló")
                buf = ctypes.create_string_buffer(data, len(data))
                if crypto.EVP_DigestUpdate(
                        ctx, ctypes.cast(buf, ctypes.c_void_p),
                        ctypes.c_size_t(len(data))) != 1:
                    fail("EVP_DigestUpdate falló")
                outbuf = ctypes.create_string_buffer(64)
                outlen = ctypes.c_uint(0)
                if crypto.EVP_DigestFinal_ex(
                        ctx, outbuf, ctypes.byref(outlen)) != 1:
                    fail("EVP_DigestFinal_ex falló")
                digest = outbuf.raw[:outlen.value]
            finally:
                crypto.EVP_MD_CTX_free(ctx)
            if digest.hex() != hashlib.sha256(data).hexdigest():
                fail("SHA256 no coincide con hashlib")
            print(f"functional-ok openssl version={version} sha256=ok")

    elif kind == "libiconv":
        # GNU libiconv exporta libiconv_open/libiconv/libiconv_close; glibc
        # (y builds sin prefijo) exporta iconv_open/iconv/iconv_close.
        open_sym, open_name = pick_symbol(
            lib, ("libiconv_open", "iconv_open"))
        conv_sym, conv_name = pick_symbol(
            lib, ("libiconv", "iconv"))
        close_sym, close_name = pick_symbol(
            lib, ("libiconv_close", "iconv_close"))
        if mode == "exec":
            # La evidencia executable es carga+maps+símbolos; la operación de
            # conversión pertenece a functional y no invalida la carga si falla.
            print(f"exec-ok libiconv loaded={len(loaded)} "
                  f"symbols={open_name},{conv_name},{close_name} maps=ok")
        else:
            open_sym.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            open_sym.restype = ctypes.c_void_p
            close_sym.argtypes = [ctypes.c_void_p]
            close_sym.restype = ctypes.c_int
            conv_sym.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_char_p),
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_char_p),
                ctypes.POINTER(ctypes.c_size_t)]
            conv_sym.restype = ctypes.c_size_t
            cd = open_sym(b"UTF-8", b"ISO-8859-1")
            invalid = (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1
            if not cd or cd == invalid:
                fail(f"{open_name}(UTF-8, ISO-8859-1) falló")
            try:
                data = b"caf\xe9"
                inbuf = ctypes.create_string_buffer(data, len(data))
                inptr = ctypes.cast(inbuf, ctypes.c_char_p)
                inleft = ctypes.c_size_t(len(data))
                outbuf = ctypes.create_string_buffer(128)
                outptr = ctypes.cast(outbuf, ctypes.c_char_p)
                outleft = ctypes.c_size_t(128)
                rc = conv_sym(cd, ctypes.byref(inptr), ctypes.byref(inleft),
                              ctypes.byref(outptr), ctypes.byref(outleft))
                if rc == ctypes.c_size_t(-1).value:
                    fail(f"{conv_name} devolvió (size_t)-1")
                got = outbuf.raw[:128 - outleft.value]
                if got != "café".encode("utf-8"):
                    fail(f"conversión inesperada: {got!r}")
            finally:
                close_sym(cd)
            print(f"functional-ok libiconv iso8859-1->utf8=ok "
                  f"symbols={open_name},{conv_name},{close_name}")
except SystemExit:
    raise
except Exception as exc:
    fail(f"excepción: {exc!r}")
PY
}

case "${1:-}" in
    --help|-h)
        sed -n '2,58p' "$0" | sed 's/^# \{0,1\}//'
        exit 0
        ;;
    --list-canaries)
        for spec in "${CANARY_SPECS[@]}"; do
            IFS='|' read -r fam name attr kind <<< "$spec"
            printf '%s\t%s\t%s\t%s\n' "$fam" "$name" "$attr" "$kind"
        done
        exit 0
        ;;
    --render-manifest)
        if [ $# -ne 6 ] && [ $# -ne 7 ]; then
            echo "uso: $0 --render-manifest RECORDS OUT RUN DATE ARCH [STORE]" >&2
            exit 2
        fi
        render_manifest "$2" "$3" "$4" "$5" "$6" "${7:-}"
        exit $?
        ;;
    --check-preflight-config)
        [ $# -eq 5 ] || {
            echo "uso: $0 --check-preflight-config TPK_FILE SUBS_FILE KEY_FILE CACHE_URL" >&2
            exit 2
        }
        check_preflight_binding "$2" "$3" "$4" "$5"
        exit $?
        ;;
    --probe-lib)
        [ $# -ge 2 ] || {
            echo "uso: $0 --probe-lib LIB [--out FILE] [--kind KIND]" >&2
            exit 2
        }
        probe_lib=$2
        shift 2
        probe_out=""
        probe_kind_override=""
        while [ $# -gt 0 ]; do
            case "$1" in
                --out)
                    [ $# -ge 2 ] && [ -n "$2" ] || {
                        echo "falta valor para --out" >&2
                        exit 2
                    }
                    probe_out=$2
                    shift 2
                    ;;
                --kind)
                    [ $# -ge 2 ] && [ -n "$2" ] || {
                        echo "falta valor para --kind" >&2
                        exit 2
                    }
                    probe_kind_override=$2
                    shift 2
                    ;;
                *)
                    echo "argumento desconocido para --probe-lib: $1" >&2
                    exit 2
                    ;;
            esac
        done
        [ -e "$probe_lib" ] || {
            echo "biblioteca inexistente: $probe_lib" >&2
            exit 1
        }
        probe_base=$(basename -- "$probe_lib")
        if [ -n "$probe_kind_override" ]; then
            case "$probe_kind_override" in
                zlib|openssl|libiconv) probe_kind=$probe_kind_override ;;
                *)
                    echo "tipo de sonda inválido: $probe_kind_override" >&2
                    exit 2
                    ;;
            esac
        else
            case "$probe_base" in
                libz.so*) probe_kind=zlib ;;
                libcrypto.so*|libssl.so*) probe_kind=openssl ;;
                libiconv.so*) probe_kind=libiconv ;;
                *)
                    echo "tipo de biblioteca no reconocido: $probe_base (usar --kind zlib|openssl|libiconv)" >&2
                    exit 2
                    ;;
            esac
        fi
        probe_tmp=$(mktemp -d "${TMPDIR:-/tmp}/canaries-probe.XXXXXX") || exit 1
        trap 'rm -rf "$probe_tmp"' EXIT
        write_lib_probe "$probe_tmp/lib_probe.py"
        probe_py="${PYTHON:-python3}"
        probe_log="$probe_tmp/result.log"
        {
            echo "probe-lib=$probe_lib kind=$probe_kind ld_debug=libs"
        } > "$probe_log"
        probe_rc1=0
        probe_rc2=0
        LD_DEBUG=libs "$probe_py" "$probe_tmp/lib_probe.py" \
            exec "$probe_kind" "$probe_tmp" "$probe_lib" \
            >> "$probe_log" 2>&1 || probe_rc1=$?
        "$probe_py" "$probe_tmp/lib_probe.py" \
            functional "$probe_kind" "$probe_tmp" "$probe_lib" \
            >> "$probe_log" 2>&1 || probe_rc2=$?
        {
            echo "exec_rc=$probe_rc1 functional_rc=$probe_rc2"
        } >> "$probe_log"
        if [ -n "$probe_out" ]; then
            mkdir -p -- "$(dirname -- "$probe_out")" 2>/dev/null || true
            cp -- "$probe_log" "$probe_out" || {
                echo "no se pudo escribir --out $probe_out" >&2
                exit 1
            }
        fi
        cat -- "$probe_log"
        if [ "$probe_rc1" -eq 0 ] && [ "$probe_rc2" -eq 0 ] \
                && grep -q 'exec-ok' "$probe_log" \
                && grep -q 'functional-ok' "$probe_log" \
                && grep -q 'maps=ok' "$probe_log"; then
            exit 0
        fi
        exit 1
        ;;
esac

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
SELF_DIR=$(cd -- "$(dirname -- "$SELF")" && pwd)

TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

if [ "${CANARIES_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        if [ ! -f "$HOME/android-full.sh" ]; then
            echo "FAIL: falta \$HOME/android-full.sh para instalar el bootstrap"
            echo "RESULTADO: FAILS=1"
            exit 1
        fi
        echo "== instalación normal previa: android-full.sh --install-only"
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
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" \
        BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        CANARIES_RUN="${CANARIES_RUN:-}" \
        CANARIES_DATE="${CANARIES_DATE:-}" \
        GITHUB_RUN_ID="${GITHUB_RUN_ID:-}" \
        CANARIES_REGISTRY="${CANARIES_REGISTRY:-}" \
        CANARIES_KEEP_WORK="${CANARIES_KEEP_WORK:-0}" \
        CANARIES_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

work="$HOME/android-canaries-work"
logs="$HOME/android-canaries-logs"
manifest="$HOME/android-canaries-evidence.json"
records="$work/records.tsv"
rm -rf "$work" "$logs" 2>/dev/null || true
rm -f "$manifest" 2>/dev/null || true
mkdir -p "$work" "$logs"
: > "$records"

cleanup() {
    if [ "${CANARIES_KEEP_WORK:-0}" != 1 ]; then
        rm -rf "$work" 2>/dev/null || true
    fi
}
trap cleanup EXIT

run_home="$work/home"
run_tmp="$work/tmp"
mkdir -p "$run_home" "$run_tmp"

sanitize_field() {
    printf '%s' "$1" | tr '\t\r\n' '   ' | sed 's/  */ /g; s/^ //; s/ $//'
}

add_record() { # pkg kind status rc out expected op note logfile
    local pkg=$1 kind=$2 status=$3 rc=$4 out=$5 expected=$6 op=$7 note=$8 logfile=$9
    op=$(sanitize_field "$op")
    note=$(sanitize_field "$note")
    logfile=$(sanitize_field "$logfile")
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$pkg" "$kind" "$status" "$rc" "$out" "$expected" "$op" "$note" "$logfile" >> "$records"
}

record_and_print() { # pkg kind status rc out expected op note logfile
    local pkg=$1 kind=$2 status=$3 rc=$4 out=$5 expected=$6 op=$7 note=$8 logfile=$9
    add_record "$pkg" "$kind" "$status" "$rc" "$out" "$expected" "$op" "$note" "$logfile"
    case "$status" in
        pass)
            printf 'PASS: %s %s — %s\n' "$pkg" "$kind" "$op"
            ;;
        fail)
            printf 'FAIL: %s %s — %s (rc=%s)%s\n' "$pkg" "$kind" "$op" "$rc" \
                "${note:+ [$note]}"
            FAIL=$((FAIL + 1))
            ;;
        skip)
            printf 'SKIP: %s %s — %s\n' "$pkg" "$kind" "$op"
            ;;
    esac
}

fail_all_global() { # reason
    local reason=$1 spec fam name attr kind
    bad "$reason"
    for spec in "${CANARY_SPECS[@]}"; do
        IFS='|' read -r fam name attr kind <<< "$spec"
        : > "$logs/$name.log"
        printf '== %s: fallo global: %s\n' "$name" "$reason" >> "$logs/$name.log"
        add_record "$name" executable fail 1 "" "" "nix build termux#$attr" \
            "$reason" "android-canaries-logs/$name.log"
        add_record "$name" functional skip 1 "" "" "depende de executable" \
            "omitido: $reason" "android-canaries-logs/$name.log"
        printf 'FAIL: %s executable — %s\n' "$name" "$reason"
        printf 'SKIP: %s functional — omitido por fallo global\n' "$name"
        FAIL=$((FAIL + 1))
    done
    if render_manifest "$records" "$manifest" "$run_id" "$run_date" \
            "$arch" "${store:-}"; then
        :
    else
        bad "no se pudo escribir el manifiesto fail-closed"
    fi
    finish
}

# --------------------------------------------------------------- metadatos ---
run_id="${CANARIES_RUN:-${GITHUB_RUN_ID:-}}"
run_date="${CANARIES_DATE:-$(date -u +%F 2>/dev/null || true)}"
run_id=$(printf '%s' "$run_id" | tr -d '\r\n')
run_date=$(printf '%s' "$run_date" | tr -d '\r\n')
arch=$(uname -m 2>/dev/null || true)
arch=$(printf '%s' "$arch" | tr -d '\r\n')
if [ -z "$run_id" ]; then
    bad "falta run (CANARIES_RUN/GITHUB_RUN_ID); fail-closed sin manifiesto"
    finish
fi
if [ -z "$run_date" ]; then
    bad "falta date; fail-closed sin manifiesto"
    finish
fi
if [ "$arch" != "x86_64" ]; then
    bad "modo canaries exige x86_64 4 KiB; arquitectura detectada '$arch'"
    finish
fi

registry=""
for cand in "${CANARIES_REGISTRY:-}" "$HOME/canaries.json" \
            "$SELF_DIR/../catalog/canaries.json" \
            "$(dirname -- "$SELF")/../catalog/canaries.json"; do
    [ -n "$cand" ] || continue
    if [ -f "$cand" ]; then registry=$cand; break; fi
done

PYBIN="$PREFIX/bin/python3"
if [ ! -x "$PYBIN" ]; then
    PYBIN=$(command -v python3 2>/dev/null || true)
fi
if [ -z "$PYBIN" ] || [ ! -x "$PYBIN" ]; then
    bad "python3 no disponible en \$PREFIX; necesario para manifiesto/probes"
    finish
fi

echo "== M20 canarios en AVD: uid=$(id -u 2>/dev/null) arch=$arch run=$run_id date=$run_date"
echo "== store=${NIX_STORE_DIR:-$PREFIX/nix/store} registry=${registry:-?}"

store="${NIX_STORE_DIR:-$PREFIX/nix/store}"
if [ ! -d "$store" ]; then
    fail_all_global "store inexistente: $store"
fi
if ! command -v nix >/dev/null 2>&1 && [ ! -x "$PREFIX/bin/nix" ]; then
    fail_all_global "nix no disponible en el prefijo"
fi
if [ -z "$registry" ]; then
    fail_all_global "falta catalog/canaries.json (copiado como \$HOME/canaries.json)"
fi
if ! "$PYBIN" - "$registry" "${CANARY_SPECS[@]}" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
doc = json.loads(path.read_text(encoding="utf-8"))
if not isinstance(doc, dict) or doc.get("schema") != 1:
    raise SystemExit("registry sin schema=1")
families = doc.get("families")
if not isinstance(families, dict):
    raise SystemExit("registry sin families")
family_of = {}
for fam, spec in families.items():
    for item in (spec or {}).get("canaries") or []:
        name = item if isinstance(item, str) else item.get("name")
        if name:
            family_of.setdefault(name, set()).add(fam)
errors = []
for raw in sys.argv[2:]:
    parts = raw.split("|")
    if len(parts) != 4:
        errors.append(f"spec inválida: {raw}")
        continue
    fam, name, attr, kind = parts
    if name not in family_of:
        errors.append(f"{name} ausente de catalog/canaries.json")
    elif fam not in family_of[name]:
        errors.append(f"{name} no está en la familia {fam}")
    if name != attr:
        errors.append(f"{name}: attr {attr} no coincide con el nombre")
    if kind not in ("library", "binary"):
        errors.append(f"{name}: tipo desconocido {kind}")
if errors:
    raise SystemExit("; ".join(errors))
print(f"registro validado: {path} ({len(sys.argv) - 2} canarios seleccionados)")
PY
then
    fail_all_global "la selección de canarios no coincide con catalog/canaries.json"
fi

# Clave pública publicada y cache esperada (default Pages canónico; override
# por env si el run usa otro arch/mirror).
cache_url="${CANARIES_CACHE_URL:-https://leonisaurov.github.io/termux-nix/cache/$arch}"
cache_url="${cache_url%/}"
public_key_file=""
for cand in "${CANARIES_PUBLIC_KEY:-}" "$HOME/cache-public.key" \
            "$SELF_DIR/../keys/cache-public.key" \
            "$(dirname -- "$SELF")/../keys/cache-public.key"; do
    [ -n "$cand" ] || continue
    if [ -f "$cand" ]; then public_key_file=$cand; break; fi
done
if [ -z "$public_key_file" ]; then
    fail_all_global "falta keys/cache-public.key (copiado como \$HOME/cache-public.key)"
fi
if [ ! -s "$public_key_file" ]; then
    fail_all_global "clave pública vacía: $public_key_file"
fi
echo "== cache esperada=$cache_url clave pública esperada=$public_key_file"

# Mirror oficial fijo y pkg update para traer snapshot/flake publicados.
mkdir -p "$PREFIX/etc/apt" 2>/dev/null || true
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
    > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
export TERMUX_PKG_NO_MIRROR_SELECT=1
if timeout 600 pkg update > "$HOME/android-canaries-pkg-update.log" 2>&1; then
    echo "== pkg update (snapshot/flake publicados vigentes)"
else
    fail_all_global "pkg update falló (ver \$HOME/android-canaries-pkg-update.log)"
fi

work_flake=""
for cand in "$PREFIX/nix/etc/current/termux-flake" \
            "$PREFIX/nix/etc/termux-flake"; do
    if [ -f "$cand/flake.nix" ]; then work_flake=$cand; break; fi
done
if [ -z "$work_flake" ]; then
    fail_all_global "no se encontró el flake publicado en \$PREFIX/nix/etc/termux-flake"
fi
echo "== flake publicado para termux#:*: $work_flake"

if [ -z "${NIX_CONFIG:-}" ]; then
    export NIX_CONFIG="http-connections = 2
max-substitution-jobs = 1
max-jobs = 0
http2 = false
connect-timeout = 10
stalled-download-timeout = 30
filetransfer-retry-attempts = 3"
fi

# Preflight de confianza (sin red): la cache publicada debe sustituirse solo
# con firmas verificadas. Si falta require-sigs, la clave pública o un
# substituter de la cache, se falla cerrado antes de materializar nada.
preflight_trust() {
    local log="$work/preflight-trust.log"
    local rs="$work/preflight-require-sigs.out"
    local tpk="$work/preflight-trusted-public-keys.out"
    local subs="$work/preflight-substituters.out"
    local failed=0
    : > "$log"
    if timeout -k 10 60 nix config show require-sigs > "$rs" 2>> "$log" \
            && grep -Eq '(^|[[:space:]])(true|1)([[:space:]]|$)' "$rs"; then
        echo "preflight: require-sigs=true" >> "$log"
    else
        echo "preflight: require-sigs no está activo (fail-closed)" >> "$log"
        failed=1
    fi
    if timeout -k 10 60 nix config show trusted-public-keys > "$tpk" \
            2>> "$log"; then
        :
    else
        echo "preflight: nix config show trusted-public-keys falló (fail-closed)" >> "$log"
        failed=1
    fi
    if timeout -k 10 60 nix config show substituters > "$subs" 2>> "$log"; then
        :
    else
        echo "preflight: nix config show substituters falló (fail-closed)" >> "$log"
        failed=1
    fi
    if [ "$failed" -eq 0 ]; then
        if ! check_preflight_binding "$tpk" "$subs" "$public_key_file" \
                "$cache_url" >> "$log" 2>&1; then
            failed=1
        fi
    fi
    if [ "$failed" -ne 0 ]; then
        echo "== preflight de confianza Nix FALLÓ (ver $log)" >&2
        cat "$log" >&2 || true
        return 1
    fi
    echo "== preflight de confianza Nix OK (require-sigs, trusted-public-keys exacta, substituters cache $cache_url)"
    return 0
}

if ! preflight_trust; then
    fail_all_global "preflight de confianza Nix falló (require-sigs/trusted-public-keys/substituters; fail-closed)"
fi

# ------------------------------------------------------------ utilidades ------
declare -A OUTS=() EXPECTED=() BUILD_OK=() BUILD_NOTE=()
BASE_ENV=()
EXTRA_ENV=()
CUR_LOG=""
CUR_LD_PATH=""

closure_lib_path() { # out
    local out=$1 ld="" p paths
    paths=$(timeout 60 nix path-info -R "$out" 2>/dev/null || true)
    if [ -z "$paths" ]; then
        paths=$(timeout 60 nix-store -qR "$out" 2>/dev/null || true)
    fi
    for p in $paths "$out" "$PREFIX"; do
        [ -n "$p" ] || continue
        [ -d "$p/lib" ] || continue
        case ":$ld:" in
            *":$p/lib:"*) ;;
            *) ld="${ld:+$ld:}$p/lib" ;;
        esac
    done
    printf '%s' "$ld"
}

setup_env() { # out
    local out=$1 ld
    ld=$(closure_lib_path "$out")
    CUR_LD_PATH="$ld"
    BASE_ENV=(
        "HOME=$run_home"
        "TMPDIR=$run_tmp"
        "TERM=dumb"
        "LANG=C.UTF-8"
        "PREFIX=$PREFIX"
        "TERMUX_PREFIX=$PREFIX"
        "PATH=$out/bin:$PREFIX/bin:/system/bin:/system/xbin"
        "LD_LIBRARY_PATH=$ld"
    )
    if [ -f "$PREFIX/lib/libtermux-exec.so" ]; then
        BASE_ENV+=( "LD_PRELOAD=$PREFIX/lib/libtermux-exec.so" )
    fi
    EXTRA_ENV=()
}

run_iso() { # timeout outfile cmd...
    local tmo=$1 outf=$2 rc=0
    shift 2
    local -a e=("${BASE_ENV[@]}")
    if [ "${#EXTRA_ENV[@]}" -gt 0 ]; then
        e+=("${EXTRA_ENV[@]}")
    fi
    printf 'cmd: timeout %s env -i' "$tmo" >> "$CUR_LOG"
    printf ' %q' "$@" >> "$CUR_LOG"
    printf '\n' >> "$CUR_LOG"
    timeout -k 10 "$tmo" env -i "${e[@]}" "$@" > "$outf" 2>&1 || rc=$?
    printf 'rc=%s\n' "$rc" >> "$CUR_LOG"
    if [ -s "$outf" ]; then
        sed 's/^/  /' "$outf" >> "$CUR_LOG" 2>/dev/null || true
    fi
    return "$rc"
}

find_out_bin() { # out candidates...
    local out=$1 cand
    shift
    for cand in "$@"; do
        if [ -x "$out/bin/$cand" ]; then
            printf '%s\n' "$out/bin/$cand"
            return 0
        fi
    done
    return 1
}

find_out_exec() { # out relpath...
    local out=$1 rel
    shift
    for rel in "$@"; do
        if [ -x "$out/$rel" ]; then
            printf '%s\n' "$out/$rel"
            return 0
        fi
    done
    return 1
}

closure_lib_file() { # out relpath
    local out=$1 rel=$2 p paths
    paths=$(timeout 60 nix path-info -R "$out" 2>/dev/null || true)
    if [ -z "$paths" ]; then
        paths=$(timeout 60 nix-store -qR "$out" 2>/dev/null || true)
    fi
    for p in $paths "$out"; do
        if [ -f "$p/$rel" ]; then
            printf '%s\n' "$p/$rel"
            return 0
        fi
    done
    return 1
}

helper_out() { # attr
    local attr=$1 expected out
    expected=$(timeout 60 nix eval --raw "termux#${attr}.outPath" \
        2>> "$CUR_LOG") || {
        printf 'helper %s: nix eval falló\n' "$attr" >> "$CUR_LOG"
        return 1
    }
    expected=$(printf '%s' "$expected" | tr -d '\r\n')
    case "$expected" in
        "$store"/*) ;;
        *)
            printf 'helper %s: outPath esperado inválido: %s\n' \
                "$attr" "${expected:-<vacío>}" >> "$CUR_LOG"
            return 1
            ;;
    esac
    if ! timeout -k 10 300 nix build --no-link --no-write-lock-file \
            --max-jobs 0 --print-out-paths "termux#$attr" \
            > "$work/helper-$attr.out" 2>> "$CUR_LOG"; then
        printf 'helper %s: nix build falló\n' "$attr" >> "$CUR_LOG"
        return 1
    fi
    out=$(grep -E '/nix/store/[0-9a-z]{32}-' "$work/helper-$attr.out" \
        | tail -n 1 | tr -d '\r' || true)
    if [ -z "$out" ] || [ "$out" != "$expected" ] || [ ! -d "$out" ]; then
        printf 'helper %s: out %s != esperado %s o ausente\n' \
            "$attr" "${out:-<vacío>}" "$expected" >> "$CUR_LOG"
        return 1
    fi
    printf '%s\n' "$out"
    return 0
}

start_http_server() { # pkg
    local pkg=$1
    HTTP_DIR="$work/http-$pkg"
    local portfile="$work/http-$pkg.port"
    rm -rf "$HTTP_DIR" 2>/dev/null || true
    rm -f "$portfile" 2>/dev/null || true
    mkdir -p "$HTTP_DIR"
    printf 'canary-http-ok\n' > "$HTTP_DIR/canary.txt"
    "$PYBIN" - "$HTTP_DIR" "$portfile" <<'PY' &
import http.server
import pathlib
import socketserver
import sys

root = pathlib.Path(sys.argv[1])
portfile = pathlib.Path(sys.argv[2])


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(root), **kwargs)

    def log_message(self, *args):
        pass


with socketserver.TCPServer(("127.0.0.1", 0), Handler) as srv:
    srv.allow_reuse_address = True
    portfile.write_text(str(srv.server_address[1]), encoding="ascii")
    srv.serve_forever(poll_interval=0.2)
PY
    HTTP_PID=$!
    local i=0
    while [ "$i" -lt 100 ]; do
        if [ -s "$portfile" ]; then
            HTTP_PORT=$(tr -d '\r\n' < "$portfile")
            [ -n "$HTTP_PORT" ] && break
        fi
        if ! kill -0 "$HTTP_PID" 2>/dev/null; then
            break
        fi
        i=$((i + 1))
        sleep 0.1
    done
    if [ -z "${HTTP_PORT:-}" ]; then
        printf 'no se pudo levantar servidor HTTP loopback\n' >> "$CUR_LOG"
        kill "$HTTP_PID" 2>/dev/null || true
        wait "$HTTP_PID" 2>/dev/null || true
        HTTP_PID=""
        return 1
    fi
    return 0
}

stop_http_server() {
    if [ -n "${HTTP_PID:-}" ]; then
        kill "$HTTP_PID" 2>/dev/null || true
        wait "$HTTP_PID" 2>/dev/null || true
        HTTP_PID=""
    fi
    HTTP_PORT=""
}

# ------------------------------------------------------ probe bibliotecas ----
write_lib_probe "$work/lib_probe.py"

# --------------------------------------------------------- checks por canario -
run_canary_checks() { # name out expected
    local name=$1 out=$2 expected=$3
    local o="$work/out-$name.txt"
    local bin jdk ld_java pyhome ninja_bin cmake_bin wav f rc rc2 okflag
    EX_STATUS=fail; FU_STATUS=skip
    EX_RC=127; FU_RC=127
    EX_OP=""; FU_OP=""; EX_NOTE=""; FU_NOTE=""
    CUR_LOG="$logs/$name.log"
    setup_env "$out"

    case "$name" in
        libiconv|openssl|zlib)
            local libkind="$name"
            [ "$name" = "libiconv" ] && libkind="libiconv"
            EXTRA_ENV=( "PYTHONDONTWRITEBYTECODE=1" "LD_DEBUG=libs" )
            EX_OP="$libkind: cargar .so del output con ctypes + /proc/self/maps (LD_DEBUG=libs)"
            run_iso 120 "$o" "$PYBIN" "$work/lib_probe.py" exec "$libkind" "$out"
            rc=$?
            if [ "$rc" -eq 0 ] && grep -q 'maps=ok' "$o" \
                    && grep -q 'exec-ok' "$o"; then
                EX_STATUS=pass; EX_RC=0
            else
                EX_STATUS=fail; EX_RC=$rc
                EX_NOTE="carga/uso de $libkind falló"
            fi
            if [ "$EX_STATUS" = pass ]; then
                EXTRA_ENV=( "PYTHONDONTWRITEBYTECODE=1" )
                FU_OP="$libkind: operación real sobre la biblioteca del output"
                run_iso 120 "$o" "$PYBIN" "$work/lib_probe.py" functional "$libkind" "$out"
                rc=$?
                if [ "$rc" -eq 0 ] && grep -q 'functional-ok' "$o"; then
                    FU_STATUS=pass; FU_RC=0
                else
                    FU_STATUS=fail; FU_RC=$rc; FU_NOTE="operación funcional falló"
                fi
            else
                FU_STATUS=skip; FU_RC=$rc
                FU_OP="depende de executable"
                FU_NOTE="omitido: carga de biblioteca no verificada"
            fi
            ;;
        hello)
            bin=$(find_out_bin "$out" hello) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/hello"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="hello --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'hello' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida/rc inesperados"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="hello (salida Hello, world!)"
                    run_iso 60 "$o" "$bin"
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qF 'Hello, world!' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="salida esperada ausente"
                    fi
                fi
            fi
            ;;
        jq)
            bin=$(find_out_bin "$out" jq) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/jq"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="jq --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -q 'jq-' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="jq -cn --arg name canaria '{msg:\$name,sum:(2+3)}'"
                    run_iso 60 "$o" "$bin" -cn --arg name canaria \
                        '{msg:$name,sum:(2+3)}'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qF '"msg":"canaria"' "$o" \
                            && grep -qF '"sum":5' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="transformación JSON inesperada"
                    fi
                fi
            fi
            ;;
        git)
            bin=$(find_out_bin "$out" git) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/git"; EX_NOTE="binario ausente en el output"
            else
                EXTRA_ENV=( "GIT_CONFIG_NOSYSTEM=1" "GIT_PAGER=cat" )
                EX_OP="git --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'git version' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    local repo="$work/git-repo"
                    rm -rf "$repo" 2>/dev/null || true
                    mkdir -p "$repo"
                    printf 'canary-git-content\n' > "$repo/file.txt"
                    okflag=1
                    run_iso 60 "$o" "$bin" init -q "$repo"; rc=$?
                    [ "$rc" -eq 0 ] || okflag=0
                    run_iso 60 "$o" "$bin" -C "$repo" config user.email \
                        canary@example.invalid; rc=$?
                    [ "$rc" -eq 0 ] || okflag=0
                    run_iso 60 "$o" "$bin" -C "$repo" config user.name \
                        canary; rc=$?
                    [ "$rc" -eq 0 ] || okflag=0
                    run_iso 60 "$o" "$bin" -C "$repo" add file.txt; rc=$?
                    [ "$rc" -eq 0 ] || okflag=0
                    run_iso 60 "$o" "$bin" -C "$repo" commit -q -m canary; rc=$?
                    [ "$rc" -eq 0 ] || okflag=0
                    FU_OP="git init/add/commit y rev-parse HEAD"
                    run_iso 60 "$o" "$bin" -C "$repo" rev-parse --verify HEAD
                    rc=$?
                    if [ "$okflag" -eq 1 ] && [ "$rc" -eq 0 ] \
                            && grep -Eq '^[0-9a-f]{40}$' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="flujo git incompleto"
                    fi
                    EXTRA_ENV=()
                fi
            fi
            ;;
        clang)
            bin=$(find_out_bin "$out" clang) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/clang"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="clang --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'clang version' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="clang compila y ejecuta fixture C con sysroot/toolchain del catálogo"
                    local ndk crt lld sysroot res inc reslib
                    ndk=$(helper_out ndk-sysroot 2>> "$CUR_LOG" || true)
                    crt=$(helper_out libcompiler-rt 2>> "$CUR_LOG" || true)
                    lld=$(helper_out lld 2>> "$CUR_LOG" || true)
                    if [ -z "$ndk" ] || [ -z "$crt" ] || [ -z "$lld" ]; then
                        FU_STATUS=fail; FU_RC=1
                        FU_NOTE="helpers del catálogo ndk-sysroot/libcompiler-rt/lld no disponibles"
                    elif [ ! -d "$ndk/include" ] || [ ! -d "$ndk/lib" ]; then
                        FU_STATUS=fail; FU_RC=1
                        FU_NOTE="ndk-sysroot sin include/ o lib/: $ndk"
                    else
                        inc=""
                        for d in "$out"/lib/clang/*/include; do
                            [ -f "$d/stddef.h" ] && { inc=$d; break; }
                        done
                        reslib=""
                        for d in "$crt"/lib/clang/*/lib; do
                            if [ -d "$d/linux" ] \
                                    && ls "$d"/linux/libclang_rt.builtins-*.a >/dev/null 2>&1; then
                                reslib=$d; break
                            fi
                        done
                        if [ -z "$inc" ] || [ -z "$reslib" ]; then
                            FU_STATUS=fail; FU_RC=1
                            FU_NOTE="resource-dir incompleto (clang include/libcompiler-rt)"
                        else
                            sysroot="$work/clang-sysroot"
                            res="$work/clang-resource"
                            rm -rf "$sysroot" "$res" 2>/dev/null || true
                            mkdir -p "$sysroot/usr" "$res"
                            ln -s "$ndk/include" "$sysroot/usr/include"
                            ln -s "$ndk/lib" "$sysroot/usr/lib"
                            ln -s "$inc" "$res/include"
                            ln -s "$reslib" "$res/lib"
                            local src="$work/clang-hello.c" exe="$work/clang-hello"
                            cat > "$src" <<'CEOF'
#include <stdio.h>
int main(void) { puts("canary-clang-ok"); return 0; }
CEOF
                            EXTRA_ENV=( "PATH=$lld/bin:$out/bin:$PREFIX/bin:/system/bin:/system/xbin" )
                            run_iso 180 "$o" "$bin" \
                                "--sysroot=$sysroot" \
                                "-resource-dir=$res" \
                                -fuse-ld=lld -fno-termux-rpath \
                                -o "$exe" "$src"
                            rc=$?
                            if [ "$rc" -eq 0 ] && [ -x "$exe" ]; then
                                EXTRA_ENV=()
                                run_iso 60 "$o" "$exe"
                                rc2=$?
                                if [ "$rc2" -eq 0 ] && grep -qF 'canary-clang-ok' "$o"; then
                                    FU_STATUS=pass; FU_RC=0
                                else
                                    FU_STATUS=fail; FU_RC=$rc2; FU_NOTE="binario compilado no ejecutó"
                                fi
                            else
                                FU_STATUS=fail; FU_RC=$rc
                                FU_NOTE="compilación C falló con toolchain del catálogo"
                            fi
                            EXTRA_ENV=()
                        fi
                    fi
                fi
            fi
            ;;
        cmake)
            bin=$(find_out_bin "$out" cmake) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/cmake"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="cmake --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'cmake version' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    ninja_bin=$(find_out_bin "${OUTS[ninja]:-/nonexistent}" ninja) || ninja_bin=""
                    local cmake_prefix=""
                    cmake_prefix=$(helper_out ndk-sysroot 2>> "$CUR_LOG" || true)
                    if [ -z "$ninja_bin" ]; then
                        FU_OP="cmake configure+build con Ninja"
                        FU_NOTE="output de ninja no disponible para el generador"
                        FU_STATUS=skip; FU_RC=127
                    elif [ -z "$cmake_prefix" ] \
                            || [ ! -f "$cmake_prefix/include/android/api-level.h" ]; then
                        FU_OP="cmake configure+build con Ninja y sysroot del catálogo"
                        FU_STATUS=fail; FU_RC=1
                        FU_NOTE="ndk-sysroot del catálogo sin include/android/api-level.h (PREFIX de CMake)"
                    else
                        local proj="$work/cmake-proj" bdir="$work/cmake-build"
                        rm -rf "$proj" "$bdir" 2>/dev/null || true
                        mkdir -p "$proj"
                        cat > "$proj/CMakeLists.txt" <<'CMEOF'
cmake_minimum_required(VERSION 3.10)
project(canary NONE)
add_custom_target(canary ALL
  COMMAND ${CMAKE_COMMAND} -E make_directory "${CMAKE_BINARY_DIR}/out"
  COMMAND ${CMAKE_COMMAND} -E touch "${CMAKE_BINARY_DIR}/out/canary-cmake-ok")
CMEOF
                        # CMake de Termux lee $PREFIX/include/android/api-level.h
                        # para determinar Android: en store-only PREFIX es el
                        # sysroot del catálogo (patrón termuxpkgs), no $PREFIX
                        # mutable ni vacío.
                        EXTRA_ENV=(
                            "PREFIX=$cmake_prefix"
                            "TERMUX_PREFIX=$cmake_prefix"
                            "TERMUX__PREFIX=$cmake_prefix"
                        )
                        printf 'cmake PREFIX=%s\n' "$cmake_prefix" >> "$CUR_LOG"
                        FU_OP="cmake -G Ninja configure + cmake --build target trivial (PREFIX=ndk-sysroot)"
                        run_iso 120 "$o" "$bin" -S "$proj" -B "$bdir" \
                            -G Ninja -DCMAKE_MAKE_PROGRAM="$ninja_bin"
                        rc=$?
                        if [ "$rc" -eq 0 ]; then
                            run_iso 120 "$o" "$bin" --build "$bdir"
                            rc2=$?
                            if [ "$rc2" -eq 0 ] \
                                    && [ -f "$bdir/out/canary-cmake-ok" ]; then
                                FU_STATUS=pass; FU_RC=0
                            else
                                FU_STATUS=fail; FU_RC=$rc2
                                FU_NOTE="cmake --build no produjo salida"
                            fi
                        else
                            FU_STATUS=fail; FU_RC=$rc; FU_NOTE="cmake configure falló"
                        fi
                        EXTRA_ENV=()
                    fi
                fi
            fi
            ;;
        ninja)
            bin=$(find_out_bin "$out" ninja) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/ninja"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="ninja --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -Eq '^[0-9]+\.[0-9]+' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    local nproj="$work/ninja-proj"
                    rm -rf "$nproj" 2>/dev/null || true
                    mkdir -p "$nproj"
                    cat > "$nproj/build.ninja" <<'NEOF'
rule touch
  command = echo canary-ninja-ok > $out
build out.txt: touch
default out.txt
NEOF
                    FU_OP="ninja builds build.ninja trivial"
                    run_iso 60 "$o" "$bin" -C "$nproj"
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qxF 'canary-ninja-ok' \
                            "$nproj/out.txt" 2>/dev/null; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="build ninja inesperado"
                    fi
                fi
            fi
            ;;
        nano)
            bin=$(find_out_bin "$out" nano) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/nano"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="nano --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'GNU nano' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                FU_OP="nano no tiene edición headless; solo --version"
                FU_NOTE="sin operación funcional headless aplicable"
                FU_STATUS=skip; FU_RC=$EX_RC
            fi
            ;;
        vim)
            # El paquete vim de Termux no trae bin/vim en el store: el binario
            # real es libexec/vim/vim y /usr/bin/vim lo crea update-alternatives
            # en postinst. Se ejecuta el binario real del output con su runtime.
            bin=$(find_out_exec "$out" bin/vim bin/vim.basic bin/vi \
                libexec/vim/vim) || bin=""
            local vim_rt=""
            for d in "$out"/share/vim/vim*; do
                [ -d "$d" ] && { vim_rt=$d; break; }
            done
            if [ -z "$bin" ]; then
                EX_OP="bin/vim|libexec/vim/vim"; EX_NOTE="binario ausente en el output"
            else
                EXTRA_ENV=()
                [ -n "$vim_rt" ] && EXTRA_ENV+=( "VIMRUNTIME=$vim_rt" )
                printf 'vim bin=%s VIMRUNTIME=%s\n' "$bin" "${vim_rt:-<none>}" >> "$CUR_LOG"
                EX_OP="$(printf '%s' "${bin#"$out"/}") --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'vim' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    f="$work/vim-edit.txt"
                    printf 'initial\n' > "$f"
                    FU_OP="$(printf '%s' "${bin#"$out"/}") -es edición headless (sustitución + wq)"
                    run_iso 60 "$o" "$bin" -Nu NONE -n -i NONE -es "$f" \
                        -c '%s/initial/canary-vim-ok/' -c 'wq'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qxF 'canary-vim-ok' "$f" 2>/dev/null; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="edición headless no escribió el fixture"
                    fi
                fi
                EXTRA_ENV=()
            fi
            ;;
        neovim)
            # bin/nvim es un wrapper S1 que apunta a $PREFIX/libexec/nvim/nvim
            # (mutable y ausente en store-only). El binario real del output es
            # libexec/nvim/nvim; se usa con su runtime y libluajit del cierre.
            bin=$(find_out_exec "$out" libexec/nvim/nvim bin/nvim bin/neovim) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="libexec/nvim/nvim|bin/nvim"; EX_NOTE="binario ausente en el output"
            else
                local nvim_rt="" luajit_lib=""
                for d in "$out"/share/nvim/runtime "$out"/share/nvim; do
                    [ -d "$d" ] && { nvim_rt=$d; break; }
                done
                luajit_lib=$(closure_lib_file "$out" lib/libluajit.so || true)
                EXTRA_ENV=(
                    "XDG_CONFIG_HOME=$work/xdg-config"
                    "XDG_DATA_HOME=$work/xdg-data"
                    "XDG_STATE_HOME=$work/xdg-state"
                    "XDG_CACHE_HOME=$work/xdg-cache"
                )
                [ -n "$nvim_rt" ] && EXTRA_ENV+=( "VIMRUNTIME=$nvim_rt" )
                if [ -n "$luajit_lib" ]; then
                    if [ -f "$PREFIX/lib/libtermux-exec.so" ]; then
                        EXTRA_ENV+=( "LD_PRELOAD=$PREFIX/lib/libtermux-exec.so:$luajit_lib" )
                    else
                        EXTRA_ENV+=( "LD_PRELOAD=$luajit_lib" )
                    fi
                fi
                printf 'neovim bin=%s VIMRUNTIME=%s luajit=%s\n' \
                    "$bin" "${nvim_rt:-<none>}" "${luajit_lib:-<none>}" >> "$CUR_LOG"
                EX_OP="$(printf '%s' "${bin#"$out"/}") --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'nvim' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    f="$work/nvim-edit.txt"
                    printf 'initial\n' > "$f"
                    FU_OP="$(printf '%s' "${bin#"$out"/}") --headless edición (sustitución + wq)"
                    run_iso 60 "$o" "$bin" --headless -u NONE -i NONE -n "$f" \
                        -c '%s/initial/canary-nvim-ok/' -c 'wq'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qxF 'canary-nvim-ok' "$f" 2>/dev/null; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="edición headless no escribió el fixture"
                    fi
                fi
                EXTRA_ENV=()
            fi
            ;;
        python)
            bin=$(find_out_bin "$out" python3 python) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/python3"; EX_NOTE="binario ausente en el output"
            else
                EXTRA_ENV=( "PYTHONDONTWRITEBYTECODE=1" )
                pyhome=""
                for d in "$out"/lib/python3*; do
                    [ -d "$d" ] && { pyhome=$out; break; }
                done
                [ -n "$pyhome" ] && EXTRA_ENV+=( "PYTHONHOME=$pyhome" )
                EX_OP="python3 --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -q 'Python 3\.' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="python3 -c zlib roundtrip + sys.version_info"
                    run_iso 60 "$o" "$bin" -c \
                        'import sys,zlib; d=b"canary-python-ok"; assert zlib.decompress(zlib.compress(d))==d; print("canary-python-ok", sys.version_info[0])'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qF 'canary-python-ok 3' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="operación Python falló"
                    fi
                fi
                EXTRA_ENV=()
            fi
            ;;
        nodejs)
            bin=$(find_out_bin "$out" node) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/node"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="node --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -Eq '^v[0-9]+\.' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="node -e sha256 con crypto"
                    run_iso 60 "$o" "$bin" -e \
                        'const c=require("crypto");const h=c.createHash("sha256").update("canary-node-ok").digest("hex");console.log("canary-node-ok",h.length===64);'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qF 'canary-node-ok true' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="operación Node falló"
                    fi
                fi
            fi
            ;;
        openjdk-21)
            jdk=""
            for cand in "$out/lib/jvm/java-21-openjdk" \
                        "$out/lib/jvm/java-17-openjdk" \
                        "$out/lib/jvm"/java-*-openjdk; do
                if [ -x "$cand/bin/java" ]; then jdk=$cand; break; fi
            done
            if [ -z "$jdk" ]; then
                EX_OP="bin/javac"; EX_NOTE="JDK (lib/jvm/*/bin/java) ausente en el output"
            else
                ld_java="$jdk/lib:$jdk/lib/server:$CUR_LD_PATH"
                EXTRA_ENV=(
                    "JAVA_HOME=$jdk"
                    "PATH=$jdk/bin:$out/bin:$PREFIX/bin:/system/bin:/system/xbin"
                    "LD_LIBRARY_PATH=$ld_java"
                )
                EX_OP="java -version"
                run_iso 60 "$o" "$jdk/bin/java" -version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -Eqi 'version "?(21|17)\.|openjdk version' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida -version inesperada"
                fi
                if [ "$EX_STATUS" = pass ] && [ -x "$jdk/bin/javac" ]; then
                    local jdir="$work/java"
                    rm -rf "$jdir" 2>/dev/null || true
                    mkdir -p "$jdir/src" "$jdir/classes"
                    cat > "$jdir/src/Hello.java" <<'JEOF'
public class Hello {
  public static void main(String[] args) {
    System.out.println("canary-java-ok");
  }
}
JEOF
                    FU_OP="javac + java Hello offline"
                    run_iso 120 "$o" "$jdk/bin/javac" -d "$jdir/classes" \
                        "$jdir/src/Hello.java"
                    rc=$?
                    if [ "$rc" -eq 0 ]; then
                        run_iso 120 "$o" "$jdk/bin/java" -cp "$jdir/classes" Hello
                        rc2=$?
                        if [ "$rc2" -eq 0 ] && grep -qF 'canary-java-ok' "$o"; then
                            FU_STATUS=pass; FU_RC=0
                        else
                            FU_STATUS=fail; FU_RC=$rc2; FU_NOTE="java Hello falló"
                        fi
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="javac falló"
                    fi
                elif [ "$EX_STATUS" = pass ]; then
                    FU_STATUS=fail; FU_RC=127; FU_OP="javac + java Hello offline"
                    FU_NOTE="javac ausente en el JDK"
                fi
                EXTRA_ENV=()
            fi
            ;;
        ffmpeg)
            bin=$(find_out_bin "$out" ffmpeg) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/ffmpeg"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="ffmpeg -version"
                run_iso 60 "$o" "$bin" -version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'ffmpeg version' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida -version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="ffmpeg lavfi sine -> null"
                    run_iso 120 "$o" "$bin" -nostdin -hide_banner \
                        -loglevel error -f lavfi \
                        -i 'sine=frequency=440:duration=0.2' -f null -
                    rc=$?
                    if [ "$rc" -eq 0 ]; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="filtro loudnorm/sine a null falló"
                    fi
                fi
            fi
            ;;
        mpv)
            bin=$(find_out_bin "$out" mpv) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/mpv"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="mpv --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'mpv' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    wav="$work/canary.wav"
                    if "$PYBIN" - "$wav" <<'PY'
import math
import struct
import sys
import wave

with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 8000)))
        for i in range(1600))
    w.writeframes(frames)
PY
                    then
                        EXTRA_ENV=(
                            "XDG_CONFIG_HOME=$work/xdg-config"
                            "XDG_DATA_HOME=$work/xdg-data"
                            "XDG_STATE_HOME=$work/xdg-state"
                            "XDG_CACHE_HOME=$work/xdg-cache"
                        )
                        FU_OP="mpv --no-config --vo=null --ao=null WAV 0.1s"
                        run_iso 90 "$o" "$bin" --no-config --no-terminal \
                            --vo=null --ao=null --audio-display=no \
                            --length=0.1 "$wav"
                        rc=$?
                        EXTRA_ENV=()
                        if [ "$rc" -eq 0 ]; then
                            FU_STATUS=pass; FU_RC=0
                        else
                            FU_STATUS=fail; FU_RC=$rc
                            FU_NOTE="reproducción headless con vo/ao null falló"
                        fi
                    else
                        FU_OP="mpv WAV headless"
                        FU_STATUS=fail; FU_RC=1; FU_NOTE="no se pudo generar WAV fixture"
                    fi
                fi
            fi
            ;;
        curl)
            bin=$(find_out_bin "$out" curl) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/curl"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="curl --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi '^curl ' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="curl GET http loopback 127.0.0.1 offline"
                    if start_http_server curl; then
                        run_iso 60 "$o" "$bin" -fsS --max-time 15 \
                            "http://127.0.0.1:$HTTP_PORT/canary.txt"
                        rc=$?
                        stop_http_server
                        if [ "$rc" -eq 0 ] && grep -qF 'canary-http-ok' "$o"; then
                            FU_STATUS=pass; FU_RC=0
                        else
                            FU_STATUS=fail; FU_RC=$rc; FU_NOTE="GET loopback inesperado"
                        fi
                    else
                        FU_STATUS=fail; FU_RC=1; FU_NOTE="servidor HTTP loopback no arrancó"
                    fi
                fi
            fi
            ;;
        wget)
            bin=$(find_out_bin "$out" wget) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/wget"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="wget --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'GNU Wget' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="wget descarga http loopback 127.0.0.1 offline"
                    f="$work/wget-canary.txt"
                    rm -f "$f" 2>/dev/null || true
                    if start_http_server wget; then
                        run_iso 60 "$o" "$bin" -q -O "$f" --timeout=15 \
                            --tries=1 "http://127.0.0.1:$HTTP_PORT/canary.txt"
                        rc=$?
                        stop_http_server
                        if [ "$rc" -eq 0 ] \
                                && grep -qxF 'canary-http-ok' "$f" 2>/dev/null; then
                            FU_STATUS=pass; FU_RC=0
                        else
                            FU_STATUS=fail; FU_RC=$rc; FU_NOTE="descarga loopback inesperada"
                        fi
                    else
                        FU_STATUS=fail; FU_RC=1; FU_NOTE="servidor HTTP loopback no arrancó"
                    fi
                fi
            fi
            ;;
        openssh)
            bin=$(find_out_bin "$out" ssh) || bin=""
            local keygen
            keygen=$(find_out_bin "$out" ssh-keygen) || keygen=""
            if [ -z "$bin" ] || [ -z "$keygen" ]; then
                EX_OP="bin/ssh + bin/ssh-keygen"; EX_NOTE="binarios ausentes en el output"
            else
                EX_OP="ssh -V"
                run_iso 60 "$o" "$bin" -V
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'OpenSSH' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida -V inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    local kdir="$work/ssh"
                    rm -rf "$kdir" 2>/dev/null || true
                    mkdir -p "$kdir"
                    chmod 700 "$kdir"
                    FU_OP="ssh-keygen ed25519 + ssh-keygen -y + ssh -G offline"
                    run_iso 60 "$o" "$keygen" -q -t ed25519 -N "" \
                        -f "$kdir/id_ed25519"
                    rc=$?
                    okflag=1
                    [ "$rc" -eq 0 ] || okflag=0
                    if [ "$okflag" -eq 1 ]; then
                        run_iso 60 "$o" "$keygen" -y -f "$kdir/id_ed25519"
                        rc=$?
                        [ "$rc" -eq 0 ] || okflag=0
                        grep -q '^ssh-ed25519 ' "$o" || okflag=0
                    fi
                    if [ "$okflag" -eq 1 ]; then
                        run_iso 60 "$o" "$bin" -G -p 2222 canary.invalid
                        rc=$?
                        [ "$rc" -eq 0 ] || okflag=0
                        grep -Eqi '^hostname canary\.invalid' "$o" || okflag=0
                    fi
                    if [ "$okflag" -eq 1 ]; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="flujo ssh offline incompleto"
                    fi
                fi
            fi
            ;;
        bash)
            bin=$(find_out_bin "$out" bash) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/bash"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="bash --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -qi 'GNU bash' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="bash -c operación con variable/printf"
                    run_iso 60 "$o" "$bin" --noprofile --norc -c \
                        's=canary; printf "%s-%s-ok\n" "$s" bash'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qxF 'canary-bash-ok' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="operación bash inesperada"
                    fi
                fi
            fi
            ;;
        zsh)
            bin=$(find_out_bin "$out" zsh) || bin=""
            if [ -z "$bin" ]; then
                EX_OP="bin/zsh"; EX_NOTE="binario ausente en el output"
            else
                EX_OP="zsh --version"
                run_iso 60 "$o" "$bin" --version
                rc=$?
                if [ "$rc" -eq 0 ] && grep -q 'zsh' "$o"; then
                    EX_STATUS=pass; EX_RC=0
                else
                    EX_STATUS=fail; EX_RC=$rc; EX_NOTE="salida --version inesperada"
                fi
                if [ "$EX_STATUS" = pass ]; then
                    FU_OP="zsh -f -c print"
                    run_iso 60 "$o" "$bin" -f -c \
                        's=canary; print -- "$s-zsh-ok"'
                    rc=$?
                    if [ "$rc" -eq 0 ] && grep -qxF 'canary-zsh-ok' "$o"; then
                        FU_STATUS=pass; FU_RC=0
                    else
                        FU_STATUS=fail; FU_RC=$rc; FU_NOTE="operación zsh inesperada"
                    fi
                fi
            fi
            ;;
        *)
            EX_OP="operación no definida"; EX_NOTE="canario sin operación"
            FU_OP="depende de executable"; FU_NOTE="canario sin operación funcional"
            ;;
    esac

    if [ "$EX_STATUS" != pass ] && [ "$FU_STATUS" = pass ]; then
        FU_STATUS=fail; FU_NOTE="functional no puede ser pass sin executable pass"
    fi
}

# --------------------------------------------------- fase 1: materialización --
for spec in "${CANARY_SPECS[@]}"; do
    IFS='|' read -r fam name attr kind <<< "$spec"
    log="$logs/$name.log"
    : > "$log"
    echo "== materializando $name (termux#$attr, familia $fam, $kind)"
    expected=""
    if timeout -k 10 60 nix eval --raw "termux#${attr}.outPath" \
            > "$work/$name.expected.out" 2> "$work/$name.expected.err"; then
        expected=$(tr -d '\r\n' < "$work/$name.expected.out")
        printf 'expectedOutPath=%s\n' "$expected" >> "$log"
    else
        rc=$?
        printf 'nix eval termux#%s.outPath falló (rc=%s)\n' "$attr" "$rc" >> "$log"
        sed 's/^/  /' "$work/$name.expected.err" >> "$log" 2>/dev/null || true
    fi
    EXPECTED[$name]=$expected
    if [ -z "$expected" ]; then
        BUILD_OK[$name]=0
        BUILD_NOTE[$name]="outPath esperado vacío o nix eval falló"
        continue
    fi
    case "$expected" in
        "$store"/*) ;;
        *)
            BUILD_OK[$name]=0
            BUILD_NOTE[$name]="outPath esperado fuera del store: $expected"
            continue
            ;;
    esac
    if timeout -k 10 600 nix build --no-link --no-write-lock-file \
            --max-jobs 0 --print-out-paths "termux#$attr" \
            > "$work/$name.build.out" 2> "$work/$name.build.err"; then
        out=$(grep -E '/nix/store/[0-9a-z]{32}-' "$work/$name.build.out" \
            | tail -n 1 | tr -d '\r' || true)
        printf 'nix build termux#%s -> %s\n' "$attr" "${out:-<vacío>}" >> "$log"
        if [ -n "$out" ] && [ "$out" = "$expected" ] \
                && [ -d "$out" ]; then
            case "$out" in
                "$store"/*)
                    OUTS[$name]=$out
                    BUILD_OK[$name]=1
                    ;;
                *)
                    BUILD_OK[$name]=0
                    BUILD_NOTE[$name]="outPath materializado fuera del store: $out"
                    ;;
            esac
        else
            BUILD_OK[$name]=0
            BUILD_NOTE[$name]="outPath construido '${out:-vacío}' != esperado '$expected' o ausente"
        fi
    else
        rc=$?
        BUILD_OK[$name]=0
        BUILD_NOTE[$name]="nix build termux#$attr falló (rc=$rc)"
        printf 'nix build termux#%s falló (rc=%s)\n' "$attr" "$rc" >> "$log"
        sed 's/^/  /' "$work/$name.build.err" >> "$log" 2>/dev/null || true
    fi
    if [ "${BUILD_OK[$name]:-0}" = 1 ]; then
        echo "== materializado $name: ${OUTS[$name]}"
    else
        echo "== build FALLÓ $name: ${BUILD_NOTE[$name]}"
    fi
done

# --------------------------------------------------- fase 2: ejecución -------
for spec in "${CANARY_SPECS[@]}"; do
    IFS='|' read -r fam name attr kind <<< "$spec"
    if [ "${BUILD_OK[$name]:-0}" = 1 ]; then
        run_canary_checks "$name" "${OUTS[$name]}" "${EXPECTED[$name]}"
        ex_out="${OUTS[$name]}"
    else
        EX_STATUS=fail; FU_STATUS=skip
        EX_RC=1; FU_RC=1
        EX_OP="nix build termux#$attr"
        EX_NOTE="${BUILD_NOTE[$name]:-build falló}"
        FU_OP="depende de executable"
        FU_NOTE="omitido: build no produjo outPath verificado"
        CUR_LOG="$logs/$name.log"
        printf '== %s: %s\n' "$name" "$EX_NOTE" >> "$CUR_LOG"
        ex_out=""
    fi
    ex_expected="${EXPECTED[$name]:-}"
    if [ "$EX_STATUS" = pass ] && [ -n "$ex_out" ] \
            && [ "$ex_out" != "$ex_expected" ]; then
        EX_STATUS=fail; EX_RC=1
        EX_NOTE="outPath != expectedOutPath en ejecución"
    fi
    record_and_print "$name" executable "$EX_STATUS" "$EX_RC" "$ex_out" \
        "$ex_expected" "$EX_OP" "$EX_NOTE" "android-canaries-logs/$name.log"
    record_and_print "$name" functional "$FU_STATUS" "$FU_RC" "$ex_out" \
        "$ex_expected" "$FU_OP" "$FU_NOTE" "android-canaries-logs/$name.log"
done

if render_manifest "$records" "$manifest" "$run_id" "$run_date" \
        "$arch" "$store"; then
    echo "== manifiesto de evidencia: $manifest"
else
    bad "no se pudo escribir el manifiesto fail-closed"
fi

finish
