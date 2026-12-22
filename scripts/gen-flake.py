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
import hashlib
import importlib.util
import json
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
    "openssl": "openssl",
}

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
    "openssl": "bin/openssl",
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


def derivation_script(pkg: dict, deb_path: str, dep_paths: list[str]) -> str:
    """Emula la cadena indentada ''...'' de default.nix (indentación 10)."""
    rv = pkg.get("recipe_version", 1)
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
        # Paquetes cuyo ejecutable principal no está en bin/ (p.ej. vim lo
        # mueve a libexec/vim/vim y depende de alternatives): el flake genera
        # una derivación envoltorio con enlaces reparados para que Nix
        # buildenv no omita enlaces colgantes ni falte bin/<main>.
        if not main_path.startswith("bin/"):
            meta["symlinkRepair"] = True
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
      drvPathByDrvName = builtins.listToAttrs (map (a: {
          name = s1Packages.${a}.name;
          value = s1Packages.${a}.drvPath;
        }) (builtins.attrNames data.packages)) // extDrvPaths;
      mkPkg = p:
        let
          depDrvs = map (d: packages.${d}.drvPath) p.deps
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
          };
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
      libClosureFor = name: builtins.genericClosure {
        startSet = [ { key = name; } ];
        operator = item:
          map (d: { key = d; }) (builtins.filter
            (d: builtins.hasAttr d basePackages)
            (if builtins.hasAttr item.key data.packages
             then data.packages.${item.key}.deps or [ ]
             else [ ]));
      };
      libDrvsFor = name:
        map (item: basePackages.${item.key}.drvPath) (libClosureFor name);
      libDirsFor = name:
        builtins.concatStringsSep ":" (map
          (item: "${basePackages.${item.key}.outPath}/lib")
          (builtins.filter (item: item.key != name) (libClosureFor name)));
      mkRepairWrapperScript = runtime_lib_path: orig: ''
        #!/data/data/com.termux/files/usr/bin/bash
        export LD_LIBRARY_PATH="${runtime_lib_path}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
        exec -a "''${0##*/}" "__TERMUX_REPAIR_OUT__/${orig.meta.mainProgramPath}" "$@"
      '';
      # Artefacto derivado autocontenido (copia real, sin symlinks al paquete
      # base): así el perfil S1 no choca con el paquete original y buildenv no
      # omite enlaces colgantes; se añade bin/<main> y se limpian los colgantes.
      repairScript = ''
        umask 022
        mkdir -p "$out"
        cp -R "$orig/." "$out/"
        chmod -R u+w "$out"
        mkdir -p "$out/bin"
        rm -f "$out/bin/$main_name"
        wrapper_script=''${wrapper_script//__TERMUX_REPAIR_OUT__/$out}
        printf '%s' "$wrapper_script" > "$out/bin/$main_name"
        chmod 0755 "$out/bin/$main_name"
        shopt -s globstar nullglob dotglob
        # Limpia enlaces sin depender del prefijo mutable ni del estado del
        # host: los absolutos se eliminan siempre; los relativos se resuelven
        # con realpath -m y solo se conservan si el destino existe y queda
        # dentro de $out (case "$out"/*). Cualquier destino fuera de $out,
        # incluido $PREFIX, se elimina. Se repite hasta estabilizar para que
        # una cadena hacia un enlace eliminado tampoco quede colgante.
        while :; do
          changed=0
          for link in "$out"/**; do
            [ -L "$link" ] || continue
            if [[ $(readlink -- "$link") = /* ]]; then
              rm -f "$link"
              changed=1
              continue
            fi
            target=$(realpath -m -- "$link")
            case "$target" in
              "$out"/*)
                if [ -e "$target" ]; then
                  continue
                fi
                ;;
            esac
            rm -f "$link"
            changed=1
          done
          [ "$changed" -eq 0 ] && break
        done
      '';
      repairNames = builtins.filter (n:
        basePackages.${n}.meta.symlinkRepair or false)
        (builtins.attrNames basePackages);
      mkRepairWrapper = name: orig:
        let
          runtime_lib_path = libDirsFor name;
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
            main_rel = orig.meta.mainProgramPath;
            main_name = orig.meta.mainProgram;
            wrapper_script = mkRepairWrapperScript runtime_lib_path orig;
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
            mainProgramPath = "bin/" + orig.meta.mainProgram;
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

      appNames = builtins.filter (n:
        builtins.hasAttr n packages
        && builtins.hasAttr "mainProgram" packages.${n}.meta)
        [ "hello" "ripgrep" "vim" "neovim" "python" "git" "fish" "nano"
          "curl" "7zip" "bash" "coreutils" "openssl" ];
      apps = builtins.listToAttrs (map (n: {
        name = n;
        value = {
          type = "app";
          program = "${packages.${n}}/${packages.${n}.meta.mainProgramPath}";
        };
      }) appNames);
    in {
      packages.${system} = packages;
      legacyPackages.${system} = packages;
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


def _reuse_hash_inputs(entries: dict) -> dict[str, str]:
    """Recalcula el ``hash_input`` de cada paquete S1 del flake base a partir
    de su ``drvContent`` (derivación materializada) y de sus deps, sin usar
    el packages.json vivo. Sustituye el path de cada inputDrv por el
    ``hash_input`` de su dependencia, que es exactamente la derivación
    "preserved" con la que s2-package.py deriva los outPath S2."""
    memo: dict[str, str] = {}
    visiting: set[str] = set()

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
        for dep in entry.get("deps") or []:
            dep_entry = entries.get(dep)
            if not isinstance(dep_entry, dict):
                continue
            dep_drv = dep_entry.get("drvPath")
            if not isinstance(dep_drv, str) or not dep_drv:
                continue
            dep_hash = compute(dep)
            content = content.replace(
                f'("{dep_drv}",["out"])', f'("{dep_hash}",["out"])')
            content = content.replace(f'"{dep_drv}"', f'"{dep_hash}"')
        visiting.discard(apt)
        memo[apt] = sha256_hex(content.encode())
        return memo[apt]

    for apt in entries:
        compute(apt)
    return memo


def _generate_reuse(packages_json: Path, arch: str, catalog_tsv: Path | None,
                    out_dir: Path, generated: str | None, autonomy,
                    reuse_flake_tar: Path,
                    s2_packages: Path | None = None) -> dict:
    """Reutiliza el catalog.json de un flake publicado anterior cuando el
    índice APT en vivo ha derivado y no permite reconstruir el .drv exacto.

    No inventa metadatos: solo expone las entradas del flake base cuyo
    outPath coincide con la fila de catalog.tsv, actualiza el meta canónico
    (mainProgramPath/symlinkRepair/autonomy). Si se pasa ``s2_packages``
    (receta S2), las derivaciones S2 se reconstruyen desde la receta usando
    los outPath/drvPath ya publicados del flake base (sin tocar el catálogo
    S1); si no, conserva las del flake base. El flake.nix, termuxpkgs y
    plantillas se generan siempre desde el repo actual.
    """
    system = f"{arch}-android"
    catalog = load_catalog(catalog_tsv) if catalog_tsv else None
    autonomy_entries, autonomy_problems = _coerce_autonomy(autonomy)
    autonomy_ignored: dict[str, str] = dict(autonomy_problems)
    autonomy_counts = {"verified": 0, "static": 0, "unclassified": 0}
    base_cat, base_s2, base_s2_tsv = _load_reuse_flake(reuse_flake_tar)
    old_pkgs = base_cat["packages"]
    candidates: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    used_attrs: dict[str, str] = {}
    for attr, entry in sorted(old_pkgs.items()):
        if not isinstance(entry, dict):
            continue
        apt_name = entry.get("aptName") or attr
        if catalog is not None:
            row = catalog.get(apt_name)
            if row is None:
                skipped[apt_name] = "sin fila en catalog.tsv (no publicado)"
                continue
            if row[1] != entry.get("outPath"):
                skipped[apt_name] = (
                    "catalog.tsv difiere del catálogo base reutilizado "
                    f"({row[1]} != {entry.get('outPath')})")
                continue
        attr_calc = attr_name_for(apt_name)
        if attr_calc != attr:
            attr = attr_calc
        if attr in used_attrs and used_attrs[attr] != apt_name:
            skipped[apt_name] = (
                f"colisión de atributo {attr!r} con {used_attrs[attr]}")
            continue
        used_attrs[attr] = apt_name
        for key in ("name", "outPath", "drvPath", "publishedDrvPath",
                    "drvContent"):
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise SystemExit(
                    f"gen-flake: entrada base incompleta {attr}: falta {key}")
        deps = [str(d) for d in (entry.get("deps") or []) if str(d) != attr]
        candidates[apt_name] = {"attr": attr, "entry": entry, "deps": deps}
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
    exposed: dict[str, dict] = {}
    for apt_name in sorted(candidates):
        c = candidates[apt_name]
        attr = c["attr"]
        entry = c["entry"]
        meta_old = entry.get("meta") if isinstance(entry.get("meta"), dict) else {}
        pkg_like = {
            "pname": entry.get("pname") or apt_name,
            "version": entry.get("version", ""),
            "description": meta_old.get("description", "") or "",
            "homepage": meta_old.get("homepage", "") or "",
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
            "arch": entry.get("arch", arch),
            "system": system,
            "name": entry["name"],
            "outPath": out_path,
            "drvPath": entry["drvPath"],
            "publishedDrvPath": entry["publishedDrvPath"],
            "drvContent": entry["drvContent"],
            "deps": c["deps"],
            "meta": package_meta(pkg_like, system, autonomy=autonomy_value),
        }
    for name in sorted(autonomy_entries):
        if name not in old_pkgs:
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
        s2_drvs: dict[str, dict] = {}
        s2_exposed: dict[str, dict] = {}
        hash_inputs = _reuse_hash_inputs(old_pkgs)
        base_key_for_apt: dict[str, str] = {}
        for base_key, base_entry in old_pkgs.items():
            if isinstance(base_entry, dict):
                base_key_for_apt[
                    base_entry.get("aptName") or base_key] = base_key
        for attr, e in exposed.items():
            apt_name = e["aptName"]
            base_key = base_key_for_apt.get(apt_name, attr)
            if base_key not in hash_inputs:
                raise SystemExit(
                    f"gen-flake: falta hashInput base para {apt_name!r}")
            s2_packages_map[apt_name] = {
                "pname": e["pname"],
                "version": e["version"],
                "arch": e["arch"],
                "description": e["meta"].get("description", "") or "",
                "homepage": e["meta"].get("homepage", "") or "",
                "depends": e.get("deps") or [],
            }
            s2_drvs[apt_name] = {
                "out_path": e["outPath"],
                "drv_path": e["drvPath"],
                "hash_input": hash_inputs[base_key],
            }
            s2_exposed[attr] = {"aptName": apt_name}
        s2_data, s2_report = s2_mod.build_s2_packages(
            packages=s2_packages_map,
            drvs=s2_drvs,
            exposed_s1=s2_exposed,
            recipe=recipe,
            arch=arch,
            system=system,
            scripts_dir=Path(__file__).resolve().parent,
            main_programs=MAIN_PROGRAMS,
        )
    else:
        if base_s2 is not None:
            base_arch = base_s2.get("arch")
            if base_arch not in (None, arch):
                raise SystemExit(
                    f"gen-flake: s2-packages del flake base es {base_arch!r}, "
                    f"se esperaba {arch!r}")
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
    }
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


def generate(packages_json: Path, arch: str, catalog_tsv: Path | None,
             out_dir: Path, generated: str | None,
             autonomy=None, s2_packages: Path | None = None,
             reuse_flake_tar: Path | None = None,
             source_flake: bool = False) -> dict:
    # source_flake (M21): flake de UNA fuente opt-in. Solo se exponen los
    # paquetes del catalog.tsv por fuente; las dependencias hacia
    # termux-main (presentes en el manifiesto combinado pero fuera de ese
    # catálogo) no se exponen como attrs (ya viven en el flake `termux`),
    # pero su .drv reconstruido sí viaja como extDeps para que
    # checkInvariants resuelva los inputDrvs del paquete de la fuente.
    # Sin este modo el comportamiento es idéntico al histórico de main.
    if reuse_flake_tar is not None:
        return _generate_reuse(packages_json, arch, catalog_tsv, out_dir,
                               generated, autonomy, reuse_flake_tar,
                               s2_packages=s2_packages)
    packages = json.loads(packages_json.read_text())
    system = f"{arch}-android"
    drvs = reconstruct(packages, system)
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
    # Tabla global de extDeps (solo source_flake): drvName -> {content, deps}.
    # El flake la materializa recursivamente (toFile exige que los .drv
    # referenciados en el content existan ya).
    ext_table: dict[str, dict] = {}
    for apt_name in sorted(candidates):
        c = candidates[apt_name]
        attr, info, pkg = c["attr"], c["info"], c["pkg"]
        deps = [attr_name_for(d) for d in pkg.get("depends", []) if d != apt_name]
        if source_flake:
            # mkPkg mapea deps contra packages.<attr>: en un flake por
            # fuente solo pueden figurar attrs de esta fuente. Las deps
            # de main viajan como extDeps (abajo), no como attrs.
            _attr_set = {c["attr"] for c in candidates.values()}
            deps = [d for d in deps if d in _attr_set]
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
    }
    if source_flake and ext_table:
        catalog_data["extDeps"] = ext_table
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
    ap.add_argument("--source-flake", action="store_true",
                    help="flake de una fuente opt-in M21: deps de main como extDeps (sin attr), sin cambiar main")
    args = ap.parse_args()

    autonomy = None
    if args.autonomy_json is not None:
        autonomy = load_autonomy_file(args.autonomy_json)
    report = generate(args.packages_json, args.arch, args.catalog_tsv,
                      args.out_dir, args.generated, autonomy=autonomy,
                      s2_packages=args.s2_packages,
                      reuse_flake_tar=args.reuse_flake_tar,
                      source_flake=args.source_flake)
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
