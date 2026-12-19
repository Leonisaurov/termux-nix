#!/usr/bin/env python3
"""Compara logs/metricas de los lotes antes/después del benchmark de catálogo.

Lee logs producidos por ``scripts/bench-run.py`` (líneas con ``elapsed<TAB>``)
y, si existe, el ``--metrics-out`` estructurado de build-catalog.sh. Produce
un JSON determinista con cuentas de paths exportados, duplicados evitados,
tiempos por fase y speedups.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PHASE_MARKERS = {
    "convert": ("== catálogo completo",),
    "instantiate": ("== instanciar lote",),
    "realise": ("== construir lote",),
    "checkpoint": ("== checkpoint",),
    "new_paths": ("== paths nuevos",),
    "export": ("== firma y exportación",),
    "verify": ("== verificación de la cache",),
    "done": ("lote listo:",),
}


def read_log(path: Path) -> tuple[list[tuple[float, str]], dict[str, float]]:
    lines: list[tuple[float, str]] = []
    markers: dict[str, float] = {}
    if not path.is_file():
        return lines, markers
    for raw in path.read_text(errors="replace").splitlines():
        ts_s, sep, text = raw.partition("\t")
        if not sep:
            continue
        try:
            ts = float(ts_s)
        except ValueError:
            continue
        lines.append((ts, text))
        for name, needles in PHASE_MARKERS.items():
            if name in markers:
                continue
            if any(needle in text for needle in needles):
                markers[name] = ts
    return lines, markers


def phase_durations(markers: dict[str, float]) -> dict[str, float]:
    order = ["convert", "instantiate", "realise", "checkpoint", "new_paths",
             "export", "verify", "done"]
    present = [(n, markers[n]) for n in order if n in markers]
    out: dict[str, float] = {}
    for i in range(len(present) - 1):
        name, ts = present[i]
        nxt_name, nxt_ts = present[i + 1]
        out[name] = round(nxt_ts - ts, 3)
    if present:
        out[f"until_{present[-1][0]}"] = round(present[-1][1], 3)
    return out


def parse_baseline(log: Path, run: Path | None) -> dict:
    lines, markers = read_log(log)
    text = "\n".join(t for _ts, t in lines)
    new_paths = 0
    m = re.search(r"firma y exportación \((\d+) paths\)", text)
    if m:
        new_paths = int(m.group(1))
    if new_paths == 0 and "nada que firmar" in text:
        new_paths = 0
    copy_paths = 0
    m = re.search(r"copying (\d+) paths\.\.\.", text)
    if m:
        copy_paths = int(m.group(1))
    else:
        copy_paths = len(re.findall(r"^copying path '", text,
                                    flags=re.MULTILINE))
    exported = copy_paths if copy_paths else new_paths
    run_doc = {}
    if run and run.is_file():
        run_doc = json.loads(run.read_text(encoding="utf-8"))
    return {
        "total_seconds": run_doc.get("seconds"),
        "user_seconds": run_doc.get("user_seconds"),
        "sys_seconds": run_doc.get("sys_seconds"),
        "maxrss_kb": run_doc.get("maxrss_kb"),
        "returncode": run_doc.get("returncode"),
        "new_paths": new_paths,
        "paths_exported": exported,
        "copied_paths_reported": copy_paths,
        "duplicates_avoided": max(0, exported - new_paths),
        "duplicate_ratio": round((exported - new_paths) / exported, 4)
        if exported else 0.0,
        "http_narinfo_checks": len(re.findall(r"curl", text)) or None,
        "phase_markers_s": markers,
        "phase_seconds": phase_durations(markers),
    }


def parse_after(log: Path, run: Path | None, metrics: Path | None) -> dict:
    lines, markers = read_log(log)
    text = "\n".join(t for _ts, t in lines)
    run_doc = json.loads(run.read_text()) if run and run.is_file() else {}
    doc = json.loads(metrics.read_text()) if metrics and metrics.is_file() else {}
    new_paths = doc.get("new_paths")
    if new_paths is None:
        m = re.search(r"firma y exportación \((\d+) paths\)", text)
        new_paths = int(m.group(1)) if m else 0
    closure = doc.get("closure_paths", 0)
    exported = new_paths
    # Nix copy --no-recursive solo copia new_paths (verificado por las
    # métricas cache_narinfos del lote nuevo).
    return {
        "total_seconds": run_doc.get("seconds"),
        "user_seconds": run_doc.get("user_seconds"),
        "sys_seconds": run_doc.get("sys_seconds"),
        "maxrss_kb": run_doc.get("maxrss_kb"),
        "returncode": run_doc.get("returncode"),
        "new_paths": new_paths,
        "closure_paths": closure,
        "paths_exported": exported,
        "duplicates_avoided": doc.get("dedup_avoided_paths"),
        "duplicate_ratio": 0.0,
        "cache_narinfos": doc.get("cache_narinfos"),
        "cache_nar_file_bytes": doc.get("cache_nar_file_bytes"),
        "cache_by_compression": doc.get("cache_by_compression"),
        "prefetch": doc.get("prefetch"),
        "seed": doc.get("seed"),
        "cleanup": doc.get("cleanup"),
        "facade": doc.get("facade"),
        "remote_inventory_used": doc.get("remote_inventory_used"),
        "remote_inventory_source": doc.get("remote_inventory_source"),
        "phase_seconds": {k: round(v / 1000.0, 3)
                          for k, v in (doc.get("phases_ms") or {}).items()},
        "phase_markers_s": markers,
        "metrics": doc,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline-log", type=Path)
    ap.add_argument("--baseline-run", type=Path)
    ap.add_argument("--after-log", type=Path)
    ap.add_argument("--after-run", type=Path)
    ap.add_argument("--after-metrics", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    before = parse_baseline(args.baseline_log, args.baseline_run) \
        if args.baseline_log else None
    after = parse_after(args.after_log, args.after_run, args.after_metrics) \
        if args.after_log else None
    comparison = {}
    if before and after:
        bt, at = before.get("total_seconds"), after.get("total_seconds")
        if bt and at:
            comparison["total_speedup"] = round(bt / at, 2)
        comparison["paths_exported_before"] = before["paths_exported"]
        comparison["paths_exported_after"] = after["paths_exported"]
        comparison["paths_exported_ratio"] = round(
            before["paths_exported"] / after["paths_exported"], 2
        ) if after["paths_exported"] else None
        comparison["duplicates_avoided_after"] = after["duplicates_avoided"]
        comparison["new_paths_equal"] = (
            before["new_paths"] == after["new_paths"])
        # Compara la fase equivalente de preparación+instanciación: el
        # baseline descarga .deb dentro de "instanciar"; el nuevo lo hace en
        # prefetch+instanciar.
        b_inst = before["phase_seconds"].get("instantiate")
        if b_inst:
            a_prep = (after["phase_seconds"].get("prefetch", 0.0)
                      + after["phase_seconds"].get("instantiate", 0.0))
            comparison["instantiate_seconds_before"] = b_inst
            comparison["prefetch_plus_instantiate_seconds_after"] = round(
                a_prep, 3)
            if a_prep > 0:
                comparison["instantiate_speedup"] = round(b_inst / a_prep, 2)
    doc = {"schema": 1, "baseline": before, "after": after,
           "comparison": comparison}
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
