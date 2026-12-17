#!/usr/bin/env python3
"""Tests del clasificador estático de autonomía S2.

Construye ELF64/ELF32 sintéticos (little/big endian) y fixtures de texto en
tempdir; no compila ni ejecuta binarios del payload.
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
SCRIPT = ROOT / "scripts" / "classify-autonomy.py"
PREFIX = "/data/data/com.termux/files/usr"

spec = importlib.util.spec_from_file_location("classify_autonomy", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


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
    truncate=None,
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
        entries.append((mod.DT_NEEDED, add_str(name)))
    if soname is not None:
        entries.append((mod.DT_SONAME, add_str(soname)))
    if rpath is not None:
        entries.append((mod.DT_RPATH, add_str(rpath)))
    if runpath is not None:
        entries.append((mod.DT_RUNPATH, add_str(runpath)))
    if not static:
        entries.append((mod.DT_STRTAB, dynstr_off))
        entries.append((mod.DT_STRSZ, len(dynstr)))
        entries.append((mod.DT_NULL, 0))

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
            fmt + "IIQQQQQQ", mod.PT_LOAD, 5, 0, 0, 0, total, total, 0x1000,
        ))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", mod.PT_INTERP, 4, interp_off, interp_off,
                interp_off, len(interp_bytes), len(interp_bytes), 1,
            ))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", mod.PT_DYNAMIC, 6, dynamic_off, dynamic_off,
                dynamic_off, dynamic_size, dynamic_size, 8,
            ))
    else:
        phdrs.extend(struct.pack(
            fmt + "IIIIIIII", mod.PT_LOAD, 0, 0, 0, total, total, 5, 0x1000,
        ))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", mod.PT_INTERP, interp_off, interp_off,
                interp_off, len(interp_bytes), len(interp_bytes), 4, 1,
            ))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", mod.PT_DYNAMIC, dynamic_off, dynamic_off,
                dynamic_off, dynamic_size, dynamic_size, 6, 8,
            ))

    if bits == 64:
        header = struct.pack(
            fmt + "HHIQQQIHHHHHH",
            e_type, machine, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0,
        )
    else:
        header = struct.pack(
            fmt + "HHIIIIIHHHHHH",
            e_type, machine, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0,
        )

    data = (ident + bytes(header) + bytes(phdrs) + interp_bytes
            + bytes(dynstr) + bytes(dynamic) + tail)
    assert len(data) == total, (len(data), total)
    if truncate is not None:
        data = data[:truncate]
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


class ElfParserTests(unittest.TestCase):
    def test_elf64_little_dynamic_pie(self):
        data = build_elf(
            bits=64, endian="little", e_type=mod.ET_DYN, machine=183,
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
            soname="libbar.so",
            rpath=None,
        )
        info = mod.parse_elf(data)
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["bits"], 64)
        self.assertEqual(info["endian"], "little")
        self.assertEqual(info["machine_name"], "aarch64")
        self.assertEqual(info["kind"], "pie")
        self.assertTrue(info["has_dynamic"])
        self.assertEqual(info["interp"], "/system/bin/linker64")
        self.assertEqual(info["needed"], ["libc.so", "libfoo.so.1"])
        self.assertEqual(info["runpath"], [f"{PREFIX}/lib"])
        self.assertEqual(info["soname"], "libbar.so")

    def test_elf32_big_endian_exec(self):
        data = build_elf(
            bits=32, endian="big", e_type=mod.ET_EXEC, machine=40,
            interp="/system/bin/linker",
            needed=("libc.so",),
            rpath="/opt/lib",
        )
        info = mod.parse_elf(data)
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["bits"], 32)
        self.assertEqual(info["endian"], "big")
        self.assertEqual(info["machine_name"], "arm")
        self.assertEqual(info["kind"], "exec")
        self.assertEqual(info["rpath"], ["/opt/lib"])
        self.assertEqual(info["needed"], ["libc.so"])

    def test_elf64_static_no_dynamic(self):
        data = build_elf(
            bits=64, e_type=mod.ET_EXEC, machine=62,
            static=True, extra_strings=("hola",),
        )
        info = mod.parse_elf(data)
        self.assertTrue(info["ok"], info)
        self.assertFalse(info["has_dynamic"])
        self.assertIsNone(info["interp"])
        self.assertIsNone(info["soname"])

    def test_truncated_and_bad_elf_do_not_crash(self):
        data = build_elf(
            bits=64, interp="/system/bin/linker64",
            needed=("libc.so",), runpath=f"{PREFIX}/lib",
        )
        for cut in (0, 3, 16, 30, 63, 64, 80, len(data) - 5):
            info = mod.parse_elf(data[:cut])
            self.assertFalse(info["ok"], f"cut={cut}")
            self.assertIn("error", info)
        info = mod.parse_elf(b"not an elf at all")
        self.assertFalse(info["ok"])
        self.assertIn("magic", info["error"])
        info = mod.parse_elf(b"\x7fELF" + b"\x00" * 20)
        self.assertFalse(info["ok"])
        self.assertFalse(mod.parse_elf(b"")["ok"])

    def test_bad_class_or_endian(self):
        data = bytearray(build_elf(static=True))
        data[4] = 9
        self.assertFalse(mod.parse_elf(bytes(data))["ok"])
        data = bytearray(build_elf(static=True))
        data[5] = 9
        self.assertFalse(mod.parse_elf(bytes(data))["ok"])


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "root"
        self.root.mkdir()

    def classify(self, prefix=PREFIX, pname=None, store_dir=None):
        return mod.classify_root(
            self.root, prefix=prefix, pname=pname, store_dir=store_dir)

    def types(self, result):
        return {f["type"] for f in result["findings"]}

    def test_empty_root_is_autonomous(self):
        res = self.classify()
        self.assertEqual(res["class"], "autonomous")
        self.assertEqual(res["findings"], [])
        self.assertEqual(len(res["reasons"]), 1)

    def test_static_elf_autonomous(self):
        write_file(self.root, "bin/tool", build_elf(
            e_type=mod.ET_EXEC, static=True, machine=62,
        ))
        res = self.classify()
        self.assertEqual(res["class"], "autonomous")
        self.assertIn("elf-static", self.types(res))
        self.assertEqual(res["architectures"], ["x86_64"])

    def test_dynamic_bionic_only_autonomous(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libm.so", "libdl.so"),
        ))
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertIn("elf-dynamic-bionic", self.types(res))

    def test_origin_relative_autonomous(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libfoo.so.1",),
            runpath="$ORIGIN/../lib",
        ))
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertIn("elf-origin-relative", self.types(res))

    def test_system_script_autonomous(self):
        write_file(self.root, "bin/hello", "#!/system/bin/sh\necho hola\n")
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertIn("shebang-system", self.types(res))

    def test_path_adaptable_runpath_prefix(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
        ))
        res = self.classify()
        self.assertEqual(res["class"], "path-adaptable", res["reasons"])
        self.assertIn("elf-runpath-prefix", self.types(res))

    def test_path_adaptable_shebang_and_text(self):
        write_file(self.root, "bin/tool", f"#!{PREFIX}/bin/bash\necho ok\n")
        res = self.classify()
        self.assertEqual(res["class"], "path-adaptable", res["reasons"])
        self.assertIn("shebang-prefix", self.types(res))

        root2 = self.tmp / "root2"
        root2.mkdir()
        write_file(root2, "share/app/data.txt", f"root={PREFIX}/share/app\n")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "path-adaptable", res2["reasons"])
        self.assertIn("text-prefix", self.types(res2))

    def test_symlink_absolute_to_prefix_is_path_adaptable(self):
        (self.root / "lib").mkdir()
        os.symlink(f"{PREFIX}/lib/libfoo.so", self.root / "lib/libfoo.so")
        res = self.classify()
        self.assertEqual(res["class"], "path-adaptable", res["reasons"])
        self.assertIn("symlink-prefix", self.types(res))

    def test_symlink_absolute_to_store_and_system_autonomous(self):
        # Symlink a store existente (bajo el prefijo indicado) es autónomo.
        pfx = self.tmp / "prefix-store"
        target = pfx / "nix/store/abc-foo/lib/libfoo.so"
        target.parent.mkdir(parents=True)
        target.write_text("lib", encoding="utf-8")
        (self.root / "lib").mkdir()
        os.symlink(str(target), self.root / "lib/libfoo.so")
        res = mod.classify_root(self.root, prefix=str(pfx))
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertIn("symlink-store", self.types(res))

        root2 = self.tmp / "root-syslink"
        root2.mkdir()
        os.symlink("/system/bin/sh", root2 / "sh")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "autonomous", res2["reasons"])
        self.assertIn("symlink-system", self.types(res2))

    def test_symlink_absolute_store_dangling_is_rebuild_required(self):
        # /nix/store/foo colgante no puede ser autonomous (fail-closed): en
        # Termux el store lógico es $PREFIX/nix/store y el symlink está roto.
        (self.root / "lib").mkdir()
        os.symlink("/nix/store/abcdefghijklmnopqrstuvwxyz012345-foo/lib/libfoo.so",
                   self.root / "lib/libfoo.so")
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("symlink-dangling", self.types(res))
        # También un symlink al store del prefijo cuyo destino no existe.
        root2 = self.tmp / "root-dangling-prefix"
        root2.mkdir()
        os.symlink(f"{PREFIX}/nix/store/abc-missing/lib/libx.so",
                   root2 / "libx.so")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "rebuild-required", res2["reasons"])
        self.assertIn("symlink-dangling", self.types(res2))

    def test_dangling_nix_store_runpath_shebang_text_elf(self):
        # /nix/store no es el store lógico de Termux: fail-closed en todas
        # las rutas salvo configuración explícita --store-dir /nix/store.
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath="/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-libfoo/lib",
        ))
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-runpath-dangling-store", self.types(res))
        # Con el store configurado realmente en /nix/store sí es autónomo.
        res_ok = self.classify(store_dir="/nix/store")
        self.assertEqual(res_ok["class"], "autonomous", res_ok["reasons"])
        self.assertNotIn("elf-runpath-dangling-store", self.types(res_ok))

        root2 = self.tmp / "dangling-shebang"
        root2.mkdir()
        write_file(root2, "bin/tool",
                   "#!/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-bash/bin/bash\necho x\n")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "rebuild-required", res2["reasons"])
        self.assertIn("shebang-dangling-store", self.types(res2))
        res2_ok = mod.classify_root(root2, store_dir="/nix/store")
        self.assertEqual(res2_ok["class"], "autonomous", res2_ok["reasons"])

        root3 = self.tmp / "dangling-text"
        root3.mkdir()
        write_file(root3, "share/app/config.txt",
                   "lib=/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-lib/lib\n")
        res3 = mod.classify_root(root3)
        self.assertEqual(res3["class"], "rebuild-required", res3["reasons"])
        self.assertIn("text-dangling-store", self.types(res3))
        res3_ok = mod.classify_root(root3, store_dir="/nix/store")
        self.assertEqual(res3_ok["class"], "autonomous", res3_ok["reasons"])

        root4 = self.tmp / "dangling-elf-embedded"
        root4.mkdir()
        write_file(root4, "bin/tool", build_elf(
            e_type=mod.ET_EXEC, static=True,
            extra_strings=("/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-lib/lib",),
        ))
        res4 = mod.classify_root(root4)
        self.assertEqual(res4["class"], "rebuild-required", res4["reasons"])
        self.assertIn("elf-dangling-store", self.types(res4))
        res4_ok = mod.classify_root(root4, store_dir="/nix/store")
        self.assertEqual(res4_ok["class"], "autonomous", res4_ok["reasons"])

        root5 = self.tmp / "dangling-interp"
        root5.mkdir()
        write_file(root5, "bin/tool", build_elf(
            interp="/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-glibc/lib/ld-linux.so",
            needed=("libc.so",),
        ))
        res5 = mod.classify_root(root5)
        self.assertEqual(res5["class"], "rebuild-required", res5["reasons"])
        self.assertIn("elf-interp-dangling-store", self.types(res5))
        res5_ok = mod.classify_root(root5, store_dir="/nix/store")
        self.assertEqual(res5_ok["class"], "autonomous", res5_ok["reasons"])

    def test_store_path_helpers_parity(self):
        self.assertTrue(mod.is_store_path(f"{PREFIX}/nix/store/abc-x/lib"))
        self.assertFalse(mod.is_store_path("/nix/store/abc-x/lib"))
        self.assertTrue(mod.is_store_path("/nix/store/abc-x/lib",
                                          store_dir="/nix/store"))
        self.assertTrue(mod.is_dangling_store_path("/nix/store/abc-x/lib"))
        self.assertFalse(mod.is_dangling_store_path(
            "/nix/store/abc-x/lib", store_dir="/nix/store"))
        self.assertFalse(mod.is_dangling_store_path(f"{PREFIX}/nix/store/x"))
        self.assertTrue(mod.is_prefix_path(f"{PREFIX}/lib"))
        self.assertFalse(mod.is_prefix_path(f"{PREFIX}/nix/store/x"))
        # Un store alternativo configurado explícitamente es válido.
        custom = self.tmp / "alt-store"
        target = custom / ("a" * 32 + "-foo/lib/libfoo.so")
        target.parent.mkdir(parents=True)
        target.write_text("x", encoding="utf-8")
        root = self.tmp / "root-alt-store"
        root.mkdir()
        os.symlink(str(target), root / "libfoo.so")
        self.assertTrue(mod.is_store_path(str(target), store_dir=str(custom)))
        res = mod.classify_root(root, store_dir=str(custom))
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertIn("symlink-store", self.types(res))

    def test_symlink_absolute_external_is_rebuild_required(self):
        (self.root / "lib").mkdir()
        os.symlink("/usr/lib/libfoo.so", self.root / "lib/libfoo.so")
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("symlink-external", self.types(res))

    def test_symlink_relative_internal_benign(self):
        write_file(self.root, "lib/libfoo.so.1", b"fake", 0o644)
        (self.root / "bin").mkdir()
        os.symlink("../lib/libfoo.so.1", self.root / "bin/tool")
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertNotIn("symlink-dangling", self.types(res))

    def test_symlink_relative_escape_is_rebuild_required(self):
        (self.root / "bin").mkdir()
        os.symlink("../../../usr/lib/libfoo.so", self.root / "bin/tool")
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("symlink-escapes-root", self.types(res))

    def test_symlink_dangling_is_rebuild_required(self):
        (self.root / "bin").mkdir()
        os.symlink("../lib/missing.so", self.root / "bin/tool")
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("symlink-dangling", self.types(res))

    def test_symlink_cycle_is_rebuild_required(self):
        (self.root / "loop").mkdir()
        os.symlink("b", self.root / "loop/a")
        os.symlink("a", self.root / "loop/b")
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("symlink-cycle", self.types(res))

    def test_wrapper_shebang_env(self):
        write_file(self.root, "bin/tool", "#!/usr/bin/env python3\nprint(1)\n")
        res = self.classify()
        self.assertEqual(res["class"], "wrapper", res["reasons"])
        self.assertIn("shebang-env", self.types(res))

    def test_wrapper_script_env_prefix(self):
        write_file(
            self.root, "bin/tool",
            "#!/system/bin/sh\nexport LD_LIBRARY_PATH=" + PREFIX + "/lib\n",
        )
        res = self.classify()
        self.assertEqual(res["class"], "wrapper", res["reasons"])
        self.assertIn("script-env-prefix", self.types(res))

    def test_wrapper_config_etc_prefix(self):
        write_file(self.root, "etc/myapp.conf", f"plugin = {PREFIX}/lib/plugin.so\n")
        res = self.classify()
        self.assertEqual(res["class"], "wrapper", res["reasons"])
        self.assertIn("config-prefix", self.types(res))

    def test_rebuild_missing_runpath(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
        ))
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-missing-runpath", self.types(res))

    def test_rebuild_external_runpath(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath="/home/builder/lib",
        ))
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-runpath-external", self.types(res))

    def test_rebuild_embedded_prefix_in_static_elf(self):
        write_file(self.root, "bin/tool", build_elf(
            e_type=mod.ET_EXEC, static=True,
            extra_strings=(f"{PREFIX}/etc/tool.conf",),
        ))
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-embedded-prefix", self.types(res))

    def test_rebuild_embedded_prefix_beats_runpath(self):
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
            extra_strings=(f"{PREFIX}/libexec/tool",),
        ))
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-runpath-prefix", self.types(res))
        self.assertIn("elf-embedded-prefix", self.types(res))

    def test_truncated_elf_is_rebuild_required(self):
        data = build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so",), runpath=f"{PREFIX}/lib",
        )
        write_file(self.root, "bin/tool", data[:70])
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("elf-truncated", self.types(res))

    def test_binary_non_elf_prefix_is_rebuild_required(self):
        payload = b"\x00\x01\x02" + f"{PREFIX}/lib/x".encode() + b"\x00"
        write_file(self.root, "share/blob.bin", payload)
        res = self.classify()
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])
        self.assertIn("binary-prefix", self.types(res))

    def test_special_setuid_and_daemon(self):
        write_file(self.root, "bin/suid", b"#!/system/bin/sh\n", mode=0o4755)
        res = self.classify()
        self.assertEqual(res["class"], "special", res["reasons"])
        self.assertIn("setuid-setgid", self.types(res))

        root2 = self.tmp / "root-daemon"
        root2.mkdir()
        write_file(root2, "etc/service/foo/run", "#!/system/bin/sh\n")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "special", res2["reasons"])
        self.assertIn("daemon-service", self.types(res2))

    def test_special_android_framework_dep_and_priv_cmd(self):
        write_file(self.root, "lib/libfoo.so", build_elf(
            e_type=mod.ET_DYN, interp=None,
            needed=("libc.so", "libgui.so"), runpath="$ORIGIN",
        ))
        res = self.classify()
        self.assertEqual(res["class"], "special", res["reasons"])
        self.assertIn("elf-android-framework-dep", self.types(res))

        root2 = self.tmp / "root-sudo"
        root2.mkdir()
        write_file(root2, "bin/tool", "#!/system/bin/sh\nsudo rm -rf /\n")
        res2 = mod.classify_root(root2)
        self.assertEqual(res2["class"], "special", res2["reasons"])
        self.assertIn("privileged-command", self.types(res2))

    def test_precedence_multiple_findings(self):
        write_file(self.root, "bin/script", "#!/usr/bin/env python3\n")
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libfoo.so.1",),
            runpath=f"{PREFIX}/lib",
        ))
        res = self.classify()
        # wrapper domina a path-adaptable.
        self.assertEqual(res["class"], "wrapper", res["reasons"])

        write_file(self.root, "bin/bad", build_elf(
            interp="/system/bin/linker64",
            needed=("libfoo.so.1",),
        ))
        res = self.classify()
        # rebuild-required domina a wrapper.
        self.assertEqual(res["class"], "rebuild-required", res["reasons"])

        write_file(self.root, "bin/suid", b"#!/system/bin/sh\n", mode=0o4755)
        res = self.classify()
        # special domina a rebuild-required.
        self.assertEqual(res["class"], "special", res["reasons"])

    def test_metadata_pname_and_store_refs_benign(self):
        write_file(self.root, "nix-support/termux-meta",
                   "hello 2.12.3 aarch64 https://example.invalid/hello.deb aa\n")
        write_file(self.root, "nix-support/termux-deps",
                   f"{PREFIX}/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-libiconv-1.19\n")
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64", needed=("libc.so",),
        ))
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])
        self.assertEqual(res["pname"], "hello")
        self.assertEqual(
            res["meta"]["declared_deps"],
            [f"{PREFIX}/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-libiconv-1.19"],
        )

    def test_metadata_formato_real_pkg_igual(self):
        write_file(
            self.root, "nix-support/termux-meta",
            "pkg=hello\nversion=2.12.3\narch=aarch64\n"
            "url=https://example.invalid/hello.deb\nsha256=abc\n",
        )
        write_file(self.root, "bin/tool", build_elf(
            interp="/system/bin/linker64", needed=("libc.so",),
        ))
        res = self.classify()
        self.assertEqual(res["pname"], "hello")
        self.assertEqual(res["meta"]["termux_meta"].splitlines()[0], "pkg=hello")

    def test_store_path_refs_not_flagged(self):
        write_file(
            self.root, "bin/tool",
            "#!/system/bin/sh\necho " + PREFIX + "/nix/store/aaa-x/lib\n",
        )
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])

    def test_pname_explicit_and_hash_strip(self):
        res = self.classify(pname="custom")
        self.assertEqual(res["pname"], "custom")
        other = self.tmp / "0123456789abcdefghijklmnopqrstuv-pkg-1.0"
        other.mkdir()
        res2 = mod.classify_root(other)
        self.assertEqual(res2["pname"], "pkg-1.0")

    def test_control_scripts_skipped(self):
        write_file(
            self.root, "nix-support/control/postinst",
            f"#!/usr/bin/env sh\nexport PYTHONPATH={PREFIX}/lib\n",
        )
        res = self.classify()
        self.assertEqual(res["class"], "autonomous", res["reasons"])


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.store.mkdir()
        self.root_a = self.tmp / "aaaa-root-a"
        self.root_b = self.tmp / "aaaa-root-b"
        self.root_a.mkdir()
        self.root_b.mkdir()
        write_file(self.root_b, "bin/b", "#!/system/bin/sh\n")
        write_file(self.root_a, "bin/a", "#!/usr/bin/env python3\n")

    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True,
        )

    def test_json_deterministic_and_out_file(self):
        out = self.tmp / "out" / "result.json"
        p1 = self.run_cli("--json", "--root", str(self.root_a))
        self.assertEqual(p1.returncode, 0, p1.stderr)
        p2 = self.run_cli("--json", "--root", str(self.root_a))
        self.assertEqual(p1.stdout, p2.stdout)
        doc = json.loads(p1.stdout)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["results"][0]["class"], "wrapper")
        self.assertEqual(doc["summary"]["by_class"]["wrapper"], 1)

        p3 = self.run_cli("--json", "--root", str(self.root_a), "--out", str(out))
        self.assertEqual(p3.returncode, 0, p3.stderr)
        self.assertEqual(out.read_text(encoding="utf-8"), p3.stdout)

    def test_default_prints_json_and_summary_stderr(self):
        proc = self.run_cli("--root", str(self.root_b))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        json.loads(proc.stdout)
        self.assertIn("autonomous: 1", proc.stderr)
        self.assertIn("total: 1", proc.stderr)

    def test_scan_dir_sorted(self):
        (self.store / "bbbb-root-b").symlink_to(self.root_b)
        # symlink a dir no se escanea; crear copias reales
        (self.store / "bbbb-root-b").unlink()
        for name, src in (("bbbb-root-b", self.root_b), ("aaaa-root-a", self.root_a)):
            dst = self.store / name
            dst.mkdir()
            for p in src.rglob("*"):
                if p.is_file():
                    rel = p.relative_to(src)
                    write_file(dst, str(rel), p.read_bytes())
        proc = self.run_cli("--json", "--scan-dir", str(self.store))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        names = [r["pname"] for r in doc["results"]]
        self.assertEqual(names, ["aaaa-root-a", "bbbb-root-b"])
        self.assertEqual(doc["results"][0]["class"], "wrapper")
        self.assertEqual(doc["results"][1]["class"], "autonomous")

    def test_multiple_roots_and_pname(self):
        proc = self.run_cli(
            "--json", "--prefix", PREFIX,
            "--root", str(self.root_a), "--root", str(self.root_b),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(len(doc["results"]), 2)
        self.assertEqual(doc["summary"]["total"], 2)

        proc = self.run_cli(
            "--json", "--pname", "custom", str(self.root_a), str(self.root_b),
        )
        self.assertEqual(proc.returncode, 2)

        proc = self.run_cli("--json", "--pname", "custom", str(self.root_a))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["results"][0]["pname"], "custom")

    def test_cli_store_dir_controls_dangling_nix_store(self):
        root = self.tmp / "cli-store"
        root.mkdir()
        write_file(root, "bin/tool", build_elf(
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath="/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-libfoo/lib",
        ))
        proc = self.run_cli("--json", "--root", str(root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["results"][0]["class"], "rebuild-required")
        proc2 = self.run_cli("--json", "--root", str(root),
                             "--store-dir", "/nix/store")
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        doc2 = json.loads(proc2.stdout)
        self.assertEqual(doc2["results"][0]["class"], "autonomous")
        self.assertIn("/nix/store", doc2["storeRoots"])

    def test_custom_prefix(self):
        custom = "/custom/prefix"
        root = self.tmp / "custom-root"
        root.mkdir()
        write_file(root, "bin/tool", f"#!{custom}/bin/bash\necho hi\n")
        proc = self.run_cli("--json", "--prefix", custom, "--root", str(root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout)["results"][0]
        self.assertEqual(res["class"], "path-adaptable")

    def test_error_return_codes(self):
        proc = self.run_cli("--root", str(self.tmp / "no-existe"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("error", proc.stderr)

        proc = self.run_cli("--scan-dir", str(self.tmp / "no-store"))
        self.assertEqual(proc.returncode, 2)

        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 2)

        proc = self.run_cli("--help")
        self.assertEqual(proc.returncode, 0)


class CatalogModeTests(unittest.TestCase):
    """Modo --catalog-tsv --store-dir sobre un store extraído pequeño."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.store.mkdir()
        self.hello_store = (f"{PREFIX}/nix/store/"
                            + "a" * 32 + "-termux-hello-2.12.3-1-x86_64")
        self.tool_store = (f"{PREFIX}/nix/store/"
                           + "b" * 32 + "-termux-tool-1.0-x86_64")
        self.lib_store = (f"{PREFIX}/nix/store/"
                          + "c" * 32 + "-termux-libfoo-1.0-x86_64")
        self.arm_store = (f"{PREFIX}/nix/store/"
                          + "d" * 32 + "-termux-armpkg-1.0-aarch64")
        hello = self.store / self.hello_store.rsplit("/", 1)[-1]
        write_file(hello, "bin/hello", "#!/system/bin/sh\necho hola\n")
        tool = self.store / self.tool_store.rsplit("/", 1)[-1]
        write_file(tool, "bin/tool", "#!/usr/bin/env python3\nprint(1)\n")
        lib = self.store / self.lib_store.rsplit("/", 1)[-1]
        write_file(lib, "lib/libfoo.so", build_elf(
            e_type=mod.ET_DYN, interp=None,
            needed=("libc.so",), soname="libfoo.so",
            runpath="$ORIGIN",
        ))
        # aarch64 no se materializa: se filtra antes de buscar por --arch.
        self.catalog = self.tmp / "catalog.tsv"
        self.catalog.write_text(
            f"hello\t2.12.3-1\t{self.hello_store}\n"
            f"tool\t1.0\t{self.tool_store}\n"
            f"libfoo\t1.0\t{self.lib_store}\n"
            f"missing\t1.0\t{PREFIX}/nix/store/"
            + "e" * 32 + "-termux-missing-1.0-x86_64\n"
            f"armpkg\t1.0\t{self.arm_store}\n"
        )

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True,
        )

    def test_genera_json_compatible_y_determinista(self):
        out = self.tmp / "out" / "autonomy.json"
        p1 = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog),
            "--store-dir", str(self.store), "--arch", "x86_64",
            "--out", str(out),
        )
        self.assertEqual(p1.returncode, 0, p1.stderr)
        p2 = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog),
            "--store-dir", str(self.store), "--arch", "x86_64",
        )
        self.assertEqual(p1.stdout, p2.stdout)
        self.assertEqual(out.read_text(encoding="utf-8"), p1.stdout)
        doc = json.loads(p1.stdout)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["mode"], "catalog")
        self.assertEqual(doc["arch"], "x86_64")
        # Claves ordenadas por nombre y solo presentes en el store/arch.
        self.assertEqual(sorted(doc["packages"]),
                         ["hello", "libfoo", "tool"])
        self.assertEqual(list(doc["packages"]), sorted(doc["packages"]))
        self.assertEqual(doc["packages"]["hello"],
                         {"class": "autonomous",
                          "storePath": self.hello_store})
        self.assertEqual(doc["packages"]["tool"]["class"], "wrapper")
        self.assertEqual(doc["packages"]["libfoo"]["class"], "autonomous")
        self.assertIn("missing", doc["omitted"])
        self.assertIn("armpkg", doc["omitted"])
        self.assertEqual(doc["summary"]["catalog"], 5)
        self.assertEqual(doc["summary"]["classified"], 3)
        self.assertEqual(doc["summary"]["omitted"], 2)
        self.assertEqual(doc["summary"]["by_class"]["autonomous"], 2)
        self.assertEqual(doc["summary"]["by_class"]["wrapper"], 1)

        # Compatible con gen-flake.py --autonomy-json (lo come tal cual).
        gen_spec = importlib.util.spec_from_file_location(
            "gen_flake_cat", ROOT / "scripts" / "gen-flake.py")
        gen_mod = importlib.util.module_from_spec(gen_spec)
        gen_spec.loader.exec_module(gen_mod)
        entries, problems = gen_mod.parse_autonomy_document(doc)
        self.assertEqual(problems, {})
        self.assertEqual(entries["hello"]["class"], "autonomous")
        self.assertEqual(entries["hello"]["storePath"], self.hello_store)
        self.assertEqual(entries["tool"]["class"], "wrapper")

    def test_sin_arch_no_filtra_por_arquitectura(self):
        proc = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog),
            "--store-dir", str(self.store),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["arch"], "")
        # armpkg está en catalog.tsv pero no en el store: se omite igual.
        self.assertNotIn("armpkg", doc["packages"])
        self.assertIn("store path ausente", doc["omitted"]["armpkg"])

    def test_fallo_del_clasificador_omite_fail_closed(self):
        original = mod.classify_root

        def boom(root, prefix=mod.DEFAULT_PREFIX, pname=None, store_dir=None):
            if pname == "tool":
                raise RuntimeError("fallo simulado")
            return original(root, prefix=prefix, pname=pname,
                            store_dir=store_dir)

        mod.classify_root = boom
        try:
            doc = mod.generate_catalog_autonomy(
                self.catalog, self.store, arch="x86_64")
        finally:
            mod.classify_root = original
        self.assertNotIn("tool", doc["packages"])
        self.assertIn("clasificador falló", doc["omitted"]["tool"])
        self.assertEqual(doc["summary"]["by_class"]["autonomous"], 2)

    def test_wrapper_ci_s2_classify_modo_catalogo(self):
        wrapper = ROOT / "ci" / "s2-classify.sh"
        proc = subprocess.run(
            ["bash", str(wrapper), "--catalog-tsv", str(self.catalog),
             "--store-dir", str(self.store), "--arch", "x86_64", "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(sorted(doc["packages"]),
                         ["hello", "libfoo", "tool"])
        self.assertEqual(doc["packages"]["hello"]["class"], "autonomous")
        # --catalog-tsv sin --store-dir y --arch sin catálogo son uso inválido.
        proc = subprocess.run(
            ["bash", str(wrapper), "--catalog-tsv", str(self.catalog)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        proc = subprocess.run(
            ["bash", str(wrapper), "--arch", "x86_64", str(self.store)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_errores_de_uso_catalogo(self):
        proc = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_cli(
            "--json", "--catalog-tsv", str(self.tmp / "no.tsv"),
            "--store-dir", str(self.store))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog),
            "--store-dir", str(self.tmp / "no-store"))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_cli(
            "--json", "--catalog-tsv", str(self.catalog),
            "--store-dir", str(self.store), str(self.tmp))
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
