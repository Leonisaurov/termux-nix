#!/usr/bin/env python3
"""Tests de la elección de un path verificable en un índice parcial."""
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pick-verifiable-path.py"


def narinfo(index: Path, name: str, refs: list[str], size: int = 10) -> None:
    (index / (name.split("-")[0] + ".narinfo")).write_text(
        f"StorePath: /data/data/com.termux/files/usr/nix/store/{name}\n"
        f"URL: https://example.invalid/{name}.nar.xz\n"
        f"NarSize: {size}\n"
        f"References: {' '.join(refs)}\n")


class PickTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.index = Path(tmp.name)

    def run_pick(self, prefer=None):
        cmd = ["python3", str(SCRIPT), str(self.index)]
        if prefer:
            cmd.append(prefer)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return proc.stdout.strip()

    def test_sin_indice_completo(self):
        narinfo(self.index, "aaaa-a-1", ["bbbb-b-1"])
        self.assertEqual(self.run_pick(), "NONE")

    def test_elige_un_cierre_completo(self):
        narinfo(self.index, "aaaa-a-1", ["bbbb-b-1"])
        narinfo(self.index, "bbbb-b-1", [])
        self.assertIn(self.run_pick().rsplit("/", 1)[-1], {"aaaa-a-1", "bbbb-b-1"})

    def test_prefiere_el_nombre(self):
        narinfo(self.index, "aaaa-small-1", [])
        narinfo(self.index, "cccc-termux-hello-1", [])
        self.assertEqual(self.run_pick("termux-hello").rsplit("/", 1)[-1],
                         "cccc-termux-hello-1")

    def test_ciclo_cuenta_como_completo(self):
        narinfo(self.index, "aaaa-a-1", ["bbbb-b-1"])
        narinfo(self.index, "bbbb-b-1", ["aaaa-a-1"])
        self.assertNotEqual(self.run_pick(), "NONE")


if __name__ == "__main__":
    unittest.main()
