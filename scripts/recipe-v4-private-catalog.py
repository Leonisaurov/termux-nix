#!/usr/bin/env python3
"""Cierre firmado y verificado del catálogo privado Recipe v4.

Ordena la generación/signatura exactamente como la consumen las rutas de
producción:

1. firma el catálogo (`catalog.tsv`), el flake (`termux-flake.tar.gz`) y los
   artefactos del toolchain (`recipe-v4-toolchain.json`, `toolchain-export.nar`,
   `recipe-v4-toolchain-seed.json`);
2. construye `snapshot.json` con el conjunto COMPLETO de componentes
   obligatorios (los ficheros y sus `.sig`) y calcula su identidad canónica;
3. firma el snapshot ya completado;
4. ata la identidad del toolchain y el seed autenticado a la misma generación;
5. genera y verifica `candidate-info.json` schema 2;
6. verifica el artefacto con los consumidores reales: `snapshot_check()` de
   `scripts/termux-nix`, `scripts/candidate-provenance.py` y la verificación
   del seed del toolchain.

Subcomandos:
  finalize --arch A --out-dir DIR --key-file KEY --pubkey PUB [opciones]
  verify   --arch A --out-dir DIR --pubkey PUB [opciones]
  snapshot-id --arch A --out-dir DIR
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_GENERATION_COMPONENTS = (
    "catalog.tsv", "catalog.tsv.sig",
    "termux-flake.tar.gz", "termux-flake.tar.gz.sig",
)
SIGNED_GENERATION_FILES = (
    "catalog.tsv", "termux-flake.tar.gz",
)
OPTIONAL_TOOLCHAIN_FILES = (
    "recipe-v4-toolchain.json", "toolchain-export.nar",
    "recipe-v4-toolchain-seed.json",
)
DEFAULT_PUBKEY = ROOT / "keys" / "catalog-metadata.pub.pem"


class PrivateCatalogError(Exception):
    pass


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PrivateCatalogError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def component_entry(path: Path) -> dict:
    return {"sha256": sha256_file(path), "size": path.stat().st_size}


def canonical_snapshot_id(arch: str, components: dict) -> str:
    canonical = {
        "arch": arch,
        "components": {
            key: {"sha256": value.get("sha256"), "size": value.get("size")}
            for key, value in sorted(components.items())
        },
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True,
                   separators=(",", ":")).encode()).hexdigest()


def sign_files(key_file: Path, files: list[Path], repo_root: Path = ROOT) -> None:
    if not key_file.is_file():
        raise PrivateCatalogError(f"falta clave privada: {key_file}")
    script = repo_root / "scripts" / "sign-metadata.sh"
    missing = [str(p) for p in files if not p.is_file()]
    if missing:
        raise PrivateCatalogError(f"no existen ficheros a firmar: {missing}")
    proc = subprocess.run(
        ["bash", str(script), str(key_file), *[str(p) for p in files]],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise PrivateCatalogError(
            f"sign-metadata.sh falló: {proc.stdout}\n{proc.stderr}")


def verify_signature(pubkey: Path, data: Path, sig: Path) -> None:
    if not pubkey.is_file():
        raise PrivateCatalogError(f"falta clave pública: {pubkey}")
    if not data.is_file():
        raise PrivateCatalogError(f"falta fichero firmado: {data}")
    if not sig.is_file():
        raise PrivateCatalogError(f"falta firma: {sig}")
    if data.stat().st_size == 0:
        if sig.stat().st_size != 0:
            raise PrivateCatalogError(f"firma no vacía para fichero vacío: {sig}")
        return
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(data), "-sigfile", str(sig)],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise PrivateCatalogError(
            f"firma inválida para {data.name}: {proc.stderr.strip()[-300:]}")


def production_snapshot_check(out_dir: Path, arch: str,
                               repo_root: Path = ROOT) -> str:
    """Ejecuta la función `snapshot_check()` real de scripts/termux-nix."""
    src = repo_root / "scripts" / "termux-nix"
    text = src.read_text(encoding="utf-8")
    marker = "\nmain() {"
    if marker not in text:
        raise PrivateCatalogError(
            f"no se encontró main() en {src}")
    body = text[:text.index(marker)]
    with tempfile.NamedTemporaryFile(
            "w", prefix="termux-nix-snapshot-check-", suffix=".sh",
            delete=False, encoding="utf-8") as fh:
        fh.write(body)
        fh.write('\nsnapshot_check "$1" "$2"\n')
        helper = Path(fh.name)
    try:
        proc = subprocess.run(
            ["bash", str(helper), str(out_dir), arch],
            capture_output=True, text=True)
    finally:
        helper.unlink(missing_ok=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise PrivateCatalogError(
            f"snapshot_check() de termux-nix rechazó el snapshot: {detail}")
    return proc.stdout.strip()


def _load_catalog(out_dir: Path) -> dict:
    path = out_dir / "flake" / "catalog.json"
    if not path.is_file():
        raise PrivateCatalogError(f"falta {path}")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrivateCatalogError(f"catalog.json ilegible: {exc}") from exc
    if not isinstance(doc, dict):
        raise PrivateCatalogError("catalog.json no es un objeto")
    return doc


def _load_manifest(manifest_path: Path, arch: str) -> dict:
    rv4 = load_module("recipe_v4_private_manifest",
                       ROOT / "scripts" / "termux-recipe-v4.py")
    try:
        return rv4.load_toolchain(
            manifest_path, arch=arch, system=f"{arch}-android")
    except Exception as exc:
        raise PrivateCatalogError(f"manifiesto de toolchain inválido: {exc}") from exc


def build_snapshot(out_dir: Path, arch: str, generated: str,
                    catalog_id: str, manifest: dict) -> dict:
    components = {}
    for name in REQUIRED_GENERATION_COMPONENTS:
        path = out_dir / name
        if not path.is_file():
            raise PrivateCatalogError(
                f"falta componente obligatorio para el snapshot: {name}")
        components[name] = component_entry(path)
    sid = canonical_snapshot_id(arch, components)
    snap = {
        "schema": 1,
        "arch": arch,
        "snapshot": sid,
        "generated": generated,
        "components": components,
        "catalogId": catalog_id,
        "recipeVersion": 4,
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "privateOnly": True,
        "published": False,
    }
    (out_dir / "snapshot.json").write_text(
        json.dumps(snap, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return snap


def _toolchain_block(out_dir: Path, manifest_path: Path,
                      export_path: Path, seed_path: Path | None) -> dict:
    seed_mod = load_module(
        "recipe_v4_private_seed",
        ROOT / "scripts" / "recipe-v4-toolchain-seed.py")
    export_path = export_path if export_path.is_file() else out_dir / "toolchain-export.nar"
    manifest_path = manifest_path if manifest_path.is_file() else out_dir / "recipe-v4-toolchain.json"
    if not manifest_path.is_file() or not export_path.is_file():
        raise PrivateCatalogError(
            "faltan recipe-v4-toolchain.json o toolchain-export.nar para atar "
            "el toolchain a la generación")
    desc = seed_mod.build_descriptor(manifest_path, export_path)
    if seed_path is not None and seed_path.is_file():
        seed_doc = seed_mod.verify_seed(
            manifest_path, export_path, seed_path, pubkey=None)
        for key in ("toolchainId", "toolchainDigest", "manifestSha256",
                     "exportSha256", "exportSize"):
            if seed_doc.get(key) != desc.get(key):
                raise PrivateCatalogError(
                    f"seed del toolchain no coincide con manifiesto/export en {key}")
    return {
        "required": True,
        "recipeVersion": 4,
        "toolchainId": desc["toolchainId"],
        "toolchainDigest": desc["toolchainDigest"],
        "manifestSha256": desc["manifestSha256"],
        "exportSha256": desc["exportSha256"],
        "exportSize": desc["exportSize"],
        "initialTrust": desc["initialTrust"],
        "importMechanism": desc["importMechanism"],
    }


def _update_summary(out_dir: Path, snap: dict, info: dict) -> None:
    summary_path = out_dir / "catalog-summary.json"
    if not summary_path.is_file():
        return
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["snapshotId"] = snap["snapshot"]
    summary["snapshotComponents"] = sorted(snap["components"])
    summary["snapshotSigned"] = True
    summary["candidateInfo"] = {
        "schema": info["schema"],
        "snapshot": info["snapshot"],
        "catalogId": info["flake"]["catalog_id"],
        "toolchainRequired": info["toolchain"]["required"],
        "toolchainId": info["toolchain"]["toolchainId"],
        "toolchainDigest": info["toolchain"]["toolchainDigest"],
        "signed": True,
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def verify_artifact(
    *,
    out_dir: Path,
    arch: str,
    pubkey: Path,
    repo_root: Path = ROOT,
    expected_commit: str | None = None,
    require_seed: bool = True,
) -> dict:
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        raise PrivateCatalogError(f"no existe el directorio: {out_dir}")
    if not pubkey.is_file():
        raise PrivateCatalogError(f"falta clave pública: {pubkey}")
    snap_path = out_dir / "snapshot.json"
    if not snap_path.is_file():
        raise PrivateCatalogError(f"falta {snap_path}")
    try:
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrivateCatalogError(f"snapshot.json ilegible: {exc}") from exc
    if not isinstance(snap, dict):
        raise PrivateCatalogError("snapshot.json no es un objeto")

    # 1. Firmas del conjunto completo.
    for name in SIGNED_GENERATION_FILES:
        verify_signature(pubkey, out_dir / name, out_dir / f"{name}.sig")
    verify_signature(pubkey, snap_path, out_dir / "snapshot.json.sig")
    for name in OPTIONAL_TOOLCHAIN_FILES:
        p = out_dir / name
        if p.is_file() or name != "recipe-v4-toolchain-seed.json":
            verify_signature(pubkey, p, out_dir / f"{name}.sig")

    # 2. Consumidor de producción: snapshot_check() de termux-nix.
    checked_id = production_snapshot_check(out_dir, arch, repo_root)
    if checked_id != snap.get("snapshot"):
        raise PrivateCatalogError(
            f"snapshot_check devolvió {checked_id!r} != {snap.get('snapshot')!r}")

    # 3. Metadatos Recipe v4 obligatorios y coherencia con el toolchain.
    manifest_path = out_dir / "recipe-v4-toolchain.json"
    export_path = out_dir / "toolchain-export.nar"
    seed_path = out_dir / "recipe-v4-toolchain-seed.json"
    manifest = _load_manifest(manifest_path, arch)
    catalog = _load_catalog(out_dir)
    contract = catalog.get("recipeV4Contract")
    if not isinstance(contract, dict) or not contract:
        raise PrivateCatalogError("catalog.json sin recipeV4Contract (v4 obligatorio)")
    if contract.get("toolchainId") != manifest["toolchainId"] \
            or contract.get("toolchainDigest") != manifest["toolchainDigest"]:
        raise PrivateCatalogError(
            "recipeV4Contract no coincide con el manifiesto del toolchain")
    if snap.get("recipeVersion") != 4 \
            or snap.get("toolchainId") != manifest["toolchainId"] \
            or snap.get("toolchainDigest") != manifest["toolchainDigest"]:
        raise PrivateCatalogError(
            "snapshot no ata la identidad Recipe v4/toolchain esperada")
    if snap.get("catalogId") != (catalog.get("provenance") or {}).get("catalogId"):
        raise PrivateCatalogError(
            "catalogId del snapshot no coincide con catalog.json")
    packages = catalog.get("packages") or {}
    if not packages:
        raise PrivateCatalogError("catalog.json sin packages")
    missing_meta = []
    for attr, pkg in sorted(packages.items()):
        if not isinstance(pkg, dict):
            missing_meta.append(f"{attr}: entrada inválida")
            continue
        if pkg.get("recipeVersion") != 4:
            missing_meta.append(f"{attr}: recipeVersion={pkg.get('recipeVersion')!r}")
        if pkg.get("toolchainId") != manifest["toolchainId"]:
            missing_meta.append(f"{attr}: toolchainId ausente/inesperado")
        if pkg.get("toolchainDigest") != manifest["toolchainDigest"]:
            missing_meta.append(f"{attr}: toolchainDigest ausente/inesperado")
    if missing_meta:
        raise PrivateCatalogError(
            "paquetes sin metadata v4 obligatoria: " + ", ".join(missing_meta[:5]))

    # 4. Seed autenticado del toolchain.
    seed_mod = load_module(
        "recipe_v4_private_seed_verify",
        ROOT / "scripts" / "recipe-v4-toolchain-seed.py")
    if seed_path.is_file():
        seed_doc = seed_mod.verify_seed(
            manifest_path, export_path, seed_path,
            pubkey=pubkey, require_signature=True)
        if seed_doc["toolchainId"] != manifest["toolchainId"] \
                or seed_doc["toolchainDigest"] != manifest["toolchainDigest"]:
            raise PrivateCatalogError(
                "seed del toolchain no coincide con el manifiesto")
    elif require_seed:
        raise PrivateCatalogError(
            "falta recipe-v4-toolchain-seed.json (obligatorio con Recipe v4)")

    # 5. Procedencia del candidato (schema 2) y firmas de su conjunto.
    prov = load_module(
        "recipe_v4_private_provenance",
        ROOT / "scripts" / "candidate-provenance.py")
    info_path = out_dir / "candidate-info.json"
    info_sig = out_dir / "candidate-info.json.sig"
    if not info_path.is_file():
        raise PrivateCatalogError(f"falta {info_path}")
    try:
        info = prov.verify_candidate(
            candidate_info=info_path, sig=info_sig, pubkey=pubkey,
            fixture_dir=out_dir, flake_dir=out_dir / "flake",
            repo_root=repo_root, expected_commit=expected_commit)
    except Exception as exc:
        raise PrivateCatalogError(
            f"candidate-provenance rechazó el artefacto: {exc}") from exc
    if info.get("snapshot") != snap.get("snapshot"):
        raise PrivateCatalogError("candidate-info.snapshot != snapshot.json")
    tc = info.get("toolchain") or {}
    if tc.get("required") is not True \
            or tc.get("toolchainId") != manifest["toolchainId"] \
            or tc.get("toolchainDigest") != manifest["toolchainDigest"]:
        raise PrivateCatalogError(
            "candidate-info.toolchain no coincide con el manifiesto")
    verify_signature(pubkey, info_path, info_sig)

    return {
        "ok": True,
        "arch": arch,
        "snapshot": snap["snapshot"],
        "catalogId": snap["catalogId"],
        "toolchainId": manifest["toolchainId"],
        "toolchainDigest": manifest["toolchainDigest"],
        "components": sorted(snap["components"]),
        "candidateInfoSchema": info.get("schema"),
        "consumerSnapshotCheck": "contract-snapshot_check",
        "candidateProvenance": "ok",
    }


def cmd_finalize(args) -> int:
    out_dir = args.out_dir.resolve()
    pubkey = args.pubkey or DEFAULT_PUBKEY
    manifest_path = args.toolchain_manifest or (
        out_dir / "recipe-v4-toolchain.json")
    export_path = args.toolchain_export or (
        out_dir / "toolchain-export.nar")
    seed_path = args.toolchain_seed or (
        out_dir / "recipe-v4-toolchain-seed.json")

    # 1. Firmar catálogo, flake y toolchain ANTES de construir el snapshot.
    to_sign = [out_dir / name for name in SIGNED_GENERATION_FILES]
    for name in OPTIONAL_TOOLCHAIN_FILES:
        p = out_dir / name
        if p.is_file():
            to_sign.append(p)
    if manifest_path.is_file() and manifest_path not in to_sign:
        to_sign.append(manifest_path)
    if export_path.is_file() and export_path not in to_sign:
        to_sign.append(export_path)
    if seed_path.is_file() and seed_path not in to_sign:
        to_sign.append(seed_path)
    sign_files(args.key_file, to_sign, ROOT)

    # 2. Verificar las firmas antes de fijar el snapshot.
    for p in to_sign:
        verify_signature(pubkey, p, Path(str(p) + ".sig"))

    manifest = _load_manifest(manifest_path, args.arch)
    catalog = _load_catalog(out_dir)
    catalog_id = (catalog.get("provenance") or {}).get("catalogId", "")
    if not isinstance(catalog_id, str) or len(catalog_id) != 64:
        raise PrivateCatalogError("catalog.json sin provenance.catalogId válido")
    generated = args.generated
    if not generated and (out_dir / "catalog-summary.json").is_file():
        generated = json.loads(
            (out_dir / "catalog-summary.json").read_text()).get("generated", "")
    if not generated:
        cat_gen = _load_catalog(out_dir).get("generated")
        if cat_gen:
            generated = cat_gen
    if not generated:
        raise PrivateCatalogError("falta --generated o catalog-summary.json")

    # 3. Construir snapshot con el conjunto completo, calcular id y firmarlo.
    snap = build_snapshot(out_dir, args.arch, generated, catalog_id, manifest)

    # 4. Firmar el snapshot ya completado.
    sign_files(args.key_file, [out_dir / "snapshot.json"], ROOT)
    verify_signature(pubkey, out_dir / "snapshot.json",
                      out_dir / "snapshot.json.sig")

    # 5. Generar candidate-info schema 2 con el toolchain atado.
    prov = load_module(
        "recipe_v4_private_provenance_build",
        ROOT / "scripts" / "candidate-provenance.py")
    source_tp = prov.source_termuxpkgs_hash(ROOT)
    toolchain_block = _toolchain_block(out_dir, manifest_path, export_path,
                                        seed_path)
    all_comps = {
        name: component_entry(out_dir / name)
        for name in REQUIRED_GENERATION_COMPONENTS
    }
    for name in ("snapshot.json", "snapshot.json.sig"):
        all_comps[name] = component_entry(out_dir / name)
    source_commit = args.source_commit
    if not source_commit:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True, text=True)
        source_commit = proc.stdout.strip() if proc.returncode == 0 else ""
    source_ref = args.source_ref
    if not source_ref:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "describe", "--tags", "--always",
             "--dirty"], capture_output=True, text=True)
        source_ref = proc.stdout.strip() if proc.returncode == 0 else ""
    info = prov.build_info(
        arch=args.arch, source_commit=source_commit,
        source_ref=source_ref, source_tp_hash=source_tp,
        flake_dir=out_dir / "flake", snapshot=snap, components=all_comps,
        base={"snapshot": "", "generated": "", "catalog_sha256": "",
              "flake_sha256": "", "termuxpkgs_sha256": ""},
        created=generated, toolchain=toolchain_block)
    info_path = out_dir / "candidate-info.json"
    info_path.write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    sign_files(args.key_file, [info_path], ROOT)
    _update_summary(out_dir, snap, info)

    # 6. Verificación con consumidores de producción.
    result = verify_artifact(
        out_dir=out_dir, arch=args.arch, pubkey=pubkey, repo_root=ROOT,
        expected_commit=args.source_commit, require_seed=True)
    result["generated"] = generated
    result["sourceCommit"] = info["source"]["commit"]
    (out_dir / "private-catalog-verification.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def cmd_verify(args) -> int:
    result = verify_artifact(
        out_dir=args.out_dir, arch=args.arch,
        pubkey=args.pubkey or DEFAULT_PUBKEY, repo_root=ROOT,
        expected_commit=args.source_commit,
        require_seed=not args.allow_missing_seed)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def cmd_snapshot_id(args) -> int:
    snap = json.loads((args.out_dir / "snapshot.json").read_text())
    sid = canonical_snapshot_id(args.arch, snap["components"])
    if sid != snap.get("snapshot"):
        raise PrivateCatalogError(
            f"id de snapshot no coincide: {sid!r} != {snap.get('snapshot')!r}")
    print(sid)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("finalize")
    f.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    f.add_argument("--out-dir", required=True, type=Path)
    f.add_argument("--key-file", required=True, type=Path)
    f.add_argument("--pubkey", type=Path, default=None)
    f.add_argument("--generated", default="")
    f.add_argument("--source-commit", default="")
    f.add_argument("--source-ref", default="")
    f.add_argument("--toolchain-manifest", type=Path, default=None)
    f.add_argument("--toolchain-export", type=Path, default=None)
    f.add_argument("--toolchain-seed", type=Path, default=None)

    v = sub.add_parser("verify")
    v.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    v.add_argument("--out-dir", required=True, type=Path)
    v.add_argument("--pubkey", type=Path, default=None)
    v.add_argument("--source-commit", default=None)
    v.add_argument("--allow-missing-seed", action="store_true")

    s = sub.add_parser("snapshot-id")
    s.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    s.add_argument("--out-dir", required=True, type=Path)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "finalize":
            return cmd_finalize(args)
        if args.cmd == "verify":
            return cmd_verify(args)
        if args.cmd == "snapshot-id":
            return cmd_snapshot_id(args)
        return 2
    except PrivateCatalogError as exc:
        print(f"recipe-v4-private-catalog: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"recipe-v4-private-catalog: error de sistema: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
