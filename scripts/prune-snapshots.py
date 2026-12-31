#!/usr/bin/env python3
"""Actualiza el índice histórico de snapshots y poda respetando pins.

Mantiene la ventana de retención (20 entradas por arquitectura por defecto)
pero conserva además cualquier snapshot referenciado por un pin vigente
(`pins/<nombre>.json` del repo o asset `pin-*.json` del Release) o por un
agregador retenido (`--aggregator-file termux-multiarch-latest.json`, cuyos
inputs x86_64/aarch64 quedan protegidos). Un pin caducado (`expires` en el
pasado) deja de proteger. Fail-closed: si un pin o agregador vigente referencia
un snapshot ausente del índice (ya podado o erróneo) se aborta (rc=4) para no
ignorar en silencio una protección perdida.

Opcionalmente (`--verify-nars`) verifica que los NAR referenciados por el
índice de narinfos de cada snapshot pinneado conservado siguen existiendo como
assets publicados (`--assets-file`, líneas `tag/name`), con los tarballs
`narinfo-index-<arch>-<sid>.tar.gz` en `--narinfo-index-dir`.

Códigos de salida:
  0  snapshot nuevo añadido y índice escrito (o actualizado)
  2  índice existente ilegible/formato inválido (no se sobrescribe)
  3  el snapshot ya estaba en el índice (sin cambios; no se escribe)
  4  pin inválido o pin vigente que referencia un snapshot ausente
  5  NAR referenciados por un snapshot pinneado no están disponibles

Uso:
  prune-snapshots.py --index snapshots-x86_64.json --arch x86_64 \\
      --snapshot-json snapshot.json --sid SID --removed-out removed.txt \\
      [--retention 20] [--release-tag catalog-snapshots] \\
      [--pins-dir DIR] [--pin-file FILE]... \\
      [--verify-nars --narinfo-index-dir DIR --assets-file FILE] \\
      [--today YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import remote_flake_lib as rfl  # noqa: E402

NOTE = "NARs compartidos por store path; no se duplican por snapshot."


def snapshot_assets(arch: str, sid: str) -> dict:
    return {
        "snapshot.json": f"snapshot-{arch}-{sid}.json",
        "snapshot.json.sig": f"snapshot-{arch}-{sid}.json.sig",
        "catalog.tsv": f"catalog-{arch}-{sid}.tsv",
        "catalog.tsv.sig": f"catalog-{arch}-{sid}.tsv.sig",
        "termux-flake.tar.gz": f"flake-{arch}-{sid}.tar.gz",
        "termux-flake.tar.gz.sig": f"flake-{arch}-{sid}.tar.gz.sig",
        "manifest.json": f"manifest-{arch}-{sid}.json",
        "manifest.json.sig": f"manifest-{arch}-{sid}.json.sig",
        "nix-cache-info": f"nix-cache-info-{arch}-{sid}.txt",
        "narinfo-index.tar.gz": f"narinfo-index-{arch}-{sid}.tar.gz",
    }


def build_entry(arch: str, sid: str, snap: dict,
                release_tag: str = "catalog-snapshots") -> dict:
    entry = {
        "snapshot": sid,
        "arch": arch,
        "generated": snap.get("generated", ""),
        "components": snap.get("components", {}),
        "assets": snapshot_assets(arch, sid),
    }
    if release_tag and release_tag != "catalog-snapshots":
        entry["release"] = release_tag
    return entry


def collect_pin_paths(pins_dirs: list[Path], pin_files: list[Path]) -> list[Path]:
    paths: list[Path] = []
    for d in pins_dirs:
        if d and Path(d).is_dir():
            paths.extend(sorted(Path(d).glob("*.json")))
    paths.extend(sorted(pin_files or []))
    # Deduplicar por ruta resuelta conservando orden.
    seen = set()
    out = []
    for p in paths:
        rp = Path(p).resolve()
        if rp in seen:
            continue
        seen.add(rp)
        out.append(Path(p))
    return out


def load_assets_file(path: Path) -> set[str]:
    return {ln.strip() for ln in Path(path).read_text().splitlines()
            if ln.strip()}


def prune(index_path: Path, arch: str, retention: int, snap: dict, sid: str,
          pin_docs: list[tuple[Path, dict]], today: str | None = None,
          verify_nars: bool = False, narinfo_index_dir: Path | None = None,
          assets: set[str] | None = None,
          aggregator_docs: list[tuple[Path, dict]] | None = None,
          release_tag: str = "catalog-snapshots") -> tuple[int, dict, list[str]]:
    if retention < 0:
        raise ValueError(
            f"retención negativa no válida: {retention} (debe ser >= 0)")
    entries: list[dict] = []
    if index_path.is_file():
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"snapshots-{arch}.json ilegible: {exc}")
        if (not isinstance(data, dict)
                or not isinstance(data.get("snapshots", []), list)):
            raise ValueError(f"snapshots-{arch}.json con formato inválido")
        entries = data.get("snapshots", [])
        if any(not isinstance(e, dict) for e in entries):
            raise ValueError(
                f"snapshots-{arch}.json con entradas no objeto")

    existing_entry = next(
        (e for e in entries if isinstance(e, dict) and e.get("snapshot") == sid),
        None)
    if existing_entry is None:
        entries.append(build_entry(arch, sid, snap, release_tag=release_tag))
    # Protecciones: pins vigentes + inputs de agregadores retenidos (latest y
    # pins de agregador). Ninguno consume la ventana de retención.
    protected_by_sid: dict[str, list[str]] = {
        s: list(names) for s, names in
        rfl.active_pin_sids(pin_docs, arch, today=today).items()}
    aggregator_protected: list[str] = []
    for apath, adoc in (aggregator_docs or []):
        sids = rfl.aggregator_sids(adoc, str(apath))
        asid = sids[arch]
        aid = str(adoc.get("id") or apath)
        protected_by_sid.setdefault(asid, []).append(f"aggregator:{aid[:12]}")
        aggregator_protected.append(aid)
    # Validación fail-closed de referencias vigentes de esta arquitectura.
    present_sids = {e.get("snapshot") for e in entries if isinstance(e, dict)}
    missing_pins = {s: names for s, names in protected_by_sid.items()
                    if s not in present_sids}
    if missing_pins:
        detail = ", ".join(
            f"{sid_}({','.join(names)})" for sid_, names in
            sorted(missing_pins.items()))
        raise PermissionError(
            f"pin vigente referencia snapshot ausente de snapshots-{arch}.json "
            f"(o agregador retenido): {detail}")
    pins_by_sid = protected_by_sid

    # Verificación de NAR de snapshots pinneados vigentes. Se ejecuta tanto
    # para un snapshot nuevo (rc=0) como para un re-run de un snapshot ya
    # presente (rc=3): GEN-004 exigía no saltarse --verify-nars en el
    # early-return de idempotencia.
    if verify_nars:
        if narinfo_index_dir is None or assets is None:
            raise ValueError(
                "--verify-nars requiere --narinfo-index-dir y --assets-file")
        pinned_docs = [
            (p, d) for p, d in pin_docs
            if not rfl.pin_is_expired(d, today)
            and (d.get("snapshots") or {}).get(arch, {}).get("snapshot")
            in pins_by_sid
        ]
        # Solo los snapshots pinneados que siguen en este índice.
        pinned_docs = [
            (p, d) for p, d in pinned_docs
            if (d["snapshots"][arch]["snapshot"] in present_sids)
        ]
        report = rfl.check_pins_nars(
            pinned_docs, narinfo_index_dir, assets, arch_filter=arch,
            today=today)
        if report["errors"] or report["missing"]:
            raise FileNotFoundError(json.dumps(report, sort_keys=True))

    if existing_entry is not None:
        # Re-run del mismo snapshot: valida pins/agregadores (fail-closed) y
        # conserva el índice byte a byte.
        return 3, {}, []

    entries.sort(key=lambda e: (e.get("generated", ""), e.get("snapshot", "")))
    keep_pinned = [e for e in entries if e.get("snapshot") in pins_by_sid]
    keep_pinned_ids = {e.get("snapshot") for e in keep_pinned}
    # Ventana de retención sobre el resto (los pins no consumen la ventana).
    unpinned = [e for e in entries if e.get("snapshot") not in keep_pinned_ids]
    keep_unpinned = unpinned[-retention:] if retention > 0 else []
    removed = unpinned[:-retention] if retention > 0 else unpinned
    kept = sorted(keep_pinned + keep_unpinned,
                  key=lambda e: (e.get("generated", ""), e.get("snapshot", "")))
    pruned_lines = [
        f"{e.get('release') or 'catalog-snapshots'}\t{name}"
        for e in removed
        for name in (e.get("assets") or {}).values()
    ]
    pruned_assets = [line.split("\t", 1)[1] for line in pruned_lines]

    out = {
        "schema": 1,
        "arch": arch,
        "retention": retention,
        "note": NOTE,
        "pins": sorted({name for names in pins_by_sid.values()
                        for name in names if not name.startswith(
                            "aggregator:")}),
        "aggregators": sorted(aggregator_protected),
        "snapshots": kept,
    }
    index_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
    summary = {
        "kept": [e.get("snapshot") for e in kept],
        "pinned": sorted(pins_by_sid),
        "aggregators": sorted(aggregator_protected),
        "removed": [e.get("snapshot") for e in removed],
        "removed_assets": pruned_assets,
    }
    return 0, summary, pruned_lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=rfl.SUPPORTED_ARCHES)
    ap.add_argument("--retention", type=int, default=20)
    ap.add_argument("--snapshot-json", required=True, type=Path)
    ap.add_argument("--sid", required=True)
    ap.add_argument("--removed-out", required=True, type=Path)
    ap.add_argument("--release-tag", default="catalog-snapshots")
    ap.add_argument("--pins-dir", action="append", type=Path, default=[])
    ap.add_argument("--pin-file", action="append", type=Path, default=[])
    ap.add_argument("--aggregator-file", action="append", type=Path,
                    default=[])
    ap.add_argument("--verify-nars", action="store_true")
    ap.add_argument("--narinfo-index-dir", type=Path, default=None)
    ap.add_argument("--assets-file", type=Path, default=None)
    ap.add_argument("--today", default=None)
    args = ap.parse_args()

    if args.retention < 0:
        print(f"prune-snapshots: retención negativa no válida: "
              f"{args.retention} (debe ser >= 0)", file=sys.stderr)
        return 2

    try:
        snap = json.loads(args.snapshot_json.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"prune-snapshots: snapshot.json ilegible: {exc}", file=sys.stderr)
        return 2
    if not isinstance(snap, dict):
        print("prune-snapshots: snapshot.json debe ser un objeto JSON",
              file=sys.stderr)
        return 2

    try:
        pin_paths = collect_pin_paths(args.pins_dir, args.pin_file)
        pin_docs = rfl.load_pins(pin_paths)
        aggregator_docs = rfl.load_aggregator_docs(args.aggregator_file)
    except rfl.FlakeError as exc:
        print(f"prune-snapshots: pin/agregador inválido: {exc}",
              file=sys.stderr)
        return 4

    assets = None
    if args.verify_nars:
        if args.assets_file is None:
            print("prune-snapshots: falta --assets-file con --verify-nars",
                  file=sys.stderr)
            return 5
        try:
            assets = load_assets_file(args.assets_file)
        except (OSError, UnicodeDecodeError) as exc:
            print(f"prune-snapshots: assets-file ilegible: {exc}",
                  file=sys.stderr)
            return 2

    try:
        rc, summary, pruned_assets = prune(
            args.index, args.arch, args.retention, snap, args.sid,
            pin_docs, today=args.today, verify_nars=args.verify_nars,
            narinfo_index_dir=args.narinfo_index_dir, assets=assets,
            aggregator_docs=aggregator_docs, release_tag=args.release_tag)
    except PermissionError as exc:
        print(f"prune-snapshots: {exc}", file=sys.stderr)
        return 4
    except FileNotFoundError as exc:
        print(f"prune-snapshots: NAR de pin no disponible: {exc}",
              file=sys.stderr)
        return 5
    except ValueError as exc:
        print(f"prune-snapshots: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"prune-snapshots: error de sistema de archivos: {exc}",
              file=sys.stderr)
        return 2

    try:
        if rc == 3:
            args.removed_out.write_text("", encoding="utf-8")
        else:
            args.removed_out.write_text(
                "".join(name + "\n" for name in pruned_assets),
                encoding="utf-8")
    except OSError as exc:
        print(f"prune-snapshots: no se pudo escribir {args.removed_out}: {exc}",
              file=sys.stderr)
        return 2
    if rc == 3:
        print(json.dumps({"action": "unchanged", "snapshot": args.sid},
                         sort_keys=True))
        return 3
    print(json.dumps({"action": "updated", **summary}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
