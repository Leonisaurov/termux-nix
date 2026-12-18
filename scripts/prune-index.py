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
  - los narinfos de snapshots retenidos/pinneados (`--protected-narinfo-index`
    con sus `narinfo-index-<arch>-<sid>.tar.gz`) también se protegen, junto
    con el cierre de sus referencias: la limpieza solo elimina lo no
    alcanzable por checkpoint/snapshots/agregadores retenidos;
  - un narinfo histórico NO protegido con referencias colgantes se elimina
    del índice; la poda se propaga a los históricos que lo referenciaban.
Los NAR assets ya subidos no se borran (la API no lo permite sin
re-subir); simplemente dejan de estar referenciados por el índice.

Una raíz declarada en `--protected-narinfo-index` que no exista en el índice
actual es error (rc=2) salvo `--allow-absent-protected` explícito: perder un
snapshot retenido no puede quedar en un aviso silencioso.

Uso:
    prune-index.py --index-dir DIR --checkpoint FILE --arch ARCH \
        [--protected-narinfo-index TAR]... [--allow-absent-protected]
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


def hashes_from_narinfo_index(tar_path: Path) -> set[str]:
    """Store hashes de los .narinfo dentro de un tar narinfo-index."""
    import tarfile
    hashes: set[str] = set()
    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile() or not member.name.endswith(".narinfo"):
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            store_path = ""
            for line in fh.read().decode("utf-8", "replace").splitlines():
                if line.startswith("StorePath: "):
                    store_path = line[len("StorePath: "):].strip()
            key = (hash_of_store_path(store_path) if store_path
                   else Path(member.name).stem.split("-", 1)[0])
            if key:
                hashes.add(key)
    return hashes


def prune(index: Path, checkpoint: Path, arch: str,
          protected_indices: list[Path] | None = None,
          allow_absent_protected: bool = False) -> dict:
    roots: set[str] = set()
    protected_index_roots: set[str] = set()
    if checkpoint.is_file():
        for line in checkpoint.read_text(errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2] == arch:
                roots.add(hash_of_store_path(parts[1]))
    for tar_path in protected_indices or []:
        hashes = hashes_from_narinfo_index(Path(tar_path))
        protected_index_roots |= hashes
        roots |= hashes
    infos: dict[str, set[str]] = {}
    files: dict[str, Path] = {}
    for info_path in sorted(index.glob("*.narinfo")):
        store_hash, refs = parse_info(info_path)
        key = store_hash or info_path.stem
        infos[key] = refs
        files[key] = info_path

    absent_roots = sorted(r for r in roots if r not in infos)
    absent_protected_roots = sorted(
        r for r in protected_index_roots if r not in infos)
    # Fail-closed ANTES de cualquier unlink(): si falta una raíz protegida
    # (snapshot retenido roto) no se poda parcialmente el índice; el main
    # devuelve rc=2 y el índice queda intacto.
    if absent_protected_roots and not allow_absent_protected:
        return {
            "pruned": [],
            "pruned_count": 0,
            "protected_dangling": [],
            "protected_absent": absent_roots,
            "protected_index_absent": absent_protected_roots,
            "protected_count": 0,
            "remaining": len(infos),
            "blocked": True,
        }
    # Cierre de referencias de las raíces protegidas (checkpoint + snapshots
    # retenidos): todo lo alcanzable es intocable.
    protected: set[str] = set()
    stack = [r for r in roots if r in infos]
    while stack:
        key = stack.pop()
        if key in protected:
            continue
        protected.add(key)
        for ref in infos.get(key, set()):
            if ref and ref != key and ref not in protected and ref in infos:
                stack.append(ref)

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
        "protected_absent": absent_roots,
        "protected_index_absent": absent_protected_roots,
        "protected_count": len(protected),
        "remaining": len(infos),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index-dir", required=True, type=Path)
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--protected-narinfo-index", action="append", type=Path,
                    default=[])
    ap.add_argument("--allow-absent-protected", action="store_true")
    args = ap.parse_args()
    result = prune(args.index_dir, args.checkpoint, args.arch,
                   protected_indices=args.protected_narinfo_index,
                   allow_absent_protected=args.allow_absent_protected)
    if result["protected_index_absent"] and not args.allow_absent_protected:
        print(f"ERROR: {len(result['protected_index_absent'])} paths de "
              "snapshots retenidos/protegidos no están en el índice actual: "
              + ", ".join(result["protected_index_absent"][:10]),
              file=sys.stderr)
        return 2
    if result["protected_absent"]:
        print(f"prune-index: aviso: {len(result['protected_absent'])} paths "
              "protegidos no están en el índice actual", file=sys.stderr)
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
