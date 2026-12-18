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
            TP / "recipes" / "meson.nix",
            TP / "templates" / "default" / "flake.nix",
            TP / "templates" / "cxx" / "flake.nix",
            TP / "templates" / "autotools" / "flake.nix",
            TP / "templates" / "autotools" / "configure.ac",
            TP / "templates" / "autotools" / "Makefile.am",
            TP / "templates" / "cmake" / "flake.nix",
            TP / "templates" / "cmake" / "CMakeLists.txt",
            TP / "templates" / "meson" / "flake.nix",
            TP / "templates" / "meson" / "meson.build",
            TP / "templates" / "python" / "flake.nix",
            TP / "templates" / "python" / "tp_python.py",
            TP / "examples" / "hello-flake" / "flake.nix",
            SMOKE,
            BUNDLE,
            ROOT / "scripts" / "termuxpkgs-hash.py",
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
            "toolchain", "buildPythonApplication", "recipes",
        ):
            self.assertIn(symbol, text)
        # La derivación debe ser nativa y usar el bash del catálogo.
        self.assertIn("derivation drvArgs", text)
        self.assertIn("overrideAttrs", text)
        self.assertIn("dontUnpack", text)
        self.assertIn("passthru", text)
        self.assertIn("fakeHash", (TP / "lib.nix").read_text())

    def test_toolchain_declarativo_y_contexto(self):
        text = (TP / "default.nix").read_text()
        # Derivaciones reales del toolchain: sysroot fusionado, resource-dir y
        # wrappers de clang. Sin preparar directorios en $HOME ni consultar el
        # store al evaluar.
        for token in (
            "mkToolchainDerivation",
            "toolchainSysroot",
            "toolchainResource",
            "toolchainCcWrapper",
            "toolchainFlagsList",
            "--sysroot=",
            "-resource-dir=",
            "-fuse-ld=lld",
            "-fno-termux-rpath",
            "TERMUXPKGS_SYSROOT",
            "TERMUXPKGS_RESOURCE_DIR",
            "outPathOf toolchainSysroot",
            "outPathOf toolchainResource",
            "PATH = coreutilsBin;",
            "exec \"${clangOut}/bin/clang\"",
            "exec \"${clangOut}/bin/clang++\"",
        ):
            self.assertIn(token, text, f"default.nix no contiene {token!r}")
        # Propagación de contexto: outPathOf devuelve p.outPath (con contexto),
        # no se descarta con unsafeDiscardStringContext ni se usa toString de
        # attrsets; las rutas de path se interpolan (copia al store + contexto).
        self.assertNotIn("unsafeDiscardStringContext", text)
        self.assertNotIn("unsafeDiscardOutputDependency", text)
        self.assertIn("then p.outPath", text)
        self.assertIn('else if builtins.isPath v then "${v}"', text)
        self.assertNotIn("builtins.isPath v then builtins.toString v", text)
        self.assertIn("outPath = outPathWithContext", (ROOT / "scripts" / "gen-flake.py").read_text())
        # El cierre del toolchain queda como inputDrv vía LD_LIBRARY_PATH y env.
        self.assertIn("LD_LIBRARY_PATH = ldLibraryPath;", text)
        self.assertIn("toolchain = {", text)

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
        # configurePhase detecta configure, CMake y Meson; build/install usan
        # cmake --build/--install, ninja/meson compile/install; sin /bin/sh.
        for token in (
            "cmake -S . -B",
            "cmake --build",
            "cmake --install",
            "meson setup",
            "meson compile",
            "meson install",
            "ninja -C",
            "CMakeLists.txt",
            "meson.build",
        ):
            self.assertIn(token, text, f"setup.sh no contiene {token!r}")
        self.assertNotIn('SHELL="${make_shell:-/bin/sh}"', text)

    def test_patch_shebangs_resuelve_env_generico(self):
        text = (TP / "setup.sh").read_text()
        self.assertIn("/usr/bin/env|/bin/env", text)
        self.assertIn('command -v "$name"', text)
        self.assertIn('case "$name" in', text)
        self.assertIn("sin intérprete resoluble", text)
        self.assertIn("patchShebangs()", text)

    def test_eval_smoke_referenciado_en_flake_eval(self):
        text = FLAKE_EVAL.read_text()
        self.assertIn("termuxpkgs/tests/eval-smoke.sh", text)
        smoke = SMOKE.read_text()
        self.assertIn("--impure", smoke)
        self.assertIn("--expr", smoke)
        self.assertIn("drvPath", smoke)
        self.assertIn("fetchurl", smoke)
        self.assertIn("falla", smoke)
        for token in (
            "builtins.hasContext",
            "builtins.getContext",
            "probeContext",
            "probeMetaNoContext",
            "depDrvPath",
            "nix derivation show",
            "inputs.drvs",
            "nix build hello reutiliza el outPath publicado",
            "sin ningún .deb en el store",
            "-name '*.deb'",
        ):
            self.assertIn(token, smoke, f"eval-smoke.sh no contiene {token!r}")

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
            self.assertTrue((copied / "recipes" / "meson.nix").is_file())
            self.assertTrue((copied / "templates" / "default" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "autotools" / "configure.ac").is_file())
            self.assertTrue((copied / "templates" / "cmake" / "CMakeLists.txt").is_file())
            self.assertTrue((copied / "templates" / "meson" / "meson.build").is_file())
            self.assertTrue((copied / "templates" / "python" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "python" / "tp_python.py").is_file())
            self.assertTrue((copied / "examples" / "hello-flake" / "flake.nix").is_file())
            self.assertTrue((copied / "examples" / "hello-flake" / "hello.c").is_file())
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

    def test_android_m15_flujo_publicado_y_proyectos_reales(self):
        text = CI_M15.read_text()
        self.assertIn("RESULTADO: FAILS=%s", text)
        self.assertIn("catalog.json", text)
        for root in ("clang", "binutils", "make", "pkg-config", "patchelf"):
            self.assertIn(f'"{root}"', text)
        for pkg in ("ndk-sysroot", "libcompiler-rt", "libc++", "lld", "llvm"):
            self.assertIn(f'"{pkg}"', text)
        # Flujo exclusivamente desde el flake publicado por tarball+https.
        self.assertIn("tarball+https", text)
        self.assertIn("termux-flake.tar.gz", text)
        self.assertIn("M15_EXPECT_TERMUXPKGS_SHA256", text)
        self.assertIn("lib.termuxpkgsBundle", text)
        self.assertIn("termuxpkgs.sha256", text)
        self.assertIn("pkg update", text)
        self.assertIn("nix flake metadata", text)
        self.assertIn("nix flake show --all-systems", text)
        self.assertIn("nix flake check del flake publicado", text)
        self.assertIn("nix run", text)
        self.assertIn("nix flake init", text)
        self.assertIn("nix flake lock", text)
        self.assertIn("nix build --no-link --print-out-paths", text)
        self.assertIn("nix develop", text)
        self.assertIn("nix print-dev-env --json", text)
        self.assertIn("store_manifest", text)
        self.assertIn("reutilización del store", text)
        self.assertIn("downloading|copying path", text)
        self.assertIn("cmp -s", text)
        self.assertIn("require-sigs", text)
        self.assertIn("store inicial sin toolchain", text)
        self.assertIn("env -u LD_LIBRARY_PATH", text)
        self.assertIn('magic" = "7f454c46"', text)
        self.assertIn("TERMUXPKGS_SYSROOT", text)
        self.assertIn("print-dev-env", text)
        # Plantillas reales publicadas: default, cxx, autotools, cmake, meson,
        # python.
        for tpl in ("default", "cxx", "autotools", "cmake", "meson", "python"):
            self.assertIn(f"build_template {tpl} ", text, f"CI M15 no valida {tpl}")
        self.assertIn("autoreconf -fi", text)
        self.assertIn("wrapper por symlink", text)
        default_text = (TP / "default.nix").read_text()
        self.assertIn("readlink --", default_text)
        self.assertIn("''${script%/*}", default_text)
        self.assertIn("''${bin_dir%/*}", default_text)
        self.assertIn("templates/python/flake.nix", text)
        self.assertIn("termuxpkgs-c-ok", text)
        self.assertIn("termuxpkgs-cxx-ok", text)
        self.assertIn("termuxpkgs-configure-ok", text)
        self.assertIn("termuxpkgs-cmake-ok", text)
        self.assertIn("termuxpkgs-meson-ok", text)
        self.assertIn("termuxpkgs-python-ok", text)
        self.assertIn("libtpmsg.so", text)
        self.assertIn("recipes.meson", text)
        self.assertIn("SKIP", text)
        # Sin copia local de nix/termuxpkgs del repo ni prefetch/curl manual,
        # ni flags de sysroot/resource en $HOME.
        self.assertNotIn("android-m15-termuxpkgs", text)
        self.assertNotIn("android-m15-termuxpkgs", CI_M15.read_text())
        self.assertNotIn("curl ", text)
        self.assertNotIn("local_cache", text)
        self.assertNotIn("file://", text)
        self.assertNotIn("--sysroot", text)
        self.assertNotIn("-resource-dir", text)
        self.assertNotIn("-fno-termux-rpath", text)
        self.assertNotIn("android-m15-sysroot", text)
        self.assertNotIn("android-m15-resource", text)
        # El workflow ya no empuja ninguna copia de nix/termuxpkgs al AVD y
        # pasa el hash esperado del commit al runner.
        wf = (ROOT / ".github" / "workflows" / "android-emulator.yml").read_text()
        self.assertNotIn("adb push nix/termuxpkgs", wf)
        self.assertNotIn("android-m15-termuxpkgs", wf)
        self.assertIn("M15_EXPECT_TERMUXPKGS_SHA256", wf)
        self.assertIn("scripts/termuxpkgs-hash.py", wf)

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

    def test_ci_m15_verifica_runpath_dinamico_y_fallback(self):
        text = CI_M15.read_text()
        self.assertIn('DT_RPATH, DT_RUNPATH', text)
        self.assertIn('RUNPATH/RPATH no permitido', text)
        self.assertIn('flake publicado', text)
        self.assertNotIn('catalog.json sin campo deps', text)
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
        self.assertEqual(
            text,
            (TP / "templates" / "default" / "flake.nix").read_text(),
            "examples/hello-flake y templates/default deben corresponder",
        )

    def test_build_python_application_y_receta_meson(self):
        text = (TP / "default.nix").read_text()
        for token in (
            "buildPythonApplication = args:",
            "pythonPkg",
            "pythonBin",
            "entryPoint",
            "PYTHONPATH",
            "recipes = {",
            "meson = callPackage ./recipes/meson.nix",
            "./templates/default",
            "./templates/autotools",
            "./templates/cmake",
            "./templates/meson",
            "./templates/python",
        ):
            self.assertIn(token, text, f"default.nix no contiene {token!r}")
        recipe = (TP / "recipes" / "meson.nix").read_text()
        self.assertIn("buildPythonApplication", recipe)
        self.assertIn("fetchurl", recipe)
        self.assertIn("version = \"1.12.1\"", recipe)
        self.assertIn("https://files.pythonhosted.org/", recipe)
        self.assertRegex(recipe, r'sha256 = "[0-9a-f]{64}"')
        self.assertNotIn("fakeSha256", recipe)
        self.assertNotIn("fakeHash", recipe)
        self.assertIn('entryPoint = "meson.py"', recipe)

    def test_templates_publicadas_consumen_flake_publicado(self):
        for name in ("default", "cxx", "autotools", "cmake", "meson", "python"):
            text = (TP / "templates" / name / "flake.nix").read_text()
            self.assertIn("termux.lib.termuxpkgs", text, name)
            self.assertIn('inputs.termux.url = "path:', text, name)
            self.assertIn("/data/data/com.termux/files/usr/nix/etc/termux-flake", text, name)
            self.assertNotIn("termuxpkgs = {", text, name)
            self.assertNotIn("glibc", text.lower(), name)
            self.assertNotIn("nixpkgs", text, name)
            self.assertNotIn(".deb", text, name)
        self.assertIn("autoreconf -fi",
                      (TP / "templates" / "autotools" / "flake.nix").read_text())
        self.assertIn("libandroid-utimes",
                      (TP / "templates" / "autotools" / "flake.nix").read_text())
        self.assertIn("catalog.cmake",
                      (TP / "templates" / "cmake" / "flake.nix").read_text())
        self.assertIn("tp.recipes.meson",
                      (TP / "templates" / "meson" / "flake.nix").read_text())
        self.assertIn("buildPythonApplication",
                      (TP / "templates" / "python" / "flake.nix").read_text())

    def test_hash_termuxpkgs_reproducible(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts" / "termuxpkgs-hash.py"),
             str(TP)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        digest = result.stdout.strip()
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        again = subprocess.run(
            ["python3", str(ROOT / "scripts" / "termuxpkgs-hash.py")],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(again.stdout.strip(), digest)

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
