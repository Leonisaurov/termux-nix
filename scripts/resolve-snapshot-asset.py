#!/usr/bin/env python3
"""Resuelve el Release y los assets de un snapshot desde su índice firmado.

Los índices mutables ``snapshots-<arch>.json`` viven en el Release
``catalog-snapshots`` y cada entrada registra el Release que contiene sus
assets inmutables (``release``; por defecto ``catalog-snapshots``). Cuando
``catalog-snapshots`` alcanzó el tope de 1000 assets (B13/B14), los snapshots
nuevos se publicaron en ``catalog-snapshots-2``. Construir la URL con un tag
fijo produce HTTP 404 aunque el asset exista y la metadata sea coherente.

Este script es un localizador fail-closed: exige que el snapshot exista en el
índice, que ``release`` sea un tag válido y que el componente y su firma
existan en el mapa ``assets`` de la entrada. No confía en el contenido del
asset: quien lo consume debe verificar firma y sha256 contra ``snapshot.json``.

Salida (una línea, campos separados por TAB):
  <release> <asset> <asset.sig>

Uso:
  resolve-snapshot-asset.py --snapshots-index FILE --arch ARCH \\
      --snapshot SID [--component termux-flake.tar.gz]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_RELEASE_TAG = "catalog-snapshots"
RELEASE_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _safe_asset(name: object, what: str) -> str:
    if not isinstance(name, str) or not name:
        raise ValueError(f"{what} ausente o inválido en el índice de snapshots")
    if ("/" in name or "\\" in name or name in (".", "..")
            or any(c.isspace() for c in name)):
        raise ValueError(f"{what} con nombre de asset inválido: {name!r}")
    return name


def resolve(doc: dict, arch: str, sid: str,
            component: str = "termux-flake.tar.gz") -> tuple[str, str, str]:
    if not isinstance(doc, dict):
        raise ValueError("índice de snapshots no es un objeto JSON")
    if doc.get("arch") not in (None, arch):
        raise ValueError(
            f"índice de snapshots es de {doc.get('arch')!r}, se esperaba {arch!r}")
    snapshots = doc.get("snapshots")
    if not isinstance(snapshots, list):
        raise ValueError("índice de snapshots sin lista 'snapshots'")
    matches = [e for e in snapshots
               if isinstance(e, dict) and e.get("snapshot") == sid]
    if not matches:
        raise ValueError(
            f"snapshot {sid} ausente del índice snapshots-{arch}.json")
    if len(matches) > 1:
        raise ValueError(
            f"snapshot {sid} duplicado en el índice snapshots-{arch}.json")
    entry = matches[0]
    release = entry.get("release") or DEFAULT_RELEASE_TAG
    if (not isinstance(release, str) or not RELEASE_RE.fullmatch(release)
            or release in (".", "..")):
        raise ValueError(f"release de snapshot inválido: {release!r}")
    assets = entry.get("assets")
    if not isinstance(assets, dict):
        raise ValueError(
            f"snapshot {sid} sin mapa 'assets' en el índice snapshots-{arch}.json")
    asset = _safe_asset(assets.get(component), f"asset {component}")
    sig = _safe_asset(assets.get(component + ".sig"),
                      f"firma de {component}")
    return release, asset, sig


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshots-index", required=True, type=Path)
    ap.add_argument("--arch", required=True,
                    choices=("x86_64", "aarch64"))
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--component", default="termux-flake.tar.gz")
    args = ap.parse_args()
    try:
        doc = json.loads(args.snapshots_index.read_text(encoding="utf-8"))
        release, asset, sig = resolve(
            doc, args.arch, args.snapshot, args.component)
    except Exception as exc:
        print(f"resolve-snapshot-asset: FAIL {exc}", file=sys.stderr)
        return 1
    print(f"{release}\t{asset}\t{sig}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
