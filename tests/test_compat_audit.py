#!/usr/bin/env python3
"""Tests de la auditoría estática de compatibilidad M20.

Fixtures deterministas de JSON estilo `nix derivation show` y ELF sintéticos
(en tempdir; no compilan, no ejecutan payloads y no usan Nix).
"""
import copy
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
SCRIPT = ROOT / "scripts" / "compat-audit.py"
CLASSIFY = ROOT / "scripts" / "classify-autonomy.py"
PREFIX = "/data/data/com.termux/files/usr"
STORE = f"{PREFIX}/nix/store"

spec = importlib.util.spec_from_file_location("classify_autonomy_compat", CLASSIFY)
classify_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(classify_mod)


def build_elf(
    *,
    bits=64,
    endian="little",
    e_type=None,
    machine=62,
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
    if e_type is None:
        e_type = classify_mod.ET_DYN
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
        entries.append((classify_mod.DT_NEEDED, add_str(name)))
    if soname is not None:
        entries.append((classify_mod.DT_SONAME, add_str(soname)))
    if rpath is not None:
        entries.append((classify_mod.DT_RPATH, add_str(rpath)))
    if runpath is not None:
        entries.append((classify_mod.DT_RUNPATH, add_str(runpath)))
    if not static:
        entries.append((classify_mod.DT_STRTAB, dynstr_off))
        entries.append((classify_mod.DT_STRSZ, len(dynstr)))
        entries.append((classify_mod.DT_NULL, 0))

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
            fmt + "IIQQQQQQ", classify_mod.PT_LOAD, 5, 0, 0, 0, total,
            total, 0x1000,
        ))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", classify_mod.PT_INTERP, 4, interp_off,
                interp_off, interp_off, len(interp_bytes),
                len(interp_bytes), 1,
            ))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIQQQQQQ", classify_mod.PT_DYNAMIC, 6, dynamic_off,
                dynamic_off, dynamic_off, dynamic_size, dynamic_size, 8,
            ))
    else:
        phdrs.extend(struct.pack(
            fmt + "IIIIIIII", classify_mod.PT_LOAD, 0, 0, 0, total, total,
            5, 0x1000,
        ))
        if interp is not None:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", classify_mod.PT_INTERP, interp_off,
                interp_off, interp_off, len(interp_bytes),
                len(interp_bytes), 4, 1,
            ))
        if not static:
            phdrs.extend(struct.pack(
                fmt + "IIIIIIII", classify_mod.PT_DYNAMIC, dynamic_off,
                dynamic_off, dynamic_off, dynamic_size, dynamic_size, 6, 8,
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


def drv_path(suffix="hello"):
    return f"{STORE}/{'b' * 32}-{suffix}.drv"


def output_path(suffix="hello"):
    return f"{STORE}/{'a' * 32}-{suffix}"


def make_drv(**overrides):
    drv = {
        "outputs": {
            "out": {
                "path": output_path(),
                "hashAlgo": "sha256",
                "hash": "sha256:" + "0" * 64,
            },
        },
        "builder": f"{PREFIX}/bin/bash",
        "args": [
            "-e",
            f"{STORE}/{'c' * 32}-termuxpkgs/setup.sh",
        ],
        "env": {
            "PATH": f"{PREFIX}/bin:{STORE}/{'d' * 32}-termux-coreutils/bin",
            "HOME": "/homeless-shelter",
        },
        "system": "x86_64-android",
        "name": "hello",
        "inputDrvs": {f"{STORE}/{'e' * 32}-bash.drv": ["out"]},
        "inputSrcs": [f"{STORE}/{'f' * 32}-source.sh"],
    }
    drv.update(overrides)
    return drv


class CompatAuditCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=input_text, capture_output=True, text=True,
        )

    def write_json(self, name, doc):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(doc, str):
            path.write_text(doc, encoding="utf-8")
        else:
            path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    # -- derivaciones -------------------------------------------------------

    def test_derivacion_termux_valida_compatible(self):
        path = self.write_json(
            "drv/termux.json", {drv_path(): make_drv()})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["mode"], "derivations")
        self.assertEqual(doc["storeDir"], STORE)
        self.assertTrue(doc["compatible"])
        self.assertEqual(doc["findings"], [])
        self.assertEqual(doc["summary"]["total"], 1)
        self.assertEqual(doc["summary"]["compatible"], 1)
        self.assertEqual(doc["summary"]["errors"], 0)
        entry = doc["entries"][0]
        self.assertEqual(entry["kind"], "derivation")
        self.assertEqual(entry["id"], drv_path())
        self.assertEqual(entry["system"], "x86_64-android")
        self.assertTrue(entry["compatible"])
        # Política de allowlist: $PREFIX/bin/bash y PATH con $PREFIX/bin
        # no se rechazan.
        self.assertIn(PREFIX + "/bin/bash", entry["builder"])

    def test_objeto_unico_por_stdin_y_arch_aarch64(self):
        drv = make_drv(system="aarch64-android")
        drv.pop("drvPath", None)
        proc = self.run_cli(
            "derivations", "--json", "--arch", "aarch64", "-",
            input_text=json.dumps(drv),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertTrue(doc["compatible"])
        self.assertEqual(doc["entries"][0]["id"], "(inline)")
        # Con --arch distinta se rechaza (cruzada).
        proc_bad = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", "-",
            input_text=json.dumps(drv),
        )
        self.assertEqual(proc_bad.returncode, 1)
        doc_bad = json.loads(proc_bad.stdout)
        self.assertFalse(doc_bad["compatible"])
        self.assertIn(
            "drv-system-arch-mismatch",
            [f["code"] for f in doc_bad["findings"]])

    def test_sistema_linux_rechazado(self):
        path = self.write_json(
            "drv/linux.json", {drv_path(): make_drv(system="x86_64-linux")})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        self.assertFalse(doc["entries"][0]["compatible"])
        codes = [f["code"] for f in doc["findings"]]
        self.assertIn("drv-system-not-android", codes)
        self.assertEqual(doc["summary"]["errors"], len(doc["findings"]))

    def test_store_nix_en_args_rechazado(self):
        drv = make_drv(args=[
            "-e",
            "/nix/store/" + "a" * 32 + "-foreign/setup.sh",
        ])
        path = self.write_json("drv/foreign.json", {drv_path(): drv})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        self.assertIn(
            "drv-foreign-store-ref",
            [f["code"] for f in doc["findings"]])
        # El store configurado distinto de /nix/store también detecta /nix/store.
        self.assertEqual(doc["findings"][0]["field"], "args[1]")
        # El propio drvPath /nix/store también es incoherente con el store.
        path2 = self.write_json(
            "drv/foreign-key.json",
            {"/nix/store/" + "b" * 32 + "-foreign.drv": make_drv()},
        )
        proc2 = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path2))
        self.assertEqual(proc2.returncode, 1)
        doc2 = json.loads(proc2.stdout)
        self.assertIn(
            "drv-path-store-mismatch",
            [f["code"] for f in doc2["findings"]])

    def test_extra_platforms_linux_rechazado(self):
        drv = make_drv(env={
            "PATH": f"{PREFIX}/bin",
            "NIX_CONFIG": "extra-platforms = x86_64-linux\n",
        })
        path = self.write_json("drv/extra.json", {drv_path(): drv})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertIn(
            "drv-extra-platforms-linux",
            [f["code"] for f in doc["findings"]])

    def test_builder_glibc_y_usr_bin_rechazado(self):
        for idx, builder in enumerate(("/bin/bash", "/bin/sh", "/usr/bin/env")):
            with self.subTest(builder=builder):
                drv = make_drv(builder=builder)
                path = self.write_json(
                    f"drv/builder-{idx}.json",
                    {drv_path(): drv},
                )
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 1, proc.stderr)
                doc = json.loads(proc.stdout)
                codes = [f["code"] for f in doc["findings"]]
                self.assertIn("drv-linux-binary-path", codes)
                self.assertIn("drv-builder-outside-allowlist", codes)

    def test_rutas_glibc_en_args_rechazado(self):
        drv = make_drv(
            args=["-e", "/lib64/ld-linux-x86-64.so.2", "--preload=libc.so.6"],
        )
        path = self.write_json("drv/glibc.json", {drv_path(): drv})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertIn(
            "drv-glibc-ref",
            [f["code"] for f in doc["findings"]])

    def test_arch_cruzada_rechazada(self):
        path_arm = self.write_json(
            "drv/arm.json",
            {drv_path(): make_drv(system="aarch64-android")},
        )
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path_arm))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        self.assertIn(
            "drv-system-arch-mismatch",
            [f["code"] for f in doc["findings"]])

        path_x86 = self.write_json(
            "drv/x86.json",
            {drv_path(): make_drv(system="x86_64-android")},
        )
        proc2 = self.run_cli(
            "derivations", "--json", "--arch", "aarch64", str(path_x86))
        self.assertEqual(proc2.returncode, 1, proc2.stderr)
        self.assertIn(
            "drv-system-arch-mismatch",
            [f["code"] for f in json.loads(proc2.stdout)["findings"]])

    def test_json_corrupto_e_incompleto_fail_closed(self):
        cases = [
            ("corrupt.json", "{", "derivations"),
            ("incomplete.json", {drv_path(): {"system": "x86_64-android"}},
             "derivations"),
            ("bad-outputs.json",
             {drv_path(): make_drv(outputs=["not-a-map"])}, "derivations"),
            ("empty.json", {}, "derivations"),
            ("list.json", [], "derivations"),
            ("missing-builder.json",
             {drv_path(): {k: v for k, v in make_drv().items()
                           if k != "builder"}}, "derivations"),
            ("bad-env.json",
             {drv_path(): make_drv(env={"PATH": 123})}, "derivations"),
        ]
        for name, doc, _ in cases:
            with self.subTest(name=name):
                path = self.write_json(f"bad/{name}", doc)
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 2, proc.stdout)
                parsed = json.loads(proc.stdout)
                self.assertFalse(parsed["compatible"])
                self.assertIn("error", parsed)
                self.assertIn("error:", proc.stderr)

        proc_missing = self.run_cli(
            "derivations", "--json", str(self.tmp / "no-existe.json"))
        self.assertEqual(proc_missing.returncode, 2)
        self.assertFalse(json.loads(proc_missing.stdout)["compatible"])

        proc_stdin = self.run_cli(
            "derivations", "--json", "-", input_text="")
        self.assertEqual(proc_stdin.returncode, 2)
        self.assertFalse(json.loads(proc_stdin.stdout)["compatible"])

    def test_traversal_en_builder_args_env_rechazado(self):
        seven_ups = "/".join([".."] * 7)
        attacks = [
            (
                "builder",
                {"builder": f"{PREFIX}/bin/../../../../../../bin/sh"},
                "builder",
                "drv-builder-outside-allowlist",
            ),
            (
                "args-store",
                {"args": [
                    "-e",
                    f"{STORE}/{seven_ups}/nix/store/"
                    + "a" * 32 + "-foreign/setup.sh",
                ]},
                "args[1]",
                "drv-foreign-store-ref",
            ),
            (
                "env-store",
                {"env": {
                    "PATH": (
                        f"{PREFIX}/bin:{STORE}/{seven_ups}/nix/store/"
                        + "a" * 32 + "-foreign/bin"
                    ),
                }},
                "env.PATH",
                "drv-foreign-store-ref",
            ),
            (
                "env-shell",
                {"env": {
                    "SH": f"{PREFIX}/bin/../../../../../../bin/sh",
                }},
                "env.SH",
                "drv-linux-binary-path",
            ),
        ]
        for name, overrides, field, expected_code in attacks:
            with self.subTest(name=name):
                path = self.write_json(
                    f"attack/{name}.json",
                    {drv_path(): make_drv(**overrides)},
                )
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 1, proc.stdout)
                doc = json.loads(proc.stdout)
                self.assertFalse(doc["compatible"])
                self.assertFalse(doc["entries"][0]["compatible"])
                codes = [f["code"] for f in doc["findings"]]
                self.assertIn("drv-path-traversal", codes)
                self.assertIn(expected_code, codes)
                self.assertTrue(any(
                    f["field"] == field and f["code"] == "drv-path-traversal"
                    for f in doc["findings"]))

    def test_bypass_doble_slash_y_punto_en_args_env_rechazado(self):
        attacks = [
            ("args-double-slash", {"args": ["//bin/sh"]}, "args[0]"),
            ("args-dot-prefix", {"args": ["/./bin/sh"]}, "args[0]"),
            ("args-dot-mid", {"args": ["/bin/./sh"]}, "args[0]"),
            ("env-usr-bin", {"env": {"SH": "//usr/bin/env"}}, "env.SH"),
        ]
        for name, overrides, field in attacks:
            with self.subTest(name=name):
                path = self.write_json(
                    f"bypass/{name}.json",
                    {drv_path(): make_drv(**overrides)},
                )
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 1, proc.stdout)
                doc = json.loads(proc.stdout)
                self.assertFalse(doc["compatible"])
                self.assertFalse(doc["entries"][0]["compatible"])
                hits = [f for f in doc["findings"]
                        if f["code"] == "drv-linux-binary-path"
                        and f["field"] == field]
                self.assertTrue(hits, doc["findings"])

    def test_rutas_legitimas_normalizadas_siguen_compatibles(self):
        cases = [
            ("prefix-double-slash", {
                "builder": f"{PREFIX}/bin//bash",
                "env": {"PATH": f"{PREFIX}/bin//"},
            }),
            ("prefix-dot", {
                "builder": f"{PREFIX}/bin/./bash",
                "env": {"PATH": f"{PREFIX}/bin/./"},
            }),
            ("store-dot", {
                "builder": f"{STORE}/./{'g' * 32}-bash/bin/bash",
                "args": ["-e", f"{STORE}/./{'c' * 32}-setup.sh"],
                "env": {"PATH": f"{STORE}/./{'d' * 32}-bin/bin"},
            }),
            ("system-double-slash", {
                "builder": "/system/bin//sh",
                "env": {"SH": "/system/bin//sh"},
            }),
        ]
        for name, overrides in cases:
            with self.subTest(name=name):
                path = self.write_json(
                    f"legit/{name}.json",
                    {drv_path(): make_drv(**overrides)},
                )
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 0, proc.stdout)
                doc = json.loads(proc.stdout)
                self.assertTrue(doc["compatible"], doc["findings"])
                self.assertEqual(doc["findings"], [])

    def test_and009_rutas_en_banderas_unidas_y_separadas(self):
        attacks = [
            ("I-unida", {"args": ["-I/usr/include"]}, "args[0]",
             "drv-flag-path-outside-allowlist"),
            ("I-unida-shell", {"args": ["-I/bin/sh"]}, "args[0]",
             "drv-linux-binary-path"),
            ("L-unida-store", {
                "args": ["-L/nix/store/" + "a" * 32 + "-foreign/lib"],
            }, "args[0]", "drv-foreign-store-ref"),
            ("isystem-separada", {
                "args": ["-isystem", "/usr/include"],
            }, "args[1]", "drv-flag-path-outside-allowlist"),
            ("L-separada", {"args": ["-L", "/lib"]}, "args[1]",
             "drv-flag-path-outside-allowlist"),
            ("sysroot-unida", {
                "args": ["--sysroot=/nix/store/" + "b" * 32 + "-sys"],
            }, "args[0]", "drv-foreign-store-ref"),
            ("sysroot-separada", {
                "args": ["--sysroot", "/bin/bash"],
            }, "args[1]", "drv-linux-binary-path"),
            ("wl-rpath", {
                "args": ["-Wl,-rpath,/nix/store/" + "c" * 32 + "-lib"],
            }, "args[0]", "drv-foreign-store-ref"),
            ("wl-L-unida", {
                "args": ["-Wl,-L/usr/lib"],
            }, "args[0]", "drv-flag-path-outside-allowlist"),
            ("env-joined", {
                "env": {
                    "PATH": f"{PREFIX}/bin",
                    "NIX_CFLAGS_COMPILE": "-I/usr/include -L/bin",
                },
            }, "env.NIX_CFLAGS_COMPILE",
             "drv-flag-path-outside-allowlist"),
            ("traversal-en-banderas", {
                "args": ["-I", f"{PREFIX}/include/../../bin"],
            }, "args[1]", "drv-path-traversal"),
        ]
        for name, overrides, field, expected_code in attacks:
            with self.subTest(name=name):
                drv = make_drv(**overrides)
                path = self.write_json(
                    f"flags/{name}.json", {drv_path(): drv})
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 1, proc.stdout)
                doc = json.loads(proc.stdout)
                self.assertFalse(doc["compatible"])
                self.assertTrue(any(
                    f["code"] == expected_code and f["field"] == field
                    for f in doc["findings"]),
                    (name, doc["findings"]))

    def test_and009_banderas_legitimas_siguen_compatibles(self):
        drv = make_drv(
            args=[
                "-I$PREFIX/include",
                f"-L{STORE}/{'d' * 32}-lib/lib",
                "-isystem", f"{PREFIX}/include",
                f"--sysroot={STORE}/{'e' * 32}-sysroot",
                "-Wl,-rpath,$ORIGIN/../lib",
            ],
            env={
                "PATH": f"{PREFIX}/bin",
                "CFLAGS": f"-I{PREFIX}/include -L{STORE}/{'d' * 32}-lib/lib",
            },
        )
        path = self.write_json("flags/ok.json", {drv_path(): drv})
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        doc = json.loads(proc.stdout)
        self.assertTrue(doc["compatible"], doc["findings"])
        self.assertEqual(doc["findings"], [])

    def test_entrada_no_utf8_y_json_profundo_fail_closed(self):
        bad = self.tmp / "bad-utf8.json"
        bad.write_bytes(b"\xff\xfe\x00")
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(bad))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        self.assertIn("error", doc)
        self.assertNotIn("Traceback", proc.stderr)

        proc_stdin = subprocess.run(
            [sys.executable, str(SCRIPT), "derivations", "--json", "-"],
            input=b"\xff\xfe", capture_output=True,
        )
        self.assertEqual(proc_stdin.returncode, 2)
        doc_stdin = json.loads(proc_stdin.stdout.decode("utf-8"))
        self.assertFalse(doc_stdin["compatible"])
        self.assertIn("error", doc_stdin)
        self.assertNotIn(b"Traceback", proc_stdin.stderr)

        deep = self.tmp / "deep.json"
        deep.write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
        proc_deep = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(deep))
        self.assertEqual(proc_deep.returncode, 2, proc_deep.stderr)
        doc_deep = json.loads(proc_deep.stdout)
        self.assertFalse(doc_deep["compatible"])
        self.assertIn("error", doc_deep)
        self.assertNotIn("Traceback", proc_deep.stderr)

    def test_outputs_e_inputs_con_punto_punto_rechazados(self):
        cases = [
            ("output-store-dotdot",
             {"outputs": {"out": {"path": f"{STORE}/.."}}},
             "drv-output-store-mismatch"),
            ("output-store-dot",
             {"outputs": {"out": {"path": f"{STORE}/."}}},
             "drv-output-store-mismatch"),
            ("output-store-self",
             {"outputs": {"out": {"path": STORE}}},
             "drv-output-store-mismatch"),
            ("inputsrc-dotdot",
             {"inputSrcs": [f"{STORE}/.."]},
             "drv-input-store-mismatch"),
            ("inputdrv-dot",
             {"inputDrvs": {f"{STORE}/.": ["out"]}},
             "drv-input-store-mismatch"),
        ]
        for name, overrides, expected_code in cases:
            with self.subTest(name=name):
                path = self.write_json(
                    f"paths/{name}.json",
                    {drv_path(): make_drv(**overrides)},
                )
                proc = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64", str(path))
                self.assertEqual(proc.returncode, 1, proc.stdout)
                doc = json.loads(proc.stdout)
                self.assertFalse(doc["compatible"])
                codes = [f["code"] for f in doc["findings"]]
                self.assertIn(expected_code, codes)

    def test_formato_inputs_nuevo_y_whitelist(self):
        drv = make_drv()
        drv.pop("inputDrvs")
        drv.pop("inputSrcs")
        drv["inputs"] = {
            "drvs": {
                f"{STORE}/{'e' * 32}-bash.drv": {
                    "outputs": ["out"],
                    "dynamicOutputs": {},
                },
            },
            "srcs": [f"{STORE}/{'f' * 32}-source.sh"],
        }
        doc = {"version": 4, "derivations": {drv_path(): drv}}
        path = self.write_json("new/valid.json", doc)
        proc = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        parsed = json.loads(proc.stdout)
        self.assertTrue(parsed["compatible"])
        self.assertEqual(parsed["findings"], [])

        bad = copy.deepcopy(drv)
        bad["inputs"]["drvs"] = {
            "/nix/store/" + "a" * 32 + "-foreign.drv": {
                "outputs": ["out"],
                "dynamicOutputs": {},
            },
        }
        path_bad = self.write_json(
            "new/foreign.json",
            {"version": 4, "derivations": {drv_path(): bad}},
        )
        proc_bad = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path_bad))
        self.assertEqual(proc_bad.returncode, 1, proc_bad.stdout)
        parsed_bad = json.loads(proc_bad.stdout)
        self.assertFalse(parsed_bad["compatible"])
        self.assertIn(
            "drv-input-store-mismatch",
            [f["code"] for f in parsed_bad["findings"]])

        # Claves desconocidas => fail-closed controlado (código 2).
        bad_input_key = copy.deepcopy(drv)
        bad_input_key["inputs"]["bogus"] = {}
        bad_drv_key = make_drv()
        bad_drv_key["bogus"] = 1
        bad_drv_value_key = copy.deepcopy(drv)
        ekey = f"{STORE}/{'e' * 32}-bash.drv"
        bad_drv_value_key["inputs"]["drvs"][ekey]["bogus"] = []
        cases = [
            ("inputs-key", {"version": 4, "derivations": {
                drv_path(): bad_input_key}}),
            ("drv-key", {"version": 4, "derivations": {
                drv_path(): bad_drv_key}}),
            ("drv-value-key", {"version": 4, "derivations": {
                drv_path(): bad_drv_value_key}}),
            ("doc-key", {
                "version": 4,
                "derivations": {drv_path(): drv},
                "bogus": 1,
            }),
        ]
        for name, payload in cases:
            with self.subTest(case=name):
                path_case = self.write_json(f"new/{name}.json", payload)
                proc_case = self.run_cli(
                    "derivations", "--json", "--arch", "x86_64",
                    str(path_case))
                self.assertEqual(proc_case.returncode, 2, proc_case.stdout)
                self.assertFalse(
                    json.loads(proc_case.stdout)["compatible"])
                self.assertIn("error", json.loads(proc_case.stdout))

    def test_drvpath_vacio_o_invalido_rechazado(self):
        path_empty = self.write_json(
            "drv/empty-drvpath.json", make_drv(drvPath=""))
        proc_empty = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path_empty))
        self.assertEqual(proc_empty.returncode, 2, proc_empty.stdout)
        doc_empty = json.loads(proc_empty.stdout)
        self.assertFalse(doc_empty["compatible"])
        self.assertIn("drvPath", doc_empty["error"])
        self.assertNotIn("Traceback", proc_empty.stderr)

        path_map = self.write_json(
            "drv/empty-map-drvpath.json",
            {drv_path(): make_drv(drvPath="")},
        )
        proc_map = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path_map))
        self.assertEqual(proc_map.returncode, 2, proc_map.stdout)
        self.assertFalse(json.loads(proc_map.stdout)["compatible"])

        path_bad = self.write_json(
            "drv/bad-drvpath.json", make_drv(drvPath=f"{STORE}/.."))
        proc_bad = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path_bad))
        self.assertEqual(proc_bad.returncode, 1, proc_bad.stdout)
        doc_bad = json.loads(proc_bad.stdout)
        self.assertFalse(doc_bad["compatible"])
        self.assertIn(
            "drv-path-store-mismatch",
            [f["code"] for f in doc_bad["findings"]])

    # -- store paths --------------------------------------------------------

    def make_root(self, name):
        root = self.tmp / name
        root.mkdir()
        return root

    def test_store_path_bionic_aceptado(self):
        root_elf = self.make_root("bionic-elf")
        write_file(root_elf, "bin/tool", build_elf(
            machine=62,
            interp="/system/bin/linker64",
            needed=("libc.so", "libm.so", "libdl.so", "liblog.so",
                    "libandroid.so"),
        ))
        root_script = self.make_root("bionic-script")
        write_file(root_script, "bin/hello",
                   "#!/system/bin/sh\necho hola\n")
        proc = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(root_elf),
            "--store-path", str(root_script),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["mode"], "store-paths")
        self.assertTrue(doc["compatible"])
        self.assertEqual(doc["summary"]["total"], 2)
        self.assertEqual(doc["summary"]["compatible"], 2)
        self.assertEqual(doc["findings"], [])
        for entry in doc["entries"]:
            self.assertEqual(entry["kind"], "store-path")
            self.assertEqual(entry["class"], "autonomous")
            self.assertTrue(entry["compatible"])
        self.assertEqual(doc["entries"][0]["architectures"], ["x86_64"])

    def test_store_path_glibc_rechazado(self):
        root = self.make_root("glibc-root")
        write_file(root, "bin/tool", build_elf(
            machine=62,
            interp="/lib64/ld-linux-x86-64.so.2",
            needed=("libc.so.6", "libm.so.6"),
        ))
        proc = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(root))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        codes = [f["code"] for f in doc["findings"]]
        self.assertIn("store-path-class-unsupported", codes)
        self.assertIn("store-path-glibc-interp", codes)
        self.assertIn("store-path-glibc-needed", codes)

    def test_store_path_glibc_en_store_dir_nix_rechazado(self):
        # Aunque se configure --store-dir /nix/store, un binario glibc con
        # PT_INTERP en el store no puede pasar como autónomo Bionic.
        glibc_store = "/nix/store/" + "a" * 32 + "-glibc"
        root = self.make_root("glibc-store-loophole")
        write_file(root, "bin/tool", build_elf(
            machine=62,
            interp=f"{glibc_store}/lib/ld-linux-x86-64.so.2",
            needed=("libc.so.6",),
            runpath=f"{glibc_store}/lib",
        ))
        proc = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-dir", "/nix/store",
            "--store-path", str(root))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        codes = [f["code"] for f in doc["findings"]]
        self.assertIn("store-path-glibc-interp", codes)
        self.assertIn("store-path-glibc-needed", codes)

    def test_store_path_adaptable_requiere_flag(self):
        root = self.make_root("adaptable-root")
        write_file(root, "bin/tool", build_elf(
            machine=62,
            interp="/system/bin/linker64",
            needed=("libc.so", "libfoo.so.1"),
            runpath=f"{PREFIX}/lib",
        ))
        proc = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(root))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["compatible"])
        self.assertEqual(doc["entries"][0]["class"], "path-adaptable")
        codes = [f["code"] for f in doc["findings"]]
        self.assertIn("store-path-class-unsupported", codes)
        self.assertIn("classifier-elf-runpath-prefix", codes)

        proc_ok = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--allow-adaptable", "--store-path", str(root))
        self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
        doc_ok = json.loads(proc_ok.stdout)
        self.assertTrue(doc_ok["compatible"])
        self.assertTrue(doc_ok["allowAdaptable"])
        self.assertEqual(doc_ok["entries"][0]["class"], "path-adaptable")
        self.assertTrue(doc_ok["entries"][0]["compatible"])
        codes_ok = [f["code"] for f in doc_ok["findings"]]
        self.assertIn("store-path-adaptable-allowed", codes_ok)
        self.assertTrue(all(
            f["severity"] == "warning" for f in doc_ok["findings"]))
        self.assertEqual(doc_ok["summary"]["warnings"], len(doc_ok["findings"]))

    def test_store_path_wrapper_no_reconocible_y_arch_rechazados(self):
        wrapper = self.make_root("wrapper-root")
        write_file(wrapper, "bin/tool", "#!/usr/bin/env python3\nprint(1)\n")
        proc = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(wrapper))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["entries"][0]["class"], "wrapper")
        self.assertIn(
            "store-path-class-unsupported",
            [f["code"] for f in doc["findings"]])

        empty = self.make_root("empty-root")
        proc_empty = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(empty))
        self.assertEqual(proc_empty.returncode, 1, proc_empty.stderr)
        doc_empty = json.loads(proc_empty.stdout)
        self.assertIn(
            "store-path-unrecognized",
            [f["code"] for f in doc_empty["findings"]])

        data_only = self.make_root("data-only-root")
        write_file(data_only, "share/data.txt", "solo datos\n")
        proc_data = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(data_only))
        self.assertEqual(proc_data.returncode, 1, proc_data.stderr)
        self.assertIn(
            "store-path-unrecognized",
            [f["code"] for f in json.loads(proc_data.stdout)["findings"]])

        arm = self.make_root("arm-root")
        write_file(arm, "bin/tool", build_elf(
            machine=183,
            interp="/system/bin/linker64",
            needed=("libc.so",),
        ))
        proc_arch = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(arm))
        self.assertEqual(proc_arch.returncode, 1, proc_arch.stderr)
        self.assertIn(
            "store-path-arch-mismatch",
            [f["code"] for f in json.loads(proc_arch.stdout)["findings"]])
        # Con la arquitectura correcta sí es compatible.
        proc_arm_ok = self.run_cli(
            "store-paths", "--json", "--arch", "aarch64",
            "--store-path", str(arm))
        self.assertEqual(proc_arm_ok.returncode, 0, proc_arm_ok.stderr)
        self.assertTrue(json.loads(proc_arm_ok.stdout)["compatible"])

    def test_store_path_errores_de_uso_o_entrada(self):
        proc_missing = self.run_cli(
            "store-paths", "--json",
            "--store-path", str(self.tmp / "no-existe"))
        self.assertEqual(proc_missing.returncode, 2)
        self.assertFalse(json.loads(proc_missing.stdout)["compatible"])

        regular = self.tmp / "archivo"
        regular.write_text("x", encoding="utf-8")
        proc_file = self.run_cli(
            "store-paths", "--json", "--store-path", str(regular))
        self.assertEqual(proc_file.returncode, 2)
        self.assertFalse(json.loads(proc_file.stdout)["compatible"])

        if os.geteuid() != 0:
            unreadable = self.make_root("sin-permiso")
            write_file(unreadable, "bin/tool", "#!/system/bin/sh\n")
            os.chmod(unreadable, 0)
            try:
                proc_perm = self.run_cli(
                    "store-paths", "--json", "--store-path", str(unreadable))
            finally:
                os.chmod(unreadable, 0o755)
            self.assertEqual(proc_perm.returncode, 2)
            self.assertFalse(json.loads(proc_perm.stdout)["compatible"])

    # -- determinismo -------------------------------------------------------

    def test_determinismo_byte_a_byte(self):
        path = self.write_json(
            "drv/det.json",
            {
                drv_path("z"): make_drv(
                    system="x86_64-linux",
                    builder="/bin/bash",
                    args=["-e", "/nix/store/" + "a" * 32 + "-foreign/x"],
                ),
                drv_path("a"): make_drv(name="a"),
            },
        )
        p1 = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        p2 = self.run_cli(
            "derivations", "--json", "--arch", "x86_64", str(path))
        self.assertEqual(p1.returncode, p2.returncode, p1.stderr)
        self.assertEqual(p1.stdout, p2.stdout)
        doc = json.loads(p1.stdout)

        def finding_key(f):
            rank = {"error": 0, "warning": 1, "info": 2}[f["severity"]]
            return (rank, f["code"], f["entry"], f["field"], f["detail"])

        self.assertEqual(doc["findings"],
                         sorted(doc["findings"], key=finding_key))
        self.assertEqual([e["id"] for e in doc["entries"]],
                         sorted(e["id"] for e in doc["entries"]))

        out = self.tmp / "out" / "result.json"
        p3 = self.run_cli(
            "derivations", "--json", "--arch", "x86_64",
            "--out", str(out), str(path))
        self.assertEqual(p3.returncode, p1.returncode)
        self.assertEqual(out.read_text(encoding="utf-8"), p3.stdout)

        root_a = self.make_root("bionic-a")
        write_file(root_a, "bin/tool", build_elf(
            machine=62, interp="/system/bin/linker64",
            needed=("libc.so",)))
        root_b = self.make_root("bionic-b")
        write_file(root_b, "bin/tool", build_elf(
            machine=62, interp="/system/bin/linker64",
            needed=("libc.so",)))
        s1 = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(root_b), "--store-path", str(root_a))
        s2 = self.run_cli(
            "store-paths", "--json", "--arch", "x86_64",
            "--store-path", str(root_a), "--store-path", str(root_b))
        self.assertEqual(s1.returncode, 0, s1.stderr)
        self.assertEqual(s1.stdout, s2.stdout)


if __name__ == "__main__":
    unittest.main()
