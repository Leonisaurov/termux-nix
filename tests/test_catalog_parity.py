#!/usr/bin/env python3
"""Tests de paridad derivación catálogo Flake <-> bootstrap (M22).

Fixtures offline: generan un flake pequeño con gen-flake.py y verifican el
validador compartido, la resolución de semillas y el cableado fail-closed del
bootstrap (snapshot/firma -> paridad -> perfil con elementos canónicos).
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "scripts" / "gen-flake.py"
PARITY = ROOT / "scripts" / "termux-catalog-parity.py"
BOOTSTRAP = ROOT / "scripts" / "build-bootstrap.sh"
STORE = "/data/data/com.termux/files/usr/nix/store"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pkg(name, depends=(), version="1.0", arch="x86_64"):
    return {
        "pname": name,
        "version": version,
        "arch": arch,
        "system": f"{arch}-android",
        "url": f"https://example.invalid/{name}_{version}_{arch}.deb",
        "sha256": "0123456789abcdef" * 4,
        "depends": list(depends),
        "description": f"Paquete {name}",
        "homepage": f"https://example.invalid/{name}",
    }


class ParityBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = load_module("gen_flake_parity_test", GEN)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.flake = self.tmp / "flake"
        spec = {
            "fish": pkg("fish", depends=["bc"]),
            "bc": pkg("bc", depends=["flex"]),
            "flex": pkg("flex", depends=["m4"]),
            "m4": pkg("m4"),
            "libarchive": pkg("libarchive", depends=["flex"]),
            "vim": pkg("vim", depends=["libsodium"]),
            "libsodium": pkg("libsodium"),
        }
        pj = self.tmp / "packages.json"
        pj.write_text(json.dumps(spec))
        # Sin catalog.tsv: gen-flake expone todo el spec.
        self.gen.generate(pj, "x86_64", None, self.flake,
                          "2026-12-26T00:00:00Z",
                          converter_rev="conv-1", recipe_version="1")
        self.data = json.loads((self.flake / "catalog.json").read_text())
        self.pkgs = self.data["packages"]

    def write_rows(self, rows, path=None):
        path = path or self.tmp / "catalog.tsv"
        path.write_text("".join("\t".join(r) + "\n" for r in rows))
        return path

    def canonical_rows(self):
        rows = []
        for p in self.pkgs.values():
            rows.append((p["aptName"], p["version"], p["outPath"]))
        rows.append(("nix", "2.36.0", STORE + "/" + "n" * 32 + "-nix-2.36.0"))
        return rows

    def run_parity(self, *args):
        return subprocess.run(
            [sys.executable, str(PARITY), *args],
            capture_output=True, text=True)

    def verify(self, *extra, catalog=None):
        cat = catalog or self.write_rows(self.canonical_rows())
        return self.run_parity(
            "verify", "--flake-dir", str(self.flake),
            "--catalog-tsv", str(cat), "--arch", "x86_64",
            "--store-dir", STORE, "--own-name", "nix",
            "--seed", "fish", "--seed", "vim", *extra)


class ParityVerifyTests(ParityBase):
    def test_paridad_fish_flex_bc_libarchive_y_cierre_vim_libsodium(self):
        self.verify("--strict-catalog", "--require-provenance")
        rows = {r[0]: r for r in
                (line.split("\t") for line in
                 (self.tmp / "catalog.tsv").read_text().splitlines())}
        for name in ("fish", "flex", "bc", "libarchive"):
            self.assertEqual(rows[name][2], self.pkgs[name]["outPath"])
            self.assertEqual(rows[name][1], self.pkgs[name]["version"])
            self.assertIn(f'("out","{self.pkgs[name]["outPath"]}")',
                          self.pkgs[name]["drvContent"])
        self.assertEqual(self.pkgs["fish"]["deps"], ["bc"])
        self.assertEqual(self.pkgs["bc"]["deps"], ["flex"])
        self.assertEqual(self.pkgs["libarchive"]["deps"], ["flex"])
        self.assertEqual(self.pkgs["vim"]["deps"], ["libsodium"])
        out = self.tmp / "fish-closure.tsv"
        r = self.run_parity("resolve-seeds", "--flake-dir", str(self.flake),
                            "--seed", "fish", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({line.split("\t")[0]
                          for line in out.read_text().splitlines()},
                         {"fish", "bc", "flex", "m4"})

    def test_verifica_catalogo_canonico_con_procedencia(self):
        r = self.verify("--strict-catalog", "--require-provenance")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("parity: ok", r.stdout)
        self.assertIn("semillas=2", r.stdout)

    def test_falla_si_outpath_del_catalogo_difiere(self):
        rows = self.canonical_rows()
        name, ver, out = rows[0]
        rows[0] = (name, ver, out + "-otro")
        r = self.verify(catalog=self.write_rows(rows))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outPath", r.stderr)

    def test_falla_si_semilla_ausente_del_flake(self):
        r = self.verify("--seed", "no-existe")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("semillas ausentes", r.stderr)

    def test_falla_si_version_de_semilla_difiere(self):
        rows = self.canonical_rows()
        for i, (name, ver, out) in enumerate(rows):
            if name == "fish":
                rows[i] = (name, "9.9.9", out)
        r = self.verify(catalog=self.write_rows(rows))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("versión de semilla", r.stderr)

    def test_strict_rechaza_filas_extra_y_no_estricto_las_tolera(self):
        rows = self.canonical_rows() + [
            ("fantasma", "1.0", STORE + "/" + "f" * 32 + "-termux-fantasma-1.0")]
        cat = self.write_rows(rows)
        r = self.verify("--strict-catalog", catalog=cat)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ausentes del flake", r.stderr)
        r = self.verify("--strict-catalog", "--own-name", "fantasma", catalog=cat)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.verify(catalog=cat)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("filas_sin_flake=1", r.stdout)

    def test_falla_si_packages_tsv_no_corresponde(self):
        tsv = self.flake / "packages.tsv"
        tsv.write_text(tsv.read_text() + "fantasma\tfantasma\t" + STORE +
                       "/" + "f" * 32 + "-termux-fantasma-1.0\n")
        r = self.verify()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("packages.tsv", r.stderr)

    def test_falla_si_metadata_se_altero_sin_regenerar_firma(self):
        path = self.flake / "catalog.json"
        data = json.loads(path.read_text())
        data["packages"]["fish"]["meta"]["description"] = "alterado"
        path.write_text(json.dumps(data))
        r = self.verify("--require-provenance")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("provenance.metadataRev", r.stderr)

    def test_falla_si_falta_provenance_obligatoria(self):
        path = self.flake / "catalog.json"
        data = json.loads(path.read_text())
        data.pop("provenance")
        path.write_text(json.dumps(data))
        r = self.verify("--require-provenance")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sin provenance", r.stderr)

    def test_falla_si_outpath_no_coincide_con_drvcontent(self):
        path = self.flake / "catalog.json"
        data = json.loads(path.read_text())
        data["packages"]["fish"]["outPath"] = (
            STORE + "/" + "z" * 32 + "-termux-fish-1.0-x86_64")
        path.write_text(json.dumps(data))
        r = self.verify()
        self.assertNotEqual(r.returncode, 0)

    def test_hidden_drv_no_reproducible_falla_coherencia(self):
        path = self.flake / "catalog.json"
        data = json.loads(path.read_text())
        data["hiddenDrvs"] = {
            STORE + "/" + "h" * 32 + "-oculto.drv": {
                "name": "oculto.drv",
                "content": "Derive([], [], [], \"x\", \"\", [])",
                "deps": []}}
        path.write_text(json.dumps(data))
        r = self.verify()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("hiddenDrvs drvPath no reproducible", r.stderr)

    def test_write_catalog_deriva_filas_canonicas_y_propias(self):
        own = self.tmp / "own.tsv"
        own.write_text("nix\t2.36.0\t" + STORE + "/" + "n" * 32 +
                       "-nix-2.36.0\n")
        out = self.tmp / "canonico.tsv"
        r = self.run_parity("write-catalog", "--flake-dir", str(self.flake),
                            "--own-paths", str(own), "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = out.read_text().splitlines()
        self.assertIn("nix\t2.36.0\t" + STORE + "/" + "n" * 32 +
                      "-nix-2.36.0", lines)
        self.assertIn(f"fish\t1.0\t{self.pkgs['fish']['outPath']}", lines)
        self.assertEqual(len(lines), len(self.pkgs) + 1)
        r = self.verify("--strict-catalog", "--require-provenance",
                        catalog=out)
        self.assertEqual(r.returncode, 0, r.stderr)


class ParityResolveSeedsTests(ParityBase):
    def test_resuelve_cierre_transitivo_solo_del_flake(self):
        out = self.tmp / "resolved.tsv"
        r = self.run_parity("resolve-seeds", "--flake-dir", str(self.flake),
                            "--seed", "fish", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [line.split("\t") for line in out.read_text().splitlines()]
        by_apt = {row[0]: row for row in rows}
        self.assertEqual(set(by_apt), {"fish", "bc", "flex", "m4"})
        for apt, row in by_apt.items():
            p = self.pkgs[apt]
            self.assertEqual(row[1], p["attr"])
            self.assertEqual(row[2], p["outPath"])
            self.assertEqual(row[3], p["drvPath"])
            self.assertEqual(row[4], p["publishedDrvPath"])
            self.assertEqual(row[5], p["version"])

    def test_falla_si_dependencia_ausente(self):
        # Simula un catálogo donde fish declara una dependencia inexistente.
        path = self.flake / "catalog.json"
        data = json.loads(path.read_text())
        data["packages"]["fish"]["deps"] = ["bc", "desconocido"]
        path.write_text(json.dumps(data))
        out = self.tmp / "resolved.tsv"
        r = self.run_parity("resolve-seeds", "--flake-dir", str(self.flake),
                            "--seed", "fish", "--out", str(out))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("dependencia", r.stderr)


class BootstrapParityWiringTests(unittest.TestCase):
    def test_bootstrap_verifica_firmas_y_paridad_antes_de_sembrar(self):
        text = BOOTSTRAP.read_text()
        checks = [
            'CACHE_URL/snapshot.json',
            'snapshot.json.sig',
            'termux-flake.tar.gz.sig',
            'flake-registry = $PREFIX/nix/etc/flake-registry.json',
            'snapshot_check_file "$snapshot_file" "$WORK/catalog.tsv"',
            'CACHE_URL/catalog.tsv.sig',
            'termux-catalog-parity.py" verify',
            '--strict-catalog --require-provenance',
            'resolve-seeds',
            'printf \'%s\\n\' "$flake_registry_line" >> "$NIX_CONF_DIR/nix.conf"',
            'nix profile add --profile "$PROFILE"',
        ]
        positions = []
        for needle in checks:
            idx = text.find(needle)
            self.assertIsNotNone(idx, f"falta {needle!r}")
            positions.append(idx)
        self.assertEqual(positions, sorted(positions),
                         "el orden verificación -> paridad -> siembra no se cumple")

    def test_bootstrap_siembra_solo_semillas_declaradas_y_verifica_propios(self):
        text = BOOTSTRAP.read_text()
        # Filtra el cierre resuelto a las semillas declaradas antes de instalar.
        self.assertIn("direct-seeds.tsv", text)
        self.assertIn("semillas no resueltas", text)
        self.assertIn("done < \"$WORK/direct-seeds.tsv\"", text)
        # Los elementos de flake se instalan como termux#<attr> junto a los
        # payloads propios, en una generación que se estabiliza tras activar
        # el prefijo para que una adición repetida no cree otra generación.
        self.assertIn('installables+=("termux#$attr")', text)
        self.assertIn('"$nix_store_path" "$blake3_store_path" "$tools_store_path"',
                      text)
        self.assertIn("estabilizar perfil tras activar el prefijo", text)
        self.assertIn('--upgrade-from "$generation"', text)
        # La estabilización no debe reañadir los store paths propios planos:
        # Nix 2.36 los duplicaría (nix-1, ...) y cambiaría el manifest.
        stabilize = text.split("estabilizar perfil tras activar el prefijo", 1)[1]
        stabilize = stabilize.split("write_conf()", 1)[0]
        self.assertIn('"${installables[@]}"', stabilize.split("for _attempt", 1)[1])
        self.assertNotIn('"$nix_store_path" "$blake3_store_path" "$tools_store_path"',
                         stabilize)
        self.assertIn("manifest_sha=$(sha256sum", text)
        self.assertIn("final_manifest_sha", text)
        self.assertIn("la estabilización del perfil cambió el manifest verificado",
                      text)
        # Verificación de manifest v3: attrPath, originalUrl y url local.
        for needle in ("attrPath", "originalUrl", "path:" , "storePaths",
                       "elemento de semilla ausente",
                       "elementos propios del perfil inesperados",
                       "perfil con elementos extra", '"libblake3-termux"'):
            self.assertIn(needle, text)
        # Nix moderno no usa nix-env para sembrar cuando hay flake firmado.
        flake_block = text[text.index('if [ "$bootstrap_mode" = flake ]; then'):
                           text.index('else\n  python3 "$REPO_ROOT/scripts/termux-apt-to-nix.py"')]
        self.assertNotIn("nix-env", flake_block)
        self.assertIn("nix-env -p \"$PROFILE\" -i", text)

    def test_bootstrap_no_usa_indice_apt_vivo_en_modo_flake(self):
        text = BOOTSTRAP.read_text()
        mode = text[text.index('if [ "$bootstrap_mode" = flake ]; then'):]
        before_profile = mode[:mode.index('nix profile add')]
        self.assertNotIn("PACKAGES_INDEX", before_profile)
        self.assertNotIn("termux-apt-to-nix.py", before_profile)


class QualifyProfileScriptTests(unittest.TestCase):
    def test_ejecutor_de_comandos_y_entrada_no_colisionan(self):
        import inspect
        mod = load_module("qualify_profile_test",
                          ROOT / "ci" / "qualify-profile.py")
        sig = inspect.signature(mod.Qualifier.run)
        self.assertEqual(list(sig.parameters)[1], "cmd")
        self.assertIn("timeout", sig.parameters)
        self.assertTrue(hasattr(mod.Qualifier, "qualify"))
        self.assertIsNot(mod.Qualifier.run, mod.Qualifier.qualify)


if __name__ == "__main__":
    unittest.main()
