#!/usr/bin/env python3
"""Fuente única del payload del paquete `termux-nix`.

Construye el árbol que se añade al store como `termux-nix-<version>` y que
consumen tanto el bootstrap de producción (`scripts/build-bootstrap.sh`)
como la instalación del candidato en dispositivo
(`scripts/device-candidate-install.sh`):

  nix/bin/<script>            gestor, motor, hook y helpers (0755)
  nix/etc/catalog-metadata.pub.pem
  nix/etc/essential.txt
  nix-support/termux-meta     pkg=termux-nix / version / arch
  nix-support/payload-sha256  identidad determinista (sha256 y ruta relativa)

Uso:
  scripts/tools-payload.py --repo-root DIR --out DIR --version V --arch A
  scripts/tools-payload.py --list-bin
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Fuente única: todo script que `sync_own_tools` copia a $PREFIX/nix/bin y
# que debe viajar en el store path del gestor. El bootstrap y el instalador
# candidato deben pasar por aquí; no dupliques esta lista.
PAYLOAD_BIN = (
    "termux-nix",
    "termux-nix-activate",
    "termux-nix-bootstrap",
    "nix-bootstrap-init",
    "termux-nix-profile-hook",
    "termux-nix-reconcile.py",
    "termux-nix-migrate-profile.py",
    "termux-nix-maint-compat.py",
    "termux-nix-closure.py",
    "termux-nix-env.py",
)

# (ruta relativa al repo, nombre destino dentro de nix/etc, modo)
PAYLOAD_ETC = (
    ("keys/catalog-metadata.pub.pem", "catalog-metadata.pub.pem", 0o644),
    ("scripts/essential.txt", "essential.txt", 0o644),
)

MANIFEST_REL = "nix-support/payload-sha256"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def payload_manifest(out: Path) -> str:
    """Manifiesto determinista: sha256(contenido) + ruta relativa ordenada."""
    out = Path(out)
    lines = []
    for path in sorted(out.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(out).as_posix()
        if rel == MANIFEST_REL:
            continue
        lines.append(f"{_sha256(path)}  {rel}\n")
    return "".join(lines)


def build_payload(repo_root: Path, out: Path, version: str,
                  arch: str) -> None:
    repo_root = repo_root.resolve()
    out = out.resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "nix" / "bin").mkdir(parents=True)
    (out / "nix" / "etc").mkdir(parents=True)
    (out / "nix-support").mkdir(parents=True)
    for name in PAYLOAD_BIN:
        src = repo_root / "scripts" / name
        if not src.is_file():
            raise SystemExit(f"tools-payload: falta {src}")
        dst = out / "nix" / "bin" / name
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o755)
    for rel, name, mode in PAYLOAD_ETC:
        src = repo_root / rel
        if not src.is_file():
            raise SystemExit(f"tools-payload: falta {src}")
        dst = out / "nix" / "etc" / name
        shutil.copyfile(src, dst)
        os.chmod(dst, mode)
    meta = out / "nix-support" / "termux-meta"
    meta.write_text(
        f"pkg=termux-nix\nversion={version}\narch={arch}\n",
        encoding="utf-8")
    os.chmod(meta, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP |
             stat.S_IROTH)
    manifest = out / MANIFEST_REL
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(payload_manifest(out), encoding="utf-8")
    os.chmod(manifest, 0o644)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo-root", type=Path, default=ROOT)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--version")
    ap.add_argument("--arch")
    ap.add_argument("--list-bin", action="store_true")
    args = ap.parse_args()
    if args.list_bin:
        for name in PAYLOAD_BIN:
            print(name)
        return 0
    if not (args.out and args.version and args.arch):
        ap.error("requiere --out, --version y --arch (o --list-bin)")
    build_payload(args.repo_root, args.out, args.version, args.arch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
