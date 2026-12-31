#!/usr/bin/env python3
"""Tests M13: pkg sobre `nix profile` (backend moderno con Nix simulado).

No requieren Nix real: un fake `nix` implementa `profile list/add/remove/
rollback/upgrade` con manifest.json v3, generaciones y procedencia, y un
fake `nix-store --query --requisites` devuelve cierres declarados.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"
HOOK = ROOT / "scripts" / "termux-nix-profile-hook"

FAKE_NIX = r'''#!/usr/bin/env python3
import json, os, re, shutil, sys
from pathlib import Path

root = Path(os.environ.get("FAKE_NIX_ROOT", "/tmp/fake-nix"))
store = Path(os.environ["FAKE_STORE"])
profile_dir = Path(os.environ["FAKE_PROFILE_DIR"])
default_profile = profile_dir / "default"
system = os.environ.get("FAKE_SYSTEM", "x86_64-android")
log_path = root / "log.jsonl"
args = sys.argv[1:]


def run_port_hook(sub):
    if os.environ.get("TERMUX_NIX_NO_ACTIVATE") == "1":
        return
    hook = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr")) / "nix/bin/termux-nix-profile-hook"
    if not hook.is_file():
        return
    import subprocess
    env = dict(os.environ)
    for key in ("TERMUX_NIX_PROFILE_LOCKED", "TERMUX_NIX_NO_ACTIVATE"):
        env.pop(key, None)
    r = subprocess.run(["bash", str(hook), str(default_profile), sub], env=env)
    if r.returncode != 0:
        sys.exit(r.returncode)

def log(entry):
    entry.update({"argv": args})
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")

def flake_map():
    path = root / "flake-map.tsv"
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                out[parts[1]] = parts[2]
                out[parts[0]] = parts[2]
    return out

def resolve_installable(spec):
    fmap = flake_map()
    if spec.startswith("termux#"):
        attr = spec.split("#", 1)[1]
        if attr not in fmap:
            sys.exit(f"fake nix: atributo desconocido {spec}")
        path = fmap[attr]
        if not Path(path).is_dir():
            sys.exit(f"fake nix: output inexistente {path}")
        return ("flake", attr, path)
    if spec.startswith("/"):
        if not Path(spec).is_dir():
            sys.exit(f"fake nix: store path inexistente {spec}")
        return ("path", None, spec)
    sys.exit(f"fake nix: installable no soportado {spec}")

def resolve_profile(explicit=None):
    prof = Path(explicit) if explicit else default_profile
    link = prof
    seen = 0
    while link.is_symlink() and seen < 20:
        link = Path(os.path.normpath(str(link.parent / os.readlink(link))))
        seen += 1
    return prof, link

def load_manifest(profile):
    _prof, current = resolve_profile(profile)
    mf = current / "manifest.json"
    if mf.is_file():
        return json.loads(mf.read_text())
    return {"version": 3, "elements": {}}

def generation_links():
    out = []
    for p in profile_dir.glob("default-*-link"):
        m = re.match(r"default-(\d+)-link$", p.name)
        if m and p.is_symlink():
            out.append((int(m.group(1)), p))
    out.sort()
    return out

def next_generation_number():
    nums = [n for n, _p in generation_links()]
    return (nums[-1] + 1) if nums else 1

def build_generation(manifest):
    num = next_generation_number()
    gen = store / f"fakegen-{num}"
    if gen.exists():
        shutil.rmtree(gen)
    gen.mkdir(parents=True)
    for el in manifest.get("elements", {}).values():
        if not el.get("active", True):
            continue
        for sp in el.get("storePaths", []):
            src = Path(sp)
            if not src.is_dir():
                continue
            for f in sorted(src.rglob("*")):
                rel = f.relative_to(src)
                if rel.parts and rel.parts[0] == "nix-support":
                    continue
                dst = gen / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if f.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif f.is_symlink() or f.is_file():
                    if dst.exists() or dst.is_symlink():
                        dst.unlink()
                    os.symlink(str(f), str(dst))
    (gen / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    link = profile_dir / f"default-{num}-link"
    if link.exists() or link.is_symlink():
        link.unlink()
    os.symlink(str(gen), str(link))
    tmp = profile_dir / f".default.tmp.{os.getpid()}"
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    os.symlink(link.name, str(tmp))
    os.replace(str(tmp), str(default_profile))
    return gen

def element_name_for_path(path):
    base = Path(path).name
    parts = base.split("-", 1)
    name = parts[1] if len(parts) == 2 else base
    m = re.match(r"(.+?)(-\d.*)?$", name)
    return (m.group(1) if m else name) or base

cmd = args[0] if args else ""
if cmd == "build":
    specs = []
    i = 1
    while i < len(args):
        a = args[i]
        if a == "--option":
            i += 3
        elif a == "--priority":
            sys.exit("fake nix build: --priority no es una opción de build")
        elif a.startswith("-"):
            i += 1
        else:
            specs.append(a); i += 1
    outs = []
    for spec in specs:
        _kind, _attr, path = resolve_installable(spec)
        outs.append(path)
    log({"cmd": "build", "installables": specs})
    print("\n".join(outs))
    sys.exit(0)

if cmd == "profile" and len(args) >= 2:
    sub = args[1]
    profile = None
    rest = []
    remove_elements = []
    i = 2
    while i < len(args):
        a = args[i]
        if a == "--profile":
            profile = args[i + 1]; i += 2
        elif a == "--option":
            i += 3
        elif a == "--priority":
            i += 2
        elif a == "--remove-element":
            remove_elements.append(args[i + 1]); i += 2
        elif a == "--":
            i += 1
        elif a.startswith("-"):
            rest.append(a); i += 1
        else:
            rest.append(a); i += 1
    profile = profile or str(default_profile)
    if sub == "list":
        manifest = load_manifest(profile)
        log({"cmd": "profile list", "profile": profile})
        if "--json" in rest:
            print(json.dumps(manifest, sort_keys=True))
        else:
            for name, el in sorted(manifest.get("elements", {}).items()):
                print(name, " ".join(el.get("storePaths", [])))
        sys.exit(0)
    if sub == "add":
        manifest = load_manifest(profile)
        elems = manifest.setdefault("elements", {})
        for spec in remove_elements:
            if spec in elems:
                del elems[spec]
            else:
                for _name, _el in list(elems.items()):
                    if spec in _el.get("storePaths", []):
                        del elems[_name]
                        break
        for spec in rest:
            kind, attr, path = resolve_installable(spec)
            el = {"storePaths": [path], "active": True, "priority": 5}
            if kind == "flake":
                name = attr
                el["attrPath"] = f"packages.{system}.{attr}"
                el["originalUrl"] = "flake:termux"
                el["url"] = "path:" + str(root / "flake-dir")
            else:
                name = element_name_for_path(path)
                existing = None
                for k, v in elems.items():
                    if v.get("storePaths") == [path]:
                        existing = k
                if existing:
                    continue
            old = elems.get(name)
            if old and old.get("originalUrl") == el.get("originalUrl") \
                    and old.get("attrPath") == el.get("attrPath") \
                    and old.get("storePaths") == el.get("storePaths"):
                continue
            if old and old.get("storePaths") != el.get("storePaths") \
                    and old.get("attrPath") == el.get("attrPath") \
                    and old.get("originalUrl") == el.get("originalUrl"):
                # Nix real avisa "already added" y no actualiza.
                continue
            elems[name] = el
        log({"cmd": "profile add", "profile": profile, "installables": rest,
             "remove_elements": remove_elements})
        build_generation(manifest)
        run_port_hook("add")
        sys.exit(0)
    if sub == "remove":
        manifest = load_manifest(profile)
        elems = manifest.setdefault("elements", {})
        matched = []
        for name in list(elems):
            el = elems[name]
            for spec in rest:
                if spec == name or spec in el.get("storePaths", []):
                    matched.append(name)
                    break
        for name in set(matched):
            del elems[name]
        log({"cmd": "profile remove", "profile": profile,
             "elements": rest, "removed": sorted(set(matched))})
        build_generation(manifest)
        run_port_hook("remove")
        sys.exit(0)
    if sub == "rollback":
        current = None
        if default_profile.is_symlink():
            target = Path(os.readlink(default_profile))
            m = re.match(r"default-(\d+)-link$", target.name)
            if m:
                current = int(m.group(1))
        candidates = [n for n, _p in generation_links() if current is None or n < current]
        if not candidates:
            sys.exit("fake nix: no hay generación anterior")
        dst = f"default-{max(candidates)}-link"
        tmp = profile_dir / f".default.tmp.{os.getpid()}"
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
        os.symlink(dst, str(tmp))
        os.replace(str(tmp), str(default_profile))
        log({"cmd": "profile rollback", "profile": profile, "to": dst})
        run_port_hook("rollback")
        sys.exit(0)
    if sub == "upgrade":
        manifest = load_manifest(profile)
        elems = manifest.setdefault("elements", {})
        fmap = flake_map()
        changed = False
        for name, el in elems.items():
            if "attrPath" not in el:
                continue
            if "--all" not in rest and name not in rest:
                continue
            attr = el["attrPath"].split(".")[-1]
            if attr not in fmap:
                continue
            new_path = fmap[attr]
            if el.get("storePaths") != [new_path]:
                el["storePaths"] = [new_path]
                changed = True
        log({"cmd": "profile upgrade", "profile": profile, "elements": rest})
        if changed:
            build_generation(manifest)
            run_port_hook("upgrade")
        sys.exit(0)
sys.exit(f"fake nix: orden no soportada {args}")
'''

FAKE_NIX_STORE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
root = Path(os.environ.get("FAKE_NIX_ROOT", "/tmp/fake-nix"))
closure_path = root / "closure.json"
closure = json.loads(closure_path.read_text()) if closure_path.is_file() else {}
args = sys.argv[1:]
if "--query" in args and "--requisites" in args:
    paths = [a for a in args if a.startswith("/")]
    out = []
    seen = set()
    def visit(p):
        if p in seen:
            return
        seen.add(p)
        out.append(p)
        for dep in closure.get(p, []):
            visit(dep)
    for p in paths:
        visit(p)
    for p in out:
        print(p)
    sys.exit(0)
sys.exit(f"fake nix-store: orden no soportada {args}")
'''


class ModernBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.prefix = self.base / "usr"
        self.nix_root = self.prefix / "nix"
        self.store = self.nix_root / "store"
        self.conf = self.nix_root / "etc"
        self.state = self.nix_root / "var" / "lib" / "termux-nix"
        self.profiles = self.nix_root / "var" / "nix" / "profiles"
        for d in (self.store, self.conf, self.state, self.profiles,
                  self.prefix / "bin", self.nix_root / "bin"):
            d.mkdir(parents=True, exist_ok=True)
        self.fake_root = self.base / "fake"
        self.fake_root.mkdir()
        self.flake_dir = self.conf / "current" / "termux-flake"
        self.flake_dir.mkdir(parents=True)
        (self.flake_dir / "flake.nix").write_text("{}\n")
        (self.nix_root / "etc" / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n"
            "substituters = https://example.invalid/cache\n"
            f"system = x86_64-android\n")
        # Fake nix / nix-store estables en $PREFIX/bin (fuera de generaciones).
        self.nix = self.prefix / "bin" / "nix"
        self.nix.write_text(FAKE_NIX)
        self.nix.chmod(0o755)
        ns = self.prefix / "bin" / "nix-store"
        ns.write_text(FAKE_NIX_STORE)
        ns.chmod(0o755)
        # Motor de activación real.
        engine = self.nix_root / "bin" / "termux-nix-activate"
        source = (ROOT / "scripts" / "termux-nix-activate").read_text()
        engine.write_text(source.replace(
            "#!/data/data/com.termux/files/usr/bin/bash",
            "#!/usr/bin/env bash", 1))
        engine.chmod(0o755)
        self.engine = engine
        shutil.copy2(HOOK, self.nix_root / "bin" / "termux-nix-profile-hook")
        (self.nix_root / "bin" / "termux-nix-profile-hook").chmod(0o755)
        closure_py = ROOT / "scripts" / "termux-nix-closure.py"
        shutil.copy2(closure_py, self.nix_root / "bin" / "termux-nix-closure.py")
        (self.nix_root / "bin" / "termux-nix-closure.py").chmod(0o755)
        # Generación inicial vacía (como el perfil del bootstrap).
        self.gen1 = self.store / "fakegen-1"
        self.gen1.mkdir()
        (self.gen1 / "manifest.json").write_text(
            json.dumps({"version": 3, "elements": {}}))
        (self.profiles / "default-1-link").symlink_to(self.gen1)
        (self.profiles / "default").symlink_to("default-1-link")
        self.profile = self.profiles / "default"
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "HOME": str(self.base / "home"),
            "PATH": f"{self.prefix / 'bin'}:{os.environ['PATH']}",
            "FAKE_NIX_ROOT": str(self.fake_root),
            "FAKE_STORE": str(self.store),
            "FAKE_PROFILE_DIR": str(self.profiles),
            "FAKE_SYSTEM": "x86_64-android",
            "TERMUX_NIX_TIMING": "1",
        }
        (self.base / "home").mkdir()

    def add_pkg(self, name, version, dirname, files=None, control=None,
                meta_pkg=None):
        p = self.store / dirname
        (p / "bin").mkdir(parents=True)
        for fname, body in (files or {name: f"#!/bin/sh\necho {name}\n"}).items():
            (p / "bin" / fname).write_text(body)
            (p / "bin" / fname).chmod(0o755)
        (p / "nix-support").mkdir()
        (p / "nix-support" / "termux-meta").write_text(
            f"pkg={meta_pkg or name}\nversion={version}\narch=x86_64\n")
        for kind, body in (control or {}).items():
            (p / "nix-support" / "control").mkdir(exist_ok=True)
            (p / "nix-support" / "control" / kind).write_text(body)
        return p

    def set_catalog(self, rows):
        (self.conf / "catalog.tsv").write_text(
            "".join(f"{n}\t{v}\t{p}\n" for n, v, p in rows))

    def set_flake_map(self, rows):
        (self.fake_root / "flake-map.tsv").write_text(
            "".join(f"{n}\t{n}\t{p}\n" for n, _v, p in rows))
        (self.flake_dir / "packages.tsv").write_text(
            "".join(f"{n}\t{n}\t{p}\n" for n, _v, p in rows))

    def set_closure(self, mapping):
        (self.fake_root / "closure.json").write_text(json.dumps(mapping))

    def log_entries(self):
        path = self.fake_root / "log.jsonl"
        if not path.is_file():
            return []
        return [json.loads(l) for l in path.read_text().splitlines() if l]

    def clear_log(self):
        path = self.fake_root / "log.jsonl"
        if path.exists():
            path.unlink()

    def run_pkg(self, *args, check=True):
        r = subprocess.run(["bash", str(SCRIPT), "pkg", *args],
                           capture_output=True, text=True, env=self.env)
        if check and r.returncode != 0:
            self.fail(f"pkg {' '.join(args)} falló ({r.returncode}):\n"
                      f"{r.stdout}\n{r.stderr}")
        return r

    def run_raw(self, *args, check=True):
        r = subprocess.run(["bash", str(SCRIPT), *args],
                           capture_output=True, text=True, env=self.env)
        if check and r.returncode != 0:
            self.fail(f"termux-nix {' '.join(args)} falló:\n{r.stdout}\n{r.stderr}")
        return r

    def profile_json(self):
        r = subprocess.run([str(self.nix), "profile", "list", "--profile",
                            str(self.profile), "--json"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def link_text(self, name="default"):
        return os.readlink(self.profiles / name)

    def install_base_hello(self):
        hello = self.add_pkg("hello", "2.12.3-1",
                             "a" * 32 + "-termux-hello-2.12.3-1-x86_64")
        dep = self.add_pkg("libfoo", "1.0",
                           "b" * 32 + "-termux-libfoo-1.0-x86_64",
                           files={"libfoo.so": "fake"})
        self.set_catalog([("hello", "2.12.3-1", hello)])
        self.set_flake_map([("hello", "2.12.3-1", hello)])
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        return hello, dep


class PkgModernTests(ModernBase):
    def test_pkg_install_usa_nix_profile_y_una_sola_generacion(self):
        hello, dep = self.install_base_hello()
        self.run_pkg("install", "hello")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(len(adds), 1, adds)
        installables = adds[0]["installables"]
        self.assertIn("termux#hello", installables)
        self.assertIn(str(dep), installables)
        self.assertNotIn(str(hello), installables)
        manifest = self.profile_json()
        hello_el = manifest["elements"]["hello"]
        self.assertEqual(hello_el["attrPath"], "packages.x86_64-android.hello")
        self.assertEqual(hello_el["originalUrl"], "flake:termux")
        self.assertEqual(hello_el["storePaths"], [str(hello)])
        # Cierre añadido como elemento store-path; activación materializó el prefijo.
        all_paths = [p for el in manifest["elements"].values()
                     for p in el["storePaths"]]
        self.assertEqual(sorted(all_paths), sorted([str(hello), str(dep)]))
        self.assertTrue((self.prefix / "bin" / "hello").is_symlink())
        out = subprocess.run([str(self.prefix / "bin" / "hello")],
                             capture_output=True, text=True)
        self.assertIn("hello", out.stdout)
        # pkg list-installed lee el mismo perfil
        listed = self.run_pkg("list-installed").stdout.split()
        self.assertIn("hello", listed)
        self.assertIn("libfoo", listed)

    def test_nix_profile_add_visible_desde_pkg_sin_reiniciar(self):
        hello, _dep = self.install_base_hello()
        r = subprocess.run([str(self.nix), "profile", "add", "--profile",
                            str(self.profile), "termux#hello"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        listed = self.run_pkg("list-installed").stdout.split()
        self.assertIn("hello", listed)
        self.assertEqual(self.profile_json()["elements"]["hello"]["storePaths"],
                         [str(hello)])

    def test_remove_cruzado_y_essential(self):
        hello, _dep = self.install_base_hello()
        self.run_pkg("install", "hello")
        # Eliminar con la CLI nativa y comprobar pkg list-installed.
        r = subprocess.run([str(self.nix), "profile", "remove", "--profile",
                            str(self.profile), "hello"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("hello", self.run_pkg("list-installed").stdout.split())
        # Reinstalar y eliminar remotamente con pkg remove.
        self.run_pkg("install", "hello")
        self.run_pkg("remove", "hello")
        self.assertNotIn("hello", self.profile_json()["elements"])
        removes = [e for e in self.log_entries()
                   if e.get("cmd") == "profile remove"]
        self.assertTrue(removes)
        self.assertIn("hello", removes[-1]["elements"])
        # Essential no se elimina sin --force.
        self.run_pkg("install", "hello")
        (self.conf / "essential.txt").write_text("hello\n")
        r = self.run_pkg("remove", "hello", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Essential", r.stderr)
        self.run_pkg("remove", "hello", "--force")
        self.assertNotIn("hello", self.profile_json()["elements"])

    def test_rollback_nativo_y_activacion(self):
        hello, dep = self.install_base_hello()
        second = self.add_pkg("second", "5.3", "c" * 32 + "-termux-second-5.3-x86_64",
                              files={"second": "#!/bin/sh\necho second\n"})
        self.set_catalog([("hello", "2.12.3-1", hello),
                          ("second", "5.3", second)])
        self.set_flake_map([("hello", "2.12.3-1", hello),
                            ("second", "5.3", second)])
        self.set_closure({str(hello): [str(dep)], str(dep): [],
                          str(second): []})
        self.run_pkg("install", "hello")
        self.run_pkg("install", "second")
        self.assertTrue((self.prefix / "bin" / "second").is_symlink())
        self.run_pkg("rollback")
        self.assertTrue(any(e.get("cmd") == "profile rollback"
                            for e in self.log_entries()))
        listed = self.run_pkg("list-installed").stdout.split()
        self.assertIn("hello", listed)
        self.assertNotIn("second", listed)
        self.assertFalse((self.prefix / "bin" / "second").exists()
                         or (self.prefix / "bin" / "second").is_symlink())
        # Rollback nativo directo también es visible para pkg.
        r = subprocess.run([str(self.nix), "profile", "rollback", "--profile",
                            str(self.profile)],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_pkg("list-installed").stdout.strip(), "")

    def test_sin_flake_entry_usa_store_path(self):
        hello, dep = self.install_base_hello()
        self.set_flake_map([])  # catálogo con paquete no expuesto en el flake
        (self.flake_dir / "packages.tsv").write_text("")
        self.run_pkg("install", "hello")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(len(adds), 1)
        self.assertIn(str(hello), adds[0]["installables"])
        self.assertIn(str(dep), adds[0]["installables"])
        self.assertNotIn("termux#hello", adds[0]["installables"])
        self.assertIn(str(hello),
                      [p for el in self.profile_json()["elements"].values()
                       for p in el["storePaths"]])

    def test_install_rechaza_colision_de_archivos_y_revierte(self):
        alpha = self.add_pkg("alpha", "1.0",
                             "a" * 32 + "-termux-alpha-1.0-x86_64",
                             files={"shared": "#!/bin/sh\necho alpha\n"})
        beta = self.add_pkg("beta", "1.0",
                            "b" * 32 + "-termux-beta-1.0-x86_64",
                            files={"shared": "#!/bin/sh\necho beta\n"})
        self.set_catalog([("alpha", "1.0", alpha), ("beta", "1.0", beta)])
        self.set_flake_map([("alpha", "1.0", alpha), ("beta", "1.0", beta)])
        self.set_closure({str(alpha): [], str(beta): []})
        self.run_pkg("install", "alpha")
        before_target = os.readlink(self.profile)
        before_links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        linked = self.prefix / "bin" / "shared"
        self.assertTrue(linked.is_symlink())
        r = self.run_pkg("install", "beta", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conflicto de archivos", r.stderr)
        self.assertEqual(os.readlink(self.profile), before_target)
        self.assertEqual(sorted(p.name for p in self.profiles.glob("default-*-link")),
                         before_links)
        # El prefijo sigue enlazado al paquete previo, no al rechazado.
        self.assertEqual(os.path.realpath(linked),
                         os.path.realpath(alpha / "bin" / "shared"))

    def test_install_rechaza_misma_version_procedencia_abi(self):
        old = self.add_pkg("foo-old", "1.0",
                           "c" * 32 + "-termux-foo-1.0-x86_64",
                           meta_pkg="foo")
        new = self.add_pkg("foo-new", "2.0",
                           "d" * 32 + "-termux-foo-2.0-x86_64",
                           meta_pkg="foo")
        with (old / "nix-support" / "termux-meta").open("a") as fh:
            fh.write("url=https://example.invalid/termux-main/foo.deb\n")
        with (new / "nix-support" / "termux-meta").open("a") as fh:
            fh.write("url=https://example.invalid/termux-glibc/foo.deb\n")
        self.set_catalog([("foo-old", "1.0", old),
                          ("foo-new", "2.0", new)])
        self.set_flake_map([("foo-old", "1.0", old),
                            ("foo-new", "2.0", new)])
        self.set_closure({str(old): [], str(new): []})
        r = self.run_pkg("install", "foo-old", "foo-new", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conflicto de versión/procedencia", r.stderr)
        self.assertIn("ABI/procedencia incompatible", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse((self.prefix / "bin" / "foo-old").exists())

    def test_install_rechaza_dependencia_incumplida(self):
        app = self.add_pkg("app", "1.0",
                           "e" * 32 + "-termux-app-1.0-x86_64",
                           files={"app": "#!/bin/sh\necho app\n"},
                           control={"depends": "libmissing (>= 2.0)"})
        self.set_catalog([("app", "1.0", app)])
        self.set_flake_map([("app", "1.0", app)])
        self.set_closure({str(app): []})
        r = self.run_pkg("install", "app", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("dependencia:", r.stderr)
        self.assertIn("libmissing", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse((self.prefix / "bin" / "app").exists())

    def test_s2_en_perfil_no_materializa_prefijo_ni_cierre(self):
        hello, dep = self.install_base_hello()
        s2 = self.add_pkg("s2tool", "1.0",
                          "f" * 32 + "-termux-s2tool-1.0-x86_64",
                          files={"s2tool": "#!/bin/sh\necho s2\n"})
        (s2 / "nix-support" / "termux-s2").write_text("1.0\n")
        s2dep = self.add_pkg("s2dep", "1.0",
                             "1" * 32 + "-termux-s2dep-1.0-x86_64",
                             files={"s2lib.so": "x"})
        self.set_catalog([("hello", "2.12.3-1", hello),
                          ("s2tool", "1.0", s2)])
        self.set_flake_map([("hello", "2.12.3-1", hello),
                            ("s2tool", "1.0", s2)])
        self.set_closure({str(hello): [str(dep)], str(dep): [],
                          str(s2): [str(s2dep)], str(s2dep): []})
        self.run_pkg("install", "hello", "s2tool")
        manifest = self.profile_json()
        paths = [p for el in manifest["elements"].values()
                 for p in el["storePaths"]]
        self.assertIn(str(s2), paths)
        self.assertIn(str(hello), paths)
        self.assertIn(str(dep), paths)
        self.assertNotIn(str(s2dep), paths)
        # S1 se materializa; S2 queda autónomo en el store.
        self.assertTrue((self.prefix / "bin" / "hello").is_symlink())
        self.assertFalse((self.prefix / "bin" / "s2tool").exists()
                         or (self.prefix / "bin" / "s2tool").is_symlink())

    def test_install_prioridad_no_la_pasa_a_build(self):
        hello, dep = self.install_base_hello()
        self.run_pkg("install", "--priority", "1", "hello")
        manifest = self.profile_json()
        self.assertEqual(manifest["elements"]["hello"]["storePaths"],
                         [str(hello)])
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(adds[-1]["installables"][0], "termux#hello")

    def test_fallo_activacion_limpia_generation_nueva(self):
        hello, dep = self.install_base_hello()
        second = self.add_pkg("second", "5.3",
                              "c" * 32 + "-termux-second-5.3-x86_64",
                              files={"second": "#!/bin/sh\necho second\n"})
        self.set_catalog([("hello", "2.12.3-1", hello),
                          ("second", "5.3", second)])
        self.set_flake_map([("hello", "2.12.3-1", hello),
                            ("second", "5.3", second)])
        self.set_closure({str(hello): [str(dep)], str(dep): [],
                          str(second): []})
        self.run_pkg("install", "hello")
        before_target = os.readlink(self.profile)
        before_links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        engine_body = self.engine.read_text()
        self.engine.write_text("#!/bin/sh\nexit 1\n")
        r = self.run_pkg("install", "second", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), before_target)
        self.assertEqual(sorted(p.name for p in self.profiles.glob("default-*-link")),
                         before_links)
        # El siguiente alta y rollback no ven generations huérfanas.
        self.engine.write_text(engine_body)
        self.engine.chmod(0o755)
        self.run_pkg("install", "second")
        self.run_pkg("rollback")
        listed = self.run_pkg("list-installed").stdout.split()
        self.assertIn("hello", listed)
        self.assertNotIn("second", listed)

    def test_fallo_remove_limpia_generation(self):
        hello, dep = self.install_base_hello()
        self.run_pkg("install", "hello")
        before_target = os.readlink(self.profile)
        before_links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        engine_body = self.engine.read_text()
        self.engine.write_text("#!/bin/sh\nexit 1\n")
        self.engine.chmod(0o755)
        r = self.run_pkg("remove", "hello", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), before_target)
        self.assertEqual(sorted(p.name for p in self.profiles.glob("default-*-link")),
                         before_links)
        self.engine.write_text(engine_body)
        self.engine.chmod(0o755)
        self.run_pkg("remove", "hello")
        self.assertNotIn("hello", self.run_pkg("list-installed").stdout.split())

    def test_lock_reintenta_si_nix_desnlaza_el_lock(self):
        # Simula a Nix tomando default.lock, desenlazándolo y creando otro
        # nuevo retenido: el pkg debe reintentar y esperar el lock vigente.
        import fcntl
        import time
        lock_path = self.profiles / "default.lock"
        lib = self.base / "lib.sh"
        src = SCRIPT.read_text().replace('\nmain "$@"\n', "\n")
        lib.write_text(src)
        old_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(old_fd, fcntl.LOCK_EX)
        child = subprocess.Popen(
            ["bash", "-c",
             f'source "{lib}"; lock_acquire; date +%s%N; lock_release'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=self.env)
        time.sleep(0.3)
        lock_path.unlink()
        new_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(new_fd, fcntl.LOCK_EX)
        os.close(old_fd)  # el inodo viejo queda libre pero desenlazado
        t0 = time.monotonic()
        time.sleep(1.0)
        os.close(new_fd)
        out, err = child.communicate(timeout=10)
        elapsed = time.monotonic() - t0
        self.assertEqual(child.returncode, 0, err)
        self.assertGreaterEqual(elapsed, 0.8,
                                "pkg aceptó el flock sobre un inodo desenlazado")

    def test_upgrade_selectivo_por_paquete_no_toca_otros(self):
        hello, dep = self.install_base_hello()
        second = self.add_pkg("second", "1.0",
                              "c" * 32 + "-termux-second-1.0-x86_64",
                              files={"second": "#!/bin/sh\necho second1\n"})
        self.set_catalog([("hello", "2.12.3-1", hello),
                          ("second", "1.0", second)])
        self.set_flake_map([("hello", "2.12.3-1", hello),
                            ("second", "1.0", second)])
        self.set_closure({str(hello): [str(dep)], str(dep): [],
                          str(second): []})
        self.run_pkg("install", "hello")
        self.run_pkg("install", "second")
        hello2 = self.add_pkg("hello", "2.13.0",
                              "d" * 32 + "-termux-hello-2.13.0-1-x86_64",
                              files={"hello": "#!/bin/sh\necho hello2\n"})
        second2 = self.add_pkg("second", "2.0",
                               "e" * 32 + "-termux-second-2.0-x86_64",
                               files={"second": "#!/bin/sh\necho second2\n"})
        self.set_catalog([("hello", "2.13.0", hello2),
                          ("second", "2.0", second2)])
        self.set_flake_map([("hello", "2.13.0", hello2),
                            ("second", "2.0", second2)])
        self.set_closure({str(hello2): [str(dep)], str(dep): [],
                          str(second2): []})
        self.clear_log()
        out = self.run_pkg("upgrade", "hello")
        self.assertIn("actualiza hello", out.stdout)
        self.assertNotIn("actualiza second", out.stdout)
        paths = sorted(p for el in self.profile_json()["elements"].values()
                       for p in el["storePaths"])
        self.assertIn(str(hello2), paths)
        self.assertIn(str(second), paths)
        self.assertNotIn(str(hello), paths)
        self.assertNotIn(str(second2), paths)
        # La actualización del otro paquete funciona por separado.
        out = self.run_pkg("upgrade", "second")
        self.assertIn("actualiza second", out.stdout)
        self.assertNotIn("actualiza hello", out.stdout)
        paths = sorted(p for el in self.profile_json()["elements"].values()
                       for p in el["storePaths"])
        self.assertIn(str(second2), paths)
        # Un nombre no instalado falla cerrado y no reescribe el perfil.
        before = os.readlink(self.profile)
        r = self.run_pkg("upgrade", "no-existe", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no instalado: no-existe", r.stderr)
        self.assertEqual(os.readlink(self.profile), before)

    def test_upgrade_no_sube_misma_version_si_cambia_el_path(self):
        hello, dep = self.install_base_hello()
        self.run_pkg("install", "hello")
        hello_rebuild = self.add_pkg(
            "hello", "2.12.3-1", "f" * 32 + "-termux-hello-2.12.3-1-x86_64",
            files={"hello": "#!/bin/sh\necho rebuilt\n"})
        self.set_catalog([("hello", "2.12.3-1", hello_rebuild)])
        self.set_flake_map([("hello", "2.12.3-1", hello_rebuild)])
        self.set_closure({str(hello): [str(dep)], str(dep): [],
                          str(hello_rebuild): []})
        out = self.run_pkg("upgrade")
        self.assertIn("todo está ya en la versión del catálogo", out.stderr)
        manifest = self.profile_json()
        self.assertEqual(manifest["elements"]["hello"]["storePaths"],
                         [str(hello)])

    def test_upgrade_deja_una_sola_generacion_visible_y_conserva_procedencia(self):
        hello, dep1 = self.install_base_hello()
        self.run_pkg("install", "hello")
        links_after_install = sorted(p.name for p in self.profiles.glob("default-*-link"))
        self.assertEqual(links_after_install,
                         ["default-1-link", "default-2-link"])
        hello2 = self.add_pkg("hello", "2.13.0",
                              "d" * 32 + "-termux-hello-2.13.0-1-x86_64",
                              files={"hello": "#!/bin/sh\necho hello2\n"})
        dep2 = self.add_pkg("libfoo", "2.0",
                            "e" * 32 + "-termux-libfoo-2.0-x86_64",
                            files={"libfoo.so": "fake2"})
        self.set_catalog([("hello", "2.13.0", hello2),
                          ("libfoo", "2.0", dep2)])
        self.set_flake_map([("hello", "2.13.0", hello2)])
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello2}\n")
        self.set_closure({str(hello2): [str(dep2)], str(dep2): []})
        self.clear_log()
        out = self.run_pkg("upgrade")
        self.assertIn("actualiza hello", out.stdout)
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertTrue(adds)
        # Una sola generación nueva visible; sin intermedios.
        links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        self.assertEqual(len(links), 3, links)
        self.assertIn("default-1-link", links)
        self.assertIn("default-2-link", links)
        self.assertIn(os.readlink(self.profile), links)
        manifest = self.profile_json()
        paths = sorted(p for el in manifest["elements"].values()
                       for p in el["storePaths"])
        self.assertEqual(paths, sorted([str(hello2), str(dep2)]))
        self.assertEqual(manifest["elements"]["hello"]["attrPath"],
                         "packages.x86_64-android.hello")
        # rollback vuelve a la generación previa (v1) y se activa.
        self.run_pkg("rollback")
        manifest = self.profile_json()
        paths = sorted(p for el in manifest["elements"].values()
                       for p in el["storePaths"])
        self.assertEqual(paths, sorted([str(hello), str(dep1)]))
        self.assertTrue((self.prefix / "bin" / "hello").is_symlink())

    def test_upgrade_sin_cierre_no_repite_profile_list(self):
        # Sin dependencias nuevas, el upgrade reutiliza la caché del perfil
        # tras el add final: no debe lanzar un `nix profile list` extra.
        hello, _dep = self.install_base_hello()
        self.run_pkg("install", "hello")
        hello2 = self.add_pkg("hello", "2.13.0",
                              "d" * 32 + "-termux-hello-2.13.0-1-x86_64",
                              files={"hello": "#!/bin/sh\necho hello2\n"})
        self.set_catalog([("hello", "2.13.0", hello2)])
        self.set_flake_map([("hello", "2.13.0", hello2)])
        self.set_closure({str(hello2): [], str(hello): []})
        self.clear_log()
        out = self.run_pkg("upgrade")
        self.assertIn("actualiza hello", out.stdout)
        lists = [e for e in self.log_entries()
                 if e.get("cmd") == "profile list"]
        self.assertLessEqual(len(lists), 2,
                             f"profile list redundante en upgrade: {lists}")
        manifest = self.profile_json()
        self.assertEqual(manifest["elements"]["hello"]["storePaths"],
                         [str(hello2)])


    def test_upgrade_plan_combinado_batch_sin_remove_intermedio(self):
        # PERF-005: upgrade con reemplazo de paquete aplica la retirada y el
        # alta en la misma mutación nativa; sin `profile remove` intermedio.
        hello, dep1 = self.install_base_hello()
        self.run_pkg("install", "hello")
        hello2 = self.add_pkg(
            "hello", "2.13.0", "d" * 32 + "-termux-hello-2.13.0-1-x86_64",
            files={"hello": "#!/bin/sh\necho hello2\n"})
        self.set_catalog([("hello", "2.13.0", hello2)])
        self.set_flake_map([("hello", "2.13.0", hello2)])
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello2}\n")
        self.set_closure({str(hello2): [], str(dep1): []})
        self.clear_log()
        out = self.run_pkg("upgrade")
        self.assertIn("actualiza hello", out.stdout)
        entries = self.log_entries()
        self.assertFalse(
            [e for e in entries if e.get("cmd") == "profile remove"],
            entries)
        adds = [e for e in entries if e.get("cmd") == "profile add"]
        self.assertEqual(len(adds), 1, adds)
        self.assertIn("hello", adds[0].get("remove_elements", []))
        self.assertIn("termux#hello", adds[0]["installables"])
        paths = sorted(p for el in self.profile_json()["elements"].values()
                       for p in el["storePaths"])
        self.assertEqual(paths, sorted([str(hello2), str(dep1)]))
        self.run_pkg("rollback")
        paths = sorted(p for el in self.profile_json()["elements"].values()
                       for p in el["storePaths"])
        self.assertEqual(paths, sorted([str(hello), str(dep1)]))


class ClosurePlanIntegrationTests(ModernBase):
    """P0.A: E2/E5 resueltos antes de `nix profile add` (sin colisión)."""

    def test_e5_termux_tools_misma_version_distinto_cierre_se_conserva(self):
        a = self.add_pkg("termux-tools", "1.46.0+really1.45.0-1",
                         "1" * 32 + "-termux-termux-tools-1.46.0+really1.45.0-1-x86_64",
                         files={"chsh": "#!/bin/sh\necho chsh\n"})
        b = self.add_pkg("termux-tools", "1.46.0+really1.45.0-1",
                         "2" * 32 + "-termux-termux-tools-1.46.0+really1.45.0-1-x86_64",
                         files={"chsh": "#!/bin/sh\necho chsh\n"})
        for p, curl in ((a, "/store/curlA"), (b, "/store/curlB")):
            with (p / "nix-support" / "termux-meta").open("a") as fh:
                fh.write("url=https://example.invalid/termux-main/tools.deb\n"
                         "sha256=deadbeef\n")
            (p / "nix-support" / "termux-deps").write_text(curl + "\n")
        app = self.add_pkg("app", "1.0", "a" * 32 + "-termux-app-1.0-x86_64",
                           files={"app": "#!/bin/sh\necho app\n"},
                           control={"depends": "termux-tools\n"})
        app_dep = self.add_pkg("appdep", "1.0", "b" * 32 + "-termux-appdep-1.0-x86_64",
                               files={"lib": "x"})
        self.set_catalog([("termux-tools", "1.46.0+really1.45.0-1", a),
                          ("app", "1.0", app)])
        self.set_flake_map([])
        self.set_closure({str(a): [], str(app): [str(b), str(app_dep)],
                          str(b): [], str(app_dep): []})
        self.run_pkg("install", "termux-tools")
        self.clear_log()
        self.run_pkg("install", "app")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertTrue(adds, adds)
        inst = adds[-1]["installables"]
        self.assertIn(str(app), inst)
        self.assertIn(str(app_dep), inst)
        self.assertNotIn(str(b), inst, "no debe añadirse la instancia duplicada")
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el.get("storePaths", [])]
        self.assertIn(str(a), paths)
        self.assertNotIn(str(b), paths)
        self.assertTrue((self.prefix / "bin" / "chsh").is_symlink())

    def test_e2_libsodium_activo_mas_nuevo_omite_viejo_del_cierre(self):
        new = self.add_pkg("libsodium", "1.0.23",
                           "c" * 32 + "-termux-libsodium-1.0.23-x86_64",
                           files={"libsodium.so": "new"})
        old = self.add_pkg("libsodium", "1.0.22-1",
                           "d" * 32 + "-termux-libsodium-1.0.22-1-x86_64",
                           files={"libsodium.so": "old"})
        vim = self.add_pkg("vim", "9.1", "e" * 32 + "-termux-vim-9.1-x86_64",
                           files={"vim": "#!/bin/sh\necho vim\n"},
                           control={"depends": "libsodium (>= 1.0.18)\n"})
        self.set_catalog([("libsodium", "1.0.23", new),
                          ("vim", "9.1", vim)])
        self.set_flake_map([])
        self.set_closure({str(new): [], str(old): [],
                          str(vim): [str(old), str(new)]})
        self.run_pkg("install", "libsodium")
        self.clear_log()
        self.run_pkg("install", "vim")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertTrue(adds, adds)
        inst = adds[-1]["installables"]
        self.assertIn(str(vim), inst)
        self.assertNotIn(str(old), inst)
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el.get("storePaths", [])]
        self.assertIn(str(new), paths)
        self.assertNotIn(str(old), paths)
        self.assertTrue((self.prefix / "bin" / "vim").is_symlink())


class HookTests(ModernBase):
    def setUp(self):
        super().setUp()
        # Perfil con activación previa: gen1 activo, gen2 nuevo.
        self.gen2 = self.store / "fakegen-2"
        (self.gen2 / "bin").mkdir(parents=True)
        self.hello, self.dep = self.install_base_hello()
        (self.gen2 / "bin" / "hello").symlink_to(
            self.hello / "bin" / "hello")
        (self.gen2 / "manifest.json").write_text(json.dumps({
            "version": 3,
            "elements": {"hello": {
                "storePaths": [str(self.hello)], "active": True, "priority": 5,
                "attrPath": "packages.x86_64-android.hello",
                "originalUrl": "flake:termux"}}}))
        (self.profiles / "default-2-link").symlink_to(self.gen2)
        (self.profiles / "default").unlink()
        (self.profiles / "default").symlink_to("default-2-link")
        (self.state / "activation.current").write_text(str(self.gen1) + "\n")
        (self.state / "activation.tsv").write_text(
            "kind\tpath\tsource\tsha256\tbackup\n")
        self.engine.write_text(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' \"$*\" >> \"$FAKE_ENGINE_LOG\"\n"
            "if [ -f \"$FAKE_ENGINE_FAIL\" ]; then exit 1; fi\n"
            "exit 0\n")
        self.engine.chmod(0o755)
        self.engine_log = self.fake_root / "engine.log"
        self.env.update({"FAKE_ENGINE_LOG": str(self.engine_log),
                         "FAKE_ENGINE_FAIL": str(self.fake_root / "fail")})

    def run_hook(self, *args, profile=None, check=True, pass_fds=()):
        r = subprocess.run(["bash", str(HOOK), profile or str(self.profile),
                            *args],
                           capture_output=True, text=True, env=self.env,
                           pass_fds=tuple(pass_fds))
        if check and r.returncode != 0:
            self.fail(f"hook falló: {r.stderr}")
        return r

    def test_solo_actua_sobre_perfil_por_defecto(self):
        r = self.run_hook("add", profile=str(self.base / "otro-perfil"))
        self.assertEqual(r.returncode, 0)
        self.assertFalse(self.engine_log.exists())

    def test_hook_falla_cerrado_con_lock_externo_de_bootstrap_ocupado(self):
        import fcntl
        ext = self.prefix.parent / f".{self.prefix.name}.bootstrap.lock"
        fh = open(ext, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            journal = self.state / "activation.tsv"
            journal_before = journal.read_text()
            current = self.state / "activation.current"
            current_before = current.read_text()
            link_before = os.readlink(self.profile)
            r = self.run_hook("remove", check=False)
            self.assertNotEqual(r.returncode, 0,
                                "el hook debe fallar con bootstrap en curso")
            self.assertIn("bootstrap transaction in progress", r.stderr)
            self.assertEqual(journal.read_text(), journal_before)
            self.assertEqual(current.read_text(), current_before)
            self.assertEqual(os.readlink(self.profile), link_before)
            self.assertFalse(self.engine_log.exists(),
                             "no debe activarse nada con bootstrap en curso")
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_hook_respeta_lock_externo_ya_poseido_por_el_llamador(self):
        import fcntl
        ext = self.prefix.parent / f".{self.prefix.name}.bootstrap.lock"
        fh = open(ext, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        old_flag = self.env.get("TERMUX_NIX_BOOTSTRAP_LOCKED")
        old_fd = self.env.get("TERMUX_NIX_BOOTSTRAP_LOCKED_FD")
        self.env["TERMUX_NIX_BOOTSTRAP_LOCKED"] = "1"
        self.env["TERMUX_NIX_BOOTSTRAP_LOCKED_FD"] = str(fh.fileno())
        try:
            r = self.run_hook("remove", check=False,
                               pass_fds=(fh.fileno(),))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(self.engine_log.exists())
        finally:
            if old_flag is None:
                self.env.pop("TERMUX_NIX_BOOTSTRAP_LOCKED", None)
            else:
                self.env["TERMUX_NIX_BOOTSTRAP_LOCKED"] = old_flag
            if old_fd is None:
                self.env.pop("TERMUX_NIX_BOOTSTRAP_LOCKED_FD", None)
            else:
                self.env["TERMUX_NIX_BOOTSTRAP_LOCKED_FD"] = old_fd
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_hook_rechaza_flag_externo_sin_descriptor_verificado(self):
        import fcntl
        ext = self.prefix.parent / f".{self.prefix.name}.bootstrap.lock"
        fh = open(ext, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        old_flag = self.env.get("TERMUX_NIX_BOOTSTRAP_LOCKED")
        old_fd = self.env.get("TERMUX_NIX_BOOTSTRAP_LOCKED_FD")
        self.env["TERMUX_NIX_BOOTSTRAP_LOCKED"] = "1"
        try:
            # Flag sin fd: no autoriza a saltar la adquisición.
            self.env.pop("TERMUX_NIX_BOOTSTRAP_LOCKED_FD", None)
            r = self.run_hook("remove", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("heredado inválido", r.stderr)
            # fd heredado que no apunta al EXT_LOCK vigente: tampoco.
            self.env["TERMUX_NIX_BOOTSTRAP_LOCKED_FD"] = "0"
            r2 = self.run_hook("remove", check=False)
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("heredado inválido", r2.stderr)
            self.assertFalse(self.engine_log.exists())
        finally:
            if old_flag is None:
                self.env.pop("TERMUX_NIX_BOOTSTRAP_LOCKED", None)
            else:
                self.env["TERMUX_NIX_BOOTSTRAP_LOCKED"] = old_flag
            if old_fd is None:
                self.env.pop("TERMUX_NIX_BOOTSTRAP_LOCKED_FD", None)
            else:
                self.env["TERMUX_NIX_BOOTSTRAP_LOCKED_FD"] = old_fd
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_remove_activa_delta_y_actualiza_current(self):
        before = os.readlink(self.profile)
        self.run_hook("remove")
        self.assertEqual(self.state.joinpath("activation.current").read_text().strip(),
                         str(self.gen2))
        args = self.engine_log.read_text()
        self.assertIn(f"--generation {self.gen2}", args)
        self.assertIn(f"--upgrade-from {self.gen1}", args)
        self.assertEqual(os.readlink(self.profile), before)

    def test_fallo_de_activacion_revierte_perfil(self):
        (self.fake_root / "fail").write_text("1")
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse((self.profiles / "default-2-link").exists())
        self.assertEqual(self.state.joinpath("activation.current").read_text().strip(),
                         str(self.gen1))

    def test_mismo_target_llama_al_motor_para_verificar_enlaces(self):
        # Sin cambio de generación el hook ya no sale en silencio: pasa por el
        # motor para que el fast path verifique/repaire enlaces del prefijo.
        (self.state / "activation.current").write_text(str(self.gen2) + "\n")
        self.run_hook("remove")
        args = self.engine_log.read_text()
        self.assertIn(f"--generation {self.gen2}", args)
        self.assertIn(f"--upgrade-from {self.gen2}", args)

    def test_fallo_sin_activation_current_restaura_generation_anterior(self):
        (self.state / "activation.current").unlink()
        (self.state / "activation.tsv").unlink()
        (self.fake_root / "fail").write_text("1")
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertTrue((self.profiles / "default-1-link").exists())
        self.assertFalse((self.profiles / "default-2-link").exists())

    def _make_closure_fail_nix(self):
        real = self.fake_root / "nix.real"
        shutil.copy2(self.nix, real)
        self.nix.write_text(
            "#!/bin/sh\n"
            f'if [ "$1" = profile ] && [ "$2" = add ]; then echo fail >&2; exit 1; fi\n'
            f'exec "{real}" "$@"\n')
        self.nix.chmod(0o755)

    def test_fallo_cierre_sin_prev_restaura_generation_anterior(self):
        self._make_closure_fail_nix()
        hello, dep = self.hello, self.dep
        (self.state / "activation.current").unlink()
        (self.state / "activation.tsv").unlink()
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello}\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        r = self.run_hook("add", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertTrue((self.profiles / "default-1-link").exists())
        self.assertFalse((self.profiles / "default-2-link").exists())

    def test_fallo_cierre_con_prev_stale_no_deja_perfil_colgante(self):
        self._make_closure_fail_nix()
        hello, dep = self.hello, self.dep
        (self.state / "activation.current").write_text(
            "/nonexistent/generation\n")
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello}\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        r = self.run_hook("add", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertTrue((self.profiles / "default-1-link").exists())
        self.assertFalse((self.profiles / "default-2-link").exists())

    def test_s2_root_no_expande_cierre_en_hook(self):
        hello, dep = self.hello, self.dep
        (hello / "nix-support" / "termux-s2").write_text("1.0\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        self.run_hook("add")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(adds, [], adds)
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el["storePaths"]]
        self.assertNotIn(str(dep), paths)

    def test_hook_verifica_colision_y_revierte_sin_activar(self):
        hello, dep = self.hello, self.dep
        # dep aporta el mismo bin/hello que hello: el prefijo no puede
        # enlazar ambos aunque los store paths coexistan.
        (dep / "bin" / "hello").write_text("#!/bin/sh\necho colision\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        r = self.run_hook("add", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conflicto de archivos", r.stderr)
        self.assertFalse(self.engine_log.exists())
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el["storePaths"]]
        self.assertNotIn(str(dep), paths)
        self.assertNotIn(str(hello), paths)

    def test_add_completa_cierre_y_retira_generacion_intermedia(self):
        hello, dep = self.hello, self.dep
        # El padre Nix (add de hello) ya creó gen2 (sin dep); el hook debe
        # añadir dep en una llamada y dejar una única generación nueva.
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello}\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        # Fake nix-store en PREFIX/bin ya existe (ModernBase).
        self.run_hook("add")
        links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        self.assertIn("default-1-link", links)   # generación previa preservada
        self.assertEqual(len(links), 2, links)   # gen1 + gen final (sin intermedios)
        final = [l for l in links if l != "default-1-link"][0]
        self.assertEqual(os.readlink(self.profile), final)
        manifest = self.profile_json()
        paths = [p for el in manifest["elements"].values()
                 for p in el["storePaths"]]
        self.assertIn(str(dep), paths)
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertTrue(adds)
        self.assertIn(str(dep), adds[-1]["installables"])
        engine_args = self.engine_log.read_text()
        self.assertIn(f"--upgrade-from {self.gen1}", engine_args)


    def _hook_prev_new(self, prev_elements, new_elements, closure):
        """Construye gen2 previo y gen3 nuevo + manifest enlazados al hook."""
        import json as _json
        gen2 = self.store / "fakegen-2"
        gen3 = self.store / "fakegen-3"
        for gen in (gen2, gen3):
            if gen.exists():
                shutil.rmtree(gen)
            gen.mkdir(parents=True)
        def populate(gen, elements):
            manifest = {"version": 3, "elements": {}}
            for key, (path, extra) in elements.items():
                el = {"storePaths": [str(path)], "active": True, "priority": 5}
                el.update(extra or {})
                manifest["elements"][key] = el
                src = Path(path)
                for f in sorted(src.rglob("*")):
                    if not f.is_file() or "nix-support" in f.parts:
                        continue
                    rel = f.relative_to(src)
                    dst = gen / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.symlink_to(f)
            (gen / "manifest.json").write_text(_json.dumps(manifest))
        populate(gen2, prev_elements)
        populate(gen3, new_elements)
        link = self.profiles / "default-2-link"
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(gen2)
        link3 = self.profiles / "default-3-link"
        if link3.is_symlink() or link3.exists():
            link3.unlink()
        link3.symlink_to(gen3)
        if self.profile.is_symlink() or self.profile.exists():
            self.profile.unlink()
        self.profile.symlink_to("default-3-link")
        (self.state / "activation.current").write_text(str(gen2) + "\n")
        (self.state / "activation.tsv").write_text(
            "kind\tpath\tsource\tsha256\tbackup\n")
        self.set_closure(closure)

    def test_hook_e5_mismo_deb_equivalente_no_duplica(self):
        ta = self.add_pkg("termux-tools", "1.46", "1" * 32 + "-termux-termux-tools-1.46-x86_64",
                          files={"chsh": "#!/bin/sh\necho a\n"})
        tb = self.add_pkg("termux-tools", "1.46", "2" * 32 + "-termux-termux-tools-1.46-x86_64",
                          files={"chsh": "#!/bin/sh\necho a\n"})
        for p, c in ((ta, "/store/curlA"), (tb, "/store/curlB")):
            with (p / "nix-support" / "termux-meta").open("a") as fh:
                fh.write("url=https://example.invalid/termux-main/tools.deb\nsha256=deadbeef\n")
            (p / "nix-support" / "termux-deps").write_text(c + "\n")
        root = self.add_pkg("rootpkg", "1.0", "3" * 32 + "-termux-rootpkg-1.0-x86_64",
                            files={"rootpkg": "#!/bin/sh\n"})
        self._hook_prev_new(
            {"termux-tools": (ta, {"originalUrl": "flake:termux"})},
            {"termux-tools": (ta, {"originalUrl": "flake:termux"}),
             "rootpkg": (root, {"originalUrl": "flake:termux"})},
            {str(ta): [], str(root): [str(tb)], str(tb): []})
        self.clear_log()
        self.run_hook("add")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(adds, [], f"no debe añadir tools duplicado: {adds}")
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el.get("storePaths", [])]
        self.assertIn(str(ta), paths)
        self.assertIn(str(root), paths)
        self.assertNotIn(str(tb), paths)
        self.assertTrue(self.engine_log.exists())

    def test_hook_e2_libsodium_activo_mas_nuevo_omite_viejo(self):
        new = self.add_pkg("libsodium", "1.0.23",
                           "c" * 32 + "-termux-libsodium-1.0.23-x86_64",
                           files={"libsodium.so": "new"})
        old = self.add_pkg("libsodium", "1.0.22-1",
                           "d" * 32 + "-termux-libsodium-1.0.22-1-x86_64",
                           files={"libsodium.so": "old"})
        vim = self.add_pkg("vim", "9.1", "e" * 32 + "-termux-vim-9.1-x86_64",
                           files={"vim": "#!/bin/sh\necho vim\n"},
                           control={"depends": "libsodium (>= 1.0.18)\n"})
        self._hook_prev_new(
            {"libsodium": (new, {"originalUrl": "flake:termux"})},
            {"libsodium": (new, {"originalUrl": "flake:termux"}),
             "vim": (vim, {"originalUrl": "flake:termux"})},
            {str(new): [], str(old): [], str(vim): [str(old), str(new)]})
        self.clear_log()
        self.run_hook("add")
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(adds, [], f"no debe añadir libsodium viejo: {adds}")
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el.get("storePaths", [])]
        self.assertIn(str(new), paths)
        self.assertIn(str(vim), paths)
        self.assertNotIn(str(old), paths)
        self.assertTrue(self.engine_log.exists())

    def test_rollback_con_lock_externo_no_toma_fd7(self):
        # Con TERMUX_NIX_PROFILE_LOCKED=1 y el descriptor heredado sujetando
        # <profile>.lock, el hook no vuelve a abrir el lock en fd7.
        import fcntl
        lock_path = self.profiles / "default.lock"
        fh = open(lock_path, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        env = dict(self.env)
        env["TERMUX_NIX_PROFILE_LOCKED"] = "1"
        env["TERMUX_NIX_PROFILE_LOCKED_PATH"] = str(self.profile)
        env["TERMUX_NIX_PROFILE_LOCKED_FD"] = str(fh.fileno())
        try:
            r = subprocess.run(
                ["bash", str(HOOK), str(self.profile), "rollback"],
                capture_output=True, text=True, env=env,
                pass_fds=(fh.fileno(),))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(self.engine_log.exists())
            # El flag/path heredado sin fd válido no autoriza a saltar el lock.
            env_missing_fd = dict(env)
            env_missing_fd.pop("TERMUX_NIX_PROFILE_LOCKED_FD")
            r2 = subprocess.run(
                ["bash", str(HOOK), str(self.profile), "rollback"],
                capture_output=True, text=True, env=env_missing_fd,
                pass_fds=(fh.fileno(),))
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("heredado inválido", r2.stderr)
            # Un path que no corresponde al perfil no se acepta aunque haya fd.
            env_bad_path = dict(env)
            env_bad_path["TERMUX_NIX_PROFILE_LOCKED_PATH"] = str(
                self.base / "otro-perfil")
            r3 = subprocess.run(
                ["bash", str(HOOK), str(self.profile), "rollback"],
                capture_output=True, text=True, env=env_bad_path,
                pass_fds=(fh.fileno(),))
            self.assertNotEqual(r3.returncode, 0)
            self.assertIn("heredado inválido", r3.stderr)
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()
        # Sin variables heredadas, la ruta fd7 se intenta sobre el lock real.
        env.pop("TERMUX_NIX_PROFILE_LOCKED")
        env.pop("TERMUX_NIX_PROFILE_LOCKED_PATH")
        env.pop("TERMUX_NIX_PROFILE_LOCKED_FD")
        r4 = subprocess.run(["bash", str(HOOK), str(self.profile), "rollback"],
                             capture_output=True, text=True, env=env)
        self.assertEqual(r4.returncode, 0, r4.stderr)

    def test_fallo_cierre_sin_restauracion_posible_lo_informa(self):
        # prev apunta a una generación inexistente y no queda ningún enlace
        # de generación anterior: restore_on_failure debe devolver 1 y el
        # fallo debe propagarse con un error explícito.
        self._make_closure_fail_nix()
        hello, dep = self.hello, self.dep
        (self.profiles / "default-1-link").unlink()
        (self.state / "activation.current").write_text(
            "/nonexistent/generation\n")
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{hello}\n")
        self.set_closure({str(hello): [str(dep)], str(dep): []})
        r = self.run_hook("add", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR: no se pudo restaurar", r.stderr)
        self.assertIn("generación fallida", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-2-link")

    def test_fallo_activacion_prev_stale_usa_generacion_anterior(self):
        # Si el prev registrado ya no existe, la reversión de activación debe
        # caer a la generación anterior existente como restore_on_failure.
        (self.state / "activation.current").write_text(
            "/nonexistent/generation\n")
        (self.fake_root / "fail").write_text("1")
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse((self.profiles / "default-2-link").exists())
        self.assertIn("restaurada la generación anterior", r.stderr)

    def test_fallo_activacion_sin_restauracion_posible_lo_informa(self):
        (self.profiles / "default-1-link").unlink()
        (self.state / "activation.current").write_text(
            "/nonexistent/generation\n")
        (self.fake_root / "fail").write_text("1")
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR: no se pudo restaurar el perfil", r.stderr)
        self.assertIn("generación fallida", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-2-link")

    def test_motor_ausente_falla_y_restaura_generacion_anterior(self):
        # Sin termux-nix-activate el perfil cambió pero el prefijo no se
        # activó: el hook debe fallar (no salir 0) y revertir el perfil a la
        # generación anterior registrada.
        self.engine.unlink()
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("falta", r.stderr)
        self.assertIn("termux-nix-activate", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse((self.profiles / "default-2-link").exists())
        self.assertEqual(
            self.state.joinpath("activation.current").read_text().strip(),
            str(self.gen1))

    def test_fallo_publicacion_activation_current_propaga(self):
        # La publicación del marcador es tmp+mv atómico: si el mv falla, el
        # hook debe fallar (no dejar un aviso) y conservar el marcador
        # anterior sin temporales residuales.
        shim = self.base / "mv-shim"
        shim.mkdir()
        real_mv = shutil.which("mv")
        fake_mv = shim / "mv"
        fake_mv.write_text(
            "#!/bin/sh\n"
            "last=''\n"
            "for a in \"$@\"; do last=$a; done\n"
            "case \"$last\" in *activation.current) exit 1 ;; esac\n"
            f"exec \"{real_mv}\" \"$@\"\n")
        fake_mv.chmod(0o755)
        self.env["PATH"] = f"{shim}:{self.env['PATH']}"
        before = self.state.joinpath("activation.current").read_text()
        r = self.run_hook("remove", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no se pudo publicar", r.stderr)
        self.assertIn("activation.current", r.stderr)
        self.assertEqual(self.state.joinpath("activation.current").read_text(),
                         before)
        self.assertFalse(list(
            self.state.glob(".activation.current.tmp.*")))
        self.assertFalse(list(self.state.glob("activation.current.tmp.*")))

    def test_patch_rollback_toma_lock_antes_de_switch(self):
        patch = (ROOT / "packages" / "nix" /
                 "0008-termux-profile-hook.patch").read_text()
        self.assertIn("#include <cstdlib>", patch)
        self.assertIn("#include <sys/file.h>", patch)
        self.assertIn("#include <fcntl.h>", patch)
        hunks = patch.split("\n@@")
        rollback_hunk = next(
            h for h in hunks
            if 'termuxActivateProfile(profileLocks, *profile, "rollback")' in h)
        lock_pos = rollback_hunk.index(
            "termuxLockProfile(profileLocks, *profile);")
        switch_pos = rollback_hunk.index(
            "switchGeneration(*profile, version, dryRun);", lock_pos)
        activation_pos = rollback_hunk.index(
            'termuxActivateProfile(profileLocks, *profile, "rollback")')
        # H-001/RV4: el lock se adquiere ANTES de switchGeneration y de
        # activar; el flag heredado para lockProfile lleva el descriptor real.
        self.assertLess(lock_pos, switch_pos)
        self.assertLess(switch_pos, activation_pos)
        self.assertIn("TermuxProfileLocks profileLocks;",
                      rollback_hunk[:lock_pos])
        self.assertIn("TermuxEnvGuard guard;", rollback_hunk)
        self.assertIn(
            'guard.set("TERMUX_NIX_PROFILE_LOCKED_FD",',
            rollback_hunk)
        # La herencia se valida por inodo + flock real, no por flag/path.
        self.assertIn("termuxVerifyLockFd(fd, profileLockPath)", patch)
        self.assertIn("flock(fd, LOCK_EX | LOCK_NB)", patch)
        self.assertIn("getEnv(\"TERMUX_NIX_PROFILE_LOCKED_FD\")", patch)
        self.assertIn("TERMUX_NIX_PROFILE_LOCKED=1 requiere TERMUX_NIX_PROFILE_LOCKED_FD válido",
                      patch)
        # Orden EXT_LOCK -> profile.lock en el binario nativo.
        lock_fn = patch[patch.index("static void termuxLockProfile("):
                         patch.index("static void termuxActivateProfile(")]
        self.assertLess(
            lock_fn.index('getEnv("TERMUX_NIX_BOOTSTRAP_LOCKED_FD")'),
            lock_fn.index('getEnv("TERMUX_NIX_PROFILE_LOCKED_FD")'))
        self.assertIn("openLockFile(bootstrapLockPath, true)", lock_fn)
        self.assertIn("lockProfile(*locks.profileLock, profile);", lock_fn)


    def test_patch_0008_preserva_fds_de_lock_al_invocar_hook(self):
        # Nix cierra los descriptores ajenos al exec; el parche debe retener
        # explícitamente ambos locks para que el hook y su Nix anidado puedan
        # verificar la posesión heredada en vez de perderse al invocar el hook.
        patch = (ROOT / "packages" / "nix" /
                 "0008-termux-profile-hook.patch").read_text()
        start = patch.index("static void termuxActivateProfile(")
        end = patch.index("struct CmdProfileAdd")
        fn = patch[start:end]
        self.assertIn("std::vector<FdRedirection> lockFds{", fn)
        self.assertIn("{.from = locks.extFd, .to = locks.extFd},", fn)
        self.assertIn("{.from = locks.profileFd, .to = locks.profileFd},", fn)
        self.assertIn("spawnProgram(", fn)
        self.assertIn("int status = pid.wait();", fn)
        self.assertIn("termuxInheritedLockFdIsValid", patch)
        self.assertIn("flock(fd, LOCK_EX | LOCK_NB)", patch)

    def test_patch_0008_expone_remove_element_atomico(self):
        # PERF-005: el parche nativo retira y añade en una sola generación;
        # el hook y pkg (termux-nix) usan esa primitiva.
        patch = (ROOT / "packages" / "nix" /
                 "0008-termux-profile-hook.patch").read_text()
        self.assertIn('.longName = "remove-element"', patch)
        self.assertIn("removeElements", patch)
        self.assertIn("manifest.elements.erase", patch)
        hook = (ROOT / "scripts" / "termux-nix-profile-hook").read_text()
        self.assertIn('--remove-element', hook)
        nix = (ROOT / "scripts" / "termux-nix").read_text()
        self.assertIn('--remove-element', nix)


    def _instrument_nix_store_queries(self):
        real = self.prefix / "bin" / "nix-store.real"
        shutil.copy2(self.prefix / "bin" / "nix-store", real)
        real.chmod(0o755)
        log = self.fake_root / "nix-store-queries.log"
        self.prefix.joinpath("bin", "nix-store").write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            f"with open({str(log)!r}, 'a') as fh:\n"
            "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"os.execv({str(real)!r}, [{str(real)!r}] + sys.argv[1:])\n")
        self.prefix.joinpath("bin", "nix-store").chmod(0o755)
        return log

    @staticmethod
    def _query_roots(log):
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()
                if line.strip()]

    def test_hook_cierre_incremental_solo_consulta_raiz_nueva(self):
        # PERF-001: adición pequeña a un perfil grande reutiliza el cierre
        # cacheado de las raíces previas y solo consulta la raíz nueva.
        log = self._instrument_nix_store_queries()
        pkgs = []
        closure = {}
        for i in range(25):
            p = self.add_pkg(
                "pkg%d" % i, "1.0",
                ("%032x" % (i + 1)) + "-termux-pkg%d-1.0-x86_64" % i,
                files={"pkg%d" % i: "#!/bin/sh\n"})
            pkgs.append(p)
            closure[str(p)] = []
        manifest = {
            "version": 3,
            "elements": {
                "pkg%d" % i: {
                    "storePaths": [str(p)], "active": True, "priority": 5,
                    "originalUrl": "flake:termux",
                    "attrPath": "packages.x86_64-android.pkg%d" % i}
                for i, p in enumerate(pkgs)}}
        gen3 = self.store / "fakegen-3"
        (gen3 / "bin").mkdir(parents=True)
        (gen3 / "manifest.json").write_text(json.dumps(manifest))
        (self.profiles / "default-3-link").symlink_to(gen3)
        (self.profiles / "default").unlink()
        (self.profiles / "default").symlink_to("default-3-link")
        dep = self.add_pkg("libnew", "1.0", "f" * 32 + "-termux-libnew-1.0-x86_64",
                            files={"libnew.so": "x"})
        newpkg = self.add_pkg("newpkg", "1.0",
                               "e" * 32 + "-termux-newpkg-1.0-x86_64",
                               files={"newpkg": "#!/bin/sh\n"})
        closure[str(newpkg)] = [str(dep)]
        closure[str(dep)] = []
        self.set_closure(closure)
        # Primera mutación: caché fría -> consulta todas las raíces actuales.
        self.run_hook("add")
        self.assertEqual(len(self._query_roots(log)), 1)
        self.assertEqual(len([a for a in self._query_roots(log)[0]
                               if a.startswith("/")]), 25)
        # Segunda mutación: adición pura de una raíz -> solo se consulta esa.
        log.unlink()
        manifest["elements"]["newpkg"] = {
            "storePaths": [str(newpkg)], "active": True, "priority": 5,
            "originalUrl": "flake:termux",
            "attrPath": "packages.x86_64-android.newpkg"}
        gen4 = self.store / "fakegen-4"
        (gen4 / "bin").mkdir(parents=True)
        (gen4 / "manifest.json").write_text(json.dumps(manifest))
        (self.profiles / "default-4-link").symlink_to(gen4)
        (self.profiles / "default").unlink()
        (self.profiles / "default").symlink_to("default-4-link")
        self.run_hook("add")
        queries = self._query_roots(log)
        self.assertEqual(len(queries), 1, queries)
        self.assertIn(str(newpkg), queries[0])
        self.assertNotIn(str(pkgs[0]), queries[0])

    def test_hook_plan_combinado_es_una_sola_mutacion(self):
        # PERF-005: retirada + alta del plan S1 se aplica con una sola
        # llamada nativa (--remove-element), no con remove y add separados.
        app = self.add_pkg(
            "app", "1.0", "1" * 32 + "-termux-app-1.0-x86_64",
            files={"app": "#!/bin/sh\necho app\n"})
        old_dep = self.add_pkg(
            "libdep", "1.0", "2" * 32 + "-termux-libdep-1.0-x86_64",
            files={"libdep.so": "old"})
        new_dep = self.add_pkg(
            "libdep", "2.0", "3" * 32 + "-termux-libdep-2.0-x86_64",
            files={"libdep.so": "new"})
        new_app = self.add_pkg(
            "newapp", "1.0", "4" * 32 + "-termux-newapp-1.0-x86_64",
            files={"newapp": "#!/bin/sh\n"},
            control={"depends": "libdep (>= 2.0)\n"})
        self._hook_prev_new(
            {"app": (app, {"originalUrl": "flake:termux"}),
             "libdep": (old_dep, {})},
            {"app": (app, {"originalUrl": "flake:termux"}),
             "libdep": (old_dep, {}),
             "newapp": (new_app, {"originalUrl": "flake:termux"})},
            {str(app): [], str(old_dep): [], str(new_app): [str(new_dep)],
             str(new_dep): []})
        self.clear_log()
        self.run_hook("add")
        entries = self.log_entries()
        self.assertFalse(
            [e for e in entries if e.get("cmd") == "profile remove"],
            entries)
        adds = [e for e in entries if e.get("cmd") == "profile add"]
        self.assertTrue(adds, entries)
        self.assertIn(str(old_dep), adds[-1].get("remove_elements", []))
        self.assertIn(str(new_dep), adds[-1].get("installables", []))
        paths = [p for el in self.profile_json()["elements"].values()
                 for p in el.get("storePaths", [])]
        self.assertIn(str(new_dep), paths)
        self.assertNotIn(str(old_dep), paths)


    def test_hook_rechaza_json_invalido_de_profile_list_y_revierte(self):
        (self.flake_dir / "packages.tsv").write_text(
            f"hello\thello\t{self.hello}\n")
        self.set_closure({str(self.hello): [], str(self.dep): []})
        real = self.nix.with_name("nix.real")
        shutil.copy2(self.nix, real)
        self.nix.write_text(
            "#!/bin/sh\n"
            "if [ \"$1 $2\" = \"profile list\" ]; then\n"
            "  printf '{malformado'\n"
            "  exit 0\n"
            "fi\n"
            f"exec {sys.executable} {real} \"$@\"\n",
            encoding="utf-8")
        self.nix.chmod(0o755)
        r = self.run_hook("add", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("respuesta JSON inválida", r.stderr)
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertFalse(self.engine_log.exists())


class BootstrapWiringTests(unittest.TestCase):
    def test_bootstrap_instala_hook_y_enlaza_perfil_por_defecto(self):
        bb = (ROOT / "scripts" / "build-bootstrap.sh").read_text()
        init = (ROOT / "scripts" / "nix-bootstrap-init").read_text()
        boot = (ROOT / "scripts" / "termux-nix-bootstrap").read_text()
        self.assertIn("scripts/tools-payload.py", bb)
        payload = (ROOT / "scripts" / "tools-payload.py").read_text()
        self.assertIn("termux-nix-profile-hook", payload)
        self.assertIn("termux-nix-profile-hook", init)
        for text in (init, boot):
            self.assertIn(".nix-profile", text)
            self.assertIn("profiles/default", text)


class AndroidFullMatrixTests(unittest.TestCase):
    """Aserciones estáticas de la matriz AVD M13 (ci/android-full.sh)."""

    @classmethod
    def setUpClass(cls):
        cls.script_path = ROOT / "ci" / "android-full.sh"
        cls.text = cls.script_path.read_text()

    def test_sintaxis_bash(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash no disponible")
        r = subprocess.run([bash, "-n", str(self.script_path)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_migracion_legacy_aserciones_en_fase_c(self):
        for needle in (
            "legacy_links_before=$(profile_generation_links",
            "legacy_target=$(profile_target",
            "manifest.nix",
            "manifest.json",
            "legacy_paths_file",
            "perfil bootstrap moderno: generación previa con manifest.json v3",
            "perfil bootstrap moderno: manifest.json v3 sin elementos canónicos de flake",
            "migración legacy: manifest.json v3 conserva los store paths previos",
            "generación previa enlazada y recuperable",
            "migración legacy: nueva generación visible tras la primera escritura",
        ):
            self.assertIn(needle, self.text)

    def test_fixture_dos_versiones_y_procedencia(self):
        for needle in (
            "fx_write_flake",
            "fx_write_snapshot",
            "termux-foo-",
            "foo-1",
            "foo-2",
            "builtins.derivation",
            "termux#bash",
            "termux#coreutils",
            "packages.tsv",
            "catalog.tsv",
            "pkg install foo (fixture v1)",
            "pkg upgrade (fixture foo v1->v2)",
            "nix profile add --profile foo termux#foo (fixture v1)",
            "nix profile upgrade --all (fixture flake v1->v2)",
            "nix profile rollback --profile foo (fixture flake v2->v1)",
            "check_single_new_generation",
            "profile_json_provenance_ok",
            'fx_set_current "$orig_current"',
            "current/termux-flake",
            "phase_d_checks",
        ):
            self.assertIn(needle, self.text)
        # Fases C, D y E se ejecutan en la sesión de login tras el swap.
        self.assertIn(
            "    phase_c_checks\n    phase_d_checks\n    phase_e_checks\n    finish",
            self.text)

    def test_fixture_foo_dependencia_y_wrapper_catalogo_base(self):
        for needle in (
            "termux-foo-dep-1.0",
            "foo-dep-1.0",
            "foo.dep",
            'args = [ buildScript "${dep}" ];',
            'inputs.orig.url = "path:__ORIG__";',
            "base = orig.packages.${system} or {};",
            '"foo-dep" = dep;',
            "FX_FOO_V1=$foo_v1",
            "FX_DEP_V1=$dep_v1",
        ):
            self.assertIn(needle, self.text)

    def test_fase_e_perfil_default_compartido_upgrade_real(self):
        for needle in (
            "phase_e_checks",
            "Fase E preflight:",
            "$HOME/.nix-profile",
            'nix profile list --profile "$profile" --json',
            "termux-nix-profile-hook",
            "nix profile upgrade --all (perfil default compartido v1->v2)",
            "nix profile upgrade --all (Fase E: reintento tras interrupción)",
            "pkg rollback (Fase E: tras nix profile upgrade",
            "nix profile rollback (Fase E: tras pkg upgrade",
            "foo-dep",
            "foo-conf-2",
            "nix-store --query --requisites",
            "nix store gc (Fase E: cierre y dependencias)",
            "check_single_new_generation",
            "profile_element_count",
            "INTERRUPT_DELAY",
            "setsid nix profile upgrade --all",
            "locks_free",
            "Fase E: sin locks huérfanos",
            "trap phase_e_restore EXIT",
            "phase_e_restore report",
            "activation.current restaurado",
            "Fase E: enlaces de generación del perfil sin residuos",
            "Fase E: conffile foo restaurado a su contenido inicial",
        ):
            self.assertIn(needle, self.text)
        # El upgrade del perfil compartido por defecto va SIN --profile.
        self.assertIn(
            'run_expect "nix profile upgrade --all (perfil default compartido v1->v2)" 1200 \\\n'
            '        nix profile upgrade --all',
            self.text)
        self.assertNotIn("nix profile upgrade --all --profile", self.text)
        # La interrupción se reutiliza el patrón de la fase C (setsid/kill -9).
        self.assertIn('kill -9 -- -"$pid"', self.text)
        self.assertIn("Fase E: foo v2 ejecuta inmediatamente en la misma sesión sin reiniciar",
                      self.text)
        self.assertIn("Fase E: pkg list-installed/info reflejan foo v2 y una sola entrada",
                      self.text)
        self.assertIn("Fase E: foo v2 ejecuta tras el reintento de recuperación",
                      self.text)

    def test_check_single_new_generation_logica(self):
        m = re.search(
            r'check_single_new_generation\(\).*?'
            r'python3 - "\$before" "\$after" "\$cur" <<\'PY\'\n(.*?)\nPY\n',
            self.text, re.S)
        self.assertIsNotNone(
            m, "no se encontró el bloque Python de check_single_new_generation")
        code = m.group(1)
        cases = [
            (["default-1-link"],
             ["default-1-link", "default-2-link"], "default-2-link", 0),
            (["default-1-link"],
             ["default-1-link", "default-2-link", "default-3-link"],
             "default-3-link", 1),
            (["default-1-link"], ["default-2-link"], "default-2-link", 1),
            (["default-1-link"],
             ["default-1-link", "default-2-link"], "default-1-link", 1),
        ]
        with tempfile.TemporaryDirectory() as td:
            for i, (before, after, cur, want) in enumerate(cases):
                bf = Path(td) / f"before-{i}.txt"
                af = Path(td) / f"after-{i}.txt"
                bf.write_text("\n".join(before) + "\n")
                af.write_text("\n".join(after) + "\n")
                r = subprocess.run(
                    [sys.executable, "-c", code, str(bf), str(af), cur],
                    capture_output=True, text=True)
                self.assertEqual(
                    r.returncode, want,
                    f"caso {i}: stderr={r.stderr} stdout={r.stdout}")

    def test_conffile_usuario_en_fixture(self):
        for needle in (
            "nix-support/control/conffiles",
            "etc/foo.conf",
            "conffile foo: $foo_conf es enlace al store",
            "usuario-m13",
            "modificación del usuario sobrevive a pkg upgrade",
            "modificación del usuario sobrevive a pkg rollback",
        ):
            self.assertIn(needle, self.text)

    def test_gc_generaciones_y_perfiles_adicionales(self):
        for needle in (
            "nix store gc (fixture v1/v2 y perfiles)",
            "generación antigua v2 enlazada conserva su path tras GC",
            "cierre del perfil completo tras nix store gc",
            "hello de alt-profile conservado tras GC",
            "foo v1 vuelve tras nix profile rollback del perfil adicional",
        ):
            self.assertIn(needle, self.text)

    def test_concurrencia_pkg_y_nix_profile_con_locks(self):
        for needle in (
            'timeout 900 pkg install ripgrep > "$log_p1" 2>&1 &',
            'nix profile remove "$nano_elem"',
            'nix profile add --profile "$alt2" termux#ripgrep',
            "locks_free",
            "sin locks retenidos",
            "solapamiento",
        ):
            self.assertIn(needle, self.text)


class AndroidBenchTests(unittest.TestCase):
    """Aserciones estáticas de los benchmarks focalizados (android-bench.sh)."""

    @classmethod
    def setUpClass(cls):
        cls.script_path = ROOT / "ci" / "android-bench.sh"
        cls.text = cls.script_path.read_text()

    def test_sintaxis_bash(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash no disponible")
        r = subprocess.run([bash, "-n", str(self.script_path)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ops_focalizadas_y_tsv_compatible(self):
        for needle in (
            "skip_bench()",
            "catalog_has()",
            "pkg_upgrade_noop_large_profile",
            "pkg_install_neovim_large_profile",
            "pkg_remove_neovim_large_profile",
            "pkg_rollback_large_profile",
            "activation_large_profile",
            "s2_ripgrep_build_run",
            "termux#s2-ripgrep",
            "env -i PATH=/system/bin",
            "pkg_upgrade_real_fixture",
            "pkg_rollback_fixture",
            "bench_fx_write_flake",
            "bench_fx_write_snapshot",
            "bench_fx_set_current",
            "bench_fixture_restore",
            "trap 'bench_fixture_restore' EXIT",
            "SKIP:",
            "RESULTADO: BENCH OK",
            "printf 'operation\\tseconds\\tnotes\\n' > \"$OUT_TSV\"",
        ):
            self.assertIn(needle, self.text)
        # El TSV sigue teniendo 3 columnas tanto en ops medidas como SKIP.
        self.assertIn("line=$(printf '%s\\t%s\\t%s' \"$name\" \"$secs\" \"$notes\")",
                      self.text)
        self.assertIn("line=$(printf '%s\\t%s\\t%s' \"$name\" \"0.000\" \"$notes\")",
                      self.text)

    def test_funciones_fx_llamadas_estan_definidas(self):
        # Regresión: bash -n no detecta fx_set_current vs bench_fx_set_current;
        # toda llamada fx_*/bench_fx_* del bench debe tener definición.
        defs = set(re.findall(
            r"(?m)^([A-Za-z_][A-Za-z0-9_]*)\(\)\s*\{", self.text))
        calls = set()
        for line in self.text.splitlines():
            code = line.split("#", 1)[0].strip()
            if not code:
                continue
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\(\)\s*\{", code):
                continue
            for name in re.findall(
                    r"(?<![\w$-])(?:bench_)?fx_[A-Za-z0-9_]+(?=\s)", code):
                calls.add(name)
        self.assertTrue(calls, "no se encontraron llamadas fx_*/bench_fx_*")
        self.assertEqual(calls - defs, set(),
                         f"funciones fx_* sin definir: {sorted(calls - defs)}")
        self.assertIn("bench_fx_set_current", calls)
        self.assertIn("bench_fx_write_flake", calls)
        self.assertIn("bench_fx_write_snapshot", calls)
        # El patrón detecta el bug original (alias no definido).
        bad = "bench_fx_set_current() {\n  :\n}\nfx_set_current x\n"
        bad_defs = set(re.findall(
            r"(?m)^([A-Za-z_][A-Za-z0-9_]*)\(\)\s*\{", bad))
        bad_calls = set(re.findall(
            r"(?<![\w$-])(?:bench_)?fx_[A-Za-z0-9_]+(?=\s)",
            bad.splitlines()[-1]))
        self.assertEqual(bad_calls - bad_defs, {"fx_set_current"})


class ProfileLinksRestoreTests(unittest.TestCase):
    """Conservación de enlaces de generación ante migraciones de perfil."""

    def test_snapshot_y_restore_recrea_generaciones_retiradas(self):
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "usr"
            profdir = prefix / "nix" / "var" / "nix" / "profiles"
            store = prefix / "nix" / "store"
            profdir.mkdir(parents=True)
            store.mkdir(parents=True)
            targets = []
            for i in range(1, 4):
                t = store / f"g{i}-profile"
                t.mkdir()
                os.symlink(str(t), profdir / f"default-{i}-link")
                targets.append(t)
            os.symlink(str(targets[-1]), profdir / "default")
            snap = base / "snap.tsv"
            env = dict(os.environ, PREFIX=str(prefix))
            script = (
                src
                + f'\nprofile_links_snapshot "{snap}"\n'
                + f'rm -f "{profdir}/default-1-link" "{profdir}/default-2-link"\n'
                + 'profile_links_restore "' + str(snap) + '"\n'
                + 'profile_links_restore "' + str(snap) + '"\n')
            r = subprocess.run(["bash", "-s"], input=script,
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            for i, t in enumerate(targets, 1):
                link = profdir / f"default-{i}-link"
                self.assertTrue(link.is_symlink(), link)
                self.assertEqual(Path(os.readlink(link)), t)
            self.assertEqual(r.stderr.count("restauradas 2 generaciones"), 1)
            self.assertEqual(os.readlink(profdir / "default"), str(targets[-1]))
            # Destino inexistente: no se recrea un enlace colgante.
            with open(snap, "a", encoding="utf-8") as fh:
                fh.write("default-9-link\t" + str(store / "no-existe") + "\n")
            script2 = src + f'\nprofile_links_restore "{snap}"\n'
            r2 = subprocess.run(["bash", "-s"], input=script2,
                                capture_output=True, text=True, env=env)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertFalse((profdir / "default-9-link").is_symlink())



class PayloadIntegrationTests(ModernBase):
    def _build_payload(self, version, h):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "tools_payload_test", ROOT / "scripts" / "tools-payload.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        out = self.store / f"{h * 32}-termux-nix-{version}"
        mod.build_payload(ROOT, out, version, "x86_64")
        eng = out / "nix/bin/termux-nix-activate"
        eng.write_text(eng.read_text().replace(
            "#!/data/data/com.termux/files/usr/bin/bash",
            "#!/usr/bin/env bash", 1))
        eng.chmod(0o755)
        # Regenerar el manifiesto tras adaptar el shebang del fixture para
        # que el payload de prueba conserve una identidad válida.
        manifest = out / "nix-support" / "payload-sha256"
        manifest.write_text(mod.payload_manifest(out), encoding="utf-8")
        manifest.chmod(0o644)
        return out

    def _sync(self):
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        script = (
            src + '\nsync_own_tools\n'
            '[ -f "$PREFIX/nix/bin/termux-nix-bootstrap" ] && '
            'cat "$PREFIX/nix/bin/termux-nix-bootstrap"\n')
        return subprocess.run(["bash", "-s"], input=script,
                              capture_output=True, text=True, env=self.env)

    def test_payload_real_instala_sync_conserva_upgrade_y_rollback(self):
        old = self._build_payload("1.0", "1")
        (old / "nix/bin/termux-nix-bootstrap").write_text("OLD-PAYLOAD\n")
        (old / "nix-support" / "payload-sha256").unlink()
        new = self._build_payload("2.0", "2")
        self.set_catalog([])
        self.set_closure({str(old): [], str(new): []})

        self.run_pkg("install", str(old))
        self.assertEqual(
            (self.prefix / "nix/bin/termux-nix-bootstrap").read_text(),
            "OLD-PAYLOAD\n")
        manifest = self.profile_json()
        self.assertEqual(manifest["elements"]["termux-nix"]["storePaths"],
                         [str(old)])

        # Upgrade real: el planificador S1 reemplaza la raíz termux-nix previa.
        self.run_pkg("install", str(new))
        manifest = self.profile_json()
        self.assertEqual(sorted(manifest["elements"]), ["termux-nix"])
        self.assertEqual(manifest["elements"]["termux-nix"]["storePaths"],
                         [str(new)])
        for name in ("termux-nix", "termux-nix-activate"):
            self.assertEqual(
                (self.prefix / "nix/bin" / name).read_bytes(),
                (new / "nix/bin" / name).read_bytes())

        # Sync posterior conserva los scripts del payload (no revierte).
        for _ in range(2):
            r = self._sync()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("OLD-PAYLOAD", r.stdout)
            self.assertEqual(
                (self.prefix / "nix/bin/termux-nix-bootstrap").read_bytes(),
                (new / "nix/bin/termux-nix-bootstrap").read_bytes())

        # Rollback devuelve generación, scripts y coherencia de activación.
        self.run_pkg("rollback")
        manifest = self.profile_json()
        self.assertEqual(manifest["elements"]["termux-nix"]["storePaths"],
                         [str(old)])
        self.assertEqual(
            (self.prefix / "nix/bin/termux-nix-bootstrap").read_text(),
            "OLD-PAYLOAD\n")
        cur = (self.prefix / "nix/var/lib/termux-nix/activation.current").read_text().strip()
        prof = os.path.realpath(self.profile)
        self.assertEqual(cur, prof)
        self.assertFalse(list(self.base.rglob(".termux-nix-candidate*")))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# H-001: contrato runtime de CmdProfileRollback parcheado (0008).
#
# El fake `nix profile rollback` de arriba no sujetaba el lock del perfil. Aquí
# se sustituye SOLO esa rama por una que reproduce el contrato del parche:
#   1. adquirir `<profile>.lock` con flock (PathLocks);
#   2. exportar TERMUX_NIX_PROFILE_LOCKED=1;
#   3. switchGeneration (intercambio del symlink del perfil);
#   4. invocar el hook REAL manteniendo el lock;
#   5. liberar el lock al salir.
# El hook y el motor son los reales del repo (el motor es un fake controlable).
# ---------------------------------------------------------------------------

_FAKE_NIX_ROLLBACK_ORIGINAL = '''    if sub == "rollback":
        current = None
        if default_profile.is_symlink():
            target = Path(os.readlink(default_profile))
            m = re.match(r"default-(\\d+)-link$", target.name)
            if m:
                current = int(m.group(1))
        candidates = [n for n, _p in generation_links() if current is None or n < current]
        if not candidates:
            sys.exit("fake nix: no hay generación anterior")
        dst = f"default-{max(candidates)}-link"
        tmp = profile_dir / f".default.tmp.{os.getpid()}"
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
        os.symlink(dst, str(tmp))
        os.replace(str(tmp), str(default_profile))
        log({"cmd": "profile rollback", "profile": profile, "to": dst})
        run_port_hook("rollback")
        sys.exit(0)
'''

_FAKE_NIX_ROLLBACK_PATCHED = '''    if sub == "rollback":
        import fcntl, subprocess, time
        current = None
        if default_profile.is_symlink():
            target = Path(os.readlink(default_profile))
            m = re.match(r"default-(\\d+)-link$", target.name)
            if m:
                current = int(m.group(1))
        candidates = [n for n, _p in generation_links() if current is None or n < current]
        if not candidates:
            sys.exit("fake nix: no hay generación anterior")
        dst = f"default-{max(candidates)}-link"
        # (1) PathLocks::lockProfile(<profile>.lock) ANTES de switchGeneration.
        lock_path = Path(str(profile) + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(str(lock_path),
                          os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        try:
            # (3) switchGeneration equivalente.
            tmp = profile_dir / f".default.tmp.{os.getpid()}"
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()
            os.symlink(dst, str(tmp))
            os.replace(str(tmp), str(default_profile))
            log({"cmd": "profile rollback", "profile": profile, "to": dst})
            marker = os.environ.get("FAKE_ROLLBACK_LOCK_MARKER")
            if marker:
                Path(marker).write_text(str(os.getpid()) + "\\n")
            # (2)+(4) hook REAL con el flag, el fd del lock y el lock aún sujeto.
            env = dict(os.environ)
            env["TERMUX_NIX_PROFILE_LOCKED"] = "1"
            env["TERMUX_NIX_PROFILE_LOCKED_PATH"] = str(default_profile)
            env["TERMUX_NIX_PROFILE_LOCKED_FD"] = str(lock_fd)
            env.pop("TERMUX_NIX_NO_ACTIVATE", None)
            hook = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr")) / "nix/bin/termux-nix-profile-hook"
            if hook.is_file():
                try:
                    r = subprocess.run(
                        ["bash", str(hook), str(default_profile), "rollback"],
                        env=env, pass_fds=(lock_fd,),
                        timeout=float(os.environ.get("FAKE_ROLLBACK_HOOK_TIMEOUT", "20")))
                except subprocess.TimeoutExpired:
                    sys.exit("fake nix: hook bloqueado (timeout): posible interbloqueo")
                if r.returncode != 0:
                    sys.exit(r.returncode)
            done = os.environ.get("FAKE_ROLLBACK_HOOK_DONE")
            if done:
                Path(done).write_text("1\\n")
        finally:
            # (5) liberación del lock (sin desenlazar el fichero; flock(2)).
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        sys.exit(0)
'''

assert _FAKE_NIX_ROLLBACK_ORIGINAL in FAKE_NIX
FAKE_NIX_PATCHED_ROLLBACK = FAKE_NIX.replace(
    _FAKE_NIX_ROLLBACK_ORIGINAL, _FAKE_NIX_ROLLBACK_PATCHED, 1)


class PatchedRollbackLockContractTests(ModernBase):
    """Contrato runtime del rollback nativo parcheado y del hook."""

    def setUp(self):
        super().setUp()
        self.gen2 = self.store / "fakegen-2"
        (self.gen2 / "bin").mkdir(parents=True)
        self.hello, self.dep = self.install_base_hello()
        (self.gen2 / "bin" / "hello").symlink_to(
            self.hello / "bin" / "hello")
        (self.gen2 / "manifest.json").write_text(json.dumps({
            "version": 3,
            "elements": {"hello": {
                "storePaths": [str(self.hello)], "active": True, "priority": 5,
                "attrPath": "packages.x86_64-android.hello",
                "originalUrl": "flake:termux"}}}))
        (self.profiles / "default-2-link").symlink_to(self.gen2)
        (self.profiles / "default").unlink()
        (self.profiles / "default").symlink_to("default-2-link")
        # Estado coherente: gen2 es la generación activa.
        (self.state / "activation.current").write_text(str(self.gen2) + "\n")
        (self.state / "activation.tsv").write_text(
            "kind\tpath\tsource\tsha256\tbackup\n")
        # Motor controlable: registra args, puede sondear el lock, y puede
        # quedarse esperando a un marcador de liberación (engine lento).
        self.engine.write_text(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' \"$*\" >> \"$FAKE_ENGINE_LOG\"\n"
            "if [ -n \"${FAKE_ENGINE_LOCK_PROBE:-}\" ]; then\n"
            "    if flock -n \"$FAKE_ENGINE_LOCK_PROBE\" -c true 2>/dev/null; then\n"
            "        printf '%s\\n' acquired > \"$FAKE_ENGINE_PROBE_OUT\"\n"
            "    else\n"
            "        printf '%s\\n' blocked > \"$FAKE_ENGINE_PROBE_OUT\"\n"
            "    fi\n"
            "fi\n"
            "if [ -n \"${FAKE_ENGINE_STARTED:-}\" ]; then\n"
            "    printf '%s\\n' \"$$\" > \"$FAKE_ENGINE_STARTED\"\n"
            "fi\n"
            "if [ -n \"${FAKE_ENGINE_RELEASE:-}\" ]; then\n"
            "    n=0\n"
            "    while [ ! -f \"$FAKE_ENGINE_RELEASE\" ] && [ $n -lt 400 ]; do\n"
            "        sleep 0.05; n=$((n + 1))\n"
            "    done\n"
            "fi\n"
            "if [ -f \"$FAKE_ENGINE_FAIL\" ]; then exit 1; fi\n"
            "exit 0\n")
        self.engine.chmod(0o755)
        self.engine_log = self.fake_root / "engine.log"
        self.env.update({
            "FAKE_ENGINE_LOG": str(self.engine_log),
            "FAKE_ENGINE_FAIL": str(self.fake_root / "fail"),
        })
        # Sitio con la rama rollback que emula el parche 0008.
        self.nix.write_text(FAKE_NIX_PATCHED_ROLLBACK)
        self.nix.chmod(0o755)
        self.profile_lock = Path(str(self.profile) + ".lock")

    def _run_timeout(self, cmd, timeout=25, env=None):
        try:
            return subprocess.run(cmd, capture_output=True, text=True,
                                  env=env if env is not None else self.env,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            self.fail(f"tiempo agotado (posible interbloqueo): {' '.join(cmd)}")

    def _lock_free(self, path):
        r = subprocess.run(["flock", "-n", str(path), "-c", "true"],
                           capture_output=True, text=True)
        return r.returncode == 0

    def _wait_file(self, path, proc=None, timeout=10.0):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists():
                return True
            if proc is not None and proc.poll() is not None:
                return False
            time.sleep(0.05)
        return path.exists()

    def test_rollback_parcheado_serializa_hook_y_libera_lock(self):
        # Hook completa con timeout; activación actualizada; generación
        # correcta; competidor bloqueado durante el hook; lock libre al final.
        probe_out = self.fake_root / "probe.out"
        marker = self.fake_root / "lock.marker"
        done = self.fake_root / "hook.done"
        self.env.update({
            "FAKE_ENGINE_LOCK_PROBE": str(self.profile_lock),
            "FAKE_ENGINE_PROBE_OUT": str(probe_out),
            "FAKE_ROLLBACK_LOCK_MARKER": str(marker),
            "FAKE_ROLLBACK_HOOK_DONE": str(done),
            "FAKE_ROLLBACK_HOOK_TIMEOUT": "15",
        })
        r = self._run_timeout(
            [str(self.nix), "profile", "rollback", "--profile",
             str(self.profile)], timeout=25)
        self.assertEqual(r.returncode, 0, r.stderr)
        # El lock estaba sujeto por el rollback parcheado al invocar el hook.
        self.assertTrue(marker.exists())
        self.assertEqual(probe_out.read_text().strip(), "blocked")
        self.assertTrue(done.exists())
        # Hook completó y activó la generación restaurada.
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertEqual(os.path.realpath(self.profile), str(self.gen1))
        self.assertEqual(
            (self.state / "activation.current").read_text().strip(),
            str(self.gen1))
        args = self.engine_log.read_text()
        self.assertIn(f"--generation {self.gen1}", args)
        self.assertIn(f"--upgrade-from {self.gen2}", args)
        # Contrato: switch + hook terminaron y el lock quedó libre.
        self.assertTrue(self._lock_free(self.profile_lock))

    def test_rollback_parcheado_bloquea_escritor_concurrente_durante_engine(self):
        started = self.fake_root / "engine.started"
        release = self.fake_root / "engine.release"
        self.env.update({
            "FAKE_ENGINE_STARTED": str(started),
            "FAKE_ENGINE_RELEASE": str(release),
            "FAKE_ROLLBACK_HOOK_TIMEOUT": "20",
        })
        proc = subprocess.Popen(
            [str(self.nix), "profile", "rollback", "--profile",
             str(self.profile)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=self.env, start_new_session=True)
        try:
            self.assertTrue(self._wait_file(started, proc=proc, timeout=10),
                            "el hook/engine no llegó a ejecutarse")
            # Mientras el hook corre (engine lento), el lock sigue sujeto por
            # el rollback nativo: un escritor competidor no puede tomarlo.
            self.assertTrue(self.profile_lock.exists())
            self.assertFalse(self._lock_free(self.profile_lock),
                             "flock -n no debería adquirir el lock durante el hook")
            release.write_text("go\n")
            try:
                _out, err = proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                self.fail("rollback parcheado no terminó tras liberar el engine")
            self.assertEqual(proc.returncode, 0, err)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        # Tras terminar, lock libre y estado activado correctamente.
        self.assertTrue(self._lock_free(self.profile_lock))
        self.assertEqual(os.readlink(self.profile), "default-1-link")
        self.assertEqual(
            (self.state / "activation.current").read_text().strip(),
            str(self.gen1))

    def test_rollback_hook_con_flag_externo_no_toma_fd7_y_completa(self):
        # Ruta de pkg: el llamador sujeta el lock y hereda el descriptor; el
        # hook no debe volver a abrir <profile>.lock y completa la activación.
        import fcntl
        (self.state / "activation.current").write_text(str(self.gen1) + "\n")
        fh = open(self.profile_lock, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        env = dict(self.env)
        env["TERMUX_NIX_PROFILE_LOCKED"] = "1"
        env["TERMUX_NIX_PROFILE_LOCKED_PATH"] = str(self.profile)
        env["TERMUX_NIX_PROFILE_LOCKED_FD"] = str(fh.fileno())
        try:
            r = subprocess.run(
                ["bash", str(HOOK), str(self.profile), "rollback"],
                capture_output=True, text=True, env=env,
                pass_fds=(fh.fileno(),), timeout=25)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(
                (self.state / "activation.current").read_text().strip(),
                str(self.gen2))
            self.assertEqual(os.readlink(self.profile), "default-2-link")
            args = self.engine_log.read_text()
            self.assertIn(f"--generation {self.gen2}", args)
            self.assertIn(f"--upgrade-from {self.gen1}", args)
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_rollback_hook_sin_flag_toma_fd7_y_completa(self):
        # Ruta negativa (rollback directo sin el parche): sin el flag, el hook
        # adquiere fd7 sobre <profile>.lock, completa y lo libera al salir.
        (self.state / "activation.current").write_text(str(self.gen1) + "\n")
        r = self._run_timeout(
            ["bash", str(HOOK), str(self.profile), "rollback"], timeout=25)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.profile_lock.exists())
        self.assertEqual(self.profile_lock.stat().st_size, 0,
                         "PathLocks exige lock vacío; no se escribe PID")
        self.assertEqual(self.profile_lock.read_text(), "")
        self.assertEqual(
            (self.state / "activation.current").read_text().strip(),
            str(self.gen2))
        self.assertEqual(os.readlink(self.profile), "default-2-link")
        args = self.engine_log.read_text()
        self.assertIn(f"--generation {self.gen2}", args)
        self.assertIn(f"--upgrade-from {self.gen1}", args)
        self.assertTrue(self._lock_free(self.profile_lock))

    def test_rollback_hook_sin_flag_espera_lock_externo(self):
        # Prueba directa de que la ruta sin flag serializa contra otro proceso.
        (self.state / "activation.current").write_text(str(self.gen1) + "\n")
        ready = self.fake_root / "holder.ready"
        holder = subprocess.Popen(
            ["bash", "-c",
             'exec 9>>"$1"; flock 9; : > "$2"; sleep 1.5',
             "_", str(self.profile_lock), str(ready)],
            start_new_session=True)
        try:
            self.assertTrue(self._wait_file(ready, timeout=10))
            proc = subprocess.Popen(
                ["bash", str(HOOK), str(self.profile), "rollback"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=self.env, start_new_session=True)
            try:
                import time
                time.sleep(0.4)
                self.assertIsNone(proc.poll(),
                                  "el hook sin flag no debe completar con el lock ocupado")
                holder.wait(timeout=10)
                _out, err = proc.communicate(timeout=20)
                self.assertEqual(proc.returncode, 0, err)
            except subprocess.TimeoutExpired:
                proc.kill()
                self.fail("el hook no completó tras liberarse el lock")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait()
        self.assertEqual(
            (self.state / "activation.current").read_text().strip(),
            str(self.gen2))
        self.assertTrue(self._lock_free(self.profile_lock))


class ProfileJsonRobustnessTests(ModernBase):
    """TN-002: JSON inválido de `nix profile list` no equivale a perfil vacío."""

    def corrupt_profile_list_json(self):
        real = self.nix.with_name("nix.real")
        if not real.exists():
            os.replace(self.nix, real)
        self.nix.write_text(
            "#!/bin/sh\n"
            "if [ \"$1 $2\" = \"profile list\" ]; then\n"
            "  printf '%s' \"$FAKE_PROFILE_JSON\"\n"
            "  exit 0\n"
            "fi\n"
            f"exec {sys.executable} {real} \"$@\"\n",
            encoding="utf-8")
        self.nix.chmod(0o755)

    def test_resolucion_de_enlaces_del_perfil_es_acotada(self):
        d = self.base / "ciclo"
        d.mkdir()
        (d / "a").symlink_to("b")
        (d / "b").symlink_to("a")
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        body = (src + f"\nprofile_current_path {d / 'a'}\n")
        r = subprocess.run(["bash", "-s"], input=body,
                           capture_output=True, text=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_json_invalido_falla_aunque_no_exista_el_perfil(self):
        hello, dep = self.install_base_hello()
        self.corrupt_profile_list_json()
        self.profile.unlink()
        self.env["FAKE_PROFILE_JSON"] = "{malformado"
        r = self.run_pkg("list-installed", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("respuesta inválida de nix profile list", r.stderr)

    def test_list_install_y_show_fallan_con_json_invalido_sin_mutar(self):
        hello, dep = self.install_base_hello()
        self.corrupt_profile_list_json()
        cases = {
            "syntax": "{malformado",
            "top-level": "[]",
            "elements": '{"elements": []}',
            "element": '{"elements": {"x": "no-dict"}}',
            "storePaths": '{"elements": {"x": {"storePaths": "no-lista"}}}',
            "path-type": '{"elements": {"x": {"storePaths": [123]}}}',
            "duplicate": '{"elements": {}, "elements": {}}',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                env_backup = self.env.get("FAKE_PROFILE_JSON")
                self.env["FAKE_PROFILE_JSON"] = body
                try:
                    for args in (("list-installed",),
                                  ("show", "hello"),
                                  ("install", "hello")):
                        self.clear_log()
                        r = self.run_pkg(*args, check=False)
                        self.assertNotEqual(r.returncode, 0, args)
                        self.assertNotIn("Traceback", r.stderr)
                        self.assertIn("no se pudo leer el perfil", r.stderr)
                        if args[0] == "install":
                            self.assertFalse(
                                [e for e in self.log_entries()
                                 if e.get("cmd") == "profile add"],
                                self.log_entries())
                finally:
                    if env_backup is None:
                        self.env.pop("FAKE_PROFILE_JSON", None)
                    else:
                        self.env["FAKE_PROFILE_JSON"] = env_backup
