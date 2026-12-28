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
import struct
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
raw = bytearray(open(path, "rb").read())
old = b"/data/data/com.termux/files/usr/lib"
idx = raw.find(old + b"\x00")
if idx < 0:
    sys.exit(0)
enc = new.encode() + b"\x00"
old_len = len(old) + 1
delta = len(enc) - old_len
if delta <= 0:
    raw[idx:idx + old_len] = enc + b"\x00" * (-delta)
    open(path, "wb").write(raw)
    sys.exit(0)
# ELF64 little endian sintetico (PT_LOAD + PT_INTERP + PT_DYNAMIC): insertar
# bytes en dynstr y reajustar PT_LOAD/PT_DYNAMIC/DT_STRSZ.
if raw[:4] != b"\x7fELF" or raw[4] != 2 or raw[5] != 1:
    sys.exit(3)
e_phoff = struct.unpack_from("<Q", raw, 32)[0]
e_phentsize = struct.unpack_from("<H", raw, 54)[0]
e_phnum = struct.unpack_from("<H", raw, 56)[0]
load_ph = None
dyn_ph = None
for n in range(e_phnum):
    off = e_phoff + n * e_phentsize
    p_type = struct.unpack_from("<I", raw, off)[0]
    if p_type == 1:
        load_ph = off
    elif p_type == 2:
        dyn_ph = off
if load_ph is None or dyn_ph is None:
    sys.exit(3)
dyn_off = struct.unpack_from("<Q", raw, dyn_ph + 8)[0]
dyn_sz = struct.unpack_from("<Q", raw, dyn_ph + 32)[0]
# Insertar delta ceros justo tras el antiguo NUL.
raw[idx + old_len:idx + old_len] = b"\x00" * delta
raw[idx:idx + len(enc)] = enc
# Actualizar DT_STRSZ (tag 10) y la posicion del segmento dinamico.
dyn_off_new = dyn_off + delta if dyn_off > idx else dyn_off
for pos in range(dyn_off_new, dyn_off_new + dyn_sz, 16):
    tag, val = struct.unpack_from("<QQ", raw, pos)
    if tag == 0:
        break
    if tag == 10:  # DT_STRSZ
        struct.pack_into("<Q", raw, pos + 8, val + delta)
# PT_DYNAMIC: p_offset, p_vaddr, p_paddr
if dyn_off > idx:
    for field in (8, 16, 24):
        v = struct.unpack_from("<Q", raw, dyn_ph + field)[0]
        struct.pack_into("<Q", raw, dyn_ph + field, v + delta)
# PT_LOAD: p_filesz (32), p_memsz (40)
for field in (32, 40):
    v = struct.unpack_from("<Q", raw, load_ph + field)[0]
    struct.pack_into("<Q", raw, load_ph + field, v + delta)
open(path, "wb").write(raw)
sys.exit(0)
'''

STUB_NIX_STORE = r'''#!/usr/bin/env python3
import os
import shutil
import sys

args = sys.argv[1:]
store = os.environ.get("NIX_STORE_DIR")
if not store:
    sys.exit("stub nix-store: falta NIX_STORE_DIR")


def sidecar(path):
    return path + ".refs"


def read_refs(path):
    try:
        with open(sidecar(path), encoding="utf-8") as fh:
            return [ln.strip() for ln in fh if ln.strip()]
    except OSError:
        return []


if args and args[0] == "--add":
    src = args[1]
    base = os.path.basename(src.rstrip("/"))
    dest = os.path.join(store, "00000000000000000000000000000000-" + base)
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest, symlinks=True)
    with open(sidecar(dest), "w", encoding="utf-8") as fh:
        fh.write("")
    print(dest)
    sys.exit(0)

if len(args) >= 2 and args[0] == "--register-validity":
    lines = sys.stdin.read().splitlines()
    if len(lines) < 3:
        sys.exit("stub nix-store: validez inválida")
    path = lines[0].strip()
    # path, deriver (vacío), nº de referencias, referencias...
    count = int(lines[2].strip())
    refs = [ln.strip() for ln in lines[3:3 + count] if ln.strip()]
    if len(refs) != count:
        sys.exit("stub nix-store: faltan referencias en validez")
    with open(sidecar(path), "w", encoding="utf-8") as fh:
        for ref in refs:
            fh.write(ref + "\n")
    sys.exit(0)

if "--query" in args and "--references" in args:
    path = args[-1]
    for ref in read_refs(path):
        print(ref)
    sys.exit(0)

sys.stderr.write("stub nix-store: operación no implementada: " + " ".join(args) + "\n")
sys.exit(2)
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
            "--map", f"{PREFIX}={PREFIX}/nix/store/aaa-bash",
            "--stage-parent", str(self.new_stage_parent("sm")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = Path(proc.stdout.strip())
        first = (out / "bin/bash-tool").read_text().splitlines()[0]
        self.assertEqual(first, f"#!{PREFIX}/nix/store/aaa-bash/bin/bash")
        meta = (out / "nix-support/termux-s2").read_text()
        self.assertIn('"type":"shebang"', meta)

        root2 = self.tmp / "orig2"
        root2.mkdir()
        write_file(root2, "bin/py",
                   "#!/usr/bin/env python3\nprint(1)\n", 0o755)
        proc2 = self.run_adapt(
            "--root", str(root2),
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.new_stage_parent("sm2")))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        out2 = Path(proc2.stdout.strip())
        self.assertEqual(
            (out2 / "bin/py").read_text().splitlines()[0],
            f"#!{PREFIX}/nix/store/bbb-python/bin/python3")

        root3 = self.tmp / "orig3"
        root3.mkdir()
        write_file(root3, "bin/py-s",
                   "#!/usr/bin/env -S python3 -u\nprint(1)\n", 0o755)
        proc3 = self.run_adapt(
            "--root", str(root3),
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.new_stage_parent("sm3")))
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        out3 = Path(proc3.stdout.strip())
        self.assertEqual(
            (out3 / "bin/py-s").read_text().splitlines()[0],
            f"#!{PREFIX}/nix/store/bbb-python/bin/python3 -u")

    def test_dangling_nix_store_rewrites_fail_closed(self):
        # --map/--interpreter/--text-map hacia /nix/store colgante con store
        # configurado en $PREFIX/nix/store: el adaptado sería rebuild-required
        # y el adaptador no debe registrarlo.
        root_a = self.tmp / "dangling-map"
        root_a.mkdir()
        write_file(root_a, "bin/tool",
                   f"#!{PREFIX}/bin/bash\necho hi\n", 0o755)
        before = adapt_mod.tree_manifest(root_a)
        proc = self.run_adapt(
            "--root", str(root_a),
            "--map", f"{PREFIX}=/nix/store/aaa-bash",
            "--stage-parent", str(self.new_stage_parent("dm")))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("rebuild-required", proc.stderr)
        self.assertIn("dangling-store", proc.stderr)
        self.assertEqual(adapt_mod.tree_manifest(root_a), before)

        root_b = self.tmp / "dangling-interp"
        root_b.mkdir()
        write_file(root_b, "bin/py",
                   "#!/usr/bin/env python3\nprint(1)\n", 0o755)
        proc_b = self.run_adapt(
            "--root", str(root_b),
            "--interpreter", "python3=/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.new_stage_parent("di")))
        self.assertNotEqual(proc_b.returncode, 0)
        self.assertIn("dangling-store", proc_b.stderr)

        root_c = self.tmp / "dangling-text"
        root_c.mkdir()
        write_file(root_c, "share/app/data.txt", f"root={PREFIX}/share/app\n")
        proc_c = self.run_adapt(
            "--root", str(root_c),
            "--text-map", f"{PREFIX}=/nix/store/aaa-app",
            "--stage-parent", str(self.new_stage_parent("dt")))
        self.assertNotEqual(proc_c.returncode, 0)
        self.assertIn("dangling-store", proc_c.stderr)

        root_d = self.tmp / "dangling-symlink"
        root_d.mkdir()
        os.symlink("/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-lib/libx.so",
                   root_d / "libx.so")
        proc_d = self.run_adapt(
            "--root", str(root_d),
            "--stage-parent", str(self.new_stage_parent("ds")))
        self.assertNotEqual(proc_d.returncode, 0)
        self.assertIn("rebuild-required", proc_d.stderr)

        root_e = self.tmp / "dangling-reference"
        root_e.mkdir()
        write_file(root_e, "bin/tool", "#!/system/bin/sh\necho ok\n", 0o755)
        proc_e = self.run_adapt(
            "--root", str(root_e),
            "--reference", "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-lib",
            "--stage-parent", str(self.new_stage_parent("dr")))
        self.assertNotEqual(proc_e.returncode, 0)
        self.assertIn("no es un store path configurado", proc_e.stderr)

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
            "--text-map", f"{PREFIX}={PREFIX}/nix/store/aaa-app",
            "--stage-parent", str(self.new_stage_parent("st")),
            check=True)
        out = Path(proc.stdout.strip())
        self.assertEqual(
            (out / "share/app/data.txt").read_text(),
            f"root={PREFIX}/nix/store/aaa-app/share/app\n")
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

        # Modo closure con lib/ real del cierre en el RUNPATH: debe estar
        # bajo una raíz de store configurada y registrarse la referencia.
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        lib_pkg = fake_store / ("a" * 32 + "-libfoo-1.0")
        libdir = lib_pkg / "lib"
        libdir.mkdir(parents=True)
        nix_stub = self.tmp / "nix-store"
        nix_stub.write_text(STUB_NIX_STORE, encoding="utf-8")
        os.chmod(nix_stub, 0o755)
        proc2 = self.run_adapt(
            "--root", str(self.root), "--patchelf", str(stub),
            "--closure-lib", str(libdir), "--rpath-mode", "closure",
            "--store-dir", str(fake_store), "--nix-store", str(nix_stub),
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
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--closure-lib", str(libdir),
            "--stage-parent", str(self.new_stage_parent("w1")),
            check=True)
        p2 = self.run_adapt(
            "--root", str(self.root), "--wrap", "bin/tool",
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--closure-lib", str(libdir),
            "--stage-parent", str(self.new_stage_parent("w2")),
            check=True)
        out1, out2 = Path(p1.stdout.strip()), Path(p2.stdout.strip())
        wrapper = (out1 / "bin/tool").read_text()
        self.assertTrue(wrapper.startswith("#!/system/bin/sh\n"))
        self.assertNotIn("date", wrapper)
        self.assertIn(f"LD_LIBRARY_PATH='{libdir}'", wrapper)
        self.assertIn(
            f"exec {PREFIX}/nix/store/bbb-python/bin/python3", wrapper)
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
        # al store (permitida), no una fuga del prefijo mutable. /nix/store
        # solo es válido si el store configurado es realmente /nix/store.
        pfx = "/data/data/com.termux/files/usr"
        store_lib = f"{pfx}/nix/store/a9lndig88kv7nlrf9rihwbpg3kshjs6b-termux-pcre2-10.50-x86_64/lib"
        self.assertTrue(adapt_mod.is_store_path(store_lib, pfx))
        self.assertFalse(adapt_mod.is_store_path("/nix/store/abc-foo/lib", pfx))
        self.assertTrue(adapt_mod.is_store_path(
            "/nix/store/abc-foo/lib", pfx, store_dir="/nix/store"))
        self.assertTrue(adapt_mod.is_dangling_store_path(
            "/nix/store/abc-foo/lib", pfx))
        self.assertFalse(adapt_mod.is_dangling_store_path(
            "/nix/store/abc-foo/lib", pfx, store_dir="/nix/store"))
        self.assertFalse(adapt_mod.is_prefix_path(store_lib, pfx))
        self.assertFalse(adapt_mod.is_prefix_path(
            "/nix/store/abc-foo/lib", pfx, store_dir="/nix/store"))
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

    def test_explicit_reference_registered_in_graph(self):
        write_file(self.root, "bin/tool", "#!/system/bin/sh\necho ok\n", 0o755)
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        ref_pkg = fake_store / ("b" * 32 + "-libdep-1.0")
        ref_pkg.mkdir()
        stub = self.tmp / "nix-store"
        stub.write_text(STUB_NIX_STORE, encoding="utf-8")
        os.chmod(stub, 0o755)
        out_json = self.tmp / "ref.json"
        proc = self.run_adapt(
            "--root", str(self.root),
            "--store-dir", str(fake_store), "--nix-store", str(stub),
            "--reference", str(ref_pkg), "--out", str(out_json), "--json",
            "--stage-parent", str(self.new_stage_parent("xref")),
            check=True)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["references"], [str(ref_pkg)])
        self.assertTrue(doc["referencesRegistered"])
        sidecar = Path(str(doc["newPath"]) + ".refs")
        self.assertEqual(sidecar.read_text(encoding="utf-8").splitlines(),
                         [str(ref_pkg)])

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

    def test_references_registered_in_store_graph(self):
        elf = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", elf, 0o755)
        stub_patchelf = self.tmp / "patchelf"
        stub_patchelf.write_text(STUB_PATCHELF, encoding="utf-8")
        os.chmod(stub_patchelf, 0o755)
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        lib_pkg = fake_store / ("a" * 32 + "-libfoo-1.0")
        libdir = lib_pkg / "lib"
        libdir.mkdir(parents=True)
        nix_stub = self.tmp / "nix-store"
        nix_stub.write_text(STUB_NIX_STORE, encoding="utf-8")
        os.chmod(nix_stub, 0o755)
        out_json = self.tmp / "refs.json"
        proc = self.run_adapt(
            "--root", str(self.root), "--patchelf", str(stub_patchelf),
            "--closure-lib", str(libdir), "--rpath-mode", "closure",
            "--store-dir", str(fake_store), "--nix-store", str(nix_stub),
            "--out", str(out_json), "--json",
            "--stage-parent", str(self.new_stage_parent("refs")),
            check=True)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["references"], [str(lib_pkg)])
        self.assertTrue(doc["referencesRegistered"])
        new_path = Path(doc["newPath"])
        sidecar = Path(str(new_path) + ".refs")
        self.assertTrue(sidecar.is_file())
        self.assertEqual(sidecar.read_text(encoding="utf-8").splitlines(),
                         [str(lib_pkg)])
        meta = (new_path / "nix-support/termux-s2").read_text(encoding="utf-8")
        self.assertIn(f"reference={lib_pkg}\n", meta)

    def test_missing_references_fail_closed(self):
        elf = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", elf, 0o755)
        stub_patchelf = self.tmp / "patchelf"
        stub_patchelf.write_text(STUB_PATCHELF, encoding="utf-8")
        os.chmod(stub_patchelf, 0o755)
        fake_store = self.tmp / "store"
        fake_store.mkdir()
        lib_pkg = fake_store / ("a" * 32 + "-libfoo-1.0")
        libdir = lib_pkg / "lib"
        libdir.mkdir(parents=True)
        # Stub que registra vacío y no devuelve referencias en la consulta.
        bad_stub_text = STUB_NIX_STORE.replace(
            "    for ref in read_refs(path):\n        print(ref)",
            "    pass")
        self.assertNotEqual(bad_stub_text, STUB_NIX_STORE)
        nix_stub = self.tmp / "nix-store-bad"
        nix_stub.write_text(bad_stub_text, encoding="utf-8")
        os.chmod(nix_stub, 0o755)
        proc = self.run_adapt(
            "--root", str(self.root), "--patchelf", str(stub_patchelf),
            "--closure-lib", str(libdir), "--rpath-mode", "closure",
            "--store-dir", str(fake_store), "--nix-store", str(nix_stub),
            "--stage-parent", str(self.new_stage_parent("refs-bad")))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("referencias no registradas", proc.stderr)


if __name__ == "__main__":
    unittest.main()
