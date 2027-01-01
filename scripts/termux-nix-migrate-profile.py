#!/usr/bin/env python3
"""Planifica y verifica la migración de un perfil Nix a identidades canónicas.

Convierte elementos planos `termux-<aptName>` (perfil legacy de bootstrap) en
elementos de flake `termux#<attr>` con `attrPath`, `originalUrl` y el outPath
firmado del catálogo; conserva los elementos propios como un único payload,
preserva el resto y deduplica duplicados propios. La mutación la ejecuta
`termux-nix migrate-profile` con `nix profile remove/add` en una transacción.

Subcomandos:
  plan    analiza manifest.json + flake/catálogo y escribe el plan
  verify  comprueba que el manifiesto resultante cumple el plan (idempotente)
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
                 catalog_tsv: Path, store_dir: Path, system_arg: str | None):
        self.manifest_path = manifest_path
        self.flake_dir = flake_dir
        self.catalog_tsv = catalog_tsv
        self.store_dir = store_dir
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

    def build(self) -> dict:
        elements = self.elements
        own_groups: dict[str, list[tuple[str, str, str]]] = {}
        legacy_groups: dict[str, dict] = {}
        existing_canonical: dict[str, tuple[str, dict]] = {}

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
                    out_path = row["out_path"]
                    attr = row["attr"]
                    self.check_flake_identity(apt, attr, out_path)
                    existing = legacy_groups.get(attr)
                    if existing is not None:
                        if existing["out_path"] != out_path or existing["apt"] != apt:
                            self.error(f"dos elementos legacy mapean a {attr} con identidades distintas")
                        existing["legacy_names"].append(name)
                    else:
                        version = self.catalog.get(apt, {}).get("version", "")
                        legacy_groups[attr] = {
                            "apt": apt,
                            "attr": attr,
                            "out_path": out_path,
                            "version": version,
                            "attr_path": f"packages.{self.system}.{attr}",
                            "installable": f"termux#{attr}",
                            "legacy_names": [name],
                        }
                    continue
                self.actions["unmapped_legacy"].append(name)
                self.actions["unchanged"].append(name)
                continue
            self.actions["unchanged"].append(name)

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
            }

        # Migración legacy: retirar los planos y añadir el flake canónico.
        for attr in sorted(legacy_groups):
            target = legacy_groups[attr]
            for old_name in target["legacy_names"]:
                self.add_remove(old_name, f"legacy-flat:{attr}")
                if old_name not in self.expected["flat_removed"]:
                    self.expected["flat_removed"].append(old_name)
            existing = existing_canonical.get(attr)
            if existing is not None:
                ename, eel = existing
                epaths = [p for p in (eel.get("storePaths") or []) if isinstance(p, str)]
                if epaths == [target["out_path"]]:
                    self.actions["already_canonical"].append(ename)
                    self.expected["flake"][attr] = {
                        "attr_path": target["attr_path"],
                        "out_path": target["out_path"],
                        "element": ename,
                    }
                    self.expected["preserved"][ename] = {
                        "storePaths": epaths,
                        "attrPath": eel.get("attrPath"),
                        "originalUrl": eel.get("originalUrl"),
                    }
                    target["skip_add"] = True
                    continue
                self.add_remove(ename, f"stale-canonical:{attr}")
            self.actions["add_flake"].append(target)
            self.actions["add_installables"].append(target["installable"])
            self.expected["flake"][attr] = {
                "attr_path": target["attr_path"],
                "out_path": target["out_path"],
            }

        # Elementos flake de termux ya existentes y ajenos a la migración:
        # se preservan tal cual (p. ej. hello/neovim instalados por el usuario).
        for attr, (name, el) in existing_canonical.items():
            if attr in legacy_groups:
                continue
            paths = [p for p in (el.get("storePaths") or []) if isinstance(p, str)]
            self.actions["already_canonical"].append(name)
            self.actions["unchanged"].append(name)
            self.expected["preserved"][name] = {
                "storePaths": paths,
                "attrPath": el.get("attrPath"),
                "originalUrl": el.get("originalUrl"),
            }

        # Conservar el resto tal cual (salvo canónicos que se añaden arriba).
        for name, el in elements.items():
            if not isinstance(el, dict):
                continue
            if name in self.actions["remove_elements"]:
                continue
            if name in self.expected["preserved"]:
                continue
            if self.canonical_flake(el) is not None:
                continue
            paths = [p for p in (el.get("storePaths") or []) if isinstance(p, str)]
            self.expected["preserved"][name] = {
                "storePaths": paths,
                "attrPath": el.get("attrPath"),
                "originalUrl": el.get("originalUrl"),
            }
            if name not in self.actions["unchanged"]:
                self.actions["unchanged"].append(name)

        self.check_duplicate_providers()
        self.counts = {
            "input_elements": len(elements),
            "legacy_migrated": sum(len(g["legacy_names"]) for g in legacy_groups.values()),
            "flake_targets": len(legacy_groups),
            "flake_installables": len(self.actions["add_installables"]),
            "already_canonical": len(self.actions["already_canonical"]),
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
            if not el.get("active", True):
                errors.append(f"elemento preservado inactivo: {name}")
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

        # Idempotencia: un nuevo plan sobre el resultado no debe tener acción.
        again = ProfilePlan(
            self.manifest_path, self.flake_dir, self.catalog_tsv,
            self.store_dir, self.system).build()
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
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--actions-dir", type=Path)

    v = sub.add_parser("verify")
    v.add_argument("--plan", required=True, type=Path)
    v.add_argument("--manifest", required=True, type=Path)
    v.add_argument("--flake-dir", required=True, type=Path)
    v.add_argument("--catalog-tsv", required=True, type=Path)
    v.add_argument("--store-dir", required=True, type=Path)
    v.add_argument("--system")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            helper = ProfilePlan(args.manifest, args.flake_dir,
                                   args.catalog_tsv, args.store_dir,
                                   args.system)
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
