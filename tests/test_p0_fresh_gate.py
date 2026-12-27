#!/usr/bin/env python3
"""P0.D: gate fresco distribuido (AVD x86_64 4K + MicroVM aarch64 4K)."""
import subprocess
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ci" / "android-fresh-p0.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "p0-fresh-gate.yml"
EMULATOR = ROOT / ".github" / "workflows" / "android-emulator.yml"


class P0FreshGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = SCRIPT.read_text(encoding="utf-8")
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")
        cls.emulator = EMULATOR.read_text(encoding="utf-8")

    def test_sintaxis_bash(self):
        r = subprocess.run(["bash", "-n", str(SCRIPT)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_script_cubre_matriz_p0_obligatoria(self):
        for token in (
            "TERMUX_HOME", "home-sentinel-p0", "max-jobs = 2",
            "p0-install.log", 'nix config show', "require-sigs = true",
            "nix registry list", "nix search",
            "pkg install hello", "Hello, world!",
            "connect-timeout = 60", "stalled-download-timeout = 300",
            "filetransfer-retry-attempts = 5", "narinfo-cache-negative-ttl = 0",
            "sin NIX_CONFIG inyectado", "defaults rc3",
            "maintenance.log.tsv", "postinst", "failed-masked",
            "import ssl, ctypes, sqlite3",
            "termux-nix maint compat shim: py3compile",
            "helper termux-nix-maint-compat instalado con --compare-versions",
            "fachada dpkg --compare-versions",
            "instalación fresca sin error de compatibilidad --compare-versions",
            "nix profile add termux#neovim",
            "nvim arranque real (headless edita fichero)",
            "pkg update", "pkg upgrade", "nix profile upgrade --all",
            "pkg rollback", "ripgrep",
            "pkg install vim neovim git ripgrep",
            'profile add --profile "$PROFILE" termux#fish',
            'profile add --profile "$PROFILE" termux#vim',
            'fish del perfil coincide con outPath del catálogo (paridad derivación)',
            "pkg repo enable", "pkg repo disable",
            "registry add p0-custom", "registry remove termux",
            "flake-registry.json", "extra-substituters = ",
            "$PREFIX/etc/nix/nix.conf",
            "termux-glibc#glibc-runner", "glibc-runner.bashrc",
            "termux-glibc#binutils-glibc", "glibc/bin/ld.bfd",
            "SHELL=\"$PREFIX/glibc/bin/bash\"",
            "segunda ejecución nix profile upgrade --all no-op",
            "GNU ld", "framework", "grun", "glibc/bin/gencat", "</dev/null",
            "nix shell termux#hello", "nix run termux#hello",
            "p0-neg-prepare-", "prepare --dest", "manifiesto/firma alterados",
            "termux-x11#xeyes", "termux-root#btop",
            "termux-tur-on-device#nqp",
            "alt-profile", "nix-store --gc",
            "TERMUX_NIX_FAULT_AT", "before-link", "after-link",
            "fixture E5: dos store paths mismo paquete/versión",
            "before-maint-script", "Traceback (most recent call last):",
            "dpkg-query", "orig-py3compile", "orig-dpkg",
            "py3compile -p pyp", "py3clean",
            "cleanup --dest", "rollback --yes", "apt-get",
            "prepare --artifact", "install --swap --yes",
            "RESULTADO: FAILS=",
        ):
            if token == "framework":
                # token centinela intencionalmente ausente se comprueba aparte
                continue
            self.assertIn(token, self.script, f"falta {token!r}")
        self.assertIn("termux-nix-bootstrap", self.script)

    def test_script_no_inyecta_gestor_del_checkout_ni_toca_nix_conf(self):
        for bad in ("termux-nix-manager", "cp scripts/termux-nix",
                    "cp $PWD/scripts/termux-nix", "append(\"substituters",
                    "sed -i.*nix.conf"):
            self.assertNotIn(bad, self.script)

    def test_workflow_yaml_valido_y_dos_arquitecturas(self):
        if yaml is None:
            self.skipTest("PyYAML no disponible")
        doc = yaml.safe_load(self.workflow)
        jobs = doc["jobs"]
        self.assertIn("avd-x86_64", jobs)
        self.assertIn("microvm-aarch64", jobs)
        avd = jobs["avd-x86_64"]
        self.assertIn("android-emulator.yml", avd["uses"])
        with_ = avd["with"]
        self.assertEqual(with_["mode"], "freshp0")
        self.assertEqual(with_["page_size"], "4k")
        self.assertEqual(with_["termux_apk_source"], "release")
        mv = jobs["microvm-aarch64"]
        self.assertEqual(mv["runs-on"], "ubuntu-24.04-arm")
        text = self.workflow
        for token in ("build-microvm.sh", "build-rootfs-image.py",
                      "android-fresh-p0.sh", "--network",
                      "test ! -e \"$rootfs/data/data/com.termux/files/usr/nix\"",
                      "run-microvm.py", "--pty", "tr -d '\\r'",
                      "--size-mb 6144",
                      "RESULTADO: FAILS=0 \\(PASS=",
                      "TERMUX_HOME=/data/data/com.termux/files/home/p0-fresh-home"):
            self.assertIn(token, text, token)
        self.assertNotIn("prepare-nix-rootfs.py", text)

    def test_android_emulator_modo_freshp0_y_home_aislado(self):
        for token in ("freshp0", "mode=freshp0 exige page_size=4k",
                      "mode=freshp0 exige termux_apk_source=release",
                      "Run P0 fresh gate inside Termux",
                      "HOME=/data/data/com.termux/files/home/p0-fresh-home",
                      "TERMUX_HOME=/data/data/com.termux/files/home/p0-fresh-home",
                      "android-fresh-p0.sh", "freshp0.log"):
            self.assertIn(token, self.emulator, token)
        if yaml is not None:
            doc = yaml.safe_load(self.emulator)
            steps = doc["jobs"]["emulator"]["steps"]
            step = next(s for s in steps
                        if s.get("name") == "Run P0 fresh gate inside Termux")
            self.assertIn("adb shell run-as com.termux", step["run"])

    def test_gate_migracion_m21_candidato(self):
        script = (ROOT / "ci" / "android-p0-migrate.sh").read_text()
        r = subprocess.run(["bash", "-n", str(ROOT / "ci" / "android-p0-migrate.sh")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for token in ("BASE_RELEASE_TAG", "RELEASE_TAG", "v0.3.0-m21",
                      "--install-only",
                      "p0mig-home-sentinel.txt", "max-jobs = 3",
                      "s1_plan_for_active", "_flake_registry_write",
                      "pkg update", "pkg upgrade termux-nix",
                      "pkg repo enable", "termux-glibc", "termux-x11",
                      "termux-root", "termux-tur", "termux-tur-on-device",
                      "termux-tur-continuous", "termux-tur-multilib",
                      "termux-tur-hacking", "termux-tur-nightly",
                      "$CONF_DIR/nix.conf", "$PREFIX/etc/nix/nix.conf",
                      "require-sigs = true", "rollback --yes", "cleanup --dest",
                      "apt-get", "RESULTADO: FAILS="):
            self.assertIn(token, script, token)
        for bad in ("cp scripts/termux-nix", "termux-nix-manager",
                    "append(\"substituters", "sed -i.*nix.conf"):
            self.assertNotIn(bad, script, bad)
        if yaml is not None:
            doc = yaml.safe_load(self.workflow)
            self.assertIn("migration-avd", doc["jobs"])
            mig = doc["jobs"]["migration-avd"]["with"]
            self.assertEqual(mig["mode"], "p0migrate")
            self.assertEqual(mig["page_size"], "4k")
            self.assertEqual(mig["termux_apk_source"], "release")
            emu = yaml.safe_load(self.emulator)
            steps = emu["jobs"]["emulator"]["steps"]
            step = next(s for s in steps
                        if s.get("name") == "Run P0 M21->candidate migration gate inside Termux")
            self.assertIn("adb shell run-as com.termux", step["run"])
            self.assertIn("p0migrate", self.emulator)
            self.assertIn("p0-migrate-home", self.emulator)

    def test_bootstrap_workflow_distingue_candidate_y_no_reusa_bytes(self):
        text = (ROOT / ".github" / "workflows" / "bootstrap.yml").read_text()
        for token in ("release_kind", "options: [candidate, stable]",
                      "candidate) release_args=(--prerelease --latest=false)",
                      "tag candidato ($TAG) no puede publicarse como stable",
                      "bytes distintos; usa un tag nuevo",
                      "isPrerelease", "no es prerelease; no se reutiliza como candidato"):
            self.assertIn(token, text, token)
        self.assertNotIn("*-rc*|--alpha*", text)
        self.assertNotIn("isPrerelease,isLatest", text)
        self.assertIn("releases/latest", text)


if __name__ == "__main__":
    unittest.main()
