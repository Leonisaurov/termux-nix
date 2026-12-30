#!/usr/bin/env python3
"""Regresiones de runtime nativo: patchShebangs, fixup ELF y repair-runtime.

Tests ligeros sin Nix ni red. Los ELF se compilan con el gcc del host (se
omiten si no existe) y patchelf se simula con un stub en PATH para comprobar
la política de invocación y el fallo cerrado.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "nix" / "termuxpkgs" / "setup.sh"
REPAIR = ROOT / "nix" / "termuxpkgs" / "repair-runtime.sh"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location("gen_flake_native", GEN_FLAKE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SetupFixupTests(unittest.TestCase):
    def run_fixup(self, out: Path, extra: dict, cwd: Path):
        env = os.environ.copy()
        env.update({
            "out": str(out),
            "termuxpkgs_phases": "fixupPhase",
            "termuxpkgs_outputs": "out",
            "TMPDIR": str(cwd / "tmp"),
            "HOME": str(cwd),
            "dontStrip": "1",
            "dontPatchELF": "1",
        })
        (cwd / "tmp").mkdir(exist_ok=True)
        env.update(extra)
        return subprocess.run(
            ["bash", str(SETUP)],
            env=env, cwd=str(cwd), capture_output=True, text=True)

    def test_patch_shebangs_conserva_argumentos_y_sin_newline(self):
        bash_path = shutil.which("bash")
        self.assertIsNotNone(bash_path)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            (out / "bin" / "sh-e").write_text("#!/bin/sh -e -x\necho ok\n")
            (out / "bin" / "env-bash").write_text(
                "#!/usr/bin/env bash -e\necho ok\n")
            (out / "bin" / "env-s").write_text(
                "#!/usr/bin/env -S bash -e\necho ok\n")
            (out / "bin" / "same-line").write_text("#!/bin/sh")
            (out / "bin" / "crlf").write_bytes(b"#!/bin/sh\r\necho ok\r\n")
            (out / "bin" / "weird & name").write_text(
                "#!/bin/bash -u\necho ok\n")
            for name in ("sh-e", "env-bash", "env-s", "same-line", "crlf",
                         "weird & name"):
                (out / "bin" / name).chmod(0o755)
            proc = self.run_fixup(out, {}, base)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            expect = f"#!{bash_path}"
            self.assertEqual((out / "bin" / "sh-e").read_text().splitlines()[0],
                             f"{expect} -e -x")
            self.assertEqual(
                (out / "bin" / "env-bash").read_text().splitlines()[0],
                f"{expect} -e")
            self.assertEqual(
                (out / "bin" / "env-s").read_text().splitlines()[0],
                f"{expect} -e")
            self.assertEqual(
                (out / "bin" / "same-line").read_text().rstrip("\n"), expect)
            self.assertEqual(
                (out / "bin" / "crlf").read_bytes().split(b"\n", 1)[0],
                expect.encode())
            self.assertEqual(
                (out / "bin" / "weird & name").read_text().splitlines()[0],
                f"{expect} -u")
            self.assertTrue(os.access(out / "bin" / "sh-e", os.X_OK))

    def compile_elfs(self, base: Path):
        gcc = shutil.which("gcc")
        if gcc is None:
            self.skipTest("gcc no disponible para compilar ELF de prueba")
        src = base / "x.c"
        src.write_text("int helper(void){return 42;}\n")
        lib = base / "libfoo.so"
        subprocess.run(
            [gcc, "-g", "-shared", "-fPIC", "-Wl,-soname,libfoo.so",
             "-o", str(lib), str(src)], check=True, capture_output=True)
        app_src = base / "app.c"
        app_src.write_text("int main(void){return 0;}\n")
        app = base / "app"
        subprocess.run(
            [gcc, "-g", "-o", str(app), str(app_src)],
            check=True, capture_output=True)
        return app, lib

    def make_fake_patchelf(self, base: Path, fail_rpath=False) -> Path:
        fake = base / "fakebin"
        fake.mkdir()
        log = base / "patchelf.log"
        stub = fake / "patchelf"
        fail_flag = "1" if fail_rpath else "0"
        stub.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$*" >> "{log}"\n'
            'case "$1" in\n'
            '  --print-interpreter)\n'
            '    case "$2" in *app) exit 0 ;; *) exit 1 ;; esac ;;\n'
            '  --set-rpath)\n'
            f'    [ "{fail_flag}" = 1 ] && exit 1\n'
            '    exit 0 ;;\n'
            '  --set-interpreter) exit 0 ;;\n'
            'esac\n'
            'exit 0\n')
        stub.chmod(0o755)
        return fake

    def test_fixup_falla_por_arquitectura_incorrecta(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, lib = self.compile_elfs(base)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            shutil.copy2(app, out / "bin" / "app")
            proc = self.run_fixup(
                out, {"TERMUXPKGS_SYSTEM": "aarch64-android"}, base)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("arquitectura", proc.stderr)
            self.assertIn("aarch64-android", proc.stderr)

    def test_fixup_acepta_x86_64_y_strip_compartida_sin_ejec(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, lib = self.compile_elfs(base)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            (out / "lib").mkdir()
            shutil.copy2(app, out / "bin" / "app")
            shutil.copy2(lib, out / "lib" / "libfoo.so")
            (out / "lib" / "libfoo.so").chmod(0o644)
            before = subprocess.run(
                ["readelf", "-S", str(out / "lib" / "libfoo.so")],
                capture_output=True, text=True, check=True).stdout
            self.assertIn(".debug_info", before)
            proc = self.run_fixup(
                out,
                {"TERMUXPKGS_SYSTEM": "x86_64-android", "dontStrip": "0"},
                base)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            after = subprocess.run(
                ["readelf", "-S", str(out / "lib" / "libfoo.so")],
                capture_output=True, text=True, check=True).stdout
            self.assertNotIn(".debug_info", after)

    def test_patchelf_por_binario_rpath_compartida_y_fallo_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, lib = self.compile_elfs(base)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            (out / "lib").mkdir()
            shutil.copy2(app, out / "bin" / "app")
            shutil.copy2(lib, out / "lib" / "libfoo.so")
            (out / "lib" / "libfoo.so").chmod(0o644)
            fake = self.make_fake_patchelf(base)
            env = {
                "PATH": f"{fake}:{os.environ['PATH']}",
                "TERMUXPKGS_SYSTEM": "x86_64-android",
                "dontStrip": "1",
                "dontPatchELF": "0",
                "termuxpkgs_rpath": "$ORIGIN/../lib",
                "termuxpkgs_interpreter": "/system/bin/linker64",
            }
            proc = self.run_fixup(out, env, base)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            calls = (base / "patchelf.log").read_text().splitlines()
            rpaths = [c for c in calls if c.startswith("--set-rpath ")]
            inters = [c for c in calls if c.startswith("--set-interpreter ")]
            self.assertTrue(any("libfoo.so" in c for c in rpaths), calls)
            self.assertTrue(any("bin/app" in c for c in rpaths), calls)
            self.assertEqual(len(inters), 1, calls)
            self.assertIn("bin/app", inters[0])

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, _lib = self.compile_elfs(base)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            shutil.copy2(app, out / "bin" / "app")
            fake = self.make_fake_patchelf(base, fail_rpath=True)
            proc = self.run_fixup(out, {
                "PATH": f"{fake}:{os.environ['PATH']}",
                "TERMUXPKGS_SYSTEM": "x86_64-android",
                "dontStrip": "1",
                "dontPatchELF": "0",
                "termuxpkgs_rpath": "$ORIGIN/../lib",
            }, base)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("patchelf --set-rpath falló", proc.stderr)

    def test_rechaza_interprete_glibc(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, _lib = self.compile_elfs(base)
            out = base / "out"
            (out / "bin").mkdir(parents=True)
            shutil.copy2(app, out / "bin" / "app")
            fake = self.make_fake_patchelf(base)
            proc = self.run_fixup(out, {
                "PATH": f"{fake}:{os.environ['PATH']}",
                "TERMUXPKGS_SYSTEM": "x86_64-android",
                "dontStrip": "1",
                "dontPatchELF": "0",
                "termuxpkgs_interpreter": "/lib64/ld-linux-x86-64.so.2",
            }, base)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("no Android/Bionic", proc.stderr)


class RepairContainmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_gen_flake()

    def repair_script(self) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({
                "vim": {
                    "pname": "vim", "version": "9.2", "arch": "x86_64",
                    "system": "x86_64-android",
                    "url": "https://example.invalid/vim.deb",
                    "sha256": "0" * 64, "depends": [],
                    "description": "vim", "homepage": "",
                },
            }))
            self.mod.generate(pj, "x86_64", None, tmp / "flake", None)
            flake = (tmp / "flake" / "flake.nix").read_text(encoding="utf-8")
        match = re.search(r"repairScript = ''\n(.*?)\n      '';", flake, re.S)
        self.assertIsNotNone(match)
        return match.group(1).replace("''${", "${")

    def make_orig(self, orig: Path):
        (orig / "bin").mkdir(parents=True)
        (orig / "bin" / "vim").write_text("#!/bin/sh\necho vim\n")
        orig.chmod(0o755)

    def run_repair(self, script: str, orig: Path, out: Path, extra: dict):
        env = os.environ.copy()
        env.update({
            "out": str(out),
            "orig": str(orig),
            "main_name": "vim",
            "repair_helper": str(REPAIR),
            "wrapper_script": (
                "#!/data/data/com.termux/files/usr/bin/bash\n"
                'exec "__TERMUX_REPAIR_OUT__/bin/vim" "$@"\n'),
            "closure_paths": "",
            "parser_dir": "",
            "lua_root": "",
            "lua_ver": "",
            "prune_paths": "",
        })
        env.update(extra)
        return subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", script],
            env=env, capture_output=True, text=True)

    def test_rechaza_podas_y_rutas_de_parser_lua_que_escapan(self):
        script = self.repair_script()
        for key, value in (
            ("prune_paths", "../outside"),
            ("prune_paths", "bin/../../outside"),
            ("prune_paths", "/tmp/outside"),
            ("parser_dir", "../escape"),
            ("parser_dir", "/tmp/escape"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                orig = base / "orig"
                self.make_orig(orig)
                outside = base / "outside"
                outside.write_text("fuera\n")
                out = base / "out"
                proc = self.run_repair(script, orig, out, {key: value})
                self.assertNotEqual(proc.returncode, 0, (key, value))
                self.assertIn("fuera de $out", proc.stderr)
                self.assertTrue(outside.exists())
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            orig = base / "orig"
            self.make_orig(orig)
            out = base / "out"
            proc = self.run_repair(script, orig, out, {
                "lua_root": "../lua", "lua_ver": "5.1"})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("fuera de $out", proc.stderr)

    def test_enlace_absoluto_lexical_pero_fuera_de_out_se_elimina(self):
        script = self.repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            orig = base / "orig"
            self.make_orig(orig)
            outside = base / "outside.txt"
            outside.write_text("no tocar\n")
            out = base / "out"
            # El string empieza por $out/ pero realpath resuelve fuera.
            (orig / "bin" / "lexical-escape").symlink_to(
                f"{out}/../outside.txt")
            proc = self.run_repair(script, orig, out, {})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse((out / "bin" / "lexical-escape").is_symlink())
            self.assertEqual(outside.read_text(), "no tocar\n")

    def test_parsers_y_lua_no_siguen_symlinks_fuera_del_cierre(self):
        script = self.repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            orig = base / "orig"
            self.make_orig(orig)
            outside = base / "outside.so"
            outside.write_text("fuera\n")
            cdep = base / "cdep"
            (cdep / "lib" / "tree_sitter").mkdir(parents=True)
            (cdep / "lib" / "tree_sitter" / "evil.so").symlink_to(outside)
            lpeg = base / "lpeg"
            (lpeg / "lib" / "lua" / "5.1").mkdir(parents=True)
            (lpeg / "lib" / "lua" / "5.1" / "evil.so").symlink_to(outside)
            (lpeg / "share" / "lua" / "5.1").mkdir(parents=True)
            (lpeg / "share" / "lua" / "5.1" / "ok.lua").write_text(
                "return {}\n")
            out = base / "out"
            proc = self.run_repair(script, orig, out, {
                "closure_paths": f"{cdep} {lpeg}",
                "parser_dir": "share/parser",
                "lua_root": "share/lua-private",
                "lua_ver": "5.1",
            })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(
                (out / "share" / "parser" / "evil.so").exists())
            lua_c = out / "share" / "lua-private" / "lib" / "lua" / "5.1" / "evil.so"
            self.assertFalse(lua_c.exists())
            lua_ok = out / "share" / "lua-private" / "share" / "lua" / "5.1" / "ok.lua"
            self.assertTrue(lua_ok.exists())
            self.assertEqual(Path(os.path.realpath(lua_ok)),
                             lpeg / "share" / "lua" / "5.1" / "ok.lua")
            self.assertIn("fuera del cierre", proc.stderr)


class ValidateDebTests(unittest.TestCase):
    VALIDATE = ROOT / "scripts" / "validate-deb.sh"

    def make_deb(self, base: Path, name: str, payload: Path) -> Path:
        if shutil.which("ar") is None or shutil.which("tar") is None:
            self.skipTest("ar/tar no disponibles para construir .deb de prueba")
        root = base / f"{name}-root"
        root.mkdir()
        subprocess.run(["cp", "-a", str(payload), str(root / "payload")],
                       check=True)
        # El miembro del ar debe llamarse data.tar.* (deb estándar).
        data = base / "data.tar.gz"
        subprocess.run(["tar", "-cf", str(data), "-C", str(root), "."],
                       check=True)
        deb = base / f"{name}.deb"
        subprocess.run(["ar", "rc", str(deb), str(data)],
                       check=True, capture_output=True)
        return deb

    def test_rechaza_elf_glibc_y_arquitectura_incorrecta(self):
        gcc = shutil.which("gcc")
        if gcc is None:
            self.skipTest("gcc no disponible para compilar ELF de prueba")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "v.c"
            src.write_text("int main(void){return 0;}\n")
            elf = base / "v"
            subprocess.run([gcc, "-o", str(elf), str(src)], check=True,
                           capture_output=True)
            deb = self.make_deb(base, "pkg", elf)

            proc = subprocess.run(
                ["bash", str(self.VALIDATE), "--arch", "x86_64", str(deb)],
                capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("PT_INTERP no Android", proc.stdout)
            self.assertIn("dependencia glibc", proc.stdout)
            self.assertIn("alineación LOAD", proc.stdout)
            self.assertNotIn("RESULTADO: PASS", proc.stdout)

            proc_arch = subprocess.run(
                ["bash", str(self.VALIDATE), "--arch", "aarch64", str(deb)],
                capture_output=True, text=True)
            self.assertNotEqual(proc_arch.returncode, 0)
            self.assertIn("ERROR arch", proc_arch.stdout)

    def test_rechaza_deb_sin_elf(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            txt = base / "solo.txt"
            txt.write_text("hola\n")
            deb = self.make_deb(base, "txt", txt)
            proc = subprocess.run(
                ["bash", str(self.VALIDATE), "--arch", "x86_64", str(deb)],
                capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("no se encontró ningún ELF", proc.stderr)


if __name__ == "__main__":
    unittest.main()
