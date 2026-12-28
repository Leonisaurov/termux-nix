#!/usr/bin/env python3
"""Tests de scripts/impact.py: grafo de impacto estático (sin builds)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "impact.py"


def run_impact(*args, cwd=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, cwd=cwd,
    )


class ImpactTests(unittest.TestCase):
    def impact(self, *files):
        args = []
        for f in files:
            args += ["--changed-file", f]
        proc = run_impact(*args)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)

    def test_docs_no_dispara_build(self):
        out = self.impact("docs/CI-PIPELINE.md")
        self.assertEqual(out["components"], ["docs"])
        self.assertEqual(out["levels"], ["estatico"])
        self.assertEqual(out["targets"], ["lint"])
        self.assertEqual(out["rebuild"], [])
        self.assertFalse(out["reevaluate"])
        self.assertNotIn("build_focalizado", out["levels"])
        self.assertNotIn("global", out["levels"])

    def test_cambio_de_tests_solo_estatico(self):
        out = self.impact("tests/test_converter.py")
        self.assertEqual(out["components"], ["tests"])
        self.assertEqual(out["levels"], ["estatico"])

    def test_receta_libblake3_solo_ese_paquete(self):
        out = self.impact("packages/libblake3/build.sh")
        self.assertIn("recipes", out["components"])
        self.assertIn("build_focalizado", out["levels"])
        self.assertEqual(out["rebuild"], ["libblake3"])
        self.assertIn("build:libblake3", out["targets"])
        self.assertNotIn("build:nix", out["targets"])

    def test_patch_de_nix_solo_reconstruye_nix(self):
        out = self.impact("packages/nix/0001-meson-android-as-linux.patch")
        self.assertEqual(out["rebuild"], ["nix"])
        self.assertIn("build:nix", out["targets"])
        self.assertNotIn("build:libblake3", out["targets"])
        self.assertNotIn("build:libgc", out["targets"])

    def test_frontend_sin_build_de_catalogo(self):
        out = self.impact("scripts/termux-nix")
        self.assertIn("frontend", out["components"])
        self.assertIn("estatico", out["levels"])
        self.assertIn("integracion", out["levels"])
        self.assertNotIn("build_focalizado", out["levels"])
        self.assertNotIn("global", out["levels"])
        self.assertNotIn("catalog", out["targets"])
        self.assertEqual(out["rebuild"], [])

    def test_publish_no_reconstruye_catalogo(self):
        out = self.impact("scripts/publish-cache.sh")
        self.assertIn("publish", out["components"])
        self.assertEqual(out["levels"], ["estatico", "integracion"])
        self.assertNotIn("build_focalizado", out["levels"])
        self.assertNotIn("catalog", out["targets"])
        self.assertEqual(out["rebuild"], [])

    def test_flake_y_cache_validate(self):
        out = self.impact("scripts/gen-flake.py")
        self.assertIn("flake", out["components"])
        self.assertIn("flake-eval", out["targets"])
        self.assertNotIn("build_focalizado", out["levels"])
        out = self.impact("scripts/cache-validate.py")
        self.assertIn("publish", out["components"])
        self.assertIn("publish:validate", out["targets"])
        self.assertEqual(out["rebuild"], [])

    def test_conversor_reevalua_sin_reconstruir(self):
        out = self.impact("scripts/termux-apt-to-nix.py")
        self.assertIn("converter", out["components"])
        self.assertIn("catalog-generator", out["components"])
        self.assertIn("eval", out["levels"])
        self.assertNotIn("build_focalizado", out["levels"])
        self.assertNotIn("global", out["levels"])
        self.assertTrue(out["reevaluate"])
        self.assertEqual(out["rebuild"], [])

    def test_termuxpkgs_dispara_flake_eval_sin_build(self):
        for f in ("nix/termuxpkgs/tests/eval-smoke.sh",
                  "nix/termuxpkgs/default.nix",
                  "scripts/termuxpkgs-bundle.sh"):
            out = self.impact(f)
            self.assertIn("flake-eval", out["targets"], f)
            self.assertIn("eval", out["levels"], f)
            self.assertTrue(out["reevaluate"], f)
            self.assertEqual(out["rebuild"], [], f)
            self.assertNotIn("build_focalizado", out["levels"], f)

    def test_varias_rutas_agregan(self):
        out = self.impact("docs/CI-PIPELINE.md",
                          "packages/libblake3/build.sh",
                          "packages/nix/build.sh")
        self.assertEqual(out["rebuild"], ["libblake3", "nix"])
        self.assertEqual(out["components"], ["docs", "recipes"])
        self.assertIn("build:libblake3", out["targets"])
        self.assertIn("build:nix", out["targets"])
        # Un componente documental no rebaja el nivel más caro del conjunto.
        self.assertEqual(out["levels"],
                         ["estatico", "build_focalizado"])

    def test_nuevos_scripts_flake_cli_s2_evaluan_sin_build(self):
        for f in ("ci/flake-commands.sh", "ci/flake-remote.sh",
                  "ci/s2-canaries.sh", "ci/cli-compat.sh",
                  "scripts/classify-autonomy.py", "scripts/s2-adapt.py"):
            with self.subTest(f=f):
                out = self.impact(f)
                self.assertIn("flake-eval", out["targets"])
                self.assertIn("eval", out["levels"])
                self.assertNotIn("build_focalizado", out["levels"])
                self.assertNotIn("global", out["levels"])
                self.assertNotIn("catalog", out["targets"])
                self.assertEqual(out["rebuild"], [])
                self.assertIn("lint", out["targets"])

    def test_harness_avd_s2_y_device_solo_estatico(self):
        for f in ("ci/android-s2.sh", "ci/android-full.sh",
                  "ci/android-bench.sh", "ci/android-m15.sh",
                  "ci/android-m16.sh",
                  "ci/android-pagesize.sh",
                  "ci/s2-classify.sh", "dev/device-validate-m13.sh"):
            with self.subTest(f=f):
                out = self.impact(f)
                self.assertEqual(out["levels"], ["estatico"])
                self.assertEqual(out["targets"], ["lint"])
                self.assertEqual(out["rebuild"], [])
                self.assertNotIn("flake-eval", out["targets"])
                self.assertNotIn("catalog", out["targets"])

    def test_flake_y_s2_nuevos_evaluan_sin_build(self):
        casos = {
            "scripts/gen-remote-flake.py": {"flake"},
            "scripts/catalog-flake-gap.py": {"flake"},
            "scripts/resolve-snapshot-asset.py": {"flake"},
            "scripts/s2-package.py": {"flake", "s2"},
            "scripts/s2-extra.py": {"flake", "s2"},
            "ci/flake-remote-official.sh": {"flake"},
            "s2/eval.nix": {"flake", "s2"},
        }
        for f, comps in casos.items():
            with self.subTest(f=f):
                out = self.impact(f)
                self.assertIn("flake-eval", out["targets"])
                self.assertIn("eval", out["levels"])
                self.assertIn("estatico", out["levels"])
                self.assertTrue(comps.issubset(set(out["components"])))
                self.assertEqual(out["rebuild"], [])
                self.assertNotIn("build_focalizado", out["levels"])
                self.assertNotIn("global", out["levels"])
                self.assertNotIn("catalog", out["targets"])
                self.assertIn("lint", out["targets"])

    def test_pipeline_cache_m21_sin_build_ni_global(self):
        for f in ("scripts/cache-inventory.py", "scripts/gen-batch-nix.py",
                  "scripts/prefetch-debs.py",
                  "scripts/prepare-remote-inventory.sh"):
            with self.subTest(f=f):
                out = self.impact(f)
                self.assertIn("cache", out["components"])
                self.assertIn("estatico", out["levels"])
                self.assertIn("cache", out["levels"])
                self.assertNotIn("build_focalizado", out["levels"])
                self.assertNotIn("global", out["levels"])
                self.assertEqual(out["rebuild"], [])
                self.assertIn("lint", out["targets"])

    def test_multirepo_solo_validacion_catalogo(self):
        for f in ("scripts/repo-sources.py", "scripts/pacman_db.py",
                  "scripts/multirepo-catalog.py", "sources/repos.json"):
            with self.subTest(f=f):
                out = self.impact(f)
                self.assertIn("catalog-generator", out["components"])
                self.assertEqual(out["levels"], ["estatico"])
                self.assertEqual(out["rebuild"], [])
                self.assertIn("catalog:check", out["targets"])
                self.assertNotIn("build_focalizado", out["levels"])

    def test_ruta_desconocida_solo_estatica(self):
        out = self.impact("NOTAS.txt")
        self.assertEqual(out["levels"], ["estatico"])
        self.assertEqual(out["components"], [])

    def test_git_range(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com"]

        def call(*args):
            subprocess.run([*git, *args], cwd=repo, check=True,
                           capture_output=True, text=True)

        call("init", "-q")
        (repo / "docs").mkdir()
        (repo / "docs" / "a.md").write_text("x\n")
        call("add", ".")
        call("commit", "-qm", "docs")
        (repo / "packages" / "nix").mkdir(parents=True)
        (repo / "packages" / "nix" / "p.patch").write_text("x\n")
        call("add", ".")
        call("commit", "-qm", "nix")

        proc = run_impact("--git-range", "HEAD~1..HEAD", cwd=repo)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["files"], ["packages/nix/p.patch"])
        self.assertEqual(out["rebuild"], ["nix"])

    def test_sin_rutas_es_error(self):
        proc = run_impact()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no hay archivos cambiados", proc.stderr)


if __name__ == "__main__":
    unittest.main()
