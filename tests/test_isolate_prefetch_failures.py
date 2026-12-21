#!/usr/bin/env python3
"""Tests del aislamiento de fallos de prefetch dentro de un lote."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "isolate-prefetch-failures.py"

spec = importlib.util.spec_from_file_location("isolate_prefetch", SCRIPT)
ipf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ipf)


class IsolatePrefetchTests(unittest.TestCase):
    def setUp(self):
        self.packages = {
            "alpha": {"depends": ["beta"]},
            "beta": {"depends": []},
            "gamma": {"depends": ["alpha"]},
            "delta": {"depends": []},
        }

    def test_aisla_fallido_y_dependientes_del_lote(self):
        res = ipf.isolate(self.packages,
                          ["alpha", "beta", "gamma", "delta"], ["beta"])
        self.assertEqual(res["healthy"], ["delta"])
        self.assertEqual(res["isolated"], ["alpha", "beta", "gamma"])
        self.assertEqual(res["seeds"], ["beta"])
        self.assertEqual(res["reasons"]["beta"], "prefetch-failed")
        self.assertEqual(res["reasons"]["alpha"], "depends-on:beta")
        self.assertEqual(res["reasons"]["gamma"], "depends-on:beta")

    def test_fallido_fuera_del_lote_no_bloquea(self):
        res = ipf.isolate(self.packages, ["alpha", "beta"], ["delta"])
        self.assertEqual(res["healthy"], ["alpha", "beta"])
        self.assertEqual(res["isolated"], [])
        self.assertEqual(res["seeds"], [])

    def test_cli_escribe_out_batch_isolated_y_reporte(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            packages = base / "packages.json"
            packages.write_text(json.dumps(self.packages))
            batch = base / "batch.txt"
            batch.write_text("alpha\nbeta\ngamma\ndelta\n")
            failed = base / "failed.txt"
            failed.write_text("beta\n")
            out_batch = base / "healthy.txt"
            out_iso = base / "isolated.txt"
            report = base / "report.json"
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "--packages-json",
                 str(packages), "--batch-file", str(batch),
                 "--failed-names", str(failed),
                 "--out-batch", str(out_batch),
                 "--out-isolated", str(out_iso),
                 "--report", str(report)],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out_batch.read_text(), "delta\n")
            self.assertEqual(out_iso.read_text(), "alpha\nbeta\ngamma\n")
            doc = json.loads(report.read_text())
            self.assertEqual(doc["healthy"], 1)
            self.assertEqual(doc["isolated"], 3)
            self.assertEqual(doc["seeds"], ["beta"])

    def test_cli_incluye_failure_details_clasificados(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            packages = base / "packages.json"
            packages.write_text(json.dumps(self.packages))
            batch = base / "batch.txt"
            batch.write_text("alpha\nbeta\ngamma\ndelta\n")
            failed = base / "failed.txt"
            failed.write_text("beta\n")
            metrics = base / "metrics.json"
            metrics.write_text(json.dumps({"results": [
                {"name": "beta", "ok": False, "rc": 22,
                 "error_class": "permanent:http-404",
                 "error": "HTTP 404"},
                {"name": "delta", "ok": True},
            ]}))
            report = base / "report.json"
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "--packages-json",
                 str(packages), "--batch-file", str(batch),
                 "--failed-names", str(failed),
                 "--out-batch", str(base / "h.txt"),
                 "--out-isolated", str(base / "i.txt"),
                 "--metrics" if False else "--prefetch-metrics", str(metrics),
                 "--report", str(report)],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            doc = json.loads(report.read_text())
            details = doc["failure_details"]
            self.assertEqual(details["beta"]["error_class"],
                             "permanent:http-404")
            self.assertEqual(details["beta"]["reason"], "HTTP 404")
            self.assertEqual(details["alpha"]["error_class"],
                             "transient:dep-blocked")
            self.assertIn("depends-on:beta", details["alpha"]["reason"])
            self.assertNotIn("delta", details)

    def test_fallido_desconocido_falla_cerrado(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            packages = base / "packages.json"
            packages.write_text(json.dumps(self.packages))
            batch = base / "batch.txt"
            batch.write_text("alpha\n")
            failed = base / "failed.txt"
            failed.write_text("inexistente\n")
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "--packages-json",
                 str(packages), "--batch-file", str(batch),
                 "--failed-names", str(failed),
                 "--out-batch", str(base / "h.txt"),
                 "--out-isolated", str(base / "i.txt")],
                capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("ausentes del manifiesto", r.stderr)


if __name__ == "__main__":
    unittest.main()
