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
import json
import os
import re
import sys
from pathlib import Path

DEP = re.compile(
    r"([a-z0-9][a-z0-9+._-]*)(?::[a-z0-9-]+)?\s*"
    r"(?:\((<<|<=|=|>=|>>|<>|<|>)\s*([^)]+)\))?"
)


def read_meta(path):
    """Devuelve (pkg, version, url, sha256, arch) de termux-meta."""
    name = ""
    ver = ""
    url = ""
    sha = ""
    arch = ""
    f = Path(path) / "nix-support" / "termux-meta"
    if f.is_file():
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            lines = []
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
    if f.is_file():
        try:
            text = f.read_text(errors="replace")
        except OSError:
            text = ""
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
            e.provides[n] = v
    e.depends = field(path, "depends") + field(path, "pre-depends")
    e.conflicts = field(path, "conflicts") + field(path, "breaks")
    return e


def load_catalog(path):
    catalog = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text(errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                catalog[parts[0]] = parts[1]
    return catalog


def load_prev(path):
    prev_by_path = {}
    lines = []
    if path and Path(path).is_file():
        text = Path(path).read_text(errors="replace")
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
    for cur, dirs, files in os.walk(root, followlinks=False):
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
        lines = Path(args.candidates_file).read_text(
            errors="replace").splitlines()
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
            elif depname in e.provides:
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
    """Escribe nombre<TAB>versión<TAB>path de un manifest.json de perfil."""
    try:
        data = json.loads(Path(args.manifest).read_text(errors="replace"))
    except Exception:
        data = {}
    out_lines = []
    els = data.get("elements", {}) if isinstance(data, dict) else {}
    for el in els.values():
        if not isinstance(el, dict) or not el.get("active", True):
            continue
        for p in el.get("storePaths", []) or []:
            if not p or not Path(p).is_dir():
                continue
            name, ver, _url, _sha, _arch = meta(p)
            out_lines.append(f"{name}\t{ver}\t{p}")
    Path(args.out).write_text(
        ("\n".join(out_lines) + ("\n" if out_lines else "")))
    return 0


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
    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return verify(args)
    if args.cmd == "snapshot":
        return snapshot_manifest(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
