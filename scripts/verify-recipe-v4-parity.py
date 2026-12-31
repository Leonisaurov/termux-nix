#!/usr/bin/env python3
"""Verifica paridad real entre las derivaciones Recipe v4 de Python y Nix 2.36.

Para cada paquete del manifiesto:
  - instancia default.nix con el Nix real (`nix-instantiate`);
  - compara builder, args, env, inputDrvs, inputSrcs, name, system, drvPath,
    outPath y el contenido ATerm byte a byte con la reconstrucción Python
    (scripts/gen-flake.py + scripts/termux-recipe-v4.py);
  - compara referencias registradas en Nix (`nix-store --query --references`);
  - escribe un informe JSON con todos los campos comparados.

Uso:
  scripts/verify-recipe-v4-parity.py --packages-json packages.json \
      --toolchain-manifest toolchain.json --arch x86_64 \
      --default-nix default.nix --report parity.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
RECIPE_V4 = ROOT / "scripts" / "termux-recipe-v4.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_aterm(content: str) -> dict:
    tree = ast.parse(content, mode="eval")
    call = tree.body
    if not isinstance(call, ast.Call) or len(call.args) != 7:
        raise SystemExit("ATerm Derive() inválido")
    outputs = ast.literal_eval(call.args[0])
    input_drvs = ast.literal_eval(call.args[1])
    input_srcs = ast.literal_eval(call.args[2])
    system = ast.literal_eval(call.args[3])
    builder = ast.literal_eval(call.args[4])
    args = ast.literal_eval(call.args[5])
    env = dict(ast.literal_eval(call.args[6]))
    return {
        "outputs": [{"name": o[0], "path": o[1], "hashAlgo": o[2],
                      "hash": o[3]} for o in outputs],
        "inputDrvs": {p: list(outs) for p, outs in input_drvs},
        "inputSrcs": [str(p) for p in input_srcs],
        "system": str(system),
        "builder": str(builder),
        "args": [str(a) for a in args],
        "env": {str(k): str(v) for k, v in env.items()},
    }


def run(cmd: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--toolchain-manifest", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    ap.add_argument("--default-nix", required=True, type=Path)
    ap.add_argument("--report", required=True, type=Path)
    ap.add_argument("--store-dir",
                    default="/data/data/com.termux/files/usr/nix/store")
    args = ap.parse_args()

    gen = load_module("gen_flake_parity", GEN_FLAKE)
    system = f"{args.arch}-android"
    toolchain = gen.load_recipe_v4_toolchain(
        args.toolchain_manifest, system)
    packages = json.loads(args.packages_json.read_text())
    drvs = gen.reconstruct(packages, system, toolchain=toolchain)

    def nix_cmd(*cmd: str) -> subprocess.CompletedProcess:
        return run(["nix", *cmd])

    def nix_inst(path: Path, name: str) -> subprocess.CompletedProcess:
        return run(["nix-instantiate", str(path), "-A", name])

    def full_path(p: str) -> str:
        if not isinstance(p, str) or not p:
            return p
        return p if p.startswith("/") else args.store_dir.rstrip("/") + "/" + p

    report = {
        "schema": 1,
        "arch": args.arch,
        "system": system,
        "toolchainId": toolchain["toolchainId"],
        "toolchainDigest": toolchain["toolchainDigest"],
        "recipeVersion": 4,
        "nixVersion": nix_cmd("--version").stdout.strip(),
        "packages": {},
    }
    failures = []
    for name in sorted(packages):
        info = drvs[name]
        pname = packages[name]["pname"]
        inst = nix_inst(args.default_nix, name)
        if inst.returncode != 0:
            raise SystemExit(
                f"nix-instantiate falló para {name}: {inst.stderr}")
        actual_drv = inst.stdout.strip().splitlines()[-1].strip()
        expected_drv = info["published_drv_path"]
        physical_drv = os.path.join(
            args.store_dir, actual_drv.rsplit("/", 1)[-1])
        content_path = Path(physical_drv)
        if not content_path.is_file():
            raise SystemExit(f"falta el .drv materializado: {content_path}")
        actual_content = content_path.read_text()
        expected_content = info["published_drv_content"]
        show = nix_cmd(
            "--extra-experimental-features", "nix-command",
            "derivation", "show", actual_drv)
        if show.returncode != 0:
            raise SystemExit(
                f"nix derivation show falló para {name}: {show.stderr}")
        show_data = json.loads(show.stdout)
        if isinstance(show_data, dict) and isinstance(
                show_data.get("derivations"), dict):
            der_map = show_data["derivations"]
        else:
            der_map = show_data
        if actual_drv in der_map:
            nix_entry = der_map[actual_drv]
        elif len(der_map) == 1:
            nix_entry = next(iter(der_map.values()))
        else:
            raise SystemExit(
                f"nix derivation show sin entrada para {actual_drv} "
                f"(claves={sorted(der_map)[:4]})")
        py_entry = parse_aterm(expected_content)
        py_nix = parse_aterm(actual_content)
        if isinstance(nix_entry.get("inputs"), dict):
            drvs_raw = nix_entry["inputs"].get("drvs") or {}
            nix_input_srcs = [full_path(x) for x in
                               (nix_entry["inputs"].get("srcs") or [])]
        else:
            drvs_raw = nix_entry.get("inputDrvs") or {}
            nix_input_srcs = [full_path(x) for x in
                               (nix_entry.get("inputSrcs") or [])]
        nix_input_drvs = {}
        for path, val in drvs_raw.items():
            key = full_path(path)
            if isinstance(val, dict):
                nix_input_drvs[key] = list(val.get("outputs") or [])
            else:
                nix_input_drvs[key] = list(val)
        nix_outputs = nix_entry.get("outputs") or {}
        raw_out = nix_outputs.get("out")
        if isinstance(raw_out, dict):
            nix_out = full_path(raw_out.get("path", ""))
        elif isinstance(raw_out, str):
            nix_out = full_path(raw_out)
        else:
            nix_out = ""
        refs_proc = run(["nix-store", "--query", "--references",
                          actual_drv])
        if refs_proc.returncode != 0:
            raise SystemExit(
                f"nix-store --query --references falló para {name}: "
                f"{refs_proc.stderr}")
        actual_refs = sorted(
            full_path(line.strip()) for line in refs_proc.stdout.splitlines()
            if line.strip())
        expected_refs = info["published_drv_refs"]
        checks = {
            "builder": nix_entry.get("builder") == py_entry["builder"],
            "args": nix_entry.get("args") == py_entry["args"],
            "env": (nix_entry.get("env") or {}) == py_entry["env"],
            "inputDrvs": nix_input_drvs == py_entry["inputDrvs"],
            "inputSrcs": sorted(nix_input_srcs)
            == sorted(py_entry["inputSrcs"]),
            "name": nix_entry.get("name", py_entry["env"].get("name"))
            == py_entry["env"].get("name"),
            "system": nix_entry.get("system") == system
            == py_entry["system"],
            "drvPath": actual_drv == expected_drv
            and py_nix["outputs"] == py_entry["outputs"],
            "outPath": nix_out == info["out_path"]
            == py_entry["outputs"][0]["path"],
            "atermBytes": actual_content == expected_content,
            "registeredReferences": actual_refs
            == sorted(expected_refs),
        }
        ok = all(checks.values())
        if not ok:
            failures.append(name)
        report["packages"][name] = {
            "ok": ok,
            "checks": checks,
            "drvPath": actual_drv,
            "expectedDrvPath": expected_drv,
            "outPath": nix_out,
            "expectedOutPath": info["out_path"],
            "derivationSha256": hashlib.sha256(
                actual_content.encode()).hexdigest(),
            "expectedDerivationSha256": hashlib.sha256(
                expected_content.encode()).hexdigest(),
            "builder": nix_entry.get("builder"),
            "args": nix_entry.get("args"),
            "env": nix_entry.get("env"),
            "inputDrvs": nix_input_drvs,
            "inputSrcs": sorted(nix_input_srcs),
            "registeredReferences": actual_refs,
            "expectedReferences": sorted(expected_refs),
            "pname": pname,
        }
        print(f"{'PASS' if ok else 'FAIL'}: paridad Nix Recipe v4 "
              f"{name} drv={actual_drv} out={nix_out}")
        if not ok:
            print("  checks=" + json.dumps(
                {k: v for k, v in checks.items() if not v},
                sort_keys=True))
            print("  expectedDrv=" + expected_drv)
            print("  expectedOut=" + info["out_path"])
            print("  builder=" + str(nix_entry.get("builder"))
                  + " pyBuilder=" + py_entry["builder"])
            print("  argsEqual=" + str(
                nix_entry.get("args") == py_entry["args"]))
            if nix_entry.get("args") != py_entry["args"]:
                na = nix_entry.get("args") or []
                pa = py_entry["args"]
                for idx in range(max(len(na), len(pa))):
                    a = na[idx] if idx < len(na) else "<none>"
                    b = pa[idx] if idx < len(pa) else "<none>"
                    if a != b:
                        print(f"  arg[{idx}] nix={a!r}")
                        print(f"  arg[{idx}] py ={b!r}")
                        break
            print("  envEqual=" + str(
                (nix_entry.get("env") or {}) == py_entry["env"]))
            if (nix_entry.get("env") or {}) != py_entry["env"]:
                ne = nix_entry.get("env") or {}
                pe = py_entry["env"]
                for k in sorted(set(ne) | set(pe)):
                    if ne.get(k) != pe.get(k):
                        print(f"  env[{k}] nix={str(ne.get(k))[:200]!r}")
                        print(f"  env[{k}] py ={str(pe.get(k))[:200]!r}")
            print("  inputDrvsEqual=" + str(
                nix_input_drvs == py_entry["inputDrvs"]))
            if nix_input_drvs != py_entry["inputDrvs"]:
                print("  onlyNix=" + json.dumps(
                    sorted(set(nix_input_drvs) - set(py_entry["inputDrvs"])))[:1000])
                print("  onlyPy=" + json.dumps(
                    sorted(set(py_entry["inputDrvs"]) - set(nix_input_drvs)))[:1000])
            print("  inputSrcsEqual=" + str(
                sorted(nix_input_srcs) == sorted(py_entry["inputSrcs"])))
    report["ok"] = not failures
    report["failures"] = failures
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"RESULTADO: {'PASS' if not failures else 'FAIL'} "
          f"(paquetes={len(packages)}, fallos={len(failures)})")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
