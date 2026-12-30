#!/usr/bin/env python3
"""Verifica una salida S2 construida desde el flake (CI, sin ejecutar payload).

Comprueba:
- que ``outPath`` y ``drvPath`` coinciden con ``s2-packages.json``;
- que el ``.drv`` materializado es byte a byte el esperado y declara en su
  contenido los ``inputDrvPaths``/scripts de la receta;
- referencias Nix reales con ``nix-store -q --references`` (salida y ``.drv``):
  todas dentro del store lógico, sin ``.deb`` ni rutas mutables del prefijo;
- que la clasificación estática del resultado es ``autonomous`` (por defecto;
  configurable con ``--require-class``);
- metadatos ``nix-support/termux-s2`` con ``builder``, ``recipe_attr`` y
  ``result_class``.

Escribe un JSON determinista con la evidencia (referencias, clase, paths).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
BINDING_REQUIRED_FIELDS = (
    "outPath", "arch", "version", "recipeHash", "transformHash", "scripts",
    "tools",
)
RECIPE_SCHEMA = 1
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _nix32_encode(data: bytes) -> str:
    if not data:
        return ""
    length = (len(data) * 8 - 1) // 5 + 1
    chars = []
    for n in range(length - 1, -1, -1):
        bit = n * 5
        i, j = bit // 8, bit % 8
        c = data[i] >> j
        if i < len(data) - 1:
            c |= data[i + 1] << (8 - j)
        chars.append(NIX32[c & 0x1F])
    return "".join(chars)


def _text_store_path(name: str, content: str, store_dir: str) -> str:
    digest = "sha256:" + _sha256_hex(content.encode("utf-8"))
    s = f"text:{digest}:{store_dir}:{name}".encode()
    h = hashlib.sha256(s).digest()
    compressed = bytearray(20)
    for i, byte in enumerate(h):
        compressed[i % 20] ^= byte
    return f"{store_dir.rstrip('/')}/{_nix32_encode(bytes(compressed))}-{name}"


class VerifyError(Exception):
    pass


def _run(cmd: list[str], *, timeout: int = 300) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VerifyError(f"no se pudo ejecutar {' '.join(cmd)}: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise VerifyError(
            f"{' '.join(cmd)} falló (rc={proc.returncode}): "
            f"{detail.splitlines()[-1] if detail else 'sin detalle'}")
    return proc.stdout


def _refs(nix_store: str, path: str) -> list[str]:
    out = _run([nix_store, "-q", "--references", path])
    return [line.strip() for line in out.splitlines() if line.strip()]


def _hash(nix_store: str, path: str) -> str:
    return _run([nix_store, "-q", "--hash", path]).strip()


def _read_metadata(out: Path) -> dict:
    meta_path = out / "nix-support" / "termux-s2"
    if not meta_path.is_file():
        raise VerifyError(f"falta {meta_path}")
    fields: dict = {"rawLines": []}
    transforms = 0
    for line in meta_path.read_text(encoding="utf-8").splitlines():
        fields["rawLines"].append(line)
        if line.startswith("transform="):
            transforms += 1
        elif "=" in line:
            key, value = line.split("=", 1)
            fields[key] = value
    fields["transform_count"] = transforms
    return fields


def verify(*, s2_packages_json: Path, attr: str, out_path: str, drv_path: str,
           prefix: str, classify_script: Path, nix_store: str,
           require_class: str,
           require_adapter_version: int | None = None) -> dict:
    try:
        doc = json.loads(s2_packages_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerifyError(f"s2-packages.json ilegible: {exc}") from exc
    packages = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(packages, dict) or attr not in packages:
        raise VerifyError(f"attr {attr!r} ausente de s2-packages.json")
    entry = packages[attr]
    store_dir = doc.get("storeDir") or (prefix.rstrip("/") + "/nix/store")

    out_path = out_path.strip()
    drv_path = drv_path.strip()
    if out_path != entry.get("outPath"):
        raise VerifyError(
            f"outPath construido {out_path!r} != esperado {entry.get('outPath')!r}")
    if drv_path != entry.get("drvPath"):
        raise VerifyError(
            f"drvPath construido {drv_path!r} != esperado {entry.get('drvPath')!r}")

    drv_file = Path(drv_path)
    if not drv_file.is_file():
        raise VerifyError(f"no existe el .drv materializado: {drv_path}")
    drv_text = drv_file.read_text(encoding="utf-8", errors="replace")
    if drv_text != entry.get("drvContent"):
        raise VerifyError("el .drv materializado no coincide con drvContent")
    for input_attr, input_drv in sorted(entry.get("inputDrvPaths", {}).items()):
        if input_drv not in drv_text:
            raise VerifyError(
                f"inputDrv {input_attr} ({input_drv}) ausente del .drv")
    for script_name, script_path in sorted(
            entry.get("scriptStorePaths", {}).items()):
        if script_path not in drv_text:
            raise VerifyError(
                f"script inputSrc {script_name} ({script_path}) ausente del .drv")
    for tool_name, tool_path in sorted(
            entry.get("hostToolStorePaths", {}).items()):
        if tool_path not in drv_text:
            raise VerifyError(
                f"hostTool pin {tool_name} ({tool_path}) ausente del .drv")

    # Recalcular hashes de scripts y de receta/transform desde el contenido
    # materializado en s2-packages.json (no confiar solo en los campos).
    scripts_doc = doc.get("scripts") or {}
    for script_name, expected_sha in sorted(
            (entry.get("scriptSha256") or {}).items()):
        script_meta = scripts_doc.get(script_name)
        if not isinstance(script_meta, dict):
            raise VerifyError(
                f"script {script_name} ausente de s2-packages.json scripts")
        content = script_meta.get("content")
        if not isinstance(content, str):
            raise VerifyError(f"script {script_name} sin content en s2-packages.json")
        actual_sha = _sha256_hex(content.encode("utf-8"))
        if actual_sha != expected_sha or actual_sha != script_meta.get("sha256"):
            raise VerifyError(
                f"hash del script {script_name} no coincide con scriptSha256")
        script_file = script_meta.get("name") or script_name
        expected_store = _text_store_path(script_file, content, store_dir)
        if expected_store != script_meta.get("storePath"):
            raise VerifyError(
                f"storePath del script {script_name} no coincide con su contenido")
        if entry.get("scriptStorePaths", {}).get(script_name) != expected_store:
            raise VerifyError(
                f"scriptStorePaths[{script_name}] no coincide con su contenido")
        if expected_store not in drv_text:
            raise VerifyError(
                f"script inputSrc {script_name} ({expected_store}) ausente del .drv")

    transform = entry.get("transform")
    if not isinstance(transform, dict):
        raise VerifyError("entrada sin transform; no se puede recalcular transformHash")
    actual_transform_hash = _sha256_hex(
        _canonical_json(transform).encode("utf-8"))
    if actual_transform_hash != entry.get("transformHash"):
        raise VerifyError(
            f"transformHash {entry.get('transformHash')!r} no coincide con "
            f"el transform ({actual_transform_hash})")
    recipe_core = {
        "schema": RECIPE_SCHEMA,
        "key": entry.get("recipe", ""),
        "attr": attr,
        "origin": entry.get("origin", ""),
        "closureDeps": entry.get("closureDeps", []),
        "tools": entry.get("tools", []),
        "hostTools": entry.get("hostTools", {}),
        "transform": transform,
    }
    actual_recipe_hash = _sha256_hex(
        _canonical_json(recipe_core).encode("utf-8"))
    if actual_recipe_hash != entry.get("recipeHash"):
        raise VerifyError(
            f"recipeHash {entry.get('recipeHash')!r} no coincide con la receta "
            f"declarada ({actual_recipe_hash})")

    out = Path(out_path)
    if not out.is_dir():
        raise VerifyError(f"no existe la salida construida: {out_path}")

    refs = _refs(nix_store, out_path)
    drv_refs = _refs(nix_store, drv_path)
    for ref in refs + drv_refs:
        if not ref.startswith(store_dir.rstrip("/") + "/"):
            raise VerifyError(f"referencia fuera del store lógico: {ref}")
        if ref.endswith(".deb") or "-termux-" in ref and ref.endswith(".deb"):
            raise VerifyError(f"referencia .deb inesperada: {ref}")
    for ref in refs:
        if prefix.rstrip("/") in ref and not ref.startswith(
                store_dir.rstrip("/") + "/"):
            raise VerifyError(f"referencia al prefijo mutable: {ref}")

    metadata = _read_metadata(out)
    if not metadata.get("builder"):
        raise VerifyError("nix-support/termux-s2 sin builder=")
    if require_adapter_version is not None:
        got_doc = doc.get("adapterVersion")
        if got_doc != require_adapter_version:
            raise VerifyError(
                f"adapterVersion de s2-packages.json {got_doc!r} != "
                f"{require_adapter_version}")
        got_meta = metadata.get("adapter_version")
        if got_meta != str(require_adapter_version):
            raise VerifyError(
                f"adapter_version en nix-support/termux-s2 {got_meta!r} != "
                f"{require_adapter_version}")
        if require_adapter_version == 2:
            scripts_sha = entry.get("scriptSha256") or {}
            if "s2-adapt-v2.py" not in scripts_sha:
                raise VerifyError(
                    "candidato v2 sin s2-adapt-v2.py en scriptSha256")
            if "s2-adapt.py" in scripts_sha:
                raise VerifyError(
                    "candidato v2 no debe incluir el adaptador v1 s2-adapt.py")
            if doc.get("candidateOnly") is not True:
                raise VerifyError(
                    "candidato v2 sin candidateOnly=true en s2-packages.json")
    if metadata.get("recipe_attr") != attr:
        raise VerifyError(
            f"recipe_attr={metadata.get('recipe_attr')!r} != {attr!r}")
    if "result_class" not in metadata:
        raise VerifyError("nix-support/termux-s2 sin result_class=")
    host_tools_doc = doc.get("hostTools") or {}
    host_tool_binary: dict[str, str] = {}
    for tool_name, identity in sorted(
            (entry.get("hostTools") or {}).items()):
        prefix_tool = f"host_tool.{tool_name}."
        for meta_key, identity_key in (
                ("version", "version"), ("artifact_url", "artifactUrl"),
                ("artifact_sha256", "artifactSha256"),
                ("binary_sha256", "binarySha256"), ("path", "path")):
            got = metadata.get(prefix_tool + meta_key)
            if got != identity.get(identity_key):
                raise VerifyError(
                    f"{prefix_tool}{meta_key}={got!r} != "
                    f"{identity.get(identity_key)!r}")
        if not metadata.get(prefix_tool + "pin_sha256"):
            raise VerifyError(f"nix-support/termux-s2 sin {prefix_tool}pin_sha256=")
        doc_tool = host_tools_doc.get(tool_name)
        if isinstance(doc_tool, dict) and doc_tool.get("sha256"):
            if metadata.get(prefix_tool + "pin_sha256") != doc_tool["sha256"]:
                raise VerifyError(
                    f"pin_sha256 de {tool_name} no coincide con s2-packages.json")
        tool_path = Path(str(identity.get("path", "")))
        if tool_path.is_file():
            h = hashlib.sha256()
            with tool_path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            actual_binary_sha = h.hexdigest()
            if actual_binary_sha != identity.get("binarySha256"):
                raise VerifyError(
                    f"sha256 del binario {tool_name} ({actual_binary_sha}) != "
                    f"binarySha256 fijado {identity.get('binarySha256')!r}")
            host_tool_binary[tool_name] = actual_binary_sha

    classifier_out = _run([
        sys.executable, str(classify_script), "--root", str(out),
        "--prefix", prefix, "--json",
    ], timeout=600)
    try:
        classification_doc = json.loads(classifier_out)
    except json.JSONDecodeError as exc:
        raise VerifyError(f"salida del clasificador no es JSON: {exc}") from exc
    if isinstance(classification_doc, dict) and "results" in classification_doc:
        results = classification_doc.get("results") or []
        if len(results) != 1:
            raise VerifyError(
                f"el clasificador devolvió {len(results)} resultados para una raíz")
        classification = results[0]
    else:
        classification = classification_doc
    result_class = classification.get("class", "")
    if require_class and result_class != require_class:
        reasons = classification.get("reasons") or []
        raise VerifyError(
            f"clase del resultado {result_class!r} != requerida "
            f"{require_class!r}: {reasons[:5]}")
    if metadata.get("result_class") and result_class != metadata["result_class"]:
        # La clase del adaptador y la del clasificador final deben coincidir.
        raise VerifyError(
            f"result_class metadato {metadata['result_class']!r} != "
            f"clasificación final {result_class!r}")

    nar_hash = _hash(nix_store, out_path)
    actual_artifact = {
        "outPath": out_path,
        "narHash": nar_hash,
        "arch": doc.get("arch", entry.get("arch", "")),
        "version": entry.get("version", ""),
        "recipeHash": entry.get("recipeHash", ""),
        "transformHash": entry.get("transformHash", ""),
        "scripts": entry.get("scriptSha256", {}),
        "tools": entry.get("hostTools", {}),
    }
    binding = entry.get("binding") or {}
    mismatches: list[str] = []
    if not isinstance(binding, dict) or not binding:
        mismatches.append("sin binding")
    else:
        for field in BINDING_REQUIRED_FIELDS:
            if field not in binding:
                mismatches.append(f"binding sin {field}")
            elif binding[field] != actual_artifact.get(field):
                mismatches.append(f"binding.{field} no coincide")
        if not binding.get("narHash"):
            mismatches.append("binding sin narHash")
        elif binding["narHash"] != nar_hash:
            mismatches.append("binding.narHash no coincide")
    binding_matches = not mismatches
    autonomy = (entry.get("meta") or {}).get("autonomy", "")
    if autonomy == "verified-s2" and not binding_matches:
        raise VerifyError(
            "verified-s2 sin binding válido del artefacto exacto: "
            + "; ".join(mismatches[:5]))

    return {
        "schema": 1,
        "mode": "verify-s2",
        "arch": doc.get("arch", entry.get("arch", "")),
        "system": doc.get("system", entry.get("system", "")),
        "attr": attr,
        "recipe": entry.get("recipe", ""),
        "origin": entry.get("origin", ""),
        "version": entry.get("version", ""),
        "outPath": out_path,
        "drvPath": drv_path,
        "narHash": nar_hash,
        "recipeHash": entry.get("recipeHash", ""),
        "transformHash": entry.get("transformHash", ""),
        "scriptSha256": entry.get("scriptSha256", {}),
        "inputDrvAttrs": entry.get("inputDrvAttrs", []),
        "inputDrvPaths": entry.get("inputDrvPaths", {}),
        "scriptStorePaths": entry.get("scriptStorePaths", {}),
        "hostTools": entry.get("hostTools", {}),
        "hostToolStorePaths": entry.get("hostToolStorePaths", {}),
        "hostToolBinarySha256": host_tool_binary,
        "binding": binding,
        "bindingMatches": binding_matches,
        "bindingMismatches": mismatches,
        "closureDeps": entry.get("closureDeps", []),
        "tools": entry.get("tools", []),
        "references": sorted(refs),
        "drvReferences": sorted(drv_refs),
        "referenceCount": len(refs),
        "class": result_class,
        "classification": {
            "class": result_class,
            "reasons": classification.get("reasons", []),
            "findings": len(classification.get("findings", [])),
        },
        "termuxS2": {
            "builder": metadata.get("builder", ""),
            "recipe_attr": metadata.get("recipe_attr", ""),
            "recipe_origin": metadata.get("recipe_origin", ""),
            "result_class": metadata.get("result_class", ""),
            "transform_count": metadata.get("transform_count", 0),
        },
        "meta": entry.get("meta", {}),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verifica una salida S2 construida desde el flake")
    ap.add_argument("--s2-packages-json", required=True, type=Path)
    ap.add_argument("--attr", required=True)
    ap.add_argument("--out-path", required=True)
    ap.add_argument("--drv-path", required=True)
    ap.add_argument("--prefix", default=DEFAULT_PREFIX)
    ap.add_argument("--classify-script",
                    default=str(Path(__file__).resolve().parent
                                / "classify-autonomy.py"))
    ap.add_argument("--nix-store", default="nix-store")
    ap.add_argument("--require-class", default="autonomous",
                    help="clase exigida (vacío para no exigir)")
    ap.add_argument("--require-adapter-version", type=int, default=None,
                    help="versión de adaptador exigida en s2-packages y metadata")
    ap.add_argument("--report-out", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        report = verify(
            s2_packages_json=args.s2_packages_json,
            attr=args.attr,
            out_path=args.out_path,
            drv_path=args.drv_path,
            prefix=args.prefix,
            classify_script=Path(args.classify_script),
            nix_store=args.nix_store,
            require_class=args.require_class,
            require_adapter_version=args.require_adapter_version,
        )
    except VerifyError as exc:
        print(f"s2-verify: error: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
