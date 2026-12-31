#!/usr/bin/env python3
"""Tests de nix-bootstrap-init y termux-nix con herramientas nix simuladas."""
import fcntl
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMUX_NIX = ROOT / "scripts" / "termux-nix"
BOOTSTRAP = ROOT / "scripts" / "nix-bootstrap-init"

ORIGINAL_PKG = """\
#!/usr/bin/env bash
printf 'APT:%s\\n' "$*"
"""

FAKE_NIX = r"""#!/usr/bin/env bash
printf 'nix %s\n' "$*" >> "$FAKE_LOG"
if [ "${1-}" = eval ]; then printf '%s\n' "$FAKE_STORE_DIR"; fi
exit 0
"""

FAKE_NIX_STORE = r"""#!/usr/bin/env bash
printf 'nix-store %s\n' "$*" >> "$FAKE_LOG"
if [ "${1-}" = --init ]; then
  mkdir -p "$FAKE_STORE_DIR" "$FAKE_STORE_DIR/../var/nix/db"
fi
exit 0
"""

FAKE_NIX_ENV = r"""#!/usr/bin/env bash
printf 'nix-env %s\n' "$*" >> "$FAKE_LOG"
profile=""; mode=""; names=()
while [ $# -gt 0 ]; do
  case "$1" in
    -p) profile=$2; shift 2 ;;
    -i) mode=install; shift ;;
    -e) mode=erase; shift ;;
    -q) mode=query; shift ;;
    -u) mode=upgrade; shift ;;
    --set) mode=set; shift ;;
    --option) shift 3 ;;
    --installed) shift ;;
    *) names+=("$1"); shift ;;
  esac
done
touch "$FAKE_STATE/installed"
case "$mode" in
  install)
    for p in "${names[@]}"; do
      n=$(basename "$p"); n=${n#*-}
      printf '%s\t%s\n' "$n" "$p" >> "$FAKE_STATE/installed"
      mkdir -p "$profile/bin"
      printf '#!/bin/sh\n' > "$profile/bin/$n"
      chmod +x "$profile/bin/$n"
    done ;;
  erase)
    for n in "${names[@]}"; do
      awk -F'\t' -v n="$n" '$1 != n' "$FAKE_STATE/installed" > "$FAKE_STATE/tmp"
      mv "$FAKE_STATE/tmp" "$FAKE_STATE/installed"
    done ;;
  query) cut -f1 "$FAKE_STATE/installed" ;;
  set)
    mkdir -p "$(dirname "$profile")"
    n=1; while [ -e "$profile-$n-link" ]; do n=$((n + 1)); done
    ln -sfn "${names[0]}" "$profile-$n-link"
    ln -sfn "$(basename "$profile")-$n-link" "$profile" ;;
  upgrade) : ;;
esac
exit 0
"""

FAKE_GARBAGE = r"""#!/usr/bin/env bash
printf 'nix-collect-garbage %s\n' "$*" >> "$FAKE_LOG"
exit 0
"""


FAKE_NIX_ENV_TXN = r"""#!/usr/bin/env bash
printf 'nix-env %s\n' "$*" >> "$FAKE_LOG"
profile=""; mode=""; names=(); out_path=0
while [ $# -gt 0 ]; do
  case "$1" in
    -p) profile=$2; shift 2 ;;
    -i) mode=install; shift ;;
    -e) mode=erase; shift ;;
    -q) mode=query; shift ;;
    -u) mode=upgrade; shift ;;
    --set) mode=set; shift ;;
    --option) shift 3 ;;
    --rollback) mode=rollback; shift ;;
    --installed) shift ;;
    --out-path) out_path=1; shift ;;
    *) names+=("$1"); shift ;;
  esac
done
touch "$FAKE_STATE/installed"
next_generation() {
  n=1
  while [ -e "$profile-$n-link" ]; do n=$((n + 1)); done
  gen="$FAKE_STORE_DIR/generation-$n"
  mkdir -p "$gen/bin" "$(dirname "$profile")"
  while IFS=$'\t' read -r name path; do
    printf '#!/bin/sh\n' > "$gen/bin/$name"
    chmod +x "$gen/bin/$name"
  done < "$FAKE_STATE/installed"
  ln -sfn "$gen" "$profile-$n-link"
  ln -sfn "$(basename "$profile")-$n-link" "$profile"
}
case "$mode" in
  install)
    # set_profile_paths crea un perfil temporal con exactamente los paths
    # deseados; en Nix real ese perfil no hereda los anteriores.
    case "$profile" in
      */profile-new) : > "$FAKE_STATE/installed" ;;
    esac
    for p in "${names[@]}"; do
      n=$(basename "$p"); n=${n#*-}
      printf '%s\t%s\n' "$n" "$p" >> "$FAKE_STATE/installed"
    done
    next_generation ;;
  erase)
    for n in "${names[@]}"; do
      awk -F'\t' -v n="$n" '$1 != n' "$FAKE_STATE/installed" > "$FAKE_STATE/tmp"
      mv "$FAKE_STATE/tmp" "$FAKE_STATE/installed"
    done
    next_generation ;;
  query)
    if [ "$out_path" -eq 1 ]; then awk '{print $1" "$2}' "$FAKE_STATE/installed"
    else cut -f1 "$FAKE_STATE/installed"; fi ;;
  set)
    mkdir -p "$(dirname "$profile")"
    n=1; while [ -e "$profile-$n-link" ]; do n=$((n + 1)); done
    ln -sfn "${names[0]}" "$profile-$n-link"
    ln -sfn "$(basename "$profile")-$n-link" "$profile" ;;
  rollback)
    cur=$(basename "$(readlink "$profile")")
    n=${cur#*-}; n=${n%-link}
    if [ "$n" -gt 1 ]; then
      ln -sfn "$(basename "$profile")-$((n - 1))-link" "$profile"
    fi ;;
  upgrade) : ;;
esac
exit 0
"""


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        (self.prefix / "bin").mkdir(parents=True)
        self.fakebin = self.base / "fakebin"
        self.fakebin.mkdir()
        self.log = self.base / "fake.log"
        self.log.write_text("")
        self.fake_state = self.base / "fake-state"
        self.fake_state.mkdir()
        self.nix_root = self.prefix / "nix"
        self.profile = self.nix_root / "var" / "nix" / "profiles" / "default"
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "NIX_ROOT": str(self.nix_root),
            "FAKE_LOG": str(self.log),
            "FAKE_STORE_DIR": str(self.nix_root / "store"),
            "FAKE_STATE": str(self.fake_state),
            "PATH": f"{self.fakebin}:{os.environ['PATH']}",
            "HOME": str(self.base / "home"),
        }
        self._tool("nix", FAKE_NIX)
        self._tool("nix-env", FAKE_NIX_ENV)
        self._tool("nix-store", FAKE_NIX_STORE)
        self._tool("nix-collect-garbage", FAKE_GARBAGE)
        self.pkg = self.prefix / "bin" / "pkg"
        self.pkg.write_text(ORIGINAL_PKG)
        self.pkg.chmod(0o700)

    def tearDown(self):
        self._tmp.cleanup()

    def _tool(self, name, content):
        path = self.fakebin / name
        path.write_text(content)
        path.chmod(0o755)

    def run_script(self, script, *args, check=True):
        result = subprocess.run(
            ["bash", str(script), *args],
            env=self.env, capture_output=True, text=True, check=False,
        )
        if check and result.returncode != 0:
            self.fail(f"{script.name} {' '.join(args)} falló "
                      f"({result.returncode}):\n{result.stdout}\n{result.stderr}")
        return result

    def log_text(self):
        return self.log.read_text()


class SwitchTests(ScriptTest):
    def test_manager_defaults_to_apt_when_apt_is_present(self):
        # Coexistencia (M7): sin archivo de estado y con APT instalado, el
        # gestor es apt hasta que se cambie explícitamente.
        (self.prefix / "bin" / "apt-get").write_text("#!/bin/sh\n")
        (self.prefix / "bin" / "apt-get").chmod(0o755)
        out = self.run_script(TERMUX_NIX, "status").stdout
        self.assertIn("gestor:   apt", out)

    def test_manager_defaults_to_nix_without_apt(self):
        # Bootstrap independiente (M11): si el prefijo no tiene APT ni DPKG,
        # el gestor es Nix aunque falte el archivo de estado. Antes reportaba
        # `apt` y `switch --to nix` se negaba por no haber journal.
        out = self.run_script(TERMUX_NIX, "status").stdout
        self.assertIn("gestor:   nix", out)

    def test_manager_ignora_fachada_dpkg_de_mantenimiento(self):
        # P0.1: la fachada acotada dpkg/dpkg-query en $PREFIX/bin no debe
        # hacer que un prefijo Nix sin apt-get se detecte como apt.
        for name in ("dpkg", "dpkg-query"):
            p = self.prefix / "bin" / name
            p.write_text(f"#!/bin/sh\n# termux-nix maint compat shim: {name}\nexit 0\n")
            p.chmod(0o755)
        out = self.run_script(TERMUX_NIX, "status").stdout
        self.assertIn("gestor:   nix", out)

    def test_switch_to_apt_restaura_shims_de_mantenimiento(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        bindir = self.prefix / "bin"
        original = "#!/bin/sh\necho dpkg-original\n"
        (bindir / "dpkg.pre-termux-nix").write_text(original)
        (bindir / "dpkg.pre-termux-nix").chmod(0o755)
        (bindir / "dpkg").write_text(
            "#!/bin/sh\n# termux-nix maint compat shim: dpkg\nexit 0\n")
        (bindir / "dpkg").chmod(0o755)
        (bindir / "py3compile").write_text(
            "#!/bin/sh\n# termux-nix maint compat shim: py3compile\nexit 0\n")
        (bindir / "py3compile").chmod(0o755)
        self.run_script(TERMUX_NIX, "switch", "--to", "apt")
        self.assertEqual((bindir / "dpkg").read_text(), original)
        self.assertFalse((bindir / "dpkg.pre-termux-nix").exists())
        self.assertFalse((bindir / "py3compile").exists())

    def test_switch_to_nix_and_back_restores_pkg(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.assertIn('exec "$TN" pkg', self.pkg.read_text())
        self.assertTrue((self.nix_root / "var/lib/termux-nix/switch.journal").is_file())
        self.assertEqual(
            (self.nix_root / "var/lib/termux-nix/manager").read_text().strip(), "nix")
        self.assertTrue((self.nix_root / "bin/termux-nix").is_file())

        self.run_script(TERMUX_NIX, "switch", "--to", "apt")
        self.assertEqual(self.pkg.read_text(), ORIGINAL_PKG)
        self.assertFalse((self.nix_root / "var/lib/termux-nix/switch.journal").exists())
        self.assertEqual(
            (self.nix_root / "var/lib/termux-nix/manager").read_text().strip(), "apt")

    def test_switch_is_idempotent(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        first = self.pkg.read_text()
        result = self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.assertIn("ya está activo", result.stderr)
        self.assertEqual(self.pkg.read_text(), first)

    def test_switch_to_apt_retira_shim_update_alternatives(self):
        pub = self.prefix / "bin" / "update-alternatives"
        pub.write_text("#!/bin/sh\n# termux-nix update-alternatives\nexit 0\n")
        pub.chmod(0o755)
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.run_script(TERMUX_NIX, "switch", "--to", "apt")
        self.assertFalse(pub.exists() or pub.is_symlink())

    def test_switch_rollback_restaura_update_alternatives_previo(self):
        pub = self.prefix / "bin" / "update-alternatives"
        bak = self.prefix / "bin" / "update-alternatives.pre-termux-nix"
        previous = "#!/bin/sh\necho dpkg-alt\n"
        bak.write_text(previous)
        pub.write_text("#!/bin/sh\n# termux-nix update-alternatives\nexit 0\n")
        pub.chmod(0o755)
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.run_script(TERMUX_NIX, "switch", "--rollback")
        self.assertEqual(pub.read_text(), previous)
        self.assertFalse(bak.exists())

    def test_switch_rollback_restaura_symlink_update_alternatives(self):
        real = self.prefix / "bin" / "dpkg-alt-real"
        real.write_text("#!/bin/sh\nexit 0\n")
        pub = self.prefix / "bin" / "update-alternatives"
        bak = self.prefix / "bin" / "update-alternatives.pre-termux-nix"
        bak.symlink_to(real)
        pub.write_text("#!/bin/sh\n# termux-nix update-alternatives\nexit 0\n")
        pub.chmod(0o755)
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.run_script(TERMUX_NIX, "switch", "--rollback")
        self.assertTrue(pub.is_symlink())
        self.assertEqual(os.readlink(pub), str(real))
        self.assertFalse(bak.exists() or bak.is_symlink())

    def test_switch_to_apt_con_update_alternatives_ajeno_conserva_backup(self):
        pub = self.prefix / "bin" / "update-alternatives"
        bak = self.prefix / "bin" / "update-alternatives.pre-termux-nix"
        bak.write_text("viejo\n")
        pub.write_text("#!/bin/sh\necho externo\n")
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.run_script(TERMUX_NIX, "switch", "--to", "apt")
        self.assertEqual(pub.read_text(), "#!/bin/sh\necho externo\n")
        stale = list((self.prefix / "bin").glob(
            "update-alternatives.pre-termux-nix.stale.*"))
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0].read_text(), "viejo\n")
        self.assertFalse(bak.exists())

    def test_switch_back_refuses_when_pkg_changed(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        with self.pkg.open("a") as fh:
            fh.write("# cambio local\n")
        result = self.run_script(TERMUX_NIX, "switch", "--to", "apt", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cambió desde el switch", result.stderr)
        self.run_script(TERMUX_NIX, "switch", "--to", "apt", "--force")
        self.assertEqual(self.pkg.read_text(), ORIGINAL_PKG)

    def test_rollback_restores_pkg(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.run_script(TERMUX_NIX, "switch", "--rollback")
        self.assertEqual(self.pkg.read_text(), ORIGINAL_PKG)
        self.assertFalse((self.nix_root / "var/lib/termux-nix/switch.journal").exists())

    def test_install_self_fallo_cp_conserva_script_vivo(self):
        live = self.nix_root / "bin" / "termux-nix"
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_text("OLD-LIVE\n")
        live.chmod(0o755)
        real_cp = shutil.which("cp")
        fake_cp = self.fakebin / "cp"
        fake_cp.write_text(
            "#!/bin/sh\n"
            "last=''\n"
            "for a in \"$@\"; do last=$a; done\n"
            "case \"$last\" in *termux-nix.tmp.*) exit 1 ;; esac\n"
            f"exec \"{real_cp}\" \"$@\"\n")
        fake_cp.chmod(0o755)
        result = self.run_script(TERMUX_NIX, "switch", "--to", "nix",
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no se pudo preparar", result.stderr)
        self.assertEqual(live.read_text(), "OLD-LIVE\n")
        self.assertFalse(list((self.nix_root / "bin").glob(
            "termux-nix.tmp.*")))
        self.assertEqual(self.pkg.read_text(), ORIGINAL_PKG)
        self.assertFalse((self.nix_root / "var/lib/termux-nix/manager").exists())

    def test_switch_to_apt_completa_restauracion_interrumpida(self):
        # Corte tras restaurar pkg pero antes de manager=apt/borrar journal:
        # pkg ya es el original, manager sigue en nix y el journal existe.
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        state = self.nix_root / "var/lib/termux-nix"
        self.pkg.write_text(ORIGINAL_PKG)
        self.pkg.chmod(0o700)
        (state / "manager").write_text("nix\n")
        self.assertTrue((state / "switch.journal").is_file())
        result = self.run_script(TERMUX_NIX, "switch", "--to", "apt")
        self.assertIn("se completa la vuelta a APT", result.stderr)
        self.assertEqual(self.pkg.read_text(), ORIGINAL_PKG)
        self.assertFalse((state / "switch.journal").exists())
        self.assertEqual((state / "manager").read_text().strip(), "apt")

    def test_switch_to_nix_completa_restauracion_interrumpida(self):
        # Estado interrumpido con manager=nix+journal pero pkg ya restaurado:
        # switch --to nix no debe devolver "ya está activo"; reinstala el shim.
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        state = self.nix_root / "var/lib/termux-nix"
        self.pkg.write_text(ORIGINAL_PKG)
        self.pkg.chmod(0o700)
        (state / "manager").write_text("nix\n")
        result = self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        self.assertNotIn("ya está activo", result.stderr)
        self.assertIn('exec "$TN" pkg', self.pkg.read_text())
        self.assertEqual((state / "manager").read_text().strip(), "nix")
        self.assertTrue((state / "switch.journal").is_file())

    def test_status_reports_shim(self):
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")
        result = self.run_script(TERMUX_NIX, "status")
        self.assertIn("gestor:   nix", result.stdout)
        self.assertIn("shim de Nix verificado", result.stdout)


class PkgFrontendBase(ScriptTest):
    def _store_meta(self, path, pkg, version):
        meta = Path(path) / "nix-support"
        meta.mkdir(parents=True, exist_ok=True)
        (meta / "termux-meta").write_text(
            f"pkg={pkg}\nversion={version}\narch=x86_64\n")

    def setUp(self):
        super().setUp()
        self.catalog = self.nix_root / "etc" / "catalog.tsv"
        self.catalog.parent.mkdir(parents=True)
        self.nix_root.joinpath("store").mkdir(parents=True, exist_ok=True)
        self.hello = str(self.nix_root / "store" /
                         "k6n3wgpcqzwbwsk6sqxhbb6na2jybxcb-termux-hello-2.12.3-1-x86_64")
        self.bash = str(self.nix_root / "store" /
                        "m1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6-termux-bash-5.3-1-x86_64")
        self._store_meta(self.hello, "hello", "2.12.3-1")
        self._store_meta(self.bash, "bash", "5.3-1")
        self.catalog.write_text(f"hello\t2.12.3-1\t{self.hello}\n"
                                f"bash\t5.3-1\t{self.bash}\n")
        self._tool("nix-env", FAKE_NIX_ENV_TXN)
        self.engine = self.nix_root / "bin" / "termux-nix-activate"
        self.engine.parent.mkdir(parents=True, exist_ok=True)
        source = (ROOT / "scripts" / "termux-nix-activate").read_text()
        self.engine.write_text(source.replace(
            "#!/data/data/com.termux/files/usr/bin/bash", "#!/usr/bin/env bash", 1))
        self.engine.chmod(0o755)
        self.run_script(TERMUX_NIX, "switch", "--to", "nix")


class PkgFrontendTests(PkgFrontendBase):

    def test_stale_dir_lock_from_killed_package_is_recovered(self):
        # M11 en el teléfono: un `pkg install` muerto por SIGKILL dejaba el
        # directorio-lock y el siguiente gestor esperaba 120 s y fallaba. El
        # fallback por PID debe detectar que el dueño ya no existe.
        state = self.nix_root / "var" / "lib" / "termux-nix"
        lock = state / "lock"
        lock.mkdir(parents=True)
        (lock / "pid").write_text("999999\n")  # PID inexistente
        env = {**self.env, "TERMUX_NIX_LOCK_MODE": "dir"}
        result = subprocess.run(
            ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lock obsoleto", result.stderr)
        self.assertFalse(lock.exists())

    def test_empty_pid_dir_lock_is_recovered(self):
        # Directorio-lock sin pid (o con pid vacío) por corte entre mkdir y
        # la escritura del pid: se reclama con rename tras intentos acotados.
        state = self.nix_root / "var" / "lib" / "termux-nix"
        env = {**self.env, "TERMUX_NIX_LOCK_MODE": "dir"}
        for empty_pid in (False, True):
            lock = state / "lock"
            lock.mkdir(parents=True)
            if empty_pid:
                (lock / "pid").write_text("")
            result = subprocess.run(
                ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("lock sin dueño", result.stderr)
            self.assertFalse(lock.exists())

    def test_live_dir_lock_still_blocks(self):
        # El fallback no puede convertirse en "ignorar el lock": un dueño vivo
        # (este mismo proceso) debe bloquear la operación.
        state = self.nix_root / "var" / "lib" / "termux-nix"
        lock = state / "lock"
        lock.mkdir(parents=True)
        (lock / "pid").write_text(f"{os.getpid()}\n")
        env = {**self.env, "TERMUX_NIX_LOCK_MODE": "dir"}
        proc = subprocess.Popen(
            ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            # Sigue esperando tras unos segundos: no ha ignorado el lock.
            time.sleep(5)
            self.assertIsNone(proc.poll(), "el gestor ignoró un lock con dueño vivo")
            self.assertTrue(lock.exists())
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


    def test_dir_mode_holds_profile_lock_when_flock_available(self):
        # TERMUX_NIX_LOCK_MODE=dir solo sustituye el lock de estado: el lock
        # del perfil ($PROFILE.lock) se toma igualmente con flock para seguir
        # coordinado con `nix profile`/el hook.
        lib = self.base / "lib.sh"
        src = TERMUX_NIX.read_text().replace('\nmain "$@"\n', "\n")
        lib.write_text(src)
        marker = self.base / "locked"
        env = {**self.env, "TERMUX_NIX_LOCK_MODE": "dir"}
        proc = subprocess.Popen(
            ["bash", "-c",
             f'source "{lib}"; lock_acquire; : > "{marker}"; sleep 30'],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 10
            while not marker.exists():
                if proc.poll() is not None:
                    self.fail(f"lock_acquire falló en modo dir (rc={proc.returncode})")
                if time.monotonic() > deadline:
                    self.fail("lock_acquire no completó en modo dir")
                time.sleep(0.05)
            state = self.nix_root / "var" / "lib" / "termux-nix"
            self.assertTrue((state / "lock").is_dir())
            profile_lock = Path(str(self.profile) + ".lock")
            self.assertTrue(profile_lock.is_file())
            held = subprocess.run(
                ["flock", "-n", str(profile_lock), "true"],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(
                held.returncode, 0,
                "modo dir no retuvo $PROFILE.lock con flock")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def _path_without_flock(self):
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

    def test_dir_mode_without_flock_refuses_profile_mutation(self):
        # Backend legado sin flock: una operación que muta $PROFILE no puede
        # seguir con el directorio-lock reclamando TERMUX_NIX_PROFILE_LOCKED=1.
        env = {
            **self.env,
            "TERMUX_NIX_LOCK_MODE": "dir",
            "PATH": f"{self.fakebin}:{self._path_without_flock()}",
        }
        result = subprocess.run(
            ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0,
                            "pkg install sin flock debió fallar cerrado")
        self.assertIn("falta flock", result.stderr)
        self.assertNotIn("nix-env install", self.log_text())
        state = self.nix_root / "var" / "lib" / "termux-nix"
        self.assertFalse((state / "lock").exists())

    def test_refuses_pkg_while_bootstrap_tx_pending(self):
        tx = self.prefix.parent / f".{self.prefix.name}.bootstrap-tx"
        for phase in ("prepared", "exchanging", "exchanged", "swapped",
                      "reverting", "restore_failed"):
            with self.subTest(phase=phase):
                tx.write_text(f"tx_version=1\nphase={phase}\n")
                before = self.log_text()
                result = subprocess.run(
                    ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
                    env=self.env, capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0,
                                    f"pkg no debe operar con tx {phase}")
                self.assertIn("bootstrap transaction in progress",
                              result.stderr)
                self.assertEqual(self.log_text(), before,
                                 f"se invocó nix con tx {phase}")
        # Un tx sin fase legible también bloquea (fail-closed).
        tx.write_text("tx_version=1\n")
        result = subprocess.run(
            ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
            env=self.env, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("bootstrap transaction in progress", result.stderr)

    def test_refuses_pkg_while_bootstrap_ext_lock_held(self):
        ext = self.prefix.parent / f".{self.prefix.name}.bootstrap.lock"
        fh = open(ext, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            env = {**self.env, "TERMUX_NIX_BOOTSTRAP_LOCK_TIMEOUT": "1"}
            before = self.log_text()
            t0 = time.monotonic()
            result = subprocess.run(
                ["bash", str(TERMUX_NIX), "pkg", "install", "hello"],
                env=env, capture_output=True, text=True, check=False)
            elapsed = time.monotonic() - t0
            self.assertNotEqual(result.returncode, 0,
                                "pkg debe fallar con lock externo retenido")
            self.assertIn("operando sobre el bootstrap", result.stderr)
            self.assertLess(elapsed, 15,
                            "timeout corto no respetado con lock externo")
            self.assertEqual(self.log_text(), before,
                             "se invocó nix con el lock externo retenido")
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_allows_pkg_with_terminal_bootstrap_tx_phases(self):
        tx = self.prefix.parent / f".{self.prefix.name}.bootstrap-tx"
        for phase in ("committed", "rolled-back", "recovered", "restored"):
            with self.subTest(phase=phase):
                tx.write_text(f"tx_version=1\nphase={phase}\n")
                self.run_script(TERMUX_NIX, "pkg", "install", "hello")

    def test_install_resolves_catalog_and_lists(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")
        log = self.log_text()
        self.assertIn(f"-p {self.profile}", log)
        self.assertIn(f"-i {self.hello}", log)
        result = self.run_script(TERMUX_NIX, "pkg", "list-installed")
        self.assertIn("termux-hello-2.12.3-1-x86_64", result.stdout)

    def test_remove_by_short_name(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")
        self.run_script(TERMUX_NIX, "pkg", "remove", "hello")
        self.assertIn("nix-env -p", self.log_text())
        self.assertIn("-e termux-hello-2.12.3-1-x86_64", self.log_text())
        result = self.run_script(TERMUX_NIX, "pkg", "list-installed")
        self.assertEqual(result.stdout.strip(), "")

    def test_upgrade_replaces_with_catalog_version(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")
        newer = str(self.nix_root / "store" /
                    "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-termux-hello-2.13.0-1-x86_64")
        self._store_meta(newer, "hello", "2.13.0-1")
        self.catalog.write_text(f"hello\t2.13.0\t{newer}\n"
                                f"bash\t5.3-1\t{self.bash}\n")
        self.run_script(TERMUX_NIX, "pkg", "upgrade")
        log = self.log_text()
        self.assertIn(newer, log)
        self.assertIn("--set", log)

    def test_upgrade_sin_cambios_no_activa(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")
        before = self.log_text().count("--set")
        result = self.run_script(TERMUX_NIX, "pkg", "upgrade")
        self.assertIn("todo está ya", result.stderr)
        self.assertEqual(before, self.log_text().count("--set"))

    def test_remove_unknown_fails(self):
        result = self.run_script(TERMUX_NIX, "pkg", "remove", "nope", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no instalado", result.stderr)

    def test_search_catalog(self):
        result = self.run_script(TERMUX_NIX, "pkg", "search", "hel")
        self.assertIn("hello", result.stdout)
        self.assertIn(self.hello, result.stdout)

    def test_apt_escape_hatch_runs_original_pkg(self):
        result = self.run_script(TERMUX_NIX, "pkg", "--apt", "update")
        self.assertIn("APT:update", result.stdout)

    def test_run_uses_profile_path(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")
        hello = self.profile / "bin" / "termux-hello-2.12.3-1-x86_64"
        hello.write_text("#!/bin/sh\nprintf 'hello desde el perfil\\n'\n")
        hello.chmod(0o755)
        result = self.run_script(TERMUX_NIX, "pkg", "run", "termux-hello-2.12.3-1-x86_64")
        self.assertIn("hello desde el perfil", result.stdout)


class PkgTransactionTests(PkgFrontendBase):
    """pkg install/remove activa la nueva generación o revierte el perfil."""

    def setUp(self):
        super().setUp()
        self.current = self.nix_root / "var/lib/termux-nix/activation.current"
        self.run_script(TERMUX_NIX, "pkg", "install", "hello")

    def test_first_install_activates_generation(self):
        self.assertTrue((self.prefix / "bin/termux-hello-2.12.3-1-x86_64").is_symlink())
        self.assertIn("generation-1", self.current.read_text())

    def test_second_install_upgrades_by_delta(self):
        self.run_script(TERMUX_NIX, "pkg", "install", "bash")
        self.assertTrue((self.prefix / "bin/termux-bash-5.3-1-x86_64").is_symlink())
        self.assertEqual(os.readlink(self.prefix / "bin/termux-hello-2.12.3-1-x86_64"),
                         str(self.nix_root / "store/generation-2/bin/termux-hello-2.12.3-1-x86_64"))
        self.assertIn("generation-2", self.current.read_text())
        self.assertIn("relink", self.journal_text())

    def test_remove_upgrades_and_deactivate_reverts_all(self):
        self.run_script(TERMUX_NIX, "pkg", "remove", "hello")
        self.assertFalse((self.prefix / "bin/termux-hello-2.12.3-1-x86_64").exists()
                         or (self.prefix / "bin/termux-hello-2.12.3-1-x86_64").is_symlink())
        self.run_script(TERMUX_NIX, "deactivate")
        self.assertFalse((self.prefix / "bin/termux-bash-5.3-1-x86_64").exists()
                         or (self.prefix / "bin/termux-bash-5.3-1-x86_64").is_symlink())
        self.assertFalse(self.current.exists())

    def test_failed_activation_rolls_back_profile(self):
        self.engine.unlink()
        result = self.run_script(TERMUX_NIX, "pkg", "install", "bash",
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("se revierte el perfil", result.stderr)
        self.assertIn("--rollback", self.log_text())
        self.assertEqual(os.path.basename(os.readlink(self.profile)),
                         "default-1-link")

    def test_cmd_activate_incoherente_con_activation_current_muere(self):
        gen2 = self.nix_root / "store" / "generation-2"
        (gen2 / "bin").mkdir(parents=True)
        link2 = self.profile.parent / "default-2-link"
        link2.symlink_to(gen2)
        self.profile.unlink()
        self.profile.symlink_to("default-2-link")
        before = self.current.read_text()
        result = self.run_script(TERMUX_NIX, "activate", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("incoherente", result.stderr)
        self.assertIn("--generation", result.stderr)
        self.assertEqual(self.current.read_text(), before)

    def journal_text(self):
        return (self.nix_root / "var/lib/termux-nix/activation.tsv").read_text()


class PrincipalTests(PkgFrontendBase):
    """Modo principal (sustituir usr/) con failsafe y rescate."""

    def setUp(self):
        super().setUp()
        (self.prefix / "bin/sh").write_text("APT-SH")
        (self.prefix / "bin/bash").write_text("APT-BASH")
        gen = self.nix_root / "store" / "generation-main"
        (gen / "bin").mkdir(parents=True)
        for name in ("env", "sh", "bash", "tar", "ls"):
            (gen / "bin" / name).write_text(f"NIX-{name.upper()}")
        (gen / "bin/tool").write_text("NIX-TOOL")
        self.gen = gen
        profiles = self.nix_root / "var" / "nix" / "profiles"
        profiles.mkdir(parents=True)
        (profiles / "default-1-link").symlink_to(gen)
        (profiles / "default").symlink_to("default-1-link")
        self.failsafe = (self.nix_root / "var/lib/termux-nix/failsafe"
                         / "usr-critical.tar")

    def test_principal_creates_failsafe_and_replaces(self):
        self.run_script(TERMUX_NIX, "activate", "--principal")
        self.assertTrue((self.prefix / "bin/sh").is_symlink())
        self.assertTrue(self.failsafe.is_file())
        contents = subprocess.run(["tar", "tf", str(self.failsafe)],
                                  capture_output=True, text=True).stdout
        self.assertIn("bin/sh", contents)
        self.assertIn("bin/bash", contents)
        self.assertNotIn("bin/tool", contents)

    def test_rescue_restores_critical_files(self):
        self.run_script(TERMUX_NIX, "activate", "--principal")
        self.run_script(TERMUX_NIX, "rescue")
        self.assertEqual((self.prefix / "bin/sh").read_text(), "APT-SH")
        self.assertEqual((self.prefix / "bin/bash").read_text(), "APT-BASH")

    def test_dry_run_does_not_create_failsafe(self):
        self.run_script(TERMUX_NIX, "activate", "--principal", "--dry-run")
        self.assertFalse(self.failsafe.exists())

    def test_rescue_rejects_corrupt_failsafe(self):
        self.run_script(TERMUX_NIX, "activate", "--principal")
        data = bytearray(self.failsafe.read_bytes())
        data[len(data) // 2] ^= 0xFF
        self.failsafe.write_bytes(bytes(data))
        result = self.run_script(TERMUX_NIX, "rescue", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("corrupto", result.stderr)
        # No se extrajo nada a medias: bin/sh sigue siendo el enlace de Nix.
        self.assertTrue((self.prefix / "bin/sh").is_symlink())

    def test_stale_failsafe_warns_before_reuse(self):
        self.run_script(TERMUX_NIX, "activate", "--principal")
        self.run_script(TERMUX_NIX, "deactivate")
        (self.prefix / "bin/bash").write_text("USER-CHANGED")
        result = self.run_script(TERMUX_NIX, "activate", "--principal")
        self.assertIn("failsafe obsoleto", result.stderr)

    def test_incomplete_generation_is_rejected(self):
        (self.gen / "bin/env").unlink()
        result = self.run_script(TERMUX_NIX, "activate", "--principal",
                                 check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no es un sistema completo", result.stderr)
        self.assertIn("bin/env", result.stderr)
        self.assertFalse(self.failsafe.exists())
        self.assertFalse((self.prefix / "bin/sh").is_symlink())


class BootstrapTests(ScriptTest):
    def _cache(self, profile_path, key="termux-test:AAAA", with_env=True):
        artifact = self.base / "artifact"
        cache = artifact / "cache"
        cache.mkdir(parents=True)
        (cache / "nix-cache-info").write_text("StoreDir: /data/data/com.termux/files/usr/nix/store\n")
        if with_env:
            (artifact / "bootstrap.env").write_text(
                f"PROFILE_PATH={profile_path}\n"
                f"PUBLIC_KEY={key}\n"
                "STORE_DIR=/data/data/com.termux/files/usr/nix/store\n")
        (artifact / "catalog.tsv").write_text(
            "hello\t2.12.3-1\t/data/data/com.termux/files/usr/nix/store/abc-termux-hello\n")
        return artifact

    def test_init_imports_profile_and_writes_config(self):
        profile_path = ("/data/data/com.termux/files/usr/nix/store/"
                        "ralmglq602b343mff9ng6fs7bd625bl0-user-environment")
        artifact = self._cache(profile_path)
        self.run_script(BOOTSTRAP, "--cache", str(artifact),
                        "--termux-nix", str(TERMUX_NIX))
        conf = (self.nix_root / "etc" / "nix.conf").read_text()
        self.assertIn("substituters = file://" + str(artifact / "cache"), conf)
        self.assertIn("trusted-public-keys = termux-test:AAAA", conf)
        self.assertIn("sandbox = false", conf)
        log = self.log_text()
        self.assertIn("nix-store --init", log)
        self.assertIn(f"nix copy --from file://{artifact / 'cache'} {profile_path}", log)
        self.assertIn(f"nix-env -p {self.profile} --set {profile_path}", log)
        self.assertTrue((self.nix_root / "bin" / "termux-nix").is_file())
        self.assertTrue((self.nix_root / "etc" / "catalog.tsv").is_file())
        self.assertTrue((self.nix_root / "var/lib/termux-nix/bootstrap.state").is_file())

    def test_init_blocks_when_profile_lock_held(self):
        profile_path = "/data/data/com.termux/files/usr/nix/store/x-user-environment"
        artifact = self._cache(profile_path)
        lock_path = Path(str(self.profile) + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_path, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            env = {**self.env, "TERMUX_NIX_BOOTSTRAP_LOCK_TIMEOUT": "1"}
            result = subprocess.run(
                ["bash", str(BOOTSTRAP), "--cache", str(artifact)],
                env=env, capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("operando sobre el perfil", result.stderr)
            self.assertNotIn("nix-env", self.log_text())
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

    def test_init_is_idempotent_for_config(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment")
        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--no-profile")
        first = (self.nix_root / "etc" / "nix.conf").read_text()
        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--no-profile")
        self.assertEqual((self.nix_root / "etc" / "nix.conf").read_text(), first)

    def test_different_config_requires_force_and_rollback_restores(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment")
        conf_dir = self.nix_root / "etc"
        conf_dir.mkdir(parents=True)
        (conf_dir / "nix.conf").write_text("config del usuario\n")
        result = self.run_script(BOOTSTRAP, "--cache", str(artifact),
                                 "--no-profile", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("usa --force", result.stderr)

        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--no-profile", "--force")
        self.assertNotEqual((conf_dir / "nix.conf").read_text(), "config del usuario\n")
        self.run_script(BOOTSTRAP, "--rollback")
        self.assertEqual((conf_dir / "nix.conf").read_text(), "config del usuario\n")

    def test_explicit_key_and_profile_path(self):
        cache = self.base / "plain-cache"
        cache.mkdir()
        (cache / "nix-cache-info").write_text("StoreDir: /data/data/com.termux/files/usr/nix/store\n")
        path = "/data/data/com.termux/files/usr/nix/store/y-pkg"
        self.run_script(BOOTSTRAP, "--cache", str(cache),
                        "--public-key", "otra:BBBB", "--set-path", path)
        conf = (self.nix_root / "etc" / "nix.conf").read_text()
        self.assertIn("trusted-public-keys = otra:BBBB", conf)
        self.assertIn(f"nix-env -p {self.profile} --set {path}", self.log_text())

    def test_rollback_removes_profile_created_by_bootstrap(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment")
        self.run_script(BOOTSTRAP, "--cache", str(artifact))
        self.assertTrue(self.profile.is_symlink())
        self.run_script(BOOTSTRAP, "--rollback")
        self.assertFalse(self.profile.exists() or self.profile.is_symlink())
        self.assertFalse((self.nix_root / "var/lib/termux-nix/bootstrap.journal").exists())

    def test_catalog_option_is_imported(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment",
                               with_env=False)
        catalog = self.base / "catalog.tsv"
        catalog.write_text("ripgrep\t16.0.0\t/data/data/com.termux/files/usr/nix/store/rg-termux-ripgrep\n")
        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--public-key", "k:AAAA",
                        "--catalog", str(catalog), "--no-profile")
        self.assertEqual((self.nix_root / "etc" / "catalog.tsv").read_text(),
                         catalog.read_text())

    def test_profile_set_is_idempotent(self):
        profile_path = "/data/data/com.termux/files/usr/nix/store/x-user-environment"
        artifact = self._cache(profile_path)
        self.run_script(BOOTSTRAP, "--cache", str(artifact))
        self.run_script(BOOTSTRAP, "--cache", str(artifact))
        self.assertEqual(
            self.log_text().count(f"nix-env -p {self.profile} --set {profile_path}"), 1)

    def test_missing_key_fails(self):
        cache = self.base / "plain-cache"
        cache.mkdir()
        (cache / "nix-cache-info").write_text("StoreDir: /data/data/com.termux/files/usr/nix/store\n")
        result = self.run_script(BOOTSTRAP, "--cache", str(cache), "--no-profile", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("falta la clave pública", result.stderr)

    def test_rollback_restores_owned_files_when_unchanged(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment",
                               with_env=False)
        catalog = self.base / "catalog.tsv"
        catalog.write_text("nuevo\t1.0\t/data/data/com.termux/files/usr/nix/store/new-cat\n")
        (self.nix_root / "etc").mkdir(parents=True)
        (self.nix_root / "bin").mkdir(parents=True)
        old_catalog = "viejo\t0.9\t/data/data/com.termux/files/usr/nix/store/old-cat\n"
        old_script = "#!/bin/sh\necho gestor-anterior\n"
        (self.nix_root / "etc" / "catalog.tsv").write_text(old_catalog)
        (self.nix_root / "bin" / "termux-nix").write_text(old_script)
        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--public-key", "k:AAAA",
                        "--catalog", str(catalog), "--termux-nix", str(TERMUX_NIX),
                        "--no-profile")
        self.assertEqual((self.nix_root / "etc" / "catalog.tsv").read_text(),
                         catalog.read_text())
        self.assertNotEqual((self.nix_root / "bin" / "termux-nix").read_text(),
                            old_script)
        self.assertTrue((self.nix_root / "bin" / "termux-nix-activate").exists())
        journal = self.nix_root / "var" / "lib" / "termux-nix" / "bootstrap.journal"
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        text = journal.read_text()
        self.assertIn("owned_catalog_path=", text)
        self.assertIn("owned_bin_termux_nix_backup=", text)
        self.assertIn("owned_bin_termux_nix_intended_sha256=", text)

        self.run_script(BOOTSTRAP, "--rollback")
        self.assertEqual((self.nix_root / "etc" / "catalog.tsv").read_text(),
                         old_catalog)
        self.assertEqual((self.nix_root / "bin" / "termux-nix").read_text(),
                         old_script)
        self.assertFalse((self.nix_root / "bin" / "termux-nix-activate").exists())
        self.assertFalse(journal.exists())

    def test_rollback_preserves_unrelated_config_and_user_edits(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment",
                               with_env=False)
        home = self.base / "home"
        home.mkdir()
        etc = self.nix_root / "etc"
        etc.mkdir(parents=True)
        (etc / "nix.conf").write_text("config usuario\n")
        (etc / "extra.conf").write_text("extra usuario\n")
        sysdir = self.prefix / "etc" / "nix"
        sysdir.mkdir(parents=True)
        (sysdir / "nix.conf").write_text("sys usuario\n")
        (sysdir / "extra-sys.conf").write_text("extra sys\n")
        (self.nix_root / "bin").mkdir()
        (self.nix_root / "bin" / "user-tool").write_text("user tool\n")

        self.run_script(BOOTSTRAP, "--cache", str(artifact), "--public-key", "k:AAAA",
                        "--termux-nix", str(TERMUX_NIX), "--force", "--no-profile")
        self.assertNotEqual((etc / "nix.conf").read_text(), "config usuario\n")
        self.assertNotEqual((sysdir / "nix.conf").read_text(), "sys usuario\n")
        self.assertEqual((etc / "extra.conf").read_text(), "extra usuario\n")
        self.assertEqual((sysdir / "extra-sys.conf").read_text(), "extra sys\n")
        self.assertEqual((self.nix_root / "bin" / "user-tool").read_text(),
                         "user tool\n")

        # Cambios del usuario posteriores al bootstrap en ficheros gestionados
        # y ficheros ajenos: el rollback no debe pisarlos ni borrarlos.
        (etc / "nix.conf").write_text("edit usuario posterior\n")
        (etc / "catalog.tsv").write_text("edicion usuario catalogo\n")
        (self.nix_root / "bin" / "termux-nix").write_text("edicion usuario gestor\n")
        self.run_script(BOOTSTRAP, "--rollback")
        self.assertEqual((etc / "nix.conf").read_text(),
                         "edit usuario posterior\n")
        self.assertEqual((etc / "catalog.tsv").read_text(),
                         "edicion usuario catalogo\n")
        self.assertEqual((self.nix_root / "bin" / "termux-nix").read_text(),
                         "edicion usuario gestor\n")
        self.assertEqual((etc / "extra.conf").read_text(), "extra usuario\n")
        self.assertEqual((sysdir / "extra-sys.conf").read_text(), "extra sys\n")
        self.assertEqual((sysdir / "nix.conf").read_text(), "sys usuario\n")
        self.assertEqual((self.nix_root / "bin" / "user-tool").read_text(),
                         "user tool\n")
        self.assertTrue(sysdir.is_dir())

    def test_managed_target_symlink_is_not_replaced(self):
        artifact = self._cache("/data/data/com.termux/files/usr/nix/store/x-user-environment",
                               with_env=False)
        etc = self.nix_root / "etc"
        etc.mkdir(parents=True)
        user_cfg = self.base / "user-nix.conf"
        user_cfg.write_text("user config\n")
        (etc / "nix.conf").symlink_to(user_cfg)
        result = self.run_script(
            BOOTSTRAP, "--cache", str(artifact), "--public-key", "k:AAAA",
            "--no-profile", "--force", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no se reemplaza", result.stderr)
        self.assertTrue((etc / "nix.conf").is_symlink())
        self.assertEqual(user_cfg.read_text(), "user config\n")

    def test_rollback_restores_regular_profile_file(self):
        profile_path = "/data/data/com.termux/files/usr/nix/store/x-user-environment"
        artifact = self._cache(profile_path)
        self.profile.parent.mkdir(parents=True)
        self.profile.write_text("perfil legado\n")
        self.run_script(BOOTSTRAP, "--cache", str(artifact))
        self.assertTrue(self.profile.is_symlink())
        self.assertTrue((self.profile.parent / "default-1-link").is_symlink())
        self.run_script(BOOTSTRAP, "--rollback")
        self.assertFalse(self.profile.is_symlink())
        self.assertEqual(self.profile.read_text(), "perfil legado\n")
        self.assertFalse((self.profile.parent / "default-1-link").exists())

    def test_rollback_owns_home_profile_link(self):
        profile_path = "/data/data/com.termux/files/usr/nix/store/x-user-environment"
        artifact = self._cache(profile_path)
        home = self.base / "home"
        home.mkdir()
        link = home / ".nix-profile"
        link.symlink_to(self.base / "perfil-personal")
        self.run_script(BOOTSTRAP, "--cache", str(artifact))
        self.assertEqual(link.readlink(), self.profile)
        self.run_script(BOOTSTRAP, "--rollback")
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.readlink(), self.base / "perfil-personal")


class BootstrapInitSymlinkTests(ScriptTest):
    def init_library(self):
        text = BOOTSTRAP.read_text(encoding="utf-8")
        cut = text.index("\nmain() {")
        lib = self.base / "init-lib.sh"
        lib.write_text(text[:cut] + "\n", encoding="utf-8")
        return lib

    def run_lib(self, body, timeout=5):
        lib = self.init_library()
        return subprocess.run(
            ["bash", "-c", f"source '{lib}'\n{body}"],
            env=self.env, capture_output=True, text=True,
            timeout=timeout, check=False)

    def test_resolve_path_bounded_cycles_and_limit(self):
        a = self.base / "a-link"
        b = self.base / "b-link"
        a.symlink_to(b.name)
        b.symlink_to(a.name)
        r = self.run_lib(f"resolve_path_bounded '{a}'\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        r = self.run_lib(f"PROFILE='{a}'\nprofile_current_path\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

        d = self.base / "d"
        d.mkdir()
        target = d / "target"
        target.mkdir()
        prev = target
        chain = self.base / "chain"
        chain.mkdir()
        for i in range(41):
            link = chain / f"l{i}"
            link.symlink_to(prev.name if prev.parent == chain else str(prev))
            prev = link
        r = self.run_lib(f"resolve_path_bounded '{prev}' 40\n")
        self.assertNotEqual(r.returncode, 0)
        r = self.run_lib(f"resolve_path_bounded '{chain / 'l39'}' 40\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(target))
        r = self.run_lib(f"PROFILE='{chain / 'l39'}'\nprofile_current_path\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(target))

    def test_init_lock_keeps_profile_lock_empty_and_recovers_pid_file(self):
        lock = Path(str(self.profile) + ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("12345\n")
        r = self.run_lib(
            'init_lock_acquire\n'
            'stat -c %s "$PROFILE.lock"\n'
            'init_lock_release\n', timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "0")
        self.assertEqual(lock.stat().st_size, 0)
        probe = subprocess.run(
            ["flock", "-n", str(lock), "-c", "true"], capture_output=True)
        self.assertEqual(probe.returncode, 0)


if __name__ == "__main__":
    unittest.main()
