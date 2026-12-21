#!/usr/bin/env python3
"""Cierre transitivo de fuentes permitidas para un gate M21.

Dado un gate o una fuente de ``sources/repos.json``, calcula el conjunto de
fuentes que hay que descargar/convertir para que ``repo-pilot.py plan`` pueda
resolver todas las dependencias cruzadas permitidas (por ejemplo TUR stable
necesita ``termux-main``, ``termux-x11``, ``termux-tur`` y
``termux-tur-on-device``; hacking añade ``termux-root`` y su cierre).

La salida por defecto es la lista separada por comas que consume
``multirepo-catalog.py --source``; ``--json`` devuelve el documento completo.
Fail-closed: fuente desconocida, ciclo no permitido no (se visitan una vez)
o configuración inválida abortan con código != 0.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
DEFAULT_PILOTS = ROOT / "sources" / "pilots.json"


def _load_repo_sources():
    path = Path(__file__).resolve().with_name("repo-sources.py")
    spec = importlib.util.spec_from_file_location("repo_sources_closure", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def closure_sources(doc: dict, sid: str) -> list[str]:
    """Cierre transitivo de ``allowed_dependencies`` incluyendo ``sid``."""
    sources = doc.get("sources")
    if not isinstance(sources, dict):
        raise ValueError("configuración sin sources")
    if sid not in sources:
        raise ValueError(f"fuente desconocida: {sid}")

    seen: set[str] = set()
    order: list[str] = []

    def visit(repo: str) -> None:
        if repo in seen:
            return
        if repo not in sources:
            raise ValueError(f"{repo}: fuente desconocida en allowed_dependencies")
        seen.add(repo)
        for dep in sources[repo].get("allowed_dependencies") or []:
            if not isinstance(dep, str):
                raise ValueError(f"{repo}: allowed_dependencies inválido")
            visit(dep)
        order.append(repo)

    visit(sid)
    # Orden estable y legible: termux-main primero si está, luego el resto
    # en orden alfabético (la resolución usa prioridades de la config, no el
    # orden de la lista).
    ordered = sorted(set(order))
    if "termux-main" in ordered:
        ordered.remove("termux-main")
        ordered.insert(0, "termux-main")
    return ordered


def resolve_gate(pilots_path: Path, gate: str) -> str:
    try:
        doc = json.loads(Path(pilots_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"pilots ilegible {pilots_path}: {exc}") from exc
    gates = doc.get("gates") if isinstance(doc, dict) else None
    if not isinstance(gates, dict) or gate not in gates:
        raise ValueError(f"gate desconocido: {gate}")
    src = gates[gate].get("source") if isinstance(gates[gate], dict) else None
    if not isinstance(src, str) or not src:
        raise ValueError(f"gate {gate}: source inválido")
    return src


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--pilots", default=str(DEFAULT_PILOTS))
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", help="id o alias de fuente")
    group.add_argument("--gate", help="gate de sources/pilots.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        rs = _load_repo_sources()
        doc = rs.load_config(args.config)
        sid = resolve_gate(Path(args.pilots), args.gate) if args.gate \
            else (rs.resolve_alias(doc, args.source) or args.source)
        closure = closure_sources(doc, sid)
    except (rs.SourceError, ValueError) as exc:
        print(f"repo-source-closure: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({
            "schema": 1,
            "source": sid,
            "closure": closure,
            "sources_arg": ",".join(closure),
        }, indent=2, sort_keys=True))
    else:
        print(",".join(closure))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
