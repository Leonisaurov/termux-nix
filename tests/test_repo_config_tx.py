#!/usr/bin/env python3
"""P0.B: registro/config multirrepósito y sync transaccional de fuentes."""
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
ARCH = "x86_64"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RepoConfigTxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keydir = Path(tempfile.mkdtemp())
        cls.key = cls.keydir / "meta.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(cls.key)], check=True, capture_output=True)
        der = subprocess.run(["openssl", "pkey", "-in", str(cls.key),
                              "-pubout", "-outform", "DER"],
                             check=True, capture_output=True).stdout
        pub_b64 = base64.b64encode(der).decode()
        src = SCRIPT.read_text()
        src = src.replace(
            "CATALOG_METADATA_PUB='MCowBQYDK2VwAyEAfNaV/CbLir2EoRvFeyoA/77Wck1k8Mkx2hYe24H47ig='",
            f"CATALOG_METADATA_PUB='{pub_b64}'")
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
        self.nixroot = self.prefix / "nix"
        self.state = self.nixroot / "var" / "lib" / "termux-nix"
        self.profiles = self.nixroot / "var" / "nix" / "profiles"
        for d in (self.conf, self.state, self.profiles,
                  self.prefix / "bin", self.nixroot / "bin"):
            d.mkdir(parents=True, exist_ok=True)
        self.serve = self.base / "serve"
        self.serve.mkdir()
        self.main_conf = self.conf / "nix.conf"
        self.sys_conf = self.prefix / "etc" / "nix" / "nix.conf"
        self.sys_conf.parent.mkdir(parents=True, exist_ok=True)
        for c in (self.main_conf, self.sys_conf):
            c.write_text(
                "experimental-features = nix-command flakes\n"
                "sandbox = false\n"
                "custom-option = intacto\n"
                "substituters = https://example.invalid/cache/x86_64\n"
                "require-sigs = true\n"
                f"flake-registry = {self.conf / 'flake-registry.json'}\n")
        self.reg = self.conf / "flake-registry.json"
        self.reg.write_text(json.dumps({
            "version": 2,
            "flakes": [
                {"from": {"type": "indirect", "id": "p0-usuario"},
                 "to": {"type": "path", "path": "/tmp/p0-usuario"}},
                {"from": {"type": "indirect", "id": "termux"},
                 "to": {"type": "path", "path": "/viejo"}},
            ],
        }, indent=2) + "\n")
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "TERMUX_NIX_ARCH": ARCH,
            "SERVE": str(self.serve),
        }

    def sign(self, path: Path) -> None:
        subprocess.run(["bash", str(SIGN), str(self.key), str(path)],
                       check=True, capture_output=True)

    def make_main_snapshot(self, tag, catalog_text):
        d = self.base / f"snap-{tag}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "catalog.tsv").write_text(catalog_text)
        self.sign(d / "catalog.tsv")
        fd = d / "termux-flake"
        fd.mkdir(exist_ok=True)
        (fd / "flake.nix").write_text("{ outputs = _: {}; }\n")
        (fd / "packages.tsv").write_text("")
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf",
                        str(d / "termux-flake.tar.gz"), "-C", str(fd), "."],
                       check=True)
        self.sign(d / "termux-flake.tar.gz")
        comps = {}
        for name in ("catalog.tsv", "catalog.tsv.sig",
                     "termux-flake.tar.gz", "termux-flake.tar.gz.sig"):
            p = d / name
            comps[name] = {"sha256": sha256_file(p), "size": p.stat().st_size}
        canonical = {
            "arch": ARCH,
            "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                           for k, v in sorted(comps.items())},
        }
        sid = hashlib.sha256(json.dumps(
            canonical, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        snap = {"schema": 1, "arch": ARCH, "snapshot": sid,
                "generated": "2026-12-22T00:00:00Z", "components": comps}
        (d / "snapshot.json").write_text(json.dumps(snap, sort_keys=True))
        self.sign(d / "snapshot.json")
        for name in ("snapshot.json", "snapshot.json.sig", "catalog.tsv",
                     "catalog.tsv.sig", "termux-flake.tar.gz",
                     "termux-flake.tar.gz.sig"):
            shutil.copy2(d / name, self.serve / name)
        return sid

    def make_source(self, sid, rows, version_tag="A", *, bad_sig=False,
                    package_path_override=None):
        """Publica catálogo+flake firmados coherentes para una fuente."""
        base = self.serve / "repos" / sid / ARCH
        base.mkdir(parents=True, exist_ok=True)
        cat_text = "".join(f"{n}\t{v}\t{p}\n" for n, v, p in rows)
        plain = self.base / f"src-{sid}-{version_tag}"
        if plain.exists():
            shutil.rmtree(plain)
        plain.mkdir(parents=True)
        (plain / "catalog.tsv").write_text(cat_text)
        self.sign(plain / "catalog.tsv")
        flake = plain / "flake"
        flake.mkdir()
        (flake / "flake.nix").write_text(
            f'{{ description = "{sid}-{version_tag}"; outputs = _: {{}}; }}\n')
        (flake / "flake.lock").write_text(json.dumps({
            "nodes": {"root": {"inputs": {}}}, "root": "root", "version": 7,
        }, indent=2, sort_keys=True) + "\n")
        pkg_rows = []
        catalog_pkgs = {}
        for n, v, p in rows:
            out = package_path_override(n, p) if package_path_override else p
            attr = n.replace(".", "_")
            pkg_rows.append(f"{n}\t{attr}\t{out}")
            catalog_pkgs[attr] = {"aptName": n, "outPath": p, "version": v}
        (flake / "packages.tsv").write_text("\n".join(pkg_rows) + "\n")
        (flake / "catalog.json").write_text(json.dumps({
            "schema": 1, "arch": ARCH, "system": f"{ARCH}-android",
            "packages": catalog_pkgs,
        }, sort_keys=True, separators=(",", ":")) + "\n")
        tar = plain / f"termux-{sid.removeprefix('termux-')}-flake.tar.gz"
        subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                        "--group=0", "--numeric-owner", "-czf", str(tar),
                        "-C", str(flake), "."], check=True)
        self.sign(tar)
        shutil.copy2(plain / "catalog.tsv", base / f"catalog-{ARCH}.tsv")
        shutil.copy2(plain / "catalog.tsv.sig", base / f"catalog-{ARCH}.tsv.sig")
        shutil.copy2(tar, base / f"termux-{sid.removeprefix('termux-')}-flake.tar.gz")
        shutil.copy2(Path(str(tar) + ".sig"),
                     base / f"termux-{sid.removeprefix('termux-')}-flake.tar.gz.sig")
        if bad_sig:
            p = base / f"catalog-{ARCH}.tsv.sig"
            data = bytearray(p.read_bytes())
            data[0] ^= 0xFF
            p.write_bytes(bytes(data))

    def run_update(self):
        cmd = (
            f'set -euo pipefail\n'
            f'source "{self.lib}"\n'
            'http_get() {\n'
            '  local url=$1 dest=$2 rel\n'
            '  case "$url" in\n'
            '    */cache/repos/*) rel=${url#*/cache/} ;;\n'
            '    *) rel=${url##*/} ;;\n'
            '  esac\n'
            '  [ -f "$SERVE/$rel" ] || return 1\n'
            '  cp "$SERVE/$rel" "$dest"\n'
            '}\n'
            'pkg_update\n'
        )
        return subprocess.run(["bash", "-c", cmd], capture_output=True,
                              text=True, env=self.env)

    def run_lib(self, body):
        cmd = f'set -euo pipefail\nsource "{self.lib}"\n{body}\n'
        return subprocess.run(["bash", "-c", cmd], capture_output=True,
                              text=True, env=self.env)

    def registry_ids(self):
        d = json.loads(self.reg.read_text())
        return [e["from"]["id"] for e in d["flakes"]]

    def test_sync_fuentes_registro_config_unificados_idempotente_y_disable(self):
        sid = self.make_main_snapshot(
            "A", "hello\t1.0\t/data/data/com.termux/files/usr/nix/store/x-hello\n")
        gpath = "/data/data/com.termux/files/usr/nix/store/g-glibc-runner"
        xpath = "/data/data/com.termux/files/usr/nix/store/x-xeyes"
        self.make_source("termux-glibc", [("glibc-runner", "2.0-3", gpath)])
        self.make_source("termux-x11", [
            ("xeyes", "1.3.1", xpath),
            ("libxml++-2.6", "2.42.2-3",
             "/data/data/com.termux/files/usr/nix/store/x-libxml"),
        ])
        (self.conf / "repos.enabled").write_text("termux-glibc\ntermux-x11\n")
        r = self.run_update()
        self.assertEqual(r.returncode, 0, r.stderr)
        # Snapshot main y catálogos/flakes por fuente instalados.
        self.assertEqual(os.readlink(self.conf / "current"), f"snapshots/{sid}")
        for src, name in (("termux-glibc", "glibc-runner"),
                          ("termux-x11", "xeyes")):
            cat = self.conf / "repos" / src / f"catalog-{ARCH}.tsv"
            self.assertTrue(cat.is_file(), src)
            self.assertIn(name, cat.read_text())
            fd = self.conf / "repos" / src / "termux-flake"
            for f in ("flake.nix", "flake.lock", "packages.tsv", "catalog.json"):
                self.assertTrue((fd / f).is_file(), f"{src}/{f}")
        # Registro: termux/templates + ambas fuentes + entrada personalizada.
        ids = self.registry_ids()
        for want in ("termux", "templates", "p0-usuario",
                     "termux-glibc", "termux-x11"):
            self.assertIn(want, ids)
        self.assertEqual(len(ids), len(set(ids)))
        # Ambos nix.conf con main, unión de fuentes, require-sigs y opción ajena.
        for conf in (self.main_conf, self.sys_conf):
            text = conf.read_text()
            self.assertIn("substituters = https://example.invalid/cache/x86_64", text)
            self.assertIn("custom-option = intacto", text)
            self.assertIn("require-sigs = true", text)
            self.assertIn("extra-substituters = ", text)
            self.assertIn("repos/termux-glibc/x86_64", text)
            self.assertIn("repos/termux-x11/x86_64", text)
            self.assertEqual(text.count("# termux-nix-substituters-begin"), 1)
            self.assertNotIn("# termux-nix-fuente:", text.split(
                "# termux-nix-substituters-begin")[0])
        # Idempotencia: segunda actualización no duplica bloques ni cambia bytes.
        reg_before = self.reg.read_text()
        main_before = self.main_conf.read_text()
        sys_before = self.sys_conf.read_text()
        r2 = self.run_update()
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(self.reg.read_text(), reg_before)
        self.assertEqual(self.main_conf.read_text(), main_before)
        self.assertEqual(self.sys_conf.read_text(), sys_before)
        # Disable de una fuente: solo quita su ID de registro/config; snapshot
        # local, la otra fuente y el alias personalizado quedan.
        (self.conf / "repos.enabled").write_text("termux-x11\n")
        r3 = self.run_update()
        self.assertEqual(r3.returncode, 0, r3.stderr)
        ids = self.registry_ids()
        self.assertNotIn("termux-glibc", ids)
        for keep in ("termux", "templates", "p0-usuario", "termux-x11"):
            self.assertIn(keep, ids)
        self.assertTrue((self.conf / "repos" / "termux-glibc"
                         / f"catalog-{ARCH}.tsv").is_file())
        for conf in (self.main_conf, self.sys_conf):
            text = conf.read_text()
            self.assertNotIn("repos/termux-glibc/x86_64", text)
            self.assertIn("repos/termux-x11/x86_64", text)
            self.assertIn("custom-option = intacto", text)
        # Re-enable sin update: se restaura desde snapshot local y config.
        r4 = self.run_lib("repo_enable termux-glibc")
        self.assertEqual(r4.returncode, 0, r4.stderr)
        self.assertIn("termux-glibc", self.registry_ids())
        for conf in (self.main_conf, self.sys_conf):
            self.assertIn("repos/termux-glibc/x86_64", conf.read_text())

    def test_fallo_firma_fuente_no_mezcla_generaciones_ni_toca_estado(self):
        sid_a = self.make_main_snapshot(
            "A", "hello\t1.0\t/data/data/com.termux/files/usr/nix/store/x-hello\n")
        g1 = "/data/data/com.termux/files/usr/nix/store/g1-glibc-runner"
        x1 = "/data/data/com.termux/files/usr/nix/store/x1-xeyes"
        self.make_source("termux-glibc", [("glibc-runner", "1.0", g1)])
        self.make_source("termux-x11", [("xeyes", "1.0", x1)])
        (self.conf / "repos.enabled").write_text("termux-glibc\ntermux-x11\n")
        r = self.run_update()
        self.assertEqual(r.returncode, 0, r.stderr)
        snap_cur = os.readlink(self.conf / "current")
        reg_old = self.reg.read_text()
        main_old = self.main_conf.read_text()
        sys_old = self.sys_conf.read_text()
        cat_g_old = (self.conf / "repos" / "termux-glibc"
                     / f"catalog-{ARCH}.tsv").read_text()
        flake_g_old = (self.conf / "repos" / "termux-glibc" /
                       "termux-flake" / "flake.nix").read_text()
        # Snapshot main B válido + glibc actualizada válida + x11 con firma mala.
        self.make_main_snapshot(
            "B", "hello\t2.0\t/data/data/com.termux/files/usr/nix/store/y-hello\n")
        g2 = "/data/data/com.termux/files/usr/nix/store/g2-glibc-runner"
        x2 = "/data/data/com.termux/files/usr/nix/store/x2-xeyes"
        self.make_source("termux-glibc", [("glibc-runner", "2.0", g2)],
                         version_tag="B")
        self.make_source("termux-x11", [("xeyes", "2.0", x2)],
                         version_tag="B", bad_sig=True)
        r2 = self.run_update()
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("firma", r2.stderr + r2.stdout)
        # Nada cambia: ni main, ni fuentes, ni registro/config.
        self.assertEqual(os.readlink(self.conf / "current"), snap_cur)
        self.assertEqual(self.reg.read_text(), reg_old)
        self.assertEqual(self.main_conf.read_text(), main_old)
        self.assertEqual(self.sys_conf.read_text(), sys_old)
        self.assertEqual((self.conf / "repos" / "termux-glibc"
                          / f"catalog-{ARCH}.tsv").read_text(), cat_g_old)
        self.assertEqual((self.conf / "repos" / "termux-glibc" /
                          "termux-flake" / "flake.nix").read_text(), flake_g_old)
        self.assertFalse((self.conf / ".reposync-stage").exists())
        self.assertFalse((self.conf / ".reposync.tx").exists())

    def test_flake_incoherente_con_catalogo_rechazado_sin_estado_nuevo(self):
        self.make_main_snapshot(
            "A", "hello\t1.0\t/data/data/com.termux/files/usr/nix/store/x-hello\n")
        g1 = "/data/data/com.termux/files/usr/nix/store/g1-glibc-runner"
        self.make_source("termux-glibc", [("glibc-runner", "1.0", g1)])
        (self.conf / "repos.enabled").write_text("termux-glibc\n")
        r = self.run_update()
        self.assertEqual(r.returncode, 0, r.stderr)
        reg_old = self.reg.read_text()
        # Mismo path en catálogo, distinto en packages.tsv del flake.
        self.make_source("termux-glibc", [("glibc-runner", "2.0", g1)],
                         version_tag="B",
                         package_path_override=lambda n, p: p + "-difiere")
        r2 = self.run_update()
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("difiere", r2.stderr + r2.stdout)
        self.assertEqual(self.reg.read_text(), reg_old)

    def test_recuperacion_journal_interrumpido_restaura_estado_anterior(self):
        # Simula corte tras escribir state=committing con copia de seguridad.
        old_repos = self.conf / "repos" / "termux-glibc"
        old_repos.mkdir(parents=True)
        (old_repos / f"catalog-{ARCH}.tsv").write_text("old\t1\t/store/old\n")
        old_reg = self.reg.read_text()
        old_main = self.main_conf.read_text()
        old_sys = self.sys_conf.read_text()
        backup = self.conf / ".reposync-backup"
        shutil.copytree(self.conf / "repos", backup / "repos")
        shutil.copy2(self.reg, backup / "flake-registry.json")
        shutil.copy2(self.main_conf, backup / "main.conf")
        shutil.copy2(self.sys_conf, backup / "sys.conf")
        # Estado vivo parcialmente sobrescrito.
        (old_repos / f"catalog-{ARCH}.tsv").write_text("new\t2\t/store/new\n")
        self.reg.write_text('{"version":2,"flakes":[]}\n')
        self.main_conf.write_text("sandbox = false\n")
        self.sys_conf.write_text("sandbox = false\n")
        stage = self.conf / ".reposync-stage"
        stage.mkdir()
        (stage / "ids").write_text("termux-glibc\n")
        (self.conf / ".reposync.tx").write_text(
            f"state=committing\nbackup={backup}\nstage={stage}\n"
            "had_repos=1\nhad_registry=1\nhad_main=1\nhad_sys=1\n")
        r = self.run_lib("repo_sync_recover")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("old\t1", (old_repos / f"catalog-{ARCH}.tsv").read_text())
        self.assertEqual(self.reg.read_text(), old_reg)
        self.assertEqual(self.main_conf.read_text(), old_main)
        self.assertEqual(self.sys_conf.read_text(), old_sys)
        self.assertFalse(backup.exists())
        self.assertFalse(stage.exists())
        self.assertFalse((self.conf / ".reposync.tx").exists())


if __name__ == "__main__":
    unittest.main()
