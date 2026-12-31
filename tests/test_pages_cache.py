#!/usr/bin/env python3
"""Tests del validador fail-closed de caché de Pages (NAR locales o en Releases)."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate-pages-cache.py"

spec = importlib.util.spec_from_file_location("validate_pages_cache", SCRIPT)
vpc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vpc)

STORE = "/data/data/com.termux/files/usr/nix/store"


def narinfo_text(hash_part: str, name: str, url: str,
                 refs: list[str] | None = None) -> str:
    lines = [
        f"StorePath: {STORE}/{hash_part}-{name}",
        f"URL: {url}",
        "Compression: xz",
        f"FileHash: sha256:{'a' * 52}",
        "FileSize: 10",
        f"NarHash: sha256:{'b' * 52}",
        "NarSize: 20",
        "References: " + " ".join(refs or []),
        "Sig: termux-catalog:sig",
    ]
    return "\n".join(lines) + "\n"


class PagesCacheValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.dest = self.base / "dest"
        (self.dest / "nar").mkdir(parents=True)
        (self.dest / "nix-cache-info").write_text(
            f"StoreDir: {STORE}\nWantMassQuery: 1\nPriority: 40\n")
        self.h1 = "a" * 32
        self.h2 = "b" * 32
        self.catalog = self.base / "catalog-x86_64.tsv"
        self.catalog.write_text(
            f"alpha\t1.0\t{STORE}/{self.h1}-termux-alpha-1.0-x86_64\n")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64", "nar/a.nar.xz")
        self.write_nar(self.h1, "nar/a.nar.xz")
        self.assets = self.base / "assets.json"
        self.assets.write_text(json.dumps({"repo-pilots": []}))

    def write_narinfo(self, h, name, url, refs=None):
        (self.dest / f"{h}.narinfo").write_text(
            narinfo_text(h, name, url, refs))

    def write_nar(self, h, rel):
        path = self.dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"nar-" + h.encode())

    def run_validate(self, assets_file=None, fallback_dirs=None):
        return vpc.validate(self.dest, self.catalog, "Leonisaurov/termux-nix",
                            asset_cache=self.base / "assets-cache",
                            assets_file=assets_file or self.assets,
                            fallback_dirs=fallback_dirs)

    def test_cache_local_completa_valida(self):
        # Añade una dependencia transitiva local para probar el cierre.
        self.write_narinfo(self.h2, "termux-dep-1-x86_64", "nar/b.nar.xz")
        self.write_nar(self.h2, "nar/b.nar.xz")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "nar/a.nar.xz", refs=[f"{self.h2}-termux-dep-1-x86_64"])
        res = self.run_validate()
        self.assertEqual(res["rows"], 1)
        self.assertEqual(res["closure_paths"], 2)
        self.assertEqual(res["remote_urls"], 0)

    def test_falla_sin_nix_cache_info(self):
        (self.dest / "nix-cache-info").unlink()
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("nix-cache-info", str(ctx.exception))

    def test_falla_fila_sin_narinfo(self):
        self.catalog.write_text(
            self.catalog.read_text()
            + f"beta\t2.0\t{STORE}/{'c' * 32}-termux-beta-2.0-x86_64\n")
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("falta narinfo", str(ctx.exception))

    def test_falla_cierre_transitivo_incompleto(self):
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "nar/a.nar.xz", refs=[f"{self.h2}-termux-dep-1-x86_64"])
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("referencia sin narinfo", str(ctx.exception))
        self.assertIn(self.h2, str(ctx.exception))

    def test_dependencia_de_main_en_fallback_valida(self):
        # La fuente no tiene el narinfo de la dependencia de main; se
        # resuelve en la caché de main (--fallback-dir) con asset real.
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "nar/a.nar.xz",
                           refs=[f"{self.h2}-termux-dep-1-x86_64"])
        fallback = self.base / "main-cache"
        fallback.mkdir()
        url = ("https://github.com/Leonisaurov/termux-nix/releases/download/"
               f"nar-x86_64-62/b.nar.xz")
        (fallback / f"{self.h2}.narinfo").write_text(
            narinfo_text(self.h2, "termux-dep-1-x86_64", url))
        self.assets.write_text(json.dumps({"nar-x86_64-62": ["b.nar.xz"]}))
        res = self.run_validate(fallback_dirs=[fallback])
        self.assertEqual(res["closure_paths"], 2)
        self.assertEqual(res["fallback_paths"], 1)
        self.assertEqual(res["remote_urls"], 1)
        # Sin fallback el cierre está incompleto.
        with self.assertRaises(vpc.ValidationError):
            self.run_validate()
        # Si el asset del fallback no existe, tampoco valida.
        self.assets.write_text(json.dumps({"nar-x86_64-62": []}))
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate(fallback_dirs=[fallback])
        self.assertIn("NAR remoto ausente", str(ctx.exception))

    def test_dependencia_fallback_nar_local_ausente_falla(self):
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "nar/a.nar.xz",
                           refs=[f"{self.h2}-termux-dep-1-x86_64"])
        fallback = self.base / "main-cache"
        fallback.mkdir()
        (fallback / f"{self.h2}.narinfo").write_text(
            narinfo_text(self.h2, "termux-dep-1-x86_64", "nar/b.nar.xz"))
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate(fallback_dirs=[fallback])
        self.assertIn("NAR local ausente", str(ctx.exception))

    def test_falla_nar_local_ausente(self):
        (self.dest / "nar/a.nar.xz").unlink()
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("NAR local ausente", str(ctx.exception))

    def test_nar_remoto_en_shard_presente_valida(self):
        url = ("https://github.com/Leonisaurov/termux-nix/releases/download/"
               f"nar-pilot-x11-x86_64-0/a.nar.xz")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64", url)
        (self.dest / "nar/a.nar.xz").unlink()
        self.assets.write_text(json.dumps({"nar-pilot-x11-x86_64-0": ["a.nar.xz"]}))
        res = self.run_validate()
        self.assertEqual(res["remote_urls"], 1)
        self.assertEqual(res["tags"], ["nar-pilot-x11-x86_64-0"])

    def test_nar_remoto_ausente_falla(self):
        url = ("https://github.com/Leonisaurov/termux-nix/releases/download/"
               f"nar-pilot-x11-x86_64-0/no-existe.nar.xz")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64", url)
        (self.dest / "nar/a.nar.xz").unlink()
        self.assets.write_text(json.dumps(
            {"nar-pilot-x11-x86_64-0": ["otro.nar.xz"]}))
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("NAR remoto ausente", str(ctx.exception))

    def test_url_remota_no_soportada_falla(self):
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "https://example.com/foo/a.nar.xz")
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("URL remota no soportada", str(ctx.exception))

    def test_referencia_drv_sin_narinfo_falla(self):
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64",
                           "nar/a.nar.xz",
                           refs=[f"{'d' * 32}-termux-alpha-1.0-x86_64.drv"])
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("referencia sin narinfo", str(ctx.exception))

    def test_assets_file_sin_tag_falla_cerrado(self):
        url = ("https://github.com/Leonisaurov/termux-nix/releases/download/"
               f"nar-pilot-x11-x86_64-0/a.nar.xz")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64", url)
        self.assets.write_text(json.dumps({"otro-tag": ["a.nar.xz"]}))
        with self.assertRaises(vpc.ValidationError) as ctx:
            self.run_validate()
        self.assertIn("assets-file sin tag", str(ctx.exception))

    def test_release_assets_una_sola_llamada_por_tag(self):
        from unittest import mock
        assets = [{"name": f"{i:032d}.nar.zst"} for i in range(150)]
        out = json.dumps({"id": 42, "assets": assets})
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return vpc.subprocess.CompletedProcess(cmd, 0, out, "")

        with mock.patch.object(vpc.subprocess, "run", side_effect=fake_run):
            names = vpc.release_asset_names(
                "Leonisaurov/termux-nix", "nar-pilot-x11-x86_64-0",
                self.base / "assets-cache")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:3],
                         ["gh", "api",
                          "repos/Leonisaurov/termux-nix/releases/tags/nar-pilot-x11-x86_64-0"])
        self.assertEqual(len(names), 150)
        self.assertIn("00000000000000000000000000000000.nar.zst", names)


    def test_assets_file_json_invalido_o_ilegible_falla_controlado(self):
        url = ("https://github.com/Leonisaurov/termux-nix/releases/download/"
               "nar-pilot-x11-x86_64-0/a.nar.xz")
        self.write_narinfo(self.h1, "termux-alpha-1.0-x86_64", url)
        (self.dest / "nar/a.nar.xz").unlink()
        for label, body in (
                ("syntax", "{truncado"),
                ("top-level", "[]"),
                ("tag-list", '{"nar-pilot-x11-x86_64-0": "no-lista"}'),
                ("tag-items", '{"nar-pilot-x11-x86_64-0": [123]}')):
            with self.subTest(label=label):
                self.assets.write_text(body, encoding="utf-8")
                with self.assertRaises(vpc.ValidationError):
                    self.run_validate()
        if __import__("os").geteuid() != 0:
            self.assets.write_text(
                '{"nar-pilot-x11-x86_64-0": ["a.nar.xz"]}',
                encoding="utf-8")
            self.assets.chmod(0)
            try:
                with self.assertRaises(vpc.ValidationError) as ctx:
                    self.run_validate()
            finally:
                self.assets.chmod(0o644)
            self.assertIn("assets-file ilegible", str(ctx.exception))

    def test_directorio_de_cache_ilegible_falla_controlado(self):
        if __import__("os").geteuid() == 0:
            self.skipTest("chmod 0 no bloquea lecturas de root")
        sub = self.dest / "privado"
        sub.mkdir()
        (sub / "x").write_text("x")
        sub.chmod(0)
        try:
            with self.assertRaises(vpc.ValidationError) as ctx:
                self.run_validate()
        finally:
            sub.chmod(0o755)
        self.assertIn("no se pudo recorrer", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
