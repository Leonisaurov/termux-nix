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
            TP / "templates" / "rust" / "flake.nix",
            TP / "templates" / "rust" / "Cargo.toml",
            TP / "templates" / "rust" / "Cargo.lock",
            TP / "templates" / "rust" / ".cargo" / "config.toml",
            TP / "templates" / "rust" / "src" / "main.rs",
            TP / "templates" / "rust" / "vendor" / "cfg-if" / ".cargo-checksum.json",
            TP / "templates" / "go" / "flake.nix",
            TP / "templates" / "go" / "go.mod",
            TP / "templates" / "go" / "go.sum",
            TP / "templates" / "go" / "main.go",
            TP / "templates" / "go" / "vendor" / "modules.txt",
            TP / "templates" / "go" / "vendor" / "github.com" / "google" / "uuid" / "uuid.go",
            TP / "templates" / "node" / "flake.nix",
            TP / "templates" / "node" / "package.json",
            TP / "templates" / "node" / "package-lock.json",
            TP / "templates" / "node" / "index.js",
            TP / "templates" / "node" / "verify.js",
            TP / "templates" / "node" / "vendor" / "ms-2.1.3.tgz.b64",
            TP / "templates" / "java" / "flake.nix",
            TP / "templates" / "java" / "src" / "Main.java",
            TP / "examples" / "hello-flake" / "flake.nix",
            TP / "examples" / "hello-rust" / "flake.nix",
            TP / "examples" / "hello-go" / "flake.nix",
            TP / "examples" / "hello-node" / "flake.nix",
            TP / "examples" / "hello-java" / "flake.nix",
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
        for template in ("rust", "go", "node", "java"):
            self.assertIn(f'./templates/{template}', text)
            self.assertIn(f"hello{template.capitalize()}", text)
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
            # Workaround NixOS/nix#2176: bash -c no debe reemplazarse por la
            # última coreutils (cierra stderr en atexit y Nix manda SIGKILL).
            '"-c" (script + "\\nexit $?")',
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
            self.assertTrue((copied / "templates" / "rust" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "rust" / "Cargo.lock").is_file())
            self.assertTrue((copied / "templates" / "rust" / "vendor" / "cfg-if" / "Cargo.toml").is_file())
            self.assertTrue((copied / "templates" / "go" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "go" / "go.sum").is_file())
            self.assertTrue((copied / "templates" / "go" / "vendor" / "modules.txt").is_file())
            self.assertTrue((copied / "templates" / "node" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "node" / "package-lock.json").is_file())
            self.assertTrue((copied / "templates" / "node" / "vendor" / "ms-2.1.3.tgz.b64").is_file())
            self.assertTrue((copied / "templates" / "java" / "flake.nix").is_file())
            self.assertTrue((copied / "templates" / "java" / "src" / "Main.java").is_file())
            self.assertTrue((copied / "examples" / "hello-flake" / "flake.nix").is_file())
            self.assertTrue((copied / "examples" / "hello-flake" / "hello.c").is_file())
            self.assertTrue((copied / "examples" / "hello-rust" / "flake.nix").is_file())
            self.assertTrue((copied / "examples" / "hello-go" / "flake.nix").is_file())
            self.assertTrue((copied / "examples" / "hello-node" / "flake.nix").is_file())
            self.assertTrue((copied / "examples" / "hello-java" / "flake.nix").is_file())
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

    def test_nps010_roles_de_dependencias_separados(self):
        text = (TP / "default.nix").read_text()
        # PATH de herramientas de build solo con nativeBuildInputs.
        self.assertIn("nativeBuildInputBins = map binPathOf nativeBuildInputs;",
                      text)
        self.assertIn('pathValue = builtins.concatStringsSep ":"',
                      text)
        self.assertIn("([ ccWrapperBin ] ++ [ basePath ] ++ nativeBuildInputBins)",
                      text)
        self.assertNotIn(
            "inputPkgs = buildInputs ++ nativeBuildInputs ++ propagatedBuildInputs",
            text)
        # buildInputs/propagated no aportan binarios a PATH; sí libs de build.
        self.assertIn("buildInputBins = map binPathOf buildInputs;", text)
        self.assertIn(
            "propagatedBuildInputBins = map binPathOf propagatedBuildInputs;",
            text)
        self.assertIn('TERMUXPKGS_NATIVE_BUILD_INPUT_BIN_PATH =', text)
        self.assertIn('TERMUXPKGS_BUILD_INPUT_BIN_PATH =', text)
        self.assertIn('TERMUXPKGS_PROPAGATED_BUILD_INPUT_BIN_PATH =', text)
        for var in (
            "TERMUXPKGS_NATIVE_BUILD_INPUTS",
            "TERMUXPKGS_BUILD_INPUTS",
            "TERMUXPKGS_PROPAGATED_BUILD_INPUTS",
            "TERMUXPKGS_NATIVE_BUILD_INPUT_LIB_PATH",
            "TERMUXPKGS_BUILD_INPUT_LIB_PATH",
            "TERMUXPKGS_PROPAGATED_BUILD_INPUT_LIB_PATH",
        ):
            self.assertIn(var, text)
        # Roles inspeccionables en el resultado y compatibilidad de env clásico.
        self.assertIn("dependencyRoles = {", text)
        self.assertIn("LD_LIBRARY_PATH = ldLibraryPath;", text)
        self.assertIn("buildInputs = coerceEnvValue buildInputs;", text)
        self.assertIn("nativeBuildInputs = coerceEnvValue nativeBuildInputs;", text)
        self.assertIn("propagatedBuildInputs = coerceEnvValue propagatedBuildInputs;",
                      text)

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
        # python, rust, go, node y java.
        for tpl in ("default", "cxx", "autotools", "cmake", "meson", "python",
                    "rust", "go", "node", "java"):
            self.assertIn(f"build_template {tpl} ", text, f"CI M15 no valida {tpl}")
        self.assertIn("autoreconf -fi", text)
        self.assertIn("wrapper por symlink", text)
        default_text = (TP / "default.nix").read_text()
        self.assertIn("readlink --", default_text)
        self.assertIn("''${script%/*}", default_text)
        self.assertIn("''${bin_dir%/*}", default_text)
        self.assertIn("templates/python/flake.nix", text)
        for lang in ("rust", "go", "node", "java"):
            self.assertIn(f"termuxpkgs/templates/{lang}/flake.nix", text)
            self.assertIn(f"templates/{lang}/flake.nix", text)
        for required in (
            "templates/rust/.cargo/config.toml",
            "templates/go/vendor/github.com/google/uuid/uuid.go",
        ):
            self.assertIn(f'"{required}"', text,
                          f"M15 no exige {required} en el snapshot publicado")
        self.assertIn("termuxpkgs-rust-ok", text)
        self.assertIn("termuxpkgs-go-ok", text)
        self.assertIn("termuxpkgs-node-ok", text)
        self.assertIn("termuxpkgs-java-ok", text)
        self.assertIn("openjdk17", text)
        self.assertIn("rust-std-", text)
        self.assertIn("ausente del flake publicado", text)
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

    def test_ci_m15_build_template_diagnostico_sin_log(self):
        text = CI_M15.read_text()
        for token in (
            'out_file="$HOME/android-m15-build-$tpl.out"',
            "timeout -k 15 600 nix build --no-link --print-out-paths",
            "rc=$?",
            'echo "diagnostico nix build $tpl attr=$attr rc=$rc',
            'wc -c < "$log"',
            'wc -c < "$out_file"',
            '--- stderr ($log) ---',
            'cat "$log" 2>&1 || true',
            '--- stdout ($out_file) ---',
            'cat "$out_file" 2>&1 || true',
            "139=SIGSEGV",
            "137=SIGKILL",
        ):
            self.assertIn(token, text, f"build_template sin diagnóstico: {token!r}")
        # El stdout de nix build ya no se captura en una sustitución que lo
        # descarte al fallar; se guarda en archivo y se imprime siempre.
        self.assertNotIn('if out=$(timeout -k 15 600 nix build', text)
        self.assertIn('> "$out_file" 2> "$log"', text)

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
        # La matriz M15 de la rama UX amplía init/develop/Vim/alternatives/
        # reconcile; el presupuesto teórico cabe en el timeout de 3 h del step.
        self.assertLessEqual(sum(timeouts), 10800, timeouts)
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
        for name in ("default", "cxx", "autotools", "cmake", "meson", "python",
                     "rust", "go", "node", "java"):
            text = (TP / "templates" / name / "flake.nix").read_text()
            self.assertIn("termux.lib.termuxpkgs", text, name)
            self.assertIn('inputs.termux.url = "flake:termux";', text, name)
            self.assertIn('inputs.nixpkgs.follows = "termux";', text, name)
            self.assertNotIn("/data/data/com.termux/files/usr/nix/etc/termux-flake",
                             text, name)
            self.assertNotIn("termuxpkgs = {", text, name)
            self.assertNotIn("glibc", text.lower(), name)
            self.assertNotIn("import <nixpkgs>", text, name)
            self.assertNotRegex(text, r'inputs\.nixpkgs\.url\s*=')
            self.assertNotIn(".deb", text, name)
            self.assertIn("outputs = { self, termux, nixpkgs }:", text, name)
        autotools = (TP / "templates" / "autotools" / "flake.nix").read_text()
        self.assertIn("autoreconf -fi", autotools)
        self.assertIn("libandroid-utimes", autotools)
        self.assertIn('builtins.match "/data/.*"', autotools)
        self.assertIn("throw", autotools)
        self.assertIn("catalog.cmake",
                      (TP / "templates" / "cmake" / "flake.nix").read_text())
        self.assertIn("tp.recipes.meson",
                      (TP / "templates" / "meson" / "flake.nix").read_text())
        self.assertIn("buildPythonApplication",
                      (TP / "templates" / "python" / "flake.nix").read_text())
        rust = (TP / "templates" / "rust" / "flake.nix").read_text()
        for token in ("cargo build --release --offline --locked",
                      "--sysroot", "rust-std-", "cfg-if", "libc++"):
            self.assertIn(token, rust)
        go = (TP / "templates" / "go" / "flake.nix").read_text()
        for token in ("go build -trimpath -mod=vendor -o tp-go .",
                      "GOTOOLCHAIN=local", "GOPROXY=off",
                      "CGO_ENABLED=1", "catalog"):
            self.assertIn(token, go)
        self.assertNotIn("export CGO_ENABLED=0", go)
        self.assertIn("export CGO_ENABLED=1", go)
        # Los defaults de shell dentro de ''...'' de Nix deben escaparse.
        self.assertIn("export CGO_CFLAGS=\"''${CGO_CFLAGS:-}", go)
        self.assertNotIn("export CGO_CFLAGS=\"${CGO_CFLAGS:-}", go)
        self.assertIn("CC/cc wrapper", go)
        node = (TP / "templates" / "node" / "flake.nix").read_text()
        for token in ("catalog.nodejs", "node verify.js", "node index.js",
                      "package-lock.json", "NODE_PATH", "LD_LIBRARY_PATH",
                      "c-ares", "libicu", "openssl3", "nodejs.outPath"):
            self.assertIn(token, node)
        java = (TP / "templates" / "java" / "flake.nix").read_text()
        for token in ("openjdk-21", "openjdk-17", "javac", "--create",
                      "JAVA_HOME", "LD_LIBRARY_PATH", "java-${jdkVersion}-openjdk"):
            self.assertIn(token, java)

    def test_examples_lenguajes_sincronizados_con_templates(self):
        pairs = (
            ("hello-rust", "rust"),
            ("hello-go", "go"),
            ("hello-node", "node"),
            ("hello-java", "java"),
        )
        for example, template in pairs:
            ex = TP / "examples" / example
            tpl = TP / "templates" / template
            ex_files = sorted(p.relative_to(ex) for p in ex.rglob("*") if p.is_file())
            tpl_files = sorted(p.relative_to(tpl) for p in tpl.rglob("*") if p.is_file())
            self.assertEqual(ex_files, tpl_files, example)
            for rel in tpl_files:
                self.assertEqual((ex / rel).read_bytes(), (tpl / rel).read_bytes(),
                                 f"{example}/{rel} difiere de templates/{template}")

    def test_dependencias_reales_del_proyecto_fijadas(self):
        import base64
        import hashlib
        import json as json_mod

        # Rust: Cargo.lock fija cfg-if 1.0.5 con checksum y vendor con
        # .cargo-checksum.json; config apunta a vendor; sin red (offline).
        rust = TP / "templates" / "rust"
        lock = (rust / "Cargo.lock").read_text()
        self.assertIn('name = "cfg-if"', lock)
        self.assertIn('version = "1.0.5"', lock)
        self.assertRegex(lock, r'checksum = "[0-9a-f]{64}"')
        cargo = (rust / "Cargo.toml").read_text()
        self.assertIn('cfg-if = "=1.0.5"', cargo)
        cfg_if = rust / "vendor" / "cfg-if"
        self.assertTrue((cfg_if / "Cargo.toml").is_file())
        self.assertTrue((cfg_if / "src" / "lib.rs").is_file())
        checksum = json_mod.loads((cfg_if / ".cargo-checksum.json").read_text())
        self.assertRegex(checksum["package"], r"^[0-9a-f]{64}$")
        self.assertIn("vendored-sources", (rust / ".cargo" / "config.toml").read_text())
        self.assertIn("termuxpkgs-rust-ok", (rust / "src" / "main.rs").read_text())

        # Go: go.mod/go.sum fijan github.com/google/uuid v1.6.0 y vendor/ lo
        # contiene con modules.txt; el binario imprime el marcador esperado.
        go = TP / "templates" / "go"
        self.assertIn("module example.com/termuxpkgs/tp-go",
                      (go / "go.mod").read_text())
        self.assertIn("github.com/google/uuid v1.6.0",
                      (go / "go.mod").read_text())
        gosum = (go / "go.sum").read_text()
        self.assertIn("github.com/google/uuid v1.6.0 h1:", gosum)
        self.assertIn("github.com/google/uuid v1.6.0/go.mod h1:", gosum)
        self.assertIn("github.com/google/uuid",
                      (go / "vendor" / "modules.txt").read_text())
        self.assertTrue((go / "vendor" / "github.com" / "google" / "uuid" / "uuid.go").is_file())
        self.assertIn("termuxpkgs-go-ok", (go / "main.go").read_text())

        # Node: package.json/package-lock.json fijan ms 2.1.3 y el tarball
        # vendorizado coincide exactamente con la integridad del lockfile.
        node = TP / "templates" / "node"
        pkg = json_mod.loads((node / "package.json").read_text())
        self.assertEqual(pkg["dependencies"]["ms"], "2.1.3")
        lockfile = json_mod.loads((node / "package-lock.json").read_text())
        self.assertEqual(lockfile["lockfileVersion"], 3)
        entry = lockfile["packages"]["node_modules/ms"]
        self.assertEqual(entry["version"], "2.1.3")
        self.assertEqual(entry["resolved"],
                         "https://registry.npmjs.org/ms/-/ms-2.1.3.tgz")
        tgz = base64.b64decode(
            (node / "vendor" / "ms-2.1.3.tgz.b64").read_text(encoding="utf-8"))
        self.assertFalse((node / "vendor" / "ms-2.1.3.tgz").exists(),
                         "la plantilla no debe incluir el tarball binario")
        integrity = "sha512-" + base64.b64encode(
            hashlib.sha512(tgz).digest()).decode("ascii")
        self.assertEqual(entry["integrity"], integrity)
        self.assertIn("base64 -d vendor/ms-2.1.3.tgz.b64",
                      (node / "flake.nix").read_text())
        self.assertIn("termuxpkgs-node-ok", (node / "index.js").read_text())
        self.assertIn("package-lock.json", (node / "verify.js").read_text())

        # Java: fuente real con marcador esperado.
        java = TP / "templates" / "java"
        self.assertIn("termuxpkgs-java-ok",
                      (java / "src" / "Main.java").read_text())

    def test_m15_npm_publicado_offline(self):
        text = CI_M15.read_text()
        for needle in (
            'if catalog_has "npm"; then',
            '"$FLAKE_URL#npm"',
            '"$FLAKE_URL#nodejs"',
            '"$npm_out/bin/npm" --version',
            'templates/node/vendor/ms-2.1.3.tgz.b64',
            'install --offline --no-audit --no-fund',
            'npm-ms-ok',
            'ms-2.1.3.tgz',
        ):
            self.assertIn(needle, text)
        self.assertNotIn(
            "npm expuesto en el snapshot pero la plantilla usa la dependencia",
            text,
        )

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
