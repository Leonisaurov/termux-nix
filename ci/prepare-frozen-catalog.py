#!/usr/bin/env python3
"""Deriva la entrada congelada y coherente de una generación publicada.

Un snapshot público antiguo puede tener un ``catalog.tsv`` firmado que no
coincida fila a fila con el ``catalog.json`` de su flake (filas de una
generación anterior que el flake no expone), y el índice APT vivo añade
paquetes nuevos que no forman parte de la generación publicada. Pasar
cualquiera de esas entradas a ``gen-flake.py --reuse-flake-tar`` hace que
``gen-flake`` omita paquetes y aborte (o, peor, reduzca el inventario).

Este helper produce las dos entradas coherentes que necesita la
reconstrucción congelada:

- ``--out-catalog``: ``catalog.tsv`` canónico derivado del ``catalog.json``
  real del flake base (mismas filas/outPaths que expone la generación);
- ``--out-packages``: ``packages.json`` vivo filtrado a los nombres apt de
  ese catálogo (conserva la metadata viva de los paquetes publicados y
  descarta altas nuevas no publicadas que no pertenecen a la generación).

No descarta ningún paquete expuesto por el flake base: si el flake base no
tiene una fila, esa fila no forma parte de la generación reutilizable. Falla
cerrado si el catálogo canónico queda vacío o si ``write-catalog`` falla.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARITY = ROOT / "scripts" / "termux-catalog-parity.py"


def die(msg: str) -> None:
    raise SystemExit(f"frozen-catalog: {msg}")


def safe_extract(tar_path: Path, out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            p = Path(member.name)
            if p.is_absolute() or ".." in p.parts:
                die(f"entrada insegura en {tar_path.name}: {member.name!r}")
        try:
            tf.extractall(out_dir, filter="data")
        except TypeError:
            tf.extractall(out_dir)


def catalog_names(path: Path) -> set[str]:
    names: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name = line.split("\t", 1)[0]
        if name:
            names.add(name)
    return names


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--base-flake-tar", type=Path)
    src.add_argument("--base-flake-dir", type=Path)
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--out-catalog", required=True, type=Path)
    ap.add_argument("--out-packages", required=True, type=Path)
    ap.add_argument("--work-dir", type=Path, default=None)
    args = ap.parse_args(argv)

    if not args.packages_json.is_file():
        die(f"falta packages.json: {args.packages_json}")
    try:
        packages = json.loads(args.packages_json.read_text(encoding="utf-8"))
    except Exception as exc:
        die(f"packages.json ilegible: {exc}")
    if not isinstance(packages, dict):
        die("packages.json no es un objeto")

    tmp_ctx = None
    if args.base_flake_dir is not None:
        flake_dir = args.base_flake_dir.resolve()
        if not (flake_dir / "catalog.json").is_file():
            die(f"falta catalog.json en {flake_dir}")
    else:
        if not args.base_flake_tar.is_file():
            die(f"falta flake base: {args.base_flake_tar}")
        if args.work_dir is not None:
            work = args.work_dir.resolve()
            if work.exists():
                shutil.rmtree(work)
            work.mkdir(parents=True)
        else:
            tmp_ctx = tempfile.TemporaryDirectory(prefix="frozen-catalog-")
            work = Path(tmp_ctx.name)
        flake_dir = work / "base-flake"
        safe_extract(args.base_flake_tar, flake_dir)

    args.out_catalog.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(PARITY), "write-catalog",
         "--flake-dir", str(flake_dir), "--out", str(args.out_catalog)],
        text=True, capture_output=True)
    if proc.returncode != 0:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
        die(f"write-catalog falló:\n{(proc.stdout + proc.stderr)[-2000:]}")
    names = catalog_names(args.out_catalog)
    if not names:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
        die("catalog.tsv canónico vacío")

    filtered = {k: v for k, v in packages.items() if k in names}
    missing_live = sorted(names - set(filtered))
    args.out_packages.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(filtered, sort_keys=True, separators=(",", ":")) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=str(args.out_packages.parent),
                                    prefix=".frozen-packages.", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, args.out_packages)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
        raise
    if tmp_ctx is not None:
        tmp_ctx.cleanup()

    print(json.dumps({
        "catalog_rows": len(names),
        "packages_live": len(packages),
        "packages_filtered": len(filtered),
        "missing_live": missing_live[:20],
        "missing_live_count": len(missing_live),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
