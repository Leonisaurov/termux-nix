#!/usr/bin/env python3
"""Tests de repo-sync.py (deriva incremental M21 y estados firmados)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "repo-sync.py"
CONFIG = ROOT / "sources" / "repos.json"
PILOTS = ROOT / "sources" / "pilots.json"

spec = importlib.util.spec_from_file_location("repo_sync", SCRIPT)
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)


def sha(ch: str) -> str:
    return (ch * 64)[:64]


class RepoSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fetch = self.root / "fetch"
        self.pubdir = self.root / "published"
        self.pubdir.mkdir()
        self.key = self.root / "meta.key"
        self.pub = self.root / "meta.pub.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ed25519", "-out",
             str(self.key)], check=True, capture_output=True)
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.key), "-pubout", "-out",
             str(self.pub)], check=True, capture_output=True)
        # Las huellas de dependencias cruzadas incluyen termux-main.
        self.write_meta("termux-main", "x86_64", sha("e"), sha("9"))

    def write_meta(self, sid, arch, snapshot, index, verified=True, **extra):
        path = self.fetch / sid / arch / "meta.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "schema": 1, "source": sid, "arch": arch, "format": "debian",
            "verified": verified, "snapshot": snapshot,
            "index_sha256": index,
        }
        doc.update(extra)
        path.write_text(json.dumps(doc))

    def fingerprints(self, sid, arch="x86_64"):
        doc = json.loads(CONFIG.read_text())
        pilots = json.loads(PILOTS.read_text())
        rev = rs.converter_semantics_rev()
        return {
            "policy_fingerprint": rs.policy_fingerprint(doc, pilots, sid, rev),
            "dependency_fingerprint": rs.dependency_fingerprint(
                doc, sid, arch, self.fetch),
        }

    def write_state(self, sid, arch, snapshot, index, pending_active=None,
                    sign=True, source=None, state_arch=None,
                    include_fingerprints=True, **extra):
        path = self.pubdir / f"checkpoint-state-{sid}-{arch}.json"
        doc = {
            "format": 3, "source": source or sid, "arch": state_arch or arch,
            "snapshot": snapshot, "index_sha256": index,
        }
        if sign and include_fingerprints:
            doc.update(self.fingerprints(sid, arch))
        if pending_active is not None:
            doc["pending_active"] = pending_active
        doc.update(extra)
        path.write_text(json.dumps(doc, sort_keys=True))
        if sign:
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(self.key),
                 "-rawin", "-in", str(path), "-out", str(path) + ".sig"],
                check=True, capture_output=True)
        return path

    def compare(self, *extra, arch="x86_64", sources=("termux-x11",
                                                      "termux-glibc"),
                config=None):
        args = [
            sys.executable, str(SCRIPT),
            "--config", str(config or CONFIG), "--pilots", str(PILOTS),
            "compare",
            "--fetch-dir", str(self.fetch),
            "--published-dir", str(self.pubdir),
            "--pubkey", str(self.pub), "--arch", arch,
            "--out", str(self.root / "report.json"),
            "--github-output", str(self.root / "gh.out"),
            "--summary", str(self.root / "summary.md"),
        ]
        for sid in sources:
            args += ["--source", sid]
        args += list(extra)
        return subprocess.run(args, capture_output=True, text=True)

    def test_config_json_malformado_o_utf8_invalido_falla_controlado(self):
        bad = self.root / "bad-repos.json"
        for label, raw in (
                ("syntax", b"{truncado"),
                ("top-level", b"[]"),
                ("utf8", b'{"schema": 1, "sources": {"x": "\xff"}}')):
            with self.subTest(label=label):
                bad.write_bytes(raw)
                r = subprocess.run(
                    [sys.executable, str(SCRIPT), "--config", str(bad),
                     "--pilots", str(PILOTS), "sources"],
                    capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("repo-sync:", r.stderr)

    def test_sources_excluye_main_y_pacman_y_ordena_por_prioridad(self):
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(CONFIG),
             "--pilots", str(PILOTS), "sources"],
            capture_output=True, text=True, check=True)
        sources = res.stdout.split()
        self.assertEqual(len(sources), 9)
        self.assertNotIn("termux-main", sources)
        self.assertFalse(any(s.startswith("termux-pacman") for s in sources))
        self.assertEqual(sources[0], "termux-x11")
        self.assertLess(sources.index("termux-x11"), sources.index("termux-tur"))

    def test_compare_selecciona_lote_acotado_y_difiere_el_resto(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_meta("termux-glibc", "x86_64", sha("b"), sha("2"))
        # x11 cambió (snapshot distinto); glibc no está publicado.
        self.write_state("termux-x11", "x86_64", sha("0"), sha("0"))
        res = self.compare("--max-entries", "1", "--max-packages", "7",
                           "--max-seconds", "120", "--max-bytes", "99")
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual(report["summary"], {
            "entries": 2, "changed": 2, "selected": 1, "deferred": 1,
            "unchanged": 0, "failed_recoverable": 0,
            "failed_permanent": 0, "retry_due": 0})
        self.assertEqual([e["source"] for e in report["selected"]],
                         ["termux-x11"])
        self.assertEqual([e["source"] for e in report["deferred"]],
                         ["termux-glibc"])
        self.assertEqual(report["matrix"], [{
            "gate": "x11", "arch": "x86_64", "mode": "full", "partial": True,
            "retry_failed": False}])
        self.assertEqual(report["budgets"], {
            "max_entries": 1, "max_packages": 7, "max_seconds": 120,
            "max_bytes": 99})
        gh = (self.root / "gh.out").read_text()
        self.assertIn("changed_count=2", gh)
        self.assertIn("count=1", gh)
        self.assertIn("run_build=false", gh)
        self.assertIn("max_packages=7", gh)
        self.assertIn("glibc", (self.root / "summary.md").read_text())

    def test_compare_unchanged_y_pendientes_activos(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_meta("termux-glibc", "x86_64", sha("b"), sha("2"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"))
        # glibc mismo snapshot pero con pendientes activos: debe seguir.
        self.write_state("termux-glibc", "x86_64", sha("b"), sha("2"),
                         pending_active=3)
        res = self.compare("--max-entries", "2")
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        by_sid = {e["source"]: e for e in report["entries"]}
        self.assertEqual(by_sid["termux-x11"]["status"], "unchanged")
        self.assertEqual(by_sid["termux-glibc"]["status"], "changed")
        self.assertEqual(by_sid["termux-glibc"]["reasons"],
                         ["pendientes activos=3"])
        self.assertEqual(by_sid["termux-glibc"]["published_pending_active"], 3)
        self.assertEqual(len(report["selected"]), 1)

    def test_compare_sin_estado_publicado(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        entry = report["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertEqual(entry["reasons"], ["sin estado publicado"])

    def test_compare_falla_cerrado_sin_firma_o_firma_invalida(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        path = self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                                sign=False)
        res = self.compare(sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("sin firma", res.stderr)
        # Firma inválida (estado alterado después de firmar).
        subprocess.run(
            ["openssl", "pkeyutl", "-sign", "-inkey", str(self.key),
             "-rawin", "-in", str(path), "-out", str(path) + ".sig"],
            check=True, capture_output=True)
        path.write_text(json.dumps({
            "source": "termux-x11", "arch": "x86_64",
            "snapshot": sha("f"), "index_sha256": sha("1")}))
        res = self.compare(sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("firma ed25519 inválida", res.stderr)

    def test_compare_falla_cerrado_meta_no_verificado_o_ausente(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"),
                        verified=False)
        res = self.compare(sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("no verificado", res.stderr)
        res = self.compare(sources=("termux-glibc",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("falta índice verificado", res.stderr)

    def test_compare_falla_cerrado_estado_incoherente(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         source="termux-glibc")
        res = self.compare(sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("source=", res.stderr)

    def test_compare_falla_cerrado_sin_huellas(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         include_fingerprints=False)
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("huella de política ausente (fail-closed)",
                      entry["reasons"])
        self.assertIn("huella de dependencias ausente (fail-closed)",
                      entry["reasons"])

    def test_compare_detecta_cambio_en_dependencia_cruzada(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"))
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        # Cambia el snapshot/index de termux-main (dependencia del cierre).
        self.write_meta("termux-main", "x86_64", sha("c"), sha("3"))
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("dependencias cruzadas cambiadas", entry["reasons"])

    def test_policy_fingerprint_cambia_con_semantics_rev(self):
        doc = json.loads(CONFIG.read_text())
        pilots = json.loads(PILOTS.read_text())
        old = rs.policy_fingerprint(doc, pilots, "termux-x11",
                                    "apt-semantics-2")
        new = rs.policy_fingerprint(doc, pilots, "termux-x11",
                                    "apt-semantics-3")
        self.assertNotEqual(old, new)

    def test_compare_detecta_cambio_de_politica_del_resolvedor(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"))
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "unchanged")

        # Cambiar las dependencias virtuales del sistema (política del
        # resolvedor) debe marcar deriva aunque el índice no cambie.
        doc = json.loads(CONFIG.read_text())
        doc["system_virtual_dependencies"] = ["sh", "libc", "libfoo"]
        cfg = self.root / "repos-virtual.json"
        cfg.write_text(json.dumps(doc))
        res = self.compare("--source", "termux-x11", sources=(),
                           config=cfg)
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("política/receta distinta", entry["reasons"])

        # Cambiar la política de canal/verificación de una fuente del cierre.
        doc = json.loads(CONFIG.read_text())
        doc["sources"]["termux-x11"]["usable_on_device"] = False
        doc["sources"]["termux-main"]["verification"] = "release"
        cfg.write_text(json.dumps(doc))
        res = self.compare(sources=("termux-x11",), config=cfg)
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("política/receta distinta", entry["reasons"])

    def test_compare_detecta_abi_y_hash_de_dependencia(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"))
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "unchanged")
        # Cambia el ABI declarado en el meta de una dependencia del cierre.
        self.write_meta("termux-main", "x86_64", sha("e"), sha("9"),
                        abi="glibc")
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("dependencias cruzadas cambiadas", entry["reasons"])
        # Cambia solo el hash del índice de la dependencia (mismas versiones
        # visibles si se comparara solo el repo solicitado).
        self.write_meta("termux-main", "x86_64", sha("e"), sha("a"),
                        abi="glibc")
        res = self.compare(sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertIn("dependencias cruzadas cambiadas", entry["reasons"])

    def test_compare_ordena_justo_por_ultima_sincronizacion(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_meta("termux-glibc", "x86_64", sha("b"), sha("2"))
        # glibc (menor prioridad) se sincronizó antes: le toca primero.
        self.write_state("termux-x11", "x86_64", sha("0"), sha("0"),
                         last_sync_at="2026-06-02T00:00:00Z")
        self.write_state("termux-glibc", "x86_64", sha("0"), sha("0"),
                         last_sync_at="2026-06-01T00:00:00Z")
        res = self.compare("--max-entries", "1")
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual([e["source"] for e in report["selected"]],
                         ["termux-glibc"])

    def test_compare_reintenta_fallos_recuperables_con_backoff(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         failed_recoverable=2,
                         next_retry_at="2099-01-01T00:00:00Z",
                         failed_permanent=1)
        res = self.compare("--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        entry = report["entries"][0]
        self.assertEqual(entry["status"], "unchanged")
        self.assertFalse(entry["retry_failed"])
        self.assertEqual(report["summary"]["failed_recoverable"], 2)
        self.assertEqual(report["summary"]["failed_permanent"], 1)
        # Backoff vencido: se marca reintento recuperable.
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         failed_recoverable=2,
                         next_retry_at="2020-01-01T00:00:00Z",
                         failed_permanent=1)
        res = self.compare("--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        entry = report["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertTrue(entry["retry_failed"])
        self.assertTrue(report["matrix"][0]["retry_failed"])
        self.assertIn("retry_failed=true",
                      (self.root / "gh.out").read_text())
        # Permanente solo con --retry-permanent.
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         failed_permanent=1)
        res = self.compare("--retry-permanent", "--max-entries", "1",
                           sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertIn("fallos permanentes reintento explícito=1",
                      entry["reasons"])

    def test_compare_reverifica_404_con_ttl_acotado(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        # 404 aún dentro del TTL: no dispara todavía.
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         failed_reverify=1, reverify_due=0,
                         next_verify_at="2099-01-01T00:00:00Z")
        res = self.compare("--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "unchanged")
        self.assertFalse(entry["retry_failed"])
        self.assertEqual(entry["published_failed_reverify"], 1)
        # TTL vencido: se selecciona sin --retry-permanent.
        self.write_state("termux-x11", "x86_64", sha("a"), sha("1"),
                         failed_reverify=1, reverify_due=1,
                         next_verify_at="2020-01-01T00:00:00Z")
        res = self.compare("--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = json.loads((self.root / "report.json").read_text())["entries"][0]
        self.assertEqual(entry["status"], "changed")
        self.assertTrue(entry["retry_failed"])
        self.assertEqual(entry["reverify_due"], 1)
        self.assertIn("fallos 404/410 por reverificar vencidos=1",
                      entry["reasons"])
        self.assertIn("retry_failed=true", (self.root / "gh.out").read_text())

    def test_compare_publish_exige_build_y_una_entrada(self):
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        res = self.compare("--run-build", "false", "--run-publish", "true",
                           sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("requiere --run-build", res.stderr)
        res = self.compare("--run-build", "true", "--run-publish", "true",
                           "--max-entries", "2", sources=("termux-x11",))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("solo se permite 1 entrada", res.stderr)
        res = self.compare("--run-build", "true", "--run-publish", "true",
                           "--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        gh = (self.root / "gh.out").read_text()
        self.assertIn("run_build=true", gh)
        self.assertIn("run_publish=true", gh)

    def mark_args(self, plan, done, failed, state, arch="x86_64",
                  out=None):
        out = out or (self.root / "mark.json")
        return [
            sys.executable, str(SCRIPT),
            "--config", str(CONFIG), "--pilots", str(PILOTS),
            "mark-state",
            "--plan", str(plan), "--done", str(done),
            "--failed", str(failed), "--state", str(state),
            "--fetch-dir", str(self.fetch),
            "--arch", arch, "--out", str(out),
        ]

    def write_mark_fixture(self, arch="x86_64", state_snapshot=None):
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({
            "schema": 1, "source": "termux-x11", "arch": arch,
            "snapshot": sha("a"), "index_sha256": sha("1"),
            "closure": [{"name": "a"}, {"name": "b"}, {"name": "c"}],
        }))
        state = self.root / "state.json"
        state.write_text(json.dumps({
            "format": 3, "source": "termux-x11", "arch": arch,
            "snapshot": state_snapshot or sha("a"), "index_sha256": sha("1"),
            "kept_from_prev": 5,
        }))
        done = self.root / "done.tsv"
        done.write_text(
            f"a\t/data/data/com.termux/files/usr/nix/store/aaa-a\t{arch}\t1\tsha\tc\t\n"
            f"ajeno\t/data/data/com.termux/files/usr/nix/store/bbb-b\t{arch}\t1\tsha\tc\t\n")
        failed = self.root / "failed.tsv"
        failed.write_text(f"b\t2026-12-21T00:00:00Z\t{arch}\n")
        return plan, done, failed, state

    def test_mark_state_anota_pendientes_activos(self):
        plan, done, failed, state = self.write_mark_fixture()
        res = subprocess.run(self.mark_args(plan, done, failed, state),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["plan_closure"], 3)
        self.assertEqual(doc["done_closure"], 1)
        self.assertEqual(doc["failed_active"], 1)
        self.assertEqual(doc["pending_active"], 1)
        self.assertFalse(doc["sync_complete"])
        self.assertEqual(doc["kept_from_prev"], 5)
        summary = json.loads((self.root / "mark.json").read_text())
        self.assertEqual(summary["pending_active"], 1)

    def test_mark_state_completo_cuando_todo_hecho(self):
        plan, done, failed, state = self.write_mark_fixture()
        done.write_text("".join(
            f"{n}\t/data/data/com.termux/files/usr/nix/store/aaa-{n}\tx86_64\t1\tsha\tc\t\n"
            for n in ("a", "b", "c")))
        failed.write_text("# sin fallidos\n")
        res = subprocess.run(self.mark_args(plan, done, failed, state),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["pending_active"], 0)
        self.assertEqual(doc["failed_active"], 0)
        self.assertTrue(doc["sync_complete"])

    def test_mark_state_persiste_fallos_y_backoff(self):
        plan, done, failed, state = self.write_mark_fixture()
        failed.write_text(
            f"b\t2026-12-20T00:00:00Z\tx86_64\ttransient:http-429\t2\t"
            "2099-01-01T00:00:00Z\tHTTP 429\n")
        res = subprocess.run(
            self.mark_args(plan, done, failed, state)
            + ["--now", "2026-12-21T00:00:00Z"],
            capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["failed_recoverable"], 1)
        self.assertEqual(doc["failed_permanent"], 0)
        self.assertEqual(doc["retry_due"], 0)
        self.assertEqual(doc["next_retry_at"], "2099-01-01T00:00:00Z")
        self.assertFalse(doc["sync_complete"])
        self.assertEqual(doc["last_sync_at"], "2026-12-21T00:00:00Z")
        self.assertIsInstance(doc["policy_fingerprint"], str)
        self.assertIsInstance(doc["dependency_fingerprint"], str)

    def test_mark_state_distingue_reverificar_de_confirmado(self):
        plan, done, failed, state = self.write_mark_fixture()
        failed.write_text(
            "b\t2026-12-20T00:00:00Z\tx86_64\tpermanent:http-404\t1\t"
            "2026-12-21T00:15:00Z\tHTTP 404\n")
        res = subprocess.run(
            self.mark_args(plan, done, failed, state)
            + ["--now", "2026-12-21T00:00:00Z"],
            capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["failed_reverify"], 1)
        self.assertEqual(doc["failed_permanent"], 0)
        self.assertEqual(doc["reverify_due"], 0)
        self.assertEqual(doc["next_verify_at"], "2026-12-21T00:15:00Z")
        self.assertFalse(doc["sync_complete"])
        # TTL vencido: due ya en el estado firmado.
        res = subprocess.run(
            self.mark_args(plan, done, failed, state)
            + ["--now", "2026-12-21T00:16:00Z"],
            capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["failed_reverify"], 1)
        self.assertEqual(doc["reverify_due"], 1)
        self.assertEqual(doc["next_verify_at"], "")
        # Falta confirmada: permanente duro.
        failed.write_text(
            "b\t2026-12-20T00:00:00Z\tx86_64\tpermanent:http-404-confirmed\t"
            "3\t\tHTTP 404\n")
        res = subprocess.run(
            self.mark_args(plan, done, failed, state)
            + ["--now", "2026-12-21T00:16:00Z"],
            capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertEqual(doc["failed_reverify"], 0)
        self.assertEqual(doc["failed_permanent"], 1)
        self.assertEqual(doc["reverify_due"], 0)

    def test_mark_state_falla_cerrado_snapshot_o_arch(self):
        plan, done, failed, state = self.write_mark_fixture(
            state_snapshot=sha("f"))
        res = subprocess.run(self.mark_args(plan, done, failed, state),
                             capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("estado.snapshot", res.stderr)
        plan, done, failed, state = self.write_mark_fixture()
        res = subprocess.run(self.mark_args(plan, done, failed, state,
                                            arch="aarch64"),
                             capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("arquitectura", res.stderr)

    def test_compare_no_reselecciona_tras_mark_state_completo(self):
        # Flujo real de dos ejecuciones: mark-state deja sync_complete=true
        # y la detección independiente siguiente no vuelve a seleccionar la
        # entrada (no hay nada que reconstruir).
        self.write_meta("termux-x11", "x86_64", sha("a"), sha("1"))
        plan, done, failed, state = self.write_mark_fixture()
        done.write_text("".join(
            f"{n}\t/data/data/com.termux/files/usr/nix/store/aaa-{n}"
            f"\tx86_64\t1\tsha\tc\t\t1\tbionic\n"
            for n in ("a", "b", "c")))
        failed.write_text("# sin fallidos\n")
        res = subprocess.run(self.mark_args(plan, done, failed, state),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(state.read_text())
        self.assertTrue(doc["sync_complete"])
        # Publicar el estado firmado y detectar de nuevo sin cambios.
        pub = self.pubdir / "checkpoint-state-termux-x11-x86_64.json"
        pub.write_text(json.dumps(doc, sort_keys=True))
        subprocess.run(
            ["openssl", "pkeyutl", "-sign", "-inkey", str(self.key),
             "-rawin", "-in", str(pub), "-out", str(pub) + ".sig"],
            check=True, capture_output=True)
        res = self.compare("--max-entries", "1", sources=("termux-x11",))
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        entry = report["entries"][0]
        self.assertEqual(entry["status"], "unchanged")
        self.assertEqual(entry["reasons"], [])
        self.assertEqual(report["summary"]["selected"], 0)
        self.assertEqual(report["summary"]["changed"], 0)

    def test_workflows_declaran_sync_incremental_y_reusable(self):
        pilot = (ROOT / ".github" / "workflows" / "repo-pilot.yml").read_text()
        for needle in (
            "workflow_call:", "TERMUX_CACHE_SECRET_KEY:",
            "TERMUX_CATALOG_METADATA_KEY:", "mark-state",
            "out/sync-state-summary.json", "--fetch-dir fetch",
            "--release-assets", "--full-nar-sources",
            "uses: ./.github/workflows/pages.yml",
        ):
            self.assertIn(needle, pilot)
        # Las publicaciones se serializan globalmente y sin cancelar en curso.
        self.assertIn("group: repo-pilot-${{ inputs.publish && 'publish'",
                      pilot)
        self.assertIn("cancel-in-progress: false", pilot)
        # Estado firmado al final: un corte de subida deja detectable el lote.
        assets = pilot.split("assets=(", 1)[1].split(")", 1)[0]
        self.assertLess(assets.index("catalog-$src-$arch.tsv.sig"),
                        assets.index("checkpoint-state-$src-$arch.json"))
        # Transición segura de catálogo: conserva catálogo/flake previos si el
        # lote parcial quitaría nombres del cierre ya publicados.
        self.assertIn("catalog-transition", pilot)
        self.assertIn("transición: conservando catálogo/flake firmados previos",
                      pilot)
        sync = (ROOT / ".github" / "workflows" / "repo-sync.yml").read_text()
        for needle in (
            "schedule:", "cron: '43 4 * * *'", "scripts/repo-sync.py",
            "--fetch-dir fetch --published-dir published",
            "checkpoint-state-*.json", "uses: ./.github/workflows/repo-pilot.yml",
            "secrets: inherit", "--run-publish", "max_entries",
            "repo-source-closure.py", "retry_permanent", "detect-next",
            "group: repo-sync", "cancel-in-progress: false",
            # Sync programado construye/publica por defecto con presupuesto.
            "github.event_name == 'schedule' && 'true' || inputs.build",
            "github.event_name == 'schedule' && 'true' || inputs.publish",
            "inputs.max_seconds || '1500'",
            # Continuación automática acotada, con límite de API y tope.
            "auto_continue", "chain_depth", "changed_count",
            "rate_limit", "límite de API", "tope de encadenamiento",
            "gh workflow run repo-sync.yml",
        ):
            self.assertIn(needle, sync)


class ReleaseCacheBusterTests(unittest.TestCase):
    def test_repo_pilot_usa_cache_buster_en_assets_del_release(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        wf = (root / ".github" / "workflows" / "repo-pilot.yml").read_text(
            encoding="utf-8")
        self.assertIn("?cb=$GITHUB_RUN_ID-${GITHUB_RUN_ATTEMPT:-0}-$RANDOM", wf)
        self.assertIn("cmp -s \"$expected\" \"$work/$name\"", wf)
        self.assertIn("?cb=$GITHUB_RUN_ID-${GITHUB_RUN_ATTEMPT:-0}-${a}-$RANDOM", wf)
        # El tarball del flake se publica con arquitectura para no colisionar
        # entre x86_64 y aarch64; el artefacto del build conserva el nombre
        # del generador.
        self.assertIn('flake_tar="termux-${src#termux-}-${arch}-flake.tar.gz"', wf)
        self.assertIn('cp "source-flake-out/$flake_out" "$flake_tar"', wf)


if __name__ == "__main__":
    unittest.main()
