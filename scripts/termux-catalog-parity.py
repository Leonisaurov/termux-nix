#!/usr/bin/env python3
"""Paridad catálogo Flake <-> catalog.tsv <-> perfil del bootstrap.

Invariante central: el perfil que siembra el bootstrap y el flake firmado
registrado como `termux#...` deben derivar de la misma metadata cualificada y
de las mismas reglas de generación de derivaciones. Cualquier discrepancia
falla cerrado.

Subcomandos:
  verify         valida catalog.json + packages.tsv + catalog.tsv + procedencia
  resolve-seeds  resuelve semillas y su cierre transitivo SOLO desde el flake
  write-catalog  reescribe un catalog.tsv canónico (flake + paquetes propios)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

STORE_PATH_RE = re.compile(r"^/[^/\s]+(?:/[^/\s]+)*/[0-9a-z]{32}-[A-Za-z0-9+._?=-]+$")
DRV_REF_RE = re.compile(r'"(/[^"]+\.drv)"')
DRV_OUT_RE = re.compile(r'Derive\(\[\("out","([^"]+)"')
ATTR_RE = re.compile(r"^[A-Za-z0-9_+?-][A-Za-z0-9_+?.-]*$")


def _script_dir() -> Path:
    return Path(__file__).resolve().parent


def load_gen_flake():
    path = _script_dir() / "gen-flake.py"
    spec = importlib.util.spec_from_file_location("gen_flake_parity", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"parity: no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def fail(msg: str) -> None:
    raise SystemExit(f"parity: {msg}")


def load_catalog_json(flake_dir: Path) -> dict:
    path = flake_dir / "catalog.json"
    if not path.is_file():
        fail(f"falta {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"catalog.json ilegible: {exc}")
    if not isinstance(data, dict):
        fail("catalog.json no es un objeto")
    return data


def load_packages_tsv(path: Path) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    if not path.is_file():
        fail(f"falta {path}")
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 3 or not all(parts):
            fail(f"packages.tsv:{lineno}: fila inválida")
        name, attr, out_path = parts
        if name in out:
            fail(f"packages.tsv:{lineno}: paquete duplicado {name!r}")
        out[name] = (attr, out_path)
    return out


def load_catalog_tsv(path: Path) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    if not path.is_file():
        fail(f"falta {path}")
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 3 or not all(parts):
            fail(f"catalog.tsv:{lineno}: fila inválida")
        name, version, out_path = parts
        if name in out:
            fail(f"catalog.tsv:{lineno}: paquete duplicado {name!r}")
        out[name] = (version, out_path)
    return out


def load_own_names(path: Path | None, extra: list[str]) -> set[str]:
    names = set(extra)
    if path is not None:
        if not path.is_file():
            fail(f"falta {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) == 3 and parts[0]:
                names.add(parts[0])
    return names


def load_seed_names(path: Path | None, extra: list[str]) -> list[str]:
    seeds = list(extra)
    if path is not None:
        if not path.is_file():
            fail(f"falta {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            seeds.append(line.split()[0])
    seen: set[str] = set()
    out = []
    for s in seeds:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def validate_header(data: dict, arch: str, store_dir: str,
                    system: str | None = None) -> None:
    if data.get("schema") != 1:
        fail(f"catalog.json schema inesperado: {data.get('schema')!r}")
    if data.get("arch") != arch:
        fail(f"catalog.json arch {data.get('arch')!r} != {arch!r}")
    want_system = system or f"{arch}-android"
    if data.get("system") != want_system:
        fail(f"catalog.json system {data.get('system')!r} != {want_system!r}")
    if data.get("storeDir") != store_dir:
        fail(f"catalog.json storeDir {data.get('storeDir')!r} != {store_dir!r}")


def validate_packages(data: dict, store_dir: str) -> dict:
    pkgs = data.get("packages")
    if not isinstance(pkgs, dict) or not pkgs:
        fail("catalog.json sin packages")
    hidden = data.get("hiddenDrvs") or {}
    if not isinstance(hidden, dict):
        fail("catalog.json hiddenDrvs no es objeto")
    gen = load_gen_flake()
    # hiddenDrvs: cada .drv debe ser reproducible con builtins.toFile y sus
    # referencias deben estar en hiddenDrvs o en paquetes expuestos.
    package_drv_paths = set()
    for key, p in pkgs.items():
        if not isinstance(p, dict):
            fail(f"catalog.json paquete inválido: {key!r}")
        drv_path = p.get("drvPath")
        if isinstance(drv_path, str) and drv_path:
            package_drv_paths.add(drv_path)
    hidden_paths = set(hidden)
    for hpath, hentry in hidden.items():
        if not isinstance(hentry, dict):
            fail(f"hiddenDrvs inválido: {hpath!r}")
        content = hentry.get("content")
        hname = hentry.get("name")
        if not isinstance(content, str) or not content.startswith("Derive("):
            fail(f"hiddenDrvs sin content Derive(): {hpath!r}")
        if not isinstance(hname, str) or not hname.endswith(".drv"):
            fail(f"hiddenDrvs sin name .drv: {hpath!r}")
        calc = gen.make_store_path(
            "text", "sha256:" + gen.sha256_hex(content.encode()), hname,
            store_dir)
        if calc != hpath:
            fail(f"hiddenDrvs drvPath no reproducible: {hpath} != {calc}")
        for ref in DRV_REF_RE.findall(content):
            if ref not in hidden_paths and ref not in package_drv_paths:
                fail(f"hiddenDrvs {hpath} referencia drv ausente: {ref}")
    apt_seen: dict[str, str] = {}
    attr_to_apt: dict[str, str] = {}
    for attr, p in pkgs.items():
        if not isinstance(p, dict):
            fail(f"paquete inválido: {attr!r}")
        if attr != p.get("attr"):
            fail(f"attr {attr!r} != attr interno {p.get('attr')!r}")
        if not isinstance(attr, str) or not ATTR_RE.match(attr):
            fail(f"attr inválido: {attr!r}")
        apt = p.get("aptName")
        if not isinstance(apt, str) or not apt:
            fail(f"{attr}: aptName ausente")
        if apt in apt_seen and apt_seen[apt] != attr:
            fail(f"aptName duplicado {apt!r}: {apt_seen[apt]!r} y {attr!r}")
        apt_seen[apt] = attr
        attr_to_apt[attr] = apt
        for field in ("name", "outPath", "drvPath", "publishedDrvPath",
                      "drvContent", "version", "pname", "system"):
            value = p.get(field)
            if not isinstance(value, str) or not value:
                fail(f"{attr}: campo {field} ausente o vacío")
        if p["system"] != data["system"]:
            fail(f"{attr}: system {p['system']!r} != {data['system']!r}")
        out_path = p["outPath"]
        if not STORE_PATH_RE.match(out_path) or not out_path.startswith(store_dir + "/"):
            fail(f"{attr}: outPath fuera del store: {out_path!r}")
        drv_path = p["drvPath"]
        content = p["drvContent"]
        if not content.startswith("Derive("):
            fail(f"{attr}: drvContent no es Derive()")
        calc = gen.make_store_path(
            "text", "sha256:" + gen.sha256_hex(content.encode()),
            f"{p['name']}.drv", store_dir)
        if calc != drv_path:
            fail(f"{attr}: drvPath no reproducible con toFile: {drv_path} != {calc}")
        pub = p["publishedDrvPath"]
        if not pub.endswith(".drv") or not pub.startswith(store_dir + "/"):
            fail(f"{attr}: publishedDrvPath inválido: {pub!r}")
        m = DRV_OUT_RE.match(content)
        if not m or m.group(1) != out_path:
            fail(f"{attr}: outPath no coincide con drvContent ({out_path})")
        deps = p.get("deps")
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            fail(f"{attr}: deps inválido")
        if len(set(deps)) != len(deps):
            fail(f"{attr}: deps duplicadas")
        allowed_refs = set()
        for dep in deps:
            if dep not in pkgs:
                fail(f"{attr}: deps {dep!r} ausente de packages")
            dep_p = pkgs[dep]
            if not isinstance(dep_p, dict) or not dep_p.get("drvPath"):
                fail(f"{attr}: dep {dep!r} inválida")
            allowed_refs.add(dep_p["drvPath"])
        hidden_inputs = p.get("hiddenInputs") or []
        if not isinstance(hidden_inputs, list) or any(
                not isinstance(h, str) for h in hidden_inputs):
            fail(f"{attr}: hiddenInputs inválido")
        for h in hidden_inputs:
            if h not in hidden_paths:
                fail(f"{attr}: hiddenInput {h!r} ausente de hiddenDrvs")
            allowed_refs.add(h)
        for ref in DRV_REF_RE.findall(content):
            if ref not in allowed_refs:
                fail(f"{attr}: drvContent referencia drv no declarado: {ref}")
        meta = p.get("meta")
        if not isinstance(meta, dict):
            fail(f"{attr}: meta ausente")
    return {"pkgs": pkgs, "hidden": hidden, "apt_seen": apt_seen,
            "attr_to_apt": attr_to_apt}


def compute_provenance(data: dict, converter_rev: str = "",
                       recipe_version: str = "") -> dict:
    gen = load_gen_flake()
    return gen.catalog_provenance(data, converter_rev, recipe_version)


def validate_provenance(data: dict, require: bool) -> dict:
    prov = data.get("provenance")
    if prov is None:
        if require:
            fail("catalog.json sin provenance")
        return compute_provenance(data)
    if not isinstance(prov, dict):
        fail("provenance no es un objeto")
    converter_rev = prov.get("converterRev")
    recipe_version = prov.get("recipeVersion")
    if require:
        if converter_rev in (None, "") or recipe_version in (None, ""):
            fail("provenance sin converterRev/recipeVersion")
    if not isinstance(converter_rev, str) or not isinstance(recipe_version, str):
        fail("provenance converterRev/recipeVersion deben ser cadenas")
    computed = compute_provenance(data, converter_rev, recipe_version)
    for key in ("arch", "system", "storeDir", "metadataRev", "derivationRev",
                "closureRev", "hiddenDrvsRev", "catalogId"):
        if prov.get(key) != computed[key]:
            fail(f"provenance.{key} no coincide con el catálogo")
    expected_keys = {
        "schema", "arch", "system", "storeDir", "converterRev",
        "recipeVersion", "metadataRev", "derivationRev", "closureRev",
        "hiddenDrvsRev", "catalogId",
    }
    if set(prov) != expected_keys:
        fail(f"provenance con campos inesperados: {sorted(set(prov) ^ expected_keys)}")
    return prov


def verify(flake_dir: Path, catalog_tsv: Path, arch: str, store_dir: str,
           own_names_path: Path | None, own_name: list[str],
           seeds_path: Path | None, seed: list[str],
           strict_catalog: bool, require_provenance: bool) -> None:
    data = load_catalog_json(flake_dir)
    validate_header(data, arch, store_dir)
    validated = validate_packages(data, store_dir)
    pkgs = validated["pkgs"]
    apt_seen = validated["apt_seen"]
    if data.get("count") != len(pkgs):
        fail(f"catalog.json count {data.get('count')!r} != {len(pkgs)}")
    validate_provenance(data, require_provenance)

    packages_tsv = load_packages_tsv(flake_dir / "packages.tsv")
    expected_packages = {p["aptName"]: (attr, p["outPath"])
                         for attr, p in pkgs.items()}
    if packages_tsv != expected_packages:
        missing = sorted(set(expected_packages) - set(packages_tsv))
        extra = sorted(set(packages_tsv) - set(expected_packages))
        diff = sorted(
            k for k in set(expected_packages) & set(packages_tsv)
            if expected_packages[k] != packages_tsv[k])
        fail("packages.tsv no corresponde a catalog.json "
             f"(faltan={missing[:5]} sobran={extra[:5]} difieren={diff[:5]})")

    catalog_rows = load_catalog_tsv(catalog_tsv)
    own_names = load_own_names(own_names_path, own_name)
    seeds = load_seed_names(seeds_path, seed)
    missing_seeds = [s for s in seeds if s not in apt_seen]
    if missing_seeds:
        fail(f"semillas ausentes del flake: {', '.join(missing_seeds)}")
    seed_aps = set(seeds)
    # Toda fila flake debe estar publicada con el mismo outPath (identidad).
    for apt, attr in apt_seen.items():
        p = pkgs[attr]
        row = catalog_rows.get(apt)
        if row is None:
            fail(f"catalog.tsv no publica el paquete del flake {apt!r}")
        version, out_path = row
        if out_path != p["outPath"]:
            fail(f"catalog.tsv outPath de {apt!r} difiere del flake "
                 f"({out_path} != {p['outPath']})")
        if apt in seed_aps and version != p["version"]:
            fail(f"catalog.tsv versión de semilla {apt!r} difiere del flake "
                 f"({version} != {p['version']})")
        if strict_catalog and version != p["version"]:
            fail(f"catalog.tsv versión de {apt!r} difiere del flake "
                 f"({version} != {p['version']})")
    # Filas no propias/no flake: el publicador debe haberlas eliminado; en
    # modo no estricto solo se toleran si no son semillas.
    extra_rows = sorted(
        name for name in catalog_rows
        if name not in own_names and name not in apt_seen)
    if extra_rows:
        if strict_catalog:
            fail("catalog.tsv publica paquetes ausentes del flake: "
                 + ", ".join(extra_rows[:10]))
        bad_seed = [n for n in extra_rows if n in seed_aps]
        if bad_seed:
            fail("semillas fuera del flake: " + ", ".join(bad_seed))
    sys.stdout.write(
        f"parity: ok paquetes={len(pkgs)} propios={len(own_names)} "
        f"semillas={len(seeds)} filas_catalogo={len(catalog_rows)}"
        + (f" filas_sin_flake={len(extra_rows)}" if extra_rows else "")
        + "\n")


def resolve_seeds(flake_dir: Path, seeds_path: Path | None,
                  seed_arg: list[str], out_path: Path) -> None:
    data = load_catalog_json(flake_dir)
    pkgs = data.get("packages")
    if not isinstance(pkgs, dict) or not pkgs:
        fail("catalog.json sin packages")
    apt_to_attr: dict[str, str] = {}
    for attr, p in pkgs.items():
        if isinstance(p, dict) and isinstance(p.get("aptName"), str):
            apt = p["aptName"]
            if apt in apt_to_attr:
                fail(f"aptName duplicado en flake: {apt!r}")
            apt_to_attr[apt] = attr
    seeds = load_seed_names(seeds_path, seed_arg)
    if not seeds:
        fail("sin semillas")
    closure: set[str] = set()
    stack = list(seeds)
    while stack:
        apt = stack.pop()
        if apt in closure:
            continue
        attr = apt_to_attr.get(apt)
        if attr is None:
            fail(f"semilla o dependencia ausente del flake: {apt!r}")
        closure.add(apt)
        p = pkgs[attr]
        for dep_attr in p.get("deps") or []:
            if dep_attr not in pkgs:
                fail(f"{apt}: dependencia {dep_attr!r} ausente de packages")
            dep_pkg = pkgs[dep_attr]
            dep_apt = dep_pkg.get("aptName")
            if not isinstance(dep_apt, str) or not dep_apt:
                fail(f"{apt}: dependencia {dep_attr!r} sin aptName")
            if dep_apt not in closure:
                stack.append(dep_apt)
    lines = []
    for apt in sorted(closure):
        attr = apt_to_attr[apt]
        p = pkgs[attr]
        lines.append("\t".join([
            apt, attr, p["outPath"], p["drvPath"],
            p["publishedDrvPath"], p["version"],
        ]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(line + "\n" for line in lines),
                        encoding="utf-8")
    sys.stdout.write(f"parity: semillas resueltas={len(closure)}\n")


def write_catalog(flake_dir: Path, own_paths: Path | None, out_path: Path) -> None:
    data = load_catalog_json(flake_dir)
    validate_header(data, data.get("arch", ""), data.get("storeDir", ""))
    validate_packages(data, data["storeDir"])
    pkgs = data["packages"]
    rows: dict[str, tuple[str, str, str]] = {}
    for attr in sorted(pkgs):
        p = pkgs[attr]
        rows[p["aptName"]] = (p["aptName"], p["version"], p["outPath"])
    if own_paths is not None:
        if not own_paths.is_file():
            fail(f"falta {own_paths}")
        for line in own_paths.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 3 or not all(parts):
                fail(f"own-paths inválido: {line!r}")
            rows[parts[0]] = (parts[0], parts[1], parts[2])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for name in sorted(rows):
            fh.write("\t".join(rows[name]) + "\n")
    sys.stdout.write(f"parity: catalog.tsv canónico con {len(rows)} filas\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify")
    v.add_argument("--flake-dir", required=True, type=Path)
    v.add_argument("--catalog-tsv", required=True, type=Path)
    v.add_argument("--arch", required=True)
    v.add_argument("--store-dir", required=True)
    v.add_argument("--own-paths", type=Path, default=None)
    v.add_argument("--own-name", action="append", default=[])
    v.add_argument("--seeds-file", type=Path, default=None)
    v.add_argument("--seed", action="append", default=[])
    v.add_argument("--strict-catalog", action="store_true")
    v.add_argument("--require-provenance", action="store_true")

    r = sub.add_parser("resolve-seeds")
    r.add_argument("--flake-dir", required=True, type=Path)
    r.add_argument("--seeds-file", type=Path, default=None)
    r.add_argument("--seed", action="append", default=[])
    r.add_argument("--out", required=True, type=Path)

    w = sub.add_parser("write-catalog")
    w.add_argument("--flake-dir", required=True, type=Path)
    w.add_argument("--own-paths", type=Path, default=None)
    w.add_argument("--out", required=True, type=Path)

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        verify(args.flake_dir, args.catalog_tsv, args.arch, args.store_dir,
               args.own_paths, args.own_name, args.seeds_file, args.seed,
               args.strict_catalog, args.require_provenance)
    elif args.cmd == "resolve-seeds":
        resolve_seeds(args.flake_dir, args.seeds_file, args.seed, args.out)
    else:
        write_catalog(args.flake_dir, args.own_paths, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
