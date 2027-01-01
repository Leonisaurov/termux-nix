#!/usr/bin/env python3
"""Planifica y verifica la migración generacional de un perfil Nix.

Convierte elementos planos `termux-<aptName>` (perfil legacy de bootstrap) y
elementos canónicos de generaciones anteriores (`termux#<attr>` con otro
outPath) a las identidades del catálogo objetivo (`recipeVersion` por paquete,
v1/v2/v3/v4). Conserva los elementos propios como un único payload, preserva
paquetes no seleccionados/ajenos, prioridades y elementos inactivos, y
deduplica duplicados propios.

La política de selección puede ser todo el universo Termux del catálogo o una
lista explícita de paquetes (`--package`). Un plan fija la identidad del perfil
origen y del catálogo objetivo (hashes, catalogId, generaciones y toolchain)
para detectar planes obsoletos o mutaciones competidoras antes de aplicar.

Subcomandos:
  plan           analiza manifest.json + flake/catálogo y escribe el plan
  verify-source  comprueba que perfil origen y catálogo no cambiaron
  verify         comprueba que el manifiesto resultante cumple el plan
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

OWN_PKGS = ("nix", "libblake3", "termux-nix")
OWN_ELEMENT_NAMES = {
    "nix": "nix",
    "libblake3": "libblake3-termux",
    "termux-nix": "termux-nix",
}
OWN_BY_ELEMENT = {v: k for k, v in OWN_ELEMENT_NAMES.items()}


def die(msg: str) -> None:
    raise SystemExit(f"migrate-profile: {msg}")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json_checked(path, what: str):
    """Lee un JSON de metadatos rechazando duplicados/constantes no JSON."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        die(f"no se pudo leer {what} ({p}): {exc}")
    except UnicodeDecodeError as exc:
        die(f"{what} no es UTF-8 válido ({p}): {exc}")

    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ValueError(f"clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise ValueError(f"constante JSON no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except (json.JSONDecodeError, ValueError) as exc:
        die(f"{what}: JSON inválido ({p}): {exc}")


def read_meta(path: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    meta_path = os.path.join(path, "nix-support", "termux-meta")
    try:
        with open(meta_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "=" in line:
                    key, value = line.rstrip("\n").split("=", 1)
                    meta.setdefault(key, value)
    except OSError:
        pass
    return meta


def load_catalog_tsv(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    if not path.is_file():
        die(f"falta catálogo: {path}")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        die(f"no se pudo leer catálogo ({path}): {exc}")
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0]:
            rows[parts[0]] = {"version": parts[1], "out_path": parts[2]}
    return rows


def load_flake(flake_dir: Path) -> tuple[dict[str, dict], dict[str, dict], str, dict]:
    pkg_tsv = {}
    tsv = flake_dir / "packages.tsv"
    if not tsv.is_file():
        die(f"falta packages.tsv del flake: {tsv}")
    try:
        tsv_text = tsv.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        die(f"no se pudo leer packages.tsv del flake ({tsv}): {exc}")
    for line in tsv_text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0] and parts[1] and parts[2]:
            pkg_tsv[parts[0]] = {"attr": parts[1], "out_path": parts[2]}
    cj = flake_dir / "catalog.json"
    if not cj.is_file():
        die(f"falta catalog.json del flake: {cj}")
    data = load_json_checked(cj, "catalog.json")
    if not isinstance(data, dict):
        die("catalog.json debe ser un objeto JSON")
    packages = data.get("packages")
    if not isinstance(packages, dict) or not packages:
        die("catalog.json sin packages")
    system = str(data.get("system", "") or "")
    if not system.endswith("-android"):
        die(f"catalog.json con system inesperado: {system!r}")
    return pkg_tsv, packages, system, data


def provider_bins(store_path: str) -> set[str]:
    out: set[str] = set()
    bdir = os.path.join(store_path, "bin")
    if not os.path.isdir(bdir):
        return out
    try:
        for name in os.listdir(bdir):
            out.add(name)
    except OSError:
        pass
    return out


def element_label(name: str) -> str:
    return f"element:{name}"


class ProfilePlan:
    def __init__(self, manifest_path: Path, flake_dir: Path,
                 catalog_tsv: Path, store_dir: Path, system_arg: str | None,
                 target_recipe_version: int | None = None,
                 selected_packages: list[str] | None = None,
                 profile_target: str = ""):
        self.manifest_path = manifest_path
        self.flake_dir = flake_dir
        self.catalog_tsv = catalog_tsv
        self.store_dir = store_dir
        self.requested_recipe_version = target_recipe_version
        self.selected_packages = list(selected_packages or [])
        self.profile_target = profile_target
        self.manifest = load_json_checked(manifest_path, "manifest.json")
        if not isinstance(self.manifest, dict):
            die("manifest.json debe ser un objeto JSON")
        if self.manifest.get("version") != 3 \
                or not isinstance(self.manifest.get("elements"), dict):
            die("se requiere manifest.json v3 (perfil nix profile)")
        self.elements: dict[str, dict] = self.manifest["elements"]
        self.pkg_tsv, self.packages, self.system, self.catalog_data = \
            load_flake(flake_dir)
        if system_arg and system_arg != self.system:
            die(f"system {system_arg!r} no coincide con catalog.json {self.system!r}")
        self.catalog = load_catalog_tsv(catalog_tsv)
        self.errors: list[str] = []
        self._validate_mixed_generations()
        self.actions = {
            "remove_elements": [],
            "remove_reasons": {},
            "add_installables": [],
            "add_flake": [],
            "own_keep": {},
            "own_remove": [],
            "already_canonical": [],
            "unchanged": [],
            "unmapped_legacy": [],
            "removed_duplicates": [],
        }
        self.expected = {
            "flake": {},
            "preserved": {},
            "own": {},
            "flat_removed": [],
        }
        self.counts = {}

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def _validate_mixed_generations(self) -> None:
        """Valida metadata de generación y cierre lógico del catálogo mixto."""
        contract = self.catalog_data.get("recipeV4Contract") or {}
        counts = {"1": 0, "2": 0, "3": 0, "4": 0}
        v4_packages: list[str] = []
        apt_to_attr: dict[str, str] = {}
        for attr, pkg in sorted(self.packages.items()):
            if not isinstance(pkg, dict):
                self.error(f"catalog.json entrada inválida: {attr}")
                continue
            apt = str(pkg.get("aptName", "") or "")
            if apt:
                if apt in apt_to_attr:
                    self.error(f"catalog.json aptName duplicado: {apt}")
                apt_to_attr[apt] = attr
            rv = pkg.get("recipeVersion", 1)
            if type(rv) is not int or rv not in (1, 2, 3, 4):
                self.error(
                    f"catalog.json recipeVersion no soportado en {attr}: {rv!r}")
                continue
            counts[str(rv)] += 1
            if rv == 4:
                v4_packages.append(attr)
                for key in ("toolchainId", "toolchainDigest"):
                    if not isinstance(pkg.get(key), str) or not pkg[key]:
                        self.error(
                            f"paquete Recipe v4 {attr} sin {key} obligatorio")
                if contract:
                    if pkg.get("toolchainId") != contract.get("toolchainId") \
                            or pkg.get("toolchainDigest") \
                            != contract.get("toolchainDigest"):
                        self.error(
                            f"toolchain de {attr} no coincide con "
                            "recipeV4Contract del catálogo")
            else:
                for key in ("toolchainId", "toolchainDigest"):
                    if key in pkg:
                        self.error(
                            f"paquete Recipe v{rv} {attr} declara {key} de v4")
        for attr, pkg in sorted(self.packages.items()):
            if not isinstance(pkg, dict):
                continue
            for dep in pkg.get("deps") or []:
                dep = str(dep)
                if dep == attr:
                    continue
                if dep not in self.packages:
                    self.error(
                        f"dependencia lógica {dep!r} de {attr} ausente del "
                        "catálogo mixto")
        self.generation_summary = {
            "counts": counts,
            "recipeV4Required": bool(v4_packages),
            "toolchainId": contract.get("toolchainId", ""),
            "toolchainDigest": contract.get("toolchainDigest", ""),
            "catalogId": (self.catalog_data.get("provenance") or {}).get(
                "catalogId", ""),
            "v4Packages": len(v4_packages),
        }

    def add_remove(self, name: str, reason: str) -> None:
        if name not in self.actions["remove_elements"]:
            self.actions["remove_elements"].append(name)
        self.actions["remove_reasons"].setdefault(name, reason)

    def canonical_flake(self, el: dict) -> tuple[str, str] | None:
        if not isinstance(el, dict):
            return None
        attr_path = str(el.get("attrPath", "") or "")
        orig = str(el.get("originalUrl", "") or "")
        if not attr_path:
            return None
        if orig not in ("flake:termux", "termux"):
            return None
        prefix = f"packages.{self.system}."
        if not attr_path.startswith(prefix):
            return None
        return attr_path[len(prefix):], attr_path

    def check_flake_identity(self, apt: str, attr: str, out_path: str) -> None:
        row = self.pkg_tsv.get(apt)
        if row is None:
            self.error(f"paquete {apt} ausente de flake packages.tsv")
            return
        if row["attr"] != attr:
            self.error(f"attr de {apt} incoherente: {row['attr']} != {attr}")
        if row["out_path"] != out_path:
            self.error(f"outPath de {apt} en packages.tsv difiere del catálogo firmado")
        pkg = self.packages.get(attr)
        if not isinstance(pkg, dict):
            self.error(f"attr {attr} ausente de catalog.json")
        else:
            if pkg.get("aptName") != apt:
                self.error(f"aptName de {attr} en catalog.json difiere: {pkg.get('aptName')!r}")
            if pkg.get("outPath") != out_path:
                self.error(f"outPath de {attr} en catalog.json difiere: {pkg.get('outPath')!r}")
        cat = self.catalog.get(apt)
        if cat is None:
            self.error(f"paquete {apt} ausente de catalog.tsv")
        elif cat["out_path"] != out_path:
            self.error(f"outPath de {apt} en catalog.tsv difiere: {cat['out_path']}")

    def source_pin(self) -> dict:
        g = getattr(self, "generation_summary", {})
        return {
            "profile_target": self.profile_target,
            "manifest_sha256": sha256_file(str(self.manifest_path)),
            "catalog_tsv_sha256": sha256_file(str(self.catalog_tsv)),
            "catalog_json_sha256": sha256_file(
                str(self.flake_dir / "catalog.json")),
            "packages_tsv_sha256": sha256_file(
                str(self.flake_dir / "packages.tsv")),
            "catalogId": g.get("catalogId", ""),
            "recipeGenerations": g.get("counts", {}),
            "toolchainId": g.get("toolchainId", ""),
            "toolchainDigest": g.get("toolchainDigest", ""),
        }

    def verify_source(self, plan: dict,
                       include_profile: bool = True) -> dict:
        """Comprueba que el perfil origen y el catálogo objetivo no cambiaron."""
        errors = []
        src = plan.get("source")
        if not isinstance(src, dict):
            return {"ok": False,
                    "errors": ["plan sin bloque source verificable"]}
        current = self.source_pin()
        keys = ["catalog_tsv_sha256", "catalog_json_sha256",
                "packages_tsv_sha256", "catalogId", "recipeGenerations",
                "toolchainId", "toolchainDigest"]
        if include_profile:
            keys = ["profile_target", "manifest_sha256"] + keys
        for key in keys:
            if src.get(key) != current.get(key):
                errors.append(
                    f"plan obsoleto: {key} cambió "
                    f"({src.get(key)!r} != {current.get(key)!r})")
        return {"ok": not errors, "errors": errors,
                "current": current}

    def _catalog_recipe_version(self, pkg: dict) -> int:
        rv = pkg.get("recipeVersion", 1)
        if type(rv) is not int or rv not in (1, 2, 3, 4):
            self.error(f"recipeVersion no soportado en catálogo: {rv!r}")
            return 1
        return rv

    def _selector_matches(self, selector: str) -> list[str]:
        matches = []
        for attr, pkg in self.packages.items():
            if not isinstance(pkg, dict):
                continue
            apt = str(pkg.get("aptName", "") or "")
            if selector == attr or (apt and selector == apt):
                matches.append(attr)
        return sorted(set(matches))

    def build(self) -> dict:
        elements = self.elements
        own_groups: dict[str, list[tuple[str, str, str]]] = {}
        legacy_groups: dict[str, dict] = {}
        existing_canonical: dict[str, tuple[str, dict]] = {}
        inactive_elements: list[str] = []

        for name, el in elements.items():
            if not isinstance(el, dict):
                self.error(f"elemento inválido: {name}")
                continue
            raw_paths = el.get("storePaths")
            if raw_paths is None:
                raw_paths = []
            if not isinstance(raw_paths, list) \
                    or any(not isinstance(p, str) for p in raw_paths):
                self.error(f"elemento inválido: {name}: storePaths debe ser lista de textos")
                continue
            paths = list(raw_paths)
            if not el.get("active", True):
                inactive_elements.append(name)
                self.actions["unchanged"].append(name)
                continue
            canon = self.canonical_flake(el)
            if canon is not None:
                attr, attr_path = canon
                if attr in existing_canonical:
                    self.error(f"attr canónico duplicado en perfil: {attr}")
                existing_canonical[attr] = (name, el)
                continue
            if el.get("attrPath"):
                # Flake de otra fuente o no canónico: se preserva.
                self.actions["unchanged"].append(name)
                continue

            meta = read_meta(paths[0]) if len(paths) == 1 else {}
            pkg = meta.get("pkg", "")
            own_pkg = pkg if pkg in OWN_PKGS else OWN_BY_ELEMENT.get(name, "")
            if own_pkg:
                if len(paths) != 1:
                    self.error(f"elemento propio {name} con storePaths != 1: {paths}")
                    continue
                own_groups.setdefault(own_pkg, []).append(
                    (name, paths[0], meta.get("version", "")))
                continue
            if name.startswith("termux-"):
                apt = pkg or name[len("termux-"):]
                row = self.pkg_tsv.get(apt)
                if row is not None and len(paths) == 1:
                    attr = row["attr"]
                    existing = legacy_groups.get(attr)
                    if existing is not None:
                        if existing["apt"] != apt:
                            self.error(
                                f"dos elementos legacy mapean a {attr} con "
                                "identidades distintas")
                        existing["legacy_names"].append(name)
                        existing["legacy_store_paths"][name] = paths
                    else:
                        legacy_groups[attr] = {
                            "apt": apt,
                            "attr": attr,
                            "legacy_names": [name],
                            "legacy_store_paths": {name: paths},
                        }
                    continue
                self.actions["unmapped_legacy"].append(name)
                self.actions["unchanged"].append(name)
                continue
            self.actions["unchanged"].append(name)

        # Selección explícita o todo el universo Termux del catálogo.
        selected_attrs: set[str] = set()
        policy = "all-termux-catalog"
        if self.selected_packages:
            policy = "explicit-packages"
            for sel in self.selected_packages:
                matches = self._selector_matches(sel)
                if len(matches) != 1:
                    self.error(
                        f"paquete seleccionado {sel!r} "
                        + ("ausente del catálogo" if not matches
                           else f"ambiguo en el catálogo: {matches}"))
                    continue
                attr = matches[0]
                if attr not in existing_canonical \
                        and attr not in legacy_groups:
                    self.error(
                        f"paquete seleccionado {sel!r} no está instalado "
                        "en el perfil")
                    continue
                selected_attrs.add(attr)
        else:
            for attr in sorted(set(existing_canonical) | set(legacy_groups)):
                pkg = self.packages.get(attr)
                if not isinstance(pkg, dict):
                    continue
                if self.requested_recipe_version is not None \
                        and self._catalog_recipe_version(pkg) \
                        != self.requested_recipe_version:
                    # Política todo-Termux acotada a la generación pedida:
                    # un paquete de otra generación no se migra en silencio.
                    continue
                selected_attrs.add(attr)

        catalog_versions = [
            self._catalog_recipe_version(p)
            for p in self.packages.values() if isinstance(p, dict)]
        effective_target = self.requested_recipe_version \
            if self.requested_recipe_version is not None \
            else (max(catalog_versions) if catalog_versions else 1)
        if effective_target not in (1, 2, 3, 4):
            self.error(
                f"versión de receta objetivo no soportada: {effective_target!r}")

        # Elementos propios: un único payload por paquete; se prefiere el que
        # coincide con catalog.tsv y, en su defecto, el nombre canónico.
        for pkg, cands in own_groups.items():
            cat_path = self.catalog.get(pkg, {}).get("out_path", "")
            preferred_name = OWN_ELEMENT_NAMES[pkg]
            chosen = None
            for cand in cands:
                if cat_path and cand[1] == cat_path:
                    chosen = cand
                    break
            if chosen is None:
                for cand in cands:
                    if cand[0] == preferred_name:
                        chosen = cand
                        break
            if chosen is None:
                chosen = sorted(cands)[0]
            cname, cpath, cver = chosen
            for name, path, _ver in cands:
                if name != cname:
                    self.add_remove(name, f"own-duplicate:{pkg}")
                    self.actions["own_remove"].append(name)
                    self.actions["removed_duplicates"].append(name)
            self.actions["own_keep"][pkg] = {
                "element": cname, "store_path": cpath, "version": cver,
            }
            self.expected["own"][cname] = cpath
            self.expected["preserved"][cname] = {
                "storePaths": [cpath],
                "active": True,
            }

        migrations = []
        canonical_migrated = 0
        # Migración generacional: normaliza legacy plano y reemplaza
        # elementos canónicos cuyo outPath no es el del catálogo objetivo.
        for attr in sorted(selected_attrs):
            target_pkg = self.packages.get(attr)
            if not isinstance(target_pkg, dict):
                continue
            target_rv = self._catalog_recipe_version(target_pkg)
            if self.requested_recipe_version is not None \
                    and target_rv != self.requested_recipe_version:
                self.error(
                    f"{attr}: el catálogo ofrece recipeVersion {target_rv} "
                    f"pero se solicitó {self.requested_recipe_version}")
                continue
            out_path = str(target_pkg.get("outPath", "") or "")
            if not out_path:
                self.error(f"{attr}: catálogo sin outPath")
                continue
            apt = str(target_pkg.get("aptName", "") or attr)
            self.check_flake_identity(apt, attr, out_path)
            attr_path = f"packages.{self.system}.{attr}"
            legacy = legacy_groups.get(attr)
            canonical = existing_canonical.get(attr)
            old_elements = []
            if legacy is not None:
                for old_name in legacy["legacy_names"]:
                    el = elements.get(old_name) or {}
                    old_elements.append({
                        "name": old_name,
                        "kind": "legacy-flat",
                        "storePaths": list(legacy["legacy_store_paths"].get(
                            old_name, [])),
                        "priority": el.get("priority"),
                        "active": el.get("active", True),
                    })
            if canonical is not None:
                ename, eel = canonical
                epaths = [p for p in (eel.get("storePaths") or [])
                           if isinstance(p, str)]
                old_elements.append({
                    "name": ename,
                    "kind": "canonical-flake",
                    "storePaths": epaths,
                    "priority": eel.get("priority"),
                    "active": eel.get("active", True),
                })

            target_identity = {
                "aptName": apt,
                "attr": attr,
                "attrPath": attr_path,
                "installable": f"termux#{attr}",
                "version": self.catalog.get(apt, {}).get(
                    "version", str(target_pkg.get("version", ""))),
                "recipeVersion": target_rv,
                "outPath": out_path,
                "drvPath": str(target_pkg.get("drvPath", "") or ""),
                "publishedDrvPath": str(
                    target_pkg.get("publishedDrvPath", "") or ""),
                "toolchainId": str(target_pkg.get("toolchainId", "") or ""),
                "toolchainDigest": str(
                    target_pkg.get("toolchainDigest", "") or ""),
            }
            record = {
                "attr": attr,
                "aptName": apt,
                "policy": policy,
                "oldElements": old_elements,
                "target": target_identity,
            }

            canonical_current = False
            if canonical is not None:
                ename, eel = canonical
                epaths = [p for p in (eel.get("storePaths") or [])
                           if isinstance(p, str)]
                canonical_current = epaths == [out_path]

            legacy_present = bool(legacy and legacy["legacy_names"])
            if canonical_current:
                if legacy_present:
                    for old_name in legacy["legacy_names"]:
                        self.add_remove(old_name, f"legacy-flat:{attr}")
                        if old_name not in self.expected["flat_removed"]:
                            self.expected["flat_removed"].append(old_name)
                self.actions["already_canonical"].append(canonical[0])
                self.expected["flake"][attr] = {
                    "attr_path": attr_path,
                    "out_path": out_path,
                    "element": canonical[0],
                    "recipe_version": target_rv,
                }
                self.expected["preserved"][canonical[0]] = {
                    "storePaths": [out_path],
                    "attrPath": eel.get("attrPath"),
                    "originalUrl": eel.get("originalUrl"),
                    "active": eel.get("active", True),
                }
                record["action"] = (
                    "keep-canonical-remove-legacy"
                    if legacy_present else "keep")
                migrations.append(record)
                continue

            if canonical is not None:
                ename, eel = canonical
                epaths = [p for p in (eel.get("storePaths") or [])
                           if isinstance(p, str)]
                if not canonical_current:
                    self.add_remove(
                        ename,
                        f"recipe-target-mismatch:{attr}:"
                        f"{','.join(epaths)}->v{target_rv}")
                    canonical_migrated += 1
                    record["action"] = "replace-canonical"
                else:
                    record["action"] = "canonicalize-legacy"
            else:
                record["action"] = "canonicalize-legacy"
            if legacy is not None:
                for old_name in legacy["legacy_names"]:
                    self.add_remove(old_name, f"legacy-flat:{attr}")
                    if old_name not in self.expected["flat_removed"]:
                        self.expected["flat_removed"].append(old_name)
            front = dict(target_identity)
            front["legacy_names"] = list(
                legacy["legacy_names"]) if legacy else []
            self.actions["add_flake"].append(front)
            self.actions["add_installables"].append(front["installable"])
            self.expected["flake"][attr] = {
                "attr_path": attr_path,
                "out_path": out_path,
                "recipe_version": target_rv,
            }
            migrations.append(record)

        # Elementos flake de termux ya existentes y fuera de la selección:
        # se preservan tal cual (p. ej. no seleccionados explícitamente o
        # ajenos al catálogo objetivo).
        for attr, (name, el) in existing_canonical.items():
            if attr in selected_attrs:
                continue
            paths = [p for p in (el.get("storePaths") or [])
                     if isinstance(p, str)]
            self.actions["already_canonical"].append(name)
            self.actions["unchanged"].append(name)
            self.expected["preserved"][name] = {
                "storePaths": paths,
                "attrPath": el.get("attrPath"),
                "originalUrl": el.get("originalUrl"),
                "active": el.get("active", True),
            }
            migrations.append({
                "attr": attr,
                "aptName": str((self.packages.get(attr) or {}).get(
                    "aptName", attr)),
                "policy": policy,
                "oldElements": [{
                    "name": name,
                    "kind": "canonical-flake",
                    "storePaths": paths,
                    "priority": el.get("priority"),
                    "active": el.get("active", True),
                }],
                "target": None,
                "action": "preserved-not-selected"
                if attr in self.packages else "preserved-not-in-catalog",
            })

        # Conservar el resto tal cual (incluidos inactivos y no seleccionados).
        for name, el in elements.items():
            if not isinstance(el, dict):
                continue
            if name in self.actions["remove_elements"]:
                continue
            if name in self.expected["preserved"]:
                continue
            if self.canonical_flake(el) is not None \
                    and self.canonical_flake(el)[0] in selected_attrs:
                continue
            paths = [p for p in (el.get("storePaths") or [])
                     if isinstance(p, str)]
            self.expected["preserved"][name] = {
                "storePaths": paths,
                "attrPath": el.get("attrPath"),
                "originalUrl": el.get("originalUrl"),
                "active": el.get("active", True),
            }
            if name not in self.actions["unchanged"]:
                self.actions["unchanged"].append(name)

        self.check_duplicate_providers()
        self.counts = {
            "input_elements": len(elements),
            "legacy_migrated": sum(
                len(legacy_groups[a]["legacy_names"])
                for a in selected_attrs if a in legacy_groups),
            "flake_targets": len(self.actions["add_flake"]),
            "flake_installables": len(self.actions["add_installables"]),
            "already_canonical": len(self.actions["already_canonical"]),
            "canonical_migrated": canonical_migrated,
            "selected_packages": len(selected_attrs),
            "inactive_preserved": len(inactive_elements),
            "own_keep": len(self.actions["own_keep"]),
            "own_removed": len(self.actions["own_remove"]),
            "remove_elements": len(self.actions["remove_elements"]),
            "preserved": len(self.expected["preserved"]),
            "unmapped_legacy": len(self.actions["unmapped_legacy"]),
        }
        changed = bool(self.actions["remove_elements"]
                       or self.actions["add_installables"])
        return {
            "schema": 1,
            "ok": not self.errors,
            "changed": changed and not self.errors,
            "system": self.system,
            "profile_manifest_sha256": sha256_file(str(self.manifest_path)),
            "source": self.source_pin(),
            "target": {
                "policy": policy,
                "requestedRecipeVersion": self.requested_recipe_version,
                "effectiveRecipeVersion": effective_target,
                "selectedPackages": sorted(selected_attrs),
                "catalogId": self.generation_summary["catalogId"],
                "toolchainId": self.generation_summary["toolchainId"],
                "toolchainDigest": self.generation_summary[
                    "toolchainDigest"],
            },
            "migrations": migrations,
            "recipeGenerations": self.generation_summary["counts"],
            "toolchain": {
                "required": self.generation_summary["recipeV4Required"],
                "recipeVersion": 4 if self.generation_summary["recipeV4Required"] else 1,
                "toolchainId": self.generation_summary["toolchainId"],
                "toolchainDigest": self.generation_summary["toolchainDigest"],
            },
            "catalogId": self.generation_summary["catalogId"],
            "actions": self.actions,
            "expected": self.expected,
            "counts": self.counts,
            "errors": self.errors,
        }

    def check_duplicate_providers(self) -> None:
        # Etiquetas de proveedores tras aplicar el plan.
        providers: dict[str, list[str]] = {}
        removed = set(self.actions["remove_elements"])
        for name, el in self.elements.items():
            if not isinstance(el, dict):
                continue
            if name in removed or name in self.expected["own"]:
                continue
            if not el.get("active", True):
                continue
            for sp in el.get("storePaths") or []:
                if not isinstance(sp, str):
                    continue
                for b in provider_bins(sp):
                    providers.setdefault(b, []).append(element_label(name))
        for name, el in self.elements.items():
            if name in removed:
                continue
            if name in self.expected["own"]:
                sp = self.expected["own"][name]
                for b in provider_bins(sp):
                    providers.setdefault(b, []).append(element_label(name))
        for attr, info in self.expected["flake"].items():
            ename = info.get("element")
            if ename and ename not in removed and ename in self.elements:
                continue
            for b in provider_bins(info["out_path"]):
                providers.setdefault(b, []).append(f"canonical:{attr}")
        for binary, labels in sorted(providers.items()):
            uniq = sorted(set(labels))
            if len(uniq) > 1:
                # Un mismo store path en dos elementos es duplicado exacto:
                # se conserva un único proveedor.
                paths = []
                for label in uniq:
                    if label.startswith("canonical:"):
                        attr = label.split(":", 1)[1]
                        paths.append((label, self.expected["flake"][attr]["out_path"]))
                    else:
                        ename = label.split(":", 1)[1]
                        el = self.elements.get(ename)
                        if el is not None:
                            p = el.get("storePaths") or []
                            paths.append((label, p[0] if len(p) == 1 else ""))
                distinct = {p for _l, p in paths if p}
                if len(distinct) == 1 and len(paths) > 1:
                    # Preferir el elemento existente/canónico y retirar el
                    # duplicado exacto si es un elemento plano retirable.
                    keep = next((lbl for lbl, _p in paths
                                 if lbl.startswith("canonical:")), paths[0][0])
                    for lbl, _p in paths:
                        if lbl == keep:
                            continue
                        ename = lbl.split(":", 1)[1]
                        if ename in self.elements and ename != keep:
                            self.add_remove(ename, f"duplicate-provider:{binary}")
                            self.actions["removed_duplicates"].append(ename)
                    continue
                self.error(f"proveedores de bin/{binary} duplicados: {', '.join(uniq)}")

    def verify(self) -> dict:
        data = load_json_checked(self.manifest_path, "manifest.json")
        if not isinstance(data, dict):
            die("manifest.json resultante debe ser un objeto JSON")
        if data.get("version") != 3 or not isinstance(data.get("elements"), dict):
            die("manifest.json resultante no es v3")
        elements = data["elements"]
        errors: list[str] = []
        # El catálogo activo no puede haber cambiado de generación entre el
        # plan y la verificación (evita aplicar un plan v1/v4 sobre otro
        # catálogo firmado).
        self._validate_mixed_generations()
        errors.extend(self.errors)
        plan = getattr(self, "plan_doc", None) or {}
        if plan:
            if plan.get("recipeGenerations") \
                    and plan["recipeGenerations"] \
                    != self.generation_summary["counts"]:
                errors.append("recipeGenerations del plan no coincide con el catálogo")
            if plan.get("toolchain", {}).get("toolchainDigest") \
                    and plan["toolchain"]["toolchainDigest"] \
                    != self.generation_summary["toolchainDigest"]:
                errors.append("toolchainDigest del plan no coincide con el catálogo")
            if plan.get("catalogId") \
                    and plan["catalogId"] != self.generation_summary["catalogId"]:
                errors.append("catalogId del plan no coincide con el catálogo")
            src_check = self.verify_source(plan, include_profile=False)
            for err in src_check.get("errors", []):
                errors.append(err)

        def active_paths(el: dict) -> list[str]:
            return [p for p in (el.get("storePaths") or []) if isinstance(p, str)]

        by_attr: dict[str, list[tuple[str, dict]]] = {}
        for name, el in elements.items():
            if not isinstance(el, dict) or not el.get("active", True):
                continue
            canon = self.canonical_flake(el)
            if canon is not None:
                by_attr.setdefault(canon[0], []).append((name, el))

        for attr, exp in self.expected["flake"].items():
            found = by_attr.get(attr, [])
            if len(found) != 1:
                errors.append(f"attr canónico {attr}: elementos={len(found)}")
                continue
            name, el = found[0]
            if active_paths(el) != [exp["out_path"]]:
                errors.append(
                    f"storePaths de {attr} difiere del catálogo: {active_paths(el)}")
            if str(el.get("attrPath", "")) != exp["attr_path"]:
                errors.append(f"attrPath de {attr} inesperado: {el.get('attrPath')!r}")
            if el.get("originalUrl") not in ("flake:termux", "termux"):
                errors.append(f"originalUrl de {attr} inesperado: {el.get('originalUrl')!r}")
            url = str(el.get("url", ""))
            if not (url.startswith("path:") or url.startswith("flake:")):
                errors.append(f"url de {attr} inesperada: {url!r}")
            if "element" in exp and name != exp["element"]:
                errors.append(
                    f"elemento existente {exp['element']} cambió de nombre a {name}")

        for name in self.expected["preserved"]:
            if name in self.actions["remove_elements"]:
                continue
            el = elements.get(name)
            if not isinstance(el, dict):
                errors.append(f"elemento preservado ausente: {name}")
                continue
            exp = self.expected["preserved"][name]
            expected_active = exp.get("active", True)
            actual_active = bool(el.get("active", True))
            if actual_active != expected_active:
                errors.append(
                    f"estado activo preservado cambió para {name}: "
                    f"{actual_active} != {expected_active}")
            if active_paths(el) != exp["storePaths"]:
                errors.append(
                    f"storePaths preservado cambió para {name}: {active_paths(el)}")
            if "attrPath" in exp and el.get("attrPath") != exp["attrPath"]:
                errors.append(f"attrPath preservado cambió para {name}")
            if "originalUrl" in exp and el.get("originalUrl") != exp["originalUrl"]:
                errors.append(f"originalUrl preservado cambió para {name}")

        for name in self.actions["own_remove"]:
            if name in elements:
                errors.append(f"elemento propio duplicado sigue presente: {name}")
        for name in self.expected["flat_removed"]:
            if name in elements:
                errors.append(f"elemento legacy sigue presente: {name}")

        # Un único elemento por paquete propio (por termux-meta pkg).
        own_seen: dict[str, list[str]] = {}
        providers: dict[str, list[str]] = {}
        for name, el in elements.items():
            if not isinstance(el, dict) or not el.get("active", True):
                continue
            paths = active_paths(el)
            if len(paths) == 1 and not el.get("attrPath"):
                meta = read_meta(paths[0])
                pkg = meta.get("pkg", "")
                if pkg in OWN_PKGS:
                    own_seen.setdefault(pkg, []).append(name)
            for sp in paths:
                for b in provider_bins(sp):
                    providers.setdefault(b, []).append(name)
        for pkg, names in own_seen.items():
            if len(names) > 1:
                errors.append(f"elementos propios duplicados para {pkg}: {names}")
        for binary, names in sorted(providers.items()):
            if len(set(names)) > 1:
                errors.append(f"proveedores de bin/{binary} duplicados: {sorted(set(names))}")

        # Idempotencia: un nuevo plan sobre el resultado no debe tener acción,
        # con la misma política de selección y receta objetivo del plan.
        target = plan.get("target") or {}
        req_rv = target.get("requestedRecipeVersion")
        selected = None
        if target.get("policy") == "explicit-packages":
            selected = list(target.get("selectedPackages") or [])
        again = ProfilePlan(
            self.manifest_path, self.flake_dir, self.catalog_tsv,
            self.store_dir, self.system,
            target_recipe_version=req_rv,
            selected_packages=selected).build()
        if not again.get("ok"):
            errors.extend(f"re-plan inválido: {e}" for e in again.get("errors", []))
        elif again.get("changed"):
            errors.append("re-plan no idempotente: quedan acciones pendientes")

        return {"schema": 1, "ok": not errors, "errors": errors}


def write_actions(actions_dir: Path, plan: dict) -> None:
    actions_dir.mkdir(parents=True, exist_ok=True)
    actions = plan["actions"]
    (actions_dir / "remove.txt").write_text(
        "".join(n + "\n" for n in actions["remove_elements"]),
        encoding="utf-8")
    (actions_dir / "add.txt").write_text(
        "".join(i + "\n" for i in actions["add_installables"]),
        encoding="utf-8")
    (actions_dir / "changed").write_text(
        ("1" if plan["changed"] else "0") + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan")
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--flake-dir", required=True, type=Path)
    p.add_argument("--catalog-tsv", required=True, type=Path)
    p.add_argument("--store-dir", required=True, type=Path)
    p.add_argument("--system")
    p.add_argument("--profile-target", default="")
    p.add_argument("--target-recipe-version", type=int, default=None)
    p.add_argument("--package", action="append", default=None)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--actions-dir", type=Path)

    vs = sub.add_parser("verify-source")
    vs.add_argument("--plan", required=True, type=Path)
    vs.add_argument("--manifest", required=True, type=Path)
    vs.add_argument("--profile-target", required=True)
    vs.add_argument("--flake-dir", required=True, type=Path)
    vs.add_argument("--catalog-tsv", required=True, type=Path)
    vs.add_argument("--store-dir", required=True, type=Path)
    vs.add_argument("--system")

    v = sub.add_parser("verify")
    v.add_argument("--plan", required=True, type=Path)
    v.add_argument("--manifest", required=True, type=Path)
    v.add_argument("--flake-dir", required=True, type=Path)
    v.add_argument("--catalog-tsv", required=True, type=Path)
    v.add_argument("--store-dir", required=True, type=Path)
    v.add_argument("--system")

    ac = sub.add_parser("actions")
    ac.add_argument("--plan", required=True, type=Path)
    ac.add_argument("--actions-dir", required=True, type=Path)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            helper = ProfilePlan(args.manifest, args.flake_dir,
                                   args.catalog_tsv, args.store_dir,
                                   args.system,
                                   target_recipe_version=args.target_recipe_version,
                                   selected_packages=args.package,
                                   profile_target=args.profile_target)
            plan = helper.build()
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(
                json.dumps(plan, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            if args.actions_dir:
                write_actions(args.actions_dir, plan)
            if not plan["ok"]:
                print("migrate-profile: plan rechazado: "
                      + "; ".join(plan["errors"]), file=sys.stderr)
                return 1
            return 0
        if args.cmd == "verify-source":
            plan = load_json_checked(args.plan, "plan")
            if not isinstance(plan, dict):
                die("plan debe ser un objeto JSON")
            helper = ProfilePlan(args.manifest, args.flake_dir,
                                   args.catalog_tsv, args.store_dir,
                                   args.system,
                                   profile_target=args.profile_target)
            result = helper.verify_source(plan, include_profile=True)
            if not result["ok"]:
                for err in result["errors"]:
                    print(f"migrate-profile: {err}", file=sys.stderr)
                return 1
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        if args.cmd == "actions":
            plan = load_json_checked(args.plan, "plan")
            if not isinstance(plan, dict) or not isinstance(
                    plan.get("actions"), dict):
                die("plan sin acciones válidas")
            actions = plan["actions"]
            for key in ("remove_elements", "add_installables"):
                if not isinstance(actions.get(key), list):
                    die(f"plan sin acciones.{key}")
            write_actions(args.actions_dir, plan)
            return 0
        if args.cmd == "verify":
            plan = load_json_checked(args.plan, "plan")
            if not isinstance(plan, dict):
                die("plan debe ser un objeto JSON")
            if not isinstance(plan.get("actions"), dict) \
                    or not isinstance(plan.get("expected"), dict):
                die("plan sin acciones/expected válidos")
            helper = ProfilePlan(args.manifest, args.flake_dir,
                                   args.catalog_tsv, args.store_dir,
                                   args.system)
            helper.actions = plan["actions"]
            helper.expected = plan["expected"]
            helper.plan_doc = plan
            result = helper.verify()
            if not result["ok"]:
                for err in result["errors"]:
                    print(f"migrate-profile: verificación: {err}",
                          file=sys.stderr)
                return 1
            print("migrate-profile: verificado", file=sys.stderr)
            return 0
        return 2
    except OSError as exc:
        print(f"migrate-profile: error de sistema de archivos: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
