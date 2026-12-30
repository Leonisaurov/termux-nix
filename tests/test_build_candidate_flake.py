#!/usr/bin/env python3
"""Prueba del generador de flake candidato sin reconstruir paquetes."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "build-candidate-flake.py"


def load_gen():
    spec = importlib.util.spec_from_file_location(
        "gen_flake_candidate_test", ROOT / "scripts" / "gen-flake.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BuildCandidateFlakeTests(unittest.TestCase):
    def test_regenera_metadata_apps_y_termuxpkgs(self):
        mod = load_gen()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = "/data/data/com.termux/files/usr/nix/store"
            old_meta = lambda name, main, path: {
                "pname": name, "version": "1.0",
                "description": name, "homepage": "",
                "platforms": ["aarch64-android"],
                "autonomy": "unclassified",
                "mainProgram": main, "mainProgramPath": path,
            }
            packages = {
                "hello": {
                    "pname": "hello", "version": "1.0",
                    "outPath": store + "/h-hello",
                    "meta": old_meta("hello", "hello", "bin/hello"),
                },
                "neovim": {
                    "pname": "neovim", "version": "1.0",
                    "outPath": store + "/n-neovim",
                    "meta": old_meta("neovim", "nvim", "bin/nvim"),
                },
                "openssl": {
                    "pname": "openssl", "version": "1.0",
                    "outPath": store + "/o-openssl",
                    "meta": old_meta("openssl", "openssl", "bin/openssl"),
                },
                "openssl-tool": {
                    "pname": "openssl-tool", "version": "1.0",
                    "outPath": store + "/t-openssl-tool",
                    "meta": {
                        "pname": "openssl-tool", "version": "1.0",
                        "description": "tool", "homepage": "",
                        "platforms": ["aarch64-android"],
                        "autonomy": "unclassified",
                    },
                },
                "libandroid-spawn": {
                    "pname": "libandroid-spawn", "version": "0.3",
                    "outPath": store + "/sp-libandroid-spawn",
                    "meta": {
                        "pname": "libandroid-spawn", "version": "0.3",
                        "description": "spawn", "homepage": "",
                        "platforms": ["aarch64-android"],
                        "autonomy": "unclassified",
                    },
                },
            }
            # Campos extra no gestionados por package_meta deben conservarse.
            packages["hello"]["meta"]["extraField"] = {"keep": True}
            (base / "catalog.json").write_text(json.dumps({
                "system": "aarch64-android",
                "generated": "base",
                "count": len(packages),
                "packages": packages,
            }))
            (base / "flake.nix").write_text("# old flake\n")
            base_tp = base / "termuxpkgs"
            base_tp.mkdir()
            (base_tp / "old.nix").write_text("old\n")
            out = base / "out"
            r = subprocess.run(
                [sys.executable, str(BUILDER), "--base-flake", str(base),
                 "--out", str(out), "--repo-root", str(ROOT)],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            cat = json.loads((out / "catalog.json").read_text())
            pkgs = cat["packages"]
            self.assertEqual(cat["appOverrides"], mod.APP_OVERRIDES)
            # openssl library package pierde mainProgram; tool lo gana.
            self.assertNotIn("mainProgram", pkgs["openssl"]["meta"])
            self.assertNotIn("mainProgramPath", pkgs["openssl"]["meta"])
            self.assertEqual(pkgs["openssl-tool"]["meta"]["mainProgram"],
                             "openssl")
            self.assertEqual(
                pkgs["openssl-tool"]["meta"]["mainProgramPath"],
                "bin/openssl")
            # neovim obtiene requisitos de repair y conserva campos extra.
            nv = pkgs["neovim"]["meta"]
            self.assertTrue(nv["symlinkRepair"])
            self.assertEqual(nv["repair"]["executable"],
                             "libexec/nvim/nvim")
            self.assertNotIn("extraDeps", nv["repair"])
            self.assertEqual(
                pkgs["libandroid-spawn"]["meta"].get("runtimeDeps"),
                ["libc++"])
            self.assertEqual(pkgs["hello"]["meta"]["extraField"],
                             {"keep": True})
            self.assertEqual(pkgs["hello"]["meta"]["mainProgramPath"],
                             "bin/hello")
            # flake.nix es la plantilla actual y termuxpkgs se reemplaza.
            flake_text = (out / "flake.nix").read_text()
            self.assertEqual(flake_text, mod.FLAKE_NIX)
            self.assertIn("appOverride", flake_text)
            self.assertIn("repair-runtime.sh", flake_text)
            self.assertTrue(
                (out / "termuxpkgs/repair-runtime.sh").is_file())
            self.assertFalse((out / "termuxpkgs/old.nix").exists())
            digest = (out / "termuxpkgs.sha256").read_text().strip()
            self.assertEqual(
                digest, mod.bundle_sha256(ROOT / "nix" / "termuxpkgs"))
            # El flake base no se modifica.
            self.assertEqual((base / "flake.nix").read_text(), "# old flake\n")


if __name__ == "__main__":
    unittest.main()
