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
            "neovim": pkg("neovim", ["luajit", "libandroid-spawn"]),
            "luajit": pkg("luajit"),
            "libandroid-spawn": pkg("libandroid-spawn", ["libc++"]),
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
                (store / name / "libexec/vim/vim").chmod(0o755)
            elif entry["pname"] == "neovim":
                (store / name / "libexec/nvim").mkdir(parents=True)
                (store / name / "libexec/nvim/nvim").write_text("nvim\n")
                (store / name / "libexec/nvim/nvim").chmod(0o755)
                (store / name / "bin").mkdir(parents=True)
                (store / name / "bin/nvim").write_text("#!/bin/sh\n")
                (store / name / "bin/nvim").chmod(0o755)
            elif entry["pname"] == "luajit":
                (store / name / "lib").mkdir(parents=True)
                (store / name / "lib/libluajit.so").write_text("luajit\n")
        # Librería del cierre y wrapper reparado de vim/neovim simulados.
        libdir = store / "libs" / "lib"
        libdir.mkdir(parents=True)
        (libdir / "libc++_shared.so").write_text("c++\n")
        luajit_dir = store / Path(
            catalog["packages"]["luajit"]["outPath"]).name / "lib"
        vim_rep = store / ("v" * 32 + "-termux-vim-1.0-aarch64-termux-repair")
        (vim_rep / "bin").mkdir(parents=True)
        (vim_rep / "lib").mkdir(parents=True)
        (vim_rep / "libexec/vim").mkdir(parents=True)
        (vim_rep / "libexec/vim/vim").write_text("vim-real\n")
        (vim_rep / "libexec/vim/vim").chmod(0o755)
        (vim_rep / "bin/vim").write_text(
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            "unset LD_LIBRARY_PATH LD_PRELOAD\n"
            f'export LD_LIBRARY_PATH="{vim_rep}/lib:{libdir}"\n'
            f'exec -a "${{0##*/}}" "{vim_rep}/libexec/vim/vim" "$@"\n')
        (vim_rep / "bin/vim").chmod(0o755)
        nv_rep = store / ("n" * 32 + "-termux-neovim-1.0-aarch64-termux-repair")
        (nv_rep / "bin").mkdir(parents=True)
        (nv_rep / "lib").mkdir(parents=True)
        (nv_rep / "libexec/nvim").mkdir(parents=True)
        (nv_rep / "libexec/nvim/nvim").write_text("nvim-real\n")
        (nv_rep / "libexec/nvim/nvim").chmod(0o755)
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
            "unset LD_LIBRARY_PATH LD_PRELOAD VIMRUNTIME LUA_PATH LUA_CPATH\n"
            f'export LD_LIBRARY_PATH="{nv_rep}/lib:{libdir}"\n'
            f'export LD_PRELOAD="{luajit_dir}/libluajit.so"\n'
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
        # Fuente única sintética del payload de producción.
        payload_scripts = [
            "termux-nix", "termux-nix-activate", "termux-nix-bootstrap",
            "nix-bootstrap-init", "termux-nix-profile-hook",
            "termux-nix-reconcile.py", "termux-nix-migrate-profile.py",
            "termux-nix-maint-compat.py", "termux-nix-closure.py",
            "termux-nix-env.py",
        ]
        (base / "tools-payload.py").write_text(
            "import argparse, shutil\n"
            "from pathlib import Path\n"
            f"PAYLOAD_BIN = {payload_scripts!r}\n"
            "if __name__ == '__main__':\n"
            "    ap = argparse.ArgumentParser()\n"
            "    ap.add_argument('--repo-root', required=True)\n"
            "    ap.add_argument('--out', required=True)\n"
            "    ap.add_argument('--version', required=True)\n"
            "    ap.add_argument('--arch', required=True)\n"
            "    a = ap.parse_args()\n"
            "    out = Path(a.out)\n"
            "    (out / 'nix/bin').mkdir(parents=True, exist_ok=True)\n"
            "    (out / 'nix/etc').mkdir(parents=True, exist_ok=True)\n"
            "    (out / 'nix-support').mkdir(parents=True, exist_ok=True)\n"
            "    for n in PAYLOAD_BIN:\n"
            "        d = out / 'nix/bin' / n\n"
            "        shutil.copy2(Path(a.repo_root) / 'scripts' / n, d)\n"
            "        d.chmod(0o755)\n"
            "    (out / 'nix-support/termux-meta').write_text(\n"
            "        'pkg=termux-nix\\nversion=%s\\narch=%s\\n' % (a.version, a.arch))\n")
        return base, flake, store, prefix, vim_rep, nv_rep

    def _run_gate(self, base, flake, store, prefix, vim_rep, nv_rep,
                  catalog=None, tools_payload=None, termux_nix_script=None):
        cmd = [
            sys.executable, str(GATE),
            "--catalog", str(catalog or (flake / "catalog.json")),
            "--store", str(store),
            "--prefix", str(prefix),
            "--vim-repair", str(vim_rep),
            "--neovim-repair", str(nv_rep),
            "--engine", str(ROOT / "scripts/termux-nix-activate"),
            "--termux-nix-script",
            str(termux_nix_script or (ROOT / "scripts/termux-nix")),
            "--tools-payload",
            str(tools_payload or (base / "tools-payload.py")),
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_gate_pasa_con_fixture_completo(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("compat-gate: OK", r.stdout)
        for name in ("catalog_apps", "editors_metadata", "editors_wrappers",
                     "pkg_protection", "activation", "packaging"):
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

    def test_gate_detecta_override_app_invalido(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        catalog = json.loads((flake / "catalog.json").read_text())
        catalog["appOverrides"]["openssl"]["path"] = "bin/no-existe"
        bad = base / "catalog-override-bad.json"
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

    def test_gate_detecta_parser_colgante(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        (store / "lua-parser.so").unlink()
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL editors_wrappers", r.stdout)
        self.assertIn("parser lua.so", r.stdout)

    def test_gate_detecta_motor_que_omite_delta_y_noop(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        wrapper = base / "engine-falso.sh"
        wrapper.write_text(
            "#!/usr/bin/env bash\n"
            "for a in \"$@\"; do\n"
            "  [ \"$a\" = \"--upgrade-from\" ] && exit 0\n"
            "done\n"
            f"exec bash {ROOT / 'scripts/termux-nix-activate'} \"$@\"\n")
        wrapper.chmod(0o755)
        cmd = [
            sys.executable, str(GATE),
            "--catalog", str(flake / "catalog.json"),
            "--store", str(store),
            "--prefix", str(prefix),
            "--vim-repair", str(vim_rep),
            "--neovim-repair", str(nv_rep),
            "--engine", str(wrapper),
            "--termux-nix-script", str(ROOT / "scripts/termux-nix"),
            "--tools-payload", str(base / "tools-payload.py"),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("FAIL activation", r.stdout)

    def test_gate_detecta_lpeg_ausente(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        (nv_rep / "share/nvim/termux-lua/lib/lua/5.1/lpeg.so").unlink()
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL editors_wrappers", r.stdout)
        self.assertIn("lpeg.so", r.stdout)

    def test_gate_falla_claramente_sin_tools_payload(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep,
                           tools_payload=base / "no-existe.py")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL packaging", r.stdout)
        self.assertIn("falta fuente única", r.stdout)

    def test_gate_detecta_payload_sin_script_requerido(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        tp = base / "tools-payload.py"
        tp.write_text(tp.read_text().replace(
            "'termux-nix-closure.py', ", ""))
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep,
                           tools_payload=tp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL packaging", r.stdout)
        self.assertIn("termux-nix-closure.py", r.stdout)

    def test_gate_detecta_sync_own_tools_obsoleto(self):
        base, flake, store, prefix, vim_rep, nv_rep = self._fixture()
        bad = base / "termux-nix-bad"
        text = (ROOT / "scripts/termux-nix").read_text()
        marker = '        [ -d "$p/nix/bin" ] || continue\n'
        self.assertIn(marker, text)
        text = text.replace(
            marker,
            marker
            + '        cp "$REPO_ROOT/scripts/termux-nix" "$NIX_ROOT/bin/termux-nix"\n',
            1)
        bad.write_text(text)
        r = self._run_gate(base, flake, store, prefix, vim_rep, nv_rep,
                           termux_nix_script=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL packaging", r.stdout)
        self.assertIn("sync_own_tools", r.stdout)


if __name__ == "__main__":
    unittest.main()
