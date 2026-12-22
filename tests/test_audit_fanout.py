#!/usr/bin/env python3
"""P0.E: auditoría de fan-out/identidades del conversor S1."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "audit-fanout.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("audit_fanout", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AuditFanoutTests(unittest.TestCase):
    def test_fan_out_dependencias_y_duplicados_mismo_deb(self):
        mod = load_tool()
        manifest = {
            "curl": {"pname": "curl", "version": "8.24.0-1",
                     "sha256": "sha-curl"},
            "libcurl": {"pname": "libcurl", "version": "8.24.0-1",
                        "sha256": "sha-libcurl"},
            "openssl": {"pname": "openssl", "version": "3.6.0",
                        "sha256": "sha-ssl"},
            "termux-tools-a": {"pname": "termux-tools", "version": "1.46",
                               "sha256": "sha-tools", "depends": ["curl"]},
            "termux-tools-b": {"pname": "termux-tools", "version": "1.46",
                               "sha256": "sha-tools", "depends": ["curl"]},
            "glibc-runner": {"pname": "glibc-runner", "version": "2.0-3",
                             "sha256": "sha-gr",
                             "depends": ["termux-tools-a"]},
            "app": {"pname": "app", "version": "1.0", "sha256": "sha-app",
                    "depends": ["glibc-runner", "openssl"]},
        }
        catalog = {
            "curl": {"version": "8.24.0-1", "path": "/store/curlA"},
            "termux-tools-a": {"version": "1.46",
                               "path": "/store/toolsA"},
            "termux-tools-b": {"version": "1.46",
                               "path": "/store/toolsB"},
        }
        res = mod.analyze(manifest, catalog, ["curl"], top=5)
        self.assertEqual(res["packages"], 7)
        self.assertEqual(res["packages_fanout"]["curl"]["direct"], 2)
        self.assertEqual(res["packages_fanout"]["curl"]["transitive"], 4)
        self.assertEqual(res["changed_affected_total"], 4)
        self.assertEqual(res["changed_affected"],
                         ["app", "glibc-runner",
                          "termux-tools-a", "termux-tools-b"])
        dups = [d for d in res["duplicate_identities"]
                if d["pname"] == "termux-tools"]
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["count"], 2)
        paths = {i["path"] for i in dups[0]["instances"]}
        self.assertEqual(paths, {"/store/toolsA", "/store/toolsB"})
        top = res["top_fanout"][0]
        self.assertEqual(top["name"], "curl")
        self.assertEqual(top["transitive"], 4)

    def test_cli_json_y_catalogo_tsv(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "packages.json").write_text(json.dumps({
                "a": {"pname": "a", "version": "1", "sha256": "x"},
                "b": {"pname": "b", "version": "1", "sha256": "y",
                      "depends": ["a"]},
            }))
            cat = base / "catalog.tsv"
            cat.write_text("a\t1\t/store/a\n")
            r = subprocess.run(
                [sys.executable, str(TOOL), "--packages-json",
                 str(base / "packages.json"), "--catalog-tsv", str(cat),
                 "--changed", "a", "--json"], capture_output=True,
                text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["changed_affected"], ["b"])
            self.assertEqual(data["packages_fanout"]["a"]["direct"], 1)


if __name__ == "__main__":
    unittest.main()
