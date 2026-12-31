#!/usr/bin/env python3
"""Genera y verifica los manifiestos de toolchain inmutable de Recipe v4.

El toolchain se fija con la receta S1 histórica v1 sobre un subconjunto del
índice APT de Termux: el cierre de dependencias de bash, dpkg, coreutils,
findutils y sed. Cada componente guarda su outPath/drvPath/hashInput y el
contenido .drv de la fachada materializable, de modo que Recipe v4 puede
reconstruir y verificar el mismo toolchain sin volver a consultar el índice.

Uso:
  scripts/recipe-v4-toolchain.py generate --arch x86_64 --index Packages \
      --out toolchains/recipe-v4/x86_64.json
  scripts/recipe-v4-toolchain.py verify --manifest toolchains/recipe-v4/x86_64.json
  scripts/recipe-v4-toolchain.py write-toolchain-packages \
      --manifest toolchains/recipe-v4/x86_64.json --out-dir build/toolchain-x86_64
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONVERTER = ROOT / "scripts" / "termux-apt-to-nix.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
RECIPE_V4 = ROOT / "scripts" / "termux-recipe-v4.py"
DEFAULT_SEEDS = ("bash", "dpkg", "coreutils", "findutils", "sed")
REQUIRED_TOOLS = {
    "bash": "bash",
    "dpkg-deb": "dpkg",
    "coreutils": "coreutils",
    "findutils": "findutils",
    "sed": "sed",
}


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def generate_manifest(arch: str, index: Path, seeds: tuple[str, ...],
                       source_commit: str = "") -> dict:
    if arch not in ("x86_64", "aarch64"):
        raise SystemExit(f"arquitectura no soportada: {arch}")
    index_bytes = index.read_bytes()
    index_sha = hashlib.sha256(index_bytes).hexdigest()
    with tempfile.TemporaryDirectory(prefix="recipe-v4-toolchain-") as tmp:
        out = Path(tmp) / "conv"
        cmd = [
            sys.executable, str(CONVERTER),
            "--index", str(index), "--arch", arch,
            "--out-dir", str(out), "--recipe-version", "1",
        ]
        for seed in seeds:
            cmd += ["--seed", seed]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(
                f"conversor falló (rc={proc.returncode}):\n{proc.stdout}\n"
                f"{proc.stderr}")
        packages = json.loads((out / "packages.json").read_text())
        gen = load_module("gen_flake_toolchain", GEN_FLAKE)
        drvs = gen.reconstruct(packages, f"{arch}-android")
        rv4 = load_module("recipe_v4_toolchain_mod", RECIPE_V4)
        missing = sorted(
            pkg for pkg in set(REQUIRED_TOOLS.values())
            if pkg not in packages)
        if missing:
            raise SystemExit(
                f"faltan paquetes requeridos del toolchain: {missing}")
        components = {}
        for name in sorted(packages):
            pkg = packages[name]
            info = drvs[name]
            components[name] = {
                "package": name,
                "version": pkg["version"],
                "arch": pkg["arch"],
                "url": pkg["url"],
                "debSha256": pkg["sha256"],
                "depends": list(pkg.get("depends", [])),
                "outPath": info["out_path"],
                "drvPath": info["published_drv_path"],
                "facadeDrvPath": info["drv_path"],
                "hashInput": info["hash_input"],
                "drvContent": info["drv_content"],
            }
        manifest = {
            "schema": rv4.TOOLCHAIN_SCHEMA,
            "recipeVersion": rv4.RECIPE_VERSION,
            "arch": arch,
            "system": f"{arch}-android",
            "storeDir": rv4.STORE_DIR_DEFAULT,
            "bootstrapBoundary": {
                "mode": "historical-s1-recipe-v1",
                "independentOfRecipeV4": True,
                "constructedWith": "scripts/termux-apt-to-nix.py --recipe-version 1",
                "upstream": "https://packages-cf.termux.dev/apt/termux-main",
                "indexSha256": index_sha,
                "seeds": list(seeds),
                "sourceCommit": source_commit,
                "reason": (
                    "El toolchain son outputs S1 inmutables de la receta v1 "
                    "fijados por .deb URL+sha256 y outPath/drvPath; Recipe v4 "
                    "los consume como inputs y nunca los construye."
                ),
            },
            "tools": dict(REQUIRED_TOOLS),
            "components": components,
        }
        manifest["toolchainDigest"] = rv4.compute_toolchain_digest(manifest)
        manifest["toolchainId"] = rv4.compute_toolchain_id(manifest)
        rv4.validate_toolchain(manifest)
        return manifest


def write_toolchain_packages(manifest_path: Path, out_dir: Path) -> None:
    rv4 = load_module("recipe_v4_toolchain_mod", RECIPE_V4)
    conv = load_module("converter_toolchain_mod", CONVERTER)
    manifest = rv4.load_toolchain(manifest_path)
    arch = manifest["arch"]
    system = manifest["system"]
    packages = {}
    for name, c in sorted(manifest["components"].items()):
        packages[name] = {
            "pname": name,
            "version": c["version"],
            "arch": c["arch"],
            "system": system,
            "url": c["url"],
            "sha256": c["debSha256"],
            "depends": list(c.get("depends", [])),
            "description": "",
            "homepage": "",
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "packages.json").write_text(
        json.dumps(packages, indent=2, sort_keys=True) + "\n")
    (out_dir / "default.nix").write_text(conv.DEFAULT_NIX)
    (out_dir / "recipe-v4-toolchain.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "arch": arch,
        "components": len(packages),
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
    }, indent=2, sort_keys=True))


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    g.add_argument("--index", required=True, type=Path)
    g.add_argument("--out", required=True, type=Path)
    g.add_argument("--seed", action="append", default=[])
    g.add_argument("--source-commit", default="")
    v = sub.add_parser("verify")
    v.add_argument("--manifest", required=True, type=Path)
    v.add_argument("--arch", default=None)
    w = sub.add_parser("write-toolchain-packages")
    w.add_argument("--manifest", required=True, type=Path)
    w.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args()

    if args.cmd == "generate":
        seeds = tuple(args.seed) if args.seed else DEFAULT_SEEDS
        manifest = generate_manifest(
            args.arch, args.index, seeds, source_commit=args.source_commit)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        print(json.dumps({
            "arch": manifest["arch"],
            "components": len(manifest["components"]),
            "toolchainId": manifest["toolchainId"],
            "toolchainDigest": manifest["toolchainDigest"],
        }, indent=2, sort_keys=True))
        return 0
    if args.cmd == "verify":
        rv4 = load_module("recipe_v4_toolchain_mod", RECIPE_V4)
        manifest = rv4.load_toolchain(args.manifest, arch=args.arch)
        print(json.dumps({
            "ok": True,
            "arch": manifest["arch"],
            "components": len(manifest["components"]),
            "toolchainId": manifest["toolchainId"],
            "toolchainDigest": manifest["toolchainDigest"],
            "tools": manifest["tools"],
        }, indent=2, sort_keys=True))
        return 0
    if args.cmd == "write-toolchain-packages":
        write_toolchain_packages(args.manifest, args.out_dir)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
