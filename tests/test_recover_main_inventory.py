#!/usr/bin/env python3
"""Tests de recuperación verificada del inventario de termux-main."""
import base64
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "recover-main-inventory.py"
STORE = "/data/data/com.termux/files/usr/nix/store"
REPO = "Leonisaurov/termux-nix"
ALPHABET = "0123456789abcdfghijklmnpqrsvwxyz"

spec = importlib.util.spec_from_file_location("recover_main_inv", SCRIPT)
rmi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rmi)


def encode_nix32(data: bytes) -> str:
    n = int.from_bytes(data, "little")
    chars = []
    for _ in range(52):
        chars.append(ALPHABET[n & 31])
        n >>= 5
    return "".join(reversed(chars))


def _sign(path: Path, key: Path) -> Path:
    sig = path.with_name(path.name + ".sig")
    subprocess.run(
        ["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
         "-in", str(path), "-out", str(sig)],
        check=True, capture_output=True)
    return sig


class RecoverMainInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.meta_key = self.base / "meta.key"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519",
             "-out", str(self.meta_key)],
            check=True, capture_output=True)
        self.meta_pub = self.base / "meta.pub.pem"
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.meta_key), "-pubout",
             "-out", str(self.meta_pub)],
            check=True, capture_output=True)
        self.cache_priv = Ed25519PrivateKey.generate()
        raw_pub = self.cache_priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.cache_key_text = (
            "termux-catalog:" + base64.b64encode(raw_pub).decode())
        self.cache_pub = self.base / "cache-public.key"
        self.cache_pub.write_text(self.cache_key_text + "\n")

    def make_fixture(self, entries, subset_tags=None, tamper_sig=False,
                     tamper_digest=False):
        base = self.base
        index_dir = base / "index"
        assets_dir = base / "assets"
        index_dir.mkdir(exist_ok=True)
        assets_dir.mkdir(exist_ok=True)
        names = {}
        for i, entry in enumerate(entries):
            name = entry["name"]
            hash_part = f"{i + 1:032d}"
            basename = f"{hash_part}-termux-{name}-1.0-aarch64"
            store_path = f"{STORE}/{basename}"
            names[name] = {
                "hash_part": hash_part,
                "basename": basename,
                "store_path": store_path,
                "file_sha": hashlib.sha256(f"file-{name}".encode()).digest(),
                "nar_sha": hashlib.sha256(f"nar-{name}".encode()).digest(),
                "size": 100 + i,
                "nar_size": 200 + i,
                "tag": entry.get("tag", "nar-aarch64-1"),
                "asset": f"asset-{name}.nar.zst",
            }
        raws = {}
        tags_by_name = {}
        for entry in entries:
            name = entry["name"]
            info = names[name]
            refs = entry.get("refs", [])
            full_refs = sorted(f"{STORE}/{names[r]['basename']}" for r in refs)
            nar_hash = "sha256:" + encode_nix32(info["nar_sha"])
            msg = (f"1;{info['store_path']};{nar_hash};{info['nar_size']};"
                   f"{','.join(full_refs)}").encode()
            if tamper_sig:
                sig_bytes = b"\x00" * 64
            else:
                sig_bytes = self.cache_priv.sign(msg)
            sig = base64.b64encode(sig_bytes).decode()
            url = (f"https://github.com/{REPO}/releases/download/"
                   f"{info['tag']}/{info['asset']}")
            lines = [
                f"StorePath: {info['store_path']}",
                f"URL: {url}",
                "Compression: zstd",
                f"FileHash: sha256:{encode_nix32(info['file_sha'])}",
                f"FileSize: {info['size']}",
                f"NarHash: {nar_hash}",
                f"NarSize: {info['nar_size']}",
                "References: " + " ".join(names[r]["basename"] for r in refs),
                f"Sig: termux-catalog:{sig}",
            ]
            raw = ("\n".join(lines) + "\n").encode()
            raws[info["hash_part"]] = raw
            (index_dir / f"{info['hash_part']}.narinfo").write_bytes(raw)
            tags_by_name[name] = info["tag"]
        # Assets JSON por shard.
        by_tag = {}
        for entry in entries:
            info = names[entry["name"]]
            by_tag.setdefault(info["tag"], []).append({
                "name": info["asset"],
                "size": info["size"],
                "digest": ("sha256:" + "0" * 64 if tamper_digest
                           else "sha256:" + info["file_sha"].hex()),
            })
        for tag, assets in by_tag.items():
            (assets_dir / f"{tag}.json").write_text(
                json.dumps({"tag_name": tag, "assets": assets}))
        # Catálogo firmado.
        catalog = base / "catalog-aarch64.tsv"
        catalog.write_text("".join(
            f"{e['name']}\t1.0\t{names[e['name']]['store_path']}\n"
            for e in entries))
        catalog_sig = _sign(catalog, self.meta_key)
        (index_dir / "catalog.tsv").write_bytes(catalog.read_bytes())
        (index_dir / "public.key").write_text(self.cache_key_text + "\n")
        (index_dir / "nix-cache-info").write_text(f"StoreDir: {STORE}\n")
        # Manifiesto firmado (índice completo o subconjunto por tags).
        exclude = set(subset_tags or [])
        selected = [
            (stem, raw) for stem, raw in sorted(raws.items())
            if names[[n for n, v in names.items()
                      if v["hash_part"] == stem][0]]["tag"] not in exclude
        ]
        h = hashlib.sha256()
        for _, raw in selected:
            h.update(raw)
        manifest = base / "manifest.json"
        manifest.write_text(json.dumps({
            "arch": "aarch64",
            "catalog_rows": len(entries),
            "index_sha256": h.hexdigest(),
            "narinfos": len(selected),
            "public_key": self.cache_key_text,
        }, sort_keys=True))
        manifest_sig = _sign(manifest, self.meta_key)
        return {
            "index_dir": index_dir,
            "assets_dir": assets_dir,
            "catalog": catalog,
            "catalog_sig": catalog_sig,
            "manifest": manifest,
            "manifest_sig": manifest_sig,
            "names": names,
        }

    def run_recover(self, fx, sign=False, extra_args=()):
        out = self.base / "out" / "inventory-aarch64.json"
        report = self.base / "out" / "report.json"
        args = [
            sys.executable, str(SCRIPT), "--arch", "aarch64",
            "--index-dir", str(fx["index_dir"]),
            "--catalog-tsv", str(fx["catalog"]),
            "--catalog-sig", str(fx["catalog_sig"]),
            "--manifest", str(fx["manifest"]),
            "--manifest-sig", str(fx["manifest_sig"]),
            "--cache-public-key", str(self.cache_pub),
            "--metadata-pubkey", str(self.meta_pub),
            "--repo", REPO, "--out", str(out),
            "--assets-dir", str(fx["assets_dir"]),
            "--report", str(report), *extra_args,
        ]
        if sign:
            args += ["--sign-key", str(self.meta_key)]
        return subprocess.run(args, capture_output=True, text=True)

    def test_recupera_inventario_firmado_y_verificado(self):
        fx = self.make_fixture([
            {"name": "alpha", "refs": ["beta"]},
            {"name": "beta", "refs": []},
            {"name": "gamma", "refs": []},
        ])
        r = self.run_recover(fx, sign=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = self.base / "out" / "inventory-aarch64.json"
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_name(out.name + ".sig").is_file())
        # Verificación independiente con cache-inventory.py.
        v = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "cache-inventory.py"),
             "verify", "--inventory", str(out),
             "--sig", str(out) + ".sig",
             "--pubkey", str(self.meta_pub), "--arch", "aarch64"],
            capture_output=True, text=True)
        self.assertEqual(v.returncode, 0, v.stderr)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["count"], 3)
        self.assertEqual(len(doc["paths"]), 3)
        report = json.loads((self.base / "out" / "report.json").read_text())
        self.assertEqual(report["narinfo_signatures_verified"], 3)
        self.assertEqual(report["assets"]["nar_assets_verified"], 3)
        self.assertEqual(report["manifest"]["status"], "matches_full_index")
        self.assertEqual(report["catalog"]["catalog_rows_verified"], 3)
        self.assertTrue(report["inventory_signed"])
        self.assertTrue(report["signature_verified"])

    def test_manifiesto_subconjunto_por_shard_nuevo(self):
        fx = self.make_fixture([
            {"name": "alpha", "refs": ["beta"], "tag": "nar-aarch64-1"},
            {"name": "beta", "refs": [], "tag": "nar-aarch64-1"},
            {"name": "gamma", "refs": [], "tag": "nar-aarch64-66"},
        ], subset_tags={"nar-aarch64-66"})
        r = self.run_recover(fx)
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads((self.base / "out" / "report.json").read_text())
        manifest = report["manifest"]
        self.assertEqual(manifest["status"],
                         "matches_subset_excluding_single_shard")
        self.assertEqual(manifest["excluded_tags"], ["nar-aarch64-66"])
        self.assertEqual(manifest["excluded_narinfos"], 1)
        self.assertEqual(report["inventory_count"], 3)
        self.assertFalse(report["inventory_signed"])

    def test_falla_si_firma_de_narinfo_es_invalida(self):
        fx = self.make_fixture([{"name": "alpha", "refs": []}],
                               tamper_sig=True)
        r = self.run_recover(fx)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("firma Ed25519 inválida", r.stderr)

    def test_falla_si_digest_de_asset_no_coincide(self):
        fx = self.make_fixture([{"name": "alpha", "refs": []}],
                               tamper_digest=True)
        r = self.run_recover(fx)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("digest de asset no coincide", r.stderr)

    def test_falla_si_falta_referencia(self):
        fx = self.make_fixture([{"name": "alpha", "refs": []}])
        narinfo = next(fx["index_dir"].glob("*.narinfo"))
        name = "alpha"
        info = fx["names"][name]
        nar_hash = "sha256:" + encode_nix32(info["nar_sha"])
        ref_full = f"{STORE}/00000000000000000000000000000000-fantasma"
        msg = (f"1;{info['store_path']};{nar_hash};{info['nar_size']};"
               f"{ref_full}").encode()
        sig = base64.b64encode(self.cache_priv.sign(msg)).decode()
        lines = [
            f"StorePath: {info['store_path']}",
            f"URL: https://github.com/{REPO}/releases/download/"
            f"{info['tag']}/{info['asset']}",
            "Compression: zstd",
            f"FileHash: sha256:{encode_nix32(info['file_sha'])}",
            f"FileSize: {info['size']}",
            f"NarHash: {nar_hash}",
            f"NarSize: {info['nar_size']}",
            "References: 00000000000000000000000000000000-fantasma",
            f"Sig: termux-catalog:{sig}",
        ]
        narinfo.write_text("\n".join(lines) + "\n")
        r = self.run_recover(fx)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cierre de referencias incompleto", r.stderr)

    def test_workflows_refuerzan_zstd_y_multi_inventario(self):
        pilot = (ROOT / ".github" / "workflows" / "repo-pilot.yml").read_text()
        for needle in (
            "--compression zstd --compression-level 3",
            "--parallel-compression true",
            "compression-level: 0",
            "--extra-inventory \"$main_inv\"",
            "--extra-inventory-pubkey",
            "main_inventory=$main_inv",
            "falta inventario firmado de main",
            "Instalar zstd",
            "/usr/bin/time -v -o \"out/build-time-$arch.txt\"",
            "out/build-time-${{ inputs.arch }}.txt",
            "falta inventario firmado de main en catalog-cache ($arch); publicación abortada",
            "inventario de main sin firma o incompleto; publicación abortada",
        ):
            self.assertIn(needle, pilot)
        cache = (ROOT / ".github" / "workflows" / "cache.yml").read_text()
        self.assertIn("compression-level: 0", cache)
        recover = (ROOT / ".github" / "workflows" /
                   "recover-main-inventory.yml").read_text()
        for needle in (
            "scripts/recover-main-inventory.py",
            "cache-inventory.py verify",
            "publish-manifest-aarch64.json",
            "gh release upload catalog-cache",
            "out/inventory-aarch64.json out/inventory-aarch64.json.sig",
            "NAR/shard intactos",
        ):
            self.assertIn(needle, recover)


if __name__ == "__main__":
    unittest.main()
