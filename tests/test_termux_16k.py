#!/usr/bin/env python3
"""Tests estáticos y de fixtures sintéticos para la APK Termux de 16 KiB.

No ejecuta gradle ni builds Android: valida el commit pineado del workflow,
la sintaxis bash, la verificación offline de ELF/bootstrap/zipalign con
fixtures sintéticos y que el default del workflow (release/4k) no cambie.
"""
import hashlib
import io
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "android-emulator.yml"
BUILD_SCRIPT = ROOT / "ci" / "build-termux-16k-apk.sh"
VERIFY_SCRIPT = ROOT / "ci" / "verify-apk-16k.sh"
PINNED_COMMIT = "e2b18af452cd4a67e349e85a2de74b226613717b"


def make_elf(align, extra=b"", machine=62, offset=0, vaddr=0):
    """ELF64 little-endian mínimo con un PT_LOAD de p_align=align."""
    total = 64 + 56 + len(extra)
    e_ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        e_ident, 3, machine, 1, 0, 64, 0, 0,
        64, 56, 1, 0, 0, 0,
    )
    phdr = struct.pack(
        "<IIQQQQQQ", 1, 5, offset, vaddr, 0, total, total, align)
    return header + phdr + extra


def make_zip_blob(payload=b"bootstrap sintetico 16k\n"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SYMLINKS.txt", "bin/bash link\n")
        zf.writestr("bin/bash", payload)
    return buf.getvalue()


def make_apk(path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


class Termux16kStaticTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text(encoding="utf-8")
        self.build = BUILD_SCRIPT.read_text(encoding="utf-8")
        self.verify = VERIFY_SCRIPT.read_text(encoding="utf-8")

    def test_commit_pineado_sha40_en_workflow_y_script(self):
        self.assertRegex(PINNED_COMMIT, r"^[0-9a-f]{40}$")
        m = re.search(
            r"termux_app_commit:\n(?:.*\n){0,6}?\s*default: '([0-9a-f]{40})'",
            self.workflow,
        )
        self.assertIsNotNone(m, "falta default SHA40 en input termux_app_commit")
        self.assertEqual(m.group(1), PINNED_COMMIT)
        self.assertIn(f"PINNED_COMMIT=\"{PINNED_COMMIT}\"", self.build)
        self.assertIn(f"inputs.termux_app_commit || '{PINNED_COMMIT}'",
                      self.workflow)
        self.assertIn("grep -Eq '^[0-9a-f]{40}$'", self.build)
        self.assertIn("grep -Eq '^[0-9a-f]{40}$'", self.workflow)

    def test_build_script_no_usa_master_dinamico_y_es_ci_only(self):
        for forbidden in ("archive/master", "refs/heads/master",
                          "termux-app.git", "origin/master"):
            self.assertNotIn(forbidden, self.build)
            self.assertNotIn(forbidden, self.workflow)
        self.assertIn("$TERMUX_APP_REPO/archive/$TERMUX_APP_COMMIT.tar.gz",
                      self.build)
        self.assertIn('if [ "${CI:-}" != "true" ]', self.build)
        self.assertIn("TERMUX_16K_ALLOW_LOCAL", self.build)
        for needed in ("sdkmanager", "ndk;$NDK_VERSION",
                       'NDK_VERSION="29.0.14206865"',
                       'COMPILE_SDK="36"', ":app:assembleDebug",
                       "sha256sum", "APK_VERSION=", "APK_SHA256=",
                       "termux-master"):
            self.assertIn(needed, self.build)
        self.assertNotRegex(self.build, r"(?i)(gh_token|github_token|secret)")

    def test_verify_script_estatico(self):
        for needed in ("libtermux-bootstrap.so", "2026.02.12-r1",
                       "0x4000", "PT_LOAD", "zipalign", '"-c", "-P", "16", "4"',
                       "REQUIRE_ZIPALIGN", "RESULTADO: FAILS=",
                       "BOOTSTRAP_CHECKSUMS_BY_VERSION", "is_power_of_two",
                       "no congruentes módulo",
                       "BOOTSTRAP_CHECKSUMS_BY_VERSION.get(EXPECTED_BOOTSTRAP_VERSION)",
                       '"2026.02.12-r1": {',
                       "b7fd0f2e3a4de534be3144f9f91acc768630fc463eaf134ab2e64c545e834f7a",
                       "ea2aeba8819e517db711f8c32369e89e7c52cee73e07930ff91185e1ab93f4f3"):
            self.assertIn(needed, self.verify)
        self.assertNotIn("VERIFY_APK_EXPECTED_BOOTSTRAP_VERSION", self.verify)
        self.assertNotIn("    EXPECTED_BOOTSTRAP_VERSION: {", self.verify)
        self.assertNotIn("def make_elf", self.verify)

    def test_bash_n_scripts(self):
        for script in (BUILD_SCRIPT, VERIFY_SCRIPT,
                       ROOT / "ci" / "termux-16k-extract.sh"):
            proc = subprocess.run(
                ["bash", "-n", str(script)],
                capture_output=True, text=True, cwd=ROOT,
            )
            self.assertEqual(proc.returncode, 0,
                             msg=f"{script}: {proc.stderr}")

    def test_workflow_soporta_ambos_sources_y_default_no_cambia(self):
        self.assertIn("termux_apk_source:", self.workflow)
        self.assertRegex(self.workflow, r"options: \[release, master\]")
        self.assertIn("default: release", self.workflow)
        self.assertIn("TERMUX_APK_SOURCE: ${{ inputs.termux_apk_source || 'release' }}",
                      self.workflow)
        self.assertIn("TERMUX_APK_VERSION: v0.118.3", self.workflow)
        self.assertIn("default: 4k", self.workflow)
        self.assertIn("default: '33'", self.workflow)
        # Construcción y verificación antes de instalar, solo para master.
        self.assertIn("ci/build-termux-16k-apk.sh", self.workflow)
        self.assertIn("ci/verify-apk-16k.sh", self.workflow)
        self.assertGreaterEqual(
            self.workflow.count("if: inputs.termux_apk_source == 'master'"), 2)
        build_idx = self.workflow.index("Build Termux master APK")
        verify_idx = self.workflow.index(
            "Verify Termux 16 KiB APK (ELF LOAD >= 16 KiB")
        install_idx = self.workflow.index(
            "Install Termux (debug APK, run-as allowed)")
        self.assertLess(build_idx, verify_idx)
        self.assertLess(verify_idx, install_idx)
        # Install usa la APK master verificada y exige source valido.
        install_block = self.workflow[install_idx:]
        self.assertIn("$RUNNER_TEMP/termux-master.apk", install_block)
        self.assertIn('if [ "$TERMUX_APK_SOURCE" = master ]', install_block)
        # Fallback B22 intacto solo para release: master falla con logcat.
        fail_idx = install_block.index("source=master no usa el fallback")
        exit_idx = install_block.index("exit 1", fail_idx)
        fallback_idx = install_block.index("ci/termux-16k-extract.sh")
        self.assertLess(fail_idx, exit_idx)
        self.assertLess(exit_idx, fallback_idx)
        self.assertIn("termux-16k-upstream.log", install_block)
        self.assertIn("SMOKE_LOCAL_ONLY=1", self.workflow)
        self.assertIn("TERMUX_MANUAL", self.workflow)

    def test_docs_y_bloquers_reflejan_implementacion_sin_pass_inventado(self):
        docs = (ROOT / "docs" / "ANDROID-VALIDATION.md").read_text(encoding="utf-8")
        blockers = (ROOT / "BLOCKERS.md").read_text(encoding="utf-8")
        for text in (docs, blockers):
            self.assertIn("termux_apk_source", text)
            self.assertIn("ci/build-termux-16k-apk.sh", text)
            self.assertIn("ci/verify-apk-16k.sh", text)
            self.assertIn(PINNED_COMMIT, text)
            self.assertIn("2026.02.12-r1", text)
        self.assertIn("pendiente", blockers.lower())


class VerifyApk16kFixtureTests(unittest.TestCase):
    def run_verify(self, apk, script=None, **extra):
        env = os.environ.copy()
        for key in ("VERIFY_APK_BOOTSTRAP_CHECKSUMS",
                    "VERIFY_APK_ZIPALIGN", "ZIPALIGN", "REQUIRE_ZIPALIGN"):
            env.pop(key, None)
        env["PATH"] = "/usr/bin:/bin"
        env["ANDROID_SDK_ROOT"] = "/nonexistent-android-sdk"
        env["ANDROID_HOME"] = "/nonexistent-android-sdk"
        env.update(extra)
        return subprocess.run(
            ["bash", str(script or VERIFY_SCRIPT), str(apk)],
            capture_output=True, text=True, cwd=ROOT, env=env,
        )

    def aligned_fixture(self, tmp, abi="x86_64", align=0x4000,
                        include_bootstrap=True, bootstrap_align=0x4000,
                        lib_offset=0, lib_vaddr=0):
        zip_blob = make_zip_blob()
        entries = {
            f"lib/{abi}/libfoo.so": make_elf(
                align, offset=lib_offset, vaddr=lib_vaddr)
        }
        sha = None
        if include_bootstrap:
            entries[f"lib/{abi}/libtermux-bootstrap.so"] = make_elf(
                bootstrap_align, extra=zip_blob)
            sha = hashlib.sha256(zip_blob).hexdigest()
        apk = Path(tmp) / f"fixture-{abi}-{align:x}-{lib_vaddr:x}.apk"
        make_apk(apk, entries)
        return apk, sha

    def test_rechaza_load_menor_de_16k(self):
        with tempfile.TemporaryDirectory() as tmp:
            # libfoo a 4 KiB debe fallar aunque el bootstrap sea correcto.
            apk, sha = self.aligned_fixture(
                tmp, align=0x1000, include_bootstrap=True)
            proc = self.run_verify(
                apk, VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}")
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("FAIL: lib/x86_64/libfoo.so", proc.stdout)
            self.assertIn("p_align=0x1000", proc.stdout)
            self.assertIn("PASS: bootstrap embebido x86_64 = 2026.02.12-r1",
                          proc.stdout)

    def test_rechaza_align_0x5000_no_potencia_de_dos(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp, align=0x5000)
            proc = self.run_verify(
                apk, VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}")
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("FAIL: lib/x86_64/libfoo.so", proc.stdout)
            self.assertIn("p_align=0x5000", proc.stdout)
            self.assertIn("no es potencia de 2", proc.stdout)
            self.assertNotIn("PASS: ELF LOAD", proc.stdout)

    def test_rechaza_congruencia_pvaddr_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(
                tmp, align=0x4000, lib_offset=0, lib_vaddr=0x100)
            proc = self.run_verify(
                apk, VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}")
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("FAIL: lib/x86_64/libfoo.so", proc.stdout)
            self.assertIn("no congruentes módulo p_align=0x4000", proc.stdout)
            self.assertNotIn("PASS: ELF LOAD", proc.stdout)

    def test_acepta_load_16k_bootstrap_y_skip_zipalign(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp)
            proc = self.run_verify(
                apk, VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}")
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("PASS: ELF LOAD >= 16 KiB en lib/x86_64", proc.stdout)
            self.assertIn("PASS: bootstrap embebido x86_64 = 2026.02.12-r1",
                          proc.stdout)
            self.assertIn("SKIP: zipalign no disponible", proc.stdout)
            self.assertIn("RESULTADO: FAILS=0", proc.stdout)
            self.assertNotIn("FAIL:", proc.stdout)

    def test_acepta_arm64_v8a(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp, abi="arm64-v8a")
            proc = self.run_verify(
                apk, VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"arm64-v8a:{sha}")
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("PASS: ELF LOAD >= 16 KiB en lib/arm64-v8a",
                          proc.stdout)
            self.assertIn("PASS: bootstrap embebido arm64-v8a = 2026.02.12-r1",
                          proc.stdout)

    def test_rechaza_bootstrap_incorrecto_sin_falso_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, _ = self.aligned_fixture(tmp, include_bootstrap=True)
            # Sin override: el zip sintético no es el bootstrap 2026.02.12-r1.
            proc = self.run_verify(apk)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("no coincide con 2026.02.12-r1", proc.stdout)
            self.assertNotIn("PASS: bootstrap", proc.stdout)

    def test_version_bootstrap_desconocida_falla_sin_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, _ = self.aligned_fixture(tmp)
            script_copy = Path(tmp) / "verify-apk-16k-unknown-version.sh"
            text = VERIFY_SCRIPT.read_text(encoding="utf-8")
            old = 'EXPECTED_BOOTSTRAP_VERSION = "2026.02.12-r1"'
            new = 'EXPECTED_BOOTSTRAP_VERSION = "2099.01.01-r0"'
            self.assertIn(old, text)
            script_copy.write_text(text.replace(old, new, 1), encoding="utf-8")
            script_copy.chmod(0o755)
            proc = self.run_verify(apk, script=script_copy)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn(
                "FAIL: sin checksums para bootstrap 2099.01.01-r0",
                proc.stdout,
            )
            self.assertIn("RESULTADO: FAILS=1", proc.stdout)
            self.assertNotIn("PASS:", proc.stdout)

    def test_rechaza_apk_sin_libtermux_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, _ = self.aligned_fixture(tmp, include_bootstrap=False)
            proc = self.run_verify(apk)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("falta lib/x86_64/libtermux-bootstrap.so", proc.stdout)
            self.assertNotIn("PASS: bootstrap", proc.stdout)

    def test_zipalign_se_invoca_con_c_p16_4(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp)
            fake = Path(tmp) / "zipalign"
            log = Path(tmp) / "zipalign.args"
            fake.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" > "$ZIPALIGN_LOG"\n'
                "exit 0\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            proc = self.run_verify(
                apk,
                VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}",
                VERIFY_APK_ZIPALIGN=str(fake),
                ZIPALIGN_LOG=str(log),
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("PASS: zipalign -c -P 16 4", proc.stdout)
            self.assertEqual(
                log.read_text(encoding="utf-8").strip(),
                f"-c -P 16 4 {apk}",
            )

    def test_zipalign_en_path_se_usa(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp)
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            fake = bindir / "zipalign"
            log = Path(tmp) / "zipalign-path.args"
            fake.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" > "$ZIPALIGN_LOG"\n'
                "exit 0\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            proc = self.run_verify(
                apk,
                VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}",
                PATH=f"{bindir}:/usr/bin:/bin",
                ZIPALIGN_LOG=str(log),
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("PASS: zipalign -c -P 16 4", proc.stdout)
            self.assertEqual(
                log.read_text(encoding="utf-8").strip(),
                f"-c -P 16 4 {apk}",
            )

    def test_zipalign_requerido_ausente_falla(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp)
            proc = self.run_verify(
                apk,
                VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}",
                REQUIRE_ZIPALIGN="1",
            )
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("FAIL: zipalign no disponible y REQUIRE_ZIPALIGN=1",
                          proc.stdout)

    def test_zipalign_que_falla_hace_fallar_la_verificacion(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, sha = self.aligned_fixture(tmp)
            fake = Path(tmp) / "zipalign"
            fake.write_text("#!/bin/sh\necho 'bad alignment' >&2\nexit 1\n",
                            encoding="utf-8")
            fake.chmod(0o755)
            proc = self.run_verify(
                apk,
                VERIFY_APK_BOOTSTRAP_CHECKSUMS=f"x86_64:{sha}",
                VERIFY_APK_ZIPALIGN=str(fake),
            )
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("zipalign -c -P 16 4 falló", proc.stdout)


if __name__ == "__main__":
    unittest.main()
