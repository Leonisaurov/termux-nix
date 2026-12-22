#!/usr/bin/env python3
"""P0.E: auditoría de amplificación de cambios del conversor S1.

Lee un ``packages.json`` (converso legado o multirepo) y, opcionalmente, un
``catalog.tsv`` con store paths publicados. Calcula:
  - fan-out directo y transitivo de cada paquete (dependientes que cambian si
    cambia su receta/dependencia/path);
  - cierre afectado por un conjunto de nombres modificados (``--changed``);
  - grupos con el mismo .deb lógico (pname+versión+sha256) pero store path o
    identidad distintos (p. ej. termux-tools construido contra dos Curl).
No modifica nada ni ejecuta Nix; los datos históricos se leen tal cual.
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path


def load_catalog(path: Path | None) -> dict[str, dict]:
    out = {}
    if not path or not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            out[parts[0]] = {"version": parts[1], "path": parts[2],
                             "attr": parts[3] if len(parts) > 3 else ""}
    return out


def deps_of(pkg: dict) -> list[str]:
    deps = pkg.get("depends")
    if not isinstance(deps, list):
        deps = []
    # depends_qualified contiene la misma longitud que depends; usar el nombre
    # simple (la clave del manifiesto) si está presente.
    return [d for d in deps if isinstance(d, str) and d]


def analyze(manifest: dict, catalog: dict[str, dict], changed: list[str],
            top: int = 20) -> dict:
    reverse: dict[str, list[str]] = {}
    for name, pkg in manifest.items():
        if not isinstance(pkg, dict):
            continue
        for dep in deps_of(pkg):
            if dep == name:
                continue
            reverse.setdefault(dep, []).append(name)
    for name in reverse:
        reverse[name] = sorted(set(reverse[name]))

    def closure(seed: str) -> set[str]:
        seen: set[str] = set()
        q = deque(reverse.get(seed, []))
        while q:
            cur = q.popleft()
            if cur in seen or cur == seed:
                continue
            seen.add(cur)
            q.extend(reverse.get(cur, []))
        return seen

    fanout = {}
    for name, pkg in manifest.items():
        if not isinstance(pkg, dict):
            continue
        direct = reverse.get(name, [])
        trans = closure(name)
        fanout[name] = {
            "direct": len(direct),
            "transitive": len(trans),
            "direct_deps": direct,
            "dependents": sorted(trans),
            "recipe_version": pkg.get("recipe_version", 1),
            "has_explicit_sha256": bool(pkg.get("sha256")),
        }

    changed_set = set()
    changed_closure = {}
    for name in changed:
        if name not in manifest:
            changed_closure[name] = {"found": False, "affected": []}
            continue
        affected = sorted(closure(name))
        changed_closure[name] = {"found": True, "affected": affected,
                                 "count": len(affected)}
        changed_set.update(affected)

    # Mismo .deb lógico con distinta identidad/path publicada.
    groups: dict[tuple, list[dict]] = {}
    for name, pkg in manifest.items():
        if not isinstance(pkg, dict):
            continue
        key = (pkg.get("pname", name), pkg.get("version", ""),
               pkg.get("sha256", ""))
        path = (catalog.get(name) or {}).get("path") or pkg.get("outPath") or ""
        ident = pkg.get("identity") or ""
        groups.setdefault(key, []).append({
            "name": name, "path": path,
            "recipe_version": pkg.get("recipe_version", 1),
            "identity": ident,
            "depends": deps_of(pkg),
            "deps_paths": sorted({
                (catalog.get(d) or {}).get("path", "")
                for d in deps_of(pkg)
            } - {""}),
        })
    duplicates = []
    for (pname, version, sha), items in sorted(groups.items()):
        identities = {(it["path"], str(it["recipe_version"]),
                       json.dumps(it["identity"], sort_keys=True)
                       if isinstance(it["identity"], (dict, list))
                       else str(it["identity"])) for it in items}
        if len(items) > 1 and (len(identities) > 1 or
                               len({it["name"] for it in items}) > 1):
            duplicates.append({
                "pname": pname, "version": version, "sha256": sha,
                "count": len(items), "instances": sorted(
                    items, key=lambda x: (x["path"], x["name"])),
            })

    ranked = sorted(
        ((name, info["direct"], info["transitive"])
         for name, info in fanout.items()),
        key=lambda item: (-item[2], -item[1], item[0]))
    return {
        "schema": 1,
        "packages": len(manifest),
        "edges": sum(len(deps_of(p)) for p in manifest.values()
                     if isinstance(p, dict)),
        "changed": changed_closure,
        "changed_affected_total": len(changed_set),
        "changed_affected": sorted(changed_set),
        "duplicate_identities": duplicates,
        "top_fanout": [
            {"name": n, "direct": d, "transitive": t}
            for n, d, t in ranked[:max(1, top)]
        ],
        "packages_fanout": fanout,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--catalog-tsv", type=Path, default=None)
    ap.add_argument("--changed", action="append", default=[])
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--json", action="store_true",
                    help="salida JSON completa (por defecto resumen JSON)")
    args = ap.parse_args(argv)
    manifest = json.loads(args.packages_json.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise SystemExit("audit-fanout: packages.json debe ser un objeto")
    changed = []
    for item in args.changed:
        changed.extend(x for x in item.split(",") if x)
    result = analyze(manifest, load_catalog(args.catalog_tsv), changed,
                     top=args.top)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        summary = {k: result[k] for k in (
            "schema", "packages", "edges", "changed",
            "changed_affected_total", "duplicate_identities", "top_fanout")}
        print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
