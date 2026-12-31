#!/usr/bin/env python3
"""Regresiones de comportamiento de política de release (Workstream F2).

Cubren CI-001..CI-012 con fixtures firmados reales y llamadas a las funciones
que usan los workflows (no solo comprobaciones de texto):
- binding tag/commit y evidencia ligada a fuente, digests, arch, generación;
- firmas de producción (candidato y evidencia) y política local aislada;
- inventario obligatorio versionado (casos ausentes/fallidos/no disponibles);
- publicación explícita, push/PR nunca publican, Pages tras publicación;
- draft-first, inmutabilidad, lookup fail-closed (auth/red/ambiguo);
- clasificación de entorno y hueco 16 KiB explícito;
- contrato de promoción S2 v2 sin publicar y v1 intacto.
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
BUILDER = ROOT / "ci" / "build-candidate-fixture.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
PARITY = ROOT / "scripts" / "termux-catalog-parity.py"
SIGN = ROOT / "scripts" / "sign-metadata.sh"
POLICY = ROOT / "scripts" / "release-policy.py"
GH_STATE = ROOT / "scripts" / "gh-release-state.py"
S2_BIND = ROOT / "scripts" / "s2-candidate-v2-bindings.py"

HELLO = {
    "pname": "hello", "version": "2.12.3-1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/h/hello/hello_2.12.3-1_x86_64.deb",
    "sha256": "9d791f5ccbf94328c2080a899f15ea91e3f8554314ca4a23de18267b0bebf6ae",
    "depends": ["libiconv"], "description": "GNU Hello",
    "homepage": "https://www.gnu.org/software/hello/",
}
LIBICONV = {
    "pname": "libiconv", "version": "1.19.1", "arch": "x86_64",
    "system": "x86_64-android",
    "url": "https://packages-cf.termux.dev/apt/termux-main/pool/main/libi/libiconv/libiconv_1.19.1_x86_64.deb",
    "sha256": "3eb0c454676ad24d26c79601721b2eb3f9485c611ad0179fb86b17229344f46d",
    "depends": [], "description": "Charset conversion", "homepage": "",
}
SOURCE_COMMIT = "deadbeef" * 5
OTHER_COMMIT = "cafebabe" * 5


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"falló {cmd} (rc={proc.returncode}):\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return proc


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ReleasePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module("release_policy_test", POLICY)
        cls.tmp = Path(tempfile.mkdtemp(prefix="release-policy-test-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.key = cls.tmp / "key.pem"
        cls.pub = cls.tmp / "pub.pem"
        run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(cls.key)])
        run(["openssl", "pkey", "-in", str(cls.key), "-pubout", "-out", str(cls.pub)])
        # Fixture de candidato real reutilizando build-candidate-fixture.py.
        pj = cls.tmp / "packages.json"
        pj.write_text(json.dumps({"hello": HELLO, "libiconv": LIBICONV}))
        base = cls.tmp / "base-flake"
        run([sys.executable, str(GEN_FLAKE), "--packages-json", str(pj),
             "--arch", "x86_64", "--out-dir", str(base),
             "--generated", "2026-01-01T00:00:00Z"])
        cat = cls.tmp / "catalog.tsv"
        run([sys.executable, str(PARITY), "write-catalog",
             "--flake-dir", str(base), "--out", str(cat)])
        upstream = cls.tmp / "upstream"
        upstream.mkdir()
        run(["tar", "-czf", str(upstream / "termux-flake.tar.gz"),
             "-C", str(base), "."])
        (upstream / "catalog.tsv").write_bytes(cat.read_bytes())
        run(["bash", str(SIGN), str(cls.key),
             str(upstream / "termux-flake.tar.gz"),
             str(upstream / "catalog.tsv")])
        comps = {
            name: {"sha256": sha256_file(upstream / name),
                   "size": (upstream / name).stat().st_size}
            for name in ("termux-flake.tar.gz", "termux-flake.tar.gz.sig",
                         "catalog.tsv", "catalog.tsv.sig")
        }
        canonical = {
            "arch": "x86_64",
            "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                           for k, v in sorted(comps.items())},
        }
        sid = hashlib.sha256(
            json.dumps(canonical, sort_keys=True,
                       separators=(",", ":")).encode()).hexdigest()
        snap = {"schema": 1, "arch": "x86_64", "snapshot": sid,
                "generated": "2026-01-01T00:00:00Z", "components": comps}
        (upstream / "snapshot.json").write_text(
            json.dumps(snap, indent=2, sort_keys=True) + "\n")
        run(["bash", str(SIGN), str(cls.key), str(upstream / "snapshot.json")])
        seeds = cls.tmp / "seeds.txt"
        seeds.write_text("hello\nlibiconv\n")
        cls.fixture = cls.tmp / "fixture"
        cls.work = cls.tmp / "work"
        run([sys.executable, str(BUILDER), "--arch", "x86_64",
             "--upstream-url", upstream.as_uri(),
             "--work-dir", str(cls.work), "--fixture-dir", str(cls.fixture),
             "--metadata-key", str(cls.key), "--repo-root", str(ROOT),
             "--packages-json", str(pj),
             "--source-commit", SOURCE_COMMIT, "--source-ref", "refs/test",
             "--upstream-pubkey", str(cls.pub),
             "--seeds-file", str(seeds),
             "--seed", "hello", "--seed", "libiconv"])
        cls.info_path = cls.fixture / "candidate-info.json"
        cls.info = json.loads(cls.info_path.read_text())
        cls.inventory = cls.mod.mandatory_inventory()
        cls.base_evidence = cls.make_evidence()

    @classmethod
    def make_evidence(cls):
        info = cls.info
        cases = []
        for spec in cls.inventory["cases"]:
            if not spec.get("mandatory") or spec["arch"] != "x86_64":
                continue
            env = spec["environments"][0]
            if spec["id"] in (
                    "bootstrap-fresh-install", "bootstrap-migration",
                    "neovim-functional", "s2-v1-compat"):
                env = "android-emulator-4k"
            cases.append({
                "id": spec["id"], "arch": "x86_64", "status": "passed",
                "environment": env, "actualExecution": True,
            })
        return {
            "schema": 1,
            "kind": "termux-nix-qualification-evidence",
            "policyVersion": 1,
            "source": {
                "commit": SOURCE_COMMIT,
                "releaseTag": "v0.4.0-m22-rc-test",
                "releaseTagCommit": SOURCE_COMMIT,
            },
            "candidate": {
                "arch": info["arch"],
                "snapshot": info["snapshot"],
                "catalogId": info["flake"]["catalog_id"],
                "termuxpkgsSha256": info["flake"]["termuxpkgs_sha256"],
                "components": copy.deepcopy(info["components"]),
            },
            "artifacts": {
                name: meta["sha256"]
                for name, meta in info["components"].items()
            },
            "cases": cases,
            "generated": "2026-01-01T00:00:00Z",
        }

    def write_signed(self, name, doc):
        path = self.tmp / name
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        run(["bash", str(SIGN), str(self.key), str(path)])
        return path

    def evaluate(self, evidence_path=None, *, candidate_info=None,
                 candidate_sig=None, evidence_sig=None,
                 expected=SOURCE_COMMIT, require_16k=False,
                 allow_local_dev=False, pubkey=None):
        return self.mod.evaluate_evidence(
            candidate_info=Path(candidate_info or self.info_path),
            pubkey=Path(pubkey or self.pub),
            evidence=Path(evidence_path or self.write_signed(
                f"ev-{id(evidence_path)}.json", self.base_evidence)),
            candidate_sig=candidate_sig,
            evidence_sig=evidence_sig,
            expected_source_commit=expected,
            require_16k_claim=require_16k,
            allow_local_dev=allow_local_dev)

    # --- CI-003/CI-011: cualificación completa ---------------------------
    def test_candidato_correcto_cualificado_es_elegible_no_autorizado(self):
        ev = self.write_signed("ev-full.json", self.base_evidence)
        res = self.evaluate(ev)
        self.assertEqual(res["state"], "promotion_eligible")
        self.assertTrue(res["promotionEligible"])
        self.assertFalse(res["stableReleaseReady"])
        self.assertEqual(res["qualification"]["state"], "qualification_passed")
        self.assertEqual(res["qualification"]["reasons"], [])
        self.assertFalse(res["localDevPolicy"])
        self.assertTrue(res["signaturesVerified"])
        # Autorización explícita separada de la elegibilidad.
        authorized = copy.deepcopy(self.base_evidence)
        authorized["authorization"] = {
            "kind": "termux-nix-publication-authorization",
            "sourceCommit": SOURCE_COMMIT,
        }
        ev2 = self.write_signed("ev-authorized.json", authorized)
        res2 = self.evaluate(ev2)
        self.assertEqual(res2["state"], "authorized_for_publication")
        self.assertTrue(res2["authorized"])

    def test_evidencia_de_otro_candidato_commit_o_generacion(self):
        # Otro commit: firma válida pero no coincide con el candidato.
        for field, value in (
                ("commit", OTHER_COMMIT),
                ("snapshot", "1" * 64),
                ("catalogId", "0" * 64)):
            doc = copy.deepcopy(self.base_evidence)
            tgt = doc["source"] if field == "commit" else doc["candidate"]
            tgt[field] = value
            if field == "commit":
                doc["source"]["releaseTagCommit"] = value
            path = self.write_signed(f"ev-other-{field}.json", doc)
            with self.assertRaises(self.mod.PolicyError, msg=field):
                self.evaluate(path)
        # Esperado distinto (otro source SHA) falla antes de evaluate.
        ev = self.write_signed("ev-ok.json", self.base_evidence)
        with self.assertRaises(self.mod.PolicyError):
            self.evaluate(ev, expected=OTHER_COMMIT)
        # Componentes de otra generación.
        doc = copy.deepcopy(self.base_evidence)
        doc["candidate"]["components"]["catalog.tsv"]["sha256"] = "2" * 64
        path = self.write_signed("ev-other-comp.json", doc)
        with self.assertRaises(self.mod.PolicyError):
            self.evaluate(path)

    def test_digest_mismatch_en_artefactos(self):
        doc = copy.deepcopy(self.base_evidence)
        doc["artifacts"]["catalog.tsv"] = "f" * 64
        path = self.write_signed("ev-digest.json", doc)
        with self.assertRaises(self.mod.PolicyError) as ctx:
            self.evaluate(path)
        self.assertIn("digest", str(ctx.exception))

    def test_firmas_produccion_obligatorias_y_dev_local_aislado(self):
        ev = self.write_signed("ev-sig.json", self.base_evidence)
        # Falta .sig de evidencia (ruta explícita a inexistente).
        with self.assertRaises(self.mod.PolicyError):
            self.evaluate(ev, evidence_sig=self.tmp / "missing.sig")
        # Firma de evidencia de otra clave.
        badkey = self.tmp / "bad.key"
        run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(badkey)])
        badsig = self.tmp / "bad.sig"
        run(["bash", str(SIGN), str(badkey), str(ev)])
        shutil.copyfile(str(ev) + ".sig", str(badsig) + ".tmp")
        # Firmar de nuevo con la clave mala y usar esa firma con la pública buena.
        bad_ev = self.tmp / "ev-badkey.json"
        shutil.copyfile(ev, bad_ev)
        run(["bash", str(SIGN), str(badkey), str(bad_ev)])
        with self.assertRaises(self.mod.PolicyError):
            self.evaluate(bad_ev, evidence_sig=Path(str(bad_ev) + ".sig"))
        # Falta firma de candidate-info.
        with self.assertRaises(self.mod.PolicyError):
            self.evaluate(ev, candidate_sig=self.tmp / "no-candidate.sig")
        # Política local dev aislada: solo con allow_local_dev=True.
        local = self.evaluate(
            ev, evidence_sig=self.tmp / "missing.sig",
            candidate_sig=self.tmp / "no-candidate.sig",
            allow_local_dev=True)
        self.assertTrue(local["localDevPolicy"])
        self.assertFalse(local["signaturesVerified"])
        self.assertEqual(local["state"], "promotion_eligible")

    def test_candidate_info_con_commit_corto_rechazado_ci012(self):
        doc = json.loads(self.info_path.read_text())
        doc["source"]["commit"] = SOURCE_COMMIT[:7]
        path = self.tmp / "short-commit.json"
        path.write_text(json.dumps(doc))
        run(["bash", str(SIGN), str(self.key), str(path)])
        with self.assertRaises(self.mod.PolicyError):
            self.mod.evaluate_evidence(
                candidate_info=path, pubkey=self.pub,
                evidence=self.write_signed("ev-short.json", self.base_evidence),
                expected_source_commit=SOURCE_COMMIT)

    # --- Inventario obligatorio / entornos -------------------------------
    def test_caso_obligatorio_ausente_o_fallido(self):
        # Falta un caso obligatorio -> qualification_incomplete.
        doc = copy.deepcopy(self.base_evidence)
        removed = doc["cases"].pop(0)
        path = self.write_signed("ev-missing-case.json", doc)
        res = self.evaluate(path)
        self.assertEqual(res["state"], "qualification_incomplete")
        self.assertFalse(res["promotionEligible"])
        self.assertTrue(any("mandatory-case-missing" in r
                            for r in res["qualification"]["reasons"]),
                        removed)
        # Caso fallido -> qualification_failed.
        doc = copy.deepcopy(self.base_evidence)
        doc["cases"][0]["status"] = "failed"
        path = self.write_signed("ev-failed-case.json", doc)
        res = self.evaluate(path)
        self.assertEqual(res["state"], "qualification_failed")
        self.assertFalse(res["promotionEligible"])
        # Caso no disponible/skipped -> incompleto, nunca elegible.
        for status in ("skipped", "unavailable", "not_run"):
            doc = copy.deepcopy(self.base_evidence)
            doc["cases"][0]["status"] = status
            path = self.write_signed(f"ev-{status}.json", doc)
            res = self.evaluate(path)
            self.assertEqual(res["state"], "qualification_incomplete", status)
            self.assertFalse(res["promotionEligible"])

    def test_entorno_no_aceptado_no_acredita(self):
        # Un caso Android "passed" en host Ubuntu no acredita.
        doc = copy.deepcopy(self.base_evidence)
        for c in doc["cases"]:
            if c["id"] == "bootstrap-fresh-install":
                c["environment"] = "ubuntu-host"
        path = self.write_signed("ev-bad-env.json", doc)
        res = self.evaluate(path)
        self.assertNotEqual(res["qualification"]["state"],
                            "qualification_passed")
        self.assertFalse(res["promotionEligible"])
        self.assertTrue(any("environment-not-accepted" in r
                            for r in res["qualification"]["reasons"]))

    def test_hueco_16k_falta_evidencia_real(self):
        # Declarar 16k sin casos 16k -> bloqueado, no elegible.
        path = self.write_signed("ev-16k-missing.json", self.base_evidence)
        res = self.evaluate(path, require_16k=True)
        self.assertFalse(res["promotionEligible"])
        self.assertEqual(res["qualification"]["capabilities"]["android-16k"]
                         ["state"], "blocked")
        # Evidencia 16k falsa en entorno 4 KiB / pageSize 4096.
        doc = copy.deepcopy(self.base_evidence)
        for cid in ("android-16k-fresh-install", "android-16k-runtime"):
            doc["cases"].append({
                "id": cid, "arch": "x86_64", "status": "passed",
                "environment": "android-emulator-4k", "pageSizeBytes": 4096,
                "actualExecution": True, "capabilities": ["android-16k"],
            })
        path = self.write_signed("ev-16k-fake.json", doc)
        res = self.evaluate(path)
        self.assertFalse(res["promotionEligible"])
        self.assertEqual(res["qualification"]["capabilities"]["android-16k"]
                         ["state"], "blocked")
        # Evidencia real 16 KiB en emulador con PAGE_SIZE=16384 sí acredita
        # la capacidad declarada (y se clasifica como entorno 16k).
        doc = copy.deepcopy(self.base_evidence)
        for cid in ("android-16k-fresh-install", "android-16k-runtime"):
            doc["cases"].append({
                "id": cid, "arch": "x86_64", "status": "passed",
                "environment": "android-emulator-16k",
                "pageSizeBytes": 16384, "actualExecution": True,
                "capabilities": ["android-16k"],
            })
        doc["capabilityClaims"] = {"android-16k": True}
        path = self.write_signed("ev-16k-real.json", doc)
        res = self.evaluate(path)
        self.assertEqual(res["qualification"]["capabilities"]["android-16k"]
                         ["state"], "passed")
        # El entorno se clasifica explícitamente; el hueco físico sigue
        # documentado (no se declara stableReleaseReady).
        self.assertFalse(res["stableReleaseReady"])

    # --- CI-001 binding tag/commit ---------------------------------------
    def test_source_binding_tag_commit(self):
        repo = self.tmp / "gitrepo"
        repo.mkdir()
        run(["git", "-C", str(repo), "init", "-q"])
        run(["git", "-C", str(repo), "config", "user.email", "t@t"])
        run(["git", "-C", str(repo), "config", "user.name", "t"])
        (repo / "f").write_text("x\n")
        run(["git", "-C", str(repo), "add", "f"])
        run(["git", "-C", str(repo), "commit", "-q", "-m", "c"])
        commit = run(["git", "-C", str(repo), "rev-parse", "HEAD"]).stdout.strip()
        run(["git", "-C", str(repo), "tag", "v-test", commit])
        ok = self.mod.verify_source_binding(repo, "v-test", commit)
        self.assertTrue(ok["verified"])
        with self.assertRaises(self.mod.PolicyError):
            self.mod.verify_source_binding(repo, "v-test", OTHER_COMMIT)
        with self.assertRaises(self.mod.PolicyError):
            self.mod.verify_source_binding(repo, "v-inexistente", commit)
        with self.assertRaises(self.mod.PolicyError):
            self.mod.verify_source_binding(repo, "v-test", commit[:12])

    # --- CI-002/CI-006 publicación explícita -----------------------------
    def test_publicacion_push_pr_y_dispatch_sin_permiso(self):
        for event in ("push", "pull_request", "pull_request_target",
                      "schedule"):
            res = self.mod.decide_publication(
                event=event, publish=True,
                state="authorized_for_publication")
            self.assertFalse(res["allowed"], event)
        # Dispatch con publish=false (default) no publica.
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=False,
            state="promotion_eligible")
        self.assertFalse(res["allowed"])
        # Dispatch con publish=true pero estado no elegible no publica.
        for state in ("constructed_private", "integrity_verified",
                      "qualification_incomplete", "qualification_failed"):
            res = self.mod.decide_publication(
                event="workflow_dispatch", publish=True, state=state)
            self.assertFalse(res["allowed"], state)
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=True,
            state="promotion_eligible")
        self.assertTrue(res["allowed"])
        # Pages exige publicación completada y nunca un estado no elegible.
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=True,
            state="promotion_eligible", pages=True,
            publication_completed=False)
        self.assertFalse(res["allowed"])
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=True,
            state="qualification_failed", pages=True,
            publication_completed=True)
        self.assertFalse(res["allowed"])
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=True,
            state="promotion_eligible", pages=True,
            publication_completed=True)
        self.assertTrue(res["allowed"])
        res = self.mod.decide_publication(
            event="workflow_dispatch", publish=True,
            state="authorized_for_publication", pages=True,
            publication_completed=True)
        self.assertTrue(res["allowed"])

    # --- CI-006 lookup fail-closed / inmutabilidad -----------------------
    def test_lookup_ambiguo_error_y_ausente_confirmado(self):
        self.assertEqual(
            self.mod.classify_release_lookup(
                {"ok": True, "release": {"tag_name": "x"}})["state"],
            "present")
        self.assertEqual(
            self.mod.classify_release_lookup(
                {"ok": False, "status": 404,
                 "confirmedAbsent": True})["state"],
            "absent")
        with self.assertRaises(self.mod.PolicyError):
            self.mod.classify_release_lookup(
                {"ok": False, "status": 404, "confirmedAbsent": None})
        with self.assertRaises(self.mod.PolicyError):
            self.mod.classify_release_lookup({"ok": True, "release": None})
        err = self.mod.classify_release_lookup(
            {"ok": False, "status": None,
             "error": "HTTP 401: Bad credentials"})
        self.assertEqual(err["state"], "error")

    def test_json_malformado_o_duplicado_falla_controlado(self):
        tmp = Path(tempfile.mkdtemp(prefix="rp-json-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        cases = {
            "syntax": "{truncado",
            "top-level": "[]",
            "duplicate": '{"ok": true, "ok": false}',
            "nan": '{"ok": true, "x": NaN}',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                path = tmp / f"{label}.json"
                path.write_text(body, encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(POLICY), "lookup-state",
                     "--result-json", str(path)],
                    capture_output=True, text=True, check=False)
                self.assertNotEqual(proc.returncode, 0)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("release-policy:", proc.stderr)

    def test_gh_release_state_cli_fail_closed(self):
        fake = self.tmp / "fakegh"
        fake.write_text("")
        fake.chmod(0o755)
        # 401 auth -> rc 1 (nunca "ausente").
        fake.write_text("#!/bin/sh\necho 'HTTP 401: Bad credentials' >&2\nexit 1\n")
        proc = subprocess.run(
            [sys.executable, str(GH_STATE), "--repo", "o/r", "--tag", "t",
             "--gh-bin", str(fake)], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["state"], "error")
        # 404 explícito -> ausente confirmado rc 0.
        fake.write_text(
            "#!/bin/sh\necho 'HTTP 404: Not Found' >&2\nexit 1\n")
        proc = subprocess.run(
            [sys.executable, str(GH_STATE), "--repo", "o/r", "--tag", "t",
             "--gh-bin", str(fake)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["state"], "absent")
        # JSON de release correcto -> present.
        fake.write_text(
            "#!/bin/sh\necho '{\"tag_name\":\"t\",\"draft\":false}'\n")
        proc = subprocess.run(
            [sys.executable, str(GH_STATE), "--repo", "o/r", "--tag", "t",
             "--gh-bin", str(fake)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["state"], "present")

    def test_release_existente_inmutable(self):
        sha = "a" * 64
        expected = {
            "tag": "v1", "commit": SOURCE_COMMIT,
            "assets": {"a.bin": {"sha256": sha, "size": 3}},
        }
        actual = {
            "tag_name": "v1", "target_commitish": SOURCE_COMMIT,
            "draft": False, "prerelease": False,
            "assets": [{"name": "a.bin", "size": 3,
                        "digest": f"sha256:{sha}"}],
        }
        self.assertTrue(
            self.mod.check_immutable_release(expected, actual)["immutable"])
        for mutate in (
                lambda d: d["assets"][0].update(digest="sha256:" + "b" * 64),
                lambda d: d["assets"][0].update(size=4),
                lambda d: d["assets"].append(
                    {"name": "extra", "size": 1, "digest": "sha256:" + "c" * 64}),
                lambda d: d.update(prerelease=True),
                lambda d: d.update(target_commitish=OTHER_COMMIT)):
            bad = copy.deepcopy(actual)
            mutate(bad)
            with self.assertRaises(self.mod.PolicyError):
                self.mod.check_immutable_release(expected, bad)

    # --- CI-004 draft-first / interrupción -------------------------------
    def test_draft_first_interrumpido_y_reanudacion(self):
        plan = {
            "tag": "v1", "commit": SOURCE_COMMIT,
            "required_assets": ["a.bin", "b.bin"],
        }
        fresh = self.mod.draft_release_state(plan, None)
        self.assertEqual(fresh["state"], "draft_needed")
        self.assertFalse(fresh["publicVisible"])
        # Draft interrumpido: falta un asset, sigue sin ser público.
        partial = {
            "tag_name": "v1", "target_commitish": SOURCE_COMMIT,
            "draft": True, "prerelease": False,
            "assets": [{"name": "a.bin"}],
        }
        st = self.mod.draft_release_state(plan, partial)
        self.assertEqual(st["state"], "draft_incomplete")
        self.assertTrue(st["resumable"])
        self.assertFalse(st["publicVisible"])
        self.assertEqual(st["missing"], ["b.bin"])
        # Draft completo listo para finalizar (aún no público).
        complete = copy.deepcopy(partial)
        complete["assets"].append({"name": "b.bin"})
        st = self.mod.draft_release_state(plan, complete)
        self.assertEqual(st["state"], "ready_to_finalize")
        self.assertFalse(st["publicVisible"])
        # Publicado completo -> complete_stable_release.
        published = copy.deepcopy(complete)
        published["draft"] = False
        st = self.mod.draft_release_state(plan, published)
        self.assertEqual(st["state"], "complete_stable_release")
        # Publicado con assets incompletos es inválido.
        published["assets"] = [{"name": "a.bin"}]
        with self.assertRaises(self.mod.PolicyError):
            self.mod.draft_release_state(plan, published)
        # Draft con commit/tag distinto falla.
        wrong = copy.deepcopy(partial)
        wrong["target_commitish"] = OTHER_COMMIT
        with self.assertRaises(self.mod.PolicyError):
            self.mod.draft_release_state(plan, wrong)

    def test_transiciones_estado_release(self):
        self.mod.validate_state_transition("constructed_private",
                                           "integrity_verified")
        self.mod.validate_state_transition("promotion_eligible",
                                           "authorized_for_publication")
        with self.assertRaises(self.mod.PolicyError):
            self.mod.validate_state_transition("constructed_private",
                                               "complete_stable_release")
        with self.assertRaises(self.mod.PolicyError):
            self.mod.validate_state_transition("qualification_failed",
                                               "promotion_eligible")

    # --- Sección 5: contrato S2 v2 sin publicar y v1 intacto -------------
    def _s2_fixture(self):
        bind_mod = load_module("s2bind_policy_test", S2_BIND)
        pub = bind_mod.public_state(ROOT)
        adapter = pub["candidateAdapterSha256"]
        doc = {
            "schema": 1,
            "kind": "termux-nix-private-s2-candidate-bindings",
            "arch": "x86_64",
            "commit": SOURCE_COMMIT,
            "runId": "1",
            "date": "2026-01-01T00:00:00Z",
            "adapterScript": "scripts/s2-adapt-v2.py",
            "adapterVersion": 2,
            "candidateAdapterSha256": adapter,
            "publicAdapterV1Sha256": pub["publicAdapterV1Sha256"],
            "publicRecipeSha256": pub["publicRecipeSha256"],
            "publicBindingsModified": False,
            "privateOnly": True,
            "published": False,
            "notStable": True,
            "stableRelease": False,
            "packages": {
                "s2-ripgrep": {
                    "attr": "s2-ripgrep",
                    "origin": "ripgrep",
                    "class": "autonomous",
                    "expectedClass": "autonomous",
                    "autonomy": "verified-s2",
                    "drvPath": "/data/data/com.termux/files/usr/nix/store/x.drv",
                    "binding": {
                        "outPath": ("/data/data/com.termux/files/usr/nix/store/"
                                    "s2-ripgrep"),
                        "narHash": "sha256:" + "1" * 52,
                        "arch": "x86_64",
                        "version": "16.0.0",
                        "recipeHash": "2" * 64,
                        "transformHash": "3" * 64,
                        "scripts": {"s2-adapt-v2.py": adapter},
                        "tools": {},
                    },
                },
            },
        }
        repro = {
            "ok": True, "adapterVersion": 2, "builds": 2,
            "independent": True, "arch": "x86_64",
            "packages": ["s2-ripgrep"],
        }
        native = {
            "sourceCommit": SOURCE_COMMIT,
            "adapterVersion": 2,
            "adapterSha256": adapter,
            "arch": "x86_64",
            "environment": "android-emulator-4k",
            "actualExecution": True,
            "status": "passed",
            "claims16k": False,
            "packages": ["s2-ripgrep"],
        }
        return doc, repro, native, adapter

    def test_s2_v2_contrato_promocion_sin_publicar(self):
        doc, repro, native, adapter = self._s2_fixture()
        bind_path = self.write_signed("s2-bindings.json", doc)
        repro_path = self.tmp / "s2-repro.json"
        repro_path.write_text(json.dumps(repro))
        native_path = self.tmp / "s2-native.json"
        native_path.write_text(json.dumps(native))
        before_recipe = sha256_file(ROOT / "s2" / "packages.json")
        before_v1 = sha256_file(ROOT / "scripts" / "s2-adapt.py")
        res = self.mod.s2_v2_promotion(
            bindings=bind_path, sig=Path(str(bind_path) + ".sig"),
            pubkey=self.pub, reproducibility=repro_path,
            source_commit=SOURCE_COMMIT, adapter_sha=adapter,
            native_evidence=native_path, repo_root=ROOT)
        self.assertTrue(res["promotionReady"], res)
        self.assertFalse(res["publicationPerformed"])
        self.assertFalse(res["publicBindingsModified"])
        self.assertTrue(res["nativeExecutionQualified"])
        self.assertEqual(sha256_file(ROOT / "s2" / "packages.json"),
                         before_recipe)
        self.assertEqual(sha256_file(ROOT / "scripts" / "s2-adapt.py"),
                         before_v1)
        # Sin evidencia nativa Android no es promocionable.
        res2 = self.mod.s2_v2_promotion(
            bindings=bind_path, sig=Path(str(bind_path) + ".sig"),
            pubkey=self.pub, reproducibility=repro_path,
            source_commit=SOURCE_COMMIT, adapter_sha=adapter,
            native_evidence=None, repo_root=ROOT)
        self.assertFalse(res2["promotionReady"])
        self.assertFalse(res2["publicationPerformed"])
        self.assertIn("native-execution-qualification-missing",
                      res2["reasons"])
        # Claim 16k con entorno 4k -> bloqueado explícitamente.
        native16 = copy.deepcopy(native)
        native16["claims16k"] = True
        p16 = self.tmp / "s2-native16.json"
        p16.write_text(json.dumps(native16))
        res3 = self.mod.s2_v2_promotion(
            bindings=bind_path, sig=Path(str(bind_path) + ".sig"),
            pubkey=self.pub, reproducibility=repro_path,
            source_commit=SOURCE_COMMIT, adapter_sha=adapter,
            native_evidence=p16, repo_root=ROOT)
        self.assertFalse(res3["promotionReady"])
        self.assertIn("native-16k-claim-without-16k-evidence",
                      res3["reasons"])
        # Bindings públicos marcados -> falla cerrado.
        bad = copy.deepcopy(doc)
        bad["publicBindingsModified"] = True
        bad_path = self.write_signed("s2-bindings-bad.json", bad)
        with self.assertRaises(self.mod.PolicyError):
            self.mod.s2_v2_promotion(
                bindings=bad_path, sig=Path(str(bad_path) + ".sig"),
                pubkey=self.pub, reproducibility=repro_path,
                source_commit=SOURCE_COMMIT, adapter_sha=adapter,
                native_evidence=native_path, repo_root=ROOT)
        # v1 pública intacta: sigue habiendo bindings v1 y no v2.
        recipe = json.loads((ROOT / "s2" / "packages.json").read_text())
        for spec in recipe["packages"].values():
            for binding in (spec.get("bindings") or {}).values():
                scripts = binding.get("scripts") or {}
                self.assertIn("s2-adapt.py", scripts)
                self.assertNotIn("s2-adapt-v2.py", scripts)

    # --- CLI smoke -------------------------------------------------------
    def test_cli_inventory_y_evaluate(self):
        proc = subprocess.run(
            [sys.executable, str(POLICY), "inventory"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["policyVersion"], 1)
        self.assertTrue(any(c["id"] == "neovim-functional"
                            for c in doc["cases"]))
        ev = self.write_signed("ev-cli.json", self.base_evidence)
        proc = subprocess.run(
            [sys.executable, str(POLICY), "evaluate",
             "--candidate-info", str(self.info_path),
             "--pubkey", str(self.pub), "--evidence", str(ev),
             "--expected-source-commit", SOURCE_COMMIT, "--json"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["promotionEligible"])


class GovernanceWorkflowTests(unittest.TestCase):
    """Comprobaciones de comportamiento estático de los workflows F2."""

    def _wf(self, name):
        import yaml
        return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())

    def test_push_y_pr_no_publican_y_defaults_false(self):
        pages = self._wf("pages.yml")
        on = pages.get(True) or pages.get("on")
        self.assertNotIn("push", on)
        self.assertIn("workflow_dispatch", on)
        # pages exige publicación completada explícita.
        text = (ROOT / ".github/workflows/pages.yml").read_text()
        self.assertIn("publication_completed", text)
        self.assertIn("publication-decision", text)
        publish = self._wf("publish.yml")
        inputs = (publish.get(True) or publish.get("on"))["workflow_dispatch"]["inputs"]
        self.assertIs(inputs["publish"].get("default"), False)
        # Los pasos de publicación exigen dispatch + publish=true.
        ptext = (ROOT / ".github/workflows/publish.yml").read_text()
        self.assertIn("github.event_name == 'workflow_dispatch'", ptext)
        self.assertIn("inputs.publish == true", ptext)
        self.assertIn("publication-decision", ptext)

    def test_candidate_publish_guard_y_source_commit(self):
        wf = self._wf("candidate.yml")
        text = (ROOT / ".github/workflows/candidate.yml").read_text()
        self.assertIn("--source-commit", text)
        inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
        self.assertIs(inputs["publish"].get("default"), False)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.publish == true", text)
        self.assertIn("publication-decision", text)

    def test_repair_package_publish_default_false(self):
        wf = self._wf("repair-package.yml")
        inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
        self.assertIs(inputs["publish"].get("default"), False)
        text = (ROOT / ".github/workflows/repair-package.yml").read_text()
        self.assertIn("publication-decision", text)
        self.assertIn("gh-release-state.py", text)

    def test_ci007_sin_default_obsoleto(self):
        for name in ("m22-declarative.yml", "m22-s2-p1.yml",
                     "p0-fresh-gate.yml"):
            wf = self._wf(name)
            inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
            self.assertIn("release_tag", inputs, name)
            self.assertNotIn("default", inputs["release_tag"], name)
            self.assertIs(inputs["release_tag"].get("required"), True, name)
            text = (ROOT / ".github/workflows" / name).read_text()
            # v0.4.0-m22-rc3 solo puede aparecer en la lista de rechazo.
            for line in text.splitlines():
                if "v0.4.0-m22-rc3" in line:
                    self.assertIn("obsolet", line.lower(), (name, line))

    def test_ci008_evidencia_entorno_real(self):
        text = (ROOT / ".github/workflows/android-emulator.yml").read_text()
        self.assertIn("environment-evidence.json", text)
        self.assertIn("android-emulator-16k", text)
        self.assertIn("android-emulator-4k", text)
        self.assertIn("pagesize.log", text)
        p0 = (ROOT / ".github/workflows/p0-fresh-gate.yml").read_text()
        self.assertIn("android-neovim-functional-gate.sh", p0)
        self.assertIn("android-neovim-functional-gate.sh",
                      (ROOT / "ci/android-fresh-p0.sh").read_text())

    def test_promote_draft_first_y_gates(self):
        text = (ROOT / ".github/workflows/promote-release.yml").read_text()
        for token in ("source-binding", "evaluate", "publication-decision",
                      "gh-release-state.py", "immutability", "draft-state",
                      "--draft", "candidate_info", "qualification_evidence"):
            self.assertIn(token, text)
        self.assertIn("inputs.publish == true", text)
        self.assertNotIn("draft: false", text)
        # s2 v2 valida contrato sin publicar
        s2 = (ROOT / ".github/workflows/s2-candidate-v2.yml").read_text()
        self.assertIn("s2-v2-promotion", s2)
        self.assertIn("promotionReady", s2)


class NeovimGateTests(unittest.TestCase):
    def _fake_nvim(self, root, *, lua_ok=True, edit_ok=True, exec_ok=True):
        rt = root / "share" / "nvim" / "runtime"
        for rel in ("lua/vim/_init_packages.lua", "syntax/syntax.vim",
                    "parser/lua.so", "parser/c.so"):
            p = rt / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        rt = root / "share" / "nvim" / "runtime"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        nvim = bin_dir / "nvim"
        nvim.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "--version" ]; then echo "NVIM v0.11.0"; exit 0; fi\n'
            'for a in "$@"; do case "$a" in *.txt) printf "edited-by-gate\\n" > "$a";; esac; done\n'
            f'echo "lua_ok={str(lua_ok).lower()}"\n'
            f'echo "cmd_ok={str(edit_ok).lower()}" >&2\n'
            "exit 0\n")
        nvim.chmod(0o755)
        return nvim, rt

    def test_gate_funcional_pasa_y_falla_cerrado(self):
        tmp = Path(tempfile.mkdtemp(prefix="nvim-gate-test-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        nvim, rt = self._fake_nvim(tmp)
        proc = subprocess.run(
            ["bash", str(ROOT / "ci/android-neovim-functional-gate.sh"),
             str(nvim), str(rt)], capture_output=True, text=True,
            env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["gate"], "neovim-functional")
        self.assertEqual(doc["status"], "passed")
        # Sin runtime falla cerrado.
        proc = subprocess.run(
            ["bash", str(ROOT / "ci/android-neovim-functional-gate.sh"),
             str(nvim), str(tmp / "no-runtime")],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        # Lua/LPeg ausente falla.
        nvim2, rt2 = self._fake_nvim(tmp / "case2", lua_ok=False)
        proc = subprocess.run(
            ["bash", str(ROOT / "ci/android-neovim-functional-gate.sh"),
             str(nvim2), str(rt2)], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Lua/LPeg", proc.stderr)


if __name__ == "__main__":
    unittest.main()
