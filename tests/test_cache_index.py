#!/usr/bin/env python3
"""Tests del índice HTTP plano de la binary cache (cache-index.py)."""
import hashlib
import importlib.util
import json
import lzma
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cache-index.py"

spec = importlib.util.spec_from_file_location("cache_index", SCRIPT)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def make_nar(content: bytes) -> bytes:
    """NAR mínimo válido en forma (lo que importa es el hash del stream)."""
    header = b"nix-archive-1"
    return header + b"(" + b"type" + b"regular" + content + b")"


def write_cache(cache: Path, entries: list[tuple[str, bytes, str]]) -> list[dict]:
    """entries: (store name, contenido, referencia o ''). Devuelve narinfos."""
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "nar").mkdir(exist_ok=True)
    infos = []
    for name, content, ref in entries:
        nar = make_nar(content)
        comp = lzma.compress(nar)
        fh = hashlib.sha256(comp).hexdigest()
        nh = hashlib.sha256(nar).hexdigest()
        rel = f"nar/{fh}.nar.xz"
        (cache / rel).write_bytes(comp)
        refs = ref if ref else ""
        info = "\n".join([
            f"StorePath: /data/data/com.termux/files/usr/nix/store/{name}",
            f"URL: {rel}",
            "Compression: xz",
            f"FileHash: sha256:{ci.encode_nix32(bytes.fromhex(fh))}",
            f"FileSize: {len(comp)}",
            f"NarHash: sha256:{ci.encode_nix32(bytes.fromhex(nh))}",
            f"NarSize: {len(nar)}",
            f"References: {refs}",
            "Sig: termux-catalog-1:AAAA",
        ]) + "\n"
        (cache / f"{name.split('-')[0]}.narinfo").write_text(info)
        infos.append({"hash": name.split("-")[0], "name": name, "rel": rel,
                      "filehash": fh})
    return infos


class CacheIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cache = self.dir / "cache"
        self.index = self.dir / "index"
        self.nars = self.dir / "nars"
        self.shards = self.dir / "shards.tsv"
        self.manifest = self.dir / "manifest.json"

    def run_index(self, *extra, checkpoint=None):
        cmd = ["python3", str(SCRIPT), "--cache-dir", str(self.cache),
               "--index-dir", str(self.index), "--nar-dir", str(self.nars),
               "--arch", "x86_64",
               "--nar-base-template",
               "https://example.invalid/nar-{arch}-{run}-{shard}",
               "--run", "7", "--shards-out", str(self.shards),
               "--manifest", str(self.manifest), *extra]
        if checkpoint:
            cmd += ["--checkpoint", str(checkpoint)]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_reescribe_url_y_deduplica(self):
        write_cache(self.cache, [("aaaa-termux-alpha-1.0-x86_64", b"alpha", ""),
                                 ("bbbb-termux-beta-2.0-x86_64", b"beta",
                                  "aaaa-termux-alpha-1.0-x86_64")])
        proc = self.run_index()
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        info = (self.index / "aaaa.narinfo").read_text()
        self.assertIn("URL: https://example.invalid/nar-x86_64-7-1/", info)
        # Dos NAR distintos: dos assets.
        self.assertEqual(len(self.shards.read_text().splitlines()), 2)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["narinfos_new"], 2)
        self.assertEqual(manifest["references_missing"], [])
        # Segunda pasada con el mismo contenido: nada nuevo.
        proc = self.run_index()
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["narinfos_new"], 0)
        self.assertEqual(manifest["nars_new"], 0)

    def test_nar_compartido_no_se_sube_dos_veces(self):
        write_cache(self.cache, [("aaaa-termux-a-1-x86_64", b"same", ""),
                                 ("bbbb-termux-b-1-x86_64", b"same", "")])
        proc = self.run_index()
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        shards = [l.split("\t") for l in self.shards.read_text().splitlines()]
        self.assertEqual(len(shards), 1)
        urls = {(self.index / f"{h}.narinfo").read_text().split("URL: ")[1].split("\n")[0]
                for h in ("aaaa", "bbbb")}
        self.assertEqual(len(urls), 1)

    def test_nar_corrupto_falla(self):
        infos = write_cache(self.cache, [("aaaa-termux-a-1-x86_64", b"data", "")])
        nar = self.cache / infos[0]["rel"]
        data = bytearray(nar.read_bytes())
        data[-1] ^= 0xFF
        nar.write_bytes(bytes(data))
        proc = self.run_index()
        self.assertNotEqual(proc.returncode, 0)
        manifest = json.loads(self.manifest.read_text())
        self.assertTrue(manifest["bad"])

    def test_nar_ausente_falla(self):
        infos = write_cache(self.cache, [("aaaa-termux-a-1-x86_64", b"data", "")])
        (self.cache / infos[0]["rel"]).unlink()
        proc = self.run_index()
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue(json.loads(self.manifest.read_text())["missing_nar"])

    def test_checkpoint_sin_narinfo_falla(self):
        write_cache(self.cache, [("aaaa-termux-a-1-x86_64", b"data", "")])
        checkpoint = self.dir / "done.tsv"
        checkpoint.write_text(
            "a\t/data/data/com.termux/files/usr/nix/store/aaaa-termux-a-1-x86_64\tx86_64\n"
            "b\t/data/data/com.termux/files/usr/nix/store/cccc-termux-b-1-x86_64\tx86_64\n")
        # Índice parcial: se avisa pero no se falla.
        proc = self.run_index(checkpoint=checkpoint)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(len(json.loads(self.manifest.read_text())["missing_checkpoint"]), 1)
        # Índice completo: es un error.
        proc = self.run_index("--require-complete", checkpoint=checkpoint)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(len(json.loads(self.manifest.read_text())["missing_checkpoint"]), 1)

    def test_catalogo_desde_checkpoint(self):
        write_cache(self.cache, [("aaaa-termux-a-1-x86_64", b"data", "")])
        checkpoint = self.dir / "done.tsv"
        checkpoint.write_text(
            "a\t/data/data/com.termux/files/usr/nix/store/aaaa-termux-a-1-x86_64\tx86_64\t1.0\tsha\trev\t\n"
            "c\t/data/data/com.termux/files/usr/nix/store/cccc-termux-c-2.5-1-all\tx86_64\n")
        catalog = self.dir / "catalog.tsv"
        proc = self.run_index("--catalog-out", str(catalog), checkpoint=checkpoint)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(
            catalog.read_text(),
            "a\t1.0\t/data/data/com.termux/files/usr/nix/store/aaaa-termux-a-1-x86_64\n"
            "c\t2.5-1\t/data/data/com.termux/files/usr/nix/store/cccc-termux-c-2.5-1-all\n")

    def test_shards_respetan_el_maximo(self):
        entries = [(f"{i:04x}-termux-p{i}-1-x86_64", bytes([i]), "") for i in range(5)]
        write_cache(self.cache, entries)
        proc = self.run_index("--max-assets-per-shard", "2")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        shards = [int(l.split("\t")[0]) for l in self.shards.read_text().splitlines()]
        self.assertEqual(sorted(set(shards)), [1, 2, 3])

    def test_referencia_en_inventario_upstream_no_falta(self):
        # La fuente depende de un path de main ya publicado: no está en la
        # caché de la fuente, pero el inventario upstream la satisface.
        dep_hash = "cccc" + "0" * 28
        dep_name = "termux-maindep-1-x86_64"
        write_cache(self.cache, [("aaaa-termux-alpha-1.0-x86_64", b"a",
                                  f"{dep_hash}-{dep_name}")])
        upstream = self.dir / "inventory-main.json"
        upstream.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "count": 1,
            "paths": {dep_hash: {
                "storePath":
                    f"/data/data/com.termux/files/usr/nix/store/{dep_hash}-{dep_name}"}},
        }))
        proc = self.run_index("--require-complete")
        self.assertNotEqual(proc.returncode, 0)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(len(manifest["references_missing"]), 1)
        self.assertEqual(manifest["upstream_paths"], 0)
        proc = self.run_index("--require-complete",
                              "--upstream-inventory", str(upstream))
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["references_missing"], [])
        self.assertEqual(manifest["upstream_paths"], 1)

    def test_referencias_satisfechas_por_varios_inventarios_upstream(self):
        dep1 = "cccc" + "0" * 28
        dep2 = "dddd" + "0" * 28
        write_cache(self.cache, [("aaaa-termux-alpha-1.0-x86_64", b"a",
                                  f"{dep1}-termux-maindep-1-x86_64 "
                                  f"{dep2}-termux-crossdep-1-x86_64")])
        up1 = self.dir / "inventory-main.json"
        up2 = self.dir / "inventory-cross.json"
        up1.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "count": 1,
            "paths": {dep1: {"storePath":
                f"/data/data/com.termux/files/usr/nix/store/{dep1}-termux-maindep-1-x86_64"}}}))
        up2.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "count": 1,
            "paths": {dep2: {"storePath":
                f"/data/data/com.termux/files/usr/nix/store/{dep2}-termux-crossdep-1-x86_64"}}}))
        proc = self.run_index("--require-complete",
                              "--upstream-inventory", str(up1),
                              "--upstream-inventory", str(up2))
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["references_missing"], [])
        self.assertEqual(manifest["upstream_paths"], 2)

    def test_nix32_ida_y_vuelta(self):
        for data in (b"", b"\x00\x01\x02\xff", hashlib.sha256(b"x").digest()):
            self.assertEqual(ci.decode_nix32(ci.encode_nix32(data)), data)
        # Vector real de un narinfo publicado (Nix imprime el bit más
        # significativo primero): un error de orden invierte el hash.
        real = bytes.fromhex("d97855fc6abdff5ca2b5cbc496f6d549e65936fb94c3cd0499db82c05462714b")
        self.assertEqual(ci.encode_nix32(real),
                         "0jvic9ac10nvk42cvhwlzcv5krj9spv9di6bnni5rzxxdby5ay6r")


if __name__ == "__main__":
    unittest.main()
