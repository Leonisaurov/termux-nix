#!/usr/bin/env python3
"""P0.A: planificador común S1 (resolución de proveedores antes de mutar)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "scripts" / "termux-nix-closure.py"
PREFIX = "/data/data/com.termux/files/usr"


class ClosurePlanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.store = self.base / "store"
        self.store.mkdir()
        self.catalog = self.base / "catalog.tsv"

    def pkg(self, dirname, name, version, files=None, *, meta_pkg=None,
            arch="x86_64", sha="", url="", control=None):
        path = self.store / dirname
        (path / "nix-support").mkdir(parents=True, exist_ok=True)
        (path / "nix-support" / "termux-meta").write_text(
            f"pkg={meta_pkg or name}\nversion={version}\narch={arch}\n"
            f"url={url}\nsha256={sha}\n")
        for rel, body in (files or {name: f"#!/bin/sh\necho {name}\n"}).items():
            f = path / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body)
        for kind, body in (control or {}).items():
            c = path / "nix-support" / "control"
            c.mkdir(parents=True, exist_ok=True)
            (c / kind).write_text(body)
        return path

    def plan(self, base_rows, requested, closure, expect_ok=True,
             max_rounds=None, max_search_states=None):
        f_base = self.base / "base.tsv"
        f_req = self.base / "req.txt"
        f_clo = self.base / "clo.txt"
        f_out = self.base / "plan.json"
        f_base.write_text("".join(
            "%s\t%s\t%s%s\n" % (n, v, p, "" if flag is None else "\t" + str(flag))
            for n, v, p, flag in base_rows))
        f_req.write_text("".join(p + "\n" for p in requested))
        f_clo.write_text("".join(p + "\n" for p in closure))
        cmd = [sys.executable, str(PLAN), "plan", "--prefix", PREFIX,
               "--store", str(self.store), "--catalog", str(self.catalog),
               "--base", str(f_base), "--requested-file", str(f_req),
               "--closure-file", str(f_clo), "--out", str(f_out)]
        if max_rounds is not None:
            cmd += ["--max-rounds", str(max_rounds)]
        if max_search_states is not None:
            cmd += ["--max-search-states", str(max_search_states)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        else:
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(f_out.read_text()) if f_out.exists() else {}
        return proc, data, f_out

    def test_e5_misma_version_payload_equivalente_no_duplica(self):
        # Mismo .deb/version/sha/canal; solo cambia nix-support/termux-deps
        # (caso real E5 termux-tools -> curl distinto): no se añade el duplicado.
        a = self.pkg("aaaa-termux-tools-1.46.0-aarch64", "termux-tools",
                     "1.46.0", {"bin/chsh": "#!/bin/sh\nid\n"},
                     arch="aarch64", sha="same", url="https://example/tools.deb")
        (a / "nix-support" / "termux-deps").write_text("/store/hashCurlA\n")
        b = self.pkg("bbbb-termux-tools-1.46.0-aarch64", "termux-tools",
                     "1.46.0", {"bin/chsh": "#!/bin/sh\nid\n"},
                     arch="aarch64", sha="same", url="https://example/tools.deb")
        (b / "nix-support" / "termux-deps").write_text("/store/hashCurlB\n")
        root = self.pkg("cccc-root-1.0-aarch64", "root", "1.0", arch="aarch64")
        proc, data, _ = self.plan(
            [("termux-tools", "1.46.0", str(a), 1)],
            [str(root)], [str(root), str(a), str(b)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["add"], [])
        self.assertEqual(data["remove"], [])
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(a), selected)
        self.assertIn(str(root), selected)
        self.assertNotIn(str(b), selected)
        self.assertTrue(any(s["path"] == str(b) for s in data["skipped"]))

    def test_e2_libsodium_mas_nueva_satisface_dependencia(self):
        new = self.pkg("cccc-libsodium-1.0.23-aarch64", "libsodium", "1.0.23",
                       {"lib/libsodium.so": "new"}, arch="aarch64")
        old = self.pkg("dddd-libsodium-1.0.22-1-aarch64", "libsodium", "1.0.22-1",
                       {"lib/libsodium.so": "old"}, arch="aarch64")
        vim = self.pkg("eeee-vim-9.1-aarch64", "vim", "9.1",
                       {"bin/vim": "vim"}, arch="aarch64",
                       control={"depends": "libsodium (>= 1.0.18)\n"})
        proc, data, _ = self.plan(
            [("libsodium", "1.0.23", str(new), 1)],
            [str(vim)], [str(vim), str(old), str(new)])
        self.assertEqual(proc.stderr, "")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(new), selected)
        self.assertIn(str(vim), selected)
        self.assertNotIn(str(old), selected)
        self.assertEqual(data["add"], [])

    def test_e2_flex_viejo_omitido_con_mayor_activo(self):
        new = self.pkg("aaaa-flex-2.7.24-aarch64", "flex", "2.7.24",
                       {"bin/flex": "new"}, arch="aarch64")
        old = self.pkg("bbbb-flex-2.7.23-aarch64", "flex", "2.7.23",
                       {"bin/flex": "old"}, arch="aarch64")
        fish = self.pkg("cccc-fish-4.0-aarch64", "fish", "4.0",
                        {"bin/fish": "fish"}, arch="aarch64",
                        control={"depends": "flex\n"})
        proc, data, _ = self.plan(
            [("flex", "2.7.24", str(new), 1)], [str(fish)],
            [str(fish), str(old), str(new)])
        self.assertEqual(proc.stderr, "")
        selected = {x["path"] for x in data["selected"]}
        self.assertNotIn(str(old), selected)
        self.assertEqual(data["add"], [])

    def test_dependencia_exacta_incompatible_rechaza_con_cadena(self):
        old = self.pkg("aaaa-libfoo-1.0-x86_64", "libfoo", "1.0",
                       {"lib/libfoo.so": "old"})
        new = self.pkg("bbbb-libfoo-2.0-x86_64", "libfoo", "2.0",
                       {"lib/libfoo.so": "new"})
        app = self.pkg("cccc-app-1.0-x86_64", "app", "1.0",
                       {"bin/app": "app"},
                       control={"depends": "libfoo (= 2.0)\n"})
        proc, data, _ = self.plan(
            [("libfoo", "1.0", str(old), 1)], [str(app)],
            [str(app), str(new), str(old)], expect_ok=False)
        self.assertIn("dependencia:", proc.stderr)
        self.assertIn("libfoo", proc.stderr)
        self.assertIn("1.0", proc.stderr)
        self.assertTrue(data.get("errors"))

    def test_dependencia_automatica_no_explicita_puede_actualizarse(self):
        old = self.pkg("aaaa-libfoo-1.0-x86_64", "libfoo", "1.0",
                       {"lib/libfoo.so": "old"})
        new = self.pkg("bbbb-libfoo-2.0-x86_64", "libfoo", "2.0",
                       {"lib/libfoo.so": "new"})
        app = self.pkg("cccc-app-1.0-x86_64", "app", "1.0",
                       {"bin/app": "app"},
                       control={"depends": "libfoo (>= 2.0)\n"})
        proc, data, _ = self.plan(
            [("libfoo", "1.0", str(old), 0)], [str(app)],
            [str(app), str(new), str(old)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["add"], [str(new)])
        self.assertEqual(data["remove"], [str(old)])
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(new), selected)
        self.assertNotIn(str(old), selected)

    def test_misma_version_payload_distinto_rechaza(self):
        active = self.pkg("aaaa-termux-tools-1.46-aarch64", "termux-tools",
                          "1.46", {"bin/chsh": "uno"}, arch="aarch64",
                          sha="same", url="https://example/tools.deb")
        other = self.pkg("bbbb-termux-tools-1.46-aarch64", "termux-tools",
                         "1.46", {"bin/chsh": "dos"}, arch="aarch64",
                         sha="same", url="https://example/tools.deb")
        root = self.pkg("cccc-root-1.0-aarch64", "root", "1.0", arch="aarch64")
        proc, data, _ = self.plan(
            [("termux-tools", "1.46", str(active), 1)], [str(root)],
            [str(root), str(other)], expect_ok=False)
        self.assertIn("conflicto de identidad", proc.stderr)

    def test_solicitados_mismo_nombre_canal_distinto_rechaza_abi(self):
        a = self.pkg("aaaa-foo-1.0-bionic", "foo", "1.0", {"bin/foo": "a"},
                     url="https://packages-cf.termux.dev/apt/termux-main/foo.deb")
        b = self.pkg("bbbb-foo-2.0-glibc", "foo", "2.0", {"bin/foo": "b"},
                     url="https://packages-cf.termux.dev/apt/termux-glibc/foo.deb")
        proc, _, _ = self.plan([], [str(a), str(b)], [str(a), str(b)],
                               expect_ok=False)
        self.assertIn("conflicto de versión/procedencia", proc.stderr)
        self.assertIn("ABI/procedencia incompatible", proc.stderr)

    def test_colision_de_archivos_entre_seleccionados_rechaza(self):
        alpha = self.pkg("aaaa-alpha-1.0-x86_64", "alpha", "1.0",
                         {"bin/shared": "alpha"})
        beta = self.pkg("bbbb-beta-1.0-x86_64", "beta", "1.0",
                        {"bin/shared": "beta"})
        proc, _, _ = self.plan(
            [("alpha", "1.0", str(alpha), 1)], [str(beta)], [str(beta)],
            expect_ok=False)
        self.assertIn("conflicto de archivos", proc.stderr)
        self.assertIn("shared", proc.stderr)

    def test_busqueda_no_descarta_cierre_ajeno_para_ocultar_colision(self):
        hello = self.pkg("aaaa-hello-2.12-x86_64", "hello", "2.12",
                         {"bin/hello": "#!/bin/sh\necho hello\n"})
        libfoo = self.pkg("bbbb-libfoo-1.0-x86_64", "libfoo", "1.0",
                          {"bin/hello": "#!/bin/sh\necho colision\n"})
        proc, data, _ = self.plan(
            [], [str(hello)], [str(hello), str(libfoo)], expect_ok=False)
        self.assertIn("conflicto de archivos", proc.stderr)
        self.assertEqual(data["resolution_status"], "unsatisfiable")
        self.assertIn("libfoo", proc.stderr)

    def test_e2_actualizacion_automatica_sin_explicito_vs_eliminacion(self):
        # Misma versión canal: si el activo es dependencia automática (flag 0)
        # y el cierre trae una instancia equivalente, se conserva el activo
        # (no se añade); si es un root explícito tampoco se duplica.
        a = self.pkg("aaaa-libx-1.0-x86_64", "libx", "1.0", {"lib/x": "x"})
        b = self.pkg("bbbb-libx-1.0-x86_64", "libx", "1.0", {"lib/x": "x"})
        root = self.pkg("cccc-root-1.0-x86_64", "root", "1.0", {"bin/root": "r"})
        proc, data, _ = self.plan(
            [("libx", "1.0", str(a), 0)], [str(root)],
            [str(root), str(b)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["add"], [])
        self.assertEqual(data["remove"], [])

    def test_candidatos_misma_version_no_equivalentes_rechaza(self):
        a = self.pkg("aaaa-libx-1.0-x86_64", "libx", "1.0", {"lib/x": "a"})
        b = self.pkg("bbbb-libx-1.0-x86_64", "libx", "1.0", {"lib/x": "b"})
        root = self.pkg("cccc-root-1.0-x86_64", "root", "1.0", {"bin/root": "r"})
        proc, _, _ = self.plan([], [str(root)], [str(root), str(a), str(b)],
                               expect_ok=False)
        self.assertIn("conflicto de identidad", proc.stderr)
        self.assertIn("libx", proc.stderr)

    def test_candidatos_distintas_versiones_prefiere_mayor(self):
        old = self.pkg("aaaa-libx-1.0-x86_64", "libx", "1.0", {"lib/x": "old"})
        new = self.pkg("zzzz-libx-2.0-x86_64", "libx", "2.0", {"lib/x": "new"})
        root = self.pkg("cccc-root-1.0-x86_64", "root", "1.0", {"bin/root": "r"},
                        control={"depends": "libx\n"})
        proc, data, _ = self.plan([], [str(root)], [str(root), str(old), str(new)])
        self.assertEqual(proc.stderr, "")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(new), selected)
        self.assertNotIn(str(old), selected)

    def test_nps004_resuelve_proveedor_por_capacidad_versionada(self):
        # El proveedor no tiene el nombre de la capacidad: solo la aporta
        # mediante Provides (>= 2.0), y la versión más alta elegida por
        # nombre no la aporta; el planificador debe buscar por capacidad en
        # todos los candidatos y cambiar la elección.
        root = self.pkg("root-1.0-x86_64", "root", "1.0", {"bin/root": "r"},
                        control={"depends": "virt (>= 2.0)\n"})
        prov_new = self.pkg("prov-2.0-x86_64", "prov", "2.0",
                            {"bin/prov": "new"})
        prov_old = self.pkg("prov-1.0-x86_64", "prov", "1.0",
                            {"bin/prov": "old"},
                            control={"provides": "virt (= 3.0)\n"})
        proc, data, _ = self.plan(
            [], [str(root)], [str(root), str(prov_new), str(prov_old)])
        self.assertEqual(proc.stderr, "")
        self.assertTrue(data["converged"])
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(prov_old), selected)
        self.assertNotIn(str(prov_new), selected)

    def test_nps001_provee_sin_version_no_satisface_restriccion_en_closure(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0", {"bin/root": "r"},
                        control={"depends": "virt (>= 2.0)\n"})
        prov = self.pkg("prov-1.0-x86_64", "prov", "1.0",
                        {"bin/prov": "p"},
                        control={"provides": "virt\n"})
        proc, data, _ = self.plan(
            [], [str(root)], [str(root), str(prov)], expect_ok=False)
        self.assertIn("dependencia:", proc.stderr)
        self.assertIn("virt", proc.stderr)

    def test_nps005_presupuesto_agotado_falla_explicito(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0", {"bin/root": "r"},
                        control={"depends": "foo (= 1.0)\n"})
        foo_new = self.pkg("foo-2.0-x86_64", "foo", "2.0", {"lib/foo": "new"})
        foo_old = self.pkg("foo-1.0-x86_64", "foo", "1.0", {"lib/foo": "old"})
        proc, data, _ = self.plan(
            [], [str(root)], [str(root), str(foo_new), str(foo_old)],
            max_rounds=1, expect_ok=False)
        self.assertIn("no convergió tras 1 iteraciones", proc.stderr)
        self.assertIn("presupuesto agotado", proc.stderr)
        self.assertFalse(data["converged"])
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(foo_old), selected)
        # Con presupuesto suficiente converge y no hay error.
        proc2, data2, _ = self.plan(
            [], [str(root)], [str(root), str(foo_new), str(foo_old)])
        self.assertEqual(proc2.stderr, "")
        self.assertTrue(data2["converged"])

    def test_nps013_ciclo_runtime_valido_se_informa_no_es_error(self):
        a = self.pkg("a-1.0-x86_64", "a", "1.0", {"bin/a": "a"},
                     control={"depends": "b\n"})
        b = self.pkg("b-1.0-x86_64", "b", "1.0", {"bin/b": "b"},
                     control={"depends": "a\n"})
        proc, data, _ = self.plan(
            [], [str(a)], [str(a), str(b)])
        self.assertEqual(proc.stderr, "")
        self.assertTrue(data["converged"])
        self.assertTrue(data["runtime_cycles"])

    def test_nps015_preserva_referencia_inmutable_historica(self):
        old = self.pkg("old-libsodium-1.0.22-aarch64", "libsodium", "1.0.22",
                       {"lib/libsodium.so": "old"}, arch="aarch64")
        new = self.pkg("new-libsodium-1.0.23-aarch64", "libsodium", "1.0.23",
                       {"lib/libsodium.so": "new"}, arch="aarch64")
        app = self.pkg("app-vim-9.1-aarch64", "vim", "9.1",
                       {"bin/vim": "vim"}, arch="aarch64",
                       control={"depends": "libsodium (>= 1.0.18)\n"})
        (app / "nix-support" / "termux-deps").write_text(str(old) + "\n")
        proc, data, _ = self.plan(
            [], [str(app)], [str(app), str(old), str(new)])
        self.assertEqual(proc.stderr, "")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(new), selected)
        self.assertNotIn(str(old), selected)
        refs = data["logicalReferences"]["vim"]
        self.assertEqual(refs["embeddedInputDrvs"], [str(old)])
        self.assertEqual(refs["selectedProviderDrvs"]["libsodium"],
                         [str(new)])
        self.assertEqual(refs["historicalInputDrvs"], [str(old)])
        self.assertIn(str(old), refs["effectiveRuntimeClosure"])
        self.assertIn(str(new), refs["effectiveRuntimeClosure"])
        self.assertEqual(data["preservedReferences"], [str(old)])

    def test_nps015_referencia_embebida_ausente_falla_cerrado(self):
        app = self.pkg("app-vim-9.1-aarch64", "vim", "9.1",
                       {"bin/vim": "vim"}, arch="aarch64")
        missing = str(self.store / "missing-libsodium-0.9-aarch64")
        (app / "nix-support" / "termux-deps").write_text(missing + "\n")
        proc, data, _ = self.plan(
            [], [str(app)], [str(app)], expect_ok=False)
        self.assertIn("referencia lógica histórica ausente", proc.stderr)
        self.assertNotEqual(data.get("resolution_status"), "solution")
        self.assertIn(missing, data.get("logicalReferences", {}).get(
            "vim", {}).get("historicalInputDrvs", []))

    def test_nps009_dependencia_de_build_no_participa_en_planificacion(self):
        a = self.pkg("a-1.0-x86_64", "a", "1.0", {"bin/a": "a"},
                     control={"build-depends": "ghost\n"})
        proc, data, _ = self.plan([], [str(a)], [str(a)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["add"], [])

    def test_nps016_cambio_coordinado_de_proveedor_y_version(self):
        # root1 acepta cualquier proveedor de virt; root2 exige lib=1.0.
        # aprov (proveedor de virt) exige lib=2.0 y bprov exige lib=1.0:
        # el greedy oscila entre versiones; la búsqueda acotada debe cambiar
        # coordinadamente proveedor y versión para encontrar la solución.
        root1 = self.pkg("r1-root1-1.0-x86_64", "root1", "1.0",
                         {"bin/root1": "r1"},
                         control={"depends": "virt\n"})
        root2 = self.pkg("r2-root2-1.0-x86_64", "root2", "1.0",
                         {"bin/root2": "r2"},
                         control={"depends": "lib (= 1.0)\n"})
        aprov = self.pkg("a-aprov-1.0-x86_64", "aprov", "1.0",
                         {"bin/aprov": "a"},
                         control={"provides": "virt\n",
                                  "depends": "lib (= 2.0)\n"})
        bprov = self.pkg("b-bprov-1.0-x86_64", "bprov", "1.0",
                         {"bin/bprov": "b"},
                         control={"provides": "virt\n",
                                  "depends": "lib (= 1.0)\n"})
        lib1 = self.pkg("l-lib-1.0-x86_64", "lib", "1.0",
                        {"lib/lib.so": "1"})
        lib2 = self.pkg("m-lib-2.0-x86_64", "lib", "2.0",
                        {"lib/lib.so": "2"})
        proc, data, _ = self.plan(
            [], [str(root1), str(root2)],
            [str(root1), str(root2), str(aprov), str(bprov),
             str(lib1), str(lib2)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["resolution_status"], "solution")
        self.assertEqual(data["search"]["method"], "bounded-backtracking")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(root1), selected)
        self.assertIn(str(root2), selected)
        self.assertIn(str(bprov), selected)
        self.assertIn(str(lib1), selected)
        self.assertNotIn(str(aprov), selected)
        self.assertNotIn(str(lib2), selected)

    def test_nps016_proveedor_en_conflicto_se_reconsidera(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0",
                        {"bin/root": "r"},
                        control={"depends": "virt\n"})
        badprov = self.pkg("a-badprov-1.0-x86_64", "badprov", "1.0",
                           {"bin/badprov": "b"},
                           control={"provides": "virt\n",
                                    "conflicts": "root\n"})
        goodprov = self.pkg("b-goodprov-1.0-x86_64", "goodprov", "1.0",
                            {"bin/goodprov": "g"},
                            control={"provides": "virt\n"})
        proc, data, _ = self.plan(
            [], [str(root)],
            [str(root), str(badprov), str(goodprov)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["resolution_status"], "solution")
        self.assertEqual(data["search"]["method"], "bounded-backtracking")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(goodprov), selected)
        self.assertNotIn(str(badprov), selected)

    def test_nps016_alternativa_ciclo_runtime_y_conflicto(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0",
                        {"bin/root": "r"},
                        control={"depends": "virt | fallback\n"})
        badprov = self.pkg("a-badprov-1.0-x86_64", "badprov", "1.0",
                           {"bin/badprov": "b"},
                           control={"provides": "virt\n",
                                    "conflicts": "root\n"})
        cycprov = self.pkg("b-cycprov-1.0-x86_64", "cycprov", "1.0",
                           {"bin/cycprov": "c"},
                           control={"provides": "virt\n",
                                    "depends": "root\n"})
        fallback = self.pkg(
            "c-fallback-1.0-x86_64", "fallback", "1.0",
            {"bin/fallback": "f"},
            url="https://packages-cf.termux.dev/apt/termux-x11/fallback.deb")
        proc, data, _ = self.plan(
            [], [str(root)],
            [str(root), str(badprov), str(cycprov), str(fallback)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(data["resolution_status"], "solution")
        selected = {x["path"] for x in data["selected"]}
        self.assertIn(str(cycprov), selected)
        self.assertNotIn(str(badprov), selected)
        self.assertTrue(data["runtime_cycles"])

    def test_nps016_insatisfacible_por_versiones_exactas_en_conflicto(self):
        root1 = self.pkg("root1-1.0-x86_64", "root1", "1.0",
                         {"bin/root1": "r1"},
                         control={"depends": "lib (= 1.0)\n"})
        root2 = self.pkg("root2-1.0-x86_64", "root2", "1.0",
                         {"bin/root2": "r2"},
                         control={"depends": "lib (= 2.0)\n"})
        lib1 = self.pkg("lib-1.0-x86_64", "lib", "1.0",
                        {"lib/lib.so": "1"})
        lib2 = self.pkg("lib-2.0-x86_64", "lib", "2.0",
                        {"lib/lib.so": "2"})
        proc, data, _ = self.plan(
            [], [str(root1), str(root2)],
            [str(root1), str(root2), str(lib1), str(lib2)],
            expect_ok=False)
        self.assertEqual(data["resolution_status"], "unsatisfiable")
        self.assertIn("dependencia", proc.stderr)

    def test_nps016_presupuesto_busqueda_agotado_es_incompleto(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0",
                        {"bin/root": "r"},
                        control={"depends": "virt\n"})
        badprov = self.pkg("a-badprov-1.0-x86_64", "badprov", "1.0",
                           {"bin/badprov": "b"},
                           control={"provides": "virt\n",
                                    "conflicts": "root\n"})
        goodprov = self.pkg("b-goodprov-1.0-x86_64", "goodprov", "1.0",
                            {"bin/goodprov": "g"},
                            control={"provides": "virt\n"})
        proc, data, _ = self.plan(
            [], [str(root)],
            [str(root), str(badprov), str(goodprov)],
            max_search_states=1, expect_ok=False)
        self.assertEqual(data["resolution_status"], "incomplete")
        self.assertTrue(data["search"]["exhausted"])
        self.assertIn("presupuesto de búsqueda acotada agotado", proc.stderr)
        self.assertIn("búsqueda incompleta", proc.stderr)
        self.assertIn("no demuestra", proc.stderr)

    def test_nps016_determinismo_repetido_y_camino_greedy(self):
        root = self.pkg("root-1.0-x86_64", "root", "1.0",
                        {"bin/root": "r"},
                        control={"depends": "virt\n"})
        badprov = self.pkg("a-badprov-1.0-x86_64", "badprov", "1.0",
                           {"bin/badprov": "b"},
                           control={"provides": "virt\n",
                                    "conflicts": "root\n"})
        goodprov = self.pkg("b-goodprov-1.0-x86_64", "goodprov", "1.0",
                            {"bin/goodprov": "g"},
                            control={"provides": "virt\n"})
        proc1, data1, _ = self.plan(
            [], [str(root)], [str(root), str(badprov), str(goodprov)])
        proc2, data2, _ = self.plan(
            [], [str(root)], [str(root), str(badprov), str(goodprov)])
        self.assertEqual(proc1.stderr, proc2.stderr)
        self.assertEqual(json.dumps(data1, sort_keys=True),
                         json.dumps(data2, sort_keys=True))
        # Un paquete ordinario sin conflictos conserva el camino greedy.
        simple = self.pkg("simple-1.0-x86_64", "simple", "1.0",
                          {"bin/simple": "s"})
        proc3, data3, _ = self.plan([], [str(simple)], [str(simple)])
        self.assertEqual(proc3.stderr, "")
        self.assertEqual(data3["resolution_status"], "solution")
        self.assertEqual(data3["search"]["method"], "greedy")
        self.assertEqual(data3["search"]["visited_states"], 1)


if __name__ == "__main__":
    unittest.main()


class ClosureQueryCacheTests(unittest.TestCase):
    """PERF-001: cierre incremental/cacheado sin aceptar caché incompleta."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.store = self.base / "store"
        self.store.mkdir()
        self.conf = self.base / "conf"
        self.conf.mkdir()
        self.catalog = self.conf / "catalog.tsv"
        self.catalog.write_text("hello\t1.0\t/old\n")
        self.cache = self.base / "cache"
        self.log = self.base / "queries.log"
        self.graph = self.base / "graph.json"
        self.stats = self.base / "stats.json"
        self.out = self.base / "closure.txt"
        self.fake = self.base / "nix-store"
        self.fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "paths = [a for a in sys.argv[1:] if a.startswith('/')]\n"
            "with open(os.environ['FAKE_LOG'], 'a') as fh:\n"
            "    fh.write(json.dumps(paths) + '\\n')\n"
            "if os.environ.get('FAKE_FAIL') == '1':\n"
            "    sys.exit(1)\n"
            "closure = json.loads(Path(os.environ['FAKE_GRAPH']).read_text())\n"
            "out = []\n"
            "seen = set()\n"
            "def visit(p):\n"
            "    if p in seen:\n"
            "        return\n"
            "    seen.add(p)\n"
            "    out.append(p)\n"
            "    for dep in closure.get(p, []):\n"
            "        visit(dep)\n"
            "for p in paths:\n"
            "    visit(p)\n"
            "print('\\n'.join(out))\n")
        self.fake.chmod(0o755)
        self.env = {**os.environ, "FAKE_LOG": str(self.log),
                     "FAKE_GRAPH": str(self.graph)}

    def pkg(self, name, files=None):
        path = self.store / name
        (path / "nix-support").mkdir(parents=True, exist_ok=True)
        (path / "nix-support" / "termux-meta").write_text(
            f"pkg={name.split('-', 1)[-1]}\nversion=1.0\narch=x86_64\n")
        for rel, body in (files or {"bin/tool": name}).items():
            f = path / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body)
        return path

    def write_snapshot(self, path, roots):
        path.write_text("".join(
            "%s\t1.0\t%s\t1\n" % (Path(p).name, p) for p in roots))

    def run_closure(self, prev, cur, graph, *, expect_ok=True, env_extra=None):
        self.graph.write_text(json.dumps(graph))
        prev_file = self.base / "prev.snap"
        cur_file = self.base / "cur.snap"
        self.write_snapshot(prev_file, prev)
        self.write_snapshot(cur_file, cur)
        if self.stats.exists():
            self.stats.unlink()
        env = {**self.env, **(env_extra or {})}
        proc = subprocess.run(
            [sys.executable, str(PLAN), "closure",
             "--prev-snapshot", str(prev_file),
             "--cur-snapshot", str(cur_file),
             "--out", str(self.out),
             "--cache-dir", str(self.cache),
             "--nix-store", str(self.fake),
             "--store", str(self.store),
             "--catalog", str(self.catalog),
             "--conf-dir", str(self.conf),
             "--nix-state-dir", str(self.base / "nix-state"),
             "--stats-file", str(self.stats)],
            capture_output=True, text=True, env=env)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        else:
            self.assertNotEqual(proc.returncode, 0)
        stats = (json.loads(self.stats.read_text())
                 if self.stats.exists() else {})
        paths = (self.out.read_text().splitlines()
                 if self.out.exists() else [])
        return proc, stats, paths

    def queries(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()
                if line.strip()]

    def clear_log(self):
        if self.log.exists():
            self.log.unlink()

    def test_cache_full_then_exact_repeat_is_hit_without_query(self):
        a = self.pkg("a-app-1.0-x86_64")
        b = self.pkg("b-lib-1.0-x86_64")
        d = self.pkg("d-dep-1.0-x86_64")
        e = self.pkg("e-dep-1.0-x86_64")
        graph = {str(a): [str(d)], str(b): [str(e)], str(d): [], str(e): []}
        proc, stats, paths = self.run_closure([], [a, b], graph)
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(stats["roots_submitted"], 2)
        self.assertEqual(stats["query_invocations"], 1)
        self.assertEqual(set(paths),
                         {str(a), str(b), str(d), str(e)})
        self.clear_log()
        proc2, stats2, paths2 = self.run_closure([], [a, b], graph)
        self.assertEqual(stats2["mode"], "cache")
        self.assertTrue(stats2["cache_hit"])
        self.assertEqual(stats2["query_invocations"], 0)
        self.assertEqual(self.queries(), [])
        self.assertEqual(paths2, paths)

    def test_incremental_pure_add_queries_only_new_root(self):
        a = self.pkg("a-app-1.0-x86_64")
        b = self.pkg("b-lib-1.0-x86_64")
        c = self.pkg("c-new-1.0-x86_64")
        cdep = self.pkg("cdep-1.0-x86_64")
        graph = {str(a): [], str(b): [], str(c): [str(cdep)],
                 str(cdep): []}
        self.run_closure([], [a, b], graph)
        self.clear_log()
        proc, stats, paths = self.run_closure([a, b], [a, b, c], graph)
        self.assertEqual(stats["mode"], "incremental-add")
        self.assertEqual(stats["roots_submitted"], 1)
        self.assertEqual(stats["query_invocations"], 1)
        self.assertEqual(self.queries(), [[str(c)]])
        self.assertEqual(set(paths),
                         {str(a), str(b), str(c), str(cdep)})

    def test_removal_and_replacement_fall_back_to_full(self):
        a = self.pkg("a-app-1.0-x86_64")
        b = self.pkg("b-lib-1.0-x86_64")
        d = self.pkg("d-olddep-1.0-x86_64")
        e = self.pkg("e-newdep-1.0-x86_64")
        graph = {str(a): [str(d)], str(b): [str(e)], str(d): [],
                 str(e): []}
        self.run_closure([], [a, b], graph)
        self.clear_log()
        proc, stats, paths = self.run_closure([a, b], [a], graph)
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(stats["roots_submitted"], 1)
        self.assertEqual(self.queries(), [[str(a)]])
        self.assertEqual(set(paths), {str(a), str(d)})
        self.clear_log()
        proc2, stats2, paths2 = self.run_closure([a], [e], graph)
        self.assertEqual(stats2["mode"], "full")
        self.assertEqual(self.queries(), [[str(e)]])
        self.assertEqual(set(paths2), {str(e)})

    def test_catalog_change_invalidates_cache(self):
        a = self.pkg("a-app-1.0-x86_64")
        graph = {str(a): []}
        self.run_closure([], [a], graph)
        self.clear_log()
        self.catalog.write_text("hello\t2.0\t/old\n")
        proc, stats, paths = self.run_closure([], [a], graph)
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(stats["roots_submitted"], 1)
        self.assertEqual(self.queries(), [[str(a)]])

    def test_corrupt_or_incomplete_cache_falls_back_to_full(self):
        a = self.pkg("a-app-1.0-x86_64")
        d = self.pkg("d-dep-1.0-x86_64")
        graph = {str(a): [str(d)], str(d): []}
        self.run_closure([], [a], graph)
        cache_file = next(self.cache.glob("closure-*.json"))
        cache_file.write_text("{truncado")
        self.clear_log()
        proc, stats, paths = self.run_closure([], [a], graph)
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(self.queries(), [[str(a)]])
        self.assertEqual(set(paths), {str(a), str(d)})
        # Caché válida pero con una ruta del cierre ya inexistente: se invalida.
        cache_file = next(self.cache.glob("closure-*.json"))
        import shutil as _shutil
        _shutil.rmtree(d)
        graph2 = {str(a): []}
        self.clear_log()
        proc2, stats2, paths2 = self.run_closure([], [a], graph2)
        self.assertEqual(stats2["mode"], "full")
        self.assertEqual(self.queries(), [[str(a)]])
        self.assertEqual(paths2, [str(a)])

    def test_query_failure_is_not_cached_and_propagates(self):
        a = self.pkg("a-app-1.0-x86_64")
        graph = {str(a): []}
        proc, stats, paths = self.run_closure(
            [], [a], graph, expect_ok=False, env_extra={"FAKE_FAIL": "1"})
        self.assertFalse(stats.get("ok"))
        self.assertFalse(list(self.cache.glob("closure-*.json")))
        self.clear_log()
        proc2, stats2, paths2 = self.run_closure([], [a], graph)
        self.assertTrue(stats2["ok"])
        self.assertEqual(stats2["mode"], "full")
        self.assertEqual(paths2, [str(a)])

    def test_unreadable_catalog_disables_closure_cache(self):
        if os.geteuid() == 0:
            self.skipTest("chmod 0 no bloquea lecturas de root")
        a = self.pkg("a-app-1.0-x86_64")
        graph = {str(a): []}
        self.run_closure([], [a], graph)
        cache_files = list(self.cache.glob("closure-*.json"))
        self.assertEqual(len(cache_files), 1)
        self.catalog.chmod(0)
        try:
            self.clear_log()
            proc, stats, paths = self.run_closure([], [a], graph)
        finally:
            self.catalog.chmod(0o644)
        # La inspección del catálogo falló: no se acepta la caché existente
        # como evidencia válida y se consulta el cierre completo.
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(self.queries(), [[str(a)]])
        self.assertEqual(paths, [str(a)])
        # Tampoco se escribe una caché nueva con la huella 'unreadable'.
        for f in self.cache.glob("closure-*.json"):
            f.unlink()
        self.catalog.chmod(0)
        try:
            proc2, stats2, paths2 = self.run_closure([], [a], graph)
        finally:
            self.catalog.chmod(0o644)
        self.assertEqual(stats2["mode"], "full")
        self.assertEqual(paths2, [str(a)])
        self.assertEqual(list(self.cache.glob("closure-*.json")), [])

    def test_bounded_command_arguments_chunk_large_root_sets(self):
        roots = [self.pkg("%04d-pkg-1.0-x86_64" % i) for i in range(520)]
        graph = {str(p): [] for p in roots}
        proc, stats, paths = self.run_closure([], roots, graph)
        self.assertEqual(stats["mode"], "full")
        self.assertEqual(stats["roots_submitted"], 520)
        self.assertEqual(len(paths), 520)
        calls = self.queries()
        self.assertGreaterEqual(len(calls), 2)
        for call in calls:
            self.assertLessEqual(len(call), 512)
        self.assertEqual([p for call in calls for p in call],
                         [str(p) for p in roots])


class ClosureInputRobustnessTests(unittest.TestCase):
    """TN-002/TN-004: manifest/snapshot ilegibles o malformados fallan
    controladamente y nunca se sustituyen por un perfil vacío."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.store = self.base / "store"
        self.store.mkdir()
        self.catalog = self.base / "catalog.tsv"
        self.catalog.write_text("")
        self.out = self.base / "out"
        self.pkg = self.store / ("a" * 32 + "-termux-demo-1.0-x86_64")
        (self.pkg / "bin").mkdir(parents=True)
        (self.pkg / "bin" / "demo").write_text("#!/bin/sh\n")
        (self.pkg / "nix-support").mkdir()
        (self.pkg / "nix-support" / "termux-meta").write_text(
            "pkg=demo\nversion=1.0\narch=x86_64\n")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(PLAN), *map(str, args)],
            capture_output=True, text=True, check=False)

    def test_snapshot_rejects_malformed_and_structurally_invalid_manifest(self):
        cases = {
            "malformed": "{truncado",
            "top-level-list": "[]",
            "missing-elements": "{}",
            "elements-list": '{"elements": []}',
            "element-not-object": '{"elements": {"demo": "x"}}',
            "storePaths-string": (
                '{"elements": {"demo": {"storePaths": "no-lista"}}}'),
            "storePath-type": (
                '{"elements": {"demo": {"storePaths": [123]}}}'),
            "duplicate-key": (
                '{"version": 3, "elements": {}, "elements": {}}'),
            "nan": '{"version": 3, "elements": {}, "x": NaN}',
            "version": '{"version": 2, "elements": {}}',
            "version-bool": '{"version": true, "elements": {}}',
            "missing-store-path": (
                '{"version": 3, "elements": {"demo": {"storePaths": '
                '["/no/existe"]}}}'),
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                manifest = self.base / f"{label}.json"
                manifest.write_text(body, encoding="utf-8")
                out = self.base / f"out-{label}.txt"
                r = self.run_cli("snapshot", "--manifest", manifest,
                                  "--out", out)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(out.exists())
        # JSON válido con la estructura esperada sí se acepta.
        good = self.base / "good.json"
        good.write_text(json.dumps({"version": 3, "elements": {
            "demo": {"active": True, "storePaths": [str(self.pkg)]}}}))
        r = self.run_cli("snapshot", "--manifest", good, "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str(self.pkg), self.out.read_text())

    def test_snapshot_unreadable_manifest_rejected(self):
        manifest = self.base / "unreadable.json"
        manifest.write_text("{}")
        manifest.chmod(0)
        try:
            r = self.run_cli("snapshot", "--manifest", manifest,
                              "--out", self.out)
        finally:
            manifest.chmod(0o644)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("no se pudo leer", r.stderr)
        self.assertFalse(self.out.exists())

    def test_plan_and_verify_reject_missing_or_malformed_snapshots(self):
        req = self.base / "req.txt"
        clo = self.base / "clo.txt"
        req.write_text("")
        clo.write_text("")
        for label, content, expected in (
                ("missing", None, "no existe"),
                ("malformed", "linea\tincompleta\n", "formato inválido"),
                ("unreadable", "ok\t1\t/x\n", "no se pudo leer")):
            with self.subTest(label=label):
                snap = self.base / f"snap-{label}.tsv"
                if content is not None:
                    snap.write_text(content)
                if label == "unreadable":
                    snap.chmod(0)
                try:
                    r = self.run_cli(
                        "plan", "--prefix", self.base / "prefix",
                        "--store", self.store, "--catalog", self.catalog,
                        "--base", snap, "--requested-file", req,
                        "--closure-file", clo, "--out", self.out)
                finally:
                    if label == "unreadable":
                        snap.chmod(0o644)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn(expected, r.stderr)

    def test_unreadable_metadata_or_generation_dir_fails_plan(self):
        base = self.base / "base.tsv"
        req = self.base / "req.txt"
        clo = self.base / "clo.txt"
        base.write_text(f"demo\t1.0\t{self.pkg}\n")
        req.write_text(f"{self.pkg}\n")
        clo.write_text(f"{self.pkg}\n")
        if os.geteuid() != 0:
            secret_dir = self.pkg / "bin"
            secret_dir.chmod(0)
            try:
                r = self.run_cli(
                    "plan", "--prefix", self.base / "prefix",
                    "--store", self.store, "--catalog", self.catalog,
                    "--base", base, "--requested-file", req,
                    "--closure-file", clo, "--out", self.out)
            finally:
                secret_dir.chmod(0o755)
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("no se pudo recorrer", r.stderr)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)

        good_dir = self.base / "goodgen"
        good_dir.mkdir()
        secret_dir = good_dir / "private"
        secret_dir.mkdir()
        (good_dir / "bin").mkdir()
        (good_dir / "bin" / "tool").write_text("x")
        secret_dir.chmod(0)
        candidates = self.base / "candidates.txt"
        candidates.write_text(f"{good_dir}\n")
        prev = self.base / "prev.tsv"
        prev.write_text("")
        try:
            r = self.run_cli(
                "verify", "--prefix", self.base / "prefix",
                "--store", self.store, "--catalog", self.catalog,
                "--prev", prev, "--candidates-file", candidates)
        finally:
            secret_dir.chmod(0o755)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("no se pudo recorrer", r.stderr)

        meta = self.pkg / "nix-support" / "termux-meta"
        meta.chmod(0)
        try:
            r = self.run_cli(
                "plan", "--prefix", self.base / "prefix",
                "--store", self.store, "--catalog", self.catalog,
                "--base", base, "--requested-file", req,
                "--closure-file", clo, "--out", self.out)
        finally:
            meta.chmod(0o644)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no se pudo leer metadata", r.stderr)
