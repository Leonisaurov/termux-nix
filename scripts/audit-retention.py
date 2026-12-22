#!/usr/bin/env python3
"""Audita referencias retenidas: agregadores -> snapshots -> narinfos -> NAR.

Calcula el cierre de referencias de los snapshots retenidos/pinneados y de los
agregadores retenidos (latest o pins de agregador):

  - valida que cada pin/agregador vigente referencia snapshots presentes en
    `snapshots-<arch>.json` (fail-closed);
  - lee los índices archivados `narinfo-index-<arch>-<sid>.tar.gz` y calcula
    su cierre de referencias y las URLs de NAR necesarias;
  - con `--assets-file` (líneas `tag/name` de los assets publicados) reporta
    NAR requeridos ausentes, NAR compartidos por varios snapshots y huérfanos
    (no alcanzables por ningún snapshot/agregador retenido) que pueden podarse
    con `--orphans-out`.

No borra nada por sí solo: `--orphans-out` es el plan de poda que la limpieza
externa puede aplicar. Códigos: 0 OK, 1 referencias rotas/ausentes.

Uso:
  audit-retention.py --snapshots-index FILE... [--pins-dir DIR] \\
      [--pin-file FILE]... [--aggregator-file FILE]... \\
      --narinfo-index-dir DIR [--assets-file FILE] [--orphans-out FILE] \\
      [--allow-missing-indices] [--today YYYY-MM-DD] [--json] \
      [--json-out FILE]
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
    ap.add_argument("--snapshots-index", action="append", type=Path,
                    required=True)
    ap.add_argument("--pins-dir", action="append", type=Path, default=[])
    ap.add_argument("--pin-file", action="append", type=Path, default=[])
    ap.add_argument("--aggregator-file", action="append", type=Path,
                    default=[])
    ap.add_argument("--narinfo-index-dir", type=Path, default=None)
    ap.add_argument("--assets-file", type=Path, default=None)
    ap.add_argument("--orphans-out", type=Path, default=None)
    ap.add_argument("--allow-missing-indices", action="store_true")
    ap.add_argument("--today", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--json-out", type=Path, default=None,
                    help="escribe el informe JSON puro en FILE")
    args = ap.parse_args()

    snapshots_docs = []
    def early_fail_before_report(message: str) -> int:
        print(message, file=sys.stderr)
        if args.json_out is not None:
            args.json_out.write_text(
                json.dumps({"schema": 1, "ok": False, "errors": [message]},
                           indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        return 1

    for path in args.snapshots_index:
        try:
            snapshots_docs.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:
            return early_fail_before_report(
                f"audit-retention: FAIL snapshots index ilegible "
                f"{path}: {exc}")
    pin_paths: list[Path] = []
    for d in args.pins_dir:
        if d.is_dir():
            pin_paths.extend(sorted(d.glob("*.json")))
    pin_paths.extend(sorted(args.pin_file or []))
    try:
        pin_docs = rfl.load_pins(pin_paths)
        aggregator_docs = rfl.load_aggregator_docs(args.aggregator_file)
    except rfl.FlakeError as exc:
        return early_fail_before_report(
            f"audit-retention: FAIL pin/agregador inválido: {exc}")
    assets = None
    if args.assets_file is not None:
        assets = {ln.strip() for ln in
                  args.assets_file.read_text().splitlines() if ln.strip()}
    def early_fail(message: str) -> int:
        print(message, file=sys.stderr)
        if args.json_out is not None:
            args.json_out.write_text(
                json.dumps({"schema": 1, "ok": False, "errors": [message]},
                           indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        return 1

    if args.orphans_out is not None and args.assets_file is None:
        return early_fail(
            "audit-retention: FAIL --orphans-out requiere --assets-file")
    report = rfl.audit_retention(
        snapshots_docs, pin_docs, aggregator_docs,
        narinfo_index_dir=args.narinfo_index_dir, assets=assets,
        today=args.today, allow_missing_indices=args.allow_missing_indices)
    orphan_blocked = False
    if args.orphans_out is not None and not report.get("orphans_complete"):
        orphan_blocked = True

    def print_failures() -> None:
        for key, values in (
                ("errors", report["errors"]),
                ("missing_pin_snapshots", report["missing_pin_snapshots"]),
                ("missing_aggregator_snapshots",
                 report["missing_aggregator_snapshots"]),
                ("missing_aggregator_pins",
                 report["missing_aggregator_pins"]),
                ("missing_required_indices",
                 report["missing_required_indices"]),
                ("missing_assets", report["missing_assets"])):
            for item in values:
                print(f"FAIL {key}: {item}", file=sys.stderr)
        if not args.allow_missing_indices:
            for label in report["missing_indices"]:
                print(f"FAIL missing_indices: {label}", file=sys.stderr)

    if not report["ok"] or orphan_blocked:
        print_failures()
        if orphan_blocked:
            print("FAIL no se emite --orphans-out: faltan índices o hay "
                  "errores y el plan de huérfanos sería inseguro",
                  file=sys.stderr)
        for arch in rfl.SUPPORTED_ARCHES:
            sids = report["retained"].get(arch, [])
            print(f"INFO retenidos {arch}: {len(sids)} snapshots")
        if args.json_out is not None:
            args.json_out.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        return 1

    if args.orphans_out is not None:
        args.orphans_out.write_text(
            "".join(name + "\n" for name in report["orphan_assets"]),
            encoding="utf-8")
    for arch in rfl.SUPPORTED_ARCHES:
        sids = report["retained"].get(arch, [])
        pinned = report["pinned"].get(arch, {})
        print(f"PASS retenidos {arch}: {len(sids)} snapshots"
              f" ({len(pinned)} pinneados)")
    for agg in report["aggregators"]:
        print(f"PASS agregador {agg['id'][:12]} -> "
              f"x86_64={agg['snapshots']['x86_64'][:12]} "
              f"aarch64={agg['snapshots']['aarch64'][:12]}"
              + (" (pin)" if agg.get("pinned") else ""))
    if report["shared_assets"]:
        print(f"PASS NAR compartidos retenidos: "
              f"{len(report['shared_assets'])} (no se podan)")
    if args.assets_file is not None:
        print(f"PASS NAR alcanzables: {len(report['required_assets'])}; "
              f"huérfanos podables: {len(report['orphan_assets'])}")
    for label in report["missing_indices"]:
        print(f"SKIP índice de narinfos no descargado: {label}")
    if args.json_out is not None:
        args.json_out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
