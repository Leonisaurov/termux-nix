#!/usr/bin/env python3
"""P0.C: paridad del adaptador nativo de mantenimiento (E1) sin Nix real."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "termux-nix-maint-compat.py"


def load_helper():
    spec = importlib.util.spec_from_file_location("maint_compat", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MaintParityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "usr"
        (self.prefix / "bin").mkdir(parents=True)
        self.store = self.base / "store"
        self.store.mkdir()
        self.state = self.base / "state"
        self.state.mkdir()
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "TERMUX_NIX_STATE_DIR": str(self.state),
            "TERMUX_NIX_STORE": str(self.store),
            "TERMUX_NIX_JOURNAL": str(self.state / "activation.tsv"),
        }

    def make_pkg(self, name="pkg1", version="1.0", files=None,
                 link_dirs=()):
        pkgdir = self.store / f"{'a' * 32}-termux-{name}-{version}-x86_64"
        (pkgdir / "nix-support").mkdir(parents=True)
        (pkgdir / "nix-support" / "termux-meta").write_text(
            f"pkg={name}\nversion={version}\narch=x86_64\n")
        for rel, body in (files or {}).items():
            f = pkgdir / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body)
        for rel in link_dirs:
            d = pkgdir / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            d.symlink_to(pkgdir / "target")
        return pkgdir

    def run_helper(self, *args, env=None, pkgdir=None):
        e = dict(self.env)
        if pkgdir is not None:
            e["TERMUX_NIX_MAINT_PACKAGE_DIR"] = str(pkgdir)
        if env:
            e.update(env)
        return subprocess.run([sys.executable, str(HELPER), *args],
                              capture_output=True, text=True, env=e)

    def test_package_files_incluye_directorios_y_symlink_a_directorio(self):
        mod = load_helper()
        pkg = self.make_pkg(files={"bin/tool": "x", "share/doc/a": "a"},
                            link_dirs=("lib/linkdir",))
        rels = mod.package_files(str(pkg))
        for want in ("bin", "bin/tool", "share", "share/doc", "share/doc/a",
                     "lib", "lib/linkdir"):
            self.assertIn(want, rels)
        self.assertNotIn("nix-support", rels)
        self.assertFalse(any(r.startswith("nix-support/") for r in rels))

    def test_dpkg_query_errores_uniformes_y_detectables(self):
        pkg = self.make_pkg(files={"bin/foo": "x"})
        for args in (("dpkg-query", "-s", "noexiste"),
                     ("dpkg", "-L", "noexiste"),
                     ("dpkg-query", "-W", "-f=${Package}", "noexiste")):
            r = self.run_helper(*args, pkgdir=pkg)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("termux-nix maint error:", r.stderr, args)
            self.assertRegex(r.stderr, r"dpkg(-query)?: ")

    def test_dpkg_compare_versions_semantica_debian(self):
        # Incluye la invocación real del login de termux-tools:
        # dpkg --compare-versions "$TERMUX_VERSION" lt 0.119.0
        cases = [
            ("0.119.0-beta.3", "lt", "0.119.0", 1),
            ("0.118.0", "lt", "0.119.0", 0),
            ("1.0", "lt", "2.0", 0),
            ("2.0", "lt", "1.0", 1),
            ("1.0", "le", "1.0", 0),
            ("1.0", "lt", "1.0", 1),
            ("1.0", "eq", "1.0", 0),
            ("1.0", "ne", "1.0-0", 1),
            ("1.0", "ne", "1.0-1", 0),
            ("2.0", "ge", "2.0", 0),
            ("1.0", "ge", "2.0", 1),
            ("2.0", "gt", "1.0", 0),
            ("2.0", "gt", "2.0", 1),
            ("1.0", "<", "1.0", 0),
            ("1.0", "<=", "1.0", 0),
            ("1.0", "<<", "1.0", 1),
            ("1.0", "=", "1.0", 0),
            ("1.0", ">=", "1.0", 0),
            ("1.0", ">", "1.0", 0),
            ("1.0", ">>", "1.0", 1),
            ("1:1.0", "gt", "2.0", 0),
            ("0:1.0", "eq", "1.0", 0),
            ("1.0~rc1", "lt", "1.0", 0),
            ("1.0~~", "lt", "1.0~", 0),
            ("1.0~rc1", "lt", "1.0~rc2", 0),
            ("1.10", "gt", "1.9", 0),
            ("1.01", "eq", "1.1", 0),
            ("1.0a", "lt", "1.0b", 0),
            ("1.0-2", "gt", "1.0-1", 0),
            ("1.0", "eq", "1.0-0", 0),
            ("", "lt", "1.0", 0),
            ("", "gt", "1.0", 1),
            ("1.0", "gt", "", 0),
            ("", "eq", "", 0),
            ("", "lt-nl", "1.0", 1),
            ("1.0", "lt-nl", "", 0),
            ("", "ge-nl", "1.0", 0),
            ("1.0", "gt-nl", "", 1),
            ("", "le-nl", "1.0", 1),
            ("1.0", "le-nl", "", 0),
            ("", "gt-nl", "1.0", 0),
            ("", "le", "1.0", 0),
            ("", "gt", "1.0", 1),
        ]
        for a, op, b, rc in cases:
            with self.subTest(a=a, op=op, b=b):
                r = self.run_helper("dpkg", "--compare-versions", a, op, b)
                self.assertEqual(
                    r.returncode, rc,
                    f"{a} {op} {b}: out={r.stdout!r} err={r.stderr!r}")
                self.assertEqual(r.stdout, "")
                self.assertEqual(r.stderr, "")
        self.assertFalse((self.prefix / "var/lib/dpkg").exists())

    def test_dpkg_compare_versions_errores_y_delegacion(self):
        for args in (
            ("dpkg", "--compare-versions"),
            ("dpkg", "--compare-versions", "1.0", "lt"),
            ("dpkg", "--compare-versions", "1.0", "lt", "2.0", "extra"),
            ("dpkg", "--compare-versions", "1.0", "leq", "2.0"),
            ("dpkg", "--compare-versions", "1.0-", "eq", "1.0"),
            ("dpkg", "--compare-versions", "a:1.0", "eq", "1.0"),
            ("dpkg", "--compare-versions", "1.0", "eq", "1.0 bad"),
            ("dpkg", "--compare-versions", "1.0_1", "eq", "1.0"),
        ):
            with self.subTest(args=args):
                r = self.run_helper(*args)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("termux-nix maint error:", r.stderr)
                self.assertIn("dpkg:", r.stderr)
        self.assertFalse((self.prefix / "var/lib/dpkg").exists())
        # La comparación es nativa aunque exista un dpkg real de APT; las
        # operaciones no soportadas siguen delegando en el backup.
        backup = self.prefix / "bin" / "dpkg.pre-termux-nix"
        backup.write_text("#!/bin/sh\nprintf 'backup:%s\\n' \"$*\"\nexit 7\n")
        backup.chmod(0o755)
        r = self.run_helper("dpkg", "--compare-versions", "1.0", "lt", "2.0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        r = self.run_helper("dpkg", "--purge", "foo")
        self.assertEqual(r.returncode, 7)
        self.assertEqual(r.stdout.strip(), "backup:--purge foo")

    def test_dpkg_search_exacto_y_wildcard(self):
        pkg = self.make_pkg(files={"bin/foo": "x", "bin/bar": "y"})
        path = self.prefix / "bin" / "foo"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        r = self.run_helper("dpkg-query", "-S", str(path), pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pkg1:", r.stdout)
        self.assertIn(str(path), r.stdout)
        r2 = self.run_helper("dpkg-query", "-S", f"{self.prefix}/bin/f*",
                             pkgdir=pkg)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("foo", r2.stdout)
        self.assertNotIn("bar", r2.stdout)
        r3 = self.run_helper("dpkg-query", "-S", "/no/existe", pkgdir=pkg)
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("termux-nix maint error:", r3.stderr)

    def test_py3compile_publico_y_privado_con_python_314(self):
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/pub.py": "value = 1\n",
            "bin/priv.py": "private = 1\n",
        })
        for rel in ("lib/python3.14/site-packages/pub.py", "bin/priv.py"):
            dst = self.prefix / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text((pkg / rel).read_text())
        # python3.14 en el prefijo (symlink al intérprete del test): -V y
        # filter_public exigen que exista la versión pedida.
        (self.prefix / "bin" / "python3.14").symlink_to(sys.executable)
        r = self.run_helper("py3compile", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        pubcache = self.prefix / "lib/python3.14/site-packages/__pycache__"
        self.assertTrue(list(pubcache.glob("pub.*.pyc")), r.stderr)
        self.assertFalse((self.prefix / "bin/__pycache__").exists(),
                         "módulo privado de bin no debe compilarse con -p")
        self.assertFalse(list(pkg.rglob("*.pyc")))
        # -f fuerza recompilación; sin -f no reescribe si es fresco.
        pyc = list(pubcache.glob("pub.*.pyc"))[0]
        first = pyc.stat().st_mtime_ns
        time.sleep(0.02)
        r2 = self.run_helper("py3compile", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(pyc.stat().st_mtime_ns, first)
        time.sleep(0.02)
        r3 = self.run_helper("py3compile", "-f", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertGreater(pyc.stat().st_mtime_ns, first)

    def test_py3compile_v_explicita_requiere_version_instalada(self):
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/pub.py": "value = 1\n"})
        dst = self.prefix / "lib/python3.14/site-packages/pub.py"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("value = 1\n")
        r = self.run_helper("py3compile", "-V", "3.14", "-p", "pkg1",
                            pkgdir=pkg)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("termux-nix maint error:", r.stderr)
        self.assertIn("Requested versions are not installed", r.stderr)
        self.assertFalse((self.prefix / "lib/python3.14/site-packages/__pycache__").exists())

    def test_py3compile_paquete_valido_sin_py_no_falla(self):
        pkg = self.make_pkg(files={"bin/readme": "no python\n"})
        r = self.run_helper("py3compile", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_py3clean_por_version_y_paquete_desconocido(self):
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/mod.py": "x = 1\n"})
        dst = self.prefix / "lib/python3.14/site-packages/mod.py"
        cache = dst.parent / "__pycache__"
        cache.mkdir(parents=True)
        dst.write_text("x = 1\n")
        (cache / "mod.cpython-314.pyc").write_bytes(b"314")
        (cache / "mod.cpython-312.pyc").write_bytes(b"312")
        r = self.run_helper("py3clean", "-p", "pkg1", "-V", "3.14",
                            pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((cache / "mod.cpython-314.pyc").exists())
        self.assertTrue((cache / "mod.cpython-312.pyc").exists())
        r_bad = self.run_helper("py3clean", "-p", "pkg1", "-V", "nope",
                                pkgdir=pkg)
        self.assertEqual(r_bad.returncode, 4, r_bad.stderr)
        self.assertIn("termux-nix maint error:", r_bad.stderr)
        r_unknown = self.run_helper("py3clean", "-p", "no-existe", pkgdir=pkg)
        self.assertNotEqual(r_unknown.returncode, 0)
        self.assertIn("termux-nix maint error:", r_unknown.stderr)

    def test_parse_vrange_abiertos_y_py3clean_optimizados(self):
        mod = load_helper()
        self.assertEqual(mod.parse_vrange("3.14-"), ((3, 14), None))
        self.assertEqual(mod.parse_vrange("-3.12"), (None, (3, 12)))
        self.assertEqual(mod.parse_vrange("3.10-3.14"), ((3, 10), (3, 14)))
        self.assertEqual(mod.parse_vrange("3.14"), ((3, 14), (3, 14)))
        with self.assertRaises(ValueError):
            mod.parse_vrange("3.14-3.10")
        self.assertEqual(mod._cfile_for("/p/lib/python3.14/site-packages/m.py",
                                        (3, 14), 1),
                         "/p/lib/python3.14/site-packages/__pycache__/"
                         "m.cpython-314.opt-1.pyc")
        self.assertEqual(mod._cfile_for("/p/lib/python3.14/site-packages/m.py",
                                        (3, 14), 0),
                         "/p/lib/python3.14/site-packages/__pycache__/"
                         "m.cpython-314.pyc")
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/mod.py": "x = 1\n"})
        dst = self.prefix / "lib/python3.14/site-packages/mod.py"
        cache = dst.parent / "__pycache__"
        cache.mkdir(parents=True)
        dst.write_text("x = 1\n")
        (cache / "mod.cpython-314.pyc").write_bytes(b"plain")
        (cache / "mod.cpython-314.opt-1.pyc").write_bytes(b"opt")
        r = self.run_helper("py3clean", "-p", "pkg1", "-V", "3.14",
                            pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((cache / "mod.cpython-314.pyc").exists())
        self.assertFalse((cache / "mod.cpython-314.opt-1.pyc").exists())

    def test_dpkg_search_relativo_y_sin_argumentos(self):
        pkg = self.make_pkg(files={"bin/foo": "x"})
        path = self.prefix / "bin/foo"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        r = self.run_helper("dpkg-query", "-S", "bin/foo", pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str(path), r.stdout)
        r2 = self.run_helper("dpkg-query", "-S", pkgdir=pkg)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("termux-nix maint error:", r2.stderr)

    def test_py3compile_reemplaza_pyc_enlazado_al_store_sin_mutarlo(self):
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/mod.py": "x = 1\n"})
        dst = self.prefix / "lib/python3.14/site-packages/mod.py"
        cache = dst.parent / "__pycache__"
        cache.mkdir(parents=True)
        dst.write_text("x = 1\n")
        # NAR original con pyc enlazado desde el prefijo (0555/0444).
        store_pyc = self.store / "orig-mod.cpython-314.pyc"
        store_pyc.write_bytes(b"old-store-bytes")
        store_pyc.chmod(0o444)
        pyc = cache / "mod.cpython-314.pyc"
        pyc.symlink_to(store_pyc)
        (self.prefix / "bin" / "python3.14").symlink_to(sys.executable)
        r = self.run_helper("py3compile", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(pyc.is_symlink())
        self.assertNotEqual(pyc.read_bytes(), b"old-store-bytes")
        self.assertEqual(store_pyc.read_bytes(), b"old-store-bytes")

    def test_py3compile_materializa_directorio_symlink_al_store(self):
        pkg = self.make_pkg(files={
            "lib/python3.14/site-packages/pub.py": "x = 1\n"})
        # Prefijo con site-packages como symlink al árbol inmutable del store
        # (caso real: generación expone directorios completos como symlink).
        storetree = self.store / "sometree" / "lib" / "python3.14" / "site-packages"
        storetree.mkdir(parents=True)
        (storetree / "pub.py").write_text("x = 1\n")
        (storetree / "__pycache__").mkdir()
        (self.prefix / "lib" / "python3.14").mkdir(parents=True)
        sp_link = self.prefix / "lib" / "python3.14" / "site-packages"
        sp_link.symlink_to(storetree)
        (self.prefix / "bin" / "python3.14").symlink_to(sys.executable)
        journal = self.state / "activation.tsv"
        journal.write_text("kind\tpath\tsource\tsha256\tbackup\n")
        r = self.run_helper("py3compile", "-p", "pkg1", pkgdir=pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        sp = self.prefix / "lib" / "python3.14" / "site-packages"
        self.assertFalse(sp.is_symlink())
        self.assertTrue(sp.is_dir())
        pycs = list((sp / "__pycache__").glob("pub.*.pyc"))
        self.assertTrue(pycs, r.stderr)
        self.assertFalse(list(storetree.rglob("*.pyc")))
        # El journal debe reflejar la materialización para que el motor no
        # la vea como deriva permanente y la trate como no-op idempotente.
        self.assertIn(
            f"materialized\t{sp}\t{storetree}\t-\t-",
            journal.read_text().splitlines())

    def test_candidate_store_dirs_excluye_inactivos_y_journal_ajeno(self):
        mod = load_helper()
        active = self.make_pkg("activo", "1.0")
        inactive = self.make_pkg("inactivo", "2.0")
        from_journal = self.make_pkg("journalpkg", "3.0")
        gen = self.store / "generacion-manifest"
        gen.mkdir()
        manifest = {
            "elements": {
                "ok": {
                    "active": True,
                    "storePaths": [str(active), "b64:no-es-ruta", 123],
                },
                "off": {
                    "active": False,
                    "storePaths": [str(inactive)],
                },
                "raro": "no-dict",
                "sin-lista": {"storePaths": "no-lista"},
            }
        }
        (gen / "manifest.json").write_text(json.dumps(manifest),
                                           encoding="utf-8")
        profiles = self.prefix / "nix/var/nix/profiles"
        profiles.mkdir(parents=True)
        (profiles / "default").symlink_to(gen)
        # Journal con un store path de otra generación: no debe mezclarse
        # cuando el manifest del perfil activo es resoluble.
        journal = self.state / "activation.tsv"
        journal.write_text(
            "kind\tpath\tsource\tsha256\tbackup\n"
            f"symlink\t{self.prefix}/bin/tool\t{from_journal}/bin/tool\t-\t-\n",
            encoding="utf-8")
        with mock.patch.dict(os.environ, self.env, clear=False):
            dirs = mod.candidate_store_dirs()
        self.assertIn(str(active), dirs)
        self.assertNotIn(str(inactive), dirs)
        self.assertNotIn(str(from_journal), dirs)
        # Sin manifest (postinst de activación fresca) el journal es fallback.
        (gen / "manifest.json").unlink()
        with mock.patch.dict(os.environ, self.env, clear=False):
            dirs_fallback = mod.candidate_store_dirs()
        self.assertIn(str(from_journal), dirs_fallback)


    def test_manifest_de_perfil_corrupto_falla_controlado_sin_usar_journal(self):
        mod = load_helper()
        active = self.make_pkg("activo", "1.0")
        fallback = self.make_pkg("journalpkg", "2.0")
        gen = self.store / "generacion-corrupta"
        gen.mkdir()
        profiles = self.prefix / "nix/var/nix/profiles"
        profiles.mkdir(parents=True)
        (profiles / "default").symlink_to(gen)
        journal = self.state / "activation.tsv"
        journal.write_text(
            "kind\tpath\tsource\tsha256\tbackup\n"
            f"symlink\t{self.prefix}/bin/tool\t{fallback}/bin/tool\t-\t-\n",
            encoding="utf-8")
        for label, body in (
                ("syntax", "{truncado"),
                ("top-level", "[]"),
                ("elements", '{"elements": []}')):
            with self.subTest(label=label):
                (gen / "manifest.json").write_text(body, encoding="utf-8")
                with mock.patch.dict(os.environ, self.env, clear=False):
                    with self.assertRaises(mod.MaintError):
                        mod.candidate_store_dirs()
                r = self.run_helper("dpkg", "-L", "noexiste")
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("termux-nix maint error:", r.stderr)
                self.assertIn("manifest.json", r.stderr)


if __name__ == "__main__":
    unittest.main()
