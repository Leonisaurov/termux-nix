#!/usr/bin/env python3
"""Regresión: resolver el Release de un snapshot desde su índice.

B13/B14: cuando `catalog-snapshots` alcanzó el tope de 1000 assets, los
snapshots nuevos se publicaron en `catalog-snapshots-2` y cada entrada de
`snapshots-<arch>.json` registra su `release`. `flake-eval` debe localizar el
flake tarball con ese tag; fijarlo a `catalog-snapshots` produce HTTP 404.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESOLVER = ROOT / "scripts" / "resolve-snapshot-asset.py"
WORKFLOW = ROOT / ".github" / "workflows" / "flake-eval.yml"


def make_entry(sid: str, arch: str, release: str | None = None,
               component: str = "termux-flake.tar.gz") -> dict:
    asset = f"flake-{arch}-{sid}.tar.gz"
    entry = {
        "snapshot": sid,
        "arch": arch,
        "generated": "2026-12-23T18:25:20Z",
        "components": {},
        "assets": {
            component: asset,
            component + ".sig": asset + ".sig",
        },
    }
    if release is not None:
        entry["release"] = release
    return entry


class ResolveSnapshotAssetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.index = self.base / "snapshots-x86_64.json"

    def write_index(self, entries, arch="x86_64"):
        self.index.write_text(json.dumps({
            "schema": 1,
            "arch": arch,
            "snapshots": entries,
        }))

    def run_resolver(self, sid, arch="x86_64"):
        return subprocess.run([
            sys.executable, str(RESOLVER),
            "--snapshots-index", str(self.index),
            "--arch", arch, "--snapshot", sid,
        ], capture_output=True, text=True)

    def test_resuelve_release_secundario_y_default(self):
        sid_second = "a" * 64
        sid_default = "b" * 64
        self.write_index([
            make_entry(sid_second, "x86_64", "catalog-snapshots-2"),
            make_entry(sid_default, "x86_64"),
        ])
        r = self.run_resolver(sid_second)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout.strip().split("\t"),
            ["catalog-snapshots-2",
             f"flake-x86_64-{sid_second}.tar.gz",
             f"flake-x86_64-{sid_second}.tar.gz.sig"])
        r2 = self.run_resolver(sid_default)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout.strip().split("\t")[0],
                         "catalog-snapshots")

    def test_falla_cerrado_si_snapshot_ausente_duplicado_o_arch_distinta(self):
        sid = "c" * 64
        self.write_index([make_entry(sid, "x86_64", "catalog-snapshots-2")])
        r = self.run_resolver("d" * 64)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ausente del índice", r.stderr)
        r_arch = self.run_resolver(sid, arch="aarch64")
        self.assertNotEqual(r_arch.returncode, 0)
        self.assertIn("se esperaba", r_arch.stderr)
        self.write_index([
            make_entry(sid, "x86_64", "catalog-snapshots-2"),
            make_entry(sid, "x86_64", "catalog-snapshots-2"),
        ])
        r_dup = self.run_resolver(sid)
        self.assertNotEqual(r_dup.returncode, 0)
        self.assertIn("duplicado", r_dup.stderr)

    def test_falla_cerrado_ante_release_o_assets_invalidos(self):
        sid = "e" * 64
        self.write_index([make_entry(sid, "x86_64", "../otro")])
        r = self.run_resolver(sid)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("release de snapshot inválido", r.stderr)

        entry = make_entry(sid, "x86_64", "catalog-snapshots-2")
        del entry["assets"]["termux-flake.tar.gz.sig"]
        self.write_index([entry])
        r_sig = self.run_resolver(sid)
        self.assertNotEqual(r_sig.returncode, 0)
        self.assertIn("firma de termux-flake.tar.gz", r_sig.stderr)

        entry = make_entry(sid, "x86_64", "catalog-snapshots-2")
        entry["assets"]["termux-flake.tar.gz"] = "../../evil.tar.gz"
        self.write_index([entry])
        r_name = self.run_resolver(sid)
        self.assertNotEqual(r_name.returncode, 0)
        self.assertIn("nombre de asset inválido", r_name.stderr)

        self.write_index([{
            "snapshot": sid, "arch": "x86_64",
            "release": "catalog-snapshots-2",
        }])
        r_assets = self.run_resolver(sid)
        self.assertNotEqual(r_assets.returncode, 0)
        self.assertIn("sin mapa 'assets'", r_assets.stderr)


class FlakeEvalWorkflowResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text()

    def test_localiza_flake_por_release_del_indice_no_tag_fijo(self):
        text = self.text
        self.assertNotIn(
            "releases/download/catalog-snapshots/flake-$ARCH-$SNAPSHOT.tar.gz",
            text)
        self.assertIn("snapshots-$ARCH.json", text)
        self.assertIn("scripts/resolve-snapshot-asset.py", text)
        self.assertIn("--arch \"$ARCH\" --snapshot \"$SNAPSHOT\"", text)
        self.assertIn(
            "FLAKE_BASE_URL=\"https://github.com/$GITHUB_REPOSITORY/"
            "releases/download/$SNAPSHOT_RELEASE\"", text)
        self.assertIn("\"$FLAKE_BASE_URL/$FLAKE_ASSET\"", text)
        self.assertIn("\"$FLAKE_BASE_URL/$FLAKE_SIG_ASSET\"", text)

    def test_conserva_verificaciones_firma_y_sha256(self):
        text = self.text
        self.assertIn(
            "openssl pkeyutl -verify -pubin -inkey keys/catalog-metadata.pub.pem",
            text)
        self.assertIn("-in \"$RUNNER_TEMP/snapshot.json\"", text)
        self.assertIn("-in \"$RUNNER_TEMP/base-flake-$ARCH.tar.gz\"", text)
        self.assertIn("comps[name][\"sha256\"]", text)
        self.assertIn("no coincide con snapshot.json firmado", text)


if __name__ == "__main__":
    unittest.main()
