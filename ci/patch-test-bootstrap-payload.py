#!/usr/bin/env python3
"""Inyecta los scripts corregidos del checkout en el payload termux-nix de un
rootfs de prueba de Termux Runtime (sin modificar el bootstrap público ni
publicar nada).

El bootstrap público v0.4.2-m22 contiene el payload antiguo en un store path;
`termux-nix` ejecuta `sync_own_tools` desde ese payload, así que para probar
los scripts de esta rama en el runtime se actualizan:
  - <termux-nix-store>/nix/bin/* (lista de scripts/tools-payload.py)
  - <termux-nix-store>/nix-support/payload-sha256 (manifiesto recalculado con
    el mismo algoritmo determinista de tools-payload.py)

Es una ayuda SOLO de CI sobre un rootfs efímero; no toca ningún store real."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path


def load_tools_payload(repo: Path):
    path = repo / "scripts" / "tools-payload.py"
    spec = importlib.util.spec_from_file_location("tools_payload", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def payload_manifest(out: Path) -> str:
    lines = []
    for path in sorted(out.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(out).as_posix()
        if rel == "nix-support/payload-sha256":
            continue
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{h}  {rel}\n")
    return "".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rootfs", required=True, type=Path)
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()
    repo = args.repo.resolve()
    rootfs = args.rootfs.resolve()
    candidates = [
        rootfs / "data/com.termux/files/usr/nix/store",
        rootfs / "data/data/com.termux/files/usr/nix/store",
    ]
    store = next((c for c in candidates if c.is_dir()), None)
    payloads = []
    if store is not None:
        for entry in sorted(store.iterdir()):
            if (entry / "nix/bin/termux-nix").is_file():
                payloads.append(entry)
    if not payloads:
        # Fallback: localizar el payload por contenido sin asumir el layout de
        # symlinks /data/data -> /data/com.termux.
        for dp, _dns, _fns in os.walk(rootfs):
            if os.path.basename(dp) == "nix" \
                    and os.path.isfile(os.path.join(dp, "bin", "termux-nix")):
                payloads.append(Path(dp).parent)
        if store is None and payloads:
            store = payloads[0].parent
    if store is None:
        raise SystemExit(f"store ausente en rootfs: {candidates[0]}")
    if not payloads:
        raise SystemExit(f"no se encontró payload termux-nix en {store}")
    tp = load_tools_payload(repo)
    print(f"store de prueba: {store}")
    for payload in payloads:
        for dp, _dns, _fns in os.walk(payload):
            try:
                os.chmod(dp, os.stat(dp).st_mode | 0o700)
            except OSError:
                pass
        for name in tp.PAYLOAD_BIN:
            src = repo / "scripts" / name
            dst = payload / "nix/bin" / name
            if not src.is_file():
                raise SystemExit(f"falta script fuente: {src}")
            if dst.exists():
                os.chmod(dst, 0o755)
            dst.write_bytes(src.read_bytes())
            os.chmod(dst, 0o755)
        for rel, name, mode in tp.PAYLOAD_ETC:
            src = repo / rel
            dst = payload / "nix/etc" / name
            if not src.is_file():
                raise SystemExit(f"falta fichero: {src}")
            if dst.exists():
                os.chmod(dst, mode)
            dst.write_bytes(src.read_bytes())
            os.chmod(dst, mode)
        manifest = payload / "nix-support" / "payload-sha256"
        if manifest.exists():
            os.chmod(manifest, 0o644)
        manifest.write_text(payload_manifest(payload), encoding="utf-8")
        os.chmod(manifest, 0o644)
        print(f"patched termux-nix payload: {payload}")
        print(f"  payload-sha256 sha256: "
              f"{hashlib.sha256(manifest.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())