#!/usr/bin/env python3
"""Generador de derivaciones S2 reproducibles (Python puro, sin Nix).

A partir de ``packages.json`` (o del catálogo ya convertido) y de la receta
declarativa versionada ``s2/packages.json`` construye, para cada paquete S2:

- una derivación Nix input-addressed cuyo builder copia el store path origen
  (fachada S1) y aplica la adaptación determinista con ``scripts/s2-build.py``;
- ``inputDrvs`` con el paquete origen, las dependencias del cierre declaradas
  y las herramientas de catálogo (``tools``), e ``inputSrcs`` con los scripts
  versionados (``s2-build.py``, ``s2-adapt.py``, ``classify-autonomy.py``) y
  los pins de herramientas host fijadas (``hostTools``, p.ej. patchelf 0.19.3
  con sha256 de fuente y ruta exacta), de modo que todas las referencias
  queden en el grafo Nix;
- el ``outPath`` esperado y el contenido ATerm del ``.drv``, calculados con
  las mismas reglas de Nix 2.36 que ``scripts/gen-flake.py``.

La derivación se materializa en el flake como fachada perezosa (``drvPath``
con ``builtins.toFile``), igual que las salidas S1 del catálogo, pero su
builder es real y ejecutable en un runner Linux con el prefijo Termux falso:
sustituye el cierre S1 desde la cache firmada y nunca compila paquetes Termux.

Autonomía (fail-closed): ``meta.autonomy`` vale ``verified-s2`` solo si la
receta tiene ``verified: true``, ``evidence`` o ``run`` no vacío, ``review``
no vacío, la clase esperada del output adaptado es ``autonomous`` (y la
arquitectura está en ``verifiedArches`` si se declara) y el ``binding`` de
evidencia coincide con el artefacto exacto (outPath, NarHash, arch, versión,
hashes de receta/transform/scripts e identidad de herramientas host). Sin
esto queda ``static:<clase>`` si la receta declara una clase estática válida
o ``unclassified`` si no; nunca se deduce ``verified-s2`` de una receta sin
evidencia P1 ligada al artefacto.

Uso CLI:
    s2-package.py --packages-json packages.json --recipe s2/packages.json \
        --arch x86_64 [--out FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shlex
import sys
from pathlib import Path

PREFIX = "/data/data/com.termux/files/usr"
STORE_DIR = PREFIX + "/nix/store"
NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"
SUPPORTED_ARCHES = ("x86_64", "aarch64")
RECIPE_SCHEMA = 1
BUILDER_ID = "s2-package-v1"

AUTONOMY_CLASSES = (
    "autonomous",
    "path-adaptable",
    "wrapper",
    "rebuild-required",
    "special",
)
AUTONOMY_DEFAULT = "unclassified"
# Solo un output adaptado demostrablemente autónomo puede prometer
# verified-s2; el resto degrada a static:<clase> o unclassified.
VERIFIABLE_S2_CLASSES = ("autonomous",)

S2_SCRIPTS = ("s2-build.py", "s2-adapt.py", "classify-autonomy.py")
# Candidato privado S2 v2 (Workstream F): el adaptador público v1 y su SHA en
# s2/packages.json permanecen intactos. Este modo solo se usa con
# --candidate-adapter-v2 / candidate_v2=True en flujos privados de Actions.
CANDIDATE_V2_ADAPTER_SCRIPT = "s2-adapt-v2.py"
CANDIDATE_V2_ADAPTER_VERSION = 2
CANDIDATE_V2_ADAPTER_SHA256 = (
    "13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8")
CANDIDATE_V2_SCRIPTS = ("s2-build.py", "s2-adapt-v2.py",
                        "classify-autonomy.py")
HOST_TOOL_KEYS = ("version", "artifactUrl", "artifactSha256", "binarySha256",
                  "path")
BINDING_TOOL_KEYS = HOST_TOOL_KEYS
BINDING_REQUIRED_FIELDS = (
    "outPath", "arch", "version", "recipeHash", "transformHash", "scripts",
    "tools",
)
BINDING_KEYS = ("narHash",) + BINDING_REQUIRED_FIELDS

DEFAULT_MAIN_PROGRAMS = {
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
    s = f"{typ}:{hash_str}:{store_dir}:{name}".encode()
    digest = compress_hash(hashlib.sha256(s).digest())
    return f"{store_dir}/{nix32_encode(digest)}-{name}"


def make_output_path(hash_hex: str, name: str,
                     store_dir: str = STORE_DIR) -> str:
    return make_store_path("output:out", "sha256:" + hash_hex, name, store_dir)


def text_store_path(name: str, content: str,
                    store_dir: str = STORE_DIR) -> str:
    """Ruta de ``builtins.toFile name content`` (texto sin referencias)."""
    digest = sha256_hex(content.encode("utf-8"))
    return make_store_path("text", "sha256:" + digest, name, store_dir)


def safe_version(version: str) -> str:
    return version.replace(":", "_").replace("~", "_")


def sanitize_attr(name: str) -> str:
    return name.replace(".", "_")


def aterm_string(s: str) -> str:
    out = s.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{out}"'


def aterm_unquoted(s: str) -> str:
    return f'"{s}"'


def aterm_list(items: list[str]) -> str:
    return "[" + ",".join(items) + "]"


def aterm_drv(*, drv_name: str, system: str, out_path: str, out_env: str,
              input_drvs: list[tuple[str, list[str]]],
              input_srcs: list[str], args: list[str]) -> str:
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


# ---------------------------------------------------------------------------
# Receta declarativa
# ---------------------------------------------------------------------------

def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"s2-package: receta: {field} debe ser texto no vacío")
    return value.strip()


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _validate_host_tool_def(name, raw) -> dict:
    if not isinstance(name, str) or not name or "/" in name:
        raise SystemExit(
            f"s2-package: receta: hostTools con nombre inválido: {name!r}")
    if not isinstance(raw, dict):
        raise SystemExit(
            f"s2-package: receta: hostTools.{name} debe ser un objeto")
    unknown = sorted(set(raw) - set(HOST_TOOL_KEYS))
    if unknown:
        raise SystemExit(
            f"s2-package: receta: hostTools.{name} con claves desconocidas: "
            f"{unknown}")
    version = _require_str(raw.get("version"), f"hostTools.{name}.version")
    artifact_url = _require_str(raw.get("artifactUrl"),
                                f"hostTools.{name}.artifactUrl")
    if not artifact_url.startswith("https://"):
        raise SystemExit(
            f"s2-package: receta: hostTools.{name}.artifactUrl debe ser https://")
    for field in ("artifactSha256", "binarySha256"):
        value = _require_str(raw.get(field), f"hostTools.{name}.{field}")
        if len(value) != 64 or any(
                c not in "0123456789abcdef" for c in value):
            raise SystemExit(
                f"s2-package: receta: hostTools.{name}.{field} debe ser "
                "sha256 hex de 64 minúsculas")
    path = _require_str(raw.get("path"), f"hostTools.{name}.path")
    if not path.startswith("/"):
        raise SystemExit(
            f"s2-package: receta: hostTools.{name}.path debe ser absoluto")
    return {
        "version": version,
        "artifactUrl": artifact_url,
        "artifactSha256": raw["artifactSha256"],
        "binarySha256": raw["binarySha256"],
        "path": path,
    }


def _validate_host_tools(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SystemExit("s2-package: receta: hostTools debe ser un objeto")
    return {
        name: _validate_host_tool_def(name, raw[name])
        for name in sorted(raw)
    }


def _validate_nar_hash(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(
            f"s2-package: receta: {field} debe ser un NarHash no vacío")
    value = value.strip()
    ok_prefix = value.startswith("sha256:") or value.startswith("sha256-")
    if not ok_prefix or len(value) < 20:
        raise SystemExit(
            f"s2-package: receta: {field} debe ser sha256:<nix32> o sha256-<sri>")
    return value


def _validate_binding(raw, key: str) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SystemExit(
            f"s2-package: receta: {key}.binding debe ser un objeto")
    unknown = sorted(set(raw) - set(BINDING_KEYS))
    if unknown:
        raise SystemExit(
            f"s2-package: receta: {key}.binding con claves desconocidas: "
            f"{unknown}")
    out: dict = {}
    if "outPath" in raw:
        value = _require_str(raw["outPath"], f"{key}.binding.outPath")
        if not value.startswith("/"):
            raise SystemExit(
                f"s2-package: receta: {key}.binding.outPath debe ser absoluto")
        out["outPath"] = value
    if "narHash" in raw:
        out["narHash"] = _validate_nar_hash(raw["narHash"],
                                            f"{key}.binding.narHash")
    if "arch" in raw:
        value = raw["arch"]
        if value not in SUPPORTED_ARCHES:
            raise SystemExit(
                f"s2-package: receta: {key}.binding.arch inválida: {value!r}")
        out["arch"] = value
    if "version" in raw:
        out["version"] = _require_str(raw["version"],
                                      f"{key}.binding.version")
    for field in ("recipeHash", "transformHash"):
        if field in raw:
            value = _require_str(raw[field], f"{key}.binding.{field}")
            if len(value) != 64 or any(
                    c not in "0123456789abcdef" for c in value):
                raise SystemExit(
                    f"s2-package: receta: {key}.binding.{field} debe ser "
                    "sha256 hex de 64 minúsculas")
            out[field] = value
    if "scripts" in raw:
        scripts = raw["scripts"]
        if not isinstance(scripts, dict) or any(
                not isinstance(k, str) or not k or not isinstance(v, str)
                or len(v) != 64
                or any(c not in "0123456789abcdef" for c in v)
                for k, v in scripts.items()):
            raise SystemExit(
                f"s2-package: receta: {key}.binding.scripts debe ser objeto "
                "nombre->sha256 hex")
        out["scripts"] = dict(scripts)
    if "tools" in raw:
        tools = raw["tools"]
        if not isinstance(tools, dict):
            raise SystemExit(
                f"s2-package: receta: {key}.binding.tools debe ser un objeto")
        clean_tools: dict = {}
        for name in sorted(tools):
            info = tools[name]
            if not isinstance(info, dict):
                raise SystemExit(
                    f"s2-package: receta: {key}.binding.tools.{name} debe ser "
                    "un objeto")
            unknown_tool = sorted(set(info) - set(BINDING_TOOL_KEYS))
            if unknown_tool:
                raise SystemExit(
                    f"s2-package: receta: {key}.binding.tools.{name} con "
                    f"claves desconocidas: {unknown_tool}")
            clean_tools[name] = {
                field: _require_str(info.get(field),
                                    f"{key}.binding.tools.{name}.{field}")
                for field in BINDING_TOOL_KEYS
            }
        out["tools"] = clean_tools
    return out


def _validate_bindings(raw, key: str) -> dict:
    if not isinstance(raw, dict) or not raw:
        raise SystemExit(
            f"s2-package: receta: {key}.bindings debe ser un objeto no vacío")
    out: dict = {}
    for arch, binding in raw.items():
        if arch not in SUPPORTED_ARCHES:
            raise SystemExit(
                f"s2-package: receta: {key}.bindings con arch inválida: {arch!r}")
        if not isinstance(binding, dict) or not binding:
            raise SystemExit(
                f"s2-package: receta: {key}.bindings.{arch} debe ser un objeto no vacío")
        parsed = _validate_binding(binding, f"{key}.bindings.{arch}")
        if parsed.get("arch") != arch:
            raise SystemExit(
                f"s2-package: receta: {key}.bindings.{arch}.arch debe ser {arch!r}")
        out[arch] = parsed
    return out


def _validate_pairs(values, field: str, *, absolute_new: bool) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise SystemExit(f"s2-package: receta: {field} debe ser lista")
    out: list[str] = []
    for item in values:
        if not isinstance(item, str) or "=" not in item:
            raise SystemExit(
                f"s2-package: receta: {field} espera OLD=NEW, recibido {item!r}")
        old, new = item.split("=", 1)
        if not old or not new:
            raise SystemExit(f"s2-package: receta: {field} con OLD o NEW vacío")
        if absolute_new and not (new.startswith("/") or new.startswith("@OUT@")):
            raise SystemExit(
                f"s2-package: receta: {field} NEW debe ser absoluto o @OUT@: {item!r}")
        out.append(item)
    return out


def _validate_transform(raw) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SystemExit("s2-package: receta: transform debe ser objeto")
    allowed = {"prefix", "rpathMode", "maps", "interpreters", "textMaps",
               "wraps", "shebangMax"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise SystemExit(
            f"s2-package: receta: transform con claves desconocidas: {unknown}")
    prefix = raw.get("prefix", PREFIX)
    if not isinstance(prefix, str) or not prefix.startswith("/"):
        raise SystemExit("s2-package: receta: transform.prefix debe ser absoluto")
    rpath_mode = raw.get("rpathMode", "auto")
    if rpath_mode not in ("auto", "origin", "closure"):
        raise SystemExit(
            "s2-package: receta: transform.rpathMode inválido: "
            f"{rpath_mode!r}")
    maps = _validate_pairs(raw.get("maps"), "transform.maps", absolute_new=True)
    text_maps = _validate_pairs(raw.get("textMaps"), "transform.textMaps",
                                absolute_new=False)
    raw_interps = raw.get("interpreters", {})
    if not isinstance(raw_interps, dict):
        raise SystemExit(
            "s2-package: receta: transform.interpreters debe ser objeto")
    interpreters: dict[str, str] = {}
    for name, value in sorted(raw_interps.items()):
        if not isinstance(name, str) or not name or "/" in name:
            raise SystemExit(
                f"s2-package: receta: intérprete inválido: {name!r}")
        if not isinstance(value, str) or not value:
            raise SystemExit(
                f"s2-package: receta: intérprete {name} sin ruta")
        if not (value.startswith("/") or value.startswith("@OUT@")):
            raise SystemExit(
                f"s2-package: receta: intérprete {name} debe ser ruta absoluta")
        interpreters[name] = value
    wraps = raw.get("wraps", [])
    if not isinstance(wraps, list):
        raise SystemExit("s2-package: receta: transform.wraps debe ser lista")
    clean_wraps: list[str] = []
    for rel in wraps:
        if not isinstance(rel, str) or not rel or rel.startswith("/") \
                or ".." in rel.split("/"):
            raise SystemExit(
                f"s2-package: receta: transform.wraps inválido: {rel!r}")
        clean_wraps.append(rel)
    shebang_max = raw.get("shebangMax", 255)
    if not isinstance(shebang_max, int) or isinstance(shebang_max, bool) \
            or not (32 <= shebang_max <= 4096):
        raise SystemExit(
            "s2-package: receta: transform.shebangMax debe ser entero 32..4096")
    return {
        "prefix": prefix,
        "rpathMode": rpath_mode,
        "maps": maps,
        "interpreters": interpreters,
        "textMaps": text_maps,
        "wraps": clean_wraps,
        "shebangMax": shebang_max,
    }


def validate_recipe(doc) -> dict:
    if not isinstance(doc, dict):
        raise SystemExit("s2-package: la receta debe ser un objeto JSON")
    if doc.get("schema") != RECIPE_SCHEMA:
        raise SystemExit(
            f"s2-package: receta: schema soportado {RECIPE_SCHEMA}, "
            f"recibido {doc.get('schema')!r}")
    raw_packages = doc.get("packages")
    if not isinstance(raw_packages, dict):
        raise SystemExit("s2-package: receta: 'packages' debe ser un objeto")
    host_tools = _validate_host_tools(doc.get("hostTools"))
    packages: dict[str, dict] = {}
    seen_attrs: dict[str, str] = {}
    for key in sorted(raw_packages):
        raw = raw_packages[key]
        if not isinstance(raw, dict):
            raise SystemExit(
                f"s2-package: receta: paquete {key!r} debe ser un objeto")
        origin = _require_str(raw.get("origin", key), f"{key}.origin")
        attr = _require_str(raw.get("attr", "s2-" + origin), f"{key}.attr")
        if any(c in attr for c in "./ \t\n"):
            raise SystemExit(
                f"s2-package: receta: attr inválido para {key!r}: {attr!r}")
        if attr in seen_attrs:
            raise SystemExit(
                f"s2-package: receta: attr duplicado {attr!r} "
                f"({seen_attrs[attr]!r} y {key!r})")
        seen_attrs[attr] = key
        closure_deps = raw.get("closureDeps", [])
        tools = raw.get("tools", [])
        pkg_host_tools = raw.get("hostTools", [])
        for field, values in (("closureDeps", closure_deps), ("tools", tools),
                              ("hostTools", pkg_host_tools)):
            if not isinstance(values, list) or any(
                    not isinstance(v, str) or not v or "/" in v for v in values):
                raise SystemExit(
                    f"s2-package: receta: {key}.{field} debe ser lista de nombres")
        closure_deps = list(dict.fromkeys(closure_deps))
        tools = list(dict.fromkeys(tools))
        if "patchelf" in tools:
            raise SystemExit(
                f"s2-package: receta: {key}.tools no debe declarar el "
                "patchelf del catálogo (no se ejecuta); usar hostTools con "
                "el binario fijado por sha256")
        pkg_host_tools = list(dict.fromkeys(pkg_host_tools))
        for name in pkg_host_tools:
            if name not in host_tools:
                raise SystemExit(
                    f"s2-package: receta: {key}.hostTools referencia {name!r} "
                    "no definido en hostTools")
        transform = _validate_transform(raw.get("transform"))
        if transform["rpathMode"] == "closure" and not closure_deps:
            raise SystemExit(
                f"s2-package: receta: {key} usa rpathMode closure sin closureDeps")
        origin_class = raw.get("originClass", "")
        if origin_class and origin_class not in AUTONOMY_CLASSES:
            raise SystemExit(
                f"s2-package: receta: {key}.originClass inválida: {origin_class!r}")
        cls = raw.get("class", "")
        if cls is None:
            cls = ""
        if not isinstance(cls, str):
            raise SystemExit(f"s2-package: receta: {key}.class debe ser texto")
        verified = raw.get("verified", False)
        if not isinstance(verified, bool):
            raise SystemExit(
                f"s2-package: receta: {key}.verified debe ser booleano")
        evidence = raw.get("evidence", "")
        run = raw.get("run", "")
        review = raw.get("review", "")
        pending = raw.get("pending", "")
        for field, value in (("evidence", evidence), ("run", run),
                             ("review", review), ("pending", pending)):
            if not isinstance(value, str):
                raise SystemExit(
                    f"s2-package: receta: {key}.{field} debe ser texto")
        verified_arches = raw.get("verifiedArches")
        if verified_arches is not None:
            if not isinstance(verified_arches, list) or any(
                    a not in SUPPORTED_ARCHES for a in verified_arches):
                raise SystemExit(
                    f"s2-package: receta: {key}.verifiedArches inválido: "
                    f"{verified_arches!r}")
            verified_arches = list(dict.fromkeys(verified_arches))
        has_binding = "binding" in raw
        has_bindings = "bindings" in raw
        if has_binding and has_bindings:
            raise SystemExit(
                f"s2-package: receta: {key} no puede declarar binding y bindings a la vez")
        if has_bindings:
            if raw["bindings"] is None:
                raise SystemExit(
                    f"s2-package: receta: {key}.bindings debe ser un objeto")
            bindings = _validate_bindings(raw["bindings"], key)
            binding = None
        else:
            if has_binding and raw["binding"] is None:
                raise SystemExit(
                    f"s2-package: receta: {key}.binding debe ser un objeto")
            binding = _validate_binding(raw.get("binding"), key)
            bindings = None
        packages[key] = {
            "key": key,
            "origin": origin,
            "attr": attr,
            "closureDeps": closure_deps,
            "tools": tools,
            "hostTools": pkg_host_tools,
            "transform": transform,
            "originClass": origin_class,
            "class": cls,
            "verified": verified,
            "evidence": evidence,
            "run": run,
            "review": review,
            "pending": pending,
            "verifiedArches": verified_arches,
        }
        if has_bindings:
            packages[key]["bindings"] = bindings
        else:
            packages[key]["binding"] = binding
    return {"schema": RECIPE_SCHEMA, "hostTools": host_tools,
            "packages": packages}


def load_recipe(path: Path) -> dict:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"s2-package: no se pudo leer la receta {path}: {exc}")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"s2-package: receta JSON inválida ({path}): {exc}")
    return validate_recipe(doc)


# ---------------------------------------------------------------------------
# Autonomía fail-closed
# ---------------------------------------------------------------------------

def _normalize_class(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    if name.startswith("static:"):
        name = name[len("static:"):]
    return name if name in AUTONOMY_CLASSES else None


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _binding_mismatches(binding, artifact: dict | None,
                        actual_nar_hash: str | None) -> list[str]:
    if not isinstance(binding, dict) or not binding:
        return ["verified=true sin binding de artefacto"]
    if not isinstance(artifact, dict):
        return ["verified=true sin artefacto calculado para validar binding"]
    reasons: list[str] = []
    for field in BINDING_REQUIRED_FIELDS:
        if field not in binding:
            reasons.append(f"binding sin {field}")
        elif binding[field] != artifact.get(field):
            reasons.append(f"binding.{field} no coincide con el artefacto")
    nar_hash = binding.get("narHash")
    if not _nonempty_str(nar_hash):
        reasons.append("binding sin narHash")
    elif not (nar_hash.startswith("sha256:")
              or nar_hash.startswith("sha256-")):
        reasons.append("binding.narHash con formato inválido")
    elif actual_nar_hash is not None and nar_hash != actual_nar_hash:
        reasons.append("binding.narHash no coincide con el NarHash real")
    return reasons


def resolve_s2_autonomy(spec: dict, arch: str,
                        artifact: dict | None = None,
                        actual_nar_hash: str | None = None
                        ) -> tuple[str, str | None]:
    """Devuelve (meta.autonomy, motivo de degradación o None).

    Para ``verified-s2`` la evidencia debe estar ligada al artefacto exacto:
    ``binding`` con outPath, NarHash, arch, versión, hashes de receta,
    transform y scripts, e identidad de herramientas. Cualquier cambio en esos
    campos degrada a ``static:<clase>`` o ``unclassified``.
    """
    cls = _normalize_class(spec.get("class", ""))
    if not spec.get("verified"):
        if cls is None:
            return AUTONOMY_DEFAULT, None
        return f"static:{cls}", None
    if cls is None:
        return AUTONOMY_DEFAULT, (
            "verified=true sin clase estática válida; se usa unclassified")
    if cls not in VERIFIABLE_S2_CLASSES:
        return f"static:{cls}", (
            f"clase {cls} no verificable para verified-s2; se usa static:{cls}")
    arches = spec.get("verifiedArches")
    if arches is not None and arch not in arches:
        return f"static:{cls}", (
            f"arch {arch} no incluida en verifiedArches; se usa static:{cls}")
    if not (_nonempty_str(spec.get("evidence"))
            or _nonempty_str(spec.get("run"))):
        return f"static:{cls}", (
            "verified=true sin evidence/run; se usa static:" + cls)
    if not _nonempty_str(spec.get("review")):
        return f"static:{cls}", (
            "verified=true sin review; se usa static:" + cls)
    if "bindings" in spec:
        selected = (spec.get("bindings") or {}).get(arch)
    else:
        selected = spec.get("binding")
    mismatches = _binding_mismatches(selected, artifact, actual_nar_hash)
    if mismatches:
        return f"static:{cls}", (
            "verified-s2 invalidado por binding: " + "; ".join(mismatches[:4]))
    return "verified-s2", None


# ---------------------------------------------------------------------------
# Construcción de la derivación y datos para el flake
# ---------------------------------------------------------------------------

def _read_script(scripts_dir: Path, name: str) -> dict:
    path = Path(scripts_dir) / name
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"s2-package: falta el script versionado {path}: {exc}")
    return {
        "name": name,
        "sha256": sha256_hex(content.encode("utf-8")),
        "storePath": text_store_path(name, content),
        "content": content,
    }


def _check_candidate_v2_adapter(script: dict) -> None:
    """Fija el adaptador v2 privado por sha256 y versión declarada.

    Fail-closed: si ``s2-adapt-v2.py`` cambia sin actualizar el pin de
    candidato (o si no declara ADAPTER_VERSION = 2), no se genera el candidato.
    El adaptador v1 público no se lee ni se modifica en este modo.
    """
    if script.get("sha256") != CANDIDATE_V2_ADAPTER_SHA256:
        raise SystemExit(
            "s2-package: s2-adapt-v2.py sha256 "
            f"{script.get('sha256')} != {CANDIDATE_V2_ADAPTER_SHA256}")
    content = script.get("content", "")
    expected = f"ADAPTER_VERSION = {CANDIDATE_V2_ADAPTER_VERSION}"
    if expected not in content.splitlines():
        raise SystemExit(
            f"s2-package: s2-adapt-v2.py no declara {expected!r}")


def _builder_command(*, build_py: str, adapt_py: str, classify_py: str,
                     origin_out: str, prefix: str, attr: str, origin_apt: str,
                     builder_id: str, transform: dict, closure_libs: list[str],
                     use_patchelf: bool, host_tools: dict,
                     host_tool_store_paths: dict) -> str:
    parts = [
        "exec python3", shlex.quote(build_py),
        "--origin", shlex.quote(origin_out),
        "--out", '"$out"',
        "--prefix", shlex.quote(prefix),
        "--adapt-script", shlex.quote(adapt_py),
        "--classify-script", shlex.quote(classify_py),
        "--recipe-attr", shlex.quote(attr),
        "--recipe-origin", shlex.quote(origin_apt),
        "--builder-id", shlex.quote(builder_id),
        "--rpath-mode", shlex.quote(transform["rpathMode"]),
        "--shebang-max", str(transform["shebangMax"]),
    ]
    if use_patchelf:
        if "patchelf" not in host_tools:
            raise SystemExit(
                "s2-package: use_patchelf sin hostTools.patchelf fijado")
        pin = host_tools["patchelf"]
        parts += [
            "--patchelf", shlex.quote(pin["path"]),
            "--patchelf-version", shlex.quote(pin["version"]),
            "--patchelf-artifact-sha256", shlex.quote(pin["artifactSha256"]),
            "--patchelf-binary-sha256", shlex.quote(pin["binarySha256"]),
        ]
    for name in sorted(host_tools):
        pin_path = host_tool_store_paths.get(name)
        if not pin_path:
            raise SystemExit(
                f"s2-package: falta store path del pin de hostTool {name!r}")
        parts += ["--host-tool-pin", shlex.quote(pin_path)]
    for lib in closure_libs:
        parts += ["--closure-lib", shlex.quote(lib)]
    for entry in transform["maps"]:
        parts += ["--map", shlex.quote(entry)]
    for name, value in sorted(transform["interpreters"].items()):
        parts += ["--interpreter", shlex.quote(f"{name}={value}")]
    for entry in transform["textMaps"]:
        parts += ["--text-map", shlex.quote(entry)]
    for rel in transform["wraps"]:
        parts += ["--wrap", shlex.quote(rel)]
    return "set -euo pipefail\n" + " ".join(parts) + "\n"


def build_s2_packages(*, packages: dict, drvs: dict, exposed_s1: dict,
                      recipe: dict, arch: str, system: str,
                      scripts_dir: Path,
                      main_programs: dict | None = None,
                      candidate_v2: bool = False) -> tuple[dict, dict]:
    """Construye los datos S2 que consume el flake y el informe.

    ``candidate_v2`` es opt-in y solo para cualificación privada: usa
    ``s2-adapt-v2.py`` (pin sha256/versión) en lugar del adaptador v1 y marca
    la salida como candidata no publicada. El valor por defecto conserva
    exactamente la v1 pública.
    """
    script_names = CANDIDATE_V2_SCRIPTS if candidate_v2 else S2_SCRIPTS
    adapt_script_name = (CANDIDATE_V2_ADAPTER_SCRIPT
                         if candidate_v2 else "s2-adapt.py")
    data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "scripts": {},
        "hostTools": {},
        "packages": {},
    }
    if candidate_v2:
        data.update({
            "adapterVersion": CANDIDATE_V2_ADAPTER_VERSION,
            "candidateOnly": True,
            "privateOnly": True,
            "published": False,
        })
    report = {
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
    main_programs = main_programs or DEFAULT_MAIN_PROGRAMS
    scripts: dict[str, dict] = {}
    host_tools_data: dict[str, dict] = {}
    recipe_host_tools = recipe.get("hostTools", {})

    def script(name: str) -> dict:
        if name not in scripts:
            scripts[name] = _read_script(scripts_dir, name)
        return scripts[name]

    if candidate_v2:
        _check_candidate_v2_adapter(script(CANDIDATE_V2_ADAPTER_SCRIPT))

    def host_tool(name: str) -> dict | None:
        if name in host_tools_data:
            return host_tools_data[name]
        info = recipe_host_tools.get(name)
        if info is None:
            return None
        file_name = f"host-tool-{name}.pin"
        content = "\n".join([
            "schema=1",
            f"name={name}",
            f"version={info['version']}",
            f"artifactUrl={info['artifactUrl']}",
            f"artifactSha256={info['artifactSha256']}",
            f"binarySha256={info['binarySha256']}",
            f"path={info['path']}",
        ]) + "\n"
        entry = {
            "name": name,
            "file": file_name,
            "content": content,
            "sha256": sha256_hex(content.encode("utf-8")),
            "storePath": text_store_path(file_name, content),
            **{field: info[field] for field in HOST_TOOL_KEYS},
        }
        host_tools_data[name] = entry
        return entry

    for key in sorted(recipe["packages"]):
        spec = recipe["packages"][key]
        attr = spec["attr"]
        origin_apt = spec["origin"]
        if attr in exposed_s1:
            report["skipped"] += 1
            report["skippedDetail"][key] = (
                f"colisión de atributo S2 {attr!r} con un paquete S1")
            continue
        if origin_apt not in packages:
            report["skipped"] += 1
            report["skippedDetail"][key] = (
                f"origen {origin_apt!r} ausente de packages.json")
            continue
        origin_attr = sanitize_attr(origin_apt)
        if origin_attr not in exposed_s1 or \
                exposed_s1[origin_attr].get("aptName") != origin_apt:
            report["skipped"] += 1
            report["skippedDetail"][key] = (
                f"origen {origin_apt!r} no expuesto por el flake S1")
            continue

        input_apts = [origin_apt]
        problems: list[str] = []
        for role, names in (("closureDep", spec["closureDeps"]),
                            ("tool", spec["tools"])):
            for name in names:
                if name not in packages:
                    problems.append(f"{role} {name!r} ausente de packages.json")
                    continue
                s1_attr = sanitize_attr(name)
                if s1_attr not in exposed_s1 or \
                        exposed_s1[s1_attr].get("aptName") != name:
                    problems.append(f"{role} {name!r} no expuesto por el flake S1")
                    continue
                input_apts.append(name)
        if problems:
            report["skipped"] += 1
            report["skippedDetail"][key] = "; ".join(sorted(problems))
            continue

        origin_pkg = packages[origin_apt]
        origin_out = drvs[origin_apt]["out_path"]
        transform = spec["transform"]
        closure_libs = [
            drvs[dep]["out_path"] + "/lib" for dep in spec["closureDeps"]
        ]
        pkg_host_tools = list(spec.get("hostTools", []))
        host_tool_entries: dict[str, dict] = {}
        for name in pkg_host_tools:
            entry = host_tool(name)
            if entry is None:
                problems.append(
                    f"hostTool {name!r} ausente de hostTools de la receta")
            else:
                host_tool_entries[name] = entry
        if problems:
            report["skipped"] += 1
            report["skippedDetail"][key] = "; ".join(sorted(problems))
            continue
        host_tool_defs = {
            name: {field: host_tool_entries[name][field]
                   for field in HOST_TOOL_KEYS}
            for name in sorted(pkg_host_tools)
        }
        host_tool_store_paths = {
            name: host_tool_entries[name]["storePath"]
            for name in sorted(pkg_host_tools)
        }
        use_patchelf = "patchelf" in pkg_host_tools
        build_script = _builder_command(
            build_py=script("s2-build.py")["storePath"],
            adapt_py=script(adapt_script_name)["storePath"],
            classify_py=script("classify-autonomy.py")["storePath"],
            origin_out=origin_out,
            prefix=transform["prefix"],
            attr=attr,
            origin_apt=origin_apt,
            builder_id=BUILDER_ID,
            transform=transform,
            closure_libs=closure_libs,
            use_patchelf=use_patchelf,
            host_tools=host_tool_defs,
            host_tool_store_paths=host_tool_store_paths,
        )
        args = ["-c", build_script]
        input_src_paths = sorted(
            {script(name)["storePath"] for name in script_names}
            | set(host_tool_store_paths.values()))

        input_apts = list(dict.fromkeys(input_apts))
        input_infos = [(apt, drvs[apt]) for apt in input_apts]
        masked_inputs = sorted(
            (info["hash_input"], ["out"]) for _apt, info in input_infos)
        facade_inputs = sorted(
            (info["drv_path"], ["out"]) for _apt, info in input_infos)

        drv_name = (
            f"termux-s2-{origin_pkg['pname']}-"
            f"{safe_version(origin_pkg['version'])}-{origin_pkg['arch']}")
        masked = aterm_drv(
            drv_name=drv_name, system=system, out_path="", out_env="",
            input_drvs=masked_inputs, input_srcs=input_src_paths, args=args)
        drv_hash = sha256_hex(masked.encode())
        out_path = make_output_path(drv_hash, drv_name)
        preserved = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked_inputs,
            input_srcs=input_src_paths, args=args)
        hash_input = sha256_hex(preserved.encode())
        full = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=facade_inputs,
            input_srcs=input_src_paths, args=args)
        facade_drv_path = make_store_path(
            "text", "sha256:" + sha256_hex(full.encode()), drv_name + ".drv")

        scripts_hashes = {
            name: script(name)["sha256"] for name in script_names
        }
        transform_hash = sha256_hex(_canonical_json(transform).encode())
        recipe_core = {
            "schema": RECIPE_SCHEMA,
            "key": key,
            "attr": attr,
            "origin": origin_apt,
            "closureDeps": list(spec["closureDeps"]),
            "tools": list(spec["tools"]),
            "hostTools": host_tool_defs,
            "transform": transform,
        }
        recipe_hash = sha256_hex(_canonical_json(recipe_core).encode())
        artifact = {
            "outPath": out_path,
            "arch": arch,
            "version": origin_pkg["version"],
            "recipeHash": recipe_hash,
            "transformHash": transform_hash,
            "scripts": scripts_hashes,
            "tools": host_tool_defs,
        }
        autonomy_value, autonomy_note = resolve_s2_autonomy(
            spec, arch, artifact=artifact)
        if autonomy_note:
            report["autonomy"]["ignored"][attr] = autonomy_note
        if autonomy_value == "verified-s2":
            report["autonomy"]["verified"] += 1
        elif autonomy_value.startswith("static:"):
            report["autonomy"]["static"] += 1
        else:
            report["autonomy"]["unclassified"] += 1

        meta = {
            "pname": origin_pkg["pname"],
            "version": origin_pkg["version"],
            "description": origin_pkg.get("description", "") or "",
            "homepage": origin_pkg.get("homepage", "") or "",
            "platforms": [system],
            "autonomy": autonomy_value,
            "s2": True,
            "s2Origin": origin_apt,
            "s2Recipe": key,
        }
        if candidate_v2:
            meta["s2AdapterVersion"] = CANDIDATE_V2_ADAPTER_VERSION
            meta["s2CandidateOnly"] = True
        main = main_programs.get(origin_pkg["pname"])
        if main:
            meta["mainProgram"] = main
        if autonomy_value == "verified-s2":
            meta["s2Run"] = spec.get("run", "") or spec.get("evidence", "")
            meta["s2Evidence"] = spec.get("evidence", "") or spec.get("run", "")
            meta["s2Review"] = spec.get("review", "")

        expected_class = _normalize_class(spec.get("class", "")) or ""
        selected_binding = ((spec.get("bindings") or {}).get(arch)
                            if "bindings" in spec else spec.get("binding"))
        if not isinstance(selected_binding, dict) \
                or selected_binding.get("arch") != arch:
            selected_binding = {}
        data["packages"][attr] = {
            "attr": attr,
            "recipe": key,
            "origin": origin_apt,
            "aptName": origin_apt,
            "pname": origin_pkg["pname"],
            "version": origin_pkg["version"],
            "arch": origin_pkg["arch"],
            "system": system,
            "name": drv_name,
            "outPath": out_path,
            "drvPath": facade_drv_path,
            "drvContent": full,
            "hashInput": hash_input,
            "inputDrvAttrs": sorted({sanitize_attr(a) for a in input_apts}),
            "inputDrvPaths": {
                sanitize_attr(apt): info["drv_path"]
                for apt, info in sorted(input_infos)
            },
            "scriptNames": sorted(script_names),
            "scriptStorePaths": {
                name: script(name)["storePath"] for name in script_names
            },
            "scriptSha256": scripts_hashes,
            "recipeHash": recipe_hash,
            "transformHash": transform_hash,
            "hostToolNames": sorted(pkg_host_tools),
            "hostTools": host_tool_defs,
            "hostToolStorePaths": host_tool_store_paths,
            "transform": transform,
            "binding": dict(selected_binding),
            "pending": spec.get("pending", ""),
            "originAttr": sanitize_attr(origin_apt),
            "originOutPath": origin_out,
            "originDrvPath": drvs[origin_apt]["drv_path"],
            "closureDeps": list(spec["closureDeps"]),
            "tools": list(spec["tools"]),
            "closureLibs": closure_libs,
            "originClass": spec.get("originClass", ""),
            "expectedClass": expected_class,
            "evidence": spec.get("evidence", ""),
            "run": spec.get("run", ""),
            "review": spec.get("review", ""),
            "meta": meta,
        }
        report["packages"] += 1

    if data["packages"]:
        for name in sorted(script_names):
            data["scripts"][name] = script(name)
        for name in sorted(host_tools_data):
            data["hostTools"][name] = host_tools_data[name]
    return data, report


# ---------------------------------------------------------------------------
# CLI autónomo (sin Nix): deriva outPath/drvPath y emite el JSON
# ---------------------------------------------------------------------------

def _load_gen_flake():
    path = Path(__file__).resolve().parent / "gen-flake.py"
    if not path.is_file():
        raise SystemExit(f"s2-package: falta el generador del flake: {path}")
    spec = importlib.util.spec_from_file_location("gen_flake", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Genera derivaciones S2 reproducibles desde packages.json y la receta")
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--recipe", required=True, type=Path)
    ap.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--candidate-adapter-v2", action="store_true",
                    help="cualificación privada: usa s2-adapt-v2.py fijado "
                         "por sha256 (no modifica la v1 pública)")
    args = ap.parse_args(argv)

    try:
        packages = json.loads(args.packages_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"s2-package: packages.json ilegible: {exc}")
    if not isinstance(packages, dict):
        raise SystemExit("s2-package: packages.json debe ser un objeto")
    recipe = load_recipe(args.recipe)
    gen = _load_gen_flake()
    system = f"{args.arch}-android"
    try:
        drvs = gen.reconstruct(packages, system)
    except SystemExit:
        raise
    exposed_s1: dict[str, dict] = {}
    for apt_name in sorted(packages):
        info = drvs[apt_name]
        attr = sanitize_attr(apt_name)
        exposed_s1[attr] = {
            "attr": attr,
            "aptName": apt_name,
            "outPath": info["out_path"],
            "drvPath": info["drv_path"],
        }
    data, report = build_s2_packages(
        packages=packages,
        drvs=drvs,
        exposed_s1=exposed_s1,
        recipe=recipe,
        arch=args.arch,
        system=system,
        scripts_dir=Path(__file__).resolve().parent,
        main_programs=getattr(gen, "MAIN_PROGRAMS", DEFAULT_MAIN_PROGRAMS),
        candidate_v2=args.candidate_adapter_v2,
    )
    doc = dict(data)
    doc["report"] = report
    text = json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
