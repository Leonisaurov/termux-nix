#!/usr/bin/env python3
"""Inventario compacto y verificable de la binary cache (M21/perf).

Convierte el índice de narinfos ya publicado (``narinfo-index-<arch>``) en un
único JSON pequeño, determinista y firmable con la clave de metadatos:

  {
    "schema": 1,
    "arch": "x86_64",
    "storeDir": "/data/data/com.termux/files/usr/nix/store",
    "index_sha256": "<sha256 de los narinfos ordenados, igual que manifest.json>",
    "count": N,
    "paths": {
      "<hashPart>": {
        "storePath": "/.../store/<hashPart>-<name>",
        "url": "...", "compression": "...",
        "fileHash": "...", "fileSize": 0,
        "narHash": "...", "narSize": 0,
        "references": ["<hashPart>-<name>", ...],
        "deriver": "...", "sigs": [...], "ca": "..."
      }
    }
  }

Subcomandos:
  build          construye el inventario desde un directorio de ``*.narinfo``
  verify         valida estructura, ``index_sha256`` y (si se indica) firma
                 Ed25519 con ``openssl``; opcionalmente contra manifest.json
  paths          imprime ``<hashPart><TAB><storePath>`` para cargar en memoria
  seed-cache     materializa narinfos de paths ya publicados en una cache local
                 temporal (para que ``nix copy --no-recursive`` valide
                 referencias sin recompilar/recompresar esos paths)
  cleanup-cache  elimina de la cache local los narinfos/NAR de paths que ya
                 estaban publicados (semilla y copias preexistentes), dejando
                 solo los paths nuevos del lote
  export-narinfos reconstruye los <hash>.narinfo de un inventario firmado
                 (para el índice acumulado de Pages sin recomprimir NAR)
  count          resume compresión/tamaño/entradas por compresión

No inventa narinfos: build solo transforma líneas de narinfos existentes y
verify falla cerrado si falta cualquier campo obligatorio o hay incoherencias.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = 1
DEFAULT_STORE_DIR = "/data/data/com.termux/files/usr/nix/store"
REQUIRED_FIELDS = ("StorePath", "URL", "FileHash", "FileSize", "NarHash",
                    "NarSize")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
NIX32_HASH = re.compile(r"^[0-9a-z]{32}$")


class InventoryError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_narinfo(text: str) -> dict:
    info: dict = {"references": [], "sigs": []}
    for raw in text.splitlines():
        if not raw.strip():
            continue
        key, sep, val = raw.partition(": ")
        if not sep:
            key, _, val = raw.partition(":")
            val = val.strip()
        key = key.strip()
        val = val.strip()
        if key == "References":
            info["references"] = [x for x in val.split() if x]
        elif key == "Sig":
            info["sigs"].append(val)
        elif key:
            info[key] = val
    return info


def index_sha256(index_dir: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(index_dir.glob("*.narinfo")):
        h.update(path.read_bytes())
    return h.hexdigest()


def _check_field_types(entry: dict, where: str) -> None:
    name_map = {
        "StorePath": "storePath", "URL": "url", "FileHash": "fileHash",
        "FileSize": "fileSize", "NarHash": "narHash", "NarSize": "narSize",
    }
    for field in REQUIRED_FIELDS:
        key = name_map[field]
        if key in ("fileSize", "narSize"):
            if not isinstance(entry.get(key), int) or entry[key] < 0:
                raise InventoryError(f"{where}: {key} inválido")
        elif not isinstance(entry.get(key), str) or not entry[key]:
            raise InventoryError(f"{where}: falta {key}")
    refs = entry.get("references")
    if not isinstance(refs, list) or not all(isinstance(x, str) and x for x in refs):
        raise InventoryError(f"{where}: references inválido")
    for key in ("fileHash", "narHash"):
        value = entry[key]
        if not (value.startswith("sha256:") or value.startswith("sha256-")):
            raise InventoryError(f"{where}: {key} no es sha256: {value!r}")
    if not entry["storePath"].startswith("/") or "/store/" not in entry["storePath"]:
        raise InventoryError(f"{where}: storePath inválido: {entry['storePath']!r}")


def build_inventory(index_dir: Path, arch: str, store_dir: str = DEFAULT_STORE_DIR,
                    generated: str = "") -> dict:
    index_dir = Path(index_dir)
    paths: dict[str, dict] = {}
    for info_path in sorted(index_dir.glob("*.narinfo")):
        hash_part = info_path.stem
        if not NIX32_HASH.match(hash_part):
            raise InventoryError(f"nombre de narinfo inválido: {info_path.name}")
        info = parse_narinfo(info_path.read_text(errors="replace"))
        store_path = info.get("StorePath", "")
        if not store_path or not store_path.startswith("/"):
            raise InventoryError(f"{info_path.name}: sin StorePath")
        basename = store_path.rsplit("/", 1)[-1]
        if basename.split("-", 1)[0] != hash_part:
            raise InventoryError(
                f"{info_path.name}: StorePath {store_path!r} no coincide con el hash")
        try:
            file_size = int(info.get("FileSize", ""))
            nar_size = int(info.get("NarSize", ""))
        except ValueError as exc:
            raise InventoryError(f"{info_path.name}: tamaño inválido") from exc
        entry = {
            "storePath": store_path,
            "url": info.get("URL", ""),
            "compression": info.get("Compression", "bzip2") or "bzip2",
            "fileHash": info.get("FileHash", ""),
            "fileSize": file_size,
            "narHash": info.get("NarHash", ""),
            "narSize": nar_size,
            "references": info.get("references", []),
            "deriver": info.get("Deriver", ""),
            "sigs": info.get("sigs", []),
        }
        if info.get("CA"):
            entry["ca"] = info["CA"]
        _check_field_types(entry, info_path.name)
        paths[hash_part] = entry
    if not paths:
        raise InventoryError(f"no hay narinfos en {index_dir}")
    doc = {
        "schema": SCHEMA,
        "arch": arch,
        "storeDir": store_dir,
        "index_sha256": index_sha256(index_dir),
        "count": len(paths),
        "paths": paths,
    }
    if generated:
        doc["generated"] = generated
    return doc


def write_json(path: Path, doc: dict) -> None:
    path = Path(path)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(doc, sort_keys=True, indent=1) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def verify_signature(file_path: Path, sig_path: Path, pubkey: Path) -> None:
    if not shutil.which("openssl"):
        raise InventoryError("falta openssl para verificar la firma")
    if not file_path.is_file() or not sig_path.is_file():
        raise InventoryError("falta inventario o firma")
    if not pubkey.is_file():
        raise InventoryError(f"falta clave pública: {pubkey}")
    res = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(file_path), "-sigfile", str(sig_path)],
        capture_output=True, text=True)
    if res.returncode != 0:
        raise InventoryError(
            f"firma inválida para {file_path.name}: "
            f"{(res.stderr or res.stdout).strip()[:300]}")


def validate_inventory(doc: dict, arch: str | None = None) -> dict:
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise InventoryError("inventario con schema inválido")
    if not isinstance(doc.get("arch"), str) or not doc["arch"]:
        raise InventoryError("inventario sin arch")
    if arch and doc["arch"] != arch:
        raise InventoryError(
            f"inventario de arch {doc['arch']!r}, esperado {arch!r}")
    if not isinstance(doc.get("index_sha256"), str) or not HEX64.match(
            doc["index_sha256"]):
        raise InventoryError("index_sha256 inválido")
    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise InventoryError("paths vacío o inválido")
    if doc.get("count") != len(paths):
        raise InventoryError(
            f"count={doc.get('count')} != paths={len(paths)}")
    for hash_part, entry in paths.items():
        if not NIX32_HASH.match(hash_part):
            raise InventoryError(f"clave de path inválida: {hash_part!r}")
        if not isinstance(entry, dict):
            raise InventoryError(f"{hash_part}: entrada inválida")
        _check_field_types(entry, hash_part)
        basename = entry["storePath"].rsplit("/", 1)[-1]
        if basename.split("-", 1)[0] != hash_part:
            raise InventoryError(f"{hash_part}: StorePath incoherente")
        if not isinstance(entry.get("url"), str) or not entry["url"]:
            raise InventoryError(f"{hash_part}: sin URL")
        if not isinstance(entry.get("references"), list):
            raise InventoryError(f"{hash_part}: references inválido")
        if not isinstance(entry.get("sigs", []), list):
            raise InventoryError(f"{hash_part}: sigs inválido")
    return doc


def load_inventory(path: Path, arch: str | None = None,
                    manifest: Path | None = None) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InventoryError(f"no se pudo leer inventario {path}: {exc}") from exc
    validate_inventory(doc, arch=arch)
    if manifest is not None:
        try:
            m = json.loads(Path(manifest).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise InventoryError(f"manifest ilegible: {exc}") from exc
        if not isinstance(m, dict) or m.get("arch") != doc["arch"]:
            raise InventoryError("manifest de otra arquitectura")
        if m.get("index_sha256") != doc["index_sha256"]:
            raise InventoryError(
                "index_sha256 del inventario no coincide con manifest.json")
    return doc


def narinfo_text(hash_part: str, entry: dict) -> str:
    lines = []
    order = ("StorePath", "URL", "Compression", "FileHash", "FileSize",
             "NarHash", "NarSize")
    mapping = {
        "StorePath": "storePath", "URL": "url", "Compression": "compression",
        "FileHash": "fileHash", "FileSize": "fileSize",
        "NarHash": "narHash", "NarSize": "narSize",
    }
    for key in order:
        val = entry.get(mapping[key])
        if val in (None, ""):
            continue
        lines.append(f"{key}: {val}")
    lines.append("References: " + " ".join(entry.get("references", [])))
    if entry.get("deriver"):
        lines.append("Deriver: " + entry["deriver"])
    for sig in entry.get("sigs", []):
        lines.append("Sig: " + sig)
    if entry.get("ca"):
        lines.append("CA: " + entry["ca"])
    return "\n".join(lines) + "\n"


def cmd_build(args: argparse.Namespace) -> int:
    doc = build_inventory(Path(args.index_dir), args.arch,
                          generated=args.generated or "")
    write_json(Path(args.out), doc)
    print(json.dumps({"arch": args.arch, "count": doc["count"],
                      "index_sha256": doc["index_sha256"],
                      "out": str(args.out)}, sort_keys=True))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    doc = load_inventory(Path(args.inventory), arch=args.arch,
                         manifest=Path(args.manifest) if args.manifest else None)
    if args.sig or args.pubkey:
        if not (args.sig and args.pubkey):
            raise InventoryError("--sig y --pubkey van juntos")
        verify_signature(Path(args.inventory), Path(args.sig), Path(args.pubkey))
    elif not args.unsigned:
        raise InventoryError(
            "inventario sin firma: pasa --sig y --pubkey (o --unsigned solo en desarrollo)")
    if args.index_dir:
        actual = index_sha256(Path(args.index_dir))
        if actual != doc["index_sha256"]:
            raise InventoryError(
                f"index_sha256 del directorio ({actual}) != inventario")
    print(json.dumps({"verified": True, "arch": doc["arch"],
                      "count": doc["count"],
                      "index_sha256": doc["index_sha256"]}, sort_keys=True))
    return 0


def cmd_paths(args: argparse.Namespace) -> int:
    doc = load_inventory(Path(args.inventory), arch=args.arch)
    for hash_part, entry in sorted(doc["paths"].items()):
        print(f"{hash_part}\t{entry['storePath']}")
    return 0


def cmd_seed_cache(args: argparse.Namespace) -> int:
    doc = load_inventory(Path(args.inventory), arch=args.arch)
    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    exclude: set[str] = set()
    if args.exclude_hashes:
        for line in Path(args.exclude_hashes).read_text().splitlines():
            if line.strip():
                exclude.add(line.split()[0])
    include: set[str] | None = None
    if args.include_hashes:
        include = set()
        for line in Path(args.include_hashes).read_text().splitlines():
            if line.strip():
                include.add(line.split()[0])
    seeded = 0
    skipped = 0
    for hash_part, entry in doc["paths"].items():
        if hash_part in exclude:
            skipped += 1
            continue
        if include is not None and hash_part not in include:
            continue
        dest = cache_dir / f"{hash_part}.narinfo"
        if dest.exists():
            skipped += 1
            continue
        tmp = cache_dir / f".{hash_part}.narinfo.seed.{os.getpid()}"
        tmp.write_text(narinfo_text(hash_part, entry), encoding="utf-8")
        os.replace(tmp, dest)
        seeded += 1
    print(json.dumps({"seeded": seeded, "skipped": skipped,
                      "excluded": len(exclude)}, sort_keys=True))
    return 0


def cmd_cleanup_cache(args: argparse.Namespace) -> int:
    """Quita de la cache local paths ya publicados en el inventario.

    Conserva los narinfos de ``keep_hashes`` (paths nuevos del lote) y los que
    no estén en el inventario remoto (p.ej. copias locales de desarrollo).
    Borra también el NAR referenciado por URL si quedara dentro de cache_dir.
    """
    doc = load_inventory(Path(args.inventory), arch=args.arch)
    cache_dir = Path(args.cache_dir)
    keep: set[str] = set()
    if args.keep_hashes:
        p = Path(args.keep_hashes)
        if p.is_file():
            for line in p.read_text().splitlines():
                if line.strip():
                    keep.add(line.split()[0])
    remote = set(doc["paths"])
    removed_infos = 0
    removed_nars = 0
    cache_root = cache_dir.resolve()
    for info_path in sorted(cache_dir.glob("*.narinfo")):
        hash_part = info_path.stem
        if hash_part not in remote or hash_part in keep:
            continue
        info = parse_narinfo(info_path.read_text(errors="replace"))
        url = info.get("URL", "")
        if url:
            candidate = (cache_dir / url).resolve()
            if candidate.is_relative_to(cache_root) and candidate.is_file():
                candidate.unlink()
                removed_nars += 1
        info_path.unlink()
        removed_infos += 1
    print(json.dumps({"removed_narinfos": removed_infos,
                      "removed_nars": removed_nars,
                      "kept": len(keep), "remote": len(remote)},
                     sort_keys=True))
    return 0


def cmd_export_narinfos(args: argparse.Namespace) -> int:
    """Reconstruye los ``<hash>.narinfo`` de un inventario firmado.

    Permite mezclar en un índice acumulado los paths publicados en runs
    anteriores (inventario) con los nuevos del lote sin tocar los NAR
    históricos ni recomprimir cierres.
    """
    doc = load_inventory(Path(args.inventory), arch=args.arch)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for hash_part, entry in doc["paths"].items():
        dest = out_dir / f"{hash_part}.narinfo"
        tmp = out_dir / f".{hash_part}.narinfo.tmp.{os.getpid()}"
        tmp.write_text(narinfo_text(hash_part, entry), encoding="utf-8")
        os.replace(tmp, dest)
        written += 1
    print(json.dumps({"exported": written, "out_dir": str(out_dir)},
                     sort_keys=True))
    return 0


def cmd_count(args: argparse.Namespace) -> int:
    doc = load_inventory(Path(args.inventory), arch=args.arch)
    by_comp: dict[str, dict] = {}
    for entry in doc["paths"].values():
        comp = entry.get("compression", "bzip2") or "bzip2"
        row = by_comp.setdefault(comp, {"paths": 0, "file_bytes": 0,
                                        "nar_bytes": 0})
        row["paths"] += 1
        row["file_bytes"] += entry.get("fileSize", 0)
        row["nar_bytes"] += entry.get("narSize", 0)
    print(json.dumps({"arch": doc["arch"], "count": doc["count"],
                      "index_sha256": doc["index_sha256"],
                      "by_compression": by_comp}, sort_keys=True, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("build")
    p.add_argument("--index-dir", required=True, type=Path)
    p.add_argument("--arch", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--generated", default="")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("verify")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--sig", type=Path)
    p.add_argument("--pubkey", type=Path)
    p.add_argument("--arch")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--index-dir", type=Path)
    p.add_argument("--unsigned", action="store_true",
                   help="solo valida estructura (desarrollo)")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("paths")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--arch")
    p.set_defaults(func=cmd_paths)

    p = sub.add_parser("seed-cache")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--arch")
    p.add_argument("--cache-dir", required=True, type=Path)
    p.add_argument("--exclude-hashes", type=Path)
    p.add_argument("--include-hashes", type=Path,
                   help="sembrar solo estas referencias directas (ahorra "
                        "miles de narinfos temporales)")
    p.set_defaults(func=cmd_seed_cache)

    p = sub.add_parser("cleanup-cache")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--arch")
    p.add_argument("--cache-dir", required=True, type=Path)
    p.add_argument("--keep-hashes", type=Path)
    p.set_defaults(func=cmd_cleanup_cache)

    p = sub.add_parser("export-narinfos")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--arch")
    p.add_argument("--out-dir", required=True, type=Path)
    p.set_defaults(func=cmd_export_narinfos)

    p = sub.add_parser("count")
    p.add_argument("--inventory", required=True, type=Path)
    p.add_argument("--arch")
    p.set_defaults(func=cmd_count)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except InventoryError as exc:
        print(f"cache-inventory: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
