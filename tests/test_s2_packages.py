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
import copy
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
RECIPE_ARTIFACT_SHA = (
    "38861b171079e440b25ac86483284f690d0ee7921dba98b0c8fe04a9b0a11667")
RECIPE_BINARY_SHA = (
    "3acab15a88e5150b394a051fa573a0bc4faf354decfa8710c901bfa1a051ed56")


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
    def test_receta_versionada_patchelf_fijado_y_evidencia_ligada(self):
        recipe = s2_mod.load_recipe(RECIPE)
        self.assertEqual(set(recipe["packages"]), {
            "ripgrep", "zlib", "liblzma", "libbz2", "libffi", "libexpat",
            "libandroid-support", "brotli", "pigz", "zip",
            "dos2unix", "sl"})
        # Lote M22.2: 10 candidatos nuevos declarados, aún sin verified-s2
        # (requieren build reproducible y P1 real por arquitectura).
        m22 = {
            "liblzma": [], "libbz2": [], "libffi": [], "libexpat": [],
            "libandroid-support": [], "brotli": [],
            "pigz": ["zlib"], "zip": ["libandroid-support", "libbz2"],
            "dos2unix": ["libandroid-support"], "sl": ["ncurses"],
        }
        for name, deps in m22.items():
            spec = recipe["packages"][name]
            self.assertEqual(spec["attr"], f"s2-{name}")
            self.assertEqual(spec["origin"], name)
            self.assertEqual(spec["closureDeps"], deps)
            self.assertTrue(spec["verified"])
            self.assertEqual(spec["verifiedArches"], ["x86_64", "aarch64"])
            self.assertEqual(set(spec["bindings"]), {"x86_64", "aarch64"})
            self.assertEqual(spec["pending"], "")
            self.assertEqual(spec["class"], "autonomous")
            self.assertIn("patchelf", spec["hostTools"])
            self.assertNotIn("patchelf", spec["tools"])
            self.assertEqual(spec["transform"]["textMaps"],
                             ["/data/data/com.termux/files/usr=@OUT@"])
            for arch, binding in spec["bindings"].items():
                self.assertEqual(binding["arch"], arch)
                self.assertTrue(binding["version"])
                self.assertTrue(binding["outPath"].endswith(f"-{arch}"))
                self.assertTrue(binding["narHash"].startswith("sha256:"))
                self.assertTrue(binding["recipeHash"])
        pin = recipe["hostTools"]["patchelf"]
        self.assertEqual(pin["version"], "0.19.3")
        self.assertEqual(pin["artifactSha256"], RECIPE_ARTIFACT_SHA)
        self.assertEqual(pin["binarySha256"], RECIPE_BINARY_SHA)
        self.assertTrue(pin["artifactUrl"].endswith(
            "/0.19.3/patchelf-0.19.3-x86_64.tar.gz"))
        self.assertTrue(pin["path"].endswith(
            "/host-tools/patchelf-0.19.3/bin/patchelf"))
        for name in ("ripgrep", "zlib"):
            spec = recipe["packages"][name]
            self.assertEqual(spec["attr"], f"s2-{name}")
            self.assertEqual(spec["origin"], name)
            self.assertNotIn("patchelf", spec["tools"])
            self.assertIn("patchelf", spec["hostTools"])
        rg = recipe["packages"]["ripgrep"]
        self.assertTrue(rg["verified"])
        self.assertEqual(rg["class"], "autonomous")
        self.assertEqual(rg["verifiedArches"], ["x86_64", "aarch64"])
        self.assertEqual(rg["run"], "x86_64=51173980232;aarch64=51173980232")
        self.assertIn("x86_64", rg["evidence"])
        self.assertIn("aarch64", rg["evidence"])
        self.assertIn("4KiB", rg["evidence"])
        self.assertIn("51173980232", rg["evidence"])
        self.assertIn("50220527508", rg["evidence"])
        self.assertIn("50218401752", rg["evidence"])
        self.assertIn("50197791076", rg["evidence"])
        self.assertTrue(rg["review"].strip())
        self.assertEqual(set(rg["bindings"]), {"x86_64", "aarch64"})
        rgb = rg["bindings"]
        # Binding completo del artefacto publicado reproducible (run 50218401752)
        # validado por P1 AVD x86_64 4 KiB (run 50220527508) y P1 aarch64 MicroVM
        # 4 KiB (run 51173980232).
        self.assertEqual(
            rgb["x86_64"]["outPath"],
            "/data/data/com.termux/files/usr/nix/store/"
            "5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64")
        self.assertEqual(
            rgb["x86_64"]["narHash"],
            "sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0")
        self.assertEqual(rgb["x86_64"]["recipeHash"],
                         "0d1642a1107fcf45b75f95b1d0bd342f342b587ddc76582d63611bb3cc8e161f")
        self.assertEqual(
            rgb["x86_64"]["transformHash"],
            "23f1f0deb21140e1f801214df1e7de166b68bb44cd18be1a091d16670161edde")
        self.assertEqual(
            rgb["aarch64"]["outPath"],
            "/data/data/com.termux/files/usr/nix/store/"
            "91j125g3pvzlahll2pymaci12xqm8jv5-termux-s2-ripgrep-16.0.0-aarch64")
        self.assertEqual(
            rgb["aarch64"]["narHash"],
            "sha256:0dnmw1dg6qx8yba046bjpk3cm45nsjzn19ydldik1p1cw4ik9f3x")
        self.assertEqual(rgb["aarch64"]["recipeHash"],
                         "0d1642a1107fcf45b75f95b1d0bd342f342b587ddc76582d63611bb3cc8e161f")
        self.assertEqual(rgb["aarch64"]["arch"], "aarch64")
        self.assertEqual(rgb["aarch64"]["version"], "16.0.0")
        self.assertEqual(set(rgb["x86_64"]["scripts"]), {
            "classify-autonomy.py", "s2-adapt.py", "s2-build.py"})
        self.assertEqual(rgb["x86_64"]["scripts"], rgb["aarch64"]["scripts"])
        self.assertEqual(
            rgb["x86_64"]["tools"]["patchelf"]["binarySha256"],
            RECIPE_BINARY_SHA)
        self.assertEqual(rgb["x86_64"]["tools"], rgb["aarch64"]["tools"])
        self.assertEqual(rg["pending"], "")
        zl = recipe["packages"]["zlib"]
        self.assertTrue(zl["verified"])
        self.assertEqual(zl["verifiedArches"], ["x86_64", "aarch64"])
        self.assertEqual(zl["originClass"], "path-adaptable")
        self.assertEqual(zl["class"], "autonomous")
        self.assertEqual(zl["run"], "x86_64=51173980232;aarch64=51173980232")
        self.assertIn("50240735426", zl["evidence"])
        self.assertIn("50222568419", zl["evidence"])
        self.assertIn("50197791076", zl["evidence"])
        self.assertIn("autonomous", zl["evidence"])
        self.assertTrue(zl["review"].strip())
        self.assertEqual(zl["pending"], "")
        self.assertEqual(set(zl["bindings"]), {"x86_64", "aarch64"})
        zlb = zl["bindings"]
        self.assertEqual(
            zlb["x86_64"]["outPath"],
            "/data/data/com.termux/files/usr/nix/store/"
            "i1wq6hq67v6k9993j9z21zhcq1gyyi37-termux-s2-zlib-1.4-x86_64")
        self.assertEqual(
            zlb["x86_64"]["narHash"],
            "sha256:0fgf8m0gcxmphjy35013ydr75q0p362by308h4d6fd9rl3nx5bi2")
        self.assertEqual(
            zlb["x86_64"]["recipeHash"],
            "83c85d749caab8d166779929e18187e9a2dbab502c61fac1178aa400ec01b11c")
        self.assertEqual(
            zlb["aarch64"]["outPath"],
            "/data/data/com.termux/files/usr/nix/store/"
            "dmc9pdh576gflhbz02blbk4yr8176jxj-termux-s2-zlib-1.4-aarch64")
        self.assertEqual(
            zlb["aarch64"]["narHash"],
            "sha256:02s4zdwc57m9ish7wpmcrcb4hfjlzcy9vp7dq189qjz483355bpp")
        self.assertEqual(
            zlb["x86_64"]["transformHash"],
            "23f1f0deb21140e1f801214df1e7de166b68bb44cd18be1a091d16670161edde")
        self.assertEqual(zlb["x86_64"]["arch"], "x86_64")
        self.assertEqual(zlb["aarch64"]["arch"], "aarch64")
        self.assertEqual(zlb["x86_64"]["version"], "1.4")
        self.assertEqual(zlb["aarch64"]["version"], "1.4")
        self.assertEqual(zlb["x86_64"]["scripts"], rgb["x86_64"]["scripts"])
        self.assertEqual(zlb["aarch64"]["scripts"], rgb["aarch64"]["scripts"])
        self.assertEqual(zlb["x86_64"]["tools"], rgb["x86_64"]["tools"])
        self.assertEqual(zlb["aarch64"]["tools"], rgb["aarch64"]["tools"])
        self.assertEqual(rg["closureDeps"], ["pcre2"])
        self.assertEqual(zl["closureDeps"], [])

    def test_bindings_esquema_estricto_y_multiarch(self):
        base = copy.deepcopy(
            s2_mod.load_recipe(RECIPE)["packages"]["ripgrep"])
        binding_x = dict(base["bindings"]["x86_64"])
        binding_a = dict(binding_x, arch="aarch64")
        binding_a["outPath"] = binding_x["outPath"].replace(
            "-x86_64", "-aarch64")
        pkg_ok = {k: v for k, v in base.items()
                  if k not in ("binding", "bindings")}
        pkg_ok["bindings"] = {"x86_64": binding_x, "aarch64": binding_a}
        recipe = s2_mod.validate_recipe({
            "schema": 1, "hostTools": s2_mod.validate_recipe(
                json.loads(RECIPE.read_text()))["hostTools"],
            "packages": {"ripgrep": pkg_ok}})
        self.assertEqual(set(recipe["packages"]["ripgrep"]["bindings"]),
                         {"x86_64", "aarch64"})
        self.assertNotIn("binding", recipe["packages"]["ripgrep"])
        # binding + bindings coexisten
        both = dict(pkg_ok, binding=binding_x)
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {"r": both}})
        # bindings vacío o null
        for empty in ({}, None, []):
            bad = dict(pkg_ok, bindings=empty)
            with self.assertRaises(SystemExit):
                s2_mod.validate_recipe({
                    "schema": 1, "packages": {"r": bad}})
        # clave de arch distinta al binding.arch
        mal = dict(pkg_ok, bindings={"aarch64": binding_x})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({
                "schema": 1, "packages": {"r": mal}})
        # binding null explícito tampoco se acepta
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({
                "schema": 1, "packages": {"r": {"origin": "x",
                                                "binding": None}}})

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
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x", "tools": ["patchelf"]}}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x", "hostTools": ["patchelf"]}}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({
                "schema": 1,
                "hostTools": {"patchelf": {
                    "version": "0.19.3",
                    "artifactUrl": "https://example.invalid/p.tar.gz",
                    "artifactSha256": "a" * 64,
                    "binarySha256": "not-hex",
                    "path": "/opt/patchelf"}},
                "packages": {}})
        with self.assertRaises(SystemExit):
            s2_mod.validate_recipe({"schema": 1, "packages": {
                "x": {"origin": "x", "binding": {"raro": 1}}}})


class AutonomyTests(unittest.TestCase):
    @staticmethod
    def artifact_binding():
        artifact = {
            "outPath": PREFIX + "/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-termux-s2-x-1.0-x86_64",
            "arch": "x86_64",
            "version": "1.0",
            "recipeHash": "a" * 64,
            "transformHash": "b" * 64,
            "scripts": {"s2-build.py": "c" * 64},
            "tools": {"patchelf": {
                "version": "0.19.3",
                "artifactUrl": "https://example.invalid/patchelf.tar.gz",
                "artifactSha256": "d" * 64,
                "binarySha256": "e" * 64,
                "path": "/opt/patchelf"}},
        }
        binding = dict(artifact)
        binding["narHash"] = "sha256:" + "0" * 52
        return artifact, binding

    def resolve(self, artifact=None, actual_nar_hash=None, **spec):
        base = {
            "class": "", "verified": False, "evidence": "", "run": "",
            "review": "", "verifiedArches": None, "binding": {},
        }
        arch = spec.pop("arch", "x86_64")
        base.update(spec)
        return s2_mod.resolve_s2_autonomy(
            base, arch, artifact=artifact, actual_nar_hash=actual_nar_hash)

    def test_sin_evidencia_es_unclassified_o_static(self):
        self.assertEqual(self.resolve(), ("unclassified", None))
        self.assertEqual(self.resolve(**{"class": "path-adaptable"}),
                         ("static:path-adaptable", None))
        self.assertEqual(self.resolve(**{"class": "autonomous"}),
                         ("static:autonomous", None))

    def test_verified_s2_exige_evidencia_run_review_y_binding(self):
        artifact, binding = self.artifact_binding()
        ok = dict(**{"class": "autonomous", "verified": True,
                     "evidence": "run 123", "review": "critico B",
                     "binding": binding})
        self.assertEqual(self.resolve(artifact=artifact, **ok),
                         ("verified-s2", None))
        self.assertEqual(
            self.resolve(artifact=artifact, **{
                "class": "autonomous", "verified": True,
                "run": "run 456", "review": "ok", "binding": binding}),
            ("verified-s2", None))
        for kwargs, needle in (
            ({"class": "autonomous", "verified": True, "review": "ok",
              "binding": binding}, "evidence"),
            ({"class": "autonomous", "verified": True, "evidence": "run 1",
              "binding": binding}, "review"),
            ({"class": "autonomous", "verified": True, "evidence": "  ",
              "review": "ok", "binding": binding}, "evidence"),
            ({"class": "autonomous", "verified": True,
              "evidence": "run 1", "review": "ok"}, "binding"),
        ):
            value, note = self.resolve(artifact=artifact, **kwargs)
            self.assertEqual(value, "static:autonomous")
            self.assertIn(needle, note)

    def test_bindings_multiarch_elige_el_artefacto_de_su_arch(self):
        artifact_x, binding_x = self.artifact_binding()
        artifact_a = dict(artifact_x)
        artifact_a["arch"] = "aarch64"
        artifact_a["outPath"] = artifact_x["outPath"].replace(
            "-x86_64", "-aarch64")
        binding_a = dict(artifact_a)
        binding_a["narHash"] = "sha256:" + "1" * 52
        spec = {
            "class": "autonomous", "verified": True,
            "evidence": "run x", "review": "critico",
            "verifiedArches": ["x86_64", "aarch64"],
        }
        # bindings multiarch: cada arch valida contra su propio artefacto.
        mspec = dict(spec, bindings={
            "x86_64": binding_x, "aarch64": binding_a,
        })
        self.assertEqual(s2_mod.resolve_s2_autonomy(
            mspec, "x86_64", artifact=artifact_x,
            actual_nar_hash=binding_x["narHash"]), ("verified-s2", None))
        self.assertEqual(s2_mod.resolve_s2_autonomy(
            mspec, "aarch64", artifact=artifact_a,
            actual_nar_hash=binding_a["narHash"]), ("verified-s2", None))
        # Un arch sin binding en bindings degrada fail-closed.
        only_x = dict(spec, bindings={"x86_64": binding_x})
        val, note = s2_mod.resolve_s2_autonomy(
            only_x, "aarch64", artifact=artifact_a,
            actual_nar_hash=binding_a["narHash"])
        self.assertEqual(val, "static:autonomous")
        self.assertIn("binding", note)
        # El binding de x86 no vale para aarch64.
        wrong = dict(spec, bindings={"aarch64": binding_x})
        val, note = s2_mod.resolve_s2_autonomy(
            wrong, "aarch64", artifact=artifact_a,
            actual_nar_hash=binding_a["narHash"])
        self.assertEqual(val, "static:autonomous")
        self.assertIn("binding", note)

    def test_binding_invalida_por_artefacto_receta_o_narhash(self):
        artifact, binding = self.artifact_binding()
        base = {
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok", "binding": binding,
        }
        # NarHash real distinto al fijado en la evidencia.
        value, note = self.resolve(
            artifact=artifact, actual_nar_hash="sha256:" + "1" * 52, **base)
        self.assertEqual(value, "static:autonomous")
        self.assertIn("narHash", note)
        # Cambia cualquier campo del artefacto (outPath/receta/scripts/tool).
        for field, new_value in (
            ("outPath", PREFIX + "/nix/store/bbbb-termux-s2-x-1.0-x86_64"),
            ("version", "1.1"),
            ("arch", "aarch64"),
            ("recipeHash", "e" * 64),
            ("transformHash", "f" * 64),
            ("scripts", {"s2-build.py": "1" * 64}),
            ("tools", {"patchelf": {
                "version": "0.18.0",
                "artifactUrl": "https://example.invalid/patchelf.tar.gz",
                "artifactSha256": "2" * 64,
                "binarySha256": "3" * 64,
                "path": "/opt/patchelf"}}),
        ):
            changed = dict(artifact)
            changed[field] = new_value
            value, note = self.resolve(artifact=changed, **base)
            self.assertEqual(value, "static:autonomous", field)
            self.assertIn(field, note)
        # Binding sin narHash también degrada.
        partial = dict(binding)
        del partial["narHash"]
        value, note = self.resolve(
            artifact=artifact, **dict(base, binding=partial))
        self.assertEqual(value, "static:autonomous")
        self.assertIn("narHash", note)

    def test_clases_no_verificables_y_arco(self):
        artifact, binding = self.artifact_binding()
        value, note = self.resolve(artifact=artifact, **{
            "class": "path-adaptable", "verified": True,
            "evidence": "run 1", "review": "ok", "binding": binding})
        self.assertEqual(value, "static:path-adaptable")
        self.assertIn("no verificable", note)
        value, note = self.resolve(artifact=artifact, **{
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok",
            "verifiedArches": ["aarch64"], "binding": binding})
        self.assertEqual(value, "static:autonomous")
        self.assertIn("verifiedArches", note)
        value, _ = self.resolve(artifact=artifact, **{
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok",
            "verifiedArches": ["x86_64"], "binding": binding})
        self.assertEqual(value, "verified-s2")
        value, note = self.resolve(artifact=artifact, **{
            "class": "autonomous", "verified": True,
            "evidence": "run 1", "review": "ok", "binding": binding,
            "verifiedArches": []})
        self.assertEqual(value, "static:autonomous")
        value, note = self.resolve(artifact=artifact, **{
            "class": "magic", "verified": True,
            "evidence": "run 1", "review": "ok", "binding": binding})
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
        cls.recipe = cls.fixture_recipe()

    @staticmethod
    def fixture_recipe(names=("ripgrep", "zlib")):
        recipe = s2_mod.load_recipe(RECIPE)
        recipe["packages"] = {
            k: v for k, v in recipe["packages"].items() if k in names}
        return recipe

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

    def with_matching_binding(self, recipe, arch="x86_64",
                              nar_hash="sha256:" + "0" * 52):
        """Fija el binding al artefacto que produce `recipe` (evidencia ligada)."""
        recipe = copy.deepcopy(recipe)
        data0, _ = self.build(recipe=recipe, arch=arch)
        entry = data0["packages"]["s2-ripgrep"]
        binding = {
            "outPath": entry["outPath"],
            "narHash": nar_hash,
            "arch": arch,
            "version": entry["version"],
            "recipeHash": entry["recipeHash"],
            "transformHash": entry["transformHash"],
            "scripts": entry["scriptSha256"],
            "tools": entry["hostTools"],
        }
        recipe["packages"]["ripgrep"].pop("bindings", None)
        recipe["packages"]["ripgrep"]["binding"] = binding
        return recipe

    def test_bindings_multiarch_end_to_end_en_salida_s2(self):
        def build_arch(arch, recipe):
            packages = fixture_packages()
            for name, item in packages.items():
                item["arch"] = arch
                item["system"] = f"{arch}-android"
            drvs = gen_mod.reconstruct(packages, f"{arch}-android")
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
                recipe=recipe, arch=arch, system=f"{arch}-android",
                scripts_dir=ROOT / "scripts",
                main_programs=gen_mod.MAIN_PROGRAMS)

        base = copy.deepcopy(self.recipe)
        for key, spec in base["packages"].items():
            spec.pop("binding", None)
            spec.pop("bindings", None)
            spec["verified"] = False
            spec["verifiedArches"] = None
        bindings = {}
        for arch in ("x86_64", "aarch64"):
            data0, _ = build_arch(arch, base)
            entry = data0["packages"]["s2-ripgrep"]
            bindings[arch] = {
                "outPath": entry["outPath"],
                "narHash": "sha256:" + ("0" if arch == "x86_64" else "1") * 52,
                "arch": arch,
                "version": entry["version"],
                "recipeHash": entry["recipeHash"],
                "transformHash": entry["transformHash"],
                "scripts": entry["scriptSha256"],
                "tools": entry["hostTools"],
            }
        recipe = copy.deepcopy(base)
        recipe["packages"]["ripgrep"].update({
            "verified": True,
            "verifiedArches": ["x86_64", "aarch64"],
            "evidence": "P1 real fixture", "run": "run-x",
            "review": "revisión fixture", "bindings": bindings,
        })
        for arch in ("x86_64", "aarch64"):
            data, report = build_arch(arch, recipe)
            entry = data["packages"]["s2-ripgrep"]
            self.assertEqual(entry["meta"]["autonomy"], "verified-s2")
            self.assertEqual(entry["binding"], bindings[arch])
            self.assertEqual(entry["binding"]["arch"], arch)
        # Un binding de la arch equivocada degrada fail-closed.
        wrong = copy.deepcopy(recipe)
        wrong["packages"]["ripgrep"]["bindings"] = {
            "aarch64": bindings["x86_64"]}
        data, report = build_arch("aarch64", wrong)
        self.assertEqual(data["packages"]["s2-ripgrep"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertEqual(data["packages"]["s2-ripgrep"]["binding"], {})

    def test_genera_ripgrep_y_zlib_reproducibles(self):
        data, report = self.build()
        self.assertEqual(set(data["packages"]), {"s2-ripgrep", "s2-zlib"})
        self.assertEqual(report["packages"], 2)
        self.assertEqual(report["skipped"], 0)
        self.assertEqual(report["autonomy"]["verified"], 0)
        self.assertEqual(report["autonomy"]["static"], 2)
        self.assertEqual(report["autonomy"]["unclassified"], 0)
        self.assertIn("s2-ripgrep", report["autonomy"]["ignored"])
        self.assertIn("invalidado por binding",
                      report["autonomy"]["ignored"]["s2-ripgrep"])
        self.assertEqual(set(data["scripts"]),
                         {"s2-build.py", "s2-adapt.py", "classify-autonomy.py"})
        self.assertIn("patchelf", data["hostTools"])
        pin = data["hostTools"]["patchelf"]
        self.assertIn("version=0.19.3", pin["content"])
        self.assertIn("artifactSha256=" + RECIPE_ARTIFACT_SHA, pin["content"])
        self.assertIn("binarySha256=" + RECIPE_BINARY_SHA, pin["content"])
        for attr, entry in data["packages"].items():
            self.assertTrue(entry["outPath"].startswith(PREFIX + "/nix/store/"))
            self.assertIn("-termux-s2-", entry["outPath"])
            self.assertTrue(entry["drvPath"].endswith(entry["name"] + ".drv"))
            expected_autonomy = "static:autonomous"
            self.assertEqual(entry["meta"]["autonomy"], expected_autonomy)
            self.assertTrue(entry["meta"]["s2"])
            self.assertIn("patchelf", entry["hostToolNames"])
            self.assertEqual(entry["hostTools"]["patchelf"]["version"], "0.19.3")
            self.assertEqual(entry["hostTools"]["patchelf"]["artifactSha256"],
                             RECIPE_ARTIFACT_SHA)
            self.assertEqual(entry["hostTools"]["patchelf"]["binarySha256"],
                             RECIPE_BINARY_SHA)
            self.assertIn("--patchelf",
                          entry["drvContent"])
            self.assertNotIn("--patchelf auto", entry["drvContent"])
            self.assertIn(entry["hostTools"]["patchelf"]["path"],
                          entry["drvContent"])
            self.assertIn("--patchelf-version", entry["drvContent"])
            self.assertIn("--patchelf-artifact-sha256", entry["drvContent"])
            self.assertIn("--patchelf-binary-sha256", entry["drvContent"])
            self.assertIn(RECIPE_ARTIFACT_SHA, entry["drvContent"])
            self.assertIn(RECIPE_BINARY_SHA, entry["drvContent"])
            self.assertEqual(entry["transform"],
                             self.fixture_recipe()["packages"][
                                 "ripgrep"]["transform"] if attr == "s2-ripgrep"
                             else self.fixture_recipe()["packages"][
                                 "zlib"]["transform"])
            self.assertTrue(entry["recipeHash"])
            self.assertTrue(entry["transformHash"])
            self.assertEqual(set(entry["scriptSha256"]),
                             {"s2-build.py", "s2-adapt.py", "classify-autonomy.py"})
            # El .drv declara origen, cierre, pins host y scripts.
            for path in entry["inputDrvPaths"].values():
                self.assertIn(path, entry["drvContent"])
            for path in entry["scriptStorePaths"].values():
                self.assertIn(path, entry["drvContent"])
            for path in entry["hostToolStorePaths"].values():
                self.assertIn(path, entry["drvContent"])
            self.assertIn(entry["originDrvPath"], entry["inputDrvPaths"].values())
            # El pin hostTool es un inputSrc de texto determinista.
            for name in entry["hostToolNames"]:
                h = data["hostTools"][name]
                expected = s2_mod.make_store_path(
                    "text", "sha256:" + hashlib.sha256(
                        h["content"].encode()).hexdigest(), h["file"])
                self.assertEqual(h["storePath"], expected)
                self.assertEqual(entry["hostToolStorePaths"][name],
                                 h["storePath"])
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
        self.assertNotIn("patchelf", rg["inputDrvAttrs"])
        self.assertEqual(rg["tools"], [])
        self.assertIn("ripgrep", rg["inputDrvAttrs"])
        self.assertEqual(rg["closureLibs"],
                         [self.drvs["pcre2"]["out_path"] + "/lib"])
        self.assertEqual(rg["meta"]["mainProgram"], "rg")
        self.assertEqual(data["packages"]["s2-zlib"]["closureLibs"], [])
        self.assertEqual(data["packages"]["s2-zlib"]["meta"]["autonomy"],
                         "static:autonomous")
        # Determinismo entre generaciones.
        data2, _ = self.build()
        self.assertEqual(json.dumps(data, sort_keys=True),
                         json.dumps(data2, sort_keys=True))

    def test_cambio_de_receta_cambia_outpath(self):
        data1, _ = self.build()
        recipe = self.fixture_recipe()
        recipe["packages"]["ripgrep"]["transform"]["rpathMode"] = "origin"
        data2, _ = self.build(recipe=recipe)
        self.assertNotEqual(data1["packages"]["s2-ripgrep"]["outPath"],
                            data2["packages"]["s2-ripgrep"]["outPath"])
        self.assertEqual(data1["packages"]["s2-zlib"]["outPath"],
                         data2["packages"]["s2-zlib"]["outPath"])

    def test_cambio_zlib_no_afecta_derivacion_ripgrep(self):
        data1, _ = self.build()
        recipe = self.fixture_recipe()
        recipe["packages"]["zlib"]["class"] = "autonomous"
        recipe["packages"]["zlib"]["pending"] = "otro texto"
        data2, _ = self.build(recipe=recipe)
        rg1 = data1["packages"]["s2-ripgrep"]
        rg2 = data2["packages"]["s2-ripgrep"]
        for field in ("outPath", "drvPath", "recipeHash", "transformHash",
                      "scriptSha256", "hostTools"):
            self.assertEqual(rg1[field], rg2[field], field)
        self.assertEqual(data1["packages"]["s2-zlib"]["outPath"],
                         data2["packages"]["s2-zlib"]["outPath"])

    def test_origen_o_dep_ausente_se_omite(self):
        recipe = self.fixture_recipe()
        recipe["packages"]["ripgrep"]["closureDeps"] = ["no-existe"]
        data, report = self.build(recipe=recipe)
        self.assertIn("s2-zlib", data["packages"])
        self.assertNotIn("s2-ripgrep", data["packages"])
        self.assertEqual(report["skipped"], 1)
        self.assertIn("no-existe", report["skippedDetail"]["ripgrep"])

    def test_verified_s2_solo_con_receta_completa(self):
        recipe = self.fixture_recipe()
        recipe["packages"]["ripgrep"].update({
            "class": "autonomous", "verified": True,
            "evidence": "run 999", "run": "run 999",
            "review": "critico modo B", "verifiedArches": ["x86_64"],
        })
        recipe = self.with_matching_binding(recipe)
        data, report = self.build(recipe=recipe)
        self.assertEqual(
            data["packages"]["s2-ripgrep"]["meta"]["autonomy"], "verified-s2")
        self.assertEqual(
            data["packages"]["s2-ripgrep"]["meta"]["s2Run"], "run 999")
        self.assertEqual(data["packages"]["s2-zlib"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertEqual(report["autonomy"]["verified"], 1)
        # La misma receta en aarch64 sin evidencia de esa arch no promete.
        data_arm, report_arm = self.build(recipe=recipe, arch="aarch64")
        self.assertEqual(
            data_arm["packages"]["s2-ripgrep"]["meta"]["autonomy"],
            "static:autonomous")
        self.assertIn("s2-ripgrep", report_arm["autonomy"]["ignored"])

    def test_cambios_en_herramienta_version_o_scripts_invalidan_verified_s2(self):
        base_recipe = self.fixture_recipe()
        base_recipe["packages"]["ripgrep"].update({
            "class": "autonomous", "verified": True,
            "evidence": "run 999", "run": "run 999",
            "review": "critico modo B", "verifiedArches": ["x86_64"],
        })
        base_recipe = self.with_matching_binding(base_recipe)
        data, _ = self.build(recipe=base_recipe)
        self.assertEqual(data["packages"]["s2-ripgrep"]["meta"]["autonomy"],
                         "verified-s2")
        base_entry = data["packages"]["s2-ripgrep"]
        # Cambia la herramienta fijada (binarySha): cambia pin/outPath y degrada.
        recipe_tool = copy.deepcopy(base_recipe)
        recipe_tool["hostTools"]["patchelf"]["binarySha256"] = "1" * 64
        data_tool, report_tool = self.build(recipe=recipe_tool)
        self.assertEqual(data_tool["packages"]["s2-ripgrep"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertNotEqual(data_tool["packages"]["s2-ripgrep"]["outPath"],
                            base_entry["outPath"])
        self.assertIn("s2-ripgrep", report_tool["autonomy"]["ignored"])
        # Cambia la versión del origen (fixture): degrada por binding.version.
        packages = fixture_packages()
        packages["ripgrep"]["version"] = "16.0.1"
        drvs = gen_mod.reconstruct(packages, "x86_64-android")
        exposed = {
            s2_mod.sanitize_attr(name): {
                "attr": s2_mod.sanitize_attr(name),
                "aptName": name,
                "outPath": info["out_path"],
                "drvPath": info["drv_path"],
            }
            for name, info in drvs.items()
        }
        data_ver, report_ver = s2_mod.build_s2_packages(
            packages=packages, drvs=drvs, exposed_s1=exposed,
            recipe=base_recipe, arch="x86_64", system="x86_64-android",
            scripts_dir=ROOT / "scripts",
            main_programs=gen_mod.MAIN_PROGRAMS)
        self.assertEqual(data_ver["packages"]["s2-ripgrep"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertIn("s2-ripgrep", report_ver["autonomy"]["ignored"])
        # Cambia un script versionado: cambia outPath/scriptSha y degrada.
        with tempfile.TemporaryDirectory() as tmp:
            scripts_dir = Path(tmp)
            for name in s2_mod.S2_SCRIPTS:
                content = (ROOT / "scripts" / name).read_text(encoding="utf-8")
                if name == "s2-build.py":
                    content += "# cambio de prueba\n"
                (scripts_dir / name).write_text(content, encoding="utf-8")
            data_script, report_script = s2_mod.build_s2_packages(
                packages=fixture_packages(), drvs=self.drvs,
                exposed_s1=self.exposed, recipe=base_recipe, arch="x86_64",
                system="x86_64-android", scripts_dir=scripts_dir,
                main_programs=gen_mod.MAIN_PROGRAMS)
        self.assertEqual(
            data_script["packages"]["s2-ripgrep"]["meta"]["autonomy"],
            "static:autonomous")
        self.assertIn("s2-ripgrep", report_script["autonomy"]["ignored"])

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

    def fixture_recipe_file(self):
        recipe = s2_mod.load_recipe(RECIPE)
        recipe["packages"] = {
            k: v for k, v in recipe["packages"].items()
            if k in ("ripgrep", "zlib")}
        path = self.dir / "s2-recipe.json"
        path.write_text(json.dumps(recipe))
        return path

    def test_gen_flake_con_s2_no_rompe_s1(self):
        out = self.dir / "flake"
        report = gen_mod.generate(
            self.pj, "x86_64", self.cat, out, "2026-01-01T00:00:00Z",
            s2_packages=self.fixture_recipe_file())
        self.assertEqual(report["packages"], 5)
        self.assertEqual(report["s2"]["packages"], 2)
        self.assertEqual(report["s2"]["skipped"], 0)
        self.assertEqual(report["s2"]["autonomy"]["verified"], 0)
        self.assertEqual(report["s2"]["autonomy"]["static"], 2)
        self.assertEqual(report["s2"]["autonomy"]["unclassified"], 0)
        catalog = json.loads((out / "catalog.json").read_text())
        self.assertNotIn("s2-ripgrep", catalog["packages"])
        self.assertIn("ripgrep", catalog["packages"])
        self.assertEqual(
            catalog["packages"]["ripgrep"]["meta"]["autonomy"], "unclassified")
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(set(s2["packages"]), {"s2-ripgrep", "s2-zlib"})
        self.assertEqual(s2["system"], "x86_64-android")
        self.assertIn("scripts", s2)
        self.assertIn("hostTools", s2)
        self.assertEqual(
            s2["packages"]["s2-ripgrep"]["meta"]["autonomy"],
            "static:autonomous")
        self.assertEqual(
            s2["packages"]["s2-zlib"]["meta"]["autonomy"],
            "static:autonomous")
        # packages.tsv (índice S1 de pkg) no incluye attrs S2.
        index = (out / "packages.tsv").read_text()
        self.assertIn("ripgrep\tripgrep\t", index)
        self.assertNotIn("s2-ripgrep", index)
        s2_index = (out / "s2-packages.tsv").read_text()
        self.assertIn("s2-ripgrep\tripgrep\t", s2_index)
        self.assertIn("s2-zlib\tzlib\t", s2_index)
        flake = (out / "flake.nix").read_text()
        for needle in ("s2Data", "s2Scripts", "s2HostTools", "mkS2Pkg",
                       "s2Aliases", "basePackages = s1Packages // s2Packages;",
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
        # Primer cálculo para ligar el binding al artefacto exacto.
        data0, _ = s2_mod.build_s2_packages(
            packages=self.packages, drvs=self.drvs,
            exposed_s1={
                s2_mod.sanitize_attr(n): {
                    "attr": s2_mod.sanitize_attr(n), "aptName": n,
                    "outPath": self.drvs[n]["out_path"],
                    "drvPath": self.drvs[n]["drv_path"]}
                for n in self.packages},
            recipe=s2_mod.load_recipe(RECIPE), arch="x86_64",
            system="x86_64-android", scripts_dir=ROOT / "scripts",
            main_programs=gen_mod.MAIN_PROGRAMS)
        entry = data0["packages"]["s2-ripgrep"]
        recipe["packages"]["ripgrep"].pop("bindings", None)
        recipe["packages"]["ripgrep"]["binding"] = {
            "outPath": entry["outPath"],
            "narHash": "sha256:" + "0" * 52,
            "arch": "x86_64",
            "version": entry["version"],
            "recipeHash": entry["recipeHash"],
            "transformHash": entry["transformHash"],
            "scripts": entry["scriptSha256"],
            "tools": entry["hostTools"],
        }
        recipe_path = self.dir / "recipe-verified.json"
        recipe_path.write_text(json.dumps(recipe))
        out = self.dir / "flake-verified"
        report = gen_mod.generate(self.pj, "x86_64", self.cat, out,
                                  "2026-01-01T00:00:00Z",
                                  s2_packages=recipe_path)
        self.assertEqual(report["s2"]["autonomy"]["verified"], 1)
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(
            s2["packages"]["s2-ripgrep"]["meta"]["autonomy"], "verified-s2")
        self.assertEqual(
            s2["packages"]["s2-zlib"]["meta"]["autonomy"],
            "static:autonomous")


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

    def run_build(self, origin: Path, out: Path, extra_args=()):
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
            *extra_args,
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

    def test_build_patchelf_fijado_por_pin_y_sin_auto(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            origin = tmp / "origin"
            origin.mkdir()
            self.make_origin(origin)
            stub = tmp / "patchelf"
            stub.write_text(
                "#!/bin/sh\n"
                "if [ \"${1:-}\" = --version ]; then echo 'patchelf 0.19.3'; exit 0; fi\n"
                "exit 2\n", encoding="utf-8")
            os.chmod(stub, 0o755)
            stub_sha = hashlib.sha256(stub.read_bytes()).hexdigest()
            artifact_sha = "a" * 64
            pin = tmp / "host-tool-patchelf.pin"
            pin.write_text(
                "schema=1\n"
                "name=patchelf\n"
                "version=0.19.3\n"
                "artifactUrl=https://example.invalid/patchelf.tar.gz\n"
                f"artifactSha256={artifact_sha}\n"
                f"binarySha256={stub_sha}\n"
                f"path={stub}\n", encoding="utf-8")
            out = tmp / "out"
            proc = self.run_build(origin, out, [
                "--patchelf", str(stub), "--host-tool-pin", str(pin),
                "--patchelf-version", "0.19.3",
                "--patchelf-artifact-sha256", artifact_sha,
                "--patchelf-binary-sha256", stub_sha])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            meta = (out / "nix-support" / "termux-s2").read_text()
            for line in (
                    "host_tool.patchelf.version=0.19.3",
                    f"host_tool.patchelf.artifact_sha256={artifact_sha}",
                    f"host_tool.patchelf.binary_sha256={stub_sha}",
                    f"host_tool.patchelf.path={stub}",
                    f"host_tool.patchelf.pin_sha256="):
                self.assertIn(line, meta)
            self.assertIn('"binarySha256Actual"', proc.stderr)
            self.assertIn('"binarySha256":', proc.stderr)
            self.assertIn('"0.19.3"', proc.stderr)
            # `auto`/PATH está prohibido siempre.
            proc_auto = self.run_build(origin, tmp / "out-auto", [
                "--patchelf", "auto", "--host-tool-pin", str(pin)])
            self.assertNotEqual(proc_auto.returncode, 0)
            self.assertIn("auto", proc_auto.stderr)
            # Sin pin de identidad fijada también falla.
            proc_nopin = self.run_build(origin, tmp / "out-nopin", [
                "--patchelf", str(stub)])
            self.assertNotEqual(proc_nopin.returncode, 0)
            self.assertIn("--host-tool-pin", proc_nopin.stderr)
            # Stub con `--version` correcto pero sha256 de binario distinto:
            # el pin manda y el build falla antes de usar la herramienta.
            pin_bad_hash = tmp / "host-tool-patchelf-hash.pin"
            pin_bad_hash.write_text(pin.read_text().replace(
                f"binarySha256={stub_sha}", f"binarySha256={'b' * 64}"),
                encoding="utf-8")
            proc_hash = self.run_build(origin, tmp / "out-hash", [
                "--patchelf", str(stub), "--host-tool-pin", str(pin_bad_hash)])
            self.assertNotEqual(proc_hash.returncode, 0)
            self.assertIn("binarySha256", proc_hash.stderr)
            # Versión distinta a la fijada falla.
            pin_bad = tmp / "host-tool-patchelf-bad.pin"
            pin_bad.write_text(pin.read_text().replace(
                "version=0.19.3", "version=0.18.0"), encoding="utf-8")
            proc_ver = self.run_build(origin, tmp / "out-ver", [
                "--patchelf", str(stub), "--host-tool-pin", str(pin_bad)])
            self.assertNotEqual(proc_ver.returncode, 0)
            self.assertIn("reporta", proc_ver.stderr)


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
            transform = {}
            transform_hash = s2_mod.sha256_hex(
                s2_mod._canonical_json(transform).encode())
            script_name = "s2-build.py"
            script_content = "print('demo')\n"
            script_sha = hashlib.sha256(script_content.encode()).hexdigest()
            script_store = s2_mod.text_store_path(
                script_name, script_content, store_dir=str(store))
            drv_content = f'Derive([{script_store}])'
            drv.write_text(drv_content, encoding="utf-8")
            s2_json = tmp / "s2-packages.json"
            entry = {
                "attr": "s2-demo", "recipe": "demo",
                "origin": "demo", "arch": "x86_64", "version": "1.0",
                "system": "x86_64-android",
                "outPath": str(out), "drvPath": str(drv),
                "drvContent": drv_content,
                "inputDrvAttrs": [], "inputDrvPaths": {},
                "scriptStorePaths": {script_name: script_store},
                "scriptSha256": {script_name: script_sha},
                "hostTools": {}, "hostToolStorePaths": {},
                "transform": transform,
                "transformHash": transform_hash,
                "recipeHash": "",
                "binding": {},
                "closureDeps": [], "tools": [],
                "meta": {"autonomy": "unclassified"},
            }
            recipe_core = {
                "schema": 1, "key": "demo", "attr": "s2-demo",
                "origin": "demo", "closureDeps": [], "tools": [],
                "hostTools": {}, "transform": transform,
            }
            recipe_hash = s2_mod.sha256_hex(
                s2_mod._canonical_json(recipe_core).encode())
            entry["recipeHash"] = recipe_hash
            s2_json.write_text(json.dumps({
                "schema": 1, "arch": "x86_64", "system": "x86_64-android",
                "storeDir": str(store),
                "scripts": {script_name: {
                    "name": script_name, "content": script_content,
                    "sha256": script_sha, "storePath": script_store}},
                "packages": {"s2-demo": entry}}))
            fake_nix_store = tmp / "fake-nix-store"
            fake_nix_store.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "args = sys.argv[1:]\n"
                "if '--hash' in args:\n"
                "    print('sha256:' + '0' * 52)\n"
                "else:\n"
                f"    print({str(store)!r} + '/cccccccccccccccccccccccccccccccc-dep')\n")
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
            self.assertEqual(doc["narHash"], "sha256:" + "0" * 52)
            self.assertTrue(doc["references"])
            self.assertEqual(doc["recipeHash"], recipe_hash)
            self.assertEqual(doc["transformHash"], transform_hash)
            self.assertFalse(doc["bindingMatches"])
            # Si el outPath no coincide falla.
            cmd_bad = list(cmd)
            cmd_bad[cmd_bad.index("--out-path") + 1] = str(store / "otro")
            proc_bad = subprocess.run(cmd_bad, capture_output=True, text=True,
                                      cwd=ROOT)
            self.assertNotEqual(proc_bad.returncode, 0)
            self.assertIn("outPath", proc_bad.stderr)
            # recipeHash/transformHash se recalculan: un valor falso falla.
            tampered = copy.deepcopy(entry)
            tampered["recipeHash"] = "a" * 64
            s2_json.write_text(json.dumps({
                "schema": 1, "arch": "x86_64", "system": "x86_64-android",
                "storeDir": str(store),
                "scripts": {script_name: {
                    "name": script_name, "content": script_content,
                    "sha256": script_sha, "storePath": script_store}},
                "packages": {"s2-demo": tampered}}))
            proc_recipe = subprocess.run(cmd, capture_output=True, text=True,
                                         cwd=ROOT)
            self.assertNotEqual(proc_recipe.returncode, 0)
            self.assertIn("recipeHash", proc_recipe.stderr)
            # content de script manipulado => hash/storePath no coinciden.
            tampered_script = copy.deepcopy(entry)
            tampered_doc = {
                "schema": 1, "arch": "x86_64", "system": "x86_64-android",
                "storeDir": str(store),
                "scripts": {script_name: {
                    "name": script_name, "content": "print('otro')\n",
                    "sha256": script_sha, "storePath": script_store}},
                "packages": {"s2-demo": tampered_script}}
            s2_json.write_text(json.dumps(tampered_doc))
            proc_script = subprocess.run(cmd, capture_output=True, text=True,
                                         cwd=ROOT)
            self.assertNotEqual(proc_script.returncode, 0)
            self.assertIn("script", proc_script.stderr)
            # verified-s2 con binding incorrecto falla la verificación.
            verified = copy.deepcopy(entry)
            verified["meta"]["autonomy"] = "verified-s2"
            verified["binding"] = {
                "outPath": str(out), "narHash": "sha256:" + "1" * 52,
                "arch": "x86_64", "version": "1.0",
                "recipeHash": recipe_hash,
                "transformHash": transform_hash,
                "scripts": {script_name: script_sha}, "tools": {},
            }
            s2_json.write_text(json.dumps({
                "schema": 1, "arch": "x86_64", "system": "x86_64-android",
                "storeDir": str(store),
                "scripts": {script_name: {
                    "name": script_name, "content": script_content,
                    "sha256": script_sha, "storePath": script_store}},
                "packages": {"s2-demo": verified}}))
            proc_bind = subprocess.run(cmd, capture_output=True, text=True,
                                       cwd=ROOT)
            self.assertNotEqual(proc_bind.returncode, 0)
            self.assertIn("binding", proc_bind.stderr)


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
            "MANIFEST_BASENAME=${MANIFEST_BASENAME:-s2-manifest}",
            "MANIFEST=$WORK/${MANIFEST_BASENAME}-$ARCH.json",
            "CACHE_SOURCE=${CACHE_SOURCE:-s2-$ARCH}",
            '--source "$CACHE_SOURCE"', "LOCAL_ONLY", "S2_TAG",
            "release_asset_names", "upload_asset", "download_asset",
        ):
            self.assertIn(needle, text)
        # Orden: NAR antes que el índice actualizado; índice antes del manifiesto.
        self.assertLess(text.index("# 4) Subir NAR"), text.index("# 5) Índice actualizado"))
        self.assertLess(text.index("# 5) Índice actualizado"), text.index("# 6) Manifiesto"))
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
            "PATCHELF_VERSION=0.19.3",
            "PATCHELF_ARTIFACT_SHA256=38861b171079e440b25ac86483284f690d0ee7921dba98b0c8fe04a9b0a11667",
            "PATCHELF_BINARY_SHA256=3acab15a88e5150b394a051fa573a0bc4faf354decfa8710c901bfa1a051ed56",
            "patchelf-$PATCHELF_VERSION-x86_64.tar.gz",
            "hostTools.patchelf.path", "artifactSha256", "binarySha256",
            "s2-reproducibility", "s2-verify-repro", "freshStoreAndState",
            "narHash", "hostToolStorePaths",
            "--require-class \"$expected_class\"",
            "tests.test_s2_adapt",
            "--option substitute false", "--option substituters ''",
            "pre_realize_s1_for", "pre-realizar input S1",
            "ya existía antes del build 1",
            "ya existía antes del build 2",
            "s2SubstituteDisabled", "s2BuilderExecutedInBothBuilds",
            "s1PreRealizedInEachCleanStore", "preExistingOutPathChecked",
            "expected_out_for",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("apt-get install -y -qq patchelf", text)
        self.assertNotIn("$PREFIX/bin/patchelf", text)
        self.assertNotIn("PATCHELF_SOURCE_SHA256", text)
        self.assertNotIn("patchelf-0.19.3.tar.gz", text)
        self.assertIn('nix copy --to "file://$cache_dir" "${outs[@]}"', text)
        self.assertNotIn("nix copy --no-recursive", text)
        self.assertNotIn("git push", text)
        self.assertNotIn("android-emulator", text)

    def test_workflow_s2_package_publicacion_solo_dispatch_explicito(self):
        """Un push o un dispatch con publish=false nunca publican."""
        text = WORKFLOW.read_text(encoding="utf-8")
        publish_cond = (
            "${{ github.event_name == 'workflow_dispatch' "
            "&& inputs.publish == true }}"
        )
        self.assertNotIn("github.event_name == 'push'", text)
        self.assertNotIn("|| inputs.publish", text)
        self.assertEqual(text.count(publish_cond), 2)
        self.assertIn("default: false", text)
        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml is not None:
            doc = yaml.safe_load(text)
            root = doc.get("on", doc.get(True))
            self.assertIn("push", root)
            self.assertIn("workflow_dispatch", root)
            publish_input = root["workflow_dispatch"]["inputs"]["publish"]
            self.assertIs(publish_input["default"], False)
            self.assertEqual(publish_input["type"], "boolean")
            # La validación y la construcción automáticas siguen activas.
            self.assertNotIn("if", doc["jobs"]["validate"])
            self.assertNotIn("if", doc["jobs"]["build"])
            build_steps = doc["jobs"]["build"]["steps"]
            guarded = {
                step.get("name"): step.get("if")
                for step in build_steps
                if step.get("name") in {
                    "Firmar y publicar cache S2",
                    "Marcar publicación",
                }
            }
            self.assertEqual(
                set(guarded),
                {"Firmar y publicar cache S2", "Marcar publicación"},
            )
            for cond in guarded.values():
                self.assertEqual(cond, publish_cond)
            for step in build_steps:
                run = step.get("run", "")
                if "publish-s2.sh" in run or "nix store sign" in run:
                    self.assertEqual(step.get("if"), publish_cond)
            self.assertEqual(
                doc["jobs"]["pages"]["if"],
                "${{ github.event_name == 'workflow_dispatch' "
                "&& inputs.publish == true "
                "&& needs.build.outputs.published == 'true' }}",
            )

    def test_android_s2_p1_publicado_estatico(self):
        script = ROOT / "ci" / "android-s2.sh"
        self.assertTrue(script.is_file())
        proc = subprocess.run(["bash", "-n", str(script)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = script.read_text(encoding="utf-8")
        for needle in (
            "P1-publicado", 'pub_attr="s2-ripgrep"',
            "s2-packages.json", "s2-packages.tsv",
            'nix eval --raw "termux#$pub_attr.outPath"',
            'nix build --no-link --print-out-paths \\\n                "termux#$pub_attr"',
            'check_adapted "published-ripgrep" "$PUB_RG_OUT"',
            "nix store verify --sigs-needed 1",
            "published-p1-gcroot", "P1 GC publicado",
            "published-profile-add.log", "published-profile-rollback.log",
            "published-profile-remove.log", "published-refs.json",
            "env -i HOME=\"$run_home\" TMPDIR=\"$run_tmp\"",
            "PATH=/system/bin", ".deb",
            'pub_zlib_attr="s2-zlib"', "P1 publicado zlib",
            "P1 GC publicado zlib", "s2-ztest-pub",
            "published-zlib-refs.json",
            "termux#$pub_zlib_attr.outPath",
        ):
            self.assertIn(needle, text)
        # SKIP honesto cuando el flake publicado no expone el attr, y FAIL si
        # está expuesto y falla.
        skip_needle = "skip \"P1 publicado: el flake publicado no expone"
        self.assertIn(skip_needle, text)
        self.assertIn('bad "P1 publicado:', text)
        self.assertLess(
            text.index(skip_needle),
            text.index('nix eval --raw "termux#$pub_attr.outPath"'))
        self.assertLess(
            text.index('nix eval --raw "termux#$pub_attr.outPath"'),
            text.index('nix build --no-link --print-out-paths \\\n                "termux#$pub_attr"'))
        # La fase de GC existente comprueba también el output publicado.
        self.assertIn("P1 GC publicado: conserva termux#s2-ripgrep con root tras GC",
                      text)
        self.assertIn("P1 GC publicado: el output publicado sigue ejecutando tras GC con root",
                      text)

    def test_docs_s2_packages_cubren_diseño_y_transicion(self):
        text = DOCS.read_text(encoding="utf-8")
        for needle in (
            "Derivación reproducible S2", "inputDrvs", "inputSrcs",
            "nix-support/termux-s2", "s2-ripgrep", "s2-zlib",
            "verified-s2", "publish-s2.sh", "s2-package.yml",
            "termux-nix-activate", "termux-nix-profile-hook",
            "is_s2_package", "complete_closure", "conviven",
            "s2-packages.json", "s2-packages.tsv", "fail-closed",
            "50197791076", "s2-ripgrep", "s2-zlib", "x86_64 4 KiB",
            "binarySha256", "substitute false", "nix copy --to",
            "artifactSha256", "50217416621", "static:autonomous",
            "P1-publicado", "termux#s2-ripgrep",
            "nix store verify --sigs-needed 1",
            "50220527508", "50218401752", "50222568419", "5l6kwj5i",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("nix copy --no-recursive", text)

    def test_termux_nix_s2_subcomando_y_alias_flake(self):
        script = ROOT / "scripts" / "termux-nix"
        proc = subprocess.run(["bash", "-n", str(script)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = script.read_text(encoding="utf-8")
        for needle in ("cmd_s2()", "s2) cmd_s2", "profiles/s2",
                       "nix profile add --profile", "s2 help",
                       "''|.|..|*[!A-Za-z0-9+._-]*)"):
            self.assertIn(needle, text)
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["PREFIX"] = tmp
            for bad in (".", ".."):
                proc_bad = subprocess.run(
                    ["bash", str(script), "s2", "install", bad],
                    capture_output=True, text=True, env=env)
                self.assertNotEqual(proc_bad.returncode, 0)
                self.assertIn("inválido", proc_bad.stderr)
        # El flake expone alias opt-in separado sin tocar packages S1.
        gen = (ROOT / "scripts" / "gen-flake.py").read_text(encoding="utf-8")
        for needle in ("s2Aliases", "s2Packages.${system} = s2Packages;",
                       "s2Aliases.${system} = s2Aliases;",
                       "basePackages = s1Packages // s2Packages;"):
            self.assertIn(needle, gen)


if __name__ == "__main__":
    unittest.main()
