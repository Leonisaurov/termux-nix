#!/usr/bin/env python3
"""Tests estáticos/fixtures del modo AVD focalizado `canaries` (M20).

No ejecuta AVD, Nix ni builds: valida sintaxis bash, el workflow, la lista de
canarios contra catalog/canaries.json, el manifiesto generado por
ci/android-canaries.sh --render-manifest (incluido fail-closed) y su
compatibilidad con scripts/validate-catalog.py --evidence usando fixtures
locales deterministas.
"""
import ctypes.util
import hashlib
import json
import os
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
        # La sonda usa os.RTLD_* (ctypes no expone RTLD_NOW en CPython 3.14).
        self.assertIn("import os", text)
        self.assertIn('getattr(os, "RTLD_NOW"', text)
        self.assertIn('getattr(os, "RTLD_GLOBAL"', text)
        self.assertNotIn("ctypes.RTLD_NOW", text)
        self.assertNotIn("ctypes.RTLD_GLOBAL", text)

    def test_rutas_corregidas_vim_neovim_cmake_libiconv_y_entorno(self):
        text = SCRIPT.read_text(encoding="utf-8")
        # libiconv: símbolos GNU libiconv_* con fallback iconv_*, y executable
        # separado de la operación funcional (solo carga/maps/símbolos).
        self.assertIn('("libiconv_open", "iconv_open")', text)
        self.assertIn('("libiconv", "iconv")', text)
        self.assertIn('("libiconv_close", "iconv_close")', text)
        self.assertIn("exec-ok libiconv loaded=", text)
        self.assertIn("functional-ok libiconv iso8859-1->utf8=ok", text)
        # cmake: PREFIX del sysroot del catálogo para api-level.h y PREFIX real
        # en el entorno aislado general.
        self.assertIn('"PREFIX=$PREFIX"', text)
        self.assertIn('"TERMUX_PREFIX=$PREFIX"', text)
        self.assertIn("helper_out ndk-sysroot", text)
        self.assertIn("include/android/api-level.h", text)
        self.assertIn('"PREFIX=$cmake_prefix"', text)
        self.assertIn('"TERMUX_PREFIX=$cmake_prefix"', text)
        self.assertIn('"TERMUX__PREFIX=$cmake_prefix"', text)
        # vim: binario real libexec/vim/vim (bin/vim lo crea postinst) + runtime.
        self.assertIn("find_out_exec()", text)
        self.assertIn("libexec/vim/vim", text)
        self.assertIn("share/vim/vim*", text)
        self.assertIn('"VIMRUNTIME=$vim_rt"', text)
        self.assertNotIn('find_out_bin "$out" vim', text)
        # neovim: binario real libexec/nvim/nvim + runtime + libluajit del cierre.
        self.assertIn("libexec/nvim/nvim", text)
        self.assertIn("share/nvim/runtime", text)
        self.assertIn("lib/libluajit.so", text)
        self.assertIn("LD_PRELOAD=$PREFIX/lib/libtermux-exec.so:$luajit_lib", text)
        self.assertNotIn('find_out_bin "$out" nvim neovim', text)

    def test_preflight_confianza_antes_de_builds(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("preflight_trust()", text)
        self.assertIn("nix config show require-sigs", text)
        self.assertIn("nix config show trusted-public-keys", text)
        self.assertIn("nix config show substituters", text)
        self.assertIn("require-sigs=true", text)
        self.assertIn("check_preflight_binding", text)
        self.assertIn("keys/cache-public.key", text)
        self.assertIn("CANARIES_CACHE_URL", text)
        self.assertIn("https://leonisaurov.github.io/termux-nix/cache/$arch", text)
        self.assertIn("trusted-public-keys no coincide exactamente", text)
        self.assertIn("substituters no incluye la cache esperada", text)
        self.assertIn("parse_tokens", text)
        self.assertIn("comillas/escape sin cerrar", text)
        self.assertIn("if ! preflight_trust; then", text)
        self.assertIn("fail_all_global \"preflight de confianza Nix falló", text)
        self.assertLess(text.index("if ! preflight_trust; then"),
                        text.index("# --------------------------------------------------- fase 1: materialización --"))


class PreflightBindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, name, text):
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def check(self, tpk_text, subs_text, key_text="termux-catalog:AbC+dEf/123=",
              url="https://leonisaurov.github.io/termux-nix/cache/x86_64"):
        tpk = self.write("tpk.out", tpk_text)
        subs = self.write("subs.out", subs_text)
        key = self.write("cache-public.key", key_text + "\n")
        return run(["bash", str(SCRIPT), "--check-preflight-config",
                    str(tpk), str(subs), str(key), url])

    def test_binding_acepta_comillas_y_url_cache(self):
        p = self.check(
            'trusted-public-keys = "termux-catalog:AbC+dEf/123="\n',
            'substituters = "https://leonisaurov.github.io/termux-nix/cache/x86_64"\n')
        self.assertEqual(p.returncode, 0, msg=p.stdout + p.stderr)
        self.assertIn("trusted-public-keys coincide", p.stdout)
        self.assertIn("substituters incluye", p.stdout)
        # Varias líneas / espacios y slash final normalizado.
        p2 = self.check(
            'trusted-public-keys = termux-catalog:AbC+dEf/123=\n',
            "substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64/\n")
        self.assertEqual(p2.returncode, 0, msg=p2.stdout + p2.stderr)

    def test_binding_rechaza_clave_o_cache_distinta(self):
        base_subs = 'substituters = "https://leonisaurov.github.io/termux-nix/cache/x86_64"\n'
        base_keys = 'trusted-public-keys = "termux-catalog:AbC+dEf/123="\n'
        p = self.check('trusted-public-keys = "otra:AbC+dEf/123="\n', base_subs)
        self.assertNotEqual(p.returncode, 0)
        p2 = self.check(base_keys, 'substituters = "https://evil.invalid/cache/x86_64"\n')
        self.assertNotEqual(p2.returncode, 0)
        p3 = self.check(base_keys + 'trusted-public-keys = "extra:xyz1234567890"\n',
                        base_subs)
        self.assertNotEqual(p3.returncode, 0)
        p4 = self.check(base_keys, base_subs,
                        url="https://leonisaurov.github.io/termux-nix/cache/aarch64/")
        self.assertNotEqual(p4.returncode, 0)
        p5 = self.check('trusted-public-keys = "termux-catalog:AbC+dEf/123="\n',
                        'substituters = "https://leonisaurov.github.io/termux-nix/cache/x86_64"\n',
                        key_text="termux-catalog:AbC+dEf/123=\nlinea-rara")
        self.assertNotEqual(p5.returncode, 0)


class ProbeLibTests(unittest.TestCase):
    def host_lib(self, soname_query):
        name = ctypes.util.find_library(soname_query)
        if not name:
            return None
        if "/" in name and Path(name).exists():
            return Path(name)
        for d in ("/lib/x86_64-linux-gnu", "/usr/lib/x86_64-linux-gnu",
                  "/lib64", "/usr/lib64", "/lib", "/usr/lib"):
            cand = Path(d) / name
            if cand.exists():
                return cand
        proc = run(["ldconfig", "-p"])
        for line in proc.stdout.splitlines():
            if name in line and "=>" in line:
                cand = Path(line.split("=>", 1)[1].strip())
                if cand.exists():
                    return cand
        return None

    def host_libz(self):
        return self.host_lib("z")

    def test_probe_lib_host_misma_sonda_maps_y_funcional(self):
        lib = self.host_libz()
        if lib is None:
            self.skipTest("libz del host no disponible (ctypes.util.find_library)")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out_log = Path(tmp.name) / "probe.log"
        proc = run(["bash", str(SCRIPT), "--probe-lib", str(lib),
                    "--out", str(out_log)])
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertTrue(out_log.exists())
        text = out_log.read_text(encoding="utf-8")
        self.assertIn("probe-lib=", text)
        self.assertIn("ld_debug=libs", text)
        self.assertIn("exec-ok zlib", text)
        self.assertIn("functional-ok zlib", text)
        self.assertIn("maps=ok", text)
        self.assertIn("exec_rc=0 functional_rc=0", text)

    def test_probe_lib_host_iconv_mismo_code_path(self):
        lib = self.host_lib("iconv")
        kind_args = []
        if lib is None:
            # En hosts sin libiconv se ejerce el mismo código con iconv_* de
            # libc mediante --kind libiconv (skip explícito si tampoco hay).
            lib = self.host_lib("c")
            kind_args = ["--kind", "libiconv"]
        if lib is None:
            self.skipTest("ni libiconv ni libc del host disponibles")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out_log = Path(tmp.name) / "probe-iconv.log"
        proc = run(["bash", str(SCRIPT), "--probe-lib", str(lib),
                    *kind_args, "--out", str(out_log)])
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        text = out_log.read_text(encoding="utf-8")
        self.assertIn("exec-ok libiconv loaded=", text)
        self.assertIn("symbols=", text)
        self.assertIn("maps=ok", text)
        self.assertIn("functional-ok libiconv iso8859-1->utf8=ok", text)
        self.assertIn("exec_rc=0 functional_rc=0", text)

    def test_probe_lib_fail_closed_ausente_o_no_so(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proc = run(["bash", str(SCRIPT), "--probe-lib",
                    str(Path(tmp.name) / "no-existe-libz.so.1")])
        self.assertNotEqual(proc.returncode, 0)
        fake = Path(tmp.name) / "libz.so.9"
        fake.write_text("no es una biblioteca ELF\n", encoding="utf-8")
        proc2 = run(["bash", str(SCRIPT), "--probe-lib", str(fake)])
        self.assertNotEqual(proc2.returncode, 0)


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
        self.assertIn("keys/cache-public.key", push)
        self.assertIn("files/home/cache-public.key", push)
        self.assertIn("ci/android-*.sh", push)

        extract = self.step_named("Extract canaries evidence")
        self.assertIn("inputs.mode == 'canaries'", extract.get("if", ""))
        ext_text = extract["run"]
        for token in ("adb exec-out", "android-canaries-evidence.json",
                      "android-canaries-logs.tar.gz",
                      "android-canaries-pkg-update.log",
                      "$RUNNER_TEMP/canaries-evidence.json",
                      "$RUNNER_TEMP/canaries-logs.tar.gz",
                      "$RUNNER_TEMP/canaries-pkg-update.log",
                      "canaries-x86_64-${GITHUB_RUN_ID}.log",
                      "docs/evidence/m20/", "extract_fail=1", "exit 1"):
            self.assertIn(token, ext_text)
        self.assertNotIn("|| true", ext_text)
        self.assertIn("FAIL: evidencia de canarios incompleta", ext_text)

        upload = self.step_named("Upload evidence")["with"]["path"]
        for name in ("canaries.log", "canaries-evidence.json",
                     "canaries-logs.tar.gz", "canaries-pkg-update.log",
                     "${{ runner.temp }}/canaries-x86_64-${{ github.run_id }}.log"):
            self.assertIn(name if name.startswith("${{") else
                          "${{ runner.temp }}/" + name, upload)

    def test_extract_canaries_falla_si_adb_falla(self):
        extract = self.step_named("Extract canaries evidence")["run"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        bindir = base / "bin"
        runner = base / "runner"
        bindir.mkdir()
        runner.mkdir()
        (runner / "canaries.log").write_text("salida\n", encoding="utf-8")
        fake_adb = bindir / "adb"
        fake_adb.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        fake_adb.chmod(0o755)
        env = dict(os.environ)
        env["PATH"] = f"{bindir}:{env.get('PATH', '')}"
        env["RUNNER_TEMP"] = str(runner)
        proc = run(["bash", "-c", extract], env=env)
        self.assertNotEqual(proc.returncode, 0,
                            msg="extract debe fallar si adb falla")
        self.assertFalse((runner / "canaries-evidence.json").exists())
        self.assertFalse((runner / "canaries-logs.tar.gz").exists())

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
               arch=ARCH, out=None, store=None):
        out = out or (self.tmp / "evidence.json")
        if out.exists():
            out.unlink()
        cmd = [
            "bash", str(SCRIPT), "--render-manifest", str(records),
            str(out), run_id, date, arch,
        ]
        if store is not None:
            cmd.append(store)
        proc = run(cmd)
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

    def test_render_manifest_store_configurado(self):
        custom = "/opt/canary-store"
        sp = custom + "/" + "b" * 32 + "-termux-hello-1.0-x86_64"
        rows = [
            ["hello", "executable", "pass", "0", sp, sp, "hello --version",
             "", "android-canaries-logs/hello.log"],
            ["hello", "functional", "pass", "0", sp, sp, "hello",
             "", "android-canaries-logs/hello.log"],
        ]
        records = self.write_records(rows)
        proc, out = self.render(records, store=custom,
                                out=self.tmp / "custom-ok.json")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertTrue(out.exists())
        # El mismo outPath fuera del store por defecto debe rechazarse.
        proc2, out2 = self.render(records, out=self.tmp / "custom-bad.json")
        self.assertNotEqual(proc2.returncode, 0)
        self.assertFalse(out2.exists())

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

        sp2 = self.store_path("hello", "2.0")
        other_store = "/nix/store/" + "a" * 32 + "-termux-hello-1.0-x86_64"
        store = "/data/data/com.termux/files/usr/nix/store"
        tail = sp.rsplit("/", 1)[-1]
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
            "pass_out_otro_store": (
                lambda r: (r[0].__setitem__(4, other_store),
                           r[0].__setitem__(5, other_store)),
                "9001", "2026-12-18", ARCH),
            "pass_out_parent_escape": (
                lambda r: (r[0].__setitem__(4, store + "/../../evil"),
                           r[0].__setitem__(5, store + "/../../evil")),
                "9001", "2026-12-18", ARCH),
            "pass_expected_parent_escape": (
                lambda r: r[0].__setitem__(5, store + "/../../evil"),
                "9001", "2026-12-18", ARCH),
            "pass_out_dot_component": (
                lambda r: (r[0].__setitem__(4, store + "/./" + tail),
                           r[0].__setitem__(5, store + "/./" + tail)),
                "9001", "2026-12-18", ARCH),
            "pass_out_double_slash": (
                lambda r: (r[0].__setitem__(4, store + "//" + tail),
                           r[0].__setitem__(5, store + "//" + tail)),
                "9001", "2026-12-18", ARCH),
            "pass_out_hash_invalido": (
                lambda r: (r[0].__setitem__(
                    4, store + "/" + "z" * 31 + "-termux-hello"),
                    r[0].__setitem__(
                        5, store + "/" + "z" * 31 + "-termux-hello")),
                "9001", "2026-12-18", ARCH),
            "pass_expected_distinto": (lambda r: r[0].__setitem__(5, sp2),
                                       "9001", "2026-12-18", ARCH),
            "pass_expected_vacio": (lambda r: r[0].__setitem__(5, ""),
                                    "9001", "2026-12-18", ARCH),
            "pass_rc_no_cero": (lambda r: r[0].__setitem__(3, "1"), "9001",
                                "2026-12-18", ARCH),
            "pass_sin_operacion": (lambda r: r[0].__setitem__(6, ""), "9001",
                                   "2026-12-18", ARCH),
            "func_pass_exec_fail": (
                lambda r: (r[0].__setitem__(2, "fail"),
                           r[0].__setitem__(3, "1")),
                "9001", "2026-12-18", ARCH),
            "func_pass_exec_skip": (
                lambda r: (r[0].__setitem__(2, "skip"),
                           r[0].__setitem__(3, "0")),
                "9001", "2026-12-18", ARCH),
            "fail_out_fuera_store": (
                lambda r: (r[0].__setitem__(2, "fail"),
                           r[0].__setitem__(4, "/tmp/falso")),
                "9001", "2026-12-18", ARCH),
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
