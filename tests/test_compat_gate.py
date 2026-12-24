#!/usr/bin/env python3
"""Gate rápido de compatibilidad: metadata, wrappers, parsers, apps y activación."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
GATE = ROOT / "scripts" / "compat-gate.py"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location("gen_flake_gate", GEN_FLAKE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pkg(pname, deps=()):
    return {
        "pname": pname, "version": "1.0", "arch": "aarch64",
        "system": "aarch64-android",
        "url": f"https://example.invalid/{pname}.deb",
        "sha256": "0" * 64, "depends": list(deps),
        "description": pname, "homepage": "",
    }


class CompatGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_gen_flake()

    def _fixture(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        pkgs = {
            "vim": pkg("vim"),
            "neovim": pkg("neovim", ["luajit", "libc++"]),
            "luajit": pkg("luajit"),
            "libc++": pkg("libc++"),
            "openssl": pkg("openssl"),
            "openssl-tool": pkg("openssl-tool", ["openssl"]),
        }
        pj = base / "packages.json"
        pj.write_text(json.dumps(pkgs))
        flake = base / "flake"
        self.mod.generate(pj, "aarch64", None, flake, None)
        store = base / "store"
        store.mkdir()
        catalog = json.loads((flake / "catalog.json").read_text())
        for entry in catalog["packages"].values():
            name = Path(entry["outPath"]).name
            if entry["pname"] == "openssl-tool":
                (store / name / "bin").mkdir(parents=True)
                (store / name / "bin/openssl").write_text("#!/bin/sh\n")
                (store / name / "bin/openssl").chmod(0o755)
            elif entry["pname"] == "vim":
                (store / name / "libexec/vim").mkdir(parents=True)
                (store / name / "libexec/vim/vim").write_text("vim\n")
            elif entry["pname"] == "neovim":
                (store / name / "libexec/nvim").mkdir(parents=True)
                (store / name / "libexec/nvim/nvim").write_text("nvim\n")
                (store / name / "bin").mkdir(parents=True)
                (store / name / "bin/nvim").write_text("#!/bin/sh\n")
        # Librería del cierre y wrapper reparado de vim/neovim simulados.
        libdir = store / "libs" / "lib"
        libdir.mkdir(parents=True)
        luajit_dir = store / "luajit" / "lib"
        luajit_dir.mkdir(parents=True)
        (luajit_dir / "libluajit.so").write_text("luajit\n")
        vim_rep = store / ("v" * 32 + "-termux-vim-1.0-aarch64-termux-repair")
        (vim_rep / "bin").mkdir(parents=True)
        (vim_rep / "lib").mkdir(parents=True)
        (vim_rep / "libexec/vim").mkdir(parents=True)
        (vim_rep / "libexec/vim/vim").write_text("vim-real\n")
        (vim_rep / "bin/vim").write_text(
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            f'export LD_LIBRARY_PATH="{vim_rep}/lib:{libdir}${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"\n'
            f'exec -a "${{0##*/}}" "{vim_rep}/libexec/vim/vim" "$@"\n')
        (vim_rep / "bin/vim").chmod(0o755)
        nv_rep = store / ("n" * 32 + "-termux-neovim-1.0-aarch64-termux-repair")
        (nv_rep / "bin").mkdir(parents=True)
        (nv_rep / "lib").mkdir(parents=True)
        (nv_rep / "libexec/nvim").mkdir(parents=True)
        (nv_rep / "libexec/nvim/nvim").write_text("nvim-real\n")
        rt = nv_rep / "share/nvim/runtime"
        (rt / "parser").mkdir(parents=True)
        parser_c = store / "c-parser.so"
        parser_l = store / "lua-parser.so"
        parser_c.write_text("c\n")
        parser_l.write_text("lua\n")
        (rt / "parser/c.so").symlink_to(parser_c)
        (rt / "parser/lua.so").symlink_to(parser_l)
        lua_c = nv_rep / "share/nvim/termux-lua/lib/lua/5.1"
        lua_l = nv_rep / "share/nvim/termux-lua/share/lua/5.1"
        lua_c.mkdir(parents=True)
        lua_l.mkdir(parents=True)
        (lua_c / "lpeg.so").write_text("lpeg\n")
        (nv_rep / "bin/nvim").write_text(
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            f'export LD_LIBRARY_PATH="{nv_rep}/lib:{libdir}${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"\n'
            f'export LD_PRELOAD="{luajit_dir}/libluajit.so${{LD_PRELOAD:+:$LD_PRELOAD}}"\n'
            f'export VIMRUNTIME="{rt}"\n'
            f'export LUA_PATH="{lua_l}/?.lua:{lua_l}/?/init.lua"\n'
            f'export LUA_PATH_5_1="$LUA_PATH"\n'
            f'export LUA_CPATH="{lua_c}/?.so"\n'
            f'export LUA_CPATH_5_1="$LUA_CPATH"\n'
            f'exec -a "${{0##*/}}" "{nv_rep}/libexec/nvim/nvim" "$@"\n')
        (nv_rep / "bin/nvim").chmod(0o755)
        prefix = base / "prefix"
        for d in ("bin", "etc/nix", "nix", "var"):
            (prefix / d).mkdir(parents=True, exist_ok=True)
        (prefix / "bin/pkg").write_text("#!/bin/sh\n")
        return base, flake, store, prefix, vim_rep, nv_rep

    def _run_gate(self, base, flake, store, prefix, vim_rep, nv_rep,
                  catalog=None):
        cmd = [
            sys.executable, str(GATE),
            "--catalog", str(catalog or (flake / "catalog.json")),
            "--store", str(store),
            "--prefix", str(prefix),
            "--vim-repair", str(vim_rep),
            "--neovim-repair", str(nv_rep),
            "--engine", str(ROOT / "scripts/termux-nix-activate"),
            "--termux-nix-script", str(ROOT / "scripts/termux-nix"),
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_gate_pasa_con_fixture_completo(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("compat-gate: OK", r.stdout)
        for name in ("catalog_apps", "editors_metadata", "editors_wrappers",
                     "pkg_protection", "activation"):
            self.assertIn(f"PASS {name}", r.stdout)

    def test_gate_detecta_app_mapping_invalido(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        catalog = json.loads((flake / "catalog.json").read_text())
        catalog["packages"]["openssl-tool"]["meta"]["mainProgramPath"] = "bin/no-existe"
        bad = base / "catalog-bad.json"
        bad.write_text(json.dumps(catalog))
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep,
                           catalog=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL catalog_apps", r.stdout)

    def test_gate_detecta_wrapper_con_preload_roto(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        wrapper = nv_rep / "bin/nvim"
        wrapper.write_text(
            wrapper.read_text().replace("libluajit.so", "no-existe.so"))
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL editors_wrappers", r.stdout)


if __name__ == "__main__":
    unittest.main()
