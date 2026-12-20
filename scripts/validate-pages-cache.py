#!/usr/bin/env python3
"""Valida fail-closed la caché de una fuente en el árbol de Pages.

Comprueba que:
  * existe ``nix-cache-info``;
  * cada fila del catálogo firmado por fuente tiene su ``<hash>.narinfo``;
  * el cierre transitivo completo de cada fila (References) tiene narinfo y
    su NAR resoluble: o un fichero local dentro de ``--dest`` (caché
    histórica extraída de ``repo-cache``) o un asset de un Release de GitHub
    (``https://github.com/<repo>/releases/download/<tag>/<asset>``) que
    exista de verdad.
  * las dependencias de ``termux-main`` pueden resolverse en un directorio
    de respaldo (``--fallback-dir``, la caché de main ya publicada): se
    exige que el narinfo esté allí y que su NAR sea local o un asset real.
    Las filas del catálogo propio siempre deben tener narinfo en ``dest``.
Un catálogo que referencia NAR ausentes nunca debe servirse.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_STORE_DIR = "/data/data/com.termux/files/usr/nix/store"


class ValidationError(Exception):
    pass


def parse_narinfo(text: str) -> dict:
    info: dict = {"references": [], "sigs": []}
    for raw in text.splitlines():
        if not raw.strip():
            continue
        key, sep, val = raw.partition(": ")
        if not sep:
            key, _, val = raw.partition(":")
            val = val.strip()
        key = key.strip()
        val = val.strip()
        if key == "References":
            info["references"] = [x for x in val.split() if x]
        elif key == "Sig":
            info["sigs"].append(val)
        elif key:
            info[key] = val
    return info


def hash_of_store_path(store_path: str) -> str:
    return Path(store_path).name.split("-", 1)[0]


def release_asset_names(repo: str, tag: str, cache_dir: Path,
                        assets_file: Path | None = None) -> set[str]:
    if assets_file is not None and assets_file.is_file():
        try:
            doc = json.loads(assets_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValidationError(f"assets-file ilegible: {exc}") from exc
        names = doc.get(tag)
        if not isinstance(names, list):
            raise ValidationError(f"assets-file sin tag {tag!r}")
        return set(names)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{tag}.json"
    if cached.is_file():
        try:
            doc = json.loads(cached.read_text(encoding="utf-8"))
            if isinstance(doc, list):
                return set(doc)
        except json.JSONDecodeError:
            pass
    def gh(args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["gh", *args], capture_output=True, text=True)
    rel = gh(["api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".id"])
    if rel.returncode != 0:
        raise ValidationError(
            f"no se pudo leer el Release {tag!r} para validar NAR: "
            f"{(rel.stderr or rel.stdout).strip()[:200]}")
    rid = rel.stdout.strip()
    if not rid.isdigit():
        raise ValidationError(f"id de Release inválido para {tag!r}: {rid!r}")
    proc = gh(["api", "--paginate", "--slurp",
               f"repos/{repo}/releases/{rid}/assets?per_page=100"])
    if proc.returncode != 0:
        raise ValidationError(
            f"no se pudieron listar assets de {tag!r}: "
            f"{(proc.stderr or proc.stdout).strip()[:200]}")
    names: list[str] = []
    try:
        pages = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"respuesta de assets inválida: {exc}") from exc
    # --slurp agrupa las páginas en una lista de listas; una sola página
    # también llega como [[...]]. Se aceptan ambos formatos.
    if isinstance(pages, list):
        if pages and isinstance(pages[0], list):
            for page in pages:
                names.extend(a["name"] for a in page if a.get("name"))
        else:
            names.extend(a["name"] for a in pages if a.get("name"))
    else:
        raise ValidationError("respuesta de assets no es una lista")
    cached.write_text(json.dumps(sorted(names)), encoding="utf-8")
    return set(names)


def load_narinfos(root: Path) -> tuple[dict[str, dict], dict[str, dict]]:
    narinfos: dict[str, dict] = {}
    by_basename: dict[str, dict] = {}
    for base, _dirs, files in os.walk(root):
        for f in files:
            if not f.endswith(".narinfo"):
                continue
            path = Path(base) / f
            info = parse_narinfo(path.read_text(errors="replace"))
            info["_path"] = path
            info["_root"] = Path(root)
            narinfos[path.stem] = info
            store_path = info.get("StorePath", "")
            if store_path:
                by_basename[Path(store_path).name] = info
    return narinfos, by_basename


def validate(dest: Path, catalog: Path, repo: str,
             asset_cache: Path | None = None,
             assets_file: Path | None = None,
             fallback_dirs: list[Path] | None = None) -> dict:
    dest = Path(dest)
    if not (dest / "nix-cache-info").is_file():
        raise ValidationError("falta nix-cache-info")
    if not catalog.is_file():
        raise ValidationError(f"falta catálogo {catalog}")
    narinfos, by_basename = load_narinfos(dest)
    fallback_narinfos: list[tuple[dict[str, dict], dict[str, dict]]] = []
    for fallback in fallback_dirs or []:
        fallback = Path(fallback)
        if fallback.is_dir():
            fallback_narinfos.append(load_narinfos(fallback))
    rows = 0
    missing_narinfo: list[str] = []
    roots: list[str] = []
    for line in catalog.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or not parts[2]:
            continue
        rows += 1
        h = hash_of_store_path(parts[2])
        if h not in narinfos:
            missing_narinfo.append(f"{parts[0]}: {h}.narinfo")
        else:
            roots.append(h)
    if rows == 0:
        raise ValidationError("catálogo vacío o inválido")

    asset_cache = asset_cache or Path("/tmp/pages-assets")
    tag_assets: dict[str, set[str]] = {}

    def resolve_url(url: str, root: Path = dest) -> str | None:
        if not url:
            return "URL vacía"
        if url.startswith("http://") or url.startswith("https://"):
            marker = "/releases/download/"
            if marker not in url:
                return f"URL remota no soportada: {url}"
            tail = url.split(marker, 1)[1]
            if "/" not in tail:
                return f"URL remota sin asset: {url}"
            tag, asset = tail.split("/", 1)
            if "/" in asset:
                return f"URL remota con ruta inesperada: {url}"
            if tag not in tag_assets:
                tag_assets[tag] = release_asset_names(
                    repo, tag, asset_cache, assets_file)
            if asset not in tag_assets[tag]:
                return f"NAR remoto ausente: {tag}/{asset}"
            return None
        candidate = root / url
        try:
            resolved = candidate.resolve()
            if not resolved.is_relative_to(root.resolve()):
                return f"URL local fuera de dest: {url}"
            if not resolved.is_file():
                return f"NAR local ausente: {url}"
        except OSError as exc:
            return f"NAR local ilegible {url}: {exc}"
        return None

    def lookup(h: str, base: str) -> tuple[dict | None, bool]:
        info = narinfos.get(h) or (by_basename.get(base) if base else None)
        if info is not None:
            return info, False
        for f_infos, f_bases in fallback_narinfos:
            info = f_infos.get(h)
            if info is None and base:
                info = f_bases.get(base)
            if info is not None:
                return info, True
        return None, False

    bad_url: list[str] = []
    missing_refs: list[str] = []
    visited: set[str] = set()
    stack = list(roots)
    validated_urls: set[tuple[str, str]] = set()
    fallback_used: set[str] = set()
    while stack:
        h = stack.pop()
        if h in visited:
            continue
        visited.add(h)
        info = narinfos.get(h)
        if info is None:
            for f_infos, _f_bases in fallback_narinfos:
                info = f_infos.get(h)
                if info is not None:
                    fallback_used.add(h)
                    break
        if info is None:
            missing_refs.append(f"{h}.narinfo (referencia de cierre)")
            continue
        url = info.get("URL", "")
        root = info.get("_root", dest)
        url_key = (str(root), url)
        if url_key not in validated_urls:
            validated_urls.add(url_key)
            err = resolve_url(url, root)
            if err:
                bad_url.append(f"{h}: {err}")
        for ref in info.get("references", []):
            ref_base = ref if "-" in ref and not ref.endswith(".drv") else ref
            ref_h = ref_base.split("-", 1)[0]
            target, from_fallback = lookup(ref_h, ref_base)
            if target is None:
                missing_refs.append(f"{ref_base} ({ref_h}.narinfo)")
                continue
            target_h = target["_path"].stem
            if from_fallback:
                fallback_used.add(target_h)
            if target_h in visited:
                continue
            stack.append(target_h)

    problems = len(missing_narinfo) + len(missing_refs) + len(bad_url)
    if problems:
        msgs = []
        for item in missing_narinfo[:10]:
            msgs.append(f"falta narinfo: {item}")
        for item in missing_refs[:10]:
            msgs.append(f"referencia sin narinfo: {item}")
        for item in bad_url[:10]:
            msgs.append(f"NAR no resoluble: {item}")
        raise ValidationError(
            f"{problems} problemas de caché: " + "; ".join(msgs))
    remote_urls = len([u for (r, u) in validated_urls
                       if u.startswith("http")])
    return {"rows": rows, "narinfos": len(narinfos),
            "closure_paths": len(visited), "tags": sorted(tag_assets),
            "fallback_paths": len(fallback_used),
            "remote_urls": remote_urls}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", required=True, type=Path)
    ap.add_argument("--catalog", required=True, type=Path)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--asset-cache", type=Path)
    ap.add_argument("--assets-file", type=Path,
                    help="JSON {tag: [assets...]} para tests sin red")
    ap.add_argument("--fallback-dir", action="append", type=Path, default=[],
                    help="caché de respaldo (p. ej. cache/<arch> de main) "
                         "para resolver referencias propias de main")
    args = ap.parse_args(argv)
    try:
        res = validate(args.dest, args.catalog, args.repo,
                       args.asset_cache, args.assets_file,
                       fallback_dirs=args.fallback_dir)
    except ValidationError as exc:
        print(f"validate-pages-cache: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
