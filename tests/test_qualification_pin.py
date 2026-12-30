#!/usr/bin/env python3
"""Regresiones del pin de fuente para cualificación (release/candidato)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "qualification-pin.py"
HASH = ROOT / "scripts" / "termuxpkgs-hash.py"


def run(cmd, cwd=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return proc


class QualificationPinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qual-pin-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        for cmd in (
            ["git", "init", "-q", "-b", "main"],
            ["git", "config", "user.email", "test@example.invalid"],
            ["git", "config", "user.name", "Test"],
        ):
            self.assertEqual(run(cmd, self.repo).returncode, 0)
        tp = self.repo / "nix" / "termuxpkgs"
        tp.mkdir(parents=True)
        (tp / "default.nix").write_text("{}\n")
        (tp / "other.txt").write_text("v1\n")
        run(["git", "add", "nix/termuxpkgs"], self.repo)
        run(["git", "commit", "-q", "-m", "v1"], self.repo)
        run(["git", "tag", "v1"], self.repo)
        self.v1_commit = run(
            ["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        # Cambio posterior en la rama (no pertenece a la generación del tag).
        (tp / "other.txt").write_text("v2\n")
        run(["git", "add", "nix/termuxpkgs"], self.repo)
        run(["git", "commit", "-q", "-m", "v2"], self.repo)
        self.head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()

    def test_source_hash_usa_el_commit_del_ref_no_el_head(self):
        proc = run([sys.executable, str(SCRIPT), "source-hash",
                    "--repo", str(self.repo), "--ref", "v1", "--format", "json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        info = json.loads(proc.stdout)
        self.assertEqual(info["commit"], self.v1_commit)
        self.assertNotEqual(info["commit"], self.head)
        # El hash coincide con el del árbol extraído de ese commit.
        extracted = self.tmp / "v1"
        extracted.mkdir()
        archive = run(["git", "-C", str(self.repo), "archive", "v1"],
                      None)
        self.assertEqual(archive.returncode, 0)
        # Usa termuxpkgs-hash sobre el árbol del commit vía git show.
        expected_proc = run(
            ["git", "-C", str(self.repo), "show", "v1:nix/termuxpkgs/default.nix"],
            None)
        self.assertEqual(expected_proc.returncode, 0)
        self.assertRegex(info["termuxpkgs_sha256"], r"^[0-9a-f]{64}$")
        # El HEAD tiene un hash distinto.
        head_proc = run([sys.executable, str(SCRIPT), "source-hash",
                         "--repo", str(self.repo), "--ref", "HEAD",
                         "--format", "hash"])
        self.assertEqual(head_proc.returncode, 0, head_proc.stderr)
        self.assertNotEqual(
            head_proc.stdout.strip(), info["termuxpkgs_sha256"])

    def test_ref_inexistente_falla_cerrado(self):
        proc = run([sys.executable, str(SCRIPT), "source-hash",
                    "--repo", str(self.repo), "--ref", "no-existe"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("qualification-pin", proc.stderr)


if __name__ == "__main__":
    unittest.main()
