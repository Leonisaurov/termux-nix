#!/usr/bin/env python3
"""Elige un store path cuyo cierre esté completo en un índice de narinfos.

Durante la publicación incremental el índice puede tener referencias a paths
de tars aún no procesados; realizar ese path fallaría por la referencia, no
por la cache. Este script recorre las referencias declaradas en los narinfos y
devuelve el path con cierre completo de menor tamaño (prefiriendo el nombre
indicado), o NONE si todavía no hay ninguno.

Uso: pick-verifiable-path.py DIR_ÍNDICE [NOMBRE_PREFERIDO]
"""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    index = Path(sys.argv[1])
    prefer = sys.argv[2] if len(sys.argv) > 2 else ""
    infos: dict[str, tuple[str, list[str], int]] = {}
    for p in index.glob("*.narinfo"):
        path = None
        refs: list[str] = []
        size = 0
        for line in p.read_text(errors="replace").splitlines():
            if line.startswith("StorePath: "):
                path = line.split(": ", 1)[1]
            elif line.startswith("References: "):
                refs = line.split(": ", 1)[1].split()
            elif line.startswith("NarSize: "):
                size = int(line.split(": ", 1)[1])
        if path:
            infos[path.rsplit("/", 1)[-1]] = (path, refs, size)

    def closure(name: str) -> set[str] | None:
        seen: set[str] = set()
        todo = [name]
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            if n not in infos:
                return None
            seen.add(n)
            todo.extend(infos[n][1])
        return seen

    candidates = []
    for name in infos:
        c = closure(name)
        if c is None:
            continue
        total = sum(infos[n][2] for n in c)
        candidates.append((0 if prefer and prefer in name else 1, total, infos[name][0]))
    if not candidates:
        print("NONE")
        return 0
    print(sorted(candidates)[0][2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
