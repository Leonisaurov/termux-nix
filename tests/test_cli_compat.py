#!/usr/bin/env python3
"""Tests estáticos de ci/cli-compat.sh y dev/device-validate-m13.sh.

No ejecutan Nix, adb, ssh ni el teléfono: validan sintaxis, cobertura de la
matriz, timeouts por comando, clasificación PASS/FAIL/SKIP/RESULTADO,
ausencia de comandos destructivos/root/ssh falsos, reanudabilidad, log en
disco y el procedimiento documentado en docs/ANDROID-VALIDATION.md.
"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "ci" / "cli-compat.sh"
DEV = ROOT / "dev" / "device-validate-m13.sh"
DOC = ROOT / "docs" / "ANDROID-VALIDATION.md"


def code_lines(text):
    """Líneas que no son comentarios (aprox. estático; ignora shebang)."""
    out = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        out.append(line)
    return out


class ScriptsBaseTests(unittest.TestCase):
    def test_archivos_presentes_ejecutables_y_sintaxis(self):
        for path in (CLI, DEV, DOC):
            self.assertTrue(path.is_file(), f"falta {path.relative_to(ROOT)}")
        for path in (CLI, DEV):
            self.assertTrue(path.stat().st_mode & 0o111,
                            f"{path.relative_to(ROOT)} no es ejecutable")
            result = subprocess.run(
                ["bash", "-n", str(path)], capture_output=True, text=True, check=False)
            self.assertEqual(
                result.returncode, 0,
                f"bash -n falló en {path.relative_to(ROOT)}: {result.stderr}")


class CliCompatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = CLI.read_text()
        cls.lines = code_lines(cls.text)

    def test_salida_y_resultado(self):
        self.assertIn("printf 'PASS: %s\\n'", self.text)
        self.assertIn("printf 'FAIL: %s\\n'", self.text)
        self.assertIn("printf 'SKIP: %s\\n'", self.text)
        self.assertIn("RESULTADO: FAILS=", self.text)
        self.assertIn('exit "$fails"', self.text)
        self.assertIn('trap \'rm -rf "$tmp"\' EXIT', self.text)
        self.assertIn("tmp=$(mktemp -d)", self.text)

    def test_timeout_y_captura_en_cada_comando(self):
        # run() es el único camino que ejecuta los comandos con timeout y
        # captura rc/stdout/stderr.
        self.assertRegex(
            self.text,
            r"run\(\)\s*\{[^}]*timeout \"\$t\" \"\$@\" > \"\$OUT\" 2> \"\$ERR\"",
            "run() debe ejecutar con timeout y capturar stdout/stderr")
        self.assertIn("RC=$?", self.text)
        # Muchos casos usan run <segundos> nix ...
        invocations = re.findall(r"\brun\s+\d+\s+nix(?:-store)?\b", self.text)
        self.assertGreaterEqual(len(invocations), 30)
        # No puede haber invocaciones de nix fuera de run/timeout.
        for line in self.lines:
            stripped = line.strip()
            if stripped.startswith(("pass ", "fail ", "skip ", "printf ",
                                    "echo ", "last_diag")):
                continue
            self.assertNotRegex(
                line, r"(^|[;&|(]\s*)(nix|nix-store)\s",
                f"invocación de nix sin timeout/run: {stripped}")
            self.assertNotRegex(
                line, r"\$\((nix|nix-store)\s",
                f"command substitution sin timeout: {stripped}")
            self.assertNotRegex(
                line, r"\|\s*(nix|nix-store)\s",
                f"pipe sin timeout: {stripped}")

    def test_matriz_de_comandos_cubierta(self):
        esperados = [
            "nix --version",
            "nix profile history",
            "nix profile diff-closures",
            "nix profile wipe-history",
            "nix profile upgrade",
            "nix profile add",
            "nix profile list",
            "nix registry add",
            "nix registry list",
            "nix registry pin",
            "nix registry resolve",
            "nix registry remove",
            "nix config show",
            "nix doctor",
            "nix config check",
            "nix hash file",
            "nix hash to-sri",
            "nix hash to-base32",
            "nix hash convert",
            "nix hash path",
            "nix nar pack",
            "nix nar ls",
            "nix nar cat",
            "nix nar dump-path",
            "nix derivation show",
            "nix why-depends",
            "nix log",
            "nix store copy-log",
            "store build-trace info",
            "nix store make-content-addressed",
            "nix store repair",
            "nix store copy-sigs",
            "nix store add-file",
            "nix store add-path",
            "nix store add ",
            "nix store cat",
            "nix store ls",
            "nix store path-from-hash-part",
            "nix store delete",
            "nix store dump-path",
            "nix-store --dump",
            "nix-store --restore",
            "nix-store --export",
            "nix-store --import",
            "nix-copy-closure",
            "nix-build",
            "nix-shell",
            "nix-env",
            "nix repl",
            "NIX_PATH",
        ]
        for cmd in esperados:
            self.assertIn(cmd, self.text, f"falta caso para '{cmd}'")

    def test_casos_significativos_no_pass_trivial(self):
        self.assertNotIn("if true", self.text)
        self.assertNotRegex(self.text, r"\bpass\s+\"[^\"]*\"\s*$")
        # Los PASS se apoyan en rc + salida/efecto (grep/python/cmp/archivo).
        checks = len(re.findall(r"grep -q|python3 -|cmp -s|\[ -f |\[ -d |\[ -e |\[ -s ",
                                self.text))
        self.assertGreaterEqual(checks, 35)
        self.assertGreaterEqual(self.text.count("pass \""), 35)

    def test_skips_honestos_sin_ssh_falso(self):
        self.assertIn("skip \"nix-copy-closure\"", self.text)
        self.assertRegex(self.text, r"skip \"nix-copy-closure\"[\s\S]{0,400}ssh")
        self.assertRegex(self.text,
                         r"skip \"nix store copy-sigs\"[\s\S]{0,300}firmad")
        # No se invoca ssh/scp ni nix-copy-closure de verdad.
        self.assertNotRegex(self.text, r"(?m)^\s*(ssh|scp)\s")
        self.assertNotRegex(self.text,
                            r"(?:run|timeout)\s+\d+\s+nix-copy-closure\b")
        self.assertIn("command -v nix-copy-closure", self.text)

    def test_solo_temporales_y_registro_aislado(self):
        destructive = [l.strip() for l in self.lines if "rm -rf" in l]
        self.assertEqual(len(destructive), 1, destructive)
        self.assertIn("trap", destructive[0])
        self.assertIn("$tmp", destructive[0])
        for pat in ("pm clear", "pm uninstall", "sudo", "setenforce",
                    "su -"):
            self.assertNotIn(pat, "\n".join(self.lines))
        self.assertIn('NIX_CONFIG_HOME="$tmp/nix-config-home"', self.text)
        self.assertIn('NIX_CACHE_HOME="$tmp/nix-cache"', self.text)
        # Registro del usuario/global siempre temporal (nunca el del runner).
        self.assertGreaterEqual(self.text.count('--registry "$reg"'), 3)
        self.assertGreaterEqual(self.text.count('--flake-registry "$reg"'), 3)
        self.assertNotIn("https://", self.text)

    def test_sin_builds_de_catalogo_ni_payload(self):
        self.assertNotIn("termux#", self.text)
        self.assertNotIn(".deb", self.text)
        self.assertNotIn("nix build termux", self.text)
        self.assertIn('builder = "/bin/sh"', self.text)
        self.assertIn("--option sandbox false", self.text)
        # Derivaciones triviales explícitas y con timeout.
        self.assertGreaterEqual(self.text.count("nix build --impure"), 3)

    def test_profile_y_flake_temporales(self):
        self.assertIn('prof="$tmp/profile-storepaths"', self.text)
        self.assertIn('iprof="$tmp/profile-flake-upgrade"', self.text)
        self.assertIn('gitdir="$work/gitflake"', self.text)
        self.assertIn("git+file://$gitdir", self.text)
        self.assertIn("nix profile upgrade --profile \"$iprof\" --all", self.text)
        self.assertIn("--profile \"$prof\"", self.text)


class DeviceValidateM13Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DEV.read_text()
        cls.lines = code_lines(cls.text)

    def test_log_setsid_y_resultado(self):
        self.assertIn("setsid", self.text)
        self.assertIn("M13_VALIDATE_DETACHED", self.text)
        self.assertIn('>> "$LOG" 2>&1', self.text)
        self.assertIn("ORIG_ARGS", self.text)
        self.assertIn('"${ORIG_ARGS[@]}"', self.text)
        self.assertIn("LOG=${VALIDATE_LOG:-", self.text)
        self.assertIn("printf 'RESULTADO: FAILS=%s\\n'", self.text)
        self.assertIn('exit "$FAIL"', self.text)
        self.assertIn("PASS: %s", self.text)
        self.assertIn("FAIL: %s", self.text)
        self.assertIn("SKIP: %s", self.text)

    def test_reanudable_por_estado(self):
        self.assertIn("STATE_DIR", self.text)
        self.assertIn("DONE_FILE", self.text)
        self.assertIn("step_done", self.text)
        self.assertIn("mark_done", self.text)
        self.assertIn("reanudación", self.text)
        self.assertIn("snapshot-before.txt", self.text)
        self.assertIn("snapshot-after.txt", self.text)
        self.assertIn("--force", self.text)
        self.assertIn("step_done \"pkg-update\"", self.text)
        self.assertIn("step_done \"nix-add-ripgrep\"", self.text)

    def test_sin_root_ni_destructivos_ni_host(self):
        code = "\n".join(self.lines)
        for pat in ("rm -rf", "pm clear", "pm uninstall", "sudo", "setenforce",
                    "run-as", "adb ", "chmod ", "nix-shell",
                    "nix-instantiate"):
            self.assertNotIn(pat, code, f"patrón prohibido en código: {pat}")
        # Los únicos nix build/flake permitidos son el flake remoto publicado
        # (tarball+https) y metadata; no construyen desde el repo local.
        for i, line in enumerate(self.lines):
            stripped = line.strip()
            if stripped.startswith(("ok ", "bad ", "skip ", "printf ", "echo ")):
                continue
            if "nix build" in line or "nix flake" in line:
                window = line + "\n" + (self.lines[i + 1] if i + 1 < len(self.lines) else "")
                self.assertIn("remote_url", window,
                              f"build/flake no remoto: {line}")
        self.assertNotIn("/tmp/", code)
        self.assertNotIn("/home/", code)
        self.assertNotIn("~/Develop", code)
        self.assertNotIn("/Users/", code)
        # Solo rm -f de pid temporal bajo STATE_DIR.
        rms = [l for l in self.lines if re.search(r"\brm\s+", l)]
        self.assertTrue(rms)
        for line in rms:
            self.assertIn("rm -f", line)
            self.assertNotIn("$PREFIX", line)

    def test_timeout_por_operacion(self):
        timed = re.findall(
            r"timeout \d+ (?:pkg|nix|nix-store|du|\"\\\$tn\")", self.text)
        self.assertGreaterEqual(len(timed), 20)
        for line in self.lines:
            self.assertNotRegex(
                line, r"(^|[;&|(]\s*)(pkg|nix|nix-store)\s",
                f"operación sin timeout: {line.strip()}")

    def test_contexto_e_invariantes(self):
        for token in ("id -u", "getenforce", "Seccomp", "uid", "Enforcing",
                      "Seccomp: 2", "aarch64", "manager=nix",
                      "termux-nix", "gestor:"):
            self.assertIn(token, self.text, f"falta comprobación '{token}'")
        # Snapshots antes/después y coherencia de contexto.
        self.assertIn("ctx_before", self.text)
        self.assertIn("ctx_after", self.text)
        self.assertIn("snapshot \"$STATE_DIR/snapshot-before.txt\"", self.text)
        self.assertIn("snapshot \"$STATE_DIR/snapshot-after.txt\"", self.text)

    def test_matriz_m13_cubierta(self):
        esperados = [
            "nix --version",
            "pkg update",
            "pkg install hello",
            "pkg remove hello",
            "pkg rollback",
            "nix profile list",
            "--json",
            "nix profile add termux#ripgrep",
            "nix profile remove",
            "nix profile rollback",
            "pkg remove ripgrep",
            "pkg upgrade",
            "termux#hello",
            "ALT_PROFILE",
            "nix store gc",
            "--with-interrupt",
            "pkg install git",
            "SIGKILL",
            "nix-store --verify --check-contents",
            "pkg list-installed",
        ]
        for token in esperados:
            self.assertIn(token, self.text, f"falta caso M13 '{token}'")

    def test_interrupcion_solo_opt_in(self):
        self.assertIn('[ "$WITH_INTERRUPT" -ne 1 ]', self.text)
        self.assertIn("--with-interrupt", self.text)
        self.assertIn("kill -9", self.text)
        # El SKIP del test destructivo aparece antes de la lógica de kill.
        pos_skip = self.text.index("test destructivo/interrumpible no solicitado")
        pos_kill = self.text.index("kill -9 --")
        self.assertLess(pos_skip, pos_kill)

    def test_no_compila_ni_ejecuta_comandos_de_host(self):
        code = "\n".join(self.lines)
        # M18 permite solo el flake remoto publicado (tarball+https) y
        # comandos de solo lectura/verificación; nunca builds locales ni
        # desarrollos ni descargas de herramientas del host.
        for token in ("nix develop", "nix-shell", "nix-instantiate",
                      "nix build termux", "curl ", "openssl ", "wget "):
            self.assertNotIn(token, code,
                             f"el teléfono no debe ejecutar '{token}'")
        self.assertIn("nix flake metadata", code)
        self.assertIn("nix build --no-link --print-out-paths", code)
        self.assertIn("tarball+", code)
        self.assertIn("nix store verify --sigs-needed 1", code)
        self.assertIn("nix profile upgrade --all", code)
        self.assertIn("usage()", self.text)
        self.assertIn("--state-dir", self.text)
        self.assertIn("--log", self.text)


class DocsValidacionAndroidTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DOC.read_text()

    def test_secciones_de_scripts_nuevos(self):
        self.assertIn("`ci/cli-compat.sh`", self.text)
        self.assertIn("`dev/device-validate-m13.sh`", self.text)
        self.assertIn("NIX_STORE_DIR", self.text)
        self.assertIn("NIX_STATE_DIR", self.text)
        self.assertIn("NIX_CONF_DIR", self.text)
        self.assertIn("--with-interrupt", self.text)
        self.assertIn("setsid", self.text)
        self.assertIn("RESULTADO: FAILS=", self.text)

    def test_estado_android_15_y_aarch64_sin_inventar(self):
        self.assertIn("Android 15", self.text)
        self.assertIn("16 KiB", self.text)
        self.assertIn("aarch64", self.text)
        self.assertIn("50205220141", self.text)
        self.assertIn("50197791076", self.text)
        self.assertIn("50194438466", self.text)
        self.assertIn("63 PASS", self.text)
        self.assertIn("m18-validate/validate-clean.log", self.text)
        self.assertIn("50216747519", self.text)
        self.assertIn("50217694942", self.text)
        self.assertIn("50218435443", self.text)
        self.assertIn("69 PASS", self.text)
        self.assertIn("50229981149", self.text)
        self.assertIn("50220527508", self.text)
        self.assertRegex(self.text, r"Android 15[\s\S]{0,800}pendiente")
        self.assertRegex(
            self.text,
            r"device-validate-m13\.sh[\s\S]{0,1200}(pendiente|no se ha ejecutado|sin ejecución)",
        )

    def test_limitaciones_documentadas(self):
        for token in ("nix-copy-closure", "ssh", "nix store copy-sigs",
                      "nix doctor", "nix profile upgrade",
                      "nix store repair"):
            self.assertIn(token, self.text, f"falta documentar {token}")


if __name__ == "__main__":
    unittest.main()
