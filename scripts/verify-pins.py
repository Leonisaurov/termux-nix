#!/usr/bin/env python3
"""Verifica manifiestos de pin y disponibilidad de los NAR referenciados.

Para cada snapshot pinneado vigente:
  - valida el esquema del pin;
  - exige el índice de narinfos archivado `narinfo-index-<arch>-<sid>.tar.gz`
    en `--narinfo-index-dir`;
  - comprueba que cada URL de NAR referenciada por esos narinfos existe como
    asset publicado en `--assets-file` (líneas `tag/name`).

Es una comprobación offline (sin red): el workflow descarga los índices de
narinfos y construye la lista de assets publicados antes de invocarlo.

Uso:
  verify-pins.py --pins-dir pins [--pin-file FILE]... \\
      --narinfo-index-dir DIR --assets-file FILE [--arch A] [--today DATE]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import remote_flake_lib as rfl  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pins-dir", action="append", type=Path, default=[])
    ap.add_argument("--pin-file", action="append", type=Path, default=[])
    ap.add_argument("--narinfo-index-dir", required=True, type=Path)
    ap.add_argument("--assets-file", required=True, type=Path)
    ap.add_argument("--arch", choices=rfl.SUPPORTED_ARCHES, default=None)
    ap.add_argument("--today", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    paths: list[Path] = []
    for d in args.pins_dir:
        if d.is_dir():
            paths.extend(sorted(d.glob("*.json")))
    paths.extend(sorted(args.pin_file or []))
    try:
        docs = rfl.load_pins(paths)
    except rfl.FlakeError as exc:
        print(f"verify-pins: FAIL pin inválido: {exc}", file=sys.stderr)
        return 1
    if not docs:
        print("verify-pins: SKIP sin pins")
        return 0
    assets = {ln.strip() for ln in args.assets_file.read_text().splitlines()
              if ln.strip()}
    report = rfl.check_pins_nars(
        docs, args.narinfo_index_dir, assets,
        arch_filter=args.arch, today=args.today)
    ok = True
    for item in report["expired"]:
        print(f"SKIP pin caducado: {item}")
    for item in report["checked"]:
        print(f"PASS pin {item['pin']}/{item['arch']}/"
              f"{item['snapshot'][:12]}: {item['nars']} NAR disponibles")
    for err in report["errors"]:
        print(f"FAIL {err}", file=sys.stderr)
        ok = False
    for item in report["missing"]:
        print(f"FAIL pin {item['pin']}/{item['arch']}/"
              f"{item['snapshot'][:12]}: {item['missing_count']} NAR "
              f"referenciados ausentes (p.ej. {item['missing'][:3]})",
              file=sys.stderr)
        ok = False
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
