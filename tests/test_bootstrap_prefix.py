#!/usr/bin/env python3
"""Tests del bootstrap de prefijo independiente (termux-nix-bootstrap)."""
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix-bootstrap"


class BootstrapBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "usr"
        self.dest = self.base / "usr-n"
        self.prefix.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "marca-vieja").write_text("viejo\n")
        (self.prefix / "bin" / "mv").symlink_to(shutil.which("mv"))
        self.env = {**os.environ, "PREFIX": str(self.prefix),
                    "HOME": str(self.home)}

    def tearDown(self):
        self._tmp.cleanup()

    def run_bootstrap(self, *args, check=True):
        result = subprocess.run(
            ["bash", str(SCRIPT), *args], env=self.env,
            capture_output=True, text=True, check=False)
        if check and result.returncode != 0:
            self.fail(f"bootstrap falló ({result.returncode}):\n"
                      f"{result.stdout}\n{result.stderr}")
        return result

    def make_prefix(self, root, marker):
        """Prefijo mínimo que el instalador considera un bootstrap válido."""
        exe = {"bash": "bash-ok", "nix": "nix-ok", "pkg": ""}
        (root / "bin").mkdir(parents=True)
        for name, text in exe.items():
            path = root / "bin" / name
            path.write_text(f"#!/bin/sh\necho {text}\nexit 0\n")
            path.chmod(0o755)
        (root / "bin" / "sh").symlink_to(root / "bin" / "bash")
        (root / "bin" / "mv").symlink_to(shutil.which("mv"))
        (root / "nix" / "bin").mkdir(parents=True)
        (root / "nix" / "bin" / "termux-nix").write_text("#!/bin/sh\n")
        store = root / "nix" / "store" / "abc-nix-2.36.0" / "bin"
        store.mkdir(parents=True)
        (store / "nix").write_text("#!/bin/sh\n")
        (root / "nix" / "var" / "nix" / "db").mkdir(parents=True)
        (root / "nix" / "var" / "nix" / "db" / "db.sqlite").write_text("db")
        profiles = root / "nix" / "var" / "nix" / "profiles"
        profiles.mkdir(parents=True)
        (profiles / "default").symlink_to(root / "nix" / "store" / "abc-nix-2.36.0")
        (root / "nix" / "etc").mkdir(parents=True)
        (root / "nix" / "etc" / "nix.conf").write_text("sandbox = false\n")
        (root / "marca").write_text(marker + "\n")

    def make_artifact(self, path, src):
        with tarfile.open(path, "w:gz") as tar:
            for entry in sorted(src.rglob("*")):
                tar.add(entry, arcname=str(entry.relative_to(src)),
                        recursive=False)
        return hashlib.sha256(path.read_bytes()).hexdigest()


class PrepareTests(BootstrapBase):
    def test_prepare_extracts_and_validates(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest))
        self.assertTrue((self.dest / "bin" / "bash").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertTrue(Path(str(self.dest) + ".sha256").exists())

    def test_prepare_url_requires_signed_manifest(self):
        # M10.1: artefacto remoto sin --manifest se rechaza antes de
        # descargar nada.
        result = self.run_bootstrap(
            "prepare", "--artifact", "https://invalid.example/boot.tar.gz",
            "--dest", str(self.base / "dest-url"), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--manifest", result.stderr)

    def test_prepare_rejects_bad_sha256(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--sha256", "0" * 64, "--dest",
                                    str(self.dest), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sha256 no coincide", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_prepare_rejects_incomplete_bootstrap(self):
        src = self.base / "src"
        src.mkdir()
        (src / "bin").mkdir()
        (src / "bin" / "bash").write_text("#!/bin/sh\n")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--dest", str(self.dest), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no está completo", result.stderr)

    def test_prepare_accepts_links_to_final_prefix(self):
        # El árbol activado del bootstrap apunta al prefijo FINAL: antes del
        # swap esos enlaces cuelgan y no deben invalidar el artefacto.
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "bin" / "bash").unlink()
        (src / "bin" / "bash").symlink_to(
            "/data/data/com.termux/files/usr/nix/store/abc-bash/bin/bash")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--dest", str(self.dest))
        self.assertTrue((self.dest / "bin" / "bash").is_symlink())

    def test_prepare_rejects_links_to_temp_prefix(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "enlace-malo").symlink_to(self.dest / "nix" / "store" / "x")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--dest", str(self.dest), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("enlaces al prefijo temporal", result.stderr)


class TermuxNixDispatchTests(BootstrapBase):
    def test_bootstrap_subcommand_dispatches(self):
        nix_root = self.base / "nixroot"
        (nix_root / "bin").mkdir(parents=True)
        # Wrapper con shebang del host: el script real usa el bash de Termux.
        target = nix_root / "bin" / "termux-nix-bootstrap"
        target.write_text(f'#!/bin/sh\nexec bash {SCRIPT} "$@"\n')
        target.chmod(0o755)
        env = {**os.environ, "PREFIX": str(self.prefix),
               "NIX_ROOT": str(nix_root)}
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "termux-nix"), "bootstrap",
             "status"],
            env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("prefix:", result.stdout)


class SwapTests(BootstrapBase):
    def prepare(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest))

    def test_install_without_swap_does_not_touch_prefix(self):
        self.prepare()
        self.run_bootstrap("install", "--dest", str(self.dest))
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertTrue((self.dest / "bin" / "bash").exists())

    def test_swap_then_rollback(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes", "--dest", str(self.dest))
        # El prefijo nuevo está activo y el anterior en usr-n.
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertTrue(journal.exists())
        self.assertIn("phase=done", journal.read_text())
        self.run_bootstrap("rollback", "--yes")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_swap_with_forced_mv_fallback(self):
        # Sin renameat2/python3: doble mv con rutas absolutas del prefijo.
        self.prepare()
        env = {**self.env, "TERMUX_NIX_FORCE_MV": "1"}
        subprocess.run(["bash", str(SCRIPT), "install", "--swap", "--yes",
                        "--dest", str(self.dest)], env=env, check=True,
                       capture_output=True, text=True)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        subprocess.run(["bash", str(SCRIPT), "rollback", "--yes"], env=env,
                       check=True, capture_output=True, text=True)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())

    def test_rollback_without_journal_fails(self):
        result = self.run_bootstrap("rollback", "--yes", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no hay journal", result.stderr)


if __name__ == "__main__":
    unittest.main()
