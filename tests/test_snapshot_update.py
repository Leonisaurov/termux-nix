#!/usr/bin/env python3
"""Tests de actualización transaccional catálogo+flake (snapshot firmado)."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"
SIGN = ROOT / "scripts" / "sign-metadata.sh"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


class SnapshotUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keydir = Path(tempfile.mkdtemp())
        cls.key = cls.keydir / "meta.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(cls.key)], check=True,
                       capture_output=True)
        der = subprocess.run(["openssl", "pkey", "-in", str(cls.key),
                              "-pubout", "-outform", "DER"],
                             check=True, capture_output=True).stdout
        pub_b64 = base64.b64encode(der).decode()
        src = SCRIPT.read_text()
        src = src.replace(
            "CATALOG_METADATA_PUB='MCowBQYDK2VwAyEAfNaV/CbLir2EoRvFeyoA/77Wck1k8Mkx2hYe24H47ig='",
            f"CATALOG_METADATA_PUB='{pub_b64}'")
        # Sin main para poder sourcear las funciones.
        src = src.replace('\nmain "$@"\n', "\n")
        cls.lib = cls.keydir / "termux-nix-lib.sh"
        cls.lib.write_text(src)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.keydir, ignore_errors=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.prefix = self.base / "usr"
        self.conf = self.prefix / "nix" / "etc"
        self.state = self.prefix / "nix" / "var" / "lib" / "termux-nix"
        self.profiles = self.prefix / "nix" / "var" / "nix" / "profiles"
        for d in (self.conf, self.state, self.profiles):
            d.mkdir(parents=True, exist_ok=True)
        self.serve = self.base / "serve"
        self.serve.mkdir()
        # Instalación legacy M12: catálogo/flake sueltos.
        self.old_catalog = "old\t0.1\t/data/data/com.termux/files/usr/nix/store/old\n"
        (self.conf / "catalog.tsv").write_text(self.old_catalog)
        (self.conf / "catalog.tsv.sig").write_bytes(b"old-signature")
        self.flake_old = self.conf / "termux-flake"
        self.flake_old.mkdir()
        (self.flake_old / "flake.nix").write_text('{ desc = "old"; }\n')
        (self.flake_old / "packages.tsv").write_text("")
        (self.conf / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n"
            "substituters = https://example.invalid/cache\n"
            f"flake-registry = {self.conf / 'flake-registry.json'}\n")
        (self.conf / "flake-registry.json").write_text(json.dumps({
            "version": 2,
            "flakes": [{"from": {"type": "indirect", "id": "termux"},
                        "to": {"type": "path", "id": "x",
                               "path": str(self.flake_old)}}],
        }))
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "TERMUX_NIX_ARCH": "x86_64",
            "SERVE": str(self.serve),
            "TERMUX_NIX_TIMING": "0",
        }

    def make_snapshot(self, tag, catalog_text, flake_body='{ outputs = _: {}; }\n',
                      arch="x86_64", corrupt=None, key=None):
        d = self.base / f"snap-{tag}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "catalog.tsv").write_text(catalog_text)
        subprocess.run(["bash", str(SIGN), str(key or self.key),
                        str(d / "catalog.tsv")], check=True)
        fd = d / "termux-flake"
        fd.mkdir(exist_ok=True)
        (fd / "flake.nix").write_text(flake_body)
        (fd / "packages.tsv").write_text(f"hello\t{tag}\t/data/data/com.termux/files/usr/nix/store/{tag}\n" if False else "")
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf",
                        str(d / "termux-flake.tar.gz"), "-C", str(fd),
                        "flake.nix", "packages.tsv"], check=True)
        subprocess.run(["bash", str(SIGN), str(key or self.key),
                        str(d / "termux-flake.tar.gz")], check=True)
        comps = {}
        for name in ("catalog.tsv", "catalog.tsv.sig",
                     "termux-flake.tar.gz", "termux-flake.tar.gz.sig"):
            p = d / name
            comps[name] = {"sha256": sha256_file(p),
                           "size": p.stat().st_size}
        # Componente opcional como en la publicación real (pkg_update no lo
        # descarga; la firma del snapshot lo ata pero no lo exige local).
        (d / "manifest.json").write_text('{"arch": "x86_64"}\n')
        comps["manifest.json"] = {"sha256": sha256_file(d / "manifest.json"),
                                  "size": (d / "manifest.json").stat().st_size}
        canonical = {
            "arch": arch,
            "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                           for k, v in sorted(comps.items())},
        }
        sid = hashlib.sha256(json.dumps(
            canonical, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        snap = {"schema": 1, "arch": arch, "snapshot": sid,
                "generated": "2026-12-16T00:00:00Z", "components": comps}
        (d / "snapshot.json").write_text(json.dumps(snap, sort_keys=True))
        subprocess.run(["bash", str(SIGN), str(key or self.key),
                        str(d / "snapshot.json")], check=True)
        # Publicar en el directorio servido (solo los 6 ficheros del contrato).
        for name in ("snapshot.json", "snapshot.json.sig", "catalog.tsv",
                     "catalog.tsv.sig", "termux-flake.tar.gz",
                     "termux-flake.tar.gz.sig"):
            src = d / name
            data = src.read_bytes()
            if corrupt == name:
                data = data + b"X"
            (self.serve / name).write_bytes(data)
        return sid

    def run_update(self, expect_ok=True):
        # http_get falso: sirve desde $SERVE por basename de la URL.
        cmd = (
            f'set -euo pipefail\n'
            f'source "{self.lib}"\n'
            'http_get() {\n'
            '  local url=$1\n'
            '  local dest=$2\n'
            '  local base=${url##*/}\n'
            '  [ -f "$SERVE/$base" ] || return 1\n'
            '  cp "$SERVE/$base" "$dest"\n'
            '}\n'
            'pkg_update\n'
        )
        r = subprocess.run(["bash", "-c", cmd], capture_output=True,
                           text=True, env=self.env)
        if expect_ok:
            self.assertEqual(r.returncode, 0,
                             f"pkg_update falló:\n{r.stdout}\n{r.stderr}")
        else:
            self.assertNotEqual(r.returncode, 0,
                                f"pkg_update debió fallar:\n{r.stdout}\n{r.stderr}")
        return r

    def current_snapshot_dir(self):
        cur = self.conf / "current"
        self.assertTrue(cur.is_symlink(), f"current no es symlink en {self.conf}")
        target = (self.conf / os.readlink(cur)).resolve()
        return target

    def test_update_legacy_migra_a_snapshot_atomico(self):
        new_cat = "hello\t2.12.3\t/data/data/com.termux/files/usr/nix/store/x-hello\n"
        sid = self.make_snapshot("A", new_cat,
                                 '{ outputs = _: { packages = "A"; }; }\n')
        r = self.run_update()
        self.assertIn("snapshot", r.stderr)
        snap_dir = self.current_snapshot_dir()
        self.assertEqual(snap_dir.name, sid)
        # catalog.tsv/.sig y flake quedan detrás de current.
        self.assertTrue((self.conf / "catalog.tsv").is_symlink())
        self.assertEqual(os.readlink(self.conf / "catalog.tsv"),
                         "current/catalog.tsv")
        self.assertEqual((self.conf / "catalog.tsv").read_text(), new_cat)
        self.assertTrue((self.conf / "catalog.tsv.sig").is_symlink())
        self.assertFalse(self.flake_old.exists())
        reg = json.loads((self.conf / "flake-registry.json").read_text())
        self.assertTrue(reg["flakes"][0]["to"]["path"].endswith(
            "/current/termux-flake"))
        self.assertEqual(
            (self.conf / "current" / "termux-flake" / "flake.nix").read_text(),
            '{ outputs = _: { packages = "A"; }; }\n')
        self.assertTrue((snap_dir / "snapshot.json.sig").is_file())
        # El estado anterior se conserva íntegro en un snapshot legacy.
        legacy = [p for p in (self.conf / "snapshots").iterdir()
                  if p.name.startswith("legacy-")]
        self.assertEqual(len(legacy), 1, legacy)
        self.assertEqual((legacy[0] / "catalog.tsv").read_text(), self.old_catalog)
        self.assertEqual((legacy[0] / "termux-flake" / "flake.nix").read_text(),
                         '{ desc = "old"; }\n')

    def test_update_rechaza_componentes_incoherentes_sin_tocar_estado(self):
        cat_a = "hello\t1.0\t/nix/store/hello-a\n"
        sid_a = self.make_snapshot("A", cat_a, '{ outputs = _: "A"; }\n')
        self.run_update()
        self.assertEqual(self.current_snapshot_dir().name, sid_a)
        # Snapshot B con catalog.tsv manipulado tras firmar: hash no coincide.
        cat_b = "hello\t2.0\t/nix/store/hello-b\n"
        sid_b = self.make_snapshot("B", cat_b, '{ outputs = _: "B"; }\n',
                                   corrupt="catalog.tsv")
        self.assertNotEqual(sid_a, sid_b)
        r = self.run_update(expect_ok=False)
        self.assertTrue("incoherente" in r.stderr
                        or "NO es válida" in r.stderr, r.stderr)
        self.assertEqual(self.current_snapshot_dir().name, sid_a)
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat_a)
        self.assertEqual(
            (self.conf / "current" / "termux-flake" / "flake.nix").read_text(),
            '{ outputs = _: "A"; }\n')

    def test_update_rechaza_firma_y_arquitectura(self):
        cat = "hello\t1.0\t/nix/store/hello\n"
        sid = self.make_snapshot("A", cat)
        self.run_update()
        # Arquitectura distinta: fallo antes de migrar/cambiar nada.
        cat_b = "hello\t2.0\t/nix/store/hello2\n"
        self.make_snapshot("B", cat_b, arch="aarch64")
        r = self.run_update(expect_ok=False)
        self.assertIn("incoherente", r.stderr)
        self.assertEqual(self.current_snapshot_dir().name, sid)
        # Firma de snapshot alterada.
        (self.serve / "snapshot.json.sig").write_bytes(b"bad-signature")
        r = self.run_update(expect_ok=False)
        self.assertIn("firma de snapshot.json NO es válida", r.stderr)
        self.assertEqual(self.current_snapshot_dir().name, sid)
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat)

    def test_update_mezcla_de_snapshots_rechazada(self):
        cat_a = "hello\t1.0\t/nix/store/hello-a\n"
        sid_a = self.make_snapshot("A", cat_a, '{ outputs = _: "A"; }\n')
        self.run_update()
        cat_b = "hello\t2.0\t/nix/store/hello-b\n"
        sid_b = self.make_snapshot("B", cat_b, '{ outputs = _: "B"; }\n')
        # Sirve snapshot.json de B pero flake+sig (válidos) de A: cada firma
        # es válida por separado, pero no pertenecen al mismo snapshot.
        for name in ("termux-flake.tar.gz", "termux-flake.tar.gz.sig"):
            (self.serve / name).write_bytes(
                (self.base / "snap-A" / name).read_bytes())
        r = self.run_update(expect_ok=False)
        self.assertIn("incoherente", r.stderr)
        self.assertEqual(self.current_snapshot_dir().name, sid_a)
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat_a)
        self.assertNotEqual(sid_a, sid_b)

    def test_update_idempotente_y_retencion(self):
        ids = []
        for tag in ("A", "B", "C", "D"):
            cat = f"hello\t{tag}\t/nix/store/{tag}\n"
            ids.append(self.make_snapshot(tag, cat, f'{{ outputs = _: "{tag}"; }}\n'))
            self.run_update()
        self.assertEqual(self.current_snapshot_dir().name, ids[-1])
        snaps = sorted(p.name for p in (self.conf / "snapshots").iterdir()
                       if p.is_dir())
        # Actual + 2 anteriores exactos (el legacy y A se podaron).
        self.assertEqual(len(snaps), 3, snaps)
        self.assertIn(ids[-1], snaps)
        self.assertIn(ids[-2], snaps)
        self.assertIn(ids[-3], snaps)
        self.assertNotIn(ids[0], snaps)
        # Reaplicar el mismo snapshot (ya existente) es idempotente y
        # mantiene catálogo/flake coherentes.
        self.make_snapshot("D", f"hello\tD\t/nix/store/D\n",
                           '{ outputs = _: "D"; }\n')
        self.run_update()
        self.assertEqual(self.current_snapshot_dir().name, ids[-1])
        self.assertEqual((self.conf / "catalog.tsv").read_text(),
                         "hello\tD\t/nix/store/D\n")
        self.assertTrue((self.conf / "catalog.tsv").is_symlink())

    def test_temporales_colgados_se_limpian_bajo_lock(self):
        sid = self.make_snapshot("A", "hello\t1\t/nix/store/a\n")
        stale = self.conf / ".update.99999"
        stale.mkdir()
        (stale / "basura").write_text("x")
        self.run_update()
        self.assertFalse(stale.exists())
        self.assertEqual(self.current_snapshot_dir().name, sid)


class PublishSharedAssetTests(unittest.TestCase):
    """El Release catalog-cache es compartido por x86_64 y aarch64: los
    metadatos que se suben a su raíz deben llevar la arquitectura en el
    nombre o las dos publicaciones concurrentes se pisan."""

    def test_assets_de_metadatos_llevan_arch(self):
        script = (Path(__file__).resolve().parent.parent
                  / "scripts" / "publish-cache.sh").read_text()
        self.assertIn('catalog-$ARCH.tsv', script)
        self.assertIn('snapshot-$ARCH.json', script)
        self.assertIn('cp "$INDEX/snapshot.json" "$assets_dir/snapshot-$ARCH.json"',
                      script)
        self.assertNotIn('upload_files+=("$CATALOG_OUT")', script)
        self.assertNotIn('upload_files+=("$INDEX/snapshot.json")', script)


if __name__ == "__main__":
    unittest.main()
