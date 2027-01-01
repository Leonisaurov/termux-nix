#!/usr/bin/env python3
"""Tests de pilots multirrepo y exportación de catalog-<arch>.tsv (Fase D)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "sources" / "repos.json"
PREFIX = "/data/data/com.termux/files/usr/nix/store"


def _load(name, filename, base=ROOT / "scripts"):
    spec = importlib.util.spec_from_file_location(name, base / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rp = _load("repo_pilot", "repo-pilot.py")
mc = _load("multirepo_catalog", "multirepo-catalog.py")
_fixture = _load("test_multirepo_catalog_mod", "test_multirepo_catalog.py",
                 ROOT / "tests")


class PilotTests(unittest.TestCase):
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

    def write_pilots(self, gates):
        self.pilots.write_text(json.dumps({"schema": 1, "gates": gates}))

    def test_plan_x11_resuelve_cierre_y_deps_main(self):
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["xapp"], "privileged": False}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        self.assertEqual(plan["source"], "termux-x11")
        self.assertEqual(plan["abi"], "bionic")
        self.assertEqual([c["name"] for c in plan["closure"]], ["xapp"])
        self.assertEqual([m["name"] for m in plan["main_deps"]],
                         ["hello", "libfoo"])
        self.assertEqual(plan["counts"],
                         {"seeds": 1, "repo_packages": 1, "main_deps": 2,
                          "repo_deps": 0, "excluded": 0})
        self.assertEqual(plan["repo_deps"], [])
        self.assertEqual(plan["cross_sources"], [])
        repo = json.loads((self.cat / "repos" / "termux-x11" / "repo.json")
                          .read_text())
        self.assertEqual(plan["snapshot"], repo["snapshot"])
        self.assertEqual(plan["index_sha256"],
                         repo["source"]["index_sha256"])

    def test_plan_glibc_incluye_dependencia_del_mismo_repo(self):
        self.write_pilots({"glibc": {"source": "termux-glibc",
                                     "seeds": ["guser"]}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "glibc", "x86_64")
        self.assertEqual([c["name"] for c in plan["closure"]],
                         ["gself", "guser"])
        self.assertEqual(plan["main_deps"], [])

    def test_plan_falla_cerrado_semilla_ausente_y_broken(self):
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["no-existe"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        self.assertIn("no está en la fuente", str(ctx.exception))
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["x-version-violation"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        self.assertIn("broken", str(ctx.exception))

    def test_plan_rechaza_fuente_sync_false_host_linux_y_arq(self):
        self.write_pilots({"p": {"source": "termux-pacman-main",
                                 "seeds": ["x"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "p", "x86_64")
        self.assertIn("sync=false", str(ctx.exception))
        self.write_pilots({"c": {"source": "termux-pacman-cgct",
                                 "seeds": ["x"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "c", "x86_64")
        self.assertIn("usable_on_device=false", str(ctx.exception))
        self.write_pilots({"m": {"source": "termux-main", "seeds": ["hello"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "m", "x86_64")
        self.assertIn("termux-main", str(ctx.exception))
        # aarch64 no está en el catálogo x86_64 convertido.
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["xapp"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "aarch64")
        self.assertIn("arquitectura", str(ctx.exception))

    def test_plan_rechaza_catalogo_con_lista_agregada(self):
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["xapp"]}})
        cat_path = self.cat / "catalog.json"
        doc = json.loads(cat_path.read_text())
        doc["packages"] = ["xapp"]
        cat_path.write_text(json.dumps(doc))
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        self.assertIn("no es agregado", str(ctx.exception))

    def _plan_for_export(self):
        self.write_pilots({"x11": {"source": "termux-x11",
                                   "seeds": ["xapp"]}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        plan_path = self.root / "plan.json"
        plan_path.write_text(json.dumps(plan))
        return plan, plan_path

    def test_manifest_combina_cierre_y_main_deps_transitivas(self):
        plan, plan_path = self._plan_for_export()
        out = self.root / "manifest"
        rep = rp.build_manifest(self.cat, plan_path, out)
        self.assertEqual(rep["closure"], 1)
        self.assertEqual(rep["main_deps"], 2)
        self.assertGreaterEqual(rep["total"], 3)
        self.assertEqual(rep["recipe_version"], 1)
        manifest = json.loads((out / "packages.json").read_text())
        self.assertIn("xapp", manifest)
        self.assertIn("hello", manifest)
        self.assertIn("libfoo", manifest)
        self.assertTrue((out / "default.nix").is_file())
        for pkg in manifest.values():
            for dep in pkg.get("depends", []):
                self.assertIn(dep, manifest)

    def test_manifest_v4_mixto_requiere_toolchain_y_la_emite(self):
        plan, plan_path = self._plan_for_export()
        manifest_x86 = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
        tc = json.loads(manifest_x86.read_text())
        x11_path = self.cat / "repos/termux-x11/packages.json"
        tgt = json.loads(x11_path.read_text())
        tgt["xapp"].update({
            "recipe_version": 4,
            "toolchainId": tc["toolchainId"],
            "toolchainDigest": tc["toolchainDigest"],
        })
        x11_path.write_text(json.dumps(tgt))
        with self.assertRaises(rp.PilotError):
            rp.build_manifest(self.cat, plan_path, self.root / "manifest-notc")
        out = self.root / "manifest-v4"
        rep = rp.build_manifest(
            self.cat, plan_path, out, toolchain_manifest=manifest_x86)
        self.assertEqual(rep["recipe_versions"], [1, 4])
        self.assertEqual(rep["toolchainId"], tc["toolchainId"])
        self.assertEqual(rep["toolchainDigest"], tc["toolchainDigest"])
        self.assertEqual(
            json.loads((out / "recipe-v4-toolchain.json").read_text()), tc)
        default_nix = (out / "default.nix").read_text()
        self.assertIn("importDebV4", default_nix)
        self.assertIn(tc["toolchainDigest"], default_nix)
        manifest = json.loads((out / "packages.json").read_text())
        self.assertEqual(manifest["xapp"]["recipe_version"], 4)
        self.assertEqual(manifest["hello"].get("recipe_version"), 1)

    def test_manifest_falla_cerrado_plan_derivado(self):
        plan, plan_path = self._plan_for_export()
        plan["closure"][0]["sha256"] = "0" * 64
        plan_path.write_text(json.dumps(plan))
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_manifest(self.cat, plan_path, self.root / "manifest")
        self.assertIn("índice derivó", str(ctx.exception))

    def test_manifest_califica_colision_y_reescribe_depends_qualified(self):
        # Colisión real: paquete de la fuente con el mismo nombre que
        # termux-main pero distinta versión/sha256. La fuente conserva la
        # clave simple y main viaja como termux-main/<nombre>; xapp (que
        # depende calificado de termux-main/hello) se reescribe a la clave
        # calificada sin cambiar pname/versión/sha256.
        plan, plan_path = self._plan_for_export()
        x11_path = self.cat / "repos/termux-x11/packages.json"
        tgt = json.loads(x11_path.read_text())
        main = json.loads((self.cat / "repos/termux-main/packages.json").read_text())
        clash = dict(main["hello"])
        clash["version"] = "9.9"
        clash["sha256"] = "f" * 64
        tgt["hello"] = clash
        x11_path.write_text(json.dumps(tgt))
        plan["closure"].append({"qualified": "termux-x11/hello",
                                "name": "hello", "version": "9.9",
                                "url": clash["url"], "sha256": "f" * 64,
                                "abi": clash.get("abi", "bionic"),
                                "depends_qualified": [], "identity": {}})
        plan_path.write_text(json.dumps(plan))
        out = self.root / "manifest-collision"
        rep = rp.build_manifest(self.cat, plan_path, out)
        self.assertEqual(rep["collisions"], ["hello"])
        self.assertEqual(rep["closure"], 2)
        manifest = json.loads((out / "packages.json").read_text())
        self.assertEqual(manifest["hello"]["version"], "9.9")
        self.assertEqual(manifest["termux-main/hello"]["version"],
                         main["hello"]["version"])
        self.assertEqual(manifest["xapp"]["depends"],
                         ["libfoo", "termux-main/hello"])
        for pkg in manifest.values():
            for dep in pkg.get("depends", []):
                self.assertIn(dep, manifest)
        # La identidad reconstruida no cambia: pname/versión mandan.
        gen = rp._load_gen_flake()
        drvs = gen.reconstruct(manifest, "x86_64-android")
        self.assertEqual(drvs["hello"]["name"],
                         "termux-hello-9.9-x86_64")
        self.assertEqual(drvs["termux-main/hello"]["name"],
                         "termux-hello-"
                         + main["hello"]["version"].replace(":", "_")
                         + "-x86_64")

    def test_manifest_falla_cerrado_colision_sin_depends_qualified(self):
        plan, plan_path = self._plan_for_export()
        x11_path = self.cat / "repos/termux-x11/packages.json"
        tgt = json.loads(x11_path.read_text())
        main = json.loads((self.cat / "repos/termux-main/packages.json").read_text())
        clash = dict(main["hello"])
        clash["version"] = "9.9"
        clash["sha256"] = "f" * 64
        tgt["hello"] = clash
        x11_path.write_text(json.dumps(tgt))
        plan["closure"].append({"qualified": "termux-x11/hello",
                                "name": "hello", "version": "9.9",
                                "url": clash["url"], "sha256": "f" * 64,
                                "abi": clash.get("abi", "bionic"),
                                "depends_qualified": [], "identity": {}})
        plan_path.write_text(json.dumps(plan))
        # Quitar depends_qualified de xapp: la dependencia hello sería ambigua.
        xapp = dict(tgt["xapp"])
        xapp.pop("depends_qualified", None)
        tgt["xapp"] = xapp
        x11_path.write_text(json.dumps(tgt))
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_manifest(self.cat, plan_path, self.root / "manifest-bad")
        self.assertIn("sin depends_qualified", str(ctx.exception))

    def test_paths_extrae_cierre_y_rechaza_faltantes(self):
        plan, plan_path = self._plan_for_export()
        ver = plan["closure"][0]["version"]
        store = f"{PREFIX}/" + "b" * 32 + f"-termux-xapp-{ver}-x86_64"
        done = self.root / "done.tsv"
        done.write_text(
            f"xapp\t{store}\tx86_64\t{ver}\tsha\tconv\t\n"
            f"otro\t{PREFIX}/" + "c" * 32 + f"-termux-otro-1-x86_64\tx86_64\t1\tsha\tconv\t\n")
        out = self.root / "paths.tsv"
        res = rp.extract_paths(plan_path, done, out)
        self.assertEqual(res["rows"], 1)
        self.assertEqual(out.read_text(), f"xapp\t{ver}\t{store}\n")
        done.write_text("")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.extract_paths(plan_path, done, out)
        self.assertIn("faltan paths construidos", str(ctx.exception))

    def test_export_tsv_feliz_y_verificacion_fisica(self):
        plan, plan_path = self._plan_for_export()
        ver = plan["closure"][0]["version"]
        store_name = "a" * 32 + f"-termux-xapp-{ver}-x86_64"
        store_path = f"{PREFIX}/{store_name}"
        paths = self.root / "paths.tsv"
        paths.write_text(f"xapp\t{ver}\t{store_path}\n")
        verify = self.root / "real-store"
        verify.mkdir()
        (verify / store_name).mkdir()
        out = self.root / "repos/termux-x11/catalog-x86_64.tsv"
        res = rp.export_tsv(plan_path, paths, out, verify_dir=verify)
        self.assertEqual(out.read_text(), f"xapp\t{ver}\t{store_path}\n")
        self.assertEqual(res["rows"], 1)
        self.assertEqual(res["source"], "termux-x11")
        self.assertEqual(res["extra_ignored"], [])
        # Sin directorio físico falla cerrado.
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, paths, out, verify_dir=self.root / "nope")
        self.assertIn("no existe el store path físico", str(ctx.exception))

    def test_export_tsv_rechaza_faltantes_version_extra_y_fuera_store(self):
        plan, plan_path = self._plan_for_export()
        ver = plan["closure"][0]["version"]
        out = self.root / "out.tsv"
        empty = self.root / "empty.tsv"
        empty.write_text("")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, empty, out)
        self.assertIn("faltan store paths para: xapp", str(ctx.exception))
        badver = self.root / "badver.tsv"
        badver.write_text(f"xapp\t9.9\t{PREFIX}/{'a'*32}-termux-xapp-9.9-x86_64\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, badver, out)
        self.assertIn("versión del path", str(ctx.exception))
        good = f"xapp\t{ver}\t{PREFIX}/{'a'*32}-termux-xapp-{ver}-x86_64\n"
        extra = self.root / "extra.tsv"
        extra.write_text(good + f"libfoo\t1.0.0\t{PREFIX}/{'b'*32}-termux-libfoo-1.0.0-x86_64\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, extra, out)
        self.assertIn("fuera del cierre", str(ctx.exception))
        res = rp.export_tsv(plan_path, extra, out, allow_extra=True)
        self.assertEqual(res["extra_ignored"], ["libfoo"])
        self.assertEqual(out.read_text(), good)
        outside = self.root / "outside.tsv"
        outside.write_text(f"xapp\t{ver}\t/nix/store/{'a'*32}-termux-xapp-{ver}-x86_64\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, outside, out)
        self.assertIn("fuera de", str(ctx.exception))
        badname = self.root / "badname.tsv"
        badname.write_text(f"xapp\t{ver}\t{PREFIX}/not-a-store-path\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, badname, out)
        self.assertIn("nombre de store path inválido", str(ctx.exception))

    def test_export_tsv_rechaza_paths_mal_formados_y_duplicados(self):
        plan, plan_path = self._plan_for_export()
        p = self.root / "p.tsv"
        p.write_text("solo\tdos\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, p, self.root / "o.tsv")
        self.assertIn("formato nombre<TAB>versión<TAB>path", str(ctx.exception))
        p.write_text(f"xapp\t1\t{PREFIX}/{'a'*32}-x\nxapp\t1\t{PREFIX}/{'b'*32}-y\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_tsv(plan_path, p, self.root / "o.tsv")
        self.assertIn("duplicado", str(ctx.exception))

    def test_cierre_inverso_excluye_dependientes_del_corrupto(self):
        manifest = {
            "agg": {"depends": []},
            "usan-agg": {"depends": ["agg"]},
            "usan-usan-agg": {"depends": ["usan-agg"]},
            "sano": {"depends": []},
        }
        ex = rp.reverse_closure_excluded(manifest, {"agg"})
        self.assertEqual(ex, {"agg", "usan-agg", "usan-usan-agg"})

    def test_cierre_inverso_cualificado_no_arrastra_usuarios_de_main(self):
        # Aislar el zlib de TUR solo excluye TUR/zlib y TUR/zlib-static;
        # los paquetes TUR que declaran zlib sin versión resuelven al
        # termux-main/zlib (prioridad 100) y no deben excluirse.
        manifest = {
            "zlib": {"depends": [], "depends_qualified": []},
            "zlib-static": {"depends": ["zlib", "libfoo"],
                            "depends_qualified": ["termux-tur/zlib",
                                                  "termux-main/libfoo"]},
            "zlib-user": {"depends": ["zlib", "zlib-static"],
                          "depends_qualified": ["termux-main/zlib",
                                                "termux-tur/zlib-static"]},
            "otro": {"depends": ["zlib"],
                     "depends_qualified": ["termux-main/zlib"]},
        }
        ex = rp.reverse_closure_excluded(manifest, {"zlib"}, "termux-tur")
        self.assertEqual(ex, {"zlib", "zlib-static", "zlib-user"})
        self.assertNotIn("otro", ex)

    def test_plan_y_manifest_resuelven_dependencia_cruzada_x11(self):
        self.write_pilots({"root": {"source": "termux-root",
                                    "seeds": ["root-needs-xapp"]}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "root", "x86_64")
        self.assertEqual([c["qualified"] for c in plan["closure"]],
                         ["termux-root/root-needs-xapp"])
        self.assertEqual([r["qualified"] for r in plan["repo_deps"]],
                         ["termux-x11/xapp"])
        self.assertEqual(plan["cross_sources"], ["termux-x11"])
        self.assertEqual([m["name"] for m in plan["main_deps"]],
                         ["hello", "libfoo"])
        self.assertEqual(plan["counts"]["repo_deps"], 1)
        plan_path = self.root / "plan-root.json"
        plan_path.write_text(json.dumps(plan))
        out = self.root / "manifest-root"
        rep = rp.build_manifest(self.cat, plan_path, out)
        self.assertEqual(rep["closure"], 1)
        self.assertEqual(rep["repo_deps"], 1)
        self.assertEqual(rep["cross_sources"], ["termux-x11"])
        self.assertEqual(rep["collisions"], [])
        manifest = json.loads((out / "packages.json").read_text())
        # Sin colisión de nombres, x11 y main usan claves simples y las
        # aristas cualificadas se reescriben al mapa (repo, nombre) -> clave.
        self.assertIn("root-needs-xapp", manifest)
        self.assertIn("xapp", manifest)
        self.assertEqual(manifest["root-needs-xapp"]["depends"], ["xapp"])
        self.assertEqual(manifest["xapp"]["depends"], ["libfoo", "hello"])
        for pkg in manifest.values():
            for dep in pkg.get("depends", []):
                self.assertIn(dep, manifest)

    def test_manifest_califica_colision_entre_repo_cruzado_y_fuente(self):
        self.write_pilots({"root": {"source": "termux-root",
                                    "seeds": ["root-needs-xapp"]}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "root", "x86_64")
        # Añadir un xapp propio de root al plan (distinto del de x11).
        root_path = self.cat / "repos/termux-root/packages.json"
        root_mani = json.loads(root_path.read_text())
        clash = dict(root_mani["rootpkg"])
        clash["name"] = "xapp"
        clash["pname"] = "xapp"
        clash["qualified"] = "termux-root/xapp"
        clash["version"] = "7.0-1"
        clash["sha256"] = "e" * 64
        clash["url"] = "https://example.test/root/xapp_7.0-1_x86_64.deb"
        root_mani["xapp"] = clash
        root_path.write_text(json.dumps(root_mani))
        plan["closure"].append({
            "qualified": "termux-root/xapp", "repo": "termux-root",
            "name": "xapp", "version": "7.0-1", "url": clash["url"],
            "sha256": "e" * 64, "abi": "bionic",
            "depends_qualified": [], "identity": clash.get("identity", {})})
        plan["counts"]["repo_packages"] = 2
        plan_path = self.root / "plan-root-clash.json"
        plan_path.write_text(json.dumps(plan))
        out = self.root / "manifest-root-clash"
        rep = rp.build_manifest(self.cat, plan_path, out)
        self.assertIn("xapp", rep["collisions"])
        manifest = json.loads((out / "packages.json").read_text())
        self.assertEqual(manifest["xapp"]["version"], "7.0-1")
        self.assertEqual(manifest["termux-x11/xapp"]["version"], "1.0-1")
        self.assertEqual(manifest["root-needs-xapp"]["depends"],
                         ["termux-x11/xapp"])

    def test_plan_rechaza_dependencia_cruzada_no_permitida(self):
        root_path = self.cat / "repos/termux-root/packages.json"
        root_mani = json.loads(root_path.read_text())
        bad = dict(root_mani["rootpkg"])
        bad["name"] = "root-needs-glibc"
        bad["pname"] = "root-needs-glibc"
        bad["qualified"] = "termux-root/root-needs-glibc"
        bad["depends"] = ["glibc"]
        bad["depends_qualified"] = ["termux-glibc/glibc"]
        root_mani["root-needs-glibc"] = bad
        root_path.write_text(json.dumps(root_mani))
        self.write_pilots({"root": {"source": "termux-root",
                                    "seeds": ["root-needs-glibc"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "root", "x86_64")
        self.assertIn("fuente no permitida", str(ctx.exception))
        self.assertIn("termux-glibc/glibc", str(ctx.exception))

    def test_plan_rechaza_abi_cruzada_fuera_de_allowlist(self):
        glibc_path = self.cat / "repos/termux-glibc/packages.json"
        glibc_mani = json.loads(glibc_path.read_text())
        bad = dict(glibc_mani["glibc"])
        bad["name"] = "gneeds-pulse"
        bad["pname"] = "gneeds-pulse"
        bad["qualified"] = "termux-glibc/gneeds-pulse"
        bad["depends"] = ["pulseaudio"]
        bad["depends_qualified"] = ["termux-main/pulseaudio"]
        bad["broken"] = False
        bad["broken_reasons"] = []
        glibc_mani["gneeds-pulse"] = bad
        glibc_path.write_text(json.dumps(glibc_mani))
        self.write_pilots({"glibc": {"source": "termux-glibc",
                                     "seeds": ["gneeds-pulse"]}})
        with self.assertRaises(rp.PilotError) as ctx:
            rp.build_plan(CONFIG, self.pilots, self.cat, "glibc", "x86_64")
        self.assertIn("ABI cruzada no permitida", str(ctx.exception))

    def test_plan_parcial_aisla_broken_sin_bloquear_sanos(self):
        # Fixture: dentro de termux-x11 marca xlib como broken en el
        # manifiesto convertido y pide plan parcial con xapp (¿depende?) +
        # otra semilla sana si existe; si xapp depende de xlib, el parcial
        # debe fallar cerrado por falta de semillas sanas, nunca publicar
        # un cierre que dependa del roto.
        mani_p = self.cat / "repos" / "termux-x11" / "packages.json"
        mani = json.loads(mani_p.read_text())
        # Elegir como "corrupto" una hoja si existe; en su defecto, la primera.
        victim = "xlib" if "xlib" in mani else sorted(mani)[0]
        mani[victim]["broken"] = True
        mani[victim]["broken_reasons"] = ["sha256 discrepante (upstream)"]
        mani_p.write_text(json.dumps(mani))
        self.write_pilots({"x11": {"source": "termux-x11",
                                    "seeds": [victim],
                                    "privileged": False}})
        # Sin parcial: falla cerrado (comportamiento histórico).
        with self.assertRaises(rp.PilotError):
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        # Con parcial y única semilla corrupta: también falla (sin semillas).
        with self.assertRaises(rp.PilotError):
            rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64",
                          partial=True)
        # Con parcial + semilla sana independiente: publica solo la sana.
        healthy = [n for n in sorted(mani)
                   if n != victim and not mani[n].get("broken")
                   and victim not in (mani[n].get("depends") or [])]
        if healthy:
            self.write_pilots({"x11": {"source": "termux-x11",
                                        "seeds": [victim, healthy[0]],
                                        "privileged": False}})
            plan = rp.build_plan(CONFIG, self.pilots, self.cat, "x11",
                                 "x86_64", partial=True)
            self.assertIn(victim, plan["excluded"])
            self.assertNotIn(victim, [c["name"] for c in plan["closure"]])
            self.assertEqual(plan["closure"][0]["name"], healthy[0]
                             if not plan["closure"][0]["name"] == healthy[0]
                             else plan["closure"][0]["name"])

    def test_plan_parcial_aisla_broken_como_dependencia(self):
        # Un paquete sano (guser) depende de uno broken (gself): en parcial
        # se excluye gself y su cierre inverso (guser), pero el independiente
        # sano (glibc) se planifica. En estricto se falla cerrado.
        mani_p = self.cat / "repos" / "termux-glibc" / "packages.json"
        mani = json.loads(mani_p.read_text())
        mani["gself"]["broken"] = True
        mani["gself"]["broken_reasons"] = ["dependencia ausente"]
        mani_p.write_text(json.dumps(mani))
        self.write_pilots({"glibc": {"source": "termux-glibc",
                                     "seeds": ["guser", "glibc"]}})
        with self.assertRaises(rp.PilotError):
            rp.build_plan(CONFIG, self.pilots, self.cat, "glibc", "x86_64")
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "glibc", "x86_64",
                             partial=True)
        names = [c["name"] for c in plan["closure"]]
        self.assertIn("glibc", names)
        self.assertNotIn("guser", names)
        self.assertNotIn("gself", names)
        self.assertIn("gself", plan["excluded"])
        self.assertIn("guser", plan["excluded"])

    def test_plan_parcial_aisla_broken_transitivo_en_fuente_cruzada(self):
        # root -> termux-x11/xapp-wrapper -> termux-x11/xapp (broken). El
        # seed independiente debe seguir planificándose y el roto no puede
        # entrar en repo_deps ni en el cierre publicado.
        x11_path = self.cat / "repos" / "termux-x11" / "packages.json"
        x11 = json.loads(x11_path.read_text())
        x11["xapp"]["broken"] = True
        x11["xapp"]["broken_reasons"] = ["fixture: dependencia ausente"]
        wrapper = dict(x11["xapp"])
        wrapper.update({
            "name": "xapp-wrapper",
            "pname": "xapp-wrapper",
            "qualified": "termux-x11/xapp-wrapper",
            "depends": ["xapp"],
            "depends_qualified": ["termux-x11/xapp"],
            "broken": False,
            "broken_reasons": [],
        })
        x11["xapp-wrapper"] = wrapper
        x11_path.write_text(json.dumps(x11))

        root_path = self.cat / "repos" / "termux-root" / "packages.json"
        root = json.loads(root_path.read_text())
        root["root-needs-xapp"]["depends"] = ["xapp-wrapper"]
        root["root-needs-xapp"]["depends_qualified"] = [
            "termux-x11/xapp-wrapper"]
        independent = dict(root["root-needs-xapp"])
        independent.update({
            "name": "root-independent",
            "pname": "root-independent",
            "qualified": "termux-root/root-independent",
            "depends": [],
            "depends_qualified": [],
            "broken": False,
            "broken_reasons": [],
        })
        root["root-independent"] = independent
        root_path.write_text(json.dumps(root))
        self.write_pilots({"root": {"source": "termux-root",
                                     "seeds": ["root-needs-xapp",
                                               "root-independent"]}})

        with self.assertRaises(rp.PilotError):
            rp.build_plan(CONFIG, self.pilots, self.cat, "root", "x86_64")
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "root", "x86_64",
                             partial=True)
        self.assertEqual(plan["seeds"], ["root-independent"])
        self.assertEqual([entry["name"] for entry in plan["closure"]],
                         ["root-independent"])
        self.assertEqual(plan["repo_deps"], [])
        self.assertIn("root-needs-xapp", plan["excluded"])
        self.assertIn("root-needs-xapp", plan["broken_seeds"])

        # Exercise the same CLI entry point used by repo-pilot.yml.
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "repo-pilot.py"),
             "--config", str(CONFIG), "--pilots", str(self.pilots),
             "plan", "--catalog-dir", str(self.cat), "--gate", "root",
             "--arch", "x86_64", "--partial", "--json"],
            check=True, capture_output=True, text=True)
        cli_plan = json.loads(result.stdout)
        self.assertEqual(cli_plan["seeds"], ["root-independent"])
        self.assertEqual(cli_plan["repo_deps"], [])

    def _manifest_and_done(self, drop=()):
        plan, plan_path = self._plan_for_export()
        out = self.root / "manifest"
        rp.build_manifest(self.cat, plan_path, out)
        manifest_path = out / "packages.json"
        manifest = json.loads(manifest_path.read_text())
        gen = rp._load_gen_flake()
        drvs = gen.reconstruct(manifest, "x86_64-android")
        lines = []
        for name in sorted(manifest):
            if name in drop:
                continue
            pkg = manifest[name]
            lines.append("\t".join([
                name, drvs[name]["out_path"], "x86_64", pkg["version"],
                pkg.get("sha256", ""), "rev1", "", "1", "bionic"]))
        done = self.root / "done.tsv"
        done.write_text("\n".join(lines) + "\n")
        return plan, plan_path, manifest_path, done, drvs

    def test_export_catalog_acumulado_lote_parcial(self):
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done()
        out = self.root / "catalog.tsv"
        res = rp.export_catalog(plan_path, done, out, manifest_path)
        self.assertEqual(res["rows"], 1)
        self.assertEqual(res["names"], ["xapp"])
        self.assertEqual(res["pending"], 0)
        self.assertEqual(
            out.read_text(),
            f"xapp\t{plan['closure'][0]['version']}\t{drvs['xapp']['out_path']}\n")

    def test_export_catalog_falla_cerrado_sin_dep_publicada(self):
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done(
            drop=("hello",))
        out = self.root / "catalog.tsv"
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_catalog(plan_path, done, out, manifest_path)
        self.assertIn("dependencias sin store path", str(ctx.exception))
        # Con el inventario previo cubriendo hello, el lote parcial exporta.
        inv = self.root / "inventory.json"
        h = drvs["hello"]["out_path"].rsplit("/", 1)[-1].split("-", 1)[0]
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "paths": {h: {"storePath": drvs["hello"]["out_path"]}}}))
        res = rp.export_catalog(plan_path, done, out, manifest_path,
                                inventory_path=inv)
        self.assertEqual(res["rows"], 1)

    def test_export_catalog_rechaza_sin_construidos_y_path_divergente(self):
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done(
            drop=("xapp",))
        out = self.root / "catalog.tsv"
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_catalog(plan_path, done, out, manifest_path)
        self.assertIn("no hay paquetes construidos", str(ctx.exception))
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done()
        lines = done.read_text().splitlines()
        bad = []
        for line in lines:
            parts = line.split("\t")
            if parts[0] == "xapp":
                parts[1] = f"{PREFIX}/{'0'*32}-termux-xapp-otro-x86_64"
            bad.append("\t".join(parts))
        done.write_text("\n".join(bad) + "\n")
        with self.assertRaises(rp.PilotError) as ctx:
            rp.export_catalog(plan_path, done, out, manifest_path)
        self.assertIn("no coincide con el reconstruido", str(ctx.exception))

    def test_catalog_transition_conserva_catalogo_previo_si_faltan_nombres(self):
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done()
        xapp = drvs["xapp"]["out_path"]
        version = plan["closure"][0]["version"]
        prev = self.root / "prev.tsv"
        prv_path = f"{PREFIX}/{'0'*32}-termux-xapp-0.9-x86_64"
        # El catálogo previo tiene xapp (nombre del cierre) y un paquete
        # retirado upstream que ya no está en el cierre del plan.
        prev.write_text(
            f"xapp\t{version}\t{prv_path}\n"
            f"retirado\t1.0\t{PREFIX}/{'1'*32}-termux-retirado-x86_64\n")
        new = self.root / "new.tsv"
        new.write_text("")  # lote parcial sin xapp construido todavía
        inv = self.root / "inv.json"
        h = prv_path.rsplit("/", 1)[-1].split("-", 1)[0]
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "paths": {h: {"storePath": prv_path}}}))
        res = rp.catalog_transition(plan_path, prev, new, inv)
        self.assertEqual(res["action"], "preserve")
        self.assertEqual(res["missing_from_new"], ["xapp"])
        self.assertEqual(res["previous_rows"], 2)
        self.assertEqual(res["preserved_backed"], 1)
        # Cuando el catálogo nuevo cubre todos los nombres del cierre, se
        # publica aunque cambie el store path (versión nueva construida).
        new.write_text(f"xapp\t{version}\t{xapp}\n")
        res = rp.catalog_transition(plan_path, prev, new)
        self.assertEqual(res["action"], "publish")
        # Si solo falta un paquete que ya no pertenece al cierre (retirado
        # upstream), no bloquea la publicación del snapshot nuevo.
        prev.write_text(
            f"xapp\t{version}\t{xapp}\n"
            f"retirado\t1.0\t{PREFIX}/{'1'*32}-termux-retirado-x86_64\n")
        res = rp.catalog_transition(plan_path, prev, new)
        self.assertEqual(res["action"], "publish")
        self.assertEqual(res["missing_from_new"], [])
        # Sin catálogo previo (primera publicación) se publica el parcial.
        res = rp.catalog_transition(plan_path, None, new)
        self.assertEqual(res["action"], "publish")
        self.assertFalse(res["previous_catalog_present"])
        # Sin cambios reales de filas, changed=False (no-op).
        new.write_text(f"xapp\t{version}\t{xapp}\n")
        prev.write_text(f"xapp\t{version}\t{xapp}\n")
        res = rp.catalog_transition(plan_path, prev, new)
        self.assertEqual(res["action"], "publish")
        self.assertFalse(res["changed"])
        prev.write_text(
            f"xapp\t{version}\t{xapp}\n"
            f"retirado\t1.0\t{PREFIX}/{'1'*32}-termux-retirado-x86_64\n")
        new.write_text(f"xapp\t{version}\t{xapp}\n")
        res = rp.catalog_transition(plan_path, prev, new)
        self.assertTrue(res["changed"])
        # Un 404 aún sin confirmar puede ser temporal: conserva el catálogo
        # previo y no retira el nombre del cierre.
        failed = self.root / "failed.tsv"
        failed.write_text(
            f"xapp\t2026-12-22T00:00:00Z\tx86_64\tpermanent:http-404\t"
            f"1\t2026-12-22T00:15:00Z\tHTTP 404\n")
        prev.write_text(
            f"xapp\t{version}\t{prv_path}\n"
            f"retirado\t1.0\t{PREFIX}/{'1'*32}-termux-retirado-x86_64\n")
        new.write_text("")
        res = rp.catalog_transition(plan_path, prev, new, inv, failed)
        self.assertEqual(res["action"], "preserve")
        self.assertEqual(res["missing_from_new"], ["xapp"])
        self.assertEqual(res["failed_permanent_missing"], [])
        # Una falta confirmada no bloquea la transición al snapshot nuevo.
        failed.write_text(
            f"xapp\t2026-12-22T00:00:00Z\tx86_64\t"
            f"permanent:http-404-confirmed\t3\t\tHTTP 404\n")
        res = rp.catalog_transition(plan_path, prev, new, inv, failed)
        self.assertEqual(res["action"], "publish")
        self.assertEqual(res["missing_from_new"], [])
        self.assertEqual(res["failed_permanent_missing"], ["xapp"])
        # Un fallo transitorio (no permanente) sí conserva el catálogo previo.
        failed.write_text(
            f"xapp\t2026-12-22T00:00:00Z\tx86_64\ttransient:timeout\t"
            f"1\t2026-12-22T01:00:00Z\ttimeout\n")
        res = rp.catalog_transition(plan_path, prev, new, inv, failed)
        self.assertEqual(res["action"], "preserve")
        self.assertEqual(res["missing_from_new"], ["xapp"])

    def test_catalog_transition_falla_cerrado_si_previo_sin_respaldo(self):
        plan, plan_path, manifest_path, done, drvs = self._manifest_and_done()
        prev = self.root / "prev.tsv"
        prv_path = f"{PREFIX}/{'0'*32}-termux-xapp-0.9-x86_64"
        prev.write_text(f"xapp\t0.9\t{prv_path}\n")
        new = self.root / "new.tsv"
        new.write_text("")
        inv = self.root / "inv-empty.json"
        inv.write_text(json.dumps({
            "schema": 1, "arch": "x86_64",
            "paths": {}}))
        with self.assertRaises(rp.PilotError) as ctx:
            rp.catalog_transition(plan_path, prev, new, inv)
        self.assertIn("no respaldado por inventario", str(ctx.exception))
        # Catálogo previo con formato inválido o duplicado falla cerrado.
        new.write_text("xapp\t1.0\n")
        with self.assertRaises(rp.PilotError):
            rp.catalog_transition(plan_path, None, new)

    def test_coverage_report_cuenta_exacta(self):
        self.write_pilots({"x11": {"source": "termux-x11",
                                    "seeds": ["xapp"], "privileged": False}})
        plan = rp.build_plan(CONFIG, self.pilots, self.cat, "x11", "x86_64")
        rs = rp._load_repo_sources()
        config = rs.load_config(CONFIG, check_keys=True)
        rep = rp.coverage_report(config, plan, self.cat)
        mani = json.loads((self.cat / "repos" / "termux-x11"
                           / "packages.json").read_text())
        self.assertEqual(rep["upstream"], len(mani))
        self.assertEqual(rep["plan_count"], 1)
        self.assertEqual(rep["in_plan"], ["xapp"])
        self.assertEqual(rep["pending_count"] + rep["plan_count"]
                         + len(rep["incompatible_or_corrupt"]),
                         rep["upstream"])


if __name__ == "__main__":
    unittest.main()
