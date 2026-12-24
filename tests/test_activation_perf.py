#!/usr/bin/env python3
"""Prueba sintética de rendimiento/operaciones del delta (~15k entradas).

Escenario: perfil preexistente con 15k enlaces legacy (apuntan a la ruta de
la generación, no al fichero real del store) y journal con records `present`.
Un cambio pequeño (añadir/retirar un fichero) no debe relinkear ni registrar
los 15k enlaces sin cambios, y el rollback debe dejar el perfil como estaba.
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"
N = 15000
HEADER = "kind\tpath\tsource\tsha256\tbackup"


class ActivationPerfTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True)
        self.journal = self.base / "activation.tsv"
        self.env = {**os.environ, "PREFIX": str(self.prefix),
                    "TERMUX_NIX_TIMING": "1"}

    def tearDown(self):
        self._tmp.cleanup()

    def _build_fixture(self):
        pkg = self.store / ("a" * 32 + "-termux-big-1.0-x86_64")
        (pkg / "bin").mkdir(parents=True)
        for i in range(N):
            (pkg / "bin" / f"f{i:05d}").write_text("x")
        pkg2 = self.store / ("b" * 32 + "-termux-extra-1.0-x86_64")
        (pkg2 / "bin").mkdir(parents=True)
        (pkg2 / "bin/newtool").write_text("n")
        pkg_ext = self.store / ("c" * 32 + "-termux-ext-1.0-x86_64")
        (pkg_ext / "bin").mkdir(parents=True)
        (pkg_ext / "bin/f00000").write_text("ext")

        ga = self.store / "aaa-gen"
        gb = self.store / "bbb-gen"
        gc = self.store / "ccc-gen"
        for gen in (ga, gb, gc):
            (gen / "bin").mkdir(parents=True)
            for i in range(N):
                rel = f"bin/f{i:05d}"
                (gen / rel).symlink_to(pkg / rel)
        (gb / "bin/newtool").symlink_to(pkg2 / "bin/newtool")

        # Perfil preexistente legacy: enlaces a la generación A y journal
        # con records `present` que también guardan la ruta de generación.
        lines = [HEADER]
        for i in range(N):
            rel = f"bin/f{i:05d}"
            target = self.prefix / rel
            target.symlink_to(ga / rel)
            lines.append(f"present\t{target}\t{ga / rel}\t-\t-")
        self.journal.write_text("\n".join(lines) + "\n")
        # La migración de mantenimiento M21 es un coste único ajeno al delta:
        # marcarla como hecha deja medir el camino delta estable.
        (self.base / "maintenance.migrated").write_text("")
        return ga, gb, gc, pkg, pkg2, pkg_ext

    def _run(self, gen=None, *args, rollback=False):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        t0 = time.monotonic()
        res = subprocess.run(cmd, env=self.env, capture_output=True, text=True,
                             check=False)
        wall = time.monotonic() - t0
        self.assertEqual(res.returncode, 0,
                         f"motor falló:\n{res.stdout}\n{res.stderr}")
        return res, wall

    @staticmethod
    def _timing(stderr, name):
        for line in stderr.splitlines():
            if line.startswith(f"timing: {name} "):
                return float(line.split()[-1])
        return None

    def _snapshot_links(self):
        snap = {}
        for i in range(N):
            path = self.prefix / f"bin/f{i:05d}"
            st = path.lstat()
            snap[i] = (st.st_ino, st.st_mtime_ns, os.readlink(path))
        return snap

    def test_large_legacy_profile_small_delta_ops_and_timing(self):
        ga, gb, gc, pkg, pkg2, pkg_ext = self._build_fixture()
        links_before = self._snapshot_links()
        journal_before = self.journal.read_text()
        lines_before = journal_before.splitlines()
        self.assertEqual(len(lines_before), N + 1)

        # No-op de la misma generación: atajo early_noop rápido y sin tocar
        # enlaces ni journal (comparación por fichero real de rutas legacy).
        r_noop, wall_noop = self._run(ga, "--upgrade-from", str(ga))
        self.assertEqual(self.journal.read_text(), journal_before)
        self.assertEqual(self._snapshot_links(), links_before)
        self.assertIsNotNone(self._timing(r_noop.stderr, "noop_check"))
        self.assertIsNone(self._timing(r_noop.stderr, "compact"))
        self.assertLess(wall_noop, 5.0,
                        f"noop 15k demasiado lento: {wall_noop:.3f}s")

        # Modificación externa de un enlace: el delta debe conservarla.
        ext_link = self.prefix / "bin/f00000"
        ext_link.unlink()
        ext_link.symlink_to(pkg_ext / "bin/f00000")
        links_before_delta = self._snapshot_links()

        # Delta A→B: añade un fichero nuevo; los 15k equivalentes no se tocan.
        r_add, wall_add = self._run(gb, "--upgrade-from", str(ga))
        links_after = self._snapshot_links()
        # Inodos/mtimes/destinos idénticos en los 15k (incluido el externo).
        self.assertEqual(links_after, links_before_delta)
        self.assertEqual(os.readlink(ext_link), str(pkg_ext / "bin/f00000"))
        self.assertEqual(os.readlink(self.prefix / "bin/f14999"),
                         str(ga / "bin/f14999"))
        link_new = self.prefix / "bin/newtool"
        self.assertEqual(os.readlink(link_new), str(pkg2 / "bin/newtool"))

        lines_after_add = self.journal.read_text().splitlines()
        added_add = lines_after_add[len(lines_before):]
        self.assertEqual(added_add, [
            HEADER,
            f"symlink\t{link_new}\t{pkg2 / 'bin/newtool'}\t-\t-",
        ])
        for i in range(N):
            rel_path = self.prefix / f"bin/f{i:05d}"
            self.assertNotIn(f"\t{rel_path}\t", "\n".join(added_add))
        self.assertLess(wall_add, 15.0,
                        f"delta add 15k demasiado lento: {wall_add:.3f}s")
        total_add = self._timing(r_add.stderr, "total")
        self.assertIsNotNone(total_add)
        self.assertLess(total_add, 15.0)

        # Delta B→C: retira el fichero nuevo, sin tocar los 15k.
        r_rm, wall_rm = self._run(gc, "--upgrade-from", str(gb))
        self.assertFalse(os.path.lexists(link_new))
        self.assertEqual(self._snapshot_links(), links_after)
        lines_after_rm = self.journal.read_text().splitlines()
        added_rm = lines_after_rm[len(lines_after_add):]
        self.assertEqual(added_rm, [
            HEADER,
            f"unlink\t{link_new}\t{pkg2 / 'bin/newtool'}\t-\t-",
        ])
        self.assertLess(wall_rm, 15.0,
                        f"delta remove 15k demasiado lento: {wall_rm:.3f}s")

        # Rollback completo: deshace los dos deltas y conserva el inventario
        # preexistente (present) y la modificación externa intactos.
        _r_rb, wall_rb = self._run(rollback=True)
        self.assertFalse(os.path.lexists(link_new))
        self.assertEqual(self._snapshot_links(), links_after)
        self.assertEqual(os.readlink(ext_link), str(pkg_ext / "bin/f00000"))
        self.assertFalse(self.journal.exists())
        self.assertLess(wall_rb, 15.0,
                        f"rollback 15k demasiado lento: {wall_rb:.3f}s")

        # Noop con journal/enlaces canónicos (los que escribe el motor nuevo):
        # early_noop debe equiparar generation source (symlink) con el destino
        # real canónico y no caer al camino delta completo.
        canon_lines = [HEADER]
        for i in range(N):
            rel = f"bin/f{i:05d}"
            target = self.prefix / rel
            target.unlink()
            target.symlink_to(pkg / rel)
            canon_lines.append(f"present\t{target}\t{pkg / rel}\t-\t-")
        self.journal.write_text("\n".join(canon_lines) + "\n")
        canon_journal = self.journal.read_text()
        canon_links = self._snapshot_links()
        r_cnoop, wall_cnoop = self._run(gc, "--upgrade-from", str(gc))
        self.assertEqual(self.journal.read_text(), canon_journal)
        self.assertEqual(self._snapshot_links(), canon_links)
        self.assertIsNotNone(self._timing(r_cnoop.stderr, "noop_check"))
        self.assertIsNone(self._timing(r_cnoop.stderr, "compact"))
        self.assertLess(wall_cnoop, 5.0,
                        f"noop canónico 15k demasiado lento: {wall_cnoop:.3f}s")


if __name__ == "__main__":
    unittest.main()
