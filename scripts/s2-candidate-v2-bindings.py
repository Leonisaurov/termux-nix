#!/usr/bin/env python3
"""Bindings candidatos privados S2 v2 (Workstream F, sin publicación).

Construye un documento schema 1 con los bindings exactos de una generación
privada construida con ``s2-adapt-v2.py`` a partir de los informes reales de
``s2-verify.py`` (outPath/narHash/recipeHash/transformHash/scripts/tools), y
lo verifica fail-closed:

- el adaptador v2 debe tener el SHA-256 fijado (ADAPTER_VERSION=2);
- la receta pública ``s2/packages.json`` y el adaptador v1 ``s2-adapt.py``
  deben seguir intactos (todos sus bindings referencian el SHA v1);
- el documento es explícitamente privado: ``privateOnly=true``,
  ``published=false``, ``notStable=true``, ``stableRelease=false`` y
  ``publicBindingsModified=false``; no sustituye a ``s2/packages.json``.

Subcomandos:
  build  --reports-dir DIR --s2-packages-json FILE --repo-root DIR
         --arch ARCH --commit SHA --run-id ID --date ISO --out FILE
  verify --bindings FILE [--sig FILE --pubkey FILE] [--repo-root DIR]
         [--reports-dir DIR] [--arch ARCH] [--commit SHA]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
KIND = "termux-nix-private-s2-candidate-bindings"
ADAPTER_SCRIPT = "scripts/s2-adapt-v2.py"
ADAPTER_VERSION = 2
ADAPTER_SHA256 = "13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8"
PUBLIC_ADAPTER_V1_SHA256 = (
    "c3345721066700c2d8ebe4a6341d84f724d37ba059961188ef040fd06758be57")
BINDING_KEYS = ("outPath", "narHash", "arch", "version", "recipeHash",
                "transformHash", "scripts", "tools")


class BindingsError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: Path, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BindingsError(f"{what} ilegible ({path}): {exc}") from exc


def public_state(repo_root: Path) -> dict:
    """Verifica que la v1 pública sigue intacta y devuelve sus hashes."""
    repo = Path(repo_root).resolve()
    v1 = repo / "scripts" / "s2-adapt.py"
    v2 = repo / "scripts" / "s2-adapt-v2.py"
    recipe_path = repo / "s2" / "packages.json"
    for p in (v1, v2, recipe_path):
        if not p.is_file():
            raise BindingsError(f"falta {p}")
    v1_sha = sha256_file(v1)
    if v1_sha != PUBLIC_ADAPTER_V1_SHA256:
        raise BindingsError(
            f"s2-adapt.py público cambió: {v1_sha} != {PUBLIC_ADAPTER_V1_SHA256}")
    v2_sha = sha256_file(v2)
    if v2_sha != ADAPTER_SHA256:
        raise BindingsError(
            f"s2-adapt-v2.py cambió: {v2_sha} != {ADAPTER_SHA256}")
    recipe = _load_json(recipe_path, "s2/packages.json")
    if recipe.get("schema") != 1:
        raise BindingsError("s2/packages.json schema != 1")
    packages = recipe.get("packages") or {}
    if not packages:
        raise BindingsError("s2/packages.json sin paquetes")
    for key, spec in packages.items():
        for arch, binding in (spec.get("bindings") or {}).items():
            scripts = binding.get("scripts") or {}
            if scripts.get("s2-adapt.py") != PUBLIC_ADAPTER_V1_SHA256:
                raise BindingsError(
                    f"binding público {key}/{arch} no referencia s2-adapt.py v1")
            if "s2-adapt-v2.py" in scripts:
                raise BindingsError(
                    f"binding público {key}/{arch} referencia el adaptador v2")
    return {
        "publicRecipeSha256": sha256_file(recipe_path),
        "publicAdapterV1Sha256": v1_sha,
        "candidateAdapterSha256": v2_sha,
        "publicPackages": len(packages),
    }


def build_document(*, reports_dir: Path, s2_packages_json: Path,
                   repo_root: Path, arch: str, commit: str, run_id: str,
                   date: str) -> dict:
    pub = public_state(repo_root)
    s2 = _load_json(s2_packages_json, "s2-packages.json")
    if s2.get("adapterVersion") != ADAPTER_VERSION:
        raise BindingsError(
            f"adapterVersion {s2.get('adapterVersion')!r} != {ADAPTER_VERSION}")
    if s2.get("candidateOnly") is not True or s2.get("privateOnly") is not True:
        raise BindingsError("s2-packages.json no está marcado como candidato privado")
    if s2.get("published") is not False:
        raise BindingsError("s2-packages.json candidato no puede estar publicado")
    if s2.get("arch") != arch:
        raise BindingsError(f"arch de s2-packages.json {s2.get('arch')!r} != {arch}")
    entries = s2.get("packages") or {}
    if not entries:
        raise BindingsError("s2-packages.json sin paquetes")
    reports = {}
    for path in sorted(Path(reports_dir).glob("*.json")):
        rep = _load_json(path, "informe s2-verify")
        attr = rep.get("attr")
        if not isinstance(attr, str) or not attr:
            raise BindingsError(f"informe sin attr: {path}")
        if attr in reports:
            raise BindingsError(f"informe duplicado para {attr}")
        reports[attr] = rep
    if not reports:
        raise BindingsError(f"sin informes s2-verify en {reports_dir}")
    unknown = sorted(set(reports) - set(entries))
    if unknown:
        raise BindingsError(f"informes para attrs ausentes de s2-packages: {unknown}")
    packages = {}
    for attr in sorted(reports):
        rep = reports[attr]
        entry = entries[attr]
        scripts = rep.get("scriptSha256") or {}
        if scripts.get("s2-adapt-v2.py") != pub["candidateAdapterSha256"]:
            raise BindingsError(
                f"{attr}: scriptSha256 no fija s2-adapt-v2.py al hash candidato")
        if "s2-adapt.py" in scripts:
            raise BindingsError(f"{attr}: candidato v2 incluye el adaptador v1")
        binding = {
            "outPath": rep["outPath"],
            "narHash": rep["narHash"],
            "arch": rep.get("arch") or arch,
            "version": rep.get("version") or entry.get("version"),
            "recipeHash": rep["recipeHash"],
            "transformHash": rep["transformHash"],
            "scripts": scripts,
            "tools": rep.get("hostTools") or {},
        }
        if binding["arch"] != arch:
            raise BindingsError(f"{attr}: binding arch {binding['arch']!r} != {arch}")
        if not binding["narHash"].startswith("sha256:"):
            raise BindingsError(f"{attr}: narHash inválido")
        if rep.get("bindingMatches") is True:
            # La receta candidata debe carecer de binding v1; un match sería
            # señal de que se reutilizó una receta pública.
            raise BindingsError(f"{attr}: informe con binding público inesperado")
        packages[attr] = {
            "attr": attr,
            "origin": entry.get("origin", rep.get("origin", "")),
            "class": rep.get("class", ""),
            "expectedClass": entry.get("expectedClass", ""),
            "autonomy": (entry.get("meta") or {}).get("autonomy", ""),
            "drvPath": rep.get("drvPath", ""),
            "binding": binding,
        }
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "arch": arch,
        "commit": commit,
        "runId": run_id,
        "date": date,
        "adapterScript": ADAPTER_SCRIPT,
        "adapterVersion": ADAPTER_VERSION,
        "candidateAdapterSha256": pub["candidateAdapterSha256"],
        "publicAdapterV1Sha256": pub["publicAdapterV1Sha256"],
        "publicRecipeSha256": pub["publicRecipeSha256"],
        "publicBindingsModified": False,
        "privateOnly": True,
        "published": False,
        "notStable": True,
        "stableRelease": False,
        "packages": packages,
    }


def verify_document(doc: dict, *, repo_root: Path,
                    reports_dir: Path | None = None,
                    arch: str | None = None,
                    commit: str | None = None) -> dict:
    if not isinstance(doc, dict):
        raise BindingsError("documento no es un objeto")
    required = {
        "schema", "kind", "arch", "commit", "runId", "date", "adapterScript",
        "adapterVersion", "candidateAdapterSha256", "publicAdapterV1Sha256",
        "publicRecipeSha256", "publicBindingsModified", "privateOnly",
        "published", "notStable", "stableRelease", "packages",
    }
    if set(doc) != required:
        raise BindingsError(
            f"claves inesperadas: {sorted(set(doc) ^ required)}")
    if doc["schema"] != SCHEMA or doc["kind"] != KIND:
        raise BindingsError("schema/kind de bindings candidatos inválido")
    if doc["adapterScript"] != ADAPTER_SCRIPT:
        raise BindingsError("adapterScript inválido")
    if doc["adapterVersion"] != ADAPTER_VERSION:
        raise BindingsError("adapterVersion != 2")
    if doc["privateOnly"] is not True or doc["published"] is not False \
            or doc["notStable"] is not True \
            or doc["stableRelease"] is not False \
            or doc["publicBindingsModified"] is not False:
        raise BindingsError(
            "bindings candidatos deben ser privateOnly, no publicados y no estables")
    pub = public_state(repo_root)
    if doc["candidateAdapterSha256"] != pub["candidateAdapterSha256"]:
        raise BindingsError("candidateAdapterSha256 no coincide con el script")
    if doc["publicAdapterV1Sha256"] != pub["publicAdapterV1Sha256"]:
        raise BindingsError("publicAdapterV1Sha256 no coincide con s2-adapt.py")
    if doc["publicRecipeSha256"] != pub["publicRecipeSha256"]:
        raise BindingsError(
            "s2/packages.json público cambió respecto al candidato (no debe tocarse)")
    if arch is not None and doc["arch"] != arch:
        raise BindingsError(f"arch {doc['arch']!r} != {arch}")
    if commit is not None and doc["commit"] != commit:
        raise BindingsError(f"commit {doc['commit']!r} != {commit}")
    packages = doc.get("packages")
    if not isinstance(packages, dict) or not packages:
        raise BindingsError("doc sin paquetes")
    reports = None
    if reports_dir is not None:
        reports = {}
        for path in sorted(Path(reports_dir).glob("*.json")):
            rep = _load_json(path, "informe s2-verify")
            reports[rep.get("attr")] = rep
    for attr, item in packages.items():
        if not isinstance(item, dict) or item.get("attr") != attr:
            raise BindingsError(f"entrada inválida para {attr}")
        binding = item.get("binding")
        if not isinstance(binding, dict) or set(binding) != set(BINDING_KEYS):
            raise BindingsError(f"{attr}: binding con claves inesperadas")
        if binding["arch"] != doc["arch"]:
            raise BindingsError(f"{attr}: binding arch no coincide")
        scripts = binding.get("scripts") or {}
        if scripts.get("s2-adapt-v2.py") != doc["candidateAdapterSha256"]:
            raise BindingsError(f"{attr}: binding no fija adaptador v2")
        if "s2-adapt.py" in scripts:
            raise BindingsError(f"{attr}: binding candidato incluye v1")
        if not str(binding.get("narHash", "")).startswith("sha256:"):
            raise BindingsError(f"{attr}: narHash inválido")
        if reports is not None:
            rep = reports.get(attr)
            if rep is None:
                raise BindingsError(f"falta informe de {attr}")
            for field in ("outPath", "narHash", "recipeHash", "transformHash"):
                if rep.get(field) != binding.get(field):
                    raise BindingsError(f"{attr}: {field} no coincide con informe")
            if rep.get("scriptSha256") != scripts:
                raise BindingsError(f"{attr}: scripts no coinciden con informe")
            if rep.get("hostTools") != binding.get("tools"):
                raise BindingsError(f"{attr}: tools no coinciden con informe")
            if rep.get("class") != item.get("class"):
                raise BindingsError(f"{attr}: clase no coincide con informe")
    return {
        "packages": len(packages),
        "arch": doc["arch"],
        "commit": doc["commit"],
        "adapterVersion": doc["adapterVersion"],
    }


def verify_signature(bindings: Path, sig: Path, pubkey: Path) -> None:
    import subprocess
    if not sig.is_file():
        raise BindingsError(f"falta firma: {sig}")
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(bindings), "-sigfile", str(sig)],
        text=True, capture_output=True)
    if proc.returncode != 0:
        raise BindingsError(f"firma inválida: {proc.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--reports-dir", type=Path, required=True)
    b.add_argument("--s2-packages-json", type=Path, required=True)
    b.add_argument("--repo-root", type=Path, required=True)
    b.add_argument("--arch", required=True)
    b.add_argument("--commit", required=True)
    b.add_argument("--run-id", required=True)
    b.add_argument("--date", required=True)
    b.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("--bindings", type=Path, required=True)
    v.add_argument("--sig", type=Path, default=None)
    v.add_argument("--pubkey", type=Path, default=None)
    v.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    v.add_argument("--reports-dir", type=Path, default=None)
    v.add_argument("--arch", default=None)
    v.add_argument("--commit", default=None)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            doc = build_document(
                reports_dir=args.reports_dir,
                s2_packages_json=args.s2_packages_json,
                repo_root=args.repo_root, arch=args.arch, commit=args.commit,
                run_id=args.run_id, date=args.date)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(
                json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False)
                + "\n", encoding="utf-8")
            print(json.dumps({"bindings": str(args.out),
                              "packages": len(doc["packages"]),
                              "adapterVersion": doc["adapterVersion"],
                              "privateOnly": doc["privateOnly"],
                              "published": doc["published"]}, sort_keys=True))
            return 0
        if args.sig is not None:
            if args.pubkey is None:
                raise BindingsError("--sig requiere --pubkey")
            verify_signature(args.bindings, args.sig, args.pubkey)
        doc = _load_json(args.bindings, "bindings candidatos")
        info = verify_document(
            doc, repo_root=args.repo_root, reports_dir=args.reports_dir,
            arch=args.arch, commit=args.commit)
        print(f"s2-candidate-v2-bindings: ok {json.dumps(info, sort_keys=True)}")
        return 0
    except BindingsError as exc:
        print(f"s2-candidate-v2-bindings: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
