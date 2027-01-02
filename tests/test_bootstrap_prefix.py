#!/usr/bin/env python3
"""Tests del bootstrap de prefijo independiente (termux-nix-bootstrap)."""
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix-bootstrap"


class BootstrapBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "usr"
        self.dest = self.base / "usr-n"
        self.prefix.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "marca-vieja").write_text("viejo\n")
        (self.prefix / "bin" / "mv").symlink_to(shutil.which("mv"))
        self.env = {**os.environ, "PREFIX": str(self.prefix),
                    "HOME": str(self.home)}

    def tearDown(self):
        self._tmp.cleanup()

    def run_bootstrap(self, *args, check=True, timeout=None):
        result = subprocess.run(
            ["bash", str(SCRIPT), *args], env=self.env,
            capture_output=True, text=True, check=False, timeout=timeout)
        if check and result.returncode != 0:
            self.fail(f"bootstrap falló ({result.returncode}):\n"
                      f"{result.stdout}\n{result.stderr}")
        return result

    def make_prefix(self, root, marker):
        """Prefijo mínimo que el instalador considera un bootstrap válido."""
        exe = {"bash": "bash-ok", "nix": "nix-ok", "pkg": ""}
        (root / "bin").mkdir(parents=True)
        for name, text in exe.items():
            path = root / "bin" / name
            path.write_text(f"#!/bin/sh\necho {text}\nexit 0\n")
            path.chmod(0o755)
        (root / "bin" / "sh").symlink_to(root / "bin" / "bash")
        (root / "bin" / "mv").symlink_to(shutil.which("mv"))
        (root / "nix" / "bin").mkdir(parents=True)
        (root / "nix" / "bin" / "termux-nix").write_text("#!/bin/sh\n")
        store = root / "nix" / "store" / "abc-nix-2.36.0" / "bin"
        store.mkdir(parents=True)
        (store / "nix").write_text("#!/bin/sh\n")
        (root / "nix" / "var" / "nix" / "db").mkdir(parents=True)
        (root / "nix" / "var" / "nix" / "db" / "db.sqlite").write_text("db")
        profiles = root / "nix" / "var" / "nix" / "profiles"
        profiles.mkdir(parents=True)
        (profiles / "default").symlink_to(root / "nix" / "store" / "abc-nix-2.36.0")
        (root / "nix" / "etc").mkdir(parents=True)
        (root / "nix" / "etc" / "nix.conf").write_text("sandbox = false\n")
        (root / "marca").write_text(marker + "\n")

    def make_artifact(self, path, src):
        with tarfile.open(path, "w:gz") as tar:
            for entry in sorted(src.rglob("*")):
                tar.add(entry, arcname=str(entry.relative_to(src)),
                        recursive=False)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def host_arch(self):
        return subprocess.check_output(["uname", "-m"], text=True).strip()

    def make_dev_key(self):
        if not shutil.which("openssl"):
            self.skipTest("openssl no disponible")
        priv = self.base / "dev-metadata.key.pem"
        pub = self.base / "dev-metadata.pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(priv)], check=True,
                       capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(priv), "-pubout",
                        "-out", str(pub)], check=True, capture_output=True)
        return priv, pub

    def sign_file(self, path, key):
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key),
                        "-rawin", "-in", str(path), "-out",
                        str(path) + ".sig"], check=True, capture_output=True)

    def write_manifest(self, path, doc, key, sign=True):
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
        if sign:
            self.sign_file(path, key)
        elif Path(str(path) + ".sig").exists():
            Path(str(path) + ".sig").unlink()

    def library(self):
        text = SCRIPT.read_text(encoding="utf-8")
        cut = text.index("\nwhile [ $# -gt 0 ]; do")
        lib = self.base / "bootstrap-lib.sh"
        lib.write_text(text[:cut] + "\n", encoding="utf-8")
        return lib

    def run_lib(self, body, timeout=10):
        lib = self.library()
        return subprocess.run(["bash", "-c", f"source '{lib}'\n{body}"],
                              env=self.env, capture_output=True, text=True,
                              timeout=timeout, check=False)

    def kv(self, path):
        values = {}
        for line in Path(path).read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
        return values

    def hold_lock(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh

    def path_without_flock(self):
        bin_dir = self.base / "noflock-bin"
        bin_dir.mkdir()
        for src_dir in ("/usr/bin", "/bin"):
            p = Path(src_dir)
            if not p.is_dir():
                continue
            for entry in p.iterdir():
                if entry.name == "flock":
                    continue
                dst = bin_dir / entry.name
                if dst.exists() or dst.is_symlink():
                    continue
                try:
                    dst.symlink_to(entry)
                except OSError:
                    pass
        return str(bin_dir)


class SignedManifestTests(BootstrapBase):
    def setUp(self):
        super().setUp()
        self.src = self.base / "src"
        self.make_prefix(self.src, "nuevo")
        self.artifact = self.base / "bootstrap.tar.gz"
        self.sha = self.make_artifact(self.artifact, self.src)
        self.size = self.artifact.stat().st_size
        self.arch = self.host_arch()
        self.key, self.pub = self.make_dev_key()
        self.manifest = self.base / "bootstrap.tar.gz.json"
        self.doc = {
            "schema_version": 1,
            "artifact": self.artifact.name,
            "sha256": self.sha,
            "size": self.size,
            "arch": self.arch,
            "generation": "/data/data/com.termux/files/usr/nix/store/"
                          "x-user-environment",
            "store_dir": "/data/data/com.termux/files/usr/nix/store",
            "substituter": "https://example.invalid/cache",
            "public_key": "termux-test:AAAA",
            "own_packages": [],
            "created_at": "2026-01-02T03:04:05Z",
            "release_version": "v1.2.3",
        }
        self.write_manifest(self.manifest, self.doc, self.key)

    def prepare_signed(self, *extra, dest=None, check=True):
        dest = dest or self.dest
        return self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--manifest", str(self.manifest),
            "--dev-pubkey", str(self.pub),
            "--development-policy", "--dest", str(dest), *extra,
            check=check)

    def test_valid_signed_artifact_and_tamper_rejected(self):
        self.prepare_signed()
        self.assertTrue((self.dest / "bin" / "bash").exists())
        prov = (self.dest / "nix/var/lib/termux-nix/"
                "bootstrap-provenance.tsv").read_text()
        self.assertIn("auth_policy=development", prov)
        self.assertIn("freshness=development-unverified", prov)
        self.assertIn(f"artifact_sha256={self.sha}", prov)
        stored = json.loads((self.dest / "nix/var/lib/termux-nix/"
                             "bootstrap-artifact.json").read_text())
        self.assertEqual(stored["sha256"], self.sha)

        tampered = self.base / "tampered.json"
        doc = dict(self.doc, release_version="v9.9.9")
        self.write_manifest(tampered, doc, self.key)
        # La firma se hizo con el contenido modificado; sustituir por la
        # firma legítima del manifiesto original debe fallar.
        shutil.copy2(str(self.manifest) + ".sig", str(tampered) + ".sig")
        dest2 = self.base / "usr-tampered"
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--manifest", str(tampered), "--dev-pubkey", str(self.pub),
            "--development-policy", "--dest", str(dest2), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("firma del manifiesto NO es válida", r.stderr)
        self.assertFalse(dest2.exists())

        wrong = self.base / "bootstrap-wrong.json"
        self.write_manifest(wrong, self.doc, self.key)
        _, pub2 = self.make_dev_key_alt()
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--manifest", str(wrong), "--dev-pubkey", str(pub2),
            "--development-policy", "--dest", str(dest2), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("firma del manifiesto NO es válida", r.stderr)

    def make_dev_key_alt(self):
        priv = self.base / "alt.key.pem"
        pub = self.base / "alt.pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(priv)], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(priv), "-pubout",
                        "-out", str(pub)], check=True, capture_output=True)
        return priv, pub

    def test_invalid_and_incomplete_metadata_rejected(self):
        cases = {
            "missing_artifact": {k: v for k, v in self.doc.items()
                                 if k != "artifact"},
            "bad_artifact_name": dict(self.doc, artifact="../evil.tar.gz"),
            "bad_artifact_ext": dict(self.doc, artifact="bootstrap.zip"),
            "bad_sha_upper": dict(self.doc, sha256=self.sha.upper()),
            "bad_sha_short": dict(self.doc, sha256="abc"),
            "size_zero": dict(self.doc, size=0),
            "size_string": dict(self.doc, size="123"),
            "arch_mismatch": dict(self.doc, arch="riscv64"),
            "bad_schema": dict(self.doc, schema_version=2),
            "unknown_key": dict(self.doc, tampered=True),
            "bad_created_at": dict(self.doc, created_at="ayer"),
            "bad_release_version": dict(self.doc, release_version="banana"),
            "bad_own_packages": dict(self.doc, own_packages=[{"name": "x"}]),
            "bad_uncompressed": dict(self.doc, uncompressed_size=-1),
        }
        for name, doc in cases.items():
            with self.subTest(name=name):
                man = self.base / f"{name}.json"
                self.write_manifest(man, doc, self.key)
                dest = self.base / f"dest-{name}"
                r = self.run_bootstrap(
                    "prepare", "--artifact", str(self.artifact),
                    "--manifest", str(man), "--dev-pubkey", str(self.pub),
                    "--development-policy", "--dest", str(dest),
                    check=False)
                self.assertNotEqual(r.returncode, 0, name)
                self.assertIn("manifiesto inválido", r.stderr, name)
                self.assertFalse(dest.exists(), name)

        # JSON estricto: claves duplicadas y NaN rechazados aunque la firma
        # sea válida.
        raw_cases = {
            "duplicate_key": (
                '{"artifact":"bootstrap.tar.gz","artifact":"bootstrap.tar.gz",'
                f'"sha256":"{self.sha}","size":{self.size},'
                f'"arch":"{self.arch}'
                '"}\n'),
            "nan_size": (
                '{"artifact":"bootstrap.tar.gz",'
                f'"sha256":"{self.sha}","size":NaN,"arch":"{self.arch}'
                '"}\n'),
        }
        for name, raw in raw_cases.items():
            with self.subTest(name=name):
                man = self.base / f"{name}.json"
                man.write_text(raw, encoding="utf-8")
                self.sign_file(man, self.key)
                dest = self.base / f"dest-{name}"
                r = self.run_bootstrap(
                    "prepare", "--artifact", str(self.artifact),
                    "--manifest", str(man), "--dev-pubkey", str(self.pub),
                    "--development-policy", "--dest", str(dest),
                    check=False)
                self.assertNotEqual(r.returncode, 0, name)
                self.assertIn("manifiesto inválido", r.stderr, name)
                self.assertFalse(dest.exists(), name)

        # Manifiesto sin firma: no se consume el artefacto.
        unsigned = self.base / "unsigned.json"
        self.write_manifest(unsigned, self.doc, self.key, sign=False)
        dest = self.base / "dest-unsigned"
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--manifest", str(unsigned), "--dev-pubkey", str(self.pub),
            "--development-policy", "--dest", str(dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("falta la firma del manifiesto", r.stderr)
        self.assertFalse(dest.exists())

    def test_historical_manifest_compatibility(self):
        fixture = (ROOT / "docs/evidence/m22/final/rc3-bootstrap/"
                   "bootstrap-aarch64.tar.gz.json")
        old = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertNotIn("schema_version", old)
        out = self.base / "historical.fields"
        r = self.run_lib(
            f"manifest_parse '{fixture}' '{out}' ''\n"
            f"printf 'schema=%s\\n' \"$(manifest_field '{out}' schema_version)\"\n"
            f"printf 'sha=%s\\n' \"$(manifest_field '{out}' sha256)\"\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("schema=0", r.stdout)
        self.assertIn(f"sha={old['sha256']}", r.stdout)

        # Frescura: un manifiesto histórico instalado se puede actualizar a un
        # candidato versionado/fechado (upgrade); sin orden en el candidato
        # queda unverified.
        old_inst = self.base / "installed.json"
        old_inst.write_text(json.dumps(old), encoding="utf-8")
        cand_new = self.base / "candidate-new.json"
        cand_new.write_text(json.dumps({
            "schema_version": 1, "sha256": "f" * 64,
            "created_at": "2026-12-01T00:00:00Z",
            "release_version": "v0.4.3"}), encoding="utf-8")
        cand_unordered = self.base / "candidate-unordered.json"
        cand_unordered.write_text(json.dumps({
            "schema_version": 1, "sha256": "e" * 64}), encoding="utf-8")
        r = self.run_lib(
            f"freshness_classify '{cand_new}' '{old_inst}'\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "upgrade")
        r = self.run_lib(
            f"freshness_classify '{cand_unordered}' '{old_inst}'\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "unverified")

    def test_production_signed_historical_manifests(self):
        if not shutil.which("openssl"):
            self.skipTest("openssl no disponible")
        pubkey = ROOT / "keys" / "catalog-metadata.pub.pem"
        self.assertTrue(pubkey.is_file())
        for rel in ("rc2", "rc3"):
            for arch in ("aarch64", "x86_64"):
                with self.subTest(rel=rel, arch=arch):
                    base = (ROOT / "docs/evidence/m22/final" /
                            f"{rel}-bootstrap/bootstrap-{arch}.tar.gz")
                    manifest = Path(str(base) + ".json")
                    sig = Path(str(manifest) + ".sig")
                    self.assertTrue(manifest.is_file())
                    self.assertTrue(sig.is_file())
                    r = subprocess.run(
                        ["openssl", "pkeyutl", "-verify", "-pubin",
                         "-inkey", str(pubkey), "-rawin", "-in",
                         str(manifest), "-sigfile", str(sig)],
                        capture_output=True, text=True, check=False)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    doc = json.loads(manifest.read_text(encoding="utf-8"))
                    self.assertNotIn("schema_version", doc)
                    out = self.base / f"{rel}-{arch}.fields"
                    r = self.run_lib(
                        f"manifest_parse '{manifest}' '{out}' ''\n"
                        "printf 'schema=%s\\n' "
                        "\"$(manifest_field '" + str(out) +
                        "' schema_version)\"\n"
                        "printf 'sha=%s\\n' \"$(manifest_field '" +
                        str(out) + "' sha256)\"\n")
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn("schema=0", r.stdout)
                    self.assertIn(f"sha={doc['sha256']}", r.stdout)

    def test_generated_manifest_contract_accepted(self):
        # Manifiesto con el conjunto completo de claves que emite
        # build-bootstrap.sh (schema_version=1) y uncompressed_size.
        doc = dict(self.doc, uncompressed_size=4096)
        man = self.base / "generated-contract.json"
        self.write_manifest(man, doc, self.key)
        out = self.base / "generated.fields"
        r = self.run_lib(
            f"manifest_parse '{man}' '{out}' '{self.arch}'\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        expected = {
            "schema_version": "1",
            "artifact": doc["artifact"],
            "sha256": doc["sha256"],
            "size": str(doc["size"]),
            "arch": doc["arch"],
            "generation": doc["generation"],
            "store_dir": doc["store_dir"],
            "substituter": doc["substituter"],
            "public_key": doc["public_key"],
            "created_at": doc["created_at"],
            "release_version": doc["release_version"],
            "uncompressed_size": "4096",
        }
        for key, value in expected.items():
            r = self.run_lib(
                f"printf '%s' \"$(manifest_field '{out}' '{key}')\"\n")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, value, key)

    def test_explicit_development_policy_contract(self):
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--development-policy", r.stderr)
        # URL + política de desarrollo se rechaza antes de descargar.
        r = self.run_bootstrap(
            "prepare", "--artifact", "https://invalid.example/x.tar.gz",
            "--development-policy", "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("solo aplica a artefactos locales", r.stderr)
        # --dev-pubkey exige --development-policy.
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--manifest", str(self.manifest), "--dev-pubkey", str(self.pub),
            "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--dev-pubkey requiere --development-policy", r.stderr)

        sha = self.sha
        self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact), "--sha256", sha,
            "--development-policy", "--dest", str(self.dest))
        prov = (self.dest / "nix/var/lib/termux-nix/"
                "bootstrap-provenance.tsv").read_text()
        self.assertIn("auth_policy=development", prov)
        r = self.run_bootstrap(
            "install", "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pasa --development-policy también a install", r.stderr)
        self.run_bootstrap(
            "install", "--dest", str(self.dest), "--development-policy")
        self.assertTrue((self.dest / "bin" / "bash").exists())

    def test_freshness_classify_and_enforce_downgrade_policy(self):
        def manifest(path, **kw):
            base = {"sha256": "1" * 64}
            base.update(kw)
            path.write_text(json.dumps(base), encoding="utf-8")
            return path
        case = lambda cls: self.assertEqual(
            self.run_lib(f"freshness_classify '{self.base / 'cand.json'}' "
                         f"'{self.base / 'inst.json'}'\n").stdout.strip(), cls)
        inst = self.base / "inst.json"
        cand = self.base / "cand.json"
        manifest(inst, sha256="a" * 64, release_version="v1.0.0",
                 created_at="2026-01-01T00:00:00Z")
        manifest(cand, sha256="b" * 64, release_version="v2.0.0",
                 created_at="2026-02-01T00:00:00Z")
        case("upgrade")
        manifest(cand, sha256="b" * 64, release_version="v0.9.0",
                 created_at="2026-02-01T00:00:00Z")
        case("downgrade")
        manifest(cand, sha256="b" * 64, release_version="v1.0.0",
                 created_at="2026-01-01T00:00:01Z")
        case("upgrade")
        manifest(cand, sha256="b" * 64, release_version="v1.0.0",
                 created_at="2025-12-31T23:59:59Z")
        case("downgrade")
        manifest(cand, sha256="b" * 64, release_version="v1.0.0",
                 created_at="2026-01-01T00:00:00Z")
        case("same_version")
        manifest(cand, sha256="b" * 64)
        case("unverified")
        manifest(cand, sha256="a" * 64)
        case("same")
        manifest(inst, sha256="a" * 64)
        manifest(cand, sha256="b" * 64, release_version="v2.0.0")
        case("upgrade")

        installed_dir = self.prefix / "nix/var/lib/termux-nix"
        installed_dir.mkdir(parents=True)
        manifest(inst, sha256="a" * 64, release_version="v2.0.0",
                 created_at="2026-02-01T00:00:00Z")
        shutil.copy2(inst, installed_dir / "bootstrap-artifact.json")
        downgrade = self.base / "downgrade.json"
        manifest(downgrade, sha256="c" * 64, release_version="v1.0.0",
                 created_at="2026-01-01T00:00:00Z")
        r = self.run_lib(
            f"enforce_freshness '{downgrade}' test\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("política de frescura", r.stderr)
        r = self.run_lib(
            f"ALLOW_DOWNGRADE=1\nenforce_freshness '{downgrade}' test\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("autorizado con --allow-downgrade", r.stderr)

    def test_space_admission_uses_uncompressed_and_overhead(self):
        doc = dict(self.doc, uncompressed_size=200 * 1024 * 1024)
        man = self.base / "big.json"
        self.write_manifest(man, doc, self.key)
        fakebin = self.base / "fake-df"
        fakebin.mkdir()
        (fakebin / "df").write_text(
            "#!/bin/sh\n"
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            "echo 'fake 4000000 1000 2000 1% /'\n")
        (fakebin / "df").chmod(0o755)
        env = {**self.env, "PATH": f"{fakebin}:{os.environ['PATH']}"}
        r = subprocess.run(
            ["bash", str(SCRIPT), "prepare", "--artifact", str(self.artifact),
             "--manifest", str(man), "--dev-pubkey", str(self.pub),
             "--development-policy", "--dest", str(self.dest)],
            env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("espacio insuficiente", r.stderr)
        self.assertIn("sobrecarga", r.stderr)
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.base.glob(".usr-n.tmp.*")), [])
        self.assertEqual(list((self.prefix / "tmp").glob("termux-bootstrap.*")),
                         [])

    def test_corrupt_gzip_diagnosed_before_extraction(self):
        bad = self.base / "corrupt.tar.gz"
        bad.write_bytes(b"esto no es gzip")
        r = self.run_bootstrap(
            "prepare", "--artifact", str(bad), "--development-policy",
            "--dest", str(self.dest), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gzip está corrupto", r.stderr)
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.base.glob(".usr-n.tmp.*")), [])

    def test_prepare_symlink_resolution_boundaries(self):
        loop = self.base / "dest-loop"
        loop.symlink_to(loop.name)
        r = self.run_bootstrap(
            "prepare", "--artifact", str(self.artifact),
            "--development-policy", "--dest", str(loop), check=False,
            timeout=20)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no se pudo resolver --dest", r.stderr)

        chain = self.base / "chain"
        chain.mkdir()
        target = chain / "final"
        target.mkdir()
        prev = target
        for i in range(40):
            link = chain / f"l{i}"
            link.symlink_to(prev.name if prev.parent == chain else str(prev))
            prev = link
        # 41 saltos (40 enlaces + ...): construir 41 enlaces totales.
        l41 = chain / "l40"
        l41.symlink_to(prev.name)
        r = self.run_lib(
            f"resolve_path_bounded '{l41}' 40\n")
        self.assertNotEqual(r.returncode, 0)
        r = self.run_lib(
            f"resolve_path_bounded '{prev}' 40\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(target))

    def test_resolve_rejects_cyclic_and_preserves_boundary(self):
        a = self.base / "a-link"
        b = self.base / "b-link"
        a.symlink_to(b.name)
        b.symlink_to(a.name)
        r = self.run_lib(f"resolve_path_bounded '{a}' 40\n", timeout=5)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        # Enlaces relativos dentro de una ruta existente.
        d = self.base / "realdir"
        d.mkdir()
        (d / "f").write_text("x")
        link = d / "link"
        link.symlink_to("f")
        r = self.run_lib(f"resolve_path_bounded '{link}'\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(d / "f"))


    def test_frescura_metadatos_instalados_corruptos_no_autorizan_mutacion(self):
        cand = self.base / "cand-ok.json"
        cand.write_text(json.dumps({
            "schema_version": 1, "sha256": "b" * 64,
            "created_at": "2026-02-01T00:00:00Z",
            "release_version": "v2.0.0"}), encoding="utf-8")
        inst = self.base / "inst.json"
        for label, body in (
                ("truncado", "{truncado"),
                ("top-level-lista", "[]"),
                ("duplicado",
                 '{"sha256": "a", "sha256": "b"}'),
                ("nan", '{"sha256": NaN}')):
            with self.subTest(label=label):
                inst.write_text(body, encoding="utf-8")
                r = self.run_lib(f"freshness_classify '{cand}' '{inst}'\n")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), "corrupt", r.stderr)
                self.assertIn("JSON inválido", r.stderr)
                self.assertNotIn("initial", r.stdout)

        if os.geteuid() != 0:
            inst.write_text('{"sha256": "a"}', encoding="utf-8")
            inst.chmod(0)
            try:
                r = self.run_lib(f"freshness_classify '{cand}' '{inst}'\n")
            finally:
                inst.chmod(0o644)
            self.assertEqual(r.stdout.strip(), "corrupt", r.stderr)
            self.assertIn("no se pudo leer", r.stderr)

        installed_dir = self.prefix / "nix/var/lib/termux-nix"
        installed_dir.mkdir(parents=True)
        (installed_dir / "bootstrap-artifact.json").write_text(
            "{corrupto", encoding="utf-8")
        r = self.run_lib(f"enforce_freshness '{cand}' test\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("política de frescura", r.stderr)
        self.assertIn("ilegibles", r.stderr)
        # --allow-downgrade tampoco autoriza metadatos persistidos corruptos.
        r2 = self.run_lib(
            f"ALLOW_DOWNGRADE=1\nenforce_freshness '{cand}' test\n")
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("ilegibles", r2.stderr)


    def test_check_links_y_prepare_propagan_fallo_de_find(self):
        tree = self.base / "tree"
        tree.mkdir()
        (tree / "a").write_text("x", encoding="utf-8")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        fake_find = fakebin / "find"
        fake_find.write_text(
            "#!/bin/sh\n"
            "echo 'find: permission denied' >&2\n"
            "exit 1\n")
        fake_find.chmod(0o755)
        r = self.run_lib(
            f"PATH='{fakebin}':\"$PATH\"\ncheck_links '{tree}'\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fallo de inspección", r.stderr)
        # Un fallo de find en la inspección de tipos especiales/permisos
        # tampoco puede convertirse en «árbol limpio».
        real_find = shutil.which("find")
        fake_find.write_text(
            "#!/bin/sh\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in -perm|'!') "
            "echo 'find: permission denied' >&2; exit 1 ;; esac\n"
            "done\n"
            f"exec '{real_find}' \"$@\"\n")
        fake_find.chmod(0o755)
        old_path = self.env.get("PATH")
        self.env["PATH"] = f"{fakebin}:{os.environ.get('PATH', '')}"
        try:
            r2 = self.prepare_signed(check=False)
        finally:
            if old_path is None:
                self.env.pop("PATH", None)
            else:
                self.env["PATH"] = old_path
        self.assertNotEqual(r2.returncode, 0)
        self.assertNotIn("Traceback", r2.stderr)
        self.assertIn("fallo de inspección", r2.stderr)
        self.assertFalse(self.dest.exists())


class PrepareTests(BootstrapBase):
    def test_prepare_extracts_and_validates(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest),
                           "--development-policy")
        self.assertTrue((self.dest / "bin" / "bash").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertTrue(Path(str(self.dest) + ".sha256").exists())

    def test_prepare_url_requires_signed_manifest(self):
        # M10.1: artefacto remoto sin --manifest se rechaza antes de
        # descargar nada.
        result = self.run_bootstrap(
            "prepare", "--artifact", "https://invalid.example/boot.tar.gz",
            "--dest", str(self.base / "dest-url"), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--manifest", result.stderr)

    def test_prepare_rejects_bad_sha256(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--sha256", "0" * 64, "--dest",
                                    str(self.dest),
                                    "--development-policy", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sha256 no coincide", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_prepare_rejects_incomplete_bootstrap(self):
        src = self.base / "src"
        src.mkdir()
        (src / "bin").mkdir()
        (src / "bin" / "bash").write_text("#!/bin/sh\n")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--dest", str(self.dest),
                                    "--development-policy", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no está completo", result.stderr)

    def test_prepare_accepts_links_to_final_prefix(self):
        # El árbol activado del bootstrap apunta al prefijo FINAL: antes del
        # swap esos enlaces cuelgan y no deben invalidar el artefacto.
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "bin" / "bash").unlink()
        (src / "bin" / "bash").symlink_to(
            "/data/data/com.termux/files/usr/nix/store/abc-bash/bin/bash")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--dest", str(self.dest),
                           "--development-policy")
        self.assertTrue((self.dest / "bin" / "bash").is_symlink())

    def test_prepare_rejects_links_to_temp_prefix(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "enlace-malo").symlink_to(self.dest / "nix" / "store" / "x")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        result = self.run_bootstrap("prepare", "--artifact", str(artifact),
                                    "--dest", str(self.dest),
                                    "--development-policy", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("enlaces al prefijo temporal", result.stderr)

    def test_prepare_rejects_active_prefix_and_symlink_dest(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(self.prefix),
                               "--development-policy", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo activo", r.stderr)
        link = self.base / "usr-link"
        link.symlink_to(self.base / "no-existe")
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(link),
                               "--development-policy", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ya existe", r.stderr)

    def test_prepare_cleans_stage_on_failed_extraction(self):
        artifact = self.base / "roto.tar.gz"
        artifact.write_bytes(b"no es un tar valido")
        r = self.run_bootstrap("prepare", "--artifact", str(artifact),
                               "--dest", str(self.dest),
                               "--development-policy", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("extracción fallida", r.stderr)
        self.assertFalse(self.dest.exists())
        leftovers = list(self.base.glob(".usr-n.tmp.*"))
        self.assertEqual(leftovers, [])

    def test_prepare_strips_setuid_and_rejects_fifo(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        suid = src / "bin" / "suid-helper"
        suid.write_text("#!/bin/sh\n")
        suid.chmod(0o4755)
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--dest", str(self.dest),
                           "--development-policy")
        mode = (self.dest / "bin" / "suid-helper").stat().st_mode
        self.assertFalse(mode & 0o4000, oct(mode))
        self.assertFalse(mode & 0o2000, oct(mode))

        import tarfile
        src2 = self.base / "src2"
        self.make_prefix(src2, "nuevo")
        fifo = src2 / "bin" / "tuberia"
        os.mkfifo(fifo)
        artifact2 = self.base / "bootstrap-fifo.tar.gz"
        with tarfile.open(artifact2, "w:gz") as tar:
            for entry in sorted(src2.rglob("*")):
                tar.add(entry, arcname=str(entry.relative_to(src2)),
                        recursive=False)
        dest2 = self.base / "usr-fifo"
        r = self.run_bootstrap("prepare", "--artifact", str(artifact2),
                               "--dest", str(dest2),
                               "--development-policy", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tipo de archivo especial", r.stderr)
        self.assertFalse(dest2.exists())

    def test_prepare_rejects_insufficient_space(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        self.make_artifact(artifact, src)
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        (fakebin / "df").write_text(
            "#!/bin/sh\n"
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            "echo 'fake 1000 1000 0 100% /'\n")
        (fakebin / "df").chmod(0o755)
        env = {**self.env, "PATH": f"{fakebin}:{os.environ['PATH']}"}
        r = subprocess.run(
            ["bash", str(SCRIPT), "prepare", "--artifact", str(artifact),
             "--dest", str(self.dest), "--development-policy"], env=env, capture_output=True,
            text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("espacio insuficiente", r.stderr)
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.base.glob(".usr-n.tmp.*")), [])


class TermuxNixDispatchTests(BootstrapBase):
    def test_bootstrap_subcommand_dispatches(self):
        nix_root = self.base / "nixroot"
        (nix_root / "bin").mkdir(parents=True)
        # Wrapper con shebang del host: el script real usa el bash de Termux.
        target = nix_root / "bin" / "termux-nix-bootstrap"
        target.write_text(f'#!/bin/sh\nexec bash {SCRIPT} "$@"\n')
        target.chmod(0o755)
        env = {**os.environ, "PREFIX": str(self.prefix),
               "NIX_ROOT": str(nix_root)}
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "termux-nix"), "bootstrap",
             "status"],
            env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("prefix:", result.stdout)


class SwapTests(BootstrapBase):
    def prepare(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest),
                           "--development-policy")

    def test_install_without_swap_does_not_touch_prefix(self):
        self.prepare()
        self.run_bootstrap("install", "--dest", str(self.dest), "--development-policy")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertTrue((self.dest / "bin" / "bash").exists())

    def test_swap_then_rollback(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes", "--dest", str(self.dest),
                        "--development-policy")
        # El prefijo nuevo está activo y el anterior en usr-n.
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertTrue(journal.exists())
        self.assertIn("phase=done", journal.read_text())
        self.run_bootstrap("rollback", "--yes")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_swap_tx_artifact_sha256_is_tarball_not_manifest(self):
        self.prepare()
        tarball = self.base / "bootstrap.tar.gz"
        tarball_sha = hashlib.sha256(tarball.read_bytes()).hexdigest()
        prov = self.kv(self.dest / "nix/var/lib/termux-nix/"
                       "bootstrap-provenance.tsv")
        self.assertEqual(prov["artifact_sha256"], tarball_sha)
        self.assertNotEqual(prov["artifact_sha256"], prov["manifest_sha256"])
        self.run_bootstrap("install", "--swap", "--yes", "--dest", str(self.dest),
                           "--development-policy")
        tx = self.kv(self.base / ".usr.bootstrap-tx")
        self.assertEqual(tx["artifact_sha256"], tarball_sha)
        self.assertEqual(tx["artifact_sha256"], prov["artifact_sha256"])
        self.assertNotEqual(tx["artifact_sha256"], prov["manifest_sha256"])
        self.assertEqual(tx["manifest_sha256"], prov["manifest_sha256"])
        # La procedencia del prefijo activo también declara el tarball.
        active_prov = self.kv(self.prefix / "nix/var/lib/termux-nix/"
                              "bootstrap-provenance.tsv")
        self.assertEqual(active_prov["artifact_sha256"], tarball_sha)

    def test_legacy_tx_manifest_hash_still_recoverable(self):
        # Transacciones legacy (en dispositivo) guardaban en artifact_sha256
        # el hash del manifiesto. recover no debe validarlo ni romperse.
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        tx = self.base / ".usr.bootstrap-tx"
        prov = self.kv(self.prefix / "nix/var/lib/termux-nix/"
                       "bootstrap-provenance.tsv")
        lines = []
        for line in tx.read_text().splitlines():
            if line.startswith("artifact_sha256="):
                line = "artifact_sha256=" + prov["manifest_sha256"]
            lines.append(line)
        tx.write_text("\n".join(lines) + "\n")
        self.assertEqual(self.kv(tx)["artifact_sha256"], prov["manifest_sha256"])
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "rollback", "--yes"], env=env,
            capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("phase=restore_failed", tx.read_text())
        self.assertEqual(self.kv(tx)["artifact_sha256"], prov["manifest_sha256"])
        r = self.run_bootstrap("recover", "--yes")
        self.assertIn("recuperación completada", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertIn("phase=recovered", tx.read_text())

    def test_swap_lock_contention_fails_closed(self):
        self.prepare()
        tx = self.base / ".usr.bootstrap-tx"
        cases = [
            (self.base / ".usr.bootstrap.lock",
             "operando sobre el bootstrap"),
            (self.prefix / "nix/var/nix/profiles/default.lock",
             "operando sobre el perfil"),
            (self.prefix / "nix/var/lib/termux-nix/lock.flock",
             "operando sobre el estado"),
        ]
        for lock_path, message in cases:
            with self.subTest(lock=str(lock_path)):
                fh = self.hold_lock(lock_path)
                try:
                    env = {**self.env,
                           "TERMUX_NIX_BOOTSTRAP_LOCK_TIMEOUT": "1"}
                    r = subprocess.run(
                        ["bash", str(SCRIPT), "install", "--swap", "--yes",
                         "--dest", str(self.dest), "--development-policy"],
                        env=env, capture_output=True, text=True, check=False)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(message, r.stderr)
                    self.assertTrue((self.prefix / "bin" /
                                     "marca-vieja").exists())
                    self.assertEqual((self.dest / "marca").read_text(),
                                     "nuevo\n")
                    self.assertFalse(tx.exists(),
                                     "no debe abrir tx si el lock falla")
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    fh.close()

    def test_swap_without_flock_fails_closed(self):
        self.prepare()
        # PATH sin flock: la operación mutante debe fallar cerrada.
        env = {**self.env, "PATH": self.path_without_flock()}
        r = subprocess.run(
            ["bash", str(SCRIPT), "install", "--swap", "--yes",
             "--dest", str(self.dest), "--development-policy"],
            env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("falta flock", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertFalse((self.base / ".usr.bootstrap-tx").exists())

    def test_swap_with_forced_mv_fallback(self):
        # Sin renameat2/python3: doble mv con rutas absolutas del prefijo.
        self.prepare()
        env = {**self.env, "TERMUX_NIX_FORCE_MV": "1"}
        subprocess.run(["bash", str(SCRIPT), "install", "--swap", "--yes",
                        "--dest", str(self.dest), "--development-policy"], env=env, check=True,
                       capture_output=True, text=True)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        subprocess.run(["bash", str(SCRIPT), "rollback", "--yes"], env=env,
                       check=True, capture_output=True, text=True)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())

    def test_swap_fuerza_mv_copiado_si_binario_depende_del_prefijo(self):
        # Simula /system/bin/mv -> symlink dentro del $PREFIX que se renombra:
        # tras el primer mv el symlink queda colgante; el fallback debe copiar
        # el binario real a un helper estable fuera de ambos prefijos.
        self.prepare()
        real_mv = shutil.which("mv")
        prefix_mv = self.prefix / "bin" / "mv"
        prefix_mv.parent.mkdir(parents=True, exist_ok=True)
        prefix_mv.unlink(missing_ok=True)
        shutil.copy2(real_mv, prefix_mv)
        prefix_mv.chmod(0o755)
        fakebin = self.base / "fakebin-symlink"
        fakebin.mkdir()
        (fakebin / "mv").symlink_to(prefix_mv)
        env = {**self.env, "TERMUX_NIX_FORCE_MV": "1",
               "PATH": f"{fakebin}:{os.environ['PATH']}"}
        r = subprocess.run(
            ["bash", str(SCRIPT), "install", "--swap", "--yes",
             "--dest", str(self.dest), "--development-policy"], env=env, capture_output=True,
            text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        self.assertEqual(list(self.base.glob(".termux-nix-mv.*")), [])

    def test_rollback_without_journal_fails(self):
        result = self.run_bootstrap("rollback", "--yes", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no hay journal", result.stderr)

    def test_install_verify_failure_restores_old_prefix(self):
        src = self.base / "src"
        self.make_prefix(src, "nuevo")
        (src / "bin" / "pkg").write_text("#!/bin/sh\nexit 1\n")
        (src / "bin" / "pkg").chmod(0o755)
        artifact = self.base / "bootstrap.tar.gz"
        sha = self.make_artifact(artifact, src)
        self.run_bootstrap("prepare", "--artifact", str(artifact),
                           "--sha256", sha, "--dest", str(self.dest),
                           "--development-policy")
        r = self.run_bootstrap("install", "--swap", "--yes",
                               "--dest", str(self.dest),
                               "--development-policy", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("swap revertido", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertFalse((self.prefix / "marca").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        # El prefijo antiguo (APT) no recibe estado Nix; el journal revertido
        # queda con el prefijo nuevo inactivo. Los ficheros lock de
        # coordinación pueden existir (no son estado Nix).
        state = self.prefix / "nix" / "var" / "lib" / "termux-nix"
        self.assertFalse((state / "bootstrap-swap.tsv").exists())
        self.assertFalse((state / "bootstrap-provenance.tsv").exists())
        self.assertFalse((state / "bootstrap-install.txid").exists())
        journal = self.dest / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertIn("phase=reverted", journal.read_text())

    def _fail_move_dest_to_prefix(self):
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        real_mv = shutil.which("mv")
        # Solo falla el movimiento $DEST -> $PREFIX del swap; journal_set y
        # la restauración usan otros orígenes/destinos y siguen funcionando.
        (fakebin / "mv").write_text(
            "#!/bin/sh\n"
            f"if [ \"$1\" = '{self.dest}' ] && [ \"$2\" = '{self.prefix}' ]; then\n"
            "  exit 1\n"
            "fi\n"
            f"exec '{real_mv}' \"$@\"\n")
        (fakebin / "mv").chmod(0o755)
        return {**self.env, "TERMUX_NIX_FORCE_MV": "1",
                "PATH": f"{fakebin}:{os.environ['PATH']}"}

    def test_swap_failure_restores_old_prefix(self):
        self.prepare()
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "install", "--swap", "--yes",
             "--dest", str(self.dest), "--development-policy"], env=env, capture_output=True,
            text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo original restaurado", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertEqual(list(self.base.glob("usr-n.old.*")), [])

    def test_signal_recovery_restores_original_in_all_states(self):
        # Extrae las funciones (sin el bucle CLI) y verifica que recover_mv_swap
        # devuelve siempre el prefijo original ante señal en cada estado.
        text = SCRIPT.read_text(encoding="utf-8")
        cut = text.index("\nwhile [ $# -gt 0 ]; do")
        lib = self.base / "bootstrap-lib.sh"
        lib.write_text(text[:cut] + "\n", encoding="utf-8")
        mv = shutil.which("mv")
        root = self.base / "rec"
        root.mkdir()
        cases = {
            "moving_a": [("bak", "old")],
            "moving_b_before": [("b", "new"), ("bak", "old")],
            "moving_b_after": [("a", "new"), ("bak", "old")],
            "moving_bak_pending": [("a", "new"), ("bak", "old")],
            "moving_bak_done": [("a", "new"), ("b", "old")],
        }
        for name, layout in cases.items():
            with self.subTest(name=name):
                base = root / name
                base.mkdir()
                a, b, bak = base / "a", base / "b", base / "b.old.1"
                for where, marker in layout:
                    d = {"a": a, "b": b, "bak": bak}[where]
                    d.mkdir()
                    (d / "marker").write_text(marker + "\n")
                state = "moving_a" if name == "moving_a" else (
                    "moving_b" if name.startswith("moving_b_") else "moving_bak")
                script = (
                    f"source '{lib}'; set +e; "
                    f"SWAP_STATE={state} SWAP_A='{a}' SWAP_B='{b}' "
                    f"SWAP_BAK='{bak}' SWAP_MV='{mv}' STABLE_MV_HELPER='' "
                    f"STABLE_MV_NEEDS_PREFIX_LIBS=0; recover_mv_swap; ")
                r = subprocess.run(["bash", "-c", script],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 130, r.stderr)
                self.assertEqual((a / "marker").read_text(), "old\n")
                if name == "moving_a":
                    self.assertFalse(b.exists())
                else:
                    self.assertEqual((b / "marker").read_text(), "new\n")
                    self.assertFalse(bak.exists())

    def test_rollback_failure_keeps_new_prefix_active(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        self.assertIn("phase=done", journal.read_text())
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "rollback", "--yes"], env=env,
            capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("el prefijo nuevo sigue activo", r.stderr)
        self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        self.assertIn("phase=done", journal.read_text())
        tx = self.base / ".usr.bootstrap-tx"
        self.assertTrue(tx.is_file())
        self.assertEqual(tx.stat().st_mode & 0o777, 0o600)
        self.assertIn("phase=restore_failed", tx.read_text())

    def test_failed_restoration_retains_tx_then_recover_is_idempotent(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        tx = self.base / ".usr.bootstrap-tx"
        tx_before = tx.read_text()
        env = self._fail_move_dest_to_prefix()
        r = subprocess.run(
            ["bash", str(SCRIPT), "rollback", "--yes"], env=env,
            capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("phase=restore_failed", tx.read_text())
        # La transacción y la procedencia del prefijo nuevo activo se conservan.
        self.assertTrue((self.prefix / "nix/var/lib/termux-nix/"
                         "bootstrap-provenance.tsv").is_file())
        self.assertTrue((self.dest / "bin" / "marca-vieja").exists())
        self.assertIn("txid=", tx_before)
        # Reintento con herramientas disponibles: recupera el original.
        r = self.run_bootstrap("recover", "--yes")
        self.assertIn("recuperación completada", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")
        self.assertIn("phase=recovered", tx.read_text())
        # Repetir recover/rollback es idempotente y no mueve nada.
        r = self.run_bootstrap("recover", "--yes")
        self.assertIn("nada que recuperar", r.stderr)
        r = self.run_bootstrap("rollback", "--yes")
        self.assertIn("rollback ya aplicado", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_recover_and_rollback_idempotent_after_success(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        for _ in range(2):
            r = self.run_bootstrap("recover", "--yes")
            self.assertIn("nada que recuperar", r.stderr)
            self.assertEqual((self.prefix / "marca").read_text(), "nuevo\n")
        self.run_bootstrap("rollback", "--yes")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        r = self.run_bootstrap("rollback", "--yes")
        self.assertIn("rollback ya aplicado", r.stderr)
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_rollback_recovers_interrupted_prepared_phase(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        journal = self.prefix / "nix" / "var" / "lib" / "termux-nix" / "bootstrap-swap.tsv"
        content = journal.read_text().replace("phase=done", "phase=prepared")
        journal.write_text(content)
        self.run_bootstrap("rollback", "--yes")
        self.assertTrue((self.prefix / "bin" / "marca-vieja").exists())
        self.assertEqual((self.dest / "marca").read_text(), "nuevo\n")

    def test_journal_and_rescue_permissions(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        state = self.prefix / "nix" / "var" / "lib" / "termux-nix"
        journal = state / "bootstrap-swap.tsv"
        rescue = state / "rescue-swap"
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        self.assertTrue(rescue.is_file())
        self.assertEqual(rescue.stat().st_mode & 0o777, 0o700)
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)
        text = rescue.read_text()
        self.assertIn(str(self.prefix), text)
        self.assertIn(str(self.dest), text)
        self.assertNotIn("@NEW@", text)
        self.assertNotIn("@OLD@", text)

    def test_cleanup_protects_active_old_backup_and_home(self):
        self.prepare()
        self.run_bootstrap("install", "--swap", "--yes",
                           "--dest", str(self.dest),
                           "--development-policy")
        r = self.run_bootstrap("cleanup", "--dest", str(self.prefix),
                               "--yes", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo activo", r.stderr)
        # $dest es el único respaldo del swap activo (APT/rollback).
        r = self.run_bootstrap("cleanup", "--dest", str(self.dest),
                               "--yes", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("prefijo anterior del swap activo", r.stderr)
        # Un prefijo inactivo no referenciado sí se puede limpiar.
        stale = self.base / "usr-stale"
        self.make_prefix(stale, "viejo")
        ro = stale / "nix" / "store" / "ro-dir"
        ro.mkdir(parents=True)
        (ro / "ro-file").write_text("x")
        (ro / "ro-file").chmod(0o444)
        ro.chmod(0o555)
        r = self.run_bootstrap("cleanup", "--dest", str(stale), "--yes")
        self.assertFalse(stale.exists())
        # Nunca HOME ni un directorio que lo contiene.
        fake_home_prefix = self.base / "usr-home"
        self.make_prefix(fake_home_prefix, "h")
        os.remove(fake_home_prefix / "bin" / "bash")
        (fake_home_prefix / "bin" / "bash").write_text("#!/bin/sh\n")
        (fake_home_prefix / "bin" / "bash").chmod(0o755)
        home_inside = fake_home_prefix / "home"
        home_inside.mkdir()
        env = {**self.env, "HOME": str(home_inside)}
        r = subprocess.run(
            ["bash", str(SCRIPT), "cleanup", "--dest", str(fake_home_prefix),
             "--yes"], env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("contiene HOME", r.stderr)
        self.assertTrue(fake_home_prefix.is_dir())


class BootstrapLockContractTests(BootstrapBase):
    def test_bootstrap_lock_keeps_profile_lock_empty_and_recovers_pid_file(self):
        lock = self.prefix / "nix/var/nix/profiles/default.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("12345\n")
        r = self.run_lib(
            'bootstrap_lock_acquire\n'
            'stat -c %s "$PREFIX/nix/var/nix/profiles/default.lock"\n'
            'bootstrap_lock_release\n', timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "0")
        self.assertEqual(lock.stat().st_size, 0)
        probe = subprocess.run(
            ["flock", "-n", str(lock), "-c", "true"], capture_output=True)
        self.assertEqual(probe.returncode, 0)


if __name__ == "__main__":
    unittest.main()
