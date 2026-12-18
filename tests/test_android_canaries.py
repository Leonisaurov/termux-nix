#!/usr/bin/env python3
"""Tests estáticos/fixtures del modo AVD focalizado `canaries` (M20).

No ejecuta AVD, Nix ni builds: valida sintaxis bash, el workflow, la lista de
canarios contra catalog/canaries.json, el manifiesto generado por
ci/android-canaries.sh --render-manifest (incluido fail-closed) y su
compatibilidad con scripts/validate-catalog.py --evidence usando fixtures
locales deterministas.
"""
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - depende del entorno del runner
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ci" / "android-canaries.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "android-emulator.yml"
CANARIES = ROOT / "catalog" / "canaries.json"
VALIDATOR = ROOT / "scripts" / "validate-catalog.py"
ARCH = "x86_64"

REQUIRED = {
    "libiconv", "openssl", "zlib",
    "hello", "jq", "git",
    "clang", "cmake", "ninja",
    "nano", "vim", "neovim",
    "python", "nodejs", "openjdk-21",
    "ffmpeg", "mpv",
    "curl", "wget", "openssh",
    "bash", "zsh",
}


def run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


class ScriptStaticTests(unittest.TestCase):
    def test_bash_syntax(self):
        proc = run(["bash", "-n", str(SCRIPT)])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_lista_canarios_coincide_con_registro_y_sin_duplicados(self):
        proc = run(["bash", str(SCRIPT), "--list-canaries"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        rows = [line.split("\t") for line in proc.stdout.splitlines()
                if line.strip()]
        for row in rows:
            self.assertEqual(len(row), 4, msg=row)
        names = [r[1] for r in rows]
        self.assertEqual(len(names), len(set(names)), msg="canarios duplicados")
        self.assertEqual(len(names), 22)
        self.assertEqual(set(names), REQUIRED)

        doc = json.loads(CANARIES.read_text(encoding="utf-8"))
        family_of = {}
        for fam, spec in doc["families"].items():
            for item in spec["canaries"]:
                name = item if isinstance(item, str) else item["name"]
                family_of.setdefault(name, set()).add(fam)
        by_family = {}
        for fam, name, attr, kind in rows:
            self.assertIn(name, family_of, msg=f"{name} ausente del registro")
            self.assertIn(fam, family_of[name],
                          msg=f"{name} no pertenece a {fam}")
            self.assertEqual(attr, name)
            self.assertIn(kind, ("library", "binary"))
            by_family.setdefault(fam, []).append(name)
        self.assertEqual(set(by_family),
                         {"bibliotecas", "cli", "compiladores", "editores",
                          "lenguajes", "multimedia", "red", "shells"})
        for fam, members in by_family.items():
            self.assertGreaterEqual(len(members), 2, msg=fam)
            self.assertLessEqual(len(members), 3, msg=fam)
        # Cada canario del registro declarado en s2_canaries no obliga a estar
        # aquí, pero los seleccionados de s2 sí deben conservar su nombre real.
        for name in ("libiconv", "openssl", "zlib", "python", "bash"):
            self.assertIn(name, names)

    def test_script_contratos_fail_closed_y_carga_real(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for token in (
                "--max-jobs 0",
                "--no-link",
                "--no-write-lock-file",
                "--print-out-paths",
                'nix eval --raw "termux#${attr}.outPath"',
                "LD_DEBUG=libs",
                "/proc/self/maps",
                "env -i",
                "android-canaries-evidence.json",
                "android-canaries-logs",
                "CANARIES_RUN",
                "GITHUB_RUN_ID",
                "CANARIES_DATE",
                "RESULTADO: FAILS=",
                "docs/evidence/m20/canaries-"):
            self.assertIn(token, text, msg=token)
        # Toda invocación real de nix build (multilínea incluida) debe impedir
        # builds locales con --max-jobs 0.
        cmds = re.findall(r"timeout[^\n]*nix build(?:[^\n]*\\\n[^\n]*)*",
                          text)
        self.assertTrue(cmds)
        for cmd in cmds:
            self.assertIn("--max-jobs 0", cmd, msg=cmd)
        # No se simula PASS: el script solo lo imprime desde record_and_print.
        self.assertGreaterEqual(text.count("EX_STATUS=pass"), 10)
        self.assertIn("if [ -z \"$run_id\" ]", text)
        self.assertIn("if [ -z \"$run_date\" ]", text)
        self.assertIn('if [ "$arch" != "x86_64" ]', text)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if yaml is None:
            raise unittest.SkipTest("PyYAML no disponible para parsear YAML")
        cls.doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        cls.on = cls.doc.get("on") or cls.doc.get(True)
        cls.steps = cls.doc["jobs"]["emulator"]["steps"]

    def step_named(self, name):
        for step in self.steps:
            if step.get("name") == name:
                return step
        self.fail(f"paso no encontrado: {name}")

    def test_yaml_parsea_y_mode_canaries_presente(self):
        mode = self.on["workflow_dispatch"]["inputs"]["mode"]
        self.assertIn("canaries", mode["options"])
        self.assertIn("canaries", mode["description"])

    def test_workflow_pasos_canaries_y_artefactos(self):
        run_step = self.step_named("Run catalog canaries inside Termux")
        self.assertEqual(run_step.get("if"), "inputs.mode == 'canaries'")
        run_text = run_step["run"]
        self.assertIn("ci/android-canaries.sh", run_text)
        self.assertIn("timeout 5400", run_text)
        self.assertIn("GITHUB_RUN_ID", run_text)
        self.assertIn("canaries.log", run_text)
        self.assertIn("files/home/android-canaries.sh", run_text)

        push = self.step_named("Push CI scripts")["run"]
        self.assertIn("catalog/canaries.json", push)
        self.assertIn("files/home/canaries.json", push)
        self.assertIn("ci/android-*.sh", push)

        extract = self.step_named("Extract canaries evidence")
        self.assertIn("inputs.mode == 'canaries'", extract.get("if", ""))
        ext_text = extract["run"]
        for token in ("adb exec-out", "android-canaries-evidence.json",
                      "android-canaries-logs.tar.gz",
                      "$RUNNER_TEMP/canaries-evidence.json",
                      "$RUNNER_TEMP/canaries-logs.tar.gz"):
            self.assertIn(token, ext_text)

        upload = self.step_named("Upload evidence")["with"]["path"]
        for name in ("canaries.log", "canaries-evidence.json",
                     "canaries-logs.tar.gz"):
            self.assertIn("${{ runner.temp }}/" + name, upload)

        validate = self.step_named(
            "Validate API/page_size and resolve system image")
        validate_step = validate["run"]
        self.assertIn("mode=canaries exige page_size=4k", validate_step)
        self.assertEqual(validate["env"]["MODE"], "${{ inputs.mode }}")

    def test_scripts_android_push_incluye_canaries(self):
        push = self.step_named("Push CI scripts")["run"]
        self.assertIn("for f in ci/android-*.sh ci/s2-*.sh", push)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def list_canaries(self):
        proc = run(["bash", str(SCRIPT), "--list-canaries"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return [line.split("\t") for line in proc.stdout.splitlines()
                if line.strip()]

    def store_path(self, name, version):
        digest = hashlib.sha256(f"{name}-{version}".encode()).hexdigest()
        return (f"/data/data/com.termux/files/usr/nix/store/"
                f"{digest[:32]}-termux-{name}-{version}-x86_64")

    def render(self, records, run_id="9001", date="2026-12-18",
               arch=ARCH, out=None):
        out = out or (self.tmp / "evidence.json")
        if out.exists():
            out.unlink()
        proc = run([
            "bash", str(SCRIPT), "--render-manifest", str(records),
            str(out), run_id, date, arch,
        ])
        return proc, out

    def write_records(self, rows, name="records.tsv"):
        path = self.tmp / name
        lines = []
        for row in rows:
            fields = list(row)
            while len(fields) < 9:
                fields.append("")
            lines.append("\t".join(fields[:9]))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_render_manifest_valido_y_compatible_con_validador(self):
        doc = json.loads(CANARIES.read_text(encoding="utf-8"))
        declared = {}
        for fam in doc["families"].values():
            for item in fam["canaries"]:
                if isinstance(item, dict) and "version" in item:
                    declared[item["name"]] = item["version"]
        rows = []
        paths = {}
        versions = {}
        for fam, name, attr, kind in self.list_canaries():
            version = declared.get(name, "1.0")
            sp = self.store_path(name, version)
            paths[name] = sp
            versions[name] = version
            if name == "zsh":
                rows.append([name, "executable", "fail", "1", "", sp,
                             "nix build termux#zsh", "fallo fixture",
                             f"android-canaries-logs/{name}.log"])
                rows.append([name, "functional", "skip", "1", "", sp,
                             "depende de executable", "omitido",
                             f"android-canaries-logs/{name}.log"])
            elif name == "nano":
                rows.append([name, "executable", "pass", "0", sp, sp,
                             "nano --version", "",
                             f"android-canaries-logs/{name}.log"])
                rows.append([name, "functional", "skip", "0", sp, sp,
                             "nano no headless", "sin modo headless",
                             f"android-canaries-logs/{name}.log"])
            else:
                rows.append([name, "executable", "pass", "0", sp, sp,
                             f"{name} --version", "",
                             f"android-canaries-logs/{name}.log"])
                rows.append([name, "functional", "pass", "0", sp, sp,
                             f"{name} operación", "",
                             f"android-canaries-logs/{name}.log"])
        records = self.write_records(rows)
        proc, out = self.render(records)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        manifest = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["id"], "canaries-x86_64-9001")
        self.assertEqual(manifest["arch"], ARCH)
        self.assertEqual(manifest["run"], "9001")
        self.assertEqual(manifest["date"], "2026-12-18")
        self.assertEqual(len(manifest["entries"]), 22)
        hello = manifest["entries"]["hello"]
        self.assertEqual(hello["executable"]["status"], "pass")
        self.assertEqual(hello["functional"]["status"], "pass")
        self.assertEqual(
            hello["functional"]["evidence"],
            "docs/evidence/m20/canaries-x86_64-9001.log#hello.functional")
        self.assertEqual(hello["executable"]["run"], "9001")
        self.assertEqual(hello["executable"]["arch"], ARCH)
        self.assertEqual(hello["executable"]["outPath"], paths["hello"])
        self.assertEqual(manifest["entries"]["zsh"]["executable"]["status"],
                         "fail")
        self.assertEqual(manifest["entries"]["nano"]["functional"]["status"],
                         "skip")

        # Fixture offline del checkpoint/índice y validación real con el CLI.
        checkpoint = self.tmp / "catalog-done-x86_64.tsv"
        cp_rows = []
        index = self.tmp / "index"
        index.mkdir()
        for fam, name, attr, kind in self.list_canaries():
            sp = paths[name]
            version = versions[name]
            sha = hashlib.sha256(f"sha-{name}".encode()).hexdigest()
            cp_rows.append("\t".join([
                name, sp, ARCH, version, sha, "rev1", ""]))
            h = sp.rsplit("/", 1)[-1].split("-", 1)[0]
            narinfo = "\n".join([
                f"StorePath: {sp}",
                f"URL: https://example.invalid/cache/{ARCH}/{h}.nar.xz",
                "Compression: xz",
                "NarHash: sha256:" + "0" * 52,
                "NarSize: 1",
                "FileHash: sha256:" + "1" * 52,
                "FileSize: 1",
                "",
            ])
            (index / f"{h}.narinfo").write_text(narinfo, encoding="utf-8")
        checkpoint.write_text("\n".join(cp_rows) + "\n", encoding="utf-8")

        only = ",".join(name for _f, name, _a, _k in self.list_canaries())
        vproc = run([
            "python3", str(VALIDATOR), "--arch", ARCH,
            "--checkpoint", str(checkpoint), "--index", str(index),
            "--evidence", str(out), "--canaries", str(CANARIES),
            "--only", only,
        ])
        self.assertEqual(vproc.returncode, 0,
                         msg=vproc.stdout + vproc.stderr)
        report = json.loads(vproc.stdout)
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["contradictions"], 0)
        pkgs = report["packages"]
        self.assertEqual(pkgs["hello"]["state"], "functional")
        self.assertTrue(pkgs["hello"]["layers"]["executable"]["ok"])
        self.assertTrue(pkgs["hello"]["layers"]["functional"]["ok"])
        self.assertEqual(pkgs["nano"]["state"], "executable")
        self.assertTrue(pkgs["nano"]["layers"]["executable"]["ok"])
        self.assertFalse(pkgs["nano"]["layers"]["functional"]["ok"])
        self.assertEqual(pkgs["zsh"]["state"], "installable")
        self.assertFalse(pkgs["zsh"]["layers"]["executable"]["ok"])
        self.assertEqual(report["summary"]["by_state"]["functional"], 20)
        self.assertEqual(report["summary"]["by_state"]["executable"], 1)
        self.assertEqual(report["summary"]["by_state"]["installable"], 1)

    def test_render_manifest_fail_closed(self):
        sp = self.store_path("hello", "1.0")
        base_rows = [
            ["hello", "executable", "pass", "0", sp, sp, "hello --version",
             "", "android-canaries-logs/hello.log"],
            ["hello", "functional", "pass", "0", sp, sp, "hello",
             "", "android-canaries-logs/hello.log"],
            ["jq", "executable", "pass", "0", sp, sp, "jq --version",
             "", "android-canaries-logs/jq.log"],
            ["jq", "functional", "pass", "0", sp, sp, "jq -n",
             "", "android-canaries-logs/jq.log"],
        ]
        records = self.write_records(base_rows)
        proc, out = self.render(records)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertTrue(out.exists())

        cases = {
            "status_vacio": (lambda r: r[0].__setitem__(2, ""), "9001",
                             "2026-12-18", ARCH),
            "status_invalido": (lambda r: r[0].__setitem__(2, "ok"), "9001",
                                "2026-12-18", ARCH),
            "kind_invalido": (lambda r: r[0].__setitem__(1, "other"), "9001",
                              "2026-12-18", ARCH),
            "pass_out_vacio": (lambda r: r[0].__setitem__(4, ""), "9001",
                               "2026-12-18", ARCH),
            "pass_out_distinto": (lambda r: r[0].__setitem__(4, sp + "-x"),
                                  "9001", "2026-12-18", ARCH),
            "pass_rc_no_cero": (lambda r: r[0].__setitem__(3, "1"), "9001",
                                "2026-12-18", ARCH),
            "pass_sin_operacion": (lambda r: r[0].__setitem__(6, ""), "9001",
                                   "2026-12-18", ARCH),
            "falta_functional": (lambda r: r.pop(1), "9001",
                                 "2026-12-18", ARCH),
            "run_vacio": (lambda r: None, "", "2026-12-18", ARCH),
            "date_vacio": (lambda r: None, "9001", "", ARCH),
            "arch_invalida": (lambda r: None, "9001", "2026-12-18", "mips"),
            "arch_vacia": (lambda r: None, "9001", "2026-12-18", ""),
        }
        for label, (mutate, run_id, date, arch) in cases.items():
            with self.subTest(label=label):
                rows = [list(r) for r in base_rows]
                mutate(rows)
                path = self.write_records(rows, name=f"{label}.tsv")
                out_file = self.tmp / f"{label}.json"
                proc, out = self.render(
                    path, run_id=run_id, date=date, arch=arch,
                    out=out_file)
                self.assertNotEqual(proc.returncode, 0,
                                    msg=f"{label}: debió fallar cerrado")
                self.assertFalse(out_file.exists(),
                                 msg=f"{label}: no debe escribir manifiesto")


if __name__ == "__main__":
    unittest.main()
