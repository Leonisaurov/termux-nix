#!/usr/bin/env python3
"""Tests del cierre firmado del catálogo privado Recipe v4 (RV4-GAP-001).

Verifica que:
- el snapshot se construye después de firmar catálogo/flake/toolchain y
  contiene TODOS los componentes obligatorios con sus firmas;
- el id canónico coincide con el que consume `snapshot_check()` de
  `scripts/termux-nix`;
- la procedencia schema 2 y el seed autenticado quedan atados a la misma
  generación y pasan los consumidores de producción;
- los casos negativos (firma ajena, arquitectura incorrecta, toolchain
  incorrecto, componente alterado, metadata v4 ausente) se rechazan.
"""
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
FINALIZE = ROOT / "scripts" / "recipe-v4-private-catalog.py"
SEED = ROOT / "scripts" / "recipe-v4-toolchain-seed.py"
SIGN = ROOT / "scripts" / "sign-metadata.sh"
MANIFEST = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
PILOT_INDEX = ROOT / "pilot" / "recipe-v4" / "Packages-x86_64"


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(cmd, check=True):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise AssertionError(
            f"falló {cmd} (rc={proc.returncode}):\n"
            f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    return proc


class RecipeV4PrivateCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_mod("rv4_private_catalog_test", FINALIZE)
        cls.tmp = Path(tempfile.mkdtemp(prefix="rv4-private-catalog-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.key = cls.tmp / "key.pem"
        cls.pub = cls.tmp / "pub.pem"
        run(["openssl", "genpkey", "-algorithm", "ed25519",
             "-out", str(cls.key)])
        run(["openssl", "pkey", "-in", str(cls.key), "-pubout",
             "-out", str(cls.pub)])
        cls.template = cls.tmp / "template"
        cls.template.mkdir()
        conv = cls.tmp / "conv"
        run([sys.executable, str(ROOT / "scripts" / "termux-apt-to-nix.py"),
             "--index", str(PILOT_INDEX), "--arch", "x86_64",
             "--seed", "hello",
             "--recipe-version", "4",
             "--toolchain-manifest", str(MANIFEST),
             "--out-dir", str(conv)])
        flake = cls.template / "flake"
        run([sys.executable, str(ROOT / "scripts" / "gen-flake.py"),
             "--packages-json", str(conv / "packages.json"),
             "--arch", "x86_64", "--out-dir", str(flake),
             "--generated", "2026-01-01T00:00:00Z",
             "--converter-rev", "apt-semantics-3",
             "--recipe-version", "4",
             "--recipe-v4-toolchain", str(MANIFEST)])
        run([sys.executable, str(ROOT / "scripts" / "termux-catalog-parity.py"),
             "write-catalog", "--flake-dir", str(flake),
             "--out", str(cls.template / "catalog.tsv")])
        run(["tar", "--sort=name", "--mtime=@0", "--owner=0", "--group=0",
             "--numeric-owner", "-czf",
             str(cls.template / "termux-flake.tar.gz"),
             "-C", str(flake), "."])
        shutil.copyfile(MANIFEST,
                         cls.template / "recipe-v4-toolchain.json")
        (cls.template / "toolchain-export.nar").write_bytes(
            b"fake-nar-export-content")
        cls.seed_mod = load_mod("rv4_private_seed_test", SEED)
        desc = cls.seed_mod.build_descriptor(
            cls.template / "recipe-v4-toolchain.json",
            cls.template / "toolchain-export.nar")
        (cls.template / "recipe-v4-toolchain-seed.json").write_text(
            json.dumps(desc, indent=2, sort_keys=True) + "\n")
        cls.generated = "2026-01-01T00:00:00Z"
        cls.source_commit = "deadbeef" * 5
        (cls.template / "catalog-summary.json").write_text(
            json.dumps({"generated": cls.generated},
                       indent=2, sort_keys=True) + "\n")
        cls.base_signed = cls.tmp / "base-signed"
        shutil.copytree(cls.template, cls.base_signed)
        proc = run([
            sys.executable, str(FINALIZE), "finalize",
            "--arch", "x86_64", "--out-dir", str(cls.base_signed),
            "--key-file", str(cls.key), "--pubkey", str(cls.pub),
            "--generated", cls.generated,
            "--source-commit", cls.source_commit,
            "--source-ref", "refs/test",
        ])
        cls.finalize_output = json.loads(proc.stdout)

    def fresh(self):
        d = Path(tempfile.mkdtemp(prefix="rv4-private-case-", dir=self.tmp))
        out = d / "out"
        shutil.copytree(self.base_signed, out)
        return out

    def verify(self, out, arch="x86_64", pub=None, commit=None):
        cmd = [sys.executable, str(FINALIZE), "verify",
               "--arch", arch, "--out-dir", str(out),
               "--pubkey", str(pub or self.pub)]
        if commit:
            cmd += ["--source-commit", commit]
        return run(cmd, check=False)

    def test_finalize_usa_conjunto_completo_y_consumidores(self):
        out = self.fresh()
        snap = json.loads((out / "snapshot.json").read_text())
        self.assertEqual(
            sorted(snap["components"]),
            ["catalog.tsv", "catalog.tsv.sig",
             "termux-flake.tar.gz", "termux-flake.tar.gz.sig"])
        for name in snap["components"]:
            self.assertTrue((out / name).is_file(), name)
            if not name.endswith(".sig"):
                self.assertTrue((out / f"{name}.sig").is_file(), name)
        # El id canónico coincide con la función de producción.
        checked = self.mod.production_snapshot_check(
            out, "x86_64", ROOT)
        self.assertEqual(checked, snap["snapshot"])
        self.assertEqual(
            self.mod.canonical_snapshot_id(
                "x86_64", snap["components"]), snap["snapshot"])
        # Firma del snapshot generada después de escribir el fichero final.
        run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey",
             str(self.pub), "-rawin", "-in", str(out / "snapshot.json"),
             "-sigfile", str(out / "snapshot.json.sig")])
        # Candidate-info schema 2 con toolchain atado.
        info = json.loads((out / "candidate-info.json").read_text())
        self.assertEqual(info["schema"], 2)
        self.assertTrue(info["toolchain"]["required"])
        self.assertEqual(info["snapshot"], snap["snapshot"])
        self.assertEqual(info["flake"]["catalog_id"], snap["catalogId"])
        self.assertTrue(info["private_only"])
        self.assertFalse(info["published"])
        # Verificación independiente por CLI.
        proc = self.verify(out, commit=self.source_commit)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["components"],
                         sorted(snap["components"]))
        self.assertEqual(result["candidateInfoSchema"], 2)
        # El resumen registra la identidad firmada.
        summary = json.loads((out / "catalog-summary.json").read_text())
        self.assertEqual(summary["snapshotId"], snap["snapshot"])
        self.assertTrue(summary["snapshotSigned"])
        self.assertTrue(summary["candidateInfo"]["signed"])

    def test_rechaza_firma_incorrecta_de_componente(self):
        out = self.fresh()
        # Firma de catálogo sustituida por una firma válida de otro contenido.
        other = out / "other.txt"
        other.write_text("otro contenido\n")
        run(["bash", str(SIGN), str(self.key), str(other)])
        shutil.copyfile(out / "other.txt.sig", out / "catalog.tsv.sig")
        proc = self.verify(out)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("firma inválida para catalog.tsv", proc.stderr)
        # Firma ausente.
        (out / "catalog.tsv.sig").unlink()
        proc = self.verify(out)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("falta firma", proc.stderr)

    def test_rechaza_arquitectura_incorrecta(self):
        out = self.fresh()
        proc = self.verify(out, arch="aarch64")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("aarch64", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_rechaza_toolchain_incorrecto(self):
        out = self.fresh()
        other = ROOT / "toolchains" / "recipe-v4" / "aarch64.json"
        shutil.copyfile(other, out / "recipe-v4-toolchain.json")
        run(["bash", str(SIGN), str(self.key),
             str(out / "recipe-v4-toolchain.json")])
        proc = self.verify(out)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("toolchain", proc.stderr.lower())
        self.assertNotIn("Traceback", proc.stderr)

    def test_rechaza_componente_alterado(self):
        out = self.fresh()
        with (out / "catalog.tsv").open("ab") as fh:
            fh.write(b"\n")
        proc = self.verify(out)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("firma inválida para catalog.tsv", proc.stderr)
        # Aunque se re-firme el componente, el snapshot firmado detecta el
        # sha256/tamaño distinto (consumidor de producción).
        run(["bash", str(SIGN), str(self.key),
             str(out / "catalog.tsv")])
        proc = self.verify(out)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sha256 no coincide", proc.stderr)
        # El propio snapshot_check rechaza la alteración.
        with self.assertRaises(self.mod.PrivateCatalogError):
            self.mod.production_snapshot_check(out, "x86_64", ROOT)

    def test_rechaza_metadata_v4_ausente_o_seed_ausente(self):
        out = self.fresh()
        cat_path = out / "flake" / "catalog.json"
        cat = json.loads(cat_path.read_text())
        attr = sorted(cat["packages"])[0]
        cat["packages"][attr].pop("toolchainDigest", None)
        cat_path.write_text(json.dumps(cat, sort_keys=True) + "\n")
        # Re-empaquetar y firmar el flake alterado; el snapshot firmado ya no
        # coincide, así que se regenera el snapshot firmado con el helper.
        flake = out / "flake"
        run(["tar", "--sort=name", "--mtime=@0", "--owner=0", "--group=0",
             "--numeric-owner", "-czf", str(out / "termux-flake.tar.gz"),
             "-C", str(flake), "."])
        proc = run([
            sys.executable, str(FINALIZE), "finalize",
            "--arch", "x86_64", "--out-dir", str(out),
            "--key-file", str(self.key), "--pubkey", str(self.pub),
            "--generated", self.generated,
            "--source-commit", self.source_commit,
            "--source-ref", "refs/test"], check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("metadata v4 obligatoria", proc.stderr)
        # Seed ausente en un artefacto válido: falla cerrado.
        out2 = self.fresh()
        (out2 / "recipe-v4-toolchain-seed.json").unlink()
        proc = self.verify(out2)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("recipe-v4-toolchain-seed.json", proc.stderr)

    def test_full_catalog_script_ordena_firma_y_verificacion(self):
        text = (ROOT / "ci" / "recipe-v4-full-catalog.sh").read_text(
            encoding="utf-8")
        self.assertIn("recipe-v4-private-catalog.py", text)
        self.assertIn("finalize", text)
        self.assertIn("--key-file", text)
        self.assertIn("verify-recipe-v4-full-parity.py", text)
        self.assertIn("verify --arch", text)
        wf = (ROOT / ".github" / "workflows" /
              "recipe-v4-catalog.yml").read_text(encoding="utf-8")
        self.assertIn("recipe-v4-private-catalog.py", wf)
        self.assertIn("candidate-info.json", wf)


if __name__ == "__main__":
    unittest.main()
