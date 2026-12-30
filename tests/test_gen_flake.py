#!/usr/bin/env python3
"""Tests del generador de flake perezoso (scripts/gen-flake.py)."""
import importlib.util
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen-flake.py"


def load_module():
    spec = importlib.util.spec_from_file_location("gen_flake", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HELLO = {
    "pname": "hello", "version": "2.12.3-1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/h/hello/hello_2.12.3-1_x86_64.deb",
    "sha256": "9d791f5ccbf94328c2080a899f15ea91e3f8554314ca4a23de18267b0bebf6ae",
    "depends": ["libiconv"], "description": "GNU Hello", "homepage": "https://www.gnu.org/software/hello/",
}
LIBICONV = {
    "pname": "libiconv", "version": "1.19.1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/libi/libiconv/libiconv_1.19.1_x86_64.deb",
    "sha256": "3eb0c454676ad24d26c79601721b2eb3f9485c611ad0179fb86b17229344f46d",
    "depends": [], "description": "Charset conversion", "homepage": "",
}
HELLO_OUT = ("/data/data/com.termux/files/usr/nix/store/"
             "k6n3wgpcqzwbwsk6sqxhbb6na2jybxcb-termux-hello-2.12.3-1-x86_64")
HELLO_DRV = ("/data/data/com.termux/files/usr/nix/store/"
             "981qm0c9sfl2mzf61qrn6bjfizs3filk-termux-hello-2.12.3-1-x86_64.drv")
LIBICONV_OUT = ("/data/data/com.termux/files/usr/nix/store/"
                "s3llfcmgn9a9661ajv6gl48iva4xshhm-termux-libiconv-1.19.1-x86_64")


class GenFlakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_reconstruye_hello_y_su_drv_publicado(self):
        # Valores reales publicados: narinfo Deriver de hello y catalog.tsv.
        drvs = self.mod.reconstruct({"hello": HELLO, "libiconv": LIBICONV},
                                    "x86_64-android")
        self.assertEqual(drvs["hello"]["out_path"], HELLO_OUT)
        self.assertEqual(drvs["hello"]["published_drv_path"], HELLO_DRV)
        self.assertEqual(drvs["libiconv"]["out_path"], LIBICONV_OUT)
        # El .drv materializado por toFile apunta al .drv del dep también
        # materializado, y su path sale del hash de texto del contenido.
        self.assertEqual(drvs["hello"]["deps"], ["libiconv"])
        self.assertIn(drvs["libiconv"]["drv_path"], drvs["hello"]["drv_content"])
        for name, info in drvs.items():
            expected = self.mod.make_store_path(
                "text", "sha256:" + self.mod.sha256_hex(
                    info["drv_content"].encode()), info["name"] + ".drv")
            self.assertEqual(info["drv_path"], expected)
        self.assertIn("Derive(", drvs["hello"]["drv_content"])
        self.assertIn("termux-libiconv-1.19.1-x86_64", drvs["hello"]["drv_content"])
        self.assertIn('("PATH","/data/data/com.termux/files/usr/bin")',
                      drvs["hello"]["drv_content"])
        self.assertIn(f'("out","{HELLO_OUT}")', drvs["hello"]["drv_content"])

    def test_reconstruye_arch_all_y_epoch(self):
        pkg = {
            "pname": "2048-c", "version": "1:1.0.5-2", "arch": "all",
            "system": "x86_64-android",
            "url": "https://example.invalid/2048-c.deb",
            "sha256": "0" * 64, "depends": [], "description": "", "homepage": "",
        }
        drvs = self.mod.reconstruct({"2048-c": pkg}, "x86_64-android")
        name = drvs["2048-c"]["name"]
        self.assertEqual(name, "termux-2048-c-1_1.0.5-2-all")
        self.assertTrue(drvs["2048-c"]["out_path"].endswith("-" + name))
        self.assertTrue(drvs["2048-c"]["drv_path"].endswith("-" + name + ".drv"))

    def test_nps013_ciclo_runtime_valido_sin_inputdrvs_ciclicos(self):
        # NPS-013: un ciclo runtime es metadato válido; reconstruct() debe
        # cortar la arista de retorno de forma determinista sin crear
        # inputDrvs cíclicos y conservar declared_deps completo.
        a = dict(HELLO, pname="a", depends=["b"])
        b = dict(LIBICONV, pname="b", depends=["a"])
        drvs = self.mod.reconstruct({"a": a, "b": b}, "x86_64-android")
        self.assertEqual(drvs["a"]["deps"], ["b"])
        self.assertEqual(drvs["b"]["deps"], [])
        self.assertEqual(drvs["b"]["declared_deps"], ["a"])
        self.assertEqual(drvs["b"]["dropped_cycle_deps"], ["a"])
        # grafo efectivo acíclico
        self.assertIsNone(self.mod._find_cycle(
            {n: list(d["deps"]) for n, d in drvs.items()}))
        # determinismo
        drvs2 = self.mod.reconstruct({"b": b, "a": a}, "x86_64-android")
        self.assertEqual(drvs["b"]["drv_path"], drvs2["b"]["drv_path"])
        # el corte ya registrado por el conversor se respeta
        b2 = dict(b, nixInputDepends=[])
        drvs3 = self.mod.reconstruct({"a": a, "b": b2}, "x86_64-android")
        self.assertEqual(drvs3["b"]["drv_path"], drvs["b"]["drv_path"])
        # nixInputDepends cíclico inválido falla cerrado
        a_bad = dict(a, nixInputDepends=["b"])
        b_bad = dict(b, nixInputDepends=["a"])
        with self.assertRaises(SystemExit):
            self.mod.reconstruct({"a": a_bad, "b": b_bad}, "x86_64-android")

    def test_nps013_generar_catalogo_ciclo_runtime_expone_metadatos(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({
                "a": dict(HELLO, pname="a", depends=["b"]),
                "b": dict(LIBICONV, pname="b", depends=["a"]),
            }))
            out = tmp / "flake"
            report = self.mod.generate(pj, "x86_64", None, out,
                                       "2026-01-01T00:00:00Z")
            self.assertEqual(report["packages"], 2)
            data = json.loads((out / "catalog.json").read_text())
            a = data["packages"]["a"]
            b = data["packages"]["b"]
            self.assertEqual(a["deps"], ["b"])
            self.assertEqual(b["deps"], [])
            self.assertNotIn("declaredDeps", a)
            self.assertEqual(b["declaredDeps"], ["a"])
            self.assertEqual(b["droppedRuntimeDeps"], ["a"])
            flake = (out / "flake.nix").read_text()
            self.assertIn("declaredDeps", flake)

    def test_nps013_ciclo_de_build_es_error(self):
        a = dict(HELLO, pname="a", depends=[],
                 build_depends=[[{"name": "b", "op": None, "version": None}]])
        b = dict(LIBICONV, pname="b", depends=[],
                 build_depends=[[{"name": "a", "op": None, "version": None}]])
        with self.assertRaises(SystemExit):
            self.mod.reconstruct({"a": a, "b": b}, "x86_64-android")

    def test_genera_flake_y_filtra_contra_catalogo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({
                "hello": HELLO,
                "libiconv": LIBICONV,
                "hello-broken": dict(HELLO, pname="hello-broken", depends=[]),
            }))
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                f"libiconv\t1.19.1\t{LIBICONV_OUT}\n"
                "hello-broken\t1.0\t/data/data/com.termux/files/usr/nix/store/"
                + "z" * 32 + "-termux-hello-broken-1.0-x86_64\n")
            out = tmp / "flake"
            report = self.mod.generate(pj, "x86_64", cat, out, "2026-01-01T00:00:00Z")
            self.assertEqual(report["packages"], 2)
            self.assertEqual(report["skipped"], 1)
            self.assertIn("hello-broken", report["skipped_detail"])
            flake = (out / "flake.nix").read_text()
            self.assertNotIn("fetchurl", flake)
            self.assertIn("builtins.toFile", flake)
            self.assertIn("packages.${system}", flake)
            self.assertIn('outputName = "out"', flake)
            self.assertIn('pname = p.pname', flake)
            self.assertIn("builtins.deepSeq", flake)
            # Contexto de derivación de las fachadas (M15): outPath lleva el
            # .drv de la propia fachada con outputs = [ "out" ]; la clave es
            # la cadena de catalog.json y el .drv se materializa con seq/toFile
            # antes de appendContext. Nada de unsafeDiscardStringContext.
            self.assertIn("builtins.appendContext", flake)
            self.assertIn('outputs = [ "out" ];', flake)
            self.assertIn("${p.drvPath} = { outputs = [ \"out\" ]; };", flake)
            self.assertIn("drvPathForced = builtins.seq", flake)
            self.assertIn("outPathWithContext = builtins.seq drvPathForced", flake)
            self.assertIn("outPath = outPathWithContext;", flake)
            self.assertIn("drvPath = drvPathForced;", flake)
            self.assertNotIn("unsafeDiscardStringContext", flake)
            self.assertNotIn("unsafeDiscardOutputDependency", flake)
            self.assertIn("builtins.listToAttrs", flake)
            self.assertIn("builtins.hasAttr", flake)
            self.assertNotIn("intersectAttrs", flake)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(data["system"], "x86_64-android")
            self.assertEqual(set(data["packages"]), {"hello", "libiconv"})
            index = (out / "packages.tsv").read_text().splitlines()
            self.assertEqual(sorted(index),
                             sorted([f"hello\thello\t{HELLO_OUT}",
                                     f"libiconv\tlibiconv\t{LIBICONV_OUT}"]))
            self.assertTrue((out / "termuxpkgs" / "default.nix").is_file())
            self.assertTrue((out / "termuxpkgs" / "lib.nix").is_file())
            self.assertTrue((out / "termuxpkgs" / "overlays.nix").is_file())
            self.assertTrue((out / "termuxpkgs" / "setup.sh").is_file())
            self.assertTrue((out / "termuxpkgs" / "recipes" / "meson.nix").is_file())
            self.assertTrue((out / "templates" / "default" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "default" / "hello.c").is_file())
            self.assertTrue((out / "templates" / "autotools" / "configure.ac").is_file())
            self.assertTrue((out / "templates" / "cmake" / "CMakeLists.txt").is_file())
            self.assertTrue((out / "templates" / "meson" / "meson.build").is_file())
            self.assertTrue((out / "templates" / "python" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "python" / "tp_python.py").is_file())
            self.assertTrue((out / "templates" / "rust" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "rust" / "Cargo.lock").is_file())
            self.assertTrue((out / "templates" / "rust" / "vendor" / "cfg-if" / "Cargo.toml").is_file())
            self.assertTrue((out / "templates" / "go" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "go" / "go.sum").is_file())
            self.assertTrue((out / "templates" / "go" / "vendor" / "modules.txt").is_file())
            self.assertTrue((out / "templates" / "node" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "node" / "package-lock.json").is_file())
            self.assertTrue((out / "templates" / "node" / "vendor" / "ms-2.1.3.tgz.b64").is_file())
            self.assertTrue((out / "templates" / "java" / "flake.nix").is_file())
            self.assertTrue((out / "templates" / "java" / "src" / "Main.java").is_file())
            self.assertTrue((out / "termuxpkgs" / "examples" / "hello-flake" / "flake.nix").is_file())
            self.assertTrue((out / "termuxpkgs" / "examples" / "hello-flake" / "hello.c").is_file())
            for example, source in (
                ("hello-rust", "src/main.rs"),
                ("hello-go", "main.go"),
                ("hello-node", "index.js"),
                ("hello-java", "src/Main.java"),
            ):
                self.assertTrue(
                    (out / "termuxpkgs" / "examples" / example / "flake.nix").is_file(),
                    example)
                self.assertTrue(
                    (out / "termuxpkgs" / "examples" / example / source).is_file(),
                    f"{example}/{source}")
            self.assertIn("termuxpkgs", flake)
            self.assertIn("apps.${system}", flake)
            self.assertIn("devShells.${system}", flake)
            self.assertIn("templates = {", flake)
            for tpl in ("default", "cxx", "autotools", "cmake", "meson", "python",
                        "rust", "go", "node", "java"):
                self.assertIn(f"path = ./templates/{tpl};", flake)
            self.assertEqual(
                (out / "termuxpkgs" / "default.nix").read_text(),
                (ROOT / "nix" / "termuxpkgs" / "default.nix").read_text())
            self.assertIn("termuxpkgsBundle = builtins.substring 0 64", flake)
            self.assertNotIn("builtins.trim", flake)
            self.assertIn("lib.termuxpkgsBundle = builtins.substring 0 64", flake)
            self.assertIn("bashInteractive = packagesWithRepair.bash", flake)
            self.assertIn("mainProgramPath", flake)
            self.assertIn("mkRepairWrapper", flake)
            self.assertIn("symlinkRepair", flake)
            # El builder de reparación se ejecuta en el prefijo Termux (real en
            # el dispositivo, falso en CI), igual que las derivaciones S2: no
            # arrastra bash/coreutils del store como inputs.
            self.assertIn(
                'builder = "/data/data/com.termux/files/usr/bin/bash";', flake)
            self.assertIn(
                'PATH = "/data/data/com.termux/files/usr/bin";', flake)
            self.assertNotIn("basePackages.bash.outPath", flake)
            self.assertNotIn("basePackages.coreutils.outPath", flake)
            self.assertNotIn("basePackages.bash.drvPath", flake)
            self.assertNotIn("basePackages.coreutils.drvPath", flake)
            # Limpieza determinista de enlaces en el helper reproducido en
            # termuxpkgs/ (mismo contenido que el repo).
            self.assertIn("umask 022", flake)
            self.assertIn('repair_helper = "${./termuxpkgs/repair-runtime.sh}"', flake)
            helper = (ROOT / "nix" / "termuxpkgs" / "repair-runtime.sh").read_text()
            self.assertEqual(
                (out / "termuxpkgs" / "repair-runtime.sh").read_text(), helper)
            self.assertIn('realpath -m --', helper)
            self.assertIn('case "$target" in', helper)
            self.assertIn('"$prefix"/*)', helper)
            self.assertIn('readlink -- "$link"', helper)
            # Sin `inherit termuxpkgsBundle;` duplicando el attr de outputs.
            self.assertNotIn("inherit termuxpkgsBundle", flake)
            # Hash manifiesto del árbol empaquetado (coincide con el repo).
            repo_tp = ROOT / "nix" / "termuxpkgs"
            expected_hash = self.mod.bundle_sha256(repo_tp)
            self.assertEqual(
                (out / "termuxpkgs.sha256").read_text().strip(), expected_hash)
            self.assertEqual(report.get("termuxpkgsSha256"), expected_hash)
            pkg = data["packages"]["hello"]
            self.assertEqual(pkg["outPath"], HELLO_OUT)
            self.assertEqual(pkg["publishedDrvPath"], HELLO_DRV)
            self.assertEqual(pkg["deps"], ["libiconv"])
            self.assertIn("deepSeq", flake)
            self.assertEqual(pkg["meta"]["description"], "GNU Hello")
            self.assertEqual(pkg["meta"]["mainProgram"], "hello")


    def test_neovim_repair_metadata_y_helpers(self):
        neovim = {
            "pname": "neovim", "version": "0.13.0-1", "arch": "x86_64",
            "system": "x86_64-android",
            "url": "https://example.invalid/neovim.deb",
            "sha256": "0" * 64, "depends": ["luajit", "libc++"],
            "description": "Neovim", "homepage": "",
        }
        luajit = {
            "pname": "luajit", "version": "2.1", "arch": "x86_64",
            "system": "x86_64-android",
            "url": "https://example.invalid/luajit.deb",
            "sha256": "0" * 64, "depends": [],
            "description": "LuaJIT", "homepage": "",
        }
        libcxx = {
            "pname": "libc++", "version": "30", "arch": "x86_64",
            "system": "x86_64-android",
            "url": "https://example.invalid/libcxx.deb",
            "sha256": "0" * 64, "depends": [],
            "description": "libc++", "homepage": "",
        }
        spawn = {
            "pname": "libandroid-spawn", "version": "0.3", "arch": "x86_64",
            "system": "x86_64-android",
            "url": "https://example.invalid/spawn.deb",
            "sha256": "0" * 64, "depends": ["libc++"],
            "description": "spawn", "homepage": "",
        }
        pkgs = {"neovim": neovim, "luajit": luajit, "libc++": libcxx,
                "libandroid-spawn": spawn}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps(pkgs))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", None, out, None)
            flake = (out / "flake.nix").read_text()
            data = json.loads((out / "catalog.json").read_text())
            meta = data["packages"]["neovim"]["meta"]
            self.assertTrue(meta["symlinkRepair"])
            rep = meta["repair"]
            self.assertEqual(rep["executable"], "libexec/nvim/nvim")
            self.assertEqual(rep["preloadPackage"], "luajit")
            self.assertEqual(rep["env"]["VIMRUNTIME"], "share/nvim/runtime")
            self.assertEqual(rep["parserDir"], "share/nvim/runtime/parser")
            # NPS-008: la dependencia de runtime pertenece al proveedor
            # libandroid-spawn, no a un parche del wrapper de neovim.
            self.assertNotIn("extraDeps", rep)
            spawn_meta = data["packages"]["libandroid-spawn"]["meta"]
            self.assertEqual(spawn_meta["runtimeDeps"], ["libc++"])
            self.assertIn("runtimeDeps", flake)
            self.assertIn("orig.meta.repair", flake)
            self.assertIn("preload_lib", flake)
            self.assertIn("repairMeta.env", flake)
            self.assertIn("LUA_CPATH", flake)
            self.assertIn("parserDir", flake)
            self.assertIn("luaRoot", flake)
            # El wrapper no apunta a $PREFIX mutable: reemplaza el placeholder
            # por $out y ejecuta libexec/nvim/nvim (no el shim upstream).
            self.assertIn("__TERMUX_REPAIR_OUT__/${exec_rel}", flake)
            self.assertIn("__TERMUX_REPAIR_LIBS__", flake)
            # NPS-014: wrapper aislado; no concatena entorno heredado.
            self.assertIn(
                'unset LD_LIBRARY_PATH LD_PRELOAD VIMRUNTIME LUA_PATH '
                'LUA_CPATH LUA_PATH_5_1 LUA_CPATH_5_1', flake)
            self.assertNotIn("${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}", flake)
            self.assertNotIn("${LD_PRELOAD:+:$LD_PRELOAD}", flake)
            # No forzar sustitución de outputs base en evaluación offline:
            # el filtrado de lib/ existentes se hace en repair-runtime.sh.
            self.assertNotIn("builtins.pathExists", flake)
            helper = (out / "termuxpkgs" / "repair-runtime.sh").read_text()
            self.assertIn('[ -d "$dep/lib" ]', helper)
            self.assertIn("__TERMUX_REPAIR_LIBS__", helper)
            self.assertTrue(
                (out / "termuxpkgs" / "repair-runtime.sh").is_file())

    def test_app_openssl_apunta_a_openssl_tool_y_no_a_la_libreria(self):
        def pkg(pname, deps=()):
            return {
                "pname": pname, "version": "1:4.1.1", "arch": "x86_64",
                "system": "x86_64-android",
                "url": f"https://example.invalid/{pname}.deb",
                "sha256": "0" * 64, "depends": list(deps),
                "description": pname, "homepage": "",
            }
        pkgs = {
            "openssl": pkg("openssl"),
            "openssl-tool": pkg("openssl-tool", ["openssl"]),
        }
        drvs = self.mod.reconstruct(pkgs, "x86_64-android")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps(pkgs))
            cat = tmp / "catalog.tsv"
            cat.write_text("".join(
                f"{n}\t1:4.1.1\t{drvs[n]['out_path']}\n" for n in pkgs))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", cat, out, None)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(
                data["appOverrides"]["openssl"],
                {"package": "openssl-tool", "path": "bin/openssl"})
            self.assertNotIn("mainProgram",
                             data["packages"]["openssl"]["meta"])
            self.assertEqual(
                data["packages"]["openssl-tool"]["meta"]["mainProgramPath"],
                "bin/openssl")
            flake = (out / "flake.nix").read_text()
            self.assertIn("appOverrides", flake)
            self.assertIn("appPackageName", flake)
            self.assertIn("packages.${appPackageName n}", flake)
            # Sin openssl-tool, la app openssl no se mapea al paquete de
            # librerías inexistente en bin/: se omite (fail-closed).
            cat2 = tmp / "catalog2.tsv"
            cat2.write_text(
                f"openssl\t1:4.1.1\t{drvs['openssl']['out_path']}\n")
            pj2 = tmp / "packages2.json"
            pj2.write_text(json.dumps({"openssl": pkgs["openssl"]}))
            out2 = tmp / "flake2"
            self.mod.generate(pj2, "x86_64", cat2, out2, None)
            data2 = json.loads((out2 / "catalog.json").read_text())
            self.assertNotIn("mainProgram",
                             data2["packages"]["openssl"]["meta"])
            flake2 = (out2 / "flake.nix").read_text()
            self.assertIn("builtins.hasAttr pn packages", flake2)

    def test_dep_no_expuesta_excluye_al_dependiente(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            # Solo hello está en catalog.tsv; libiconv tiene otro path.
            cat = tmp / "catalog.tsv"
            cat.write_text(f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                           "libiconv\t1.19.1\t/data/data/com.termux/files/usr/nix/store/"
                           + "z" * 32 + "-termux-libiconv-1.19.1-x86_64\n")
            report = self.mod.generate(pj, "x86_64", cat, tmp / "flake", None)
            self.assertEqual(report["packages"], 0)
            self.assertIn("hello", report["skipped_detail"])
            self.assertIn("libiconv", report["skipped_detail"]["hello"])

    def test_nombre_con_punto_se_sanea(self):
        self.assertEqual(self.mod.attr_name_for("aspnetcore-runtime-10.0"),
                         "aspnetcore-runtime-10_0")

    def test_bundle_sha256_estable_y_manifiesto(self):
        repo_tp = ROOT / "nix" / "termuxpkgs"
        digest = self.mod.bundle_sha256(repo_tp)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(digest, self.mod.bundle_sha256(repo_tp))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", None, out, None)
            self.assertEqual(
                (out / "termuxpkgs.sha256").read_text().strip(), digest)
            self.assertEqual(
                self.mod.bundle_sha256(out / "termuxpkgs"), digest)

    def test_sin_catalogo_expone_todo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            out = tmp / "flake"
            report = self.mod.generate(pj, "x86_64", None, out, None)
            self.assertEqual(report["packages"], 2)
            self.assertEqual(report["skipped"], 0)

    def _gen_with_autonomy(self, autonomy):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp = Path(tmp.name)
        pj = tmp / "packages.json"
        pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
        out = tmp / "flake"
        report = self.mod.generate(pj, "x86_64", None, out, None,
                                   autonomy=autonomy)
        data = json.loads((out / "catalog.json").read_text())
        return report, data, (out / "flake.nix").read_text()

    def test_autonomy_default_es_unclassified(self):
        report, data, flake = self._gen_with_autonomy(None)
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "unclassified")
        self.assertEqual(data["packages"]["libiconv"]["meta"]["autonomy"],
                         "unclassified")
        self.assertEqual(report["autonomy"]["unclassified"], 2)
        self.assertEqual(report["autonomy"]["static"], 0)
        self.assertEqual(report["autonomy"]["verified"], 0)
        # El flake expone el campo (p.meta ya lo trae y hay fallback explícito).
        self.assertIn("autonomy = p.meta.autonomy or \"unclassified\"", flake)
        self.assertEqual(report["packages"], 2)

    def test_autonomy_static_clase_y_storepath_coincide(self):
        autonomy = {
            "packages": {
                "hello": "static:autonomous",
                "libiconv": {
                    "class": "path-adaptable",
                    "storePath": LIBICONV_OUT,
                    "verified": False,
                },
            }
        }
        report, data, _flake = self._gen_with_autonomy(autonomy)
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertEqual(data["packages"]["libiconv"]["meta"]["autonomy"],
                         "static:path-adaptable")
        self.assertEqual(report["autonomy"]["static"], 2)
        self.assertEqual(report["autonomy"]["ignored"], {})

    def test_autonomy_final_explicito_launch(self):
        # Forma abreviada en la raíz (sin clave "packages") y clase bare.
        report, data, _flake = self._gen_with_autonomy(
            {"hello": "wrapper", "libiconv": "static:special"})
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "static:wrapper")
        self.assertEqual(data["packages"]["libiconv"]["meta"]["autonomy"],
                         "static:special")

    def test_verified_s2_solo_con_verified_true_y_evidencia(self):
        autonomy = {"packages": {
            "hello": {
                "class": "autonomous",
                "storePath": HELLO_OUT,
                "verified": True,
                "evidence": "run 49965058332",
            },
            "libiconv": {
                "class": "autonomous",
                "storePath": LIBICONV_OUT,
                "verified": True,
            },
        }}
        report, data, _flake = self._gen_with_autonomy(autonomy)
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "verified-s2")
        # verified=true sin evidence/run degrada a static:<clase>.
        self.assertEqual(data["packages"]["libiconv"]["meta"]["autonomy"],
                         "static:autonomous")
        self.assertEqual(report["autonomy"]["verified"], 1)
        self.assertIn("libiconv", report["autonomy"]["ignored"])
        self.assertIn("evidence", report["autonomy"]["ignored"]["libiconv"])

        # verified no booleano (p.ej. "true" cadena) no cuenta.
        _report, data2, _flake2 = self._gen_with_autonomy({"packages": {
            "hello": {"class": "autonomous", "verified": "true",
                      "evidence": "run 1"},
        }})
        self.assertEqual(data2["packages"]["hello"]["meta"]["autonomy"],
                         "static:autonomous")

    def test_verified_s2_allowlist_fail_closed_por_clase(self):
        # Solo autonomous es verificable. Clases no admitidas degradan a
        # static:<clase> y se anotan en ignored con motivo.
        for cls in ("special", "rebuild-required", "wrapper", "path-adaptable"):
            autonomy = {"packages": {
                "hello": {
                    "class": cls,
                    "storePath": HELLO_OUT,
                    "verified": True,
                    "evidence": "run 123",
                },
            }}
            report, data, _flake = self._gen_with_autonomy(autonomy)
            self.assertEqual(
                data["packages"]["hello"]["meta"]["autonomy"],
                f"static:{cls}", f"{cls} no puede ser verified-s2")
            self.assertEqual(report["autonomy"]["verified"], 0)
            self.assertIn("hello", report["autonomy"]["ignored"])
            self.assertIn("no verificable",
                          report["autonomy"]["ignored"]["hello"])
            self.assertNotIn("evidence",
                             report["autonomy"]["ignored"]["hello"])
        # autonomous con evidencia no vacía sí mantiene la promesa.
        _report, data, _flake = self._gen_with_autonomy({"packages": {
            "hello": {
                "class": "autonomous",
                "storePath": HELLO_OUT,
                "verified": True,
                "evidence": "run 123",
            },
        }})
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "verified-s2")

    def test_evidencia_booleana_o_cero_no_concede_verified_s2(self):
        for bad in (False, 0, 1, True, "", "   ", [], {}):
            autonomy = {"packages": {
                "hello": {"class": "autonomous", "storePath": HELLO_OUT,
                          "verified": True, "evidence": bad},
            }}
            report, data, _flake = self._gen_with_autonomy(autonomy)
            self.assertNotEqual(
                data["packages"]["hello"]["meta"]["autonomy"], "verified-s2",
                f"evidence={bad!r} no debe dar verified-s2")
            self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                             "static:autonomous")
            self.assertEqual(report["autonomy"]["verified"], 0)
            # run con el mismo valor inválido tampoco concede la promesa.
            autonomy_run = {"packages": {
                "hello": {"class": "autonomous", "storePath": HELLO_OUT,
                          "verified": True, "run": bad},
            }}
            _r2, data2, _f2 = self._gen_with_autonomy(autonomy_run)
            self.assertNotEqual(
                data2["packages"]["hello"]["meta"]["autonomy"], "verified-s2",
                f"run={bad!r} no debe dar verified-s2")

    def test_storepath_mismatch_no_aplica(self):
        autonomy = {"packages": {
            "hello": {
                "class": "autonomous",
                "storePath": "/data/data/com.termux/files/usr/nix/store/"
                             + "z" * 32 + "-termux-hello-otro",
            },
        }}
        report, data, _flake = self._gen_with_autonomy(autonomy)
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "unclassified")
        self.assertEqual(data["packages"]["libiconv"]["meta"]["autonomy"],
                         "unclassified")
        self.assertIn("hello", report["autonomy"]["ignored"])
        self.assertIn("storePath", report["autonomy"]["ignored"]["hello"])
        self.assertEqual(report["autonomy"]["unclassified"], 2)

    def test_clase_desconocida_fail_closed(self):
        autonomy = {"packages": {"hello": "static:magic"}}
        report, data, _flake = self._gen_with_autonomy(autonomy)
        self.assertEqual(data["packages"]["hello"]["meta"]["autonomy"],
                         "unclassified")
        self.assertIn("hello", report["autonomy"]["ignored"])
        self.assertIn("clase desconocida",
                      report["autonomy"]["ignored"]["hello"])

    def test_json_invalido_y_estructura_rota_son_error_claro(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{no-es-json")
            with self.assertRaises(SystemExit) as ctx:
                self.mod.load_autonomy_file(bad)
            self.assertIn("inválido", str(ctx.exception))
            with self.assertRaises(SystemExit):
                self.mod.parse_autonomy_document([1, 2])
            with self.assertRaises(SystemExit):
                self.mod.parse_autonomy_document({"packages": []})

    def test_reuse_flake_tar_conserva_catalogo_y_actualiza_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                f"libiconv\t1.19.1\t{LIBICONV_OUT}\n")
            base_dir = tmp / "base-flake"
            self.mod.generate(pj, "x86_64", cat, base_dir,
                              "2026-01-01T00:00:00Z")
            # Simula un flake publicado sin los campos meta nuevos.
            cpath = base_dir / "catalog.json"
            cdata = json.loads(cpath.read_text())
            for e in cdata["packages"].values():
                e["meta"].pop("mainProgram", None)
                e["meta"].pop("mainProgramPath", None)
                e["meta"].pop("symlinkRepair", None)
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            base_tar = tmp / "base-flake.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            # El packages.json en vivo puede haber derivado (versión futura):
            # reuse no reconstruye con él, conserva el outPath del base.
            live = tmp / "live.json"
            live.write_text(json.dumps({
                "hello": dict(HELLO, version="9.9.9"),
                "libiconv": dict(LIBICONV, version="9.9.9"),
            }))
            out = tmp / "out"
            report = self.mod.generate(live, "x86_64", cat, out,
                                       "2026-02-02T00:00:00Z",
                                       reuse_flake_tar=base_tar)
            self.assertTrue(report["reusedFlakeCatalog"])
            self.assertEqual(report["packages"], 2)
            self.assertEqual(report["skipped"], 0)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(data["packages"]["hello"]["outPath"], HELLO_OUT)
            self.assertEqual(data["packages"]["hello"]["publishedDrvPath"],
                             HELLO_DRV)
            self.assertEqual(data["packages"]["hello"]["meta"]["mainProgram"],
                             "hello")
            self.assertEqual(
                data["packages"]["hello"]["meta"]["mainProgramPath"],
                "bin/hello")
            self.assertTrue((out / "s2-packages.json").is_file())
            self.assertTrue((out / "s2-packages.tsv").is_file())
            # Un outPath que no coincide con catalog.tsv no se reutiliza.
            cat2 = tmp / "catalog2.tsv"
            cat2.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                "libiconv\t1.19.1\t/data/data/com.termux/files/usr/nix/store/"
                + "z" * 32 + "-termux-libiconv-1.19.1-x86_64\n")
            out2 = tmp / "out2"
            report2 = self.mod.generate(live, "x86_64", cat2, out2,
                                        None, reuse_flake_tar=base_tar)
            # libiconv no coincide y hello depende de él: ambos se omiten.
            self.assertEqual(report2["packages"], 0)
            self.assertEqual(report2["skipped"], 2)
            self.assertIn("difiere del catálogo base",
                          report2["skipped_detail"]["libiconv"])
            self.assertIn("dependencia no expuesta en el flake",
                          report2["skipped_detail"]["hello"])

    def test_reuse_flake_tar_reconstruye_s2_desde_receta(self):
        """Con --s2-packages, reuse conserva el catálogo S1 del flake base
        pero reconstruye las derivaciones S2 publicadas según la receta
        actual (sustituye al s2-packages.json del flake base)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                f"libiconv\t1.19.1\t{LIBICONV_OUT}\n")
            base_dir = tmp / "base-flake"
            self.mod.generate(pj, "x86_64", cat, base_dir,
                              "2026-01-01T00:00:00Z")
            base_tar = tmp / "base-flake.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            recipe_doc = json.loads(
                (ROOT / "s2" / "packages.json").read_text())
            entry = dict(recipe_doc["packages"]["brotli"])
            entry.update({
                "attr": "s2-hello", "origin": "hello",
                "closureDeps": [], "tools": [],
                "hostTools": ["patchelf"],
            })
            recipe_doc = dict(recipe_doc)
            recipe_doc["packages"] = {"hello": entry}
            recipe_path = tmp / "recipe.json"
            recipe_path.write_text(json.dumps(recipe_doc))
            out = tmp / "out"
            report = self.mod.generate(
                pj, "x86_64", cat, out, "2026-02-02T00:00:00Z",
                s2_packages=recipe_path, reuse_flake_tar=base_tar)
            self.assertTrue(report["reusedFlakeCatalog"])
            self.assertEqual(report["s2"]["packages"], 1)
            s2 = json.loads((out / "s2-packages.json").read_text())
            self.assertEqual(set(s2["packages"]), {"s2-hello"})
            s2_hello = s2["packages"]["s2-hello"]
            self.assertEqual(s2_hello["origin"], "hello")
            self.assertEqual(s2_hello["originOutPath"], HELLO_OUT)
            self.assertTrue(s2_hello["outPath"].startswith(
                "/data/data/com.termux/files/usr/nix/store/"))
            # El outPath S2 derivado sin packages.json vivo coincide con el
            # que produce la generación fresca (mismo hashInput del S1).
            fresh_out = tmp / "fresh-out"
            self.mod.generate(
                pj, "x86_64", cat, fresh_out, "2026-02-02T00:00:00Z",
                s2_packages=recipe_path)
            fresh_s2 = json.loads(
                (fresh_out / "s2-packages.json").read_text())
            self.assertEqual(s2_hello["outPath"],
                             fresh_s2["packages"]["s2-hello"]["outPath"])
            self.assertEqual(s2_hello["originOutPath"],
                             fresh_s2["packages"]["s2-hello"]["originOutPath"])
            tsv = (out / "s2-packages.tsv").read_text()
            self.assertIn(f"s2-hello\thello\t{s2_hello['outPath']}", tsv)
            # Sin receta se conserva el s2-packages.json del flake base.
            out2 = tmp / "out2"
            self.mod.generate(pj, "x86_64", cat, out2,
                              None, reuse_flake_tar=base_tar)
            base_s2 = json.loads((base_dir / "s2-packages.json").read_text())
            reused_s2 = json.loads((out2 / "s2-packages.json").read_text())
            self.assertEqual(reused_s2, base_s2)

    def test_reuse_flake_con_aptname_punteado_no_confunde_attr(self):
        """El catálogo base indexa por attr Nix ('.'->'_') pero S2 usa el
        aptName real con punto; el hashInput debe resolverse por la clave
        base, no por el aptName."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dot = dict(HELLO, pname="aspnetcore-runtime-10.0",
                       version="10.0.16-2", depends=[],
                       url="https://example.invalid/aspnetcore.deb")
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"aspnetcore-runtime-10.0": dot}))
            base_dir = tmp / "base-flake"
            self.mod.generate(pj, "x86_64", None, base_dir,
                              "2026-01-01T00:00:00Z")
            base_cat = json.loads((base_dir / "catalog.json").read_text())
            self.assertIn("aspnetcore-runtime-10_0", base_cat["packages"])
            entry = base_cat["packages"]["aspnetcore-runtime-10_0"]
            self.assertEqual(entry["aptName"], "aspnetcore-runtime-10.0")
            base_tar = tmp / "base-flake.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            cat = tmp / "catalog.tsv"
            cat.write_text("aspnetcore-runtime-10.0\t10.0.16-2\t"
                           + entry["outPath"] + "\n")
            recipe_doc = json.loads(
                (ROOT / "s2" / "packages.json").read_text())
            spec = dict(recipe_doc["packages"]["brotli"])
            spec.update({
                "attr": "s2-aspnetcore", "origin": "aspnetcore-runtime-10.0",
                "closureDeps": [], "tools": [],
                "hostTools": ["patchelf"],
            })
            recipe_doc = dict(recipe_doc)
            recipe_doc["packages"] = {"aspnetcore-runtime-10.0": spec}
            recipe_path = tmp / "recipe.json"
            recipe_path.write_text(json.dumps(recipe_doc))
            out = tmp / "out"
            report = self.mod.generate(
                pj, "x86_64", cat, out, "2026-02-02T00:00:00Z",
                s2_packages=recipe_path, reuse_flake_tar=base_tar)
            self.assertTrue(report["reusedFlakeCatalog"])
            self.assertEqual(report["s2"]["packages"], 1)
            s2 = json.loads((out / "s2-packages.json").read_text())
            self.assertEqual(s2["packages"]["s2-aspnetcore"]["origin"],
                             "aspnetcore-runtime-10.0")

    def test_nps015_traza_referencia_logica_y_preserva_entrada_base(self):
        # Función de traza: un inputDrv inmutable antiguo no coincide con el
        # drvPath del proveedor lógico seleccionado actualmente.
        store = "/data/data/com.termux/files/usr/nix/store/"
        old_out = store + "a" * 32 + "-termux-dep-0.9-x86_64"
        old_content = self.mod.aterm_drv(
            drv_name="termux-dep-0.9-x86_64", system="x86_64-android",
            out_path=old_out, out_env=old_out, input_drvs=[], input_srcs=[],
            args=["-c", "true"])
        old_drv = self.mod.make_store_path(
            "text", "sha256:" + self.mod.sha256_hex(old_content.encode()),
            "termux-dep-0.9-x86_64.drv")
        new_drv = store + "b" * 32 + "-termux-dep-1.0-x86_64.drv"
        content = self.mod.aterm_drv(
            drv_name="termux-app-1.0-x86_64", system="x86_64-android",
            out_path=store + "c" * 32 + "-termux-app-1.0-x86_64",
            out_env=store + "c" * 32 + "-termux-app-1.0-x86_64",
            input_drvs=[(old_drv, ["out"])], input_srcs=[],
            args=["-c", "true"])
        trace = self.mod.trace_logical_references(
            {"deps": ["dep"], "drvContent": content}, {"dep": new_drv})
        self.assertFalse(trace["ok"])
        self.assertIn(old_drv, trace["stale"])
        self.assertIn(new_drv, trace["missing"])
        ok_trace = self.mod.trace_logical_references(
            {"deps": ["dep"], "drvContent": content}, {"dep": old_drv})
        self.assertTrue(ok_trace["ok"])

        # Generación con reutilización: el inputDrv histórico se materializa
        # como hiddenDrv, no se sustituye en drvContent y queda trazado como
        # referencia lógica histórica distinta del proveedor seleccionado.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            base_dir = tmp / "base"
            self.mod.generate(pj, "x86_64", None, base_dir,
                              "2026-01-01T00:00:00Z")
            cpath = base_dir / "catalog.json"
            cdata = json.loads(cpath.read_text())
            hello = cdata["packages"]["hello"]
            selected_drv = cdata["packages"]["libiconv"]["drvPath"]
            hello["drvContent"] = hello["drvContent"].replace(
                selected_drv, old_drv)
            hello["hiddenInputs"] = [old_drv]
            cdata["hiddenDrvs"] = {
                old_drv: {
                    "name": "termux-dep-0.9-x86_64.drv",
                    "content": old_content,
                    "deps": [],
                },
            }
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            base_tar = tmp / "base.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            empty = tmp / "empty.json"
            empty.write_text("{}")
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{hello['outPath']}\n"
                f"libiconv\t1.19.1\t"
                f"{cdata['packages']['libiconv']['outPath']}\n")
            out = tmp / "out"
            report = self.mod.generate(
                empty, "x86_64", cat, out, "2026-02-02T00:00:00Z",
                reuse_flake_tar=base_tar)
            self.assertEqual(report["skipped"], 0)
            out_cat = json.loads((out / "catalog.json").read_text())
            self.assertIn("hello", out_cat["packages"])
            self.assertIn("libiconv", out_cat["packages"])
            hello_out = out_cat["packages"]["hello"]
            self.assertIn(old_drv, hello_out["drvContent"])
            self.assertNotIn(selected_drv, hello_out["drvContent"])
            self.assertEqual(hello_out["hiddenInputs"], [old_drv])
            refs = hello_out["logicalReferences"]
            self.assertEqual(refs["historicalInputDrvs"], [old_drv])
            self.assertEqual(refs["selectedProviderDrvs"]["libiconv"],
                             selected_drv)
            self.assertIn(selected_drv, refs["missingProviderDrvs"])
            self.assertEqual(
                out_cat["hiddenDrvs"][old_drv]["content"], old_content)
            self.assertEqual(
                out_cat["hiddenDrvs"][old_drv]["name"],
                "termux-dep-0.9-x86_64.drv")

            # NPS-015 (B+D): con metadatos cualificados de Workstream B en el
            # flake base, la traza usa el proveedor lógico cualificado y
            # expone el cierre runtime efectivo sin sustituir la referencia
            # histórica embebida.
            cdata["packages"]["hello"]["qualified"] = "termux-main/hello"
            cdata["packages"]["libiconv"]["qualified"] = "termux-main/libiconv"
            cdata["packages"]["hello"]["dependsQualified"] = {
                "libiconv": "termux-main/libiconv"}
            cdata["packages"]["libiconv"]["provides"] = ["libiconv-cap"]
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            out2 = tmp / "out2"
            self.mod.generate(
                empty, "x86_64", cat, out2, "2026-02-02T00:00:00Z",
                reuse_flake_tar=base_tar)
            out_cat2 = json.loads((out2 / "catalog.json").read_text())
            hello2 = out_cat2["packages"]["hello"]
            refs2 = hello2["logicalReferences"]
            self.assertEqual(
                refs2["providerSources"]["libiconv"], "qualified-provider")
            self.assertEqual(
                refs2["selectedProviderQualified"]["libiconv"],
                "termux-main/libiconv")
            self.assertEqual(refs2["historicalInputDrvs"], [old_drv])
            self.assertIn(old_drv, refs2["effectiveRuntimeClosure"])
            self.assertIn(selected_drv, refs2["effectiveRuntimeClosure"])
            self.assertIn(old_drv, hello2["hiddenInputs"])
            self.assertIn(old_drv, out_cat2["hiddenDrvs"])

            # Si la referencia histórica no está en el flake base no se puede
            # materializar: la entrada se omite con diagnóstico, no se oculta.
            cdata["hiddenDrvs"].pop(old_drv, None)
            cdata["packages"]["hello"].pop("hiddenInputs", None)
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            cdata.pop("hiddenDrvs")
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            base_bad = tmp / "base-bad.tar.gz"
            with tarfile.open(base_bad, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            out_bad = tmp / "out-bad"
            report_bad = self.mod.generate(
                empty, "x86_64", cat, out_bad, "2026-02-02T00:00:00Z",
                reuse_flake_tar=base_bad)
            self.assertIn("hello", report_bad["skipped_detail"])
            self.assertIn("inputDrv histórico no materializable",
                          report_bad["skipped_detail"]["hello"])
            bad_cat = json.loads((out_bad / "catalog.json").read_text())
            self.assertNotIn("hello", bad_cat["packages"])
            self.assertIn("libiconv", bad_cat["packages"])
            self.assertNotIn("hiddenDrvs", bad_cat)

    def test_nps006_contrato_builder_s1_declarado(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", None, out,
                              "2026-01-01T00:00:00Z")
            data = json.loads((out / "catalog.json").read_text())
            contract = data["s1BuilderContract"]
            self.assertEqual(contract["schema"], 1)
            self.assertEqual(contract["stage"], "parity-locked-s1")
            self.assertFalse(contract["pinned"])
            self.assertIn("bash", contract["mutablePrefixTools"])
            self.assertIn("Recipe v4", contract["migration"])
            flake = (out / "flake.nix").read_text()
            self.assertIn("s1BuilderContract = data.s1BuilderContract", flake)

    def test_reuse_hash_inputs_puede_calcular_solo_raices_sanas(self):
        # Una entrada histórica inconsistente (dependiente de un drv ya
        # reemplazado en el base) no debe bloquear el cálculo para raíces
        # no relacionadas (orígenes S2).
        good_dep = {
            "outPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "a" * 32 + "-termux-dep-1.0-x86_64",
            "drvPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "b" * 32 + "-termux-dep-1.0-x86_64.drv",
            "deps": [],
            "name": "termux-dep-1.0-x86_64",
            "drvContent": 'Derive([("out","/data/data/com.termux/files/usr/nix/store/'
                          + "a" * 32 + '-termux-dep-1.0-x86_64","","")],[],[],'
                          '"x86_64-android","/bin/sh",["-c","x"],[])',
        }
        good = {
            "outPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "c" * 32 + "-termux-good-1.0-x86_64",
            "drvPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "d" * 32 + "-termux-good-1.0-x86_64.drv",
            "deps": ["dep"],
            "name": "termux-good-1.0-x86_64",
            "drvContent": 'Derive([("out","/data/data/com.termux/files/usr/nix/store/'
                          + "c" * 32 + '-termux-good-1.0-x86_64","","")],[("'
                          + "/data/data/com.termux/files/usr/nix/store/"
                          + "b" * 32
                          + '-termux-dep-1.0-x86_64.drv",["out"])],[],"x86_64-android",'
                          '"/bin/sh",["-c","x"],[])',
        }
        stale = {
            "outPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "e" * 32 + "-termux-stale-1.0-x86_64",
            "drvPath": "/data/data/com.termux/files/usr/nix/store/"
                       + "f" * 32 + "-termux-stale-1.0-x86_64.drv",
            "deps": ["dep"],
            "name": "termux-stale-1.0-x86_64",
            "drvContent": 'Derive([("out","/data/data/com.termux/files/usr/nix/store/'
                          + "e" * 32 + '-termux-stale-1.0-x86_64","","")],[("'
                          + "/data/data/com.termux/files/usr/nix/store/"
                          + "9" * 32
                          + '-termux-dep-0.9-x86_64.drv",["out"])],[],"x86_64-android",'
                          '"/bin/sh",["-c","x"],[])',
        }
        entries = {"dep": good_dep, "good": good, "stale": stale}
        with self.assertRaises(SystemExit):
            self.mod._reuse_hash_inputs(entries)
        only = self.mod._reuse_hash_inputs(entries, roots=["good"])
        self.assertIn("good", only)
        self.assertIn("dep", only)
        self.assertNotIn("stale", only)

    def test_reuse_no_propaga_hash_input_vacio_a_s2(self):
        """Una entrada base histórica rota solo se tolera si S2 no la usa;
        si es origen/cierre de un paquete S2 falla cerrado."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            cat = tmp / "catalog.tsv"
            cat.write_text(
                f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                f"libiconv\t1.19.1\t{LIBICONV_OUT}\n")
            base_dir = tmp / "base-flake"
            self.mod.generate(pj, "x86_64", cat, base_dir,
                              "2026-01-01T00:00:00Z")
            cpath = base_dir / "catalog.json"
            cdata = json.loads(cpath.read_text())
            stale = json.loads(json.dumps(cdata["packages"]["hello"]))
            stale_out = ("/data/data/com.termux/files/usr/nix/store/"
                         + "e" * 32 + "-termux-stale-1.0-x86_64")
            stale.update({
                "aptName": "stale", "pname": "stale", "version": "1.0",
                "name": "termux-stale-1.0-x86_64", "outPath": stale_out,
                "drvContent": 'Derive([("out","' + stale_out + '","","")],'
                              '[("' + "/data/data/com.termux/files/usr/nix/"
                              "store/" + "9" * 32
                              + '-termux-ausente-1.0-x86_64.drv",["out"])],[],'
                              '"x86_64-android","/bin/sh",["-c","x"],[])',
                "deps": ["hello"],
            })
            stale.pop("hashInput", None)
            cdata["packages"]["stale"] = stale
            cpath.write_text(json.dumps(cdata, sort_keys=True,
                                        separators=(",", ":")) + "\n")
            base_tar = tmp / "base-flake.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            cat2 = tmp / "catalog2.tsv"
            cat2.write_text(cat.read_text()
                            + f"stale\t1.0\t{stale_out}\n")
            recipe_doc = json.loads(
                (ROOT / "s2" / "packages.json").read_text())
            entry = dict(recipe_doc["packages"]["brotli"])
            entry.update({
                "attr": "s2-hello", "origin": "hello",
                "closureDeps": [], "tools": [],
                "hostTools": ["patchelf"],
            })
            recipe_doc = dict(recipe_doc)
            recipe_doc["packages"] = {"hello": entry}
            recipe_path = tmp / "recipe.json"
            recipe_path.write_text(json.dumps(recipe_doc))
            out = tmp / "out"
            report = self.mod.generate(
                pj, "x86_64", cat2, out, "2026-02-02T00:00:00Z",
                s2_packages=recipe_path, reuse_flake_tar=base_tar)
            self.assertEqual(report["s2"]["packages"], 1)
            # Ahora S2 depende de la entrada base rota: debe fallar cerrado.
            entry2 = dict(entry, closureDeps=["stale"])
            recipe_doc["packages"] = {"hello": entry2}
            recipe_path.write_text(json.dumps(recipe_doc))
            with self.assertRaises(SystemExit) as ctx:
                self.mod.generate(
                    pj, "x86_64", cat2, tmp / "out2",
                    "2026-02-02T00:00:00Z",
                    s2_packages=recipe_path, reuse_flake_tar=base_tar)
            self.assertIn("requerido por S2", str(ctx.exception))

    def test_reuse_hash_inputs_ordena_por_hash_no_por_drvpath(self):
        # Dos deps con hashes cuyo orden se invierte respecto a sus drvPath
        # originales (caso real zip/libandroid-support/libbz2).
        store = "/data/data/com.termux/files/usr/nix/store/"
        drv_a = store + "1" * 32 + "-termux-demo-a-1.0-x86_64.drv"
        drv_b = store + "2" * 32 + "-termux-demo-b-1.0-x86_64.drv"
        out_a = store + "a" * 32 + "-termux-demo-a-1.0-x86_64"
        out_b = store + "b" * 32 + "-termux-demo-b-1.0-x86_64"
        content_a = content_b = None
        for i in range(200):
            ca = self.mod.aterm_drv(
                drv_name="termux-demo-a-1.0-x86_64", system="x86_64-android",
                out_path=out_a, out_env=out_a, input_drvs=[],
                input_srcs=[store + f"{i:032x}-a.deb"], args=["-c", "true"])
            cb = self.mod.aterm_drv(
                drv_name="termux-demo-b-1.0-x86_64", system="x86_64-android",
                out_path=out_b, out_env=out_b, input_drvs=[],
                input_srcs=[store + f"{i:032x}-b.deb"], args=["-c", "true"])
            ha = self.mod.sha256_hex(ca.encode())
            hb = self.mod.sha256_hex(cb.encode())
            if ha > hb:
                content_a, content_b = ca, cb
                break
        self.assertIsNotNone(content_a)
        app_out = store + "4" * 32 + "-termux-demo-app-1.0-x86_64"
        app_drv = store + "3" * 32 + "-termux-demo-app-1.0-x86_64.drv"
        deb_app = store + "5" * 32 + "-app.deb"
        app_args = ["-c", "true"]
        app_content = self.mod.aterm_drv(
            drv_name="termux-demo-app-1.0-x86_64", system="x86_64-android",
            out_path=app_out, out_env=app_out,
            input_drvs=[(drv_a, ["out"]), (drv_b, ["out"])],
            input_srcs=[deb_app], args=app_args)
        entries = {
            "demo-a": {"aptName": "demo-a", "name": "termux-demo-a-1.0-x86_64",
                       "outPath": out_a, "drvPath": drv_a,
                       "publishedDrvPath": drv_a, "drvContent": content_a,
                       "deps": []},
            "demo-b": {"aptName": "demo-b", "name": "termux-demo-b-1.0-x86_64",
                       "outPath": out_b, "drvPath": drv_b,
                       "publishedDrvPath": drv_b, "drvContent": content_b,
                       "deps": []},
            "demo-app": {"aptName": "demo-app",
                         "name": "termux-demo-app-1.0-x86_64",
                         "outPath": app_out, "drvPath": app_drv,
                         "publishedDrvPath": app_drv,
                         "drvContent": app_content,
                         "deps": ["demo-a", "demo-b"]},
        }
        hi = self.mod._reuse_hash_inputs(entries)
        ha, hb = hi["demo-a"], hi["demo-b"]
        self.assertGreater(ha, hb)
        expected_preserved = self.mod.aterm_drv(
            drv_name="termux-demo-app-1.0-x86_64", system="x86_64-android",
            out_path=app_out, out_env=app_out,
            input_drvs=[(ha, ["out"]), (hb, ["out"])],
            input_srcs=[deb_app], args=app_args)
        expected = self.mod.sha256_hex(expected_preserved.encode())
        self.assertEqual(hi["demo-app"], expected)

    def test_provenance_emitida_coherente_y_sensible_a_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", None, out,
                              "2026-01-01T00:00:00Z",
                              converter_rev="conv-9", recipe_version="3")
            data = json.loads((out / "catalog.json").read_text())
            prov = data["provenance"]
            self.assertEqual(set(prov), {
                "schema", "arch", "system", "storeDir", "converterRev",
                "recipeVersion", "metadataRev", "derivationRev", "closureRev",
                "hiddenDrvsRev", "catalogId"})
            self.assertEqual(prov["converterRev"], "conv-9")
            self.assertEqual(prov["recipeVersion"], "3")
            self.assertEqual(
                prov, self.mod.catalog_provenance(data, "conv-9", "3"))
            base = prov["catalogId"]
            # Conversor y receta forman parte de la identidad del catálogo.
            self.assertNotEqual(
                base, self.mod.catalog_provenance(data, "conv-8", "3")["catalogId"])
            self.assertNotEqual(
                base, self.mod.catalog_provenance(data, "conv-9", "2")["catalogId"])
            # Metadata distinta cambia metadataRev y catalogId, no la
            # identidad de derivación.
            meta = json.loads(json.dumps(data))
            meta["packages"]["hello"]["meta"]["description"] = "otra"
            p2 = self.mod.catalog_provenance(meta, "conv-9", "3")
            self.assertNotEqual(prov["metadataRev"], p2["metadataRev"])
            self.assertEqual(prov["derivationRev"], p2["derivationRev"])
            self.assertNotEqual(base, p2["catalogId"])
            # Cambiar el drv/outPath de un paquete cambia derivationRev.
            ident = json.loads(json.dumps(data))
            ident["packages"]["hello"]["outPath"] += "-x"
            p3 = self.mod.catalog_provenance(ident, "conv-9", "3")
            self.assertNotEqual(prov["derivationRev"], p3["derivationRev"])
            # drvs ocultos y deps externas entran en hiddenDrvsRev.
            hidden = json.loads(json.dumps(data))
            hidden["hiddenDrvs"] = {
                "/data/data/com.termux/files/usr/nix/store/" + "h" * 32 +
                "-oculto.drv": {"name": "oculto.drv",
                                "content": "Derive([], [], [], \"a\", \"\", [])",
                                "deps": []}}
            pe = self.mod.catalog_provenance(hidden, "conv-9", "3")
            self.assertNotEqual(prov["hiddenDrvsRev"], pe["hiddenDrvsRev"])
            ext = json.loads(json.dumps(data))
            ext["extDeps"] = {"dep": {"content": "x", "deps": []}}
            px = self.mod.catalog_provenance(ext, "conv-9", "3")
            self.assertNotEqual(pe["hiddenDrvsRev"], px["hiddenDrvsRev"])
            # Arquitectura/store dir distintos no comparten catalogId.
            other = json.loads(json.dumps(data))
            other["storeDir"] = "/otro/store"
            self.assertNotEqual(
                base, self.mod.catalog_provenance(other, "conv-9", "3")["catalogId"])

    def test_checkpoint_snapshot_reconstruye_deps_antiguas(self):
        # --checkpoint-tsv usa las rutas de deps del snapshot y metadatos base
        # aunque el índice vivo haya actualizado una dependencia.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dep = dict(LIBICONV, pname="libiconv", version="1.19.1",
                       depends=[])
            hello = dict(HELLO, version="2.12.3-1", depends=["libiconv"])
            # Flake base con la dependencia antigua; sin hello para forzar
            # reconstrucción con metadatos vivos + deps del checkpoint.
            pj_base = tmp / "base.json"
            pj_base.write_text(json.dumps({"libiconv": dep}))
            cat_base = tmp / "base-cat.tsv"
            cat_base.write_text(f"libiconv\t1.19.1\t{LIBICONV_OUT}\n")
            base_dir = tmp / "base"
            self.mod.generate(pj_base, "x86_64", cat_base, base_dir,
                              "2026-01-01T00:00:00Z")
            base_tar = tmp / "base.tar.gz"
            with tarfile.open(base_tar, "w:gz") as tf:
                for name in ("catalog.json", "s2-packages.json",
                             "s2-packages.tsv"):
                    tf.add(base_dir / name, arcname="./" + name)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps({"hello": hello, "libiconv": dep}))
            cat = tmp / "catalog.tsv"
            cat.write_text(f"hello\t2.12.3-1\t{HELLO_OUT}\n"
                           f"libiconv\t1.19.1\t{LIBICONV_OUT}\n")
            done = tmp / "done.tsv"
            done.write_text(
                f"hello\t{HELLO_OUT}\tx86_64\t2.12.3-1\t"
                f"{hello['sha256']}\tapt-semantics-2\t{LIBICONV_OUT}\t1\n"
                f"libiconv\t{LIBICONV_OUT}\tx86_64\t1.19.1\t"
                f"{dep['sha256']}\tapt-semantics-2\t\t1\n")
            live_dep = dict(dep, version="9.9.9", sha256="f" * 64)
            live = tmp / "live.json"
            live.write_text(json.dumps({"hello": hello,
                                        "libiconv": live_dep}))
            out = tmp / "snap"
            report = self.mod.generate(
                live, "x86_64", cat, out, "2026-02-02T00:00:00Z",
                reuse_flake_tar=base_tar, checkpoint_tsv=done)
            self.assertTrue(report.get("checkpointSnapshot"))
            self.assertEqual(report["packages"], 2)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(data["packages"]["hello"]["outPath"], HELLO_OUT)
            self.assertEqual(data["packages"]["libiconv"]["outPath"],
                             LIBICONV_OUT)


if __name__ == "__main__":
    unittest.main()
