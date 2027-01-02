#!/usr/bin/env python3
"""Tests de Recipe v4: toolchain inmutable, serialización y compatibilidad."""
import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONVERTER = ROOT / "scripts" / "termux-apt-to-nix.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
RECIPE_V4 = ROOT / "scripts" / "termux-recipe-v4.py"
TOOLCHAIN_SCRIPT = ROOT / "scripts" / "recipe-v4-toolchain.py"
MANIFEST_X86 = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
MANIFEST_ARM = ROOT / "toolchains" / "recipe-v4" / "aarch64.json"
PREFIX = "/data/data/com.termux/files/usr"
STORE = PREFIX + "/nix/store"

INDEX = """\
Package: alpha
Architecture: x86_64
Version: 1.0
Depends: beta
Filename: pool/main/a/alpha/alpha_1.0_x86_64.deb
SHA256: aa

Package: beta
Architecture: x86_64
Version: 2.0
Filename: pool/main/b/beta/beta_2.0_x86_64.deb
SHA256: bb
"""

# Identidades históricas previas a Recipe v4 (regresión obligatoria).
HIST = {
    1: ("y7iq9ssf5w6qm9iww1r7nvzr6dwxqidn-termux-alpha-1.0-x86_64",
        "jlc4pijl7nm5r18kmk9a1gk2bk33cs1f-termux-beta-2.0-x86_64",
        "wdjpinz0sh2mbqc0js7nj0w68ld3692a-termux-alpha-1.0-x86_64.drv"),
    2: ("pn036lisqx0fhdkyzhxshxcx0w73k0kq-termux-alpha-1.0-x86_64",
        "1vzbi69f9l1acd5iraj7d1lg1vhybasd-termux-beta-2.0-x86_64",
        "47y25vfcg112xhvz2zr6rd8662jnb2iz-termux-alpha-1.0-x86_64.drv"),
    3: ("av16qjkyb2q0dzygjbhrzc69y0cmjilx-termux-alpha-1.0-x86_64",
        "qy770gc82qax3flyfmw734q66hzqwi09-termux-beta-2.0-x86_64",
        "x1fcal3jqgy10jwv2mk3h7cfg2agvc2p-termux-alpha-1.0-x86_64.drv"),
}


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RecipeV4ToolchainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv4 = load_mod("recipe_v4", RECIPE_V4)
        cls.gen = load_mod("gen_flake_v4", GEN_FLAKE)
        cls.conv = load_mod("converter_v4", CONVERTER)
        cls.mx = json.loads(MANIFEST_X86.read_text())
        cls.ma = json.loads(MANIFEST_ARM.read_text())

    def test_manifiestos_validos_y_digest_reproducible(self):
        for path, arch, count in ((MANIFEST_X86, "x86_64", 54),
                                   (MANIFEST_ARM, "aarch64", 54)):
            m = self.rv4.load_toolchain(path, arch=arch)
            self.assertEqual(m["schema"], 1)
            self.assertEqual(m["recipeVersion"], 4)
            self.assertEqual(m["arch"], arch)
            self.assertEqual(m["system"], f"{arch}-android")
            self.assertEqual(len(m["components"]), count)
            self.assertEqual(
                m["toolchainDigest"],
                self.rv4.compute_toolchain_digest(m))
            self.assertEqual(
                m["toolchainId"],
                self.rv4.compute_toolchain_id(m))
            self.assertEqual(m["bootstrapBoundary"]["independentOfRecipeV4"],
                             True)
            self.assertEqual(m["bootstrapBoundary"]["constructedWith"],
                             "scripts/termux-apt-to-nix.py --recipe-version 1")
        # Todos los componentes llevan la ruta bajo el store declarado y la
        # cadena de bootstrap no usa Recipe v4.
        for c in self.mx["components"].values():
            self.assertTrue(c["outPath"].startswith(STORE + "/"))
            self.assertTrue(c["drvPath"].startswith(STORE + "/"))
            self.assertNotIn("Recipe v4", c["drvContent"])
        self.assertNotEqual(self.mx["toolchainDigest"],
                            self.ma["toolchainDigest"])

    def test_toolchain_falla_cerrado(self):
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.load_toolchain(MANIFEST_X86, arch="aarch64")
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.load_toolchain(None)
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.load_toolchain(ROOT / "no-existe.json")

        def bad(mut):
            m = copy.deepcopy(self.mx)
            mut(m)
            with self.assertRaises(self.rv4.RecipeV4Error):
                self.rv4.validate_toolchain(m)

        bad(lambda m: m.__setitem__("schema", 2))
        bad(lambda m: m.__setitem__("recipeVersion", 3))
        bad(lambda m: m.__setitem__("arch", "riscv64"))
        bad(lambda m: m.__setitem__("system", "aarch64-android"))
        bad(lambda m: m.__setitem__("storeDir", "/nix/store"))
        bad(lambda m: m.__setitem__("toolchainDigest", "sha256:" + "0" * 64))
        bad(lambda m: m.__setitem__("toolchainId", "otro"))
        bad(lambda m: m["tools"].__setitem__("bash", "coreutils"))
        bad(lambda m: m["tools"].pop("sed"))
        bad(lambda m: m["components"].pop("bash"))
        bad(lambda m: m["components"]["bash"].__setitem__(
            "outPath", "/tmp/bash"))
        bad(lambda m: m["components"]["bash"].__setitem__(
            "arch", "aarch64"))
        bad(lambda m: m["components"]["bash"].__setitem__(
            "hashInput", "xyz"))
        bad(lambda m: m["components"]["bash"].__setitem__(
            "debSha256", "no-hex"))
        bad(lambda m: m["components"]["bash"].__setitem__(
            "drvContent", "no-derive"))
        bad(lambda m: m["components"]["attr"].__setitem__(
            "outPath", m["components"]["bash"]["outPath"]))
        # Un mano alterado invalida el digest.
        bad(lambda m: m["components"]["bash"].__setitem__(
            "version", "0.0"))

    def test_script_usa_solo_herramientas_inmutables(self):
        pkg = {"pname": "alpha", "version": "1.0", "arch": "x86_64",
               "url": "https://example.invalid/alpha.deb", "sha256": "aa",
               "recipe_version": 4,
               "toolchainId": self.mx["toolchainId"],
               "toolchainDigest": self.mx["toolchainDigest"]}
        script = self.rv4.builder_script(
            pkg, "/deb/alpha.deb", ["/store/beta"],
            self.mx)
        self.assertIn(f"export PATH='{self.rv4.path_env(self.mx)}'", script)
        self.assertIn(
            f"export LD_LIBRARY_PATH='{self.rv4.lib_path_env(self.mx)}'",
            script)
        self.assertNotIn(f"export PATH='{PREFIX}/bin'", script)
        self.assertNotIn(f"{PREFIX}/bin/bash", script)
        self.assertNotIn(f"{PREFIX}/bin/dpkg-deb", script)
        self.assertIn("for _rv4_tool in ", script)
        self.assertIn("herramienta fuera del store inmutable", script)
        self.assertIn("_rv4_arch=$(uname -m)", script)
        self.assertIn("  x86_64) ;;", script)
        self.assertIn("ABI incompatible", script)
        self.assertIn("mv -t $out", script)
        self.assertIn("normalización determinista de symlinks", script)
        self.assertIn(
            "printf '%s\\n' /store/beta > $out/nix-support/termux-deps",
            script)

    def test_script_falla_si_bash_no_es_del_store(self):
        """Ejecutado con bash del host (no store) se niega, sin fallback."""
        pkg = {"pname": "alpha", "version": "1.0", "arch": "x86_64",
               "url": "u", "sha256": "aa", "recipe_version": 4,
               "toolchainId": self.mx["toolchainId"],
               "toolchainDigest": self.mx["toolchainDigest"]}
        script = self.rv4.builder_script(pkg, "/x.deb", [], self.mx)
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                   "out": str(Path(tmp) / "out")}
            r = subprocess.run(["bash", "-c", script], env=env,
                                capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("bash no es del store inmutable", r.stderr)
            self.assertFalse((Path(tmp) / "out").exists())

    def test_script_falla_si_falta_toolchain_digest_coincidente(self):
        pkg = {"pname": "alpha", "version": "1.0", "arch": "x86_64",
               "url": "u", "sha256": "aa", "recipe_version": 4,
               "toolchainId": self.mx["toolchainId"],
               "toolchainDigest": "sha256:" + "1" * 64}
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.builder_script(pkg, "/x.deb", [], self.mx)
        no_id = dict(pkg)
        no_id.pop("toolchainId")
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.builder_script(no_id, "/x.deb", [], self.mx)
        no_digest = dict(pkg)
        no_digest.pop("toolchainDigest")
        with self.assertRaises(self.rv4.RecipeV4Error):
            self.rv4.builder_script(no_digest, "/x.deb", [], self.mx)

    def test_manifiesto_nix_declara_builder_inmutable_no_mutable(self):
        nix = self.rv4.default_nix_v4(self.mx)
        self.assertIn("recipeVersion = 4;", nix)
        self.assertIn(f'expectedToolchainDigest = "{self.mx["toolchainDigest"]}";', nix)
        self.assertIn("builder = bashPath;", nix)
        self.assertIn("PATH = immutablePath;", nix)
        self.assertIn("LD_LIBRARY_PATH = immutableLibPath;", nix)
        self.assertIn("builtins.appendContext", nix)
        self.assertNotIn(f'PATH = "{PREFIX}/bin"', nix)
        self.assertNotIn(f'builder = "{PREFIX}/bin/bash"', nix)
        self.assertIn("--noprofile", nix)
        self.assertIn("--norc", nix)
        self.assertIn("export PATH='", nix)
        for name in self.rv4.component_names(self.mx):
            self.assertIn(f'"{name}" = {{ outPath = "', nix)

    def test_default_nix_mixto_v4_requiere_toolchain(self):
        mixed3 = self.conv.mixed_default_nix()
        self.assertNotIn("importDebV4", mixed3)
        mixed4 = self.conv.mixed_default_nix(self.mx)
        self.assertIn("importDebV4", mixed4)
        self.assertIn("rv == 4 then importDebV4 p", mixed4)
        self.assertIn("expectedToolchainDigest", mixed4)
        self.assertEqual(mixed4.count("derivation {"), 4)


class RecipeV4ConversionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.index = self.base / "Packages"
        self.index.write_text(INDEX)
        self.gen = load_mod("gen_flake_v4_conv", GEN_FLAKE)
        self.rv4 = load_mod("recipe_v4_conv", RECIPE_V4)
        self.mx = self.rv4.load_toolchain(MANIFEST_X86, arch="x86_64")

    def convert(self, rv, extra=()):
        out = self.base / f"conv{rv}"
        cmd = [sys.executable, str(CONVERTER), "--index", str(self.index),
               "--arch", "x86_64", "--all", "--recipe-version", str(rv),
               "--out-dir", str(out)] + list(extra)
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r, out

    def test_converter_v4_requiere_manifest(self):
        r, _ = self.convert(4)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("toolchain-manifest", r.stderr)
        r, _ = self.convert(1, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("solo se admite con --recipe-version 4", r.stderr)

    def test_converter_v4_emite_identidad_explicita(self):
        r, out = self.convert(4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r.returncode, 0, r.stderr)
        manifest = json.loads((out / "packages.json").read_text())
        for name in ("alpha", "beta"):
            self.assertEqual(manifest[name]["recipe_version"], 4)
            self.assertEqual(manifest[name]["toolchainId"],
                             self.mx["toolchainId"])
            self.assertEqual(manifest[name]["toolchainDigest"],
                             self.mx["toolchainDigest"])
        self.assertTrue((out / "recipe-v4-toolchain.json").is_file())
        self.assertEqual(
            json.loads((out / "recipe-v4-toolchain.json").read_text()),
            self.mx)
        nix = (out / "default.nix").read_text()
        self.assertIn("Recipe v4", nix)
        self.assertIn("immutablePath", nix)
        self.assertNotIn(f'builder = "{PREFIX}/bin/bash"', nix)
        report = json.loads((out / "report.json").read_text())
        self.assertEqual(report["recipe_version"], 4)
        self.assertEqual(report["toolchainId"], self.mx["toolchainId"])

    def test_historico_v1_v2_v3_identidades_intactas(self):
        for rv in (1, 2, 3):
            r, out = self.convert(rv)
            self.assertEqual(r.returncode, 0, r.stderr)
            manifest = json.loads((out / "packages.json").read_text())
            self.assertNotIn("toolchainId", manifest["alpha"])
            self.assertNotIn("toolchainDigest", manifest["alpha"])
            self.assertFalse((out / "recipe-v4-toolchain.json").exists())
            drvs = self.gen.reconstruct(manifest, "x86_64-android")
            a_out, b_out, a_drv = HIST[rv]
            self.assertEqual(drvs["alpha"]["out_path"], STORE + "/" + a_out)
            self.assertEqual(drvs["beta"]["out_path"], STORE + "/" + b_out)
            self.assertEqual(drvs["alpha"]["published_drv_path"],
                             STORE + "/" + a_drv)
            self.assertIn('("PATH","/data/data/com.termux/files/usr/bin")',
                          drvs["alpha"]["drv_content"])

    def test_reconstruct_v4_inmutable_y_distinto_de_v3(self):
        r3, out3 = self.convert(3)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        m3 = json.loads((out3 / "packages.json").read_text())
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        m4 = json.loads((out4 / "packages.json").read_text())
        d3 = self.gen.reconstruct(m3, "x86_64-android")
        d4 = self.gen.reconstruct(m4, "x86_64-android",
                                   toolchain=self.mx)
        self.assertNotEqual(d4["alpha"]["out_path"],
                            d3["alpha"]["out_path"])
        self.assertNotEqual(d4["alpha"]["published_drv_path"],
                            d3["alpha"]["published_drv_path"])
        self.assertEqual(d4["alpha"]["published_drv_path"][:len(STORE)],
                         STORE)
        self.assertEqual(d4["alpha"]["recipe_version"], 4)
        self.assertEqual(d4["alpha"]["toolchain_id"],
                         self.mx["toolchainId"])
        self.assertEqual(len(d4["alpha"]["hidden_inputs"]), 54)
        content = d4["alpha"]["published_drv_content"]
        self.assertIn(
            f'"{self.rv4.bash_path(self.mx)}",', content)
        self.assertIn(
            f'("PATH","{self.rv4.path_env(self.mx)}")', content)
        self.assertIn(
            f'("LD_LIBRARY_PATH","{self.rv4.lib_path_env(self.mx)}")', content)
        self.assertNotIn(f'"{PREFIX}/bin/bash"', content)
        self.assertNotIn(f'("PATH","{PREFIX}/bin")', content)
        # inputDrvs incluye al menos los 54 componentes del toolchain.
        for name in self.rv4.component_names(self.mx):
            self.assertIn(self.mx["components"][name]["drvPath"], content)
        # Determinismo ante orden de paquetes.
        d4b = self.gen.reconstruct(
            {k: m4[k] for k in reversed(sorted(m4))},
            "x86_64-android", toolchain=self.mx)
        self.assertEqual(d4["alpha"]["published_drv_path"],
                         d4b["alpha"]["published_drv_path"])
        self.assertEqual(d4["alpha"]["out_path"],
                         d4b["alpha"]["out_path"])

    def test_reconstruct_v4_falla_sin_toolchain_o_con_digest_ajeno(self):
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        m4 = json.loads((out4 / "packages.json").read_text())
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(m4, "x86_64-android")
        bad = copy.deepcopy(m4)
        bad["alpha"]["toolchainDigest"] = "sha256:" + "0" * 64
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(bad, "x86_64-android", toolchain=self.mx)
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(m4, "aarch64-android",
                                  toolchain=self.mx)

    def test_generate_v4_catalogo_con_toolchain_y_sin_mezclar_historico(self):
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        out = self.base / "flake4"
        report = self.gen.generate(
            out4 / "packages.json", "x86_64", None, out,
            "2026-01-01T00:00:00Z", recipe_version="4",
            recipe_v4_toolchain=MANIFEST_X86)
        self.assertEqual(report["packages"], 2)
        data = json.loads((out / "catalog.json").read_text())
        self.assertEqual(data["recipeV4Contract"]["recipeVersion"], 4)
        self.assertEqual(data["recipeV4Contract"]["toolchainId"],
                         self.mx["toolchainId"])
        self.assertEqual(data["s1BuilderContract"]["stage"],
                         "parity-locked-s1")
        self.assertEqual(data["packages"]["alpha"]["recipeVersion"], 4)
        self.assertEqual(data["packages"]["alpha"]["toolchainId"],
                         self.mx["toolchainId"])
        self.assertEqual(len(data["hiddenDrvs"]), 54)
        prov = data["provenance"]
        self.assertEqual(prov["recipeVersion"], "4")
        self.assertEqual(len(prov["derivationRev"]), 64)

        # Un histórico v1 en la misma generación conserva su outPath/drvPath
        # y declara explícitamente recipeVersion=1 (sin identidad v4).
        r1, out1 = self.convert(1)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        mixed_pkgs = json.loads((out1 / "packages.json").read_text())
        gamma = copy.deepcopy(
            json.loads((out4 / "packages.json").read_text())["beta"])
        gamma["pname"] = "gamma"
        gamma["depends"] = []
        mixed_pkgs["gamma"] = gamma
        mixed_path = self.base / "mixed.json"
        mixed_path.write_text(json.dumps(mixed_pkgs))
        outm = self.base / "flake-mixed"
        self.gen.generate(mixed_path, "x86_64", None, outm,
                           "2026-01-01T00:00:00Z", recipe_version="4",
                           recipe_v4_toolchain=MANIFEST_X86)
        dm = json.loads((outm / "catalog.json").read_text())
        self.assertEqual(dm["packages"]["alpha"]["recipeVersion"], 1)
        self.assertNotIn("toolchainId", dm["packages"]["alpha"])
        self.assertNotIn("toolchainDigest", dm["packages"]["alpha"])
        self.assertEqual(dm["packages"]["gamma"]["recipeVersion"], 4)
        self.assertEqual(dm["packages"]["gamma"]["toolchainDigest"],
                         self.mx["toolchainDigest"])
        self.assertEqual(dm["recipeSelection"]["mode"],
                         "explicit-per-package")
        self.assertEqual(dm["recipeSelection"]["counts"],
                         {"1": 2, "2": 0, "3": 0, "4": 1})
        # La identidad del paquete histórico no cambia por coexistir con v4.
        d1 = self.gen.reconstruct(
            json.loads((out1 / "packages.json").read_text()),
            "x86_64-android")
        self.assertEqual(dm["packages"]["alpha"]["outPath"],
                         d1["alpha"]["out_path"])
        self.assertEqual(dm["packages"]["beta"]["outPath"],
                         d1["beta"]["out_path"])

    def test_generate_v4_falla_sin_toolchain(self):
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        with self.assertRaises(SystemExit):
            self.gen.generate(out4 / "packages.json", "x86_64", None,
                               self.base / "no-tc", "2026-01-01T00:00:00Z")

    def test_generate_v4_reuse_y_snapshot_soportados(self):
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        flake4 = self.base / "flake4"
        self.gen.generate(
            out4 / "packages.json", "x86_64", None, flake4,
            "2026-01-01T00:00:00Z", recipe_version="4",
            recipe_v4_toolchain=MANIFEST_X86)
        base_tar = self.base / "flake4.tar.gz"
        with tarfile.open(base_tar, "w:gz") as tf:
            for path in sorted(flake4.rglob("*")):
                tf.add(path, arcname=str(path.relative_to(flake4)))
        # Reuse: paquetes v4 reconstruidos y expuestos con identidad completa.
        reuse_dir = self.base / "flake4-reuse"
        rep = self.gen.generate(
            out4 / "packages.json", "x86_64", None, reuse_dir,
            "2026-01-01T00:00:00Z", recipe_version="4",
            reuse_flake_tar=base_tar, recipe_v4_toolchain=MANIFEST_X86)
        self.assertTrue(rep["reusedFlakeCatalog"])
        self.assertEqual(rep["packages"], 2)
        data = json.loads((reuse_dir / "catalog.json").read_text())
        self.assertEqual(len(data["hiddenDrvs"]), 54)
        self.assertEqual(data["packages"]["alpha"]["recipeVersion"], 4)
        self.assertEqual(data["packages"]["alpha"]["toolchainDigest"],
                         self.mx["toolchainDigest"])
        orig = json.loads((flake4 / "catalog.json").read_text())
        self.assertEqual(data["provenance"]["catalogId"],
                         orig["provenance"]["catalogId"])
        # Snapshot desde checkpoint con la misma toolchain.
        manifest = json.loads((out4 / "packages.json").read_text())
        drvs = self.gen.reconstruct(
            manifest, "x86_64-android", toolchain=self.mx)
        rows = []
        for name in sorted(manifest):
            pkg = manifest[name]
            deps = " ".join(
                drvs[d]["out_path"] for d in pkg.get("depends", [])
                if d in drvs)
            rows.append("\t".join([
                name, drvs[name]["out_path"], "x86_64", pkg["version"],
                pkg["sha256"], "conv", deps, "4", "bionic", ""]))
        done = self.base / "done4.tsv"
        done.write_text("\n".join(rows) + "\n")
        snap_dir = self.base / "flake4-snapshot"
        rep_snap = self.gen.generate(
            out4 / "packages.json", "x86_64", None, snap_dir,
            "2026-01-01T00:00:00Z", recipe_version="4",
            reuse_flake_tar=base_tar, checkpoint_tsv=done,
            recipe_v4_toolchain=MANIFEST_X86)
        self.assertTrue(rep_snap["checkpointSnapshot"])
        self.assertEqual(rep_snap["packages"], 2)
        data_snap = json.loads((snap_dir / "catalog.json").read_text())
        self.assertEqual(len(data_snap["hiddenDrvs"]), 54)
        self.assertEqual(data_snap["packages"]["alpha"]["recipeVersion"], 4)
        self.assertEqual(data_snap["provenance"]["catalogId"],
                         orig["provenance"]["catalogId"])

    def test_mezcla_v1_v4_cierre_y_metadata_obligatoria(self):
        r1, out1 = self.convert(1)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r4, out4 = self.convert(
            4, ["--toolchain-manifest", str(MANIFEST_X86)])
        self.assertEqual(r4.returncode, 0, r4.stderr)
        mixed = json.loads((out1 / "packages.json").read_text())
        gamma = copy.deepcopy(
            json.loads((out4 / "packages.json").read_text())["beta"])
        gamma["pname"] = "gamma"
        gamma["depends"] = ["alpha"]
        mixed["gamma"] = gamma
        drvs = self.gen.reconstruct(
            mixed, "x86_64-android", toolchain=self.mx)
        content = drvs["gamma"]["published_drv_content"]
        self.assertIn(drvs["alpha"]["published_drv_path"], content)
        self.assertIn(self.rv4.bash_path(self.mx), content)
        self.assertEqual(drvs["alpha"]["recipe_version"], 1)
        self.assertEqual(drvs["gamma"]["recipe_version"], 4)
        # Metadata v4 incompleta/ambigua se rechaza fail-closed.
        bad = copy.deepcopy(mixed)
        bad["gamma"].pop("toolchainDigest")
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(bad, "x86_64-android", toolchain=self.mx)
        bad = copy.deepcopy(mixed)
        bad["alpha"]["toolchainId"] = self.mx["toolchainId"]
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(bad, "x86_64-android", toolchain=self.mx)
        bad = copy.deepcopy(mixed)
        bad["gamma"]["recipe_version"] = 5
        with self.assertRaises(SystemExit):
            self.gen.reconstruct(bad, "x86_64-android", toolchain=self.mx)

    def test_generate_historico_no_emite_contrato_v4(self):
        r1, out1 = self.convert(1)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        out = self.base / "flake1"
        self.gen.generate(out1 / "packages.json", "x86_64", None, out,
                           "2026-01-01T00:00:00Z")
        data = json.loads((out / "catalog.json").read_text())
        self.assertNotIn("recipeV4Contract", data)
        self.assertNotIn("hiddenDrvs", data)
        self.assertNotIn("recipeVersion", data["packages"]["alpha"])
        self.assertEqual(data["packages"]["alpha"]["outPath"],
                         STORE + "/" + HIST[1][0])
        self.assertEqual(data["s1BuilderContract"]["pinned"], False)

    def test_toolchain_packages_script_genera_v1_exacto(self):
        tool = load_mod("recipe_v4_toolchain_cli", TOOLCHAIN_SCRIPT)
        out = self.base / "tc-pkgs"
        tool.write_toolchain_packages(MANIFEST_X86, out)
        pkgs = json.loads((out / "packages.json").read_text())
        self.assertEqual(len(pkgs), 54)
        self.assertNotIn("recipe_version", pkgs["bash"])
        self.assertEqual(pkgs["bash"]["system"], "x86_64-android")
        self.assertEqual(pkgs["bash"]["sha256"],
                         self.mx["components"]["bash"]["debSha256"])
        self.assertIn("builder = \"${prefix}/bin/bash\";",
                      (out / "default.nix").read_text())
        drvs = self.gen.reconstruct(pkgs, "x86_64-android")
        for name, c in self.mx["components"].items():
            self.assertEqual(drvs[name]["out_path"], c["outPath"])
            self.assertEqual(drvs[name]["published_drv_path"],
                             c["drvPath"])
            self.assertEqual(drvs[name]["hash_input"], c["hashInput"])

    def test_digest_manifest_depende_de_todos_los_componentes(self):
        m1 = copy.deepcopy(self.mx)
        m2 = copy.deepcopy(self.mx)
        m2["components"]["sed"]["debSha256"] = "f" * 64
        m2["toolchainDigest"] = self.rv4.compute_toolchain_digest(m2)
        self.assertNotEqual(self.rv4.compute_toolchain_digest(m1),
                            self.rv4.compute_toolchain_digest(m2))


if __name__ == "__main__":
    unittest.main()
