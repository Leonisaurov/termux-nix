#!/usr/bin/env python3
"""Construye y verifica el toolchain inmutable Recipe v4 con Nix real.

Usa la expresión S1 histórica v1 (default.nix + packages.json del toolchain),
comprueba que cada drvPath/outPath coincide con el manifiesto fijado, construye
las salidas con Nix, calcula hashes NAR y exporta el cierre (outputs + drvs)
para inyectarlo en el store Android del piloto.

Este paso es el bootstrap boundary: NO usa Recipe v4 para construir el
toolchain; usa la receta v1 independiente y lo fija por identidad.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECIPE_V4 = ROOT / "scripts" / "termux-recipe-v4.py"
STORE_PATH_RE = re.compile(
    r'/data/data/com\.termux/files/usr/nix/store/'
    r'[0-9a-df-np-sv-z]{32}-[A-Za-z0-9+._?=-]+')


def load_module(name: str, path: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    if proc.returncode != 0:
        raise SystemExit(
            f"comando falló (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
    return proc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--default-nix", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args()

    rv4 = load_module("recipe_v4_build", RECIPE_V4)
    manifest = rv4.load_toolchain(args.manifest)
    comps = manifest["components"]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    store_dir = manifest["storeDir"]

    nix_version = run(["nix", "--version"]).stdout.strip()
    drv_paths = {}
    for name, comp in sorted(comps.items()):
        proc = run(["nix-instantiate", str(args.default_nix), "-A", name])
        actual = proc.stdout.strip().splitlines()[-1].strip()
        if actual != comp["drvPath"]:
            raise SystemExit(
                f"drvPath de toolchain {name} no coincide: "
                f"{actual} != {comp['drvPath']}")
        drv_paths[name] = actual

    # Construir todo el toolchain con Nix (bootstrap v1 independiente).
    run(["nix-store", "--realise", "--keep-going",
         *[drv_paths[n] for n in sorted(drv_paths)]])

    evidence = {
        "schema": 1,
        "recipeVersion": rv4.RECIPE_VERSION,
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "arch": manifest["arch"],
        "system": manifest["system"],
        "storeDir": store_dir,
        "bootstrapBoundary": manifest["bootstrapBoundary"],
        "nixVersion": nix_version,
        "components": {},
    }
    for name, comp in sorted(comps.items()):
        out = comp["outPath"]
        drv = comp["drvPath"]
        physical = Path(store_dir) / out.rsplit("/", 1)[-1]
        if not physical.exists():
            raise SystemExit(f"falta la salida construida de {name}: {out}")
        drv_phys = Path(store_dir) / drv.rsplit("/", 1)[-1]
        if not drv_phys.is_file():
            raise SystemExit(f"falta el .drv construido de {name}: {drv}")
        content = drv_phys.read_text()
        if not content.startswith("Derive("):
            raise SystemExit(f".drv inválido para {name}")
        nar = run(["nix", "hash", "path", "--format", "base16",
                   "--algo", "sha256", out]).stdout.strip()
        refs = run(["nix-store", "--query", "--references", drv]).stdout
        refs_list = sorted(line.strip() for line in refs.splitlines()
                            if line.strip())
        evidence["components"][name] = {
            "package": comp["package"],
            "version": comp["version"],
            "arch": comp["arch"],
            "url": comp["url"],
            "debSha256": comp["debSha256"],
            "drvPath": drv,
            "outPath": out,
            "narHash": nar,
            "drvSha256": hashlib.sha256(content.encode()).hexdigest(),
            "drvReferences": refs_list,
        }
        print(f"PASS: toolchain {name} {comp['version']} "
              f"drv={drv} out={out} nar={nar}")

    all_paths = sorted(
        {c["outPath"] for c in comps.values()}
        | {c["drvPath"] for c in comps.values()})
    # nix-store --export de Nix 2.36 no incluye por sí solo todos los
    # inputSrcs (los .deb fijados) si solo se le pasan outputs+drvs:
    # exportar la lista explícita de requisitos completos (drvs, outputs y sus
    # inputSrcs/debs) para que el import en Android sea autocontenido.
    requisites: set[str] = set()
    for path in all_paths:
        req = run(["nix-store", "--query", "--requisites", path]).stdout
        for line in req.splitlines():
            line = line.strip()
            if line:
                requisites.add(line)
    export_paths = sorted(requisites)
    export_file = args.out_dir / "toolchain-export.nar"
    proc = subprocess.run(["nix-store", "--export", *export_paths],
                           capture_output=True)
    if proc.returncode != 0:
        raise SystemExit(
            f"nix-store --export falló: {proc.stderr.decode(errors='replace')}")
    export_file.write_bytes(proc.stdout)
    export_sha = hashlib.sha256(proc.stdout).hexdigest()
    evidence["export"] = {
        "file": export_file.name,
        "size": len(proc.stdout),
        "sha256": export_sha,
        "paths": export_paths,
    }
    seed_mod = load_module(
        "recipe_v4_toolchain_seed_build",
        ROOT / "scripts" / "recipe-v4-toolchain-seed.py")
    seed_doc = seed_mod.build_descriptor(args.manifest, export_file)
    seed_file = args.out_dir / "recipe-v4-toolchain-seed.json"
    seed_file.write_text(
        json.dumps(seed_doc, indent=2, sort_keys=True) + "\n")
    evidence["seed"] = {
        "file": seed_file.name,
        "manifestSha256": seed_doc["manifestSha256"],
        "exportSha256": seed_doc["exportSha256"],
        "exportSize": seed_doc["exportSize"],
    }
    ev_path = args.out_dir / "toolchain-build-evidence.json"
    ev_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    print(f"RESULTADO: PASS toolchain {manifest['arch']} "
          f"componentes={len(comps)} export={export_file} "
          f"sha256={export_sha} seed={seed_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
