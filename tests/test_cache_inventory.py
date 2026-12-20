#!/usr/bin/env python3
"""Tests del inventario firmado de la binary cache (M21/perf)."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cache-inventory.py"

spec = importlib.util.spec_from_file_location("cache_inventory", SCRIPT)
inv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inv)

STORE = "/data/data/com.termux/files/usr/nix/store"


def narinfo(hash_part: str, name: str, url: str, compression: str = "xz",
             file_size: int = 123, nar_size: int = 456) -> str:
    return (
        f"StorePath: {STORE}/{hash_part}-{name}\n"
        f"URL: {url}\n"
        f"Compression: {compression}\n"
        f"FileHash: sha256:{'a' * 52}\n"
        f"FileSize: {file_size}\n"
        f"NarHash: sha256:{'b' * 52}\n"
        f"NarSize: {nar_size}\n"
        f"References: {'c' * 32}-dep\n"
        f"Deriver: {'d' * 32}-{name}.drv\n"
        f"Sig: termux-catalog:sig\n"
    )


class CacheInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.index = self.base / "index"
        self.index.mkdir()
        self.h1 = "a" * 32
        self.h2 = "b" * 32
        (self.index / f"{self.h1}.narinfo").write_text(
            narinfo(self.h1, "termux-alpha-1.0-x86_64", "nar/a.nar.xz"))
        (self.index / f"{self.h2}.narinfo").write_text(
            narinfo(self.h2, "termux-beta-2.0-x86_64", "nar/b.nar.zst",
                    compression="zstd", file_size=10, nar_size=20))

    def test_build_y_general_estructura(self):
        out = self.base / "inventory.json"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "build", "--index-dir", str(self.index),
             "--arch", "x86_64", "--out", str(out)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["count"], 2)
        self.assertEqual(set(doc["paths"]), {self.h1, self.h2})
        self.assertEqual(doc["arch"], "x86_64")
        self.assertEqual(doc["paths"][self.h2]["compression"], "zstd")
        # index_sha256 = sha256 de los narinfos ordenados por nombre.
        h = hashlib.sha256()
        for p in sorted(self.index.glob("*.narinfo")):
            h.update(p.read_bytes())
        self.assertEqual(doc["index_sha256"], h.hexdigest())
        # roundtrip narinfo_text conserva campos esenciales
        text = inv.narinfo_text(self.h1, doc["paths"][self.h1])
        parsed = inv.parse_narinfo(text)
        self.assertEqual(parsed["StorePath"], doc["paths"][self.h1]["storePath"])
        self.assertEqual(parsed["references"], ["c" * 32 + "-dep"])

    def test_verify_unsigned_requiere_flag(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        r = subprocess.run([sys.executable, str(SCRIPT), "verify",
                            "--inventory", str(out)],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sin firma", r.stderr)
        r = subprocess.run([sys.executable, str(SCRIPT), "verify",
                            "--inventory", str(out), "--unsigned",
                            "--index-dir", str(self.index)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_verify_rechaza_manifest_incoherente(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps({"arch": "x86_64",
                                        "index_sha256": "0" * 64}))
        r = subprocess.run([sys.executable, str(SCRIPT), "verify",
                            "--inventory", str(out), "--unsigned",
                            "--manifest", str(manifest)],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no coincide con manifest", r.stderr)

    def test_verify_falla_si_inventario_roto(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        doc = json.loads(out.read_text())
        doc["count"] = 99
        bad = self.base / "bad.json"
        bad.write_text(json.dumps(doc))
        r = subprocess.run([sys.executable, str(SCRIPT), "verify",
                            "--inventory", str(bad), "--unsigned"],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("count", r.stderr)

    def test_seed_y_cleanup_solo_borra_publicados(self):
        out = self.base / "inventory.json"
        manifest = self.base / "manifest.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        doc = json.loads(out.read_text())
        manifest.write_text(json.dumps({"arch": "x86_64",
                                        "index_sha256": doc["index_sha256"]}))
        cache = self.base / "cache"
        new_hash = "e" * 32
        excl = self.base / "exclude"
        excl.write_text(new_hash + "\n")
        r = subprocess.run([sys.executable, str(SCRIPT), "seed-cache",
                            "--inventory", str(out), "--cache-dir", str(cache),
                            "--exclude-hashes", str(excl)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["seeded"], 2)
        # Simula un path nuevo copiado por nix copy, con NAR relativo.
        (cache / "nar").mkdir()
        (cache / "nar" / "e.nar.xz").write_bytes(b"new")
        (cache / f"{new_hash}.narinfo").write_text(
            narinfo(new_hash, "termux-new-1-x86_64", "nar/e.nar.xz"))
        keep = self.base / "keep"
        keep.write_text(new_hash + "\n")
        r = subprocess.run([sys.executable, str(SCRIPT), "cleanup-cache",
                            "--inventory", str(out), "--cache-dir", str(cache),
                            "--keep-hashes", str(keep)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res["removed_narinfos"], 2)
        self.assertEqual(sorted(p.stem for p in cache.glob("*.narinfo")),
                         [new_hash])

    def test_export_narinfos_reconstruye_sin_nar(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        dest = self.base / "exported"
        r = subprocess.run([sys.executable, str(SCRIPT), "export-narinfos",
                            "--inventory", str(out), "--arch", "x86_64",
                            "--out-dir", str(dest)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["exported"], 2)
        self.assertEqual(sorted(p.stem for p in dest.glob("*.narinfo")),
                         [self.h1, self.h2])
        rebuilt = inv.parse_narinfo((dest / f"{self.h1}.narinfo").read_text())
        original = inv.parse_narinfo((self.index / f"{self.h1}.narinfo").read_text())
        for field in ("StorePath", "URL", "FileHash", "FileSize", "NarHash",
                      "NarSize", "References", "Deriver", "sigs"):
            self.assertEqual(rebuilt.get(field), original.get(field), field)

    def test_export_narinfos_rechaza_arch_divergente(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        r = subprocess.run([sys.executable, str(SCRIPT), "export-narinfos",
                            "--inventory", str(out), "--arch", "aarch64",
                            "--out-dir", str(self.base / "exported")],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("arch", r.stderr)

    def test_count_por_compresion(self):
        out = self.base / "inventory.json"
        subprocess.run([sys.executable, str(SCRIPT), "build", "--index-dir",
                        str(self.index), "--arch", "x86_64", "--out", str(out)],
                       check=True, capture_output=True)
        r = subprocess.run([sys.executable, str(SCRIPT), "count",
                            "--inventory", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["by_compression"]["xz"]["paths"], 1)
        self.assertEqual(doc["by_compression"]["zstd"]["paths"], 1)


if __name__ == "__main__":
    unittest.main()
