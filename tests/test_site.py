#!/usr/bin/env python3
"""Tests estáticos del sitio, su generador de datos y la publicación Pages."""
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "index.html"
DATA = ROOT / "site" / "data.json"
BUILD_PAGES = ROOT / "scripts" / "build-pages-tree.sh"
PAGES_WORKFLOW = ROOT / ".github" / "workflows" / "pages.yml"


class SiteParser(HTMLParser):
    VOID = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.hrefs = []
        self.data_site = []
        self.data_site_href = []
        self.buttons = []
        self.sections = []
        self.stack = []
        self.errors = []
        self.open_ids = {}
        self.code_blocks = 0
        self.copy_buttons = 0
        self.skip_link = False
        self.lang = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.lang = attrs.get("lang")
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "section" and "id" in attrs:
            self.sections.append(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.hrefs.append(attrs["href"])
            if attrs.get("class") == "skip-link":
                self.skip_link = True
        if "data-site" in attrs:
            self.data_site.append(attrs["data-site"])
        if "data-site-href" in attrs:
            self.data_site_href.append(attrs["data-site-href"])
        if tag == "button":
            self.buttons.append(attrs)
            if attrs.get("class") == "copy":
                self.copy_buttons += 1
                if not attrs.get("aria-label"):
                    self.errors.append("botón copiar sin aria-label")
                if attrs.get("type") != "button":
                    self.errors.append("botón copiar sin type=button")
        if tag == "div" and attrs.get("class") == "code":
            self.code_blocks += 1
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID and self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack:
            self.errors.append(f"cierre </{tag}> sin apertura")
            return
        if self.stack[-1] != tag:
            self.errors.append(
                f"cierre </{tag}> inesperado; abierto {self.stack[-1]}")
            if tag in self.stack:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
                if self.stack:
                    self.stack.pop()
            return
        self.stack.pop()


def flatten_get(obj, path):
    cur = obj
    for key in path.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


class SiteHtmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = SITE.read_text(encoding="utf-8")
        cls.data = json.loads(DATA.read_text(encoding="utf-8"))
        cls.parser = SiteParser()
        cls.parser.feed(cls.html)

    def test_html_bien_formado_y_sin_errores_de_parser(self):
        self.assertEqual(self.parser.errors, [])
        self.assertEqual(self.parser.stack, [])
        self.assertEqual(self.parser.lang, "es")
        self.assertIn('name="viewport"', self.html)
        self.assertIn('name="description"', self.html)

    def test_ids_unicos_y_secciones_requeridas(self):
        self.assertEqual(len(self.parser.ids), len(set(self.parser.ids)))
        required = {
            "inicio", "instalacion", "primeros-pasos", "comandos",
            "flakes", "desarrollo", "compatibilidad", "problemas", "tecnica",
        }
        self.assertTrue(required.issubset(set(self.parser.sections)))
        self.assertTrue(self.parser.skip_link)

    def test_enlaces_internos_resuelven(self):
        ids = set(self.parser.ids)
        for href in self.parser.hrefs:
            if href.startswith("#"):
                self.assertIn(href[1:], ids, f"ancla interna rota: {href}")
            elif href.startswith(("http://", "https://")):
                self.assertTrue(urlparse(href).netloc)
            elif href != "data.json":
                self.fail(f"enlace relativo inesperado: {href}")

    def test_data_site_todo_resuelve_en_data_json(self):
        for path in self.parser.data_site:
            self.assertIsNotNone(
                flatten_get(self.data, path),
                f"data-site sin valor en data.json: {path}")
        for path in self.parser.data_site_href:
            value = flatten_get(self.data, path)
            self.assertIsInstance(value, str, path)
            self.assertTrue(value.startswith("https://"), f"{path}={value!r}")

    def test_version_no_se_duplica_en_el_html(self):
        tag = self.data["release"]["tag"]
        self.assertNotIn(tag, self.html,
                         "la versión estable debe venir de data.json")
        self.assertRegex(tag, r"^v\d+")

    def test_bloques_de_codigo_tienen_boton_de_copiar(self):
        self.assertEqual(self.parser.code_blocks, self.parser.copy_buttons)
        self.assertGreater(self.parser.copy_buttons, 10)
        self.assertIn("navigator.clipboard", self.html)
        self.assertIn("button.copy", self.html)

    def test_sin_contenido_parcheado_ni_informes_internos(self):
        for forbidden in (
            "Sé directo", "M13", "M14", "M15", "M16",
            "50247576991", "50244985688", "HANDOFF", "AGENTS.md",
        ):
            # HANDOFF.md (el enlace de bitácora) no se incluye en la guía.
            self.assertNotIn(forbidden, self.html)
        # No debe contener la comprobación rota del .sha256 sin descargarlo:
        # el bloque manual descarga .sha256 y compara con awk.
        self.assertIn("bootstrap-$ARCH.tar.gz.sha256", self.html)
        self.assertIn("sha256sum \"$TMP/bootstrap-$ARCH.tar.gz\"", self.html)
        self.assertIn("TMP=$(mktemp -d)", self.html)
        self.assertNotIn('cat bootstrap-x86_64.tar.gz.sha256', self.html)

    def test_instalacion_cubre_arquitectura_failsafe_rollback_y_apt(self):
        # Detecta arquitectura y rechaza otras antes de descargar.
        self.assertIn("case \"$ARCH\" in", self.html)
        self.assertIn("aarch64|x86_64)", self.html)
        self.assertIn("Arquitectura no soportada", self.html)
        # Firma y manifiesto remotos obligatorios, sin atajos inseguros.
        self.assertIn("--manifest \"$BASE/bootstrap-$ARCH.tar.gz.json\"", self.html)
        # Failsafe y recuperación con el prefijo anterior.
        self.assertIn("Sesión failsafe", self.html)
        self.assertIn("rescue-swap", self.html)
        # Rollback a APT y actualización de una instalación existente.
        self.assertIn("termux-nix bootstrap rollback --yes", self.html)
        self.assertIn("pkg update", self.html)
        self.assertIn("pkg upgrade", self.html)
        self.assertNotIn("curl -fSLO $BASE/bootstrap-x86_64.tar.gz.json",
                         self.html)

    def test_guia_cotidiana_y_equivalencias(self):
        for snippet in (
            "pkg install neovim",
            "nix profile add termux#neovim",
            "nix search termux ripgrep",
            "nix shell termux#ripgrep",
            "nix run termux#hello",
            "pkg rollback",
            "pkg clean",
        ):
            self.assertIn(snippet, self.html)
        self.assertIn("gestor de paquetes independiente", self.html)

    def test_flakes_y_plantillas_documentadas(self):
        for tpl in self.data["templates"]:
            self.assertIn(f"<code>{tpl}</code>", self.html)
        for text in (
            "nix flake init -t termux#default",
            "nix flake init -t termux#cxx",
            "nix flake new",
            "nix flake init",
            "flake:termux",
            "inputs.nixpkgs.follows",
            "nix develop",
            "nix build",
            "termuxpkgs",
            "nixpkgs",
            "remote_flake.url",
            "Referencias inmutables",
            "termux-nix doctor",
            "termux-nix reconcile",
            "http2 = false",
            "http-connections = 2",
        ):
            self.assertIn(text, self.html)
        self.assertIn(
            "tarball+<span data-site=\"remote_flake.url\"></span>",
            self.html,
        )

    def test_data_json_es_estructura_valida(self):
        self.assertEqual(self.data["schema"], 1)
        self.assertRegex(self.data["release"]["tag"], r"^v\d+")
        self.assertRegex(self.data["nix"]["version"], r"^\d+\.\d+")
        self.assertEqual(self.data["release"]["bootstrap_name"],
                         "termux-nix-bootstrap")
        for arch in ("x86_64", "aarch64"):
            entry = self.data["architectures"][arch]
            self.assertTrue(entry["available"], arch)
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(entry["size"], 0)
            self.assertGreater(entry["catalog"]["apt_packages"], 0)
            self.assertGreater(entry["catalog"]["flake_exposed"], 0)
        self.assertIn("default", self.data["templates"])
        self.assertEqual(self.data["release"]["kind"], "stable")


class SiteDataGeneratorTests(unittest.TestCase):
    def make_fixture(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "pins").mkdir()
        pin_new = {
            "schema": 1,
            "pin": "termux-nix-v9.9.9-test",
            "created": "2026-02-02T00:00:00Z",
            "expires": None,
            "aggregator": {
                "id": "a" * 64,
                "sha256": "b" * 64,
                "narHash": "sha256-test",
                "size": 10,
                "url": "https://example.invalid/aggregator.tar.gz",
            },
            "snapshots": {},
        }
        pin_old = {
            "schema": 1,
            "pin": "termux-nix-v9.9.8-old",
            "created": "2026-01-01T00:00:00Z",
            "expires": None,
            "snapshots": {},
        }
        (root / "pins" / "new.json").write_text(json.dumps(pin_new))
        (root / "pins" / "old.json").write_text(json.dumps(pin_old))
        (root / "s2").mkdir()
        (root / "s2" / "packages.json").write_text(json.dumps({
            "schema": 1,
            "packages": {
                "demo": {"attr": "s2-demo", "origin": "demo",
                         "class": "autonomous", "verified": True,
                         "verifiedArches": ["x86_64"]},
                "other": {"attr": "s2-other", "verified": False,
                          "verifiedArches": []},
            },
        }))
        tpl = root / "nix" / "termuxpkgs" / "templates" / "default"
        tpl.mkdir(parents=True)
        (tpl / "flake.nix").write_text("{}\n")

        manifests = root / "manifests"
        manifests.mkdir()
        for arch in ("x86_64", "aarch64"):
            sha = ("1" if arch == "x86_64" else "2") * 64
            (manifests / f"bootstrap-{arch}.tar.gz.json").write_text(
                json.dumps({
                    "arch": arch,
                    "artifact": f"bootstrap-{arch}.tar.gz",
                    "sha256": sha,
                    "size": 1024 * 1024,
                    "store_dir": "/data/data/com.termux/files/usr/nix/store",
                    "own_packages": [
                        {"name": "nix", "version": "2.36.0-3"},
                    ],
                }))
            (manifests / f"bootstrap-{arch}.tar.gz.sha256").write_text(
                sha + "\n")

        cache = root / "cache"
        for idx, arch in enumerate(("x86_64", "aarch64")):
            d = cache / arch
            d.mkdir(parents=True)
            (d / "manifest.json").write_text(json.dumps({
                "catalog_rows": 4 + idx,
                "narinfos": 10 + idx,
                "generated": "2026-02-02T00:00:00Z",
                "public_key": "termux-catalog:test",
            }))
            (d / "catalog.tsv").write_text(
                "foo\t1.0\t/p1\nbar\t2.0\t/p2\nnix\t2.36.0-3\t/p3\n"
                "libblake3\t1.0\t/p4\ntermux-nix\t1\t/p5\n")
            (d / "snapshot.json").write_text(json.dumps({
                "arch": arch, "snapshot": ("c" if idx == 0 else "d") * 64,
                "generated": "2026-02-02T00:00:00Z", "components": {},
            }))
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                for name, content in (
                    ("catalog.json", json.dumps({
                        "system": f"{arch}-android", "generated":
                        "2026-02-02T00:00:00Z",
                        "packages": {"foo": {}, "bar": {}},
                    }).encode()),
                    ("templates/default/flake.nix", b"{}\n"),
                ):
                    info = tarfile.TarInfo(f"./{name}")
                    info.size = len(content)
                    tar.addfile(info, io.BytesIO(content))
            (d / "termux-flake.tar.gz").write_bytes(buf.getvalue())
        multi = cache / "termux-multiarch"
        multi.mkdir()
        (multi / "latest.json").write_text(json.dumps({
            "generated": "2026-02-02T00:00:00Z",
            "id": "e" * 64,
            "tarball": {
                "url": "https://example.invalid/termux-multiarch.tar.gz",
                "sha256": "f" * 64,
                "narHash": "sha256-agg",
                "size": 42,
            },
        }))
        out = root / "data.json"
        return root, manifests, cache, out

    def test_genera_datos_offline_coherentes(self):
        root, manifests, cache, out = self.make_fixture()
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "site-data.py"),
             "--offline", "--repo-root", str(root),
             "--cache-dir", str(cache),
             "--release-manifests-dir", str(manifests),
             "--repo", "Example/termux-nix", "--out", str(out)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(out.read_text())
        self.assertEqual(data["release"]["tag"], "v9.9.9-test")
        self.assertEqual(data["previous_release"], "v9.9.8-old")
        self.assertEqual(data["nix"], {
            "version": "2.36.0", "package_version": "2.36.0-3"})
        self.assertEqual(data["architectures"]["x86_64"]["catalog"]
                         ["apt_packages"], 2)
        self.assertEqual(data["architectures"]["aarch64"]["catalog"]
                         ["flake_exposed"], 2)
        self.assertEqual(data["architectures"]["x86_64"]["size_human"],
                         "1 MB")
        self.assertEqual(data["templates"], ["default"])
        self.assertEqual(data["s2"]["verified"]["x86_64"], ["s2-demo"])
        self.assertEqual(data["s2"]["verified"]["aarch64"], [])
        self.assertEqual(data["remote_flake"]["id"], "e" * 64)
        self.assertEqual(data["compatibility"]["phone"],
                         "Teléfono aarch64 · Android 13 (API 33) · "
                         "validación base sobre v9.9.8-old")

    def test_sha256_del_manifiesto_debe_coincidir(self):
        root, manifests, cache, out = self.make_fixture()
        (manifests / "bootstrap-x86_64.tar.gz.sha256").write_text("0" * 64 + "\n")
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "site-data.py"),
             "--offline", "--repo-root", str(root),
             "--cache-dir", str(cache),
             "--release-manifests-dir", str(manifests),
             "--out", str(out)],
            capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no coincide", proc.stderr)


    def test_pin_corrupto_falla_controlado_sin_publicar(self):
        for label, body in (
                ("syntax", "{truncado"),
                ("top-level", "[]"),
                ("sin-pin", "{}"),
                ("sin-tag", '{"pin": "sin-version"}'),
                ("duplicate", '{"pin": "v1.0.0", "pin": "v2.0.0"}')):
            with self.subTest(label=label):
                root, manifests, cache, out = self.make_fixture()
                (root / "pins" / "new.json").write_text(
                    body, encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "scripts" / "site-data.py"),
                     "--offline", "--repo-root", str(root),
                     "--cache-dir", str(cache),
                     "--release-manifests-dir", str(manifests),
                     "--repo", "Example/termux-nix", "--out", str(out)],
                    capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("site-data: error:", proc.stderr)
                self.assertFalse(out.exists())


class SitePublicationTests(unittest.TestCase):
    def test_build_pages_tree_genera_data_json_preservando_cache(self):
        script = BUILD_PAGES.read_text(encoding="utf-8")
        self.assertIn('cp -a "$root/site/." "$dest"/', script)
        self.assertIn("site-data.py", script)
        self.assertIn('--cache-dir "$dest/cache"', script)
        # El sitio se copia antes y la caché se monta después.
        self.assertLess(script.index('cp -a "$root/site/."'),
                        script.index("site-data.py"))
        self.assertIn('mv "$dest/.data.json.tmp" "$dest/data.json"', script)
        # Descargas de assets del Release con cache-buster para no servir un
        # reemplazo obsoleto desde CDN.
        self.assertIn("cb=${GITHUB_RUN_ID:-0}-${GITHUB_RUN_ATTEMPT:-0}-${RANDOM}-${name}", script)
        # El flake se toma del asset con arquitectura y se sirve con el
        # nombre que espera el cliente en la ruta de su arquitectura.
        self.assertIn('_flake_asset="termux-${src#termux-}-${arch}-flake.tar.gz"', script)
        self.assertIn('cp "$rp/$_flake_asset" "$stage/$_flake_tar"', script)

    def test_build_pages_deriva_fuentes_de_catalogos_firmados(self):
        script = BUILD_PAGES.read_text(encoding="utf-8")
        # Sin lista fija: cualquier catalog-<src>-<arch>.tsv de repo-pilots
        # (incluidos los componentes extra TUR) entra en cache/repos/.
        self.assertNotIn(
            "for src in termux-x11 termux-root termux-glibc termux-tur; do",
            script)
        self.assertIn('"$rp"/catalog-*-x86_64.tsv', script)
        self.assertIn('"$rp"/catalog-*-aarch64.tsv', script)
        self.assertIn('for src in "${sources[@]}"; do', script)
        # Los orígenes base van primero y todas las fuentes se montan en
        # stage antes de validar, para deps cruzadas mutuas entre fuentes.
        self.assertIn("for base_src in termux-x11 termux-root termux-glibc termux-tur", script)
        self.assertLess(script.index("for base_src in termux-x11"),
                        script.index("for src in \"${sources[@]}\"; do"))
        self.assertIn('staged+=("$src:$arch")', script)
        self.assertIn('fallback_args+=(--fallback-dir "$tmp/src-stage-$other_src-$arch")', script)
        self.assertIn('"${fallback_args[@]}"', script)
        # Un catálogo firmado que no valida aborta el árbol completo: no se
        # omite la fuente (evita pisar el Pages vigente con un árbol parcial).
        self.assertIn('no valida fail-closed; se aborta el despliegue', script)
        self.assertNotIn(
            'no valida fail-closed; no se publica su catálogo', script)

    def test_verificador_m21_fail_closed(self):
        script = (ROOT / "scripts" / "m21-verify-pages.py").read_text(
            encoding="utf-8")
        self.assertIn("catalog_signature_ok", script)
        self.assertIn("signature_ok", script)
        self.assertIn("verify_openssl", script)
        self.assertIn("nars_bad", script)
        self.assertIn("if failures:", script)
        self.assertIn("return 1", script)
        self.assertIn("\"Range\": \"bytes=0-31\"", script)
        for needle in ("--arch", "--check-nars", "--nar-limit",
                       "--release-assets", "verify_release_state",
                       "checkpoint-state", "release_assets",
                       "release_inventory", "inventory-{source}-{arch}.json",
                       "inventario Release index_sha256"):
            self.assertIn(needle, script)
        # No comparar el índice upstream del checkpoint-state con el índice
        # narinfo del inventario (son hashes de documentos distintos).
        self.assertNotIn(
            "checkpoint-state index_sha256", script)
        self.assertIn("/releases/download/", script)
        self.assertIn("cb={time.time_ns()}", script)

    def test_pages_workflow_valida_y_mantiene_rutas(self):
        workflow = PAGES_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("tests.test_site", workflow)
        self.assertIn("scripts/site-data.py", workflow)
        self.assertIn("scripts/build-pages-tree.sh", workflow)
        # Runs que despiertan tarde con un commit viejo no despliegan.
        self.assertIn("No desplegar con un generador obsoleto", workflow)
        self.assertIn("git diff --quiet origin/main", workflow)


if __name__ == "__main__":
    unittest.main()
