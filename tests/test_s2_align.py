#!/usr/bin/env python3
"""Tests de alineación PT_LOAD ELF (scripts/s2-align.py).

Usa ELF sintéticos en tempdir; no compila ni ejecuta payloads y no modifica
los scripts del binding S2.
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "s2-align.py"

_spec = importlib.util.spec_from_file_location("s2_align_mod", SCRIPT)
align_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(align_mod)


def build_elf(*, load_align=0x1000, bits=64, endian="little", e_type=3,
              loads=True, offset=0, vaddr=0, filesz=None, memsz=None,
              extra=b""):
    """Genera un ELF mínimo con un PT_LOAD (o ninguno) y su p_align."""
    fmt = "<" if endian == "little" else ">"
    ident = (
        b"\x7fELF"
        + bytes([2 if bits == 64 else 1,
                 1 if endian == "little" else 2, 1, 0])
        + b"\x00" * 8
    )
    ehsize = 64 if bits == 64 else 52
    phentsize = 56 if bits == 64 else 32
    phnum = 1 if loads else 0
    total = ehsize + (phentsize if loads else 0)
    if filesz is None:
        filesz = total
    if memsz is None:
        memsz = filesz
    phdr = b""
    if bits == 64:
        if loads:
            phdr = struct.pack(
                fmt + "IIQQQQQQ", 1, 5, offset, vaddr, 0, filesz, memsz,
                load_align)
        header = struct.pack(
            fmt + "HHIQQQIHHHHHH", e_type, 183, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0)
    else:
        if loads:
            phdr = struct.pack(
                fmt + "IIIIIIII", 1, offset, vaddr, 0, filesz, memsz, 5,
                load_align)
        header = struct.pack(
            fmt + "HHIIIIIHHHHHH", e_type, 40, 1, 0, ehsize, 0, 0,
            ehsize, phentsize, phnum, 0, 0, 0)
    return ident + header + phdr + extra


def write_file(root: Path, rel: str, content) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)
    return path


class S2AlignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "root"
        self.root.mkdir()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True,
        )

    def test_elf_4k_se_marca_rebuild_required(self):
        write_file(self.root, "bin/tool", build_elf(load_align=0x1000))
        proc = self.run_cli("--root", str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["mode"], "align")
        self.assertEqual(doc["pageSize"], 16384)
        res = doc["roots"][0]
        self.assertEqual(res["class"], "rebuild-required")
        self.assertFalse(res["aligned"])
        self.assertEqual(len(res["findings"]), 1)
        finding = res["findings"][0]
        self.assertEqual(finding["file"], "bin/tool")
        self.assertEqual(finding["type"], "elf-align-4k")
        self.assertEqual(finding["class"], "rebuild-required")
        self.assertIn("0x1000", finding["detail"].lower())
        self.assertEqual(doc["summary"]["misaligned"], 1)
        self.assertEqual(doc["summary"]["by_class"]["rebuild-required"], 1)

    def test_align_16k_64k_y_cero_son_validos(self):
        write_file(self.root, "bin/a", build_elf(load_align=0x4000))
        write_file(self.root, "bin/b", build_elf(load_align=0x40000))
        write_file(self.root, "bin/c", build_elf(load_align=0))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        res = doc["roots"][0]
        self.assertEqual(res["class"], "autonomous", res["findings"])
        self.assertTrue(res["aligned"])
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["runnableElfFiles"], 3)
        self.assertEqual(doc["summary"]["misaligned"], 0)

    def test_elf32_y_big_endian(self):
        write_file(self.root, "bin/bad",
                   build_elf(load_align=0x1000, bits=32))
        write_file(self.root, "bin/big",
                   build_elf(load_align=0x1000, bits=64, endian="big"))
        write_file(self.root, "bin/ok",
                   build_elf(load_align=0x4000, bits=32, endian="big"))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        bad_files = [f["file"] for f in doc["roots"][0]["findings"]]
        self.assertEqual(bad_files, ["bin/bad", "bin/big"])

    def test_page_size_4k_no_marca_4k(self):
        write_file(self.root, "bin/a", build_elf(load_align=0x1000))
        write_file(self.root, "bin/b", build_elf(load_align=0x800))
        proc = self.run_cli("--page-size", "4096", str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["pageSize"], 4096)
        bad_files = [f["file"] for f in doc["roots"][0]["findings"]]
        self.assertEqual(bad_files, ["bin/b"])
        self.assertIn("0x800", doc["roots"][0]["findings"][0]["detail"].lower())

    def test_no_elf_y_scripts_se_ignoran(self):
        write_file(self.root, "bin/hello", "#!/system/bin/sh\necho hola\n")
        write_file(self.root, "share/data.txt", "texto plano\n")
        write_file(self.root, "bin/raw", b"\x00\x01\x02not-elf")
        link = self.root / "bin" / "link"
        os.symlink("hello", link)
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        res = doc["roots"][0]
        self.assertEqual(res["class"], "autonomous", res["findings"])
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["elfFiles"], 0)
        self.assertEqual(doc["summary"]["misaligned"], 0)

    def test_elf_truncado_falla_cerrado(self):
        write_file(self.root, "bin/broken", b"\x7fELF" + b"\x00" * 10)
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        findings = doc["roots"][0]["findings"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["type"], "elf-invalid")
        self.assertEqual(findings[0]["class"], "rebuild-required")

    def test_elf_sin_pt_load_falla_cerrado(self):
        write_file(self.root, "bin/noload", build_elf(loads=False,
                                                     e_type=2))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        res = doc["roots"][0]
        self.assertEqual(res["class"], "rebuild-required")
        self.assertFalse(res["aligned"])
        self.assertEqual([f["type"] for f in res["findings"]],
                         ["elf-invalid"])
        self.assertEqual(res["runnableElfFiles"], 1)

    def test_p_align_no_potencia_de_2_y_1_fallan_cerrado(self):
        write_file(self.root, "bin/nonpow2", build_elf(load_align=0xc000))
        write_file(self.root, "bin/one", build_elf(load_align=1))
        write_file(self.root, "bin/ok32k", build_elf(load_align=0x8000))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        res = doc["roots"][0]
        self.assertEqual(res["class"], "rebuild-required")
        by_file = {f["file"]: f for f in res["findings"]}
        self.assertEqual(sorted(by_file), ["bin/nonpow2", "bin/one"])
        self.assertIn("0xc000", by_file["bin/nonpow2"]["detail"].lower())
        self.assertIn("0x1", by_file["bin/one"]["detail"].lower())
        self.assertTrue(all(f["type"] == "elf-align-4k"
                            for f in res["findings"]))

    def test_directorio_ilegible_scan_error_fail_closed(self):
        # Simulación equivalente a chmod 000: os.scandir falla con EACCES.
        sub = self.root / "priv"
        sub.mkdir()
        write_file(sub, "bin/tool", build_elf(load_align=0x4000))
        with mock.patch.object(
                align_mod.os, "scandir",
                side_effect=PermissionError(13, "Permission denied")):
            doc = align_mod.check_root(self.root)
        res = doc
        self.assertFalse(res["aligned"])
        self.assertEqual(res["class"], "rebuild-required")
        self.assertEqual(res["filesScanned"], 0)
        self.assertEqual(res["scanErrors"], 1)
        finding = res["findings"][0]
        self.assertEqual(finding["type"], "scan-error")
        self.assertEqual(finding["class"], "rebuild-required")
        # Prueba real con chmod 000 si el usuario efectivo no es root.
        if os.geteuid() != 0:
            try:
                os.chmod(sub, 0)
                proc = self.run_cli(str(sub))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                payload = json.loads(proc.stdout)
                root_res = payload["roots"][0]
                self.assertFalse(root_res["aligned"])
                self.assertEqual(root_res["class"], "rebuild-required")
                self.assertEqual(root_res["findings"][0]["type"],
                                 "scan-error")
                self.assertEqual(root_res["filesScanned"], 0)
            finally:
                os.chmod(sub, 0o755)

    def test_determinismo_y_out(self):
        write_file(self.root, "bin/z", build_elf(load_align=0x1000))
        write_file(self.root, "bin/a", build_elf(load_align=0x4000))
        out = self.tmp / "out" / "align.json"
        p1 = self.run_cli(str(self.root), "--out", str(out))
        self.assertEqual(p1.returncode, 0, p1.stderr)
        p2 = self.run_cli(str(self.root))
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(p1.stdout, p2.stdout)
        self.assertEqual(out.read_text(encoding="utf-8"), p1.stdout)
        doc = json.loads(p1.stdout)
        # Raíz ordenada y hallazgo determinista.
        self.assertEqual([f["file"] for f in doc["roots"][0]["findings"]],
                         ["bin/z"])

    def test_and001_bounds_y_congruencia_se_validan(self):
        # Bounds: p_offset+p_filesz sale del fichero; filesz > memsz.
        write_file(self.root, "bin/fuera",
                   build_elf(load_align=0x4000, filesz=0x10000,
                             memsz=0x10000))
        write_file(self.root, "bin/invertido",
                   build_elf(load_align=0x4000, filesz=0x200, memsz=0x100))
        # Congruencia: vaddr no congruente con offset módulo página/align.
        write_file(self.root, "bin/desc",
                   build_elf(load_align=0x4000, offset=0x1000,
                             vaddr=0x2000, filesz=0x100, memsz=0x100))
        write_file(self.root, "bin/ok", build_elf(load_align=0x4000))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        res = doc["roots"][0]
        self.assertFalse(res["aligned"])
        by_file: dict[str, set[str]] = {}
        for f in res["findings"]:
            by_file.setdefault(f["file"], set()).add(f["type"])
        self.assertIn("elf-segment-bounds", by_file["bin/fuera"])
        self.assertIn("elf-segment-bounds", by_file["bin/invertido"])
        self.assertIn("elf-segment-congruence", by_file["bin/desc"])
        self.assertNotIn("bin/ok", by_file)
        self.assertTrue(all(f["class"] == "rebuild-required"
                            for f in res["findings"]))

    def test_and001_congruencia_p_align_mayor_que_pagina(self):
        # p_align 0x8000: offset 0/vaddr 0x4000 son congruentes módulo
        # página 0x4000 pero no módulo p_align 0x8000.
        write_file(self.root, "bin/mal",
                   build_elf(load_align=0x8000, offset=0,
                             vaddr=0x4000, filesz=0x40, memsz=0x40))
        write_file(self.root, "bin/bien",
                   build_elf(load_align=0x8000, offset=0,
                             vaddr=0, filesz=0x40, memsz=0x40))
        proc = self.run_cli(str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        findings = doc["roots"][0]["findings"]
        self.assertEqual([f["file"] for f in findings], ["bin/mal"])
        self.assertEqual(findings[0]["type"], "elf-segment-congruence")

    def test_and002_strict_exit_status_y_modo_informe(self):
        write_file(self.root, "bin/tool", build_elf(load_align=0x1000))
        report = self.run_cli(str(self.root))
        self.assertEqual(report.returncode, 0, report.stderr)
        strict = self.run_cli("--strict", str(self.root))
        self.assertEqual(strict.returncode, 1, strict.stderr)
        self.assertEqual(strict.stdout, report.stdout)
        ok_root = self.tmp / "ok"
        write_file(ok_root, "bin/tool", build_elf(load_align=0x4000))
        clean = self.run_cli("--strict", str(ok_root))
        self.assertEqual(clean.returncode, 0, clean.stderr)
        # Un error de escaneo también falla en estricto.
        if os.geteuid() != 0:
            bad = self.tmp / "bad"
            bad.mkdir()
            write_file(bad, "bin/tool", build_elf(load_align=0x4000))
            try:
                os.chmod(bad, 0)
                err = self.run_cli("--strict", str(bad))
                self.assertEqual(err.returncode, 1, err.stderr)
            finally:
                os.chmod(bad, 0o755)

    def test_scan_dir_y_errores_de_uso(self):
        store = self.tmp / "store"
        store.mkdir()
        write_file(store, "aaaa-x/bin/tool", build_elf(load_align=0x1000))
        write_file(store, "bbbb-y/bin/tool", build_elf(load_align=0x4000))
        proc = self.run_cli("--scan-dir", str(store))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual([Path(r["root"]).name for r in doc["roots"]],
                         ["aaaa-x", "bbbb-y"])
        self.assertEqual(doc["roots"][0]["class"], "rebuild-required")
        self.assertEqual(doc["roots"][1]["class"], "autonomous")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 2)
        proc = self.run_cli(str(self.tmp / "no-existe"))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_cli("--page-size", "8192", str(self.root))
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
