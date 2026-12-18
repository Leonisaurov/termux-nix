#!/usr/bin/env python3
"""Auditoría incremental de enlaces simbólicos del catálogo Termux Nix.

Reutiliza los artefactos ya presentes en el store (nix-support/termux-meta,
termux-deps y control/postinst) sin modificar objetos del store ni NAR
históricos. Clasifica cada enlace colgante o con destino especial:

  - ok-internal:        relativo y resuelve dentro del mismo paquete.
  - alternatives-*:     esperado por update-alternatives o creado por postinst.
  - dependency-relative: relativo que resuelve en otro paquete del store.
  - prefix-reference:   absoluto a $PREFIX (puede existir tras activar/alt).
  - store-reference:    absoluto al store (ok si existe; store-dangling si no).
  - system-reference:   /system/bin, /system/lib, /system/etc o /dev, /proc.
  - broken-relative / external: colgantes no justificados.

Uso:
  scripts/audit-symlinks.py --store $PREFIX/nix/store --prefix $PREFIX \
      [--cache FILE] [--out REPORT.json] [--only pkg1,pkg2] \
      [--fail-on-unresolved] [--changed-from OLD_REPORT.json]

La caché guarda por store path el hash de metadatos y el resultado; un
paquete sin cambios en metadatos/control no se reescanea. El store nunca se
modifica: si se corrige un paquete debe generarse un artefacto legítimo
nuevo (nueva derivación/NAR firmado) y conservarse la trazabilidad.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
SYSTEM_PREFIXES = ("/system/", "/dev/", "/proc/", "/sys/", "/apex/")
ALT_INSTALL_RE = re.compile(
    r'--install\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?\s+(-?\d+)')
ALT_SLAVE_RE = re.compile(
    r'--slave\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?')


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def meta_of(pkg_dir: Path) -> dict:
    meta = {"name": pkg_dir.name.split("-", 1)[-1]}
    path = pkg_dir / "nix-support" / "termux-meta"
    if path.is_file():
        for line in path.read_text(errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k] = v
    return meta


def deps_of(pkg_dir: Path) -> list[str]:
    path = pkg_dir / "nix-support" / "termux-deps"
    if not path.is_file():
        return []
    return path.read_text(errors="replace").split()


def alternatives_of(pkg_dir: Path, prefix: str) -> dict:
    """Extrae enlaces/maestros y esclavos declarados en postinst."""
    result = {"masters": [], "slaves": [], "links": set(), "names": set(),
              "paths": set()}
    post = pkg_dir / "nix-support" / "control" / "postinst"
    if not post.is_file():
        return result
    text = post.read_text(errors="replace").replace("\\\n", " ")
    for link, name, path, prio in ALT_INSTALL_RE.findall(text):
        result["masters"].append({"link": link, "name": name,
                                  "path": path, "priority": int(prio)})
        result["links"].add(link)
        result["names"].add(name)
        result["paths"].add(path)
    for slink, sname, spath in ALT_SLAVE_RE.findall(text):
        result["slaves"].append({"link": slink, "name": sname, "path": spath})
        result["links"].add(slink)
        result["paths"].add(spath)
    return result


def norm_rel(value: str) -> str:
    return os.path.normpath(value).replace("\\", "/")


def scan_package(pkg_dir: Path, prefix: str, store: str,
                 all_paths_rel: set[str] | None = None) -> dict:
    meta = meta_of(pkg_dir)
    alts = alternatives_of(pkg_dir, prefix)
    prefix_links = {link[len(prefix):].lstrip("/") if link.startswith(prefix + "/")
                    else link.lstrip("/") for link in alts["links"]}
    findings = []
    counts = {}
    pkg_real = os.path.realpath(pkg_dir)
    for root, dirs, files in os.walk(pkg_dir, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        entries = set(files)
        try:
            entries.update(d for d in os.listdir(root)
                           if os.path.islink(os.path.join(root, d)))
        except OSError:
            pass
        for entry in sorted(entries):
            path = Path(root) / entry
            if not path.is_symlink():
                continue
            rel = os.path.relpath(path, pkg_dir).replace(os.sep, "/")
            try:
                target = os.readlink(path)
            except OSError as exc:
                findings.append({"rel": rel, "target": "", "kind": "error",
                                 "detail": str(exc)})
                counts["error"] = counts.get("error", 0) + 1
                continue
            kind = "ok"
            detail = ""
            if target.startswith("/"):
                if target.startswith(store.rstrip("/") + "/"):
                    if os.path.lexists(target):
                        kind = "store-reference"
                    else:
                        kind = "store-dangling"
                        detail = "referencia a store ausente"
                elif target.startswith(prefix.rstrip("/") + "/") or target == prefix.rstrip("/"):
                    rel_target = target[len(prefix.rstrip("/")):].lstrip("/")
                    if os.path.lexists(target):
                        kind = "prefix-reference"
                        detail = "resuelve en el prefijo"
                    elif rel_target in prefix_links or rel_target in {
                            l[len(prefix):].lstrip("/") for l in alts["paths"]
                            if l.startswith(prefix + "/")}:
                        kind = "alternatives-expected-absolute"
                        detail = "destino creado por update-alternatives"
                    else:
                        kind = "prefix-dangling"
                        detail = "absoluto al prefijo pero ausente"
                elif target.startswith(SYSTEM_PREFIXES):
                    kind = "system-reference"
                    detail = target
                else:
                    kind = "external"
                    detail = target
            else:
                # relativo en el layout del paquete (store); si no resuelve en
                # el store, evaluar su semántica en el prefijo ($PREFIX/rel).
                pkg_target = Path(os.path.normpath(os.path.join(str(path.parent), target)))
                if pkg_target.exists() or pkg_target.is_symlink():
                    kind = "ok-internal"
                else:
                    prefix_rel = norm_rel(os.path.join(os.path.dirname(rel), target))
                    if prefix_rel in prefix_links:
                        kind = "alternatives-expected"
                        detail = f"en el prefijo apunta a {prefix_rel} (creado por alternatives)"
                    elif prefix_rel in {
                            l[len(prefix):].lstrip("/") for l in alts["paths"]
                            if l.startswith(prefix + "/")}:
                        kind = "alternatives-path"
                        detail = f"destino de alternativa {prefix_rel}"
                    elif all_paths_rel and prefix_rel in all_paths_rel:
                        kind = "dependency-relative"
                        detail = f"en el prefijo apunta a otro paquete: {prefix_rel}"
                    elif any(prefix_rel == rel2 for rel2 in prefix_links):
                        kind = "alternatives-expected"
                    else:
                        kind = "broken-relative"
                        detail = f"relativo colgante; en el prefijo sería {prefix_rel}"
            counts[kind] = counts.get(kind, 0) + 1
            if kind not in ("ok-internal", "store-reference",
                            "system-reference"):
                findings.append({"rel": rel, "target": target, "kind": kind,
                                 "detail": detail})
    return {
        "package": meta.get("pkg", meta.get("name")),
        "version": meta.get("version", ""),
        "storePath": str(pkg_dir),
        "counts": counts,
        "findings": findings,
        "alternatives": {
            "masters": alts["masters"],
            "slaves": alts["slaves"],
        },
    }


def fingerprint(pkg_dir: Path) -> str:
    h = hashlib.sha256()
    h.update(pkg_dir.name.encode())
    for rel in ("nix-support/termux-meta", "nix-support/termux-deps",
                "nix-support/control/postinst"):
        p = pkg_dir / rel
        if p.is_file():
            h.update(rel.encode())
            h.update(sha256_file(p).encode())
        else:
            h.update(b"-")
    return h.hexdigest()


def collect_relative_paths(store: Path, cache: dict) -> set[str]:
    # Índice ligero de rutas relativas de todos los paquetes (para distinguir
    # dependencias de colgantes reales). Solo se calcula si hay caché/escaneo.
    result = set()
    for entry in store.iterdir():
        if not entry.is_dir() or entry.is_symlink():
            continue
        pkg_dir = entry
        if not (pkg_dir / "nix-support" / "termux-meta").is_file():
            continue
        for root, dirs, files in os.walk(pkg_dir, followlinks=False):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
            for name in files:
                rel = os.path.relpath(os.path.join(root, name), pkg_dir).replace(os.sep, "/")
                if not rel.startswith("nix-support/"):
                    result.add(rel)
            for name in dirs:
                rel = os.path.relpath(os.path.join(root, name), pkg_dir).replace(os.sep, "/")
                if not rel.startswith("nix-support/"):
                    result.add(rel)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", type=Path, required=True)
    ap.add_argument("--prefix", default=DEFAULT_PREFIX)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--only", default="")
    ap.add_argument("--changed-from", type=Path, default=None)
    ap.add_argument("--fail-on-unresolved", action="store_true")
    args = ap.parse_args()
    store = args.store
    if not store.is_dir():
        print(f"audit-symlinks: no existe el store: {store}", file=sys.stderr)
        return 2
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    cache_doc = {"schema": 1, "packages": {}}
    if args.cache and args.cache.is_file():
        try:
            loaded = json.loads(args.cache.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("schema") == 1 \
                    and isinstance(loaded.get("packages"), dict):
                cache_doc = loaded
        except Exception:
            cache_doc = {"schema": 1, "packages": {}}
    changed_prev = None
    if args.changed_from and args.changed_from.is_file():
        try:
            doc = json.loads(args.changed_from.read_text(encoding="utf-8"))
            changed_prev = {p.get("package") for p in doc.get("packages", [])
                            if isinstance(p, dict)} if isinstance(doc, dict) else None
        except Exception:
            changed_prev = None
    # Índice de rutas relativas para clasificar dependencias. Se calcula una
    # sola vez y se reutiliza con la caché de resultados.
    all_rel = None
    if not only:
        all_rel = collect_relative_paths(store, cache_doc)
    packages = []
    scanned = 0
    reused = 0
    unresolved = 0
    for entry in sorted(store.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.is_symlink():
            continue
        if not (entry / "nix-support" / "termux-meta").is_file():
            continue
        meta = meta_of(entry)
        name = meta.get("pkg", meta.get("name"))
        if only and name not in only and entry.name not in only:
            continue
        fp = fingerprint(entry)
        cached = cache_doc["packages"].get(entry.name)
        if isinstance(cached, dict) and cached.get("fingerprint") == fp \
                and isinstance(cached.get("result"), dict):
            result = cached["result"]
            reused += 1
        else:
            result = scan_package(entry, args.prefix, str(store), all_rel)
            cache_doc["packages"][entry.name] = {
                "fingerprint": fp, "result": result,
            }
            scanned += 1
        if changed_prev is not None and result.get("package") not in changed_prev:
            continue
        packages.append(result)
        for f in result.get("findings", []):
            if f.get("kind") in ("broken-relative", "prefix-dangling",
                                 "store-dangling", "error"):
                unresolved += 1
    # Las entradas de caché de paquetes desaparecidos se conservan? No: el
    # store puede haber hecho GC; se retiran de la caché solo si no existen.
    if args.cache:
        cache_doc["packages"] = {
            k: v for k, v in cache_doc["packages"].items()
            if (store / k).exists()
        }
        try:
            args.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = args.cache.with_name(args.cache.name + ".tmp")
            tmp.write_text(json.dumps(cache_doc, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")
            os.replace(tmp, args.cache)
        except OSError as exc:
            print(f"audit-symlinks: no se pudo escribir la caché: {exc}",
                  file=sys.stderr)
    summary = {
        "packages": len(packages),
        "scanned": scanned,
        "reused": reused,
        "findings": sum(len(p.get("findings", [])) for p in packages),
        "unresolved": unresolved,
        "by_kind": {},
    }
    for p in packages:
        for f in p.get("findings", []):
            k = f.get("kind", "?")
            summary["by_kind"][k] = summary["by_kind"].get(k, 0) + 1
    report = {
        "schema": 1,
        "store": str(store),
        "prefix": args.prefix,
        "summary": summary,
        "packages": packages,
    }
    text = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    print(f"audit-symlinks: paquetes={summary['packages']} "
          f"escaneados={scanned} cacheados={reused} "
          f"hallazgos={summary['findings']} sin_resolver={unresolved} "
          f"tipos={summary['by_kind']}", file=sys.stderr)
    if args.fail_on_unresolved and unresolved:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
