#!/usr/bin/env python3
"""Tests de las derivaciones S2 reproducibles (sin Nix ni builds de catálogo).

Cubren:
- generación offline de derivaciones/outPath/drvContent (scripts/s2-package.py);
- integración gen-flake.py --s2-packages (S1 intacto, convivencia S1/S2);
- autonomía fail-closed (verified-s2 solo con evidencia + revisión);
- builder determinista (scripts/s2-build.py) y verificador (s2-verify.py) con
  árboles falsos/stub de nix-store;
- receta versionada s2/packages.json, publish-s2.sh y workflow estáticos.
"""
import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S2_PACKAGE = ROOT / "scripts" / "s2-package.py"
S2_BUILD = ROOT / "scripts" / "s2-build.py"
S2_VERIFY = ROOT / "scripts" / "s2-verify.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
PUBLISH_S2 = ROOT / "scripts" / "publish-s2.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "s2-package.yml"
RECIPE = ROOT / "s2" / "packages.json"
DOCS = ROOT / "docs" / "S2-PACKAGES.md"
PREFIX = "/data/data/com.termux/files/usr"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


s2_mod = load_module("s2_package", S2_PACKAGE)
gen_mod = load_module("gen_flake", GEN_FLAKE)


def pkg(name, version="1.0", arch="x86_64", depends=()):
    return {
        "pname": name,
        "version": version,
        "arch": arch,
        "system": f"{arch}-android",
        "url": f"https://example.invalid/{name}_{version}_{arch}.deb",
        "sha256": hashlib.sha256(name.encode()).hexdigest(),
        "depends": list(depends),
        "description": f"{name} description",
        "homepage": f"https://example.invalid/{name}",
    }


def fixture_packages():
    return {
        "ripgrep": pkg("ripgrep", "16.0.0", depends=["pcre2"]),
        "pcre2": pkg("pcre2", "10.50"),
        "patchelf": pkg("patchelf", "0.19.3", depends=["libc++"]),
        "libc++": pkg("libc++", "1.0"),
        "zlib": pkg("zlib", "1.4"),
    }


def tree_manifest(root: Path) -> str:
    h = hashlib.sha256()

    def walk(base: Path, relbase: str):
        for entry in sorted(os.scandir(base), key=lambda e: e.name):
            rel = f"{relbase}/{entry.name}" if relbase else entry.name
            st = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                h.update(f"L\0{rel}\0{os.readlink(entry.path)}\0".encode())
            elif stat.S_ISDIR(st.st_mode):
                h.update(f"D\0{rel}\0{stat.S_IMODE(st.st_mode):o}\0".encode())
                walk(Path(entry.path), rel)
            elif stat.S_ISREG(st.st_mode):
                digest = hashlib.sha256(Path(entry.path).read_bytes()).hexdigest()
                h.update(f"F\0{rel}\0{stat.S_IMODE(st.st_mode):o}\0"
                         f"{int(st.st_mtime)}\0{digest}\0".encode())

    walk(root, "")
    return h.hexdigest()


class RecipeTests(unittest.TestCase):
    def test_receta_versionada_ripgrep_verified_x86_y_zlib_sin_verificar(self):
        recipe = s2_mod.load_recipe(RECIPE)
        self.assertEqual(set(recipe["packages"]), {"ripgrep", "zlib"})
        for name in ("ripgrep", "zlib"):
            spec = recipe["packages"][name]
            self.assertEqual(spec["attr"], f"s2-{name}")
            self.assertEqual(spec["origin"], name)
            self.assertIn("patchelf", spec["tools"])
        rg = recipe["packages"]["ripgrep"]
        self.assertTrue(rg["verified"])
        self.assertEqual(rg["class"], "autonomous")
        self.assertEqual(rg["verifiedArches"], ["x86_64"])
        self.assertIn("50197791076", rg["run"])
        self.assertIn("x86_64", rg["evidence"])
        self.assertIn("4KiB", rg["evidence"])
        self.assertTrue(rg["review"].strip())
        zl = recipe["packages"]["zlib"]
        self.assertFalse(zl["verified"])
        self.assertEqual(zl["class"], "")
        self.assertEqual(rg["closureDeps"], ["pcre2"])
        self.assertEqual(zl["closureDeps"], [])

    def test_receta_rechaza_tipos_invalidos_y_claves_desconocidas(self):
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x", "verified": "true"}}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x",
                      "transform": {"claveRara": 1}}}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 2, "packages": {}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x", "evidence": 1}}})


class AutonomyTests(unittest.TestCase):
    def resolve(self, **spec):
        base = {
            "class": "", "verified": False, "evidence": "", "run": "",
            "review": "", "verifiedArches": None,
        }
        base.update(spec)
        return s2_mod.resolve_s2_autonomy(base, spec.pop("arch", "x86_64"))

    def test_sin_evidencia_es_unclassified_o_static(self):
        self.assertEqual(self.resolve(), ("unclassified", None))
        self.assertEqual(self.resolve(**{"class": "path-adaptable"}),
                         ("static:path-adaptable", None))
        self.assertEqual(self.resolve(**{"class": "autonomous"}),
                         ("static:autonomous", None))

    def test_verified_s2_exige_evidencia_run_y_review(self):
        ok = dict(**{"class": "autonomous", "verified": True,
                     "evidence": "run 123", "review": "critico B"})
        self.assertEqual(self.resolve(**ok), ("verified-s2", None))
        # Basta run en lugar de evidence.
        self.assertEqual(
            self.resolve(**{"class": "autonomous", "verified": True,
                            "run": "run 456", "review": "ok"}),
            ("verified-s2", None))
        for kwargs, needle in (
            ({"class": "autonomous", "verified": True, "review": "ok"},
             "evidence"),
            ({"class": "autonomous", "verified": True, "evidence": "run 1"},
             "review"),
            ({"class": "autonomous", "verified": True, "evidence": "  ",
              "review": "ok"}, "evidence"),
        ):
            value, note = self.resolve(**kwargs)
            self.assertEqual(value, "static:autonomous")
            self.assertIn(needle, note)

    def test_clases_no_verificables_y_arco(self):
        value, note = self.resolve(**{
            "class": "path-adaptable", "verified": True,
            "evidence": "run 1", "review": "ok"})
        self.assertEqual(value, "static:path-adaptable")
        self.assertIn("no verificable", note)
        value, note = self.resolve(**{
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok",
            "verifiedArches": ["aarch64"]})
        self.assertEqual(value, "static:autonomous")
        self.assertIn("verifiedArches", note)
        value, _ = self.resolve(**{
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok",
            "verifiedArches": ["x86_64"]})
        self.assertEqual(value, "verified-s2")
        value, note = self.resolve(**{"class": "autonomous", "verified": True,
                                      "evidence": "run 1", "review": "ok",
                                      "verifiedArches": []})
        self.assertEqual(value, "static:autonomous")
        value, note = self.resolve(**{"class": "magic", "verified": True,
                                      "evidence": "run 1", "review": "ok"})
        self.assertEqual(value, "unclassified")
        self.assertIn("clase", note)


class DerivationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packages = fixture_packages()
        cls.drvs = gen_mod.reconstruct(cls.packages, "x86_64-android")
        cls.exposed = {
            s2_mod.sanitize_attr(name): {
                "attr": s2_mod.sanitize_attr(name),
                "aptName": name,
                "outPath": info["out_path"],
                "drvPath": info["drv_path"],
            }
            for name, info in cls.drvs.items()
        }
        cls.recipe = s2_mod.load_recipe(RECIPE)

    def build(self, recipe=None, arch="x86_64"):
        system = f"{arch}-android"
        packages = fixture_packages()
        drvs = gen_mod.reconstruct(packages, system)
        exposed = {
            s2_mod.sanitize_attr(name): {
                "attr": s2_mod.sanitize_attr(name),
                "aptName": name,
                "outPath": info["out_path"],
                "drvPath": info["drv_path"],
            }
            for name, info in drvs.items()
        }
        return s2_mod.build_s2_packages(
            packages=packages, drvs=drvs, exposed_s1=exposed,
            recipe=recipe or self.recipe, arch=arch, system=system,
            scripts_dir=ROOT / "scripts",
            main_programs=gen_mod.MAIN_PROGRAMS)

    def test_genera_ripgrep_y_zlib_reproducibles(self):
        data, report = self.build()
        self.assertEqual(set(data["packages"]), {"s2-ripgrep", "s2-zlib"})
        self.assertEqual(report["packages"], 2)
        self.assertEqual(report["skipped"], 0)
        self.assertEqual(report["autonomy"]["verified"], 1)
        self.assertEqual(report["autonomy"]["static"], 0)
        self.assertEqual(report["autonomy"]["unclassified"], 1)
        self.assertEqual(set(data["scripts"]),
                         {"s2-build.py", "s2-adapt.py", "classify-autonomy.py"})
        for attr, entry in data["packages"].items():
            self.assertTrue(entry["outPath"].startswith(PREFIX + "/nix/store/"))
            self.assertIn("-termux-s2-", entry["outPath"])
            self.assertTrue(entry["drvPath"].endswith(entry["name"] + ".drv"))
            expected_autonomy = ("verified-s2" if attr == "s2-ripgrep"
                                 else "unclassified")
            self.assertEqual(entry["meta"]["autonomy"], expected_autonomy)
            self.assertTrue(entry["meta"]["s2"])
            # El .drv declara origen, cierre, herramientas y scripts.
            for path in entry["inputDrvPaths"].values():
                self.assertIn(path, entry["drvContent"])
            for path in entry["scriptStorePaths"].values():
                self.assertIn(path, entry["drvContent"])
            self.assertIn(entry["originDrvPath"], entry["inputDrvPaths"].values())
            # El .drv de fachada se deriva del texto exacto de drvContent.
            expected_drv = s2_mod.make_store_path(
                "text", "sha256:" + hashlib.sha256(
                    entry["drvContent"].encode()).hexdigest(),
                entry["name"] + ".drv")
            self.assertEqual(entry["drvPath"], expected_drv)
            # Los scripts tienen store path de texto determinista.
            for name, s in data["scripts"].items():
                expected = s2_mod.make_store_path(
                    "text", "sha256:" + hashlib.sha256(
                        s["content"].encode()).hexdigest(), name)
                self.assertEqual(s["storePath"], expected)
        rg = data["packages"]["s2-ripgrep"]
        self.assertIn("s2-ripgrep", rg["attr"])
        self.assertIn("pcre2", rg["inputDrvAttrs"])
        self.assertIn("patchelf", rg["inputDrvAttrs"])
        self.assertIn("ripgrep", rg["inputDrvAttrs"])
        self.assertEqual(rg["closureLibs"],
                         [self.drvs["pcre2"]["out_path"] + "/lib"])
        self.assertEqual(rg["meta"]["mainProgram"], "rg")
        self.assertEqual(data["packages"]["s2-zlib"]["closureLibs"], [])
        # Determinismo entre generaciones.
        data2, _ = self.build()
        self.assertEqual(json.dumps(data, sort_keys=True),
                         json.dumps(data2, sort_keys=True))

    def test_cambio_de_receta_cambia_outpath(self):
        data1, _ = self.build()
        recipe = s2_mod.load_recipe(RECIPE)
        recipe["packages"]["ripgrep"]["transform"]["rpathMode"] = "origin"
        data2, _ = self.build(recipe=recipe)
        self.assertNotEqual(data1["packages"]["s2-ripgrep"]["outPath"],
                            data2["packages"]["s2-ripgrep"]["outPath"])
        self.assertEqual(data1["packages"]["s2-zlib"]["outPath"],
                         data2["packages"]["s2-zlib"]["outPath"])

    def test_origen_o_dep_ausente_se_omite(self):
        recipe = s2_mod.load_recipe(RECIPE)
        recipe["packages"]["ripgrep"]["closureDeps"] = ["no-existe"]
        data, report = self.build(recipe=recipe)
        self.assertIn("s2-zlib", data["packages"])
        self.assertNotIn("s2-ripgrep", data["packages"])
        self.assertEqual(report["skipped"], 1)
        self.assertIn("no-existe", report["skippedDetail"]["ripgrep"])

    def test_verified_s2_solo_con_receta_completa(self):
        recipe = s2_mod.load_recipe(RECIPE)
        recipe["packages"]["ripgrep"].update({
            "class": "autonomous", "verified": True,
            "evidence": "run 999", "run": "run 999",
            "review": "critico modo B", "verifiedArches": ["x86_64"],
        })
        data, report = self.build(recipe=recipe)
        self.assertEqual(
            data["packages"]["s2-ripgrep"]["meta"]["autonomy"], "verified-s2")
        self.assertEqual(
            data["packages"]["s2-ripgrep"]["meta"]["s2Run"], "run 999")
        self.assertEqual(data["packages"]["s2-zlib"]["meta"]["autonomy"],
                         "unclassified")
        self.assertEqual(report["autonomy"]["verified"], 1)
        # La misma receta en aarch64 sin evidencia de esa arch no promete.
        data_arm, report_arm = self.build(recipe=recipe, arch="aarch64")
        self.assertEqual(
            data_arm["packages"]["s2-ripgrep"]["meta"]["autonomy"],
            "static:autonomous")
        self.assertIn("s2-ripgrep", report_arm["autonomy"]["ignored"])

    def test_cli_standalone_emite_outpath(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            packages = tmp / "packages.json"
            packages.write_text(json.dumps(fixture_packages()))
            out = tmp / "s2.json"
            proc = subprocess.run(
                [sys.executable, str(S2_PACKAGE),
                 "--packages-json", str(packages), "--recipe", str(RECIPE),
                 "--arch", "x86_64", "--out", str(out)],
                capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            doc = json.loads(out.read_text())
            self.assertIn("s2-ripgrep", doc["packages"])
            self.assertTrue(doc["packages"]["s2-ripgrep"]["outPath"].endswith(
                "-termux-s2-ripgrep-16.0.0-x86_64"))
            self.assertEqual(doc["report"]["packages"], 2)


class GenFlakeS2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        packages = fixture_packages()
        drvs = gen_mod.reconstruct(packages, "x86_64-android")
        self.packages = packages
        self.drvs = drvs
        self.pj = self.dir / "packages.json"
        self.pj.write_text(json.dumps(packages))
        rows = []
        for name in sorted(packages):
            out = drvs[name]["out_path"]
            rows.append(f"{name}\t{packages[name]['version']}\t{out}")
        self.cat = self.dir / "catalog.tsv"
        self.cat.write_text("\n".join(rows) + "\n")

    def test_gen_flake_con_s2_no_rompe_s1(self):
        out = self.dir / "flake"
        report = gen_mod.generate(
            self.pj, "x86_64", self.cat, out, "2026-01-01T00:00:00Z",
            s2_packages=RECIPE)
        self.assertEqual(report["packages"], 5)
        self.assertEqual(report["s2"]["packages"], 2)
        self.assertEqual(report["s2"]["skipped"], 0)
        self.assertEqual(report["s2"]["autonomy"]["verified"], 1)
        self.assertEqual(report["s2"]["autonomy"]["unclassified"], 1)
        catalog = json.loads((out / "catalog.json").read_text())
        self.assertNotIn("s2-ripgrep", catalog["packages"])
        self.assertIn("ripgrep", catalog["packages"])
        self.assertEqual(
            catalog["packages"]["ripgrep"]["meta"]["autonomy"], "unclassified")
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(set(s2["packages"]), {"s2-ripgrep", "s2-zlib"})
        self.assertEqual(s2["system"], "x86_64-android")
        self.assertIn("scripts", s2)
        self.assertEqual(
            s2["packages"]["s2-ripgrep"]["meta"]["autonomy"], "verified-s2")
        self.assertEqual(
            s2["packages"]["s2-zlib"]["meta"]["autonomy"], "unclassified")
        # packages.tsv (índice S1 de pkg) no incluye attrs S2.
        index = (out / "packages.tsv").read_text()
        self.assertIn("ripgrep\tripgrep\t", index)
        self.assertNotIn("s2-ripgrep", index)
        s2_index = (out / "s2-packages.tsv").read_text()
        self.assertIn("s2-ripgrep\tripgrep\t", s2_index)
        self.assertIn("s2-zlib\tzlib\t", s2_index)
        flake = (out / "flake.nix").read_text()
        for needle in ("s2Data", "s2Scripts", "mkS2Pkg",
                       "packages = s1Packages // s2Packages;",
                       "builtins.appendContext", "builtins.deepSeq"):
            self.assertIn(needle, flake)
        # El attr S2 esperado coincide con el calculado offline.
        expected = s2_mod.build_s2_packages(
            packages=self.packages, drvs=self.drvs,
            exposed_s1={
                s2_mod.sanitize_attr(n): {
                    "attr": s2_mod.sanitize_attr(n), "aptName": n,
                    "outPath": self.drvs[n]["out_path"],
                    "drvPath": self.drvs[n]["drv_path"]}
                for n in self.packages},
            recipe=s2_mod.load_recipe(RECIPE), arch="x86_64",
            system="x86_64-android", scripts_dir=ROOT / "scripts",
            main_programs=gen_mod.MAIN_PROGRAMS)[0]
        self.assertEqual(s2["packages"]["s2-ripgrep"]["outPath"],
                         expected["packages"]["s2-ripgrep"]["outPath"])

    def test_gen_flake_sin_receta_escribe_s2_vacio(self):
        out = self.dir / "flake-empty"
        report = gen_mod.generate(self.pj, "x86_64", self.cat, out,
                                 "2026-01-01T00:00:00Z")
        self.assertEqual(report["s2"]["packages"], 0)
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(s2["packages"], {})
        self.assertEqual((out / "s2-packages.tsv").read_text(), "")
        # El flake sigue exponiendo solo S1 y las claves de siempre.
        self.assertIn("mkS2Pkg", (out / "flake.nix").read_text())

    def test_gen_flake_verified_s2_desde_receta(self):
        recipe = json.loads(RECIPE.read_text())
        recipe["packages"]["ripgrep"].update({
            "class": "autonomous", "verified": True,
            "evidence": "run 123", "run": "run 123",
            "review": "critico modo B", "verifiedArches": ["x86_64"]})
        recipe_path = self.dir / "recipe-verified.json"
        recipe_path.write_text(json.dumps(recipe))
        out = self.dir / "flake-verified"
        gen_mod.generate(self.pj, "x86_64", self.cat, out,
                         "2026-01-01T00:00:00Z",
                         s2_packages=recipe_path)
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(
            s2["packages"]["s2-ripgrep"]["meta"]["autonomy"], "verified-s2")
        self.assertEqual(
            s2["packages"]["s2-zlib"]["meta"]["autonomy"], "unclassified")


class BuilderTests(unittest.TestCase):
    def make_origin(self, root: Path):
        (root / "share").mkdir(parents=True)
        (root / "lib" / "pkgconfig").mkdir(parents=True)
        (root / "bin").mkdir()
        (root / "nix-support").mkdir()
        (root / "nix-support" / "termux-meta").write_text(
            "pkg=demo\nversion=1.0\n", encoding="utf-8")
        pc = root / "lib" / "pkgconfig" / "demo.pc"
        pc.write_text(f"prefix={PREFIX}\nlibdir={PREFIX}/lib\n",
                      encoding="utf-8")
        (root / "share" / "readme.txt").write_text("hola\n", encoding="utf-8")
        tool = root / "bin" / "tool"
        tool.write_text("#!/system/bin/sh\necho ok\n", encoding="utf-8")
        os.chmod(tool, 0o755)
        os.symlink("readme.txt", root / "share" / "link.txt")

    def run_build(self, origin: Path, out: Path):
        cmd = [
            sys.executable, str(S2_BUILD),
            "--origin", str(origin), "--out", str(out),
            "--prefix", PREFIX,
            "--adapt-script", str(ROOT / "scripts" / "s2-adapt.py"),
            "--classify-script", str(ROOT / "scripts" / "classify-autonomy.py"),
            "--rpath-mode", "auto",
            "--text-map", f"{PREFIX}=@OUT@",
            "--recipe-attr", "s2-demo",
            "--recipe-origin", "demo",
        ]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)

    def test_build_determinista_normaliza_y_metadatos(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            origin = tmp / "origin"
            origin.mkdir()
            self.make_origin(origin)
            before = tree_manifest(origin)
            out = tmp / "out"
            proc = self.run_build(origin, out)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(tree_manifest(origin), before)
            # Texto reescrito con @OUT@ -> store path del output.
            pc = (out / "lib" / "pkgconfig" / "demo.pc").read_text()
            self.assertIn(f"prefix={out}", pc)
            self.assertNotIn(PREFIX, pc)
            meta = (out / "nix-support" / "termux-s2").read_text()
            for line in ("builder=s2-package-v1", "recipe_attr=s2-demo",
                         "recipe_origin=demo", "result_class=autonomous"):
                self.assertIn(line, meta)
            # Permisos normalizados y mtimes fijos.
            self.assertEqual(stat.S_IMODE((out / "share").stat().st_mode), 0o555)
            self.assertEqual(stat.S_IMODE(
                (out / "share" / "readme.txt").stat().st_mode), 0o444)
            self.assertEqual(stat.S_IMODE(
                (out / "bin" / "tool").stat().st_mode), 0o555)
            self.assertEqual(int((out / "share" / "readme.txt").stat().st_mtime), 1)
            self.assertEqual(int((out / "share").stat().st_mtime), 1)
            self.assertTrue((out / "share" / "link.txt").is_symlink())
            # Mismo output reconstruido: árbol idéntico (determinista).
            first = tree_manifest(out)
            for dirpath, dirnames, filenames in os.walk(out):
                os.chmod(dirpath, 0o755)
                for name in filenames:
                    fp = os.path.join(dirpath, name)
                    if not os.path.islink(fp):
                        os.chmod(fp, 0o644)
            import shutil
            shutil.rmtree(out)
            proc2 = self.run_build(origin, out)
            self.assertEqual(proc2.returncode, 0, proc2.stderr)
            self.assertEqual(tree_manifest(out), first)

    def test_build_falla_limpio_si_destino_existe(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            origin = tmp / "origin"
            origin.mkdir()
            self.make_origin(origin)
            out = tmp / "out"
            out.mkdir()
            (out / "basura").write_text("x")
            proc = self.run_build(origin, out)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("ya existe", proc.stderr)


class VerifyTests(unittest.TestCase):
    def test_verify_con_stub_nix_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = tmp / "store"
            store.mkdir()
            out = store / "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-s2-demo-1.0-x86_64"
            drv = store / "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-termux-s2-demo-1.0-x86_64.drv"
            (out / "nix-support").mkdir(parents=True)
            (out / "nix-support" / "termux-s2").write_text(
                "builder=s2-package-v1\nrecipe_attr=s2-demo\n"
                "recipe_origin=demo\nresult_class=autonomous\n",
                encoding="utf-8")
            (out / "share").mkdir()
            (out / "share" / "readme.txt").write_text("ok\n", encoding="utf-8")
            drv_content = "Derive([])"
            drv.write_text(drv_content, encoding="utf-8")
            s2_json = tmp / "s2-packages.json"
            s2_json.write_text(json.dumps({
                "schema": 1, "arch": "x86_64", "system": "x86_64-android",
                "storeDir": str(store),
                "packages": {
                    "s2-demo": {
                        "attr": "s2-demo", "recipe": "demo",
                        "origin": "demo", "arch": "x86_64",
                        "system": "x86_64-android",
                        "outPath": str(out), "drvPath": str(drv),
                        "drvContent": drv_content,
                        "inputDrvAttrs": [], "inputDrvPaths": {},
                        "scriptStorePaths": {}, "closureDeps": [], "tools": [],
                        "meta": {"autonomy": "unclassified"},
                    }
                }}))
            fake_nix_store = tmp / "fake-nix-store"
            fake_nix_store.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                f"print({str(store)!r} + '/cccccccccccccccccccccccccccccccc-dep')\n")
            fake_nix_store.chmod(0o755)
            report = tmp / "report.json"
            cmd = [
                sys.executable, str(S2_VERIFY),
                "--s2-packages-json", str(s2_json), "--attr", "s2-demo",
                "--out-path", str(out), "--drv-path", str(drv),
                "--prefix", PREFIX,
                "--classify-script", str(ROOT / "scripts" / "classify-autonomy.py"),
                "--nix-store", str(fake_nix_store),
                "--require-class", "autonomous",
                "--report-out", str(report),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            doc = json.loads(report.read_text())
            self.assertEqual(doc["class"], "autonomous")
            self.assertTrue(doc["references"])
            # Si el outPath no coincide falla.
            cmd_bad = list(cmd)
            cmd_bad[cmd_bad.index("--out-path") + 1] = str(store / "otro")
            proc_bad = subprocess.run(cmd_bad, capture_output=True, text=True,
                                      cwd=ROOT)
            self.assertNotEqual(proc_bad.returncode, 0)
            self.assertIn("outPath", proc_bad.stderr)


class PublishAndWorkflowTests(unittest.TestCase):
    def test_publish_s2_script_estatico(self):
        self.assertTrue(PUBLISH_S2.is_file())
        self.assertTrue(PUBLISH_S2.stat().st_mode & 0o111)
        text = PUBLISH_S2.read_text(encoding="utf-8")
        self.assertEqual(text.splitlines()[0], "#!/usr/bin/env bash")
        proc = subprocess.run(["bash", "-n", str(PUBLISH_S2)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "set -euo pipefail", "nix store sign", "nix store verify",
            "cache-index.py", "--require-complete",
            "--nar-base-template", "nar-s2-$ARCH", "sign-metadata.sh",
            "--sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner",
            "s2-manifest-$ARCH.json", "LOCAL_ONLY", "S2_TAG",
            "release_asset_names", "upload_asset", "download_asset",
        ):
            self.assertIn(needle, text)
        # Orden: NAR antes que el índice actualizado; índice antes del manifiesto.
        self.assertLess(text.index("# 4) Subir NAR"), text.index("# 5) Índice actualizado"))
        self.assertLess(text.index("# 5) Índice actualizado"), text.index("# 6) Manifiesto S2"))
        self.assertNotIn("git push", text)
        self.assertNotIn("secrets.", text)

    def test_workflow_s2_package_estructura(self):
        self.assertTrue(WORKFLOW.is_file())
        text = WORKFLOW.read_text(encoding="utf-8")
        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml is not None:
            doc = yaml.safe_load(text)
            # PyYAML 1.1 interpreta la clave `on` como boolean True.
            root = doc.get("on", doc.get(True))
            self.assertIn("workflow_dispatch", root)
            self.assertIn("push", root)
            self.assertIn("s2/**", root["push"]["paths"])
            self.assertEqual(set(doc["jobs"]), {"validate", "build", "pages"})
        for needle in (
            "workflow_dispatch", "s2/**", "nix-2.36.0",
            "patchelf", "python3", "require-sigs = true",
            "system = ${ARCH}-android", "--s2-packages s2/packages.json",
            "scripts/s2-verify.py", "scripts/publish-s2.sh",
            "nix-store --init", "nix store sign",
            "nix copy --to", "s2 cache filtrada", "publish-${{ matrix.arch }}",
            "build-pages-tree.sh", "actions/deploy-pages",
            "contents: write", "pages: write",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("git push", text)
        self.assertNotIn("android-emulator", text)

    def test_docs_s2_packages_cubren_diseño_y_transicion(self):
        text = DOCS.read_text(encoding="utf-8")
        for needle in (
            "Derivación reproducible S2", "inputDrvs", "inputSrcs",
            "nix-support/termux-s2", "s2-ripgrep", "s2-zlib",
            "verified-s2", "publish-s2.sh", "s2-package.yml",
            "termux-nix-activate", "termux-nix-profile-hook",
            "is_s2_package", "complete_closure", "conviven",
            "s2-packages.json", "s2-packages.tsv", "fail-closed",
        ):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
