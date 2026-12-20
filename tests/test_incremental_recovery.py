#!/usr/bin/env python3
"""Recuperación e incrementalidad de punta a punta sin Nix.

Simula un piloto glibc con cierre de dos paquetes (gself -> guser):
  1. lote interrumpido con solo gself construido y publicado;
  2. reanudación: seed del checkpoint firmado + inventario previo, dry-run
     del siguiente lote solo propone guser y export-catalog acumula ambos;
  3. segunda ejecución sin cambios: ningún paquete pendiente;
  4. Pages fail-closed: catálogo validado con NAR local (histórico) y NAR
     remoto de shard; si falta un NAR, la validación falla.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = "/data/data/com.termux/files/usr/nix/store"
CONFIG = ROOT / "sources" / "repos.json"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rp = _load("repo_pilot_recovery", ROOT / "scripts" / "repo-pilot.py")
mc = _load("multirepo_catalog_recovery", ROOT / "scripts" / "multirepo-catalog.py")
gf = _load("gen_flake_recovery", ROOT / "scripts" / "gen-flake.py")
_fixture = _load("test_multirepo_catalog_mod2",
                 ROOT / "tests" / "test_multirepo_catalog.py")


def run(cmd, **kw):
    proc = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if proc.returncode != 0:
        raise AssertionError(f"falló {cmd}:\\n{proc.stdout}\\n{proc.stderr}")
    return proc


def hash_of(store_path: str) -> str:
    return store_path.rsplit("/", 1)[-1].split("-", 1)[0]


def narinfo_text(store_path: str, url: str, refs: list[str]) -> str:
    return "\n".join([
        f"StorePath: {store_path}",
        f"URL: {url}",
        "Compression: xz",
        f"FileHash: sha256:{'a' * 52}",
        "FileSize: 10",
        f"NarHash: sha256:{'b' * 52}",
        "NarSize: 20",
        "References: " + " ".join(refs),
        "Sig: termux-catalog:sig",
    ]) + "\n"


class IncrementalRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sources = _fixture.build_fixture(self.root)
        self.cat = self.root / "catalog"
        mc.build_catalog(CONFIG, self.sources, "x86_64",
                         _fixture.ALL_FIXTURE_SOURCES, self.cat,
                         include_disabled=True)
        self.pilots = self.root / "pilots.json"
        self.pilots.write_text(json.dumps({
            "schema": 1,
            "gates": {"glibc": {"source": "termux-glibc",
                                "seeds": ["guser"], "privileged": False}},
        }))
        self.plan = rp.build_plan(CONFIG, self.pilots, self.cat, "glibc",
                                  "x86_64")
        self.plan_path = self.root / "plan.json"
        self.plan_path.write_text(json.dumps(self.plan))
        self.assertEqual([c["name"] for c in self.plan["closure"]],
                         ["gself", "guser"])
        self.manifest_dir = self.root / "manifest"
        rp.build_manifest(self.cat, self.plan_path, self.manifest_dir)
        self.manifest_path = self.manifest_dir / "packages.json"
        self.drvs = gf.reconstruct(json.loads(self.manifest_path.read_text()),
                                   "x86_64-android")
        self.out = self.root / "out"
        self.conv = run([sys.executable,
                         str(ROOT / "scripts" / "termux-apt-to-nix.py"),
                         "--semantics-rev"]).stdout.strip()

    def seed(self, inv=None, prev_done=None, prev_state=None, prev_failed=None):
        cmd = [sys.executable, str(ROOT / "scripts" / "pilot-checkpoint.py"),
               "seed", "--plan", str(self.plan_path),
               "--manifest", str(self.manifest_path),
               "--arch", "x86_64", "--converter-rev", self.conv,
               "--recipe-version", "1", "--out-dir", str(self.out)]
        if inv:
            cmd += ["--inventory", str(inv)]
        if prev_done:
            cmd += ["--prev-done", str(prev_done)]
        if prev_state:
            cmd += ["--prev-state", str(prev_state)]
        if prev_failed:
            cmd += ["--prev-failed", str(prev_failed)]
        return json.loads(run(cmd).stdout)

    def record(self, names):
        realised = self.root / "realised.tsv"
        realised.write_text("".join(
            f"{n}\t{self.drvs[n]['out_path']}\n" for n in names))
        run([sys.executable, str(ROOT / "scripts" / "catalog-checkpoint.py"),
             "record", "--packages-json", str(self.manifest_path),
             "--done-file", str(self.out / "catalog-done-x86_64.tsv"),
             "--arch", "x86_64", "--converter-rev", self.conv,
             "--recipe-version", "1", "--abi", "bionic",
             "--realised", str(realised)])

    def dry_run_batch(self):
        proc = run(["bash", str(ROOT / "scripts" / "build-catalog.sh"),
                    "--dry-run", "--arch", "x86_64",
                    "--manifest-dir", str(self.manifest_dir),
                    "--out-dir", str(self.out),
                    "--done-file", str(self.out / "catalog-done-x86_64.tsv"),
                    "--state-file", str(self.out / "catalog-state-x86_64.json"),
                    "--failed-file", str(self.out / "catalog-failed-x86_64.tsv"),
                    "--max-packages", "10", "--abi", "bionic"])
        return [line.split("=", 1)[1] for line in proc.stdout.splitlines()
                if line.startswith("BATCH_PACKAGE=")]

    def make_narinfo(self, name, url, refs=()):
        out_path = self.drvs[name]["out_path"]
        return hash_of(out_path), narinfo_text(
            out_path, url, [self.drvs[r]["out_path"].rsplit("/", 1)[-1]
                            for r in refs])

    def make_inventory(self, entries, filename="inventory.json"):
        idx = self.root / f"idx-{filename}"
        if idx.exists():
            for p in idx.iterdir():
                p.unlink()
        idx.mkdir(parents=True, exist_ok=True)
        for h, text in entries:
            (idx / f"{h}.narinfo").write_text(text)
        inv = self.root / filename
        run([sys.executable, str(ROOT / "scripts" / "cache-inventory.py"),
             "build", "--index-dir", str(idx), "--arch", "x86_64",
             "--out", str(inv)])
        return inv

    def test_ciclo_incremental_y_reanudacion(self):
        # 1) Primer run: se construye solo gself (lote interrumpido/parcial).
        self.seed()
        self.record(["gself"])
        # gself publicado: narinfo local + NAR dentro del repo-cache simulado.
        h_self, text_self = self.make_narinfo(
            "gself", f"nar/gself.nar.xz")
        inv1 = self.make_inventory([(h_self, text_self)], "inventory-1.json")
        # Snapshot del estado previo antes de la reanudación.
        prev_done = self.root / "prev-done.tsv"
        prev_done.write_text((self.out / "catalog-done-x86_64.tsv").read_text())
        prev_state = self.root / "prev-state.json"
        prev_state.write_text((self.out / "catalog-state-x86_64.json").read_text())

        # 2) Reanudación: seed conserva gself respaldado y dry-run solo
        #    propone guser (dependencia primero, ya cumplida).
        summary = self.seed(inv=inv1, prev_done=prev_done, prev_state=prev_state)
        self.assertEqual(summary["kept_from_prev"], 1)
        # gself ya estaba en el checkpoint previo (respaldado por inventario);
        # el inventario solo sembraría lo que no venga en prev-done.
        self.assertEqual(summary["seeded_from_inventory"], 0)
        self.assertEqual(summary["pending_estimate"], 1)
        self.assertEqual(self.dry_run_batch(), ["guser"])
        self.record(["guser"])
        catalog = self.root / "catalog-glibc.tsv"
        res = rp.export_catalog(self.plan_path,
                                self.out / "catalog-done-x86_64.tsv",
                                catalog, self.manifest_path,
                                inventory_path=inv1)
        self.assertEqual(res["names"], ["gself", "guser"])
        self.assertEqual(res["pending"], 0)
        self.assertEqual(len(catalog.read_text().splitlines()), 2)

        # 3) Segunda ejecución sin cambios: nada pendiente, nada que construir.
        h_user, text_user = self.make_narinfo(
            "guser",
            "https://github.com/Leonisaurov/termux-nix/releases/download/"
            f"nar-pilot-glibc-x86_64-1/guser.nar.xz",
            refs=["gself"])
        inv2 = self.make_inventory([(h_self, text_self), (h_user, text_user)],
                                   "inventory-2.json")
        prev_done2 = self.root / "prev-done2.tsv"
        prev_done2.write_text((self.out / "catalog-done-x86_64.tsv").read_text())
        summary2 = self.seed(inv=inv2, prev_done=prev_done2,
                             prev_state=prev_state)
        self.assertEqual(summary2["kept_from_prev"], 2)
        self.assertEqual(summary2["pending_estimate"], 0)
        self.assertEqual(self.dry_run_batch(), [])

        # 4) Pages fail-closed: NAR local (gself, repo-cache histórico) +
        #    NAR remoto de shard (guser). Sin el asset remoto, falla.
        pages = self.root / "pages-stage"
        (pages / "nar").mkdir(parents=True)
        (pages / "nix-cache-info").write_text(
            f"StoreDir: {STORE}\nWantMassQuery: 1\nPriority: 30\n")
        (pages / f"{h_self}.narinfo").write_text(text_self)
        (pages / f"{h_user}.narinfo").write_text(text_user)
        (pages / "nar" / "gself.nar.xz").write_bytes(b"nar-gself")
        pages_catalog = self.root / "pages-catalog.tsv"
        pages_catalog.write_text(
            f"gself\t{self.plan['closure'][0]['version']}\t"
            f"{self.drvs['gself']['out_path']}\n"
            f"guser\t{self.plan['closure'][1]['version']}\t"
            f"{self.drvs['guser']['out_path']}\n")
        assets = self.root / "assets.json"
        assets.write_text(json.dumps(
            {"nar-pilot-glibc-x86_64-1": ["guser.nar.xz"]}))
        ok = run([sys.executable, str(ROOT / "scripts" / "validate-pages-cache.py"),
                  "--dest", str(pages), "--catalog", str(pages_catalog),
                  "--repo", "Leonisaurov/termux-nix",
                  "--asset-cache", str(self.root / "assets-cache"),
                  "--assets-file", str(assets)])
        res_pages = json.loads(ok.stdout)
        self.assertEqual(res_pages["rows"], 2)
        self.assertEqual(res_pages["remote_urls"], 1)
        self.assertEqual(res_pages["closure_paths"], 2)

        # NAR remoto ausente: el catálogo no puede publicarse.
        assets.write_text(json.dumps(
            {"nar-pilot-glibc-x86_64-1": []}))
        bad = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "validate-pages-cache.py"),
             "--dest", str(pages), "--catalog", str(pages_catalog),
             "--repo", "Leonisaurov/termux-nix",
             "--asset-cache", str(self.root / "assets-cache"),
             "--assets-file", str(assets)],
            capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("NAR remoto ausente", bad.stderr)


if __name__ == "__main__":
    unittest.main()
