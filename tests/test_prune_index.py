#!/usr/bin/env python3
"""Tests de scripts/prune-index.py (poda de narinfos históricos colgantes)."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prune-index.py"


def load_module():
    spec = importlib.util.spec_from_file_location("prune_index", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_narinfo(index: Path, h: str, name: str, refs: tuple[str, ...] = ()) -> Path:
    text = (
        f"StorePath: /data/data/com.termux/files/usr/nix/store/{h}-{name}\n"
        "URL: http://example.invalid/nar\n"
        f"References: {' '.join(refs)}\n"
    )
    p = index / f"{h}.narinfo"
    p.write_text(text)
    return p


class PruneIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "index"
        self.index.mkdir()
        self.done = self.root / "done.tsv"

    def test_historico_colgante_se_poda_y_propaga(self):
        # a -> b -> c; c falta. a y b son históricos (no checkpoint).
        write_narinfo(self.index, "a" * 32, "termux-a-1-x86_64",
                      ("b" * 32 + "-termux-b-1-x86_64",))
        write_narinfo(self.index, "b" * 32, "termux-b-1-x86_64",
                      ("c" * 32 + "-termux-c-1-x86_64",))
        self.done.write_text("")
        result = self.mod.prune(self.index, self.done, "x86_64")
        self.assertEqual(result["pruned_count"], 2)
        self.assertEqual(result["protected_dangling"], [])
        self.assertFalse((self.index / ("a" * 32 + ".narinfo")).exists())
        self.assertFalse((self.index / ("b" * 32 + ".narinfo")).exists())

    def test_protegido_colgante_es_error(self):
        write_narinfo(self.index, "d" * 32, "termux-d-1-x86_64",
                      ("e" * 32 + "-termux-e-1-x86_64",))
        self.done.write_text(
            f"d\t/data/data/com.termux/files/usr/nix/store/{'d' * 32}-termux-d-1-x86_64\tx86_64\n")
        result = self.mod.prune(self.index, self.done, "x86_64")
        self.assertEqual(result["pruned_count"], 0)
        self.assertTrue(result["protected_dangling"])
        self.assertTrue((self.index / ("d" * 32 + ".narinfo")).exists())

    def test_valido_y_protegido_se_conservan(self):
        write_narinfo(self.index, "1" * 32, "termux-ok-1-x86_64")
        write_narinfo(self.index, "2" * 32, "termux-dep-1-x86_64")
        write_narinfo(self.index, "3" * 32, "termux-top-1-x86_64",
                      ("2" * 32 + "-termux-dep-1-x86_64",))
        self.done.write_text(
            f"top\t/data/data/com.termux/files/usr/nix/store/{'3' * 32}-termux-top-1-x86_64\tx86_64\n")
        result = self.mod.prune(self.index, self.done, "x86_64")
        self.assertEqual(result["pruned_count"], 0)
        self.assertEqual(result["remaining"], 3)
        self.assertEqual(result["protected_dangling"], [])

    def test_cli_sale_1_si_protegido_colgante(self):
        write_narinfo(self.index, "4" * 32, "termux-x-1-x86_64",
                      ("f" * 32 + "-termux-y-1-x86_64",))
        self.done.write_text(
            f"x\t/data/data/com.termux/files/usr/nix/store/{'4' * 32}-termux-x-1-x86_64\tx86_64\n")
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--index-dir", str(self.index),
             "--checkpoint", str(self.done), "--arch", "x86_64"],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("referencias sin narinfo", proc.stderr)


if __name__ == "__main__":
    unittest.main()
