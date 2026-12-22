#!/usr/bin/env python3
"""Tests estáticos del flujo de actualización m19 -> m20 (modo uxmigration).

No ejecuta AVD, Nix ni builds: valida la sintaxis bash, que el script de
migración use exclusivamente Pages oficiales (sin staging ni copia de scripts),
que la actualización sea real (pkg update/upgrade/update), que compruebe
preservación (HOME/store/perfil/generaciones/lockfile) y rollback, y que el
workflow y M15 no inyecten ajustes manuales de red.
"""
import json
import subprocess
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - depende del entorno del runner
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
UX = ROOT / "ci" / "android-ux-migration.sh"
M15 = ROOT / "ci" / "android-m15.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "android-emulator.yml"


class AndroidUpdateFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ux = UX.read_text(encoding="utf-8")
        cls.m15 = M15.read_text(encoding="utf-8")
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def assert_present(self, token, text, label):
        # assertTrue evita que un fallo vuelque el fichero entero.
        self.assertTrue(token in text, f"{label} debe contener {token!r}")

    def assert_absent(self, token, text, label):
        self.assertTrue(token not in text, f"{label} no debe contener {token!r}")

    def test_sintaxis_bash(self):
        for script in (UX, M15):
            proc = subprocess.run(["bash", "-n", str(script)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0,
                             f"{script.name}: {proc.stderr}")

    def test_generaciones_sin_ls_sobre_el_glob(self):
        # El enumerador no debe usar `ls` (seguiría el enlace al directorio).
        self.assert_absent('ls -1 "$PROFILE"-*-link', self.ux,
                           "android-ux-migration.sh")
        self.assert_present("profile_generation_links", self.ux,
                            "android-ux-migration.sh")

    def test_uxmigration_sin_staging_ni_copia_de_scripts(self):
        self.assert_absent("UX_STAGING_URL", self.ux, "android-ux-migration.sh")
        self.assert_absent("branch-scripts", self.ux, "android-ux-migration.sh")
        # Nunca se edita nix.conf para inyectar un substituter.
        self.assert_absent('append("substituters', self.ux,
                           "android-ux-migration.sh")
        self.assert_present("https://leonisaurov.github.io/termux-nix/cache/",
                            self.ux, "android-ux-migration.sh")
        # La release m19 es la fuente del bootstrap inicial.
        self.assert_present("M19_RELEASE_TAG", self.ux, "android-ux-migration.sh")
        self.assert_present("--install-only", self.ux, "android-ux-migration.sh")

    def test_uxmigration_actualizacion_real(self):
        for token in ("pkg update", "pkg upgrade termux-nix", "pkg rollback",
                      # El gestor se verifica por su path del perfil, no por
                      # una copia de scripts.
                      "manager_store_path", "nix profile list", "storePaths",
                      "termux-meta", 'cmp -s "$PREFIX/nix/bin/termux-nix"'):
            self.assert_present(token, self.ux, "android-ux-migration.sh")

    def test_uxmigration_preservacion(self):
        for token in (
            "sha256sum", "stat -c", "user_manifest", "project_manifest",
            "generations.txt", "store.txt", "flake.lock", "termux-nix.bak",
            "profile_before", "check_store_kept", "check_generations_kept",
            "profile_generation_links", "normalize_path",
            "check_snapshot_state", "check_distributed_config",
            "marcador-usuario-ux", "max-jobs = 2",
        ):
            self.assert_present(token, self.ux, "android-ux-migration.sh")

    def test_uxmigration_rollback(self):
        for token in (
            "pkg remove hello", "pkg rollback",
            "restauró la generación previa",
            "hello vuelve a ejecutar tras rollback",
            "nix.conf (config personalizada) intacto tras rollback",
            "termux-nix-bootstrap rollback no se ejecuta",
        ):
            self.assert_present(token, self.ux, "android-ux-migration.sh")

    def test_workflow_uxmigration_sin_branch_scripts_y_usa_m19(self):
        self.assert_absent("Push branch scripts for UX migration", self.workflow,
                           "android-emulator.yml")
        self.assert_absent("branch-scripts", self.workflow, "android-emulator.yml")
        self.assert_absent("UX_STAGING_URL", self.workflow, "android-emulator.yml")
        self.assert_present("M19_RELEASE_TAG", self.workflow, "android-emulator.yml")
        self.assert_present("m19_release_tag", self.workflow, "android-emulator.yml")
        if yaml is not None:
            doc = yaml.safe_load(self.workflow)
            steps = doc["jobs"]["emulator"]["steps"]
            step = next(s for s in steps
                        if s.get("name") == "Run UX migration from m19 inside Termux")
            env = step.get("env") or {}
            self.assert_present("M19_RELEASE_TAG", env, "step uxmigration env")
            self.assert_absent("UX_STAGING_URL", env, "step uxmigration env")
            self.assert_absent("RELEASE_TAG", env, "step uxmigration env")
            self.assert_present("android-ux-migration.sh", step.get("run", ""),
                                "step uxmigration")

    def test_m15_sin_ajustes_manuales_de_red(self):
        for token in ("NIX_CONFIG", "max-substitution-jobs",
                      "--option http2", "--option http-connections",
                      "http2 =", "http-connections ="):
            self.assert_absent(token, self.m15, "android-m15.sh")
        # Sigue verificando la configuración distribuida del bootstrap.
        for token in ("nix config show", "http2_val", "conn_val"):
            self.assert_present(token, self.m15, "android-m15.sh")

    def test_workflow_m15_pages_solo_si_es_explicito(self):
        # El flujo por defecto de M15 no pasa la URL alternativa a M15.
        self.assert_present('${M15_PAGES_URL:+"M15_PAGES_URL=${M15_PAGES_URL}"}',
                            self.workflow, "android-emulator.yml")
        self.assert_present("M15_PAGES_URL: ${{ inputs.m15_pages_url }}",
                            self.workflow, "android-emulator.yml")

    def test_workflow_yaml_valido_y_modos_intactos(self):
        if yaml is None:
            self.skipTest("PyYAML no disponible")
        doc = yaml.safe_load(self.workflow)
        mode = doc[True]["workflow_dispatch"]["inputs"]["mode"]
        self.assertEqual(
            mode["options"],
            ["smoke", "seccomp", "full", "bench", "m15", "uxmigration",
             "s2", "s2m22", "m22decl", "m22bench", "remote", "canaries", "repofull",
             "m21migration", "freshp0", "p0migrate"])
        steps = doc["jobs"]["emulator"]["steps"]
        step = next(s for s in steps
                    if s.get("name") == "Run UX migration from m19 inside Termux")
        self.assertIn("timeout 10800", step["run"])
        json.dumps(doc)


if __name__ == "__main__":
    unittest.main()
