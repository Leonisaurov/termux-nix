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

    def test_remove_essential_requires_force(self):
        (self.prefix / "nix" / "etc" / "essential.txt").write_text("foo\n")
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            f"  *--out-path*) echo '{self.foo}' ;;\n"
            "  *-q*) echo 'foo-1.2' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        proc = self.run_pkg("remove", "foo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Essential", proc.stderr)
        # Un patrón que no es el nombre exacto tampoco lo cuela: o casa
        # con lo instalado y salta la guarda, o no casa y se rechaza.
        proc = self.run_pkg("remove", "f?o")
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue("Essential" in proc.stderr or "no instalado" in proc.stderr,
                        proc.stderr)

    def test_version_newer_debian_epoch(self):
        # Extrae las funciones del script (sin ejecutar main) y comprueba el
        # comparador: con epoch manda el epoch; '~' ordena antes.
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        cases = [
            ("1:1.0", "9.9", 0),    # instalado con epoch mayor: no sube
            ("1.9", "1.10", 1),     # instalado menor: sí hay upgrade
            ("1.2", "1.2~rc1", 0),  # 1.2 > 1.2~rc1: no "sube" a la rc
            ("1.2~rc1", "1.2", 1),
        ]
        for have, cand, want_rc in cases:
            proc = subprocess.run(
                ["bash", "-c", src + f'\nversion_newer "$1" "$2"',
                 "bash", have, cand],
                capture_output=True, text=True,
                env=dict(os.environ, PREFIX=str(self.prefix)))
            self.assertEqual(proc.returncode, want_rc,
                             f"{have} vs {cand}: {proc.stderr}")

    def test_install_conflict_rejected(self):
        bar = self.store / ("c" * 32 + "-termux-bar-1.0-x86_64")
        (bar / "nix-support").mkdir(parents=True)
        (bar / "nix-support" / "termux-meta").write_text(
            "pkg=bar\nversion=1.0\narch=x86_64\n")
        cand = self.store / ("d" * 32 + "-termux-cand-2.0-x86_64")
        (cand / "nix-support" / "control").mkdir(parents=True)
        (cand / "nix-support" / "termux-meta").write_text(
            "pkg=cand\nversion=2.0\narch=x86_64\n")
        (cand / "nix-support" / "control" / "conflicts").write_text("bar\n")
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text() + f"cand\t2.0\t{cand}\n")
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            f"  *--out-path*) echo '{bar}' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        proc = self.run_pkg("install", "cand")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("conflicto:", proc.stderr)
        self.assertIn("Conflicts", proc.stderr)

    def test_list_installed_usa_el_perfil(self):
        proc = self.run_pkg("list-installed")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
