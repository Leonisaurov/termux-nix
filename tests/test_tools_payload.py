#!/usr/bin/env python3
"""Payload único del paquete termux-nix y sincronización en el perfil.

Cubre la integración de producción sin Nix real:
- scripts/tools-payload.py genera el árbol exacto (modos, meta, ficheros);
- build-bootstrap.sh y device-candidate-install.sh consumen esa fuente única;
- sync_own_tools instala el payload del perfil y lo preserva/actualiza en
  ejecuciones sucesivas (sin copias manuales de staging).
"""
import hashlib
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / "scripts" / "tools-payload.py"
BOOTSTRAP = ROOT / "scripts" / "build-bootstrap.sh"
CANDIDATE = ROOT / "scripts" / "device-candidate-install.sh"
SCRIPT = ROOT / "scripts" / "termux-nix"


def load_payload_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tools_payload", PAYLOAD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ToolsPayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.store = self.base / "usr" / "nix" / "store"
        self.store.mkdir(parents=True)
        self.prefix = self.base / "usr"
        (self.prefix / "nix" / "etc").mkdir(parents=True, exist_ok=True)
        (self.prefix / "nix" / "var" / "nix" / "profiles" / "default" / "bin").mkdir(
            parents=True)
        self.mod = load_payload_module()

    def build(self, name, version="1.0", arch="aarch64"):
        out = self.store / (name + "-termux-nix-" + version)
        self.mod.build_payload(ROOT, out, version, arch)
        return out

    def test_payload_completo_y_modos(self):
        out = self.build("a" * 32, version="2.0", arch="aarch64")
        self.assertEqual(
            sorted(p.name for p in (out / "nix" / "bin").iterdir()),
            sorted(self.mod.PAYLOAD_BIN))
        for name in self.mod.PAYLOAD_BIN:
            dst = out / "nix" / "bin" / name
            self.assertEqual(dst.read_bytes(),
                             (ROOT / "scripts" / name).read_bytes())
            self.assertEqual(stat.S_IMODE(dst.stat().st_mode), 0o755)
        for rel, name, mode in self.mod.PAYLOAD_ETC:
            dst = out / "nix" / "etc" / name
            self.assertEqual(dst.read_bytes(), (ROOT / rel).read_bytes())
            self.assertEqual(stat.S_IMODE(dst.stat().st_mode), mode)
        meta = (out / "nix-support" / "termux-meta").read_text()
        self.assertEqual(meta, "pkg=termux-nix\nversion=2.0\narch=aarch64\n")

    def test_payload_incluye_scripts_reparados_y_gate(self):
        for required in ("termux-nix", "termux-nix-activate",
                         "termux-nix-profile-hook", "termux-nix-closure.py",
                         "termux-nix-bootstrap", "nix-bootstrap-init"):
            self.assertIn(required, self.mod.PAYLOAD_BIN)

    def test_payload_manifest_identidad_determinista_y_fix_dir_symlink(self):
        out_a = self.build("a" * 32, version="3.0", arch="aarch64")
        out_b = self.build("b" * 32, version="3.0", arch="aarch64")
        manifest_a = (out_a / "nix-support" / "payload-sha256").read_text()
        manifest_b = (out_b / "nix-support" / "payload-sha256").read_text()
        self.assertEqual(manifest_a, manifest_b)
        self.assertEqual(
            manifest_a, self.mod.payload_manifest(out_a),
            "el manifiesto debe ser reproducible desde el árbol")
        self.assertEqual(
            stat.S_IMODE((out_a / "nix-support" / "payload-sha256")
                         .stat().st_mode), 0o644)

        entries = {}
        for line in manifest_a.splitlines():
            digest, rel = line.split("  ", 1)
            entries[rel] = digest
        self.assertNotIn("nix-support/payload-sha256", entries)
        expected = list(self.mod.PAYLOAD_BIN)
        for name in expected:
            rel = f"nix/bin/{name}"
            self.assertEqual(
                entries[rel],
                hashlib.sha256(
                    (ROOT / "scripts" / name).read_bytes()).hexdigest())
        for src_rel, name, _mode in self.mod.PAYLOAD_ETC:
            rel = f"nix/etc/{name}"
            self.assertEqual(
                entries[rel],
                hashlib.sha256((ROOT / src_rel).read_bytes()).hexdigest())
        self.assertEqual(
            entries["nix-support/termux-meta"],
            hashlib.sha256(
                (out_a / "nix-support" / "termux-meta").read_bytes()
            ).hexdigest())
        activate = (out_a / "nix/bin/termux-nix-activate").read_text()
        self.assertIn("_dir_ok_no_symlink", activate)
        self.assertIn("real_dir_no_symlink", activate)
        self.assertIn("cache_expected_dirs", activate)
        self.assertEqual(
            entries["nix/bin/termux-nix-activate"],
            hashlib.sha256(
                (ROOT / "scripts/termux-nix-activate").read_bytes()
            ).hexdigest())

    def test_bootstrap_usa_fuente_unica(self):
        text = BOOTSTRAP.read_text()
        self.assertIn("scripts/tools-payload.py", text)
        self.assertIn("--out \"$tmp/$name\"", text)
        self.assertIn('"$tools_store_path"/nix/bin/*', text)
        # La lista de scripts no se duplica en el bootstrap.
        self.assertNotIn("for script in termux-nix termux-nix-activate", text)
        self.assertNotIn(
            "for name in termux-nix termux-nix-activate", text)

    def test_candidato_usa_fuente_unica_y_pkg_install(self):
        text = CANDIDATE.read_text()
        self.assertIn("tools-payload.py", text)
        self.assertIn("nix-store", text)
        self.assertIn('pkg" install "$new_store"', text)
        self.assertNotIn(".termux-nix-candidate/scripts", text)
        self.assertNotIn("cand_store/scripts", text)

    def run_sync(self, *profile_paths, extra_path=None):
        state = self.base / "profile.txt"
        state.write_text("".join(f"{p}\n" for p in profile_paths))
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            f"  *--out-path*) cat '{state}' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        env = dict(os.environ, PREFIX=str(self.prefix))
        if extra_path is not None:
            env["PATH"] = f"{extra_path}:{env['PATH']}"
        return subprocess.run(
            ["bash", "-s"], input=src + "\nsync_own_tools\n",
            capture_output=True, text=True, env=env)

    def test_sync_own_tools_instala_payload_y_lo_conserva(self):
        old = self.build("1" * 32, version="1.0")
        # Simula un payload estable M21 anterior al manifiesto, con un script
        # distinto (sin payload-sha256).
        (old / "nix" / "bin" / "termux-nix-activate").write_text("OLD\n")
        (old / "nix-support" / "payload-sha256").unlink()
        proc = self.run_sync(old)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        live = self.prefix / "nix" / "bin" / "termux-nix-activate"
        self.assertEqual(live.read_text(), "OLD\n")

        new = self.build("2" * 32, version="2.0")
        for _ in range(2):
            proc = self.run_sync(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                live.read_bytes(),
                (ROOT / "scripts" / "termux-nix-activate").read_bytes())
        for name in self.mod.PAYLOAD_BIN:
            self.assertEqual(
                (self.prefix / "nix" / "bin" / name).read_bytes(),
                (new / "nix" / "bin" / name).read_bytes())
        self.assertEqual(
            (self.prefix / "nix" / "etc" / "essential.txt").read_bytes(),
            (ROOT / "scripts" / "essential.txt").read_bytes())

    def test_sync_own_tools_prefiere_candidato_y_conserva_fix(self):
        old_version = "803.78403d953b1a"
        cand_version = old_version + ".candidate.20261226T000000Z"
        old = self.build("1" * 32, version=old_version)
        (old / "nix/bin/termux-nix-activate").write_text("OLD\n")
        (old / "nix-support" / "payload-sha256").unlink()
        new = self.build("2" * 32, version=cand_version)
        live = self.prefix / "nix/bin/termux-nix-activate"
        expected = (new / "nix/bin/termux-nix-activate").read_bytes()
        self.assertEqual(
            expected,
            (ROOT / "scripts" / "termux-nix-activate").read_bytes())
        self.assertIn(b"_dir_ok_no_symlink", expected)
        for order in ((old, new), (new, old)):
            proc = self.run_sync(*order)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(live.read_bytes(), expected,
                             f"orden perfil {order}: debe elegir el candidato")


    def test_sync_own_tools_rechaza_manifiesto_invalido_y_limpia_obsoletos(self):
        old = self.build("1" * 32, version="1.0")
        new = self.build("2" * 32, version="2.0")
        live = self.prefix / "nix/bin"
        live.mkdir(parents=True, exist_ok=True)
        (live / "termux-nix").write_text("PREV\n")
        (live / "termux-nix-old-helper").write_text("STALE\n")
        # Un fichero manipulado respecto al manifiesto no se instala.
        tampered = self.build("3" * 32, version="3.0")
        (tampered / "nix/bin/termux-nix-activate").write_text("TAMPER\n")
        proc = self.run_sync(tampered)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("hash no coincide", proc.stderr)
        self.assertEqual((live / "termux-nix").read_text(), "PREV\n")
        self.assertEqual((live / "termux-nix-old-helper").read_text(),
                         "STALE\n")

        # Payload válido: instala, elimina helper obsoleto y es idempotente.
        stale = live / "termux-nix-stale-extra"
        stale.write_text("OLD\n")
        for _ in range(2):
            proc = self.run_sync(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(stale.exists())
            self.assertFalse((live / "termux-nix-old-helper").exists())
        for name in self.mod.PAYLOAD_BIN:
            self.assertEqual((live / name).read_bytes(),
                             (new / "nix/bin" / name).read_bytes())
        self.assertNotIn("TAMPER", (live / "termux-nix-activate").read_text())

    def test_sync_own_tools_fallo_cp_conserva_tools_y_devuelve_error(self):
        new = self.build("2" * 32, version="2.0")
        live = self.prefix / "nix/bin"
        live.mkdir(parents=True, exist_ok=True)
        (live / "termux-nix").write_text("PREV\n")
        stale = live / "termux-nix-old-helper"
        stale.write_text("STALE\n")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        fake_cp = fakebin / "cp"
        fake_cp.write_text("#!/bin/sh\nexit 1\n")
        fake_cp.chmod(0o755)
        proc = self.run_sync(new, extra_path=fakebin)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("fallo copiando", proc.stderr)
        # Nada se tocó: ni scripts viejos ni helpers obsoletos.
        self.assertEqual((live / "termux-nix").read_text(), "PREV\n")
        self.assertEqual(stale.read_text(), "STALE\n")
        self.assertFalse(list((self.prefix / "nix").glob(".sync-stage.*")))


if __name__ == "__main__":
    unittest.main()
