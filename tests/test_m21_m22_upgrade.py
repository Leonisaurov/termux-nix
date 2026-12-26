#!/usr/bin/env python3
"""Ciclo de vida de actualización M21 -> candidato M22 (Sprint 7).

Fixture aislado con estado M21 realista (payload del tag v0.3.0-m21, perfil
moderno, journal legacy, conffiles, symlinks gestionados, ficheros de usuario
y protegidos, sin activate-cache ni maintenance.migrated). Ejercita los
scripts de producción:
- scripts/device-candidate-install.sh (payload + flake + pkg install real);
- termux-nix / hook / motor instalados desde el payload generado.

No usa el Store ni el prefijo del dispositivo; solo directorios temporales.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_m13_profile import FAKE_NIX, FAKE_NIX_STORE  # noqa: E402

M21_TAG = "v0.3.0-m21"
M21_BIN = (
    "termux-nix",
    "termux-nix-activate",
    "termux-nix-bootstrap",
    "nix-bootstrap-init",
    "termux-nix-profile-hook",
    "termux-nix-reconcile.py",
)
JOURNAL_HEADER = "kind\tpath\tsource\tsha256\tbackup"
TERMUX_SHEBANG = "#!/data/data/com.termux/files/usr/bin/bash"
TERMUX_BASH = Path(TERMUX_SHEBANG[2:])


def bash_shebang():
    # En dispositivo Android/Termux se conserva el shebang real del producto;
    # en host se adapta a /usr/bin/env bash para los fixtures.
    if TERMUX_BASH.is_file():
        return TERMUX_SHEBANG
    return "#!/usr/bin/env bash"


def python_script(text):
    # Los fixtures se ejecutan tanto en host como dentro de Termux, donde
    # /usr/bin/env no existe.
    body = text.split("\n", 1)[1] if text.startswith("#!") else text
    return "#!" + sys.executable + "\n" + body


def adapt_bash(text):
    if TERMUX_BASH.is_file():
        return text
    if text.startswith(TERMUX_SHEBANG):
        return bash_shebang() + text[len(TERMUX_SHEBANG):]
    return text


def git_show(spec):
    # En dispositivo Android/Termux el checkout de cualificación puede no tener
    # git; se admite una instantánea exacta de `git archive v0.3.0-m21`
    # pasada en M22_QUAL_M21_TREE.
    tree = os.environ.get("M22_QUAL_M21_TREE")
    if tree and spec.startswith(M21_TAG + ":"):
        path = Path(tree) / spec[len(M21_TAG) + 1:]
        if path.is_file():
            return path.read_text(encoding="utf-8")
    r = subprocess.run(["git", "-C", str(ROOT), "show", spec],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise unittest.SkipTest(f"falta el tag/objeto {spec}: {r.stderr}")
    return r.stdout


FAKE_NIX_UPGRADE = FAKE_NIX.replace(
    '''            if old and old.get("storePaths") != el.get("storePaths") \\
                    and old.get("attrPath") == el.get("attrPath") \\
                    and old.get("originalUrl") == el.get("originalUrl"):
                # Nix real avisa "already added" y no actualiza.
                continue
            elems[name] = el''',
    '''            if old and old.get("storePaths") != el.get("storePaths") \\
                    and old.get("attrPath") == el.get("attrPath") \\
                    and old.get("originalUrl") == el.get("originalUrl"):
                # Nix real, al añadir otro store path con los mismos
                # ficheros y prioridad, falla por conflicto y no muta.
                old_files = set()
                for old_sp in old.get("storePaths", []):
                    op = Path(old_sp)
                    if op.is_dir():
                        for f in op.rglob("*"):
                            if f.is_file() or f.is_symlink():
                                old_files.add(f.relative_to(op).as_posix())
                new_files = set()
                np = Path(path)
                if np.is_dir():
                    for f in np.rglob("*"):
                        if f.is_file() or f.is_symlink():
                            new_files.add(f.relative_to(np).as_posix())
                dup = sorted(old_files & new_files)
                if dup and old.get("priority", 5) == el.get("priority", 5):
                    sys.stderr.write(
                        "error: An existing package already provides the "
                        "following file: " + dup[0] + "\\n")
                    sys.exit(1)
                continue
            elems[name] = el''')
assert "already provides the" in FAKE_NIX_UPGRADE

FAKE_NIX_STORE_UPGRADE = FAKE_NIX_STORE.replace(
    'sys.exit(f"fake nix-store: orden no soportada {args}")',
    '''if args and args[0] == "--add-fixed":
    import hashlib, shutil
    if os.environ.get("FAKE_NIX_STORE_FAIL_ADD"):
        sys.exit("fake nix-store: fallo simulado antes de añadir al store")
    path = Path(args[-1])
    if not path.is_dir():
        sys.exit(f"fake nix-store: no existe {path}")
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path).as_posix()
        if p.is_symlink():
            h.update(b"L\\0" + rel.encode() + b"\\0" + os.readlink(p).encode())
        elif p.is_dir():
            h.update(b"D\\0" + rel.encode() + b"\\0")
        elif p.is_file():
            h.update(b"F\\0" + rel.encode() + b"\\0")
            h.update(p.read_bytes())
            h.update(b"\\0%o\\0" % (p.stat().st_mode & 0o777))
    dest = Path(os.environ["FAKE_STORE"]) / f"{h.hexdigest()[:32]}-{path.name}"
    if not dest.exists():
        shutil.copytree(path, dest, symlinks=True)
    print(dest)
    sys.exit(0)
sys.exit(f"fake nix-store: orden no soportada {args}")''')


class UpgradeFixture:
    def __init__(self, tc):
        self.tc = tc
        self._tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "usr"
        self.nix_root = self.prefix / "nix"
        self.store = self.nix_root / "store"
        self.conf = self.nix_root / "etc"
        self.state = self.nix_root / "var" / "lib" / "termux-nix"
        self.profiles = self.nix_root / "var" / "nix" / "profiles"
        self.flake_dir = self.conf / "termux-flake"
        self.home = self.base / "home"
        self.fake_root = self.base / "fake"
        self.tmp = self.base / "tmp"
        for d in (self.store, self.conf, self.state, self.profiles,
                  self.flake_dir, self.home, self.fake_root, self.tmp,
                  self.prefix / "bin", self.nix_root / "bin"):
            d.mkdir(parents=True, exist_ok=True)
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "PATH": f"{self.prefix / 'bin'}:{os.environ.get('PATH', '')}",
            "FAKE_NIX_ROOT": str(self.fake_root),
            "FAKE_STORE": str(self.store),
            "FAKE_PROFILE_DIR": str(self.profiles),
            "FAKE_SYSTEM": "x86_64-android",
            "TERMUX_NIX_TIMING": "1",
        }
        for key in ("TERMUX_NIX_FAULT_AT", "TERMUX_NIX_NO_ACTIVATE",
                    "TERMUX_NIX_PROFILE_LOCKED"):
            self.env.pop(key, None)
        self.profile = self.profiles / "default"
        self._install_fake_tools()
        self._install_base_flake()
        self.src = self._copy_adapted_source()
        self.m21 = self._build_m21_payload()
        self._install_m21_live_tools()

    def cleanup(self):
        self._tmp.cleanup()

    def _install_fake_tools(self):
        nix = self.prefix / "bin" / "nix"
        nix.write_text(python_script(FAKE_NIX_UPGRADE))
        nix.chmod(0o755)
        ns = self.prefix / "bin" / "nix-store"
        ns.write_text(python_script(FAKE_NIX_STORE_UPGRADE))
        ns.chmod(0o755)
        pkg = self.prefix / "bin" / "pkg"
        pkg.write_text(
            bash_shebang() + "\n"
            "PREFIX=${PREFIX:?}\n"
            'if [ "${FAKE_PKG_STRIP_FAULT:-0}" = 1 ]; then\n'
            "  unset TERMUX_NIX_FAULT_AT\n"
            "fi\n"
            'exec "$PREFIX/nix/bin/termux-nix" pkg "$@"\n')
        pkg.chmod(0o755)
        (self.nix_root / "etc" / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n"
            "substituters = https://example.invalid/cache\n"
            "system = x86_64-android\n")
        (self.conf / "catalog.tsv").write_text("")

    def _install_base_flake(self):
        (self.flake_dir / "flake.nix").write_text("{}\n")
        (self.flake_dir / "catalog.json").write_text(json.dumps({
            "system": "x86_64-android",
            "packages": {},
        }, sort_keys=True))

    def _copy_adapted_source(self):
        src = self.base / "src"
        src.mkdir()
        shutil.copytree(ROOT / "scripts", src / "scripts", symlinks=True)
        shutil.copytree(ROOT / "keys", src / "keys", symlinks=True)
        shutil.copytree(ROOT / "nix" / "termuxpkgs",
                        src / "nix" / "termuxpkgs", symlinks=True)
        for p in (src / "scripts").iterdir():
            if not p.is_file() or p.is_symlink():
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            new = adapt_bash(text)
            if new != text:
                p.write_text(new, encoding="utf-8")
                p.chmod(0o755)
        return src

    def _build_m21_payload(self):
        out = self.store / ("1" * 32 + "-termux-nix-0.3.0-1")
        (out / "nix" / "bin").mkdir(parents=True)
        (out / "nix" / "etc").mkdir(parents=True)
        (out / "nix-support").mkdir(parents=True)
        for name in M21_BIN:
            src = git_show(f"{M21_TAG}:scripts/{name}")
            dst = out / "nix" / "bin" / name
            dst.write_text(adapt_bash(src), encoding="utf-8")
            dst.chmod(0o755)
        for repo_rel, dst_name in (
                ("keys/catalog-metadata.pub.pem", "catalog-metadata.pub.pem"),
                ("scripts/essential.txt", "essential.txt")):
            dst = out / "nix" / "etc" / dst_name
            dst.write_text(git_show(f"{M21_TAG}:{repo_rel}"), encoding="utf-8")
            dst.chmod(0o644)
        (out / "nix-support" / "termux-meta").write_text(
            "pkg=termux-nix\nversion=0.3.0-1\narch=x86_64\n")
        return out

    def _install_m21_live_tools(self):
        for p in (self.m21 / "nix" / "bin").iterdir():
            if p.is_file():
                dst = self.nix_root / "bin" / p.name
                shutil.copy2(p, dst)
                dst.chmod(0o755)
        for p in (self.m21 / "nix" / "etc").iterdir():
            if p.is_file():
                shutil.copy2(p, self.conf / p.name)

    def make_pkg(self, dirname, files, conffiles=(), postinst=None):
        pkg = self.store / dirname
        for rel, content in files.items():
            path = pkg / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        if conffiles:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            (control / "conffiles").write_text(
                "".join(f"{self.prefix}/{rel}\n" for rel in conffiles))
        if postinst is not None:
            control = pkg / "nix-support" / "control"
            control.mkdir(parents=True, exist_ok=True)
            script = control / "postinst"
            script.write_text(postinst)
            script.chmod(0o755)
        return pkg

    def make_gen(self, num, elements):
        gen = self.store / f"fakegen-{num}"
        if gen.exists():
            shutil.rmtree(gen)
        gen.mkdir(parents=True)
        manifest = {"version": 3, "elements": {}}
        for name, pkg in elements.items():
            manifest["elements"][name] = {
                "storePaths": [str(pkg)],
                "active": True,
                "priority": 5,
            }
            for src in sorted(pkg.rglob("*")):
                rel = src.relative_to(pkg)
                if rel.parts and rel.parts[0] == "nix-support":
                    continue
                dst = gen / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif src.is_file() or src.is_symlink():
                    if dst.exists() or dst.is_symlink():
                        dst.unlink()
                    os.symlink(str(src), str(dst))
        (gen / "manifest.json").write_text(
            json.dumps(manifest, sort_keys=True) + "\n")
        return gen

    def set_profile(self, num, gen):
        link = self.profiles / f"default-{num}-link"
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(gen)
        tmp = self.profiles / f".default.tmp.{os.getpid()}"
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
        tmp.symlink_to(link.name)
        os.replace(tmp, self.profile)

    def build_initial_state(self, legacy_postinst=None, legacy_files=None,
                            keep_journal=True):
        hello = self.make_pkg(
            "2" * 32 + "-termux-hello-1.0",
            {"bin/hello": "#!/bin/sh\necho hello\n"})
        (hello / "bin/hello").chmod(0o755)
        if legacy_postinst is None:
            legacy_postinst = (
                "#!/bin/sh\n"
                "# postinst M21 legacy con py3compile\n"
                'printf "ran\\n" >> "$PREFIX/legacy-postinst.log"\n'
                "exit 0\n")
        if legacy_files is None:
            legacy_files = {"bin/legacy-tool": "#!/bin/sh\necho legacy\n",
                            "etc/legacy.conf": "v1\n"}
        legacy = self.make_pkg(
            "3" * 32 + "-termux-legacy-pkg-1.0",
            legacy_files,
            conffiles=["etc/legacy.conf"], postinst=legacy_postinst)
        (legacy / "bin/legacy-tool").chmod(0o755)
        (legacy / "nix-support" / "termux-meta").write_text(
            "pkg=legacy-pkg\nversion=1.0\narch=x86_64\n")
        self.gen_old = self.make_gen(1, {
            "termux-nix": self.m21,
            "hello": hello,
            "legacy-pkg": legacy,
        })
        self.set_profile(1, self.gen_old)
        # Ficheros de usuario y configuración previos (no gestionados).
        (self.prefix / "bin" / "user-tool").write_text("USER-TOOL\n")
        (self.prefix / "etc").mkdir(parents=True, exist_ok=True)
        (self.prefix / "etc" / "user.conf").write_text("USER-CONF\n")
        (self.prefix / "etc" / "nix").mkdir(parents=True, exist_ok=True)
        (self.prefix / "etc" / "nix" / "nix.conf").write_text("USER-NIX\n")
        # Activación inicial real con el motor M21 del payload.
        engine = self.m21 / "nix" / "bin" / "termux-nix-activate"
        r = subprocess.run([
            "bash", str(engine),
            "--prefix", str(self.prefix),
            "--generation", str(self.gen_old),
            "--journal", str(self.state / "activation.tsv"),
            "--on-collision", "keep",
            "--protect", str(self.prefix / "bin" / "pkg"),
            "--protect", str(self.prefix / "var"),
            "--protect", str(self.nix_root),
        ], env=self.env, capture_output=True, text=True, timeout=120)
        self.tc.assertEqual(
            r.returncode, 0,
            f"activación inicial M21 falló:\n{r.stdout}\n{r.stderr}")
        self.tc.assertTrue((self.state / "activation.tsv").is_file())
        (self.state / "activation.current").write_text(
            str(self.gen_old) + "\n")
        self.tc.assertTrue((self.prefix / "bin" / "hello").is_symlink())
        self.tc.assertTrue((self.prefix / "etc" / "legacy.conf").is_file())
        log = self.prefix / "legacy-postinst.log"
        self.initial_legacy_count = (
            len(log.read_text().splitlines()) if log.is_file() else 0)
        # Usuario modifica el conffile tras la activación inicial.
        (self.prefix / "etc" / "legacy.conf").write_text("v1-user\n")
        self.tc.assertFalse((self.state / "activate-cache").exists())
        self.tc.assertFalse((self.state / "maintenance.migrated").exists())
        if not keep_journal:
            # Línea base M21 limpia del bootstrap oficial: sin journal de
            # activación ni activation.current (solo profile y enlaces).
            for name in ("activation.tsv", "activation.current"):
                p = self.state / name
                if p.exists() or p.is_symlink():
                    p.unlink()
        return {"hello": hello, "legacy": legacy, "gen_old": self.gen_old}

    def run_candidate_install(self, expect_rc=0, env=None):
        run_env = {**self.env, **(env or {})}
        r = subprocess.run([
            "bash", str(self.src / "scripts" / "device-candidate-install.sh"),
            str(self.src),
        ], env=run_env, capture_output=True, text=True, timeout=240)
        if expect_rc is not None and r.returncode != expect_rc:
            detail = ""
            for log in sorted(self.home.glob("termux-nix-candidate-backup-*/candidate-install.log")):
                detail += f"\n--- {log} ---\n{log.read_text()}"
            self.tc.fail(
                f"device-candidate-install rc={r.returncode}, esperado "
                f"{expect_rc}:\n{r.stdout}\n{r.stderr}{detail}")
        return r

    def profile_json(self):
        r = subprocess.run([
            str(self.prefix / "bin" / "nix"), "profile", "list",
            "--profile", str(self.profile), "--json",
        ], env=self.env, capture_output=True, text=True, check=True)
        return json.loads(r.stdout)

    def candidate_store(self):
        p = self.home / ".termux-nix-candidate-store"
        return Path(p.read_text().strip()) if p.is_file() else None

    def log_state(self):
        out = {}
        for rel in sorted(self.state.rglob("*")):
            if rel.is_file() and not rel.is_symlink():
                out[str(rel.relative_to(self.state))] = hashlib.sha256(
                    rel.read_bytes()).hexdigest()
        return out

    def filtered_state(self):
        return {
            rel: digest for rel, digest in self.log_state().items()
            if rel not in ("lock.flock", "activate.lock")
            and not rel.startswith(".sync.")
        }

    def run_manager(self, *args, env=None, expect_rc=0):
        run_env = {**self.env, **(env or {})}
        r = subprocess.run([
            "bash", str(self.nix_root / "bin" / "termux-nix"), *args,
        ], env=run_env, capture_output=True, text=True, timeout=240)
        if expect_rc is not None and r.returncode != expect_rc:
            self.tc.fail(
                f"termux-nix {' '.join(args)} rc={r.returncode}, "
                f"esperado {expect_rc}:\n{r.stdout}\n{r.stderr}")
        return r

    def run_pkg(self, *args, env=None, expect_rc=0):
        run_env = {**self.env, **(env or {})}
        r = subprocess.run([
            "bash", str(self.prefix / "bin" / "pkg"), *args,
        ], env=run_env, capture_output=True, text=True, timeout=240)
        if expect_rc is not None and r.returncode != expect_rc:
            self.tc.fail(
                f"pkg {' '.join(args)} rc={r.returncode}, esperado "
                f"{expect_rc}:\n{r.stdout}\n{r.stderr}")
        return r

    def wrap_pkg_fault(self, mode):
        # Inyecta un fallo controlado exactamente en una frontera del
        # instalador (pkg remove legacy, pkg install candidato o verificación
        # del payload) sustituyendo el shim local del fixture, nunca el del
        # dispositivo. El pkg real se conserva fuera del prefijo y el wrapper
        # solo intercepta la invocación objetivo.
        real = self.base / "pkg.real"
        shutil.move(str(self.prefix / "bin" / "pkg"), str(real))
        self.prefix_pkg_real = real
        wrapper = self.prefix / "bin" / "pkg"
        wrapper.write_text(
            bash_shebang() + "\n"
            "set -u\n"
            f"real={str(real)!r}\n"
            f"mode={mode!r}\n"
            'is_legacy_remove=0; [ "${1:-}" = remove ] && [ "${2:-}" = --force ] '
            '&& [ "${3:-}" = termux-nix ] && is_legacy_remove=1\n'
            'is_candidate_install=0\n'
            'if [ "${1:-}" = install ]; then\n'
            '  case "${2:-}" in */nix/store/*termux-nix*) '
            'is_candidate_install=1 ;; esac\n'
            'fi\n'
            'if [ "$mode" = legacy-remove ] && [ "$is_legacy_remove" = 1 ]; then\n'
            '  "$real" "$@"; rc=$?\n'
            '  echo "FAULT legacy-remove post-real rc=$rc" >&2\n'
            '  exit 97\n'
            'fi\n'
            'if [ "$mode" = candidate-install ] && [ "$is_candidate_install" = 1 ]; then\n'
            '  "$real" "$@"; rc=$?\n'
            '  echo "FAULT candidate-install post-real rc=$rc" >&2\n'
            '  exit 97\n'
            'fi\n'
            'if [ "$mode" = payload-verify ] && [ "$is_candidate_install" = 1 ]; then\n'
            '  "$real" "$@"; rc=$?\n'
            '  [ "$rc" -eq 0 ] || exit "$rc"\n'
            '  printf "\\n# FAULT payload-verify tamper\\n" '
            '>> "${PREFIX:?}/nix/bin/termux-nix-activate"\n'
            '  echo "FAULT payload-verify tampered" >&2\n'
            '  exit 0\n'
            'fi\n'
            'exec "$real" "$@"\n')
        wrapper.chmod(0o755)

    def assert_recovery_clean(self, tc, baseline):
        tc.assertEqual(self.snapshot(), baseline)
        tc.assertFalse((self.home / ".termux-nix-candidate-backup").exists())
        tc.assertFalse((self.home / ".termux-nix-candidate-store").exists())
        tc.assertFalse((self.home / "termux-nix-candidate-flake").exists())
        tc.assertFalse((self.home / ".termux-nix-candidate").exists())
        tc.assertFalse((self.flake_dir.parent / "termux-flake.new").exists())
        tc.assertEqual(list(self.tmp.glob("tn-payload.*")), [])
        if self.state.is_dir():
            leftovers = [p.name for p in self.state.iterdir()
                         if p.name.startswith(".termux-nix-tools.")
                         or p.name.startswith("activation.tsv.delta.")
                         or p.name.startswith("activation.tsv.packages.")
                         or p.name.endswith(".tmp")]
            tc.assertEqual(leftovers, [])
        self.assert_preserved(tc)

    def run_restore(self, backup):
        r = subprocess.run([
            "bash",
            str(self.src / "scripts" / "device-candidate-install.sh"),
            "--restore", str(backup),
        ], env=self.env, capture_output=True, text=True, timeout=240)
        self.tc.assertEqual(
            r.returncode, 0,
            f"--restore falló:\n{r.stdout}\n{r.stderr}")
        return r

    def last_backup(self):
        dirs = sorted(self.home.glob("termux-nix-candidate-backup-*"))
        return dirs[-1] if dirs else None

    def last_install_log(self):
        b = self.last_backup()
        self.tc.assertIsNotNone(b, "no hay backup del candidato")
        log = b / "candidate-install.log"
        self.tc.assertTrue(log.is_file(), f"falta {log}")
        return log.read_text()

    def snapshot(self):
        live_bin = {}
        for p in sorted((self.nix_root / "bin").iterdir()):
            if p.is_file() and not p.is_symlink():
                live_bin[p.name] = hashlib.sha256(
                    p.read_bytes()).hexdigest()
        flake = {}
        for p in sorted(self.flake_dir.rglob("*")):
            if p.is_file() and not p.is_symlink():
                flake[p.relative_to(self.flake_dir).as_posix()] = (
                    hashlib.sha256(p.read_bytes()).hexdigest())
        shims = {}
        for name in ("py3compile", "py3clean", "dpkg", "dpkg-query",
                     "update-alternatives"):
            for p in (self.prefix / "bin" / name,
                      self.prefix / "bin" / (name + ".pre-termux-nix")):
                if p.is_symlink():
                    shims[p.name] = "link:" + os.readlink(p)
                elif p.is_file():
                    shims[p.name] = "file:" + hashlib.sha256(
                        p.read_bytes()).hexdigest()
                elif p.exists():
                    shims[p.name] = "other"
        return {
            "live_bin": live_bin,
            "flake": flake,
            "state": self.filtered_state(),
            "profile": os.path.realpath(self.profile),
            "profile_json": self.profile_json(),
            "prefix_shims": shims,
        }

    def assert_preserved(self, tc):
        tc.assertEqual((self.prefix / "bin" / "user-tool").read_text(),
                       "USER-TOOL\n")
        tc.assertEqual((self.prefix / "etc" / "user.conf").read_text(),
                       "USER-CONF\n")
        tc.assertEqual((self.prefix / "etc" / "nix" / "nix.conf").read_text(),
                       "USER-NIX\n")
        tc.assertEqual((self.prefix / "etc" / "legacy.conf").read_text(),
                       "v1-user\n")
        tc.assertTrue((self.prefix / "bin" / "hello").is_symlink())
        tc.assertTrue((self.prefix / "bin" / "legacy-tool").is_symlink())
        tc.assertTrue((self.prefix / "bin" / "pkg").is_file())

    def assert_live_payload(self, tc, cand):
        manifest = (cand / "nix-support" / "payload-sha256").read_text()
        self.tc.assertTrue(manifest.strip())
        expected_lines = []
        for path in sorted(cand.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(cand).as_posix()
            if rel == "nix-support/payload-sha256":
                continue
            expected_lines.append(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {rel}")
        tc.assertEqual(manifest.splitlines(), expected_lines)
        for p in (cand / "nix/bin").iterdir():
            if p.is_file():
                tc.assertEqual(
                    p.read_bytes(),
                    (self.src / "scripts" / p.name).read_bytes(),
                    f"payload no coincide con fuente: {p.name}")
        seen = set()
        for line in manifest.splitlines():
            digest, rel = line.split("  ", 1)
            src = cand / rel
            tc.assertTrue(src.is_file(), f"falta en payload {rel}")
            tc.assertEqual(
                hashlib.sha256(src.read_bytes()).hexdigest(), digest, rel)
            if rel.startswith("nix/bin/"):
                live = self.nix_root / "bin" / rel[len("nix/bin/"):]
            elif rel.startswith("nix/etc/"):
                live = self.conf / rel[len("nix/etc/"):]
            else:
                continue
            tc.assertTrue(live.is_file(), f"falta instalado {live}")
            tc.assertEqual(live.read_bytes(), src.read_bytes(), rel)
            tc.assertEqual(hashlib.sha256(live.read_bytes()).hexdigest(),
                           digest, rel)
            seen.add(live.name)
        expected_bin = sorted(p.name for p in (cand / "nix/bin").iterdir()
                              if p.is_file())
        actual_bin = sorted(p.name for p in (self.nix_root / "bin").iterdir()
                            if p.is_file() and not p.is_symlink())
        tc.assertEqual(actual_bin, expected_bin,
                       "helpers instalados no coinciden con el payload")
        for helper in ("termux-nix-closure.py", "termux-nix-maint-compat.py",
                       "termux-nix-env.py"):
            tc.assertIn(helper, actual_bin)

    def assert_cache_valid(self, tc, gen):
        cache = self.state / "activate-cache"
        tc.assertTrue(cache.is_dir(), f"falta caché {cache}")
        tc.assertEqual(sorted(p.name for p in cache.iterdir()),
                       ["index.bin", "meta.json"])
        for p in cache.iterdir():
            tc.assertFalse(p.is_symlink())
            tc.assertTrue(p.is_file())
        meta = json.loads((cache / "meta.json").read_text())
        tc.assertEqual(meta["generation"], os.path.realpath(gen))
        tc.assertTrue(meta["noop_safe"])
        index = (cache / "index.bin").read_bytes()
        tc.assertEqual(meta["index_sha256"],
                       hashlib.sha256(index).hexdigest())
        tc.assertGreater(meta["count"], 0)

    def legacy_ran_count(self):
        log = self.prefix / "legacy-postinst.log"
        return len(log.read_text().splitlines()) if log.is_file() else 0

    def assert_maintenance(self, tc):
        marker = self.state / "maintenance.migrated"
        tc.assertTrue(marker.is_file())
        log = (self.state / "maintenance.log.tsv").read_text().splitlines()
        tc.assertTrue(log)
        header = log[0].split("\t")
        tc.assertEqual(header[0], "time")
        tc.assertEqual(header[1], "status")
        rows = [line.split("\t") for line in log[1:] if line.strip()]
        ok = [r for r in rows if len(r) >= 8
              and r[1] == "ok" and r[2] == "legacy-pkg"
              and r[4] == "postinst" and r[5] == "configure"]
        tc.assertTrue(ok, f"sin evento ok de legacy-pkg: {rows}")
        pending = self.state / "maintenance-pending.tsv"
        if pending.is_file():
            tc.assertEqual(
                pending.read_text().splitlines(),
                ["pkg\tpackage_dir\tscript\tphase\tversion\tsha256"])
        tc.assertEqual(self.legacy_ran_count(),
                       self.initial_legacy_count + 1)


class M21ToM22UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.fx = UpgradeFixture(self)
        self.addCleanup(self.fx.cleanup)
        self.pkgs = self.fx.build_initial_state()

    def test_candidate_install_from_m21_replaces_payload_and_preserves_state(self):
        fx = self.fx
        fx.run_candidate_install()
        cand = fx.candidate_store()
        self.assertIsNotNone(cand)
        self.assertTrue((cand / "nix-support" / "payload-sha256").is_file())
        manifest = fx.profile_json()
        self.assertEqual(manifest["elements"]["termux-nix"]["storePaths"],
                         [str(cand)])
        self.assertEqual(len(manifest["elements"]), 3)
        for el in manifest["elements"].values():
            self.assertNotIn(str(fx.m21), el.get("storePaths", []))
        fx.assert_live_payload(self, cand)
        fx.assert_maintenance(self)
        self.assertTrue((fx.state / "maintenance.migrated").is_file())
        self.assertEqual((fx.state / "activation.current").read_text().strip(),
                         str(Path(os.path.realpath(fx.profile))))
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        fx.assert_preserved(self)
        # El flake base se regeneró desde la fuente actual.
        self.assertTrue((fx.flake_dir / "termuxpkgs.sha256").is_file())
        self.assertTrue((fx.flake_dir / "termuxpkgs").is_dir())
        self.assertTrue((fx.flake_dir / "catalog.json").is_file())

    def test_fallo_antes_de_instalar_payload_no_muta_estado(self):
        fx = self.fx
        baseline = fx.snapshot()
        r = fx.run_candidate_install(
            expect_rc=None,
            env={"FAKE_NIX_STORE_FAIL_ADD": "1"})
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("falló nix-store --add-fixed", r.stderr)
        self.assertEqual(fx.snapshot(), baseline)
        self.assertIsNone(fx.candidate_store())
        self.assertFalse((fx.home / ".termux-nix-candidate-backup").exists())
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count)
        fx.assert_preserved(self)

    def test_activacion_normal_idempotente_y_reinstalacion_sin_duplicados(self):
        fx = self.fx
        fx.run_candidate_install()
        cand1 = fx.candidate_store()
        gen1 = Path(os.path.realpath(fx.profile))
        journal_before = (fx.state / "activation.tsv").read_bytes()
        for _ in range(2):
            fx.run_manager("activate", "--on-collision", "keep")
            self.assertEqual((fx.state / "activation.tsv").read_bytes(),
                             journal_before)
            self.assertEqual(fx.candidate_store(), cand1)
            self.assertEqual(
                fx.profile_json()["elements"]["termux-nix"]["storePaths"],
                [str(cand1)])
            fx.assert_cache_valid(self, gen1)
            fx.assert_maintenance(self)
            fx.assert_live_payload(self, cand1)
        fx.assert_preserved(self)

        # Segunda instalación con el gestor M22 ya activo: sustituye la
        # entrada (sin duplicados), limpia helpers obsoletos y conserva el
        # estado migrado.
        stale = fx.nix_root / "bin" / "termux-nix-stale-extra"
        stale.write_text("STALE\n")
        time.sleep(1.1)
        fx.run_candidate_install()
        cand2 = fx.candidate_store()
        self.assertIsNotNone(cand2)
        self.assertNotEqual(cand2, cand1)
        manifest = fx.profile_json()
        self.assertEqual(len(manifest["elements"]), 3)
        self.assertEqual(manifest["elements"]["termux-nix"]["storePaths"],
                         [str(cand2)])
        for el in manifest["elements"].values():
            self.assertNotIn(str(cand1), el.get("storePaths", []))
        self.assertFalse(stale.exists())
        fx.assert_live_payload(self, cand2)
        fx.assert_maintenance(self)
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count + 1)
        fx.assert_preserved(self)

    def test_rollback_a_motor_m21_y_restore_completo(self):
        fx = self.fx
        baseline = fx.snapshot()
        fx.run_candidate_install()
        cand = fx.candidate_store()
        self.assertIsNotNone(cand)
        backup = Path(
            (fx.home / ".termux-nix-candidate-backup").read_text().strip())
        self.assertTrue(backup.is_dir())

        fx.run_pkg("rollback")
        self.assertEqual(os.path.realpath(fx.profile),
                         baseline["profile"])
        self.assertEqual(fx.profile_json(), baseline["profile_json"])
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(fx.m21)])
        self.assertEqual(fx.snapshot()["live_bin"], baseline["live_bin"])
        self.assertFalse((fx.nix_root / "bin" / "termux-nix-closure.py").exists())
        self.assertFalse((fx.nix_root / "bin" / "termux-nix-maint-compat.py").exists())
        self.assertFalse((fx.nix_root / "bin" / "termux-nix-env.py").exists())
        fx.assert_preserved(self)

        # El motor M21 restaurado sigue operando (activación real).
        fx.run_manager("activate", "--on-collision", "keep")
        self.assertEqual(fx.snapshot()["live_bin"], baseline["live_bin"])
        self.assertEqual(os.path.realpath(fx.profile),
                         baseline["profile"])
        fx.assert_preserved(self)

        # --restore devuelve exactamente el estado previo al candidato.
        fx.run_restore(backup)
        self.assertEqual(fx.snapshot(), baseline)
        self.assertFalse((fx.state / "maintenance.migrated").exists())
        self.assertFalse((fx.state / "activate-cache").exists())
        self.assertEqual((fx.prefix / "etc" / "legacy.conf").read_text(),
                         "v1-user\n")
        fx.assert_preserved(self)

    def test_fallo_en_pkg_restaura_estado_y_shims_automaticamente(self):
        # Regresión de auditoría: el rollback automático ante fallo de
        # `pkg remove/install` solo devolvía perfil y flake; dejaba journal
        # parcial, temporales y el shim de update-alternatives del candidato.
        fx = self.fx
        dpkg = fx.prefix / "bin" / "dpkg"
        dpkg.write_text("REAL-DPKG\n")
        dpkg.chmod(0o755)
        ua = fx.prefix / "bin" / "update-alternatives"
        ua.write_text("REAL-UA\n")
        ua.chmod(0o755)
        baseline = fx.snapshot()

        r = fx.run_candidate_install(
            expect_rc=None, env={"TERMUX_NIX_FAULT_AT": "after-link"})
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("falló pkg remove", r.stderr)
        self.assertEqual(fx.snapshot(), baseline)
        self.assertEqual(ua.read_text(), "REAL-UA\n")
        self.assertFalse((fx.prefix / "bin" / "update-alternatives.pre-termux-nix").exists())
        self.assertEqual(dpkg.read_text(), "REAL-DPKG\n")
        self.assertFalse((fx.home / ".termux-nix-candidate-backup").exists())
        fx.assert_preserved(self)

    def test_fronteras_de_fallo_restauran_alcance_completo(self):
        # Las tres fronteras del instalador deben converger al mismo estado
        # previo: perfil, flake, journal/caché/marcadores, shims, scripts del
        # payload y temporales. En cada caso el pkg real llega a mutar el
        # perfil (o el payload) antes de devolver fallo, salvo remove legacy.
        cases = (
            ("legacy-remove", "falló pkg remove"),
            ("candidate-install", "falló pkg install"),
            ("payload-verify", "no coincide con su manifiesto"),
        )
        for mode, needle in cases:
            with self.subTest(mode=mode):
                # Fixture nuevo por frontera para aislar mutaciones.
                from types import SimpleNamespace
                tc = SimpleNamespace(assertEqual=self.assertEqual,
                                     assertFalse=self.assertFalse,
                                     assertTrue=self.assertTrue,
                                     fail=self.fail)
                fxc = UpgradeFixture(tc)
                try:
                    fxc.build_initial_state()
                    dpkg = fxc.prefix / "bin" / "dpkg"
                    dpkg.write_text("REAL-DPKG\n")
                    dpkg.chmod(0o755)
                    ua = fxc.prefix / "bin" / "update-alternatives"
                    ua.write_text("REAL-UA\n")
                    ua.chmod(0o755)
                    baseline = fxc.snapshot()
                    fxc.wrap_pkg_fault(mode)
                    r = fxc.run_candidate_install(expect_rc=None)
                    self.assertNotEqual(r.returncode, 0,
                                        r.stdout + r.stderr)
                    self.assertIn(needle, r.stderr)
                    fxc.assert_recovery_clean(self, baseline)
                    self.assertEqual((fxc.prefix / "bin" / "dpkg").read_text(),
                                     "REAL-DPKG\n")
                    self.assertEqual(
                        (fxc.prefix / "bin" / "update-alternatives").read_text(),
                        "REAL-UA\n")
                    self.assertFalse(
                        (fxc.prefix / "bin" / "dpkg.pre-termux-nix").exists())
                    backup = fxc.last_backup()
                    self.assertIsNotNone(backup)
                    self.assertTrue((backup / "state").is_dir())
                    self.assertTrue(
                        (backup / "prefix-shims" / "manifest.tsv").is_file())
                finally:
                    fxc.cleanup()

    def test_restore_limpia_estado_candidato_sin_state_previo(self):
        # Regresión de auditoría: un prefijo sin state_dir antes del
        # candidato no dejaba backup/state; --restore debe limpiar igualmente
        # journal, caché y marcadores creados por el candidato.
        fx = self.fx
        shutil.rmtree(fx.state)
        baseline = fx.snapshot()
        self.assertEqual(baseline["state"], {})

        fx.run_candidate_install()
        self.assertTrue((fx.state / "activation.tsv").is_file())
        self.assertTrue((fx.state / "maintenance.migrated").is_file())
        self.assertTrue((fx.state / "activate-cache").is_dir())
        backup = Path(
            (fx.home / ".termux-nix-candidate-backup").read_text().strip())
        self.assertTrue((backup / "state").is_dir())

        # Locks vivos: se conservan bytes, inodo y modo durante --restore.
        lock1 = fx.state / "lock.flock"
        lock2 = fx.state / "activate.lock"
        lock1.write_text("LIVE-LOCK-flock\n")
        lock2.write_text("LIVE-LOCK-activate\n")
        lock1.chmod(0o600)
        lock2.chmod(0o600)
        ids = {
            p: (p.stat().st_ino, p.read_bytes(), p.stat().st_mode & 0o777)
            for p in (lock1, lock2)
        }
        fx.run_restore(backup)
        self.assertEqual(fx.snapshot(), baseline)
        self.assertFalse((fx.state / "activation.tsv").exists())
        self.assertFalse((fx.state / "maintenance.migrated").exists())
        self.assertFalse((fx.state / "activate-cache").exists())
        for p, before in ids.items():
            self.assertEqual(
                (p.stat().st_ino, p.read_bytes(), p.stat().st_mode & 0o777),
                before, f"lock vivo alterado: {p}")
        remaining = sorted(p.name for p in fx.state.iterdir())
        self.assertEqual(remaining, ["activate.lock", "lock.flock"])
        self.assertFalse((backup / "state" / "lock.flock").exists())
        self.assertFalse((backup / "state" / "activate.lock").exists())

    def test_restore_recupera_tras_fallo_de_instalacion(self):
        # Interrupción real del candidato (pkg install mata la activación por
        # FAULT_AT): --restore debe dejar el prefijo equivalente a la línea
        # base, incluidos perfil, flake, estado y shims.
        fx = self.fx
        (fx.prefix / "bin" / "dpkg").write_text("REAL-DPKG\n")
        (fx.prefix / "bin" / "dpkg").chmod(0o755)
        ua = fx.prefix / "bin" / "update-alternatives"
        ua.write_text("REAL-UA\n")
        ua.chmod(0o755)
        baseline = fx.snapshot()

        r = fx.run_candidate_install(
            expect_rc=None, env={"TERMUX_NIX_FAULT_AT": "after-link"})
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        backup = fx.last_backup()
        self.assertIsNotNone(backup)
        self.assertTrue((backup / "prefix-shims" / "manifest.tsv").is_file())

        fx.run_restore(backup)
        self.assertEqual(fx.snapshot(), baseline)
        self.assertFalse((fx.state / "maintenance.migrated").exists())
        self.assertFalse((fx.state / "activate-cache").exists())
        self.assertEqual((fx.prefix / "bin" / "dpkg").read_text(),
                         "REAL-DPKG\n")
        self.assertEqual((fx.prefix / "bin" / "update-alternatives").read_text(),
                         "REAL-UA\n")

    def test_restore_devuelve_shims_previos_y_retira_los_propios(self):
        fx = self.fx
        # Estado M21 realista: py3compile ya es un symlink al store, dpkg y
        # update-alternatives son binarios reales, py3clean no existía.
        real_dir = fx.store / "real-python" / "bin"
        real_dir.mkdir(parents=True)
        pyc = fx.prefix / "bin" / "py3compile"
        pyc.symlink_to(real_dir / "py3compile")
        dpkg = fx.prefix / "bin" / "dpkg"
        dpkg.write_text("REAL-DPKG\n")
        dpkg.chmod(0o755)
        ua = fx.prefix / "bin" / "update-alternatives"
        ua.write_text("REAL-UA\n")
        ua.chmod(0o755)
        baseline = fx.snapshot()

        fx.run_candidate_install()
        self.assertTrue(pyc.is_file() and not pyc.is_symlink())
        self.assertIn("termux-nix maint compat shim: py3compile",
                      pyc.read_text())
        self.assertTrue(
            (fx.prefix / "bin" / "py3compile.pre-termux-nix").is_symlink())
        self.assertIn("termux-nix maint compat shim: dpkg", dpkg.read_text())
        self.assertEqual(
            (fx.prefix / "bin" / "dpkg.pre-termux-nix").read_text(),
            "REAL-DPKG\n")
        self.assertTrue((fx.prefix / "bin" / "py3clean").is_file())
        self.assertFalse(
            (fx.prefix / "bin" / "py3clean.pre-termux-nix").exists())
        self.assertIn("termux-nix update-alternatives", ua.read_text())
        self.assertEqual(
            (fx.prefix / "bin" / "update-alternatives.pre-termux-nix").read_text(),
            "REAL-UA\n")
        backup = Path(
            (fx.home / ".termux-nix-candidate-backup").read_text().strip())

        fx.run_restore(backup)
        self.assertEqual(fx.snapshot(), baseline)

    def _assert_fault_installed(self, r, point):
        fx = self.fx
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        log = fx.last_install_log()
        self.assertIn(f"FAULT_AT={point}", log)
        cand = fx.candidate_store()
        self.assertIsNotNone(cand)
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(cand)])
        fx.assert_live_payload(self, cand)
        fx.assert_preserved(self)
        return cand

    def test_fallo_tras_payload_antes_de_migracion_se_recupera(self):
        fx = self.fx
        r = fx.run_candidate_install(
            expect_rc=None,
            env={"TERMUX_NIX_FAULT_AT": "before-maint-migrate",
                 "FAKE_PKG_STRIP_FAULT": "1"})
        cand = self._assert_fault_installed(r, "before-maint-migrate")
        self.assertFalse((fx.state / "maintenance.migrated").exists())
        self.assertFalse((fx.state / "maintenance-pending.tsv").exists())
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count)
        self.assertFalse((fx.state / "activate-cache").exists())

        fx.run_manager("activate", "--on-collision", "keep")
        fx.assert_maintenance(self)
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(cand)])
        fx.assert_live_payload(self, cand)
        fx.assert_preserved(self)

    def test_fallo_durante_migracion_se_recupera_idempotente(self):
        fx = self.fx
        r = fx.run_candidate_install(
            expect_rc=None,
            env={"TERMUX_NIX_FAULT_AT": "before-maint-script",
                 "FAKE_PKG_STRIP_FAULT": "1"})
        cand = self._assert_fault_installed(r, "before-maint-script")
        self.assertTrue((fx.state / "maintenance.migrated").is_file())
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count)
        pending = (fx.state / "maintenance-pending.tsv").read_text().splitlines()
        self.assertTrue(any("legacy-pkg" in line and "postinst" in line
                            for line in pending[1:]), pending)
        self.assertFalse((fx.state / "activate-cache").exists())

        fx.run_manager("activate", "--on-collision", "keep")
        fx.assert_maintenance(self)
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(cand)])
        fx.assert_live_payload(self, cand)
        fx.assert_preserved(self)

    def test_fallo_durante_activacion_tras_migracion_se_recupera(self):
        fx = self.fx
        r = fx.run_candidate_install(
            expect_rc=None,
            env={"TERMUX_NIX_FAULT_AT": "after-unlink",
                 "FAKE_PKG_STRIP_FAULT": "1"})
        cand = self._assert_fault_installed(r, "after-unlink")
        self.assertTrue((fx.state / "maintenance.migrated").is_file())
        # La migración ya ejecutó el postinst legacy antes del fallo.
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count + 1)
        self.assertFalse((fx.state / "activate-cache").exists())

        fx.run_manager("activate", "--on-collision", "keep")
        fx.assert_maintenance(self)
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(cand)])
        fx.assert_live_payload(self, cand)
        fx.assert_preserved(self)

    def test_fallo_tras_activar_antes_de_metadatos_finales_se_recupera(self):
        fx = self.fx
        r = fx.run_candidate_install(
            expect_rc=None,
            env={"TERMUX_NIX_FAULT_AT": "after-link",
                 "FAKE_PKG_STRIP_FAULT": "1"})
        cand = self._assert_fault_installed(r, "after-link")
        self.assertTrue((fx.state / "maintenance.migrated").is_file())
        self.assertEqual(fx.legacy_ran_count(), fx.initial_legacy_count + 1)
        self.assertFalse((fx.state / "activate-cache").exists())

        fx.run_manager("activate", "--on-collision", "keep")
        fx.assert_maintenance(self)
        fx.assert_cache_valid(self, Path(os.path.realpath(fx.profile)))
        self.assertEqual(
            fx.profile_json()["elements"]["termux-nix"]["storePaths"],
            [str(cand)])
        fx.assert_live_payload(self, cand)
        fx.assert_preserved(self)

    def test_m21_limpio_upgrade_sin_traceback_py3compile_sin_dpkg(self):
        # Reproduce la línea base M21 limpia del bootstrap oficial (perfil y
        # enlaces, SIN journal de activación). El primer `pkg remove` legacy
        # hace una activación fresca de los paquetes restantes y sus postinst
        # (python/py3compile sin dpkg). El motor M22 debe estar ya precargado
        # con sus shims antes de esa activación: sin traceback no capturado y
        # con el postinst ejecutado por el adaptador compatible.
        fx = UpgradeFixture(self)
        try:
            fake_py3 = (
                "#!/bin/sh\n"
                'echo legacy >> "$PREFIX/legacy-py3compile.log"\n'
                'if [ ! -x "$PREFIX/bin/dpkg" ]; then\n'
                '  echo "Traceback (most recent call last):" >&2\n'
                '  echo "  File \\"$PREFIX/bin/py3compile\\", line 323, in <module>" >&2\n'
                '  echo "FileNotFoundError: [Errno 2] No such file or directory: \\"$PREFIX/bin/dpkg\\"" >&2\n'
                "  exit 0\n"
                "fi\n"
                "exit 0\n")
            legacy_postinst = (
                "#!/bin/sh\n"
                "# postinst M21 legacy con py3compile\n"
                'if [ -f "$PREFIX/bin/py3compile" ]; then\n'
                '  LD_PRELOAD="" "$PREFIX/bin/py3compile" -p legacy-pkg '
                '"$PREFIX/lib/python3.14/" || true\n'
                "fi\n"
                'printf "ran\\n" >> "$PREFIX/legacy-postinst.log"\n'
                "exit 0\n")
            pkgs = fx.build_initial_state(
                legacy_postinst=legacy_postinst,
                legacy_files={
                    "bin/legacy-tool": "#!/bin/sh\necho legacy\n",
                    "bin/py3compile": fake_py3,
                    "lib/python3.14/demo.py": "value = 1\n",
                    "etc/legacy.conf": "v1\n",
                },
                keep_journal=False)
            self.assertFalse((fx.state / "activation.tsv").exists())
            py3 = pkgs["legacy"] / "bin" / "py3compile"
            py3.chmod(0o755)

            fx.run_candidate_install()
            log = fx.last_install_log()
            self.assertNotIn("Traceback (most recent call last):", log, log)
            self.assertFalse((fx.prefix / "legacy-py3compile.log").exists(),
                             "se ejecutó el py3compile legacy en vez del shim")
            log_rows = (fx.state / "maintenance.log.tsv").read_text().splitlines()
            self.assertTrue(any(
                "\tlegacy-pkg\t" in line and "\tpostinst\t" in line
                and "\tok\t" in line for line in log_rows[1:]), log_rows)
            pending = fx.state / "maintenance-pending.tsv"
            if pending.is_file():
                self.assertEqual(
                    pending.read_text().splitlines(),
                    ["pkg\tpackage_dir\tscript\tphase\tversion\tsha256"])
            self.assertTrue((fx.prefix / "lib" / "python3.14" / "__pycache__").is_dir())
            fx.assert_preserved(self)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
