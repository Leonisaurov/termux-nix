#!/usr/bin/env python3
"""Tests de failure-policy.py: clasificación, backoff persistente y CLI."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "failure-policy.py"

spec = importlib.util.spec_from_file_location("failure_policy", SCRIPT)
fp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fp)


class FailurePolicyTests(unittest.TestCase):
    def test_clasifica_permanentes_y_transitorios(self):
        for text in ("HTTP 404 Not Found", "curl: (22) 410 Gone",
                     "hash mismatch for foo.deb",
                     "storePath abc != esperado def"):
            klass, _ = fp.classify_error(text)
            self.assertTrue(fp.is_permanent(klass), (text, klass))
        for text in ("HTTP 403 Forbidden", "HTTP 429 Too Many Requests",
                     "HTTP 503 Service Unavailable",
                     "Connection timed out", "connection reset by peer",
                     "Could not resolve host"):
            klass, _ = fp.classify_error(text)
            self.assertTrue(fp.is_transient(klass), (text, klass))
            self.assertFalse(fp.is_permanent(klass))
        klass, _ = fp.classify_error("fallo raro", rc=124)
        self.assertTrue(klass.startswith("transient:"))

    def test_record_conserva_historial_y_aplica_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "failed.tsv"
            # Forma legacy de 3 columnas -> se normaliza a 7.
            path.write_text("legacy\t2026-01-01T00:00:00Z\tx86_64\n")
            s1 = fp.record_failures(
                path, "x86_64",
                [{"name": "a", "reason": "HTTP 404"},
                 {"name": "b", "reason": "HTTP 429"},
                 {"name": "legacy", "reason": "timeout"}],
                now="2026-06-01T00:00:00Z")
            rows = {r.split("\t")[0]: r.split("\t") for r in
                    path.read_text().splitlines()}
            self.assertEqual(len(rows["a"]), 7)
            self.assertTrue(rows["a"][3].startswith("permanent:"))
            self.assertEqual(rows["a"][5], "")
            self.assertEqual(rows["b"][4], "1")
            self.assertEqual(rows["b"][5], "2026-06-01T00:05:00Z")
            self.assertEqual(rows["legacy"][1], "2026-01-01T00:00:00Z")
            self.assertEqual(rows["legacy"][4], "2")
            self.assertEqual(s1["permanent"], 1)
            self.assertEqual(s1["recoverable"], 2)
            self.assertEqual(s1["retry_due"], 0)  # ambos con backoff futuro
            # Segundo intento de b: conserva first_failed_at y duplica espera.
            s2 = fp.record_failures(
                path, "x86_64", [{"name": "b", "reason": "HTTP 429"}],
                now="2026-06-01T00:11:00Z")
            rows = {r.split("\t")[0]: r.split("\t") for r in
                    path.read_text().splitlines()}
            self.assertEqual(rows["b"][1], "2026-06-01T00:00:00Z")
            self.assertEqual(rows["b"][4], "2")
            self.assertEqual(rows["b"][5], "2026-06-01T00:21:00Z")
            self.assertEqual(s2["retry_due"], 1)
            # done-file elimina resueltos.
            done = Path(tmp) / "done.tsv"
            done.write_text("a\t/x\tx86_64\t1\tsha\tr\t\n")
            fp.record_failures(path, "x86_64", [], done_file=done,
                               now="2026-06-01T00:07:00Z")
            names = [l.split("\t")[0] for l in path.read_text().splitlines()]
            self.assertNotIn("a", names)

    def test_cli_classify_record_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "failed.tsv"
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "classify", "--text",
                 "HTTP 404"], capture_output=True, text=True, check=True)
            self.assertTrue(json.loads(r.stdout)["permanent"])
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "record", "--failed-file",
                 str(path), "--arch", "x86_64", "--now",
                 "2026-06-01T00:00:00Z", "--record", "x\tHTTP 503\t"],
                capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r.stdout)["recoverable"], 1)
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "summary", "--failed-file",
                 str(path), "--arch", "x86_64", "--now",
                 "2026-06-01T00:10:00Z"],
                capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r.stdout)["retry_due"], 1)


if __name__ == "__main__":
    unittest.main()
