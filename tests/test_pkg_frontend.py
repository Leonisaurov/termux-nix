#!/usr/bin/env python3
"""Tests de los comandos pkg que no necesitan Nix real.

Se ejecuta `bash scripts/termux-nix pkg ...` con PREFIX apuntando a un prefijo
temporal y un nix-env falso que simula un perfil vacío.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"


class PkgFrontendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name) / "usr"
        (self.prefix / "nix" / "etc").mkdir(parents=True)
        (self.prefix / "nix" / "var" / "nix" / "profiles" / "default" / "bin").mkdir(parents=True)
        profile = self.prefix / "nix" / "var" / "nix" / "profiles" / "default"
        fake = profile / "bin" / "nix-env"
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
        self.store = self.prefix / "nix" / "store"
        self.foo = self.store / ("a" * 32 + "-termux-foo-1.2-x86_64")
        (self.foo / "bin").mkdir(parents=True)
        (self.foo / "bin" / "foo").write_text("#!/bin/sh\n")
        (self.foo / "nix-support").mkdir()
        (self.foo / "nix-support" / "termux-meta").write_text(
            "pkg=foo\nversion=1.2\narch=x86_64\n")
        (self.prefix / "nix" / "etc" / "catalog.tsv").write_text(
            f"foo\t1.2\t{self.foo}\nbar\t2.0\t{self.store / ('b' * 32 + '-termux-bar-2.0-x86_64')}\n")

    def run_pkg(self, *args):
        env = dict(os.environ, PREFIX=str(self.prefix))
        return subprocess.run(["bash", str(SCRIPT), "pkg", *args],
                              capture_output=True, text=True, env=env)

    def test_search(self):
        proc = self.run_pkg("search", "^foo$")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("foo", proc.stdout)
        self.assertIn("1.2", proc.stdout)

    def test_info(self):
        proc = self.run_pkg("info", "foo")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("nombre:    foo", proc.stdout)
        self.assertIn("versión:   1.2", proc.stdout)
        self.assertIn("instalado: no", proc.stdout)

    def test_files(self):
        proc = self.run_pkg("files", "foo")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.split(), ["bin", "bin/foo"])

    def test_install_desconocido_falla(self):
        proc = self.run_pkg("install", "no-existe")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no está en el catálogo", proc.stderr)

    def test_install_aliases_ins_add_in_enrutan_a_pkg_install(self):
        proc = self.run_sourced(
            'pkg_install() { printf "INSTALL:%s\\n" "$*"; }\n'
            'for a in install ins add in; do cmd_pkg "$a" foo -y; done\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["INSTALL:foo -y"] * 4)

    def test_pkg_help_documenta_alias_ins(self):
        proc = self.run_pkg("help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pkg install|ins|add|in", proc.stdout)

    def test_remove_essential_requires_force(self):
        (self.prefix / "nix" / "etc" / "essential.txt").write_text("foo\n")
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            f"  *--out-path*) echo '{self.foo}' ;;\n"
            "  *-q*) echo 'foo-1.2' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        proc = self.run_pkg("remove", "foo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Essential", proc.stderr)
        # Un patrón que no es el nombre exacto tampoco lo cuela: o casa
        # con lo instalado y salta la guarda, o no casa y se rechaza.
        proc = self.run_pkg("remove", "f?o")
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue("Essential" in proc.stderr or "no instalado" in proc.stderr,
                        proc.stderr)

    def test_version_newer_debian_epoch(self):
        # Extrae las funciones del script (sin ejecutar main) y comprueba el
        # comparador: con epoch manda el epoch; '~' ordena antes.
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        cases = [
            ("1:1.0", "9.9", 0),    # instalado con epoch mayor: no sube
            ("1.9", "1.10", 1),     # instalado menor: sí hay upgrade
            ("1.2", "1.2~rc1", 0),  # 1.2 > 1.2~rc1: no "sube" a la rc
            ("1.2~rc1", "1.2", 1),
            ("2.0", "2.0-0", 0),    # revisión vacía == '0' (dpkg)
            ("1.0-1", "1.0-2", 1),
            ("1.0~~", "1.0~", 1),   # '~~' ordena antes que '~'
            ("10.0", "9.0", 0),     # dígitos: 10 > 9 (no compara texto)
            ("1:1.0-1", "1:1.0", 0),
            ("1.0-1ubuntu1", "1.0-1", 0),
            ("1.0+git", "1.0", 0),  # '+' (43+256) por encima del fin de cadena
        ]
        for have, cand, want_rc in cases:
            proc = subprocess.run(
                ["bash", "-s", have, cand],
                input=src + '\nversion_newer "$1" "$2"\n',
                capture_output=True, text=True,
                env=dict(os.environ, PREFIX=str(self.prefix)))
            self.assertEqual(proc.returncode, want_rc,
                             f"{have} vs {cand}: {proc.stderr}")

    def fake_profile(self, installed):
        """nix-env falso con perfil persistente (state file)."""
        state = self.prefix / "fake-profile.txt"
        state.write_text("".join(f"{p}\n" for p in installed))
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            f"state={state}\n"
            "install=0\n"
            "for a in \"$@\"; do\n"
            "  [ \"$a\" = \"-i\" ] && install=1 && continue\n"
            "  [ \"$install\" = 1 ] && case \"$a\" in -*) ;; /*) echo \"$a\" >> \"$state\" ;; esac\n"
            "done\n"
            "case \"$*\" in\n"
            "  *--out-path*) cat \"$state\" ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        return state

    def store_pkg(self, dirname, name, version, control=None):
        p = self.store / dirname
        (p / "nix-support" / "control").mkdir(parents=True)
        (p / "nix-support" / "termux-meta").write_text(
            f"pkg={name}\nversion={version}\narch=x86_64\n")
        for kind, body in (control or {}).items():
            (p / "nix-support" / "control" / kind).write_text(body)
        return p

    def test_install_candidate_vs_candidate_conflict(self):
        a = self.store_pkg("a" * 32 + "-termux-aaa-1.0-x86_64", "aaa", "1.0",
                           {"conflicts": "bbb\n"})
        b = self.store_pkg("b" * 32 + "-termux-bbb-1.0-x86_64", "bbb", "1.0")
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"aaa\t1.0\t{a}\nbbb\t1.0\t{b}\n")
        self.fake_profile([])
        proc = self.run_pkg("install", "aaa", "bbb")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("conflicto:", proc.stderr)

    def test_install_unsatisfiable_version_dep(self):
        # Caso octomap-static: la versión pedida no existe en el perfil.
        bar = self.store_pkg("c" * 32 + "-termux-bar-1.0-x86_64", "bar", "1.0")
        octo = self.store_pkg(
            "d" * 32 + "-termux-octo-static-1.0-x86_64", "octo-static", "1.0",
            {"depends": "bar (= 9.9)\n"})
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"octo-static\t1.0\t{octo}\n")
        self.fake_profile([bar])
        proc = self.run_pkg("install", "octo-static")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("dependencia:", proc.stderr)
        self.assertIn("9.9", proc.stderr)

    def test_unversioned_provides_does_not_satisfy_versioned_dep(self):
        # Crítico R6: Provides sin versión NO satisface una dep versionada.
        prov = self.store_pkg("e" * 32 + "-termux-prov-1.0-x86_64", "prov",
                              "1.0", {"provides": "virt\n"})
        dep = self.store_pkg("f" * 32 + "-termux-dep-1.0-x86_64", "dep",
                             "1.0", {"depends": "virt (>= 2.0)\n"})
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"prov\t1.0\t{prov}\ndep\t1.0\t{dep}\n")
        self.fake_profile([])
        proc = self.run_pkg("install", "prov", "dep")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("dependencia:", proc.stderr)

    def test_version_dep_unsatisfied_by_new_version(self):
        # bb 2.0 está en la transacción pero aa exige << 2.0: rechazo
        # (el universo es el perfil final; aquí no hay otra bb).
        b2 = self.store_pkg("2" * 32 + "-termux-bb-2.0-x86_64", "bb", "2.0")
        a = self.store_pkg("3" * 32 + "-termux-aa-1.0-x86_64", "aa", "1.0",
                           {"depends": "bb (<< 2.0)\n"})
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"aa\t1.0\t{a}\nbb\t2.0\t{b2}\n")
        self.fake_profile([])
        proc = self.run_pkg("install", "aa", "bb")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("dependencia:", proc.stderr)

    def test_old_version_kept_in_profile_still_conflicts(self):
        # En install, cc 1.0 PERMANECE en el perfil final junto a cc 2.0:
        # su Conflicts contra aa sigue aplicando (universo = perfil
        # final). En upgrade/reinstall la versión vieja sale del
        # desired y por tanto del universo.
        c1 = self.store_pkg("4" * 32 + "-termux-cc-1.0-x86_64", "cc", "1.0",
                            {"conflicts": "aa\n"})
        c2 = self.store_pkg("5" * 32 + "-termux-cc-2.0-x86_64", "cc", "2.0")
        aa = self.store_pkg("6" * 32 + "-termux-aa-1.0-x86_64", "aa", "1.0")
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"aa\t1.0\t{aa}\ncc\t2.0\t{c2}\n")
        self.fake_profile([c1])
        proc = self.run_pkg("install", "aa", "cc")
        self.assertIn("conflicto:", proc.stderr)

    def test_install_conflict_rejected(self):
        bar = self.store / ("c" * 32 + "-termux-bar-1.0-x86_64")
        (bar / "nix-support").mkdir(parents=True)
        (bar / "nix-support" / "termux-meta").write_text(
            "pkg=bar\nversion=1.0\narch=x86_64\n")
        cand = self.store / ("d" * 32 + "-termux-cand-2.0-x86_64")
        (cand / "nix-support" / "control").mkdir(parents=True)
        (cand / "nix-support" / "termux-meta").write_text(
            "pkg=cand\nversion=2.0\narch=x86_64\n")
        (cand / "nix-support" / "control" / "conflicts").write_text("bar\n")
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text() + f"cand\t2.0\t{cand}\n")
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        # Perfil simulado con estado: -i añade paths, --out-path los lista.
        state = self.prefix / "fake-profile.txt"
        state.write_text(f"{bar}\n")
        fake.write_text(
            "#!/bin/sh\n"
            f"state={state}\n"
            "install=0\n"
            "for a in \"$@\"; do\n"
            "  [ \"$a\" = \"-i\" ] && install=1 && continue\n"
            "  [ \"$install\" = 1 ] && case \"$a\" in -*) ;; /*) echo \"$a\" >> \"$state\" ;; esac\n"
            "done\n"
            "case \"$*\" in\n"
            "  *--out-path*) cat \"$state\" ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        proc = self.run_pkg("install", "cand")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("conflicto:", proc.stderr)
        self.assertIn("Conflicts", proc.stderr)

    def test_list_installed_usa_el_perfil(self):
        proc = self.run_pkg("list-installed")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")

    # --- Funciones del frontend aisladas (source sin ejecutar main) ---------

    def run_sourced(self, body, env=None, path_prepend=None):
        """Ejecuta `body` con las funciones del script ya definidas."""
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        full_env = dict(os.environ, PREFIX=str(self.prefix))
        if env:
            full_env.update(env)
        if path_prepend is not None:
            full_env["PATH"] = f"{path_prepend}{os.pathsep}{full_env['PATH']}"
        return subprocess.run(["bash", "-s"], input=src + "\n" + body,
                              capture_output=True, text=True, env=full_env)

    def no_awk_stub(self):
        """awk falso que registra su uso: el catálogo en memoria no debe usarlo."""
        stub = self.prefix / "stub"
        stub.mkdir(exist_ok=True)
        log = self.prefix / "awk.log"
        awk = stub / "awk"
        awk.write_text(f"#!/bin/sh\necho invoked >> '{log}'\nexit 99\n")
        awk.chmod(0o755)
        return stub, log

    def test_catalog_lookup_y_version_sin_awk(self):
        stub, log = self.no_awk_stub()
        # Última línea sin salto final: debe leerse igual que con awk.
        (self.prefix / "nix" / "etc" / "catalog.tsv").write_text(
            f"foo\t1.2\t{self.foo}\nbar\t2.0\t/sin/salto")
        proc = self.run_sourced(
            "catalog_lookup foo\n"
            "catalog_version foo\n"
            "catalog_lookup bar\n"
            "catalog_lookup no-existe || echo SIN_MATCH\n",
            path_prepend=stub)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(),
                         [str(self.foo), "1.2", "/sin/salto", "SIN_MATCH"])
        self.assertFalse(log.exists(), "catalog_lookup no debe lanzar awk")

    def test_catalog_ausente_mantiene_el_fallo(self):
        (self.prefix / "nix" / "etc" / "catalog.tsv").unlink()
        proc = self.run_sourced(
            "catalog_lookup foo || echo SIN_CATALOGO\n"
            "catalog_version foo || echo SIN_VERSION\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["SIN_CATALOGO", "SIN_VERSION"])

    def test_package_name_of_mapa_meta_y_heuristica(self):
        stub, log = self.no_awk_stub()
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + "qu\t0.1\t/otro/qu\nqux\t4.0\t/otro/qux\n")
        baz = self.store / ("c" * 32 + "-termux-baz-3.0-x86_64")
        (baz / "nix-support").mkdir(parents=True)
        (baz / "nix-support" / "termux-meta").write_text(
            "pkg=baz\nversion=3.0\n")
        bar = self.store / ("b" * 32 + "-termux-bar-2.0-x86_64")
        heur = self.store / ("d" * 32 + "-termux-qux-4.0-x86_64")
        nada = self.store / ("e" * 32 + "-termux-nada-1.0-x86_64")
        proc = self.run_sourced(
            f'package_name_of "{bar}"\n'    # solo el mapa path→name
            f'package_name_of "{baz}"\n'    # fallback termux-meta
            f'package_name_of "{heur}"\n'   # heurística por basename (qux > qu)
            f'package_name_of "{nada}" || echo SIN_MATCH\n',
            path_prepend=stub)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(),
                         ["bar", "baz", "qux", "SIN_MATCH"])
        self.assertFalse(log.exists(), "package_name_of no debe lanzar awk")

    def test_profile_installed_paths_cachea_por_transaccion(self):
        state = self.prefix / "fake-profile.txt"
        state.write_text("/store/a\n/store/b\n")
        counter = self.prefix / "nix-env-calls"
        fake = self.prefix / "nix/var/nix/profiles/default/bin/nix-env"
        fake.write_text("#!/bin/sh\n"
                        f"echo call >> '{counter}'\n"
                        f"cat '{state}'\n")
        fake.chmod(0o755)
        proc = self.run_sourced(
            "profile_installed_paths\n"
            "profile_installed_paths\n"
            f'printf -- "-- calls %s\\n" "$(wc -l < {counter})"\n'
            "profile_paths_invalidate\n"
            "profile_installed_paths\n"
            f'printf -- "-- calls %s\\n" "$(wc -l < {counter})"\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(lines[:4],
                         ["/store/a", "/store/b", "/store/a", "/store/b"])
        self.assertEqual(
            [int(l.split()[-1]) for l in lines if l.startswith("-- calls")],
            [1, 2])

    def test_ensure_flake_conf_registro_y_system_idempotente(self):
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        conf = self.prefix / "nix" / "etc" / "nix.conf"
        conf.write_text("sandbox = false\n")
        script = (
            src
            + '\nwrite_flake_registry "$CONF_DIR/termux-flake"\n'
            + 'ensure_flake_conf\n'
            + 'ensure_flake_conf\n')
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = subprocess.run(["bash", "-s"], input=script,
                              capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = conf.read_text()
        self.assertEqual(text.count("flake-registry = "), 1)
        self.assertIn(f"flake-registry = {self.prefix}/nix/etc/flake-registry.json",
                      text)
        self.assertEqual(text.count("system = "), 1)
        self.assertIn("system = ", text)
        self.assertTrue((self.prefix / "nix" / "etc" / "flake-registry.json").is_file())
        import json
        reg = json.loads((self.prefix / "nix" / "etc" / "flake-registry.json").read_text())
        entries = {e["from"]["id"]: e for e in reg["flakes"]}
        self.assertEqual(entries["termux"]["from"],
                         {"type": "indirect", "id": "termux"})
        self.assertEqual(entries["templates"]["from"],
                         {"type": "indirect", "id": "templates"})
        for fid in ("termux", "templates"):
            self.assertEqual(entries[fid]["to"]["type"], "path")
            self.assertEqual(entries[fid]["to"]["path"],
                             str(self.prefix / "nix" / "etc" / "termux-flake"))
        text = conf.read_text()
        self.assertIn("http2 = false", text)
        self.assertIn("http-connections = 2", text)
        self.assertEqual(text.count("http2 = "), 1)
        self.assertEqual(text.count("http-connections = "), 1)
        self.assertTrue((self.prefix / "nix" / "etc" / "nix.conf.termux-nix.bak").is_file())

    def test_registro_flakes_conserva_entradas_personalizadas(self):
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        reg = self.prefix / "nix" / "etc" / "flake-registry.json"
        reg.write_text(
            '{"version":2,"flakes":['
            '{"from":{"type":"indirect","id":"mi-flake"},"to":{"type":"path","path":"/tmp/mi-flake"}},'
            '{"from":{"type":"indirect","id":"termux"},"to":{"type":"path","path":"/viejo"}}]}')
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = subprocess.run(
            ["bash", "-s"],
            input=src + '\nwrite_flake_registry "$CONF_DIR/termux-flake"\n',
            capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(reg.read_text())
        ids = [e["from"]["id"] for e in data["flakes"]]
        self.assertEqual(ids, ["termux", "templates", "mi-flake"])
        self.assertEqual(data["flakes"][2]["to"]["path"], "/tmp/mi-flake")

    def test_ensure_flake_conf_respeta_http2_personalizado(self):
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        conf = self.prefix / "nix" / "etc" / "nix.conf"
        conf.write_text("sandbox = false\nhttp2 = true\nhttp-connections = 8\n")
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = subprocess.run(
            ["bash", "-s"], input=src + '\nensure_flake_conf\n',
            capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = conf.read_text()
        self.assertIn("http2 = true", text)
        self.assertIn("http-connections = 8", text)
        self.assertEqual(text.count("http2 = "), 1)
        self.assertEqual(text.count("http-connections = "), 1)

    def test_ensure_flake_conf_considera_ambos_ficheros(self):
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        conf = self.prefix / "nix" / "etc" / "nix.conf"
        conf.write_text("sandbox = false\nhttp2 = false\n")
        other = self.prefix / "etc" / "nix" / "nix.conf"
        other.parent.mkdir(parents=True)
        original_other = (
            "sandbox = false\nhttp2 = true\nhttp-connections = 8\n"
            "flake-registry = /mi/registro.json\nsystem = x86_64-android\n")
        other.write_text(original_other)
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = subprocess.run(
            ["bash", "-s"], input=src + '\nensure_flake_conf\n',
            capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("http2", proc.stderr)
        self.assertIn("difiere entre ficheros", proc.stderr)
        text = conf.read_text()
        # http2 se respeta (false, sin duplicar) y las claves que solo estaban
        # en el otro fichero se propagan para que el efectivo sea coherente.
        self.assertIn("http2 = false", text)
        self.assertEqual(text.count("http2 = "), 1)
        self.assertIn("http-connections = 8", text)
        self.assertIn("flake-registry = /mi/registro.json", text)
        self.assertIn("system = x86_64-android", text)
        # Las claves nuevas de descarga se añaden si faltan en ambos ficheros;
        # los valores explícitos existentes de other se conservan intactos.
        other_text = other.read_text()
        self.assertTrue(other_text.startswith(original_other.rstrip("\n")))
        for line in ("connect-timeout = 60", "stalled-download-timeout = 300",
                     "filetransfer-retry-attempts = 5",
                     "narinfo-cache-negative-ttl = 0"):
            self.assertIn(line, text)
            self.assertIn(line, other_text)

    def test_ensure_flake_conf_completa_fichero_efectivo(self):
        # Caso real m19->m20: el snapshot nuevo trae false/2 en $CONF_DIR pero
        # el fichero global (el que lee Nix sin NIX_CONF_DIR) es de m19 y no
        # tiene esas claves; debe completarse con los valores conservadores.
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        conf = self.prefix / "nix" / "etc" / "nix.conf"
        conf.write_text(
            "sandbox = false\nhttp2 = false\nhttp-connections = 2\n")
        other = self.prefix / "etc" / "nix" / "nix.conf"
        other.parent.mkdir(parents=True)
        other.write_text(
            "sandbox = false\n"
            "substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64\n"
            "require-sigs = true\n")
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = subprocess.run(
            ["bash", "-s"], input=src + '\nensure_flake_conf\n',
            capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = other.read_text()
        self.assertIn("substituters = https://leonisaurov.github.io/termux-nix/cache/x86_64", text)
        self.assertIn("require-sigs = true", text)
        self.assertIn("http2 = false", text)
        self.assertIn("http-connections = 2", text)
        self.assertEqual(text.count("http2 = "), 1)
        self.assertEqual(text.count("http-connections = "), 1)
        for line in ("connect-timeout = 60", "stalled-download-timeout = 300",
                     "filetransfer-retry-attempts = 5",
                     "narinfo-cache-negative-ttl = 0"):
            self.assertIn(line, text)
        self.assertIn(f"flake-registry = {self.prefix}/nix/etc/flake-registry.json", text)
        self.assertIn("system = ", text)
        # Idempotente: una segunda pasada no duplica ni reescribe.
        proc2 = subprocess.run(
            ["bash", "-s"], input=src + '\nensure_flake_conf\n',
            capture_output=True, text=True, env=env)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(other.read_text(), text)

    def test_catalogo_reemplazado_invalida_cache_en_memoria(self):
        proc = self.run_sourced(
            "catalog_lookup foo\n"
            "printf 'foo\\t3.0\\t/nuevo/foo\\n' > \"$PREFIX/nix/etc/catalog.tsv\"\n"
            "catalog_lookup foo\n"
            "catalog_version foo\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(),
                         [str(self.foo), "/nuevo/foo", "3.0"])

    def test_flake_index_reemplazado_invalida_cache(self):
        flake = self.prefix / "nix" / "etc" / "termux-flake"
        flake.mkdir(parents=True)
        (flake / "flake.nix").write_text("{}\n")
        (flake / "packages.tsv").write_text(f"foo\tfoo1\t{self.foo}\n")
        proc = self.run_sourced(
            "flake_attr_for foo\n"
            f"printf 'foo\\tfoo2\\t/otro/foo\\n' > '{flake}/packages.tsv'\n"
            "flake_attr_for foo /otro/foo\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(),
                         [f"foo1", "foo2"])

    def test_cambio_de_generacion_del_perfil_invalida_cache(self):
        root = self.prefix.parent
        pa, pb = root / "prof-a", root / "prof-b"
        for name, pdir in (("a", pa), ("b", pb)):
            (pdir / "bin").mkdir(parents=True)
            fake = pdir / "bin" / "nix-env"
            fake.write_text(f"#!/bin/sh\necho /store/{name}\n")
            fake.chmod(0o755)
        link = root / "prof-link"
        link.symlink_to(pa)
        proc = self.run_sourced(
            "profile_installed_paths\n"
            f"ln -sfn '{pb}' '{link}'\n"
            "profile_installed_paths\n",
            env={"TERMUX_NIX_PROFILE": str(link)})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["/store/a", "/store/b"])

    def test_meta_y_snapshot_sin_sed_ni_head(self):
        stub = self.prefix / "stub-meta"
        stub.mkdir()
        log = self.prefix / "meta-tools.log"
        for tool in ("sed", "head", "awk"):
            p = stub / tool
            p.write_text(f"#!/bin/sh\necho {tool} >> '{log}'\nexit 99\n")
            p.chmod(0o755)
        baz = self.store / ("c" * 32 + "-termux-baz-3.0-x86_64")
        (baz / "nix-support").mkdir(parents=True)
        (baz / "nix-support" / "termux-meta").write_text(
            "pkg=baz\nversion=3.0\n")
        proc = self.run_sourced(
            f'package_name_of "{baz}"\n'
            f'package_version_of "{baz}"\n'
            f'installed_snapshot "$PREFIX/snap" "{baz}"\n'
            f'cat "$PREFIX/snap"\n',
            path_prepend=stub)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(),
                         ["baz", "3.0", f"baz\t3.0\t{baz}"])
        self.assertFalse(log.exists(), "no debe lanzar sed/head/awk por entrada")

    def test_installed_snapshot_meta_y_catalogo_coinciden(self):
        # Sin meta: cae al catálogo (versión y nombre por path).
        bar = self.store / ("b" * 32 + "-termux-bar-2.0-x86_64")
        bar.mkdir(parents=True)
        proc = self.run_sourced(
            f'installed_snapshot "$PREFIX/snap" "{self.foo}" "{bar}"\n'
            f'cat "$PREFIX/snap"\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), [
            f"foo\t1.2\t{self.foo}",
            f"bar\t2.0\t{bar}",
        ])

    def test_sync_own_tools_sin_cargar_catalogo_si_meta_presente(self):
        tn = self.store / ("9" * 32 + "-termux-termux-nix-1.0-x86_64")
        (tn / "nix" / "bin").mkdir(parents=True)
        (tn / "nix" / "bin" / "termux-nix-activate").write_text("#!/bin/sh\n")
        (tn / "nix-support").mkdir()
        (tn / "nix-support" / "termux-meta").write_text(
            "pkg=termux-nix\nversion=1.0\narch=x86_64\n")
        state = self.prefix / "termux-nix-profile.txt"
        state.write_text(f"{tn}\n")
        fake = (self.prefix / "nix/var/nix/profiles/default/bin/nix-env")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            f"  *--out-path*) cat '{state}' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n")
        fake.chmod(0o755)
        log = self.prefix / "catalog-loaded.log"
        proc = self.run_sourced(
            "catalog_load_once() { echo called >> \"$CATALOG_LOG\"; return 1; }\n"
            "sync_own_tools\n"
            f'[ -f "{self.prefix}/nix/bin/termux-nix-activate" ] && echo COPIED\n'
            f'[ -f "{self.prefix}/nix/etc/termux-nix-activate" ] || true',
            env={"CATALOG_LOG": str(log)})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("COPIED", proc.stdout)
        self.assertFalse(log.exists(),
                         "sync_own_tools no debe cargar el catálogo completo")

    def test_stale_store_links_ignora_legacy_equivalente(self):
        # Un enlace que apunta a la generación anterior pero resuelve al mismo
        # fichero real del store no debe disparar la re-activación del gestor.
        pkg = self.store / ("c" * 32 + "-termux-pkg-1.0-x86_64")
        (pkg / "bin").mkdir(parents=True)
        pkg_tool = pkg / "bin" / "tool"
        pkg_tool.write_text("#!/bin/sh\n")
        old_gen = self.store / ("1" * 32 + "-profile")
        new_gen = self.store / ("2" * 32 + "-profile")
        for gen in (old_gen, new_gen):
            (gen / "bin").mkdir(parents=True)
            (gen / "bin" / "tool").symlink_to(pkg_tool)
        live = self.prefix / "bin"
        live.mkdir()
        (live / "tool").symlink_to(old_gen / "bin" / "tool")
        body = (f'if stale_store_links_exist "{new_gen}"; then '
                "echo STALE; else echo CLEAN; fi\n")
        env = {"TERMUX_NIX_ACTIVATE_HOST_TOOLS": "1"}
        proc = self.run_sourced(body, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "CLEAN", proc.stderr)

        other = self.store / ("d" * 32 + "-termux-other-1.0-x86_64")
        (other / "bin").mkdir(parents=True)
        other_tool = other / "bin" / "tool"
        other_tool.write_text("#!/bin/sh\n")
        (new_gen / "bin" / "tool").unlink()
        (new_gen / "bin" / "tool").symlink_to(other_tool)
        proc = self.run_sourced(body, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "STALE", proc.stderr)

    def test_verify_transaction_perfil_grande_conflicto_y_deps(self):
        # Perfil previo de 24 paquetes con meta/depends compartidos: ejercita
        # las cachés de meta/control de verify_transaction sin cambiar la
        # semántica (una dependencia insatisfecha se sigue rechazando).
        import subprocess as sp
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        paths = []
        for i in range(24):
            name = f"pkg{i:02d}"
            p = self.store_pkg(
                f"{i:02d}" + "a" * 30 + f"-termux-{name}-1.0-x86_64", name,
                "1.0", {"depends": "libbase\n"})
            paths.append(p)
        lib = self.store_pkg("ff" + "b" * 30 + "-termux-libbase-1.0-x86_64",
                             "libbase", "1.0")
        paths.append(lib)
        prev = self.prefix / "prev.tsv"
        prev.write_text("".join(f"pkg{i:02d}\t1.0\t{paths[i]}\n"
                                for i in range(24))
                        + f"libbase\t1.0\t{lib}\n")
        catalog = self.prefix / "nix" / "etc" / "catalog.tsv"
        catalog.write_text(catalog.read_text()
                           + f"libbase\t1.0\t{lib}\n")
        bad = self.store_pkg("ee" + "c" * 30 + "-termux-bad-1.0-x86_64",
                             "bad", "1.0", {"depends": "libmissing\n"})
        # En el bootstrap real el helper vive en $NIX_ROOT/bin; con `bash -s`
        # no hay dirname($0) que resolver, así que se instala igual en el
        # prefijo temporal del test.
        (self.prefix / "nix" / "bin").mkdir(parents=True, exist_ok=True)
        (self.prefix / "nix" / "var" / "lib" / "termux-nix").mkdir(
            parents=True, exist_ok=True)
        (self.prefix / "nix" / "bin" / "termux-nix-closure.py").write_bytes(
            (ROOT / "scripts" / "termux-nix-closure.py").read_bytes())
        script = src + '\nverify_transaction "$1" "$2" "$3"\n'
        env = dict(os.environ, PREFIX=str(self.prefix))
        proc = sp.run(["bash", "-s", str(prev), str(lib), str(bad)],
                      input=script, capture_output=True, text=True, env=env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("dependencia: bad requiere libmissing", proc.stderr)

    def test_timing_solo_con_TERMUX_NIX_TIMING(self):
        off = self.run_pkg("upgrade")
        on = subprocess.run(
            ["bash", str(SCRIPT), "pkg", "upgrade"],
            capture_output=True, text=True,
            env=dict(os.environ, PREFIX=str(self.prefix),
                     TERMUX_NIX_TIMING="1"))
        self.assertEqual(off.returncode, 0, off.stderr)
        self.assertEqual(on.returncode, 0, on.stderr)
        self.assertNotIn("timing:", off.stderr)
        self.assertEqual(off.stdout, on.stdout)
        self.assertIn("timing: lock", on.stderr)
        self.assertIn("timing: total", on.stderr)

    def test_repo_catalog_load_bajo_set_u(self):
        # _SRC_LOADED debe ser array asociativo: como escalar, _SRC_LOADED[termux-x11]
        # se evalúa aritméticamente y con set -u revienta con
        # "termux: unbound variable" en pkg upgrade por fuente.
        src = SCRIPT.read_text().rsplit('\nmain "$@"', 1)[0]
        conf = self.prefix / "nix" / "etc"
        (conf / "repos" / "termux-x11").mkdir(parents=True)
        env = dict(os.environ, PREFIX=str(self.prefix))
        script = src + r'''
repo_arch() { printf 'x86_64\n'; }
repo_catalog_load termux-x11 || exit 3
printf '%s\n' "${_SRC_PATH[termux-x11|xeyes]:-}"
'''
        (conf / "repos" / "termux-x11" / "catalog-x86_64.tsv").write_text(
            "xeyes\t1.3.1\t/nix/store/x-termux-xeyes\n")
        proc = subprocess.run(["bash", "-s"], input=script,
                              capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "/nix/store/x-termux-xeyes")


if __name__ == "__main__":
    unittest.main()
