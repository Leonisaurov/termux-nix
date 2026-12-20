#!/usr/bin/env python3
"""Tests del generador de flake nativo por fuente (M21).

Cubre: generación offline (--no-lock) reutilizando gen-flake.py con el
catalog.tsv por fuente como filtro exacto, tarball reproducible, y
rechazo fail-closed ante un catálogo incoherente (path distinto) o un
paquete del catálogo ausente del flake.
"""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen-source-flake.py"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location(
        "gen_flake_src_test", ROOT / "scripts" / "gen-flake.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pkg(name, version="1.0", depends=None, sha="0" * 64):
    return {
        "pname": name, "version": version, "arch": "x86_64",
        "system": "x86_64-android",
        "url": f"https://example.invalid/{name}.deb", "sha256": sha,
        "depends": depends or [], "description": "", "homepage": "",
    }


class GenSourceFlakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.spec = {
            "xeyes": pkg("xeyes", depends=["libxmu"]),
            "libxmu": pkg("libxmu"),
        }
        self.packages = self.dir / "packages.json"
        self.packages.write_text(json.dumps(self.spec))
        drvs = load_gen_flake().reconstruct(self.spec, "x86_64-android")
        self.good = {n: drvs[n]["out_path"] for n in self.spec}
        self.catalog = self.dir / "catalog.tsv"

    def write_catalog(self, rows):
        self.catalog.write_text(
            "".join(f"{n}\t{v}\t{o}\n" for n, v, o in rows))

    def run_gen(self, *extra):
        cmd = ["python3", str(SCRIPT),
               "--source", "termux-x11", "--arch", "x86_64",
               "--packages-json", str(self.packages),
               "--catalog-tsv", str(self.catalog),
               "--out-dir", str(self.dir / "flake"),
               "--no-lock", *extra]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_genera_tarball_reproducible(self):
        self.write_catalog([("xeyes", "1.0", self.good["xeyes"]),
                            ("libxmu", "1.0", self.good["libxmu"])])
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = json.loads(r.stdout)
        self.assertEqual(rep["packages"], 2)
        self.assertEqual(rep["names"], ["libxmu", "xeyes"])
        tar = self.dir / "termux-x11-flake.tar.gz"
        self.assertTrue(tar.is_file())
        self.assertTrue((self.dir / "flake" / "flake.nix").is_file())
        self.assertTrue((self.dir / "flake" / "packages.tsv").is_file())
        # Reproducible: mismo contenido => mismo sha256 del tarball.
        sha1 = rep["flake_tar_sha256"]
        r2 = self.run_gen()
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(json.loads(r2.stdout)["flake_tar_sha256"], sha1)

    def test_rechaza_path_incoherente(self):
        wrong = self.good["xeyes"].replace("termux-xeyes", "termux-otro")
        self.assertNotEqual(wrong, self.good["xeyes"])
        self.write_catalog([("xeyes", "1.0", wrong),
                            ("libxmu", "1.0", self.good["libxmu"])])
        r = self.run_gen()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_extdeps_usa_nombre_completo_del_drv(self):
        # Una dep de main fuera del catálogo por fuente viaja como extDeps con
        # clave = nombre completo del .drv (termux-<pname>-<ver>-<arch>), no
        # el attr pelado: mkPkg hace builtins.toFile (n + ".drv") y el store
        # path debe coincidir con el facade drvPath de reconstruct(). Con la
        # clave pelada Nix abortaba con "derivation has incorrect output
        # '…-termux-libandroid-posix-semaphore-…', should be
        # '…-libandroid-posix-semaphore'" (run 50580477150).
        spec = {
            "xeyes": pkg("xeyes", depends=["libxmu", "libmaindep"]),
            "libxmu": pkg("libxmu"),
            "libmaindep": pkg("libmaindep", depends=["libothermain"]),
            "libothermain": pkg("libothermain"),
        }
        self.packages.write_text(json.dumps(spec))
        drvs = load_gen_flake().reconstruct(spec, "x86_64-android")
        self.write_catalog([
            ("xeyes", "1.0", drvs["xeyes"]["out_path"]),
            ("libxmu", "1.0", drvs["libxmu"]["out_path"]),
        ])
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cat = json.loads((self.dir / "flake" / "catalog.json").read_text())
        ext = cat["extDeps"]
        for dep in ("libmaindep", "libothermain"):
            drv_name = drvs[dep]["name"]
            self.assertIn(drv_name, ext, f"extDeps sin {drv_name}: {sorted(ext)}")
            self.assertNotIn("libmaindep", ext)
            # El contenido embebido declara la salida real del paquete.
            self.assertIn(drvs[dep]["out_path"], ext[drv_name]["content"])
        # Cada extDep declara sus deps directas por drvName para que el flake
        # las force antes de su builtins.toFile (toFile exige que los store
        # paths referenciados ya existan; run 50587395656).
        self.assertEqual(ext[drvs["libmaindep"]["name"]]["deps"],
                         [drvs["libothermain"]["name"]])
        self.assertEqual(ext[drvs["libothermain"]["name"]]["deps"], [])
        # El paquete expone la lista (cierre) de extDeps que mkPkg fuerza.
        self.assertEqual(sorted(cat["packages"]["xeyes"]["extDeps"]),
                         sorted([drvs["libmaindep"]["name"],
                                 drvs["libothermain"]["name"]]))

    def test_rechaza_paquete_ausente_del_flake(self):
        # El catálogo pide un paquete que el manifiesto no expone.
        self.write_catalog([("xeyes", "1.0", self.good["xeyes"]),
                            ("libxmu", "1.0", self.good["libxmu"]),
                            ("fantasma", "9.9", self.good["libxmu"])])
        r = self.run_gen()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_rechaza_main_como_fuente(self):
        self.write_catalog([("xeyes", "1.0", self.good["xeyes"]),
                            ("libxmu", "1.0", self.good["libxmu"])])
        r = subprocess.run(
            ["python3", str(SCRIPT), "--source", "termux-main",
             "--arch", "x86_64", "--packages-json", str(self.packages),
             "--catalog-tsv", str(self.catalog),
             "--out-dir", str(self.dir / "flake2"), "--no-lock"],
            capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
