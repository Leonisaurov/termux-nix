#!/usr/bin/env python3
"""Construye un flake candidato reutilizando un flake base ya instalado.

No reconstruye paquetes ni descarga el catálogo: copia el flake base (store
paths firmados, s2-packages.json, templates) y regenera solo:

- flake.nix desde la plantilla actual de scripts/gen-flake.py;
- catalog.json con la metadata actual package_meta (repair/neovim, apps
  openssl->openssl-tool, appOverrides);
- termuxpkgs/ y termuxpkgs.sha256 desde el repo actual.

Uso:
    scripts/build-candidate-flake.py --base-flake DIR --out DIR [--repo-root DIR]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_gen_flake(repo_root: Path):
    script = repo_root / "scripts" / "gen-flake.py"
    spec = importlib.util.spec_from_file_location("gen_flake_candidate", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def apply_metadata(catalog: dict, mod) -> None:
    packages = catalog.get("packages")
    if not isinstance(packages, dict):
        raise SystemExit("candidate: catalog.json sin packages")
    system = catalog.get("system") or "aarch64-android"
    for name, entry in packages.items():
        if not isinstance(entry, dict):
            continue
        meta = entry.get("meta") or {}
        pkg = {
            "pname": entry.get("pname") or meta.get("pname") or name,
            "version": entry.get("version") or meta.get("version") or "",
            "description": meta.get("description", "") or "",
            "homepage": meta.get("homepage", "") or "",
        }
        try:
            new_meta = mod.package_meta(
                pkg, system,
                autonomy=meta.get("autonomy", mod.AUTONOMY_DEFAULT))
        except Exception as exc:
            raise SystemExit(
                f"candidate: metadata inválida para {name}: {exc}") from exc
        # Conserva campos extra que no gestiona package_meta (p.ej. futuras
        # anotaciones de catálogo) salvo los que deben recalcularse.
        managed = {
            "pname", "version", "description", "homepage", "platforms",
            "autonomy", "mainProgram", "mainProgramPath", "symlinkRepair",
            "repair",
        }
        keep = {k: v for k, v in meta.items() if k not in managed}
        merged = dict(keep)
        merged.update(new_meta)
        entry["meta"] = merged
    catalog["appOverrides"] = mod.APP_OVERRIDES


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-flake", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--repo-root", type=Path, default=ROOT)
    args = ap.parse_args()

    base = args.base_flake.resolve()
    out = args.out.resolve()
    if out == base:
        raise SystemExit("candidate: --out no puede ser el flake base")
    if out.exists():
        shutil.rmtree(out)
    if not (base / "catalog.json").is_file():
        raise SystemExit(f"candidate: falta catalog.json en {base}")
    shutil.copytree(base, out, symlinks=True)
    mod = load_gen_flake(args.repo_root)
    catalog_path = out / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    apply_metadata(catalog, mod)
    catalog_path.write_text(
        json.dumps(catalog, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8")
    (out / "flake.nix").write_text(mod.FLAKE_NIX, encoding="utf-8")

    repo_tp = args.repo_root / "nix" / "termuxpkgs"
    if not repo_tp.is_dir():
        raise SystemExit(f"candidate: falta {repo_tp}")
    dest_tp = out / "termuxpkgs"
    if dest_tp.exists():
        shutil.rmtree(dest_tp)
    shutil.copytree(repo_tp, dest_tp)
    digest = mod.bundle_sha256(repo_tp)
    (out / "termuxpkgs.sha256").write_text(digest + "\n", encoding="utf-8")
    print(f"candidate: flake en {out} (termuxpkgsSha256={digest})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
