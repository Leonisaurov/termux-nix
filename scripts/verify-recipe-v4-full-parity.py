#!/usr/bin/env python3
"""Comparación Nix batcheada de la identidad drvPath/outPath del catálogo v4.

Evalúa el flake expuesto completo con UN proceso Nix por arquitectura
(`nix eval --json path:<flake>#packages.<system> --apply ...`) y compara cada
`drvPath`/`outPath` con `catalog.json`. Para paquetes con envoltorio de
reparación (`meta.repair`), compara el paquete base expuesto en
`checks.<system>` con el catálogo y valida que el envoltorio materializado es
una derivación distinta que referencia la salida base.

Además reconcilia las stanzas crudas del índice APT con los paquetes únicos
seleccionados y conserva los diagnósticos explícitos de versión/conflictos del
resumen del catálogo. La evaluación demuestra paridad de evaluación, NO
instalabilidad completa.

Uso:
  scripts/verify-recipe-v4-full-parity.py --flake-dir DIR --arch x86_64 \
      --catalog-json DIR/catalog.json --catalog-summary summary.json \
      --index Packages --out parity.json
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ParityError(Exception):
    pass


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def load_converter():
    path = ROOT / "scripts" / "termux-apt-to-nix.py"
    spec = importlib.util.spec_from_file_location(
        "termux_apt_to_nix_full_parity", path)
    if spec is None or spec.loader is None:
        raise ParityError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def reconcile_index(index: Path, arch: str, summary: dict | None) -> dict:
    """Explica stanzas crudas vs paquetes únicos seleccionados."""
    conv = load_converter()
    stanzas = conv.parse_packages(index)
    names = [str(s.get("Package", "")) for s in stanzas]
    counts = Counter(names)
    duplicates = {
        name: {
            "stanzas": count,
            "versions": sorted({
                str(s.get("Version", "")) for s in stanzas
                if s.get("Package") == name}),
            "architectures": sorted({
                str(s.get("Architecture", "")) for s in stanzas
                if s.get("Package") == name}),
        }
        for name, count in sorted(counts.items()) if count > 1
    }
    unique_names = set(names)
    result = {
        "aptStanzas": len(stanzas),
        "uniquePackageNames": len(unique_names),
        "duplicateExtraStanzas": len(stanzas) - len(unique_names),
        "duplicates": duplicates,
        "architectures": dict(sorted(Counter(
            str(s.get("Architecture", "")) for s in stanzas).items())),
        "arch": arch,
    }
    if summary:
        inv = summary.get("inventory") or {}
        result["converterSelected"] = inv.get("converterSelected")
        result["exposedPackages"] = inv.get("exposedPackages")
        result["selectedEqualsUniqueNames"] = (
            inv.get("converterSelected") == len(unique_names)
            and inv.get("exposedPackages") == len(unique_names))
        if not result["selectedEqualsUniqueNames"]:
            result["differenceExplanation"] = (
                "diferencia entre stanzas crudas y paquetes únicos; revisar "
                "arquitecturas/conversor")
        else:
            result["differenceExplanation"] = (
                "stanzas crudas = nombres únicos + "
                f"{result['duplicateExtraStanzas']} stanzas duplicadas "
                "(se elige la versión más reciente por paquete)")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--flake-dir", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    ap.add_argument("--catalog-json", required=True, type=Path)
    ap.add_argument("--catalog-summary", type=Path, default=None)
    ap.add_argument("--index", type=Path, default=None)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--raw-out", type=Path, default=None)
    ap.add_argument("--nix", default="nix")
    ap.add_argument("--store-dir",
                    default="/data/data/com.termux/files/usr/nix/store")
    args = ap.parse_args(argv)

    try:
        catalog = json.loads(args.catalog_json.read_text(encoding="utf-8"))
        if not isinstance(catalog, dict):
            raise ParityError("catalog.json no es un objeto")
        packages = catalog.get("packages")
        if not isinstance(packages, dict) or not packages:
            raise ParityError("catalog.json sin packages")
        summary = None
        if args.catalog_summary and args.catalog_summary.is_file():
            summary = json.loads(
                args.catalog_summary.read_text(encoding="utf-8"))
        system = f"{args.arch}-android"
        flake = f"path:{args.flake_dir.resolve()}"
        nix_version = run([args.nix, "--version"])
        if nix_version.returncode != 0:
            raise ParityError(
                f"no se pudo ejecutar {args.nix}: {nix_version.stderr.strip()}")
        # Nix 2.36 "peels" attrsets con outPath/__toString al serializar JSON
        # (printValueAsJSON -> peelToStringOutPath), así que se usan claves
        # `drv`/`out` que no se convierten en cadena.
        apply_expr = (
            'ps: builtins.mapAttrs (n: p: { '
            'drv = p.drvPath; out = p.outPath; '
            '}) ps')
        def eval_attrs(selector: str) -> tuple[dict, list[str]]:
            cmd = [
                args.nix, "--extra-experimental-features",
                "nix-command flakes", "eval", "--json",
                "--apply", apply_expr, f"{flake}#{selector}",
            ]
            proc = run(cmd)
            if proc.returncode != 0:
                raise ParityError(
                    "nix eval batcheado falló (rc=%s): %s"
                    % (proc.returncode, proc.stderr.strip()[-3000:]))
            try:
                data = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                raise ParityError(
                    f"salida JSON de nix eval inválida: {exc}") from exc
            if not isinstance(data, dict):
                raise ParityError("nix eval no devolvió un objeto")
            return data, cmd
        eval_packages, cmd_packages = eval_attrs(f"packages.{system}")
        eval_checks, cmd_checks = eval_attrs(f"checks.{system}")
        evaluated = {"packages": eval_packages, "checks": eval_checks}
        commands = [cmd_packages, cmd_checks]

        mismatches = []
        missing = []
        repair_wrappers = {}
        matched = 0
        drv_content_checked = 0
        sample_eval = {
            k: {"type": type(eval_packages[k]).__name__,
                "value": str(eval_packages[k])[:200]}
            for k in sorted(eval_packages)[:3]
        }
        for attr in sorted(packages):
            pkg = packages[attr]
            if not isinstance(pkg, dict):
                raise ParityError(f"entrada de catálogo inválida: {attr}")
            expected_drv = str(pkg.get("drvPath") or "")
            expected_out = str(pkg.get("outPath") or "")
            expected_content = str(pkg.get("drvContent") or "")
            repair = (pkg.get("meta") or {}).get("repair")
            got = eval_packages.get(attr)
            if not isinstance(got, dict):
                missing.append(attr)
                continue
            if repair:
                base = eval_checks.get(attr)
                if not isinstance(base, dict):
                    missing.append(f"{attr} (check base)")
                    continue
                if base.get("drv") != expected_drv \
                        or base.get("out") != expected_out:
                    mismatches.append({
                        "attr": attr, "kind": "repair-base",
                        "expectedDrvPath": expected_drv,
                        "actualDrvPath": base.get("drv"),
                        "expectedOutPath": expected_out,
                        "actualOutPath": base.get("out"),
                    })
                wrapper_drv = str(got.get("drv") or "")
                wrapper_out = str(got.get("out") or "")
                wrapper_ok = (
                    wrapper_drv != expected_drv
                    and wrapper_out != expected_out
                    and len(wrapper_drv) > 0
                )
                repair_wrappers[attr] = {
                    "baseDrvPath": expected_drv,
                    "baseOutPath": expected_out,
                    "wrapperDrvPath": wrapper_drv,
                    "wrapperOutPath": wrapper_out,
                    "wrapperDiffersFromBase": wrapper_ok,
                }
                if not wrapper_ok:
                    mismatches.append({
                        "attr": attr, "kind": "repair-wrapper",
                        "actualDrvPath": wrapper_drv,
                        "actualOutPath": wrapper_out,
                    })
                else:
                    matched += 1
                # El .drv base materializado debe ser byte a byte el del catálogo.
                base_drv_file = Path(args.store_dir) / Path(
                    expected_drv).name
                if not base_drv_file.is_file():
                    mismatches.append({
                        "attr": attr, "kind": "base-drv-missing",
                        "path": str(base_drv_file),
                    })
                else:
                    actual_content = base_drv_file.read_text(
                        encoding="utf-8", errors="replace")
                    if actual_content != expected_content:
                        mismatches.append({
                            "attr": attr, "kind": "base-drv-content",
                            "sha256": sha256_text(actual_content),
                            "expectedSha256": sha256_text(expected_content),
                        })
                    else:
                        drv_content_checked += 1
                continue
            if got.get("drv") != expected_drv \
                    or got.get("out") != expected_out:
                mismatches.append({
                    "attr": attr, "kind": "package",
                    "expectedDrvPath": expected_drv,
                    "actualDrvPath": got.get("drv"),
                    "expectedOutPath": expected_out,
                    "actualOutPath": got.get("out"),
                })
                continue
            drv_file = Path(args.store_dir) / Path(expected_drv).name
            if not drv_file.is_file():
                mismatches.append({
                    "attr": attr, "kind": "drv-missing",
                    "path": str(drv_file),
                })
                continue
            actual_content = drv_file.read_text(
                encoding="utf-8", errors="replace")
            if actual_content != expected_content:
                mismatches.append({
                    "attr": attr, "kind": "drv-content",
                    "sha256": sha256_text(actual_content),
                    "expectedSha256": sha256_text(expected_content),
                })
                continue
            drv_content_checked += 1
            matched += 1

        extra_attrs = sorted(set(eval_packages) - set(packages))
        allowed_aliases = set()
        if "bashInteractive" in extra_attrs \
                and eval_packages.get("bashInteractive") \
                == eval_packages.get("bash"):
            allowed_aliases.add("bashInteractive")
        unexpected_attrs = sorted(set(extra_attrs) - allowed_aliases)
        if unexpected_attrs:
            mismatches.append({
                "kind": "extra-packages", "attrs": unexpected_attrs})

        reconciliation = (
            reconcile_index(args.index, args.arch, summary)
            if args.index and args.index.is_file() else None)
        if reconciliation and summary:
            if not reconciliation.get("selectedEqualsUniqueNames"):
                mismatches.append({
                    "kind": "inventory-reconciliation",
                    "aptStanzas": reconciliation.get("aptStanzas"),
                    "uniquePackageNames": reconciliation.get("uniquePackageNames"),
                    "exposedPackages": reconciliation.get("exposedPackages"),
                })
        explicit = {}
        if summary:
            explicit = summary.get("explicitFailureReasons") or {}
        eval_json_sha = hashlib.sha256(
            json.dumps(evaluated, sort_keys=True,
                       separators=(",", ":")).encode()).hexdigest()
        report = {
            "schema": 1,
            "kind": "termux-nix-recipe-v4-full-nix-eval-parity",
            "arch": args.arch,
            "system": system,
            "nixVersion": nix_version.stdout.strip(),
            "evaluationProcesses": len(commands),
            "commands": commands,
            "catalogPackages": len(packages),
            "evaluatedPackages": len(eval_packages),
            "matchedPackages": matched,
            "drvContentChecked": drv_content_checked,
            "missing": sorted(missing),
            "mismatches": mismatches,
            "repairWrappers": repair_wrappers,
            "evalSample": sample_eval,
            "allowedAliases": sorted(allowed_aliases),
            "evaluatedJsonSha256": eval_json_sha,
            "reconciliation": reconciliation,
            "explicitFailureReasons": {
                "versionViolations": explicit.get("versionViolations", []),
                "closureConflicts": explicit.get("closureConflicts", []),
                "converterUnresolved": explicit.get("converterUnresolved", []),
                "missingDependencies": explicit.get("missingDependencies", []),
            },
            "installabilityClaimed": False,
            "note": (
                "La paridad de evaluación demuestra drvPath/outPath del "
                "inventario expuesto; no demuestra instalabilidad completa."),
            "ok": not missing and not mismatches,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        if args.raw_out:
            args.raw_out.write_text(
                json.dumps(evaluated, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        print(
            f"PARIDAD NIX COMPLETA ({args.arch}): "
            f"catalogo={len(packages)} evaluados={len(eval_packages)} "
            f"coincidentes={matched} wrappers={len(repair_wrappers)} "
            f"fallos={len(mismatches) + len(missing)} "
            f"muestra={json.dumps(sample_eval, sort_keys=True)}")
        if not report["ok"]:
            for item in mismatches[:20]:
                print("  MISMATCH " + json.dumps(item, sort_keys=True))
            for item in sorted(missing)[:20]:
                print(f"  MISSING {item}")
            return 1
        return 0
    except ParityError as exc:
        print(f"verify-recipe-v4-full-parity: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"verify-recipe-v4-full-parity: error de sistema: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
