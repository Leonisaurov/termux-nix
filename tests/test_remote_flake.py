#!/usr/bin/env python3
"""Tests offline del flake remoto oficial multiarch, pins y poda (M16)."""
import base64
import hashlib
import json
import os
import shutil
import struct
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
VERIFY = SCRIPTS / "verify-pins.py"


def sri(data: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def manual_nar_empty_dir() -> bytes:
    def s(b: bytes) -> bytes:
        out = struct.pack("<Q", len(b)) + b
        return out + b"\0" * ((-len(b)) % 8)
    return (s(b"nix-archive-1") + s(b"(") + s(b"type") + s(b"directory")
            + s(b")"))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_flake_tar(base: Path, name: str, body: str) -> tuple[Path, str]:
    d = base / name
    (d / "templates" / "default").mkdir(parents=True, exist_ok=True)
    (d / "flake.nix").write_text(body)
    (d / "templates" / "default" / "flake.nix").write_text("{ }\n")
    tar_path = base / f"{name}.tar.gz"
    subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                    "--group=0", "--numeric-owner", "-czf", str(tar_path),
                    "-C", str(d), "."], check=True)
    return tar_path, sha256_file(tar_path)


def make_snapshot(base: Path, arch: str, tar_path: Path, generated: str,
                  sid_seed: str) -> tuple[Path, str]:
    sha = sha256_file(tar_path)
    size = tar_path.stat().st_size
    components = {"termux-flake.tar.gz": {"sha256": sha, "size": size}}
    canonical = {"arch": arch, "components": {
        k: {"sha256": v["sha256"], "size": v["size"]}
        for k, v in sorted(components.items())}}
    sid = hashlib.sha256(json.dumps(
        canonical, sort_keys=True, separators=(",", ":")).encode(),
    ).hexdigest() if not sid_seed else hashlib.sha256(
        (sid_seed + arch).encode()).hexdigest()
    # Para que el estado valide el sha del tar, components debe contener el
    # sha real; el sid puede ser cualquiera de 64 hex (se usa seed).
    snap = {"schema": 1, "arch": arch, "snapshot": sid,
            "generated": generated, "components": components}
    p = base / f"snapshot-{arch}-{sid[:12]}.json"
    p.write_text(json.dumps(snap, sort_keys=True))
    return p, sid


class NarHashTests(unittest.TestCase):
    def test_nar_empty_dir_coincide_con_serializacion_manual(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "empty"
            d.mkdir()
            expected = sri(manual_nar_empty_dir())
            self.assertEqual(rfl.nar_hash_tree(d), expected)

    def test_nar_tar_igual_que_directorio_y_sensible_a_bits(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            d = base / "tree"
            (d / "sub").mkdir(parents=True)
            (d / "a.txt").write_text("hola\n")
            (d / "sub" / "b").write_bytes(b"\x00\x01/bin")
            os.symlink("../a.txt", d / "sub" / "link")
            nar_dir = rfl.nar_hash_tree(d)
            tar_path = base / "t.tar.gz"
            subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                            "--group=0", "--numeric-owner", "-czf",
                            str(tar_path), "-C", str(base), "tree"],
                           check=True)
            # El tar tiene un único directorio raíz dentro: comparar contra él.
            d2 = base / "tree2"
            shutil.copytree(d, d2, symlinks=True)
            tar2 = base / "t2.tar.gz"
            subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                            "--group=0", "--numeric-owner", "-czf",
                            str(tar2), "-C", str(d), "."], check=True)
            self.assertEqual(rfl.nar_hash_tar(tar2), nar_dir)
            self.assertNotEqual(rfl.nar_hash_tar(tar_path), nar_dir)
            # Bit ejecutable cambia el NAR.
            os.chmod(d / "a.txt", 0o755)
            self.assertNotEqual(rfl.nar_hash_tree(d), nar_dir)

    def test_cli_nar_hash_directorio_y_tar(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tar_path, _ = make_flake_tar(base, "f", "{ outputs = _: {}; }\n")
            d = base / "f"
            r1 = subprocess.run([sys.executable, str(GEN), "nar-hash",
                                 str(d)], capture_output=True, text=True,
                                check=True)
            r2 = subprocess.run([sys.executable, str(GEN), "nar-hash",
                                 str(tar_path)], capture_output=True,
                                text=True, check=True)
            self.assertEqual(r1.stdout.strip(), r2.stdout.strip())
            self.assertTrue(r1.stdout.startswith("sha256-"))


class RemoteFlakeGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def make_states(self, stamp="v1"):
        x86_tar, _ = make_flake_tar(self.base, f"x86-{stamp}",
                                    f'{{ outputs = _: "{stamp}-x86"; }}\n')
        arm_tar, _ = make_flake_tar(self.base, f"arm-{stamp}",
                                    f'{{ outputs = _: "{stamp}-arm"; }}\n')
        x86_snap, x86_sid = make_snapshot(self.base, "x86_64", x86_tar,
                                          f"2026-12-17T00:00:0{stamp[-1]}Z",
                                          f"seed-x86-{stamp}")
        arm_snap, arm_sid = make_snapshot(self.base, "aarch64", arm_tar,
                                          f"2026-12-17T00:00:0{stamp[-1]}Z",
                                          f"seed-arm-{stamp}")
        x86_state = rfl.make_state("x86_64", x86_snap, x86_tar,
                                   "Leonisaurov/termux-nix")
        arm_state = rfl.make_state("aarch64", arm_snap, arm_tar,
                                   "Leonisaurov/termux-nix")
        return x86_state, arm_state

    def test_state_urls_inmutables_y_error_si_sha_no_coincide(self):
        x86_tar, _ = make_flake_tar(self.base, "x", "{ outputs = _: {}; }\n")
        snap, sid = make_snapshot(self.base, "x86_64", x86_tar,
                                  "2026-12-17T00:00:00Z", "seed")
        state = rfl.make_state("x86_64", snap, x86_tar,
                               "Leonisaurov/termux-nix")
        self.assertEqual(state["snapshot"], sid)
        self.assertEqual(state["flake"]["narHash"], rfl.nar_hash_tar(x86_tar))
        self.assertIn(f"flake-x86_64-{sid}.tar.gz", state["flake"]["url"])
        self.assertTrue(state["flake"]["url"].startswith(
            "https://github.com/Leonisaurov/termux-nix/releases/download/"
            "catalog-snapshots/"))
        # Plantilla de mirror configurable (B14), pero debe ser inmutable.
        state2 = rfl.make_state(
            "x86_64", snap, x86_tar, "r",
            template="https://mirror.example/cache/{arch}/flake-{arch}-{sid}.tar.gz")
        self.assertEqual(
            state2["flake"]["url"],
            f"https://mirror.example/cache/x86_64/flake-x86_64-{sid}.tar.gz")
        with self.assertRaises(rfl.FlakeError):
            rfl.format_flake_url("r", "x86_64", sid, "https://x/flake.tar.gz")
        # sha256 del tar debe coincidir con snapshot.json.
        bad = self.base / "bad-snap.json"
        data = json.loads(snap.read_text())
        data["components"]["termux-flake.tar.gz"]["sha256"] = "0" * 64
        bad.write_text(json.dumps(data))
        with self.assertRaises(rfl.FlakeError):
            rfl.make_state("x86_64", bad, x86_tar, "r")

    def test_agregador_inputs_inmutables_lock_narhash_y_outputs(self):
        x86, arm = self.make_states("v1")
        out = self.base / "agg"
        meta = rfl.write_aggregator(out, {"x86_64": x86, "aarch64": arm})
        flake = (out / "flake.nix").read_text()
        lock = json.loads((out / "flake.lock").read_text())
        self.assertIn(f'x86_64.url = "{x86["flake"]["url"]}";', flake)
        self.assertIn(f'aarch64.url = "{arm["flake"]["url"]}";', flake)
        for needle in (
            'packages."x86_64-android"',
            'packages."aarch64-android"',
            'legacyPackages."x86_64-android"',
            'apps."aarch64-android"',
            'checks."x86_64-android"',
            'devShells."aarch64-android"',
            "templates = x86_64.templates;",
            "lib.termuxpkgs",
            "termuxpkgsBySystem",
            '"aarch64-android" = aarch64.lib.termuxpkgs;',
        ):
            self.assertIn(needle, flake)
        self.assertNotIn("builtins.currentSystem", flake)
        self.assertNotIn("nixpkgs", flake)
        self.assertNotIn("glibc", flake)
        self.assertEqual(lock["version"], 7)
        self.assertEqual(lock["root"], "root")
        self.assertEqual(lock["nodes"]["root"]["inputs"],
                         {"x86_64": "x86_64", "aarch64": "aarch64"})
        for arch, st in (("x86_64", x86), ("aarch64", arm)):
            node = lock["nodes"][arch]
            self.assertEqual(node["locked"]["type"], "tarball")
            self.assertEqual(node["locked"]["url"], st["flake"]["url"])
            self.assertEqual(node["locked"]["narHash"],
                             st["flake"]["narHash"])
            self.assertEqual(node["original"],
                             {"type": "tarball", "url": st["flake"]["url"]})
        self.assertEqual(len(meta["id"]), 64)
        # Determinista: misma entrada => mismo id y mismos bytes.
        out2 = self.base / "agg2"
        meta2 = rfl.write_aggregator(out2, {"x86_64": x86, "aarch64": arm})
        self.assertEqual(meta["id"], meta2["id"])
        self.assertEqual((out / "flake.lock").read_bytes(),
                         (out2 / "flake.lock").read_bytes())

    def test_update_independiente_una_arquitectura(self):
        x86a, arma = self.make_states("v1")
        x86b, armb = self.make_states("v2")
        out = self.base / "agg"
        rfl.write_aggregator(out, {"x86_64": x86a, "aarch64": arma})
        old_flake = (out / "flake.nix").read_text()
        old_lock = json.loads((out / "flake.lock").read_text())
        rfl.update_aggregator(out, "aarch64", armb)
        new_flake = (out / "flake.nix").read_text()
        new_lock = json.loads((out / "flake.lock").read_text())
        self.assertIn(x86a["flake"]["url"], new_flake)
        self.assertIn(armb["flake"]["url"], new_flake)
        self.assertNotIn(arma["flake"]["url"], new_flake)
        self.assertEqual(old_lock["nodes"]["x86_64"],
                         new_lock["nodes"]["x86_64"])
        self.assertNotEqual(old_lock["nodes"]["aarch64"],
                            new_lock["nodes"]["aarch64"])
        self.assertEqual(new_lock["nodes"]["aarch64"]["locked"]["narHash"],
                         armb["flake"]["narHash"])
        # Actualizar solo x86 deja aarch64 intacto.
        rfl.update_aggregator(out, "x86_64", x86b)
        lock2 = json.loads((out / "flake.lock").read_text())
        self.assertEqual(new_lock["nodes"]["aarch64"],
                         lock2["nodes"]["aarch64"])
        self.assertEqual(lock2["nodes"]["x86_64"]["locked"]["url"],
                         x86b["flake"]["url"])
        self.assertNotEqual(old_flake, (out / "flake.nix").read_text())

    def test_cli_generate_update_latest_y_estado_invalido(self):
        x86, arm = self.make_states("v1")
        x86b, _ = self.make_states("v2")
        xf = self.base / "x86.json"
        af = self.base / "arm.json"
        xbf = self.base / "x86b.json"
        xf.write_text(rfl.json_out(x86))
        af.write_text(rfl.json_out(arm))
        xbf.write_text(rfl.json_out(x86b))
        out = self.base / "agg"
        r = subprocess.run([sys.executable, str(GEN), "generate",
                            "--x86-state", str(xf), "--aarch-state", str(af),
                            "--out-dir", str(out)], capture_output=True,
                           text=True, check=True)
        meta = json.loads(r.stdout)
        self.assertEqual(meta["id"], json.loads(
            (out / "remote-flake.json").read_text())["id"])
        subprocess.run([sys.executable, str(GEN), "update", "--dir", str(out),
                        "--arch", "aarch64", "--state", str(af),
                        "--flake-url-template",
                        "https://m.example/{arch}/flake-{arch}-{sid}.tar.gz"],
                       capture_output=True, text=True, check=True)
        # Plantilla sin repo: el estado debe seguir siendo válido.
        lock = json.loads((out / "flake.lock").read_text())
        self.assertIn("https://m.example/aarch64/flake-aarch64-",
                      lock["nodes"]["aarch64"]["locked"]["url"])
        # generar latest desde el tar determinista.
        tar_path = self.base / "agg.tar.gz"
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf", str(tar_path),
                        "-C", str(out), "."], check=True)
        latest_path = self.base / "latest.json"
        subprocess.run([sys.executable, str(GEN), "latest", "--dir", str(out),
                        "--tar", str(tar_path), "--repo", "o/r",
                        "--out", str(latest_path)], capture_output=True,
                       text=True, check=True)
        latest = json.loads(latest_path.read_text())
        self.assertEqual(latest["name"], "termux-multiarch")
        self.assertEqual(latest["tarball"]["sha256"], sha256_file(tar_path))
        self.assertEqual(latest["tarball"]["narHash"],
                         rfl.nar_hash_tar(tar_path))
        self.assertIn(f"termux-multiarch-{latest['id']}.tar.gz",
                      latest["tarball"]["url"])
        # Estado con URL no inmutable (sin sid) se rechaza.
        badstate = json.loads(json.dumps(x86))
        badstate["flake"]["url"] = "https://x/latest.tar.gz"
        with self.assertRaises(rfl.FlakeError):
            rfl.validate_state(badstate, "x86_64")


class PinAndPruneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def _state(self, arch: str, sid: str, url: str | None = None) -> dict:
        return {
            "schema": 1, "arch": arch, "snapshot": sid,
            "generated": "2026-12-17T00:00:00Z",
            "flake": {
                "sha256": "a" * 64, "size": 10,
                "narHash": "sha256-" + base64.b64encode(
                    bytes(range(32))).decode(),
                "url": url or (
                    f"https://github.com/o/r/releases/download/"
                    f"catalog-snapshots/flake-{arch}-{sid}.tar.gz"),
            },
        }

    def _entries(self, n: int, arch: str = "x86_64") -> list[dict]:
        out = []
        for i in range(n):
            sid = hashlib.sha256(f"{arch}-{i}".encode()).hexdigest()
            out.append({
                "snapshot": sid, "arch": arch,
                "generated": f"2026-12-{i + 1:02d}T00:00:00Z",
                "components": {},
                "assets": {k: f"{k}-{arch}-{sid}" for k in (
                    "snapshot.json", "catalog.tsv", "termux-flake.tar.gz",
                    "manifest.json", "nix-cache-info", "narinfo-index.tar.gz")},
            })
        return out

    def test_pin_schema_validez_y_caducidad(self):
        sid = "a" * 64
        doc = rfl.make_pin("mi-release", {
            "x86_64": self._state("x86_64", sid)}, description="d",
            created="2026-12-17T00:00:00Z", expires="2027-01-01")
        rfl.validate_pin(doc, "mi-release")
        docs = [(self.base / "pins" / "mi-release.json", doc)]
        self.assertEqual(rfl.active_pin_sids(docs, "x86_64",
                                             today="2026-12-20"),
                         {sid: ["mi-release"]})
        self.assertEqual(rfl.active_pin_sids(docs, "x86_64",
                                             today="2027-02-01"), {})
        self.assertEqual(rfl.active_pin_sids(docs, "aarch64"), {})
        # Validaciones fail-closed.
        bad = json.loads(json.dumps(doc))
        bad["snapshots"]["x86_64"]["snapshot"] = "short"
        with self.assertRaises(rfl.FlakeError):
            rfl.validate_pin(bad)
        bad2 = json.loads(json.dumps(doc))
        bad2["snapshots"]["x86_64"]["flake"]["narHash"] = "sha256-x"
        # sha256-x sí empieza por sha256-; acortar URL sin sid es el error.
        bad2["snapshots"]["x86_64"]["flake"]["url"] = "https://x/flake.tar.gz"
        with self.assertRaises(rfl.FlakeError):
            rfl.validate_pin(bad2)
        # Duplicado por nombre.
        p = self.base / "pins"
        p.mkdir()
        (p / "a.json").write_text(rfl.json_out(doc))
        (p / "b.json").write_text(rfl.json_out(doc))
        with self.assertRaises(rfl.FlakeError):
            rfl.load_pins([p / "a.json", p / "b.json"])

    def test_prune_conserva_pins_y_poda_ventana(self):
        entries = self._entries(22)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps(
            {"schema": 1, "arch": "x86_64", "retention": 20,
             "snapshots": entries}, sort_keys=True))
        pinned_entry = entries[0]
        pin = rfl.make_pin("permanente", {"x86_64": self._state(
            "x86_64", pinned_entry["snapshot"])},
            created="2026-12-17T00:00:00Z", expires=None)
        pins_dir = self.base / "pins"
        pins_dir.mkdir()
        (pins_dir / "permanente.json").write_text(rfl.json_out(pin))
        new_sid = "b" * 64
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "snapshot": new_sid,
            "generated": "2026-12-31T00:00:00Z",
            "components": {}}))
        removed = self.base / "removed.txt"
        r = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--pins-dir", str(pins_dir), "--removed-out", str(removed),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(idx.read_text())
        sids = [e["snapshot"] for e in out["snapshots"]]
        self.assertIn(pinned_entry["snapshot"], sids)
        self.assertIn(new_sid, sids)
        # Ventana: 20 sin pins + el pin = 21 (los pins no consumen la ventana;
        # se poda 2 de los no pinneados antiguos).
        self.assertEqual(len(sids), 21)
        self.assertNotIn(entries[1]["snapshot"], sids)
        self.assertNotIn(entries[2]["snapshot"], sids)
        self.assertIn(entries[3]["snapshot"], sids)
        self.assertEqual(out["pins"], ["permanente"])
        removed_lines = removed.read_text().splitlines()
        self.assertTrue(any(e["snapshot"] in name for name in removed_lines
                            for e in entries[1:3]))
        self.assertTrue(all(name.startswith("catalog-snapshots\t")
                            for name in removed_lines))
        # Pin caducado deja de proteger.
        (pins_dir / "permanente.json").write_text(rfl.json_out(
            {**pin, "expires": "2020-01-01"}))
        r2 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", "c" * 64,
            "--pins-dir", str(pins_dir), "--removed-out", str(removed),
            "--today", "2026-12-31",
        ], capture_output=True, text=True)
        # c*64 no estaba; el índice tiene 22 entradas; ahora se poda el pin
        # caducado (más antiguo) junto con otras 2.
        self.assertEqual(r2.returncode, 0, r2.stderr)
        sids2 = [e["snapshot"] for e in json.loads(idx.read_text())["snapshots"]]
        self.assertNotIn(pinned_entry["snapshot"], sids2)

    def test_prune_fail_closed_pin_ausente_y_rc3_idempotente(self):
        entries = self._entries(3)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        missing_pin = rfl.make_pin("roto", {"x86_64": self._state(
            "x86_64", "f" * 64)}, created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "roto.json").write_text(rfl.json_out(missing_pin))
        snap = self.base / "snap.json"
        new_sid = "d" * 64
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": new_sid, "generated": "",
                                    "components": {}}))
        r = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--pins-dir", str(pdir),
            "--removed-out", str(self.base / "r.txt"),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("pin vigente referencia snapshot ausente", r.stderr)
        # rc=3: nodo existente no cambia el índice.
        before = idx.read_bytes()
        r3 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", entries[0]["snapshot"],
            "--removed-out", str(self.base / "r3.txt"),
        ], capture_output=True, text=True)
        self.assertEqual(r3.returncode, 3, r3.stderr)
        self.assertEqual(idx.read_bytes(), before)
        # rc=2: índice corrupto no se sobrescribe.
        bad = self.base / "bad.json"
        bad.write_text("{corrupt")
        r2 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(bad),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--removed-out", str(self.base / "r2.txt"),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 2, r2.stderr)
        self.assertEqual(bad.read_text(), "{corrupt")

    def test_gen004_rerun_snapshot_existente_verifica_nars(self):
        entries = self._entries(2)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        sid = entries[0]["snapshot"]
        pin = rfl.make_pin("p", {"x86_64": self._state("x86_64", sid)},
                           created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "p.json").write_text(rfl.json_out(pin))
        idxdir = self.base / "idx"
        idxdir.mkdir()
        url = ("https://github.com/o/r/releases/download/nar-x86_64-1-0/"
               "a.nar.xz")
        self._narinfo_tar(idxdir / f"narinfo-index-x86_64-{sid}.tar.gz",
                          [url], sid)
        assets = self.base / "assets.txt"
        assets.write_text("nar-x86_64-1-0/a.nar.xz\n")
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": sid, "generated": "",
                                    "components": {}}))
        before = idx.read_bytes()
        rem = self.base / "rem.txt"
        base_cmd = [
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "20",
            "--snapshot-json", str(snap), "--sid", sid,
            "--pins-dir", str(pdir), "--removed-out", str(rem),
            "--verify-nars", "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets),
        ]
        # Re-run con NAR disponible: rc=3, índice intacto, removed vacío.
        r = subprocess.run(base_cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(idx.read_bytes(), before)
        self.assertEqual(rem.read_text(), "")
        # Re-run con NAR ausente: antes se devolvía 3 sin verificar; ahora 5.
        assets.write_text("nar-x86_64-1-0/otro.nar.xz\n")
        r5 = subprocess.run(base_cmd, capture_output=True, text=True)
        self.assertEqual(r5.returncode, 5, r5.stdout + r5.stderr)
        self.assertEqual(idx.read_bytes(), before)
        # Falta el índice de narinfos: también falla cerrado en re-run.
        assets.write_text("nar-x86_64-1-0/a.nar.xz\n")
        (idxdir / f"narinfo-index-x86_64-{sid}.tar.gz").unlink()
        r5b = subprocess.run(base_cmd, capture_output=True, text=True)
        self.assertEqual(r5b.returncode, 5, r5b.stdout + r5b.stderr)
        self.assertEqual(idx.read_bytes(), before)

    def test_gen005_retencion_negativa_rechazada_sin_mutar(self):
        entries = self._entries(3)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        before = idx.read_bytes()
        new_sid = "9" * 64
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": new_sid,
                                    "generated": "2026-12-31T00:00:00Z",
                                    "components": {}}))
        rem = self.base / "rem-neg.txt"
        r = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "-1",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--removed-out", str(rem),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("retención negativa", r.stderr)
        self.assertEqual(idx.read_bytes(), before)
        self.assertFalse(rem.exists())
        # API directa: también rechaza antes de tocar el índice.
        sys.path.insert(0, str(ROOT / "scripts"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("prune_snapshots", PRUNE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with self.assertRaises(ValueError):
            mod.prune(idx, "x86_64", -1, json.loads(snap.read_text()),
                      new_sid, [])
        self.assertEqual(idx.read_bytes(), before)

    def test_gen005_retencion_cero_conserva_pins_y_poda_no_pinneados(self):
        entries = self._entries(3)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        pinned_sid = entries[0]["snapshot"]
        pin = rfl.make_pin("p", {"x86_64": self._state("x86_64",
                                                       pinned_sid)},
                           created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "p.json").write_text(rfl.json_out(pin))
        new_sid = "8" * 64
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": new_sid,
                                    "generated": "2026-12-31T00:00:00Z",
                                    "components": {}}))
        rem = self.base / "rem0.txt"
        r = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "0",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--pins-dir", str(pdir), "--removed-out", str(rem),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(idx.read_text())
        self.assertEqual([e["snapshot"] for e in out["snapshots"]],
                         [pinned_sid])
        self.assertTrue(rem.read_text().strip())
        self.assertNotIn(pinned_sid, rem.read_text())

    def _narinfo_tar(self, path: Path, urls: list[str], sid: str) -> None:
        d = self.base / f"idx-{sid[:8]}"
        d.mkdir(exist_ok=True)
        h = hashlib.sha256(sid.encode()).hexdigest()
        (d / f"{h}.narinfo").write_text(
            "StorePath: /nix/store/" + h + "-x\n"
            + "".join(f"URL: {u}\n" for u in urls))
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf", str(path),
                        "-C", str(d), "."], check=True)

    def test_verify_pins_nar_disponibles_y_ausentes(self):
        sid = "e" * 64
        pin = rfl.make_pin("release-1", {"x86_64": self._state("x86_64", sid)},
                           created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "release-1.json").write_text(rfl.json_out(pin))
        idxdir = self.base / "idx"
        idxdir.mkdir()
        good_url = ("https://github.com/o/r/releases/download/nar-x86_64-1-0/"
                    "abc.nar.xz")
        self._narinfo_tar(
            idxdir / f"narinfo-index-x86_64-{sid}.tar.gz",
            [good_url], sid)
        assets = self.base / "assets.txt"
        assets.write_text("nar-x86_64-1-0/abc.nar.xz\n")
        r = subprocess.run([
            sys.executable, str(VERIFY), "--pins-dir", str(pdir),
            "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS pin release-1", r.stdout)
        # Falta el NAR => FAIL y rc 1.
        assets.write_text("nar-x86_64-1-0/otro.nar.xz\n")
        r2 = subprocess.run([
            sys.executable, str(VERIFY), "--pins-dir", str(pdir),
            "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets),
        ], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 1)
        self.assertIn("NAR referenciados ausentes", r2.stderr)
        # Pin caducado -> SKIP, rc 0.
        (pdir / "release-1.json").write_text(rfl.json_out(
            {**pin, "expires": "2020-01-01"}))
        r3 = subprocess.run([
            sys.executable, str(VERIFY), "--pins-dir", str(pdir),
            "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets), "--today", "2026-12-31",
        ], capture_output=True, text=True)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("SKIP pin caducado", r3.stdout)

    def test_prune_verify_nars_pin_presente_y_ausente(self):
        entries = self._entries(2)
        idx = self.base / "snapshots-x86_64.json"
        idx.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                   "snapshots": entries}))
        sid = entries[0]["snapshot"]
        pin = rfl.make_pin("p", {"x86_64": self._state("x86_64", sid)},
                           created="2026-12-17T00:00:00Z")
        pdir = self.base / "pins"
        pdir.mkdir()
        (pdir / "p.json").write_text(rfl.json_out(pin))
        idxdir = self.base / "idx"
        idxdir.mkdir()
        url = ("https://github.com/o/r/releases/download/nar-x86_64-1-0/"
               "a.nar.xz")
        self._narinfo_tar(idxdir / f"narinfo-index-x86_64-{sid}.tar.gz",
                          [url], sid)
        assets = self.base / "assets.txt"
        assets.write_text("nar-x86_64-1-0/a.nar.xz\n")
        new_sid = "1" * 64
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({"schema": 1, "arch": "x86_64",
                                    "snapshot": new_sid,
                                    "generated": "2026-12-31T00:00:00Z",
                                    "components": {}}))
        r = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "1",
            "--snapshot-json", str(snap), "--sid", new_sid,
            "--pins-dir", str(pdir), "--removed-out",
            str(self.base / "rem.txt"), "--verify-nars",
            "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets),
        ], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(sid, [e["snapshot"] for e in
                            json.loads(idx.read_text())["snapshots"]])
        # Sin el asset del NAR pinneado, rc=5 y no modifica el índice.
        assets.write_text("nar-x86_64-1-0/missing.nar.xz\n")
        before = idx.read_bytes()
        r5 = subprocess.run([
            sys.executable, str(PRUNE), "--index", str(idx),
            "--arch", "x86_64", "--retention", "1",
            "--snapshot-json", str(snap), "--sid", "2" * 64,
            "--pins-dir", str(pdir), "--removed-out",
            str(self.base / "rem2.txt"), "--verify-nars",
            "--narinfo-index-dir", str(idxdir),
            "--assets-file", str(assets),
        ], capture_output=True, text=True)
        self.assertEqual(r5.returncode, 5, r5.stderr)
        self.assertEqual(idx.read_bytes(), before)


    def test_prune_rechaza_metadata_malformada_con_error_controlado(self):
        snap = self.base / "snap.json"
        snap.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "snapshot": "a" * 64,
            "generated": "2026-12-31T00:00:00Z", "components": {}}))
        idx = self.base / "snapshots-x86_64.json"
        rem = self.base / "rem.txt"
        cases = [
            ("index-syntax", "{truncado", None, []),
            ("index-top-level", "[]", None, []),
            ("index-entry", '{"schema": 1, "snapshots": ["no-dict"]}',
             None, []),
            ("snapshot-top-level", '{"schema": 1, "snapshots": []}',
             "[]", []),
            ("assets-missing", None, None,
             ["--verify-nars", "--narinfo-index-dir", str(self.base),
              "--assets-file", str(self.base / "no-existe.txt")]),
        ]
        for label, idx_content, snap_content, extra in cases:
            with self.subTest(label=label):
                if idx_content is not None:
                    idx.write_text(idx_content, encoding="utf-8")
                if snap_content is not None:
                    snap.write_text(snap_content, encoding="utf-8")
                else:
                    snap.write_text(json.dumps({
                        "schema": 1, "arch": "x86_64",
                        "snapshot": "a" * 64,
                        "generated": "2026-12-31T00:00:00Z",
                        "components": {}}))
                r = subprocess.run([
                    sys.executable, str(PRUNE), "--index", str(idx),
                    "--arch", "x86_64", "--snapshot-json", str(snap),
                    "--sid", "b" * 64, "--removed-out", str(rem), *extra,
                ], capture_output=True, text=True)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("prune-snapshots:", r.stderr)


class StaticIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.publish = (ROOT / "scripts" / "publish-cache.sh").read_text()
        cls.pages = (ROOT / "scripts" / "build-pages-tree.sh").read_text()
        cls.ci = (ROOT / "ci" / "flake-remote-official.sh").read_text()
        cls.wf = (ROOT / ".github" / "workflows" / "remote-flake.yml").read_text()
        cls.pubwf = (ROOT / ".github" / "workflows" / "publish.yml").read_text()

    def test_bash_n_y_compilacion(self):
        for rel in ("scripts/publish-cache.sh", "scripts/build-pages-tree.sh",
                    "ci/flake-remote-official.sh"):
            r = subprocess.run(["bash", "-n", str(ROOT / rel)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{rel}: {r.stderr}")
        for rel in ("scripts/remote_flake_lib.py",
                    "scripts/gen-remote-flake.py",
                    "scripts/prune-snapshots.py", "scripts/verify-pins.py"):
            r = subprocess.run([sys.executable, "-m", "py_compile",
                                str(ROOT / rel)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{rel}: {r.stderr}")

    def test_publish_publica_estado_agregador_firmado_y_pins(self):
        s = self.publish
        self.assertIn("gen-remote-flake.py\" state", s)
        self.assertIn("remote-state-$ARCH.json", s)
        self.assertIn("gen-remote-flake.py\" generate", s)
        self.assertIn("gen-remote-flake.py\" latest", s)
        self.assertIn("termux-multiarch-$agg_id.tar.gz", s)
        self.assertIn("termux-multiarch-latest.json", s)
        self.assertIn("sign-metadata.sh", s)
        self.assertIn("REMOTE_FLAKE_URL_TEMPLATE", s)
        self.assertIn("REMOTE_FLAKE_ASSET_URL_TEMPLATE", s)
        self.assertIn("prune-snapshots.py", s)
        self.assertIn("pin-*.json", s)
        self.assertIn("PINS_DIR", s)
        # Orden: estado por arch -> agregador; índice histórico verificado
        # antes de publicarlo.
        self.assertLess(s.index("prune-snapshots.py"),
                        s.index("gen-remote-flake.py\" state"))

    def test_pages_sirve_agregador_vigente(self):
        p = self.pages
        self.assertIn("termux-multiarch-latest.json", p)
        self.assertIn("termux-multiarch-$agg_id.tar.gz", p)
        self.assertIn("cache/termux-multiarch", p)

    def test_validacion_remota_usa_https_inmutable_sin_registro(self):
        c = self.ci
        self.assertIn('"tarball+$agg_url"', c)
        self.assertIn("https://github.com/$repo/releases/download/$tag/$name", c)
        self.assertIn("catalog-snapshots", c)
        self.assertIn("flake-x86_64-$old_x86.tar.gz", c)
        self.assertIn("flake-aarch64-$old_arm.tar.gz", c)
        self.assertIn("flake-registry", c)
        self.assertIn('{"version": 2, "flakes": []}', c)
        self.assertIn("flake show --all-systems --json", c)
        self.assertIn("flake check --all-systems", c)
        self.assertNotIn("flake check --no-build --all-systems", c)
        self.assertIn("devShells", c)
        self.assertIn("templates", c)
        self.assertIn('{"default","cxx","autotools","cmake","meson","python"}', c)
        self.assertIn("default/cxx/autotools/cmake/meson/python", c)
        self.assertIn("flake init -t", c)
        self.assertIn("narHash", c)
        self.assertIn("gen-remote-flake.py\" update", c)
        self.assertIn("recuperación histórica", c)
        self.assertIn("actualización independiente", c)
        self.assertIn("RESULTADO: FAILS=$fails SKIPS=$skips", c)
        self.assertNotIn("nixpkgs", c)
        self.assertNotIn("builtins.currentSystem", c)

    def test_workflow_dispatch_y_validacion_estatica(self):
        self.assertIn("workflow_dispatch", self.wf)
        self.assertIn("ci/flake-remote-official.sh", self.wf)
        self.assertIn("empty-registry.json", self.wf)
        self.assertIn("tests.test_remote_flake", self.wf)
        self.assertIn("tests.test_remote_flake", self.pubwf)
        self.assertIn("scripts/prune-snapshots.py", self.pubwf)

    def test_docs_honestas_b13_b14_y_pins(self):
        doc = (ROOT / "docs" / "REMOTE-FLAKE.md").read_text()
        for needle in ("termux-multiarch", "flake-<arch>-<sid>.tar.gz",
                       "narHash", "pins/", "prune-snapshots.py",
                       "verify-pins.py", "B13", "B14", "R2", "B2", "S3",
                       "no promete", "GitHub Releases", "20",
                       "50210051238", "e16c22a3", "54c13c4d",
                       "79f753bf", "64c31ff3", "audit-retention",
                       "50219656058", "4ffa70a3", "ruff",
                       "git+https://github.com/NixOS/templates"):
            self.assertIn(needle, doc)
        pins_readme = (ROOT / "pins" / "README.md").read_text()
        self.assertIn("pins/*.json", pins_readme)


if __name__ == "__main__":
    unittest.main()
