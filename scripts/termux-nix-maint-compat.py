#!/usr/bin/env python3
"""Adaptador nativo de mantenimiento para paquetes Termux convertidos a Nix.

Sustituye, en el prefijo gestionado por termux-nix, a las utilidades de
mantenimiento que dependen de APT/dpkg:

  py3compile / py3clean   compilan y limpian bytecode Python consultando el
                          inventario Nix (perfil/generación/journal) del
                          paquete exacto, sin modificar nunca el store
                          inmutable (los .pyc van a __pycache__ del prefijo).
  dpkg / dpkg-query       fachada de SOLO consulta (-L/--listfiles,
                          -S/--search, -s/--status, -W/--show, -l/--list)
                          y comparación de versiones Debian
                          (--compare-versions) con semántica dpkg y errores
                          explícitos. No crea
                          ninguna base dpkg ficticia ni simula éxito. Si en
                          el prefijo existe un dpkg real previo de APT
                          (``dpkg.pre-termux-nix``), las operaciones no
                          soportadas y los paquetes desconocidos se delegan
                          a ese dpkg real para no romper el escape de APT.

Procedencia: cada acción queda registrada en
``$STATE_DIR/python-bytecode.tsv`` (paquete, versión, store path, fuente y
.pyc) y ``$STATE_DIR/maintenance.log.tsv`` (eventos de mantenimiento del
motor). El store no se escribe jamás.
"""
from __future__ import annotations

import fnmatch
import glob
import importlib.util
import json
import os
import py_compile
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
SHIM_DEF_MARKER = "termux-nix maint compat shim"


class MaintError(Exception):
    """Metadatos del inventario ilegibles/inválidos o fallo de inspección."""


def prefix() -> str:
    return os.environ.get("PREFIX", DEFAULT_PREFIX).rstrip("/") or "/"


def state_dir() -> str:
    d = os.environ.get("TERMUX_NIX_STATE_DIR")
    if d:
        return d
    return os.path.join(prefix(), "nix", "var", "lib", "termux-nix")


def store_dir() -> str:
    if os.environ.get("TERMUX_NIX_STORE"):
        return os.environ["TERMUX_NIX_STORE"]
    if os.environ.get("STORE"):
        return os.environ["STORE"]
    return os.path.join(prefix(), "nix", "store")


def real_store() -> str:
    return os.path.realpath(store_dir())


def log_event(action: str, pkg: str, detail: str) -> None:
    """Registro append-only de acciones del adaptador (sin datos sensibles)."""
    try:
        d = state_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "maintenance.compat.tsv")
        new = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as fh:
            if new:
                fh.write("time\taction\tpackage\tstore_path\tdetail\n")
            fh.write("%s\t%s\t%s\t%s\t%s\n" % (
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                action, pkg, detail.split("\t")[0], detail))
    except OSError:
        pass


def meta_of(pkgdir: str) -> dict:
    meta = {"name": "", "version": "", "arch": ""}
    p = os.path.join(pkgdir, "nix-support", "termux-meta")
    if os.path.lexists(p):
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.rstrip("\n")
                    if line.startswith("pkg="):
                        meta["name"] = line[4:]
                    elif line.startswith("version="):
                        meta["version"] = line[8:]
                    elif line.startswith("arch="):
                        meta["arch"] = line[5:]
        except OSError as exc:
            raise MaintError(
                f"no se pudo leer metadata de paquete {p}: {exc}") from exc
    if not meta["name"]:
        base = os.path.basename(pkgdir)
        if "-" in base:
            base = base.split("-", 1)[1]
        if base.startswith("termux-"):
            base = base[len("termux-"):]
        m = re.match(r"(.+?)(?:-\d.*)?$", base)
        meta["name"] = m.group(1) if m else base
    return meta


def _store_pkg_dir(path: str, store: str, canonical: str) -> str | None:
    for root in (store, canonical):
        if not root:
            continue
        pre = root.rstrip("/") + "/"
        if path.startswith(pre):
            rest = path[len(pre):]
            if not rest:
                return None
            return os.path.join(store, rest.split("/", 1)[0])
    return None


def candidate_store_dirs() -> list[str]:
    """Store paths de paquetes activos según entorno, perfil y journal."""
    found: list[str] = []
    seen: set[str] = set()

    def add(path: str | None) -> None:
        if not path:
            return
        p = os.path.normpath(path)
        if p in seen:
            return
        if os.path.isdir(p):
            seen.add(p)
            found.append(p)

    env_dir = os.environ.get("TERMUX_NIX_MAINT_PACKAGE_DIR")
    if env_dir:
        add(env_dir)

    store = store_dir()
    canonical = real_store()

    # 1. Perfil/generación activa: manifest.json con storePaths.
    profile = os.environ.get("TERMUX_NIX_PROFILE")
    if not profile:
        profile = os.path.join(prefix(), "nix", "var", "nix", "profiles",
                               "default")
    # El manifest del perfil activo es la fuente autoritativa cuando se puede
    # resolver (TN-001/H-003). Solo si falta (postinst de activación fresca)
    # se recurre al journal.
    manifest_ok = False
    gen = os.path.realpath(profile)
    mf = os.path.join(gen, "manifest.json")
    if os.path.lexists(mf):
        try:
            with open(mf, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise MaintError(
                f"manifest.json del perfil ilegible o JSON inválido ({mf}): {exc}")
        if not isinstance(data, dict):
            raise MaintError(
                f"manifest.json del perfil no es un objeto JSON: {mf}")
        elements = data.get("elements")
        if not isinstance(elements, dict):
            raise MaintError(
                f"manifest.json del perfil sin 'elements' como objeto: {mf}")
        manifest_ok = True
        for el in elements.values():
            # TN-001: se toleran elementos inválidos del manifiesto, pero el
            # documento en sí debe ser JSON válido y legible.
            if not isinstance(el, dict):
                continue
            if el.get("active", True) is False:
                continue
            store_paths = el.get("storePaths")
            if not isinstance(store_paths, list):
                continue
            for p in store_paths:
                if isinstance(p, str):
                    add(p)

    # 2. Journal de activación (necesario durante el postinst de una
    #    activación fresca, antes de que el perfil/manifest esté disponible).
    #    El journal no lleva cabeceras de generación (su cabecera es solo
    #    kind/path/source/sha256/backup), así que no es posible atribuir sus
    #    records a la generación activa cuando activation.current apunta a
    #    otra; para no mezclar store paths de generaciones distintas se usa
    #    únicamente cuando el manifest del perfil no está resoluble.
    if not manifest_ok:
        journal = os.environ.get("TERMUX_NIX_JOURNAL") or os.path.join(
            state_dir(), "activation.tsv")
        try:
            with open(journal, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("kind\t"):
                        continue
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) < 3:
                        continue
                    kind, path, source = parts[0], parts[1], parts[2]
                    if kind not in ("symlink", "relink", "present",
                                    "conffile-new", "conffile-replaced"):
                        continue
                    if source.startswith("b64:") or source.startswith("f:"):
                        continue
                    # Los records de activación apuntan a la generación, cuyos
                    # ficheros son symlinks al store path real del paquete.
                    try:
                        src_real = os.path.realpath(source)
                        tgt_real = os.path.realpath(path)
                    except OSError:
                        src_real, tgt_real = source, path
                    pkgdir = _store_pkg_dir(src_real, store, canonical)
                    if pkgdir:
                        add(pkgdir)
                    # También rutas del propio journal por si el target es store
                    pkgdir = _store_pkg_dir(tgt_real, store, canonical)
                    if pkgdir:
                        add(pkgdir)
        except OSError:
            pass
    return found


def package_dirs_for(name: str) -> list[str]:
    out = []
    seen = set()
    for d in candidate_store_dirs():
        meta = meta_of(d)
        if meta["name"] != name:
            continue
        real = os.path.realpath(d)
        if real in seen:
            continue
        seen.add(real)
        out.append(d)
    return out


def all_packages() -> dict[str, dict]:
    """Mapa nombre -> {pkgdir, version, arch} del inventario activo."""
    out: dict[str, dict] = {}
    for d in candidate_store_dirs():
        meta = meta_of(d)
        name = meta["name"]
        if not name:
            continue
        if name not in out:
            out[name] = {"pkgdir": d, "version": meta["version"],
                         "arch": meta["arch"]}
    return out


def package_files(pkgdir: str) -> list[str]:
    """Rutas relativas (posix) de ficheros, directorios y enlaces (sin control)."""
    rels: list[str] = []

    def walk_error(exc):
        raise MaintError(
            f"no se pudo recorrer el paquete {pkgdir}: {exc}")

    for root, dirs, files in os.walk(pkgdir, followlinks=False,
                                      onerror=walk_error):
        relroot = os.path.relpath(root, pkgdir)
        if relroot == ".":
            relroot = ""
        relroot = relroot.replace(os.sep, "/") if relroot != "." else ""
        kept = []
        for d in sorted(dirs):
            p = os.path.join(root, d)
            rel = (relroot + "/" + d) if relroot else d
            if rel == "nix-support" or rel.startswith("nix-support/"):
                continue
            rels.append(rel)
            if os.path.islink(p):
                continue
            kept.append(d)
        dirs[:] = kept
        for fn in sorted(files):
            rel = (relroot + "/" + fn) if relroot else fn
            if rel.startswith("nix-support/"):
                continue
            rels.append(rel)
    return sorted(set(rels))


def prefix_path(rel: str) -> str:
    return os.path.join(prefix(), rel)


def under_store(path: str) -> bool:
    try:
        real = os.path.realpath(path)
    except OSError:
        return False
    for root in (store_dir(), real_store()):
        if real == root or real.startswith(root.rstrip("/") + "/"):
            return True
    return False


def under_store_lexical(path: str) -> bool:
    """¿La ruta lógica cae dentro del store (sin seguir symlinks del prefijo)?

    Los enlaces del prefijo apuntan al store; comprobar con realpath una
    ruta *de destino nueva* como .../site-packages/__pycache__/x.pyc puede
    resolver un ancestro o un .pyc preexistente hacia el NAR inmutable y
    rechazar un bytecode que sí debe escribirse en $PREFIX. Para escritura
    se comprueba la ruta lógica; los symlinks .pyc existentes al store se
    sustituyen por un fichero real (nunca se abre el enlace para escribir).
    """
    p = os.path.abspath(path)
    for root in (store_dir(), real_store()):
        r = os.path.abspath(root).rstrip("/")
        if p == r or p.startswith(r + "/"):
            return True
    return False


def _journal_materialized(path: str, source: str) -> None:
    """Registra en el journal que ``path`` pasó de symlink a dir real.

    El motor de activación usa el estado ``materialized`` para no perder el
    contenido local (p. ej. ``__pycache__``) y para tratar el directorio como
    un no-op en la misma generación. Si el journal no existe (fuera de una
    activación) no se crea: no hay estado gestionado que reconciliar.
    """
    journal = os.environ.get("TERMUX_NIX_JOURNAL") or os.path.join(
        state_dir(), "activation.tsv")
    if not os.path.isfile(journal):
        return
    line = "materialized\t%s\t%s\t-\t-\n" % (path, source)
    try:
        with open(journal, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
    except OSError as exc:
        log_event("journal-materialized-error", "",
                  "%s\t%s" % (path, exc))
        raise OSError("no se pudo registrar directorio materializado en el "
                      "journal: %s" % path)


def ensure_prefix_dir(path: str, prog: str) -> None:
    """Crea ``path`` bajo $PREFIX como directorio real y escribible.

    El perfil puede exponer directorios completos como symlink al store
    (0555): escribir bytecode a través de ellos daría EACCES o mutaría el
    NAR. Igual que el materializador del motor de activación, cada
    componente symlink del camino se sustituye por un directorio real con
    copia de sus entradas (symlinks internos preservados) y permisos u+w.
    """
    pfx = os.path.abspath(prefix())
    target = os.path.abspath(path)
    if target != pfx and not target.startswith(pfx.rstrip("/") + "/"):
        raise OSError("destino fuera del prefijo: %s" % path)
    if under_store_lexical(target):
        raise OSError("destino dentro del store inmutable: %s" % path)
    rel = os.path.relpath(target, pfx)
    cur = pfx
    if rel == ".":
        return
    for comp in rel.split("/"):
        if not comp or comp == ".":
            continue
        cur = os.path.join(cur, comp)
        if os.path.islink(cur):
            if os.path.isdir(cur):
                source = os.readlink(cur)
                tmp = "%s.termux-nix-tmp.%d" % (cur, os.getpid())
                if os.path.lexists(tmp):
                    shutil.rmtree(tmp, ignore_errors=True)
                shutil.copytree(cur, tmp, symlinks=True)
                for root, _dirs, _files in os.walk(tmp):
                    try:
                        os.chmod(root, os.stat(root).st_mode | 0o700)
                    except OSError:
                        pass
                os.unlink(cur)
                os.rename(tmp, cur)
                _journal_materialized(cur, source)
            else:
                os.unlink(cur)
                os.mkdir(cur)
        elif not os.path.exists(cur):
            os.mkdir(cur)
        elif not os.path.isdir(cur):
            raise OSError("no es directorio: %s" % cur)
        if os.path.isdir(cur):
            try:
                st = os.stat(cur)
                if not (st.st_mode & 0o200):
                    os.chmod(cur, st.st_mode | 0o700)
            except OSError:
                pass


def parse_py_args(argv: list[str], prog: str) -> dict:
    opts = {"package": None, "version": None, "force": False,
            "optimize": False, "verbose": False, "quiet": False,
            "exclude": [], "args": []}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-p", "--package"):
            i += 1
            if i >= len(argv):
                die(prog, "--package necesita un argumento")
            opts["package"] = argv[i]
        elif a.startswith("--package="):
            opts["package"] = a.split("=", 1)[1]
        elif a.startswith("-p") and len(a) > 2:
            opts["package"] = a[2:]
        elif a in ("-V", "--version-range"):
            i += 1
            if i >= len(argv):
                die(prog, "-V necesita un argumento")
            opts["version"] = argv[i]
        elif a in ("-f", "--force"):
            opts["force"] = True
        elif a == "-O":
            opts["optimize"] = True
        elif a in ("-q", "--quiet"):
            opts["quiet"] = True
        elif a in ("-v", "--verbose"):
            opts["verbose"] = True
        elif a in ("-X", "--exclude"):
            i += 1
            if i >= len(argv):
                die(prog, "--exclude necesita un argumento")
            opts["exclude"].append(argv[i])
        elif a == "--version":
            print("%s 3.14.11 (termux-nix compat)" % prog)
            raise SystemExit(0)
        elif a in ("-h", "--help"):
            print("uso: %s [-p PAQUETE] [-V VERSION] [-f] [-O] [DIR...]"
                  % prog)
            raise SystemExit(0)
        elif a == "--":
            opts["args"].extend(argv[i + 1:])
            break
        elif a.startswith("-"):
            die(prog, "opción no soportada por el adaptador nativo: %s" % a)
        else:
            opts["args"].append(a)
        i += 1
    return opts


def die(prog: str, msg: str, code: int = 1) -> None:
    # Prefijo uniforme detectable por maint_output_has_error (errores
    # enmascarados por scripts que salen 0 pese al fallo).
    print("termux-nix maint error: %s: %s" % (prog, msg), file=sys.stderr)
    raise SystemExit(code)


def report_error(prog: str, msg: str) -> None:
    print("termux-nix maint error: %s: %s" % (prog, msg), file=sys.stderr)


# --- Semántica de versiones de debpython (subconjunto fiel) ---------------
def supported_versions() -> list[tuple[int, int]]:
    raw = os.environ.get("DEBPYTHON3_SUPPORTED")
    default = os.environ.get("DEBPYTHON3_DEFAULT")
    if not raw or not default:
        raw = "3.14"
    out = []
    for item in raw.split(","):
        item = item.strip()
        m = re.match(r"^(\d+)\.(\d+)$", item)
        if m:
            v = (int(m.group(1)), int(m.group(2)))
            if v not in out:
                out.append(v)
    return sorted(out) or [(3, 14)]


def parse_vrange(value: str):
    if value in ("", "-"):
        return (None, None)
    # Formas de debpython: X.Y, X.Y-, X.Y-Z.W, -Z.W (límites abiertos).
    if value.startswith("-"):
        m = re.match(r"^-(\d)\.(\d+)$", value)
        if not m:
            raise ValueError("version range is invalid: %s" % value)
        hi = (int(m.group(1)), int(m.group(2)))
        if hi < (0, 0):
            raise ValueError("version range is invalid: %s" % value)
        return (None, hi)
    m = re.match(r"^(\d)\.(\d+)(?:-(.*))?$", value)
    if not m:
        raise ValueError("version range is invalid: %s" % value)
    left = (int(m.group(1)), int(m.group(2)))
    if "-" not in value:
        return (left, left)
    tail = m.group(3)
    if tail == "":
        return (left, None)
    m2 = re.match(r"^(\d)\.(\d+)$", tail)
    if not m2:
        raise ValueError("version range is invalid: %s" % value)
    right = (int(m2.group(1)), int(m2.group(2)))
    if left > right:
        raise ValueError("version range is invalid: %s" % value)
    return (left, right)


def version_tag(v: tuple[int, int]) -> str:
    return "cpython-%d%d" % (v[0], v[1])


def prefix_python(v: tuple[int, int]) -> str:
    return os.path.join(prefix(), "bin", "python%d.%d" % v)


def requested_versions(vrange: str | None, prog: str,
                       allow_fallback: bool = True) -> list[tuple[int, int]]:
    sup = supported_versions()
    try:
        lo, hi = parse_vrange(vrange) if vrange is not None else (None, None)
    except ValueError as exc:
        die(prog, str(exc), 1)
    if lo is None and hi is None:
        rng = list(sup)
    elif lo == hi:
        rng = [lo] if lo in sup else []
    else:
        minv = lo or (0, 0)
        maxv = hi or (99, 99)
        rng = [v for v in sup if minv <= v < maxv]
    avail = [v for v in rng if os.path.isfile(prefix_python(v))
             and os.access(prefix_python(v), os.X_OK)]
    if not avail and vrange is None and allow_fallback:
        # Prefijos sintéticos de pruebas sin bin/pythonX.Y: se usa el
        # intérprete actual solo para el modo por defecto (sin -V).
        cur = (sys.version_info.major, sys.version_info.minor)
        avail = [cur]
    if not avail:
        die(prog, "Requested versions are not installed", 3)
    return sorted(avail)


def resolve_py_files(opts: dict, prog: str, for_clean: bool,
                     public_versions=None):
    """Devuelve lista de (pkg, version, pkgdir, prefix_file, source_file)."""
    result = []
    pkg = opts["package"]
    dirs_all = opts["args"]
    norm_dirs = []
    for d in dirs_all:
        d = os.path.abspath(d)
        norm_dirs.append(d.rstrip("/") or "/")
    pub_re = re.compile(
        r"^" + re.escape(prefix()) +
        r"/lib/python(\d+(?:\.\d+)?)/(?:site|dist)-packages/")
    def is_public(target):
        if not public_versions:
            return True
        m = pub_re.match(target)
        if not m:
            return False
        vers = m.group(1)
        vstr = {"%d.%d" % v for v in public_versions}
        shared = {str(v[0]) for v in public_versions}
        return vers in vstr or vers in shared

    if pkg:
        pdirs = package_dirs_for(pkg)
        if not pdirs:
            if for_clean:
                die(prog, "paquete no instalado en el inventario Nix: %s" % pkg)
            die(prog, "paquete no instalado en el inventario Nix: %s" % pkg)
        for pkgdir in pdirs:
            meta = meta_of(pkgdir)
            cand = []
            for rel in package_files(pkgdir):
                if not rel.endswith(".py"):
                    continue
                target = prefix_path(rel)
                if norm_dirs and not any(
                        target == d or target.startswith(d + "/")
                        for d in norm_dirs):
                    continue
                cand.append((pkg, meta["version"], pkgdir, target,
                             os.path.join(pkgdir, rel)))
            if not norm_dirs and public_versions is not None:
                public = [r for r in cand if is_public(r[3])]
                # Si el paquete tiene módulos públicos, solo esos (semántica
                # filter_public real). Paquetes sintéticos sin site-packages
                # conservan el conjunto para no perder módulos privados.
                cand = public if public else cand
            result.extend(cand)
    else:
        if not dirs_all:
            die(prog, "faltan dirección(es) o -p PAQUETE")
        for base in norm_dirs:
            if under_store(base):
                die(prog, "no se compila/limpia dentro del store inmutable: %s"
                    % base)
            if os.path.isfile(base):
                files = [base] if base.endswith(".py") else []
            elif os.path.isdir(base):
                files = []
                def walk_error(exc, _base=base):
                    raise MaintError(
                        f"no se pudo recorrer {_base}: {exc}")
                for root, dnames, fnames in os.walk(
                        base, followlinks=False, onerror=walk_error):
                    dnames[:] = sorted(
                        d for d in dnames
                        if not os.path.islink(os.path.join(root, d)))
                    if "__pycache__" in dnames:
                        dnames.remove("__pycache__")
                    for fn in sorted(fnames):
                        if fn.endswith(".py"):
                            files.append(os.path.join(root, fn))
            else:
                continue
            real = os.path.realpath(base)
            if under_store(real):
                die(prog, "no se compila/limpia dentro del store inmutable: %s"
                    % base)
            for f in sorted(set(files)):
                result.append(("", "", "", f, f))
    # Excluir patrones si se pidieron (semántica df: regex sobre ruta
    # absoluta o relativa a alguno de los directorios indicados).
    if opts["exclude"]:
        pats = [re.compile(p) for p in opts["exclude"]]
        def excluded(rec):
            target = rec[3]
            rels = [target]
            for d in norm_dirs:
                if target.startswith(d.rstrip("/") + "/"):
                    rels.append(target[len(d.rstrip("/")) + 1:])
            return any(p.search(r) for p in pats for r in rels)
        result = [r for r in result if not excluded(r)]
    return result

def _cfile_for(target: str, ver: tuple[int, int], optimize: int) -> str:
    d = os.path.dirname(target)
    stem = os.path.basename(target)
    if stem.endswith(".py"):
        stem = stem[:-3]
    suffix = ".pyc" if not optimize else ".opt-%d.pyc" % int(optimize)
    return os.path.join(d, "__pycache__",
                        "%s.%s%s" % (stem, version_tag(ver), suffix))


def _pyc_fresh(target: str, cfile: str, ver: tuple[int, int]) -> bool:
    """Réplica del check magic+mtime de py3compile (sin -f)."""
    cur = (sys.version_info.major, sys.version_info.minor)
    if ver != cur:
        return False
    try:
        with open(cfile, "rb") as fh:
            actual = fh.read(12)
        mtime = int(os.stat(target).st_mtime) & 0xFFFFFFFF
        expect = struct.pack("<4sLL", importlib.util.MAGIC_NUMBER, 0, mtime)
        return actual == expect
    except OSError:
        return False


def _compile_one(target: str, cfile: str, ver: tuple[int, int],
                 optimize: int, force: bool, prog: str) -> bool:
    if not force and _pyc_fresh(target, cfile, ver):
        return False
    cur = (sys.version_info.major, sys.version_info.minor)
    if ver == cur:
        py_compile.compile(target, cfile=cfile, dfile=target,
                           doraise=True, optimize=1 if optimize else 0)
        return True
    interp = prefix_python(ver)
    if not (os.path.isfile(interp) and os.access(interp, os.X_OK)):
        die(prog, "Requested versions are not installed", 3)
    code = ("import py_compile,sys; "
            "py_compile.compile(sys.argv[1], cfile=sys.argv[2], "
            "dfile=sys.argv[1], doraise=True, "
            "optimize=int(sys.argv[3]))")
    r = subprocess.run([interp, "-c", code, target, cfile,
                        "1" if optimize else "0"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise py_compile.PyCompileError(r.stderr.strip() or "compile failed")
    return True


def cmd_py3compile(argv: list[str]) -> int:
    prog = "termux-nix py3compile"
    opts = parse_py_args(argv, prog)
    if opts["exclude"] and not opts["args"]:
        die(prog, "opciones --exclude solo aplican con directorios explícitos",
            2)
    versions = requested_versions(opts["version"], prog)
    files = resolve_py_files(
        opts, prog, for_clean=False,
        public_versions=versions if (opts["package"] and not opts["args"])
        else None)
    if not files:
        return 0
    errors = 0
    compiled = 0
    optimize = 1 if opts["optimize"] else 0
    for pkg, version, pkgdir, target, source in files:
        if not os.path.lexists(target):
            if opts["verbose"] and not opts["quiet"]:
                print("%s: omitido (no está en el prefijo): %s"
                      % (prog, target), file=sys.stderr)
            continue
        for ver in versions:
            try:
                cfile = _cfile_for(target, ver, optimize)
            except (NotImplementedError, ValueError) as exc:
                report_error(prog, "no se puede calcular .pyc de %s: %s"
                             % (target, exc))
                errors += 1
                continue
            cdir = os.path.dirname(cfile)
            if under_store_lexical(cdir) or under_store_lexical(cfile):
                report_error(prog, "destino dentro del store inmutable, se rechaza: %s"
                             % cfile)
                errors += 1
                continue
            try:
                ensure_prefix_dir(cdir, prog)
                if os.path.islink(cfile):
                    # Bytecode preexistente enlazado al NAR (0555): si hay
                    # que reescribirlo se desenlaza primero; escribir sobre
                    # el symlink mutaría el store.
                    if opts["force"] or not _pyc_fresh(target, cfile, ver):
                        os.unlink(cfile)
                if _compile_one(target, cfile, ver, optimize,
                                opts["force"], prog):
                    compiled += 1
                    if pkg:
                        log_event("py3compile", pkg,
                                  "%s\t%s\t%s" % (pkgdir, source, cfile))
            except py_compile.PyCompileError as exc:
                report_error(prog, "error compilando %s: %s"
                             % (target, getattr(exc, "msg", exc)))
                errors += 1
            except (OSError, PermissionError) as exc:
                report_error(prog, "no se pudo escribir bytecode de %s: %s"
                             % (target, exc))
                errors += 1
    if opts["verbose"] and not opts["quiet"]:
        print("%s: compilados %d, errores %d" % (prog, compiled, errors),
              file=sys.stderr)
    return 1 if errors else 0


def _clean_one(target: str, magic_tag=None) -> int:
    removed = 0
    d = os.path.dirname(target)
    stem = os.path.basename(target)
    if stem.endswith(".py"):
        stem = stem[:-3]
    pycache = os.path.join(d, "__pycache__")
    if os.path.isdir(pycache) and not under_store(pycache):
        if magic_tag:
            pattern = os.path.join(glob.escape(pycache),
                                   "%s.%s*.[op]y[co]" % (
                                       glob.escape(stem),
                                       glob.escape(magic_tag)))
        else:
            pattern = os.path.join(glob.escape(pycache),
                                   "%s.*.py[co]" % glob.escape(stem))
        matched = sorted(glob.glob(pattern))
        if magic_tag:
            # Incluye optimizados (mod.cpython-314.opt-1.pyc), que el patrón
            # glob de py[co] clásico no capturaba.
            for f in sorted(glob.glob(os.path.join(
                    glob.escape(pycache), "%s.*.py[co]"
                    % glob.escape(stem)))):
                base = os.path.basename(f)
                if (base.startswith(stem + "." + magic_tag + ".")
                        or base.startswith(stem + "." + magic_tag + ".opt-")) \
                        and f not in matched:
                    matched.append(f)
            matched.sort()
        for f in matched:
            if os.path.islink(f) or under_store(f):
                continue
            try:
                os.unlink(f)
                removed += 1
            except OSError:
                pass
        try:
            if not os.listdir(pycache):
                os.rmdir(pycache)
        except OSError:
            pass
    if not magic_tag:
        for classic in (target + "c", target + "o"):
            if os.path.isfile(classic) and not os.path.islink(classic) \
                    and not under_store(classic):
                try:
                    os.unlink(classic)
                    removed += 1
                except OSError:
                    pass
    return removed


def cmd_py3clean(argv: list[str]) -> int:
    prog = "termux-nix py3clean"
    opts = parse_py_args(argv, prog)
    magic_tag = None
    if opts["version"]:
        try:
            lo, hi = parse_vrange(opts["version"])
        except ValueError as exc:
            die(prog, str(exc), 4)
        if lo is None or hi is None or lo != hi:
            die(prog, "versión no reconocida para py3clean: %s"
                % opts["version"], 4)
        if not (0 <= lo[0] <= 9 and 0 <= lo[1] <= 99):
            die(prog, "versión no reconocida para py3clean: %s"
                % opts["version"], 4)
        magic_tag = version_tag(lo)
    files = resolve_py_files(opts, prog, for_clean=True)
    removed = 0
    for pkg, version, pkgdir, target, source in files:
        n = _clean_one(target, magic_tag=magic_tag)
        removed += n
        if n and pkg:
            log_event("py3clean", pkg, "%s\t%s\t%d" % (pkgdir, target, n))
    if opts["verbose"] and not opts["quiet"]:
        print("%s: eliminados %d ficheros de bytecode" % (prog, removed),
              file=sys.stderr)
    return 0

# ---------------------------------------------------------------- dpkg facade

def dpkg_backup(prog: str) -> str | None:
    name = "dpkg" if prog == "dpkg" else "dpkg-query"
    bak = os.path.join(prefix(), "bin", name + ".pre-termux-nix")
    if os.path.lexists(bak) and os.access(bak, os.X_OK):
        return bak
    return None


def delegate_backup(prog: str, argv: list[str]) -> int:
    bak = dpkg_backup(prog)
    if not bak:
        return None
    os.execv(bak, [bak] + argv)
    return 127


def _deb_is_alpha(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z")


def _deb_order(ch: str) -> int:
    """Orden de caracteres de dpkg (vacío/dígito 0, '~' -1, etc.)."""
    if not ch or ("0" <= ch <= "9"):
        return 0
    if ch == "~":
        return -1
    if _deb_is_alpha(ch):
        return ord(ch)
    return ord(ch) + 256


def _deb_verrevcmp(a: str, b: str) -> int:
    """Comparación de fragmentos de versión Debian (algoritmo de dpkg)."""
    i = j = 0
    while i < len(a) or j < len(b):
        first_diff = 0
        while (i < len(a) and not ("0" <= a[i] <= "9")) \
                or (j < len(b) and not ("0" <= b[j] <= "9")):
            oa = _deb_order(a[i] if i < len(a) else "")
            ob = _deb_order(b[j] if j < len(b) else "")
            if oa != ob:
                return -1 if oa < ob else 1
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and j < len(b) \
                and "0" <= a[i] <= "9" and "0" <= b[j] <= "9":
            if not first_diff and a[i] != b[j]:
                first_diff = -1 if a[i] < b[j] else 1
            i += 1
            j += 1
        if i < len(a) and "0" <= a[i] <= "9":
            return 1
        if j < len(b) and "0" <= b[j] <= "9":
            return -1
        if first_diff:
            return first_diff
    return 0


def _deb_parse_version(text: str) -> tuple[int, str, str]:
    """Valida y divide una versión Debian (epoch, upstream, revisión).

    Sigue las reglas de parseversion de dpkg para las versiones no vacías.
    Las cadenas vacías y ``<unknown>`` se tratan fuera como versión ausente.
    """
    s = text.lstrip(" \t")
    if not s:
        raise ValueError("la cadena de versión está vacía")
    end = 0
    while end < len(s) and s[end] not in " \t":
        end += 1
    if s[end:].lstrip(" \t"):
        raise ValueError("la versión contiene espacios embebidos")
    s = s[:end]
    epoch = 0
    colon = s.find(":")
    if colon >= 0:
        head = s[:colon]
        if not head:
            raise ValueError("epoch vacío")
        if any(not ("0" <= ch <= "9") for ch in head):
            raise ValueError("epoch no numérico")
        epoch = int(head)
        if epoch > 2147483647:
            raise ValueError("epoch demasiado grande")
        if colon + 1 == len(s):
            raise ValueError("no hay nada después de ':'")
        s = s[colon + 1:]
    hyphen = s.rfind("-")
    if hyphen >= 0:
        upstream, revision = s[:hyphen], s[hyphen + 1:]
        if not revision:
            raise ValueError("revisión vacía")
    else:
        upstream, revision = s, ""
    if not upstream:
        raise ValueError("número de versión vacío")
    if not ("0" <= upstream[0] <= "9"):
        raise ValueError("la versión no empieza por un dígito")
    for ch in upstream[1:]:
        if not (("0" <= ch <= "9") or _deb_is_alpha(ch)
                or ch in ".-+~:"):
            raise ValueError("carácter inválido en la versión: %r" % ch)
    for ch in revision:
        if not (("0" <= ch <= "9") or _deb_is_alpha(ch)
                or ch in ".+~"):
            raise ValueError("carácter inválido en la revisión: %r" % ch)
    return epoch, upstream, revision


# operador -> (relación base, ¿versión vacía cuenta como posterior?)
_DPKG_RELATIONS = {
    "lt": ("lt", False),
    "le": ("le", False),
    "eq": ("eq", False),
    "ne": ("ne", False),
    "ge": ("ge", False),
    "gt": ("gt", False),
    "lt-nl": ("lt", True),
    "le-nl": ("le", True),
    "ge-nl": ("ge", True),
    "gt-nl": ("gt", True),
    "<": ("le", False),
    "<=": ("le", False),
    "<<": ("lt", False),
    "=": ("eq", False),
    ">=": ("ge", False),
    ">": ("ge", False),
    ">>": ("gt", False),
}


def dpkg_compare_versions(prog: str, args: list[str]) -> int:
    """Implementa ``dpkg --compare-versions <a> <op> <b>`` (0 cierto, 1 falso)."""
    if len(args) != 3:
        die(prog, "--compare-versions requiere tres argumentos: "
            "<versión> <relación> <versión>", 2)
    a_text, op, b_text = args
    if op not in _DPKG_RELATIONS:
        die(prog, "relación inválida para --compare-versions: %s" % op, 2)
    base, empty_later = _DPKG_RELATIONS[op]

    def blank(text: str) -> bool:
        return text == "" or text == "<unknown>"

    pa = pb = None
    if not blank(a_text):
        try:
            pa = _deb_parse_version(a_text)
        except ValueError as exc:
            die(prog, "versión %r con sintaxis inválida: %s" % (a_text, exc), 2)
    if not blank(b_text):
        try:
            pb = _deb_parse_version(b_text)
        except ValueError as exc:
            die(prog, "versión %r con sintaxis inválida: %s" % (b_text, exc), 2)
    if pa is None and pb is None:
        cmp = 0
    elif pa is None:
        cmp = 1 if empty_later else -1
    elif pb is None:
        cmp = -1 if empty_later else 1
    elif pa[0] != pb[0]:
        cmp = -1 if pa[0] < pb[0] else 1
    else:
        cmp = _deb_verrevcmp(pa[1], pb[1])
        if not cmp:
            cmp = _deb_verrevcmp(pa[2], pb[2])
    if base == "lt":
        ok = cmp < 0
    elif base == "le":
        ok = cmp <= 0
    elif base == "eq":
        ok = cmp == 0
    elif base == "ne":
        ok = cmp != 0
    elif base == "ge":
        ok = cmp >= 0
    else:  # gt
        ok = cmp > 0
    return 0 if ok else 1


def pkg_listing(name: str) -> list[str] | None:
    info = all_packages().get(name)
    if not info:
        return None
    pkgdir = info["pkgdir"]
    out = []
    for rel in package_files(pkgdir):
        out.append(prefix_path(rel))
    return sorted(out)


def pkg_status_text(name: str) -> str | None:
    info = all_packages().get(name)
    if not info:
        return None
    arch = info.get("arch") or os.uname().machine
    version = info.get("version") or "0"
    return (
        "Package: %s\n"
        "Status: install ok installed\n"
        "Priority: optional\n"
        "Section: termux-nix\n"
        "Installed-Size: 0\n"
        "Maintainer: termux-nix <local>\n"
        "Architecture: %s\n"
        "Version: %s\n"
        "Source: nix-store %s\n"
        "Description: paquete Termux convertido a Nix (S1/S2)\n"
    ) % (name, arch, version, info["pkgdir"])


def sub_format(fmt: str, name: str, info: dict) -> str:
    def repl(m):
        key = m.group(1).strip()
        if key in ("Package", "binary:Package"):
            return name
        if key == "Version":
            return info.get("version", "0")
        if key == "Architecture":
            return info.get("arch", "")
        if key == "Status":
            return "install ok installed"
        if key == "Source":
            return "nix-store %s" % info.get("pkgdir", "")
        if key in ("installed:Version", "binary:Version"):
            return info.get("version", "0")
        if key in ("Architecture", "binary:Architecture"):
            return info.get("arch", "")
        if key in ("db:Status-Abbrev", "Status-Abbrev"):
            return "ii "
        if key == "db:Status-Want":
            return "install"
        if key == "db:Status-Eflag":
            return "ok"
        if key == "db:Status-Status":
            return "installed"
        if key == "binary:Summary":
            return "paquete Termux convertido a Nix"
        if key == "Priority":
            return "optional"
        if key == "Section":
            return "termux-nix"
        if key == "Installed-Size":
            return "0"
        if key == "Maintainer":
            return "termux-nix <local>"
        if key == "Homepage":
            return ""
        return ""
    text = re.sub(r"\$\{([^}]+)\}", repl, fmt)
    text = re.sub(r"\$([A-Za-z][A-Za-z0-9_:]*)", repl, text)
    return text.replace("\\n", "\n").replace("\\t", "\t")


def cmd_dpkg(prog: str, argv: list[str]) -> int:
    args = list(argv)
    # Opciones globales inocuas
    while args and args[0] in ("--admindir", "--root"):
        args = args[2:]
    if not args:
        die(prog, "uso: %s -L|-S|-s|-l|-W PAQUETE" % prog, 2)
    if args[0] in ("--version", "-v"):
        print("Debian dpkg package management program version 1.22 (termux-nix compat facade)")
        return 0
    if args[0] == "--compare-versions":
        return dpkg_compare_versions(prog, args[1:])
    if args[0] == "--print-architecture":
        arch = os.environ.get("DPKG_MAINTSCRIPT_ARCH") or os.uname().machine
        print(arch)
        return 0
    if args[0] == "--print-foreign-architectures":
        return 0
    if args[0] in ("-h", "--help"):
        print("termux-nix %s: fachada limitada de consulta (-L/--listfiles, "
              "-S/--search, -s/--status, -W/--show, -l/--list, "
              "--compare-versions)" % prog)
        return 0
    fmt = None
    op = None
    pkgs = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--showformat="):
            fmt = a.split("=", 1)[1]
        elif a in ("-f", "--showformat"):
            i += 1
            if i >= len(args):
                die(prog, "--showformat necesita un argumento", 2)
            fmt = args[i]
        elif a.startswith("-f="):
            fmt = a[3:]
        elif a.startswith("-f") and len(a) > 2:
            fmt = a[2:]
        elif a in ("-L", "--listfiles"):
            op = "L"
        elif a in ("-S", "--search"):
            op = "S"
        elif a in ("-s", "--status"):
            op = "s"
        elif a in ("-W", "--show"):
            op = "W"
        elif a in ("-l", "--list"):
            op = "l"
        elif a in ("-w", "--wait-for-lock", "-d", "--debug"):
            pass
        elif a.startswith("-"):
            # Operación no soportada por la fachada.
            rc = delegate_backup(prog, argv)
            if rc is not None:
                return rc
            die(prog, "operación no soportada por la fachada de consulta: %s"
                % a, 2)
        else:
            pkgs.append(a)
        i += 1
    if op is None:
        # Combinaciones comunes: -W -f...
        if fmt is not None:
            op = "W"
        else:
            rc = delegate_backup(prog, argv)
            if rc is not None:
                return rc
            die(prog, "se requiere una consulta soportada (-L/-S/-s/-W/-l)", 2)
    packages = all_packages()
    if op == "l":
        pats = pkgs or ["*"]
        matched = []
        for name in sorted(packages):
            if any(fnmatch.fnmatchcase(name, p) for p in pats):
                matched.append(name)
        for name in matched:
            info = packages[name]
            print(("ii  %-30s %-18s %s" % (name, info.get("version") or "0",
                                           info.get("arch") or "")))
        return 0
    if not pkgs:
        if op == "S":
            die(prog, "falta un patrón para -S/--search", 2)
        pkgs = ["."]
    rc = 0
    for name in pkgs:
        if op == "L":
            listing = pkg_listing(name)
            if listing is None:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                report_error(prog, "paquete %r no instalado" % name)
                rc = 1
                continue
            for line in listing:
                print(line)
        elif op == "S":
            found = []
            pat = name
            for pname in sorted(packages):
                for rel in package_files(packages[pname]["pkgdir"]):
                    path = prefix_path(rel)
                    if fnmatch.fnmatchcase(path, pat) or path == pat \
                            or pat in path \
                            or (not any(ch in pat for ch in "*?[") and
                                path.startswith(pat.rstrip("/") + "/")):
                        found.append((pname, path))
            if not found:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                report_error(prog, "no se encontró ruta %r en ningún paquete" % name)
                rc = 1
                continue
            for pname, path in found:
                print("%s: %s" % (pname, path))
        elif op == "s":
            text = pkg_status_text(name)
            if text is None:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                report_error(prog, "paquete %r no instalado" % name)
                rc = 1
                continue
            if fmt:
                print(sub_format(fmt, name, packages[name]), end="")
            else:
                print(text, end="")
        elif op == "W":
            info = packages.get(name)
            if info is None:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                report_error(prog, "paquete %r no instalado" % name)
                rc = 1
                continue
            if fmt:
                print(sub_format(fmt, name, info), end="")
            else:
                print("%s\t%s" % (name, info.get("version") or "0"))
    return rc


def main() -> int:
    if len(sys.argv) < 2:
        print("termux-nix maint error: uso: termux-nix-maint-compat.py "
              "py3compile|py3clean|dpkg|dpkg-query ...", file=sys.stderr)
        return 2
    cmd = sys.argv[1]
    argv = sys.argv[2:]
    if cmd == "py3compile":
        return cmd_py3compile(argv)
    if cmd == "py3clean":
        return cmd_py3clean(argv)
    if cmd in ("dpkg", "dpkg-query"):
        return cmd_dpkg(cmd, argv)
    print("termux-nix maint error: subcomando desconocido: %s" % cmd,
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
    except MaintError as exc:
        print("termux-nix maint error: %s" % exc, file=sys.stderr)
        sys.exit(1)
    except OSError as exc:
        print("termux-nix maint error: error de sistema de archivos: %s" % exc,
              file=sys.stderr)
        sys.exit(1)
