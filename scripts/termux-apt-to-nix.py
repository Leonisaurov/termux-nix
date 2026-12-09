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
import json
import re
import sys
from pathlib import Path

BASE_URL = "https://packages-cf.termux.dev/apt/termux-main"
PREFIX = "/data/data/com.termux/files/usr"


def parse_packages(path: Path) -> list[dict[str, str]]:
    packages = []
    current: dict[str, str] = {}
    for raw in path.read_text(errors="replace").splitlines():
        if not raw.strip():
            if current:
                packages.append(current)
                current = {}
            continue
        if raw[:1] in " \t" or ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        current[key] = value.strip()
    if current:
        packages.append(current)
    return packages


def parse_version(version: str) -> tuple:
    # Aproximación suficiente para elegir entre versiones del repo:
    # epoch:numeric.alpha
    epoch, _, rest = version.partition(":")
    if not rest:
        epoch, rest = "0", version
    nums = re.findall(r"\d+", rest)
    return (int(epoch or 0), *[int(n) for n in nums[:4]])


def split_dep(token: str) -> tuple[str, str | None, str | None]:
    token = token.strip()
    alt = token.split("|")
    name = alt[0].strip()
    op = ver = None
    m = re.match(r"([a-z0-9][a-z0-9+_.-]*)(?::[a-z0-9-]+)?\s*"
                 r"(?:\((<<|<=|=|>=|>>)\s*([^)]+)\))?", name)
    if m:
        name, op = m.group(1), m.group(2)
        ver = (m.group(3) or "").strip() or None
    return name, op, ver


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--seed", action="append", default=[])
    ap.add_argument("--all", action="store_true", help="seleccionar todo el catálogo")
    ap.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args()

    packages = parse_packages(args.index)
    by_name: dict[str, dict[str, str]] = {}
    provides: dict[str, list[str]] = {}
    for p in packages:
        name = p["Package"]
        if name not in by_name or parse_version(p["Version"]) > parse_version(by_name[name]["Version"]):
            by_name[name] = p
        for token in p.get("Provides", "").split(","):
            if token.strip():
                prov = split_dep(token)[0]
                provides.setdefault(prov, []).append(name)

    if not args.all and not args.seed:
        ap.error("indica --seed o --all")

    selected: dict[str, dict] = {}
    unresolved: list[str] = []
    queue = list(by_name) if args.all else list(args.seed)
    while queue:
        name = queue.pop(0)
        if name in selected:
            continue
        pkg = by_name.get(name)
        if pkg is None and name in provides:
            pkg = by_name[provides[name][0]]
        if pkg is None:
            unresolved.append(name)
            continue
        if pkg.get("Architecture") not in (args.arch, "all"):
            unresolved.append(f"{name} (arch {pkg.get('Architecture')})")
            continue
        selected[pkg["Package"]] = pkg
        for field in ("Pre-Depends", "Depends"):
            for token in pkg.get(field, "").split(","):
                dep, _, _ = split_dep(token)
                if dep and dep not in selected:
                    queue.append(dep)

    # Dependencias resueltas por nombre de paquete (alternativas: primera
    # disponible; si no, se ignora).
    def resolve(token: str) -> str | None:
        for alt in token.split("|"):
            dep, _, _ = split_dep(alt)
            if dep in selected:
                return dep
            if dep in provides:
                for candidate in provides[dep]:
                    if candidate in selected:
                        return candidate
            if dep in by_name and dep not in selected:
                # dependencia virtual del sistema (sh, libc, ...) o no resuelta
                return None
        return None

    manifest = {}
    for name, pkg in sorted(selected.items()):
        deps = []
        for field in ("Pre-Depends", "Depends"):
            for token in pkg.get(field, "").split(","):
                if not token.strip():
                    continue
                dep = resolve(token)
                if dep and dep not in deps and dep != name:
                    deps.append(dep)
        manifest[name] = {
            "pname": name,
            "version": pkg["Version"],
            "arch": pkg.get("Architecture", args.arch),
            "system": f"{args.arch}-android",
            "url": f"{BASE_URL}/{pkg['Filename']}",
            "sha256": pkg["SHA256"],
            "depends": deps,
            "provides": [split_dep(t)[0] for t in pkg.get("Provides", "").split(",") if t.strip()],
            "recommends": [split_dep(t)[0] for t in pkg.get("Recommends", "").split(",") if t.strip()],
            "conflicts": [split_dep(t)[0] for t in pkg.get("Conflicts", "").split(",") if t.strip()],
            "breaks": [split_dep(t)[0] for t in pkg.get("Breaks", "").split(",") if t.strip()],
            "replaces": [split_dep(t)[0] for t in pkg.get("Replaces", "").split(",") if t.strip()],
            "essential": pkg.get("Essential") == "yes",
        }

    cycles = find_cycles({name: p["depends"] for name, p in manifest.items()})

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "packages.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (args.out_dir / "default.nix").write_text(DEFAULT_NIX)
    report = {
        "arch": args.arch,
        "seeds": args.seed,
        "selected": len(manifest),
        "unresolved": sorted(set(unresolved)),
        "cycles": cycles,
        "packages": {k: v["version"] for k, v in sorted(manifest.items())},
    }
    if cycles:
        print("WARNING: ciclos de dependencias (Nix no puede construir ciclos):", cycles,
              file=sys.stderr)
    (args.out_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("arch", "seeds", "selected", "unresolved")}, indent=2))
    return 0


DEFAULT_NIX = f"""\
let
  prefix = "{PREFIX}";
  spec = builtins.fromJSON (builtins.readFile ./packages.json);

  importDeb = {{ pname, version, arch, system, url, sha256, depends ? [ ], ... }}:
    let
      # Nix rechaza ':' y '~' en nombres de store path (p. ej. 1:2.3, 0.13~dev).
      safeVersion = builtins.replaceStrings [ ":" "~" ] [ "_" "_" ] version;
      deb = builtins.fetchurl {{
        inherit url sha256;
        name = "termux-${{pname}}-${{safeVersion}}-${{arch}}.deb";
      }};
      depPaths = map (d: "${{built.${{d}}}}") depends;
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


if __name__ == "__main__":
    raise SystemExit(main())
