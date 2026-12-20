#!/usr/bin/env python3
"""Pilotos por gate del catálogo multirrepositorio (M21, Fase D).

Convierte un ``gate`` declarado en ``sources/pilots.json`` en un plan de
cierre concreto sobre un árbol ya convertido por ``multirepo-catalog.py``
(índices firmados/verificados por ``repo-sources.py``), y exporta el catálogo
TSV por fuente que consume ``pkg`` (``$CONF_DIR/repos/<id>/catalog-<arch>.tsv``)
solo cuando existe un path de store verificado para cada paquete del cierre.

Subcomandos:
  plan        resuelve el cierre de las semillas del gate (solo fuente + main),
              falla cerrado ante paquete ausente/broken, dependencia cruzada
              no permitida o fuente no apta como canal en Android.
  export-tsv  a partir del plan y de un mapa ``nombre<TAB>versión<TAB>path``
              (salida de la construcción piloto), valida que todo el cierre
              tenga path y versión coincidentes y escribe el TSV atómico
              ``nombre<TAB>versión<TAB>path`` ordenado por nombre.
  manifest    escribe packages.json + default.nix combinados (cierre de la
              fuente + cierre transitivo de main_deps) para build-catalog.sh
              --manifest-dir, sin tocar el catálogo ni las identidades de main.
  paths       extrae ``nombre<TAB>versión<TAB>path`` del checkpoint de la
              construcción piloto para los paquetes del cierre.

Nada de esto ejecuta Nix ni toca la red: es análisis/empaquetado determinista.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
DEFAULT_PILOTS = ROOT / "sources" / "pilots.json"
PREFIX = "/data/data/com.termux/files/usr"
DEFAULT_STORE = f"{PREFIX}/nix/store"


class PilotError(Exception):
    """Error de plan o de exportación."""


def _load_repo_sources():
    import importlib.util
    path = Path(__file__).resolve().with_name("repo-sources.py")
    spec = importlib.util.spec_from_file_location("repo_sources", path)
    if spec is None or spec.loader is None:
        raise PilotError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_json(path: Path, what: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PilotError(f"no se pudo leer {what} {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PilotError(f"JSON inválido en {what} {path}: {exc}") from exc


def load_gate(path: Path, gate: str) -> dict:
    doc = load_json(path, "pilotos")
    if doc.get("schema") != 1:
        raise PilotError(f"schema de pilotos no soportado: {doc.get('schema')!r}")
    gates = doc.get("gates")
    if not isinstance(gates, dict) or gate not in gates:
        raise PilotError(
            f"gate desconocido: {gate} (disponibles: {', '.join(sorted(gates or {}))})")
    spec = gates[gate]
    source = spec.get("source")
    seeds = spec.get("seeds")
    if not isinstance(source, str) or not source:
        raise PilotError(f"gate {gate}: falta source")
    if not isinstance(seeds, list) or not seeds or not all(
            isinstance(s, str) and s for s in seeds):
        raise PilotError(f"gate {gate}: seeds debe ser lista no vacía de nombres")
    return spec


def split_qualified(qualified: str) -> tuple[str, str]:
    if "/" not in qualified:
        raise PilotError(f"dependencia cualificada inválida: {qualified!r}")
    repo, name = qualified.split("/", 1)
    if not repo or not name or "/" in name:
        raise PilotError(f"dependencia cualificada inválida: {qualified!r}")
    return repo, name


def check_channel(config: dict, sid: str) -> dict:
    sources = config.get("sources", {})
    if sid not in sources:
        raise PilotError(f"fuente desconocida en repos.json: {sid}")
    src = sources[sid]
    if sid == "termux-main":
        raise PilotError("termux-main no es un pilot opt-in")
    if src.get("usable_on_device", True) is not True:
        raise PilotError(f"{sid}: usable_on_device=false (no se ofrece en Android)")
    if not src.get("sync"):
        raise PilotError(f"{sid}: sync=false (solo inventariado, no es canal)")
    if src.get("format") != "debian":
        raise PilotError(f"{sid}: formato {src.get('format')!r} no soportado en piloto Debian")
    return src


def full_seeds_for_source(pilots_path: Path, sid: str, catalog_dir: Path,
                          arch: str) -> list[str]:
    """Semillas = todo el paquete no-broken del manifiesto de la fuente.

    El cierre inverso de cada paquete corrupto/broken se excluye en el plan
    parcial: ningún paquete sano pasa a depender de uno corrupto. Usado por
    el modo `full` (infraestructura general, no solo canarios del gate).
    """
    path = Path(catalog_dir) / "repos" / sid / "packages.json"
    if not path.is_file():
        raise PilotError(f"falta manifiesto {sid}; convierte con multirepo-catalog.py")
    manifest = load_json(path, f"manifiesto {sid}")
    names = sorted(n for n, p in manifest.items()
                   if isinstance(p, dict) and not p.get("broken")
                   and p.get("version") and p.get("sha256") and p.get("url"))
    if not names:
        raise PilotError(f"{sid}: sin paquetes convertibles en el manifiesto")
    return names


def known_bad_names(spec: dict, manifest: dict) -> set[str]:
    """Paquetes con hash de artefacto discrepante conocido (declarativo).

    Solo cuentan si el manifiesto actual coincide EXACTAMENTE con lo
    declarado (`name`, `version` si se declara e `index_sha256`): si
    upstream corrige el índice, el sha256 deja de coincidir y el paquete
    vuelve a entrar en el plan sin tocar esta lista. Jamás se sustituye
    un hash: el paquete se excluye, no se repara.
    """
    bad: set[str] = set()
    for entry in spec.get("known_bad") or []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        pkg = manifest.get(name) if isinstance(name, str) else None
        if not isinstance(pkg, dict):
            continue
        want_sha = entry.get("index_sha256")
        if want_sha and pkg.get("sha256") != want_sha:
            continue  # índice corregido o distinto: caduca la exclusión
        want_ver = entry.get("version")
        if want_ver and pkg.get("version") != want_ver:
            continue
        bad.add(name)
    return bad


def reverse_closure_excluded(manifest: dict, bad: set[str]) -> set[str]:
    """Nombres a excluir: los corruptos + todo lo que depende (directa o
    transitivamente) de ellos dentro de la misma fuente."""
    excluded = set(bad)
    changed = True
    while changed:
        changed = False
        for name, pkg in manifest.items():
            if name in excluded or not isinstance(pkg, dict):
                continue
            deps = pkg.get("depends") or []
            if any(d in excluded for d in deps):
                excluded.add(name)
                changed = True
    return excluded


def coverage_report(config: dict, plan: dict, catalog_dir: Path,
                    manifest: dict | None = None) -> dict:
    """Cobertura exacta de una fuente: upstream, convertidos, en el plan,
    main_deps, rotos excluidos (TUR parcial) y pendientes de plan."""
    sid = plan["source"]
    src = config.get("sources", {}).get(sid, {})
    if manifest is None:
        p = Path(catalog_dir) / "repos" / sid / "packages.json"
        manifest = load_json(p, f"manifiesto {sid}") if p.is_file() else {}
    upstream = len(manifest)
    broken = sorted(n for n, pk in manifest.items()
                    if isinstance(pk, dict) and pk.get("broken"))
    planned = sorted(e["name"] for e in plan.get("closure", []))
    excluded = sorted(set(plan.get("excluded", [])) - set(planned))
    bad = sorted(set(broken) | set(excluded))
    pending = sorted(set(manifest) - set(planned) - set(bad))
    return {
        "schema": 1,
        "source": sid,
        "arch": plan.get("arch"),
        "abi": src.get("abi"),
        "upstream": upstream,
        "converted": upstream - len(broken),
        "broken": broken,
        "in_plan": planned,
        "plan_count": len(planned),
        "main_deps": len(plan.get("main_deps", [])),
        "excluded_reverse_closure": excluded,
        "incompatible_or_corrupt": bad,
        "pending": pending,
        "pending_count": len(pending),
    }


def build_plan(config_path: Path, pilots_path: Path, catalog_dir: Path,
               gate: str, arch: str, seeds_override: list[str] | None = None,
               partial: bool = False) -> dict:
    rs = _load_repo_sources()
    config = rs.load_config(config_path, check_keys=True)
    spec = load_gate(pilots_path, gate)
    sid = spec["source"]
    src = check_channel(config, sid)
    if arch not in src["architectures"]:
        raise PilotError(f"{sid}: arquitectura {arch} no declarada")
    catalog_dir = Path(catalog_dir)
    catalog = load_json(catalog_dir / "catalog.json", "catálogo")
    if catalog.get("arch") != arch:
        raise PilotError(
            f"catálogo de arquitectura {catalog.get('arch')!r} != {arch!r}")
    if "packages" in catalog:
        raise PilotError("catalog.json contiene lista de paquetes: no es agregado M21")
    repo_meta = catalog.get("repos", {}).get(sid)
    if repo_meta is None:
        raise PilotError(f"{sid}: no está en el catálogo convertido")
    if repo_meta.get("snapshot") != _expected_snapshot(catalog_dir, sid, arch):
        raise PilotError(f"{sid}: snapshot del catálogo no coincide con repo.json")
    if repo_meta.get("abi") != src["abi"]:
        raise PilotError(f"{sid}: ABI del catálogo no coincide con la config")

    manifests: dict[str, dict] = {}
    for needed in (sid, "termux-main"):
        path = catalog_dir / "repos" / needed / "packages.json"
        if not path.is_file():
            raise PilotError(
                f"falta manifiesto {needed}; convierte con --source termux-main,{sid}")
        manifests[needed] = load_json(path, f"manifiesto {needed}")

    target = manifests[sid]
    main = manifests["termux-main"]
    seeds = list(seeds_override) if seeds_override is not None else list(spec["seeds"])
    # Modo parcial (TUR resistente a errores parciales): se aíslan los
    # paquetes corruptos/broken del índice (p. ej. agg con SHA256 discrepante
    # detectado en prefetch) junto con su cierre inverso, sin bloquear los
    # paquetes independientes con procedencia y hashes correctos. El rechazo
    # criptográfico se mantiene: jamás se sustituye un hash a mano.
    excluded: set[str] = set()
    broken_seeds: list[str] = []
    if partial:
        # Se aíslan TODOS los paquetes corruptos/broken de la fuente, no
        # solo las semillas: un paquete sano puede depender (directa o
        # transitivamente) de uno broken (p. ej. TUR 'abuse' ausente en
        # repos permitidos, glibc 'libpulse-glibc' denegado por política) y
        # abortar el cierre entero. Se excluye el cierre inverso completo:
        # ningún sano pasa a depender de un roto, y los independientes sanos
        # se publican.
        bad = {n for n, p in target.items()
               if isinstance(p, dict) and p.get("broken")}
        # Hash de artefacto discrepante conocido (agg/TUR): `broken` del
        # conversor no lo cubre (es estructural); se aísla por la lista
        # declarativa known_bad ligada al sha256 del índice vigente.
        bad |= known_bad_names(spec, target)
        if bad:
            excluded = reverse_closure_excluded(target, bad)
            # broken_seeds conserva las semillas explícitas afectadas (o todos
            # los aislados si el cierre inverso los absorbe); es informativo.
            broken_seeds = sorted(n for n in seeds if n in excluded) or sorted(bad)
            seeds = [s for s in seeds if s not in excluded]
            if not seeds:
                raise PilotError(
                    f"{sid}: modo parcial sin semillas sanas tras aislar "
                    f"{', '.join(sorted(bad))}")
    closure: dict[str, dict] = {}
    main_deps: dict[str, dict] = {}
    queue: list[tuple[str, str]] = []
    for seed in seeds:
        if seed not in target:
            raise PilotError(f"{sid}: semilla {seed!r} no está en la fuente")
        queue.append((sid, seed))
    while queue:
        repo, name = queue.pop(0)
        qualified = f"{repo}/{name}"
        if repo == sid:
            pkg = target.get(name)
            if pkg is None:
                raise PilotError(f"{sid}: dependencia ausente {name!r}")
            if pkg.get("broken"):
                if partial and name in excluded:
                    continue
                reasons = "; ".join(pkg.get("broken_reasons") or []) or "broken"
                raise PilotError(f"{sid}: paquete {name!r} broken: {reasons}")
            if partial and name in excluded:
                # Dependencia sana que cuelga de un corrupto excluido: se
                # salta (ya está en el cierre inverso); su dependiente
                # tampoco debió encolarla (se filtró vía otra ruta).
                continue
            if qualified in closure:
                continue
            closure[qualified] = {
                "qualified": qualified,
                "name": name,
                "version": pkg["version"],
                "url": pkg["url"],
                "sha256": pkg["sha256"],
                "abi": pkg.get("abi", src["abi"]),
                "depends_qualified": list(pkg.get("depends_qualified") or []),
                "identity": pkg.get("identity", {}),
            }
            for dep in pkg.get("depends_qualified") or []:
                d_repo, d_name = split_qualified(dep)
                if d_repo == sid:
                    queue.append((d_repo, d_name))
                elif d_repo == "termux-main":
                    if d_name not in main:
                        raise PilotError(
                            f"{sid}: {name!r} depende de termux-main/{d_name} ausente del índice main")
                    m = main[d_name]
                    if m.get("broken"):
                        raise PilotError(
                            f"{sid}: {name!r} depende de termux-main/{d_name} broken")
                    main_deps[d_name] = {
                        "name": d_name,
                        "version": m["version"],
                        "url": m["url"],
                        "sha256": m["sha256"],
                    }
                else:
                    raise PilotError(
                        f"{sid}: {name!r} depende de fuente no permitida {dep}")
        elif repo == "termux-main":
            if name not in main:
                raise PilotError(f"termux-main: dependencia ausente {name!r}")
            if main[name].get("broken"):
                raise PilotError(f"termux-main: dependencia {name!r} broken")
            main_deps[name] = {
                "name": name,
                "version": main[name]["version"],
                "url": main[name]["url"],
                "sha256": main[name]["sha256"],
            }
        else:
            raise PilotError(f"dependencia de fuente no permitida: {qualified}")

    return {
        "schema": 1,
        "gate": gate,
        "source": sid,
        "arch": arch,
        "abi": src["abi"],
        "trust": src["trust"],
        "stability": src["stability"],
        "metapackage": repo_meta.get("metapackage", ""),
        "privileged": bool(spec.get("privileged", False)),
        "notes": spec.get("notes", ""),
        "snapshot": repo_meta["snapshot"],
        "index_sha256": repo_meta["source"]["index_sha256"],
        "verification": repo_meta.get("verification", ""),
        "seeds": seeds,
        "closure": [closure[k] for k in sorted(closure)],
        "main_deps": [main_deps[k] for k in sorted(main_deps)],
        "excluded": sorted(excluded),
        "broken_seeds": broken_seeds,
        "partial": bool(partial),
        "counts": {
            "seeds": len(seeds),
            "repo_packages": len(closure),
            "main_deps": len(main_deps),
            "excluded": len(excluded),
        },
    }


def _expected_snapshot(catalog_dir: Path, sid: str, arch: str) -> str:
    repo_doc = load_json(catalog_dir / "repos" / sid / "repo.json",
                         f"repo.json de {sid}")
    if repo_doc.get("arch") != arch or repo_doc.get("repo") != sid:
        raise PilotError(f"{sid}: repo.json no corresponde a {sid}/{arch}")
    snap = repo_doc.get("snapshot")
    if not isinstance(snap, str) or not re.fullmatch(r"[0-9a-f]{64}", snap):
        raise PilotError(f"{sid}: snapshot inválido en repo.json: {snap!r}")
    return snap


def parse_paths(path: Path) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PilotError(f"no se pudo leer {path}: {exc}") from exc
    for lineno, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            raise PilotError(f"{path}:{lineno}: formato nombre<TAB>versión<TAB>path")
        name, version, store_path = parts
        if not name or not version or not store_path:
            raise PilotError(f"{path}:{lineno}: campos vacíos")
        if name in out:
            raise PilotError(f"{path}:{lineno}: paquete duplicado {name!r}")
        out[name] = (version, store_path)
    return out


def export_tsv(plan_path: Path, paths_path: Path, out_path: Path,
               store_prefix: str = DEFAULT_STORE,
               verify_dir: Path | None = None,
               allow_extra: bool = False) -> dict:
    plan = load_json(plan_path, "plan")
    if plan.get("schema") != 1:
        raise PilotError(f"schema de plan no soportado: {plan.get('schema')!r}")
    closure = plan.get("closure")
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    paths = parse_paths(paths_path)
    wanted = {entry["name"]: entry for entry in closure}
    if len(wanted) != len(closure):
        raise PilotError("el plan contiene nombres duplicados en el cierre")
    missing = sorted(set(wanted) - set(paths))
    if missing:
        raise PilotError(f"faltan store paths para: {', '.join(missing)}")
    extra = sorted(set(paths) - set(wanted))
    if extra and not allow_extra:
        raise PilotError(
            "paths fuera del cierre (main u otros repos no van en el catálogo "
            f"por fuente): {', '.join(extra)}")
    rows: list[str] = []
    for name in sorted(wanted):
        entry = wanted[name]
        version, store_path = paths[name]
        if version != entry["version"]:
            raise PilotError(
                f"{name}: versión del path {version!r} != plan {entry['version']!r}")
        if not store_path.startswith("/") or ".." in Path(store_path).parts:
            raise PilotError(f"{name}: store path inválido {store_path!r}")
        if not store_path.startswith(store_prefix.rstrip("/") + "/"):
            raise PilotError(
                f"{name}: store path {store_path!r} fuera de {store_prefix!r}")
        if not re.fullmatch(r"[a-z0-9]{32}-.+", Path(store_path).name):
            raise PilotError(f"{name}: nombre de store path inválido {store_path!r}")
        if verify_dir is not None:
            physical = Path(verify_dir) / Path(store_path).name
            if not physical.is_dir():
                raise PilotError(f"{name}: no existe el store path físico {physical}")
        rows.append(f"{name}\t{version}\t{store_path}\n")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + f".tmp.{os.getpid()}")
    tmp.write_text("".join(rows), encoding="utf-8")
    os.replace(tmp, out_path)
    return {
        "out": str(out_path),
        "source": plan["source"],
        "arch": plan["arch"],
        "snapshot": plan["snapshot"],
        "rows": len(rows),
        "sha256": hashlib.sha256("".join(rows).encode()).hexdigest(),
        "extra_ignored": extra,
    }


def _load_gen_flake():
    path = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake_repo_pilot", path)
    if spec is None or spec.loader is None:
        raise PilotError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _hash_of(store_path: str) -> str:
    return Path(store_path).name.split("-", 1)[0]


def export_catalog(plan_path: Path, done_file: Path, out_path: Path,
                   manifest_path: Path, inventory_path: Path | None = None,
                   store_prefix: str = DEFAULT_STORE) -> dict:
    """Catálogo acumulado (lotes parciales) desde checkpoint + inventario.

    Exporta TODAS las filas del cierre del plan que ya estén construidas en
    el checkpoint (no exige el cierre completo en un solo lote), exigiendo:
      - store path reconstruido idéntico al del checkpoint (receta v1),
      - versión y sha256 del plan sin derivar,
      - cierre transitivo de dependencias presente en el checkpoint o en el
        inventario firmado ya publicado (ningún catálogo referencia NAR
        inexistentes).
    """
    plan = load_json(plan_path, "plan")
    if plan.get("schema") != 1:
        raise PilotError(f"schema de plan no soportado: {plan.get('schema')!r}")
    arch = plan.get("arch")
    if arch not in ("x86_64", "aarch64"):
        raise PilotError(f"arquitectura de plan inválida: {arch!r}")
    closure = plan.get("closure")
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    wanted = {c["name"]: c for c in closure}
    if len(wanted) != len(closure):
        raise PilotError("el plan contiene nombres duplicados en el cierre")
    manifest = load_json(Path(manifest_path), "manifiesto")
    if not isinstance(manifest, dict) or not manifest:
        raise PilotError("manifiesto vacío o inválido")

    done: dict[str, tuple[str, str]] = {}
    try:
        lines = Path(done_file).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PilotError(f"no se pudo leer el checkpoint {done_file}: {exc}") from exc
    for lineno, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise PilotError(f"{done_file}:{lineno}: formato incompleto")
        name, output, row_arch = parts[0], parts[1], parts[2]
        if row_arch != arch:
            continue
        if name in done:
            raise PilotError(f"{name}: duplicado en el checkpoint")
        version = parts[3] if len(parts) > 3 and parts[3] else ""
        done[name] = (version, output)

    try:
        drvs = _load_gen_flake().reconstruct(manifest, f"{arch}-android")
    except SystemExit as exc:
        raise PilotError(f"no se pudo reconstruir el manifiesto: {exc}") from exc

    published: dict[str, str] = {}
    if inventory_path is not None:
        inv = load_json(Path(inventory_path), "inventario previo")
        if inv.get("arch") != arch:
            raise PilotError(
                f"inventario previo de arquitectura {inv.get('arch')!r} != {arch!r}")
        paths = inv.get("paths")
        if not isinstance(paths, dict):
            raise PilotError("inventario previo sin paths")
        for h, entry in paths.items():
            if isinstance(entry, dict) and isinstance(entry.get("storePath"), str):
                published[h] = entry["storePath"]

    done_outputs = {output for _v, output in done.values()}
    # Cierres construidos del plan (incluye lotes parciales).
    export_names = sorted(n for n in wanted if n in done)
    if not export_names:
        raise PilotError(
            "no hay paquetes construidos del cierre en el checkpoint")
    missing_deps: list[str] = []
    rows: list[str] = []
    for name in export_names:
        entry = wanted[name]
        version, store_path = done[name]
        if name not in drvs:
            raise PilotError(f"{name}: ausente del manifiesto reconstruido")
        expected = drvs[name]["out_path"]
        if store_path != expected:
            raise PilotError(
                f"{name}: store path del checkpoint no coincide con el "
                f"reconstruido ({store_path} != {expected})")
        if version and version != entry["version"]:
            raise PilotError(
                f"{name}: versión del checkpoint {version!r} != plan {entry['version']!r}")
        if not store_path.startswith("/") or ".." in Path(store_path).parts:
            raise PilotError(f"{name}: store path inválido {store_path!r}")
        if not store_path.startswith(store_prefix.rstrip("/") + "/"):
            raise PilotError(
                f"{name}: store path {store_path!r} fuera de {store_prefix!r}")
        if not re.fullmatch(r"[a-z0-9]{32}-.+", Path(store_path).name):
            raise PilotError(f"{name}: nombre de store path inválido {store_path!r}")
        # Cierre transitivo de dependencias disponible (checkpoint o inventario).
        seen: set[str] = set()
        stack = list(manifest.get(name, {}).get("depends", []))
        while stack:
            dep = stack.pop()
            if dep == name or dep in seen:
                continue
            seen.add(dep)
            dep_info = drvs.get(dep)
            if dep_info is None:
                missing_deps.append(f"{name}:{dep} (ausente del manifiesto)")
                continue
            dep_path = dep_info["out_path"]
            ok_done = dep_path in done_outputs
            ok_pub = published.get(_hash_of(dep_path)) == dep_path
            if not ok_done and not ok_pub:
                missing_deps.append(f"{name}:{dep} ({dep_path})")
            stack.extend(manifest.get(dep, {}).get("depends", []))
        rows.append(f"{name}\t{entry['version']}\t{store_path}\n")
    if missing_deps:
        raise PilotError(
            "dependencias sin store path publicado/construido: "
            + ", ".join(missing_deps[:10])
            + (f" (+{len(missing_deps) - 10} más)" if len(missing_deps) > 10 else ""))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + f".tmp.{os.getpid()}")
    tmp.write_text("".join(rows), encoding="utf-8")
    os.replace(tmp, out_path)
    return {
        "out": str(out_path),
        "source": plan.get("source", ""),
        "arch": arch,
        "snapshot": plan.get("snapshot", ""),
        "rows": len(rows),
        "names": export_names,
        "closure_total": len(wanted),
        "pending": len(wanted) - len(export_names),
        "sha256": hashlib.sha256("".join(rows).encode()).hexdigest(),
    }


def _default_nix_text() -> str:
    """Texto de receta v1 del conversor (identidad histórica de main)."""
    import importlib.util
    path = Path(__file__).resolve().with_name("termux-apt-to-nix.py")
    spec = importlib.util.spec_from_file_location("termux_apt_to_nix", path)
    if spec is None or spec.loader is None:
        raise PilotError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DEFAULT_NIX


def build_manifest(catalog_dir: Path, plan_path: Path, out_dir: Path) -> dict:
    """Manifiesto combinado del cierre (fuente + main_deps transitivos).

    Las colisiones de nombres entre la fuente y termux-main con paquetes
    distintos se resuelven calificando la clave del paquete de main
    (``termux-main/<nombre>``) y reescribiendo ``depends`` con
    ``depends_qualified`` (alineado 1:1 con ``depends``); las identidades de
    store path no cambian porque se derivan de ``pname``/versión/sha256.
    Falla cerrado ante paquete broken, ausencia de dependencia, dependencia
    calificada ambigua o divergencia con el plan (versión/sha256). No
    modifica el catálogo.
    """
    catalog_dir = Path(catalog_dir)
    plan = load_json(plan_path, "plan")
    if plan.get("schema") != 1:
        raise PilotError(f"schema de plan no soportado: {plan.get('schema')!r}")
    sid = plan.get("source")
    arch = plan.get("arch")
    if not isinstance(sid, str) or not sid or sid == "termux-main":
        raise PilotError(f"fuente de plan inválida: {sid!r}")
    if arch not in ("x86_64", "aarch64"):
        raise PilotError(f"arquitectura de plan inválida: {arch!r}")
    closure = plan.get("closure")
    main_deps = plan.get("main_deps")
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    if not isinstance(main_deps, list):
        raise PilotError("el plan no tiene lista main_deps")
    target = load_json(catalog_dir / "repos" / sid / "packages.json",
                       f"manifiesto {sid}")
    main = load_json(catalog_dir / "repos" / "termux-main" / "packages.json",
                     "manifiesto termux-main")
    combined: dict[str, dict] = {}
    for entry in closure:
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            raise PilotError("entrada de cierre sin nombre")
        pkg = target.get(name)
        if pkg is None:
            raise PilotError(f"{sid}: {name!r} ausente del manifiesto convertido")
        if pkg.get("version") != entry.get("version") \
                or pkg.get("sha256") != entry.get("sha256"):
            raise PilotError(f"{sid}: {name!r} no coincide con el plan (índice derivó)")
        if pkg.get("broken"):
            raise PilotError(f"{sid}: {name!r} está broken")
        if name in combined:
            raise PilotError(f"nombre duplicado en el cierre: {name!r}")
        combined[name] = pkg
    main_closure: dict[str, dict] = {}
    stack = [m.get("name") for m in main_deps]
    if any(not isinstance(n, str) or not n for n in stack):
        raise PilotError("main_deps con entrada sin nombre")
    while stack:
        name = stack.pop()
        if name in main_closure:
            continue
        pkg = main.get(name)
        if pkg is None:
            raise PilotError(f"termux-main: dependencia ausente {name!r}")
        if pkg.get("broken"):
            raise PilotError(f"termux-main: dependencia broken {name!r}")
        main_closure[name] = pkg
        for dep in pkg.get("depends", []):
            if dep != name and dep not in main_closure:
                stack.append(dep)
    collisions: set[str] = set()
    owners: dict[str, str] = {name: sid for name in combined}
    for name, pkg in sorted(main_closure.items()):
        if name in combined:
            cur = combined[name]
            if (cur.get("version"), cur.get("sha256"), cur.get("url")) == \
                    (pkg.get("version"), pkg.get("sha256"), pkg.get("url")):
                continue
            # Paquete distinto con el mismo nombre: la fuente conserva la
            # clave sin calificar y main viaja como termux-main/<nombre>.
            collisions.add(name)
            key = f"termux-main/{name}"
            if key in combined:
                raise PilotError(f"clave calificada duplicada: {key!r}")
            combined[key] = pkg
            owners[key] = "termux-main"
            continue
        combined[name] = pkg
        owners[name] = "termux-main"

    def qualified_key(qrepo: str, name: str, owner: str) -> str:
        if qrepo == sid:
            return name
        if qrepo == "termux-main":
            return f"termux-main/{name}" if name in collisions else name
        raise PilotError(
            f"{owner}: dependencia calificada de repo no permitido: {qrepo}/{name}")

    # Reescribe depends con depends_qualified para que apunten a las claves
    # calificadas cuando corresponda. Sin depends_qualified solo se admite
    # si ninguna dependencia colisiona (compatibilidad con fixtures viejos).
    for key, pkg in combined.items():
        owner = owners[key]
        deps = list(pkg.get("depends") or [])
        dq = pkg.get("depends_qualified")
        if dq is None:
            if any(dep in collisions for dep in deps):
                raise PilotError(
                    f"{key}: colisión de nombres sin depends_qualified "
                    "para desambiguar")
            pkg["depends"] = deps
            continue
        if not isinstance(dq, list) or len(dq) != len(deps):
            raise PilotError(
                f"{key}: depends_qualified desalineado con depends")
        new_deps: list[str] = []
        for dep, qdep in zip(deps, dq):
            if not isinstance(dep, str) or not isinstance(qdep, str) \
                    or "/" not in qdep:
                raise PilotError(
                    f"{key}: dependencia calificada inválida {qdep!r}")
            qrepo, qname = qdep.split("/", 1)
            if not qrepo or qname != dep:
                raise PilotError(
                    f"{key}: depends_qualified {qdep!r} no corresponde a {dep!r}")
            new_deps.append(qualified_key(qrepo, dep, key))
        pkg["depends"] = new_deps

    for m in main_deps:
        name = m.get("name")
        key = f"termux-main/{name}" if name in collisions else name
        cur = combined.get(key)
        if cur is None or cur.get("version") != m.get("version") \
                or cur.get("sha256") != m.get("sha256"):
            raise PilotError(f"termux-main/{name}: no coincide con el plan")
    for name, pkg in combined.items():
        for dep in pkg.get("depends", []):
            if dep == name:
                continue
            if dep not in combined:
                raise PilotError(
                    f"{name}: dependencia {dep!r} ausente del manifiesto piloto")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_text = json.dumps(combined, indent=2, sort_keys=True) + "\n"
    tmp = out_dir / f".packages.json.tmp.{os.getpid()}"
    tmp.write_text(manifest_text, encoding="utf-8")
    os.replace(tmp, out_dir / "packages.json")
    tmp_nix = out_dir / f".default.nix.tmp.{os.getpid()}"
    tmp_nix.write_text(_default_nix_text(), encoding="utf-8")
    os.replace(tmp_nix, out_dir / "default.nix")
    report = {
        "schema": 1,
        "gate": plan.get("gate", ""),
        "source": sid,
        "arch": arch,
        "snapshot": plan.get("snapshot", ""),
        "closure": len(closure),
        "main_deps": len(main_deps),
        "main_closure": len(main_closure),
        "collisions": sorted(collisions),
        "total": len(combined),
        "recipe_version": 1,
        "sha256": hashlib.sha256(manifest_text.encode()).hexdigest(),
    }
    (out_dir / "manifest-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def extract_paths(plan_path: Path, done_file: Path, out_path: Path) -> dict:
    """Extrae paths del cierre desde el checkpoint de build-catalog.sh."""
    plan = load_json(plan_path, "plan")
    if plan.get("schema") != 1:
        raise PilotError(f"schema de plan no soportado: {plan.get('schema')!r}")
    arch = plan.get("arch")
    closure = plan.get("closure")
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    wanted = {c["name"]: c["version"] for c in closure}
    if len(wanted) != len(closure):
        raise PilotError("el plan contiene nombres duplicados en el cierre")
    found: dict[str, tuple[str, str]] = {}
    try:
        lines = Path(done_file).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PilotError(f"no se pudo leer el checkpoint {done_file}: {exc}") from exc
    for lineno, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise PilotError(f"{done_file}:{lineno}: formato incompleto")
        name, output, row_arch = parts[0], parts[1], parts[2]
        if name not in wanted:
            continue
        if row_arch != arch:
            continue
        version = parts[3] if len(parts) > 3 and parts[3] else wanted[name]
        if version != wanted[name]:
            raise PilotError(
                f"{name}: versión del checkpoint {version!r} != plan {wanted[name]!r}")
        if name in found:
            raise PilotError(f"{name}: duplicado en el checkpoint")
        found[name] = (version, output)
    missing = sorted(set(wanted) - set(found))
    if missing:
        raise PilotError(f"faltan paths construidos para: {', '.join(missing)}")
    rows = [f"{name}\t{found[name][0]}\t{found[name][1]}\n"
            for name in sorted(found)]
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + f".tmp.{os.getpid()}")
    tmp.write_text("".join(rows), encoding="utf-8")
    os.replace(tmp, out_path)
    return {
        "out": str(out_path),
        "source": plan.get("source", ""),
        "arch": arch,
        "rows": len(rows),
        "sha256": hashlib.sha256("".join(rows).encode()).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--pilots", default=str(DEFAULT_PILOTS))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="resuelve el cierre de un gate")
    p.add_argument("--catalog-dir", required=True, type=Path)
    p.add_argument("--gate", required=True)
    p.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    p.add_argument("--out", type=Path)
    p.add_argument("--json", action="store_true")
    p.add_argument("--full", action="store_true",
                   help="semillas = todo el repo convertido (infra general, no solo gate)")
    p.add_argument("--partial", action="store_true",
                   help="aislar paquetes corruptos/broken y su cierre inverso (TUR)")

    p = sub.add_parser("coverage", help="informe de cobertura exacta por fuente")
    p.add_argument("--catalog-dir", required=True, type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("export-tsv", help="genera catalog-<arch>.tsv por fuente")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--paths", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--store-prefix", default=DEFAULT_STORE)
    p.add_argument("--verify-dir", type=Path)
    p.add_argument("--allow-extra", action="store_true")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("export-catalog",
                       help="catálogo acumulado desde checkpoint (lotes parciales)")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--done-file", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--inventory", type=Path,
                   help="inventario firmado previo (paths ya publicados)")
    p.add_argument("--store-prefix", default=DEFAULT_STORE)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("manifest", help="manifiesto combinado para build-catalog")
    p.add_argument("--catalog-dir", required=True, type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--out-dir", required=True, type=Path)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("paths", help="paths del cierre desde el checkpoint")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--done-file", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            if args.full:
                spec = load_gate(Path(args.pilots), args.gate)
                seeds = full_seeds_for_source(Path(args.pilots),
                                              spec["source"],
                                              args.catalog_dir, args.arch)
                plan = build_plan(Path(args.config), Path(args.pilots),
                                  args.catalog_dir, args.gate, args.arch,
                                  seeds_override=seeds, partial=args.partial)
            else:
                plan = build_plan(Path(args.config), Path(args.pilots),
                                  args.catalog_dir, args.gate, args.arch,
                                  partial=args.partial)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                tmp = args.out.with_name(args.out.name + f".tmp.{os.getpid()}")
                tmp.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
                os.replace(tmp, args.out)
            if args.json or not args.out:
                print(json.dumps(plan, indent=2, sort_keys=True))
            else:
                print(f"plan {plan['gate']} {plan['source']} {plan['arch']}: "
                      f"{plan['counts']['repo_packages']} paquetes, "
                      f"{plan['counts']['main_deps']} deps main -> {args.out}")
            return 0
        if args.cmd == "coverage":
            rs = _load_repo_sources()
            config = rs.load_config(Path(args.config), check_keys=True)
            plan = load_json(args.plan, "plan")
            rep = coverage_report(config, plan, args.catalog_dir)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                tmp = args.out.with_name(args.out.name + f".tmp.{os.getpid()}")
                tmp.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
                os.replace(tmp, args.out)
            print(json.dumps(rep, indent=2, sort_keys=True) if args.json
                  else f"cobertura {rep['source']}/{rep['arch']}: "
                       f"upstream={rep['upstream']} convertidos={rep['converted']} "
                       f"plan={rep['plan_count']} main_deps={rep['main_deps']} "
                       f"incompatibles={len(rep['incompatible_or_corrupt'])} "
                       f"pendientes={rep['pending_count']}")
            return 0
        if args.cmd == "export-catalog":
            res = export_catalog(args.plan, args.done_file, args.out,
                                 args.manifest, args.inventory,
                                 store_prefix=args.store_prefix)
            print(json.dumps(res, indent=2, sort_keys=True) if args.json
                  else f"catálogo acumulado {res['out']}: {res['rows']} filas "
                       f"({res['pending']} pendientes del cierre) "
                       f"sha256={res['sha256'][:12]}…")
            return 0
        if args.cmd == "manifest":
            res = build_manifest(args.catalog_dir, args.plan, args.out_dir)
            print(json.dumps(res, indent=2, sort_keys=True) if args.json
                  else f"manifiesto {res['source']}/{res['arch']}: "
                       f"{res['total']} paquetes ({res['closure']} fuente + "
                       f"{res['main_closure']} main) -> {args.out_dir}")
            return 0
        if args.cmd == "paths":
            res = extract_paths(args.plan, args.done_file, args.out)
            print(json.dumps(res, indent=2, sort_keys=True) if args.json
                  else f"paths {res['source']}/{res['arch']}: {res['rows']} "
                       f"filas -> {res['out']}")
            return 0
        res = export_tsv(args.plan, args.paths, args.out,
                         store_prefix=args.store_prefix,
                         verify_dir=args.verify_dir,
                         allow_extra=args.allow_extra)
        print(json.dumps(res, indent=2, sort_keys=True) if args.json
              else f"exportado {res['out']}: {res['rows']} filas "
                   f"sha256={res['sha256'][:12]}…")
        return 0
    except PilotError as exc:
        print(f"repo-pilot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
