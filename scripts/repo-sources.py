#!/usr/bin/env python3
"""Fuentes declarativas de repositorios Termux/TUR/Termux-Pacman (M21).

Lee ``sources/repos.json`` y ofrece:
  - validación del esquema y de la confianza (clave/fingerprint fijados),
  - construcción determinista de URLs para Debian APT y Pacman ``.db``,
  - descarga y verificación de índices: InRelease firmado + SHA256 del
    ``Packages`` (Debian) o ``.db.sig`` desprendido del ``.db`` (Pacman),
  - identidad de snapshot por fuente/arquitectura derivada del contenido
    verificado (no del timestamp del InRelease),
  - CLI ``validate``, ``list``, ``index-url``, ``fetch``, ``fetch-all``,
    ``snapshot-id`` e ``inventory``.

Sin dependencias externas salvo ``gpg`` y ``curl``/urllib para la red. Las
claves públicas embarcadas se obtienen de los repositorios oficiales/TUR
(``keys/``); nunca se descargan claves al vuelo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
SUPPORTED_ARCHES = ("x86_64", "aarch64")
DEBIAN_FORMAT = "debian"
PACMAN_FORMAT = "pacman"
SOURCE_ID_RE = __import__("re").compile(r"^[a-z0-9][a-z0-9-]*$")
REQUIRED_FIELDS = (
    "format", "base_url", "architectures", "key_file", "key_fingerprint",
    "priority", "abi", "trust", "stability", "sync", "default_enabled",
    "allowed_dependencies",
)


class SourceError(Exception):
    """Error de configuración, verificación o fuente."""


def _strict_json_loads(text: str, label: str):
    """JSON estricto: rechaza claves duplicadas y constantes NaN/Infinity."""
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise SourceError(
                    f"JSON inválido en {label}: clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise SourceError(
            f"JSON inválido en {label}: constante no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except SourceError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise SourceError(f"JSON inválido en {label}: {exc}") from exc


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_config(path: Path | str | None = None,
                check_keys: bool = False) -> dict:
    """Carga y valida ``sources/repos.json``. Devuelve el documento."""
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    try:
        text = cfg_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SourceError(f"no se pudo leer {cfg_path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise SourceError(
            f"configuración no es UTF-8 válido ({cfg_path}): {exc}") from exc
    doc = _strict_json_loads(text, str(cfg_path))
    validate_config(doc, config_path=cfg_path, check_keys=check_keys)
    return doc


def validate_config(doc: dict, config_path: Path | None = None,
                    check_keys: bool = False) -> None:
    if not isinstance(doc, dict):
        raise SourceError("la configuración debe ser un objeto JSON")
    if type(doc.get("schema")) is not int or doc.get("schema") != 1:
        raise SourceError(f"schema no soportado: {doc.get('schema')!r}")
    sources = doc.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise SourceError("'sources' debe ser un objeto no vacío")
    meta_pkgs = doc.get("repo_metapackages")
    if meta_pkgs is not None and not isinstance(meta_pkgs, dict):
        raise SourceError("repo_metapackages debe ser un objeto")
    sys_virtual = doc.get("system_virtual_dependencies")
    if sys_virtual is not None and (
            not isinstance(sys_virtual, list)
            or any(not isinstance(x, str) or not x for x in sys_virtual)):
        raise SourceError(
            "system_virtual_dependencies debe ser una lista de textos")
    base = (config_path or DEFAULT_CONFIG).resolve().parent.parent
    seen_aliases: dict[str, str] = {}
    for sid, src in sources.items():
        if not isinstance(sid, str) or not SOURCE_ID_RE.match(sid):
            raise SourceError(f"id de fuente inválido: {sid!r}")
        if not isinstance(src, dict):
            raise SourceError(f"{sid}: la fuente debe ser un objeto")
        missing = [f for f in REQUIRED_FIELDS if f not in src]
        if missing:
            raise SourceError(f"{sid}: faltan campos {missing}")
        fmt = src["format"]
        if not isinstance(fmt, str) or fmt not in (DEBIAN_FORMAT, PACMAN_FORMAT):
            raise SourceError(f"{sid}: format no soportado: {fmt!r}")
        if not isinstance(src["base_url"], str) or not src["base_url"].startswith(
                ("https://", "http://", "file://")):
            raise SourceError(f"{sid}: base_url inválida")
        if not isinstance(src["key_file"], str) or not src["key_file"]:
            raise SourceError(f"{sid}: key_file debe ser una ruta no vacía")
        if not isinstance(src["architectures"], list) or not src["architectures"]:
            raise SourceError(f"{sid}: architectures debe ser una lista no vacía")
        for arch in src["architectures"]:
            if arch not in SUPPORTED_ARCHES:
                raise SourceError(
                    f"{sid}: arquitectura no soportada {arch!r} "
                    f"(soportadas: {SUPPORTED_ARCHES})")
        if not isinstance(src["key_fingerprint"], str) or not src[
                "key_fingerprint"].isalnum() or len(src["key_fingerprint"]) < 16:
            raise SourceError(f"{sid}: key_fingerprint inválido")
        if isinstance(src["priority"], bool) or not isinstance(
                src["priority"], int):
            raise SourceError(f"{sid}: priority debe ser entero")
        if not isinstance(src["abi"], str) or not src["abi"]:
            raise SourceError(f"{sid}: abi vacío")
        for text_field in ("trust", "stability"):
            if not isinstance(src[text_field], str) or not src[text_field]:
                raise SourceError(f"{sid}: {text_field} debe ser texto no vacío")
        if src["abi"] not in ("bionic", "glibc", "linux-host"):
            raise SourceError(f"{sid}: abi desconocido: {src['abi']!r}")
        if not isinstance(src["sync"], bool) or not isinstance(
                src["default_enabled"], bool):
            raise SourceError(f"{sid}: sync/default_enabled deben ser bool")
        if not isinstance(src["allowed_dependencies"], list) or not all(
                isinstance(x, str) for x in src["allowed_dependencies"]):
            raise SourceError(f"{sid}: allowed_dependencies debe ser lista de ids")
        if src["default_enabled"] and not src["sync"]:
            raise SourceError(f"{sid}: default_enabled requiere sync=true")
        if fmt == DEBIAN_FORMAT:
            for field in ("distribution", "component"):
                if not isinstance(src.get(field), str) or not src[field]:
                    raise SourceError(f"{sid}: falta {field} para Debian")
        else:
            if not isinstance(src.get("db_name"), str) or not src["db_name"]:
                raise SourceError(f"{sid}: falta db_name para Pacman")
        aliases = src.get("aliases", [])
        if aliases is None:
            aliases = []
        if not isinstance(aliases, list):
            raise SourceError(f"{sid}: aliases debe ser una lista")
        for alias in aliases:
            if not isinstance(alias, str) or not alias:
                raise SourceError(f"{sid}: alias inválido: {alias!r}")
            if alias in sources or alias in seen_aliases:
                raise SourceError(
                    f"{sid}: alias {alias!r} colisiona con "
                    f"{seen_aliases.get(alias, 'otra fuente')}")
            seen_aliases[alias] = sid
        key_path = Path(src["key_file"])
        if not key_path.is_absolute():
            key_path = base / key_path
        if check_keys and not key_path.is_file():
            raise SourceError(f"{sid}: falta la clave pública {key_path}")
    for sid, src in sources.items():
        for dep in src["allowed_dependencies"]:
            if dep not in sources:
                raise SourceError(
                    f"{sid}: allowed_dependencies referencia fuente inexistente {dep!r}")
    for meta, sid in (doc.get("repo_metapackages") or {}).items():
        if not isinstance(meta, str) or not isinstance(sid, str):
            raise SourceError("repo_metapackages debe mapear textos a ids")
        if sid not in sources:
            raise SourceError(
                f"repo_metapackages[{meta!r}] referencia fuente inexistente {sid!r}")


def source_key_path(src: dict, config_path: Path | None = None) -> Path:
    path = Path(src["key_file"])
    if path.is_absolute():
        return path
    base = (config_path or DEFAULT_CONFIG).resolve().parent.parent
    return base / path


def source_meta(doc: dict, sid: str) -> dict:
    try:
        return doc["sources"][sid]
    except KeyError as exc:
        raise SourceError(f"fuente desconocida: {sid}") from exc


def resolve_alias(doc: dict, name: str) -> str | None:
    """Resuelve id o alias a id de fuente (``termux-x11``/``x11``)."""
    if name in doc["sources"]:
        return name
    for sid, src in doc["sources"].items():
        if name in (src.get("aliases") or []):
            return sid
    return None


def debian_urls(src: dict, arch: str) -> dict:
    base = src["base_url"].rstrip("/")
    dist = src["distribution"]
    comp = src["component"]
    return {
        "inrelease": f"{base}/dists/{dist}/InRelease",
        "index": f"{base}/dists/{dist}/{comp}/binary-{arch}/Packages",
    }


def pacman_urls(src: dict, arch: str) -> dict:
    base = src["base_url"].rstrip("/")
    name = src["db_name"]
    return {
        "index": f"{base}/{arch}/{name}.db",
        "sig": f"{base}/{arch}/{name}.db.sig",
    }


def index_urls(src: dict, arch: str) -> dict:
    if arch not in src["architectures"]:
        raise SourceError(
            f"arquitectura {arch!r} no declarada para la fuente "
            f"({src['architectures']})")
    if src["format"] == DEBIAN_FORMAT:
        return debian_urls(src, arch)
    return pacman_urls(src, arch)


def fetch_bytes(url: str, timeout: float = 60.0, retries: int = 3) -> bytes:
    """Descarga una URL http(s)/file con reintentos acotados."""
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "termux-nix-m21-sources/1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                raise SourceError(f"HTTP {exc.code} al descargar {url}") from exc
            last = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        if attempt < retries:
            time.sleep(min(2 * attempt, 5))
    raise SourceError(f"no se pudo descargar {url}: {last}")


def gpg_primary_fingerprint(key_file: Path) -> str:
    if not shutil.which("gpg"):
        raise SourceError("falta gpg para verificar firmas")
    res = subprocess.run(
        ["gpg", "--show-keys", "--with-fingerprint", "--with-colons",
         str(key_file)],
        capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise SourceError(f"clave pública ilegible {key_file}: {res.stderr.strip()}")
    fprs = []
    pending_pub = False
    for line in res.stdout.splitlines():
        fields = line.split(":")
        if fields[0] == "pub":
            pending_pub = True
        elif fields[0] == "fpr" and pending_pub:
            fprs.append(fields[9])
            pending_pub = False
    if not fprs:
        raise SourceError(f"no se encontró fingerprint primario en {key_file}")
    return fprs[0]


def verify_key_file(key_file: Path, expected_fpr: str) -> str:
    primary = gpg_primary_fingerprint(key_file)
    if primary != expected_fpr:
        raise SourceError(
            f"fingerprint de {key_file} es {primary}, esperado {expected_fpr}")
    return primary


def verify_detached_signature(data_path: Path, sig_path: Path,
                              key_file: Path, expected_fpr: str) -> str:
    """Verifica firma PGP desprendida y que el VALIDSIG sea la clave fijada."""
    verify_key_file(key_file, expected_fpr)
    if not shutil.which("gpg"):
        raise SourceError("falta gpg para verificar firmas")
    with tempfile.TemporaryDirectory(prefix="termux-m21-gpg-") as tmp:
        home = Path(tmp) / "gnupg"
        home.mkdir(mode=0o700)
        env = dict(os.environ, GNUPGHOME=str(home))
        subprocess.run(["gpg", "--batch", "--quiet", "--import", str(key_file)],
                       check=True, capture_output=True, env=env)
        res = subprocess.run(
            ["gpg", "--batch", "--status-fd", "1", "--verify",
             str(sig_path), str(data_path)],
            capture_output=True, text=True, env=env)
        valid = ""
        primary = ""
        for line in res.stdout.splitlines():
            if line.startswith("[GNUPG:] VALIDSIG "):
                fields = line.split()
                valid = fields[2] if len(fields) > 2 else ""
                # Si firmó una subclave, el fingerprint primario aparece al
                # final; si no, el firmante es la propia primaria.
                primary = fields[11] if len(fields) > 11 else valid
                break
        if res.returncode != 0 or not valid:
            raise SourceError(
                f"firma PGP no válida ({data_path.name}): "
                f"{(res.stderr or res.stdout).strip()[:300]}")
        if valid != expected_fpr and primary != expected_fpr:
            raise SourceError(
                f"firma de {data_path.name} hecha por {valid} "
                f"(primaria {primary or 'desconocida'}), "
                f"esperado {expected_fpr}")
        if primary and primary != expected_fpr:
            raise SourceError(
                f"firma de {data_path.name} con primaria {primary}, "
                f"esperado {expected_fpr}")
        return valid


def parse_inrelease(text: str) -> dict:
    """Extrae Suite/Codename/Date y el mapa SHA256 de un InRelease metadato."""
    fields: dict[str, str] = {}
    sha256: dict[str, str] = {}
    in_sha = False
    for line in text.splitlines():
        if line.startswith("-----BEGIN") or line.startswith("-----END"):
            continue
        if line and not line[0].isspace() and ":" in line:
            key, val = line.split(":", 1)
            key = key.strip()
            val = val.strip()
            if key == "SHA256":
                in_sha = True
                continue
            in_sha = False
            if key in ("Suite", "Codename", "Origin", "Label", "Date",
                       "Architectures", "Components", "Description"):
                fields[key] = val
            continue
        if in_sha and line.strip():
            parts = line.split()
            if len(parts) >= 3:
                sha256[parts[2]] = parts[0]
    return {"fields": fields, "sha256": sha256}


def verify_inrelease(index_bytes: bytes, src: dict, arch: str,
                     config_path: Path | None = None,
                     index_rel: str | None = None,
                     timeout: float = 60.0) -> dict:
    """Verifica el InRelease de una fuente Debian y el SHA256 de Packages.

    Devuelve metadatos de la verificación. No toca el disco fuera de un
    temporal; el llamador ya descargó ``index_bytes``.
    """
    if not shutil.which("gpg"):
        raise SourceError("falta gpg para verificar InRelease")
    urls = debian_urls(src, arch)
    inrelease_bytes = fetch_bytes(urls["inrelease"], timeout=timeout)
    key_path = source_key_path(src, config_path)
    with tempfile.TemporaryDirectory(prefix="termux-m21-inrelease-") as tmp:
        home = Path(tmp) / "gnupg"
        home.mkdir(mode=0o700)
        env = dict(os.environ, GNUPGHOME=str(home))
        verify_key_file(key_path, src["key_fingerprint"])
        subprocess.run(["gpg", "--batch", "--quiet", "--import", str(key_path)],
                       check=True, capture_output=True, env=env)
        inrel_path = Path(tmp) / "InRelease"
        inrel_path.write_bytes(inrelease_bytes)
        res = subprocess.run(
            ["gpg", "--batch", "--status-fd", "1", "--verify", str(inrel_path)],
            capture_output=True, text=True, env=env)
        valid = ""
        primary = ""
        for line in res.stdout.splitlines():
            if line.startswith("[GNUPG:] VALIDSIG "):
                fields = line.split()
                valid = fields[2] if len(fields) > 2 else ""
                primary = fields[11] if len(fields) > 11 else valid
                break
        expected = src["key_fingerprint"]
        if res.returncode != 0 or not valid:
            raise SourceError(
                f"InRelease de {src.get('base_url')} no verificado con "
                f"{expected}: {(res.stderr or res.stdout).strip()[:300]}")
        if valid != expected and primary != expected:
            raise SourceError(
                f"InRelease de {src.get('base_url')} firmado por {valid} "
                f"(primaria {primary or 'desconocida'}), esperado {expected}")
        if primary and primary != expected:
            raise SourceError(
                f"InRelease de {src.get('base_url')} con primaria {primary}, "
                f"esperado {expected}")
    parsed = parse_inrelease(inrelease_bytes.decode("utf-8", "replace"))
    rel = index_rel or f"{src['component']}/binary-{arch}/Packages"
    expected = parsed["sha256"].get(rel)
    if not expected:
        raise SourceError(
            f"InRelease de {src.get('base_url')} no declara SHA256 para {rel}")
    actual = _sha256_bytes(index_bytes)
    if actual != expected:
        raise SourceError(
            f"SHA256 de Packages ({actual}) != InRelease firmado ({expected})")
    return {
        "verified": True,
        "key_fingerprint": valid,
        "inrelease_sha256": _sha256_bytes(inrelease_bytes),
        "inrelease_fields": parsed["fields"],
        "index_sha256": actual,
    }


def snapshot_id(meta: dict) -> str:
    """Id determinista de la fuente+arquitectura a partir del índice verificado."""
    canonical = {
        "schema": 1,
        "source": meta["source"],
        "arch": meta["arch"],
        "format": meta["format"],
        "distribution": meta.get("distribution", ""),
        "component": meta.get("component", meta.get("db_name", "")),
        "index_sha256": meta["index_sha256"],
        "key_fingerprint": meta.get("key_fingerprint", ""),
        "abi": meta.get("abi", ""),
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def _display_base_url(url: str) -> str:
    return url


def _atomic_write_text(path: Path, text: str) -> None:
    """Escribe un fichero de forma atómica en su mismo directorio."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex}")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _atomic_replace_dir(stage: Path, dest: Path) -> None:
    """Sustituye ``dest`` por la generación ``stage`` preservando la previa."""
    backup = dest.parent / f".{dest.name}.old-{os.getpid()}-{uuid.uuid4().hex}"
    moved_old = False
    try:
        if dest.exists():
            os.rename(dest, backup)
            moved_old = True
        os.rename(stage, dest)
    except BaseException:
        if moved_old and not dest.exists() and backup.exists():
            try:
                os.rename(backup, dest)
            except OSError:
                pass
        raise
    else:
        if moved_old and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)


def _count_packages(src: dict, index_path: Path) -> int:
    if src["format"] == DEBIAN_FORMAT:
        data = index_path.read_text(errors="replace")
        return data.count("\nPackage: ") + (
            1 if data.startswith("Package: ") else 0)
    # Pacman .db (posiblemente zstd): usar siempre el adaptador y fallar de
    # forma explícita si no puede leerla; nunca contar parcialmente.
    try:
        pdb = _load_pacman_db()
    except Exception as exc:  # noqa: BLE001
        raise SourceError(
            f"no se pudo cargar el adaptador Pacman: {exc}") from exc
    try:
        return len(pdb.load_db(index_path))
    except Exception as exc:  # noqa: BLE001
        raise SourceError(
            f"no se pudo contar paquetes Pacman en {index_path.name}: "
            f"{exc}") from exc


def _load_pacman_db():
    import importlib.util
    path = Path(__file__).resolve().with_name("pacman_db.py")
    spec = importlib.util.spec_from_file_location("pacman_db_sources", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fetch_source(doc: dict, sid: str, arch: str, out_dir: Path,
                 config_path: Path | None = None,
                 verify: bool = True, include_disabled: bool = False,
                 timeout: float = 60.0, count_packages: bool = False) -> dict:
    src = source_meta(doc, sid)
    if not src.get("sync", False) and not include_disabled:
        raise SourceError(
            f"{sid}: fuente con sync=false (usa --include-disabled para "
            "inventariarla/importarla explícitamente)")
    if arch not in src["architectures"]:
        raise SourceError(f"{sid}: arquitectura {arch} no soportada")
    urls = index_urls(src, arch)
    dest = Path(out_dir) / sid / arch
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Generación nueva en un directorio de staging oculto; dest solo se
    # sustituye cuando todo (descarga, verificación, conteo y meta) es válido.
    stage = Path(tempfile.mkdtemp(prefix=f".{arch}.stage-",
                                  dir=str(dest.parent)))
    try:
        index_name = "Packages" if src["format"] == DEBIAN_FORMAT else src["db_name"] + ".db"
        index_path = stage / index_name
        if src["format"] == DEBIAN_FORMAT:
            data = fetch_bytes(urls["index"], timeout=timeout)
            if verify:
                check = verify_inrelease(
                    data, src, arch, config_path,
                    f"{src['component']}/binary-{arch}/Packages",
                    timeout=timeout)
            else:
                check = {"verified": False, "index_sha256": _sha256_bytes(data)}
            index_path.write_bytes(data)
            meta = {
                "schema": 1,
                "source": sid,
                "arch": arch,
                "format": "debian",
                "url": urls["index"],
                "index_path": index_name,
                "index_sha256": _sha256_bytes(data),
                "size": len(data),
                "distribution": src["distribution"],
                "component": src["component"],
                "architectures": src["architectures"],
                "key_file": src["key_file"],
                "key_fingerprint": src["key_fingerprint"],
                "abi": src["abi"],
                "priority": src["priority"],
                "trust": src["trust"],
                "stability": src["stability"],
                "verification": "inrelease" if verify else "unverified",
                "verified": bool(check.get("verified")),
                "inrelease_sha256": check.get("inrelease_sha256", ""),
                "inrelease_fields": check.get("inrelease_fields", {}),
                "upstream": src.get("upstream", {}),
                "policy": src.get("policy", {}),
                "notes": src.get("notes", ""),
            }
        else:
            data = fetch_bytes(urls["index"], timeout=timeout)
            sig = fetch_bytes(urls["sig"], timeout=timeout)
            index_path.write_bytes(data)
            sig_path = stage / (src["db_name"] + ".db.sig")
            sig_path.write_bytes(sig)
            if verify:
                fpr = verify_detached_signature(
                    index_path, sig_path, source_key_path(src, config_path),
                    src["key_fingerprint"])
                check = {"verified": True, "key_fingerprint": fpr}
            else:
                check = {"verified": False, "key_fingerprint": ""}
            meta = {
                "schema": 1,
                "source": sid,
                "arch": arch,
                "format": "pacman",
                "url": urls["index"],
                "index_path": index_name,
                "sig_path": sig_path.name,
                "index_sha256": _sha256_bytes(data),
                "size": len(data),
                "db_name": src["db_name"],
                "distribution": src.get("distribution", ""),
                "component": src.get("component", src["db_name"]),
                "architectures": src["architectures"],
                "key_file": src["key_file"],
                "key_fingerprint": src["key_fingerprint"],
                "abi": src["abi"],
                "priority": src["priority"],
                "trust": src["trust"],
                "stability": src["stability"],
                "verification": "db-sig" if verify else "unverified",
                "verified": bool(check.get("verified")),
                "upstream": src.get("upstream", {}),
                "policy": src.get("policy", {}),
                "notes": src.get("notes", ""),
            }
            if verify:
                meta["sig_sha256"] = _sha256_bytes(sig)
        if count_packages:
            meta["packages"] = _count_packages(src, index_path)
        meta["snapshot"] = snapshot_id(meta)
        (stage / "meta.json").write_text(
            json.dumps(meta, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        _atomic_replace_dir(stage, dest)
        # Evitar que finally borre el stage ya renombrado.
        stage = None
        return meta
    finally:
        if stage is not None and stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def inventory_document(doc: dict, metas: list[dict] | None = None,
                       include_disabled: bool = True,
                       failures: list[dict] | None = None) -> dict:
    """Inventario legible por máquina: configuración + conteos verificados.

    ``include_disabled=False`` filtra las fuentes ``sync=false`` igual que
    ``list`` humano; las fallidas se conservan aparte y no borran metadatos
    previos de la misma fuente/arquitectura.
    """
    metadatas = {}
    for meta in metas or []:
        metadatas.setdefault(meta["source"], {})[meta["arch"]] = {
            "snapshot": meta.get("snapshot"),
            "index_sha256": meta.get("index_sha256"),
            "verified": meta.get("verified"),
            "format": meta.get("format"),
            "url": meta.get("url"),
            "size": meta.get("size"),
            "packages": meta.get("packages"),
            "inrelease_fields": meta.get("inrelease_fields"),
        }
    rows = {}
    for sid, src in sorted(doc["sources"].items()):
        if not include_disabled and not src["sync"]:
            continue
        rows[sid] = {
            "format": src["format"],
            "abi": src["abi"],
            "trust": src["trust"],
            "stability": src["stability"],
            "priority": src["priority"],
            "sync": src["sync"],
            "default_enabled": src["default_enabled"],
            "architectures": src["architectures"],
            "urls": {
                arch: index_urls(src, arch) for arch in src["architectures"]
            },
            "key_fingerprint": src["key_fingerprint"],
            "allowed_dependencies": src["allowed_dependencies"],
            "upstream": src.get("upstream", {}),
            "policy": src.get("policy", {}),
            "notes": src.get("notes", ""),
            "verified": metadatas.get(sid, {}),
        }
    return {
        "schema": 1,
        "updated": doc.get("updated", ""),
        "repo_metapackages": doc.get("repo_metapackages", {}),
        "sources": rows,
        "failures": list(failures or []),
    }


def cmd_validate(args: argparse.Namespace) -> int:
    doc = load_config(args.config, check_keys=True)
    print(f"config OK: {len(doc['sources'])} fuentes "
          f"({sum(1 for s in doc['sources'].values() if s['sync'])} sync=true)")
    for sid, src in sorted(doc["sources"].items()):
        key = source_key_path(src, Path(args.config) if args.config else None)
        fpr = verify_key_file(key, src["key_fingerprint"])
        print(f"  {sid}: {src['format']} {src['abi']} prioridad={src['priority']} "
              f"sync={src['sync']} clave={fpr[:16]}…")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    doc = load_config(args.config)
    inv = inventory_document(doc, include_disabled=args.include_disabled)
    if args.json:
        print(json.dumps(inv, indent=2, sort_keys=True))
        return 0
    print(f"{'fuente':28} {'fmt':7} {'abi':10} {'trust':11} {'sync':5} "
          f"{'def':5} {'prio':4} arq")
    for sid, src in sorted(doc["sources"].items()):
        if not args.include_disabled and not src["sync"]:
            continue
        print(f"{sid:28} {src['format']:7} {src['abi']:10} "
              f"{src['trust']:11} {str(src['sync']):5} "
              f"{str(src['default_enabled']):5} {src['priority']:4} "
              f"{','.join(src['architectures'])}")
    return 0


def cmd_index_url(args: argparse.Namespace) -> int:
    doc = load_config(args.config)
    sid = resolve_alias(doc, args.source)
    if sid is None:
        raise SourceError(f"fuente desconocida: {args.source}")
    urls = index_urls(source_meta(doc, sid), args.arch)
    if args.json:
        print(json.dumps({"source": sid, "arch": args.arch, "urls": urls},
                         sort_keys=True))
    else:
        for key in ("index", "inrelease", "sig"):
            if key in urls:
                print(f"{key}={urls[key]}")
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    doc = load_config(args.config)
    sid = resolve_alias(doc, args.source)
    if sid is None:
        raise SourceError(f"fuente desconocida: {args.source}")
    meta = fetch_source(doc, sid, args.arch, Path(args.out_dir),
                        Path(args.config) if args.config else None,
                        verify=not args.no_verify,
                        include_disabled=args.include_disabled,
                        timeout=args.timeout)
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


def cmd_fetch_all(args: argparse.Namespace) -> int:
    doc = load_config(args.config)
    cfg_path = Path(args.config) if args.config else None
    out = Path(args.out_dir)
    arches = [args.arch] if args.arch else list(SUPPORTED_ARCHES)
    metas: list[dict] = []
    failures: list[dict] = []
    attempted: list[tuple[str, str]] = []
    for sid, src in sorted(doc["sources"].items()):
        if not src["sync"] and not args.all:
            continue
        for arch in arches:
            if arch not in src["architectures"]:
                continue
            attempted.append((sid, arch))
            try:
                meta = fetch_source(doc, sid, arch, out, cfg_path,
                                    verify=not args.no_verify,
                                    include_disabled=args.all,
                                    timeout=args.timeout,
                                    count_packages=True)
                metas.append(meta)
                print(f"OK {sid} {arch}: {meta['packages']} paquetes "
                      f"snapshot={meta['snapshot'][:12]}…", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001
                failures.append({"source": sid, "arch": arch,
                                 "error": str(exc)})
                print(f"FALLO {sid} {arch}: {exc}", file=sys.stderr)
    # Inventario coherente: incluye los metadatos actuales y, si una fuente
    # falló o no se re-descargó, conserva los de su snapshot previo en disco.
    by_key = {(m["source"], m["arch"]): m for m in metas}
    for sid, arch in attempted:
        if (sid, arch) in by_key:
            continue
        old_path = out / sid / arch / "meta.json"
        if old_path.is_file():
            try:
                old = json.loads(old_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if old.get("source") == sid and old.get("arch") == arch:
                by_key[(sid, arch)] = old
    inventory_metas = [by_key[k] for k in sorted(by_key)]
    if inventory_metas or args.inventory_out:
        inv_path = Path(args.inventory_out) if args.inventory_out else (
            out / "inventory.json")
        inv_doc = inventory_document(doc, inventory_metas, failures=failures)
        _atomic_write_text(
            inv_path, json.dumps(inv_doc, indent=2, sort_keys=True) + "\n")
        print(f"inventario: {inv_path}", file=sys.stderr)
    if failures:
        print(f"{len(failures)} fuente(s) fallaron", file=sys.stderr)
        return 1
    return 0


def cmd_snapshot_id(args: argparse.Namespace) -> int:
    meta_path = Path(args.meta)
    try:
        text = meta_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SourceError(f"no se pudo leer {meta_path}: {exc}") from exc
    meta = _strict_json_loads(text, str(meta_path))
    if not isinstance(meta, dict):
        raise SourceError(f"{meta_path}: meta.json debe ser un objeto JSON")
    print(snapshot_id(meta))
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    doc = load_config(args.config)
    metas = []
    for meta_path in sorted(Path(args.meta_dir).glob("*/*/meta.json")):
        try:
            text = meta_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SourceError(f"no se pudo leer {meta_path}: {exc}") from exc
        meta = _strict_json_loads(text, str(meta_path))
        if not isinstance(meta, dict):
            raise SourceError(
                f"{meta_path}: meta.json debe ser un objeto JSON")
        metas.append(meta)
    inv = inventory_document(doc, metas)
    text = json.dumps(inv, indent=2, sort_keys=True) + "\n"
    if args.out:
        _atomic_write_text(Path(args.out), text)
    else:
        print(text, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("validate", help="valida config, claves y fingerprints")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("list", help="lista fuentes declarativas")
    p.add_argument("--json", action="store_true")
    p.add_argument("--include-disabled", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("index-url", help="imprime URL de índice/InRelease/firma")
    p.add_argument("--source", required=True)
    p.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_index_url)

    p = sub.add_parser("fetch", help="descarga y verifica un índice")
    p.add_argument("--source", required=True)
    p.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--include-disabled", action="store_true")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("--timeout", type=float, default=60.0)
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("fetch-all", help="descarga y verifica varias fuentes")
    p.add_argument("--arch", choices=SUPPORTED_ARCHES)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--all", action="store_true",
                   help="incluye fuentes sync=false (inventario)")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("--timeout", type=float, default=60.0)
    p.add_argument("--inventory-out")
    p.set_defaults(func=cmd_fetch_all)

    p = sub.add_parser("snapshot-id", help="id de snapshot de meta.json")
    p.add_argument("--meta", required=True)
    p.set_defaults(func=cmd_snapshot_id)

    p = sub.add_parser("inventory", help="agrega metadatos descargados")
    p.add_argument("--meta-dir", required=True)
    p.add_argument("--out")
    p.set_defaults(func=cmd_inventory)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except SourceError as exc:
        print(f"repo-sources: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
