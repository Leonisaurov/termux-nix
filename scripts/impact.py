#!/usr/bin/env python3
"""Grafo de impacto estático: qué validar según los archivos cambiados.

No ejecuta builds: solo clasifica rutas y, con ``--git-range``, pide a git la
lista de archivos cambiados (``git diff --name-only``). La salida es JSON con
los archivos, los componentes afectados, los niveles de validación
recomendados y los targets de CI concretos.

Uso:
    impact.py --changed-file F [--changed-file F ...]
    impact.py --git-range BASE..HEAD

Niveles (de menos a más coste; se distingue reevaluar de reconstruir):
    estatico          bash -n / py_compile / unittest (lint.yml)
    eval              evaluar el overlay o el catálogo sin construir
    cache             ejercitar la binary cache (cache/catalog)
    build_focalizado  construir solo los paquetes afectados
    integracion       bootstrap/cache/publicación de extremo a extremo
    global            validar todo el catálogo (solo cambios transversales)

Targets:
    lint, build:<pkg>, catalog:validate, catalog:check, catalog, cache,
    publish:validate, publish, bootstrap, flake-eval
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

LEVELS = ["estatico", "eval", "cache", "build_focalizado", "integracion", "global"]


class Impact:
    """Impacto de una ruta: componentes, niveles, targets y paquetes."""

    def __init__(self) -> None:
        self.components: set[str] = set()
        self.levels: set[str] = set()
        self.targets: set[str] = set()
        self.rebuild: set[str] = set()
        self.reevaluate = False
        self.notes: list[str] = []

    def add(self, components=(), levels=(), targets=(), rebuild=()):
        self.components.update(components)
        self.levels.update(levels)
        self.targets.update(targets)
        self.rebuild.update(rebuild)


def classify(path: str) -> Impact:
    """Clasifica una ruta (relativa al repo) en el grafo de impacto."""
    imp = Impact()
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]

    if p.startswith("docs/") or p.startswith("site/") or p.endswith(".md") \
            or p in {"LICENSE", "LICENSE.md"}:
        # Documentación y sitio: nada se construye.
        imp.add(components={"docs"}, levels={"estatico"})

    elif p.startswith("tests/"):
        imp.add(components={"tests"}, levels={"estatico"})

    elif p.startswith("packages/"):
        parts = p.split("/")
        pkg = parts[1] if len(parts) > 1 else ""
        # Cambiar cualquier archivo de la receta (build.sh, parches, ...)
        # invalida el build de ESE paquete; el workflow resuelve sus deps.
        imp.add(components={"recipes"}, levels={"estatico", "build_focalizado"},
                targets={f"build:{pkg}"}, rebuild={pkg})
        imp.notes.append(f"packages/{pkg}: reconstruir {pkg} (y sus dependientes)")

    elif p == "scripts/termux-apt-to-nix.py":
        # Conversor: cambia el catálogo generado (eval), no los .deb de Termux.
        imp.add(components={"converter", "catalog-generator"},
                levels={"estatico", "eval"}, targets={"catalog:check"})
        imp.reevaluate = True
        imp.notes.append("conversor: reevaluar el overlay del catálogo, sin reconstruir paquetes")

    elif p == "scripts/catalog-checkpoint.py":
        imp.add(components={"catalog-generator", "cache"},
                levels={"estatico", "eval"},
                targets={"catalog:validate", "catalog:check"})
        imp.reevaluate = True

    elif p == "scripts/build-catalog.sh":
        imp.add(components={"cache"}, levels={"estatico", "cache", "integracion"},
                targets={"catalog:validate"})

    elif p in {"scripts/cache-inventory.py", "scripts/gen-batch-nix.py",
               "scripts/prefetch-debs.py",
               "scripts/prepare-remote-inventory.sh"}:
        # Pipeline de catálogo M21 (inventario firmado, fachadas, prefetch):
        # validación estática + cache; no reconstruye paquetes de Termux.
        imp.add(components={"cache"}, levels={"estatico", "cache", "integracion"},
                targets={"catalog:validate", "cache"})

    elif p in {"scripts/repo-sources.py", "scripts/pacman_db.py",
               "scripts/multirepo-catalog.py", "scripts/repo-pilot.py",
               "sources/repos.json", "sources/pilots.json"}:
        # Fuentes declarativas y catálogo multirrepositorio: solo afecta a
        # la generación/validación del catálogo, sin construir paquetes.
        imp.add(components={"catalog-generator"}, levels={"estatico"},
                targets={"catalog:check"})

    elif p == "scripts/build-cache.sh":
        imp.add(components={"cache"}, levels={"estatico", "cache", "integracion"},
                targets={"cache"})

    elif p in {"scripts/publish-cache.sh", "scripts/cache-index.py",
               "scripts/rewrite-index-urls.py", "scripts/build-pages-tree.sh",
               "scripts/sign-metadata.sh"}:
        imp.add(components={"publish"}, levels={"estatico", "integracion"},
                targets={"publish:validate"})

    elif p in {"scripts/build-bootstrap.sh", "dev/bootstrap-e2e.sh",
               "scripts/termux-nix-bootstrap"}:
        imp.add(components={"bootstrap"}, levels={"estatico", "integracion"},
                targets={"bootstrap"})

    elif p == "scripts/nix-bootstrap-init":
        imp.add(components={"activation", "bootstrap"},
                levels={"estatico", "integracion"},
                targets={"bootstrap"})

    elif p == "scripts/termux-nix":
        # CLI del frontend: se prueba entero contra una cache real, sin
        # reconstruir el catálogo.
        imp.add(components={"frontend"}, levels={"estatico", "integracion"},
                targets={"cache"})

    elif p in {"scripts/termux-nix-activate", "scripts/profile-d-zz-termux-nix.sh"}:
        imp.add(components={"activation"}, levels={"estatico", "integracion"},
                targets={"cache"})

    elif p == "scripts/termux-link.py":
        imp.add(components={"frontend"}, levels={"estatico", "integracion"},
                targets={"cache"})

    elif p in {"scripts/gen-flake.py", "ci/flake-eval.sh",
               "scripts/gen-remote-flake.py", "scripts/catalog-flake-gap.py",
               "scripts/resolve-snapshot-asset.py"}:
        imp.add(components={"flake"}, levels={"estatico", "eval"},
                targets={"flake-eval"})
        if p == "scripts/gen-remote-flake.py":
            imp.reevaluate = True
        if p == "scripts/resolve-snapshot-asset.py":
            imp.notes.append(
                f"{p}: resuelve el Release del snapshot firmado; evalúa flake sin build")

    elif p in {"ci/flake-commands.sh", "ci/flake-remote.sh",
               "ci/flake-remote-official.sh",
               "ci/s2-canaries.sh", "ci/cli-compat.sh",
               "scripts/classify-autonomy.py", "scripts/s2-adapt.py",
               "scripts/s2-package.py"} \
            or p.startswith("scripts/s2-") or p.startswith("s2/"):
        # Evaluación ampliada del flake y del CLI: subcomandos, flake remoto,
        # compatibilidad CLI, canarios/clasificación/empaquetado S2 y
        # expresiones del frente S2. Reevaluar, sin construir paquetes ni
        # reconstruir el catálogo.
        comps = {"flake"}
        if (p.startswith("s2/") or p.startswith("scripts/s2-")
                or p in {"ci/s2-canaries.sh", "scripts/classify-autonomy.py",
                         "scripts/s2-adapt.py", "scripts/s2-package.py"}):
            comps.add("s2")
        if p == "ci/cli-compat.sh":
            comps.add("compat")
        imp.add(components=comps, levels={"estatico", "eval"},
                targets={"flake-eval"})
        imp.notes.append(
            f"{p}: evalúa flake/CLI/S2 sin construir paquetes")

    elif p.startswith("ci/android-") or p.startswith("ci/s2-") \
            or p == "ci/termux-prepare.sh":
        # Harness de AVD (Android Emulator): validación estática; los modos
        # se lanzan a mano, no disparan builds ni catálogo desde un push.
        comps = {"avd"}
        if "s2" in p:
            comps.add("s2")
        imp.add(components=comps, levels={"estatico"})
        imp.notes.append(f"{p}: harness AVD; validación estática (sin build)")

    elif p == "dev/device-validate-m13.sh":
        # Validación en teléfono físico: solo estática, sin build.
        imp.add(components={"device"}, levels={"estatico"})
        imp.notes.append(f"{p}: validación de dispositivo; sin build")

    elif p == "scripts/cache-validate.py":
        imp.add(components={"publish", "cache"},
                levels={"estatico", "integracion"},
                targets={"publish:validate", "cache"})

    elif p == "scripts/verify-termux-index.sh":
        imp.add(components={"catalog-generator"}, levels={"estatico"},
                targets={"catalog:check"})

    elif p == "scripts/audit-catalog.py":
        imp.add(components={"catalog-generator"}, levels={"estatico"},
                targets={"catalog:check"})

    elif p == "scripts/pick-verifiable-path.py":
        imp.add(components={"cache"}, levels={"estatico"}, targets={"cache"})

    elif p == "scripts/validate-deb.sh":
        imp.add(components={"recipes"}, levels={"estatico"})

    elif p in {"scripts/essential.txt", "scripts/system-seeds.txt"}:
        imp.add(components={"cache", "bootstrap"},
                levels={"estatico", "integracion"}, targets={"bootstrap"})

    elif p.startswith(".github/workflows/"):
        imp.add(components={"workflows"}, levels={"estatico"})

    elif p in {"ci/termux-packages.rev", "ci/toolchain.conf",
               "scripts/toolchain-id.sh"}:
        # Identidad de toolchain: invalida las caches de build y justifica
        # reconstruir todo el overlay en ambas arquitecturas.
        imp.add(components={"toolchain"},
                levels={"estatico", "build_focalizado"},
                targets={"build:all"})
        imp.notes.append(
            "identidad de toolchain: recompilar todo el overlay del catálogo")

    elif p.startswith("keys/"):
        # Claves: afectan a todo lo publicado; verificación global.
        imp.add(components={"publish"}, levels={"estatico", "global"},
                targets={"publish:validate"})

    elif p.startswith("nix/termuxpkgs/") \
            or p in {"scripts/termuxpkgs-bundle.sh"}:
        # Biblioteca termuxpkgs y su bundle/smoke: evaluar, no construir.
        imp.add(components={"flake", "termuxpkgs"},
                levels={"estatico", "eval"}, targets={"flake-eval"})
        imp.reevaluate = True

    elif p.startswith("flake") or p.endswith(".nix"):
        # Expresiones Nix (flake generado, overlays): evaluar, no construir.
        imp.add(components={"flake"}, levels={"estatico", "eval"},
                targets={"flake-eval"})
        imp.reevaluate = True

    else:
        imp.add(levels={"estatico"})
        imp.notes.append(f"{p}: sin regla específica, solo validación estática")

    return imp


def report(files: list[str]) -> dict:
    comps: set[str] = set()
    levels: set[str] = set()
    targets: set[str] = set()
    rebuild: set[str] = set()
    notes: list[str] = []
    reevaluate = False
    for f in files:
        imp = classify(f)
        comps |= imp.components
        levels |= imp.levels
        targets |= imp.targets
        rebuild |= imp.rebuild
        reevaluate = reevaluate or imp.reevaluate
        for note in imp.notes:
            if note not in notes:
                notes.append(note)
    if "estatico" in levels:
        # lint.yml corre en todo push/PR: es el target estático por defecto.
        targets.add("lint")
    return {
        "files": files,
        "components": sorted(comps),
        "levels": [level for level in LEVELS if level in levels],
        "targets": sorted(targets),
        "reevaluate": reevaluate,
        "rebuild": sorted(rebuild),
        "notes": notes,
    }


def git_changed_files(repo_range: str) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--name-only", repo_range],
        capture_output=True, text=True, check=True,
    )
    return [line for line in proc.stdout.splitlines() if line]


def normalize(path: str) -> str:
    if os.path.isabs(path):
        try:
            return os.path.relpath(path)
        except ValueError:  # otra unidad en Windows
            return path
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Grafo de impacto estático por rutas cambiadas (sin builds).")
    ap.add_argument("--changed-file", action="extend", nargs="+", default=[],
                    metavar="F", help="ruta cambiada (repetible o varias por flag)")
    ap.add_argument("--git-range", metavar="BASE..HEAD",
                    help="rango de git del que tomar los archivos cambiados")
    args = ap.parse_args(argv)

    if args.git_range and args.changed_file:
        ap.error("usa --changed-file o --git-range, no ambos")

    if args.git_range:
        try:
            files = git_changed_files(args.git_range)
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            print(f"error: no se pudo leer el rango de git: {exc}", file=sys.stderr)
            return 2
    else:
        files = [normalize(f) for f in args.changed_file]

    if not files:
        ap.error("no hay archivos cambiados: pasa --changed-file o --git-range")

    # Deduplica preservando el orden.
    files = list(dict.fromkeys(files))
    json.dump(report(files), sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
