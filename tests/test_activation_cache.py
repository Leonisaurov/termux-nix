#!/usr/bin/env python3
"""Pruebas de Sprint 3: caché derivada, no-op cacheado y delta rápido.

Fixtures sintéticas con manifest.json real (formato v3) para ejercitar la ruta
rápida basada en índice persistente, y casos de invalidación, corrupción,
modificación externa, activación interrumpida, colisiones protegidas y rollback.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"


class CacheBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / "etc").mkdir()
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True)
        self.journal = self.base / "activation.tsv"
        self.cache = self.base / "activate-cache"
        self.env = {**os.environ, "PREFIX": str(self.prefix)}

    def tearDown(self):
        self._tmp.cleanup()

    def make_pkg(self, name, files, conffiles=(), pkg_name=None):
        pkg = self.store / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if pkg_name:
            meta = pkg / "nix-support" / "termux-meta"
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(f"pkg={pkg_name}\nversion=1.0\narch=x86_64\n")
        if conffiles:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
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
        elements = {}
        for pkg in pkgs:
            elements[pkg.name] = {
                "active": True,
                "storePaths": [str(pkg)],
                "priority": 5,
            }
        (gen / "manifest.json").write_text(
            json.dumps({"version": 3, "elements": elements},
                       sort_keys=True) + "\n")
        return gen

    def run_engine(self, gen=None, *args, rollback=False, env=None,
                   expect_kill=False):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        proc = subprocess.run(
            cmd, env={**self.env, **(env or {})}, capture_output=True,
            text=True, check=False, timeout=120)
        if expect_kill:
            self.assertEqual(proc.returncode, -9,
                             f"se esperaba SIGKILL:\n{proc.stdout}\n{proc.stderr}")
        elif proc.returncode != 0:
            self.fail(f"motor falló ({proc.returncode}):\n"
                      f"{proc.stdout}\n{proc.stderr}")
        return proc

    def meta(self):
        return json.loads((self.cache / "meta.json").read_text())

    def snapshot(self):
        out = {}
        for p in sorted(self.prefix.rglob("*")):
            rel = str(p.relative_to(self.prefix))
            if rel == "nix" or rel.startswith("nix/"):
                continue
            if p.is_symlink():
                out[rel] = ("L", os.readlink(p))
            elif p.is_dir():
                out[rel] = ("D",)
            elif p.is_file():
                out[rel] = ("F", p.read_bytes())
        return out

    def plain_snapshot(self):
        # Instantánea sin shims de herramientas del motor (creados/retirados
        # por setup_tools/restore_prefix_shims alrededor de cada transacción).
        snap = self.snapshot()
        shims = {"update-alternatives", "py3compile", "py3clean", "dpkg",
                 "dpkg-query"}
        return {k: v for k, v in snap.items()
                if not (k.startswith("bin/") and k[4:] in shims)}

    def journal_delta(self, before_bytes):
        after = self.journal.read_bytes()
        self.assertTrue(after.startswith(before_bytes))
        return after[len(before_bytes):].decode(errors="replace")

    def test_cache_noop_hit_invalidation_and_rebuild(self):
        pkg = self.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "tool", "bin/keep": "keep"})
        gen = self.make_gen("p-a-gen", [pkg])
        journal0 = self.journal.read_bytes() if self.journal.exists() else b""
        self.run_engine(gen)
        self.assertTrue((self.cache / "meta.json").is_file())
        self.assertTrue((self.cache / "index.bin").is_file())
        meta = self.meta()
        self.assertTrue(meta["noop_safe"])
        # tool, keep y manifest.json (ruta propia de la generación)
        self.assertEqual(meta["count"], 3)
        self.assertIn(str(self.prefix / "bin/update-alternatives"),
                      meta["protected_sig"])
        self.assertNotIn(str(self.prefix / "bin/tool"), meta["protected_sig"])

        j_before = self.journal.read_bytes()
        snap_before = self.snapshot()
        meta_before = (self.cache / "meta.json").read_bytes()
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env={"TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: plan", r.stderr)
        self.assertNotIn("timing: compact", r.stderr)
        self.assertEqual(self.journal.read_bytes(), j_before)
        self.assertEqual(self.snapshot(), snap_before)
        self.assertEqual((self.cache / "meta.json").read_bytes(), meta_before)

        # Caché ausente: el no-op completo debe seguir sin tocar nada y
        # reconstruir la caché.
        shutil.rmtree(self.cache)
        r = self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(self.journal.read_bytes(), j_before)
        self.assertEqual(self.snapshot(), snap_before)
        self.assertTrue((self.cache / "meta.json").is_file())

        # Caché corrupta: cae al camino completo, no falla.
        (self.cache / "meta.json").write_text("{corrupt")
        r = self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(self.journal.read_bytes(), j_before)
        self.assertEqual(self.snapshot(), snap_before)
        self.assertEqual(self.meta()["generation"], os.path.realpath(gen))

        # Índice corrupto: el no-op cacheado no depende del índice, pero un
        # delta posterior debe invalidar la caché y reconciliar completo.
        (self.cache / "index.bin").write_bytes(b"basura")
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(self.journal.read_bytes(), j_before)

        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/other": "other"})
        gen_b = self.make_gen("p-b-gen", [pkg, pkg_b])
        self.run_engine(gen_b, "--upgrade-from", str(gen))
        self.assertTrue((self.prefix / "bin/other").is_symlink())
        meta_b = self.meta()
        ip = (self.cache / "index.bin").read_bytes()
        self.assertEqual(hashlib.sha256(ip).hexdigest(),
                         meta_b["index_sha256"])
        self.assertEqual(meta_b["count"], 4)
        self.assertEqual(meta_b["generation"], os.path.realpath(gen_b))
        # La caché reconstruida sirve para un nuevo no-op.
        j_b = self.journal.read_bytes()
        self.run_engine(gen_b, "--upgrade-from", str(gen_b))
        self.assertEqual(self.journal.read_bytes(), j_b)

    def test_stale_cache_from_previous_generation_falls_back(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a"})
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/other": "b"})
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/third": "c"})
        ga = self.make_gen("aaa-gen", [pkg_a])
        gb = self.make_gen("bbb-gen", [pkg_a, pkg_b])
        gc = self.make_gen("ccc-gen", [pkg_a, pkg_b, pkg_c])
        self.run_engine(ga)
        stale_meta = (self.cache / "meta.json").read_bytes()
        stale_index = (self.cache / "index.bin").read_bytes()
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.assertTrue((self.prefix / "bin/other").is_symlink())
        # Caché obsoleta de la generación A con journal B: debe rechazarse.
        (self.cache / "meta.json").write_bytes(stale_meta)
        (self.cache / "index.bin").write_bytes(stale_index)
        self.run_engine(gc, "--upgrade-from", str(gb))
        self.assertTrue((self.prefix / "bin/third").is_symlink())
        self.assertEqual(self.meta()["generation"], os.path.realpath(gc))
        self.assertEqual(self.meta()["count"], 4)

    def test_fast_delta_add_remove_update_and_rollback(self):
        pkg_a1 = self.make_pkg("a" * 32 + "-p-a-1",
                               {"bin/tool": "a1", "bin/keep": "k"})
        pkg_a2 = self.make_pkg("a" * 32 + "-p-a-2",
                               {"bin/tool": "a2", "bin/keep": "k"})
        pkg_old = self.make_pkg("o" * 32 + "-p-old", {"bin/old": "old"})
        pkg_new = self.make_pkg("n" * 32 + "-p-new", {"bin/new": "new"})
        ga = self.make_gen("aaa-gen", [pkg_a1, pkg_old])
        gb = self.make_gen("bbb-gen", [pkg_a2, pkg_new])
        baseline = self.plain_snapshot()
        self.run_engine(ga)
        j_a = self.journal.read_bytes()
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertEqual(os.readlink(self.prefix / "bin/keep"),
                         str(pkg_a2 / "bin/keep"))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(pkg_new / "bin/new"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        delta = self.journal_delta(j_a)
        names = {line.split("\t")[1].rsplit("/", 1)[-1]
                 for line in delta.splitlines() if "\t" in line
                 and not line.startswith("kind\t")}
        self.assertNotIn("old-new-sentinel", names)
        self.assertIn("new", names)
        self.assertIn("tool", names)
        self.assertIn("keep", names)
        self.assertIn("manifest.json", names)
        self.assertNotIn("user", names)
        self.assertEqual(self.meta()["generation"], os.path.realpath(gb))
        self.assertEqual(self.meta()["count"], 4)
        # Rollback del delta pequeño: estado inicial y caché invalidada.
        self.run_engine(rollback=True)
        self.assertEqual(self.plain_snapshot(), baseline)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())

    def test_rollback_after_multiple_generations(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a"})
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/b": "b"})
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/c": "c"})
        ga = self.make_gen("aaa-gen", [pkg_a])
        gb = self.make_gen("bbb-gen", [pkg_a, pkg_b])
        gc = self.make_gen("ccc-gen", [pkg_a, pkg_b, pkg_c])
        baseline = self.plain_snapshot()
        self.run_engine(ga)
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.run_engine(gc, "--upgrade-from", str(gb))
        self.assertTrue((self.prefix / "bin/c").is_symlink())
        self.assertTrue((self.cache / "meta.json").is_file())
        self.run_engine(rollback=True)
        self.assertEqual(self.plain_snapshot(), baseline)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())

    def test_external_symlink_change_noop_repairs_and_delta_preserves_unsafe(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a",
                                                  "bin/keep": "k"})
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/new": "b"})
        ga = self.make_gen("aaa-gen", [pkg_a])
        gb = self.make_gen("bbb-gen", [pkg_a, pkg_b])
        ext = self.base / "external"
        ext.write_text("ext")
        self.run_engine(ga)
        # No-op con enlace externo: la caché no es válida (mtime del dir) y
        # el atajo completo repara el enlace gestionado.
        tool = self.prefix / "bin/tool"
        tool.unlink()
        tool.symlink_to(ext)
        self.run_engine(ga, "--upgrade-from", str(ga))
        self.assertEqual(os.readlink(tool), str(pkg_a / "bin/tool"))
        self.assertIn("relink\t", self.journal.read_text())
        self.assertTrue((self.cache / "meta.json").is_file())
        self.assertTrue(self.meta()["noop_safe"])

        # Delta con otro enlace modificado externamente: se conserva y la
        # caché se suprime (unsafe), sin aceptar un índice viejo.
        keep = self.prefix / "bin/keep"
        keep.unlink()
        keep.symlink_to(ext)
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.assertEqual(os.readlink(keep), str(ext))
        self.assertTrue((self.prefix / "bin/new").is_symlink())
        self.assertFalse((self.cache / "meta.json").exists())

        # Al restaurar el enlace del usuario, el no-op posterior reconstruye
        # la caché para la generación B.
        keep.unlink()
        keep.symlink_to(pkg_a / "bin/keep")
        self.run_engine(gb, "--upgrade-from", str(gb))
        self.assertTrue((self.cache / "meta.json").is_file())
        self.assertEqual(self.meta()["generation"], os.path.realpath(gb))

    def test_deleted_managed_link_noop_repairs_with_manifest(self):
        pkg = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "t",
                                              "bin/keep": "k"})
        gen = self.make_gen("aaa-gen", [pkg])
        self.run_engine(gen)
        target = self.prefix / "bin/keep"
        target.unlink()
        r = self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertTrue(target.is_symlink())
        self.assertEqual(os.readlink(target), str(pkg / "bin/keep"))
        self.assertIn("enlace reparado", r.stderr)
        self.assertTrue((self.cache / "meta.json").is_file())
        self.assertTrue(self.meta()["noop_safe"])

    def test_conffile_modified_and_obsolete_in_fast_delta(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a",
                              {"bin/tool": "t", "etc/conf": "v1",
                               "etc/obsolete.conf": "o1"},
                              conffiles=["etc/conf", "etc/obsolete.conf"])
        pkg_b = self.make_pkg("b" * 32 + "-p-b",
                              {"bin/tool": "t", "etc/conf": "v2"},
                              conffiles=["etc/conf"])
        ga = self.make_gen("aaa-gen", [pkg_a])
        gb = self.make_gen("bbb-gen", [pkg_b])
        self.run_engine(ga)
        conf = self.prefix / "etc/conf"
        self.assertEqual(conf.read_text(), "v1")
        conf.write_text("usuario\n")
        obsolete = self.prefix / "etc/obsolete.conf"
        self.assertEqual(obsolete.read_text(), "o1")
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.assertEqual(conf.read_text(), "usuario\n")
        self.assertTrue((self.prefix / "etc/conf.dpkg-new").is_file())
        self.assertEqual((self.prefix / "etc/conf.dpkg-new").read_text(),
                         "v2")
        # Conffile obsoleto sin modificar: se retira con backup reversible.
        self.assertFalse(obsolete.exists())
        self.assertIn("dpkg-new\t", self.journal.read_text())
        self.assertIn("conffile-removed\t", self.journal.read_text())
        self.run_engine(rollback=True)
        # Rollback completo hasta antes de A: los conffiles creados por el
        # motor se retiran (los modificados se conservan por política).
        self.assertFalse((self.prefix / "etc/obsolete.conf").exists())
        self.assertFalse((self.prefix / "etc/conf.dpkg-new").exists())

    def test_fault_during_delta_recovery_and_rollback_invalidates_cache(self):
        pkg_a1 = self.make_pkg("a" * 32 + "-p-a-1", {"bin/tool": "a1"})
        pkg_a2 = self.make_pkg("a" * 32 + "-p-a-2", {"bin/tool": "a2"})
        ga = self.make_gen("aaa-gen", [pkg_a1])
        gb = self.make_gen("bbb-gen", [pkg_a2])
        baseline = self.plain_snapshot()
        self.run_engine(ga)
        j_a = self.journal.read_bytes()
        self.run_engine(gb, "--upgrade-from", str(ga),
                        env={"TERMUX_NIX_FAULT_AT": "after-link"},
                        expect_kill=True)
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        # El delta no se anexó al journal; la caché de A no es utilizable
        # porque los dirs del prefijo cambiaron.
        self.assertEqual(self.journal.read_bytes(), j_a)
        self.run_engine(gb, "--upgrade-from", str(ga))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertEqual(self.meta()["generation"], os.path.realpath(gb))

        # Rollback interrumpido: la caché se invalida antes de mutar el
        # prefijo, así que un fallo a mitad no deja una caché aceptable.
        self.run_engine(rollback=True,
                        env={"TERMUX_NIX_FAULT_AT": "before-rollback"},
                        expect_kill=True)
        self.assertFalse((self.cache / "meta.json").exists())
        self.assertTrue(self.journal.exists())
        self.run_engine(rollback=True)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())
        self.assertEqual(self.plain_snapshot(), baseline)

    def test_interrupted_delta_add_remove_recovery_cache_and_journal(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a",
                              {"bin/tool": "a", "bin/keep": "k"})
        pkg_old = self.make_pkg("o" * 32 + "-p-old", {"bin/old": "o"})
        pkg_new = self.make_pkg("n" * 32 + "-p-new", {"bin/new": "n"})
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/c": "c"})
        ga = self.make_gen("aaa-gen", [pkg_a, pkg_old])
        gb = self.make_gen("bbb-gen", [pkg_a, pkg_new])
        gc = self.make_gen("ccc-gen", [pkg_a, pkg_new, pkg_c])
        self.run_engine(ga)
        j_a = self.journal.read_bytes()
        self.run_engine(gb, "--upgrade-from", str(ga),
                        env={"TERMUX_NIX_FAULT_AT": "after-link"},
                        expect_kill=True)
        # El crash dejó el prefijo en B pero el journal sigue en A.
        self.assertEqual(self.journal.read_bytes(), j_a)
        self.assertTrue((self.prefix / "bin/new").is_symlink())
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        # La recuperación debe registrar el alta (present por política) y la
        # baja ya consumada, dejando la caché utilizable y el journal coherente.
        self.run_engine(gb, "--upgrade-from", str(ga))
        delta = self.journal_delta(j_a)
        self.assertIn("present\t", delta)
        self.assertIn("unlink\t", delta)
        self.assertTrue((self.prefix / "bin/new").is_symlink())
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        meta = self.meta()
        self.assertTrue(meta["noop_safe"])
        self.assertEqual(meta["generation"], os.path.realpath(gb))
        # No-op cacheado válido y siguiente delta desde la caché.
        j_b = self.journal.read_bytes()
        r = self.run_engine(gb, "--upgrade-from", str(gb),
                            env={"TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: noop_check", r.stderr)
        self.assertEqual(self.journal.read_bytes(), j_b)
        self.run_engine(gc, "--upgrade-from", str(gb))
        self.assertTrue((self.prefix / "bin/c").is_symlink())
        self.assertEqual(self.meta()["generation"], os.path.realpath(gc))
        # Rollback: no resucita la ruta retirada; el enlace creado antes del
        # crash se conserva como preexistente (política documentada).
        self.run_engine(rollback=True)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/c"))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(pkg_new / "bin/new"))

    def test_soft_activation_failure_invalidates_cache(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a"})
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/tool": "b",
                                                  "bin/collide": "c"})
        ga = self.make_gen("aaa-gen", [pkg_a])
        gb = self.make_gen("bbb-gen", [pkg_b])
        self.run_engine(ga)
        user_file = self.prefix / "bin/collide"
        user_file.write_text("USER\n")
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal), "--generation", str(gb),
               "--upgrade-from", str(ga)]
        proc = subprocess.run(cmd, env=self.env, capture_output=True,
                              text=True, check=False, timeout=120)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(user_file.read_text(), "USER\n")
        self.assertFalse((self.cache / "meta.json").exists())
        # El prefijo y el journal siguen en A (rollback automático).
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a / "bin/tool"))
        self.assertIn("bin/tool", self.journal.read_text())

    def test_protected_collision_untouched_and_sig_invalidates_cache(self):
        pkg = self.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "t", "bin/protected": "PKG"})
        gen = self.make_gen("aaa-gen", [pkg])
        protected = self.prefix / "bin/protected"
        protected.write_text("USER\n")
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal), "--protect", str(protected)]
        r = subprocess.run(cmd + ["--generation", str(gen)], env=self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(protected.read_text(), "USER\n")
        self.assertFalse(protected.is_symlink())
        meta = self.meta()
        self.assertIn(str(protected), meta["protected"])
        sig_before = meta["protected_sig"][str(protected)]
        self.assertIsNotNone(sig_before)
        # Un cambio externo en la ruta protegida invalida la caché (el no-op
        # posterior pasa por el camino completo y conserva el fichero).
        protected.write_text("USER2\n")
        j_before = self.journal.read_bytes()
        r = subprocess.run(
            cmd + ["--generation", str(gen), "--upgrade-from", str(gen)],
            env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(protected.read_text(), "USER2\n")
        self.assertEqual(self.journal.read_bytes(), j_before)
        self.assertNotEqual(
            self.meta()["protected_sig"][str(protected)], sig_before)
        self.run_engine(rollback=True)
        self.assertEqual(protected.read_text(), "USER2\n")


if __name__ == "__main__":
    unittest.main()
