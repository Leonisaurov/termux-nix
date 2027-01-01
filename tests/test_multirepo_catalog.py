#!/usr/bin/env python3
"""Tests del catálogo multirrepositorio M21 (identidad, colisiones, política)."""
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "multirepo-catalog.py"
CONFIG = ROOT / "sources" / "repos.json"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mc = _load("multirepo_catalog", "multirepo-catalog.py")
rs = _load("repo_sources", "repo-sources.py")
CFG_DOC = rs.load_config(CONFIG)


def deb_pkg(name, version, *, arch="x86_64", depends="", provides="",
            conflicts="", replaces="", breaks="", recommends=""):
    sha = hashlib.sha256(f"{name}:{version}:{arch}".encode()).hexdigest()
    filename = f"pool/main/{name[0]}/{name}/{name}_{version}_{arch}.deb"
    lines = [
        f"Package: {name}",
        f"Version: {version}",
        f"Architecture: {arch}",
        f"Filename: {filename}",
        f"SHA256: {sha}",
        "Description: fixture test package",
        "Homepage: https://example.test/pkg",
    ]
    for key, value in (("Pre-Depends", ""), ("Depends", depends),
                       ("Provides", provides), ("Recommends", recommends),
                       ("Conflicts", conflicts), ("Breaks", breaks),
                       ("Replaces", replaces)):
        if value:
            lines.append(f"{key}: {value}")
    return "\n".join(lines) + "\n"


MAIN_INDEX = "\n".join([
    deb_pkg("hello", "1.0-1",
            depends="libc, libfoo (>= 1.0), greeter (>= 1.0)",
            provides="greeter (= 1.0)", conflicts="oldhello"),
    deb_pkg("hello", "0.9-1"),
    deb_pkg("libfoo", "2.0-1"),
    deb_pkg("oldhello", "1.0-1"),
    deb_pkg("pulseaudio", "17.0-1"),
    deb_pkg("bash", "5.2-1"),
    deb_pkg("uses-provider", "1.0-1", depends="greeter (>= 1.0)"),
    deb_pkg("uses-system", "1.0-1", depends="sh, libc"),
    deb_pkg("needs-ghost", "1.0-1", depends="ghost"),
    deb_pkg("arm-only", "1.0-1", arch="aarch64"),
]) + "\n"

X11_INDEX = "\n".join([
    deb_pkg("hello", "9.0-1"),
    deb_pkg("libfoo", "2.5-1"),
    deb_pkg("xlib", "1.0-1"),
    deb_pkg("only-x11", "1.0-1"),
    deb_pkg("xapp", "1.0-1", depends="libfoo (>= 2.0), hello"),
    deb_pkg("x-version-violation", "1.0-1", depends="hello (= 0.5)"),
    deb_pkg("x-needs-root", "1.0-1", depends="rootpkg"),
    deb_pkg("x-alt", "1.0-1", depends="ghost | only-x11"),
    deb_pkg("x-conflict", "1.0-1", conflicts="hello (>= 1.0)"),
]) + "\n"

ROOT_INDEX = "\n".join([
    deb_pkg("rootpkg", "1.0-1", depends="hello"),
    deb_pkg("root-needs-xapp", "1.0-1", depends="xapp"),
    deb_pkg("cycle-a", "1.0-1", depends="cycle-b"),
    deb_pkg("cycle-b", "1.0-1", depends="cycle-a"),
]) + "\n"

GLIBC_INDEX = "\n".join([
    deb_pkg("glibc", "2.40-1"),
    deb_pkg("libfoo-glibc", "1.0-1"),
    deb_pkg("gself", "1.0-1", provides="virtual-g (= 3.0)"),
    deb_pkg("guser", "1.0-1", depends="virtual-g (>= 3.0)"),
    deb_pkg("gnix-tool", "1.0-1",
            depends="libfoo-glibc, bash, pulseaudio"),
    deb_pkg("gbad", "1.0-1", depends="rootpkg"),
]) + "\n"


def pacman_db(records: list[dict]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tf:
        for rec in records:
            lines = [
                "%NAME%", rec["name"], "",
                "%VERSION%", rec["version"], "",
                "%ARCH%", rec.get("arch", "x86_64"), "",
                "%FILENAME%", rec.get(
                    "filename",
                    f"{rec['name']}-{rec['version']}-{rec.get('arch', 'x86_64')}"
                    ".pkg.tar.xz"), "",
                "%SHA256SUM%", hashlib.sha256(
                    f"{rec['name']}:{rec['version']}".encode()).hexdigest(), "",
                "%DESC%", rec.get("desc", "fixture pacman"), "",
                "%URL%", rec.get("url", "https://example.test/pac"), "",
                "%CSIZE%", "1234", "",
                "%ISIZE%", "4321", "",
                "%LICENSE%", "MIT", "",
                "%PACKAGER%", "Fixture <fixture@example.test>", "",
                "%BUILDDATE%", "1700000000", "",
                "%PGPSIG%", "c2ln", "",
            ]
            for field, key in (("DEPENDS", "depends"), ("PROVIDES", "provides"),
                               ("CONFLICTS", "conflicts"),
                               ("REPLACES", "replaces"),
                               ("OPTDEPENDS", "optdepends")):
                vals = rec.get(key) or []
                if vals:
                    lines += [f"%{field}%", *vals, ""]
            data = ("\n".join(lines) + "\n").encode()
            info = tarfile.TarInfo(f"{rec['name']}-{rec['version']}/desc")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return out.getvalue()


PACMAN_RECORDS = [
    {
        "name": "hello", "version": "2.12.3-1", "arch": "x86_64",
        "depends": ["libiconv>=1.7"],
        "provides": ["hello-bin=2.12.3"],
        "conflicts": ["hello-old"],
        "replaces": ["hello-legacy"],
        "optdepends": ["bash: scripts"],
    },
    {"name": "libiconv", "version": "1.17-1", "arch": "x86_64"},
    {"name": "wrongarch", "version": "1.0-1", "arch": "aarch64"},
]


def write_source(sources_dir: Path, sid: str, arch: str,
                 index_bytes: bytes, *, verified: bool = True,
                 index_name: str | None = None) -> dict:
    src = CFG_DOC["sources"][sid]
    dest = sources_dir / sid / arch
    dest.mkdir(parents=True, exist_ok=True)
    if index_name is None:
        index_name = "Packages" if src["format"] == "debian" else src["db_name"] + ".db"
    (dest / index_name).write_bytes(index_bytes)
    meta = {
        "schema": 1,
        "source": sid,
        "arch": arch,
        "format": src["format"],
        "url": f"{src['base_url']}/fixture/{index_name}",
        "index_path": index_name,
        "index_sha256": hashlib.sha256(index_bytes).hexdigest(),
        "size": len(index_bytes),
        "distribution": src.get("distribution", ""),
        "component": src.get("component", ""),
        "abi": src["abi"],
        "priority": src["priority"],
        "trust": src["trust"],
        "stability": src["stability"],
        "key_file": src["key_file"],
        "key_fingerprint": src["key_fingerprint"],
        "verification": ("db-sig" if src["format"] == "pacman" else "inrelease"),
        "verified": verified,
        "snapshot": "",
    }
    if src["format"] == "pacman":
        meta["db_name"] = src["db_name"]
    del meta["snapshot"]
    meta["snapshot"] = rs.snapshot_id(meta)
    (dest / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def build_fixture(root: Path, arch: str = "x86_64") -> Path:
    sources = root / "fetch"
    write_source(sources, "termux-main", arch, MAIN_INDEX.encode())
    write_source(sources, "termux-x11", arch, X11_INDEX.encode())
    write_source(sources, "termux-root", arch, ROOT_INDEX.encode())
    write_source(sources, "termux-glibc", arch, GLIBC_INDEX.encode())
    write_source(sources, "termux-pacman-main", arch, pacman_db(PACMAN_RECORDS))
    return sources


ALL_FIXTURE_SOURCES = [
    "termux-main", "termux-x11", "termux-root", "termux-glibc",
    "termux-pacman-main",
]


class ConverterFixtureMixin:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sources = build_fixture(self.root)
        self.out = self.root / "catalog"
        self.summary = mc.build_catalog(
            CONFIG, self.sources, "x86_64", ALL_FIXTURE_SOURCES, self.out,
            include_disabled=True)
        self.catalog = json.loads((self.out / "catalog.json").read_text())
        self.report = json.loads((self.out / "report.json").read_text())
        self.manifests = {
            sid: json.loads(
                (self.out / "repos" / sid / "packages.json").read_text())
            for sid in ALL_FIXTURE_SOURCES
        }
        self.reports = {
            sid: json.loads(
                (self.out / "repos" / sid / "report.json").read_text())
            for sid in ALL_FIXTURE_SOURCES
        }


class NamespaceAndIdentityTests(ConverterFixtureMixin, unittest.TestCase):
    def test_resumen_y_conteos_por_repo(self):
        self.assertEqual(self.summary["summary"]["repos"], 5)
        self.assertEqual(self.summary["summary"]["packages"], 29)
        self.assertEqual(
            {sid: len(m) for sid, m in self.manifests.items()},
            {"termux-main": 8, "termux-x11": 9, "termux-root": 4,
             "termux-glibc": 6, "termux-pacman-main": 2})
        self.assertNotIn("packages", self.catalog)
        self.assertEqual(self.catalog["summary"]["packages"], 29)
        for sid in ALL_FIXTURE_SOURCES:
            self.assertIn(sid, self.catalog["repos"])
            self.assertEqual(self.catalog["repos"][sid]["repo"], sid)
            meta = json.loads(
                (self.sources / sid / "x86_64" / "meta.json").read_text())
            repo_doc = self.catalog["repos"][sid]
            self.assertEqual(repo_doc["snapshot"], meta["snapshot"])
            self.assertEqual(repo_doc["source"]["index_sha256"],
                             meta["index_sha256"])
            self.assertEqual(repo_doc["counts"]["selected"],
                             len(self.manifests[sid]))

    def test_colision_de_nombre_no_sobrescribe_entre_repos(self):
        main_hello = self.manifests["termux-main"]["hello"]
        x11_hello = self.manifests["termux-x11"]["hello"]
        pac_hello = self.manifests["termux-pacman-main"]["hello"]
        self.assertEqual(main_hello["version"], "1.0-1")
        self.assertEqual(x11_hello["version"], "9.0-1")
        self.assertEqual(pac_hello["version"], "2.12.3-1")
        self.assertEqual(main_hello["qualified"], "termux-main/hello")
        self.assertEqual(x11_hello["qualified"], "termux-x11/hello")
        self.assertEqual(pac_hello["qualified"], "termux-pacman-main/hello")
        self.assertEqual(len({main_hello["id"], x11_hello["id"],
                              pac_hello["id"]}), 3)
        self.assertEqual(main_hello["repo"], "termux-main")
        self.assertEqual(x11_hello["repo"], "termux-x11")
        self.assertEqual(pac_hello["repo"], "termux-pacman-main")
        # El agregado no fusiona paquetes; solo metadatos por repo.
        self.assertNotIn("hello", self.catalog)
        self.assertEqual(self.reports["termux-main"]["packages"]["hello"],
                         "1.0-1")
        self.assertEqual(self.reports["termux-x11"]["packages"]["hello"],
                         "9.0-1")

    def test_identidad_compuesta_determinista(self):
        entry = self.manifests["termux-main"]["hello"]
        meta = json.loads(
            (self.sources / "termux-main" / "x86_64" / "meta.json").read_text())
        identity = entry["identity"]
        self.assertEqual(identity, {
            "repo": "termux-main",
            "name": "hello",
            "arch": "x86_64",
            "package_arch": "x86_64",
            "version": "1.0-1",
            "provenance": meta["snapshot"],
            "artifact_sha256": entry["sha256"],
            "abi": "bionic",
        })
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        self.assertEqual(entry["id"],
                         hashlib.sha256(canonical.encode()).hexdigest())
        other = self.manifests["termux-x11"]["hello"]["identity"]
        self.assertEqual(other["repo"], "termux-x11")
        self.assertNotEqual(other["provenance"], identity["provenance"])
        self.assertNotEqual(other["version"], identity["version"])

    def test_duplicados_y_arquitectura_excluida_en_indice_debian(self):
        r = self.reports["termux-main"]
        self.assertIn({"name": "hello", "version": "0.9-1",
                       "reason": "versión menor o repetida"},
                      r["dropped_duplicates"])
        self.assertEqual(r["excluded_arch"],
                         [{"name": "arm-only", "version": "1.0-1",
                           "arch": "aarch64"}])
        self.assertEqual(r["unresolved"], ["arm-only (arch aarch64)"])
        self.assertNotIn("arm-only", self.manifests["termux-main"])


class ResolutionPolicyTests(ConverterFixtureMixin, unittest.TestCase):
    def test_prioridad_resuelve_colision_al_repo_de_mayor_prioridad(self):
        xapp = self.manifests["termux-x11"]["xapp"]
        self.assertEqual(xapp["depends_qualified"],
                         ["termux-main/libfoo", "termux-main/hello"])
        self.assertEqual(xapp["depends"], ["libfoo", "hello"])
        self.assertFalse(xapp["broken"])
        self.assertEqual(self.reports["termux-x11"]["cross_repo_depends"]
                         .get("termux-main"), 3)

    def test_dependencia_en_repo_propio_y_alternativas(self):
        alt = self.manifests["termux-x11"]["x-alt"]
        self.assertEqual(alt["depends_qualified"], ["termux-x11/only-x11"])
        self.assertFalse(alt["broken"])
        self.assertNotIn("ghost", self.reports["termux-x11"]["missing_alternatives"])
        rootpkg = self.manifests["termux-root"]["rootpkg"]
        self.assertEqual(rootpkg["depends_qualified"], ["termux-main/hello"])
        root_xapp = self.manifests["termux-root"]["root-needs-xapp"]
        self.assertEqual(root_xapp["depends_qualified"], ["termux-x11/xapp"])

    def test_restriccion_de_version_conserva_arista_marcada_broken(self):
        bad = self.manifests["termux-x11"]["x-version-violation"]
        self.assertTrue(bad["broken"])
        self.assertEqual(bad["depends_qualified"], ["termux-main/hello"])
        self.assertEqual(bad["broken_reasons"],
                         ["restricción de versión no satisfecha"])
        viols = self.reports["termux-x11"]["version_violations"]
        self.assertEqual(len(viols), 2)
        self.assertEqual([v["candidate_qualified"] for v in viols],
                         ["termux-main/hello", "termux-x11/hello"])
        self.assertTrue(all(v["package_qualified"] ==
                            "termux-x11/x-version-violation" for v in viols))

    def test_proveedor_virtual_y_version_del_provides(self):
        main = self.manifests["termux-main"]
        self.assertEqual(main["uses-provider"]["depends_qualified"],
                         ["termux-main/hello"])
        self.assertFalse(main["uses-provider"]["broken"])
        glibc = self.manifests["termux-glibc"]
        self.assertEqual(glibc["guser"]["depends_qualified"],
                         ["termux-glibc/gself"])
        self.assertFalse(glibc["guser"]["broken"])

    def test_virtuales_de_sistema_y_dependencia_ausente(self):
        main = self.manifests["termux-main"]
        self.assertFalse(main["uses-system"]["broken"])
        self.assertTrue(main["needs-ghost"]["broken"])
        self.assertEqual(main["needs-ghost"]["broken_reasons"],
                         ["dependencia ausente en repos permitidos"])
        r = self.reports["termux-main"]
        self.assertEqual(r["system_virtual"], ["libc", "sh"])
        self.assertEqual(r["missing_alternatives"], ["ghost"])
        self.assertIn("ghost", r["virtual"])
        reasons = {u["package"]: u["reason"] for u in r["unresolved_groups"]}
        self.assertEqual(reasons["uses-system"], "virtual de sistema")
        self.assertEqual(reasons["needs-ghost"],
                         "sin candidato en repos permitidos")

    def test_dependencia_fuera_de_repos_permitidos_se_deniega(self):
        x = self.manifests["termux-x11"]["x-needs-root"]
        self.assertTrue(x["broken"])
        self.assertEqual(x["broken_reasons"],
                         ["dependencia no permitida por política de fuentes"])
        self.assertEqual(x["depends_qualified"], [])
        denied = self.reports["termux-x11"]["cross_abi_denied"]
        self.assertEqual(len(denied), 1)
        self.assertEqual(denied[0]["dependency"], "rootpkg")
        self.assertEqual(denied[0]["present_in"], ["termux-root"])
        self.assertEqual(denied[0]["package_qualified"],
                         "termux-x11/x-needs-root")

    def test_glibc_permitlist_cruzada_y_denegacion_bionic(self):
        g = self.manifests["termux-glibc"]
        tool = g["gnix-tool"]
        self.assertTrue(tool["broken"])
        self.assertEqual(tool["depends_qualified"],
                         ["termux-glibc/libfoo-glibc", "termux-main/bash"])
        self.assertEqual(tool["broken_reasons"],
                         ["dependencia no permitida por política de fuentes"])
        self.assertEqual(g["gbad"]["broken_reasons"],
                         ["dependencia no permitida por política de fuentes"])
        denied = self.reports["termux-glibc"]["cross_abi_denied"]
        by_dep = {d["dependency"]: d for d in denied}
        self.assertEqual(set(by_dep), {"pulseaudio", "rootpkg"})
        self.assertEqual(by_dep["pulseaudio"]["present_in"], ["termux-main"])
        self.assertEqual(by_dep["pulseaudio"]["policy"], "allowlist")
        self.assertEqual(by_dep["pulseaudio"]["allowlist"],
                         ["bash", "resolv-conf"])
        self.assertEqual(self.reports["termux-glibc"]["cross_repo_depends"],
                         {"termux-main": 1})

    def test_conflictos_del_cierre_cualificados(self):
        main_conf = self.reports["termux-main"]["closure_conflicts"]
        self.assertEqual(len(main_conf), 1)
        self.assertEqual(main_conf[0]["package"], "hello")
        self.assertEqual(main_conf[0]["other"], "oldhello")
        self.assertEqual(main_conf[0]["other_qualified"],
                         "termux-main/oldhello")
        x_conf = self.reports["termux-x11"]["closure_conflicts"]
        self.assertIn("termux-main/hello",
                      {c["other_qualified"] for c in x_conf})
        self.assertIn("termux-x11/hello",
                      {c["other_qualified"] for c in x_conf})

    def test_ciclos_cualificados_en_agregado_y_reporte_de_repo(self):
        cycles = self.report["cycles"]
        self.assertTrue(cycles)
        flat = {node for cyc in cycles for node in cyc}
        self.assertIn("termux-root/cycle-a", flat)
        self.assertIn("termux-root/cycle-b", flat)
        self.assertTrue(self.reports["termux-root"]["cycles"])
        self.assertFalse(self.reports["termux-main"]["cycles"])


class PacmanAdapterIntegrationTests(ConverterFixtureMixin, unittest.TestCase):
    def test_pacman_provides_con_comparadores_alpm_reales(self):
        records = [
            {"name": "mesa-zink-dev", "version": "22.0.5-5", "arch": "any",
             "provides": ["mesa<22.3.3-2", "ndk-sysroot<25b-3"]},
            {"name": "consumer", "version": "1.0-1",
             "depends": ["mesa>=22.0"]},
        ]
        src = CFG_DOC["sources"]["termux-pacman-main"]
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            db.write_bytes(pacman_db(records))
            parsed = mc.parse_pacman_packages(
                db, src, "termux-pacman-main", "x86_64")
        providers = parsed["providers"]["mesa"]
        self.assertIn(("mesa-zink-dev", "22.3.3-2"), providers)

    def test_tnx_r01_or_pacman_se_consume_en_resolver_downstream(self):
        records = [
            {"name": "app", "version": "1.0-1",
             "depends": ["absent|good>=2.0"]},
            {"name": "good", "version": "2.1-1"},
        ]
        src = CFG_DOC["sources"]["termux-pacman-main"]
        sid = "termux-pacman-main"
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "main.db"
            db.write_bytes(pacman_db(records))
            parsed = mc.parse_pacman_packages(db, src, sid, "x86_64")
        self.assertEqual(
            [[a[0] for a in group]
             for group in parsed["packages"]["app"]["depends_groups"]],
            [["absent", "good"]])
        repo = {
            "id": sid, "arch": "x86_64", "format": "pacman",
            "abi": src["abi"], "priority": 50, "snapshot": "snap-r",
            "verified": True, "verification": "detached", "meta": {},
            "packages": parsed["packages"], "order": parsed["order"],
            "providers": parsed["providers"], "dropped": [],
            "excluded": [], "index_packages": parsed["index_packages"],
            "config": {"allowed_dependencies": [sid]},
        }
        config = {"sources": {sid: repo["config"]},
                  "system_virtual_dependencies": []}
        result = mc.Resolver(config, {sid: repo}).resolve_all()
        entry = result["manifests"][sid]["app"]
        self.assertFalse(entry["broken"])
        self.assertEqual(entry["depends_qualified"], [f"{sid}/good"])
        self.assertEqual(result["reports"][sid]["missing_alternatives"], [])

    def test_tnx_r01_import_selectivo_consume_grupo_or_pacman(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "pac-or", "version": "1.0-1",
                          "depends": ["ghost>=9.0|or-good>=1.0"]},
                         {"name": "or-good", "version": "1.1-1"},
                     ]))
        out = self.root / "or-import.json"
        summary = mc.selective_pacman_import(
            CONFIG, self.sources, "x86_64", ["termux-pacman-main"], out,
            catalog_dirs=[str(self.out)], include=["pac-or"],
            include_disabled=True)
        doc = json.loads(out.read_text())
        self.assertIn("termux-pacman-main/pac-or", doc["packages"])
        self.assertIn("termux-pacman-main/or-good", doc["packages"])
        self.assertEqual(
            summary["selected_packages"],
            ["termux-pacman-main/or-good", "termux-pacman-main/pac-or"])

    def test_repo_pacman_se_importa_sin_concatenar(self):
        manifest = self.manifests["termux-pacman-main"]
        hello = manifest["hello"]
        src = CFG_DOC["sources"]["termux-pacman-main"]
        self.assertEqual(hello["format"], "pacman")
        self.assertEqual(hello["abi"], src["abi"])
        self.assertEqual(hello["version"], "2.12.3-1")
        self.assertEqual(
            hello["url"],
            f"{src['base_url'].rstrip('/')}/x86_64/"
            "hello-2.12.3-1-x86_64.pkg.tar.xz")
        self.assertEqual(hello["depends_qualified"],
                         ["termux-pacman-main/libiconv"])
        self.assertEqual(hello["depends"], ["libiconv"])
        self.assertEqual(hello["provides"],
                         [{"name": "hello-bin", "op": "=", "version": "2.12.3"}])
        self.assertEqual(hello["conflicts"],
                         [{"name": "hello-old", "op": None, "version": None}])
        self.assertEqual(hello["replaces"],
                         [{"name": "hello-legacy", "op": None, "version": None}])
        self.assertEqual(hello["recommends"],
                         [{"name": "bash", "op": None, "version": None}])
        self.assertEqual(hello["license"], ["MIT"])
        self.assertEqual(hello["extra"]["packager"],
                         "Fixture <fixture@example.test>")
        r = self.reports["termux-pacman-main"]
        self.assertEqual(r["excluded_arch"],
                         [{"name": "wrongarch", "version": "1.0-1",
                           "arch": "aarch64"}])
        self.assertEqual(r["unresolved"], ["wrongarch (arch aarch64)"])

    def test_pacman_deshabilitado_requiere_include_disabled(self):
        with self.assertRaises(mc.CatalogError):
            mc.build_catalog(
                CONFIG, self.sources, "x86_64", ["termux-pacman-main"],
                self.root / "out2")


class SelectivePacmanImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sources = build_fixture(self.root)
        records = [
            {"name": "pac-only", "version": "1.0-1",
             "depends": ["hello>=9.5", "libiconv>=1.7"]},
            {"name": "pac-old", "version": "1.0-1",
             "depends": ["hello>=1.0", "libc"]},
            {"name": "pac-no-dep", "version": "1.0-1"},
            {"name": "pac-broken", "version": "1.0-1",
             "depends": ["ghostdep>=1.0"]},
            {"name": "hello", "version": "9.6-1",
             "depends": ["libiconv>=1.7"]},
            {"name": "libiconv", "version": "1.17-1"},
            {"name": "wrongarch", "version": "1.0-1", "arch": "aarch64"},
        ]
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db(records))
        self.apt_out = self.root / "apt-catalog"
        mc.build_catalog(
            CONFIG, self.sources, "x86_64",
            ["termux-main", "termux-x11", "termux-root", "termux-glibc"],
            self.apt_out)

    def run_import(self, **kwargs):
        out = self.root / "import.json"
        kwargs.setdefault("include_disabled", True)
        selected_sources = kwargs.pop(
            "sources", ["termux-pacman-main"])
        summary = mc.selective_pacman_import(
            CONFIG, self.sources, "x86_64", selected_sources, out,
            catalog_dirs=[str(self.apt_out)], **kwargs)
        return summary, json.loads(out.read_text())

    def test_importa_solo_seleccionados_sin_duplicar_repo(self):
        summary, doc = self.run_import(include=["pac-no-dep"])
        self.assertEqual(summary["selected_packages"],
                         ["termux-pacman-main/pac-no-dep"])
        self.assertEqual(list(doc["packages"]),
                         ["termux-pacman-main/pac-no-dep"])
        self.assertEqual(doc["counts"]["selected_packages"], 1)
        self.assertEqual(doc["counts"]["index_packages"], 7)
        self.assertLess(doc["counts"]["selected_packages"],
                        doc["counts"]["index_packages"])
        entry = doc["packages"]["termux-pacman-main/pac-no-dep"]
        self.assertEqual(entry["format"], "pacman")
        self.assertEqual(entry["snapshot"], doc["sources"]["termux-pacman-main"]["snapshot"])

    def test_cierre_y_version_no_satisfecha(self):
        _, doc = self.run_import(include=["pac-only"])
        self.assertEqual(sorted(doc["packages"]), [
            "termux-pacman-main/hello",
            "termux-pacman-main/libiconv",
            "termux-pacman-main/pac-only",
        ])
        entry = doc["packages"]["termux-pacman-main/pac-only"]
        kinds = [g["resolved"]["kind"] for g in entry["dependency_resolution"]]
        self.assertEqual(kinds, ["pacman", "pacman"])

    def test_reutiliza_catalogo_si_satisface_version(self):
        _, doc = self.run_import(include=["pac-old"])
        self.assertEqual(list(doc["packages"]),
                         ["termux-pacman-main/pac-old"])
        entry = doc["packages"]["termux-pacman-main/pac-old"]
        self.assertEqual(
            [g["resolved"] for g in entry["dependency_resolution"]],
            [{"kind": "catalog", "name": "hello",
              "qualified": "termux-main/hello"},
             {"kind": "system", "name": "libc"}])

    def test_select_missing_y_solapamiento(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(include=["hello"])
        self.assertIn("ya existe en el catálogo", str(ctx.exception))
        summary, doc = self.run_import(include=["hello"], allow_overlap=True)
        self.assertIn("termux-pacman-main/hello", summary["selected_packages"])
        self.assertIn("termux-pacman-main/libiconv", doc["packages"])
        # Con pac-broken presente, select-missing falla cerrado.
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(select_missing=True)
        self.assertIn("pac-broken", str(ctx.exception))
        # Sin el paquete roto, select-missing importa solo los ausentes y su
        # cierre; no duplica los nombres que el catálogo ya cubre.
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "pac-only", "version": "1.0-1",
                          "depends": ["hello>=9.5", "libiconv>=1.7"]},
                         {"name": "pac-no-dep", "version": "1.0-1"},
                         {"name": "hello", "version": "9.6-1",
                          "depends": ["libiconv>=1.7"]},
                         {"name": "libiconv", "version": "1.17-1"},
                         {"name": "wrongarch", "version": "1.0-1",
                          "arch": "aarch64"},
                     ]))
        summary, doc = self.run_import(select_missing=True)
        self.assertIn("termux-pacman-main/pac-no-dep", doc["packages"])
        self.assertIn("termux-pacman-main/pac-only", doc["packages"])
        self.assertIn("termux-pacman-main/hello", doc["packages"])
        self.assertIn("termux-pacman-main/libiconv", doc["packages"])
        self.assertNotIn("termux-pacman-main/wrongarch", doc["packages"])
        self.assertEqual(doc["counts"]["selected_packages"], 4)
        self.assertEqual(summary["seeds"], [
            "termux-pacman-main/libiconv",
            "termux-pacman-main/pac-no-dep",
            "termux-pacman-main/pac-only",
        ])

    def test_falla_cerrado_sin_dependencia(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(include=["pac-broken"])
        self.assertIn("dependencia no cubierta", str(ctx.exception))
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(include=["no-existe"])
        self.assertIn("inexistente", str(ctx.exception))
        with self.assertRaises(mc.CatalogError):
            self.run_import()

    def test_nps003_multiples_proveedores_no_descarta_candidato_sano_posterior(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "app", "version": "1.0-1",
                          "depends": ["virt>=1.0"]},
                         {"name": "a-badprov", "version": "1.0-1",
                          "provides": ["virt=2.0"],
                          "depends": ["ghost"]},
                         {"name": "b-goodprov", "version": "1.0-1",
                          "provides": ["virt=2.0"]},
                     ]))
        summary, doc = self.run_import(include=["app"])
        selected = summary["selected_packages"]
        self.assertIn("termux-pacman-main/app", selected)
        self.assertIn("termux-pacman-main/b-goodprov", selected)
        self.assertNotIn("termux-pacman-main/a-badprov", selected)
        entry = doc["packages"]["termux-pacman-main/app"]
        self.assertEqual(
            entry["dependency_resolution"][0]["resolved"],
            {"kind": "pacman", "name": "virt",
             "qualified": "termux-pacman-main/b-goodprov"})
        self.assertEqual(doc["resolution_status"], "solution")
        self.assertEqual(doc["search"]["method"], "bounded-backtracking")

    def test_nps016_cambio_coordinado_de_proveedor_por_conflicto(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "app", "version": "1.0-1",
                          "depends": ["virt"]},
                         {"name": "other", "version": "1.0-1"},
                         {"name": "a-badprov", "version": "1.0-1",
                          "provides": ["virt"], "conflicts": ["other"]},
                         {"name": "b-goodprov", "version": "1.0-1",
                          "provides": ["virt"]},
                     ]))
        summary, doc = self.run_import(include=["app", "other"])
        selected = summary["selected_packages"]
        self.assertIn("termux-pacman-main/b-goodprov", selected)
        self.assertIn("termux-pacman-main/other", selected)
        self.assertNotIn("termux-pacman-main/a-badprov", selected)

    def test_nps003_or_cruzado_repo_elige_alternativa_sana_posterior(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "libgood", "version": "1.0-1"},
                     ]))
        write_source(self.sources, "termux-pacman-x11", "x86_64",
                     pacman_db([
                         {"name": "xpacor", "version": "1.0-1",
                          "depends": ["virt | libgood>=1.0"]},
                         {"name": "xbad", "version": "1.0-1",
                          "provides": ["virt"], "depends": ["ghost"]},
                     ]))
        summary, doc = self.run_import(
            include=["xpacor"],
            sources=["termux-pacman-main", "termux-pacman-x11"])
        selected = summary["selected_packages"]
        self.assertIn("termux-pacman-x11/xpacor", selected)
        self.assertIn("termux-pacman-main/libgood", selected)
        self.assertNotIn("termux-pacman-x11/xbad", selected)

    def test_nps016_combinacion_insatisfacible_conflicto(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "a-conf", "version": "1.0-1",
                          "conflicts": ["b-seed"]},
                         {"name": "b-seed", "version": "1.0-1"},
                     ]))
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(include=["a-conf", "b-seed"])
        msg = str(ctx.exception)
        self.assertIn("conflicto en importación selectiva", msg)
        self.assertIn("sin combinación válida en el universo modelado", msg)

    def test_nps016_presupuesto_agotado_no_es_insatisfacibilidad(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "app", "version": "1.0-1",
                          "depends": ["virt"]},
                         {"name": "a-badprov", "version": "1.0-1",
                          "provides": ["virt"], "depends": ["ghost"]},
                         {"name": "b-goodprov", "version": "1.0-1",
                          "provides": ["virt"]},
                     ]))
        with self.assertRaises(mc.CatalogError) as ctx:
            self.run_import(include=["app"], max_search_states=1)
        msg = str(ctx.exception)
        self.assertIn("presupuesto de búsqueda agotado", msg)
        self.assertIn("búsqueda incompleta", msg)
        self.assertIn("no se puede concluir", msg)

    def test_nps016_determinismo_repetido(self):
        write_source(self.sources, "termux-pacman-main", "x86_64",
                     pacman_db([
                         {"name": "app", "version": "1.0-1",
                          "depends": ["virt"]},
                         {"name": "a-badprov", "version": "1.0-1",
                          "provides": ["virt"], "depends": ["ghost"]},
                         {"name": "b-goodprov", "version": "1.0-1",
                          "provides": ["virt"]},
                     ]))
        out = self.root / "det.json"
        s1 = mc.selective_pacman_import(
            CONFIG, self.sources, "x86_64", ["termux-pacman-main"], out,
            catalog_dirs=[str(self.apt_out)], include=["app"],
            include_disabled=True)
        first = out.read_bytes()
        s2 = mc.selective_pacman_import(
            CONFIG, self.sources, "x86_64", ["termux-pacman-main"], out,
            catalog_dirs=[str(self.apt_out)], include=["app"],
            include_disabled=True)
        self.assertEqual(first, out.read_bytes())
        self.assertEqual(json.dumps(s1, sort_keys=True),
                         json.dumps(s2, sort_keys=True))
        self.assertEqual(s1["selected_packages"],
                         ["termux-pacman-main/app",
                          "termux-pacman-main/b-goodprov"])

    def test_nps016_camino_ordinario_un_estado(self):
        summary, doc = self.run_import(include=["pac-no-dep"])
        self.assertEqual(doc["resolution_status"], "solution")
        self.assertEqual(doc["search"]["visited_states"], 1)
        self.assertFalse(doc["search"]["exhausted"])

    def test_cli_pacman_import(self):
        out = self.root / "cli-import.json"
        cmd = [
            sys.executable, str(SCRIPT), "--config", str(CONFIG),
            "pacman-import",
            "--sources-dir", str(self.sources), "--arch", "x86_64",
            "--source", "termux-pacman-main", "--include-disabled",
            "--from-catalog", str(self.apt_out),
            "--include", "pac-old", "--out", str(out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["selected_packages"],
                         ["termux-pacman-main/pac-old"])
        self.assertTrue(out.is_file())
        # sync=false sin --include-disabled falla cerrado.
        bad = [x for x in cmd if x != "--include-disabled"]
        proc = subprocess.run(bad, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sync=false", proc.stderr)


class GuardAndDeterminismTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sources = build_fixture(self.root)

    def test_salida_determinista_byte_a_byte(self):
        out1 = self.root / "one"
        out2 = self.root / "two"
        mc.build_catalog(CONFIG, self.sources, "x86_64", ALL_FIXTURE_SOURCES,
                         out1, include_disabled=True)
        mc.build_catalog(CONFIG, self.sources, "x86_64", ALL_FIXTURE_SOURCES,
                         out2, include_disabled=True)
        files1 = sorted(p.relative_to(out1) for p in out1.rglob("*.json"))
        files2 = sorted(p.relative_to(out2) for p in out2.rglob("*.json"))
        self.assertEqual(files1, files2)
        for rel in files1:
            self.assertEqual((out1 / rel).read_bytes(),
                             (out2 / rel).read_bytes(), msg=str(rel))

    def test_convert_recipe_v4_requiere_manifest_y_anota_identidad(self):
        manifest = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
        tc = json.loads(manifest.read_text())
        out_bad = self.root / "bad-v4"
        with self.assertRaises(mc.CatalogError):
            mc.build_catalog(
                CONFIG, self.sources, "x86_64", ALL_FIXTURE_SOURCES,
                out_bad, include_disabled=True, recipe_version=4)
        out = self.root / "catalog-v4"
        mc.build_catalog(
            CONFIG, self.sources, "x86_64", ALL_FIXTURE_SOURCES, out,
            include_disabled=True, recipe_version=4,
            toolchain_manifest=manifest)
        self.assertEqual(
            json.loads((out / "recipe-v4-toolchain.json").read_text()), tc)
        for path in sorted((out / "repos").glob("*/packages.json")):
            pkgs = json.loads(path.read_text())
            for name, pkg in pkgs.items():
                self.assertEqual(pkg.get("recipe_version"), 4, (path, name))
                self.assertEqual(pkg.get("toolchainId"), tc["toolchainId"])
                self.assertEqual(pkg.get("toolchainDigest"),
                                 tc["toolchainDigest"])

    def test_fuente_sin_arquitectura_se_excluye_en_seleccion_implicita(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        doc = json.loads(CONFIG.read_text())
        # main (ambas arqs) + pacman-main limitado a x86_64 en esta copia.
        doc["sources"] = {
            "termux-main": doc["sources"]["termux-main"],
            "termux-pacman-main": doc["sources"]["termux-pacman-main"],
        }
        doc["sources"]["termux-pacman-main"]["architectures"] = ["x86_64"]
        doc["repo_metapackages"] = {}
        (root / "cfg" / "sources").mkdir(parents=True)
        (root / "cfg" / "keys").symlink_to(ROOT / "keys")
        cfg = root / "cfg" / "sources" / "repos.json"
        cfg.write_text(json.dumps(doc))
        sources = build_fixture(root, arch="aarch64")
        # meta de pacman-main declara una arq no disponible: no debe leerse.
        self.assertFalse(
            (sources / "termux-pacman-main" / "x86_64").exists())
        result = mc.build_catalog(cfg, sources, "aarch64", [],
                                  root / "out", include_disabled=True)
        self.assertEqual(result["excluded_sources"], [{
            "source": "termux-pacman-main",
            "reason": "arquitectura aarch64 no declarada",
        }])
        cat = json.loads((root / "out" / "catalog.json").read_text())
        self.assertEqual(list(cat["repos"]), ["termux-main"])
        self.assertEqual(cat["excluded_sources"], result["excluded_sources"])
        rep = json.loads((root / "out" / "report.json").read_text())
        self.assertEqual(rep["excluded_sources"], result["excluded_sources"])
        # Pedirla explícitamente falla cerrado aunque sea sync=false.
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.build_catalog(cfg, sources, "aarch64",
                             ["termux-main", "termux-pacman-main"],
                             root / "out2", include_disabled=True)
        self.assertIn("no declarada", str(ctx.exception))

    def test_falta_repositorio_requerido(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.build_catalog(CONFIG, self.sources, "x86_64", ["termux-x11"],
                             self.root / "out")
        self.assertIn("termux-main", str(ctx.exception))

    def test_indice_manipulado_se_rechaza(self):
        idx = self.sources / "termux-main" / "x86_64" / "Packages"
        idx.write_bytes(idx.read_bytes() + b"\nPackage: trojan\n")
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.build_catalog(CONFIG, self.sources, "x86_64", ["termux-main"],
                             self.root / "out")
        self.assertIn("SHA256 del índice", str(ctx.exception))

    def test_meta_sin_verificar_rechazado_salvo_flag(self):
        meta_path = self.sources / "termux-x11" / "x86_64" / "meta.json"
        meta = json.loads(meta_path.read_text())
        meta["verified"] = False
        meta["verification"] = "unverified"
        meta["snapshot"] = rs.snapshot_id(meta)
        meta_path.write_text(json.dumps(meta))
        with self.assertRaises(mc.CatalogError):
            mc.build_catalog(CONFIG, self.sources, "x86_64",
                             ["termux-main", "termux-x11"], self.root / "out")
        # allow_unverified sigue exigiendo que el índice coincida con meta.
        summary = mc.build_catalog(CONFIG, self.sources, "x86_64",
                                   ["termux-main", "termux-x11"],
                                   self.root / "out2", allow_unverified=True)
        self.assertIn("termux-x11", summary["repos"])

    def test_meta_incoherente_con_config_se_rechaza(self):
        meta_path = self.sources / "termux-main" / "x86_64" / "meta.json"
        meta = json.loads(meta_path.read_text())
        meta["priority"] = 1
        meta["snapshot"] = rs.snapshot_id(meta)
        meta_path.write_text(json.dumps(meta))
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.build_catalog(CONFIG, self.sources, "x86_64", ["termux-main"],
                             self.root / "out")
        self.assertIn("priority del meta no coincide", str(ctx.exception))

    def test_alias_de_fuente_desconocida(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.build_catalog(CONFIG, self.sources, "x86_64",
                             ["termux-main", "no-existe"],
                             self.root / "out")
        self.assertIn("fuente desconocida", str(ctx.exception))

    def test_cli_convert_emite_json_y_archivos(self):
        out = self.root / "cli"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT),
             "--config", str(CONFIG),
             "convert", "--sources-dir", str(self.sources),
             "--arch", "x86_64", "--source", "main,x11",
             "--out-dir", str(out)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["arch"], "x86_64")
        self.assertEqual(summary["repos"]["termux-main"]["selected"], 8)
        self.assertEqual(summary["repos"]["termux-x11"]["selected"], 9)
        self.assertTrue((out / "catalog.json").is_file())
        self.assertTrue((out / "repos" / "termux-main" / "repo.json").is_file())
        self.assertTrue((out / "repos" / "termux-x11" / "report.json").is_file())



class ResolverSemanticsTests(unittest.TestCase):
    """Regresiones de capacidades, alternativas, proveedores y ciclos."""

    def _pkg(self, name, version="1.0-1", depends=None, provides=None,
             build_depends=None, conflicts=None, breaks=None):
        return {
            "name": name, "version": version, "package_arch": "x86_64",
            "filename": f"{name}.deb", "url": f"file:///x/{name}.deb",
            "sha256": "a" * 64, "description": "", "homepage": "",
            "essential": False,
            "depends_groups": depends or [],
            "build_depends_groups": build_depends or [],
            "provides": provides or [], "recommends": [],
            "conflicts": conflicts or [],
            "breaks": breaks or [], "replaces": [],
        }

    def _resolve(self, packages, providers=None, system_virtual=None,
                 max_search_states=None):
        repo = {
            "id": "r", "arch": "x86_64", "format": "debian",
            "abi": "bionic", "priority": 50, "snapshot": "snap-r",
            "verified": True, "verification": "inrelease", "meta": {},
            "packages": packages, "order": list(packages),
            "providers": providers or {}, "dropped": [], "excluded": [],
            "index_packages": len(packages),
            "config": {"allowed_dependencies": ["r"]},
        }
        config = {
            "sources": {"r": repo["config"]},
            "system_virtual_dependencies": system_virtual or [],
        }
        resolver = mc.Resolver(config, {"r": repo},
                               max_search_states=max_search_states)
        return resolver.resolve_all(), repo

    def test_grupo_or_con_alternativa_ausente_resuelve_la_sana(self):
        pkgs = {
            "app": self._pkg("app", depends=[[("missing", None, None),
                                              ("good", None, None)]]),
            "good": self._pkg("good"),
        }
        result, _ = self._resolve(pkgs)
        entry = result["manifests"]["r"]["app"]
        self.assertFalse(entry["broken"])
        self.assertEqual(entry["depends_qualified"], ["r/good"])
        self.assertEqual(result["reports"]["r"]["missing_alternatives"], [])

    def test_proveedor_broken_no_bloquea_proveedor_sano(self):
        pkgs = {
            "app": self._pkg("app", depends=[[("virt", None, None)]]),
            "badprov": self._pkg(
                "badprov", depends=[[("absent-dep", None, None)]]),
            "goodprov": self._pkg("goodprov"),
        }
        providers = {"virt": [("badprov", None), ("goodprov", None)]}
        result, _ = self._resolve(pkgs, providers)
        manifest = result["manifests"]["r"]
        self.assertTrue(manifest["badprov"]["broken"])
        self.assertFalse(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["depends_qualified"], ["r/goodprov"])

    def test_provides_sin_version_no_satisface_restriccion(self):
        pkgs = {
            "app": self._pkg("app", depends=[[("virt", ">=", "2.0")]]),
            "app2": self._pkg("app2", depends=[[("virt", None, None)]]),
            "prov": self._pkg("prov", provides=[
                {"name": "virt", "op": None, "version": None}]),
        }
        providers = {"virt": [("prov", None)]}
        result, _ = self._resolve(pkgs, providers)
        manifest = result["manifests"]["r"]
        self.assertTrue(manifest["app"]["broken"])
        self.assertEqual(manifest["app"]["broken_reasons"],
                         ["restricción de versión no satisfecha"])
        viols = result["reports"]["r"]["version_violations"]
        self.assertEqual(viols[0]["found"],
                         "sin versión declarada en Provides")
        self.assertFalse(manifest["app2"]["broken"])
        self.assertEqual(manifest["app2"]["depends_qualified"], ["r/prov"])

    def test_virtual_de_sistema_satisfecho_y_virtual_con_restriccion_roto(self):
        pkgs = {
            "ok": self._pkg("ok", depends=[[("sh", None, None)]]),
            "bad": self._pkg("bad", depends=[[("sh", ">=", "1.0")]]),
        }
        result, _ = self._resolve(pkgs, system_virtual=["sh"])
        manifest = result["manifests"]["r"]
        self.assertFalse(manifest["ok"]["broken"])
        self.assertEqual(manifest["ok"]["depends_qualified"], [])
        self.assertTrue(manifest["bad"]["broken"])
        self.assertEqual(manifest["bad"]["broken_reasons"],
                         ["restricción de versión no satisfecha"])
        report = result["reports"]["r"]
        self.assertIn("sh", report["system_virtual"])
        reasons = [u["reason"] for u in report["unresolved_groups"]
                   if u["package"] == "bad"]
        self.assertIn("virtual de sistema con restricción de versión", reasons)

    def test_dependencias_de_build_no_contaminan_ciclos_de_runtime(self):
        pkgs = {
            "a": self._pkg("a", build_depends=[[("b", None, None)]]),
            "b": self._pkg("b", build_depends=[[("a", None, None)]]),
        }
        result, _ = self._resolve(pkgs)
        self.assertEqual(result["cycles"], [])
        self.assertTrue(result["build_cycles"])
        flat = {n for cyc in result["build_cycles"] for n in cyc}
        self.assertEqual(flat, {"r/a", "r/b"})
        self.assertEqual(result["manifests"]["r"]["a"]["depends_qualified"], [])
        self.assertEqual(result["manifests"]["r"]["a"]["build_depends"],
                         [[{"name": "b", "op": None, "version": None}]])

    def test_dependencia_ausente_con_diagnostico_explicito(self):
        pkgs = {"app": self._pkg("app", depends=[[("ghost", None, None)]])}
        result, _ = self._resolve(pkgs)
        entry = result["manifests"]["r"]["app"]
        self.assertTrue(entry["broken"])
        self.assertEqual(entry["broken_reasons"],
                         ["dependencia ausente en repos permitidos"])
        self.assertEqual(result["reports"]["r"]["missing_alternatives"],
                         ["ghost"])

    def test_nps016_reconsideracion_coordinada_de_proveedor(self):
        pkgs = {
            "app": self._pkg("app", depends=[
                [("virt", None, None)], [("alt", None, None)]]),
            "badprov": self._pkg(
                "badprov", provides=[{"name": "virt", "op": None,
                                      "version": None}],
                conflicts=[{"name": "alt", "op": None, "version": None}]),
            "goodprov": self._pkg(
                "goodprov", provides=[{"name": "virt", "op": None,
                                       "version": None}]),
            "alt": self._pkg("alt"),
        }
        providers = {"virt": [("badprov", None), ("goodprov", None)]}
        result, _ = self._resolve(pkgs, providers)
        manifest = result["manifests"]["r"]
        app = manifest["app"]
        self.assertFalse(app["broken"])
        self.assertEqual(app["depends_qualified"],
                         ["r/goodprov", "r/alt"])
        self.assertEqual(result["search"]["method"], "bounded-backtracking")
        self.assertEqual(result["search"]["fallback_packages"], 1)
        self.assertEqual(result["reports"]["r"]["semantics_rev"],
                         "m21-multirepo-3:debian")
        self.assertEqual(result["reports"]["r"]["search"]["method"],
                         "bounded-backtracking")

    def test_nps016_insatisfacible_por_conflicto_demostrado(self):
        pkgs = {
            "app": self._pkg("app", depends=[
                [("virt", None, None)], [("alt", None, None)]]),
            "badprov": self._pkg(
                "badprov", provides=[{"name": "virt", "op": None,
                                      "version": None}],
                conflicts=[{"name": "alt", "op": None, "version": None}]),
            "alt": self._pkg("alt"),
        }
        providers = {"virt": [("badprov", None)]}
        result, _ = self._resolve(pkgs, providers)
        app = result["manifests"]["r"]["app"]
        self.assertTrue(app["broken"])
        self.assertTrue(any("conflicto entre dependencias" in reason
                            for reason in app["broken_reasons"]))
        self.assertEqual(result["search"]["method"], "bounded-backtracking")
        self.assertEqual(result["search"]["unsatisfiable_packages"], 1)
        self.assertEqual(result["search"]["incomplete_packages"], 0)
        self.assertFalse(result["search"]["exhausted"])
        self.assertEqual(result["reports"]["r"]["search"]["unsatisfiable_packages"], 1)

    def test_nps016_presupuesto_resolvedor_incompleto_no_insatisfacible(self):
        pkgs = {
            "app": self._pkg("app", depends=[
                [("virt", None, None)], [("alt", None, None)]]),
            "badprov": self._pkg(
                "badprov", provides=[{"name": "virt", "op": None,
                                      "version": None}],
                conflicts=[{"name": "alt", "op": None, "version": None}]),
            "goodprov": self._pkg(
                "goodprov", provides=[{"name": "virt", "op": None,
                                       "version": None}]),
            "alt": self._pkg("alt"),
        }
        providers = {"virt": [("badprov", None), ("goodprov", None)]}
        result, _ = self._resolve(pkgs, providers, max_search_states=1)
        app = result["manifests"]["r"]["app"]
        self.assertTrue(app["broken"])
        self.assertTrue(any("búsqueda acotada de dependencias incompleta" in r
                            for r in app["broken_reasons"]))
        self.assertTrue(result["search"]["exhausted"])
        self.assertEqual(result["search"]["incomplete_packages"], 1)
        self.assertEqual(result["search"]["unsatisfiable_packages"], 0)

    def test_nps016_camino_greedy_y_determinismo(self):
        pkgs = {
            "app": self._pkg("app", depends=[[("lib", None, None)]]),
            "lib": self._pkg("lib"),
        }
        result1, _ = self._resolve(pkgs)
        result2, _ = self._resolve(pkgs)
        self.assertEqual(json.dumps(result1, sort_keys=True),
                         json.dumps(result2, sort_keys=True))
        self.assertEqual(result1["search"]["method"], "greedy")
        self.assertEqual(result1["search"]["visited_states"], 2)
        self.assertFalse(result1["search"]["exhausted"])
        self.assertEqual(result1["manifests"]["r"]["app"]["depends_qualified"],
                         ["r/lib"])

    def test_nps013_ciclo_runtime_valido_en_resolvedor(self):
        pkgs = {
            "a": self._pkg("a", depends=[[("b", None, None)]]),
            "b": self._pkg("b", depends=[[("a", None, None)]]),
        }
        result, _ = self._resolve(pkgs)
        self.assertFalse(result["manifests"]["r"]["a"]["broken"])
        self.assertFalse(result["manifests"]["r"]["b"]["broken"])
        self.assertTrue(result["cycles"])
        self.assertEqual(result["build_cycles"], [])


if __name__ == "__main__":
    unittest.main()
