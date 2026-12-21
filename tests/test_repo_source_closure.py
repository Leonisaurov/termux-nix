#!/usr/bin/env python3
"""Tests del cierre transitivo de fuentes permitidas (repo-source-closure.py)."""
import importlib.util
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "repo-source-closure.py"


def _load():
    spec = importlib.util.spec_from_file_location(
        "repo_source_closure", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()


class SourceClosureTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            ["python3", str(SCRIPT), *args],
            capture_output=True, text=True)

    def test_tur_incluye_main_x11_y_on_device(self):
        rs = mod._load_repo_sources()
        doc = rs.load_config(ROOT / "sources" / "repos.json")
        self.assertEqual(
            mod.closure_sources(doc, "termux-tur"),
            ["termux-main", "termux-tur", "termux-tur-on-device",
             "termux-x11"])

    def test_hacking_incluye_root_y_x11_transitivos(self):
        proc = self.run_cli("--gate", "tur-hacking")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.strip().split(","),
            ["termux-main", "termux-root", "termux-tur",
             "termux-tur-hacking", "termux-tur-on-device", "termux-x11"])

    def test_gates_tur_componentes(self):
        for gate, expected in {
            "tur-continuous": ["termux-main", "termux-tur-continuous"],
            "tur-multilib": ["termux-main", "termux-tur-multilib"],
            "tur-nightly": ["termux-main", "termux-tur-nightly"],
        }.items():
            proc = self.run_cli("--gate", gate)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip().split(","), expected)

    def test_salida_json_y_alias(self):
        proc = self.run_cli("--source", "tur", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["source"], "termux-tur")
        self.assertEqual(doc["sources_arg"], ",".join(doc["closure"]))

    def test_gate_o_fuente_desconocida_falla_cerrado(self):
        proc = self.run_cli("--gate", "noexiste")
        self.assertNotEqual(proc.returncode, 0)
        proc = self.run_cli("--source", "noexiste")
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
