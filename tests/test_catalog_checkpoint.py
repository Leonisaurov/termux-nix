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

    def test_receta_distinta_invalida_todo(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1",
             store("alpha", "1.0"), "1", "bionic"))
        self.state.write_text(json.dumps({
            "format": 3, "store_dir": "/data/data/com.termux/files/usr/nix/store",
            "converter_rev": "rev1", "recipe_version": "2", "abi": "bionic"}))
        self.assertEqual(self.select(), ["alpha", "beta", "gamma"])
        reasons = self.dir / "reasons.tsv"
        self.select("--recipe-version", "2", "--reasons-out", str(reasons))
        self.assertIn("alpha\treceta", reasons.read_text().splitlines())

    def test_abi_distinta_invalida_todo(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        self.state.write_text(json.dumps({
            "format": 3, "store_dir": "/data/data/com.termux/files/usr/nix/store",
            "converter_rev": "rev1", "recipe_version": "1", "abi": "bionic"}))
        self.assertEqual(self.select("--abi", "glibc"), ["alpha", "beta", "gamma"])

    def test_entrada_con_receta_o_abi_vieja_reconstruye(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"),
            ("beta", store("beta", "2.0"), "x86_64", "2.0", "bb", "rev1",
             store("alpha", "1.0"), "1", "bionic"))
        # Mismo estado global (sin recipe/abi) pero entrada alpha con abi vieja.
        rows = self.done.read_text().splitlines()
        rows[0] = rows[0].rsplit("\t", 1)[0] + "\tglibc"
        self.done.write_text("\n".join(rows) + "\n")
        reasons = self.dir / "reasons.tsv"
        self.assertEqual(self.select("--abi", "bionic",
                                     "--reasons-out", str(reasons)),
                         ["alpha", "beta", "gamma"])
        self.assertIn("alpha\tabi", reasons.read_text().splitlines())

    def test_only_names_file_limita_candidatos_y_propaga_deps(self):
        only = self.dir / "only.txt"
        only.write_text("beta\ngamma\n")
        summary = self.dir / "summary.json"
        # alpha también está pendiente, pero solo se seleccionan beta/gamma.
        self.assertEqual(self.select("--only-names-file", str(only),
                                     "--summary-out", str(summary)),
                         ["beta", "gamma"])
        doc = json.loads(summary.read_text())
        self.assertEqual(doc["catalog"], 2)
        self.assertEqual(doc["pending"], 2)
        self.assertEqual(doc["done"], 0)
        self.assertEqual(self.pending.read_text().split(), ["beta", "gamma"])

    def test_only_names_file_con_dep_no_permitida_no_selecciona(self):
        # alpha pendiente (main dep) permite seguir marcando beta por dep;
        # si alpha cambia, beta se reconstruye aunque alpha no sea candidato.
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "0.9", "aa", "rev1", ""))
        only = self.dir / "only.txt"
        only.write_text("beta\n")
        self.assertEqual(self.select("--only-names-file", str(only)), ["beta"])

    def test_summary_out_json(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        summary = self.dir / "summary.json"
        self.select("--abi", "bionic", "--max-packages", "1",
                    "--summary-out", str(summary))
        doc = json.loads(summary.read_text())
        self.assertEqual(doc["catalog"], 3)
        self.assertEqual(doc["done"], 1)
        self.assertEqual(doc["pending"], 2)
        self.assertEqual(doc["batch"], 1)
        self.assertEqual(doc["batch_names"], ["beta"])
        self.assertEqual(doc["global_stale"], "")
        self.assertEqual(doc["reason_counts"], {"nuevo": 2})
        self.assertEqual(doc["max_packages"], 1)

    def test_presupuesto_por_tiempo_recorta_lote(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        summary = self.dir / "summary.json"
        self.assertEqual(
            self.select("--abi", "bionic", "--max-packages", "10",
                        "--max-seconds", "15", "--estimate-seconds", "10",
                        "--summary-out", str(summary)),
            ["beta"])
        doc = json.loads(summary.read_text())
        self.assertTrue(doc["budget_limited"])
        self.assertEqual(doc["estimated_seconds"], 10.0)

    def test_presupuesto_por_bytes_respeta_minimo_uno(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        summary = self.dir / "summary.json"
        self.assertEqual(
            self.select("--abi", "bionic", "--max-packages", "10",
                        "--max-bytes", "1", "--estimate-bytes", "100",
                        "--summary-out", str(summary)),
            ["beta"])
        doc = json.loads(summary.read_text())
        self.assertTrue(doc["budget_limited"])
        self.assertEqual(doc["estimated_bytes"], 100)

    def test_presupuesto_lee_estimacion_del_estado(self):
        self.write_v2(
            ("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        self.state.write_text(json.dumps({
            "format": 3, "store_dir": "/data/data/com.termux/files/usr/nix/store",
            "converter_rev": "rev1", "recipe_version": "1", "abi": "bionic",
            "est_seconds_per_package": 60}))
        self.assertEqual(
            self.select("--abi", "bionic", "--max-packages", "10",
                        "--max-seconds", "50"),
            ["beta"])

    def test_record_escribe_receta_y_abi(self):
        self.write_v2(("alpha", store("alpha", "1.0"), "x86_64", "1.0", "aa", "rev1", "", "1", "bionic"))
        realised = self.dir / "realised.tsv"
        realised.write_text(f"beta\t{store('beta', '2.0')}\n")
        cmd = ["python3", str(SCRIPT), "record", "--packages-json", str(self.spec),
               "--done-file", str(self.done), "--arch", "x86_64",
               "--converter-rev", "rev1", "--realised", str(realised),
               "--recipe-version", "1", "--abi", "bionic"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        rows = {l.split("\t")[0]: l.split("\t") for l in self.done.read_text().splitlines()}
        self.assertEqual(rows["beta"][7:9], ["1", "bionic"])
        self.assertEqual(rows["alpha"][7:9], ["1", "bionic"])

    def test_fallidos_respetan_backoff_y_permanentes(self):
        failed = self.dir / "failed.tsv"
        failed.write_text(
            "alpha\t2026-05-01T00:00:00Z\tx86_64\tpermanent:http-404\t1\t\tHTTP 404\n"
            "beta\t2026-05-01T00:00:00Z\tx86_64\ttransient:http-429\t1\t"
            "2026-06-01T01:00:00Z\tHTTP 429\n")
        summary = self.dir / "summary.json"
        # 404 sin confirmar y sin TTL (entrada hermética heredada) está
        # vencido: se reverifica automáticamente. beta sigue en backoff.
        self.assertEqual(
            self.select("--failed-file", str(failed), "--retry-failed",
                        "--now", "2026-06-01T00:00:00Z",
                        "--summary-out", str(summary)),
            ["alpha", "gamma"])
        doc = json.loads(summary.read_text())
        self.assertEqual(doc["failed_permanent"], 0)
        self.assertEqual(doc["failed_reverify"], 0)
        self.assertEqual(doc["failed_backoff"], 1)
        self.assertEqual(doc["retry_due"], 1)
        # Una falta confirmada no se reintenta salvo --retry-permanent.
        failed.write_text(
            "alpha\t2026-05-01T00:00:00Z\tx86_64\tpermanent:http-404-confirmed"
            "\t3\t\tHTTP 404\n"
            "beta\t2026-05-01T00:00:00Z\tx86_64\ttransient:http-429\t1\t"
            "2026-06-01T01:00:00Z\tHTTP 429\n")
        summary_conf = self.dir / "summary-conf.json"
        self.assertEqual(
            self.select("--failed-file", str(failed), "--retry-failed",
                        "--now", "2026-06-01T00:00:00Z",
                        "--summary-out", str(summary_conf)),
            ["gamma"])
        doc_conf = json.loads(summary_conf.read_text())
        self.assertEqual(doc_conf["failed_permanent"], 1)
        self.assertEqual(doc_conf["failed_reverify"], 0)
        self.assertEqual(doc_conf["failed_backoff"], 1)
        # Reintento explícito de permanentes confirmados.
        summary2 = self.dir / "summary2.json"
        self.assertEqual(
            self.select("--failed-file", str(failed), "--retry-failed",
                        "--retry-permanent", "--now", "2026-06-01T00:00:00Z",
                        "--summary-out", str(summary2)),
            ["alpha", "gamma"])
        doc2 = json.loads(summary2.read_text())
        self.assertTrue(doc2["retry_permanent"])
        self.assertEqual(doc2["failed_backoff"], 1)
        # Backoff vencido: beta se reintenta automáticamente.
        summary3 = self.dir / "summary3.json"
        self.assertEqual(
            self.select("--failed-file", str(failed), "--retry-failed",
                        "--now", "2026-06-01T02:00:00Z",
                        "--summary-out", str(summary3)),
            ["beta", "gamma"])
        doc3 = json.loads(summary3.read_text())
        self.assertEqual(doc3["failed_permanent"], 1)
        self.assertEqual(doc3["retry_due"], 1)
        # 404 aún en TTL futuro: no se reintenta todavía.
        failed.write_text(
            "alpha\t2026-06-01T00:00:00Z\tx86_64\tpermanent:http-404\t1\t"
            "2026-06-01T00:15:00Z\tHTTP 404\n")
        summary4 = self.dir / "summary4.json"
        self.assertEqual(
            self.select("--failed-file", str(failed), "--retry-failed",
                        "--now", "2026-06-01T00:05:00Z",
                        "--summary-out", str(summary4)),
            ["beta", "gamma"])
        doc4 = json.loads(summary4.read_text())
        self.assertEqual(doc4["failed_reverify"], 1)
        self.assertEqual(doc4["retry_due"], 0)

    def test_metadata_distinta_invalida_sin_cambiar_version_ni_sha(self):
        # Registra todas las dependencias con huella completa y luego cambia
        # solo un campo de metadata que afecta a la derivación (url).
        realised = self.dir / "realised.tsv"
        realised.write_text(
            f"alpha\t{store('alpha', '1.0')}\n"
            f"beta\t{store('beta', '2.0')}\n"
            f"gamma\t{store('gamma', '3.0')}\n")
        proc = subprocess.run(
            ["python3", str(SCRIPT), "record", "--packages-json", str(self.spec),
             "--done-file", str(self.done), "--arch", "x86_64",
             "--converter-rev", "rev1", "--realised", str(realised)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        rows = [l.split("\t") for l in self.done.read_text().splitlines()]
        self.assertTrue(all(len(r) == 10 for r in rows), rows)
        self.assertEqual(self.select(), [])
        changed = json.loads(self.spec.read_text())
        changed["alpha"]["url"] = "https://example.invalid/alpha-nuevo.deb"
        self.spec.write_text(json.dumps(changed))
        reasons = self.dir / "reasons.txt"
        self.assertEqual(self.select("--reasons-out", str(reasons)),
                         ["alpha", "beta", "gamma"])
        doc = dict(line.split("\t", 1)
                   for line in reasons.read_text().splitlines())
        self.assertEqual(doc.get("alpha"), "metadata")
        self.assertEqual(doc.get("beta"), "dep:alpha")
        self.assertEqual(doc.get("gamma"), "dep:beta")

    def test_catalog_metadata_rev_es_determinista_y_sensible(self):
        spec = importlib.util.spec_from_file_location("catalog_cp_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        base = mod.catalog_metadata_rev(SPEC)
        self.assertEqual(base, mod.catalog_metadata_rev(dict(SPEC)))
        self.assertEqual(
            mod.package_metadata_rev("alpha", SPEC["alpha"]),
            mod.package_metadata_rev("alpha", dict(SPEC["alpha"])))
        # Cambiar una dependencia o la receta de un paquete cambia el digest.
        changed = json.loads(json.dumps(SPEC))
        changed["alpha"]["recipe_version"] = 3
        self.assertNotEqual(base, mod.catalog_metadata_rev(changed))
        changed = json.loads(json.dumps(SPEC))
        changed["alpha"]["depends"] = ["gamma"]
        self.assertNotEqual(base, mod.catalog_metadata_rev(changed))
        # Recipe v4: toolchainId/toolchainDigest forman parte de la huella.
        v4 = json.loads(json.dumps(SPEC))
        v4["alpha"].update({
            "recipe_version": 4,
            "toolchainId": "termux-recipe-v4-x86_64-aaaaaaaaaaaaaaaa",
            "toolchainDigest": "sha256:" + "1" * 64,
        })
        rev4 = mod.catalog_metadata_rev(v4)
        v4b = json.loads(json.dumps(v4))
        v4b["alpha"]["toolchainDigest"] = "sha256:" + "2" * 64
        self.assertNotEqual(rev4, mod.catalog_metadata_rev(v4b))
        # Un paquete histórico sin esos campos conserva su huella previa.
        self.assertEqual(
            mod.package_metadata_rev("alpha", SPEC["alpha"]),
            mod.package_metadata_rev("alpha", {
                "version": "1.0", "sha256": "aa", "depends": []}))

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


    def test_state_o_packages_json_corruptos_fallan_controlado(self):
        cases = (
            ("state-syntax", lambda: self.state.write_text("{truncado"),
             ("select",)),
            ("state-list", lambda: self.state.write_text("[]"),
             ("select",)),
            ("state-duplicate", lambda: self.state.write_text(
                '{"store_dir": "/a", "store_dir": "/b"}'), ("select",)),
            ("packages-syntax", lambda: self.spec.write_text("{truncado"),
             ("select",)),
            ("packages-list", lambda: self.spec.write_text("[]"),
             ("select",)),
            ("packages-element", lambda: self.spec.write_text(
                '{"alpha": "no-dict"}'), ("select",)),
        )
        for label, corrupt, (_cmd,) in cases:
            with self.subTest(label=label):
                self.setUp()
                corrupt()
                cmd = ["python3", str(SCRIPT), "select",
                       "--packages-json", str(self.spec),
                       "--done-file", str(self.done), "--arch", "x86_64",
                       "--state-file", str(self.state),
                       "--converter-rev", "rev1",
                       "--store-dir", "/data/data/com.termux/files/usr/nix/store",
                       "--max-packages", "10",
                       "--pending-out", str(self.pending),
                       "--batch-out", str(self.batch)]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("catalog-checkpoint:", proc.stderr)
                self.assertFalse(self.pending.exists())
                self.assertFalse(self.batch.exists())


if __name__ == "__main__":
    unittest.main()
