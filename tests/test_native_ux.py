#!/usr/bin/env python3
"""Tests de la experiencia nativa Nix: bashInteractive, auditoría de enlaces,
reconciliación y configuración de red distribuida."""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN_FLAKE = ROOT / "scripts" / "gen-flake.py"
AUDIT = ROOT / "scripts" / "audit-symlinks.py"
TERMUX_NIX = ROOT / "scripts" / "termux-nix"
RECONCILE = ROOT / "scripts" / "termux-nix-reconcile.py"
SIGN = ROOT / "scripts" / "sign-metadata.sh"


def load_gen_flake():
    spec = importlib.util.spec_from_file_location("gen_flake_nux", GEN_FLAKE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_meta_pkg(path: Path, name: str, version="1.0") -> None:
    (path / "nix-support").mkdir(parents=True, exist_ok=True)
    (path / "nix-support" / "termux-meta").write_text(
        f"pkg={name}\nversion={version}\narch=x86_64\n")


class BashInteractiveAndAppsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_gen_flake()

    def _pkg(self, pname, deps=()):
        return {
            "pname": pname, "version": "1.0", "arch": "x86_64",
            "system": "x86_64-android",
            "url": f"https://example.invalid/{pname}.deb",
            "sha256": "0" * 64, "depends": list(deps),
            "description": pname, "homepage": "",
        }

    def test_bashinteractive_y_app_de_vim_no_asumen_bin(self):
        pkgs = {
            "bash": self._pkg("bash"),
            "hello": self._pkg("hello", ["bash"]),
            "vim": self._pkg("vim", ["bash"]),
        }
        drvs = self.mod.reconstruct(pkgs, "x86_64-android")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pj = tmp / "packages.json"
            pj.write_text(json.dumps(pkgs))
            cat = tmp / "catalog.tsv"
            cat.write_text("".join(
                f"{n}\t1.0\t{drvs[n]['out_path']}\n" for n in pkgs))
            out = tmp / "flake"
            self.mod.generate(pj, "x86_64", cat, out, "2026-01-01T00:00:00Z")
            flake = (out / "flake.nix").read_text()
            self.assertIn("bashInteractive = packagesWithRepair.bash", flake)
            self.assertIn("repairScript", flake)
            self.assertIn("mainProgramPath", flake)
            # La reparación derivada copia el paquete base (autocontenida) en
            # vez de enlazarlo: evita colisión en el perfil S1 y colgantes.
            self.assertIn('cp -R "$orig/." "$out/"', flake)
            self.assertIn("__TERMUX_REPAIR_OUT__", flake)
            self.assertNotIn('ln -s "$src"', flake)
            # Builder/PATH del prefijo Termux (ejecutable en el runner con el
            # prefijo falso) y shebang del wrapper en ese mismo prefijo.
            self.assertIn(
                'builder = "/data/data/com.termux/files/usr/bin/bash";', flake)
            self.assertIn(
                'PATH = "/data/data/com.termux/files/usr/bin";', flake)
            self.assertIn(
                "#!/data/data/com.termux/files/usr/bin/bash", flake)
            # Enlaces: la limpieza determinista vive en repair-runtime.sh,
            # empaquetado con el flake y copiado tal cual.
            self.assertIn("umask 022", flake)
            helper_path = ROOT / "nix" / "termuxpkgs" / "repair-runtime.sh"
            helper = helper_path.read_text()
            self.assertIn("repair-runtime.sh", flake)
            self.assertEqual(
                (out / "termuxpkgs" / "repair-runtime.sh").read_text(), helper)
            self.assertIn('realpath -m --', helper)
            self.assertIn('case "$target" in', helper)
            self.assertIn('"$prefix"/*)', helper)
            self.assertIn('readlink -- "$link"', helper)
            # El wrapper no incluye el lib/ del propio paquete base: si lo
            # hiciera, la salida referenciaría el S1 y su cierre lo metería
            # en el perfil (colisión en buildenv y avisos de colgantes).
            self.assertIn("builtins.filter (item: item.key != name)", flake)
            data = json.loads((out / "catalog.json").read_text())
            self.assertEqual(data["packages"]["vim"]["meta"]["mainProgram"], "vim")
            self.assertEqual(
                data["packages"]["vim"]["meta"]["mainProgramPath"],
                "libexec/vim/vim")
            self.assertEqual(
                data["packages"]["bash"]["meta"]["mainProgramPath"],
                "bin/bash")
            # La plantilla no fija nixpkgs globalmente; solo lo sigue a termux.
            tpl = (out / "templates" / "default" / "flake.nix").read_text()
            self.assertIn('inputs.termux.url = "flake:termux";', tpl)
            self.assertIn('inputs.nixpkgs.follows = "termux";', tpl)


class AuditSymlinksTests(unittest.TestCase):
    def test_clasifica_enlaces_y_cache_incremental(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "usr"
            store = prefix / "nix" / "store"
            pkg = store / ("a" * 32 + "-termux-vim-9.2-x86_64")
            make_meta_pkg(pkg, "vim", "9.2")
            (pkg / "bin").mkdir()
            (pkg / "bin" / "rview").symlink_to("vim")
            (pkg / "bin" / "rvim").symlink_to("vim")
            (pkg / "libexec" / "vim").mkdir(parents=True)
            (pkg / "libexec" / "vim" / "vim").write_text("vim-bin\n")
            (pkg / "libexec" / "vim" / "ex").symlink_to("vim")
            (pkg / "share" / "doc" / "vim").mkdir(parents=True)
            (pkg / "share" / "doc" / "vim" / "copyright").symlink_to(
                "../../LICENSES/VIM License.txt")
            (pkg / "nix-support" / "control").mkdir()
            (pkg / "nix-support" / "control" / "postinst").write_text(
                "#!/bin/sh\n"
                f"update-alternatives --install \"{prefix}/bin/vim\" vim "
                f"\"{prefix}/libexec/vim/vim\" 50\n")
            (pkg / "bin" / "abs-prefix").symlink_to(f"{prefix}/bin/vim")
            (pkg / "bin" / "abs-store").symlink_to(f"{store}/missing/pkg/file")
            (pkg / "bin" / "sys").symlink_to("/system/bin/sh")
            cache = base / "cache.json"
            out = base / "report.json"
            cmd = [
                "python3", str(AUDIT), "--store", str(store),
                "--prefix", str(prefix), "--cache", str(cache),
                "--out", str(out),
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(report["summary"]["packages"], 1)
            self.assertEqual(report["summary"]["scanned"], 1)
            self.assertEqual(report["summary"]["reused"], 0)
            findings = {f["rel"]: f["kind"]
                        for f in report["packages"][0]["findings"]}
            self.assertEqual(findings["bin/rview"], "alternatives-expected")
            self.assertEqual(findings["bin/rvim"], "alternatives-expected")
            # ex -> vim resuelve dentro del paquete (no es hallazgo).
            self.assertNotIn("libexec/vim/ex", findings)
            self.assertEqual(findings["share/doc/vim/copyright"],
                             "broken-relative")
            self.assertEqual(findings["bin/abs-prefix"],
                             "alternatives-expected-absolute")
            self.assertEqual(findings["bin/abs-store"], "store-dangling")
            self.assertNotIn("bin/sys", findings)
            self.assertEqual(report["summary"]["unresolved"], 2)
            # Segunda pasada incremental: caché reutilizada, store intacto.
            before = sorted(str(p.relative_to(store))
                            for p in store.rglob("*"))
            r2 = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            report2 = json.loads(out.read_text())
            self.assertEqual(report2["summary"]["scanned"], 0)
            self.assertEqual(report2["summary"]["reused"], 1)
            after = sorted(str(p.relative_to(store))
                           for p in store.rglob("*"))
            self.assertEqual(before, after)
            r3 = subprocess.run(cmd + ["--fail-on-unresolved"],
                                capture_output=True, text=True)
            self.assertEqual(r3.returncode, 1)


def make_verified_snapshot(base: Path, key: Path, arch="x86_64"):
    """Crea un snapshot dir con snapshot.json firmado y su firma."""
    d = base / "snapshot-src"
    d.mkdir(parents=True)
    (d / "catalog.tsv").write_text(
        "hello\t1.0\t/data/data/com.termux/files/usr/nix/store/x-hello\n")
    subprocess.run(["bash", str(SIGN), str(key), str(d / "catalog.tsv")],
                   check=True)
    fd = d / "termux-flake"
    fd.mkdir()
    (fd / "flake.nix").write_text('{ outputs = _: {}; }\n')
    (fd / "packages.tsv").write_text("")
    subprocess.run(["tar", "--sort=name", "--mtime=@0", "--owner=0",
                    "--group=0", "--numeric-owner", "-czf",
                    str(d / "termux-flake.tar.gz"), "-C", str(fd),
                    "flake.nix", "packages.tsv"], check=True)
    subprocess.run(["bash", str(SIGN), str(key),
                    str(d / "termux-flake.tar.gz")], check=True)
    comps = {}
    for name in ("catalog.tsv", "catalog.tsv.sig",
                 "termux-flake.tar.gz", "termux-flake.tar.gz.sig"):
        p = d / name
        comps[name] = {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                       "size": p.stat().st_size}
    canonical = {"arch": arch, "components": {
        k: {"sha256": v["sha256"], "size": v["size"]}
        for k, v in sorted(comps.items())}}
    sid = hashlib.sha256(json.dumps(
        canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    snap = {"schema": 1, "arch": arch, "snapshot": sid,
            "generated": "2026-01-01T00:00:00Z", "components": comps}
    (d / "snapshot.json").write_text(json.dumps(snap, sort_keys=True))
    subprocess.run(["bash", str(SIGN), str(key), str(d / "snapshot.json")],
                   check=True)
    return d, sid


class ReconcileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keydir = Path(tempfile.mkdtemp())
        cls.key = cls.keydir / "meta.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(cls.key)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.keydir, ignore_errors=True)

    def make_legacy_install(self, base: Path):
        prefix = base / "usr"
        nix = prefix / "nix"
        etc = nix / "etc"
        state = nix / "var" / "lib" / "termux-nix"
        for d in (etc, state, prefix / "bin",
                  nix / "var" / "nix" / "profiles"):
            d.mkdir(parents=True, exist_ok=True)
        # Flake legacy en la ruta estable (directorio real, no symlink).
        stable = etc / "termux-flake"
        stable.mkdir()
        (stable / "flake.nix").write_text('{ outputs = _: {}; }\n')
        (etc / "nix.conf").write_text("sandbox = false\n")
        (etc / "flake-registry.json").write_text(json.dumps({
            "version": 2,
            "flakes": [
                {"from": {"type": "indirect", "id": "termux"},
                 "to": {"type": "path", "path": "/viejo"}},
                {"from": {"type": "indirect", "id": "mi-flake"},
                 "to": {"type": "path", "path": "/tmp/mi-flake"}},
            ],
        }))
        snap_src, sid = make_verified_snapshot(base, self.key)
        snaps = etc / "snapshots"
        snaps.mkdir()
        target = snaps / sid
        target.mkdir()
        for name in ("snapshot.json", "snapshot.json.sig", "catalog.tsv",
                     "catalog.tsv.sig", "termux-flake.tar.gz",
                     "termux-flake.tar.gz.sig"):
            shutil.copy2(snap_src / name, target / name)
        shutil.copytree(snap_src / "termux-flake", target / "termux-flake")
        # Engine falso para --install-tools: instala un shim de prueba.
        (nix / "bin").mkdir(parents=True, exist_ok=True)
        engine = nix / "bin" / "termux-nix-activate"
        engine.write_text(
            "#!/bin/sh\n"
            "PREFIX=\n"
            "while [ $# -gt 0 ]; do\n"
            "  [ \"$1\" = --prefix ] && PREFIX=$2\n"
            "  shift\n"
            "done\n"
            "mkdir -p \"$PREFIX/bin\"\n"
            "printf '#!/bin/sh\\n# termux-nix update-alternatives\\nexit 0\\n' > \"$PREFIX/bin/update-alternatives\"\n"
            "chmod 755 \"$PREFIX/bin/update-alternatives\"\n"
            "exit 0\n")
        engine.chmod(0o755)
        # Proyecto antiguo en HOME.
        home = base / "home"
        proj = home / "proyecto"
        proj.mkdir(parents=True)
        (proj / "flake.nix").write_text(
            '{\n'
            '  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";\n'
            '  outputs = { self, termux }:\n'
            '    { packages.x86_64-android.default = termux.packages.x86_64-android.hello; };\n'
            '}\n')
        (proj / "flake.lock").write_text(
            '{"nodes":{"termux":{"locked":{"type":"path","path":'
            '"/data/data/com.termux/files/usr/nix/etc/termux-flake"}}}}')
        return prefix, nix, etc, home, sid

    def run_doctor(self, prefix, home, *args):
        env = dict(os.environ, PREFIX=str(prefix), HOME=str(home),
                   TERMUX_NIX_PROFILE=str(
                       prefix / "nix/var/nix/profiles/default"))
        return subprocess.run(
            ["bash", str(TERMUX_NIX), "doctor", *args],
            capture_output=True, text=True, env=env, timeout=120)

    def test_doctor_y_reconcile_reparan_legacy_e_idempotente(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            r = self.run_doctor(prefix, home)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("snapshot-current-ausente", r.stdout)
            self.assertIn("plantilla-obsoleta", r.stdout)
            self.assertIn("flake-registry", r.stdout)
            # --fix repara todo sin tocar el store ni el snapshot.
            env = dict(os.environ, PREFIX=str(prefix), HOME=str(home),
                       TERMUX_NIX_PROFILE=str(
                           prefix / "nix/var/nix/profiles/default"))
            r = subprocess.run(
                ["bash", str(TERMUX_NIX), "reconcile", "--json"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(os.readlink(etc / "current"), f"snapshots/{sid}")
            self.assertTrue((etc / "termux-flake").is_dir())
            self.assertFalse((etc / "termux-flake").is_symlink())
            self.assertEqual(
                (etc / "termux-flake" / "flake.nix").read_text(),
                '{ outputs = _: {}; }\n')
            reg = json.loads((etc / "flake-registry.json").read_text())
            ids = [e["from"]["id"] for e in reg["flakes"]]
            self.assertEqual(ids[:2], ["termux", "templates"])
            self.assertIn("mi-flake", ids)
            self.assertEqual(reg["flakes"][0]["to"]["path"],
                             str(etc / "termux-flake"))
            conf = (etc / "nix.conf").read_text()
            self.assertIn("http2 = false", conf)
            self.assertIn("http-connections = 2", conf)
            self.assertIn("system = ", conf)
            self.assertIn(f"flake-registry = {etc / 'flake-registry.json'}", conf)
            project = home / "proyecto" / "flake.nix"
            text = project.read_text()
            self.assertIn('inputs.termux.url = "flake:termux";', text)
            self.assertIn('inputs.nixpkgs.follows = "termux";', text)
            self.assertIn("outputs = { self, termux, nixpkgs }:", text)
            self.assertNotIn("path:/data/data", text)
            self.assertTrue((home / "proyecto" / "flake.nix.termux-nix.bak").is_file())
            self.assertTrue((prefix / "bin/update-alternatives").is_file())
            # Segunda pasada idempotente: sin nuevos cambios.
            r2 = subprocess.run(
                ["bash", str(TERMUX_NIX), "reconcile", "--json"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            report2 = json.loads(r2.stdout)
            fixed = [i for i in report2["items"] if i["status"] == "fixed"]
            self.assertEqual(fixed, [])
            self.assertEqual(
                [i for i in report2["items"]
                 if i["code"] in ("flake-registry", "flake-estable")], [])
            # El lock histórico no se reescribe.
            self.assertIn("termux-flake",
                          (home / "proyecto" / "flake.lock").read_text())

    def test_doctor_respeta_config_personalizada(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            (etc / "nix.conf").write_text(
                "sandbox = false\nhttp2 = true\nhttp-connections = 8\n"
                "flake-registry = /mi/registro.json\n")
            r = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(any(i["code"] == "nix-conf-registry-personalizado"
                                for i in report["items"]))
            conf = (etc / "nix.conf").read_text()
            self.assertIn("flake-registry = /mi/registro.json", conf)
            self.assertIn("http2 = true", conf)
            self.assertIn("http-connections = 8", conf)
            self.assertNotIn("http2 = false", conf)

    def test_doctor_considera_claves_de_ambos_nix_conf(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            (etc / "nix.conf").write_text("sandbox = false\nhttp2 = false\n")
            other = prefix / "etc" / "nix" / "nix.conf"
            other.parent.mkdir(parents=True)
            original_other = (
                "sandbox = false\nhttp2 = true\nhttp-connections = 8\n"
                "flake-registry = /mi/registro.json\nsystem = x86_64-android\n")
            other.write_text(original_other)
            r = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            codes = {i["code"] for i in report["items"]}
            self.assertIn("nix-conf-conflicto", codes)
            self.assertIn("nix-conf-registry-personalizado", codes)
            self.assertIn("nix-conf-http2-personalizado", codes)
            conf_text = (etc / "nix.conf").read_text()
            self.assertTrue(conf_text.startswith("sandbox = false\nhttp2 = false\n"))
            other_text = other.read_text()
            self.assertTrue(other_text.startswith(original_other.rstrip("\n")))
            for line in ("connect-timeout = 60", "stalled-download-timeout = 300",
                         "filetransfer-retry-attempts = 5",
                         "narinfo-cache-negative-ttl = 0"):
                self.assertIn(line, conf_text)
                self.assertIn(line, other_text)

    def test_doctor_repara_symlink_estable_incorrecto(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            stable = etc / "termux-flake"
            shutil.rmtree(stable)
            wrong = base / "otro-flake"
            wrong.mkdir()
            (wrong / "flake.nix").write_text('{ outputs = _: {}; }\n')
            stable.symlink_to(wrong)
            r = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(report["ok"])
            self.assertTrue(stable.is_dir())
            self.assertFalse(stable.is_symlink())
            self.assertEqual((stable / "flake.nix").read_text(),
                             '{ outputs = _: {}; }\n')
            backups = list(
                etc.glob("legacy-stable-*/termux-flake"))
            self.assertTrue(backups, "no se conservó el symlink anterior")
            self.assertTrue(any(p.is_symlink() and os.readlink(p) == str(wrong)
                                for p in backups))
            reg = json.loads((etc / "flake-registry.json").read_text())
            for entry in reg["flakes"][:2]:
                self.assertEqual(entry["to"]["path"], str(stable))
            r2 = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            report2 = json.loads(r2.stdout)
            self.assertEqual(
                [i for i in report2["items"] if i["status"] == "fixed"], [])

    def test_doctor_no_marca_error_por_alternativa_aun_no_registrada(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            env = dict(os.environ, PREFIX=str(prefix), HOME=str(home),
                       TERMUX_NIX_PROFILE=str(
                           prefix / "nix/var/nix/profiles/default"))
            r = subprocess.run(
                ["bash", str(TERMUX_NIX), "reconcile", "--json"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            # Generación con un paquete cuyo postinst registra alternatives
            # pero aún no se han ejecutado (bootstrap --skip-maint).
            pkg = prefix / "nix/store" / (
                "a" * 32 + "-termux-fake-alt-1.0-x86_64")
            (pkg / "nix-support/control").mkdir(parents=True)
            (pkg / "nix-support/termux-meta").write_text(
                "pkg=fake-alt\nversion=1.0\narch=x86_64\n")
            (pkg / "nix-support/control/postinst").write_text(
                "#!/bin/sh\n"
                "# Automatically added by termux_step_create_alternatives\n"
                "if [ \"$1\" = 'configure' ]; then\n"
                "  update-alternatives --install \"$PREFIX/bin/editor\" "
                "editor \"$PREFIX/bin/fake\" 50\n"
                "fi\n"
                "# End automatically added section\n")
            profdir = prefix / "nix/var/nix/profiles"
            gen = base / "gen-alt"
            gen.mkdir()
            (gen / "manifest.json").write_text(json.dumps({
                "version": 3, "elements": {
                    "fake-alt": {"active": True, "storePaths": [str(pkg)]}}}))
            old = profdir / "default"
            if old.exists() or old.is_symlink():
                old.unlink()
            link1 = profdir / "default-1-link"
            link1.symlink_to(gen)
            old.symlink_to(link1.name)
            r = self.run_doctor(prefix, home, "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(report["ok"])
            codes = {(i["code"], i["status"]) for i in report["items"]}
            self.assertIn(("alternatives-sin-registrar", "issue"), codes)
            self.assertNotIn(("executable-sin-enlace", "error"), codes)

    def test_reconcile_registra_alternatives_en_ruta_del_shim_e_idempotente(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            # Shim mínimo con el mismo contrato de estado que el real:
            # $PREFIX/var/lib/termux-nix/alternatives.{tsv,current}.
            shim = prefix / "bin" / "update-alternatives"
            shim.write_text(
                "#!/bin/sh\n"
                "# termux-nix update-alternatives (stub de prueba)\n"
                "PREFIX=${PREFIX:-__PREFIX__}\n"
                "S=$PREFIX/var/lib/termux-nix/alternatives\n"
                "mkdir -p \"$PREFIX/var/lib/termux-nix\" \"$PREFIX/etc/alternatives\"\n"
                "[ -f \"$S.tsv\" ] || : > \"$S.tsv\"\n"
                "case \"$1\" in\n"
                "  --install)\n"
                "    shift\n"
                "    link=$1; name=$2; path=$3; prio=$4\n"
                "    printf '%s\\t%s\\t%s\\t%s\\n' \"$name\" \"$link\" \"$path\" \"$prio\" >> \"$S.tsv\"\n"
                "    ln -sfn \"$path\" \"$PREFIX/etc/alternatives/$name\"\n"
                "    ln -sfn \"$PREFIX/etc/alternatives/$name\" \"$link\"\n"
                "    ;;\n"
                "  --refresh-all) exit 0 ;;\n"
                "esac\n".replace("__PREFIX__", str(prefix)))
            shim.chmod(0o755)
            candidate = prefix / "bin" / "fake-editor"
            candidate.write_text("#!/bin/sh\nexit 0\n")
            candidate.chmod(0o755)
            pkg = prefix / "nix/store" / (
                "b" * 32 + "-termux-fake-alt-1.0-x86_64")
            (pkg / "nix-support/control").mkdir(parents=True)
            (pkg / "nix-support/termux-meta").write_text(
                "pkg=fake-alt\nversion=1.0\narch=x86_64\n")
            (pkg / "nix-support/control/postinst").write_text(
                "#!/bin/sh\n"
                "# Automatically added by termux_step_create_alternatives\n"
                "if [ \"$1\" = 'configure' ]; then\n"
                "  update-alternatives --install \"" + str(prefix) + "/bin/editor\" "
                "editor \"" + str(prefix) + "/bin/fake-editor\" 50\n"
                "fi\n"
                "# End automatically added section\n")
            profdir = prefix / "nix/var/nix/profiles"
            gen = base / "gen-alt-fix"
            gen.mkdir()
            (gen / "manifest.json").write_text(json.dumps({
                "version": 3, "elements": {
                    "fake-alt": {"active": True, "storePaths": [str(pkg)]}}}))
            old = profdir / "default"
            if old.exists() or old.is_symlink():
                old.unlink()
            link1 = profdir / "default-1-link"
            link1.symlink_to(gen)
            old.symlink_to(link1.name)
            env = dict(os.environ, PREFIX=str(prefix), HOME=str(home),
                       TERMUX_NIX_PROFILE=str(profdir / "default"))
            r = subprocess.run(
                ["bash", str(TERMUX_NIX), "reconcile", "--json"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            fixed = [i for i in report["items"] if i["status"] == "fixed"]
            self.assertTrue(any(i["code"] == "alternatives-sin-registrar"
                                for i in fixed), fixed)
            reg = prefix / "var/lib/termux-nix/alternatives.tsv"
            self.assertTrue(reg.is_file())
            self.assertIn("editor\t", reg.read_text())
            self.assertTrue((prefix / "bin/editor").is_symlink())
            self.assertTrue((prefix / "etc/alternatives/editor").is_symlink())
            r2 = subprocess.run(
                ["bash", str(TERMUX_NIX), "reconcile", "--json"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            report2 = json.loads(r2.stdout)
            self.assertEqual(
                [i for i in report2["items"] if i["status"] == "fixed"], [])

    def test_doctor_no_sobrescribe_registro_corrupto(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            reg = etc / "flake-registry.json"
            corrupt = json.dumps({
                "version": 2,
                "flakes": [
                    {"from": {"type": "indirect", "id": "termux"},
                     "to": {"type": "path", "path": "/viejo"}},
                    {"from": {"type": "indirect", "id": "roto"},
                     "to": ["no-es-dict"]},
                    {"from": {"type": "indirect", "id": "mi-flake"},
                     "to": {"type": "path", "path": "/tmp/mi-flake"}},
                ],
            })
            reg.write_text(corrupt)
            r = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(any(i["code"] == "flake-registry-corrupto"
                                for i in report["items"]))
            self.assertEqual(reg.read_text(), corrupt)
            corrupt2 = json.dumps({
                "version": 2,
                "flakes": [
                    {"from": {"type": "indirect", "id": "termux"},
                     "to": {"type": "path", "path": "/viejo"}},
                    "no-es-objeto",
                ],
            })
            reg.write_text(corrupt2)
            r2 = self.run_doctor(prefix, home, "--fix", "--json")
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            report2 = json.loads(r2.stdout)
            self.assertTrue(any(i["code"] == "flake-registry-corrupto"
                                for i in report2["items"]))
            self.assertEqual(reg.read_text(), corrupt2)

    def test_doctor_falla_sin_snapshot_ni_flake(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "usr"
            (prefix / "nix" / "etc").mkdir(parents=True)
            home = base / "home"
            home.mkdir()
            r = self.run_doctor(prefix, home, "--json")
            self.assertNotEqual(r.returncode, 0)
            report = json.loads(r.stdout)
            self.assertFalse(report["ok"])
            self.assertTrue(any(i["code"] == "snapshot-sin-valido"
                                for i in report["items"]))


    def test_manifest_de_generacion_corrupto_y_registro_alternativas_ilegible(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix = base / "usr"
            etc = prefix / "nix" / "etc"
            etc.mkdir(parents=True)
            home = base / "home"
            home.mkdir()
            gen = prefix / "nix" / "store" / ("a" * 32 + "-gen")
            gen.mkdir(parents=True)
            (gen / "manifest.json").write_text("{truncado", encoding="utf-8")
            profile = prefix / "nix/var/nix/profiles/default"
            profile.parent.mkdir(parents=True)
            profile.symlink_to(gen)
            env = dict(
                os.environ, PREFIX=str(prefix), HOME=str(home),
                TERMUX_NIX_PROFILE=str(profile))
            r = subprocess.run(
                [sys.executable, str(RECONCILE),
                 "--json", "--no-scan-home"],
                capture_output=True, text=True, env=env, timeout=120)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)
            report = json.loads(r.stdout)
            self.assertFalse(report["ok"])
            self.assertTrue(any(
                i["code"] == "manifest-invalido" for i in report["items"]),
                report["items"])

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefix, nix, etc, home, sid = self.make_legacy_install(base)
            reg = prefix / "var/lib/termux-nix/alternatives.tsv"
            reg.parent.mkdir(parents=True)
            reg.write_text("editor\t/x\t/y\t10\n", encoding="utf-8")
            if os.geteuid() != 0:
                reg.chmod(0)
                try:
                    r = subprocess.run(
                        [sys.executable, str(RECONCILE),
                         "--json", "--no-scan-home"],
                        capture_output=True, text=True,
                        env=dict(os.environ, PREFIX=str(prefix),
                                 HOME=str(home),
                                 TERMUX_NIX_PROFILE=str(
                                     prefix / "nix/var/nix/profiles/default"),
                                 TERMUX_NIX_ARCH="x86_64"),
                        timeout=120)
                finally:
                    reg.chmod(0o644)
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("Traceback", r.stderr)
                report = json.loads(r.stdout)
                self.assertTrue(any(
                    i["code"] == "alternatives-registro-ilegible"
                    for i in report["items"]), report["items"])


class DistributedNetworkConfigTests(unittest.TestCase):
    def test_bootstrap_y_nix_bootstrap_init_incluyen_red_conservadora(self):
        boot = (ROOT / "scripts" / "build-bootstrap.sh").read_text()
        init = (ROOT / "scripts" / "nix-bootstrap-init").read_text()
        for text in (boot, init):
            self.assertIn("http2 = false", text)
            self.assertIn("http-connections = 2", text)
            self.assertIn("stalled-download-timeout", text)
        # La configuración distribuida no degrada más de lo necesario: HTTP/1.1
        # con dos conexiones y timeouts/reintentos acotados.
        self.assertNotIn("http-connections = 1", boot)
        self.assertNotIn("http2 = true", boot)


if __name__ == "__main__":
    unittest.main()
