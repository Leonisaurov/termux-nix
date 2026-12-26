#!/usr/bin/env python3
"""Pruebas deterministas de inyección de fallos y recuperación (Sprint 4).

Cubren los huecos de los tests existentes alrededor de la caché derivada:
recuperación tras huecos de journal, estado parcial tras unlink, rollback
interrumpido con invalidación de caché, reconstrucción de la caché tras el
crash, coherencia journal/perfil generación y segunda operación idempotente.

Todos los casos usan fixtures sintéticas, CLI/env soportados y matan el motor
con los puntos TERMUX_NIX_FAULT_AT existentes. No editan el motor.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"
HEADER = "kind\tpath\tsource\tsha256\tbackup"
SHIMS = {"update-alternatives", "py3compile", "py3clean", "dpkg",
         "dpkg-query"}


class Fixture:
    def __init__(self, root, tc):
        self.tc = tc
        self.root = Path(root)
        self.prefix = self.root / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / "etc").mkdir()
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True)
        self.journal = self.root / "activation.tsv"
        self.cache = self.root / "activate-cache"
        self.env = {**os.environ, "PREFIX": str(self.prefix)}
        for key in ("TERMUX_NIX_FAULT_AT", "TERMUX_NIX_TIMING"):
            self.env.pop(key, None)

    def make_pkg(self, name, files, conffiles=(), scripts=None):
        pkg = self.store / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if conffiles:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
        if scripts:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            for script, body in scripts.items():
                (control / script).write_text(body)
        return pkg

    def make_gen(self, name, pkgs, extra_files=None):
        gen = self.store / name
        gen.mkdir(parents=True)
        for pkg in pkgs:
            for src in sorted(pkg.rglob("*")):
                if not src.is_file():
                    continue
                rel = src.relative_to(pkg)
                if rel.parts and rel.parts[0] == "nix-support":
                    continue
                dst = gen / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.symlink_to(src)
        for rel, content in (extra_files or {}).items():
            dst = gen / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content)
        elements = {
            pkg.name: {
                "active": True,
                "storePaths": [str(pkg)],
                "priority": 5,
            }
            for pkg in pkgs
        }
        (gen / "manifest.json").write_text(
            json.dumps({"version": 3, "elements": elements},
                       sort_keys=True) + "\n")
        return gen

    def run_engine(self, gen=None, *args, rollback=False, fault=None,
                   expect_kill=False, expect_rc=0, env=None):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        run_env = {**self.env, **(env or {})}
        run_env.pop("TERMUX_NIX_FAULT_AT", None)
        if fault:
            run_env["TERMUX_NIX_FAULT_AT"] = fault
        proc = subprocess.run(cmd, env=run_env, capture_output=True, text=True,
                              check=False, timeout=120)
        if expect_kill:
            self.tc.assertEqual(
                proc.returncode, -9,
                f"se esperaba SIGKILL en {fault!r}:\n{proc.stdout}\n{proc.stderr}")
        elif expect_rc is not None:
            self.tc.assertEqual(
                proc.returncode, expect_rc,
                f"rc inesperado ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
        return proc

    def raw_snapshot(self):
        out = {}
        for path in sorted(self.prefix.rglob("*")):
            rel = str(path.relative_to(self.prefix))
            if rel == "nix" or rel.startswith("nix/"):
                continue
            if path.is_symlink():
                out[rel] = ("L", os.readlink(path))
            elif path.is_dir():
                out[rel] = ("D",)
            elif path.is_file():
                out[rel] = ("F", path.read_bytes())
        return out

    def plain_snapshot(self):
        snap = self.raw_snapshot()
        return {k: v for k, v in snap.items()
                if not (k.startswith("bin/") and k[4:] in SHIMS)}

    def journal_ok(self):
        lines = self.journal.read_text(encoding="utf-8").splitlines()
        self.tc.assertGreaterEqual(len(lines), 1)
        self.tc.assertEqual(lines[0], HEADER)
        for n, line in enumerate(lines, 1):
            self.tc.assertEqual(len(line.split("\t")), 5,
                             f"journal mal formado en línea {n}: {line!r}")
        return lines

    def journal_state(self):
        """Última operación por ruta relativa (cabeceras y mantenimiento
        ignorados, igual semántica que apply_delta/rollback)."""
        state = {}
        for line in self.journal_ok():
            if line == HEADER:
                continue
            kind, path, source, sha, backup = line.split("\t")
            if kind in ("kind", "altsnap", "maint-created",
                        "maint-modified", "maint-deleted"):
                continue
            pre = str(self.prefix) + "/"
            if not path.startswith(pre):
                continue
            state[path[len(pre):]] = (kind, source, sha, backup)
        return state

    def meta(self):
        return json.loads((self.cache / "meta.json").read_text())

    def assert_no_cache(self):
        self.tc.assertFalse((self.cache / "meta.json").exists(),
                         "meta.json no debería existir")
        self.tc.assertFalse((self.cache / "index.bin").exists(),
                         "index.bin no debería existir")

    def parse_index(self):
        data = (self.cache / "index.bin").read_bytes()
        mapping = {}
        i = 0
        while i < len(data):
            n = int.from_bytes(data[i:i + 8], "big")
            i += 8
            rel = data[i:i + n].decode()
            i += n
            m = int.from_bytes(data[i:i + 8], "big")
            i += 8
            pkg = data[i:i + m].decode()
            i += m
            mapping[rel] = pkg
        self.tc.assertEqual(i, len(data))
        return mapping

    def gen_rels(self, gen):
        rels = set()
        for path in gen.rglob("*"):
            if path.is_file() or path.is_symlink():
                rel = path.relative_to(gen)
                if rel.parts and rel.parts[0] == "nix-support":
                    continue
                rels.add(str(rel))
        return rels

    def assert_cache_consistent(self, gen):
        meta_path = self.cache / "meta.json"
        index_path = self.cache / "index.bin"
        self.tc.assertTrue(meta_path.is_file(), "falta meta.json")
        self.tc.assertTrue(index_path.is_file(), "falta index.bin")
        meta = self.meta()
        self.tc.assertEqual(meta.get("version"), 1)
        self.tc.assertEqual(meta.get("prefix"), str(self.prefix))
        self.tc.assertEqual(meta.get("store"), str(self.store))
        self.tc.assertEqual(meta.get("generation"), os.path.realpath(gen))
        self.tc.assertEqual(
            meta.get("journal_sha256"),
            hashlib.sha256(self.journal.read_bytes()).hexdigest())
        self.tc.assertEqual(
            meta.get("index_sha256"),
            hashlib.sha256(index_path.read_bytes()).hexdigest())
        mapping = self.parse_index()
        self.tc.assertEqual(len(mapping), meta.get("count"))
        self.tc.assertEqual(set(mapping), self.gen_rels(gen))
        self.tc.assertTrue(meta.get("noop_safe"))
        dirs = meta.get("dirs")
        self.tc.assertIsInstance(dirs, dict)
        self.tc.assertTrue(dirs)
        for directory, sig in dirs.items():
            st = os.lstat(directory)
            cur = [st.st_dev, st.st_ino, st.st_mode,
                   st.st_mtime_ns, st.st_ctime_ns]
            self.tc.assertEqual(cur, sig,
                             f"firma de directorio desactualizada: {directory}")
        for protected, sig in (meta.get("protected_sig") or {}).items():
            try:
                st = os.lstat(protected)
                cur = [st.st_dev, st.st_ino, st.st_mode,
                       st.st_mtime_ns, st.st_ctime_ns]
            except OSError:
                cur = None
            self.tc.assertEqual(cur, sig,
                             f"firma protegida desactualizada: {protected}")

    def assert_cache_stale_vs_prefix(self):
        """La caché en disco no puede validar contra el prefijo actual."""
        meta = self.meta()
        mismatched = []
        for directory, sig in meta["dirs"].items():
            try:
                st = os.lstat(directory)
            except OSError:
                mismatched.append(directory)
                continue
            cur = [st.st_dev, st.st_ino, st.st_mode,
                   st.st_mtime_ns, st.st_ctime_ns]
            if cur != sig:
                mismatched.append(directory)
        self.tc.assertTrue(
            mismatched,
            "la caché obsoleta conserva todas las firmas de directorio")

    def assert_prefix_matches_gen(self, gen, conffiles=(), collisions=()):
        for rel in sorted(self.gen_rels(gen)):
            target = self.prefix / rel
            source = gen / rel
            if rel in collisions:
                self.tc.assertTrue(
                    target.is_file() and not target.is_symlink(),
                    f"colisión no conserva fichero regular: {rel}")
                continue
            if rel in conffiles:
                self.tc.assertTrue(target.is_file() and not target.is_symlink(),
                                f"conffile no es fichero regular: {rel}")
                self.tc.assertEqual(target.read_text(), source.read_text())
            else:
                self.tc.assertTrue(target.is_symlink(),
                                f"ruta gestionada no es enlace: {rel}")
                self.tc.assertEqual(os.readlink(target),
                                 os.path.realpath(source))

    def assert_journal_matches_gen(self, gen, conffiles=(), collisions=()):
        state = self.journal_state()
        for rel in sorted(self.gen_rels(gen)):
            self.tc.assertIn(rel, state, f"ruta ausente del journal: {rel}")
            kind, source, _sha, _backup = state[rel]
            if rel in collisions:
                self.tc.assertEqual(kind, "collision")
                self.tc.assertEqual(source, os.path.realpath(gen / rel))
                continue
            if rel in conffiles:
                self.tc.assertIn(kind, ("conffile-new", "conffile-replaced",
                                     "dpkg-new"))
            else:
                self.tc.assertIn(kind, ("symlink", "relink", "present"))
                self.tc.assertEqual(source, os.path.realpath(gen / rel),
                                 f"fuente de journal incorrecta en {rel}")

    def assert_noop_hit(self, gen):
        journal_before = self.journal.read_bytes()
        snap_before = self.plain_snapshot()
        meta_before = (self.cache / "meta.json").read_bytes()
        index_before = (self.cache / "index.bin").read_bytes()
        proc = self.run_engine(
            gen, "--upgrade-from", str(gen),
            env={"TERMUX_NIX_TIMING": "1"})
        self.tc.assertIn("timing: noop_check", proc.stderr)
        self.tc.assertNotIn("timing: plan", proc.stderr)
        self.tc.assertEqual(self.journal.read_bytes(), journal_before)
        self.tc.assertEqual(self.plain_snapshot(), snap_before)
        self.tc.assertEqual((self.cache / "meta.json").read_bytes(), meta_before)
        self.tc.assertEqual((self.cache / "index.bin").read_bytes(), index_before)


class FaultRecoveryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def fx(self, tag):
        return Fixture(self.base / tag, self)

    def test_fresh_crash_points_recover_to_baseline_and_rebuild_cache(self):
        for point in ("after-journal-init", "before-link", "after-link"):
            with self.subTest(point=point):
                fx = self.fx(f"fresh-{point}")
                pkg = fx.make_pkg(
                    "a" * 32 + "-p-a",
                    {"bin/tool": "tool-a\n", "bin/keep": "keep-a\n",
                     "share/doc/x": "doc\n", "etc/app.conf": "v1\n"},
                    conffiles=["etc/app.conf"])
                gen = fx.make_gen("aaa-gen", [pkg])
                (fx.prefix / "bin/user-tool").write_text("user\n")
                baseline = fx.plain_snapshot()

                fx.run_engine(gen, fault=point, expect_kill=True)
                lines = fx.journal_ok()
                fx.assert_no_cache()
                self.assertEqual((fx.prefix / "bin/user-tool").read_text(),
                                 "user\n")
                if point in ("after-journal-init", "before-link"):
                    self.assertEqual(fx.plain_snapshot(), baseline)
                    self.assertEqual(lines, [HEADER])
                else:
                    self.assertTrue(
                        "bin/tool" in fx.journal.read_text())
                    self.assertEqual(
                        os.readlink(fx.prefix / "bin/tool"),
                        str(os.path.realpath(gen / "bin/tool")))
                    self.assertEqual(
                        (fx.prefix / "etc/app.conf").read_text(), "v1\n")

                # Recuperación soportada: rollback del journal huérfano.
                fx.run_engine(rollback=True)
                self.assertFalse(fx.journal.exists())
                fx.assert_no_cache()
                self.assertEqual(fx.plain_snapshot(), baseline)

                # Segunda operación normal: activación fresca reconstruye la
                # caché y un no-op posterior es un acierto cacheado idempotente.
                fx.run_engine(gen)
                fx.assert_prefix_matches_gen(gen, conffiles=["etc/app.conf"])
                fx.assert_journal_matches_gen(gen, conffiles=["etc/app.conf"])
                fx.assert_cache_consistent(gen)
                fx.assert_noop_hit(gen)

                fx.run_engine(rollback=True)
                self.assertFalse(fx.journal.exists())
                fx.assert_no_cache()
                self.assertEqual(fx.plain_snapshot(), baseline)

    def test_delta_before_link_without_filesystem_changes_preserves_cache(self):
        fx = self.fx("delta-before-link-nochange")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a\n"})
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "bin/new": "n\n"})
        gen_a = fx.make_gen("aaa-gen", [pkg_a])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        fx.assert_cache_consistent(gen_a)
        journal_before = fx.journal.read_bytes()
        meta_before = (fx.cache / "meta.json").read_bytes()
        index_before = (fx.cache / "index.bin").read_bytes()
        snap_before = fx.plain_snapshot()

        # B no retira nada de A: el fault before-link ocurre antes de mutar
        # el prefijo, así que journal, prefijo y caché A quedan intactos.
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      fault="before-link", expect_kill=True)
        self.assertEqual(fx.journal.read_bytes(), journal_before)
        self.assertEqual((fx.cache / "meta.json").read_bytes(), meta_before)
        self.assertEqual((fx.cache / "index.bin").read_bytes(), index_before)
        self.assertEqual(fx.plain_snapshot(), snap_before)
        self.assertFalse(os.path.lexists(fx.prefix / "bin/new"))

        # Reanudar B reconstruye la caché para B y luego es idempotente.
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a))
        fx.assert_prefix_matches_gen(gen_b)
        fx.assert_journal_matches_gen(gen_b)
        fx.assert_cache_consistent(gen_b)
        fx.assert_noop_hit(gen_b)

        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

    def test_delta_after_unlink_partial_state_rejects_stale_cache_and_repairs(self):
        fx = self.fx("delta-after-unlink")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "a\n", "bin/keep": "k\n"})
        pkg_old1 = fx.make_pkg("o" * 32 + "-p-old1", {"bin/old1": "o1\n"})
        pkg_old2 = fx.make_pkg("q" * 32 + "-p-old2", {"bin/old2": "o2\n"})
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "bin/new": "n\n"})
        gen_a = fx.make_gen("aaa-gen", [pkg_a, pkg_old1, pkg_old2])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        (fx.prefix / "bin/user-tool").write_text("user\n")
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        fx.assert_cache_consistent(gen_a)
        journal_a = fx.journal.read_bytes()

        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      fault="after-unlink", expect_kill=True)
        # El delta aún no se anexó: journal sigue en A; la caché de A sigue en
        # disco pero debe rechazarse porque el prefijo ya cambió (unlinks).
        self.assertEqual(fx.journal.read_bytes(), journal_a)
        self.assertTrue((fx.cache / "meta.json").is_file())
        self.assertTrue((fx.cache / "index.bin").is_file())
        fx.assert_cache_stale_vs_prefix()
        self.assertFalse(os.path.lexists(fx.prefix / "bin/old1"))
        self.assertFalse(os.path.lexists(fx.prefix / "bin/old2"))
        self.assertFalse(os.path.lexists(fx.prefix / "bin/new"))
        self.assertEqual(os.readlink(fx.prefix / "bin/tool"),
                         str(os.path.realpath(gen_a / "bin/tool")))
        self.assertEqual((fx.prefix / "bin/user-tool").read_text(), "user\n")

        # Reparación de A: la caché obsoleta no puede aceptarse; se reparan
        # los dos enlaces retirados y la caché se reconstruye consistente.
        fx.run_engine(gen_a, "--upgrade-from", str(gen_a))
        fx.assert_prefix_matches_gen(gen_a)
        fx.assert_journal_matches_gen(gen_a)
        fx.assert_cache_consistent(gen_a)
        fx.assert_noop_hit(gen_a)

        # Y el upgrade B pendiente se reanuda correctamente.
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a))
        fx.assert_prefix_matches_gen(gen_b)
        fx.assert_journal_matches_gen(gen_b)
        fx.assert_cache_consistent(gen_b)
        self.assertFalse(os.path.lexists(fx.prefix / "bin/old1"))
        self.assertFalse(os.path.lexists(fx.prefix / "bin/old2"))
        self.assertEqual((fx.prefix / "bin/user-tool").read_text(), "user\n")
        fx.assert_noop_hit(gen_b)

        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

    def test_delta_before_journal_append_crash_recovers_and_rebuilds_cache(self):
        fx = self.fx("delta-before-append")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "a\n", "bin/keep": "k\n"})
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "bin/new": "n\n"})
        gen_a = fx.make_gen("aaa-gen", [pkg_a])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        (fx.prefix / "etc/user.txt").write_text("user\n")
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        fx.assert_cache_consistent(gen_a)
        journal_a = fx.journal.read_bytes()
        meta_a = (fx.cache / "meta.json").read_bytes()

        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      fault="before-journal-append", expect_kill=True)
        # Enlaces ya en B, journal exactamente en A y caché A aún en disco.
        self.assertEqual(fx.journal.read_bytes(), journal_a)
        self.assertEqual((fx.cache / "meta.json").read_bytes(), meta_a)
        self.assertEqual(os.readlink(fx.prefix / "bin/tool"),
                         str(os.path.realpath(gen_b / "bin/tool")))
        self.assertTrue((fx.prefix / "bin/new").is_symlink())
        self.assertFalse(os.path.lexists(fx.prefix / "bin/keep"))
        # Aunque el journal no cambió, el prefijo sí: la caché A es obsoleta.
        fx.assert_cache_stale_vs_prefix()

        # Reanudar el mismo upgrade sanea journal y reconstruye caché B.
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a))
        fx.assert_prefix_matches_gen(gen_b)
        fx.assert_journal_matches_gen(gen_b)
        self.assertFalse(os.path.lexists(fx.prefix / "bin/keep"))
        self.assertEqual((fx.prefix / "etc/user.txt").read_text(), "user\n")
        self.assertNotEqual((fx.cache / "meta.json").read_bytes(), meta_a)
        fx.assert_cache_consistent(gen_b)
        fx.assert_noop_hit(gen_b)

        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        # Política documentada del motor: el enlace nuevo creado antes del
        # crash se registra como `present` al reabrir y el rollback lo conserva
        # como preexistente; el resto del prefijo vuelve al baseline.
        expected = dict(baseline)
        expected["bin/new"] = (
            "L", str(os.path.realpath(gen_b / "bin/new")))
        self.assertEqual(fx.plain_snapshot(), expected)

    def test_delta_after_journal_append_crash_rollback_and_cache_rebuild(self):
        fx = self.fx("delta-after-append")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "a\n", "etc/app.conf": "v1\n"},
                            conffiles=["etc/app.conf"])
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "bin/new": "n\n",
                             "etc/app.conf": "v2\n"},
                            conffiles=["etc/app.conf"])
        gen_a = fx.make_gen("aaa-gen", [pkg_a])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        (fx.prefix / "etc/user.txt").write_text("user\n")
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        fx.assert_cache_consistent(gen_a)
        journal_a = fx.journal.read_bytes()
        meta_a = (fx.cache / "meta.json").read_bytes()

        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      fault="after-journal-append", expect_kill=True)
        lines = fx.journal_ok()
        self.assertGreater(lines.count(HEADER), 1)
        self.assertNotEqual(fx.journal.read_bytes(), journal_a)
        self.assertTrue(any(ln.startswith("conffile-replaced\t")
                            for ln in lines))
        self.assertEqual((fx.prefix / "etc/app.conf").read_text(), "v2\n")
        self.assertEqual(os.readlink(fx.prefix / "bin/new"),
                         str(os.path.realpath(gen_b / "bin/new")))
        # La caché de A sigue en disco pero su sha de journal ya no coincide.
        self.assertEqual((fx.cache / "meta.json").read_bytes(), meta_a)
        meta = fx.meta()
        self.assertNotEqual(
            meta["journal_sha256"],
            hashlib.sha256(fx.journal.read_bytes()).hexdigest())

        # Rollback tras el crash: invalida caché, restaura baseline y retira
        # el conffile reemplazado.
        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)
        self.assertEqual((fx.prefix / "etc/user.txt").read_text(), "user\n")

        # Reconstrucción posterior de caché y no-op cacheado idempotente.
        fx.run_engine(gen_a)
        fx.assert_cache_consistent(gen_a)
        fx.assert_journal_matches_gen(gen_a, conffiles=["etc/app.conf"])
        fx.assert_noop_hit(gen_a)
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a))
        fx.assert_cache_consistent(gen_b)
        fx.assert_journal_matches_gen(gen_b, conffiles=["etc/app.conf"])
        fx.assert_noop_hit(gen_b)
        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

    def test_rollback_fault_points_invalidate_cache_and_are_resumable(self):
        for point in ("before-rollback", "rollback-mid",
                      "rollback-before-journal-remove"):
            with self.subTest(point=point):
                fx = self.fx(f"rollback-{point}")
                pkg = fx.make_pkg(
                    "a" * 32 + "-p-a",
                    {"bin/tool": "a\n", "share/doc/x": "x\n",
                     "etc/app.conf": "v1\n"},
                    conffiles=["etc/app.conf"])
                gen = fx.make_gen("aaa-gen", [pkg])
                (fx.prefix / "bin/user-tool").write_text("user\n")
                baseline = fx.plain_snapshot()
                fx.run_engine(gen)
                active = fx.plain_snapshot()
                fx.assert_cache_consistent(gen)

                fx.run_engine(rollback=True, fault=point, expect_kill=True)
                fx.journal_ok()
                self.assertTrue(fx.journal.exists())
                fx.assert_no_cache()
                self.assertEqual((fx.prefix / "bin/user-tool").read_text(),
                                 "user\n")
                if point == "before-rollback":
                    self.assertEqual(fx.plain_snapshot(), active)
                elif point == "rollback-mid":
                    snap = fx.plain_snapshot()
                    self.assertNotEqual(snap, active)
                    self.assertNotEqual(snap, baseline)
                    rels = sorted(fx.gen_rels(gen) - {"manifest.json"})
                    present = [r for r in rels
                               if os.path.lexists(fx.prefix / r)]
                    self.assertTrue(
                        0 < len(present) < len(rels),
                        f"estado intermedio no parcial: {present}/{rels}")
                else:
                    self.assertEqual(fx.plain_snapshot(), baseline)

                # Reanudar completa el rollback sin resucitar caché.
                fx.run_engine(rollback=True)
                self.assertFalse(fx.journal.exists())
                fx.assert_no_cache()
                self.assertEqual(fx.plain_snapshot(), baseline)

                # Segunda activación normal reconstruye caché y es idempotente.
                fx.run_engine(gen)
                fx.assert_prefix_matches_gen(gen, conffiles=["etc/app.conf"])
                fx.assert_journal_matches_gen(gen, conffiles=["etc/app.conf"])
                fx.assert_cache_consistent(gen)
                fx.assert_noop_hit(gen)
                fx.run_engine(rollback=True)
                self.assertEqual(fx.plain_snapshot(), baseline)

    def test_rollback_idempotent_when_no_journal_or_cache_remains(self):
        fx = self.fx("rollback-idempotent")
        pkg = fx.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a\n"})
        gen = fx.make_gen("aaa-gen", [pkg])
        (fx.prefix / "etc/user.txt").write_text("user\n")
        baseline = fx.plain_snapshot()
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

        # Sin journal ni caché: el rollback falla (contrato existente: el
        # journal es obligatorio) pero no debe mutar nada ni recrear caché.
        proc = fx.run_engine(rollback=True, expect_rc=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no existe el journal", proc.stderr)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

        # Y una operación normal posterior sigue siendo limpia e idempotente.
        fx.run_engine(gen)
        fx.assert_cache_consistent(gen)
        fx.assert_journal_matches_gen(gen)
        fx.assert_noop_hit(gen)
        fx.run_engine(rollback=True)
        self.assertEqual(fx.plain_snapshot(), baseline)

    def test_delta_activation_failure_reverts_and_rebuilds_cache(self):
        fx = self.fx("delta-failure")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a\n"})
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "bin/new": "n\n",
                             "bin/collide": "c\n"})
        gen_a = fx.make_gen("aaa-gen", [pkg_a])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        user_file = fx.prefix / "bin/collide"
        user_file.write_text("USER\n")
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        active_a = fx.plain_snapshot()
        fx.assert_cache_consistent(gen_a)

        proc = fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                             "--on-collision", "fail", expect_rc=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("colisión", proc.stderr)
        # Rollback automático: prefijo y journal coherentes con A, sin caché.
        self.assertEqual(fx.plain_snapshot(), active_a)
        self.assertEqual(user_file.read_text(), "USER\n")
        self.assertFalse(os.path.lexists(fx.prefix / "bin/new"))
        self.assertEqual(os.readlink(fx.prefix / "bin/tool"),
                         str(os.path.realpath(gen_a / "bin/tool")))
        fx.assert_journal_matches_gen(gen_a)
        fx.assert_no_cache()

        # Reconstrucción de caché y segunda operación normal idempotente.
        fx.run_engine(gen_a, "--upgrade-from", str(gen_a))
        fx.assert_cache_consistent(gen_a)
        fx.assert_noop_hit(gen_a)

        # Con la colisión conservada, B sí se aplica y la caché queda en B.
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      "--on-collision", "keep")
        self.assertEqual(user_file.read_text(), "USER\n")
        fx.assert_prefix_matches_gen(gen_b, collisions=["bin/collide"])
        fx.assert_journal_matches_gen(gen_b, collisions=["bin/collide"])
        fx.assert_cache_consistent(gen_b)
        self.assertEqual(fx.journal_state()["bin/collide"][0], "collision")
        fx.assert_noop_hit(gen_b)

        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline)

    def test_before_journal_append_conffile_recovery_keeps_journal_consistent(self):
        """BUG conocido: crash en before-journal-append con reemplazo de
        conffile en sitio.

        El reemplazo (cp -p sobre el target) deja el contenido de B sin
        cambiar la firma de directorio/padre; el registro conffile-replaced
        está en el delta aún no anexado y se pierde. Al reabrir el upgrade,
        como el contenido ya coincide con B, no se registra nada: el journal
        sigue diciendo conffile-new de A con el sha de A. La caché B se
        publica como noop_safe. Un rollback posterior ve el sha distinto y
        "conserva" el conffile de B, dejando un residuo que el flujo normal
        A->B->rollback no deja.
        """
        fx = self.fx("before-append-conffile")
        pkg_a = fx.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "a\n", "etc/app.conf": "v1\n"},
                            conffiles=["etc/app.conf"])
        pkg_b = fx.make_pkg("b" * 32 + "-p-b",
                            {"bin/tool": "b\n", "etc/app.conf": "v2\n"},
                            conffiles=["etc/app.conf"])
        gen_a = fx.make_gen("aaa-gen", [pkg_a])
        gen_b = fx.make_gen("bbb-gen", [pkg_b])
        baseline = fx.plain_snapshot()
        fx.run_engine(gen_a)
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a),
                      fault="before-journal-append", expect_kill=True)
        self.assertEqual((fx.prefix / "etc/app.conf").read_text(), "v2\n")
        fx.run_engine(gen_b, "--upgrade-from", str(gen_a))
        fx.assert_cache_consistent(gen_b)
        fx.run_engine(rollback=True)
        self.assertFalse(fx.journal.exists())
        fx.assert_no_cache()
        self.assertEqual(fx.plain_snapshot(), baseline,
                         "rollback dejó un conffile residual tras el crash")


if __name__ == "__main__":
    unittest.main()
