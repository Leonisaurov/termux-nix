#!/usr/bin/env python3
"""Tests del generador de flake perezoso (scripts/gen-flake.py)."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen-flake.py"


def load_module():
    spec = importlib.util.spec_from_file_location("gen_flake", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HELLO = {
    "pname": "hello", "version": "2.12.3-1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/h/hello/hello_2.12.3-1_x86_64.deb",
    "sha256": "9d791f5ccbf94328c2080a899f15ea91e3f8554314ca4a23de18267b0bebf6ae",
    "depends": ["libiconv"], "description": "GNU Hello", "homepage": "https://www.gnu.org/software/hello/",
}
LIBICONV = {
    "pname": "libiconv", "version": "1.19.1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/libi/libiconv/libiconv_1.19.1_x86_64.deb",
    "sha256": "3eb0c454676ad24d26c79601721b2eb3f9485c611ad0179fb86b17229344f46d",
    "depends": [], "description": "Charset conversion", "homepage": "",
}
HELLO_OUT = ("/data/data/com.termux/files/usr/nix/store/"
             "k6n3wgpcqzwbwsk6sqxhbb6na2jybxcb-termux-hello-2.12.3-1-x86_64")
HELLO_DRV = ("/data/data/com.termux/files/usr/nix/store/"
             "981qm0c9sfl2mzf61qrn6bjfizs3filk-termux-hello-2.12.3-1-x86_64.drv")
LIBICONV_OUT = ("/data/data/com.termux/files/usr/nix/store/"
                "s3llfcmgn9a9661ajv6gl48iva4xshhm-termux-libiconv-1.19.1-x86_64")


class GenFlakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_reconstruye_hello_y_su_drv_publicado(self):
        # Valores reales publicados: narinfo Deriver de hello y catalog.tsv.
        drvs = self.mod.reconstruct({"hello": HELLO, "libiconv": LIBICONV},
                                    "x86_64-android")
        self.assertEqual(drvs["hello"]["out_path"], HELLO_OUT)
        self.assertEqual(drvs["hello"]["published_drv_path"], HELLO_DRV)
        self.assertEqual(drvs["libiconv"]["out_path"], LIBICONV_OUT)
        # El .drv materializado por toFile apunta al .drv del dep también
        # materializado, y su path sale del hash de texto del contenido.
        self.assertEqual(drvs["hello"]["deps"], ["libiconv"])
        self.assertIn(drvs["libiconv"]["drv_path"], drvs["hello"]["drv_content"])
        for name, info in drvs.items():
            expected = self.mod.make_store_path(
                "text", "sha256:" + self.mod.sha256_hex(
                    info["drv_content"].encode()), info["name"] + ".drv")
            self.assertEqual(info["drv_path"], expected)
        self.assertIn("Derive(", drvs["hello"]["drv_content"])
        self.assertIn("termux-libiconv-1.19.1-x86_64", drvs["hello"]["drv_content"])
        self.assertIn('("PATH","/data/data/com.termux/files/usr/bin")',
                      drvs["hello"]["drv_content"])
        self.assertIn(f'("out","{HELLO_OUT}")', drvs["hello"]["drv_content"])

    def test_reconstruye_arch_all_y_epoch(self):
        pkg = {
            "pname": "2048-c", "version": "1:1.0.5-2", "arch": "all",
            "system": "x86_64-android",
            "url": "https://example.invalid/2048-c.deb",
            "sha256": "0" * 64, "depends": [], "description": "", "homepage": "",
        }
        drvs = self.mod.reconstruct({"2048-c": pkg}, "x86_64-android")
        name = drvs["2048-c"]["name"]
        self.assertEqual(name, "termux-2048-c-1_1.0.5-2-all")
        self.assertTrue(drvs["2048-c"]["out_path"].endswith("-" + name))
        self.assertTrue(drvs["2048-c"]["drv_path"].endswith("-" + name + ".drv"))

    def test_ciclo_es_error(self):
        a = dict(HELLO, pname="a", depends=["b"])
        b = dict(LIBICONV, pname="b", depends=["a"])
        with self.assertRaises(SystemExit):
            self.mod.reconstruct({"a": a, "b": b}, "x86_64-android")

    def test_genera_flake_y_filtra_contra_catalogo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({
                "hello": HELLO,
                "libiconv": LIBICONV,
                "hello-broken": dict(HELLO, pname="hello-broken", depends=[]),
            }))
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                f"libiconv\t1.19.1\t{LIBICONV_OUT}\n"
                "hello-broken\t1.0\t/data/data/com.termux/files/usr/nix/store/"
                + "z" * 32 + "-termux-hello-broken-1.0-x86_64\n")
            out = tmp / "flake"
            report = self.mod.generate(pj, "x86_64", cat, out, "2026-01-01T00:00:00Z")
            self.assertEqual(report["packages"], 2)
            self.assertEqual(report["skipped"], 1)
            self.assertIn("hello-broken", report["skipped_detail"])
            flake = (out / "flake.nix").read_text()
            self.assertNotIn("fetchurl", flake)
            self.assertIn("builtins.toFile", flake)
            self.assertIn("packages.${system}", flake)
            self.assertIn('outputName = "out"', flake)
            self.assertIn('pname = p.pname', flake)
            self.assertIn("builtins.deepSeq", flake)
            self.assertIn("builtins.listToAttrs", flake)
            self.assertIn("builtins.hasAttr", flake)
            self.assertNotIn("intersectAttrs", flake)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(data["system"], "x86_64-android")
            self.assertEqual(set(data["packages"]), {"hello", "libiconv"})
            index = (out / "packages.tsv").read_text().splitlines()
            self.assertEqual(sorted(index),
                             sorted([f"hello\thello\t{HELLO_OUT}",
                                     f"libiconv\tlibiconv\t{LIBICONV_OUT}"]))
            self.assertTrue((out / "termuxpkgs" / "default.nix").is_file())
            self.assertTrue((out / "templates" / "default" / "flake.nix").is_file())
            self.assertIn("termuxpkgs", flake)
            self.assertIn("apps.${system}", flake)
            self.assertIn("devShells.${system}", flake)
            self.assertIn("templates.default", flake)
            pkg = data["packages"]["hello"]
            self.assertEqual(pkg["outPath"], HELLO_OUT)
            self.assertEqual(pkg["publishedDrvPath"], HELLO_DRV)
            self.assertEqual(pkg["deps"], ["libiconv"])
            self.assertIn("deepSeq", flake)
            self.assertEqual(pkg["meta"]["description"], "GNU Hello")
            self.assertEqual(pkg["meta"]["mainProgram"], "hello")

    def test_dep_no_expuesta_excluye_al_dependiente(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            # Solo hello está en catalog.tsv; libiconv tiene otro path.
            cat = tmp / "catalog.tsv"
            cat.write_text(f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                           "libiconv\t1.19.1\t/data/data/com.termux/files/usr/nix/store/"
                           + "z" * 32 + "-termux-libiconv-1.19.1-x86_64\n")
            report = self.mod.generate(pj, "x86_64", cat, tmp / "flake", None)
            self.assertEqual(report["packages"], 0)
            self.assertIn("hello", report["skipped_detail"])
            self.assertIn("libiconv", report["skipped_detail"]["hello"])

    def test_nombre_con_punto_se_sanea(self):
        self.assertEqual(self.mod.attr_name_for("aspnetcore-runtime-10.0"),
                         "aspnetcore-runtime-10_0")

    def test_sin_catalogo_expone_todo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            out = tmp / "flake"
            report = self.mod.generate(pj, "x86_64", None, out, None)
            self.assertEqual(report["packages"], 2)
            self.assertEqual(report["skipped"], 0)


if __name__ == "__main__":
    unittest.main()
