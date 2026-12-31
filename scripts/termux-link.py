#!/usr/bin/env python3
"""Prototipo de activación S1: enlaza un store path de Termux dentro de $PREFIX.

- Archivos normales: symlink al store.
- Conffiles (``nix-support/control/conffiles``): se copian al prefijo. Con
  ``--upgrade-from`` se hace merge de 3 vías con hashes, como dpkg:
  usuario sin modificar -> se instala el nuevo; usuario modificado -> se
  conserva y se escribe ``.dpkg-new`` si el paquete nuevo también cambió.
- Journal con rollback: no elimina ni pisa cambios del usuario.

Uso:
    termux-link.py link --prefix DIR --package STORE_PATH \
        [--upgrade-from OLD_STORE_PATH] [--journal FILE]
    termux-link.py rollback --journal FILE
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

TERMUX_PREFIX = "/data/data/com.termux/files/usr"
CONTROL_CONFFILES = Path("nix-support") / "control" / "conffiles"


class LinkError(Exception):
    """Journal inválido o fallo de inspección/escritura de la activación."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_entries(package: Path):
    def walk_error(exc):
        raise LinkError(f"no se pudo recorrer el paquete {package}: {exc}")

    for dirpath, dirnames, filenames in os.walk(
            package, onerror=walk_error):
        # No seguir symlinks de directorio.
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            yield Path(dirpath) / name


def read_conffiles(package: Path, termux_prefix: str) -> set[Path]:
    path = package / CONTROL_CONFFILES
    if not os.path.lexists(path):
        return set()
    try:
        text = path.read_text(errors="replace")
    except OSError as exc:
        raise LinkError(f"no se pudo leer {path}: {exc}") from exc
    result = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(termux_prefix + "/"):
            result.add(Path(line[len(termux_prefix) + 1:]))
        else:
            print(f"termux-link: conffile fuera del prefijo Termux, se ignora: {line}",
                  file=sys.stderr)
    return result


def handle_conffile(source: Path, target: Path, old_source: Path | None,
                    backup_dir: Path) -> dict | None:
    new_hash = sha256(source)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return {"kind": "conffile", "path": str(target),
                "source": str(source), "sha256": new_hash}

    user_hash = sha256(target)
    if old_source is not None and old_source.is_file():
        old_hash = sha256(old_source)
        if user_hash == old_hash and new_hash != old_hash:
            backup = backup_dir / target.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
            shutil.copy2(source, target)
            return {"kind": "conffile-replaced", "path": str(target),
                    "backup": str(backup), "sha256": new_hash}
        if new_hash == old_hash:
            return None

    # No hay merge seguro: conservar lo del usuario y dejar el nuevo aparte.
    if user_hash != new_hash:
        dist = target.with_name(target.name + ".dpkg-new")
        if not dist.exists():
            shutil.copy2(source, dist)
            return {"kind": "dpkg-new", "path": str(dist), "sha256": new_hash}
    return None


def link(prefix: Path, package: Path, journal: Path,
         termux_prefix: str = TERMUX_PREFIX,
         upgrade_from: Path | None = None) -> int:
    try:
        package = package.resolve()
        if not package.is_dir():
            print(f"termux-link: {package} no es un directorio", file=sys.stderr)
            return 1
        conffiles = read_conffiles(package, termux_prefix)
        backup_dir = journal.parent / (journal.name + ".backup")
        records = []
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("w") as jf:
            for source in sorted(iter_entries(package)):
                rel = source.relative_to(package)
                if rel.parts[:2] == ("nix-support", "control"):
                    continue
                target = prefix / rel
                if rel in conffiles:
                    old_source = upgrade_from / rel if upgrade_from else None
                    record = handle_conffile(source, target, old_source, backup_dir)
                    if record is not None:
                        records.append(record)
                        jf.write(json.dumps(record) + "\n")
                    continue
                if target.is_symlink() and Path(os.readlink(target)) == source:
                    continue
                if target.exists() or target.is_symlink():
                    print(f"termux-link: colisión en {target}", file=sys.stderr)
                    return 1
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(source, target)
                record = {"kind": "symlink", "path": str(target),
                          "source": str(source)}
                records.append(record)
                jf.write(json.dumps(record) + "\n")
        print(f"termux-link: {len(records)} entradas creadas, journal {journal}")
        return 0
    except (OSError, LinkError) as exc:
        print(f"termux-link: error durante link: {exc}", file=sys.stderr)
        return 1


def _read_journal(journal: Path) -> list[dict]:
    if not journal.is_file():
        if journal.is_symlink() or journal.exists():
            raise LinkError(f"journal no es un fichero legible: {journal}")
        raise LinkError(f"no existe el journal: {journal}")
    try:
        text = journal.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LinkError(f"no se pudo leer el journal {journal}: {exc}") from exc
    records = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LinkError(
                f"journal {journal}:{lineno} con JSON inválido: {exc}") from exc
        if not isinstance(record, dict):
            raise LinkError(
                f"journal {journal}:{lineno} no es un objeto JSON")
        target = record.get("path")
        if not isinstance(target, str) or not target:
            raise LinkError(
                f"journal {journal}:{lineno} sin 'path' válido")
        kind = record.get("kind")
        if kind not in ("symlink", "conffile", "dpkg-new",
                         "conffile-replaced"):
            raise LinkError(
                f"journal {journal}:{lineno} con kind inválido: {kind!r}")
        if kind in ("conffile", "dpkg-new", "conffile-replaced"):
            if not isinstance(record.get("sha256"), str):
                raise LinkError(
                    f"journal {journal}:{lineno} sin sha256")
        if kind in ("symlink", "conffile-replaced") \
                and not isinstance(record.get("source"), str) \
                and kind == "symlink":
            raise LinkError(
                f"journal {journal}:{lineno} sin source")
        if kind == "conffile-replaced" \
                and not isinstance(record.get("backup"), str):
            raise LinkError(
                f"journal {journal}:{lineno} sin backup")
        records.append(record)
    return records


def rollback(journal: Path) -> int:
    try:
        records = _read_journal(journal)
    except LinkError as exc:
        print(f"termux-link: {exc}", file=sys.stderr)
        return 1
    removed = 0
    preserved = 0
    try:
        for record in reversed(records):
            target = Path(record["path"])
            kind = record.get("kind")
            if kind in ("conffile", "dpkg-new"):
                if target.is_file() and sha256(target) == record.get("sha256"):
                    target.unlink()
                    removed += 1
                else:
                    print(f"termux-link: conffile modificado, se conserva: {target}")
                    preserved += 1
            elif kind == "conffile-replaced":
                if target.is_file() and sha256(target) == record.get("sha256"):
                    shutil.copy2(record["backup"], target)
                    removed += 1
                else:
                    print(f"termux-link: conffile modificado, se conserva: {target}")
                    preserved += 1
            elif target.is_symlink() \
                    and Path(os.readlink(target)) == Path(record["source"]):
                target.unlink()
                removed += 1
    except OSError as exc:
        print(f"termux-link: error durante rollback; se conserva el journal "
              f"{journal}: {exc}", file=sys.stderr)
        return 1
    try:
        journal.unlink(missing_ok=True)
    except OSError as exc:
        print(f"termux-link: no se pudo retirar el journal {journal}: {exc}",
              file=sys.stderr)
        return 1
    print(f"termux-link: {removed} entradas revertidas, {preserved} conffiles conservados")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_link = sub.add_parser("link")
    p_link.add_argument("--prefix", required=True, type=Path)
    p_link.add_argument("--package", required=True, type=Path)
    p_link.add_argument("--upgrade-from", type=Path)
    p_link.add_argument("--journal", type=Path)
    p_link.add_argument("--termux-prefix", default=TERMUX_PREFIX)
    p_roll = sub.add_parser("rollback")
    p_roll.add_argument("--journal", required=True, type=Path)
    args = ap.parse_args()

    try:
        if args.cmd == "link":
            journal = args.journal or (args.prefix / ".termux-link-journal")
            return link(args.prefix, args.package, journal,
                        args.termux_prefix, args.upgrade_from)
        return rollback(args.journal)
    except (OSError, LinkError) as exc:
        print(f"termux-link: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
