#!/usr/bin/env python3
"""Recupera metadatos de dependencias del checkpoint desde un artefacto publicado.

No reconstruye paquetes ni modifica el catálogo publicado. Toma un checkpoint
del catálogo (``catalog-done-<arch>.tsv``) y el ``catalog.json`` ya publicado
(dentro de ``termux-flake.tar.gz`` o como fichero suelto) y produce un
checkpoint TSV con las dependencias resueltas a store paths.

Qué hace
  - Valida el checkpoint: columnas (3 legacy o 7 completas), nombres y outputs
    únicos, arquitectura, sin líneas corruptas.
  - Carga ``catalog.json`` (schema=1) y valida que su ``arch`` coincida.
  - Empareja cada paquete del checkpoint con su entrada del catálogo por
    clave, ``aptName``, ``name`` o normalización (``.`` -> ``_``, el mismo
    saneado de atributo Nix que ``gen-flake.py``). Falla cerrado si hay
    ambigüedad, nombre/versión/outPath no coinciden o una dependencia no
    mapea.
  - Resuelve ``deps`` (nombres de paquete del catálogo) a store paths del
    checkpoint, en el orden que declara ``catalog.json``; rechaza duplicados y
    ciclos.
  - Entradas legacy (3 columnas): escribe 7 columnas con
      * ``version``: la existente o la de ``catalog.json``/``--catalog-tsv``
        (fail-closed si no hay ninguna),
      * ``sha256``: vacío (no se inventa; ``catalog.json`` no lo publica),
      * ``conv``: ``deps-recovered-catalog-json`` (marca explícita de
        metadatos recuperados),
      * ``deps``: store paths resueltos.
  - Entradas completas (7 columnas): conserva ``version``/``sha256``/``conv``
    existentes; si una dependencia apunta a un store path obsoleto la
    sustituye por el resuelto actual (se reporta como ``stale`` reparada).
  - Entradas del checkpoint ausentes de ``catalog.json``: las legacy se
    conservan en 3 columnas (no se inventan dependencias) y se reportan como
    no recuperables; las completas se conservan si todas sus dependencias
    apuntan a outputs presentes en el checkpoint.

Salida: TSV en el mismo orden de paquetes que la entrada. Determinista byte a
byte. Si hay cualquier conflicto/error sale con código 1 y NO escribe ``--out``.
``--out`` no puede ser ninguna de las entradas (nunca modifica la entrada).

Fallback de otra arquitectura (repetible; solo nombres/deps/versiones, nunca
sus outPaths): ``--fallback-flake-tar FILE`` / ``--fallback-catalog-json FILE``
resuelven paquetes cuyo nombre falta en el catálogo primario. Exige que la
versión del fallback coincida con la del checkpoint y/o ``--catalog-tsv``
(fail-closed si difieren o faltan; si el checkpoint legacy no tiene versión y
tampoco se pasa ``--catalog-tsv``, usa la del fallback y lo registra en
``fallback_used``). Las deps del fallback se resuelven siempre contra outputs
del checkpoint objetivo. Una entrada completa con deps conflictivas es
fail-closed y se reporta; ``--skip-fallback-conflicts`` permite, de forma
explícita, dejar el paquete sin recuperar y listarlo en ``fallback_conflicts``.

Uso:
  recover-catalog-deps.py --checkpoint catalog-done-x86_64.tsv \
      --flake-tar termux-flake.tar.gz --member ./catalog.json \
      --catalog-tsv catalog.tsv --arch x86_64 \
      --out catalog-done-x86_64.recovered.tsv --report report.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path

SCHEMA = 1
ARCHS = ("x86_64", "aarch64")
CATALOG_MEMBER = "./catalog.json"
RECOVERED_CONV = "deps-recovered-catalog-json"


class DataError(Exception):
    """Error de datos fail-closed (código 1)."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise DataError(f"no se pudo leer {path}: {exc}")


def normalize_name(name: str) -> str:
    """Mismo saneado de atributo Nix que gen-flake.py/validate-catalog.py."""
    return name.replace(".", "_")


# --- Carga y validación de entradas ---

def load_checkpoint(path: Path, arch: str) -> list[dict]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DataError(f"checkpoint: no se pudo leer {path}: {exc}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DataError(f"checkpoint: no es UTF-8 válido: {exc}")
    entries: list[dict] = []
    seen_names: set[str] = set()
    seen_outputs: dict[str, str] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) not in (3, 7):
            raise DataError(
                f"checkpoint: línea {lineno} con {len(parts)} columnas "
                "(se esperan 3 legacy o 7 completas)")
        name, output, entry_arch = parts[0], parts[1], parts[2]
        if not name or not output or not entry_arch:
            raise DataError(f"checkpoint: línea {lineno} con campos vacíos")
        if entry_arch != arch:
            raise DataError(
                f"checkpoint: línea {lineno} arch={entry_arch!r} != {arch!r}")
        if name in seen_names:
            raise DataError(f"checkpoint: nombre duplicado: {name!r}")
        if output in seen_outputs:
            raise DataError(
                f"checkpoint: output duplicado para {name!r} y "
                f"{seen_outputs[output]!r}: {output}")
        seen_names.add(name)
        seen_outputs[output] = name
        legacy = len(parts) == 3
        entries.append({
            "name": name,
            "output": output,
            "arch": entry_arch,
            "version": (parts[3] or None) if not legacy else None,
            "sha256": (parts[4] or None) if not legacy else None,
            "conv": (parts[5] or None) if not legacy else None,
            "deps": ([d for d in parts[6].split() if d]
                     if not legacy and parts[6] else []),
            "legacy": legacy,
            "raw_parts": parts,
        })
    if not entries:
        raise DataError(f"checkpoint: {path} sin entradas")
    return entries


def parse_catalog_doc(text: str, source: str) -> dict:
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise DataError(f"{source}: JSON inválido: {exc}")
    if not isinstance(doc, dict):
        raise DataError(f"{source}: la raíz debe ser un objeto JSON")
    if doc.get("schema") != SCHEMA:
        raise DataError(f"{source}: schema debe ser {SCHEMA}")
    packages = doc.get("packages")
    if not isinstance(packages, dict) or not packages:
        raise DataError(f"{source}: 'packages' debe ser un objeto no vacío")
    return doc


def clean_member(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.lstrip("/")


def load_catalog_source(kind: str, path: Path,
                        member: str) -> tuple[dict, dict]:
    """Carga un catalog.json (suelto o dentro de tar.gz) y su descriptor."""
    if kind == "catalog-json":
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise DataError(f"catalog-json: no se pudo leer {path}: {exc}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DataError(f"catalog-json: no es UTF-8 válido: {exc}")
        doc = parse_catalog_doc(text, str(path))
        desc = {
            "kind": "catalog-json",
            "path": str(path),
            "sha256": sha256_bytes(raw),
            "member": None,
        }
        return doc, desc

    try:
        tf = tarfile.open(path, "r:*")
    except (OSError, tarfile.TarError) as exc:
        raise DataError(f"flake-tar: no se pudo abrir {path}: {exc}")
    with tf:
        normalized = clean_member(member)
        matches = []
        for member_info in tf.getmembers():
            if not member_info.isfile():
                continue
            if clean_member(member_info.name) == normalized:
                matches.append(member_info)
        if len(matches) != 1:
            raise DataError(
                f"flake-tar: '{member}' encontrado {len(matches)} "
                f"veces en {path}")
        raw = tf.extractfile(matches[0]).read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DataError(
            f"flake-tar: {matches[0].name} no es UTF-8 válido: {exc}")
    doc = parse_catalog_doc(text, f"{path}:{matches[0].name}")
    desc = {
        "kind": "flake-tar",
        "path": str(path),
        "sha256": sha256_file(path),
        "member": matches[0].name,
        "member_sha256": sha256_bytes(raw),
    }
    return doc, desc


def load_catalog(args) -> tuple[dict, dict]:
    """Devuelve (doc, descriptor) del catálogo primario."""
    if args.catalog_json is not None:
        return load_catalog_source("catalog-json", args.catalog_json,
                                   args.member)
    return load_catalog_source("flake-tar", args.flake_tar, args.member)


def load_catalog_tsv(path: Path) -> dict[str, dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DataError(f"catalog-tsv: no se pudo leer {path}: {exc}")
    entries: dict[str, dict] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) != 3:
            raise DataError(
                f"catalog-tsv: línea {lineno} debe tener 3 columnas "
                "name/version/storePath")
        name, version, store_path = parts
        if not name or not version or not store_path:
            raise DataError(f"catalog-tsv: línea {lineno} con campos vacíos")
        prev = entries.get(name)
        if prev is not None and (
                prev["version"] != version
                or prev["store_path"] != store_path):
            raise DataError(
                f"catalog-tsv: entrada duplicada conflictiva para {name}")
        entries[name] = {"version": version, "store_path": store_path}
    return entries


def build_catalog_index(doc: dict, arch: str, *,
                        check_arch: bool = True,
                        require_outpath: bool = True,
                        label: str = "catalog.json"
                        ) -> tuple[dict, dict, list[str]]:
    """Valida catalog.json y devuelve (por_clave, por_token, errores)."""
    errors: list[str] = []
    top_arch = doc.get("arch")
    if check_arch:
        if top_arch is None:
            errors.append(
                f"catalogo-arch-ausente: {label} sin 'arch' (se espera "
                f"{arch!r})")
        elif top_arch != arch:
            errors.append(
                f"catalogo-arch-mismatch: {label} arch={top_arch!r} != "
                f"--arch {arch!r}")
    packages = doc["packages"]
    by_key: dict[str, dict] = {}
    token_to_keys: dict[str, set[str]] = {}
    apt_seen: dict[str, str] = {}
    for key, raw in sorted(packages.items()):
        if not isinstance(key, str) or not key:
            errors.append(f"catalogo-clave-invalida:{key!r}")
            continue
        if not isinstance(raw, dict):
            errors.append(f"catalogo-entrada-invalida:{key}")
            continue
        apt_name = raw.get("aptName")
        if apt_name is not None and (not isinstance(apt_name, str)
                                     or not apt_name):
            errors.append(f"catalogo-aptName-invalido:{key}")
            continue
        apt_name = apt_name or key
        if apt_name in apt_seen and apt_seen[apt_name] != key:
            errors.append(
                f"catalogo-aptName-duplicado:{apt_name}:"
                f"{apt_seen[apt_name]},{key}")
            continue
        apt_seen[apt_name] = key
        out_path = raw.get("outPath")
        if require_outpath:
            if not isinstance(out_path, str) or not out_path.startswith("/"):
                errors.append(f"catalogo-outPath-invalido:{key}")
                continue
        elif not isinstance(out_path, str):
            out_path = None
        deps = raw.get("deps")
        if not isinstance(deps, list) or any(
                not isinstance(d, str) or not d for d in deps):
            errors.append(f"catalogo-deps-invalidas:{key}")
            continue
        version = raw.get("version")
        if version is not None and (not isinstance(version, str)
                                    or not version.strip()):
            errors.append(f"catalogo-version-invalida:{key}")
            continue
        name_field = raw.get("name")
        if name_field is not None and not isinstance(name_field, str):
            errors.append(f"catalogo-name-invalido:{key}")
            continue
        entry = {
            "key": key,
            "aptName": apt_name,
            "name": name_field,
            "outPath": out_path,
            "deps": list(deps),
            "version": version.strip() if isinstance(version, str) else None,
        }
        by_key[key] = entry
        for token in (key, apt_name, name_field):
            if not isinstance(token, str) or not token:
                continue
            for variant in (token, normalize_name(token)):
                if not variant:
                    continue
                token_to_keys.setdefault(variant, set()).add(key)
    return by_key, token_to_keys, errors


def resolve_catalog_key(token_to_keys: dict[str, set[str]],
                        by_key: dict[str, dict], ref: str,
                        context: str) -> tuple[str | None, str | None]:
    """Resuelve un nombre de paquete a clave del catálogo; (clave, error)."""
    for variant in (ref, normalize_name(ref)):
        keys = token_to_keys.get(variant)
        if not keys:
            continue
        if len(keys) > 1:
            return None, (
                f"{context}: referencia ambigua {ref!r} -> "
                + ",".join(sorted(keys)))
        key = next(iter(keys))
        return key, None
    return None, f"{context}: referencia sin entrada en catalog.json: {ref!r}"


# --- Plan de recuperación ---

def build_plan(entries: list[dict], catalog_doc: dict, arch: str,
               catalog_tsv: dict[str, dict],
               fallback_sources: list[tuple[dict, dict]] = (),
               skip_fallback_conflicts: bool = False) -> dict:
    errors: list[str] = []
    by_key, token_to_keys, cat_errors = build_catalog_index(catalog_doc, arch)
    errors.extend(cat_errors)
    fallbacks: list[dict] = []
    for idx, (fb_doc, fb_desc) in enumerate(fallback_sources):
        fb_by_key, fb_tokens, fb_errors = build_catalog_index(
            fb_doc, arch, check_arch=False, require_outpath=False,
            label=f"fallback[{idx}]")
        errors.extend(fb_errors)
        fallbacks.append({
            "id": f"fallback[{idx}]",
            "desc": fb_desc,
            "by_key": fb_by_key,
            "token_to_keys": fb_tokens,
            "arch": fb_doc.get("arch"),
        })

    entries_by_name = {e["name"]: e for e in entries}
    output_to_name = {e["output"]: e["name"] for e in entries}
    name_by_norm: dict[str, list[str]] = {}
    for e in entries:
        name_by_norm.setdefault(normalize_name(e["name"]), []).append(e["name"])

    def checkpoint_name_for_catalog(entry: dict) -> str | None:
        apt = entry["aptName"]
        if apt in entries_by_name:
            return apt
        candidates = name_by_norm.get(normalize_name(apt), [])
        if len(candidates) == 1:
            return candidates[0]
        return None

    def resolve_fallback(e: dict) -> tuple[dict | None, dict | None,
                                           str | None]:
        """Busca el paquete en los catálogos fallback, en orden."""
        for fb in fallbacks:
            key, err = resolve_catalog_key(
                fb["token_to_keys"], fb["by_key"], e["name"],
                f"checkpoint:{e['name']}")
            if err is not None:
                if "referencia sin entrada" in err:
                    continue
                return None, None, err
            fb_entry = fb["by_key"][key]
            if normalize_name(fb_entry["aptName"]) != normalize_name(e["name"]):
                return None, None, (
                    f"fallback-nombre-mismatch:{e['name']}: fallback "
                    f"aptName={fb_entry['aptName']!r}")
            return fb_entry, fb, None
        return None, None, None

    # 1) Mapear paquetes del checkpoint -> entrada del catálogo.
    mapped: dict[str, dict] = {}
    unmapped: list[dict] = []
    for e in entries:
        key, err = resolve_catalog_key(
            token_to_keys, by_key, e["name"],
            f"checkpoint:{e['name']}")
        if err is not None:
            if "referencia sin entrada" in err:
                unmapped.append(e)
                continue
            errors.append(err)
            continue
        entry = by_key[key]
        if normalize_name(entry["aptName"]) != normalize_name(e["name"]):
            errors.append(
                f"nombre-mismatch:{e['name']}: catalog.json aptName="
                f"{entry['aptName']!r}")
            continue
        if entry["outPath"] != e["output"]:
            errors.append(
                f"outPath-mismatch:{e['name']}: checkpoint={e['output']} "
                f"catalog.json={entry['outPath']}")
            continue
        mapped[e["name"]] = entry

    # 2) Validar --catalog-tsv (si se pasa) contra checkpoint y catálogo.
    tsv_extra = 0
    if catalog_tsv:
        tsv_extra = len(set(catalog_tsv) - set(entries_by_name))
        for name in sorted(set(catalog_tsv) & set(entries_by_name)):
            e = entries_by_name[name]
            tsv = catalog_tsv[name]
            if tsv["store_path"] != e["output"]:
                errors.append(
                    f"catalog-tsv-path-mismatch:{name}: checkpoint="
                    f"{e['output']} catalog-tsv={tsv['store_path']}")
            versions = []
            if e["version"]:
                versions.append(("checkpoint", e["version"]))
            entry = mapped.get(name)
            if entry and entry["version"]:
                versions.append(("catalog.json", entry["version"]))
            for source, version in versions:
                if version != tsv["version"]:
                    errors.append(
                        f"catalog-tsv-version-mismatch:{name}: {source}="
                        f"{version} catalog-tsv={tsv['version']}")

    # 3) Resolver deps y planificar filas.
    stale_repaired: list[dict] = []
    legacy_recovered: list[str] = []
    legacy_unrecoverable: list[str] = []
    unmapped_nonlegacy: list[str] = []
    fallback_used: dict[str, dict] = {}
    fallback_conflicts: list[dict] = []
    final_deps_names: dict[str, list[str]] = {}
    rows: list[dict] = []

    def mark_unmapped_legacy(e: dict) -> None:
        name = e["name"]
        legacy_unrecoverable.append(name)
        final_deps_names[name] = []
        rows.append({"kind": "unrecoverable-legacy", "entry": e})

    def preserve_unmapped_full(e: dict) -> None:
        name = e["name"]
        if not e["version"]:
            errors.append(f"version-ausente:{name}")
        dep_names: list[str] = []
        seen_dep: set[str] = set()
        for dep_path in e["deps"]:
            if dep_path in seen_dep:
                errors.append(f"dep-duplicada:{name}:{dep_path}")
                continue
            seen_dep.add(dep_path)
            target = output_to_name.get(dep_path)
            if target is None:
                errors.append(
                    f"dep-no-existe-en-checkpoint:{name}:{dep_path}")
                continue
            dep_names.append(target)
        final_deps_names[name] = dep_names
        unmapped_nonlegacy.append(name)
        rows.append({
            "kind": "preserved",
            "entry": e,
            "version": e["version"] or "",
            "sha256": e["sha256"] or "",
            "conv": e["conv"] or "",
            "deps": e["deps"],
        })

    for e in entries:
        name = e["name"]
        entry = mapped.get(name)
        source_label = "primary"
        resolve_by_key = by_key
        resolve_tokens = token_to_keys
        fb: dict | None = None
        fb_desc: dict | None = None
        if entry is None:
            # Fallback solo para paquetes ausentes del catálogo primario.
            fb_entry, fb, fb_err = resolve_fallback(e)
            if fb_err is not None:
                errors.append(fb_err)
                continue
            if fb_entry is not None:
                entry = fb_entry
                source_label = "fallback"
                resolve_by_key = fb["by_key"]
                resolve_tokens = fb["token_to_keys"]
                fb_desc = fb["desc"]
        if entry is None:
            if e["legacy"]:
                mark_unmapped_legacy(e)
            else:
                preserve_unmapped_full(e)
            continue

        version_from_fallback = False
        if source_label == "fallback":
            known_versions: list[tuple[str, str]] = []
            if e["version"]:
                known_versions.append(("checkpoint", e["version"]))
            if catalog_tsv and name in catalog_tsv:
                known_versions.append(
                    ("catalog-tsv", catalog_tsv[name]["version"]))
            fallback_version = entry["version"]
            if fallback_version is None:
                errors.append(f"fallback-version-ausente:{name}")
                continue
            mismatch_msgs = []
            for source, known in known_versions:
                if known != fallback_version:
                    mismatch_msgs.append(
                        f"version-mismatch-fallback:{name}: {source}={known} "
                        f"fallback={fallback_version}")
            if mismatch_msgs:
                if skip_fallback_conflicts:
                    fallback_conflicts.append({
                        "name": name,
                        "fallback_source": fb["id"],
                        "reason": "version-mismatch",
                        "details": sorted(mismatch_msgs),
                        "fallback_version": fallback_version,
                        "known_versions": {
                            source: known for source, known in known_versions
                        },
                    })
                    if e["legacy"]:
                        mark_unmapped_legacy(e)
                    else:
                        preserve_unmapped_full(e)
                    continue
                errors.extend(mismatch_msgs)
                continue
            if known_versions:
                version = known_versions[0][1]
            else:
                version = fallback_version
                version_from_fallback = True
        else:
            # Versión efectiva: existente > catalog.json > catalog-tsv.
            version = e["version"]
            catalog_version = entry["version"]
            if catalog_version and version and catalog_version != version:
                errors.append(
                    f"version-mismatch:{name}: checkpoint={version} "
                    f"catalog.json={catalog_version}")
            if not version:
                version = catalog_version
            if not version and catalog_tsv and name in catalog_tsv:
                version = catalog_tsv[name]["version"]
                if (catalog_version
                        and catalog_tsv[name]["version"] != catalog_version):
                    errors.append(
                        f"version-mismatch:{name}: catalog.json="
                        f"{catalog_version} catalog-tsv="
                        f"{catalog_tsv[name]['version']}")
            if not version:
                errors.append(f"version-ausente:{name}")
                continue

        # Resolver dependencias por nombre -> store path del checkpoint.
        # Para fallback se resuelven con el índice del fallback (nombres),
        # pero SIEMPRE a outputs del checkpoint objetivo; nunca outPaths del
        # fallback.
        dep_names = []
        dep_paths: list[str] = []
        seen_paths: set[str] = set()
        dep_had_error = False
        for dep_ref in entry["deps"]:
            dep_key, dep_err = resolve_catalog_key(
                resolve_tokens, resolve_by_key, dep_ref,
                f"dep:{name}->{dep_ref}")
            if dep_err is not None:
                if source_label == "fallback":
                    errors.append(f"fallback-dep-no-mapea:{name}:{dep_ref}")
                else:
                    errors.append(f"dep-no-mapea:{name}:{dep_ref}")
                dep_had_error = True
                continue
            dep_entry = resolve_by_key[dep_key]
            target = checkpoint_name_for_catalog(dep_entry)
            if target is None:
                if source_label == "fallback":
                    errors.append(
                        f"fallback-dep-no-existe-en-checkpoint:{name}:"
                        f"{dep_ref}:aptName={dep_entry['aptName']!r}")
                else:
                    errors.append(
                        f"dep-no-existe-en-checkpoint:{name}:{dep_ref}:"
                        f"aptName={dep_entry['aptName']!r}")
                dep_had_error = True
                continue
            dep_path = entries_by_name[target]["output"]
            if dep_path in seen_paths:
                errors.append(f"dep-duplicada:{name}:{dep_path}")
                dep_had_error = True
                continue
            seen_paths.add(dep_path)
            dep_names.append(target)
            dep_paths.append(dep_path)

        if (source_label == "fallback" and not e["legacy"]
                and e["deps"] != dep_paths):
            # Entrada completa ausente del primario: el fallback no puede
            # contradecir deps ya conocidas sin fail-closed explícito.
            conflict = {
                "name": name,
                "fallback_source": fb["id"],
                "reason": "deps-conflict",
                "existing": e["deps"],
                "fallback_resolved": dep_paths,
            }
            if skip_fallback_conflicts:
                fallback_conflicts.append(conflict)
                preserve_unmapped_full(e)
                continue
            fallback_conflicts.append(conflict)
            errors.append(
                f"fallback-deps-conflict:{name}: deps existentes difieren "
                f"de las resueltas por {fb['id']}")
            continue

        final_deps_names[name] = dep_names
        if source_label == "fallback":
            fallback_used[name] = {
                "fallback_source": fb["id"],
                "fallback_kind": fb_desc["kind"],
                "fallback_path": fb_desc["path"],
                "fallback_member": fb_desc.get("member"),
                "fallback_arch": fb["arch"],
                "role": ("legacy-recovered" if e["legacy"]
                         else "full-validated"),
                "fallback_version": entry["version"],
                "version_from_fallback": version_from_fallback,
                "deps_resolved_from_fallback": not dep_had_error,
            }

        if e["legacy"]:
            legacy_recovered.append(name)
            rows.append({
                "kind": "recovered-legacy",
                "entry": e,
                "version": version,
                "sha256": e["sha256"] or "",
                "conv": RECOVERED_CONV,
                "deps": dep_paths,
            })
        else:
            if e["deps"] != dep_paths:
                removed = sorted(set(e["deps"]) - set(dep_paths))
                added = sorted(set(dep_paths) - set(e["deps"]))
                stale_repaired.append({
                    "name": name,
                    "removed": removed,
                    "added": added,
                })
                kind = "stale-repaired"
            else:
                kind = "unchanged"
            rows.append({
                "kind": kind,
                "entry": e,
                "version": version,
                "sha256": e["sha256"] or "",
                "conv": e["conv"] or "",
                "deps": dep_paths,
            })

    # 4) Detectar ciclos en el grafo final.
    color: dict[str, int] = {}
    cycle_nodes: set[str] = set()

    def visit(pkg: str, stack: list[str]) -> None:
        color[pkg] = 1
        for dep in final_deps_names.get(pkg, []):
            if color.get(dep) == 1:
                idx = stack.index(dep) if dep in stack else 0
                cycle_nodes.update(stack[idx:] + [dep])
            elif color.get(dep, 0) == 0 and dep in final_deps_names:
                visit(dep, stack + [dep])
        color[pkg] = 2

    for pkg in sorted(final_deps_names):
        if color.get(pkg, 0) == 0:
            visit(pkg, [pkg])
    if cycle_nodes:
        errors.append("ciclo-dependencias:" + ",".join(sorted(cycle_nodes)))

    # 5) Mapa de raíces afectadas (no legacy que dependen de legacy recuperada
    #    o de una entrada con dependencia stale reparada).
    recovered_set = set(legacy_recovered)
    stale_set = {s["name"] for s in stale_repaired}
    graph = final_deps_names
    memo: dict[str, set[str]] = {}

    def reachable(pkg: str) -> set[str]:
        if pkg in memo:
            return memo[pkg]
        seen: set[str] = set()
        stack = list(graph.get(pkg, []))
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(graph.get(cur, []))
        memo[pkg] = seen
        return seen

    affected: dict[str, dict] = {}
    for e in entries:
        if e["legacy"]:
            continue
        name = e["name"]
        direct = graph.get(name, [])
        trans = reachable(name)
        direct_legacy = sorted(d for d in direct if d in recovered_set)
        direct_stale = sorted(d for d in direct if d in stale_set)
        trans_legacy = sorted(d for d in trans if d in recovered_set)
        trans_stale = sorted(d for d in trans if d in stale_set)
        if (direct_legacy or direct_stale or trans_legacy or trans_stale
                or name in stale_set):
            affected[name] = {
                "direct": {"legacy": direct_legacy, "stale": direct_stale},
                "transitive": {
                    "legacy": trans_legacy,
                    "stale": trans_stale,
                },
            }

    # 6) Serializar salida TSV en el orden original.
    out_lines: list[str] = []
    row_kinds: dict[str, int] = {}
    for row in rows:
        kind = row["kind"]
        row_kinds[kind] = row_kinds.get(kind, 0) + 1
        e = row["entry"]
        if kind == "unrecoverable-legacy":
            out_lines.append("\t".join(e["raw_parts"]))
        else:
            out_lines.append("\t".join([
                e["name"],
                e["output"],
                e["arch"],
                row["version"],
                row["sha256"],
                row["conv"],
                " ".join(row["deps"]),
            ]))
    output_text = "".join(line + "\n" for line in out_lines)

    return {
        "errors": sorted(set(errors)),
        "rows": rows,
        "row_kinds": row_kinds,
        "legacy_total": sum(1 for e in entries if e["legacy"]),
        "legacy_recovered": sorted(legacy_recovered),
        "legacy_unrecoverable": sorted(legacy_unrecoverable),
        "stale_repaired": sorted(stale_repaired, key=lambda s: s["name"]),
        "unmapped_nonlegacy": sorted(unmapped_nonlegacy),
        "fallback_used": {k: fallback_used[k]
                          for k in sorted(fallback_used)},
        "fallback_conflicts": sorted(fallback_conflicts,
                                     key=lambda s: s["name"]),
        "fallback_sources": [
            {**fb["desc"], "id": fb["id"], "arch": fb["arch"]}
            for fb in fallbacks
        ],
        "affected": affected,
        "output_text": output_text,
        "output_sha256": sha256_bytes(output_text.encode("utf-8")),
        "tsv_extra": tsv_extra,
    }


def render_report(args, checkpoint_path: Path, checkpoint_sha: str,
                  entries_count: int, catalog_desc: dict, plan: dict,
                  written: bool) -> dict:
    errors = plan["errors"]
    report = {
        "schema": SCHEMA,
        "tool": "recover-catalog-deps",
        "arch": args.arch,
        "ok": not errors,
        "inputs": {
            "checkpoint": {
                "path": str(checkpoint_path),
                "sha256": checkpoint_sha,
                "entries": entries_count,
            },
            "catalog": catalog_desc,
            "catalog_tsv": (
                {
                    "path": str(args.catalog_tsv),
                    "sha256": sha256_file(args.catalog_tsv),
                    "extra_entries": plan["tsv_extra"],
                } if args.catalog_tsv else None
            ),
            "fallbacks": plan["fallback_sources"],
        },
        "output": {
            "path": str(args.out) if args.out else None,
            "written": written,
            "sha256": plan["output_sha256"] if not errors else None,
            "entries": len(plan["rows"]),
        },
        "counts": {
            "entries": len(plan["rows"]),
            "legacy_total": plan["legacy_total"],
            "legacy_recovered": len(plan["legacy_recovered"]),
            "legacy_unrecoverable": len(plan["legacy_unrecoverable"]),
            "stale_repaired": len(plan["stale_repaired"]),
            "unmapped_nonlegacy_preserved": len(plan["unmapped_nonlegacy"]),
            "fallback_sources": len(plan["fallback_sources"]),
            "fallback_used": len(plan["fallback_used"]),
            "fallback_used_legacy": sum(
                1 for v in plan["fallback_used"].values()
                if v["role"] == "legacy-recovered"),
            "fallback_used_full": sum(
                1 for v in plan["fallback_used"].values()
                if v["role"] == "full-validated"),
            "fallback_version_assumed": sum(
                1 for v in plan["fallback_used"].values()
                if v["version_from_fallback"]),
            "fallback_conflicts": len(plan["fallback_conflicts"]),
            "unchanged": plan["row_kinds"].get("unchanged", 0),
            "errors": len(errors),
        },
        "errors": errors,
        "legacy_recovered": plan["legacy_recovered"],
        "legacy_unrecoverable": plan["legacy_unrecoverable"],
        "stale_repaired": plan["stale_repaired"],
        "unmapped_nonlegacy_preserved": plan["unmapped_nonlegacy"],
        "fallback_used": plan["fallback_used"],
        "fallback_conflicts": plan["fallback_conflicts"],
        "affected_roots": sorted(plan["affected"]),
        "affected": {k: plan["affected"][k]
                     for k in sorted(plan["affected"])},
    }
    return report


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise DataError(f"no se pudo escribir {path}: {exc}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Recupera deps del checkpoint desde catalog.json publicado",
        epilog=("Fail-closed: ante cualquier error sale con código 1 y no "
                "escribe --out. --dry-run no escribe --out; --check-only no "
                "escribe nada (ni --out ni --report). --out y --report no "
                "pueden coincidir con ninguna entrada (rc 2). aarch64 "
                "publicado: usar --skip-fallback-conflicts por el conflicto "
                "real de versión de gitea (catalog-tsv 28.5.0 vs "
                "fallback/checkpoint 28.4.0); gitea queda sin recuperar y "
                "published, y el conflicto se reporta en fallback_conflicts."))
    ap.add_argument("--checkpoint", required=True, type=Path)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--catalog-json", type=Path,
                     help="catalog.json suelto")
    src.add_argument("--flake-tar", type=Path,
                     help="termux-flake.tar.gz publicado")
    ap.add_argument("--member", default=CATALOG_MEMBER,
                    help="miembro del tar con catalog.json (default "
                         "./catalog.json)")
    ap.add_argument("--fallback-flake-tar", action="append", type=Path,
                    default=[], metavar="FILE",
                    help="termux-flake.tar.gz de respaldo (repetible) para "
                         "paquetes ausentes del catálogo primario; solo se "
                         "usan nombres/deps/versiones, nunca sus outPaths")
    ap.add_argument("--fallback-catalog-json", action="append", type=Path,
                    default=[], metavar="FILE",
                    help="catalog.json de respaldo (repetible) para paquetes "
                         "ausentes del catálogo primario")
    ap.add_argument("--fallback-member", default=None,
                    help="miembro de los --fallback-flake-tar (default = "
                         "--member)")
    ap.add_argument("--skip-fallback-conflicts", action="store_true",
                    help="si un fallback tiene versión o deps de entrada "
                         "completa conflictivas, NO falla: deja ese paquete "
                         "sin recuperar y lo reporta en fallback_conflicts "
                         "(por defecto es fail-closed). Necesario en aarch64 "
                         "publicado por gitea (catalog-tsv 28.5.0 vs "
                         "fallback/checkpoint 28.4.0), que queda published")
    ap.add_argument("--catalog-tsv", type=Path,
                    help="catálogo publicado de 3 columnas (name/version/"
                         "storePath) para resolver versiones legacy")
    ap.add_argument("--arch", default="x86_64", choices=ARCHS)
    ap.add_argument("--out", type=Path,
                    help="checkpoint reparado a escribir")
    ap.add_argument("--report", type=Path,
                    help="informe JSON determinista")
    ap.add_argument("--dry-run", action="store_true",
                    help="calcula y valida; no escribe --out")
    ap.add_argument("--check-only", action="store_true",
                    help="solo valida; no escribe --out ni --report")
    args = ap.parse_args(argv)

    if not args.check_only and not args.dry_run and args.out is None:
        ap.error("--out es obligatorio salvo con --dry-run/--check-only")

    inputs = [args.checkpoint]
    if args.catalog_json is not None:
        inputs.append(args.catalog_json)
    if args.flake_tar is not None:
        inputs.append(args.flake_tar)
    inputs.extend(args.fallback_flake_tar)
    inputs.extend(args.fallback_catalog_json)
    if args.catalog_tsv is not None:
        inputs.append(args.catalog_tsv)
    if args.out is not None:
        for other in inputs + ([args.report] if args.report else []):
            if other is not None and args.out.resolve() == other.resolve():
                sys.stderr.write(
                    "recover-catalog-deps: --out no puede ser una entrada ni "
                    f"el informe: {args.out}\n")
                return 2
    if args.report is not None:
        for other in inputs + ([args.out] if args.out else []):
            if other is not None and args.report.resolve() == other.resolve():
                sys.stderr.write(
                    "recover-catalog-deps: --report no puede ser una entrada "
                    f"ni --out: {args.report}\n")
                return 2

    try:
        checkpoint_sha = sha256_file(args.checkpoint)
        entries = load_checkpoint(args.checkpoint, args.arch)
        catalog_doc, catalog_desc = load_catalog(args)
        fallback_member = args.fallback_member or args.member
        fallback_sources = []
        for fb_path in args.fallback_flake_tar:
            fallback_sources.append(load_catalog_source(
                "flake-tar", fb_path, fallback_member))
        for fb_path in args.fallback_catalog_json:
            fallback_sources.append(load_catalog_source(
                "catalog-json", fb_path, fallback_member))
        catalog_tsv = (load_catalog_tsv(args.catalog_tsv)
                       if args.catalog_tsv else {})
        plan = build_plan(entries, catalog_doc, args.arch, catalog_tsv,
                          fallback_sources, args.skip_fallback_conflicts)
    except DataError as exc:
        sys.stderr.write(f"recover-catalog-deps: {exc}\n")
        return 1

    errors = plan["errors"]
    written = False
    if not errors and not args.dry_run and not args.check_only:
        try:
            write_atomic(args.out, plan["output_text"].encode("utf-8"))
            written = True
        except DataError as exc:
            sys.stderr.write(f"recover-catalog-deps: {exc}\n")
            return 1

    report = render_report(args, args.checkpoint, checkpoint_sha,
                           len(entries), catalog_desc, plan, written)
    if args.report is not None and not args.check_only:
        report_bytes = (json.dumps(report, indent=2, sort_keys=True,
                                   ensure_ascii=False) + "\n").encode("utf-8")
        try:
            write_atomic(args.report, report_bytes)
        except DataError as exc:
            sys.stderr.write(f"recover-catalog-deps: {exc}\n")
            return 1

    counts = report["counts"]
    print(
        "recover-catalog-deps: "
        f"entries={counts['entries']} legacy={counts['legacy_total']} "
        f"legacy_recovered={counts['legacy_recovered']} "
        f"legacy_unrecoverable={counts['legacy_unrecoverable']} "
        f"stale_repaired={counts['stale_repaired']} "
        f"fallback_used={counts['fallback_used']} "
        f"fallback_conflicts={counts['fallback_conflicts']} "
        f"unchanged={counts['unchanged']} errors={counts['errors']} "
        f"written={str(written).lower()}")
    for conflict in report["fallback_conflicts"]:
        details = "; ".join(conflict.get("details", []))
        if not details and conflict.get("reason") == "deps-conflict":
            details = ("deps existentes difieren de las resueltas por el "
                       "fallback")
        print(
            f"fallback-conflict: {conflict['name']} "
            f"reason={conflict.get('reason', '')} {details}".rstrip())
    for err in errors:
        sys.stderr.write(f"error: {err}\n")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
