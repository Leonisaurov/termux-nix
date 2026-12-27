#!/usr/bin/env python3
"""Cualificación funcional de paridad de perfiles Flake/biblioteca.

Dos modos:
  bootstrap  verifica el perfil sembrado por build-bootstrap.sh (semillas
             canónicas + propios), ejecuta el comando exacto
             `nix profile add termux#fish`, comprueba idempotencia, quita y
             reinstala fish, audita bc/flex/libarchive y evalúa Vim.
  empty      parte de un HOME/perfil aislado vacío: `nix profile add
             termux#fish` de verdad, repetición, remove/readd, luego
             bc/flex/libarchive y (con --install-vim) instala Vim construyendo
             el wrapper de reparación y verifica el cierre con libsodium.

No toca el perfil por defecto del usuario si se le pasa un --home aislado
(modo empty) o en modo bootstrap un HOME temporal con .nix-profile apuntando
al perfil del bootstrap.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

OWN_KEYS = {"nix", "libblake3-termux", "termux-nix"}


class Qualifier:
    def __init__(self, args) -> None:
        self.args = args
        self.prefix = Path(args.prefix)
        self.arch = args.arch
        self.system = f"{self.arch}-android"
        self.home = Path(args.home).resolve()
        self.flake_dir = Path(args.flake_dir or
                              (self.prefix / "nix" / "etc" / "termux-flake"))
        self.catalog_tsv = Path(args.catalog_tsv or
                                (self.prefix / "nix" / "etc" / "catalog.tsv"))
        self.checks: list[str] = []
        self.identities: dict[str, dict] = {}
        self.facts: dict[str, object] = {}
        self.report_path = Path(args.report) if args.report else None
        self.env = os.environ.copy()
        self.env["HOME"] = str(self.home)
        self.env["NIX_STORE_DIR"] = str(self.prefix / "nix" / "store")
        self.env["NIX_STATE_DIR"] = str(self.prefix / "nix" / "var" / "nix")
        self.env["NIX_LOG_DIR"] = str(self.prefix / "nix" / "var" / "log" / "nix")
        if args.nix_conf_dir:
            self.env["NIX_CONF_DIR"] = str(Path(args.nix_conf_dir))
        self.env.pop("NIX_PROFILE", None)
        self.profile_link: Path | None = None

    # ---- utilidades ----
    def ok(self, msg: str) -> None:
        self.checks.append(msg)
        print(f"OK: {msg}", flush=True)

    def fail(self, msg: str) -> None:
        raise SystemExit(f"FAIL: {msg}")

    def run(self, cmd: list[str], *, timeout: int = 1200,
            expect_rc: int | None = 0) -> subprocess.CompletedProcess:
        proc = subprocess.run(cmd, env=self.env, text=True,
                              capture_output=True, timeout=timeout)
        if expect_rc is not None and proc.returncode != expect_rc:
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-4000:]
            self.fail(f"comando rc={proc.returncode}: {' '.join(cmd)}\n{tail}")
        return proc

    def sha256(self, path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    # ---- flake / catálogo ----
    def load_flake(self) -> None:
        catalog_json = self.flake_dir / "catalog.json"
        if not catalog_json.is_file():
            self.fail(f"falta {catalog_json}")
        data = json.loads(catalog_json.read_text(encoding="utf-8"))
        if data.get("arch") != self.arch or data.get("system") != self.system:
            self.fail("catalog.json arch/system no coincide con --arch")
        self.flake_data = data
        self.pkgs = data["packages"]
        self.by_apt: dict[str, dict] = {}
        for attr, p in self.pkgs.items():
            apt = p.get("aptName")
            if isinstance(apt, str):
                self.by_apt[apt] = p
        rows = {}
        for line in self.catalog_tsv.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                self.fail(f"catalog.tsv fila inválida: {line!r}")
            rows[parts[0]] = (parts[1], parts[2])
        self.catalog_rows = rows
        version_mismatches = []
        for apt, p in self.by_apt.items():
            if apt not in rows:
                self.fail(f"catalog.tsv no publica {apt!r}")
            ver, out = rows[apt]
            if out != p["outPath"]:
                self.fail(f"catalog.tsv outPath difiere del flake para {apt!r}")
            if ver != p["version"]:
                version_mismatches.append(apt)
        if version_mismatches and self.args.strict_catalog:
            self.fail("catalog.tsv versión difiere del flake: "
                      + ", ".join(sorted(version_mismatches)[:10]))
        if version_mismatches:
            print(f"WARN: catalog.tsv con {len(version_mismatches)} versiones "
                  f"distintas del flake (no semillas auditadas): "
                  f"{', '.join(sorted(version_mismatches)[:10])}", flush=True)
        self.facts["catalog_version_mismatches"] = sorted(version_mismatches)
        self.ok(f"flake y catalog.tsv coherentes en outPath: "
                f"{len(self.pkgs)} paquetes")

    def pkg(self, apt: str) -> dict:
        p = self.by_apt.get(apt)
        if p is None:
            self.fail(f"paquete ausente del flake: {apt!r}")
        return p

    def attr_path(self, apt: str) -> str:
        return f"packages.{self.system}.{self.pkg(apt)['attr']}"

    def load_seeds(self) -> list[str]:
        seed_file = Path(self.args.seeds_file)
        seeds = []
        for line in seed_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            seeds.append(line.split()[0])
        if "python" not in seeds:
            seeds.append("python")
        seen = set()
        out = []
        for s in seeds:
            if s not in seen:
                seen.add(s)
                out.append(s)
        return out

    # ---- perfil ----
    def setup_home(self) -> None:
        if self.args.mode == "bootstrap":
            profile = self.prefix / "nix" / "var" / "nix" / "profiles" / "default"
            if not (profile.exists() or profile.is_symlink()):
                self.fail(f"perfil default del bootstrap ausente: {profile}")
            self.home.mkdir(parents=True, exist_ok=True)
            link = self.home / ".nix-profile"
            if link.exists() or link.is_symlink():
                self.fail(f"HOME de cualificación no está limpio: {link}")
            link.symlink_to(profile)
            self.profile_link = profile
        else:
            if self.home.exists() and any(self.home.iterdir()):
                self.fail(f"HOME aislado debe estar vacío: {self.home}")
            self.home.mkdir(parents=True, exist_ok=True)
            self.profile_link = None

    def current_profile_link(self) -> Path:
        if self.profile_link is None:
            link = self.home / ".nix-profile"
            if not link.is_symlink():
                self.fail(f"nix no creó {link} tras profile add")
            target = os.readlink(link)
            p = Path(target)
            if not p.is_absolute():
                p = (self.home / p).resolve()
            self.profile_link = p
        return self.profile_link

    def manifest_path(self) -> Path:
        link = self.current_profile_link()
        resolved = link.resolve()
        manifest = resolved / "manifest.json"
        if not manifest.is_file():
            self.fail(f"manifest.json ausente en perfil: {manifest}")
        return manifest

    def manifest(self) -> tuple[dict, str]:
        path = self.manifest_path()
        raw = path.read_bytes()
        data = json.loads(raw)
        if data.get("version") != 3 or not isinstance(data.get("elements"), dict):
            self.fail("manifest.json no es v3")
        return data, hashlib.sha256(raw).hexdigest()

    def generation_count(self) -> int:
        link = self.current_profile_link()
        parent = link.parent
        prefix = link.name + "-"
        return sum(1 for p in parent.iterdir()
                   if p.name.startswith(prefix) and p.name.endswith("-link"))

    def check_flake_element(self, apt: str, el: dict, name: str) -> None:
        p = self.pkg(apt)
        if not isinstance(el, dict):
            self.fail(f"elemento {name} inválido")
        if not el.get("active", True):
            self.fail(f"elemento {name} inactivo")
        if el.get("storePaths") != [p["outPath"]]:
            self.fail(f"storePaths de {name} difiere: "
                      f"{el.get('storePaths')} != {[p['outPath']]}")
        if el.get("attrPath") != self.attr_path(apt):
            self.fail(f"attrPath de {name} inesperado: {el.get('attrPath')!r}")
        if el.get("originalUrl") not in ("flake:termux", "termux"):
            self.fail(f"originalUrl de {name} inesperado: "
                      f"{el.get('originalUrl')!r}")
        url = str(el.get("url", ""))
        if not url.startswith("path:" + str(self.flake_dir)):
            self.fail(f"url de {name} no apunta al flake local: {url!r}")

    def verify_bootstrap_manifest(self, data: dict) -> dict:
        elements = data["elements"]
        seeds = self.load_seeds()
        by_attr: dict[str, tuple[str, dict]] = {}
        for name, el in elements.items():
            if not isinstance(el, dict):
                self.fail(f"elemento inválido: {name}")
            attr_path = str(el.get("attrPath") or "")
            if not attr_path:
                continue
            attr = attr_path.rsplit(".", 1)[-1]
            if attr in by_attr:
                self.fail(f"attr duplicado en perfil: {attr}")
            by_attr[attr] = (name, el)
        for apt in seeds:
            attr = self.pkg(apt)["attr"]
            found = by_attr.get(attr)
            if found is None:
                self.fail(f"semilla ausente del perfil: {apt}")
            self.check_flake_element(apt, found[1], found[0])
        extra_attrs = sorted(set(by_attr) -
                             {self.pkg(a)["attr"] for a in seeds})
        if extra_attrs:
            self.fail(f"attrs extra en perfil: {extra_attrs}")
        own = {}
        for name, el in elements.items():
            if not isinstance(el, dict) or el.get("attrPath"):
                continue
            paths = el.get("storePaths") or []
            if len(paths) != 1:
                self.fail(f"elemento propio con storePaths inesperado: {name}: {paths}")
            if name in own:
                self.fail(f"elemento propio duplicado: {name}")
            own[name] = paths[0]
        if set(own) != OWN_KEYS:
            self.fail(f"elementos propios inesperados: {sorted(own)}")
        for name, path in own.items():
            if not os.path.isdir(path):
                self.fail(f"store path propio ausente: {name} ({path})")
        expected_total = len(seeds) + len(OWN_KEYS)
        if len(elements) != expected_total:
            self.fail(f"total de elementos {len(elements)} != {expected_total}")
        return {"seeds": len(seeds), "own": own}

    # ---- acciones Nix ----
    def nix_profile_add(self, *installables: str, timeout: int = 1800,
                        expect_rc: int | None = 0):
        cmd = ["nix", "profile", "add", *installables]
        proc = self.run(cmd, timeout=timeout, expect_rc=expect_rc)
        return proc

    def nix_profile_remove(self, name: str):
        return self.run(["nix", "profile", "remove", name])

    def eval_out(self, apt: str, attr: str = "outPath") -> str:
        p = self.pkg(apt)
        expr = f"termux#packages.{self.system}.{p['attr']}.{attr}"
        proc = self.run(["nix", "eval", "--raw", expr], timeout=300)
        return proc.stdout.strip()

    def eval_drv(self, apt: str) -> str:
        return self.eval_out(apt, "drvPath")

    def assert_store_path(self, label: str, out: str) -> None:
        if not out.startswith(str(self.prefix / "nix" / "store") + "/"):
            self.fail(f"{label}: outPath fuera del store: {out}")
        if not os.path.exists(out):
            self.fail(f"{label}: store path ausente: {out}")

    def closure_paths(self, path: str) -> list[str]:
        proc = self.run(["nix-store", "--query", "--requisites", path],
                        timeout=300)
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    def transitive_paths(self, apt: str) -> dict[str, str]:
        """outPaths del cierre declarado en catalog.json para `apt`."""
        out: dict[str, str] = {}
        stack = [apt]
        while stack:
            cur = stack.pop()
            if cur in out:
                continue
            p = self.pkg(cur)
            out[cur] = p["outPath"]
            for dep_attr in p.get("deps") or []:
                dep = self.pkgs.get(dep_attr)
                if not isinstance(dep, dict):
                    self.fail(f"{cur}: dep {dep_attr!r} ausente del flake")
                stack.append(dep["aptName"])
        return out

    def audit_package(self, apt: str, *, in_manifest: bool = True) -> None:
        p = self.pkg(apt)
        data, _ = self.manifest()
        elements = data["elements"]
        hits = [el for el in elements.values()
                if isinstance(el, dict)
                and str(el.get("attrPath") or "").endswith("." + p["attr"])]
        if in_manifest:
            if len(hits) != 1:
                self.fail(f"{apt}: se esperaba un elemento en perfil, hay {len(hits)}")
            self.check_flake_element(apt, hits[0], apt)
        expected_out = p["outPath"]
        self.assert_store_path(apt, expected_out)
        row_ver, row_out = self.catalog_rows[apt]
        if row_ver != p["version"] or row_out != expected_out:
            self.fail(f"{apt}: catalog.tsv no coincide con flake")
        evaluated = self.eval_out(apt)
        if evaluated != expected_out:
            self.fail(f"{apt}: eval outPath {evaluated} != {expected_out}")
        closure = set(self.closure_paths(expected_out))
        for dep, dep_out in self.transitive_paths(apt).items():
            if dep_out not in closure:
                self.fail(f"{apt}: cierre sin {dep} ({dep_out})")
            if not os.path.exists(dep_out):
                self.fail(f"{apt}: store path de {dep} ausente: {dep_out}")
        self.identities[apt] = {
            "attr": p["attr"],
            "attrPath": self.attr_path(apt),
            "version": p["version"],
            "outPath": p["outPath"],
            "drvPath": p["drvPath"],
            "publishedDrvPath": p["publishedDrvPath"],
            "deps": [self.pkgs[d]["aptName"] for d in p.get("deps") or []],
            "closureCount": len(closure),
        }
        print(f"IDENTITY {apt}: out={expected_out} "
              f"drv={p['drvPath']} publishedDrv={p['publishedDrvPath']} "
              f"version={p['version']} closure={len(closure)}", flush=True)
        self.ok(f"audit {apt}: identidad canónica, eval, catálogo y cierre")

    def check_profile_lifecycle(self, *, seeded: bool) -> None:
        # 1) añadido repetido idempotente
        before_data, before_sha = self.manifest()
        before_target = self.current_profile_link().resolve()
        before_gens = self.generation_count()
        proc = self.nix_profile_add("termux#fish", expect_rc=None)
        if proc.returncode != 0:
            self.fail(f"nix profile add termux#fish falló:\n"
                      f"{proc.stderr[-3000:]}")
        if "already added" not in (proc.stderr + proc.stdout).lower():
            self.fail("nix profile add termux#fish no reportó 'already added'")
        after_data, after_sha = self.manifest()
        if after_sha != before_sha:
            self.fail("adición repetida de fish modificó el manifest")
        after_target = self.current_profile_link().resolve()
        if after_target != before_target:
            link = self.current_profile_link()
            links = sorted(p.name + " -> " + os.readlink(p)
                           for p in link.parent.iterdir()
                           if p.is_symlink()
                           and p.name.startswith(link.name + "-"))
            self.fail(
                f"adición repetida cambió la generación activa: "
                f"{before_target} -> {after_target}; "
                f"enlaces={links}; "
                f"stdout={proc.stdout[-1000:]!r} "
                f"stderr={proc.stderr[-1000:]!r}")
        if self.generation_count() != before_gens:
            self.fail(f"adición repetida creó una generación nueva "
                      f"({before_gens} -> {self.generation_count()}); "
                      f"stdout={proc.stdout[-1000:]!r} "
                      f"stderr={proc.stderr[-1000:]!r}")
        self.ok("nix profile add termux#fish repetido es idempotente "
                "(manifest byte-idéntico, sin nueva generación)")
        self.facts["manifest_sha_after_repeat"] = after_sha

        # segunda repetición explícita
        proc2 = self.nix_profile_add("termux#fish", expect_rc=None)
        if proc2.returncode != 0:
            self.fail("segunda adición repetida de fish falló")
        if self.manifest()[1] != after_sha:
            self.fail("segunda adición repetida modificó el manifest")
        self.ok("segunda adición repetida de fish sigue siendo idempotente")

        # 2) remove fish
        self.nix_profile_remove("fish")
        removed_data, removed_sha = self.manifest()
        fish_key = self.pkg("fish")["attr"]
        remaining_attrs = {str(el.get("attrPath") or "").rsplit(".", 1)[-1]
                           for el in removed_data["elements"].values()
                           if isinstance(el, dict) and el.get("attrPath")}
        if fish_key in remaining_attrs:
            self.fail("fish sigue en el manifest tras remove fish")
        if len(removed_data["elements"]) != len(after_data["elements"]) - 1:
            self.fail("remove fish no redujo el perfil en un elemento")
        self.assert_store_path("fish tras remove", self.pkg("fish")["outPath"])
        self.ok("nix profile remove fish elimina solo fish y conserva el store")
        self.facts["manifest_sha_after_remove"] = removed_sha

        # 3) reinstalar fish con el comando exacto
        gens_after_remove = self.generation_count()
        self.nix_profile_add("termux#fish")
        readd_data, readd_sha = self.manifest()
        fish_els = [el for el in readd_data["elements"].values()
                    if isinstance(el, dict)
                    and str(el.get("attrPath") or "").endswith(
                        "." + self.pkg("fish")["attr"])]
        if len(fish_els) != 1:
            self.fail("fish no quedó reinstalado exactamente una vez")
        self.check_flake_element("fish", fish_els[0], "fish")
        if self.generation_count() <= gens_after_remove:
            self.fail("reinstalar fish no creó una generación nueva")
        if seeded:
            self.verify_bootstrap_manifest(readd_data)
        self.ok("nix profile add termux#fish reinstala fish canónico")
        self.facts["manifest_sha_after_readd"] = readd_sha
        self.facts["profile_generation_store_path"] = str(
            self.current_profile_link().resolve())

    def install_and_check_vim(self) -> None:
        before_gens = self.generation_count()
        # Nunca --profile: se usa el HOME aislado (y su .nix-profile).
        self.nix_profile_add("termux#vim", timeout=3600)
        data, _ = self.manifest()
        vim = self.pkg("vim")
        hits = [el for el in data["elements"].values()
                if isinstance(el, dict)
                and str(el.get("attrPath") or "").endswith("." + vim["attr"])]
        if len(hits) != 1:
            self.fail(f"elemento vim en perfil inesperado: {len(hits)}")
        el = hits[0]
        if not el.get("active", True):
            self.fail("elemento vim inactivo")
        if el.get("attrPath") != self.attr_path("vim"):
            self.fail(f"attrPath de vim inesperado: {el.get('attrPath')!r}")
        if el.get("originalUrl") not in ("flake:termux", "termux"):
            self.fail(f"originalUrl de vim inesperado: {el.get('originalUrl')!r}")
        if not str(el.get("url", "")).startswith("path:" + str(self.flake_dir)):
            self.fail(f"url de vim no apunta al flake local: {el.get('url')!r}")
        repair_paths = el.get("storePaths") or []
        if len(repair_paths) != 1:
            self.fail(f"storePaths de vim inesperado: {repair_paths}")
        repair = repair_paths[0]
        if "-termux-repair" not in repair:
            self.fail(f"vim no quedó como wrapper termux-repair: {repair}")
        self.assert_store_path("vim repair", repair)
        evaluated = self.eval_out("vim")
        if evaluated != repair:
            self.fail(f"eval vim.outPath {evaluated} != perfil {repair}")
        evaled_drv = self.eval_drv("vim")
        if "-termux-repair.drv" not in evaled_drv:
            self.fail(f"drv de vim no es wrapper repair: {evaled_drv}")
        base_vim = vim["outPath"]
        row_ver, row_out = self.catalog_rows["vim"]
        if row_ver != vim["version"] or row_out != base_vim:
            self.fail("catalog.tsv de vim no coincide con el flake base")
        if not os.path.exists(base_vim):
            self.fail(f"store path base de vim ausente: {base_vim}")
        wrapper = Path(repair) / "bin" / "vim"
        if not wrapper.is_file() or not os.access(wrapper, os.X_OK):
            self.fail(f"wrapper de vim no ejecutable: {wrapper}")
        first = wrapper.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        if not first.startswith("#!/"):
            self.fail(f"wrapper de vim sin shebang: {first!r}")
        libsodium_out = self.pkg("libsodium")["outPath"]
        self.assert_store_path("libsodium", libsodium_out)
        closure = set(self.closure_paths(repair))
        if libsodium_out not in closure:
            self.fail("cierre de Vim sin libsodium canónico: " + libsodium_out)
        missing = [p for p in closure if not os.path.exists(p)]
        if missing:
            self.fail("cierre de Vim con paths ausentes: " + ", ".join(missing[:5]))
        self.audit_package("libsodium", in_manifest=False)
        if self.generation_count() <= before_gens:
            self.fail("instalar Vim no creó una generación nueva")
        self.identities["vim"] = {
            "attrPath": self.attr_path("vim"),
            "baseOutPath": base_vim,
            "repairOutPath": repair,
            "repairDrvPath": evaled_drv,
            "libsodiumOutPath": libsodium_out,
            "closureCount": len(closure),
            "wrapperShebang": first,
        }
        print(f"IDENTITY vim: base={base_vim} repair={repair} "
              f"drv={evaled_drv} libsodium={libsodium_out} "
              f"closure={len(closure)} shebang={first}", flush=True)
        self.ok("nix profile add termux#vim construye termux-repair y su "
                "cierre contiene libsodium canónico")

    def run_bootstrap_mode(self) -> None:
        data, sha = self.manifest()
        summary = self.verify_bootstrap_manifest(data)
        self.facts["manifest_sha_initial"] = sha
        self.ok(f"perfil bootstrap verificado: {summary['seeds']} semillas + "
                f"3 propios ({len(data['elements'])} elementos)")
        # Auditoría de identidades nombradas antes del ciclo de vida.
        for apt in ("fish", "bc", "flex", "libarchive", "libsodium"):
            self.audit_package(apt)
        # Vim en CI solo se evalúa (el wrapper no se ejecuta en Linux x86_64
        # para targets Android; la instalación real se valida en Android).
        vim = self.pkg("vim")
        vim_out = self.eval_out("vim")
        vim_drv = self.eval_drv("vim")
        if "-termux-repair" not in vim_out or "-termux-repair.drv" not in vim_drv:
            self.fail(f"eval de Vim no devuelve wrapper repair: {vim_out}")
        self.identities["vim-eval"] = {
            "baseOutPath": vim["outPath"],
            "repairOutPath": vim_out,
            "repairDrvPath": vim_drv,
            "attrPath": self.attr_path("vim"),
        }
        print(f"IDENTITY vim-eval: base={vim['outPath']} repair={vim_out} "
              f"drv={vim_drv}", flush=True)
        self.ok("eval termux#vim devuelve el wrapper termux-repair")
        self.check_profile_lifecycle(seeded=True)
        # Reauditar tras reinstalar fish.
        for apt in ("fish", "bc", "flex", "libarchive", "libsodium"):
            self.audit_package(apt)

    def run_empty_mode(self) -> None:
        # Primer comando exacto sobre perfil vacío.
        self.nix_profile_add("termux#fish")
        data, sha = self.manifest()
        elements = data["elements"]
        if len(elements) != 1:
            self.fail(f"perfil vacío tras añadir fish tiene {len(elements)} elementos")
        fish_el = next(iter(elements.values()))
        self.check_flake_element("fish", fish_el, "fish")
        self.ok("nix profile add termux#fish crea perfil canónico desde vacío")
        self.facts["manifest_sha_initial"] = sha
        self.audit_package("fish")
        self.check_profile_lifecycle(seeded=False)
        # Añadir el resto de auditoría en una sola transacción.
        self.nix_profile_add("termux#bc", "termux#flex", "termux#libarchive")
        data, _ = self.manifest()
        if len(data["elements"]) != 4:
            self.fail(f"perfil tras añadir bc/flex/libarchive tiene "
                      f"{len(data['elements'])} elementos")
        for apt in ("bc", "flex", "libarchive"):
            self.audit_package(apt)
        self.audit_package("fish")
        if self.args.install_vim:
            self.install_and_check_vim()
        else:
            vim = self.pkg("vim")
            vim_out = self.eval_out("vim")
            vim_drv = self.eval_drv("vim")
            if "-termux-repair" not in vim_out:
                self.fail(f"eval vim no devuelve repair: {vim_out}")
            self.identities["vim-eval"] = {
                "baseOutPath": vim["outPath"],
                "repairOutPath": vim_out,
                "repairDrvPath": vim_drv,
            }
            self.ok("eval termux#vim devuelve wrapper repair (instalación "
                    "omitida en este entorno)")

    def qualify(self) -> int:
        self.load_flake()
        self.setup_home()
        if self.args.mode == "bootstrap":
            self.run_bootstrap_mode()
        else:
            self.run_empty_mode()
        self.facts["profile_store_path"] = str(
            self.current_profile_link().resolve())
        self.facts["generation_count"] = self.generation_count()
        self.facts["identities"] = self.identities
        self.facts["checks"] = self.checks
        if self.report_path:
            self.report_path.parent.mkdir(parents=True, exist_ok=True)
            self.report_path.write_text(
                json.dumps(self.facts, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        print(f"QUALIFY OK: {len(self.checks)} comprobaciones "
              f"(mode={self.args.mode}, arch={self.arch})", flush=True)
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["bootstrap", "empty"], required=True)
    ap.add_argument("--prefix", default="/data/data/com.termux/files/usr")
    ap.add_argument("--arch", required=True, choices=["x86_64", "aarch64"])
    ap.add_argument("--home", required=True)
    ap.add_argument("--flake-dir", default=None)
    ap.add_argument("--catalog-tsv", default=None)
    ap.add_argument("--seeds-file",
                    default=str(Path(__file__).resolve().parents[1] /
                                "scripts" / "system-seeds.txt"))
    ap.add_argument("--nix-conf-dir", default=None)
    ap.add_argument("--install-vim", action="store_true")
    ap.add_argument("--strict-catalog", action="store_true")
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)
    q = Qualifier(args)
    try:
        return q.qualify()
    except SystemExit as exc:
        # Dejar reporte parcial para diagnóstico si se pidió.
        if q.report_path and not q.report_path.exists():
            q.facts["error"] = str(exc)
            q.facts["identities"] = q.identities
            q.facts["checks"] = q.checks
            try:
                q.report_path.parent.mkdir(parents=True, exist_ok=True)
                q.report_path.write_text(
                    json.dumps(q.facts, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
            except OSError:
                pass
        raise


if __name__ == "__main__":
    sys.exit(main())
