#!/usr/bin/env python3
"""Tests de pacman-compare.py (normalización, comparación e importación)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pacman-compare.py"

spec = importlib.util.spec_from_file_location("pacman_compare", SCRIPT)
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


class PacmanCompareTests(unittest.TestCase):
    def test_source_summary_reports_index_package_count(self):
        summary = pc._source_summary({
            "format": "debian", "snapshot": "snap", "meta": {},
            "packages": {"one": {}, "two": {}}, "verified": True,
        })
        self.assertEqual(summary["package_count"], 2)
        self.assertTrue(summary["verified"])

    def test_normaliza_epoch_y_release_de_empaquetado(self):
        self.assertEqual(pc.normalize_apt_version("2:1.11-2-0"), "1.11-2")
        self.assertEqual(pc.normalize_pacman_version("1:2.3.4-5.1"), "2.3.4")
        self.assertEqual(pc._canonical_version("1.4rc5"), "14rc5")
        self.assertEqual(pc._canonical_version("1.4.rc5"), "14rc5")
        self.assertEqual(pc._canonical_version("3.0.0b1"), "300b1")
        self.assertEqual(pc._canonical_version("3.0.0.b1"), "300b1")

    def test_compare_component_separa_formato_de_version_real(self):
        mc = pc._load_multirepo()
        apt = {"packages": {
            "same": {"version": "1.0-1", "provides": []},
            "fmt": {"version": "1.4rc5-13", "provides": []},
            "older": {"version": "1.0-1", "provides": []},
            "prov": {"version": "1.0-1", "provides": [["lib", None, None]]},
            "apt-only": {"version": "1.0-1", "provides": []},
        }}
        pac = {"packages": {
            "same": {"version": "1.0-1", "provides": []},
            "fmt": {"version": "1.4.rc5-13", "provides": []},
            "older": {"version": "2.0-1", "provides": []},
            "prov": {"version": "1.0-1", "provides": [
                ["lib", "<", "2.0"], ["otro", None, None]]},
            "pac-only": {"version": "1.0-1", "provides": []},
        }}
        res = pc.compare_component(mc, apt, pac)
        self.assertEqual(res["apt_count"], 5)
        self.assertEqual(res["pacman_count"], 5)
        self.assertEqual(res["common"], 4)
        self.assertEqual(res["apt_only"], ["apt-only"])
        self.assertEqual(res["pacman_only"], ["pac-only"])
        self.assertEqual(res["format_only_version_diff"], 1)
        self.assertEqual(res["real_version_diff_count"], 1)
        self.assertEqual(res["pacman_newer_count"], 1)
        self.assertEqual(res["pacman_older_count"], 0)
        self.assertEqual([d["name"] for d in res["version_diff"]], ["older"])
        self.assertEqual([d["name"] for d in res["provides_diff"]], ["prov"])

    def test_import_sin_nombres_exclusivos_no_ejecuta_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "import.json"
            doc = pc.run_selective_import(
                Path("sources/repos.json"), Path(tmp), "x86_64",
                Path(tmp), out, ["termux-pacman-main"], [])
            self.assertTrue(doc["skipped"])
            self.assertTrue(out.is_file())
            self.assertEqual(doc["counts"]["selected_packages"], 0)


if __name__ == "__main__":
    unittest.main()
