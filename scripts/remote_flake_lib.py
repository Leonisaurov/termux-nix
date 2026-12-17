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
    lib = { termuxpkgs = x86_64.lib.termuxpkgs; };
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
    snaps = doc.get("snapshots")
    if not isinstance(snaps, dict) or not snaps:
        raise FlakeError(f"pin {pin_name} sin snapshots")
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
             expires: str | None = None) -> dict:
    if not name or any(c not in "abcdefghijklmnopqrstuvwxyz"
                       "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for c in name):
        raise FlakeError(f"nombre de pin inválido: {name!r}")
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


def json_out(data) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _die(msg: str, code: int = 2) -> None:
    print(f"remote-flake: {msg}", file=sys.stderr)
    raise SystemExit(code)
