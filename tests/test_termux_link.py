#!/usr/bin/env python3
"""Tests del prototipo de activación S1."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-link.py"

spec = importlib.util.spec_from_file_location("termux_link", SCRIPT)
tl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tl)


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.base = base
        self.package = base / "package"
        (self.package / "bin").mkdir(parents=True)
        (self.package / "share" / "doc").mkdir(parents=True)
        (self.package / "bin" / "hello").write_text("#!/bin/sh\necho hi\n")
        (self.package / "share" / "doc" / "hello.txt").write_text("doc")
        self.prefix = base / "prefix"
        self.prefix.mkdir()
        self.journal = base / "journal"

    def tearDown(self):
        self.tmp.cleanup()

    def test_link_and_rollback(self):
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        self.assertTrue((self.prefix / "bin" / "hello").is_symlink())
        self.assertTrue((self.prefix / "share" / "doc" / "hello.txt").is_symlink())
        self.assertEqual(len(self.journal.read_text().splitlines()), 2)
        self.assertEqual(tl.rollback(self.journal), 0)
        self.assertFalse((self.prefix / "bin" / "hello").exists())
        self.assertFalse(self.journal.exists())

    def test_idempotent(self):
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        self.assertEqual(len(self.journal.read_text().splitlines()), 0)

    def test_collision(self):
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "hello").write_text("otro")
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 1)

    def _add_conffile(self, content="config original"):
        (self.package / "etc").mkdir()
        (self.package / "etc" / "foo.conf").write_text(content)
        control = self.package / "nix-support" / "control"
        control.mkdir(parents=True)
        (control / "conffiles").write_text(tl.TERMUX_PREFIX + "/etc/foo.conf\n")

    def test_conffile_is_copied_and_preserved(self):
        self._add_conffile()
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        target = self.prefix / "etc" / "foo.conf"
        self.assertTrue(target.is_file())
        self.assertFalse(target.is_symlink())
        target.write_text("editado por el usuario")
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        self.assertEqual(target.read_text(), "editado por el usuario")
        self.assertEqual(tl.rollback(self.journal), 0)
        self.assertTrue(target.exists(), "un conffile modificado no debe borrarse")

    def test_conffile_unmodified_is_rolled_back(self):
        self._add_conffile()
        self.assertEqual(tl.link(self.prefix, self.package, self.journal), 0)
        self.assertEqual(tl.rollback(self.journal), 0)
        self.assertFalse((self.prefix / "etc" / "foo.conf").exists())

    def _conffile_package(self, name, content):
        pkg = self.base / name
        (pkg / "etc").mkdir(parents=True)
        (pkg / "etc" / "foo.conf").write_text(content)
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True)
        (control / "conffiles").write_text(tl.TERMUX_PREFIX + "/etc/foo.conf\n")
        return pkg

    def test_upgrade_unmodified_replaces_and_rollback_restores(self):
        old = self._conffile_package("old", "v1")
        new = self._conffile_package("new", "v2")
        target = self.prefix / "etc" / "foo.conf"
        self.assertEqual(tl.link(self.prefix, old, self.journal), 0)
        self.assertEqual(target.read_text(), "v1")
        self.assertEqual(tl.link(self.prefix, new, self.journal, upgrade_from=old), 0)
        self.assertEqual(target.read_text(), "v2")
        self.assertEqual(tl.rollback(self.journal), 0)
        self.assertEqual(target.read_text(), "v1")

    def test_upgrade_modified_preserves_user_and_writes_dpkg_new(self):
        old = self._conffile_package("old", "v1")
        new = self._conffile_package("new", "v2")
        target = self.prefix / "etc" / "foo.conf"
        self.assertEqual(tl.link(self.prefix, old, self.journal), 0)
        target.write_text("usuario")
        self.assertEqual(tl.link(self.prefix, new, self.journal, upgrade_from=old), 0)
        self.assertEqual(target.read_text(), "usuario")
        self.assertEqual((target.parent / "foo.conf.dpkg-new").read_text(), "v2")
        self.assertEqual(tl.rollback(self.journal), 0)
        self.assertEqual(target.read_text(), "usuario")
        self.assertFalse((target.parent / "foo.conf.dpkg-new").exists())

    def test_upgrade_same_new_content_keeps_user_without_dpkg_new(self):
        old = self._conffile_package("old", "v1")
        same = self._conffile_package("same", "v1")
        target = self.prefix / "etc" / "foo.conf"
        self.assertEqual(tl.link(self.prefix, old, self.journal), 0)
        target.write_text("usuario")
        self.assertEqual(tl.link(self.prefix, same, self.journal, upgrade_from=old), 0)
        self.assertEqual(target.read_text(), "usuario")
        self.assertFalse((target.parent / "foo.conf.dpkg-new").exists())


    def test_rollback_rejects_malformed_journal_and_keeps_it(self):
        for label, body in (
                ("syntax", "{truncado\n"),
                ("top-level", "[]\n"),
                ("sin-path", '{"kind": "symlink"}\n'),
                ("kind", '{"kind": "desconocido", "path": "/tmp/x"}\n'),
                ("sha", '{"kind": "conffile", "path": "/tmp/x"}\n')):
            with self.subTest(label=label):
                journal = self.base / f"bad-{label}.journal"
                journal.write_text(body, encoding="utf-8")
                self.assertEqual(tl.rollback(journal), 1)
                self.assertEqual(journal.read_text(), body)
                self.assertFalse((self.prefix / "bin" / "hello").exists())

    def test_rollback_oserror_reports_and_keeps_journal(self):
        journal = self.base / "broken-backup.journal"
        journal.write_text(
            '{"kind": "conffile-replaced", "path": "/tmp/x", '
            '"sha256": "0", "backup": "/no/existe"}\n',
            encoding="utf-8")
        target = self.base / "target"
        target.write_text("user")
        record = {
            "kind": "conffile-replaced", "path": str(target),
            "sha256": __import__("hashlib").sha256(b"user").hexdigest(),
            "backup": str(self.base / "no-existe-backup"),
        }
        journal.write_text(__import__("json").dumps(record) + "\n",
                            encoding="utf-8")
        self.assertEqual(tl.rollback(journal), 1)
        self.assertTrue(journal.is_file())
        self.assertEqual(target.read_text(), "user")


if __name__ == "__main__":
    unittest.main()
