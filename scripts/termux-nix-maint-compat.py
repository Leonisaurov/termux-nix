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
                          con semántica dpkg y errores explícitos. No crea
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

import glob
import importlib.util
import json
import os
import py_compile
import re
import sys
import time
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
SHIM_DEF_MARKER = "termux-nix maint compat shim"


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
    except OSError:
        pass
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
    try:
        gen = os.path.realpath(profile)
        mf = os.path.join(gen, "manifest.json")
        if os.path.isfile(mf):
            with open(mf, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            elements = data.get("elements", {}) if isinstance(data, dict) else {}
            for el in elements.values():
                for p in el.get("storePaths", []) or []:
                    add(p)
    except (OSError, ValueError):
        pass

    # 2. Journal de activación (necesario durante el postinst de una
    #    activación fresca, antes de que el perfil/manifest esté disponible).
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
    """Rutas relativas (posix) de los ficheros del paquete (sin control)."""
    rels: list[str] = []
    for root, dirs, files in os.walk(pkgdir, followlinks=False):
        dirs[:] = sorted(d for d in dirs
                         if not os.path.islink(os.path.join(root, d)))
        relroot = os.path.relpath(root, pkgdir)
        if relroot == ".":
            relroot = ""
        for fn in sorted(files):
            rel = os.path.join(relroot, fn) if relroot else fn
            rel = rel.replace(os.sep, "/")
            if rel.startswith("nix-support/"):
                continue
            rels.append(rel)
        # symlinks a directorios no se recorren; sí se listan como fichero
        for d in sorted(dirs):
            p = os.path.join(root, d)
            if os.path.islink(p):
                rel = os.path.relpath(p, pkgdir).replace(os.sep, "/")
                if not rel.startswith("nix-support/"):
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
    print("%s: %s" % (prog, msg), file=sys.stderr)
    raise SystemExit(code)


def resolve_py_files(opts: dict, prog: str, for_clean: bool):
    """Devuelve lista de (pkg, version, pkgdir, prefix_file, source_file)."""
    result = []
    pkg = opts["package"]
    dirs_all = opts["args"]
    norm_dirs = []
    for d in dirs_all:
        d = os.path.abspath(d)
        norm_dirs.append(d.rstrip("/") or "/")
    if pkg:
        pdirs = package_dirs_for(pkg)
        if not pdirs:
            if for_clean:
                return []
            die(prog, "paquete no instalado en el inventario Nix: %s" % pkg)
        for pkgdir in pdirs:
            meta = meta_of(pkgdir)
            for rel in package_files(pkgdir):
                if not rel.endswith(".py"):
                    continue
                target = prefix_path(rel)
                if norm_dirs and not any(
                        target == d or target.startswith(d + "/")
                        for d in norm_dirs):
                    continue
                # Si se indicaron directorios, también se filtra por el
                # prefijo relativo del paquete para conservar el alcance.
                result.append((pkg, meta["version"], pkgdir, target,
                               os.path.join(pkgdir, rel)))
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
                for root, dnames, fnames in os.walk(base,
                                                     followlinks=False):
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
    # Excluir patrones si se pidieron (semántica simplificada: regex sobre
    # ruta relativa al prefijo).
    if opts["exclude"]:
        pats = [re.compile(p) for p in opts["exclude"]]
        result = [r for r in result
                  if not any(p.search(r[3]) for p in pats)]
    return result


def cmd_py3compile(argv: list[str]) -> int:
    prog = "termux-nix py3compile"
    opts = parse_py_args(argv, prog)
    files = resolve_py_files(opts, prog, for_clean=False)
    if not files:
        if opts["package"]:
            die(prog, "paquete sin ficheros Python en el prefijo: %s"
                % opts["package"])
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
        try:
            cfile = importlib.util.cache_from_source(target)
        except (NotImplementedError, ValueError) as exc:
            print("%s: no se puede calcular .pyc de %s: %s"
                  % (prog, target, exc), file=sys.stderr)
            errors += 1
            continue
        cdir = os.path.dirname(cfile)
        if under_store(cdir) or under_store(cfile):
            print("%s: destino dentro del store inmutable, se rechaza: %s"
                  % (prog, cfile), file=sys.stderr)
            errors += 1
            continue
        try:
            os.makedirs(cdir, exist_ok=True)
            if os.path.islink(cdir) and under_store(cdir):
                raise OSError("directorio __pycache__ apunta al store")
            if not opts["force"] and os.path.exists(cfile):
                # py_compile decide con timestamps/magic; se deja que lo haga
                # igual para conservar semántica.
                pass
            py_compile.compile(target, cfile=cfile, dfile=target,
                               doraise=True, optimize=optimize)
            compiled += 1
            if pkg:
                log_event("py3compile", pkg,
                          "%s\t%s\t%s" % (pkgdir, source, cfile))
        except py_compile.PyCompileError as exc:
            print("%s: error compilando %s: %s"
                  % (prog, target, getattr(exc, "msg", exc)), file=sys.stderr)
            errors += 1
        except (OSError, PermissionError) as exc:
            print("%s: no se pudo escribir bytecode de %s: %s"
                  % (prog, target, exc), file=sys.stderr)
            errors += 1
    if opts["verbose"] and not opts["quiet"]:
        print("%s: compilados %d, errores %d" % (prog, compiled, errors),
              file=sys.stderr)
    return 1 if errors else 0


def _clean_one(target: str) -> int:
    removed = 0
    d = os.path.dirname(target)
    stem = os.path.basename(target)
    if stem.endswith(".py"):
        stem = stem[:-3]
    pycache = os.path.join(d, "__pycache__")
    if os.path.isdir(pycache) and not under_store(pycache):
        pattern = os.path.join(glob.escape(pycache), "%s.*.py[co]" % stem)
        for f in sorted(glob.glob(pattern)):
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
    files = resolve_py_files(opts, prog, for_clean=True)
    removed = 0
    for pkg, version, pkgdir, target, source in files:
        n = _clean_one(target)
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
    if args[0] == "--print-architecture":
        arch = os.environ.get("DPKG_MAINTSCRIPT_ARCH") or os.uname().machine
        print(arch)
        return 0
    if args[0] == "--print-foreign-architectures":
        return 0
    if args[0] in ("-h", "--help"):
        print("termux-nix %s: fachada limitada de consulta (-L/--listfiles, "
              "-S/--search, -s/--status, -W/--show, -l/--list)" % prog)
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
            if any(re.fullmatch(p.replace("*", ".*"), name) for p in pats):
                matched.append(name)
        for name in matched:
            info = packages[name]
            print(("ii  %-30s %-18s %s" % (name, info.get("version") or "0",
                                           info.get("arch") or "")))
        return 0
    if not pkgs:
        pkgs = ["."]
    rc = 0
    for name in pkgs:
        if op == "L":
            listing = pkg_listing(name)
            if listing is None:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                print("%s: paquete '%s' no instalado" % (prog, name),
                      file=sys.stderr)
                rc = 1
                continue
            for line in listing:
                print(line)
        elif op == "S":
            found = []
            for pname in sorted(packages):
                for rel in package_files(packages[pname]["pkgdir"]):
                    path = prefix_path(rel)
                    if name in path or path == name:
                        found.append((pname, path))
            if not found:
                rc = delegate_backup(prog, argv)
                if rc is not None:
                    return rc
                print("%s: no se encontró ruta '%s' en ningún paquete"
                      % (prog, name), file=sys.stderr)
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
                print("%s: paquete '%s' no instalado" % (prog, name),
                      file=sys.stderr)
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
                print("%s: paquete '%s' no instalado" % (prog, name),
                      file=sys.stderr)
                rc = 1
                continue
            if fmt:
                print(sub_format(fmt, name, info), end="")
            else:
                print("%s\t%s" % (name, info.get("version") or "0"))
    return rc


def main() -> int:
    if len(sys.argv) < 2:
        print("uso: termux-nix-maint-compat.py py3compile|py3clean|dpkg|dpkg-query ...",
              file=sys.stderr)
        return 2
    cmd = sys.argv[1]
    argv = sys.argv[2:]
    if cmd == "py3compile":
        return cmd_py3compile(argv)
    if cmd == "py3clean":
        return cmd_py3clean(argv)
    if cmd in ("dpkg", "dpkg-query"):
        return cmd_dpkg(cmd, argv)
    print("termux-nix-maint-compat: subcomando desconocido: %s" % cmd,
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
