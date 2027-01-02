#!/usr/bin/env python3
"""Prototipo: convertir el catálogo APT de Termux en expresiones Nix (S1).

No es todavía el conversor de producción: resuelve un cierre simple desde
semillas, genera un manifiesto JSON y un default.nix que importa cada .deb al
store preservando $PREFIX y declarando sus dependencias Termux como
referencias Nix (nix-support/termux-deps).

Uso:
    scripts/termux-apt-to-nix.py --index Packages --arch aarch64 \
        --seed hello --out-dir build/catalog
"""
from __future__ import annotations

import argparse
import functools
import json
import re
import sys
from pathlib import Path

BASE_URL = "https://packages-cf.termux.dev/apt/termux-main"
PREFIX = "/data/data/com.termux/files/usr"

# Revisión de la semántica de selección/resolución. El checkpoint usa esto
# (no el hash del archivo): subirla solo cuando cambie qué paquetes entran en
# el cierre o con qué dependencias, nunca por comentarios o tests.
# apt-semantics-3: recorrido completo de proveedores virtuales, satisfacción
# versionada de Provides, alternativas OR sin contaminar grupos sanos y
# capacidades de plataforma explícitas (solo sh/libc sin restricción).
SEMANTICS_REV = "apt-semantics-3"

# Capacidades virtuales que la plataforma Termux/Android aporta sin paquete
# del catálogo. Debe mantenerse alineada con
# sources/repos.json:system_virtual_dependencies; cualquier otro nombre
# desconocido se reporta como dependencia ausente, no como virtual.
PLATFORM_VIRTUAL_DEPENDENCIES = frozenset({"sh", "libc"})


def parse_packages(path: Path) -> list[dict[str, str]]:
    packages = []
    current: dict[str, str] = {}
    last_key = ""
    for raw in path.read_text(errors="replace").splitlines():
        if not raw.strip():
            if current:
                packages.append(current)
                current = {}
            last_key = ""
            continue
        if raw[:1] in " \t":
            # Línea de continuación (p. ej. un Depends plegado): se concatena
            # al campo anterior, no se descarta.
            if last_key:
                current[last_key] = (current[last_key] + " " + raw.strip()).strip()
            continue
        if ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        current[key.strip()] = value.strip()
        last_key = key.strip()
    if current:
        packages.append(current)
    return packages


def _order(ch: str) -> int:
    # Orden dpkg: '~' antes que todo (incluso el fin de cadena), letras por
    # su código, resto por código+256, dígitos y fin de cadena a 0.
    if ch == "~":
        return -1
    if not ch:
        return 0
    if ch.isdigit():
        return 0
    if ch.isalpha():
        return ord(ch)
    return ord(ch) + 256


def _verrevcmp(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        first_diff = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            oa = _order(a[i] if i < len(a) else "")
            ob = _order(b[j] if j < len(b) else "")
            if oa != ob:
                return -1 if oa < ob else 1
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and j < len(b) and a[i].isdigit() and b[j].isdigit():
            if not first_diff and a[i] != b[j]:
                first_diff = -1 if a[i] < b[j] else 1
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if first_diff:
            return first_diff
    return 0


def compare_versions(a: str, b: str) -> int:
    """Comparación de versiones Debian (epoch, upstream, revisión)."""
    def split(v: str) -> tuple[int, str, str]:
        epoch = 0
        if ":" in v:
            head, _, rest = v.partition(":")
            if head.isdigit():
                epoch, v = int(head), rest
        upstream, sep, revision = v.rpartition("-")
        if not sep:
            upstream, revision = v, ""
        return epoch, upstream, revision

    ea, ua, ra = split(a)
    eb, ub, rb = split(b)
    if ea != eb:
        return -1 if ea < eb else 1
    c = _verrevcmp(ua, ub)
    return c if c else _verrevcmp(ra, rb)


def version_satisfies(version: str | None, op: str | None,
                      wanted: str | None) -> bool:
    if not op or not wanted:
        return True
    if version is None or version == "":
        # Una capacidad sin versión declarada no satisface una restricción.
        return False
    c = compare_versions(version, wanted)
    # dpkg: '<' y '>' a secas son obsoletos y equivalen a '<=' y '>='.
    return {
        "<<": c < 0, "<": c <= 0,
        "<=": c <= 0,
        "=": c == 0,
        "!=": c != 0, "<>": c != 0,
        ">=": c >= 0,
        ">>": c > 0, ">": c >= 0,
    }.get(op, False)


def _text(v) -> str:
    return v.text if isinstance(v, DebVersion) else str(v)


@functools.total_ordering
class DebVersion:
    def __init__(self, text: str):
        self.text = text

    def __eq__(self, other):
        return compare_versions(self.text, _text(other)) == 0

    def __lt__(self, other):
        return compare_versions(self.text, _text(other)) < 0

    def __repr__(self):
        return f"DebVersion({self.text!r})"


def parse_version(version: str) -> DebVersion:
    return DebVersion(version)


DEP_RE = re.compile(
    r"([a-z0-9][a-z0-9+._-]*)(?::[a-z0-9-]+)?\s*"
    r"(?:\((<<|<=|=|>=|>>|<>|<|>)\s*([^)]+)\))?")


def split_dep(token: str) -> tuple[str, str | None, str | None]:
    """Primer alternativa de un token (compatibilidad histórica)."""
    token = token.strip().split("|")[0].strip()
    op = ver = None
    name = token
    m = DEP_RE.match(token)
    if m:
        name, op = m.group(1), m.group(2)
        ver = (m.group(3) or "").strip() or None
    return name, op, ver


def parse_dep_field(value: str) -> list[list[tuple[str, str | None, str | None]]]:
    """Campo de dependencias: grupos separados por ','; cada grupo es la
    lista de alternativas separadas por '|' (nombre, op, versión)."""
    groups = []
    for token in value.split(","):
        alts = []
        for alt in token.split("|"):
            if alt.strip():
                alts.append(split_dep(alt))
        if alts:
            groups.append(alts)
    return groups


def parse_versioned_field(value: str) -> list[dict]:
    """Provides/Conflicts/Breaks/Replaces conservando op y versión."""
    out = []
    for group in parse_dep_field(value):
        name, op, ver = group[0]
        out.append({"name": name, "op": op, "version": ver})
    return out


def find_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    """Devuelve ciclos simples encontrados (DFS con pila de grises)."""
    white, gray, black = 0, 1, 2
    color = {node: white for node in graph}
    stack: list[str] = []
    cycles: list[list[str]] = []

    def visit(node: str) -> None:
        color[node] = gray
        stack.append(node)
        for dep in graph.get(node, []):
            if dep not in color:
                continue
            if color[dep] == gray:
                start = stack.index(dep)
                cycles.append(stack[start:] + [dep])
            elif color[dep] == white:
                visit(dep)
        stack.pop()
        color[node] = black

    for node in graph:
        if color[node] == white:
            visit(node)
    return cycles


def break_runtime_cycle_edges(graph: dict[str, list[str]]) -> tuple[
        dict[str, list[str]], dict[str, list[str]]]:
    """Corta de forma determinista las aristas de retorno de ciclos runtime.

    Devuelve ``(kept, dropped)`` conservando el orden original de cada lista.
    Un ciclo runtime es metadato Debian válido, pero Nix no puede representar
    ``inputDrvs`` cíclicos: la arista que cierra el ciclo (destino gris en un
    DFS con raíces ordenadas) se omite del grafo de construcción Nix y se
    registra aparte. Las dependencias declaradas de runtime no se tocan.
    """
    color = {node: 0 for node in graph}
    kept: dict[str, list[str]] = {node: [] for node in graph}
    dropped: dict[str, list[str]] = {}
    for root in sorted(graph):
        if color[root] != 0:
            continue
        color[root] = 1
        stack: list[tuple[str, int]] = [(root, 0)]
        while stack:
            node, idx = stack[-1]
            deps = graph.get(node, [])
            if idx >= len(deps):
                color[node] = 2
                stack.pop()
                continue
            dep = deps[idx]
            stack[-1] = (node, idx + 1)
            if dep == node:
                dropped.setdefault(node, []).append(dep)
                continue
            if dep not in graph:
                kept[node].append(dep)
                continue
            if color[dep] == 1:
                dropped.setdefault(node, []).append(dep)
                continue
            kept[node].append(dep)
            if color[dep] == 0:
                color[dep] = 1
                stack.append((dep, 0))
    return kept, dropped


def main() -> int:
    if "--semantics-rev" in sys.argv:
        print(SEMANTICS_REV)
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--seed", action="append", default=[])
    ap.add_argument("--all", action="store_true", help="seleccionar todo el catálogo")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--recipe-version", type=int, choices=(1, 2, 3, 4), default=1,
                    help="versión de receta de extracción (1=histórica, "
                         "2=mv sin copiar, 3=mv + normalización determinista "
                         "de symlinks, 4=piloto privado con builder inmutable "
                         "del store; cambia store paths solo si se elige 2/3/4)")
    ap.add_argument("--toolchain-manifest", type=Path, default=None,
                    help="manifiesto JSON de toolchain inmutable requerido por "
                         "--recipe-version 4")
    args = ap.parse_args()
    toolchain = None
    if args.recipe_version == 4:
        if args.toolchain_manifest is None:
            ap.error("--recipe-version 4 requiere --toolchain-manifest")
        rv4 = _load_recipe_v4()
        try:
            toolchain = rv4.load_toolchain(
                args.toolchain_manifest, arch=args.arch,
                system=f"{args.arch}-android")
        except rv4.RecipeV4Error as exc:
            ap.error(f"toolchain Recipe v4 inválido: {exc}")
    elif args.toolchain_manifest is not None:
        ap.error("--toolchain-manifest solo se admite con --recipe-version 4")

    packages = parse_packages(args.index)
    by_name: dict[str, dict[str, str]] = {}
    # nombre virtual -> [(proveedor, versión del Provides o None)]
    provides: dict[str, list[tuple[str, str | None]]] = {}
    for p in packages:
        name = p["Package"]
        if name not in by_name or compare_versions(
                p["Version"], by_name[name]["Version"]) > 0:
            by_name[name] = p
        for prov in parse_versioned_field(p.get("Provides", "")):
            provides.setdefault(prov["name"], []).append((name, prov["version"]))

    if not args.all and not args.seed:
        ap.error("indica --seed o --all")

    selected: dict[str, dict] = {}
    unresolved: list[str] = []
    virtual: set[str] = set()
    missing_dependencies: list[dict] = []
    queued: set[str] = set()
    queue = list(by_name) if args.all else list(args.seed)
    queued.update(queue)

    def enqueue(cand: str) -> None:
        if cand and cand in by_name and cand not in selected and cand not in queued:
            queued.add(cand)
            queue.append(cand)

    def enqueue_all_providers(dep: str) -> None:
        # Travesía completa: todos los proveedores elegibles de la capacidad
        # entran al catálogo de trabajo; no se elige solo el primero.
        for provider, _pver in provides.get(dep, []):
            enqueue(provider)

    def satisfying_providers(dep: str, op: str | None,
                             ver: str | None) -> list[str]:
        out = []
        for provider, pver in provides.get(dep, []):
            if provider not in by_name:
                continue
            if version_satisfies(pver, op, ver):
                out.append(provider)
        return out

    while queue:
        name = queue.pop(0)
        if name in selected:
            continue
        pkg = by_name.get(name)
        if pkg is None and name in provides:
            # Semilla virtual: expandir todos los proveedores reales.
            enqueue_all_providers(name)
            continue
        if pkg is None:
            if name in PLATFORM_VIRTUAL_DEPENDENCIES:
                virtual.add(name)
            else:
                unresolved.append(f"{name} (ausente del catálogo)")
            continue
        if pkg.get("Architecture") not in (args.arch, "all"):
            unresolved.append(f"{name} (arch {pkg.get('Architecture')})")
            continue
        selected[pkg["Package"]] = pkg
        # Se encolan todas las alternativas potencialmente válidas de cada
        # grupo; para capacidades virtuales se encolan TODOS los proveedores
        # que satisfacen la restricción, sin heredar la versión del paquete.
        for field in ("Pre-Depends", "Depends"):
            for group in parse_dep_field(pkg.get(field, "")):
                for dep, op, ver in group:
                    literal = by_name.get(dep)
                    if literal is not None and version_satisfies(
                            literal["Version"], op, ver):
                        enqueue(dep)
                        continue
                    provs = satisfying_providers(dep, op, ver)
                    if provs:
                        for provider in provs:
                            enqueue(provider)
                        continue
                    # Sin candidato que satisfaga: encolar los candidatos
                    # existentes para que la resolución registre la
                    # violación/ausencia explícita (nunca inventar virtual).
                    if literal is not None:
                        enqueue(dep)
                    elif dep in provides:
                        enqueue_all_providers(dep)

    def candidates_for(dep: str) -> list[tuple[str, str | None]]:
        """[(paquete, versión a comprobar)] para un nombre real o virtual.

        Un proveedor sin versión en ``Provides`` se comprueba con ``None``
        (nunca con la versión del paquete proveedor).
        """
        out: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        if dep in selected:
            out.append((dep, selected[dep]["Version"]))
            seen.add(dep)
        for provider, pver in provides.get(dep, []):
            if provider in selected and provider not in seen:
                out.append((provider, pver))
                seen.add(provider)
        return out

    # Resolución con restricciones: se prueba cada alternativa y se exige que
    # la versión del candidato satisfaga el operador declarado. Una
    # alternativa conocida pero no seleccionada ya no aborta el grupo.
    version_violations: list[dict] = []

    def analyze_groups(name: str, pkg: dict) -> list[dict]:
        analyses: list[dict] = []
        for field in ("Pre-Depends", "Depends"):
            for group in parse_dep_field(pkg.get(field, "")):
                options: list[str] = []
                pending_violations: list[dict] = []
                missing: list[tuple[str, str | None, str | None]] = []
                for dep, op, ver in group:
                    cands = candidates_for(dep)
                    if not cands:
                        missing.append((dep, op, ver))
                        continue
                    for cand, cand_ver in cands:
                        if version_satisfies(cand_ver, op, ver):
                            if cand not in options:
                                options.append(cand)
                        else:
                            pending_violations.append({
                                "package": name, "dependency": dep, "op": op,
                                "wanted": ver, "candidate": cand,
                                "found": cand_ver,
                            })
                platform_alts = [
                    (dep, op, ver) for dep, op, ver in missing
                    if dep in PLATFORM_VIRTUAL_DEPENDENCIES]
                platform_ok = any(
                    not op and not ver for _dep, op, ver in platform_alts)
                if options:
                    kind = "options"
                elif platform_ok:
                    kind = "platform"
                elif pending_violations:
                    kind = "violation"
                else:
                    kind = "missing"
                analyses.append({
                    "options": options,
                    "violations": pending_violations,
                    "missing": missing,
                    "platform_alts": platform_alts,
                    "platform_ok": platform_ok,
                    "kind": kind,
                })
        return analyses

    package_analyses = {
        name: analyze_groups(name, pkg)
        for name, pkg in selected.items()
    }
    # Paquetes rotos por grupo no satisfacible; se propaga a quien solo tiene
    # opciones rotas para que un proveedor sano no quede tapado por el orden.
    broken_packages: set[str] = set()
    for name, analyses in package_analyses.items():
        if any(g["kind"] in ("violation", "missing") for g in analyses):
            broken_packages.add(name)
    for _round in range(max(4, len(selected) + 4)):
        changed = False
        for name, analyses in package_analyses.items():
            if name in broken_packages:
                continue
            for g in analyses:
                if g["kind"] != "options":
                    continue
                if any(opt == name or opt not in broken_packages
                       for opt in g["options"]):
                    continue
                broken_packages.add(name)
                changed = True
                break
        if not changed:
            break

    manifest = {}
    for name, pkg in sorted(selected.items()):
        deps = []
        for g in package_analyses[name]:
            kind = g["kind"]
            if kind == "options":
                chosen = next(
                    (opt for opt in g["options"]
                     if opt == name or opt not in broken_packages),
                    g["options"][0])
                if chosen and chosen not in deps and chosen != name:
                    deps.append(chosen)
            elif kind == "platform":
                for dep, op, ver in g["platform_alts"]:
                    if not op and not ver:
                        virtual.add(dep)
            elif kind == "violation":
                version_violations.extend(g["violations"])
                chosen = g["violations"][0]["candidate"]
                if chosen and chosen not in deps and chosen != name:
                    deps.append(chosen)
            elif kind == "missing":
                for dep, op, ver in g["missing"]:
                    known = dep in by_name or dep in provides
                    if dep in PLATFORM_VIRTUAL_DEPENDENCIES and (op or ver):
                        reason = ("capacidad de plataforma sin versión no "
                                  "satisface restricción")
                    elif known:
                        reason = ("dependencia conocida sin candidato "
                                  "seleccionado que satisfaga la restricción")
                    else:
                        reason = ("dependencia ausente del catálogo y no es "
                                  "capacidad de plataforma declarada")
                    missing_dependencies.append({
                        "package": name, "dependency": dep, "op": op,
                        "wanted": ver, "reason": reason,
                    })
        manifest[name] = {
            "pname": name,
            "version": pkg["Version"],
            "arch": pkg.get("Architecture", args.arch),
            "system": f"{args.arch}-android",
            "url": f"{BASE_URL}/{pkg['Filename']}",
            "sha256": pkg["SHA256"],
            "depends": deps,
            "provides": parse_versioned_field(pkg.get("Provides", "")),
            "recommends": parse_versioned_field(pkg.get("Recommends", "")),
            "conflicts": parse_versioned_field(pkg.get("Conflicts", "")),
            "breaks": parse_versioned_field(pkg.get("Breaks", "")),
            "replaces": parse_versioned_field(pkg.get("Replaces", "")),
            "essential": pkg.get("Essential") == "yes",
            "broken": False,
            # Metadatos para búsqueda/CLI (flakes). No forman parte de la
            # derivación ni de su huella: añadirlos no invalida el catálogo.
            "description": pkg.get("Description", ""),
            "homepage": pkg.get("Homepage", ""),
        }
        if args.recipe_version in (2, 3, 4):
            # Campo opt-in: ausente en el catálogo histórico v1 para no
            # alterar su manifiesto ni sus store paths. Recipe v4 añade la
            # identidad del toolchain inmutable para impedir mezclas ambiguas.
            manifest[name]["recipe_version"] = args.recipe_version
        if args.recipe_version == 4 and toolchain is not None:
            manifest[name]["toolchainId"] = toolchain["toolchainId"]
            manifest[name]["toolchainDigest"] = toolchain["toolchainDigest"]

    for bname in broken_packages:
        if bname in manifest:
            manifest[bname]["broken"] = True

    # NPS-013: los ciclos runtime son válidos como metadatos, pero Nix no
    # admite inputDrvs cíclicos. El corte determinista se registra en el
    # manifiesto solo para los paquetes afectados (los catálogos acíclicos
    # conservan bytes y derivaciones idénticas). default.nix usa
    # nixInputDepends cuando está presente.
    dep_graph = {
        name: [d for d in entry.get("depends", [])
               if d != name and d in manifest]
        for name, entry in manifest.items()
    }
    nix_kept, nix_dropped = break_runtime_cycle_edges(dep_graph)
    for name, dropped in sorted(nix_dropped.items()):
        if dropped:
            manifest[name]["nixInputDepends"] = nix_kept[name]
            manifest[name]["cycleDroppedDeps"] = dropped
    cycle_back_edges = {
        name: dropped for name, dropped in sorted(nix_dropped.items())
        if dropped
    }

    # Conflictos dentro del cierre: A declara Conflicts/Breaks sobre B (con
    # versión si aplica) y B está seleccionado -> violación registrada, no
    # silenciosa. No se elimina nadie: el operador decide en publicación.
    closure_conflicts: list[dict] = []
    for name, entry in sorted(manifest.items()):
        for kind in ("conflicts", "breaks"):
            for spec_ in entry[kind]:
                for cand, cand_ver in candidates_for(spec_["name"]):
                    if cand == name:
                        continue
                    if version_satisfies(cand_ver, spec_["op"], spec_["version"]):
                        closure_conflicts.append({
                            "package": name, "kind": kind,
                            "other": cand, "op": spec_["op"],
                            "version": spec_["version"], "found": cand_ver,
                        })

    # Ciclos: los de runtime son metadatos válidos del formato Debian y se
    # separan de los de build. La reconstrucción de derivaciones Nix no puede
    # materializar ciclos como inputDrvs; ese límite pertenece al contrato de
    # reconstrucción (Workstream D), no se confunde con un ciclo de build.
    cycles = find_cycles({name: p["depends"] for name, p in manifest.items()})
    build_graph: dict[str, list[str]] = {}
    for name, pkg in selected.items():
        edges: list[str] = []
        for field in ("Build-Depends", "Build-Depends-Indep",
                      "Build-Depends-Arch"):
            for group in parse_dep_field(pkg.get(field, "")):
                for dep, op, ver in group:
                    literal = by_name.get(dep)
                    cand = None
                    if literal is not None and literal["Package"] in selected \
                            and version_satisfies(
                                literal["Version"], op, ver):
                        cand = literal["Package"]
                    else:
                        provs = [p for p in satisfying_providers(dep, op, ver)
                                 if p in selected]
                        if provs:
                            cand = provs[0]
                    if cand and cand != name and cand not in edges:
                        edges.append(cand)
                        break
        build_graph[name] = edges
    build_cycles = find_cycles(build_graph)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "packages.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if args.recipe_version == 4:
        default_nix = _load_recipe_v4().default_nix_v4(toolchain)
        (args.out_dir / "recipe-v4-toolchain.json").write_text(
            json.dumps(toolchain, indent=2, sort_keys=True) + "\n")
    elif args.recipe_version == 3:
        default_nix = DEFAULT_NIX_V3
    elif args.recipe_version == 2:
        default_nix = DEFAULT_NIX_V2
    else:
        default_nix = DEFAULT_NIX
    (args.out_dir / "default.nix").write_text(default_nix)
    report = {
        "arch": args.arch,
        "seeds": args.seed,
        "semantics_rev": SEMANTICS_REV,
        "recipe_version": args.recipe_version,
        "selected": len(manifest),
        "unresolved": sorted(set(unresolved)),
        "virtual": sorted(virtual),
        "missing_dependencies": missing_dependencies,
        "version_violations": version_violations,
        "closure_conflicts": closure_conflicts,
        "cycles": cycles,
        "runtime_cycles": cycles,
        "build_cycles": build_cycles,
        "nix_cycle_back_edges": cycle_back_edges,
        "packages": {k: v["version"] for k, v in sorted(manifest.items())},
    }
    if toolchain is not None:
        report["toolchainId"] = toolchain["toolchainId"]
        report["toolchainDigest"] = toolchain["toolchainDigest"]
    if version_violations:
        print(f"WARNING: {len(version_violations)} restricciones de versión "
              "no satisfechas en el cierre", file=sys.stderr)
    if closure_conflicts:
        print(f"WARNING: {len(closure_conflicts)} conflictos dentro del "
              "cierre seleccionado", file=sys.stderr)
    if cycles:
        print("WARNING: ciclos de dependencias de runtime (metadatos Debian "
              "válidos; la reconstrucción Nix de derivaciones debe resolver "
              "este límite de Workstream D):", cycles, file=sys.stderr)
    if build_cycles:
        print("WARNING: ciclos de dependencias de build (inválidos para "
              "reconstrucción):", build_cycles, file=sys.stderr)
    (args.out_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("arch", "seeds", "selected", "unresolved")}, indent=2))
    return 0


DEFAULT_NIX = f"""\
let
  prefix = "{PREFIX}";
  spec = builtins.fromJSON (builtins.readFile ./packages.json);

  importDeb = {{ pname, version, arch, system, url, sha256, depends ? [ ], nixInputDepends ? null, ... }}:
    let
      # Nix rechaza ':' y '~' en nombres de store path (p. ej. 1:2.3, 0.13~dev).
      safeVersion = builtins.replaceStrings [ ":" "~" ] [ "_" "_" ] version;
      deb = builtins.fetchurl {{
        inherit url sha256;
        name = "termux-${{pname}}-${{safeVersion}}-${{arch}}.deb";
      }};
      # NPS-013: depends conserva el grafo runtime completo; los inputDrvs
      # Nix usan nixInputDepends (acíclico) cuando el conversor cortó aristas
      # de un ciclo runtime válido.
      effectiveDepends = if nixInputDepends != null then nixInputDepends else depends;
      depPaths = map (d: "${{built.${{d}}}}") effectiveDepends;
    in
    derivation {{
      name = "termux-${{pname}}-${{safeVersion}}-${{arch}}";
      inherit system;
      PATH = "${{prefix}}/bin";
      builder = "${{prefix}}/bin/bash";
      args = [
        "-c"
        ''
          set -e
          mkdir -p $out
          ${{prefix}}/bin/dpkg-deb -x ${{deb}} $out/.deb
          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then
            cp -a $out/.deb/data/data/com.termux/files/usr/. $out/
            rm -rf $out/.deb/data/data/com.termux/files/usr
          fi
          if [ -n "$(find $out/.deb -mindepth 1 ! -type d -print -quit 2>/dev/null)" ]; then
            echo "ERROR: payload fuera de ${{prefix}}:" >&2
            find $out/.deb -mindepth 1 ! -type d | head -50 >&2
            exit 1
          fi
          rm -rf $out/.deb
          mkdir -p $out/nix-support/control
          ${{prefix}}/bin/dpkg-deb -e ${{deb}} $out/nix-support/control
          printf 'pkg=%s\\nversion=%s\\narch=%s\\nurl=%s\\nsha256=%s\\n' \\
            ${{pname}} ${{version}} ${{arch}} ${{url}} ${{sha256}} > $out/nix-support/termux-meta
          printf '%s\\n' ${{builtins.concatStringsSep " " depPaths}} > $out/nix-support/termux-deps
        ''
      ];
    }};

  built = builtins.mapAttrs (name: p: importDeb p) spec;
in
built
"""


# Receta v2 (opt-in): extrae el .deb en $out/.deb y MUEVE (rename en el mismo
# filesystem) las entradas del prefijo a $out en vez de copiarlas con cp -a;
# así no se duplica la escritura del payload. Cambia el texto del builder y
# por tanto el store path, por eso v1 sigue siendo el default histórico y v2
# solo se usa en catálogos nuevos/explícitos (nunca se reescribe main).
DEFAULT_NIX_V2 = DEFAULT_NIX.replace(
    """          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then
            cp -a $out/.deb/data/data/com.termux/files/usr/. $out/
            rm -rf $out/.deb/data/data/com.termux/files/usr
          fi""",
    """          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then
            find $out/.deb/data/data/com.termux/files/usr -mindepth 1 \\
              -maxdepth 1 -exec mv -t $out -- {} +
          fi""")
assert DEFAULT_NIX_V2 != DEFAULT_NIX

# Receta v3 (opt-in): v2 + bloque determinista de normalización de symlinks
# (ver scripts/termux-recipe-v3.py). El texto del builder cambia, por lo que
# ningún NAR/store path histórico v1/v2 se altera.
def _load_recipe_v3():
    import importlib.util
    path = Path(__file__).resolve().with_name("termux-recipe-v3.py")
    spec = importlib.util.spec_from_file_location("termux_recipe_v3", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_recipe_v4():
    import importlib.util
    path = Path(__file__).resolve().with_name("termux-recipe-v4.py")
    spec = importlib.util.spec_from_file_location("termux_recipe_v4", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_V3_CONTROL_LINE = (
    "          ${prefix}/bin/dpkg-deb -e ${deb} $out/nix-support/control")
_V3_NORM = _load_recipe_v3().normalization_block(PREFIX, 10)
assert _V3_CONTROL_LINE in DEFAULT_NIX_V2
DEFAULT_NIX_V3 = DEFAULT_NIX_V2.replace(
    _V3_CONTROL_LINE,
    _V3_CONTROL_LINE + "\n" + _V3_NORM,
    1)
assert DEFAULT_NIX_V3 != DEFAULT_NIX_V2


def mixed_default_nix(toolchain: dict | None = None) -> str:
    """default.nix que elige la receta por paquete (p. ej. v1 + v3 opt-in).

    Cada función importDebV* conserva byte a byte el builder de su receta,
    de modo que gen-flake.py reconstruye el mismo drv/outPath que Nix
    instancia al construir el manifiesto combinado. Recipe v4 solo se añade
    si se entrega explícitamente su ``toolchain`` (el piloto privado no es
    el default global).
    """
    templates = {1: DEFAULT_NIX, 2: DEFAULT_NIX_V2, 3: DEFAULT_NIX_V3}
    if toolchain is not None:
        templates[4] = _load_recipe_v4().default_nix_v4(toolchain)
    head_source = templates.get(4, DEFAULT_NIX)
    head, _ = head_source.split("  importDeb = {", 1)
    blocks = []
    for ver in sorted(templates):
        tmpl = templates[ver]
        start = tmpl.index("  importDeb = {")
        end = tmpl.index("\n  built = ", start)
        block = tmpl[start:end]
        block = block.replace("  importDeb = {",
                              f"  importDebV{ver} = {{", 1)
        blocks.append(block)
    choose = (
        "  built = builtins.mapAttrs (name: p:\n"
        "    let rv = p.recipe_version or 1; in\n"
        "    if rv == 4 then importDebV4 p\n"
        "    else if rv == 3 then importDebV3 p\n"
        "    else if rv == 2 then importDebV2 p\n"
        "    else if rv == 1 then importDebV1 p\n"
        '    else throw "recipe_version desconocida: ${toString rv}") spec;\n'
        "in\nbuilt\n") if toolchain is not None else (
        "  built = builtins.mapAttrs (name: p:\n"
        "    let rv = p.recipe_version or 1; in\n"
        "    if rv == 3 then importDebV3 p\n"
        "    else if rv == 2 then importDebV2 p\n"
        "    else if rv == 1 then importDebV1 p\n"
        '    else throw "recipe_version desconocida: ${toString rv}") spec;\n'
        "in\nbuilt\n")
    return head + "\n\n".join(blocks) + "\n" + choose


if __name__ == "__main__":
    raise SystemExit(main())
