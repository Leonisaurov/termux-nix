#!/usr/bin/env python3
"""Tests de retención/auditoría de referencias y reproducibilidad histórica."""
import base64
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import remote_flake_lib as rfl  # noqa: E402

GEN = SCRIPTS / "gen-remote-flake.py"
PRUNE = SCRIPTS / "prune-snapshots.py"
PRUNE_INDEX = SCRIPTS / "prune-index.py"
AUDIT = SCRIPTS / "audit-retention.py"


def sid_for(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def state(arch: str, sid: str, nar_seed: str = "a") -> dict:
    return {
        "schema": 1, "arch": arch, "snapshot": sid,
        "generated": "2026-12-17T00:00:00Z",
        "flake": {
            "sha256": hashlib.sha256((sid + arch).encode()).hexdigest(),
            "size": 100,
            "narHash": "sha256-" + base64.b64encode(
                hashlib.sha256(nar_seed.encode()).digest()).decode(),
            "url": ("https://github.com/o/r/releases/download/"
                    f"catalog-snapshots/flake-{arch}-{sid}.tar.gz"),
        },
    }


def make_narinfo_index(base: Path, arch: str, sid: str,
                       entries: list[tuple[str, str, list[str]]]) -> Path:
    """entries: [(hash32, nar asset name, [ref_hash...])]"""
    d = base / f"idx-{arch}-{sid[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    for h, nar, refs in entries:
        url = f"https://github.com/o/r/releases/download/{nar}"
        full_refs = " ".join(f"{r}-ref" for r in refs)
        (d / f"{h}.narinfo").write_text(
            f"StorePath: /data/data/com.termux/files/usr/nix/store/{h}-pkg\n"
            f"URL: {url}\n"
            f"References: {full_refs}\n")
    tar_path = base / f"narinfo-index-{arch}-{sid}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for f in sorted(d.iterdir()):
            tf.add(f, arcname=f.name)
    return tar_path


def make_protected_index(base: Path, name: str, hashes: list[str]) -> Path:
    d = base / f"prot-{name}"
    d.mkdir(parents=True, exist_ok=True)
    for h in hashes:
        (d / f"{h}.narinfo").write_text(
            f"StorePath: /data/data/com.termux/files/usr/nix/store/{h}-pkg\n"
            "URL: https://github.com/o/r/releases/download/nar-1-0/a.nar.xz\n")
    tar_path = base / f"{name}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for f in sorted(d.iterdir()):
            tf.add(f, arcname=f.name)
    return tar_path


class RetentionAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.idxdir = self.base / "idxdir"
        self.idxdir.mkdir()

    def test_nar_compartido_por_snapshot_pinneado_no_se_poda_y_huerfano_si(self):
        sid_pin = sid_for("pinned")
        sid_old = sid_for("old")
        shared = "nar-x86_64-1-0/shared.nar.xz"
        old_only = "nar-x86_64-2-0/old-only.nar.xz"
        orphan = "nar-x86_64-3-0/orphan.nar.xz"
        # Snapshot pinneado: p1 (con dependencia p2) y URL compartida.
        make_narinfo_index(self.base, "x86_64", sid_pin, [
            ("1" * 32, shared, []),
            ("2" * 32, shared, []),
        ])
        # Snapshot antiguo (no pinneado pero retenido): p3 usa shared y p4 old.
        make_narinfo_index(self.base, "x86_64", sid_old, [
            ("3" * 32, shared, []),
            ("4" * 32, old_only, []),
        ])
        for p in (self.base / f"narinfo-index-x86_64-{sid_pin}.tar.gz",
                  self.base / f"narinfo-index-x86_64-{sid_old}.tar.gz"):
            (self.idxdir / p.name).write_bytes(p.read_bytes())
        snapshots_doc = {
            "schema": 1, "arch": "x86_64",
            "snapshots": [
                {"snapshot": sid_old, "arch": "x86_64", "generated": "1"},
                {"snapshot": sid_pin, "arch": "x86_64", "generated": "2"},
            ],
        }
        pin = rfl.make_pin("release-1", {
            "x86_64": state("x86_64", sid_pin)},
            created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "release-1.json").write_text(rfl.json_out(pin))
        assets = self.base / "assets.txt"
        assets.write_text("\n".join(sorted({shared, old_only, orphan})) + "\n")
        snap_idx = self.base / "snapshots-x86_64.json"
        snap_idx.write_text(json.dumps(snapshots_doc))
        orphans_out = self.base / "orphans.txt"
        r = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap_idx),
            "--pins-dir", str(pdir),
            "--narinfo-index-dir", str(self.idxdir),
            "--assets-file", str(assets),
            "--orphans-out", str(orphans_out),
            "--json",
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(r.stdout[r.stdout.index("\n{") + 1:])
        # El NAR compartido por el snapshot pinneado está retenido; el huérfano
        # es el único candidato a poda.
        self.assertIn(shared, report["shared_assets"])
        self.assertIn(shared, report["required_assets"])
        self.assertIn(old_only, report["required_assets"])
        self.assertTrue(report["orphans_complete"])
        self.assertEqual(report["orphan_assets"], [orphan])
        self.assertEqual(orphans_out.read_text().splitlines(), [orphan])
        self.assertNotIn(shared, orphans_out.read_text())
        # Si falta el NAR compartido, la auditoría falla (no se ignora).
        assets.write_text(orphan + "\n")
        report2 = rfl.audit_retention(
            [snapshots_doc], [(pdir / "release-1.json", pin)], [],
            narinfo_index_dir=self.idxdir,
            assets={orphan})
        self.assertFalse(report2["ok"])
        self.assertIn(shared, report2["missing_assets"])
        self.assertIn(old_only, report2["missing_assets"])

    def test_indices_ausentes_fail_closed_y_orphans_no_se_emiten(self):
        sid = sid_for("sin-indice")
        snap_doc = {"schema": 1, "arch": "x86_64",
                    "snapshots": [{"snapshot": sid, "arch": "x86_64",
                                   "generated": "1"}]}
        snap_idx = self.base / "snapshots-x86_64.json"
        snap_idx.write_text(json.dumps(snap_doc))
        assets = self.base / "assets.txt"
        assets.write_text("nar-x86_64-1-0/a.nar.xz\n")
        report = rfl.audit_retention(
            [snap_doc], [], [], narinfo_index_dir=self.idxdir,
            assets={"nar-x86_64-1-0/a.nar.xz"})
        self.assertFalse(report["ok"])
        self.assertIn(f"x86_64/{sid}", report["missing_indices"])
        self.assertFalse(report["orphans_complete"])
        # Con flag explícito se permite el índice ausente, pero NUNCA se
        # clasifica nada como huérfano podable (plan de borrado inseguro).
        report2 = rfl.audit_retention(
            [snap_doc], [], [], narinfo_index_dir=self.idxdir,
            assets={"nar-x86_64-1-0/a.nar.xz"}, allow_missing_indices=True)
        self.assertTrue(report2["ok"])
        self.assertFalse(report2["orphans_complete"])
        self.assertEqual(report2["orphan_assets"], [])
        orphans_out = self.base / "orphans.txt"
        r = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap_idx),
            "--narinfo-index-dir", str(self.idxdir),
            "--assets-file", str(assets),
            "--orphans-out", str(orphans_out),
            "--allow-missing-indices",
        ], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(orphans_out.exists())
        self.assertNotIn("PASS", r.stdout)
        # Un snapshot pinneado sin índice es error incluso con el flag.
        pin = rfl.make_pin("p", {"x86_64": state("x86_64", sid)},
                           created="2026-12-17T00:00:00Z")
        report3 = rfl.audit_retention(
            [snap_doc], [(self.base / "p.json", pin)], [],
            narinfo_index_dir=self.idxdir, assets=set(),
            allow_missing_indices=True)
        self.assertFalse(report3["ok"])
        self.assertIn(f"x86_64/{sid}", report3["missing_required_indices"])
        # Si la auditoría no está OK no se escribe --orphans-out ni hay PASS.
        sid_ok = sid_for("con-indice")
        make_narinfo_index(self.base, "x86_64", sid_ok, [
            ("5" * 32, "nar-x86_64-1-0/needed.nar.xz", [])])
        idxdir2 = self.base / "idxdir2"
        idxdir2.mkdir()
        src = self.base / f"narinfo-index-x86_64-{sid_ok}.tar.gz"
        (idxdir2 / src.name).write_bytes(src.read_bytes())
        snap_doc2 = {"schema": 1, "arch": "x86_64",
                     "snapshots": [{"snapshot": sid_ok, "arch": "x86_64",
                                    "generated": "1"}]}
        snap_idx2 = self.base / "snapshots-x86_64-2.json"
        snap_idx2.write_text(json.dumps(snap_doc2))
        assets2 = self.base / "assets2.txt"
        assets2.write_text("nar-x86_64-1-0/other.nar.xz\n")
        out2 = self.base / "orphans2.txt"
        r2 = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap_idx2),
            "--narinfo-index-dir", str(idxdir2),
            "--assets-file", str(assets2),
            "--orphans-out", str(out2),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 1)
        self.assertFalse(out2.exists())
        self.assertNotIn("PASS", r2.stdout)

    def test_prune_index_raiz_protegida_ausente_es_error(self):
        index = self.base / "index-missing"
        index.mkdir()
        (index / f"{'a' * 32}.narinfo").write_text(
            "StorePath: /nix/store/" + "a" * 32 + "-a\nURL: https://x/a\n")
        # Histórico colgante que sería podable si prune-index mutara antes de
        # validar la raíz protegida ausente.
        (index / f"{'c' * 32}.narinfo").write_text(
            "StorePath: /nix/store/" + "c" * 32 + "-c\nURL: https://x/c\n"
            "References: " + "d" * 32 + "-dep\n")
        protected = make_protected_index(
            self.base, "prot-absent", ["9" * 32])
        checkpoint = self.base / "done.tsv"
        checkpoint.write_text("")
        before = {p.name: p.read_bytes() for p in index.glob("*.narinfo")}
        r = subprocess.run([
            sys.executable, str(PRUNE_INDEX),
            "--index-dir", str(index), "--checkpoint", str(checkpoint),
            "--arch", "x86_64",
            "--protected-narinfo-index", str(protected),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no están en el índice actual", r.stderr)
        # rc=2 NO debe mutar el índice (ni siquiera podar el colgante).
        after = {p.name: p.read_bytes() for p in index.glob("*.narinfo")}
        self.assertEqual(before, after)
        self.assertTrue((index / f"{'c' * 32}.narinfo").exists())
        # Con flag explícito se permite el aviso y se poda el colgante.
        r2 = subprocess.run([
            sys.executable, str(PRUNE_INDEX),
            "--index-dir", str(index), "--checkpoint", str(checkpoint),
            "--arch", "x86_64",
            "--protected-narinfo-index", str(protected),
            "--allow-absent-protected",
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertFalse((index / f"{'c' * 32}.narinfo").exists())

    def test_missing_aggregator_pins_afecta_ok_y_cli(self):
        x86 = state("x86_64", sid_for("mpix"))
        arm = state("aarch64", sid_for("mpia"))
        _, _, meta = rfl.build_aggregator({"x86_64": x86, "aarch64": arm})
        aid = meta["id"]
        agg_url = ("https://github.com/o/r/releases/download/catalog-snapshots/"
                   f"termux-multiarch-{aid}.tar.gz")
        latest = {
            "schema": 1, "name": "termux-multiarch", "id": aid,
            "tarball": {"url": agg_url, "sha256": "b" * 64, "size": 10,
                        "narHash": "sha256-" + base64.b64encode(
                            hashlib.sha256(b"x").digest()).decode()},
            "inputs": meta["inputs"], "lock_version": 7,
        }
        latest_path = self.base / "latest.json"
        latest_path.write_text(json.dumps(latest))
        pin = rfl.make_pin("agg-pin", {}, aggregator=latest,
                           created="2026-12-17T00:00:00Z")
        pin_path = self.base / "agg-pin.json"
        pin_path.write_text(rfl.json_out(pin))
        snap_x = self.base / "snap-x.json"
        snap_a = self.base / "snap-a.json"
        for path, arch, st in ((snap_x, "x86_64", x86),
                               (snap_a, "aarch64", arm)):
            path.write_text(json.dumps({
                "schema": 1, "arch": arch,
                "snapshots": [{"snapshot": st["snapshot"], "arch": arch,
                               "generated": "1"}]}))
        report = rfl.audit_retention(
            [json.loads(snap_x.read_text()), json.loads(snap_a.read_text())],
            [(pin_path, pin)], [])
        self.assertFalse(report["ok"])
        self.assertIn(aid, report["missing_aggregator_pins"])
        r = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap_x),
            "--snapshots-index", str(snap_a),
            "--pin-file", str(pin_path),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("missing_aggregator_pins", r.stderr)
        self.assertNotIn("PASS", r.stdout)
        # Con el documento del agregador presente, la auditoría pasa.
        r2 = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap_x),
            "--snapshots-index", str(snap_a),
            "--pin-file", str(pin_path),
            "--aggregator-file", str(latest_path),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("PASS", r2.stdout)

    def test_aggregator_file_explicito_inexistente_es_error(self):
        missing = self.base / "no-existe.json"
        with self.assertRaises(rfl.FlakeError):
            rfl.load_aggregator_docs([missing])
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": []}))
        r = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(idx),
            "--aggregator-file", str(missing),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("falta documento de agregador", r.stderr)
        # prune-snapshots con --aggregator-file inexistente => rc=4.
        snap = self.base / "snap.json"
        sid = sid_for("new")
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": sid, "generated": "",
                                    "components": {}}))
        r2 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--snapshot-json", str(snap),
            "--sid", sid, "--aggregator-file", str(missing),
            "--removed-out", str(self.base / "rem.txt"),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 4, r2.stdout + r2.stderr)
        self.assertIn("falta documento de agregador", r2.stderr)

    def test_auditoria_fail_closed_pin_ausente_y_agregador_incoherente(self):
        sid_pin = sid_for("pinned-missing")
        pin = rfl.make_pin("roto", {"x86_64": state("x86_64", sid_pin)},
                           created="2026-12-17T00:00:00Z")
        doc = {"schema": 1, "arch": "x86_64", "snapshots": []}
        report = rfl.audit_retention(
            [doc], [(self.base / "roto.json", pin)], [])
        self.assertFalse(report["ok"])
        self.assertIn(f"x86_64/{sid_pin}", report["missing_pin_snapshots"])
        # Agregador que referencia un snapshot ausente.
        x86 = state("x86_64", sid_for("agg-x"))
        arm = state("aarch64", sid_for("agg-a"))
        _, _, meta = rfl.build_aggregator({"x86_64": x86, "aarch64": arm})
        report2 = rfl.audit_retention(
            [doc], [], [(self.base / "latest.json", meta)])
        self.assertFalse(report2["ok"])
        self.assertTrue(any("x86_64/" in m for m in
                            report2["missing_aggregator_snapshots"]))

    def test_pin_de_agregador_y_proteccion_en_prune_snapshots(self):
        x86 = state("x86_64", sid_for("agg-prot-x"))
        arm = state("aarch64", sid_for("agg-prot-a"))
        flake_nix, lock_text, meta = rfl.build_aggregator(
            {"x86_64": x86, "aarch64": arm})
        aid = meta["id"]
        latest = {
            "schema": 1, "name": "termux-multiarch", "id": aid,
            "generated": "2026-12-17T00:00:00Z",
            "tarball": {
                "url": ("https://github.com/o/r/releases/download/"
                        f"catalog-snapshots/termux-multiarch-{aid}.tar.gz"),
                "name": f"termux-multiarch-{aid}.tar.gz",
                "sha256": hashlib.sha256(lock_text.encode()).hexdigest(),
                "size": len(lock_text),
                "narHash": "sha256-" + base64.b64encode(
                    hashlib.sha256(flake_nix.encode()).digest()).decode(),
            },
            "inputs": meta["inputs"],
            "lock_version": 7,
        }
        latest_path = self.base / "termux-multiarch-latest.json"
        latest_path.write_text(json.dumps(latest))
        pin_path = self.base / "agg-pin.json"
        r = subprocess.run([
            sys.executable, str(GEN), "pin", "--name", "release-2026",
            "--aggregator-file", str(latest_path),
            "--created", "2026-12-17T00:00:00Z", "--out", str(pin_path),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        pin = json.loads(pin_path.read_text())
        rfl.validate_pin(pin, "release-2026")
        self.assertEqual(pin["aggregator"]["id"], aid)
        self.assertEqual(pin["snapshots"]["x86_64"]["snapshot"],
                         x86["snapshot"])
        self.assertEqual(pin["snapshots"]["aarch64"]["snapshot"],
                         arm["snapshot"])

        # prune-snapshots: el snapshot input del agregador (aunque sea antiguo
        # fuera de la ventana) se conserva; si el índice no lo contiene falla.
        old_sid = sid_for("agg-prot-x")
        entries = []
        for i in range(22):
            sid = old_sid if i == 0 else sid_for(f"entry-{i}")
            entries.append({
                "snapshot": sid, "arch": "x86_64",
                "generated": f"2026-12-{i + 1:02d}T00:00:00Z",
                "components": {}, "assets": {"snapshot.json": f"s-{i}"},
            })
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        snap = self.base / "snap.json"
        new_sid = sid_for("agg-new")
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": new_sid,
                                    "generated": "2026-12-31T00:00:00Z",
                                    "components": {}}))
        removed = self.base / "removed.txt"
        r2 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "5",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--aggregator-file", str(latest_path),
            "--removed-out", str(removed),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        kept = [e["snapshot"] for e in
                json.loads(idx.read_text())["snapshots"]]
        self.assertIn(old_sid, kept)
        self.assertIn(new_sid, kept)
        self.assertIn(aid, json.loads(idx.read_text())["aggregators"])
        # Agregador que apunta a un snapshot ausente => rc 4 fail-closed.
        bad = json.loads(json.dumps(latest))
        bad["inputs"]["x86_64"]["snapshot"] = sid_for("absent")
        bad_path = self.base / "bad-latest.json"
        bad_path.write_text(json.dumps(bad))
        r4 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "5",
            "--snapshot-json", str(snap), "--sid", sid_for("another"),
            "--aggregator-file", str(bad_path),
            "--removed-out", str(removed),
        ], capture_output=True, text=True)
        self.assertEqual(r4.returncode, 4, r4.stderr)

    def test_prune_index_protege_cierre_de_snapshot_retenido(self):
        index = self.base / "index"
        index.mkdir()

        def write(h, refs=()):
            (index / f"{h}.narinfo").write_text(
                "StorePath: /data/data/com.termux/files/usr/nix/store/"
                f"{h}-pkg\nURL: https://example.invalid/{h}.nar\n"
                f"References: {' '.join(r + '-dep' for r in refs)}\n")
        write("a" * 32, ["b" * 32])        # raíz retenida -> dependencia
        write("b" * 32)
        write("c" * 32, ["f" * 32])        # histórico colgante
        write("d" * 32, ["c" * 32])        # histórico que lo referencia
        protected = make_protected_index(self.base, "snap-old", ["a" * 32])
        checkpoint = self.base / "done.tsv"
        checkpoint.write_text("")
        r = subprocess.run([
            sys.executable, str(PRUNE_INDEX),
            "--index-dir", str(index), "--checkpoint", str(checkpoint),
            "--arch", "x86_64",
            "--protected-narinfo-index", str(protected),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for h in ("a" * 32, "b" * 32):
            self.assertTrue((index / f"{h}.narinfo").exists(),
                            f"path protegido {h} no debe podarse")
        for h in ("c" * 32, "d" * 32):
            self.assertFalse((index / f"{h}.narinfo").exists(),
                             f"huérfano {h} debe podarse")
        # Si el cierre de la raíz protegida está roto => error (no se poda ni
        # se ignora).
        (index / f"{'b' * 32}.narinfo").unlink()
        r2 = subprocess.run([
            sys.executable, str(PRUNE_INDEX),
            "--index-dir", str(index), "--checkpoint", str(checkpoint),
            "--arch", "x86_64",
            "--protected-narinfo-index", str(protected),
        ], capture_output=True, text=True)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("referencias sin narinfo", r2.stderr)

    def test_json_out_puro_y_error_temprano(self):
        snap = self.base / "vacio.json"
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshots": []}))
        out = self.base / "report.json"
        r = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(snap),
            "--json-out", str(out),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc = json.loads(out.read_text())
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["retained"], {"x86_64": [], "aarch64": []})
        # Salida temprana (índice ilegible) también deja JSON diagnóstico.
        err_out = self.base / "error.json"
        r2 = subprocess.run([
            sys.executable, str(AUDIT),
            "--snapshots-index", str(self.base / "no-existe.json"),
            "--json-out", str(err_out),
        ], capture_output=True, text=True)
        self.assertNotEqual(r2.returncode, 0)
        err = json.loads(err_out.read_text())
        self.assertFalse(err["ok"])
        self.assertTrue(err["errors"])

class HistoricalSelectorTests(unittest.TestCase):
    def test_selector_solo_paquetes_expuestos_y_omite_path_materializado(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        ci = (ROOT / "ci" / "flake-remote-official.sh").read_text()
        marker = 'diff_line=$(python3 - "$cur_flake" "$cand_flake" "$store_dir" <<\'PY\'\n'
        start = ci.index(marker) + len(marker)
        code = ci[start:ci.index("\nPY\n)", start)]

        def catalog_tar(name, packages):
            d = base / name
            d.mkdir()
            (d / "catalog.json").write_text(json.dumps({"packages": packages}))
            tar_path = base / f"{name}.tar.gz"
            with tarfile.open(tar_path, "w:gz") as tf:
                tf.add(d / "catalog.json", arcname="./catalog.json")
            return tar_path

        old_ruff = str(base / "store" / "old-ruff")
        new_ruff = str(base / "store" / "new-ruff")
        old_path = str(base / "store" / "old-acr")
        new_path = str(base / "store" / "new-acr")
        cur = catalog_tar("cur", {
            "ruff": {"attr": "ruff", "aptName": "ruff",
                     "version": "0.17.8", "outPath": new_ruff},
            "acr": {"attr": "acr", "aptName": "acr",
                    "version": "2.3.0", "outPath": new_path},
        })
        # El flake antiguo expande ruff 0.17.7; acr no está expuesto.
        old = catalog_tar("old", {
            "ruff": {"attr": "ruff", "aptName": "ruff",
                     "version": "0.17.7", "outPath": old_ruff},
        })
        r = subprocess.run(
            [sys.executable, "-", str(cur), str(old), str(base / "store")],
            input=code, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        fields = r.stdout.strip().split("\t")
        self.assertEqual(fields[0], "ruff")
        self.assertEqual(fields[1:5], ["0.17.7", "0.17.8", old_ruff, new_ruff])
        self.assertEqual(fields[5], "ruff")
        # Un paquete no expuesto en el flake antiguo (acr) nunca se elige.
        self.assertNotIn("acr", r.stdout)
        # Si el path antiguo ya está materializado, no es candidato limpio.
        (base / "store").mkdir(exist_ok=True)
        Path(old_ruff).mkdir(parents=True)
        r2 = subprocess.run(
            [sys.executable, "-", str(cur), str(old), str(base / "store")],
            input=code, capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout.strip(), "")


class AggregatorCoherenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_update_independiente_conmuta_y_validate_detecta_tamper(self):
        x86a, arma = state("x86_64", sid_for("a-x")), state("aarch64", sid_for("a-a"))
        x86b, armb = state("x86_64", sid_for("b-x"), "b"), state("aarch64", sid_for("b-a"), "b")
        out_a = self.base / "a"
        out_b = self.base / "b"
        rfl.write_aggregator(out_a, {"x86_64": x86a, "aarch64": arma})
        rfl.write_aggregator(out_b, {"x86_64": x86a, "aarch64": arma})
        rfl.update_aggregator(out_a, "x86_64", x86b)
        rfl.update_aggregator(out_a, "aarch64", armb)
        rfl.update_aggregator(out_b, "aarch64", armb)
        rfl.update_aggregator(out_b, "x86_64", x86b)
        self.assertEqual((out_a / "flake.lock").read_bytes(),
                         (out_b / "flake.lock").read_bytes())
        self.assertEqual((out_a / "flake.nix").read_bytes(),
                         (out_b / "flake.nix").read_bytes())
        self.assertEqual(
            json.loads((out_a / "remote-flake.json").read_text())["id"],
            json.loads((out_b / "remote-flake.json").read_text())["id"])
        res = rfl.validate_aggregator_dir(out_a)
        self.assertEqual(res["snapshots"]["x86_64"], x86b["snapshot"])
        self.assertEqual(res["snapshots"]["aarch64"], armb["snapshot"])
        # CLI validate OK.
        r = subprocess.run([sys.executable, str(GEN), "validate",
                            "--dir", str(out_a)], capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        # Lock manipulado => FlakeError y rc 1.
        lock = json.loads((out_a / "flake.lock").read_text())
        lock["nodes"]["x86_64"]["locked"]["narHash"] = "sha256-" + base64.b64encode(
            b"\0" * 32).decode()
        (out_a / "flake.lock").write_text(json.dumps(lock))
        with self.assertRaises(rfl.FlakeError):
            rfl.validate_aggregator_dir(out_a)
        r2 = subprocess.run([sys.executable, str(GEN), "validate",
                             "--dir", str(out_a)], capture_output=True,
                            text=True)
        self.assertEqual(r2.returncode, 1)


class StaticRetentionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ci = (ROOT / "ci" / "flake-remote-official.sh").read_text()
        cls.publish = (ROOT / "scripts" / "publish-cache.sh").read_text()
        cls.wf_remote = (ROOT / ".github" / "workflows" /
                         "remote-flake.yml").read_text()
        cls.wf_publish = (ROOT / ".github" / "workflows" /
                          "publish.yml").read_text()

    def test_ci_prueba_version_distinta_git_https_y_coherencia(self):
        c = self.ci
        for needle in (
                "par histórico con versión distinta",
                "recuperación histórica exacta",
                "snapshot antiguo",
                "no sustituibles entre sí",
                "flake-x86_64-$sid_x86.tar.gz",
                "narinfo-index-x86_64-$diff_sid.tar.gz",
                "flake-x86_64-$diff_sid.tar.gz",
                "git+https:// explícito",
                "git+https://github.com/NixOS/templates",
                "FLAKE_REMOTE_GIT_HTTPS_REPO",
                "input git+https",
                "agregador vigente coherente",
                "agregador extraído coherente",
                "gen-remote-flake.py\" validate",
                "tarball agregador sin firma",
                "RESULTADO: FAILS=$fails SKIPS=$skips"):
            self.assertIn(needle, c)
        # La selección compara solo paquetes EXPUESTOS (catalog.json) en ambos
        # flakes y recorre TODOS los snapshots retenidos (sin tope de 12).
        self.assertIn("Recorre TODOS los snapshots retenidos", c)
        self.assertNotIn("-le 12", c)
        self.assertNotIn("catalog-x86_64-$sid_x86.tsv", c)
        self.assertNotIn("catalog-x86_64-$candidate.tsv", c)
        self.assertIn('for candidate in "${old_sids[@]}"; do', c)
        self.assertIn("def load_exposed(path):", c)
        self.assertIn('data.get("packages")', c)
        self.assertIn("catalog.json", c)
        self.assertIn("expuesto en ambos flakes", c)
        self.assertIn("$tmp/old-flake.tar.gz", c)
        self.assertIn("candidate-flake-x86-$candidate.tar.gz", c)
        self.assertIn("diff_flake_tar=$cand_flake", c)
        # Fix 5316e81: no expandir $snap dentro del mismo `local`.
        self.assertIn("local snap sig rc=0 src=0 sha size", c)
        self.assertIn("snap=$tmp/snap-$arch-$sid.json", c)
        # El lock histórico del par de versiones exige narHash=NAR y el
        # flake antiguo queda atado al snapshot firmado.
        self.assertIn('diff_expected_nar=$(python3', c)
        self.assertIn("verify_signed_snapshot_flake", c)
        self.assertIn("snapshot histórico $diff_sid firmado coincide con flake antiguo", c)
        # ssv_rc=2 (red) no deja continuar la sección ni emitir PASS parcial.
        self.assertIn("if [ \"$ssv_rc\" -eq 0 ]; then", c)
        self.assertIn("no verificable por red/rate limit (sin PASS parcial)", c)
        self.assertIn("recuperación histórica exacta de $diff_pkg $old_ver omitida", c)
        # 404/asset esperado ausente => FAIL; red/rate limit => SKIP honesto.
        self.assertIn("fetch_asset_probe", c)
        self.assertIn("asset esperado ausente (HTTP 404/410)", c)
        self.assertIn("coherencia verificada: {checked} referencias state/snapshot en ambas arquitecturas", c)
        self.assertIn("sin PASS parcial", c)
        self.assertIn("curl -sSL --retry 2", c)

    def test_publicacion_protege_agregador_vigente_y_scripts_validados(self):
        for needle in (
                "--aggregator-file",
                "retained-aggregator-latest.json",
                "protección de retención",
                "prune-snapshots.py",
                "--protected-narinfo-index",
                "prune-index-protected",
                "protect_sids",
                "falta $pname archivado para el snapshot retenido"):
            self.assertIn(needle, self.publish)
        for wf in (self.wf_remote, self.wf_publish):
            self.assertIn("tests.test_remote_flake", wf)
            self.assertIn("tests.test_snapshot_update", wf)
        self.assertIn("tests.test_retention_audit", self.wf_remote)
        self.assertIn("tests.test_retention_audit", self.wf_publish)
        # audit-retention.py se invoca realmente en el workflow remoto.
        self.assertIn("scripts/audit-retention.py", self.wf_remote)
        self.assertIn("ci/audit-retention-download.sh", self.wf_remote)
        self.assertIn("--allow-missing-indices", self.wf_remote)
        dl = (ROOT / "ci" / "audit-retention-download.sh").read_text()
        self.assertIn("narinfo-index-$arch-$sid.tar.gz", dl)
        self.assertIn("snapshots-$arch.json", dl)
        self.assertIn("python3", self.wf_remote)
        # Fallo/rate-limit de gh api al listar pins NO se confunde con lista
        # vacía: distingue 404 FAIL y red/rate-limit SKIP (exit 3).
        self.assertIn("no se pudo listar assets de $pin_tag por red/rate limit", dl)
        self.assertIn("Release $pin_tag inexistente al listar pins remotos", dl)
        # prune-index valida la raíz protegida ausente antes de mutar.
        prune_index = (ROOT / "scripts" / "prune-index.py").read_text()
        self.assertIn("if absent_protected_roots and not allow_absent_protected:", prune_index)

    def test_scripts_nuevos_compilan_y_bash_sintaxis(self):
        for rel in ("scripts/audit-retention.py",):
            r = subprocess.run([sys.executable, "-m", "py_compile",
                                str(ROOT / rel)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        for rel in ("ci/flake-remote-official.sh",
                    "ci/audit-retention-download.sh",
                    "scripts/publish-cache.sh"):
            r = subprocess.run(["bash", "-n", str(ROOT / rel)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{rel}: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
