#!/usr/bin/env python3
"""Tests de recover-catalog-deps.py (recuperación de deps desde catalog.json).

Fixtures 100% deterministas y offline: no usan red, Nix ni builds. Cubren:
legacy con versión de catalog.json/catalog-tsv, clave saneada/aptName, deps
múltiples, stale reparada, preservación de campos y orden, tar.gz, fail-closed
(path/version/nombre/dep/ciclo/JSON/tar), duplicados, entradas ausentes del
catálogo, --dry-run/--check-only y determinismo byte a byte.
"""
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "recover-catalog-deps.py"
ARCH = "x86_64"


def store(name: str, version: str = "1.0", arch: str = ARCH) -> str:
    safe = version.replace(":", "_").replace("~", "_")
    digest = hashlib.sha256(f"{name}-{version}-{arch}".encode()).hexdigest()
    return (f"/data/data/com.termux/files/usr/nix/store/"
            f"{digest[:32]}-termux-{name}-{safe}-{arch}")


def full_row(name: str, out: str, version: str = "1.0",
             sha: str = "a" * 64, conv: str = "apt-semantics-2",
             deps=(), arch: str = ARCH) -> str:
    return "\t".join([name, out, arch, version, sha, conv, " ".join(deps)])


def legacy_row(name: str, out: str, arch: str = ARCH) -> str:
    return "\t".join([name, out, arch])


def catalog_entry(name: str, out: str, version: str = "1.0", deps=(),
                  apt_name: str | None = None, **extra) -> dict:
    entry = {
        "aptName": apt_name or name,
        "outPath": out,
        "version": version,
        "deps": list(deps),
        "name": f"termux-{name}",
    }
    entry.update(extra)
    return entry


class RecoverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.checkpoint = self.dir / "checkpoint.tsv"
        self.catalog_json = self.dir / "catalog.json"
        self.catalog_tsv = self.dir / "catalog.tsv"
        self.out = self.dir / "recovered.tsv"
        self.report = self.dir / "report.json"

    def write_checkpoint(self, lines):
        self.checkpoint.write_text("".join(line + "\n" for line in lines))

    def write_catalog(self, packages, arch=ARCH, schema=1, path=None):
        doc = {
            "schema": schema,
            "arch": arch,
            "count": len(packages),
            "packages": packages,
        }
        target = path or self.catalog_json
        target.write_text(json.dumps(doc, sort_keys=True))
        return doc

    def write_tar(self, packages, member="./catalog.json", path=None):
        path = path or (self.dir / "termux-flake.tar.gz")
        raw = json.dumps({
            "schema": 1, "arch": ARCH, "count": len(packages),
            "packages": packages,
        }).encode()
        with tarfile.open(path, "w:gz") as tf:
            info = tarfile.TarInfo(member)
            info.size = len(raw)
            import io
            tf.addfile(info, io.BytesIO(raw))
        return path

    def run_cli(self, *extra, checkpoint=None, catalog_json=None,
                expect=0):
        cmd = [sys.executable, str(SCRIPT), "--checkpoint",
               str(checkpoint or self.checkpoint), "--arch", ARCH, *extra]
        if catalog_json is not False and catalog_json is not None:
            cmd += ["--catalog-json", str(catalog_json)]
        if catalog_json is None:
            cmd += ["--catalog-json", str(self.catalog_json)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if expect is not None:
            self.assertEqual(proc.returncode, expect,
                             msg=proc.stdout + proc.stderr)
        return proc

    def report_doc(self):
        return json.loads(self.report.read_text())

    def test_legacy_recuperada_stale_reparada_y_orden(self):
        alpha_out = store("alpha", "1.0")
        beta_out = store("beta", "2.0")
        dot_out = store("foo.bar-1.0", "3.1")
        # claves saneadas (. -> _) y aptName con punto
        packages = {
            "alpha": catalog_entry("alpha", alpha_out, "1.0"),
            "beta": catalog_entry("beta", beta_out, "2.0", deps=["alpha"]),
            "foo_bar-1_0": catalog_entry(
                "foo.bar-1.0", dot_out, "3.1", deps=["alpha", "beta"],
                apt_name="foo.bar-1.0"),
        }
        self.write_checkpoint([
            legacy_row("alpha", alpha_out),
            full_row("beta", beta_out, "2.0", "b" * 64, "apt-semantics-2",
                     [alpha_out]),
            legacy_row("foo.bar-1.0", dot_out),
        ])
        self.write_catalog(packages)
        before = self.checkpoint.read_bytes()
        self.run_cli("--out", str(self.out), "--report", str(self.report))
        self.assertEqual(self.checkpoint.read_bytes(), before)
        lines = self.out.read_text().splitlines()
        self.assertEqual([l.split("\t")[0] for l in lines],
                         ["alpha", "beta", "foo.bar-1.0"])
        self.assertTrue(all(len(l.split("\t")) == 7 for l in lines))
        alpha = lines[0].split("\t")
        self.assertEqual(alpha[3], "1.0")
        self.assertEqual(alpha[4], "")  # sha256 no inventado
        self.assertEqual(alpha[5], "deps-recovered-catalog-json")
        self.assertEqual(alpha[6], "")
        beta = lines[1].split("\t")
        self.assertEqual(beta[3], "2.0")
        self.assertEqual(beta[4], "b" * 64)
        self.assertEqual(beta[5], "apt-semantics-2")
        self.assertEqual(beta[6], alpha_out)
        dotted = lines[2].split("\t")
        self.assertEqual(dotted[3], "3.1")
        self.assertEqual(dotted[4], "")
        self.assertEqual(dotted[6],
                         " ".join([alpha_out, beta_out]))
        rep = self.report_doc()
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["counts"]["legacy_recovered"], 2)
        self.assertEqual(rep["counts"]["unchanged"], 1)
        self.assertEqual(rep["counts"]["stale_repaired"], 0)
        self.assertEqual(rep["output"]["sha256"],
                         hashlib.sha256(self.out.read_bytes()).hexdigest())

    def test_stale_reparada_conserva_campos(self):
        alpha_out = store("alpha", "1.0")
        delta_out = store("delta", "4.0")
        old = "/data/data/com.termux/files/usr/nix/store/viejo-termux-alpha-1.0-x86_64"
        packages = {
            "alpha": catalog_entry("alpha", alpha_out, "1.0"),
            "delta": catalog_entry("delta", delta_out, "4.0", deps=["alpha"]),
        }
        self.write_checkpoint([
            legacy_row("alpha", alpha_out),
            full_row("delta", delta_out, "4.0", "c" * 64, "apt-semantics-2",
                     [old]),
        ])
        self.write_catalog(packages)
        self.run_cli("--out", str(self.out), "--report", str(self.report))
        delta = self.out.read_text().splitlines()[1].split("\t")
        self.assertEqual(delta[3], "4.0")
        self.assertEqual(delta[4], "c" * 64)
        self.assertEqual(delta[5], "apt-semantics-2")
        self.assertEqual(delta[6], alpha_out)
        rep = self.report_doc()
        self.assertEqual(rep["counts"]["stale_repaired"], 1)
        self.assertEqual(rep["stale_repaired"], [{
            "name": "delta", "removed": [old], "added": [alpha_out]}])
        self.assertEqual(rep["affected_roots"], ["delta"])
        self.assertEqual(
            rep["affected"]["delta"]["direct"]["legacy"], ["alpha"])
        self.assertEqual(
            rep["affected"]["delta"]["direct"]["stale"], [])

    def test_catalog_tsv_resuelve_version_legacy(self):
        alpha_out = store("alpha", "1.0")
        packages = {
            "alpha": {
                "aptName": "alpha", "outPath": alpha_out, "deps": [],
                "name": "termux-alpha-1.0-x86_64",
            }
        }
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog(packages)
        self.catalog_tsv.write_text(f"alpha\t1.0\t{alpha_out}\n")
        self.run_cli("--catalog-tsv", str(self.catalog_tsv),
                     "--out", str(self.out))
        row = self.out.read_text().splitlines()[0].split("\t")
        self.assertEqual(row[3], "1.0")
        self.assertEqual(row[5], "deps-recovered-catalog-json")

    def test_tar_gz_con_miembro_catalog_json(self):
        alpha_out = store("alpha", "1.0")
        tar = self.write_tar(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0")})
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.run_cli("--flake-tar", str(tar), "--member", "./catalog.json",
                     "--out", str(self.out), "--report", str(self.report),
                     catalog_json=False)
        self.assertTrue(self.out.exists())
        rep = self.report_doc()
        self.assertEqual(rep["inputs"]["catalog"]["kind"], "flake-tar")
        self.assertEqual(rep["inputs"]["catalog"]["member"], "./catalog.json")
        self.assertEqual(rep["counts"]["legacy_recovered"], 1)

    def test_dry_run_no_escribe_out_y_check_only_no_escribe_nada(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0")})
        self.run_cli("--dry-run", "--out", str(self.out),
                     "--report", str(self.report))
        self.assertFalse(self.out.exists())
        rep = self.report_doc()
        self.assertFalse(rep["output"]["written"])
        self.assertIsNotNone(rep["output"]["sha256"])
        report2 = self.dir / "report2.json"
        self.run_cli("--check-only", "--out", str(self.out),
                     "--report", str(report2))
        self.assertFalse(self.out.exists())
        self.assertFalse(report2.exists())

    def test_determinismo_byte_a_byte(self):
        alpha_out = store("alpha", "1.0")
        beta_out = store("beta", "2.0")
        packages = {
            "alpha": catalog_entry("alpha", alpha_out, "1.0"),
            "beta": catalog_entry("beta", beta_out, "2.0", deps=["alpha"]),
        }
        self.write_checkpoint([
            legacy_row("beta", beta_out),
            legacy_row("alpha", alpha_out),
        ])
        self.write_catalog(packages)
        self.run_cli("--out", str(self.out), "--report", str(self.report))
        out_bytes = self.out.read_bytes()
        rep_bytes = self.report.read_bytes()
        self.run_cli("--out", str(self.out), "--report", str(self.report))
        self.assertEqual(self.out.read_bytes(), out_bytes)
        self.assertEqual(self.report.read_bytes(), rep_bytes)
        # el orden de entrada se conserva (beta antes que alpha)
        self.assertEqual(
            [l.split("\t")[0] for l in self.out.read_text().splitlines()],
            ["beta", "alpha"])

    def test_fail_closed_outpath_mismatch_no_escribe_out(self):
        alpha_out = store("alpha", "1.0")
        other = store("other", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", other, "1.0")})
        proc = self.run_cli("--out", str(self.out),
                            "--report", str(self.report), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("outPath-mismatch", proc.stderr)
        rep = self.report_doc()
        self.assertFalse(rep["ok"])
        self.assertIsNone(rep["output"]["sha256"])

    def test_fail_closed_version_mismatch(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([
            full_row("alpha", alpha_out, "1.0")])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", alpha_out, "2.0")})
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("version-mismatch", proc.stderr)

    def test_fail_closed_nombre_mismatch(self):
        alpha_out = store("alpha", "1.0")
        # clave normalizada coincide con el checkpoint, pero aptName no.
        self.write_checkpoint([legacy_row("alpha.beta", alpha_out)])
        self.write_catalog({
            "alpha_beta": catalog_entry(
                "otro", alpha_out, "1.0", apt_name="otro"),
        })
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("nombre-mismatch", proc.stderr)

    def test_fail_closed_dep_ausente_del_catalogo(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0",
                                    deps=["fantasma"])})
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("dep-no-mapea:alpha:fantasma", proc.stderr)

    def test_fail_closed_dep_ausente_del_checkpoint(self):
        alpha_out = store("alpha", "1.0")
        ghost_out = store("ghost", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog({
            "alpha": catalog_entry("alpha", alpha_out, "1.0", deps=["ghost"]),
            "ghost": catalog_entry("ghost", ghost_out, "1.0"),
        })
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("dep-no-existe-en-checkpoint:alpha:ghost", proc.stderr)

    def test_fail_closed_ciclo(self):
        a_out = store("a", "1.0")
        b_out = store("b", "1.0")
        self.write_checkpoint([
            legacy_row("a", a_out), legacy_row("b", b_out)])
        self.write_catalog({
            "a": catalog_entry("a", a_out, "1.0", deps=["b"]),
            "b": catalog_entry("b", b_out, "1.0", deps=["a"]),
        })
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("ciclo-dependencias", proc.stderr)

    def test_fail_closed_dep_duplicada(self):
        alpha_out = store("alpha", "1.0")
        beta_out = store("beta", "2.0")
        self.write_checkpoint([
            legacy_row("alpha", alpha_out),
            legacy_row("beta", beta_out),
        ])
        self.write_catalog({
            "alpha": catalog_entry("alpha", alpha_out, "1.0"),
            "beta": catalog_entry(
                "beta", beta_out, "2.0", deps=["alpha", "alpha"]),
        })
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("dep-duplicada:beta", proc.stderr)

    def test_fail_closed_json_malformado(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.catalog_json.write_text("{ esto no es json")
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("JSON inválido", proc.stderr)

    def test_fail_closed_tar_sin_miembro(self):
        alpha_out = store("alpha", "1.0")
        tar = self.write_tar(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0")},
            member="./otro.json")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        proc = self.run_cli(
            "--flake-tar", str(tar), "--out", str(self.out),
            catalog_json=False, expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("encontrado 0 veces", proc.stderr)

    def test_fail_closed_checkpoint_duplicado_y_columnas(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([
            legacy_row("alpha", alpha_out),
            legacy_row("alpha", store("alpha", "2.0")),
        ])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0")})
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("nombre duplicado", proc.stderr)

        self.write_checkpoint([
            f"alpha\t{alpha_out}\t{ARCH}\t1.0\tx"])
        proc = self.run_cli("--out", str(self.out), expect=1)
        self.assertFalse(self.out.exists())
        self.assertIn("columnas", proc.stderr)

    def test_entradas_ausentes_del_catalogo_se_conservan(self):
        legacy_out = store("legacy-sin-cat", "1.0")
        full_out = store("full-sin-cat", "2.0")
        dep_out = store("dep", "0.1")
        self.write_checkpoint([
            legacy_row("legacy-sin-cat", legacy_out),
            full_row("full-sin-cat", full_out, "2.0", "e" * 64,
                     "apt-semantics-2", [dep_out]),
            legacy_row("dep", dep_out),
        ])
        self.write_catalog({
            "dep": catalog_entry("dep", dep_out, "0.1"),
        })
        self.run_cli("--out", str(self.out), "--report", str(self.report))
        lines = self.out.read_text().splitlines()
        self.assertEqual(lines[0].split("\t"),
                         ["legacy-sin-cat", legacy_out, ARCH])
        self.assertEqual(len(lines[0].split("\t")), 3)
        self.assertEqual(len(lines[1].split("\t")), 7)
        self.assertEqual(lines[1].split("\t")[6], dep_out)
        rep = self.report_doc()
        self.assertEqual(rep["legacy_unrecoverable"], ["legacy-sin-cat"])
        self.assertEqual(rep["legacy_recovered"], ["dep"])
        self.assertEqual(rep["unmapped_nonlegacy_preserved"], ["full-sin-cat"])

    def test_out_no_puede_sobrescribir_entrada(self):
        alpha_out = store("alpha", "1.0")
        self.write_checkpoint([legacy_row("alpha", alpha_out)])
        self.write_catalog(
            {"alpha": catalog_entry("alpha", alpha_out, "1.0")})
        before = self.checkpoint.read_bytes()
        proc = self.run_cli("--out", str(self.checkpoint), expect=2)
        self.assertEqual(self.checkpoint.read_bytes(), before)
        self.assertIn("--out no puede ser una entrada", proc.stderr)


if __name__ == "__main__":
    unittest.main()
