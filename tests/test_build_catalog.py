#!/usr/bin/env python3
"""Tests de la selección de lotes de build-catalog.sh (sin Nix).

El script solo se ejecuta con --dry-run: convierte un índice fixture y elige
el lote; no toca el store ni el prefijo Termux falso.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build-catalog.sh"

# Nombres ordenados: alpha, beta, delta, gamma.
FIXTURE = """\
Package: alpha
Architecture: x86_64
Version: 1.0
Depends: beta
Filename: pool/main/a/alpha/alpha_1.0_x86_64.deb
SHA256: aa

Package: beta
Architecture: x86_64
Version: 1.0
Filename: pool/main/b/beta/beta_1.0_x86_64.deb
SHA256: bb

Package: gamma
Architecture: all
Version: 2.0
Filename: pool/main/g/gamma/gamma_2.0_all.deb
SHA256: cc

Package: delta
Architecture: x86_64
Version: 1.0
Filename: pool/main/d/delta/delta_1.0_x86_64.deb
SHA256: dd
"""


class CatalogSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.index = self.dir / "Packages"
        self.index.write_text(FIXTURE)
        self.out = self.dir / "out"

    def run_script(self, *extra, env=None):
        cmd = ["bash", str(SCRIPT), "--dry-run", "--arch", "x86_64",
               "--index", str(self.index), "--out-dir", str(self.out), *extra]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        return proc

    def run_dry(self, *extra, env=None):
        proc = self.run_script(*extra, env=env)
        return [line.split("=", 1)[1] for line in proc.stdout.splitlines()
                if line.startswith("BATCH_PACKAGE=")]

    def write_done(self, *entries):
        done = self.dir / "done.tsv"
        done.write_text("".join("\t".join(e) + "\n" for e in entries))
        return done

    def test_dry_run_genera_catalogo_y_elige_lote_ordenado(self):
        self.assertEqual(self.run_dry("--max-packages", "2"), ["beta", "alpha"])
        self.assertTrue((self.out / "work" / "catalog" / "packages.json").is_file())

    def test_respeta_el_tamano_de_lote(self):
        self.assertEqual(
            self.run_dry("--max-packages", "3"), ["beta", "alpha", "delta"])

    def test_done_file_se_respeta(self):
        done = self.write_done(("alpha", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-alpha-1.0-x86_64", "x86_64"))
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--done-file", str(done)),
            ["beta", "delta"])

    def test_reset_done_ignora_el_checkpoint(self):
        done = self.write_done(("alpha", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-alpha-1.0-x86_64", "x86_64"))
        self.assertEqual(
            self.run_dry("--max-packages", "1", "--done-file", str(done),
                         "--reset-done"),
            ["beta"])

    def test_done_de_otra_arch_no_cuenta(self):
        done = self.write_done(("alpha", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-alpha-1.0-x86_64", "aarch64"))
        self.assertEqual(
            self.run_dry("--max-packages", "1", "--done-file", str(done)),
            ["beta"])

    def test_done_file_por_defecto(self):
        # Sin --done-file se usa $out_dir/catalog-done.tsv.
        self.out.mkdir()
        (self.out / "catalog-done.tsv").write_text(
            "beta\t/nix/store/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-termux-beta-1.0-x86_64\tx86_64\n")
        self.assertEqual(
            self.run_dry("--max-packages", "2"), ["alpha", "delta"])

    def test_resumen_de_conteos(self):
        done = self.write_done(("alpha", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-alpha-1.0-x86_64", "x86_64"))
        proc = self.run_script("--max-packages", "2", "--done-file", str(done))
        self.assertIn("catalogo=4 hechos=1 pendientes=3 lote=2", proc.stdout)

    def test_offset_salta_pendientes(self):
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--offset", "2"),
            ["delta", "gamma"])

    def test_fallidos_se_saltan_salvo_retry(self):
        failed = self.dir / "failed.tsv"
        failed.write_text("alpha\t2026-12-09T00:00:00Z\tx86_64\n")
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(failed)),
            ["beta", "delta"])
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(failed),
                         "--retry-failed"),
            ["beta", "alpha"])

    def test_fallidos_permanentes_y_backoff_en_dry_run(self):
        failed = self.dir / "failed.tsv"
        failed.write_text(
            "alpha\t2026-12-09T00:00:00Z\tx86_64\tpermanent:http-404\t1\t\tHTTP 404\n"
            "beta\t2026-12-09T00:00:00Z\tx86_64\ttransient:http-429\t1\t"
            "2099-01-01T00:00:00Z\tHTTP 429\n")
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(failed)),
            ["delta", "gamma"])
        # M22.1: un 404 sin confirmar es reverificable, así que --retry-failed
        # lo reintenta; una falta confirmada exige --retry-permanent.
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(failed),
                         "--retry-failed"),
            ["alpha", "delta"])
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(failed),
                         "--retry-failed", "--retry-permanent"),
            ["alpha", "delta"])
        confirmed = self.dir / "failed-confirmed.tsv"
        confirmed.write_text(
            "alpha\t2026-12-09T00:00:00Z\tx86_64\t"
            "permanent:http-404-confirmed\t3\t\tHTTP 404\n")
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(confirmed),
                         "--retry-failed"),
            ["beta", "delta"])
        self.assertEqual(
            self.run_dry("--max-packages", "2", "--failed-file", str(confirmed),
                         "--retry-failed", "--retry-permanent"),
            ["beta", "alpha"])
        script = SCRIPT.read_text()
        self.assertIn("scripts/failure-policy.py", script)
        self.assertIn("batch-errors.log", script)
        self.assertIn("--retry-permanent", script)

    def test_package_explicito_ignora_el_checkpoint(self):
        # Un canario se reconstruye aunque el checkpoint lo marque hecho.
        done = self.write_done(("alpha", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-alpha-1.0-x86_64", "x86_64"))
        self.assertEqual(
            self.run_dry("--package", "alpha", "--done-file", str(done)),
            ["alpha"])

    def test_package_acepta_comas_y_espacios(self):
        self.assertEqual(self.run_dry("--package", "gamma,alpha"),
                         ["gamma", "alpha"])
        self.assertEqual(self.run_dry("--package", "gamma alpha"),
                         ["gamma", "alpha"])

    def test_package_repetible(self):
        self.assertEqual(
            self.run_dry("--package", "delta", "--package", "beta"),
            ["delta", "beta"])

    def test_package_desconocido_falla_claro(self):
        proc = subprocess.run(
            ["bash", str(SCRIPT), "--dry-run", "--arch", "x86_64",
             "--index", str(self.index), "--out-dir", str(self.out),
             "--package", "nope"],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no presentes en el catálogo: nope", proc.stderr)

    def test_package_no_construye_el_resto(self):
        # Solo los pedidos: ni pendientes normales ni el lote por tamaño.
        self.assertEqual(
            self.run_dry("--package", "delta", "--max-packages", "3"),
            ["delta"])

    def test_seleccion_estable(self):
        self.assertEqual(self.run_dry("--max-packages", "3"),
                         self.run_dry("--max-packages", "3"))

    def test_manifest_dir_omite_conversion_y_usa_manifiesto(self):
        mdir = self.dir / "manifest"
        mdir.mkdir()
        (mdir / "packages.json").write_text(
            '{"solo": {"pname": "solo", "version": "1", "arch": "x86_64",'
            ' "system": "x86_64-android", "url": "https://e/solo.deb",'
            ' "sha256": "aa", "depends": [], "broken": false}}\n')
        (mdir / "default.nix").write_text("{ solo = 1; }\n")
        out = self.dir / "out-manifest"
        cmd = ["bash", str(SCRIPT), "--dry-run", "--arch", "x86_64",
               "--manifest-dir", str(mdir), "--out-dir", str(out)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("BATCH_PACKAGE=solo", proc.stdout)
        self.assertNotIn("BATCH_PACKAGE=alpha", proc.stdout)
        self.assertTrue((out / "work" / "catalog" / "packages.json").is_file())

    def test_presupuesto_max_seconds_recorta_lote_dry_run(self):
        # 4 pendientes topológicos: beta, alpha, delta, gamma; con estimación
        # explícita en el estado, el presupuesto recorta el lote.
        state = self.out / "state.json"
        self.out.mkdir(exist_ok=True)
        state.write_text('{"format": 3, "est_seconds_per_package": 10}\n')
        self.assertEqual(
            self.run_dry("--max-packages", "10", "--max-seconds", "25",
                         "--state-file", str(state)),
            ["beta", "alpha"])

    def test_presupuesto_max_bytes_respeta_minimo_uno_dry_run(self):
        state = self.out / "state.json"
        self.out.mkdir(exist_ok=True)
        state.write_text('{"format": 3, "est_bytes_per_package": 100}\n')
        self.assertEqual(
            self.run_dry("--max-packages", "10", "--max-bytes", "1",
                         "--state-file", str(state)),
            ["beta"])

    def test_state_conserva_source_formato3_en_manifest_dir(self):
        mdir = self.dir / "manifest"
        mdir.mkdir()
        (mdir / "packages.json").write_text(
            '{"solo": {"pname": "solo", "version": "1", "arch": "x86_64",'
            ' "system": "x86_64-android", "url": "https://e/solo.deb",'
            ' "sha256": "aa", "depends": [], "broken": false, "abi": "bionic"}}\n')
        (mdir / "default.nix").write_text("{ solo = 1; }\n")
        out = self.dir / "out-manifest"
        out.mkdir()
        state = out / "state.json"
        state.write_text(
            '{"format": 3, "source": "termux-x11", "arch": "x86_64",'
            ' "abi": "bionic", "recipe_version": "1", "store_dir": "/data/data/com.termux/files/usr/nix/store",'
            ' "converter_rev": "rev1", "index_sha256": "' + "a" * 64 + '",'
            ' "snapshot": "' + "b" * 64 + '"}\n')
        cmd = ["bash", str(SCRIPT), "--dry-run", "--arch", "x86_64",
               "--manifest-dir", str(mdir), "--out-dir", str(out),
               "--state-file", str(state)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["format"], 3)
        self.assertEqual(doc["source"], "termux-x11")
        self.assertEqual(doc["abi"], "bionic")
        self.assertEqual(doc["index_sha256"], "a" * 64)
        self.assertEqual(len(doc["manifest_sha256"]), 64)

    def test_firma_cierre_completo_sin_inventario_remoto(self):
        # Sin --remote-inventory nix copy exporta el cierre recursivo: deben
        # firmarse y verificarse todos los requisitos, no solo los outputs
        # (las deps construidas localmente no tienen firma publicada). Run
        # 50647996479 root/aarch64 falló con 12 narinfos sin firma.
        text = SCRIPT.read_text()
        self.assertIn('sign_paths=("${new_paths[@]}")', text)
        self.assertIn('mapfile -t sign_paths < "$work_dir/requisites.txt"',
                      text)
        self.assertIn(
            'nix store sign --key-file "$secret_key" "${sign_paths[@]}"',
            text)
        self.assertIn('"${sign_paths[@]}"', text)

    def test_extra_inventory_requiere_firma(self):
        inv = self.dir / "extra.json"
        inv.write_text('{"schema":1,"arch":"x86_64","storeDir":"/data/data/com.termux/files/usr/nix/store","index_sha256":"' + "a" * 64 + '","count":0,"paths":{}}')
        pub = ROOT / "keys" / "catalog-metadata.pub.pem"
        cmd = ["bash", str(SCRIPT), "--dry-run", "--arch", "x86_64",
               "--index", str(self.index), "--out-dir", str(self.out),
               "--extra-inventory", str(inv),
               "--extra-inventory-pubkey", str(pub)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("falta firma del inventario extra", proc.stderr)

    def test_multi_inventario_y_aislamiento_en_flujo(self):
        text = SCRIPT.read_text()
        for needle in (
            "--extra-inventory",
            "inventory_files+=(\"$remote_inventory\")",
            "inventory_files+=(\"$_einv\")",
            "inventory_args+=(--inventory \"$_inv\")",
            "isolate-prefetch-failures.py",
            "--partial --failed-out",
            "for _i in \"${!inventory_files[@]}\"",
            "seed_parts=()",
            "cleanup_parts=()",
            "ISOLATED_COUNT",
        ):
            self.assertIn(needle, text)

    def test_dry_run_no_invoca_nix(self):
        # Un nix falso que falla: si el dry-run lo llamara, el test caería.
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for tool in ("nix", "nix-build", "nix-instantiate", "nix-store",
                     "nix-env"):
            fake = bin_dir / tool
            fake.write_text("#!/bin/sh\nexit 99\n")
            fake.chmod(0o755)
        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
        self.assertEqual(self.run_dry("--max-packages", "1", env=env), ["beta"])


if __name__ == "__main__":
    unittest.main()
