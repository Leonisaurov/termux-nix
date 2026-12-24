#!/usr/bin/env python3
"""Gate ligero de compatibilidad termux-nix.

Comprueba, sin descargar el catálogo ni reconstruir paquetes:
- metadata de reparación de vim/neovim (ejecutable real, preload, Lua, parsers);
- wrappers reparados: ejecutable en store, LD_LIBRARY_PATH/LD_PRELOAD/VIMRUNTIME,
  LUA_PATH/LUA_CPATH y descubrimiento de parsers Tree-sitter del cierre;
- mapeo de apps (openssl -> openssl-tool) y validez de mainProgramPath para
  paquetes cuyo output ya está en el store (metadatos + artefactos cacheados);
- activación incremental/rollback/protección con un fixture temporal pequeño;
- alias `pkg ins` y rutas protegidas (`--protect .../etc/nix`, NIX_ROOT, etc.).

Uso:
  scripts/compat-gate.py --catalog CATALOG.json [--store DIR] [--prefix DIR]
                         [--vim-repair DIR] [--neovim-repair DIR]
                         [--engine FILE] [--termux-nix-script FILE]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PREFIX = Path("/data/data/com.termux/files/usr")
STORE_SUFFIX = "nix/store"
APP_NAMES = ["hello", "ripgrep", "vim", "neovim", "python", "git", "fish",
             "nano", "curl", "7zip", "bash", "coreutils", "openssl"]


class Gate:
    def __init__(self, args):
        self.args = args
        self.errors = []
        self.passed = 0
        self.catalog_path = args.catalog
        self.catalog = json.loads(Path(args.catalog).read_text())
        self.store = Path(args.store)
        self.prefix = Path(args.prefix)

    def check(self, name, errors):
        if errors:
            self.errors.extend(f"{name}: {e}" for e in errors)
            print(f"FAIL {name}: {'; '.join(errors[:4])}")
        else:
            self.passed += 1
            print(f"PASS {name}")

    def local_out(self, out_path):
        """Resuelve un outputPath del catálogo contra el store local/fixture."""
        p = Path(out_path)
        cand = self.store / p.name
        if cand.exists() or cand.is_symlink():
            return cand
        return p

    def packages(self):
        return self.catalog.get("packages") or {}

    def check_catalog_and_apps(self):
        errs = []
        pkgs = self.packages()
        for name in ("vim", "neovim", "openssl", "openssl-tool"):
            if name not in pkgs:
                errs.append(f"falta paquete {name}")
        overrides = self.catalog.get("appOverrides") or {}
        ov = overrides.get("openssl") or {}
        if ov.get("package") != "openssl-tool" or ov.get("path") != "bin/openssl":
            errs.append(f"appOverrides.openssl inválido: {ov!r}")
        if "mainProgram" in (pkgs.get("openssl", {}).get("meta") or {}):
            errs.append("packages.openssl no debe declarar mainProgram")
        tool_meta = pkgs.get("openssl-tool", {}).get("meta") or {}
        if tool_meta.get("mainProgramPath") != "bin/openssl":
            errs.append("openssl-tool sin mainProgramPath bin/openssl")
        # Apps conocidas: el paquete destino debe existir y tener ruta.
        for app in APP_NAMES:
            if app not in pkgs:
                continue
            ov = overrides.get(app) or {}
            target = ov.get("package", app)
            if target not in pkgs:
                errs.append(f"app {app}: paquete destino ausente {target}")
                continue
            meta = pkgs[target].get("meta") or {}
            rel = ov.get("path") or meta.get("mainProgramPath")
            if not rel:
                errs.append(f"app {app}: sin executable path")
                continue
            if ov or app == "openssl":
                out = self.local_out(pkgs[target].get("outPath", ""))
                if out.exists() and not (out / rel).exists():
                    errs.append(f"app {app}: {out}/{rel} no existe")
        # Metadatos mainProgramPath para outputs ya cacheados (sin descargar).
        invalid = []
        for name, entry in pkgs.items():
            if not isinstance(entry, dict):
                continue
            meta = entry.get("meta") or {}
            mp = meta.get("mainProgramPath")
            if not mp:
                continue
            out = self.local_out(entry.get("outPath", ""))
            if not out.exists():
                continue
            if not (out / mp).exists():
                invalid.append(f"{name}->{mp}")
        if invalid:
            errs.append("mainProgramPath inválidos en store: " + ", ".join(invalid[:8]))
        self.check("catalog_apps", errs)

    def check_editors_metadata(self):
        errs = []
        pkgs = self.packages()
        for name, exe in (("vim", "libexec/vim/vim"),
                          ("neovim", "libexec/nvim/nvim")):
            entry = pkgs.get(name)
            if not isinstance(entry, dict):
                errs.append(f"falta {name}")
                continue
            meta = entry.get("meta") or {}
            if not meta.get("symlinkRepair"):
                errs.append(f"{name} sin symlinkRepair")
            rep = meta.get("repair") or {}
            if rep.get("executable") != exe:
                errs.append(f"{name} repair.executable={rep.get('executable')!r}")
            base = self.local_out(entry.get("outPath", ""))
            if base.exists() and not (base / exe).exists():
                errs.append(f"{name}: falta {exe} en output base")
        neovim_rep = ((pkgs.get("neovim") or {}).get("meta") or {}).get("repair") or {}
        if not neovim_rep.get("preloadPackage"):
            errs.append("neovim sin preloadPackage (LuaJIT)")
        if not neovim_rep.get("parserDir"):
            errs.append("neovim sin parserDir Tree-sitter")
        if not neovim_rep.get("luaVersion"):
            errs.append("neovim sin luaVersion")
        if "libc++" not in (neovim_rep.get("extraDeps") or []):
            errs.append("neovim sin extraDeps libc++")
        self.check("editors_metadata", errs)

    def find_repair(self, pname, explicit):
        if explicit:
            return Path(explicit)
        pat = f"*-termux-{pname}-*-termux-repair"
        cands = sorted(p for p in self.store.glob(pat)
                       if (p / "bin").is_dir())
        return cands[-1] if cands else None

    def check_wrapper(self, name, root, exe_rel):
        errs = []
        main = Path(exe_rel).name
        wrapper = root / "bin" / main
        if not wrapper.is_file():
            return [f"{name}: wrapper {wrapper} ausente"]
        if not os.access(wrapper, os.X_OK):
            errs.append(f"{name}: wrapper no ejecutable")
        text = wrapper.read_text(errors="replace")
        m = re.search(r'^exec -a .*?"([^"]+)" "\$@"\s*$', text, re.M)
        if not m:
            errs.append(f"{name}: exec -a no encontrado")
        else:
            target = Path(m.group(1))
            if not target.is_absolute() or str(root) not in str(target):
                errs.append(f"{name}: exec fuera de {root}: {target}")
            elif target.name != Path(exe_rel).name or not target.exists():
                errs.append(f"{name}: ejecutable real ausente: {target}")
            if "/libexec/" in str(target) and not str(target).startswith(str(root)):
                errs.append(f"{name}: exec apunta a prefijo mutable")
        for line in text.splitlines():
            if line.startswith("export LD_LIBRARY_PATH="):
                val = line.split("=", 1)[1].strip().strip('"')
                val = val.replace("${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}", "")
                if val.endswith("$LD_LIBRARY_PATH"):
                    val = val[:-len("$LD_LIBRARY_PATH")]
                val = val.rstrip(":")
                dirs = [d for d in val.split(":") if d]
                if not dirs:
                    errs.append(f"{name}: LD_LIBRARY_PATH vacío")
                for d in dirs:
                    if str(self.store) not in d and not str(root) in d:
                        errs.append(f"{name}: LD_LIBRARY_PATH fuera del cierre: {d}")
                    if not Path(d).is_dir():
                        errs.append(f"{name}: LD_LIBRARY_PATH no existe: {d}")
            if line.startswith("export LD_PRELOAD="):
                val = line.split("=", 1)[1].strip().strip('"')
                val = val.replace("${LD_PRELOAD:+:$LD_PRELOAD}", "")
                if val.endswith("$LD_PRELOAD"):
                    val = val[:-len("$LD_PRELOAD")]
                if val and not Path(val).exists():
                    errs.append(f"{name}: LD_PRELOAD no existe: {val}")
        if name == "neovim":
            if "VIMRUNTIME=" not in text:
                errs.append("neovim: falta VIMRUNTIME")
            for line in text.splitlines():
                if line.startswith("export VIMRUNTIME="):
                    rt = line.split("=", 1)[1].strip().strip('"')
                    if not Path(rt).is_dir():
                        errs.append(f"neovim: VIMRUNTIME no existe: {rt}")
                    else:
                        for parser in ("c.so", "lua.so"):
                            p = Path(rt) / "parser" / parser
                            if not p.exists():
                                errs.append(f"neovim: parser {parser} ausente")
                            elif not Path(os.path.realpath(p)).is_file():
                                errs.append(f"neovim: parser {parser} colgante")
                if line.startswith("export LUA_CPATH="):
                    cp = line.split("=", 1)[1].strip().strip('"')
                    d = Path(cp.split("?", 1)[0])
                    if not (d / "lpeg.so").exists():
                        errs.append(f"neovim: LUA_CPATH sin lpeg.so en {d}")
                if line.startswith("export LUA_PATH="):
                    lp = line.split("=", 1)[1].strip().strip('"')
                    d = Path(lp.split("?", 1)[0])
                    if not d.is_dir():
                        errs.append(f"neovim: LUA_PATH dir inexistente {d}")
        return errs

    def check_editors_wrappers(self):
        errs = []
        root_vim = self.find_repair("vim", self.args.vim_repair)
        root_nvim = self.find_repair("neovim", self.args.neovim_repair)
        if root_vim is None:
            errs.append("no se encontró output vim-termux-repair en store")
        else:
            errs.extend(self.check_wrapper("vim", root_vim, "libexec/vim/vim"))
        if root_nvim is None:
            errs.append("no se encontró output neovim-termux-repair en store")
        else:
            errs.extend(self.check_wrapper("neovim", root_nvim,
                                           "libexec/nvim/nvim"))
        self.check("editors_wrappers", errs)
        return root_vim, root_nvim

    def check_pkg_and_protection(self):
        errs = []
        script = self.args.termux_nix_script
        if script and Path(script).is_file():
            text = Path(script).read_text(errors="replace")
            if "install|ins|add|in)" not in text:
                errs.append("falta alias pkg ins en termux-nix")
            if '--protect "$PREFIX/etc/nix"' not in text:
                errs.append("termux-nix no protege $PREFIX/etc/nix")
            if '--protect "$NIX_ROOT"' not in text:
                errs.append("termux-nix no protege NIX_ROOT")
        else:
            errs.append("no se encontró script termux-nix")
        if self.prefix.is_dir():
            checks = [
                (self.prefix / "bin/pkg", "file"),
                (self.prefix / "nix", "dir"),
                (self.prefix / "etc/nix", "dir"),
                (self.prefix / "var", "dir"),
            ]
            for path, kind in checks:
                if kind == "file" and not path.exists():
                    continue  # prefijo fixture sin shim
                if kind == "dir" and not path.is_dir():
                    continue
                if path.is_symlink():
                    errs.append(f"ruta protegida es symlink: {path}")
        self.check("pkg_protection", errs)

    def activation_selftest(self):
        errs = []
        engine = Path(self.args.engine)
        if not engine.is_file():
            self.check("activation", [f"engine ausente: {engine}"])
            return
        android = Path("/system/bin/linker64").exists()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            prefix = base / "prefix"
            (prefix / "bin").mkdir(parents=True)
            store = prefix / "nix" / "store"
            store.mkdir(parents=True)
            if not android and (self.prefix / "lib").is_dir():
                (prefix / "lib").symlink_to(self.prefix / "lib")
            journal = base / "activation.tsv"

            pkg_a = store / ("a" * 32 + "-pkg-a")
            (pkg_a / "bin").mkdir(parents=True)
            (pkg_a / "bin/tool").write_text("#!/bin/sh\necho a\n")
            (pkg_a / "bin/keep").write_text("#!/bin/sh\necho keep\n")
            pkg_b = store / ("b" * 32 + "-pkg-b")
            (pkg_b / "bin").mkdir(parents=True)
            (pkg_b / "bin/remove-me").write_text("#!/bin/sh\necho b\n")

            gen_a = store / ("1" * 32 + "-profile-a")
            gen_b = store / ("2" * 32 + "-profile-b")
            for gen in (gen_a, gen_b):
                (gen / "bin").mkdir(parents=True)
                (gen / "bin/tool").symlink_to(pkg_a / "bin/tool")
                (gen / "bin/keep").symlink_to(pkg_a / "bin/keep")
            (gen_a / "bin/remove-me").symlink_to(pkg_b / "bin/remove-me")

            protected = prefix / "bin/protected"
            protected.write_text("USER-OWNED\n")
            env = os.environ.copy()
            env["PREFIX"] = str(prefix)
            if not android:
                env["TERMUX_NIX_ACTIVATE_HOST_TOOLS"] = "1"
                env.pop("LD_LIBRARY_PATH", None)
            else:
                if (self.prefix / "lib").is_dir():
                    (prefix / "lib").symlink_to(self.prefix / "lib")
                env["LD_LIBRARY_PATH"] = str(self.prefix / "lib")
            cmd = ["bash", str(engine), "--prefix", str(prefix),
                   "--journal", str(journal), "--on-collision", "keep",
                   "--protect", str(protected)]
            r = subprocess.run(cmd + ["--generation", str(gen_a)],
                               env=env, capture_output=True, text=True)
            if r.returncode != 0:
                errs.append(f"fresh rc={r.returncode}: {r.stderr.strip()[:120]}")
            else:
                size_before = journal.stat().st_size
                r = subprocess.run(
                    cmd + ["--generation", str(gen_b),
                           "--upgrade-from", str(gen_a)],
                    env=env, capture_output=True, text=True)
                if r.returncode != 0:
                    errs.append(f"delta rc={r.returncode}: {r.stderr.strip()[:120]}")
                else:
                    new = journal.read_bytes()[size_before:].decode(
                        errors="replace")
                    relinks = [l for l in new.splitlines()
                               if l.startswith("relink\t")
                               and (l.split("\t")[1].endswith("/bin/tool")
                                    or l.split("\t")[1].endswith("/bin/keep"))]
                    if relinks:
                        errs.append(f"relink innecesario de ficheros sin cambios: {len(relinks)}")
                    if (prefix / "bin/remove-me").exists():
                        errs.append("fichero retirado sigue presente")
                    if not (prefix / "bin/tool").exists():
                        errs.append("fichero sin cambios ausente")
                    if protected.read_text() != "USER-OWNED\n":
                        errs.append("ruta protegida modificada")
                    r = subprocess.run(
                        ["bash", str(engine), "--prefix", str(prefix),
                         "--journal", str(journal), "--rollback"],
                        env=env, capture_output=True, text=True)
                    if r.returncode != 0:
                        errs.append(f"rollback rc={r.returncode}: {r.stderr.strip()[:120]}")
                    elif (prefix / "bin/tool").exists() and (
                            prefix / "bin/tool").is_symlink():
                        errs.append("rollback no retiró enlace")
                    elif protected.read_text() != "USER-OWNED\n":
                        errs.append("rollback tocó ruta protegida")
        self.check("activation", errs)

    def run(self):
        self.check_catalog_and_apps()
        self.check_editors_metadata()
        self.check_editors_wrappers()
        self.check_pkg_and_protection()
        self.activation_selftest()
        if self.errors:
            print(f"compat-gate: {len(self.errors)} fallo(s), {self.passed} check(s) OK")
            return 1
        print(f"compat-gate: OK ({self.passed} checks)")
        return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    default_cat = DEFAULT_PREFIX / "nix/etc/termux-flake/catalog.json"
    ap.add_argument("--catalog", default=str(default_cat))
    ap.add_argument("--store", default=str(DEFAULT_PREFIX / "nix/store"))
    ap.add_argument("--prefix", default=str(DEFAULT_PREFIX))
    ap.add_argument("--vim-repair", default="")
    ap.add_argument("--neovim-repair", default="")
    ap.add_argument("--engine", default=str(ROOT / "scripts/termux-nix-activate"))
    ap.add_argument("--termux-nix-script", default=str(ROOT / "scripts/termux-nix"))
    args = ap.parse_args()
    if not Path(args.catalog).is_file():
        print(f"compat-gate: falta catálogo: {args.catalog}", file=sys.stderr)
        return 2
    if not Path(args.engine).is_file():
        dev_engine = Path(args.prefix) / "nix/bin/termux-nix-activate"
        if dev_engine.is_file():
            args.engine = str(dev_engine)
    if not Path(args.termux_nix_script).is_file():
        dev_script = Path(args.prefix) / "nix/bin/termux-nix"
        if dev_script.is_file():
            args.termux_nix_script = str(dev_script)
    return Gate(args).run()


if __name__ == "__main__":
    sys.exit(main())
