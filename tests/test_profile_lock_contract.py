#!/usr/bin/env python3
"""Contrato de locks compatible con PathLocks de Nix 2.36.

Nix considera vigente un lock solo si el fichero abierto/con flock tiene
size 0; al soltar, desenlaza el path y escribe 'd' en el inodo viejo. Los
scripts de shell de termux-nix no deben escribir PIDs ni contenido en
<profile>.lock, deben verificar el inodo tras adquirir flock y recuperar
ficheros contaminados por versiones anteriores solo manteniendo el flock.
"""
import fcntl
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMUX_NIX = ROOT / "scripts" / "termux-nix"


class ProfileLockContractTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "usr"
        self.nix_root = self.prefix / "nix"
        self.state = self.nix_root / "var" / "lib" / "termux-nix"
        self.profiles = self.nix_root / "var" / "nix" / "profiles"
        self.profile = self.profiles / "default"
        self.profile_lock = Path(str(self.profile) + ".lock")
        for d in (self.prefix / "bin", self.state, self.profiles,
                  self.nix_root / "etc"):
            d.mkdir(parents=True, exist_ok=True)
        self.lib = self.base / "termux-nix-lib.sh"
        text = TERMUX_NIX.read_text(encoding="utf-8")
        cut = text.index("\nmain() {")
        self.lib.write_text(text[:cut] + "\n", encoding="utf-8")
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "NIX_ROOT": str(self.nix_root),
            "HOME": str(self.base / "home"),
            "TERMUX_NIX_BOOTSTRAP_LOCK_TIMEOUT": "5",
        }
        (self.base / "home").mkdir()

    def run_lib(self, body, timeout=20, env=None):
        return subprocess.run(
            ["bash", "-c", f"source '{self.lib}'\n{body}"],
            env=env or self.env, capture_output=True, text=True,
            timeout=timeout, check=False)

    def lock_free(self):
        return subprocess.run(
            ["flock", "-n", str(self.profile_lock), "-c", "true"],
            capture_output=True).returncode == 0

    def test_lock_flags_bind_to_verified_profile_path(self):
        r = self.run_lib(
            'lock_acquire\n'
            'printf "%s|%s|%s|%s|%s\\n" '
            '"${TERMUX_NIX_PROFILE_LOCKED:-}" '
            '"${TERMUX_NIX_PROFILE_LOCKED_PATH:-}" '
            '"${TERMUX_NIX_PROFILE_LOCKED_FD:-}" '
            '"${TERMUX_NIX_BOOTSTRAP_LOCKED:-}" '
            '"${TERMUX_NIX_BOOTSTRAP_LOCKED_FD:-}"\n'
            'lock_release\n'
            'printf "%s|%s|%s\\n" "${TERMUX_NIX_PROFILE_LOCKED:-unset}" '
            '"${TERMUX_NIX_PROFILE_LOCKED_PATH:-unset}" '
            '"${TERMUX_NIX_PROFILE_LOCKED_FD:-unset}"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            f"1|{self.profile}|8|1|7", "unset|unset|unset"])

    def test_inherited_bootstrap_flag_requires_verified_fd(self):
        env = {**self.env, "TERMUX_NIX_BOOTSTRAP_LOCKED": "1"}
        r = self.run_lib(
            'lock_acquire\n'
            'echo ACQUIRED\n', env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("heredado inválido", r.stderr)
        self.assertNotIn("ACQUIRED", r.stdout)

    def test_inherited_bootstrap_fd_is_verified_and_reused(self):
        ext = self.prefix.parent / f".{self.prefix.name}.bootstrap.lock"
        ext.touch()
        cmd = (
            f'exec 7>>"{ext}"\n'
            'flock 7\n'
            'export TERMUX_NIX_BOOTSTRAP_LOCKED=1 '
            'TERMUX_NIX_BOOTSTRAP_LOCKED_FD=7\n'
            f'source "{self.lib}"\n'
            'lock_acquire\n'
            'printf "%s|%s\\n" "${TERMUX_NIX_BOOTSTRAP_LOCKED_FD:-}" '
            '"${TERMUX_NIX_PROFILE_LOCKED_FD:-}"\n'
            'lock_release\n')
        r = subprocess.run(["bash", "-c", cmd], env=self.env,
                            capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "7|8")
        self.assertTrue(self.lock_free())
        self.assertEqual(self.profile_lock.stat().st_size, 0)

    def test_lock_file_empty_when_held_and_released_by_sigkill(self):
        proc = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\necho READY\nsleep 30"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(), "READY")
            self.assertTrue(self.profile_lock.exists())
            self.assertEqual(self.profile_lock.stat().st_size, 0,
                             "el lock de perfil no debe contener PID ni texto")
            self.assertFalse(self.lock_free(), "el lock debe estar retenido")
            proc.kill()
            proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        # El kernel libera el flock al morir el proceso; sin limpieza manual.
        self.assertTrue(self.lock_free())
        self.assertEqual(self.profile_lock.stat().st_size, 0)

    def test_contaminated_lock_recovered_with_flock_held(self):
        self.profile_lock.write_text("12345\n")
        r = self.run_lib(
            'lock_acquire\n'
            'stat -c %s "$PROFILE.lock"\n'
            'lock_release\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "0")
        self.assertIn("contaminado recuperado", r.stderr)
        self.assertEqual(self.profile_lock.stat().st_size, 0)
        self.assertTrue(self.lock_free())

    def test_concurrent_acquisition_serializes_and_recovers(self):
        # A sujeta el lock; B espera. A contamina el fichero mientras lo
        # sujeta; al liberar, B adquiere, trunca con el flock ya obtenido y
        # entra en su sección crítica sin solaparse con A.
        a = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             f"printf '424242\\n' > '{self.profile_lock}'\n"
             "echo A_START\nsleep 1.5\necho A_END\nlock_release"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        time.sleep(0.3)
        b = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             "echo B_START\n"
             'stat -c %s "$PROFILE.lock"\n'
             "lock_release"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        a_out, a_err = a.communicate(timeout=15)
        b_out, b_err = b.communicate(timeout=15)
        self.assertEqual(a.returncode, 0, a_err)
        self.assertEqual(b.returncode, 0, b_err)
        self.assertIn("A_START", a_out)
        self.assertIn("A_END", a_out)
        self.assertIn("B_START", b_out)
        # B no pudo entrar antes de que A terminase: verificamos el orden
        # temporal con marcas en fichero.
        marker = self.base / "order.log"
        a2 = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             f"echo A >> '{marker}'\nsleep 1.0\n"
             f"echo A_END >> '{marker}'\nlock_release"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        time.sleep(0.2)
        b2 = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             f"echo B >> '{marker}'\nlock_release"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        a2.communicate(timeout=15)
        b2.communicate(timeout=15)
        self.assertEqual(marker.read_text().splitlines(),
                         ["A", "A_END", "B"])
        self.assertEqual(self.profile_lock.stat().st_size, 0)

    def test_stale_inode_waits_for_current_owner(self):
        old_fd = os.open(self.profile_lock,
                          os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(old_fd, fcntl.LOCK_EX)
        proc = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             "echo ACQUIRED\nlock_release"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        time.sleep(0.3)
        self.profile_lock.unlink()
        new_fd = os.open(self.profile_lock,
                          os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(new_fd, fcntl.LOCK_EX)
        os.close(old_fd)
        time.sleep(0.8)
        self.assertIsNone(proc.poll(),
                           "no debe aceptar el inodo viejo desenlazado")
        os.close(new_fd)
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(out.strip(), "ACQUIRED")
        self.assertEqual(self.profile_lock.stat().st_size, 0)

    def test_subprocess_inherits_lock_until_exit(self):
        # Documenta la semántica: el flock se hereda por el hijo (fd 8) y
        # mantiene la exclusión mientras el hijo viva, incluso si el padre que
        # adquirió el lock sale. El lock se libera al terminar el último.
        proc = subprocess.Popen(
            ["bash", "-c",
             f"source '{self.lib}'\nlock_acquire\n"
             "bash -c 'sleep 2' >/dev/null 2>&1 &\n"
             "echo PARENT_EXIT\n"
             "exit 0\n"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn("PARENT_EXIT", out)
        self.assertFalse(self.lock_free(),
                         "el hijo debe conservar el flock heredado")
        time.sleep(2.5)
        self.assertTrue(self.lock_free(),
                        "el flock debe liberarse al terminar el hijo sin "
                        "limpieza manual")
        self.assertEqual(self.profile_lock.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
