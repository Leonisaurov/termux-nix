#!/usr/bin/env python3
"""Análisis de alcanzabilidad (solo dry-run) de la binary cache publicada.

Calcula el cierre transitivo de referencias (`References:`) desde un conjunto
explícito de raíces protegidas y clasifica cada store path y cada NAR/assets
del inventario. **No borra nada y no implementa ningún modo de borrado**: la
única forma de ejecución es el informe JSON de dry-run.

Raíces protegidas (fail-closed si una raíz no se puede resolver):
  --pin FILE               manifiesto de pin (pins/<nombre>.json); protege sus
                           snapshots por arquitectura, sus assets de flake
                           (`snapshots.*.flake.url`), el tarball agregador
                           (`aggregator.url`), los `assets` declarados y los
                           assets `catalog-snapshots/...` que correspondan. Un
                           pin solo-agregador (sin snapshots) es válido y
                           protege su asset agregador.
  --snapshot SID|FILE      ID de snapshot o JSON (`snapshot.json` /
                           `snapshots-<arch>.json`); protege los índices
                           narinfo asociados por `sid`.
  --lockfile FILE          `flake.lock`; protege los snapshots y store paths
                           que aparecen en sus nodos.
  --release-manifest FILE  JSON de release (schema 1: `storePaths`, `assets`,
                           `snapshots`); protege esas raíces.
  --aggregator FILE        `termux-multiarch-latest.json` o
                           `remote-flake.json` (schema 1, inputs x86_64/aarch64
                           con `flake.url`, `tarball.url` opcional y `assets`
                           opcionales); protege los snapshots de sus inputs y
                           los assets de `tarball.url` (si existe),
                           `inputs.<arch>.flake.url` y `assets` declarados.
  --root STORE_PATH        store path concreto (repetible).

Entradas:
  --index PATH             índice narinfo repetible: directorio con `*.narinfo`,
                           tar(`.tar`/`.tar.gz`/`.tgz`) con narinfos (los
                           `own-catalog.tsv` se ignoran y se reportan), o JSON
                           equivalente (`{"schema":1,"paths":{...}}`, con
                           `StorePath`/`store_path`, `URL`/`url`,
                           `References`/`references`, ...). Si el nombre o el
                           JSON declara un `sid` de 64 hex, ese índice queda
                           asociado al snapshot. Los tar se leen en streaming
                           con límites anti-DoS (100000 miembros, 16 MiB por
                           miembro, 512 MiB declarados totales y 512 MiB
                           descomprimidos); las cabeceras especiales PAX
                           (`x`/`g`) y GNU longname/longlink (`L`/`K`) se
                           validan antes de leer su payload (máx. 64 KiB,
                           máx. 512 records PAX, clave ≤128 B y valor
                           ≤16 KiB) y se rechazan miembros sparse GNU
                           (`S`/`GNUTYPE_SPARSE` y claves `GNU.sparse.*`).
  --assets FILE            inventario COMPLETO de assets publicados del Release
                           (una línea por asset: NARs `nar-<arch>-<run>-<shard>/...`
                           y metadata `catalog-snapshots/...`: flake, snapshot,
                           narinfo-index, tarball agregador, pins, etc.). Es
                           fail-closed: cualquier asset protegido por una raíz
                           que no aparezca en el inventario aborta. Un fichero
                           solo con NARs (`published-assets.txt` que omita
                           `catalog-snapshots/...`) NO es válido. El inventario
                           es además el universo de NARs candidatos a huérfano.

Salida JSON determinista por stdout y, si se indica, `--report FILE`:
  - `store_paths`: estado (`protected` si es semilla directa de una raíz,
    `reachable` si se alcanza transitivamente, `unreachable` si no) y
    `protected_by` con los IDs de las raíces que lo alcanzan;
  - `nars`: estado (`protected` por asset de release, `reachable` por un store
    path protegido/alcanzable, `unreachable` si solo lo referencia un store
    path no alcanzable, `candidate-orphan` si el inventario lo declara y
    ningún narinfo lo referencia);
  - `candidates`: lista ordenada de candidatos (NARs `unreachable`/
    `candidate-orphan` y store paths `unreachable`) con hashes conocidos;
  - `hashes`: sha256 del listado de candidatos y del informe.

Fail-closed: metadatos ausentes/corruptos/claves desconocidas, referencias
colgantes, assets de raíces protegidas ausentes del inventario, o ausencia de
raíces/índices => error y código de salida 2, sin escribir `--report` ni
emitir lista de candidatos.

Uso:
  cache-reachability.py --index PATH... --assets FILE \\
      (--pin FILE | --snapshot SID|JSON | --lockfile FILE |
       --release-manifest FILE | --aggregator FILE | --root STORE_PATH)... \\
      [--dry-run] [--report FILE]
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import lzma
import re
import sys
import tarfile
import zlib
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import remote_flake_lib as rfl  # noqa: E402

ARCHES = ("x86_64", "aarch64")
SID_RE = re.compile(r"^[0-9a-f]{64}$")
ANY_SID_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
FLAKE_SID_RE = re.compile(r"flake-(x86_64|aarch64)-([0-9a-f]{64})")
STORE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9._-])(/[^\s\"']*/store/[0-9A-Za-z]+-[A-Za-z0-9._+-]+)")

NARINFO_KEYS = {
    "StorePath", "URL", "Compression", "FileHash", "FileSize", "NarHash",
    "NarSize", "References", "Deriver", "Sig", "CA",
}
JSON_INDEX_KEYS = {"schema", "snapshot", "arch", "paths"}
JSON_ENTRY_KEYS = {
    "StorePath", "store_path", "URL", "url", "References", "references",
    "FileHash", "file_hash", "NarHash", "nar_hash", "NarSize", "nar_size",
    "FileSize", "file_size", "Compression", "Deriver", "Sig", "sig", "CA",
}
PIN_KEYS = {"schema", "pin", "description", "created", "expires",
            "snapshots", "aggregator"}
PIN_SNAP_KEYS = {"snapshot", "flake", "assets"}
PIN_FLAKE_KEYS = {"sha256", "size", "narHash", "url"}
PIN_AGG_KEYS = {"id", "sha256", "size", "narHash", "url"}
SNAPSHOT_DOC_KEYS = {"schema", "arch", "snapshot", "generated", "components",
                     "assets"}
SNAPSHOT_INDEX_KEYS = {"schema", "arch", "retention", "note", "pins",
                       "aggregators", "snapshots"}
SNAPSHOT_ENTRY_KEYS = {"snapshot", "arch", "generated", "components", "assets",
                       "release"}
LOCKFILE_KEYS = {"nodes", "root", "version"}
RELEASE_KEYS = {"schema", "release", "arch", "generated", "storePaths",
                "assets", "snapshots"}
AGG_KEYS = {"schema", "name", "id", "generated", "tarball", "inputs",
            "lock_version", "assets"}
AGG_STATE_KEYS = {"schema", "arch", "snapshot", "generated", "flake",
                  "assets"}
AGG_FLAKE_KEYS = {"sha256", "size", "narHash", "url"}
AGG_TARBALL_KEYS = {"url", "name", "sha256", "size", "narHash"}

# Límites anti-DoS al leer índices tar/gzip (fail-closed si se exceden).
MAX_TAR_MEMBERS = 100_000
MAX_MEMBER_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = 512 * 1024 * 1024
# Cabeceras especiales PAX/GNU y records PAX (anti-amplificación).
MAX_SPECIAL_HEADER_BYTES = 64 * 1024
MAX_PAX_RECORDS = 512
MAX_PAX_KEY_LEN = 128
MAX_PAX_VALUE_LEN = 16 * 1024
# Profundidad máxima del recorrido iterativo de flake.lock.
MAX_LOCK_DEPTH = 512


class LimitedReader:
    """Lector con contador y tope global de bytes descomprimidos.

    Envuelve el flujo ya descomprimido (gzip o fichero plano) que consume
    tarfile. Cuenta lecturas y saltos hacia delante; si se supera el tope
    lanza ReachabilityError antes de seguir descomprimiendo/leyendo.
    """

    def __init__(self, fileobj, limit: int, label: str):
        self._file = fileobj
        self._limit = limit
        self._consumed = 0
        self._label = label

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._file.tell()

    def _account(self, amount: int) -> None:
        if amount <= 0:
            return
        self._consumed += amount
        if self._consumed > self._limit:
            raise ReachabilityError(
                f"{self._label}: flujo tar descomprimido excede "
                f"{self._limit} bytes; abortado")

    def read(self, size=-1) -> bytes:
        remaining = self._limit - self._consumed
        if size is None or size < 0:
            size = remaining + 1
        else:
            size = min(size, remaining + 1)
        if size <= 0:
            size = 1
        data = self._file.read(size)
        self._account(len(data))
        return data

    def readinto(self, buffer) -> int:
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_END:
            return self._file.seek(offset, whence)
        current = self._file.tell()
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = current + offset
        else:
            raise ValueError(f"whence inválido: {whence}")
        if target > current:
            self._account(target - current)
        return self._file.seek(offset, whence)

    def close(self) -> None:
        self._file.close()


class _PrefixedStream:
    """Flujo que sirve un prefijo ya leído y luego delega en el original.

    Permite validar el payload PAX antes de entregárselo a `tarfile` sin
    perder la posición ni la continuación del archivo.
    """

    def __init__(self, prefix: bytes, fileobj, base_pos: int):
        self._prefix = prefix
        self._offset = 0
        self._file = fileobj
        self._base = base_pos

    def __getattr__(self, name):
        return getattr(self._file, name)

    def read(self, size=-1):
        if self._offset < len(self._prefix):
            remaining = len(self._prefix) - self._offset
            if size is None or size < 0:
                data = self._prefix[self._offset:]
                self._offset = len(self._prefix)
                return data + self._file.read(-1)
            take = min(size, remaining)
            data = self._prefix[self._offset:self._offset + take]
            self._offset += take
            if size > take:
                return data + self._file.read(size - take)
            return data
        return self._file.read(size)

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def tell(self):
        if self._offset < len(self._prefix):
            return self._base + self._offset
        return self._file.tell()

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_END:
            return self._file.seek(offset, whence)
        current = self.tell()
        target = offset if whence == io.SEEK_SET else current + offset
        if self._base <= target <= self._base + len(self._prefix):
            self._offset = target - self._base
            return target
        self._offset = len(self._prefix)
        return self._file.seek(target, io.SEEK_SET)


class SafeTarInfo(tarfile.TarInfo):
    """TarInfo que valida cabeceras especiales antes de leer su payload.

    En Python estándar `_proc_pax`/`_proc_gnulong`/`_proc_sparse` viven en
    `TarInfo` (no en `TarFile`); se sobreescriben aquí y
    `SafeTarFile.tarinfo = SafeTarInfo` los usa para todo el flujo de
    `next()`. Los índices narinfo no usan sparse: se rechaza siempre.
    """

    def _check_special_size(self, tf, allowed_types: tuple[bytes, ...],
                            limit: int) -> None:
        label = getattr(tf, "_reach_label", "tar")
        if self.type not in allowed_types:
            raise ReachabilityError(
                f"{label}: tipo de cabecera especial inesperado: "
                f"{self.type!r}")
        if self.size < 0 or self.size > limit:
            raise ReachabilityError(
                f"{label}: cabecera tar especial {self.type!r} de "
                f"{self.size} bytes excede el límite de "
                f"{limit} bytes; abortado")

    def _validate_pax_buffer(self, tf, buf: bytes) -> None:
        label = getattr(tf, "_reach_label", "tar")
        pos = 0
        records = 0
        while pos < len(buf) and buf[pos] != 0:
            records += 1
            if records > MAX_PAX_RECORDS:
                raise ReachabilityError(
                    f"{label}: cabecera PAX con más de "
                    f"{MAX_PAX_RECORDS} records; abortado")
            space = buf.find(b" ", pos, min(len(buf), pos + 32))
            if space < 0:
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (sin longitud)")
            try:
                length = int(buf[pos:space])
            except ValueError:
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (longitud)")
            if length < 5 or pos + length > len(buf):
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (longitud fuera)")
            end = pos + length
            if buf[end - 1:end] != b"\n":
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (sin nueva línea)")
            body = buf[space + 1:end - 1]
            if b"=" not in body:
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (sin '=')")
            key, value = body.split(b"=", 1)
            if not key:
                raise ReachabilityError(
                    f"{label}: cabecera PAX corrupta (clave vacía)")
            if len(key) > MAX_PAX_KEY_LEN:
                raise ReachabilityError(
                    f"{label}: clave PAX de {len(key)} bytes excede "
                    f"{MAX_PAX_KEY_LEN} bytes; abortado")
            if key.startswith(b"GNU.sparse"):
                raise ReachabilityError(
                    f"{label}: cabecera PAX con clave sparse "
                    f"{key.decode('ascii', 'replace')!r} no soportada; "
                    "abortado")
            if len(value) > MAX_PAX_VALUE_LEN:
                raise ReachabilityError(
                    f"{label}: valor PAX de {len(value)} bytes excede "
                    f"{MAX_PAX_VALUE_LEN} bytes; abortado")
            pos = end

    def _proc_pax(self, tf):
        self._check_special_size(
            tf, (tarfile.XHDTYPE, tarfile.XGLTYPE,
                 tarfile.SOLARIS_XHDTYPE), MAX_SPECIAL_HEADER_BYTES)
        fileobj = tf.fileobj
        aligned = self._block(self.size)
        if aligned > MAX_SPECIAL_HEADER_BYTES + 512:
            raise ReachabilityError(
                f"{getattr(tf, '_reach_label', 'tar')}: cabecera PAX de "
                f"{aligned} bytes excede el límite; abortado")
        buf = fileobj.read(aligned)
        if len(buf) != aligned:
            raise tarfile.ReadError("unexpected end of data")
        self._validate_pax_buffer(tf, buf)
        base_pos = fileobj.tell() - aligned
        tf.fileobj = _PrefixedStream(buf, fileobj, base_pos)
        try:
            result = super()._proc_pax(tf)
        finally:
            tf.fileobj = fileobj
        # Defensa en profundidad tras super(): ninguna clave sparse aplicada.
        for key in tf.pax_headers:
            if str(key).startswith("GNU.sparse"):
                raise ReachabilityError(
                    f"{getattr(tf, '_reach_label', 'tar')}: PAX con clave "
                    f"sparse {key!r} no soportada; abortado")
        if getattr(result, "sparse", None):
            raise ReachabilityError(
                f"{getattr(tf, '_reach_label', 'tar')}: miembro sparse "
                "detectado tras PAX; abortado")
        return result

    def _proc_gnulong(self, tf):
        self._check_special_size(
            tf, (tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK),
            MAX_SPECIAL_HEADER_BYTES)
        return super()._proc_gnulong(tf)

    def _proc_sparse(self, tf):
        raise ReachabilityError(
            f"{getattr(tf, '_reach_label', 'tar')}: miembro tar sparse "
            "(tipo S/GNUTYPE_SPARSE) no soportado en índices narinfo; "
            "abortado")

    def _proc_gnusparse_00(self, next_member, raw_headers):
        raise ReachabilityError(
            "cabecera PAX sparse GNU.sparse.offset/numbytes no soportada; "
            "abortado")

    def _proc_gnusparse_01(self, next_member, pax_headers):
        raise ReachabilityError(
            "cabecera PAX sparse GNU.sparse.map no soportada; abortado")

    def _proc_gnusparse_10(self, next_member, pax_headers, tf):
        raise ReachabilityError(
            "cabecera PAX sparse GNU.sparse.major/minor no soportada; "
            "abortado")


class SafeTarFile(tarfile.TarFile):
    tarinfo = SafeTarInfo

    def __init__(self, *args, reach_label: str = "tar", **kwargs):
        # TarFile.__init__ llama a next() para el primer miembro; la etiqueta
        # debe existir antes de validar una posible cabecera PAX/GNU.
        self._reach_label = reach_label
        super().__init__(*args, **kwargs)


class ReachabilityError(ValueError):
    """Error de metadatos/entrada; siempre aborta sin emitir candidatos."""


def _require_dict(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise ReachabilityError(f"{label}: se esperaba un objeto JSON")
    return value


def _check_keys(obj: dict, allowed: set[str], label: str) -> None:
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ReachabilityError(
            f"{label}: claves desconocidas: {', '.join(unknown)}")


def _is_sid(value: str) -> bool:
    return isinstance(value, str) and bool(SID_RE.match(value))


def _load_json_file(path: Path, label: str):
    if not path.is_file():
        raise ReachabilityError(f"{label}: no existe el fichero {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except RecursionError as exc:
        raise ReachabilityError(
            f"{label}: JSON demasiado anidado {path}: {exc}")
    except Exception as exc:
        raise ReachabilityError(f"{label}: JSON ilegible {path}: {exc}")


def _asset_key_from_url(url: str) -> str:
    marker = "/releases/download/"
    if marker in url:
        return url.split(marker, 1)[1].strip("/")
    return url.strip()


def _normalize_asset_entry(entry: str) -> str:
    entry = entry.strip()
    if not entry:
        raise ReachabilityError("asset vacío en el inventario")
    return _asset_key_from_url(entry)


def _validated_asset_url(url, label: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ReachabilityError(f"{label}: URL ausente o vacía")
    value = url.strip()
    if not value.startswith(("https://", "http://", "file://")):
        raise ReachabilityError(f"{label}: URL inválida: {value!r}")
    key = _asset_key_from_url(value)
    if not key:
        raise ReachabilityError(f"{label}: URL sin asset: {value!r}")
    return key


def _declared_assets(value, label: str,
                     inventory: set[str] | None = None,
                     default_release: str = "catalog-snapshots") -> set[str]:
    """Normaliza `assets` declarados en pin/snapshot (lista o dict).

    Los valores pueden ser URL de Release, `tag/name` o un nombre suelto del
    Release indicado por la entrada (`release`, default catalog-snapshots;
    formato de `snapshots-<arch>.json`).
    """
    if not isinstance(default_release, str) or not re.fullmatch(
            r"[A-Za-z0-9._-]+", default_release):
        raise ReachabilityError(
            f"{label}: release inválido: {default_release!r}")
    if value is None:
        return set()
    if isinstance(value, dict):
        raw = list(value.values())
    elif isinstance(value, list):
        raw = value
    else:
        raise ReachabilityError(f"{label}: assets debe ser lista u objeto")
    result: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ReachabilityError(f"{label}: asset inválido: {item!r}")
        s = item.strip()
        if "/releases/download/" in s or s.startswith(
                ("http://", "https://", "file://")):
            key = _asset_key_from_url(s)
        elif "/" in s:
            key = s.strip("/")
        elif inventory is not None and f"{default_release}/{s}" in inventory:
            key = f"{default_release}/{s}"
        elif inventory is not None and s in inventory:
            key = s
        elif inventory is not None and f"catalog-snapshots/{s}" in inventory:
            key = f"catalog-snapshots/{s}"
        else:
            key = f"{default_release}/{s}"
        result.add(key)
    return result


def _store_hash(store_path: str, label: str) -> str:
    if not isinstance(store_path, str) or not store_path:
        raise ReachabilityError(f"{label}: StorePath ausente")
    if not store_path.startswith("/") or "/" not in store_path:
        raise ReachabilityError(f"{label}: StorePath no absoluto: {store_path!r}")
    base = store_path.rsplit("/", 1)[-1]
    if "-" not in base:
        raise ReachabilityError(f"{label}: StorePath sin hash/nombre: {store_path!r}")
    return base.split("-", 1)[0]


def _parse_narinfo(text: str, label: str) -> dict:
    info: dict = {"references": [], "sig": []}
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        if ":" not in raw:
            raise ReachabilityError(f"{label}:{lineno}: línea corrupta")
        key, rest = raw.split(":", 1)
        key = key.strip()
        value = rest.strip()
        if not key:
            raise ReachabilityError(f"{label}:{lineno}: clave vacía")
        if key not in NARINFO_KEYS:
            raise ReachabilityError(
                f"{label}:{lineno}: clave desconocida {key!r}")
        if key == "References":
            if key in seen:
                raise ReachabilityError(f"{label}:{lineno}: References duplicado")
            seen.add(key)
            info["references"] = sorted({r for r in value.split() if r})
        elif key == "Sig":
            info["sig"].append(value)
        else:
            if key in seen:
                raise ReachabilityError(f"{label}:{lineno}: {key} duplicado")
            seen.add(key)
            info[key] = value
    store_path = info.get("StorePath", "")
    if not store_path:
        raise ReachabilityError(f"{label}: falta StorePath")
    _store_hash(store_path, label)
    if not info.get("URL"):
        raise ReachabilityError(f"{label}: falta URL")
    return info


def _narinfo_record(info: dict, label: str, hash_part: str | None = None) -> dict:
    store_path = info["StorePath"]
    computed = _store_hash(store_path, label)
    if hash_part is not None and hash_part != computed:
        raise ReachabilityError(
            f"{label}: narinfo {hash_part!r} no coincide con StorePath "
            f"{store_path!r}")
    refs = info.get("references") or info.get("References") or []
    if isinstance(refs, str):
        refs = refs.split()
    if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
        raise ReachabilityError(f"{label}: References inválido")
    file_hash = info.get("FileHash", info.get("file_hash", "")) or ""
    nar_hash = info.get("NarHash", info.get("nar_hash", "")) or ""
    url = info.get("URL", info.get("url", ""))
    if not isinstance(url, str) or not url.strip():
        raise ReachabilityError(f"{label}: URL ausente/vacía")
    return {
        "store_path": store_path,
        "hash": computed,
        "url": url.strip(),
        "references": sorted({r for r in refs if r}),
        "file_hash": str(file_hash).strip(),
        "nar_hash": str(nar_hash).strip(),
    }


def _load_json_index(path: Path, label: str) -> dict:
    doc = _load_json_file(path, label)
    doc = _require_dict(doc, label)
    _check_keys(doc, JSON_INDEX_KEYS, label)
    if doc.get("schema") != 1:
        raise ReachabilityError(
            f"{label}: schema desconocido: {doc.get('schema')!r}")
    sid = doc.get("snapshot")
    if sid is not None and not _is_sid(sid):
        raise ReachabilityError(f"{label}: snapshot inválido: {sid!r}")
    arch = doc.get("arch")
    if arch is not None and arch not in ARCHES:
        raise ReachabilityError(f"{label}: arch inválido: {arch!r}")
    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ReachabilityError(f"{label}: índice JSON vacío o sin paths")
    records = []
    for key, entry in sorted(paths.items()):
        elabel = f"{label}:{key}"
        entry = _require_dict(entry, elabel)
        _check_keys(entry, JSON_ENTRY_KEYS, elabel)
        if "StorePath" in entry and "store_path" in entry:
            raise ReachabilityError(f"{elabel}: StorePath/store_path duplicado")
        if "URL" in entry and "url" in entry:
            raise ReachabilityError(f"{elabel}: URL/url duplicado")
        info = dict(entry)
        if "store_path" in info:
            info["StorePath"] = info.pop("store_path")
        if "url" in info:
            info["URL"] = info.pop("url")
        if "references" in info:
            info["references"] = info.pop("references")
        if "file_hash" in info:
            info["FileHash"] = info.pop("file_hash")
        if "nar_hash" in info:
            info["NarHash"] = info.pop("nar_hash")
        info.pop("nar_size", None)
        info.pop("file_size", None)
        info.pop("Compression", None)
        info.pop("Deriver", None)
        info.pop("CA", None)
        sig = info.pop("Sig", info.pop("sig", None))
        if sig is not None and not isinstance(sig, (str, list)):
            raise ReachabilityError(f"{elabel}: Sig inválido")
        if "StorePath" not in info:
            raise ReachabilityError(f"{elabel}: falta StorePath")
        if "URL" not in info:
            raise ReachabilityError(f"{elabel}: falta URL")
        records.append(_narinfo_record(info, elabel))
    return {
        "sid": sid,
        "arch": arch,
        "records": records,
        "ignored": [],
    }


def _sid_from_name(name: str, label: str) -> str | None:
    found = sorted(set(ANY_SID_RE.findall(name)))
    if len(found) > 1:
        raise ReachabilityError(
            f"{label}: varios ids de snapshot en el nombre: {found}")
    return found[0] if found else None


def _load_index(path: Path, label: str) -> dict:
    if not path.exists():
        raise ReachabilityError(f"{label}: no existe {path}")
    if path.is_dir():
        infos = sorted(path.glob("*.narinfo"))
        ignored = []
        own = path / "own-catalog.tsv"
        if own.is_file():
            ignored.append("own-catalog.tsv")
        if not infos:
            raise ReachabilityError(f"{label}: índice vacío (sin narinfos)")
        records = []
        for p in infos:
            try:
                text = p.read_text(encoding="utf-8")
            except Exception as exc:
                raise ReachabilityError(f"{label}/{p.name}: ilegible: {exc}")
            info = _parse_narinfo(text, f"{label}/{p.name}")
            records.append(_narinfo_record(info, f"{label}/{p.name}", p.stem))
        return {
            "sid": _sid_from_name(path.name, label),
            "arch": next((a for a in ARCHES if a in path.name), None),
            "records": records,
            "ignored": ignored,
        }
    if path.suffix == ".json":
        res = _load_json_index(path, label)
        return res
    if path.name.endswith((".tar", ".tar.gz", ".tgz")):
        records = []
        ignored = []
        seen_names: set[str] = set()
        member_count = 0
        total_bytes = 0
        raw_stream = None
        try:
            if path.name.endswith((".tar.gz", ".tgz")):
                raw_stream = gzip.open(path, "rb")
            else:
                raw_stream = open(path, "rb")
            limited = LimitedReader(
                raw_stream, MAX_DECOMPRESSED_BYTES, label)
            tf = SafeTarFile(
                fileobj=limited, mode="r", reach_label=label)
            with tf:
                # Iteración en streaming: nunca getmembers() (descomprimiría
                # el tar completo). Los límites se validan antes de leer.
                for member in tf:
                    member_count += 1
                    if member_count > MAX_TAR_MEMBERS:
                        raise ReachabilityError(
                            f"{label}: tar con más de {MAX_TAR_MEMBERS} "
                            "miembros; abortado")
                    if member.size < 0 or member.size > MAX_MEMBER_BYTES:
                        raise ReachabilityError(
                            f"{label}: miembro {member.name!r} de "
                            f"{member.size} bytes excede el límite de "
                            f"{MAX_MEMBER_BYTES} bytes; abortado")
                    total_bytes += member.size
                    if total_bytes > MAX_TOTAL_BYTES:
                        raise ReachabilityError(
                            f"{label}: tar excede {MAX_TOTAL_BYTES} bytes "
                            "declarados; abortado")
                    if not member.isfile():
                        continue
                    base = Path(member.name).name
                    if base == "own-catalog.tsv":
                        ignored.append("own-catalog.tsv")
                        continue
                    if not base.endswith(".narinfo"):
                        continue
                    if base in seen_names:
                        raise ReachabilityError(
                            f"{label}: narinfo duplicado en tar: {base}")
                    seen_names.add(base)
                    fh = tf.extractfile(member)
                    if fh is None:
                        raise ReachabilityError(
                            f"{label}: no se pudo leer {member.name}")
                    raw = fh.read(MAX_MEMBER_BYTES + 1)
                    if len(raw) > MAX_MEMBER_BYTES:
                        raise ReachabilityError(
                            f"{label}/{member.name}: miembro excede "
                            f"{MAX_MEMBER_BYTES} bytes; abortado")
                    try:
                        text = raw.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        raise ReachabilityError(
                            f"{label}/{member.name}: ilegible: {exc}")
                    info = _parse_narinfo(text, f"{label}/{member.name}")
                    records.append(_narinfo_record(
                        info, f"{label}/{member.name}",
                        Path(base).stem))
        except (tarfile.TarError, EOFError, zlib.error, lzma.LZMAError,
                OSError) as exc:
            raise ReachabilityError(f"{label}: tar ilegible {path}: {exc}")
        finally:
            if raw_stream is not None:
                raw_stream.close()
        if not records:
            raise ReachabilityError(f"{label}: índice vacío (sin narinfos)")
        records.sort(key=lambda r: r["store_path"])
        sid = _sid_from_name(path.name, label)
        return {
            "sid": sid,
            "arch": next((a for a in ARCHES if a in path.name), None),
            "records": records,
            "ignored": ignored,
        }
    raise ReachabilityError(f"{label}: formato de índice no soportado: {path}")


def _load_inventory(files: list[Path]) -> set[str] | None:
    if not files:
        return None
    inventory: set[str] = set()
    for path in files:
        if not path.is_file():
            raise ReachabilityError(f"inventario: no existe {path}")
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except Exception as exc:
            raise ReachabilityError(f"inventario ilegible {path}: {exc}")
        for line in lines:
            if line.strip():
                inventory.add(_normalize_asset_entry(line))
    return inventory


def _validate_pin(path: Path, label: str) -> dict:
    doc = _require_dict(_load_json_file(path, label), label)
    _check_keys(doc, PIN_KEYS, label)
    try:
        rfl.validate_pin(doc)
    except rfl.FlakeError as exc:
        raise ReachabilityError(f"{label}: pin inválido: {exc}")
    snaps = doc.get("snapshots") or {}
    for arch, entry in snaps.items():
        elabel = f"{label}:{arch}"
        entry = _require_dict(entry, elabel)
        _check_keys(entry, PIN_SNAP_KEYS, elabel)
        flake = _require_dict(entry.get("flake"), f"{elabel}.flake")
        _check_keys(flake, PIN_FLAKE_KEYS, f"{elabel}.flake")
        _declared_assets(entry.get("assets"), elabel)
    agg = doc.get("aggregator")
    if agg is not None:
        agg = _require_dict(agg, f"{label}:aggregator")
        _check_keys(agg, PIN_AGG_KEYS, f"{label}:aggregator")
    # rfl.validate_pin ya exige snapshots o aggregator; un pin solo-agregador
    # es válido y protege el asset de `aggregator.url`.
    if not snaps and agg is None:  # pragma: no cover - ya lo valida rfl
        raise ReachabilityError(f"{label}: pin sin snapshots ni aggregator")
    return doc


def _snapshot_sids_from_value(
        value: str, label: str,
        inventory: set[str] | None = None) -> list[dict]:
    """Devuelve [{sid, arch, assets}] para un ID o JSON snapshot/histórico."""
    if _is_sid(value):
        return [{"sid": value, "arch": None, "assets": set()}]
    path = Path(value)
    doc = _load_json_file(path, label)
    doc = _require_dict(doc, label)
    if "snapshot" in doc:
        _check_keys(doc, SNAPSHOT_DOC_KEYS, label)
        if doc.get("schema") != 1:
            raise ReachabilityError(
                f"{label}: schema desconocido: {doc.get('schema')!r}")
        sid = doc.get("snapshot")
        if not _is_sid(sid):
            raise ReachabilityError(f"{label}: snapshot inválido: {sid!r}")
        arch = doc.get("arch")
        if arch is not None and arch not in ARCHES:
            raise ReachabilityError(f"{label}: arch inválido: {arch!r}")
        return [{
            "sid": sid,
            "arch": arch,
            "assets": _declared_assets(doc.get("assets"), label, inventory),
        }]
    if "snapshots" in doc:
        _check_keys(doc, SNAPSHOT_INDEX_KEYS, label)
        if doc.get("schema") != 1:
            raise ReachabilityError(
                f"{label}: schema desconocido: {doc.get('schema')!r}")
        snapshots = doc.get("snapshots")
        if not isinstance(snapshots, list) or not snapshots:
            raise ReachabilityError(f"{label}: lista de snapshots vacía")
        out = []
        for i, entry in enumerate(snapshots):
            elabel = f"{label}:snapshots[{i}]"
            entry = _require_dict(entry, elabel)
            _check_keys(entry, SNAPSHOT_ENTRY_KEYS, elabel)
            sid = entry.get("snapshot")
            if not _is_sid(sid):
                raise ReachabilityError(f"{elabel}: snapshot inválido: {sid!r}")
            arch = entry.get("arch")
            if arch is not None and arch not in ARCHES:
                raise ReachabilityError(f"{elabel}: arch inválido: {arch!r}")
            release = entry.get("release") or "catalog-snapshots"
            if not isinstance(release, str) or not re.fullmatch(
                    r"[A-Za-z0-9._-]+", release):
                raise ReachabilityError(f"{elabel}: release inválido: {release!r}")
            out.append({
                "sid": sid,
                "arch": arch,
                "assets": _declared_assets(
                    entry.get("assets"), elabel, inventory,
                    default_release=release),
            })
        return out
    raise ReachabilityError(
        f"{label}: JSON no reconocido como snapshot/snapshots-<arch>.json")


def _lockfile_roots(path: Path, label: str) -> tuple[set[str], set[str]]:
    doc = _require_dict(_load_json_file(path, label), label)
    _check_keys(doc, LOCKFILE_KEYS, label)
    nodes = doc.get("nodes")
    root = doc.get("root")
    version = doc.get("version")
    if not isinstance(nodes, dict) or not nodes:
        raise ReachabilityError(f"{label}: flake.lock sin nodes")
    if not isinstance(root, str) or root not in nodes:
        raise ReachabilityError(f"{label}: flake.lock con root inválido")
    if not isinstance(version, int) or version <= 0:
        raise ReachabilityError(f"{label}: flake.lock con version inválida")

    sids: set[str] = set()
    paths: set[str] = set()

    # Recorrido iterativo con pila (sin recursión de Python) y límite de
    # profundidad: el anidamiento profundo no puede provocar RecursionError
    # ni un recorrido desbordado; se falla cerrado con ReachabilityError.
    stack: list[tuple[object, int]] = [(nodes, 0)]
    while stack:
        value, depth = stack.pop()
        if depth > MAX_LOCK_DEPTH:
            raise ReachabilityError(
                f"{label}: flake.lock demasiado anidado "
                f"(>{MAX_LOCK_DEPTH} niveles); abortado")
        if isinstance(value, dict):
            for k, v in value.items():
                if k == "snapshot" and isinstance(v, str) and _is_sid(v):
                    sids.add(v)
                if isinstance(v, (dict, list, str)):
                    stack.append((v, depth + 1))
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, (dict, list, str)):
                    stack.append((item, depth + 1))
        elif isinstance(value, str):
            for _arch, sid in FLAKE_SID_RE.findall(value):
                sids.add(sid)
            for match in STORE_PATH_RE.findall(value):
                paths.add(match)
    if not sids and not paths:
        raise ReachabilityError(
            f"{label}: flake.lock sin snapshots ni store paths reconocibles")
    return sids, paths


def _release_roots(path: Path, label: str) -> dict:
    doc = _require_dict(_load_json_file(path, label), label)
    _check_keys(doc, RELEASE_KEYS, label)
    if doc.get("schema") != 1:
        raise ReachabilityError(
            f"{label}: schema desconocido: {doc.get('schema')!r}")
    arch = doc.get("arch")
    if arch is not None and arch not in ARCHES:
        raise ReachabilityError(f"{label}: arch inválido: {arch!r}")
    result = {"sid_arch": [], "store_paths": [], "assets": []}
    snapshots = doc.get("snapshots", [])
    if not isinstance(snapshots, list):
        raise ReachabilityError(f"{label}: snapshots debe ser lista")
    for sid in snapshots:
        if not _is_sid(sid):
            raise ReachabilityError(f"{label}: snapshot inválido: {sid!r}")
        result["sid_arch"].append((sid, arch))
    store_paths = doc.get("storePaths", [])
    if not isinstance(store_paths, list) or any(
            not isinstance(p, str) or not p for p in store_paths):
        raise ReachabilityError(f"{label}: storePaths inválido")
    result["store_paths"] = list(store_paths)
    assets = doc.get("assets", [])
    if not isinstance(assets, list) or any(
            not isinstance(a, str) or not a.strip() for a in assets):
        raise ReachabilityError(f"{label}: assets inválido")
    result["assets"] = [_normalize_asset_entry(a) for a in assets]
    if not result["sid_arch"] and not result["store_paths"] and not result["assets"]:
        raise ReachabilityError(f"{label}: release manifest sin raíces")
    return result


def _aggregator_roots(path: Path, label: str,
                      inventory: set[str] | None = None) -> dict:
    """Devuelve {sids, assets} de un agregador latest/remote-flake.

    - `sids`: [(snapshot, arch)] de inputs x86_64/aarch64 (protegen el
      cierre de cada snapshot en los índices narinfo asociados).
    - `assets`: claves normalizadas de `tarball.url` (si el documento
      incluye `tarball`), `inputs.<arch>.flake.url` y `assets` declarados
      (top-level o por input). `tarball.url` y `flake.url` son obligatorios
      cuando el objeto/estado correspondiente existe; `tarball` es opcional
      para permitir `remote-flake.json` (`['id','inputs','lock_version',
      'schema']`). Fail-closed si `tarball` está presente pero es inválido o
      si falta `flake.url`.
    """
    doc = _require_dict(_load_json_file(path, label), label)
    _check_keys(doc, AGG_KEYS, label)
    if doc.get("schema") != 1:
        raise ReachabilityError(
            f"{label}: schema desconocido: {doc.get('schema')!r}")
    inputs = _require_dict(doc.get("inputs"), f"{label}.inputs")
    if set(inputs) != set(ARCHES):
        raise ReachabilityError(
            f"{label}: inputs debe contener exactamente {ARCHES}")
    assets: set[str] = set()
    tarball = doc.get("tarball")
    if tarball is not None:
        tarball = _require_dict(tarball, f"{label}.tarball")
        _check_keys(tarball, AGG_TARBALL_KEYS, f"{label}.tarball")
        assets.add(_validated_asset_url(
            tarball.get("url"), f"{label}.tarball.url"))
    assets.update(_declared_assets(
        doc.get("assets"), f"{label}.assets", inventory))
    out = []
    for arch in ARCHES:
        state = _require_dict(inputs.get(arch), f"{label}.inputs.{arch}")
        _check_keys(state, AGG_STATE_KEYS, f"{label}.inputs.{arch}")
        flake = _require_dict(state.get("flake"), f"{label}.inputs.{arch}.flake")
        _check_keys(flake, AGG_FLAKE_KEYS, f"{label}.inputs.{arch}.flake")
        try:
            rfl.validate_state(state, arch)
        except rfl.FlakeError as exc:
            raise ReachabilityError(f"{label}.inputs.{arch}: {exc}")
        assets.add(_validated_asset_url(
            flake.get("url"), f"{label}.inputs.{arch}.flake.url"))
        assets.update(_declared_assets(
            state.get("assets"), f"{label}.inputs.{arch}.assets", inventory))
        out.append((state["snapshot"], arch))
    return {"sids": out, "assets": assets}


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def analyze(args) -> dict:
    # 1. Cargar índices y fusionar metadatos (fail-closed ante conflictos).
    # El inventario se carga pronto para normalizar assets declarados en
    # pins/snapshots (nombres sueltos de catalog-snapshots o tag/name).
    inventory = _load_inventory([Path(p) for p in (args.assets or [])])
    indexes = []
    for raw in args.index:
        label = str(raw)
        idx = _load_index(Path(raw), label)
        idx["label"] = label
        indexes.append(idx)
    if not indexes:
        raise ReachabilityError("sin índices narinfo (--index)")

    nodes: dict[str, dict] = {}
    by_basename: dict[str, str] = {}
    by_hash: dict[str, str] = {}
    ignored_entries: list[str] = []
    for idx in indexes:
        label = idx["label"]
        for item in idx.get("ignored") or []:
            ignored_entries.append(f"{label}:{item}")
        for rec in idx["records"]:
            sp = rec["store_path"]
            existing = nodes.get(sp)
            if existing is None:
                nodes[sp] = {
                    "store_path": sp,
                    "hash": rec["hash"],
                    "urls": {rec["url"]},
                    "references": list(rec["references"]),
                    "file_hashes": {rec["file_hash"]} - {""},
                    "nar_hashes": {rec["nar_hash"]} - {""},
                    "sources": {label},
                }
            else:
                if existing["references"] != rec["references"]:
                    raise ReachabilityError(
                        f"metadatos contradictorios para {sp}: References "
                        f"distintas en {sorted(existing['sources'])} y {label}")
                existing["urls"].add(rec["url"])
                if rec["file_hash"]:
                    existing["file_hashes"].add(rec["file_hash"])
                if rec["nar_hash"]:
                    existing["nar_hashes"].add(rec["nar_hash"])
                existing["sources"].add(label)
            base = sp.rsplit("/", 1)[-1]
            h = rec["hash"]
            if base in by_basename and by_basename[base] != sp:
                raise ReachabilityError(f"basename duplicado: {base}")
            by_basename[base] = sp
            if h in by_hash and by_hash[h] != sp:
                raise ReachabilityError(
                    f"hash de store path ambiguo: {h} -> {by_hash[h]} / {sp}")
            by_hash[h] = sp

    # 2. Resolver referencias (fail-closed si alguna no existe en el índice).
    refs_map: dict[str, list[str]] = {}
    for sp, node in nodes.items():
        resolved = []
        for token in node["references"]:
            target = None
            if token in nodes:
                target = token
            else:
                base = token.rsplit("/", 1)[-1]
                if base in by_basename:
                    target = by_basename[base]
                elif "-" not in base and base in by_hash:
                    target = by_hash[base]
            if target is None:
                raise ReachabilityError(
                    f"referencia sin narinfo: {sp} -> {token} "
                    "(metadatos incompletos)")
            if target != sp:
                resolved.append(target)
        refs_map[sp] = sorted(set(resolved))

    sid_indexes: dict[str, list[dict]] = {}
    for idx in indexes:
        if idx.get("sid"):
            sid_indexes.setdefault(idx["sid"], []).append(idx)

    roots: dict[str, dict] = {}

    def add_root(rid: str, kind: str, source: str, **extra) -> dict:
        r = roots.get(rid)
        if r is None:
            r = {"id": rid, "kind": kind, "sources": set(), "sids": set(),
                 "store_paths": set(), "assets": set()}
            roots[rid] = r
        r["sources"].add(source)
        for key in ("sids", "store_paths", "assets"):
            r[key].update(extra.get(key, set()))
        return r

    def resolve_snapshot_sids(sids_with_arch, rid: str, kind: str,
                              source: str) -> None:
        ok = False
        for sid, arch in sids_with_arch:
            matches = sid_indexes.get(sid, [])
            if arch is not None:
                matches = [m for m in matches if not m.get("arch")
                           or m["arch"] == arch]
            if not matches:
                raise ReachabilityError(
                    f"{rid}: snapshot {sid} sin índice narinfo asociado")
            index_paths = {r["store_path"] for m in matches
                           for r in m["records"]}
            add_root(rid + f":sid:{sid}", kind, source,
                     sids={sid}, store_paths=index_paths)
            ok = True
        if not ok:
            raise ReachabilityError(f"{rid}: raíz sin snapshots resueltos")

    def resolve_store_paths(paths, rid: str, kind: str, source: str) -> None:
        resolved = set()
        for sp in paths:
            if sp in nodes:
                resolved.add(sp)
                continue
            base = sp.rsplit("/", 1)[-1]
            if base in by_basename:
                resolved.add(by_basename[base])
                continue
            raise ReachabilityError(
                f"{rid}: store path raíz sin narinfo: {sp}")
        if resolved:
            add_root(rid, kind, source, store_paths=resolved)

    # Pins
    seen_pin_names: set[str] = set()
    for raw in args.pin:
        path = Path(raw)
        label = str(raw)
        doc = _validate_pin(path, label)
        name = doc["pin"]
        if name in seen_pin_names:
            raise ReachabilityError(f"pin duplicado: {name}")
        seen_pin_names.add(name)
        sids_with_arch = []
        pin_assets: set[str] = set()
        for arch, entry in sorted((doc.get("snapshots") or {}).items()):
            sids_with_arch.append((entry["snapshot"], arch))
            flake = entry.get("flake") or {}
            url = flake.get("url")
            if isinstance(url, str) and url.strip():
                pin_assets.add(_asset_key_from_url(url))
            pin_assets.update(_declared_assets(
                entry.get("assets"), f"{label}:{arch}", inventory))
        agg = doc.get("aggregator")
        if isinstance(agg, dict):
            url = agg.get("url")
            if isinstance(url, str) and url.strip():
                pin_assets.add(_asset_key_from_url(url))
        rid = f"pin:{name}"
        # Los assets firmados/declarados por el pin (flake por arquitectura,
        # tarball agregador y `assets` explícitos) son raíces protegidas
        # aunque el pin sea solo-agregador (sin snapshots).
        add_root(rid, "pin", label, assets=pin_assets)
        for sid, arch in sids_with_arch:
            matches = sid_indexes.get(sid, [])
            if arch is not None:
                matches = [m for m in matches if not m.get("arch")
                           or m["arch"] == arch]
            if not matches:
                raise ReachabilityError(
                    f"{rid}: snapshot {sid} sin índice narinfo asociado")
            index_paths = {r["store_path"] for m in matches
                           for r in m["records"]}
            add_root(rid, "pin", label, sids={sid}, store_paths=index_paths)

    # Snapshots (ID o JSON)
    for raw in args.snapshot:
        rid = f"snapshot:{raw}"
        snapshot_entries = _snapshot_sids_from_value(
            str(raw), rid, inventory)
        for item in snapshot_entries:
            sid = item["sid"]
            arch = item["arch"]
            assets = item["assets"]
            matches = sid_indexes.get(sid, [])
            if arch is not None:
                matches = [m for m in matches if not m.get("arch")
                           or m["arch"] == arch]
            if not matches:
                raise ReachabilityError(
                    f"{rid}: snapshot {sid} sin índice narinfo asociado")
            index_paths = {r["store_path"] for m in matches
                           for r in m["records"]}
            add_root(f"snapshot:{sid}", "snapshot", str(raw),
                     sids={sid}, store_paths=index_paths, assets=assets)

    # Lockfiles
    for raw in args.lockfile:
        path = Path(raw)
        label = str(raw)
        sids, paths = _lockfile_roots(path, label)
        rid = f"lockfile:{label}"
        if sids:
            resolve_snapshot_sids([(s, None) for s in sorted(sids)], rid,
                                  "lockfile", label)
        if paths:
            resolve_store_paths(sorted(paths), rid, "lockfile", label)

    # Release manifests
    for raw in args.release_manifest:
        path = Path(raw)
        label = str(raw)
        rel = _release_roots(path, label)
        rid = f"release:{label}"
        if rel["sid_arch"]:
            resolve_snapshot_sids(sorted(rel["sid_arch"]), rid, "release",
                                  label)
        if rel["store_paths"]:
            resolve_store_paths(sorted(rel["store_paths"]), rid, "release",
                                label)
        if rel["assets"]:
            add_root(rid, "release", label, assets=set(rel["assets"]))

    # Aggregators
    for raw in args.aggregator:
        path = Path(raw)
        label = str(raw)
        agg = _aggregator_roots(path, label, inventory)
        rid = f"aggregator:{label}"
        if agg["sids"]:
            resolve_snapshot_sids(agg["sids"], rid, "aggregator", label)
        if agg["assets"]:
            add_root(rid, "aggregator", label, assets=set(agg["assets"]))

    # Store paths directos
    for raw in args.root:
        resolve_store_paths([str(raw)], f"root:{raw}", "root", "cli")

    if not roots:
        raise ReachabilityError(
            "sin raíces protegidas (--pin/--snapshot/--lockfile/"
            "--release-manifest/--aggregator/--root); fail-closed")

    # 3. Cierre transitivo por raíz.
    protected_by: dict[str, set[str]] = {sp: set() for sp in nodes}
    direct_by: dict[str, set[str]] = {sp: set() for sp in nodes}
    for rid, root in sorted(roots.items()):
        seeds = sorted(root["store_paths"])
        for sp in seeds:
            direct_by[sp].add(rid)
        visited: set[str] = set()
        stack = list(seeds)
        while stack:
            sp = stack.pop()
            if sp in visited:
                continue
            visited.add(sp)
            protected_by[sp].add(rid)
            for dep in refs_map[sp]:
                if dep not in visited:
                    stack.append(dep)

    # 4. Inventario y assets.
    inventory_provided = inventory is not None
    universe: set[str] = set(inventory or set())
    direct_assets: dict[str, set[str]] = {}
    for rid, root in sorted(roots.items()):
        for asset in root["assets"]:
            direct_assets.setdefault(asset, set()).add(rid)
            universe.add(asset)
    asset_refs: dict[str, set[str]] = {}
    asset_hashes: dict[str, dict[str, set[str]]] = {}
    for sp, node in nodes.items():
        for url in node["urls"]:
            key = _asset_key_from_url(url)
            universe.add(key)
            asset_refs.setdefault(key, set()).add(sp)
            h = asset_hashes.setdefault(
                key, {"file": set(), "nar": set()})
            h["file"].update(node["file_hashes"])
            h["nar"].update(node["nar_hashes"])

    # 5. Fail-closed de assets ausentes en raíces/cierres protegidos.
    missing_assets: list[str] = []
    if inventory_provided:
        for asset, rids in sorted(direct_assets.items()):
            if asset not in inventory:
                missing_assets.append(
                    f"{asset} (asset protegido por {sorted(rids)[0]})")
        for sp in sorted(nodes):
            if not protected_by[sp]:
                continue
            for url in sorted(nodes[sp]["urls"]):
                key = _asset_key_from_url(url)
                if key not in inventory:
                    missing_assets.append(f"{key} (NAR de {sp})")
    if missing_assets:
        raise ReachabilityError(
            "assets ausentes del inventario para raíces protegidas; el "
            "inventario --assets debe ser COMPLETO (NARs y metadata "
            "catalog-snapshots/...), no solo NARs: "
            + "; ".join(sorted(set(missing_assets))[:10]))

    # 6. Clasificación.
    store_paths_out: dict[str, dict] = {}
    candidates: list[dict] = []
    for sp in sorted(nodes):
        node = nodes[sp]
        if not protected_by[sp]:
            status = "unreachable"
        elif direct_by[sp]:
            status = "protected"
        else:
            status = "reachable"
        protected = sorted(protected_by[sp])
        store_paths_out[sp] = {
            "status": status,
            "hash": node["hash"],
            "urls": sorted(node["urls"]),
            "file_hashes": sorted(node["file_hashes"]),
            "nar_hashes": sorted(node["nar_hashes"]),
            "references": refs_map[sp],
            "protected_by": protected,
            "sources": sorted(node["sources"]),
        }
        if status == "unreachable":
            candidates.append({
                "kind": "store_path",
                "id": sp,
                "status": status,
                "reason": "no alcanzable desde ninguna raíz protegida",
                "store_hash": node["hash"],
                "file_hashes": sorted(node["file_hashes"]),
                "nar_hashes": sorted(node["nar_hashes"]),
                "urls": sorted(node["urls"]),
            })

    nars_out: dict[str, dict] = {}
    for key in sorted(universe):
        refs = sorted(asset_refs.get(key, set()))
        direct_protected = sorted(direct_assets.get(key, set()))
        via_roots = sorted({rid for sp in refs
                            for rid in protected_by.get(sp, set())})
        if direct_protected:
            status = "protected"
        elif any(protected_by.get(sp) for sp in refs):
            status = "reachable"
        elif refs:
            status = "unreachable"
        else:
            status = "candidate-orphan"
        hashes = asset_hashes.get(key, {"file": set(), "nar": set()})
        protected = sorted(set(direct_protected) | set(via_roots))
        nars_out[key] = {
            "status": status,
            "referenced_by": refs,
            "protected_by": protected,
            "file_hashes": sorted(hashes["file"]),
            "nar_hashes": sorted(hashes["nar"]),
        }
        if status in ("unreachable", "candidate-orphan"):
            reason = (
                "ningún narinfo lo referencia"
                if status == "candidate-orphan"
                else "solo lo representan store paths no alcanzables")
            candidates.append({
                "kind": "nar",
                "id": key,
                "status": status,
                "reason": reason,
                "file_hashes": sorted(hashes["file"]),
                "nar_hashes": sorted(hashes["nar"]),
                "referenced_by": refs,
            })

    candidates.sort(key=lambda c: (c["kind"], c["id"]))

    roots_out = []
    for rid in sorted(roots):
        root = roots[rid]
        roots_out.append({
            "id": rid,
            "kind": root["kind"],
            "sources": sorted(root["sources"]),
            "snapshots": sorted(root["sids"]),
            "seed_store_paths": len(root["store_paths"]),
            "assets": sorted(root["assets"]),
        })

    def count_status(group: dict, status: str) -> int:
        return sum(1 for v in group.values() if v["status"] == status)

    summary = {
        "dry_run": True,
        "delete_capable": False,
        "indexes": len(indexes),
        "inventory_provided": inventory_provided,
        "roots_total": len(roots_out),
        "store_paths_total": len(store_paths_out),
        "store_paths_protected": count_status(store_paths_out, "protected"),
        "store_paths_reachable": count_status(store_paths_out, "reachable"),
        "store_paths_unreachable": count_status(store_paths_out, "unreachable"),
        "nars_total": len(nars_out),
        "nars_protected": count_status(nars_out, "protected"),
        "nars_reachable": count_status(nars_out, "reachable"),
        "nars_unreachable": count_status(nars_out, "unreachable"),
        "nars_candidate_orphans": count_status(nars_out, "candidate-orphan"),
        "candidates_total": len(candidates),
    }

    report = {
        "schema": 1,
        "dry_run": True,
        "ok": True,
        "ignored_entries": sorted(set(ignored_entries)),
        "summary": summary,
        "roots": roots_out,
        "store_paths": store_paths_out,
        "nars": nars_out,
        "candidates": candidates,
        "hashes": {
            "candidates_sha256": _sha256_text(_canonical_json(candidates)),
        },
    }
    report["hashes"]["report_sha256"] = _sha256_text(_canonical_json(report))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", action="append", type=Path, required=True,
                    help="índice narinfo (directorio, tar o JSON); repetible")
    ap.add_argument("--assets", action="append", type=Path, default=[],
                    help="inventario COMPLETO de assets publicados (NARs + "
                         "metadata catalog-snapshots/...; fail-closed: un "
                         "published-assets.txt solo-NAR no es válido)")
    ap.add_argument("--pin", action="append", type=Path, default=[],
                    help="manifiesto de pin JSON; repetible")
    ap.add_argument("--snapshot", action="append", default=[],
                    help="ID de snapshot o JSON snapshot.json/snapshots-<arch>.json")
    ap.add_argument("--lockfile", action="append", type=Path, default=[],
                    help="flake.lock del proyecto; repetible")
    ap.add_argument("--release-manifest", action="append", type=Path, default=[],
                    help="manifiesto de release JSON; repetible")
    ap.add_argument("--aggregator", action="append", type=Path, default=[],
                    help="termux-multiarch-latest.json (protege snapshots, "
                         "tarball.url, flake.url y assets declarados)")
    ap.add_argument("--root", action="append", default=[],
                    help="store path raíz; repetible")
    ap.add_argument("--dry-run", action="store_true", default=True,
                    help="único modo: informa sin borrar (siempre activo)")
    ap.add_argument("--report", type=Path, default=None,
                    help="escribe el informe JSON en este fichero")
    args = ap.parse_args()

    try:
        report = analyze(args)
    except ReachabilityError as exc:
        print(f"cache-reachability: ERROR: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
