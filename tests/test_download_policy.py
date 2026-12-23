#!/usr/bin/env python3
"""Política de descargas de termux-nix (M22 rc3).

Verifica que:
  - pkg/nix profile/hook no imponen connect-timeout/stalled-download-timeout
    por CLI (respetan NIX_CONFIG, nix.conf y preferencias del usuario);
  - ensure_flake_conf solo añade defaults (60/300/5/0) cuando faltan;
  - los fallos se clasifican (conexión, transferencia detenida, HTTP,
    disponibilidad temporal, firma criptográfica);
  - una descarga lenta pero válida no invalida la transacción y un fallo de
    descarga revierte el perfil sin perder la generación anterior.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"
HOOK = ROOT / "scripts" / "termux-nix-profile-hook"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m13_profile as t13  # noqa: E402

WRAPPER = r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
real = os.environ["FAKE_NIX_REAL"]
root = Path(os.environ["FAKE_NIX_ROOT"])
scenario = os.environ.get("FAKE_NIX_SCENARIO", "ok")
args = sys.argv[1:]
with (root / "policy-log.jsonl").open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({
        "argv": args,
        "nix_config": os.environ.get("NIX_CONFIG", ""),
    }, sort_keys=True) + "\n")
if scenario == "slow-ok":
    time.sleep(0.15)
if scenario == "timeout-fail" and "add" in args and "profile" in args:
    print("error: unable to download 'https://example.invalid/nar.xz': "
          "Timeout was reached (28) Operation timed out after 10049 "
          "milliseconds with 0 bytes received", file=sys.stderr)
    sys.exit(1)
if scenario == "signature-fail" and "add" in args and "profile" in args:
    print("error: NAR hash mismatch / signature verification failed for "
          "path", file=sys.stderr)
    sys.exit(1)
os.execv(real, [real] + args)
'''


class DownloadPolicyTests(unittest.TestCase):
    def _lib(self):
        src = SCRIPT.read_text(encoding="utf-8").rsplit('\nmain "$@"', 1)[0]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "lib.sh"
        path.write_text(src, encoding="utf-8")
        return path, Path(tmp.name)

    def _bash_lib(self, lib, body, extra_env=None):
        env = {**os.environ, "PREFIX": str(lib.parent / "usr"),
               "NIX_ROOT": str(lib.parent / "usr" / "nix"),
               "HOME": str(lib.parent / "home")}
        if extra_env:
            env.update(extra_env)
        return subprocess.run(["bash", "-c", f'source "$1"; shift; {body}',
                               "_", str(lib)],
                              capture_output=True, text=True, env=env)

    def test_sin_overrides_cli_de_timeouts_en_gestor_y_hook(self):
        manager = SCRIPT.read_text()
        hook = HOOK.read_text()
        for text, name in ((manager, "termux-nix"), (hook, "profile-hook")):
            self.assertNotIn("--option stalled-download-timeout", text, name)
            self.assertNotIn("--option connect-timeout", text, name)
            self.assertNotIn("--option filetransfer-retry-attempts", text, name)
            self.assertNotIn("--option narinfo-cache-negative-ttl", text, name)
        self.assertIn("nix_failure_classify", manager)
        self.assertIn("nix_tool_diag", manager)
        self.assertIn("NIX_PROFILE_DL_OPTS=()", manager)
        # El hook usa la configuración de NIX_CONF_DIR/nix.conf.
        self.assertIn("NIX_CONF_DIR", hook)

    def test_defaults_config_solo_si_faltan_y_respeta_existentes(self):
        lib, _ = self._lib()
        base = lib.parent
        conf = base / "usr" / "nix" / "etc"
        sysc = base / "usr" / "etc" / "nix"
        conf.mkdir(parents=True)
        sysc.mkdir(parents=True)
        (conf / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n"
            "substituters = https://example.invalid/cache\n")
        (sysc / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n"
            "substituters = https://example.invalid/cache\n")
        r = self._bash_lib(lib, "ensure_flake_conf")
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in (conf / "nix.conf", sysc / "nix.conf"):
            text = path.read_text()
            for line in ("connect-timeout = 60",
                         "stalled-download-timeout = 300",
                         "filetransfer-retry-attempts = 5",
                         "narinfo-cache-negative-ttl = 0"):
                self.assertIn(line, text, f"{path}: {line}")
        # Preferencias explícitas existentes se conservan (no se pisan).
        (conf / "nix.conf").write_text(
            "connect-timeout = 17\nstalled-download-timeout = 123\n"
            "filetransfer-retry-attempts = 2\nnarinfo-cache-negative-ttl = 45\n")
        (sysc / "nix.conf").write_text(
            "connect-timeout = 17\nstalled-download-timeout = 123\n"
            "filetransfer-retry-attempts = 2\nnarinfo-cache-negative-ttl = 45\n"
            "http2 = false\nhttp-connections = 2\n")
        r2 = self._bash_lib(lib, "ensure_flake_conf")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        text = (sysc / "nix.conf").read_text()
        self.assertIn("connect-timeout = 17", text)
        self.assertIn("stalled-download-timeout = 123", text)
        self.assertIn("filetransfer-retry-attempts = 2", text)
        self.assertIn("narinfo-cache-negative-ttl = 45", text)
        self.assertNotIn("connect-timeout = 60", text)

    def test_clasificacion_de_fallos(self):
        lib, root = self._lib()
        logs = {
            "signature": "error: path 'x' is not valid: signature verification failed\n",
            "connection": "error: unable to download 'https://x': Could not resolve host: x\n",
            "stalled-download": "error: unable to download 'https://x': Operation timed out after 10049 milliseconds with 0 bytes received\n",
            "connection-timeout": "error: unable to download 'https://x': Connection timed out after 20000 milliseconds\n",
            "dns-temp": "error: unable to download 'https://x': Temporary failure in name resolution\n",
            "http": "error: unable to download 'https://x': HTTP error 404\n",
            "temporary-unavailable": "error: unable to download 'https://x': HTTP error 503\n",
            "unknown": "error: something odd happened\n",
        }
        for want, text in logs.items():
            f = root / f"{want}.log"
            f.write_text(text)
            expected = ("connection" if want in ("connection-timeout", "dns-temp")
                        else want)
            r = subprocess.run(["bash", "-c",
                                'source "$1"; nix_failure_classify "$2"',
                                "_", str(lib), str(f)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), expected, text)


class SlowDownloadTransactionTests(t13.ModernBase):
    def setUp(self):
        super().setUp()
        real = self.nix.with_name("nix-real")
        self.nix.rename(real)
        self.nix.write_text(WRAPPER)
        self.nix.chmod(0o755)
        self.env["FAKE_NIX_REAL"] = str(real)
        self.env["NIX_CONFIG"] = (
            "connect-timeout = 7\nstalled-download-timeout = 9\n"
            "filetransfer-retry-attempts = 2")
        self.hello, _dep = self.install_base_hello()
        self.second = self.add_pkg("second", "1.0-1",
                                   "c" * 32 + "-termux-second-1.0-1-x86_64")
        self.set_catalog([("hello", "2.12.3-1", self.hello),
                          ("second", "1.0-1", self.second)])
        self.set_flake_map([("hello", "2.12.3-1", self.hello),
                            ("second", "1.0-1", self.second)])
        self.set_closure({str(self.hello): [], str(self.second): []})

    def _policy_log(self):
        path = self.fake_root / "policy-log.jsonl"
        if not path.is_file():
            return []
        return [json.loads(l) for l in path.read_text().splitlines() if l]

    def test_descarga_lenta_valida_respeta_config_y_no_invalida_tx(self):
        self.env["FAKE_NIX_SCENARIO"] = "slow-ok"
        r = self.run_pkg("install", "hello")
        self.assertEqual(r.returncode, 0, r.stderr)
        entries = self._policy_log()
        self.assertTrue(entries)
        for e in entries:
            self.assertEqual(e["nix_config"], self.env["NIX_CONFIG"])
            flat = " ".join(e["argv"])
            self.assertNotIn("--option connect-timeout", flat)
            self.assertNotIn("--option stalled-download-timeout", flat)
            self.assertNotIn("--option filetransfer-retry-attempts", flat)
        self.assertEqual(len(self.profile_json()["elements"]), 1)
        self.assertTrue((self.store / "fakegen-2").is_dir())

    def test_fallo_timeout_revierte_y_clasifica(self):
        self.env["FAKE_NIX_SCENARIO"] = "slow-ok"
        self.run_pkg("install", "hello")
        before = os.readlink(self.profile)
        self.env["FAKE_NIX_SCENARIO"] = "timeout-fail"
        r = self.run_pkg("install", "second", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("[stalled-download]", r.stderr)
        self.assertEqual(os.readlink(self.profile), before)
        self.assertEqual(len(self.profile_json()["elements"]), 1)

    def test_fallo_firma_rechazado_sin_convertir_en_exito(self):
        self.env["FAKE_NIX_SCENARIO"] = "signature-fail"
        r = self.run_pkg("install", "hello", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("[signature]", r.stderr)
        self.assertIn("rechazo criptográfico", r.stderr)
        self.assertEqual(self.profile_json()["elements"], {})


if __name__ == "__main__":
    unittest.main()
