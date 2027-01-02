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
campos pesados (``drvPath`` y el contexto de ``outPath``) son perezosos:
``builtins.toFile`` escribe el .drv reconstruido en el store y
``builtins.appendContext`` añade a ``outPath`` el contexto
``{ "<p.drvPath>" = { outputs = [ "out" ]; }; }`` para que al usarlo en otra
derivación Nix declare el ``inputDrv`` correcto y materialice/sustituya su
cierre desde la cache firmada. Nix valida sus invariantes (nombre y output
paths) y lo usa para realizar la salida; como el store path de salida es el
mismo que el de la cache publicada, se sustituye sin compilar ni descargar
el .deb. ``nix search`` y ``nix flake show`` solo leen type/name/meta y no
fuerzan ``outPath``/``drvPath`` (ni materializan el catálogo).

Validación: con ``--catalog-tsv`` solo se exponen los paquetes cuya salida
reconstruida coincide exactamente con el store path publicado en
catalog.tsv; el resto se lista en el informe de omisiones (catálogo en
sincronización o pendiente de construir). El `.drv` reconstruido se valida
contra el Deriver publicado de hello en tests y en el workflow
`flake-eval` (y `nix build` materializa el mismo outPath desde la cache).

Autonomía S2 (``meta.autonomy``): opcional con ``--autonomy-json FILE``.
Sin archivo (p. ej. ``publish-cache.sh``) todos los paquetes quedan
``"unclassified"``. Formato aceptado del JSON:

    {"packages": {"hello": {"class": "autonomous",
                            "storePath": "/.../nix/store/<hash>-termux-hello-...",
                            "verified": false, "evidence": "run 123"}}}

o forma abreviada ``{"packages": {"hello": "static:autonomous"}}`` (también
se acepta el mapa de paquetes en la raíz sin la clave ``packages``). Reglas:

- clase estática válida (``autonomous``, ``path-adaptable``, ``wrapper``,
  ``rebuild-required``, ``special``) ⇒ ``meta.autonomy = "static:<clase>"``;
- ``"verified-s2"`` solo si ``"verified": true`` y trae evidencia
  (``evidence`` o ``run`` no vacío); si falta evidencia se queda en
  ``static:<clase>``;
- ``storePath`` presente debe coincidir exactamente con el ``outPath``
  reconstruido del paquete; si no coincide ⇒ ``"unclassified"`` (fail-closed);
- JSON inválido o estructura incorrecta ⇒ error claro (código de salida no 0);
  clase desconocida en una entrada ⇒ esa entrada se ignora ⇒ ``unclassified``
  y se anota en el informe (``autonomy.ignored``).

Paquetes S2 (``--s2-packages RECIPE``): opcional. ``scripts/s2-package.py``
calcula derivaciones input-addressed reproducibles con ``inputDrvs`` del
origen/dependencias/herramientas y ``inputSrcs`` con los scripts versionados.
Se exponen en el flake con su attr declarado (por defecto ``s2-<origen>``)
sin tocar los atributos S1 (``ripgrep``, ``zlib``, ...) ni ``catalog.tsv``.
``meta.autonomy`` es ``verified-s2`` solo con ``verified: true`` +
``evidence``/``run`` + ``review`` y clase autónoma; sin evidencia queda
``static:<clase>`` o ``unclassified`` (fail-closed).

Uso:
    scripts/gen-flake.py --packages-json packages.json --arch x86_64 \
        --catalog-tsv catalog.tsv --out-dir build/termux-flake \
        [--generated TIMESTAMP] [--report FILE] [--autonomy-json FILE] \
        [--s2-packages s2/packages.json]
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tarfile
from pathlib import Path

PREFIX = "/data/data/com.termux/files/usr"
STORE_DIR = PREFIX + "/nix/store"
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"
SUPPORTED_ARCHES = ("x86_64", "aarch64")
# Clases estáticas de S2 (docs/S2-AUTONOMY.md); la precedencia la decide el
# clasificador offline, aquí solo se valida el nombre.
AUTONOMY_CLASSES = (
    "autonomous",
    "path-adaptable",
    "wrapper",
    "rebuild-required",
    "special",
)
AUTONOMY_DEFAULT = "unclassified"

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
    # openssl es el paquete de bibliotecas/headers; el ejecutable CLI vive
    # en el paquete dividido openssl-tool. La app `openssl` se mapea aparte.
    "openssl-tool": "openssl",
}

# Mapeo de apps del flake que no coinciden con packages.<nombre>: paquetes
# divididos donde el ejecutable vive en otro paquete del catálogo. Se emite en
# catalog.json (data.appOverrides) para que flake.nix lo consuma sin hardcodear
# el nombre del paquete en la plantilla.
APP_OVERRIDES = {
    "openssl": {"package": "openssl-tool", "path": "bin/openssl"},
}

# Requisitos por paquete para la derivación `termux-repair`. La reparación
# copia el output base (sin rebuild del paquete) y añade un wrapper que fija
# las rutas reales del store (ejecutable, librerías del cierre, preload,
# VIMRUNTIME/Lua) y expone parsers Tree-sitter/módulos Lua del cierre. Así no
# se depende de $PREFIX mutable ni de paquetes instalados globalmente.
REPAIR_REQUIREMENTS = {
    "vim": {
        "executable": "libexec/vim/vim",
        "mainProgram": "vim",
    },
    "neovim": {
        "executable": "libexec/nvim/nvim",
        "mainProgram": "nvim",
        # La dependencia de runtime libc++ pertenece al proveedor
        # libandroid-spawn (ver RUNTIME_DEPENDENCY_OWNERS), no al wrapper de
        # la aplicación. El wrapper no añade parches de dependencias ajenas.
        "preloadPackage": "luajit",
        "preloadPath": "lib/libluajit.so",
        "env": {"VIMRUNTIME": "share/nvim/runtime"},
        "parserDir": "share/nvim/runtime/parser",
        "luaRoot": "share/nvim/termux-lua",
        "luaVersion": "5.1",
    },
}

# NPS-008: modelo de propiedad de dependencias de runtime. Una librería que
# necesita otra biblioteca compartida para cargar (p. ej. libandroid-spawn ->
# libc++_shared.so) declara la dependencia en su propio proveedor, no en un
# wrapper de aplicación que la consume. El catálogo puede publicar
# ``runtimeDeps`` por paquete desde Workstream B; hasta que lo haga, este
# registro explícito del propietario conserva el contrato sin tocar la
# derivación S1 ni su outPath/hashInput.
RUNTIME_DEPENDENCY_OWNERS = {
    "libandroid-spawn": ["libc++"],
}

# NPS-006: contrato explícito de herramientas del builder S1. Las derivaciones
# S1 publicadas usan el bash y las herramientas mutables de $PREFIX/bin; su
# ATerm/outPath está fijado por la cache firmada, así que cambiarlas ahora
# rompería la paridad canónica. Este contrato declara las herramientas y deja
# la migración a inputs inmutables como etapa explícita (recipe v4 / nueva
# generación de catálogo), no como una falsa corrección de la evaluación
# offline.
S1_BUILDER_CONTRACT = {
    "schema": 1,
    "stage": "parity-locked-s1",
    "pinned": False,
    "builder": f"{PREFIX}/bin/bash",
    "path": f"{PREFIX}/bin",
    "mutablePrefixTools": [
        "bash", "cp", "dpkg-deb", "find", "mkdir", "printf", "rm",
    ],
    "requiredToolPackages": [
        "bash", "coreutils", "findutils", "dpkg",
    ],
    "reason": (
        "La paridad con .drv/outPath firmados de la cache S1 fija el builder "
        "y PATH al prefijo Termux mutable; cambiarlos invalida la sustitución "
        "desde la cache publicada."
    ),
    "migration": (
        "Recipe v4 debe declarar crew/inputs inmutables del store para bash, "
        "coreutils, findutils y dpkg-deb y reconstruir una generación nueva "
        "del catálogo con la cache/firma correspondientes; la evaluación "
        "offline no corrige esta dependencia mutable."
    ),
}


def s1_builder_contract() -> dict:
    """Copia JSON-serializable del contrato del builder S1 (NPS-006)."""
    return json.loads(json.dumps(S1_BUILDER_CONTRACT, sort_keys=True))


def runtime_deps_for_pname(pname: str, pkg: dict | None = None) -> list[str]:
    """Dependencias de runtime que posee el proveedor ``pname`` (NPS-008)."""
    declared = None
    if isinstance(pkg, dict):
        declared = pkg.get("runtimeDeps")
    if declared is not None:
        if not isinstance(declared, list) or any(
                not isinstance(x, str) or not x for x in declared):
            raise SystemExit(
                f"gen-flake: runtimeDeps inválido en {pname!r}: {declared!r}")
        deps = list(dict.fromkeys(declared))
    else:
        deps = list(RUNTIME_DEPENDENCY_OWNERS.get(pname, []))
    return sorted(dict.fromkeys(deps))


# Ruta real del ejecutable dentro del output del paquete. No se asume `bin/`:
# los paquetes originales de Termux usan alternatives (vim mueve el binario a
# libexec/vim/vim y el postinst crea $PREFIX/bin/vim). `nix run` debe apuntar
# al ejecutable real del store, no a un enlace que nace en la activación.
MAIN_PROGRAM_PATHS = {
    "hello": "bin/hello",
    "python": "bin/python3",
    "git": "bin/git",
    "vim": "libexec/vim/vim",
    "neovim": "bin/nvim",
    "ripgrep": "bin/rg",
    "fish": "bin/fish",
    "nano": "bin/nano",
    "curl": "bin/curl",
    "7zip": "bin/7z",
    "bash": "bin/bash",
    "coreutils": "bin/ls",
    "openssl-tool": "bin/openssl",
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bundle_sha256(root: Path) -> str:
    """Hash determinista de un árbol de ficheros (rutas + contenido).

    Se usa para verificar que el ``termuxpkgs/`` empaquetado en el flake
    publicado corresponde exactamente a la copia del commit bajo prueba.
    Excluye ``__pycache__`` y ``*.pyc``. El mismo algoritmo lo implementan
    ``scripts/termuxpkgs-hash.py`` (workflow) y el runner M15 (AVD).
    """
    h = hashlib.sha256()
    files = sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and p.suffix != ".pyc"
    )
    for path in files:
        rel = path.relative_to(root).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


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


def _load_recipe_v3():
    path = Path(__file__).resolve().with_name("termux-recipe-v3.py")
    spec = importlib.util.spec_from_file_location("termux_recipe_v3", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"gen-flake: no se pudo cargar la receta v3: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_recipe_v4():
    path = Path(__file__).resolve().with_name("termux-recipe-v4.py")
    spec = importlib.util.spec_from_file_location("termux_recipe_v4", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"gen-flake: no se pudo cargar la receta v4: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_recipe_v4_toolchain(path: Path | None, system: str) -> dict:
    """Carga/valida el toolchain Recipe v4 para un sistema dado."""
    mod = _load_recipe_v4()
    arch = system[:-len("-android")] if system.endswith("-android") else system
    try:
        return mod.load_toolchain(path, arch=arch, system=system)
    except mod.RecipeV4Error as exc:
        raise SystemExit(f"gen-flake: Recipe v4 toolchain inválido: {exc}")


def _validate_v4_pkg(pkg: dict, toolchain: dict) -> None:
    if pkg.get("recipe_version") != 4:
        return
    for key in ("toolchainId", "toolchainDigest"):
        if pkg.get(key) != toolchain.get(key):
            raise SystemExit(
                f"gen-flake: {key} del paquete ausente o distinto del "
                "manifiesto Recipe v4")


def _manifest_has_v4(packages: dict) -> bool:
    return any(
        isinstance(p, dict) and p.get("recipe_version") == 4
        for p in packages.values())


def _validate_manifest_generations(packages: dict,
                                    toolchain: dict | None) -> None:
    """Valida selección explícita v1/v2/v3/v4 y metadata obligatoria."""
    rv4_mod = _load_recipe_v4()
    for name, pkg in sorted(packages.items()):
        if not isinstance(pkg, dict):
            raise SystemExit(f"gen-flake: entrada inválida en packages.json: {name}")
        try:
            rv4_mod.validate_package_metadata(pkg, toolchain)
        except rv4_mod.RecipeV4Error as exc:
            raise SystemExit(
                f"gen-flake: metadata de receta inválida en {name}: {exc}"
            ) from exc


def _derivation_inputs(pkg: dict, deb: str, dep_paths: list[str],
                        toolchain: dict | None):
    """Devuelve (script, builder, path_env, extra_env, args) por generación."""
    rv = pkg.get("recipe_version", 1)
    if rv == 4:
        rv4_mod = _load_recipe_v4()
        if toolchain is None:
            raise SystemExit(
                "gen-flake: Recipe v4 requiere --recipe-v4-toolchain / "
                "manifiesto de toolchain")
        script = derivation_script_v4(pkg, deb, dep_paths, toolchain)
        return (script, rv4_mod.bash_path(toolchain),
                rv4_mod.path_env(toolchain),
                {"LD_LIBRARY_PATH": rv4_mod.lib_path_env(toolchain)},
                ["--noprofile", "--norc", "-e", "-o", "pipefail", "-c",
                 script])
    script = derivation_script(pkg, deb, dep_paths)
    return script, None, None, None, ["-c", script]


def _v4_masked_inputs(toolchain: dict | None) -> list[tuple[str, list[str]]]:
    if toolchain is None:
        return []
    return _load_recipe_v4().toolchain_hash_inputs(toolchain)


def _v4_publication_inputs(toolchain: dict | None) -> list[tuple[str, list[str]]]:
    if toolchain is None:
        return []
    return _load_recipe_v4().toolchain_input_drvs(toolchain)


def _v4_facade_inputs(toolchain: dict | None) -> list[tuple[str, list[str]]]:
    if toolchain is None:
        return []
    return _load_recipe_v4().toolchain_facade_input_drvs(toolchain)


def _v4_hidden_inputs(toolchain: dict | None) -> list[str]:
    if toolchain is None:
        return []
    return sorted(c["facadeDrvPath"]
                  for c in toolchain["components"].values())


def derivation_script_v3(pkg: dict, deb_path: str, dep_paths: list[str]) -> str:
    """Receta v3: script v2 + bloque determinista de normalización de symlinks.

    Debe coincidir exactamente con el builder de DEFAULT_NIX_V3 del conversor
    para que drvPath/outPath reconstruidos sean idénticos a los construidos.
    """
    script = derivation_script_v2(pkg, deb_path, dep_paths)
    marker = f"{PREFIX}/bin/dpkg-deb -e {deb_path} $out/nix-support/control"
    if marker not in script:
        raise SystemExit("gen-flake: script v2 sin línea de control esperada")
    norm = _load_recipe_v3().normalization_block(PREFIX, 0)
    return script.replace(marker, marker + "\n" + norm, 1)


def derivation_script_v4(pkg: dict, deb_path: str, dep_paths: list[str],
                           toolchain: dict) -> str:
    """Receta v4: builder inmutable del store (ver scripts/termux-recipe-v4.py).

    Debe coincidir exactamente con el script de default_nix_v4 del conversor
    para que drvPath/outPath reconstruidos sean idénticos a los construidos.
    """
    mod = _load_recipe_v4()
    try:
        _validate_v4_pkg(pkg, toolchain)
        return mod.builder_script(pkg, deb_path, dep_paths, toolchain)
    except mod.RecipeV4Error as exc:
        raise SystemExit(f"gen-flake: Recipe v4 inválida: {exc}")


def derivation_script(pkg: dict, deb_path: str, dep_paths: list[str],
                        toolchain: dict | None = None) -> str:
    """Emula la cadena indentada ''...'' de default.nix (indentación 10)."""
    rv = pkg.get("recipe_version", 1)
    if rv == 4:
        if toolchain is None:
            raise SystemExit(
                "gen-flake: Recipe v4 requiere --recipe-v4-toolchain / "
                "manifiesto de toolchain")
        return derivation_script_v4(pkg, deb_path, dep_paths, toolchain)
    if rv == 3:
        return derivation_script_v3(pkg, deb_path, dep_paths)
    if rv == 2:
        return derivation_script_v2(pkg, deb_path, dep_paths)
    if rv not in (1, None):
        raise SystemExit(f"gen-flake: recipe_version desconocido: {rv!r}")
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


def derivation_script_v2(pkg: dict, deb_path: str, dep_paths: list[str]) -> str:
    """Receta v2 (opt-in): mueve el prefijo extraído en vez de copiarlo."""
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
            find $out/.deb/data/data/com.termux/files/usr -mindepth 1 \\
              -maxdepth 1 -exec mv -t $out -- {{}} +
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
              args: list[str], builder: str | None = None,
              path_env: str | None = None,
              extra_env: dict[str, str] | None = None) -> str:
    """Serialización ATerm idéntica a Derivation::unparse de Nix 2.36."""
    builder_value = builder or f"{PREFIX}/bin/bash"
    env = {
        "PATH": path_env or f"{PREFIX}/bin",
        "builder": builder_value,
        "name": drv_name,
        "out": out_env,
        "system": system,
    }
    for key, value in sorted((extra_env or {}).items()):
        env[key] = value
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
            + aterm_string(builder_value) + ","
            + aterm_list([aterm_string(a) for a in args]) + ","
            + env_s + ")")


def _break_runtime_cycle_edges(graph: dict[str, list[str]]) -> tuple[
        dict[str, list[str]], dict[str, list[str]]]:
    """Corte determinista de aristas de retorno en ciclos runtime.

    Debe coincidir con ``break_runtime_cycle_edges`` del conversor: así un
    manifiesto convertido con el corte ya aplicado y otro que llegue con el
    ciclo completo producen los mismos ``inputDrvs`` acíclicos. Las
    dependencias runtime declaradas se conservan como metadatos.
    """
    color = {node: 0 for node in graph}
    kept: dict[str, list[str]] = {node: [] for node in graph}
    dropped: dict[str, list[str]] = {}
    for root in sorted(graph):
        if color[root] != 0:
            continue
        color[root] = 1
        stack: list[tuple[str, int]] = [(root, 0)]
        while stack:
            node, idx = stack[-1]
            deps = graph.get(node, [])
            if idx >= len(deps):
                color[node] = 2
                stack.pop()
                continue
            dep = deps[idx]
            stack[-1] = (node, idx + 1)
            if dep == node:
                dropped.setdefault(node, []).append(dep)
                continue
            if dep not in graph:
                kept[node].append(dep)
                continue
            if color[dep] == 1:
                dropped.setdefault(node, []).append(dep)
                continue
            kept[node].append(dep)
            if color[dep] == 0:
                color[dep] = 1
                stack.append((dep, 0))
    return kept, dropped


def _find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    """Devuelve un ciclo simple si el grafo no es acíclico (DFS iterativo)."""
    color = {node: 0 for node in graph}
    path: list[str] = []
    pos: dict[str, int] = {}
    for root in sorted(graph):
        if color[root] != 0:
            continue
        color[root] = 1
        pos[root] = len(path)
        path.append(root)
        stack: list[tuple[str, int]] = [(root, 0)]
        while stack:
            node, idx = stack[-1]
            deps = graph.get(node, [])
            if idx >= len(deps):
                color[node] = 2
                path.pop()
                pos.pop(node, None)
                stack.pop()
                continue
            dep = deps[idx]
            stack[-1] = (node, idx + 1)
            if dep not in color:
                continue
            if color[dep] == 1:
                return path[pos[dep]:] + [dep]
            if color[dep] == 0:
                color[dep] = 1
                pos[dep] = len(path)
                path.append(dep)
                stack.append((dep, 0))
    return None


def _build_dependency_names(pkg: dict) -> list[str]:
    """Nombres de dependencias de build (solo metadatos; nunca runtime).

    Acepta las formas emitidas por el resolvedor multirrepo
    (``build_depends`` como grupos de dicts) y variantes de lista de nombres
    o tuplas ``(name, op, version)``. No se inventan capacidades: solo se
    usa para fallar cerrado si el manifiesto declara un ciclo de build.
    """
    names: list[str] = []
    groups = []
    for field in ("build_depends_groups", "build_depends"):
        raw = pkg.get(field)
        if isinstance(raw, list):
            groups.extend(raw)
    for group in groups:
        alts = group if isinstance(group, list) else [group]
        for alt in alts:
            if isinstance(alt, str):
                name = alt
            elif isinstance(alt, dict):
                name = alt.get("name")
            elif isinstance(alt, (list, tuple)) and alt:
                name = alt[0]
            else:
                name = None
            if isinstance(name, str) and name and name not in names:
                names.append(name)
    return names


def _dedupe_drv_inputs(
        inputs: list[tuple[str, list[str]]]) -> list[tuple[str, list[str]]]:
    merged: dict[str, list[str]] = {}
    for path, outs in inputs:
        bucket = merged.setdefault(path, [])
        for out in outs:
            if out not in bucket:
                bucket.append(out)
    return [(path, merged[path]) for path in sorted(merged)]


def reconstruct(packages: dict, system: str,
                 toolchain: dict | None = None) -> dict:
    """Reconstruye el .drv y la salida de cada paquete del manifiesto."""
    drvs: dict[str, dict] = {}
    state: dict[str, int] = {}
    rv4_any = _manifest_has_v4(packages)
    rv4_mod = _load_recipe_v4() if rv4_any else None
    if rv4_any:
        if toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta el manifiesto "
                "de toolchain")
        try:
            rv4_mod.validate_toolchain(toolchain, system=system)
        except rv4_mod.RecipeV4Error as exc:
            raise SystemExit(
                f"gen-flake: Recipe v4 toolchain inválido: {exc}") from exc
    _validate_manifest_generations(packages, toolchain)

    # NPS-013: ``depends`` es el grafo runtime (puede tener ciclos válidos de
    # metadatos Debian). Los ``inputDrvs`` de Nix deben ser acíclicos: se
    # cortan las aristas de retorno de forma determinista (o se respeta el
    # corte ya registrado por el conversor en ``nixInputDepends``). Un ciclo
    # de build declarado en metadatos es imposible de construir y falla
    # cerrado.
    declared: dict[str, list[str]] = {}
    for name, pkg in sorted(packages.items()):
        if not isinstance(pkg, dict):
            raise SystemExit(f"gen-flake: entrada inválida en packages.json: {name}")
        deps = []
        for dep in pkg.get("depends", []) or []:
            dep = str(dep)
            if dep == name or dep in deps:
                continue
            if dep not in packages:
                raise SystemExit(
                    f"gen-flake: {name} depende de {dep}, ausente del manifiesto")
            deps.append(dep)
        declared[name] = deps
    cycle_graph = {name: list(deps) for name, deps in declared.items()}
    computed_kept, computed_dropped = _break_runtime_cycle_edges(cycle_graph)
    effective: dict[str, list[str]] = {}
    dropped_by_pkg: dict[str, list[str]] = {}
    for name in declared:
        supplied = packages[name].get("nixInputDepends")
        if supplied is not None:
            if not isinstance(supplied, list):
                raise SystemExit(
                    f"gen-flake: nixInputDepends inválido en {name!r}")
            eff: list[str] = []
            for dep in supplied:
                dep = str(dep)
                if dep == name or dep in eff:
                    continue
                if dep not in declared[name]:
                    raise SystemExit(
                        f"gen-flake: nixInputDepends de {name!r} incluye {dep!r} "
                        "que no está en depends")
                eff.append(dep)
        else:
            eff = list(computed_kept[name])
        effective[name] = eff
        dropped = [d for d in declared[name] if d not in eff]
        if dropped:
            dropped_by_pkg[name] = dropped
    cycle = _find_cycle(effective)
    if cycle is not None:
        raise SystemExit(
            "gen-flake: inputDrvs Nix cíclicos (nixInputDepends/depends): "
            + " -> ".join(cycle))
    build_graph: dict[str, list[str]] = {}
    for name, pkg in sorted(packages.items()):
        build_graph[name] = [
            d for d in _build_dependency_names(pkg) if d in packages]
    build_cycle = _find_cycle(build_graph)
    if build_cycle is not None:
        raise SystemExit(
            "gen-flake: ciclo de dependencias de build: "
            + " -> ".join(build_cycle))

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
        for dep in effective[name]:
            if dep not in packages:
                raise SystemExit(
                    f"gen-flake: {name} depende de {dep}, ausente del manifiesto")
            deps.append((dep, compute(dep)))
        dep_paths = [di["out_path"] for _d, di in deps]
        is_v4 = pkg.get("recipe_version") == 4
        deb = fixed_flat_path(
            f"termux-{pname}-{safe}-{arch}.deb", pkg["sha256"])
        script, builder, path_env, extra_env, args = _derivation_inputs(
            pkg, deb, dep_paths, toolchain)
        masked_inputs = [(di["hash_input"], ["out"]) for _d, di in deps]
        if is_v4:
            masked_inputs += _v4_masked_inputs(toolchain)
        masked_inputs = _dedupe_drv_inputs(masked_inputs)
        # Hash de la derivación con outputs enmascarados (Nix 2.36).
        masked = aterm_drv(
            drv_name=drv_name, system=system, out_path="", out_env="",
            input_drvs=masked_inputs, input_srcs=[deb], args=args,
            builder=builder, path_env=path_env, extra_env=extra_env)
        drv_hash = sha256_hex(masked.encode())
        out_path = make_output_path(drv_hash, drv_name)
        # hashInput: salida presente; lo usan los derivados como clave.
        preserved = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked_inputs, input_srcs=[deb],
            args=args, builder=builder, path_env=path_env,
            extra_env=extra_env)
        hash_input = sha256_hex(preserved.encode())
        # Derivación original publicada (referencias = inputs base; su
        # store path es el Deriver del narinfo). Solo se usa para verificar.
        published_inputs = [(di["published_drv_path"], ["out"])
                             for _d, di in deps]
        if is_v4:
            published_inputs += _v4_publication_inputs(toolchain)
        published_inputs = _dedupe_drv_inputs(published_inputs)
        full_published = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=published_inputs, input_srcs=[deb],
            args=args, builder=builder, path_env=path_env,
            extra_env=extra_env)
        # Referencias del .drv en Nix 2.36 (Derivation::infoForDerivation):
        # inputDrvs + inputSrcs, nunca builder/PATH outputs. Para v1-v3 solo
        # había deps; v4 añade los .drv del toolchain como inputDrvs.
        refs = sorted({deb} | {path for path, _outs in published_inputs})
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
        if is_v4:
            facade_inputs += _v4_facade_inputs(toolchain)
        facade_inputs = _dedupe_drv_inputs(facade_inputs)
        full = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=facade_inputs,
            input_srcs=[deb], args=args, builder=builder,
            path_env=path_env, extra_env=extra_env)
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
            "declared_deps": list(declared[name]),
            "dropped_cycle_deps": list(dropped_by_pkg.get(name, [])),
        }
        result["recipe_version"] = int(pkg.get("recipe_version", 1))
        if is_v4:
            result["toolchain_id"] = toolchain["toolchainId"]
            result["toolchain_digest"] = toolchain["toolchainDigest"]
            result["hidden_inputs"] = _v4_hidden_inputs(toolchain)
            result["published_drv_content"] = full_published
            result["published_drv_refs"] = list(refs)
        drvs[name] = result
        state[name] = 2
        return result

    for name in sorted(packages):
        compute(name)
    return drvs


def attr_name_for(name: str) -> str:
    """Nix CLI parte el fragmento por '.', así que se sustituye por '_'."""
    return name.replace(".", "_")


def _attach_recipe_fields(entry: dict, recipe_version: int,
                           toolchain: dict | None,
                           include_historical: bool) -> None:
    """Anota la generación del paquete de forma explícita y no ambigua.

    En catálogos solo-v1/v2/v3 no se añade nada (identidad pública intacta).
    En catálogos privados que contienen v4 todos los paquetes declaran su
    ``recipeVersion``; los v4 añaden ``toolchainId``/``toolchainDigest`` y los
    hiddenInputs del toolchain inmutable.
    """
    rv = int(recipe_version)
    if include_historical or rv == 4:
        entry["recipeVersion"] = rv
    if rv == 4:
        if toolchain is None:
            raise SystemExit(
                "gen-flake: paquete Recipe v4 sin toolchain en el catálogo")
        entry["toolchainId"] = toolchain["toolchainId"]
        entry["toolchainDigest"] = toolchain["toolchainDigest"]
        hidden = set(entry.get("hiddenInputs") or [])
        hidden.update(_v4_hidden_inputs(toolchain))
        entry["hiddenInputs"] = sorted(hidden)


def _recipe_selection_summary(exposed: dict, toolchain: dict | None) -> dict:
    counts = {"1": 0, "2": 0, "3": 0, "4": 0}
    for pkg in exposed.values():
        rv = str(int(pkg.get("recipeVersion", 1)))
        counts[rv] = counts.get(rv, 0) + 1
    return {
        "schema": 1,
        "mode": "explicit-per-package",
        "supported": [1, 2, 3, 4],
        "defaultVersion": 1,
        "counts": counts,
        "v4RequiresToolchain": True,
        "toolchainId": toolchain["toolchainId"] if toolchain else "",
        "toolchainDigest": toolchain["toolchainDigest"] if toolchain else "",
    }


def package_meta(pkg: dict, system: str,
                 autonomy: str = AUTONOMY_DEFAULT) -> dict:
    meta = {
        "pname": pkg["pname"],
        "version": pkg["version"],
        "description": pkg.get("description", "") or "",
        "homepage": pkg.get("homepage", "") or "",
        "platforms": [system],
        "autonomy": autonomy or AUTONOMY_DEFAULT,
    }
    main = MAIN_PROGRAMS.get(pkg["pname"])
    if main:
        meta["mainProgram"] = main
        main_path = MAIN_PROGRAM_PATHS.get(pkg["pname"], "bin/" + main)
        meta["mainProgramPath"] = main_path
    runtime_deps = runtime_deps_for_pname(pkg["pname"], pkg)
    if runtime_deps:
        meta["runtimeDeps"] = runtime_deps
    req = REPAIR_REQUIREMENTS.get(pkg["pname"])
    if req:
        # La derivación termux-repair copia el output base y reemplaza
        # bin/<main> por un wrapper autocontenido; también cubre wrappers
        # upstream que apuntan a $PREFIX mutable (neovim bin/nvim) y enlaces
        # colgantes de alternatives (vim).
        meta["symlinkRepair"] = True
        meta["repair"] = dict(req)
        if not main:
            meta["mainProgram"] = req["mainProgram"]
            meta["mainProgramPath"] = "bin/" + req["mainProgram"]
    return meta


def _normalize_autonomy_class(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    if name.startswith("static:"):
        name = name[len("static:"):]
    return name if name in AUTONOMY_CLASSES else None


# Clases para las que se acepta la promesa verified-s2. Allowlist explícita
# y fail-closed: el resto solo puede quedar como static:<clase>.
VERIFIABLE_AUTONOMY_CLASSES = ("autonomous",)


def _has_evidence(entry: dict) -> bool:
    """Evidencia razonable: cadena no vacía tras strip; nunca bool/número."""
    for key in ("evidence", "run"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return True
    return False


def parse_autonomy_document(doc) -> tuple[dict[str, dict], dict[str, str]]:
    """Valida el documento de autonomía a formato interno por paquete.

    Devuelve ``(entries, problems)``: ``entries`` solo con clases conocidas;
    ``problems`` anota cada entrada rechazada (se quedará ``unclassified``).
    Un JSON mal formado a nivel estructural es error fatal (SystemExit).
    """
    if not isinstance(doc, dict):
        raise SystemExit(
            "gen-flake: --autonomy-json debe ser un objeto JSON en la raíz")
    if "packages" in doc:
        packages = doc["packages"]
        if not isinstance(packages, dict):
            raise SystemExit(
                "gen-flake: --autonomy-json: 'packages' debe ser un objeto")
    else:
        packages = doc
    entries: dict[str, dict] = {}
    problems: dict[str, str] = {}
    for name in sorted(packages):
        raw = packages[name]
        if not isinstance(name, str) or not name:
            problems[str(name)] = "nombre de paquete inválido"
            continue
        if isinstance(raw, str):
            cls = _normalize_autonomy_class(raw)
            if cls is None:
                problems[name] = f"clase desconocida: {raw!r}"
                continue
            entries[name] = {
                "class": cls,
                "storePath": None,
                "verified": False,
                "evidence": False,
            }
            continue
        if isinstance(raw, dict):
            raw_class = raw.get("class")
            cls = _normalize_autonomy_class(raw_class)
            if cls is None:
                problems[name] = f"clase desconocida: {raw_class!r}"
                continue
            store_path = raw.get("storePath")
            if store_path is not None and not isinstance(store_path, str):
                problems[name] = "storePath no es una cadena"
                continue
            entries[name] = {
                "class": cls,
                "storePath": store_path,
                "verified": raw.get("verified") is True,
                "evidence": _has_evidence(raw),
            }
            continue
        problems[name] = f"entrada no válida: {type(raw).__name__}"
    return entries, problems


def load_autonomy_file(path: Path) -> tuple[dict[str, dict], dict[str, str]]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"gen-flake: no se pudo leer --autonomy-json {path}: {exc}")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"gen-flake: --autonomy-json inválido ({path}): {exc}")
    return parse_autonomy_document(doc)


def resolve_autonomy(entry: dict | None, out_path: str) -> tuple[str, str | None]:
    """Devuelve (valor meta.autonomy, aviso si hubo degradación fail-closed)."""
    if entry is None:
        return AUTONOMY_DEFAULT, None
    cls = entry["class"]
    store_path = entry.get("storePath")
    if store_path is not None and store_path != out_path:
        return AUTONOMY_DEFAULT, (
            f"storePath no coincide con el outPath del paquete "
            f"({store_path} != {out_path})")
    if entry.get("verified"):
        if cls not in VERIFIABLE_AUTONOMY_CLASSES:
            return f"static:{cls}", (
                f"clase {cls} no verificable para verified-s2; "
                f"se usa static:{cls}")
        if entry.get("evidence"):
            return "verified-s2", None
        return f"static:{cls}", (
            "verified=true sin evidence/run; se usa static:" + cls)
    return f"static:{cls}", None


def load_catalog(path: Path) -> dict[str, tuple[str, str]]:
    catalog: dict[str, tuple[str, str]] = {}
    for line in path.read_text(errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            catalog[parts[0]] = (parts[1], parts[2])
    return catalog


def _load_s2_package_module():
    path = Path(__file__).resolve().parent / "s2-package.py"
    if not path.is_file():
        raise SystemExit(f"gen-flake: falta el generador S2: {path}")
    spec = importlib.util.spec_from_file_location("s2_package", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"gen-flake: no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
      # Paquetes S2 (opcional): datos de derivaciones reproducibles generados
      # por scripts/s2-package.py. Si no hay receta, packages está vacío y el
      # flake es idéntico al del catálogo S1.
      s2Data = builtins.fromJSON (builtins.readFile ./s2-packages.json);

      # Recursivo: antes de añadir el .drv de un paquete deben existir los
      # .drv de sus dependencias (checkInvariants los lee del store). Nada
      # de esto se fuerza en nix search / nix flake show: outPath/drvPath
      # son perezosos y solo se materializa el cierre de .drv al forzar un
      # paquete concreto.
      #
      # Contexto de derivación: builtins.appendContext añade a la cadena
      # outPath el contexto { "<p.drvPath>" = { outputs = [ "out" ]; }; }.
      # La clave sale de catalog.json (cadena sin contexto) y el .drv está
      # ya materializado por builtins.toFile (seq lo fuerza antes de
      # appendContext, que llama a ensurePath sobre la clave). Así, al pasar
      # outPath a un mkDerivation nuevo, Nix añade el .drv de la fachada a
      # inputDrvs y sustituye/materializa su cierre desde la cache firmada.
      # M21 (solo flake por fuente): deps de main fuera del catálogo de la
      # fuente. data.extDeps = { "<drvName>" = { content; deps = [ "<drvName>" ]; }; }
      # builtins.toFile rechaza contenido que referencia store paths
      # inexistentes, así que las deps de cada extDep deben forzarse ANTES
      # de su toFile (igual que mkPkg hace con packages.<dep>.drvPath). Una
      # dep puede ser otro extDep o un attr expuesto del flake; ambos se
      # resuelven por drvName. data.extDeps no existe en el flake de main:
      # allí extTable={} y nada de esto se fuerza (comportamiento histórico).
      extTable = data.extDeps or {};
      extDrvPaths = builtins.mapAttrs (n: e:
          let depPaths = map (d: drvPathByDrvName.${d}) e.deps;
          in builtins.seq (builtins.deepSeq depPaths true)
               (builtins.toFile (n + ".drv") e.content))
        extTable;
      hiddenTable = data.hiddenDrvs or {};
      hiddenDrvPaths = builtins.mapAttrs (p: e:
          let depPaths = map (d: hiddenDrvPaths.${d}) e.deps;
          in builtins.seq (builtins.deepSeq depPaths true)
               (builtins.toFile e.name e.content))
        hiddenTable;
      drvPathByDrvName = builtins.listToAttrs (map (a: {
          name = s1Packages.${a}.name;
          value = s1Packages.${a}.drvPath;
        }) (builtins.attrNames data.packages)) // extDrvPaths;
      mkPkg = p:
        let
          depDrvs = map (d: packages.${d}.drvPath) p.deps
            ++ map (h: hiddenDrvPaths.${h}) (p.hiddenInputs or [])
            ++ map (n: extDrvPaths.${n}) (p.extDeps or []);
          drvPathForced = builtins.seq (builtins.deepSeq depDrvs true)
            (builtins.toFile (p.name + ".drv") p.drvContent);
          outPathWithContext = builtins.seq drvPathForced
            (builtins.appendContext p.outPath {
              ${p.drvPath} = { outputs = [ "out" ]; };
            });
        in {
          type = "derivation";
          name = p.name;
          pname = p.pname;
          version = p.version;
          system = p.system;
          outputs = [ "out" ];
          outputName = "out";
          outPath = outPathWithContext;
          drvPath = drvPathForced;
          meta = p.meta // {
            platforms = p.meta.platforms or [ system ];
            autonomy = p.meta.autonomy or "unclassified";
          } // (if p ? recipeVersion
               then { recipeVersion = p.recipeVersion; } else { })
            // (if p ? toolchainDigest
               then { toolchainDigest = p.toolchainDigest; } else { });
        };

      s1Packages = builtins.mapAttrs (_: mkPkg) data.packages;

      # S2: los scripts versionados (s2-build.py, s2-adapt.py,
      # classify-autonomy.py) se materializan con builtins.toFile; su store
      # path de texto coincide con el embebido en el .drv de s2-packages.json.
      # Los inputDrvs del .drv (origen S1, dependencias del cierre y
      # herramientas) se fuerzan antes de toFile para que checkInvariants
      # pueda leer sus .drv materializados.
      s2Scripts = builtins.mapAttrs (name: s: builtins.toFile name s.content)
        (s2Data.scripts or {});
      # Pins de herramientas host fijadas (p.ej. patchelf 0.19.3 con sha256
      # de fuente): se materializan como inputSrcs y el .drv los declara.
      s2HostTools = builtins.mapAttrs (_: t: builtins.toFile t.file t.content)
        (s2Data.hostTools or {});
      mkS2Pkg = p:
        let
          inputDrvPaths = map (a: s1Packages.${a}.drvPath) p.inputDrvAttrs;
          scriptPaths = map (n: s2Scripts.${n}) p.scriptNames;
          hostToolPaths = map (n: s2HostTools.${n}) (p.hostToolNames or []);
          drvPathForced = builtins.seq (builtins.deepSeq inputDrvPaths true)
            (builtins.seq (builtins.deepSeq scriptPaths true)
              (builtins.seq (builtins.deepSeq hostToolPaths true)
                (builtins.toFile (p.name + ".drv") p.drvContent)));
          outPathWithContext = builtins.seq drvPathForced
            (builtins.appendContext p.outPath {
              ${p.drvPath} = { outputs = [ "out" ]; };
            });
        in {
          type = "derivation";
          name = p.name;
          pname = p.pname;
          version = p.version;
          system = p.system;
          outputs = [ "out" ];
          outputName = "out";
          outPath = outPathWithContext;
          drvPath = drvPathForced;
          meta = p.meta // {
            platforms = p.meta.platforms or [ system ];
            autonomy = p.meta.autonomy or "unclassified";
          };
        };
      s2Packages = builtins.mapAttrs (_: mkS2Pkg) (s2Data.packages or {});
      basePackages = s1Packages // s2Packages;
      # Envoltorio genérico para paquetes con enlaces colgantes internos
      # esperados por alternatives (caso vim: bin/rview->vim y bin/vim no
      # existe en el NAR S1; libexec/vim/vim es el binario real). Nix
      # buildenv omite enlaces colgantes (`skipping dangling symlink`) y
      # `nix shell` no vería vim; este envoltorio crea un árbol de enlaces al
      # paquete original con el ejecutable principal en bin/ y elimina solo
      # enlaces que siguen colgando (sin tocar el store ni el NAR original).
      libClosureFor = name:
        let
          runtimeDepsFor = n:
            if builtins.hasAttr n data.packages
            then (data.packages.${n}.meta.runtimeDeps or [ ])
            else [ ];
          extra = runtimeDepsFor name;
        in builtins.genericClosure {
          startSet = [ { key = name; } ] ++ map (d: { key = d; }) extra;
          operator = item:
            let deps = (if builtins.hasAttr item.key data.packages
                        then (data.packages.${item.key}.deps or [ ])
                             ++ (data.packages.${item.key}.declaredDeps or [ ])
                        else [ ])
                       ++ runtimeDepsFor item.key;
            in map (d: { key = d; }) (builtins.filter
              (d: builtins.hasAttr d basePackages) deps);
        };
      libDrvsFor = name:
        map (item: basePackages.${item.key}.drvPath) (libClosureFor name);
      # Los directorios lib/ del cierre se filtran en repair-runtime.sh
      # (tiempo de build, con los outputs ya realizados). Comprobar su
      # existencia en evaluación forzaría sustituir/validar outputs base en
      # modo offline y fallaría por los .deb ausentes del store del runner.
      # NPS-014: entorno de aplicación aislado y acotado al cierre. El
      # wrapper elimina valores heredados del llamador (LD_LIBRARY_PATH,
      # LD_PRELOAD y variables Lua/Vim) en vez de concatenarlos; fija solo
      # las rutas del output/cierre declarado por el paquete. Los comandos
      # auxiliares (readlink) se ejecutan antes de exportar variables para
      # que no hereden LD_PRELOAD/LD_LIBRARY_PATH de la aplicación.
      mkRepairWrapperScript = preload_line: extra_lines: exec_rel: orig: ''
        #!/data/data/com.termux/files/usr/bin/bash
        self=$0
        while [ -L "$self" ]; do
          link=$(readlink -- "$self") || break
          case "$link" in
            /*) self=$link ;;
            *) self="$(dirname -- "$self")/$link" ;;
          esac
        done
        unset LD_LIBRARY_PATH LD_PRELOAD VIMRUNTIME LUA_PATH LUA_CPATH LUA_PATH_5_1 LUA_CPATH_5_1
        export LD_LIBRARY_PATH="__TERMUX_REPAIR_OUT__/lib__TERMUX_REPAIR_LIBS__"
        ${preload_line}
        ${extra_lines}
        exec -a "''${0##*/}" "__TERMUX_REPAIR_OUT__/${exec_rel}" "$@"
      '';
      # Artefacto derivado autocontenido (copia real, sin symlinks al paquete
      # base): así el perfil S1 no choca con el paquete original y buildenv no
      # omite enlaces colgantes; se añade bin/<main> y repair-runtime.sh
      # normaliza enlaces al prefijo mutable, expone parsers Tree-sitter y
      # módulos Lua del cierre, y poda alias colgantes declarados.
      repairScript = ''
        if [ -z "$out" ] || [ -z "$orig" ] || [ -z "$main_name" ] || [ ! -d "$orig" ]; then
          echo "termux-repair: faltan out/orig/main_name válidos" >&2
          exit 1
        fi
        umask 022
        mkdir -p "$out"
        cp -R "$orig/." "$out/"
        chmod -R u+w "$out"
        mkdir -p "$out/bin"
        rm -f "$out/bin/$main_name"
        wrapper_script=''${wrapper_script//__TERMUX_REPAIR_OUT__/$out}
        printf '%s' "$wrapper_script" > "$out/bin/$main_name"
        chmod 0755 "$out/bin/$main_name"
        bash "$repair_helper" "$out" "$closure_paths" "$parser_dir" "$lua_root" "$lua_ver" "$prune_paths" "$out/bin/$main_name"
      '';
      repairNames = builtins.filter (n:
        basePackages.${n}.meta.symlinkRepair or false)
        (builtins.attrNames basePackages);
      mkRepairWrapper = name: orig:
        let
          repairMeta = orig.meta.repair or {};
          repairExec = repairMeta.executable or orig.meta.mainProgramPath;
          repairMain = repairMeta.mainProgram or orig.meta.mainProgram;
          preload_lib =
            if builtins.hasAttr "preloadPackage" repairMeta
            then "${basePackages.${repairMeta.preloadPackage}.outPath}/${repairMeta.preloadPath or "lib/libluajit.so"}"
            else "";
          preload_line =
            if preload_lib == ""
            then ""
            else ''export LD_PRELOAD="${preload_lib}"'';
          env_line = k:
            ''export ${k}="__TERMUX_REPAIR_OUT__/${repairMeta.env.${k}}" '';
          repair_env_lines = builtins.concatStringsSep "\n"
            (map env_line (builtins.attrNames (repairMeta.env or { })));
          lua_root = repairMeta.luaRoot or "";
          lua_ver = repairMeta.luaVersion or "";
          lua_lines =
            if lua_root == "" || lua_ver == ""
            then ""
            else builtins.concatStringsSep "\n" [
              ''export LUA_PATH="__TERMUX_REPAIR_OUT__/${lua_root}/share/lua/${lua_ver}/?.lua:__TERMUX_REPAIR_OUT__/${lua_root}/share/lua/${lua_ver}/?/init.lua"''
              ''export LUA_PATH_5_1="$LUA_PATH"''
              ''export LUA_CPATH="__TERMUX_REPAIR_OUT__/${lua_root}/lib/lua/${lua_ver}/?.so"''
              ''export LUA_CPATH_5_1="$LUA_CPATH"''
            ];
          extra_lines = builtins.concatStringsSep "\n" (
            builtins.filter (x: x != "") [ repair_env_lines lua_lines ]);
          closure_paths = builtins.concatStringsSep " " (map
            (item: basePackages.${item.key}.outPath)
            (builtins.filter (item: item.key != name) (libClosureFor name)));
          parser_dir = repairMeta.parserDir or "";
          prune_paths = builtins.concatStringsSep " " (repairMeta.prune or [ ]);
          # Igual que las derivaciones S2: builder y PATH viven en el prefijo
          # Termux (real en el dispositivo, falso con symlinks al host en CI),
          # así el runner Linux puede ejecutar el builder. La coerción de los
          # valores de entorno al construir el .drv fuerza a materializar los
          # .drv de fachada (builtins.toFile) del origen y del cierre que el
          # contexto de outPath referencia como inputDrvs; bash/coreutils del
          # store ya no son inputs y no se fuerzan.
          drv_hints = builtins.concatStringsSep " " (
            [ orig.drvPath ] ++ libDrvsFor name);
          drv = derivation {
            name = orig.name + "-termux-repair";
            system = orig.system;
            builder = "/data/data/com.termux/files/usr/bin/bash";
            args = [ "--noprofile" "--norc" "-e" "-o" "pipefail" "-c" repairScript ];
            PATH = "/data/data/com.termux/files/usr/bin";
            orig = "${orig.outPath}";
            main_rel = repairExec;
            main_name = repairMain;
            wrapper_script = mkRepairWrapperScript preload_line extra_lines repairExec orig;
            repair_helper = "${./termuxpkgs/repair-runtime.sh}";
            closure_paths = closure_paths;
            parser_dir = parser_dir;
            lua_root = lua_root;
            lua_ver = lua_ver;
            prune_paths = prune_paths;
            termux_nix_drv_hints = drv_hints;
          };
        in {
          type = "derivation";
          name = drv.name;
          pname = orig.pname;
          version = orig.version;
          system = orig.system;
          outputs = [ "out" ];
          outputName = "out";
          outPath = drv.outPath;
          drvPath = drv.drvPath;
          meta = orig.meta // {
            mainProgram = repairMain;
            mainProgramPath = "bin/" + repairMain;
            symlinkRepair = true;
          };
        };
      repairPackages = builtins.listToAttrs (map
        (n: { name = n; value = mkRepairWrapper n basePackages.${n}; })
        repairNames);
      packagesWithRepair = basePackages // repairPackages;
      # Alias compatible para `nix develop`: Nix 2.36 busca
      # `legacyPackages.<system>.bashInteractive` en su input nixpkgs; las
      # plantillas lo siguen a este flake. No se registra nixpkgs global.
      packages = packagesWithRepair // (if builtins.hasAttr "bash" packagesWithRepair
        then { bashInteractive = packagesWithRepair.bash; } else { });

      # Alias opt-in de S2 por nombre habitual (p.ej. s2Aliases.ripgrep ->
      # s2Packages.s2-ripgrep). No pisa packages.<nombre> S1: es un namespace
      # separado para consumir S2 sin fragmentar el catálogo.
      s2Aliases = builtins.listToAttrs (map
        (attr: {
          name = (s2Data.packages.${attr}.origin or attr);
          value = s2Packages.${attr};
        })
        (builtins.attrNames (s2Data.packages or {})));

      # Los checks canario usan la fachada original (cache firmada), no el
      # envoltorio de reparación: `nix flake check` los construye también en
      # CI Linux, donde un builder Bionic no se ejecuta.
      canaries = builtins.listToAttrs (map
        (n: { name = n; value = basePackages.${n}; })
        (builtins.filter (n: builtins.hasAttr n basePackages)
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

      appOverride = n: (data.appOverrides or {}).${n} or { };
      appPackageName = n: let ov = appOverride n; in ov.package or n;
      appNames = builtins.filter (n:
        let pn = appPackageName n;
        in builtins.hasAttr pn packages
           && ({ } != appOverride n || builtins.hasAttr "mainProgram" packages.${pn}.meta))
        [ "hello" "ripgrep" "vim" "neovim" "python" "git" "fish" "nano"
          "curl" "7zip" "bash" "coreutils" "openssl" ];
      appProgram = n:
        let
          ov = appOverride n;
          pkg = packages.${appPackageName n};
          rel = ov.path or pkg.meta.mainProgramPath or ("bin/" + pkg.meta.mainProgram);
        in "${pkg}/${rel}";
      apps = builtins.listToAttrs (map (n: {
        name = n;
        value = {
          type = "app";
          program = appProgram n;
        };
      }) appNames);
    in {
      packages.${system} = packages;
      legacyPackages.${system} = packages;
      s1BuilderContract = data.s1BuilderContract or { };
      catalogId = data.provenance.catalogId or "";
      recipeV4Contract = data.recipeV4Contract or { };
      s2Packages.${system} = s2Packages;
      s2Aliases.${system} = s2Aliases;
      checks.${system} = canaries;
      apps.${system} = apps;
      devShells.${system} = if hasToolchain then {
        default = termuxpkgs.mkShell {
          name = "termux-dev-shell";
          packages = with packages; [ bash coreutils findutils grep sed git ];
          shellHook = "echo termuxpkgs devShell";
        };
      } else { };
      templates = {
        default = {
          path = ./templates/default;
          description = "Proyecto mínimo C con termux + termuxpkgs (Android/Bionic)";
        };
        cxx = {
          path = ./templates/cxx;
          description = "Proyecto C++ mínimo con termux + termuxpkgs (Android/Bionic)";
        };
        autotools = {
          path = ./templates/autotools;
          description = "Proyecto Autoconf/Automake real con termuxpkgs";
        };
        cmake = {
          path = ./templates/cmake;
          description = "Proyecto CMake real con termuxpkgs";
        };
        meson = {
          path = ./templates/meson;
          description = "Proyecto Meson/Ninja real con termuxpkgs";
        };
        python = {
          path = ./templates/python;
          description = "Proyecto Python mínimo con termux + termuxpkgs (Android/Bionic)";
        };
        rust = {
          path = ./templates/rust;
          description = "Proyecto Rust/Cargo con crate vendorizada sobre termux + termuxpkgs";
        };
        go = {
          path = ./templates/go;
          description = "Proyecto Go con módulo vendorizado sobre termux + termuxpkgs";
        };
        node = {
          path = ./templates/node;
          description = "Proyecto Node.js con dependencia npm vendorizada sobre termux + termuxpkgs";
        };
        java = {
          path = ./templates/java;
          description = "Proyecto Java/OpenJDK (javac/jar/java) sobre termux + termuxpkgs";
        };
      };
      # Hash determinista del árbol termuxpkgs empaquetado (se calcula en
      # scripts/gen-flake.py y lo verifica el runner M15 contra el commit).
      termuxpkgsBundle = builtins.substring 0 64 (builtins.readFile ./termuxpkgs.sha256);
      lib.termuxpkgs = termuxpkgs;
      lib.termuxpkgsBundle = builtins.substring 0 64 (builtins.readFile ./termuxpkgs.sha256);
    };
}
'''



def _coerce_autonomy(autonomy) -> tuple[dict[str, dict], dict[str, str]]:
    if autonomy is None:
        return {}, {}
    if isinstance(autonomy, (str, Path)):
        return load_autonomy_file(Path(autonomy))
    if isinstance(autonomy, dict):
        return parse_autonomy_document(autonomy)
    if isinstance(autonomy, tuple) and len(autonomy) == 2:
        return autonomy[0], autonomy[1]
    raise SystemExit(
        "gen-flake: autonomy debe ser ruta a JSON o diccionario")


def _load_reuse_flake(path: Path):
    if not path.is_file():
        raise SystemExit(f"gen-flake: no existe --reuse-flake-tar: {path}")
    with tarfile.open(path, "r:gz") as tf:
        members = {}
        for m in tf.getmembers():
            if not m.isfile():
                continue
            clean = m.name
            while clean.startswith("./"):
                clean = clean[2:]
            members[clean] = m

        def read_name(name: str):
            m = members.get(name)
            if m is None:
                for key, candidate in sorted(members.items()):
                    if key.endswith("/" + name):
                        m = candidate
                        break
            if m is None:
                return None
            fh = tf.extractfile(m)
            return fh.read() if fh is not None else None

        cat_raw = read_name("catalog.json")
        if cat_raw is None:
            raise SystemExit(f"gen-flake: {path} no contiene catalog.json")
        try:
            cat = json.loads(cat_raw)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"gen-flake: catalog.json inválido en {path}: {exc}")
        if not isinstance(cat, dict) or not isinstance(cat.get("packages"), dict):
            raise SystemExit(f"gen-flake: catalog.json sin packages en {path}")
        s2_raw = read_name("s2-packages.json")
        s2_data = None
        if s2_raw is not None:
            try:
                s2_data = json.loads(s2_raw)
            except json.JSONDecodeError as exc:
                raise SystemExit(
                    f"gen-flake: s2-packages.json inválido en {path}: {exc}")
        s2_tsv = read_name("s2-packages.tsv")
        return cat, s2_data, s2_tsv


def _parse_drv_inputs(content: str) -> tuple[list[tuple[str, list[str]]],
                                           list[str], str, list[str]]:
    """Extrae inputDrvs, inputSrcs, system y args de un drvContent ATerm.

    ``aterm_drv`` ordena inputDrvs por path; recalcular hashInput exige
    reconstruir la derivación con los hashes ya ordenados, no sustituir
    paths en su sitio (el orden lexicográfico de un hash puede diferir del
    de los .drv originales, p. ej. zip con libandroid-support/libbz2)."""
    try:
        tree = ast.parse(content, mode="eval")
        call = tree.body
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) \
                or call.func.id != "Derive" or len(call.args) != 7:
            raise ValueError("Derive() inesperado")
        outputs = ast.literal_eval(call.args[0])
        input_drvs = ast.literal_eval(call.args[1])
        input_srcs = ast.literal_eval(call.args[2])
        system = ast.literal_eval(call.args[3])
        args = ast.literal_eval(call.args[5])
        if not isinstance(outputs, list) or len(outputs) != 1:
            raise ValueError("outputs inesperados")
        return ([(str(p), [str(o) for o in outs])
                 for p, outs in input_drvs],
                [str(x) for x in input_srcs], str(system),
                [str(x) for x in args])
    except (SyntaxError, ValueError, TypeError) as exc:
        raise SystemExit(
            f"gen-flake: drvContent base inválido: {exc}") from exc


def trace_logical_references(entry: dict,
                             selected_drv_by_attr: dict[str, str],
                             logical_provider_drvs: dict[str, str] | None = None,
                             provider_qualified: dict[str, str] | None = None,
                             hidden_drvs: list[str] | None = None
                             ) -> dict:
    """NPS-015: traza dependencias lógicas declaradas contra los inputDrv
    inmutables realmente embebidos en el ``drvContent`` de una entrada base.

    Una entrada base reutilizada puede referenciar un .drv antiguo de una
    dependencia cuyo proveedor lógico seleccionado en el snapshot actual es
    otro. La derivación ya construida conserva esa referencia inmutable: no
    se sustituye por el proveedor lógico ni se oculta. El .drv antiguo se
    materializa como hiddenDrv y la discrepancia queda trazada en el paquete
    (embeddedInputDrvs / historicalInputDrvs / effectiveRuntimeClosure); si la
    referencia no se puede materializar, el flujo falla cerrado o omite la
    entrada.

    ``logical_provider_drvs`` (opcional) aporta la selección de proveedores
    lógicos de Workstream B por identidad cualificada proveedor/capacidad
    (``depends_qualified`` / ``Provides``): un proveedor lógico más nuevo no
    sustituye la referencia histórica embebida. Sin ese mapa se conserva el
    comportamiento histórico de resolver por atributo del mismo nombre.
    """
    deps = [str(d) for d in (entry.get("deps") or [])]
    content = entry.get("drvContent")
    if not isinstance(content, str) or not content.startswith("Derive("):
        raise SystemExit(
            "gen-flake: entrada base sin drvContent válido para trazar "
            "referencias lógicas")
    input_drvs, _srcs, _system, _args = _parse_drv_inputs(content)
    embedded = [str(path) for path, _outs in input_drvs]
    logical_provider_drvs = logical_provider_drvs or {}
    provider_qualified = provider_qualified or {}
    expected: dict[str, str] = {}
    sources: dict[str, str] = {}
    unselected: list[str] = []
    for dep in deps:
        selected = logical_provider_drvs.get(dep)
        if selected:
            expected[dep] = selected
            sources[dep] = "qualified-provider"
            continue
        selected = selected_drv_by_attr.get(dep)
        if selected:
            expected[dep] = selected
            sources[dep] = "same-name-attr"
        else:
            unselected.append(dep)
    expected_paths = set(expected.values())
    # Los hiddenInputs del toolchain Recipe v4 son inputs fijos esperados, no
    # referencias lógicas obsoletas de un proveedor reemplazado.
    hidden_expected = set(hidden_drvs or [])
    expected_with_hidden = expected_paths | hidden_expected
    embedded_set = set(embedded)
    stale = sorted(path for path in embedded
                    if path not in expected_with_hidden)
    missing = sorted(path for path in expected_paths
                     if path not in embedded_set)
    ok = not stale and not missing and not unselected
    effective_closure = sorted(embedded_set | expected_paths)
    trace = {
        "ok": ok,
        "deps": deps,
        "embedded": sorted(embedded),
        "expected": expected,
        "providerSources": sources,
        "providerQualified": {
            dep: provider_qualified[dep] for dep in sorted(expected)
            if dep in provider_qualified
        },
        "effectiveRuntimeClosure": effective_closure,
        "stale": stale,
        "missing": missing,
        "unselectedDeps": sorted(unselected),
    }
    return trace


def _format_logical_reference_mismatch(trace: dict) -> str:
    parts: list[str] = []
    if trace["stale"]:
        parts.append("inputDrv ajeno al proveedor seleccionado: "
                     + ", ".join(trace["stale"]))
    if trace["missing"]:
        parts.append("falta inputDrv del proveedor seleccionado: "
                     + ", ".join(trace["missing"]))
    if trace["unselectedDeps"]:
        parts.append("dependencia lógica sin proveedor seleccionado: "
                     + ", ".join(trace["unselectedDeps"]))
    return "; ".join(parts) or "desajuste de referencias lógicas"


def logical_reference_metadata(trace: dict) -> dict | None:
    """Metadatos trazables cuando la referencia inmutable difiere del
    proveedor lógico seleccionado (NPS-015)."""
    if trace["ok"]:
        return None
    if not trace["stale"] and not trace["missing"]:
        return None
    meta = {
        "declaredDeps": trace["deps"],
        "embeddedInputDrvs": trace["embedded"],
        "selectedProviderDrvs": trace["expected"],
        "historicalInputDrvs": trace["stale"],
        "missingProviderDrvs": trace["missing"],
        "effectiveRuntimeClosure": trace.get("effectiveRuntimeClosure", []),
        "providerSources": trace.get("providerSources", {}),
    }
    if trace.get("providerQualified"):
        meta["selectedProviderQualified"] = trace["providerQualified"]
    return meta


def _provides_names(pkg: dict) -> list[str]:
    raw = pkg.get("provides")
    names: list[str] = []
    if isinstance(raw, dict):
        names.extend(str(k) for k in raw)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and item.get("name"):
                names.append(str(item["name"]))
            elif isinstance(item, (list, tuple)) and item:
                names.append(str(item[0]))
    out = []
    for name in names:
        if name and name not in out:
            out.append(name)
    return out


def _depends_qualified_attrs(pkg: dict) -> dict[str, str]:
    """Mapa attr-dependencia -> identidad cualificada B (repo/paquete)."""
    deps = [str(d) for d in (pkg.get("depends") or [])]
    dep_q = pkg.get("depends_qualified")
    out: dict[str, str] = {}
    if isinstance(dep_q, dict):
        for dep, q in dep_q.items():
            if q:
                out[attr_name_for(str(dep))] = str(q)
    elif isinstance(dep_q, list):
        for i, dep in enumerate(deps):
            if i < len(dep_q) and dep_q[i]:
                out[attr_name_for(dep)] = str(dep_q[i])
    return out


def logical_provider_context(candidates: dict,
                             packages: dict) -> tuple[dict[str, str],
                                                       dict[str, dict[str, str]],
                                                       dict[str, str]]:
    """Construye el índice de proveedores lógicos seleccionados (B).

    Devuelve ``(drv_by_qualified, qualified_by_attr, capability_index)``:
    - ``drv_by_qualified``: identidad cualificada -> drvPath de la selección
      actual del flake;
    - ``qualified_by_attr``: attr -> identidad cualificada de su paquete;
    - ``capability_index``: capacidad/provides -> lista determinista de
      ``(qualified, attr)`` candidatos seleccionados.
    """
    drv_by_qualified: dict[str, str] = {}
    qualified_by_attr: dict[str, str] = {}
    capability_index: dict[str, list[tuple[str, str]]] = {}
    for apt_name, c in sorted(candidates.items()):
        entry = c.get("entry") or c.get("info") or {}
        attr = c["attr"]
        drv = entry.get("drvPath") or entry.get("drv_path")
        if not isinstance(drv, str) or not drv:
            continue
        pkg = packages.get(apt_name) or {}
        qualified = (entry.get("qualified") or pkg.get("qualified")
                     or "")
        if qualified:
            qualified = str(qualified)
            drv_by_qualified.setdefault(qualified, drv)
            qualified_by_attr[attr] = qualified
        provides = list(entry.get("provides") or [])
        if not provides:
            provides = _provides_names(pkg)
        for cap in _provides_names({"provides": provides}):
            capability_index.setdefault(cap, []).append(
                (qualified or attr, attr))
    for cap in list(capability_index):
        capability_index[cap] = sorted(set(capability_index[cap]))
    return drv_by_qualified, qualified_by_attr, capability_index


def resolve_entry_logical_providers(
        entry: dict, apt_name: str, packages: dict,
        drv_by_qualified: dict[str, str],
        qualified_by_attr: dict[str, str],
        capability_index: dict[str, list[tuple[str, str]]]
) -> tuple[dict[str, str], dict[str, str]]:
    """Resuelve los proveedores lógicos B para una entrada concreta.

    Prioridad: ``dependsQualified`` de la entrada o del manifiesto vivo
    (``depends_qualified``), luego el atributo del mismo nombre y, si la
    dependencia es una capacidad virtual, el índice determinista de
    ``Provides`` seleccionados. Nunca sustituye referencias: solo describe el
    proveedor lógico esperado para contrastarlo con el ``inputDrv`` inmutable.
    """
    deps = [str(d) for d in (entry.get("deps") or [])]
    dep_q = entry.get("dependsQualified")
    if not isinstance(dep_q, dict) or not dep_q:
        pkg = packages.get(apt_name) or {}
        dep_q = _depends_qualified_attrs(pkg)
    logical_drvs: dict[str, str] = {}
    provider_q: dict[str, str] = {}
    for dep in deps:
        q = dep_q.get(dep)
        if q and q in drv_by_qualified:
            logical_drvs[dep] = drv_by_qualified[q]
            provider_q[dep] = q
            continue
        if dep in qualified_by_attr:
            provider_q[dep] = qualified_by_attr[dep]
            continue
        # Capacidad virtual: solo resolver por Provides si el atributo no
        # existe (si existe, selected_by_attr ya es la selección por nombre).
        caps = capability_index.get(dep) or []
        if caps:
            q2, attr2 = caps[0]
            provider_q[dep] = q2
            if q2 in drv_by_qualified:
                logical_drvs[dep] = drv_by_qualified[q2]
    return logical_drvs, provider_q


def _reuse_hash_inputs(entries: dict,
                       roots: list[str] | None = None) -> dict[str, str]:
    """Recalcula el ``hash_input`` de cada paquete S1 del flake base a partir
    de su ``drvContent`` (derivación materializada) y de sus deps, sin usar
    el packages.json vivo. Reconstruye la derivación "preserved" con el
    ``hash_input`` de cada inputDrv ordenado por ``aterm_drv``, igual que
    s2-package.py deriva los outPath S2.

    Con ``roots`` solo calcula esos paquetes (y su cierre de deps): una
    entrada histórica del flake base puede tener un inputDrv de una versión
    anterior ya reemplazada en el propio base (p.ej. un dependiente que no se
    actualizó al subir su dependencia); no debe bloquear a paquetes no
    relacionados como los orígenes S2."""
    memo: dict[str, str] = {}
    visiting: set[str] = set()
    drv_to_apt: dict[str, str] = {}
    for key, entry in entries.items():
        if isinstance(entry, dict):
            drv = entry.get("drvPath")
            if isinstance(drv, str) and drv:
                drv_to_apt.setdefault(drv, key)

    def compute(apt: str) -> str:
        if apt in memo:
            return memo[apt]
        entry = entries.get(apt)
        if not isinstance(entry, dict):
            raise SystemExit(
                f"gen-flake: dependencia {apt!r} ausente del flake base")
        if apt in visiting:
            raise SystemExit(f"gen-flake: ciclo de deps en flake base: {apt}")
        if isinstance(entry.get("hashInput"), str) and entry["hashInput"]:
            memo[apt] = entry["hashInput"]
            return memo[apt]
        content = entry.get("drvContent")
        if not isinstance(content, str) or not content.startswith("Derive("):
            raise SystemExit(
                f"gen-flake: entrada base sin drvContent válido: {apt}")
        visiting.add(apt)
        deps = [str(d) for d in (entry.get("deps") or [])]
        if not deps:
            visiting.discard(apt)
            memo[apt] = sha256_hex(content.encode())
            return memo[apt]
        input_drvs, input_srcs, system, args = _parse_drv_inputs(content)
        masked: list[tuple[str, list[str]]] = []
        for drv_path, outs in input_drvs:
            dep_apt = drv_to_apt.get(drv_path)
            if dep_apt is None:
                raise SystemExit(
                    f"gen-flake: inputDrv base sin dueño en deps de {apt}: "
                    f"{drv_path}")
            masked.append((compute(dep_apt), outs))
        name = entry.get("name")
        out_path = entry.get("outPath")
        if not isinstance(name, str) or not name \
                or not isinstance(out_path, str) or not out_path:
            raise SystemExit(
                f"gen-flake: entrada base sin name/outPath válido: {apt}")
        preserved = aterm_drv(
            drv_name=name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked, input_srcs=input_srcs,
            args=args)
        visiting.discard(apt)
        memo[apt] = sha256_hex(preserved.encode())
        return memo[apt]

    for apt in (list(entries) if roots is None else list(roots)):
        compute(apt)
    return memo


def _s2_needed_s1(recipe: dict, packages: dict,
                  exposed_s1: dict) -> set[str]:
    """Nombres S1 cuyo hashInput exige realmente la receta S2.

    Replica las condiciones de omisión de build_s2_packages para no fallar
    por entradas base históricas que ningún paquete S2 consume, y exigir en
    cambio hashInput válido para origen/deps/tools de todo paquete S2 que sí
    se va a construir (fail-closed, nunca cadena vacía)."""
    needed: set[str] = set()
    host_tools = recipe.get("hostTools") or {}
    for spec in (recipe.get("packages") or {}).values():
        attr = spec.get("attr", "")
        if attr in exposed_s1:
            continue
        origin = spec.get("origin", "")
        if origin not in packages:
            continue
        origin_attr = attr_name_for(origin)
        if origin_attr not in exposed_s1 \
                or exposed_s1[origin_attr].get("aptName") != origin:
            continue
        input_apts = [origin]
        ok = True
        for names in (spec.get("closureDeps") or [], spec.get("tools") or []):
            for name in names:
                if name not in packages:
                    ok = False
                    break
                s1_attr = attr_name_for(name)
                if s1_attr not in exposed_s1 \
                        or exposed_s1[s1_attr].get("aptName") != name:
                    ok = False
                    break
                input_apts.append(name)
            if not ok:
                break
        if not ok:
            continue
        for tool in spec.get("hostTools") or []:
            if tool not in host_tools:
                ok = False
                break
        if not ok:
            continue
        needed.update(input_apts)
    return needed


def _generate_reuse(packages_json: Path, arch: str, catalog_tsv: Path | None,
                    out_dir: Path, generated: str | None, autonomy,
                    reuse_flake_tar: Path,
                    s2_packages: Path | None = None,
                    converter_rev: str = "",
                    recipe_version: str = "",
                    candidate_v2: bool = False,
                    recipe_v4_toolchain: Path | None = None) -> dict:
    """Reconstruye el catálogo con el índice APT vivo y usa el flake base
    solo como respaldo para paquetes cuya reconstrucción viva no coincide con
    catalog.tsv (deriva upstream).

    No inventa metadatos: cada paquete expuesto debe tener outPath igual a
    la fila de catalog.tsv. Si ``s2_packages`` está presente, las
    derivaciones S2 se reconstruyen desde la receta usando los outPath,
    drvPath y hashInput de la representación elegida (viva o base); si no,
    conserva las del flake base. El flake.nix, termuxpkgs y plantillas se
    generan siempre desde el repo actual.
    """
    system = f"{arch}-android"
    catalog = load_catalog(catalog_tsv) if catalog_tsv else None
    autonomy_entries, autonomy_problems = _coerce_autonomy(autonomy)
    autonomy_ignored: dict[str, str] = dict(autonomy_problems)
    autonomy_counts = {"verified": 0, "static": 0, "unclassified": 0}
    base_cat, base_s2, base_s2_tsv = _load_reuse_flake(reuse_flake_tar)
    old_pkgs = base_cat["packages"]
    packages = json.loads(packages_json.read_text(encoding="utf-8"))
    base_has_v4 = any(
        isinstance(e, dict) and e.get("recipeVersion") == 4
        for e in old_pkgs.values())
    toolchain = None
    if _manifest_has_v4(packages) or base_has_v4:
        if recipe_v4_toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta "
                "--recipe-v4-toolchain")
        toolchain = load_recipe_v4_toolchain(recipe_v4_toolchain, system)
    _validate_manifest_generations(packages, toolchain)
    fresh = reconstruct(packages, system, toolchain=toolchain)
    base_by_apt: dict[str, tuple[str, dict]] = {}
    for base_key, bentry in old_pkgs.items():
        if isinstance(bentry, dict):
            base_by_apt[bentry.get("aptName") or base_key] = (base_key, bentry)
    candidates: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    used_attrs: dict[str, str] = {}
    all_apts = sorted(set(packages) | set(base_by_apt))
    for apt_name in all_apts:
        attr = attr_name_for(apt_name)
        row = catalog.get(apt_name) if catalog is not None else None
        if catalog is not None and row is None:
            skipped[apt_name] = "sin fila en catalog.tsv (no publicado)"
            continue
        info = fresh.get(apt_name)
        chosen: dict | None = None
        base_pair = base_by_apt.get(apt_name)
        if info is not None and (catalog is None or row is not None
                                 and row[1] == info["out_path"]):
            pkg = packages[apt_name]
            chosen = {
                "name": info["name"],
                "outPath": info["out_path"],
                "drvPath": info["drv_path"],
                "publishedDrvPath": info["published_drv_path"],
                "drvContent": info["drv_content"],
                "arch": pkg.get("arch", arch),
                "pname": pkg.get("pname", apt_name),
                "version": pkg.get("version", ""),
                "description": pkg.get("description", "") or "",
                "homepage": pkg.get("homepage", "") or "",
                "deps": [attr_name_for(str(d)) for d in info["deps"]
                         if str(d) != apt_name],
                "declared_deps": [attr_name_for(str(d))
                                  for d in info["declared_deps"]
                                  if str(d) != apt_name],
                "dropped_cycle_deps": [attr_name_for(str(d)) for d in
                                       info.get("dropped_cycle_deps", [])],
                "hash_input": info["hash_input"],
                "source": "live",
                "recipe_version": info.get("recipe_version", 1),
                "toolchain_id": info.get("toolchain_id", ""),
                "toolchain_digest": info.get("toolchain_digest", ""),
                "hidden_inputs": list(info.get("hidden_inputs") or []),
            }
        elif base_pair is not None:
            base_key, bentry = base_pair
            base_out = bentry.get("outPath")
            if catalog is None or row is not None and row[1] == base_out:
                for key in ("name", "outPath", "drvPath",
                            "publishedDrvPath", "drvContent"):
                    if not isinstance(bentry.get(key), str) or not bentry[key]:
                        raise SystemExit(
                            f"gen-flake: entrada base incompleta {apt_name}: "
                            f"falta {key}")
                meta_old = (bentry.get("meta")
                            if isinstance(bentry.get("meta"), dict) else {})
                chosen = {
                    "name": bentry["name"],
                    "outPath": bentry["outPath"],
                    "drvPath": bentry["drvPath"],
                    "publishedDrvPath": bentry["publishedDrvPath"],
                    "drvContent": bentry["drvContent"],
                    "arch": bentry.get("arch", arch),
                    "pname": bentry.get("pname") or apt_name,
                    "version": bentry.get("version", ""),
                    "description": meta_old.get("description", "") or "",
                    "homepage": meta_old.get("homepage", "") or "",
                    "deps": [str(d) for d in (bentry.get("deps") or [])
                             if str(d) != attr],
                    "declared_deps": [str(d) for d in
                                      (bentry.get("declaredDeps")
                                       or bentry.get("deps") or [])
                                      if str(d) != attr],
                    "dropped_cycle_deps": [str(d) for d in
                                           (bentry.get("droppedRuntimeDeps")
                                            or [])],
                    "hash_input": "",
                    "source": "base",
                    "base_key": base_key,
                    "hiddenInputs": [str(h) for h in
                                     (bentry.get("hiddenInputs") or [])],
                    "qualified": bentry.get("qualified") or "",
                    "dependsQualified": dict(
                        bentry.get("dependsQualified") or {}),
                    "provides": list(bentry.get("provides") or []),
                    "recipe_version": int(bentry.get("recipeVersion", 1)),
                    "toolchain_id": bentry.get("toolchainId") or "",
                    "toolchain_digest": bentry.get("toolchainDigest") or "",
                    "hidden_inputs": [str(h) for h in
                                       (bentry.get("hiddenInputs") or [])],
                }
                if chosen.get("recipe_version") == 4:
                    if toolchain is None:
                        raise SystemExit(
                            f"gen-flake: entrada base v4 {apt_name} sin "
                            "toolchain Recipe v4")
                    if chosen.get("toolchain_id") != toolchain["toolchainId"] \
                            or chosen.get("toolchain_digest") \
                            != toolchain["toolchainDigest"]:
                        raise SystemExit(
                            f"gen-flake: toolchain de entrada base {apt_name} "
                            "no coincide con el manifiesto activo")
        if chosen is None:
            if base_pair is not None:
                base_out = base_pair[1].get("outPath")
                live_out = info["out_path"] if info is not None else "-"
                skipped[apt_name] = (
                    "catalog.tsv difiere del catálogo base reutilizado "
                    f"({row[1] if row else '-'} != {base_out}) y de la "
                    f"reconstrucción viva ({live_out})")
            elif info is None:
                skipped[apt_name] = (
                    "ausente de packages.json y del flake base")
            else:
                skipped[apt_name] = (
                    "salida reconstruida no coincide con catalog.tsv "
                    f"({row[1] if row else '-'} != {info['out_path']})")
            continue
        if attr in used_attrs and used_attrs[attr] != apt_name:
            skipped[apt_name] = (
                f"colisión de atributo {attr!r} con {used_attrs[attr]}")
            continue
        used_attrs[attr] = apt_name
        candidates[apt_name] = {"attr": attr, "entry": chosen,
                                "deps": chosen["deps"]}
    # NPS-015: trazar y preservar referencias inmutables de entradas base.
    # La selección lógica actual no sustituye el inputDrv ya embebido; si
    # difiere, se materializa como hiddenDrv desde el flake base y se anota
    # la traza en el paquete, sin ocultar la referencia histórica.
    selected_by_attr: dict[str, str] = {}
    for c in candidates.values():
        if isinstance(c["entry"].get("drvPath"), str):
            selected_by_attr[c["attr"]] = c["entry"]["drvPath"]
    (drv_by_qualified, qualified_by_attr,
     capability_index) = logical_provider_context(candidates, packages)
    changed = True
    while changed:
        changed = False
        attrs_present = {c["attr"] for c in candidates.values()}
        for apt_name in list(candidates):
            missing = [d for d in candidates[apt_name]["deps"]
                       if d not in attrs_present]
            if missing:
                skipped[apt_name] = (
                    "dependencia no expuesta en el flake: "
                    + ", ".join(sorted(missing)))
                del candidates[apt_name]
                changed = True
    # NPS-015 (reuse): materializar como hiddenDrvs los inputDrv históricos
    # embebidos en entradas base que no son el drvPath del proveedor lógico
    # seleccionado; fallar cerrado si no se pueden reproducir con toFile.
    base_drv_map: dict[str, dict] = {}
    for bentry in old_pkgs.values():
        if isinstance(bentry, dict) and isinstance(bentry.get("drvPath"), str):
            base_drv_map[bentry["drvPath"]] = bentry
    for hpath, hentry in (base_cat.get("hiddenDrvs") or {}).items():
        if not isinstance(hpath, str) or not isinstance(hentry, dict):
            continue
        hname = hentry.get("name")
        hcontent = hentry.get("content")
        if isinstance(hname, str) and hname.endswith(".drv"):
            hname = hname[:-4]
        if isinstance(hname, str) and hname and isinstance(hcontent, str):
            base_drv_map.setdefault(hpath, {
                "drvPath": hpath, "name": hname, "drvContent": hcontent})
    hidden_drvs: dict[str, dict] = {}
    reuse_has_v4 = any(
        c["entry"].get("recipe_version") == 4 for c in candidates.values())
    if reuse_has_v4:
        if toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta "
                "--recipe-v4-toolchain")
        hidden_drvs.update(_load_recipe_v4().hidden_toolchain_drvs(toolchain))
    unmaterializable: dict[str, str] = {}

    def resolve_hidden(drv_path: str, stack: set[str]) -> None:
        if drv_path in hidden_drvs:
            return
        if drv_path in stack:
            raise SystemExit(f"ciclo hiddenDrvs en {drv_path}")
        bentry = base_drv_map.get(drv_path)
        if not isinstance(bentry, dict):
            raise SystemExit(
                f"inputDrv histórico {drv_path} ausente del flake base")
        content = bentry.get("drvContent")
        name = bentry.get("name")
        if not isinstance(content, str) or not content.startswith("Derive(") \
                or not isinstance(name, str) or not name:
            raise SystemExit(
                f"entrada base sin drvContent/name válido para {drv_path}")
        calc = make_store_path(
            "text", "sha256:" + sha256_hex(content.encode()), name + ".drv")
        if calc != drv_path:
            raise SystemExit(
                f"drvPath histórico no reproducible con toFile: "
                f"{drv_path} != {calc}")
        stack = set(stack)
        stack.add(drv_path)
        refs = sorted(set(re.findall(r'"(/data/[^"]+\.drv)"', content)))
        for ref in refs:
            resolve_hidden(ref, stack)
        hidden_drvs[drv_path] = {
            "name": name + ".drv",
            "content": content,
            "deps": refs,
        }

    for apt_name in list(candidates):
        c = candidates[apt_name]
        entry = c["entry"]
        if entry.get("source") != "base":
            continue
        logical_drvs, provider_q = resolve_entry_logical_providers(
            entry, apt_name, packages, drv_by_qualified,
            qualified_by_attr, capability_index)
        hidden_expected = []
        if entry.get("recipe_version") == 4 and toolchain is not None:
            hidden_expected = _v4_hidden_inputs(toolchain)
        trace = trace_logical_references(
            entry, selected_by_attr, logical_drvs, provider_q,
            hidden_drvs=hidden_expected)
        if trace["stale"] or trace["missing"]:
            c["logical_trace"] = trace
        refs = re.findall(r'"(/data/[^"]+\.drv)"',
                          str(entry.get("drvContent") or ""))
        drv_by_attr = {
            cand["attr"]: cand["entry"]["drvPath"]
            for cand in candidates.values()
            if isinstance(cand["entry"].get("drvPath"), str)
        }
        allowed = {
            drv_by_attr[d] for d in c["deps"] if d in drv_by_attr
        }
        missing_refs = sorted(
            {r for r in refs if r not in allowed}
            | (set(entry.get("hiddenInputs") or []) - allowed))
        if not missing_refs:
            continue
        try:
            for ref in missing_refs:
                resolve_hidden(ref, set())
        except SystemExit as exc:
            reason = f"inputDrv histórico no materializable: {exc}"
            skipped[apt_name] = reason
            unmaterializable[apt_name] = reason
            del candidates[apt_name]
            continue
        c["hidden_inputs"] = missing_refs

    exposed: dict[str, dict] = {}
    for apt_name in sorted(candidates):
        c = candidates[apt_name]
        attr = c["attr"]
        entry = c["entry"]
        pkg_like = {
            "pname": entry["pname"],
            "version": entry["version"],
            "description": entry["description"],
            "homepage": entry["homepage"],
        }
        out_path = entry["outPath"]
        autonomy_value, autonomy_note = resolve_autonomy(
            autonomy_entries.get(apt_name), out_path)
        if autonomy_note:
            autonomy_ignored[apt_name] = autonomy_note
        if autonomy_value == "verified-s2":
            autonomy_counts["verified"] += 1
        elif autonomy_value.startswith("static:"):
            autonomy_counts["static"] += 1
        else:
            autonomy_counts["unclassified"] += 1
        exposed[attr] = {
            "attr": attr,
            "aptName": apt_name,
            "pname": pkg_like["pname"],
            "version": pkg_like["version"],
            "arch": entry["arch"],
            "system": system,
            "name": entry["name"],
            "outPath": out_path,
            "drvPath": entry["drvPath"],
            "publishedDrvPath": entry["publishedDrvPath"],
            "drvContent": entry["drvContent"],
            "deps": c["deps"],
            "meta": package_meta(pkg_like, system, autonomy=autonomy_value),
        }
        declared_deps = entry.get("declared_deps") or list(c["deps"])
        dropped_deps = entry.get("dropped_cycle_deps") or []
        if declared_deps != c["deps"] or dropped_deps:
            exposed[attr]["declaredDeps"] = list(declared_deps)
            exposed[attr]["droppedRuntimeDeps"] = list(dropped_deps)
        if c.get("hidden_inputs"):
            exposed[attr]["hiddenInputs"] = c["hidden_inputs"]
        _attach_recipe_fields(
            exposed[attr], entry.get("recipe_version", 1), toolchain,
            include_historical=reuse_has_v4)
        pkg_manifest = packages.get(apt_name) or {}
        qualified_meta = entry.get("qualified") or pkg_manifest.get("qualified")
        if qualified_meta:
            exposed[attr]["qualified"] = qualified_meta
        dq_meta = (entry.get("dependsQualified")
                   or _depends_qualified_attrs(pkg_manifest))
        if dq_meta:
            exposed[attr]["dependsQualified"] = dq_meta
        prov_meta = entry.get("provides") or _provides_names(pkg_manifest)
        if prov_meta:
            exposed[attr]["provides"] = prov_meta
        logical_meta = (logical_reference_metadata(c["logical_trace"])
                        if c.get("logical_trace") else None)
        if logical_meta:
            exposed[attr]["logicalReferences"] = logical_meta
    for name in sorted(autonomy_entries):
        if name not in packages and name not in base_by_apt:
            autonomy_ignored.setdefault(
                name, "paquete ausente de packages.json")
    autonomy_ignored = {k: autonomy_ignored[k]
                        for k in sorted(autonomy_ignored)}
    s2_data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "scripts": {},
        "hostTools": {},
        "packages": {},
    }
    s2_rebuilt = s2_packages is not None
    if s2_rebuilt:
        s2_mod = _load_s2_package_module()
        recipe = s2_mod.load_recipe(Path(s2_packages))
        for spec in (recipe.get("packages") or {}).values():
            names = [spec.get("origin", "")]
            names.extend(spec.get("closureDeps") or [])
            names.extend(spec.get("tools") or [])
            for dep_name in names:
                if dep_name in unmaterializable:
                    raise SystemExit(
                        f"gen-flake: entrada base {dep_name!r} requerido "
                        f"por S2 no materializable: "
                        f"{unmaterializable[dep_name]}")
        s2_packages_map: dict[str, dict] = {}
        s2_exposed: dict[str, dict] = {}
        for attr, e in exposed.items():
            apt_name = e["aptName"]
            s2_packages_map[apt_name] = {
                "pname": e["pname"],
                "version": e["version"],
                "arch": e["arch"],
                "description": e["meta"].get("description", "") or "",
                "homepage": e["meta"].get("homepage", "") or "",
                "depends": e.get("deps") or [],
            }
            s2_exposed[attr] = {"aptName": apt_name}
        needed_s1 = _s2_needed_s1(recipe, s2_packages_map, s2_exposed)
        s2_drvs: dict[str, dict] = {}
        base_hash_inputs: dict[str, str] = {}
        for attr, e in exposed.items():
            apt_name = e["aptName"]
            c = candidates[apt_name]
            entry = c["entry"]
            if entry.get("source") == "live":
                hash_input = entry["hash_input"]
            elif apt_name in needed_s1:
                base_key = entry.get("base_key")
                if not isinstance(base_key, str):
                    raise SystemExit(
                        f"gen-flake: falta hashInput base para {apt_name!r}")
                if base_key not in base_hash_inputs:
                    try:
                        resolved = _reuse_hash_inputs(
                            old_pkgs, roots=[base_key])
                    except SystemExit as exc:
                        raise SystemExit(
                            f"gen-flake: hashInput base requerido por S2 "
                            f"no calculable para {apt_name} "
                            f"({base_key}): {exc}") from exc
                    if not resolved.get(base_key):
                        raise SystemExit(
                            f"gen-flake: hashInput base vacío para "
                            f"{apt_name} ({base_key})")
                    base_hash_inputs.update(resolved)
                hash_input = base_hash_inputs[base_key]
            else:
                # Entrada base histórica no consumida por ningún paquete S2;
                # su hashInput no se usa (nunca se propaga vacío a S2).
                hash_input = ""
            if apt_name in needed_s1 and not hash_input:
                raise SystemExit(
                    f"gen-flake: hashInput vacío para {apt_name!r} "
                    "requerido por un paquete S2")
            s2_drvs[apt_name] = {
                "out_path": e["outPath"],
                "drv_path": e["drvPath"],
                "hash_input": hash_input,
            }
        s2_data, s2_report = s2_mod.build_s2_packages(
            packages=s2_packages_map,
            drvs=s2_drvs,
            exposed_s1=s2_exposed,
            recipe=recipe,
            arch=arch,
            system=system,
            scripts_dir=Path(__file__).resolve().parent,
            main_programs=MAIN_PROGRAMS,
            candidate_v2=candidate_v2,
        )
    else:
        if base_s2 is not None:
            base_arch = base_s2.get("arch")
            if base_arch not in (None, arch):
                raise SystemExit(
                    f"gen-flake: s2-packages del flake base es {base_arch!r}, "
                    f"se esperaba {arch!r}")
            base_system = base_s2.get("system")
            if base_system not in (None, system):
                raise SystemExit(
                    f"gen-flake: system en s2-packages del flake base es "
                    f"{base_system!r}, se esperaba {system!r}")
            if base_s2.get("schema") not in (None, 1):
                raise SystemExit(
                    f"gen-flake: schema S2 del flake base desconocido: "
                    f"{base_s2.get('schema')!r}")
            for attr, pkg in (base_s2.get("packages") or {}).items():
                if not isinstance(pkg, dict):
                    raise SystemExit(
                        f"gen-flake: paquete S2 base inválido: {attr!r}")
                binding = pkg.get("binding")
                if isinstance(binding, dict) and binding.get("arch") \
                        and binding.get("arch") != arch:
                    raise SystemExit(
                        f"gen-flake: binding S2 base de {attr!r} es para "
                        f"{binding.get('arch')!r}, no {arch!r}")
            s2_data = base_s2
        s2_pkgs = s2_data.get("packages") or {}
        verified_s2 = sum(
            1 for p in s2_pkgs.values()
            if isinstance(p, dict)
            and (p.get("meta") or {}).get("autonomy") == "verified-s2")
        s2_report = {
            "packages": len(s2_pkgs),
            "skipped": 0,
            "skippedDetail": {},
            "autonomy": {
                "verified": verified_s2,
                "static": 0,
                "unclassified": len(s2_pkgs) - verified_s2,
                "ignored": {},
            },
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
        "reusedFlakeCatalog": True,
        "autonomy": {
            "verified": autonomy_counts["verified"],
            "static": autonomy_counts["static"],
            "unclassified": autonomy_counts["unclassified"],
            "ignored": autonomy_ignored,
        },
        "s2": {
            "packages": s2_report["packages"],
            "skipped": s2_report["skipped"],
            "skipped_detail": s2_report["skippedDetail"],
            "autonomy": s2_report["autonomy"],
        },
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
        "appOverrides": APP_OVERRIDES,
        "s1BuilderContract": s1_builder_contract(),
    }
    if hidden_drvs:
        catalog_data["hiddenDrvs"] = hidden_drvs
    if reuse_has_v4 and toolchain is not None:
        rv4_mod = _load_recipe_v4()
        catalog_data["recipeV4Contract"] = rv4_mod.recipe_contract(toolchain)
        catalog_data["recipeSelection"] = _recipe_selection_summary(
            exposed, toolchain)
    catalog_data["provenance"] = catalog_provenance(
        catalog_data, converter_rev, recipe_version)
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog_data, sort_keys=True, separators=(",", ":")) + "\n")
    with (out_dir / "packages.tsv").open("w", encoding="utf-8") as fh:
        for attr in sorted(exposed):
            e = exposed[attr]
            fh.write(f"{e['aptName']}\t{e['attr']}\t{e['outPath']}\n")
    (out_dir / "s2-packages.json").write_text(
        json.dumps(s2_data, sort_keys=True, separators=(",", ":")) + "\n")
    if base_s2_tsv is not None and not s2_rebuilt:
        (out_dir / "s2-packages.tsv").write_bytes(base_s2_tsv)
    else:
        with (out_dir / "s2-packages.tsv").open("w", encoding="utf-8") as fh:
            for attr in sorted(s2_data.get("packages") or {}):
                e = s2_data["packages"][attr]
                fh.write(f"{attr}\t{e['origin']}\t{e['outPath']}\n")
    repo_tp = Path(__file__).resolve().parent.parent / "nix" / "termuxpkgs"
    if repo_tp.is_dir():
        tp_hash = bundle_sha256(repo_tp)
        dest_tp = out_dir / "termuxpkgs"
        if dest_tp.exists():
            shutil.rmtree(dest_tp)
        shutil.copytree(repo_tp, dest_tp)
        repo_templates = repo_tp / "templates"
        if repo_templates.is_dir():
            dest_templates = out_dir / "templates"
            if dest_templates.exists():
                shutil.rmtree(dest_templates)
            shutil.copytree(repo_templates, dest_templates)
        else:
            tpl = out_dir / "templates" / "default"
            tpl.mkdir(parents=True, exist_ok=True)
            example = repo_tp / "examples" / "hello-flake" / "flake.nix"
            if example.is_file():
                shutil.copy2(example, tpl / "flake.nix")
        (out_dir / "termuxpkgs.sha256").write_text(tp_hash + "\n")
        report["termuxpkgsSha256"] = tp_hash
    return report


def _parse_checkpoint_rows(path: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """Lector mínimo de catalog-done-<arch>.tsv (checkpoint firmado)."""
    entries: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, out, pkg_arch = parts[0], parts[1], parts[2]
        row = {
            "name": name, "out": out, "arch": pkg_arch,
            "version": "", "sha256": "", "deps": [], "recipe": "",
        }
        if len(parts) >= 7:
            row.update({
                "version": parts[3] or "",
                "sha256": parts[4] or "",
                "deps": [d for d in parts[6].split() if d],
            })
        if len(parts) >= 8:
            row["recipe"] = parts[7] or ""
        entries[name] = row
        owner[out] = name
    return entries, owner


def _url_from_drv_content(content: str) -> str:
    import re
    match = re.search(r"https://[^\"\\\s]+\.deb", content)
    return match.group(0) if match else ""


def _generate_snapshot(packages_json: Path, arch: str, catalog_tsv: Path | None,
                       out_dir: Path, generated: str | None, autonomy,
                       reuse_flake_tar: Path, checkpoint_tsv: Path,
                       s2_packages: Path | None = None,
                       converter_rev: str = "",
                       recipe_version: str = "",
                       candidate_v2: bool = False,
                       recipe_v4_toolchain: Path | None = None) -> dict:
    """Genera el flake desde el checkpoint del catálogo, no desde el índice
    APT vivo (que puede haber derivado).

    Reconstruye cada paquete usando su versión/sha256 y las rutas exactas de
    dependencias registradas en catalog-done-<arch>.tsv. Para paquetes que
    ya no están en el índice vivo se usan los metadatos/URL de la entrada del
    flake base; si la entrada base ya tiene el outPath publicado se reutiliza
    completa. Todo paquete expuesto debe coincidir con catalog.tsv.
    """
    system = f"{arch}-android"
    catalog = load_catalog(catalog_tsv) if catalog_tsv else None
    autonomy_entries, autonomy_problems = _coerce_autonomy(autonomy)
    autonomy_ignored: dict[str, str] = dict(autonomy_problems)
    autonomy_counts = {"verified": 0, "static": 0, "unclassified": 0}
    base_cat, base_s2, base_s2_tsv = _load_reuse_flake(reuse_flake_tar)
    old_pkgs = base_cat["packages"]
    base_by_apt: dict[str, tuple[str, dict]] = {}
    for base_key, bentry in old_pkgs.items():
        if isinstance(bentry, dict):
            base_by_apt[bentry.get("aptName") or base_key] = (base_key, bentry)
    base_hi: dict[str, str] = {}

    def base_hash_input(base_key: str) -> str:
        if base_key not in base_hi:
            try:
                resolved = _reuse_hash_inputs(old_pkgs, roots=[base_key])
            except SystemExit as exc:
                raise SystemExit(
                    f"gen-flake: hashInput base requerido no calculable "
                    f"para {base_key}: {exc}") from exc
            value = resolved.get(base_key)
            if not value:
                raise SystemExit(
                    f"gen-flake: hashInput base vacío para {base_key}")
            base_hi.update(resolved)
        return base_hi[base_key]

    packages = json.loads(packages_json.read_text(encoding="utf-8"))
    base_has_v4 = any(
        isinstance(e, dict) and e.get("recipeVersion") == 4
        for e in old_pkgs.values())
    toolchain = None
    if _manifest_has_v4(packages) or base_has_v4:
        if recipe_v4_toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta "
                "--recipe-v4-toolchain")
        toolchain = load_recipe_v4_toolchain(recipe_v4_toolchain, system)
    _validate_manifest_generations(packages, toolchain)
    done, owner = _parse_checkpoint_rows(checkpoint_tsv)
    built: dict[str, dict] = {}
    failed: dict[str, str] = {}
    visiting: set[str] = set()

    def build(name: str) -> dict | None:
        if name in built:
            return built[name]
        if name in failed:
            return None
        if name in visiting:
            failed[name] = "ciclo de dependencias"
            return None
        row = done.get(name)
        if row is None:
            failed[name] = "sin fila en checkpoint"
            return None
        be = base_by_apt.get(name)
        if be is not None and be[1].get("outPath") == row["out"]:
            base_key, bentry = be
            for key in ("name", "outPath", "drvPath",
                        "publishedDrvPath", "drvContent"):
                if not isinstance(bentry.get(key), str) or not bentry[key]:
                    failed[name] = f"entrada base incompleta: falta {key}"
                    return None
            meta_old = (bentry.get("meta")
                        if isinstance(bentry.get("meta"), dict) else {})
            if row["deps"]:
                dep_names = [owner.get(p, "") for p in row["deps"]]
                if any(not d for d in dep_names):
                    failed[name] = "dependencia de checkpoint sin dueño"
                    return None
            else:
                dep_names = [str(d) for d in (bentry.get("deps") or [])]
            info = {
                "out_path": bentry["outPath"],
                "drv_path": bentry["drvPath"],
                "published_drv_path": bentry["publishedDrvPath"],
                "drv_content": bentry["drvContent"],
                # Se calcula perezosamente solo si otro paquete o S2 lo usa.
                "hash_input": None,
                "base_key": base_key,
                "deps": dep_names,
                "source": "base",
                "pname": bentry.get("pname") or name,
                "version": str(bentry.get("version") or row["version"]),
                "arch": str(bentry.get("arch") or row["arch"]),
                "description": meta_old.get("description", "") or "",
                "homepage": meta_old.get("homepage", "") or "",
                "qualified": bentry.get("qualified") or "",
                "dependsQualified": dict(
                    bentry.get("dependsQualified") or {}),
                "provides": list(bentry.get("provides") or []),
                "declared_deps": [str(d) for d in
                                  (bentry.get("declaredDeps") or [])],
                "dropped_cycle_deps": [str(d) for d in
                                       (bentry.get("droppedRuntimeDeps")
                                        or [])],
                "recipe_version": int(bentry.get("recipeVersion", 1)),
                "toolchain_id": bentry.get("toolchainId") or "",
                "toolchain_digest": bentry.get("toolchainDigest") or "",
                "hidden_inputs": [str(h) for h in
                                    (bentry.get("hiddenInputs") or [])],
            }
            if info.get("recipe_version") == 4:
                if toolchain is None:
                    raise SystemExit(
                        f"gen-flake: entrada base v4 {name} sin toolchain")
                if info.get("toolchain_id") != toolchain["toolchainId"] \
                        or info.get("toolchain_digest") \
                        != toolchain["toolchainDigest"]:
                    raise SystemExit(
                        f"gen-flake: toolchain de entrada base {name} no "
                        "coincide con el manifiesto activo")
            built[name] = info
            return info
        dep_infos: list[tuple[str, dict]] = []
        for dep_path in row["deps"]:
            dep_name = owner.get(dep_path)
            if dep_name is None:
                failed[name] = "dependencia de checkpoint sin dueño"
                return None
            dep_info = build(dep_name)
            if dep_info is None:
                failed[name] = f"dependencia no construible: {dep_name}"
                return None
            if dep_info["out_path"] != dep_path:
                failed[name] = f"outPath de dependencia no coincide: {dep_name}"
                return None
            dep_infos.append((dep_name, dep_info))
        pkg: dict | None = None
        source = ""
        live_pkg = packages.get(name)
        if live_pkg is not None and row["version"] \
                and live_pkg.get("version") == row["version"] \
                and live_pkg.get("sha256") == row["sha256"]:
            pkg = dict(live_pkg)
            source = "live"
        elif be is not None and row["version"] \
                and str(be[1].get("version", "")) == row["version"]:
            bentry = be[1]
            url = _url_from_drv_content(str(bentry.get("drvContent", "")))
            if not url:
                failed[name] = "URL ausente en entrada base"
                return None
            meta_old = (bentry.get("meta")
                        if isinstance(bentry.get("meta"), dict) else {})
            pkg = {
                "pname": bentry.get("pname") or name,
                "version": row["version"],
                "arch": bentry.get("arch") or row["arch"],
                "sha256": row["sha256"],
                "url": url,
                "depends": [dn for dn, _di in dep_infos],
                "description": meta_old.get("description", "") or "",
                "homepage": meta_old.get("homepage", "") or "",
            }
            source = "base-meta"
        if pkg is None and row["version"] and row["sha256"]:
            # Sin entrada viva ni base (p. ej. paquete añadido después del
            # snapshot base y actualizado después en APT): el checkpoint fija
            # versión/sha/arquitectura y el layout del pool APT es determinista.
            arch_hint = row["out"].rsplit("/", 1)[-1].rsplit("-", 1)[-1]
            if arch_hint not in ("all", arch):
                arch_hint = row["arch"]
            pool_prefix = name[:4] if name.startswith("lib") else name[:1]
            url = ("https://packages-cf.termux.dev/apt/termux-main/pool/main/"
                   f"{pool_prefix}/{name}/{name}_{row['version']}_{arch_hint}.deb")
            pkg = {
                "pname": name,
                "version": row["version"],
                "arch": arch_hint,
                "sha256": row["sha256"],
                "url": url,
                "depends": [dn for dn, _di in dep_infos],
                "description": "",
                "homepage": "",
            }
            source = "derived"
        if pkg is None:
            failed[name] = "sin metadatos coincidentes (vivo/base)"
            return None
        if row["recipe"] in ("1", "2", "3", "4"):
            pkg["recipe_version"] = int(row["recipe"])
        if pkg.get("recipe_version") == 4:
            if toolchain is None:
                failed[name] = "paquete v4 sin toolchain"
                return None
            pkg["toolchainId"] = toolchain["toolchainId"]
            pkg["toolchainDigest"] = toolchain["toolchainDigest"]
        pname = str(pkg["pname"])
        version = str(pkg["version"])
        pkg_arch = str(pkg.get("arch") or row["arch"])
        safe = safe_version(version)
        drv_name = f"termux-{pname}-{safe}-{pkg_arch}"
        dep_paths = [di["out_path"] for _dn, di in dep_infos]
        deb = fixed_flat_path(
            f"termux-{pname}-{safe}-{pkg_arch}.deb", str(pkg["sha256"]))
        visiting.add(name)
        script, builder, path_env, extra_env, args = _derivation_inputs(
            pkg, deb, dep_paths, toolchain)
        try:
            masked_inputs = []
            for _dn, di in dep_infos:
                hi = di.get("hash_input")
                if hi is None:
                    if not di.get("base_key"):
                        raise SystemExit(
                            f"gen-flake: falta hashInput para dependencia "
                            f"{_dn!r} de {name!r}")
                    hi = base_hash_input(di["base_key"])
                    di["hash_input"] = hi
                masked_inputs.append((hi, ["out"]))
            if pkg.get("recipe_version") == 4:
                masked_inputs.extend(_v4_masked_inputs(toolchain))
        except SystemExit as exc:
            failed[name] = str(exc)
            visiting.discard(name)
            return None
        masked_inputs = _dedupe_drv_inputs(masked_inputs)
        masked = aterm_drv(
            drv_name=drv_name, system=system, out_path="", out_env="",
            input_drvs=masked_inputs, input_srcs=[deb], args=args,
            builder=builder, path_env=path_env, extra_env=extra_env)
        out_path = make_output_path(sha256_hex(masked.encode()), drv_name)
        if out_path != row["out"]:
            failed[name] = (
                "salida reconstruida no coincide con checkpoint "
                f"({row['out']} != {out_path})")
            visiting.discard(name)
            return None
        preserved = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked_inputs, input_srcs=[deb],
            args=args, builder=builder, path_env=path_env,
            extra_env=extra_env)
        hash_input = sha256_hex(preserved.encode())
        published_inputs = [(di["published_drv_path"], ["out"])
                             for _dn, di in dep_infos]
        if pkg.get("recipe_version") == 4:
            published_inputs.extend(_v4_publication_inputs(toolchain))
        published_inputs = _dedupe_drv_inputs(published_inputs)
        full_pub = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path,
            input_drvs=published_inputs,
            input_srcs=[deb], args=args, builder=builder,
            path_env=path_env, extra_env=extra_env)
        refs = sorted({deb} | {path for path, _outs in published_inputs})
        published = make_store_path(
            "text" + "".join(":" + r for r in refs),
            "sha256:" + sha256_hex(full_pub.encode()), drv_name + ".drv")
        facade_inputs = [(di["drv_path"], ["out"]) for _dn, di in dep_infos]
        if pkg.get("recipe_version") == 4:
            facade_inputs.extend(_v4_facade_inputs(toolchain))
        facade_inputs = _dedupe_drv_inputs(facade_inputs)
        full = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=facade_inputs,
            input_srcs=[deb], args=args, builder=builder,
            path_env=path_env, extra_env=extra_env)
        facade = make_store_path(
            "text", "sha256:" + sha256_hex(full.encode()), drv_name + ".drv")
        info = {
            "out_path": out_path,
            "drv_path": facade,
            "published_drv_path": published,
            "drv_content": full,
            "hash_input": hash_input,
            "deps": [dn for dn, _di in dep_infos],
            "source": source,
            "pname": pname,
            "version": version,
            "arch": pkg_arch,
            "description": str(pkg.get("description", "") or ""),
            "homepage": str(pkg.get("homepage", "") or ""),
            "recipe_version": int(pkg.get("recipe_version", 1)),
            "toolchain_id": toolchain["toolchainId"]
                if pkg.get("recipe_version") == 4 else "",
            "toolchain_digest": toolchain["toolchainDigest"]
                if pkg.get("recipe_version") == 4 else "",
            "hidden_inputs": _v4_hidden_inputs(toolchain)
                if pkg.get("recipe_version") == 4 else [],
        }
        # NPS-013: conserva metadatos runtime completos si el manifiesto vivo
        # (o la entrada base) declara un ciclo cortado; las aristas inputDrv
        # siguen siendo las del checkpoint (row["deps"], ya acíclicas).
        dep_name_set = {dn for dn, _di in dep_infos}
        if source == "live":
            declared_live = [str(d) for d in (pkg.get("depends") or [])
                             if str(d) in done]
            dropped_live = [
                d for d in declared_live if d not in dep_name_set]
        elif be is not None and isinstance(be[1].get("declaredDeps"), list):
            declared_live = [str(d) for d in be[1]["declaredDeps"]]
            dropped_live = [str(d) for d in
                            (be[1].get("droppedRuntimeDeps") or [])]
        else:
            declared_live = [str(d) for d in (pkg.get("depends") or [])
                             if str(d) in done]
            dropped_live = [
                d for d in declared_live if d not in dep_name_set]
        info["declared_deps"] = declared_live
        info["dropped_cycle_deps"] = dropped_live
        built[name] = info
        visiting.discard(name)
        return info

    for name in sorted(done):
        build(name)
    candidates: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    used_attrs: dict[str, str] = {}
    all_names = sorted(set(done) | (set(catalog) if catalog is not None else set()))
    for name in all_names:
        info = built.get(name)
        row = catalog.get(name) if catalog is not None else None
        if info is None:
            skipped[name] = failed.get(name, "sin fila en checkpoint")
            continue
        if catalog is not None:
            if row is None:
                skipped[name] = "sin fila en catalog.tsv (no publicado)"
                continue
            if row[1] != info["out_path"]:
                skipped[name] = (
                    "catalog.tsv difiere del checkpoint "
                    f"({row[1]} != {info['out_path']})")
                continue
        attr = attr_name_for(name)
        if attr in used_attrs and used_attrs[attr] != name:
            skipped[name] = (
                f"colisión de atributo {attr!r} con {used_attrs[attr]}")
            continue
        used_attrs[attr] = name
        deps_attrs = [attr_name_for(str(d)) for d in info["deps"]
                      if str(d) != name]
        candidates[name] = {"attr": attr, "info": info,
                            "deps": deps_attrs}
    # NPS-015: trazar referencias lógicas antes de materializar hiddenDrvs.
    # La selección lógica actual no reemplaza el inputDrv inmutable ya
    # embebido: si difiere se conserva como hiddenDrv y se anota la traza.
    selected_by_attr: dict[str, str] = {}
    for c in candidates.values():
        if isinstance(c["info"].get("drv_path"), str):
            selected_by_attr[c["attr"]] = c["info"]["drv_path"]
    (drv_by_qualified, qualified_by_attr,
     capability_index) = logical_provider_context(candidates, packages)
    for name, c in candidates.items():
        info = c["info"]
        if info.get("source") != "base":
            continue
        logical_drvs, provider_q = resolve_entry_logical_providers(
            {"deps": c["deps"], "drvContent": info.get("drv_content"),
             "dependsQualified": info.get("dependsQualified") or {},
             "qualified": info.get("qualified") or "",
             "provides": info.get("provides") or []},
            name, packages, drv_by_qualified,
            qualified_by_attr, capability_index)
        hidden_expected = []
        if info.get("recipe_version") == 4 and toolchain is not None:
            hidden_expected = _v4_hidden_inputs(toolchain)
        trace = trace_logical_references(
            {"deps": c["deps"], "drvContent": info.get("drv_content")},
            selected_by_attr, logical_drvs, provider_q,
            hidden_drvs=hidden_expected)
        if trace["stale"] or trace["missing"]:
            c["logical_trace"] = trace
    # Una entrada base reutilizada puede contener en su drvContent un
    # inputDrv de una versión histórica de su dependencia que ya no está
    # seleccionada en este snapshot (p.ej. una dependencia reconstruida con
    # otro drvPath). Nix exige que ese .drv exista al validar el flake. Si el
    # inputDrv histórico existe en el flake base con drvContent y store path
    # coherentes (builtins.toFile), se materializa como hiddenDrvs (no
    # expuesto) y se fuerza antes del .drv del paquete; si no, fail-closed.
    base_drv_map: dict[str, dict] = {}
    for bentry in old_pkgs.values():
        if isinstance(bentry, dict) and isinstance(bentry.get("drvPath"), str):
            base_drv_map[bentry["drvPath"]] = bentry
    # El flake base puede haber materializado hiddenDrvs en el snapshot
    # anterior; encadenarlos permite resolver referencias históricas
    # transitivas sin volver a caer en un inputDrv ausente.
    for hpath, hentry in (base_cat.get("hiddenDrvs") or {}).items():
        if not isinstance(hpath, str) or not isinstance(hentry, dict):
            continue
        hname = hentry.get("name")
        hcontent = hentry.get("content")
        if isinstance(hname, str) and hname.endswith(".drv"):
            hname = hname[:-4]
        if isinstance(hname, str) and hname and isinstance(hcontent, str):
            base_drv_map.setdefault(hpath, {
                "drvPath": hpath, "name": hname, "drvContent": hcontent})
    hidden_drvs: dict[str, dict] = {}
    snapshot_has_v4 = any(
        c["info"].get("recipe_version") == 4 for c in candidates.values())
    if snapshot_has_v4:
        if toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta "
                "--recipe-v4-toolchain")
        hidden_drvs.update(_load_recipe_v4().hidden_toolchain_drvs(toolchain))

    def resolve_hidden(drv_path: str, stack: set[str]) -> None:
        if drv_path in hidden_drvs:
            return
        if drv_path in stack:
            raise SystemExit(f"ciclo hiddenDrvs en {drv_path}")
        bentry = base_drv_map.get(drv_path)
        if not isinstance(bentry, dict):
            raise SystemExit(
                f"inputDrv histórico {drv_path} ausente del flake base")
        content = bentry.get("drvContent")
        name = bentry.get("name")
        if not isinstance(content, str) or not content.startswith("Derive(") \
                or not isinstance(name, str) or not name:
            raise SystemExit(
                f"entrada base sin drvContent/name válido para {drv_path}")
        calc = make_store_path(
            "text", "sha256:" + sha256_hex(content.encode()), name + ".drv")
        if calc != drv_path:
            raise SystemExit(
                f"drvPath histórico no reproducible con toFile: "
                f"{drv_path} != {calc}")
        stack = set(stack)
        stack.add(drv_path)
        refs = sorted(set(re.findall(r'"(/data/[^"]+\.drv)"', content)))
        for ref in refs:
            resolve_hidden(ref, stack)
        hidden_drvs[drv_path] = {
            "name": name + ".drv",
            "content": content,
            "deps": refs,
        }

    for name in list(candidates):
        info = candidates[name]["info"]
        refs = re.findall(r'"(/data/[^"]+\.drv)"',
                          str(info.get("drv_content") or ""))
        drv_by_attr = {
            c["attr"]: c["info"]["drv_path"] for c in candidates.values()
        }
        allowed = {
            drv_by_attr[d]
            for d in candidates[name]["deps"] if d in drv_by_attr
        }
        missing_refs = sorted({r for r in refs if r not in allowed})
        if missing_refs:
            try:
                for ref in missing_refs:
                    resolve_hidden(ref, set())
            except SystemExit as exc:
                if catalog is not None and name in catalog:
                    raise SystemExit(
                        f"inputDrv histórico no materializable en {name}: {exc}"
                    ) from exc
                skipped[name] = f"inputDrv histórico no materializable: {exc}"
                del candidates[name]
                continue
            candidates[name]["hidden_inputs"] = missing_refs
    changed = True
    while changed:
        changed = False
        attrs_present = {c["attr"] for c in candidates.values()}
        for name in list(candidates):
            missing = [d for d in candidates[name]["deps"]
                       if d not in attrs_present]
            if missing:
                skipped[name] = (
                    "dependencia no expuesta en el flake: "
                    + ", ".join(sorted(missing)))
                del candidates[name]
                changed = True
    exposed: dict[str, dict] = {}
    for name in sorted(candidates):
        c = candidates[name]
        attr = c["attr"]
        info = c["info"]
        out_path = info["out_path"]
        pkg_like = {
            "pname": info["pname"],
            "version": info["version"],
            "description": info["description"],
            "homepage": info["homepage"],
        }
        autonomy_value, autonomy_note = resolve_autonomy(
            autonomy_entries.get(name), out_path)
        if autonomy_note:
            autonomy_ignored[name] = autonomy_note
        if autonomy_value == "verified-s2":
            autonomy_counts["verified"] += 1
        elif autonomy_value.startswith("static:"):
            autonomy_counts["static"] += 1
        else:
            autonomy_counts["unclassified"] += 1
        exposed[attr] = {
            "attr": attr,
            "aptName": name,
            "pname": info["pname"],
            "version": info["version"],
            "arch": info["arch"],
            "system": system,
            "name": (f"termux-{info['pname']}-"
                     f"{safe_version(info['version'])}-{info['arch']}"),
            "outPath": out_path,
            "drvPath": info["drv_path"],
            "publishedDrvPath": info["published_drv_path"],
            "drvContent": info["drv_content"],
            "deps": c["deps"],
            "meta": package_meta(pkg_like, system, autonomy=autonomy_value),
        }
        declared_info = info.get("declared_deps") or list(info["deps"])
        declared_attrs = [attr_name_for(str(d)) for d in declared_info
                          if attr_name_for(str(d)) != attr]
        dropped_attrs = [attr_name_for(str(d)) for d in
                         (info.get("dropped_cycle_deps") or [])]
        if declared_attrs != c["deps"] or dropped_attrs:
            exposed[attr]["declaredDeps"] = declared_attrs
            exposed[attr]["droppedRuntimeDeps"] = dropped_attrs
        if c.get("hidden_inputs"):
            exposed[attr]["hiddenInputs"] = c["hidden_inputs"]
        _attach_recipe_fields(
            exposed[attr], info.get("recipe_version", 1), toolchain,
            include_historical=snapshot_has_v4)
        pkg_manifest = packages.get(name) or {}
        qualified_meta = info.get("qualified") or pkg_manifest.get("qualified")
        if qualified_meta:
            exposed[attr]["qualified"] = qualified_meta
        dq_meta = (info.get("dependsQualified")
                   or _depends_qualified_attrs(pkg_manifest))
        if dq_meta:
            exposed[attr]["dependsQualified"] = dq_meta
        prov_meta = info.get("provides") or _provides_names(pkg_manifest)
        if prov_meta:
            exposed[attr]["provides"] = prov_meta
        logical_meta = (logical_reference_metadata(c["logical_trace"])
                        if c.get("logical_trace") else None)
        if logical_meta:
            exposed[attr]["logicalReferences"] = logical_meta
    for name in sorted(autonomy_entries):
        if name not in built and name not in packages:
            autonomy_ignored.setdefault(
                name, "paquete ausente de packages.json")
    autonomy_ignored = {k: autonomy_ignored[k]
                        for k in sorted(autonomy_ignored)}
    s2_data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "scripts": {},
        "hostTools": {},
        "packages": {},
    }
    s2_rebuilt = s2_packages is not None
    if s2_rebuilt:
        s2_mod = _load_s2_package_module()
        recipe = s2_mod.load_recipe(Path(s2_packages))
        s2_packages_map: dict[str, dict] = {}
        s2_exposed: dict[str, dict] = {}
        for attr, e in exposed.items():
            name = e["aptName"]
            s2_packages_map[name] = {
                "pname": e["pname"],
                "version": e["version"],
                "arch": e["arch"],
                "description": e["meta"].get("description", "") or "",
                "homepage": e["meta"].get("homepage", "") or "",
                "depends": e.get("deps") or [],
            }
            s2_exposed[attr] = {"aptName": name}
        needed_s1 = _s2_needed_s1(recipe, s2_packages_map, s2_exposed)
        s2_drvs: dict[str, dict] = {}
        for attr, e in exposed.items():
            name = e["aptName"]
            info = built[name]
            hi = info.get("hash_input")
            if name in needed_s1 and hi is None:
                if info.get("source") == "base" and info.get("base_key"):
                    try:
                        hi = base_hash_input(info["base_key"])
                    except SystemExit as exc:
                        raise SystemExit(
                            f"gen-flake: hashInput base requerido por S2 "
                            f"no calculable para {name}: {exc}") from exc
                    info["hash_input"] = hi
                else:
                    raise SystemExit(
                        f"gen-flake: hashInput ausente para {name!r} "
                        "requerido por un paquete S2")
            s2_drvs[name] = {
                "out_path": e["outPath"],
                "drv_path": e["drvPath"],
                "hash_input": hi or "",
            }
        s2_data, s2_report = s2_mod.build_s2_packages(
            packages=s2_packages_map, drvs=s2_drvs,
            exposed_s1=s2_exposed, recipe=recipe, arch=arch, system=system,
            scripts_dir=Path(__file__).resolve().parent,
            main_programs=MAIN_PROGRAMS,
            candidate_v2=candidate_v2)
    else:
        if base_s2 is not None:
            base_arch = base_s2.get("arch")
            if base_arch not in (None, arch):
                raise SystemExit(
                    f"gen-flake: s2-packages del flake base es {base_arch!r}, "
                    f"se esperaba {arch!r}")
            base_system = base_s2.get("system")
            if base_system not in (None, system):
                raise SystemExit(
                    f"gen-flake: system en s2-packages del flake base es "
                    f"{base_system!r}, se esperaba {system!r}")
            if base_s2.get("schema") not in (None, 1):
                raise SystemExit(
                    f"gen-flake: schema S2 del flake base desconocido: "
                    f"{base_s2.get('schema')!r}")
            for attr, pkg in (base_s2.get("packages") or {}).items():
                if not isinstance(pkg, dict):
                    raise SystemExit(
                        f"gen-flake: paquete S2 base inválido: {attr!r}")
                binding = pkg.get("binding")
                if isinstance(binding, dict) and binding.get("arch") \
                        and binding.get("arch") != arch:
                    raise SystemExit(
                        f"gen-flake: binding S2 base de {attr!r} es para "
                        f"{binding.get('arch')!r}, no {arch!r}")
            s2_data = base_s2
        s2_pkgs = s2_data.get("packages") or {}
        verified_s2 = sum(
            1 for p in s2_pkgs.values()
            if isinstance(p, dict)
            and (p.get("meta") or {}).get("autonomy") == "verified-s2")
        s2_report = {
            "packages": len(s2_pkgs), "skipped": 0, "skippedDetail": {},
            "autonomy": {
                "verified": verified_s2, "static": 0,
                "unclassified": len(s2_pkgs) - verified_s2,
                "ignored": {},
            },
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
        "reusedFlakeCatalog": True,
        "checkpointSnapshot": True,
        "autonomy": {
            "verified": autonomy_counts["verified"],
            "static": autonomy_counts["static"],
            "unclassified": autonomy_counts["unclassified"],
            "ignored": autonomy_ignored,
        },
        "s2": {
            "packages": s2_report["packages"],
            "skipped": s2_report["skipped"],
            "skipped_detail": s2_report["skippedDetail"],
            "autonomy": s2_report["autonomy"],
        },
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
        "appOverrides": APP_OVERRIDES,
        "s1BuilderContract": s1_builder_contract(),
    }
    if hidden_drvs:
        catalog_data["hiddenDrvs"] = hidden_drvs
    if snapshot_has_v4 and toolchain is not None:
        rv4_mod = _load_recipe_v4()
        catalog_data["recipeV4Contract"] = rv4_mod.recipe_contract(toolchain)
        catalog_data["recipeSelection"] = _recipe_selection_summary(
            exposed, toolchain)
    catalog_data["provenance"] = catalog_provenance(
        catalog_data, converter_rev, recipe_version)
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog_data, sort_keys=True, separators=(",", ":")) + "\n")
    with (out_dir / "packages.tsv").open("w", encoding="utf-8") as fh:
        for attr in sorted(exposed):
            e = exposed[attr]
            fh.write(f"{e['aptName']}\t{e['attr']}\t{e['outPath']}\n")
    (out_dir / "s2-packages.json").write_text(
        json.dumps(s2_data, sort_keys=True, separators=(",", ":")) + "\n")
    if base_s2_tsv is not None and not s2_rebuilt:
        (out_dir / "s2-packages.tsv").write_bytes(base_s2_tsv)
    else:
        with (out_dir / "s2-packages.tsv").open("w", encoding="utf-8") as fh:
            for attr in sorted(s2_data.get("packages") or {}):
                e = s2_data["packages"][attr]
                fh.write(f"{attr}\t{e['origin']}\t{e['outPath']}\n")
    repo_tp = Path(__file__).resolve().parent.parent / "nix" / "termuxpkgs"
    if repo_tp.is_dir():
        tp_hash = bundle_sha256(repo_tp)
        dest_tp = out_dir / "termuxpkgs"
        if dest_tp.exists():
            shutil.rmtree(dest_tp)
        shutil.copytree(repo_tp, dest_tp)
        repo_templates = repo_tp / "templates"
        if repo_templates.is_dir():
            dest_templates = out_dir / "templates"
            if dest_templates.exists():
                shutil.rmtree(dest_templates)
            shutil.copytree(repo_templates, dest_templates)
        else:
            tpl = out_dir / "templates" / "default"
            tpl.mkdir(parents=True, exist_ok=True)
            example = repo_tp / "examples" / "hello-flake" / "flake.nix"
            if example.is_file():
                shutil.copy2(example, tpl / "flake.nix")
        (out_dir / "termuxpkgs.sha256").write_text(tp_hash + "\n")
        report["termuxpkgsSha256"] = tp_hash
    return report



def catalog_provenance(catalog_data: dict, converter_rev: str = "",
                       recipe_version: str = "") -> dict:
    """Huella de procedencia e identidad del catálogo emitido.

    Ata la metadata de paquetes, las derivaciones, el cierre de dependencias
    y los drvs ocultos a las revisiones de conversor y receta. Cualquier
    cambio en esos inputs cambia `catalogId`, de modo que un snapshot y un
    catálogo.tsv de otra generación no pueden mezclarse silenciosamente.
    """
    pkgs = catalog_data.get("packages") or {}
    hidden = catalog_data.get("hiddenDrvs") or {}
    ext_deps = catalog_data.get("extDeps") or {}

    def canon(value) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    def digest(value) -> str:
        return sha256_hex(canon(value).encode())

    metadata = {}
    identity = {}
    closure = {}
    for attr in sorted(pkgs):
        p = pkgs[attr]
        meta = p.get("meta") if isinstance(p.get("meta"), dict) else {}
        metadata[attr] = {
            "aptName": p.get("aptName", ""),
            "pname": p.get("pname", ""),
            "version": p.get("version", ""),
            "arch": p.get("arch", ""),
            "deps": p.get("deps") or [],
            "meta": meta,
        }
        identity[attr] = {
            "outPath": p.get("outPath", ""),
            "drvPath": p.get("drvPath", ""),
            "publishedDrvPath": p.get("publishedDrvPath", ""),
            "drvSha256": sha256_hex(str(p.get("drvContent", "")).encode()),
            "deps": p.get("deps") or [],
            "hiddenInputs": p.get("hiddenInputs") or [],
            "logicalReferences": p.get("logicalReferences") or {},
        }
        if "recipeVersion" in p:
            identity[attr]["recipeVersion"] = p.get("recipeVersion")
        if p.get("recipeVersion") == 4:
            identity[attr]["toolchainId"] = p.get("toolchainId")
            identity[attr]["toolchainDigest"] = p.get("toolchainDigest")
        # NPS-013: solo los paquetes con ciclo runtime cortado añaden estos
        # campos; los catálogos acíclicos conservan metadata/identity/closure
        # y por tanto catalogId byte-idénticos.
        if p.get("declaredDeps") is not None:
            metadata[attr]["declaredDeps"] = p.get("declaredDeps") or []
            identity[attr]["declaredDeps"] = p.get("declaredDeps") or []
            identity[attr]["droppedRuntimeDeps"] = (
                p.get("droppedRuntimeDeps") or [])
        closure[attr] = sorted(p.get("deps") or [])
    metadata_rev = digest(metadata)
    derivation_rev = digest(identity)
    closure_rev = digest(closure)
    # Drvs ocultos y dependencias externas (flake de una fuente): forman
    # parte de la identidad de derivación aunque no se expongan como attrs.
    hidden_rev = digest({"hiddenDrvs": hidden, "extDeps": ext_deps})
    id_payload = {
        "arch": catalog_data.get("arch", ""),
        "system": catalog_data.get("system", ""),
        "storeDir": catalog_data.get("storeDir", ""),
        "converterRev": converter_rev,
        "recipeVersion": recipe_version,
        "metadataRev": metadata_rev,
        "derivationRev": derivation_rev,
        "closureRev": closure_rev,
        "hiddenDrvsRev": hidden_rev,
    }
    if catalog_data.get("recipeV4Contract") is not None:
        id_payload["recipeV4Contract"] = catalog_data.get("recipeV4Contract")
    if catalog_data.get("recipeSelection") is not None:
        id_payload["recipeSelection"] = catalog_data.get("recipeSelection")
    catalog_id = digest(id_payload)
    return {
        "schema": 1,
        "arch": catalog_data.get("arch", ""),
        "system": catalog_data.get("system", ""),
        "storeDir": catalog_data.get("storeDir", ""),
        "converterRev": converter_rev,
        "recipeVersion": recipe_version,
        "metadataRev": metadata_rev,
        "derivationRev": derivation_rev,
        "closureRev": closure_rev,
        "hiddenDrvsRev": hidden_rev,
        "catalogId": catalog_id,
    }

def generate(packages_json: Path, arch: str, catalog_tsv: Path | None,
             out_dir: Path, generated: str | None,
             autonomy=None, s2_packages: Path | None = None,
             reuse_flake_tar: Path | None = None,
             source_flake: bool = False,
             checkpoint_tsv: Path | None = None,
             converter_rev: str = "",
             recipe_version: str = "",
             candidate_v2: bool = False,
             recipe_v4_toolchain: Path | None = None) -> dict:
    # source_flake (M21): flake de UNA fuente opt-in. Solo se exponen los
    # paquetes del catalog.tsv por fuente; las dependencias hacia
    # termux-main (presentes en el manifiesto combinado pero fuera de ese
    # catálogo) no se exponen como attrs (ya viven en el flake `termux`),
    # pero su .drv reconstruido sí viaja como extDeps para que
    # checkInvariants resuelva los inputDrvs del paquete de la fuente.
    # Sin este modo el comportamiento es idéntico al histórico de main.
    packages_preview = json.loads(packages_json.read_text())
    rv4_any = _manifest_has_v4(packages_preview)
    toolchain = None
    if rv4_any:
        if recipe_v4_toolchain is None:
            raise SystemExit(
                "gen-flake: hay paquetes Recipe v4 y falta --recipe-v4-toolchain")
        toolchain = load_recipe_v4_toolchain(
            recipe_v4_toolchain, f"{arch}-android")
        _validate_manifest_generations(packages_preview, toolchain)
    elif recipe_v4_toolchain is not None:
        raise SystemExit(
            "gen-flake: --recipe-v4-toolchain exige paquetes recipe_version=4")
    else:
        _validate_manifest_generations(packages_preview, None)
    if reuse_flake_tar is not None and checkpoint_tsv is not None:
        return _generate_snapshot(packages_json, arch, catalog_tsv, out_dir,
                                  generated, autonomy, reuse_flake_tar,
                                  checkpoint_tsv, s2_packages=s2_packages,
                                  converter_rev=converter_rev,
                                  recipe_version=recipe_version,
                                  candidate_v2=candidate_v2,
                                  recipe_v4_toolchain=recipe_v4_toolchain)
    if reuse_flake_tar is not None:
        return _generate_reuse(packages_json, arch, catalog_tsv, out_dir,
                               generated, autonomy, reuse_flake_tar,
                               s2_packages=s2_packages,
                               converter_rev=converter_rev,
                               recipe_version=recipe_version,
                               candidate_v2=candidate_v2,
                               recipe_v4_toolchain=recipe_v4_toolchain)
    packages = packages_preview
    system = f"{arch}-android"
    drvs = reconstruct(packages, system, toolchain=toolchain)
    catalog = load_catalog(catalog_tsv) if catalog_tsv else None
    autonomy_entries, autonomy_problems = _coerce_autonomy(autonomy)
    autonomy_ignored: dict[str, str] = dict(autonomy_problems)
    autonomy_counts = {"verified": 0, "static": 0, "unclassified": 0}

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
    # En modo source_flake, una dep dentro del manifiesto combinado pero
    # fuera del catálogo por fuente (p. ej. de termux-main) no vacía el
    # flake: viaja como extDeps (su .drv reconstruido), sin attr propio.
    changed = True
    while changed:
        changed = False
        attrs_present = {c["attr"] for c in candidates.values()}
        for apt_name in list(candidates):
            missing = []
            for d in candidates[apt_name]["pkg"].get("depends", []):
                if d == apt_name or attr_name_for(d) in attrs_present:
                    continue
                if source_flake and d in packages:
                    continue  # extDep reconstruible desde el manifiesto
                missing.append(d)
            if missing:
                skipped[apt_name] = (
                    "dependencia no expuesta en el flake: " + ", ".join(sorted(missing)))
                del candidates[apt_name]
                changed = True

    exposed: dict[str, dict] = {}
    catalog_has_v4 = any(
        c["info"].get("recipe_version") == 4 for c in candidates.values())
    # Tabla global de extDeps (solo source_flake): drvName -> {content, deps}.
    # El flake la materializa recursivamente (toFile exige que los .drv
    # referenciados en el content existan ya).
    ext_table: dict[str, dict] = {}
    for apt_name in sorted(candidates):
        c = candidates[apt_name]
        attr, info, pkg = c["attr"], c["info"], c["pkg"]
        # NPS-013: deps Nix (inputDrvs) son las aristas efectivas acíclicas;
        # declaredDeps conserva el grafo runtime completo cuando difiere.
        deps = [attr_name_for(d) for d in info["deps"] if d != apt_name]
        declared_attrs = [attr_name_for(d) for d in info["declared_deps"]
                          if d != apt_name]
        dropped_attrs = [attr_name_for(d)
                         for d in info.get("dropped_cycle_deps", [])]
        if source_flake:
            # mkPkg mapea deps contra packages.<attr>: en un flake por
            # fuente solo pueden figurar attrs de esta fuente. Las deps
            # de main viajan como extDeps (abajo), no como attrs.
            _attr_set = {c["attr"] for c in candidates.values()}
            deps = [d for d in deps if d in _attr_set]
            declared_attrs = [d for d in declared_attrs if d in _attr_set]
            dropped_attrs = [d for d in dropped_attrs if d in _attr_set]
        autonomy_value, autonomy_note = resolve_autonomy(
            autonomy_entries.get(apt_name), info["out_path"])
        if autonomy_note:
            autonomy_ignored[apt_name] = autonomy_note
        if autonomy_value == "verified-s2":
            autonomy_counts["verified"] += 1
        elif autonomy_value.startswith("static:"):
            autonomy_counts["static"] += 1
        else:
            autonomy_counts["unclassified"] += 1
        # extDeps (solo source_flake): deps en el manifiesto pero fuera del
        # flake por fuente. Viajan en la tabla global extDeps (content +
        # drvNames de sus deps directas) para que el flake las materialice
        # recursivamente antes de cada toFile; aquí solo se anota la lista de
        # extDeps (cierre transitivo) que mkPkg debe forzar para este paquete.
        ext_deps: list[str] = []
        if source_flake:
            exposed_attrs = {c["attr"] for c in candidates.values()}
            queue = list(pkg.get("depends", []))
            seen_ext: set[str] = set()
            while queue:
                d = queue.pop()
                if d == apt_name or d in seen_ext:
                    continue
                seen_ext.add(d)
                if attr_name_for(d) in exposed_attrs:
                    continue  # attr propio: ya viaja por packages.<dep>
                if d not in drvs:
                    continue
                dn = drvs[d]["name"]
                if dn not in ext_table:
                    deps_of = []
                    for dd in packages.get(d, {}).get("depends", []):
                        if dd == d or dd == apt_name or dd not in drvs:
                            continue
                        deps_of.append(drvs[dd]["name"])
                    ext_table[dn] = {
                        "content": drvs[d]["drv_content"],
                        "deps": sorted(set(deps_of)),
                    }
                if dn not in ext_deps:
                    ext_deps.append(dn)
                queue.extend(packages.get(d, {}).get("depends", []))
            ext_deps.sort()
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
            "hashInput": info["hash_input"],
            "deps": deps,
            "extDeps": ext_deps,
            "meta": package_meta(pkg, system, autonomy=autonomy_value),
        }
        if declared_attrs != deps or dropped_attrs:
            exposed[attr]["declaredDeps"] = declared_attrs
            exposed[attr]["droppedRuntimeDeps"] = dropped_attrs
        if pkg.get("qualified"):
            exposed[attr]["qualified"] = pkg["qualified"]
        dq_meta = _depends_qualified_attrs(pkg)
        if dq_meta:
            exposed[attr]["dependsQualified"] = dq_meta
        prov_meta = _provides_names(pkg)
        if prov_meta:
            exposed[attr]["provides"] = prov_meta
        _attach_recipe_fields(
            exposed[attr], info.get("recipe_version", 1), toolchain,
            include_historical=catalog_has_v4)
    for name in sorted(autonomy_entries):
        if name not in packages:
            autonomy_ignored.setdefault(
                name, "paquete ausente de packages.json")
    autonomy_ignored = {k: autonomy_ignored[k]
                        for k in sorted(autonomy_ignored)}

    s2_data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "scripts": {},
        "hostTools": {},
        "packages": {},
    }
    s2_report = {
        "packages": 0,
        "skipped": 0,
        "skippedDetail": {},
        "autonomy": {
            "verified": 0,
            "static": 0,
            "unclassified": 0,
            "ignored": {},
        },
    }
    if s2_packages is not None:
        s2_mod = _load_s2_package_module()
        recipe = s2_mod.load_recipe(Path(s2_packages))
        s2_data, s2_report = s2_mod.build_s2_packages(
            packages=packages,
            drvs=drvs,
            exposed_s1=exposed,
            recipe=recipe,
            arch=arch,
            system=system,
            scripts_dir=Path(__file__).resolve().parent,
            main_programs=MAIN_PROGRAMS,
            candidate_v2=candidate_v2,
        )

    report = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "generated": generated or "",
        "packages": len(exposed),
        "skipped": len(skipped),
        "skipped_detail": skipped,
        "autonomy": {
            "verified": autonomy_counts["verified"],
            "static": autonomy_counts["static"],
            "unclassified": autonomy_counts["unclassified"],
            "ignored": autonomy_ignored,
        },
        "s2": {
            "packages": s2_report["packages"],
            "skipped": s2_report["skipped"],
            "skipped_detail": s2_report["skippedDetail"],
            "autonomy": s2_report["autonomy"],
        },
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
        "appOverrides": APP_OVERRIDES,
        "s1BuilderContract": s1_builder_contract(),
    }
    if source_flake and ext_table:
        catalog_data["extDeps"] = ext_table
    if toolchain is not None and any(
            p.get("recipeVersion") == 4 for p in exposed.values()):
        rv4_mod = _load_recipe_v4()
        catalog_data["recipeV4Contract"] = rv4_mod.recipe_contract(toolchain)
        hidden = dict(catalog_data.get("hiddenDrvs") or {})
        hidden.update(rv4_mod.hidden_toolchain_drvs(toolchain))
        catalog_data["hiddenDrvs"] = hidden
        catalog_data["recipeSelection"] = _recipe_selection_summary(
            exposed, toolchain)
    catalog_data["provenance"] = catalog_provenance(
        catalog_data, converter_rev, recipe_version)
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog_data, sort_keys=True, separators=(",", ":")) + "\n")
    # Índice ligero para que pkg sepa qué paquetes del catálogo están expuestos
    # por el flake con el mismo store path (procedencia para nix profile).
    with (out_dir / "packages.tsv").open("w", encoding="utf-8") as fh:
        for attr in sorted(exposed):
            e = exposed[attr]
            fh.write(f"{e['aptName']}\t{e['attr']}\t{e['outPath']}\n")
    # Datos S2 (aunque estén vacíos el flake los lee): las derivaciones viven
    # en s2-packages.json; packages.tsv sigue siendo solo el índice S1 para
    # `pkg` (un attr S2 no sustituye ni pisa al paquete S1 del catálogo).
    (out_dir / "s2-packages.json").write_text(
        json.dumps(s2_data, sort_keys=True, separators=(",", ":")) + "\n")
    with (out_dir / "s2-packages.tsv").open("w", encoding="utf-8") as fh:
        for attr in sorted(s2_data["packages"]):
            e = s2_data["packages"][attr]
            fh.write(f"{attr}\t{e['origin']}\t{e['outPath']}\n")
    # Biblioteca termuxpkgs + plantillas + ejemplos completos dentro del
    # flake publicado, y manifiesto de hash del árbol empaquetado.
    repo_tp = Path(__file__).resolve().parent.parent / "nix" / "termuxpkgs"
    if repo_tp.is_dir():
        tp_hash = bundle_sha256(repo_tp)
        dest_tp = out_dir / "termuxpkgs"
        if dest_tp.exists():
            shutil.rmtree(dest_tp)
        shutil.copytree(repo_tp, dest_tp)
        repo_templates = repo_tp / "templates"
        if repo_templates.is_dir():
            dest_templates = out_dir / "templates"
            if dest_templates.exists():
                shutil.rmtree(dest_templates)
            shutil.copytree(repo_templates, dest_templates)
        else:
            tpl = out_dir / "templates" / "default"
            tpl.mkdir(parents=True, exist_ok=True)
            example = repo_tp / "examples" / "hello-flake" / "flake.nix"
            if example.is_file():
                shutil.copy2(example, tpl / "flake.nix")
        (out_dir / "termuxpkgs.sha256").write_text(tp_hash + "\n")
        report["termuxpkgsSha256"] = tp_hash
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    ap.add_argument("--catalog-tsv", type=Path, default=None)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--generated", default=None)
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--autonomy-json", type=Path, default=None,
                    help="JSON de clasificación estática S2 (opcional)")
    ap.add_argument("--s2-packages", type=Path, default=None,
                    help="receta declarativa de paquetes S2 (p.ej. s2/packages.json)")
    ap.add_argument("--reuse-flake-tar", type=Path, default=None,
                    help="flake.tar.gz publicado previo del que reutilizar catalog.json/S2 cuando el índice APT en vivo derivó")
    ap.add_argument("--checkpoint-tsv", type=Path, default=None,
                    help="catalog-done-<arch>.tsv firmado: reconstrucción fiel al snapshot publicado (con --reuse-flake-tar)")
    ap.add_argument("--source-flake", action="store_true",
                    help="flake de una fuente opt-in M21: deps de main como extDeps (sin attr), sin cambiar main")
    ap.add_argument("--converter-rev", default="",
                    help="revisión del conversor embebida en provenance")
    ap.add_argument("--recipe-version", default="",
                    help="revisión de receta embebida en provenance")
    ap.add_argument("--candidate-adapter-v2", action="store_true",
                    help="candidato privado: construye S2 con s2-adapt-v2.py "
                         "(no modifica la v1 pública)")
    ap.add_argument("--recipe-v4-toolchain", type=Path, default=None,
                    help="manifiesto JSON del toolchain inmutable de Recipe v4 "
                         "(obligatorio si el manifiesto tiene recipe_version=4)")
    args = ap.parse_args()

    autonomy = None
    if args.autonomy_json is not None:
        autonomy = load_autonomy_file(args.autonomy_json)
    report = generate(args.packages_json, args.arch, args.catalog_tsv,
                      args.out_dir, args.generated, autonomy=autonomy,
                      s2_packages=args.s2_packages,
                      reuse_flake_tar=args.reuse_flake_tar,
                      source_flake=args.source_flake,
                      checkpoint_tsv=args.checkpoint_tsv,
                      converter_rev=args.converter_rev,
                      recipe_version=args.recipe_version,
                      candidate_v2=args.candidate_adapter_v2,
                      recipe_v4_toolchain=args.recipe_v4_toolchain)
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
