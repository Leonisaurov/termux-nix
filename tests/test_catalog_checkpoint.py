#!/usr/bin/env python3
"""Tests de la huella del checkpoint de catálogo (catalog-checkpoint.py)."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "catalog-checkpoint.py"

SPEC = {
    "alpha": {"version": "1.0", "sha256": "aa", "depends": []},
    "beta": {"version": "2.0", "sha256": "bb", "depends": ["alpha"]},
    "gamma": {"version": "3.0", "sha256": "cc", "depends": ["beta"]},
}


def store(name, version, arch="x86_64", tag="aaaa"):
    return f"/data/data/com.termux/files/usr/nix/store/{tag * 8}-termux-{name}-{version}-{arch}"


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.spec = self.dir / "packages.json"
        self.spec.write_text(json.dumps(SPEC))
        self.done = self.dir / "done.tsv"
        self.state = self.dir / "state.json"
        self.state.write_text(json.dumps({
            "format": 2, "store_dir": "/data/data/com.termux/files/usr/nix/store",
            "converter_rev": "rev1"}))
        self.pending = self.dir / "pending.txt"
        self.batch = self.dir / "batch.txt"

    def write_v2(self, *rows):
        self.done.write_text("".join("\t".join(r) + "\n" for r in rows))

    def select(self, *extra, converter="rev1", store_dir="/data/data/com.termux/files/usr/nix/store"):
        cmd = ["python3", str(SCRIPT), "select",
               "--packages-json", str(self.spec), "--done-file", str(self.done),
               "--arch", "x86_64", "--state-file", str(self.state),
               "--converter-rev", converter, "--store-dir", store_dir,
               "--max-packages", "10",
               "--pending-out", str(self.pending), "--batch-out", str(self.batch),
               *extra]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        return self.batch.read_text().split()

    def test_todo_hecho_sin_cambios_no_hay_lote(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1",
             store("alpha", "1.0")),
            ("gamma", store("gamma", "3.0"), "x86_64", "3.0", "cc", "rev1",
             store("beta", "2.0")))
        self.assertEqual(self.select(), [])

    def test_version_nueva_reconstruye(self):
        self.write_v2(("alpha", store("alpha", "1.0"), "x86_64", "0.9", "aa", "rev1", ""))
        self.assertEqual(self.select(), ["alpha", "beta", "gamma"])

    def test_sha256_distinto_reconstruye(self):
        self.write_v2(("alpha", store("alpha", "1.0"), "x86_64", "1.0", "VIEJO", "rev1", ""))
        self.assertEqual(self.select(), ["alpha", "beta", "gamma"])

    def test_revision_del_conversor_invalida_todo(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1",
             store("alpha", "1.0")))
        self.assertEqual(self.select(converter="rev2"), ["alpha", "beta", "gamma"])

    def test_store_dir_distinto_invalida_todo(self):
        self.write_v2(("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""))
        self.assertEqual(self.select(store_dir="/otro/store"),
                         ["alpha", "beta", "gamma"])

    def test_dependencia_reconstruida_propaga(self):
        # beta registró alpha en una versión antigua: alpha cambió de path.
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1",
             store("alpha", "0.9")),
            ("gamma", store("gamma", "3.0"), "x86_64", "3.0", "cc", "rev1",
             store("beta", "2.0")))
        self.assertEqual(self.select(), ["beta", "gamma"])

    def test_legacy_se_acepta_por_version(self):
        self.done.write_text(f"alpha\t{store('alpha', '1.0')}\tx86_64\n")
        self.assertEqual(self.select(), ["beta", "gamma"])

    def test_legacy_con_otra_version_reconstruye(self):
        self.done.write_text(f"alpha\t{store('alpha', '0.9')}\tx86_64\n")
        self.assertEqual(self.select(), ["alpha", "beta", "gamma"])

    def test_strict_legacy_fuerza_reconstruccion(self):
        self.done.write_text(f"alpha\t{store('alpha', '1.0')}\tx86_64\n")
        self.assertEqual(self.select("--strict-legacy"), ["alpha", "beta", "gamma"])

    def test_record_escribe_huella_y_dependencias(self):
        self.write_v2(("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""))
        realised = self.dir / "realised.tsv"
        realised.write_text(f"beta\t{store('beta', '2.0')}\n")
        cmd = ["python3", str(SCRIPT), "record", "--packages-json", str(self.spec),
               "--done-file", str(self.done), "--arch", "x86_64",
               "--converter-rev", "rev1", "--realised", str(realised)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        rows = [l.split("\t") for l in self.done.read_text().splitlines()]
        by_name = {r[0]: r for r in rows}
        self.assertEqual(by_name["alpha"][3], "1.0")  # legacy intacta
        self.assertEqual(by_name["beta"][3:6], ["2.0", "bb", "rev1"])
        self.assertEqual(by_name["beta"][6], store("alpha", "1.0"))

    def test_dependencia_posterior_en_el_alfabeto_va_primero(self):
        # Regresión: 2ping (dependiente) < python (dependencia) en orden
        # alfabético. Sin orden topológico, el lote reconstruía siempre a
        # los dependientes contra la ruta vieja y nunca progresaba.
        self.spec.write_text(json.dumps({
            "aaa-live": {"version": "1", "sha256": "aa", "depends": ["zzz-lib"]},
            "zzz-lib": {"version": "2", "sha256": "zz", "depends": []},
        }))
        self.assertEqual(self.select(), ["zzz-lib", "aaa-live"])

    def _single_package_spec(self):
        spec = {
            "alpha": {
                "pname": "alpha", "version": "1.0", "arch": "x86_64",
                "system": "x86_64-android",
                "url": "https://example.invalid/alpha.deb",
                "sha256": "a" * 64, "depends": [],
                "description": "", "homepage": "",
            }
        }
        self.spec.write_text(json.dumps(spec))
        return spec

    def _expected_output(self, spec):
        mod_spec = importlib.util.spec_from_file_location(
            "gen_flake_for_checkpoint", ROOT / "scripts" / "gen-flake.py")
        mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(mod)
        return mod.reconstruct(spec, "x86_64-android")["alpha"]["out_path"]

    def test_verify_outputs_marca_legacy_con_salida_distinta(self):
        # Regresión B16: una entrada legacy con store path de la misma
        # versión pero hash antiguo pasaba como hecha. --verify-outputs la
        # incorpora a pendientes con motivo output-mismatch; sin la opción
        # la semántica por defecto no cambia.
        spec = self._single_package_spec()
        good = self._expected_output(spec)
        wrong = store("alpha", "1.0", tag="bbbb")
        self.assertNotEqual(good, wrong)
        self.done.write_text(f"alpha\t{wrong}\tx86_64\n")
        self.assertEqual(self.select(), [])
        reasons = self.dir / "reasons.tsv"
        self.assertEqual(self.select("--verify-outputs",
                                     "--reasons-out", str(reasons)), ["alpha"])
        self.assertIn("alpha\toutput-mismatch",
                      reasons.read_text().splitlines())

    def test_verify_outputs_acepta_legacy_con_salida_correcta(self):
        spec = self._single_package_spec()
        good = self._expected_output(spec)
        self.done.write_text(f"alpha\t{good}\tx86_64\n")
        self.assertEqual(self.select("--verify-outputs"), [])

    def test_catalog_tsv(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", ""),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1", ""))
        out = self.dir / "catalog.tsv"
        cmd = ["python3", str(SCRIPT), "catalog", "--done-file", str(self.done),
               "--packages-json", str(self.spec), "--output", str(out)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(out.read_text().splitlines(),
                         [f"alpha\t1.0\t{store('alpha', '1.0')}",
                          f"beta\t2.0\t{store('beta', '2.0')}"])


if __name__ == "__main__":
    unittest.main()
