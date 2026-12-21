#!/usr/bin/env python3
"""Tests del filtro de paths de main en la caché por fuente."""
import importlib.util
import json
import lzma
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "filter-cache.py"

spec = importlib.util.spec_from_file_location("filter_cache", SCRIPT)
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)

STORE = "/data/data/com.termux/files/usr/nix/store"


def write_entry(cache: Path, h: str, name: str, content: bytes) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "nar").mkdir(exist_ok=True)
    nar = b"nix-archive-1" + content
    comp = lzma.compress(nar)
    rel = f"nar/{h}.nar.xz"
    (cache / rel).write_bytes(comp)
    text = "\n".join([
        f"StorePath: {STORE}/{h}-{name}",
        f"URL: {rel}",
        "Compression: xz",
        f"FileHash: sha256:{'a' * 52}",
        f"FileSize: {len(comp)}",
        f"NarHash: sha256:{'b' * 52}",
        f"NarSize: {len(nar)}",
        "References: ",
        "Sig: termux-catalog:sig",
    ]) + "\n"
    (cache / f"{h}.narinfo").write_text(text)
    return cache / rel


class FilterCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "cache"
        self.out = self.base / "cache-pub"
        self.h_main = "a" * 32
        self.h_src = "b" * 32
        self.nar_main = write_entry(self.src, self.h_main,
                                    "termux-maindep-1-x86_64", b"main")
        write_entry(self.src, self.h_src, "termux-alpha-1.0-x86_64", b"src")
        self.inv = self.base / "inventory-main.json"
        self.inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "count": 1,
            "paths": {self.h_main: {
                "storePath": f"{STORE}/{self.h_main}-termux-maindep-1-x86_64"}},
        }))

    def run_filter(self, *extra):
        return fc.main([
            "--cache-dir", str(self.src), "--out-dir", str(self.out),
            "--inventory", str(self.inv), *extra,
        ])

    def test_excluye_paths_de_main_y_copia_solo_los_propios(self):
        summary_out = self.base / "summary.json"
        self.assertEqual(self.run_filter("--summary-out", str(summary_out)), 0)
        self.assertFalse((self.out / f"{self.h_main}.narinfo").exists())
        self.assertFalse((self.out / "nar" / f"{self.h_main}.nar.xz").exists())
        self.assertTrue((self.out / f"{self.h_src}.narinfo").is_file())
        self.assertTrue((self.out / "nar" / f"{self.h_src}.nar.xz").is_file())
        summary = json.loads(summary_out.read_text())
        self.assertEqual(summary["narinfos_in"], 2)
        self.assertEqual(summary["narinfos_kept"], 1)
        self.assertEqual(summary["narinfos_excluded"], 1)
        self.assertGreater(summary["nar_bytes_excluded"], 0)

    def test_keep_checkpoint_conserva_output_de_la_fuente(self):
        ckpt = self.base / "checkpoint.tsv"
        ckpt.write_text(
            f"maindep\t{STORE}/{self.h_main}-termux-maindep-1-x86_64\tx86_64\t1.0\n")
        self.assertEqual(self.run_filter("--keep-checkpoint", str(ckpt)), 0)
        self.assertTrue((self.out / f"{self.h_main}.narinfo").is_file())
        self.assertTrue((self.out / f"{self.h_src}.narinfo").is_file())

    def test_source_plan_no_conserva_dependencias_de_main(self):
        # El checkpoint incluye la dep de main (maindep), pero solo los
        # nombres del closure del plan son salida propia de la fuente.
        ckpt = self.base / "checkpoint.tsv"
        ckpt.write_text(
            f"maindep\t{STORE}/{self.h_main}-termux-maindep-1-x86_64\tx86_64\t1.0\n"
            f"alpha\t{STORE}/{self.h_src}-termux-alpha-1.0-x86_64\tx86_64\t1.0\n")
        plan = self.base / "plan.json"
        plan.write_text(json.dumps({"closure": [{"name": "alpha"}]}))
        summary_out = self.base / "summary.json"
        self.assertEqual(self.run_filter(
            "--keep-checkpoint", str(ckpt), "--source-plan", str(plan),
            "--summary-out", str(summary_out)), 0)
        self.assertFalse((self.out / f"{self.h_main}.narinfo").exists())
        self.assertTrue((self.out / f"{self.h_src}.narinfo").is_file())
        summary = json.loads(summary_out.read_text())
        self.assertEqual(summary["narinfos_excluded"], 1)
        self.assertEqual(summary["narinfos_kept"], 1)

    def test_multiples_inventarios_excluyen_main_y_cruzados(self):
        h_cross = "c" * 32
        write_entry(self.src, h_cross, "termux-crossdep-2.0-x86_64", b"cross")
        inv_cross = self.base / "inventory-cross.json"
        inv_cross.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "count": 1,
            "paths": {h_cross: {
                "storePath": f"{STORE}/{h_cross}-termux-crossdep-2.0-x86_64"}},
        }))
        summary_out = self.base / "summary-cross.json"
        self.assertEqual(fc.main([
            "--cache-dir", str(self.src), "--out-dir", str(self.out),
            "--inventory", str(self.inv),
            "--inventory", str(inv_cross),
            "--summary-out", str(summary_out),
        ]), 0)
        self.assertFalse((self.out / f"{self.h_main}.narinfo").exists())
        self.assertFalse((self.out / f"{h_cross}.narinfo").exists())
        self.assertTrue((self.out / f"{self.h_src}.narinfo").is_file())
        summary = json.loads(summary_out.read_text())
        self.assertEqual(summary["narinfos_in"], 3)
        self.assertEqual(summary["narinfos_kept"], 1)
        self.assertEqual(summary["narinfos_excluded"], 2)
        self.assertEqual(summary["inventories"], 2)

    def test_plan_invalido_falla_cerrado(self):
        plan = self.base / "plan.json"
        plan.write_text(json.dumps({"closure": []}))
        with self.assertRaises(SystemExit):
            self.run_filter("--source-plan", str(plan))

    def test_inventario_invalido_falla_cerrado(self):
        self.inv.write_text(json.dumps({"paths": {"zz" * 16: {
            "storePath": f"{STORE}/{'a' * 32}-x"}}}))
        with self.assertRaises(SystemExit):
            self.run_filter()

    def test_store_path_incoherente_en_cache_falla(self):
        (self.src / f"{self.h_src}.narinfo").write_text(
            f"StorePath: {STORE}/{'c' * 32}-termux-alpha-1.0-x86_64\nURL: nar/x.nar.xz\n")
        with self.assertRaises(SystemExit):
            self.run_filter()


if __name__ == "__main__":
    unittest.main()
