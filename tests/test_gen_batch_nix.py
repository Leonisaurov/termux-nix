#!/usr/bin/env python3
"""Tests de la expresión Nix híbrida de instanciación (M21/perf)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONVERTER = ROOT / "scripts" / "termux-apt-to-nix.py"
GEN_BATCH = ROOT / "scripts" / "gen-batch-nix.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"

fixture_spec = importlib.util.spec_from_file_location(
    "gen_flake_test", GEN_FLAKE)
gen_flake = importlib.util.module_from_spec(fixture_spec)
fixture_spec.loader.exec_module(gen_flake)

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

Package: gamma
Architecture: x86_64
Version: 3.0
Filename: pool/main/g/gamma/gamma_1.0_x86_64.deb
SHA256: cc
"""


class GenBatchNixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.index = self.base / "Packages"
        self.index.write_text(INDEX)
        self.conv = self.base / "conv"
        self._convert()

    def _convert(self, *extra):
        subprocess.run(
            [sys.executable, str(CONVERTER), "--index", str(self.index),
             "--arch", "x86_64", "--all", "--out-dir", str(self.conv), *extra],
            check=True, capture_output=True, text=True)
        return json.loads((self.conv / "packages.json").read_text())

    def _inventory_for(self, packages, names, filename="inventory.json"):
        drvs = gen_flake.reconstruct(packages, "x86_64-android")
        paths = {}
        for name in names:
            out = drvs[name]["out_path"]
            hash_part = out.rsplit("/", 1)[-1].split("-", 1)[0]
            paths[hash_part] = {
                "storePath": out, "url": "nar/x", "compression": "xz",
                "fileHash": "sha256:" + "a" * 52, "fileSize": 1,
                "narHash": "sha256:" + "b" * 52, "narSize": 1,
                "references": [], "deriver": "", "sigs": [],
            }
        inv = self.base / filename
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "index_sha256": "0" * 64, "count": len(paths), "paths": paths,
        }))
        return inv

    def test_fachada_para_dependencia_publicada_y_real_para_lote(self):
        packages = json.loads((self.conv / "packages.json").read_text())
        inv = self._inventory_for(packages, ["beta"])
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(self.conv / "packages.json"), "--arch", "x86_64",
             "--inventory", str(inv), "--batch-file", str(batch),
             "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        summary = json.loads(r.stdout)
        self.assertEqual(summary["batch"], 1)
        self.assertEqual(summary["facades"], 1)
        self.assertEqual(summary["actual"], 1)
        facades = json.loads((out / "facades.json").read_text())
        self.assertEqual(set(facades), {"alpha", "beta"})
        nix = (out / "hybrid.nix").read_text()
        self.assertIn("mkFacade", nix)
        self.assertIn("builtins.elem name batchNames", nix)
        self.assertIn("termux-", nix)
        # El manifiesto copiado al dir híbrido solo contiene el cierre.
        subset = json.loads((out / "packages.json").read_text())
        self.assertEqual(set(subset), {"alpha", "beta"})

    def test_multiples_inventarios_se_unen_para_fachadas(self):
        packages = json.loads((self.conv / "packages.json").read_text())
        packages["alpha"]["depends"] = ["beta", "gamma"]
        spec = self.base / "multi.json"
        spec.write_text(json.dumps(packages))
        inv_source = self._inventory_for(packages, ["beta"], "inv-source.json")
        inv_main = self._inventory_for(packages, ["gamma"], "inv-main.json")
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid-multi"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json", str(spec),
             "--arch", "x86_64",
             "--inventory", str(inv_source),
             "--inventory", str(inv_main),
             "--batch-file", str(batch), "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        summary = json.loads(r.stdout)
        self.assertEqual(summary["facades"], 2)
        self.assertEqual(summary["actual"], 1)
        facades = json.loads((out / "facades.json").read_text())
        self.assertEqual(set(facades), {"alpha", "beta", "gamma"})
        subset = json.loads((out / "packages.json").read_text())
        self.assertEqual(set(subset), {"alpha", "beta", "gamma"})

    def test_sin_inventario_todas_reales(self):
        packages = json.loads((self.conv / "packages.json").read_text())
        inv = self._inventory_for(packages, [])
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(self.conv / "packages.json"), "--arch", "x86_64",
             "--inventory", str(inv), "--batch-file", str(batch),
             "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        summary = json.loads(r.stdout)
        self.assertEqual(summary["facades"], 0)
        self.assertEqual(summary["actual"], 2)
        nix = (out / "hybrid.nix").read_text()
        self.assertIn("facadeNames = [  ];", nix)
        self.assertIn("builtins.elem name facadeNames", nix)
        self.assertNotIn("builtins.hasAttr name facadePkgs", nix)

    def test_dependencia_ausente_falla(self):
        packages = json.loads((self.conv / "packages.json").read_text())
        packages["alpha"]["depends"] = ["no-existe"]
        spec = self.base / "bad.json"
        spec.write_text(json.dumps(packages))
        inv = self.base / "inv.json"
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "index_sha256": "0" * 64, "count": 0, "paths": {},
        }))
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json", str(spec),
             "--arch", "x86_64", "--inventory", str(inv),
             "--batch-file", str(batch), "--out-dir", str(self.base / "h")],
            capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("dependencia ausente", r.stderr)

    def test_receta_v2_mueve_en_hybrid_y_cambia_store_path(self):
        v1 = json.loads((self.conv / "packages.json").read_text())
        self.assertNotIn("recipe_version", v1["alpha"])
        v1_path = gen_flake.reconstruct(v1, "x86_64-android")["alpha"]["out_path"]
        conv2 = self.base / "conv2"
        subprocess.run(
            [sys.executable, str(CONVERTER), "--index", str(self.index),
             "--arch", "x86_64", "--all", "--recipe-version", "2",
             "--out-dir", str(conv2)],
            check=True, capture_output=True, text=True)
        v2 = json.loads((conv2 / "packages.json").read_text())
        self.assertEqual(v2["alpha"]["recipe_version"], 2)
        v2_drv = gen_flake.reconstruct(v2, "x86_64-android")["alpha"]
        self.assertNotEqual(v1_path, v2_drv["out_path"])
        self.assertIn("mv -t $out", gen_flake.derivation_script(
            v2["alpha"], "/x.deb", []))
        inv = self._inventory_for(v1, [])
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid2"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(conv2 / "packages.json"), "--arch", "x86_64",
             "--inventory", str(inv), "--batch-file", str(batch),
             "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("mv -t $out", (out / "hybrid.nix").read_text())
        self.assertNotIn("cp -a $out/.deb", (out / "hybrid.nix").read_text())

    def test_receta_v4_hybrid_importa_toolchain_y_hidden_drvs(self):
        manifest = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
        conv4 = self.base / "conv4"
        subprocess.run(
            [sys.executable, str(CONVERTER), "--index", str(self.index),
             "--arch", "x86_64", "--all", "--recipe-version", "4",
             "--toolchain-manifest", str(manifest),
             "--out-dir", str(conv4)],
            check=True, capture_output=True, text=True)
        packages = json.loads((conv4 / "packages.json").read_text())
        rv4 = gen_flake.load_recipe_v4_toolchain(manifest, "x86_64-android")
        drvs = gen_flake.reconstruct(
            packages, "x86_64-android", toolchain=rv4)
        inv_path = self.base / "inv4.json"
        paths = {}
        for name in ("beta",):
            out = drvs[name]["out_path"]
            paths[out.rsplit("/", 1)[-1].split("-", 1)[0]] = {
                "storePath": out,
                "url": "nar/x", "compression": "xz",
                "fileHash": "sha256:" + "a" * 52, "fileSize": 1,
                "narHash": "sha256:" + "b" * 52, "narSize": 1,
                "references": [], "deriver": "", "sigs": [],
            }
        inv_path.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "index_sha256": "0" * 64, "count": len(paths),
            "paths": paths,
        }))
        batch = self.base / "batch4.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid4"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(conv4 / "packages.json"), "--arch", "x86_64",
             "--toolchain-manifest", str(manifest),
             "--inventory", str(inv_path), "--batch-file", str(batch),
             "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        summary = json.loads(r.stdout)
        self.assertEqual(summary["facades"], 1)
        self.assertEqual(summary["recipe_versions"], [4])
        nix = (out / "hybrid.nix").read_text()
        self.assertIn("importDebV4 =", nix)
        self.assertIn("hiddenDrvPaths", nix)
        self.assertIn("termux-recipe-v4", nix)
        self.assertNotIn(
            "builder = \"/data/data/com.termux/files/usr/bin/bash\";", nix)
        hidden = json.loads((out / "hidden-drvs.json").read_text())
        self.assertEqual(len(hidden), 54)
        facades = json.loads((out / "facades.json").read_text())
        self.assertEqual(len(facades["beta"]["hiddenInputs"]), 54)
        self.assertEqual(len(facades["alpha"]["hiddenInputs"]), 54)

    def test_receta_v4_falla_sin_manifest(self):
        conv4 = self.base / "conv4"
        subprocess.run(
            [sys.executable, str(CONVERTER), "--index", str(self.index),
             "--arch", "x86_64", "--all", "--recipe-version", "4",
             "--toolchain-manifest",
             str(ROOT / "toolchains" / "recipe-v4" / "x86_64.json"),
             "--out-dir", str(conv4)],
            check=True, capture_output=True, text=True)
        inv = self.base / "inv4-empty.json"
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "index_sha256": "0" * 64, "count": 0, "paths": {},
        }))
        batch = self.base / "batch4b.txt"
        batch.write_text("alpha\n")
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json",
             str(conv4 / "packages.json"), "--arch", "x86_64",
             "--inventory", str(inv), "--batch-file", str(batch),
             "--out-dir", str(self.base / "h4bad")],
            capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("toolchain-manifest", r.stderr)

    def test_hibrido_mixto_define_los_tres_builders_y_elige_por_paquete(self):
        packages = json.loads((self.conv / "packages.json").read_text())
        packages["beta"]["recipe_version"] = 3
        mixed = self.base / "mixed.json"
        mixed.write_text(json.dumps(packages))
        inv = self._inventory_for(packages, [])
        batch = self.base / "batch.txt"
        batch.write_text("alpha\n")
        out = self.base / "hybrid-mixed"
        r = subprocess.run(
            [sys.executable, str(GEN_BATCH), "--packages-json", str(mixed),
             "--arch", "x86_64", "--inventory", str(inv),
             "--batch-file", str(batch), "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        nix = (out / "hybrid.nix").read_text()
        for tok in ("importDebV1 =", "importDebV2 =", "importDebV3 =",
                    "p.recipe_version or 1", "Receta v3", "Receta v3"):
            self.assertIn(tok, nix)
        self.assertIn("builtins.elem name batchNames", nix)
        # V1 y V3 conservan su builder exacto.
        self.assertIn("cp -a $out/.deb", nix)
        self.assertIn("mv -t $out", nix)


if __name__ == "__main__":
    unittest.main()
