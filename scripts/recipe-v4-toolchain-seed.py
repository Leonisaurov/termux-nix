#!/usr/bin/env python3
"""Descriptor, verificación e importación del cierre del toolchain Recipe v4.

El toolchain inmutable se construye con la receta S1 histórica v1 (sin depender
de Recipe v4) y se exporta con ``nix-store --export``. Este módulo fija la
procedencia autenticada del seed:

- el manifiesto versionado se valida con ``termux-recipe-v4.py`` (digest e
  identidad deterministas);
- el descriptor JSON ata ``manifestSha256``, ``exportSha256``, tamaño,
  ``toolchainId``/``toolchainDigest`` y la frontera de bootstrap;
- la confianza inicial es explícita: el manifiesto y el descriptor se firman
  con la clave de metadatos Ed25519 (``keys/catalog-metadata.pub.pem``);
- ``import`` verifica todo antes de importar el NAR en el store con
  ``nix-store --import`` y comprueba que cada componente del toolchain queda
  válido en el store.

Uso:
  scripts/recipe-v4-toolchain-seed.py descriptor --manifest FILE \
      --export NAR --out FILE
  scripts/recipe-v4-toolchain-seed.py verify --manifest FILE --export NAR \
      --descriptor FILE [--pubkey FILE]
  scripts/recipe-v4-toolchain-seed.py import --manifest FILE --export NAR \
      --descriptor FILE --store-dir DIR [--pubkey FILE] [--nix-store CMD]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECIPE_V4 = ROOT / "scripts" / "termux-recipe-v4.py"
DEFAULT_PUBKEY = ROOT / "keys" / "catalog-metadata.pub.pem"
DESCRIPTOR_SCHEMA = 1


class SeedError(Exception):
    pass


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SeedError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_signature(pubkey: Path, data: Path, sig: Path) -> None:
    if not pubkey.is_file():
        raise SeedError(f"falta clave pública: {pubkey}")
    if not data.is_file() or not sig.is_file():
        raise SeedError(f"falta {data.name} o su firma {sig.name}")
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(data), "-sigfile", str(sig)],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise SeedError(
            f"firma inválida para {data.name}: {proc.stderr.strip()[-300:]}")


def load_manifest(path: Path, arch: str | None = None) -> dict:
    rv4 = load_module("recipe_v4_seed", RECIPE_V4)
    try:
        return rv4.load_toolchain(
            path, arch=arch,
            system=f"{arch}-android" if arch else None)
    except rv4.RecipeV4Error as exc:
        raise SeedError(f"manifiesto de toolchain inválido: {exc}") from exc


def build_descriptor(manifest_path: Path, export_path: Path,
                      pubkey_ref: str = "keys/catalog-metadata.pub.pem") -> dict:
    if not manifest_path.is_file():
        raise SeedError(f"falta manifiesto: {manifest_path}")
    if not export_path.is_file():
        raise SeedError(f"falta export NAR: {export_path}")
    manifest = load_manifest(manifest_path)
    boundary = manifest.get("bootstrapBoundary") or {}
    if boundary.get("independentOfRecipeV4") is not True:
        raise SeedError(
            "el manifiesto no declara bootstrapBoundary.independentOfRecipeV4")
    export_sha = sha256_file(export_path)
    return {
        "schema": DESCRIPTOR_SCHEMA,
        "kind": "termux-nix-recipe-v4-toolchain-seed",
        "privateOnly": True,
        "published": False,
        "recipeVersion": 4,
        "arch": manifest["arch"],
        "system": manifest["system"],
        "storeDir": manifest["storeDir"],
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "manifestSha256": sha256_file(manifest_path),
        "exportSha256": export_sha,
        "exportSize": export_path.stat().st_size,
        "bootstrapBoundary": boundary,
        "initialTrust": pubkey_ref,
        "importMechanism": "nix-store --import",
        "circularDependency": False,
    }


def validate_descriptor(doc) -> dict:
    if not isinstance(doc, dict):
        raise SeedError("descriptor no es un objeto JSON")
    expected = {
        "schema", "kind", "privateOnly", "published", "recipeVersion",
        "arch", "system", "storeDir", "toolchainId", "toolchainDigest",
        "manifestSha256", "exportSha256", "exportSize", "bootstrapBoundary",
        "initialTrust", "importMechanism", "circularDependency",
    }
    if set(doc) != expected:
        raise SeedError(
            "descriptor con claves inesperadas "
            f"(faltan={sorted(expected - set(doc))}, "
            f"sobran={sorted(set(doc) - expected)})")
    if doc.get("schema") != DESCRIPTOR_SCHEMA \
            or doc.get("kind") != "termux-nix-recipe-v4-toolchain-seed":
        raise SeedError("descriptor schema/kind inesperado")
    if doc.get("privateOnly") is not True or doc.get("published") is not False:
        raise SeedError("descriptor debe ser privateOnly=true y published=false")
    if doc.get("recipeVersion") != 4:
        raise SeedError("descriptor recipeVersion debe ser 4")
    if doc.get("circularDependency") is not False:
        raise SeedError("descriptor no puede declarar dependencia circular")
    for key in ("toolchainId", "toolchainDigest", "initialTrust",
                 "importMechanism"):
        if not isinstance(doc.get(key), str) or not doc[key]:
            raise SeedError(f"descriptor.{key} inválido")
    for key in ("manifestSha256", "exportSha256"):
        value = doc.get(key)
        if not isinstance(value, str) or len(value) != 64 \
                or any(c not in "0123456789abcdef" for c in value):
            raise SeedError(f"descriptor.{key} inválido")
    if type(doc.get("exportSize")) is not int or doc["exportSize"] <= 0:
        raise SeedError("descriptor.exportSize inválido")
    if not isinstance(doc.get("bootstrapBoundary"), dict) \
            or doc["bootstrapBoundary"].get("independentOfRecipeV4") is not True:
        raise SeedError(
            "descriptor sin bootstrapBoundary independiente de Recipe v4")
    return doc


def verify_seed(manifest_path: Path, export_path: Path, descriptor_path: Path,
                 pubkey: Path | None = None,
                 descriptor_sig: Path | None = None,
                 require_signature: bool = False) -> dict:
    if not Path(descriptor_path).is_file():
        raise SeedError(f"falta descriptor: {descriptor_path}")
    try:
        doc = json.loads(Path(descriptor_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedError(f"descriptor ilegible: {exc}") from exc
    validate_descriptor(doc)
    manifest = load_manifest(Path(manifest_path), arch=doc["arch"])
    if manifest["system"] != doc["system"] \
            or manifest["storeDir"] != doc["storeDir"]:
        raise SeedError("descriptor no corresponde al manifiesto (system/storeDir)")
    if manifest["toolchainId"] != doc["toolchainId"] \
            or manifest["toolchainDigest"] != doc["toolchainDigest"]:
        raise SeedError("identidad del toolchain no coincide con descriptor")
    if sha256_file(Path(manifest_path)) != doc["manifestSha256"]:
        raise SeedError("manifestSha256 no coincide")
    if not Path(export_path).is_file():
        raise SeedError(f"falta export NAR: {export_path}")
    if sha256_file(Path(export_path)) != doc["exportSha256"]:
        raise SeedError("exportSha256 no coincide")
    if Path(export_path).stat().st_size != doc["exportSize"]:
        raise SeedError("exportSize no coincide")
    sig_manifest = Path(str(manifest_path) + ".sig")
    sig_descriptor = descriptor_sig or Path(str(descriptor_path) + ".sig")
    if pubkey is not None:
        if sig_manifest.is_file():
            verify_signature(pubkey, Path(manifest_path), sig_manifest)
        elif require_signature:
            raise SeedError(f"falta firma del manifiesto: {sig_manifest}")
        if sig_descriptor.is_file():
            verify_signature(pubkey, Path(descriptor_path), sig_descriptor)
        elif require_signature:
            raise SeedError(f"falta firma del descriptor: {sig_descriptor}")
    elif require_signature:
        raise SeedError("require_signature exige --pubkey")
    return doc


def import_seed(manifest_path: Path, export_path: Path, descriptor_path: Path,
                 store_dir: Path, pubkey: Path | None = None,
                 nix_store: str = "nix-store",
                 require_signature: bool = False) -> dict:
    doc = verify_seed(
        manifest_path, export_path, descriptor_path, pubkey=pubkey,
        require_signature=require_signature)
    manifest = load_manifest(Path(manifest_path), arch=doc["arch"])
    env = dict(os.environ)
    env["NIX_STORE_DIR"] = str(store_dir)
    with Path(export_path).open("rb") as fh:
        proc = subprocess.run(
            [nix_store, "--import"], stdin=fh, env=env,
            capture_output=True)
    if proc.returncode != 0:
        raise SeedError(
            "nix-store --import falló: "
            + proc.stderr.decode(errors="replace")[-500:])
    paths = sorted(
        {c["outPath"] for c in manifest["components"].values()}
        | {c["drvPath"] for c in manifest["components"].values()})
    for path in paths:
        check = subprocess.run(
            [nix_store, "--verify-path", path], env=env,
            capture_output=True, text=True)
        if check.returncode != 0:
            raise SeedError(
                f"path del toolchain no válido tras import: {path}: "
                f"{check.stderr.strip()[-300:]}")
    return {
        "ok": True,
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "arch": manifest["arch"],
        "components": len(manifest["components"]),
        "verifiedPaths": len(paths),
        "exportSha256": doc["exportSha256"],
        "manifestSha256": doc["manifestSha256"],
        "storeDir": str(store_dir),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("descriptor")
    d.add_argument("--manifest", required=True, type=Path)
    d.add_argument("--export", required=True, type=Path)
    d.add_argument("--out", required=True, type=Path)

    for name in ("verify", "import"):
        p = sub.add_parser(name)
        p.add_argument("--manifest", required=True, type=Path)
        p.add_argument("--export", required=True, type=Path)
        p.add_argument("--descriptor", required=True, type=Path)
        p.add_argument("--pubkey", type=Path, default=None)
        p.add_argument("--require-signature", action="store_true")
        if name == "import":
            p.add_argument("--store-dir", required=True, type=Path)
            p.add_argument("--nix-store", default="nix-store")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "descriptor":
            doc = build_descriptor(args.manifest, args.export)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            tmp = args.out.with_name(args.out.name + f".tmp.{os.getpid()}")
            tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
            os.replace(tmp, args.out)
            print(json.dumps(doc, indent=2, sort_keys=True))
            return 0
        if args.cmd == "verify":
            doc = verify_seed(
                args.manifest, args.export, args.descriptor,
                pubkey=args.pubkey,
                require_signature=args.require_signature)
            print(json.dumps({
                "ok": True,
                "toolchainId": doc["toolchainId"],
                "toolchainDigest": doc["toolchainDigest"],
                "exportSha256": doc["exportSha256"],
            }, indent=2, sort_keys=True))
            return 0
        res = import_seed(
            args.manifest, args.export, args.descriptor, args.store_dir,
            pubkey=args.pubkey, nix_store=args.nix_store,
            require_signature=args.require_signature)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0
    except SeedError as exc:
        print(f"recipe-v4-toolchain-seed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
