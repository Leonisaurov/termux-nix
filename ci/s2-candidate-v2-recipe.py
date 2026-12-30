#!/usr/bin/env python3
"""Deriva una receta S2 candidata privada para el adaptador v2.

Parte de ``s2/packages.json`` (receta pública v1, que NO se modifica), elimina
los bindings y afirmaciones de verificación de la generación v1 y produce una
receta schema 1 limpia para cualificar el adaptador privado ``s2-adapt-v2.py``.

La salida:
- conserva origen, attr, clase estática, cierre, tools, hostTools y transform;
- quita ``binding``/``bindings`` y deja ``verified=false`` con evidencia vacía
  (fail-closed: un candidato v2 no puede heredar ``verified-s2`` de los
  artefactos v1 publicados);
- se valida con el mismo ``validate_recipe`` estricto de ``s2-package.py``.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_s2():
    path = ROOT / "scripts" / "s2-package.py"
    spec = importlib.util.spec_from_file_location("s2_package_candidate", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def candidate_recipe(raw_doc: dict, s2_mod, only: list[str] | None = None) -> dict:
    recipe = s2_mod.validate_recipe(raw_doc)
    packages = {}
    for key in sorted(recipe["packages"]):
        if only and key not in only:
            continue
        spec = recipe["packages"][key]
        packages[key] = {
            "origin": spec["origin"],
            "attr": spec["attr"],
            "closureDeps": list(spec["closureDeps"]),
            "tools": list(spec["tools"]),
            "hostTools": list(spec["hostTools"]),
            "transform": spec["transform"],
            "originClass": spec["originClass"],
            "class": spec["class"],
            "verified": False,
            "evidence": "",
            "run": "",
            "review": "",
            "pending": "candidate-v2-private",
        }
    if only:
        unknown = sorted(set(only) - set(recipe["packages"]))
        if unknown:
            raise SystemExit(f"paquetes desconocidos en --only: {unknown}")
    out = {
        "schema": s2_mod.RECIPE_SCHEMA,
        "hostTools": recipe["hostTools"],
        "packages": packages,
    }
    # Validación estricta con el validador real; falla si algo no encaja.
    validated = s2_mod.validate_recipe(out)
    for spec in validated["packages"].values():
        if spec.get("verified"):
            raise SystemExit("receta candidata no puede tener verified=true")
        if spec.get("binding"):
            raise SystemExit("receta candidata no puede conservar binding v1")
        if spec.get("bindings"):
            raise SystemExit("receta candidata no puede conservar bindings v1")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipe", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", action="append", default=None,
                    help="clave de receta a incluir (repetible; default todas)")
    args = ap.parse_args(argv)
    try:
        raw = json.loads(args.recipe.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"receta ilegible {args.recipe}: {exc}")
    s2_mod = _load_s2()
    doc = candidate_recipe(raw, s2_mod, only=args.only)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({"candidateRecipe": str(args.out),
                      "packages": len(doc["packages"]),
                      "adapter": "s2-adapt-v2.py",
                      "publicRecipeUntouched": str(args.recipe)},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
