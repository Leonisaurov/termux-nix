#!/usr/bin/env python3
"""Tests estáticos ligeros de la biblioteca termuxpkgs (M15, Python stdlib)."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TP = ROOT / "nix" / "termuxpkgs"
SMOKE = TP / "tests" / "eval-smoke.sh"
BUNDLE = ROOT / "scripts" / "termuxpkgs-bundle.sh"
FLAKE_EVAL = ROOT / "ci" / "flake-eval.sh"
CI_M15 = ROOT / "ci" / "android-m15.sh"
DOC = ROOT / "docs" / "TERMUXPKGS.md"


class TermuxpkgsStaticTests(unittest.TestCase):
    def test_archivos_presentes(self):
        for path in (
            TP / "default.nix",
            TP / "lib.nix",
            TP / "overlays.nix",
            TP / "setup.sh",
            TP / "README.md",
            TP / "examples" / "hello-flake" / "flake.nix",
            SMOKE,
            BUNDLE,
            DOC,
        ):
            self.assertTrue(path.is_file(), f"falta {path.relative_to(ROOT)}")

    def test_sin_import_nixpkgs(self):
        nix_files = sorted(TP.rglob("*.nix"))
        self.assertTrue(nix_files)
        for path in nix_files:
            text = path.read_text()
            self.assertNotIn(
                "import <nixpkgs>", text,
                f"{path.relative_to(ROOT)} importa <nixpkgs>",
            )
            self.assertIsNone(
                re.search(r"\bimport\s+<[^>]*nixpkgs", text),
                f"{path.relative_to(ROOT)} usa import <...>",
            )

    def test_default_nix_expone_api(self):
        text = (TP / "default.nix").read_text()
        for symbol in (
            "lib", "stdenv", "mkDerivation", "mkShell", "fetchurl",
            "fetchzip", "fetchTarball", "callPackage", "callPackages",
            "overlays", "packagesFromDirectory", "mkPackages", "templates",
            "termuxpkgs", "system", "runCommand", "writeShellScriptBin",
        ):
            self.assertIn(symbol, text)
        # La derivación debe ser nativa y usar el bash del catálogo.
        self.assertIn("derivation drvArgs", text)
        self.assertIn("overrideAttrs", text)
        self.assertIn("dontUnpack", text)
        self.assertIn("passthru", text)
        self.assertIn("fakeHash", (TP / "lib.nix").read_text())

    def test_setup_sh_define_fases(self):
        text = (TP / "setup.sh").read_text()
        for fn in (
            "unpackPhase()", "patchPhase()", "configurePhase()",
            "buildPhase()", "installPhase()", "fixupPhase()",
            "runHook()", "patchShebangs()", "genericBuild()",
        ):
            self.assertIn(fn, text)
        self.assertIn("--noprofile", (TP / "default.nix").read_text())
        self.assertIn("pipefail", (TP / "default.nix").read_text())

    def test_eval_smoke_referenciado_en_flake_eval(self):
        text = FLAKE_EVAL.read_text()
        self.assertIn("termuxpkgs/tests/eval-smoke.sh", text)
        smoke = SMOKE.read_text()
        self.assertIn("--impure", smoke)
        self.assertIn("--expr", smoke)
        self.assertIn("drvPath", smoke)
        self.assertIn("fetchurl", smoke)
        self.assertIn("falla", smoke)
        self.assertIn("FLAKE_DIR", smoke)

    def test_bundle_copia_la_biblioteca(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            result = subprocess.run(
                ["bash", str(BUNDLE), str(dest)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            copied = dest / "termuxpkgs"
            self.assertTrue((copied / "default.nix").is_file())
            self.assertTrue((copied / "lib.nix").is_file())
            self.assertTrue((copied / "overlays.nix").is_file())
            self.assertTrue((copied / "setup.sh").is_file())
            self.assertTrue((copied / "README.md").is_file())
            self.assertTrue((copied / "examples" / "hello-flake" / "flake.nix").is_file())
            self.assertTrue((copied / "tests" / "eval-smoke.sh").is_file())
            self.assertEqual(
                (copied / "default.nix").read_text(),
                (TP / "default.nix").read_text(),
            )

    def test_ld_library_path_del_toolchain(self):
        text = (TP / "default.nix").read_text()
        self.assertIn("toolchainRuntimePackages", text)
        self.assertIn("LD_LIBRARY_PATH", text)
        self.assertIn("ldLibraryPath", text)
        self.assertIn("libPathOf", text)
        self.assertIn("runtimeLibPath", text)
        # El cierre de runtime se exporta en el entorno controlado del builder.
        self.assertIn("LD_LIBRARY_PATH = ldLibraryPath;", text)
        for pkg in (
            "libc++", "libllvm", "lld", "llvm", "ndk-sysroot",
            "libcompiler-rt", "libandroid-glob", "libandroid-support",
            "ncurses-ui-libs", "resolv-conf",
        ):
            self.assertIn(f'"{pkg}"', text, f"falta {pkg} en el cierre de runtime")
        self.assertIn("builtins.hasAttr name effectivePkgs", text)
        # Los paquetes del cierre son opcionales; requiredTools sigue aparte.
        self.assertIn("requiredTools", text)

    def test_android_m15_cierre_toolchain_y_build_c(self):
        text = CI_M15.read_text()
        self.assertIn("RESULTADO: FAILS=%s", text)
        # Cierre transitivo desde catalog.json con fallback medido.
        self.assertIn("catalog.json", text)
        for root in ("clang", "binutils", "make", "pkg-config", "patchelf"):
            self.assertIn(f'"{root}"', text)
        for pkg in ("ndk-sysroot", "libcompiler-rt", "libc++", "lld", "llvm"):
            self.assertIn(f'"{pkg}"', text)
        self.assertIn("get(\"deps\"", text)
        self.assertIn("nix build --no-link --print-out-paths", text)
        # Proyecto C real y descubrimiento de sysroot/resource-dir.
        self.assertIn("src/hello.c", text)
        self.assertIn("termuxpkgs-c-ok", text)
        self.assertIn("Makefile", text)
        self.assertIn("--sysroot", text)
        self.assertIn("-resource-dir", text)
        self.assertIn("-fno-termux-rpath", text)
        self.assertIn("path:$proj#native", text)
        self.assertIn("env -u LD_LIBRARY_PATH", text)
        self.assertIn('magic" = "7f454c46"', text)

    def test_bash_syntax(self):
        for script in (TP / "setup.sh", SMOKE, BUNDLE, FLAKE_EVAL, CI_M15):
            result = subprocess.run(
                ["bash", "-n", str(script)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(
                result.returncode, 0,
                f"bash -n falló en {script.relative_to(ROOT)}:\n{result.stderr}",
            )

    def test_setup_define_tmpdir_writable_en_android(self):
        text = (TP / "setup.sh").read_text()
        self.assertIn("TMPDIR", text)
        self.assertIn("Permission denied", text)
        self.assertIn('TMPDIR="${NIX_BUILD_TOP:-$PWD}/.termuxpkgs-tmp"', text)
        # cp -a de un src directorio del store (0555) no debe dejar el cwd RO.
        self.assertIn("chmod -R u+w .", text)
        self.assertIn("--jobserver-style=pipe", text)

    def test_ci_m15_importa_termuxpkgs_del_repositorio(self):
        text = CI_M15.read_text()
        self.assertIn('tp_src="$HOME/android-m15-termuxpkgs"', text)
        self.assertIn('LD_LIBRARY_PATH = ldLibraryPath;', text)
        self.assertIn('cp -r "$tp_src" "$proj/tp"', text)
        self.assertIn('import ./tp/default.nix', text)
        self.assertNotIn('import "${termux}/termuxpkgs/default.nix"', text)
        wf = (ROOT / ".github" / "workflows" / "android-emulator.yml").read_text()
        self.assertIn('adb push nix/termuxpkgs', wf)
        self.assertIn('files/home/android-m15-termuxpkgs', wf)

    def test_ci_m15_verifica_runpath_dinamico_y_fallback(self):
        text = CI_M15.read_text()
        self.assertIn('DT_RPATH, DT_RUNPATH', text)
        self.assertIn('RUNPATH/RPATH no permitido', text)
        self.assertIn('catalog.json sin campo deps', text)
        self.assertIn('termuxpkgs del repositorio', text)
        import re
        timeouts = [int(x) for x in re.findall(
            r'(?<![\w-])timeout (?:-k \d+ )?(\d+)\b', text)]
        self.assertTrue(timeouts, "no se encontraron timeouts en el script")
        self.assertLessEqual(sum(timeouts), 7200, timeouts)
        # incluye los timeouts con -k y no confunde --connect-timeout/--max-time
        self.assertIn(600, timeouts)
        self.assertLessEqual(max(timeouts), 1200)

    def test_example_flake_consume_termux_y_termuxpkgs(self):
        text = (TP / "examples" / "hello-flake" / "flake.nix").read_text()
        self.assertIn("termux", text)
        self.assertIn("termuxpkgs", text)
        self.assertIn("mkDerivation", text)
        self.assertIn("mkShell", text)
        self.assertIn("devShells", text)
        self.assertIn("apps", text)

    def test_nix_parse_si_hay_nix(self):
        nix_inst = shutil.which("nix-instantiate")
        if not nix_inst:
            self.skipTest(
                "nix-instantiate no está instalado localmente; "
                "el parse/eval real se valida en ci/flake-eval.sh con Nix 2.36"
            )
        nix_files = sorted(TP.rglob("*.nix"))
        for path in nix_files:
            result = subprocess.run(
                [nix_inst, "--parse", str(path)],
                capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(
                result.returncode, 0,
                f"nix-instantiate --parse falló en {path.relative_to(ROOT)}:\n"
                f"{result.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
