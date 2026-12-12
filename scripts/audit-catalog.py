#!/usr/bin/env python3
"""Auditoría del catálogo publicado: convertido / instalable / verificado.

Tres niveles, sin mezclarlos:
  - convertido:   entrada en el checkpoint (catalog-done-<arch>.tsv).
  - instalable:   hay narinfo con ese store path en el índice publicado
                  (narinfo-index-<arch>.tar.gz, el mismo árbol que sirve
                  Pages) y su URL de NAR está en el inventario de assets
                  si se pasa --assets (uno o varios ficheros, una línea
                  por nombre de asset).
  - verificado:   muestra determinista (cada N-ésimo instalable) con
                  HEAD 200 al narinfo y al NAR en las URLs publicadas, si
                  se pasa --base-url. Los paquetes propios
                  (nix/libblake3/termux-nix) se verifican siempre.

Uso:
  audit-catalog.py --checkpoint catalog-done-x86_64.tsv \
      --index-tar narinfo-index-x86_64.tar.gz --arch x86_64 \
      [--assets nar-assets.txt] [--base-url https://.../cache/x86_64] \
      [--sample-every 37] [--out audit.json]
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

OWN = {"nix", "libblake3", "termux-nix"}


def parse_narinfo(text: str) -> dict:
    info: dict = {}
    for line in text.splitlines():
        if ": " in line:
            key, value = line.split(": ", 1)
            info[key] = value
    return info


def head_ok(url: str) -> bool:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--index-tar", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--assets", type=Path, action="append", default=[])
    ap.add_argument("--base-url")
    ap.add_argument("--sample-every", type=int, default=37)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    converted: dict[str, str] = {}
    for line in args.checkpoint.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[2] == args.arch:
            converted[parts[0]] = parts[1]

    # Índice publicado: store path -> (narinfo hash, URL del NAR).
    by_path: dict[str, dict] = {}
    own_paths: dict[str, str] = {}
    with tarfile.open(args.index_tar, "r:gz") as tf:
        for member in tf.getmembers():
            if member.name.endswith("own-catalog.tsv"):
                raw = tf.extractfile(member)
                if raw is not None:
                    for line in raw.read().decode().splitlines():
                        parts = line.split("\t")
                        if len(parts) == 3:
                            own_paths[parts[0]] = parts[2]
                continue
            if not member.name.endswith(".narinfo"):
                continue
            raw = tf.extractfile(member)
            if raw is None:
                continue
            info = parse_narinfo(io.TextIOWrapper(
                io.BytesIO(raw.read()), encoding="utf-8").read())
            store_path = info.get("StorePath", "")
            if store_path:
                by_path[store_path] = info

    assets: set[str] | None = None
    if args.assets:
        assets = set()
        for f in args.assets:
            assets.update(x.strip() for x in f.read_text().splitlines() if x.strip())

    installable: list[str] = []
    missing_narinfo: list[str] = []
    missing_asset: list[str] = []
    for name in sorted(converted):
        path = converted[name]
        info = by_path.get(path)
        if info is None:
            missing_narinfo.append(name)
            continue
        if assets is not None:
            url = info.get("URL", "")
            asset_name = url.rsplit("/", 1)[-1] if url else ""
            if asset_name not in assets:
                missing_asset.append(name)
                continue
        installable.append(name)

    # Extra en el índice sin checkpoint (paquetes propios u otros): se
    # listan aparte, no se cuentan como convertidos.
    converted_paths = set(converted.values())
    index_only = sorted(
        p.rsplit("/", 1)[-1] for p in by_path if p not in converted_paths)

    verified: list[str] = []
    failed_head: list[str] = []
    if args.base_url:
        base = args.base_url.rstrip("/")
        sample = [n for i, n in enumerate(installable)
                  if i % max(1, args.sample_every) == 0 or n in OWN]
        for name in sample:
            info = by_path[converted[name]]
            hash_part = converted[name].rsplit("/", 1)[-1].split("-", 1)[0]
            narinfo_url = f"{base}/{hash_part}.narinfo"
            nar_url = info.get("URL", "")
            if head_ok(narinfo_url) and nar_url and head_ok(nar_url):
                verified.append(name)
            else:
                failed_head.append(name)

    own_installable = sorted(
        n for n, p in own_paths.items() if p in by_path)

    report = {
        "arch": args.arch,
        "converted": len(converted),
        "own_in_index": sorted(own_paths),
        "own_installable": own_installable,
        "installable": len(installable),
        "missing_narinfo": missing_narinfo,
        "missing_asset": missing_asset if assets is not None else None,
        "index_only_paths": index_only,
        "verified_sample": len(verified),
        "verified_failed": failed_head,
        "own_in_catalog": sorted(OWN & set(converted)),
    }
    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if args.out:
        args.out.write_text(text + "\n")
    return 1 if (missing_narinfo or missing_asset or failed_head) else 0


if __name__ == "__main__":
    raise SystemExit(main())
