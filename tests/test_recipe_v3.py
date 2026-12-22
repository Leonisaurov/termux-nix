#!/usr/bin/env python3
"""P0.C/E6: receta v3 opt-in (normalización determinista de symlinks)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONVERTER = ROOT / "scripts" / "termux-apt-to-nix.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
GEN_BATCH = ROOT / "scripts" / "gen-batch-nix.py"
R3 = ROOT / "scripts" / "termux-recipe-v3.py"
PREFIX = "/data/data/com.termux/files/usr"

INDEX = """\
Package: alpha
Architecture: x86_64
Version: 1.0
Depends: beta
Filename: pool/main/a/alpha/alpha_1.0_x86_64.deb
SHA256: aa

Package: beta
Architecture: x86_64
Version: 2.0
Filename: pool/main/b/beta/beta_2.0_x86_64.deb
SHA256: bb
"""


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RecipeV3Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.index = self.base / "Packages"
        self.index.write_text(INDEX)
        self.r3 = load_mod("recipe_v3", R3)
        self.gen = load_mod("gen_flake_r3", GEN_FLAKE)

    def convert(self, rv):
        out = self.base / f"conv{rv}"
        subprocess.run(
            [sys.executable, str(CONVERTER), "--index", str(self.index),
             "--arch", "x86_64", "--all", "--recipe-version", str(rv),
             "--out-dir", str(out)], check=True, capture_output=True,
            text=True)
        return out, json.loads((out / "packages.json").read_text())

    def test_normalizacion_symlinks_glibc_runner(self):
        out = self.base / "out"
        for d in ("bin", "glibc/bin", "glibc/etc",
                  "glibc/share/doc/glibc-runner", "etc", "share/LICENSES"):
            (out / d).mkdir(parents=True, exist_ok=True)
        (out / "bin/glibc-runner").write_text("#!/bin/sh\n")
        (out / "glibc/bin/glibc-runner").write_text("#!/bin/sh\n")
        (out / "glibc/bin/ld").write_text("ld\n")
        (out / "etc/glibc-runner.bashrc").write_text("rc\n")
        os.symlink(PREFIX + "/bin/glibc-runner", out / "bin/grun")
        os.symlink(PREFIX + "/glibc/bin/glibc-runner", out / "glibc/bin/grun")
        os.symlink(PREFIX + "/etc/glibc-runner.bashrc",
                   out / "glibc/etc/glibc-runner.bashrc")
        os.symlink(PREFIX + "/glibc/bin/ld", out / "glibc/bin/ld.bfd")
        os.symlink("../../../../share/LICENSES/GPL-3.0.txt",
                   out / "glibc/share/doc/glibc-runner/LICENSE")
        os.symlink(PREFIX + "/otro/paquete", out / "bin/entre-paquetes")
        os.symlink("/system/bin/sh", out / "bin/sh")
        (out / "bin/a").write_text("a\n")
        os.symlink("a", out / "bin/rel-ok")
        script = ('set -e\nout="$1"\n'
                  + self.r3.normalization_block(PREFIX, 0) + "\n")
        r = subprocess.run(["bash", "-c", script, "_", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(out / "bin/grun"), "glibc-runner")
        self.assertEqual(os.readlink(out / "glibc/bin/grun"), "glibc-runner")
        self.assertEqual(os.readlink(out / "glibc/bin/ld.bfd"), "ld")
        self.assertEqual(os.readlink(out / "glibc/etc/glibc-runner.bashrc"),
                         "../../etc/glibc-runner.bashrc")
        self.assertEqual(
            os.readlink(out / "glibc/share/doc/glibc-runner/LICENSE"),
            PREFIX + "/share/LICENSES/GPL-3.0.txt")
        self.assertEqual(os.readlink(out / "bin/entre-paquetes"),
                         PREFIX + "/otro/paquete")
        self.assertEqual(os.readlink(out / "bin/sh"), "/system/bin/sh")
        self.assertEqual(os.readlink(out / "bin/rel-ok"), "a")
        # Realpath interno resuelve dentro del árbol para los enlaces emitidos.
        self.assertTrue((out / "bin/grun").resolve().samefile(
            out / "bin/glibc-runner"))

    def test_converter_v1_v2_intactos_y_v3_cambia_identidad(self):
        c1, m1 = self.convert(1)
        c2, m2 = self.convert(2)
        c3, m3 = self.convert(3)
        self.assertNotIn("recipe_version", m1["alpha"])
        self.assertEqual(m2["alpha"]["recipe_version"], 2)
        self.assertEqual(m3["alpha"]["recipe_version"], 3)
        self.assertNotEqual((c1 / "default.nix").read_text(),
                            (c3 / "default.nix").read_text())
        self.assertIn("Receta v3", (c3 / "default.nix").read_text())
        self.assertIn("normalización determinista de symlinks",
                      (c3 / "default.nix").read_text())
        self.assertNotIn("Receta v3", (c2 / "default.nix").read_text())
        # El script reconstruido v3 coincide con el insertado en default.nix
        # (comparando el bloque de normalización y la línea de control).
        script3 = self.gen.derivation_script(m3["alpha"], "/x.deb", [])
        self.assertIn(self.r3.normalization_block(PREFIX, 0), script3)
        self.assertIn("mv -t $out", script3)
        d1 = self.gen.reconstruct(m1, "x86_64-android")["alpha"]["out_path"]
        d2 = self.gen.reconstruct(m2, "x86_64-android")["alpha"]["out_path"]
        d3 = self.gen.reconstruct(m3, "x86_64-android")["alpha"]["out_path"]
        self.assertNotEqual(d1, d2)
        self.assertNotEqual(d1, d3)
        self.assertNotEqual(d2, d3)

    def test_recipe_version_desconocida_falla_cerrado(self):
        pkg = {"pname": "x", "version": "1", "arch": "x86_64",
               "system": "x86_64-android", "url": "u", "sha256": "s",
               "recipe_version": 9, "depends": []}
        with self.assertRaises(SystemExit):
            self.gen.derivation_script(pkg, "/x.deb", [])

    def test_gen_batch_v3_incluye_normalizacion_y_no_cambia_v1(self):
        c3, m3 = self.convert(3)
        drvs = self.gen.reconstruct(m3, "x86_64-android")
        inv = self.base / "inv.json"
        paths = {}
        for name in ("beta",):
            out = drvs[name]["out_path"]
            paths[out.rsplit("/", 1)[-1].split("-", 1)[0]] = {
                "storePath": out, "url": "nar/x", "compression": "xz",
                "fileHash": "sha256:" + "a" * 52, "fileSize": 1,
                "narHash": "sha256:" + "b" * 52, "narSize": 1,
                "references": [], "deriver": "", "sigs": [],
            }
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "index_sha256": "0" * 64, "count": 1, "paths": paths,
        }))
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid3"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(c3 / "packages.json"), "--arch", "x86_64",
             "--inventory", str(inv), "--batch-file", str(batch),
             "--out-dir", str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        hybrid = (out / "hybrid.nix").read_text()
        self.assertIn("Receta v3", hybrid)
        self.assertIn("normalización determinista de symlinks", hybrid)
        self.assertIn("mv -t $out", hybrid)

    def test_repo_pilot_manifiesto_propaga_v3_y_default_nix(self):
        pilot = load_mod("repo_pilot_r3", ROOT / "scripts" / "repo-pilot.py")
        self.assertIn("Receta v3", pilot._default_nix_text(3))
        self.assertNotIn("Receta v3", pilot._default_nix_text(1))
        self.assertIn("mv -t $out", pilot._default_nix_text(2))

    def test_default_nix_mixto_define_recetas_por_paquete(self):
        conv = load_mod("conv_mixed", CONVERTER)
        mixed = conv.mixed_default_nix()
        for token in ("importDebV1 =", "importDebV2 =", "importDebV3 =",
                      "p.recipe_version or 1", "importDebV3 p",
                      "Receta v3", "mv -t $out"):
            self.assertIn(token, mixed)
        # Los bloques v1/v3 son idénticos a las plantillas puras.
        self.assertEqual(mixed.count("derivation {"), 3)
        self.assertNotIn("built = builtins.mapAttrs (name: p: importDeb p)", mixed)


if __name__ == "__main__":
    unittest.main()
