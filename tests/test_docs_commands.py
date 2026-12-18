#!/usr/bin/env python3
"""Pruebas de los ejemplos documentados en la guía pública.

No sustituyen a la validación real en AVD (ci/android-m15.sh ejecuta los
comandos literales contra el bootstrap publicado); verifican que cada ejemplo
clave publicado sigue teniendo soporte en el código/CI y que las instrucciones
no vuelven a referenciar rutas obsoletas.
"""
import html
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "index.html"
M15 = ROOT / "ci" / "android-m15.sh"
FLAKE_COMMANDS = ROOT / "ci" / "flake-commands.sh"
TERMUX_NIX = ROOT / "scripts" / "termux-nix"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
TEMPLATES = ROOT / "nix" / "termuxpkgs" / "templates"


def code_blocks(text: str) -> list[str]:
    blocks = re.findall(r"<pre><code>(.*?)</code></pre>", text, re.S)
    return [html.unescape(re.sub(r"<[^>]+>", "", b)).strip() for b in blocks]


class DocsExecutableExamplesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = SITE.read_text(encoding="utf-8")
        cls.blocks = code_blocks(cls.html)
        cls.m15 = M15.read_text(encoding="utf-8")
        cls.commands = FLAKE_COMMANDS.read_text(encoding="utf-8")
        cls.termux_nix = TERMUX_NIX.read_text(encoding="utf-8")

    def test_bloques_clave_existen_y_estan_en_orden(self):
        joined = "\n".join(self.blocks)
        # Guía de primeros pasos: comandos literales que debe funcionar el
        # bootstrap publicado.
        for block in self.blocks:
            lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
            if "pkg update" in lines and "pkg install hello" in lines:
                self.assertLess(lines.index("pkg update"),
                                lines.index("pkg install hello"))
                break
        else:
            self.fail("no se encontró el bloque de primeros pasos")
        # Flujo de plantilla: init -> develop -> build/run en tres bloques.
        idx_init = next(i for i, b in enumerate(self.blocks)
                        if "nix flake init -t termux#default" in b)
        idx_dev = next(i for i, b in enumerate(self.blocks)
                       if "cd \"$HOME/mi-proyecto\"" in b and "nix develop" in b)
        idx_build = next(i for i, b in enumerate(self.blocks)
                         if "cd \"$HOME/mi-proyecto\"" in b and "nix build" in b)
        self.assertLess(idx_init, idx_dev)
        self.assertLess(idx_dev, idx_build)
        self.assertIn("./result/bin/tp-c", self.blocks[idx_build])

    def test_comandos_documentados_tienen_soporte_en_codigo_y_ci(self):
        docs = "\n".join(self.blocks)
        for cmd in ("nix flake init", "nix flake init -t termux#default",
                    "nix flake init -t termux#cxx",
                    "nix flake new", "nix develop", "nix build",
                    "pkg update", "pkg install", "pkg upgrade",
                    "pkg rollback", "pkg clean", "termux-nix doctor",
                    "termux-nix reconcile", "nix profile add",
                    "nix shell", "nix run", "nix search"):
            self.assertIn(cmd, docs, f"guía sin ejemplo de {cmd}")
        # El CI ejecuta literalmente el flujo de plantilla (init, lock,
        # build, develop/print-dev-env, run) y las variantes init/new.
        for token in ("nix flake init", "nix flake lock", "nix build",
                      "nix develop", "nix print-dev-env", "nix flake new",
                      "nix flake init -t termux#cxx",
                      'tpl_ref="termux#$tpl"'):
            self.assertIn(token, self.m15, f"ci/android-m15.sh no cubre {token}")
        self.assertIn("doctor", self.termux_nix)
        self.assertIn("reconcile", self.termux_nix)

    def test_guia_no_documenta_ruta_absoluta_obsoleta_de_plantilla(self):
        self.assertNotIn(
            'inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake"',
            self.html)
        self.assertIn('flake:termux', self.html)
        for p in sorted(TEMPLATES.glob("*/flake.nix")):
            text = p.read_text(encoding="utf-8")
            self.assertIn('inputs.termux.url = "flake:termux";', text, p)
            self.assertIn('inputs.nixpkgs.follows = "termux";', text, p)
            self.assertNotIn("/data/data/com.termux/files/usr/nix/etc/termux-flake",
                             text, p)

    def test_guia_distingue_registro_local_y_lock_remoto(self):
        docs = " ".join(self.html.split())
        self.assertIn("flake:termux", docs)
        self.assertIn("--override-input", docs)
        self.assertIn("No se registra", docs)
        self.assertIn("reproducible", docs.lower())
        # La guía no debe pedir --impure como requisito general.
        self.assertNotIn("--impure", docs)

    def test_documentacion_de_red_y_reconciliacion_coincide_con_codigo(self):
        docs = " ".join(self.html.split())
        self.assertIn("http2 = false", docs)
        self.assertIn("http-connections = 2", docs)
        self.assertIn("termux-nix doctor", docs)
        self.assertIn("termux-nix reconcile", docs)
        self.assertIn("reconcile", (ROOT / "scripts" / "termux-nix-reconcile.py").read_text())


if __name__ == "__main__":
    unittest.main()
