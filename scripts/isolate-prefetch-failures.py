#!/usr/bin/env python3
"""Aísla del lote los paquetes cuyo .deb falló al prefetchear y sus dependientes.

Un HTTP 404 permanente (o cualquier fallo de descarga) en el prefetch de un
paquete no debe bloquear paquetes independientes del mismo lote. Este script
calcula el cierre inverso dentro del lote: los paquetes que fallaron y todos
los que dependen transitivamente de ellos se excluyen del lote de este run; el
resto sigue su curso normal.

No modifica hashes, recetas ni el catálogo: solo decide qué paquetes del lote
se construyen ahora. Los excluidos se reportan para registrarlos como fallidos
retryables.

Uso:
    isolate-prefetch-failures.py --packages-json packages.json \
        --batch-file batch.txt --failed-names prefetch-failed.txt \
        --out-batch healthy.txt --out-isolated isolated.txt \
        [--report report.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_names(path: Path) -> list[str]:
    if not path.is_file():
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        name = raw.strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def isolate(packages: dict, batch: list[str], failed: list[str]) -> dict:
    batch_set = set(batch)
    missing = [n for n in batch if n not in packages]
    if missing:
        raise SystemExit(f"isolate-prefetch-failures: paquetes ausentes: {missing}")
    unknown = [n for n in failed if n not in packages]
    if unknown:
        raise SystemExit(
            f"isolate-prefetch-failures: fallidos ausentes del manifiesto: {unknown}")
    seeds = [n for n in failed if n in batch_set]
    # Grafo inverso restringido al lote: dependiente -> dependencias del lote.
    reverse: dict[str, set[str]] = {n: set() for n in batch}
    for name in batch:
        pkg = packages.get(name)
        if not isinstance(pkg, dict):
            continue
        for dep in pkg.get("depends", []) or []:
            if dep in batch_set and dep != name:
                reverse.setdefault(dep, set()).add(name)
    isolated: set[str] = set()
    reasons: dict[str, str] = {}
    queue: list[tuple[str, str]] = []
    for name in seeds:
        if name not in isolated:
            isolated.add(name)
            reasons[name] = "prefetch-failed"
            queue.append((name, name))
    while queue:
        current, root = queue.pop(0)
        for dependent in sorted(reverse.get(current, ())):
            if dependent in isolated:
                continue
            isolated.add(dependent)
            reasons[dependent] = f"depends-on:{root}"
            queue.append((dependent, root))
    healthy = [n for n in batch if n not in isolated]
    isolated_ordered = [n for n in batch if n in isolated]
    return {
        "batch": batch,
        "healthy": healthy,
        "isolated": isolated_ordered,
        "seeds": seeds,
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--batch-file", required=True, type=Path)
    ap.add_argument("--failed-names", required=True, type=Path)
    ap.add_argument("--out-batch", required=True, type=Path)
    ap.add_argument("--out-isolated", required=True, type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--prefetch-metrics", type=Path,
                    help="metrics JSON de prefetch-debs.py con error_class/error")
    args = ap.parse_args(argv)
    packages = json.loads(args.packages_json.read_text(encoding="utf-8"))
    if not isinstance(packages, dict):
        raise SystemExit("isolate-prefetch-failures: manifiesto inválido")
    batch = load_names(args.batch_file)
    failed = load_names(args.failed_names)
    result = isolate(packages, batch, failed)
    by_name: dict[str, dict] = {}
    if args.prefetch_metrics and args.prefetch_metrics.is_file():
        try:
            metrics = json.loads(args.prefetch_metrics.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metrics = {}
        for row in (metrics.get("results") or []) if isinstance(metrics, dict) else []:
            if not isinstance(row, dict) or not row.get("name"):
                continue
            if row.get("ok"):
                continue
            by_name[row["name"]] = {
                "error_class": row.get("error_class") or "transient:unknown",
                "reason": row.get("error") or "",
                "rc": row.get("rc"),
            }
    failure_details: dict[str, dict] = {}
    for name in result["seeds"]:
        detail = by_name.get(name) or {}
        failure_details[name] = {
            "error_class": detail.get("error_class") or "transient:unknown",
            "reason": detail.get("reason") or "prefetch-failed",
            "rc": detail.get("rc"),
        }
    for name in result["isolated"]:
        if name in failure_details:
            continue
        failure_details[name] = {
            "error_class": "transient:dep-blocked",
            "reason": "prefetch " + result["reasons"].get(name, "aislado"),
        }
    args.out_batch.parent.mkdir(parents=True, exist_ok=True)
    args.out_batch.write_text(
        "".join(n + "\n" for n in result["healthy"]), encoding="utf-8")
    args.out_isolated.write_text(
        "".join(n + "\n" for n in result["isolated"]), encoding="utf-8")
    summary = {
        "batch": len(batch),
        "healthy": len(result["healthy"]),
        "isolated": len(result["isolated"]),
        "seeds": result["seeds"],
        "isolated_packages": result["isolated"],
        "reasons": result["reasons"],
        "failure_details": failure_details,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    print(json.dumps({k: summary[k] for k in
                      ("batch", "healthy", "isolated", "seeds")},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
