#!/usr/bin/env python3
"""Genera un flake Nix perezoso a partir del catálogo Termux-Nix.

El catálogo publicado son store paths de derivaciones input-addressed
construidas en CI (``packages.json`` + ``catalog.tsv`` + binary cache firmada).
Reevaluar ``default.nix`` con ``builtins.fetchurl`` descargaría cada .deb
durante la evaluación (y ``nix search``/``nix flake show`` evaluarían las
~3000 derivaciones). Este generador reconstruye offline, en Python, el
contenido ATerm exacto de cada derivación original a partir de
``packages.json`` y emite un ``catalog.json`` con ese contenido.

El ``flake.nix`` expone cada paquete como un attrset de derivación cuyos
campos pesados (``drvPath``) son perezosos: ``builtins.toFile`` escribe el
.drv reconstruido en el store. Nix valida sus invariantes (nombre y output
paths) y lo usa para realizar la salida; como el store path de salida es el
mismo que el de la cache publicada, se sustituye sin compilar ni descargar
el .deb. ``nix search`` y ``nix flake show`` solo leen type/name/meta y no
fuerzan drvPath.

Validación: con ``--catalog-tsv`` solo se exponen los paquetes cuya salida
reconstruida coincide exactamente con el store path publicado en
catalog.tsv; el resto se lista en el informe de omisiones (catálogo en
sincronización o pendiente de construir). El `.drv` reconstruido se valida
contra el Deriver publicado de hello en tests y en el workflow
`flake-eval` (y `nix build` materializa el mismo outPath desde la cache).

Uso:
    scripts/gen-flake.py --packages-json packages.json --arch x86_64 \
        --catalog-tsv catalog.tsv --out-dir build/termux-flake \
        [--generated TIMESTAMP] [--report FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

PREFIX = "/data/data/com.termux/files/usr"
STORE_DIR = PREFIX + "/nix/store"
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"
SUPPORTED_ARCHES = ("x86_64", "aarch64")

# Binarios verificados de los paquetes canario (para meta.mainProgram y
# futuras apps). Solo se aplican si el paquete existe en el catálogo.
MAIN_PROGRAMS = {
    "hello": "hello",
    "python": "python3",
    "git": "git",
    "vim": "vim",
    "neovim": "nvim",
    "ripgrep": "rg",
    "fish": "fish",
    "nano": "nano",
    "curl": "curl",
    "7zip": "7z",
    "bash": "bash",
    "coreutils": "ls",
    "openssl": "openssl",
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def nix32_encode(data: bytes) -> str:
    """Codificación BaseNix32 de Nix (bits LSB-first, salida invertida)."""
    if not data:
        return ""
    length = (len(data) * 8 - 1) // 5 + 1
    chars = []
    for n in range(length - 1, -1, -1):
        bit = n * 5
        i, j = bit // 8, bit % 8
        c = data[i] >> j
        if i < len(data) - 1:
            c |= data[i + 1] << (8 - j)
        chars.append(NIX32[c & 0x1F])
    return "".join(chars)


def compress_hash(digest: bytes, size: int = 20) -> bytes:
    out = bytearray(size)
    for i, b in enumerate(digest):
        out[i % size] ^= b
    return bytes(out)


def make_store_path(typ: str, hash_str: str, name: str,
                    store_dir: str = STORE_DIR) -> str:
    """StoreDirConfig::makeStorePath de Nix 2.36."""
    s = f"{typ}:{hash_str}:{store_dir}:{name}".encode()
    digest = compress_hash(hashlib.sha256(s).digest())
    return f"{store_dir}/{nix32_encode(digest)}-{name}"


def make_output_path(hash_hex: str, name: str,
                     store_dir: str = STORE_DIR) -> str:
    return make_store_path("output:out", "sha256:" + hash_hex, name, store_dir)


def fixed_flat_path(name: str, sha256_hex_digest: str,
                    store_dir: str = STORE_DIR) -> str:
    """builtins.fetchurl { url; sha256; name; } (salida fija plana)."""
    payload = f"fixed:out:sha256:{sha256_hex_digest}:".encode()
    digest = sha256_hex(payload)
    return make_store_path("output:out", "sha256:" + digest, name, store_dir)


def safe_version(version: str) -> str:
    return version.replace(":", "_").replace("~", "_")


def aterm_string(s: str) -> str:
    out = s.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{out}"'


def aterm_unquoted(s: str) -> str:
    return f'"{s}"'


def aterm_list(items: list[str]) -> str:
    return "[" + ",".join(items) + "]"


def derivation_script(pkg: dict, deb_path: str, dep_paths: list[str]) -> str:
    """Emula la cadena indentada ''...'' de default.nix (indentación 10)."""
    pname = pkg["pname"]
    version = pkg["version"]
    arch = pkg["arch"]
    url = pkg["url"]
    sha256 = pkg["sha256"]
    deps = " ".join(dep_paths)
    raw = f'''
          set -e
          mkdir -p $out
          {PREFIX}/bin/dpkg-deb -x {deb_path} $out/.deb
          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then
            cp -a $out/.deb/data/data/com.termux/files/usr/. $out/
            rm -rf $out/.deb/data/data/com.termux/files/usr
          fi
          if [ -n "$(find $out/.deb -mindepth 1 ! -type d -print -quit 2>/dev/null)" ]; then
            echo "ERROR: payload fuera de {PREFIX}:" >&2
            find $out/.deb -mindepth 1 ! -type d | head -50 >&2
            exit 1
          fi
          rm -rf $out/.deb
          mkdir -p $out/nix-support/control
          {PREFIX}/bin/dpkg-deb -e {deb_path} $out/nix-support/control
          printf 'pkg=%s\\nversion=%s\\narch=%s\\nurl=%s\\nsha256=%s\\n' \\
            {pname} {version} {arch} {url} {sha256} > $out/nix-support/termux-meta
          printf '%s\\n' {deps} > $out/nix-support/termux-deps
        '''
    lines = raw.split("\n")
    if lines and lines[0] == "":
        lines = lines[1:]
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    margin = min(indents) if indents else 0
    out = []
    for line in lines:
        out.append("" if not line.strip() else line[margin:])
    return "\n".join(out)


def aterm_drv(*, drv_name: str, system: str, out_path: str, out_env: str,
              input_drvs: list[tuple[str, list[str]]], input_srcs: list[str],
              args: list[str]) -> str:
    """Serialización ATerm idéntica a Derivation::unparse de Nix 2.36."""
    env = {
        "PATH": f"{PREFIX}/bin",
        "builder": f"{PREFIX}/bin/bash",
        "name": drv_name,
        "out": out_env,
        "system": system,
    }
    outputs = aterm_list([f"({aterm_unquoted('out')},{aterm_unquoted(out_path)},"
                          f"{aterm_unquoted('')},{aterm_unquoted('')})"])
    drvs = aterm_list([
        f"({aterm_unquoted(path)},{aterm_list([aterm_unquoted(o) for o in outs])})"
        for path, outs in sorted(input_drvs)
    ])
    srcs = aterm_list([aterm_unquoted(p) for p in sorted(input_srcs)])
    env_s = aterm_list([
        f"({aterm_string(k)},{aterm_string(v)})"
        for k, v in sorted(env.items())
    ])
    return ("Derive(" + outputs + "," + drvs + "," + srcs + ","
            + aterm_unquoted(system) + ","
            + aterm_string(f"{PREFIX}/bin/bash") + ","
            + aterm_list([aterm_string(a) for a in args]) + ","
            + env_s + ")")


def reconstruct(packages: dict, system: str) -> dict:
    """Reconstruye el .drv y la salida de cada paquete del manifiesto."""
    drvs: dict[str, dict] = {}
    state: dict[str, int] = {}

    def compute(name: str) -> dict:
        if name in drvs:
            return drvs[name]
        if state.get(name) == 1:
            raise SystemExit(f"gen-flake: ciclo de dependencias en {name}")
        pkg = packages.get(name)
        if pkg is None:
            raise SystemExit(f"gen-flake: {name} no está en packages.json")
        state[name] = 1
        pname = pkg["pname"]
        version = pkg["version"]
        arch = pkg["arch"]
        safe = safe_version(version)
        drv_name = f"termux-{pname}-{safe}-{arch}"
        deps = []
        for dep in pkg.get("depends", []):
            if dep == name:
                continue
            if dep not in packages:
                raise SystemExit(
                    f"gen-flake: {name} depende de {dep}, ausente del manifiesto")
            deps.append((dep, compute(dep)))
        dep_paths = [di["out_path"] for _d, di in deps]
        args = ["-c", derivation_script(pkg, fixed_flat_path(
            f"termux-{pname}-{safe}-{arch}.deb", pkg["sha256"]), dep_paths)]
        deb = fixed_flat_path(
            f"termux-{pname}-{safe}-{arch}.deb", pkg["sha256"])
        masked_inputs = [(di["hash_input"], ["out"]) for _d, di in deps]
        # Hash de la derivación con outputs enmascarados (Nix 2.36).
        masked = aterm_drv(
            drv_name=drv_name, system=system, out_path="", out_env="",
            input_drvs=masked_inputs, input_srcs=[deb], args=args)
        drv_hash = sha256_hex(masked.encode())
        out_path = make_output_path(drv_hash, drv_name)
        # hashInput: salida presente; lo usan los derivados como clave.
        preserved = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked_inputs, input_srcs=[deb],
            args=args)
        hash_input = sha256_hex(preserved.encode())
        # Derivación original publicada (referencias = inputs base; su
        # store path es el Deriver del narinfo). Solo se usa para verificar.
        full_published = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path,
            input_drvs=[(di["published_drv_path"], ["out"]) for _d, di in deps],
            input_srcs=[deb], args=args)
        refs = sorted({deb} | {di["published_drv_path"] for _d, di in deps})
        typ = "text" + "".join(":" + r for r in refs)
        published_drv_path = make_store_path(
            typ, "sha256:" + sha256_hex(full_published.encode()),
            drv_name + ".drv")
        # .drv materializado con builtins.toFile: sus inputDrvs apuntan a los
        # .drv también materializados por toFile (sin referencias en el hash
        # de texto), de modo que checkInvariants pueda leerlos del store. El
        # output path no cambia: el hash enmascarado sustituye cada path de
        # inputDrv por el hashInput de su derivación.
        facade_inputs = [(di["drv_path"], ["out"]) for _d, di in deps]
        full = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=facade_inputs,
            input_srcs=[deb], args=args)
        facade_drv_path = make_store_path(
            "text", "sha256:" + sha256_hex(full.encode()), drv_name + ".drv")
        result = {
            "name": drv_name,
            "drv_path": facade_drv_path,
            "published_drv_path": published_drv_path,
            "drv_content": full,
            "out_path": out_path,
            "input_src": deb,
            "hash_input": hash_input,
            "deps": [d for d, _di in deps],
        }
        drvs[name] = result
        state[name] = 2
        return result

    for name in sorted(packages):
        compute(name)
    return drvs


def attr_name_for(name: str) -> str:
    """Nix CLI parte el fragmento por '.', así que se sustituye por '_'."""
    return name.replace(".", "_")


def package_meta(pkg: dict, system: str) -> dict:
    meta = {
        "pname": pkg["pname"],
        "version": pkg["version"],
        "description": pkg.get("description", "") or "",
        "homepage": pkg.get("homepage", "") or "",
        "platforms": [system],
    }
    main = MAIN_PROGRAMS.get(pkg["pname"])
    if main:
        meta["mainProgram"] = main
    return meta


def load_catalog(path: Path) -> dict[str, tuple[str, str]]:
    catalog: dict[str, tuple[str, str]] = {}
    for line in path.read_text(errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            catalog[parts[0]] = (parts[1], parts[2])
    return catalog


FLAKE_NIX = '''{
  description = "Nix for Termux: catálogo nativo Bionic/Android (termux-nix)";

  # Generado por scripts/gen-flake.py. Los paquetes son derivaciones
  # reconstruidas a partir de packages.json: drvPath se materializa con
  # builtins.toFile y es perezoso, de modo que nix search / nix flake show
  # no descargan .deb ni evalúan derivaciones ajenas. El store path de cada
  # salida coincide con la binary cache firmada publicada.
  outputs = { self }:
    let
      data = builtins.fromJSON (builtins.readFile ./catalog.json);
      system = data.system;

      # Recursivo: antes de añadir el .drv de un paquete deben existir los
      # .drv de sus dependencias (checkInvariants los lee del store). Nada
      # de esto se fuerza en nix search / nix flake show: drvPath es perezoso.
      mkPkg = p:
        let
          depDrvs = map (d: packages.${d}.drvPath) p.deps;
        in {
          type = "derivation";
          name = p.name;
          pname = p.pname;
          version = p.version;
          system = p.system;
          outputs = [ "out" ];
          outputName = "out";
          outPath = p.outPath;
          drvPath = builtins.seq (builtins.deepSeq depDrvs true)
            (builtins.toFile (p.name + ".drv") p.drvContent);
          meta = p.meta // {
            platforms = p.meta.platforms or [ system ];
          };
        };

      packages = builtins.mapAttrs (_: mkPkg) data.packages;

      canaries = builtins.listToAttrs (map
        (n: { name = n; value = packages.${n}; })
        (builtins.filter (n: builtins.hasAttr n packages)
          [ "hello" "ripgrep" "git" "python" "vim" "neovim" ]));

      # termuxpkgs (M15): biblioteca empaquetada junto al flake. Se importa
      # perezosamente; si faltan herramientas del toolchain en el catálogo,
      # mkDerivation falla con mensaje claro al forzarse.
      termuxpkgs = import ./termuxpkgs/default.nix {
        pkgs = packages;
        inherit system;
      };
      requiredTools = [
        "bash" "coreutils" "findutils" "gawk" "grep" "sed" "tar" "gzip"
        "bzip2" "xz-utils" "patch" "make" "binutils" "clang" "pkg-config"
        "patchelf" "git"
      ];
      hasToolchain = builtins.all (n: builtins.hasAttr n packages) requiredTools;

      appNames = builtins.filter (n:
        builtins.hasAttr n packages
        && builtins.hasAttr "mainProgram" packages.${n}.meta)
        [ "hello" "ripgrep" "vim" "neovim" "python" "git" "fish" "nano"
          "curl" "7zip" "bash" "coreutils" "openssl" ];
      apps = builtins.listToAttrs (map (n: {
        name = n;
        value = {
          type = "app";
          program = "${packages.${n}}/bin/${packages.${n}.meta.mainProgram}";
        };
      }) appNames);
    in {
      packages.${system} = packages;
      legacyPackages.${system} = packages;
      checks.${system} = canaries;
      apps.${system} = apps;
      devShells.${system} = if hasToolchain then {
        default = termuxpkgs.mkShell {
          name = "termux-dev-shell";
          packages = with packages; [ bash coreutils findutils grep sed git ];
          shellHook = "echo termuxpkgs devShell";
        };
      } else { };
      templates.default = {
        path = ./templates/default;
        description = "Proyecto mínimo con termux + termuxpkgs (Android/Bionic)";
      };
      lib.termuxpkgs = termuxpkgs;
    };
}
'''



def generate(packages_json: Path, arch: str, catalog_tsv: Path | None,
             out_dir: Path, generated: str | None) -> dict:
    packages = json.loads(packages_json.read_text())
    system = f"{arch}-android"
    drvs = reconstruct(packages, system)
    catalog = load_catalog(catalog_tsv) if catalog_tsv else None

    candidates: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    used_attrs: dict[str, str] = {}
    for apt_name in sorted(packages):
        info = drvs[apt_name]
        if catalog is not None:
            row = catalog.get(apt_name)
            if row is None:
                skipped[apt_name] = "sin fila en catalog.tsv (no publicado)"
                continue
            if row[1] != info["out_path"]:
                skipped[apt_name] = (
                    "salida reconstruida no coincide con catalog.tsv "
                    f"({row[1]} != {info['out_path']})")
                continue
        pkg = packages[apt_name]
        attr = attr_name_for(apt_name)
        if attr in used_attrs and used_attrs[attr] != apt_name:
            # Colisión tras sustituir '.': se omite este paquete (y sus
            # dependientes por el cierre de abajo) en vez de tumbar el flake.
            skipped[apt_name] = (
                f"colisión de atributo {attr!r} con {used_attrs[attr]}")
            continue
        used_attrs[attr] = apt_name
        candidates[apt_name] = {"attr": attr, "info": info, "pkg": pkg}

    # Cierre de dependencias: si falta un dep en el flake, el paquete no
    # puede exponerse (el flake referencia packages.<dep>).
    changed = True
    while changed:
        changed = False
        attrs_present = {c["attr"] for c in candidates.values()}
        for apt_name in list(candidates):
            missing = [d for d in candidates[apt_name]["pkg"].get("depends", [])
                       if d != apt_name and attr_name_for(d) not in attrs_present]
            if missing:
                skipped[apt_name] = (
                    "dependencia no expuesta en el flake: " + ", ".join(sorted(missing)))
                del candidates[apt_name]
                changed = True

    exposed: dict[str, dict] = {}
    for apt_name in sorted(candidates):
        c = candidates[apt_name]
        attr, info, pkg = c["attr"], c["info"], c["pkg"]
        deps = [attr_name_for(d) for d in pkg.get("depends", []) if d != apt_name]
        exposed[attr] = {
            "attr": attr,
            "aptName": apt_name,
            "pname": pkg["pname"],
            "version": pkg["version"],
            "arch": pkg["arch"],
            "system": system,
            "name": info["name"],
            "outPath": info["out_path"],
            "drvPath": info["drv_path"],
            "publishedDrvPath": info["published_drv_path"],
            "drvContent": info["drv_content"],
            "deps": deps,
            "meta": package_meta(pkg, system),
        }

    report = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "generated": generated or "",
        "packages": len(exposed),
        "skipped": len(skipped),
        "skipped_detail": skipped,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "flake.nix").write_text(FLAKE_NIX)
    catalog_data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "generated": report["generated"],
        "count": len(exposed),
        "packages": exposed,
    }
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog_data, sort_keys=True, separators=(",", ":")) + "\n")
    # Índice ligero para que pkg sepa qué paquetes del catálogo están expuestos
    # por el flake con el mismo store path (procedencia para nix profile).
    with (out_dir / "packages.tsv").open("w", encoding="utf-8") as fh:
        for attr in sorted(exposed):
            e = exposed[attr]
            fh.write(f"{e['aptName']}\t{e['attr']}\t{e['outPath']}\n")
    # Biblioteca termuxpkgs + plantilla mínima dentro del flake publicado.
    repo_tp = Path(__file__).resolve().parent.parent / "nix" / "termuxpkgs"
    if repo_tp.is_dir():
        dest_tp = out_dir / "termuxpkgs"
        if dest_tp.exists():
            shutil.rmtree(dest_tp)
        shutil.copytree(repo_tp, dest_tp)
        tpl = out_dir / "templates" / "default"
        tpl.mkdir(parents=True, exist_ok=True)
        example = repo_tp / "examples" / "hello-flake" / "flake.nix"
        if example.is_file():
            shutil.copy2(example, tpl / "flake.nix")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    ap.add_argument("--catalog-tsv", type=Path, default=None)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--generated", default=None)
    ap.add_argument("--report", type=Path, default=None)
    args = ap.parse_args()

    report = generate(args.packages_json, args.arch, args.catalog_tsv,
                      args.out_dir, args.generated)
    summary = {k: v for k, v in report.items() if k != "skipped_detail"}
    print(json.dumps(summary, indent=2, sort_keys=True))
    if report["skipped"]:
        print(f"gen-flake: {report['skipped']} paquetes omitidos "
              "(no coinciden con la cache publicada)", file=sys.stderr)
        for name, why in sorted(report["skipped_detail"].items())[:15]:
            print(f"  {name}: {why}", file=sys.stderr)
        if report["skipped"] > 15:
            print(f"  ... y {report['skipped'] - 15} más", file=sys.stderr)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
