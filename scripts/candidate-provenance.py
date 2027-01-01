#!/usr/bin/env python3
"""Procedencia verificable de un candidato privado termux-nix.

Los snapshots públicos existentes pueden haberse generado con una revisión
distinta de ``nix/termuxpkgs`` (u otra metadata). Un candidato F1 debe ser una
generación coherente con el checkout que lo produce: el flake candidato, su
``termuxpkgs.sha256``, la procedencia del catálogo y el manifiesto de
``candidate-info.json`` deben describir la MISMA fuente.

Este módulo define el contrato de ``candidate-info.json`` (metadato SEPARADO
del manifiesto de bootstrap, que mantiene su schema 1 y sus claves exactas) y
lo valida fail-closed:

- ``source.commit`` identifica el checkout con el SHA completo de 40 hex
  (los manifiestos históricos con prefijo corto ya no son válidos como
  candidatos nuevos; el verificador fail-closed los rechaza);
- ``source.termuxpkgs_sha256`` es el hash del árbol ``nix/termuxpkgs`` del
  checkout;
- ``flake.termuxpkgs_sha256`` debe coincidir con el del flake candidato y con
  ``termuxpkgs.sha256`` empaquetado;
- ``catalog``/``provenance`` identifican la generación firmada;
- ``private_only=true``, ``published=false``, ``not_stable=true`` impiden
  presentarlo como distribución pública o release estable.

Subcomandos:
  verify --candidate-info FILE [--sig FILE --pubkey FILE]
         [--fixture-dir DIR] [--flake-dir DIR] [--repo-root DIR]
         [--expected-source-commit SHA]
  source-hash [--repo-root DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util  # noqa: F401
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEX64 = re.compile(r"^[0-9a-f]{64}$")
# CI-012: los manifiestos de candidato firmados nuevos deben fijar el commit
# fuente COMPLETO (40 hex), no un prefijo ambiguo.
COMMIT = re.compile(r"^[0-9a-f]{40}$")
STORE_DIR = "/data/data/com.termux/files/usr/nix/store"

KIND = "termux-nix-private-candidate"
SCHEMA = 2
LEGACY_SCHEMAS = (1,)

REQUIRED_KEYS = {
    "schema", "kind", "private_only", "published", "not_stable",
    "stable_release", "source", "flake", "arch", "system", "store_dir",
    "created", "base", "snapshot", "components",
}
REQUIRED_KEYS_V2 = REQUIRED_KEYS | {"toolchain"}
TOOLCHAIN_KEYS = {
    "required", "recipeVersion", "toolchainId", "toolchainDigest",
    "manifestSha256", "exportSha256", "exportSize", "initialTrust",
    "importMechanism",
}
SOURCE_KEYS = {"commit", "ref", "termuxpkgs_sha256"}
FLAKE_KEYS = {
    "termuxpkgs_sha256", "catalog_id", "catalog_sha256",
    "termux_flake_sha256",
}
BASE_KEYS = {
    "snapshot", "generated", "catalog_sha256", "flake_sha256",
    "termuxpkgs_sha256",
}
DEFAULT_TOOLCHAIN = {
    "required": False,
    "recipeVersion": 4,
    "toolchainId": "",
    "toolchainDigest": "",
    "manifestSha256": "",
    "exportSha256": "",
    "exportSize": 0,
    "initialTrust": "keys/catalog-metadata.pub.pem",
    "importMechanism": "historical-s1-recipe-v1-seed",
}


class ProvenanceError(Exception):
    pass


def _strict_json_loads(text: str, what: str):
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ProvenanceError(
                    f"{what}: clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise ProvenanceError(
            f"{what}: constante JSON no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except ProvenanceError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ProvenanceError(f"{what}: JSON inválido: {exc}") from exc


def _load_gen_flake(repo_root: Path):
    path = repo_root / "scripts" / "gen-flake.py"
    if not path.is_file():
        raise ProvenanceError(f"falta {path}")
    spec = importlib.util.spec_from_file_location("gen_flake_prov", path)
    if spec is None or spec.loader is None:
        raise ProvenanceError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def source_termuxpkgs_hash(repo_root: Path) -> str:
    tp = repo_root / "nix" / "termuxpkgs"
    if not tp.is_dir():
        raise ProvenanceError(f"falta el árbol estructural: {tp}")
    mod = _load_gen_flake(repo_root)
    return mod.bundle_sha256(tp)


def flake_termuxpkgs_hash(flake_dir: Path) -> str:
    sha_path = flake_dir / "termuxpkgs.sha256"
    if not sha_path.is_file():
        raise ProvenanceError(f"flake sin termuxpkgs.sha256: {flake_dir}")
    value = sha_path.read_text(encoding="utf-8").strip()
    if not HEX64.match(value):
        raise ProvenanceError("termuxpkgs.sha256 no es sha256 hex de 64")
    tp = flake_dir / "termuxpkgs"
    if not tp.is_dir():
        raise ProvenanceError(f"flake sin árbol termuxpkgs: {flake_dir}")
    mod = _load_gen_flake(Path(__file__).resolve().parents[1])
    actual = mod.bundle_sha256(tp)
    if actual != value:
        raise ProvenanceError(
            f"termuxpkgs.sha256 {value} != hash real del árbol {actual}")
    return value


def catalog_provenance(flake_dir: Path) -> tuple[dict, dict]:
    path = flake_dir / "catalog.json"
    if not path.is_file():
        raise ProvenanceError(f"falta {path}")
    try:
        catalog = _strict_json_loads(
            path.read_text(encoding="utf-8"), "catalog.json")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProvenanceError(f"catalog.json ilegible: {exc}") from exc
    if not isinstance(catalog, dict):
        raise ProvenanceError("catalog.json no es un objeto")
    prov = catalog.get("provenance")
    expected = {
        "schema", "arch", "system", "storeDir", "converterRev",
        "recipeVersion", "metadataRev", "derivationRev", "closureRev",
        "hiddenDrvsRev", "catalogId",
    }
    if not isinstance(prov, dict) or set(prov) != expected:
        raise ProvenanceError(
            "catalog.json provenance ausente o con claves inesperadas")
    if not isinstance(prov.get("catalogId"), str) \
            or not HEX64.match(prov["catalogId"]):
        raise ProvenanceError("provenance.catalogId inválido")
    return catalog, prov


def build_info(*, arch: str, source_commit: str, source_ref: str,
               source_tp_hash: str, flake_dir: Path, snapshot: dict,
               components: dict, base: dict, created: str,
               store_dir: str = STORE_DIR,
               toolchain: dict | None = None) -> dict:
    if not COMMIT.match(source_commit):
        raise ProvenanceError(f"source_commit inválido: {source_commit!r}")
    if not isinstance(source_ref, str):
        source_ref = ""
    if not HEX64.match(source_tp_hash):
        raise ProvenanceError("source termuxpkgs hash inválido")
    flake_tp = flake_termuxpkgs_hash(flake_dir)
    if flake_tp != source_tp_hash:
        raise ProvenanceError(
            f"flake candidato termuxpkgs {flake_tp} != fuente {source_tp_hash}")
    _catalog, prov = catalog_provenance(flake_dir)
    if prov.get("arch") != arch or prov.get("storeDir") != store_dir:
        raise ProvenanceError("provenance de catálogo no corresponde al candidato")
    catalog_sha = sha256_file(flake_dir / "catalog.json")
    flake_sha = components.get("termux-flake.tar.gz", {}).get("sha256")
    if not isinstance(flake_sha, str) or not HEX64.match(flake_sha):
        raise ProvenanceError("componente termux-flake.tar.gz sin sha256")
    info = {
        "schema": SCHEMA,
        "kind": KIND,
        "private_only": True,
        "published": False,
        "not_stable": True,
        "stable_release": False,
        "created": created,
        "arch": arch,
        "system": f"{arch}-android",
        "store_dir": store_dir,
        "source": {
            "commit": source_commit,
            "ref": source_ref,
            "termuxpkgs_sha256": source_tp_hash,
        },
        "flake": {
            "termuxpkgs_sha256": flake_tp,
            "catalog_id": prov["catalogId"],
            "catalog_sha256": catalog_sha,
            "termux_flake_sha256": flake_sha,
        },
        "base": {
            "snapshot": base.get("snapshot", ""),
            "generated": base.get("generated", ""),
            "catalog_sha256": base.get("catalog_sha256", ""),
            "flake_sha256": base.get("flake_sha256", ""),
            "termuxpkgs_sha256": base.get("termuxpkgs_sha256", ""),
        },
        "snapshot": snapshot.get("snapshot", ""),
        "components": components,
        "toolchain": dict(toolchain) if toolchain is not None
        else dict(DEFAULT_TOOLCHAIN),
    }
    validate_info(info)
    return info


def validate_info(doc) -> dict:
    if not isinstance(doc, dict):
        raise ProvenanceError("candidate-info no es un objeto")
    schema = doc.get("schema")
    if type(schema) is not int or schema not in (SCHEMA, *LEGACY_SCHEMAS):
        raise ProvenanceError("candidate-info schema/kind inesperado")
    expected_keys = REQUIRED_KEYS if schema in LEGACY_SCHEMAS \
        else REQUIRED_KEYS_V2
    if set(doc) != expected_keys:
        missing = sorted(expected_keys - set(doc))
        extra = sorted(set(doc) - expected_keys)
        raise ProvenanceError(
            f"candidate-info claves inesperadas (faltan={missing}, sobran={extra})")
    if doc.get("kind") != KIND:
        raise ProvenanceError("candidate-info schema/kind inesperado")
    if schema == SCHEMA:
        tc = doc.get("toolchain")
        if not isinstance(tc, dict) or set(tc) != TOOLCHAIN_KEYS:
            raise ProvenanceError(
                "candidate-info.toolchain ausente o con claves inesperadas")
        if tc.get("required") is False:
            pass
        elif tc.get("required") is True:
            if tc.get("recipeVersion") != 4:
                raise ProvenanceError(
                    "toolchain.recipeVersion debe ser 4")
            for key in ("toolchainId", "initialTrust", "importMechanism"):
                if not isinstance(tc.get(key), str) or not tc[key]:
                    raise ProvenanceError(f"toolchain.{key} inválido")
            for key in ("manifestSha256", "exportSha256"):
                if not isinstance(tc.get(key), str) \
                        or not HEX64.match(tc[key]):
                    raise ProvenanceError(f"toolchain.{key} inválido")
            if type(tc.get("exportSize")) is not int \
                    or tc["exportSize"] <= 0:
                raise ProvenanceError("toolchain.exportSize inválido")
            if not isinstance(tc.get("toolchainDigest"), str) \
                    or not tc["toolchainDigest"].startswith("sha256:"):
                raise ProvenanceError("toolchain.toolchainDigest inválido")
        else:
            raise ProvenanceError("toolchain.required debe ser booleano")
    # Un candidato privado nunca puede presentarse como publicado/estable.
    if doc.get("private_only") is not True or doc.get("published") is not False:
        raise ProvenanceError("candidate-info debe ser private_only=true y published=false")
    if doc.get("not_stable") is not True or doc.get("stable_release") is not False:
        raise ProvenanceError("candidate-info no puede declararse estable")
    if doc.get("arch") not in ("x86_64", "aarch64"):
        raise ProvenanceError(f"arch inválida: {doc.get('arch')!r}")
    if doc.get("system") != f"{doc['arch']}-android":
        raise ProvenanceError("system no corresponde a arch")
    if doc.get("store_dir") != STORE_DIR:
        raise ProvenanceError(f"store_dir inesperado: {doc.get('store_dir')!r}")
    if not isinstance(doc.get("created"), str) or not doc["created"]:
        raise ProvenanceError("created ausente")
    source = doc.get("source")
    if not isinstance(source, dict) or set(source) != SOURCE_KEYS:
        raise ProvenanceError("source con claves inesperadas")
    if not isinstance(source.get("commit"), str) \
            or not COMMIT.match(source["commit"]):
        raise ProvenanceError("source.commit inválido")
    if not isinstance(source.get("ref"), str):
        raise ProvenanceError("source.ref debe ser texto")
    if not isinstance(source.get("termuxpkgs_sha256"), str) \
            or not HEX64.match(source["termuxpkgs_sha256"]):
        raise ProvenanceError("source.termuxpkgs_sha256 inválido")
    flake = doc.get("flake")
    if not isinstance(flake, dict) or set(flake) != FLAKE_KEYS:
        raise ProvenanceError("flake con claves inesperadas")
    if flake.get("termuxpkgs_sha256") != source["termuxpkgs_sha256"]:
        raise ProvenanceError(
            "flake.termuxpkgs_sha256 no coincide con la fuente")
    for key in ("catalog_id", "catalog_sha256", "termux_flake_sha256"):
        value = flake.get(key)
        if not isinstance(value, str) or not HEX64.match(value):
            raise ProvenanceError(f"flake.{key} inválido")
    base = doc.get("base")
    if not isinstance(base, dict) or set(base) != BASE_KEYS:
        raise ProvenanceError("base con claves inesperadas")
    for key in ("snapshot", "generated", "catalog_sha256", "flake_sha256",
                "termuxpkgs_sha256"):
        value = base.get(key)
        if not isinstance(value, str):
            raise ProvenanceError(f"base.{key} debe ser texto")
    if not isinstance(doc.get("snapshot"), str) \
            or not HEX64.match(doc["snapshot"]):
        raise ProvenanceError("snapshot inválido")
    comps = doc.get("components")
    if not isinstance(comps, dict) or not comps:
        raise ProvenanceError("components vacío")
    required = {
        "snapshot.json", "snapshot.json.sig", "termux-flake.tar.gz",
        "termux-flake.tar.gz.sig", "catalog.tsv", "catalog.tsv.sig",
    }
    if not required.issubset(set(comps)):
        raise ProvenanceError(
            f"components incompletos: faltan {sorted(required - set(comps))}")
    for name, meta in comps.items():
        if not isinstance(name, str) or "/" in name or name in (".", ".."):
            raise ProvenanceError(f"componente con nombre inválido: {name!r}")
        if not isinstance(meta, dict) or set(meta) != {"sha256", "size"}:
            raise ProvenanceError(f"componente {name} con metadata inválida")
        if not isinstance(meta.get("sha256"), str) \
                or not HEX64.match(meta["sha256"]):
            raise ProvenanceError(f"componente {name} sha256 inválido")
        if type(meta.get("size")) is not int or meta["size"] < 0:
            raise ProvenanceError(f"componente {name} size inválido")
    return doc


def verify_signature(pubkey: Path, data: Path, sig: Path) -> None:
    if not pubkey.is_file():
        raise ProvenanceError(f"falta clave pública: {pubkey}")
    if not data.is_file() or not sig.is_file():
        raise ProvenanceError(f"falta {data.name} o su firma")
    try:
        proc = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
             "-rawin", "-in", str(data), "-sigfile", str(sig)],
            capture_output=True, text=True)
    except OSError as exc:
        raise ProvenanceError(
            f"no se pudo ejecutar openssl para {data.name}: {exc}") from exc
    if proc.returncode != 0:
        raise ProvenanceError(
            f"firma inválida para {data.name}: {proc.stderr.strip()}")


def verify_info(doc: dict, *, fixture_dir: Path | None = None,
                flake_dir: Path | None = None,
                repo_root: Path | None = None,
                expected_commit: str | None = None) -> dict:
    validate_info(doc)
    if expected_commit is not None:
        if doc["source"]["commit"] != expected_commit:
            raise ProvenanceError(
                f"source.commit {doc['source']['commit']} != esperado "
                f"{expected_commit}")
    if repo_root is not None:
        actual = source_termuxpkgs_hash(repo_root)
        if actual != doc["source"]["termuxpkgs_sha256"]:
            raise ProvenanceError(
                "source.termuxpkgs_sha256 no coincide con el checkout: "
                f"{actual} != {doc['source']['termuxpkgs_sha256']}")
    if fixture_dir is not None:
        snapshot_path = fixture_dir / "snapshot.json"
        if not snapshot_path.is_file():
            raise ProvenanceError(f"falta {snapshot_path}")
        try:
            snapshot = _strict_json_loads(
                snapshot_path.read_text(encoding="utf-8"), "snapshot.json")
        except (OSError, UnicodeDecodeError) as exc:
            raise ProvenanceError(
                f"snapshot.json ilegible ({snapshot_path}): {exc}") from exc
        if not isinstance(snapshot, dict):
            raise ProvenanceError("snapshot.json no es un objeto JSON")
        if snapshot.get("snapshot") != doc["snapshot"]:
            raise ProvenanceError(
                "snapshot.json no coincide con candidate-info.snapshot")
        if snapshot.get("arch") != doc["arch"]:
            raise ProvenanceError("snapshot.json arch no coincide")
        comps = snapshot.get("components") or {}
        for name, meta in doc["components"].items():
            path = fixture_dir / name
            if not path.is_file():
                raise ProvenanceError(f"falta componente {name} en fixture")
            if path.stat().st_size != meta["size"]:
                raise ProvenanceError(f"tamaño no coincide para {name}")
            if sha256_file(path) != meta["sha256"]:
                raise ProvenanceError(f"sha256 no coincide para {name}")
        # Los componentes de generación deben estar en snapshot.json; los
        # ficheros snapshot.json/sig viven en candidate-info y su firma se
        # verifica en verify_candidate cuando se aporta pubkey.
        for name in ("termux-flake.tar.gz", "termux-flake.tar.gz.sig",
                     "catalog.tsv", "catalog.tsv.sig"):
            if name not in comps:
                raise ProvenanceError(
                    f"snapshot.json sin componente obligatorio {name}")
        snap_view = {
            k: {"sha256": v.get("sha256"), "size": v.get("size")}
            for k, v in comps.items()
        }
        info_view = {
            k: v for k, v in doc["components"].items()
            if k not in ("snapshot.json", "snapshot.json.sig")
        }
        if info_view != snap_view:
            raise ProvenanceError(
                "components de candidate-info no coinciden con snapshot.json")
    if flake_dir is not None:
        flake_tp = flake_termuxpkgs_hash(flake_dir)
        if flake_tp != doc["flake"]["termuxpkgs_sha256"]:
            raise ProvenanceError(
                "termuxpkgs del flake no coincide con candidate-info")
        _cat, prov = catalog_provenance(flake_dir)
        if prov["catalogId"] != doc["flake"]["catalog_id"]:
            raise ProvenanceError(
                "catalogId del flake no coincide con candidate-info")
        if sha256_file(flake_dir / "catalog.json") != doc["flake"]["catalog_sha256"]:
            raise ProvenanceError(
                "catalog.json del flake no coincide con candidate-info")
    if doc.get("schema") == SCHEMA \
            and (doc.get("toolchain") or {}).get("required") is True:
        if fixture_dir is None:
            raise ProvenanceError(
                "candidate-info requiere fixture-dir para verificar toolchain")
        tc = doc["toolchain"]
        manifest_path = fixture_dir / "recipe-v4-toolchain.json"
        export_path = fixture_dir / "toolchain-export.nar"
        if not manifest_path.is_file():
            raise ProvenanceError(
                f"falta {manifest_path.name} en el fixture del candidato")
        if not export_path.is_file():
            raise ProvenanceError(
                f"falta {export_path.name} en el fixture del candidato")
        if sha256_file(manifest_path) != tc["manifestSha256"]:
            raise ProvenanceError(
                "recipe-v4-toolchain.json no coincide con candidate-info")
        if sha256_file(export_path) != tc["exportSha256"]:
            raise ProvenanceError(
                "toolchain-export.nar no coincide con candidate-info")
        if export_path.stat().st_size != tc["exportSize"]:
            raise ProvenanceError(
                "tamaño de toolchain-export.nar no coincide con candidate-info")
        mod = _load_recipe_v4_module()
        try:
            manifest = mod.load_toolchain(
                manifest_path, arch=doc["arch"],
                system=f"{doc['arch']}-android")
        except Exception as exc:
            raise ProvenanceError(
                f"manifiesto de toolchain inválido: {exc}") from exc
        if manifest.get("toolchainId") != tc["toolchainId"] \
                or manifest.get("toolchainDigest") != tc["toolchainDigest"]:
            raise ProvenanceError(
                "identidad del toolchain no coincide con candidate-info")
        boundary = manifest.get("bootstrapBoundary") or {}
        if boundary.get("independentOfRecipeV4") is not True:
            raise ProvenanceError(
                "toolchain Recipe v4 sin frontera de bootstrap independiente")
    return doc


def _load_recipe_v4_module():
    path = ROOT / "scripts" / "termux-recipe-v4.py"
    spec = importlib.util.spec_from_file_location(
        "recipe_v4_candidate_provenance", path)
    if spec is None or spec.loader is None:
        raise ProvenanceError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify_candidate(*, candidate_info: Path, sig: Path | None = None,
                     pubkey: Path | None = None,
                     fixture_dir: Path | None = None,
                     flake_dir: Path | None = None,
                     repo_root: Path | None = None,
                     expected_commit: str | None = None) -> dict:
    try:
        doc = _strict_json_loads(
            candidate_info.read_text(encoding="utf-8"), "candidate-info")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProvenanceError(
            f"candidate-info ilegible ({candidate_info}): {exc}") from exc
    if pubkey is not None:
        if sig is None:
            sig = Path(str(candidate_info) + ".sig")
        verify_signature(pubkey, candidate_info, sig)
        if fixture_dir is not None:
            for name in ("snapshot.json", "termux-flake.tar.gz", "catalog.tsv"):
                verify_signature(pubkey, fixture_dir / name,
                                 fixture_dir / f"{name}.sig")
            if doc.get("schema") == SCHEMA \
                    and (doc.get("toolchain") or {}).get("required") is True:
                verify_signature(
                    pubkey, fixture_dir / "recipe-v4-toolchain.json",
                    fixture_dir / "recipe-v4-toolchain.json.sig")
    return verify_info(doc, fixture_dir=fixture_dir, flake_dir=flake_dir,
                       repo_root=repo_root, expected_commit=expected_commit)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify")
    v.add_argument("--candidate-info", required=True, type=Path)
    v.add_argument("--sig", type=Path, default=None)
    v.add_argument("--pubkey", type=Path, default=None)
    v.add_argument("--fixture-dir", type=Path, default=None)
    v.add_argument("--flake-dir", type=Path, default=None)
    v.add_argument("--repo-root", type=Path, default=None)
    v.add_argument("--expected-source-commit", default=None)

    h = sub.add_parser("source-hash")
    h.add_argument("--repo-root", type=Path, default=ROOT)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "source-hash":
            print(source_termuxpkgs_hash(args.repo_root))
            return 0
        doc = verify_candidate(
            candidate_info=args.candidate_info, sig=args.sig,
            pubkey=args.pubkey, fixture_dir=args.fixture_dir,
            flake_dir=args.flake_dir, repo_root=args.repo_root,
            expected_commit=args.expected_source_commit)
        print(f"candidate-provenance: ok commit={doc['source']['commit']} "
              f"arch={doc['arch']} snapshot={doc['snapshot']} "
              f"termuxpkgs={doc['flake']['termuxpkgs_sha256']}")
        return 0
    except ProvenanceError as exc:
        print(f"candidate-provenance: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
