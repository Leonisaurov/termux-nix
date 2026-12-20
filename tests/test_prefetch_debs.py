#!/usr/bin/env python3
"""Tests del prefetch paralelo de .deb (M21/perf)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFETCH = ROOT / "scripts" / "prefetch-debs.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"

spec = importlib.util.spec_from_file_location("prefetch_debs", PREFETCH)
pf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pf)

gen_spec = importlib.util.spec_from_file_location("gen_flake_pf", GEN_FLAKE)
gen = importlib.util.module_from_spec(gen_spec)
gen_spec.loader.exec_module(gen)


class PrefetchDebsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        pkg = {
            "pname": "hello", "version": "1:2.0~rc1", "arch": "x86_64",
            "system": "x86_64-android",
            "url": "https://example.invalid/hello.deb",
            "sha256": "a" * 64, "depends": [],
        }
        self.packages = self.base / "packages.json"
        self.packages.write_text(json.dumps({"hello": pkg}))
        self.batch = self.base / "batch.txt"
        self.batch.write_text("hello\n")

    def test_safe_version(self):
        self.assertEqual(pf.safe_version("1:2.0~rc1"), "1_2.0_rc1")
        self.assertEqual(pf.safe_version("1.0"), "1.0")

    def test_prefetch_one_reusa_store_existing(self):
        name = "hello"
        pkg = json.loads(self.packages.read_text())[name]
        safe = pf.safe_version(pkg["version"])
        deb_name = f"termux-{pkg['pname']}-{safe}-{pkg['arch']}.deb"
        expected = gen.fixed_flat_path(deb_name, pkg["sha256"])
        store = self.base / "store"
        store.mkdir()
        (store / Path(expected).name).write_text("deb")
        res = pf.prefetch_one("/nonexistent/nix", pkg["url"], name, deb_name,
                              pkg["sha256"], expected, str(store), 10)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["reused"])
        self.assertEqual(res["rc"], 0)
        self.assertGreater(res["size"], 0)

    def test_cli_prefetch_ok_y_metrics(self):
        pkg = json.loads(self.packages.read_text())["hello"]
        safe = pf.safe_version(pkg["version"])
        deb_name = f"termux-{pkg['pname']}-{safe}-{pkg['arch']}.deb"
        expected = gen.fixed_flat_path(deb_name, pkg["sha256"])
        fake_nix = self.base / "nix"
        fake_nix.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' '{{\"storePath\":\"{expected}\",\"hash\":\"sha256-x\"}}'\n")
        fake_nix.chmod(0o755)
        store = self.base / "store"
        store.mkdir()
        metrics = self.base / "metrics.json"
        r = subprocess.run(
            [sys.executable, str(PREFETCH), "--packages-json",
             str(self.packages), "--arch", "x86_64", "--batch-file",
             str(self.batch), "--jobs", "2", "--nix", str(fake_nix),
             "--store-dir", str(store), "--metrics-out", str(metrics)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["packages"], 1)
        self.assertEqual(out["ok"], 1)
        self.assertEqual(out["failed"], 0)
        doc = json.loads(metrics.read_text())
        self.assertEqual(doc["jobs"], 2)
        self.assertEqual(doc["results"][0]["expected_path"], expected)

    def test_cli_reintenta_hasta_exito(self):
        pkg = json.loads(self.packages.read_text())["hello"]
        safe = pf.safe_version(pkg["version"])
        deb_name = f"termux-{pkg['pname']}-{safe}-{pkg['arch']}.deb"
        expected = gen.fixed_flat_path(deb_name, pkg["sha256"])
        counter = self.base / "counter"
        fake_nix = self.base / "nix"
        fake_nix.write_text(
            "#!/bin/sh\n"
            f"c=$(cat '{counter}' 2>/dev/null || echo 0); c=$((c+1)); echo $c > '{counter}'\n"
            "if [ \"$c\" -lt 2 ]; then echo '404 transitorio' >&2; exit 1; fi\n"
            f"printf '%s\\n' '{{\"storePath\":\"{expected}\",\"hash\":\"sha256-x\"}}'\n")
        fake_nix.chmod(0o755)
        store = self.base / "store"
        store.mkdir()
        metrics = self.base / "metrics.json"
        r = subprocess.run(
            [sys.executable, str(PREFETCH), "--packages-json",
             str(self.packages), "--arch", "x86_64", "--batch-file",
             str(self.batch), "--jobs", "1", "--nix", str(fake_nix),
             "--store-dir", str(store), "--retries", "2", "--retry-delay",
             "0", "--metrics-out", str(metrics)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(metrics.read_text())
        self.assertEqual(doc["ok"], 1)
        self.assertEqual(doc["failed"], 0)
        self.assertEqual(counter.read_text().strip(), "2")

    def test_cli_partial_reporta_fallidos_y_no_aborta(self):
        fake_nix = self.base / "nix"
        fake_nix.write_text("#!/bin/sh\necho '404 permanente' >&2\nexit 1\n")
        fake_nix.chmod(0o755)
        store = self.base / "store"
        store.mkdir()
        failed_out = self.base / "failed.txt"
        metrics = self.base / "metrics.json"
        r = subprocess.run(
            [sys.executable, str(PREFETCH), "--packages-json",
             str(self.packages), "--arch", "x86_64", "--batch-file",
             str(self.batch), "--jobs", "1", "--nix", str(fake_nix),
             "--store-dir", str(store), "--retries", "1",
             "--retry-delay", "0", "--partial",
             "--failed-out", str(failed_out),
             "--metrics-out", str(metrics)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["failed"], 1)
        self.assertEqual(failed_out.read_text(), "hello\n")
        doc = json.loads(metrics.read_text())
        self.assertEqual(doc["failed_names"], ["hello"])
        self.assertIn("404 permanente", r.stderr)

    def test_cli_falla_si_store_path_no_coincide(self):
        fake_nix = self.base / "nix"
        fake_nix.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' '{\"storePath\":\"/data/x/store/otro\",\"hash\":\"x\"}'\n")
        fake_nix.chmod(0o755)
        store = self.base / "store"
        store.mkdir()
        r = subprocess.run(
            [sys.executable, str(PREFETCH), "--packages-json",
             str(self.packages), "--arch", "x86_64", "--batch-file",
             str(self.batch), "--jobs", "1", "--nix", str(fake_nix),
             "--store-dir", str(store)],
            capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("storePath", r.stderr)


if __name__ == "__main__":
    unittest.main()
