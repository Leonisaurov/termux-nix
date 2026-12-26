#!/usr/bin/env python3
"""Seguridad y paridad del atajo Python `mode_rollback_simple`.

Compara el rollback con el fast path Python (TERMUX_NIX_ACTIVATE_PYTHON=1)
contra el fallback Bash (TERMUX_NIX_ACTIVATE_PYTHON=0) en journals simples,
complejos, corruptos y estados de activación interrumpida, usando prefijos y
journals sintéticos en directorios temporales.
"""
import base64
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"
HEADER = "kind\tpath\tsource\tsha256\tbackup"
BACKENDS = ("fast", "slow")


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


class RollbackSafetyBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def make_root(self, tag):
        root = self.base / tag
        prefix = root / "prefix"
        (prefix / "bin").mkdir(parents=True)
        store = prefix / "nix" / "store"
        store.mkdir(parents=True)
        journal = root / "activation.tsv"
        return {"root": root, "prefix": prefix, "store": store,
                "journal": journal}

    def make_generation(self, root, name, files):
        gen = root["store"] / name
        for rel, content in files.items():
            path = gen / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        return gen

    def write_journal(self, root, lines):
        root["journal"].write_text("\n".join(lines) + "\n")

    def env_for(self, root, backend, fault=None):
        env = {**os.environ}
        env.pop("TERMUX_NIX_FAULT_AT", None)
        env.pop("TERMUX_NIX_ACTIVATE_PYTHON", None)
        env["PREFIX"] = str(root["prefix"])
        env["TERMUX_NIX_ACTIVATE_PYTHON"] = "1" if backend == "fast" else "0"
        env["TERMUX_NIX_ACTIVATE_PYTHON_LOG"] = str(root["root"] / "python.log")
        if fault:
            env["TERMUX_NIX_FAULT_AT"] = fault
        return env

    def run_engine(self, root, backend, args, fault=None):
        proc = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(root["prefix"]),
             "--journal", str(root["journal"]), *args],
            env=self.env_for(root, backend, fault),
            capture_output=True, text=True, check=False, timeout=120)
        log = root["root"] / "python.log"
        if fault is None:
            if backend == "fast":
                self.assertTrue(
                    log.exists() and log.read_text().strip(),
                    f"backend Python no se activó:\n{proc.stderr}")
            else:
                self.assertFalse(
                    log.exists(),
                    f"backend Bash cayó silenciosamente a Python:\n{proc.stderr}")
        return proc

    def rollback(self, root, backend, fault=None):
        return self.run_engine(root, backend, ["--rollback"], fault=fault)

    def activate(self, root, backend, gen, *args):
        return self.run_engine(root, backend, ["--generation", str(gen), *args])

    def normalize(self, text, root):
        return (text.replace(str(root["prefix"]), "<PREFIX>")
                    .replace(str(root["store"]), "<STORE>")
                    .replace(str(root["root"]), "<RUN>"))

    def snapshot(self, root):
        prefix = root["prefix"]
        out = {}
        for dirpath, dirnames, filenames in os.walk(prefix):
            rel_dir = os.path.relpath(dirpath, prefix)
            if rel_dir == "nix" or rel_dir.startswith("nix/"):
                dirnames[:] = []
                continue
            for name in list(dirnames):
                path = Path(dirpath) / name
                rel = str(path.relative_to(prefix))
                if path.is_symlink():
                    out[rel] = ("L", self.normalize(
                        os.readlink(path), root))
                    dirnames.remove(name)
                else:
                    out[rel] = ("D",)
            for name in filenames:
                path = Path(dirpath) / name
                rel = str(path.relative_to(prefix))
                if path.is_symlink():
                    out[rel] = ("L", self.normalize(
                        os.readlink(path), root))
                elif path.is_file():
                    out[rel] = ("F", path.read_bytes())
                else:
                    out[rel] = ("O",)
        return out

    def result_of(self, root, proc):
        return (proc.returncode, self.snapshot(root),
                self.normalize(proc.stderr, root),
                root["journal"].exists())

    def run_both(self, tag, setup):
        """Ejecuta rollback en ambos backends con el mismo fixture lógico."""
        results = {}
        roots = {}
        for backend in BACKENDS:
            root = self.make_root(f"{tag}-{backend}")
            setup(root)
            proc = self.rollback(root, backend)
            roots[backend] = root
            results[backend] = self.result_of(root, proc)
        self.assertEqual(results["fast"], results["slow"])
        return roots, results


class RollbackSimpleTests(RollbackSafetyBase):
    def test_symlink_removed_preserved_when_changed_or_missing(self):
        def setup(root):
            external = root["root"] / "external-tool"
            external.write_text("ext\n")
            gen = self.make_generation(root, "gen", {"bin/tool": "t\n"})
            (root["prefix"] / "bin/ok").symlink_to(gen / "bin/tool")
            (root["prefix"] / "bin/changed").symlink_to(external)
            self.write_journal(root, [
                HEADER,
                f"symlink\t{root['prefix']}/bin/ok\t{gen}/bin/tool\t-\t-",
                f"symlink\t{root['prefix']}/bin/changed\t{gen}/bin/tool\t-\t-",
                f"symlink\t{root['prefix']}/bin/missing\t{gen}/bin/tool\t-\t-",
            ])

        roots, results = self.run_both("symlink-matrix", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertNotIn("bin/ok", tree)
        self.assertEqual(tree["bin/changed"], ("L", "<RUN>/external-tool"))
        self.assertNotIn("bin/missing", tree)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/changed", stderr)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/missing", stderr)

    def test_unlink_restores_source_and_preserves_existing_path(self):
        def setup(root):
            gen = self.make_generation(root, "gen", {"bin/tool": "t\n"})
            (root["prefix"] / "bin/taken").write_text("user\n")
            (root["prefix"] / "bin/dangling").symlink_to(
                root["root"] / "does-not-exist")
            self.write_journal(root, [
                HEADER,
                f"unlink\t{root['prefix']}/bin/restore\t{gen}/bin/tool\t-\t-",
                f"unlink\t{root['prefix']}/bin/taken\t{gen}/bin/tool\t-\t-",
                f"unlink\t{root['prefix']}/bin/dangling\t{gen}/bin/tool\t-\t-",
            ])

        roots, results = self.run_both("unlink-matrix", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertEqual(tree["bin/restore"][0], "L")
        self.assertIn("nix/store/gen/bin/tool", tree["bin/restore"][1])
        self.assertEqual(tree["bin/taken"], ("F", b"user\n"))
        self.assertEqual(tree["bin/dangling"], ("L", "<RUN>/does-not-exist"))
        self.assertIn("se conserva (cambió): <PREFIX>/bin/taken", stderr)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/dangling", stderr)

    def test_relink_restores_old_target_and_preserves_external_change(self):
        def setup(root):
            external = root["root"] / "external-tool"
            external.write_text("ext\n")
            gen_a = self.make_generation(root, "gen-a", {"bin/tool": "a\n"})
            gen_b = self.make_generation(root, "gen-b", {"bin/tool": "b\n"})
            (root["prefix"] / "bin/restore").symlink_to(gen_b / "bin/tool")
            (root["prefix"] / "bin/changed").symlink_to(external)
            self.write_journal(root, [
                HEADER,
                f"relink\t{root['prefix']}/bin/restore\t{gen_b}/bin/tool"
                f"\t-\t{gen_a}/bin/tool",
                f"relink\t{root['prefix']}/bin/changed\t{gen_b}/bin/tool"
                f"\t-\t{gen_a}/bin/tool",
                f"relink\t{root['prefix']}/bin/missing\t{gen_b}/bin/tool"
                f"\t-\t{gen_a}/bin/tool",
            ])

        roots, results = self.run_both("relink-matrix", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertEqual(tree["bin/restore"][0], "L")
        self.assertIn("nix/store/gen-a/bin/tool", tree["bin/restore"][1])
        self.assertEqual(tree["bin/changed"], ("L", "<RUN>/external-tool"))
        self.assertNotIn("bin/missing", tree)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/changed", stderr)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/missing", stderr)

    def test_relink_dash_backup_parity(self):
        # El centinela '-' no está soportado como "sin backup" en relink:
        # ambas rutas lo tratan como destino literal. Se verifica paridad.
        def setup(root):
            gen = self.make_generation(root, "gen", {"bin/tool": "t\n"})
            (root["prefix"] / "bin/tool").symlink_to(gen / "bin/tool")
            self.write_journal(root, [
                HEADER,
                f"relink\t{root['prefix']}/bin/tool\t{gen}/bin/tool\t-\t-",
            ])

        roots, results = self.run_both("relink-dash", setup)
        rc, tree, _stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertEqual(tree["bin/tool"], ("L", "-"))

    def test_dir_records_rmdir_empty_and_keep_nonempty(self):
        def setup(root):
            (root["prefix"] / "d/e").mkdir(parents=True)
            (root["prefix"] / "keep/sub").mkdir(parents=True)
            (root["prefix"] / "keep/sub/user.txt").write_text("user\n")
            # Orden real de ensure_dirs: padre antes que hijo; el rollback
            # recorre al revés y así retira primero los hijos.
            self.write_journal(root, [
                HEADER,
                f"dir\t{root['prefix']}/d\t-\t-\t-",
                f"dir\t{root['prefix']}/d/e\t-\t-\t-",
                f"dir\t{root['prefix']}/keep\t-\t-\t-",
                f"dir\t{root['prefix']}/keep/sub\t-\t-\t-",
            ])

        roots, results = self.run_both("dir-cleanup", setup)
        rc, tree, _stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertNotIn("d", tree)
        self.assertNotIn("d/e", tree)
        self.assertEqual(tree["keep/sub/user.txt"], ("F", b"user\n"))

    def test_present_and_collision_records_are_noops(self):
        def setup(root):
            gen = self.make_generation(root, "gen", {
                "bin/tool": "t\n", "bin/other": "o\n"})
            (root["prefix"] / "bin/tool").symlink_to(gen / "bin/tool")
            (root["prefix"] / "bin/other").write_text("APT\n")
            self.write_journal(root, [
                HEADER,
                f"present\t{root['prefix']}/bin/tool\t{gen}/bin/tool\t-\t-",
                f"collision\t{root['prefix']}/bin/other\t{gen}/bin/other"
                f"\t-\t-",
            ])

        roots, results = self.run_both("noop-records", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertEqual(tree["bin/tool"][0], "L")
        self.assertEqual(tree["bin/other"], ("F", b"APT\n"))
        self.assertNotIn("se conserva", stderr)


class RollbackFallbackTests(RollbackSafetyBase):
    def test_parent_symlink_forces_fallback_materialization_parity(self):
        def setup(root):
            gen = self.make_generation(root, "gen", {"etc/tool": "x\n"})
            (root["prefix"] / "etc").symlink_to(gen / "etc")
            self.write_journal(root, [
                HEADER,
                f"symlink\t{root['prefix']}/etc/tool\t{gen}/etc/tool\t-\t-",
            ])

        roots, results = self.run_both("parent-symlink", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertEqual(tree["etc"], ("D",))
        self.assertEqual(tree["etc/tool"], ("F", b"x\n"))
        self.assertIn("directorio materializado: <PREFIX>/etc", stderr)

    def test_complex_record_forces_fallback_parity(self):
        def setup(root):
            gen = self.make_generation(root, "gen", {"bin/tool": "t\n"})
            (root["prefix"] / "bin/tool").symlink_to(gen / "bin/tool")
            etc = root["prefix"] / "etc"
            etc.mkdir()
            (etc / "clean.conf").write_text("new\n")
            (etc / "user.conf").write_text("modified\n")
            self.write_journal(root, [
                HEADER,
                f"symlink\t{root['prefix']}/bin/tool\t{gen}/bin/tool\t-\t-",
                f"conffile-new\t{etc}/clean.conf\t{gen}/bin/tool"
                f"\t{sha256_text('new\n')}\t-",
                f"conffile-new\t{etc}/user.conf\t{gen}/bin/tool"
                f"\t{sha256_text('new\n')}\t-",
            ])

        roots, results = self.run_both("complex-fallback", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertNotIn("bin/tool", tree)
        self.assertNotIn("etc/clean.conf", tree)
        self.assertEqual(tree["etc/user.conf"], ("F", b"modified\n"))
        self.assertIn(
            "conffile modificado, se conserva: <PREFIX>/etc/user.conf",
            stderr)

    def test_corrupt_journals_fallback_parity(self):
        def symlink_cfg(root):
            gen = root["store"] / "gen"
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").write_text("t\n")
            (root["prefix"] / "bin/tool").symlink_to(gen / "bin/tool")
            return gen

        def b64_journal(root):
            gen = root["store"] / "gen"
            enc_path = base64.b64encode(
                str(root["prefix"] / "bin/tool").encode()).decode()
            return [HEADER,
                    f"symlink\tb64:{enc_path}\t{gen}/bin/tool\t-\t-"]

        cases = {
            "bad_header": lambda root: [
                "not-the-header",
                f"symlink\t{root['prefix']}/bin/tool"
                f"\t{root['store']}/gen/bin/tool\t-\t-",
            ],
            "short_fields": lambda root: [
                HEADER,
                f"symlink\t{root['prefix']}/bin/tool"
                f"\t{root['store']}/gen/bin/tool\t-",
            ],
            "unknown_kind": lambda root: [
                HEADER,
                f"bogus\t{root['prefix']}/bin/tool"
                f"\t{root['store']}/gen/bin/tool\t-\t-",
                f"symlink\t{root['prefix']}/bin/tool"
                f"\t{root['store']}/gen/bin/tool\t-\t-",
            ],
            "b64_path": b64_journal,
            "blank_trailing_line": lambda root: [
                HEADER,
                f"symlink\t{root['prefix']}/bin/tool"
                f"\t{root['store']}/gen/bin/tool\t-\t-",
                "",
            ],
            "header_only": lambda root: [HEADER],
        }
        for case, make_lines in cases.items():
            with self.subTest(case=case):
                results = {}
                for backend in BACKENDS:
                    root = self.make_root(f"corrupt-{case}-{backend}")
                    symlink_cfg(root)
                    self.write_journal(root, make_lines(root))
                    proc = self.rollback(root, backend)
                    results[backend] = self.result_of(root, proc)
                self.assertEqual(results["fast"], results["slow"])
                rc, tree, _stderr, journal_exists = results["fast"]
                self.assertEqual(rc, 0)
                self.assertFalse(journal_exists)
                if case == "header_only":
                    self.assertIn("bin/tool", tree)
                elif case == "unknown_kind":
                    self.assertNotIn("bin/tool", tree)

    def test_empty_journal_and_missing_journal(self):
        # Journal vacío: ambos backends lo eliminan sin error.
        results = {}
        for backend in BACKENDS:
            root = self.make_root(f"empty-{backend}")
            root["journal"].write_text("")
            proc = self.rollback(root, backend)
            results[backend] = self.result_of(root, proc)
        self.assertEqual(results["fast"], results["slow"])
        self.assertEqual(results["fast"][0], 0)
        self.assertFalse(results["fast"][3])

        # Journal inexistente: ambos fallan sin mutar el prefijo. El chequeo
        # `[ -f "$file" ] || die "no existe el journal"` de rollback_file es
        # inalcanzable: rollback() llama antes a journal_targets, que en
        # Python lanza traceback (mode_journal) y en Bash falla en la
        # redirección `< "$file"`. Se comprueba rc, estado y que el error
        # nombre el journal en ambos backends.
        missing = {}
        for backend in BACKENDS:
            root = self.make_root(f"missing-{backend}")
            proc = self.rollback(root, backend)
            missing[backend] = (proc.returncode, self.snapshot(root),
                                root["journal"].exists(),
                                self.normalize(proc.stderr, root))
        for backend in BACKENDS:
            self.assertEqual(missing[backend][0], 1)
            self.assertFalse(missing[backend][2])
        self.assertEqual(missing["fast"][1], missing["slow"][1])
        for backend in BACKENDS:
            self.assertIn("<RUN>/activation.tsv", missing[backend][3])

    def test_interrupted_partial_links_rollback_parity(self):
        def setup(root):
            external = root["root"] / "external-tool"
            external.write_text("ext\n")
            gen = self.make_generation(root, "gen", {"bin/tool": "t\n"})
            (root["prefix"] / "newdir").mkdir()
            # Enlace aplicado antes del crash, enlace ausente (crash tras
            # registrar symlink) y enlace cambiado externamente.
            (root["prefix"] / "bin/applied").symlink_to(gen / "bin/tool")
            (root["prefix"] / "bin/changed").symlink_to(external)
            self.write_journal(root, [
                HEADER,
                f"dir\t{root['prefix']}/newdir\t-\t-\t-",
                f"symlink\t{root['prefix']}/bin/applied"
                f"\t{gen}/bin/tool\t-\t-",
                f"symlink\t{root['prefix']}/bin/missing"
                f"\t{gen}/bin/tool\t-\t-",
                f"symlink\t{root['prefix']}/bin/changed"
                f"\t{gen}/bin/tool\t-\t-",
            ])

        roots, results = self.run_both("interrupted", setup)
        rc, tree, stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        self.assertNotIn("bin/applied", tree)
        self.assertNotIn("bin/missing", tree)
        self.assertEqual(tree["bin/changed"], ("L", "<RUN>/external-tool"))
        self.assertNotIn("newdir", tree)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/missing", stderr)
        self.assertIn("se conserva (cambió): <PREFIX>/bin/changed", stderr)


class RollbackDeltaTests(RollbackSafetyBase):
    def test_delta_duplicate_paths_repeated_header_and_full_rollback_parity(self):
        results = {}
        for backend in BACKENDS:
            root = self.make_root(f"delta-{backend}")
            prefix = root["prefix"]
            gen_a = self.make_generation(root, "gen-a", {
                "bin/tool": "a\n", "bin/drop": "d\n",
                "share/doc/a": "doc-a\n"})
            gen_b = self.make_generation(root, "gen-b", {
                "bin/tool": "b\n", "bin/new": "n\n"})
            proc_a = self.activate(root, backend, gen_a)
            self.assertEqual(proc_a.returncode, 0, proc_a.stderr)
            proc_b = self.activate(root, backend, gen_b,
                                   "--upgrade-from", str(gen_a))
            self.assertEqual(proc_b.returncode, 0, proc_b.stderr)

            lines = root["journal"].read_text().splitlines()
            self.assertEqual(lines[0], HEADER)
            self.assertGreaterEqual(lines.count(HEADER), 2)
            tool_lines = [l for l in lines
                          if l.split("\t")[1:2] == [str(prefix / "bin/tool")]]
            self.assertGreaterEqual(len(tool_lines), 2)
            self.assertTrue(any(l.startswith("relink\t") for l in tool_lines))

            proc_rb = self.rollback(root, backend)
            results[backend] = (
                proc_rb.returncode, self.snapshot(root),
                self.normalize(proc_rb.stderr, root),
                root["journal"].exists())
        self.assertEqual(results["fast"], results["slow"])
        rc, tree, _stderr, journal_exists = results["fast"]
        self.assertEqual(rc, 0)
        self.assertFalse(journal_exists)
        for rel in ("bin/tool", "bin/drop", "bin/new", "share/doc/a",
                    "share", "share/doc"):
            self.assertNotIn(rel, tree)


class RollbackFaultTests(RollbackSafetyBase):
    def test_fault_injection_disables_fast_path_and_is_resumable(self):
        for point in ("before-rollback", "rollback-mid",
                      "rollback-before-journal-remove"):
            with self.subTest(point=point):
                root = self.make_root(f"fault-{point}")
                gen = self.make_generation(root, "gen", {
                    "bin/tool": "t\n", "bin/other": "o\n"})
                prefix = root["prefix"]
                (prefix / "bin/tool").symlink_to(gen / "bin/tool")
                (prefix / "bin/other").symlink_to(gen / "bin/other")
                self.write_journal(root, [
                    HEADER,
                    f"symlink\t{prefix}/bin/tool\t{gen}/bin/tool\t-\t-",
                    f"symlink\t{prefix}/bin/other\t{gen}/bin/other\t-\t-",
                ])

                # Con FAULT_AT el atajo Python debe desactivarse aunque el
                # journal sea simple: si no, rollback-mid nunca dispararía.
                killed = self.rollback(root, "fast", fault=point)
                self.assertEqual(killed.returncode, -9,
                                 f"no murió por SIGKILL en {point}:\n"
                                 f"{killed.stderr}")
                self.assertTrue(root["journal"].exists())
                tool = prefix / "bin/tool"
                other = prefix / "bin/other"
                if point == "before-rollback":
                    self.assertTrue(tool.is_symlink())
                    self.assertTrue(other.is_symlink())
                elif point == "rollback-mid":
                    self.assertTrue(tool.is_symlink())
                    self.assertFalse(os.path.lexists(other))
                else:
                    self.assertFalse(os.path.lexists(tool))
                    self.assertFalse(os.path.lexists(other))

                resumed = self.rollback(root, "fast")
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
                self.assertFalse(root["journal"].exists())
                self.assertFalse(os.path.lexists(tool))
                self.assertFalse(os.path.lexists(other))


if __name__ == "__main__":
    unittest.main()
