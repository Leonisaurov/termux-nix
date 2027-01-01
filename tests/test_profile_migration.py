#!/usr/bin/env python3
"""Migración de perfil legacy plano -> identidades canónicas del flake.

Ejercita `termux-nix migrate-profile` con Nix simulado y una fixture de 130
elementos (125 legacy, 3 propios, 2 flake) equivalente al perfil real:
- plan canoniza legacy, actualiza outPaths obsoletos y preserva el resto;
- aplica en una transacción con una sola generación visible y activa;
- es idempotente, deduplica propios/canónicos existentes y revierte fallos.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "termux-nix-migrate-profile.py"


def load_base():
    path = ROOT / "tests" / "test_m13_profile.py"
    spec = importlib.util.spec_from_file_location("test_m13_profile_base", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ModernBase


ModernBase = load_base()


class ProfileMigrationBase(ModernBase):
    def materialize_generation(self, gen, elems):
        """Crea el árbol de enlaces de una generación falsa como fake nix."""
        for el in elems.values():
            if not isinstance(el, dict) or not el.get("active", True):
                continue
            for sp in el.get("storePaths") or []:
                src = Path(sp)
                if not src.is_dir():
                    continue
                for f in sorted(src.rglob("*")):
                    rel = f.relative_to(src)
                    if rel.parts and rel.parts[0] == "nix-support":
                        continue
                    dst = gen / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if f.is_dir():
                        dst.mkdir(parents=True, exist_ok=True)
                    elif f.is_symlink() or f.is_file():
                        if dst.exists() or dst.is_symlink():
                            dst.unlink()
                        os.symlink(str(f), str(dst))

    def make_legacy_profile(self, count=125, stale=6, extra_elements=None):
        system = "x86_64-android"
        flake_rows = []
        catalog_rows = []
        pkg_entries = {}
        legacy_elems = {}
        canonical_paths = {}
        for i in range(count):
            apt = f"pkg{i:03d}"
            attr = apt
            legacy_name = f"termux-{apt}"
            old = self.add_pkg(apt, "1.0", f"{i:032x}-termux-{apt}-1.0-x86_64")
            new = old
            if i < stale:
                new = self.add_pkg(
                    apt, "1.0", f"{i + 500:032x}-termux-{apt}-1.0-x86_64")
            flake_rows.append((apt, attr, new))
            catalog_rows.append((apt, "1.0", new))
            pkg_entries[attr] = {
                "aptName": apt, "attr": attr, "version": "1.0",
                "outPath": str(new), "system": system,
            }
            canonical_paths[attr] = str(new)
            legacy_elems[legacy_name] = {
                "active": True, "priority": 5, "storePaths": [str(old)],
            }
        # Elementos propios
        own = {}
        for pkg, name, dirname, version, binary in (
                ("nix", "nix", "a" * 32 + "-nix-2.36.0-termux", "2.36.0", "nix-own"),
                ("libblake3", "libblake3-termux", "b" * 32 + "-libblake3-termux",
                 "1.8.9-1", "blake3-own"),
                ("termux-nix", "termux-nix", "c" * 32 + "-termux-nix-852.test",
                 "852.test", "termux-nix-own")):
            p = self.add_pkg(pkg, version, dirname, files={binary: "#!/bin/sh\nexit 0\n"},
                             meta_pkg=pkg)
            own[pkg] = p
            legacy_elems[name] = {
                "active": True, "priority": 5, "storePaths": [str(p)],
            }
            catalog_rows.append((pkg, version, p))
        # Elementos flake existentes preservados
        for attr, name in (("hello", "hello"), ("neovim", "neovim")):
            p = self.add_pkg(name, "1.0", f"{int(name.encode().hex()[:8], 16):032x}-termux-{name}-1.0-x86_64")
            flake_rows.append((name, attr, p))
            catalog_rows.append((name, "1.0", p))
            pkg_entries[attr] = {
                "aptName": name, "attr": attr, "version": "1.0",
                "outPath": str(p), "system": system,
            }
            canonical_paths[attr] = str(p)
            legacy_elems[name] = {
                "active": True, "priority": 5,
                "attrPath": f"packages.{system}.{attr}",
                "originalUrl": "flake:termux",
                "url": "path:/fake/termux-flake",
                "storePaths": [str(p)],
            }
        if extra_elements:
            legacy_elems.update(extra_elements)

        # flake y catálogo de la fixture
        (self.flake_dir / "packages.tsv").write_text(
            "".join(f"{a}\t{b}\t{p}\n" for a, b, p in flake_rows))
        (self.flake_dir / "catalog.json").write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "system": system,
            "storeDir": str(self.store),
            "packages": pkg_entries,
        }, sort_keys=True) + "\n")
        (self.conf / "catalog.tsv").write_text(
            "".join(f"{n}\t{v}\t{p}\n" for n, v, p in catalog_rows))
        (self.fake_root / "flake-map.tsv").write_text(
            "".join(f"{a}\t{b}\t{p}\n" for a, b, p in flake_rows))
        self.set_closure({str(p): [] for _a, _b, p in flake_rows})
        # Perfil inicial (generación 1)
        (self.gen1 / "manifest.json").write_text(json.dumps({
            "version": 3, "elements": legacy_elems,
        }, indent=2, sort_keys=True) + "\n")
        self.materialize_generation(self.gen1, legacy_elems)
        return {
            "legacy_elems": legacy_elems,
            "flake_rows": flake_rows,
            "canonical_paths": canonical_paths,
            "own": own,
        }

    def run_migrate(self, *args, check=True):
        return self.run_raw("migrate-profile", *args, check=check)

    def make_generation_profile(self, count=4):
        """Perfil mixto: pkg000/001 canónicos v1 obsoletos, pkg002/003 legacy
        planos; catálogo objetivo v4 para pkg000..003 y v1 para hello/neovim;
        incluye paquete ajeno con prioridad propia e inactivo."""
        fx = self.make_legacy_profile(count=count, stale=0)
        system = "x86_64-android"
        tc = json.loads(
            (ROOT / "toolchains" / "recipe-v4" / "x86_64.json").read_text())
        cat_path = self.flake_dir / "catalog.json"
        cat_doc = json.loads(cat_path.read_text())
        flake_rows = []
        catalog_rows = []
        target_paths = {}
        for i in range(count):
            apt = f"pkg{i:03d}"
            old = fx["canonical_paths"][apt]
            target = self.add_pkg(
                apt, "2.0", f"{i + 900:032x}-termux-{apt}-2.0-x86_64",
                files={apt: "#!/bin/sh\necho v4\n"})
            target_paths[apt] = str(target)
            flake_rows.append((apt, apt, str(target)))
            catalog_rows.append((apt, "2.0", str(target)))
            cat_doc["packages"][apt].update({
                "version": "2.0",
                "outPath": str(target),
                "recipeVersion": 4,
                "toolchainId": tc["toolchainId"],
                "toolchainDigest": tc["toolchainDigest"],
                "drvPath": f"{i + 700:032x}-termux-{apt}-2.0-x86_64.drv",
                "publishedDrvPath": f"{i + 800:032x}-termux-{apt}-2.0-x86_64.drv",
            })
            fx["canonical_paths"][apt] = str(target)
        for apt, attr, path in fx["flake_rows"]:
            if apt not in target_paths:
                flake_rows.append((apt, attr, path))
                catalog_rows.append((apt, "1.0", path))
        cat_path.write_text(json.dumps(cat_doc, sort_keys=True) + "\n")
        (self.flake_dir / "packages.tsv").write_text(
            "".join(f"{a}\t{b}\t{p}\n" for a, b, p in flake_rows))
        (self.conf / "catalog.tsv").write_text(
            "".join(f"{n}\t{v}\t{p}\n" for n, v, p in catalog_rows))
        (self.fake_root / "flake-map.tsv").write_text(
            "".join(f"{a}\t{b}\t{p}\n" for a, b, p in flake_rows))
        # Perfil: pkg000/pkg001 canónicos obsoletos; pkg002/pkg003 legacy.
        elems = json.loads(json.dumps(fx["legacy_elems"]))
        for i in (0, 1):
            apt = f"pkg{i:03d}"
            old_path = str(next(
                p for p in elems[f"termux-{apt}"]["storePaths"]))
            elems.pop(f"termux-{apt}")
            elems[apt] = {
                "active": True, "priority": 5,
                "attrPath": f"packages.{system}.{apt}",
                "originalUrl": "flake:termux",
                "url": "path:/fake/termux-flake",
                "storePaths": [old_path],
            }
        custom = self.add_pkg(
            "custom", "1.0", "e" * 32 + "-custom-1.0-x86_64",
            files={"custom": "#!/bin/sh\necho custom\n"})
        inactive = self.add_pkg(
            "inactive", "1.0", "f" * 32 + "-termux-inactive-1.0-x86_64")
        elems["custom"] = {
            "active": True, "priority": 10, "storePaths": [str(custom)]}
        elems["termux-inactive"] = {
            "active": False, "priority": 5, "storePaths": [str(inactive)]}
        (self.gen1 / "manifest.json").write_text(json.dumps({
            "version": 3, "elements": elems,
        }, indent=2, sort_keys=True) + "\n")
        self.materialize_generation(self.gen1, elems)
        closure = {str(p): [] for _a, _b, p in fx["flake_rows"]}
        for i in range(count):
            closure[target_paths[f"pkg{i:03d}"]] = []
        closure[str(custom)] = []
        closure[str(inactive)] = []
        for el in elems.values():
            for sp in el.get("storePaths") or []:
                closure.setdefault(sp, [])
        self.set_closure(closure)
        return {
            "target_paths": target_paths, "custom": str(custom),
            "inactive": str(inactive), "tc": tc,
        }


class ProfileMigrationTests(ProfileMigrationBase):
    def test_perfil_130_migra_canoniza_actualiza_y_activa(self):
        fx = self.make_legacy_profile()
        before_target = self.link_text()
        before_manifest = (self.gen1 / "manifest.json").read_text()

        dry = self.run_migrate("--dry-run", "--json")
        plan = json.loads(dry.stdout)
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["changed"])
        self.assertEqual(plan["counts"]["legacy_migrated"], 125)
        self.assertEqual(plan["counts"]["flake_targets"], 125)
        self.assertEqual(plan["counts"]["flake_installables"], 125)
        self.assertEqual(plan["counts"]["own_keep"], 3)
        self.assertEqual(plan["counts"]["remove_elements"], 125)
        self.assertEqual(plan["counts"]["preserved"], 5)
        self.assertEqual(self.link_text(), before_target)
        self.assertEqual((self.gen1 / "manifest.json").read_text(), before_manifest)
        self.assertFalse([e for e in self.log_entries()
                          if e.get("cmd") in ("profile add", "profile remove")])

        out = self.run_migrate("--json")
        result = json.loads(out.stdout)
        self.assertTrue(result["ok"])

        removes = [e for e in self.log_entries() if e.get("cmd") == "profile remove"]
        adds = [e for e in self.log_entries() if e.get("cmd") == "profile add"]
        self.assertEqual(len(removes), 1)
        self.assertEqual(len(removes[0]["elements"]), 125)
        self.assertTrue(all(e.startswith("termux-pkg")
                            for e in removes[0]["elements"]))
        self.assertEqual(len(adds), 1)
        self.assertEqual(len(adds[0]["installables"]), 125)
        self.assertTrue(all(i.startswith("termux#pkg")
                            for i in adds[0]["installables"]))

        manifest = self.profile_json()
        elems = manifest["elements"]
        self.assertEqual(len(elems), 130)
        system = "x86_64-android"
        for attr, path in fx["canonical_paths"].items():
            found = [e for e in elems.values()
                     if e.get("attrPath") == f"packages.{system}.{attr}"]
            self.assertEqual(len(found), 1, f"attr {attr} no canónico")
            el = found[0]
            self.assertEqual(el["storePaths"], [path])
            self.assertEqual(el["originalUrl"], "flake:termux")
            self.assertTrue(el.get("active", True))
        # Los 6 outPaths obsoletos se actualizaron al del flake firmado.
        for i in range(6):
            attr = f"pkg{i:03d}"
            found = [e for e in elems.values()
                     if e.get("attrPath") == f"packages.{system}.{attr}"][0]
            self.assertEqual(found["storePaths"], [fx["canonical_paths"][attr]])
            self.assertNotEqual(found["storePaths"],
                                [str(self.store / f"{i:032x}-termux-{attr}-1.0-x86_64")])
        # Propios como payload único y hello/neovim preservados.
        for pkg, name in (("nix", "nix"), ("libblake3", "libblake3-termux"),
                          ("termux-nix", "termux-nix")):
            self.assertIn(name, elems)
            self.assertEqual(elems[name]["storePaths"], [str(fx["own"][pkg])])
            self.assertNotIn("attrPath", elems[name])
        for name in ("hello", "neovim"):
            self.assertEqual(elems[name]["originalUrl"], "flake:termux")
        # Una sola generación nueva visible: default-1 original + la nueva.
        links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        self.assertEqual(len(links), 2, links)
        self.assertIn("default-1-link", links)
        self.assertEqual(os.readlink(self.profile), links[-1])
        # Activación: binario del paquete canónico en el prefijo y ejecutable.
        link = self.prefix / "bin" / "pkg000"
        self.assertTrue(link.is_symlink(), "pkg000 no activado en el prefijo")
        self.assertEqual(os.path.realpath(link),
                         os.path.realpath(fx["canonical_paths"]["pkg000"] + "/bin/pkg000"))
        run = subprocess.run([str(link)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        # Respaldo antes/después en el estado.
        backups = list((self.state / "profile-migrations").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / "manifest.before.json").is_file())
        self.assertTrue((backups[0] / "manifest.after.json").is_file())

        # Idempotencia: segunda ejecución no toca el perfil ni llama a Nix.
        self.clear_log()
        second = self.run_migrate("--json")
        self.assertIn("sin cambios", second.stderr)
        self.assertEqual(self.log_entries(), [])
        self.assertEqual(sorted(p.name for p in self.profiles.glob("default-*-link")),
                         links)

        # Rollback nativo vuelve al perfil legacy previo y reactiva.
        r = subprocess.run([str(self.nix), "profile", "rollback", "--profile",
                            str(self.profile)], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        restored = self.profile_json()["elements"]
        self.assertEqual(len(restored), 130)
        self.assertIn("termux-pkg000", restored)
        self.assertNotIn("pkg000", restored)
        self.assertTrue((self.prefix / "bin" / "pkg000").is_symlink())

    def test_fallo_add_revierte_perfil_y_generaciones(self):
        self.make_legacy_profile(count=4, stale=0)
        before_target = self.link_text()
        before_links = sorted(p.name for p in self.profiles.glob("default-*-link"))
        # El flake de packages.tsv existe, pero el Nix simulado no conoce un attr.
        fmap = self.fake_root / "flake-map.tsv"
        lines = fmap.read_text().splitlines()
        fmap.write_text("\n".join(l for l in lines if "\tpkg000" not in l) + "\n")
        r = self.run_migrate(check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("perfil revertido", r.stderr)
        self.assertEqual(self.link_text(), before_target)
        self.assertEqual(sorted(p.name for p in self.profiles.glob("default-*-link")),
                         before_links)
        # Sigue siendo el perfil original, intacto.
        self.assertIn("termux-pkg000", self.profile_json()["elements"])

    def test_deduplica_propios_canonico_existente_y_proveedor_duplicado(self):
        # Perfil pequeño con:
        # - legacy termux-fish + canónico fish ya presente mismo outPath;
        # - dos propios nix/nix-1 con el mismo store path;
        # - dos elementos de igual payload para deduplicar proveedor binario.
        fish = self.add_pkg("fish", "1.0", "1" * 32 + "-termux-fish-1.0-x86_64")
        nix = self.add_pkg("nix", "2.36.0", "2" * 32 + "-nix-2.36.0-termux",
                           files={"nix-own": "#!/bin/sh\nexit 0\n"}, meta_pkg="nix")
        dup = self.add_pkg("dup", "1.0", "3" * 32 + "-termux-dup-1.0-x86_64",
                           files={"dup": "#!/bin/sh\nexit 0\n"})
        dup2 = self.add_pkg("dup2", "1.0", "4" * 32 + "-termux-dup2-1.0-x86_64",
                            files={"dup": "#!/bin/sh\nexit 0\n"})
        # dup y dup2 tienen binarios distintos en store path distinto? Forzamos
        # mismo store path mediante hardlink/copia no: usamos el mismo path en
        # dos elementos planos no relacionados.
        elems = {
            "termux-fish": {"active": True, "priority": 5, "storePaths": [str(fish)]},
            "fish": {"active": True, "priority": 5,
                     "attrPath": "packages.x86_64-android.fish",
                     "originalUrl": "flake:termux",
                     "url": "path:/fake/termux-flake",
                     "storePaths": [str(fish)]},
            "nix": {"active": True, "priority": 5, "storePaths": [str(nix)]},
            "nix-1": {"active": True, "priority": 5, "storePaths": [str(nix)]},
            "custom-a": {"active": True, "priority": 5, "storePaths": [str(dup)]},
            "custom-b": {"active": True, "priority": 5, "storePaths": [str(dup)]},
        }
        (self.gen1 / "manifest.json").write_text(json.dumps({
            "version": 3, "elements": elems}, sort_keys=True) + "\n")
        self.materialize_generation(self.gen1, elems)
        (self.flake_dir / "packages.tsv").write_text(
            f"fish\tfish\t{fish}\n")
        (self.flake_dir / "catalog.json").write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "system": "x86_64-android",
            "storeDir": str(self.store),
            "packages": {"fish": {"aptName": "fish", "attr": "fish",
                                  "version": "1.0", "outPath": str(fish),
                                  "system": "x86_64-android"}},
        }, sort_keys=True) + "\n")
        (self.conf / "catalog.tsv").write_text(
            f"fish\t1.0\t{fish}\nnix\t2.36.0\t{nix}\n")
        (self.fake_root / "flake-map.tsv").write_text(
            f"fish\tfish\t{fish}\n")
        self.set_closure({str(fish): [], str(nix): [], str(dup): []})

        plan_out = self.run_migrate("--dry-run", "--json")
        plan = json.loads(plan_out.stdout)
        self.assertTrue(plan["ok"], plan.get("errors"))
        self.assertIn("termux-fish", plan["actions"]["remove_elements"])
        self.assertEqual(plan["actions"]["add_installables"], [])
        self.assertIn("nix-1", plan["actions"]["own_remove"])
        self.assertIn("custom-b", plan["actions"]["remove_elements"])
        self.assertEqual(plan["actions"]["own_keep"]["nix"]["element"], "nix")

        self.run_migrate("--json")
        result = self.profile_json()["elements"]
        self.assertNotIn("termux-fish", result)
        self.assertNotIn("nix-1", result)
        self.assertNotIn("custom-b", result)
        self.assertEqual(result["fish"]["attrPath"], "packages.x86_64-android.fish")
        self.assertEqual(result["nix"]["storePaths"], [str(nix)])
        self.assertEqual(result["custom-a"]["storePaths"], [str(dup)])

    def test_plan_rechaza_catalogo_incoherente_sin_mutar(self):
        self.make_legacy_profile(count=2, stale=0)
        # Manipular el outPath de catalog.tsv de pkg000.
        cat = self.conf / "catalog.tsv"
        lines = cat.read_text().splitlines()
        out = []
        for line in lines:
            parts = line.split("\t")
            if parts and parts[0] == "pkg000":
                parts[2] = parts[2][:-1] + ("a" if parts[2][-1] != "a" else "b")
                line = "\t".join(parts)
            out.append(line)
        cat.write_text("\n".join(out) + "\n")
        before = self.link_text()
        r = self.run_migrate(check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outPath de pkg000", r.stderr)
        self.assertEqual(self.link_text(), before)
        self.assertFalse([e for e in self.log_entries()
                          if e.get("cmd") in ("profile add", "profile remove")])

    def test_helper_payload_y_cli_documentados(self):
        self.assertIn("termux-nix-migrate-profile.py",
                      (ROOT / "scripts" / "tools-payload.py").read_text())
        self.assertIn("migrate-profile", (ROOT / "scripts" / "termux-nix").read_text())
        self.assertTrue(os.access(HELPER, os.X_OK))


    def test_migracion_atomica_usa_remove_element_si_nix_lo_soporta(self):
        self.make_legacy_profile(count=2, stale=0)
        fake = self.prefix / "bin" / "nix"
        text = fake.read_text(encoding="utf-8")
        needle = 'if cmd == "profile" and len(args) >= 2:\n'
        self.assertIn(needle, text)
        text = text.replace(
            needle,
            needle +
            '    if "--help" in args:\n'
            '        print("  --remove-element ELEMENT   Remove an element")\n'
            '        sys.exit(0)\n',
            1)
        fake.write_text(text, encoding="utf-8")
        fake.chmod(0o755)
        self.run_migrate("--json")
        entries = self.log_entries()
        adds = [e for e in entries if e.get("cmd") == "profile add"]
        removes = [e for e in entries if e.get("cmd") == "profile remove"]
        self.assertEqual(len(adds), 1, adds)
        self.assertEqual(removes, [])
        self.assertEqual(len(adds[0]["remove_elements"]), 2)
        self.assertEqual(len(adds[0]["installables"]), 2)
        self.assertEqual(len(list(self.profiles.glob("default-*-link"))), 2)

    def test_plan_mixto_v1_v2_v3_v4_y_metadata_fail_closed(self):
        self.make_legacy_profile(count=4, stale=0)
        manifest = ROOT / "toolchains" / "recipe-v4" / "x86_64.json"
        tc = json.loads(manifest.read_text())
        cat_path = self.flake_dir / "catalog.json"
        doc = json.loads(cat_path.read_text())
        doc["recipeV4Contract"] = {
            "recipeVersion": 4,
            "toolchainId": tc["toolchainId"],
            "toolchainDigest": tc["toolchainDigest"],
        }
        doc["packages"]["pkg000"].update({
            "recipeVersion": 4,
            "toolchainId": tc["toolchainId"],
            "toolchainDigest": tc["toolchainDigest"],
            "hiddenInputs": [],
            "deps": ["pkg001"],
        })
        doc["packages"]["pkg001"]["recipeVersion"] = 3
        doc["packages"]["pkg002"]["recipeVersion"] = 2
        doc["packages"]["pkg003"]["recipeVersion"] = 1
        cat_path.write_text(json.dumps(doc, sort_keys=True) + "\n")
        before = self.link_text()
        plan = json.loads(self.run_migrate("--dry-run", "--json").stdout)
        self.assertTrue(plan["ok"], plan.get("errors"))
        self.assertEqual(plan["recipeGenerations"],
                         {"1": 3, "2": 1, "3": 1, "4": 1})
        self.assertTrue(plan["toolchain"]["required"])
        self.assertEqual(plan["toolchain"]["toolchainDigest"],
                         tc["toolchainDigest"])
        self.assertEqual(self.link_text(), before)
        # v4 sin toolchainDigest se rechaza sin mutar.
        bad = json.loads(cat_path.read_text())
        bad["packages"]["pkg000"].pop("toolchainDigest")
        cat_path.write_text(json.dumps(bad, sort_keys=True) + "\n")
        r = self.run_migrate("--dry-run", "--json", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("toolchainDigest", r.stderr)
        self.assertEqual(self.link_text(), before)
        # Dependencia lógica ausente del catálogo mixto se rechaza.
        bad = json.loads(json.dumps(doc))
        bad["packages"]["pkg000"]["deps"] = ["missing-pkg"]
        cat_path.write_text(json.dumps(bad, sort_keys=True) + "\n")
        r = self.run_migrate("--dry-run", "--json", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing-pkg", r.stderr)
        self.assertEqual(self.link_text(), before)

    def test_rollback_cli_restaura_perfil_activacion_catalogo_y_cache(self):
        self.make_legacy_profile(count=2, stale=0)
        sig = self.conf / "catalog.tsv.sig"
        sig.write_text("firma-catalogo-previa\n")
        nix_conf = self.conf / "nix.conf"
        nix_conf.write_text("substituters = https://old.invalid/cache\n")
        etc_dir = self.prefix / "etc" / "nix"
        etc_dir.mkdir(parents=True, exist_ok=True)
        etc_conf = etc_dir / "nix.conf"
        etc_conf.write_text("substituters = https://old.invalid/etc\n")
        act = self.state / "activation.current"
        act.write_text("generacion-activacion-previa\n")
        cat_orig = (self.conf / "catalog.tsv").read_text()
        before_link = self.link_text()
        self.run_migrate("--json")
        backups = sorted((self.state / "profile-migrations").iterdir())
        self.assertEqual(len(backups), 1)
        bak = backups[0]
        self.assertTrue((bak / "profile.target.before").is_file())
        self.assertTrue((bak / "state.tsv").is_file())
        # Simular que una transición posterior cambió catálogo/metadatos/caché.
        (self.conf / "catalog.tsv").write_text("nuevo\t2.0\t/store/x\n")
        sig.write_text("firma-nueva\n")
        nix_conf.write_text("substituters = https://new.invalid/cache\n")
        etc_conf.write_text("substituters = https://new.invalid/etc\n")
        act.write_text("generacion-nueva\n")
        res = self.run_migrate("--rollback", str(bak), "--json")
        self.assertTrue(json.loads(res.stdout)["ok"])
        self.assertEqual(self.link_text(), before_link)
        self.assertEqual((self.conf / "catalog.tsv").read_text(), cat_orig)
        self.assertEqual(sig.read_text(), "firma-catalogo-previa\n")
        self.assertEqual(nix_conf.read_text(),
                         "substituters = https://old.invalid/cache\n")
        self.assertEqual(etc_conf.read_text(),
                         "substituters = https://old.invalid/etc\n")
        self.assertEqual(act.read_text(), "generacion-activacion-previa\n")
        restored = self.profile_json()["elements"]
        self.assertIn("termux-pkg000", restored)
        self.assertNotIn("pkg000", restored)
        self.assertTrue((self.prefix / "bin" / "pkg000").is_symlink())

    def test_manifest_json_invalido_o_tipos_inesperados_controlado(self):
        cases = [
            ("syntax",
             lambda: (self.gen1 / "manifest.json").write_text(
                 "{truncado", encoding="utf-8"), "JSON inválido"),
            ("top-level",
             lambda: (self.gen1 / "manifest.json").write_text(
                 "[]", encoding="utf-8"), "objeto JSON"),
            ("duplicate",
             lambda: (self.gen1 / "manifest.json").write_text(
                 '{"version": 3, "version": 3, "elements": {}}',
                 encoding="utf-8"), "clave duplicada"),
            ("element",
             lambda: (self.gen1 / "manifest.json").write_text(
                 '{"version": 3, "elements": {"x": "no-dict"}}',
                 encoding="utf-8"), "plan rechazado"),
            ("storePaths",
             lambda: (self.gen1 / "manifest.json").write_text(
                 '{"version": 3, "elements": {"x": {"storePaths": "no-lista"}}}',
                 encoding="utf-8"), "storePaths"),
            ("catalog-top-level",
             lambda: (self.flake_dir / "catalog.json").write_text(
                 "[]", encoding="utf-8"), "objeto JSON"),
        ]
        for label, action, must in cases:
            with self.subTest(label=label):
                self.setUp()
                self.make_legacy_profile(count=1, stale=0)
                before = self.link_text()
                action()
                r = self.run_migrate("--dry-run", "--json", check=False)
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn(must, r.stderr)
                self.assertEqual(self.link_text(), before)


class RecipeGenerationMigrationTests(ProfileMigrationBase):
    def test_migra_canonico_v1_a_v4_y_respeta_seleccion(self):
        fx = self.make_generation_profile()
        system = "x86_64-android"
        before_target = self.link_text()
        before_manifest = (self.gen1 / "manifest.json").read_text()

        # Selección explícita: SOLO pkg000 (canónico v1 obsoleto).
        dry = self.run_migrate("--dry-run", "--json",
                                "--target-recipe-version", "4",
                                "--package", "pkg000")
        plan = json.loads(dry.stdout)
        self.assertTrue(plan["ok"], plan.get("errors"))
        self.assertTrue(plan["changed"])
        self.assertEqual(plan["target"]["policy"], "explicit-packages")
        self.assertEqual(plan["target"]["effectiveRecipeVersion"], 4)
        self.assertEqual(plan["target"]["selectedPackages"], ["pkg000"])
        self.assertEqual(plan["actions"]["remove_elements"], ["pkg000"])
        self.assertEqual(plan["actions"]["add_installables"], ["termux#pkg000"])
        self.assertEqual(plan["counts"]["canonical_migrated"], 1)
        self.assertEqual(plan["counts"]["legacy_migrated"], 0)
        rec = [m for m in plan["migrations"] if m["attr"] == "pkg000"][0]
        self.assertEqual(rec["action"], "replace-canonical")
        self.assertEqual(rec["oldElements"][0]["kind"], "canonical-flake")
        self.assertEqual(rec["target"]["recipeVersion"], 4)
        self.assertEqual(rec["target"]["outPath"], fx["target_paths"]["pkg000"])
        self.assertTrue(rec["target"]["drvPath"])
        self.assertTrue(rec["target"]["publishedDrvPath"])
        self.assertEqual(self.link_text(), before_target)
        self.assertEqual((self.gen1 / "manifest.json").read_text(),
                         before_manifest)

        applied = self.run_migrate("--json",
                                    "--target-recipe-version", "4",
                                    "--package", "pkg000")
        self.assertTrue(json.loads(applied.stdout)["ok"])
        elems = self.profile_json()["elements"]
        self.assertEqual(elems["pkg000"]["storePaths"],
                         [fx["target_paths"]["pkg000"]])
        # No seleccionados se preservan exactamente (canónico v1, legacy
        # plano, ajeno con prioridad y elemento inactivo).
        self.assertEqual(
            elems["pkg001"]["storePaths"],
            [str(next(Path(p) for p in [
                json.loads(before_manifest)["elements"]["pkg001"]["storePaths"][0]]))])
        self.assertIn("termux-pkg002", elems)
        self.assertIn("termux-pkg003", elems)
        self.assertEqual(elems["custom"]["priority"], 10)
        self.assertFalse(elems["termux-inactive"].get("active", True))

        # Idempotencia de la misma selección.
        self.clear_log()
        again = self.run_migrate("--dry-run", "--json",
                                  "--target-recipe-version", "4",
                                  "--package", "pkg000")
        self.assertFalse(json.loads(again.stdout)["changed"])
        self.assertEqual(
            [e for e in self.log_entries()
             if e.get("cmd") in ("profile add", "profile remove")], [])

        # Migración del resto del universo Termux: reemplaza canónico v1
        # pkg001 y canoniza pkg002/pkg003; hello/neovim (v1 en catálogo)
        # permanecen v1.
        self.run_migrate("--json", "--target-recipe-version", "4")
        elems = self.profile_json()["elements"]
        for i in range(4):
            apt = f"pkg{i:03d}"
            self.assertEqual(elems[apt]["attrPath"],
                             f"packages.{system}.{apt}")
            self.assertEqual(elems[apt]["storePaths"],
                             [fx["target_paths"][apt]])
            self.assertNotIn(f"termux-{apt}", elems)
        cat_doc = json.loads(
            (self.flake_dir / "catalog.json").read_text())
        for attr in ("hello", "neovim"):
            self.assertEqual(cat_doc["packages"][attr].get("recipeVersion", 1),
                             1)
            self.assertEqual(elems[attr]["storePaths"],
                             [cat_doc["packages"][attr]["outPath"]])
        self.assertEqual(elems["custom"]["priority"], 10)
        self.assertEqual(elems["custom"]["storePaths"], [fx["custom"]])
        self.assertFalse(elems["termux-inactive"].get("active", True))
        self.assertEqual(elems["termux-inactive"]["storePaths"],
                         [fx["inactive"]])
        self.clear_log()
        final = self.run_migrate("--dry-run", "--json",
                                  "--target-recipe-version", "4")
        self.assertFalse(json.loads(final.stdout)["changed"])
        self.assertEqual(
            [e for e in self.log_entries()
             if e.get("cmd") in ("profile add", "profile remove")], [])

    def test_rechaza_receta_objetivo_no_disponible_o_paquete_ausente(self):
        self.make_generation_profile()
        before = self.link_text()
        r = self.run_migrate("--dry-run", "--json",
                              "--target-recipe-version", "4",
                              "--package", "hello", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("recipeVersion", r.stderr)
        self.assertEqual(self.link_text(), before)
        r = self.run_migrate("--dry-run", "--json", "--package",
                              "no-existe", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ausente del catálogo", r.stderr)
        self.assertEqual(self.link_text(), before)
        self.assertEqual(
            [e for e in self.log_entries()
             if e.get("cmd") in ("profile add", "profile remove")], [])

    def test_plan_obsoleto_y_mutacion_competidora_se_rechazan(self):
        self.make_generation_profile()
        plan_path = self.base / "saved-plan.json"
        self.run_migrate("--dry-run", "--json",
                          "--target-recipe-version", "4",
                          "--package", "pkg000", "--plan-out",
                          str(plan_path))
        self.assertTrue(plan_path.is_file())
        before = self.link_text()
        # Mutación competidora del perfil tras planificar.
        manifest = json.loads((self.gen1 / "manifest.json").read_text())
        manifest["elements"]["pkg001"]["priority"] = 8
        (self.gen1 / "manifest.json").write_text(
            json.dumps(manifest, sort_keys=True) + "\n")
        r = self.run_migrate("--apply-plan", str(plan_path), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cambió desde el plan", r.stderr)
        self.assertEqual(self.link_text(), before)
        self.assertEqual(
            [e for e in self.log_entries()
             if e.get("cmd") in ("profile add", "profile remove")], [])

        # Restaurar el manifiesto y mutar el catálogo objetivo tras planificar.
        self.setUp()
        self.make_generation_profile()
        plan_path = self.base / "saved-plan2.json"
        self.run_migrate("--dry-run", "--json",
                          "--target-recipe-version", "4",
                          "--package", "pkg000", "--plan-out",
                          str(plan_path))
        cat = self.conf / "catalog.tsv"
        cat.write_text(cat.read_text() + "nuevo\\t1.0\\t/store/x\\n")
        before = self.link_text()
        r = self.run_migrate("--apply-plan", str(plan_path), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cambió desde el plan", r.stderr)
        self.assertEqual(self.link_text(), before)

    def test_acquiere_locks_antes_de_leer_perfil(self):
        self.make_generation_profile()
        lock = self.profiles / "default.lock"
        ready = self.base / "lock.ready"
        holder = subprocess.Popen(
            ["bash", "-c",
             f"exec 8>>'{lock}'; flock 8; touch '{ready}'; sleep 2"])
        try:
            for _ in range(100):
                if ready.is_file():
                    break
                time.sleep(0.05)
            self.assertTrue(ready.is_file())
            t0 = time.monotonic()
            r = self.run_migrate("--dry-run", "--json",
                                  "--package", "pkg000")
            elapsed = time.monotonic() - t0
            self.assertTrue(json.loads(r.stdout)["ok"])
            self.assertGreaterEqual(
                elapsed, 1.0,
                f"migrate-profile no esperó al lock del perfil ({elapsed:.2f}s)")
        finally:
            holder.wait(timeout=10)

    def test_rollback_restaura_generacion_completa_sin_tocar_snapshots(self):
        fx = self.make_generation_profile()
        system = "x86_64-android"
        sid1 = "1" * 64
        sid2 = "2" * 64
        snap1 = self.conf / "snapshots" / sid1
        snap1.mkdir(parents=True)
        # Mover el flake actual a la generación content-addressed sid1.
        shutil.move(str(self.flake_dir), str(snap1 / "termux-flake"))
        (self.conf / "current").rmdir()
        (self.conf / "current").symlink_to(f"snapshots/{sid1}")
        shutil.copyfile(self.conf / "catalog.tsv", snap1 / "catalog.tsv")
        (snap1 / "catalog.tsv.sig").write_text("firma-catalogo-sid1\n")
        (snap1 / "termux-flake.tar.gz").write_bytes(b"flake-tar-sid1")
        (snap1 / "termux-flake.tar.gz.sig").write_text("firma-flake-sid1\n")
        (snap1 / "snapshot.json").write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "snapshot": sid1,
            "components": {
                "catalog.tsv": {"sha256": "a" * 64, "size": 1},
                "catalog.tsv.sig": {"sha256": "b" * 64, "size": 1},
                "termux-flake.tar.gz": {"sha256": "c" * 64, "size": 1},
                "termux-flake.tar.gz.sig": {"sha256": "d" * 64, "size": 1},
            }}, sort_keys=True) + "\n")
        (snap1 / "snapshot.json.sig").write_text("firma-snapshot-sid1\n")
        (self.conf / "catalog.tsv").unlink()
        (self.conf / "catalog.tsv").symlink_to("current/catalog.tsv")
        (self.conf / "catalog.tsv.sig").symlink_to("current/catalog.tsv.sig")
        shutil.copytree(snap1 / "termux-flake", self.conf / "termux-flake")
        (self.conf / "flake-registry.json").write_text(
            json.dumps({"version": 2, "flakes": [
                {"from": {"type": "indirect", "id": "termux"},
                 "to": {"type": "path",
                        "path": str(self.conf / "termux-flake")}}]}) + "\n")
        (self.conf / "recipe-v4-toolchain.json").write_text(
            "toolchain-sid1\n")
        (self.conf / "recipe-v4-toolchain-seed.json").write_text(
            "seed-sid1\n")
        (self.conf / "nix.conf").write_text(
            "substituters = https://sid1.invalid/cache\n")
        (self.prefix / "etc" / "nix").mkdir(parents=True, exist_ok=True)
        (self.prefix / "etc" / "nix" / "nix.conf").write_text(
            "substituters = https://sid1.invalid/etc\n")
        act = self.state / "activation.current"
        act.write_text(str(self.gen1) + "\n")
        act_j = self.state / "activation.tsv"
        act_j.write_text("journal-sid1\n")
        snap1_hashes = {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(snap1.rglob("*")) if p.is_file()}
        before_link = self.link_text()

        self.run_migrate("--json", "--target-recipe-version", "4")
        backups = sorted((self.state / "profile-migrations").iterdir())
        self.assertEqual(len(backups), 1)
        bak = backups[0]
        self.assertIn("dir-sync\t", (bak / "state.tsv").read_text())
        # El snapshot content-addressed no se modificó durante el respaldo.
        for path, digest in snap1_hashes.items():
            self.assertEqual(
                hashlib.sha256(Path(path).read_bytes()).hexdigest(), digest)

        # Simular una actualización posterior a sid2 en todos los punteros.
        snap2 = self.conf / "snapshots" / sid2
        (snap2 / "termux-flake").mkdir(parents=True)
        (snap2 / "termux-flake" / "flake.nix").write_text("v2\n")
        (snap2 / "catalog.tsv").write_text("nuevo\t2.0\t/store/nuevo\n")
        (snap2 / "catalog.tsv.sig").write_text("firma-catalogo-sid2\n")
        (snap2 / "snapshot.json").write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "snapshot": sid2,
            "components": {}}, sort_keys=True) + "\n")
        (snap2 / "snapshot.json.sig").write_text("firma-snapshot-sid2\n")
        tmpcur = self.conf / ".current.tmp"
        tmpcur.symlink_to(f"snapshots/{sid2}")
        os.replace(tmpcur, self.conf / "current")
        shutil.rmtree(self.conf / "termux-flake")
        shutil.copytree(snap2 / "termux-flake", self.conf / "termux-flake")
        (self.conf / "flake-registry.json").write_text(
            json.dumps({"version": 2, "flakes": [
                {"from": {"type": "indirect", "id": "termux"},
                 "to": {"type": "path",
                        "path": str(self.conf / "termux-flake")}}],
                "generation": "sid2"}) + "\n")
        (self.conf / "recipe-v4-toolchain.json").write_text(
            "toolchain-sid2\n")
        (self.conf / "recipe-v4-toolchain-seed.json").write_text(
            "seed-sid2\n")
        (self.conf / "nix.conf").write_text(
            "substituters = https://sid2.invalid/cache\n")
        (self.prefix / "etc" / "nix" / "nix.conf").write_text(
            "substituters = https://sid2.invalid/etc\n")
        act.write_text("activacion-sid2\n")
        act_j.write_text("journal-sid2\n")
        snap2_hashes = {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(snap2.rglob("*")) if p.is_file()}

        res = self.run_migrate("--rollback", str(bak), "--json")
        self.assertTrue(json.loads(res.stdout)["ok"])
        self.assertEqual(self.link_text(), before_link)
        restored_elems = self.profile_json()["elements"]
        self.assertIn("pkg000", restored_elems)
        self.assertTrue(restored_elems["pkg000"]["storePaths"][0].endswith(
            "-termux-pkg000-1.0-x86_64"))
        self.assertIn("termux-pkg002", restored_elems)
        self.assertEqual(os.readlink(self.conf / "current"),
                         f"snapshots/{sid1}")
        self.assertEqual(
            (self.conf / "catalog.tsv").read_text(),
            (snap1 / "catalog.tsv").read_text())
        self.assertEqual((self.conf / "catalog.tsv.sig").read_text(),
                         "firma-catalogo-sid1\n")
        self.assertEqual(
            (self.conf / "termux-flake" / "flake.nix").read_text(), "{}\n")
        self.assertEqual((self.conf / "flake-registry.json").read_text(),
                         json.dumps({"version": 2, "flakes": [
                             {"from": {"type": "indirect", "id": "termux"},
                              "to": {"type": "path",
                                     "path": str(self.conf / "termux-flake")}}]}) + "\n")
        self.assertEqual((self.conf / "recipe-v4-toolchain.json").read_text(),
                         "toolchain-sid1\n")
        self.assertEqual(
            (self.conf / "recipe-v4-toolchain-seed.json").read_text(),
            "seed-sid1\n")
        self.assertEqual((self.conf / "nix.conf").read_text(),
                         "substituters = https://sid1.invalid/cache\n")
        self.assertEqual(
            (self.prefix / "etc" / "nix" / "nix.conf").read_text(),
            "substituters = https://sid1.invalid/etc\n")
        self.assertEqual(act.read_text(), str(self.gen1) + "\n")
        self.assertEqual(act_j.read_text(), "journal-sid1\n")
        # Ninguno de los dos snapshots content-addressed fue sobrescrito.
        for path, digest in snap1_hashes.items():
            self.assertEqual(
                hashlib.sha256(Path(path).read_bytes()).hexdigest(), digest)
        for path, digest in snap2_hashes.items():
            self.assertEqual(
                hashlib.sha256(Path(path).read_bytes()).hexdigest(), digest)

        # Rollback repetido es idempotente.
        res2 = self.run_migrate("--rollback", str(bak), "--json")
        self.assertTrue(json.loads(res2.stdout)["ok"])
        self.assertEqual(os.readlink(self.conf / "current"),
                         f"snapshots/{sid1}")
        self.assertEqual(act.read_text(), str(self.gen1) + "\n")

    def test_transaccion_persistente_recupera_interrupcion_repetidamente(self):
        self.make_generation_profile()
        self.run_migrate("--json", "--target-recipe-version", "4")
        bak = sorted((self.state / "profile-migrations").iterdir())[0]
        old_target = (bak / "profile.target.before").read_text().strip()
        tx = self.state / ".profile-migrate.tx"
        tx.write_text(
            "kind=termux-nix-profile-migration\n"
            "phase=activating\n"
            f"backup={bak}\n"
            f"prev={old_target}\n"
            "target=\n")
        # Otra mutación debe quedar bloqueada mientras haya tx pendiente.
        blocked = self.run_raw("pkg", "install", "pkg000", check=False)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("migración de perfil pendiente", blocked.stderr)
        # --recover restaura perfil y metadatos y retira la tx.
        rec = self.run_migrate("--recover")
        self.assertFalse(tx.exists())
        elems = self.profile_json()["elements"]
        self.assertIn("pkg000", elems)
        self.assertTrue(elems["pkg000"]["storePaths"][0].endswith(
            "-termux-pkg000-1.0-x86_64"))
        self.assertIn("termux-pkg002", elems)
        self.assertIn("rolled-back\t", (bak / "phases.tsv").read_text())
        # Repetir recover no falla ni altera nada.
        self.run_migrate("--recover")
        self.assertIn("pkg000", self.profile_json()["elements"])

    def test_fallo_en_activacion_deja_tx_recuperable(self):
        self.make_generation_profile()
        good = self.engine.read_text(encoding="utf-8")
        self.engine.write_text("#!/bin/sh\\nexit 1\\n", encoding="utf-8")
        self.engine.chmod(0o755)
        r = self.run_migrate("--target-recipe-version", "4", check=False)
        self.assertNotEqual(r.returncode, 0)
        tx = self.state / ".profile-migrate.tx"
        self.assertTrue(tx.is_file(),
                        "la tx durable debe quedar para recuperar")
        self.engine.write_text(good, encoding="utf-8")
        self.engine.chmod(0o755)
        self.run_migrate("--recover")
        self.assertFalse(tx.exists())
        elems = self.profile_json()["elements"]
        self.assertIn("pkg000", elems)
        self.assertTrue(elems["pkg000"]["storePaths"][0].endswith(
            "-termux-pkg000-1.0-x86_64"))
        self.assertIn("termux-pkg002", elems)
        # Una migración posterior funciona normalmente.
        self.run_migrate("--json", "--target-recipe-version", "4")
        self.assertIn("pkg000", self.profile_json()["elements"])


if __name__ == "__main__":
    unittest.main()
