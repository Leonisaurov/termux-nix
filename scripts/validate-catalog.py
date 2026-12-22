#!/usr/bin/env python3
"""Validador incremental del catálogo publicado (M20 §3).

Valida el catálogo ya publicado **sin reconstruirlo ni recompilarlo**: cruza
entradas declarativas y artefactos existentes y calcula el estado de cada
paquete en capas separadas, fail-closed:

  - published:            entrada en el checkpoint de la arquitectura y narinfo
                          en el índice publicado (y asset si se pasa --assets,
                          y HEAD 200 si se pasa --base-url).
  - installable:          published + cierre de dependencias del checkpoint
                          presente en el índice (las entradas legacy de 3
                          columnas no permiten demostrarlo: quedan en published).
  - executable:           evidencia de ejecución PASS (manifiesto versionado)
                          sobre un cierre instalable.
  - functional:           evidencia funcional PASS y evidencia ejecutable.
  - autonomous-verified:  binding S2 completo y coincidente en la receta
                          (s2/packages.json o binding JSON), con evidencia/run/
                          review y arquitectura verificada.
  - incompatible/partial: known-issues declarativos y verificables (p.ej.
                          octomap-static con octomap (= 1.10.1) vs 2.0.1).

Estados contradictorios (verified-s2 sin binding coincidente, evidencia
ejecutable sin cierre instalable, known-issue incompatible a la vez que
verificado, funcional sin ejecutable, evidencia conflictiva) se reportan como
`contradictions`, el paquete pasa a `invalid` y el proceso sale con código 1.
Cualquier otro Fallo cerrado (ausencia de una entrada esperada, narinfo
ausente, cierre incompleto no declarado, evidencia incompleta, known-issue que
ya no reproduce) se reporta en `errors` y también sale con código 1.

Entradas (desacopladas; todas offline salvo --base-url explícito):
  --checkpoint TSV      checkpoint del catálogo (catalog-done-<arch>.tsv)
  --catalog-tsv FILE    opcional: catálogo publicado de 3 columnas
                        (name, version, storePath) para resolver versiones de
                        entradas legacy y validar known-issues/canarios; no
                        aporta dependencias ni cierre
  --index PATH          índice publicado: directorio con *.narinfo o tar.gz
  --assets FILE         inventario de assets NAR (una línea por nombre),
                        repetible; valida que el NAR de cada narinfo exista
  --evidence FILE       manifiesto JSON versionado de evidencia por canario,
                        repetible (schema=1, entries -> package -> kind ->
                        status/run/date/evidence/arch)
  --s2-recipe FILE      s2/packages.json o binding JSON (schema=1)
  --known-issues FILE   known-issues declarativos (schema=1)
  --canaries FILE       registro de familias/canarios (schema=1)
  --base-url URL        opcional: HEAD al narinfo y al NAR publicados
  --scripts-dir DIR     opcional: recomputa sha256 de binding.scripts contra
                        los archivos reales de scripts/ (si se omite, solo se
                        valida el formato; recipeHash/transformHash no se
                        recalculan offline)

Filtros incrementales:
  --only pkg1,pkg2      solo esos paquetes
  --family cli,red      solo canarios de esas familias (registro --canaries)
  --changed-from FILE   checkpoint TSV previo o informe JSON previo de este
                        script: solo paquetes nuevos/cambiados

Salida: JSON determinista (claves y listas ordenadas, sin timestamps) con
`schema`, `arch`, `filters`, `summary` (global y `by_family`) y `packages`
con `state`, `layers` (motivo/evidencia por capa), `known_issue`,
`errors` y `contradictions`.

Límites explícitos (también se emiten en `validation_limits` del JSON):
  - `recipeHash` y `transformHash` no se recalculan offline (requieren
    reconstruir la derivación/adaptación);
  - `binding.scripts` solo se recomputa contra los archivos reales si se pasa
    `--scripts-dir`; si se omite, solo se valida su formato sha256;
  - `binding.tools` se contrasta con `hostTools` de la receta, pero no se
    ejecuta la herramienta;
  - sin `--base-url` no se realiza ninguna petición de red.

Códigos de salida:
  0  validación coherente (puede haber published/installable/incompatible/
     partial declarados; sin errores ni contradicciones en el alcance)
  1  errores o contradicciones fail-closed en el alcance seleccionado
  2  error de uso, E/S o esquema de entrada

Uso:
  validate-catalog.py --arch x86_64 --checkpoint catalog-done-x86_64.tsv \
      --catalog-tsv catalog.tsv --index narinfo-index-x86_64.tar.gz \
      --s2-recipe s2/packages.json \
      --known-issues catalog/known-issues.json \
      --canaries catalog/canaries.json [--only jq,ripgrep] [--out report.json]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

SCHEMA = 1
ARCHS = ("x86_64", "aarch64")
LAYER_NAMES = ("published", "installable", "executable", "functional",
               "autonomous_verified")
STATES = ("published", "installable", "executable", "functional",
          "autonomous-verified", "incompatible", "partial", "absent",
          "invalid")
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
BINDING_REQUIRED_FIELDS = ("outPath", "arch", "version", "recipeHash",
                           "transformHash", "scripts", "tools")
BINDING_KEYS = ("narHash",) + BINDING_REQUIRED_FIELDS
HOST_TOOL_KEYS = ("version", "artifactUrl", "artifactSha256", "binarySha256",
                  "path")
OPS = ("<<", "<=", "=", "!=", "<>", ">=", ">>", "<", ">")
S2_SCRIPTS = ("s2-build.py", "s2-adapt.py", "classify-autonomy.py")
ATTR_RE = re.compile(r"^s2-[A-Za-z0-9_+-]+$")


class InputError(Exception):
    """Error de uso, E/S o esquema: código de salida 2."""


def sort_unique(values):
    return sorted(set(values))


def sanitize_attr(name: str) -> str:
    """Mismo saneado de atributo Nix que gen-flake.py/s2-package.py."""
    return name.replace(".", "_")


def load_json(path: Path, what: str):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{what}: no se pudo leer {path}: {exc}")
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InputError(f"{what}: JSON inválido en {path}: {exc}")


# --- Comparación de versiones Debian (misma semántica que el conversor) ---

def _order(ch: str) -> int:
    if ch == "~":
        return -1
    if not ch:
        return 0
    if ch.isdigit():
        return 0
    if ch.isalpha():
        return ord(ch)
    return ord(ch) + 256


def _verrevcmp(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        first_diff = 0
        while (i < len(a) and not a[i].isdigit()) or (
                j < len(b) and not b[j].isdigit()):
            oa = _order(a[i] if i < len(a) else "")
            ob = _order(b[j] if j < len(b) else "")
            if oa != ob:
                return -1 if oa < ob else 1
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and j < len(b) and a[i].isdigit() and b[j].isdigit():
            if not first_diff and a[i] != b[j]:
                first_diff = -1 if a[i] < b[j] else 1
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if first_diff:
            return first_diff
    return 0


def compare_versions(a: str, b: str) -> int:
    def split(v: str):
        epoch = 0
        if ":" in v:
            head, _, rest = v.partition(":")
            if head.isdigit():
                epoch, v = int(head), rest
        upstream, sep, revision = v.rpartition("-")
        if not sep:
            upstream, revision = v, ""
        return epoch, upstream, revision

    ea, ua, ra = split(a)
    eb, ub, rb = split(b)
    if ea != eb:
        return -1 if ea < eb else 1
    c = _verrevcmp(ua, ub)
    return c if c else _verrevcmp(ra, rb)


def version_satisfies(version: str, op: str, wanted: str) -> bool:
    c = compare_versions(version, wanted)
    return {
        "<<": c < 0, "<": c <= 0, "<=": c <= 0,
        "=": c == 0, "!=": c != 0, "<>": c != 0,
        ">=": c >= 0, ">>": c > 0, ">": c >= 0,
    }.get(op, False)


# --- Carga de entradas ---

def load_checkpoint(path: Path, arch: str) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"checkpoint: no se pudo leer {path}: {exc}")
    entries: dict[str, dict] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise InputError(
                f"checkpoint: línea {lineno} con columnas insuficientes")
        name, output, entry_arch = parts[0], parts[1], parts[2]
        if entry_arch != arch:
            continue
        legacy = len(parts) < 7
        entries[name] = {
            "name": name,
            "output": output,
            "arch": entry_arch,
            "version": parts[3] if len(parts) > 3 and parts[3] else None,
            "sha256": parts[4] if len(parts) > 4 and parts[4] else None,
            "conv": parts[5] if len(parts) > 5 and parts[5] else None,
            "deps": parts[6].split() if len(parts) > 6 and parts[6] else [],
            "legacy": legacy,
        }
    return entries


def load_catalog_tsv(path: Path) -> dict:
    """Catálogo publicado (name, version, storePath) -> {name: entry}."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"catalog-tsv: no se pudo leer {path}: {exc}")
    entries: dict[str, dict] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            raise InputError(
                f"catalog-tsv: línea {lineno} debe tener 3 columnas "
                "name/version/storePath")
        name, version, store_path = (p.strip() for p in parts)
        if not name or not version or not store_path:
            raise InputError(
                f"catalog-tsv: línea {lineno} con campos vacíos")
        prev = entries.get(name)
        if prev is not None and (
                compare_versions(prev["version"], version) != 0
                or prev["store_path"] != store_path):
            raise InputError(
                f"catalog-tsv: entrada duplicada conflictiva para {name}")
        entries[name] = {"version": version, "store_path": store_path}
    return entries


def parse_narinfo_text(text: str) -> dict:
    info: dict = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(": ")
        if not sep:
            key, _, value = line.partition(":")
        info[key.strip()] = value.strip()
    return info


def load_index(path: Path) -> tuple[dict, list[str]]:
    """Carga narinfos de un directorio o tar.gz -> store path -> info."""
    by_path: dict[str, dict] = {}
    errors: list[str] = []

    def process(label: str, text: str) -> None:
        info = parse_narinfo_text(text)
        store_path = info.get("StorePath")
        if not store_path:
            errors.append(f"narinfo-sin-storepath:{label}")
            return
        missing = [f for f in ("NarHash", "URL") if not info.get(f)]
        if missing:
            errors.append(
                f"narinfo-incompleta:{label}:falta {','.join(missing)}")
            return
        prev = by_path.get(store_path)
        if prev is not None and prev["narHash"] != info["NarHash"]:
            errors.append(
                f"narinfo-duplicado-conflictivo:{store_path}:{label}")
            return
        by_path[store_path] = {
            "storePath": store_path,
            "narHash": info["NarHash"],
            "url": info["URL"],
            "fileHash": info.get("FileHash"),
            "narSize": info.get("NarSize"),
            "raw": info,
        }

    if path.is_dir():
        files = sorted(p for p in path.rglob("*.narinfo") if p.is_file())
        for file in files:
            try:
                text = file.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"narinfo-ilegible:{file.name}:{exc}")
                continue
            process(file.name, text)
        return by_path, errors

    if not path.is_file():
        raise InputError(f"index: {path} no existe o no es fichero/directorio")
    try:
        with tarfile.open(path, "r:*") as tf:
            members = sorted(
                (m for m in tf.getmembers()
                 if m.isfile() and m.name.endswith(".narinfo")),
                key=lambda m: m.name)
            for member in members:
                raw = tf.extractfile(member)
                if raw is None:
                    continue
                data = raw.read()
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as exc:
                    errors.append(
                        f"narinfo-ilegible:{Path(member.name).name}:{exc}")
                    continue
                process(Path(member.name).name, text)
    except (tarfile.TarError, OSError) as exc:
        raise InputError(f"index: no se pudo abrir {path}: {exc}")
    return by_path, errors


def load_assets(paths: list[Path]) -> set[str] | None:
    if not paths:
        return None
    assets: set[str] = set()
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise InputError(f"assets: no se pudo leer {path}: {exc}")
        for line in lines:
            name = line.strip()
            if name:
                assets.add(name)
    return assets


def load_canaries(path: Path) -> dict:
    doc = load_json(path, "canaries")
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise InputError(f"canaries: {path} sin schema={SCHEMA}")
    families = doc.get("families")
    if not isinstance(families, dict):
        raise InputError("canaries: falta el objeto 'families'")
    family_of: dict[str, set[str]] = {}
    family_members: dict[str, list[str]] = {}
    declared_versions: dict[str, str] = {}
    for fam, spec in sorted(families.items()):
        if not isinstance(fam, str) or not isinstance(spec, dict):
            raise InputError(f"canaries: familia inválida {fam!r}")
        canaries = spec.get("canaries")
        if not isinstance(canaries, list):
            raise InputError(f"canaries: familia {fam} sin lista 'canaries'")
        names: list[str] = []
        for item in canaries:
            if isinstance(item, str):
                name = item
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                name = item["name"]
            else:
                raise InputError(
                    f"canaries: canario inválido en familia {fam}: {item!r}")
            if not name:
                raise InputError(f"canaries: canario vacío en familia {fam}")
            names.append(name)
            family_of.setdefault(name, set()).add(fam)
            if isinstance(item, dict) and "version" in item:
                version = item.get("version")
                if not isinstance(version, str) or not version.strip():
                    raise InputError(
                        f"canaries: versión inválida para {name} en {fam}")
                version = version.strip()
                if name in declared_versions and compare_versions(
                        declared_versions[name], version) != 0:
                    raise InputError(
                        f"canaries: versiones conflictivas para {name}: "
                        f"{declared_versions[name]} != {version}")
                declared_versions[name] = version
        family_members[fam] = sort_unique(names)
    s2_canaries = doc.get("s2_canaries", [])
    if not isinstance(s2_canaries, list) or any(
            not isinstance(n, str) or not n for n in s2_canaries):
        raise InputError("canaries: 's2_canaries' debe ser lista de nombres")
    return {
        "families": sorted(family_members),
        "family_members": family_members,
        "family_of": {name: sorted(fams)
                      for name, fams in family_of.items()},
        "canaries": sort_unique(family_of),
        "s2_canaries": sort_unique(s2_canaries),
        "versions": declared_versions,
    }


def load_known_issues(path: Path) -> dict:
    doc = load_json(path, "known-issues")
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise InputError(f"known-issues: {path} sin schema={SCHEMA}")
    issues = doc.get("issues")
    if not isinstance(issues, dict):
        raise InputError("known-issues: falta el objeto 'issues'")
    out: dict[str, dict] = {}
    for name, raw in sorted(issues.items()):
        if not isinstance(name, str) or not isinstance(raw, dict):
            raise InputError(f"known-issues: entrada inválida {name!r}")
        kind = raw.get("kind")
        if kind not in ("incompatible", "partial"):
            raise InputError(
                f"known-issues: {name}.kind debe ser incompatible|partial")
        reason = raw.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise InputError(f"known-issues: {name}.reason vacío")
        arches = raw.get("arches", list(ARCHS))
        if not isinstance(arches, list) or any(
                a not in ARCHS for a in arches):
            raise InputError(f"known-issues: {name}.arches inválido")
        affects = raw.get("affects", ["installable"] if kind == "incompatible"
                          else [])
        if not isinstance(affects, list) or any(
                a not in LAYER_NAMES for a in affects):
            raise InputError(f"known-issues: {name}.affects inválido")
        constraint = raw.get("constraint")
        if constraint is not None:
            if not isinstance(constraint, dict):
                raise InputError(f"known-issues: {name}.constraint inválido")
            dependency = constraint.get("dependency")
            op = constraint.get("op")
            required = constraint.get("required")
            available = constraint.get("available")
            if not isinstance(dependency, str) or not dependency:
                raise InputError(
                    f"known-issues: {name}.constraint.dependency inválido")
            if op not in OPS:
                raise InputError(
                    f"known-issues: {name}.constraint.op inválido: {op!r}")
            if not isinstance(required, str) or not required:
                raise InputError(
                    f"known-issues: {name}.constraint.required inválido")
            if available is not None and not isinstance(available, str):
                raise InputError(
                    f"known-issues: {name}.constraint.available inválido")
            constraint = {
                "dependency": dependency, "op": op, "required": required,
                "available": available,
            }
        evidence = raw.get("evidence", "")
        if not isinstance(evidence, str):
            raise InputError(f"known-issues: {name}.evidence inválido")
        out[name] = {
            "kind": kind,
            "reason": reason.strip(),
            "evidence": evidence.strip(),
            "arches": list(arches),
            "affects": list(affects),
            "constraint": constraint,
        }
    return out


def load_evidence(paths: list[Path], arch: str) -> dict:
    """Manifiestos de evidencia -> {pkg: {kind: [entradas]}} + errores."""
    evidence: dict[str, dict[str, list[dict]]] = {}
    errors: dict[str, list[str]] = {}

    def add_error(pkg: str, msg: str) -> None:
        errors.setdefault(pkg, []).append(msg)

    for path in paths:
        doc = load_json(path, "evidence")
        if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
            raise InputError(f"evidence: {path} sin schema={SCHEMA}")
        entries = doc.get("entries")
        if not isinstance(entries, dict):
            raise InputError(f"evidence: {path} sin objeto 'entries'")
        source = doc.get("id")
        if not isinstance(source, str) or not source:
            source = path.name
        manifest_arch = doc.get("arch")
        for pkg, kinds in sorted(entries.items()):
            if not isinstance(pkg, str) or not pkg:
                raise InputError(f"evidence: paquete inválido en {source}")
            if not isinstance(kinds, dict):
                add_error(pkg, f"evidencia-invalida:entrada de {pkg} no es objeto [{source}]")
                continue
            for kind, raw_items in sorted(kinds.items()):
                if kind not in ("executable", "functional"):
                    add_error(pkg, f"evidencia-tipo-desconocido:{kind} [{source}]")
                    continue
                items = raw_items if isinstance(raw_items, list) else [raw_items]
                for raw in items:
                    if not isinstance(raw, dict):
                        add_error(pkg, f"evidencia-invalida:{kind} no es objeto [{source}]")
                        continue
                    status = raw.get("status")
                    if status not in ("pass", "fail", "skip"):
                        add_error(pkg, f"evidencia-estado-invalido:{kind}:{status!r} [{source}]")
                        continue
                    eff_arch = raw.get("arch", manifest_arch)
                    if not isinstance(eff_arch, str) or not eff_arch:
                        add_error(pkg, f"evidencia-sin-arch:{kind} [{source}]")
                        continue
                    if eff_arch != arch:
                        continue
                    if status == "pass":
                        missing = []
                        for field in ("run", "date", "evidence"):
                            value = raw.get(field)
                            if not isinstance(value, str) or not value.strip():
                                missing.append(field)
                        if missing:
                            add_error(
                                pkg,
                                f"evidencia-incompleta:{kind}:falta "
                                f"{','.join(missing)} [{source}]")
                            continue
                    entry = {
                        "kind": kind,
                        "status": status,
                        "arch": eff_arch,
                        "source": source,
                        "run": (raw["run"].strip()
                                if isinstance(raw.get("run"), str) else ""),
                        "date": (raw["date"].strip()
                                 if isinstance(raw.get("date"), str) else ""),
                        "evidence": (raw["evidence"].strip()
                                     if isinstance(raw.get("evidence"), str)
                                     else ""),
                    }
                    evidence.setdefault(pkg, {}).setdefault(kind, []).append(entry)
    return {"evidence": evidence, "errors": errors}


def _is_binding_like(raw: dict) -> bool:
    return ("outPath" in raw and "narHash" in raw)


def load_s2_recipe(path: Path) -> dict:
    """Receta S2 estándar, binding JSON simple o mapa de bindings."""
    doc = load_json(path, "s2-recipe")
    if not isinstance(doc, dict):
        raise InputError(f"s2-recipe: {path} debe ser un objeto JSON")
    if "schema" in doc and doc.get("schema") != SCHEMA:
        raise InputError(f"s2-recipe: {path} sin schema={SCHEMA}")
    host_tools = doc.get("hostTools", {})
    if not isinstance(host_tools, dict):
        raise InputError("s2-recipe: hostTools debe ser objeto")

    def binding_from(raw: dict) -> dict:
        return {k: raw[k] for k in BINDING_KEYS if k in raw}

    if "packages" in doc:
        raw_packages = doc.get("packages")
        if not isinstance(raw_packages, dict):
            raise InputError("s2-recipe: 'packages' debe ser objeto")
        specs: dict[str, dict] = {}
        for key, raw in sorted(raw_packages.items()):
            if not isinstance(key, str) or not key or not isinstance(raw, dict):
                raise InputError(f"s2-recipe: paquete inválido {key!r}")
            # Informe de s2-package.py: el paquete se identifica por 'recipe'
            # (nombre del catálogo S1) y la autonomía por meta.autonomy.
            if "recipe" in raw and not isinstance(raw.get("recipe"), dict):
                name = raw.get("recipe") or raw.get("origin") or key
                if not isinstance(name, str) or not name:
                    raise InputError(
                        f"s2-recipe: entrada {key!r} sin nombre de receta")
                meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
                verified = (
                    raw.get("verified") is True
                    or raw.get("autonomy") == "verified-s2"
                    or meta.get("autonomy") == "verified-s2")
                spec = {
                    "attr": raw.get("attr", key),
                    "verified": verified,
                    "evidence": raw.get("evidence", ""),
                    "run": raw.get("run", ""),
                    "review": raw.get("review", ""),
                    "version": raw.get("version"),
                    "origin": raw.get("origin", name),
                    "source": path.name,
                }
                if "binding" in raw:
                    spec["binding"] = raw.get("binding")
                if "bindings" in raw:
                    spec["bindings"] = raw.get("bindings")
                if "binding" not in raw and "bindings" not in raw:
                    spec["binding"] = {}
                if isinstance(raw.get("arch"), str) and raw["arch"] in ARCHS:
                    spec["verifiedArches"] = [raw["arch"]]
                elif isinstance(raw.get("verifiedArches"), list):
                    spec["verifiedArches"] = raw["verifiedArches"]
                if isinstance(raw.get("hostToolNames"), list):
                    spec["hostTools"] = raw["hostToolNames"]
                elif isinstance(raw.get("hostTools"), list):
                    spec["hostTools"] = raw["hostTools"]
                specs[name] = spec
            elif "binding" in raw or "bindings" in raw or "verified" in raw:
                spec = dict(raw)
                spec.setdefault("source", path.name)
                specs[key] = spec
            elif _is_binding_like(raw):
                spec = {"binding": binding_from(raw), "source": path.name}
                for field in ("verified", "verifiedArches", "evidence", "run",
                              "review", "version", "class", "originClass",
                              "attr", "origin", "pending"):
                    if field in doc:
                        spec[field] = doc[field]
                spec.setdefault("verified", False)
                specs[key] = spec
            else:
                spec = dict(raw)
                spec.setdefault("source", path.name)
                specs[key] = spec
        return {"source": path.name, "hostTools": host_tools,
                "packages": specs}

    if "binding" in doc or _is_binding_like(doc):
        name = (doc.get("package") or doc.get("name") or doc.get("origin")
                or doc.get("pkg"))
        if not isinstance(name, str) or not name:
            raise InputError(
                "s2-recipe: binding JSON sin 'package'/'name'/'origin'")
        spec = {}
        for field in ("verified", "verifiedArches", "evidence", "run",
                      "review", "version", "class", "originClass", "attr",
                      "origin", "pending"):
            if field in doc:
                spec[field] = doc[field]
        if "binding" in doc and "bindings" in doc:
            raise InputError("s2-recipe: 'binding' y 'bindings' coexisten")
        if "bindings" in doc:
            if not isinstance(doc["bindings"], dict):
                raise InputError("s2-recipe: 'bindings' debe ser objeto")
            spec["bindings"] = doc["bindings"]
        elif "binding" in doc:
            if not isinstance(doc["binding"], dict):
                raise InputError("s2-recipe: 'binding' debe ser objeto")
            spec["binding"] = doc["binding"]
        else:
            spec["binding"] = binding_from(doc)
        spec.setdefault("verified", False)
        spec["source"] = path.name
        for list_key in ("packageHostTools", "hostToolNames"):
            if isinstance(doc.get(list_key), list):
                spec["hostTools"] = doc[list_key]
                break
        if spec.get("verified") is True and not spec.get("verifiedArches"):
            b_arch = (spec.get("binding") or {}).get("arch")
            if isinstance(b_arch, str) and b_arch in ARCHS:
                spec["verifiedArches"] = [b_arch]
        return {"source": path.name, "hostTools": host_tools,
                "packages": {name: spec}}

    if "bindings" in doc and isinstance(doc["bindings"], dict):
        specs = {}
        for name, raw in sorted(doc["bindings"].items()):
            if not isinstance(name, str) or not name or not isinstance(raw, dict):
                raise InputError(f"s2-recipe: binding inválido {name!r}")
            if "binding" in raw:
                spec = {"binding": raw["binding"]}
                extra_source = raw
            elif _is_binding_like(raw):
                spec = {"binding": binding_from(raw)}
                extra_source = {}
            else:
                spec = {"binding": raw}
                extra_source = {}
            for field in ("verified", "verifiedArches", "evidence", "run",
                          "review", "version", "class", "originClass", "attr",
                          "origin", "pending"):
                if field in extra_source:
                    spec[field] = extra_source[field]
                elif field in doc:
                    spec[field] = doc[field]
            spec.setdefault("verified", False)
            spec["source"] = path.name
            for list_key in ("hostToolNames", "packageHostTools"):
                if isinstance(extra_source.get(list_key), list):
                    spec["hostTools"] = extra_source[list_key]
                    break
                if isinstance(doc.get(list_key), list):
                    spec["hostTools"] = doc[list_key]
                    break
            specs[name] = spec
        return {"source": path.name, "hostTools": host_tools,
                "packages": specs}

    raise InputError(
        f"s2-recipe: {path} no tiene 'packages', 'bindings' ni binding JSON")


# --- Validación S2 ---

def nar_hash_ok(value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    if value.startswith("sha256-"):
        return len(value) > len("sha256-") + 15
    if not value.startswith("sha256:"):
        return False
    body = value[len("sha256:"):]
    return len(body) == 52 and all(c in NIX32 for c in body)


def hex64_ok(value) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def validate_s2_package(name: str, spec: dict, host_tools: dict,
                        arch: str, by_path: dict, cp: dict | None,
                        scripts_dir: Path | None = None) -> dict:
    """Valida la declaración S2 de un paquete (sin red ni builds).

    Devuelve {ok, reasons, evidence, contradictions}. Fail-closed: cualquier
    afirmación verified para `arch` sin binding completo, sin narinfo publicado
    de ese outPath con NarHash coincidente, o sin atadura explícita al
    checkpoint (outPath igual o mismo origen/versión/arquitectura) es una
    contradicción y no concede autonomous-verified.

    Límites explícitos: recipeHash y transformHash no se recalculan offline
    (requieren reconstruir la derivación/adaptación); binding.scripts solo se
    recomputa si se pasa --scripts-dir; binding.tools se contrasta con
    hostTools de la receta pero no se ejecuta la herramienta.
    """
    reasons: list[str] = []
    evidence: list[str] = []
    contradictions: list[str] = []

    if not isinstance(spec, dict):
        return {"ok": False, "reasons": ["receta S2 inválida"],
                "evidence": [], "contradictions": []}
    if spec.get("verified") is not True:
        return {"ok": False,
                "reasons": ["receta S2 con verified!=true (sin autonomía verificada)"],
                "evidence": [], "contradictions": []}

    arches = spec.get("verifiedArches")
    if not isinstance(arches, list) or not arches or any(
            a not in ARCHS for a in arches):
        contradictions.append(
            f"verified-s2-sin-verifiedArches:{name}")
        return {"ok": False,
                "reasons": ["verified=true sin verifiedArches válido"],
                "evidence": [], "contradictions": contradictions}
    if arch not in arches:
        return {"ok": False,
                "reasons": [f"verified-s2 solo en {','.join(sorted(arches))}"],
                "evidence": [], "contradictions": []}

    for field in ("evidence", "run", "review"):
        value = spec.get(field)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"verified-s2 sin {field}")

    has_bindings = "bindings" in spec
    if has_bindings and spec.get("binding"):
        contradictions.append(f"verified-s2-binding-y-bindings:{name}")
        reasons.append("binding y bindings coexisten")
    if has_bindings:
        bindings = spec.get("bindings")
        if not isinstance(bindings, dict) or not bindings:
            reasons.append("bindings ausente o vacío")
            binding = None
        elif arch not in bindings:
            reasons.append(f"bindings sin entrada para {arch}")
            binding = None
        else:
            binding = bindings.get(arch)
    else:
        binding = spec.get("binding")
    if not isinstance(binding, dict) or not binding:
        reasons.append("verified-s2 sin binding")
    else:
        unknown = sorted(set(binding) - set(BINDING_KEYS))
        if unknown:
            reasons.append("binding con claves desconocidas: " + ",".join(unknown))
        missing = [f for f in BINDING_KEYS if f not in binding]
        if missing:
            reasons.append("binding sin " + ",".join(missing))
        out_path = binding.get("outPath")
        safe_name = sanitize_attr(name)
        expected_attr = f"s2-{safe_name}"
        attr = spec.get("attr")
        if not isinstance(attr, str) or not attr:
            attr = expected_attr
        else:
            if not ATTR_RE.fullmatch(attr):
                reasons.append(
                    f"binding.attr {attr!r} inválido (solo "
                    "[A-Za-z0-9_+-])")
            if attr != expected_attr:
                reasons.append(
                    f"binding.attr {attr!r} no es {expected_attr}")
        origin = spec.get("origin")
        if (isinstance(origin, str) and origin
                and origin not in {name, safe_name}):
            reasons.append(f"receta S2 origin {origin!r} != paquete {name!r}")
        if not isinstance(out_path, str) or not out_path.startswith("/"):
            reasons.append("binding.outPath inválido")
        else:
            base = out_path.rsplit("/", 1)[-1]
            if f"-termux-{attr}-" not in base:
                reasons.append(
                    f"binding.outPath no corresponde a termux-{attr}")
            version = binding.get("version")
            if isinstance(version, str) and version:
                if not base.endswith(f"-{version}-{arch}"):
                    reasons.append(
                        f"binding.outPath no termina en -{version}-{arch}")
            else:
                reasons.append("binding.version inválido")
        if binding.get("arch") != arch:
            reasons.append(
                f"binding.arch {binding.get('arch')!r} != {arch}")
        if spec.get("version") is not None and spec.get("version") != binding.get("version"):
            reasons.append("binding.version difiere de la versión de la receta")
        if not nar_hash_ok(binding.get("narHash")):
            reasons.append("binding.narHash ausente o con formato inválido")
        for field in ("recipeHash", "transformHash"):
            if not hex64_ok(binding.get(field)):
                reasons.append(f"binding.{field} no es sha256 hex de 64")
        scripts = binding.get("scripts")
        if not isinstance(scripts, dict) or not scripts or any(
                not isinstance(k, str) or not k or not hex64_ok(v)
                for k, v in scripts.items()):
            reasons.append("binding.scripts incompleto o inválido")
        else:
            canonical = set(S2_SCRIPTS)
            declared = set(scripts)
            if declared != canonical:
                missing = sorted(canonical - declared)
                extra = sorted(declared - canonical)
                parts = []
                if missing:
                    parts.append("faltan " + ",".join(missing))
                if extra:
                    parts.append("sobran " + ",".join(extra))
                reasons.append(
                    "binding.scripts debe contener exactamente "
                    f"{','.join(sorted(canonical))} ({'; '.join(parts)})")
            for script_name, expected in sorted(scripts.items()):
                if ("/" in script_name or "\\" in script_name
                        or script_name in (".", "..")
                        or ".." in Path(script_name).parts):
                    reasons.append(
                        f"binding.scripts.{script_name} ruta inválida")
                    continue
                if scripts_dir is not None:
                    script_path = scripts_dir / script_name
                    if not script_path.is_file():
                        reasons.append(
                            f"binding.scripts.{script_name} ausente en "
                            "--scripts-dir")
                    else:
                        try:
                            actual = hashlib.sha256(
                                script_path.read_bytes()).hexdigest()
                        except OSError as exc:
                            reasons.append(
                                f"binding.scripts.{script_name} ilegible: {exc}")
                        else:
                            if actual != expected:
                                reasons.append(
                                    f"binding.scripts.{script_name} no "
                                    "coincide con el archivo real")
        tools = binding.get("tools")
        if not isinstance(tools, dict) or not tools:
            reasons.append("binding.tools incompleto")
        else:
            spec_host_tools = spec.get("hostTools", [])
            if not isinstance(spec_host_tools, list):
                reasons.append(
                    "spec.hostTools inválido: debe ser lista "
                    f"(recibido {type(spec_host_tools).__name__})")
            elif any(not isinstance(t, str) or not t for t in spec_host_tools):
                reasons.append("spec.hostTools inválido: elementos no str")
            elif set(spec_host_tools) != set(tools):
                reasons.append(
                    "binding.tools no coincide exactamente con "
                    "spec.hostTools ("
                    f"spec={sorted(set(spec_host_tools))}, "
                    f"binding={sorted(tools)})")
            for tool_name, tool in sorted(tools.items()):
                if not isinstance(tool, dict):
                    reasons.append(f"binding.tools.{tool_name} inválido")
                    continue
                for field in HOST_TOOL_KEYS:
                    value = tool.get(field)
                    if not isinstance(value, str) or not value.strip():
                        reasons.append(
                            f"binding.tools.{tool_name}.{field} ausente")
                if not hex64_ok(tool.get("artifactSha256")):
                    reasons.append(
                        f"binding.tools.{tool_name}.artifactSha256 inválido")
                if not hex64_ok(tool.get("binarySha256")):
                    reasons.append(
                        f"binding.tools.{tool_name}.binarySha256 inválido")
                if not str(tool.get("path", "")).startswith("/"):
                    reasons.append(
                        f"binding.tools.{tool_name}.path no absoluto")
                pinned = host_tools.get(tool_name)
                if not isinstance(pinned, dict):
                    reasons.append(
                        f"binding.tools.{tool_name} no está en hostTools")
                else:
                    for field in HOST_TOOL_KEYS:
                        if tool.get(field) != pinned.get(field):
                            reasons.append(
                                f"binding.tools.{tool_name}.{field} no "
                                "coincide con hostTools")

        # 1) El outPath publicado debe existir en el índice con el NarHash exacto.
        if isinstance(out_path, str) and out_path:
            index_info = by_path.get(out_path)
            if index_info is None:
                contradictions.append(
                    f"verified-s2-sin-narinfo-en-indice:{name}:{out_path}")
                reasons.append("binding.outPath ausente del índice publicado")
            else:
                index_hash = index_info.get("narHash") or ""
                if index_hash != binding.get("narHash"):
                    contradictions.append(
                        f"verified-s2-binding-narhash-no-coincide-con-indice:{name}")
                    reasons.append("binding.narHash no coincide con el índice")
                else:
                    evidence.append(
                        f"s2-index:{out_path}:{index_hash}")

        # 2) Atadura explícita al checkpoint: outPath idéntico o mismo
        #    origen/versión/arquitectura del paquete S1.
        if cp is None:
            contradictions.append(f"verified-s2-sin-paquete-publicado:{name}")
            reasons.append("sin entrada en checkpoint")
        else:
            cp_version = cp.get("version")
            if not isinstance(cp_version, str) or not cp_version:
                contradictions.append(
                    f"verified-s2-checkpoint-sin-version:{name}")
                reasons.append("checkpoint sin versión para atar el binding")
            elif binding.get("version") != cp_version:
                contradictions.append(
                    "verified-s2-binding-version-no-coincide-con-checkpoint:"
                    f"{name}:{binding.get('version')}!={cp_version}")
                reasons.append(
                    f"binding.version {binding.get('version')!r} != "
                    f"checkpoint.version {cp_version!r}")
            if cp.get("arch") != arch:
                contradictions.append(
                    f"verified-s2-checkpoint-arch-no-coincide:{name}")
                reasons.append("checkpoint.arch != --arch")
            if isinstance(out_path, str) and out_path == cp.get("output"):
                evidence.append(f"s2-checkpoint-directo:{cp['output']}")
            else:
                cp_base = str(cp.get("output", "")).rsplit("/", 1)[-1]
                versions = {cp_version} if isinstance(cp_version, str) else set()
                if isinstance(cp_version, str):
                    versions.add(cp_version.replace(":", "_"))
                tied = any(
                    cp_base.endswith(f"-termux-{pname}-{ver}-{arch}")
                    for pname in {name, safe_name}
                    for ver in versions if ver)
                if cp_version and binding.get("version") == cp_version and tied:
                    evidence.append(f"s2-checkpoint-origen:{cp['output']}")
                else:
                    contradictions.append(
                        f"verified-s2-binding-no-coincide-con-checkpoint:{name}:"
                        f"{cp.get('output')}")
                    reasons.append(
                        "binding.outPath distinto del checkpoint y el "
                        "checkpoint no coincide en origen/versión/arch")

    if reasons:
        contradictions.append(
            f"verified-s2-binding-invalido:{name}: " + "; ".join(reasons))
        return {"ok": False, "reasons": reasons, "evidence": evidence,
                "contradictions": sort_unique(contradictions)}

    evidence.extend([
        f"s2-recipe:{spec.get('source', '')}" if spec.get("source") else
        "s2-recipe",
        f"s2-run:{spec.get('run')}",
        f"s2-binding:{binding['outPath']}",
        f"s2-narHash:{binding['narHash']}",
    ])
    reason = (
        f"binding S2 publicado y atado al checkpoint para {arch}: "
        f"{binding['outPath']} (run {spec.get('run')})")
    return {"ok": True, "reasons": [reason], "evidence": sort_unique(evidence),
            "contradictions": sort_unique(contradictions)}

def head_ok(url: str) -> bool:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status == 200
    except Exception:
        return False


# --- Evaluación por paquete ---

def layer(ok: bool, reason: str, evidence=()) -> dict:
    return {"ok": bool(ok), "reason": reason,
            "evidence": sort_unique([e for e in evidence if e])}


def check_closure(root_name: str, root_entry: dict, ctx: dict) -> dict:
    """Cierre transitivo completo según las dependencias del checkpoint.

    Fail-closed: exige que cada arista (directa y transitiva) tenga narinfo y
    asset (si se pasó --assets), que cada dependencia tenga metadatos de
    dependencias (entrada no legacy en el checkpoint) y detecta ciclos. Un
    índice sin metadatos suficientes no demuestra cierre completo.
    """
    checkpoint = ctx["checkpoint"]
    by_path = ctx["by_path"]
    assets = ctx["assets"]
    output_to_name = ctx.get("output_to_name", {})
    missing_index: set[str] = set()
    missing_assets: set[str] = set()
    missing_metadata: set[str] = set()
    cycles: set[str] = set()
    nodes: set[str] = {root_name}
    color: dict[str, int] = {}

    def visit(pkg_name: str, deps: list[str]) -> None:
        color[pkg_name] = 1
        for path in deps:
            info = by_path.get(path)
            if info is None:
                missing_index.add(path)
                continue
            if assets is not None:
                asset_name = info["url"].rsplit("/", 1)[-1]
                if asset_name not in assets:
                    missing_assets.add(asset_name)
            dep_name = output_to_name.get(path)
            dep_entry = checkpoint.get(dep_name) if dep_name else None
            if dep_name is None or dep_entry is None or dep_entry["legacy"]:
                missing_metadata.add(path)
                continue
            nodes.add(dep_name)
            if color.get(dep_name) == 1:
                cycles.add(dep_name)
                continue
            if color.get(dep_name) == 2:
                continue
            visit(dep_name, dep_entry["deps"])
        color[pkg_name] = 2

    visit(root_name, root_entry["deps"])

    errors: list[str] = []
    reasons: list[str] = []
    if missing_index:
        errors.append(
            f"cierre-incompleto:{root_name}:"
            + ",".join(sorted(missing_index)))
        reasons.append("dependencias ausentes del índice: "
                       + ",".join(sorted(missing_index)))
    if missing_assets:
        errors.append(
            f"cierre-sin-assets:{root_name}:"
            + ",".join(sorted(missing_assets)))
        reasons.append("assets ausentes: " + ",".join(sorted(missing_assets)))
    if missing_metadata:
        errors.append(
            f"cierre-no-verificable:{root_name}:"
            + ",".join(sorted(missing_metadata)))
        reasons.append("sin metadatos de dependencias: "
                       + ",".join(sorted(missing_metadata)))
    if cycles:
        errors.append(
            f"cierre-ciclico:{root_name}:" + ",".join(sorted(cycles)))
        reasons.append("ciclo de dependencias: " + ",".join(sorted(cycles)))
    if errors:
        return {
            "ok": False,
            "reason": "cierre no instalable: " + "; ".join(reasons),
            "evidence": [],
            "errors": errors,
        }
    n_deps = len(nodes) - 1
    return {
        "ok": True,
        "reason": (
            f"published + cierre transitivo completo ({n_deps} "
            "dependencia(s) transitiva(s))"),
        "evidence": [f"closure:{n_deps}"],
        "errors": [],
    }


def evaluate_package(name: str, ctx: dict) -> dict:
    arch = ctx["arch"]
    cp = ctx["checkpoint"].get(name)
    nar = ctx["by_path"].get(cp["output"]) if cp else None
    issue = None
    raw_issue = ctx["known_issues"].get(name)
    if raw_issue is not None and arch in raw_issue["arches"]:
        issue = raw_issue
    ev = ctx["evidence"].get(name, {})
    s2_spec = ctx["s2"].get(name)
    canary_names = ctx["canaries"]["canaries"]
    s2_canaries = ctx["canaries"]["s2_canaries"]

    errors: list[str] = list(ctx["evidence_errors"].get(name, []))
    contradictions: list[str] = []
    layers: dict[str, dict] = {}

    # 0) versión efectiva: checkpoint (preferente) o catalog.tsv publicado.
    #    Conflicto entre ambos ⇒ error fail-closed. El catálogo solo resuelve
    #    versión; las dependencias/cierre siguen saliendo del checkpoint.
    cat_entry = ctx["catalog"].get(name)
    checkpoint_version = (cp["version"]
                          if cp and isinstance(cp.get("version"), str)
                          and cp["version"] else None)
    catalog_store_conflict = (
        cp is not None and cat_entry is not None
        and cat_entry["store_path"] != cp["output"])
    if catalog_store_conflict:
        errors.append(
            f"catalog-tsv-storepath-conflict:{name}: checkpoint="
            f"{cp['output']} catalog-tsv={cat_entry['store_path']}")
    # La fila con storePath ajeno no aporta versión (fail-closed).
    catalog_version = (cat_entry["version"]
                       if cat_entry and not catalog_store_conflict else None)
    version_conflict = False
    if (cp is not None and checkpoint_version and catalog_version
            and compare_versions(checkpoint_version, catalog_version) != 0):
        version_conflict = True
        errors.append(
            f"catalog-tsv-version-conflict:{name}: checkpoint="
            f"{checkpoint_version} catalog-tsv={catalog_version}")
    resolved_version = checkpoint_version or catalog_version
    declared_canary_version = ctx["canaries"].get("versions", {}).get(name)
    if declared_canary_version and cp is not None:
        if resolved_version is None:
            errors.append(
                f"canary-version-unverifiable:{name}: declarada "
                f"{declared_canary_version} sin versión en checkpoint ni "
                "catalog-tsv")
        elif compare_versions(resolved_version,
                              declared_canary_version) != 0:
            errors.append(
                f"canary-version-mismatch:{name}: declarada "
                f"{declared_canary_version} != catálogo {resolved_version}")
    cp_eff = None
    if cp is not None:
        cp_eff = dict(cp)
        if effective := resolved_version:
            cp_eff["version"] = effective

    # 1) published
    pub_ok = False
    pub_reason = ""
    pub_ev: list[str] = []
    if cp is None:
        pub_reason = "sin entrada en el checkpoint para la arquitectura"
    else:
        pub_ev.append(f"checkpoint:{cp['output']}")
        if nar is None:
            pub_reason = f"narinfo ausente en el índice para {cp['output']}"
            errors.append(f"narinfo-ausente:{cp['output']}")
        else:
            pub_ev.append(f"narinfo:{nar['storePath']}")
            pub_ev.append(f"narHash:{nar['narHash']}")
            asset_problem = ""
            if ctx["assets"] is not None:
                asset_name = nar["url"].rsplit("/", 1)[-1]
                if asset_name not in ctx["assets"]:
                    asset_problem = f"asset ausente en inventario: {asset_name}"
                    errors.append(f"asset-ausente:{asset_name}")
                else:
                    pub_ev.append(f"asset:{asset_name}")
            if asset_problem:
                pub_reason = asset_problem
            elif ctx["do_http"]:
                base = ctx["base_url"].rstrip("/")
                hash_part = cp["output"].rsplit("/", 1)[-1].split("-", 1)[0]
                narinfo_url = f"{base}/{hash_part}.narinfo"
                nar_url = nar["url"]
                if head_ok(narinfo_url) and head_ok(nar_url):
                    pub_ok = True
                    pub_reason = "HEAD 200 en narinfo y NAR publicados"
                    pub_ev.append(f"http:{narinfo_url}")
                    pub_ev.append(f"http:{nar_url}")
                else:
                    pub_reason = "HEAD fallido en narinfo o NAR publicados"
                    errors.append(f"head-fallido:{name}")
            else:
                pub_ok = True
                pub_reason = "checkpoint + narinfo publicado"
    layers["published"] = layer(pub_ok, pub_reason, pub_ev)

    # 2) known-issue reproducibility (constraint contra versión REAL del catálogo)
    issue_ev: list[str] = []
    issue_active = None
    if issue is not None:
        if issue["evidence"]:
            issue_ev.append(f"known-issue:{issue['evidence']}")
        constraint = issue["constraint"]
        if constraint is not None:
            dep = constraint["dependency"]
            op = constraint["op"]
            required = constraint["required"]
            declared = constraint["available"]
            dep_entry = ctx["checkpoint"].get(dep)
            dep_cp_version = (
                dep_entry["version"]
                if dep_entry and isinstance(dep_entry.get("version"), str)
                and dep_entry["version"] else None)
            dep_cat_entry = ctx["catalog"].get(dep)
            dep_cat_version = (dep_cat_entry["version"]
                               if dep_cat_entry else None)
            dep_store_conflict = (
                dep_entry is not None and dep_cat_entry is not None
                and dep_cat_entry["store_path"] != dep_entry["output"])
            if dep_store_conflict:
                errors.append(
                    f"catalog-tsv-storepath-conflict:{dep}: checkpoint="
                    f"{dep_entry['output']} catalog-tsv="
                    f"{dep_cat_entry['store_path']}")
            dep_conflict = dep_store_conflict
            if (not dep_store_conflict and dep_entry is not None
                    and dep_cp_version and dep_cat_version
                    and compare_versions(dep_cp_version,
                                         dep_cat_version) != 0):
                dep_conflict = True
                errors.append(
                    f"catalog-tsv-version-conflict:{dep}: checkpoint="
                    f"{dep_cp_version} catalog-tsv={dep_cat_version}")
            actual = (None if dep_conflict
                      else (dep_cp_version or dep_cat_version))
            if dep_conflict:
                pass  # ya hay error de coherencia; no se prueba el constraint
            elif actual is None:
                errors.append(
                    f"known-issue-unverifiable:{name}:dependencia {dep} "
                    "ausente del checkpoint/catalog-tsv (no se usa el valor "
                    "declarado)")
            else:
                if declared and compare_versions(declared, actual) != 0:
                    errors.append(
                        f"known-issue-desactualizado:{name}:{dep}: declarado "
                        f"{declared} != catálogo {actual}")
                if version_satisfies(actual, op, required):
                    errors.append(
                        f"known-issue-no-reproducible:{name}: {dep} "
                        f"({op} {required}) sí lo satisface {actual}")
                else:
                    issue_ev.append(
                        f"constraint:{dep} ({op} {required}) no satisfecho "
                        f"por {actual}")
                    if declared:
                        issue_ev.append(
                            f"constraint-declarado:{dep}={declared}")
                    issue_active = issue
        else:
            issue_active = issue

    # 3) installable (cierre transitivo completo sobre el grafo disponible)
    inst_ok = False
    inst_reason = ""
    inst_ev: list[str] = []
    if issue_active is not None and "installable" in issue_active["affects"]:
        inst_reason = (f"known-issue {issue_active['kind']}: "
                       f"{issue_active['reason']}")
        inst_ev.extend(issue_ev)
    elif not pub_ok:
        inst_reason = "requiere published"
    elif cp["legacy"]:
        inst_reason = ("checkpoint legacy (3 columnas) sin dependencias: "
                       "cierre no verificable")
    else:
        closure = check_closure(name, cp, ctx)
        if closure["ok"]:
            inst_ok = True
            inst_reason = closure["reason"]
            inst_ev.extend(closure["evidence"])
        else:
            inst_reason = closure["reason"]
            errors.extend(closure["errors"])
    layers["installable"] = layer(inst_ok, inst_reason, inst_ev)

    # 4) executable
    def ev_entries(kind: str):
        return ev.get(kind, [])

    exec_pass = [e for e in ev_entries("executable") if e["status"] == "pass"]
    exec_fail = [e for e in ev_entries("executable") if e["status"] == "fail"]
    exec_skip = [e for e in ev_entries("executable") if e["status"] == "skip"]
    exec_ok = False
    exec_reason = ""
    exec_ev: list[str] = []
    if exec_pass and exec_fail:
        contradictions.append(
            f"evidencia-conflictiva:executable:{name}")
        exec_reason = "evidencia ejecutable conflictiva (pass y fail)"
    elif exec_pass:
        exec_ev.extend(
            f"evidencia:{e['source']}:run={e['run']}:date={e['date']}:{e['evidence']}"
            for e in exec_pass)
        if not inst_ok:
            contradictions.append(
                f"evidencia-executable-sin-cierre-instalable:{name}")
            exec_reason = (
                "evidencia ejecutable PASS sin cierre instalable "
                "(fail-closed)")
        elif issue_active is not None and issue_active["kind"] == "incompatible":
            exec_reason = f"incompatible: {issue_active['reason']}"
        else:
            exec_ok = True
            exec_reason = (
                f"evidencia ejecutable PASS (run {exec_pass[-1]['run']})")
    elif exec_fail:
        exec_reason = (
            f"evidencia ejecutable FAIL (run {exec_fail[-1]['run']})")
    elif exec_skip:
        exec_reason = (
            f"evidencia ejecutable SKIP (run {exec_skip[-1]['run']})")
    else:
        exec_reason = "sin evidencia ejecutable"
    layers["executable"] = layer(exec_ok, exec_reason, exec_ev)

    # 5) functional
    func_pass = [e for e in ev_entries("functional") if e["status"] == "pass"]
    func_fail = [e for e in ev_entries("functional") if e["status"] == "fail"]
    func_skip = [e for e in ev_entries("functional") if e["status"] == "skip"]
    func_ok = False
    func_reason = ""
    func_ev: list[str] = []
    if func_pass and func_fail:
        contradictions.append(f"evidencia-conflictiva:functional:{name}")
        func_reason = "evidencia funcional conflictiva (pass y fail)"
    elif func_pass:
        func_ev.extend(
            f"evidencia:{e['source']}:run={e['run']}:date={e['date']}:{e['evidence']}"
            for e in func_pass)
        if not exec_ok:
            contradictions.append(
                f"evidencia-functional-sin-ejecutable:{name}")
            func_reason = (
                "evidencia funcional PASS sin evidencia ejecutable "
                "(fail-closed)")
        elif issue_active is not None and issue_active["kind"] in ("incompatible", "partial"):
            func_reason = f"{issue_active['kind']}: {issue_active['reason']}"
        else:
            func_ok = True
            func_reason = (
                f"evidencia funcional PASS (run {func_pass[-1]['run']})")
    elif func_fail:
        func_reason = f"evidencia funcional FAIL (run {func_fail[-1]['run']})"
    elif func_skip:
        func_reason = f"evidencia funcional SKIP (run {func_skip[-1]['run']})"
    else:
        func_reason = "sin evidencia funcional"
    layers["functional"] = layer(func_ok, func_reason, func_ev)

    # 6) autonomous-verified (S2)
    auto_ok = False
    auto_reason = "sin receta S2"
    auto_ev: list[str] = []
    if s2_spec is not None:
        res = validate_s2_package(
            name, s2_spec, ctx["s2_host_tools"], arch, ctx["by_path"],
            cp_eff, ctx.get("scripts_dir"))
        contradictions.extend(res["contradictions"])
        auto_ev.extend(res["evidence"])
        auto_reason = "; ".join(res["reasons"]) if res["reasons"] else ""
        if res["ok"]:
            if not pub_ok:
                contradictions.append(
                    f"verified-s2-sin-paquete-publicado:{name}")
                auto_reason = (
                    "binding S2 válido pero el paquete no está published "
                    "(fail-closed)")
            else:
                auto_ok = True
    layers["autonomous_verified"] = layer(auto_ok, auto_reason, auto_ev)

    # known-issue (aplicado y verificado) vs capas superiores
    if issue_active is not None and issue_active["kind"] == "incompatible":
        for lname, display in (("executable", "executable"),
                               ("functional", "functional"),
                               ("autonomous_verified", "autonomous-verified")):
            if layers[lname]["ok"]:
                contradictions.append(
                    f"known-issue-incompatible-vs-{display}:{name}")
    elif issue_active is not None and issue_active["kind"] == "partial":
        for lname, display in (("functional", "functional"),
                               ("autonomous_verified", "autonomous-verified")):
            if layers[lname]["ok"]:
                contradictions.append(
                    f"known-issue-partial-vs-{display}:{name}")

    # Ausencia / referencias huérfanas
    catalog_present = cp is not None or nar is not None
    if not catalog_present:
        errors.append(f"ausente:{name}:sin entrada en checkpoint/índice")
        if issue is not None:
            errors.append(f"known-issue-sin-paquete:{name}")
        if ev:
            errors.append(f"evidencia-sin-paquete:{name}")
        if s2_spec is not None:
            errors.append(f"s2-sin-paquete:{name}")
        state = "absent"
    elif contradictions:
        state = "invalid"
    elif issue_active is not None:
        state = issue_active["kind"]
    else:
        state = ""
        for st, lname in (("autonomous-verified", "autonomous_verified"),
                          ("functional", "functional"),
                          ("executable", "executable"),
                          ("installable", "installable"),
                          ("published", "published")):
            if layers[lname]["ok"]:
                state = st
                break
        if not state:
            state = "partial"

    if name in canary_names or name in s2_canaries:
        # La pertenencia a canarios no cambia la capa; solo se anota aparte.
        pass

    known_issue_out = None
    if issue is not None:
        known_issue_out = {
            "kind": issue["kind"],
            "reason": issue["reason"],
            "evidence": issue["evidence"],
            "affects": issue["affects"],
            "applied": issue_active is not None,
        }

    out = {
        "state": state,
        "families": ctx["canaries"]["family_of"].get(name, []),
        "canary": name in canary_names,
        "s2_canary": name in s2_canaries,
        "store_path": cp["output"] if cp else None,
        "version": resolved_version if cp else None,
        "legacy_checkpoint": bool(cp and cp["legacy"]),
        "layers": layers,
        "known_issue": known_issue_out,
        "errors": sort_unique(errors),
        "contradictions": sort_unique(contradictions),
    }
    return out


# --- Filtros ---

def parse_names(value: str | None) -> list[str]:
    if not value:
        return []
    parts = re.split(r"[,\s]+", value.strip())
    return sort_unique([p for p in parts if p])


def load_changed_source(path: Path, arch: str) -> dict:
    """Carga el origen de --changed-from (TSV previo o informe JSON previo)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"changed-from: no se pudo leer {path}: {exc}")
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            doc = json.loads(text)
        except ValueError as exc:
            raise InputError(f"changed-from: JSON inválido: {exc}")
        if not isinstance(doc, dict) or "packages" not in doc:
            raise InputError(
                "changed-from: informe JSON sin objeto 'packages'")
        previous = doc["packages"]
        if not isinstance(previous, dict):
            raise InputError("changed-from: 'packages' debe ser objeto")
        return {"kind": "json", "previous": previous}

    prev_entries: dict[str, dict] = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3 or parts[2] != arch:
            continue
        prev_entries[parts[0]] = {
            "output": parts[1],
            "version": parts[3] if len(parts) > 3 and parts[3] else None,
            "deps": parts[6].split() if len(parts) > 6 and parts[6] else [],
            "legacy": len(parts) < 7,
        }
    return {"kind": "tsv", "previous": prev_entries}


def build_changed_fn(source: dict, checkpoint: dict):
    """Callable name->bool; incluye paquetes desaparecidos respecto al previo."""
    previous = source["previous"]
    if source["kind"] == "json":
        def signature(rec: dict) -> dict:
            return {
                "state": rec.get("state"),
                "store_path": rec.get("store_path"),
                "layers": {
                    k: {
                        "ok": (rec.get("layers") or {}).get(k, {}).get("ok"),
                        "reason": (rec.get("layers") or {}).get(k, {}).get("reason"),
                    } for k in LAYER_NAMES
                },
                "known_issue": ((rec.get("known_issue") or {}).get("kind")
                                if rec.get("known_issue") else None),
                "errors": rec.get("errors", []),
                "contradictions": rec.get("contradictions", []),
            }

        def changed_json(name: str, rec: dict) -> bool:
            old = previous.get(name)
            if not isinstance(old, dict):
                return True
            return signature(old) != signature(rec)

        return changed_json

    def changed_tsv(name: str, rec: dict) -> bool:
        cur = checkpoint.get(name)
        old = previous.get(name)
        if cur is None:
            # Cualquier nombre del universo ausente del checkpoint actual debe
            # seleccionarse y reportarse absent/error (también --only ghost).
            return True
        if old is None:
            return True
        return (old["output"] != cur["output"]
                or old["version"] != cur["version"]
                or old["deps"] != cur["deps"]
                or old["legacy"] != cur["legacy"])

    return changed_tsv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Validador incremental del catálogo publicado (M20 §3)",
        epilog=(
            "Límites: recipeHash/transformHash no se recalculan offline; "
            "binding.scripts se recomputa solo con --scripts-dir; "
            "binding.tools se contrasta con hostTools (no se ejecuta); "
            "sin --base-url no hay red."))
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--catalog-tsv", type=Path,
                    help="catálogo publicado (name, version, storePath) para "
                         "resolver versiones de entradas legacy y validar "
                         "known-issues/canarios (no aporta deps/cierre)")
    ap.add_argument("--index", required=True, type=Path,
                    help="índice publicado: directorio *.narinfo o tar.gz")
    ap.add_argument("--arch", default="x86_64", choices=ARCHS)
    ap.add_argument("--assets", type=Path, action="append", default=[])
    ap.add_argument("--evidence", type=Path, action="append", default=[])
    ap.add_argument("--s2-recipe", type=Path)
    ap.add_argument("--known-issues", type=Path)
    ap.add_argument("--canaries", type=Path)
    ap.add_argument("--base-url")
    ap.add_argument("--scripts-dir", type=Path,
                    help="directorio scripts/ para recomputar sha256 de "
                         "binding.scripts (si se omite, solo se valida formato)")
    ap.add_argument("--only")
    ap.add_argument("--family")
    ap.add_argument("--changed-from", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    try:
        checkpoint = load_checkpoint(args.checkpoint, args.arch)
        catalog_tsv = (load_catalog_tsv(args.catalog_tsv)
                       if args.catalog_tsv else {})
        by_path, index_errors = load_index(args.index)
        assets = load_assets(args.assets)
        canaries = (load_canaries(args.canaries) if args.canaries
                    else {"families": [], "family_members": {},
                          "family_of": {}, "canaries": [],
                          "s2_canaries": [], "versions": {}})
        known_issues = (load_known_issues(args.known_issues)
                        if args.known_issues else {})
        evidence_doc = (load_evidence(args.evidence, args.arch)
                        if args.evidence else {"evidence": {}, "errors": {}})
        s2_doc = (load_s2_recipe(args.s2_recipe) if args.s2_recipe
                  else {"source": "", "hostTools": {}, "packages": {}})
        only_names = parse_names(args.only)
        family_names = parse_names(args.family)
        if family_names:
            known_fams = set(canaries["families"])
            unknown_fams = [f for f in family_names if f not in known_fams]
            if unknown_fams:
                raise InputError(
                    "familia(s) desconocida(s) en --family: "
                    + ",".join(unknown_fams))
        if args.scripts_dir is not None and not args.scripts_dir.is_dir():
            raise InputError(
                f"--scripts-dir no es un directorio: {args.scripts_dir}")
        changed_source = None
        if args.changed_from:
            changed_source = load_changed_source(args.changed_from, args.arch)
    except InputError as exc:
        sys.stderr.write(f"validate-catalog: {exc}\n")
        return 2

    # Universo de paquetes referenciados (incluye desaparecidos del previo para
    # poder reportarlos absent/error en el run focalizado).
    universe: set[str] = set(checkpoint)
    universe.update(known_issues)
    universe.update(evidence_doc["evidence"])
    universe.update(evidence_doc["errors"])
    universe.update(s2_doc["packages"])
    universe.update(canaries["canaries"])
    universe.update(canaries["s2_canaries"])
    universe.update(only_names)
    if changed_source is not None:
        universe.update(changed_source["previous"])

    # Alcance previo para decidir si se hace HEAD (solo si --base-url).
    family_union: set[str] | None = None
    if family_names:
        family_union = set()
        for fam in family_names:
            family_union.update(canaries["family_members"].get(fam, []))
    pre_scope = set(universe)
    if only_names:
        pre_scope &= set(only_names)
    if family_union is not None:
        pre_scope &= family_union

    evidence_by_pkg = evidence_doc["evidence"]
    evidence_errors = evidence_doc["errors"]
    ctx = {
        "arch": args.arch,
        "checkpoint": checkpoint,
        "catalog": catalog_tsv,
        "by_path": by_path,
        "output_to_name": {entry["output"]: name
                           for name, entry in checkpoint.items()},
        "assets": assets,
        "canaries": canaries,
        "known_issues": known_issues,
        "evidence": evidence_by_pkg,
        "evidence_errors": evidence_errors,
        "s2": s2_doc["packages"],
        "s2_host_tools": s2_doc["hostTools"],
        "scripts_dir": args.scripts_dir,
        "base_url": args.base_url,
        "do_http": False,
    }

    records: dict[str, dict] = {}
    for name in sorted(universe):
        ctx["do_http"] = bool(args.base_url) and name in pre_scope
        records[name] = evaluate_package(name, ctx)

    changed_fn = (build_changed_fn(changed_source, checkpoint)
                  if changed_source is not None else None)

    selected = set(universe)
    if only_names:
        selected &= set(only_names)
    if family_union is not None:
        selected &= family_union
    if changed_fn is not None:
        selected = {n for n in selected if changed_fn(n, records[n])}

    # Cualquier paquete explícitamente pedido con --only que ni existía en el
    # universo se añadió arriba; queda en selected igualmente.
    selected_sorted = sorted(selected)
    package_out = {name: records[name] for name in selected_sorted}

    by_state = {st: 0 for st in STATES}
    pkg_errors = 0
    pkg_contradictions = 0
    for name in selected_sorted:
        rec = records[name]
        by_state[rec["state"]] = by_state.get(rec["state"], 0) + 1
        pkg_errors += len(rec["errors"])
        pkg_contradictions += len(rec["contradictions"])

    by_family: dict[str, dict] = {}
    for fam in canaries["families"]:
        fam_members = set(canaries["family_members"].get(fam, []))
        fam_selected = [n for n in selected_sorted if n in fam_members]
        fam_states = {st: 0 for st in STATES}
        fam_errors = 0
        fam_contradictions = 0
        for name in fam_selected:
            rec = records[name]
            fam_states[rec["state"]] = fam_states.get(rec["state"], 0) + 1
            fam_errors += len(rec["errors"])
            fam_contradictions += len(rec["contradictions"])
        by_family[fam] = {
            "selected": len(fam_selected),
            "by_state": fam_states,
            "errors": fam_errors,
            "contradictions": fam_contradictions,
        }

    global_errors = sort_unique(index_errors)
    ok = (not global_errors and pkg_errors == 0
          and pkg_contradictions == 0)

    report = {
        "schema": SCHEMA,
        "validator": "validate-catalog",
        "arch": args.arch,
        "filters": {
            "only": only_names,
            "families": family_names,
            "changed_from": (str(args.changed_from)
                             if args.changed_from else None),
        },
        "inputs": {
            "checkpoint_entries": len(checkpoint),
            "catalog_tsv_entries": len(catalog_tsv),
            "narinfos": len(by_path),
            "assets": len(assets) if assets is not None else None,
            "evidence_manifests": len(args.evidence),
            "s2_packages": len(s2_doc["packages"]),
            "known_issues": len(known_issues),
            "families": len(canaries["families"]),
        },
        "summary": {
            "ok": ok,
            "selected": len(selected_sorted),
            "total": len(universe),
            "by_state": by_state,
            "by_family": by_family,
            "errors": pkg_errors + len(global_errors),
            "contradictions": pkg_contradictions,
        },
        "validation_limits": [
            "recipeHash y transformHash no se recalculan offline: requieren "
            "reconstruir la derivación/adaptación",
            "binding.scripts se recomputa contra --scripts-dir solo si se "
            "pasa; si se omite solo se valida su formato sha256",
            "binding.tools se contrasta con hostTools de la receta; no se "
            "ejecuta la herramienta",
            "sin --base-url no se hace ninguna petición de red",
            "catalog-tsv solo resuelve versiones (y contraste de conflictos); "
            "las dependencias/cierre salen del checkpoint",
        ],
        "global_errors": global_errors,
        "packages": package_out,
    }
    text = json.dumps(report, indent=2, sort_keys=True,
                      ensure_ascii=False) + "\n"
    sys.stdout.write(text)
    if args.out:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(f"validate-catalog: --out: {exc}\n")
            return 2
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
