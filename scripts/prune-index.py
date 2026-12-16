#!/usr/bin/env python3
"""Poda narinfos históricos con referencias colgantes en un índice de cache.

`cache-index.py` mantiene todos los narinfos publicados (incluidos los de
versiones antiguas). Si un narinfo histórico referencia otro path cuyo
narinfo falta (p.ej. porque un lote corrupto se retiró en B19), el índice
queda con referencias colgantes y `publish-cache.sh` aborta el despliegue.

Reglas:
  - un narinfo cuyo output está en el checkpoint vigente es protegido: si
    tiene referencias colgantes se considera error (hay que reconstruir el
    paquete/dependencia; nunca se poda evidencia de un paquete actual);
  - un narinfo histórico NO protegido con referencias colgantes se elimina
    del índice; la poda se propaga a los históricos que lo referenciaban.
Los NAR assets ya subidos no se borran (la API no lo permite sin
re-subir); simplemente dejan de estar referenciados por el índice.

Uso:
    prune-index.py --index-dir DIR --checkpoint FILE --arch ARCH
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def hash_of_store_path(path: str) -> str:
    return path.rsplit("/", 1)[-1].split("-", 1)[0]


def parse_info(path: Path) -> tuple[str, set[str]]:
    store_hash = ""
    refs: set[str] = set()
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("StorePath: "):
            store_hash = hash_of_store_path(line[len("StorePath: "):].strip())
        elif line.startswith("References: "):
            refs = {r.split("-", 1)[0]
                    for r in line[len("References: "):].split() if r}
    return store_hash, refs


def prune(index: Path, checkpoint: Path, arch: str) -> dict:
    protected: set[str] = set()
    if checkpoint.is_file():
        for line in checkpoint.read_text(errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2] == arch:
                protected.add(hash_of_store_path(parts[1]))
    infos: dict[str, set[str]] = {}
    files: dict[str, Path] = {}
    for info_path in sorted(index.glob("*.narinfo")):
        store_hash, refs = parse_info(info_path)
        key = store_hash or info_path.stem
        infos[key] = refs
        files[key] = info_path

    pruned: list[str] = []
    while True:
        present = set(infos)
        doomed = set()
        for key, refs in infos.items():
            if key in protected:
                continue
            missing = {r for r in refs if r and r != key and r not in present}
            if missing:
                doomed.add(key)
        if not doomed:
            break
        for key in doomed:
            files[key].unlink()
            del infos[key]
            pruned.append(key)

    present = set(infos)
    protected_dangling: list[str] = []
    for key, refs in infos.items():
        if key not in protected:
            continue
        missing = sorted(r for r in refs if r and r != key and r not in present)
        if missing:
            protected_dangling.append(f"{key} -> {', '.join(missing)}")
    return {
        "pruned": sorted(pruned),
        "pruned_count": len(pruned),
        "protected_dangling": protected_dangling,
        "remaining": len(infos),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index-dir", required=True, type=Path)
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    args = ap.parse_args()
    result = prune(args.index_dir, args.checkpoint, args.arch)
    if result["pruned_count"]:
        print(f"prune-index: {result['pruned_count']} narinfos históricos "
              "con referencias colgantes retirados del índice",
              file=sys.stderr)
        for h in result["pruned"][:20]:
            print(f"prune-index:   {h}", file=sys.stderr)
    if result["protected_dangling"]:
        print("ERROR: paquetes del checkpoint con referencias sin narinfo:",
              file=sys.stderr)
        for item in result["protected_dangling"][:20]:
            print(f"  {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
