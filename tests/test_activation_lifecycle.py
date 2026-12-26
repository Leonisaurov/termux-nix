#!/usr/bin/env python3
"""Ciclo de vida, recuperación de caché y empaquetado de producción.

Cubre la integración entre caché derivada, migración M21, reconciliación,
rollback multigeneración, invalidación por retirada/reemplazo, semántica de
GC roots y payload/sync_own_tools reales. Solo crea directorios temporales.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "termux-nix-activate"
SCRIPT = ROOT / "scripts" / "termux-nix"
TOOLS_PAYLOAD = ROOT / "scripts" / "tools-payload.py"
JOURNAL_HEADER = "kind\tpath\tsource\tsha256\tbackup"
ENTRYPOINTS = (
    "termux-nix", "termux-nix-activate", "termux-nix-bootstrap",
    "nix-bootstrap-init", "termux-nix-profile-hook",
)


def load_module(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LifecycleBase(unittest.TestCase):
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

    def make_pkg(self, name, files, conffiles=(), pkg_name=None,
                 version="1.0", postinst=None):
        pkg = self.store / name
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if pkg_name:
            meta = pkg / "nix-support" / "termux-meta"
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(
                f"pkg={pkg_name}\nversion={version}\narch=x86_64\n")
        if conffiles:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
        if postinst is not None:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            script = control / "postinst"
            script.write_text(postinst)
            script.chmod(0o755)
        return pkg

    def make_gen(self, name, pkgs, extra_files=None):
        gen = self.store / name
        gen.mkdir(parents=True)
        elements = {}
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
            elements[pkg.name] = {
                "active": True,
                "storePaths": [str(pkg)],
                "priority": 5,
            }
        for rel, content in (extra_files or {}).items():
            dst = gen / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content)
        (gen / "manifest.json").write_text(
            json.dumps({"version": 3, "elements": elements},
                       sort_keys=True) + "\n")
        return gen

    def run_engine(self, gen=None, *args, rollback=False, env=None,
                   expect_rc=0):
        cmd = ["bash", str(ENGINE), "--prefix", str(self.prefix),
               "--journal", str(self.journal)]
        if rollback:
            cmd.append("--rollback")
        else:
            cmd += ["--generation", str(gen), *args]
        proc = subprocess.run(
            cmd, env={**self.env, **(env or {})}, capture_output=True,
            text=True, check=False, timeout=120)
        if expect_rc == 0 and proc.returncode != 0:
            self.fail(f"motor falló ({proc.returncode}):\n"
                      f"{proc.stdout}\n{proc.stderr}")
        if expect_rc != 0 and proc.returncode != expect_rc:
            self.fail(f"motor rc={proc.returncode}, esperado {expect_rc}:\n"
                      f"{proc.stdout}\n{proc.stderr}")
        return proc

    def meta(self):
        return json.loads((self.cache / "meta.json").read_text())

    def assert_cache_valid(self, gen):
        files = sorted(p.name for p in self.cache.iterdir())
        self.assertEqual(files, ["index.bin", "meta.json"])
        for p in self.cache.iterdir():
            self.assertFalse(p.is_symlink())
            self.assertTrue(p.is_file())
        meta = self.meta()
        self.assertEqual(meta["generation"], os.path.realpath(gen))
        self.assertTrue(meta["noop_safe"])
        index = (self.cache / "index.bin").read_bytes()
        self.assertEqual(meta["index_sha256"],
                         hashlib.sha256(index).hexdigest())
        self.assertGreater(meta["count"], 0)
        return meta, index

    def snapshot(self):
        out = {}
        shims = {"update-alternatives", "py3compile", "py3clean", "dpkg",
                 "dpkg-query"}
        for p in sorted(self.prefix.rglob("*")):
            rel = str(p.relative_to(self.prefix))
            if rel == "nix" or rel.startswith("nix/"):
                continue
            if rel.startswith("bin/") and rel[4:] in shims:
                continue
            if p.is_symlink():
                out[rel] = ("L", os.readlink(p))
            elif p.is_dir():
                out[rel] = ("D",)
            elif p.is_file():
                out[rel] = ("F", p.read_bytes())
        return out


class LegacyMigrationTests(LifecycleBase):
    def test_legacy_m21_journal_migrates_and_builds_valid_cache(self):
        postinst = (
            "#!/bin/sh\n"
            "# postinst M21 que usaba py3compile\n"
            ': > "$PREFIX/legacy-migrated.flag"\n'
            "exit 0\n")
        legacy = self.make_pkg(
            "a" * 32 + "-legacy-pkg",
            {"bin/tool": "legacy-tool"},
            pkg_name="legacy-pkg", postinst=postinst)
        extra = self.make_pkg("b" * 32 + "-pkg-b", {"bin/new": "new"})
        gen_a = self.make_gen("1" * 32 + "-legacy-gen", [legacy])
        gen_b = self.make_gen("2" * 32 + "-current-gen", [legacy, extra])

        # Estado M21 realista: journal con enlaces vivos y sin activate-cache.
        tool_target = self.prefix / "bin/tool"
        tool_target.symlink_to(legacy / "bin/tool")
        self.journal.write_text(
            JOURNAL_HEADER + "\n"
            f"symlink\t{tool_target}\t{legacy / 'bin/tool'}\t-\t-\n")
        self.assertFalse(self.cache.exists())
        self.assertFalse(
            (self.base / "maintenance.migrated").exists())

        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        # Migración M21 ejecutada una vez y postinst revival ejecutado.
        self.assertTrue((self.base / "maintenance.migrated").is_file())
        self.assertTrue((self.prefix / "legacy-migrated.flag").is_file())
        events = (self.base / "maintenance.log.tsv").read_text()
        rows = [l.split("\t") for l in events.splitlines()[1:] if l]
        self.assertTrue(any(r[1] == "ok" and r[2] == "legacy-pkg"
                            and r[4] == "postinst" for r in rows), events)
        self.assertTrue((self.prefix / "bin/new").is_symlink())
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(extra / "bin/new"))
        # La activación actual deja caché válida para la generación B.
        meta, _index = self.assert_cache_valid(gen_b)
        self.assertEqual(meta["generation_arg"], str(gen_b))

        # El no-op posterior usa la caché y no toca journal ni prefijo.
        j_before = self.journal.read_bytes()
        snap_before = self.snapshot()
        r = self.run_engine(gen_b, "--upgrade-from", str(gen_b),
                            env={"TERMUX_NIX_TIMING": "1"})
        self.assertIn("timing: noop_check", r.stderr)
        self.assertNotIn("timing: plan", r.stderr)
        self.assertEqual(self.journal.read_bytes(), j_before)
        self.assertEqual(self.snapshot(), snap_before)
        self.assert_cache_valid(gen_b)


class ReconciliationTests(LifecycleBase):
    def test_missing_corrupt_and_truncated_cache_reconcile(self):
        pkg = self.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "tool", "bin/keep": "keep"})
        gen = self.make_gen("1" * 32 + "-gen", [pkg])
        self.run_engine(gen)
        self.assert_cache_valid(gen)

        # Caché borrada + enlace gestionado ausente: reconciliación completa.
        shutil.rmtree(self.cache)
        keep = self.prefix / "bin/keep"
        keep.unlink()
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(keep), str(pkg / "bin/keep"))
        self.assertIn("symlink\t", self.journal.read_text())
        self.assert_cache_valid(gen)

        # meta.json truncado + enlace ausente: no falla y repara.
        (self.cache / "meta.json").write_bytes(b'{"version":1')
        tool = self.prefix / "bin/tool"
        tool.unlink()
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(tool), str(pkg / "bin/tool"))
        self.assert_cache_valid(gen)

        # index.bin truncado: el delta cae al camino completo y reconstruye.
        (self.cache / "index.bin").write_bytes(b"\x00\x01\x02")
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/new": "new"})
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg, pkg_b])
        self.run_engine(gen_b, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(pkg_b / "bin/new"))
        self.assertEqual(os.readlink(tool), str(pkg / "bin/tool"))
        self.assert_cache_valid(gen_b)

        # Caché totalmente corrupta (binaria): tampoco se acepta como válida.
        (self.cache / "meta.json").write_bytes(b"\xff\x00not-json")
        (self.cache / "index.bin").write_bytes(b"\xff" * 9)
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/third": "third"})
        gen_c = self.make_gen("3" * 32 + "-gen-c", [pkg, pkg_b, pkg_c])
        self.run_engine(gen_c, "--upgrade-from", str(gen_b))
        self.assertEqual(os.readlink(self.prefix / "bin/third"),
                         str(pkg_c / "bin/third"))
        self.assert_cache_valid(gen_c)

    def test_cache_metadata_disagreeing_with_filesystem_repairs_links(self):
        pkg = self.make_pkg("a" * 32 + "-p-a",
                            {"bin/tool": "tool", "bin/keep": "keep"})
        gen = self.make_gen("1" * 32 + "-gen", [pkg])
        self.run_engine(gen)
        self.assert_cache_valid(gen)

        # Metadatos manipulados (generación/count) + enlace retirado.
        meta = self.meta()
        meta["generation"] = "/does/not/exist"
        meta["count"] = 999
        (self.cache / "meta.json").write_text(json.dumps(meta))
        keep = self.prefix / "bin/keep"
        keep.unlink()
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(keep), str(pkg / "bin/keep"))
        fresh, _ = self.assert_cache_valid(gen)
        self.assertEqual(fresh["count"], 3)

        # Metadatos con dirs/protected incoherentes: enlace externo reparado.
        ext = self.base / "external"
        ext.write_text("EXT")
        tool = self.prefix / "bin/tool"
        tool.unlink()
        tool.symlink_to(ext)
        meta = self.meta()
        meta["dirs"] = {}
        meta["protected_sig"] = {"bogus": [1, 2, 3]}
        (self.cache / "meta.json").write_text(json.dumps(meta))
        self.run_engine(gen, "--upgrade-from", str(gen))
        self.assertEqual(os.readlink(tool), str(pkg / "bin/tool"))
        self.assertIn("relink\t", self.journal.read_text())
        self.assert_cache_valid(gen)


class LifecycleRollbackTests(LifecycleBase):
    def test_multi_generation_rollback_links_and_no_stale_state(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a"})
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/b": "b"})
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/c": "c"})
        gen_a = self.make_gen("1" * 32 + "-gen-a", [pkg_a])
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg_a, pkg_b])
        gen_c = self.make_gen("3" * 32 + "-gen-c", [pkg_a, pkg_b, pkg_c])
        baseline = self.snapshot()

        self.run_engine(gen_a)
        self.assert_cache_valid(gen_a)
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assert_cache_valid(gen_b)
        self.run_engine(gen_c, "--upgrade-from", str(gen_b))
        self.assert_cache_valid(gen_c)
        for rel, pkg in (("bin/tool", pkg_a), ("bin/b", pkg_b),
                         ("bin/c", pkg_c)):
            target = self.prefix / rel
            self.assertTrue(target.is_symlink())
            self.assertEqual(os.readlink(target), str(pkg / rel))

        self.run_engine(rollback=True)
        self.assertEqual(self.snapshot(), baseline)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())
        self.assertFalse((self.cache / "index.bin").exists())
        self.assertEqual(list(self.base.glob("activation.tsv.*")), [])

    def test_package_upgrade_then_rollback_invalidates_cache(self):
        pkg_a1 = self.make_pkg("a" * 32 + "-p-a-1",
                               {"bin/tool": "v1", "bin/keep": "k"},
                               pkg_name="pa", version="1.0")
        pkg_a2 = self.make_pkg("a" * 32 + "-p-a-2",
                               {"bin/tool": "v2", "bin/keep": "k"},
                               pkg_name="pa", version="2.0")
        gen_a = self.make_gen("1" * 32 + "-gen-a", [pkg_a1])
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg_a2])
        baseline = self.snapshot()

        self.run_engine(gen_a)
        self.assert_cache_valid(gen_a)
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertEqual(os.readlink(self.prefix / "bin/keep"),
                         str(pkg_a2 / "bin/keep"))
        self.assert_cache_valid(gen_b)

        self.run_engine(rollback=True)
        self.assertEqual(self.snapshot(), baseline)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())
        self.assertFalse((self.cache / "index.bin").exists())
        # Re-activar A tras el rollback reconstruye una caché limpia.
        self.run_engine(gen_a)
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a1 / "bin/tool"))
        self.assert_cache_valid(gen_a)


class CacheInvalidationTests(LifecycleBase):
    def test_cache_invalidates_on_package_removal_and_replacement(self):
        pkg_a1 = self.make_pkg("a" * 32 + "-p-a-1",
                               {"bin/tool": "a1", "bin/keep": "k"},
                               pkg_name="pa", version="1.0")
        pkg_a2 = self.make_pkg("a" * 32 + "-p-a-2",
                               {"bin/tool": "a2", "bin/keep": "k"},
                               pkg_name="pa", version="2.0")
        pkg_old = self.make_pkg("o" * 32 + "-p-old", {"bin/old": "old"})
        pkg_new = self.make_pkg("n" * 32 + "-p-new", {"bin/new": "new"})
        pkg_c = self.make_pkg("c" * 32 + "-p-c", {"bin/c": "c"})
        gen_a = self.make_gen("1" * 32 + "-gen-a", [pkg_a1, pkg_old])
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg_a2, pkg_new])
        gen_c = self.make_gen("3" * 32 + "-gen-c", [pkg_a2, pkg_c])

        self.run_engine(gen_a)
        _meta_a, index_a = self.assert_cache_valid(gen_a)
        stale_a = ((self.cache / "meta.json").read_bytes(),
                   (self.cache / "index.bin").read_bytes())
        self.assertIn(str(pkg_old).encode(), index_a)

        # Reemplazo de paquete (mismo pkg/meta, otro store path) y retirada.
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertEqual(os.readlink(self.prefix / "bin/keep"),
                         str(pkg_a2 / "bin/keep"))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(pkg_new / "bin/new"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        meta_b, index_b = self.assert_cache_valid(gen_b)
        self.assertNotIn(str(pkg_old).encode(), index_b)
        self.assertNotIn("p-old", (self.cache / "meta.json").read_text())

        # Caché obsoleta de A restaurada antes de C: se rechaza y reconcilia.
        (self.cache / "meta.json").write_bytes(stale_a[0])
        (self.cache / "index.bin").write_bytes(stale_a[1])
        self.run_engine(gen_c, "--upgrade-from", str(gen_b))
        self.assertEqual(os.readlink(self.prefix / "bin/c"),
                         str(pkg_c / "bin/c"))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/new"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/old"))
        meta_c, index_c = self.assert_cache_valid(gen_c)
        self.assertNotIn(str(pkg_new).encode(), index_c)
        self.assertNotIn(str(pkg_old).encode(), index_c)
        self.assertEqual(meta_c["generation"], os.path.realpath(gen_c))
        self.assertNotEqual(meta_b["journal_sha256"],
                            meta_c["journal_sha256"])


class GcRootSemanticsTests(LifecycleBase):
    def test_cache_is_derived_metadata_and_old_removed_path_stays_gone(self):
        pkg_a = self.make_pkg("a" * 32 + "-p-a", {"bin/tool": "a"})
        pkg_old = self.make_pkg("o" * 32 + "-p-old", {"bin/old": "old"})
        pkg_new = self.make_pkg("n" * 32 + "-p-new", {"bin/new": "new"})
        gen_a = self.make_gen("1" * 32 + "-gen-a", [pkg_a, pkg_old])
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg_a, pkg_new])

        self.run_engine(gen_a)
        meta_a, index_a = self.assert_cache_valid(gen_a)
        # La caché es metadata derivada en ficheros regulares: no hay enlaces
        # simbólicos que Nix pueda usar como GC roots.
        self.assertNotIn(str(self.store), str(self.cache.resolve()))
        for p in self.cache.rglob("*"):
            self.assertFalse(p.is_symlink(), p)
            self.assertTrue(p.is_file(), p)
        self.assertIn(str(pkg_old).encode(), index_a)
        self.assertIn(str(pkg_old), json.dumps(meta_a))
        gcroots = self.prefix / "nix" / "var" / "nix" / "gcroots"
        if gcroots.exists():
            self.assertEqual([p for p in gcroots.rglob("*")
                              if p.is_symlink()], [])

        # Simula GC: la ruta vieja desaparece aunque la caché aún la mencione.
        shutil.rmtree(pkg_old)
        old_link = self.prefix / "bin/old"
        self.assertTrue(old_link.is_symlink())
        self.assertFalse(old_link.exists())

        # La activación de B reconcilia, retira el enlace roto y reconstruye.
        self.run_engine(gen_b, "--upgrade-from", str(gen_a))
        self.assertFalse(os.path.lexists(old_link))
        self.assertEqual(os.readlink(self.prefix / "bin/new"),
                         str(pkg_new / "bin/new"))
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a / "bin/tool"))
        self.assertFalse(pkg_old.exists())
        meta_b, index_b = self.assert_cache_valid(gen_b)
        self.assertNotIn(str(pkg_old).encode(), index_b)
        self.assertNotIn(str(pkg_old), json.dumps(meta_b))


class PackagingTests(LifecycleBase):
    def test_production_payload_matches_engine_and_required_helpers(self):
        mod = load_module("tools_payload_lifecycle", TOOLS_PAYLOAD)
        out = self.base / "payload"
        mod.build_payload(ROOT, out, "test-version", "aarch64")
        activate = out / "nix" / "bin" / "termux-nix-activate"
        self.assertEqual(
            activate.read_bytes(),
            (ROOT / "scripts" / "termux-nix-activate").read_bytes())
        self.assertEqual(activate.read_bytes(), ENGINE.read_bytes())
        self.assertEqual(stat.S_IMODE(activate.stat().st_mode), 0o755)

        required = set(ENTRYPOINTS)
        pattern = __import__("re").compile(
            r"\b(termux-nix-[A-Za-z0-9_.-]+\.py)\b")
        for name in list(required):
            text = (ROOT / "scripts" / name).read_text(errors="replace")
            required.update(pattern.findall(text))
        for helper in sorted(required):
            self.assertIn(helper, mod.PAYLOAD_BIN)
            dst = out / "nix" / "bin" / helper
            self.assertTrue(dst.is_file(), helper)
            self.assertEqual(dst.read_bytes(),
                             (ROOT / "scripts" / helper).read_bytes())
            self.assertTrue(os.access(dst, os.X_OK), helper)
        for name in mod.PAYLOAD_BIN:
            dst = out / "nix" / "bin" / name
            self.assertEqual(dst.read_bytes(),
                             (ROOT / "scripts" / name).read_bytes())
        meta = (out / "nix-support" / "termux-meta").read_text()
        self.assertIn("pkg=termux-nix\n", meta)
        self.assertIn("version=test-version\n", meta)
        self.assertIn("arch=aarch64\n", meta)

    def _sync_env(self):
        self.store = self.prefix / "nix" / "store"
        self.store.mkdir(parents=True, exist_ok=True)
        (self.prefix / "nix" / "etc").mkdir(parents=True, exist_ok=True)
        fake = self.prefix / "nix/var/nix/profiles/default/bin/nix-env"
        fake.parent.mkdir(parents=True, exist_ok=True)
        state = self.base / "profile.txt"
        fake.write_text(
            "#!/bin/sh\n"
            'case "$*" in\n'
            f"  *--out-path*) cat '{state}' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        return state

    def _sync(self, state, profile_paths):
        state.write_text("".join(f"{p}\n" for p in profile_paths))
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        env = dict(os.environ, PREFIX=str(self.prefix))
        return subprocess.run(
            ["bash", "-s"], input=src + "\nsync_own_tools\n",
            capture_output=True, text=True, env=env)

    def _build(self, mod, tag, version, mtime=None):
        out = self.store / f"{tag * 32}-termux-nix-{version}"
        mod.build_payload(ROOT, out, version, "aarch64")
        if mtime is not None:
            os.utime(out, (mtime, mtime))
        return out

    def test_sync_own_tools_copies_latest_engine_and_keeps_it(self):
        mod = load_module("tools_payload_sync", TOOLS_PAYLOAD)
        state = self._sync_env()
        old = self._build(mod, "1", "1.0", mtime=1000000000)
        new = self._build(mod, "2", "2.0", mtime=2000000000)
        live_engine = self.prefix / "nix/bin/termux-nix-activate"
        live_engine.parent.mkdir(parents=True, exist_ok=True)
        live_engine.write_text("STALE-LIVE-ENGINE\n")
        (self.prefix / "nix/bin/termux-nix-closure.py").write_text("STALE\n")

        for _ in range(2):
            proc = self._sync(state, [new])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                live_engine.read_bytes(),
                (ROOT / "scripts/termux-nix-activate").read_bytes())
            self.assertEqual(
                (self.prefix / "nix/bin/termux-nix-closure.py").read_bytes(),
                (ROOT / "scripts/termux-nix-closure.py").read_bytes())
            self.assertNotIn(str(old), proc.stderr)

    def test_sync_own_tools_prefers_newest_when_profile_lists_old_and_new(self):
        mod = load_module("tools_payload_sync_multi", TOOLS_PAYLOAD)
        state = self._sync_env()
        old = self._build(mod, "1", "1.0", mtime=1000000000)
        new = self._build(mod, "2", "2.0", mtime=2000000000)
        # Un perfil legado puede conservar una entrada termux-nix obsoleta
        # antes de la vigente; sync no debe quedarse con la primera.
        (old / "nix/bin/termux-nix-activate").write_text("OLD-ENGINE\n")
        (old / "nix-support" / "payload-sha256").unlink()
        proc = self._sync(state, [old, new])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        live = self.prefix / "nix/bin/termux-nix-activate"
        self.assertEqual(live.read_bytes(),
                         (new / "nix/bin/termux-nix-activate").read_bytes())
        self.assertNotEqual(live.read_text(), "OLD-ENGINE\n")


class ProtectedCollisionLifecycleTests(LifecycleBase):
    def test_protected_and_user_files_survive_upgrade_rollback(self):
        pkg_a1 = self.make_pkg(
            "a" * 32 + "-p-a1",
            {"bin/tool": "a1", "bin/protected": "PKG",
             "bin/user-keep": "PKG"},
            pkg_name="pa", version="1.0")
        pkg_a2 = self.make_pkg(
            "a" * 32 + "-p-a2",
            {"bin/tool": "a2", "bin/protected": "PKG2",
             "bin/user-keep": "PKG2"},
            pkg_name="pa", version="2.0")
        pkg_b = self.make_pkg("b" * 32 + "-p-b", {"bin/b": "b"})
        gen_a = self.make_gen("1" * 32 + "-gen-a", [pkg_a1])
        gen_b = self.make_gen("2" * 32 + "-gen-b", [pkg_a2, pkg_b])
        protected = self.prefix / "bin/protected"
        user_keep = self.prefix / "bin/user-keep"
        protected.write_text("USER-PROTECTED\n")
        user_keep.write_text("USER-FILE\n")

        base_args = ["--on-collision", "keep", "--protect", str(protected)]
        self.run_engine(gen_a, *base_args)
        self.assertEqual(protected.read_text(), "USER-PROTECTED\n")
        self.assertEqual(user_keep.read_text(), "USER-FILE\n")
        self.assertFalse(protected.is_symlink())
        self.assertFalse(user_keep.is_symlink())
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a1 / "bin/tool"))
        meta_a = self.meta()
        self.assertIn(str(protected), meta_a["protected"])
        self.assertIn("collision\t", self.journal.read_text())
        self.assertTrue(meta_a["noop_safe"])

        # Un cambio en la ruta protegida invalida la caché y se conserva.
        protected.write_text("USER-PROTECTED-2\n")
        self.run_engine(gen_b, "--upgrade-from", str(gen_a), *base_args)
        self.assertEqual(protected.read_text(), "USER-PROTECTED-2\n")
        self.assertEqual(user_keep.read_text(), "USER-FILE\n")
        self.assertEqual(os.readlink(self.prefix / "bin/tool"),
                         str(pkg_a2 / "bin/tool"))
        self.assertEqual(os.readlink(self.prefix / "bin/b"),
                         str(pkg_b / "bin/b"))
        meta_b = self.meta()
        self.assertNotEqual(
            meta_a["protected_sig"][str(protected)],
            meta_b["protected_sig"][str(protected)])

        # Rollback no pisa ficheros del usuario ni deja journal/caché.
        self.run_engine(rollback=True)
        self.assertEqual(protected.read_text(), "USER-PROTECTED-2\n")
        self.assertEqual(user_keep.read_text(), "USER-FILE\n")
        self.assertFalse(protected.is_symlink())
        self.assertFalse(user_keep.is_symlink())
        self.assertFalse(os.path.lexists(self.prefix / "bin/tool"))
        self.assertFalse(os.path.lexists(self.prefix / "bin/b"))
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.cache / "meta.json").exists())


if __name__ == "__main__":
    unittest.main()
