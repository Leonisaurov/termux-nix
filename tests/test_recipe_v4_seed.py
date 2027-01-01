#!/usr/bin/env python3
"""Tests del seed autenticado del toolchain inmutable Recipe v4."""
import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "scripts" / "recipe-v4-toolchain-seed.py"
MANIFEST = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
SIGN = ROOT / "scripts" / "sign-metadata.sh"


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ToolchainSeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_mod("rv4_seed_test", SEED)
        cls.tmp = Path(tempfile.mkdtemp(prefix="recipe-v4-seed-"))
        cls.addClassCleanup(lambda: __import__("shutil").rmtree(
            cls.tmp, ignore_errors=True))
        cls.key = cls.tmp / "key.pem"
        cls.pub = cls.tmp / "pub.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ed25519",
             "-out", str(cls.key)], check=True, capture_output=True)
        subprocess.run(
            ["openssl", "pkey", "-in", str(cls.key), "-pubout",
             "-out", str(cls.pub)], check=True, capture_output=True)
        cls.export = cls.tmp / "toolchain-export.nar"
        cls.export.write_bytes(b"fake-nar-export-content")
        cls.descriptor = cls.tmp / "recipe-v4-toolchain-seed.json"

    def setUp(self):
        self.base = self.tmp / f"case-{self._testMethodName}"
        self.base.mkdir(parents=True, exist_ok=True)
        self.manifest = self.base / "recipe-v4-toolchain.json"
        self.manifest.write_bytes(MANIFEST.read_bytes())
        self.export_copy = self.base / "toolchain-export.nar"
        self.export_copy.write_bytes(self.export.read_bytes())
        doc = self.mod.build_descriptor(self.manifest, self.export_copy)
        self.desc = self.base / "recipe-v4-toolchain-seed.json"
        self.desc.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        subprocess.run(
            ["bash", str(SIGN), str(self.key), str(self.manifest)], check=True)
        subprocess.run(
            ["bash", str(SIGN), str(self.key), str(self.desc)], check=True)

    def test_descriptor_y_verificacion_firmada(self):
        doc = self.mod.verify_seed(
            self.manifest, self.export_copy, self.desc,
            pubkey=self.pub, require_signature=True)
        self.assertEqual(doc["recipeVersion"], 4)
        self.assertEqual(doc["arch"], "x86_64")
        self.assertEqual(doc["exportSize"], self.export_copy.stat().st_size)
        self.assertFalse(doc["circularDependency"])
        self.assertTrue(doc["bootstrapBoundary"]["independentOfRecipeV4"])

    def test_falla_cerrado_ante_export_o_manifest_alterados(self):
        tampered = self.base / "bad.nar"
        tampered.write_bytes(b"otro-contenido")
        with self.assertRaises(self.mod.SeedError):
            self.mod.verify_seed(
                self.manifest, tampered, self.desc, pubkey=self.pub)
        bad_manifest = self.base / "bad-manifest.json"
        doc = json.loads(self.manifest.read_text())
        doc["components"]["bash"]["version"] = "0.0"
        bad_manifest.write_text(json.dumps(doc))
        with self.assertRaises(self.mod.SeedError):
            self.mod.verify_seed(
                bad_manifest, self.export_copy, self.desc, pubkey=self.pub)

    def test_falla_cerrado_ante_firma_ausente_o_clave_ajena(self):
        no_sig = self.base / "plain.json"
        no_sig.write_bytes(self.manifest.read_bytes())
        os.unlink(str(no_sig) + ".sig") if Path(str(no_sig) + ".sig").exists() else None
        with self.assertRaises(self.mod.SeedError):
            self.mod.verify_seed(
                no_sig, self.export_copy, self.desc, pubkey=self.pub,
                require_signature=True)
        other_key = self.base / "other.pem"
        other_pub = self.base / "other.pub"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ed25519",
             "-out", str(other_key)], check=True, capture_output=True)
        subprocess.run(
            ["openssl", "pkey", "-in", str(other_key), "-pubout",
             "-out", str(other_pub)], check=True, capture_output=True)
        with self.assertRaises(self.mod.SeedError):
            self.mod.verify_seed(
                self.manifest, self.export_copy, self.desc,
                pubkey=other_pub, require_signature=True)

    def test_build_bootstrap_integra_seed_con_frontera_explicita(self):
        text = (ROOT / "scripts" / "build-bootstrap.sh").read_text(
            encoding="utf-8")
        self.assertIn("RECIPE_V4_TOOLCHAIN_SEED", text)
        self.assertIn("recipe-v4-toolchain-seed.py", text)
        self.assertIn("--require-signature", text)
        self.assertIn("deben indicarse juntos", text)
        self.assertIn("recipe-v4-toolchain.json", text)
        self.assertIn("recipe-v4-toolchain-seed.json", text)
        # RV4-GAP-001/5: el catálogo v4 exige seed autenticado y coherente,
        # y las raíces GC y firmas del toolchain se conservan en el prefijo.
        self.assertIn("recipe_v4_catalog_verdict", text)
        self.assertIn("el catálogo requiere Recipe v4 y falta el seed", text)
        self.assertIn("recipeV4Contract no coincide", text)
        self.assertIn("gcroots/recipe-v4-toolchain", text)
        self.assertIn("recipe-v4-toolchain.json.sig", text)
        self.assertIn("recipe-v4-toolchain-seed.json.sig", text)

    def test_import_verifica_todos_los_componentes_y_no_muta_sin_firma(self):
        log = self.base / "nix-store.log"
        fake = self.base / "nix-store"
        fake.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> '{log}'\n"
            "if [ \"$1\" = --import ]; then cat >/dev/null; fi\n"
            "exit 0\n")
        fake.chmod(0o755)
        store = self.base / "store"
        store.mkdir()
        # Sin firma del descriptor: falla antes de llamar a nix-store.
        unsigned_desc = self.base / "unsigned-seed.json"
        unsigned_desc.write_bytes(self.desc.read_bytes())
        with self.assertRaises(self.mod.SeedError):
            self.mod.import_seed(
                self.manifest, self.export_copy, unsigned_desc, store,
                pubkey=self.pub, nix_store=str(fake),
                require_signature=True)
        self.assertFalse(log.exists())
        res = self.mod.import_seed(
            self.manifest, self.export_copy, self.desc, store,
            pubkey=self.pub, nix_store=str(fake), require_signature=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["components"], 54)
        self.assertEqual(res["verifiedPaths"], 108)
        lines = log.read_text().splitlines()
        self.assertEqual(lines[0], "--import")
        self.assertEqual(len([l for l in lines if l.startswith("--verify-path ")]),
                         108)


if __name__ == "__main__":
    unittest.main()
