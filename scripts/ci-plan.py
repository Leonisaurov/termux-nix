#!/usr/bin/env python3
"""Plan de CI consumible por GitHub Actions a partir de scripts/impact.py.

No ejecuta builds: reutiliza la clasificación estática de ``impact.py``,
añade el grafo real de dependencias del overlay (``TERMUX_PKG_DEPENDS`` de
``packages/*/build.sh``), decide arquitecturas y traduce los targets a las
decisiones concretas de cada workflow (``build``, ``flake-eval``,
``catalog``, ``cache`` y validación ligera).

Reglas de arquitectura (convención):
- un cambio en un archivo de receta sin marca de arquitectura justifica las
  dos arquitecturas (``x86_64`` y ``aarch64``);
- un archivo bajo un segmento ``x86_64/``/``aarch64/`` o con sufijo/segmento
  ``.<arch>`` (p. ej. ``packages/nix/x86_64/extra.patch`` o
  ``packages/nix/0001-foo.aarch64.patch``) justifica solo esa arquitectura;
- los dependientes del overlay heredan las arquitecturas del paquete cambiado;
- un cambio de identidad de toolchain invalida todo el overlay en ambas.

Uso:
    ci-plan.py --changed-file F [--changed-file F ...] [--format json|github|summary]
    ci-plan.py --git-range BASE..HEAD [--format ...]
    ci-plan.py --manual --arch both|x86_64|aarch64 --packages "libgc nix" \
               [--eval-only true|false] [--format ...]

Salida JSON (estable):
    files, components, levels, targets, reevaluate, rebuild,
    affected_packages, architectures, package_arches, build, flake_eval,
    catalog, cache, integration, lint, reason.

Con ``--format github`` emite líneas ``key=value`` aptas para
``$GITHUB_OUTPUT`` (matrices JSON en una sola línea).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALL_ARCHS = ["x86_64", "aarch64"]
KNOWN_PACKAGES = {"libgc", "libblake3", "nix"}
TOOLCHAIN_PATHS = {
    "ci/termux-packages.rev",
    "ci/toolchain.conf",
    "scripts/toolchain-id.sh",
}


def load_impact(root: Path = ROOT):
    path = root / "scripts" / "impact.py"
    spec = importlib.util.spec_from_file_location("impact", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- grafo de dependencias del overlay ------------------------------------

_DEPENDS_RE = re.compile(
    r'TERMUX_PKG_DEPENDS=(?:"([^"]*)"|\'([^\']*)\'|([^\s#]+))', re.S)


def parse_depends(text: str) -> set[str]:
    deps: set[str] = set()
    for match in _DEPENDS_RE.finditer(text):
        value = next(g for g in match.groups() if g is not None)
        for token in re.split(r'[,\s]+', value.strip()):
            if token:
                deps.add(token)
    return deps


def load_packages(root: Path = ROOT) -> tuple[dict[str, set[str]], list[str]]:
    """Devuelve (deps por paquete del overlay, orden topológico)."""
    base = root / "packages"
    raw: dict[str, set[str]] = {}
    if base.is_dir():
        for recipe in sorted(base.glob("*/build.sh")):
            pkg = recipe.parent.name
            if pkg and not pkg.startswith("."):
                raw[pkg] = parse_depends(recipe.read_text(encoding="utf-8"))
    names = set(raw)
    deps = {p: (d & names) for p, d in raw.items()}

    # Orden topológico (dependencias antes que dependientes), determinista.
    ordered: list[str] = []
    remaining = set(names)
    while remaining:
        ready = sorted(p for p in remaining
                       if not (deps.get(p, set()) & remaining))
        if not ready:
            # Ciclo: no debería ocurrir; se añade en orden alfabético.
            ready = sorted(remaining)
        for pkg in ready:
            ordered.append(pkg)
            remaining.discard(pkg)
    return deps, ordered


def transitive_dependents(seed: set[str], deps: dict[str, set[str]]) -> set[str]:
    affected = set(seed)
    changed = True
    while changed:
        changed = False
        for pkg, pkg_deps in deps.items():
            if pkg not in affected and (pkg_deps & affected):
                affected.add(pkg)
                changed = True
    return affected


def dependency_closure(selected: set[str], deps: dict[str, set[str]]) -> set[str]:
    closure = set(selected)
    changed = True
    while changed:
        changed = False
        for pkg in list(closure):
            for dep in deps.get(pkg, set()):
                if dep not in closure:
                    closure.add(dep)
                    changed = True
    return closure


# --- arquitecturas ---------------------------------------------------------

def arch_hints(path: str) -> set[str]:
    p = path.replace("\\", "/")
    parts = [part for part in p.split("/") if part]
    found: set[str] = set()
    for arch in ALL_ARCHS:
        for part in parts:
            if part == arch or part.endswith("." + arch) or (f".{arch}." in part):
                found.add(arch)
    return found


def archs_for_files(files: list[str]) -> set[str]:
    found: set[str] = set()
    neutral = False
    for f in files:
        hints = arch_hints(f)
        if not hints:
            neutral = True
        found |= hints
    if neutral or not found:
        return set(ALL_ARCHS)
    return found


# --- plan ------------------------------------------------------------------

def _entry(arch: str, pkgs: list[str], chain: set[str], manual: bool = False) -> dict:
    others = [p for p in pkgs if p not in KNOWN_PACKAGES]
    return {
        "arch": arch,
        "packages": " ".join(pkgs),
        "want_libgc": "true" if "libgc" in chain else "false",
        "want_libblake3": "true" if "libblake3" in chain else "false",
        "want_nix": "true" if "nix" in chain else "false",
        "others": " ".join(others),
    }


def _package_files(files: list[str], pkg: str) -> list[str]:
    prefix = f"packages/{pkg}/"
    return [f for f in files if f.replace("\\", "/").startswith(prefix)]


def build_plan(files: list[str], root: Path = ROOT) -> dict:
    impact = load_impact(root)
    report = impact.report(files) if files else {
        "files": [], "components": [], "levels": [], "targets": [],
        "reevaluate": False, "rebuild": [], "notes": [],
    }
    deps, topo = load_packages(root)
    names = set(deps)

    components = set(report["components"])
    levels = set(report["levels"])
    targets = set(report["targets"])
    rebuild = [p for p in report["rebuild"] if p]

    # Paquetes propios cambiados: se restringe la arquitectura si TODOS los
    # archivos cambiados de ese paquete tienen marca de una sola arquitectura.
    affected_archs: dict[str, set[str]] = {}
    if "toolchain" in components or any(
            f.replace("\\", "/") in TOOLCHAIN_PATHS for f in files):
        components.add("toolchain")
        if "build_focalizado" not in levels:
            levels.add("build_focalizado")
        for pkg in names:
            affected_archs[pkg] = set(ALL_ARCHS)
    else:
        for pkg in rebuild:
            pkg_files = _package_files(files, pkg)
            arches = archs_for_files(pkg_files) if pkg_files else set(ALL_ARCHS)
            for dep in transitive_dependents({pkg}, deps):
                affected_archs.setdefault(dep, set()).update(arches)

    affected_packages = [p for p in topo if p in affected_archs]
    # Paquetes que impact.py marca pero el overlay no conoce (ruta inventada).
    for pkg in sorted(affected_archs):
        if pkg not in affected_packages:
            affected_packages.append(pkg)

    package_arches = {
        pkg: [a for a in ALL_ARCHS if a in arches]
        for pkg, arches in sorted(affected_archs.items())
    }
    overall_arches = [a for a in ALL_ARCHS
                      if any(a in arches for arches in affected_archs.values())]

    include: list[dict] = []
    if affected_packages:
        for arch in ALL_ARCHS:
            pkgs = [p for p in affected_packages if arch in affected_archs.get(p, set())]
            if not pkgs:
                continue
            chain = dependency_closure(set(pkgs), deps)
            include.append(_entry(arch, pkgs, chain))
    build_enabled = bool(include)

    # Flake-eval: cambios del flake/generador/flake-eval.sh o del conversor
    # (el flake se genera desde el catálogo del conversor). Sin construir
    # paquetes; ambas arquitecturas salvo marca explícita de una.
    flake_files = [
        f for f in files
        if f.replace("\\", "/") in {
            "scripts/gen-flake.py", "ci/flake-eval.sh",
            "scripts/gen-remote-flake.py", "scripts/catalog-flake-gap.py",
            "scripts/resolve-snapshot-asset.py",
            "scripts/termux-apt-to-nix.py",
            "ci/flake-commands.sh", "ci/flake-remote.sh",
            "ci/flake-remote-official.sh",
            "ci/s2-canaries.sh", "ci/cli-compat.sh",
            "scripts/classify-autonomy.py", "scripts/s2-adapt.py",
            "scripts/s2-package.py",
        } or re.match(r"^(s2/|scripts/s2-)", f.replace("\\", "/"))
        or f.startswith("flake") or f.endswith(".nix")
    ]
    flake_enabled = bool(
        "flake" in components or "flake-eval" in targets
        or "converter" in components or flake_files
    )
    flake_archs = archs_for_files(flake_files) if flake_files else set(ALL_ARCHS)
    flake_matrix = {"include": [{"arch": a} for a in ALL_ARCHS if a in flake_archs]}

    # Catálogo: los cambios de conversor/checkpoint reevalúan (check/tests),
    # nunca disparan un build masivo de paquetes del catálogo desde un push.
    catalog_recheck = bool(
        ("catalog-generator" in components or "converter" in components)
        and ("catalog:check" in targets or "eval" in levels)
    )
    catalog_validate = bool(
        "catalog:validate" in targets or catalog_recheck
        or ({"converter", "catalog-generator", "cache"} & components
            and "estatico" in levels)
    )
    catalog_action = "check" if catalog_recheck else (
        "validate" if catalog_validate else "none")

    integration = "integracion" in levels
    plan = {
        "files": files,
        "components": sorted(components),
        "levels": [l for l in impact.LEVELS if l in levels],
        "targets": sorted(targets),
        "reevaluate": bool(report["reevaluate"]),
        "rebuild": rebuild,
        "affected_packages": affected_packages,
        "dependencies": {p: sorted(deps.get(p, set())) for p in sorted(deps)},
        "architectures": overall_arches,
        "package_arches": package_arches,
        "build": {
            "enabled": build_enabled,
            "eval_only": False,
            "matrix": {"include": include},
            "affected": affected_packages,
        },
        "flake_eval": {
            "enabled": flake_enabled,
            "matrix": flake_matrix if flake_enabled else {"include": []},
        },
        "catalog": {
            "validate": catalog_validate,
            "recheck": catalog_recheck,
            "action": catalog_action,
            # Un push nunca autoriza por sí solo un build masivo del catálogo;
            # el workflow lo permite en schedule/workflow_dispatch.
            "allow_build": False,
        },
        "cache": {
            "auto": False,
            "manual_only": True,
            "level": "cache" in levels,
        },
        "integration": integration,
        "lint": "estatico" in levels,
        "reason": report["notes"],
    }
    return plan


def manual_plan(arch: str, packages: str, eval_only: bool,
                root: Path = ROOT) -> dict:
    impact = load_impact(root)
    deps, topo = load_packages(root)
    names = set(deps)
    requested = [p for p in packages.split() if p]
    if not requested:
        raise ValueError("lista de paquetes vacía")
    for pkg in requested:
        if not re.fullmatch(r"[A-Za-z0-9._+-]+", pkg):
            raise ValueError(f"nombre de paquete inválido: {pkg}")
        if pkg not in names:
            raise ValueError(f"paquete desconocido: {pkg} (no existe packages/{pkg})")
    if arch == "both":
        archs = list(ALL_ARCHS)
    elif arch in ALL_ARCHS:
        archs = [arch]
    else:
        raise ValueError(f"arquitectura no soportada: {arch}")

    chain = dependency_closure(set(requested), deps)
    # Orden de dependencia para el campo informativo packages: se conserva la
    # lista pedida por el usuario.
    include = [_entry(a, requested, chain, manual=True) for a in archs]
    plan = {
        "files": [],
        "components": ["manual"],
        "levels": ["estatico", "eval"] if eval_only else ["estatico", "build_focalizado"],
        "targets": ["build:manual"],
        "reevaluate": False,
        "rebuild": [],
        "affected_packages": [p for p in topo if p in set(requested)],
        "dependencies": {p: sorted(deps.get(p, set())) for p in sorted(deps)},
        "architectures": archs,
        "package_arches": {p: archs for p in requested},
        "build": {
            "enabled": True,
            "eval_only": eval_only,
            "matrix": {"include": include},
            "affected": list(requested),
        },
        "flake_eval": {"enabled": False, "matrix": {"include": []}},
        "catalog": {
            "validate": False, "recheck": False,
            "action": "none", "allow_build": False,
        },
        "cache": {"auto": False, "manual_only": True, "level": False},
        "integration": False,
        "lint": True,
        "reason": ["workflow_dispatch manual"],
    }
    return plan


def _b(value: bool) -> str:
    return "true" if value else "false"


def github_outputs(plan: dict) -> list[tuple[str, str]]:
    compact = lambda obj: json.dumps(obj, separators=(",", ":"),
                                     ensure_ascii=False)
    return [
        ("has_build", _b(bool(plan["build"]["enabled"]))),
        ("matrix", compact(plan["build"]["matrix"])),
        ("build_packages", " ".join(plan["build"]["affected"])),
        ("has_flake_eval", _b(bool(plan["flake_eval"]["enabled"]))),
        ("flake_eval_matrix", compact(plan["flake_eval"]["matrix"])),
        ("allow_catalog_build", _b(bool(plan["catalog"]["allow_build"]))),
        ("catalog_action", plan["catalog"]["action"]),
        ("catalog_validate", _b(bool(plan["catalog"]["validate"]))),
        ("catalog_recheck", _b(bool(plan["catalog"]["recheck"]))),
        ("has_integration", _b(bool(plan["integration"]))),
        ("cache_auto", _b(bool(plan["cache"]["auto"]))),
        ("levels", ",".join(plan["levels"])),
        ("targets", ",".join(plan["targets"])),
        ("components", ",".join(plan["components"])),
        ("files", " ".join(plan["files"])),
    ]


def summary(plan: dict) -> str:
    lines = [
        f"componentes: {', '.join(plan['components']) or '-'}",
        f"niveles: {', '.join(plan['levels']) or '-'}",
        f"targets: {', '.join(plan['targets']) or '-'}",
        f"paquetes afectados: {', '.join(plan['affected_packages']) or '-'}",
        f"arquitecturas: {', '.join(plan['architectures']) or '-'}",
        f"build: {plan['build']['enabled']} "
        f"({json.dumps(plan['build']['matrix'], separators=(',', ':'))})",
        f"flake-eval: {plan['flake_eval']['enabled']} "
        f"({json.dumps(plan['flake_eval']['matrix'], separators=(',', ':'))})",
        f"catálogo: action={plan['catalog']['action']} "
        f"validate={plan['catalog']['validate']} "
        f"recheck={plan['catalog']['recheck']} "
        f"allow_build={plan['catalog']['allow_build']}",
        f"cache auto: {plan['cache']['auto']} (manual_only={plan['cache']['manual_only']})",
        f"integración: {plan['integration']}",
    ]
    if plan["reason"]:
        lines.append("notas:")
        lines.extend(f"  - {n}" for n in plan["reason"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Plan de CI derivado del impacto estático por rutas.")
    ap.add_argument("--changed-file", action="extend", nargs="+", default=[],
                    metavar="F", help="ruta cambiada (repetible)")
    ap.add_argument("--git-range", metavar="BASE..HEAD",
                    help="rango de git del que tomar los archivos cambiados")
    ap.add_argument("--manual", action="store_true",
                    help="plan de workflow_dispatch (sin archivos cambiados)")
    ap.add_argument("--arch", choices=["both", *ALL_ARCHS], default="both",
                    help="arquitectura para --manual")
    ap.add_argument("--packages", default="libgc libblake3 nix",
                    help="paquetes para --manual")
    ap.add_argument("--eval-only", default="false",
                    choices=["true", "false", "1", "0"],
                    help="eval_only del workflow build")
    ap.add_argument("--format", choices=["json", "github", "summary"],
                    default="json")
    args = ap.parse_args(argv)

    try:
        if args.manual:
            if args.changed_file or args.git_range:
                ap.error("--manual no se combina con --changed-file/--git-range")
            eval_only = args.eval_only in {"true", "1"}
            plan = manual_plan(args.arch, args.packages, eval_only)
        else:
            if args.git_range and args.changed_file:
                ap.error("usa --changed-file o --git-range, no ambos")
            impact = load_impact()
            if args.git_range:
                try:
                    files = impact.git_changed_files(args.git_range)
                except Exception as exc:  # noqa: BLE001
                    print(f"error: no se pudo leer el rango de git: {exc}",
                          file=sys.stderr)
                    return 2
            else:
                files = [impact.normalize(f) for f in args.changed_file]
            if not files and not args.git_range:
                ap.error("no hay archivos cambiados: pasa --changed-file, "
                         "--git-range o --manual")
            files = list(dict.fromkeys(files))
            plan = build_plan(files)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "github":
        for key, value in github_outputs(plan):
            print(f"{key}={value}")
    elif args.format == "summary":
        print(summary(plan))
    else:
        json.dump(plan, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
