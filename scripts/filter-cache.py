#!/usr/bin/env python3
"""Filtra de una caché por fuente los paths ya publicados en ``termux-main``.

El cierre de un paquete de una fuente (root/glibc/tur/x11) incluye
dependencias de ``termux-main`` que ya tienen narinfo firmado y NAR
publicado en la caché de main (``cache/<arch>`` y assets ``nar-<arch>-*``).
Re-subirlas a los shards de la fuente duplica almacenamiento y ancho de
banda sin aportar nada: el cliente ya tiene la caché de main como
substituter acumulativo.

Este script copia una caché (narinfos + NAR locales con URL relativa) a un
directorio limpio excluyendo los hashes presentes en el inventario firmado
de main. Los outputs de paquetes propios de la fuente (los del checkpoint)
se conservan siempre, aunque aparecieran en el inventario de main.

Fail-closed:
  * el inventario de main debe tener estructura válida (claves nix32,
    ``storePath`` coherente con la clave);
  * cada narinfo conservado debe tener ``StorePath`` coherente con su hash;
  * si la URL es relativa y el NAR existe en el origen, se copia.

Uso:
    filter-cache.py --cache-dir ORIGEN --out-dir DESTINO \
        --inventory INVENTARIO_MAIN.json [--inventory INVENTARIO_CROSS.json ...] \
        [--keep-checkpoint CKPT.tsv] [--summary-out FILE]

``--inventory`` es repetible (M21): combina el inventario firmado de main con
los de las fuentes cruzadas permitidas; los hashes de todos ellos se excluyen
de la caché propia de la fuente.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

NIX32 = set("0123456789abcdfghijklmnpqrsvwxyz")


def die(msg: str) -> None:
    print(f"filter-cache: {msg}", file=sys.stderr)
    raise SystemExit(1)


def load_upstream_hashes(inventory: Path) -> set[str]:
    try:
        doc = json.loads(Path(inventory).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"inventario ilegible {inventory}: {exc}")
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        die("inventario sin 'paths'")
    hashes: set[str] = set()
    for key, entry in paths.items():
        if not isinstance(key, str) or len(key) != 32 \
                or not set(key) <= NIX32:
            die(f"clave de inventario inválida: {key!r}")
        if not isinstance(entry, dict):
            die(f"{key}: entrada inválida")
        sp = entry.get("storePath")
        if not isinstance(sp, str) or not sp.startswith("/"):
            die(f"{key}: storePath inválido")
        base = sp.rsplit("/", 1)[-1]
        if base.split("-", 1)[0] != key:
            die(f"{key}: storePath incoherente: {sp}")
        hashes.add(key)
    return hashes


def load_source_names(plan: Path) -> set[str]:
    try:
        doc = json.loads(Path(plan).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"plan ilegible {plan}: {exc}")
    closure = doc.get("closure")
    if not isinstance(closure, list) or not closure:
        die("plan sin closure")
    names: set[str] = set()
    for entry in closure:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) \
                or not entry["name"]:
            die(f"plan con entrada de closure inválida: {entry!r}")
        names.add(entry["name"])
    return names


def load_keep_hashes(checkpoint: Path | None,
                     source_names: set[str] | None = None) -> set[str]:
    """Outputs de paquetes propios de la fuente que nunca se excluyen.

    ``catalog-done`` también contiene filas de dependencias del cierre (de
    main o de otras fuentes). Si se da ``--source-plan`` solo se conservan
    las filas cuyo nombre pertenece al cierre del catálogo de la fuente;
    las dependencias de main se filtran por su inventario.
    """
    if checkpoint is None or not Path(checkpoint).is_file():
        return set()
    keep: set[str] = set()
    for raw in Path(checkpoint).read_text(encoding="utf-8").splitlines():
        parts = raw.split("\t")
        if len(parts) < 2 or not parts[1]:
            continue
        if source_names is not None and parts[0] not in source_names:
            continue
        base = parts[1].rsplit("/", 1)[-1]
        h = base.split("-", 1)[0]
        if len(h) == 32 and set(h) <= NIX32:
            keep.add(h)
    return keep


def parse_fields(text: str) -> dict:
    fields: dict = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        fields[key.strip()] = val.strip()
    return fields


def store_path_of(text: str) -> str:
    return parse_fields(text).get("StorePath", "")


def nar_bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def filter_cache(cache_dir: Path, out_dir: Path, upstream: set[str],
                 keep: set[str]) -> dict:
    cache_dir = Path(cache_dir)
    out_dir = Path(out_dir)
    if not cache_dir.is_dir():
        die(f"no existe la cache de origen: {cache_dir}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    infos = sorted(cache_dir.glob("*.narinfo"))
    kept = excluded = 0
    excluded_nar_bytes = kept_nar_bytes = 0
    excluded_hashes: list[str] = []
    kept_hashes: list[str] = []
    for info_path in infos:
        h = info_path.stem
        text = info_path.read_text(encoding="utf-8", errors="replace")
        fields = parse_fields(text)
        sp = fields.get("StorePath", "")
        if not sp.startswith("/") or sp.rsplit("/", 1)[-1].split("-", 1)[0] != h:
            # Fail-closed: una entrada incoherente no se copia en silencio.
            die(f"{info_path.name}: StorePath incoherente o ausente")
        url = fields.get("URL", "")
        rel_nar = cache_dir / url if url and not (
            url.startswith("http://") or url.startswith("https://")) else None
        if h in upstream and h not in keep:
            excluded += 1
            excluded_hashes.append(h)
            if rel_nar is not None and rel_nar.is_file():
                excluded_nar_bytes += nar_bytes(rel_nar)
            continue
        kept += 1
        kept_hashes.append(h)
        shutil.copyfile(info_path, out_dir / info_path.name)
        if rel_nar is not None and rel_nar.is_file():
            target = out_dir / rel_nar.relative_to(cache_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(rel_nar, target)
            kept_nar_bytes += nar_bytes(rel_nar)
    return {
        "cache_dir": str(cache_dir),
        "out_dir": str(out_dir),
        "narinfos_in": len(infos),
        "narinfos_kept": kept,
        "narinfos_excluded": excluded,
        "nar_bytes_kept": kept_nar_bytes,
        "nar_bytes_excluded": excluded_nar_bytes,
        "excluded_hashes": excluded_hashes,
        "kept_hashes": kept_hashes,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache-dir", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--inventory", required=True, action="append", type=Path,
                    help="inventario firmado (repetible: main y fuentes cruzadas)")
    ap.add_argument("--keep-checkpoint", type=Path, default=None,
                    help="checkpoint de la fuente; sus outputs nunca se excluyen")
    ap.add_argument("--source-plan", type=Path, default=None,
                    help="plan.json de la fuente; limita el keep a su closure")
    ap.add_argument("--summary-out", type=Path, default=None)
    args = ap.parse_args(argv)
    upstream: set[str] = set()
    for inv in args.inventory:
        upstream |= load_upstream_hashes(inv)
    source_names = (load_source_names(args.source_plan)
                    if args.source_plan is not None else None)
    keep = load_keep_hashes(args.keep_checkpoint, source_names)
    summary = filter_cache(args.cache_dir, args.out_dir, upstream, keep)
    summary["inventories"] = len(args.inventory)
    if args.summary_out:
        args.summary_out.parent.mkdir(parents=True, exist_ok=True)
        args.summary_out.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    print(json.dumps({k: summary[k] for k in (
        "narinfos_in", "narinfos_kept", "narinfos_excluded",
        "nar_bytes_kept", "nar_bytes_excluded")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
