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
PILOT_SEEDS = ("hello", "bzip2", "readline")
PILOT_SOURCE_URL = "https://packages-cf.termux.dev/apt/termux-main"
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


def _raw_stanzas(path: Path) -> list[str]:
    blocks = []
    cur: list[str] = []
    for line in path.read_text(errors="replace").splitlines():
        if line.strip() == "":
            if cur:
                blocks.append("\n".join(cur))
                cur = []
            continue
        cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _stanza_field(block: str, key: str) -> str:
    lines = block.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(key + ":"):
            val = line.split(":", 1)[1].strip()
            j = i + 1
            while j < len(lines) and lines[j][:1] in (" ", "\t"):
                val = (val + " " + lines[j].strip()).strip()
                j += 1
            return val
    return ""


def freeze_pilot_index(arch: str, live_index: Path, out_dir: Path) -> dict:
    conv = load_module("converter_pilot_index", CONVERTER)
    if arch not in ("x86_64", "aarch64"):
        raise SystemExit(f"arquitectura no soportada: {arch}")
    pkgs = conv.parse_packages(live_index)
    by_name: dict[str, dict[str, str]] = {}
    for p in pkgs:
        name = p["Package"]
        arch_pkg = p.get("Architecture", "")
        if arch_pkg not in (arch, "all"):
            continue
        if name not in by_name or conv.compare_versions(
                p["Version"], by_name[name]["Version"]) > 0:
            by_name[name] = p
    # Cierre de los seeds con el conversor real (sin construir nada).
    with tempfile.TemporaryDirectory(prefix="recipe-v4-pilot-index-") as tmp:
        out = Path(tmp) / "conv"
        cmd = [sys.executable, str(CONVERTER),
               "--index", str(live_index), "--arch", arch,
               "--out-dir", str(out), "--recipe-version", "1"]
        for seed in PILOT_SEEDS:
            cmd += ["--seed", seed]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(
                f"conversor falló al resolver el piloto:\n{proc.stdout}\n"
                f"{proc.stderr}")
        selected = sorted(json.loads((out / "packages.json").read_text()))
    raw_by_name: dict[str, str] = {}
    for block in _raw_stanzas(live_index):
        name = _stanza_field(block, "Package")
        if name not in selected:
            continue
        version = _stanza_field(block, "Version")
        p_arch = _stanza_field(block, "Architecture")
        if p_arch not in (arch, "all"):
            continue
        best = by_name.get(name)
        if best is not None and version != best["Version"]:
            continue
        raw_by_name[name] = block
    missing = sorted(set(selected) - set(raw_by_name))
    if missing:
        raise SystemExit(f"no se encontraron stanzas para: {missing}")
    out_dir.mkdir(parents=True, exist_ok=True)
    frozen_text = "\n\n".join(raw_by_name[n] for n in selected) + "\n"
    (out_dir / f"Packages-{arch}").write_text(frozen_text)
    index_sha = hashlib.sha256(live_index.read_bytes()).hexdigest()
    frozen_sha = hashlib.sha256(frozen_text.encode()).hexdigest()
    provenance = {
        "schema": 1,
        "arch": arch,
        "sourceIndexUrl":
            f"{PILOT_SOURCE_URL}/dists/stable/main/binary-{arch}/Packages",
        "sourceIndexSha256": index_sha,
        "frozenIndex": f"Packages-{arch}",
        "frozenIndexSha256": frozen_sha,
        "seeds": list(PILOT_SEEDS),
        "packages": {
            n: {
                "Package": _stanza_field(raw_by_name[n], "Package"),
                "Version": _stanza_field(raw_by_name[n], "Version"),
                "Architecture": _stanza_field(raw_by_name[n], "Architecture"),
                "Filename": _stanza_field(raw_by_name[n], "Filename"),
                "SHA256": _stanza_field(raw_by_name[n], "SHA256"),
                "Depends": _stanza_field(raw_by_name[n], "Depends"),
            } for n in selected
        },
    }
    (out_dir / f"provenance-{arch}.json").write_text(
        json.dumps(provenance, indent=2, sort_keys=True) + "\n")
    return provenance


def verify_pilot_index(arch: str, frozen: Path, live: Path) -> dict:
    conv = load_module("converter_pilot_verify", CONVERTER)

    def best(path: Path) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for p in conv.parse_packages(path):
            name = p["Package"]
            if name not in out or conv.compare_versions(
                    p["Version"], out[name]["Version"]) > 0:
                out[name] = p
        return out

    frozen_by = best(frozen)
    live_by = best(live)
    if not frozen_by:
        raise SystemExit("índice congelado del piloto vacío")
    problems = []
    for name, p in sorted(frozen_by.items()):
        lp = live_by.get(name)
        if lp is None:
            problems.append(f"{name}: ausente del índice vivo")
            continue
        if lp["Version"] != p["Version"]:
            problems.append(
                f"{name}: versión viva {lp['Version']} != congelada "
                f"{p['Version']}")
        if lp["SHA256"] != p["SHA256"]:
            problems.append(
                f"{name}: sha256 vivo {lp['SHA256']} != congelado "
                f"{p['SHA256']}")
    if problems:
        raise SystemExit(
            "índice del piloto no coincide con el índice APT vivo: "
            + "; ".join(problems))
    return {
        "ok": True,
        "arch": arch,
        "frozenIndexSha256": hashlib.sha256(frozen.read_bytes()).hexdigest(),
        "liveIndexSha256": hashlib.sha256(live.read_bytes()).hexdigest(),
        "packages": {n: {"Version": p["Version"], "SHA256": p["SHA256"]}
                      for n, p in sorted(frozen_by.items())},
    }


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
    fr = sub.add_parser("freeze-pilot-index")
    fr.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    fr.add_argument("--index", required=True, type=Path)
    fr.add_argument("--out-dir", required=True, type=Path)
    vp = sub.add_parser("verify-pilot-index")
    vp.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    vp.add_argument("--frozen", required=True, type=Path)
    vp.add_argument("--live", required=True, type=Path)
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
    if args.cmd == "freeze-pilot-index":
        prov = freeze_pilot_index(args.arch, args.index, args.out_dir)
        print(json.dumps({
            "arch": args.arch,
            "packages": sorted(prov["packages"]),
            "frozenIndexSha256": prov["frozenIndexSha256"],
            "sourceIndexSha256": prov["sourceIndexSha256"],
        }, indent=2, sort_keys=True))
        return 0
    if args.cmd == "verify-pilot-index":
        res = verify_pilot_index(args.arch, args.frozen, args.live)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
