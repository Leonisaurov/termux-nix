#!/usr/bin/env python3
"""Tests del adaptador de metadatos Pacman sin ejecutar pacman/alpm (M21)."""
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
