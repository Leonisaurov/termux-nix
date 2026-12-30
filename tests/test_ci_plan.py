#!/usr/bin/env python3
"""Tests de scripts/ci-plan.py y de la integración del plan en CI.

Todo es estático: no se ejecuta ningún build ni workflow.
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "scripts" / "ci-plan.py"
IMPACT = ROOT / "scripts" / "impact.py"
WORKFLOWS = ROOT / ".github" / "workflows"


def run_plan(*args):
    return subprocess.run(
        [sys.executable, str(PLAN), *args],
        capture_output=True, text=True, cwd=ROOT,
    )


class CiPlanTests(unittest.TestCase):
    def plan(self, *files):
        args = []
        for f in files:
            args += ["--changed-file", f]
        proc = run_plan(*args)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)

    def github(self, *files):
        args = []
        for f in files:
            args += ["--changed-file", f]
        proc = run_plan(*args, "--format", "github")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = {}
        for line in proc.stdout.splitlines():
            key, _, value = line.partition("=")
            self.assertTrue(key, msg=line)
            out[key] = value
        return out

    # (a) receta de packages/ -> ese paquete + dependientes necesarios
    def test_receta_libgc_solo_libgc_y_nix(self):
        out = self.plan("packages/libgc/build.sh")
        self.assertTrue(out["build"]["enabled"])
        self.assertEqual(set(out["affected_packages"]), {"libgc", "nix"})
        self.assertNotIn("libblake3", out["affected_packages"])
        self.assertIn("build_focalizado", out["levels"])
        for entry in out["build"]["matrix"]["include"]:
            self.assertEqual(set(entry["packages"].split()), {"libgc", "nix"})
        self.assertFalse(out["flake_eval"]["enabled"])
        self.assertEqual(out["catalog"]["action"], "none")
        self.assertFalse(out["cache"]["auto"])

    def test_receta_libblake3_solo_libblake3_y_nix(self):
        out = self.plan("packages/libblake3/build.sh")
        self.assertEqual(set(out["affected_packages"]), {"libblake3", "nix"})
        self.assertNotIn("libgc", out["affected_packages"])
        for entry in out["build"]["matrix"]["include"]:
            self.assertEqual(set(entry["packages"].split()), {"libblake3", "nix"})

    def test_receta_nix_solo_nix_en_matrix(self):
        out = self.plan("packages/nix/build.sh")
        self.assertEqual(out["affected_packages"], ["nix"])
        self.assertTrue(out["build"]["enabled"])

    # (b) docs / tests / workflows -> sin builds, flake ni cache
    def test_docs_tests_workflows_sin_builds(self):
        for path in ("docs/CI-PIPELINE.md", "tests/test_converter.py",
                     ".github/workflows/build.yml"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertFalse(out["build"]["enabled"])
                self.assertEqual(out["build"]["matrix"]["include"], [])
                self.assertFalse(out["flake_eval"]["enabled"])
                self.assertEqual(out["flake_eval"]["matrix"]["include"], [])
                self.assertFalse(out["cache"]["auto"])
                self.assertFalse(out["catalog"]["allow_build"])
                self.assertEqual(out["affected_packages"], [])

    # (c) frontend/activador -> estático/integración, sin build/flake/catálogo
    def test_frontend_sin_build_catalogo_ni_flake(self):
        for path in ("scripts/termux-nix", "scripts/termux-nix-activate"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertTrue(out["integration"])
                self.assertIn("estatico", out["levels"])
                self.assertIn("integracion", out["levels"])
                self.assertFalse(out["build"]["enabled"])
                self.assertFalse(out["flake_eval"]["enabled"])
                self.assertEqual(out["catalog"]["action"], "none")
                self.assertFalse(out["cache"]["auto"])
                self.assertEqual(out["affected_packages"], [])

    # (d) generador del flake / flake-eval.sh -> flake-eval ambas archs
    def test_flake_generador_y_eval_disparan_ambas_archs(self):
        for path in ("scripts/gen-flake.py", "ci/flake-eval.sh"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertFalse(out["build"]["enabled"])
                self.assertTrue(out["flake_eval"]["enabled"])
                arches = {e["arch"] for e in out["flake_eval"]["matrix"]["include"]}
                self.assertEqual(arches, {"x86_64", "aarch64"})
                self.assertEqual(out["catalog"]["action"], "none")

    # (e) conversor/checkpoint -> eval/checks de catálogo sin reconstruir
    def test_conversor_y_checkpoint_reevaluan_sin_build(self):
        for path in ("scripts/termux-apt-to-nix.py",
                     "scripts/catalog-checkpoint.py"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertIn("eval", out["levels"])
                self.assertTrue(out["reevaluate"])
                self.assertFalse(out["build"]["enabled"])
                self.assertEqual(out["build"]["matrix"]["include"], [])
                self.assertTrue(out["catalog"]["recheck"])
                self.assertEqual(out["catalog"]["action"], "check")
                self.assertFalse(out["catalog"]["allow_build"])
                self.assertEqual(out["rebuild"], [])
                self.assertEqual(out["affected_packages"], [])

    # (f) cambio marcado para una arquitectura no selecciona la otra
    def test_cambio_de_una_arquitectura_no_selecciona_la_otra(self):
        out = self.plan("packages/libblake3/x86_64/extra.patch")
        self.assertEqual(out["architectures"], ["x86_64"])
        self.assertEqual(out["package_arches"]["libblake3"], ["x86_64"])
        include = out["build"]["matrix"]["include"]
        self.assertEqual([e["arch"] for e in include], ["x86_64"])
        self.assertTrue(out["build"]["enabled"])

    def test_cambio_sin_marca_justifica_ambas_arquitecturas(self):
        out = self.plan("packages/libblake3/build.sh")
        include = out["build"]["matrix"]["include"]
        self.assertEqual({e["arch"] for e in include}, {"x86_64", "aarch64"})

    # (g) salida GitHub de build.yml: un solo paquete no arrastra otros
    def test_github_outputs_push_un_solo_paquete(self):
        out = self.github("packages/nix/build.sh")
        self.assertEqual(out["has_build"], "true")
        matrix = json.loads(out["matrix"])
        self.assertEqual({e["arch"] for e in matrix["include"]},
                         {"x86_64", "aarch64"})
        for entry in matrix["include"]:
            self.assertEqual(entry["packages"].split(), ["nix"])
            self.assertEqual(entry["others"], "")
        # El plan de catálogo nunca autoriza build masivo desde un push.
        self.assertEqual(out["allow_catalog_build"], "false")
        self.assertEqual(out["has_flake_eval"], "false")
        self.assertEqual(out["cache_auto"], "false")

    def test_github_outputs_docs_sin_build(self):
        out = self.github("docs/CI-PIPELINE.md")
        self.assertEqual(out["has_build"], "false")
        self.assertEqual(json.loads(out["matrix"]), {"include": []})
        self.assertEqual(out["has_flake_eval"], "false")
        self.assertEqual(out["allow_catalog_build"], "false")

    # identidad de toolchain: invalida todo el overlay en ambas
    def test_toolchain_identity_recompila_todo_el_overlay(self):
        out = self.plan("ci/termux-packages.rev")
        self.assertIn("toolchain", out["components"])
        self.assertTrue(out["build"]["enabled"])
        self.assertEqual(set(out["affected_packages"]),
                         {"libgc", "libblake3", "nix"})
        include = out["build"]["matrix"]["include"]
        self.assertEqual({e["arch"] for e in include}, {"x86_64", "aarch64"})

    # (i) scripts nuevos de flake/CLI/S2: evalúan sin build ni catálogo
    def test_flake_commands_remote_cli_s2_evaluan_sin_build(self):
        for path in ("ci/flake-commands.sh", "ci/flake-remote.sh",
                     "ci/s2-canaries.sh", "ci/cli-compat.sh",
                     "scripts/classify-autonomy.py", "scripts/s2-adapt.py"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertFalse(out["build"]["enabled"])
                self.assertTrue(out["flake_eval"]["enabled"])
                arches = {e["arch"] for e in out["flake_eval"]["matrix"]["include"]}
                self.assertEqual(arches, {"x86_64", "aarch64"})
                self.assertEqual(out["catalog"]["action"], "none")
                self.assertFalse(out["catalog"]["allow_build"])
                self.assertEqual(out["rebuild"], [])
                self.assertEqual(out["affected_packages"], [])
                self.assertFalse(out["cache"]["auto"])
                self.assertTrue(out["lint"])

    def test_harness_avd_s2_y_device_sin_flake_ni_build(self):
        for path in ("ci/android-s2.sh", "ci/android-full.sh",
                     "ci/android-bench.sh", "ci/android-m15.sh",
                     "ci/android-m16.sh",
                     "ci/android-pagesize.sh",
                     "ci/s2-classify.sh", "dev/device-validate-m13.sh"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertFalse(out["build"]["enabled"])
                self.assertFalse(out["flake_eval"]["enabled"])
                self.assertEqual(out["catalog"]["action"], "none")
                self.assertFalse(out["catalog"]["allow_build"])
                self.assertFalse(out["cache"]["auto"])
                self.assertTrue(out["lint"])
                self.assertEqual(out["rebuild"], [])
                self.assertEqual(out["affected_packages"], [])

    def test_flake_y_s2_nuevos_disparan_flake_eval_sin_build(self):
        for path in ("scripts/gen-remote-flake.py",
                     "scripts/catalog-flake-gap.py",
                     "scripts/s2-package.py",
                     "scripts/s2-extra.py",
                     "ci/flake-remote-official.sh",
                     "s2/eval.nix"):
            with self.subTest(path=path):
                out = self.plan(path)
                self.assertFalse(out["build"]["enabled"])
                self.assertTrue(out["flake_eval"]["enabled"])
                arches = {e["arch"] for e in out["flake_eval"]["matrix"]["include"]}
                self.assertEqual(arches, {"x86_64", "aarch64"})
                self.assertEqual(out["catalog"]["action"], "none")
                self.assertFalse(out["catalog"]["allow_build"])
                self.assertEqual(out["rebuild"], [])
                self.assertEqual(out["affected_packages"], [])
                self.assertFalse(out["cache"]["auto"])
                self.assertTrue(out["lint"])

    # inputs manuales de build.yml siguen funcionando
    def test_manual_dispatch_respeta_arch_y_paquetes(self):
        proc = run_plan("--manual", "--arch", "x86_64",
                        "--packages", "nix")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = json.loads(proc.stdout)
        include = out["build"]["matrix"]["include"]
        self.assertEqual([e["arch"] for e in include], ["x86_64"])
        self.assertEqual(include[0]["packages"], "nix")
        self.assertEqual(include[0]["want_libgc"], "true")
        self.assertEqual(include[0]["want_libblake3"], "true")
        self.assertEqual(include[0]["want_nix"], "true")

    def test_manual_dispatch_eval_only_y_arch_both(self):
        proc = run_plan("--manual", "--arch", "both",
                        "--packages", "libgc libblake3 nix",
                        "--eval-only", "true")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = json.loads(proc.stdout)
        self.assertTrue(out["build"]["eval_only"])
        self.assertEqual({e["arch"] for e in out["build"]["matrix"]["include"]},
                         {"x86_64", "aarch64"})
        for entry in out["build"]["matrix"]["include"]:
            self.assertEqual(entry["packages"], "libgc libblake3 nix")

    def test_manual_paquete_desconocido_es_error(self):
        proc = run_plan("--manual", "--packages", "no-existe")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("desconocido", proc.stderr)

    # (h) paridad del JSON existente de impact.py
    def test_paridad_json_impact_py(self):
        proc = subprocess.run(
            [sys.executable, str(IMPACT), "--changed-file",
             "packages/libblake3/build.sh"],
            capture_output=True, text=True, cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(set(out), {
            "files", "components", "levels", "targets", "reevaluate",
            "rebuild", "notes",
        })
        self.assertEqual(out["rebuild"], ["libblake3"])
        self.assertEqual(out["targets"],
                         ["build:libblake3", "lint"])


class WorkflowIntegrationTests(unittest.TestCase):
    def read(self, name):
        return (WORKFLOWS / name).read_text(encoding="utf-8")

    def test_build_usa_plan_y_matriz_fromjson(self):
        text = self.read("build.yml")
        self.assertIn("scripts/ci-plan.py", text)
        self.assertIn("fromJSON(needs.plan.outputs.matrix)", text)
        self.assertIn("needs.plan.outputs.has_build == 'true'", text)
        self.assertIn("fetch-depth: 0", text)

    def test_build_pins_termux_packages_revision(self):
        rev_file = (ROOT / "ci" / "termux-packages.rev").read_text().strip()
        self.assertRegex(rev_file, r"^[0-9a-f]{40}$")
        text = self.read("build.yml")
        self.assertIn("ci/termux-packages.rev", text)
        self.assertIn("git -C termux-packages fetch --depth 1 origin", text)
        self.assertIn('actual=$(git -C termux-packages rev-parse HEAD)', text)
        self.assertIn('[ "$actual" = "$rev" ]', text)

    def test_builder_image_pinned_and_toolchain_identity_used(self):
        conf = (ROOT / "ci" / "toolchain.conf").read_text()
        self.assertRegex(
            conf,
            r'TERMUX_BUILDER_IMAGE_NAME="ghcr\.io/termux/package-builder'
            r'@sha256:[0-9a-f]{64}"')
        self.assertIn('TERMUX_NDK_VERSION="30"', conf)
        self.assertIn('TERMUX_HOST_LLVM_MAJOR_VERSION="21"', conf)
        text = self.read("build.yml")
        self.assertIn("scripts/toolchain-id.sh", text)
        self.assertIn("ci/toolchain.conf", text)
        self.assertIn("TERMUX_DOCKER_RUN_EXTRA_ARGS", text)
        # Cada build fuente la identidad (exporta TERMUX_BUILDER_IMAGE_NAME).
        self.assertGreaterEqual(text.count(". \"$GITHUB_WORKSPACE/ci/toolchain.conf\""), 4)

    def test_cache_keys_por_receta_sin_packages_glob(self):
        text = self.read("build.yml")
        keys = [line.strip() for line in text.splitlines()
                if line.strip().startswith("key: termux-build-")]
        self.assertEqual(len(keys), 3)
        for key in keys:
            self.assertNotIn("hashFiles('packages/**')", key)
            self.assertIn("steps.toolchain.outputs.id", key)
            self.assertRegex(key, r"hashFiles\('packages/(libgc|libblake3|nix)/\*\*'\)")
        # La cache de descargas usa clave amplia segura con restore-keys.
        self.assertNotIn("hashFiles('packages/**')", text)
        self.assertIn("key: termux-download-${{ matrix.arch }}-${{ steps.toolchain.outputs.id }}",
                      text)
        self.assertIn("restore-keys: termux-download-${{ matrix.arch }}-", text)

    def test_toolchain_id_script(self):
        proc = subprocess.run(
            ["bash", str(ROOT / "scripts" / "toolchain-id.sh")],
            capture_output=True, text=True, cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        value = proc.stdout.strip()
        rev = (ROOT / "ci" / "termux-packages.rev").read_text().strip()
        self.assertIn(rev[:12], value)
        self.assertIn("ndk30", value)
        self.assertIn("llvm21", value)

    def test_cache_workflow_solo_manual(self):
        text = self.read("cache.yml")
        self.assertNotRegex(text, r"(?m)^  push:")
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("- 'scripts/build-cache.sh'", text)

    def test_catalog_workflow_plan_y_tests(self):
        text = self.read("catalog.yml")
        self.assertIn("tests.test_ci_plan", text)
        self.assertIn("allow_catalog_build", text)
        self.assertIn("needs.validate.outputs.allow_catalog_build == 'true'", text)
        self.assertIn("scripts/ci-plan.py", text)
        # La publicación del Release del catálogo no puede ejecutarse en push
        # ni pull_request: solo dispatch explícito o schedule.
        import yaml
        wf = yaml.safe_load(text)
        release_if = wf["jobs"]["release"]["if"]
        self.assertIn("github.event_name == 'workflow_dispatch'", release_if)
        self.assertIn("github.event_name == 'schedule'", release_if)
        self.assertIn("needs.catalog.result != 'skipped'", release_if)

    def test_flake_eval_workflow_usa_plan(self):
        text = self.read("flake-eval.yml")
        self.assertIn("scripts/ci-plan.py", text)
        self.assertIn("fromJSON(needs.plan.outputs.matrix)", text)
        self.assertIn("matrix.arch", text)

    def test_flake_eval_cablea_scripts_nuevos_condicionados(self):
        text = self.read("flake-eval.yml")
        for script in ("ci/flake-commands.sh", "ci/flake-remote.sh",
                       "ci/s2-canaries.sh", "ci/cli-compat.sh"):
            self.assertIn(script, text)
            self.assertIn(f"[ ! -f {script} ]", text)
        self.assertIn('bash ci/flake-commands.sh "$RUNNER_TEMP/termux-flake"',
                      text)
        self.assertIn('--out "$RUNNER_TEMP/s2-canaries-$ARCH.json"', text)
        self.assertIn("--arch \"$ARCH\"", text)
        self.assertIn("--catalog-url \"$PAGES_URL/cache/$ARCH\"", text)
        self.assertIn("tests.test_cli_compat", text)
        self.assertIn("tests.test_classify_autonomy", text)

    def test_android_emulator_modo_s2_y_push_scripts(self):
        text = self.read("android-emulator.yml")
        self.assertIn("options: [smoke, seccomp, full, bench, m15, uxmigration, s2, s2m22, m22decl, m22bench, remote, canaries, repofull, m21migration, freshp0, p0migrate]", text)
        self.assertIn("inputs.mode == 'remote'", text)
        self.assertIn("files/home/android-m16.sh", text)
        self.assertIn("m16.log", text)
        self.assertIn('inputs.mode == \'s2\'', text)
        self.assertIn("ci/android-s2.sh", text)
        self.assertIn("for f in ci/android-*.sh ci/s2-*.sh", text)
        self.assertIn("files/home/scripts", text)
        self.assertIn("scripts/classify-autonomy.py scripts/s2-adapt.py", text)
        self.assertIn("s2.log", text)
        # El bootstrap previo solo para smoke/seccomp (no para full/bench/m15/s2).
        self.assertIn("inputs.mode == 'smoke' || inputs.mode == 'seccomp'", text)
        self.assertNotIn("inputs.mode != 'full'", text)

    def test_android_emulator_page_size_16k_fail_closed(self):
        text = self.read("android-emulator.yml")
        self.assertIn("page_size:", text)
        self.assertIn("options: [4k, 16k]", text)
        self.assertIn("google_apis_ps16k", text)
        self.assertIn("page_size=16k requiere api_level >= 35", text)
        self.assertIn("PAGE_SIZE_BYTES=16384", text)
        self.assertIn("PAGE_SIZE_BYTES=4096", text)
        self.assertIn("Verify AVD page size (fail-closed)", text)
        self.assertIn("getconf PAGE_SIZE", text)
        self.assertIn("android-pagesize.sh", text)
        self.assertIn("EXPECTED_PAGE_SIZE=${PAGE_SIZE_BYTES}", text)
        self.assertIn("pagesize.log", text)
        # La imagen elige la variante 16 KB; no se fuerza un flag inventado.
        self.assertNotIn("-page-size", text)
        # El input por defecto sigue siendo 4k/API 33 y no cambia el AVD base.
        self.assertIn("default: '33'", text)
        self.assertIn("default: 4k", text)
        # Fallback 16 KiB si la APK oficial de Termux no carga en 16 KiB:
        # extrae el bootstrap bajo run-as y salta la preparación con pkg.
        self.assertIn("ci/termux-16k-extract.sh", text)
        self.assertIn("termux_install.outputs.manual", text)
        self.assertIn("termux-16k-upstream.log", text)
        self.assertIn("bootstrap-device.tar.gz", text)
        self.assertIn('run-as com.termux mkdir -p files/home', text)
        self.assertIn("find \"$RUNNER_TEMP/bootfix\" -type d -exec chmod u+rwx", text)
        self.assertIn("SMOKE_LOCAL_ONLY=1", text)
        self.assertIn("TERMUX_MANUAL", text)
        script = (ROOT / "ci" / "termux-16k-extract.sh").read_text()
        self.assertIn("/system/bin/tar -xzf", script)
        self.assertIn("bootstrap-device.tar.gz", script)
        self.assertIn("test -x usr/bin/bash", script)
        smoke = (ROOT / "ci" / "android-smoke.sh").read_text()
        self.assertIn("SMOKE_LOCAL_ONLY", smoke)
        self.assertIn("nix eval local", smoke)

    def test_android_m16_remote_script_estatico(self):
        script = (ROOT / "ci" / "android-m16.sh").read_text()
        for needle in (
            "termux-multiarch",
            "latest.json",
            "termux-multiarch.tar.gz",
            "tarball+${AGG_BASE}/termux-multiarch.tar.gz",
            "nix flake metadata",
            "nix flake show --all-systems",
            "nix flake lock",
            "flake-x86_64-",
            "flake-aarch64-",
            "Hello, world!",
            "nix store verify --sigs-needed 1",
        ):
            self.assertIn(needle, script)
        proc = subprocess.run(["bash", "-n", str(ROOT / "ci" / "android-m16.sh")],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_lint_sintaxis_ci_y_scripts_nuevos(self):
        text = self.read("lint.yml")
        self.assertIn("for script in ci/*.sh", text)
        self.assertIn("for script in s2/*.sh", text)
        self.assertIn("dev/device-validate-m13.sh", text)
        self.assertIn("python3 -m py_compile scripts/*.py", text)
        self.assertIn("for script in dev/*.py", text)
        self.assertIn("python3 -m py_compile tests/*.py", text)
        self.assertIn("for script in s2/*.py", text)


if __name__ == "__main__":
    unittest.main()
