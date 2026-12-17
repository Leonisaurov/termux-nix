#!/usr/bin/env python3
"""Generador de derivaciones S2 reproducibles (Python puro, sin Nix).

A partir de ``packages.json`` (o del catálogo ya convertido) y de la receta
declarativa versionada ``s2/packages.json`` construye, para cada paquete S2:

- una derivación Nix input-addressed cuyo builder copia el store path origen
  (fachada S1) y aplica la adaptación determinista con ``scripts/s2-build.py``;
- ``inputDrvs`` con el paquete origen, las dependencias del cierre declaradas,
  las herramientas de catálogo (p. ej. ``patchelf``) y ``inputSrcs`` con los
  scripts versionados (``s2-build.py``, ``s2-adapt.py``,
  ``classify-autonomy.py``), de modo que todas las referencias queden en el
  grafo Nix;
- el ``outPath`` esperado y el contenido ATerm del ``.drv``, calculados con
  las mismas reglas de Nix 2.36 que ``scripts/gen-flake.py``.

La derivación se materializa en el flake como fachada perezosa (``drvPath``
con ``builtins.toFile``), igual que las salidas S1 del catálogo, pero su
builder es real y ejecutable en un runner Linux con el prefijo Termux falso:
sustituye el cierre S1 desde la cache firmada y nunca compila paquetes Termux.

Autonomía (fail-closed): ``meta.autonomy`` vale ``verified-s2`` solo si la
receta tiene ``verified: true``, ``evidence`` o ``run`` no vacío, ``review``
no vacío y la clase esperada del output adaptado es ``autonomous`` (y la
arquitectura está en ``verifiedArches`` si se declara). Sin esto queda
``static:<clase>`` si la receta declara una clase estática válida o
``unclassified`` si no; nunca se deduce ``verified-s2`` de una receta sin
evidencia P1.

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
        for field, values in (("closureDeps", closure_deps), ("tools", tools)):
            if not isinstance(values, list) or any(
                    not isinstance(v, str) or not v or "/" in v for v in values):
                raise SystemExit(
                    f"s2-package: receta: {key}.{field} debe ser lista de nombres")
        closure_deps = list(dict.fromkeys(closure_deps))
        tools = list(dict.fromkeys(tools))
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
        for field, value in (("evidence", evidence), ("run", run),
                             ("review", review)):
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
        packages[key] = {
            "key": key,
            "origin": origin,
            "attr": attr,
            "closureDeps": closure_deps,
            "tools": tools,
            "transform": transform,
            "originClass": origin_class,
            "class": cls,
            "verified": verified,
            "evidence": evidence,
            "run": run,
            "review": review,
            "verifiedArches": verified_arches,
        }
    return {"schema": RECIPE_SCHEMA, "packages": packages}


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


def resolve_s2_autonomy(spec: dict, arch: str) -> tuple[str, str | None]:
    """Devuelve (meta.autonomy, motivo de degradación o None)."""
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


def _builder_command(*, build_py: str, adapt_py: str, classify_py: str,
                     origin_out: str, prefix: str, attr: str, origin_apt: str,
                     builder_id: str, transform: dict, closure_libs: list[str],
                     use_patchelf: bool) -> str:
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
        parts += ["--patchelf", "auto"]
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
                      main_programs: dict | None = None) -> tuple[dict, dict]:
    """Construye los datos S2 que consume el flake y el informe."""
    data = {
        "schema": 1,
        "arch": arch,
        "system": system,
        "storeDir": STORE_DIR,
        "scripts": {},
        "packages": {},
    }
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

    def script(name: str) -> dict:
        if name not in scripts:
            scripts[name] = _read_script(scripts_dir, name)
        return scripts[name]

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
        use_patchelf = "patchelf" in spec["tools"]
        build_script = _builder_command(
            build_py=script("s2-build.py")["storePath"],
            adapt_py=script("s2-adapt.py")["storePath"],
            classify_py=script("classify-autonomy.py")["storePath"],
            origin_out=origin_out,
            prefix=transform["prefix"],
            attr=attr,
            origin_apt=origin_apt,
            builder_id=BUILDER_ID,
            transform=transform,
            closure_libs=closure_libs,
            use_patchelf=use_patchelf,
        )
        args = ["-c", build_script]
        script_paths = sorted({script(name)["storePath"] for name in S2_SCRIPTS})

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
            input_drvs=masked_inputs, input_srcs=script_paths, args=args)
        drv_hash = sha256_hex(masked.encode())
        out_path = make_output_path(drv_hash, drv_name)
        preserved = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=masked_inputs,
            input_srcs=script_paths, args=args)
        hash_input = sha256_hex(preserved.encode())
        full = aterm_drv(
            drv_name=drv_name, system=system, out_path=out_path,
            out_env=out_path, input_drvs=facade_inputs,
            input_srcs=script_paths, args=args)
        facade_drv_path = make_store_path(
            "text", "sha256:" + sha256_hex(full.encode()), drv_name + ".drv")

        autonomy_value, autonomy_note = resolve_s2_autonomy(spec, arch)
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
        main = main_programs.get(origin_pkg["pname"])
        if main:
            meta["mainProgram"] = main
        if autonomy_value == "verified-s2":
            meta["s2Run"] = spec.get("run", "") or spec.get("evidence", "")
            meta["s2Evidence"] = spec.get("evidence", "") or spec.get("run", "")
            meta["s2Review"] = spec.get("review", "")

        expected_class = _normalize_class(spec.get("class", "")) or ""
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
            "scriptNames": sorted(S2_SCRIPTS),
            "scriptStorePaths": {
                name: script(name)["storePath"] for name in S2_SCRIPTS
            },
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
        for name in sorted(S2_SCRIPTS):
            data["scripts"][name] = script(name)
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
