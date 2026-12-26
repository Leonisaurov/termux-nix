#!/usr/bin/env python3
"""Integridad de la caché derivada y serialización de activaciones (Sprint 4).

Regresiones deterministas para:
- metadata con directorios omitidos que no puede suprimir la reparación;
- índice/conteo truncados que obligan a reconciliación completa;
- lock de activación: rechazo con timeout y espera serializada sin mutar.
"""
import fcntl
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_activation_fault_recovery import Fixture, ENGINE


class CacheIntegrityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=os.environ.get(
            "TMPDIR", "/tmp"))
        self.fx = Fixture(self._tmp.name, self)

    def tearDown(self):
        self._tmp.cleanup()

    def test_omitted_dir_metadata_does_not_suppress_repair(self):
        fx = self.fx
        pkg = fx.make_pkg("a" * 32 + "-p-a",
                          {"bin/tool": "a\n", "etc/conf": "c\n"})
        gen = fx.make_gen("aaa-gen", [pkg])
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        external = fx.root / "external-tool"
        external.write_text("EXT\n")
        os.unlink(fx.prefix / "bin" / "tool")
        os.symlink(external, fx.prefix / "bin" / "tool")

        meta_path = fx.cache / "meta.json"
        meta = json.loads(meta_path.read_text())
        meta["dirs"].pop(str(fx.prefix / "bin"))
        meta_path.write_text(json.dumps(meta, sort_keys=True))

        # El metadata manipulado no valida: el camino completo repara el
        # enlace gestionado y reconstruye la caché.
        fx.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(fx.prefix / "bin" / "tool"),
                         str(os.path.realpath(gen / "bin" / "tool")))
        fx.assert_cache_consistent(gen)

    def test_valid_cache_does_not_skip_pending_m21_migration_marker(self):
        fx = self.fx
        pkg = fx.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a\n"})
        gen = fx.make_gen("aaa-gen", [pkg])
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        marker = fx.root / "maintenance.migrated"
        self.assertTrue(marker.is_file())
        marker.unlink()
        fx.run_engine(gen, "--upgrade-from", str(gen))
        self.assertTrue(marker.is_file(),
                        "el no-op cacheado no puede saltarse la migración M21")
        fx.assert_cache_consistent(gen)

    def test_pending_row_with_empty_version_is_retried_not_dropped(self):
        import hashlib
        fx = self.fx
        flag = fx.prefix / "retry.flag"
        body = ("#!/bin/sh\n# py3compile\n"
                ': > "$PREFIX/retry.flag"\n')
        pkg = fx.make_pkg("a" * 32 + "-p-pending", {"bin/tool": "a\n"},
                          scripts={"postinst": body})
        gen = fx.make_gen("aaa-gen", [pkg])
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        flag.unlink()
        script = pkg / "nix-support/control/postinst"
        sha = hashlib.sha256(script.read_bytes()).hexdigest()
        pending = fx.root / "maintenance-pending.tsv"
        pending.write_text(
            "pkg\tpackage_dir\tscript\tphase\tversion\tsha256\n"
            f"{pkg.name}\t{pkg}\tpostinst\tconfigure\t\t{sha}\n")
        fx.run_engine(gen, "--upgrade-from", str(gen))
        self.assertTrue(flag.is_file(),
                        "versión vacía no puede desplazar el sha ni descartar el pendiente")
        rows = pending.read_text().splitlines() if pending.exists() else []
        self.assertEqual(rows, ["pkg\tpackage_dir\tscript\tphase\tversion\tsha256"])
        fx.assert_cache_consistent(gen)

    def test_truncated_index_forces_full_reconciliation(self):
        fx = self.fx
        pkg = fx.make_pkg("a" * 32 + "-p-a",
                          {"bin/tool": "a\n", "bin/keep": "k\n"})
        gen = fx.make_gen("aaa-gen", [pkg])
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        (fx.cache / "index.bin").write_bytes(
            (fx.cache / "index.bin").read_bytes()[:-3])

        fx.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(fx.prefix / "bin" / "tool"),
                         str(os.path.realpath(gen / "bin" / "tool")))
        fx.assert_cache_consistent(gen)


class ActivationLockTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=os.environ.get(
            "TMPDIR", "/tmp"))
        self.fx = Fixture(self._tmp.name, self)

    def tearDown(self):
        self._tmp.cleanup()

    def test_held_lock_rejects_and_waits_until_release(self):
        fx = self.fx
        pkg = fx.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a\n"})
        gen = fx.make_gen("aaa-gen", [pkg])
        lock_path = fx.root / "activate.lock"
        lock_path.touch()
        before = fx.plain_snapshot()

        with open(lock_path, "a+") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            # Timeout corto: rechaza sin mutar prefijo ni crear journal/caché.
            proc = fx.run_engine(
                gen, env={"TERMUX_NIX_ACTIVATE_LOCK_TIMEOUT": "1"},
                expect_rc=None)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("otro proceso", proc.stderr)
            self.assertFalse(fx.journal.exists())
            fx.assert_no_cache()
            self.assertEqual(fx.plain_snapshot(), before)

            # Con timeout largo queda bloqueado hasta liberar el lock; luego
            # activa normalmente y deja estado coherente.
            env = {**os.environ, **fx.env,
                   "TERMUX_NIX_ACTIVATE_LOCK_TIMEOUT": "10",
                   "TERMUX_NIX_FAULT_AT": ""}
            env.pop("TERMUX_NIX_FAULT_AT", None)
            cmd = ["bash", str(ENGINE), "--prefix", str(fx.prefix),
                   "--journal", str(fx.journal), "--generation", str(gen)]
            p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(timeout=0.5)
                self.assertFalse(fx.journal.exists())
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
            out, err = p.communicate(timeout=30)
            self.assertEqual(p.returncode, 0, out + err)
            self.assertTrue(fx.journal.exists())
            fx.assert_cache_consistent(gen)


if __name__ == "__main__":
    unittest.main()
