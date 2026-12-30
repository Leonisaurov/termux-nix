#!/usr/bin/env python3
"""Tests del adaptador de metadatos Pacman sin ejecutar pacman/alpm (M21)."""
import builtins
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pacman_db.py"

spec = importlib.util.spec_from_file_location("pacman_db", SCRIPT)
pdb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pdb)


def make_tar(path: Path, entries: dict[str, tuple[bytes, int]]) -> None:
    """Crea un tar con {nombre: (contenido, modo)}."""
    with tarfile.open(path, "w") as tf:
        for name, (data, mode) in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))


def compress_zstd(raw: bytes) -> bytes:
    """Comprime con zstd del Python o binario; skip si no hay soporte."""
    try:
        from compression import zstd as _zstd  # type: ignore
        return _zstd.compress(raw)
    except ImportError:
        if not pdb.shutil.which("zstd"):
            raise unittest.SkipTest("sin zstd en el entorno Python/binario")
        res = subprocess.run(["zstd", "-c"], input=raw,
                             capture_output=True, check=True)
        return res.stdout


DESC = """\
%FILENAME%
hello-2.12.3-1-x86_64.pkg.tar.xz

%NAME%
hello

%BASE%
hello

%VERSION%
2.12.3-1

%DESC%
Prints a friendly greeting

%ARCH%
x86_64

%CSIZE%
32288

%ISIZE%
92513

%SHA256SUM%
9bf62e729650a2c01e3f0cbb529b21cb13ea68db5b58c19b40b2471b220a3890

%URL%
https://www.gnu.org/software/hello/

%LICENSE%
GPL3

%DEPENDS%
libiconv
readline>=8.3-0
zlib>=1.2.13

%PROVIDES%
hello-bin=2.12.3

%CONFLICTS%
hello-dev

%REPLACES%
hello-legacy

%OPTDEPENDS%
bash: for scripts
ncurses
"""


class VersionTests(unittest.TestCase):
    def test_compare_versions_epoch_y_pkgrel(self):
        self.assertGreater(pdb.compare_versions("1:1.0-1", "2.0-1"), 0)
        self.assertGreater(pdb.compare_versions("1.0-2", "1.0-1"), 0)
        self.assertEqual(pdb.compare_versions("1.0-1", "1.0-1"), 0)
        self.assertGreater(pdb.compare_versions("1.10", "1.9"), 0)
        # Tilde es pre-release: 1.0~rc1 < 1.0
        self.assertLess(pdb.compare_versions("1.0~rc1-1", "1.0-1"), 0)
        self.assertGreater(pdb.compare_versions("1.0a-1", "1.0-1"), 0)
        self.assertLess(pdb.compare_versions("1.0~rc1-1", "1.0-1"), 0)
        self.assertLess(pdb.compare_versions("1.0~rc1-1", "1.0~rc2-1"), 0)

    def test_parse_version(self):
        self.assertEqual(pdb.parse_version("2:1.2.3-4"), (2, "1.2.3", "4"))
        self.assertEqual(pdb.parse_version("1.2.3"), (0, "1.2.3", ""))

    def test_version_satisfies(self):
        self.assertTrue(pdb.version_satisfies("2.12.3-1", ">=", "2.12.3-0"))
        self.assertFalse(pdb.version_satisfies("2.12.3-1", ">", "2.12.3-1"))
        self.assertTrue(pdb.version_satisfies("2.12.3-1", "=", "2.12.3-1"))
        self.assertTrue(pdb.version_satisfies("2.12.3-1", None, None))


class DependencyTests(unittest.TestCase):
    def test_split_dep_y_operadores(self):
        self.assertEqual(pdb.split_dep("readline>=8.3-0"),
                         ("readline", ">=", "8.3-0"))
        self.assertEqual(pdb.split_dep("zlib>=1.2.13"),
                         ("zlib", ">=", "1.2.13"))
        self.assertEqual(pdb.split_dep("foo=1.0"), ("foo", "=", "1.0"))
        self.assertEqual(pdb.split_dep("bar<=2.0"), ("bar", "<=", "2.0"))
        self.assertEqual(pdb.split_dep("plain"), ("plain", None, None))

    def test_parse_dep_field_alternativas_y_optdepends(self):
        deps = pdb.parse_dep_field([
            "libfoo>=1.0", "bar|baz=2.0", "baz=2.0|qux",
        ])
        names = [d["name"] for d in deps]
        self.assertEqual(names, ["libfoo", "bar", "baz", "baz", "qux"])
        self.assertEqual(deps[0], {"name": "libfoo", "op": ">=", "version": "1.0"})
        self.assertEqual(deps[2]["op"], "=")
        opts = pdb.parse_dep_field(["bash: for scripts"])
        self.assertEqual(opts, [{"name": "bash", "op": None, "version": None}])
        self.assertEqual(
            pdb.parse_dep_field(["foo>=1.0: con versión"]),
            [{"name": "foo", "op": ">=", "version": "1.0"}])

    def test_parse_desc(self):
        rec = pdb.parse_desc(DESC)
        self.assertEqual(rec["name"], "hello")
        self.assertEqual(rec["version"], "2.12.3-1")
        self.assertEqual(rec["arch"], "x86_64")
        self.assertEqual(rec["filename"], "hello-2.12.3-1-x86_64.pkg.tar.xz")
        self.assertEqual(rec["sha256"],
                         "9bf62e729650a2c01e3f0cbb529b21cb13ea68db5b58c19b40b2471b220a3890")
        self.assertEqual(rec["depends"][:2],
                         ["libiconv", "readline>=8.3-0"])
        self.assertEqual(rec["provides"], ["hello-bin=2.12.3"])
        self.assertEqual(rec["conflicts"], ["hello-dev"])
        self.assertEqual(rec["replaces"], ["hello-legacy"])
        self.assertEqual(rec["license"], ["GPL3"])

    def test_load_db_lee_desc_depends_y_elige_mayor_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            dep_desc = """\
%DEPENDS%
libiconv
readline>=8.3-0

"""
            with tarfile.open(db, "w") as tf:
                records = {
                    "hello-1.0-1/desc": DESC.replace("2.12.3-1", "1.0-1"),
                    "hello-1.0-1/depends": dep_desc,
                    "hello-2.12.3-1/desc": DESC,
                    "hello-2.12.3-1/depends": dep_desc,
                }
                for name, text in records.items():
                    data = text.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
            loaded = pdb.load_db(db)
            self.assertEqual(set(loaded), {"hello"})
            self.assertEqual(loaded["hello"]["version"], "2.12.3-1")
            self.assertEqual(loaded["hello"]["id"], "hello-2.12.3-1")
            self.assertEqual(loaded["hello"]["depends"],
                             ["libiconv", "readline>=8.3-0", "zlib>=1.2.13"])

    def test_normalize_record(self):
        rec = pdb.parse_desc(DESC)
        norm = pdb.normalize_record(
            rec, "termux-pacman-main", "x86_64",
            "https://service.termux-pacman.dev/main")
        self.assertEqual(norm["name"], "hello")
        self.assertEqual(norm["source"], "termux-pacman-main")
        self.assertEqual(norm["format"], "pacman")
        self.assertEqual(norm["url"],
                         "https://service.termux-pacman.dev/main/x86_64/hello-2.12.3-1-x86_64.pkg.tar.xz")
        self.assertEqual(norm["sha256"], rec["sha256"])
        self.assertEqual(norm["depends"][0], {"name": "libiconv", "op": None, "version": None})
        self.assertEqual(norm["conflicts"][0]["name"], "hello-dev")
        self.assertEqual(norm["extra"]["base"], "hello")


class ArchiveTests(unittest.TestCase):
    def test_parse_pkg_archive_metadatos_scripts_conffiles_alternativas(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "demo-1.0-1-x86_64.pkg.tar.xz"
            pkginfo = b"""\
pkgname = demo
pkgver = 1.0-1
pkgdesc = Demo package
url = https://example.test/demo
arch = x86_64
packager = Termux
builddate = 1700000000
license = MIT
depend = libc>=1.0
optdepend = bash: optional scripts
conflict = demo-old
provides = demo-bin=1.0
backup = etc/demo.conf
backup = etc/other.conf
"""
            install = b"""\
post_install() {
  echo "installed $1"
}
pre_install() {
  if [ -n "$1" ]; then
    echo nested
  fi
}
helper() {
  echo not a hook
}
"""
            alt = b"""\
# alternativa de editor
editor : vim : 20 : bin/vi : /usr/bin/vim
editor : nano : 10 : bin/vi : /usr/bin/nano
"""
            entries = {
                ".PKGINFO": (pkginfo, 0o644),
                ".INSTALL": (install, 0o644),
                ".MTREE": (b"ignored", 0o644),
                "usr/bin/demo": (b"#!/bin/sh\n", 0o755),
                "etc/demo.conf": (b"key=value\n", 0o644),
                "share/pacman-alternatives/editor.alt": (alt, 0o644),
            }
            make_tar(pkg, entries)
            # symlink
            with tarfile.open(pkg, "a") as tf:
                info = tarfile.TarInfo("usr/bin/demo-link")
                info.type = tarfile.SYMTYPE
                info.linkname = "demo"
                tf.addfile(info)
            parsed = pdb.parse_pkg_archive(pkg)
            self.assertEqual(parsed["name"], "demo")
            self.assertEqual(parsed["version"], "1.0-1")
            self.assertEqual(parsed["depends"][0]["name"], "libc")
            self.assertEqual(parsed["optdepends"][0]["name"], "bash")
            self.assertEqual(parsed["conflicts"][0]["name"], "demo-old")
            self.assertEqual(parsed["provides"][0]["name"], "demo-bin")
            self.assertEqual(parsed["conffiles"], ["etc/demo.conf", "etc/other.conf"])
            self.assertIn("post_install", parsed["scripts"])
            self.assertIn("pre_install", parsed["scripts"])
            self.assertNotIn("helper", parsed["scripts"])
            self.assertIn("nested", parsed["scripts"]["pre_install"])
            self.assertEqual({a["name"] for a in parsed["alternatives"]},
                             {"vim", "nano"})
            files = {f["path"]: f for f in parsed["files"]}
            self.assertEqual(files["usr/bin/demo"]["mode"] & 0o777, 0o755)
            self.assertEqual(files["usr/bin/demo-link"]["type"], "symlink")
            self.assertEqual(files["usr/bin/demo-link"]["link"], "demo")
            self.assertNotIn(".PKGINFO", files)
            self.assertNotIn(".INSTALL", files)



class PacmanAdapterRegressionTests(unittest.TestCase):
    def test_parse_dep_groups_preserva_or_y_operadores_alpm(self):
        groups = pdb.parse_dep_groups(["libfoo>=1.0", "bar|baz=2.0"])
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0][0]["name"], "libfoo")
        self.assertEqual(groups[1][0]["name"], "bar")
        self.assertEqual(groups[1][1]["name"], "baz")
        self.assertEqual(groups[1][1]["op"], "=")
        with self.assertRaises(pdb.PacmanError):
            pdb.parse_dep_field(["foo!=1.0"])

    def test_version_satisfies_requires_declared_version(self):
        self.assertFalse(pdb.version_satisfies(None, ">=", "1.0"))
        self.assertFalse(pdb.version_satisfies("", "=", "1.0"))
        self.assertTrue(pdb.version_satisfies(None, None, None))

    def test_load_db_depends_separado_preserva_grupos_or(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            with tarfile.open(db, "w") as tf:
                data = DESC.encode()
                info = tarfile.TarInfo("hello-2.12.3-1/desc")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
                dep = b"%DEPENDS%\nalpha|beta>=2.0\ngamma\n"
                info = tarfile.TarInfo("hello-2.12.3-1/depends")
                info.size = len(dep)
                tf.addfile(info, io.BytesIO(dep))
            loaded = pdb.load_db(db)
            rec = loaded["hello"]
            or_groups = [g for g in rec["depends_groups"]
                         if [a["name"] for a in g] == ["alpha", "beta"]]
            self.assertEqual(len(or_groups), 1)
            self.assertEqual(or_groups[0][1]["op"], ">=")
            self.assertEqual(len(rec["depends_groups"]), 5)
            norm = pdb.normalize_record(rec, "s", "x86_64",
                                        "https://example.test/repo")
            or_norm = [g for g in norm["depends_groups"]
                       if [a["name"] for a in g] == ["alpha", "beta"]]
            self.assertEqual(len(or_norm), 1)
            self.assertEqual(or_norm[0][1]["op"], ">=")

    def test_pkg_archive_pkgbase_split_y_operaciones_no_soportadas(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "demo-1.0-1-x86_64.pkg.tar.xz"
            pkginfo = b"pkgname = demo\npkgbase = demo-base\npkgver = 1.0-1\narch = x86_64\n"
            install = b"""\
post_install() {
  echo ok
}
helper() {
  systemctl restart demo
}
"""
            make_tar(pkg, {
                ".PKGINFO": (pkginfo, 0o644),
                ".INSTALL": (install, 0o644),
                "usr/share/libalpm/hooks/demo.hook": (b"hook", 0o644),
                "usr/bin/demo": (b"x", 0o755),
            })
            parsed = pdb.parse_pkg_archive(pkg)
            self.assertEqual(parsed["base"], "demo-base")
            self.assertTrue(parsed["split_package"])
            kinds = {u["kind"] for u in parsed["unsupported_operations"]}
            self.assertIn("install-script-function", kinds)
            self.assertIn("install-script-command", kinds)
            self.assertIn("package-operation-file", kinds)
            self.assertEqual(set(parsed["scripts"]), {"post_install"})

    def test_verify_detached_signature_acepta_subclave_de_primaria(self):
        primary = "A" * 40
        sub = "B" * 40
        verify_line = (f"[GNUPG:] VALIDSIG {sub} 2026-01-01 1700000000 0 "
                       f"4 0 22 8 00 {primary}\n")
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "--show-keys" in cmd:
                return SimpleNamespace(
                    returncode=0, stderr="",
                    stdout=f"pub:u:255:22:key:1:0:\nfpr:::::::::{primary}:\n")
            if "--import" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=0, stderr="",
                                   stdout=verify_line)

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "main.db"
            sig = Path(tmp) / "main.db.sig"
            key = Path(tmp) / "key.pub"
            data.write_bytes(b"x")
            sig.write_bytes(b"y")
            key.write_bytes(b"z")
            with mock.patch.object(pdb.shutil, "which", return_value="/usr/bin/gpg"), \
                    mock.patch.object(pdb.subprocess, "run", side_effect=fake_run):
                got = pdb.verify_detached_signature(data, sig, key, primary)
                self.assertEqual(got, sub)
                bad_primary = "C" * 40
                verify_line = (f"[GNUPG:] VALIDSIG {sub} 2026-01-01 1700000000 0 "
                               f"4 0 22 8 00 {bad_primary}\n")
                with self.assertRaises(pdb.PacmanError):
                    pdb.verify_detached_signature(data, sig, key, primary)

    def test_zstd_db_se_lee_o_falla_explicito(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            data = DESC.encode()
            info = tarfile.TarInfo("hello-2.12.3-1/desc")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            db.write_bytes(compress_zstd(buf.getvalue()))
            loaded = pdb.load_db(db)
            self.assertEqual(loaded["hello"]["version"], "2.12.3-1")

            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tf:
                pkginfo = b"pkgname = demo\npkgver = 1.0-1\narch = x86_64\n"
                for name, data in ((".PKGINFO", pkginfo),
                                   ("usr/bin/demo", b"#!/bin/sh\n")):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    info.mode = 0o755
                    tf.addfile(info, io.BytesIO(data))
            pkg = Path(tmp) / "demo-1.0-1-x86_64.pkg.tar.zst"
            pkg.write_bytes(compress_zstd(buf.getvalue()))
            parsed = pdb.parse_pkg_archive(pkg)
            self.assertEqual(parsed["name"], "demo")
            self.assertEqual(parsed["version"], "1.0-1")
            self.assertEqual({f["path"] for f in parsed["files"]},
                             {"usr/bin/demo"})

    def test_tnx_r02_zstd_backends_equivalentes_y_fallo_controlado(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            data = DESC.encode()
            info = tarfile.TarInfo("hello-2.12.3-1/desc")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        tar_bytes = buf.getvalue()
        real_import = builtins.__import__

        def no_stdlib_compression(name, *args, **kwargs):
            if name in ("compression", "compression.zstd"):
                raise ImportError(name)
            return real_import(name, *args, **kwargs)

        class _Reader:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return tar_bytes

        class _Decompressor:
            def stream_reader(self, fh):
                return _Reader()

        fake_zstandard = SimpleNamespace(
            ZstdDecompressor=lambda: _Decompressor())

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            # Cabecera mágica zstd + datos opacos: obliga a usar un backend
            # de descompresión en lugar de que tarfile lo detecte.
            db.write_bytes(b"\x28\xb5\x2f\xfd" + b"opaque-zstd-payload")

            # 1) Backend Python zstandard, sin compression.zstd.
            with mock.patch("builtins.__import__",
                            side_effect=no_stdlib_compression), \
                    mock.patch.dict(sys.modules,
                                    {"zstandard": fake_zstandard}), \
                    mock.patch.object(pdb.shutil, "which", return_value=None):
                via_py = pdb.load_db(db)
            self.assertEqual(via_py["hello"]["version"], "2.12.3-1")

            # 2) Binario zstd, sin módulos Python: mismo resultado parseado.
            fake_run = SimpleNamespace(returncode=0, stdout=tar_bytes,
                                       stderr=b"")
            with mock.patch("builtins.__import__",
                            side_effect=no_stdlib_compression), \
                    mock.patch.dict(sys.modules, {"zstandard": None}), \
                    mock.patch.object(pdb.shutil, "which",
                                      return_value="/usr/bin/zstd"), \
                    mock.patch.object(pdb.subprocess, "run",
                                      return_value=fake_run) as run:
                via_bin = pdb.load_db(db)
            self.assertEqual(via_bin, via_py)
            self.assertEqual(run.call_args.args[0][0], "zstd")

            # 3) Fallo del binario zstd: error explícito, no silencioso.
            bad_run = SimpleNamespace(returncode=1, stdout=b"",
                                      stderr=b"corrupt stream")
            with mock.patch("builtins.__import__",
                            side_effect=no_stdlib_compression), \
                    mock.patch.dict(sys.modules, {"zstandard": None}), \
                    mock.patch.object(pdb.shutil, "which",
                                      return_value="/usr/bin/zstd"), \
                    mock.patch.object(pdb.subprocess, "run",
                                      return_value=bad_run):
                with self.assertRaisesRegex(pdb.PacmanError,
                                            "zstd falló al descomprimir"):
                    pdb.load_db(db)

            # 4) Ningún backend disponible: fallo controlado explícito.
            with mock.patch("builtins.__import__",
                            side_effect=no_stdlib_compression), \
                    mock.patch.dict(sys.modules, {"zstandard": None}), \
                    mock.patch.object(pdb.shutil, "which", return_value=None):
                with self.assertRaisesRegex(
                        pdb.PacmanError,
                        "compresión zstd no soportada"):
                    pdb.load_db(db)


if __name__ == "__main__":
    unittest.main()
