#!/usr/bin/env python3
"""Tests estáticos de los scripts CI de subcomandos/ flake remoto (M16).

Valida estructura, timeouts, ausencia de builds del catálogo y de descargas
.deb, cobertura de comandos/flags de Nix 2.36, plantilla publicada y la
política de snapshots/retención documentada. No ejecuta Nix ni builds.
"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / "ci" / "flake-commands.sh"
REMOTE = ROOT / "ci" / "flake-remote.sh"
EVAL = ROOT / "ci" / "flake-eval.sh"
TEMPLATE = ROOT / "nix" / "termuxpkgs" / "examples" / "hello-flake" / "flake.nix"
DESIGN = ROOT / "docs" / "FLAKE-DESIGN.md"


def squash(text: str) -> str:
    return " ".join(text.replace("\\\n", " ").split())


class ShellScriptStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commands = COMMANDS.read_text(encoding="utf-8")
        cls.remote = REMOTE.read_text(encoding="utf-8")
        cls.commands_flat = squash(cls.commands)
        cls.remote_flat = squash(cls.remote)
        cls.scripts = {"flake-commands.sh": cls.commands,
                       "flake-remote.sh": cls.remote}

    def test_scripts_existen_shebang_y_ejecutables(self):
        for path in (COMMANDS, REMOTE):
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file(), path)
                self.assertTrue(path.stat().st_mode & 0o111, f"{path} no ejecutable")
                first = path.read_text(encoding="utf-8").splitlines()[0]
                self.assertEqual(first, "#!/usr/bin/env bash")

    def test_bash_n_sintaxis(self):
        for path in (COMMANDS, REMOTE):
            with self.subTest(path=path.name):
                proc = subprocess.run(
                    ["bash", "-n", str(path)],
                    capture_output=True, text=True, cwd=ROOT,
                )
                self.assertEqual(proc.returncode, 0,
                                 msg=f"{path.name}: {proc.stderr}")

    def test_set_euo_pipefail_trap_y_resultado(self):
        for name, text in self.scripts.items():
            with self.subTest(script=name):
                self.assertIn("set -euo pipefail", text)
                self.assertRegex(text, r"\bmktemp -d\b")
                self.assertRegex(text, r"trap '[^']*rm -rf \"\$tmp\"' EXIT")
                self.assertIn("fails=0", text)
                self.assertIn("pass()", text)
                self.assertIn("fail()", text)
                self.assertRegex(text, r"fails=\$\(\(fails \+ 1\)\)")
                self.assertRegex(text, r"RESULTADO: FAILS=\$fails")
                self.assertIn('[ "$fails" -eq 0 ]', text)
        self.assertIn('RESULTADO: FAILS=$fails"', self.commands)

    def test_timeouts_en_todas_las_invocaciones_nix(self):
        for name, text in self.scripts.items():
            with self.subTest(script=name):
                # Todas las llamadas pasan por nix_cmd, que aplica timeout.
                self.assertIn("timeout \"$secs\" \"$nix_bin\" \"$@\"", text)
                self.assertIn("nix_cmd()", text)
                self.assertGreaterEqual(len(re.findall(r"\bnix_cmd\b", text)), 10)
                # No hay invocación directa de `nix ...` fuera del wrapper.
                self.assertIsNone(
                    re.search(r"(?m)^\s*(?:\"\$nix_bin\"|\$nix_bin|nix)\s+",
                              text),
                    "invocación directa de nix sin timeout")
                # Variables de timeout configurables y > 0 por defecto.
                self.assertRegex(text, r"FLAKE_CMD_TIMEOUT:-[1-9][0-9]*")

    def test_sin_build_del_catalogo_ni_descarga_deb(self):
        for name, text in self.scripts.items():
            with self.subTest(script=name):
                self.assertNotRegex(text, r"(?m)^\s*nix\s+(build|run|develop|shell|profile)\b")
                self.assertNotIn("nix build", text)
                self.assertNotIn("nix shell", text)
                self.assertNotIn("nix run", text)
                invocations = re.findall(
                    r'nix_cmd\s+"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"\s+([a-z-]+)(?:\s+([a-z-]+))?',
                    text,
                )
                self.assertGreaterEqual(len(invocations), 10)
                allowed_flake = {"metadata", "check", "lock", "update",
                                 "archive", "init", "new", "show"}
                for first, second in invocations:
                    self.assertIn(first, {"flake", "eval"})
                    if first == "flake":
                        self.assertIn(second, allowed_flake)
                    else:
                        self.assertTrue(second == "" or second.startswith("--"),
                                        f"eval inesperado: {second!r}")
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("#"):
                        continue
                    if re.search(r"nix_cmd .*flake check", line):
                        if "--print-out-paths" in line:
                            self.assertIn(
                                'flake check --offline --print-out-paths "path:$trivial"',
                                squash(text))
                        else:
                            self.assertIn("--no-build", line)
                self.assertNotIn("fetchurl", text)
                self.assertNotIn("apt-get", text)
                self.assertNotIn("wget ", text)
                self.assertNotIn("curl ", text)
                self.assertNotIn("gh release", text)
                self.assertNotIn("git push", text)
        # Sólo el flake trivial local hace un build de su check (check de
        # `builtins.derivation` con /bin/sh); el del catálogo es --no-build.
        self.assertIn(
            'flake check --no-build --offline "path:$flake_dir"', self.commands_flat)
        self.assertIn(
            'flake check --no-build --offline "path:$trivial"', self.commands_flat)
        self.assertIn(
            'flake check --offline --print-out-paths "path:$trivial"', self.commands_flat)
        self.assertIn('builder = "/bin/sh"', self.commands)
        # Sin descargas .deb: se cuenta el store Termux y se falla si aparece.
        self.assertIn("deb_count()", self.commands)
        self.assertIn("-termux-.*\\.deb$", self.commands)
        self.assertIn("no descarga .deb", self.commands)

    def test_sin_glibc_ni_dependencia_de_nixpkgs_host(self):
        # Ya no se usa nixpkgs de host: solo `inputs.nixpkgs.follows` para que
        # `nix develop` tome bashInteractive del flake termux y un fixture de
        # input nixpkgs explícito (ruta local) que comprueba que se respeta.
        self.assertIn('inputs.nixpkgs.follows = "termux"', self.commands)
        self.assertNotIn("github:NixOS/nixpkgs", self.commands)
        self.assertNotIn("import <nixpkgs>", self.commands)
        self.assertNotIn("nixpkgs", self.remote)
        self.assertNotIn("glibc", self.remote)
        # En flake-commands, `glibc` sólo aparece como patrón de rechazo de la
        # plantilla, nunca como paquete/dependencia.
        glibc_lines = [ln for ln in self.commands.splitlines() if "glibc" in ln.lower()]
        self.assertTrue(glibc_lines, "falta el guard de glibc en la plantilla")
        for ln in glibc_lines:
            self.assertRegex(ln, r'glibc|glibc", re\.compile|sin rutas del host, glibc')
        for text in (self.commands, self.remote):
            self.assertNotIn("x86_64-linux", text)
            self.assertNotIn("aarch64-linux", text)
        self.assertNotIn("builtins.currentSystem", self.remote)

    def test_flake_commands_argumento_y_entorno(self):
        self.assertIn("uso: flake-commands.sh FLAKE_DIR", self.commands)
        self.assertRegex(self.commands, r'\[ "\$#" -lt 1 \]')
        self.assertIn('flake_dir=$(cd "$1" && pwd)', self.commands)
        self.assertIn('store_dir=${NIX_STORE_DIR:?falta NIX_STORE_DIR}', self.commands)
        self.assertIn("catalog.json", self.commands)
        self.assertIn('nix_bin=${NIX_BIN:-nix}', self.commands)
        self.assertIn('[ -f "$flake_dir/flake.nix" ]', self.commands)
        self.assertIn('[ -f "$flake_dir/catalog.json" ]', self.commands)

    def test_flake_commands_cubre_subcomandos_y_flags(self):
        required = [
            "flake metadata --json --offline \"path:$flake_dir\"",
            '--option flake-registry "$registry" termux',
            "flake metadata --offline",
            "flake check --no-build --offline \"path:$flake_dir\"",
            "flake check --no-build --offline \"path:$trivial\"",
            "flake lock --offline",
            "flake update --offline gitdep",
            "flake lock --offline --update-input pathdep",
            "flake update --offline",
            "flake archive --offline --json --to \"file://$archive_store\"",
            "flake archive --offline --json --to \"file://$cat_archive\"",
            "flake init --offline",
            "flake new --offline",
            '-t "path:$flake_dir#default"',
            "nix flake metadata --json path:flake",
            "nix flake metadata --json termux (registro local)",
            "nix flake metadata termux (salida humana)",
            "nix flake lock crea flake.lock (path/git/tarball)",
            "nix flake lock --update-input pathdep (alias 2.36)",
            "nix flake update (todos los inputs)",
            "nix flake archive --json del fixture incluye raíz e inputs",
            "nix flake archive del catálogo (solo fuente del flake)",
            "nix flake init -t path:flake#default",
            "nix flake new -t path:flake#default DIR",
        ]
        for needle in required:
            with self.subTest(needle=needle):
                self.assertIn(needle, self.commands_flat)

    def test_flake_commands_valida_metadata_locks_y_lockfile(self):
        # Nix 2.36 metadata --json expone `locks`, no `inputs` top-level.
        self.assertIn('("url", "description", "resolved", "locked", "locks", "path")',
                      self.commands)
        self.assertIn("NO hay un campo top-level", self.commands)
        self.assertIn("metadata --json expone `locks`", self.commands)
        self.assertIn('data["locks"]', self.commands)
        self.assertIn('resolved.get("type") != "path"', self.commands)
        self.assertIn('data["locked"].get("type") != "path"', self.commands)
        # Lock fixture path/git/tarball: narHash, rev de 40 hex y file://.
        self.assertIn('p.get("type") != "path"', self.commands)
        self.assertIn('g.get("type") != "git"', self.commands)
        self.assertIn('t.get("type") != "tarball"', self.commands)
        self.assertIn('re.fullmatch(r"[0-9a-f]{40}"', self.commands)
        self.assertIn('narHash', self.commands)
        self.assertIn('"file://" not in str', self.commands)
        self.assertIn('git+file://$git_dep', self.commands)
        self.assertIn('tarball+file://$tar_file', self.commands)
        self.assertIn('path:$path_dep', self.commands)
        # Idempotencia y pin reproducible de evaluación/outPath.
        self.assertIn("segundo nix flake lock no cambia flake.lock", self.commands)
        self.assertIn("eval offline no modifica flake.lock", self.commands)
        self.assertIn("pin por rev/narHash reproduce evaluación offline", self.commands)
        self.assertIn('builtins.toFile "fixture.txt"', self.commands)
        self.assertIn("textPath", self.commands)
        self.assertIn("path-v1|git-v1|tar-v1", self.commands)
        self.assertIn("lock de gitdep actualizado a la rev nueva", self.commands)
        self.assertIn("lock de pathdep actualiza narHash", self.commands)
        self.assertIn("lock de tarballdep actualiza narHash", self.commands)
        self.assertIn("nix flake metadata --json del fixture con lock (locks/narHash/rev)",
                      self.commands)
        self.assertIn('"path:$proj"', self.commands)
        self.assertIn("locks gitdep rev", self.commands)

    def test_flake_commands_archive_store_logic_y_flake_sin_inputs(self):
        self.assertIn('archive_store=$tmp/archive-store', self.commands)
        self.assertIn('mkdir -p "$archive_store"', self.commands)
        self.assertIn('find "$archive_store" -name \'*.narinfo\'', self.commands)
        self.assertIn('cat_archive=$tmp/catalog-archive', self.commands)
        self.assertIn('find "$archive_store"', self.commands)
        self.assertIn("archive fixture acotado", self.commands)
        self.assertIn("archive catálogo acotado", self.commands)
        self.assertIn('if [ ! -e "$flake_dir/flake.lock" ]', self.commands)
        self.assertIn('noinputs=$tmp/catalog-noinputs', self.commands)
        self.assertIn('cp "$flake_dir/flake.nix" "$noinputs/flake.nix"', self.commands)
        self.assertIn("nix flake update sin inputs no crea flake.lock (Nix 2.36)",
                      self.commands)
        self.assertIn("flake.lock sin inputs de nix flake update consistente",
                      self.commands)

    def test_flake_commands_plantilla_init_new_y_overrides(self):
        self.assertIn("template_src=$flake_dir/templates/default", self.commands)
        self.assertIn('-t "path:$flake_dir#default"', self.commands)
        self.assertIn('cmp -s "$template_src/flake.nix" "$init_dir/flake.nix"',
                      self.commands)
        self.assertIn('cmp -s "$template_src/flake.nix" "$new_dir/flake.nix"',
                      self.commands)
        self.assertIn("flake init copia la plantilla sin modificarla", self.commands)
        self.assertIn("flake new copia la plantilla sin modificarla", self.commands)
        self.assertIn("flake init/new copian todos los ficheros de la plantilla byte a byte",
                      self.commands)
        self.assertIn("--override-input termux \"path:$flake_dir\"", self.commands_flat)
        # La plantilla consume termuxpkgs desde lib.termuxpkgs del flake
        # publicado (ya no hay input termuxpkgs que sobreescribir).
        self.assertNotIn("override-input termuxpkgs", self.commands_flat)
        self.assertIn("--apply 'builtins.attrNames'", self.commands_flat)
        self.assertIn("path:$new_dir#packages.$system", self.commands)
        self.assertIn("override-input no escribe flake.lock", self.commands)
        # Guard estático de la plantilla: host/glibc/.deb y estructura.
        self.assertIn('("glibc", re.compile(r"glibc", re.I))', self.commands)
        self.assertIn('/(?:home|root|tmp|Users|workspace|runner)', self.commands)
        self.assertIn('(".deb", re.compile(r"\\.deb\\b"))', self.commands)
        self.assertIn("plantilla sin rutas del host, glibc ni .deb", self.commands)
        self.assertIn("plantilla sin input/referencia termux", self.commands)
        self.assertIn("plantilla sin system Android", self.commands)
        self.assertIn('inputs.termux.url = "flake:termux";', self.commands)
        self.assertIn('inputs.nixpkgs.follows = "termux";', self.commands)
        self.assertIn("nix flake init (default via registro templates)", self.commands)
        self.assertIn('--override-input termux "tarball+file://$flake_tar"',
                      self.commands_flat)

    def test_remote_fixture_multiarch_y_flujo_lock_update(self):
        self.assertIn("x86_64-android", self.remote)
        self.assertIn("aarch64-android", self.remote)
        self.assertIn('packages."$system".fixture', self.remote)
        self.assertIn('"x86_64-android" = x86dep.packages."x86_64-android"',
                      self.remote_flat)
        self.assertIn('"aarch64-android" = armdep.packages."aarch64-android"',
                      self.remote_flat)
        self.assertIn('x86dep.url = "git+file://$x86_repo"', self.remote)
        self.assertIn('armdep.url = "tarball+file://$arm_tar"', self.remote)
        self.assertIn("flake lock --offline", self.remote_flat)
        self.assertIn("flake show --offline --all-systems --json", self.remote_flat)
        self.assertIn("flake metadata --json --offline", self.remote_flat)
        self.assertIn("flake update --offline x86dep", self.remote_flat)
        self.assertIn("flake update --offline", self.remote_flat)
        self.assertIn("show --all-systems despacha x86_64-android y aarch64-android",
                      self.remote)
        self.assertIn("nix eval offline despacha cada sistema a su derivación",
                      self.remote)
        self.assertIn("lock del multiarch registra rev/narHash", self.remote)
        self.assertIn("lock de armdep actualiza narHash", self.remote)

    def test_remote_pin_reproducible_y_skip_github_honesto(self):
        self.assertIn("FLAKE_REMOTE_GITHUB_REPO:-github:NixOS/templates",
                      self.remote)
        self.assertNotIn("github:NixOS/nixpkgs", self.remote)
        self.assertIn("x86_out_pin", self.remote)
        self.assertIn('[ "$x86_out_pin" = "$x86_out1" ]', self.remote)
        self.assertIn("pin por rev/narHash reproduce el mismo outPath", self.remote)
        self.assertIn("outPath de x86_64-android cambia al actualizar su input",
                      self.remote)
        self.assertIn("outPath de aarch64-android cambia al actualizar su input",
                      self.remote)
        self.assertIn("--offline --raw", self.remote)
        # SKIP honesto si falla la red; FAIL si Nix falla por otra causa.
        self.assertIn("skip()", self.remote)
        self.assertIn("skips=$((skips + 1))", self.remote)
        self.assertRegex(self.remote, r"gh_rc=\$\?")
        self.assertIn('grep -qiE', self.remote)
        for needle in ("could not resolve host", "failed to connect",
                       "connection timed out", "network is unreachable",
                       "timed out"):
            self.assertIn(needle, self.remote.lower())
        self.assertIn('[ "$gh_rc" -eq 124 ]', self.remote)
        self.assertIn('skip "input github ($github_repo) omitido por red/tiempo',
                      self.remote)
        self.assertIn("input github falló sin error de red reconocible", self.remote)
        self.assertIn("RESULTADO: FAILS=$fails SKIPS=$skips", self.remote)

    def test_scripts_no_publican_ni_tocan_secretos(self):
        for name, text in self.scripts.items():
            with self.subTest(script=name):
                lower = text.lower()
                self.assertNotIn("gh ", lower)
                self.assertNotIn("git push", lower)
                self.assertNotIn("secrets.", lower)
                self.assertNotIn("token", lower)

    def test_flake_eval_existente_sin_regresion_estatica(self):
        # No tocamos flake-eval.sh; sigue cubriendo show/search/build/profile/
        # shell y su contrato de salida se mantiene.
        text = EVAL.read_text(encoding="utf-8")
        for needle in ("nix flake show --all-systems", "nix search --json",
                       "nix build --no-link --print-out-paths",
                       "nix profile add", "nix profile rollback", "nix shell",
                       "RESULTADO: FAILS=$fails"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class TemplateAndDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = DESIGN.read_text(encoding="utf-8")
        cls.design_flat = squash(cls.design)

    def test_plantilla_publicada_sin_host_glibc_ni_deb(self):
        self.assertTrue(TEMPLATE.is_file(), TEMPLATE)
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertNotIn("glibc", text.lower())
        self.assertNotIn("import <nixpkgs>", text)
        self.assertNotRegex(text, r"/(?:home|root|tmp|Users|workspace|runner)(?:/|\b)")
        self.assertNotIn(".deb", text)
        self.assertIn("x86_64-android", text)
        self.assertIn("termuxpkgs", text)
        self.assertIn('inputs.termux.url = "flake:termux";', text)
        self.assertIn('inputs.nixpkgs.follows = "termux";', text)
        self.assertNotIn("/data/data/com.termux/files/usr/nix/etc/termux-flake",
                         text)

    def test_docs_retention_snapshots_y_reproducibilidad(self):
        self.assertIn("Snapshots inmutables, reproducción y retención",
                      self.design)
        self.assertIn("solo es reproducible si sus artefactos referenciados",
                      self.design_flat)
        self.assertIn("No se debe prometer conservación indefinida sin capacidad",
                      self.design_flat)
        self.assertIn("ventana finita", self.design_flat)
        self.assertIn("20 snapshots", self.design_flat)
        self.assertIn("índice histórico", self.design_flat)
        self.assertIn("los NAR se comparten por store path", self.design_flat)
        self.assertIn("flake-<arch>-<sid>.tar.gz", self.design)
        self.assertIn("snapshot.json", self.design)
        self.assertIn("narHash", self.design)
        self.assertIn("NAR hash mismatch", self.design)
        self.assertIn("realizar", self.design_flat)
        # Coordinación explícita con publicación: qué falta archivar/publicar.
        self.assertIn("Falta coordinar con el frente de publicación",
                      self.design)
        self.assertIn("URLs inmutables", self.design_flat)
        self.assertIn("manifiesto/flake agregador multiarch", self.design_flat)
        self.assertIn("retención explícita de NAR/narinfos", self.design_flat)
        self.assertIn("`scripts/publish-cache.sh`", self.design)

    def test_docs_diseno_flake_remoto_multiarch(self):
        self.assertIn("Flake remoto multiarch oficial", self.design)
        self.assertIn("cada `packages.<system>` es el attrset del flake de su arquitectura",
                      self.design_flat)
        self.assertIn("nunca `builtins.currentSystem`", self.design_flat)
        self.assertIn("`nixpkgs`/glibc", self.design_flat)
        self.assertIn('"x86_64-android" = x86_64.packages."x86_64-android"',
                      self.design_flat)
        self.assertIn('"aarch64-android" = aarch64.packages."aarch64-android"',
                      self.design_flat)
        self.assertIn("fija cada input por `rev`", self.design_flat)
        self.assertIn("`narHash`", self.design_flat)
        self.assertIn("git+https:", self.design)
        self.assertIn("tarball+https", self.design)

    def test_docs_subcomandos_nix_236_y_estado_pendiente(self):
        self.assertIn("Subcomandos de flake: cobertura y decisiones para Nix 2.36",
                      self.design)
        self.assertIn("`ci/flake-commands.sh FLAKE_DIR`", self.design)
        self.assertIn("`--no-build` existe en Nix 2.36", self.design_flat)
        self.assertIn("expone `locks`", self.design_flat)
        self.assertIn("**no** un campo top-level `inputs`", self.design_flat)
        self.assertIn("`--offline`", self.design)
        self.assertIn("--update-input", self.design)
        self.assertIn("nix flake metadata --json --offline` sobre el fixture",
                      self.design_flat)
        self.assertIn("expone `locks`", self.design_flat)
        self.assertIn("`ci/flake-remote.sh` prueba el flujo remoto/multiarch",
                      self.design_flat)
        self.assertIn("github:NixOS/templates", self.design)
        self.assertIn("SKIP` honesto", self.design_flat)
        self.assertIn("--override-input termux \"path:$FLAKE_DIR\"",
                      self.design_flat)
        self.assertIn("#default", self.design)
        # Estado tras ejecución CI (runs 50139759319/50154723369) y pendientes.
        self.assertIn("Ejecutado en CI", self.design)
        self.assertIn("50139759319", self.design)
        self.assertIn("50154723369", self.design)
        self.assertIn("`SKIP`", self.design)
        self.assertIn("Pendiente", self.design_flat)
        self.assertIn("AVD/teléfono", self.design_flat)
        self.assertIn("50210051238", self.design)
        self.assertIn("e16c22a3", self.design)
        self.assertIn("50229981149", self.design)
        self.assertIn("50219656058", self.design)


if __name__ == "__main__":
    unittest.main()
