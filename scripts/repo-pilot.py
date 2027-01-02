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


def reverse_closure_excluded(manifest: dict, bad: set[str],
                             sid: str | None = None) -> set[str]:
    """Nombres a excluir: los corruptos + lo que depende de ellos en la fuente.

    Con ``depends_qualified`` (M21) se usan las aristas cualificadas y solo
    cuentan las dependencias de la propia fuente (``sid/nombre``): aislar el
    ``zlib`` de TUR no arrastra a los paquetes que usan el ``zlib`` de
    termux-main. Sin ``depends_qualified`` (o sin ``sid``) se conserva la
    semántica histórica sobre ``depends``.
    """
    excluded = set(bad)
    changed = True
    while changed:
        changed = False
        for name, pkg in manifest.items():
            if name in excluded or not isinstance(pkg, dict):
                continue
            dq = pkg.get("depends_qualified")
            if isinstance(dq, list) and sid is not None:
                prefix = f"{sid}/"
                deps = [q[len(prefix):] for q in dq
                        if isinstance(q, str) and q.startswith(prefix)]
            else:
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
        "repo_deps": len(plan.get("repo_deps", [])),
        "cross_sources": sorted({
            e.get("repo") for e in plan.get("repo_deps", [])
            if isinstance(e, dict) and e.get("repo")
        }),
        "excluded_reverse_closure": excluded,
        "incompatible_or_corrupt": bad,
        "pending": pending,
        "pending_count": len(pending),
    }


def _plan_entry(pkg: dict, repo: str, name: str, src: dict) -> dict:
    return {
        "qualified": f"{repo}/{name}",
        "repo": repo,
        "name": name,
        "version": pkg["version"],
        "url": pkg["url"],
        "sha256": pkg["sha256"],
        "abi": pkg.get("abi", src["abi"]),
        "depends_qualified": list(pkg.get("depends_qualified") or []),
        "identity": pkg.get("identity", {}),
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
    sources_cfg = config.get("sources", {})

    def repo_cfg(repo: str) -> dict:
        if repo not in sources_cfg:
            raise PilotError(f"fuente desconocida en repos.json: {repo}")
        return sources_cfg[repo]

    def validate_repo_meta(repo: str) -> dict:
        meta = catalog.get("repos", {}).get(repo)
        if meta is None:
            raise PilotError(f"{repo}: no está en el catálogo convertido")
        if meta.get("snapshot") != _expected_snapshot(catalog_dir, repo, arch):
            raise PilotError(
                f"{repo}: snapshot del catálogo no coincide con repo.json")
        rcfg = repo_cfg(repo)
        if arch not in rcfg.get("architectures", []):
            raise PilotError(f"{repo}: arquitectura {arch} no declarada")
        if meta.get("abi") != rcfg["abi"]:
            raise PilotError(
                f"{repo}: ABI del catálogo no coincide con la config")
        return meta

    repo_meta = validate_repo_meta(sid)
    manifests: dict[str, dict] = {}

    def load_manifest(repo: str) -> dict:
        if repo in manifests:
            return manifests[repo]
        path = catalog_dir / "repos" / repo / "packages.json"
        if not path.is_file():
            if repo in (sid, "termux-main"):
                raise PilotError(
                    f"falta manifiesto {repo}; convierte con --source termux-main,{sid}")
            raise PilotError(
                f"falta manifiesto {repo}; conviértelo en el catálogo multirrepo")
        validate_repo_meta(repo)
        manifests[repo] = load_json(path, f"manifiesto {repo}")
        return manifests[repo]

    def allowed(owner: str, dep_repo: str, dep_qualified: str,
                pkg_name: str) -> None:
        ocfg = repo_cfg(owner)
        allowed_deps = ocfg.get("allowed_dependencies") or []
        if dep_repo != owner and dep_repo not in allowed_deps:
            raise PilotError(
                f"{owner}: {pkg_name!r} depende de fuente no permitida "
                f"{dep_qualified}")
        if dep_repo == owner:
            return
        dcfg = repo_cfg(dep_repo)
        if ocfg.get("abi") != dcfg.get("abi"):
            dep_name = dep_qualified.split("/", 1)[1]
            allow = ocfg.get("cross_abi_allowlist") or []
            if ocfg.get("cross_abi_policy") != "allowlist" \
                    or dep_name not in allow:
                raise PilotError(
                    f"{owner}: {pkg_name!r} depende de {dep_qualified} con "
                    "ABI cruzada no permitida")

    target = load_manifest(sid)
    main = load_manifest("termux-main")
    seeds = list(seeds_override) if seeds_override is not None else list(spec["seeds"])
    # Modo parcial (TUR resistente a errores parciales): se aíslan los
    # paquetes corruptos/broken del índice (p. ej. agg con SHA256 discrepante
    # detectado en prefetch) junto con su cierre inverso cualificado, sin
    # bloquear los independientes con procedencia y hashes correctos. El
    # rechazo criptográfico se mantiene: jamás se sustituye un hash a mano.
    excluded: set[str] = set()
    broken_seeds: list[str] = []
    if partial:
        bad = {n for n, p in target.items()
               if isinstance(p, dict) and p.get("broken")}
        bad |= known_bad_names(spec, target)
        if bad:
            excluded = reverse_closure_excluded(target, bad, sid)
            broken_seeds = sorted(n for n in seeds if n in excluded) or sorted(bad)
            seeds = [s for s in seeds if s not in excluded]
            if not seeds:
                raise PilotError(
                    f"{sid}: modo parcial sin semillas sanas tras aislar "
                    f"{', '.join(sorted(bad))}")

        def reaches_broken_cross_source(seed: str) -> bool:
            """Whether a seed's reachable closure enters a broken other repo.

            Partial isolation is rooted at the gate's seed boundary. A broken
            package in a permitted dependency source must reject every seed
            whose transitive closure reaches it, while leaving unrelated gate
            seeds available for planning. This also catches a path that
            crosses back into the target source at a package already excluded
            above.
            """
            pending = [(sid, seed)]
            seen: set[str] = set()
            while pending:
                repo, name = pending.pop()
                qualified = f"{repo}/{name}"
                if qualified in seen:
                    continue
                seen.add(qualified)
                if repo == sid and name in excluded:
                    return True
                if repo == "termux-main":
                    continue
                manifest = target if repo == sid else load_manifest(repo)
                pkg = manifest.get(name)
                if pkg is None:
                    # Preserve the regular planner's precise missing-package
                    # failure rather than classifying it as partial damage.
                    continue
                if pkg.get("broken"):
                    return repo != sid
                for dep in pkg.get("depends_qualified") or []:
                    d_repo, d_name = split_qualified(dep)
                    if d_repo == "termux-main":
                        continue
                    allowed(repo, d_repo, dep, name)
                    pending.append((d_repo, d_name))
            return False

        if partial:
            cross_broken_seeds = sorted(
                seed for seed in seeds if reaches_broken_cross_source(seed))
            if cross_broken_seeds:
                excluded.update(cross_broken_seeds)
                broken_seeds = sorted(set(broken_seeds) | set(cross_broken_seeds))
                seeds = [seed for seed in seeds if seed not in cross_broken_seeds]
                if not seeds:
                    raise PilotError(
                        f"{sid}: modo parcial sin semillas sanas tras aislar "
                        f"cierre cruzado broken de "
                        f"{', '.join(cross_broken_seeds)}")
    closure: dict[str, dict] = {}
    main_deps: dict[str, dict] = {}
    repo_deps: dict[str, dict] = {}
    queue: list[tuple[str, str]] = []
    for seed in seeds:
        if seed not in target:
            raise PilotError(f"{sid}: semilla {seed!r} no está en la fuente")
        queue.append((sid, seed))

    def add_main_dep(owner: str, pkg_name: str, dep_qualified: str,
                     dep_name: str) -> None:
        if dep_name not in main:
            if owner == sid:
                raise PilotError(
                    f"{sid}: {pkg_name!r} depende de termux-main/{dep_name} "
                    "ausente del índice main")
            raise PilotError(f"termux-main: dependencia ausente {dep_name!r}")
        m = main[dep_name]
        if m.get("broken"):
            raise PilotError(f"termux-main: dependencia {dep_name!r} broken")
        allowed(owner, "termux-main", dep_qualified, pkg_name)
        main_deps[dep_name] = {
            "name": dep_name,
            "version": m["version"],
            "url": m["url"],
            "sha256": m["sha256"],
        }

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
                continue
            if qualified in closure:
                continue
            closure[qualified] = _plan_entry(pkg, sid, name, src)
            for dep in pkg.get("depends_qualified") or []:
                d_repo, d_name = split_qualified(dep)
                if d_repo == sid:
                    queue.append((d_repo, d_name))
                elif d_repo == "termux-main":
                    add_main_dep(sid, name, dep, d_name)
                else:
                    allowed(sid, d_repo, dep, name)
                    queue.append((d_repo, d_name))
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
            if qualified in repo_deps:
                continue
            rcfg = repo_cfg(repo)
            rman = load_manifest(repo)
            pkg = rman.get(name)
            if pkg is None:
                raise PilotError(f"{repo}: dependencia ausente {name!r}")
            if pkg.get("broken"):
                reasons = "; ".join(pkg.get("broken_reasons") or []) or "broken"
                raise PilotError(f"{repo}: paquete {name!r} broken: {reasons}")
            repo_deps[qualified] = _plan_entry(pkg, repo, name, rcfg)
            for dep in pkg.get("depends_qualified") or []:
                d_repo, d_name = split_qualified(dep)
                if d_repo == repo:
                    queue.append((d_repo, d_name))
                elif d_repo == "termux-main":
                    add_main_dep(repo, name, dep, d_name)
                elif d_repo == sid:
                    allowed(repo, sid, dep, name)
                    queue.append((sid, d_name))
                else:
                    allowed(repo, d_repo, dep, name)
                    queue.append((d_repo, d_name))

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
        "repo_deps": [repo_deps[k] for k in sorted(repo_deps)],
        "cross_sources": sorted({e["repo"] for e in repo_deps.values()}),
        "excluded": sorted(excluded),
        "broken_seeds": broken_seeds,
        "partial": bool(partial),
        "counts": {
            "seeds": len(seeds),
            "repo_packages": len(closure),
            "main_deps": len(main_deps),
            "repo_deps": len(repo_deps),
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
                   store_prefix: str = DEFAULT_STORE,
                   toolchain_manifest: Path | None = None) -> dict:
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

    gen = _load_gen_flake()
    toolchain = None
    if gen._manifest_has_v4(manifest):
        tc_path = toolchain_manifest
        if tc_path is None:
            sibling = Path(manifest_path).parent / "recipe-v4-toolchain.json"
            if sibling.is_file():
                tc_path = sibling
        if tc_path is None:
            raise PilotError(
                "manifiesto Recipe v4 sin --toolchain-manifest ni "
                "recipe-v4-toolchain.json junto al manifiesto")
        toolchain = gen.load_recipe_v4_toolchain(tc_path, f"{arch}-android")
    try:
        drvs = gen.reconstruct(manifest, f"{arch}-android",
                                toolchain=toolchain)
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


def _default_nix_text(recipe_version: int = 1,
                       toolchain: dict | None = None) -> str:
    """Texto de receta del conversor (v1 histórica; v2/v3/v4 opt-in)."""
    import importlib.util
    path = Path(__file__).resolve().with_name("termux-apt-to-nix.py")
    spec = importlib.util.spec_from_file_location("termux_apt_to_nix", path)
    if spec is None or spec.loader is None:
        raise PilotError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if int(recipe_version) == 4:
        if toolchain is None:
            raise PilotError(
                "recipe_version 4 requiere --toolchain-manifest")
        return mod._load_recipe_v4().default_nix_v4(toolchain)
    if int(recipe_version) == 3:
        return mod.DEFAULT_NIX_V3
    if int(recipe_version) == 2:
        return mod.DEFAULT_NIX_V2
    if int(recipe_version) == 1:
        return mod.DEFAULT_NIX
    raise PilotError(f"recipe_version no soportada: {recipe_version!r}")


def _mixed_nix_text(toolchain: dict | None = None) -> str:
    import importlib.util
    path = Path(__file__).resolve().with_name("termux-apt-to-nix.py")
    spec = importlib.util.spec_from_file_location("termux_apt_to_nix_mixed", path)
    if spec is None or spec.loader is None:
        raise PilotError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.mixed_default_nix(toolchain)


def _pkg_identity(pkg: dict) -> tuple:
    return (pkg.get("version"), pkg.get("sha256"), pkg.get("url"))


def build_manifest(catalog_dir: Path, plan_path: Path, out_dir: Path,
                    toolchain_manifest: Path | None = None) -> dict:
    """Manifiesto combinado del cierre (fuente + main_deps + repo_deps).

    Claves: los paquetes de la fuente del gate conservan siempre su nombre
    simple; los demás (termux-main y fuentes cruzadas permitidas) usan el
    nombre simple salvo que colisionen con otro paquete distinto, en cuyo
    caso viajan como ``repo/nombre``. ``depends`` se reescribe con
    ``depends_qualified`` usando el mapa (repo, nombre) -> clave; las
    identidades de store path no cambian porque se derivan de
    pname/versión/sha256. Falla cerrado ante paquete broken, ausencia de
    dependencia, dependencia calificada ambigua o divergencia con el plan
    (versión/sha256). No modifica el catálogo.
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
    repo_deps = plan.get("repo_deps", [])
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    if not isinstance(main_deps, list):
        raise PilotError("el plan no tiene lista main_deps")
    if not isinstance(repo_deps, list):
        raise PilotError("el plan no tiene lista repo_deps")
    target = load_json(catalog_dir / "repos" / sid / "packages.json",
                       f"manifiesto {sid}")
    main = load_json(catalog_dir / "repos" / "termux-main" / "packages.json",
                     "manifiesto termux-main")
    cross_manifests: dict[str, dict] = {}

    def cross_manifest(repo: str) -> dict:
        if repo not in cross_manifests:
            path = catalog_dir / "repos" / repo / "packages.json"
            if not path.is_file():
                raise PilotError(
                    f"falta manifiesto {repo}; conviértelo en el catálogo multirrepo")
            cross_manifests[repo] = load_json(path, f"manifiesto {repo}")
        return cross_manifests[repo]

    source_items: list[tuple[str, str, dict]] = []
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
        qualified = entry.get("qualified", f"{sid}/{name}")
        if qualified != f"{sid}/{name}":
            raise PilotError(f"{sid}: qualified inválido en el plan: {qualified!r}")
        source_items.append((f"{sid}/{name}", name, pkg))

    cross_items: list[tuple[str, str, str, dict]] = []
    seen_cross: set[str] = set()
    for entry in repo_deps:
        if not isinstance(entry, dict):
            raise PilotError("repo_deps con entrada inválida")
        name = entry.get("name")
        repo = entry.get("repo")
        qualified = entry.get("qualified")
        if not isinstance(repo, str) or not repo:
            if isinstance(qualified, str) and "/" in qualified:
                repo = qualified.split("/", 1)[0]
            else:
                raise PilotError("repo_deps con entrada sin repo")
        if not isinstance(name, str) or not name:
            if isinstance(qualified, str) and "/" in qualified:
                name = qualified.split("/", 1)[1]
            else:
                raise PilotError("repo_deps con entrada sin nombre")
        if repo in (sid, "termux-main"):
            raise PilotError(
                f"repo_deps no admite {repo} (va en closure/main_deps)")
        if not isinstance(qualified, str) or not qualified:
            qualified = f"{repo}/{name}"
        if qualified != f"{repo}/{name}":
            raise PilotError(
                f"repo_deps: qualified {qualified!r} no corresponde a {repo}/{name}")
        if qualified in seen_cross:
            raise PilotError(f"repo_deps: entrada duplicada {qualified!r}")
        manifest = cross_manifest(repo)
        pkg = manifest.get(name)
        if pkg is None:
            raise PilotError(f"{repo}: {name!r} ausente del manifiesto convertido")
        if pkg.get("version") != entry.get("version") \
                or pkg.get("sha256") != entry.get("sha256"):
            raise PilotError(f"{repo}: {name!r} no coincide con el plan (índice derivó)")
        if pkg.get("broken"):
            raise PilotError(f"{repo}: {name!r} está broken")
        seen_cross.add(qualified)
        cross_items.append((repo, name, qualified, pkg))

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

    # Clave simple salvo colisión entre paquetes distintos; los paquetes de
    # la fuente del gate conservan siempre su nombre simple.
    groups: dict[str, list[tuple[str, str, str, dict, bool]]] = {}
    for qualified, name, pkg in source_items:
        groups.setdefault(name, []).append(
            (sid, name, qualified, pkg, True))
    for repo, name, qualified, pkg in cross_items:
        groups.setdefault(name, []).append((repo, name, qualified, pkg, False))
    for name, pkg in main_closure.items():
        groups.setdefault(name, []).append(
            ("termux-main", name, f"termux-main/{name}", pkg, False))

    combined: dict[str, dict] = {}
    owners: dict[str, str] = {}
    key_of: dict[str, str] = {}
    collisions: set[str] = set()
    for name in sorted(groups):
        items = sorted(groups[name], key=lambda it: (not it[4], it[0], it[1]))
        identities = {_pkg_identity(it[3]) for it in items}
        if len(identities) == 1:
            key = name
            if key in combined:
                raise PilotError(f"nombre duplicado en el cierre: {name!r}")
            # El paquete de la fuente (si está) es el dueño de la clave simple.
            winner = next((it for it in items if it[4]), items[0])
            combined[key] = winner[3]
            owners[key] = winner[0]
            for it in items:
                key_of[it[2]] = key
            continue
        collisions.add(name)
        for repo, item_name, qualified, pkg, is_source in items:
            key = item_name if is_source else f"{repo}/{item_name}"
            if key in combined:
                raise PilotError(f"clave calificada duplicada: {key!r}")
            combined[key] = pkg
            owners[key] = repo
            key_of[qualified] = key

    # Reescribe depends con depends_qualified para que apunten a las claves
    # simples/calificadas. Sin depends_qualified solo se admite si ninguna
    # dependencia colisiona (compatibilidad con fixtures viejos).
    for key, pkg in combined.items():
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
            if qdep not in key_of:
                raise PilotError(
                    f"{key}: dependencia cualificada {qdep!r} no está en el cierre")
            new_deps.append(key_of[qdep])
        pkg["depends"] = new_deps

    for m in main_deps:
        name = m.get("name")
        key = key_of.get(f"termux-main/{name}")
        cur = combined.get(key) if key else None
        if cur is None or cur.get("version") != m.get("version") \
                or cur.get("sha256") != m.get("sha256"):
            raise PilotError(f"termux-main/{name}: no coincide con el plan")
    for repo, name, qualified, pkg in cross_items:
        key = key_of.get(qualified)
        cur = combined.get(key) if key else None
        entry = next((e for e in repo_deps
                      if isinstance(e, dict)
                      and (e.get("qualified") == qualified
                           or (e.get("repo") == repo and e.get("name") == name))), {})
        if cur is None or cur.get("version") != entry.get("version") \
                or cur.get("sha256") != entry.get("sha256"):
            raise PilotError(f"{qualified}: no coincide con el plan")
    for name, pkg in combined.items():
        for dep in pkg.get("depends", []):
            if dep == name:
                continue
            if dep not in combined:
                raise PilotError(
                    f"{name}: dependencia {dep!r} ausente del manifiesto piloto")
    for pkg in combined.values():
        if isinstance(pkg, dict):
            # Selección explícita por paquete: v1 queda declarado, no implícito.
            pkg.setdefault("recipe_version", 1)
    recipe_versions = sorted({int(p.get("recipe_version", 1))
                              for p in combined.values()
                              if isinstance(p, dict)})
    bad_versions = [v for v in recipe_versions if v not in (1, 2, 3, 4)]
    if bad_versions:
        raise PilotError(
            f"recipe_version no soportada: {bad_versions!r}")
    toolchain = None
    if 4 in recipe_versions:
        if toolchain_manifest is None:
            raise PilotError(
                "recipe_version 4 requiere --toolchain-manifest")
        gen = _load_gen_flake()
        toolchain = gen.load_recipe_v4_toolchain(
            Path(toolchain_manifest), f"{arch}-android")
        rv4_mod = gen._load_recipe_v4()
        try:
            for name, pkg in sorted(combined.items()):
                rv4_mod.validate_package_metadata(pkg, toolchain)
        except rv4_mod.RecipeV4Error as exc:
            raise PilotError(
                f"metadata Recipe v4 inválida en {name}: {exc}") from exc
    elif toolchain_manifest is not None:
        raise PilotError(
            "--toolchain-manifest exige paquetes recipe_version=4")
    if len(recipe_versions) == 1:
        recipe_version = recipe_versions[0]
    else:
        recipe_version = "+".join(str(v) for v in recipe_versions)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_text = json.dumps(combined, indent=2, sort_keys=True) + "\n"
    tmp = out_dir / f".packages.json.tmp.{os.getpid()}"
    tmp.write_text(manifest_text, encoding="utf-8")
    os.replace(tmp, out_dir / "packages.json")
    tmp_nix = out_dir / f".default.nix.tmp.{os.getpid()}"
    nix_text = (_default_nix_text(int(recipe_version), toolchain)
                if isinstance(recipe_version, int)
                else _mixed_nix_text(toolchain))
    tmp_nix.write_text(nix_text, encoding="utf-8")
    os.replace(tmp_nix, out_dir / "default.nix")
    tc_out = out_dir / "recipe-v4-toolchain.json"
    if toolchain is not None:
        tmp_tc = out_dir / f".recipe-v4-toolchain.tmp.{os.getpid()}"
        tmp_tc.write_text(
            json.dumps(toolchain, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        os.replace(tmp_tc, tc_out)
    elif tc_out.exists():
        tc_out.unlink()
    report = {
        "schema": 1,
        "gate": plan.get("gate", ""),
        "source": sid,
        "arch": arch,
        "snapshot": plan.get("snapshot", ""),
        "closure": len(closure),
        "main_deps": len(main_deps),
        "main_closure": len(main_closure),
        "repo_deps": len(cross_items),
        "cross_sources": sorted({it[0] for it in cross_items}),
        "collisions": sorted(collisions),
        "total": len(combined),
        "recipe_version": recipe_version,
        "recipe_versions": recipe_versions,
        "toolchainId": toolchain["toolchainId"] if toolchain else "",
        "toolchainDigest": toolchain["toolchainDigest"] if toolchain else "",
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


def load_catalog_rows(path: Path, what: str) -> dict[str, tuple[str, str]]:
    """Carga fail-closed un catalog-<arch>.tsv (nombre, versión, store path)."""
    rows: dict[str, tuple[str, str]] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PilotError(f"no se pudo leer {what} {path}: {exc}") from exc
    for lineno, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3 or not all(parts[:3]):
            raise PilotError(f"{what}:{lineno}: formato incompleto")
        name, version, store_path = parts[0], parts[1], parts[2]
        if name in rows:
            raise PilotError(f"{what}:{lineno}: duplicado {name!r}")
        if not store_path.startswith("/") or ".." in Path(store_path).parts:
            raise PilotError(f"{what}:{lineno}: store path inválido {store_path!r}")
        rows[name] = (version, store_path)
    return rows


# 404/410 sin confirmar puede ser indisponibilidad temporal de Releases: no
# debe autorizar a retirar un nombre del catálogo previo. Solo una falta
# confirmada (sufijo -confirmed) o un permanente duro (hash/local) lo hace.
_REVERIFIABLE_PERMANENT = ("permanent:http-404", "permanent:http-410")


def load_permanent_failed(path: Path) -> set[str]:
    """Nombres con falta permanente confirmada en catalog-failed-<arch>.tsv."""
    names: set[str] = set()
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PilotError(f"no se pudo leer fallidos {path}: {exc}") from exc
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0].strip():
            continue
        klass = parts[3].strip()
        if klass.startswith("permanent:") \
                and klass not in _REVERIFIABLE_PERMANENT:
            names.add(parts[0].strip())
    return names


def catalog_transition(plan_path: Path, previous_catalog: Path | None,
                       new_catalog: Path,
                       previous_inventory: Path | None = None,
                       new_failed: Path | None = None) -> dict:
    """Decide si publicar el catálogo nuevo o conservar el firmado anterior.

    Durante una transición de snapshot, un lote parcial no puede quitar del
    catálogo público nombres del cierre que ya estaban publicados en la
    versión firmada anterior. En ese caso se conserva el snapshot anterior
    (catálogo + flake firmados) hasta que el nuevo cubra todos esos nombres;
    si no hay catálogo previo, el primer catálogo parcial sí se publica. Los
    nombres que ya fallaron de forma permanente en el snapshot nuevo no
    bloquean la transición (no se puede servir su versión nueva y conservar
    el snapshot viejo indefinidamente dejaría sin publicar el resto).
    """
    plan = load_json(Path(plan_path), "plan")
    if plan.get("schema") != 1:
        raise PilotError(f"schema de plan no soportado: {plan.get('schema')!r}")
    closure = plan.get("closure")
    if not isinstance(closure, list) or not closure:
        raise PilotError("el plan no tiene cierre de paquetes")
    closure_names = {c.get("name") for c in closure
                     if isinstance(c, dict) and isinstance(c.get("name"), str)}
    if len(closure_names) != len(closure):
        raise PilotError("el plan contiene entradas de cierre inválidas o duplicadas")
    new_rows = load_catalog_rows(Path(new_catalog), "catálogo nuevo")
    permanent = (load_permanent_failed(new_failed)
                 if new_failed is not None and Path(new_failed).is_file()
                 else set())
    missing: list[str] = []
    failed_permanent_missing: list[str] = []
    preserved_backed = 0
    if previous_catalog is not None and Path(previous_catalog).is_file():
        prev_rows = load_catalog_rows(Path(previous_catalog), "catálogo previo")
        raw_missing = sorted((set(prev_rows) & closure_names) - set(new_rows))
        failed_permanent_missing = [n for n in raw_missing if n in permanent]
        missing = [n for n in raw_missing if n not in permanent]
        if missing and previous_inventory is not None:
            inv = load_json(Path(previous_inventory), "inventario previo")
            arch = plan.get("arch")
            if arch and inv.get("arch") and inv.get("arch") != arch:
                raise PilotError(
                    f"inventario previo de arquitectura {inv.get('arch')!r} != {arch!r}")
            paths = inv.get("paths")
            if not isinstance(paths, dict):
                raise PilotError("inventario previo sin paths")
            for name in missing:
                store_path = prev_rows[name][1]
                h = _hash_of(store_path)
                entry = paths.get(h)
                if not isinstance(entry, dict) or entry.get("storePath") != store_path:
                    raise PilotError(
                        f"catálogo previo no respaldado por inventario: "
                        f"{name} ({store_path})")
                preserved_backed += 1
        action = "preserve" if missing else "publish"
        previous_present = True
        prev_count = len(prev_rows)
    else:
        action = "publish"
        previous_present = False
        prev_count = 0
    changed = True
    if previous_present:
        prev_rows_final = load_catalog_rows(
            Path(previous_catalog), "catálogo previo")
        changed = prev_rows_final != new_rows
    return {
        "action": action,
        "missing_from_new": missing,
        "failed_permanent_missing": failed_permanent_missing,
        "previous_catalog_present": previous_present,
        "previous_rows": prev_count,
        "new_rows": len(new_rows),
        "changed": changed,
        "preserved_backed": preserved_backed,
        "closure_total": len(closure_names),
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
                   help="aislar paquetes broken y semillas con cierre cruzado inválido")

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
    p.add_argument("--toolchain-manifest", type=Path,
                   help="manifiesto del toolchain Recipe v4")
    p.add_argument("--inventory", type=Path,
                   help="inventario firmado previo (paths ya publicados)")
    p.add_argument("--store-prefix", default=DEFAULT_STORE)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser(
        "catalog-transition",
        help="decide publicar catálogo nuevo o conservar el firmado anterior")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--previous-catalog", type=Path)
    p.add_argument("--new-catalog", required=True, type=Path)
    p.add_argument("--previous-inventory", type=Path)
    p.add_argument("--new-failed", type=Path,
                   help="fallidos del snapshot nuevo (permanentes no bloquean)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("manifest", help="manifiesto combinado para build-catalog")
    p.add_argument("--catalog-dir", required=True, type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--out-dir", required=True, type=Path)
    p.add_argument("--toolchain-manifest", type=Path,
                   help="manifiesto del toolchain Recipe v4")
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
                                 store_prefix=args.store_prefix,
                                 toolchain_manifest=args.toolchain_manifest)
            print(json.dumps(res, indent=2, sort_keys=True) if args.json
                  else f"catálogo acumulado {res['out']}: {res['rows']} filas "
                       f"({res['pending']} pendientes del cierre) "
                       f"sha256={res['sha256'][:12]}…")
            return 0
        if args.cmd == "catalog-transition":
            res = catalog_transition(args.plan, args.previous_catalog,
                                     args.new_catalog, args.previous_inventory,
                                     args.new_failed)
            print(json.dumps(res, indent=2, sort_keys=True) if args.json
                  else f"transición de catálogo: {res['action']} "
                       f"(previas={res['previous_rows']}, nuevas={res['new_rows']}, "
                       f"faltan={len(res['missing_from_new'])})")
            return 0
        if args.cmd == "manifest":
            res = build_manifest(args.catalog_dir, args.plan, args.out_dir,
                                  toolchain_manifest=args.toolchain_manifest)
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
