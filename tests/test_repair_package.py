#!/usr/bin/env python3
"""Tests estáticos del workflow repair-package y de la auditoría de la cache
de reparación, más la ejecución real de repairScript (sin Nix ni red)."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
WORKFLOW = ROOT / ".github" / "workflows" / "repair-package.yml"
PUBLISH_CACHE = ROOT / "scripts" / "publish-cache.sh"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location("gen_flake_repair", GEN_FLAKE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tree_manifest(root: Path):
    entries = []
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        st = path.lstat()
        mode = oct(st.st_mode & 0o777)
        if path.is_symlink():
            entries.append((rel, "l", mode, os.readlink(path)))
        elif path.is_dir():
            entries.append((rel, "d", mode, ""))
        else:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            entries.append((rel, "f", mode, digest))
    return entries


class RepairWorkflowStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")

    def test_estructura_y_entradas(self):
        self.assertTrue(WORKFLOW.is_file())
        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml is not None:
            doc = yaml.safe_load(self.text)
            # PyYAML 1.1 interpreta la clave `on` como boolean True.
            root = doc.get("on", doc.get(True))
            self.assertIn("workflow_dispatch", root)
            inputs = root["workflow_dispatch"]["inputs"]
            self.assertEqual(set(inputs), {"arch", "publish"})
            self.assertEqual(inputs["arch"]["default"], "both")
            self.assertEqual(inputs["arch"]["options"],
                             ["both", "x86_64", "aarch64"])
            # F2/CI-002: publicación nunca por defecto; exige dispatch + true.
            self.assertIs(inputs["publish"]["default"], False)
            self.assertIn(
                "github.event_name == 'workflow_dispatch' && inputs.publish == true",
                self.text)
            self.assertEqual(set(doc["jobs"]), {"validate", "build", "pages"})
            self.assertEqual(doc["jobs"]["build"]["needs"], "validate")
            self.assertEqual(doc["jobs"]["build"]["timeout-minutes"], 90)
            self.assertEqual(doc["jobs"]["build"]["permissions"],
                             {"contents": "write"})
            self.assertEqual(doc["jobs"]["pages"]["needs"], "build")
        self.assertNotIn("\n  push:", self.text)
        self.assertNotIn("verified-s2", self.text)

    def test_run_scripts_son_bash_valido(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML no disponible")
        doc = yaml.safe_load(self.text)
        for job, spec in doc["jobs"].items():
            for step in spec["steps"]:
                if "run" not in step:
                    continue
                # Las expresiones ${{ ... }} no son sintaxis bash; se
                # sustituyen por un placeholder antes de bash -n.
                script = re.sub(r"\$\{\{.*?\}\}", "EXPR", step["run"], flags=re.S)
                proc = subprocess.run(["bash", "-n"], input=script,
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0,
                                 f"{job}/{step.get('name', '?')}: {proc.stderr}")

    def test_validacion_y_runner(self):
        for needle in (
            "workflow_dispatch",
            "repair-package-${{ github.ref }}",
            "publish-${{ matrix.arch }}",
            "bash -n scripts/publish-s2.sh scripts/publish-cache.sh",
            "py_compile scripts/gen-flake.py",
            "tests.test_gen_flake", "tests.test_native_ux",
            "tests.test_s2_packages", "tests.test_repair_package",
            "nix-2.36.0",
            "system = ${ARCH}-android",
            "require-sigs = true",
            "sandbox = false",
            "allow-symlinked-store = true",
            "auto-optimise-store = false",
            "substituters = ${PAGES_URL}/cache/${ARCH}",
            "trusted-public-keys = $(cat keys/cache-public.key)",
            "nix-store --init",
            "realpath", "stat", "touch", "bash", "python3",
            "NIX_STORE_DIR=$PREFIX/nix/store",
        ):
            self.assertIn(needle, self.text)

    def test_doble_build_y_reproducibilidad(self):
        for needle in (
            "nix build --no-link --print-out-paths",
            "--option substitute false", "--option substituters ''",
            "pre_realize_s1_for", "pre-realizar input S1",
            "nix-store --realise",
            "ya existía antes del build 1",
            "ya existía antes del build 2",
            "build 2 limpio", "freshStoreAndState",
            "nix-store -q --references", "nix-store -q --hash",
            "narHash", "NarHash no reproducible",
            "repair-build-report-$ARCH.json",
            "repair-reproducibility-$ARCH.json",
            "repairBuilderExecutedInBothBuilds",
            "s1PreRealizedInEachCleanStore",
            "preExistingOutPathChecked",
            "repairSubstituteDisabled",
            "actions/upload-artifact@v4", "if: always()",
        ):
            self.assertIn(needle, self.text)

    def test_generacion_congelada_publicada_sin_deriva(self):
        # repair-package debe partir de la generación publicada firmada
        # (snapshot + flake + catalog verificados) y usar --reuse-flake-tar,
        # no comparar el índice vivo contra catalog.tsv como si fueran la
        # misma generación. Un inventario reducido (skipped>0) falla.
        for needle in (
            "snapshot-$ARCH.json",
            "snapshot-$ARCH.json.sig",
            "base-flake-$ARCH.tar.gz",
            "base-flake-$ARCH.tar.gz.sig",
            "no coincide con snapshot",
            "--reuse-flake-tar \"$RUNNER_TEMP/base-flake-$ARCH.tar.gz\"",
            "gen-flake omitió",
            "inventario reducido",
        ):
            self.assertIn(needle, self.text)
        # El índice vivo sigue siendo la entrada de packages.json, pero la
        # generación publicada es el respaldo congelado obligatorio.
        self.assertIn("--packages-json \"$RUNNER_TEMP/catalog-meta-$ARCH/packages.json\"",
                      self.text)
        self.assertNotIn("verified-s2", self.text)

    def test_publicacion_repair(self):
        for needle in (
            "repair-cache",
            "Cache de reparación termux-nix",
            "MANIFEST_BASENAME=repair-manifest",
            'CACHE_SOURCE="repair-$ARCH"',
            "NAR_TAG_PREFIX=\"nar-repair-$ARCH\"",
            "S2_TAG=repair-cache",
            "SOURCE_TAG=catalog-cache",
            'PUBLIC_KEY_FILE="$GITHUB_WORKSPACE/keys/cache-public.key"',
            "scripts/publish-s2.sh",
            "nix store sign",
            "nix store verify", "--sigs-needed 1",
            "published-repair",
            "TERMUX_CACHE_SECRET_KEY",
            "TERMUX_CATALOG_METADATA_KEY",
            "build-pages-tree.sh", "actions/deploy-pages",
            "published: ${{ steps.publish-result.outputs.published }}",
        ):
            self.assertIn(needle, self.text)
        self.assertNotIn("git push", self.text)


class PublishCacheAuditStaticTests(unittest.TestCase):
    def test_auditoria_nar_incluye_reparacion(self):
        text = PUBLISH_CACHE.read_text(encoding="utf-8")
        self.assertIn("nar-repair-$ARCH", text)
        self.assertIn(
            'grep -E "^($NAR_TAG_PREFIX|nar-s2-$ARCH|nar-repair-$ARCH)(-[0-9]+)+$"',
            text)


class RepairScriptBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_gen_flake()

    def _repair_script(self) -> str:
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
        self.assertIsNotNone(match, "repairScript no encontrado en flake.nix")
        # Deshace el escape de las cadenas Nix (''${ -> ${).
        return match.group(1).replace("''${", "${")

    def _make_orig(self, orig: Path, prefix: Path, outside: Path) -> None:
        (orig / "libexec" / "vim").mkdir(parents=True)
        (orig / "libexec" / "vim" / "vim").write_text("vim-real\n")
        (orig / "bin").mkdir()
        (orig / "bin" / "rview").symlink_to("vim")
        (orig / "bin" / "rvim").symlink_to("vim")
        (orig / "bin" / "dangling").symlink_to("missing")
        (orig / "bin" / "abs-host").symlink_to("/bin/sh")
        (orig / "bin" / "abs-prefix").symlink_to(prefix / "bin" / "vim")
        (orig / "bin" / "rel-prefix").symlink_to("../../prefix/bin/vim")
        (orig / "bin" / "rel-outside").symlink_to("../../outside.txt")
        (orig / "share" / "doc").mkdir(parents=True)
        (orig / "share" / "doc" / "internal").symlink_to(
            "../../libexec/vim/vim")
        (orig / "share" / "doc" / "escape").symlink_to("../../../outside.txt")
        orig.chmod(0o755)

    def _run(self, script: str, orig: Path, out: Path,
             extra=None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.update({
            "out": str(out),
            "orig": str(orig),
            "main_name": "vim",
            "wrapper_script": (
                "#!/data/data/com.termux/files/usr/bin/bash\n"
                'exec "__TERMUX_REPAIR_OUT__/libexec/vim/vim" "$@"\n'),
            "repair_helper": str(ROOT / "nix" / "termuxpkgs" / "repair-runtime.sh"),
            "closure_paths": "",
            "parser_dir": "",
            "lua_root": "",
            "lua_ver": "",
            "prune_paths": "",
        })
        if extra:
            env.update(extra)
        old_umask = os.umask(0)
        try:
            return subprocess.run(
                ["bash", "-e", "-o", "pipefail", "-c", script],
                env=env, capture_output=True, text=True)
        finally:
            os.umask(old_umask)

    def test_limpia_absolutos_colgantes_y_fuera_de_out(self):
        script = self._repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "prefix"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin" / "vim").write_text("prefix-vim\n")
            outside = base / "outside.txt"
            outside.write_text("fuera\n")
            orig = base / "orig"
            self._make_orig(orig, prefix, outside)
            out = base / "out"
            proc = self._run(script, orig, out)
            self.assertEqual(proc.returncode, 0, proc.stderr)

            # El wrapper principal existe, es ejecutable y apunta a $out.
            wrapper = out / "bin" / "vim"
            self.assertTrue(wrapper.is_file())
            self.assertFalse(wrapper.is_symlink())
            self.assertEqual(wrapper.stat().st_mode & 0o777, 0o755)
            content = wrapper.read_text()
            self.assertIn(str(out), content)
            self.assertNotIn("__TERMUX_REPAIR_OUT__", content)
            # umask 022 aplicada aunque el proceso padre tenga umask 0.
            self.assertEqual(out.stat().st_mode & 0o777, 0o755)

            # alternatives internos resuelven al wrapper nuevo.
            for alias in ("rview", "rvim"):
                link = out / "bin" / alias
                self.assertTrue(link.exists(), alias)
                self.assertEqual(os.path.realpath(link),
                                 os.path.realpath(wrapper))
            self.assertTrue((out / "share" / "doc" / "internal").exists())

            # Absolutos, colgantes y escapes (incluido $PREFIX) eliminados.
            for name in ("dangling", "abs-host", "abs-prefix", "rel-prefix",
                         "rel-outside"):
                self.assertFalse(os.path.lexists(out / "bin" / name), name)
            self.assertFalse(os.path.lexists(out / "share" / "doc" / "escape"))

            # Ningún symlink restante es absoluto, colgante ni escapa de $out.
            for path in out.rglob("*"):
                if not path.is_symlink():
                    continue
                target = os.readlink(path)
                self.assertFalse(os.path.isabs(target), f"{path} -> {target}")
                self.assertTrue(path.exists(), f"colgante {path}")
                resolved = os.path.realpath(path)
                self.assertTrue(
                    resolved == str(out) or resolved.startswith(str(out) + os.sep),
                    f"{path} -> {resolved}")


    def test_neovim_parser_lua_y_enlaces_al_cierre(self):
        script = self._repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = "/data/data/com.termux/files/usr"
            orig = base / "orig"
            (orig / "bin").mkdir(parents=True)
            (orig / "bin" / "nvim").write_text("#!/bin/sh\nexec old\n")
            (orig / "bin" / "dwp").write_text("alias colgante\n")
            (orig / "libexec" / "nvim").mkdir(parents=True)
            (orig / "libexec" / "nvim" / "nvim").write_text("elf-real\n")
            (orig / "lib").mkdir()
            (orig / "lib" / "liblpeg.so").symlink_to(
                prefix + "/lib/liblpeg-5.1.so")
            runtime = orig / "share" / "nvim" / "runtime"
            runtime.mkdir(parents=True)
            (runtime / "parser").symlink_to(prefix + "/lib/tree_sitter")

            cdep = base / "c-dep"
            (cdep / "lib" / "tree_sitter").mkdir(parents=True)
            (cdep / "lib" / "libtree-sitter-c.so.15.0").write_text("c-parser\n")
            (cdep / "lib" / "tree_sitter" / "c.so").symlink_to(
                "../libtree-sitter-c.so.15.0")
            lpeg = base / "lpeg"
            (lpeg / "lib" / "lua" / "5.1").mkdir(parents=True)
            (lpeg / "lib" / "liblpeg-5.1.so").write_text("lpeg-lib\n")
            (lpeg / "lib" / "lua" / "5.1" / "lpeg.so").symlink_to(
                prefix + "/lib/liblpeg-5.1.so")
            (lpeg / "share" / "lua" / "5.1").mkdir(parents=True)
            (lpeg / "share" / "lua" / "5.1" / "re.lua").write_text(
                "return {}\n")

            out = base / "out"
            proc = self._run(
                script, orig, out,
                extra={
                    "main_name": "nvim",
                    "wrapper_script": (
                        "#!/data/data/com.termux/files/usr/bin/bash\n"
                        "export LD_PRELOAD=/x/libluajit.so\n"
                        'exec "__TERMUX_REPAIR_OUT__/libexec/nvim/nvim" "$@"\n'),
                    "closure_paths": f"{cdep} {lpeg}",
                    "parser_dir": "share/nvim/runtime/parser",
                    "lua_root": "share/nvim/termux-lua",
                    "lua_ver": "5.1",
                    "prune_paths": "bin/dwp",
                })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            wrapper = out / "bin" / "nvim"
            self.assertTrue(wrapper.is_file())
            self.assertIn(str(out) + "/libexec/nvim/nvim",
                          wrapper.read_text())
            self.assertNotIn("__TERMUX_REPAIR_OUT__", wrapper.read_text())
            self.assertFalse((out / "bin" / "dwp").exists())
            parser = out / "share" / "nvim" / "runtime" / "parser"
            self.assertTrue(parser.is_dir())
            self.assertFalse(parser.is_symlink())
            cso = parser / "c.so"
            self.assertTrue(cso.is_file())
            self.assertEqual(Path(os.path.realpath(cso)),
                             cdep / "lib" / "libtree-sitter-c.so.15.0")
            lua_c = out / "share" / "nvim" / "termux-lua" / "lib" / "lua" / "5.1" / "lpeg.so"
            lua_l = out / "share" / "nvim" / "termux-lua" / "share" / "lua" / "5.1" / "re.lua"
            self.assertTrue(lua_c.is_file())
            self.assertTrue(lua_l.is_file())
            self.assertEqual(Path(os.path.realpath(lua_c)),
                             lpeg / "lib" / "liblpeg-5.1.so")
            norm = out / "lib" / "liblpeg.so"
            self.assertTrue(norm.is_file())
            self.assertEqual(Path(os.path.realpath(norm)),
                             lpeg / "lib" / "liblpeg-5.1.so")
            for path in out.rglob("*"):
                if path.is_symlink():
                    self.assertFalse(
                        os.path.islink(path) and "lib/tree_sitter" in
                        os.readlink(path), path)
                    self.assertNotIn(prefix, os.readlink(path), path)

    def test_arbol_determinista(self):
        script = self._repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "prefix"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin" / "vim").write_text("prefix-vim\n")
            outside = base / "outside.txt"
            outside.write_text("fuera\n")
            orig = base / "orig"
            self._make_orig(orig, prefix, outside)
            out = base / "out"
            proc = self._run(script, orig, out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            first = tree_manifest(out)
            out.rename(base / "out1")
            proc = self._run(script, orig, out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            second = tree_manifest(out)
            self.assertEqual(first, second)

    def test_filtra_lib_del_cierre_en_wrapper(self):
        script = self._repair_script()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "prefix"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin" / "vim").write_text("prefix-vim\n")
            outside = base / "outside.txt"
            outside.write_text("fuera\n")
            orig = base / "orig"
            self._make_orig(orig, prefix, outside)
            withlib = base / "with-lib"
            (withlib / "lib").mkdir(parents=True)
            nolib = base / "no-lib"
            nolib.mkdir()
            out = base / "out"
            proc = self._run(
                script, orig, out,
                extra={
                    "wrapper_script": (
                        "#!/data/data/com.termux/files/usr/bin/bash\n"
                        'export LD_LIBRARY_PATH="__TERMUX_REPAIR_OUT__/lib'
                        '__TERMUX_REPAIR_LIBS__${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
                        'exec "__TERMUX_REPAIR_OUT__/libexec/vim/vim" "$@"\n'),
                    "closure_paths": f"{withlib} {nolib}",
                })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            content = (out / "bin" / "vim").read_text()
            self.assertNotIn("__TERMUX_REPAIR_LIBS__", content)
            self.assertIn(f"{out}/lib:{withlib}/lib", content)
            self.assertNotIn(f"{nolib}/lib", content)


if __name__ == "__main__":
    unittest.main()
