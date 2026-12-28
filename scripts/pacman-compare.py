#!/usr/bin/env python3
"""Comparación reproducible APT vs Pacman y propuesta de importación selectiva.

Consume índices ya descargados y verificados por ``repo-sources.py fetch``
(no hace red): compara las fuentes Debian de Termux/TUR con sus espejos
Pacman por componente (main/x11/root/glibc/tur) y en la unión:

  * nombres exclusivos de cada formato,
  * movimientos de componente,
  * diferencias de versión separando diferencias puramente de formato
    (epoch Debian / pkgrel Pacman) de versiones realmente más nuevas/viejas,
  * diferencias de Provides.

Opcionalmente ejecuta la importación selectiva Pacman con
``multirepo-catalog.py pacman-import --select-missing --from-catalog`` usando
un catálogo Debian ya convertido; nunca copia el repositorio Pacman completo.
Si falta una dependencia o hay solapamiento no autorizado, el backend falla
cerrado (``--allow-overlap`` solo con compatibilidad demostrada).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
MC_SCRIPT = ROOT / "scripts" / "multirepo-catalog.py"

COMPONENT_SOURCES = {
    "main": ("termux-main", "termux-pacman-main"),
    "x11": ("termux-x11", "termux-pacman-x11"),
    "root": ("termux-root", "termux-pacman-root"),
    "glibc": ("termux-glibc", "termux-pacman-glibc"),
    "tur": ("termux-tur", "termux-pacman-tur"),
}


class CompareError(Exception):
    pass


def _load_multirepo():
    spec = importlib.util.spec_from_file_location(
        "multirepo_catalog_compare", MC_SCRIPT)
    if spec is None or spec.loader is None:
        raise CompareError(f"no se pudo cargar {MC_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _strip_epoch(value: str) -> str:
    return re.sub(r"^\d+:", "", value, count=1)


def _strip_packaging_release(value: str) -> str:
    # Debian revision / Pacman pkgrel final (``1.2.3-4`` -> ``1.2.3``).
    # Es metadato de empaquetado, no de la versión upstream.
    if "-" in value:
        head, tail = value.rsplit("-", 1)
        if tail and (tail[0].isdigit() or tail[0] in "+~"):
            return head
    return value


def normalize_apt_version(version: str) -> str:
    value = _strip_epoch(str(version or "").strip())
    return _strip_packaging_release(value)


def normalize_pacman_version(version: str) -> str:
    # Epoch Pacman y pkgrel son metadatos de formato, no versiones distintas.
    value = _strip_epoch(str(version or "").strip())
    return _strip_packaging_release(value)


def _canonical_version(value: str) -> str:
    """Forma canónica para comparar versiones equivalentes entre formatos.

    Debian y Pacman difieren en los separadores (``1.4rc5`` vs ``1.4.rc5``,
    ``3.6-1`` vs ``3.6.1``). Los separadores no cambian la versión upstream;
    se conservan letras, números y ``~``.
    """
    return re.sub(r"[^0-9A-Za-z~]+", "", value)


def _normalize_provides(items) -> list[list]:
    out = []
    for item in items or []:
        if isinstance(item, dict):
            out.append([item.get("name"), item.get("op"), item.get("version")])
        elif isinstance(item, (list, tuple)) and item:
            vals = list(item) + [None, None, None]
            out.append([vals[0], vals[1], vals[2]])
    return sorted(out, key=lambda row: json.dumps(row, sort_keys=True))


def compare_component(mc, apt_repo: dict, pac_repo: dict) -> dict:
    apt_pkgs = apt_repo["packages"]
    pac_pkgs = pac_repo["packages"]
    apt_names = set(apt_pkgs)
    pac_names = set(pac_pkgs)
    common = sorted(apt_names & pac_names)
    format_only = 0
    real_version_diff = []
    newer = 0
    older = 0
    provides_diff = []
    for name in common:
        a_pkg = apt_pkgs[name]
        p_pkg = pac_pkgs[name]
        a_ver = a_pkg["version"]
        p_ver = p_pkg["version"]
        if a_ver != p_ver:
            a_norm = normalize_apt_version(a_ver)
            p_norm = normalize_pacman_version(p_ver)
            a_canon = _canonical_version(a_norm)
            p_canon = _canonical_version(p_norm)
            if a_canon == p_canon:
                format_only += 1
            else:
                cmp = mc.compare_versions("debian", a_canon, p_canon)
                if cmp == 0:
                    format_only += 1
                else:
                    real_version_diff.append({
                        "name": name, "apt": a_ver, "pacman": p_ver})
                    if cmp < 0:
                        newer += 1
                    else:
                        older += 1
        a_prov = _normalize_provides(a_pkg.get("provides"))
        p_prov = _normalize_provides(p_pkg.get("provides"))
        if a_prov != p_prov:
            provides_diff.append({
                "name": name,
                "apt_provides": a_prov,
                "pacman_provides": p_prov,
            })
    return {
        "apt_count": len(apt_pkgs),
        "pacman_count": len(pac_pkgs),
        "common": len(common),
        "apt_only": sorted(apt_names - pac_names),
        "pacman_only": sorted(pac_names - apt_names),
        "format_only_version_diff": format_only,
        "real_version_diff_count": len(real_version_diff),
        "pacman_newer_count": newer,
        "pacman_older_count": older,
        "version_diff": real_version_diff,
        "provides_diff": provides_diff,
    }


def _source_summary(repo: dict) -> dict:
    """Compact, truthful source metadata for comparison summaries."""
    return {
        "format": repo["format"],
        "snapshot": repo["snapshot"],
        "index_sha256": repo["meta"].get("index_sha256"),
        "package_count": len(repo["packages"]),
        "verified": bool(repo["verified"]),
    }


def build_comparison(config_path: Path, sources_dir: Path, arch: str,
                     components: dict[str, tuple[str, str]] | None = None,
                     allow_unverified: bool = False) -> dict:
    mc = _load_multirepo()
    config = mc.rs.load_config(config_path, check_keys=True)
    components = components or COMPONENT_SOURCES
    out_components: dict[str, dict] = {}
    snapshots: dict[str, dict] = {}
    apt_by_comp: dict[str, set[str]] = {}
    pac_by_comp: dict[str, set[str]] = {}
    for comp, (apt_sid, pac_sid) in sorted(components.items()):
        try:
            apt_repo = mc.load_repo_source(
                config, apt_sid, arch, sources_dir, config_path,
                allow_unverified=allow_unverified)
            pac_repo = mc.load_repo_source(
                config, pac_sid, arch, sources_dir, config_path,
                allow_unverified=allow_unverified)
        except Exception as exc:
            raise CompareError(f"{comp}/{arch}: {exc}") from exc
        if apt_repo["format"] != "debian" or pac_repo["format"] != "pacman":
            raise CompareError(
                f"{comp}: formatos inesperados "
                f"{apt_repo['format']}/{pac_repo['format']}")
        out_components[comp] = compare_component(mc, apt_repo, pac_repo)
        apt_by_comp[comp] = set(apt_repo["packages"])
        pac_by_comp[comp] = set(pac_repo["packages"])
        for sid, repo in ((apt_sid, apt_repo), (pac_sid, pac_repo)):
            snapshots[sid] = _source_summary(repo)
    apt_all = set().union(*apt_by_comp.values()) if apt_by_comp else set()
    pac_all = set().union(*pac_by_comp.values()) if pac_by_comp else set()
    moves = []
    for name in sorted(apt_all & pac_all):
        apt_comps = sorted(c for c, names in apt_by_comp.items() if name in names)
        pac_comps = sorted(c for c, names in pac_by_comp.items() if name in names)
        if apt_comps != pac_comps:
            moves.append({
                "name": name,
                "apt_components": apt_comps,
                "pacman_components": pac_comps,
            })
    return {
        "schema": 1,
        "kind": "pacman-compare",
        "arch": arch,
        "components": out_components,
        "union": {
            "apt_only": sorted(apt_all - pac_all),
            "pacman_only": sorted(pac_all - apt_all),
            "component_moves": moves,
        },
        "sources": snapshots,
    }


def run_selective_import(config_path: Path, sources_dir: Path, arch: str,
                         apt_catalog_dir: Path, out_file: Path,
                         pacman_sources: list[str],
                         missing_names: list[str],
                         allow_unverified: bool = False,
                         allow_overlap: bool = False) -> dict:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    if not missing_names:
        doc = {
            "schema": 1,
            "kind": "selective-pacman-import",
            "arch": arch,
            "skipped": True,
            "reason": "sin nombres Pacman exclusivos que importar",
            "seeds": [],
            "packages": {},
            "counts": {"index_packages": 0, "selected_packages": 0,
                       "reused_catalog_refs": 0, "reused_system_refs": 0},
        }
        out_file.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
        return doc
    cmd = [
        sys.executable, str(MC_SCRIPT),
        "--config", str(config_path), "pacman-import",
        "--sources-dir", str(sources_dir), "--arch", arch,
        "--source", ",".join(pacman_sources),
        "--from-catalog", str(apt_catalog_dir),
        "--select-missing", "--out", str(out_file),
    ]
    if allow_unverified:
        cmd.append("--allow-unverified")
    if allow_overlap:
        cmd.append("--allow-overlap")
    # Las fuentes Pacman tienen sync=false en la política: el flujo explícito
    # de importación selectiva las habilita sin convertirlas en sync.
    cmd.append("--include-disabled")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise CompareError(
            f"pacman-import falló (rc={proc.returncode}): "
            f"{(proc.stderr or proc.stdout).strip()[:500]}")
    return json.loads(out_file.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--sources-dir", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--import-out", type=Path,
                    help="ejecuta importación selectiva y escribe import.json")
    ap.add_argument("--from-catalog", type=Path,
                    help="catálogo Debian convertido para --select-missing")
    ap.add_argument("--allow-unverified", action="store_true",
                    help="solo pruebas: acepta índices sin firma verificada")
    ap.add_argument("--allow-overlap", action="store_true",
                    help="permite solapamiento explícito con compatibilidad demostrada")
    args = ap.parse_args(argv)
    try:
        doc = build_comparison(
            Path(args.config), args.sources_dir, args.arch,
            allow_unverified=args.allow_unverified)
        if args.import_out:
            if not args.from_catalog:
                raise CompareError(
                    "--import-out requiere --from-catalog <catálogo convertido>")
            if not args.from_catalog.is_dir():
                raise CompareError(
                    f"catálogo Debian inexistente: {args.from_catalog}")
            pac_sources = [pac for _, pac in COMPONENT_SOURCES.values()]
            missing = list(doc["union"]["pacman_only"])
            imp = run_selective_import(
                Path(args.config), args.sources_dir, args.arch,
                args.from_catalog, args.import_out, pac_sources, missing,
                allow_unverified=args.allow_unverified,
                allow_overlap=args.allow_overlap)
            doc["selective_import"] = {
                "file": str(args.import_out),
                "seeds": imp.get("seeds", []),
                "counts": imp.get("counts", {}),
                "skipped": bool(imp.get("skipped")),
            }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.out.with_name(args.out.name + f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
        os.replace(tmp, args.out)
        summary = {
            "arch": args.arch,
            "components": {
                k: {
                    "apt_count": v["apt_count"],
                    "pacman_count": v["pacman_count"],
                    "common": v["common"],
                    "real_version_diff_count": v["real_version_diff_count"],
                    "pacman_newer_count": v["pacman_newer_count"],
                    "pacman_older_count": v["pacman_older_count"],
                }
                for k, v in doc["components"].items()
            },
            "union": {
                "apt_only": len(doc["union"]["apt_only"]),
                "pacman_only": len(doc["union"]["pacman_only"]),
                "component_moves": len(doc["union"]["component_moves"]),
            },
        }
        if "selective_import" in doc:
            summary["selective_import"] = doc["selective_import"]
        print(json.dumps(summary, indent=2, sort_keys=True))
    except CompareError as exc:
        print(f"pacman-compare: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
