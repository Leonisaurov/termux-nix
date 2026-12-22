#!/usr/bin/env python3
"""Lógica offline del flake remoto oficial multiarch de termux-nix.

Contiene:
  - hashing NAR en Python puro (SRI ``sha256-...``) para directorios y
    tarballs (mismo formato que ``nix hash path``/``nix flake lock``);
  - generación del flake agregador ``termux-multiarch`` (flake.nix +
    flake.lock con ``narHash`` por input) a partir de estados por arquitectura;
  - actualización independiente de una sola arquitectura;
  - manifiestos de pin (``pins/<nombre>.json``) y validación de su esquema;
  - verificación de disponibilidad de NAR referenciados por un índice de
    narinfos contra una lista de assets publicados.

Sin dependencias externas (solo biblioteca estándar) y testeable offline.
"""
from __future__ import annotations

import base64
import hashlib
import json
import struct
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

SUPPORTED_ARCHES = ("x86_64", "aarch64")
SYSTEMS = {"x86_64": "x86_64-android", "aarch64": "aarch64-android"}
DEFAULT_RELEASE_TAG = "catalog-snapshots"
DEFAULT_FLAKE_URL_TEMPLATE = (
    "https://github.com/{repo}/releases/download/catalog-snapshots/"
    "flake-{arch}-{sid}.tar.gz"
)
DEFAULT_AGGREGATOR_URL_TEMPLATE = (
    "https://github.com/{repo}/releases/download/catalog-snapshots/"
    "termux-multiarch-{id}.tar.gz"
)
AGGREGATOR_NAME = "termux-multiarch"


class FlakeError(ValueError):
    """Error de validación/generación del flake remoto."""


# ---------------------------------------------------------------------------
# NAR (Nix Archive) y narHash
# ---------------------------------------------------------------------------

def _nar_str(h, data: bytes) -> None:
    """Escribe una cadena NAR: uint64 LE + bytes + padding a múltiplo de 8."""
    h.update(struct.pack("<Q", len(data)))
    h.update(data)
    pad = (-len(data)) % 8
    if pad:
        h.update(b"\0" * pad)


def _nar_node_file(h, data: bytes, executable: bool) -> None:
    _nar_str(h, b"(")
    _nar_str(h, b"type")
    _nar_str(h, b"regular")
    if executable:
        _nar_str(h, b"executable")
        _nar_str(h, b"")
    _nar_str(h, b"contents")
    _nar_str(h, data)
    _nar_str(h, b")")


def _nar_node_symlink(h, target: str) -> None:
    _nar_str(h, b"(")
    _nar_str(h, b"type")
    _nar_str(h, b"symlink")
    _nar_str(h, b"target")
    _nar_str(h, target.encode())
    _nar_str(h, b")")


def _nar_write_dir(h, tree: dict) -> None:
    _nar_str(h, b"(")
    _nar_str(h, b"type")
    _nar_str(h, b"directory")
    for name in sorted(tree, key=lambda s: s.encode()):
        node = tree[name]
        _nar_str(h, b"entry")
        _nar_str(h, b"(")
        _nar_str(h, b"name")
        _nar_str(h, name.encode())
        _nar_str(h, b"node")
        _nar_write_node(h, node)
        _nar_str(h, b")")
    _nar_str(h, b")")


def _nar_write_node(h, node: dict) -> None:
    kind = node["type"]
    if kind == "directory":
        _nar_write_dir(h, node["entries"])
    elif kind == "regular":
        _nar_node_file(h, node["data"], node["executable"])
    elif kind == "symlink":
        _nar_node_symlink(h, node["target"])
    else:  # pragma: no cover - defensa
        raise FlakeError(f"tipo de nodo NAR no soportado: {kind}")


def nar_hash_tree(root: Path) -> str:
    """narHash SRI de un directorio local (equivalente a `nix hash path`)."""
    root = Path(root)

    def build(path: Path) -> dict:
        st = path.lstat()
        if path.is_symlink():
            import os
            return {"type": "symlink", "target": os.readlink(path)}
        if path.is_dir():
            entries = {}
            for child in sorted(path.iterdir(), key=lambda p: p.name.encode()):
                entries[child.name] = build(child)
            return {"type": "directory", "entries": entries}
        if path.is_file():
            return {
                "type": "regular",
                "data": path.read_bytes(),
                "executable": bool(st.st_mode & 0o100),
            }
        raise FlakeError(f"tipo de fichero no soportado en NAR: {path}")

    h = hashlib.sha256()
    _nar_str(h, b"nix-archive-1")
    _nar_write_node(h, build(root))
    digest = h.digest()
    return "sha256-" + base64.b64encode(digest).decode()


def nar_hash_tar(tar_path: Path) -> str:
    """narHash SRI del árbol que produce Nix al desempaquetar un .tar.gz.

    Nix desempaqueta el tar y calcula el NAR del directorio raíz resultante
    (se ignora la entrada ``.`` y se normalizan prefijos ``./``). Solo se
    aceptan directorios, ficheros regulares y symlinks.
    """
    root: dict = {"type": "directory", "entries": {}}

    def get_dir(parts: list[str]) -> dict:
        cur = root
        for part in parts:
            entry = cur["entries"].get(part)
            if entry is None:
                entry = {"type": "directory", "entries": {}}
                cur["entries"][part] = entry
            if entry["type"] != "directory":
                raise FlakeError(
                    f"ruta conflictiva en tar: {'/'.join(parts)}")
            cur = entry
        return cur

    def parent_and_name(name: str) -> tuple[dict, str] | None:
        name = name.replace("\\", "/")
        while name.startswith("./"):
            name = name[2:]
        name = name.rstrip("/")
        if name in ("", "."):
            return None
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if not parts:
            return None
        parent = get_dir(parts[:-1])
        return parent, parts[-1]

    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            pn = parent_and_name(member.name)
            if pn is None:
                continue
            parent, name = pn
            if member.isdir():
                parent["entries"].setdefault(
                    name, {"type": "directory", "entries": {}})
            elif member.isreg():
                fh = tf.extractfile(member)
                if fh is None:
                    raise FlakeError(f"no se pudo leer {member.name} del tar")
                data = fh.read()
                parent["entries"][name] = {
                    "type": "regular",
                    "data": data,
                    "executable": bool(member.mode & 0o100),
                }
            elif member.issym():
                parent["entries"][name] = {
                    "type": "symlink",
                    "target": member.linkname,
                }
            elif member.islnk():
                # Hardlink: resolver al contenido del destino si ya se leyó.
                target = member.linkname
                tp = parent_and_name(target)
                target_data = None
                if tp is not None:
                    tp_parent, tp_name = tp
                    tnode = tp_parent["entries"].get(tp_name)
                    if tnode and tnode["type"] == "regular":
                        target_data = tnode["data"]
                if target_data is None:
                    raise FlakeError(
                        f"hardlink no soportado en tar: {member.name}")
                parent["entries"][name] = {
                    "type": "regular",
                    "data": target_data,
                    "executable": bool(member.mode & 0o100),
                }
            else:
                raise FlakeError(
                    f"entrada de tar no soportada: {member.name}")

    h = hashlib.sha256()
    _nar_str(h, b"nix-archive-1")
    _nar_write_node(h, root)
    return "sha256-" + base64.b64encode(h.digest()).decode()


# ---------------------------------------------------------------------------
# Estados por arquitectura y URLs
# ---------------------------------------------------------------------------

def format_flake_url(repo: str, arch: str, sid: str,
                     template: str | None = None) -> str:
    tmpl = template or DEFAULT_FLAKE_URL_TEMPLATE
    if "{sid}" not in tmpl or "{arch}" not in tmpl:
        raise FlakeError(
            "la plantilla de URL del flake debe contener {arch} y {sid} "
            f"(inmutable): {tmpl!r}")
    try:
        url = tmpl.format(repo=repo, arch=arch, sid=sid)
    except (KeyError, IndexError) as exc:
        raise FlakeError(f"plantilla de URL inválida: {tmpl!r}: {exc}")
    if not url.startswith(("https://", "http://", "file://")):
        raise FlakeError(f"URL de flake no soportada: {url!r}")
    return url


def make_state(arch: str, snapshot_json: Path, flake_tar: Path, repo: str,
               template: str | None = None) -> dict:
    """Construye el estado por arquitectura (sid, flake sha256/size/narHash)."""
    if arch not in SUPPORTED_ARCHES:
        raise FlakeError(f"arquitectura no soportada: {arch}")
    snap = json.loads(Path(snapshot_json).read_text(encoding="utf-8"))
    if snap.get("arch") != arch:
        raise FlakeError(
            f"snapshot.json es de {snap.get('arch')!r}, se esperaba {arch!r}")
    sid = snap.get("snapshot", "")
    if not isinstance(sid, str) or len(sid) != 64:
        raise FlakeError(f"snapshot id inválido: {sid!r}")
    comps = snap.get("components") or {}
    comp = comps.get("termux-flake.tar.gz")
    if not isinstance(comp, dict) or not comp.get("sha256"):
        raise FlakeError(
            "snapshot.json no contiene components['termux-flake.tar.gz']")
    flake_tar = Path(flake_tar)
    actual_sha = hashlib.sha256(flake_tar.read_bytes()).hexdigest()
    if comp["sha256"] != actual_sha:
        raise FlakeError(
            f"sha256 del flake no coincide con snapshot.json: "
            f"{actual_sha} != {comp['sha256']}")
    nar = nar_hash_tar(flake_tar)
    return {
        "schema": 1,
        "arch": arch,
        "snapshot": sid,
        "generated": snap.get("generated", ""),
        "flake": {
            "sha256": comp["sha256"],
            "size": int(comp.get("size", flake_tar.stat().st_size)),
            "narHash": nar,
            "url": format_flake_url(repo, arch, sid, template),
        },
    }


def validate_state(state, arch: str | None = None) -> None:
    if not isinstance(state, dict):
        raise FlakeError("estado de arquitectura no es un objeto JSON")
    a = state.get("arch")
    if a not in SUPPORTED_ARCHES:
        raise FlakeError(f"estado con arch inválido: {a!r}")
    if arch is not None and a != arch:
        raise FlakeError(f"estado de {a} usado para {arch}")
    sid = state.get("snapshot")
    if not isinstance(sid, str) or len(sid) != 64 or any(
            c not in "0123456789abcdef" for c in sid):
        raise FlakeError(f"snapshot inválido en estado: {sid!r}")
    flake = state.get("flake")
    if not isinstance(flake, dict):
        raise FlakeError("estado sin bloque flake")
    for key in ("sha256", "narHash", "url"):
        if not isinstance(flake.get(key), str) or not flake[key]:
            raise FlakeError(f"estado.flake sin {key}")
    if not flake["narHash"].startswith("sha256-"):
        raise FlakeError(f"narHash SRI inválido: {flake['narHash']!r}")
    if "flake-" not in flake["url"] or sid not in flake["url"]:
        raise FlakeError(
            f"URL de flake no direccionada por snapshot: {flake['url']!r}")


# ---------------------------------------------------------------------------
# Flake agregador
# ---------------------------------------------------------------------------

AGGREGATOR_FLAKE_NIX = '''{
  description = "Nix for Termux: catálogo multiarch (x86_64-android + aarch64-android)";

  # Generado por scripts/gen-remote-flake.py. Cada input apunta a un snapshot
  # inmutable (flake-<arch>-<sid>.tar.gz) y su narHash está fijado en
  # flake.lock. Sistemas explícitos; sin dependencias del host.
  inputs = {
    x86_64.url = "@X86_URL@";
    aarch64.url = "@ARM_URL@";
  };

  outputs = { self, x86_64, aarch64 }: {
    packages = {
      "x86_64-android" = x86_64.packages."x86_64-android";
      "aarch64-android" = aarch64.packages."aarch64-android";
    };
    legacyPackages = {
      "x86_64-android" = x86_64.legacyPackages."x86_64-android";
      "aarch64-android" = aarch64.legacyPackages."aarch64-android";
    };
    apps = {
      "x86_64-android" = x86_64.apps."x86_64-android";
      "aarch64-android" = aarch64.apps."aarch64-android";
    };
    checks = {
      "x86_64-android" = x86_64.checks."x86_64-android";
      "aarch64-android" = aarch64.checks."aarch64-android";
    };
    devShells = {
      "x86_64-android" = x86_64.devShells."x86_64-android";
      "aarch64-android" = aarch64.devShells."aarch64-android";
    };
    templates = x86_64.templates;
    lib = {
      termuxpkgs = x86_64.lib.termuxpkgs;
      termuxpkgsBySystem = {
        "x86_64-android" = x86_64.lib.termuxpkgs;
        "aarch64-android" = aarch64.lib.termuxpkgs;
      };
    };
  };
}
'''


def render_aggregator(states: dict[str, dict]) -> tuple[str, dict]:
    """Devuelve (flake.nix, flake.lock) para los estados x86_64/aarch64."""
    for arch in SUPPORTED_ARCHES:
        if arch not in states:
            raise FlakeError(f"falta el estado de {arch} para el agregador")
        validate_state(states[arch], arch)
    flake_nix = AGGREGATOR_FLAKE_NIX.replace(
        "@X86_URL@", states["x86_64"]["flake"]["url"]).replace(
        "@ARM_URL@", states["aarch64"]["flake"]["url"])
    nodes = {
        "root": {
            "inputs": {
                "x86_64": "x86_64",
                "aarch64": "aarch64",
            },
        },
    }
    for arch in SUPPORTED_ARCHES:
        url = states[arch]["flake"]["url"]
        nodes[arch] = {
            "original": {
                "type": "tarball",
                "url": url,
            },
            "locked": {
                "narHash": states[arch]["flake"]["narHash"],
                "type": "tarball",
                "url": url,
            },
        }
    lock = {
        "nodes": nodes,
        "root": "root",
        "version": 7,
    }
    return flake_nix, lock


def aggregator_id(flake_nix: str, lock: dict) -> str:
    payload = (
        flake_nix.encode()
        + b"\0"
        + json.dumps(lock, sort_keys=True, separators=(",", ":")).encode()
    )
    return hashlib.sha256(payload).hexdigest()


def build_aggregator(states: dict[str, dict]) -> tuple[str, str, dict]:
    """Devuelve (flake.nix, flake.lock_texto, metadata)."""
    flake_nix, lock = render_aggregator(states)
    lock_text = json.dumps(lock, indent=2, sort_keys=True) + "\n"
    aid = aggregator_id(flake_nix, lock)
    meta = {
        "schema": 1,
        "id": aid,
        "inputs": {arch: states[arch] for arch in SUPPORTED_ARCHES},
        "lock_version": lock["version"],
    }
    return flake_nix, lock_text, meta


def write_aggregator(out_dir: Path, states: dict[str, dict]) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    flake_nix, lock_text, meta = build_aggregator(states)
    (out_dir / "flake.nix").write_text(flake_nix, encoding="utf-8")
    (out_dir / "flake.lock").write_text(lock_text, encoding="utf-8")
    (out_dir / "remote-flake.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def update_aggregator(out_dir: Path, arch: str, state: dict,
                      template: str | None = None,
                      repo: str = "Leonisaurov/termux-nix") -> dict:
    """Actualiza solo la arquitectura indicada conservando el resto."""
    if arch not in SUPPORTED_ARCHES:
        raise FlakeError(f"arquitectura no soportada: {arch}")
    out_dir = Path(out_dir)
    meta_path = out_dir / "remote-flake.json"
    if not meta_path.is_file():
        raise FlakeError(f"falta {meta_path} para actualizar el agregador")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    states = dict(meta.get("inputs") or {})
    validate_state(state, arch)
    if template:
        state = json.loads(json.dumps(state))
        state["flake"]["url"] = format_flake_url(
            repo, arch, state["snapshot"], template)
    states[arch] = state
    for other in SUPPORTED_ARCHES:
        if other not in states:
            raise FlakeError(
                f"el agregador existente no tiene estado de {other}")
        validate_state(states[other], other)
    return write_aggregator(out_dir, states)


# ---------------------------------------------------------------------------
# Pins
# ---------------------------------------------------------------------------

def validate_aggregator_ref(agg, pin_name: str = "") -> None:
    """Valida la referencia opcional a un tarball agregador inmutable."""
    label = f"pin {pin_name} aggregator" if pin_name else "aggregator"
    if not isinstance(agg, dict):
        raise FlakeError(f"{label} no es un objeto")
    aid = str(agg.get("id", ""))
    if len(aid) != 64 or any(c not in "0123456789abcdef" for c in aid):
        raise FlakeError(f"{label} con id inválido: {aid!r}")
    for key in ("sha256", "narHash", "url"):
        if not isinstance(agg.get(key), str) or not agg[key]:
            raise FlakeError(f"{label}.{key} ausente")
    if len(agg["sha256"]) != 64 or any(
            c not in "0123456789abcdef" for c in agg["sha256"]):
        raise FlakeError(f"{label}.sha256 inválido")
    if not agg["narHash"].startswith("sha256-"):
        raise FlakeError(f"{label}.narHash SRI inválido")
    if aid not in agg["url"] or not agg["url"].startswith(
            ("https://", "http://", "file://")):
        raise FlakeError(f"{label}.url no inmutable/direccionada por id")


def validate_pin(doc, name: str | None = None) -> None:
    if not isinstance(doc, dict):
        raise FlakeError("pin no es un objeto JSON")
    if doc.get("schema") != 1:
        raise FlakeError(f"pin con schema desconocido: {doc.get('schema')!r}")
    pin_name = doc.get("pin")
    if not isinstance(pin_name, str) or not pin_name:
        raise FlakeError("pin sin nombre")
    if name is not None and pin_name != name:
        raise FlakeError(
            f"nombre del pin {pin_name!r} != fichero {name!r}")
    agg = doc.get("aggregator")
    if agg is not None:
        validate_aggregator_ref(agg, pin_name)
    snaps = doc.get("snapshots")
    if not isinstance(snaps, dict):
        raise FlakeError(f"pin {pin_name} snapshots debe ser un objeto")
    if not snaps and agg is None:
        raise FlakeError(f"pin {pin_name} sin snapshots ni aggregator")
    for arch, entry in snaps.items():
        if arch not in SUPPORTED_ARCHES:
            raise FlakeError(
                f"pin {pin_name} con arquitectura desconocida: {arch!r}")
        if not isinstance(entry, dict):
            raise FlakeError(f"pin {pin_name}.{arch} no es un objeto")
        sid = entry.get("snapshot")
        if not isinstance(sid, str) or len(sid) != 64 or any(
                c not in "0123456789abcdef" for c in sid):
            raise FlakeError(f"pin {pin_name}.{arch} snapshot inválido: {sid!r}")
        flake = entry.get("flake")
        if not isinstance(flake, dict):
            raise FlakeError(f"pin {pin_name}.{arch} sin flake")
        for key in ("sha256", "narHash", "url"):
            if not isinstance(flake.get(key), str) or not flake[key]:
                raise FlakeError(
                    f"pin {pin_name}.{arch}.flake sin {key}")
        if not flake["narHash"].startswith("sha256-"):
            raise FlakeError(
                f"pin {pin_name}.{arch} narHash inválido: {flake['narHash']!r}")
        if sid not in flake["url"]:
            raise FlakeError(
                f"pin {pin_name}.{arch} URL no direccionada por snapshot")
    expires = doc.get("expires")
    if expires is not None and not isinstance(expires, str):
        raise FlakeError(f"pin {pin_name} expires debe ser cadena ISO o null")
    created = doc.get("created")
    if created is not None and not isinstance(created, str):
        raise FlakeError(f"pin {pin_name} created debe ser cadena ISO")


def make_pin(name: str, states: dict[str, dict],
             description: str = "", created: str | None = None,
             expires: str | None = None,
             aggregator: dict | None = None) -> dict:
    if not name or any(c not in "abcdefghijklmnopqrstuvwxyz"
                       "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for c in name):
        raise FlakeError(f"nombre de pin inválido: {name!r}")
    states = dict(states or {})
    if isinstance(aggregator, dict) and isinstance(
            aggregator.get("tarball"), dict):
        # Acepta directamente un termux-multiarch-latest.json.
        raw = aggregator
        tar = raw["tarball"]
        aggregator = {
            "id": raw.get("id"),
            "sha256": tar.get("sha256"),
            "size": tar.get("size"),
            "narHash": tar.get("narHash"),
            "url": tar.get("url"),
        }
        inputs = raw.get("inputs")
        if isinstance(inputs, dict) and not states:
            states = {a: inputs[a] for a in SUPPORTED_ARCHES
                      if isinstance(inputs.get(a), dict)}
    elif aggregator and not states:
        inputs = aggregator.get("inputs")
        if isinstance(inputs, dict):
            states = {a: inputs[a] for a in SUPPORTED_ARCHES
                      if isinstance(inputs.get(a), dict)}
    snaps = {}
    for arch in SUPPORTED_ARCHES:
        st = states.get(arch)
        if st is None:
            continue
        validate_state(st, arch)
        snaps[arch] = {
            "snapshot": st["snapshot"],
            "flake": {
                "sha256": st["flake"]["sha256"],
                "size": st["flake"]["size"],
                "narHash": st["flake"]["narHash"],
                "url": st["flake"]["url"],
            },
        }
    doc = {
        "schema": 1,
        "pin": name,
        "description": description,
        "created": created or datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "expires": expires,
        "snapshots": snaps,
    }
    if aggregator is not None:
        agg = {k: aggregator[k] for k in ("id", "sha256", "narHash", "url")
               if k in aggregator}
        if "size" in aggregator:
            agg["size"] = aggregator["size"]
        doc["aggregator"] = agg
    validate_pin(doc, name)
    return doc


def load_pins(paths: list[Path]) -> list[tuple[Path, dict]]:
    docs: list[tuple[Path, dict]] = []
    seen_names: set[str] = set()
    for path in paths:
        path = Path(path)
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise FlakeError(f"pin ilegible {path}: {exc}")
        validate_pin(doc)
        name = doc["pin"]
        if name in seen_names:
            raise FlakeError(f"pin duplicado {name!r} ({path})")
        seen_names.add(name)
        docs.append((path, doc))
    return docs


def pin_is_expired(doc: dict, today: str | None = None) -> bool:
    expires = doc.get("expires")
    if not expires:
        return False
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # expires acepta YYYY-MM-DD o timestamp ISO; compara por fecha.
    return expires[:10] < today[:10]


def active_pin_sids(docs: list[tuple[Path, dict]], arch: str,
                    today: str | None = None) -> dict[str, list[str]]:
    """Devuelve {sid: [nombres de pin]} vigentes para la arquitectura."""
    result: dict[str, list[str]] = {}
    for _path, doc in docs:
        if pin_is_expired(doc, today):
            continue
        entry = (doc.get("snapshots") or {}).get(arch)
        if not entry:
            continue
        sid = entry["snapshot"]
        result.setdefault(sid, []).append(doc["pin"])
    return result


# ---------------------------------------------------------------------------
# Verificación de NAR referenciados por narinfos
# ---------------------------------------------------------------------------

def nar_urls_from_narinfo_index(tar_path: Path) -> list[str]:
    """URLs ``URL:`` de todos los narinfos de un tar narinfo-index."""
    urls: list[str] = []
    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile() or not member.name.endswith(".narinfo"):
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            for line in fh.read().decode("utf-8", "replace").splitlines():
                if line.startswith("URL: "):
                    urls.append(line[len("URL: "):].strip())
    return sorted(set(urls))


def url_to_asset_key(url: str) -> str:
    marker = "/releases/download/"
    if marker not in url:
        raise FlakeError(f"URL de NAR no es de Release: {url!r}")
    return url.split(marker, 1)[1]


def missing_nar_assets(urls: list[str], assets: set[str]) -> list[str]:
    missing = []
    for url in urls:
        try:
            key = url_to_asset_key(url)
        except FlakeError as exc:
            missing.append(f"{exc}")
            continue
        if key not in assets:
            missing.append(key)
    return sorted(missing)


def check_pins_nars(docs: list[tuple[Path, dict]],
                    narinfo_index_dir: Path,
                    assets: set[str],
                    arch_filter: str | None = None,
                    today: str | None = None) -> dict:
    """Comprueba disponibilidad de NAR de cada snapshot pinneado vigente.

    Espera ``narinfo-index-<arch>-<sid>.tar.gz`` en ``narinfo_index_dir`` y
    que cada URL referenciada exista en ``assets`` (líneas ``tag/name``).
    """
    report = {"checked": [], "missing": [], "expired": [], "errors": []}
    narinfo_index_dir = Path(narinfo_index_dir)
    for path, doc in docs:
        pin_name = doc["pin"]
        if pin_is_expired(doc, today):
            report["expired"].append(pin_name)
            continue
        for arch, entry in sorted((doc.get("snapshots") or {}).items()):
            if arch_filter and arch != arch_filter:
                continue
            sid = entry["snapshot"]
            label = f"{pin_name}/{arch}/{sid}"
            index_tar = narinfo_index_dir / f"narinfo-index-{arch}-{sid}.tar.gz"
            if not index_tar.is_file():
                report["errors"].append(
                    f"{label}: falta {index_tar.name} (índice de narinfos)")
                continue
            try:
                urls = nar_urls_from_narinfo_index(index_tar)
            except Exception as exc:
                report["errors"].append(f"{label}: índice ilegible: {exc}")
                continue
            missing = missing_nar_assets(urls, assets)
            if missing:
                report["missing"].append({
                    "pin": pin_name, "arch": arch, "snapshot": sid,
                    "missing": missing[:50],
                    "missing_count": len(missing),
                })
            else:
                report["checked"].append({
                    "pin": pin_name, "arch": arch, "snapshot": sid,
                    "nars": len(urls),
                })
    return report


# ---------------------------------------------------------------------------
# Referencias entre agregadores, snapshots, narinfos y NAR
# ---------------------------------------------------------------------------

def aggregator_inputs(doc) -> dict[str, dict]:
    """Extrae {arch: state} de un documento latest.json o remote-flake.json."""
    if not isinstance(doc, dict):
        raise FlakeError("documento de agregador no es un objeto JSON")
    inputs = doc.get("inputs")
    if not isinstance(inputs, dict):
        raise FlakeError("agregador sin inputs")
    out: dict[str, dict] = {}
    for arch in SUPPORTED_ARCHES:
        st = inputs.get(arch)
        if not isinstance(st, dict):
            raise FlakeError(f"agregador sin input {arch}")
        validate_state(st, arch)
        out[arch] = st
    return out


def aggregator_sids(doc, label: str = "aggregator") -> dict[str, str]:
    """{arch: sid} de un agregador; label permite trazabilidad en auditoría."""
    inputs = aggregator_inputs(doc)
    return {arch: inputs[arch]["snapshot"] for arch in SUPPORTED_ARCHES}


def load_aggregator_docs(paths: list[Path]) -> list[tuple[Path, dict]]:
    docs: list[tuple[Path, dict]] = []
    for path in paths:
        path = Path(path)
        if not path.is_file():
            raise FlakeError(f"falta documento de agregador: {path}")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise FlakeError(f"agregador ilegible {path}: {exc}")
        aggregator_inputs(doc)  # valida estructura
        docs.append((path, doc))
    return docs


def validate_aggregator_dir(directory: Path) -> dict:
    """Valida coherencia interna de un agregador extraído.

    Comprueba id determinista, que flake.nix y flake.lock coinciden con
    remote-flake.json y que cada input apunta a una URL inmutable por sid con
    su narHash. Devuelve un resumen o lanza FlakeError.
    """
    directory = Path(directory)
    flake_path = directory / "flake.nix"
    lock_path = directory / "flake.lock"
    meta_path = directory / "remote-flake.json"
    for path in (flake_path, lock_path, meta_path):
        if not path.is_file():
            raise FlakeError(f"agregador incompleto: falta {path.name}")
    flake = flake_path.read_text(encoding="utf-8")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    inputs = aggregator_inputs(meta)
    expected_id = aggregator_id(flake, lock)
    if meta.get("id") != expected_id:
        raise FlakeError(
            f"id del agregador no coincide: {meta.get('id')} != {expected_id}")
    nodes = lock.get("nodes") or {}
    if lock.get("root") != "root" or lock.get("version") != 7:
        raise FlakeError("flake.lock con root/version inesperados")
    root_inputs = (nodes.get("root") or {}).get("inputs") or {}
    for arch in SUPPORTED_ARCHES:
        st = inputs[arch]
        url = st["flake"]["url"]
        nar = st["flake"]["narHash"]
        if f'{arch}.url = "{url}";' not in flake:
            raise FlakeError(f"flake.nix no declara la URL de {arch}")
        node = nodes.get(arch) or {}
        locked = node.get("locked") or {}
        if locked.get("type") != "tarball" or locked.get("url") != url \
                or locked.get("narHash") != nar:
            raise FlakeError(
                f"nodo {arch} del lock no coincide con el estado del input")
        if node.get("original") != {"type": "tarball", "url": url}:
            raise FlakeError(f"original de {arch} inesperado en el lock")
        if root_inputs.get(arch) != arch:
            raise FlakeError(f"root.inputs.{arch} no apunta a {arch}")
        if st["snapshot"] not in url or f"flake-{arch}-{st['snapshot']}.tar.gz" not in url:
            raise FlakeError(f"URL de {arch} no direccionada por sid")
    return {"id": expected_id,
            "snapshots": {a: inputs[a]["snapshot"] for a in SUPPORTED_ARCHES}}


def parse_narinfo_index(tar_path: Path) -> dict:
    """Lee un tar narinfo-index y devuelve sus paths, URLs y referencias.

    Estructura: {"paths": {hash: {"url": str|None, "references": [hash],
    "store_path": str}}, "urls": sorted list}
    """
    paths: dict[str, dict] = {}
    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile() or not member.name.endswith(".narinfo"):
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            store_path = ""
            url = None
            refs: list[str] = []
            for line in fh.read().decode("utf-8", "replace").splitlines():
                if line.startswith("StorePath: "):
                    store_path = line[len("StorePath: "):].strip()
                elif line.startswith("URL: "):
                    url = line[len("URL: "):].strip()
                elif line.startswith("References: "):
                    refs = [r.split("-", 1)[0]
                            for r in line[len("References: "):].split() if r]
            key = ""
            if store_path:
                key = store_path.rsplit("/", 1)[-1].split("-", 1)[0]
            if not key:
                key = Path(member.name).stem
            paths[key] = {"url": url, "references": sorted(set(refs)),
                          "store_path": store_path}
    return {"paths": paths,
            "urls": sorted({p["url"] for p in paths.values() if p["url"]})}


def narinfo_closure(paths: dict[str, dict],
                    roots: list[str] | set[str]) -> tuple[set[str], set[str]]:
    """Cierre de referencias sobre narinfos; devuelve (alcanzados, ausentes)."""
    seen: set[str] = set()
    missing: set[str] = set()
    stack = [r for r in roots if r]
    while stack:
        h = stack.pop()
        if h in seen:
            continue
        info = paths.get(h)
        if info is None:
            missing.add(h)
            continue
        seen.add(h)
        for ref in info.get("references") or []:
            if ref and ref != h and ref not in seen:
                stack.append(ref)
    return seen, missing


def snapshot_nar_urls(narinfo_index_dir: Path, arch: str, sid: str,
                      require_index: bool = True) -> dict:
    """URLs de NAR referenciadas por el índice archivado de un snapshot."""
    index_tar = Path(narinfo_index_dir) / f"narinfo-index-{arch}-{sid}.tar.gz"
    if not index_tar.is_file():
        if require_index:
            raise FlakeError(
                f"falta {index_tar.name} para snapshot {arch}/{sid[:12]}")
        return {"present": False, "urls": [], "missing_refs": [],
                "paths": 0}
    parsed = parse_narinfo_index(index_tar)
    closure, missing = narinfo_closure(parsed["paths"],
                                       set(parsed["paths"]))
    urls = sorted({parsed["paths"][h]["url"]
                   for h in closure
                   if parsed["paths"].get(h, {}).get("url")})
    return {"present": True, "urls": urls,
            "missing_refs": sorted(missing), "paths": len(closure)}


def audit_retention(snapshots_docs: list[dict],
                    pin_docs: list[tuple[Path, dict]],
                    aggregator_docs: list[tuple[Path, dict]] | None = None,
                    narinfo_index_dir: Path | None = None,
                    assets: set[str] | None = None,
                    today: str | None = None,
                    allow_missing_indices: bool = False) -> dict:
    """Audita referencias retenidas y calcula NAR alcanzables/huérfanos.

    - snapshots_docs: documentos snapshots-<arch>.json retenidos.
    - pin_docs: pares (ruta, pin) cargados con load_pins; solo los vigentes
      protegen y los que referencian snapshots ausentes son error (fail-closed).
    - aggregator_docs: agregadores retenidos (latest, pins de agregador);
      sus inputs deben estar en el índice de snapshots retenido.
    - narinfo_index_dir + assets (tag/name): calcula NAR requeridos, ausentes,
      compartidos entre snapshots y huérfanos no alcanzables por ningún
      snapshot/agregador retenido.
    """
    aggregator_docs = aggregator_docs or []
    report: dict = {
        "ok": True,
        "retained": {},
        "pinned": {},
        "aggregators": [],
        "checked_snapshots": [],
        "missing_indices": [],
        "missing_pin_snapshots": [],
        "missing_aggregator_snapshots": [],
        "missing_aggregator_pins": [],
        "missing_required_indices": [],
        "errors": [],
        "required_assets": [],
        "shared_assets": {},
        "missing_assets": [],
        "orphan_assets": [],
        "orphans_complete": False,
    }
    retained: dict[str, set[str]] = {a: set() for a in SUPPORTED_ARCHES}
    for doc in snapshots_docs:
        if not isinstance(doc, dict):
            report["errors"].append("snapshots index no es objeto")
            continue
        arch = doc.get("arch")
        if arch not in SUPPORTED_ARCHES:
            report["errors"].append(f"snapshots index con arch inválido: {arch!r}")
            continue
        for entry in doc.get("snapshots", []):
            if isinstance(entry, dict) and entry.get("snapshot"):
                retained[arch].add(entry["snapshot"])

    # Pins vigentes: protegen sus snapshots; fail-closed si faltan.
    pinned_labels: dict[str, dict[str, list[str]]] = {
        a: {} for a in SUPPORTED_ARCHES}
    pin_aggregator_ids = set()
    for _path, pin in pin_docs:
        if pin_is_expired(pin, today):
            continue
        name = pin["pin"]
        if isinstance(pin.get("aggregator"), dict):
            pin_aggregator_ids.add(pin["aggregator"]["id"])
        for arch, entry in sorted((pin.get("snapshots") or {}).items()):
            sid = entry["snapshot"]
            pinned_labels[arch].setdefault(sid, []).append(name)
    for arch, by_sid in pinned_labels.items():
        report["pinned"][arch] = {sid: sorted(names)
                                  for sid, names in sorted(by_sid.items())}
        for sid in by_sid:
            if sid not in retained[arch]:
                report["missing_pin_snapshots"].append(f"{arch}/{sid}")
            retained[arch].add(sid)

    # Agregadores retenidos: sus inputs deben estar retenidos.
    aggregator_required: dict[str, set[str]] = {
        a: set() for a in SUPPORTED_ARCHES}
    for path, doc in aggregator_docs:
        try:
            sids = aggregator_sids(doc, str(path))
        except FlakeError as exc:
            report["errors"].append(f"{path}: {exc}")
            continue
        aid = str(doc.get("id", ""))
        report["aggregators"].append(
            {"source": str(path), "id": aid,
             "snapshots": sids,
             "pinned": aid in pin_aggregator_ids})
        for arch, sid in sids.items():
            aggregator_required[arch].add(sid)
            if sid not in retained[arch]:
                report["missing_aggregator_snapshots"].append(
                    f"{arch}/{sid} ({path})")
            retained[arch].add(sid)
    agg_by_id = {str(doc.get("id", "")): doc for _p, doc in aggregator_docs}
    report["missing_aggregator_pins"] = sorted(
        aid for aid in pin_aggregator_ids if aid not in agg_by_id)
    # Coherencia pin de agregador <-> documento del agregador retenido.
    for _path, pin in pin_docs:
        if pin_is_expired(pin, today) or not isinstance(
                pin.get("aggregator"), dict):
            continue
        aid = pin["aggregator"]["id"]
        doc = agg_by_id.get(aid)
        if doc is None:
            continue
        try:
            doc_sids = aggregator_sids(doc)
        except FlakeError:
            continue
        for arch, sid in doc_sids.items():
            pin_sid = ((pin.get("snapshots") or {}).get(arch) or {}).get(
                "snapshot")
            if pin_sid is not None and pin_sid != sid:
                report["errors"].append(
                    f"pin {pin['pin']} aggregator {aid[:12]}: snapshot "
                    f"{arch}={pin_sid[:12]} != {sid[:12]} del agregador")

    report["retained"] = {a: sorted(sids) for a, sids in retained.items()}

    if narinfo_index_dir is not None:
        narinfo_index_dir = Path(narinfo_index_dir)
        url_sources: dict[str, set[str]] = {}
        required_keys: dict[str, set[str]] = {}
        for arch in SUPPORTED_ARCHES:
            for sid in sorted(retained[arch]):
                label = f"{arch}/{sid}"
                is_required = (sid in pinned_labels[arch]
                               or sid in aggregator_required[arch])
                try:
                    res = snapshot_nar_urls(
                        narinfo_index_dir, arch, sid, require_index=True)
                except FlakeError:
                    report["missing_indices"].append(label)
                    if is_required:
                        report["missing_required_indices"].append(label)
                    continue
                if not res["present"]:  # pragma: no cover - require_index=True
                    report["missing_indices"].append(label)
                    if is_required:
                        report["missing_required_indices"].append(label)
                    continue
                report["checked_snapshots"].append({
                    "arch": arch, "sid": sid, "paths": res["paths"],
                    "urls": len(res["urls"]),
                    "missing_refs": len(res["missing_refs"]),
                })
                if res["missing_refs"]:
                    report["errors"].append(
                        f"{label}: {len(res['missing_refs'])} referencias sin "
                        "narinfo en el índice archivado")
                for url in res["urls"]:
                    url_sources.setdefault(url, set()).add(label)
                    try:
                        key = url_to_asset_key(url)
                    except FlakeError as exc:
                        report["errors"].append(str(exc))
                        continue
                    required_keys.setdefault(key, set()).add(label)
        report["required_assets"] = sorted(required_keys)
        report["shared_assets"] = {
            key: sorted(labels)
            for key, labels in sorted(required_keys.items())
            if len(labels) > 1
        }
        if assets is not None:
            required = set(required_keys)
            report["missing_assets"] = sorted(required - assets)
            # Un plan de huérfanos solo es seguro si se auditaron TODOS los
            # snapshots retenidos: con índices ausentes no se puede afirmar
            # que un asset no esté referenciado, así que no se emite plan.
            if (report["missing_indices"] or report["errors"]
                    or report["missing_required_indices"]):
                report["orphans_complete"] = False
                report["orphan_assets"] = []
            else:
                report["orphans_complete"] = True
                report["orphan_assets"] = sorted(assets - required)

    error_keys = ["errors", "missing_pin_snapshots",
                  "missing_aggregator_snapshots", "missing_aggregator_pins",
                  "missing_required_indices", "missing_assets"]
    if not allow_missing_indices:
        error_keys.append("missing_indices")
    for key in error_keys:
        if report[key]:
            report["ok"] = False
    return report


def json_out(data) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _die(msg: str, code: int = 2) -> None:
    print(f"remote-flake: {msg}", file=sys.stderr)
    raise SystemExit(code)
