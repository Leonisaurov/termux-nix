#!/usr/bin/env python3
"""Receta v4 (pilot privado): builder S1 inmutable sobre el store.

Objetivo (NPS-006): que la derivación S1 no dependa del bash/dpkg-deb/coreutils/
findutils/sed mutables de ``$PREFIX/bin``. La derivación v4 declara un
toolchain inmutable de store como inputDrv/inputSrcs explícitos, usa su bash
como builder y restringe PATH/LD_LIBRARY_PATH a los componentes declarados.

Bootstrap boundary: el toolchain se construye independientemente con la receta
S1 histórica v1 (identidad fijada por .deb URL+sha256 y la derivación v1), no
con Recipe v4. Así no hay ciclo "v4 necesita un toolchain que solo v4 construye".

Este módulo es la única fuente de la receta v4: el conversor
(scripts/termux-apt-to-nix.py) genera su default.nix con ``default_nix_v4`` y
``gen-flake.py`` genera el script y el ATerm con ``builder_script`` y
``aterm_drv_v4``. Las recetas v1/v2/v3 no se tocan.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path

RECIPE_VERSION = 4
TOOLCHAIN_SCHEMA = 1
PREFIX_DEFAULT = "/data/data/com.termux/files/usr"
STORE_DIR_DEFAULT = PREFIX_DEFAULT + "/nix/store"
SUPPORTED_ARCHES = ("x86_64", "aarch64")
NIX32_CHARS = "0123456789abcdfghijklmnpqrsvwxyz"
STORE_PATH_RE = re.compile(
    r"^/data/data/com\.termux/files/usr/nix/store/"
    r"[0-9a-df-np-sv-z]{32}-[A-Za-z0-9+._?=-]+$")

# Herramientas que la receta v4 usa y el paquete inmutable que las aporta.
# ``tools`` del manifiesto debe mapear exactamente estas claves a un paquete
# presente en ``components``.
REQUIRED_TOOL_BINDINGS = {
    "bash": "bash",
    "dpkg-deb": "dpkg",
    "coreutils": "coreutils",
    "findutils": "findutils",
    "sed": "sed",
}

# Binarios/utilitarios que el script resuelve por PATH; se comprueba en
# tiempo de build que todos vienen del store declarado (nunca $PREFIX/bin).
REQUIRED_PATH_COMMANDS = (
    "bash", "dpkg-deb", "uname", "mkdir", "mv", "find", "head", "sed",
    "readlink", "realpath", "sort", "ln", "dirname",
)


class RecipeV4Error(Exception):
    """Error de contrato/validación de Recipe v4 (siempre fail-closed)."""


def _load_recipe_v3():
    path = Path(__file__).resolve().with_name("termux-recipe-v3.py")
    spec = importlib.util.spec_from_file_location("termux_recipe_v3", path)
    if spec is None or spec.loader is None:
        raise RecipeV4Error(f"no se pudo cargar la receta v3: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def compute_toolchain_digest(manifest: dict) -> str:
    """sha256 canónico del cuerpo del manifiesto (sin digest/toolchainId)."""
    body = {
        k: v for k, v in manifest.items()
        if k not in ("toolchainDigest", "toolchainId")
    }
    return "sha256:" + hashlib.sha256(
        _canonical_json(body).encode("utf-8")).hexdigest()


def compute_toolchain_id(manifest: dict) -> str:
    digest = manifest.get("toolchainDigest") or compute_toolchain_digest(manifest)
    hexpart = digest.split(":", 1)[-1][:16]
    return f"termux-recipe-v4-{manifest.get('arch', '')}-{hexpart}"


def _valid_store_path(path, store_dir: str) -> bool:
    if not isinstance(path, str) or not path:
        return False
    if not path.startswith(store_dir + "/"):
        return False
    return bool(STORE_PATH_RE.match(path))


def load_toolchain(path, arch: str | None = None,
                    system: str | None = None,
                    store_dir: str = STORE_DIR_DEFAULT) -> dict:
    """Carga y valida el manifiesto de toolchain v4; falla cerrado."""
    if path is None:
        raise RecipeV4Error("Recipe v4 requiere --toolchain-manifest")
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RecipeV4Error(f"no se pudo leer el manifiesto de toolchain: {exc}")
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RecipeV4Error(f"manifiesto de toolchain JSON inválido: {exc}")
    return validate_toolchain(manifest, arch=arch, system=system,
                               store_dir=store_dir)


def validate_toolchain(manifest: dict, arch: str | None = None,
                         system: str | None = None,
                         store_dir: str = STORE_DIR_DEFAULT) -> dict:
    if not isinstance(manifest, dict):
        raise RecipeV4Error("manifiesto de toolchain no es un objeto JSON")
    if manifest.get("schema") != TOOLCHAIN_SCHEMA:
        raise RecipeV4Error(
            f"schema de toolchain no soportado: {manifest.get('schema')!r}")
    if manifest.get("recipeVersion") != RECIPE_VERSION:
        raise RecipeV4Error(
            f"recipeVersion de toolchain inválido: "
            f"{manifest.get('recipeVersion')!r}")
    m_arch = manifest.get("arch")
    if m_arch not in SUPPORTED_ARCHES:
        raise RecipeV4Error(f"arquitectura de toolchain no soportada: {m_arch!r}")
    if arch is not None and m_arch != arch:
        raise RecipeV4Error(
            f"arquitectura del toolchain ({m_arch}) no coincide con la "
            f"solicitada ({arch})")
    m_system = manifest.get("system")
    if m_system != f"{m_arch}-android":
        raise RecipeV4Error(
            f"system de toolchain inconsistente: {m_system!r} para {m_arch}")
    if system is not None and m_system != system:
        raise RecipeV4Error(
            f"system del toolchain ({m_system}) no coincide con el "
            f"solicitado ({system})")
    if manifest.get("storeDir") != store_dir:
        raise RecipeV4Error(
            f"storeDir del toolchain ({manifest.get('storeDir')!r}) no "
            f"coincide con {store_dir!r}")
    components = manifest.get("components")
    if not isinstance(components, dict) or not components:
        raise RecipeV4Error("toolchain sin components")
    seen_out: dict[str, str] = {}
    seen_drv: dict[str, str] = {}
    for name, comp in sorted(components.items()):
        if not isinstance(name, str) or not name:
            raise RecipeV4Error("componente de toolchain sin nombre")
        if not isinstance(comp, dict):
            raise RecipeV4Error(f"componente {name!r} inválido")
        if comp.get("package") != name:
            raise RecipeV4Error(
                f"componente {name!r} declara package {comp.get('package')!r}")
        c_arch = comp.get("arch")
        if c_arch not in (m_arch, "all"):
            raise RecipeV4Error(
                f"arquitectura incompatible en componente {name!r}: "
                f"{c_arch!r} para toolchain {m_arch}")
        out_path = comp.get("outPath")
        drv_path = comp.get("drvPath")
        if not _valid_store_path(out_path, store_dir):
            raise RecipeV4Error(
                f"outPath inválido en componente {name!r}: {out_path!r}")
        if not _valid_store_path(drv_path, store_dir) \
                or not drv_path.endswith(".drv"):
            raise RecipeV4Error(
                f"drvPath inválido en componente {name!r}: {drv_path!r}")
        if out_path in seen_out:
            raise RecipeV4Error(
                f"outPath duplicado en toolchain: {out_path} "
                f"({seen_out[out_path]} y {name})")
        if drv_path in seen_drv:
            raise RecipeV4Error(
                f"drvPath duplicado en toolchain: {drv_path} "
                f"({seen_drv[drv_path]} y {name})")
        seen_out[out_path] = name
        seen_drv[drv_path] = name
        hi = comp.get("hashInput")
        if not isinstance(hi, str) or len(hi) != 64 \
                or any(c not in "0123456789abcdef" for c in hi):
            raise RecipeV4Error(
                f"hashInput inválido en componente {name!r}: {hi!r}")
        deb_sha = comp.get("debSha256")
        if not isinstance(deb_sha, str) or len(deb_sha) != 64 \
                or any(c not in "0123456789abcdef" for c in deb_sha):
            raise RecipeV4Error(
                f"debSha256 inválido en componente {name!r}: {deb_sha!r}")
        if not isinstance(comp.get("drvContent"), str) \
                or not comp["drvContent"].startswith("Derive("):
            raise RecipeV4Error(
                f"drvContent inválido en componente {name!r}")
    tools = manifest.get("tools")
    if not isinstance(tools, dict):
        raise RecipeV4Error("toolchain sin mapa tools")
    if set(tools) != set(REQUIRED_TOOL_BINDINGS):
        raise RecipeV4Error(
            f"tools del toolchain debe declarar exactamente "
            f"{sorted(REQUIRED_TOOL_BINDINGS)}; recibido {sorted(tools)}")
    for tool, pkg in sorted(REQUIRED_TOOL_BINDINGS.items()):
        if tools.get(tool) != pkg:
            raise RecipeV4Error(
                f"tool {tool!r} debe enlazar al paquete {pkg!r}, no "
                f"{tools.get(tool)!r}")
        if pkg not in components:
            raise RecipeV4Error(
                f"falta el componente {pkg!r} requerido por {tool!r}")
    digest = manifest.get("toolchainDigest")
    calc = compute_toolchain_digest(manifest)
    if digest != calc:
        raise RecipeV4Error(
            f"toolchainDigest no coincide: declarado {digest!r}, "
            f"calculado {calc!r}")
    tid = manifest.get("toolchainId")
    calc_id = compute_toolchain_id(manifest)
    if tid != calc_id:
        raise RecipeV4Error(
            f"toolchainId no coincide: declarado {tid!r}, calculado {calc_id!r}")
    return manifest


def package_recipe_version(pkg: dict) -> int:
    """Versión de receta explícita del paquete (default histórico v1)."""
    if not isinstance(pkg, dict):
        raise RecipeV4Error("paquete inválido")
    rv = pkg.get("recipe_version", 1)
    if type(rv) is not int or rv not in (1, 2, 3, 4):
        raise RecipeV4Error(f"recipe_version no soportado: {rv!r}")
    return rv


def validate_package_metadata(pkg: dict, toolchain: dict | None = None) -> int:
    """Valida la metadata de generación de un paquete (fail-closed).

    - v1/v2/v3 no pueden llevar identidad de toolchain v4 (evita mezclas
      ambiguas entre generaciones);
    - v4 exige ``recipe_version=4`` explícito, ``toolchainId`` y
      ``toolchainDigest`` presentes y coincidentes con el manifiesto activo.
    """
    rv = package_recipe_version(pkg)
    if rv == 4:
        if not isinstance(toolchain, dict):
            raise RecipeV4Error(
                "paquete Recipe v4 requiere un toolchain validado")
        for key in ("toolchainId", "toolchainDigest"):
            value = pkg.get(key)
            if not isinstance(value, str) or not value:
                raise RecipeV4Error(f"falta {key} en paquete Recipe v4")
            if value != toolchain.get(key):
                raise RecipeV4Error(
                    f"{key} del paquete no coincide con el toolchain activo")
    else:
        for key in ("toolchainId", "toolchainDigest"):
            if key in pkg:
                raise RecipeV4Error(
                    f"paquete Recipe v{rv} no puede declarar {key} de v4")
    return rv


def toolchain_path(toolchain: dict) -> str:
    return "<toolchain>"


def component_names(toolchain: dict) -> list[str]:
    return sorted((toolchain.get("components") or {}).keys())


def bash_path(toolchain: dict) -> str:
    comp = toolchain["components"][toolchain["tools"]["bash"]]
    return comp["outPath"] + "/bin/bash"


def dpkg_deb_path(toolchain: dict) -> str:
    comp = toolchain["components"][toolchain["tools"]["dpkg-deb"]]
    return comp["outPath"] + "/bin/dpkg-deb"


def path_env(toolchain: dict) -> str:
    return ":".join(
        toolchain["components"][name]["outPath"] + "/bin"
        for name in component_names(toolchain))


def lib_path_env(toolchain: dict) -> str:
    return ":".join(
        toolchain["components"][name]["outPath"] + "/lib"
        for name in component_names(toolchain))


def toolchain_input_drvs(toolchain: dict) -> list[tuple[str, list[str]]]:
    """inputDrvs inmutables (drvPath actual de S1) de todos los componentes."""
    return [(toolchain["components"][name]["drvPath"], ["out"])
            for name in component_names(toolchain)]


def toolchain_facade_input_drvs(toolchain: dict) -> list[tuple[str, list[str]]]:
    """inputDrvs para la fachada materializable con builtins.toFile."""
    return [(toolchain["components"][name]["facadeDrvPath"], ["out"])
            for name in component_names(toolchain)]


def toolchain_hash_inputs(toolchain: dict) -> list[tuple[str, list[str]]]:
    return [(toolchain["components"][name]["hashInput"], ["out"])
            for name in component_names(toolchain)]


def hidden_toolchain_drvs(toolchain: dict) -> dict:
    """Tabla hiddenDrvs {facadeDrvPath: {name, content, deps}} para el flake."""
    comps = toolchain["components"]
    by_path = {c["facadeDrvPath"]: n for n, c in comps.items()}
    table = {}
    for name in component_names(toolchain):
        comp = comps[name]
        refs = sorted(set(re.findall(r'"(/data/[^"]+\.drv)"',
                                      comp["drvContent"])))
        deps = []
        for ref in refs:
            if ref not in by_path:
                raise RecipeV4Error(
                    f"drvContent de {name!r} referencia un drv ausente del "
                    f"toolchain: {ref}")
            deps.append(ref)
        facade_base = comp["facadeDrvPath"].rsplit("/", 1)[-1]
        # builtins.toFile recibe el nombre de la derivación SIN el prefijo hash
        # (hash32-drvName.drv -> drvName.drv); su path calculado coincide con
        # facadeDrvPath.
        drv_name = facade_base.split("-", 1)[1] if "-" in facade_base \
            else facade_base
        table[comp["facadeDrvPath"]] = {
            "name": drv_name,
            "content": comp["drvContent"],
            "deps": deps,
        }
    return table


def _script_lines(toolchain: dict, deb: str, pname: str, version: str,
                   arch: str, url: str, sha256: str, deps: str) -> list[str]:
    """Líneas del script v4 con valores ya resueltos (rutas o interpolación Nix).

    El mismo constructor se usa para el manifiesto Nix (valores ``${...}`` de
    Nix) y para gen-flake (valores concretos), de modo que el texto del builder
    es idéntico en ambos caminos.
    """
    store_dir = toolchain["storeDir"]
    prefix = store_dir.rsplit("/nix/store", 1)[0]
    if not prefix:
        prefix = PREFIX_DEFAULT
    manifest_arch = toolchain["arch"]
    p = path_env(toolchain)
    lp = lib_path_env(toolchain)
    lines = [
        f"export PATH='{p}'",
        f"export LD_LIBRARY_PATH='{lp}'",
        "set -e",
        'case "$BASH" in',
        f"  {store_dir}/*) ;;",
        '  *) echo "ERROR: Recipe v4 bash no es del store inmutable: $BASH" >&2; exit 1 ;;',
        "esac",
        '_rv4_arch=$(uname -m) || { echo "ERROR: Recipe v4 no pudo detectar la arquitectura" >&2; exit 1; }',
        'case "$_rv4_arch" in',
        f"  {manifest_arch}) ;;",
        f'  *) echo "ERROR: Recipe v4 arquitectura $_rv4_arch no coincide con '
        f'{manifest_arch} (ABI incompatible)" >&2; exit 1 ;;',
        "esac",
        "unset _rv4_arch",
    ]
    path_cmds = " ".join(REQUIRED_PATH_COMMANDS)
    lines += [
        f"for _rv4_tool in {path_cmds}; do",
        '  _rv4_resolved=$(command -v "$_rv4_tool") || {',
        '    echo "ERROR: Recipe v4 falta herramienta inmutable: $_rv4_tool" >&2',
        "    exit 1",
        "  }",
        '  case "$_rv4_resolved" in',
        f"    {store_dir}/*) ;;",
        '    *) echo "ERROR: Recipe v4 herramienta fuera del store inmutable: '
        '$_rv4_tool -> $_rv4_resolved" >&2; exit 1 ;;',
        "  esac",
        "done",
        "unset _rv4_tool _rv4_resolved",
        "mkdir -p $out",
        f'"$(command -v dpkg-deb)" -x {deb} $out/.deb',
        "if [ -d $out/.deb/data/data/com.termux/files/usr ]; then",
        "  find $out/.deb/data/data/com.termux/files/usr -mindepth 1 \\",
        "    -maxdepth 1 -exec mv -t $out -- {} +",
        "fi",
        'if [ -n "$(find $out/.deb -mindepth 1 ! -type d -print -quit '
        '2>/dev/null)" ]; then',
        f'  echo "ERROR: payload fuera de {prefix}:" >&2',
        "  find $out/.deb -mindepth 1 ! -type d | head -50 >&2",
        "  exit 1",
        "fi",
        "rm -rf $out/.deb",
        "mkdir -p $out/nix-support/control",
        f'"$(command -v dpkg-deb)" -e {deb} $out/nix-support/control',
    ]
    norm = _load_recipe_v3().normalization_block(prefix, 0)
    lines.extend(norm.split("\n"))
    lines += [
        "printf 'pkg=%s\\nversion=%s\\narch=%s\\nurl=%s\\nsha256=%s\\n' \\",
        f"  {pname} {version} {arch} {url} {sha256} "
        "> $out/nix-support/termux-meta",
        f"printf '%s\\n' {deps} > $out/nix-support/termux-deps",
    ]
    return lines


def builder_script(pkg: dict, deb_path: str, dep_paths: list[str],
                    toolchain: dict) -> str:
    """Script bash de Recipe v4 para un paquete concreto (usado por gen-flake)."""
    if not isinstance(toolchain, dict):
        raise RecipeV4Error("Recipe v4 requiere toolchain validado")
    if pkg.get("recipe_version") != RECIPE_VERSION:
        raise RecipeV4Error(
            f"builder_script v4 recibió recipe_version "
            f"{pkg.get('recipe_version')!r}")
    for key in ("toolchainId", "toolchainDigest"):
        if pkg.get(key) != toolchain.get(key):
            raise RecipeV4Error(
                f"{key} del paquete ausente o ajeno al manifiesto")
    lines = _script_lines(
        toolchain,
        deb=deb_path,
        pname=str(pkg["pname"]),
        version=str(pkg["version"]),
        arch=str(pkg["arch"]),
        url=str(pkg["url"]),
        sha256=str(pkg["sha256"]),
        deps=" ".join(dep_paths),
    )
    # Nix indented strings (''\n...\n'') conservan el salto final de línea:
    # el script Python debe terminar igual para que el ATerm sea idéntico.
    return "\n".join(lines) + "\n"


def derivation_script_v4(pkg: dict, deb_path: str, dep_paths: list[str],
                           toolchain: dict) -> str:
    return builder_script(pkg, deb_path, dep_paths, toolchain)


def default_nix_v4(toolchain: dict) -> str:
    """default.nix del conversor para Recipe v4 (builder inmutable del store)."""
    validate_toolchain(toolchain)
    comps = toolchain["components"]
    names = component_names(toolchain)
    digest = toolchain["toolchainDigest"]
    tid = toolchain["toolchainId"]
    system = toolchain["system"]
    store_dir = toolchain["storeDir"]
    bash = bash_path(toolchain)
    script_lines = _script_lines(
        toolchain,
        deb="${deb}",
        pname="${pname}",
        version="${version}",
        arch="${arch}",
        url="${url}",
        sha256="${sha256}",
        deps='${builtins.concatStringsSep " " depPaths}',
    )
    # Indentación 10 dentro de la cadena ''...'' de Nix: Nix elimina la
    # indentación común y el script resultante coincide byte a byte con
    # builder_script() de gen-flake.
    indent = " " * 10
    script_nix = "\n".join((indent + line) if line else ""
                            for line in script_lines)
    comp_lines = []
    for name in names:
        c = comps[name]
        comp_lines.append(
            f'    "{name}" = {{ outPath = "{c["outPath"]}"; '
            f'drvPath = "{c["drvPath"]}"; }};')
    names_nix = " ".join(f'"{n}"' for n in names)
    return f'''\
let
  prefix = "{PREFIX_DEFAULT}";
  spec = builtins.fromJSON (builtins.readFile ./packages.json);

  recipeVersion = {RECIPE_VERSION};
  expectedToolchainId = "{tid}";
  expectedToolchainDigest = "{digest}";
  expectedSystem = "{system}";
  expectedStoreDir = "{store_dir}";

  # Toolchain inmutable: cada componente es un output S1 histórico fijado por
  # outPath+drvPath. appendContext declara su derivación como inputDrv real
  # (no basta con una cadena que "parezca" un store path).
  toolchainData = {{
{chr(10).join(comp_lines)}
  }};
  tcOut = name:
    builtins.appendContext toolchainData.${{name}}.outPath {{
      ${{toolchainData.${{name}}.drvPath}} = {{ outputs = [ "out" ]; }};
    }};
  immutablePath = builtins.concatStringsSep ":"
    (map (n: (tcOut n) + "/bin") [ {names_nix} ]);
  immutableLibPath = builtins.concatStringsSep ":"
    (map (n: (tcOut n) + "/lib") [ {names_nix} ]);
  bashPath = (tcOut "bash") + "/bin/bash";

  importDeb = {{ pname, version, arch, system, url, sha256, depends ? [ ], nixInputDepends ? null, recipe_version ? 1, toolchainDigest ? "", toolchainId ? "", ... }}:
    let
      safeVersion = builtins.replaceStrings [ ":" "~" ] [ "_" "_" ] version;
      deb = builtins.fetchurl {{
        inherit url sha256;
        name = "termux-${{pname}}-${{safeVersion}}-${{arch}}.deb";
      }};
      effectiveDepends = if nixInputDepends != null then nixInputDepends else depends;
      depPaths = map (d: "${{built.${{d}}}}") effectiveDepends;
    in
    if recipe_version != recipeVersion then
      throw "Recipe v4: recipe_version=${{toString recipe_version}} (esperado ${{toString recipeVersion}}) en ${{pname}}"
    else if system != expectedSystem then
      throw "Recipe v4: system=${{system}} no coincide con toolchain ${{expectedSystem}}"
    else if toolchainDigest != expectedToolchainDigest then
      throw "Recipe v4: toolchainDigest de ${{pname}} no coincide con el manifiesto"
    else if toolchainId != expectedToolchainId then
      throw "Recipe v4: toolchainId de ${{pname}} no coincide con el manifiesto"
    else
    derivation {{
      name = "termux-${{pname}}-${{safeVersion}}-${{arch}}";
      inherit system;
      PATH = immutablePath;
      LD_LIBRARY_PATH = immutableLibPath;
      builder = bashPath;
      args = [
        "--noprofile"
        "--norc"
        "-e"
        "-o"
        "pipefail"
        "-c"
        ''
{script_nix}
        ''
      ];
    }};

  built = builtins.mapAttrs (name: p: importDeb p) spec;
in
built
'''


def recipe_contract(toolchain: dict) -> dict:
    """Contrato público/privado de identidad de Recipe v4 para catalog.json."""
    validate_toolchain(toolchain)
    return {
        "schema": 1,
        "recipeVersion": RECIPE_VERSION,
        "stage": "immutable-toolchain",
        "pinned": True,
        "enabledByDefault": False,
        "selection": "explicit-per-package",
        "supportedRecipeVersions": [1, 2, 3, 4],
        "catalogGeneration": "recipe-v4-private",
        "builder": bash_path(toolchain),
        "path": path_env(toolchain),
        "ldLibraryPath": lib_path_env(toolchain),
        "requiredToolBindings": dict(sorted(REQUIRED_TOOL_BINDINGS.items())),
        "requiredPathCommands": list(REQUIRED_PATH_COMMANDS),
        "platformDependencies": {
            "androidSystemLoader": "/system/bin/linker64",
            "bionicLibraries": ["libc.so", "libm.so", "libdl.so", "liblog.so"],
            "note": (
                "Dependencias legítimas de la plataforma Android (loader y "
                "Bionic del sistema); no son herramientas mutables de Termux "
                "y no se sustituyen por $PREFIX/bin."
            ),
        },
        "toolchainId": toolchain["toolchainId"],
        "toolchainDigest": toolchain["toolchainDigest"],
        "arch": toolchain["arch"],
        "system": toolchain["system"],
        "bootstrapBoundary": {
            "independentOfRecipeV4": True,
            "constructedWith": "historical-s1-recipe-v1",
            "reason": (
                "El toolchain son outputs S1 inmutables de la receta v1 "
                "fijados por .deb URL+sha256 y outPath/drvPath; Recipe v4 los "
                "consume como inputs y nunca los construye."
            ),
        },
        "historicalRecipesUnchanged": [1, 2, 3],
    }
