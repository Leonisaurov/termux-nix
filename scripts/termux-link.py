#!/usr/bin/env python3
"""Prototipo de activación S1: enlaza un store path de Termux dentro de $PREFIX.

No ejecuta scripts de mantenimiento ni resuelve conffiles: solo materializa el
árbol del paquete con symlinks, detecta colisiones y escribe un journal para
poder revertir. La generación completa del sistema se construirá sobre esto.

Uso:
    termux-link.py link --prefix DIR --package STORE_PATH [--journal FILE]
    termux-link.py rollback --journal FILE
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def iter_entries(package: Path):
    for dirpath, dirnames, filenames in os.walk(package):
        # No seguir symlinks de directorio.
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            path = Path(dirpath) / name
            yield path


def link(prefix: Path, package: Path, journal: Path) -> int:
    package = package.resolve()
    if not package.is_dir():
        print(f"termux-link: {package} no es un directorio", file=sys.stderr)
        return 1
    records = []
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open("w") as jf:
        for source in sorted(iter_entries(package)):
            rel = source.relative_to(package)
            target = prefix / rel
            if target.is_symlink() and Path(os.readlink(target)) == source:
                continue
            if target.exists() or target.is_symlink():
                print(f"termux-link: colisión en {target}", file=sys.stderr)
                return 1
            target.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(source, target)
            record = {"path": str(target), "source": str(source)}
            records.append(record)
            jf.write(json.dumps(record) + "\n")
    print(f"termux-link: {len(records)} enlaces creados, journal {journal}")
    return 0


def rollback(journal: Path) -> int:
    removed = 0
    for line in journal.read_text().splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        target = Path(record["path"])
        if target.is_symlink() and Path(os.readlink(target)) == Path(record["source"]):
            target.unlink()
            removed += 1
    journal.unlink(missing_ok=True)
    print(f"termux-link: {removed} enlaces revertidos")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_link = sub.add_parser("link")
    p_link.add_argument("--prefix", required=True, type=Path)
    p_link.add_argument("--package", required=True, type=Path)
    p_link.add_argument("--journal", type=Path)
    p_roll = sub.add_parser("rollback")
    p_roll.add_argument("--journal", required=True, type=Path)
    args = ap.parse_args()

    if args.cmd == "link":
        journal = args.journal or (args.prefix / ".termux-link-journal")
        return link(args.prefix, args.package, journal)
    return rollback(args.journal)


if __name__ == "__main__":
    raise SystemExit(main())
