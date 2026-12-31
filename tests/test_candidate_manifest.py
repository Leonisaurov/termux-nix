#!/usr/bin/env python3
"""Tests offline del manifiesto firmado de candidato M21."""
import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "candidate-manifest.py"
SOURCES = ROOT / "scripts" / "repo-sources.py"

spec = importlib.util.spec_from_file_location("candidate_manifest", SCRIPT)
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)

rs_spec = importlib.util.spec_from_file_location("repo_sources", SOURCES)
rs = importlib.util.module_from_spec(rs_spec)
rs_spec.loader.exec_module(rs)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CandidateManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="candman-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.rp = self.tmp / "rp"
        self.cs = self.tmp / "cs"
        self.out = self.tmp / "out"
        self.rp.mkdir()
        self.cs.mkdir()
        self.key = self.tmp / "key.pem"
        self.pub = self.tmp / "pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519",
                        "-out", str(self.key)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.key), "-pubout",
                        "-out", str(self.pub)], check=True)
        self.config = self.tmp / "repos.json"
        self._write_config()
        self._write_fixture()

    def _write_config(self):
        doc = {
            "schema": 1,
            "sources": {
                "termux-main": {
                    "format": "debian", "architectures": ["x86_64", "aarch64"],
                    "base_url": "https://example.invalid/apt",
                    "key_file": "keys/unused.gpg",
                    "key_fingerprint": "CC72CF8BA7DBFA0182877D045A897D96E57CF20C",
                    "priority": 100, "abi": "bionic", "trust": "official",
                    "stability": "stable", "sync": True,
                    "default_enabled": True,
                    "allowed_dependencies": ["termux-main"],
                    "distribution": "stable", "component": "main",
                },
                "termux-x11": {
                    "format": "debian", "architectures": ["x86_64", "aarch64"],
                    "base_url": "https://example.invalid/apt",
                    "key_file": "keys/unused.gpg",
                    "key_fingerprint": "CC72CF8BA7DBFA0182877D045A897D96E57CF20C",
                    "priority": 90, "abi": "bionic", "trust": "official",
                    "stability": "stable", "sync": True,
                    "default_enabled": False,
                    "allowed_dependencies": ["termux-main", "termux-x11"],
                    "distribution": "x11", "component": "main",
                },
            },
        }
        self.config.write_text(json.dumps(doc), encoding="utf-8")
        self.cfg_doc = doc

    def _sign(self, path: Path):
        subprocess.run(["bash", str(ROOT / "scripts" / "sign-metadata.sh"),
                        str(self.key), str(path)], check=True)

    def _write_fixture(self):
        for arch in ("x86_64", "aarch64"):
            idx = sha256_bytes(f"idx-{arch}".encode())
            src = self.cfg_doc["sources"]["termux-x11"]
            snap = rs.snapshot_id({
                "source": "termux-x11", "arch": arch, "format": "debian",
                "distribution": src["distribution"],
                "component": src["component"],
                "index_sha256": idx,
                "key_fingerprint": src["key_fingerprint"],
                "abi": src["abi"],
            })
            ck = {
                "source": "termux-x11", "arch": arch, "format": "debian",
                "abi": "bionic", "index_sha256": idx,
                "upstream_index_sha256": idx,
                "manifest_sha256": sha256_bytes(b"manifest"),
                "snapshot": snap, "sync_complete": True,
            }
            (self.rp / f"checkpoint-state-termux-x11-{arch}.json").write_text(
                json.dumps(ck), encoding="utf-8")
            (self.rp / f"catalog-termux-x11-{arch}.tsv").write_text(
                f"xeyes\t1.0-1\t/store/xeyes\n", encoding="utf-8")
            inv = {
                "schema": 1, "arch": arch, "count": 1,
                "index_sha256": sha256_bytes(f"inv-{arch}".encode()),
                "paths": {"x": {}},
            }
            (self.rp / f"inventory-termux-x11-{arch}.json").write_text(
                json.dumps(inv), encoding="utf-8")
            (self.rp / f"termux-x11-{arch}-flake.tar.gz").write_bytes(
                f"flake-{arch}".encode())
            (self.rp / f"narinfo-index-termux-x11-{arch}.tar.gz").write_bytes(
                f"narinfo-{arch}".encode())
            for name in (
                    f"checkpoint-state-termux-x11-{arch}.json",
                    f"catalog-termux-x11-{arch}.tsv",
                    f"inventory-termux-x11-{arch}.json",
                    f"termux-x11-{arch}-flake.tar.gz"):
                self._sign(self.rp / name)

            main_sid = sha256_bytes(f"main-{arch}".encode())
            flake_bytes = f"main-flake-{arch}".encode()
            comps = {
                "catalog.tsv": {"sha256": sha256_bytes(b"cat"), "size": 3},
                "termux-flake.tar.gz": {
                    "sha256": sha256_bytes(flake_bytes),
                    "size": len(flake_bytes)},
            }
            assets = {
                "catalog.tsv": f"catalog-{arch}-{main_sid}.tsv",
                "termux-flake.tar.gz": f"flake-{arch}-{main_sid}.tar.gz",
            }
            (self.cs / f"snapshots-{arch}.json").write_text(json.dumps({
                "schema": 1, "arch": arch, "snapshots": [{
                    "snapshot": main_sid, "arch": arch,
                    "generated": "2026-12-21T00:00:00Z",
                    "components": comps, "assets": assets,
                }],
            }), encoding="utf-8")
        agg_id = sha256_bytes(b"agg")
        latest = {
            "schema": 1, "name": "termux-multiarch", "id": agg_id,
            "generated": "2026-12-21T00:00:00Z",
            "tarball": {
                "url": f"https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots/termux-multiarch-{agg_id}.tar.gz",
                "sha256": sha256_bytes(b"agg-tar"), "size": 10,
                "narHash": "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            },
            "inputs": {}, "lock_version": 7,
        }
        for arch in ("x86_64", "aarch64"):
            sid = sha256_bytes(f"main-{arch}".encode())
            flake_bytes = f"main-flake-{arch}".encode()
            latest["inputs"][arch] = {
                "schema": 1, "arch": arch, "snapshot": sid,
                "generated": "2026-12-21T00:00:00Z",
                "flake": {
                    "sha256": sha256_bytes(flake_bytes),
                    "size": len(flake_bytes),
                    "narHash": "sha256-"
                    + __import__("base64").b64encode(
                        hashlib.sha256(flake_bytes).digest()).decode(),
                    "url": f"https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots/flake-{arch}-{sid}.tar.gz",
                },
            }
        self.latest = latest
        latest_path = self.cs / "termux-multiarch-latest.json"
        latest_path.write_text(json.dumps(latest), encoding="utf-8")
        self._sign(latest_path)

    def _run(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              capture_output=True, text=True)

    def test_build_and_verify_ok_con_copias_inmutables(self):
        r = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test",
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(self.out), "--config", str(self.config),
            "--pubkey", str(self.pub), "--key-file", str(self.key),
            "--source-commit", "a" * 40,
            "--created", "2026-12-21T12:00:00Z")
        self.assertEqual(r.returncode, 0, r.stderr)
        manifest = self.out / "candidate-v0.3.0-m21-rc2-test.json"
        pin = self.out / "pin-termux-nix-v0.3.0-m21-rc2-test.json"
        self.assertTrue(manifest.is_file())
        self.assertTrue((self.out / (manifest.name + ".sig")).is_file())
        self.assertTrue(pin.is_file())
        doc = json.loads(manifest.read_text())
        self.assertEqual(doc["source_count"], 2)
        self.assertTrue(doc["not_stable"])
        entry = doc["sources"]["termux-x11"]["x86_64"]
        self.assertEqual(entry["artifacts"]["catalog"]["rows"], 1)
        self.assertEqual(entry["artifacts"]["inventory"]["count"], 1)
        for suffix in ("catalog.tsv", "catalog.tsv.sig",
                       "inventory.json", "inventory.json.sig",
                       "checkpoint-state.json", "checkpoint-state.json.sig",
                       "flake.tar.gz", "flake.tar.gz.sig",
                       "narinfo-index.tar.gz"):
            matches = list((self.out / "immutable").glob(
                f"source-termux-x11-x86_64-{entry['snapshot']}-*-{suffix}"))
            self.assertEqual(len(matches), 1, f"{suffix}: {matches}")
            self.assertTrue(matches[0].is_file(), suffix)
        r = self._run(
            "verify", "--manifest", str(manifest), "--pin", str(pin),
            "--config", str(self.config), "--pubkey", str(self.pub))
        self.assertEqual(r.returncode, 0, r.stderr)
        # Firma o contenido alterado debe fallar fail-closed.
        manifest.write_text(manifest.read_text() + " ", encoding="utf-8")
        r = self._run(
            "verify", "--manifest", str(manifest),
            "--config", str(self.config), "--pubkey", str(self.pub))
        self.assertNotEqual(r.returncode, 0)
        # Un artefacto de fuente opt-in manipulado (URL/hash/firma) falla
        # fail-closed en verify (el bloque no puede quedar como código muerto).
        fresh = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test2",
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(self.tmp / "out2"),
            "--config", str(self.config), "--pubkey", str(self.pub),
            "--key-file", str(self.key),
            "--source-commit", "a" * 40,
            "--created", "2026-12-21T12:00:00Z")
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        m2 = self.tmp / "out2" / "candidate-v0.3.0-m21-rc2-test2.json"
        doc2 = json.loads(m2.read_text())
        src_art = doc2["sources"]["termux-x11"]["x86_64"]["artifacts"]["flake"]
        src_art["url"] = src_art["url"].replace("catalog-snapshots", "otro-release")
        m2.write_text(json.dumps(doc2, indent=2, sort_keys=True) + "\n")
        r = self._run(
            "verify", "--manifest", str(m2),
            "--config", str(self.config), "--pubkey", str(self.pub))
        self.assertNotEqual(r.returncode, 0)

    def test_rechaza_snapshot_no_determinista(self):
        ck_path = self.rp / "checkpoint-state-termux-x11-x86_64.json"
        ck = json.loads(ck_path.read_text())
        ck["snapshot"] = "0" * 64
        ck_path.write_text(json.dumps(ck), encoding="utf-8")
        self._sign(ck_path)
        r = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test",
            "--source-commit", "a" * 40,
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(self.out), "--config", str(self.config),
            "--pubkey", str(self.pub))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no determinista", r.stderr)

    def test_rechaza_firma_invalida_o_falta_fuente(self):
        cat = self.rp / "catalog-termux-x11-x86_64.tsv"
        cat.write_text("alterado\t9\t/store/x\n", encoding="utf-8")
        r = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test",
            "--source-commit", "a" * 40,
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(self.out), "--config", str(self.config),
            "--pubkey", str(self.pub))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("firma inválida", r.stderr)

    def test_schema2_liga_commit_completo_y_schema1_historico_valida(self):
        out = self.tmp / "out-schema"
        r = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test",
            "--source-commit", "b" * 40,
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(out), "--config", str(self.config),
            "--pubkey", str(self.pub), "--key-file", str(self.key),
            "--created", "2026-12-21T12:00:00Z")
        self.assertEqual(r.returncode, 0, r.stderr)
        manifest = out / "candidate-v0.3.0-m21-rc2-test.json"
        doc = json.loads(manifest.read_text())
        self.assertEqual(doc["schema"], 2)
        self.assertEqual(doc["source_commit"], "b" * 40)
        self.assertEqual(doc["release_tag"], "v0.3.0-m21-rc2-test")
        r = self._run(
            "verify", "--manifest", str(manifest),
            "--config", str(self.config), "--pubkey", str(self.pub))
        self.assertEqual(r.returncode, 0, r.stderr)
        # Un schema 2 con commit corto o sin él falla cerrado.
        for field, value in (("source_commit", "b" * 7),
                             ("source_commit", None),
                             ("release_tag", "otro-tag")):
            bad = copy.deepcopy(doc)
            if value is None:
                bad.pop(field, None)
            else:
                bad[field] = value
            bp = out / f"bad-{field}-{value}.json"
            bp.write_text(json.dumps(bad, indent=2, sort_keys=True) + "\n")
            self._sign(bp)
            r = self._run(
                "verify", "--manifest", str(bp),
                "--config", str(self.config), "--pubkey", str(self.pub))
            self.assertNotEqual(r.returncode, 0, (field, value))
        # Compatibilidad histórica: un manifiesto schema 1 sigue validando.
        hist = copy.deepcopy(doc)
        hist["schema"] = 1
        hist.pop("source_commit", None)
        hist.pop("release_tag", None)
        hp = out / "historical-schema1.json"
        hp.write_text(json.dumps(hist, indent=2, sort_keys=True) + "\n")
        self._sign(hp)
        r = self._run(
            "verify", "--manifest", str(hp),
            "--config", str(self.config), "--pubkey", str(self.pub))
        self.assertEqual(r.returncode, 0, r.stderr)
        # El build nuevo no acepta un commit corto.
        r = self._run(
            "build", "--tag", "v0.3.0-m21-rc2-test",
            "--source-commit", "b" * 7,
            "--rp-dir", str(self.rp), "--cs-dir", str(self.cs),
            "--out-dir", str(out), "--config", str(self.config),
            "--pubkey", str(self.pub))
        self.assertNotEqual(r.returncode, 0)


    def test_verify_rechaza_manifest_malformado_o_duplicado(self):
        tmp = self.tmp / "bad-manifests"
        tmp.mkdir()
        for label, body in (
                ("syntax", "{truncado"),
                ("top-level", "[]"),
                ("duplicate", '{"schema": 1, "schema": 1}'),
                ("nan", '{"schema": 1, "x": NaN}')):
            with self.subTest(label=label):
                path = tmp / f"{label}.json"
                path.write_text(body, encoding="utf-8")
                r = self._run(
                    "verify", "--manifest", str(path),
                    "--config", str(self.config), "--pubkey", str(self.pub))
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("candidate-manifest: FAIL", r.stderr)


if __name__ == "__main__":
    unittest.main()
