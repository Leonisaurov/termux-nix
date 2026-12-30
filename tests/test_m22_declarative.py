#!/usr/bin/env python3
"""Tests estáticos de M22.3/M22.4 (perfiles declarativos, ejemplos, fixture)."""
import importlib.util
import json
import subprocess
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ci" / "android-m22-declarative.sh"
BENCH = ROOT / "ci" / "android-m22-bench.sh"
LEGACY = ROOT / "examples" / "m22" / "legacy-zlib"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class M22DeclarativeStaticTests(unittest.TestCase):
    def test_sintaxis_bash(self):
        for path in (SCRIPT, BENCH,
                     ROOT / "ci" / "build-m22-legacy-zlib.sh"):
            proc = subprocess.run(["bash", "-n", str(path)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0,
                             msg=f"{path}: {proc.stderr}")
            self.assertTrue(path.stat().st_mode & 0o111,
                            f"{path} no ejecutable")

    def test_locks_y_flakes_portables_sin_rutas_locales(self):
        for proj, extra in (
            ("declarative-a", []),
            ("declarative-b", ["legacy-x86", "legacy-aarch64"]),
            ("external-cjson", []),
        ):
            with self.subTest(proj=proj):
                d = ROOT / "examples" / "m22" / proj
                txt = (d / "flake.nix").read_text(encoding="utf-8")
                self.assertNotIn("__TERMUX_AGG_URL__", txt)
                self.assertNotIn("flake:termux", txt)
                lock_doc = json.loads((d / "flake.lock").read_text(encoding="utf-8"))
                termux_url = lock_doc["nodes"]["termux"]["locked"]["url"]
                self.assertIn(f'termux.url = "tarball+{termux_url}";', txt,
                              f"{proj}: flake.nix y flake.lock deben fijar el mismo agregador")
                self.assertNotIn("path:", txt)
                self.assertNotIn("/data/data", txt)
                self.assertIn('nixpkgs.follows = "termux";', txt)
                lock = json.loads((d / "flake.lock").read_text(encoding="utf-8"))
                self.assertEqual(lock["version"], 7)
                self.assertEqual(lock["root"], "root")
                nodes = lock["nodes"]
                root_inputs = nodes["root"]["inputs"]
                self.assertEqual(root_inputs["termux"], "termux")
                self.assertEqual(root_inputs["nixpkgs"], ["termux"])
                for name in ["termux"] + extra:
                    self.assertIn(name, root_inputs)
                    node = nodes[root_inputs[name]]
                    locked = node["locked"]
                    self.assertEqual(locked["type"], "tarball")
                    self.assertTrue(locked["url"].startswith(
                        "https://github.com/Leonisaurov/termux-nix/"
                        "releases/download/"))
                    self.assertTrue(locked["narHash"].startswith("sha256-"))
                    self.assertEqual(node["original"]["url"], locked["url"])
                raw = (d / "flake.lock").read_text(encoding="utf-8")
                self.assertNotIn("/data/data", raw)
                self.assertNotIn("flake:termux", raw)

    def test_fixture_legacy_zlib_pin_sha_y_receta_s2(self):
        s2 = load_module("s2_package_test", ROOT / "scripts" / "s2-package.py")
        recipe = s2.load_recipe(LEGACY / "recipe.json")
        self.assertEqual(set(recipe["packages"]), {"zlib"})
        spec = recipe["packages"]["zlib"]
        self.assertEqual(spec["attr"], "s2-zlib-legacy")
        self.assertFalse(spec["verified"])
        self.assertIn("patchelf", spec["hostTools"])
        for arch, sha in (
            ("x86_64", "c61b089dd30981452f5953b2bad4c4e7857062b2abd971f87fb0aec441bc02f4"),
            ("aarch64", "75e7d0af17fcc3b40004309fdc00a1ddb9ae08346dce5e269902c34ac3966ac9"),
        ):
            pkgs = json.loads((LEGACY / f"packages-{arch}.json")
                              .read_text(encoding="utf-8"))
            pkg = pkgs["zlib"]
            self.assertEqual(pkg["version"], "1.3.2")
            self.assertEqual(pkg["arch"], arch)
            self.assertEqual(pkg["sha256"], sha)
            self.assertIn("archive.org/download/termux_pkgs_archive_z", pkg["url"])
            gf = load_module("gen_flake_test", ROOT / "scripts" / "gen-flake.py")
            drvs = gf.reconstruct(pkgs, f"{arch}-android")
            self.assertTrue(drvs["zlib"]["out_path"].endswith(
                f"-termux-zlib-1.3.2-{arch}"))

    def test_cjson_externo_pin_y_consumo_termuxpkgs(self):
        text = (ROOT / "examples" / "m22" / "external-cjson" / "flake.nix").read_text()
        src = (ROOT / "examples" / "m22" / "external-cjson" / "jsontest.c").read_text()
        self.assertIn("DaveGamble/cJSON/archive/refs/tags/v1.7.18.tar.gz", text)
        self.assertIn("3aa806844a03442c00769b83e99970be70fbef03735ff898f4811dd03b9f5ee5", text)
        self.assertIn("tp.fetchurl", text)
        self.assertIn("termuxpkgsBySystem", text)
        self.assertIn("cJSON_Parse", src)
        self.assertIn("cJSON_Version", src)

    def test_script_declarativo_fail_closed_y_helpers(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for token in (
            "termux-nix-env.py", "termux-nix env plan", "termux-nix env apply",
            "termux-nix env rollback", "termux-nix env run", "termux-nix env show",
            "termux-nix env list", "nix flake metadata", "nix flake show",
            "nix flake check", "nix flake init -t termux#default",
            "nix flake new -t termux#default", "nix develop", "nix print-dev-env",
            "nix profile add", "nix profile rollback",
            "--override-input termux", "nix store verify --sigs-needed 1",
            "nix store gc", "M22_EXPECT_TERMUXPKGS_SHA256",
            "s2-zlib-legacy", "template_build \"cxx\"", "template_build \"python\"",
            "RESULTADO: FAILS=", "store limpio para el fixture",
            "setup_nix_retry_2176", "NIX2176_RETRY_LOG", "AVISO-NIX2176",
            "ALLOW_NIX2176_RETRY",
            'if [ "${ALLOW_NIX2176_RETRY:-0}" != 1 ]; then',
            "builder failed due to signal 9 (Killed)",
            "termuxpkgs-(sysroot|resource-dir|cc-wrapper)",
        ):
            self.assertIn(token, text, f"falta {token!r}")
        self.assertNotIn("require-sigs=false", text)
        self.assertNotIn("substituters =", text)

    def test_workflow_m22_declarative_y_bench_modo(self):
        if yaml is None:
            self.skipTest("PyYAML no disponible")
        doc = yaml.safe_load((ROOT / ".github" / "workflows" /
                              "m22-declarative.yml").read_text(encoding="utf-8"))
        self.assertIn("m22decl", json.dumps(doc))
        self.assertIn("SELinux enforcing", json.dumps(doc))
        self.assertIn("microvm-m22decl.json", json.dumps(doc))
        emu = (ROOT / ".github" / "workflows" / "android-emulator.yml").read_text()
        self.assertIn("Run M22.3/M22.4 declarative gate inside Termux", emu)
        self.assertIn("Run M22.5 3-rep benchmark inside Termux", emu)
        self.assertIn("m22bench", emu)
        self.assertIn("m22-examples.tgz", emu)
        bench = BENCH.read_text()
        self.assertIn("M22B_ATTEMPTS:-4", bench)
        self.assertIn("valid-*.tsv", bench)
        self.assertIn("n.startswith(\"SKIP:\")", bench)
        # El pin de termuxpkgs se deriva de la FUENTE del release (tag), no
        # del HEAD del checkout que lanza el gate; ambos workflows usan el
        # helper fail-closed qualification-pin.py.
        raw_doc = (ROOT / ".github" / "workflows" /
                   "m22-declarative.yml").read_text(encoding="utf-8")
        self.assertIn("qualification-pin.py", raw_doc)
        self.assertIn('--ref "$RELEASE_TAG"', raw_doc)
        self.assertIn("qualification-pin.py", emu)
        self.assertNotIn(
            "TP_SHA=$(python3 termux-nix/scripts/termuxpkgs-hash.py",
            json.dumps(doc))
        self.assertNotIn(
            "TP_SHA=$(python3 scripts/termuxpkgs-hash.py nix/termuxpkgs)",
            emu.split("Run M22.3/M22.4 declarative gate inside Termux")[1])


if __name__ == "__main__":
    unittest.main()
