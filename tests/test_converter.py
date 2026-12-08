#!/usr/bin/env python3
"""Tests del prototipo de conversión Termux APT -> Nix."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-apt-to-nix.py"

spec = importlib.util.spec_from_file_location("termux_apt_to_nix", SCRIPT)
conv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(conv)

FIXTURE = """\
Package: hello
Architecture: aarch64
Version: 2.12.3-1
Depends: libiconv
Filename: pool/main/h/hello/hello_2.12.3-1_aarch64.deb
SHA256: aa
Description: Prints a friendly greeting

Package: libiconv
Architecture: aarch64
Version: 1.19.1
Filename: pool/main/libi/libiconv/libiconv_1.19.1_aarch64.deb
SHA256: bb
Description: iconv

Package: openssl
Architecture: aarch64
Version: 1:3.6.5
Filename: pool/main/o/openssl/openssl_1:3.6.5_aarch64.deb
SHA256: cc
Description: TLS
"""


class ParseTests(unittest.TestCase):
    def test_parse_packages(self):
        with tempfile.NamedTemporaryFile("w", suffix="Packages", delete=False) as fh:
            fh.write(FIXTURE)
            path = Path(fh.name)
        try:
            pkgs = conv.parse_packages(path)
        finally:
            path.unlink()
        self.assertEqual([p["Package"] for p in pkgs], ["hello", "libiconv", "openssl"])
        self.assertEqual(pkgs[0]["Depends"], "libiconv")

    def test_version_ordering_handles_epoch(self):
        self.assertGreater(conv.parse_version("1:3.6.5"), conv.parse_version("3.5.0"))
        self.assertGreater(conv.parse_version("2.0"), conv.parse_version("1.9"))

    def test_split_dep(self):
        self.assertEqual(conv.split_dep("readline (>= 8.3)"), ("readline", ">=", "8.3"))
        self.assertEqual(conv.split_dep("foo:bar"), ("foo", None, None))
        self.assertEqual(conv.split_dep("a | b"), ("a", None, None))

    def test_find_cycles(self):
        self.assertEqual(conv.find_cycles({"a": ["b"], "b": ["a"]}), [["a", "b", "a"]])
        self.assertEqual(conv.find_cycles({"a": ["b"], "b": []}), [])


class GenerationTests(unittest.TestCase):
    def test_generates_manifest_without_cycles(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index = tmp / "Packages"
            index.write_text(FIXTURE)
            out = tmp / "catalog"
            subprocess.run(
                [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
                 "aarch64", "--seed", "hello", "--out-dir", str(out)],
                check=True, capture_output=True, text=True,
            )
            manifest = json.loads((out / "packages.json").read_text())
            self.assertEqual(set(manifest), {"hello", "libiconv"})
            self.assertEqual(manifest["hello"]["depends"], ["libiconv"])
            self.assertEqual(manifest["hello"]["system"], "aarch64-android")
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(report["cycles"], [])
            self.assertEqual(report["unresolved"], [])

    def test_all_selects_every_catalog_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index = tmp / "Packages"
            index.write_text(FIXTURE)
            out = tmp / "catalog"
            subprocess.run(
                [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
                 "aarch64", "--all", "--out-dir", str(out)],
                check=True, capture_output=True, text=True,
            )
            manifest = json.loads((out / "packages.json").read_text())
            self.assertEqual(set(manifest), {"hello", "libiconv", "openssl"})
            self.assertEqual(manifest["openssl"]["version"], "1:3.6.5")
            self.assertEqual(manifest["hello"]["depends"], ["libiconv"])


if __name__ == "__main__":
    unittest.main()
