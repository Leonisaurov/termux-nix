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
from types import SimpleNamespace
from unittest import mock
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



class FetchAtomicAndCliRegressionTests(unittest.TestCase):
    def setUp(self):
        self.doc = rs.load_config(CONFIG)

    def test_config_base_url_obligatoria_y_errores_controlados(self):
        for change in (
            lambda d: d["sources"]["termux-main"].pop("base_url"),
            lambda d: d["sources"]["termux-main"].__setitem__("base_url", 42),
            lambda d: d["sources"]["termux-main"].__setitem__(
                "base_url", "ftp://example.test/repo"),
            lambda d: d["sources"]["termux-main"].__setitem__("key_file", None),
            lambda d: d["sources"]["termux-main"].__setitem__(
                "aliases", "no-es-lista"),
            lambda d: d["sources"]["termux-main"].__setitem__(
                "priority", True),
        ):
            doc = copy.deepcopy(self.doc)
            change(doc)
            with self.assertRaises(rs.SourceError):
                rs.validate_config(doc, CONFIG)

    def test_verify_inrelease_propaga_timeout_y_acepta_subclave(self):
        src = copy.deepcopy(self.doc["sources"]["termux-main"])
        primary = src["key_fingerprint"]
        sub = "F" * 40
        index_bytes = b"Package: demo\nVersion: 1\n"
        sha = rs._sha256_bytes(index_bytes)
        rel = f"{src['component']}/binary-x86_64/Packages"
        inrelease = f"""\
-----BEGIN PGP SIGNED MESSAGE-----
Hash: SHA256

Suite: stable
Codename: stable
--
SHA256:
 {sha} 123 {rel}
-----BEGIN PGP SIGNATURE-----
x
-----END PGP SIGNATURE-----
""".encode()
        seen = {}

        def fake_fetch(url, timeout=60.0, retries=3):
            seen["url"] = url
            seen["timeout"] = timeout
            return inrelease

        result = SimpleNamespace(
            returncode=0, stderr="",
            stdout=f"[GNUPG:] VALIDSIG {sub} 2026-01-01 1700000000 0 "
                   f"4 0 22 8 00 {primary}\n")
        with mock.patch.object(rs, "fetch_bytes", side_effect=fake_fetch), \
                mock.patch.object(rs.shutil, "which", return_value="/usr/bin/gpg"), \
                mock.patch.object(rs, "verify_key_file", return_value=primary), \
                mock.patch.object(rs.subprocess, "run", return_value=result):
            check = rs.verify_inrelease(index_bytes, src, "x86_64", CONFIG,
                                        timeout=7.5)
        self.assertTrue(check["verified"])
        self.assertEqual(check["key_fingerprint"], sub)
        self.assertEqual(seen["timeout"], 7.5)
        self.assertTrue(seen["url"].endswith("/dists/stable/InRelease"))

        wrong = SimpleNamespace(
            returncode=0, stderr="",
            stdout=f"[GNUPG:] VALIDSIG {sub} 2026-01-01 1700000000 0 "
                   f"4 0 22 8 00 {'E' * 40}\n")
        with mock.patch.object(rs, "fetch_bytes", side_effect=fake_fetch), \
                mock.patch.object(rs.shutil, "which", return_value="/usr/bin/gpg"), \
                mock.patch.object(rs, "verify_key_file", return_value=primary), \
                mock.patch.object(rs.subprocess, "run", return_value=wrong):
            with self.assertRaises(rs.SourceError):
                rs.verify_inrelease(index_bytes, src, "x86_64", CONFIG)

    def test_fetch_source_atomico_preserva_snapshot_previo_al_fallar(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            upstream = base / "apt"
            pkg_dir = upstream / "dists" / "stable" / "main" / "binary-x86_64"
            pkg_dir.mkdir(parents=True)
            index = pkg_dir / "Packages"
            index.write_text("Package: old\nVersion: 1\n")
            doc = copy.deepcopy(self.doc)
            src = doc["sources"]["termux-main"]
            src["base_url"] = f"file://{upstream}"
            out = base / "out"
            meta1 = rs.fetch_source(doc, "termux-main", "x86_64", out, CONFIG,
                                    verify=False, count_packages=True)
            self.assertEqual(meta1["packages"], 1)
            dest = out / "termux-main" / "x86_64"
            old_index = (dest / "Packages").read_bytes()
            old_meta = (dest / "meta.json").read_bytes()
            self.assertEqual(old_index, b"Package: old\nVersion: 1\n")

            with mock.patch.object(rs, "fetch_bytes",
                                   side_effect=rs.SourceError("caída de red")):
                with self.assertRaises(rs.SourceError):
                    rs.fetch_source(doc, "termux-main", "x86_64", out, CONFIG,
                                    verify=False)
            self.assertEqual((dest / "Packages").read_bytes(), old_index)
            self.assertEqual((dest / "meta.json").read_bytes(), old_meta)
            leftovers = [p.name for p in dest.parent.iterdir()
                         if p.name.startswith(".x86_64.")]
            self.assertEqual(leftovers, [])

            index.write_text("Package: new\nVersion: 2\n\nPackage: two\nVersion: 1\n")
            meta2 = rs.fetch_source(doc, "termux-main", "x86_64", out, CONFIG,
                                    verify=False, count_packages=True)
            self.assertEqual(meta2["packages"], 2)
            self.assertNotEqual(meta2["snapshot"], meta1["snapshot"])
            self.assertEqual((dest / "Packages").read_text(),
                             index.read_text())

    def test_list_json_y_humano_filtran_igual_include_disabled(self):
        def run(*extra):
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--config", str(CONFIG),
                 "list", *extra],
                capture_output=True, text=True, check=True).stdout
        default_json = json.loads(run("--json"))
        all_json = json.loads(run("--json", "--include-disabled"))
        self.assertNotIn("termux-pacman-main", default_json["sources"])
        self.assertIn("termux-pacman-main", all_json["sources"])
        default_human = run()
        all_human = run("--include-disabled")
        self.assertNotIn("termux-pacman-main", default_human)
        self.assertIn("termux-pacman-main", all_human)

    def test_fetch_all_inventario_incluye_fallos_y_meta_previo(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            upstream = base / "apt"
            (upstream / "dists" / "stable" / "main" / "binary-x86_64").mkdir(
                parents=True)
            sources = {}
            for sid in ("one", "two"):
                sources[sid] = {
                    "format": "debian",
                    "base_url": f"file://{upstream}",
                    "architectures": ["x86_64"],
                    "key_file": "keys/unused.pub",
                    "key_fingerprint": "A" * 40,
                    "priority": 50,
                    "abi": "bionic",
                    "trust": "test",
                    "stability": "test",
                    "sync": True,
                    "default_enabled": False,
                    "allowed_dependencies": [],
                    "distribution": "stable",
                    "component": "main",
                }
            cfg = base / "sources" / "repos.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({
                "schema": 1, "sources": sources,
                "repo_metapackages": {}}))
            out = base / "out"
            prior_dir = out / "one" / "x86_64"
            prior_dir.mkdir(parents=True)
            prior = {"source": "one", "arch": "x86_64", "format": "debian",
                     "snapshot": "prior-snapshot", "index_sha256": "a" * 64,
                     "verified": True, "url": "file://old",
                     "size": 1, "packages": 9}
            (prior_dir / "meta.json").write_text(json.dumps(prior))
            inv = base / "inventory.json"
            with mock.patch.object(rs, "fetch_source",
                                   side_effect=rs.SourceError("offline")):
                rc = rs.main(["--config", str(cfg), "fetch-all",
                              "--arch", "x86_64", "--out-dir", str(out),
                              "--inventory-out", str(inv)])
            self.assertEqual(rc, 1)
            doc = json.loads(inv.read_text())
            self.assertEqual({(f["source"], f["arch"]) for f in doc["failures"]},
                             {("one", "x86_64"), ("two", "x86_64")})
            one = doc["sources"]["one"]["verified"]["x86_64"]
            self.assertEqual(one["snapshot"], "prior-snapshot")
            self.assertEqual(one["packages"], 9)
            self.assertEqual(doc["sources"]["two"]["verified"], {})


if __name__ == "__main__":
    unittest.main()


class MetadataRobustnessTests(unittest.TestCase):
    """TN-002: configuración/metadatos malformados fallan controladamente."""

    def test_config_json_invalido_y_tipos_inesperados(self):
        cases = {
            "syntax": "{truncado",
            "top-level": "[]",
            "duplicate": '{"schema": 1, "schema": 1, "sources": {}}',
            "schema-bool": '{"schema": true, "sources": {}}',
            "sources-list": '{"schema": 1, "sources": []}',
            "nan": '{"schema": 1, "sources": {}, "x": NaN}',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as tmp:
                    cfg = Path(tmp) / "repos.json"
                    cfg.write_text(body, encoding="utf-8")
                    with self.assertRaises(rs.SourceError):
                        rs.load_config(cfg)
                    proc = subprocess.run(
                        [sys.executable, str(SCRIPT), "--config", str(cfg),
                         "list"],
                        capture_output=True, text=True, check=False)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertIn("repo-sources:", proc.stderr)

    def test_config_utf8_invalido_y_metapaquetes_tipo(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "repos.json"
            cfg.write_bytes(b'{"schema": 1, "sources": {"x": "\xff"}}')
            with self.assertRaises(rs.SourceError):
                rs.load_config(cfg)
        doc = rs.load_config(CONFIG)
        for change in (
                lambda d: d.__setitem__("repo_metapackages", []),
                lambda d: d.__setitem__("repo_metapackages", {"x": 1}),
                lambda d: d.__setitem__("system_virtual_dependencies", "sh"),
                lambda d: d.__setitem__("system_virtual_dependencies", [1])):
            bad = copy.deepcopy(doc)
            change(bad)
            with self.assertRaises(rs.SourceError):
                rs.validate_config(bad, CONFIG)

    def test_cli_snapshot_id_y_inventory_rechazan_metadata_malformada(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bad = base / "meta.json"
            bad.write_text("{truncado", encoding="utf-8")
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "snapshot-id",
                 "--meta", str(bad)],
                capture_output=True, text=True, check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("repo-sources:", r.stderr)

            meta_dir = base / "metas" / "termux-main" / "x86_64"
            meta_dir.mkdir(parents=True)
            (meta_dir / "meta.json").write_text("[]", encoding="utf-8")
            r2 = subprocess.run(
                [sys.executable, str(SCRIPT), "inventory",
                 "--meta-dir", str(base / "metas")],
                capture_output=True, text=True, check=False)
            self.assertNotEqual(r2.returncode, 0)
            self.assertNotIn("Traceback", r2.stderr)
            self.assertIn("repo-sources:", r2.stderr)
