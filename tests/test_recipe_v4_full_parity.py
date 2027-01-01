#!/usr/bin/env python3
"""Tests de la comparación Nix batcheada del catálogo v4 completo."""
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify-recipe-v4-full-parity.py"

FAKE_NIX = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
log = os.environ.get("FAKE_NIX_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1:] == ["--version"]:
    print("nix (Nix) 2.36.0")
    sys.exit(0)
if "eval" in sys.argv:
    store = Path(os.environ["FAKE_STORE_DIR"])
    store.mkdir(parents=True, exist_ok=True)
    for name, content in json.loads(
            Path(os.environ["FAKE_DRVS_JSON"]).read_text()).items():
        (store / name).write_text(content)
    doc = json.loads(Path(os.environ["FAKE_EVAL_JSON"]).read_text())
    if any("#checks." in a for a in sys.argv):
        sys.stdout.write(json.dumps(doc.get("checks") or {}))
    else:
        sys.stdout.write(json.dumps(doc.get("packages") or {}))
    sys.exit(0)
sys.exit("fake nix: orden no soportada")
'''


class FullParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rv4-full-parity-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))
        self.store = self.tmp / "store"
        self.flake = self.tmp / "flake"
        self.flake.mkdir()
        self.nix = self.tmp / "nix"
        self.nix.write_text(FAKE_NIX)
        self.nix.chmod(0o755)
        self.drv_hello = "/data/data/com.termux/files/usr/nix/store/" \
            + "a" * 32 + "-termux-hello-1.0-x86_64.drv"
        self.out_hello = self.drv_hello[:-4]
        self.drv_bash = "/data/data/com.termux/files/usr/nix/store/" \
            + "b" * 32 + "-termux-bash-5.3-x86_64.drv"
        self.out_bash = self.drv_bash[:-4]
        self.drv_vim_base = "/data/data/com.termux/files/usr/nix/store/" \
            + "c" * 32 + "-termux-vim-9.2-x86_64.drv"
        self.out_vim_base = self.drv_vim_base[:-4]
        self.drv_vim_wrap = "/data/data/com.termux/files/usr/nix/store/" \
            + "d" * 32 + "-termux-vim-9.2-x86_64-termux-repair.drv"
        self.out_vim_wrap = self.drv_vim_wrap[:-4]
        content_hello = f'Derive([("out","{self.out_hello}","","")],[],[],"x86_64-android","/b",[],[("out","{self.out_hello}")])'
        content_bash = f'Derive([("out","{self.out_bash}","","")],[],[],"x86_64-android","/b",[],[("out","{self.out_bash}")])'
        content_vim = f'Derive([("out","{self.out_vim_base}","","")],[],[],"x86_64-android","/b",[],[("out","{self.out_vim_base}")])'
        self.catalog = {"packages": {
            "hello": {"drvPath": self.drv_hello, "outPath": self.out_hello,
                       "drvContent": content_hello},
            "bash": {"drvPath": self.drv_bash, "outPath": self.out_bash,
                      "drvContent": content_bash},
            "vim": {"drvPath": self.drv_vim_base,
                     "outPath": self.out_vim_base,
                     "drvContent": content_vim,
                     "meta": {"repair": {"executable": "libexec/vim/vim"}}},
        }}
        (self.flake / "catalog.json").write_text(
            json.dumps(self.catalog, sort_keys=True) + "\n")
        self.eval_json = self.tmp / "eval.json"
        self.eval_json.write_text(json.dumps({
            "packages": {
                "hello": {"drvPath": self.drv_hello,
                           "outPath": self.out_hello},
                "bash": {"drvPath": self.drv_bash,
                          "outPath": self.out_bash},
                "vim": {"drvPath": self.drv_vim_wrap,
                         "outPath": self.out_vim_wrap},
                "bashInteractive": {"drvPath": self.drv_bash,
                                      "outPath": self.out_bash},
            },
            "checks": {
                "vim": {"drvPath": self.drv_vim_base,
                         "outPath": self.out_vim_base},
            },
        }))
        self.drvs_json = self.tmp / "drvs.json"
        self.drvs_json.write_text(json.dumps({
            Path(self.drv_hello).name: content_hello,
            Path(self.drv_bash).name: content_bash,
            Path(self.drv_vim_base).name: content_vim,
        }))
        self.index = self.tmp / "Packages"
        self.index.write_text(
            "Package: hello\nVersion: 1.0\nArchitecture: x86_64\n"
            "Description: a\n More a\n\n"
            "Package: hello\nVersion: 2.0\nArchitecture: x86_64\n\n"
            "Package: vim\nVersion: 9.2\nArchitecture: all\n\n")
        self.summary = self.tmp / "summary.json"
        self.summary.write_text(json.dumps({
            "inventory": {"aptStanzas": 3, "converterSelected": 2,
                           "exposedPackages": 2,
                           "derivationReconstructionOk": 2},
            "explicitFailureReasons": {
                "versionViolations": [{"package": "x"}],
                "closureConflicts": [{"package": "y"}],
                "converterUnresolved": [],
                "missingDependencies": [],
            },
        }))
        self.log = self.tmp / "nix.log"

    def run_parity(self, out_name="parity.json"):
        out = self.tmp / out_name
        env = {
            **os.environ,
            "FAKE_STORE_DIR": str(self.store),
            "FAKE_EVAL_JSON": str(self.eval_json),
            "FAKE_DRVS_JSON": str(self.drvs_json),
            "FAKE_NIX_LOG": str(self.log),
        }
        import subprocess
        proc = subprocess.run(
            [__import__("sys").executable, str(SCRIPT),
             "--flake-dir", str(self.flake), "--arch", "x86_64",
             "--catalog-json", str(self.flake / "catalog.json"),
             "--catalog-summary", str(self.summary),
             "--index", str(self.index),
             "--out", str(out), "--nix", str(self.nix),
             "--store-dir", str(self.store)],
            capture_output=True, text=True, env=env)
        report = json.loads(out.read_text()) if out.is_file() else None
        return proc, report

    def test_una_sola_invocacion_nix_y_paridad_completa(self):
        proc, report = self.run_parity()
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIsNotNone(report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["evaluationProcesses"], 2)
        self.assertEqual(report["catalogPackages"], 3)
        self.assertEqual(report["evaluatedPackages"], 4)
        self.assertEqual(report["matchedPackages"], 3)
        self.assertEqual(report["drvContentChecked"], 3)
        self.assertEqual(report["allowedAliases"], ["bashInteractive"])
        self.assertIn("vim", report["repairWrappers"])
        self.assertTrue(report["repairWrappers"]["vim"]["wrapperDiffersFromBase"])
        invocations = self.log.read_text().splitlines()
        eval_calls = [l for l in invocations if '"eval"' in l]
        self.assertEqual(len(eval_calls), 2)
        rec = report["reconciliation"]
        self.assertEqual(rec["aptStanzas"], 3)
        self.assertEqual(rec["uniquePackageNames"], 2)
        self.assertEqual(rec["duplicateExtraStanzas"], 1)
        self.assertEqual(rec["duplicates"]["hello"]["versions"],
                         ["1.0", "2.0"])
        self.assertTrue(rec["selectedEqualsUniqueNames"])
        self.assertEqual(
            report["explicitFailureReasons"]["versionViolations"],
            [{"package": "x"}])
        self.assertEqual(
            report["explicitFailureReasons"]["closureConflicts"],
            [{"package": "y"}])
        self.assertFalse(report["installabilityClaimed"])
        self.assertIn("no demuestra instalabilidad completa",
                      report["note"])

    def test_detecta_outpath_o_drv_content_alterado(self):
        doc = json.loads(self.eval_json.read_text())
        doc["packages"]["hello"]["outPath"] = self.out_hello + ".x"
        self.eval_json.write_text(json.dumps(doc))
        proc, report = self.run_parity("parity-bad.json")
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(report["ok"])
        self.assertTrue(any(m["kind"] == "package" and m["attr"] == "hello"
                            for m in report["mismatches"]))
        # Contenido del .drv materializado alterado.
        doc = json.loads(self.eval_json.read_text())
        doc["packages"]["hello"]["outPath"] = self.out_hello
        self.eval_json.write_text(json.dumps(doc))
        drvs = json.loads(self.drvs_json.read_text())
        drvs[Path(self.drv_hello).name] = "Derive(alterado)"
        self.drvs_json.write_text(json.dumps(drvs))
        proc, report = self.run_parity("parity-bad-content.json")
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue(any(m["kind"] == "drv-content"
                            for m in report["mismatches"]))

    def test_detecta_base_de_repair_alterada(self):
        doc = json.loads(self.eval_json.read_text())
        doc["checks"]["vim"]["outPath"] = self.out_vim_base + ".x"
        self.eval_json.write_text(json.dumps(doc))
        proc, report = self.run_parity("parity-bad-repair.json")
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue(any(m["kind"] == "repair-base"
                            for m in report["mismatches"]))


if __name__ == "__main__":
    unittest.main()
