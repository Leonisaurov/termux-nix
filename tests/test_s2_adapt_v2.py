#!/usr/bin/env python3
"""Qualificación privada del adaptador S2 versión 2 (candidato).

Cubre AND-003..AND-008 contra fixtures ELF/árboles deterministas y bindings
candidatos privados. El adaptador público ``s2-adapt.py`` (v1) y su SHA-256 en
los bindings publicados no se modifican.
"""
import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_V1 = ROOT / "scripts" / "s2-adapt.py"
SCRIPT_V2 = ROOT / "scripts" / "s2-adapt-v2.py"
CLASSIFIER = ROOT / "scripts" / "classify-autonomy.py"
FIXTURE = ROOT / "tests" / "fixtures" / "s2-adapter-v2-candidate-bindings.json"
PREFIX = "/data/data/com.termux/files/usr"
PUBLIC_ADAPTER_SHA = "c3345721066700c2d8ebe4a6341d84f724d37ba059961188ef040fd06758be57"

sys.path.insert(0, str(ROOT))
from tests.test_s2_adapt import build_elf, write_file  # noqa: E402


def load_module():
    spec = importlib.util.spec_from_file_location("s2_adapt_v2", SCRIPT_V2)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


adapt_mod = load_module()

spec_cls = importlib.util.spec_from_file_location("classify_autonomy", CLASSIFIER)
cls_mod = importlib.util.module_from_spec(spec_cls)
spec_cls.loader.exec_module(cls_mod)


STUB_PATCHELF_V2 = r'''#!/usr/bin/env python3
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
convert_rpath = os.environ.get("S2_TEST_KEEP_RPATH") != "1"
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
# Buscar DT_STRTAB/DT_STRSZ y la cadena antigua con prefijo.
e_phoff = struct.unpack_from("<Q", raw, 32)[0]
e_phentsize = struct.unpack_from("<H", raw, 54)[0]
e_phnum = struct.unpack_from("<H", raw, 56)[0]
dyn_off = dyn_sz = dynstr_off = None
for n in range(e_phnum):
    off = e_phoff + n * e_phentsize
    p_type = struct.unpack_from("<I", raw, off)[0]
    if p_type == 2:  # PT_DYNAMIC
        dyn_off = struct.unpack_from("<Q", raw, off + 8)[0]
        dyn_sz = struct.unpack_from("<Q", raw, off + 32)[0]
if dyn_off is None:
    sys.exit(3)
for pos in range(dyn_off, dyn_off + dyn_sz, 16):
    tag, val = struct.unpack_from("<QQ", raw, pos)
    if tag == 0:
        break
    if tag == 5:  # DT_STRTAB (vaddr == offset en fixture)
        dynstr_off = val
if dynstr_off is None:
    sys.exit(3)
old = b"/data/data/com.termux/files/usr/lib"
idx = raw.find(old + b"\x00", dynstr_off)
if idx < 0:
    sys.exit(4)
enc = new.encode() + b"\x00"
old_len = len(old) + 1
if len(enc) > old_len:
    sys.exit(5)
raw[idx:idx + old_len] = enc + b"\x00" * (old_len - len(enc))
# Cambiar DT_RPATH (15) a DT_RUNPATH (29) salvo S2_TEST_KEEP_RPATH=1.
if convert_rpath:
    for pos in range(dyn_off, dyn_off + dyn_sz, 16):
        tag, val = struct.unpack_from("<QQ", raw, pos)
        if tag == 0:
            break
        if tag == 15:  # DT_RPATH
            struct.pack_into("<QQ", raw, pos, 29, val)
open(path, "wb").write(raw)
sys.exit(0)
'''


class S2AdaptV2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "orig"
        self.root.mkdir()
        self.stage_parent = self.tmp / "stages"
        self.stage_parent.mkdir()

    def run_v2(self, *args, env_extra=None, check=False):
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmp)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_V2), "--root", str(self.root), *args],
            capture_output=True, text=True, env=env)
        if check and proc.returncode != 0:
            self.fail(f"s2-adapt-v2 falló rc={proc.returncode}: {proc.stderr}")
        return proc

    def patchelf_stub(self, name="patchelf"):
        stub = self.tmp / name
        stub.write_text(STUB_PATCHELF_V2, encoding="utf-8")
        os.chmod(stub, 0o755)
        return stub

    # AND-003 -----------------------------------------------------------
    def test_and003_rpath_converted_to_runpath_and_validated(self):
        elf = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            rpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", elf, 0o755)
        stub = self.patchelf_stub()
        log = self.tmp / "patchelf.log"
        proc = self.run_v2(
            "--patchelf", str(stub), "--rpath-mode", "origin",
            "--stage-parent", str(self.stage_parent),
            env_extra={"S2_TEST_PATCHELF_LOG": str(log)}, check=True)
        out = Path(proc.stdout.strip())
        info = cls_mod.parse_elf((out / "bin/tool").read_bytes())
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["rpath"], [])
        self.assertEqual(info["runpath"], ["$ORIGIN/../lib"])
        logged = log.read_text(encoding="utf-8")
        self.assertIn("--set-rpath", logged)
        self.assertNotIn("--force-rpath", logged)
        meta = (out / "nix-support/termux-s2").read_text(encoding="utf-8")
        self.assertIn('"tag":"RUNPATH"', meta)
        self.assertIn('"convertedFrom":"RPATH"', meta)
        self.assertIn("adapter_version=2", meta)

    def test_and003_rejects_patchelf_leaving_legacy_rpath(self):
        elf = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so",),
            rpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", elf, 0o755)
        stub = self.patchelf_stub()
        proc = self.run_v2(
            "--patchelf", str(stub), "--rpath-mode", "origin",
            "--stage-parent", str(self.stage_parent),
            env_extra={"S2_TEST_KEEP_RPATH": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("DT_RPATH persiste", proc.stderr)

    # AND-004 -----------------------------------------------------------
    def test_and004_preserves_valid_system_interpreter_on_wrap(self):
        write_file(self.root, "bin/tool", "#!/system/bin/sh\necho hi\n", 0o755)
        libdir = self.tmp / "dep" / "lib"
        libdir.mkdir(parents=True)
        proc = self.run_v2(
            "--wrap", "bin/tool", "--closure-lib", str(libdir),
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        wrapper = (out / "bin/tool").read_text(encoding="utf-8")
        real = (out / "bin/tool.s2-real").read_text(encoding="utf-8")
        self.assertIn('exec /system/bin/sh "$d/tool.s2-real" "$@"', wrapper)
        self.assertTrue(real.startswith("#!/system/bin/sh\n"))
        self.assertNotIn("neutralizado", real)
        meta = (out / "nix-support/termux-s2").read_text(encoding="utf-8")
        self.assertNotIn("wrapper-shebang-neutralized", meta)

    def test_and004_preserves_valid_store_interpreter_on_wrap(self):
        interp = f"{PREFIX}/nix/store/" + "a" * 32 + "-bash/bin/bash"
        write_file(self.root, "bin/tool", f"#!{interp}\necho hi\n", 0o755)
        proc = self.run_v2(
            "--wrap", "bin/tool",
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        wrapper = (out / "bin/tool").read_text(encoding="utf-8")
        real = (out / "bin/tool.s2-real").read_text(encoding="utf-8")
        self.assertIn(f'exec {interp} "$d/tool.s2-real" "$@"', wrapper)
        self.assertTrue(real.startswith(f"#!{interp}\n"))
        self.assertNotIn("neutralizado", real)

    # AND-005 -----------------------------------------------------------
    def test_and005_preserves_raw_optional_shebang_argument(self):
        write_file(
            self.root, "bin/bash-tool",
            f"#!{PREFIX}/bin/bash -e   -x\necho hi\n", 0o755)
        proc = self.run_v2(
            "--map", f"{PREFIX}={PREFIX}/nix/store/aaa-bash",
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        first = (out / "bin/bash-tool").read_text().splitlines()[0]
        self.assertEqual(
            first, f"#!{PREFIX}/nix/store/aaa-bash/bin/bash -e   -x")

    def test_and005_env_s_kept_separately_and_simple_env_mapped(self):
        write_file(
            self.root, "bin/py",
            "#!/usr/bin/env -S python3 -u -B\nprint(1)\n", 0o755)
        write_file(
            self.root, "bin/py-simple",
            "#!/usr/bin/env python3\nprint(2)\n", 0o755)
        proc = self.run_v2(
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        first = (out / "bin/py").read_text().splitlines()[0]
        self.assertEqual(
            first,
            "#!/system/bin/env -S "
            f"{PREFIX}/nix/store/bbb-python/bin/python3 -u -B")
        simple = (out / "bin/py-simple").read_text().splitlines()[0]
        self.assertEqual(
            simple, f"#!{PREFIX}/nix/store/bbb-python/bin/python3")

    def test_and005_env_s_wrapper_preserves_separate_arguments(self):
        write_file(
            self.root, "bin/py",
            "#!/usr/bin/env -S python3 -u -B\nprint(1)\n", 0o755)
        proc = self.run_v2(
            "--wrap", "bin/py",
            "--interpreter",
            f"python3={PREFIX}/nix/store/bbb-python/bin/python3",
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        wrapper = (out / "bin/py").read_text(encoding="utf-8")
        self.assertIn(
            "exec " + f"{PREFIX}/nix/store/bbb-python/bin/python3"
            + ' -u -B "$d/py.s2-real" "$@"', wrapper)
        real = (out / "bin/py.s2-real").read_text(encoding="utf-8")
        self.assertNotIn("env -S", real)

    # AND-006 / AND-007 -------------------------------------------------
    def test_and006_and007_symlink_chain_and_isolated_ld_library_path(self):
        prefix = self.tmp / "prefix"
        store_interp = (prefix / "nix" / "store" / ("a" * 32 + "-bash")
                        / "bin" / "bash")
        store_interp.parent.mkdir(parents=True)
        store_interp.write_text("#!/bin/sh\nexec /bin/sh \"$@\"\n",
                                encoding="utf-8")
        os.chmod(store_interp, 0o755)
        write_file(
            self.root, "bin/tool",
            f"#!{store_interp}\n"
            "printf 'LD_LIBRARY_PATH=%s\\n' \"$LD_LIBRARY_PATH\"\n"
            "printf 'LD_PRELOAD=%s\\n' \"${LD_PRELOAD:-unset}\"\n", 0o755)
        libdir = self.tmp / "dep" / "lib"
        libdir.mkdir(parents=True)
        proc = self.run_v2(
            "--prefix", str(prefix),
            "--wrap", "bin/tool", "--closure-lib", str(libdir),
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        wrapper_path = out / "bin" / "tool"
        wrapper = wrapper_path.read_text(encoding="utf-8")
        self.assertIn("while [ -L \"$self\" ]", wrapper)
        self.assertIn("unset LD_LIBRARY_PATH LD_PRELOAD", wrapper)
        self.assertIn(f"LD_LIBRARY_PATH='{libdir}'", wrapper)
        self.assertNotIn("${LD_LIBRARY_PATH", wrapper)
        self.assertNotIn("LD_PRELOAD=", wrapper)
        # Ejecución real en host: wrapper con /bin/sh y cadena de symlinks.
        host_wrapper = wrapper_path.read_text(encoding="utf-8").replace(
            "#!/system/bin/sh\n", "#!/bin/sh\n", 1)
        wrapper_path.write_text(host_wrapper, encoding="utf-8")
        os.chmod(wrapper_path, 0o755)
        profile = self.tmp / "profile" / "bin"
        profile.mkdir(parents=True)
        os.symlink(wrapper_path, profile / "tool")
        nested = self.tmp / "nested"
        nested.mkdir()
        os.symlink(profile / "tool", nested / "tool-link")
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = "/inherited/evil"
        env["LD_PRELOAD"] = "/inherited/evil.so"
        run = subprocess.run(
            [str(nested / "tool-link")],
            capture_output=True, text=True, env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(f"LD_LIBRARY_PATH={libdir}\n", run.stdout)
        self.assertNotIn("/inherited/evil", run.stdout)
        self.assertIn("LD_PRELOAD=unset\n", run.stdout)

    # AND-008 -----------------------------------------------------------
    def test_and008_per_object_directory_origin_runpath(self):
        elf_bin = build_elf(
            interp="/system/bin/linker64", needed=("libc.so",),
            runpath=f"{PREFIX}/lib")
        elf_plugin = build_elf(
            interp="/system/bin/linker64", needed=("libc.so",),
            runpath=f"{PREFIX}/lib")
        elf_root = build_elf(
            interp="/system/bin/linker64", needed=("libc.so",),
            runpath=f"{PREFIX}/lib")
        write_file(self.root, "bin/tool", elf_bin, 0o755)
        write_file(self.root, "lib/foo/plugin.so", elf_plugin, 0o644)
        write_file(self.root, "libx.so", elf_root, 0o644)
        stub = self.patchelf_stub()
        proc = self.run_v2(
            "--patchelf", str(stub), "--rpath-mode", "origin",
            "--stage-parent", str(self.stage_parent), check=True)
        out = Path(proc.stdout.strip())
        got_bin = cls_mod.parse_elf((out / "bin/tool").read_bytes())
        got_plugin = cls_mod.parse_elf(
            (out / "lib/foo/plugin.so").read_bytes())
        got_root = cls_mod.parse_elf((out / "libx.so").read_bytes())
        self.assertEqual(got_bin["runpath"], ["$ORIGIN/../lib"])
        self.assertEqual(got_plugin["runpath"], ["$ORIGIN/../../lib"])
        self.assertEqual(got_root["runpath"], ["$ORIGIN/lib"])

    # S2 binding compatibility -----------------------------------------
    def test_public_v1_adapter_hash_and_candidate_bindings(self):
        public_sha = hashlib.sha256(SCRIPT_V1.read_bytes()).hexdigest()
        self.assertEqual(public_sha, PUBLIC_ADAPTER_SHA)
        public_doc = json.loads(
            (ROOT / "s2" / "packages.json").read_text(encoding="utf-8"))
        for pkg in public_doc.get("packages", {}).values():
            for binding in (pkg.get("bindings") or {}).values():
                self.assertEqual(
                    (binding.get("scripts") or {}).get("s2-adapt.py"),
                    PUBLIC_ADAPTER_SHA)
                self.assertNotIn("s2-adapt-v2.py", binding.get("scripts") or {})
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(fixture["adapterVersion"], 2)
        self.assertEqual(fixture["adapterScript"], "scripts/s2-adapt-v2.py")
        self.assertEqual(fixture["publicAdapterV1Sha256"], PUBLIC_ADAPTER_SHA)
        self.assertFalse(fixture["publicBindingsModified"])
        actual_v2 = hashlib.sha256(SCRIPT_V2.read_bytes()).hexdigest()
        self.assertEqual(fixture["candidateAdapterSha256"], actual_v2)
        self.assertIn("Workstream F", fixture["promotionRequirement"])
        # Los bindings candidatos privados referencian v2 y no sustituyen v1.
        for arch, entry in fixture["candidateBindings"].items():
            self.assertEqual(entry["adapterVersion"], 2)
            self.assertEqual(
                entry["scripts"]["s2-adapt.py"], actual_v2)
            self.assertNotEqual(
                entry["scripts"]["s2-adapt.py"], PUBLIC_ADAPTER_SHA)
            self.assertIn(arch, ("aarch64", "x86_64"))


if __name__ == "__main__":
    unittest.main()
