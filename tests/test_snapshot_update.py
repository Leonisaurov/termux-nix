#!/usr/bin/env python3
"""Tests de actualización transaccional catálogo+flake (snapshot firmado)."""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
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
                      arch="x86_64", corrupt=None, key=None, extra_files=None):
        d = self.base / f"snap-{tag}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "catalog.tsv").write_text(catalog_text)
        subprocess.run(["bash", str(SIGN), str(key or self.key),
                        str(d / "catalog.tsv")], check=True)
        fd = d / "termux-flake"
        fd.mkdir(exist_ok=True)
        (fd / "flake.nix").write_text(flake_body)
        (fd / "packages.tsv").write_text(f"hello\t{tag}\t/data/data/com.termux/files/usr/nix/store/{tag}\n" if False else "")
        for rel, body in (extra_files or {}).items():
            path = fd / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf",
                        str(d / "termux-flake.tar.gz"), "-C", str(fd), "."],
                       check=True)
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
        # Nix 2.36 rechaza path de flake con symlink final; la ruta estable es
        # un directorio real con copia del snapshot actual.
        self.assertTrue(self.flake_old.is_dir())
        self.assertFalse(self.flake_old.is_symlink())
        self.assertEqual((self.flake_old / "flake.nix").read_text(),
                         '{ outputs = _: { packages = "A"; }; }\n')
        reg = json.loads((self.conf / "flake-registry.json").read_text())
        by_id = {e["from"]["id"]: e["to"]["path"] for e in reg["flakes"]}
        self.assertEqual(by_id["termux"], str(self.conf / "termux-flake"))
        self.assertEqual(by_id["templates"], str(self.conf / "termux-flake"))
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

    def _install_failing_mv(self, dest):
        fakebin = self.base / "fakebin"
        fakebin.mkdir(exist_ok=True)
        real_mv = shutil.which("mv")
        marker = self.base / "mv-failed.once"
        wrapper = fakebin / "mv"
        wrapper.write_text(
            "#!/bin/sh\n"
            f'if [ "$1" = "-Tf" ] && [ "$3" = "{dest}" ] '
            f'&& [ ! -e "{marker}" ]; then\n'
            f'  : > "{marker}"\n'
            "  exit 1\n"
            "fi\n"
            f'exec "{real_mv}" "$@"\n')
        wrapper.chmod(0o755)
        self.env["PATH"] = f"{fakebin}:{os.environ['PATH']}"
        return marker

    def test_update_falla_al_activar_current_restaura_estado_previo(self):
        cat_a = "hello\t1.0\t/nix/store/hello-a\n"
        sid_a = self.make_snapshot("A", cat_a, '{ outputs = _: "A"; }\n')
        self.run_update()
        stable_a = (self.conf / "termux-flake" / "flake.nix").read_text()
        reg_a = (self.conf / "flake-registry.json").read_text()
        marker = self._install_failing_mv(str(self.conf / "current"))
        cat_b = "hello\t2.0\t/nix/store/hello-b\n"
        sid_b = self.make_snapshot("B", cat_b, '{ outputs = _: "B"; }\n')
        r = self.run_update(expect_ok=False)
        self.assertIn("activar el snapshot", r.stderr)
        self.assertTrue(marker.exists())
        self.assertEqual(self.current_snapshot_dir().name, sid_a)
        self.assertEqual((self.conf / "termux-flake" / "flake.nix").read_text(),
                         stable_a)
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat_a)
        self.assertEqual((self.conf / "flake-registry.json").read_text(), reg_a)
        leftovers = [p.name for p in self.conf.iterdir()
                     if p.name.startswith((".termux-flake.", ".flake-registry.",
                                           ".catalog.tsv.", ".current."))]
        self.assertEqual(leftovers, [])
        # Reintento normal: activa B y deja ruta estable/catálogo coherentes.
        self.env["PATH"] = os.environ["PATH"]
        self.run_update()
        self.assertEqual(self.current_snapshot_dir().name, sid_b)
        self.assertEqual((self.conf / "termux-flake" / "flake.nix").read_text(),
                         '{ outputs = _: "B"; }\n')
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat_b)
        self.assertNotEqual(sid_a, sid_b)

    def test_update_falla_en_migracion_legacy_no_deja_estado_a_medias(self):
        cat_a = "hello\t1.0\t/nix/store/hello-a\n"
        self.make_snapshot("A", cat_a, '{ outputs = _: "A"; }\n')
        reg_before = (self.conf / "flake-registry.json").read_text()
        marker = self._install_failing_mv(str(self.conf / "current"))
        r = self.run_update(expect_ok=False)
        self.assertIn("activar el snapshot", r.stderr)
        self.assertTrue(marker.exists())
        self.assertFalse((self.conf / "current").exists()
                         or (self.conf / "current").is_symlink())
        self.assertTrue((self.conf / "catalog.tsv").is_file())
        self.assertFalse((self.conf / "catalog.tsv").is_symlink())
        self.assertEqual((self.conf / "catalog.tsv").read_text(),
                         self.old_catalog)
        self.assertEqual((self.conf / "termux-flake" / "flake.nix").read_text(),
                         '{ desc = "old"; }\n')
        self.assertEqual((self.conf / "flake-registry.json").read_text(),
                         reg_before)
        leftovers = [p.name for p in self.conf.iterdir()
                     if p.name.startswith((".termux-flake.", ".flake-registry.",
                                           ".catalog.tsv.", ".current."))]
        self.assertEqual(leftovers, [])

    def test_backup_flake_estable_si_cambian_plantillas_sin_flake_nix(self):
        body = '{ outputs = _: { packages = "mismo"; }; }\n'
        self.make_snapshot("A", "hello\t1\t/nix/store/a\n", body,
                           extra_files={"templates/default/flake.nix": "v1\n"})
        self.run_update()
        self.make_snapshot("B", "hello\t2\t/nix/store/b\n", body,
                           extra_files={"templates/default/flake.nix": "v2\n"})
        self.run_update()
        backups = sorted(self.conf.glob("legacy-stable-*/termux-flake"))
        self.assertTrue(backups, "no se creó backup al cambiar solo plantillas")
        self.assertTrue(any(
            (p / "templates" / "default" / "flake.nix").is_file()
            and (p / "templates" / "default" / "flake.nix").read_text() == "v1\n"
            for p in backups))
        self.assertEqual(
            (self.conf / "termux-flake" / "templates" / "default" / "flake.nix").read_text(),
            "v2\n")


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


class PublishRobustnessTests(unittest.TestCase):
    """Reintentos con verificación y archivado histórico reproducible."""

    @classmethod
    def setUpClass(cls):
        cls.script = (Path(__file__).resolve().parent.parent
                      / "scripts" / "publish-cache.sh").read_text()
        cls.publish_wf = (Path(__file__).resolve().parent.parent
                          / ".github" / "workflows" / "publish.yml").read_text()

    def test_descarga_robusta_y_verificacion(self):
        s = self.script
        self.assertIn("die_net() {", s)
        self.assertIn("exit 75", s)
        self.assertIn("download_release_asset()", s)
        self.assertIn("verify_local_asset()", s)
        self.assertIn("upload_release_assets()", s)
        self.assertIn("verify_uploaded_assets()", s)
        # Verifica tamaño y sha256 del asset del Release antes de moverlo.
        self.assertIn('actual_size=$(wc -c < "$path" | tr -d \' \')', s)
        self.assertIn('sha256sum "$path"', s)
        self.assertIn("digest", s)
        # Reintentos con backoff y descarga a temporal (nunca parcial al destino).
        self.assertIn('tmpdir=$(mktemp -d "$WORK/dl.XXXXXX")', s)
        self.assertIn('sleep $((attempt * 5))', s)
        self.assertIn('sleep $((attempt * 10))', s)
        # El tar troceado se descarga con el helper y se valida completo.
        self.assertIn('download_release_asset "$part" "$parts_dir/$part"', s)
        self.assertIn('tar -tzf "$out" >/dev/null 2>&1', s)
        self.assertNotIn(
            'gh release download "$SOURCE_TAG" --repo "$REPO" --dir "$parts_dir"',
            s)
        # El estado se sube/verifica después del índice (transacción idempotente).
        self.assertIn('verify_uploaded_assets "$SOURCE_TAG" "$NARINFO_INDEX_TAR"', s)
        self.assertGreaterEqual(
            s.count('verify_uploaded_assets "$SOURCE_TAG" "$STATE_FILE"'), 2)

    def test_archivo_historico_incluye_metadatos_e_indice_narinfo(self):
        s = self.script
        prune = (Path(__file__).resolve().parent.parent
                 / "scripts" / "prune-snapshots.py").read_text()
        self.assertIn('f"manifest-{arch}-{sid}.json"', prune)
        self.assertIn('f"nix-cache-info-{arch}-{sid}.txt"', prune)
        self.assertIn('f"narinfo-index-{arch}-{sid}.tar.gz"', prune)
        self.assertIn('f"flake-{arch}-{sid}.tar.gz"', prune)
        self.assertIn("--retention 20", s)
        self.assertIn('"retention": retention', prune)
        # La poda conserva pins vigentes y verifica NAR referenciados.
        self.assertIn("pins_by_sid", prune)
        self.assertIn("--verify-nars", prune)
        self.assertIn("prune-snapshots.py", s)
        # Los assets se verifican antes de publicar el índice que los declara.
        pos_assets = s.index(
            'verify_uploaded_assets "$hist_tag" "$snapshot_assets_dir"/*')
        pos_idx = s.index('upload_release_assets "$hist_tag" "$hist_idx"')
        pos_done = s.index("snapshot histórico publicado:")
        self.assertLess(pos_assets, pos_idx)
        self.assertLess(pos_idx, pos_done)
        # Un índice histórico ilegible no se sobrescribe como nuevo.
        self.assertIn("snapshots-$ARCH.json ilegible o inconsistente", s)

    def test_workflow_publish_reintenta_solo_transitorio(self):
        wf = self.publish_wf
        self.assertIn("rc=75", wf)
        self.assertIn('if [ "$rc" -eq 75 ] && [ "$attempt" -lt 2 ]', wf)
        self.assertIn("sin reintento de lógica/integridad", wf)
        self.assertIn("tests.test_snapshot_update", wf)

    def test_sin_cambios_no_cambia_manifest_snapshot_ni_id(self):
        """Ejecuta los bloques reales de manifest/snapshot de publish-cache.sh
        dos veces sin cambios: mismo manifest, mismo snapshot.json, mismo id y
        acción `unchanged` (sin re-firmar ni churn histórico)."""
        blocks = re.findall(r"<<'PY'\n(.*?)\nPY\n", self.script, re.S)
        manifest_block = next(b for b in blocks
                              if 'prev_path = index / "manifest.json"' in b)
        snapshot_block = next(b for b in blocks if "action_out.write_text" in b)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        index = base / "index"
        index.mkdir()
        (index / "catalog.tsv").write_text(
            "hello\t1.0\t/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-hello\n")
        (index / "catalog.tsv.sig").write_bytes(b"catalog-sig")
        (index / "termux-flake.tar.gz").write_bytes(b"flake-bytes")
        (index / "termux-flake.tar.gz.sig").write_bytes(b"flake-sig")
        (index / "nix-cache-info").write_text("StoreDir: /nix/store\n")
        pub = base / "public.key"
        pub.write_text("termux-catalog: pub\n")
        out = base / "publish-manifest-x86_64.json"
        sid_out = base / "snapshot.id"
        action_out = base / "snapshot.action"

        def run_block(code, *args):
            proc = subprocess.run(
                [sys.executable, "-", *args], input=code,
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc

        def run_manifest():
            run_block(manifest_block, str(out), "x86_64", str(index),
                      str(index / "catalog.tsv"), "nar-x86_64", str(pub))

        def run_snapshot():
            run_block(snapshot_block, str(index), "x86_64",
                      str(sid_out), str(action_out))
            return sid_out.read_text().strip(), action_out.read_text().strip()

        run_manifest()
        (index / "manifest.json.sig").write_bytes(b"manifest-sig")
        manifest1 = (index / "manifest.json").read_bytes()
        sid1, action1 = run_snapshot()
        snap1 = (index / "snapshot.json").read_bytes()
        self.assertEqual(action1, "new")
        # El id coincide con la fórmula canónica que verifica el cliente
        # snapshot_check (hash de arch + components sha256/size).
        snap = json.loads(snap1)
        canonical = {"arch": "x86_64", "components": {
            k: {"sha256": v["sha256"], "size": v["size"]}
            for k, v in sorted(snap["components"].items())}}
        expected = hashlib.sha256(json.dumps(
            canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(sid1, expected)

        # Segunda pasada sin cambios: mismos bytes y acción unchanged.
        run_manifest()
        self.assertEqual((index / "manifest.json").read_bytes(), manifest1)
        self.assertEqual(out.read_bytes(), manifest1)
        sid2, action2 = run_snapshot()
        self.assertEqual(sid2, sid1)
        self.assertEqual(action2, "unchanged")
        self.assertEqual((index / "snapshot.json").read_bytes(), snap1)

        # Un cambio real de contenido sí produce snapshot nuevo.
        (index / "catalog.tsv").write_text(
            "hello\t2.0\t/nix/store/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-hello\n")
        run_manifest()
        sid3, action3 = run_snapshot()
        self.assertEqual(action3, "new")
        self.assertNotEqual(sid3, sid1)

    def test_genera_flake_reutiliza_generated_previo(self):
        s = self.script
        self.assertIn("prev_generated", s)
        self.assertIn("--generated \"$flake_generated\"", s)
        self.assertIn("flake_generated=$(date -u", s)


if __name__ == "__main__":
    unittest.main()
