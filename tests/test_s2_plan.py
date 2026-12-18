#!/usr/bin/env python3
"""Tests del planificador determinista S2 (scripts/s2-plan.py).

No compila ni ejecuta payloads: usa catálogo/catálogo convertido/receta/
autonomía sintéticos en tempdir y comprueba derivación de dependencias,
lotes, determinismo, fail-closed y consistencia JSON/TSV.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "s2-plan.py"
PREFIX = "/data/data/com.termux/files/usr"

_spec = importlib.util.spec_from_file_location(
    "s2_package_for_plan", ROOT / "scripts" / "s2-package.py")
s2_pkg_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s2_pkg_mod)

CATALOG_PACKAGES = {
    "libiconv": ("1.19.1", []),
    "pcre2": ("10.50", ["libiconv"]),
    "ripgrep": ("16.0.0", ["pcre2"]),
    "curl": ("8.24.0-1", ["libiconv", "openssl"]),
    "openssl": ("3.5.0", []),
    "jq": ("1.8.2", ["oniguruma"]),
    "oniguruma": ("6.9.9", []),
    "zstd": ("1.6.0", ["libc++"]),  # libc++ ausente del catálogo: se filtra
}


class S2PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.catalog = self.tmp / "catalog.tsv"
        rows = []
        for name, (version, _deps) in sorted(CATALOG_PACKAGES.items()):
            store = f"{PREFIX}/nix/store/" + "a" * 32 + f"-{name}-{version}"
            rows.append(f"{name}\t{version}\t{store}")
        self.catalog.write_text("\n".join(rows) + "\n", encoding="utf-8")

        self.packages = self.tmp / "packages.json"
        manifest = {}
        for name, (version, deps) in sorted(CATALOG_PACKAGES.items()):
            manifest[name] = {
                "pname": name,
                "version": version,
                "arch": "x86_64",
                "system": "x86_64-android",
                "url": f"https://example.invalid/{name}.deb",
                "sha256": "0" * 64,
                "depends": deps,
            }
        self.packages.write_text(json.dumps(manifest), encoding="utf-8")

        self.recipe = self.tmp / "recipe.json"
        self.recipe.write_text(json.dumps({
            "schema": 1,
            "hostTools": {
                "patchelf": {
                    "version": "0.19.3",
                    "artifactUrl": "https://example.invalid/patchelf.tar.gz",
                    "artifactSha256": "1" * 64,
                    "binarySha256": "2" * 64,
                    "path": f"{PREFIX}/host-tools/patchelf",
                },
            },
            "packages": {
                "ripgrep": {"attr": "s2-ripgrep", "origin": "ripgrep"},
                "zlib": {"attr": "s2-zlib", "origin": "zlib"},
            },
        }), encoding="utf-8")

    def run_plan(self, *args, catalog=None, packages=None, recipe=None):
        cmd = [
            sys.executable, str(SCRIPT),
            "--catalog-tsv", str(catalog or self.catalog),
            "--packages-json", str(packages or self.packages),
            "--recipe", str(recipe or self.recipe),
            *args,
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    def write_candidates(self, name, data):
        path = self.tmp / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def write_autonomy(self, name, packages, arch="x86_64", omitted=None):
        path = self.tmp / name
        path.write_text(json.dumps({
            "schema": 1,
            "mode": "catalog",
            "arch": arch,
            "packages": packages,
            "omitted": omitted or {},
        }), encoding="utf-8")
        return path

    def test_closure_compartidas_lotes_y_determinismo(self):
        candidates = self.write_candidates("cands.json", {
            "schema": 1,
            "candidates": ["ripgrep", "curl", "jq", "zstd", "pcre2",
                           "libiconv"],
        })
        out1 = self.tmp / "plan1.json"
        tsv1 = self.tmp / "plan1.tsv"
        p1 = self.run_plan(
            "--candidates", str(candidates), "--max-batch", "2",
            "--out", str(out1), "--out-tsv", str(tsv1))
        self.assertEqual(p1.returncode, 0, p1.stderr)
        self.assertEqual(out1.read_text(encoding="utf-8"), p1.stdout)
        doc = json.loads(p1.stdout)
        self.assertEqual(list(doc), sorted(doc))
        by_name = {c["name"]: c for c in doc["candidates"]}
        self.assertEqual(set(by_name),
                         {"ripgrep", "curl", "jq", "zstd", "pcre2",
                          "libiconv"})
        # Cierre transitivo real e intersección con el catálogo; las deps
        # ausentes no se descartan en silencio.
        self.assertEqual(by_name["ripgrep"]["closureDeps"],
                         ["libiconv", "pcre2"])
        self.assertEqual(by_name["curl"]["closureDeps"],
                         ["libiconv", "openssl"])
        self.assertEqual(by_name["pcre2"]["closureDeps"], ["libiconv"])
        self.assertEqual(by_name["zstd"]["closureDeps"], [])
        self.assertNotIn("libc++", by_name["zstd"]["closureDeps"])
        self.assertEqual(by_name["zstd"]["unresolvedDeps"], ["libc++"])
        self.assertEqual(by_name["ripgrep"]["unresolvedDeps"], [])
        self.assertEqual(doc["summary"]["unresolvedDeps"], 1)
        # Dependencias compartidas entre candidatos.
        self.assertIn("curl", by_name["ripgrep"]["sharedWith"])
        self.assertIn("pcre2", by_name["ripgrep"]["sharedWith"])
        self.assertIn("ripgrep", by_name["curl"]["sharedWith"])
        self.assertEqual(by_name["jq"]["sharedWith"], [])
        # Lotes deterministas de tamaño <= max-batch.
        self.assertTrue(all(len(b["candidates"]) <= 2
                            for b in doc["batches"]))
        self.assertEqual(doc["summary"]["batches"], 3)
        self.assertEqual(doc["maxBatch"], 2)
        flattened = [n for b in doc["batches"] for n in b["candidates"]]
        self.assertEqual(sorted(flattened), sorted(by_name))
        for idx, batch in enumerate(doc["batches"]):
            self.assertEqual(batch["batch"], idx)
            for name in batch["candidates"]:
                self.assertEqual(by_name[name]["batch"], idx)
        # Librería base antes que CLI/app (prioridad/lote menor).
        self.assertLess(by_name["pcre2"]["priority"],
                        by_name["jq"]["priority"])
        self.assertLessEqual(by_name["pcre2"]["batch"],
                             by_name["jq"]["batch"])
        # Dos ejecuciones seguidas idénticas byte a byte.
        out2 = self.tmp / "plan2.json"
        tsv2 = self.tmp / "plan2.tsv"
        p2 = self.run_plan(
            "--candidates", str(candidates), "--max-batch", "2",
            "--out", str(out2), "--out-tsv", str(tsv2))
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(p1.stdout, p2.stdout)
        self.assertEqual(out1.read_bytes(), out2.read_bytes())
        self.assertEqual(tsv1.read_bytes(), tsv2.read_bytes())

    def validate_fragments(self, doc):
        recipe_doc = json.loads(self.recipe.read_text(encoding="utf-8"))
        recipe_doc["packages"] = {
            cand["name"]: cand["recipeFragment"]
            for cand in doc["candidates"]
        }
        parsed = s2_pkg_mod.validate_recipe(recipe_doc)
        for cand in doc["candidates"]:
            entry = parsed["packages"][cand["name"]]
            self.assertFalse(entry["verified"])
            self.assertEqual(entry["class"], "")
            expected_origin = "" if cand["class"] == "unknown" else cand["class"]
            self.assertEqual(entry["originClass"], expected_origin)
            frag = cand["recipeFragment"]
            for forbidden in ("verified", "evidence", "binding"):
                self.assertNotIn(forbidden, frag)
            self.assertEqual(frag["class"], "")
            self.assertEqual(frag.get("originClass", ""), expected_origin)
        return parsed

    def test_sin_autonomia_unknown_fragmento_y_already_recipe(self):
        candidates = self.write_candidates("cands.csv", "ripgrep,zstd\n")
        before = self.recipe.read_bytes()
        proc = self.run_plan("--candidates-csv", "ripgrep,zstd")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["summary"]["by_class"], {"unknown": 2})
        by_name = {c["name"]: c for c in doc["candidates"]}
        self.assertEqual(by_name["ripgrep"]["class"], "unknown")
        self.assertEqual(by_name["zstd"]["class"], "unknown")
        self.assertTrue(by_name["ripgrep"]["alreadyRecipe"])
        self.assertFalse(by_name["zstd"]["alreadyRecipe"])
        self.assertTrue(by_name["ripgrep"]["reason"])
        for cand in doc["candidates"]:
            self.assertEqual(cand["transform"], {
                "rpathMode": "auto",
                "textMaps": [f"{PREFIX}=@OUT@"],
                "wraps": [],
            })
            self.assertEqual(cand["hostTools"], ["patchelf"])
            frag = cand["recipeFragment"]
            self.assertEqual(frag["hostTools"], ["patchelf"])
            self.assertEqual(frag["transform"], cand["transform"])
            self.assertEqual(frag["closureDeps"], cand["closureDeps"])
            self.assertEqual(frag["attr"], "s2-" + cand["name"])
            self.assertEqual(frag["origin"], cand["name"])
            # Clase S1 de origen desconocida no se inventa: vacía, no autonomous.
            self.assertEqual(frag["originClass"], "")
            self.assertEqual(frag["class"], "")
        self.validate_fragments(doc)
        # El planificador nunca escribe la receta.
        self.assertEqual(self.recipe.read_bytes(), before)

    def test_autonomia_da_clases_reales_y_unknown_sin_inventar(self):
        autonomy = self.write_autonomy("autonomy.json", {
            "ripgrep": {"class": "path-adaptable", "storePath": "x"},
            "zstd": {"class": "autonomous", "storePath": "y"},
        })
        proc = self.run_plan(
            "--candidates-csv", "ripgrep,zstd,jq",
            "--autonomy-json", str(autonomy))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        by_name = {c["name"]: c for c in doc["candidates"]}
        self.assertEqual(by_name["ripgrep"]["class"], "path-adaptable")
        self.assertEqual(by_name["zstd"]["class"], "autonomous")
        self.assertEqual(by_name["jq"]["class"], "unknown")
        # originClass = clase S1 medida; class = clase adaptada desconocida.
        self.assertEqual(by_name["ripgrep"]["recipeFragment"]["originClass"],
                         "path-adaptable")
        self.assertEqual(by_name["ripgrep"]["recipeFragment"]["class"], "")
        self.assertEqual(by_name["zstd"]["recipeFragment"]["originClass"],
                         "autonomous")
        self.assertEqual(by_name["jq"]["recipeFragment"]["originClass"], "")
        self.assertEqual(by_name["jq"]["recipeFragment"]["class"], "")
        self.validate_fragments(doc)
        self.assertEqual(doc["summary"]["by_class"], {
            "autonomous": 1, "path-adaptable": 1, "unknown": 1})

    def test_autonomia_nombres_desconocidos_o_clase_invalida_falla(self):
        unknown = self.write_autonomy("unknown.json", {
            "ghost": {"class": "autonomous"},
        })
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            "--autonomy-json", str(unknown))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("desconocido", proc.stderr)

        bad_class = self.write_autonomy("bad-class.json", {
            "ripgrep": {"class": "verified-s2"},
        })
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            "--autonomy-json", str(bad_class))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("clase inválida", proc.stderr)

        bad_omitted = self.write_autonomy(
            "bad-omitted.json", {}, omitted={"ghost": "x"})
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            "--autonomy-json", str(bad_omitted))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("desconocido", proc.stderr)

        other_arch = self.write_autonomy(
            "arm.json", {"ripgrep": {"class": "autonomous"}},
            arch="aarch64")
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            "--autonomy-json", str(other_arch))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("arch", proc.stderr)

        malformed = self.tmp / "malformed.json"
        malformed.write_text("{no-json", encoding="utf-8")
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            "--autonomy-json", str(malformed))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("JSON inválido", proc.stderr)

    def test_candidato_ausente_o_invalidos_fallan_cerrado(self):
        proc = self.run_plan("--candidates-csv", "ripgrep,no-existe")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ausente", proc.stderr)

        # Sin fuente de candidatos.
        proc = self.run_plan()
        self.assertEqual(proc.returncode, 2)
        # Ambos formatos a la vez.
        cands = self.write_candidates("c.json", ["ripgrep"])
        proc = self.run_plan(
            "--candidates", str(cands), "--candidates-csv", "ripgrep")
        self.assertEqual(proc.returncode, 2)
        # Duplicados.
        proc = self.run_plan("--candidates-csv", "ripgrep,ripgrep")
        self.assertEqual(proc.returncode, 2)
        # CSV con elemento vacío.
        proc = self.run_plan("--candidates-csv", "ripgrep,,zstd")
        self.assertEqual(proc.returncode, 2)
        # JSON de candidatos inválido.
        bad_cands = self.tmp / "bad.json"
        bad_cands.write_text("{bad", encoding="utf-8")
        proc = self.run_plan("--candidates", str(bad_cands))
        self.assertEqual(proc.returncode, 2)
        # TSV de candidatos con demasiadas columnas.
        bad_tsv = self.write_candidates(
            "bad.tsv", "ripgrep\tfamily\t1\textra\n")
        proc = self.run_plan("--candidates", str(bad_tsv))
        self.assertEqual(proc.returncode, 2)
        # TSV de catálogo inválido (faltan columnas).
        bad_catalog = self.tmp / "bad-catalog.tsv"
        bad_catalog.write_text("only-two\tcolumns\n", encoding="utf-8")
        proc = self.run_plan(
            "--candidates-csv", "ripgrep", catalog=bad_catalog)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("catalog.tsv", proc.stderr)
        # packages.json malformado o depends no lista.
        bad_packages = self.tmp / "bad-packages.json"
        bad_packages.write_text("{bad", encoding="utf-8")
        proc = self.run_plan(
            "--candidates-csv", "ripgrep", packages=bad_packages)
        self.assertEqual(proc.returncode, 2)
        bad_packages.write_text(json.dumps({
            "ripgrep": {"depends": "pcre2"},
        }), encoding="utf-8")
        proc = self.run_plan(
            "--candidates-csv", "ripgrep", packages=bad_packages)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("depends", proc.stderr)
        # Receta inexistente / max-batch inválido.
        proc = self.run_plan(
            "--candidates-csv", "ripgrep",
            recipe=self.tmp / "missing-recipe.json")
        self.assertEqual(proc.returncode, 2)
        proc = self.run_plan(
            "--candidates-csv", "ripgrep", "--max-batch", "0")
        self.assertEqual(proc.returncode, 2)

    def test_tsv_y_json_consistentes(self):
        cands = self.write_candidates("cands.json", {
            "candidates": [
                {"name": "ripgrep", "family": "core", "priority": 7},
                "curl",
                "pcre2",
                "zstd",
            ],
        })
        out = self.tmp / "plan.json"
        out_tsv = self.tmp / "plan.tsv"
        proc = self.run_plan(
            "--candidates", str(cands), "--max-batch", "2",
            "--out", str(out), "--out-tsv", str(out_tsv))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(out.read_text(encoding="utf-8"))
        lines = out_tsv.read_text(encoding="utf-8").splitlines()
        header = lines[0].split("\t")
        self.assertEqual(header, [
            "name", "version", "class", "family", "priority", "batch",
            "alreadyRecipe", "closureDeps", "unresolvedDeps", "sharedWith",
            "reason",
        ])
        self.assertEqual(len(lines) - 1, len(doc["candidates"]))

        def split_list(value):
            return value.split(",") if value else []

        for line, cand in zip(lines[1:], doc["candidates"]):
            fields = line.split("\t")
            self.assertEqual(len(fields), len(header))
            row = dict(zip(header, fields))
            self.assertEqual(row["name"], cand["name"])
            self.assertEqual(row["version"], cand["version"])
            self.assertEqual(row["class"], cand["class"])
            self.assertEqual(row["family"], cand["family"])
            self.assertEqual(row["priority"], str(cand["priority"]))
            self.assertEqual(row["batch"], str(cand["batch"]))
            self.assertEqual(row["alreadyRecipe"],
                             "true" if cand["alreadyRecipe"] else "false")
            self.assertEqual(split_list(row["closureDeps"]),
                             cand["closureDeps"])
            self.assertEqual(split_list(row["unresolvedDeps"]),
                             cand["unresolvedDeps"])
            self.assertEqual(split_list(row["sharedWith"]), cand["sharedWith"])
            self.assertEqual(row["reason"], cand["reason"])
        by_tsv = {line.split("\t")[0]: line.split("\t")
                  for line in lines[1:]}
        self.assertEqual(
            by_tsv["zstd"][header.index("unresolvedDeps")], "libc++")
        # Metadatos explícitos de familia/prioridad respetados y ordenados.
        by_name = {c["name"]: c for c in doc["candidates"]}
        self.assertEqual(by_name["ripgrep"]["family"], "core")
        self.assertEqual(by_name["ripgrep"]["priority"], 7)
        order = [c["name"] for c in doc["candidates"]]
        self.assertLess(order.index("ripgrep"), order.index("curl"))

    def test_candidatos_tsv_con_cabecera_y_metadatos(self):
        path = self.tmp / "cands.tsv"
        path.write_text(
            "name\tfamily\tpriority\n"
            "jq\tlibrary\t1\n"
            "pcre2\tcompression\t5\n",
            encoding="utf-8",
        )
        proc = self.run_plan("--candidates", str(path))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual([c["name"] for c in doc["candidates"]],
                         ["jq", "pcre2"])
        self.assertEqual(doc["candidates"][0]["family"], "library")
        self.assertEqual(doc["candidates"][0]["priority"], 1)
        self.assertEqual(doc["candidates"][1]["priority"], 5)

    def test_canaries_dry_list_usa_catalogo_local_y_candidatos(self):
        script = ROOT / "ci" / "s2-canaries.sh"
        proc = subprocess.run(
            ["bash", str(script), "--catalog-tsv", str(self.catalog),
             "--candidates-csv", "ripgrep,zstd,missing", "--dry-list"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("present\tripgrep\t", proc.stdout)
        self.assertIn("present\tzstd\t", proc.stdout)
        self.assertIn("missing\tmissing\t-", proc.stdout)
        # Sin --candidates se conserva la lista por defecto.
        proc_default = subprocess.run(
            ["bash", str(script), "--catalog-tsv", str(self.catalog),
             "--dry-list"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc_default.returncode, 0, proc_default.stderr)
        self.assertIn("present\tripgrep\t", proc_default.stdout)
        self.assertIn("missing\thello\t-", proc_default.stdout)
        self.assertIn("missing\tnano\t-", proc_default.stdout)

    def test_canaries_dry_list_default_incluye_lote_m20_sin_duplicados(self):
        script = ROOT / "ci" / "s2-canaries.sh"
        catalog = self.tmp / "m20-catalog.tsv"
        catalog.write_text(
            f"zstd\t1.6.0\t{PREFIX}/nix/store/{'a' * 32}-zstd\n"
            f"liblzma\t5.8.5\t{PREFIX}/nix/store/{'b' * 32}-liblzma\n"
            f"pcre2\t10.50\t{PREFIX}/nix/store/{'c' * 32}-pcre2\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            ["bash", str(script), "--catalog-tsv", str(catalog),
             "--dry-list"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        names = []
        statuses = {}
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            self.assertGreaterEqual(len(parts), 3)
            statuses[parts[1]] = parts[0]
            names.append(parts[1])
        # Sin duplicados en la lista por defecto.
        self.assertEqual(len(names), len(set(names)))
        # Los 13 canarios base siguen presentes.
        for pkg in ("hello", "ripgrep", "jq", "nano", "curl", "git",
                    "neovim", "python", "libiconv", "zlib", "openssl",
                    "coreutils", "bash"):
            self.assertIn(pkg, names)
        # Lote pequeño M20 de compresión/utilidades incluido en el default.
        for pkg in ("zstd", "liblzma", "xz-utils", "pcre2", "gzip",
                    "bzip2"):
            self.assertIn(pkg, names)
        self.assertEqual(statuses["zstd"], "present")
        self.assertEqual(statuses["liblzma"], "present")
        self.assertEqual(statuses["pcre2"], "present")
        self.assertIn("present\tzstd\t", proc.stdout)
        self.assertIn("present\tliblzma\t", proc.stdout)
        self.assertIn("present\tpcre2\t", proc.stdout)

    def test_canaries_rechaza_opciones_vacias_y_ficheros_invalidos(self):
        script = ROOT / "ci" / "s2-canaries.sh"
        bad_json = self.tmp / "bad-candidates.json"
        bad_json.write_text("{no-json", encoding="utf-8")
        cases = [
            ["--candidates-csv", ""],
            ["--candidates", ""],
            ["--catalog-tsv", ""],
            ["--candidates", str(self.tmp / "no-existe.json")],
            ["--catalog-tsv", str(self.tmp / "no-existe.tsv")],
            ["--candidates", str(bad_json)],
            ["--candidates-csv", "ripgrep,,zstd"],
        ]
        for args in cases:
            proc = subprocess.run(
                ["bash", str(script), *args, "--dry-list"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 2,
                             (args, proc.returncode, proc.stderr))
            self.assertTrue(proc.stderr.strip(), args)
            self.assertNotIn("present\t", proc.stdout, args)


if __name__ == "__main__":
    unittest.main()
