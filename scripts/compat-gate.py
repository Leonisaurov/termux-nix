#!/usr/bin/env python3
"""Gate ligero de compatibilidad termux-nix.

Comprueba, sin descargar el catálogo ni reconstruir paquetes:
- metadata de reparación de vim/neovim (ejecutable real, preload, Lua, parsers);
- wrappers reparados: ejecutable en store, LD_LIBRARY_PATH/LD_PRELOAD/VIMRUNTIME,
  LUA_PATH/LUA_CPATH y descubrimiento de parsers Tree-sitter del cierre;
- mapeo de apps (openssl -> openssl-tool) y validez de mainProgramPath para
  paquetes cuyo output ya está en el store (metadatos + artefactos cacheados),
  incluyendo overrides de paquetes divididos;
- activación incremental/no-op/rollback/protección con un fixture temporal
  pequeño (journal proporcional a los cambios reales);
- alias `pkg ins` y rutas protegidas (`--protect .../etc/nix`, NIX_ROOT, etc.);
- packaging: scripts requeridos presentes en la fuente única del payload
  (`scripts/tools-payload.py`, importado si existe) y `sync_own_tools` sin
  rutas de copia obsoletas.

Uso:
  scripts/compat-gate.py --catalog CATALOG.json [--store DIR] [--prefix DIR]
                         [--vim-repair DIR] [--neovim-repair DIR]
                         [--engine FILE] [--termux-nix-script FILE]
                         [--tools-payload FILE]
"""
from __future__ import annotations

import argparse
import fcntl
import importlib.util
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
# Scripts de entrada del ecosistema termux-nix que el payload de producción
# debe distribuir; los helpers .py se descubren referenciándolos en estos
# scripts (sin duplicar aquí la lista PAYLOAD_BIN de tools-payload.py).
PAYLOAD_ENTRYPOINTS = (
    "termux-nix", "termux-nix-activate", "termux-nix-bootstrap",
    "nix-bootstrap-init", "termux-nix-profile-hook",
)
PAYLOAD_HELPER_RE = re.compile(r"\b(termux-nix-[A-Za-z0-9_.-]+\.py)\b")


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

    @staticmethod
    def valid_rel_path(rel):
        if not isinstance(rel, str) or not rel:
            return False
        p = Path(rel)
        return not p.is_absolute() and ".." not in p.parts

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
        # Overrides de paquetes divididos: destino y ruta ejecutable válidos.
        for app, ov in overrides.items():
            if not isinstance(ov, dict):
                errs.append(f"appOverrides.{app} no es un objeto")
                continue
            target = ov.get("package")
            if target not in pkgs:
                errs.append(f"override {app}: paquete destino ausente {target}")
                continue
            rel = ov.get("path")
            if not self.valid_rel_path(rel):
                errs.append(f"override {app}: ruta ejecutable inválida {rel!r}")
                continue
            meta = pkgs[target].get("meta") or {}
            meta_path = meta.get("mainProgramPath")
            if meta_path and meta_path != rel:
                errs.append(
                    f"override {app}: path {rel} difiere de mainProgramPath {meta_path}")
            out = self.local_out(pkgs[target].get("outPath", ""))
            if out.exists():
                exe = out / rel
                if not exe.is_file():
                    errs.append(f"override {app}: {out}/{rel} no es ejecutable real")
                elif not os.access(exe, os.X_OK):
                    errs.append(f"override {app}: {out}/{rel} sin permiso de ejecución")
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
            if not self.valid_rel_path(rel):
                errs.append(f"app {app}: executable path inválido {rel!r}")
                continue
            out = self.local_out(pkgs[target].get("outPath", ""))
            if out.exists() and not (out / rel).is_file():
                errs.append(f"app {app}: {out}/{rel} no existe o no es fichero")
        # Metadatos mainProgramPath para outputs ya cacheados (sin descargar).
        invalid = []
        for name, entry in pkgs.items():
            if not isinstance(entry, dict):
                continue
            meta = entry.get("meta") or {}
            mp = meta.get("mainProgramPath")
            if not mp:
                continue
            if not self.valid_rel_path(mp):
                invalid.append(f"{name}->{mp}(ruta inválida)")
                continue
            out = self.local_out(entry.get("outPath", ""))
            if not out.exists():
                continue
            if not (out / mp).is_file():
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
        preload_pkg = neovim_rep.get("preloadPackage")
        if not preload_pkg:
            errs.append("neovim sin preloadPackage (LuaJIT)")
        else:
            entry_pl = pkgs.get(preload_pkg)
            if not isinstance(entry_pl, dict):
                errs.append(f"neovim: preloadPackage {preload_pkg} ausente del catálogo")
            else:
                preload_path = neovim_rep.get("preloadPath") or "lib/libluajit.so"
                out_pl = self.local_out(entry_pl.get("outPath", ""))
                if out_pl.exists() and not (out_pl / preload_path).is_file():
                    errs.append(
                        f"neovim: preloadPackage sin {preload_path} en output")
        if not neovim_rep.get("parserDir"):
            errs.append("neovim sin parserDir Tree-sitter")
        if not neovim_rep.get("luaVersion"):
            errs.append("neovim sin luaVersion")
        if "extraDeps" in neovim_rep:
            errs.append("neovim declara extraDeps de aplicación (la propiedad "
                        "es del proveedor libandroid-spawn)")
        spawn_rep = ((pkgs.get("libandroid-spawn") or {}).get("meta") or {})
        if "libc++" not in (spawn_rep.get("runtimeDeps") or []):
            errs.append("libandroid-spawn sin runtimeDeps libc++")
        for dep in spawn_rep.get("runtimeDeps") or []:
            if dep not in pkgs:
                errs.append(f"libandroid-spawn: runtimeDep {dep} ausente del catálogo")
        self.check("editors_metadata", errs)

    def find_repair(self, pname, explicit):
        if explicit:
            return Path(explicit)
        pat = f"*-termux-{pname}-*-termux-repair"
        cands = sorted(p for p in self.store.glob(pat)
                       if (p / "bin").is_dir())
        return cands[-1] if cands else None

    def in_closure(self, path, root):
        real = os.path.realpath(path)
        for base in (str(root), str(self.store)):
            if real == base or real.startswith(base + "/"):
                return True
        return False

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
            elif target.name != Path(exe_rel).name or not target.is_file():
                errs.append(f"{name}: ejecutable real ausente: {target}")
            elif not os.access(target, os.X_OK):
                errs.append(f"{name}: ejecutable real sin permiso +x: {target}")
            elif not self.in_closure(target, root):
                errs.append(f"{name}: ejecutable real fuera del cierre: {target}")
            if "/libexec/" in str(target) and not str(target).startswith(str(root)):
                errs.append(f"{name}: exec apunta a prefijo mutable")
        lib_dirs = []
        for line in text.splitlines():
            if line.startswith("export LD_LIBRARY_PATH="):
                val = line.split("=", 1)[1].strip().strip('"')
                if "${LD_LIBRARY_PATH" in val or "$LD_LIBRARY_PATH" in val:
                    errs.append(f"{name}: LD_LIBRARY_PATH hereda entorno del llamador")
                val = val.rstrip(":")
                dirs = [d for d in val.split(":") if d]
                if not dirs:
                    errs.append(f"{name}: LD_LIBRARY_PATH vacío")
                for d in dirs:
                    if str(self.store) not in d and not str(root) in d:
                        errs.append(f"{name}: LD_LIBRARY_PATH fuera del cierre: {d}")
                    if not Path(d).is_dir():
                        errs.append(f"{name}: LD_LIBRARY_PATH no existe: {d}")
                    else:
                        lib_dirs.append(Path(d))
            if line.startswith("export LD_PRELOAD="):
                val = line.split("=", 1)[1].strip().strip('"')
                if "${LD_PRELOAD" in val or "$LD_PRELOAD" in val:
                    errs.append(f"{name}: LD_PRELOAD hereda entorno del llamador")
                val = val.rstrip(":")
                if not val:
                    errs.append(f"{name}: LD_PRELOAD vacío")
                elif not Path(os.path.realpath(val)).is_file():
                    errs.append(f"{name}: LD_PRELOAD no resuelve a fichero: {val}")
                elif not self.in_closure(val, root):
                    errs.append(f"{name}: LD_PRELOAD fuera del cierre: {val}")
        if lib_dirs and not any(
                p.name.startswith(("lib", ".so")) or ".so" in p.name
                for d in lib_dirs for p in d.iterdir()):
            errs.append(f"{name}: LD_LIBRARY_PATH sin librerías compartidas")
        if name == "neovim":
            if "VIMRUNTIME=" not in text:
                errs.append("neovim: falta VIMRUNTIME")
            for line in text.splitlines():
                if line.startswith("export VIMRUNTIME="):
                    rt = line.split("=", 1)[1].strip().strip('"')
                    if not Path(rt).is_dir():
                        errs.append(f"neovim: VIMRUNTIME no existe: {rt}")
                    elif not self.in_closure(rt, root):
                        errs.append(f"neovim: VIMRUNTIME fuera del cierre: {rt}")
                    else:
                        for parser in ("c.so", "lua.so"):
                            p = Path(rt) / "parser" / parser
                            if not p.exists():
                                errs.append(f"neovim: parser {parser} ausente")
                            elif not Path(os.path.realpath(p)).is_file():
                                errs.append(f"neovim: parser {parser} colgante")
                            elif not self.in_closure(p, root):
                                errs.append(
                                    f"neovim: parser {parser} fuera del cierre")
                if line.startswith("export LUA_CPATH="):
                    cp = line.split("=", 1)[1].strip().strip('"')
                    d = Path(cp.split("?", 1)[0])
                    lpeg = d / "lpeg.so"
                    if not lpeg.exists():
                        errs.append(f"neovim: LUA_CPATH sin lpeg.so en {d}")
                    elif not Path(os.path.realpath(lpeg)).is_file():
                        errs.append(f"neovim: lpeg.so colgante en {d}")
                    elif not self.in_closure(lpeg, root):
                        errs.append(f"neovim: lpeg.so fuera del cierre en {d}")
                if line.startswith("export LUA_PATH="):
                    lp = line.split("=", 1)[1].strip().strip('"')
                    d = Path(lp.split("?", 1)[0])
                    if not d.is_dir():
                        errs.append(f"neovim: LUA_PATH dir inexistente {d}")
                    elif "?.lua" not in lp:
                        errs.append("neovim: LUA_PATH no busca módulos ?.lua")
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
            (pkg_b / "bin/new-tool").write_text("#!/bin/sh\necho new\n")
            (pkg_a / "bin/protected").write_text("PKG\n")

            gen_a = store / ("1" * 32 + "-profile-a")
            gen_b = store / ("2" * 32 + "-profile-b")
            for gen in (gen_a, gen_b):
                (gen / "bin").mkdir(parents=True)
                (gen / "bin/tool").symlink_to(pkg_a / "bin/tool")
                (gen / "bin/keep").symlink_to(pkg_a / "bin/keep")
                # La generación intenta ocupar la ruta protegida del usuario.
                (gen / "bin/protected").symlink_to(pkg_a / "bin/protected")
            (gen_a / "bin/remove-me").symlink_to(pkg_b / "bin/remove-me")
            (gen_b / "bin/new-tool").symlink_to(pkg_b / "bin/new-tool")

            protected = prefix / "bin/protected"
            protected.write_text("USER-OWNED\n")

            def snapshot():
                state = {}
                for p in sorted((prefix / "bin").iterdir()):
                    if p.is_symlink():
                        state[p.name] = ("link", os.readlink(p))
                    elif p.is_file():
                        state[p.name] = ("file", p.read_text(errors="replace"))
                    else:
                        state[p.name] = ("other",)
                return state

            baseline = snapshot()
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
                # No-op: misma generación activa no debe tocar journal ni prefijo.
                j_before = journal.read_bytes()
                snap_before = snapshot()
                r = subprocess.run(
                    cmd + ["--generation", str(gen_a),
                           "--upgrade-from", str(gen_a)],
                    env=env, capture_output=True, text=True)
                if r.returncode != 0:
                    errs.append(f"noop rc={r.returncode}: {r.stderr.strip()[:120]}")
                else:
                    if journal.read_bytes() != j_before:
                        errs.append("no-op modificó el journal")
                    if snapshot() != snap_before:
                        errs.append("no-op modificó el prefijo")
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
                    new_lines = [l for l in new.splitlines() if "\t" in l]
                    records = [l for l in new_lines
                               if not l.startswith("kind\t")]
                    relinks = [l for l in records
                               if l.startswith("relink\t")
                               and (l.split("\t")[1].endswith("/bin/tool")
                                    or l.split("\t")[1].endswith("/bin/keep"))]
                    if relinks:
                        errs.append(f"relink innecesario de ficheros sin cambios: {len(relinks)}")
                    changed = {"remove-me", "new-tool"}
                    record_pairs = [tuple(l.split("\t", 2)[:2])
                                    for l in records if "\t" in l]
                    # Las colisiones conservadas (--on-collision keep/protect)
                    # se registran sin modificar el fichero del usuario.
                    mutated = [(k, p) for k, p in record_pairs if k != "collision"]
                    touched = [p for _, p in mutated]
                    unexpected = [Path(p).name for p in touched
                                  if Path(p).name not in changed]
                    if unexpected:
                        errs.append(
                            "journal delta incluye rutas sin cambios: "
                            + ", ".join(sorted(set(unexpected))))
                    if record_pairs and len(record_pairs) > 4:
                        errs.append(
                            f"journal delta desproporcionado: {len(record_pairs)} registros")
                    if (prefix / "bin/remove-me").exists():
                        errs.append("fichero retirado sigue presente")
                    if not (prefix / "bin/new-tool").exists():
                        errs.append("fichero nuevo ausente tras delta")
                    if not (prefix / "bin/tool").exists():
                        errs.append("fichero sin cambios ausente")
                    if protected.is_symlink() or protected.read_text() != "USER-OWNED\n":
                        errs.append("ruta protegida modificada")
                    if any(Path(p).name == "protected" for p in touched):
                        errs.append("journal delta muta ruta protegida")
                    r = subprocess.run(
                        ["bash", str(engine), "--prefix", str(prefix),
                         "--journal", str(journal), "--rollback"],
                        env=env, capture_output=True, text=True)
                    if r.returncode != 0:
                        errs.append(f"rollback rc={r.returncode}: {r.stderr.strip()[:120]}")
                    else:
                        if snapshot() != baseline:
                            errs.append("rollback no restauró el estado inicial coherente")
                        if protected.read_text() != "USER-OWNED\n":
                            errs.append("rollback tocó ruta protegida")
                        if journal.exists():
                            errs.append("rollback dejó journal activo")
            # --- Sprint 3: caché derivada, no-op y delta proporcional ---
            p3 = base / "sprint3"
            prefix3 = p3 / "prefix"
            (prefix3 / "bin").mkdir(parents=True)
            store3 = prefix3 / "nix" / "store"
            store3.mkdir(parents=True)
            if not android and (self.prefix / "lib").is_dir():
                (prefix3 / "lib").symlink_to(self.prefix / "lib")
            journal3 = p3 / "activation.tsv"
            cache3 = p3 / "activate-cache"

            def pkg3(name, files):
                ppath = store3 / name
                for rel, content in files.items():
                    f = ppath / rel
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(content)
                return ppath

            pa = pkg3("a" * 32 + "-pkg-a",
                      {"bin/tool": "a", "bin/keep": "k"})
            prem = pkg3("b" * 32 + "-pkg-rem", {"bin/remove-me": "b"})
            pnew = pkg3("c" * 32 + "-pkg-new", {"bin/new-tool": "n"})
            pprot = pkg3("d" * 32 + "-pkg-prot", {"bin/protected": "PKG"})
            pc = pkg3("e" * 32 + "-pkg-c", {"bin/c-tool": "c"})

            def make_gen3(name, pkgs):
                g = store3 / name
                g.mkdir(parents=True)
                elements = {}
                for ppath in pkgs:
                    for src in sorted(ppath.rglob("*")):
                        if not src.is_file():
                            continue
                        rel = src.relative_to(ppath)
                        if rel.parts and rel.parts[0] == "nix-support":
                            continue
                        dst = g / rel
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.symlink_to(src)
                    elements[ppath.name] = {
                        "active": True, "storePaths": [str(ppath)],
                        "priority": 5}
                (g / "manifest.json").write_text(
                    json.dumps({"version": 3, "elements": elements},
                               sort_keys=True) + "\n")
                return g

            gen_a3 = make_gen3("1" * 32 + "-profile-a",
                               [pa, prem, pprot])
            gen_b3 = make_gen3("2" * 32 + "-profile-b",
                               [pa, pnew, pprot])
            gen_c3 = make_gen3("3" * 32 + "-profile-c",
                               [pa, pnew, pc, pprot])
            protected3 = prefix3 / "bin/protected"
            protected3.write_text("USER-OWNED\n")
            env3 = env.copy()
            env3["PREFIX"] = str(prefix3)
            env3["TERMUX_NIX_TIMING"] = "1"
            if android:
                env3["LD_LIBRARY_PATH"] = str(prefix3 / "lib")
            else:
                env3["TERMUX_NIX_ACTIVATE_HOST_TOOLS"] = "1"
                env3.pop("LD_LIBRARY_PATH", None)
            cmd3 = ["bash", str(engine), "--prefix", str(prefix3),
                    "--journal", str(journal3), "--on-collision", "keep",
                    "--protect", str(protected3)]

            def run3(args, fault=None, extra_env=None):
                e = dict(env3)
                if extra_env:
                    e.update(extra_env)
                if fault:
                    e["TERMUX_NIX_FAULT_AT"] = fault
                else:
                    e.pop("TERMUX_NIX_FAULT_AT", None)
                return subprocess.run(cmd3 + args, env=e,
                                      capture_output=True, text=True)

            def snap3():
                state = {}
                for p in sorted((prefix3 / "bin").iterdir()):
                    if p.is_symlink():
                        state[p.name] = ("link", os.readlink(p))
                    elif p.is_file():
                        state[p.name] = ("file", p.read_text(errors="replace"))
                    else:
                        state[p.name] = ("other",)
                return state

            def read_cache3():
                mp = cache3 / "meta.json"
                try:
                    return json.loads(mp.read_text())
                except (OSError, ValueError):
                    return None

            p3_base = snap3()
            r = run3(["--generation", str(gen_a3)])
            if r.returncode != 0:
                errs.append(
                    f"s3 fresh rc={r.returncode}: {r.stderr.strip()[:120]}")
            else:
                meta = read_cache3()
                if meta is None or not meta.get("noop_safe"):
                    errs.append("s3: caché ausente o no noop_safe tras fresh")
                # No-op cacheado: no toca journal ni prefijo.
                j_before = journal3.read_bytes()
                s_before = snap3()
                r = run3(["--generation", str(gen_a3),
                          "--upgrade-from", str(gen_a3)])
                if r.returncode != 0:
                    errs.append(
                        f"s3 noop rc={r.returncode}: {r.stderr.strip()[:120]}")
                else:
                    if "timing: noop_check" not in r.stderr:
                        errs.append("s3: no-op no usó la caché validada")
                    if journal3.read_bytes() != j_before:
                        errs.append("s3: no-op modificó el journal")
                    if snap3() != s_before:
                        errs.append("s3: no-op modificó el prefijo")

                # Caché ausente: reconciliación completa y reconstrucción.
                shutil.rmtree(cache3, ignore_errors=True)
                j_before = journal3.read_bytes()
                s_before = snap3()
                r = run3(["--generation", str(gen_a3),
                          "--upgrade-from", str(gen_a3)])
                if r.returncode != 0 or read_cache3() is None:
                    errs.append("s3: no-op con caché ausente no se recuperó")
                elif (journal3.read_bytes() != j_before
                      or snap3() != s_before):
                    errs.append("s3: no-op con caché ausente alteró estado")
                stale_a = None
                try:
                    stale_a = ((cache3 / "meta.json").read_bytes(),
                               (cache3 / "index.bin").read_bytes())
                except OSError:
                    errs.append("s3: caché ausente tras reconciliación")

                # Índice corrupto + delta pequeño add/remove: fallback
                # completo y luego rollback del delta.
                if stale_a is not None:
                    (cache3 / "index.bin").write_bytes(b"corrupto")
                r = run3(["--generation", str(gen_b3),
                          "--upgrade-from", str(gen_a3)])
                if r.returncode != 0:
                    errs.append(
                        f"s3 delta rc={r.returncode}: {r.stderr.strip()[:120]}")
                else:
                    if not (prefix3 / "bin/new-tool").is_symlink():
                        errs.append("s3: add no enlazado")
                    if os.path.lexists(prefix3 / "bin/remove-me"):
                        errs.append("s3: remove no retirado")
                    if os.readlink(prefix3 / "bin/tool") != str(pa / "bin/tool"):
                        errs.append("s3: fichero sin cambios alterado")
                    meta = read_cache3()
                    if (meta is None or not meta.get("noop_safe")
                            or meta.get("generation") != os.path.realpath(gen_b3)):
                        errs.append("s3: caché no reconstruida tras delta")
                r = subprocess.run(
                    ["bash", str(engine), "--prefix", str(prefix3),
                     "--journal", str(journal3), "--rollback"],
                    env=env3, capture_output=True, text=True)
                if r.returncode != 0:
                    errs.append(
                        f"s3 rollback rc={r.returncode}: {r.stderr.strip()[:120]}")
                elif snap3() != p3_base:
                    errs.append("s3: rollback tras delta pequeño divergió")
                if journal3.exists():
                    errs.append("s3: rollback dejó journal")
                if (cache3 / "meta.json").exists():
                    errs.append("s3: rollback dejó caché activa")

                # Cadena A -> B -> C con caché obsoleta restaurada antes de C.
                r = run3(["--generation", str(gen_a3)])
                if r.returncode != 0:
                    errs.append("s3: segunda activación fresca falló")
                r = run3(["--generation", str(gen_b3),
                          "--upgrade-from", str(gen_a3)])
                if r.returncode != 0:
                    errs.append("s3: segundo delta falló")
                if stale_a is not None:
                    cache3.mkdir(parents=True, exist_ok=True)
                    (cache3 / "meta.json").write_bytes(stale_a[0])
                    (cache3 / "index.bin").write_bytes(stale_a[1])
                else:
                    errs.append("s3: sin caché obsoleta para probar")
                r = run3(["--generation", str(gen_c3),
                          "--upgrade-from", str(gen_b3)])
                if r.returncode != 0 or not (prefix3 / "bin/c-tool").is_symlink():
                    errs.append("s3: índice obsoleto no cayó a reconciliación")
                elif not (prefix3 / "bin/new-tool").is_symlink():
                    errs.append("s3: delta sobre caché obsoleta perdió estado")

                # Rollback tras múltiples generaciones.
                r = subprocess.run(
                    ["bash", str(engine), "--prefix", str(prefix3),
                     "--journal", str(journal3), "--rollback"],
                    env=env3, capture_output=True, text=True)
                if r.returncode != 0:
                    errs.append(
                        f"s3 rollback multi rc={r.returncode}: "
                        f"{r.stderr.strip()[:120]}")
                elif snap3() != p3_base:
                    errs.append("s3: rollback multi-generación divergió")
                try:
                    protected_text = protected3.read_text()
                except OSError:
                    protected_text = ""
                if protected_text != "USER-OWNED\n":
                    errs.append("s3: ruta protegida modificada")
                if journal3.exists() or (cache3 / "meta.json").exists():
                    errs.append("s3: rollback multi dejó journal/caché")

                # Activación interrumpida durante delta y recuperación
                # (aislada tras el rollback; la política vigente conserva
                # los enlaces creados antes del crash como preexistentes en
                # el rollback posterior).
                r = run3(["--generation", str(gen_a3)])
                if r.returncode != 0:
                    errs.append("s3: activación previa a fault falló")
                else:
                    j_before = journal3.read_bytes()
                    r = run3(["--generation", str(gen_b3),
                              "--upgrade-from", str(gen_a3)],
                             fault="after-link")
                    if r.returncode == 0:
                        errs.append("s3: fault after-link no interrumpió")
                    if journal3.read_bytes() != j_before:
                        errs.append("s3: delta interrumpido anexó journal")
                    r = run3(["--generation", str(gen_b3),
                              "--upgrade-from", str(gen_a3)])
                    if (r.returncode != 0
                            or not (prefix3 / "bin/new-tool").is_symlink()
                            or os.path.lexists(prefix3 / "bin/remove-me")):
                        errs.append("s3: recuperación tras activación interrumpida falló")
                    meta = read_cache3()
                    if (meta is None or not meta.get("noop_safe")
                            or meta.get("generation") != os.path.realpath(gen_b3)):
                        errs.append("s3: caché no válida tras recuperación")
                    r = subprocess.run(
                        ["bash", str(engine), "--prefix", str(prefix3),
                         "--journal", str(journal3), "--rollback"],
                        env=env3, capture_output=True, text=True)
                    if r.returncode != 0 or journal3.exists():
                        errs.append("s3: rollback tras recuperación falló")
                    # Política documentada: un enlace nuevo creado antes del
                    # SIGKILL se registra como present y el rollback lo
                    # conserva; se retira aquí para aislar la prueba siguiente.
                    new_tool = prefix3 / "bin/new-tool"
                    if new_tool.is_symlink():
                        new_tool.unlink()

                # Rollback interrumpido en estado limpio: invalida caché y se
                # reanuda exactamente hasta el estado previo a la activación.
                r = run3(["--generation", str(gen_a3)])
                if r.returncode != 0:
                    errs.append("s4: activación previa a fault rollback falló")
                else:
                    r = run3(["--rollback"], fault="before-rollback")
                    if r.returncode == 0:
                        errs.append("s4: fault before-rollback no interrumpió")
                    if (cache3 / "meta.json").exists():
                        errs.append("s4: rollback interrumpido dejó caché")
                    r = run3(["--rollback"])
                    if r.returncode != 0 or snap3() != p3_base:
                        errs.append("s4: rollback interrumpido no se reanudó")
                    if journal3.exists() or (cache3 / "meta.json").exists():
                        errs.append("s4: rollback reanudado dejó journal/caché")

                # Enlace modificado externamente (aislado tras el rollback:
                # el enlace del usuario debe sobrevivir a un rollback).
                r = run3(["--generation", str(gen_a3)])
                if r.returncode != 0:
                    errs.append("s3: activación para prueba de enlace falló")
                else:
                    ext = p3 / "external"
                    ext.write_text("EXT\n")
                    tool = prefix3 / "bin/tool"
                    tool.unlink()
                    tool.symlink_to(ext)
                    r = run3(["--generation", str(gen_a3),
                              "--upgrade-from", str(gen_a3)])
                    if (r.returncode != 0
                            or os.readlink(tool) != str(pa / "bin/tool")):
                        errs.append("s3: no-op no reparó enlace externo")
                    try:
                        jtext3 = journal3.read_text()
                    except OSError:
                        jtext3 = ""
                    if "relink\t" not in jtext3:
                        errs.append("s3: reparación de enlace ausente en journal")

            # Migración M21: journal legado sin caché ni marcador; la primera
            # activación marca pendiente el postinst compatible y lo reintenta
            # aunque luego exista caché válida.
            p4 = base / "sprint4-m21"
            prefix4 = p4 / "prefix"
            (prefix4 / "bin").mkdir(parents=True)
            store4 = prefix4 / "nix" / "store"
            store4.mkdir(parents=True)
            if not android and (self.prefix / "lib").is_dir():
                (prefix4 / "lib").symlink_to(self.prefix / "lib")
            journal4 = p4 / "activation.tsv"
            pkg4 = store4 / ("a" * 32 + "-legacy-pkg")
            (pkg4 / "bin").mkdir(parents=True)
            (pkg4 / "bin/tool").write_text("legacy\n")
            (pkg4 / "nix-support/control").mkdir(parents=True)
            (pkg4 / "nix-support/control/postinst").write_text(
                "#!/bin/sh\n# usa py3compile -p legacy\n"
                ": > \"$PREFIX/m21-retry.flag\"\n")
            gen4 = store4 / ("1" * 32 + "-legacy-gen")
            (gen4 / "bin").mkdir(parents=True)
            (gen4 / "bin/tool").symlink_to(pkg4 / "bin/tool")
            (gen4 / "manifest.json").write_text(json.dumps({
                "version": 3,
                "elements": {pkg4.name: {
                    "active": True, "storePaths": [str(pkg4)],
                    "priority": 5}}}, sort_keys=True) + "\n")
            (prefix4 / "bin/tool").symlink_to(gen4 / "bin/tool")
            journal4.write_text(
                "kind\tpath\tsource\tsha256\tbackup\n"
                f"present\t{prefix4 / 'bin/tool'}\t{gen4 / 'bin/tool'}\t-\t-\n")
            env4 = dict(env)
            env4["PREFIX"] = str(prefix4)
            if android:
                env4["LD_LIBRARY_PATH"] = str(prefix4 / "lib")
            else:
                env4["TERMUX_NIX_ACTIVATE_HOST_TOOLS"] = "1"
                env4.pop("LD_LIBRARY_PATH", None)
            r = subprocess.run(
                ["bash", str(engine), "--prefix", str(prefix4),
                 "--journal", str(journal4), "--generation", str(gen4),
                 "--upgrade-from", str(gen4), "--on-collision", "keep"],
                env=env4, capture_output=True, text=True)
            if r.returncode != 0:
                errs.append(
                    f"s4: migración M21 rc={r.returncode}: "
                    f"{r.stderr.strip()[:120]}")
            else:
                if not (prefix4 / "m21-retry.flag").is_file():
                    errs.append("s4: migración M21 no reintentó postinst")
                if not (p4 / "maintenance.migrated").is_file():
                    errs.append("s4: migración M21 no dejó marcador")
                if not (p4 / "activate-cache/meta.json").is_file():
                    errs.append("s4: migración M21 no construyó caché")

            # Concurrencia: el lock de activación rechaza sin mutar cuando
            # está ocupado (timeout corto), y se libera al terminar.
            lock4 = p4 / "activate.lock"
            lock4.touch()
            with open(lock4, "a+") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                r = subprocess.run(
                    ["bash", str(engine), "--prefix", str(prefix4),
                     "--journal", str(journal4),
                     "--generation", str(gen4),
                     "--upgrade-from", str(gen4), "--on-collision", "keep"],
                    env={**env4, "TERMUX_NIX_ACTIVATE_LOCK_TIMEOUT": "1"},
                    capture_output=True, text=True)
            if r.returncode == 0 or "otro proceso" not in r.stderr:
                errs.append("s4: lock de activación no rechazó concurrencia")
        self.check("activation", errs)

    def required_payload_scripts(self):
        """Scripts de entrada + helpers .py que referencian (sin duplicar PAYLOAD_BIN)."""
        required = set(PAYLOAD_ENTRYPOINTS)
        for name in PAYLOAD_ENTRYPOINTS:
            p = ROOT / "scripts" / name
            if not p.is_file():
                continue
            text = p.read_text(errors="replace")
            for helper in PAYLOAD_HELPER_RE.findall(text):
                required.add(helper)
        # Algunos helpers también pueden referenciar a otros (p. ej. el hook).
        for helper in list(required):
            p = ROOT / "scripts" / helper
            if not p.is_file():
                continue
            text = p.read_text(errors="replace")
            for sub in PAYLOAD_HELPER_RE.findall(text):
                required.add(sub)
        return required

    @staticmethod
    def payload_bin_names(mod):
        names = set()
        for item in getattr(mod, "PAYLOAD_BIN", None) or []:
            if isinstance(item, str):
                names.add(Path(item).name)
            elif isinstance(item, (tuple, list)) and item:
                names.add(Path(str(item[-1])).name)
            elif isinstance(item, dict):
                val = item.get("name") or item.get("dest") or item.get("src")
                if val:
                    names.add(Path(str(val)).name)
        return names

    def check_sync_own_tools(self, errs):
        script = Path(self.args.termux_nix_script)
        if not script.is_file():
            errs.append(f"no se encontró script termux-nix: {script}")
            return
        text = script.read_text(errors="replace")
        m = re.search(r'(?ms)^sync_own_tools\(\)\s*\{.*?^\}', text)
        if not m:
            errs.append("termux-nix sin función sync_own_tools")
            return
        body = m.group(0)
        if "termux-nix" not in body:
            errs.append("sync_own_tools no identifica el paquete termux-nix")
        if "_PROFILE_PATHS" not in body and "profile_installed_paths" not in body:
            errs.append("sync_own_tools no recorre el perfil")
        if not re.search(
                r'"?\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"?/nix/bin/\*', body):
            errs.append("sync_own_tools no copia desde el path termux-nix del perfil ($p/nix/bin)")
        if "$NIX_ROOT/bin" not in body:
            errs.append("sync_own_tools no instala en $NIX_ROOT/bin")
        stale = []
        for pat, label in (
                (r'/data/data/', "ruta absoluta /data/data"),
                (r'/home/', "ruta absoluta /home"),
                (r'\bREPO_ROOT\b', "REPO_ROOT"),
                (r'scripts/termux-nix', "scripts/termux-nix"),
                (r'/nix/store/[^\s"\']+', "ruta hardcodeada de store"),
                (r'\$NIX_ROOT/bin/termux-nix["\']', "origen natural en NIX_ROOT")):
            if re.search(pat, body):
                stale.append(label)
        if stale:
            errs.append("sync_own_tools con ruta de copia obsoleta: "
                        + ", ".join(stale))

    def check_packaging(self):
        errs = []
        tools_payload = Path(self.args.tools_payload)
        if not tools_payload.is_file():
            errs.append(
                f"falta fuente única del payload de producción: {tools_payload}")
            self.check_sync_own_tools(errs)
            self.check("packaging", errs)
            return
        try:
            spec = importlib.util.spec_from_file_location(
                "compat_gate_tools_payload", tools_payload)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except (Exception, SystemExit) as exc:
            errs.append(f"no se pudo importar {tools_payload}: {exc}")
            self.check_sync_own_tools(errs)
            self.check("packaging", errs)
            return
        if not hasattr(mod, "PAYLOAD_BIN"):
            errs.append(f"{tools_payload} no expone PAYLOAD_BIN")
        required = self.required_payload_scripts()
        names = self.payload_bin_names(mod)
        missing = sorted(required - names)
        if missing:
            errs.append("PAYLOAD_BIN sin scripts requeridos: "
                        + ", ".join(missing))
        for script in sorted(required):
            if not (ROOT / "scripts" / script).is_file():
                errs.append(f"falta script requerido en scripts/: {script}")
        # Verifica que el CLI del payload generado incluye esos scripts.
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "payload"
            out.mkdir()
            r = subprocess.run(
                [sys.executable, str(tools_payload),
                 "--repo-root", str(ROOT), "--out", str(out),
                 "--version", "gate-test", "--arch", "aarch64"],
                capture_output=True, text=True)
            if r.returncode != 0:
                errs.append(
                    f"tools-payload build rc={r.returncode}: "
                    f"{(r.stderr or r.stdout).strip()[:160]}")
            else:
                for script in sorted(required):
                    dest = out / "nix/bin" / script
                    if not dest.is_file():
                        errs.append(f"payload generado sin nix/bin/{script}")
                    elif not os.access(dest, os.X_OK):
                        errs.append(f"payload nix/bin/{script} no ejecutable")
                meta = out / "nix-support/termux-meta"
                if not meta.is_file():
                    errs.append("payload generado sin nix-support/termux-meta")
                elif "pkg=termux-nix" not in meta.read_text(errors="replace"):
                    errs.append("termux-meta del payload sin pkg=termux-nix")
        self.check_sync_own_tools(errs)
        self.check("packaging", errs)

    def run(self):
        self.check_catalog_and_apps()
        self.check_editors_metadata()
        self.check_editors_wrappers()
        self.check_pkg_and_protection()
        self.activation_selftest()
        self.check_packaging()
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
    ap.add_argument("--tools-payload",
                    default=str(ROOT / "scripts/tools-payload.py"))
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
