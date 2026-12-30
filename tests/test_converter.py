#!/usr/bin/env python3
"""Tests del prototipo de conversión Termux APT -> Nix."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-apt-to-nix.py"

spec = importlib.util.spec_from_file_location("termux_apt_to_nix", SCRIPT)
conv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(conv)

FIXTURE = """\
Package: hello
Architecture: aarch64
Version: 2.12.3-1
Depends: libiconv
Filename: pool/main/h/hello/hello_2.12.3-1_aarch64.deb
SHA256: aa
Description: Prints a friendly greeting

Package: libiconv
Architecture: aarch64
Version: 1.19.1
Filename: pool/main/libi/libiconv/libiconv_1.19.1_aarch64.deb
SHA256: bb
Description: iconv

Package: openssl
Architecture: aarch64
Version: 1:3.6.5
Filename: pool/main/o/openssl/openssl_1:3.6.5_aarch64.deb
SHA256: cc
Description: TLS
"""


class ParseTests(unittest.TestCase):
    def test_parse_packages(self):
        with tempfile.NamedTemporaryFile("w", suffix="Packages", delete=False) as fh:
            fh.write(FIXTURE)
            path = Path(fh.name)
        try:
            pkgs = conv.parse_packages(path)
        finally:
            path.unlink()
        self.assertEqual([p["Package"] for p in pkgs], ["hello", "libiconv", "openssl"])
        self.assertEqual(pkgs[0]["Depends"], "libiconv")

    def test_version_ordering_handles_epoch(self):
        self.assertGreater(conv.parse_version("1:3.6.5"), conv.parse_version("3.5.0"))
        self.assertGreater(conv.parse_version("2.0"), conv.parse_version("1.9"))

    def test_split_dep(self):
        self.assertEqual(conv.split_dep("readline (>= 8.3)"), ("readline", ">=", "8.3"))
        self.assertEqual(conv.split_dep("foo:bar"), ("foo", None, None))
        self.assertEqual(conv.split_dep("a | b"), ("a", None, None))

    def test_find_cycles(self):
        self.assertEqual(conv.find_cycles({"a": ["b"], "b": ["a"]}), [["a", "b", "a"]])
        self.assertEqual(conv.find_cycles({"a": ["b"], "b": []}), [])

    def test_version_ordering_debian(self):
        # '=' del algoritmo Debian: '~' ordena antes que todo, incluso que
        # el fin de cadena; la revisión tras el último '-' manda al final.
        self.assertLess(conv.parse_version("1.2~rc1"), conv.parse_version("1.2"))
        self.assertLess(conv.parse_version("1.2-1"), conv.parse_version("1.2-2"))
        self.assertLess(conv.parse_version("1.9"), conv.parse_version("1.10"))
        self.assertGreater(conv.parse_version("1:0.1"), conv.parse_version("9.9"))
        self.assertEqual(conv.compare_versions("1.0", "1.0-0"), 0)
        self.assertTrue(conv.version_satisfies("2.0", ">=", "1.0"))
        self.assertFalse(conv.version_satisfies("1.0", ">=", "2.0"))
        self.assertFalse(conv.version_satisfies("1.2~rc1", "=", "1.2"))
        # dpkg: '<' y '>' a secas son obsoletos y equivalen a '<=' y '>='.
        self.assertTrue(conv.version_satisfies("1.0", "<", "1.0"))
        self.assertTrue(conv.version_satisfies("1.0", ">", "1.0"))
        self.assertFalse(conv.version_satisfies("1.0", "<<", "1.0"))

    def test_continuation_lines_join_field(self):
        text = ("Package: app\nVersion: 1\nDepends: foo,\n\tbar (>= 2)\n"
                "Filename: pool/a/app.deb\nSHA256: xx\n\n"
                "Package: foo\nVersion: 1\nFilename: pool/f/foo.deb\nSHA256: yy\n\n"
                "Package: bar\nVersion: 2.5\nFilename: pool/b/bar.deb\nSHA256: zz\n")
        with tempfile.TemporaryDirectory() as tmp:
            idx = Path(tmp) / "Packages"
            idx.write_text(text)
            pkgs = conv.parse_packages(idx)
        self.assertIn("bar", pkgs[0]["Depends"])


class GenerationTests(unittest.TestCase):
    def test_generates_manifest_without_cycles(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index = tmp / "Packages"
            index.write_text(FIXTURE)
            out = tmp / "catalog"
            subprocess.run(
                [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
                 "aarch64", "--seed", "hello", "--out-dir", str(out)],
                check=True, capture_output=True, text=True,
            )
            manifest = json.loads((out / "packages.json").read_text())
            self.assertEqual(set(manifest), {"hello", "libiconv"})
            self.assertEqual(manifest["hello"]["depends"], ["libiconv"])
            self.assertEqual(manifest["hello"]["system"], "aarch64-android")
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(report["cycles"], [])
            self.assertEqual(report["unresolved"], [])

    def run_converter(self, text, *extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        index = base / "Packages"
        index.write_text(text)
        out = base / "catalog"
        subprocess.run(
            [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
             "aarch64", "--out-dir", str(out), *extra],
            check=True, capture_output=True, text=True,
        )
        return (json.loads((out / "packages.json").read_text()),
                json.loads((out / "report.json").read_text()))

    PKG = ("Package: {n}\nArchitecture: aarch64\nVersion: {v}\n{extra}"
           "Filename: pool/{n}.deb\nSHA256: s{n}\n\n")

    def test_version_constraint_enforced(self):
        text = (self.PKG.format(n="app", v="1.0", extra="Depends: bar (>= 2.0)\n")
                + self.PKG.format(n="bar", v="1.0", extra=""))
        manifest, report = self.run_converter(text, "--seed", "app")
        # M10.1: la arista se conserva (marcada broken); la instalación
        # la rechazará, pero el grafo no miente ni la pierde en silencio.
        self.assertEqual(manifest["app"]["depends"], ["bar"])
        self.assertTrue(manifest["app"]["broken"])
        self.assertEqual(len(report["version_violations"]), 1)
        self.assertEqual(report["version_violations"][0]["dependency"], "bar")

    def test_alternative_fallback_when_first_missing(self):
        text = (self.PKG.format(n="app", v="1.0", extra="Depends: mksh | bar\n")
                + self.PKG.format(n="bar", v="2.0", extra=""))
        manifest, _ = self.run_converter(text, "--seed", "app")
        self.assertIn("bar", manifest["app"]["depends"])
        self.assertIn("bar", manifest)

    def test_versioned_conflict_in_report_not_silent(self):
        text = (self.PKG.format(
                    n="app", v="1.0",
                    extra="Depends: bar\nConflicts: bar (<< 2.0)\n")
                + self.PKG.format(n="bar", v="1.5", extra=""))
        manifest, report = self.run_converter(text, "--all")
        self.assertEqual(manifest["app"]["conflicts"],
                         [{"name": "bar", "op": "<<", "version": "2.0"}])
        self.assertEqual(len(report["closure_conflicts"]), 1)

    def test_versioned_provides_resolution(self):
        text = (self.PKG.format(n="app", v="1.0", extra="Depends: virt (= 3.0)\n")
                + self.PKG.format(n="prova", v="1.0", extra="Provides: virt (= 3.0)\n")
                + self.PKG.format(n="provb", v="1.0", extra="Provides: virt (= 2.0)\n"))
        manifest, report = self.run_converter(text, "--seed", "app")
        self.assertIn("prova", manifest["app"]["depends"])

    def test_all_selects_every_catalog_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index = tmp / "Packages"
            index.write_text(FIXTURE)
            out = tmp / "catalog"
            subprocess.run(
                [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
                 "aarch64", "--all", "--out-dir", str(out)],
                check=True, capture_output=True, text=True,
            )
            manifest = json.loads((out / "packages.json").read_text())
            self.assertEqual(set(manifest), {"hello", "libiconv", "openssl"})
            self.assertEqual(manifest["openssl"]["version"], "1:3.6.5")
            self.assertEqual(manifest["hello"]["depends"], ["libiconv"])



class ConverterRegressionTests(unittest.TestCase):
    PKG = ("Package: {n}\nArchitecture: aarch64\nVersion: {v}\n{extra}"
           "Filename: pool/{n}.deb\nSHA256: s{n}\n\n")

    def run_converter(self, text, *extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        index = base / "Packages"
        index.write_text(text)
        out = base / "catalog"
        subprocess.run(
            [sys.executable, str(SCRIPT), "--index", str(index), "--arch",
             "aarch64", "--out-dir", str(out), *extra],
            check=True, capture_output=True, text=True,
        )
        return (json.loads((out / "packages.json").read_text()),
                json.loads((out / "report.json").read_text()))

    def test_version_satisfies_none_no_cumple_restriccion(self):
        self.assertFalse(conv.version_satisfies(None, ">=", "1.0"))
        self.assertTrue(conv.version_satisfies(None, None, None))

    def test_provides_sin_version_no_satisface_restriccion(self):
        text = (self.PKG.format(n="app", v="1.0",
                                extra="Depends: virt (>= 2.0)\n")
                + self.PKG.format(n="prov", v="1.0",
                                  extra="Provides: virt\n"))
        manifest, report = self.run_converter(text, "--seed", "app")
        self.assertTrue(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["depends"], ["prov"])
        self.assertEqual(len(report["version_violations"]), 1)
        self.assertIsNone(report["version_violations"][0]["found"])

    def test_alternativa_fallida_no_contamina_grupo_y_virtual_con_restriccion(self):
        text = (self.PKG.format(n="app", v="1.0",
                                extra="Depends: mksh | good\n")
                + self.PKG.format(n="good", v="1.0", extra="")
                + self.PKG.format(n="app2", v="1.0",
                                  extra="Depends: sh (>= 1.0)\n")
                + self.PKG.format(n="app3", v="1.0",
                                  extra="Depends: sh\n"))
        manifest, report = self.run_converter(
            text, "--seed", "app", "--seed", "app2", "--seed", "app3")
        self.assertFalse(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["depends"], ["good"])
        self.assertTrue(manifest["app2"]["broken"])
        self.assertFalse(manifest["app3"]["broken"])
        self.assertIn("sh", report["virtual"])
        self.assertEqual(report["version_violations"], [])
        missing = [m for m in report["missing_dependencies"]
                   if m["package"] == "app2"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["dependency"], "sh")
        self.assertIn("restricción", missing[0]["reason"])

    def test_expansion_recorre_todos_los_proveedores_y_evita_roto(self):
        text = (self.PKG.format(n="app", v="1.0",
                                extra="Depends: virt\n")
                + self.PKG.format(n="badprov", v="1.0",
                                  extra="Provides: virt\nDepends: absent\n")
                + self.PKG.format(n="goodprov", v="1.0",
                                  extra="Provides: virt\n"))
        manifest, report = self.run_converter(text, "--seed", "app")
        self.assertIn("badprov", manifest)
        self.assertIn("goodprov", manifest)
        self.assertTrue(manifest["badprov"]["broken"])
        self.assertFalse(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["depends"], ["goodprov"])

    def test_dependencia_desconocida_no_se_convierte_en_virtual(self):
        text = (self.PKG.format(n="app", v="1.0",
                                extra="Depends: ghost\n")
                + self.PKG.format(n="ok", v="1.0", extra="Depends: sh, libc\n"))
        manifest, report = self.run_converter(
            text, "--seed", "app", "--seed", "ok")
        self.assertTrue(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["depends"], [])
        self.assertNotIn("ghost", report["virtual"])
        missing = [m for m in report["missing_dependencies"]
                   if m["package"] == "app"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["dependency"], "ghost")
        self.assertIn("capacidad de plataforma", missing[0]["reason"])
        self.assertFalse(manifest["ok"]["broken"])
        self.assertIn("sh", report["virtual"])
        self.assertIn("libc", report["virtual"])

    def test_ciclos_runtime_y_build_se_reportan_separados(self):
        text = (self.PKG.format(n="a", v="1.0", extra="Depends: b\n")
                + self.PKG.format(n="b", v="1.0", extra="Depends: a\n")
                + self.PKG.format(n="x", v="1.0", extra="Build-Depends: y\n")
                + self.PKG.format(n="y", v="1.0", extra="Build-Depends: x\n"))
        manifest, report = self.run_converter(
            text, "--seed", "a", "--seed", "x", "--seed", "y")
        self.assertTrue(report["runtime_cycles"])
        self.assertEqual(report["runtime_cycles"], report["cycles"])
        self.assertTrue(report["build_cycles"])
        flat_runtime = {n for cyc in report["runtime_cycles"] for n in cyc}
        flat_build = {n for cyc in report["build_cycles"] for n in cyc}
        self.assertEqual(flat_runtime, {"a", "b"})
        self.assertEqual(flat_build, {"x", "y"})
        self.assertEqual(manifest["a"]["depends"], ["b"])
        self.assertEqual(manifest["x"]["depends"], [])
        # NPS-013: metadatos runtime intactos; el corte de inputDrvs Nix es
        # determinista y queda registrado en el manifiesto/default.nix.
        self.assertEqual(manifest["b"]["depends"], ["a"])
        self.assertEqual(manifest["b"]["nixInputDepends"], [])
        self.assertEqual(manifest["b"]["cycleDroppedDeps"], ["a"])
        self.assertNotIn("nixInputDepends", manifest["a"])
        self.assertEqual(report["nix_cycle_back_edges"], {"b": ["a"]})
        self.assertIn("nixInputDepends", conv.DEFAULT_NIX)
        self.assertIn("effectiveDepends", conv.DEFAULT_NIX)

    def test_manifiesto_aciclico_conserva_contrato_sin_campos_de_ciclo(self):
        manifest, report = self.run_converter(
            self.PKG.format(n="app", v="1.0", extra="Depends: dep\n")
            + self.PKG.format(n="dep", v="1.0", extra=""),
            "--seed", "app")
        self.assertEqual(report["runtime_cycles"], [])
        self.assertEqual(report["nix_cycle_back_edges"], {})
        self.assertEqual(manifest["app"]["depends"], ["dep"])
        for entry in manifest.values():
            self.assertNotIn("nixInputDepends", entry)
            self.assertNotIn("cycleDroppedDeps", entry)

    def test_semantics_rev_cambio_por_nueva_resolucion(self):
        self.assertEqual(conv.SEMANTICS_REV, "apt-semantics-3")
        manifest, report = self.run_converter(
            self.PKG.format(n="solo", v="1.0", extra=""), "--seed", "solo")
        self.assertEqual(report["semantics_rev"], "apt-semantics-3")

    def test_capacidades_de_plataforma_alineadas_con_repos_json(self):
        import json
        cfg = json.loads(
            (Path(__file__).resolve().parents[1] / "sources" / "repos.json")
            .read_text())
        self.assertEqual(
            set(conv.PLATFORM_VIRTUAL_DEPENDENCIES),
            set(cfg.get("system_virtual_dependencies") or []))


if __name__ == "__main__":
    unittest.main()
