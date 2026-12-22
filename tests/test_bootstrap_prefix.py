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

    def test_prepare_rejects_active_prefix_and_symlink_dest(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(self.prefix), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo activo", r.stderr)
        link = self.base / "usr-link"
        link.symlink_to(self.base / "no-existe")
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(link), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ya existe", r.stderr)

    def test_prepare_cleans_stage_on_failed_extraction(self):
        artifact = self.base / "roto.tar.gz"
        artifact.write_bytes(b"no es un tar valido")
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("extracción fallida", r.stderr)
        self.assertFalse(self.dest.exists())
        leftovers = list(self.base.glob(".usr-n.tmp.*"))
        self.assertEqual(leftovers, [])

    def test_prepare_strips_setuid_and_rejects_fifo(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        suid = src / "bin" / "suid-helper"
        suid.write_text("#!/bin/sh\n")
        suid.chmod(0o4755)
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--dest", str(self.dest))
        mode = (self.dest / "bin" / "suid-helper").stat().st_mode
        self.assertFalse(mode & 0o4000, oct(mode))
        self.assertFalse(mode & 0o2000, oct(mode))

        import tarfile
        src2 = self.base / "src2"
        self.make_prefix(src2, "nuevo")
        fifo = src2 / "bin" / "tuberia"
        os.mkfifo(fifo)
        artifact2 = self.base / "bootstrap-fifo.tar.gz"
        with tarfile.open(artifact2, "w:gz") as tar:
            for entry in sorted(src2.rglob("*")):
                tar.add(entry, arcname=str(entry.relative_to(src2)),
                        recursive=False)
        dest2 = self.base / "usr-fifo"
        r = self.run_bootstrap("prepare", "--artifact", str(artifact2),
                               "--dest", str(dest2), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tipo de archivo especial", r.stderr)
        self.assertFalse(dest2.exists())

    def test_prepare_rejects_insufficient_space(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        (fakebin / "df").write_text(
            "#!/bin/sh\n"
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            "echo 'fake 1000 1000 0 100% /'\n")
        (fakebin / "df").chmod(0o755)
        env = {**self.env, "PATH": f"{fakebin}:{os.environ['PATH']}"}
        r = subprocess.run(
            ["bash", str(SCRIPT), "prepare", "--artifact", str(artifact),
             "--dest", str(self.dest)], env=env, capture_output=True,
            text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("espacio insuficiente", r.stderr)
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.base.glob(".usr-n.tmp.*")), [])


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

    def test_swap_fuerza_mv_copiado_si_binario_depende_del_prefijo(self):
        # Simula /system/bin/mv -> symlink dentro del $PREFIX que se renombra:
        # tras el primer mv el symlink queda colgante; el fallback debe copiar
        # el binario real a un helper estable fuera de ambos prefijos.
        self.prepare()
        real_mv = shutil.which("mv")
        prefix_mv = self.prefix / "bin" / "mv"
        prefix_mv.parent.mkdir(parents=True, exist_ok=True)
        prefix_mv.unlink(missing_ok=True)
        shutil.copy2(real_mv, prefix_mv)
        prefix_mv.chmod(0o755)
        fakebin = self.base / "fakebin-symlink"
        fakebin.mkdir()
        (fakebin / "mv").symlink_to(prefix_mv)
        env = {**self.env, "TERMUX_NIX_FORCE_MV": "1",
               "PATH": f"{fakebin}:{os.environ['PATH']}"}
        r = subprocess.run(
            ["bash", str(SCRIPT), "install", "--swap", "--yes",
             "--dest", str(self.dest)], env=env, capture_output=True,
            text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        self.assertEqual(list(self.base.glob(".termux-nix-mv.*")), [])

    def test_rollback_without_journal_fails(self):
        result = self.run_bootstrap("rollback", "--yes", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no hay journal", result.stderr)

    def test_install_verify_failure_restores_old_prefix(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "bin" / "pkg").write_text("#!/bin/sh\nexit 1\n")
        (src / "bin" / "pkg").chmod(0o755)
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest))
        r = self.run_bootstrap("install", "--swap", "--yes",
                               "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("swap revertido", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertFalse((self.prefix / "marca").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        # El prefijo antiguo (APT) no recibe estado Nix; el journal revertido
        # queda con el prefijo nuevo inactivo.
        self.assertFalse(
            (self.prefix / "nix" / "var" / "lib" / "termux-nix").exists())
        journal = self.dest / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertIn("phase=reverted", journal.read_text())

    def _fail_move_dest_to_prefix(self):
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        real_mv = shutil.which("mv")
        # Solo falla el movimiento $DEST -> $PREFIX del swap; journal_set y
        # la restauración usan otros orígenes/destinos y siguen funcionando.
        (fakebin / "mv").write_text(
            "#!/bin/sh\n"
            f"if [ \"$1\" = '{self.dest}' ] && [ \"$2\" = '{self.prefix}' ]; then\n"
            "  exit 1\n"
            "fi\n"
            f"exec '{real_mv}' \"$@\"\n")
        (fakebin / "mv").chmod(0o755)
        return {**self.env, "TERMUX_NIX_FORCE_MV": "1",
                "PATH": f"{fakebin}:{os.environ['PATH']}"}

    def test_swap_failure_restores_old_prefix(self):
        self.prepare()
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "install", "--swap", "--yes",
             "--dest", str(self.dest)], env=env, capture_output=True,
            text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo original restaurado", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertEqual(list(self.base.glob("usr-n.old.*")), [])

    def test_signal_recovery_restores_original_in_all_states(self):
        # Extrae las funciones (sin el bucle CLI) y verifica que recover_mv_swap
        # devuelve siempre el prefijo original ante señal en cada estado.
        text = SCRIPT.read_text(encoding="utf-8")
        cut = text.index("\nwhile [ $# -gt 0 ]; do")
        lib = self.base / "bootstrap-lib.sh"
        lib.write_text(text[:cut] + "\n", encoding="utf-8")
        mv = shutil.which("mv")
        root = self.base / "rec"
        root.mkdir()
        cases = {
            "moving_a": [("bak", "old")],
            "moving_b_before": [("b", "new"), ("bak", "old")],
            "moving_b_after": [("a", "new"), ("bak", "old")],
            "moving_bak_pending": [("a", "new"), ("bak", "old")],
            "moving_bak_done": [("a", "new"), ("b", "old")],
        }
        for name, layout in cases.items():
            with self.subTest(name=name):
                base = root / name
                base.mkdir()
                a, b, bak = base / "a", base / "b", base / "b.old.1"
                for where, marker in layout:
                    d = {"a": a, "b": b, "bak": bak}[where]
                    d.mkdir()
                    (d / "marker").write_text(marker + "\n")
                state = "moving_a" if name == "moving_a" else (
                    "moving_b" if name.startswith("moving_b_") else "moving_bak")
                script = (
                    f"source '{lib}'; set +e; "
                    f"SWAP_STATE={state} SWAP_A='{a}' SWAP_B='{b}' "
                    f"SWAP_BAK='{bak}' SWAP_MV='{mv}' STABLE_MV_HELPER='' "
                    f"STABLE_MV_NEEDS_PREFIX_LIBS=0; recover_mv_swap; ")
                r = subprocess.run(["bash", "-c", script],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 130, r.stderr)
                self.assertEqual((a / "marker").read_text(), "old\n")
                if name == "moving_a":
                    self.assertFalse(b.exists())
                else:
                    self.assertEqual((b / "marker").read_text(), "new\n")
                    self.assertFalse(bak.exists())

    def test_rollback_failure_keeps_new_prefix_active(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest))
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertIn("phase=done", journal.read_text())
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "rollback", "--yes"], env=env,
            capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("el prefijo nuevo sigue activo", r.stderr)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        self.assertIn("phase=done", journal.read_text())

    def test_rollback_recovers_interrupted_prepared_phase(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest))
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        content = journal.read_text().replace("phase=done", "phase=prepared")
        journal.write_text(content)
        self.run_bootstrap("rollback", "--yes")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_journal_and_rescue_permissions(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest))
        state = self.prefix / "nix" / "var" / "lib" / "termux-nix"
        journal = state / "bootstrap-swap.tsv"
        rescue = state / "rescue-swap"
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        self.assertTrue(rescue.is_file())
        self.assertEqual(rescue.stat().st_mode & 0o777, 0o700)
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)
        text = rescue.read_text()
        self.assertIn(str(self.prefix), text)
        self.assertIn(str(self.dest), text)
        self.assertNotIn("@NEW@", text)
        self.assertNotIn("@OLD@", text)

    def test_cleanup_protects_active_old_backup_and_home(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest))
        r = self.run_bootstrap("cleanup", "--dest", str(self.prefix),
                               "--yes", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo activo", r.stderr)
        # $dest es el único respaldo del swap activo (APT/rollback).
        r = self.run_bootstrap("cleanup", "--dest", str(self.dest),
                               "--yes", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo anterior del swap activo", r.stderr)
        # Un prefijo inactivo no referenciado sí se puede limpiar.
        stale = self.base / "usr-stale"
        self.make_prefix(stale, "viejo")
        ro = stale / "nix" / "store" / "ro-dir"
        ro.mkdir(parents=True)
        (ro / "ro-file").write_text("x")
        (ro / "ro-file").chmod(0o444)
        ro.chmod(0o555)
        r = self.run_bootstrap("cleanup", "--dest", str(stale), "--yes")
        self.assertFalse(stale.exists())
        # Nunca HOME ni un directorio que lo contiene.
        fake_home_prefix = self.base / "usr-home"
        self.make_prefix(fake_home_prefix, "h")
        os.remove(fake_home_prefix / "bin" / "bash")
        (fake_home_prefix / "bin" / "bash").write_text("#!/bin/sh\n")
        (fake_home_prefix / "bin" / "bash").chmod(0o755)
        home_inside = fake_home_prefix / "home"
        home_inside.mkdir()
        env = {**self.env, "HOME": str(home_inside)}
        r = subprocess.run(
            ["bash", str(SCRIPT), "cleanup", "--dest", str(fake_home_prefix),
             "--yes"], env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("contiene HOME", r.stderr)
        self.assertTrue(fake_home_prefix.is_dir())


if __name__ == "__main__":
    unittest.main()
