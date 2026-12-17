#!/usr/bin/env python3
"""Tests de la brecha catálogo→flake y lotes focalizados (B16)."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "catalog-flake-gap.py"
WORKFLOW = ROOT / ".github" / "workflows" / "catalog.yml"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location(
        "gen_flake_gap_test", ROOT / "scripts" / "gen-flake.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pkg(name, version="1.0", depends=None, sha="0" * 64):
    return {
        "pname": name, "version": version, "arch": "x86_64",
        "system": "x86_64-android",
        "url": f"https://example.invalid/{name}.deb", "sha256": sha,
        "depends": depends or [], "description": "", "homepage": "",
    }


class CatalogFlakeGapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.packages = self.dir / "packages.json"
        self.catalog = self.dir / "catalog.tsv"
        self.report = self.dir / "report.json"

    def run_gap(self, *extra):
        cmd = ["python3", str(SCRIPT),
               "--packages-json", str(self.packages),
               "--arch", "x86_64", *extra]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        return proc

    def test_clasifica_mismatch_dep_y_absent_sin_reporte(self):
        spec = {
            "a": pkg("a"),
            "b": pkg("b", depends=["a"]),
            "c": pkg("c", depends=["b"]),
            "d": pkg("d"),
            "e": pkg("e", depends=["a"]),
        }
        self.packages.write_text(json.dumps(spec))
        drvs = load_gen_flake().reconstruct(spec, "x86_64-android")
        good = {n: drvs[n]["out_path"] for n in spec}
        # Cambia el hash manteniendo nombre/versión/arq (como un legacy viejo).
        prefix, base = good["b"].rsplit("/", 1)
        old_hash, rest = base.split("-", 1)
        new_hash = ("z" if old_hash[0] != "z" else "y") + old_hash[1:]
        wrong_b = f"{prefix}/{new_hash}-{rest}"
        rows = [("a", "1.0", good["a"]), ("b", "1.0", wrong_b),
                ("c", "1.0", good["c"]), ("e", "1.0", good["e"])]
        self.catalog.write_text(
            "".join(f"{n}\t{v}\t{o}\n" for n, v, o in rows))
        out = self.dir / "gap.json"
        proc = self.run_gap("--catalog-tsv", str(self.catalog),
                            "--out-json", str(out))
        self.assertIn("gaps=3", proc.stdout)
        rep = json.loads(out.read_text())
        self.assertEqual(rep["counts"]["mismatch"], 1)
        self.assertEqual(rep["counts"]["dep"], 1)
        self.assertEqual(rep["counts"]["absent"], 1)
        self.assertEqual(rep["exposed"], 2)
        detail = rep["gaps_detail"]
        self.assertEqual(detail["b"]["category"], "mismatch")
        self.assertEqual(detail["b"]["published_deps"], ["a"])
        self.assertEqual(detail["c"]["category"], "dep")
        self.assertIn("b", detail["c"]["gap_deps"])
        self.assertEqual(detail["d"]["category"], "absent")
        # c, d, e y a-b: las dependencias publicadas no son gaps.
        self.assertNotIn("a", detail)
        self.assertNotIn("e", detail)

    def test_prioridad_probes_lotes_y_cierre_compartido(self):
        spec = {
            "cmake": {"depends": []},
            "emacs": {"depends": []},
            "ninja": {"depends": []},
            "libfoo": {"depends": []},
            "x": {"depends": ["libfoo"]},
            "y": {"depends": ["libfoo"]},
            "z": {"depends": ["x"]},
        }
        self.packages.write_text(json.dumps(spec))
        skipped = {n: "salida reconstruida no coincide con catalog.tsv (x != y)"
                   for n in ("cmake", "emacs", "libfoo", "x", "y", "z")}
        self.report.write_text(json.dumps({
            "packages": 1, "skipped": len(skipped),
            "skipped_detail": skipped}))
        done = self.dir / "done.tsv"
        done.write_text("cmake\t/nix/store/aaa-termux-cmake-1-x86_64\tx86_64\n")
        out = self.dir / "gap.json"
        tsv = self.dir / "batches.tsv"
        proc = self.run_gap("--report", str(self.report),
                            "--done-file", str(done), "--priority",
                            "--max-batch", "2", "--out-json", str(out),
                            "--out-tsv", str(tsv))
        self.assertIn("probe cmake: mismatch", proc.stdout)
        self.assertIn("probe ninja: exposed", proc.stdout)
        self.assertIn("probe meson: no-apt", proc.stdout)
        self.assertIn("probe cargo: no-apt", proc.stdout)
        self.assertIn("probe go: no-apt", proc.stdout)
        rep = json.loads(out.read_text())
        self.assertEqual(rep["gaps"], 6)
        self.assertEqual(rep["probes"]["cmake"]["status"], "mismatch")
        self.assertEqual(rep["probes"]["ninja"]["status"], "exposed")
        for name in ("meson", "cargo", "go"):
            self.assertEqual(rep["probes"][name]["status"], "no-apt")
            self.assertIn(name, rep["unavailable"])
        all_pkgs = [p for b in rep["batches"] for p in b["packages"]]
        self.assertEqual(sorted(all_pkgs), sorted(skipped))
        self.assertEqual(len(all_pkgs), len(set(all_pkgs)))
        for batch in rep["batches"]:
            self.assertLessEqual(batch["size"], 2)
        pos = {p: (b["index"], i)
               for b in rep["batches"]
               for i, p in enumerate(b["packages"])}
        for name in ("x", "y", "z"):
            for dep in spec[name]["depends"]:
                self.assertLess(pos[dep], pos[name])
        # cmake es la máxima prioridad y abre el primer lote.
        self.assertEqual(rep["batches"][0]["packages"][0], "cmake")
        # libfoo es cierre compartido de x e y: un único lote lo contiene.
        self.assertEqual(len(rep["gaps_detail"]["libfoo"]["gap_deps"]), 0)
        self.assertEqual(rep["gaps_detail"]["x"]["gap_deps"], ["libfoo"])
        self.assertEqual(rep["gaps_detail"]["y"]["gap_deps"], ["libfoo"])
        self.assertIn("z", rep["gaps_detail"])
        self.assertIn("x", rep["gaps_detail"]["z"]["gap_deps"])
        self.assertEqual(rep["done_legacy_gaps"], 1)
        self.assertTrue(rep["gaps_detail"]["cmake"]["done_legacy"])
        header = tsv.read_text().splitlines()[0].split("\t")
        self.assertEqual(header[:4],
                         ["batch", "order", "package", "category"])
        self.assertEqual(len(tsv.read_text().splitlines()), 1 + 6)

        # --print-batches: una línea gh workflow run por lote.
        printed = self.run_gap("--report", str(self.report), "--priority",
                               "--max-batch", "2", "--print-batches")
        lines = printed.stdout.splitlines()
        self.assertEqual(len(lines), len(rep["batches"]))
        for line in lines:
            self.assertIn("gh workflow run catalog.yml", line)
            self.assertIn("-f arch=x86_64 -f packages=\"", line)
        # --batch 1 imprime solo el primer lote.
        first = self.run_gap("--report", str(self.report), "--priority",
                             "--max-batch", "2", "--batch", "1")
        self.assertEqual(first.stdout.strip().split(), ["cmake", "emacs"])

    def test_workflow_cablea_script_y_packages_file(self):
        text = WORKFLOW.read_text()
        self.assertIn("scripts/catalog-flake-gap.py", text)
        self.assertIn("tests.test_catalog_flake_gap", text)
        self.assertIn("packages_file:", text)
        self.assertIn("verify_outputs:", text)
        self.assertIn("--verify-outputs", text)


if __name__ == "__main__":
    unittest.main()
