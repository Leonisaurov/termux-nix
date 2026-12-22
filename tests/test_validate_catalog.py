#!/usr/bin/env python3
"""Tests del validador incremental del catálogo publicado (M20 §3).

Fixtures 100% deterministas y offline: no usan red, Nix ni builds.
Cubren todos los niveles (published/installable/executable/functional/
autonomous-verified/incompatible/partial), contradicciones fail-closed,
filtros incrementales (--only/--family/--changed-from), known-issues
(octomap-static), ausencias, índice tar.gz/assets y determinismo byte a byte.
"""
import hashlib
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate-catalog.py"
CANARIES = ROOT / "catalog" / "canaries.json"
KNOWN_ISSUES = ROOT / "catalog" / "known-issues.json"
S2_RECIPE = ROOT / "s2" / "packages.json"
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"
ARCH = "x86_64"


def nix32_hash(seed: str, length: int = 52) -> str:
    digest = hashlib.sha256(seed.encode()).hexdigest()
    raw = bytes.fromhex(digest) * 4
    return "".join(NIX32[b % len(NIX32)] for b in raw)[:length]


def nar_hash(seed: str) -> str:
    return "sha256:" + nix32_hash("nar:" + seed)


def store_path(name: str, version: str = "1.0", arch: str = ARCH,
               seed: str | None = None) -> str:
    h = nix32_hash(seed or f"{name}-{version}-{arch}", 32)
    return (f"/data/data/com.termux/files/usr/nix/store/"
            f"{h}-termux-{name}-{version}-{arch}")


def s2_binding(name: str, version: str = "1.0", arch: str = ARCH,
               attr: str | None = None, seed: str | None = None,
               host_tool: dict | None = None) -> dict:
    attr = attr or f"s2-{name}"
    tool = host_tool or {
        "version": "0.19.3",
        "artifactUrl": "https://example.invalid/patchelf-0.19.3.tgz",
        "artifactSha256": "d" * 64,
        "binarySha256": "e" * 64,
        "path": "/data/data/com.termux/files/usr/host-tools/patchelf-0.19.3/bin/patchelf",
    }
    return {
        "outPath": store_path(attr, version, arch, seed=seed),
        "narHash": nar_hash(seed or f"{attr}-{version}-{arch}"),
        "arch": arch,
        "version": version,
        "recipeHash": "a" * 64,
        "transformHash": "b" * 64,
        "scripts": {
            "s2-build.py": "1" * 64,
            "s2-adapt.py": "2" * 64,
            "classify-autonomy.py": "3" * 64,
        },
        "tools": {"patchelf": tool},
    }


def recipe_binding(spec: dict, arch: str = ARCH):
    if "bindings" in spec:
        return (spec.get("bindings") or {}).get(arch)
    return spec.get("binding")


def s2_recipe_doc(name: str, version: str = "1.0", arch: str = ARCH,
                  binding: dict | None = None, **overrides) -> dict:
    binding = binding if binding is not None else s2_binding(name, version, arch)
    host_tool_names = (sorted(binding.get("tools", {}))
                       if isinstance(binding, dict)
                       and isinstance(binding.get("tools"), dict) else [])
    spec = {
        "attr": f"s2-{name}",
        "origin": name,
        "hostTools": host_tool_names,
        "verified": True,
        "verifiedArches": [arch],
        "evidence": "fixture P1 publicada",
        "run": "200",
        "review": "revisión crítica fixture",
        "binding": binding,
    }
    spec.update(overrides)
    host_tools = {}
    if isinstance(binding, dict) and isinstance(binding.get("tools"), dict):
        if "patchelf" in binding["tools"]:
            host_tools["patchelf"] = binding["tools"]["patchelf"]
    return {
        "schema": 1,
        "hostTools": host_tools,
        "packages": {name: spec},
    }


class Fixture:
    def __init__(self, root: Path):
        self.root = root
        self.index_dir = root / "index"
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint = root / "checkpoint.tsv"
        self.assets = root / "assets.txt"
        self.rows: list[str] = []
        self.paths: dict[str, str] = {}
        self.assets_set: set[str] = set()

    def add(self, name: str, version: str = "1.0", deps=(),
            legacy: bool = False, publish: bool = True,
            narhash: str | None = None, asset: bool = True,
            output_path: str | None = None) -> str:
        path = output_path or store_path(name, version, ARCH)
        self.paths[name] = path
        if legacy:
            self.rows.append(f"{name}\t{path}\t{ARCH}")
        else:
            dep_paths = [self.paths[d] for d in deps]
            sha = hashlib.sha256(name.encode()).hexdigest()
            self.rows.append("\t".join([
                name, path, ARCH, version, sha, "rev1",
                " ".join(dep_paths)]))
        if publish:
            self.add_narinfo(path, narhash or nar_hash(name))
        if asset:
            self.assets_set.add(self._asset_name(path))
        return path

    @staticmethod
    def _asset_name(path: str) -> str:
        return path.rsplit("/", 1)[-1].split("-", 1)[0] + ".nar.xz"

    def add_narinfo(self, path: str, nhash: str) -> None:
        h = path.rsplit("/", 1)[-1].split("-", 1)[0]
        url = f"https://example.invalid/cache/{ARCH}/{h}.nar.xz"
        text = "\n".join([
            f"StorePath: {path}",
            f"URL: {url}",
            "Compression: xz",
            f"NarHash: {nhash}",
            "NarSize: 1",
            "FileHash: sha256:" + nix32_hash("file:" + h),
            "FileSize: 1",
            "",
        ])
        (self.index_dir / f"{h}.narinfo").write_text(text)

    def publish_s2(self, binding: dict) -> None:
        self.add_narinfo(binding["outPath"], binding["narHash"])

    def write(self) -> None:
        self.checkpoint.write_text("\n".join(self.rows) + "\n")
        self.assets.write_text(
            "".join(a + "\n" for a in sorted(self.assets_set)))

    def make_tar_gz(self, target: Path) -> Path:
        with tarfile.open(target, "w:gz") as tf:
            for f in sorted(self.index_dir.glob("*.narinfo")):
                tf.add(f, arcname=f.name)
        return target

    def write_json(self, name: str, doc: dict) -> Path:
        path = self.root / name
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        return path


class ValidateCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.fx = Fixture(self.dir)

    def run_validator(self, *extra, expect=0, index=None, use_assets=False):
        cmd = ["python3", str(SCRIPT),
               "--arch", ARCH,
               "--checkpoint", str(self.fx.checkpoint),
               "--index", str(index or self.fx.index_dir)]
        if use_assets:
            cmd += ["--assets", str(self.fx.assets)]
        cmd += [str(x) for x in extra]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, expect,
                         msg=f"cmd={cmd}\nstdout={proc.stdout}\nstderr={proc.stderr}")
        if proc.stdout.strip():
            return json.loads(proc.stdout)
        return None

    def evidence_file(self, entries: dict, name: str = "evidence.json",
                      arch: str = ARCH) -> Path:
        return self.fx.write_json(name, {
            "schema": 1, "id": name, "arch": arch, "entries": entries,
        })

    # --- Niveles y capas ---

    def test_todos_los_niveles_en_capas_separadas(self):
        fx = self.fx
        fx.add("pub", legacy=True)
        fx.add("inst")
        fx.add("execp")
        fx.add("funcp")
        fx.add("s2pkg", version="1.0")
        fx.add("libdep", version="2.0.1")
        fx.add("inc")
        fx.add("part")
        fx.write()

        ev = self.evidence_file({
            "execp": {"executable": {
                "status": "pass", "run": "101", "date": "2026-12-18",
                "evidence": "fixture ejecución"}},
            "funcp": {
                "executable": {
                    "status": "pass", "run": "102", "date": "2026-12-18",
                    "evidence": "fixture ejecución"},
                "functional": {
                    "status": "pass", "run": "103", "date": "2026-12-18",
                    "evidence": "fixture funcional"},
            },
        })
        s2pkg_binding = s2_binding("s2pkg", version="1.0")
        fx.publish_s2(s2pkg_binding)
        recipe = fx.write_json(
            "s2.json", s2_recipe_doc("s2pkg", binding=s2pkg_binding))
        issues = fx.write_json("issues.json", {
            "schema": 1,
            "issues": {
                "inc": {
                    "kind": "incompatible",
                    "reason": "libdep (= 1.0.1) insatisfecha vs 2.0.1",
                    "evidence": "fixture",
                    "affects": ["installable"],
                    "constraint": {
                        "dependency": "libdep", "op": "=",
                        "required": "1.0.1", "available": "2.0.1"},
                },
                "part": {
                    "kind": "partial",
                    "reason": "solo parte del flujo validada",
                    "evidence": "fixture",
                },
            },
        })
        canaries = fx.write_json("canaries.json", {
            "schema": 1,
            "families": {
                "cli": {"canaries": ["pub", "inst", "execp"]},
                "lenguajes": {"canaries": ["funcp", "s2pkg"]},
                "extras": {"canaries": ["inc", "part"]},
            },
            "s2_canaries": ["s2pkg"],
        })

        rep = self.run_validator(
            "--evidence", ev, "--s2-recipe", recipe,
            "--known-issues", issues, "--canaries", canaries,
            expect=0)

        p = rep["packages"]
        self.assertEqual([n for n, r in p.items() if r["state"] != ""],
                         sorted(p))
        self.assertEqual(p["pub"]["state"], "published")
        self.assertTrue(p["pub"]["layers"]["published"]["ok"])
        self.assertFalse(p["pub"]["layers"]["installable"]["ok"])
        self.assertIn("legacy", p["pub"]["layers"]["installable"]["reason"])

        self.assertEqual(p["inst"]["state"], "installable")
        self.assertTrue(p["inst"]["layers"]["installable"]["ok"])

        self.assertEqual(p["execp"]["state"], "executable")
        self.assertTrue(p["execp"]["layers"]["executable"]["ok"])
        self.assertFalse(p["execp"]["layers"]["functional"]["ok"])
        self.assertIn("101", p["execp"]["layers"]["executable"]["reason"])

        self.assertEqual(p["funcp"]["state"], "functional")
        self.assertTrue(p["funcp"]["layers"]["functional"]["ok"])

        self.assertEqual(p["s2pkg"]["state"], "autonomous-verified")
        self.assertTrue(p["s2pkg"]["layers"]["autonomous_verified"]["ok"])
        self.assertIn("binding S2 publicado y atado al checkpoint", p["s2pkg"]["layers"]["autonomous_verified"]["reason"])

        self.assertEqual(p["inc"]["state"], "incompatible")
        self.assertTrue(p["inc"]["layers"]["published"]["ok"])
        self.assertFalse(p["inc"]["layers"]["installable"]["ok"])
        self.assertEqual(p["inc"]["known_issue"]["kind"], "incompatible")
        self.assertIn("libdep (= 1.0.1) insatisfecha",
                      p["inc"]["layers"]["installable"]["reason"])
        self.assertTrue(any("constraint:libdep (= 1.0.1) no satisfecho por 2.0.1" == e
                            for e in p["inc"]["layers"]["installable"]["evidence"]))

        self.assertEqual(p["part"]["state"], "partial")
        self.assertEqual(p["part"]["known_issue"]["kind"], "partial")

        self.assertEqual(rep["schema"], 1)
        self.assertEqual(rep["filters"]["only"], [])
        self.assertEqual(rep["summary"]["selected"], 8)
        self.assertEqual(rep["summary"]["by_state"]["published"], 1)
        self.assertEqual(rep["summary"]["by_state"]["installable"], 2)  # inst+libdep
        self.assertEqual(rep["summary"]["by_state"]["executable"], 1)
        self.assertEqual(rep["summary"]["by_state"]["functional"], 1)
        self.assertEqual(rep["summary"]["by_state"]["autonomous-verified"], 1)
        self.assertEqual(rep["summary"]["by_state"]["incompatible"], 1)
        self.assertEqual(rep["summary"]["by_state"]["partial"], 1)
        self.assertTrue(rep["summary"]["ok"])
        self.assertEqual(rep["summary"]["by_family"]["cli"]["selected"], 3)
        self.assertEqual(rep["summary"]["by_family"]["lenguajes"]["by_state"]["functional"], 1)
        self.assertEqual(rep["summary"]["by_family"]["extras"]["by_state"]["incompatible"], 1)

    # --- Contradicciones fail-closed ---

    def test_verified_s2_sin_binding_valido_es_contradiccion(self):
        self.fx.add("pkg")
        self.fx.write()
        recipe = self.fx.write_json("s2.json", s2_recipe_doc(
            "pkg", binding={}))
        rep = self.run_validator("--s2-recipe", recipe, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertFalse(rec["layers"]["autonomous_verified"]["ok"])
        self.assertTrue(any("verified-s2-binding-invalido" in c
                            for c in rec["contradictions"]))
        self.assertFalse(rep["summary"]["ok"])

    def test_bindings_multiarch_selecciona_la_arch_y_rechaza_coexistencia(self):
        self.fx.add("pkg")
        binding_x = s2_binding("pkg", arch="x86_64")
        binding_a = s2_binding("pkg", arch="aarch64")
        self.fx.add_narinfo(binding_x["outPath"], binding_x["narHash"])
        self.fx.write()
        doc = s2_recipe_doc("pkg", binding=binding_x)
        spec = doc["packages"]["pkg"]
        spec.pop("binding")
        spec["bindings"] = {"x86_64": binding_x, "aarch64": binding_a}
        spec["verifiedArches"] = ["x86_64", "aarch64"]
        recipe = self.fx.write_json("s2.json", doc)
        rep = self.run_validator("--s2-recipe", recipe)
        rec = rep["packages"]["pkg"]
        self.assertTrue(rec["layers"]["autonomous_verified"]["ok"])
        # bindings sin la arch validada degrada (no acredita otra arch).
        doc2 = json.loads(json.dumps(doc))
        doc2["packages"]["pkg"]["bindings"] = {"aarch64": binding_a}
        recipe2 = self.fx.write_json("s2b.json", doc2)
        rep2 = self.run_validator("--s2-recipe", recipe2, expect=1)
        rec2 = rep2["packages"]["pkg"]
        self.assertFalse(rec2["layers"]["autonomous_verified"]["ok"])
        self.assertTrue(any("bindings sin entrada" in r for r in
                            rec2["contradictions"] +
                            [rec2["layers"]["autonomous_verified"]["reason"]]))
        # binding y bindings coexistiendo es contradicción.
        doc3 = json.loads(json.dumps(doc))
        doc3["packages"]["pkg"]["binding"] = binding_x
        recipe3 = self.fx.write_json("s2c.json", doc3)
        rep3 = self.run_validator("--s2-recipe", recipe3, expect=1)
        self.assertTrue(any("binding-y-bindings" in c for c in
                            rep3["packages"]["pkg"]["contradictions"]))

    def test_binding_s2_con_arch_o_narhash_incorrecto(self):
        self.fx.add("pkg")
        self.fx.write()
        binding = s2_binding("pkg")
        self.fx.add_narinfo(binding["outPath"], binding["narHash"])
        binding["arch"] = "aarch64"
        recipe = self.fx.write_json("s2.json", s2_recipe_doc(
            "pkg", binding=binding))
        rep = self.run_validator("--s2-recipe", recipe, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any("binding.arch" in c
                            for c in rec["contradictions"]))

    def test_narhash_s2_no_coincide_con_indice(self):
        self.fx.add("pkg")
        self.fx.add_narinfo(s2_binding("pkg")["outPath"],
                            nar_hash("otro-nar"))
        self.fx.write()
        recipe = self.fx.write_json("s2.json", s2_recipe_doc("pkg"))
        rep = self.run_validator("--s2-recipe", recipe, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any(
            "narhash-no-coincide-con-indice" in c
            for c in rec["contradictions"]))

    def test_evidencia_ejecutable_sin_cierre_instalable(self):
        self.fx.add("legacy", legacy=True)
        self.fx.write()
        ev = self.evidence_file({
            "legacy": {"executable": {
                "status": "pass", "run": "50", "date": "2026-12-18",
                "evidence": "ejecutado en fixture"}},
        })
        rep = self.run_validator("--evidence", ev, expect=1)
        rec = rep["packages"]["legacy"]
        self.assertEqual(rec["state"], "invalid")
        self.assertFalse(rec["layers"]["executable"]["ok"])
        self.assertTrue(any(
            c.startswith("evidencia-executable-sin-cierre-instalable")
            for c in rec["contradictions"]))

    def test_incompatible_y_verificado_a_la_vez(self):
        self.fx.add("pkg")
        binding = s2_binding("pkg")
        self.fx.publish_s2(binding)
        self.fx.write()
        recipe = self.fx.write_json(
            "s2.json", s2_recipe_doc("pkg", binding=binding))
        issues = self.fx.write_json("issues.json", {
            "schema": 1,
            "issues": {"pkg": {
                "kind": "incompatible",
                "reason": "declarado incompatible",
                "evidence": "fixture",
                "affects": ["installable"],
            }},
        })
        rep = self.run_validator(
            "--s2-recipe", recipe, "--known-issues", issues, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any(
            c.startswith("known-issue-incompatible-vs-autonomous-verified")
            for c in rec["contradictions"]))
        self.assertFalse(rep["summary"]["ok"])

    def test_funcional_sin_evidencia_ejecutable(self):
        self.fx.add("pkg")
        self.fx.write()
        ev = self.evidence_file({
            "pkg": {"functional": {
                "status": "pass", "run": "77", "date": "2026-12-18",
                "evidence": "funcional sin ejecutable"}},
        })
        rep = self.run_validator("--evidence", ev, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertFalse(rec["layers"]["functional"]["ok"])
        self.assertTrue(any(
            c.startswith("evidencia-functional-sin-ejecutable")
            for c in rec["contradictions"]))

    def test_evidencia_incompleta_y_conflictiva(self):
        self.fx.add("pkg")
        self.fx.write()
        ev = self.evidence_file({
            "pkg": {"executable": [
                {"status": "pass", "run": "1", "date": "2026-12-18",
                 "evidence": "pass"},
                {"status": "fail", "run": "2", "date": "2026-12-18"},
            ]},
        })
        rep = self.run_validator("--evidence", ev, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertEqual(rec["state"], "invalid")
        self.assertIn("evidencia-conflictiva:executable:pkg",
                      rec["contradictions"])

        ev2 = self.evidence_file({
            "pkg": {"executable": {
                "status": "pass", "run": "1", "date": "2026-12-18"}},
        }, name="evidence2.json")
        rep2 = self.run_validator("--evidence", ev2, expect=1)
        rec2 = rep2["packages"]["pkg"]
        self.assertFalse(rec2["layers"]["executable"]["ok"])
        self.assertTrue(any("evidencia-incompleta:executable" in e
                            for e in rec2["errors"]))

    def test_evidencia_de_otra_arquitectura_se_ignora(self):
        self.fx.add("pkg")
        self.fx.write()
        ev = self.evidence_file({
            "pkg": {
                "executable": {
                    "status": "pass", "run": "9", "date": "2026-12-18",
                    "evidence": "otra arch"},
                "functional": {
                    "status": "pass", "run": "9", "date": "2026-12-18",
                    "evidence": "otra arch"},
            },
        })
        ev.write_text(json.dumps({
            "schema": 1, "id": "aarch64.json", "arch": "aarch64",
            "entries": json.loads(ev.read_text())["entries"],
        }))
        rep = self.run_validator("--evidence", ev, expect=0)
        self.assertEqual(rep["packages"]["pkg"]["state"], "installable")

    # --- Filtros incrementales ---

    def test_filtros_only_y_family_aislan_errores(self):
        fx = self.fx
        fx.add("jq")
        fx.add("nano")
        fx.add("broken", publish=False)
        fx.write()
        canaries = fx.write_json("canaries.json", {
            "schema": 1,
            "families": {
                "cli": {"canaries": ["jq"]},
                "editores": {"canaries": ["nano"]},
                "rotos": {"canaries": ["broken"]},
            },
            "s2_canaries": [],
        })
        full = self.run_validator("--canaries", canaries, expect=1)
        self.assertEqual(full["packages"]["broken"]["state"], "partial")
        self.assertTrue(any("narinfo-ausente" in e
                            for e in full["packages"]["broken"]["errors"]))

        only = self.run_validator(
            "--canaries", canaries, "--only", "jq", expect=0)
        self.assertEqual(list(only["packages"]), ["jq"])
        self.assertEqual(only["filters"]["only"], ["jq"])
        self.assertEqual(only["summary"]["selected"], 1)
        self.assertTrue(only["summary"]["ok"])

        fam = self.run_validator(
            "--canaries", canaries, "--family", "editores", expect=0)
        self.assertEqual(list(fam["packages"]), ["nano"])
        self.assertEqual(fam["filters"]["families"], ["editores"])
        self.assertEqual(fam["summary"]["by_family"]["editores"]["selected"], 1)

        two = self.run_validator(
            "--canaries", canaries, "--family", "cli,editores", expect=0)
        self.assertEqual(sorted(two["packages"]), ["jq", "nano"])

        # Intersección si se pasan ambos filtros.
        both = self.run_validator(
            "--canaries", canaries, "--family", "editores",
            "--only", "jq,nano", expect=0)
        self.assertEqual(list(both["packages"]), ["nano"])

        proc = subprocess.run(
            ["python3", str(SCRIPT), "--checkpoint", str(fx.checkpoint),
             "--index", str(fx.index_dir), "--arch", ARCH,
             "--canaries", str(canaries), "--family", "no-existe"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("desconocida", proc.stderr)

    def test_changed_from_tsv_y_desde_informe_json(self):
        fx = self.fx
        fx.add("jq")
        fx.add("nano")
        fx.write()
        old_jq = store_path("jq", "0.9", ARCH, seed="viejo")
        prev = self.dir / "prev.tsv"
        prev.write_text(
            f"jq\t{old_jq}\t{ARCH}\t0.9\tsha\trev1\t\n"
            + [l for l in fx.rows if l.startswith("nano\t")][0] + "\n")
        changed = self.run_validator(
            "--changed-from", prev, expect=0)
        self.assertEqual(list(changed["packages"]), ["jq"])
        self.assertEqual(changed["summary"]["selected"], 1)

        # Informe JSON previo: sin cambios en nano, cambia jq al añadir evidencia.
        report1 = self.dir / "report1.json"
        self.run_validator("--out", report1, expect=0)
        before = self.run_validator("--changed-from", report1, expect=0)
        self.assertEqual(before["packages"], {})
        self.assertEqual(before["summary"]["selected"], 0)
        self.assertTrue(before["summary"]["ok"])

        ev = self.evidence_file({
            "jq": {"executable": {
                "status": "pass", "run": "300", "date": "2026-12-18",
                "evidence": "fixture jq"}},
        }, name="jq-evidence.json")
        after_full = self.run_validator("--evidence", ev, expect=0)
        self.assertEqual(after_full["packages"]["jq"]["state"], "executable")
        after_changed = self.run_validator(
            "--evidence", ev, "--changed-from", report1, expect=0)
        self.assertEqual(list(after_changed["packages"]), ["jq"])
        self.assertEqual(after_changed["packages"]["jq"]["state"], "executable")

    # --- Known issues y ausencias ---

    def test_octomap_static_conocido_incompatible_no_invalida_resto(self):
        fx = self.fx
        fx.add("octomap", version="2.0.1")
        fx.add("octomap-static", version="1.10.1.1")
        fx.add("jq", version="1.8.2")
        fx.write()
        rep = self.run_validator("--known-issues", KNOWN_ISSUES, expect=0)
        p = rep["packages"]
        self.assertEqual(p["jq"]["state"], "installable")
        self.assertTrue(p["jq"]["layers"]["installable"]["ok"])
        om = p["octomap-static"]
        self.assertEqual(om["state"], "incompatible")
        self.assertTrue(om["layers"]["published"]["ok"])
        self.assertFalse(om["layers"]["installable"]["ok"])
        self.assertIn("octomap (= 1.10.1)", om["layers"]["installable"]["reason"])
        self.assertIn("2.0.1", om["layers"]["installable"]["reason"])
        self.assertEqual(om["known_issue"]["kind"], "incompatible")
        self.assertTrue(any("constraint:octomap (= 1.10.1) no satisfecho por 2.0.1" == e
                            for e in om["layers"]["installable"]["evidence"]))
        self.assertEqual(rep["summary"]["by_state"]["incompatible"], 1)

    def test_known_issue_que_ya_no_reproduce_falla_cerrado(self):
        fx = self.fx
        fx.add("octomap", version="1.10.1")
        fx.add("octomap-static", version="1.10.1.1")
        fx.write()
        rep = self.run_validator("--known-issues", KNOWN_ISSUES, expect=1)
        rec = rep["packages"]["octomap-static"]
        self.assertTrue(any("known-issue-no-reproducible" in e
                            for e in rec["errors"]))
        self.assertFalse(rec["known_issue"]["applied"])
        self.assertNotEqual(rec["state"], "incompatible")
        self.assertEqual(rec["state"], "installable")

    def test_ausencias_y_narinfo_ausente(self):
        fx = self.fx
        fx.add("jq")
        fx.write()
        canaries = fx.write_json("canaries.json", {
            "schema": 1,
            "families": {"cli": {"canaries": ["jq", "missing"]}},
            "s2_canaries": [],
        })
        rep = self.run_validator("--canaries", canaries, expect=1)
        self.assertEqual(rep["packages"]["missing"]["state"], "absent")
        self.assertTrue(any("ausente:missing" in e
                            for e in rep["packages"]["missing"]["errors"]))

        only_missing = self.run_validator(
            "--only", "otro-missing", expect=1)
        self.assertEqual(list(only_missing["packages"]), ["otro-missing"])
        self.assertEqual(only_missing["packages"]["otro-missing"]["state"], "absent")

        # Entrada en checkpoint sin narinfo -> no published, error fail-closed.
        fx2 = Fixture(self.dir / "fixture2")
        fx2.add("sininfo", publish=False)
        fx2.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx2.checkpoint),
               "--index", str(fx2.index_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        rec = data["packages"]["sininfo"]
        self.assertFalse(rec["layers"]["published"]["ok"])
        self.assertEqual(rec["state"], "partial")
        self.assertTrue(any("narinfo-ausente" in e for e in rec["errors"]))

    # --- Índice tar.gz, assets y dependencias ---

    def test_indice_tar_gz_assets_y_cierre_de_dependencias(self):
        fx = self.fx
        dep = fx.add("libdep", version="1.0")
        fx.add("app", version="1.0", deps=["libdep"])
        fx.write()
        tar = fx.make_tar_gz(self.dir / "index.tar.gz")

        rep = self.run_validator(
            index=tar, use_assets=True, expect=0)
        self.assertEqual(rep["packages"]["app"]["state"], "installable")
        self.assertTrue(rep["inputs"]["assets"] is not None)

        # Quitar el asset de libdep rompe el cierre de app (y published/dep).
        assets_wo_dep = self.dir / "assets-wo-dep.txt"
        asset_dep = Fixture._asset_name(dep)
        assets_wo_dep.write_text(
            "".join(a + "\n" for a in sorted(fx.assets_set - {asset_dep})))
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx.checkpoint), "--index", str(tar),
               "--assets", str(assets_wo_dep)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["packages"]["libdep"]["layers"]["published"]["ok"])
        self.assertFalse(data["packages"]["app"]["layers"]["installable"]["ok"])
        self.assertTrue(any("cierre-sin-assets" in e
                            for e in data["packages"]["app"]["errors"]))

        # Dependencia ausente del índice.
        fx2 = Fixture(self.dir / "fixture3")
        fx2.add("app2", deps=[])
        fx2.paths["ghost"] = store_path("ghost", "1.0")
        fx2.rows = [
            "\t".join(["app2", fx2.paths["app2"], ARCH, "1.0", "aa",
                       "rev1", fx2.paths["ghost"]])]
        fx2.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx2.checkpoint),
               "--index", str(fx2.index_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["packages"]["app2"]["layers"]["installable"]["ok"])
        self.assertTrue(any("cierre-incompleto:app2" in e
                            for e in data["packages"]["app2"]["errors"]))

    # --- Binding JSON y datos reales del repo ---

    def test_binding_json_simple_equivale_a_receta(self):
        self.fx.add("jq", version="1.8.2")
        binding = s2_binding("jq", version="1.8.2")
        self.fx.publish_s2(binding)
        self.fx.write()
        doc = {
            "schema": 1,
            "hostTools": {"patchelf": binding["tools"]["patchelf"]},
            "package": "jq",
            "hostToolNames": ["patchelf"],
            "verified": True,
            "verifiedArches": [ARCH],
            "evidence": "binding JSON fixture",
            "run": "500",
            "review": "revisión fixture",
            "binding": binding,
        }
        path = self.fx.write_json("binding.json", doc)
        rep = self.run_validator("--s2-recipe", path, expect=0)
        self.assertEqual(rep["packages"]["jq"]["state"], "autonomous-verified")

        # Igual pero sin review: fail-closed.
        bad = dict(doc)
        bad["review"] = ""
        path_bad = self.fx.write_json("binding-bad.json", bad)
        rep_bad = self.run_validator("--s2-recipe", path_bad, expect=1)
        self.assertEqual(rep_bad["packages"]["jq"]["state"], "invalid")
        self.assertTrue(any(
            "verified-s2-binding-invalido" in c
            for c in rep_bad["packages"]["jq"]["contradictions"]))

    def test_integridad_datos_repo_y_receta_s2_real(self):
        """Integración con los datos reales del repo (no valida contra sí misma).

        Construye un catálogo fixture con los nombres/versiones reales de
        `catalog/canaries.json` y publica los narinfos de los bindings reales
        de `s2/packages.json`; el validador contrasta binding/checkpoint/índice
        y recomputa los sha256 de `binding.scripts` contra `scripts/` reales.
        `recipeHash`/`transformHash` no se recomputan (declarado en
        validation_limits).
        """
        canaries_doc = json.loads(CANARIES.read_text())
        recipe_doc = json.loads(S2_RECIPE.read_text())
        fx = self.fx
        versions: dict[str, str] = {}
        for fam, spec in sorted(canaries_doc["families"].items()):
            self.assertTrue(spec.get("canaries"), msg=fam)
            for item in spec["canaries"]:
                name = item if isinstance(item, str) else item["name"]
                version = (item.get("version", "1.0")
                           if isinstance(item, dict) else "1.0")
                versions[name] = version
                fx.add(name, version=version)
        fx.add("octomap", version="2.0.1")
        fx.add("octomap-static", version="1.10.1.1")
        for name, spec in sorted(recipe_doc["packages"].items()):
            # Los candidatos de receta sin binding también existen en el
            # catálogo fixture; las entradas con binding publicado se
            # contrastan contra el índice. Si un paquete de la receta no es
            # canario, se añade con la versión de su binding.
            binding = recipe_binding(spec, ARCH)
            if not binding:
                if name not in versions:
                    versions[name] = "1.0"
                    fx.add(name, version="1.0")
                continue
            if name not in versions:
                versions[name] = binding["version"]
                fx.add(name, version=binding["version"])
            self.assertEqual(binding["version"], versions[name],
                             msg=f"versión canaria != binding {name}")
            fx.add_narinfo(binding["outPath"], binding["narHash"])
        fx.write()

        rep = self.run_validator(
            "--s2-recipe", S2_RECIPE,
            "--known-issues", KNOWN_ISSUES,
            "--canaries", CANARIES,
            "--scripts-dir", str(ROOT / "scripts"),
            expect=0)
        p = rep["packages"]
        self.assertIn("openssh", p)
        self.assertNotIn("ssh", p)
        for expected_family in ("cli", "editores", "multimedia", "red",
                                "compiladores", "lenguajes", "shells",
                                "bibliotecas"):
            self.assertIn(expected_family, rep["summary"]["by_family"])
            self.assertGreater(
                rep["summary"]["by_family"][expected_family]["selected"], 0)
        self.assertEqual(p["ripgrep"]["state"], "autonomous-verified")
        self.assertEqual(p["zlib"]["state"], "autonomous-verified")
        self.assertTrue(any(
            "s2-checkpoint-origen" in e
            for e in p["ripgrep"]["layers"]["autonomous_verified"]["evidence"]))
        self.assertEqual(p["octomap-static"]["state"], "incompatible")
        self.assertTrue(p["octomap-static"]["layers"]["published"]["ok"])
        self.assertFalse(p["octomap-static"]["layers"]["installable"]["ok"])
        # Sin manifiesto de evidencia: ningún canario inventa functional.
        self.assertEqual(rep["summary"]["by_state"]["functional"], 0)
        self.assertEqual(rep["summary"]["by_state"]["executable"], 0)
        for name in canaries_doc["s2_canaries"]:
            self.assertIn(name, p)
            self.assertEqual(p[name]["errors"], [], msg=name)
            self.assertEqual(p[name]["contradictions"], [], msg=name)
        limits = "\n".join(rep["validation_limits"])
        self.assertIn("recipeHash y transformHash no se recalculan", limits)

    # --- Casos adversariales del crítico modo B ---

    def test_s2_binding_no_atado_al_publicado_se_rechaza(self):
        recipe_doc = json.loads(S2_RECIPE.read_text())
        fresh = Fixture(self.dir / "no-index-s2")
        fresh.add("ripgrep", version="16.0.0")
        fresh.add("zlib", version="1.4")
        fresh.write()
        # Índice sin los outPath S2: nunca autonomous-verified.
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fresh.checkpoint),
               "--index", str(fresh.index_dir),
               "--s2-recipe", str(S2_RECIPE)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        for name in ("ripgrep", "zlib"):
            rec = data["packages"][name]
            self.assertEqual(rec["state"], "invalid")
            self.assertFalse(rec["layers"]["autonomous_verified"]["ok"])
            self.assertTrue(any(
                "verified-s2-sin-narinfo-en-indice" in c
                for c in rec["contradictions"]))

        # Versión de checkpoint manipulada != binding.version.
        fx = self.fx
        fx.add("ripgrep", version="16.0.1")
        fx.add("zlib", version="1.4")
        for spec in recipe_doc["packages"].values():
            binding = recipe_binding(spec, ARCH)
            if not binding:
                continue
            fx.add_narinfo(binding["outPath"], binding["narHash"])
        fx.write()
        rep_version = self.run_validator(
            "--s2-recipe", S2_RECIPE, expect=1)
        r = rep_version["packages"]["ripgrep"]
        self.assertEqual(r["state"], "invalid")
        self.assertTrue(any(
            "verified-s2-binding-version-no-coincide-con-checkpoint" in c
            for c in r["contradictions"]))

        # outPath de checkpoint manipulada (no corresponde a origen/versión).
        fx2 = Fixture(self.dir / "output-manipulado")
        fx2.add("ripgrep", version="16.0.0")
        fx2.add("zlib", version="1.4",
                output_path=store_path("otro", "1.4"))
        for spec in recipe_doc["packages"].values():
            binding = recipe_binding(spec, ARCH)
            if not binding:
                continue
            fx2.add_narinfo(binding["outPath"], binding["narHash"])
        fx2.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx2.checkpoint),
               "--index", str(fx2.index_dir),
               "--s2-recipe", str(S2_RECIPE)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        rz = data["packages"]["zlib"]
        self.assertEqual(rz["state"], "invalid")
        self.assertTrue(any(
            "verified-s2-binding-no-coincide-con-checkpoint" in c
            for c in rz["contradictions"]))

        # Índice con NarHash manipulado para el outPath S2 real.
        fx3 = Fixture(self.dir / "narhash-manipulado")
        fx3.add("ripgrep", version="16.0.0")
        spec = recipe_doc["packages"]["ripgrep"]
        b3 = recipe_binding(spec, ARCH)
        fx3.add_narinfo(b3["outPath"], nar_hash("manipulado"))
        fx3.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx3.checkpoint),
               "--index", str(fx3.index_dir),
               "--s2-recipe", str(S2_RECIPE), "--only", "ripgrep"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        rr = data["packages"]["ripgrep"]
        self.assertEqual(rr["state"], "invalid")
        self.assertTrue(any(
            "narhash-no-coincide-con-indice" in c
            for c in rr["contradictions"]))

        # Coincidencia directa binding.outPath == checkpoint.output.
        fx4 = Fixture(self.dir / "binding-directo")
        binding = s2_binding("jq", version="1.8.2")
        fx4.add("jq", version="1.8.2", output_path=binding["outPath"],
                narhash=binding["narHash"])
        fx4.write()  # publica narinfo del checkpoint == outPath S2
        recipe = fx4.write_json(
            "s2.json", s2_recipe_doc("jq", version="1.8.2", binding=binding))
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx4.checkpoint),
               "--index", str(fx4.index_dir),
               "--s2-recipe", str(recipe)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        rj = data["packages"]["jq"]
        self.assertEqual(rj["state"], "autonomous-verified")
        self.assertTrue(any(
            "s2-checkpoint-directo" in e
            for e in rj["layers"]["autonomous_verified"]["evidence"]))

    def test_evidencia_con_null_o_vacios_se_rechaza(self):
        self.fx.add("pkg")
        self.fx.write()
        ev = self.evidence_file({
            "pkg": {"executable": {
                "status": "pass", "run": None, "date": "",
                "evidence": ["lista"]}},
        })
        rep = self.run_validator("--evidence", ev, expect=1)
        rec = rep["packages"]["pkg"]
        self.assertFalse(rec["layers"]["executable"]["ok"])
        self.assertEqual(rec["state"], "installable")
        self.assertTrue(any(
            "evidencia-incompleta:executable" in e
            for e in rec["errors"]))
        self.assertNotIn("None", rec["layers"]["executable"]["reason"])
        self.assertEqual(rec["layers"]["executable"]["evidence"], [])

        ev2 = self.evidence_file({
            "pkg": {"executable": {
                "status": "pass", "run": "1", "date": "2026-12-18",
                "evidence": None}},
        }, name="evidence-null.json")
        rep2 = self.run_validator("--evidence", ev2, expect=1)
        rec2 = rep2["packages"]["pkg"]
        self.assertFalse(rec2["layers"]["executable"]["ok"])
        self.assertTrue(any(
            "evidencia-incompleta:executable" in e
            for e in rec2["errors"]))

    def test_known_issue_sin_dependencia_real_es_unverifiable(self):
        self.fx.add("octomap-static", version="1.10.1.1")
        self.fx.write()
        rep = self.run_validator("--known-issues", KNOWN_ISSUES, expect=1)
        rec = rep["packages"]["octomap-static"]
        self.assertTrue(any(
            "known-issue-unverifiable" in e for e in rec["errors"]))
        self.assertFalse(rec["known_issue"]["applied"])
        self.assertNotEqual(rec["state"], "incompatible")
        self.assertEqual(rec["state"], "installable")
        self.assertTrue(rec["layers"]["installable"]["ok"])

    def test_cierre_transitivo_detecta_ausente_ciclo_y_sin_metadatos(self):
        fx = self.fx
        c_path = fx.add("C", version="1.0", publish=False)
        b_path = fx.add("B", version="1.0", deps=["C"])
        fx.add("A", version="1.0", deps=["B"])
        fx.write()
        rep = self.run_validator(expect=1)
        p = rep["packages"]
        for name in ("A", "B"):
            self.assertFalse(p[name]["layers"]["installable"]["ok"])
            self.assertTrue(any("cierre-incompleto" in e
                                for e in p[name]["errors"]))
            self.assertIn(c_path, p[name]["layers"]["installable"]["reason"])
        self.assertFalse(p["C"]["layers"]["published"]["ok"])
        self.assertTrue(any("narinfo-ausente" in e
                            for e in p["C"]["errors"]))

        # Ciclo A <-> B: ningún miembro es instalable.
        fx2 = Fixture(self.dir / "ciclo")
        b2 = fx2.add("B", version="1.0")
        a2 = fx2.add("A", version="1.0", deps=["B"])
        sha = "aa" * 32
        fx2.rows[0] = "\t".join(
            ["B", b2, ARCH, "1.0", sha, "rev1", a2])
        fx2.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx2.checkpoint),
               "--index", str(fx2.index_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        for name in ("A", "B"):
            rec = data["packages"][name]
            self.assertFalse(rec["layers"]["installable"]["ok"])
            self.assertTrue(any("cierre-ciclico" in e
                                for e in rec["errors"]))
            self.assertIn("ciclo", rec["layers"]["installable"]["reason"])

        # Dependencia presente en el índice pero sin metadatos de grafo
        # (no está en el checkpoint): cierre no verificable.
        fx3 = Fixture(self.dir / "sin-metadatos")
        ghost = store_path("ghost", "1.0")
        fx3.add_narinfo(ghost, nar_hash("ghost"))
        app = fx3.add("app", version="1.0", deps=[])
        fx3.rows = ["\t".join(
            ["app", app, ARCH, "1.0", "aa" * 32, "rev1", ghost])]
        fx3.write()
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx3.checkpoint),
               "--index", str(fx3.index_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        rec = data["packages"]["app"]
        self.assertFalse(rec["layers"]["installable"]["ok"])
        self.assertTrue(any("cierre-no-verificable" in e
                            for e in rec["errors"]))

    def test_changed_from_tsv_incluye_desaparecidos_como_absent(self):
        fx = self.fx
        fx.add("jq")
        fx.add("nano")
        fx.write()
        ghost = store_path("fantasma", "1.0")
        prev = self.dir / "prev-con-desaparecido.tsv"
        prev.write_text(
            "".join(line + "\n" for line in fx.rows)
            + f"fantasma\t{ghost}\t{ARCH}\t1.0\tsha\trev1\t\n")
        rep = self.run_validator("--changed-from", prev, expect=1)
        self.assertEqual(list(rep["packages"]), ["fantasma"])
        rec = rep["packages"]["fantasma"]
        self.assertEqual(rec["state"], "absent")
        self.assertTrue(any("ausente:fantasma" in e for e in rec["errors"]))
        self.assertEqual(rep["summary"]["selected"], 1)
        self.assertFalse(rep["summary"]["ok"])

    def test_scripts_dir_recomputa_hashes_de_binding_scripts(self):
        recipe_doc = json.loads(S2_RECIPE.read_text())
        fx = self.fx
        fx.add("ripgrep", version="16.0.0")
        spec = recipe_doc["packages"]["ripgrep"]
        b = recipe_binding(spec, ARCH)
        fx.add_narinfo(b["outPath"], b["narHash"])
        fx.write()
        # Scripts falsificados: los sha256 de binding.scripts no coinciden.
        fake_dir = self.dir / "fake-scripts"
        fake_dir.mkdir()
        for script_name in b["scripts"]:
            (fake_dir / script_name).write_text("tampered\n")
        rep = self.run_validator(
            "--s2-recipe", S2_RECIPE, "--only", "ripgrep",
            "--scripts-dir", fake_dir, expect=1)
        rec = rep["packages"]["ripgrep"]
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any(
            "no coincide con el archivo real" in c
            for c in rec["contradictions"]))

    def test_changed_from_tsv_only_inexistente_falla_cerrado(self):
        fx = self.fx
        fx.add("jq")
        fx.write()
        prev = self.dir / "prev-sin-ghost.tsv"
        prev.write_text("".join(line + "\n" for line in fx.rows))
        rep = self.run_validator(
            "--changed-from", prev, "--only", "ghost", expect=1)
        self.assertEqual(list(rep["packages"]), ["ghost"])
        rec = rep["packages"]["ghost"]
        self.assertEqual(rec["state"], "absent")
        self.assertTrue(any("ausente:ghost" in e for e in rec["errors"]))
        self.assertEqual(rep["summary"]["selected"], 1)
        self.assertFalse(rep["summary"]["ok"])

    def test_s2_scripts_conjunto_canonico_desde_scripts_dir(self):
        recipe_doc = json.loads(S2_RECIPE.read_text())
        for _spec in recipe_doc["packages"].values():
            if "bindings" in _spec:
                _spec["binding"] = _spec.pop("bindings")[ARCH]
        fx = self.fx
        fx.add("ripgrep", version="16.0.0")
        spec = recipe_doc["packages"]["ripgrep"]
        fx.add_narinfo(spec["binding"]["outPath"], spec["binding"]["narHash"])
        fx.write()

        def run_recipe(doc, *extra, expect=1):
            path = self.dir / f"recipe-{len(list(self.dir.glob('recipe-*')))}.json"
            path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
            cmd = ["python3", str(SCRIPT), "--arch", ARCH,
                   "--checkpoint", str(fx.checkpoint),
                   "--index", str(fx.index_dir),
                   "--s2-recipe", str(path), "--only", "ripgrep", *map(str, extra)]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, expect,
                             msg=proc.stdout + proc.stderr)
            return json.loads(proc.stdout)["packages"]["ripgrep"]

        # Subconjunto 1/3 de scripts: rechazado aunque --scripts-dir real.
        import copy
        subset = copy.deepcopy(recipe_doc)
        scripts = subset["packages"]["ripgrep"]["binding"]["scripts"]
        subset["packages"]["ripgrep"]["binding"]["scripts"] = {
            "s2-adapt.py": scripts["s2-adapt.py"]}
        rec = run_recipe(subset, "--scripts-dir", ROOT / "scripts")
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any("binding.scripts debe contener exactamente" in c
                            for c in rec["contradictions"]))

        # Script extra/no-S2 (validate-catalog.py): rechazado.
        extra = copy.deepcopy(recipe_doc)
        extra["packages"]["ripgrep"]["binding"]["scripts"][
            "validate-catalog.py"] = "f" * 64
        rec = run_recipe(extra, "--scripts-dir", ROOT / "scripts")
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any("sobran validate-catalog.py" in c
                            for c in rec["contradictions"]))

        # Conjunto canónico pero archivo ausente en --scripts-dir.
        missing_dir = self.dir / "scripts-missing"
        missing_dir.mkdir()
        for script_name in ("s2-build.py", "s2-adapt.py"):
            (missing_dir / script_name).write_bytes(
                (ROOT / "scripts" / script_name).read_bytes())
        rec = run_recipe(recipe_doc, "--scripts-dir", missing_dir)
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any(
            "classify-autonomy.py ausente en --scripts-dir" in c
            for c in rec["contradictions"]))

        # Conjunto canónico + scripts reales: sigue siendo verified.
        rec = run_recipe(recipe_doc, "--scripts-dir", ROOT / "scripts",
                         expect=0)
        self.assertEqual(rec["state"], "autonomous-verified")

    def test_s2_spec_hosttools_debe_ser_lista_y_coincidir(self):
        recipe_doc = json.loads(S2_RECIPE.read_text())
        for _spec in recipe_doc["packages"].values():
            if "bindings" in _spec:
                _spec["binding"] = _spec.pop("bindings")[ARCH]
        fx = self.fx
        fx.add("ripgrep", version="16.0.0")
        spec = recipe_doc["packages"]["ripgrep"]
        fx.add_narinfo(spec["binding"]["outPath"], spec["binding"]["narHash"])
        fx.write()

        import copy

        def reject(mutate, label):
            bad = copy.deepcopy(recipe_doc)
            mutate(bad["packages"]["ripgrep"])
            path = self.dir / f"recipe-hosttools-{label}.json"
            path.write_text(json.dumps(bad, indent=2, sort_keys=True) + "\n")
            cmd = ["python3", str(SCRIPT), "--arch", ARCH,
                   "--checkpoint", str(fx.checkpoint),
                   "--index", str(fx.index_dir),
                   "--s2-recipe", str(path), "--only", "ripgrep"]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1,
                             msg=f"{label}: {proc.stdout}{proc.stderr}")
            rec = json.loads(proc.stdout)["packages"]["ripgrep"]
            self.assertEqual(rec["state"], "invalid", msg=label)
            self.assertTrue(any("spec.hostTools" in c
                                for c in rec["contradictions"]),
                            msg=f"{label}: {rec['contradictions']}")

        reject(lambda sp: sp.pop("hostTools", None), "omitido")
        reject(lambda sp: sp.__setitem__("hostTools", None), "null")
        reject(lambda sp: sp.__setitem__(
            "hostTools", {"patchelf": sp["hostTools"][0]}), "dict")
        reject(lambda sp: sp.__setitem__("hostTools", "patchelf"), "str")
        reject(lambda sp: sp.__setitem__("hostTools", []), "vacio")
        reject(lambda sp: sp.__setitem__(
            "hostTools", ["patchelf", "otra"]), "extra")

        # Lista canónica coincide con binding.tools: sigue verified.
        path = self.dir / "recipe-hosttools-ok.json"
        path.write_text(json.dumps(recipe_doc, indent=2, sort_keys=True) + "\n")
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx.checkpoint),
               "--index", str(fx.index_dir),
               "--s2-recipe", str(path), "--only", "ripgrep"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout)["packages"]["ripgrep"]["state"],
            "autonomous-verified")

    def test_sanitize_attr_en_nombre_con_punto(self):
        # Paquete con '.' -> attr Nix saneado s2-foo_bar; no es falso negativo.
        fx = self.fx
        binding = s2_binding("foo.bar", version="1.0", attr="s2-foo_bar")
        fx.add("foo.bar", version="1.0")
        fx.publish_s2(binding)
        fx.write()
        recipe = fx.write_json("s2.json", {
            "schema": 1,
            "hostTools": {"patchelf": binding["tools"]["patchelf"]},
            "packages": {"foo.bar": {
                "attr": "s2-foo_bar",
                "origin": "foo.bar",
                "verified": True,
                "verifiedArches": [ARCH],
                "evidence": "fixture",
                "run": "1",
                "review": "revisión",
                "binding": binding,
                "hostTools": ["patchelf"],
            }},
        })
        rep = self.run_validator("--s2-recipe", recipe, expect=0)
        self.assertEqual(rep["packages"]["foo.bar"]["state"],
                         "autonomous-verified")

        # attr con punto (s2-foo.bar) es inválido aunque el paquete use '.'.
        bad = json.loads(recipe.read_text())
        bad["packages"]["foo.bar"]["attr"] = "s2-foo.bar"
        bad_path = fx.write_json("s2-bad-attr.json", bad)
        rep_bad = self.run_validator(
            "--s2-recipe", bad_path, expect=1)
        rec = rep_bad["packages"]["foo.bar"]
        self.assertEqual(rec["state"], "invalid")
        self.assertTrue(any("binding.attr" in c and "inválido" in c
                            for c in rec["contradictions"]))

    def test_catalog_tsv_resuelve_legacy_y_verifica_known_issue(self):
        fx = self.fx
        octomap = fx.add("octomap", version="2.0.1", legacy=True)
        octomap_static = fx.add(
            "octomap-static", version="1.10.1", legacy=True)
        legacy_pkg = fx.add("legacy-pkg", version="1.0", legacy=True)
        fx.write()
        catalog = self.dir / "catalog.tsv"
        catalog.write_text(
            f"octomap\t2.0.1\t{octomap}\n"
            f"octomap-static\t1.10.1\t{octomap_static}\n"
            f"legacy-pkg\t1.0\t{legacy_pkg}\n")

        # Con --catalog-tsv: constraint verificado contra octomap 2.0.1 real.
        rep = self.run_validator(
            "--known-issues", KNOWN_ISSUES,
            "--catalog-tsv", catalog, expect=0)
        om = rep["packages"]["octomap-static"]
        self.assertEqual(om["state"], "incompatible")
        self.assertTrue(om["known_issue"]["applied"])
        self.assertIn("octomap (= 1.10.1)", om["layers"]["installable"]["reason"])
        self.assertIn("2.0.1", om["layers"]["installable"]["reason"])
        self.assertTrue(any(
            e == "constraint:octomap (= 1.10.1) no satisfecho por 2.0.1"
            for e in om["layers"]["installable"]["evidence"]))
        self.assertEqual(om["version"], "1.10.1")
        # El cierre sigue saliendo del checkpoint: legacy no es installable
        # aunque --catalog-tsv aporte su versión.
        lp = rep["packages"]["legacy-pkg"]
        self.assertEqual(lp["state"], "published")
        self.assertEqual(lp["version"], "1.0")
        self.assertFalse(lp["layers"]["installable"]["ok"])
        self.assertIn("legacy", lp["layers"]["installable"]["reason"])
        self.assertEqual(rep["inputs"]["catalog_tsv_entries"], 3)

        # Sin --catalog-tsv se mantiene known-issue-unverifiable.
        no_cat = self.run_validator(
            "--known-issues", KNOWN_ISSUES, expect=1)
        rec = no_cat["packages"]["octomap-static"]
        self.assertTrue(any("known-issue-unverifiable" in e
                            for e in rec["errors"]))
        self.assertFalse(rec["known_issue"]["applied"])
        self.assertNotEqual(rec["state"], "incompatible")

    def test_catalog_tsv_conflicto_version_con_checkpoint_falla(self):
        fx = self.fx
        octomap = fx.add("octomap", version="2.0.2")
        octomap_static = fx.add("octomap-static", version="1.10.1")
        fx.write()
        catalog = self.dir / "catalog-conflict.tsv"
        catalog.write_text(
            f"octomap\t2.0.1\t{octomap}\n"
            f"octomap-static\t1.10.1\t{octomap_static}\n")

        # Conflicto en la dependencia del known-issue, focalizado en el
        # paquete que lo declara.
        rep = self.run_validator(
            "--only", "octomap-static",
            "--known-issues", KNOWN_ISSUES,
            "--catalog-tsv", catalog, expect=1)
        rec = rep["packages"]["octomap-static"]
        self.assertTrue(any(
            "catalog-tsv-version-conflict:octomap: checkpoint=2.0.2 "
            "catalog-tsv=2.0.1" in e for e in rec["errors"]))
        self.assertFalse(rec["known_issue"]["applied"])
        self.assertNotEqual(rec["state"], "incompatible")
        self.assertFalse(any("known-issue-unverifiable" in e
                             for e in rec["errors"]))
        self.assertFalse(any("ausente" in e for e in rec["errors"]))

        # Conflicto en la propia entrada del paquete.
        rep2 = self.run_validator(
            "--only", "octomap", "--catalog-tsv", catalog, expect=1)
        rec2 = rep2["packages"]["octomap"]
        self.assertTrue(any(
            "catalog-tsv-version-conflict:octomap: checkpoint=2.0.2 "
            "catalog-tsv=2.0.1" in e for e in rec2["errors"]))

    def test_versiones_declaradas_de_canarios_se_validan(self):
        fx = self.fx
        jq_path = fx.add("jq", version="1.8.2-1")
        fx.add("legacy", version="2.0", legacy=True)
        fx.write()

        def run_canaries(declared_jq, declared_legacy=None, *extra,
                         expect=1):
            canaries = fx.write_json("canaries-vers.json", {
                "schema": 1,
                "families": {
                    "cli": {"canaries": [
                        {"name": "jq", "version": declared_jq},
                        {"name": "legacy", "version": declared_legacy},
                    ]},
                },
                "s2_canaries": [],
            })
            return self.run_validator(
                "--canaries", canaries, *map(str, extra), expect=expect)

        # Coincide: ok.
        rep = run_canaries("1.8.2-1", "2.0", expect=1)  # legacy sin versión
        self.assertTrue(any("canary-version-unverifiable:legacy" in e
                            for e in rep["packages"]["legacy"]["errors"]))
        self.assertEqual(rep["packages"]["jq"]["errors"], [])

        # Sin legacy en la familia: mismatch de versión declarada.
        canaries_bad = fx.write_json("canaries-bad.json", {
            "schema": 1,
            "families": {"cli": {"canaries": [
                {"name": "jq", "version": "9.9"}]}},
            "s2_canaries": [],
        })
        rep_bad = self.run_validator(
            "--canaries", canaries_bad, expect=1)
        self.assertTrue(any("canary-version-mismatch:jq" in e
                            for e in rep_bad["packages"]["jq"]["errors"]))

        # Legacy con --catalog-tsv que aporta la versión: coincide y pasa.
        catalog = self.dir / "catalog-canary.tsv"
        catalog.write_text(
            f"jq\t1.8.2-1\t{jq_path}\nlegacy\t2.0\t{fx.paths['legacy']}\n")
        canaries_ok = fx.write_json("canaries-ok.json", {
            "schema": 1,
            "families": {"cli": {"canaries": [
                {"name": "jq", "version": "1.8.2-1"},
                {"name": "legacy", "version": "2.0"}]}},
            "s2_canaries": [],
        })
        rep_ok = self.run_validator(
            "--canaries", canaries_ok,
            "--catalog-tsv", catalog, expect=0)
        self.assertEqual(rep_ok["packages"]["jq"]["errors"], [])
        self.assertEqual(rep_ok["packages"]["legacy"]["errors"], [])

    def test_catalog_tsv_storepath_ajeno_no_aporta_version(self):
        fx = self.fx
        octomap = fx.add("octomap", version="2.0.1", legacy=True)
        octomap_static = fx.add(
            "octomap-static", version="1.10.1", legacy=True)
        fx.write()
        foreign = store_path("ajeno", "2.0.1")
        catalog = self.dir / "catalog-storepath-conflict.tsv"
        catalog.write_text(
            f"octomap\t2.0.1\t{foreign}\n"
            f"octomap-static\t1.10.1\t{octomap_static}\n")

        # Dependencia del known-issue: misma versión pero path ajeno ⇒ rc=1,
        # no se usa la versión de la fila conflictiva ni se declara incompatible.
        rep = self.run_validator(
            "--known-issues", KNOWN_ISSUES,
            "--catalog-tsv", catalog, expect=1)
        rec = rep["packages"]["octomap-static"]
        self.assertTrue(any(
            f"catalog-tsv-storepath-conflict:octomap: checkpoint={octomap} "
            f"catalog-tsv={foreign}" == e for e in rec["errors"]))
        self.assertFalse(any("known-issue-unverifiable" in e
                             for e in rec["errors"]))
        self.assertFalse(rec["known_issue"]["applied"])
        self.assertNotEqual(rec["state"], "incompatible")

        # Propia entrada con path ajeno: error y no resuelve versión legacy.
        rep2 = self.run_validator(
            "--only", "octomap", "--catalog-tsv", catalog, expect=1)
        rec2 = rep2["packages"]["octomap"]
        self.assertTrue(any(
            f"catalog-tsv-storepath-conflict:octomap: checkpoint={octomap} "
            f"catalog-tsv={foreign}" == e for e in rec2["errors"]))
        self.assertIsNone(rec2["version"])

    # --- Determinismo ---

    def test_salida_determinista_byte_a_byte(self):
        fx = self.fx
        fx.add("jq")
        fx.add("nano", legacy=True)
        fx.write()
        ev = self.evidence_file({
            "jq": {"executable": {
                "status": "pass", "run": "42", "date": "2026-12-18",
                "evidence": "fixture"}},
        })
        out1 = self.dir / "out1.json"
        out2 = self.dir / "out2.json"
        cmd = ["python3", str(SCRIPT), "--arch", ARCH,
               "--checkpoint", str(fx.checkpoint),
               "--index", str(fx.index_dir),
               "--evidence", str(ev)]
        p1 = subprocess.run(cmd + ["--out", str(out1)],
                            capture_output=True, text=True)
        p2 = subprocess.run(cmd + ["--out", str(out2)],
                            capture_output=True, text=True)
        self.assertEqual(p1.returncode, 0, msg=p1.stderr)
        self.assertEqual(p2.returncode, 0, msg=p2.stderr)
        self.assertEqual(p1.stdout.encode(), p2.stdout.encode())
        self.assertEqual(out1.read_bytes(), out2.read_bytes())
        self.assertEqual(out1.read_bytes(), p1.stdout.encode())
        rep = json.loads(p1.stdout)
        self.assertEqual(list(rep["packages"]), ["jq", "nano"])


if __name__ == "__main__":
    unittest.main()
