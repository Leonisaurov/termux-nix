#!/usr/bin/env python3
"""Tests de los comandos pkg que no necesitan Nix real.

Se ejecuta `bash scripts/termux-nix pkg ...` con PREFIX apuntando a un prefijo
temporal y un nix-env falso que simula un perfil vacío.
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"


class PkgFrontendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name) / "usr"
        (self.prefix / "nix" / "etc").mkdir(parents=True)
        (self.prefix / "nix" / "var" / "nix" / "profiles" / "default" / "bin").mkdir(parents=True)
        profile = self.prefix / "nix" / "var" / "nix" / "profiles" / "default"
        fake = profile / "bin" / "nix-env"
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
        self.store = self.prefix / "nix" / "store"
        self.foo = self.store / ("a" * 32 + "-termux-foo-1.2-x86_64")
        (self.foo / "bin").mkdir(parents=True)
        (self.foo / "bin" / "foo").write_text("#!/bin/sh\n")
        (self.foo / "nix-support").mkdir()
        (self.foo / "nix-support" / "termux-meta").write_text(
            "pkg=foo\nversion=1.2\narch=x86_64\n")
        (self.prefix / "nix" / "etc" / "catalog.tsv").write_text(
            f"foo\t1.2\t{self.foo}\nbar\t2.0\t{self.store / ('b' * 32 + '-termux-bar-2.0-x86_64')}\n")

    def run_pkg(self, *args):
        env = dict(os.environ, PREFIX=str(self.prefix))
        return subprocess.run(["bash", str(SCRIPT), "pkg", *args],
                              capture_output=True, text=True, env=env)

    def test_search(self):
        proc = self.run_pkg("search", "^foo$")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("foo", proc.stdout)
        self.assertIn("1.2", proc.stdout)

    def test_info(self):
        proc = self.run_pkg("info", "foo")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("nombre:    foo", proc.stdout)
        self.assertIn("versión:   1.2", proc.stdout)
        self.assertIn("instalado: no", proc.stdout)

    def test_files(self):
        proc = self.run_pkg("files", "foo")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.split(), ["bin", "bin/foo"])

    def test_install_desconocido_falla(self):
        proc = self.run_pkg("install", "no-existe")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no está en el catálogo", proc.stderr)

    def test_list_installed_usa_el_perfil(self):
        proc = self.run_pkg("list-installed")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
