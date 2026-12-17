#!/usr/bin/env python3
"""Brecha entre el catálogo publicado y lo que expone el flake (B16).

El catálogo x86_64 publicado tiene más filas que paquetes expuestos por el
flake: ``gen-flake.py`` omite los paquetes cuya salida reconstruida no coincide
con ``catalog.tsv`` (mismatch), los que dependen de otro no expuesto (dep) y
los que no tienen fila publicada (absent). Si el checkpoint aún tiene entradas
legacy (3 columnas, sin huella de dependencias), ese desajuste no se ve en
``catalog-checkpoint.py select`` y los lotes normales no lo construyen nunca.

Este script calcula de forma determinista, offline (Python puro salvo el
reconstructor de ``gen-flake.py``):

  - los paquetes omitidos del flake y su categoría (mismatch/dep/absent/colisión);
  - el cierre transitivo de dependencias de cada gap, separando qué
    dependencias también están en gap y cuáles ya están publicadas (expuestas);
  - lotes focalizados pequeños (<= --max-batch, 40 por defecto) con las
    dependencias antes que los dependientes y reutilizando cierres compartidos;
  - el estado explícito de cmake/ninja/neovim y de nombres que NO existen como
    paquete suelto en APT (meson, cargo, go) para no meterlos en un lote;
  - un modo --priority que ordena cmake, ninja, neovim y sus dependencias,
    compiladores/intérpretes, git y utilidades populares antes que el resto
    (el resto por número de dependientes y nombre).

Uso:
    catalog-flake-gap.py --packages-json packages.json --arch x86_64 \
        --catalog-tsv catalog.tsv [--report gen-report.json] \
        [--done-file catalog-done-x86_64.tsv] [--priority] \
        [--max-batch 40] [--out-json FILE] [--out-tsv FILE] \
        [--print-batches] [--batch N]

--print-batches emite una línea por lote lista para copiar:
    gh workflow run catalog.yml -f arch=x86_64 -f packages="..."
--batch N imprime solo los paquetes del lote N (1-based) separados por espacios.
"""
from __future__ import annotations

import argparse
import heapq
import importlib.util
import json
import sys
from pathlib import Path

# Prioridad de B16 por lotes focalizados. Los nombres ausentes de APT no se
# incluyen en lotes (se reportan en probes/unavailable).
PRIORITY = [
    "cmake", "ninja", "neovim",
    "clang", "rust", "python", "nodejs", "openjdk-21", "openjdk-17",
    "git", "ripgrep", "jq", "tmux", "vim", "emacs", "nano", "curl", "wget",
    "openssh", "make", "pkg-config", "tar", "gzip", "xz-utils", "unzip",
    "zip", "tree", "htop", "fzf", "fd", "lsof", "strace", "less", "man",
    "bash", "coreutils", "findutils", "sed", "grep", "gawk", "openssl",
]

# Paquetes que se verifican explícitamente. meson/cargo/go NO existen como
# nombres sueltos en termux-main (verificado contra el índice APT): si algún
# día aparecen se reportan como expuestos/gap normalmente.
PROBES = ["cmake", "ninja", "neovim", "meson", "cargo", "go"]

CATEGORIES = ("mismatch", "dep", "absent", "collision", "other")


def load_gen_flake():
    script = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def classify_reason(reason: str) -> str:
    if "no coincide" in reason:
        return "mismatch"
    if "dependencia no expuesta" in reason:
        return "dep"
    if "sin fila" in reason:
        return "absent"
    if "colisión" in reason or "colision" in reason:
        return "collision"
    return "other"


def compute_gaps_from_report(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    doc = json.loads(path.read_text())
    detail = doc.get("skipped_detail")
    if not isinstance(detail, dict):
        raise SystemExit(
            f"catalog-flake-gap: {path} no tiene skipped_detail (¿es el --report "
            "de gen-flake.py?)")
    categories = {name: classify_reason(str(reason))
                  for name, reason in detail.items()}
    return categories, {name: str(reason) for name, reason in detail.items()}


def compute_gaps_from_catalog(packages: dict, arch: str,
                              catalog_tsv: Path | None
                              ) -> tuple[dict[str, str], dict[str, str]]:
    """Replica el filtrado de gen-flake.py sin escribir el flake."""
    gen = load_gen_flake()
    system = f"{arch}-android"
    drvs = gen.reconstruct(packages, system)
    catalog = gen.load_catalog(catalog_tsv) if catalog_tsv else None
    skipped: dict[str, str] = {}
    reasons: dict[str, str] = {}
    candidates: set[str] = set()
    used_attrs: dict[str, str] = {}
    for name in sorted(packages):
        info = drvs[name]
        if catalog is not None:
            row = catalog.get(name)
            if row is None:
                skipped[name] = "absent"
                reasons[name] = "sin fila en catalog.tsv (no publicado)"
                continue
            if row[1] != info["out_path"]:
                skipped[name] = "mismatch"
                reasons[name] = (
                    "salida reconstruida no coincide con catalog.tsv "
                    f"({row[1]} != {info['out_path']})")
                continue
        attr = gen.attr_name_for(name)
        if attr in used_attrs and used_attrs[attr] != name:
            skipped[name] = "collision"
            reasons[name] = (
                f"colisión de atributo {attr!r} con {used_attrs[attr]}")
            continue
        used_attrs[attr] = name
        candidates.add(name)
    changed = True
    while changed:
        changed = False
        attrs_present = {gen.attr_name_for(n) for n in candidates}
        for name in sorted(candidates):
            missing = [d for d in packages[name].get("depends", [])
                       if d != name and gen.attr_name_for(d) not in attrs_present]
            if missing:
                skipped[name] = "dep"
                reasons[name] = (
                    "dependencia no expuesta en el flake: "
                    + ", ".join(sorted(missing)))
                candidates.remove(name)
                changed = True
    return skipped, reasons


def parse_done(path: Path, arch: str) -> dict[str, dict]:
    entries: dict[str, dict] = {}
    if not path.exists():
        return entries
    for line in path.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or parts[2] != arch:
            continue
        entries[parts[0]] = {"legacy": len(parts) < 7, "output": parts[1]}
    return entries


def compute_closures(packages: dict) -> dict[str, tuple[list[str], list[str]]]:
    """Cierre transitivo de dependencias de cada paquete (sin ordenar aún)."""
    memo: dict[str, tuple[list[str], list[str]]] = {}

    def resolve(name: str) -> tuple[list[str], list[str]]:
        if name in memo:
            return memo[name]
        seen: set[str] = set()
        unknown: set[str] = set()
        stack = list(packages[name].get("depends", []))
        while stack:
            dep = stack.pop()
            if dep == name or dep in seen:
                continue
            seen.add(dep)
            pkg = packages.get(dep)
            if pkg is None:
                unknown.add(dep)
                continue
            stack.extend(pkg.get("depends", []))
        result = (sorted(seen), sorted(unknown))
        memo[name] = result
        return result

    for name in sorted(packages):
        resolve(name)
    return memo


def direct_dependents(packages: dict) -> dict[str, int]:
    counts = {name: 0 for name in packages}
    for name, pkg in packages.items():
        for dep in set(pkg.get("depends", [])):
            if dep != name and dep in counts:
                counts[dep] += 1
    return counts


def topo_order(nodes: set[str], packages: dict, rank):
    node_set = set(nodes)
    indegree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    for name in node_set:
        deps = {d for d in packages[name].get("depends", [])
                if d in node_set and d != name}
        indegree[name] = len(deps)
        for dep in deps:
            dependents.setdefault(dep, []).append(name)
    ready = [(rank(name), name) for name in node_set if indegree[name] == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        _, name = heapq.heappop(ready)
        ordered.append(name)
        for dependent in dependents.get(name, []):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, (rank(dependent), dependent))
    if len(ordered) < len(node_set):
        # Ciclo residual: se conserva todo, ordenado por prioridad.
        ordered.extend(sorted(node_set - set(ordered), key=rank))
    return ordered


def make_batches(gap_names: list[str], packages: dict,
                 closures: dict[str, tuple[list[str], list[str]]],
                 max_batch: int, rank) -> list[list[str]]:
    """Lotes <= max_batch: dependencias primero y cierres compartidos juntos."""
    gap_set = set(gap_names)
    batched: set[str] = set()
    batches: list[list[str]] = []
    while len(batched) < len(gap_set):
        remaining = gap_set - batched
        # Semilla: el pendiente de mayor prioridad.
        seed = min(remaining, key=rank)
        selected: set[str] = set()
        # Cierre de gap no batido de la semilla (dependencias antes que seed).
        seed_deps = [d for d in closures[seed][0]
                     if d in remaining and d != seed]
        closure_nodes = set(seed_deps) | {seed}
        ordered = topo_order(closure_nodes, packages, rank)
        if len(ordered) > max_batch:
            # Cierre mayor que un lote: el lote se llena con el prefijo
            # topológico (dependencias primero); la semilla espera al próximo.
            selected = set(ordered[:max_batch])
        else:
            selected = set(ordered)
            # Rellenar con el resto en orden de prioridad, metiendo su cierre
            # pendiente si cabe: así se reutiliza el cierre compartido.
            for cand in sorted(remaining, key=rank):
                if len(selected) >= max_batch:
                    break
                if cand in selected:
                    continue
                pending_deps = {
                    d for d in closures[cand][0]
                    if d in remaining and d not in selected and d != cand
                }
                need = len(pending_deps) + 1
                if len(selected) + need <= max_batch:
                    selected |= pending_deps
                    selected.add(cand)
        batch = topo_order(selected, packages, rank)
        batches.append(batch)
        batched |= selected
    return batches


def build_report(packages: dict, arch: str, categories: dict[str, str],
                 reasons: dict[str, str], done: dict[str, dict],
                 priority_mode: bool, max_batch: int) -> dict:
    exposed = sorted(n for n in packages if n not in categories)
    gaps = sorted(categories)
    closures = compute_closures(packages)
    dependents = direct_dependents(packages)
    if priority_mode:
        index = {name: i for i, name in enumerate(PRIORITY)}

        def rank(name: str):
            if name in index:
                return (0, index[name], name)
            return (1, -dependents.get(name, 0), name)
    else:
        def rank(name: str):
            return (-dependents.get(name, 0), name)
    priority_index = {name: i for i, name in enumerate(PRIORITY)}

    batches = make_batches(gaps, packages, closures, max_batch, rank)
    batch_of: dict[str, int] = {}
    order_of: dict[str, int] = {}
    batch_rows = []
    for idx, batch in enumerate(batches, 1):
        batch_rows.append({
            "index": idx,
            "size": len(batch),
            "packages": batch,
        })
        for pos, name in enumerate(batch, 1):
            batch_of[name] = idx
            order_of[name] = pos

    gap_detail: dict[str, dict] = {}
    for name in gaps:
        closure, unknown = closures[name]
        gap_closure = [d for d in closure if d in categories]
        published_closure = [d for d in closure if d not in categories
                             and d in packages]
        done_entry = done.get(name)
        gap_detail[name] = {
            "category": categories[name],
            "reason": reasons.get(name, ""),
            "direct_deps": sorted(packages[name].get("depends", [])),
            "closure": closure,
            "gap_deps": gap_closure,
            "published_deps": published_closure,
            "unknown_deps": unknown,
            "priority": name in priority_index,
            "priority_rank": priority_index.get(name),
            "batch": batch_of.get(name),
            "order_in_batch": order_of.get(name),
            "in_done": done_entry is not None,
            "done_legacy": bool(done_entry and done_entry["legacy"]),
        }

    counts = {cat: 0 for cat in CATEGORIES}
    for cat in categories.values():
        counts[cat] = counts.get(cat, 0) + 1

    probes: dict[str, dict] = {}
    unavailable: dict[str, str] = {}
    for name in PROBES:
        if name not in packages:
            probes[name] = {"status": "no-apt",
                            "reason": "ausente de packages.json/APT"}
            unavailable[name] = "no existe como paquete suelto en el índice APT"
        elif name in categories:
            probes[name] = {"status": categories[name],
                            "reason": reasons.get(name, ""),
                            "batch": batch_of.get(name)}
        else:
            probes[name] = {"status": "exposed",
                            "reason": "expuesto en el flake"}
    # Nombres prioritarios que no existen en APT no deben entrar en lotes.
    for name in PRIORITY:
        if name not in packages:
            unavailable.setdefault(name,
                                   "no existe como paquete suelto en el índice APT")

    return {
        "schema": 1,
        "arch": arch,
        "packages": len(packages),
        "exposed": len(exposed),
        "gaps": len(gaps),
        "counts": counts,
        "done_entries": len(done),
        "done_legacy_gaps": sum(1 for n in gaps
                                if gap_detail[n]["done_legacy"]),
        "priority_mode": priority_mode,
        "max_batch": max_batch,
        "probes": probes,
        "unavailable": unavailable,
        "priority_gaps": [n for n in PRIORITY if n in categories],
        "batches": batch_rows,
        "gaps_detail": gap_detail,
    }


def write_tsv(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["batch\torder\tpackage\tcategory\tgap_deps_count\t"
             "published_deps_count\tgap_deps"]
    for name in sorted(report["gaps_detail"],
                       key=lambda n: (report["gaps_detail"][n]["batch"] or 0,
                                      report["gaps_detail"][n]["order_in_batch"] or 0,
                                      n)):
        d = report["gaps_detail"][name]
        lines.append("\t".join([
            str(d["batch"] or ""),
            str(d["order_in_batch"] or ""),
            name,
            d["category"],
            str(len(d["gap_deps"])),
            str(len(d["published_deps"])),
            ",".join(d["gap_deps"]),
        ]))
    path.write_text("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--arch", default="x86_64",
                    choices=("x86_64", "aarch64"))
    ap.add_argument("--catalog-tsv", type=Path, default=None)
    ap.add_argument("--report", type=Path, default=None,
                    help="informe JSON de gen-flake.py (evita reconstruir)")
    ap.add_argument("--done-file", type=Path, default=None,
                    help="checkpoint TSV para anotar entradas ausentes/legacy")
    ap.add_argument("--priority", action="store_true",
                    help="ordena cmake/ninja/neovim, compiladores, git y "
                         "utilidades antes que el resto")
    ap.add_argument("--max-batch", type=int, default=40)
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--out-tsv", type=Path, default=None)
    ap.add_argument("--print-batches", action="store_true",
                    help="emite comandos gh workflow run por lote")
    ap.add_argument("--batch", type=int, default=None,
                    help="imprime los paquetes del lote N (1-based)")
    args = ap.parse_args(argv)
    if args.max_batch < 1:
        ap.error("--max-batch debe ser positivo")

    packages = json.loads(args.packages_json.read_text())
    if args.report:
        categories, reasons = compute_gaps_from_report(args.report)
        # Si el informe es de otro manifiesto, solo cuentan nombres presentes.
        categories = {n: c for n, c in categories.items() if n in packages}
        reasons = {n: r for n, r in reasons.items() if n in packages}
    else:
        categories, reasons = compute_gaps_from_catalog(
            packages, args.arch, args.catalog_tsv)
    done = parse_done(args.done_file, args.arch) if args.done_file else {}
    report = build_report(packages, args.arch, categories, reasons, done,
                          args.priority, args.max_batch)

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.out_tsv:
        write_tsv(args.out_tsv, report)

    if args.batch is not None:
        if args.batch < 1 or args.batch > len(report["batches"]):
            raise SystemExit(
                f"catalog-flake-gap: lote {args.batch} fuera de rango "
                f"(1..{len(report['batches'])})")
        print(" ".join(report["batches"][args.batch - 1]["packages"]))
        return 0

    if args.print_batches:
        for b in report["batches"]:
            print(f'gh workflow run catalog.yml -f arch={report["arch"]} '
                  f'-f packages="{" ".join(b["packages"])}"')
        return 0

    counts = report["counts"]
    print(f"catalogo={report['packages']} expuestos={report['exposed']} "
          f"gaps={report['gaps']} (mismatch={counts.get('mismatch', 0)} "
          f"dep={counts.get('dep', 0)} absent={counts.get('absent', 0)} "
          f"collision={counts.get('collision', 0)} "
          f"other={counts.get('other', 0)})")
    print(f"lotes={len(report['batches'])} max_batch={report['max_batch']} "
          f"modo={'priority' if report['priority_mode'] else 'popularidad'}")
    for name in PROBES:
        p = report["probes"][name]
        extra = f" lote={p['batch']}" if "batch" in p else ""
        print(f"probe {name}: {p['status']}{extra}")
    if report["batches"]:
        first = report["batches"][0]["packages"]
        print(f"primer_lote={len(first)}: {' '.join(first)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
