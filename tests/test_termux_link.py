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


if __name__ == "__main__":
    unittest.main()
