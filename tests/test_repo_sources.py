#!/usr/bin/env python3
"""Tests de las fuentes declarativas multirrepositorio (M21)."""
import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "repo-sources.py"
CONFIG = ROOT / "sources" / "repos.json"

spec = importlib.util.spec_from_file_location("repo_sources", SCRIPT)
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)


class ConfigTests(unittest.TestCase):
    def test_config_real_valida_y_claves_coinciden(self):
        doc = rs.load_config(CONFIG, check_keys=True)
        self.assertEqual(len(doc["sources"]), 18)
        self.assertEqual(doc["repo_metapackages"], {
            "x11-repo": "termux-x11",
            "root-repo": "termux-root",
            "glibc-repo": "termux-glibc",
            "tur-repo": "termux-tur",
        })
        self.assertEqual(doc["sources"]["termux-main"]["abi"], "bionic")
        self.assertEqual(doc["sources"]["termux-glibc"]["abi"], "glibc")
        self.assertEqual(doc["sources"]["termux-glibc"]["cross_abi_policy"],
                         "allowlist")
        self.assertFalse(doc["sources"]["termux-pacman-main"]["sync"])
        if shutil.which("gpg"):
            for sid, src in doc["sources"].items():
                key = rs.source_key_path(src, CONFIG)
                self.assertEqual(
                    rs.verify_key_file(key, src["key_fingerprint"]),
                    src["key_fingerprint"], msg=sid)

    def test_resuelve_alias_sin_colision(self):
        doc = rs.load_config(CONFIG)
        self.assertEqual(rs.resolve_alias(doc, "x11"), "termux-x11")
        self.assertEqual(rs.resolve_alias(doc, "termux"), "termux-main")
        self.assertEqual(rs.resolve_alias(doc, "glibc"), "termux-glibc")
        self.assertEqual(rs.resolve_alias(doc, "tur"), "termux-tur")
        self.assertIsNone(rs.resolve_alias(doc, "no-existe"))

    def _mutate(self, fn):
        doc = copy.deepcopy(rs.load_config(CONFIG))
        fn(doc)
        return doc

    def test_rechaza_arquitectura_desconocida(self):
        doc = self._mutate(
            lambda d: d["sources"]["termux-main"].__setitem__(
                "architectures", ["riscv64"]))
        with self.assertRaises(rs.SourceError):
            rs.validate_config(doc, CONFIG)

    def test_rechaza_default_enabled_sin_sync(self):
        doc = self._mutate(
            lambda d: d["sources"]["termux-pacman-main"].__setitem__(
                "default_enabled", True))
        with self.assertRaises(rs.SourceError):
            rs.validate_config(doc, CONFIG)

    def test_rechaza_dependencia_permitida_inexistente(self):
        doc = self._mutate(
            lambda d: d["sources"]["termux-x11"]["allowed_dependencies"].append(
                "termux-fantasma"))
        with self.assertRaises(rs.SourceError):
            rs.validate_config(doc, CONFIG)

    def test_rechaza_alias_duplicado(self):
        doc = self._mutate(
            lambda d: d["sources"]["termux-root"].__setitem__(
                "aliases", ["x11"]))
        with self.assertRaises(rs.SourceError):
            rs.validate_config(doc, CONFIG)

    def test_rechaza_metapaquete_sin_fuente(self):
        doc = self._mutate(
            lambda d: d["repo_metapackages"].__setitem__(
                "x11-repo", "termux-inexistente"))
        with self.assertRaises(rs.SourceError):
            rs.validate_config(doc, CONFIG)

    def test_rechaza_formato_y_campos(self):
        for change in (
            lambda d: d["sources"]["termux-main"].__setitem__("format", "rpm"),
            lambda d: d["sources"]["termux-main"].pop("distribution"),
            lambda d: d["sources"]["termux-pacman-main"].pop("db_name"),
            lambda d: d["sources"]["termux-main"].__setitem__(
                "key_fingerprint", "XYZ"),
        ):
            doc = copy.deepcopy(rs.load_config(CONFIG))
            change(doc)
            with self.assertRaises(rs.SourceError):
                rs.validate_config(doc, CONFIG)

    def test_validate_config_ignora_check_keys_salvo_pedido(self):
        doc = copy.deepcopy(rs.load_config(CONFIG))
        doc["sources"]["termux-main"]["key_file"] = "keys/no-existe.pub.gpg"
        rs.validate_config(doc, CONFIG, check_keys=False)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "sources" / "repos.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps(doc))
            with self.assertRaises(rs.SourceError):
                rs.load_config(cfg, check_keys=True)


class UrlAndParseTests(unittest.TestCase):
    def setUp(self):
        self.doc = rs.load_config(CONFIG)

    def test_urls_debian_y_pacman(self):
        main = self.doc["sources"]["termux-main"]
        self.assertEqual(rs.index_urls(main, "x86_64"), {
            "inrelease": "https://packages-cf.termux.dev/apt/termux-main/dists/stable/InRelease",
            "index": "https://packages-cf.termux.dev/apt/termux-main/dists/stable/main/binary-x86_64/Packages",
        })
        tur = self.doc["sources"]["termux-tur"]
        self.assertIn("tur.kcubeterm.com/dists/tur-packages/tur/binary-aarch64/Packages",
                      rs.index_urls(tur, "aarch64")["index"])
        pm = self.doc["sources"]["termux-pacman-main"]
        self.assertEqual(rs.index_urls(pm, "x86_64"), {
            "index": "https://service.termux-pacman.dev/main/x86_64/main.db",
            "sig": "https://service.termux-pacman.dev/main/x86_64/main.db.sig",
        })
        with self.assertRaises(rs.SourceError):
            rs.index_urls(self.doc["sources"]["termux-pacman-cgct"], "aarch64") \
                if "aarch64" not in self.doc["sources"]["termux-pacman-cgct"]["architectures"] \
                else rs.index_urls(self.doc["sources"]["termux-tur-nightly"], "riscv64")

    def test_parse_inrelease_extrae_campos_y_sha256(self):
        text = """\
-----BEGIN PGP SIGNED MESSAGE-----
Hash: SHA256

Origin: termux-x11 x11
Suite: x11
Codename: x11
Architectures: aarch64 x86_64
Components: main
Date: Sat, 19 Dec 2026 04:38:02 UTC
SHA256:
 1111111111111111111111111111111111111111111111111111111111111111 123 main/binary-x86_64/Packages
 2222222222222222222222222222222222222222222222222222222222222222 456 main/binary-aarch64/Packages
-----BEGIN PGP SIGNATURE-----
abc
-----END PGP SIGNATURE-----
"""
        parsed = rs.parse_inrelease(text)
        self.assertEqual(parsed["fields"]["Suite"], "x11")
        self.assertEqual(parsed["fields"]["Codename"], "x11")
        self.assertEqual(
            parsed["sha256"]["main/binary-aarch64/Packages"], "2" * 64)
        self.assertEqual(
            parsed["sha256"]["main/binary-x86_64/Packages"], "1" * 64)

    def test_snapshot_id_determinista_y_sensible_al_indice(self):
        meta = {
            "source": "termux-main", "arch": "x86_64", "format": "debian",
            "distribution": "stable", "component": "main",
            "index_sha256": "a" * 64,
            "key_fingerprint": "CC72CF8BA7DBFA0182877D045A897D96E57CF20C",
            "abi": "bionic",
        }
        self.assertEqual(rs.snapshot_id(meta), rs.snapshot_id(dict(meta)))
        other = dict(meta, index_sha256="b" * 64)
        self.assertNotEqual(rs.snapshot_id(meta), rs.snapshot_id(other))

    def test_inventory_document_lista_fuentes(self):
        inv = rs.inventory_document(self.doc, [])
        self.assertEqual(inv["schema"], 1)
        self.assertEqual(len(inv["sources"]), 18)
        row = inv["sources"]["termux-pacman-glibc"]
        self.assertEqual(row["urls"]["x86_64"]["index"],
                         "https://service.termux-pacman.dev/gpkg/x86_64/gpkg.db")
        self.assertEqual(row["format"], "pacman")
        self.assertEqual(row["abi"], "glibc")

    def test_cli_list_json_y_index_url(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(CONFIG),
             "list", "--json"],
            capture_output=True, text=True, check=True)
        doc = json.loads(proc.stdout)
        self.assertIn("termux-glibc", doc["sources"])
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(CONFIG),
             "index-url", "--source", "x11", "--arch", "x86_64", "--json"],
            capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["source"], "termux-x11")
        self.assertIn("/dists/x11/main/binary-x86_64/Packages",
                      out["urls"]["index"])


if __name__ == "__main__":
    unittest.main()
