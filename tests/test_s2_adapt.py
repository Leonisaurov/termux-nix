#!/usr/bin/env python3
"""Tests del adaptador S1 -> S2 (scripts/s2-adapt.py).

No compila ni ejecuta payloads: usa árboles falsos, ELF sintéticos y un stub
de `nix-store`/`patchelf` script en Python para probar la planificación y la
verificación de no modificación del origen.
"""
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "s2-adapt.py"
CLASSIFIER = ROOT / "scripts" / "classify-autonomy.py"
PREFIX = "/data/data/com.termux/files/usr"

spec = importlib.util.spec_from_file_location("classify_autonomy", CLASSIFIER)
cls_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cls_mod)

spec2 = importlib.util.spec_from_file_location("s2_adapt", SCRIPT)
adapt_mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(adapt_mod)


def build_elf(
    *,
    bits=64,
    endian="little",
    e_type=3,
    machine=183,
    interp=None,
    needed=(),
    rpath=None,
    runpath=None,
    soname=None,
    extra_strings=(),
    static=False,
):
    """Genera un ELF mínimo con PT_LOAD (+PT_INTERP/PT_DYNAMIC)."""
    fmt = "<" if endian == "little" else ">"
    ident = (
        b"\x7fELF"
        + bytes([2 if bits == 64 else 1, 1 if endian == "little" else 2, 1, 0])
        + b"\x00" * 8
    )
    ehsize = 64 if bits == 64 else 52
    phentsize = 56 if bits == 64 else 32
    interp_bytes = interp.encode() + b"\x00" if interp is not None else b""
    phnum = 1 + (1 if interp is not None else 0) + (0 if static else 1)
    interp_off = ehsize + phnum * phentsize
    dynstr_off = interp_off + len(interp_bytes)
    dynstr = bytearray(b"\x00")

    def add_str(value):
        if value is None:
            return None
        off = len(dynstr)
        dynstr.extend(value.encode() + b"\x00")
        return off

    entries = []
    for name in needed:
        entries.append((cls_mod.DT_NEEDED, add_str(name)))
    if soname is not None:
        entries.append((cls_mod.DT_SONAME, add_str(soname)))
    if rpath is not None:
        entries.append((cls_mod.DT_RPATH, add_str(rpath)))
    if runpath is not None:
        entries.append((cls_mod.DT_RUNPATH, add_str(runpath)))
    if not static:
        entries.append((cls_mod.DT_STRTAB, dynstr_off))
        entries.append((cls_mod.DT_STRSZ, len(dynstr)))
        entries.append((cls_mod.DT_NULL, 0))
    if not static:
        entry_size = 16 if bits == 64 else 8
        dynamic_off = dynstr_off + len(dynstr)
        dynamic_size = len(entries) * entry_size
        dynamic = bytearray()
        for tag, val in entries:
            if bits == 64:
                dynamic.extend(struct.pack(fmt + "qQ", tag, val or 0))
            else:
                dynamic.extend(struct.pack(fmt + "iI", tag, val or 0))
    else:
        dynamic_off = 0
        dynamic_size = 0
        dynamic = bytearray()
    tail = b"".join(s.encode() + b"\x00" for s in extra_strings)
    total = dynstr_off + len(dynstr) + dynamic_size + len(tail)
    phdrs = bytearray()
    if bits == 64:
        phdrs.extend(struct.pack(
            fmt + "IIQQQQQQ", cls_mod.PT_LOAD, 5, 0, 0, 0, total, total, 0x1000))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", cls_mod.PT_INTERP, 4, interp_off, interp_off,
                interp_off, len(interp_bytes), len(interp_bytes), 1))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", cls_mod.PT_DYNAMIC, 6, dynamic_off,
                dynamic_off, dynamic_off, dynamic_size, dynamic_size, 8))
    else:
        phdrs.extend(struct.pack(
            fmt + "IIIIIIII", cls_mod.PT_LOAD, 0, 0, 0, total, total, 5, 0x1000))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", cls_mod.PT_INTERP, interp_off, interp_off,
                interp_off, len(interp_bytes), len(interp_bytes), 4, 1))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", cls_mod.PT_DYNAMIC, dynamic_off, dynamic_off,
                dynamic_off, dynamic_size, dynamic_size, 6, 8))
    if bits == 64:
        header = struct.pack(
            fmt + "HHIQQQIHHHHHH",
            e_type, machine, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0)
    else:
        header = struct.pack(
            fmt + "HHIIIIIHHHHHH",
            e_type, machine, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0)
    data = (ident + bytes(header) + bytes(phdrs) + interp_bytes
            + bytes(dynstr) + bytes(dynamic) + tail)
    assert len(data) == total
    return data


def write_file(root: Path, rel: str, content, mode=None) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)
    if mode is not None:
        os.chmod(path, mode)
    return path


STUB_PATCHELF = r'''#!/usr/bin/env python3
import os
import sys
args = sys.argv[1:]
log = os.environ.get("S2_TEST_PATCHELF_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(" ".join(args) + "\n")
new = None
files = []
i = 0
while i < len(args):
    a = args[i]
    if a == "--set-rpath":
        new = args[i + 1]
        i += 2
        continue
    if a.startswith("--"):
        i += 1
        continue
    files.append(a)
    i += 1
if new is None or not files:
    sys.exit(2)
path = files[-1]
data = open(path, "rb").read()
old = b"/data/data/com.termux/files/usr/lib\x00"
if old in data:
    enc = new.encode() + b"\x00"
    if len(enc) > len(old):
        sys.exit(3)
    enc = enc + b"\x00" * (len(old) - len(enc))
    idx = data.find(old)
    data = data[:idx] + enc + data[idx + len(old):]
    open(path, "wb").write(data)
sys.exit(0)
'''

STUB_NIX_STORE = r'''#!/bin/sh
set -eu
if [ "${1:-}" != "--add" ]; then
    echo "stub nix-store solo implementa --add" >&2
    exit 2
fi
src=$2
store=${NIX_STORE_DIR:?}
base=$(basename "$src")
dest="$store/00000000000000000000000000000000-$base"
rm -rf "$dest"
cp -a "$src" "$dest"
printf '%s\n' "$dest"
'''


class S2AdaptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "orig"
        self.root.mkdir()
        self.tmpdir = self.tmp / "tmpdir"
        self.tmpdir.mkdir()

    def run_adapt(self, *args, env_extra=None, check=False):
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmpdir)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True, env=env)
        if check and proc.returncode != 0:
            self.fail(f"s2-adapt falló rc={proc.returncode}: {proc.stderr}")
        return proc

    def new_stage_parent(self, name="stage"):
        p = self.tmp / name
        p.mkdir(exist_ok=True)
        return p

    def test_copy_preserves_tree_and_metadata_is_deterministic(self):
        write_file(self.root, "bin/tool", "#!/system/bin/sh\necho ok\n", 0o755)
        write_file(self.root, "lib/libx.so.1", b"fake-binary\x00data", 0o644)
        os.symlink("libx.so.1", self.root / "lib" / "libx.so")
        write_file(self.root, "nix-support/termux-meta",
                   "pkg=hello\nversion=1.0\n")
        before = adapt_mod.tree_manifest(self.root)

        p1 = self.run_adapt(
            "--root", str(self.root), "--stage-parent",
            str(self.new_stage_parent("s1")), check=True)
        p2 = self.run_adapt(
            "--root", str(self.root), "--stage-parent",
            str(self.new_stage_parent("s2")), check=True)
        out1, out2 = p1.stdout.strip(), p2.stdout.strip()
        self.assertNotEqual(out1, str(self.root))
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)
        self.assertEqual(adapt_mod.tree_manifest(Path(out1)),
                         adapt_mod.tree_manifest(Path(out2)))
        self.assertEqual(
            (Path(out1) / "nix-support/termux-s2").read_text(),
            (Path(out2) / "nix-support/termux-s2").read_text())
        self.assertEqual(
            (Path(out1) / "nix-support/termux-meta").read_text(),
            "pkg=hello\nversion=1.0\n")
        meta = (Path(out1) / "nix-support/termux-s2").read_text()
        self.assertIn("schema=1", meta)
        self.assertIn("origin=orig", meta)
        self.assertIn("origin_class=autonomous", meta)
        self.assertTrue((Path(out1) / "bin/tool").is_file())
        self.assertEqual(os.stat(Path(out1) / "bin/tool").st_mode & 0o777, 0o755)
        self.assertTrue((Path(out1) / "lib/libx.so").is_symlink())
        self.assertEqual(os.readlink(Path(out1) / "lib/libx.so"), "libx.so.1")

    def test_shebang_map_and_interpreter(self):
        write_file(self.root, "bin/bash-tool",
                   f"#!{PREFIX}/bin/bash\necho hi\n", 0o755)
        proc = self.run_adapt(
            "--root", str(self.root),
            "--map", f"{PREFIX}=/nix/store/aaa-bash",
            "--stage-parent", str(self.new_stage_parent("sm")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = Path(proc.stdout.strip())
        first = (out / "bin/bash-tool").read_text().splitlines()[0]
        self.assertEqual(first, "#!/nix/store/aaa-bash/bin/bash")
        meta = (out / "nix-support/termux-s2").read_text()
        self.assertIn('"type":"shebang"', meta)

        root2 = self.tmp / "orig2"
        root2.mkdir()
        write_file(root2, "bin/py",
                   "#!/usr/bin/env python3\nprint(1)\n", 0o755)
        proc2 = self.run_adapt(
            "--root", str(root2),
            "--interpreter", "python3=/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.new_stage_parent("sm2")))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        out2 = Path(proc2.stdout.strip())
        self.assertEqual(
            (out2 / "bin/py").read_text().splitlines()[0],
            "#!/nix/store/bbb-python/bin/python3")

    def test_unmapped_prefix_shebang_fails_clean(self):
        write_file(self.root, "bin/tool",
                   f"#!{PREFIX}/bin/bash\necho hi\n", 0o755)
        before = adapt_mod.tree_manifest(self.root)
        stage = self.new_stage_parent("su")
        proc = self.run_adapt("--root", str(self.root),
                              "--stage-parent", str(stage))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sin mapeo", proc.stderr)
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)
        self.assertEqual(list(stage.iterdir()), [])

    def test_text_map_only_static_locations(self):
        write_file(self.root, "share/app/data.txt",
                   f"root={PREFIX}/share/app\n")
        write_file(self.root, "etc/app.conf", f"plugin={PREFIX}/lib/x.so\n")
        proc = self.run_adapt(
            "--root", str(self.root),
            "--text-map", f"{PREFIX}=/nix/store/aaa-app",
            "--stage-parent", str(self.new_stage_parent("st")),
            check=True)
        out = Path(proc.stdout.strip())
        self.assertEqual(
            (out / "share/app/data.txt").read_text(),
            "root=/nix/store/aaa-app/share/app\n")
        self.assertEqual(
            (out / "etc/app.conf").read_text(),
            f"plugin={PREFIX}/lib/x.so\n")

    def test_elf_rpath_requires_patchelf_and_stub_rewrites(self):
        elf = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", elf, 0o755)
        before = adapt_mod.tree_manifest(self.root)

        # Sin patchelf: clasifica y falla limpio.
        proc = self.run_adapt(
            "--root", str(self.root),
            "--stage-parent", str(self.new_stage_parent("np")))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("patchelf", proc.stderr)
        self.assertIn("path-adaptable", proc.stderr)
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)

        # Con stub patchelf: RUNPATH reescrito a $ORIGIN/../lib.
        stub = self.tmp / "patchelf"
        stub.write_text(STUB_PATCHELF, encoding="utf-8")
        os.chmod(stub, 0o755)
        log = self.tmp / "patchelf.log"
        proc = self.run_adapt(
            "--root", str(self.root), "--patchelf", str(stub),
            "--rpath-mode", "origin",
            "--stage-parent", str(self.new_stage_parent("wp")),
            env_extra={"S2_TEST_PATCHELF_LOG": str(log)},
            check=True)
        out = Path(proc.stdout.strip())
        info = cls_mod.parse_elf((out / "bin/tool").read_bytes())
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["runpath"], ["$ORIGIN/../lib"])
        self.assertIn("--set-rpath", log.read_text())
        meta = (out / "nix-support/termux-s2").read_text()
        self.assertIn('"type":"elf-rpath"', meta)
        self.assertIn('$ORIGIN/../lib', meta)

        # Modo closure con lib/ real del cierre en el RUNPATH.
        libdir = self.tmp / "closure" / "lib"
        libdir.mkdir(parents=True)
        proc2 = self.run_adapt(
            "--root", str(self.root), "--patchelf", str(stub),
            "--closure-lib", str(libdir), "--rpath-mode", "closure",
            "--stage-parent", str(self.new_stage_parent("wc")),
            check=True)
        out2 = Path(proc2.stdout.strip())
        info2 = cls_mod.parse_elf((out2 / "bin/tool").read_bytes())
        self.assertEqual(info2["runpath"], [str(libdir)])

    def test_wrapper_deterministic_with_closure(self):
        write_file(self.root, "bin/tool",
                   "#!/usr/bin/env python3\nprint(1)\n", 0o755)
        libdir = self.tmp / "dep" / "lib"
        libdir.mkdir(parents=True)
        p1 = self.run_adapt(
            "--root", str(self.root), "--wrap", "bin/tool",
            "--interpreter", "python3=/nix/store/bbb-python/bin/python3",
            "--closure-lib", str(libdir),
            "--stage-parent", str(self.new_stage_parent("w1")),
            check=True)
        p2 = self.run_adapt(
            "--root", str(self.root), "--wrap", "bin/tool",
            "--interpreter", "python3=/nix/store/bbb-python/bin/python3",
            "--closure-lib", str(libdir),
            "--stage-parent", str(self.new_stage_parent("w2")),
            check=True)
        out1, out2 = Path(p1.stdout.strip()), Path(p2.stdout.strip())
        wrapper = (out1 / "bin/tool").read_text()
        self.assertTrue(wrapper.startswith("#!/system/bin/sh\n"))
        self.assertNotIn("date", wrapper)
        self.assertIn(f"LD_LIBRARY_PATH='{libdir}'", wrapper)
        self.assertIn("exec /nix/store/bbb-python/bin/python3", wrapper)
        self.assertIn('"$d/tool.s2-real" "$@"', wrapper)
        self.assertTrue((out1 / "bin/tool.s2-real").is_file())
        self.assertIn(
            "termux-s2 wrapper target",
            (out1 / "bin/tool.s2-real").read_text().splitlines()[0])
        self.assertEqual(adapt_mod.tree_manifest(out1),
                         adapt_mod.tree_manifest(out2))
        meta = (out1 / "nix-support/termux-s2").read_text()
        self.assertIn('"type":"wrapper"', meta)

    def test_shebang_too_long_requires_wrap(self):
        write_file(self.root, "bin/tool",
                   f"#!{PREFIX}/bin/bash\necho hi\n", 0o755)
        proc = self.run_adapt(
            "--root", str(self.root),
            "--interpreter",
            "bash=/nix/store/" + "a" * 32 + "-very-long-bash/bin/bash",
            "--shebang-max", "40",
            "--stage-parent", str(self.new_stage_parent("sl")))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("demasiado largo", proc.stderr)

    def test_refuses_rebuild_required_origin(self):
        write_file(self.root, "bin/blob",
                   b"\x00\x01" + PREFIX.encode() + b"/lib/x\x00", 0o755)
        before = adapt_mod.tree_manifest(self.root)
        proc = self.run_adapt(
            "--root", str(self.root),
            "--stage-parent", str(self.new_stage_parent("rr")))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("rebuild-required", proc.stderr)
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)

    def test_store_readonly_source_is_copied_writable_to_staging(self):
        # Un store Nix real tiene directorios 0555 y ficheros 0444: la
        # adaptación debe hacer escribible la COPIA, nunca el origen.
        write_file(self.root, "bin/tool", "#!/system/bin/sh\necho ok\n", 0o555)
        write_file(self.root, "share/data.txt", "dato\n", 0o444)
        os.chmod(self.root, 0o555)
        before = adapt_mod.tree_manifest(self.root)
        stub = self.tmp / "nix-store"
        stub.write_text(STUB_NIX_STORE, encoding="utf-8")
        os.chmod(stub, 0o755)
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        proc = self.run_adapt(
            "--root", str(self.root), "--store-dir", str(fake_store),
            "--nix-store", str(stub),
            "--stage-parent", str(self.tmpdir), check=True)
        out = Path(proc.stdout.strip())
        self.assertTrue((out / "bin/tool").is_file())
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)
        self.assertEqual(os.stat(self.root / "share/data.txt").st_mode & 0o222, 0)
        # El staging se limpia; el resultado (copia del stub) existe.
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_store_paths_under_prefix_are_not_mutable_prefix(self):
        # Un RUNPATH a $PREFIX/nix/store/<hash>-pcre2/lib es una referencia
        # al store (permitida), no una fuga del prefijo mutable.
        pfx = "/data/data/com.termux/files/usr"
        store_lib = f"{pfx}/nix/store/a9lndig88kv7nlrf9rihwbpg3kshjs6b-termux-pcre2-10.50-x86_64/lib"
        self.assertTrue(adapt_mod.is_store_path(store_lib, pfx))
        self.assertTrue(adapt_mod.is_store_path("/nix/store/abc-foo/lib", pfx))
        self.assertFalse(adapt_mod.is_prefix_path(store_lib, pfx))
        self.assertFalse(adapt_mod.is_prefix_path("/nix/store/abc-foo/lib", pfx))
        self.assertTrue(adapt_mod.is_prefix_path(f"{pfx}/lib", pfx))
        self.assertTrue(adapt_mod.is_prefix_path(pfx, pfx))
        # rewrite_rpath_entries reescribe $PREFIX/lib y conserva store paths.
        adapter = adapt_mod.Adapter(
            root=self.root, prefix=pfx,
            classifier=None,
            patchelf=None, closure_libs=[store_lib], rpath_mode="auto",
            shebang_maps=[], interpreters={}, text_maps=[], wraps=set(),
            shebang_max=255)
        entries, changed = adapter.rewrite_rpath_entries([f"{pfx}/lib"])
        self.assertTrue(changed)
        self.assertEqual(entries, [store_lib, "$ORIGIN/../lib"])
        entries2, changed2 = adapter.rewrite_rpath_entries([store_lib, "$ORIGIN/../lib"])
        self.assertFalse(changed2)
        self.assertEqual(entries2, [store_lib, "$ORIGIN/../lib"])

    def test_store_add_stub_returns_new_path_and_preserves_origin(self):
        write_file(self.root, "bin/tool", "#!/system/bin/sh\necho ok\n", 0o755)
        write_file(self.root, "nix-support/termux-meta", "pkg=demo\n")
        before = adapt_mod.tree_manifest(self.root)
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        stub = self.tmp / "nix-store"
        stub.write_text(STUB_NIX_STORE, encoding="utf-8")
        os.chmod(stub, 0o755)
        out_json = self.tmp / "out.json"
        proc = self.run_adapt(
            "--root", str(self.root), "--store-dir", str(fake_store),
            "--nix-store", str(stub), "--out", str(out_json), "--json",
            check=True)
        doc = json.loads(proc.stdout)
        expected = fake_store / ("0" * 32 + "-orig-s2")
        self.assertEqual(doc["newPath"], str(expected))
        self.assertEqual(doc["originUnchanged"], True)
        self.assertEqual(doc["originManifest"], before)
        self.assertEqual(doc["resultClass"], "autonomous")
        self.assertTrue(expected.is_dir())
        self.assertEqual((expected / "bin/tool").read_text(),
                         "#!/system/bin/sh\necho ok\n")
        self.assertTrue((expected / "nix-support/termux-meta").is_file())
        self.assertTrue((expected / "nix-support/termux-s2").is_file())
        self.assertEqual(json.loads(out_json.read_text()), doc)
        self.assertEqual(adapt_mod.tree_manifest(self.root), before)
        # El staging temporal se limpia tras nix-store --add.
        self.assertEqual(list(self.tmpdir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
