#!/usr/bin/env python3
"""Cualificación privada S2 v2: receta candidata, modo opt-in y bindings.

Garantiza que:
- el adaptador v2 y la receta pública v1 permanecen intactos;
- ``build_s2_packages(candidate_v2=True)`` usa ``s2-adapt-v2.py`` fijado por
  sha256 y marca la salida como candidata privada no publicada;
- la receta candidata no hereda bindings ni ``verified-s2`` de la v1;
- el documento de bindings privados es coherente con informes reales y falla
  cerrado ante manipulación o cambio del estado público.
"""
import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S2_PACKAGE = ROOT / "scripts" / "s2-package.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
ADAPTER_V2 = ROOT / "scripts" / "s2-adapt-v2.py"
RECIPE = ROOT / "s2" / "packages.json"
RECIPE_TOOL = ROOT / "ci" / "s2-candidate-v2-recipe.py"
BINDINGS = ROOT / "scripts" / "s2-candidate-v2-bindings.py"
SIGN = ROOT / "scripts" / "sign-metadata.sh"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


s2_mod = load_module("s2_package_candidate_test", S2_PACKAGE)
gen_mod = load_module("gen_flake_candidate_test", GEN_FLAKE)
bind_mod = load_module("s2_candidate_bindings_test", BINDINGS)


def pkg(name, version="1.0", arch="x86_64", depends=()):
    return {
        "pname": name, "version": version, "arch": arch,
        "system": f"{arch}-android",
        "url": f"https://example.invalid/{name}_{version}_{arch}.deb",
        "sha256": hashlib.sha256(name.encode()).hexdigest(),
        "depends": list(depends),
        "description": f"{name} description",
        "homepage": f"https://example.invalid/{name}",
    }


class CandidateV2RecipeTests(unittest.TestCase):
    def test_receta_candidata_quita_v1_y_conserva_transform(self):
        tmp = Path(tempfile.mkdtemp(prefix="s2-cand-recipe-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        before = hashlib.sha256(RECIPE.read_bytes()).hexdigest()
        out = tmp / "candidate.json"
        proc = subprocess.run(
            [sys.executable, str(RECIPE_TOOL), "--recipe", str(RECIPE),
             "--out", str(out), "--only", "ripgrep", "--only", "zlib"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(hashlib.sha256(RECIPE.read_bytes()).hexdigest(), before)
        doc = json.loads(out.read_text())
        self.assertEqual(set(doc["packages"]), {"ripgrep", "zlib"})
        public = s2_mod.load_recipe(RECIPE)
        for key, spec in doc["packages"].items():
            self.assertNotIn("bindings", spec)
            self.assertNotIn("binding", spec)
            self.assertFalse(spec["verified"])
            self.assertEqual(spec["evidence"], "")
            self.assertEqual(spec["transform"],
                             public["packages"][key]["transform"])
        s2_mod.validate_recipe(doc)

    def test_modo_v2_opt_in_fija_adaptador_y_v1_sigue_intacto(self):
        tmp = Path(tempfile.mkdtemp(prefix="s2-cand-data-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        doc = json.loads(RECIPE.read_text())
        doc["packages"] = {"ripgrep": doc["packages"]["ripgrep"]}
        for field in ("bindings", "binding"):
            doc["packages"]["ripgrep"].pop(field, None)
        doc["packages"]["ripgrep"].update({
            "verified": False, "verifiedArches": None,
            "evidence": "", "run": "", "review": ""})
        recipe = {"schema": 1, "hostTools": doc["hostTools"],
                  "packages": {k: {kk: vv for kk, vv in v.items()
                                   if kk not in ("bindings", "binding")}
                               for k, v in doc["packages"].items()}}
        recipe_path = tmp / "recipe.json"
        recipe_path.write_text(json.dumps(recipe))
        loaded = s2_mod.load_recipe(recipe_path)
        packages = {"ripgrep": pkg("ripgrep", "16.0.0", depends=["pcre2"]),
                    "pcre2": pkg("pcre2", "10.50"),
                    "patchelf": pkg("patchelf", "0.19.3", depends=["libc++"]),
                    "libc++": pkg("libc++", "1.0")}
        drvs = gen_mod.reconstruct(packages, "x86_64-android")
        exposed = {
            s2_mod.sanitize_attr(n): {
                "attr": s2_mod.sanitize_attr(n), "aptName": n,
                "outPath": info["out_path"], "drvPath": info["drv_path"]}
            for n, info in drvs.items()}
        v1, _ = s2_mod.build_s2_packages(
            packages=packages, drvs=drvs, exposed_s1=exposed, recipe=loaded,
            arch="x86_64", system="x86_64-android",
            scripts_dir=ROOT / "scripts", main_programs=gen_mod.MAIN_PROGRAMS)
        v2, report = s2_mod.build_s2_packages(
            packages=packages, drvs=drvs, exposed_s1=exposed, recipe=loaded,
            arch="x86_64", system="x86_64-android",
            scripts_dir=ROOT / "scripts", main_programs=gen_mod.MAIN_PROGRAMS,
            candidate_v2=True)
        self.assertNotIn("adapterVersion", v1)
        self.assertEqual(set(v1["scripts"]),
                         {"s2-build.py", "s2-adapt.py", "classify-autonomy.py"})
        self.assertEqual(v2["adapterVersion"], 2)
        self.assertTrue(v2["candidateOnly"])
        self.assertTrue(v2["privateOnly"])
        self.assertFalse(v2["published"])
        self.assertEqual(set(v2["scripts"]),
                         {"s2-build.py", "s2-adapt-v2.py",
                          "classify-autonomy.py"})
        actual_v2 = hashlib.sha256(ADAPTER_V2.read_bytes()).hexdigest()
        self.assertEqual(v2["scripts"]["s2-adapt-v2.py"]["sha256"], actual_v2)
        entry = v2["packages"]["s2-ripgrep"]
        self.assertEqual(entry["meta"]["autonomy"], "static:autonomous")
        self.assertEqual(entry["meta"]["s2AdapterVersion"], 2)
        self.assertTrue(entry["meta"]["s2CandidateOnly"])
        self.assertEqual(set(entry["scriptSha256"]),
                         {"s2-build.py", "s2-adapt-v2.py",
                          "classify-autonomy.py"})
        self.assertIn(v2["scripts"]["s2-adapt-v2.py"]["storePath"],
                      entry["drvContent"])
        self.assertNotIn(v1["scripts"]["s2-adapt.py"]["storePath"],
                         entry["drvContent"])
        self.assertNotEqual(
            entry["outPath"], v1["packages"]["s2-ripgrep"]["outPath"])
        self.assertEqual(entry["outPath"],
                         v2["packages"]["s2-ripgrep"]["outPath"])
        self.assertEqual(report["skipped"], 0)

        # Si el script v2 cambia sin actualizar el pin, falla cerrado.
        scripts_dir = tmp / "scripts"
        scripts_dir.mkdir()
        for name in ("s2-build.py", "s2-adapt-v2.py", "classify-autonomy.py",
                     "classify-autonomy.py"):
            src = ROOT / "scripts" / name
            if src.is_file():
                (scripts_dir / name).write_text(src.read_text() + "\n# x\n"
                                                if name == "s2-adapt-v2.py"
                                                else src.read_text())
        with self.assertRaises(SystemExit) as ctx:
            s2_mod.build_s2_packages(
                packages=packages, drvs=drvs, exposed_s1=exposed,
                recipe=loaded, arch="x86_64", system="x86_64-android",
                scripts_dir=scripts_dir, main_programs=gen_mod.MAIN_PROGRAMS,
                candidate_v2=True)
        self.assertIn("sha256", str(ctx.exception))

    def test_gen_flake_candidate_v2_expone_datos_privados(self):
        tmp = Path(tempfile.mkdtemp(prefix="s2-cand-flake-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        packages = {"ripgrep": pkg("ripgrep", "16.0.0", depends=["pcre2"]),
                    "pcre2": pkg("pcre2", "10.50"),
                    "patchelf": pkg("patchelf", "0.19.3", depends=["libc++"]),
                    "libc++": pkg("libc++", "1.0")}
        drvs = gen_mod.reconstruct(packages, "x86_64-android")
        pj = tmp / "packages.json"
        pj.write_text(json.dumps(packages))
        rows = [f"{n}\t{packages[n]['version']}\t{drvs[n]['out_path']}"
                for n in sorted(packages)]
        cat = tmp / "catalog.tsv"
        cat.write_text("\n".join(rows) + "\n")
        raw = json.loads(RECIPE.read_text())
        raw["packages"] = {"ripgrep": raw["packages"]["ripgrep"]}
        for field in ("bindings", "binding", "verifiedArches", "evidence",
                      "run", "review"):
            raw["packages"]["ripgrep"].pop(field, None)
        raw["packages"]["ripgrep"]["verified"] = False
        recipe_path = tmp / "candidate-recipe.json"
        recipe_path.write_text(json.dumps(raw))
        out = tmp / "flake"
        report = gen_mod.generate(pj, "x86_64", cat, out,
                                  "2026-01-01T00:00:00Z",
                                  s2_packages=recipe_path,
                                  candidate_v2=True)
        self.assertEqual(report["s2"]["packages"], 1)
        self.assertEqual(report["s2"]["autonomy"]["verified"], 0)
        s2 = json.loads((out / "s2-packages.json").read_text())
        self.assertEqual(s2["adapterVersion"], 2)
        self.assertTrue(s2["candidateOnly"])
        self.assertFalse(s2["published"])
        self.assertIn("s2-adapt-v2.py", s2["scripts"])
        self.assertNotIn("s2-adapt.py", s2["scripts"])


class CandidateBindingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="s2-cand-bind-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pub = bind_mod.public_state(ROOT)
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.s2_json = self.tmp / "s2-packages.json"
        s2 = {
            "schema": 1, "arch": "x86_64", "system": "x86_64-android",
            "storeDir": "/data/data/com.termux/files/usr/nix/store",
            "adapterVersion": 2, "candidateOnly": True, "privateOnly": True,
            "published": False,
            "scripts": {"s2-adapt-v2.py": {
                "sha256": self.pub["candidateAdapterSha256"]}},
            "hostTools": {},
            "packages": {"s2-ripgrep": {
                "attr": "s2-ripgrep", "origin": "ripgrep", "version": "16.0.0",
                "arch": "x86_64", "expectedClass": "autonomous",
                "meta": {"autonomy": "static:autonomous"},
                "outPath": "/data/data/com.termux/files/usr/nix/store/aaa-termux-s2-ripgrep-16.0.0-x86_64",
            }},
        }
        self.s2_json.write_text(json.dumps(s2))
        self.scripts = {
            "s2-build.py": "a" * 64,
            "s2-adapt-v2.py": self.pub["candidateAdapterSha256"],
            "classify-autonomy.py": "c" * 64,
        }
        rep = {
            "schema": 1, "mode": "verify-s2", "arch": "x86_64",
            "attr": "s2-ripgrep", "origin": "ripgrep",
            "version": "16.0.0",
            "outPath": s2["packages"]["s2-ripgrep"]["outPath"],
            "drvPath": "/data/data/com.termux/files/usr/nix/store/bbb.drv",
            "narHash": "sha256:" + "1" * 52,
            "recipeHash": "2" * 64, "transformHash": "3" * 64,
            "scriptSha256": self.scripts, "hostTools": {},
            "bindingMatches": False, "bindingMismatches": ["sin binding"],
            "class": "autonomous",
        }
        (self.reports / "s2-ripgrep.json").write_text(json.dumps(rep))

    def build(self):
        return bind_mod.build_document(
            reports_dir=self.reports, s2_packages_json=self.s2_json,
            repo_root=ROOT, arch="x86_64", commit="a" * 40,
            run_id="123", date="2026-01-01T00:00:00Z")

    def test_build_y_verify_bindings_privados(self):
        doc = self.build()
        self.assertTrue(doc["privateOnly"])
        self.assertFalse(doc["published"])
        self.assertTrue(doc["notStable"])
        self.assertFalse(doc["stableRelease"])
        self.assertFalse(doc["publicBindingsModified"])
        self.assertEqual(doc["adapterVersion"], 2)
        self.assertEqual(doc["publicAdapterV1Sha256"],
                         bind_mod.PUBLIC_ADAPTER_V1_SHA256)
        binding = doc["packages"]["s2-ripgrep"]["binding"]
        self.assertEqual(set(binding), set(bind_mod.BINDING_KEYS))
        self.assertEqual(binding["scripts"]["s2-adapt-v2.py"],
                         doc["candidateAdapterSha256"])
        self.assertNotIn("s2-adapt.py", binding["scripts"])
        path = self.tmp / "bindings.json"
        path.write_text(json.dumps(doc))
        info = bind_mod.verify_document(
            json.loads(path.read_text()), repo_root=ROOT,
            reports_dir=self.reports, arch="x86_64", commit="a" * 40)
        self.assertEqual(info["packages"], 1)

    def test_rechaza_flags_publicos_y_manipulacion(self):
        doc = self.build()
        for field, bad in (("privateOnly", False), ("published", True),
                           ("notStable", False), ("stableRelease", True),
                           ("publicBindingsModified", True),
                           ("adapterVersion", 1),
                           ("publicRecipeSha256", "0" * 64)):
            tampered = copy.deepcopy(doc)
            tampered[field] = bad
            with self.assertRaises(bind_mod.BindingsError, msg=field):
                bind_mod.verify_document(tampered, repo_root=ROOT)
        tampered = copy.deepcopy(doc)
        tampered["packages"]["s2-ripgrep"]["binding"]["narHash"] = (
            "sha256:" + "9" * 52)
        with self.assertRaises(bind_mod.BindingsError):
            bind_mod.verify_document(tampered, repo_root=ROOT,
                                     reports_dir=self.reports)
        tampered = copy.deepcopy(doc)
        tampered["packages"]["s2-ripgrep"]["binding"]["scripts"] = {
            "s2-adapt.py": self.pub["publicAdapterV1Sha256"]}
        with self.assertRaises(bind_mod.BindingsError):
            bind_mod.verify_document(tampered, repo_root=ROOT)

    def test_script_publico_cambiado_rompe_estado_publico(self):
        repo = self.tmp / "repo"
        (repo / "scripts").mkdir(parents=True)
        (repo / "s2").mkdir()
        shutil.copy(ROOT / "scripts" / "s2-adapt.py", repo / "scripts")
        shutil.copy(ADAPTER_V2, repo / "scripts")
        shutil.copy(RECIPE, repo / "s2" / "packages.json")
        (repo / "scripts" / "s2-adapt.py").write_text("# cambiado\n")
        with self.assertRaises(bind_mod.BindingsError):
            bind_mod.public_state(repo)

    def test_firma_opcionyx_y_verificador_cli(self):
        doc = self.build()
        path = self.tmp / "bindings.json"
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        key = self.tmp / "key.pem"
        pub = self.tmp / "pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519",
                        "-out", str(key)], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout",
                        "-out", str(pub)], check=True, capture_output=True)
        subprocess.run(["bash", str(SIGN), str(key), str(path)], check=True,
                       capture_output=True)
        proc = subprocess.run(
            [sys.executable, str(BINDINGS), "verify",
             "--bindings", str(path), "--sig", str(path) + ".sig",
             "--pubkey", str(pub), "--repo-root", str(ROOT),
             "--reports-dir", str(self.reports), "--arch", "x86_64",
             "--commit", "a" * 40],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Firma inválida falla cerrado.
        path.write_text(path.read_text().replace("123", "124", 1))
        proc = subprocess.run(
            [sys.executable, str(BINDINGS), "verify",
             "--bindings", str(path), "--sig", str(path) + ".sig",
             "--pubkey", str(pub), "--repo-root", str(ROOT)],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)

    def test_workflow_y_verify_exigen_adaptador_v2_sin_publicar(self):
        wf = (ROOT / ".github" / "workflows" / "s2-candidate-v2.yml").read_text() \
            if (ROOT / ".github" / "workflows" / "s2-candidate-v2.yml").is_file() \
            else ""
        self.assertIn("--candidate-adapter-v2", wf)
        self.assertIn("--require-adapter-version 2", wf)
        self.assertIn("s2-candidate-v2-bindings.py", wf)
        self.assertIn("nix-store --export", wf)
        self.assertIn("s2-candidate-v2-nars-${{ matrix.arch }}", wf)
        self.assertNotIn("publish-s2.sh", wf)
        self.assertNotIn("gh release", wf)
        self.assertNotIn("TERMUX_CACHE_SECRET_KEY", wf)
        verify_text = (ROOT / "scripts" / "s2-verify.py").read_text()
        self.assertIn("--require-adapter-version", verify_text)
        self.assertIn("candidato v2 sin s2-adapt-v2.py", verify_text)


if __name__ == "__main__":
    unittest.main()
