#!/usr/bin/env python3
"""Deriva un índice Packages fixture con paquetes seleccionados versionados.

Uso interno del benchmark (catalog-bench.yml): copia un índice APT real y
añade ``--suffix`` a la ``Version:`` de los paquetes indicados, conservando
``Filename``, ``SHA256`` y el resto de metadatos. Así el lote de benchmark es
determinista y no publicado (mismos .deb reales y mismas dependencias
publicadas), sin depender de una carrera con la publicación estable.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--suffix", default=".bench1")
    ap.add_argument("packages", nargs="+")
    args = ap.parse_args(argv)
    wanted = set(args.packages)
    blocks = []
    found: set[str] = set()
    for block in args.index.read_text(errors="replace").split("\n\n"):
        lines = block.splitlines()
        name = ""
        version = ""
        for line in lines:
            if line.startswith("Package: "):
                name = line.split(": ", 1)[1].strip()
            elif line.startswith("Version: "):
                version = line.split(": ", 1)[1].strip()
        if name in wanted:
            found.add(name)
            for i, line in enumerate(lines):
                if line.startswith("Version: "):
                    lines[i] = f"Version: {version}{args.suffix}"
                    break
            block = "\n".join(lines)
        blocks.append(block)
    missing = sorted(wanted - found)
    if missing:
        print(f"bench-prepare-index: paquetes ausentes: {missing}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    print(f"fixture versionado ({len(found)}): {', '.join(sorted(found))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
