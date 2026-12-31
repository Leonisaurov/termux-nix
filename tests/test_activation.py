#!/usr/bin/env python3
"""Tests del motor de activación S1 en bash (termux-nix-activate)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"


class ActivationBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True)
        self.journal = self.base / "activation.tsv"
        self.env = {**os.environ, "PREFIX": str(self.prefix)}

    def tearDown(self):
        self._tmp.cleanup()

    def generation(self, name, files, conffiles=()):
        gen = self.store / name
        for rel, content in files.items():
            path = gen / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if conffiles:
            control = gen / "nix-support" / "control"
            control.mkdir(parents=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
        return gen

    def run_engine(self, gen=None, *args, rollback=False, check=True, env=None):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        result = subprocess.run(cmd, env=env or self.env, capture_output=True,
                                text=True, check=False)
        if check and result.returncode != 0:
            self.fail(f"motor falló ({result.returncode}):\n{result.stdout}\n{result.stderr}")
        return result


class ActivationTests(ActivationBase):
    def test_link_and_rollback(self):
        gen = self.generation("abc-pkg", {"bin/tool": "#!/bin/sh\n",
                                         "share/doc/tool.txt": "doc"})
        self.run_engine(gen)
        tool = self.prefix / "bin" / "tool"
        self.assertTrue(tool.is_symlink())
        self.assertEqual(os.readlink(tool), str(gen / "bin" / "tool"))
        self.assertTrue((self.prefix / "share/doc/tool.txt").is_symlink())
        self.run_engine(rollback=True)
        self.assertFalse(tool.exists() or tool.is_symlink())
        self.assertFalse((self.prefix / "share/doc/tool.txt").exists())
        self.assertFalse(self.journal.exists())

    def test_remove_does_not_resurrect_old_generation_link(self):
        # Un backup de enlace dentro del store es de nuestra capa: al retirar
        # el paquete no debe restaurarse el enlace de la generación vieja.
        pkg = self.store / "pkg-real"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        a = self.store / "aaa-one"
        b = self.store / "bbb-two"
        c = self.store / "ccc-three"
        for gen in (a, b):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        (c / "bin").mkdir(parents=True)
        (c / "bin/other").write_text("o")
        self.run_engine(a)
        self.journal.unlink()
        self.run_engine(b)  # equivalente legacy: present, sin relink
        self.run_engine(c, "--upgrade-from", str(b))
        self.assertFalse((self.prefix / "bin/tool").exists()
                         or (self.prefix / "bin/tool").is_symlink())
        # El rollback completo deshace todo el histórico del journal y
        # restaura el enlace canónico al fichero real del paquete.
        self.run_engine(rollback=True)
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg / "bin/tool"))

    def test_relink_rollback_restores_previous_link(self):
        # K1: el relink guarda el destino anterior; el rollback debe devolver
        # el enlace a la generación previa, no dejarlo colgante a '-'.
        pkg = self.store / "pkg-real"
        pkg2 = self.store / "pkg-real-2"
        for p in (pkg, pkg2):
            (p / "bin").mkdir(parents=True)
            (p / "bin/tool").write_text(p.name)
        a = self.store / "aaa-one"
        b = self.store / "bbb-two"
        (a / "bin").mkdir(parents=True)
        (a / "bin/tool").symlink_to(pkg / "bin/tool")
        (b / "bin").mkdir(parents=True)
        (b / "bin/tool").symlink_to(pkg2 / "bin/tool")
        self.run_engine(a)
        link = self.prefix / "bin/tool"
        self.assertEqual(os.readlink(link), str(pkg / "bin/tool"))
        # Enlace legacy de la generación A; B apunta a otro fichero real.
        link.unlink()
        link.symlink_to(a / "bin/tool")
        self.journal.unlink()
        self.run_engine(b)
        self.assertEqual(os.readlink(link), str(pkg2 / "bin/tool"))
        self.run_engine(rollback=True)
        self.assertEqual(os.readlink(link), str(a / "bin/tool"))

    def test_reactivation_rollback_keeps_preexisting_links(self):
        # Los enlaces que ya existían antes del journal son inventario
        # (present): el rollback no los retira.
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        self.journal.unlink()
        self.run_engine(gen)
        self.assertIn("present", self.journal.read_text())
        self.run_engine(rollback=True)
        self.assertTrue((self.prefix / "bin/tool").is_symlink())

    def test_dangling_store_link_is_relinked_even_with_keep(self):
        # K2: un enlace roto que apunta al store (generación recolectada) es
        # nuestro: se re-apunta aunque el modo sea keep.
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        link = self.prefix / "bin/tool"
        link.symlink_to(self.store / "generacion-borrada" / "bin/tool")
        self.run_engine(gen, "--on-collision", "keep")
        self.assertEqual(os.readlink(link), str(gen / "bin/tool"))

    def test_stale_link_from_other_generation_same_real_not_relinked(self):
        # Un enlace legacy de otra generación que resuelve al mismo fichero
        # real del paquete no es colisión ni se relinkea (sin migración
        # masiva): el journal lo inventaría como present.
        pkg = self.store / "pkg-real"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        a = self.store / "aaa-one"
        b = self.store / "bbb-two"
        for gen in (a, b):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        self.run_engine(a, "--on-collision", "fail")
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg / "bin/tool"))
        # Simular enlace legacy escrito por una versión anterior.
        link = self.prefix / "bin/tool"
        link.unlink()
        link.symlink_to(a / "bin/tool")
        self.journal.unlink()
        self.run_engine(b, "--on-collision", "fail")
        self.assertEqual(os.readlink(link), str(a / "bin/tool"))
        text = self.journal.read_text()
        self.assertIn("present", text)
        self.assertNotIn("relink", text)

    def test_reactivation_keeps_complete_inventory(self):
        # Reactivar sobre un prefijo ya enlazado no debe vaciar el journal:
        # un delta posterior lo usa como inventario de la capa Nix.
        gen = self.generation("abc-pkg", {"bin/tool": "x",
                                         "share/doc/t.txt": "d"})
        self.run_engine(gen)
        self.journal.unlink()
        self.run_engine(gen)
        text = self.journal.read_text()
        self.assertIn("bin/tool", text)
        self.assertIn("share/doc/t.txt", text)

    def test_active_journal_requires_upgrade_or_revert(self):
        old = self.generation("abc-old", {"bin/old": "old"})
        new = self.generation("def-new", {"bin/new": "new"})
        self.run_engine(old)
        result = self.run_engine(new, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--upgrade-from o --revert", result.stderr)
        self.run_engine(new, "--revert")
        self.assertFalse((self.prefix / "bin/old").exists())
        self.assertTrue((self.prefix / "bin/new").is_symlink())

    def test_collision_fail(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("colisión", result.stderr)
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")

    def test_collision_keep_records_and_preserves(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        self.run_engine(gen, "--on-collision", "keep")
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")
        self.assertIn("collision", self.journal.read_text())

    def test_collision_replace_and_rollback_restores(self):
        (self.prefix / "bin/tool").write_text("APT")
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        self.run_engine(gen, "--on-collision", "replace")
        target = self.prefix / "bin/tool"
        self.assertTrue(target.is_symlink())
        self.run_engine(rollback=True)
        self.assertFalse(target.is_symlink())
        self.assertEqual(target.read_text(), "APT")

    def test_conffile_user_change_survives_rollback(self):
        gen = self.generation("abc-pkg", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        self.run_engine(gen)
        target = self.prefix / "etc/foo.conf"
        self.assertTrue(target.is_file())
        self.assertFalse(target.is_symlink())
        target.write_text("usuario")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "usuario")

    def test_conffile_unmodified_removed_on_rollback(self):
        gen = self.generation("abc-pkg", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        self.run_engine(gen)
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "etc/foo.conf").exists())

    def test_dry_run_changes_nothing(self):
        gen = self.generation("abc-pkg", {"bin/tool": "nix"})
        result = self.run_engine(gen, "--dry-run")
        self.assertFalse((self.prefix / "bin/tool").exists())
        self.assertIn("symlink", result.stdout)
        self.assertFalse(self.journal.exists())

    def test_created_dirs_removed_on_rollback(self):
        gen = self.generation("abc-pkg", {"deep/dir/tool": "x"})
        self.run_engine(gen)
        self.assertTrue((self.prefix / "deep/dir").is_dir())
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "deep").exists())

    def test_engine_survives_replacing_its_own_tools(self):
        # En Termux el prefijo es el único que trae las herramientas: si la
        # generación las sustituye mientras se activa, el motor debe usar
        # copias privadas y no las del prefijo que está mutando.
        import shutil
        tools = ["bash", "flock", "ln", "rm", "mv", "cp", "mkdir", "rmdir",
                 "readlink", "dirname", "basename", "sort", "cut", "comm",
                 "sed", "find", "cat", "sha256sum", "diff", "tar", "gzip",
                 "mktemp", "chmod", "base64", "tr"]
        for tool in tools:
            src = shutil.which(tool)
            if src:
                (self.prefix / "bin" / tool).symlink_to(src)
        gen = self.generation(
            "abc-tools", {f"bin/{tool}": f"nix-{tool}" for tool in tools})
        env = {**self.env, "PATH": f"{self.prefix}/bin"}
        result = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(self.prefix),
             "--journal", str(self.journal), "--generation", str(gen),
             "--on-collision", "replace"],
            env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("activación registrada", result.stderr)
        for tool in tools:
            self.assertTrue((self.prefix / "bin" / tool).is_symlink())

    def test_protected_path_is_never_replaced(self):
        shim = self.prefix / "bin/pkg"
        shim.write_text("SHIM")
        gen = self.generation("abc-pkg", {"bin/pkg": "nix-pkg",
                                          "bin/tool": "t"})
        result = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(self.prefix),
             "--journal", str(self.journal), "--generation", str(gen),
             "--on-collision", "replace", "--protect", str(shim)],
            env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(shim.read_text(), "SHIM")
        self.assertTrue((self.prefix / "bin/tool").is_symlink())

    def test_foreign_tools_dir_is_not_removed(self):
        # El motor no debe borrar rutas derivadas del --journal del usuario.
        foreign = self.base / "activation.tools"
        foreign.mkdir()
        (foreign / "importante").write_text("x")
        gen = self.generation("abc-pkg", {"bin/tool": "t"})
        self.run_engine(gen)
        self.assertEqual((foreign / "importante").read_text(), "x")

    def test_protected_path_covers_subtree(self):
        db = self.prefix / "var/lib/dpkg"
        db.mkdir(parents=True)
        (db / "status").write_text("APT-DB")
        gen = self.generation("abc-pkg", {"var/lib/dpkg/status": "nix-status",
                                          "bin/tool": "t"})
        result = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(self.prefix),
             "--journal", str(self.journal), "--generation", str(gen),
             "--on-collision", "replace", "--protect", str(self.prefix / "var")],
            env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((db / "status").read_text(), "APT-DB")
        self.assertTrue((self.prefix / "bin/tool").is_symlink())

    def test_delta_restore_of_symlink_backup_rolls_back(self):
        # A reemplaza un symlink a directorio; B lo retira (restore) y falla.
        real = self.prefix / "real-dir"
        real.mkdir()
        (real / "keep").write_text("keep")
        link = self.prefix / "etc/foo"
        link.parent.mkdir(parents=True)
        link.symlink_to(real)
        gen_a = self.generation("aaa-a", {"etc/foo": "a"})
        self.run_engine(gen_a, "--on-collision", "replace")
        self.assertTrue((self.prefix / "etc/foo").is_symlink())
        gen_b = self.generation("bbb-b", {"etc/bar": "b"})
        (self.prefix / "etc/bar").mkdir()
        (self.prefix / "etc/bar/x").write_text("x")
        result = self.run_engine(gen_b, "--upgrade-from", str(gen_a),
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.run_engine(rollback=True)
        self.assertTrue((self.prefix / "etc/foo").is_symlink())
        self.assertEqual((self.prefix / "etc/foo/keep").read_text(), "keep")

    def test_s2_package_not_materialized_in_prefix(self):
        s2 = self.store / "aaa-s2pkg"
        (s2 / "bin").mkdir(parents=True)
        (s2 / "bin/s2tool").write_text("s2")
        (s2 / "nix-support").mkdir()
        (s2 / "nix-support/termux-s2").write_text("1.0\n")
        s1 = self.store / "bbb-s1pkg"
        (s1 / "bin").mkdir(parents=True)
        (s1 / "bin/tool").write_text("s1")
        (s1 / "nix-support").mkdir()
        gen = self.store / "ccc-gen"
        (gen / "bin").mkdir(parents=True)
        (gen / "bin/s2tool").symlink_to(s2 / "bin/s2tool")
        (gen / "bin/tool").symlink_to(s1 / "bin/tool")
        self.run_engine(gen)
        self.assertTrue((self.prefix / "bin/tool").is_symlink())
        self.assertFalse((self.prefix / "bin/s2tool").exists()
                         or (self.prefix / "bin/s2tool").is_symlink())
        # También en el fallback bash sin Python.
        gen2 = self.store / "ddd-gen"
        (gen2 / "bin").mkdir(parents=True)
        (gen2 / "bin/s2tool").symlink_to(s2 / "bin/s2tool")
        (gen2 / "bin/other").write_text("o")
        env = {**self.env, "TERMUX_NIX_ACTIVATE_PYTHON": "0"}
        self.run_engine(gen2, "--upgrade-from", str(gen), env=env)
        self.assertFalse((self.prefix / "bin/s2tool").exists()
                         or (self.prefix / "bin/s2tool").is_symlink())
        self.assertTrue((self.prefix / "bin/other").is_symlink())

    def test_generation_outside_store_is_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "tool").write_text("x")
        result = self.run_engine(outside, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("debe estar en", result.stderr)


class NoopFastPathTests(ActivationBase):
    """Activación sin cambios: atajo seguro (fast path) y casos adversarios."""

    def timed(self, **extra):
        return {**self.env, "TERMUX_NIX_TIMING": "1", **extra}

    def test_noop_intacto_usa_fast_path_sin_delta_scan(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        before = self.journal.read_text()
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: delta_scan", r.stderr)
        self.assertIn("upgrade registrado", r.stderr)
        self.assertEqual(self.journal.read_text(), before)
        self.assertIn("timing: total", r.stderr)

    def test_noop_con_colision_conservada_sigue_siendo_rapido(self):
        gen = self.generation("abc-pkg", {"bin/tool": "#!/bin/sh\n",
                                         "etc/nix": "archivo-de-gen"})
        (self.prefix / "etc" / "nix").mkdir(parents=True)
        (self.prefix / "etc" / "nix" / "nix.conf").write_text("conf\n")
        self.run_engine(gen, "--on-collision", "keep")
        self.assertIn("collision", self.journal.read_text())
        self.assertTrue((self.prefix / "etc" / "nix").is_dir())
        self.assertFalse((self.prefix / "etc" / "nix").is_symlink())
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            "--on-collision", "keep", env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: delta_scan", r.stderr)
        # Si el objetivo de la colisión desaparece, el fast path no se usa.
        import shutil
        shutil.rmtree(self.prefix / "etc" / "nix")
        r2 = self.run_engine(gen, "--upgrade-from", str(gen),
                             "--on-collision", "keep", env=self.timed())
        self.assertNotIn("timing: noop_check", r2.stderr)

    def test_materialized_dir_es_noop_idempotente_y_cache_valida(self):
        # Caso físico real: py3compile materializa lib/python3.14 (dir real
        # con __pycache__) y lo registra como materialized. La activación de
        # la misma generación debe ser no-op y reconstruir caché válida.
        pkg = self.store / "pypkg"
        (pkg / "lib" / "py").mkdir(parents=True)
        (pkg / "lib" / "py" / "mod.py").write_text("x = 1\n")
        gen = self.store / "abc-pkg"
        (gen / "bin").mkdir(parents=True)
        (gen / "bin/other").write_text("o")
        (gen / "lib").mkdir(parents=True)
        (gen / "lib/py").symlink_to(pkg / "lib" / "py")
        self.run_engine(gen)
        real = self.prefix / "lib" / "py"
        self.assertTrue(real.is_symlink())
        real.unlink()
        import shutil
        shutil.copytree(pkg / "lib" / "py", real)
        (real / "__pycache__").mkdir()
        (real / "__pycache__" / "mod.pyc").write_text("pyc")
        with self.journal.open("a", encoding="utf-8") as fh:
            fh.write(f"materialized\t{real}\t{pkg}/lib/py\t-\t-\n")
        before = self.journal.read_text(encoding="utf-8")
        # Reparar un enlace obliga a salir del fast path y reconstruir caché.
        (self.prefix / "bin/other").unlink()
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertTrue((self.prefix / "bin/other").is_symlink())
        self.assertTrue((real / "__pycache__" / "mod.pyc").exists())
        cache = self.base / "activate-cache" / "meta.json"
        if not cache.exists():
            cache = self.journal.parent / "activate-cache" / "meta.json"
        self.assertTrue(cache.exists(), "no se reconstruyó la caché")
        import json
        meta = json.loads(cache.read_text())
        self.assertTrue(meta.get("noop_safe"))
        journal_after = self.journal.read_text(encoding="utf-8")
        self.assertTrue(journal_after.startswith(before))
        r = self.run_engine(gen, "--upgrade-from", str(gen), env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertEqual(self.journal.read_text(encoding="utf-8"),
                         journal_after)

    def test_compact_journal_preserva_materialized_diverted(self):
        header = "kind\tpath\tsource\tsha256\tbackup"
        gen_a = self.generation("aaa-a", {"bin/tool": "a"})
        self.run_engine(gen_a)
        target = f"{self.prefix}/lib/py"
        divert = f"{self.prefix}/nix/var/lib/termux-nix/activation.backup/x/lib/py"
        with self.journal.open("a", encoding="utf-8") as fh:
            fh.write(f"materialized-diverted\t{target}\t{gen_a}/lib/py\t-\t{divert}\n")
            fh.write(f"relink\t{target}\t{gen_a}/lib/py\t-\t{gen_a}/lib/py\n")
            for _ in range(1600):
                fh.write(header + "\n")
                fh.write(f"present\t{self.prefix}/bin/tool\t{gen_a}/bin/tool\t-\t-\n")
        gen_b = self.generation("bbb-b", {"bin/tool": "b"})
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        lines = self.journal.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], header)
        self.assertTrue(any(l.startswith("materialized-diverted\t")
                            for l in lines), "se perdió materialized-diverted")

    def test_compact_journal_preserva_cabecera_con_headers_repetidos(self):
        # Regresión real (AVD): cada delta añade su cabecera; al compactar,
        # tratar la cabecera como una entrada más dejaba una línea de datos
        # al principio y rompía el fast path/parseo del journal.
        header = "kind\tpath\tsource\tsha256\tbackup"
        gen_a = self.generation("aaa-a", {"bin/tool": "#!/bin/sh\necho a\n"})
        self.run_engine(gen_a)
        lines = []
        for _ in range(3000):
            lines.append(header)
            lines.append(f"present\t{self.prefix}/bin/tool\t{gen_a}/bin/tool\t-\t-")
        with self.journal.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        gen_b = self.generation("bbb-b", {"bin/tool": "#!/bin/sh\necho b\n"})
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        data = self.journal.read_text(encoding="utf-8").splitlines()
        self.assertEqual(data[0], header)
        self.assertLess(len(data), 20, "el journal debió compactarse")
        r = self.run_engine(gen_b, "--upgrade-from", str(gen_b),
                            env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: delta_scan", r.stderr)

    def test_noop_fallback_bash_sin_python_sigue_funcionando(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed(TERMUX_NIX_ACTIVATE_PYTHON="0"))
        self.assertNotIn("timing: noop_check", r.stderr)
        self.assertIn("timing: delta_scan", r.stderr)
        self.assertTrue((self.prefix / "bin/tool").is_symlink())

    def test_enlace_borrado_se_repara_y_es_reversible(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        target = self.prefix / "bin/tool"
        target.unlink()
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed())
        self.assertTrue(target.is_symlink())
        self.assertEqual(os.readlink(target), str(gen / "bin/tool"))
        self.assertIn("enlace reparado", r.stderr)
        self.assertIn("noop_check", r.stderr)
        self.assertIn("symlink", self.journal.read_text())
        # El rollback del record symlink devuelve el estado previo (ausente).
        self.run_engine(rollback=True)
        self.assertFalse(target.exists() or target.is_symlink())

    def test_enlace_cambiado_se_repara(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        target = self.prefix / "bin/tool"
        target.unlink()
        target.symlink_to("/otro/sitio")
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed())
        self.assertEqual(os.readlink(target), str(gen / "bin/tool"))
        self.assertIn("enlace reparado", r.stderr)
        self.assertIn("relink", self.journal.read_text())

    def test_journal_corrupto_no_toma_el_atajo(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        with self.journal.open("a") as f:
            f.write("linea corrupta\n")
        target = self.prefix / "bin/tool"
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed())
        self.assertNotIn("timing: noop_check", r.stderr)
        self.assertIn("timing: delta_scan", r.stderr)
        self.assertTrue(target.is_symlink())
        self.assertEqual(os.readlink(target), str(gen / "bin/tool"))

    def test_upgrade_from_distinto_no_toma_el_atajo(self):
        a = self.generation("abc-a", {"bin/a": "a"})
        b = self.generation("def-b", {"bin/b": "b"})
        self.run_engine(a)
        r = self.run_engine(b, "--upgrade-from", str(a), env=self.timed())
        self.assertNotIn("timing: noop_check", r.stderr)
        self.assertIn("timing: delta_scan", r.stderr)

    def test_dry_run_con_enlace_alterado_no_muta(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        target = self.prefix / "bin/tool"
        target.unlink()
        before = self.journal.read_text()
        r = self.run_engine(gen, "--upgrade-from", str(gen), "--dry-run",
                            env=self.timed())
        self.assertFalse(target.exists() or target.is_symlink())
        self.assertEqual(self.journal.read_text(), before)
        self.assertNotIn("timing: noop_check", r.stderr)
        self.assertIn("timing: delta_scan", r.stderr)

    def test_fichero_colision_no_se_pisa(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        target = self.prefix / "bin/tool"
        target.unlink()
        target.write_text("USER\n")
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            "--on-collision", "keep", env=self.timed())
        self.assertFalse(target.is_symlink())
        self.assertEqual(target.read_text(), "USER\n")
        # El atajo detecta la colisión (fichero regular donde iba el enlace),
        # no la pisa y cae al camino completo.
        self.assertNotIn("timing: noop_check", r.stderr)
        self.assertIn("timing: delta_scan", r.stderr)

    def test_noop_con_ruta_protegida_sigue_siendo_rapido(self):
        shim = self.prefix / "bin/pkg"
        shim.write_text("SHIM")
        gen = self.generation("abc-pkg", {"bin/pkg": "nix-pkg",
                                          "bin/tool": "x"})
        self.run_engine(gen, "--on-collision", "replace",
                        "--protect", str(shim))
        self.assertEqual(shim.read_text(), "SHIM")
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            "--protect", str(shim), env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertEqual(shim.read_text(), "SHIM")
        self.assertIn("collision", self.journal.read_text())

    def test_noop_tras_delta_con_cabecera_repetida(self):
        a = self.generation("abc-a", {"bin/a": "a"})
        b = self.generation("def-b", {"bin/b": "b"})
        self.run_engine(a)
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertGreaterEqual(self.journal.read_text().count(
            "kind\tpath\tsource\tsha256\tbackup"), 2)
        r = self.run_engine(b, "--upgrade-from", str(b), env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: delta_scan", r.stderr)

    def test_conffile_intacto_fast_path_y_borrado_se_repara(self):
        gen = self.generation("abc-conf",
                              {"bin/tool": "x", "etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        (gen / "etc/foo.conf").chmod(0o444)
        self.run_engine(gen)
        target = self.prefix / "etc/foo.conf"
        self.assertTrue(target.is_file())
        self.assertTrue(target.stat().st_mode & 0o200)
        r = self.run_engine(gen, "--upgrade-from", str(gen),
                            env=self.timed())
        self.assertIn("timing: noop_check", r.stderr)
        # Borrado: el fast path no omite la reparación (fallback -> conffile).
        target.unlink()
        r2 = self.run_engine(gen, "--upgrade-from", str(gen),
                             env=self.timed())
        self.assertNotIn("timing: noop_check", r2.stderr)
        self.assertEqual(target.read_text(), "v1")
        self.assertTrue(target.stat().st_mode & 0o200)
        self.assertIn("conffile-new", self.journal.read_text())
        # Modificado por el usuario: no se pisa ni se duplica; con la misma
        # generación el diff tampoco haría nada, así que puede ser fast path.
        target.write_text("usuario\n")
        r3 = self.run_engine(gen, "--upgrade-from", str(gen),
                             env=self.timed())
        self.assertEqual(target.read_text(), "usuario\n")
        self.assertFalse((self.prefix / "etc/foo.conf.dpkg-new").exists())
        self.assertIn("timing: noop_check", r3.stderr)


class FailureTests(ActivationBase):
    def test_failure_rolls_back_partial_activation(self):
        gen = self.generation("abc-pkg", {"bin/aaa-new": "n",
                                         "bin/zzz-taken": "x"})
        (self.prefix / "bin/zzz-taken").write_text("APT")
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("se revierte", result.stderr)
        self.assertFalse((self.prefix / "bin/aaa-new").exists())
        self.assertFalse(self.journal.exists())
        self.assertEqual((self.prefix / "bin/zzz-taken").read_text(), "APT")


class UpgradeFromAptTests(ActivationBase):
    """--upgrade-from migra conffiles de un prefijo gestionado por APT."""

    def test_upgrade_3way_unmodified_replaces_and_rollback(self):
        old = self.generation("abc-old", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        new = self.generation("def-new", {"etc/foo.conf": "v2"},
                              conffiles=["etc/foo.conf"])
        target = self.prefix / "etc/foo.conf"
        target.parent.mkdir(parents=True)
        target.write_text("v1")
        self.run_engine(new, "--upgrade-from", str(old))
        self.assertEqual(target.read_text(), "v2")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "v1")

    def test_upgrade_3way_user_modified_writes_dpkg_new(self):
        old = self.generation("abc-old", {"etc/foo.conf": "v1"},
                              conffiles=["etc/foo.conf"])
        new = self.generation("def-new", {"etc/foo.conf": "v2"},
                              conffiles=["etc/foo.conf"])
        target = self.prefix / "etc/foo.conf"
        target.parent.mkdir(parents=True)
        target.write_text("usuario")
        self.run_engine(new, "--upgrade-from", str(old))
        self.assertEqual(target.read_text(), "usuario")
        self.assertEqual((self.prefix / "etc/foo.conf.dpkg-new").read_text(), "v2")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "usuario")
        self.assertFalse((self.prefix / "etc/foo.conf.dpkg-new").exists())


class DeltaTests(ActivationBase):
    """Upgrade Nix→Nix: delta A→B sobre el journal consolidado."""

    def test_delta_removes_relinks_adds_and_full_rollback(self):
        a = self.generation("aaa-old", {"bin/keep": "k", "bin/gone": "g",
                                        "bin/change": "c1"})
        b = self.generation("bbb-new", {"bin/keep": "k", "bin/change": "c2",
                                        "bin/new": "n"})
        self.run_engine(a)
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertTrue((self.prefix / "bin/new").is_symlink())
        self.assertFalse((self.prefix / "bin/gone").exists())
        self.assertEqual(os.readlink(self.prefix / "bin/change"),
                         str(b / "bin/change"))
        self.assertEqual(os.readlink(self.prefix / "bin/keep"),
                         str(b / "bin/keep"))
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "bin/new").exists())
        self.assertFalse((self.prefix / "bin/keep").exists())
        self.assertFalse((self.prefix / "bin/change").exists())

    def test_compact_journal_conserva_rollback_completo(self):
        # Regresión de auditoría: compactar symlink->relink en solo relink
        # dejaba el enlace restaurado a la generación anterior tras
        # --rollback/deactivate en lugar de retirarlo.
        header = "kind\tpath\tsource\tsha256\tbackup"
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            b = ActivationBase("run")
            b.setUp()
            try:
                env = {**b.env, **extra}
                a = b.generation("aaa-a", {"bin/tool": "a"})
                b.run_engine(a, env=env)
                with b.journal.open("a", encoding="utf-8") as fh:
                    for _ in range(3000):
                        fh.write(header + "\n")
                        fh.write(f"present\t{b.prefix}/bin/tool\t"
                                 f"{a}/bin/tool\t-\t-\n")
                gb = b.generation("bbb-b", {"bin/tool": "b"})
                b.run_engine(gb, "--upgrade-from", str(a), env=env)
                lines = b.journal.read_text(encoding="utf-8").splitlines()
                self.assertLess(len(lines), 10, tag)
                self.assertEqual(lines[0], header)
                b.run_engine(rollback=True, env=env)
                self.assertFalse((b.prefix / "bin/tool").exists()
                                 or (b.prefix / "bin/tool").is_symlink(),
                                 tag)
            finally:
                b.tearDown()

    def test_compact_journal_replaced_relink_restaura_backup(self):
        # Regresión de auditoría: replaced(backup APT)->relink no puede
        # perder el backup original al compactar; rollback debe devolver el
        # fichero previo a termux-nix. Se cubren las dos rutas (Python/Bash).
        header = "kind\tpath\tsource\tsha256\tbackup"
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            b = ActivationBase("run")
            b.setUp()
            try:
                env = {**b.env, **extra}
                target = b.prefix / "bin" / "tool"
                target.write_text("APT\n")
                a = b.generation("aaa-a", {"bin/tool": "a"})
                b.run_engine(a, "--on-collision", "replace", env=env)
                with b.journal.open("a", encoding="utf-8") as fh:
                    for _ in range(3000):
                        fh.write(header + "\n")
                        fh.write(f"present\t{target}\t{a}/bin/tool\t-\t-\n")
                gb = b.generation("bbb-b", {"bin/tool": "b"})
                b.run_engine(gb, "--upgrade-from", str(a), env=env)
                lines = b.journal.read_text(encoding="utf-8").splitlines()
                self.assertLess(len(lines), 10, tag)
                b.run_engine(rollback=True, env=env)
                self.assertFalse(target.is_symlink(), tag)
                self.assertEqual(target.read_text(), "APT\n", tag)
            finally:
                b.tearDown()

    def test_delta_failure_keeps_previous_activation(self):
        a = self.generation("aaa-old", {"bin/old": "o"})
        b = self.generation("bbb-new", {"bin/aaa-new": "n",
                                        "bin/zzz-taken": "x"})
        (self.prefix / "bin/zzz-taken").write_text("APT")
        self.run_engine(a)
        journal_before = self.journal.read_text()
        result = self.run_engine(b, "--upgrade-from", str(a), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("colisión", result.stderr)
        self.assertEqual(os.readlink(self.prefix / "bin/old"),
                         str(a / "bin/old"))
        self.assertFalse((self.prefix / "bin/aaa-new").exists())
        self.assertEqual(self.journal.read_text(), journal_before)
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "bin/old").exists())

    def test_delta_restores_replaced_backup(self):
        (self.prefix / "bin/tool").write_text("APT")
        a = self.generation("aaa-old", {"bin/tool": "nix-a"})
        b = self.generation("bbb-new", {"bin/other": "o"})
        self.run_engine(a, "--on-collision", "replace")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")
        self.assertTrue((self.prefix / "bin/other").is_symlink())
        self.run_engine(rollback=True)
        self.assertEqual((self.prefix / "bin/tool").read_text(), "APT")
        self.assertFalse((self.prefix / "bin/other").exists())

    def test_delta_conffile_user_modified_keeps_dpkg_new(self):
        a = self.generation("aaa-old", {"etc/foo.conf": "v1"},
                            conffiles=["etc/foo.conf"])
        b = self.generation("bbb-new", {"etc/foo.conf": "v2"},
                            conffiles=["etc/foo.conf"])
        self.run_engine(a)
        target = self.prefix / "etc/foo.conf"
        target.write_text("usuario")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(target.read_text(), "usuario")
        self.assertEqual((self.prefix / "etc/foo.conf.dpkg-new").read_text(), "v2")
        self.run_engine(rollback=True)
        self.assertEqual(target.read_text(), "usuario")
        self.assertFalse((self.prefix / "etc/foo.conf.dpkg-new").exists())

    def test_chained_deltas_after_remove_and_reinstall(self):
        a = self.generation("aaa-one", {"bin/tool": "v1"})
        b = self.generation("bbb-two", {"bin/other": "o"})
        c = self.generation("ccc-three", {"bin/tool": "v3"})
        self.run_engine(a)
        self.run_engine(b, "--upgrade-from", str(a))
        result = self.run_engine(c, "--upgrade-from", str(b))
        self.assertNotIn("se conserva", result.stderr)
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(c / "bin/tool"))
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "bin/tool").exists())
        self.assertFalse((self.prefix / "bin/other").exists())

    def test_delta_requires_previous_generation_in_store(self):
        a = self.generation("aaa-old", {"bin/old": "o"})
        b = self.generation("bbb-new", {"bin/new": "n"})
        self.run_engine(a)
        outside = self.base / "outside"
        outside.mkdir()
        result = self.run_engine(b, "--upgrade-from", str(outside),
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("debe estar en", result.stderr)
        self.assertTrue((self.prefix / "bin/old").is_symlink())

    def test_delta_muchos_ficheros_mismo_paquete_y_rollback(self):
        # Ejercita las cachés del plan/delta: muchos targets del mismo paquete
        # (termux-meta/realpath) y enlaces en directorios compartidos.
        pkg = self.store / ("a" * 32 + "-termux-big-1.0-x86_64")
        (pkg / "nix-support" / "control").mkdir(parents=True)
        (pkg / "nix-support" / "termux-meta").write_text(
            "pkg=big\nversion=1.0\narch=x86_64\n")
        (pkg / "nix-support" / "control" / "conffiles").write_text(
            f"{self.prefix}/etc/big.conf\n")
        files = {}
        for i in range(160):
            rel = f"share/big/dir{i % 8}/f{i:03d}"
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"#{i}\n")
            files[rel] = path
        (pkg / "etc").mkdir()
        (pkg / "etc/big.conf").write_text("conf\n")
        files["etc/big.conf"] = pkg / "etc/big.conf"

        a = self.store / "aaa-big-a"
        b = self.store / "bbb-big-b"
        for gen, take in ((a, 120), (b, 160)):
            entries = list(files.items())[:take]
            entries.append(("etc/big.conf", pkg / "etc/big.conf"))
            for rel, target in entries:
                dst = gen / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.symlink_to(target)
        self.run_engine(a)
        self.run_engine(b, "--upgrade-from", str(a))
        for rel in list(files)[120:]:
            if rel == "etc/big.conf":
                continue
            self.assertTrue((self.prefix / rel).is_symlink())
            self.assertEqual(os.readlink(self.prefix / rel),
                             str(pkg / rel))
        self.assertEqual((self.prefix / "etc/big.conf").read_text(), "conf\n")
        self.run_engine(rollback=True)
        for rel in files:
            self.assertFalse((self.prefix / rel).exists()
                             or (self.prefix / rel).is_symlink())


    def test_delta_sana_journal_tras_interrupcion_con_enlace_ya_en_b(self):
        # Simula SIGKILL tras reemplazar el enlace pero antes de anexar el
        # delta al journal: el journal sigue en A y el enlace ya está en B.
        a = self.generation("aaa-old", {"bin/change": "c1"})
        b = self.generation("bbb-new", {"bin/change": "c2"})
        c = self.generation("ccc-new", {"bin/change": "c3"})
        self.run_engine(a)
        link = self.prefix / "bin/change"
        link.unlink()
        link.symlink_to(b / "bin/change")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(os.readlink(link), str(b / "bin/change"))
        # Con el journal sanado, un upgrade posterior a C relinka de verdad
        # (sin la corrección se conservaba B por "cambió").
        self.run_engine(c, "--upgrade-from", str(b))
        self.assertEqual(os.readlink(link), str(c / "bin/change"))

    def test_delta_repara_enlace_divergente_aunque_journal_diga_b(self):
        # Journal dice B pero el enlace físico apunta a A: el motor no debe
        # fiarse del atajo old == source.
        a = self.generation("aaa-old", {"bin/change": "c1"})
        b = self.generation("bbb-new", {"bin/change": "c2"})
        self.run_engine(a)
        self.run_engine(b, "--upgrade-from", str(a))
        link = self.prefix / "bin/change"
        link.unlink()
        link.symlink_to(a / "bin/change")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(os.readlink(link), str(b / "bin/change"))

    def test_delta_legacy_equivalent_links_skip_fs_and_journal(self):
        p1 = self.store / "pkg-one"
        (p1 / "bin").mkdir(parents=True)
        (p1 / "bin/tool").write_text("one")
        a = self.store / "aaa-gen"
        b = self.store / "bbb-gen"
        for gen in (a, b):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(p1 / "bin/tool")
        link = self.prefix / "bin/tool"
        link.symlink_to(a / "bin/tool")
        header = "kind\tpath\tsource\tsha256\tbackup\n"
        self.journal.write_text(
            header + f"symlink\t{link}\t{a}/bin/tool\t-\t-\n")
        before = self.journal.read_text()
        r = self.run_engine(b, "--upgrade-from", str(a),
                            env={**self.env, "TERMUX_NIX_TIMING": "1"})
        self.assertEqual(os.readlink(link), str(a / "bin/tool"))
        self.assertEqual(self.journal.read_text(), before)
        self.assertNotIn("timing: compact", r.stderr)

    def test_delta_without_records_skips_header_and_compact(self):
        pkg = self.store / "pkg-real"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        a = self.store / "aaa-gen"
        b = self.store / "bbb-gen"
        for gen in (a, b):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        self.run_engine(a)
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg / "bin/tool"))
        before = self.journal.read_text()
        r = self.run_engine(b, "--upgrade-from", str(a),
                            env={**self.env, "TERMUX_NIX_TIMING": "1"})
        self.assertEqual(self.journal.read_text(), before)
        self.assertNotIn("timing: compact", r.stderr)

    def test_delta_preserves_externally_modified_target(self):
        pkg = self.store / "pkg-real"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        other = self.store / "pkg-other"
        (other / "bin").mkdir(parents=True)
        (other / "bin/tool").write_text("user")
        a = self.store / "aaa-gen"
        b = self.store / "bbb-gen"
        for gen in (a, b):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        (b / "bin/new").symlink_to(other / "bin/tool")
        self.run_engine(a)
        link = self.prefix / "bin/tool"
        link.unlink()
        link.symlink_to(other / "bin/tool")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(os.readlink(link), str(other / "bin/tool"))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(other / "bin/tool"))
        # El delta solo registró el path nuevo; el modificado no se tocó.
        self.assertEqual(self.journal.read_text().count(
            f"\t{link}\t"), 1)

    def test_delta_legacy_changed_package_relinks_and_rollback_restores(self):
        p1 = self.store / "pkg-one"
        (p1 / "bin").mkdir(parents=True)
        (p1 / "bin/tool").write_text("one")
        p2 = self.store / "pkg-two"
        (p2 / "bin").mkdir(parents=True)
        (p2 / "bin/tool").write_text("two")
        a = self.store / "aaa-gen"
        b = self.store / "bbb-gen"
        (a / "bin").mkdir(parents=True)
        (a / "bin/tool").symlink_to(p1 / "bin/tool")
        (b / "bin").mkdir(parents=True)
        (b / "bin/tool").symlink_to(p2 / "bin/tool")
        link = self.prefix / "bin/tool"
        link.symlink_to(a / "bin/tool")
        header = "kind\tpath\tsource\tsha256\tbackup\n"
        self.journal.write_text(
            header + f"present\t{link}\t{a}/bin/tool\t-\t-\n")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(os.readlink(link), str(p2 / "bin/tool"))
        self.assertIn("relink", self.journal.read_text())
        self.run_engine(rollback=True)
        self.assertEqual(os.readlink(link), str(a / "bin/tool"))

    def test_early_noop_accepts_canonical_and_legacy_sources(self):
        pkg = self.store / "pkg-real"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        a = self.store / "aaa-gen"
        (a / "bin").mkdir(parents=True)
        (a / "bin/tool").symlink_to(pkg / "bin/tool")
        self.run_engine(a)
        link = self.prefix / "bin/tool"
        self.assertEqual(os.readlink(link), str(pkg / "bin/tool"))
        before = self.journal.read_text()
        r = self.run_engine(a, "--upgrade-from", str(a),
                            env={**self.env, "TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: noop_check", r.stderr)
        self.assertEqual(self.journal.read_text(), before)
        # Journal y enlace legacy de la generación: equivalente por realpath.
        self.journal.write_text(
            before.replace(str(pkg / "bin/tool"), str(a / "bin/tool")))
        link.unlink()
        link.symlink_to(a / "bin/tool")
        legacy_journal = self.journal.read_text()
        r2 = self.run_engine(a, "--upgrade-from", str(a),
                             env={**self.env, "TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: noop_check", r2.stderr)
        self.assertEqual(self.journal.read_text(), legacy_journal)
        self.assertEqual(os.readlink(link), str(a / "bin/tool"))


class MaintenanceTests(ActivationBase):
    """Scripts preinst/postinst/prerm/postrm por paquete."""

    def package(self, name, files, scripts=()):
        pkg = self.store / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True, exist_ok=True)
        for script, body in scripts.items():
            (control / script).write_text(body)
        return pkg

    def generation_of(self, name, packages):
        gen = self.store / name
        for pkg in packages:
            for path in pkg.rglob("*"):
                if not path.is_file() or "nix-support" in path.parts:
                    continue
                target = gen / path.relative_to(pkg)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(path)
        return gen

    def script(self, kind, name, log):
        return (f'#!/bin/sh\necho "{kind} {name} $1" >> {log}\n')

    def test_postinst_and_prerm_run_in_order(self):
        log = self.base / "maint.log"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "postinst": self.script("postinst", "pkg1", log),
            "prerm": self.script("prerm", "pkg1", log),
        })
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.run_engine(rollback=True)
        self.assertEqual(log.read_text().splitlines(),
                         ["postinst pkg1 configure", "prerm pkg1 remove"])

    def test_postinst_reading_stdin_does_not_hang(self):
        # Los scripts de mantenimiento no deben poder leer stdin: el bucle de
        # run_maint_all tiene como stdin la lista de paquetes, así que un
        # postinst que lea se comería el paquete siguiente (y sin datos se
        # colgaría en una terminal interactiva). El pipe del test nunca da EOF
        # ni datos; con el arreglo los dos postinst corren.
        log = self.base / "maint.log"
        pkg1 = self.package("pkg1", {"bin/a": "a"}, {
            "postinst": f"#!/bin/sh\nread -r line\necho \"pkg1 leyo: $line\" >> {log}\n"})
        pkg2 = self.package("pkg2", {"bin/b": "b"}, {
            "postinst": self.script("postinst", "pkg2", log)})
        gen = self.generation_of("gen-a", [pkg1, pkg2])
        read_fd, write_fd = os.pipe()
        try:
            result = subprocess.run(
                ["bash", str(ENGINE), "--prefix", str(self.prefix),
                 "--journal", str(self.journal), "--generation", str(gen)],
                env=self.env, capture_output=True, text=True,
                stdin=read_fd, timeout=60, check=False)
        finally:
            os.close(read_fd)
            os.close(write_fd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(),
                         ["pkg1 leyo: ", "postinst pkg2 configure"])

    def meta(self, pkg, name="pkg1", version="1.0"):
        (pkg / "nix-support" / "termux-meta").write_text(
            f"pkg={name}\nversion={version}\narch=x86_64\n")

    def test_maintscript_receives_version_and_name(self):
        log = self.base / "maint.log"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "postinst": (f'#!/bin/sh\necho "$1|$2|$DPKG_MAINTSCRIPT_NAME|'
                         f'$DPKG_MAINTSCRIPT_ARCH|$DPKG_MAINTSCRIPT_PACKAGE" >> {log}\n')})
        self.meta(pkg, version="5.6")
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertEqual(log.read_text().splitlines(),
                         ["configure|5.6|postinst|x86_64|pkg1"])

    def test_update_alternatives_shim(self):
        pkg = self.package("pkg1", {"bin/nano": "x", "bin/editor": "y"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install $PREFIX/bin/editor editor "
                         "$PREFIX/bin/nano 50\n"
                         "update-alternatives --set editor $PREFIX/bin/nano\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        editor = self.prefix / "bin" / "editor"
        self.assertTrue(editor.is_symlink())
        self.assertEqual(os.readlink(editor),
                         str(self.prefix / "etc/alternatives/editor"))
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/editor"),
                         str(self.prefix / "bin/nano"))
        reg = (self.prefix / "var/lib/termux-nix/alternatives.tsv")
        self.assertIn("editor", reg.read_text())

    def test_update_alternatives_registro_ilegible_falla_controlado(self):
        if os.geteuid() == 0:
            self.skipTest("chmod 0 no bloquea lecturas de root")
        pkg = self.package("pkg1", {"bin/nano": "x", "bin/editor": "y"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install $PREFIX/bin/editor editor "
                         "$PREFIX/bin/nano 50\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        reg = self.prefix / "var/lib/termux-nix/alternatives.tsv"
        original = reg.read_text(encoding="utf-8")
        reg.chmod(0)
        try:
            proc = subprocess.run(
                [str(self.prefix / "bin" / "update-alternatives"),
                 "--list", "editor"],
                capture_output=True, text=True,
                env={**os.environ, "PREFIX": str(self.prefix)})
        finally:
            reg.chmod(0o644)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("update-alternatives:", proc.stderr)
        self.assertIn("no se pudo leer", proc.stderr)
        self.assertEqual(reg.read_text(encoding="utf-8"), original)

    def test_update_alternatives_remove_last_cleans_links(self):
        # Crítico M10 #3: al quitar la última alternativa no deben quedar
        # enlaces colgantes (master -> /etc/alternatives/<nombre>).
        pkg = self.package("pkg1", {"bin/nano": "x", "bin/editor": "y"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install $PREFIX/bin/editor editor "
                         "$PREFIX/bin/nano 50\n"
                         "update-alternatives --remove editor $PREFIX/bin/nano\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        editor = self.prefix / "bin/editor"
        self.assertFalse(editor.is_symlink() or editor.exists(),
                         "quedó el master link colgando")
        self.assertFalse((self.prefix / "etc/alternatives/editor").is_symlink())

    def test_update_alternatives_remove_specific_path(self):
        # Ronda 3 del crítico: --remove <name> <path> debe borrar ESA ruta,
        # no la primera fila (reg_first no debe pisar la variable path).
        pkg = self.package("pkg1", {"bin/a": "a", "bin/b": "b", "bin/tool": "t"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install $PREFIX/bin/tool tool "
                         "$PREFIX/bin/a 5\n"
                         "update-alternatives --install $PREFIX/bin/tool tool "
                         "$PREFIX/bin/b 7\n"
                         "update-alternatives --remove tool $PREFIX/bin/b\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        reg = (self.prefix / "var/lib/termux-nix/alternatives.tsv").read_text()
        self.assertIn("/bin/a", reg)
        self.assertNotIn("/bin/b", reg)
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/tool"),
                         str(self.prefix / "bin/a"))

    def test_update_alternatives_set_unregistered_fails(self):
        # --set a una ruta no registrada: dpkg falla; el shim tambien (y
        # no borra los enlaces buenos).
        pkg = self.package("pkg1", {"bin/a": "a", "bin/tool": "t"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install $PREFIX/bin/tool tool "
                         "$PREFIX/bin/a 5\n"
                         "update-alternatives --set tool $PREFIX/bin/ghost\n")})
        gen = self.generation_of("gen-a", [pkg])
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        # El rollback (altsnap) deja el registro como antes de la tx:
        # sin enlaces de alternativas creados por el postinst fallido.
        self.assertFalse((self.prefix / "etc/alternatives/tool").is_symlink())

    def test_update_alternatives_guard_upstream_instala_en_prefix_bin(self):
        # El postinst generado por termux-packages solo registra si existe
        # exactamente $PREFIX/bin/update-alternatives; antes el shim vivía
        # solo en $TOOL_DIR y vim se instalaba sin enlaces públicos.
        guard = (
            "#!/bin/sh\n"
            "if [ \"$1\" = 'configure' ]; then\n"
            "  if [ -x \"$PREFIX/bin/update-alternatives\" ]; then\n"
            "    update-alternatives --install \"$PREFIX/bin/vim\" vim "
            "\"$PREFIX/libexec/vim/vim\" 50 \\\n"
            "      --slave \"$PREFIX/share/man/man1/vim.1.gz\" vim.1.gz "
            "\"$PREFIX/share/man/man1/vim.1.gz\"\n"
            "  fi\n"
            "fi\n")
        pkg = self.package("pkg1", {
            "libexec/vim/vim": "#!/bin/sh\necho vim-ok\n",
            "share/man/man1/vim.1.gz": "man\n",
        }, {"postinst": guard})
        gen = self.generation_of("gen-a", [pkg])
        (pkg / "libexec/vim/vim").chmod(0o755)
        self.run_engine(gen)
        pub = self.prefix / "bin/update-alternatives"
        self.assertTrue(pub.is_file())
        self.assertTrue(os.access(pub, os.X_OK))
        vim = self.prefix / "bin/vim"
        self.assertTrue(vim.is_symlink())
        self.assertEqual(os.readlink(vim),
                         str(self.prefix / "etc/alternatives/vim"))
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/vim"),
                         str(self.prefix / "libexec/vim/vim"))
        man = self.prefix / "share/man/man1/vim.1.gz"
        self.assertTrue(man.is_symlink())
        self.assertEqual(os.readlink(man),
                         str(self.prefix / "etc/alternatives/vim.1.gz"))
        out = subprocess.run([str(vim)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("vim-ok", out.stdout)

    def test_preinstala_shim_alternatives_conserva_symlink_previo(self):
        real = self.prefix / "bin" / "dpkg-alt-real"
        real.write_text("#!/bin/sh\nexit 0\n")
        pub = self.prefix / "bin" / "update-alternatives"
        pub.symlink_to(real)
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        bak = self.prefix / "bin" / "update-alternatives.pre-termux-nix"
        self.assertTrue(bak.is_symlink())
        self.assertEqual(os.readlink(bak), str(real))
        self.assertTrue(pub.is_file() and not pub.is_symlink())

    def test_update_alternatives_public_link_reemplaza_symlink_a_directorio(self):
        pkg = self.package("pkg1", {"bin/a": "a"}, {
            "postinst": ("#!/bin/sh\n"
                         "update-alternatives --install \"$PREFIX/bin/linkdir\" "
                         "linkdir \"$PREFIX/bin/a\" 10\n")})
        gen = self.generation_of("gen-a", [pkg])
        realdir = self.prefix / "realdir"
        realdir.mkdir()
        link = self.prefix / "bin" / "linkdir"
        link.symlink_to(realdir)
        self.run_engine(gen)
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link),
                         str(self.prefix / "etc/alternatives/linkdir"))
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/linkdir"),
                         str(self.prefix / "bin/a"))
        self.assertEqual(list(realdir.iterdir()), [])

    def test_update_alternatives_esclavo_compartido_no_se_borra(self):
        pkg = self.package("pkg1", {
            "bin/a": "a", "bin/b": "b", "bin/c": "c",
            "share/man/man1/a.1.gz": "man-a",
            "share/man/man1/b.1.gz": "man-b",
        }, {
            "postinst": (
                "#!/bin/sh\n"
                "ua() { update-alternatives \"$@\"; }\n"
                "ua --install \"$PREFIX/bin/one\" one \"$PREFIX/bin/a\" 10 "
                "--slave \"$PREFIX/share/man/man1/shared.1.gz\" shared.1.gz "
                "\"$PREFIX/share/man/man1/a.1.gz\"\n"
                "ua --install \"$PREFIX/bin/two\" two \"$PREFIX/bin/b\" 20 "
                "--slave \"$PREFIX/share/man/man1/shared.1.gz\" shared.1.gz "
                "\"$PREFIX/share/man/man1/b.1.gz\"\n"
                "ua --install \"$PREFIX/bin/one\" one \"$PREFIX/bin/c\" 30\n"),
        })
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        shared = self.prefix / "share/man/man1/shared.1.gz"
        self.assertTrue(shared.is_symlink())
        self.assertEqual(os.readlink(shared),
                         str(self.prefix / "etc/alternatives/shared.1.gz"))
        self.assertEqual(
            os.readlink(self.prefix / "etc/alternatives/shared.1.gz"),
            str(self.prefix / "share/man/man1/b.1.gz"))

    def test_update_alternatives_slaves_prioridad_manual_auto_y_remove(self):
        pkg = self.package("pkg1", {
            "bin/a": "a", "bin/b": "b",
            "share/man/man1/a.1.gz": "a", "share/man/man1/b.1.gz": "b",
        }, {
            "postinst": (
                "#!/bin/sh\n"
                "ua() { update-alternatives \"$@\"; }\n"
                "ua --install \"$PREFIX/bin/editor\" editor \"$PREFIX/bin/a\" 10 "
                "--slave \"$PREFIX/share/man/man1/editor.1.gz\" editor.1.gz "
                "\"$PREFIX/share/man/man1/a.1.gz\"\n"
                "ua --install \"$PREFIX/bin/editor\" editor \"$PREFIX/bin/b\" 20 "
                "--slave \"$PREFIX/share/man/man1/editor.1.gz\" editor.1.gz "
                "\"$PREFIX/share/man/man1/b.1.gz\"\n"),
        })
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        pub = self.prefix / "bin/update-alternatives"
        env = dict(self.env, PREFIX=str(self.prefix))
        # Auto elige la prioridad mayor y actualiza el esclavo.
        self.assertEqual(os.readlink(self.prefix / "bin/editor"),
                         str(self.prefix / "etc/alternatives/editor"))
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/editor"),
                         str(self.prefix / "bin/b"))
        self.assertEqual(
            os.readlink(self.prefix / "etc/alternatives/editor.1.gz"),
            str(self.prefix / "share/man/man1/b.1.gz"))
        # Selección manual respetada al registrar otra prioridad mayor.
        subprocess.run([str(pub), "--set", "editor", str(self.prefix / "bin/a")],
                       env=env, check=True, capture_output=True)
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/editor"),
                         str(self.prefix / "bin/a"))
        self.assertEqual(
            os.readlink(self.prefix / "etc/alternatives/editor.1.gz"),
            str(self.prefix / "share/man/man1/a.1.gz"))
        # --auto vuelve a la prioridad mayor.
        subprocess.run([str(pub), "--auto", "editor"], env=env, check=True,
                       capture_output=True)
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/editor"),
                         str(self.prefix / "bin/b"))
        # consulta y listado no fallan y muestran el esclavo.
        q = subprocess.run([str(pub), "--query", "editor"], env=env,
                           capture_output=True, text=True, check=True)
        self.assertIn("editor.1.gz", q.stdout)
        ls = subprocess.run([str(pub), "--list", "editor"], env=env,
                            capture_output=True, text=True, check=True)
        self.assertIn(str(self.prefix / "bin/a"), ls.stdout)
        # Retirar el candidato seleccionado cae al otro y retira el esclavo
        # si ya no pertenece a ningún candidato restante.
        subprocess.run([str(pub), "--remove", "editor", str(self.prefix / "bin/b")],
                       env=env, check=True, capture_output=True)
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/editor"),
                         str(self.prefix / "bin/a"))
        self.assertEqual(
            os.readlink(self.prefix / "etc/alternatives/editor.1.gz"),
            str(self.prefix / "share/man/man1/a.1.gz"))
        subprocess.run([str(pub), "--remove", "editor", str(self.prefix / "bin/a")],
                       env=env, check=True, capture_output=True)
        self.assertFalse((self.prefix / "etc/alternatives/editor").is_symlink())
        self.assertFalse((self.prefix / "bin/editor").is_symlink())
        self.assertFalse((self.prefix / "etc/alternatives/editor.1.gz").is_symlink())
        self.assertFalse((self.prefix / "share/man/man1/editor.1.gz").is_symlink())

    def test_update_alternatives_rollback_restaura_esclavos(self):
        pkg = self.package("pkg1", {
            "bin/nano": "nano-prev", "bin/tool": "tool",
            "share/man/man1/nano.1.gz": "man",
        }, {
            "postinst": (
                "#!/bin/sh\n"
                "update-alternatives --install \"$PREFIX/bin/editor\" editor "
                "\"$PREFIX/bin/tool\" 50 "
                "--slave \"$PREFIX/share/man/man1/editor.1.gz\" editor.1.gz "
                "\"$PREFIX/share/man/man1/nano.1.gz\"\n"),
        })
        (self.prefix / "bin/nano").write_text("nano-previo\n")
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen, "--on-collision", "keep")
        self.assertTrue((self.prefix / "bin/editor").is_symlink())
        self.assertTrue((self.prefix / "share/man/man1/editor.1.gz").is_symlink())
        self.run_engine(rollback=True)
        self.assertFalse((self.prefix / "bin/editor").is_symlink())
        self.assertFalse((self.prefix / "etc/alternatives/editor").is_symlink())
        self.assertFalse((self.prefix / "share/man/man1/editor.1.gz").is_symlink())
        self.assertFalse((self.prefix / "etc/alternatives/editor.1.gz").is_symlink())

    # --- M10.1: transacciones de mantenimiento ---

    def maint_package(self, loop=False):
        body = (
            "#!/bin/sh\n"
            "mkdir -p $PREFIX/share\n"
            "echo creado > $PREFIX/share/creado.txt\n"
            "echo modificado > $PREFIX/etc/preexistente.conf\n"
            "rm -f $PREFIX/etc/borrable.conf\n"
            "update-alternatives --install $PREFIX/bin/editor editor "
            "$PREFIX/bin/nano 50\n")
        if loop:
            body += (": > $PREFIX/.maint-marker\n"
                     "while [ ! -e $PREFIX/.maint-stop ]; do :; done\n")
        return self.package("pkg1", {"bin/nano": "x", "bin/tool": "t"},
                            {"postinst": body})

    def seed_user_files(self):
        (self.prefix / "etc").mkdir(exist_ok=True)
        (self.prefix / "etc/preexistente.conf").write_text("original\n")
        (self.prefix / "etc/borrable.conf").write_text("borrable\n")
        # bin/nano preexistente como fichero regular (la generación lo
        # colisiona en modo keep): es el destino de la alternativa.
        (self.prefix / "bin/nano").write_text("nano-previo\n")

    def seed_alternatives(self):
        state = self.prefix / "var/lib/termux-nix"
        state.mkdir(parents=True, exist_ok=True)
        (state / "alternatives.tsv").write_text(
            f"tool\t{self.prefix}/bin/tool\t{self.prefix}/bin/nano\t10\n")
        (self.prefix / "etc/alternatives").mkdir(parents=True, exist_ok=True)
        (self.prefix / "etc/alternatives/tool").symlink_to(
            self.prefix / "bin/nano")
        tool = self.prefix / "bin/tool"
        if tool.exists() or tool.is_symlink():
            tool.unlink()
        tool.symlink_to(self.prefix / "etc/alternatives/tool")

    def assert_maint_effects_present(self):
        self.assertEqual((self.prefix / "share/creado.txt").read_text(), "creado\n")
        self.assertEqual((self.prefix / "etc/preexistente.conf").read_text(),
                         "modificado\n")
        self.assertFalse((self.prefix / "etc/borrable.conf").exists())
        self.assertTrue((self.prefix / "bin/editor").is_symlink())

    def assert_maint_effects_reverted(self):
        self.assertFalse((self.prefix / "share/creado.txt").exists())
        self.assertEqual((self.prefix / "etc/preexistente.conf").read_text(),
                         "original\n")
        self.assertEqual((self.prefix / "etc/borrable.conf").read_text(),
                         "borrable\n")
        self.assertFalse((self.prefix / "bin/editor").is_symlink()
                         or (self.prefix / "bin/editor").exists())

    def test_maint_effects_recorded_and_rolled_back(self):
        self.seed_user_files()
        self.seed_alternatives()
        pkg = self.maint_package()
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen, "--on-collision", "keep")
        self.assert_maint_effects_present()
        journal = self.journal.read_text()
        self.assertIn("maint-created", journal)
        self.assertIn("maint-modified", journal)
        self.assertIn("maint-deleted", journal)
        self.assertIn("altsnap", journal)
        self.run_engine(rollback=True)
        self.assert_maint_effects_reverted()
        # La alternativa preexistente sigue registrada y enlazada.
        reg = (self.prefix / "var/lib/termux-nix/alternatives.tsv").read_text()
        self.assertIn("tool", reg)
        self.assertNotIn("editor", reg)
        self.assertEqual(os.readlink(self.prefix / "etc/alternatives/tool"),
                         str(self.prefix / "bin/nano"))

    def run_engine_killed(self, sig):
        """Arranca el motor con un postinst en bucle y lo mata por signal
        al grupo de procesos; devuelve el proceso terminado."""
        import signal as signal_mod
        import time
        pkg = self.maint_package(loop=True)
        gen = self.generation_of("gen-a", [pkg])
        proc = subprocess.Popen(
            ["bash", str(ENGINE), "--prefix", str(self.prefix),
             "--journal", str(self.journal), "--generation", str(gen),
             "--on-collision", "keep"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True)
        marker = self.prefix / ".maint-marker"
        deadline = time.time() + 60
        while not marker.exists():
            if proc.poll() is not None:
                self.fail(f"motor murió antes del marker: {proc.stderr.read()}")
            if time.time() > deadline:
                os.killpg(proc.pid, signal_mod.SIGKILL)
                self.fail("el postinst no llegó al bucle")
            time.sleep(0.05)
        # El wrapper `timeout` del motor pone al postinst en otro grupo:
        # hay que matar el árbol entero, no solo el grupo del líder.
        def descendants(pid):
            out = subprocess.run(["pgrep", "-P", str(pid)],
                                 capture_output=True, text=True).stdout
            kids = []
            for tok in out.split():
                kids.append(int(tok))
                kids.extend(descendants(int(tok)))
            return kids
        tree = descendants(proc.pid)
        for pid in reversed(tree):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        try:
            os.kill(proc.pid, sig)
        except ProcessLookupError:
            pass
        proc.wait(timeout=60)
        return proc

    def test_sigterm_during_postinst_rolls_back(self):
        import signal as signal_mod
        self.seed_user_files()
        self.seed_alternatives()
        self.run_engine_killed(signal_mod.SIGTERM)
        # El trap de activación revierte solo: estado final = inicial.
        self.assert_maint_effects_reverted()
        self.assertFalse((self.prefix / ".maint-marker").exists())

    def test_sigkill_during_postinst_manual_rollback(self):
        import signal as signal_mod
        self.seed_user_files()
        self.seed_alternatives()
        self.run_engine_killed(signal_mod.SIGKILL)
        # Nada revertido aún (el journal quedó a mitad).
        self.assert_maint_effects_present()
        self.run_engine(rollback=True)
        self.assert_maint_effects_reverted()
        self.assertFalse((self.prefix / ".maint-marker").exists())

    def test_maint_effects_newline_filename(self):
        # Crítico R6: ruta con newline no rompe el manifiesto (base64) y
        # el rollback la restaura vía undo en vuelo.
        weird = self.prefix / "etc/bad\nname.txt"
        weird.parent.mkdir(parents=True, exist_ok=True)
        weird.write_text("original\n")
        pkg = self.package("pkg1", {"bin/tool": "t"}, {
            "postinst": ("#!/bin/sh\n"
                         "printf 'modificado\\n' > \"$PREFIX/etc/bad\nname.txt\"\n"
                         "printf x > \"$PREFIX/share-creado.txt\"\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertEqual(weird.read_text(), "modificado\n")
        self.run_engine(rollback=True)
        self.assertEqual(weird.read_text(), "original\n")
        self.assertFalse((self.prefix / "share-creado.txt").exists())

    def test_delta_obsolete_conffile_through_symlinked_dir(self):
        # Escenario mirrors de DroidLoom (R8): cadena prefijo ->
        # generacion -> payload (dirs 0555, ficheros 0444 como en el
        # store real). Al retirar el conffile obsoleto en un delta, el
        # backup NO debe fallar EACCES ni mutar el payload, y el
        # rollback debe restaurar fichero y symlink de directorio.
        def payload(name, files):
            base = self.store / name
            asia = base / "etc/termux/mirrors/asia"
            asia.mkdir(parents=True)
            for fn, content in files.items():
                (asia / fn).write_text(content)
                (asia / fn).chmod(0o444)
            control = base / "nix-support/control"
            control.mkdir(parents=True)
            (control / "conffiles").write_text(
                f"{self.prefix}/etc/termux/mirrors/asia/"
                "mirrors.in.sahilister.net\n")
            for d in (base / "etc", base / "etc/termux",
                      base / "etc/termux/mirrors", asia):
                d.chmod(0o555)
            return base / "etc/termux/mirrors"

        p1 = payload("payload1", {"mirrors.in.sahilister.net": "mirror\n",
                                  "keep": "keep\n"})
        p2 = payload("payload2", {"keep": "keep\n"})

        def gen(name, mirrors_target):
            g = self.store / name
            (g / "etc/termux").mkdir(parents=True)
            (g / "etc/termux/mirrors").symlink_to(mirrors_target)
            return g

        gen_a = gen("aaa-a", p1)
        self.run_engine(gen_a)
        target = (self.prefix / "etc/termux/mirrors/asia"
                  / "mirrors.in.sahilister.net")
        self.assertEqual(target.read_text(), "mirror\n")
        gen_b = gen("bbb-b", p2)
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertFalse(target.exists() or target.is_symlink())
        # El payload del store quedo intacto (el mv no lo atraveso).
        self.assertEqual(
            (self.store / "payload1/etc/termux/mirrors/asia"
             / "mirrors.in.sahilister.net").read_text(), "mirror\n")
        self.run_engine(rollback=True)
        # Rollback completo: estado previo a A (sin el symlink), y el
        # payload sigue intacto en el store.
        self.assertFalse((self.prefix / "etc/termux/mirrors").is_symlink())
        self.assertEqual(
            (self.store / "payload1/etc/termux/mirrors/asia"
             / "mirrors.in.sahilister.net").read_text(), "mirror\n")

    def test_materialized_dir_user_content_preserved_on_delta(self):
        # R9: al des-materializar en un delta posterior no se borra el
        # contenido del usuario creado dentro del dir real (se desvia
        # a backup journalizado y el rollback lo devuelve).
        payload = self.store / "payload1"
        mirrors = payload / "etc/termux/mirrors/asia"
        mirrors.mkdir(parents=True)
        (mirrors / "keep").write_text("keep\n")
        for d in (payload / "etc", payload / "etc/termux",
                  payload / "etc/termux/mirrors", mirrors):
            d.chmod(0o555)
        (mirrors / "keep").chmod(0o444)

        def gen(name, target):
            g = self.store / name
            (g / "etc/termux").mkdir(parents=True)
            (g / "etc/termux/mirrors").symlink_to(target)
            return g

        gen_a = gen("aaa-a", payload / "etc/termux/mirrors")
        self.run_engine(gen_a)
        # Primera tx que materializa: retirar via delta a gen sin mirrors
        gen_empty = self.generation("bbb-empty", {"bin/tool": "b"})
        self.run_engine(gen_empty, "--upgrade-from", str(gen_a))
        # El dir quedo materializado y desviado; para la segunda parte
        # reconstruimos: activamos gen_a de nuevo (delta) y creamos
        # contenido de usuario dentro del dir ya materializable.
        self.run_engine(gen_a, "--upgrade-from", str(gen_empty))
        mirrors_path = self.prefix / "etc/termux/mirrors"
        # Forzar materializacion via un delta que retire un conffile
        # dentro (obsoleto): gen_b sin el fichero keep como conffile.
        control = gen_a / "nix-support/control"
        control.mkdir(parents=True, exist_ok=True)
        (control / "conffiles").write_text(
            f"{self.prefix}/etc/termux/mirrors/asia/keep\n")
        gen_c = self.store / "ccc-c"
        (gen_c / "etc/termux").mkdir(parents=True)
        (gen_c / "etc/termux/mirrors").symlink_to(
            payload / "etc/termux/mirrors")
        self.run_engine(gen_c, "--upgrade-from", str(gen_a))
        # Contenido de usuario dentro del dir (ya materializado o no)
        real_mirrors = mirrors_path
        if real_mirrors.is_symlink():
            real_mirrors = self.prefix / "etc/termux/realmirrors"
            real_mirrors.mkdir(parents=True, exist_ok=True)
            (real_mirrors / "user.txt").write_text("usuario\n")
            user_file = real_mirrors / "user.txt"
            link_path = mirrors_path
        else:
            user_file = real_mirrors / "user.txt"
            user_file.write_text("usuario\n")
            link_path = mirrors_path
        gen_d = self.store / "ddd-d"
        (gen_d / "etc/termux").mkdir(parents=True)
        (gen_d / "etc/termux/mirrors").symlink_to(
            payload / "etc/termux/mirrors")
        self.run_engine(gen_d, "--upgrade-from", str(gen_c))
        # El contenido del usuario no se perdio: sigue en el prefijo o
        # en el backup journalizado del dir desviado.
        diverted = [l for l in self.journal.read_text().splitlines()
                    if "materialized-diverted" in l]
        found = user_file.exists() or any(
            Path(l.split("\t")[4] + "/user.txt").exists()
            or Path(l.split("\t")[4]).joinpath("user.txt").exists()
            for l in diverted)
        self.assertTrue(found or user_file.exists(),
                        f"contenido perdido; diverted={diverted}")
        self.run_engine(rollback=True)
        # El rollback no pierde el contenido del usuario (R10).
        hits = [str(x) for x in self.prefix.rglob("user.txt")]
        self.assertTrue(hits, "user.txt perdido tras rollback")
        self.assertEqual(Path(hits[0]).read_text(), "usuario\n")

    def test_symlink_target_with_backslash_restored(self):
        # R9: destino de symlink con backslash (entrada l1) decodifica
        # rel y destino correctamente al revertir.
        with_backslash = self.prefix / "opt/target\\with\\slash"
        with_backslash.parent.mkdir(parents=True, exist_ok=True)
        with_backslash.write_text("destino\n")
        other = self.prefix / "opt/other"
        other.write_text("otro\n")
        link = self.prefix / "bin/enlace"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(with_backslash)
        pkg = self.package("pkg1", {"bin/tool": "t"}, {
            "postinst": f"#!/bin/sh\nln -sfn {other} $PREFIX/bin/enlace\n"})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertEqual(os.readlink(link), str(other))
        self.run_engine(rollback=True)
        self.assertEqual(os.readlink(link), str(with_backslash))

    def test_fresh_activation_relinks_stale_store_links(self):
        # M10.1: sin journal previo (bootstrap), un enlace que ya apunta
        # dentro del store se re-enlaza a la generación activa incluso
        # en modo keep; el rollback lo devuelve.
        gen_a = self.generation("aaa-a", {"bin/tool": "a"})
        self.run_engine(gen_a)
        self.journal.unlink()  # como al publicar el bootstrap
        gen_b = self.generation("bbb-b", {"bin/tool": "b"})
        self.run_engine(gen_b)  # keep por defecto
        tool = self.prefix / "bin/tool"
        self.assertEqual(os.readlink(tool), str(gen_b / "bin/tool"))
        self.run_engine(rollback=True)
        self.assertEqual(os.readlink(tool), str(gen_a / "bin/tool"))

    def test_maint_long_path_and_pipe_target(self):
        # R6: ruta >57 bytes (base64 sin wrap) y destino de symlink con
        # '|' (source codificado) restauran correctamente.
        long_rel = "etc/" + "d" * 70 + ".conf"
        target_with_pipe = self.prefix / "opt/target|with|pipes"
        target_with_pipe.parent.mkdir(parents=True, exist_ok=True)
        target_with_pipe.write_text("destino\n")
        new_target = self.prefix / "opt/new-target"
        new_target.write_text("nuevo\n")
        link = self.prefix / "bin/enlace"
        link.symlink_to(target_with_pipe)
        long_file = self.prefix / long_rel
        long_file.parent.mkdir(parents=True, exist_ok=True)
        long_file.write_text("original\n")
        pkg = self.package("pkg1", {"bin/tool": "t"}, {
            "postinst": ("#!/bin/sh\n"
                         f"printf 'modificado\\n' > $PREFIX/{long_rel}\n"
                         f"ln -sfn {new_target} $PREFIX/bin/enlace\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertEqual(long_file.read_text(), "modificado\n")
        self.assertEqual(os.readlink(link), str(new_target))
        self.run_engine(rollback=True)
        self.assertEqual(long_file.read_text(), "original\n")
        self.assertEqual(os.readlink(link), str(target_with_pipe))

    def test_delta_upgrade_runs_postrm_upgrade_not_remove(self):
        log = self.base / "maint.log"
        old = self.package("pkg1-v1", {"bin/tool": "v1"}, {
            "prerm": self.script("prerm", "pkg1", log),
            "postrm": self.script("postrm", "pkg1", log),
        })
        self.meta(old, version="1.0")
        new = self.package("pkg1-v2", {"bin/tool": "v2"}, {})
        self.meta(new, version="2.0")
        gen_a = self.generation_of("gen-a", [old])
        self.run_engine(gen_a)
        log.write_text("")
        gen_b = self.generation_of("gen-b", [new])
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        lines = log.read_text().splitlines()
        self.assertIn("prerm pkg1 upgrade", lines)
        self.assertIn("postrm pkg1 upgrade", lines)
        self.assertNotIn("postrm pkg1 remove", lines)

    def test_delta_removes_unmodified_obsolete_conffile(self):
        a = self.generation("gen-a", {"etc/foo.conf": "conf\n"},
                            conffiles=["etc/foo.conf"])
        self.run_engine(a)
        target = self.prefix / "etc/foo.conf"
        self.assertTrue(target.exists())
        b = self.generation("gen-b", {"bin/tool": "x"})
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertFalse(target.exists())
        self.assertIn("conffile-removed", self.journal.read_text())

    def test_failing_postinst_aborts_activation(self):
        pkg = self.package("pkg1", {"bin/tool": "x"},
                           {"postinst": "#!/bin/sh\nexit 7\n"})
        gen = self.generation_of("gen-a", [pkg])
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("falló postinst", result.stderr)
        self.assertFalse((self.prefix / "bin/tool").exists())
        self.assertFalse(self.journal.exists())
        # Los efectos del postinst no están contenidos: el journal del intento
        # se conserva para poder auditar qué se aplicó.
        self.assertIn("journal del intento conservado", result.stderr)
        self.assertEqual(len(list(self.base.glob("activation.tsv.failed"))), 1)

    def test_delta_restore_of_directory_rolls_back(self):
        # A reemplaza un directorio de APT; B lo retira (restore del dir) y
        # luego falla. El rollback debe recrear el backup del directorio y
        # permitir que la reversión de A lo devuelva entero.
        etc = self.prefix / "etc/foo"
        (etc / "sub").mkdir(parents=True)
        (etc / "sub/keep").write_text("keep")
        gen_a = self.generation("aaa-a", {"etc/foo": "a"})
        self.run_engine(gen_a, "--on-collision", "replace")
        self.assertTrue((self.prefix / "etc/foo").is_symlink())
        gen_b = self.generation("bbb-b", {"etc/bar": "b"})
        (self.prefix / "etc/bar").mkdir()
        (self.prefix / "etc/bar/x").write_text("x")
        result = self.run_engine(gen_b, "--upgrade-from", str(gen_a),
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.prefix / "etc/foo").is_symlink())
        self.run_engine(rollback=True)
        self.assertEqual((self.prefix / "etc/foo/sub/keep").read_text(), "keep")

    def test_delta_failure_after_restore_can_still_roll_back(self):
        # A reemplaza un archivo de APT; B lo retira (restore) y luego falla.
        # El rollback del delta debe recrear el backup que consumió restore
        # para que la reversión de A devuelva el archivo de APT.
        apt = self.prefix / "bin/tool"
        apt.write_text("APT")
        gen_a = self.generation("aaa-a", {"bin/tool": "a"})
        self.run_engine(gen_a, "--on-collision", "replace")
        gen_b = self.generation("bbb-b", {"bin/dir": "b"})
        (self.prefix / "bin/dir").mkdir()
        (self.prefix / "bin/dir/keep").write_text("keep")
        result = self.run_engine(gen_b, "--upgrade-from", str(gen_a),
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("colisión", result.stderr)
        # El rollback automático del delta devolvió el enlace de A.
        self.assertTrue((self.prefix / "bin/tool").is_symlink())
        self.run_engine(rollback=True)
        self.assertEqual(apt.read_text(), "APT")
        self.assertFalse(apt.is_symlink())

    def test_dry_run_does_not_run_maintenance(self):
        log = self.base / "maint.log"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "postinst": self.script("postinst", "pkg1", log),
            "prerm": self.script("prerm", "pkg1", log)})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen, "--dry-run")
        self.assertFalse(log.exists())
        self.assertFalse((self.prefix / "bin/tool").exists())
        # El plan no se mezcla con el journal real ni deja un journal falso
        # que un upgrade posterior confunda con la capa A.
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.base / "activation.tsv.dry-run").exists())

    def test_delta_dry_run_keeps_journal_and_scripts(self):
        log = self.base / "maint.log"
        pkg = self.package("pkg1", {"bin/one": "1"}, {
            "postinst": self.script("postinst", "pkg1", log)})
        a = self.generation_of("gen-a", [pkg])
        self.run_engine(a)
        before = self.journal.read_text()
        log.write_text("")
        pkg2 = self.package("pkg2", {"bin/two": "2"}, {
            "postinst": self.script("postinst", "pkg2", log)})
        b = self.generation_of("gen-b", [pkg, pkg2])
        self.run_engine(b, "--upgrade-from", str(a), "--dry-run")
        self.assertEqual(self.journal.read_text(), before)
        self.assertFalse((self.prefix / "bin/two").exists())
        self.assertEqual(log.read_text(), "")

    def test_rollback_maintenance_path_uses_package_dir(self):
        log = self.base / "path.log"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "prerm": f'#!/bin/sh\nprintf "%s\\n" "$PATH" >> {log}\n'})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.run_engine(rollback=True)
        self.assertIn(str(pkg / "bin"), log.read_text())

    def test_env_shebang_without_exec_bit(self):
        log = self.base / "maint.log"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {})
        control = pkg / "nix-support" / "control"
        script = control / "postinst"
        script.write_text(
            f'#!/usr/bin/env bash\necho "postinst pkg1" >> {log}\n')
        self.assertEqual(script.stat().st_mode & 0o111, 0)
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertIn("postinst pkg1", log.read_text())

    def test_delta_runs_scripts_only_for_changed_packages(self):
        log = self.base / "maint.log"
        p1 = self.package("p1", {"bin/one": "1"}, {
            "postinst": self.script("postinst", "p1", log)})
        p2 = self.package("p2", {"bin/two": "2a"}, {
            "postinst": self.script("postinst", "p2", log),
            "prerm": self.script("prerm", "p2", log)})
        p3 = self.package("p3", {"bin/three": "3"}, {
            "prerm": self.script("prerm", "p3", log),
            "postrm": self.script("postrm", "p3", log)})
        a = self.generation_of("gen-a", [p1, p2, p3])
        p2b = self.package("p2b", {"bin/two": "2b"}, {
            "postinst": self.script("postinst", "p2b", log),
            "prerm": self.script("prerm", "p2b", log)})
        b = self.generation_of("gen-b", [p1, p2b])
        self.run_engine(a)
        log.write_text("")
        self.run_engine(b, "--upgrade-from", str(a))
        self.assertEqual(log.read_text().splitlines(), [
            "prerm p2 remove",
            "prerm p3 remove",
            "postinst p2b configure",
            "postrm p3 remove",
        ])


    def test_no_maint_scripts_skips_snapshot(self):
        # Sin preinst/postinst no hay efectos que contener: no se toman los
        # snapshots completos del prefijo ni se escriben records de fase.
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        journal = self.journal.read_text()
        self.assertNotIn("altsnap", journal)
        self.assertNotIn("maint-created", journal)
        self.assertFalse((self.base / "activation.backup").exists())
        # Un delta sin scripts tampoco los toma.
        b = self.generation("def-new", {"bin/other": "o"})
        self.run_engine(b, "--upgrade-from", str(gen))
        self.assertNotIn("altsnap", self.journal.read_text())

    def test_timing_is_opt_in(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        plain = self.run_engine(gen)
        self.assertNotIn("timing:", plain.stderr)
        self.run_engine(rollback=True)
        timed = self.run_engine(
            gen, env={**self.env, "TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: total", timed.stderr)
        self.assertIn("timing: link", timed.stderr)

    def test_symlinked_prefix_resolves_store(self):
        real = self.base / "real"
        link = self.base / "link"
        real.mkdir()
        link.symlink_to(real)
        store = link / "nix" / "store"
        store.mkdir(parents=True)
        pkg = store / "pkg1"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True)
        log = self.base / "maint.log"
        (control / "postinst").write_text(self.script("postinst", "pkg1", log))
        gen = store / "gen-a"
        (gen / "bin").mkdir(parents=True)
        (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        env = {**self.env, "PREFIX": str(link)}
        result = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(link),
             "--journal", str(self.journal), "--generation", str(gen)],
            env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("postinst pkg1 configure", log.read_text())

    # --- P0.1: adaptador nativo de mantenimiento y registro pendiente -------
    def test_py3compile_native_compila_en_prefijo_y_no_en_store(self):
        pkg = self.package("pypkg-1.0", {
            "lib/python3.14/mod.py": "valor = 42\n",
            "bin/py3compile": "#!/bin/sh\nexit 0\n",
        }, {
            "postinst": ("#!/bin/sh\n"
                         "LD_PRELOAD='' \"$PREFIX/bin/py3compile\" -p pypkg || exit 1\n"
                         "dpkg -L pypkg > \"$PREFIX/pypkg.list\" || exit 1\n"),
            "prerm": ("#!/bin/sh\n"
                      "[ \"$1\" = remove ] && py3clean -p pypkg || true\n"),
        })
        self.meta(pkg, name="pypkg", version="1.0")
        gen = self.generation_of("gen-a", [pkg])
        result = self.run_engine(gen)
        self.assertEqual(result.returncode, 0, result.stderr)
        pycache = self.prefix / "lib/python3.14/__pycache__"
        compiled = list(pycache.glob("mod.*.pyc"))
        self.assertEqual(len(compiled), 1, result.stderr)
        self.assertFalse(list(pkg.rglob("*.pyc")),
                         "el store del paquete no debe recibir bytecode")
        listing = (self.prefix / "pypkg.list").read_text()
        self.assertIn(str(self.prefix / "lib/python3.14/mod.py"), listing)
        state = self.base
        log = (state / "maintenance.compat.tsv").read_text()
        self.assertIn("py3compile", log)
        self.assertIn("pypkg", log)
        # El rollback ejecuta prerm remove antes de retirar y py3clean limpia
        # el bytecode generado en el prefijo.
        self.run_engine(rollback=True)
        self.assertFalse(list(pycache.glob("mod.*.pyc")) if pycache.exists()
                         else [])

    def test_fallo_enmascarado_en_mantenimiento_obligatorio_aborta(self):
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "postinst": ("#!/bin/sh\n"
                         "echo 'Traceback (most recent call last):' >&2\n"
                         "echo '  File \"debpython/files.py\", line 9' >&2\n"
                         "exit 0\n"),
        })
        gen = self.generation_of("gen-a", [pkg])
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("falló postinst", result.stderr)
        self.assertIn("error enmascarado", result.stderr)
        self.assertFalse((self.prefix / "bin/tool").exists())
        self.assertFalse(self.journal.exists())
        log = (self.base / "maintenance.log.tsv").read_text()
        self.assertIn("failed-masked", log)
        self.assertTrue(list(self.base.glob("activation.tsv.failed")))

    def test_fallo_opcional_enmascarado_queda_pendiente_y_se_reintenta(self):
        pkg_a = self.package("pkgA", {"bin/a": "a"}, {})
        self.meta(pkg_a, name="pkga", version="1.0")
        gen_a = self.generation_of("gen-a", [pkg_a])
        self.run_engine(gen_a)

        marker = self.prefix / "fix.marker"
        retry_log = self.base / "retry.log"
        pkg_b_post = ("#!/bin/sh\n"
                      "if [ ! -f \"$PREFIX/fix.marker\" ]; then\n"
                      "  echo 'Traceback (most recent call last):' >&2\n"
                      "  exit 0\n"
                      "fi\n"
                      f"echo retried >> {retry_log}\n")
        pkg_b = self.package("pkgB", {"bin/b": "b"}, {
            "postinst": pkg_b_post,
        })
        self.meta(pkg_b, name="pkgb", version="2.0")
        gen_b = self.generation_of("gen-b", [pkg_b])
        result = self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertIn("se continúa y queda pendiente", result.stderr)
        pending = self.base / "maintenance-pending.tsv"
        self.assertTrue(pending.exists())
        self.assertIn(str(pkg_b), pending.read_text())
        self.assertIn("failed-masked",
                      (self.base / "maintenance.log.tsv").read_text())
        # Siguiente transacción: el pendiente se reintenta idempotentemente.
        marker.write_text("ok\n")
        pkg_c = self.package("pkgC", {"bin/c": "c"}, {})
        self.meta(pkg_c, name="pkgc", version="1.0")
        gen_c = self.generation_of("gen-c", [pkg_c])
        result = self.run_engine(gen_c, "--upgrade-from", str(gen_b))
        self.assertIn("reintento de postinst", result.stderr)
        self.assertEqual(retry_log.read_text().strip(), "retried")
        rest = pending.read_text().splitlines()
        self.assertEqual(len(rest), 1)  # solo cabecera
        self.assertIn("ok\tpkgb", (self.base / "maintenance.log.tsv").read_text())

    def test_migracion_m21_marca_pendiente_y_reintenta(self):
        # Simula instalación M21: journal/capa A ya activos y sin migrar; el
        # postinst depende de py3compile (marcador en comentario) y debe
        # reintentarse de forma idempotente en la siguiente transacción.
        log = self.base / "m21.log"
        pkg = self.package("pyold", {"bin/old": "x"}, {
            "postinst": ("#!/bin/sh\n"
                         "# usa py3compile -p pyold\n"
                         f"echo run >> {log}\n"),
        })
        self.meta(pkg, name="pyold", version="1.0")
        gen_a = self.generation_of("gen-a", [pkg])
        self.run_engine(gen_a)
        self.assertEqual(log.read_text().splitlines(), ["run"])

        # Retrocede el estado como si viniera de M21: sin log de pendientes
        # ni marca de migración (el journal y el prefijo se conservan).
        marker = self.base / "maintenance.migrated"
        if marker.exists():
            marker.unlink()
        pending = self.base / "maintenance-pending.tsv"
        if pending.exists():
            pending.unlink()
        pkg2 = self.package("new", {"bin/new": "y"}, {})
        self.meta(pkg2, name="new", version="1.0")
        gen_b = self.generation_of("gen-b", [pkg2])
        result = self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertIn("marcados pendientes", result.stderr)
        self.assertIn("reintento de postinst", result.stderr)
        self.assertEqual(log.read_text().splitlines(), ["run", "run"])
        self.assertEqual(len(pending.read_text().splitlines()), 1)

    def test_fachada_dpkg_errores_explicitos_y_sin_db_ficticia(self):
        out = self.base / "facade.txt"
        pkg = self.package("pkg1", {"bin/tool": "x"}, {
            "postinst": (
                "#!/bin/sh\n"
                "dpkg -s pkg1 >/dev/null || exit 11\n"
                "dpkg -W -f='${Package} ${Version}\\n' pkg1 > " + str(out) + " || exit 12\n"
                "if dpkg -L noexiste >/dev/null 2>&1; then exit 13; fi\n"
                "if dpkg --purge pkg1 >/dev/null 2>&1; then exit 14; fi\n"
                "if dpkg -L noexiste 2>/dev/null; then exit 15; fi\n"
                "dpkg --print-architecture > " + str(out) + ".arch || exit 16\n"
                "TERMUX_VERSION=0.118.0\n"
                "if ! dpkg --compare-versions \"$TERMUX_VERSION\" lt 0.119.0; then exit 17; fi\n"
                "TERMUX_VERSION=0.119.0-beta.3\n"
                "if dpkg --compare-versions \"$TERMUX_VERSION\" lt 0.119.0; then exit 18; fi\n"
                "if dpkg --compare-versions 1.0 vel 2.0 2>/dev/null; then exit 19; fi\n"
            ),
        })
        self.meta(pkg, name="pkg1", version="7.3")
        gen = self.generation_of("gen-a", [pkg])
        result = self.run_engine(gen)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out.read_text().strip(), "pkg1 7.3")
        self.assertTrue((self.base / "facade.txt.arch").read_text().strip())
        # Sin base dpkg ficticia
        self.assertFalse((self.prefix / "var/lib/dpkg").exists())
        # La facada no debe confundir manager(): sin apt-get ni dpkg real,
        # aunque exista $PREFIX/bin/dpkg (shim), el gestor es nix.
        env = {**os.environ, "PREFIX": str(self.prefix),
               "NIX_ROOT": str(self.prefix / "nix")}
        nix = ROOT / "scripts" / "termux-nix"
        st = subprocess.run(["bash", str(nix), "status"], env=env,
                            capture_output=True, text=True, check=False)
        self.assertIn("gestor:   nix", st.stdout, st.stderr)


    def test_dpkg_query_error_enmascarado_detectado(self):
        pkg = self.package("dq", {"bin/dqtool": "x"}, {
            "postinst": ("#!/bin/sh\n"
                         "dpkg-query -s noexiste >/dev/null || true\n"
                         "exit 0\n"),
        })
        self.meta(pkg, name="dq", version="1.0")
        gen = self.generation_of("gen-dq", [pkg])
        result = self.run_engine(gen, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("falló postinst", result.stderr)
        self.assertIn("error enmascarado", result.stderr)
        self.assertFalse((self.prefix / "bin/dqtool").exists())
        self.assertFalse(self.journal.exists())

    def test_rollback_restaura_shims_previos_de_mantenimiento(self):
        (self.prefix / "bin" / "py3compile").write_text("orig-py3compile\n")
        (self.prefix / "bin" / "dpkg").write_text("orig-dpkg\n")
        (self.prefix / "bin" / "update-alternatives").write_text(
            "orig-alternatives\n")
        pkg = self.package("pkg1", {"bin/tool": "x"}, {})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        self.assertIn("termux-nix maint compat shim: py3compile",
                      (self.prefix / "bin" / "py3compile").read_text())
        self.assertIn("termux-nix maint compat shim: dpkg",
                      (self.prefix / "bin" / "dpkg").read_text())
        self.run_engine(rollback=True)
        self.assertEqual((self.prefix / "bin" / "py3compile").read_text(),
                         "orig-py3compile\n")
        self.assertEqual((self.prefix / "bin" / "dpkg").read_text(),
                         "orig-dpkg\n")
        self.assertEqual(
            (self.prefix / "bin" / "update-alternatives").read_text(),
            "orig-alternatives\n")


    def test_update_alternatives_respeta_fichero_usuario_al_retirar(self):
        # PERF-002/regresión: remove_managed solo retira enlaces gestionados;
        # un fichero regular del usuario en la ruta pública prevalece.
        pkg = self.package("pkg1", {"bin/nano": "x"}, {
            "postinst": ("#!/bin/sh\n"
                          "update-alternatives --install $PREFIX/bin/editor "
                          "editor $PREFIX/bin/nano 50\n")})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        pub = self.prefix / "bin/editor"
        self.assertTrue(pub.is_symlink())
        pub.unlink()
        pub.write_text("contenido-propio-del-usuario\n")
        env = dict(self.env, PREFIX=str(self.prefix))
        r = subprocess.run(
            [str(self.prefix / "bin/update-alternatives"),
             "--remove", "editor"],
            env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(pub.read_text(), "contenido-propio-del-usuario\n")
        self.assertFalse(
            (self.prefix / "etc/alternatives/editor").is_symlink())


    def test_alternatives_registro_grande_indexado_prioridad_y_huerfanos(self):
        # PERF-002: un registro grande se parsea una vez por invocación y
        # conserva prioridades, selección manual, esclavos y limpieza de
        # huérfanos sin escaneos repetidos por cada esclavo.
        pkg = self.package("pkg1", {"bin/tool": "x"},
                            {"postinst": "#!/bin/sh\ntrue\n"})
        gen = self.generation_of("gen-a", [pkg])
        self.run_engine(gen)
        pub = self.prefix / "bin/update-alternatives"
        env = dict(self.env, PREFIX=str(self.prefix))
        state = self.prefix / "var/lib/termux-nix"
        state.mkdir(parents=True, exist_ok=True)
        etc = self.prefix / "etc/alternatives"
        etc.mkdir(parents=True, exist_ok=True)
        reg_lines = []
        masters = 120
        for i in range(masters):
            a = self.prefix / ("bin/c%03da" % i)
            b = self.prefix / ("bin/c%03db" % i)
            a.write_text("a")
            b.write_text("b")
            link = self.prefix / ("bin/m%03d" % i)
            slink = self.prefix / ("share/man/man1/m%03d.1.gz" % i)
            sa = self.prefix / ("share/man/man1/a%03d.1.gz" % i)
            sb = self.prefix / ("share/man/man1/b%03d.1.gz" % i)
            for f in (slink, sa, sb):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("man")
            reg_lines += [
                "m%03d\t%s\t%s\t10\n" % (i, link, a),
                "@slave\tm%03d\t%s\ts%03d.1.gz\t%s\t%s\n"
                % (i, a, i, slink, sa),
                "m%03d\t%s\t%s\t20\n" % (i, link, b),
                "@slave\tm%03d\t%s\ts%03d.1.gz\t%s\t%s\n"
                % (i, b, i, slink, sb),
            ]
        (state / "alternatives.tsv").write_text("".join(reg_lines))
        (state / "alternatives.current").write_text("")
        r = subprocess.run([str(pub), "--refresh-all"], env=env,
                            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for i in range(masters):
            self.assertEqual(
                os.readlink(self.prefix / ("bin/m%03d" % i)),
                str(etc / ("m%03d" % i)))
            self.assertEqual(
                os.readlink(etc / ("m%03d" % i)),
                str(self.prefix / ("bin/c%03db" % i)))
            self.assertEqual(
                os.readlink(etc / ("s%03d.1.gz" % i)),
                str(self.prefix / ("share/man/man1/b%03d.1.gz" % i)))
        # Selección manual respetada.
        r = subprocess.run(
            [str(pub), "--set", "m000",
             str(self.prefix / "bin/c000a")],
            env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            os.readlink(etc / "m000"),
            str(self.prefix / "bin/c000a"))
        self.assertEqual(
            os.readlink(etc / "s000.1.gz"),
            str(self.prefix / "share/man/man1/a000.1.gz"))
        # Retirar el candidato activo cae al otro y actualiza el esclavo.
        r = subprocess.run(
            [str(pub), "--remove", "m001", str(self.prefix / "bin/c001b")],
            env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            os.readlink(etc / "m001"),
            str(self.prefix / "bin/c001a"))
        self.assertEqual(
            os.readlink(etc / "s001.1.gz"),
            str(self.prefix / "share/man/man1/a001.1.gz"))
        # Retirar todos los candidatos limpia maestro y esclavo huérfano.
        r = subprocess.run([str(pub), "--remove", "m002"], env=env,
                            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for p in (self.prefix / "bin/m002", etc / "m002",
                  etc / "s002.1.gz"):
            self.assertFalse(p.is_symlink(), p)
        self.assertTrue((etc / "m003").is_symlink())
        reg = (state / "alternatives.tsv").read_text()
        self.assertNotIn("\tm002\t", reg)
        self.assertIn("m003\t", reg)


    def _run_bounded_maint(self, tag, body, budget=512, extra_env=None):
        base = self.base / tag
        prefix = base / "prefix"
        (prefix / "bin").mkdir(parents=True)
        store = prefix / "nix" / "store"
        store.mkdir(parents=True)
        journal = base / "activation.tsv"
        pkg = store / ("p" * 32 + "-termux-pkg1-1.0-x86_64")
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/tool").write_text("x")
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True)
        (control / "postinst").write_text(body)
        (pkg / "nix-support" / "termux-meta").write_text(
            "pkg=pkg1\nversion=1.0\narch=x86_64\n")
        gen = store / "gen-a"
        (gen / "bin").mkdir(parents=True)
        (gen / "bin/tool").symlink_to(pkg / "bin/tool")
        env = {**os.environ, "PREFIX": str(prefix),
               "TERMUX_NIX_MAINT_OUTPUT_BUDGET": str(budget)}
        env.update(extra_env or {})
        result = subprocess.run(
            ["bash", str(ENGINE), "--prefix", str(prefix),
             "--journal", str(journal), "--generation", str(gen)],
            env=env, capture_output=True, text=True, check=False, timeout=60)
        leftovers = list(base.rglob("maint-out.*")) + list(
            base.rglob("maint-status.*"))
        return result, base, prefix, leftovers

    def test_salida_mantenimiento_acotada_y_error_tardio_detectado(self):
        # PERF-004: salida enorme + error enmascarado al final. El fichero
        # temporal y el replay quedan acotados por presupuesto, se reporta el
        # truncado y el error tardío sigue marcando failed-masked.
        body = ("#!/bin/sh\n"
                "i=0\n"
                "while [ $i -lt 3000 ]; do\n"
                "  echo \"linea $i salida controlada de mantenimiento\"\n"
                "  i=$((i + 1))\n"
                "done\n"
                "echo 'dpkg: error: fallo tardío fuera de la ventana' >&2\n"
                "exit 0\n")
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                            ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            result, base, prefix, leftovers = self._run_bounded_maint(
                "acotada-" + tag, body, budget=512, extra_env=extra)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn("falló postinst", result.stderr)
            self.assertIn("error enmascarado", result.stderr)
            self.assertIn("truncada", result.stderr)
            self.assertIn("presupuesto 512 bytes", result.stderr)
            # Salida bruta >> presupuesto, pero el replay queda acotado.
            self.assertLess(len(result.stderr), 3000, result.stderr)
            log = (base / "maintenance.log.tsv").read_text()
            self.assertIn("\tfailed-masked\tpkg1\t", log)
            self.assertEqual(leftovers, [], leftovers)

    def test_salida_mantenimiento_acotada_conserva_fallo_de_script(self):
        # PERF-004: un script que sale distinto de 0 con salida enorme sigue
        # siendo failed (no masked) y nunca se convierte en éxito.
        body = ("#!/bin/sh\n"
                "i=0\n"
                "while [ $i -lt 3000 ]; do\n"
                "  echo \"linea $i salida controlada de mantenimiento\"\n"
                "  i=$((i + 1))\n"
                "done\n"
                "echo 'salida con código de error propio' >&2\n"
                "exit 7\n")
        result, base, prefix, leftovers = self._run_bounded_maint(
            "acotada-rc", body, budget=512,
            extra_env={"TERMUX_NIX_ACTIVATE_PYTHON": "1"})
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("falló postinst", result.stderr)
        self.assertIn("truncada", result.stderr)
        self.assertNotIn("error enmascarado", result.stderr)
        log = (base / "maintenance.log.tsv").read_text()
        self.assertIn("\tfailed\tpkg1\t", log)
        self.assertNotIn("failed-masked", log)
        self.assertEqual(leftovers, [], leftovers)

    def _pip_generation(self, gen_name, postinst_delete=False):
        pip_pkg = self.package("pip-pkg", {
            "lib/python3.14/site-packages/pip/__init__.py": "PIP=1\n"}, {})
        files = {"bin/tool": "tool\n"}
        scripts = {}
        if postinst_delete:
            scripts["postinst"] = (
                "#!/bin/sh\n"
                "rm -rf \"$PREFIX/lib/python3.14/site-packages/pip\"\n")
        py_pkg = self.package("py-pkg-" + gen_name, files, scripts)
        gen = self.store / gen_name
        (gen / "bin").mkdir(parents=True)
        for p in py_pkg.rglob("*"):
            if p.is_file() and "nix-support" not in p.parts:
                rel = p.relative_to(py_pkg)
                (gen / rel).parent.mkdir(parents=True, exist_ok=True)
                (gen / rel).symlink_to(p)
        sp = gen / "lib/python3.14/site-packages"
        sp.mkdir(parents=True)
        (sp / "pip").symlink_to(pip_pkg / "lib/python3.14/site-packages/pip")
        return gen, pip_pkg

    def test_postinst_que_borra_site_packages_pip_se_restaura(self):
        # El postinst real de python borra $PREFIX/lib/python3.14/site-packages/pip
        # si no detecta python-pip de APT. El perfil Nix debe conservar el enlace
        # de la generación tras el mantenimiento.
        gen, _pkg = self._pip_generation(
            "gen-pip-a", postinst_delete=True)
        self.run_engine(gen)
        pip_init = (self.prefix / "lib/python3.14/site-packages/pip"
                     / "__init__.py")
        self.assertTrue(pip_init.is_file(), "pip no restaurado tras postinst")
        self.assertEqual(pip_init.read_text(), "PIP=1\n")

    def test_materialized_ausente_en_delta_se_recrea_sin_error(self):
        gen_a, _pkg = self._pip_generation("gen-pip-b")
        self.run_engine(gen_a)
        target = self.prefix / "lib/python3.14/site-packages/pip"
        self.assertTrue(target.is_symlink())
        # Simula journal con directorio materializado cuyo contenido fue retirado
        # por un postinst (caso real: python retira pip tras py3compile).
        with self.journal.open("a", encoding="utf-8") as fh:
            fh.write(f"materialized\t{target}\t{gen_a}/lib/python3.14/site-packages/pip\t-\t-\n")
        target.unlink()
        gen_b, _pkg2 = self._pip_generation("gen-pip-c")
        r = self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(target.is_symlink() or target.is_dir())
        self.assertEqual((target / "__init__.py").read_text(), "PIP=1\n")


class FastPathTests(unittest.TestCase):
    """Equivalencia fast path (python3) vs fallback bash puro."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def setup_run(self, tag):
        root = self.base / tag
        prefix = root / "prefix"
        (prefix / "bin").mkdir(parents=True)
        store = prefix / "nix" / "store"
        store.mkdir(parents=True)
        journal = root / "activation.tsv"
        env = {**os.environ, "PREFIX": str(prefix)}
        return prefix, store, journal, env

    def generation(self, store, name, files):
        gen = store / name
        for rel, content in files.items():
            path = gen / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        return gen

    def run_engine(self, env, journal, gen=None, *args, rollback=False):
        cmd = ["bash", str(ENGINE), "--prefix", env["PREFIX"],
               "--journal", str(journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        result = subprocess.run(cmd, env=env, capture_output=True,
                                text=True, check=False)
        if result.returncode != 0:
            self.fail(f"motor falló ({result.returncode}):\n"
                      f"{result.stdout}\n{result.stderr}")
        return result

    def run_tagged(self, env, journal, gen=None, *args, tag="fast",
                   rollback=False):
        # Marca el arranque del fast path (PY_HELPER) y verifica que el test
        # de fast realmente lo usó (no fallback en silencio).
        log = self.base / f"py-{tag}.log"
        env2 = {**env, "TERMUX_NIX_ACTIVATE_PYTHON_LOG": str(log)}
        result = self.run_engine(env2, journal, gen, *args, rollback=rollback)
        if tag == "fast":
            self.assertTrue(log.exists() and log.read_text().strip(),
                            "el test fast no activó el PY_HELPER")
        return result

    def links_of(self, prefix):
        out = {}
        for root, dirs, files in os.walk(prefix):
            dirs[:] = [d for d in dirs if d not in ("nix",)]
            for name in files + dirs:
                p = Path(root) / name
                if p.is_symlink():
                    rel = str(p.relative_to(prefix))
                    out[rel] = os.readlink(p)
        return out

    def make_package(self, prefix, store, name, files, meta=None, scripts=None,
                     conffiles=()):
        pkg = store / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        support = pkg / "nix-support"
        control = support / "control"
        control.mkdir(parents=True, exist_ok=True)
        if meta:
            lines = [f"pkg={meta['pkg']}",
                     f"version={meta.get('version', '1.0')}",
                     f"arch={meta.get('arch', 'x86_64')}"]
            if meta.get("depends"):
                lines.append(f"depends={meta['depends']}")
            (support / "termux-meta").write_text("\n".join(lines) + "\n")
        for script, body in (scripts or {}).items():
            (control / script).write_text(body)
        if conffiles:
            (control / "conffiles").write_text(
                "".join(f"{prefix}/{rel}\n" for rel in conffiles))
        return pkg

    def make_generation(self, prefix, store, name, packages, conffiles=()):
        gen = store / name
        gen.mkdir(parents=True, exist_ok=True)
        for pkg in packages:
            for path in pkg.rglob("*"):
                if not path.is_file():
                    continue
                relp = path.relative_to(pkg)
                if "nix-support" in relp.parts:
                    continue
                target = gen / relp
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(path)
        if conffiles:
            control = gen / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{prefix}/{rel}\n" for rel in conffiles))
        return gen

    def normalize(self, text, tag, prefix):
        import re
        prefix = str(prefix)
        root = str(self.base / tag)
        text = text.replace(prefix, "<PREFIX>").replace(root, "<RUN>")
        text = re.sub(r"\.delta-\d+-\d+\.backup",
                      ".delta.<X>.backup", text)
        text = re.sub(r"maint-(delta-post|delta|fresh-post|fresh)\.\d+",
                      r"maint-\1.<PID>", text)
        return text

    def snapshot(self, prefix, tag):
        root = str(self.base / tag)
        out = {}
        for dirpath, dirnames, filenames in os.walk(prefix):
            relp = Path(dirpath).relative_to(prefix)
            if relp.parts and relp.parts[0] == "nix":
                dirnames[:] = []
                continue
            keep = []
            for d in sorted(dirnames):
                p = Path(dirpath) / d
                rel = str(p.relative_to(prefix))
                if p.is_symlink():
                    out[rel] = ("L", os.readlink(p).replace(root, "<RUN>"))
                else:
                    keep.append(d)
                    out[rel] = ("D",)
            dirnames[:] = keep
            for f in sorted(filenames):
                p = Path(dirpath) / f
                rel = str(p.relative_to(prefix))
                if p.is_symlink():
                    out[rel] = ("L", os.readlink(p).replace(root, "<RUN>"))
                elif p.is_file():
                    out[rel] = ("F", p.read_bytes())
                else:
                    out[rel] = ("O",)
        return out

    def test_delta_plan_unlink_fast_equals_fallback(self):
        self.maxDiff = None
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            maint_log = self.base / f"maint-plan-{tag}.log"

            def script(kind, name):
                return (f'#!/bin/sh\necho "{kind} {name} $1 $2" '
                        f'>> {maint_log}\n')

            p1_old = self.make_package(
                prefix, store, "p1-v1",
                {"bin/p1": "p1-old\n", "bin/con espacio": "espacio\n",
                 "bin/back\\slash": "slash\n", "bin/user-changed": "old-user\n",
                 "etc/old.conf": "old\n"},
                meta={"pkg": "p1", "version": "1.0",
                      "depends": "libfoo, libbar"},
                scripts={"prerm": script("prerm", "p1-old"),
                         "postrm": script("postrm", "p1-old")},
                conffiles=["etc/old.conf"])
            p2_old = self.make_package(
                prefix, store, "p2-v1",
                {"bin/p2": "p2\n", "etc/old-mod.conf": "oldmod\n"},
                meta={"pkg": "p2", "version": "1.0"},
                scripts={"prerm": script("prerm", "p2-old"),
                         "postrm": script("postrm", "p2-old")},
                conffiles=["etc/old-mod.conf"])
            p3_old = self.make_package(
                prefix, store, "p3-only",
                {"bin/p3": "p3\n", "bin/protected": "prot\n"},
                meta={"pkg": "p3", "version": "1.0", "depends": "p1"},
                scripts={"prerm": script("prerm", "p3-old"),
                         "postrm": script("postrm", "p3-old")})
            p1_new = self.make_package(
                prefix, store, "p1-v2",
                {"bin/p1": "p1-new\n", "bin/con espacio": "espacio2\n",
                 "bin/back\\slash": "slash2\n"},
                meta={"pkg": "p1", "version": "2.0"},
                scripts={"postinst": script("postinst", "p1-new"),
                         "postrm": script("postrm", "p1-new")})
            p4_new = self.make_package(
                prefix, store, "p4-new",
                {"bin/new": "new\n", "bin/keepcol": "nix-keep\n"},
                meta={"pkg": "p4", "version": "1.0", "depends": "p1"},
                scripts={"preinst": script("preinst", "p4-new"),
                         "postinst": script("postinst", "p4-new")})
            gen_b = self.make_generation(
                prefix, store, "bbb-gen", [p1_new, p4_new])

            # Colisiones de A (replace con backups archivo/dir/symlink) y
            # colisión keep de B.
            (prefix / "bin/filecol").write_text("APT-FILE\n")
            (prefix / "etc/dircol/sub").mkdir(parents=True)
            (prefix / "etc/dircol/sub/keep").write_text("keep\n")
            (prefix / "real-dir").mkdir()
            (prefix / "real-dir/dest").write_text("dest\n")
            (prefix / "etc/linkcol").symlink_to(prefix / "real-dir")
            (prefix / "bin/keepcol").write_text("APT-KEEP\n")
            # A incluye los tres paths de colisión.
            extra_conf = self.make_package(
                prefix, store, "p5-coll",
                {"bin/filecol": "nix-file\n",
                 "etc/dircol": "nix-dir\n",
                 "etc/linkcol": "nix-link\n"},
                meta={"pkg": "p5", "version": "1.0"})
            gen_a = self.make_generation(
                prefix, store, "aaa-gen",
                [p1_old, p2_old, p3_old, extra_conf],
                conffiles=["etc/old.conf", "etc/old-mod.conf"])
            self.run_tagged(env, journal, gen_a, "--on-collision", "replace",
                            tag=tag)
            # Cambios del usuario tras A.
            target = prefix / "bin/user-changed"
            target.unlink()
            target.write_text("USER\n")
            (prefix / "etc/old-mod.conf").write_text("usuario\n")
            dry_before_snap = self.snapshot(prefix, tag)
            dry_before_journal = journal.read_text()
            dry_before_log = (maint_log.read_text() if maint_log.exists()
                              else "")
            dry = self.run_tagged(
                env, journal, gen_b, "--upgrade-from", str(gen_a),
                "--on-collision", "keep",
                "--protect", str(prefix / "bin/protected"),
                "--dry-run", tag=tag)
            self.assertEqual(journal.read_text(), dry_before_journal)
            self.assertEqual(self.snapshot(prefix, tag), dry_before_snap)
            self.assertEqual(
                maint_log.read_text() if maint_log.exists() else "",
                dry_before_log)

            res_b = self.run_tagged(
                env, journal, gen_b, "--upgrade-from", str(gen_a),
                "--on-collision", "keep",
                "--protect", str(prefix / "bin/protected"), tag=tag)
            # Efectos esperados de unlink/1b/replace/keep.
            self.assertEqual((prefix / "bin/filecol").read_text(),
                             "APT-FILE\n")
            self.assertFalse((prefix / "bin/filecol").is_symlink())
            self.assertEqual((prefix / "etc/dircol/sub/keep").read_text(),
                             "keep\n")
            self.assertEqual(
                os.readlink(prefix / "etc/linkcol"), str(prefix / "real-dir"))
            self.assertTrue((prefix / "bin/protected").is_symlink())
            self.assertEqual((prefix / "bin/user-changed").read_text(),
                             "USER\n")
            self.assertFalse((prefix / "etc/old.conf").exists())
            self.assertEqual((prefix / "etc/old-mod.conf").read_text(),
                             "usuario\n")
            self.assertEqual((prefix / "bin/keepcol").read_text(),
                             "APT-KEEP\n")
            self.assertTrue((prefix / "bin/new").is_symlink())
            self.assertIn("protegido, no se retira",
                          self.normalize(res_b.stderr, tag, prefix))
            self.assertIn("se conserva (cambi", res_b.stderr)
            self.assertIn("conffile obsoleto modificado, se conserva",
                          res_b.stderr)
            journal_b = self.normalize(journal.read_text(), tag, prefix)
            snap_b = self.snapshot(prefix, tag)
            log_b = maint_log.read_text() if maint_log.exists() else ""
            stderr_b = self.normalize(res_b.stderr, tag, prefix)
            dry_out = self.normalize(dry.stdout, tag, prefix)
            dry_err = self.normalize(dry.stderr, tag, prefix)
            self.run_tagged(env, journal, rollback=True, tag=tag)
            snap_rollback = self.snapshot(prefix, tag)
            self.assertFalse(journal.exists())
            results[tag] = (dry_out, dry_err, stderr_b, journal_b, snap_b,
                            log_b, snap_rollback)
        self.assertEqual(results["fast"], results["slow"])
        log = results["fast"][5]
        self.assertIn("prerm p1-old upgrade", log)
        self.assertIn("prerm p2-old remove", log)
        self.assertIn("postrm p1-old upgrade", log)
        self.assertIn("postrm p2-old remove", log)
        self.assertIn("postinst p1-new configure 2.0", log)
        self.assertIn("preinst p4-new upgrade", log)

    def test_delta_materialized_diverted_fast_equals_fallback(self):
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            payload = store / "payload-mat"
            mirrors = payload / "etc/termux/mirrors/asia"
            mirrors.mkdir(parents=True)
            (mirrors / "keep").write_text("keep\n")
            control = payload / "nix-support/control"
            control.mkdir(parents=True)
            (control / "conffiles").write_text(
                f"{prefix}/etc/termux/mirrors/asia/keep\n")
            gen_a = store / "aaa-mat"
            (gen_a / "etc/termux").mkdir(parents=True)
            (gen_a / "etc/termux/mirrors").symlink_to(
                payload / "etc/termux/mirrors")
            payload2 = store / "payload-mat2"
            (payload2 / "etc/termux/mirrors/asia").mkdir(parents=True)
            (payload2 / "etc/termux/mirrors/asia/other").write_text("o\n")
            gen_b = self.generation(store, "bbb-mat", {"bin/b": "b"})
            (gen_b / "etc/termux").mkdir(parents=True)
            (gen_b / "etc/termux/mirrors").symlink_to(
                payload2 / "etc/termux/mirrors")
            gen_c = self.generation(store, "ccc-mat", {"bin/c": "c"})
            gen_d = self.generation(store, "ddd-mat", {"bin/d": "d"})
            gen_e = self.generation(store, "eee-mat", {"bin/e": "e"})
            self.run_tagged(env, journal, gen_a, tag=tag)
            # Delta que materializa el dir symlink via conffile obsoleto.
            self.run_tagged(env, journal, gen_b, "--upgrade-from", str(gen_a),
                            tag=tag)
            mirrors_path = prefix / "etc/termux/mirrors"
            self.assertTrue(mirrors_path.is_dir()
                            and not mirrors_path.is_symlink())
            user_file = mirrors_path / "user.txt"
            user_file.write_text("usuario\n")
            # C: materialized protegido no se retira ni se rm -rf.
            res_c = self.run_tagged(
                env, journal, gen_c, "--upgrade-from", str(gen_b),
                "--protect", str(mirrors_path), tag=tag)
            self.assertTrue(mirrors_path.is_dir())
            self.assertEqual((mirrors_path / "user.txt").read_text(),
                             "usuario\n")
            self.assertIn("protegido, no se retira", res_c.stderr)
            # D: materialized se desvia (sin rm -rf) y conserva al usuario.
            res_d = self.run_tagged(
                env, journal, gen_d, "--upgrade-from", str(gen_c), tag=tag)
            self.assertFalse(mirrors_path.exists()
                             or mirrors_path.is_symlink())
            jd = journal.read_text()
            diverted = [line.split("\t")[4] for line in jd.splitlines()
                        if line.startswith("materialized-diverted")]
            self.assertTrue(diverted)
            self.assertTrue(
                any((Path(b) / "user.txt").read_text() == "usuario\n"
                    for b in diverted if (Path(b) / "user.txt").exists()))
            # E: estado diverted en unlink se omite (sin nuevos efectos).
            before_e = journal.read_text()
            res_e = self.run_tagged(
                env, journal, gen_e, "--upgrade-from", str(gen_d), tag=tag)
            after_e = journal.read_text()
            self.assertEqual(
                sum(1 for l in after_e.splitlines()
                    if l.startswith("materialized-diverted")),
                sum(1 for l in before_e.splitlines()
                    if l.startswith("materialized-diverted")))
            self.assertNotIn("se conserva", res_e.stderr)
            self.run_tagged(env, journal, rollback=True, tag=tag)
            self.assertFalse(journal.exists())
            # El contenido del usuario no se pile en ningun momento.
            users = [p for p in self.base.joinpath(tag).rglob("user.txt")]
            self.assertTrue(any(p.read_text() == "usuario\n" for p in users),
                            f"user.txt perdido: {users}")
            snap = self.snapshot(prefix, tag)
            stdout = self.normalize(res_c.stdout + res_d.stdout + res_e.stdout,
                                    tag, prefix)
            stderr = self.normalize(res_c.stderr + res_d.stderr + res_e.stderr,
                                    tag, prefix)
            results[tag] = (stdout, stderr,
                            self.normalize(journal.read_text()
                                           if journal.exists() else "",
                                           tag, prefix),
                            snap)
        self.assertEqual(results["fast"], results["slow"])

    def test_delta_unlink_io_failure_rolls_back_fast_equals_fallback(self):
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            if os.geteuid() == 0:
                self.skipTest("root ignora permisos de directorio")
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            gen_a = self.generation(store, "aaa-ro",
                                    {"bin/ro/tool": "x", "bin/other": "o"})
            gen_b = self.generation(store, "bbb-ro", {"bin/keep": "k"})
            self.run_tagged(env, journal, gen_a, tag=tag)
            ro_dir = prefix / "bin/ro"
            ro_dir.chmod(0o555)
            try:
                before_journal = journal.read_text()
                before_snap = self.snapshot(prefix, tag)
                log = self.base / f"py-{tag}-io.log"
                env2 = {**env, "TERMUX_NIX_ACTIVATE_PYTHON_LOG": str(log)}
                cmd = ["bash", str(ENGINE), "--prefix", str(prefix),
                       "--journal", str(journal), "--generation", str(gen_b),
                       "--upgrade-from", str(gen_a)]
                proc = subprocess.run(cmd, env=env2, capture_output=True,
                                      text=True, check=False)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("se revierte", proc.stderr)
                if tag == "fast":
                    self.assertTrue(log.exists() and log.read_text().strip())
                self.assertEqual(journal.read_text(), before_journal)
                self.assertEqual(self.snapshot(prefix, tag), before_snap)
                results[tag] = self.snapshot(prefix, tag)
            finally:
                ro_dir.chmod(0o755)
        self.assertEqual(results["fast"], results["slow"])

    def test_package_conffiles_without_generation_nix_support(self):
        """Generación real buildEnv: sin nix-support/ en la raíz; los
        conffiles salen de los paquetes del store."""
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            outside = self.base / f"fuera-{tag}.conf"
            outside.write_text("ajeno\n")
            pkg1 = self.make_package(
                prefix, store, "conf-pkg1-v1",
                {"bin/tool": "tool1\n", "etc/foo.conf": "v1\n"},
                meta={"pkg": "conf1", "version": "1.0"},
                conffiles=["etc/foo.conf"])
            # En un store Nix real los ficheros son 0444: el conffile
            # instalado debe quedar escribible para el usuario.
            os.chmod(pkg1 / "etc/foo.conf", 0o444)
            pkg2 = self.make_package(
                prefix, store, "conf-pkg2",
                {"bin/old-tool": "old\n", "etc/obsolete.conf": "obs\n"},
                meta={"pkg": "conf2", "version": "1.0"},
                conffiles=["etc/obsolete.conf"])
            # Fichero conffiles con una ruta fuera del prefijo: se ignora.
            with (pkg2 / "nix-support/control/conffiles").open("a") as f:
                f.write(f"{outside}\n")
            gen_a = self.make_generation(
                prefix, store, "aaa-conf", [pkg1, pkg2])
            self.assertFalse((gen_a / "nix-support").exists())
            self.run_tagged(env, journal, gen_a, tag=tag)
            foo = prefix / "etc/foo.conf"
            self.assertTrue(foo.is_file() and not foo.is_symlink())
            self.assertEqual(foo.read_text(), "v1\n")
            self.assertEqual((prefix / "etc/obsolete.conf").read_text(),
                             "obs\n")
            (prefix / "etc/ajeno-usuario.conf").write_text("mio\n")
            foo.write_text("usuario\n")

            pkg1b = self.make_package(
                prefix, store, "conf-pkg1-v2",
                {"bin/tool": "tool2\n", "etc/foo.conf": "v2\n"},
                meta={"pkg": "conf1", "version": "2.0"},
                conffiles=["etc/foo.conf"])
            os.chmod(pkg1b / "etc/foo.conf", 0o444)
            gen_b = self.make_generation(
                prefix, store, "bbb-conf", [pkg1b])
            res_b = self.run_tagged(
                env, journal, gen_b, "--upgrade-from", str(gen_a), tag=tag)
            self.assertTrue(foo.is_file() and not foo.is_symlink())
            self.assertEqual(foo.read_text(), "usuario\n")
            self.assertEqual((prefix / "etc/foo.conf.dpkg-new").read_text(),
                             "v2\n")
            self.assertFalse((prefix / "etc/obsolete.conf").exists())
            self.assertIn("conffile-removed", journal.read_text())
            self.assertEqual((prefix / "etc/ajeno-usuario.conf").read_text(),
                             "mio\n")
            self.assertEqual(outside.read_text(), "ajeno\n")
            journal_b = self.normalize(journal.read_text(), tag, prefix)
            snap_b = self.snapshot(prefix, tag)
            stderr_b = self.normalize(res_b.stderr, tag, prefix)
            self.run_tagged(env, journal, rollback=True, tag=tag)
            self.assertFalse(journal.exists())
            self.assertEqual(foo.read_text(), "usuario\n")
            self.assertFalse((prefix / "etc/foo.conf.dpkg-new").exists())
            # Rollback completo hasta antes de A: el conffile obsoleto
            # restaurado por la capa B lo retira luego el conffile-new de A.
            self.assertFalse((prefix / "etc/obsolete.conf").exists())
            self.assertEqual((prefix / "etc/ajeno-usuario.conf").read_text(),
                             "mio\n")
            self.assertEqual(outside.read_text(), "ajeno\n")
            snap_rollback = self.snapshot(prefix, tag)
            # Fresco con --upgrade-from (sin journal): 3-way como dpkg sobre
            # fichero de APT sin modificar -> reemplaza y rollback restaura.
            foo.write_text("v1\n")
            res_fresh = self.run_tagged(
                env, journal, gen_b, "--upgrade-from", str(gen_a), tag=tag)
            self.assertTrue(foo.is_file() and not foo.is_symlink())
            self.assertEqual(foo.read_text(), "v2\n")
            journal_fresh = self.normalize(journal.read_text(), tag, prefix)
            snap_fresh = self.snapshot(prefix, tag)
            stderr_fresh = self.normalize(res_fresh.stderr, tag, prefix)
            self.run_tagged(env, journal, rollback=True, tag=tag)
            self.assertFalse(journal.exists())
            self.assertEqual(foo.read_text(), "v1\n")
            snap_fresh_rollback = self.snapshot(prefix, tag)
            self.assertEqual(outside.read_text(), "ajeno\n")
            results[tag] = (journal_b, snap_b, stderr_b, snap_rollback,
                            journal_fresh, snap_fresh, stderr_fresh,
                            snap_fresh_rollback)
        self.assertEqual(results["fast"], results["slow"])

    def test_delta_sigkill_during_postinst_manual_rollback(self):
        import signal as signal_mod
        import time
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            gen_a = self.generation(store, "aaa-kill", {"bin/old": "o"})
            pkg = store / "pkg-loop"
            (pkg / "bin").mkdir(parents=True)
            (pkg / "bin/new").write_text("n")
            ctl = pkg / "nix-support/control"
            ctl.mkdir(parents=True)
            (ctl / "postinst").write_text(
                "#!/bin/sh\n"
                f": > {prefix}/.delta-started\n"
                f"while [ ! -e {prefix}/.delta-stop ]; do :; done\n")
            gen_b = store / "bbb-kill"
            (gen_b / "bin").mkdir(parents=True)
            (gen_b / "bin/new").symlink_to(pkg / "bin/new")
            self.run_tagged(env, journal, gen_a, tag=tag)
            proc = subprocess.Popen(
                ["bash", str(ENGINE), "--prefix", str(prefix),
                 "--journal", str(journal), "--generation", str(gen_b),
                 "--upgrade-from", str(gen_a)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, start_new_session=True)
            marker = prefix / ".delta-started"
            deadline = time.time() + 60
            while not marker.exists():
                if proc.poll() is not None:
                    self.fail(f"motor murió antes del marker: {proc.stderr.read()}")
                if time.time() > deadline:
                    os.killpg(proc.pid, signal_mod.SIGKILL)
                    self.fail("postinst no llegó al bucle")
                time.sleep(0.05)

            def descendants(pid):
                out = subprocess.run(["pgrep", "-P", str(pid)],
                                     capture_output=True, text=True).stdout
                kids = []
                for tok in out.split():
                    kids.append(int(tok))
                    kids.extend(descendants(int(tok)))
                return kids

            tree = descendants(proc.pid)
            for pid in reversed(tree):
                try:
                    os.kill(pid, signal_mod.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                os.kill(proc.pid, signal_mod.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=60)
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    pipe.close()
            # El journal quedó con la capa B aplicada hasta el postinst; el
            # rollback manual debe ser coherente y deshacer también A.
            self.assertTrue(journal.exists())
            self.run_tagged(env, journal, rollback=True, tag=tag)
            self.assertFalse(journal.exists())
            self.assertFalse((prefix / "bin/old").exists()
                             or (prefix / "bin/old").is_symlink())
            self.assertFalse((prefix / "bin/new").exists()
                             or (prefix / "bin/new").is_symlink())
            self.assertFalse((prefix / ".delta-started").exists())
            results[tag] = self.snapshot(prefix, tag)
        self.assertEqual(results["fast"], results["slow"])

    def test_fresh_delta_remove_rollback_fast_equals_fallback(self):
        a_files = {
            "bin/a": "a",
            "bin/b": "b1",
            "share/doc/c": "c",
            "lib/deep/d": "d1",
            "etc/only-a": "oa",
        }
        b_files = {
            "bin/a": "a",
            "bin/b": "b2",
            "bin/new": "n",
            "lib/deep/d": "d1",
        }
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            ga = self.generation(store, "aaa-old", a_files)
            gb = self.generation(store, "bbb-new", b_files)
            self.run_tagged(env, journal, ga, tag=tag)
            self.run_tagged(env, journal, gb, "--upgrade-from", str(ga),
                            tag=tag)
            journal_text = journal.read_text().replace(str(prefix), "<PREFIX>")
            links = self.links_of(prefix)
            self.assertTrue((prefix / "bin/new").is_symlink())
            self.assertFalse((prefix / "etc/only-a").exists()
                             or (prefix / "etc/only-a").is_symlink())
            self.assertEqual(links.get("bin/b"), str(gb / "bin/b"))
            self.run_tagged(env, journal, rollback=True, tag=tag)
            after_rollback = self.links_of(prefix)
            self.assertFalse(journal.exists())
            links = {k: v.replace(str(prefix), "<PREFIX>")
                     for k, v in links.items()}
            results[tag] = (journal_text, links, after_rollback)
        self.assertEqual(results["fast"][0], results["slow"][0])
        self.assertEqual(results["fast"][1], results["slow"][1])
        self.assertEqual(results["fast"][2], results["slow"][2])
        self.assertFalse(results["fast"][2])

    def test_paths_with_spaces_backslash_and_tab(self):
        files = {
            "bin/con espacio": "x",
            "bin/back\\slash": "x",
            "bin/tab\tname": "x",
            "dir con espacio/sub/tool": "x",
        }
        seen = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            gen = self.generation(store, "abc-pkg", files)
            self.run_tagged(env, journal, gen, tag=tag)
            links = self.links_of(prefix)
            for rel in files:
                self.assertEqual(links.get(rel), str(gen / rel))
            seen[tag] = sorted((k, v.replace(str(prefix), "<PREFIX>"))
                               for k, v in links.items())
        self.assertEqual(seen["fast"], seen["slow"])

    def test_symlink_colgante_no_duplica_mantenimiento(self):
        # Un symlink colgante a un directorio inexistente: readlink -f falla y
        # generation_targets debe omitirlo (no atribuir la generación como
        # paquete ni ejecutar dos veces un postinst).
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            maint_log = self.base / f"maint-{tag}.log"
            env["MAINT_LOG"] = str(maint_log)
            gen = store / f"ddd-{tag}"
            pkg = store / f"ppp-{tag}"
            (pkg / "bin").mkdir(parents=True)
            (pkg / "bin/ok").write_text("x")
            (pkg / "nix-support" / "control").mkdir(parents=True)
            (pkg / "nix-support/termux-meta").write_text(f"pkg=foo-{tag}\n")
            post = pkg / "nix-support/control/postinst"
            post.write_text("#!/bin/sh\necho ran >> \"$MAINT_LOG\"\n")
            post.chmod(0o755)
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/ok").symlink_to(pkg / "bin/ok")
            (gen / "bin/dang").symlink_to("/no/such/dir/file")
            (gen / "bin/dang2").symlink_to("../missing/file")
            (gen / "nix-support/control").mkdir(parents=True)
            (gen / "nix-support/control/postinst").symlink_to(post)
            self.run_tagged(env, journal, gen, tag=tag)
            import re
            raw = journal.read_text().replace(str(gen), "<GEN>")
            raw = raw.replace(str(pkg), "<PKG>")
            raw = raw.replace(str(prefix), "<PREFIX>")
            raw = raw.replace(str(self.base / tag), "<RUN>")
            raw = re.sub(r"maint-(fresh|delta|fresh-post|delta-post)\.\d+",
                         r"maint-\1.<PID>", raw)
            ran = maint_log.read_text() if maint_log.exists() else ""
            results[tag] = (raw, ran)
            self.assertIn("bin/ok", raw)
        self.assertEqual(results["fast"], results["slow"])
        # El postinst real (del paquete ppp) corre exactamente una vez.
        self.assertEqual(results["fast"][1].count("ran"), 1)

    def test_snapshot_post_reutiliza_copias_y_no_forquea_por_fichero(self):
        import shutil
        if not shutil.which("python3"):
            self.skipTest("sin python3")
        real_cp = shutil.which("cp")
        wrap = self.base / "wrap-cp"
        wrap.mkdir()
        script = wrap / "cp"
        script.write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$0\" >> \"$COUNT_LOG\"\n"
            f"exec '{real_cp}' \"$@\"\n")
        script.chmod(0o755)
        counts = {}
        linked = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            log = self.base / f"cp-{tag}.count"
            log.write_text("")
            env = {**env, **extra, "COUNT_LOG": str(log),
                   "PATH": f"{wrap}:{os.environ['PATH']}"}
            for i in range(40):
                d = prefix / "data"
                d.mkdir(parents=True, exist_ok=True)
                (d / f"f{i:02d}").write_text(f"contenido {i}\n")
            pkg = self.make_package(
                prefix, store, "pkg-maint",
                {"bin/tool": "x"}, meta={"pkg": "pkg1", "version": "1.0"},
                scripts={"postinst": "#!/bin/sh\nexit 0\n"})
            gen = self.make_generation(prefix, store, "gen-m", [pkg])
            self.run_tagged(env, journal, gen, tag=tag)
            counts[tag] = len(log.read_text().splitlines())
            post = list((self.base / tag).glob(
                "activation.backup/maint-fresh-post.*/pre/data/f00"))
            linked[tag] = bool(post) and post[0].is_symlink()
            self.assertTrue(post)
        self.assertLess(counts["fast"], counts["slow"])
        self.assertLess(counts["fast"], 60)
        self.assertTrue(linked["fast"], "el snapshot post debe reutilizar copias")
        self.assertFalse(linked["slow"])

    def test_fast_path_avoids_per_file_tool_forks(self):
        import shutil
        if not shutil.which("python3"):
            self.skipTest("sin python3")
        real_ln = shutil.which("ln")
        real_readlink = shutil.which("readlink")
        wrap = self.base / "wrap"
        wrap.mkdir()
        for name, real in (("ln", real_ln), ("readlink", real_readlink)):
            script = wrap / name
            script.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$0\" >> \"$COUNT_LOG\"\n"
                f"exec '{real}' \"$@\"\n")
            script.chmod(0o755)
        count = 300
        files = {f"bin/f{i:03d}": "x" for i in range(count)}
        counts = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            log = self.base / f"{tag}.count"
            log.write_text("")
            env = {**env, **extra, "COUNT_LOG": str(log),
                   "PATH": f"{wrap}:{os.environ['PATH']}"}
            gen = self.generation(store, "abc-many", files)
            self.run_tagged(env, journal, gen, tag=tag)
            counts[tag] = len(log.read_text().splitlines())
        self.assertLess(counts["fast"], 20)
        self.assertGreaterEqual(counts["slow"], count)

    def test_compact_journal_python_y_fallback_equivalen(self):
        # El fast path Python de compact_journal debe dejar exactamente el
        # mismo journal que el fallback bash (última operación por path).
        header = "kind\tpath\tsource\tsha256\tbackup"
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            gen_a = self.generation(store, "aaa-a", {"bin/tool": "a"})
            self.run_engine(env, journal, gen_a)
            lines = []
            for _ in range(3000):
                lines.append(header)
                lines.append(
                    f"present\t{prefix}/bin/tool\t{gen_a}/bin/tool\t-\t-")
            with journal.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            gen_b = self.generation(store, "bbb-b", {"bin/tool": "b"})
            self.run_engine(env, journal, gen_b,
                            "--upgrade-from", str(gen_a))
            raw = journal.read_text(encoding="utf-8")
            self.assertTrue(raw.startswith(header + "\n"))
            self.assertLess(len(raw.splitlines()), 50)
            results[tag] = raw.replace(str(prefix), "<PREFIX>").replace(
                str(self.base / tag), "<RUN>")
        self.assertEqual(results["fast"], results["slow"])

    def test_delta_legacy_equivalente_canonico_y_externo_paridad(self):
        # Delta con enlace legacy equivalente (se salta FS+journal), enlace
        # externo modificado (se conserva) y entrada nueva (destino canónico).
        # Python y fallback bash deben producir el mismo prefijo y journal.
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra}
            p1 = store / "p1"
            p2 = store / "p2"
            for p in (p1, p2):
                (p / "bin").mkdir(parents=True)
            (p1 / "bin/tool").write_text("tool")
            (p1 / "bin/ext").write_text("old")
            (p2 / "bin/new").write_text("new")
            (p2 / "bin/other").write_text("ext")
            ga = store / "aaa-gen"
            gb = store / "bbb-gen"
            for gen in (ga, gb):
                (gen / "bin").mkdir(parents=True)
                (gen / "bin/tool").symlink_to(p1 / "bin/tool")
                (gen / "bin/ext").symlink_to(p1 / "bin/ext")
            (gb / "bin/new").symlink_to(p2 / "bin/new")
            tool = prefix / "bin/tool"
            tool.symlink_to(ga / "bin/tool")
            ext = prefix / "bin/ext"
            ext.symlink_to(p2 / "bin/other")
            journal.write_text(
                "kind\tpath\tsource\tsha256\tbackup\n"
                f"present\t{tool}\t{ga / 'bin/tool'}\t-\t-\n"
                f"present\t{ext}\t{ga / 'bin/ext'}\t-\t-\n")
            self.run_tagged(env, journal, gb, "--upgrade-from", str(ga),
                            tag=tag)
            raw = journal.read_text()
            self.assertEqual(os.readlink(tool), str(ga / "bin/tool"))
            self.assertEqual(os.readlink(ext), str(p2 / "bin/other"))
            self.assertEqual(os.readlink(prefix / "bin/new"),
                             str(p2 / "bin/new"))
            # Solo la cabecera del delta y el record del fichero nuevo.
            self.assertEqual(raw.count("\n"), 5)
            results[tag] = raw.replace(str(prefix), "<PREFIX>").replace(
                str(store), "<STORE>").replace(
                str(self.base / tag), "<RUN>")
        self.assertEqual(results["fast"], results["slow"])

    def test_noop_legacy_equivalente_paridad(self):
        # Misma generación con journal/enlace legacy: el fast path early_noop
        # acepta la equivalencia por fichero real y el fallback completo
        # tampoco escribe registros ni re-enlaza.
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            prefix, store, journal, env = self.setup_run(tag)
            env = {**env, **extra, "TERMUX_NIX_TIMING": "1"}
            pkg = store / "pkg"
            (pkg / "bin").mkdir(parents=True)
            (pkg / "bin/tool").write_text("x")
            gen = store / "aaa-gen"
            (gen / "bin").mkdir(parents=True)
            (gen / "bin/tool").symlink_to(pkg / "bin/tool")
            tool = prefix / "bin/tool"
            tool.symlink_to(gen / "bin/tool")
            journal.write_text(
                "kind\tpath\tsource\tsha256\tbackup\n"
                f"present\t{tool}\t{gen / 'bin/tool'}\t-\t-\n")
            # Journal legado ya migrado: el no-op puede usar el fast path sin
            # saltarse la migración M21 (cubierta aparte).
            (journal.parent / "maintenance.migrated").write_text("")
            before = journal.read_text()
            r = self.run_engine(
                env, journal, gen, "--upgrade-from", str(gen))
            self.assertEqual(journal.read_text(), before)
            self.assertEqual(os.readlink(tool), str(gen / "bin/tool"))
            if tag == "fast":
                self.assertIn("timing: noop_check", r.stderr)
            else:
                self.assertNotIn("timing: noop_check", r.stderr)
            results[tag] = journal.read_text().replace(
                str(prefix), "<PREFIX>").replace(str(store), "<STORE>")
        self.assertEqual(results["fast"], results["slow"])


class FaultInjectionTests(unittest.TestCase):
    """Inyección determinista de fallos TERMUX_NIX_FAULT_AT (M20 §6).

    Cada escenario mata el motor con SIGKILL en un punto concreto (Python y
    fallback Bash) y verifica que el journal/estado deja una recuperación
    coherente (rollback o reapertura del upgrade) y que una operación
    posterior sigue funcionando.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def setup_run(self, tag, backend):
        root = self.base / tag
        prefix = root / "prefix"
        (prefix / "bin").mkdir(parents=True)
        store = prefix / "nix" / "store"
        store.mkdir(parents=True)
        journal = root / "activation.tsv"
        env = {
            **os.environ,
            "PREFIX": str(prefix),
            "TERMUX_NIX_ACTIVATE_PYTHON": "1" if backend == "python" else "0",
            # Se define en ambos backends para detectar un fallback silencioso
            # a Python cuando se fuerza el fallback Bash.
            "TERMUX_NIX_ACTIVATE_PYTHON_LOG": str(root / "python.log"),
        }
        return {"root": root, "prefix": prefix, "store": store,
                "journal": journal, "env": env, "backend": backend}

    def run_engine(self, run, gen=None, *args, rollback=False, fault=None,
                   expect_kill=False, check=True):
        env = dict(run["env"])
        env.pop("TERMUX_NIX_FAULT_AT", None)
        if fault:
            env["TERMUX_NIX_FAULT_AT"] = fault
        cmd = ["bash", str(ENGINE), "--prefix", str(run["prefix"]),
               "--journal", str(run["journal"])]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True,
                                timeout=120, check=False)
        if expect_kill:
            self.assertEqual(
                result.returncode, -9,
                f"se esperaba SIGKILL en {fault!r} ({run['backend']}), "
                f"rc={result.returncode}\n{result.stderr}")
        elif check and result.returncode != 0:
            self.fail(
                f"motor falló ({result.returncode}) {run['backend']}:\n"
                f"{result.stdout}\n{result.stderr}")
        log = Path(env["TERMUX_NIX_ACTIVATE_PYTHON_LOG"])
        if run["backend"] == "python":
            self.assertTrue(
                log.exists() and log.read_text().strip(),
                f"backend Python no se activó:\n{result.stderr}")
        else:
            self.assertFalse(
                log.exists(),
                f"backend Bash cayó silenciosamente a Python:\n{result.stderr}")
        return result

    def assert_journal_ok(self, path):
        self.assertTrue(path.is_file(), f"journal ausente: {path}")
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 1)
        self.assertEqual(lines[0], "kind\tpath\tsource\tsha256\tbackup")
        for n, line in enumerate(lines, 1):
            self.assertEqual(
                len(line.split("\t")), 5,
                f"journal mal formado en línea {n}: {line!r}")
        return lines

    def generation(self, run, name, files, conffiles=()):
        gen = run["store"] / name
        for rel, content in files.items():
            path = gen / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if conffiles:
            control = gen / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{run['prefix']}/{rel}\n" for rel in conffiles))
        return gen

    def package(self, run, name, files, scripts=None):
        pkg = run["store"] / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True, exist_ok=True)
        for script, body in (scripts or {}).items():
            (control / script).write_text(body)
        return pkg

    def generation_of(self, run, name, packages):
        gen = run["store"] / name
        for pkg in packages:
            for path in pkg.rglob("*"):
                if not path.is_file() or "nix-support" in path.parts:
                    continue
                target = gen / path.relative_to(pkg)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(path)
        return gen

    def seed_alternatives(self, run):
        prefix = run["prefix"]
        state = prefix / "var/lib/termux-nix"
        state.mkdir(parents=True, exist_ok=True)
        (state / "alternatives.tsv").write_text(
            f"tool\t{prefix}/bin/tool\t{prefix}/bin/nano\t10\n")
        (prefix / "etc/alternatives").mkdir(parents=True, exist_ok=True)
        (prefix / "etc/alternatives/tool").symlink_to(prefix / "bin/nano")
        tool = prefix / "bin/tool"
        if tool.exists() or tool.is_symlink():
            tool.unlink()
        tool.symlink_to(prefix / "etc/alternatives/tool")

    # --- journal / activación de generación (fresh) ---
    def test_fresh_fault_journal_and_link_phase(self):
        for backend in ("python", "bash"):
            for point in ("after-journal-init", "before-link", "after-link"):
                with self.subTest(backend=backend, point=point):
                    tag = f"fresh-{point}-{backend}"
                    run = self.setup_run(tag, backend)
                    prefix = run["prefix"]
                    gen = self.generation(run, "aaa-fresh", {
                        "bin/tool": "#!/bin/sh\necho tool\n",
                        "share/doc/tool.txt": "doc\n"})
                    keep = prefix / "etc/keep.txt"
                    keep.parent.mkdir(parents=True)
                    keep.write_text("original\n")
                    ext = run["root"] / "external"
                    ext.write_text("ext\n")
                    prelink = prefix / "bin/prelink"
                    prelink.symlink_to(ext)
                    tool = prefix / "bin/tool"

                    self.run_engine(run, gen, fault=point, expect_kill=True)
                    self.assertEqual(keep.read_text(), "original\n")
                    self.assertEqual(os.readlink(prelink), str(ext))
                    lines = self.assert_journal_ok(run["journal"])
                    text = run["journal"].read_text(encoding="utf-8")
                    if point in ("after-journal-init", "before-link"):
                        self.assertNotIn("bin/tool", text)
                        self.assertFalse(os.path.lexists(tool))
                    else:
                        self.assertIn("bin/tool", text)
                        self.assertTrue(tool.is_symlink())
                        self.assertEqual(os.readlink(tool), str(gen / "bin/tool"))
                    self.assertGreaterEqual(len(lines), 1)

                    # Recuperación: rollback manual del journal huérfano.
                    self.run_engine(run, rollback=True)
                    self.assertFalse(run["journal"].exists())
                    self.assertFalse(os.path.lexists(tool))
                    self.assertFalse((prefix / "share/doc/tool.txt").exists())
                    self.assertEqual(keep.read_text(), "original\n")
                    self.assertEqual(os.readlink(prelink), str(ext))

                    # Operación posterior normal.
                    self.run_engine(run, gen)
                    self.assertEqual(os.readlink(tool), str(gen / "bin/tool"))
                    self.run_engine(run, rollback=True)
                    self.assertFalse(os.path.lexists(tool))

    # --- cambio de generación / delta: unlink, link y append al journal ---
    def test_delta_fault_link_and_journal_append(self):
        # Ventana after-link/before-journal-append: los enlaces ya están en B
        # pero el journal sigue en A (delta aún sin anexar). La recuperación
        # soportada tras SIGKILL en esta ventana es reabrir/reejecutar el
        # upgrade (--upgrade-from A --generation B), que sanea el journal;
        # NO un `--rollback` directo sobre el journal A (que leería los paths
        # como si siguieran en A). Este test verifica esa vía.
        for backend in ("python", "bash"):
            for point in ("after-unlink", "after-link", "before-journal-append"):
                with self.subTest(backend=backend, point=point):
                    tag = f"delta-{point}-{backend}"
                    run = self.setup_run(tag, backend)
                    prefix = run["prefix"]
                    a = self.generation(run, "aaa-old", {
                        "bin/keep": "keep-a\n",
                        "bin/gone": "gone-a\n",
                        "bin/change": "change-a\n"})
                    b = self.generation(run, "bbb-new", {
                        "bin/keep": "keep-b\n",
                        "bin/change": "change-b\n",
                        "bin/new": "new-b\n"})
                    c = self.generation(run, "ccc-new", {"bin/final": "final-c\n"})
                    ext = run["root"] / "external"
                    ext.write_text("ext\n")
                    prelink = prefix / "bin/prelink"
                    prelink.symlink_to(ext)
                    self.run_engine(run, a)
                    self.assertEqual(os.readlink(prefix / "bin/change"),
                                     str(a / "bin/change"))

                    self.run_engine(run, b, "--upgrade-from", str(a),
                                    fault=point, expect_kill=True)
                    self.assertEqual(os.readlink(prelink), str(ext))
                    self.assert_journal_ok(run["journal"])
                    text = run["journal"].read_text(encoding="utf-8")
                    # El delta todavía no se anexó: el journal sigue en A.
                    self.assertNotIn("bin/new", text)
                    if point == "after-unlink":
                        self.assertFalse(os.path.lexists(prefix / "bin/gone"))
                        self.assertFalse(os.path.lexists(prefix / "bin/new"))
                        self.assertEqual(os.readlink(prefix / "bin/change"),
                                         str(a / "bin/change"))
                    else:
                        self.assertEqual(os.readlink(prefix / "bin/new"),
                                         str(b / "bin/new"))
                        self.assertEqual(os.readlink(prefix / "bin/change"),
                                         str(b / "bin/change"))
                        self.assertFalse(os.path.lexists(prefix / "bin/gone"))

                    # Reapertura: repetir el upgrade sanea/aplica B.
                    self.run_engine(run, b, "--upgrade-from", str(a))
                    self.assert_journal_ok(run["journal"])
                    self.assertEqual(os.readlink(prefix / "bin/keep"),
                                     str(b / "bin/keep"))
                    self.assertEqual(os.readlink(prefix / "bin/change"),
                                     str(b / "bin/change"))
                    self.assertEqual(os.readlink(prefix / "bin/new"),
                                     str(b / "bin/new"))
                    self.assertFalse(os.path.lexists(prefix / "bin/gone"))
                    self.assertEqual(os.readlink(prelink), str(ext))

                    # Operación posterior: upgrade a C y rollback completo.
                    self.run_engine(run, c, "--upgrade-from", str(b))
                    self.assertEqual(os.readlink(prefix / "bin/final"),
                                     str(c / "bin/final"))
                    self.run_engine(run, rollback=True)
                    self.assertFalse(run["journal"].exists())
                    for rel in ("bin/keep", "bin/change", "bin/gone",
                                "bin/final"):
                        self.assertFalse(os.path.lexists(prefix / rel), rel)
                    # Si el primer intento ya creó bin/new antes de morir
                    # (after-link/before-journal-append), el reintento lo ve
                    # como enlace preexistente (`present`): el rollback no
                    # debe perderlo. Tras after-unlink el reintento lo crea
                    # y sí queda reclamado/retirado por el rollback.
                    if point == "after-unlink":
                        self.assertFalse(
                            os.path.lexists(prefix / "bin/new"))
                    else:
                        self.assertEqual(os.readlink(prefix / "bin/new"),
                                         str(b / "bin/new"))
                    self.assertEqual(os.readlink(prelink), str(ext))

    def test_delta_fault_after_journal_append_restores_conffile(self):
        for backend in ("python", "bash"):
            with self.subTest(backend=backend):
                run = self.setup_run(f"delta-append-{backend}", backend)
                prefix = run["prefix"]
                a = self.generation(run, "aaa-old", {"etc/app.conf": "v1\n",
                                                     "bin/old": "o\n"},
                                    conffiles=["etc/app.conf"])
                b = self.generation(run, "bbb-new", {"etc/app.conf": "v2\n",
                                                     "bin/new": "n\n"},
                                    conffiles=["etc/app.conf"])
                user = prefix / "etc/user.conf"
                user.parent.mkdir(parents=True)
                user.write_text("usuario\n")
                self.run_engine(run, a)
                self.assertEqual((prefix / "etc/app.conf").read_text(), "v1\n")

                self.run_engine(run, b, "--upgrade-from", str(a),
                                fault="after-journal-append", expect_kill=True)
                lines = self.assert_journal_ok(run["journal"])
                self.assertTrue(any("conffile-replaced" in ln for ln in lines))
                self.assertEqual((prefix / "etc/app.conf").read_text(), "v2\n")
                self.assertEqual(os.readlink(prefix / "bin/new"),
                                 str(b / "bin/new"))

                # Recuperación: rollback restaura/elimina conffile y enlaces.
                self.run_engine(run, rollback=True)
                self.assertFalse(run["journal"].exists())
                self.assertFalse(os.path.lexists(prefix / "etc/app.conf"))
                self.assertFalse(os.path.lexists(prefix / "bin/new"))
                self.assertFalse(os.path.lexists(prefix / "bin/old"))
                self.assertEqual(user.read_text(), "usuario\n")

                # Operación posterior normal.
                self.run_engine(run, b)
                self.assertEqual((prefix / "etc/app.conf").read_text(), "v2\n")
                self.assertEqual(os.readlink(prefix / "bin/new"),
                                 str(b / "bin/new"))
                self.run_engine(run, rollback=True)
                self.assertFalse(os.path.lexists(prefix / "etc/app.conf"))

    # --- conffiles ---
    def test_conffile_fault_before_and_after(self):
        for backend in ("python", "bash"):
            for point in ("before-conffile", "after-conffile"):
                with self.subTest(backend=backend, point=point):
                    run = self.setup_run(f"conf-{point}-{backend}", backend)
                    prefix = run["prefix"]
                    gen = self.generation(run, "aaa-conf", {
                        "bin/tool": "t\n",
                        "etc/new.conf": "nuevo\n",
                        "etc/user.conf": "nuevo-para-user\n",
                    }, conffiles=["etc/new.conf", "etc/user.conf"])
                    user = prefix / "etc/user.conf"
                    user.parent.mkdir(parents=True)
                    user.write_text("usuario\n")
                    tool = prefix / "bin/tool"

                    self.run_engine(run, gen, fault=point, expect_kill=True)
                    lines = self.assert_journal_ok(run["journal"])
                    self.assertEqual(user.read_text(), "usuario\n")
                    text = run["journal"].read_text(encoding="utf-8")
                    if point == "before-conffile":
                        self.assertNotIn("conffile-new", text)
                        self.assertNotIn("dpkg-new", text)
                        self.assertFalse(
                            os.path.lexists(prefix / "etc/new.conf"))
                        self.assertFalse(os.path.lexists(
                            prefix / "etc/user.conf.dpkg-new"))
                    else:
                        # El primer conffile ya quedó aplicado/registrado.
                        self.assertTrue(
                            "conffile-new" in text or "dpkg-new" in text)
                    self.assertGreaterEqual(len(lines), 1)
                    # Recuperación: rollback de lo aplicado antes del SIGKILL.
                    self.run_engine(run, rollback=True)
                    self.assertFalse(run["journal"].exists())
                    self.assertFalse(os.path.lexists(tool))
                    self.assertEqual(user.read_text(), "usuario\n")
                    self.assertFalse(os.path.lexists(prefix / "etc/new.conf"))
                    self.assertFalse(os.path.lexists(
                        prefix / "etc/user.conf.dpkg-new"))

                    # Operación posterior: conffiles correctos y rollback.
                    self.run_engine(run, gen)
                    self.assertEqual((prefix / "etc/new.conf").read_text(),
                                     "nuevo\n")
                    self.assertEqual(user.read_text(), "usuario\n")
                    self.assertEqual(
                        (prefix / "etc/user.conf.dpkg-new").read_text(),
                        "nuevo-para-user\n")
                    self.run_engine(run, rollback=True)
                    self.assertFalse(os.path.lexists(prefix / "etc/new.conf"))
                    self.assertFalse(os.path.lexists(
                        prefix / "etc/user.conf.dpkg-new"))
                    self.assertEqual(user.read_text(), "usuario\n")

    # --- scripts de mantenimiento / alternativas ---
    def test_maintenance_fault_before_and_after_script(self):
        for backend in ("python", "bash"):
            for point in ("before-maint-script", "after-maint-script"):
                with self.subTest(backend=backend, point=point):
                    run = self.setup_run(f"maint-{point}-{backend}", backend)
                    prefix = run["prefix"]
                    (prefix / "etc").mkdir(exist_ok=True)
                    (prefix / "etc/preexistente.conf").write_text("original\n")
                    (prefix / "etc/borrable.conf").write_text("borrable\n")
                    (prefix / "bin/nano").write_text("nano-previo\n")
                    self.seed_alternatives(run)
                    pkg = self.package(run, "pkg1",
                                       {"bin/nano": "pkg-nano\n", "bin/tool": "t\n"},
                                       {"postinst": (
                                           "#!/bin/sh\n"
                                           "mkdir -p $PREFIX/share\n"
                                           "echo creado > $PREFIX/share/creado.txt\n"
                                           "echo modificado > $PREFIX/etc/preexistente.conf\n"
                                           "rm -f $PREFIX/etc/borrable.conf\n"
                                           "update-alternatives --install "
                                           "$PREFIX/bin/editor editor "
                                           "$PREFIX/bin/nano 50\n")})
                    gen = self.generation_of(run, "gen-a", [pkg])

                    self.run_engine(run, gen, "--on-collision", "keep",
                                    fault=point, expect_kill=True)
                    lines = self.assert_journal_ok(run["journal"])
                    self.assertTrue(any(ln.startswith("altsnap\t")
                                        for ln in lines))
                    if point == "before-maint-script":
                        self.assertEqual(
                            (prefix / "etc/preexistente.conf").read_text(),
                            "original\n")
                        self.assertTrue(
                            (prefix / "etc/borrable.conf").exists())
                        self.assertFalse((prefix / "share/creado.txt").exists())
                        self.assertFalse(
                            os.path.lexists(prefix / "bin/editor"))
                    else:
                        self.assertEqual(
                            (prefix / "etc/preexistente.conf").read_text(),
                            "modificado\n")
                        self.assertFalse(
                            (prefix / "etc/borrable.conf").exists())
                        self.assertTrue((prefix / "share/creado.txt").exists())
                        self.assertTrue(
                            (prefix / "bin/editor").is_symlink())

                    # Recuperación: rollback del altsnap y alternativas.
                    self.run_engine(run, rollback=True)
                    self.assertFalse(run["journal"].exists())
                    self.assertEqual(
                        (prefix / "etc/preexistente.conf").read_text(),
                        "original\n")
                    self.assertEqual(
                        (prefix / "etc/borrable.conf").read_text(),
                        "borrable\n")
                    self.assertFalse((prefix / "share/creado.txt").exists())
                    self.assertFalse(os.path.lexists(prefix / "bin/editor"))
                    reg = (prefix / "var/lib/termux-nix/alternatives.tsv").read_text()
                    self.assertIn("tool", reg)
                    self.assertNotIn("editor", reg)
                    self.assertEqual(
                        os.readlink(prefix / "etc/alternatives/tool"),
                        str(prefix / "bin/nano"))

                    # Operación posterior normal.
                    self.run_engine(run, gen, "--on-collision", "keep")
                    self.assertEqual(
                        (prefix / "etc/preexistente.conf").read_text(),
                        "modificado\n")
                    self.assertTrue((prefix / "bin/editor").is_symlink())
                    self.run_engine(run, rollback=True)
                    self.assertEqual(
                        (prefix / "etc/preexistente.conf").read_text(),
                        "original\n")
                    self.assertFalse(os.path.lexists(prefix / "bin/editor"))

    # --- rollback / restauración interrumpida ---
    def test_rollback_fault_points_are_resumable(self):
        for backend in ("python", "bash"):
            for point in ("before-rollback", "rollback-mid",
                          "rollback-before-journal-remove"):
                with self.subTest(backend=backend, point=point):
                    run = self.setup_run(f"rb-{point}-{backend}", backend)
                    prefix = run["prefix"]
                    gen = self.generation(run, "aaa-rb", {
                        "bin/tool": "t\n",
                        "etc/app.conf": "v1\n",
                    }, conffiles=["etc/app.conf"])
                    keep = prefix / "etc/keep.txt"
                    keep.parent.mkdir(parents=True)
                    keep.write_text("original\n")
                    ext = run["root"] / "external"
                    ext.write_text("ext\n")
                    prelink = prefix / "bin/prelink"
                    prelink.symlink_to(ext)
                    self.run_engine(run, gen)
                    self.assertTrue((prefix / "bin/tool").is_symlink())
                    self.assertTrue((prefix / "etc/app.conf").is_file())

                    self.run_engine(run, rollback=True, fault=point,
                                    expect_kill=True)
                    self.assert_journal_ok(run["journal"])
                    self.assertEqual(keep.read_text(), "original\n")
                    self.assertEqual(os.readlink(prelink), str(ext))
                    if point == "before-rollback":
                        self.assertTrue((prefix / "bin/tool").is_symlink())
                    elif point == "rollback-before-journal-remove":
                        self.assertFalse(
                            os.path.lexists(prefix / "bin/tool"))
                        self.assertFalse(
                            os.path.lexists(prefix / "etc/app.conf"))

                    # Reanudar el rollback completo desde el journal.
                    self.run_engine(run, rollback=True)
                    self.assertFalse(run["journal"].exists())
                    self.assertFalse(os.path.lexists(prefix / "bin/tool"))
                    self.assertFalse(os.path.lexists(prefix / "etc/app.conf"))
                    self.assertEqual(keep.read_text(), "original\n")
                    self.assertEqual(os.readlink(prelink), str(ext))

                    # Operación posterior normal.
                    self.run_engine(run, gen)
                    self.assertTrue((prefix / "bin/tool").is_symlink())
                    self.assertEqual((prefix / "etc/app.conf").read_text(),
                                     "v1\n")
                    self.run_engine(run, rollback=True)
                    self.assertFalse(os.path.lexists(prefix / "bin/tool"))


if __name__ == "__main__":
    unittest.main()

class HostToolsFlagTests(unittest.TestCase):
    """TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 no exporta LD_LIBRARY_PATH de Termux."""

    def test_flag_y_build_bootstrap(self):
        root = Path(__file__).resolve().parents[1]
        activate = (root / "scripts" / "termux-nix-activate").read_text()
        bootstrap = (root / "scripts" / "build-bootstrap.sh").read_text()
        self.assertIn("TERMUX_NIX_ACTIVATE_HOST_TOOLS:-0", activate)
        self.assertIn("LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}", activate)
        self.assertIn(
            "TERMUX_NIX_ACTIVATE_HOST_TOOLS=1 bash \"$PREFIX/nix/bin/termux-nix-activate\"",
            bootstrap,
        )
        self.assertIn("LD_LIBRARY_PATH=$PREFIX/lib", activate)


class JournalIntegrityTests(ActivationBase):
    """H-007 (integridad del journal) y PERF-005 (shims idempotentes)."""

    header = "kind\tpath\tsource\tsha256\tbackup"

    def test_torn_tail_truncated_before_delta_append(self):
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            b = ActivationBase("run")
            b.setUp()
            try:
                env = {**b.env, **extra}
                a = b.generation("aaa-a", {"bin/tool": "a"})
                b.run_engine(a, env=env)
                target = b.prefix / "bin/tool"
                # Línea final incompleta (sin \n), como tras un corte.
                with b.journal.open("a", encoding="utf-8") as fh:
                    fh.write(f"relink\t{target}\t{a}/bin/tool")
                gb = b.generation("bbb-b", {"bin/tool": "b"})
                b.run_engine(gb, "--upgrade-from", str(a), env=env)
                lines = b.journal.read_text(encoding="utf-8").splitlines()
                self.assertEqual(lines[0], self.header, tag)
                for line in lines[1:]:
                    self.assertEqual(
                        len(line.split("\t")), 5,
                        f"{tag}: línea inválida tras sanear: {line!r}")
                self.assertEqual(os.readlink(target), str(gb / "bin/tool"),
                                 tag)
                b.run_engine(rollback=True, env=env)
                self.assertFalse(target.exists() or target.is_symlink(), tag)
            finally:
                b.tearDown()

    def test_compact_refuses_malformed_lines_and_keeps_journal(self):
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                           ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            b = ActivationBase("run")
            b.setUp()
            try:
                env = {**b.env, **extra}
                a = b.generation("aaa-a", {"bin/tool": "a"})
                b.run_engine(a, env=env)
                with b.journal.open("a", encoding="utf-8") as fh:
                    for _ in range(3000):
                        fh.write(self.header + "\n")
                        fh.write(f"present\t{b.prefix}/bin/tool\t"
                                 f"{a}/bin/tool\t-\t-\n")
                    fh.write("basura\tmalformada\n")
                gb = b.generation("bbb-b", {"bin/tool": "b"})
                b.run_engine(gb, "--upgrade-from", str(a), env=env)
                lines = b.journal.read_text(encoding="utf-8").splitlines()
                self.assertIn("basura\tmalformada", lines, tag)
                self.assertGreater(len(lines), 5000, tag)
                self.assertEqual(
                    sum(1 for l in lines if l.startswith("present\t")),
                    3000, tag)
                self.assertEqual(lines[0], self.header, tag)
            finally:
                b.tearDown()

    def test_compacted_vs_uncompacted_replaced_relink_rollback(self):
        results = {}
        for tag, compact in (("plain", False), ("compacted", True)):
            b = ActivationBase("run")
            b.setUp()
            try:
                target = b.prefix / "bin/tool"
                target.write_text("APT\n")
                a = b.generation("aaa-a", {"bin/tool": "a"})
                b.run_engine(a, "--on-collision", "replace")
                if compact:
                    with b.journal.open("a", encoding="utf-8") as fh:
                        for _ in range(3000):
                            fh.write(self.header + "\n")
                            fh.write(f"present\t{target}\t{a}/bin/tool\t-\t-\n")
                gb = b.generation("bbb-b", {"bin/tool": "b"})
                b.run_engine(gb, "--upgrade-from", str(a))
                if compact:
                    lines = b.journal.read_text(
                        encoding="utf-8").splitlines()
                    self.assertLess(len(lines), 10, tag)
                b.run_engine(rollback=True)
                results[tag] = (
                    target.is_symlink(),
                    target.read_bytes() if target.exists() else None,
                    b.journal.exists(),
                )
            finally:
                b.tearDown()
        self.assertEqual(results["plain"], results["compacted"])
        self.assertEqual(results["plain"][1], b"APT\n")

    def test_second_activation_does_not_rewrite_identical_shims(self):
        gen = self.generation("abc-pkg", {"bin/tool": "x"})
        self.run_engine(gen)
        names = ("py3compile", "py3clean", "dpkg", "dpkg-query")
        before = {}
        for name in names:
            pub = self.prefix / "bin" / name
            self.assertTrue(pub.is_file(), name)
            self.assertFalse(pub.is_symlink(), name)
            st = pub.stat()
            before[name] = (st.st_ino, st.st_mtime_ns)
        self.run_engine(gen, "--upgrade-from", str(gen))
        for name in names:
            pub = self.prefix / "bin" / name
            st = pub.stat()
            self.assertEqual((st.st_ino, st.st_mtime_ns), before[name],
                             f"shim reescrito: {name}")
            self.assertIn(f"termux-nix maint compat shim: {name}",
                          pub.read_text())


class PythonProfileWrapperTests(ActivationBase):
    """Recipe v4/baseline: el intérprete Python del store debe usar el prefijo
    fusionado del perfil activo como sys.prefix (site-packages del perfil)."""

    def make_python_gen(self, name, tag):
        gen = self.generation(name, {
            "lib/python3.14/site-packages/demo.py":
                f"VALUE = {tag!r}\n",
            "bin/python3.14":
                "#!/bin/sh\nprintf 'PYHOME=%s ARGS=%s\\n' "
                "\"${PYTHONHOME:-}\" \"$*\"\n",
        })
        py = gen / "bin" / "python3.14"
        py.chmod(0o755)
        (gen / "bin" / "python3").symlink_to("python3.14")
        (gen / "bin" / "python").symlink_to("python3")
        return gen

    def expected_wrapper(self, gen):
        return (self.prefix / "nix/var/lib/termux-nix/python-wrappers"
                / gen.name / "python3.14")

    def test_fresh_wrapper_fast_y_fallback_equivalen_y_ejecuta(self):
        results = {}
        for tag, extra in (("fast", {"TERMUX_NIX_ACTIVATE_PYTHON": "1"}),
                            ("slow", {"TERMUX_NIX_ACTIVATE_PYTHON": "0"})):
            b = PythonProfileWrapperTests("run")
            b.setUp()
            try:
                # bash del prefijo para el shebang del wrapper (fixture host)
                bash = b.prefix / "bin" / "bash"
                bash.symlink_to("/bin/bash")
                env = {**b.env, **extra}
                gen = b.make_python_gen("abc-python-3.14.11", 1)
                b.run_engine(gen, env=env)
                wrapper = b.expected_wrapper(gen)
                self.assertTrue(wrapper.is_file(), tag)
                self.assertTrue(wrapper.stat().st_mode & 0o111, tag)
                for rel in ("bin/python3.14", "bin/python3", "bin/python"):
                    target = b.prefix / rel
                    self.assertTrue(target.is_symlink(), (tag, rel))
                    self.assertEqual(os.readlink(target), str(wrapper),
                                     (tag, rel))
                text = wrapper.read_text()
                self.assertIn(f"#!{b.prefix}/bin/bash", text)
                self.assertIn("termux-nix python profile wrapper", text)
                self.assertIn(f'PYTHONHOME="{b.prefix}"', text)
                self.assertIn(
                    f'exec -a "$0" "{gen}/bin/python3.14" "$@"', text)
                sc = wrapper.parent / "sitecustomize.py"
                self.assertTrue(sc.is_file(), tag)
                sc_text = sc.read_text()
                self.assertIn('os.environ.pop("PYTHONHOME", None)', sc_text)
                self.assertIn(f'{b.prefix}/bin/python3.14', sc_text)
                self.assertIn("_base = ", sc_text)
                self.assertIn("sys._base_executable = _base", sc_text)
                r = subprocess.run(
                    [str(b.prefix / "bin" / "python3"), "-c", "demo"],
                    env={"PATH": "/usr/bin:/bin"},
                    capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(),
                                 f"PYHOME={b.prefix} ARGS=-c demo", tag)
                # -I no inyecta variables: el intérprete recibe el entorno
                # limpio (sin PYTHONHOME) y el argumento intacto.
                r_iso = subprocess.run(
                    [str(b.prefix / "bin" / "python3"), "-I", "-c", "demo"],
                    env={"PATH": "/usr/bin:/bin"},
                    capture_output=True, text=True)
                self.assertEqual(r_iso.returncode, 0, r_iso.stderr)
                self.assertEqual(r_iso.stdout.strip(),
                                 "PYHOME= ARGS=-I -c demo", tag)
                journal = b.journal.read_text()
                self.assertNotIn(f"symlink\t{b.prefix}/bin/python3\t"
                                 f"{gen}/bin/python3.14", journal)
                self.assertIn(str(wrapper), journal)
                results[tag] = (
                    text.replace(str(b.prefix), "<PREFIX>"),
                    sorted(
                        (p.name,
                         os.readlink(p).replace(str(b.prefix), "<PREFIX>"))
                        for p in (b.prefix / "bin").iterdir()
                        if p.name.startswith("python")))
                b.run_engine(rollback=True, env=env)
                for rel in ("bin/python3.14", "bin/python3", "bin/python"):
                    self.assertFalse((b.prefix / rel).exists()
                                     or (b.prefix / rel).is_symlink(),
                                     (tag, rel))
            finally:
                b.tearDown()
        self.assertEqual(results["fast"], results["slow"])

    def test_wrapper_grouped_flags_y_opciones_con_argumento(self):
        b = PythonProfileWrapperTests("run")
        b.setUp()
        try:
            bash = b.prefix / "bin" / "bash"
            bash.symlink_to("/bin/bash")
            env = {**b.env, "TERMUX_NIX_ACTIVATE_PYTHON": "1"}
            gen = b.make_python_gen("abc-python-3.14.11", 1)
            b.run_engine(gen, env=env)
            wrapper = str(b.prefix / "bin" / "python3")
            profile = str(b.prefix)
            cases = [
                (["-BS", "-c", "demo"], "PYHOME= ARGS=-BS -c demo"),
                (["-W", "ignore", "-I", "-c", "demo"],
                 "PYHOME= ARGS=-W ignore -I -c demo"),
                (["-X", "dev", "-E", "-c", "demo"],
                 "PYHOME= ARGS=-X dev -E -c demo"),
                (["-Wignore", "-B", "-S", "-c", "demo"],
                 "PYHOME= ARGS=-Wignore -B -S -c demo"),
                (["--check-hash-based-pycs", "always", "-S", "-c", "demo"],
                 "PYHOME= ARGS=--check-hash-based-pycs always -S -c demo"),
                (["--isolated", "-c", "demo"],
                 "PYHOME= ARGS=--isolated -c demo"),
                (["-W", "ignore", "-c", "demo"],
                 f"PYHOME={profile} ARGS=-W ignore -c demo"),
                (["-c", "-I"], f"PYHOME={profile} ARGS=-c -I"),
                (["-cI"], f"PYHOME={profile} ARGS=-cI"),
                (["-Wignore", "-c", "demo"],
                 f"PYHOME={profile} ARGS=-Wignore -c demo"),
                (["--", "-I"], f"PYHOME={profile} ARGS=-- -I"),
            ]
            for args, expected in cases:
                with self.subTest(args=args):
                    r = subprocess.run(
                        [wrapper, *args], env={"PATH": "/usr/bin:/bin"},
                        capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(r.stdout.strip(), expected)
        finally:
            b.tearDown()

    def test_delta_anade_actualiza_y_retira_wrapper(self):
        b = PythonProfileWrapperTests("run")
        b.setUp()
        try:
            a = b.generation("aaa-tool", {"bin/tool": "a"})
            b.run_engine(a)
            pb = b.make_python_gen("bbb-python-3.14.11", 1)
            b.run_engine(pb, "--upgrade-from", str(a))
            wb = b.expected_wrapper(pb)
            self.assertEqual(os.readlink(b.prefix / "bin/python3"), str(wb))
            ptext = b.prefix / "bin/python3"
            self.assertTrue(ptext.is_symlink())
            pc = b.make_python_gen("ccc-python-3.14.12", 2)
            b.run_engine(pc, "--upgrade-from", str(pb))
            wc = b.expected_wrapper(pc)
            self.assertNotEqual(str(wb), str(wc))
            self.assertEqual(os.readlink(b.prefix / "bin/python3"), str(wc))
            self.assertIn(f'exec -a "$0" "{pc}/bin/python3.14" "$@"',
                          wc.read_text())
            # Volver a la generación anterior (equivalente a rollback de perfil)
            b.run_engine(pb, "--upgrade-from", str(pc))
            self.assertEqual(os.readlink(b.prefix / "bin/python3"), str(wb))
            # Retirada de Python: desaparecen los enlaces del intérprete
            pd = b.generation("ddd-tool", {"bin/tool": "d"})
            b.run_engine(pd, "--upgrade-from", str(pb))
            for rel in ("bin/python3.14", "bin/python3", "bin/python"):
                self.assertFalse((b.prefix / rel).exists()
                                  or (b.prefix / rel).is_symlink(), rel)
            self.assertEqual(
                (b.prefix / "bin/tool").read_text(), "d")
        finally:
            b.tearDown()

    def test_rollback_completo_retira_wrapper(self):
        gen = self.make_python_gen("abc-python-3.14.11", 1)
        self.run_engine(gen)
        self.assertTrue((self.prefix / "bin/python3").is_symlink())
        self.run_engine(rollback=True)
        for rel in ("bin/python3.14", "bin/python3", "bin/python"):
            self.assertFalse((self.prefix / rel).exists()
                              or (self.prefix / rel).is_symlink(), rel)
