#!/usr/bin/env python3
"""Tests de la UX de repositorios opt-in (Fase D, M21).

Ejercita `pkg repo`, los metapaquetes x11-repo/root-repo/glibc-repo/tur-repo
y el selector FUENTE#PAQUETE sin necesitar Nix real ni red.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix"
REPOS_JSON = ROOT / "sources" / "repos.json"


class RepoUxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name) / "usr"
        self.conf = self.prefix / "nix" / "etc"
        self.conf.mkdir(parents=True)
        profile = self.prefix / "nix" / "var" / "nix" / "profiles" / "default"
        (profile / "bin").mkdir(parents=True)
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
        (self.conf / "catalog.tsv").write_text(f"foo\t1.2\t{self.foo}\n")

    def env(self):
        return dict(os.environ, PREFIX=str(self.prefix),
                    TERMUX_NIX_ARCH="x86_64")

    def run_pkg(self, *args):
        return subprocess.run(["bash", str(SCRIPT), "pkg", *args],
                              capture_output=True, text=True, env=self.env())

    def run_sourced(self, body):
        src = SCRIPT.read_text().rsplit("\nmain ", 1)[0]
        return subprocess.run(["bash", "-s"], input=src + "\n" + body,
                              capture_output=True, text=True, env=self.env())

    def write_repo_catalog(self, repo, rows):
        path = self.conf / "repos" / repo / "catalog-x86_64.tsv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{n}\t{v}\t{p}\n" for n, v, p in rows))
        return path

    # --- paridad con la fuente declarativa ---------------------------------

    def test_tabla_embebida_paridad_con_sources_repos_json(self):
        proc = self.run_sourced("repo_rows")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(REPOS_JSON.read_text())
        sources = doc["sources"]
        rows = {}
        for line in proc.stdout.splitlines():
            if not line:
                continue
            (rid, aliases, fmt, abi, trust, stability, prio, sync, arches,
             meta, device) = line.split("|")
            rows[rid] = {
                "aliases": aliases.split(),
                "format": fmt,
                "abi": abi,
                "trust": trust,
                "stability": stability,
                "priority": int(prio),
                "sync": sync == "1",
                "arches": (["x86_64", "aarch64"] if arches == "both"
                           else [arches]),
                "metapackage": meta,
                "device": device == "yes",
            }
        self.assertEqual(set(rows), set(sources))
        meta_by_id = {v: k for k, v in doc["repo_metapackages"].items()}
        for sid, src in sources.items():
            row = rows[sid]
            self.assertEqual(row["aliases"], src.get("aliases", []), sid)
            self.assertEqual(row["format"], src["format"], sid)
            self.assertEqual(row["abi"], src["abi"], sid)
            self.assertEqual(row["trust"], src["trust"], sid)
            self.assertEqual(row["stability"], src["stability"], sid)
            self.assertEqual(row["priority"], src["priority"], sid)
            self.assertEqual(row["sync"], src["sync"], sid)
            self.assertEqual(row["arches"], src["architectures"], sid)
            self.assertEqual(row["metapackage"], meta_by_id.get(sid, ""), sid)
            self.assertEqual(row["device"], src.get("usable_on_device", True),
                             sid)

    def test_cierre_dependencias_embebido_paridad_con_repos_json(self):
        proc = self.run_sourced("repo_dependency_closure termux-main")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        sources = json.loads(REPOS_JSON.read_text())["sources"]

        def closure(sid):
            seen, stack = set(), [sid]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                stack.extend(sources[cur]["allowed_dependencies"])
            return seen - {"termux-main"}

        for sid in sources:
            proc = self.run_sourced(f"repo_dependency_closure {sid}")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            got = set(proc.stdout.split())
            self.assertEqual(got, closure(sid), sid)
            self.assertEqual(proc.stdout.strip().split(),
                             list(dict.fromkeys(proc.stdout.strip().split())),
                             sid)

    def test_substituter_incluye_deps_cruzadas_firmadas(self):
        (self.conf / "nix.conf").write_text(
            "substituters = https://example.test/cache/x86_64 path:/nix/store\n")
        proc = self.run_sourced(
            'repo_conf_upsert_substituter termux-tur && cat "$CONF_DIR/nix.conf"')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        conf = (self.conf / "nix.conf").read_text()
        self.assertIn("# termux-nix-fuente:termux-tur", conf)
        for dep in ("termux-tur", "termux-tur-on-device", "termux-x11"):
            self.assertIn(f"https://example.test/cache/repos/{dep}/x86_64", conf)
        self.assertNotIn("repos/termux-root", conf)
        proc = self.run_sourced(
            'repo_conf_upsert_substituter termux-tur-hacking && '
            'cat "$CONF_DIR/nix.conf"')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        conf = (self.conf / "nix.conf").read_text()
        self.assertIn("# termux-nix-fuente:termux-tur-hacking", conf)
        self.assertIn("repos/termux-root/x86_64", conf)
        # Remover el bloque de una fuente no toca otros bloques ni main.
        proc = self.run_sourced(
            'repo_conf_remove_substituter termux-tur && cat "$CONF_DIR/nix.conf"')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        conf = (self.conf / "nix.conf").read_text()
        self.assertNotIn("# termux-nix-fuente:termux-tur\n", conf)
        self.assertIn("# termux-nix-fuente:termux-tur-hacking", conf)
        self.assertIn("substituters = https://example.test/cache/x86_64", conf)

    # --- pkg repo list/enable/disable/status -------------------------------

    def test_list_estado_por_defecto(self):
        proc = self.run_pkg("repo", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = {l.split()[0]: l for l in proc.stdout.splitlines()[1:]}
        self.assertIn("habilitada", lines["termux-main"])
        self.assertIn("deshabilitada", lines["termux-x11"])
        self.assertIn("deshabilitada", lines["termux-glibc"])
        self.assertIn("no-disponible:sync-false", lines["termux-pacman-main"])
        self.assertIn("no-disponible:host-linux", lines["termux-pacman-cgct"])

    def test_enable_disable_alias_y_metapaquete_persistente(self):
        proc = self.run_pkg("repo", "enable", "x11")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        state = self.conf / "repos.enabled"
        self.assertEqual(state.read_text().split(), ["termux-x11"])
        self.assertIn("termux-x11", proc.stderr)
        # Idempotente.
        proc = self.run_pkg("repo", "enable", "termux-x11")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(state.read_text().split(), ["termux-x11"])
        # Alias de metapaquete y segundo repo.
        proc = self.run_pkg("repo", "enable", "glibc-repo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(state.read_text().split(),
                         ["termux-glibc", "termux-x11"])
        self.assertIn("ABI glibc separada de Bionic", proc.stderr)
        # Deshabilitar conserva el resto y no borra nada.
        proc = self.run_pkg("repo", "disable", "glibc")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(state.read_text().split(), ["termux-x11"])
        self.assertIn("se conservan", proc.stderr)

    def test_main_no_se_puede_deshabilitar_ni_desconocidos(self):
        proc = self.run_pkg("repo", "disable", "termux-main")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no se puede deshabilitar", proc.stderr)
        proc = self.run_pkg("repo", "enable", "no-existe")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("repositorio desconocido", proc.stderr)
        proc = self.run_pkg("repo", "repo-x")
        self.assertNotEqual(proc.returncode, 0)

    def test_no_disponibles_sync_false_y_host_linux(self):
        proc = self.run_pkg("repo", "enable", "termux-pacman-main")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sync=false", proc.stderr)
        proc = self.run_pkg("repo", "enable", "termux-pacman-cgct")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("solo host Linux", proc.stderr)
        self.assertFalse((self.conf / "repos.enabled").exists())

    def test_status_sin_snapshot_publicado_y_con_catalogo(self):
        self.run_pkg("repo", "enable", "x11")
        proc = self.run_pkg("repo", "status")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = {l.split()[0]: l for l in proc.stdout.splitlines()[1:]}
        self.assertIn("presente", lines["termux-main"])
        self.assertIn("sin-publicar", lines["termux-x11"])
        self.write_repo_catalog("termux-x11", [("xfoo", "1.0",
                                               "/store/xfoo")])
        proc = self.run_pkg("repo", "status")
        lines = {l.split()[0]: l for l in proc.stdout.splitlines()[1:]}
        self.assertIn("presente", lines["termux-x11"])

    def test_tur_community_avisa_sin_sustituir_main(self):
        proc = self.run_pkg("repo", "enable", "tur")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("community/community", proc.stderr)
        self.assertIn("no sustituye", proc.stderr)

    # --- metapaquetes clásicos ----------------------------------------------

    def test_pkg_install_x11_repo_habilita_sin_instalar(self):
        proc = self.run_pkg("install", "x11-repo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.conf / "repos.enabled").read_text().split(),
                         ["termux-x11"])
        self.assertIn("habilitado", proc.stderr)
        # Combinado con opciones (-y) tampoco intenta instalar nada.
        proc = self.run_pkg("install", "-y", "root-repo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.conf / "repos.enabled").read_text().split(),
                         ["termux-root", "termux-x11"])

    # --- selector FUENTE#PAQUETE y búsqueda por repo ------------------------

    def test_selector_falla_cerrado_si_deshabilitada_o_sin_catalogo(self):
        proc = self.run_pkg("info", "x11#xfoo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no habilitada", proc.stderr)
        self.run_pkg("repo", "enable", "x11")
        proc = self.run_pkg("info", "x11#xfoo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sin catálogo por fuente publicado", proc.stderr)
        proc = self.run_pkg("install", "x11#xfoo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sin catálogo por fuente publicado", proc.stderr)

    def test_selector_resuelve_contrato_y_no_toca_main_ni_nixpkgs(self):
        self.run_pkg("repo", "enable", "x11")
        xfoo = self.store / ("b" * 32 + "-termux-xfoo-1.0-x86_64")
        self.write_repo_catalog("termux-x11",
                                [("xfoo", "1.0", str(xfoo))])
        proc = self.run_sourced(
            'repo_selector_resolve "x11#xfoo" && '
            'printf "%s|%s|%s|%s\\n" "$REPO_SEL_ID" "$REPO_SEL_PKG" '
            '"$REPO_SEL_VERSION" "$REPO_SEL_PATH"\n'
            '! repo_selector_resolve "termux#vim" && echo TERMUX_SIN_SELECTOR\n'
            '! repo_selector_resolve "nixpkgs#hola" && echo NIXPKGS_SIN_SELECTOR\n'
            'if (repo_selector_resolve "x11#no-existe") 2>/dev/null; then '
            'echo NO_FALLA; else echo AUSENTE_FALLA; fi\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(lines[0], f"termux-x11|xfoo|1.0|{xfoo}")
        self.assertIn("TERMUX_SIN_SELECTOR", lines)
        self.assertIn("NIXPKGS_SIN_SELECTOR", lines)
        self.assertIn("AUSENTE_FALLA", lines)

    def test_search_por_repo_y_selector(self):
        self.run_pkg("repo", "enable", "x11")
        xfoo = self.store / ("b" * 32 + "-termux-xfoo-1.0-x86_64")
        self.write_repo_catalog("termux-x11",
                                [("xfoo", "1.0", str(xfoo))])
        proc = self.run_pkg("search", "--repo", "x11", "xfoo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("termux-x11", proc.stdout)
        self.assertIn("xfoo", proc.stdout)
        self.assertIn("1.0", proc.stdout)
        proc = self.run_pkg("search", "x11#xfoo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("xfoo", proc.stdout)
        # Main conserva su formato clásico.
        proc = self.run_pkg("search", "^foo$")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("foo", proc.stdout)
        self.assertIn("1.2", proc.stdout)
        # Fuente no habilitada: error claro, sin buscar.
        proc = self.run_pkg("search", "--repo", "root", "foo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no habilitada", proc.stderr)

    def test_info_selector_muestra_fuente(self):
        self.run_pkg("repo", "enable", "x11")
        xfoo = self.store / ("b" * 32 + "-termux-xfoo-1.0-x86_64")
        self.write_repo_catalog("termux-x11",
                                [("xfoo", "1.0", str(xfoo))])
        proc = self.run_pkg("info", "x11#xfoo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fuente:    termux-x11", proc.stdout)
        self.assertIn("versión:   1.0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
