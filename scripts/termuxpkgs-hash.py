#!/usr/bin/env python3
"""Imprime el sha256 determinista del árbol nix/termuxpkgs (para M15).

Uso:
    scripts/termuxpkgs-hash.py [DIR]

Usa el mismo algoritmo que scripts/gen-flake.py (``bundle_sha256``) y que el
runner ci/android-m15.sh: el flake publicado escribe ``termuxpkgs.sha256`` y
expone ``lib.termuxpkgsBundle``; el workflow calcula con este script el hash
esperado del commit bajo prueba y lo pasa a M15 como
``M15_EXPECT_TERMUXPKGS_SHA256``.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) > 2:
        print("uso: termuxpkgs-hash.py [DIR]", file=sys.stderr)
        return 2
    repo_root = Path(__file__).resolve().parent.parent
    target = Path(sys.argv[1]) if len(sys.argv) == 2 else repo_root / "nix" / "termuxpkgs"
    gen_path = repo_root / "scripts" / "gen-flake.py"
    spec = importlib.util.spec_from_file_location("gen_flake", gen_path)
    if spec is None or spec.loader is None:
        print(f"no se pudo cargar {gen_path}", file=sys.stderr)
        return 1
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not target.is_dir():
        print(f"termuxpkgs-hash: no existe {target}", file=sys.stderr)
        return 1
    print(mod.bundle_sha256(target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
