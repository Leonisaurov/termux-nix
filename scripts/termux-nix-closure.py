#!/usr/bin/env python3
"""Resolución común de cierre/transacción para S1 y S2 (P0.2).

Uso:
  termux-nix-closure.py snapshot --manifest manifest.json --out FILE
  termux-nix-closure.py verify --prefix DIR --store DIR --catalog FILE \
      --prev FILE --candidates-file FILE

`verify` comprueba, sobre el universo final del perfil:
  - dependencias Debian satisfechas y Conflicts/Breaks/versionados de paquetes
    S1 (los S2 autónomos no se mezclan con el prefijo S1);
  - dos versiones/procedencias distintas del mismo paquete S1;
  - colisiones reales de ficheros en `$PREFIX` entre store paths S1: los store
    paths pueden coexistir en el store, pero el prefijo solo puede enlazar un
    fichero por ruta;
  - ABI/procedencia incompatible cuando dos S1 comparten nombre con canal
    glibc/Bionic distinto.

No modifica nada: devuelve 0 si la transacción es coherente o 1 con el detalle
de los conflictos por stderr.
"""
import argparse
from functools import cmp_to_key
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

DEP = re.compile(
    r"([a-z0-9][a-z0-9+._-]*)(?::[a-z0-9-]+)?\s*"
    r"(?:\((<<|<=|=|>=|>>|<>|<|>)\s*([^)]+)\))?"
)


class ClosureError(Exception):
    """Entrada ilegible, JSON inválido o fallo de inspección del filesystem."""


def _strict_json_loads(text, label="JSON"):
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ClosureError(f"{label}: clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise ClosureError(f"{label}: constante JSON no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except ClosureError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ClosureError(f"{label}: JSON inválido: {exc}") from exc


def _read_text_checked(path, what):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ClosureError(f"no se pudo leer {what} ({path}): {exc}") from exc


def read_meta(path):
    """Devuelve (pkg, version, url, sha256, arch) de termux-meta."""
    name = ""
    ver = ""
    url = ""
    sha = ""
    arch = ""
    f = Path(path) / "nix-support" / "termux-meta"
    if os.path.lexists(f):
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError as exc:
            raise ClosureError(
                f"no se pudo leer metadata de paquete {f}: {exc}") from exc
        for line in lines:
            if line.startswith("pkg="):
                name = line[4:]
            elif line.startswith("version="):
                ver = line[8:]
            elif line.startswith("url="):
                url = line[4:]
            elif line.startswith("sha256="):
                sha = line[7:]
            elif line.startswith("arch="):
                arch = line[5:]
    if not name:
        base = Path(path).name
        parts = base.split("-", 1)
        name = parts[1] if len(parts) == 2 else base
    if not ver:
        # Algunos paths sintéticos/fixtures no traen termux-meta completo.
        base = Path(path).name
        m = re.match(r"(.+?)(?:-(\d[^-]*.*?))?(?:-(?:x86_64|aarch64|arm|i686))?$",
                     base.split("-", 1)[-1])
        ver = (m.group(2) if m and m.group(2) else "0")
    return name or Path(path).name, ver or "0", url, sha, arch


def is_s2(path):
    return os.path.isfile(os.path.join(str(path), "nix-support", "termux-s2"))


def channel_of(url, sha, arch, path):
    text = " ".join((url or "", os.path.basename(str(path)))).lower()
    if "glibc" in text:
        return "glibc"
    if "bionic" in text or not text.strip():
        return "bionic"
    # Los canales opt-in de Termux se distinguen por la URL/fuente del NAR.
    if "termux-glibc" in text:
        return "glibc"
    return "bionic"


def order(c):
    if c == "~":
        return -1
    if not c or c.isdigit():
        return 0
    return ord(c) if c.isalpha() else ord(c) + 256


def verrevcmp(a, b):
    i = j = 0
    while i < len(a) or j < len(b):
        first = 0
        while (i < len(a) and not a[i].isdigit()) or (
                j < len(b) and not b[j].isdigit()):
            oa = order(a[i] if i < len(a) else "")
            ob = order(b[j] if j < len(b) else "")
            if oa != ob:
                return -1 if oa < ob else 1
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and j < len(b) and a[i].isdigit() and b[j].isdigit():
            if not first and a[i] != b[j]:
                first = -1 if a[i] < b[j] else 1
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if first:
            return first
    return 0


def split_version(v):
    e = 0
    if ":" in v:
        h, _, r = v.partition(":")
        if h.isdigit():
            e, v = int(h), r
    u, s, rev = v.rpartition("-")
    return e, (u if s else v), (rev if s else "")


def cmpv(a, b):
    ea, ua, ra = split_version(a)
    eb, ub, rb = split_version(b)
    return (ea > eb) - (ea < eb) or verrevcmp(ua, ub) or verrevcmp(ra, rb)


def satisfies(ver, op, wanted):
    if not op or not wanted:
        return True
    if ver is None or ver == "":
        # Una capacidad sin versión declarada no satisface una restricción.
        return False
    c = cmpv(ver, wanted)
    return {
        "<<": c < 0, "<": c <= 0, "<=": c <= 0, "=": c == 0,
        "!=": c != 0, "<>": c != 0, ">=": c >= 0, ">>": c > 0, ">": c >= 0,
    }.get(op, False)


_field_cache = {}
_meta_cache = {}


def field(path, name):
    key = (str(path), name)
    if key in _field_cache:
        return _field_cache[key]
    f = Path(path) / "nix-support" / "control" / name
    groups = []
    if os.path.lexists(f):
        try:
            text = f.read_text(errors="replace")
        except OSError as exc:
            raise ClosureError(
                f"no se pudo leer campo de control {f}: {exc}") from exc
        for tok in text.split(","):
            alts = []
            for alt in tok.split("|"):
                m = DEP.match(alt.strip())
                if m:
                    alts.append((
                        m.group(1), m.group(2),
                        (m.group(3) or "").strip() or None,
                    ))
            if alts:
                groups.append(alts)
    _field_cache[key] = groups
    return groups


def meta(path):
    key = str(path)
    if key in _meta_cache:
        return _meta_cache[key]
    name, ver, url, sha, arch = read_meta(path)
    _meta_cache[key] = (name, ver, url, sha, arch)
    return _meta_cache[key]


class Entry:
    pass


def termux_deps_refs(path):
    """Referencias de store inmutables declaradas en nix-support/termux-deps.

    Es el grafo exacto de inputDrv/outPath con el que se construyó el paquete
    (no se deduce del nombre/versión lógico). Un proveedor lógico más nuevo
    no reemplaza estas referencias ya embebidas.
    """
    f = Path(path) / "nix-support" / "termux-deps"
    if not os.path.lexists(f):
        return []
    out = []
    try:
        text = f.read_text(errors="replace")
    except OSError as exc:
        raise ClosureError(
            f"no se pudo leer {f}: {exc}") from exc
    for tok in text.split():
        if tok and tok not in out:
            out.append(tok)
    return out


def entry_of(path, name=None, ver=None):
    e = Entry()
    e.path = str(path)
    mn, mv, url, sha, arch = meta(path)
    e.name = name or mn
    e.version = ver or mv
    e.url = url
    e.sha = sha
    e.channel = channel_of(url, sha, arch, path)
    e.is_s2 = is_s2(path)
    e.provides = {}
    for group in field(path, "provides"):
        for n, _o, v in group:
            if n not in e.provides:
                e.provides[n] = v
    e.depends = field(path, "depends") + field(path, "pre-depends")
    # Dependencias de build: metadatos separados, nunca forman parte del
    # grafo de runtime ni de sus ciclos.
    e.build_depends = (
        field(path, "build-depends") + field(path, "build-depends-indep")
        + field(path, "build-depends-arch") + field(path, "makedepends"))
    e.conflicts = field(path, "conflicts") + field(path, "breaks")
    e.nix_refs = termux_deps_refs(path)
    return e


def load_catalog(path):
    catalog = {}
    if path and os.path.lexists(path):
        for line in _read_text_checked(path, "catálogo").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                catalog[parts[0]] = parts[1]
    return catalog


def load_prev(path):
    prev_by_path = {}
    lines = []
    if path and os.path.lexists(path):
        text = _read_text_checked(path, "snapshot previo")
    else:
        text = ""
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            name, ver, p = parts[0], parts[1], parts[2]
            prev_by_path[p] = (name, ver)
            lines.append((name, ver, p))
    return prev_by_path, lines


def path_files(root):
    """Relaciones de ficheros/symlinks de un store path (sin nix-support)."""
    out = []
    root = str(root)
    if not os.path.isdir(root):
        return out

    def walk_error(exc):
        raise ClosureError(f"no se pudo recorrer {root}: {exc}")

    for cur, dirs, files in os.walk(root, followlinks=False,
                                     onerror=walk_error):
        rel_cur = os.path.relpath(cur, root)
        if rel_cur == ".":
            dirs[:] = [d for d in dirs if d != "nix-support"]
        # os.walk lista symlinks a directorios en dirs; no seguirlos pero sí
        # contarlos como entrada (pueden colisionar con un fichero/directorio
        # real de otro paquete en el prefijo).
        kept_dirs = []
        for d in dirs:
            full = os.path.join(cur, d)
            if os.path.islink(full):
                rel = d if rel_cur == "." else os.path.join(rel_cur, d)
                out.append(rel)
            else:
                kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in files:
            rel = name if rel_cur == "." else os.path.join(rel_cur, name)
            out.append(rel)
    return out


def verify(args):
    prev_by_path, inst = load_prev(args.prev)
    cand_paths = []
    seen = set()
    if args.candidates_file:
        lines = _read_text_checked(
            args.candidates_file, "lista de candidatos").splitlines()
    else:
        lines = []
    for p in lines:
        p = p.strip()
        if p and p not in seen:
            seen.add(p)
            cand_paths.append(p)

    catalog = load_catalog(args.catalog)
    entries_all = []
    for cp in cand_paths:
        if Path(cp).is_dir():
            entries_all.append(entry_of(cp))

    # S2 autónomo: no se materializa en $PREFIX ni participa en el universo
    # de dependencias/conflictos S1. Sus store paths sí coexisten.
    entries = [e for e in entries_all if not e.is_s2]
    s2_entries = [e for e in entries_all if e.is_s2]

    new_entries = [e for e in entries if e.path not in prev_by_path]
    prev_universe = [
        entry_of(p, n, v) for (n, v, p) in inst
        if Path(p).is_dir() and p not in ({e.path for e in s2_entries})
    ]
    universe = entries

    errors = []

    def providers_of(depname):
        for e in universe:
            if e.name == depname:
                yield e, e.version
            if depname in e.provides:
                yield e, e.provides[depname]

    def alt_satisfied(dep, op, ver):
        for _e, ever in providers_of(dep):
            if ever is None:
                if not op or not ver:
                    return True
                continue
            if satisfies(ever, op, ver):
                return True
        return False

    def alt_satisfied_in(dep, op, ver, univ):
        for e in univ:
            cands = []
            if e.name == dep:
                cands.append(e.version)
            if dep in e.provides:
                cands.append(e.provides[dep])
            for ever in cands:
                if ever is None:
                    if not op and not ver:
                        return True
                elif satisfies(ever, op, ver):
                    return True
        return False

    for e in universe:
        is_new = e.path not in prev_by_path
        for group in e.depends:
            if any(alt_satisfied(d, o, v) for d, o, v in group):
                continue
            if not is_new and not any(
                    alt_satisfied_in(d, o, v, prev_universe)
                    for d, o, v in group):
                continue
            details = []
            for d, o, v in group:
                provs = [(pe.name, pv) for pe, pv in providers_of(d)]
                if provs:
                    details.append(
                        f"{d} ({o or ''} {v or ''}) presente: "
                        + ", ".join(f"{n} {pv}" for n, pv in provs))
                elif d in catalog:
                    details.append(
                        f"{d} ({o or ''} {v or ''}) está en el catálogo "
                        f"({catalog[d]}) pero no en la transacción")
                else:
                    details.append(
                        f"{d} ({o or ''} {v or ''}) sin proveedor en catálogo "
                        f"ni perfil")
            errors.append(f"dependencia: {e.name} requiere " + "; ".join(details))

    new_paths_set = {e.path for e in new_entries}
    for owner in universe:
        for group in owner.conflicts:
            for d, o, v in group:
                for target, tver in providers_of(d):
                    if target.path == owner.path:
                        continue
                    if owner.path not in new_paths_set \
                            and target.path not in new_paths_set:
                        continue
                    if (tver is None and not o and not v) or (
                            tver is not None and satisfies(tver, o, v)):
                        errors.append(
                            f"conflicto: {owner.name} entra en conflicto con "
                            f"{target.name} "
                            f"{tver if tver is not None else '(sin versión)'} "
                            f"({d} ({o or ''} {v or ''}))")

    # Versiones/procedencia/ABI del mismo paquete S1: el prefijo no puede
    # representar dos variantes homónimas a la vez.
    by_name = {}
    for e in universe:
        by_name.setdefault(e.name, []).append(e)
    for name, group in sorted(by_name.items()):
        paths = {e.path for e in group}
        if len(paths) < 2:
            continue
        if name not in {e.name for e in new_entries}:
            continue
        desc = ", ".join(
            f"{e.version} [{e.channel}] {e.path}" for e in group)
        channels = {e.channel for e in group}
        abi = " (ABI/procedencia incompatible)" if len(channels) > 1 else ""
        errors.append(
            f"conflicto de versión/procedencia{abi}: {name} tiene varias "
            f"entradas S1 activas en el perfil: {desc}")

    # Colisiones reales en $PREFIX: dos store paths S1 pueden coexistir en el
    # store pero no enlazar el mismo fichero en el prefijo.
    owners = {}
    new_path_set = new_paths_set & {e.path for e in universe}
    for e in universe:
        for rel in path_files(e.path):
            owners.setdefault(rel, []).append(e)
    for rel, group in sorted(owners.items()):
        uniq = []
        seenp = set()
        for e in group:
            if e.path in seenp:
                continue
            seenp.add(e.path)
            uniq.append(e)
        if len(uniq) < 2:
            continue
        # Solo rechaza si la tx introduce/mueve alguna de las variantes.
        if not any(e.path in new_paths_set for e in uniq):
            continue
        detail = ", ".join(
            f"{e.name} {e.version} [{e.channel}] ({e.path})" for e in uniq)
        channels = {e.channel for e in uniq}
        abi = " (ABI/procedencia incompatible)" if len(channels) > 1 else ""
        errors.append(
            f"conflicto de archivos en {args.prefix}/{rel}{abi}: {detail}")

    if errors:
        for e in errors:
            print(e, file=sys.stderr)
        return 1
    return 0


def snapshot_manifest(args):
    """Escribe nombre<TAB>versión<TAB>path de un manifest.json de perfil.

    Fail-closed (TN-002): un manifiesto ilegible, JSON inválido o con
    estructura inesperada NO se sustituye por un perfil vacío; se informa y
    se devuelve error sin escribir la salida.
    """
    text = _read_text_checked(args.manifest, "manifest.json")
    data = _strict_json_loads(text, "manifest.json")
    if not isinstance(data, dict):
        raise ClosureError("manifest.json: la raíz debe ser un objeto JSON")
    version = data.get("version")
    if type(version) is not int or version != 3:
        raise ClosureError(
            f"manifest.json: versión de manifiesto no soportada: {version!r}")
    els = data.get("elements")
    if not isinstance(els, dict):
        raise ClosureError("manifest.json: falta 'elements' como objeto")
    out_lines = []
    for name, el in els.items():
        if not isinstance(name, str) or not name:
            raise ClosureError("manifest.json: elemento con nombre inválido")
        if not isinstance(el, dict):
            raise ClosureError(
                f"manifest.json: elemento inválido: {name}")
        if not isinstance(el.get("active", True), bool):
            raise ClosureError(
                f"manifest.json: active inválido en {name}")
        if not el.get("active", True):
            continue
        store_paths = el.get("storePaths")
        if not isinstance(store_paths, list):
            raise ClosureError(
                f"manifest.json: storePaths inválido en {name}")
        for p in store_paths:
            if not isinstance(p, str) or not p:
                raise ClosureError(
                    f"manifest.json: storePath inválido en {name}: {p!r}")
            if not Path(p).is_dir():
                raise ClosureError(
                    f"manifest.json: store path inexistente o no directorio: {p}")
            name_pkg, ver, _url, _sha, _arch = meta(p)
            if getattr(args, "flags", False):
                explicit = 1 if (el.get("url") or el.get("originalUrl")
                                 or el.get("attrPath")) else 0
                out_lines.append(f"{name_pkg}\t{ver}\t{p}\t{explicit}")
            else:
                out_lines.append(f"{name_pkg}\t{ver}\t{p}")
    target = Path(args.out)
    tmp = target.with_name(
        f".{target.name}.tmp.{os.getpid()}")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            "\n".join(out_lines) + ("\n" if out_lines else ""),
            encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ClosureError(
            f"no se pudo escribir el snapshot {target}: {exc}") from exc
    return 0


# ---------------------------------------------------------------------------
# Planificador común S1 (P0.A): decide los proveedores a activar antes de
# mutar el perfil, sin confundir el cierre del store con los paquetes que se
# materializan en $PREFIX.
# ---------------------------------------------------------------------------


def read_snapshot(path):
    """Lee nombre<TAB>versión<TAB>path[<TAB>explicit] de un snapshot."""
    rows = []
    if not path:
        return rows
    if not os.path.lexists(path):
        raise ClosureError(f"no existe el snapshot: {path}")
    text = _read_text_checked(path, "snapshot")
    if not text:
        return rows
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 3 or not parts[2]:
            raise ClosureError(
                f"snapshot {path}:{lineno} con formato inválido")
        explicit = True
        if len(parts) >= 4 and parts[3].strip() != "":
            explicit = parts[3].strip() not in ("0", "false", "no")
        rows.append((parts[0], parts[1], parts[2], explicit))
    return rows


def read_path_list(path):
    if not path:
        return []
    if not os.path.lexists(path):
        raise ClosureError(f"no existe la lista de rutas: {path}")
    return [line.strip() for line in
            _read_text_checked(path, "lista de rutas").splitlines()
            if line.strip()]


def payload_signature(root):
    """Huella estable del payload materializable de un store path.

    Excluye la metadata de grafo ``nix-support/termux-deps`` (referencias Nix
    exactas) y el marcador S2; el resto (tipos, modos, permisos, enlaces y
    contenido) debe coincidir para considerar equivalentes dos instancias.
    """
    out = []
    root = str(root)
    if not os.path.isdir(root):
        return ()

    def walk_error(exc):
        raise ClosureError(f"no se pudo recorrer {root}: {exc}")

    for cur, dirs, files in os.walk(root, followlinks=False,
                                     onerror=walk_error):
        dirs.sort()
        files.sort()
        rel_cur = os.path.relpath(cur, root)
        rel_cur = "" if rel_cur == "." else rel_cur.replace(os.sep, "/")
        if rel_cur.startswith("nix-support"):
            continue
        kept = []
        for d in dirs:
            full = os.path.join(cur, d)
            rel = d if not rel_cur else rel_cur + "/" + d
            if os.path.islink(full):
                out.append(("L", rel, os.readlink(full)))
            else:
                out.append(("D", rel, stat_mode(full)))
                kept.append(d)
        dirs[:] = kept
        for name in files:
            full = os.path.join(cur, name)
            rel = name if not rel_cur else rel_cur + "/" + name
            if os.path.islink(full):
                out.append(("L", rel, os.readlink(full)))
            else:
                try:
                    st = os.lstat(full)
                    if not os.path.isfile(full):
                        out.append(("?", rel, st.st_mode))
                        continue
                    h = hashlib.sha256()
                    with open(full, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                    out.append(("F", rel, stat_mode(st.st_mode),
                                bool(st.st_mode & 0o111), h.hexdigest()))
                except OSError as exc:
                    out.append(("!", rel, str(exc)))
    return tuple(out)


def stat_mode(value):
    if isinstance(value, int):
        return stat.S_IMODE(value)
    try:
        return stat.S_IMODE(os.lstat(value).st_mode)
    except OSError:
        return 0


def logical_equivalent(a, b, sig_cache=None):
    """Misma identidad lógica y payload materializable equivalente.

    No sustituye referencias exactas dentro de NAR: solo sirve para elegir
    una representación activa determinista cuando la identidad de proveedor
    (nombre, versión, archivo .deb/sha256, canal/ABI y arch) coincide.
    """
    if a.name != b.name or a.version != b.version:
        return False
    if a.channel != b.channel:
        return False
    ma = meta_arch(a.path)
    mb = meta_arch(b.path)
    if ma and mb and ma != mb:
        return False
    sa = a.sha.strip()
    sb = b.sha.strip()
    if sa and sb and sa != sb:
        return False
    if bool(sa) != bool(sb):
        return False
    if sig_cache is None:
        sig_cache = {}
    for e in (a, b):
        if e.path not in sig_cache:
            sig_cache[e.path] = payload_signature(e.path)
    return sig_cache[a.path] == sig_cache[b.path]


def meta_arch(path):
    _n, _v, _u, _s, arch = read_meta(path)
    return arch


def entry_has_provide(e, dep, op=None, ver=None):
    """¿La entrada provee ``dep`` satisfaciendo (op, ver)?

    Se comprueban tanto el nombre propio como ``Provides``: un paquete con
    nombre literal que no satisface la versión todavía puede satisfacerla
    mediante una capacidad versionada declarada en ``Provides``.
    """
    if e.name == dep and satisfies(e.version, op, ver):
        return True
    if dep in e.provides:
        pv = e.provides[dep]
        if pv is None or pv == "":
            return not op and not ver
        return satisfies(pv, op, ver)
    return False


def select_group_satisfied(group, selected_entries):
    for dep, op, ver in group:
        for e in selected_entries:
            if entry_has_provide(e, dep, op, ver):
                return True
    return False


def conflict_pair(owner, target):
    for group in owner.conflicts:
        for d, o, v in group:
            if entry_has_provide(target, d, o, v):
                return True
    return False


def plan_closure(args):
    """Genera un plan S1 determinista a partir de snapshots y del cierre del store.

    Salida JSON:
      add: store paths que deben añadirse al perfil (dependencias S1)
      remove: store paths/entradas activas que deben retirarse antes de añadir
      selected/skipped/errors: diagnóstico determinista.
    """
    result = {
        "schema": 1,
        "add": [],
        "remove": [],
        "selected": [],
        "skipped": [],
        "errors": [],
    }
    errors = result["errors"]
    skipped = result["skipped"]
    remove = []
    remove_seen = set()

    def add_remove(p, why):
        if p and p not in remove_seen and p not in requested_set:
            remove_seen.add(p)
            remove.append(p)
            skipped.append({"path": p, "reason": why})

    base_rows = read_snapshot(args.base)
    requested_paths = read_path_list(args.requested_file)
    closure_paths = read_path_list(args.closure_file)
    requested_set = set(requested_paths)

    # Universo de paths: base + solicitados + cierre (sin duplicados).
    order = []
    seen_order = set()
    for p in ([r[2] for r in base_rows] + requested_paths + closure_paths):
        if p and p not in seen_order:
            seen_order.add(p)
            order.append(p)
    entries = {}
    for p in order:
        if not os.path.isdir(p):
            errors.append(f"store path inexistente o no directorio: {p}")
            continue
        entries[p] = entry_of(p)

    base_entries = []
    seen_base = set()
    for name, ver, p, explicit in base_rows:
        if p in seen_base:
            continue
        seen_base.add(p)
        e = entries.get(p)
        if e is None:
            continue
        e.explicit = explicit
        base_entries.append(e)

    req_entries = []
    seen_req = set()
    for p in requested_paths:
        if p in seen_req:
            continue
        seen_req.add(p)
        e = entries.get(p)
        if e is None:
            continue
        e.explicit = True
        req_entries.append(e)

    # S2 autónomo: no participa en el universo S1 ni se materializa.
    s2_paths = {p for p, e in entries.items() if e.is_s2}
    base_s1 = [e for e in base_entries if e.path not in s2_paths]
    req_s1 = [e for e in req_entries if e.path not in s2_paths]
    base_path_set = {e.path for e in base_entries}
    req_path_set = {e.path for e in req_entries}
    closure_seen = set()
    candidates = []
    for p in closure_paths:
        if p in closure_seen:
            continue
        closure_seen.add(p)
        if p in base_path_set or p in req_path_set or p in s2_paths:
            continue
        e = entries.get(p)
        if e is None:
            continue
        candidates.append(e)

    def conflict_message(group, abi=False):
        desc = ", ".join(
            f"{e.version} [{e.channel}] {e.path}" for e in group)
        label = "conflicto de versión/procedencia"
        suffix = " (ABI/procedencia incompatible)" if abi else ""
        return f"{label}{suffix}: {group[0].name} tiene varias entradas S1 activas en el perfil: {desc}"

    # 1) Raíces solicitadas explícitamente. Una raíz explícita reemplaza a
    #    una entrada previa del mismo paquete si es compatible (equivalente o
    #    upgrade en el mismo canal/ABI); nunca hace downgrade ni cambio de
    #    canal silencioso.
    fixed = {}
    req_by_name = {}
    for e in req_s1:
        prev = req_by_name.get(e.name)
        if prev is not None:
            if logical_equivalent(prev, e):
                add_remove(e.path, "instancia equivalente solicitada redundante")
                skipped.append({"path": e.path,
                                "reason": f"equivalente a {prev.path}"})
                continue
            abi = prev.channel != e.channel
            errors.append(conflict_message([prev, e], abi=abi))
            continue
        req_by_name[e.name] = e

    for name, e in req_by_name.items():
        same_base = [b for b in base_s1
                     if b.name == name and b.path != e.path]
        conflict = False
        for b in same_base:
            if b.channel != e.channel:
                errors.append(conflict_message([b, e], abi=True))
                conflict = True
                continue
            if logical_equivalent(b, e):
                add_remove(b.path, f"equivalente a la raíz solicitada {e.path}")
                continue
            c = cmpv(e.version, b.version)
            if c < 0:
                errors.append(
                    f"conflicto de versión/procedencia: downgrade no permitido "
                    f"de {name} ({b.version} [{b.channel}] {b.path} -> "
                    f"{e.version} [{e.channel}] {e.path})")
                conflict = True
            elif c > 0:
                # Upgrade explícito solicitado por el comando actual.
                add_remove(b.path,
                           f"reemplazado por la raíz solicitada {e.path}")
            else:
                errors.append(
                    f"conflicto de identidad: {name} {e.version} tiene "
                    f"instancias no equivalentes ({b.path} y {e.path})")
                conflict = True
        # Se conserva la raíz aunque haya error para diagnóstico; el
        # retorno 1 impide aplicar cualquier plan con errores.
        fixed[name] = e

    # 2) Resto de entradas previas (explicitas o dependencias automáticas).
    for b in base_s1:
        if b.path in requested_set or b.path in remove_seen:
            continue
        if b.name in req_by_name:
            continue
        prev = fixed.get(b.name)
        if prev is not None:
            if prev.path == b.path:
                continue
            if logical_equivalent(prev, b):
                add_remove(b.path, f"duplicado equivalente de {prev.path}")
            else:
                errors.append(
                    conflict_message([prev, b],
                                     abi=prev.channel != b.channel))
            continue
        fixed[b.name] = b

    # 3) Grupo de candidatos del cierre por nombre lógico.
    by_name_all = {}
    for e in candidates:
        if e.path in remove_seen or e.path in fixed_paths(fixed):
            continue
        by_name_all.setdefault(e.name, []).append(e)

    # Candidatos con mismo nombre que un proveedor fijo: se omite salvo que
    # no sea equivalente y el proveedor fijo no satisfaga las restricciones
    # (se evalúa en el bucle; aquí quedan como alternativas).
    choices = {}
    alt_by_name = {}
    for name, ents in by_name_all.items():
        # Deduplicar por identidad/payload de forma determinista.
        uniq = []
        sig_cache = {}
        for e in sorted(ents, key=lambda x: x.path):
            dup = None
            for u in uniq:
                if logical_equivalent(u, e, sig_cache):
                    dup = u
                    break
            if dup is not None:
                skipped.append({"path": e.path,
                                "reason": f"equivalente a {dup.path}"})
                continue
            uniq.append(e)
        alt_by_name[name] = uniq
        # Misma versión/canal con payload no equivalente entre candidatos:
        # no se elige una representación arbitraria.
        for i, ea in enumerate(uniq):
            for eb in uniq[i + 1:]:
                if ea.version == eb.version and ea.channel == eb.channel:
                    errors.append(
                        f"conflicto de identidad: {name} {ea.version} tiene "
                        f"instancias no equivalentes ({ea.path} y {eb.path})")
        if name not in fixed and uniq:
            # Preferencia determinista: mayor versión (nunca la más antigua
            # por orden léxico del store path); empate resuelto por path.
            best = uniq[0]
            for cand in uniq[1:]:
                if cand.channel != best.channel:
                    errors.append(
                        f"conflicto de versión/procedencia (ABI/procedencia "
                        f"incompatible): {name} presenta candidatos en canales "
                        f"distintos ({best.version} [{best.channel}] "
                        f"{best.path} y {cand.version} [{cand.channel}] "
                        f"{cand.path})")
                    continue
                if cmpv(cand.version, best.version) > 0 \
                        or (cmpv(cand.version, best.version) == 0
                            and cand.path < best.path):
                    best = cand
            choices[name] = best

    # Misma versión/canal pero payload no equivalente: no se elige en
    # silencio una representación distinta (solo las equivalentes se dedup).
    sig_cache = {}
    for name, fe in fixed.items():
        for cand in alt_by_name.get(name, []):
            if cand.version == fe.version and cand.channel == fe.channel \
                    and not logical_equivalent(fe, cand, sig_cache):
                errors.append(
                    f"conflicto de identidad: {name} {fe.version} tiene "
                    f"instancias no equivalentes ({fe.path} y {cand.path})")

    # 4) Validación iterativa de dependencias, conflictos y colisiones.
    fixed_names = set(fixed)

    def provider_entries(sel):
        return list(sel.values())

    def tries_satisfy(e, group):
        for dep, op, ver in group:
            if entry_has_provide(e, dep, op, ver):
                return True
        return False

    all_alt_entries = [e for ents in alt_by_name.values() for e in ents]

    def options_for_group(group, selected, exclude_name=None):
        """Todos los candidatos que satisfacen alguna alternativa del grupo.

        Busca por capacidad (nombre propio o ``Provides``) en todo el
        universo de candidatos, no solo en entradas cuyo nombre coincide con
        la dependencia; así un proveedor virtual puede seleccionarse.
        """
        opts = []
        for dep, op, ver in group:
            for e in all_alt_entries + list(fixed.values()):
                if exclude_name and e.name == exclude_name:
                    continue
                if entry_has_provide(e, dep, op, ver):
                    opts.append(e)
        uniq = {e.path: e for e in opts}

        def rank(e):
            # Preferir el proveedor ya fijado/seleccionado, luego el que ya
            # está en selected, y por último orden determinista por nombre
            # y path (versión mayor ya viene acotada por la restricción).
            return (0 if e.name in fixed else 1,
                    0 if e in selected else 1,
                    e.name, e.path)
        return sorted(uniq.values(), key=rank)

    # Instantánea previa al bucle greedy: si el camino rápido no encuentra
    # una selección consistente, la búsqueda acotada parte de las raíces y
    # dependencias base sin las mutaciones del greedy.
    greedy_fixed = dict(fixed)
    greedy_choices = dict(choices)
    greedy_remove = list(remove)
    greedy_remove_seen = set(remove_seen)
    greedy_skipped = [dict(x) for x in skipped]
    pre_error_count = len(errors)
    initial_selected = dict(greedy_fixed)
    for name, e in greedy_choices.items():
        if name not in initial_selected:
            initial_selected[name] = e
    initial_required_names = set(greedy_fixed)
    mutable_auto_names = {
        b.name for b in base_s1
        if not b.explicit and b.name not in req_by_name
        and b.path not in greedy_remove_seen
    }
    immutable_names = initial_required_names - mutable_auto_names

    last_errors = []
    configured_rounds = getattr(args, "max_rounds", 0) or 0
    budget = (configured_rounds if configured_rounds > 0
              else max(4, len(alt_by_name) + 4))
    converged = False
    for _round in range(budget):
        selected = dict(fixed)
        for name, e in choices.items():
            if name not in fixed:
                selected[name] = e
        sel_entries = provider_entries(selected)
        changed = False
        round_errors = []

        for e in sorted(sel_entries, key=lambda x: (x.name, x.path)):
            for group in e.depends:
                if select_group_satisfied(group, sel_entries):
                    continue
                # Buscar un proveedor alternativo completo que satisfaga el
                # grupo (nombre propio o Provides versionado).
                target_e = None
                replace_fixed = None
                for cand in options_for_group(group, sel_entries):
                    if any((conflict_pair(cand, x) or conflict_pair(x, cand))
                           for x in sel_entries
                           if x.name != cand.name and x.path != cand.path):
                        continue
                    if cand.path in (x.path for x in sel_entries):
                        continue
                    if cand.name in fixed:
                        old = fixed[cand.name]
                        if old.path == cand.path:
                            continue
                        # Un paquete explícito no se cambia en silencio; una
                        # dependencia automática solo puede subir en el mismo
                        # canal/ABI (nunca downgrade).
                        if old.explicit or old.channel != cand.channel \
                                or cmpv(cand.version, old.version) <= 0:
                            continue
                        replace_fixed = (cand.name, old, cand)
                    else:
                        target_e = cand
                    if replace_fixed is not None or target_e is not None:
                        break
                if replace_fixed is not None:
                    dep_name, old, cand = replace_fixed
                    fixed[dep_name] = cand
                    add_remove(old.path,
                               f"dependencia automática reemplazada por {cand.path} ({cand.version})")
                    changed = True
                    continue
                if target_e is not None:
                    if choices.get(target_e.name) is None or \
                            choices[target_e.name].path != target_e.path:
                        choices[target_e.name] = target_e
                        changed = True
                    continue
                # ¿El proveedor fijo del nombre existe pero no satisface la
                # restricción? Se explica la cadena completa.
                details = []
                for dep, op, ver in group:
                    provs = [(x.name, x.version) for x in sel_entries
                             if x.name == dep or dep in x.provides]
                    if provs:
                        details.append(
                            f"{dep} ({op or ''} {ver or ''}) presente: "
                            + ", ".join(f"{n} {v}" for n, v in provs))
                    else:
                        avail = [(x.name, x.version) for x in
                                 alt_by_name.get(dep, [])]
                        if avail:
                            details.append(
                                f"{dep} ({op or ''} {ver or ''}) candidatos: "
                                + ", ".join(f"{n} {v}" for n, v in avail))
                        else:
                            details.append(
                                f"{dep} ({op or ''} {ver or ''}) sin proveedor "
                                "en catálogo ni perfil")
                round_errors.append(
                    f"dependencia: {e.name} {e.version} requiere "
                    + "; ".join(details))
        if changed:
            last_errors = round_errors
            continue

        # Conflictos Declarados (Conflicts/Breaks) entre seleccionados.
        for owner in sorted(sel_entries, key=lambda x: (x.name, x.path)):
            for group in owner.conflicts:
                for dep, op, ver in group:
                    for target in list(sel_entries):
                        if target.path == owner.path:
                            continue
                        if not entry_has_provide(target, dep, op, ver):
                            continue
                        target_name = target.name
                        if target_name in fixed:
                            round_errors.append(
                                f"conflicto: {owner.name} entra en conflicto "
                                f"con {target.name} {target.version} "
                                f"({dep} ({op or ''} {ver or ''}))")
                            continue
                        alt = None
                        for cand in alt_by_name.get(target_name, []):
                            if cand.path == target.path:
                                continue
                            if entry_has_provide(cand, dep, op, ver):
                                continue
                            if any(conflict_pair(cand, x) or conflict_pair(x, cand)
                                   for x in sel_entries
                                   if x.path not in (target.path, cand.path)):
                                continue
                            alt = cand
                            break
                        if alt is not None:
                            choices[target_name] = alt
                            changed = True
                            break
                        round_errors.append(
                            f"conflicto: {owner.name} entra en conflicto con "
                            f"{target.name} {target.version} "
                            f"({dep} ({op or ''} {ver or ''}))")
                    if changed:
                        break
                if changed:
                    break
            if changed:
                break
        if changed:
            last_errors = round_errors
            continue

        # Colisiones reales de ficheros entre proveedores seleccionados.
        owners = {}
        for e in sel_entries:
            for rel in path_files(e.path):
                owners.setdefault(rel, []).append(e)
        for rel, group in sorted(owners.items()):
            uniq = []
            seenp = set()
            for e in group:
                if e.path in seenp:
                    continue
                seenp.add(e.path)
                uniq.append(e)
            if len(uniq) < 2:
                continue
            detail = ", ".join(
                f"{e.name} {e.version} [{e.channel}] ({e.path})"
                for e in uniq)
            channels = {e.channel for e in uniq}
            abi = " (ABI/procedencia incompatible)" if len(channels) > 1 else ""
            round_errors.append(
                f"conflicto de archivos en {args.prefix}/{rel}{abi}: {detail}")

        last_errors = round_errors
        converged = True
        break
    if not converged:
        last_errors.append(
            f"planificador no convergió tras {budget} iteraciones "
            "(presupuesto agotado); no se autoriza mutar el perfil")

    if pre_error_count > 0:
        resolution_status = "unsatisfiable"
    elif converged and not last_errors:
        resolution_status = "solution"
    elif not converged:
        resolution_status = "incomplete"
    else:
        resolution_status = "unsatisfiable"
    search_method = "greedy"
    search_budget = int(getattr(args, "max_search_states", 0) or 0)
    if search_budget <= 0:
        search_budget = 20000
    search_stats = {
        "method": search_method,
        "visited_states": 1 if converged else 0,
        "budget": search_budget,
        "exhausted": False,
    }

    # NPS-016: respaldo de búsqueda acotada determinista. Se activa solo si
    # el camino greedy convergió pero dejó errores de selección (dependencia,
    # conflicto o colisión) y no hay errores inmutables previos. Explora
    # combinaciones coordinadas de versiones/proveedores con estados
    # canónicos visitados una sola vez; cada solución se valida de forma
    # independiente antes de autorizar cualquier cambio en el perfil.
    search_allowed = (
        pre_error_count == 0 and
        ((converged and last_errors) or
         (not converged and configured_rounds == 0)))
    if search_allowed:
        all_search_entries = []
        seen_search_paths = set()
        for e in all_alt_entries + list(greedy_fixed.values()) + \
                [x for v in greedy_choices.values() for x in [v]]:
            if e.path not in seen_search_paths:
                seen_search_paths.add(e.path)
                all_search_entries.append(e)
        domain_by_name: dict[str, list] = {}
        for e in all_search_entries:
            domain_by_name.setdefault(e.name, []).append(e)

        def entry_cmp(a, b):
            c = cmpv(a.version, b.version)
            if c != 0:
                return -c  # versión mayor primero
            if a.name != b.name:
                return -1 if a.name < b.name else 1
            if a.path != b.path:
                return -1 if a.path < b.path else 1
            return 0
        for name in domain_by_name:
            domain_by_name[name] = sorted(
                domain_by_name[name], key=cmp_to_key(entry_cmp))

        # Solo pueden retirarse entradas automáticas que participan como
        # candidatas de algún grupo de dependencias; un path de cierre
        # ajeno (sin grupo que lo requiera) nunca se descarta en silencio
        # para ocultar una colisión o conflicto.
        droppable_names = set()
        for e in all_search_entries:
            for group in e.depends:
                for dep, op, ver in group:
                    for cand in all_search_entries:
                        if entry_has_provide(cand, dep, op, ver):
                            droppable_names.add(cand.name)

        def can_apply(sel, cand):
            name = cand.name
            if name in immutable_names:
                return False
            old = sel.get(name)
            if old is not None:
                if old.path == cand.path:
                    return False
                if old.channel != cand.channel:
                    return False
                if name in mutable_auto_names:
                    # Dependencia automática preinstalada: nunca downgrade.
                    return cmpv(cand.version, old.version) > 0
                return True
            if name in greedy_fixed and name in immutable_names:
                return False
            return True

        def state_problems(sel):
            entries = list(sel.values())
            problems = []
            for i, a in enumerate(sorted(entries, key=lambda x: (x.name, x.path))):
                for b in sorted(entries, key=lambda x: (x.name, x.path))[i + 1:]:
                    if a.path == b.path:
                        continue
                    if conflict_pair(a, b) or conflict_pair(b, a):
                        problems.append((
                            f"conflicto entre {a.name} {a.version} y "
                            f"{b.name} {b.version}", [a, b]))
            owners = {}
            for e in entries:
                for rel in path_files(e.path):
                    owners.setdefault(rel, []).append(e)
            for rel, group in sorted(owners.items()):
                uniq = {}
                for e in group:
                    uniq.setdefault(e.path, e)
                if len(uniq) < 2:
                    continue
                vals = list(uniq.values())
                problems.append((
                    f"conflicto de archivos en {args.prefix}/{rel}: " +
                    ", ".join(f"{e.name} {e.version}" for e in vals), vals))
            return problems

        def satisfied_options(group, sel):
            opts = []
            for e in all_search_entries:
                for dep, op, ver in group:
                    if entry_has_provide(e, dep, op, ver):
                        opts.append(e)
                        break
            uniq = {e.path: e for e in opts}
            return sorted(uniq.values(), key=cmp_to_key(entry_cmp))

        search_visited = set()
        search_states = 0
        search_exhausted = False
        search_failure = {"reason": "sin selección consistente",
                          "package": None, "group": None}

        def search(sel):
            nonlocal search_states, search_exhausted, search_failure
            key = tuple(sorted((n, e.path) for n, e in sel.items()))
            if key in search_visited:
                return None
            if search_states >= search_budget:
                search_exhausted = True
                return None
            search_visited.add(key)
            search_states += 1

            problems = state_problems(sel)
            if problems:
                msg, involved = problems[0]
                search_failure = {"reason": msg,
                                  "package": involved[0].name,
                                  "group": None}
                branched = False
                for ent in sorted(involved, key=lambda x: (x.name, x.path)):
                    for cand in domain_by_name.get(ent.name, []):
                        if not can_apply(sel, cand):
                            continue
                        branched = True
                        new = dict(sel)
                        new[cand.name] = cand
                        found = search(new)
                        if found is not None:
                            return found
                        if search_exhausted:
                            return None
                    if (ent.name in sel and
                            ent.name not in initial_required_names and
                            ent.name in droppable_names):
                        branched = True
                        new = dict(sel)
                        del new[ent.name]
                        found = search(new)
                        if found is not None:
                            return found
                        if search_exhausted:
                            return None
                if not branched:
                    return None
                # Si las alternativas directas no bastaron, permitir que el
                # nivel anterior reconsidere su elección.
                return None

            for e in sorted(sel.values(), key=lambda x: (x.name, x.path)):
                for group in e.depends:
                    if select_group_satisfied(group, list(sel.values())):
                        continue
                    deps_txt = ", ".join(
                        f"{d} ({o or ''} {v or ''})".strip()
                        for d, o, v in group)
                    search_failure = {
                        "reason": f"{e.name} requiere {deps_txt}",
                        "package": e.name, "group": group}
                    opts = satisfied_options(group, sel)
                    for cand in opts:
                        if not can_apply(sel, cand):
                            continue
                        new = dict(sel)
                        new[cand.name] = cand
                        found = search(new)
                        if found is not None:
                            return found
                        if search_exhausted:
                            return None
                    # Reconsiderar la versión/proveedor del propio paquete
                    # que declara la dependencia (cambio coordinado).
                    for cand in domain_by_name.get(e.name, []):
                        if not can_apply(sel, cand):
                            continue
                        new = dict(sel)
                        new[cand.name] = cand
                        found = search(new)
                        if found is not None:
                            return found
                        if search_exhausted:
                            return None
                    if (e.name in sel and
                            e.name not in initial_required_names and
                            e.name in droppable_names):
                        new = dict(sel)
                        del new[e.name]
                        found = search(new)
                        if found is not None:
                            return found
                        if search_exhausted:
                            return None
                    return None
            return sel

        solution = search(dict(initial_selected))
        search_method = "bounded-backtracking"
        search_stats = {
            "method": search_method,
            "visited_states": search_states,
            "budget": search_budget,
            "exhausted": search_exhausted,
        }
        if solution is not None:
            # Validación independiente final de la selección encontrada:
            # dependencias, conflictos y colisiones ya se comprueban también
            # en el bloque final, que rechaza cualquier plan no válido.
            fixed.clear()
            fixed.update(solution)
            choices.clear()
            last_errors = []
            remove[:] = []
            remove_seen.clear()
            skipped[:] = [dict(x) for x in greedy_skipped]
            selected_paths = {e.path for e in solution.values()}
            for b in base_s1:
                if b.path in requested_set or b.path in remove_seen:
                    continue
                chosen = solution.get(b.name)
                if chosen is not None and chosen.path == b.path:
                    continue
                add_remove(
                    b.path,
                    f"reemplazado o no seleccionado por {chosen.path}"
                    if chosen is not None else
                    "no seleccionado en búsqueda acotada")
            converged = True
            resolution_status = "solution"
        elif search_exhausted:
            resolution_status = "incomplete"
            last_errors = list(last_errors) + [
                f"presupuesto de búsqueda acotada agotado tras "
                f"{search_states} estados (límite {search_budget}); "
                "búsqueda incompleta: no demuestra que las restricciones "
                "sean insatisfacibles; no se autoriza mutar el perfil"]
        else:
            resolution_status = "unsatisfiable"
            # La búsqueda acotada agotó todas las ramas del universo
            # modelado sin solución. Si el presupuesto de iteraciones greedy
            # era automático, reemplazar el mensaje de no-convergencia por el
            # diagnóstico de insatisfacibilidad comprobada (no es agotamiento
            # de búsqueda). Con --max-rounds explícito se conserva el
            # contrato histórico de presupuesto de iteraciones.
            reason = str(search_failure.get("reason") or "").strip()
            if configured_rounds == 0 and reason:
                label = ("conflicto" if reason.startswith("conflicto")
                         else "dependencia")
                last_errors = [
                    f"{label}: {reason}; sin combinación válida en el "
                    "universo modelado"]

    # Validación final de consistencia: el cierre seleccionado debe satisfacer
    # todas las dependencias (incluidos proveedores virtuales), no contener
    # conflictos declarados ni colisiones de archivos aplicables. Esta
    # comprobación es independiente del bucle iterativo y también se aplica
    # cuando el presupuesto se agota sin converger.
    final_selected = dict(fixed)
    for name, e in choices.items():
        if name not in fixed:
            final_selected[name] = e
    final_entries = list(final_selected.values())
    final_errors = []
    for e in sorted(final_entries, key=lambda x: (x.name, x.path)):
        for group in e.depends:
            if not select_group_satisfied(group, final_entries):
                deps = ", ".join(f"{d} ({o or ''} {v or ''})".strip()
                                 for d, o, v in group)
                final_errors.append(
                    f"consistencia final: {e.name} {e.version} requiere {deps}")
        for group in e.conflicts:
            for target in final_entries:
                if target.path == e.path:
                    continue
                for dep, op, ver in group:
                    if entry_has_provide(target, dep, op, ver):
                        final_errors.append(
                            f"consistencia final: conflicto {e.name} -> "
                            f"{target.name} {target.version}")
    # Ciclos de runtime (las dependencias de build no participan). Un ciclo
    # de runtime es metadato válido de paquetes preconstruidos y no impide
    # activar el perfil; se informa sin convertirlo en error fatal. Los ciclos
    # imposibles de construir pertenecen a la reconstrucción Nix de
    # derivaciones (Workstream D), no al planificador de perfil.
    dep_names = {}
    for e in final_entries:
        targets = []
        for group in e.depends:
            for target in final_entries:
                if target.path == e.path:
                    continue
                if any(entry_has_provide(target, d, o, v)
                       for d, o, v in group):
                    if target.name not in targets:
                        targets.append(target.name)
        dep_names[e.name] = targets
    color = {name: 0 for name in dep_names}
    stack = []
    runtime_cycles = []

    def visit_cycle(node):
        color[node] = 1
        stack.append(node)
        for nxt in dep_names.get(node, []):
            if nxt not in color:
                continue
            if color[nxt] == 1:
                idx = stack.index(nxt)
                cyc = stack[idx:] + [nxt]
                if cyc not in runtime_cycles:
                    runtime_cycles.append(cyc)
            elif color[nxt] == 0:
                visit_cycle(nxt)
        stack.pop()
        color[node] = 2
    for node in sorted(dep_names):
        if color[node] == 0:
            visit_cycle(node)
    # Colisiones reales de ficheros entre la selección final (revalidación
    # independiente del bucle; aplica también si se agotó el presupuesto).
    final_owners = {}
    for e in final_entries:
        for rel in path_files(e.path):
            final_owners.setdefault(rel, []).append(e)
    for rel, group in sorted(final_owners.items()):
        uniq = []
        seenp = set()
        for e in group:
            if e.path in seenp:
                continue
            seenp.add(e.path)
            uniq.append(e)
        if len(uniq) < 2:
            continue
        detail = ", ".join(
            f"{e.name} {e.version} [{e.channel}] ({e.path})"
            for e in uniq)
        channels = {e.channel for e in uniq}
        abi = " (ABI/procedencia incompatible)" if len(channels) > 1 else ""
        final_errors.append(
            f"conflicto de archivos en {args.prefix}/{rel}{abi}: {detail}")
    if final_errors:
        existing = set(errors)
        existing.update(last_errors)
        for err in final_errors:
            if err not in existing:
                last_errors.append(err)
    if last_errors:
        errors.extend(last_errors)
    if resolution_status == "solution" and (errors or final_errors):
        resolution_status = "unsatisfiable"

    # 5) Construir resultado determinista (aunque haya errores: diagnóstico).
    selected = dict(fixed)
    for name, e in choices.items():
        if name not in fixed:
            selected[name] = e
    selected_paths = {e.path for e in selected.values()}
    # Candidatos no seleccionados (incluidos los de nombres fijos).
    for name, ents in alt_by_name.items():
        for e in ents:
            if e.path in selected_paths:
                continue
            if name in fixed:
                reason = (f"proveedor activo {fixed[name].path} "
                          f"({fixed[name].version} [{fixed[name].channel}])")
            else:
                cur = choices.get(name)
                reason = (f"no seleccionado; proveedor elegido "
                          f"{cur.path}" if cur else "no seleccionado")
            skipped.append({"path": e.path, "reason": reason})

    active_known = base_path_set | req_path_set
    add = sorted(p for p in selected_paths if p not in active_known)
    # NPS-015: trazar proveedores lógicos seleccionados contra las
    # referencias inmutables realmente embebidas en cada entrada. Nunca se
    # sustituye una referencia histórica por el proveedor lógico más nuevo:
    # se conserva y se hace explícita; si una referencia embebida no existe
    # en el store, se falla cerrado.
    logical_refs = {}
    preserved_refs = set()
    for e in sorted(final_entries, key=lambda x: (x.name, x.path)):
        selected_providers = {}
        for group in e.depends:
            for dep, op, ver in group:
                for target in final_entries:
                    if target.path == e.path:
                        continue
                    if entry_has_provide(target, dep, op, ver):
                        selected_providers.setdefault(dep, [])
                        if target.path not in selected_providers[dep]:
                            selected_providers[dep].append(target.path)
        embedded = sorted(e.nix_refs)
        provider_paths = {p for paths in selected_providers.values()
                          for p in paths}
        historical = sorted(p for p in embedded if p not in provider_paths)
        missing_provider = sorted(
            p for p in provider_paths if p not in set(embedded))
        store_root = str(args.store).rstrip("/") + os.sep
        missing_embedded = sorted(
            p for p in historical
            if p.startswith(store_root) and not os.path.isdir(p))
        for p in historical:
            preserved_refs.add(p)
        trace = {
            "declaredDeps": [" ".join(
                f"{d} ({o or ''} {v or ''})".strip()
                for d, o, v in g) for g in e.depends],
            "embeddedInputDrvs": embedded,
            "selectedProviderDrvs": selected_providers,
            "historicalInputDrvs": historical,
            "missingProviderDrvs": missing_provider,
            "effectiveRuntimeClosure": sorted(
                set(embedded) | provider_paths),
            "ok": not historical and not missing_provider and not missing_embedded,
        }
        if historical or missing_provider:
            logical_refs[e.name] = trace
        if missing_embedded:
            final_errors.append(
                "referencia lógica histórica ausente en el store: "
                + f"{e.name}: " + ", ".join(missing_embedded))
    if final_errors:
        existing = set(errors)
        existing.update(last_errors)
        for err in final_errors:
            if err not in existing:
                last_errors.append(err)
    if last_errors:
        errors.extend(last_errors)
    if resolution_status == "solution" and (errors or final_errors):
        resolution_status = "unsatisfiable"
    result["logicalReferences"] = logical_refs
    result["preservedReferences"] = sorted(preserved_refs)
    result["add"] = add
    result["converged"] = converged
    result["resolution_status"] = resolution_status
    result["search"] = search_stats
    result["runtime_cycles"] = runtime_cycles
    result["remove"] = sorted(set(remove))
    result["selected"] = [
        {"name": e.name, "version": e.version, "channel": e.channel,
         "path": e.path, "explicit": bool(getattr(e, "explicit", False))}
        for e in sorted(selected.values(), key=lambda x: (x.name, x.path))
    ]
    result["skipped"].sort(key=lambda x: x["path"])
    outcome = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        tmp = args.out + ".tmp.%d" % os.getpid()
        Path(tmp).write_text(outcome, encoding="utf-8")
        os.replace(tmp, args.out)
    for err in errors:
        print(err, file=sys.stderr)
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Consulta de cierre del store para el hook del perfil (PERF-001).
#
# Un store path de Nix es inmutable: el cierre (`nix-store --query
# --requisites`) de un conjunto exacto de raíces no cambia mientras esas
# rutas existan con su misma identidad. Se cachea por conjunto exacto de
# raíces (no por generación) y se reutiliza la caché previa cuando la nueva
# mutación es una adición pura: cierre(nuevas) = cierre(previas) ∪
# cierre(añadidas). Para altas/retiradas mixtas, reemplazos, o cuando la
# caché falta/está corrupta/contiene rutas inexistentes se cae al cierre
# completo. Nunca se acepta una caché incompleta como reconciliación válida.
# ---------------------------------------------------------------------------

CLOSURE_CACHE_SCHEMA = 1
CLOSURE_CACHE_MAX_ENTRIES = 16
CLOSURE_QUERY_MAX_ARGS = 512
CLOSURE_QUERY_MAX_BYTES = 65536


def _snapshot_roots(path):
    roots = []
    seen = set()
    for _name, _ver, p, _explicit in read_snapshot(path):
        if not p or p in seen or is_s2(p):
            continue
        seen.add(p)
        roots.append(p)
    return roots


def _closure_store_key(store):
    return os.path.realpath(store) if store else ""


def _closure_catalog_fingerprint(path):
    if not path or not os.path.lexists(path):
        return "absent"
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    except OSError:
        # Inspección fallida: no se usa como huella de caché (TN-004).
        return None
    return h.hexdigest()


def _closure_cache_key(store, roots, catalog_fp):
    h = hashlib.sha256()
    h.update(("termux-nix-closure-cache-v%d\0" % CLOSURE_CACHE_SCHEMA).encode())
    h.update(_closure_store_key(store).encode("utf-8", "surrogateescape"))
    h.update(b"\0")
    h.update(catalog_fp.encode("utf-8", "surrogateescape"))
    for p in sorted(set(roots)):
        h.update(b"\0")
        h.update(p.encode("utf-8", "surrogateescape"))
    return h.hexdigest()


def _closure_roots_fingerprint(roots):
    rows = []
    for p in sorted(set(roots)):
        try:
            st = os.stat(p)
        except OSError:
            return None
        rows.append("%s\t%d\t%d\t%d" % (
            p, st.st_dev, st.st_ino, st.st_mtime_ns))
    return hashlib.sha256("\n".join(rows).encode(
        "utf-8", "surrogateescape")).hexdigest()


def _closure_cache_path(cache_dir, key):
    return os.path.join(cache_dir, "closure-%s.json" % key)


def _closure_cache_read(cache_dir, store, roots, catalog_fp):
    if not cache_dir:
        return None
    key = _closure_cache_key(store, roots, catalog_fp)
    file_path = _closure_cache_path(cache_dir, key)
    try:
        if not os.path.isfile(file_path):
            return None
        if os.path.getsize(file_path) > 64 * 1024 * 1024:
            return None
        with open(file_path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict):
            return None
        payload = doc.get("payload")
        checksum = doc.get("checksum")
        if not isinstance(payload, dict) or not isinstance(checksum, str):
            return None
        canonical = json.dumps(payload, sort_keys=True,
                                separators=(",", ":")).encode("utf-8")
        if hashlib.sha256(canonical).hexdigest() != checksum:
            return None
        if payload.get("schema") != CLOSURE_CACHE_SCHEMA:
            return None
        if payload.get("store") != _closure_store_key(store):
            return None
        if payload.get("roots_sha256") != key:
            return None
        if payload.get("catalog_sha256") != catalog_fp:
            return None
        fp = _closure_roots_fingerprint(roots)
        if fp is None or payload.get("roots_fingerprint") != fp:
            return None
        paths = payload.get("paths")
        if not isinstance(paths, list) or not all(
                isinstance(p, str) and p for p in paths):
            return None
        # Un path inmutable del store que ya no existe no puede reutilizarse:
        # se invalida y se recalcula el cierre completo.
        if not all(os.path.isdir(p) for p in paths):
            return None
        return paths
    except (OSError, ValueError, TypeError):
        return None


def _closure_cache_prune(cache_dir, keep):
    try:
        entries = []
        for name in os.listdir(cache_dir):
            if not (name.startswith("closure-") and name.endswith(".json")):
                continue
            full = os.path.join(cache_dir, name)
            try:
                entries.append((os.stat(full).st_mtime_ns, full))
            except OSError:
                continue
        entries.sort(reverse=True)
        for _mtime, full in entries[CLOSURE_CACHE_MAX_ENTRIES:]:
            if full != keep:
                try:
                    os.unlink(full)
                except OSError:
                    pass
    except OSError:
        pass


def _closure_cache_write(cache_dir, store, roots, paths, catalog_fp):
    if not cache_dir:
        return False
    key = _closure_cache_key(store, roots, catalog_fp)
    fp = _closure_roots_fingerprint(roots)
    if fp is None:
        return False
    payload = {
        "schema": CLOSURE_CACHE_SCHEMA,
        "store": _closure_store_key(store),
        "roots_sha256": key,
        "roots_fingerprint": fp,
        "catalog_sha256": catalog_fp,
        "paths": list(paths),
    }
    canonical = json.dumps(payload, sort_keys=True,
                            separators=(",", ":")).encode("utf-8")
    doc = {"payload": payload,
           "checksum": hashlib.sha256(canonical).hexdigest()}
    tmp = None
    try:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = os.path.join(cache_dir, ".closure-%s.tmp.%d" % (key, os.getpid()))
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, sort_keys=True, separators=(",", ":"))
            fh.write("\n")
        os.replace(tmp, _closure_cache_path(cache_dir, key))
        _closure_cache_prune(cache_dir, _closure_cache_path(cache_dir, key))
        return True
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def _closure_query_chunks(paths):
    chunk = []
    size = 0
    for p in paths:
        plen = len(p.encode("utf-8", "surrogateescape")) + 1
        if chunk and (len(chunk) >= CLOSURE_QUERY_MAX_ARGS
                       or size + plen > CLOSURE_QUERY_MAX_BYTES):
            yield chunk
            chunk = []
            size = 0
        chunk.append(p)
        size += plen
    if chunk:
        yield chunk


def _closure_query_store(nix_store, paths, conf_dir, state_dir, store_dir):
    env = os.environ.copy()
    if conf_dir:
        env["NIX_CONF_DIR"] = conf_dir
    if state_dir:
        env["NIX_STATE_DIR"] = state_dir
    if store_dir:
        env["NIX_STORE_DIR"] = store_dir
    out = []
    seen = set()
    invocations = 0
    for chunk in _closure_query_chunks(paths):
        invocations += 1
        try:
            proc = subprocess.run(
                [nix_store, "--query", "--requisites", *chunk],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                check=False)
        except OSError:
            return None, invocations
        if proc.returncode != 0:
            return None, invocations
        for line in proc.stdout.decode(
                "utf-8", "surrogateescape").splitlines():
            p = line.strip()
            if p and p not in seen:
                seen.add(p)
                out.append(p)
    return out, invocations


def closure_query(args):
    started = time.monotonic()
    cur_roots = _snapshot_roots(args.cur_snapshot)
    prev_roots = (_snapshot_roots(args.prev_snapshot)
                   if args.prev_snapshot else [])
    store = args.store or ""
    cache_dir = args.cache_dir or ""
    catalog_fp = _closure_catalog_fingerprint(args.catalog)
    stats = {
        "schema": 1,
        "ok": False,
        "mode": "empty",
        "roots_total": len(cur_roots),
        "roots_submitted": 0,
        "query_invocations": 0,
        "cache_hit": False,
        "paths_total": 0,
    }
    paths = None

    def finish(out_paths, mode, submitted, invocations, cache_hit):
        stats.update({
            "ok": True,
            "mode": mode,
            "roots_submitted": submitted,
            "query_invocations": invocations,
            "cache_hit": cache_hit,
            "paths_total": len(out_paths),
            "duration_s": round(time.monotonic() - started, 6),
        })
        tmp = args.out + ".tmp.%d" % os.getpid()
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                for p in out_paths:
                    fh.write(p + "\n")
            os.replace(tmp, args.out)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            stats["ok"] = False
            print(f"termux-nix-closure.py: no se pudo escribir {args.out}: {exc}",
                  file=sys.stderr)
            return 1
        if args.stats_file:
            tmp = args.stats_file + ".tmp.%d" % os.getpid()
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(stats, fh, sort_keys=True)
                    fh.write("\n")
                os.replace(tmp, args.stats_file)
            except OSError:
                pass
        return 0

    if not cur_roots:
        return finish([], "empty", 0, 0, False)

    # catalog_fp None = falló la inspección del catálogo: no se lee ni
    # escribe caché en esta ejecución, se consulta el cierre completo.
    cached_cur = (_closure_cache_read(cache_dir, store, cur_roots, catalog_fp)
                   if catalog_fp is not None else None)
    if cached_cur is not None:
        return finish(cached_cur, "cache", 0, 0, True)

    prev_set = set(prev_roots)
    cur_set = set(cur_roots)
    if prev_roots and prev_set < cur_set and catalog_fp is not None:
        cached_prev = _closure_cache_read(cache_dir, store, prev_roots, catalog_fp)
        if cached_prev is not None:
            added = [p for p in cur_roots if p not in prev_set]
            added_paths, invocations = _closure_query_store(
                args.nix_store, added, args.conf_dir, args.nix_state_dir,
                args.store)
            if added_paths is not None:
                merged = []
                seen = set()
                for p in cached_prev + added_paths:
                    if p not in seen:
                        seen.add(p)
                        merged.append(p)
                _closure_cache_write(cache_dir, store, cur_roots, merged, catalog_fp)
                return finish(merged, "incremental-add", len(added),
                              invocations, True)

    queried, invocations = _closure_query_store(
        args.nix_store, cur_roots, args.conf_dir, args.nix_state_dir, store)
    if queried is None:
        stats["mode"] = "failed"
        stats["query_invocations"] = invocations
        stats["duration_s"] = round(time.monotonic() - started, 6)
        if args.stats_file:
            try:
                with open(args.stats_file, "w", encoding="utf-8") as fh:
                    json.dump(stats, fh, sort_keys=True)
                    fh.write("\n")
            except OSError:
                pass
        return 1
    if catalog_fp is not None:
        _closure_cache_write(cache_dir, store, cur_roots, queried, catalog_fp)
    return finish(queried, "full", len(cur_roots), invocations, False)



def fixed_paths(fixed):
    return {e.path for e in fixed.values()}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="termux-nix-closure.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("verify")
    pv.add_argument("--prefix", required=True)
    pv.add_argument("--store", required=True)
    pv.add_argument("--catalog", default="")
    pv.add_argument("--prev", required=True)
    pv.add_argument("--candidates-file", required=True)
    ps = sub.add_parser("snapshot")
    ps.add_argument("--manifest", required=True)
    ps.add_argument("--out", required=True)
    ps.add_argument("--flags", action="store_true",
                    help="añade columna explicit (1 si la entrada tiene origen flake)")
    pp = sub.add_parser("plan")
    pp.add_argument("--prefix", required=True)
    pp.add_argument("--store", required=True)
    pp.add_argument("--catalog", default="")
    pp.add_argument("--base", default="")
    pp.add_argument("--requested-file", required=True)
    pp.add_argument("--closure-file", required=True)
    pp.add_argument("--out", default="")
    pp.add_argument("--max-rounds", type=int, default=0,
                    help="límite acotado de iteraciones greedy (0=automático)")
    pp.add_argument("--max-search-states", type=int, default=20000,
                    help="presupuesto determinista de estados para la "
                         "búsqueda acotada de respaldo (default 20000)")
    pc = sub.add_parser("closure")
    pc.add_argument("--prev-snapshot", default="")
    pc.add_argument("--cur-snapshot", required=True)
    pc.add_argument("--out", required=True)
    pc.add_argument("--cache-dir", default="")
    pc.add_argument("--nix-store", required=True)
    pc.add_argument("--store", default="")
    pc.add_argument("--conf-dir", default="")
    pc.add_argument("--catalog", default="")
    pc.add_argument("--nix-state-dir", default="")
    pc.add_argument("--stats-file", default="")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "verify":
            return verify(args)
        if args.cmd == "snapshot":
            return snapshot_manifest(args)
        if args.cmd == "plan":
            return plan_closure(args)
        if args.cmd == "closure":
            return closure_query(args)
        return 2
    except ClosureError as exc:
        print(f"termux-nix-closure.py: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"termux-nix-closure.py: error de sistema de archivos: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
