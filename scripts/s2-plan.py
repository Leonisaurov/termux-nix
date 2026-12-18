#!/usr/bin/env python3
"""Planificador determinista de migración S2 por lotes (M20 Fase A).

Lee el catálogo convertido (``catalog.tsv`` + ``packages.json``), la receta
S2 versionada (opcional; por defecto ``s2/packages.json``) y una lista de
candidatos (JSON, TSV o CSV). Deriva el cierre de dependencias real desde
``packages.json[*].depends``, detecta dependencias compartidas entre
candidatos, asigna familia/prioridad/lote deterministas (librerías base antes
que CLIs/apps, lote máximo ``--max-batch``) y emite un plan en JSON ordenado
(y TSV legible con ``--out-tsv``).

Nunca inventa clases ni marcas de verificación: la clase del candidato sale
del ``--autonomy-json`` (salida de ``classify-autonomy.py`` en modo catálogo)
o es ``unknown``. En ``recipeFragment`` la clase medida de origen se emite
como ``originClass`` (clase S1 real; cadena vacía si no se midió) y
``class`` queda vacío porque la clase adaptada aún no se ha medido; el
esquema de receta no admite ``unknown`` como ``originClass``. El fragmento
no incluye ``verified``, ``evidence`` ni ``binding``, y no se escribe en
``s2/packages.json`` ni genera derivaciones. Las dependencias del grafo
ausentes del catálogo se exponen en ``unresolvedDeps`` en vez de perderse.

Uso:
  scripts/s2-plan.py --catalog-tsv catalog.tsv --packages-json packages.json \
      [--recipe s2/packages.json] \
      (--candidates FILE | --candidates-csv LISTA) \
      [--autonomy-json autonomy.json] [--arch ARCH] [--max-batch N] \
      [--prefix PREFIX] [--out FILE] [--out-tsv FILE]

Códigos de salida: 0 plan emitido; 1 validación fail-closed (candidato
ausente del catálogo, autonomía con nombres desconocidos/clases inválidas,
arquitectura de autonomía incompatible); 2 uso inválido o entrada
ilegible/malformada (JSON/TSV inválido, fichero inexistente, opciones).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
DEFAULT_MAX_BATCH = 8
CLASSES = (
    "autonomous",
    "path-adaptable",
    "wrapper",
    "rebuild-required",
    "special",
)
FAMILY_ORDER = (
    "library",
    "compression",
    "core",
    "scripting",
    "network",
    "build",
    "vcs",
    "editor",
    "other",
)
FAMILY_RANK = {name: idx for idx, name in enumerate(FAMILY_ORDER)}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._-]*$")

BASE_LIBRARY_NAMES = frozenset({
    "zlib", "openssl", "pcre2", "libiconv", "liblzma", "libzstd",
    "ncurses", "readline", "sqlite", "expat", "libffi", "libxml2",
    "libpng", "libjpeg-turbo", "libcurl",
})
FAMILY_NAMES = {
    "compression": frozenset({"zstd", "xz-utils", "liblzma", "gzip",
                              "bzip2", "tar", "zip", "unzip"}),
    "core": frozenset({"coreutils", "bash", "dash", "sed", "grep",
                       "findutils", "util-linux", "diffutils", "which"}),
    "scripting": frozenset({"python", "python3", "perl", "ruby", "nodejs",
                            "node"}),
    "network": frozenset({"curl", "wget", "openssh", "openssl-tool",
                          "rsync"}),
    "build": frozenset({"make", "cmake", "meson", "ninja", "pkg-config",
                        "autoconf", "automake", "libtool"}),
    "vcs": frozenset({"git", "subversion", "mercurial"}),
    "editor": frozenset({"nano", "vim", "neovim", "emacs"}),
}


class InputError(Exception):
    """Entrada inválida o ilegible (código de salida 2)."""


class FailClosed(Exception):
    """Validación semántica fail-closed (código de salida 1)."""


def _read_text(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"no se pudo leer {what} {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{what} no es UTF-8 válido ({path}): {exc}") from exc


def _read_json(path: Path, what: str):
    text = _read_text(path, what)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"{what} JSON inválido ({path}): {exc}") from exc


def _validate_catalog_name(name, source: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise InputError(f"{source}: nombre vacío o inválido")
    value = name.strip()
    if not NAME_RE.match(value):
        raise InputError(f"{source}: nombre inválido {value!r}")
    return value


def load_catalog(path: Path) -> dict[str, dict]:
    text = _read_text(path, "catalog.tsv")
    rows: dict[str, dict] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            raise InputError(
                f"catalog.tsv línea {lineno}: se esperaban 3 columnas, "
                f"recibidas {len(parts)}")
        name = _validate_catalog_name(parts[0], f"catalog.tsv línea {lineno}")
        version = parts[1].strip()
        store_path = parts[2].strip()
        if not version:
            raise InputError(f"catalog.tsv línea {lineno}: versión vacía")
        if not store_path:
            raise InputError(f"catalog.tsv línea {lineno}: store path vacío")
        if name in rows:
            raise InputError(f"catalog.tsv: paquete duplicado {name!r}")
        rows[name] = {"version": version, "storePath": store_path}
    if not rows:
        raise InputError("catalog.tsv vacío o sin filas válidas")
    return rows


def _unwrap_packages_doc(doc, source: str) -> dict:
    if not isinstance(doc, dict):
        raise InputError(f"{source}: debe ser un objeto JSON")
    # El catálogo convertido real es un mapa nombre -> paquete. Se acepta
    # también el envoltorio {"schema": 1, "packages": {...}} por si llega
    # de un generador que lo añade.
    if (
        "packages" in doc
        and isinstance(doc["packages"], dict)
        and set(doc) <= {"schema", "arch", "prefix", "system", "storeDir",
                         "packages"}
    ):
        return doc["packages"]
    return doc


def load_packages(path: Path) -> dict[str, list[str]]:
    doc = _read_json(path, "packages.json")
    mapping = _unwrap_packages_doc(doc, "packages.json")
    graph: dict[str, list[str]] = {}
    for name, entry in mapping.items():
        if not isinstance(name, str) or not name.strip():
            raise InputError("packages.json: clave de paquete inválida")
        if not isinstance(entry, dict):
            raise InputError(
                f"packages.json: {name!r} debe ser un objeto")
        deps = entry.get("depends", [])
        if not isinstance(deps, list):
            raise InputError(
                f"packages.json: {name}.depends debe ser una lista")
        clean: list[str] = []
        for dep in deps:
            if not isinstance(dep, str) or not dep.strip():
                raise InputError(
                    f"packages.json: {name}.depends contiene una entrada "
                    f"inválida: {dep!r}")
            value = dep.strip()
            if value not in clean:
                clean.append(value)
        graph[name.strip()] = clean
    return graph


def load_recipe(path: Path | None) -> set[str]:
    if path is None:
        default = Path(__file__).resolve().parents[1] / "s2" / "packages.json"
        if not default.is_file():
            return set()
        path = default
    elif not path.is_file():
        raise InputError(f"receta inexistente: {path}")
    doc = _read_json(path, "receta S2")
    if not isinstance(doc, dict):
        raise InputError("receta S2: debe ser un objeto JSON")
    if "schema" in doc and doc["schema"] != 1:
        raise InputError(
            f"receta S2: schema soportado 1, recibido {doc['schema']!r}")
    packages = doc.get("packages", {})
    if not isinstance(packages, dict):
        raise InputError("receta S2: 'packages' debe ser un objeto")
    names: set[str] = set()
    for key, entry in packages.items():
        if not isinstance(key, str) or not key.strip():
            raise InputError("receta S2: clave de paquete inválida")
        if not isinstance(entry, dict):
            raise InputError(
                f"receta S2: paquete {key!r} debe ser un objeto")
        names.add(key.strip())
        origin = entry.get("origin")
        if isinstance(origin, str) and origin.strip():
            names.add(origin.strip())
    return names


def _validate_candidate_name(name, source: str) -> str:
    value = _validate_catalog_name(name, source)
    return value


def _validate_family(value, source: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{source}: family debe ser texto no vacío")
    return value.strip()


def _validate_priority(value, source: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise InputError(f"{source}: priority debe ser entero")
    return value


def _candidate_from_dict(obj, source: str) -> dict:
    if not isinstance(obj, dict):
        raise InputError(f"{source}: candidato debe ser texto u objeto")
    raw_name = None
    for key in ("name", "package", "pkg"):
        if key in obj:
            raw_name = obj[key]
            break
    if raw_name is None:
        raise InputError(f"{source}: candidato sin 'name'")
    name = _validate_candidate_name(raw_name, source)
    family = _validate_family(obj.get("family"), source)
    priority = _validate_priority(obj.get("priority"), source)
    return {"name": name, "family": family, "priority": priority}


def _candidates_from_json_obj(doc, source: str) -> list[dict]:
    if isinstance(doc, list):
        entries = doc
    elif isinstance(doc, dict) and "candidates" in doc:
        entries = doc["candidates"]
    elif isinstance(doc, dict):
        entries = []
        for name, meta in doc.items():
            if meta is None:
                entries.append({"name": name})
            elif isinstance(meta, dict):
                item = {"name": name}
                if "family" in meta:
                    item["family"] = meta["family"]
                if "priority" in meta:
                    item["priority"] = meta["priority"]
                entries.append(item)
            else:
                raise InputError(
                    f"{source}: metadatos inválidos para {name!r}")
    else:
        raise InputError(f"{source}: JSON de candidatos debe ser lista u objeto")

    if isinstance(entries, dict):
        # {"candidates": {"name": {...}}} también se acepta.
        return _candidates_from_json_obj(entries, source)

    out: list[dict] = []
    if not isinstance(entries, list):
        raise InputError(f"{source}: 'candidates' debe ser una lista")
    for idx, item in enumerate(entries):
        where = f"{source} candidato #{idx + 1}"
        if isinstance(item, str):
            out.append({"name": _validate_candidate_name(item, where),
                        "family": None, "priority": None})
        else:
            out.append(_candidate_from_dict(item, where))
    return out


def _parse_candidates_tsv(text: str, source: str) -> list[dict]:
    raw_lines = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        raw_lines.append((lineno, line))
    if not raw_lines:
        raise InputError(f"{source}: vacío o sin candidatos")

    header_map = None
    first_fields = raw_lines[0][1].split("\t")
    if first_fields[0].strip().lower() in ("name", "package", "pkg"):
        header_map = {
            field.strip().lower(): idx
            for idx, field in enumerate(first_fields)
        }
        raw_lines = raw_lines[1:]
        if not raw_lines:
            raise InputError(f"{source}: cabecera sin candidatos")

    out: list[dict] = []
    for lineno, line in raw_lines:
        fields = line.split("\t")
        where = f"{source} línea {lineno}"
        if header_map is not None:
            def field(*names):
                for name in names:
                    idx = header_map.get(name)
                    if idx is not None and idx < len(fields):
                        return fields[idx].strip()
                return ""

            name = field("name", "package", "pkg")
            family = field("family") or None
            priority_raw = field("priority")
        else:
            if len(fields) > 3:
                raise InputError(
                    f"{where}: se esperaban hasta 3 columnas "
                    f"(name[\\tfamily[\\tpriority]]), recibidas {len(fields)}")
            name = fields[0].strip()
            family = fields[1].strip() if len(fields) > 1 else None
            family = family or None
            priority_raw = fields[2].strip() if len(fields) > 2 else ""
        if not priority_raw:
            priority = None
        else:
            try:
                priority = int(priority_raw, 10)
            except ValueError as exc:
                raise InputError(
                    f"{where}: priority no es entero: {priority_raw!r}"
                ) from exc
        out.append({
            "name": _validate_candidate_name(name, where),
            "family": _validate_family(family, where),
            "priority": _validate_priority(priority, where),
        })
    return out


def parse_candidates_file(path: Path) -> list[dict]:
    if not path.is_file():
        raise InputError(f"fichero de candidatos inexistente: {path}")
    text = _read_text(path, "candidatos")
    suffix = path.suffix.lower()
    stripped = text.lstrip()
    if suffix == ".json" or (
        suffix not in (".tsv", ".txt", ".list")
        and stripped.startswith(("[", "{"))
    ):
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InputError(
                f"candidatos JSON inválido ({path}): {exc}") from exc
        entries = _candidates_from_json_obj(doc, f"candidatos {path}")
    else:
        entries = _parse_candidates_tsv(text, f"candidatos {path}")
    return normalize_candidates(entries)


def parse_candidates_csv(raw: str) -> list[dict]:
    if not raw or not raw.strip():
        raise InputError("--candidates-csv vacío")
    if "," in raw:
        tokens = raw.split(",")
        if any(not token.strip() for token in tokens):
            raise InputError(
                "--candidates-csv contiene un elemento vacío")
    else:
        tokens = raw.split()
    entries = [
        {
            "name": _validate_candidate_name(token.strip(),
                                             "--candidates-csv"),
            "family": None,
            "priority": None,
        }
        for token in tokens
    ]
    return normalize_candidates(entries)


def normalize_candidates(entries: list[dict]) -> list[dict]:
    if not entries:
        raise InputError("no se indicaron candidatos")
    seen: set[str] = set()
    out: list[dict] = []
    for item in entries:
        name = item["name"]
        if name in seen:
            raise InputError(f"candidato duplicado: {name}")
        seen.add(name)
        out.append(item)
    return out


def load_autonomy(path: Path, catalog_names: set[str],
                  arch: str) -> dict[str, str]:
    doc = _read_json(path, "autonomy-json")
    if not isinstance(doc, dict):
        raise InputError("autonomy-json: debe ser un objeto JSON")
    packages = doc.get("packages")
    if not isinstance(packages, dict):
        raise InputError("autonomy-json: falta el objeto 'packages'")
    doc_arch = doc.get("arch")
    if isinstance(doc_arch, str) and doc_arch.strip():
        if doc_arch.strip() != arch:
            raise FailClosed(
                f"autonomy-json tiene arch {doc_arch.strip()!r} y --arch es "
                f"{arch!r}")
    classes: dict[str, str] = {}
    for name, entry in packages.items():
        if not isinstance(name, str) or name not in catalog_names:
            raise FailClosed(
                f"autonomy-json contiene nombre desconocido: {name!r}")
        if not isinstance(entry, dict):
            raise InputError(
                f"autonomy-json: paquete {name!r} debe ser un objeto")
        cls = entry.get("class")
        if cls not in CLASSES:
            raise FailClosed(
                f"autonomy-json: clase inválida para {name!r}: {cls!r}")
        classes[name] = cls
    omitted = doc.get("omitted")
    if omitted is not None:
        if not isinstance(omitted, dict):
            raise InputError("autonomy-json: 'omitted' debe ser un objeto")
        for name in omitted:
            if not isinstance(name, str) or name not in catalog_names:
                raise FailClosed(
                    f"autonomy-json.omitted contiene nombre desconocido: "
                    f"{name!r}")
    return classes


def compute_closures(
    graph: dict[str, list[str]],
    catalog_names: set[str],
    candidate_names: list[str],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    closures: dict[str, list[str]] = {}
    unresolved: dict[str, list[str]] = {}
    for name in candidate_names:
        seen: set[str] = set()
        stack = sorted(graph.get(name, []))
        while stack:
            dep = stack.pop()
            if dep == name or dep in seen:
                continue
            seen.add(dep)
            for nxt in sorted(graph.get(dep, [])):
                if nxt != name and nxt not in seen:
                    stack.append(nxt)
        closures[name] = sorted(
            dep for dep in seen
            if dep != name and dep in catalog_names
        )
        unresolved[name] = sorted(
            dep for dep in seen
            if dep != name and dep not in catalog_names
        )
    return closures, unresolved


def compute_dep_depths(graph: dict[str, list[str]],
                       candidate_names: list[str]) -> dict[str, int]:
    candidate_set = set(candidate_names)
    depths: dict[str, int] = {}
    visiting: set[str] = set()

    def visit(name: str) -> int:
        if name in depths:
            return depths[name]
        if name in visiting:
            return 0
        visiting.add(name)
        deps = [
            dep for dep in sorted(graph.get(name, []))
            if dep in candidate_set and dep != name
        ]
        value = 0 if not deps else 1 + max(visit(dep) for dep in deps)
        visiting.remove(name)
        depths[name] = value
        return value

    for name in sorted(candidate_set):
        visit(name)
    return depths


def infer_family(name: str) -> str:
    if name.startswith("lib") or name in BASE_LIBRARY_NAMES:
        return "library"
    for family, names in FAMILY_NAMES.items():
        if name in names:
            return family
    return "other"


def build_plan(args) -> dict:
    catalog = load_catalog(args.catalog_tsv)
    catalog_names = set(catalog)
    graph = load_packages(args.packages_json)
    recipe_names = load_recipe(args.recipe)

    has_file = args.candidates is not None
    has_csv = args.candidates_csv is not None
    if has_file == has_csv:
        raise InputError(
            "indicar exactamente una fuente de candidatos: "
            "--candidates FILE o --candidates-csv LISTA")
    if has_file:
        entries = parse_candidates_file(args.candidates)
    else:
        entries = parse_candidates_csv(args.candidates_csv)

    candidate_names = [entry["name"] for entry in entries]
    absent = sorted(name for name in candidate_names
                    if name not in catalog_names)
    if absent:
        raise FailClosed(
            "candidato(s) ausente(s) del catálogo: " + ", ".join(absent))

    arch = (args.arch or "").strip()
    if not arch:
        raise InputError("--arch no puede estar vacío")
    max_batch = args.max_batch
    if not isinstance(max_batch, int) or max_batch < 1:
        raise InputError("--max-batch debe ser entero >= 1")
    prefix = (args.prefix or "").rstrip("/") or "/"
    if not prefix.startswith("/"):
        raise InputError("--prefix debe ser ruta absoluta")

    autonomy_classes: dict[str, str] = {}
    if args.autonomy_json is not None:
        autonomy_classes = load_autonomy(
            args.autonomy_json, catalog_names, arch)

    closures, unresolved = compute_closures(
        graph, catalog_names, candidate_names)
    dep_depths = compute_dep_depths(graph, candidate_names)
    candidate_set = set(candidate_names)

    reverse_dep: dict[str, list[str]] = {name: [] for name in candidate_names}
    for other, closure in closures.items():
        for dep in closure:
            if dep in reverse_dep and dep != other:
                reverse_dep[dep].append(other)
    for name in reverse_dep:
        reverse_dep[name].sort()

    shared_with: dict[str, list[str]] = {}
    for name in candidate_names:
        mine = set(closures[name])
        shared_with[name] = sorted(
            other for other in candidate_names
            if other != name and mine & set(closures[other])
        )

    meta_by_name = {entry["name"]: entry for entry in entries}
    computed: dict[str, dict] = {}
    for name in candidate_names:
        entry = meta_by_name[name]
        family = entry["family"] or infer_family(name)
        explicit_priority = entry["priority"]
        if explicit_priority is not None:
            priority = explicit_priority
        else:
            rank = FAMILY_RANK.get(family, FAMILY_RANK["other"])
            reverse_count = len(reverse_dep.get(name, []))
            priority = max(
                0,
                rank * 10 + dep_depths.get(name, 0) * 2
                - min(reverse_count, 5),
            )
        computed[name] = {
            "family": family,
            "priority": priority,
            "explicitPriority": explicit_priority is not None,
        }

    order = sorted(
        candidate_names,
        key=lambda name: (
            computed[name]["priority"],
            FAMILY_RANK.get(computed[name]["family"], FAMILY_RANK["other"]),
            dep_depths.get(name, 0),
            name,
        ),
    )

    batches = [order[i:i + max_batch] for i in range(0, len(order), max_batch)]
    batch_of: dict[str, int] = {}
    for batch_idx, names in enumerate(batches):
        for name in names:
            batch_of[name] = batch_idx

    ordered_candidates: list[dict] = []
    for name in order:
        info = catalog[name]
        cls = autonomy_classes.get(name, "unknown")
        family = computed[name]["family"]
        priority = computed[name]["priority"]
        already_recipe = name in recipe_names
        transform = {
            "rpathMode": "auto",
            "textMaps": [f"{prefix}=@OUT@"],
            "wraps": [],
        }
        reason_parts = []
        if name in autonomy_classes:
            reason_parts.append(f"clase {cls} desde autonomy-json")
        else:
            reason_parts.append("clase unknown (sin autonomy-json)")
        reverse = reverse_dep.get(name, [])
        if reverse:
            reason_parts.append("dependencia de " + ",".join(reverse))
        if shared_with[name]:
            reason_parts.append(
                "comparte dependencias con " + ",".join(shared_with[name]))
        if unresolved[name]:
            reason_parts.append(
                "dependencias ausentes del catálogo: "
                + ",".join(unresolved[name]))
        reason_parts.append(f"familia {family}, prioridad {priority}")
        if computed[name]["explicitPriority"]:
            reason_parts.append("metadatos de candidato")
        if already_recipe:
            reason_parts.append("ya existe en receta")
        # originClass = clase S1 medida (o vacío si no hay medición); class =
        # clase adaptada, aún no medida -> vacío. El esquema de receta rechaza
        # valores fuera de AUTONOMY_CLASSES en originClass.
        fragment = {
            "attr": "s2-" + name,
            "origin": name,
            "closureDeps": list(closures[name]),
            "tools": [],
            "hostTools": ["patchelf"],
            "transform": dict(transform),
            "originClass": "" if cls == "unknown" else cls,
            "class": "",
        }
        ordered_candidates.append({
            "name": name,
            "version": info["version"],
            "class": cls,
            "reason": "; ".join(reason_parts),
            "family": family,
            "priority": priority,
            "batch": batch_of[name],
            "closureDeps": list(closures[name]),
            "unresolvedDeps": list(unresolved[name]),
            "sharedWith": list(shared_with[name]),
            "alreadyRecipe": already_recipe,
            "hostTools": ["patchelf"],
            "transform": transform,
            "recipeFragment": fragment,
        })

    counts: dict[str, int] = {}
    for cand in ordered_candidates:
        cls = cand["class"]
        counts[cls] = counts.get(cls, 0) + 1
    return {
        "schema": 1,
        "arch": arch,
        "prefix": prefix,
        "maxBatch": max_batch,
        "summary": {
            "requested": len(candidate_names),
            "planned": len(ordered_candidates),
            "batches": len(batches),
            "alreadyRecipe": sum(
                1 for cand in ordered_candidates if cand["alreadyRecipe"]),
            "unresolvedDeps": sum(
                len(cand["unresolvedDeps"]) for cand in ordered_candidates),
            "by_class": {key: counts[key] for key in sorted(counts)},
        },
        "batches": [
            {"batch": idx, "candidates": list(names)}
            for idx, names in enumerate(batches)
        ],
        "candidates": ordered_candidates,
    }


TSV_COLUMNS = (
    "name", "version", "class", "family", "priority", "batch",
    "alreadyRecipe", "closureDeps", "unresolvedDeps", "sharedWith", "reason",
)


def render_tsv(plan: dict) -> str:
    lines = ["\t".join(TSV_COLUMNS)]
    for cand in plan["candidates"]:
        reason = cand["reason"].replace("\t", " ").replace("\n", " ")
        row = [
            cand["name"],
            cand["version"],
            cand["class"],
            cand["family"],
            str(cand["priority"]),
            str(cand["batch"]),
            "true" if cand["alreadyRecipe"] else "false",
            ",".join(cand["closureDeps"]),
            ",".join(cand["unresolvedDeps"]),
            ",".join(cand["sharedWith"]),
            reason,
        ]
        lines.append("\t".join(row))
    return "\n".join(lines) + "\n"


def render_json(plan: dict) -> str:
    return json.dumps(plan, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_output(path: Path, text: str, what: str) -> None:
    try:
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise InputError(f"no se pudo escribir {what} {path}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Planificador determinista de migración S2 por lotes",
        epilog="Salida: JSON ordenado en stdout (y --out); TSV legible con "
               "--out-tsv. No modifica s2/packages.json ni genera "
               "derivaciones.",
    )
    ap.add_argument("--catalog-tsv", required=True, type=Path,
                    help="catalog.tsv (nombre, versión, store path)")
    ap.add_argument("--packages-json", required=True, type=Path,
                    help="packages.json convertido (mapa con depends)")
    ap.add_argument("--recipe", type=Path, default=None,
                    help="receta S2 (default: s2/packages.json del repo)")
    ap.add_argument("--candidates", type=Path, default=None,
                    help="candidatos en JSON o TSV (alternativa a "
                         "--candidates-csv)")
    ap.add_argument("--candidates-csv", default=None,
                    help="lista de candidatos separada por comas")
    ap.add_argument("--autonomy-json", type=Path, default=None,
                    help="salida de classify-autonomy.py en modo catálogo")
    ap.add_argument("--arch", default="x86_64",
                    help="arquitectura objetivo (default: x86_64)")
    ap.add_argument("--max-batch", type=int, default=DEFAULT_MAX_BATCH,
                    help=f"máximo de candidatos por lote "
                         f"(default: {DEFAULT_MAX_BATCH})")
    ap.add_argument("--prefix", default=DEFAULT_PREFIX,
                    help=f"prefijo lógico de Termux (default: {DEFAULT_PREFIX})")
    ap.add_argument("--out", type=Path, default=None,
                    help="escribe el JSON del plan a este archivo")
    ap.add_argument("--out-tsv", type=Path, default=None,
                    help="escribe el plan legible en TSV a este archivo")
    args = ap.parse_args(argv)

    try:
        plan = build_plan(args)
        json_text = render_json(plan)
        tsv_text = render_tsv(plan)
        if args.out is not None:
            _write_output(args.out, json_text, "plan JSON")
        if args.out_tsv is not None:
            _write_output(args.out_tsv, tsv_text, "plan TSV")
    except InputError as exc:
        print(f"s2-plan: error: {exc}", file=sys.stderr)
        return 2
    except FailClosed as exc:
        print(f"s2-plan: error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(json_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
