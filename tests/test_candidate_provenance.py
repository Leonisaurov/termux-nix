#!/usr/bin/env python3
"""Regresiones de procedencia de candidato privado (candidate-info.json).

Un candidato F1 debe ser coherente con el checkout que lo produce:
- el flake candidato tiene el mismo ``termuxpkgs`` que el checkout;
- ``candidate-info.json`` (metadato SEPARADO del manifiesto de bootstrap)
  fija fuente, flake, snapshot, componentes y no puede presentarse como
  publicado/estable;
- la base pública reutilizada puede tener otro ``termuxpkgs``; se registra
  como ``base`` pero no se confunde con la generación candidata.
"""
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
PROVENANCE = ROOT / "scripts" / "candidate-provenance.py"
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
PARITY = ROOT / "scripts" / "termux-catalog-parity.py"
SIGN = ROOT / "scripts" / "sign-metadata.sh"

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


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"falló {cmd} (rc={proc.returncode}):\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return proc


class CandidateProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="candidate-provenance-test-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        key = cls.tmp / "key.pem"
        pub = cls.tmp / "pub.pem"
        run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)])
        run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)])
        cls.key = key
        cls.pub = pub
        packages = {"hello": HELLO, "libiconv": LIBICONV}
        pj = cls.tmp / "packages.json"
        pj.write_text(json.dumps(packages))
        cls.packages_json = pj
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
        run(["bash", str(SIGN), str(key),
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
        run(["bash", str(SIGN), str(key), str(upstream / "snapshot.json")])
        cls.upstream = upstream
        cls.base_snapshot = snap["snapshot"]
        cls.seeds = cls.tmp / "seeds.txt"
        cls.seeds.write_text("hello\nlibiconv\n")
        cls.fixture = cls.tmp / "fixture"
        cls.work = cls.tmp / "work"
        run([sys.executable, str(BUILDER), "--arch", "x86_64",
             "--upstream-url", upstream.as_uri(),
             "--work-dir", str(cls.work), "--fixture-dir", str(cls.fixture),
             "--metadata-key", str(key), "--repo-root", str(ROOT),
             "--packages-json", str(pj),
             "--source-commit", SOURCE_COMMIT, "--source-ref", "refs/test",
             "--upstream-pubkey", str(pub),
             "--seeds-file", str(cls.seeds),
             "--seed", "hello", "--seed", "libiconv"])
        cls.info_path = cls.fixture / "candidate-info.json"
        cls.info = json.loads(cls.info_path.read_text())
        cls.src_hash = run(
            [sys.executable, str(PROVENANCE), "source-hash",
             "--repo-root", str(ROOT)]).stdout.strip()

    def verify(self, info_path=None, **extra):
        cmd = [sys.executable, str(PROVENANCE), "verify",
               "--candidate-info", str(info_path or self.info_path),
               "--sig", str(Path(str(info_path or self.info_path) + ".sig")),
               "--pubkey", str(self.pub),
               "--fixture-dir", str(self.fixture),
               "--flake-dir", str(self.work / "candidate-flake"),
               "--repo-root", str(ROOT),
               "--expected-source-commit", SOURCE_COMMIT]
        for k, v in extra.items():
            cmd += [f"--{k}", str(v)]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_candidato_coherente_verifica(self):
        proc = self.verify()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("candidate-provenance: ok", proc.stdout)
        info = self.info
        self.assertEqual(info["schema"], 1)
        self.assertEqual(info["kind"], "termux-nix-private-candidate")
        self.assertTrue(info["private_only"])
        self.assertFalse(info["published"])
        self.assertTrue(info["not_stable"])
        self.assertFalse(info["stable_release"])
        self.assertEqual(info["source"]["commit"], SOURCE_COMMIT)
        self.assertEqual(info["source"]["termuxpkgs_sha256"], self.src_hash)
        self.assertEqual(info["flake"]["termuxpkgs_sha256"], self.src_hash)
        self.assertEqual(info["base"]["snapshot"], self.base_snapshot)
        self.assertNotEqual(info["snapshot"], self.base_snapshot)
        # El manifiesto de bootstrap no se toca ni incluye estas claves.
        self.assertNotIn("candidate-info", info)
        for name in ("snapshot.json", "snapshot.json.sig",
                     "termux-flake.tar.gz", "termux-flake.tar.gz.sig",
                     "catalog.tsv", "catalog.tsv.sig"):
            self.assertIn(name, info["components"])

    def test_candidate_info_no_puede_declararse_publico_ni_estable(self):
        for field, bad in (("published", True), ("private_only", False),
                           ("not_stable", False), ("stable_release", True)):
            doc = json.loads(self.info_path.read_text())
            doc[field] = bad
            path = self.tmp / f"tamper-{field}.json"
            path.write_text(json.dumps(doc))
            run(["bash", str(SIGN), str(self.key), str(path)])
            proc = self.verify(info_path=path)
            self.assertNotEqual(proc.returncode, 0, field)
            self.assertTrue(
                "private_only" in proc.stderr or "estable" in proc.stderr,
                proc.stderr)

    def test_rechaza_desajuste_de_pin_fuente_flake_snapshot_o_firma(self):
        # termuxpkgs de la fuente distinto al del flake candidato
        doc = json.loads(self.info_path.read_text())
        doc["flake"]["termuxpkgs_sha256"] = "0" * 64
        path = self.tmp / "tamper-pin.json"
        path.write_text(json.dumps(doc))
        run(["bash", str(SIGN), str(self.key), str(path)])
        proc = self.verify(info_path=path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("termuxpkgs", proc.stderr)

        # snapshot de candidate-info distinto del snapshot firmado
        doc = json.loads(self.info_path.read_text())
        doc["snapshot"] = "1" * 64
        path = self.tmp / "tamper-snap.json"
        path.write_text(json.dumps(doc))
        run(["bash", str(SIGN), str(self.key), str(path)])
        proc = self.verify(info_path=path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("snapshot.json", proc.stderr)

        # componente alterado en candidate-info
        doc = json.loads(self.info_path.read_text())
        doc["components"]["catalog.tsv"]["size"] += 1
        path = self.tmp / "tamper-comp.json"
        path.write_text(json.dumps(doc))
        run(["bash", str(SIGN), str(self.key), str(path)])
        proc = self.verify(info_path=path)
        self.assertNotEqual(proc.returncode, 0)

        # firma inválida
        doc = json.loads(self.info_path.read_text())
        doc["source"]["ref"] = "otra"
        path = self.tmp / "tamper-unsigned.json"
        path.write_text(json.dumps(doc))
        shutil.copyfile(str(self.info_path) + ".sig", str(path) + ".sig")
        proc = self.verify(info_path=path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("firma", proc.stderr)

        # commit esperado distinto
        proc = subprocess.run(
            [sys.executable, str(PROVENANCE), "verify",
             "--candidate-info", str(self.info_path),
             "--sig", str(self.info_path) + ".sig",
             "--pubkey", str(self.pub),
             "--expected-source-commit", "0" * 40],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("commit", proc.stderr)

    def test_rechaza_base_pin_como_si_fuera_fuente_candidata(self):
        # La base puede tener otro termuxpkgs (generación pública antigua),
        # pero el flake candidato NO puede heredarlo sin regenerar.
        mod_spec = importlib.util.spec_from_file_location(
            "candidate_provenance_test", PROVENANCE)
        mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(mod)
        self.assertEqual(
            mod.source_termuxpkgs_hash(ROOT), self.src_hash)
        with self.assertRaises(mod.ProvenanceError):
            mod.build_info(
                arch="x86_64", source_commit=SOURCE_COMMIT,
                source_ref="refs/test", source_tp_hash="0" * 64,
                flake_dir=self.work / "candidate-flake",
                snapshot=self.info["snapshot"] and json.loads(
                    (self.fixture / "snapshot.json").read_text()),
                components=self.info["components"],
                base=self.info["base"],
                created=self.info["created"])


if __name__ == "__main__":
    unittest.main()
