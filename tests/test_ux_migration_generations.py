#!/usr/bin/env python3
"""Pruebas reales del arnés de generaciones de ci/android-ux-migration.sh.

Ejecuta las funciones reales extraídas del script (no una copia) sobre
symlinks a directorios con archivos dentro: el patrón antiguo `ls -1 glob`
listaba el contenido del destino y producía falsos negativos. Cubre caso sano
y controles negativos: enlace eliminado, destino cambiado/renumerado, destino
inexistente (colgante), cero coincidencias, rutas con espacios, enlaces
relativos y perfil alterno.
"""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UX = ROOT / "ci" / "android-ux-migration.sh"

FUNCS = ("normalize_path", "link_target", "profile_generation_links",
         "check_generations_kept", "dump_generations")


def extract_functions():
    lines = UX.read_text(encoding="utf-8").splitlines()
    found = {}
    i = 0
    while i < len(lines):
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(\)\s*\{", lines[i])
        if m and m.group(1) in FUNCS:
            start = i
            i += 1
            while i < len(lines) and lines[i] != "}":
                i += 1
            found[m.group(1)] = "\n".join(lines[start:i + 1])
        i += 1
    missing = [n for n in FUNCS if n not in found]
    if missing:
        raise AssertionError(f"funciones no encontradas en {UX}: {missing}")
    return "\n\n".join(found[n] for n in FUNCS)


HEADER = """set -uo pipefail
FAIL=0
ok() { printf 'PASS: %s\\n' "$1"; }
bad() { printf 'FAIL: %s\\n' "$1"; FAIL=$((FAIL + 1)); }
""" + extract_functions() + "\n"


class GenerationHarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "dir con espacios"
        self.profiles = self.base / "nix" / "var" / "profiles"
        self.store = self.base / "nix" / "store"
        self.profiles.mkdir(parents=True)
        self.store.mkdir(parents=True)
        self.targets = []
        for i in (1, 2):
            t = self.store / f"gen{i}-perfil"
            (t / "bin").mkdir(parents=True)
            (t / "bin" / f"archivo-{i}.txt").write_text("hola\n")
            (t / "manifest.json").write_text("{}\n")
            self.targets.append(t)
        self.profile = self.profiles / "default"
        os.symlink(str(self.targets[0]), self.profiles / "default-1-link")
        os.symlink(str(self.targets[1]), self.profiles / "default-2-link")
        os.symlink("default-2-link", self.profile)
        self.snap = self.base / "generaciones.txt"

    def tearDown(self):
        self.tmp.cleanup()

    def run_bash(self, cmd, profile=None):
        env = dict(os.environ, PROFILE=str(profile or self.profile))
        return subprocess.run(["bash", "-c", HEADER + cmd + '\nexit "$FAIL"'],
                              capture_output=True, text=True, env=env)

    def capture(self):
        r = self.run_bash(f'profile_generation_links > "{self.snap}"')
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.snap.read_text(encoding="utf-8").splitlines()

    def check(self):
        return self.run_bash(
            f'check_generations_kept "tras cambio" "{self.snap}"')

    def test_snapshot_sano_usa_identidad_nombre_y_destino(self):
        lines = self.capture()
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(
            lines,
            [f"default-1-link\t{self.targets[0]}",
             f"default-2-link\t{self.targets[1]}"])
        # Nunca aparecen nombres del contenido de los directorios destino.
        joined = "\n".join(lines)
        for name in ("bin", "manifest.json", "manifest.nix", "archivo-1.txt"):
            self.assertNotIn(name, joined)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("PASS: tras cambio: se conservan las 2 generaciones",
                      r.stdout)

    def test_enlace_eliminado_falla(self):
        self.capture()
        (self.profiles / "default-1-link").unlink()
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL: tras cambio: se perdieron o cambiaron 1 de 2",
                      r.stdout)
        self.assertIn("generación perdida: default-1-link", r.stderr)

    def test_nombre_reutilizado_con_otro_destino_falla(self):
        self.capture()
        link = self.profiles / "default-1-link"
        link.unlink()
        os.symlink(str(self.targets[1]), link)
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("generación reutilizada con otro destino",
                      r.stderr)

    def test_renumeracion_accidental_falla(self):
        self.capture()
        for name, target in (("default-1-link", self.targets[1]),
                             ("default-2-link", self.targets[0])):
            link = self.profiles / name
            link.unlink()
            os.symlink(str(target), link)
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stderr.count("generación reutilizada con otro destino"), 2)

    def test_destino_inexistente_colgante_falla(self):
        self.capture()
        # El enlace conserva el mismo nombre y texto, pero el destino ya no existe.
        import shutil
        shutil.rmtree(self.targets[1])
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no válida", r.stderr)

    def test_cero_coincidencias_falla_cerrado(self):
        empty = self.profiles / "otro"
        os.symlink(str(self.targets[0]), empty)
        lines = self.capture()
        self.assertEqual(len(lines), 2)
        # Perfil alterno sin enlaces de generación: lista vacía y FAIL.
        alt = self.profiles / "alterno"
        r = self.run_bash(
            f'profile_generation_links > "{self.snap}" && '
            f'check_generations_kept "sin enlaces" "{self.snap}"',
            profile=alt)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no hay generaciones previas que comparar", r.stdout)

    def test_enlaces_relativos_se_normalizan(self):
        link = self.profiles / "default-1-link"
        link.unlink()
        os.symlink("../../store/gen1-perfil", link)
        lines = self.capture()
        self.assertIn(f"default-1-link\t{self.targets[0]}", lines)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_perfil_alterno_independiente(self):
        alt = self.profiles / "trabajo"
        os.symlink(str(self.targets[0]), self.profiles / "trabajo-1-link")
        os.symlink("trabajo-1-link", alt)
        r = self.run_bash(
            f'profile_generation_links > "{self.snap}" && '
            f'check_generations_kept "perfil alterno" "{self.snap}"',
            profile=alt)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = self.snap.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            lines, [f"trabajo-1-link\t{self.targets[0]}"])

    def test_dump_diagnostico_no_lista_contenido(self):
        r = self.run_bash('dump_generations "prueba"')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("total=2", r.stdout)
        self.assertIn("default-1-link -> gen1-perfil", r.stdout)
        self.assertNotIn("manifest.json", r.stdout)


if __name__ == "__main__":
    unittest.main()
