#!/usr/bin/env python3
"""Tests de scripts/cache-validate.py (B19: NAR corrupto en un lote)."""
import base64
import hashlib
import importlib.util
import lzma
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cache-validate.py"


def load_module():
    spec = importlib.util.spec_from_file_location("cache_validate", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sri(data: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def make_valid_narinfo(cache: Path, store_hash: str, name: str,
                       payload: bytes = b"nar") -> Path:
    nar_name = store_hash + ".nar.xz"
    comp = lzma.compress(payload)
    (cache / nar_name).write_bytes(comp)
    text = (
        f"StorePath: /data/data/com.termux/files/usr/nix/store/"
        f"{store_hash}-{name}\n"
        f"URL: {nar_name}\n"
        "Compression: xz\n"
        f"FileHash: {sri(comp)}\n"
        f"FileSize: {len(comp)}\n"
        f"NarHash: {sri(payload)}\n"
        f"NarSize: {len(payload)}\n"
        "References: \n"
    )
    info = cache / f"{store_hash}.narinfo"
    info.write_text(text)
    return info


class CacheValidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.index = self.root / "index"
        self.cache.mkdir()
        self.index.mkdir()
        self.done = self.root / "catalog-done-x86_64.tsv"
        self.marker = self.root / "marker"

    def test_valido_se_conserva(self):
        info = make_valid_narinfo(self.cache, "a" * 32, "termux-ok-1-x86_64")
        self.done.write_text("")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertTrue(info.exists())
        self.assertEqual(result["incomplete_removed"], 0)
        self.assertFalse(result["checkpoint_changed"])

    def test_corrupto_publicado_solo_descarta_local(self):
        # NAR truncado (Lzma falla) pero el path ya está en el índice previo.
        info = make_valid_narinfo(self.cache, "b" * 32, "termux-x-1-x86_64")
        nar = self.cache / ("b" * 32 + ".nar.xz")
        nar.write_bytes(nar.read_bytes()[:5])
        (self.index / info.name).write_text("ya publicado\n")
        self.done.write_text(
            "x\t/data/data/com.termux/files/usr/nix/store/"
            + "b" * 32 + "-termux-x-1-x86_64\tx86_64\n")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertEqual(result["dropped_published_duplicates"], 1)
        self.assertEqual(result["incomplete_removed"], 0)
        self.assertFalse(result["checkpoint_changed"])
        self.assertIn("b" * 32, self.done.read_text())

    def test_corrupto_no_publicado_reconstruye(self):
        info = make_valid_narinfo(self.cache, "c" * 32, "termux-y-1-x86_64")
        nar = self.cache / ("c" * 32 + ".nar.xz")
        trunc = nar.read_bytes()[:5]
        nar.write_bytes(trunc)  # xz truncado, con FileHash/FileSize coherentes
        text = info.read_text()
        text = text.replace(
            [l for l in text.splitlines() if l.startswith("FileHash: ")][0],
            f"FileHash: {sri(trunc)}")
        text = text.replace(
            [l for l in text.splitlines() if l.startswith("FileSize: ")][0],
            f"FileSize: {len(trunc)}")
        info.write_text(text)
        self.done.write_text(
            "y\t/data/data/com.termux/files/usr/nix/store/"
            + "c" * 32 + "-termux-y-1-x86_64\tx86_64\t1\tdeadbeef\tconv\tdep\n"
            "z\t/data/data/com.termux/files/usr/nix/store/"
            + "d" * 32 + "-termux-z-1-x86_64\tx86_64\t1\tdeadbeef\tconv\tdep\n")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertFalse(nar.exists())
        self.assertEqual(result["incomplete_removed"], 1)
        self.assertTrue(result["checkpoint_changed"])
        self.assertNotIn("c" * 32, self.done.read_text())
        self.assertIn("z\t", self.done.read_text())
        self.assertTrue(any("ilegible" in c for c in result["corrupt"]))

    def test_nar_ausente_no_publicado(self):
        info = make_valid_narinfo(self.cache, "e" * 32, "termux-q-1-x86_64")
        (self.cache / ("e" * 32 + ".nar.xz")).unlink()
        self.done.write_text(
            "q\t/data/data/com.termux/files/usr/nix/store/"
            + "e" * 32 + "-termux-q-1-x86_64\tx86_64\t1\th\tconv\tdep\n")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertEqual(result["incomplete_removed"], 1)
        self.assertEqual(self.done.read_text(), "")
        self.assertTrue(any("ausente" in c for c in result["corrupt"]))

    def test_nar_hash_incorrecto(self):
        info = make_valid_narinfo(self.cache, "f" * 32, "termux-r-1-x86_64")
        nar = self.cache / ("f" * 32 + ".nar.xz")
        # Reempaquetar con otro contenido deja FileHash/FileSize mal.
        nar.write_bytes(lzma.compress(b"otro contenido"))
        self.done.write_text("")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertEqual(result["incomplete_removed"], 1)

    def test_narinfo_sin_campos_de_contenido_es_corrupto(self):
        info = make_valid_narinfo(self.cache, "2" * 32, "termux-m-1-x86_64")
        text = "\n".join(line for line in info.read_text().splitlines()
                         if not line.startswith("NarHash:")) + "\n"
        info.write_text(text)
        self.done.write_text("")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertEqual(result["incomplete_removed"], 1)
        self.assertTrue(any("falta NarHash" in c for c in result["corrupt"]))

    def test_url_fuera_de_cache_no_toca_ficheros(self):
        victim = self.root / "victima.nar.xz"
        victim.write_bytes(b"no tocar")
        info = make_valid_narinfo(self.cache, "3" * 32, "termux-t-1-x86_64")
        text = info.read_text().replace(
            f"URL: {'3' * 32}.nar.xz", "URL: ../victima.nar.xz")
        info.write_text(text)
        self.done.write_text("")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertFalse(info.exists())
        self.assertTrue(victim.exists())
        self.assertTrue(any("fuera de la cache" in c for c in result["corrupt"]))

    def test_compresion_bzip2_valida(self):
        import bz2
        payload = b"nar-bzip2"
        comp = bz2.compress(payload)
        nar = self.cache / ("4" * 32 + ".nar.bz2")
        nar.write_bytes(comp)
        info = self.cache / ("4" * 32 + ".narinfo")
        info.write_text(
            "StorePath: /data/data/com.termux/files/usr/nix/store/"
            + "4" * 32 + "-termux-b-1-x86_64\n"
            f"URL: {nar.name}\nCompression: bzip2\n"
            f"FileHash: {sri(comp)}\nFileSize: {len(comp)}\n"
            f"NarHash: {sri(payload)}\nNarSize: {len(payload)}\n")
        self.done.write_text("")
        result = self.mod.validate(self.cache, self.index, self.done)
        self.assertTrue(info.exists())
        self.assertEqual(result["incomplete_removed"], 0)

    def test_cli_escribe_marcador_y_reporte(self):
        make_valid_narinfo(self.cache, "1" * 32, "termux-a-1-x86_64")
        (self.cache / ("1" * 32 + ".nar.xz")).write_bytes(b"corrupto")
        self.done.write_text(
            "a\t/data/data/com.termux/files/usr/nix/store/"
            + "1" * 32 + "-termux-a-1-x86_64\tx86_64\t1\th\tconv\tdep\n")
        report = self.root / "report.json"
        import subprocess, sys
        proc = subprocess.run(
            [sys.executable, str(SCRIPT),
             "--cache-dir", str(self.cache), "--index-dir", str(self.index),
             "--checkpoint", str(self.done), "--marker", str(self.marker),
             "--report", str(report)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.marker.exists())
        self.assertIn("incomplete_removed", report.read_text())


if __name__ == "__main__":
    unittest.main()
