#!/usr/bin/env python3
"""Tests del motor de activación S1 en bash (termux-nix-activate)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"


class ActivationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True)
        self.journal = self.base / "activation.tsv"
        self.env = {**os.environ, "PREFIX": str(self.prefix)}

    def tearDown(self):
        self._tmp.cleanup()

    def generation(self, name, files, conffiles=()):
        gen = self.store / name
        for rel, content in files.items():
            path = gen / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if conffiles:
            control = gen / "nix-support" / "control"
            control.mkdir(parents=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
        return gen

    def run_engine(self, gen=None, *args, rollback=False, check=True):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        result = subprocess.run(cmd, env=self.env, capture_output=True,
                                text=True, check=False)
        if check and result.returncode != 0:
            self.fail(f"motor falló ({result.returncode}):\n{result.stdout}\n{result.stderr}")
        return result

    def test_link_and_rollback(self):
        gen = self.generation("abc-pkg", {"bin/tool": "#!/bin/sh\n",
                                         "share/doc/tool.txt": "doc"})
        self.run_engine(gen)
        tool = self.prefix / "bin" / "tool"
        self.assertTrue(tool.is_symlink())
        self.assertEqual(os.readlink(tool), str(gen / "bin" / "tool"))
        self.assertTrue((self.prefix / "share/doc/tool.txt").is_symlink())
        self.run_engine(rollback=True)
        self.assertFalse(tool.exists() or tool.is_symlink())
        self.assertFalse((self.prefix / "share/doc/tool.txt").exists())
        self.assertFalse(self.journal.exists())

    def test_active_journal_requires_revert(self):
        old = self.generation("abc-old", {"bin/old": "old"})
        new = self.generation("def-new", {"bin/new": "new"})
        self.run_engine(old)
        result = self.run_engine(new, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("usa --revert", result.stderr)
        self.run_engine(new, "--revert")
        self.assertFalse((self.prefix / "bin/old").exists())
        self.assertTrue((self.prefix / "bin/new").is_symlink())

    def test_collision_fail(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("colisión", result.stderr)
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")

    def test_collision_keep_records_and_preserves(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        self.run_engine(gen, "--on-collision", "keep")
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")
        self.assertIn("collision", self.journal.read_text())

    def test_collision_replace_and_rollback_restores(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        self.run_engine(gen, "--on-collision", "replace")
        target = self.prefix / "bin/tool"
        self.assertTrue(target.is_symlink())
        self.run_engine(rollback=True)
        self.assertFalse(target.is_symlink())
        self.assertEqual(target.read_text(), "APT")

    def test_conffile_user_change_survives_rollback(self):
        gen = self.generation("abc-pkg", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        self.run_engine(gen)
        target = self.prefix / "etc/foo.conf"
        self.assertTrue(target.is_file())
        self.assertFalse(target.is_symlink())
        target.write_text("usuario")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "usuario")

    def test_conffile_unmodified_removed_on_rollback(self):
        gen = self.generation("abc-pkg", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        self.run_engine(gen)
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "etc/foo.conf").exists())

    def test_upgrade_3way_unmodified_replaces_and_rollback(self):
        old = self.generation("abc-old", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        new = self.generation("def-new", {"etc/foo.conf": "v2"},
                              conffiles=["etc/foo.conf"])
        target = self.prefix / "etc/foo.conf"
        target.parent.mkdir(parents=True)
        target.write_text("v1")
        self.run_engine(new, "--upgrade-from", str(old))
        self.assertEqual(target.read_text(), "v2")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "v1")

    def test_upgrade_3way_user_modified_writes_dpkg_new(self):
        old = self.generation("abc-old", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        new = self.generation("def-new", {"etc/foo.conf": "v2"},
                              conffiles=["etc/foo.conf"])
        target = self.prefix / "etc/foo.conf"
        target.parent.mkdir(parents=True)
        target.write_text("usuario")
        self.run_engine(new, "--upgrade-from", str(old))
        self.assertEqual(target.read_text(), "usuario")
        self.assertEqual((self.prefix / "etc/foo.conf.dpkg-new").read_text(), "v2")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "usuario")
        self.assertFalse((self.prefix / "etc/foo.conf.dpkg-new").exists())

    def test_dry_run_changes_nothing(self):
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        self.run_engine(gen, "--dry-run")
        self.assertFalse((self.prefix / "bin/tool").exists())
        self.assertIn("symlink", self.journal.read_text())

    def test_created_dirs_removed_on_rollback(self):
        gen = self.generation("abc-pkg", {"deep/dir/tool": "x"})
        self.run_engine(gen)
        self.assertTrue((self.prefix / "deep/dir").is_dir())
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "deep").exists())

    def test_generation_outside_store_is_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "tool").write_text("x")
        result = self.run_engine(outside, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("debe estar en", result.stderr)


if __name__ == "__main__":
    unittest.main()
