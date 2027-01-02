#!/usr/bin/env python3
"""Catálogo multirrepositorio (M21): fuentes verificadas -> catálogos por repo.

Nunca concatena índices ni mezcla nombres de repos distintos: cada fuente
(``sources/repos.json``) produce su propio catálogo con identidad compuesta

    repo / nombre / arch / versión / snapshot(procedencia) / sha256 / ABI

y las dependencias se resuelven respetando ``allowed_dependencies``,
``priority``, la política ABI (``cross_abi_policy`` /
``cross_abi_allowlist``) y la semántica de versiones de cada formato
(Debian o Pacman, sin ejecutar dpkg/pacman/APT). Las entradas de cada repo se
guardan en espacios de nombres cualificados ``repo/paquete``; el catálogo
agregado ``catalog.json`` solo contiene metadatos, conteos y aristas
cruzadas, nunca una lista única de paquetes.

Entrada: árbol de ``scripts/repo-sources.py fetch-all`` (índices y
``meta.json`` con índices firmados/verificados por arquitectura).

Salida en ``--out-dir``:
  catalog.json                     resumen agregado (sin concatenar paquetes)
  report.json                      informe global
  repos/<repo>/packages.json       manifiesto compatible con el legado
                                   (campos extra M21: identity/id/qualified/
                                   depends_qualified/provenance/...)
  repos/<repo>/repo.json           metadatos de fuente y snapshot
  repos/<repo>/report.json         resolución, faltantes y conflictos

Uso:
  scripts/multirepo-catalog.py convert --sources-dir fetch --arch x86_64 \
      --out-dir build/multirepo-x86_64 [--source termux-main ...]
  scripts/multirepo-catalog.py validate --sources-dir fetch --arch x86_64
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
SCHEMA = 2


class CatalogError(Exception):
    """Error de fuente, verificación o catálogo."""


def _load_script(module_name: str, filename: str):
    path = Path(__file__).resolve().with_name(filename)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise CatalogError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


apt = _load_script("termux_apt_to_nix", "termux-apt-to-nix.py")
pac = _load_script("pacman_db", "pacman_db.py")
rs = _load_script("repo_sources", "repo-sources.py")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def package_identity(repo: str, name: str, catalog_arch: str, package_arch: str,
                     version: str, snapshot: str, sha256: str,
                     abi: str) -> dict:
    """Identidad interna M21: repo/nombre/arch/versión/procedencia/ABI."""
    return {
        "repo": repo,
        "name": name,
        "arch": catalog_arch,
        "package_arch": package_arch,
        "version": version,
        "provenance": snapshot,
        "artifact_sha256": sha256,
        "abi": abi,
    }


def identity_id(identity: dict) -> str:
    return hashlib.sha256(canonical_json(identity).encode()).hexdigest()


def compare_versions(fmt: str, a: str, b: str) -> int:
    if fmt == "debian":
        return apt.compare_versions(a, b)
    return pac.compare_versions(a, b)


def version_satisfies(declaring_fmt: str, candidate_fmt: str,
                      version: str | None, op: str | None,
                      wanted: str | None) -> bool:
    """Compara según el formato del candidato y el operador del declarante.

    Para Debian se conserva la semántica histórica de ``termux-apt-to-nix.py``
    (``<`` equivale a ``<=`` y ``>`` a ``>=``; ``<<``/``>>`` son estrictos).
    Para Pacman los operadores son los de alpm/pacman. Una capacidad sin
    versión declarada (``None``) no satisface una restricción de versión.
    """
    if not op or not wanted:
        return True
    if version is None or version == "":
        return False
    c = compare_versions(candidate_fmt, version, wanted)
    if declaring_fmt == "debian":
        return {
            "<<": c < 0, "<": c <= 0,
            "<=": c <= 0,
            "=": c == 0,
            "!=": c != 0, "<>": c != 0,
            ">=": c >= 0,
            ">>": c > 0, ">": c >= 0,
        }.get(op, False)
    return {
        "=": c == 0,
        ">=": c >= 0,
        "<=": c <= 0,
        ">": c > 0,
        "<": c < 0,
        "!=": c != 0,
        "<>": c != 0,
        "<<": c < 0,
        ">>": c > 0,
    }.get(op, False)


def _require_str(pkg: dict, field: str, sid: str, name: str) -> str:
    value = pkg.get(field)
    if not isinstance(value, str) or not value:
        raise CatalogError(
            f"{sid}: paquete {name!r} sin campo obligatorio {field}")
    return value


def parse_debian_packages(path: Path, src: dict, sid: str, arch: str) -> dict:
    """Interpreta un índice Packages Debian y normaliza sus registros."""
    base_url = src["base_url"].rstrip("/")
    parsed = apt.parse_packages(path)
    packages: dict[str, dict] = {}
    order: list[str] = []
    dropped: list[dict] = []
    excluded: list[dict] = []
    providers_raw: list[tuple[str, dict]] = []
    for raw in parsed:
        name = raw.get("Package") or ""
        version = raw.get("Version") or ""
        if not name or not version:
            raise CatalogError(f"{sid}: bloque Packages sin Package/Version")
        pkg_arch = raw.get("Architecture") or arch
        if pkg_arch not in (arch, "all"):
            excluded.append({"name": name, "version": version, "arch": pkg_arch})
            continue
        filename = _require_str(raw, "Filename", sid, name)
        sha256 = _require_str(raw, "SHA256", sid, name)
        record = {
            "name": name,
            "version": version,
            "package_arch": pkg_arch,
            "filename": filename,
            "url": f"{base_url}/{filename.lstrip('/')}",
            "sha256": sha256,
            "description": raw.get("Description", ""),
            "homepage": raw.get("Homepage", ""),
            "essential": raw.get("Essential") == "yes",
            "depends_groups": [
                group
                for field in ("Pre-Depends", "Depends")
                for group in apt.parse_dep_field(raw.get(field, ""))
            ],
            # Dependencias de build solo como metadatos: no entran en el
            # grafo de runtime ni en los ciclos de runtime.
            "build_depends_groups": [
                group
                for field in ("Build-Depends", "Build-Depends-Indep",
                              "Build-Depends-Arch")
                for group in apt.parse_dep_field(raw.get(field, ""))
            ],
            "provides": apt.parse_versioned_field(raw.get("Provides", "")),
            "recommends": apt.parse_versioned_field(raw.get("Recommends", "")),
            "conflicts": apt.parse_versioned_field(raw.get("Conflicts", "")),
            "breaks": apt.parse_versioned_field(raw.get("Breaks", "")),
            "replaces": apt.parse_versioned_field(raw.get("Replaces", "")),
        }
        prev = packages.get(name)
        if prev is None:
            packages[name] = record
            order.append(name)
        elif apt.compare_versions(version, prev["version"]) > 0:
            dropped.append({"name": name, "version": prev["version"],
                            "reason": "versión menor que la seleccionada"})
            packages[name] = record
            providers_raw = [p for p in providers_raw if p[0] != name]
        else:
            dropped.append({"name": name, "version": version,
                            "reason": "versión menor o repetida"})
            continue
        for spec in record["provides"]:
            providers_raw.append((name, spec))
    providers: dict[str, list[tuple[str, str | None]]] = {}
    for provider, spec in providers_raw:
        if provider not in packages:
            continue
        entry = (provider, spec.get("version"))
        lst = providers.setdefault(spec["name"], [])
        if entry not in lst:
            lst.append(entry)
    return {
        "packages": packages,
        "order": order,
        "providers": providers,
        "dropped": dropped,
        "excluded": excluded,
        "index_packages": len(parsed),
    }


def _pacman_dep_groups(raw_items: list[str] | None) -> list[list[tuple[str, str | None, str | None]]]:
    """Grupos OR lógicos de depends Pacman (cada línea es un grupo)."""
    groups: list[list[tuple[str, str | None, str | None]]] = []
    for group in pac.parse_dep_groups(raw_items or []):
        alts = [(alt["name"], alt["op"], alt["version"]) for alt in group]
        if alts:
            groups.append(alts)
    return groups


def parse_pacman_packages(path: Path, src: dict, sid: str, arch: str) -> dict:
    """Interpreta una base ``.db`` Pacman con el adaptador puro Python."""
    db = pac.load_db(path)
    base_url = src["base_url"].rstrip("/")
    packages: dict[str, dict] = {}
    order: list[str] = []
    excluded: list[dict] = []
    providers: dict[str, list[tuple[str, str | None]]] = {}
    for name, rec in db.items():
        version = rec.get("version") or ""
        if not name or not version:
            raise CatalogError(f"{sid}: registro .db sin nombre/versión")
        pkg_arch = rec.get("arch") or arch
        if pkg_arch not in (arch, "all", "any"):
            excluded.append({"name": name, "version": version, "arch": pkg_arch})
            continue
        filename = rec.get("filename") or f"{name}-{version}-{pkg_arch}.pkg.tar.xz"
        sha256 = rec.get("sha256") or ""
        if not sha256:
            raise CatalogError(f"{sid}: paquete {name!r} sin SHA256SUM")
        provides = pac.parse_dep_field(rec.get("provides") or [])
        for spec in provides:
            # alpm admite Provides con comparadores (p. ej. el TUR real publica
            # ``mesa<22.3.3-2`` en %PROVIDES%); el operador no restringe la
            # capacidad: la versión declarada es la que se compara después.
            if spec.get("op") not in (None, *pac.VERSION_OPS):
                raise CatalogError(
                    f"{sid}: Provides con operador no soportado en {name!r}: "
                    f"{spec.get('op')}")
        record = {
            "name": name,
            "version": version,
            "package_arch": pkg_arch,
            "filename": filename,
            "url": f"{base_url}/{arch}/{filename}",
            "sha256": sha256,
            "description": rec.get("desc", ""),
            "homepage": rec.get("url", ""),
            "essential": False,
            "base": rec.get("base", ""),
            "split_package": bool(
                rec.get("base") and rec.get("base") != name),
            "depends_groups": (
                [[(alt["name"], alt["op"], alt["version"]) for alt in group]
                 for group in rec.get("depends_groups") or []
                 if group]
                if rec.get("depends_groups") else
                _pacman_dep_groups(rec.get("depends") or [])),
            "build_depends_groups": _pacman_dep_groups(
                rec.get("makedepends") or []),
            "provides": provides,
            "recommends": pac.parse_dep_field(rec.get("optdepends") or []),
            "conflicts": pac.parse_dep_field(rec.get("conflicts") or []),
            "breaks": [],
            "replaces": pac.parse_dep_field(rec.get("replaces") or []),
            "license": rec.get("license") or [],
            "packager": rec.get("packager", ""),
            "builddate": rec.get("builddate", ""),
            "pgpsig": rec.get("pgpsig", ""),
        }
        packages[name] = record
        order.append(name)
        for spec in provides:
            entry = (name, spec.get("version"))
            lst = providers.setdefault(spec["name"], [])
            if entry not in lst:
                lst.append(entry)
    return {
        "packages": packages,
        "order": order,
        "providers": providers,
        "dropped": [],
        "excluded": excluded,
        "index_packages": len(db),
    }


def load_repo_source(config: dict, sid: str, arch: str,
                     sources_dir: Path, config_path: Path,
                     allow_unverified: bool = False) -> dict:
    src = config["sources"][sid]
    if arch not in src["architectures"]:
        raise CatalogError(f"{sid}: arquitectura {arch} no declarada")
    base = Path(sources_dir) / sid / arch
    meta_path = base / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"{sid}/{arch}: falta meta.json de fuente: {exc}") from exc
    if meta.get("source") != sid or meta.get("arch") != arch:
        raise CatalogError(f"{sid}/{arch}: meta.json no corresponde a la fuente")
    if meta.get("format") != src["format"]:
        raise CatalogError(
            f"{sid}/{arch}: format {meta.get('format')!r} != config {src['format']!r}")
    for field in ("abi", "priority", "trust", "stability", "key_fingerprint"):
        if meta.get(field) != src[field]:
            raise CatalogError(
                f"{sid}/{arch}: {field} del meta no coincide con la config "
                f"({meta.get(field)!r} != {src[field]!r})")
    if not meta.get("verified"):
        if not allow_unverified:
            raise CatalogError(f"{sid}/{arch}: índice sin verificación firmada")
    elif meta.get("verification") not in ("inrelease", "db-sig"):
        raise CatalogError(
            f"{sid}/{arch}: método de verificación desconocido {meta.get('verification')!r}")
    index_name = meta.get("index_path", "")
    if not index_name or "/" in index_name or "\\" in index_name or index_name in (".", ".."):
        raise CatalogError(f"{sid}/{arch}: index_path inválido: {index_name!r}")
    expected_name = "Packages" if src["format"] == "debian" else src["db_name"] + ".db"
    if index_name != expected_name:
        raise CatalogError(
            f"{sid}/{arch}: index_path {index_name!r} != {expected_name!r}")
    index_path = base / index_name
    if not index_path.is_file():
        raise CatalogError(f"{sid}/{arch}: falta el índice {index_path}")
    digest = sha256_file(index_path)
    if digest != meta.get("index_sha256"):
        raise CatalogError(
            f"{sid}/{arch}: SHA256 del índice no coincide con meta.json")
    try:
        expected_snapshot = rs.snapshot_id(meta)
    except KeyError as exc:
        raise CatalogError(f"{sid}/{arch}: meta.json incompleto ({exc})") from exc
    if meta.get("snapshot") != expected_snapshot:
        raise CatalogError(f"{sid}/{arch}: snapshot del meta no es determinista")
    if src["format"] == "debian":
        parsed = parse_debian_packages(index_path, src, sid, arch)
    else:
        parsed = parse_pacman_packages(index_path, src, sid, arch)
    return {
        "id": sid,
        "arch": arch,
        "config": src,
        "config_path": str(config_path),
        "meta": meta,
        "format": src["format"],
        "abi": src["abi"],
        "priority": src["priority"],
        "trust": src["trust"],
        "stability": src["stability"],
        "snapshot": meta["snapshot"],
        "verified": bool(meta.get("verified")),
        "verification": meta.get("verification", ""),
        "index_path": str(index_path),
        **parsed,
    }


def source_selection(config: dict, requested: list[str] | None,
                     include_disabled: bool = False) -> list[str]:
    if requested:
        selected: list[str] = []
        for name in requested:
            for part in name.split(","):
                part = part.strip()
                if not part:
                    continue
                sid = rs.resolve_alias(config, part)
                if sid is None:
                    raise CatalogError(f"fuente desconocida: {part}")
                if sid not in selected:
                    selected.append(sid)
        for sid in selected:
            if not config["sources"][sid]["sync"] and not include_disabled:
                raise CatalogError(
                    f"{sid}: fuente con sync=false (usa --include-disabled)")
        return selected
    selected = [sid for sid, src in sorted(config["sources"].items())
                if src["sync"] or (include_disabled and not src["sync"])]
    return selected


class Resolver:
    """Resolver determinista multirrepo con espacios de nombres cualificados.

    Semántica:
      - Las capacidades (nombre literal + ``Provides`` versionados o sin
        versión) se indexan de forma consistente y una capacidad sin versión
        declarada no satisface restricciones de versión.
      - Cada grupo OR se evalúa con todos sus candidatos (literales primero y
        proveedores después, por prioridad de repo) y se conservan todas las
        alternativas que satisfacen la restricción.
      - Selección greedy completa: un paquete broken (por restricción, ausencia
        o dependencia a otro broken) no bloquea una alternativa/proveedor sano;
        el punto fijo se calcula sobre todo el multirrepo cargado.
      - Validación final de consistencia: cada arista del manifiesto debe
        apuntar a un paquete existente y satisfacer la restricción declarada.
      - Dependencias de build (``Build-Depends``/``makedepends``) son
        metadatos separados y no contaminan el grafo/ciclos de runtime.

    NPS-016: cada paquete conserva un camino rápido greedy (primera opción
    sana o auto-proveedor) y, solo si las aristas elegidas entran en
    conflicto declarado entre sí o con el declarante, activa una búsqueda DFS
    acotada y determinista sobre las alternativas de todos sus grupos. Los
    estados equivalentes se deduplican, el presupuesto es controlado y el
    resultado distingue solución, conflicto demostrado en el universo
    modelado y búsqueda incompleta por presupuesto (nunca presenta el
    agotamiento como prueba de insatisfacibilidad). El catálogo resuelve el
    universo completo de paquetes por repo; la selección coordinada de un
    subconjunto instalable pertenece al planificador de cierre y al import
    selectivo Pacman, que reutilizan estas mismas reglas de capacidad,
    versión, ABI/repositorio y conflicto.
    """

    def __init__(self, config: dict, repos: dict[str, dict],
                 max_search_states: int | None = None):
        self.config = config
        self.repos = repos
        self.system_virtual = set(config.get("system_virtual_dependencies", []))
        try:
            budget = int(max_search_states) if max_search_states is not None else 20000
        except (TypeError, ValueError):
            budget = 20000
        self.max_search_states = budget if budget > 0 else 20000
        self._conflict_cache: dict[tuple[str, str], bool] = {}

    def conflicts_with(self, owner_repo_id: str, owner_name: str,
                       target_qualified: str) -> bool:
        """¿El paquete declarante entra en conflicto con el candidato destino?

        Comparte la semántica de capacidades/versiones de ``try_dep``: un
        ``Conflicts``/``Breaks`` casa por nombre literal o ``Provides`` con
        la versión declarada en éste, y solo dentro de los repositorios
        permitidos al declarante. Reutilizado por el resolvedor y por el
        import selectivo Pacman para no duplicar reglas de conflicto.
        """
        key = (f"{owner_repo_id}/{owner_name}", target_qualified)
        if key in self._conflict_cache:
            return self._conflict_cache[key]
        result = False
        owner_repo = self.repos.get(owner_repo_id)
        target_repo_id, _, target_name = target_qualified.partition("/")
        target_repo = self.repos.get(target_repo_id)
        if (owner_repo is not None and target_repo is not None
                and owner_name in owner_repo["packages"]
                and target_name in target_repo["packages"]
                and target_qualified != f"{owner_repo_id}/{owner_name}"):
            pkg = owner_repo["packages"][owner_name]
            for conflict_kind in ("conflicts", "breaks"):
                for spec in pkg.get(conflict_kind, []) or []:
                    attempt = self.try_dep(
                        owner_repo, spec["name"], spec.get("op"),
                        spec.get("version"))
                    if any(opt["qualified"] == target_qualified
                           for opt in attempt.get("options", [])):
                        result = True
                        break
                if result:
                    break
        self._conflict_cache[key] = result
        return result

    def targets_conflict(self, a_qualified: str, b_qualified: str) -> bool:
        if a_qualified == b_qualified:
            return False
        a_repo, _, a_name = a_qualified.partition("/")
        b_repo, _, b_name = b_qualified.partition("/")
        return (self.conflicts_with(a_repo, a_name, b_qualified)
                or self.conflicts_with(b_repo, b_name, a_qualified))

    @staticmethod
    def q(repo: str, name: str) -> str:
        return f"{repo}/{name}"

    def allowed_repo_ids(self, owner: dict, dep_name: str) -> list[str]:
        """Ids de repositorios permitidos y su orden determinista de prioridad."""
        return [r["id"] for r in self._allowed_repos(owner, dep_name)]

    def dependency_options(self, owner: dict, dep_name: str,
                            op: str | None, wanted: str | None) -> dict:
        """Opciones completas de una capacidad usando la semántica compartida.

        Devuelve el análisis sin mutar el informe: candidatos literales y
        todos los proveedores elegibles, satisfacción versionada, violaciones
        de versión y denegaciones por política ABI/allowlist. Reutilizado por
        la resolución de catálogo, el import selectivo y otras rutas que
        necesiten exactamente las mismas reglas.
        """
        return self.try_dep(owner, dep_name, op, wanted)

    def analyze_dependency_group(self, owner: dict, group: list[tuple]) -> dict:
        """Analiza un grupo OR completo con opciones y motivos deterministas."""
        options: list[dict] = []
        violations: list[dict] = []
        denied: list[dict] = []
        missing: list[dict] = []
        seen_opt: set[str] = set()
        system_alts: list[tuple[str, str | None, str | None]] = []
        system_unconstrained = False
        all_system = True
        for dep, op, ver in group:
            if dep in self.system_virtual:
                system_alts.append((dep, op, ver))
                if not op and not ver:
                    system_unconstrained = True
            else:
                all_system = False
            attempt = self.try_dep(owner, dep, op, ver)
            if attempt["denied"] is not None:
                denied.append(dict(attempt["denied"]))
            if attempt["satisfied"]:
                for opt in attempt["options"]:
                    q = opt["qualified"]
                    if q not in seen_opt:
                        seen_opt.add(q)
                        options.append(opt)
            elif attempt["violations"]:
                violations.extend(attempt["violations"])
            elif not attempt["existed"] and dep not in self.system_virtual:
                missing.append({"dependency": dep, "op": op, "wanted": ver})
        kind = ("options" if options else
                "virtual" if all_system and system_alts else
                "system" if system_unconstrained else
                "violation" if violations else "missing")
        return {
            "raw": [{"name": d, "op": o, "version": v}
                    for d, o, v in group],
            "options": options,
            "violations": violations,
            "denied": denied,
            "missing": missing,
            "system_alts": system_alts,
            "system_unconstrained": system_unconstrained,
            "all_system": all_system,
            "kind": kind,
        }

    def _allowed_repos(self, owner: dict, dep_name: str) -> list[dict]:
        out = []
        allowed = owner["config"].get("allowed_dependencies") or []
        if owner["id"] not in allowed:
            allowed = list(allowed) + [owner["id"]]
        for sid in allowed:
            repo = self.repos.get(sid)
            if repo is None:
                continue
            if sid != owner["id"] and repo["abi"] != owner["abi"]:
                if owner["config"].get("cross_abi_policy") != "allowlist":
                    continue
                allow = owner["config"].get("cross_abi_allowlist") or []
                if dep_name not in allow:
                    continue
            out.append(repo)
        out.sort(key=lambda r: (-r["priority"], r["id"]))
        return out

    def _disallowed_presence(self, owner: dict, dep_name: str) -> list[str]:
        """Repos seleccionados con el nombre, excluidos por política ABI/allow."""
        allowed_ids = {r["id"] for r in self._allowed_repos(owner, dep_name)}
        present = []
        for sid in sorted(self.repos):
            repo = self.repos[sid]
            if sid in allowed_ids:
                continue
            pkg = repo["packages"].get(dep_name)
            if pkg or dep_name in repo["providers"]:
                present.append(sid)
        return present

    def _candidate_list(self, owner: dict, dep_name: str
                        ) -> list[tuple[dict, dict, str | None]]:
        """Candidatos completos: literales primero, luego proveedores.

        Cada elemento es ``(repo, pkg, version_para_restriccion)``. Para un
        literal se usa ``pkg["version"]``; para un proveedor, la versión
        declarada en ``Provides`` (``None`` si no declara versión y nunca se
        hereda la del paquete proveedor).
        """
        eligible = self._allowed_repos(owner, dep_name)
        candidates: list[tuple[dict, dict, str | None]] = []
        seen: set[tuple[str, str, str | None]] = set()
        for repo in eligible:
            pkg = repo["packages"].get(dep_name)
            if pkg is not None:
                key = (repo["id"], pkg["name"], pkg["version"])
                if key not in seen:
                    candidates.append((repo, pkg, pkg["version"]))
                    seen.add(key)
        for repo in eligible:
            for provider_name, pver in repo["providers"].get(dep_name, []):
                pkg = repo["packages"].get(provider_name)
                if pkg is None:
                    continue
                key = (repo["id"], pkg["name"], pver)
                if key not in seen:
                    candidates.append((repo, pkg, pver))
                    seen.add(key)
        return candidates

    def try_dep(self, owner: dict, dep_name: str, op: str | None,
                wanted: str | None) -> dict:
        """Prueba una dependencia concreta sin mutar el informe."""
        candidates = self._candidate_list(owner, dep_name)
        if not candidates:
            present = self._disallowed_presence(owner, dep_name)
            denied = {
                "dependency": dep_name,
                "present_in": present,
                "policy": owner["config"].get("cross_abi_policy", "deny"),
                "allowlist": owner["config"].get("cross_abi_allowlist", []),
            } if present else None
            return {"candidate": None, "satisfied": False, "existed": False,
                    "violations": [], "denied": denied, "options": []}
        options = []
        violations = []
        first_violating = None
        for repo, pkg, version in candidates:
            qualified = self.q(repo["id"], pkg["name"])
            if version_satisfies(owner["format"], repo["format"], version,
                                 op, wanted):
                options.append({
                    "qualified": qualified,
                    "repo": repo["id"],
                    "name": pkg["name"],
                    "dep": dep_name,
                    "version": version,
                    "provided": version is not None and
                    dep_name != pkg["name"],
                })
            else:
                if first_violating is None:
                    first_violating = qualified
                violations.append({
                    "dependency": dep_name,
                    "op": op,
                    "wanted": wanted,
                    "candidate": pkg["name"],
                    "candidate_repo": repo["id"],
                    "candidate_qualified": qualified,
                    "found": (version if version is not None
                              else "sin versión declarada en Provides"),
                })
        if options:
            return {"candidate": options[0]["qualified"], "satisfied": True,
                    "existed": True, "violations": [], "denied": None,
                    "options": options}
        return {"candidate": first_violating, "satisfied": False,
                "existed": True, "violations": violations, "denied": None,
                "options": []}

    def candidate_version_for_conflicts(self, owner: dict, target: str):
        eligible = self._allowed_repos(owner, target)
        out = []
        seen = set()
        for repo in eligible:
            pkg = repo["packages"].get(target)
            if pkg is not None:
                key = (repo["id"], pkg["name"], pkg["version"])
                if key not in seen:
                    out.append((repo, pkg, pkg["version"]))
                    seen.add(key)
        for repo in eligible:
            for provider_name, pver in repo["providers"].get(target, []):
                pkg = repo["packages"].get(provider_name)
                key = (repo["id"], pkg["name"], pver) if pkg else None
                if pkg is not None and key not in seen:
                    out.append((repo, pkg, pver))
                    seen.add(key)
        return out

    def _analyze_package(self, repo: dict, name: str) -> list[dict]:
        """Analiza cada grupo de dependencias de runtime de un paquete."""
        pkg = repo["packages"][name]
        qualified = self.q(repo["id"], name)
        analyses: list[dict] = []
        for group in pkg["depends_groups"]:
            group = [tuple(alt) for alt in group]
            analysis = self.analyze_dependency_group(repo, group)
            violating_edges: list[str] = []
            for alt in group:
                dep, op, ver = alt
                attempt = self.try_dep(repo, dep, op, ver)
                if (not attempt["satisfied"] and attempt["candidate"]
                        and attempt["candidate"] not in violating_edges):
                    violating_edges.append(attempt["candidate"])
            analysis["violating_edges"] = violating_edges
            analysis["denied"] = [
                {
                    "package": qualified,
                    "package_name": name,
                    "package_qualified": qualified,
                    "declared_by": qualified,
                    **item,
                } for item in analysis["denied"]
            ]
            analyses.append(analysis)
        return analyses

    def _plan_package_resolution(self, repo: dict, name: str,
                                 groups: list[dict], broken: dict[str, set[str]]
                                 ) -> dict:
        """Elige una arista por grupo con camino rápido greedy y respaldo acotado.

        El camino rápido conserva la selección histórica (primera opción sana
        o auto-proveedor, si no la primera opción). Solo cuando las aristas
        elegidas entran en conflicto declarado entre sí o con el declarante se
        activa una búsqueda DFS determinista sobre las alternativas de todos
        los grupos del paquete, con estados visitados canónicos y presupuesto
        controlado. Devuelve estado explícito: ``solution``, ``unsatisfiable``
        (demostrado dentro del universo modelado) o ``incomplete`` (límite de
        búsqueda), nunca confunde agotamiento con insatisfacibilidad.
        """
        sid = repo["id"]
        qualified = self.q(sid, name)
        greedy: dict[int, str] = {}
        choices_by_group: dict[int, list[str]] = {}
        for gidx, group in enumerate(groups):
            if group["kind"] == "options":
                candidates: list[str] = []
                for opt in group["options"]:
                    q = opt["qualified"]
                    if q == qualified or not broken.get(q):
                        if q not in candidates:
                            candidates.append(q)
                if not candidates and group["options"]:
                    candidates = [group["options"][0]["qualified"]]
                if candidates:
                    greedy[gidx] = candidates[0]
                    choices_by_group[gidx] = candidates
            elif group["kind"] == "violation":
                if group.get("violating_edges"):
                    greedy[gidx] = group["violating_edges"][0]

        def all_conflicts(targets: dict[int, str]) -> tuple[str, str] | None:
            ordered = sorted(targets.items())
            for i, (_gi, a) in enumerate(ordered):
                a_repo, _, a_name = a.partition("/")
                if self.conflicts_with(sid, name, a) or \
                        self.conflicts_with(a_repo, a_name, qualified):
                    return (qualified, a)
                for _gj, b in ordered[i + 1:]:
                    if self.targets_conflict(a, b):
                        return (a, b)
            return None

        if not all_conflicts(greedy):
            return {
                "targets": greedy,
                "status": "solution",
                "method": "greedy",
                "visited_states": 1,
                "exhausted": False,
                "diagnostic": None,
            }

        fixed_targets: dict[int, str] = {}
        variable: list[tuple[int, list[str]]] = []
        for gidx, target in greedy.items():
            candidates = choices_by_group.get(gidx, [target])
            if len(candidates) == 1:
                fixed_targets[gidx] = candidates[0]
            else:
                variable.append((gidx, candidates))

        found = all_conflicts(fixed_targets)
        if found is not None:
            a, b = found
            return {
                "targets": greedy,
                "status": "unsatisfiable",
                "method": "bounded-backtracking",
                "visited_states": 0,
                "exhausted": False,
                "diagnostic": (
                    "conflicto entre dependencias seleccionadas: "
                    f"{a} y {b} sin alternativa compatible"),
            }

        visited: set[tuple[int, tuple[str, ...]]] = set()
        states = 0
        budget = self.max_search_states
        exhausted = False
        conflict_detail: list[str] = []

        def conflicts_with_current(candidate: str,
                                   current: dict[int, str]) -> str | None:
            c_repo, _, c_name = candidate.partition("/")
            if self.conflicts_with(sid, name, candidate) or \
                    self.conflicts_with(c_repo, c_name, qualified):
                return f"{qualified} y {candidate}"
            for _g, other in sorted(current.items()):
                if self.targets_conflict(candidate, other):
                    return f"{candidate} y {other}"
            return None

        def dfs(idx: int, current: dict[int, str]) -> dict[int, str] | None:
            nonlocal states, exhausted, conflict_detail
            key = (idx, tuple(current[g] for g in sorted(current)))
            if key in visited:
                return None
            if states >= budget:
                exhausted = True
                return None
            visited.add(key)
            states += 1
            if idx >= len(variable):
                # Validación final independiente del estado completo.
                problem = all_conflicts(current)
                if problem is not None:
                    conflict_detail.append(f"{problem[0]} y {problem[1]}")
                    return None
                return dict(current)
            gidx, candidates = variable[idx]
            for cand in candidates:
                problem = conflicts_with_current(cand, current)
                if problem is not None:
                    conflict_detail.append(problem)
                    continue
                new = dict(current)
                new[gidx] = cand
                found_solution = dfs(idx + 1, new)
                if found_solution is not None:
                    return found_solution
                if exhausted:
                    return None
            return None

        solution = dfs(0, dict(fixed_targets))
        if solution is not None:
            final_problem = all_conflicts(solution)
            if final_problem is not None:
                solution = None
        if solution is not None:
            return {
                "targets": solution,
                "status": "solution",
                "method": "bounded-backtracking",
                "visited_states": states,
                "exhausted": False,
                "diagnostic": None,
            }
        if exhausted:
            return {
                "targets": greedy,
                "status": "incomplete",
                "method": "bounded-backtracking",
                "visited_states": states,
                "exhausted": True,
                "diagnostic": (
                    "búsqueda acotada de dependencias incompleta: "
                    f"presupuesto agotado tras {states} estados "
                    f"(límite {budget}); no demuestra insatisfacibilidad"),
            }
        detail = (f" ({conflict_detail[0]})" if conflict_detail else "")
        return {
            "targets": greedy,
            "status": "unsatisfiable",
            "method": "bounded-backtracking",
            "visited_states": states,
            "exhausted": False,
            "diagnostic": (
                "conflicto entre dependencias seleccionadas sin combinación "
                f"válida en el universo modelado{detail}"),
        }

    def _resolve_repos(self, sids: list[str]) -> dict:
        analyses: dict[str, dict[str, list[dict]]] = {}
        info: dict[str, dict] = {}
        static_broken: dict[str, set[str]] = {}
        unresolved_groups: dict[str, list[dict]] = {}
        missing_alternatives: dict[str, set[str]] = {}
        declared_virtual: dict[str, set[str]] = {}
        cross_abi_denied: dict[str, list[dict]] = {}
        version_violations: dict[str, list[dict]] = {}
        for sid in sids:
            repo = self.repos[sid]
            analyses[sid] = {}
            unresolved_groups[sid] = []
            missing_alternatives[sid] = set()
            declared_virtual[sid] = set()
            cross_abi_denied[sid] = []
            version_violations[sid] = []
            for name in repo["order"]:
                pkg = repo["packages"][name]
                qualified = self.q(sid, name)
                info[qualified] = {"sid": sid, "name": name, "pkg": pkg}
                groups = self._analyze_package(repo, name)
                analyses[sid][name] = groups
                reasons = static_broken.setdefault(qualified, set())
                for group in groups:
                    cross_abi_denied[sid].extend(group["denied"])
                    kind = group["kind"]
                    if kind == "options" or kind == "system":
                        continue
                    if kind == "virtual":
                        # Grupo compuesto solo por virtuales de sistema: se
                        # satisface sin arista si alguna alternativa no tiene
                        # restricción; si todas la tienen, un virtual del
                        # sistema (sin versión) no puede satisfacerla.
                        constrained = not group["system_unconstrained"]
                        unresolved_groups[sid].append({
                            "package": name,
                            "package_qualified": qualified,
                            "group": group["raw"],
                            "reason": ("virtual de sistema con restricción "
                                       "de versión" if constrained else
                                       "virtual de sistema"),
                        })
                        for alt in group["raw"]:
                            d = alt["name"]
                            missing_alternatives[sid].add(d)
                            declared_virtual[sid].add(d)
                        if constrained:
                            reasons.add("restricción de versión no satisfecha")
                        continue
                    if kind == "violation":
                        reasons.add("restricción de versión no satisfecha")
                        for item in group["violations"]:
                            item = dict(item)
                            item["package"] = name
                            item["package_qualified"] = qualified
                            version_violations[sid].append(item)
                        continue
                    # missing: sin candidato en repos permitidos.
                    names = [alt["name"] for alt in group["raw"]]
                    any_denied = bool(group["denied"])
                    non_system = [d for d in names
                                  if d not in self.system_virtual]
                    unresolved_groups[sid].append({
                        "package": name,
                        "package_qualified": qualified,
                        "group": group["raw"],
                        "reason": "sin candidato en repos permitidos",
                    })
                    for d in names:
                        missing_alternatives[sid].add(d)
                        declared_virtual[sid].add(d)
                    if non_system:
                        reasons.add(
                            "dependencia no permitida por política de fuentes"
                            if any_denied else
                            "dependencia ausente en repos permitidos")
        # Punto fijo global: un paquete está broken si alguna de sus opciones
        # de dependencia solo ofrece paquetes broken (y no hay virtual de
        # sistema que satisfaga el grupo), o si la búsqueda acotada demuestra
        # un conflicto entre aristas del propio paquete / agota su presupuesto.
        def compute_broken(edge_reasons: dict[str, set[str]]) -> dict[str, set[str]]:
            current: dict[str, set[str]] = {
                q: set(r) for q, r in static_broken.items()}
            for q, reasons in edge_reasons.items():
                current.setdefault(q, set()).update(reasons)
            for _round in range(max(4, len(info) + 4)):
                changed = False
                for qualified, meta in info.items():
                    sid = meta["sid"]
                    name = meta["name"]
                    for group in analyses[sid][name]:
                        if group["kind"] != "options":
                            continue
                        usable = False
                        for opt in group["options"]:
                            if opt["qualified"] == qualified:
                                usable = True
                                break
                            if not current.get(opt["qualified"]):
                                usable = True
                                break
                        if not usable:
                            reason = "dependencia apunta a paquete broken en el cierre"
                            if reason not in current[qualified]:
                                current[qualified].add(reason)
                                changed = True
                if not changed:
                    break
            return current

        broken = compute_broken({})
        plans: dict[str, dict] = {}
        stats_by_sid: dict[str, dict] = {}
        for _round in range(max(4, len(info) + 4)):
            new_plans: dict[str, dict] = {}
            new_edge_reasons: dict[str, set[str]] = {}
            new_stats: dict[str, dict] = {}
            for sid in sids:
                repo = self.repos[sid]
                stats_sid = {
                    "method": "greedy",
                    "visited_states": 0,
                    "budget": self.max_search_states,
                    "exhausted": False,
                    "fallback_packages": 0,
                    "unsatisfiable_packages": 0,
                    "incomplete_packages": 0,
                }
                for name in repo["order"]:
                    qualified = self.q(sid, name)
                    plan = self._plan_package_resolution(
                        repo, name, analyses[sid][name], broken)
                    new_plans[qualified] = plan
                    stats_sid["visited_states"] += plan["visited_states"]
                    if plan["method"] == "bounded-backtracking":
                        stats_sid["method"] = "bounded-backtracking"
                        stats_sid["fallback_packages"] += 1
                    if plan["status"] == "incomplete":
                        stats_sid["exhausted"] = True
                        stats_sid["incomplete_packages"] += 1
                    elif plan["status"] == "unsatisfiable":
                        stats_sid["unsatisfiable_packages"] += 1
                    if plan["status"] != "solution" and plan.get("diagnostic"):
                        new_edge_reasons.setdefault(qualified, set()).add(
                            plan["diagnostic"])
                new_stats[sid] = stats_sid
            new_broken = compute_broken(new_edge_reasons)
            plans = new_plans
            stats_by_sid = new_stats
            if new_broken == broken:
                break
            broken = new_broken

        result = {"manifests": {}, "reports": {}, "cycles": [], "graph": {},
                  "build_graph": {}, "build_cycles": [], "consistency_errors": [],
                  "search": {}}
        for sid in sids:
            repo = self.repos[sid]
            manifest: dict[str, dict] = {}
            dep_declarations: list[tuple[str, list[str], list[str]]] = []
            qualified_dep_graph: dict[str, list[str]] = {}
            qualified_build_graph: dict[str, list[str]] = {}
            cross_edges: dict[str, int] = {}
            closure_conflicts: list[dict] = []
            final_consistency: list[dict] = []
            for name in repo["order"]:
                qualified = self.q(sid, name)
                pkg = repo["packages"][name]
                dep_names: list[str] = []
                dep_qualified: list[str] = []
                plan_targets = plans.get(qualified, {}).get("targets", {})
                for gidx, group in enumerate(analyses[sid][name]):
                    resolved = plan_targets.get(gidx)
                    if resolved and resolved != qualified:
                        target_repo, _, target_name = resolved.partition("/")
                        if resolved not in dep_qualified:
                            dep_names.append(target_name)
                            dep_qualified.append(resolved)
                        if target_repo != sid:
                            cross_edges[target_repo] =                                 cross_edges.get(target_repo, 0) + 1
                dep_declarations.append((name, dep_names, dep_qualified))
                qualified_dep_graph[qualified] = list(dep_qualified)
                # Grafo de build solo informativo (para ciclos de build).
                build_edges: list[str] = []
                for group in pkg.get("build_depends_groups") or []:
                    for dep, _op, _ver in group:
                        for repo2 in self._allowed_repos(repo, dep):
                            if dep in repo2["packages"]:
                                target = self.q(repo2["id"], dep)
                                if target != qualified and target not in build_edges:
                                    build_edges.append(target)
                                break
                qualified_build_graph[qualified] = build_edges
                # Conflictos del cierre (mismo criterio que el conversor legado).
                for conflict_kind in ("conflicts", "breaks"):
                    for spec_ in pkg.get(conflict_kind, []):
                        for cand_repo, cand_pkg, cand_ver in \
                                self.candidate_version_for_conflicts(repo, spec_["name"]):
                            if cand_repo["id"] == sid and cand_pkg["name"] == name:
                                continue
                            if version_satisfies(repo["format"], cand_repo["format"],
                                                 cand_ver, spec_.get("op"),
                                                 spec_.get("version")):
                                closure_conflicts.append({
                                    "package": name,
                                    "package_qualified": qualified,
                                    "kind": conflict_kind,
                                    "other": cand_pkg["name"],
                                    "other_qualified": self.q(cand_repo["id"], cand_pkg["name"]),
                                    "op": spec_.get("op"),
                                    "version": spec_.get("version"),
                                    "found": cand_ver,
                                })

            for name, dep_names, dep_qualified in dep_declarations:
                pkg = repo["packages"][name]
                qualified = self.q(sid, name)
                identity = package_identity(
                    sid, name, repo["arch"], pkg["package_arch"], pkg["version"],
                    repo["snapshot"], pkg["sha256"], repo["abi"])
                reasons = sorted(broken.get(qualified, set()))
                entry = {
                    "pname": name,
                    "version": pkg["version"],
                    "arch": pkg["package_arch"],
                    "system": f"{repo['arch']}-android",
                    "url": pkg["url"],
                    "sha256": pkg["sha256"],
                    "depends": dep_names,
                    "provides": pkg["provides"],
                    "recommends": pkg["recommends"],
                    "conflicts": pkg["conflicts"],
                    "breaks": pkg["breaks"],
                    "replaces": pkg["replaces"],
                    "essential": pkg["essential"],
                    "broken": bool(reasons),
                    "description": pkg["description"],
                    "homepage": pkg["homepage"],
                    "name": name,
                    "repo": sid,
                    "abi": repo["abi"],
                    "catalog_arch": repo["arch"],
                    "format": repo["format"],
                    "qualified": qualified,
                    "filename": pkg["filename"],
                    "depends_qualified": dep_qualified,
                    "build_depends": [
                        [{"name": d, "op": o, "version": v} for d, o, v in g]
                        for g in (pkg.get("build_depends_groups") or [])
                    ],
                    "identity": identity,
                    "id": identity_id(identity),
                    "broken_reasons": reasons,
                }
                if repo["format"] == "pacman":
                    entry["license"] = pkg.get("license", [])
                    entry["base"] = pkg.get("base", "")
                    entry["split_package"] = bool(pkg.get("split_package"))
                    entry["extra"] = {
                        "packager": pkg.get("packager", ""),
                        "builddate": pkg.get("builddate", ""),
                        "pgpsig": pkg.get("pgpsig", ""),
                        "base": pkg.get("base", ""),
                    }
                manifest[name] = entry

            # Validación final de consistencia: cada arista debe existir en su
            # repo y satisfacer al menos una restricción del grupo declarado.
            for name in repo["order"]:
                entry = manifest[name]
                qualified = entry["qualified"]
                pkg = repo["packages"][name]
                for edge in entry["depends_qualified"]:
                    target_repo, _, target_name = edge.partition("/")
                    target_pkg = None
                    target_repo_obj = self.repos.get(target_repo)
                    if target_repo_obj is not None:
                        target_pkg = target_repo_obj["packages"].get(target_name)
                    if target_pkg is None:
                        final_consistency.append({
                            "package_qualified": entry["qualified"],
                            "dependency": edge,
                            "reason": "arista final apunta a paquete inexistente",
                        })
                        entry["broken"] = True
                        if "validación final de consistencia fallida" not in entry["broken_reasons"]:
                            entry["broken_reasons"] = sorted(set(entry["broken_reasons"]) | {
                                "validación final de consistencia fallida"})
                for group in pkg["depends_groups"]:
                    if not any(entry["depends_qualified"]):
                        # Sin aristas: solo es consistente si el grupo es
                        # virtual de sistema (sin restricción) o no tenía
                        # candidatos (ya marcado broken si procedía).
                        continue
                    # Revalidar solo cuando hay aristas candidatas del grupo.
                    group_opts = set()
                    for dep, op, ver in group:
                        attempt = self.try_dep(repo, dep, op, ver)
                        for opt in attempt["options"]:
                            group_opts.add(opt["qualified"])
                        if dep in self.system_virtual and not op and not ver:
                            group_opts.add(None)
                    if group_opts and not (
                            qualified in group_opts or any(
                                e in group_opts for e in entry["depends_qualified"])):
                        # El grupo no está cubierto por ninguna arista final
                        # ni por el propio paquete (auto-Provides).
                        has_virtual = None in group_opts
                        if not has_virtual:
                            final_consistency.append({
                                "package_qualified": entry["qualified"],
                                "dependency": [{"name": d, "op": o, "version": v}
                                               for d, o, v in group],
                                "reason": "grupo sin arista consistente en el cierre final",
                            })
                            entry["broken"] = True
                            entry["broken_reasons"] = sorted(set(entry["broken_reasons"]) | {
                                "validación final de consistencia fallida"})
            repo["dep_graph"] = qualified_dep_graph
            repo["build_dep_graph"] = qualified_build_graph
            repo["cross_edges"] = cross_edges
            virtual = sorted(d for d in declared_virtual[sid]
                             if d in self.system_virtual or
                             d in missing_alternatives[sid])
            dedup_denied = self._dedup_denied(cross_abi_denied[sid])
            report = {
                "schema": SCHEMA,
                "arch": repo["arch"],
                "repo": sid,
                "seeds": [],
                "semantics_rev": f"m21-multirepo-3:{repo['format']}",
                "search": stats_by_sid.get(sid, {
                    "method": "greedy", "visited_states": 0,
                    "budget": self.max_search_states, "exhausted": False,
                    "fallback_packages": 0, "unsatisfiable_packages": 0,
                    "incomplete_packages": 0,
                }),
                "selected": len(manifest),
                "unresolved": sorted(
                    f"{e['name']} (arch {e['arch']})" for e in repo["excluded"]),
                "excluded_arch": repo["excluded"],
                "dropped_duplicates": repo["dropped"],
                "virtual": virtual,
                "system_virtual": sorted(d for d in declared_virtual[sid]
                                         if d in self.system_virtual),
                "missing_alternatives": sorted(
                    d for d in missing_alternatives[sid]
                    if d not in self.system_virtual),
                "version_violations": version_violations[sid],
                "closure_conflicts": closure_conflicts,
                "cross_abi_denied": dedup_denied,
                "unresolved_groups": unresolved_groups[sid],
                "cycles": [],
                "build_cycles": [],
                "consistency_errors": [
                    e for e in final_consistency
                    if e["package_qualified"].startswith(sid + "/")
                ],
                "broken_packages": sorted(
                    name for name, e in manifest.items() if e["broken"]),
                "cross_repo_depends": dict(sorted(cross_edges.items())),
                "packages": {name: e["version"] for name, e in sorted(manifest.items())},
            }
            result["manifests"][sid] = manifest
            result["reports"][sid] = report
            result["graph"].update(qualified_dep_graph)
            result["build_graph"].update(qualified_build_graph)
            result["consistency_errors"].extend(
                e for e in final_consistency
                if e["package_qualified"].startswith(sid + "/"))
        cycles = apt.find_cycles(result["graph"])
        build_cycles = apt.find_cycles(result["build_graph"])
        result["cycles"] = cycles
        result["build_cycles"] = build_cycles
        for sid, report in result["reports"].items():
            prefix = sid + "/"
            report["cycles"] = [
                cyc for cyc in cycles
                if any(node.startswith(prefix) for node in cyc)
            ]
            report["build_cycles"] = [
                cyc for cyc in build_cycles
                if any(node.startswith(prefix) for node in cyc)
            ]
        total_stats = {
            "method": "greedy",
            "visited_states": 0,
            "budget": self.max_search_states,
            "exhausted": False,
            "fallback_packages": 0,
            "unsatisfiable_packages": 0,
            "incomplete_packages": 0,
        }
        for stats_sid in stats_by_sid.values():
            if stats_sid["method"] == "bounded-backtracking":
                total_stats["method"] = "bounded-backtracking"
            for field in ("visited_states", "fallback_packages",
                          "unsatisfiable_packages", "incomplete_packages"):
                total_stats[field] += stats_sid[field]
            total_stats["exhausted"] = (
                total_stats["exhausted"] or stats_sid["exhausted"])
        result["search"] = total_stats
        return result

    def resolve_repo(self, repo: dict) -> tuple[dict, dict]:
        result = self._resolve_repos([repo["id"]])
        return result["manifests"][repo["id"]], result["reports"][repo["id"]]

    def resolve_all(self) -> dict:
        return self._resolve_repos(sorted(self.repos))

    @staticmethod
    def _dedup_denied(items: list[dict]) -> list[dict]:
        seen = set()
        out = []
        for item in items:
            key = (item.get("package_qualified"), item.get("dependency"))
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

def repo_metadata(repo: dict, manifest: dict, report: dict) -> dict:
    src = repo["config"]
    meta = repo["meta"]
    source = {
        "url": meta.get("url", ""),
        "index_path": meta.get("index_path", ""),
        "index_sha256": meta.get("index_sha256", ""),
        "size": meta.get("size", 0),
        "verification": meta.get("verification", ""),
        "verified": bool(meta.get("verified")),
        "inrelease_sha256": meta.get("inrelease_sha256", ""),
        "inrelease_fields": meta.get("inrelease_fields", {}),
        "sig_sha256": meta.get("sig_sha256", ""),
        "key_file": src["key_file"],
        "key_fingerprint": src["key_fingerprint"],
        "distribution": meta.get("distribution", src.get("distribution", "")),
        "component": meta.get("component", src.get("component", "")),
        "db_name": meta.get("db_name", src.get("db_name", "")),
        "base_url": src["base_url"],
    }
    counts = {
        "index_packages": repo["index_packages"],
        "selected": len(manifest),
        "dropped_duplicates": len(repo["dropped"]),
        "excluded_arch": len(repo["excluded"]),
        "broken": len(report["broken_packages"]),
    }
    return {
        "schema": SCHEMA,
        "repo": repo["id"],
        "arch": repo["arch"],
        "format": repo["format"],
        "abi": repo["abi"],
        "priority": repo["priority"],
        "trust": repo["trust"],
        "stability": repo["stability"],
        "sync": src["sync"],
        "default_enabled": src["default_enabled"],
        "required": bool(src.get("required", False)),
        "aliases": src.get("aliases", []),
        "metapackage": next((m for m, s in sorted(
            (repo.get("repo_metapackages") or {}).items()) if s == repo["id"]), ""),
        "snapshot": repo["snapshot"],
        "source": source,
        "allowed_dependencies": src["allowed_dependencies"],
        "cross_abi_policy": src.get("cross_abi_policy", "deny"),
        "cross_abi_allowlist": src.get("cross_abi_allowlist", []),
        "policy": src.get("policy", {}),
        "upstream": src.get("upstream", {}),
        "notes": src.get("notes", ""),
        "counts": counts,
        # La integración (build/publicación) se declara en fases posteriores;
        # aquí solo consta el estado de detección/importación del catálogo.
        "integration": {
            "detected": True,
            "imported_metadata": True,
            "published": False,
            "installable": False,
            "executable": False,
        },
    }


def build_catalog(config_path: Path, sources_dir: Path, arch: str,
                  sources: list[str], out_dir: Path,
                  include_disabled: bool = False,
                  allow_unverified: bool = False,
                  recipe_version: int = 1,
                  recipe_v3_packages=None,
                  toolchain_manifest: Path | None = None) -> dict:
    if int(recipe_version) not in (1, 2, 3, 4):
        raise CatalogError(f"recipe_version no soportada: {recipe_version!r}")
    toolchain = None
    if int(recipe_version) == 4:
        if toolchain_manifest is None:
            raise CatalogError(
                "--recipe-version 4 requiere --toolchain-manifest")
        import importlib.util
        rv4_path = Path(__file__).resolve().with_name("termux-recipe-v4.py")
        spec = importlib.util.spec_from_file_location(
            "recipe_v4_multirepo", rv4_path)
        if spec is None or spec.loader is None:
            raise CatalogError(f"no se pudo cargar {rv4_path}")
        rv4 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rv4)
        try:
            toolchain = rv4.load_toolchain(
                toolchain_manifest, arch=arch, system=f"{arch}-android")
        except rv4.RecipeV4Error as exc:
            raise CatalogError(f"toolchain Recipe v4 inválido: {exc}") from exc
    elif toolchain_manifest is not None:
        raise CatalogError(
            "--toolchain-manifest solo se admite con --recipe-version 4")
    v3_names = {n for n in (recipe_v3_packages or []) if n}
    if v3_names and int(recipe_version) != 1:
        raise CatalogError(
            "--recipe-v3-packages solo se combina con --recipe-version 1")
    config = rs.load_config(config_path, check_keys=True)
    if arch not in rs.SUPPORTED_ARCHES:
        raise CatalogError(f"arquitectura no soportada: {arch}")
    selected = source_selection(config, sources or None, include_disabled)
    excluded_sources: list[dict] = []
    if not sources:
        # Selección implícita: las fuentes que no declaran esta arquitectura
        # (p. ej. cgct linux-host solo x86_64) se excluyen y se reportan.
        # Si se piden explícitamente, load_repo_source falla cerrado.
        kept: list[str] = []
        for sid in selected:
            if arch not in config["sources"][sid]["architectures"]:
                excluded_sources.append({
                    "source": sid,
                    "reason": f"arquitectura {arch} no declarada",
                })
            else:
                kept.append(sid)
        selected = kept
    missing_required = [
        sid for sid, src in sorted(config["sources"].items())
        if src.get("required") and src["sync"] and sid not in selected
    ]
    if missing_required:
        raise CatalogError(
            f"falta fuente requerida: {', '.join(missing_required)}")
    repos: dict[str, dict] = {}
    for sid in selected:
        repo = load_repo_source(config, sid, arch, sources_dir, config_path,
                                allow_unverified=allow_unverified)
        repo["repo_metapackages"] = config.get("repo_metapackages", {})
        repos[sid] = repo
    result = Resolver(config, repos).resolve_all()
    if int(recipe_version) != 1:
        # Opt-in explícito para artefactos nuevos (p. ej. receta v3 con
        # normalización de symlinks); los manifiestos v1 históricos no
        # llevan el campo y sus store paths quedan intactos.
        for sid in sorted(repos):
            for pkg in result["manifests"][sid].values():
                pkg["recipe_version"] = int(recipe_version)
                if int(recipe_version) == 4:
                    pkg["toolchainId"] = toolchain["toolchainId"]
                    pkg["toolchainDigest"] = toolchain["toolchainDigest"]
    if v3_names:
        # Receta v3 selectiva: solo esos paquetes cambian de identidad; el
        # resto conserva el outPath v1 ya cacheado (no se reconstruye todo).
        found = set()
        for sid in sorted(repos):
            for name, pkg in result["manifests"][sid].items():
                cand = name if name in v3_names else pkg.get("name")
                if name in v3_names or (pkg.get("name") in v3_names):
                    pkg["recipe_version"] = 3
                    found.add(name if name in v3_names else pkg.get("name"))
        missing = sorted(v3_names - found)
        if missing:
            raise CatalogError(
                "recipe_v3_packages ausentes del catálogo: "
                + " ".join(missing))
    # metadatos por repo (pasando el config para metapaquetes)
    for sid, repo in repos.items():
        repo["repo_metapackages"] = config.get("repo_metapackages", {})
    repo_docs = {}
    report_docs = {}
    for sid in sorted(repos):
        repo_docs[sid] = repo_metadata(repos[sid], result["manifests"][sid],
                                       result["reports"][sid])
        report_docs[sid] = result["reports"][sid]
    cross_edges = []
    for sid in sorted(repos):
        for target, count in sorted(result["reports"][sid]["cross_repo_depends"].items()):
            cross_edges.append({"from": sid, "to": target, "count": count})
    aggregate_report = {
        "schema": SCHEMA,
        "arch": arch,
        "repos": len(repos),
        "selected": sum(r["selected"] for r in report_docs.values()),
        "broken": sum(len(r["broken_packages"]) for r in report_docs.values()),
        "unresolved_groups": sum(len(r["unresolved_groups"])
                                 for r in report_docs.values()),
        "cross_abi_denied": sum(len(r["cross_abi_denied"])
                                for r in report_docs.values()),
        "cycles": result["cycles"],
        "cross_edges": cross_edges,
        "repo_reports": report_docs,
    }
    catalog_doc = {
        "schema": SCHEMA,
        "arch": arch,
        "config_updated": config.get("updated", ""),
        "repo_metapackages": config.get("repo_metapackages", {}),
        "repos": repo_docs,
        "cross_edges": cross_edges,
        "summary": {
            "repos": len(repos),
            "packages": aggregate_report["selected"],
            "broken": aggregate_report["broken"],
            "unresolved_groups": aggregate_report["unresolved_groups"],
            "cross_abi_denied": aggregate_report["cross_abi_denied"],
            "cycles": len(result["cycles"]),
        },
    }
    if excluded_sources:
        catalog_doc["excluded_sources"] = excluded_sources
        aggregate_report["excluded_sources"] = excluded_sources
    # Escritura atómica por fichero, solo tras calcular todo el catálogo.
    out_dir = Path(out_dir)
    files: dict[Path, str] = {}
    files[out_dir / "catalog.json"] = json.dumps(
        catalog_doc, indent=2, sort_keys=True) + "\n"
    files[out_dir / "report.json"] = json.dumps(
        aggregate_report, indent=2, sort_keys=True) + "\n"
    if toolchain is not None:
        files[out_dir / "recipe-v4-toolchain.json"] = json.dumps(
            toolchain, indent=2, sort_keys=True) + "\n"
    for sid in sorted(repos):
        base = out_dir / "repos" / sid
        files[base / "packages.json"] = json.dumps(
            result["manifests"][sid], indent=2, sort_keys=True) + "\n"
        files[base / "repo.json"] = json.dumps(
            repo_docs[sid], indent=2, sort_keys=True) + "\n"
        files[base / "report.json"] = json.dumps(
            report_docs[sid], indent=2, sort_keys=True) + "\n"
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    return {
        "out_dir": str(out_dir),
        "arch": arch,
        "repos": {
            sid: {
                "selected": report_docs[sid]["selected"],
                "broken": len(report_docs[sid]["broken_packages"]),
                "snapshot": repos[sid]["snapshot"],
            } for sid in sorted(repos)
        },
        "summary": catalog_doc["summary"],
        "cross_edges": cross_edges,
        "cycles": result["cycles"],
        "excluded_sources": excluded_sources,
    }


def _load_catalog_presence(catalog_dirs: list[str]) -> tuple[dict, dict, list]:
    """Carga nombres/provides de catálogos convertidos para reutilizarlos."""
    if not catalog_dirs:
        return {}, {}, []
    names: dict[str, list[dict]] = {}
    provides: dict[str, list[dict]] = {}
    repo_ids: set[str] = set()
    for catalog_dir in catalog_dirs:
        root = Path(catalog_dir) / "repos"
        if not root.is_dir():
            raise CatalogError(f"catálogo sin directorio repos/: {catalog_dir}")
        files = sorted(root.glob("*/packages.json"))
        if not files:
            raise CatalogError(f"catálogo sin repos/*/packages.json: {catalog_dir}")
        for path in files:
            sid = path.parent.name
            repo_ids.add(sid)
            try:
                packages = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise CatalogError(f"catálogo ilegible {path}: {exc}") from exc
            if not isinstance(packages, dict):
                raise CatalogError(f"packages.json inválido: {path}")
            for name, entry in packages.items():
                if not isinstance(entry, dict):
                    raise CatalogError(f"entrada inválida en {path}: {name}")
                qualified = entry.get("qualified") or f"{sid}/{name}"
                fmt = entry.get("format", "")
                version = entry.get("version", "")
                names.setdefault(name, []).append({
                    "fmt": fmt, "version": version, "qualified": qualified})
                for spec in entry.get("provides") or []:
                    if not isinstance(spec, dict) or not spec.get("name"):
                        continue
                    provides.setdefault(spec["name"], []).append({
                        "fmt": fmt,
                        "version": spec.get("version"),
                        "qualified": qualified,
                    })
    return names, provides, sorted(repo_ids)


def selective_pacman_import(config_path: Path, sources_dir: Path, arch: str,
                            sources: list[str], out_file: Path,
                            catalog_dirs: list[str] | None = None,
                            include: list[str] | None = None,
                            select_missing: bool = False,
                            include_disabled: bool = False,
                            allow_unverified: bool = False,
                            allow_overlap: bool = False,
                            max_search_states: int | None = None) -> dict:
    """Importa selectivamente metadatos Pacman sin copiar el repo completo.

    Las fuentes Pacman se verifican como en ``convert`` (meta firmado y
    SHA256 del ``.db``). Los paquetes semilla son ``--include`` explícitos o,
    con ``--select-missing``, los nombres ausentes del catálogo indicado en
    ``--from-catalog``. El cierre sigue las dependencias dentro de las fuentes
    Pacman permitidas por ``allowed_dependencies`` usando las mismas reglas
    de capacidad/versión/prioridad/ABI que ``Resolver``; si el catálogo Debian
    ya satisface nombre+versión, se reutiliza ese paquete y no se duplica.

    La selección explora todas las alternativas y proveedores elegibles con
    búsqueda acotada determinista (estados visitados únicos), en lugar de
    quedarse con el primer candidato. Distingue solución válida, combinación
    demostrada insatisfacible dentro del universo modelado y búsqueda
    incompleta por agotar el presupuesto; nunca presenta el agotamiento del
    presupuesto como prueba de insatisfacibilidad.
    """
    config = rs.load_config(config_path, check_keys=True)
    if arch not in rs.SUPPORTED_ARCHES:
        raise CatalogError(f"arquitectura no soportada: {arch}")
    if not sources:
        raise CatalogError("pacman-import requiere --source de fuentes Pacman")
    selected_sources = source_selection(config, sources, include_disabled)
    for sid in selected_sources:
        if config["sources"][sid]["format"] != "pacman":
            raise CatalogError(f"{sid}: no es una fuente Pacman")
    include = list(include or [])
    if not include and not select_missing:
        raise CatalogError("pacman-import requiere --include o --select-missing")
    budget = int(max_search_states) if max_search_states is not None else 20000
    if budget <= 0:
        budget = 20000
    catalog_names, catalog_provides, catalog_repos = \
        _load_catalog_presence(list(catalog_dirs or []))
    system_virtual = set(config.get("system_virtual_dependencies", []))
    repos: dict[str, dict] = {}
    for sid in selected_sources:
        repo = load_repo_source(config, sid, arch, Path(sources_dir),
                                config_path, allow_unverified=allow_unverified)
        repos[sid] = repo
    resolver = Resolver(config, repos)
    by_qualified: dict[str, tuple[str, dict]] = {}
    by_name: dict[str, list[str]] = {}
    for sid in sorted(repos):
        repo = repos[sid]
        for name, pkg in repo["packages"].items():
            key = f"{sid}/{name}"
            by_qualified[key] = (sid, pkg)
            by_name.setdefault(name, []).append(key)

    def seed_for(spec: str, automatic: bool = False) -> str:
        if "/" in spec:
            sid, name = spec.split("/", 1)
            key = f"{sid}/{name}"
            if key not in by_qualified:
                raise CatalogError(f"paquete Pacman inexistente: {spec}")
            if sid not in selected_sources:
                raise CatalogError(
                    f"{spec}: fuente {sid} no seleccionada en --source")
            return key
        keys = sorted(by_name.get(spec, []))
        if not keys:
            raise CatalogError(f"paquete Pacman inexistente: {spec}")
        if len(keys) > 1:
            if not automatic:
                raise CatalogError(
                    f"paquete Pacman ambiguo {spec}: usa cualificado "
                    f"({'/'.join(keys)})")
            # Automático: prioridad del resolutor (mayor prioridad, id).
            keys.sort(key=lambda k: (-repos[k.split('/', 1)[0]]["priority"], k))
        return keys[0]

    def catalog_matches(dep: str, op: str | None,
                        wanted: str | None) -> list[dict]:
        """Todas las coincidencias de catálogo para una alternativa."""
        entries: list[dict] = []
        seen: set[str] = set()
        for entry in catalog_names.get(dep, []) + catalog_provides.get(dep, []):
            q = entry.get("qualified")
            if not q or q in seen:
                continue
            if op and wanted:
                version = entry.get("version")
                if not version:
                    continue
                if not version_satisfies(
                        "pacman", entry.get("fmt", "pacman"),
                        version, op, wanted):
                    continue
            seen.add(q)
            entries.append(entry)
        entries.sort(key=lambda e: e.get("qualified", ""))
        return entries

    def group_options(sid: str, repo: dict, group: list[tuple]) -> list[dict]:
        """Opciones completas y deterministas de un grupo OR.

        Mantiene el orden semántico de alternativas (catálogo reutilizable,
        virtual de sistema sin restricción, luego candidatos Pacman por
        prioridad de repo con literal antes que proveedores). Usa
        ``Resolver.dependency_options`` para no duplicar las reglas de
        capacidades/versiones/política ABI.
        """
        out: list[dict] = []
        seen: set[tuple[str, str, str]] = set()

        def add(kind: str, key: str, name: str) -> None:
            sig = (kind, key, name)
            if sig in seen:
                return
            seen.add(sig)
            out.append({"kind": kind, "qualified": key, "name": name})

        for dep_name, op, wanted in group:
            for entry in catalog_matches(dep_name, op, wanted):
                add("catalog", entry["qualified"], dep_name)
            if dep_name in system_virtual and not op and not wanted:
                add("system", "", dep_name)
            attempt = resolver.dependency_options(
                repo, dep_name, op, wanted)
            for opt in attempt.get("options", []):
                q = opt["qualified"]
                if q in by_qualified:
                    add("pacman", q, dep_name)
        return out

    seeds: list[str] = []
    if select_missing:
        for name in sorted(by_name):
            if name in catalog_names:
                continue
            seeds.append(seed_for(name, automatic=True))
    for spec in include:
        key = seed_for(spec)
        name = by_qualified[key][1]["name"]
        if name in catalog_names and not allow_overlap:
            raise CatalogError(
                f"{key}: ya existe en el catálogo indicado "
                f"({catalog_names[name][0]['qualified']}); usa --allow-overlap "
                "solo con compatibilidad demostrada")
        seeds.append(key)
    seeds = sorted(set(seeds))
    if not seeds:
        raise CatalogError("importación selectiva vacía: nada que importar")

    options_cache: dict[tuple[str, int], list[dict]] = {}

    def options_for(key: str, gidx: int) -> list[dict]:
        cache_key = (key, gidx)
        if cache_key not in options_cache:
            sid, pkg = by_qualified[key]
            groups = pkg.get("depends_groups") or []
            group = [tuple(a) for a in groups[gidx]]
            options_cache[cache_key] = group_options(sid, repos[sid], group)
        return options_cache[cache_key]

    def option_satisfied(opt: dict, selected: set[str]) -> bool:
        return opt["kind"] in ("catalog", "system") or \
            opt["qualified"] in selected

    def conflicts_between(a_key: str, b_key: str) -> bool:
        if a_key == b_key:
            return False
        a_repo, _, a_name = a_key.partition("/")
        b_repo, _, b_name = b_key.partition("/")
        return (resolver.conflicts_with(a_repo, a_name, b_key)
                or resolver.conflicts_with(b_repo, b_name, a_key))

    visited: set[frozenset[str]] = set()
    stats = {"visited_states": 0, "budget": budget, "exhausted": False}
    failure: dict = {"reason": "sin candidatos", "package": None,
                     "group": None}

    def first_failure(selected: set[str]) -> dict | None:
        for key in sorted(selected):
            _sid, pkg = by_qualified[key]
            groups = pkg.get("depends_groups") or []
            for gidx, raw_group in enumerate(groups):
                opts = options_for(key, gidx)
                if not opts:
                    return {
                        "package": key,
                        "group": [list(a) for a in raw_group],
                        "reason": "dependencia no cubierta por catálogo ni Pacman",
                    }
                if any(option_satisfied(o, selected) for o in opts):
                    continue
                return {
                    "package": key,
                    "group": [list(a) for a in raw_group],
                    "options": opts,
                    "reason": "dependencia no cubierta por catálogo ni Pacman",
                }
        return None

    def search(selected: frozenset[str]) -> frozenset[str] | None:
        nonlocal failure
        if selected in visited:
            return None
        if stats["visited_states"] >= budget:
            stats["exhausted"] = True
            return None
        visited.add(selected)
        stats["visited_states"] += 1
        ordered = sorted(selected)
        for i, a_key in enumerate(ordered):
            for b_key in ordered[i + 1:]:
                if conflicts_between(a_key, b_key):
                    failure = {
                        "package": a_key,
                        "group": None,
                        "reason": (f"conflicto entre {a_key} y {b_key} "
                                   "en el cierre seleccionado"),
                    }
                    return None
        pending = first_failure(set(selected))
        if pending is None:
            return selected
        failure = pending
        opts = pending.get("options") or []
        # Un paquete sin opciones no tiene rama; las opciones catálogo/sistema
        # ya habrían satisfecho el grupo, así que las ramas son Pacman.
        for opt in opts:
            if opt["kind"] != "pacman":
                continue
            candidate_key = opt["qualified"]
            if candidate_key in selected:
                continue
            # Política ABI/allowlist ya se aplicó al construir opciones. Se
            # añade el candidato y se continúa el cierre; si introduce un
            # conflicto, el estado falla y se prueba la siguiente opción.
            found = search(selected | {candidate_key})
            if found is not None:
                return found
            if stats["exhausted"]:
                return None
        return None

    solution = search(frozenset(seeds))
    if solution is None:
        if stats["exhausted"]:
            detail = ""
            if failure.get("package"):
                detail = f" (último estado: {failure['package']}: " \
                         f"{failure.get('reason', '')})"
            raise CatalogError(
                "presupuesto de búsqueda agotado "
                f"({stats['visited_states']} estados visitados, "
                f"límite {budget}); búsqueda incompleta, no se puede "
                f"concluir que las restricciones sean insatisfacibles{detail}")
        pkg = failure.get("package") or "importación"
        group = failure.get("group")
        if group:
            alts = group[0] if group and isinstance(group[0], list) else group
            spec_text = " | ".join(
                f"{a[0]}{a[1] or ''}{a[2] or ''}"
                for a in alts if isinstance(a, list) and len(a) >= 3)
            raise CatalogError(
                f"{pkg}: dependencia no cubierta por catálogo ni Pacman: "
                f"{spec_text}")
        reason = failure.get("reason", "sin candidato")
        label = ("conflicto en importación selectiva"
                 if reason.startswith("conflicto") else
                 "importación selectiva insatisfacible")
        raise CatalogError(
            f"{pkg}: {label}: {reason}; sin combinación válida en el "
            "universo modelado")

    chosen_keys = set(solution)
    resolution: dict[str, list[dict]] = {}
    for key in sorted(chosen_keys):
        _sid, pkg = by_qualified[key]
        groups = pkg.get("depends_groups") or []
        groups_out: list[dict] = []
        for gidx, raw_group in enumerate(groups):
            alts = [tuple(a) for a in raw_group]
            opts = options_for(key, gidx)
            chosen = next((o for o in opts if option_satisfied(o, chosen_keys)),
                          None)
            if chosen is None:
                raise CatalogError(f"{key}: cierre selectivo inconsistente")
            resolved = {
                "kind": chosen["kind"],
                "name": chosen["name"],
            }
            if chosen["kind"] != "system":
                resolved["qualified"] = chosen["qualified"]
            groups_out.append({
                "alternatives": [
                    {"name": n, "op": o, "version": w} for n, o, w in alts],
                "resolved": resolved,
            })
        resolution[key] = groups_out

    # Validación final independiente del cierre elegido.
    consistency_errors: list[str] = []
    for key in sorted(chosen_keys):
        for group in resolution[key]:
            resolved = group["resolved"]
            if resolved["kind"] == "pacman" and resolved["qualified"] not in chosen_keys:
                consistency_errors.append(
                    f"{key}: dependencia {resolved['qualified']} no está en el cierre")
            if resolved["kind"] == "catalog":
                q = resolved["qualified"]
                repo_id, _, name = q.partition("/")
                if repo_id not in catalog_repos or (
                        name not in catalog_names and
                        resolved["name"] not in catalog_provides):
                    consistency_errors.append(
                        f"{key}: referencia a catálogo inexistente {q}")
            if not group["alternatives"]:
                consistency_errors.append(f"{key}: grupo de dependencias vacío")
    for i, a_key in enumerate(sorted(chosen_keys)):
        for b_key in sorted(chosen_keys)[i + 1:]:
            if conflicts_between(a_key, b_key):
                consistency_errors.append(
                    f"conflicto entre {a_key} y {b_key}")
    if consistency_errors:
        raise CatalogError(
            "cierre selectivo inconsistente: " + "; ".join(consistency_errors))

    packages_out: dict[str, dict] = {}
    for key in sorted(chosen_keys):
        sid, pkg = by_qualified[key]
        repo = repos[sid]
        entry = dict(pkg)
        entry.update({
            "qualified": key,
            "repo": sid,
            "format": "pacman",
            "abi": repo["abi"],
            "snapshot": repo["snapshot"],
            "dependency_resolution": resolution[key],
        })
        packages_out[key] = entry
    snapshots = {sid: {
        "snapshot": repos[sid]["snapshot"],
        "verified": repos[sid]["verified"],
        "index_sha256": repos[sid]["meta"].get("index_sha256", ""),
        "index_packages": repos[sid]["index_packages"],
    } for sid in sorted(repos)}
    doc = {
        "schema": 1,
        "kind": "selective-pacman-import",
        "arch": arch,
        "resolution_status": "solution",
        "search": {
            "method": "bounded-backtracking",
            "visited_states": stats["visited_states"],
            "budget": budget,
            "exhausted": stats["exhausted"],
        },
        "sources": snapshots,
        "reused_from_catalog": {
            "repos": catalog_repos,
            "names": len(catalog_names),
            "provides": len(catalog_provides),
        },
        "seeds": seeds,
        "packages": packages_out,
        "counts": {
            "index_packages": sum(r["index_packages"] for r in repos.values()),
            "selected_packages": len(packages_out),
            "reused_catalog_refs": sum(
                1 for groups in resolution.values()
                for g in groups if g["resolved"]["kind"] == "catalog"),
            "reused_system_refs": sum(
                1 for groups in resolution.values()
                for g in groups if g["resolved"]["kind"] == "system"),
        },
    }
    out_file = Path(out_file)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_file.with_name(out_file.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, out_file)
    return {
        "out": str(out_file),
        "arch": arch,
        "seeds": seeds,
        "selected_packages": sorted(packages_out),
        "counts": doc["counts"],
        "sources": snapshots,
        "resolution_status": "solution",
        "search": doc["search"],
    }

def cmd_convert(args: argparse.Namespace) -> int:
    summary = build_catalog(
        Path(args.config), Path(args.sources_dir), args.arch,
        args.source or [], Path(args.out_dir),
        include_disabled=args.include_disabled,
        allow_unverified=args.allow_unverified,
        recipe_version=int(getattr(args, "recipe_version", 1)),
        recipe_v3_packages=[
            n for n in (getattr(args, "recipe_v3_packages", "") or "")
            .replace(",", " ").split() if n],
        toolchain_manifest=getattr(args, "toolchain_manifest", None))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def cmd_pacman_import(args: argparse.Namespace) -> int:
    summary = selective_pacman_import(
        Path(args.config), Path(args.sources_dir), args.arch,
        args.source or [], Path(args.out),
        catalog_dirs=args.from_catalog or [],
        include=args.include or [],
        select_missing=args.select_missing,
        include_disabled=args.include_disabled,
        allow_unverified=args.allow_unverified,
        allow_overlap=args.allow_overlap,
        max_search_states=getattr(args, "max_search_states", None))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    config = rs.load_config(config_path, check_keys=True)
    selected = source_selection(config, args.source or None,
                                args.include_disabled)
    details = {}
    for sid in selected:
        repo = load_repo_source(config, sid, args.arch, Path(args.sources_dir),
                                config_path,
                                allow_unverified=args.allow_unverified)
        details[sid] = {
            "format": repo["format"],
            "abi": repo["abi"],
            "priority": repo["priority"],
            "snapshot": repo["snapshot"],
            "index_sha256": repo["meta"]["index_sha256"],
            "packages": repo["index_packages"],
            "verified": repo["verified"],
        }
    print(json.dumps({"arch": args.arch, "sources": details},
                     indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("convert", "validate"):
        p = sub.add_parser(name)
        p.add_argument("--sources-dir", required=True)
        p.add_argument("--arch", required=True, choices=rs.SUPPORTED_ARCHES)
        p.add_argument("--source", action="append", default=[],
                       help="id o alias de fuente (repetible o separado por comas)")
        p.add_argument("--include-disabled", action="store_true",
                       help="permite fuentes sync=false")
        p.add_argument("--allow-unverified", action="store_true",
                       help="solo pruebas: acepta índices sin firma verificada")
        if name == "convert":
            p.add_argument("--out-dir", required=True)
            p.add_argument("--recipe-version", type=int, choices=(1, 2, 3, 4),
                           default=1,
                           help="receta opt-in para artefactos nuevos (default v1 histórico)")
            p.add_argument("--toolchain-manifest", type=Path, default=None,
                           help="manifiesto del toolchain inmutable (obligatorio con --recipe-version 4)")
            p.add_argument("--recipe-v3-packages", default="",
                           help="nombres separados por espacios/coma con receta v3 selectiva (recipe-version=1)")
            p.set_defaults(func=cmd_convert)
        else:
            p.set_defaults(func=cmd_validate)
    p = sub.add_parser(
        "pacman-import",
        help="importa solo paquetes Pacman seleccionados (sin copiar el repo)")
    p.add_argument("--sources-dir", required=True)
    p.add_argument("--arch", required=True, choices=rs.SUPPORTED_ARCHES)
    p.add_argument("--source", action="append", default=[],
                   help="fuente Pacman (repetible o separada por comas)")
    p.add_argument("--from-catalog", action="append", default=[],
                   help="catálogo convertido cuyos paquetes se reutilizan")
    p.add_argument("--include", action="append", default=[],
                   help="paquete Pacman (nombre o repo/nombre), repetible")
    p.add_argument("--select-missing", action="store_true",
                   help="semillas: nombres Pacman ausentes en --from-catalog")
    p.add_argument("--allow-overlap", action="store_true",
                   help="permite incluir un nombre ya presente (solo con "
                        "compatibilidad demostrada)")
    p.add_argument("--include-disabled", action="store_true",
                   help="permite fuentes sync=false")
    p.add_argument("--allow-unverified", action="store_true",
                   help="solo pruebas: acepta índices sin firma verificada")
    p.add_argument("--max-search-states", type=int, default=20000,
                   help="presupuesto determinista de estados de búsqueda "
                        "acotada (default 20000)")
    p.add_argument("--out", required=True, help="ruta del import.json")
    p.set_defaults(func=cmd_pacman_import)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (CatalogError, rs.SourceError) as exc:
        print(f"multirepo-catalog: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
