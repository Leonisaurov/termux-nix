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
    Para Pacman los operadores son los de alpm/pacman.
    """
    if not op or not wanted:
        return True
    if version is None:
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
    groups = []
    for raw in raw_items or []:
        line = str(raw).strip()
        if not line:
            continue
        alts: list[tuple[str, str | None, str | None]] = []
        for token in line.split():
            for alt in token.split("|"):
                if not alt.strip():
                    continue
                name, op, ver = pac.split_dep(alt)
                if name:
                    alts.append((name, op, ver))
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
            "depends_groups": _pacman_dep_groups(rec.get("depends") or []),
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
    """Resolver determinista multirrepo con espacios de nombres cualificados."""

    def __init__(self, config: dict, repos: dict[str, dict]):
        self.config = config
        self.repos = repos
        self.system_virtual = set(config.get("system_virtual_dependencies", []))

    @staticmethod
    def q(repo: str, name: str) -> str:
        return f"{repo}/{name}"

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

    def try_dep(self, owner: dict, dep_name: str, op: str | None,
                wanted: str | None) -> dict:
        """Prueba una dependencia concreta sin mutar el informe.

        Devuelve ``candidate`` (cualificado si existe), ``satisfied``,
        ``existed``, ``violations`` (solo si ningún candidato satisface) y
        ``denied`` (nombre presente solo en repos excluidos por política).
        Un candidato violado se devuelve para conservar la arista (M10.1).
        """
        eligible = self._allowed_repos(owner, dep_name)
        real: list[tuple[dict, dict]] = []
        for repo in eligible:
            pkg = repo["packages"].get(dep_name)
            if pkg is not None:
                real.append((repo, pkg))
        # Prefer literal package names, but do not let an old literal package
        # mask a versioned virtual provider that satisfies the constraint.
        candidates: list[tuple[dict, dict, str | None]] = [
            (repo, pkg, pkg["version"]) for repo, pkg in real
        ]
        # None is meaningful for an unversioned Provides. Do not substitute
        # the provider package's own version for its declared virtual version.
        seen_candidates = {(repo["id"], pkg["name"], pkg["version"])
                           for repo, pkg in real}
        for repo in eligible:
            for provider_name, pver in repo["providers"].get(dep_name, []):
                pkg = repo["packages"].get(provider_name)
                if pkg is None:
                    continue
                key = (repo["id"], pkg["name"], pver)
                if key not in seen_candidates:
                    candidates.append((repo, pkg, pver))
                    seen_candidates.add(key)
        if not candidates:
            denied = None
            present = self._disallowed_presence(owner, dep_name)
            if present:
                denied = {
                    "dependency": dep_name,
                    "present_in": present,
                    "policy": owner["config"].get("cross_abi_policy", "deny"),
                    "allowlist": owner["config"].get("cross_abi_allowlist", []),
                }
            return {"candidate": None, "satisfied": False, "existed": False,
                    "violations": [], "denied": denied}
        first_violating = None
        violations = []
        for repo, pkg, pver in candidates:
            version = pver
            if version_satisfies(owner["format"], repo["format"], version,
                                 op, wanted):
                return {"candidate": self.q(repo["id"], pkg["name"]),
                        "satisfied": True, "existed": True,
                        "violations": [], "denied": None}
            if first_violating is None:
                first_violating = self.q(repo["id"], pkg["name"])
            violations.append({
                "dependency": dep_name,
                "op": op,
                "wanted": wanted,
                "candidate": pkg["name"],
                "candidate_repo": repo["id"],
                "candidate_qualified": self.q(repo["id"], pkg["name"]),
                "found": (version if version is not None
                          else "sin versión declarada en Provides"),
            })
        return {"candidate": first_violating, "satisfied": False,
                "existed": True, "violations": violations, "denied": None}

    def candidate_version_for_conflicts(self, owner: dict, target: str):
        eligible = self._allowed_repos(owner, target)
        real = []
        for repo in eligible:
            pkg = repo["packages"].get(target)
            if pkg is not None:
                real.append((repo, pkg, pkg["version"]))
        out = []
        seen = set()
        for repo, pkg, version in real:
            out.append((repo, pkg, version))
            seen.add((repo["id"], pkg["name"], version))
        for repo in eligible:
            for provider_name, pver in repo["providers"].get(target, []):
                pkg = repo["packages"].get(provider_name)
                key = (repo["id"], pkg["name"], pver) if pkg else None
                if pkg is not None and key not in seen:
                    out.append((repo, pkg, pver))
                    seen.add(key)
        return out

    def resolve_repo(self, repo: dict) -> tuple[dict, dict]:
        sid = repo["id"]
        manifest: dict[str, dict] = {}
        version_violations: list[dict] = []
        closure_conflicts: list[dict] = []
        unresolved_groups: list[dict] = []
        broken_reasons: dict[str, set[str]] = {}
        missing_alternatives: set[str] = set()
        cross_abi_denied: list[dict] = []
        cross_edges: dict[str, int] = {}
        declared_virtual: set[str] = set()
        qualified_dep_graph: dict[str, list[str]] = {}
        dep_declarations: list[tuple[str, list]] = []

        for name in repo["order"]:
            pkg = repo["packages"][name]
            dep_names: list[str] = []
            dep_qualified: list[str] = []
            for group in pkg["depends_groups"]:
                saw_candidate = False
                first_violating = None
                resolved = None
                group_violations: list[dict] = []
                group_denied: list[dict] = []
                for dep, op, ver in group:
                    attempt = self.try_dep(repo, dep, op, ver)
                    if attempt["existed"]:
                        saw_candidate = True
                    if attempt["denied"] is not None:
                        denied = {"package": self.q(sid, name),
                                  "package_name": name,
                                  "package_qualified": self.q(sid, name),
                                  "declared_by": self.q(sid, name),
                                  **attempt["denied"]}
                        group_denied.append(denied)
                        cross_abi_denied.append(denied)
                    if attempt["satisfied"]:
                        resolved = attempt["candidate"]
                        group_violations = []
                        break
                    if attempt["candidate"] is not None and first_violating is None:
                        first_violating = attempt["candidate"]
                    group_violations.extend(attempt["violations"])
                if resolved is None and first_violating is not None:
                    resolved = first_violating
                    broken_reasons.setdefault(name, set()).add(
                        "restricción de versión no satisfecha")
                if resolved is None and not saw_candidate:
                    names = [dep for dep, _o, _v in group]
                    unresolved_groups.append({
                        "package": name,
                        "package_qualified": self.q(sid, name),
                        "group": [{"name": d, "op": o, "version": v}
                                  for d, o, v in group],
                        "reason": ("virtual de sistema"
                                   if all(d in self.system_virtual for d in names)
                                   else "sin candidato en repos permitidos"),
                    })
                    for dep in names:
                        missing_alternatives.add(dep)
                        declared_virtual.add(dep)
                    non_system = [d for d in names
                                  if d not in self.system_virtual]
                    if non_system:
                        if group_denied:
                            broken_reasons.setdefault(name, set()).add(
                                "dependencia no permitida por política de fuentes")
                        else:
                            broken_reasons.setdefault(name, set()).add(
                                "dependencia ausente en repos permitidos")
                for item in group_violations:
                    item["package"] = name
                    item["package_qualified"] = self.q(sid, name)
                    version_violations.append(item)
                if resolved and resolved != self.q(sid, name):
                    target_repo, _, target_name = resolved.partition("/")
                    if resolved not in dep_qualified:
                        dep_names.append(target_name)
                        dep_qualified.append(resolved)
                    if target_repo != sid:
                        cross_edges[target_repo] = cross_edges.get(target_repo, 0) + 1
            dep_declarations.append((name, dep_names, dep_qualified))
            qualified_dep_graph[self.q(sid, name)] = list(dep_qualified)
            # conflictos del cierre (mismo criterio que el conversor legado)
            for kind in ("conflicts", "breaks"):
                for spec_ in pkg.get(kind, []):
                    for cand_repo, cand_pkg, cand_ver in \
                            self.candidate_version_for_conflicts(repo, spec_["name"]):
                        if cand_repo["id"] == sid and cand_pkg["name"] == name:
                            continue
                        if version_satisfies(repo["format"], cand_repo["format"],
                                             cand_ver, spec_.get("op"),
                                             spec_.get("version")):
                            closure_conflicts.append({
                                "package": name,
                                "package_qualified": self.q(sid, name),
                                "kind": kind,
                                "other": cand_pkg["name"],
                                "other_qualified": self.q(cand_repo["id"], cand_pkg["name"]),
                                "op": spec_.get("op"),
                                "version": spec_.get("version"),
                                "found": cand_ver,
                            })

        for name, dep_names, dep_qualified in dep_declarations:
            pkg = repo["packages"][name]
            identity = package_identity(
                sid, name, repo["arch"], pkg["package_arch"], pkg["version"],
                repo["snapshot"], pkg["sha256"], repo["abi"])
            reasons = sorted(broken_reasons.get(name, set()))
            entry = {
                # Campos compatibles con el manifiesto histórico (gen-flake).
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
                # Campos M21 (identidad compuesta y dependencias cualificadas).
                "name": name,
                "repo": sid,
                "abi": repo["abi"],
                "catalog_arch": repo["arch"],
                "format": repo["format"],
                "qualified": self.q(sid, name),
                "filename": pkg["filename"],
                "depends_qualified": dep_qualified,
                "identity": identity,
                "id": identity_id(identity),
                "broken_reasons": reasons,
            }
            if repo["format"] == "pacman":
                entry["license"] = pkg.get("license", [])
                entry["extra"] = {
                    "packager": pkg.get("packager", ""),
                    "builddate": pkg.get("builddate", ""),
                    "pgpsig": pkg.get("pgpsig", ""),
                }
            manifest[name] = entry

        # Grafo cualificado para ciclos (se calcula en el agregado).
        repo["dep_graph"] = qualified_dep_graph
        repo["cross_edges"] = cross_edges
        # Los virtuales/faltantes se reportan con la convención histórica.
        virtual = sorted(d for d in declared_virtual
                         if d in self.system_virtual or d in missing_alternatives)
        report = {
            "schema": SCHEMA,
            "arch": repo["arch"],
            "repo": sid,
            "seeds": [],
            "semantics_rev": f"m21-multirepo-1:{repo['format']}",
            "selected": len(manifest),
            "unresolved": sorted(
                f"{e['name']} (arch {e['arch']})" for e in repo["excluded"]),
            "excluded_arch": repo["excluded"],
            "dropped_duplicates": repo["dropped"],
            "virtual": virtual,
            "system_virtual": sorted(d for d in declared_virtual
                                     if d in self.system_virtual),
            "missing_alternatives": sorted(
                d for d in missing_alternatives if d not in self.system_virtual),
            "version_violations": version_violations,
            "closure_conflicts": closure_conflicts,
            "cross_abi_denied": self._dedup_denied(cross_abi_denied),
            "unresolved_groups": unresolved_groups,
            "cycles": [],
            "broken_packages": sorted(
                name for name, e in manifest.items() if e["broken"]),
            "cross_repo_depends": dict(sorted(cross_edges.items())),
            "packages": {name: e["version"] for name, e in sorted(manifest.items())},
        }
        return manifest, report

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

    def resolve_all(self) -> dict:
        manifests = {}
        reports = {}
        graph: dict[str, list[str]] = {}
        for sid in sorted(self.repos):
            repo = self.repos[sid]
            manifest, report = self.resolve_repo(repo)
            manifests[sid] = manifest
            reports[sid] = report
            graph.update(repo.get("dep_graph", {}))
        cycles = apt.find_cycles(graph)
        # reportar solo ciclos con nodos de cada repo + agregado
        for sid, report in reports.items():
            prefix = sid + "/"
            report["cycles"] = [
                cyc for cyc in cycles
                if any(node.startswith(prefix) for node in cyc)
            ]
        return {"manifests": manifests, "reports": reports,
                "cycles": cycles, "graph": graph}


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
                  recipe_v3_packages=None) -> dict:
    if int(recipe_version) not in (1, 2, 3):
        raise CatalogError(f"recipe_version no soportada: {recipe_version!r}")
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


def _catalog_match(entries: list[dict], op: str | None,
                   wanted: str | None) -> dict | None:
    for entry in entries:
        if not op or not wanted:
            return entry
        version = entry.get("version")
        if not version:
            continue
        if version_satisfies("pacman", entry.get("fmt", "pacman"),
                             version, op, wanted):
            return entry
    return None


def selective_pacman_import(config_path: Path, sources_dir: Path, arch: str,
                            sources: list[str], out_file: Path,
                            catalog_dirs: list[str] | None = None,
                            include: list[str] | None = None,
                            select_missing: bool = False,
                            include_disabled: bool = False,
                            allow_unverified: bool = False,
                            allow_overlap: bool = False) -> dict:
    """Importa selectivamente metadatos Pacman sin copiar el repo completo.

    Las fuentes Pacman se verifican como en ``convert`` (meta firmado y
    SHA256 del ``.db``). Los paquetes semilla son ``--include`` explícitos o,
    con ``--select-missing``, los nombres ausentes del catálogo indicado en
    ``--from-catalog``. El cierre sigue las dependencias dentro de las fuentes
    Pacman permitidas por ``allowed_dependencies``; si el catálogo Debian ya
    satisface nombre+versión, se reutiliza ese paquete y no se duplica.
    Falla cerrado ante dependencia no cubierta, nombre ambiguo o solapamiento
    no autorizado. Salida: un único ``import.json`` con los paquetes elegidos.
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
    catalog_names, catalog_provides, catalog_repos = \
        _load_catalog_presence(list(catalog_dirs or []))
    system_virtual = set(config.get("system_virtual_dependencies", []))
    repos: dict[str, dict] = {}
    for sid in selected_sources:
        repo = load_repo_source(config, sid, arch, Path(sources_dir),
                                config_path, allow_unverified=allow_unverified)
        repos[sid] = repo
    by_qualified: dict[str, tuple[str, dict]] = {}
    by_name: dict[str, list[str]] = {}
    provider_index: dict[str, dict[str, list[tuple[str, str | None]]]] = {}
    for sid in sorted(repos):
        repo = repos[sid]
        for name, pkg in repo["packages"].items():
            key = f"{sid}/{name}"
            by_qualified[key] = (sid, pkg)
            by_name.setdefault(name, []).append(key)
            for spec in pkg.get("provides") or []:
                provider_index.setdefault(sid, {}).setdefault(
                    spec["name"], []).append((key, spec.get("version")))

    def allowed_repo_ids(sid: str) -> list[str]:
        allowed = list(config["sources"][sid].get("allowed_dependencies") or [])
        if sid not in allowed:
            allowed.append(sid)
        present = [x for x in allowed if x in repos]
        present.sort(key=lambda x: (-repos[x]["priority"], x))
        return present

    def pacman_match(sid: str, dep_name: str, op: str | None,
                     wanted: str | None) -> tuple[str, dict] | None:
        for rid in allowed_repo_ids(sid):
            repo = repos[rid]
            pkg = repo["packages"].get(dep_name)
            if pkg is not None:
                if version_satisfies("pacman", "pacman", pkg["version"],
                                     op, wanted):
                    return f"{rid}/{dep_name}", pkg
                continue
            for key, pver in provider_index.get(rid, {}).get(dep_name, []):
                provider = by_qualified[key][1]
                version = pver or provider["version"]
                if not op or not wanted or version_satisfies(
                        "pacman", "pacman", version, op, wanted):
                    return key, provider
        return None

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
    chosen: dict[str, dict] = {}
    queue: list[str] = list(seeds)
    resolution: dict[str, list[dict]] = {}
    while queue:
        key = queue.pop(0)
        if key in chosen:
            continue
        sid, pkg = by_qualified[key]
        groups_out: list[dict] = []
        groups = pkg.get("depends_groups") or []
        for alts in groups:
            alts = [tuple(a) for a in alts]
            resolved = None
            for dep_name, op, wanted in alts:
                catalog_hit = None
                if dep_name in catalog_names:
                    catalog_hit = _catalog_match(catalog_names[dep_name], op, wanted)
                    if catalog_hit is None:
                        # Un nombre exacto no satisfecho puede venir de Provides.
                        pass
                if catalog_hit is None and dep_name in catalog_provides:
                    catalog_hit = _catalog_match(catalog_provides[dep_name], op, wanted)
                if catalog_hit is not None:
                    resolved = {
                        "kind": "catalog",
                        "qualified": catalog_hit["qualified"],
                        "name": dep_name,
                    }
                    break
                if dep_name in system_virtual:
                    resolved = {"kind": "system", "name": dep_name}
                    break
                hit = pacman_match(sid, dep_name, op, wanted)
                if hit is not None:
                    target_key, _ = hit
                    resolved = {
                        "kind": "pacman",
                        "qualified": target_key,
                        "name": dep_name,
                    }
                    if target_key not in chosen:
                        queue.append(target_key)
                    break
            if resolved is None:
                spec_text = " | ".join(
                    f"{n}{op or ''}{w or ''}" for n, op, w in alts)
                raise CatalogError(
                    f"{key}: dependencia no cubierta por catálogo ni Pacman: "
                    f"{spec_text}")
            groups_out.append({
                "alternatives": [
                    {"name": n, "op": o, "version": w} for n, o, w in alts],
                "resolved": resolved,
            })
        chosen[key] = {"groups": groups_out}
        resolution[key] = groups_out
    if not chosen:
        raise CatalogError("importación selectiva vacía: nada que importar")
    packages_out: dict[str, dict] = {}
    for key in sorted(chosen):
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
            .replace(",", " ").split() if n])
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
        allow_overlap=args.allow_overlap)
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
            p.add_argument("--recipe-version", type=int, choices=(1, 2, 3),
                           default=1,
                           help="receta opt-in para artefactos nuevos (default v1 histórico)")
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
