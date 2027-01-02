#!/usr/bin/env python3
"""Genera una expresión Nix híbrida para instanciar solo un lote del catálogo.

Problema que resuelve (optimización de instanciación): el ``default.nix``
histórico define cada derivación con ``builtins.fetchurl``; al evaluar un
paquete nuevo, Nix fuerza también las derivaciones de TODO su cierre y por
tanto descarga (secuencialmente, durante la evaluación) los ``.deb`` de cientos
de dependencias ya publicadas, aunque sus salidas estén en la binary cache.

La expresión híbrida reutiliza el grafo de derivaciones reconstruido offline
por ``gen-flake.py`` (el mismo que usa el flake perezoso) para representar las
dependencias ya publicadas como *fachadas* perezosas (``builtins.toFile`` del
``.drv`` + ``builtins.appendContext`` al outPath publicado). El hash
``hashDerivationModulo`` de una fachada es idéntico al de la derivación
original, así que:

- los paquetes del lote siguen siendo derivaciones reales ``importDeb`` que
  Nix construye/sustituye con los mismos outPaths y la misma receta;
- solo se evalúan/descargan los ``.deb`` de los paquetes del lote (previa
  prefetch paralela opcional);
- no se toca el store publicado ni se cambian store paths.

Las fachadas solo se usan para dependencias cuyo outPath reconstruido ya está
en alguno de los inventarios remotos firmados (``--inventory``; repetible para
combinar la fuente y ``termux-main``, p. ej. ``--inventory fuente.json
--inventory main.json``). Cualquier dependencia no publicada cae al camino
antiguo (derivación real).

Uso:
    scripts/gen-batch-nix.py --packages-json packages.json --arch x86_64 \
        --inventory inventory-x86_64.json [--inventory main.json] \
        --batch-file batch.txt --out-dir DIR
Escribe DIR/hybrid.nix y DIR/facades.json. Imprime resumen JSON.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def load_gen_flake():
    script = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def closure_names(packages: dict, roots: list[str]) -> set[str]:
    seen: set[str] = set()
    stack = list(roots)
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        pkg = packages.get(name)
        if pkg is None:
            raise SystemExit(f"gen-batch-nix: dependencia ausente del manifiesto: {name}")
        seen.add(name)
        for dep in pkg.get("depends", []):
            if dep == name:
                continue
            if dep not in seen:
                stack.append(dep)
    return seen


def inventory_hashes(path: Path) -> set[str]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        raise SystemExit(f"gen-batch-nix: inventario inválido: {path}")
    return set(paths)


HYBRID_NIX = '''\
let
  prefix = "{prefix}";
  spec = builtins.fromJSON (builtins.readFile ./packages.json);
  facadeData = builtins.fromJSON (builtins.readFile ./facades.json);
  batchNames = [ {batch_names} ];
  # Solo las dependencias publicadas en el inventario firmado (y cuyo cierre
  # es totalmente fachada) se representan como fachadas; el resto se evalúa
  # con importDeb real para poder construir su .deb y su derivación.
  facadeNames = [ {facade_list} ];

  # Fachada perezosa de un paquete ya publicado (misma técnica que el flake
  # perezoso de gen-flake.py): materializa el .drv de la cadena con
  # builtins.toFile y devuelve un derivation-like con outPath + contexto al
  # .drv, sin evaluar fetchurl ni .deb.
  mkFacade = name: p:
    let
      depDrvs = map (d: facadePkgs.${{d}}.drvPath) p.deps;
      drvPathForced = builtins.seq (builtins.deepSeq depDrvs true)
        (builtins.toFile (p.name + ".drv") p.drvContent);
      outPathWithContext = builtins.seq drvPathForced
        (builtins.appendContext p.outPath {{
          ${{p.drvPath}} = {{ outputs = [ "out" ]; }};
        }});
    in {{
      type = "derivation";
      name = p.name;
      pname = p.pname;
      version = p.version;
      system = p.system;
      outputs = [ "out" ];
      outputName = "out";
      outPath = outPathWithContext;
      drvPath = drvPathForced;
    }};

  facadePkgs = builtins.mapAttrs mkFacade facadeData;

  importDeb = {{ pname, version, arch, system, url, sha256, depends ? [ ], ... }}:
    let
      # Nix rechaza ':' y '~' en nombres de store path (p. ej. 1:2.3, 0.13~dev).
      safeVersion = builtins.replaceStrings [ ":" "~" ] [ "_" "_" ] version;
      deb = builtins.fetchurl {{
        inherit url sha256;
        name = "termux-${{pname}}-${{safeVersion}}-${{arch}}.deb";
      }};
      depPaths = map (d: "${{built.${{d}}}}") depends;
    in
    derivation {{
      name = "termux-${{pname}}-${{safeVersion}}-${{arch}}";
      inherit system;
      PATH = "${{prefix}}/bin";
      builder = "${{prefix}}/bin/bash";
      args = [
        "-c"
        ''
          set -e
          mkdir -p $out
          ${{prefix}}/bin/dpkg-deb -x ${{deb}} $out/.deb
__EXTRACT_BLOCK__
          if [ -n "$(find $out/.deb -mindepth 1 ! -type d -print -quit 2>/dev/null)" ]; then
            echo "ERROR: payload fuera de ${{prefix}}:" >&2
            find $out/.deb -mindepth 1 ! -type d | head -50 >&2
            exit 1
          fi
          rm -rf $out/.deb
          mkdir -p $out/nix-support/control
          ${{prefix}}/bin/dpkg-deb -e ${{deb}} $out/nix-support/control
          printf 'pkg=%s\\nversion=%s\\narch=%s\\nurl=%s\\nsha256=%s\\n' \\
            ${{pname}} ${{version}} ${{arch}} ${{url}} ${{sha256}} > $out/nix-support/termux-meta
          printf '%s\\n' ${{builtins.concatStringsSep " " depPaths}} > $out/nix-support/termux-deps
        ''
      ];
    }};

  built = builtins.mapAttrs (name: p:
    if builtins.elem name batchNames then importDeb p
    else if builtins.elem name facadeNames then facadePkgs.${{name}}
    else importDeb p) spec;
in
built
'''


FACADE_HEADER = '''\
  facadeData = builtins.fromJSON (builtins.readFile ./facades.json);
  hiddenTable = builtins.fromJSON (builtins.readFile ./hidden-drvs.json);
  batchNames = [ {batch_names} ];
  facadeNames = [ {facade_list} ];
  mkFacade = name: p:
    let
      depDrvs = map (d: facadePkgs.${{d}}.drvPath) p.deps
        ++ map (h: hiddenDrvPaths.${{h}}) (p.hiddenInputs or [ ]);
      drvPathForced = builtins.seq (builtins.deepSeq depDrvs true)
        (builtins.toFile (p.name + ".drv") p.drvContent);
      outPathWithContext = builtins.seq drvPathForced
        (builtins.appendContext p.outPath {{
          ${{p.drvPath}} = {{ outputs = [ "out" ]; }};
        }});
    in {{
      type = "derivation";
      name = p.name;
      pname = p.pname;
      version = p.version;
      system = p.system;
      outputs = [ "out" ];
      outputName = "out";
      outPath = outPathWithContext;
      drvPath = drvPathForced;
    }};
  hiddenDrvPaths = builtins.mapAttrs (p: e:
      let depPaths = map (d: hiddenDrvPaths.${{d}}) e.deps;
      in builtins.seq (builtins.deepSeq depPaths true)
           (builtins.toFile e.name e.content))
    hiddenTable;
  facadePkgs = builtins.mapAttrs mkFacade facadeData;
'''


def _extract_for(rv: int) -> str:
    return (
        "          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then\n"
        "            find $out/.deb/data/data/com.termux/files/usr -mindepth 1 \\\n"
        "              -maxdepth 1 -exec mv -t $out -- {} +\n"
        "          fi"
        if rv in (2, 3) else
        "          if [ -d $out/.deb/data/data/com.termux/files/usr ]; then\n"
        "            cp -a $out/.deb/data/data/com.termux/files/usr/. $out/\n"
        "            rm -rf $out/.deb/data/data/com.termux/files/usr\n"
        "          fi"
    )


def _v4_hybrid(gen, rv4_mod, toolchain, batch: list[str],
                facade_names: list[str]) -> str:
    """Híbrido Recipe v4 (única receta): reutiliza el builder exacto del
    default.nix v4 y añade las fachadas perezosas + hiddenDrvs del toolchain."""
    base = rv4_mod.default_nix_v4(toolchain)
    head, rest = base.split("  importDeb = {", 1)
    body = rest.split("\n  built = ", 1)[0]
    import_v4 = "  importDebV4 = {" + body
    header = FACADE_HEADER.format(
        batch_names=" ".join(json.dumps(n) for n in batch),
        facade_list=" ".join(json.dumps(n) for n in sorted(facade_names)),
    )
    built = (
        "  built = builtins.mapAttrs (name: p:\n"
        "    if builtins.elem name batchNames then importDebV4 p\n"
        "    else if builtins.elem name facadeNames then facadePkgs.${name}\n"
        "    else importDebV4 p) spec;\n"
        "in\nbuilt\n")
    return head + header + import_v4 + "\n" + built


def _mixed_hybrid_with_v4(gen, rv4_mod, toolchain, base_nix: str,
                           batch: list[str], facade_names: list[str],
                           norm: str, marker: str) -> str:
    """Híbrido mixto v1/v2/v3/v4: preámbulo del toolchain v4 + los cuatro
    builders exactos y selección explícita por p.recipe_version."""
    base_v4 = rv4_mod.default_nix_v4(toolchain)
    head, rest_v4 = base_v4.split("  importDeb = {", 1)
    body_v4 = rest_v4.split("\n  built = ", 1)[0]
    block_v4 = "  importDebV4 = {" + body_v4

    start = base_nix.index("  importDeb = {")
    end = base_nix.index("\n  built = ", start)
    raw_block = base_nix[start:end]
    blocks = []
    for rv in (1, 2, 3):
        b = raw_block.replace("__EXTRACT_BLOCK__", _extract_for(rv))
        b = b.replace("  importDeb = {", f"  importDebV{rv} = {{", 1)
        if rv == 3:
            if marker not in b:
                raise SystemExit("gen-batch-nix: bloque v3 sin control")
            b = b.replace(marker, marker + "\n" + norm, 1)
        blocks.append(b)
    blocks.append(block_v4)
    header = FACADE_HEADER.format(
        batch_names=" ".join(json.dumps(n) for n in batch),
        facade_list=" ".join(json.dumps(n) for n in sorted(facade_names)),
    )
    choose = (
        "let rv = p.recipe_version or 1; in "
        "if rv == 4 then importDebV4 p "
        "else if rv == 3 then importDebV3 p "
        "else if rv == 2 then importDebV2 p "
        "else if rv == 1 then importDebV1 p "
        'else throw "recipe_version desconocida: ${toString rv}"')
    built = (
        "  built = builtins.mapAttrs (name: p:\n"
        "    if builtins.elem name batchNames then (" + choose + ")\n"
        "    else if builtins.elem name facadeNames then facadePkgs.${name}\n"
        "    else (" + choose + ")) spec;\n"
        "in\nbuilt\n")
    return head + header + "\n\n".join(blocks) + "\n" + built


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--inventory", required=True, action="append", type=Path,
                    help="inventario firmado a unir para fachadas (repetible)")
    ap.add_argument("--batch-file", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--prefix", default="/data/data/com.termux/files/usr")
    ap.add_argument("--toolchain-manifest", "--recipe-v4-toolchain",
                    dest="toolchain_manifest", type=Path, default=None,
                    help="manifiesto del toolchain inmutable Recipe v4")
    args = ap.parse_args(argv)

    packages = json.loads(args.packages_json.read_text(encoding="utf-8"))
    batch = [line.strip() for line in args.batch_file.read_text().splitlines()
             if line.strip()]
    if not batch:
        raise SystemExit("gen-batch-nix: lote vacío")
    missing = [n for n in batch if n not in packages]
    if missing:
        raise SystemExit(f"gen-batch-nix: paquetes ausentes: {missing}")
    closure = closure_names(packages, batch)
    subset = {name: packages[name] for name in sorted(closure)}
    gen = load_gen_flake()
    system = f"{args.arch}-android"
    subset_has_v4 = gen._manifest_has_v4(subset)
    toolchain = None
    if subset_has_v4:
        if args.toolchain_manifest is None:
            raise SystemExit(
                "gen-batch-nix: hay paquetes Recipe v4 y falta "
                "--toolchain-manifest")
        toolchain = gen.load_recipe_v4_toolchain(
            args.toolchain_manifest, system)
    gen._validate_manifest_generations(subset, toolchain)
    drvs = gen.reconstruct(subset, system, toolchain=toolchain)
    published: set[str] = set()
    for inv_path in args.inventory:
        published |= inventory_hashes(inv_path)
    rv4_mod = gen._load_recipe_v4()
    toolchain_hidden = (gen._v4_hidden_inputs(toolchain)
                         if toolchain is not None else [])
    facades = {}
    facade_names = []
    actual_names = []
    for name in sorted(closure):
        info = drvs[name]
        pkg = subset[name]
        is_batch = name in batch
        hash_part = info["out_path"].rsplit("/", 1)[-1].split("-", 1)[0]
        if not is_batch and hash_part in published:
            facade_names.append(name)
        else:
            actual_names.append(name)
        is_v4 = pkg.get("recipe_version") == 4
        facades[name] = {
            "name": info["name"],
            "drvPath": info["drv_path"],
            "outPath": info["out_path"],
            "drvContent": info["drv_content"],
            "pname": pkg.get("pname", name),
            "version": pkg.get("version", ""),
            "system": system,
            "deps": list(pkg.get("depends", [])),
            "hiddenInputs": toolchain_hidden if is_v4 else [],
        }
    # Las fachadas usadas por un paquete real deben tener todas sus deps en
    # facadeData (closure ya las incluye); si una fachada dependiera de un
    # paquete del lote (ciclo raro), se degrada a real para no materializar
    # una fachada cuyo hijo no existe.
    changed = True
    real_set = set(actual_names)
    while changed:
        changed = False
        for name in list(facade_names):
            if any(d in real_set for d in subset[name].get("depends", [])):
                facade_names.remove(name)
                actual_names.append(name)
                real_set.add(name)
                changed = True
    args.out_dir.mkdir(parents=True, exist_ok=True)
    # Copia/lectura de manifiesto: hybrid.nix lo lee relativo a su dir.
    (args.out_dir / "packages.json").write_text(
        json.dumps(subset, sort_keys=True, separators=(",", ":")),
        encoding="utf-8")
    (args.out_dir / "facades.json").write_text(
        json.dumps(facades, sort_keys=True, separators=(",", ":")),
        encoding="utf-8")
    hidden_table = (rv4_mod.hidden_toolchain_drvs(toolchain)
                     if toolchain is not None else {})
    (args.out_dir / "hidden-drvs.json").write_text(
        json.dumps(hidden_table, sort_keys=True, separators=(",", ":")),
        encoding="utf-8")
    # Recetas presentes en los paquetes que se instancian de verdad (lote +
    # deps no fachada). Si hay varias, el híbrido define importDebV* y elige
    # por p.recipe_version; un solo builder global corrompería los outPaths
    # de las deps de otra receta.
    recipe_versions_set = {int(subset[n].get("recipe_version", 1))
                           for n in actual_names}
    bad = sorted(v for v in recipe_versions_set if v not in (1, 2, 3, 4))
    if bad:
        raise SystemExit(
            f"gen-batch-nix: recipe_version no soportado: {bad}")
    if not recipe_versions_set:
        recipe_versions_set = {1}

    marker = ("          ${prefix}/bin/dpkg-deb -e ${deb} "
              "$out/nix-support/control")
    norm = gen._load_recipe_v3().normalization_block(args.prefix, 10)
    base_nix = HYBRID_NIX.format(
        prefix=args.prefix,
        batch_names=" ".join(json.dumps(n) for n in batch),
        facade_list=" ".join(json.dumps(n) for n in sorted(facade_names)),
    )
    if 4 in recipe_versions_set:
        if toolchain is None:
            raise SystemExit(
                "gen-batch-nix: hay paquetes Recipe v4 y falta toolchain")
        if len(recipe_versions_set) == 1:
            nix = _v4_hybrid(gen, rv4_mod, toolchain, batch, facade_names)
        else:
            nix = _mixed_hybrid_with_v4(
                gen, rv4_mod, toolchain, base_nix, batch, facade_names,
                norm, marker)
    elif len(recipe_versions_set) == 1:
        recipe_version = next(iter(recipe_versions_set))
        nix = base_nix.replace("__EXTRACT_BLOCK__",
                                _extract_for(recipe_version))
        if recipe_version == 3:
            if marker not in nix:
                raise SystemExit("gen-batch-nix: hybrid.nix sin línea de control")
            nix = nix.replace(marker, marker + "\n" + norm, 1)
    else:
        start = base_nix.index("  importDeb = {")
        end = base_nix.index("\n  built = ", start)
        raw_block = base_nix[start:end]
        blocks = []
        # Nix exige que todo identificador de la expresión exista aunque su
        # rama no se evalúe: se definen los tres builders disponibles.
        for rv in (1, 2, 3):
            b = raw_block.replace("__EXTRACT_BLOCK__", _extract_for(rv))
            b = b.replace("  importDeb = {", f"  importDebV{rv} = {{", 1)
            if rv == 3:
                if marker not in b:
                    raise SystemExit("gen-batch-nix: bloque v3 sin control")
                b = b.replace(marker, marker + "\n" + norm, 1)
            blocks.append(b)
        choose = (
            "let rv = p.recipe_version or 1; in "
            "if rv == 3 then importDebV3 p "
            "else if rv == 2 then importDebV2 p "
            "else if rv == 1 then importDebV1 p "
            'else throw "recipe_version desconocida: ${toString rv}"')
        built = (
            "  built = builtins.mapAttrs (name: p:\n"
            "    if builtins.elem name batchNames then (" + choose + ")\n"
            "    else if builtins.elem name facadeNames then facadePkgs.${name}\n"
            "    else (" + choose + ")) spec;\n"
            "in\nbuilt\n")
        nix = base_nix[:start] + "\n\n".join(blocks) + "\n" + built
    (args.out_dir / "hybrid.nix").write_text(nix, encoding="utf-8")
    summary = {
        "batch": len(batch),
        "closure": len(closure),
        "facades": len(facade_names),
        "actual": len(actual_names),
        "recipe_versions": sorted(recipe_versions_set),
        "facade_packages": sorted(facade_names),
    }
    print(json.dumps({k: v for k, v in summary.items()
                      if k != "facade_packages"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
