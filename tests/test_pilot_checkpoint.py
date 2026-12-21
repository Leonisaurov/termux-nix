#!/usr/bin/env python3
"""Tests del checkpoint persistente por fuente+arch (pilot-checkpoint.py)."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pilot-checkpoint.py"
STORE = "/data/data/com.termux/files/usr/nix/store"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gf = _load("gen_flake_pilot_ckpt_test", "gen-flake.py")


def pkg(name, deps=()):
    return {
        "pname": name, "version": "1.0", "arch": "x86_64",
        "system": "x86_64-android",
        "url": f"https://example.invalid/{name}.deb",
        "sha256": "a" * 64, "depends": list(deps),
        "description": "", "homepage": "",
    }


class PilotCheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.manifest = {"alpha": pkg("alpha"), "beta": pkg("beta", ["alpha"])}
        self.manifest_path = self.dir / "packages.json"
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.drvs = gf.reconstruct(self.manifest, "x86_64-android")
        self.out = self.dir / "ckpt"
        self.plan_path = self.dir / "plan.json"
        self.write_plan()

    def write_plan(self, **overrides):
        plan = {
            "schema": 1, "source": "termux-x11", "arch": "x86_64",
            "abi": "bionic", "index_sha256": "a" * 64, "snapshot": "b" * 64,
        }
        plan.update(overrides)
        self.plan_path.write_text(json.dumps(plan))
        return plan

    def write_inventory(self, names=("alpha", "beta"), mutate=None):
        paths = {}
        for name in names:
            out = self.drvs[name]["out_path"]
            h = out.rsplit("/", 1)[-1].split("-", 1)[0]
            paths[h] = {"storePath": out, "narHash": "sha256:" + "c" * 52}
        if mutate:
            mutate(paths)
        inv = {"schema": 1, "arch": "x86_64", "paths": paths}
        p = self.dir / "inventory.json"
        p.write_text(json.dumps(inv))
        return p

    def seed(self, *extra, inventory=None, plan=None):
        cmd = ["python3", str(SCRIPT), "seed",
               "--plan", str(plan or self.plan_path),
               "--manifest", str(self.manifest_path),
               "--arch", "x86_64", "--converter-rev", "rev1",
               "--recipe-version", "1",
               "--out-dir", str(self.out), *extra]
        if inventory:
            cmd += ["--inventory", str(inventory)]
        return subprocess.run(cmd, capture_output=True, text=True)

    def done_lines(self):
        p = self.out / "catalog-done-x86_64.tsv"
        return p.read_text().splitlines() if p.exists() else []

    def state(self):
        return json.loads((self.out / "catalog-state-x86_64.json").read_text())

    def test_seed_desde_inventario_firmado(self):
        inv = self.write_inventory()
        proc = self.seed(inventory=inv)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["seeded_from_inventory"], 2)
        self.assertEqual(summary["manifest_packages"], 2)
        self.assertEqual(summary["pending_estimate"], 0)
        rows = {l.split("\t")[0]: l.split("\t") for l in self.done_lines()}
        self.assertEqual(rows["alpha"][1], self.drvs["alpha"]["out_path"])
        # 9 columnas con receta y abi.
        self.assertEqual(len(rows["alpha"]), 9)
        self.assertEqual(rows["alpha"][5], "rev1")
        self.assertEqual(rows["alpha"][7], "1")
        self.assertEqual(rows["alpha"][8], "bionic")
        self.assertIn(self.drvs["alpha"]["out_path"], rows["beta"][6])
        st = self.state()
        self.assertEqual(st["format"], 3)
        self.assertEqual(st["source"], "termux-x11")
        self.assertEqual(st["arch"], "x86_64")
        self.assertEqual(st["abi"], "bionic")
        self.assertEqual(st["recipe_version"], "1")
        self.assertEqual(st["upstream_index_sha256"], "a" * 64)
        self.assertEqual(st["snapshot"], "b" * 64)
        self.assertEqual(len(st["manifest_sha256"]), 64)

    def test_path_del_inventario_que_no_coincide_no_se_marca(self):
        def drop_alpha(paths):
            for k, v in list(paths.items()):
                if v["storePath"] == self.drvs["alpha"]["out_path"]:
                    v["storePath"] = STORE + "/" + "0" * 32 + "-termux-otro-1.0-x86_64"
        inv = self.write_inventory(mutate=drop_alpha)
        proc = self.seed(inventory=inv)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        rows = {l.split("\t")[0] for l in self.done_lines()}
        self.assertEqual(rows, {"beta"})

    def test_previo_respaldado_se_conserva_y_no_respaldado_se_descarta(self):
        inv = self.write_inventory(names=("alpha",))
        prev = self.dir / "prev.tsv"
        prev.write_text(
            f"alpha\t{self.drvs['alpha']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n"
            f"beta\t{self.drvs['beta']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n")
        proc = self.seed("--prev-done", str(prev), inventory=inv)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["kept_from_prev"], 1)
        self.assertEqual(summary["dropped_prev"], 1)
        rows = {l.split("\t")[0] for l in self.done_lines()}
        # beta no está en el inventario firmado: se descarta y se reconstruye.
        self.assertEqual(rows, {"alpha"})

    def write_upstream(self, names=("beta",)):
        paths = {}
        for name in names:
            out = self.drvs[name]["out_path"]
            h = out.rsplit("/", 1)[-1].split("-", 1)[0]
            paths[h] = {"storePath": out, "narHash": "sha256:" + "d" * 52}
        p = self.dir / "inventory-main.json"
        p.write_text(json.dumps({"schema": 1, "arch": "x86_64", "paths": paths}))
        return p

    def test_dep_de_main_respaldada_por_inventario_upstream(self):
        # La fuente solo posee alpha; beta (dep de main) no está en su
        # inventario pero sí en el de main. El checkpoint previo conserva
        # ambas y el seed desde inventarios también siembra beta.
        src = self.write_inventory(names=("alpha",))
        up = self.write_upstream(names=("beta",))
        prev = self.dir / "prev.tsv"
        prev.write_text(
            f"alpha\t{self.drvs['alpha']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n"
            f"beta\t{self.drvs['beta']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n")
        proc = self.seed("--prev-done", str(prev),
                         "--upstream-inventory", str(up), inventory=src)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["kept_from_prev"], 2)
        self.assertEqual(summary["dropped_prev"], 0)
        rows = {l.split("\t")[0] for l in self.done_lines()}
        self.assertEqual(rows, {"alpha", "beta"})
        # Sin previo, el seed siembra alpha de la fuente y beta de main.
        out2 = self.dir / "ckpt2"
        proc = subprocess.run([
            "python3", str(SCRIPT), "seed",
            "--plan", str(self.plan_path), "--manifest", str(self.manifest_path),
            "--arch", "x86_64", "--converter-rev", "rev1",
            "--recipe-version", "1", "--inventory", str(src),
            "--upstream-inventory", str(up), "--out-dir", str(out2)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["seeded_from_inventory"], 2)
        rows = {l.split("\t")[0]
                for l in (out2 / "catalog-done-x86_64.tsv").read_text().splitlines()}
        self.assertEqual(rows, {"alpha", "beta"})

    def test_multiples_inventarios_upstream_respaldan_deps_cruzadas(self):
        src = self.write_inventory(names=("alpha",))
        up = self.write_upstream(names=("beta",))
        cross = self.dir / "inventory-cross.json"
        out = self.drvs["alpha"]["out_path"]
        # El inventario cruzado respalda alpha (p. ej. dep de otra fuente);
        # sin la fuente propia, solo el cruzado debe sembrar alpha.
        cross.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "paths": {out.rsplit("/", 1)[-1].split("-", 1)[0]:
                      {"storePath": out, "narHash": "sha256:" + "e" * 52}},
        }))
        proc = self.seed("--upstream-inventory", str(up),
                         "--upstream-inventory", str(cross), inventory=src)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["seeded_from_inventory"], 2)
        self.assertEqual(summary["upstream_inventories"], 2)
        rows = {l.split("\t")[0] for l in self.done_lines()}
        self.assertEqual(rows, {"alpha", "beta"})
        # Un checkpoint previo con beta se conserva con el segundo inventario.
        out2 = self.dir / "ckpt3"
        prev = self.dir / "prev-cross.tsv"
        prev.write_text(
            f"beta\t{self.drvs['beta']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n")
        proc = subprocess.run([
            "python3", str(SCRIPT), "seed",
            "--plan", str(self.plan_path), "--manifest", str(self.manifest_path),
            "--arch", "x86_64", "--converter-rev", "rev1",
            "--recipe-version", "1", "--prev-done", str(prev),
            "--upstream-inventory", str(up), "--upstream-inventory", str(cross),
            "--out-dir", str(out2)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["kept_from_prev"], 1)

    def test_inventario_upstream_de_otra_arch_falla_cerrado(self):
        up = self.dir / "inventory-bad-arch.json"
        up.write_text(json.dumps({"schema": 1, "arch": "aarch64", "paths": {
            "a" * 32: {"storePath": f"{STORE}/{'a'*32}-x"}}}))
        proc = self.seed("--upstream-inventory", str(up))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("arquitectura", proc.stderr)

    def test_upstream_no_respalda_path_con_otro_hash(self):
        src = self.write_inventory(names=("alpha",))
        up = self.write_upstream(names=("beta",))
        data = json.loads(up.read_text())
        data["paths"] = {k: v for k, v in data["paths"].items()
                         if v["storePath"] != self.drvs["beta"]["out_path"]}
        data["paths"]["0" * 32] = {"storePath":
                                   self.drvs["beta"]["out_path"]}
        up.write_text(json.dumps(data))
        proc = self.seed("--upstream-inventory", str(up), inventory=src)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        rows = {l.split("\t")[0] for l in self.done_lines()}
        self.assertEqual(rows, {"alpha"})

    def test_previo_con_store_path_de_otro_plan_se_descarta(self):
        old = f"{STORE}/{'0' * 32}-termux-alpha-1.0-x86_64"
        inv = self.dir / "inventory-old.json"
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "paths": {"0" * 32: {"storePath": old,
                                 "narHash": "sha256:" + "c" * 52}}}))
        prev = self.dir / "prev.tsv"
        prev.write_text(
            f"alpha\t{old}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n")
        proc = self.seed("--prev-done", str(prev), inventory=inv)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["kept_from_prev"], 0)
        self.assertEqual(summary["dropped_prev"], 1)
        self.assertEqual(self.done_lines(), [])

    def test_fallidos_previos_se_conservan_si_siguen_pendientes(self):
        inv = self.write_inventory(names=("alpha",))
        prevf = self.dir / "prev-failed.tsv"
        prevf.write_text("beta\t2026-01-01T00:00:00Z\tx86_64\n"
                         "otro\t2026-01-01T00:00:00Z\tx86_64\n")
        proc = self.seed("--prev-failed", str(prevf), inventory=inv)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["failed_kept"], 1)
        self.assertEqual(summary["pending_estimate"], 0)
        failed = (self.out / "catalog-failed-x86_64.tsv").read_text().splitlines()
        self.assertEqual(failed, ["beta\t2026-01-01T00:00:00Z\tx86_64\ttransient:legacy\t1\t\t"])

    def test_estado_previo_de_otra_fuente_falla_cerrado(self):
        prev = self.dir / "prev-state.json"
        prev.write_text(json.dumps({"format": 3, "source": "termux-root",
                                    "arch": "x86_64"}))
        proc = self.seed("--prev-state", str(prev))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("fuente", proc.stderr)

    def test_estado_previo_de_otra_arch_falla_cerrado(self):
        prev = self.dir / "prev-state.json"
        prev.write_text(json.dumps({"format": 3, "source": "termux-x11",
                                    "arch": "aarch64"}))
        proc = self.seed("--prev-state", str(prev))
        self.assertNotEqual(proc.returncode, 0)

    def test_cambio_de_abi_invalida_previo(self):
        prevd = self.dir / "prev.tsv"
        prevd.write_text(
            f"alpha\t{self.drvs['alpha']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tglibc\n")
        prevs = self.dir / "prev-state.json"
        prevs.write_text(json.dumps({"format": 3, "source": "termux-x11",
                                     "arch": "x86_64", "abi": "glibc",
                                     "recipe_version": "1"}))
        proc = self.seed("--prev-done", str(prevd), "--prev-state", str(prevs))
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertFalse(summary["reuse_prev"])
        self.assertEqual(summary["kept_from_prev"], 0)
        self.assertEqual(self.done_lines(), [])

    def test_cambio_de_receta_invalida_previo(self):
        prevd = self.dir / "prev.tsv"
        prevd.write_text(
            f"alpha\t{self.drvs['alpha']['out_path']}\tx86_64\t1.0\t{'a'*64}\trev1\t\t1\tbionic\n")
        prevs = self.dir / "prev-state.json"
        prevs.write_text(json.dumps({"format": 3, "source": "termux-x11",
                                     "arch": "x86_64", "abi": "bionic",
                                     "recipe_version": "2"}))
        proc = self.seed("--prev-done", str(prevd), "--prev-state", str(prevs))
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertEqual(self.done_lines(), [])

    def test_plan_sin_index_o_snapshot_falla_cerrado(self):
        inv = self.write_inventory()
        self.write_plan(index_sha256="no-es-sha")
        proc = self.seed(inventory=inv)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("index_sha256", proc.stderr)

    def test_plan_de_otra_arch_falla_cerrado(self):
        inv = self.write_inventory()
        self.write_plan(arch="aarch64")
        proc = self.seed(inventory=inv)
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
