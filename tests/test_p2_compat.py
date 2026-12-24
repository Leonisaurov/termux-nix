#!/usr/bin/env python3
"""Compatibilidad P2: protecciones de activación verificadas en termux-nix."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"


def function_body(src, name):
    start = src.index(f"\n{name}() {{") + 1
    end = src.index("\n}\n", start) + 1
    return src[start:end]


class P2CompatTests(unittest.TestCase):
    def test_rutas_de_activacion_protegen_etc_nix(self):
        # $PREFIX/etc/nix guarda nix.conf/registry/snapshots editados por
        # termux-nix; la activación no debe pisarlos (sí $PREFIX/nix/etc).
        src = SCRIPT.read_text()
        for fn in ("activate_generation", "after_profile_change", "cmd_activate"):
            body = function_body(src, fn)
            self.assertIn('--protect "$PREFIX/etc/nix"', body, msg=fn)
        self.assertIn('--protect "$NIX_ROOT"',
                      function_body(src, "activate_generation"))
        self.assertIn('--protect "$NIX_ROOT"',
                      function_body(src, "cmd_activate"))
        # ensure_flake_conf sigue escribiendo la config en $PREFIX/etc/nix
        # directamente (no pasa por la activación).
        self.assertIn('"$PREFIX/etc/nix/nix.conf"', src)


if __name__ == "__main__":
    unittest.main()
