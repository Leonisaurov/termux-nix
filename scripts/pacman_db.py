#!/usr/bin/env python3
"""Adaptador de metadatos Pacman para Termux-Pacman/TUR (M21.5).

No ejecuta ``pacman`` ni ``libalpm``: interpreta las bases de datos ``.db``
(tar con directorios ``<name>-<ver>/{desc,depends}``), los archivos
``.pkg.tar.*`` (``.PKGINFO``, ``.INSTALL``, payload, conffiles y alternativas)
y transforma las versiones/dependencias al modelo común del resolvedor
multirrepositorio. Las firmas se verifican con ``gpg`` y claves embarcadas.

Formatos cubiertos:
  - versiones Pacman ``epoch:pkgver-pkgrel`` y comparación determinista;
  - dependencias ``name>=ver``, ``name=ver``, ``name<ver``, ``name<=ver``,
    ``name>ver``, ``name<ver`` y alternativas con ``|``;
  - ``%PROVIDES%``, ``%CONFLICTS%``, ``%REPLACES%``, ``%OPTDEPENDS%``;
  - scripts de mantenimiento en ``.INSTALL`` (pre_install, post_install,
    pre_upgrade, post_upgrade, pre_remove, post_remove) y archivos de
    configuración declarados en ``backup``;
  - archivos alternativos ``share/pacman-alternatives/*.alt`` (sintaxis
    ``group:name:priority:link:root`` y funciones ``alter_group_*``).
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

SUPPORTED_ARCHES = ("x86_64", "aarch64")
# Dunas de mantenimiento oficiales de Pacman (.INSTALL).
MAINT_SCRIPTS = (
    "pre_install", "post_install", "pre_upgrade", "post_upgrade",
    "pre_remove", "post_remove",
)
ALT_RE = re.compile(
    r"(?m)^\s*([A-Za-z0-9_.-]+)\s*:\s*([A-Za-z0-9_.-]+)\s*:\s*"
    r"(-?[0-9]+)\s*:\s*([^:\s]+)\s*:\s*([^\s#]+)")
VERSION_OPS = (">=", "<=", "=", ">", "<")


class PacmanError(Exception):
    """Metadato Pacman inválido."""


def parse_version(version: str) -> tuple[int, str, str]:
    """``epoch:pkgver-pkgrel`` -> (epoch, pkgver, pkgrel)."""
    v = version.strip()
    epoch = 0
    if ":" in v:
        head, rest = v.split(":", 1)
        if head.isdigit():
            epoch = int(head)
            v = rest
    if "-" in v:
        pkgver, pkgrel = v.rsplit("-", 1)
    else:
        pkgver, pkgrel = v, ""
    return epoch, pkgver, pkgrel


def _rpmvercmp(a: str, b: str) -> int:
    """Comparación de segmentos estilo rpm/pacman, con ``~`` pre-release."""
    if a == b:
        return 0
    ia = ib = 0
    la, lb = len(a), len(b)
    while ia < la or ib < lb:
        # Tilde: ordena antes que cualquier cosa, incluido el fin de cadena.
        if (ia < la and a[ia] == "~") or (ib < lb and b[ib] == "~"):
            if ia >= la or a[ia] != "~":
                return 1
            if ib >= lb or b[ib] != "~":
                return -1
            ia += 1
            ib += 1
            continue
        # Separadores no alfanuméricos se ignoran.
        while ia < la and not a[ia].isalnum() and a[ia] != "~":
            ia += 1
        while ib < lb and not b[ib].isalnum() and b[ib] != "~":
            ib += 1
        if ia >= la or ib >= lb:
            break
        da, db = a[ia].isdigit(), b[ib].isdigit()
        if da != db:
            # Un segmento numérico es más nuevo que uno alfabético.
            return 1 if da else -1
        if da:
            sa, sb = ia, ib
            while ia < la and a[ia].isdigit():
                ia += 1
            while ib < lb and b[ib].isdigit():
                ib += 1
            # Ignorar ceros a la izquierda y comparar longitud/valor.
            na = a[sa:ia].lstrip("0") or "0"
            nb = b[sb:ib].lstrip("0") or "0"
            if len(na) != len(nb):
                return 1 if len(na) > len(nb) else -1
            if na != nb:
                return 1 if na > nb else -1
        else:
            sa, sb = ia, ib
            while ia < la and a[ia].isalpha():
                ia += 1
            while ib < lb and b[ib].isalpha():
                ib += 1
            seg_a, seg_b = a[sa:ia], b[sb:ib]
            if seg_a != seg_b:
                return 1 if seg_a > seg_b else -1
    # Se agotó uno o ambos; el resto con tilde sigue siendo pre-release.
    while ia < la and not a[ia].isalnum() and a[ia] != "~":
        ia += 1
    while ib < lb and not b[ib].isalnum() and b[ib] != "~":
        ib += 1
    if ia < la and a[ia] == "~":
        return -1 if ib >= lb else 0 if b[ib] == "~" else 1
    if ib < lb and b[ib] == "~":
        return 1
    if ia < la and ib >= lb:
        return 1
    if ib < lb and ia >= la:
        return -1
    return 0


def compare_versions(a: str, b: str) -> int:
    """Comparación determinista de versiones Pacman (epoch/pkgver/pkgrel)."""
    ea, va, ra = parse_version(a)
    eb, vb, rb = parse_version(b)
    if ea != eb:
        return -1 if ea < eb else 1
    c = _rpmvercmp(va, vb)
    if c:
        return c
    # pkgrel ausente equivale a 0/'' en la semántica de alpm.
    if ra == rb:
        return 0
    return _rpmvercmp(ra, rb)


def version_satisfies(version: str, op: str | None, wanted: str | None) -> bool:
    if not op or not wanted:
        return True
    c = compare_versions(version, wanted)
    return {
        "=": c == 0,
        ">=": c >= 0,
        "<=": c <= 0,
        ">": c > 0,
        "<": c < 0,
    }.get(op, False)


def split_dep(token: str) -> tuple[str, str | None, str | None]:
    """Token de dependencia Pacman -> (nombre, op, versión)."""
    token = token.strip()
    # optdepends: "foo: descripción" (el nombre puede llevar ops, p. ej.
    # "foo>=1.0: descripción"); se descarta la descripción tras ":".
    if ":" in token:
        head, _, tail = token.partition(":")
        if not tail or tail[0].isspace():
            token = head.strip()
    token = token.split("|")[0].strip()
    for op in VERSION_OPS:
        if op in token:
            name, _, ver = token.partition(op)
            return name.strip(), op, ver.strip() or None
    return token, None, None


def parse_dep_field(value: str | list[str] | None) -> list[dict]:
    """Convierte una lista de dependencias Pacman en registros con op/versión.

    Acepta una entrada por línea (formato de ``desc``/``.PKGINFO``) con
    alternativas ``a|b`` y descripciones de ``optdepends`` (``a: texto``).
    Sin descripción, separa también tokens separados por espacios o comas,
    como en las líneas plegadas de índices Debian.
    """
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out: list[dict] = []
    for raw in items:
        line = str(raw).strip()
        if not line:
            continue
        if ":" in line:
            tokens = [line]
        else:
            tokens = line.replace(",", " ").split()
        for token in tokens:
            for alt in token.split("|"):
                if not alt.strip():
                    continue
                name, op, ver = split_dep(alt)
                if name:
                    out.append({"name": name, "op": op, "version": ver})
    return out


def parse_desc(text: str) -> dict:
    """Parsea un archivo ``desc``/``depends`` de base de datos Pacman."""
    fields: dict[str, list[str]] = {}
    key = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("%") and line.endswith("%") and len(line) > 2:
            key = line.strip("%").upper()
            fields.setdefault(key, [])
        elif key is not None and line.strip():
            fields[key].append(line.strip())
    def one(name: str, default: str = "") -> str:
        vals = fields.get(name) or []
        return vals[0] if vals else default
    def many(name: str) -> list[str]:
        return [x for x in (fields.get(name) or []) if x]
    return {
        "name": one("NAME"),
        "version": one("VERSION"),
        "base": one("BASE"),
        "desc": one("DESC"),
        "url": one("URL"),
        "arch": one("ARCH"),
        "filename": one("FILENAME"),
        "sha256": one("SHA256SUM"),
        "md5sum": one("MD5SUM"),
        "csize": one("CSIZE"),
        "isize": one("ISIZE"),
        "packager": one("PACKAGER"),
        "builddate": one("BUILDDATE"),
        "pgpsig": one("PGPSIG"),
        "license": many("LICENSE"),
        "groups": many("GROUPS"),
        "depends": many("DEPENDS"),
        "makedepends": many("MAKEDEPENDS"),
        "optdepends": many("OPTDEPENDS"),
        "provides": many("PROVIDES"),
        "conflicts": many("CONFLICTS"),
        "replaces": many("REPLACES"),
        "raw_fields": fields,
    }


def load_db(path: Path) -> dict[str, dict]:
    """Lee un ``.db`` Pacman y devuelve nombre -> registro normalizado."""
    result: dict[str, dict] = {}
    with tarfile.open(path, "r:*") as tf:
        for member in tf.getmembers():
            base = member.name.rstrip("/").split("/")[-1]
            if base not in ("desc", "depends") or not member.isfile():
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            text = fh.read().decode("utf-8", "replace")
            d = parse_desc(text)
            if not d["name"]:
                continue
            # En .db estándar, desc y depends pueden estar separados; unir.
            if base == "depends":
                extra = parse_desc("%DEPENDS%\n" + text.split("%DESC%")[0])
                for key in ("depends", "optdepends", "provides", "conflicts",
                            "replaces"):
                    if extra.get(key):
                        d.setdefault(key, [])
                        d[key] = list(dict.fromkeys(d.get(key, []) + extra[key]))
            d["id"] = f"{d['name']}-{d['version']}"
            old = result.get(d["name"])
            if old is None or compare_versions(d["version"], old["version"]) > 0:
                result[d["name"]] = d
    return result


def _parse_pkginfo(text: str) -> dict:
    scalar: dict[str, str] = {}
    multi: dict[str, list[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k in ("pkgname", "pkgver", "pkgdesc", "url", "arch", "builddate",
                 "packager", "size"):
            scalar[k] = v
        else:
            multi.setdefault(k, []).append(v)
    return {"scalar": scalar, "multi": multi}


def _parse_install_script(text: str) -> dict[str, str]:
    """Extrae funciones shell ``func() { ... }`` de un ``.INSTALL`` Pacman."""
    scripts: dict[str, str] = {}
    pattern = re.compile(
        r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\)\s*\{")
    for m in pattern.finditer(text):
        name = m.group(1)
        if name not in MAINT_SCRIPTS:
            continue
        depth = 1
        i = m.end()
        while i < len(text) and depth:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        scripts[name] = text[m.end():i - 1].strip()
    return scripts


def parse_alt_file(text: str) -> list[dict]:
    """Extrae declaraciones ``group:name:priority:link:root`` de un .alt."""
    out = []
    for m in ALT_RE.finditer(text):
        out.append({
            "group": m.group(1),
            "name": m.group(2),
            "priority": int(m.group(3)),
            "link": m.group(4),
            "root": m.group(5),
        })
    return out


def _tar_member_name(name: str) -> str:
    """Normaliza un nombre de tar sin comerse metadatos como ``.PKGINFO``."""
    name = name.strip()
    while name.startswith("./"):
        name = name[2:]
    return name.lstrip("/")


def parse_pkg_archive(path: Path) -> dict:
    """Interpreta un ``.pkg.tar.*`` Pacman sin ejecutar nada.

    Devuelve metadatos (``.PKGINFO``), scripts de mantenimiento
    (``.INSTALL``), conffiles (``backup``), alternativas
    (``share/pacman-alternatives/*.alt``) y el inventario de archivos y
    permisos del payload.
    """
    path = Path(path)
    with tarfile.open(path, "r:*") as tf:
        members = tf.getmembers()
        by_name = {_tar_member_name(m.name): m for m in members}
        pkginfo = {}
        if ".PKGINFO" in by_name:
            fh = tf.extractfile(by_name[".PKGINFO"])
            if fh is not None:
                pkginfo = _parse_pkginfo(fh.read().decode("utf-8", "replace"))
        install = ""
        if ".INSTALL" in by_name:
            fh = tf.extractfile(by_name[".INSTALL"])
            if fh is not None:
                install = fh.read().decode("utf-8", "replace")
        files = []
        alternatives = []
        for m in members:
            name = _tar_member_name(m.name)
            if name in (".PKGINFO", ".INSTALL", ".MTREE", ".BUILDINFO",
                        ".CHANGELOG") or name.endswith(".sig"):
                continue
            if name.endswith(".alt") and "pacman-alternatives" in name:
                fh = tf.extractfile(m)
                text = fh.read().decode("utf-8", "replace") if fh else ""
                alternatives.extend(parse_alt_file(text))
                alternatives.append({
                    "_file": name, "_content": text[:4096],
                }) if not parse_alt_file(text) else None
            kind = "dir" if m.isdir() else "symlink" if m.issym() else (
                "hardlink" if m.islnk() else "file")
            files.append({
                "path": name,
                "type": kind,
                "mode": int(m.mode),
                "size": int(m.size),
                "link": m.linkname if (m.issym() or m.islnk()) else "",
            })
        scripts = _parse_install_script(install)
        clean_alts = [a for a in alternatives if "_file" not in a]
        raw_alts = [a for a in alternatives if "_file" in a]
        scalar = pkginfo.get("scalar", {})
        multi = pkginfo.get("multi", {})
        return {
            "name": scalar.get("pkgname", ""),
            "version": scalar.get("pkgver", ""),
            "desc": scalar.get("pkgdesc", ""),
            "url": scalar.get("url", ""),
            "arch": scalar.get("arch", ""),
            "packager": scalar.get("packager", ""),
            "builddate": scalar.get("builddate", ""),
            "depends": parse_dep_field(multi.get("depend") or []),
            "optdepends": parse_dep_field(multi.get("optdepend") or []),
            "provides": parse_dep_field(multi.get("provides") or []),
            "conflicts": parse_dep_field(multi.get("conflict") or []),
            "replaces": parse_dep_field(multi.get("replaces") or []),
            "backup": multi.get("backup") or [],
            "conffiles": multi.get("backup") or [],
            "scripts": scripts,
            "alternatives": clean_alts,
            "alternative_files": raw_alts,
            "files": files,
            "license": multi.get("license") or [],
            "groups": multi.get("group") or [],
        }


def verify_detached_signature(data_path: Path, sig_path: Path,
                              key_file: Path, expected_fpr: str) -> str:
    """Verifica una firma desprendida con la clave/fingerprint fijados."""
    if not shutil.which("gpg"):
        raise PacmanError("falta gpg para verificar firmas")
    # Importa siempre en un GNUPGHOME temporal y exige VALIDSIG == fijado.
    with tempfile.TemporaryDirectory(prefix="termux-m21-pgpac-") as tmp:
        home = Path(tmp) / "gnupg"
        home.mkdir(mode=0o700)
        env = dict(os.environ, GNUPGHOME=str(home))
        keys = subprocess.run(
            ["gpg", "--show-keys", "--with-fingerprint", "--with-colons",
             str(key_file)], capture_output=True, text=True, env=env)
        if keys.returncode != 0:
            raise PacmanError(f"clave ilegible: {key_file}")
        fprs = []
        pending = False
        for line in keys.stdout.splitlines():
            f = line.split(":")
            if f[0] == "pub":
                pending = True
            elif f[0] == "fpr" and pending:
                fprs.append(f[9])
                pending = False
        if not fprs or fprs[0] != expected_fpr:
            raise PacmanError(
                f"fingerprint de {key_file} es {fprs[:1]}, esperado {expected_fpr}")
        subprocess.run(["gpg", "--batch", "--quiet", "--import", str(key_file)],
                       check=True, capture_output=True, env=env)
        res = subprocess.run(
            ["gpg", "--batch", "--status-fd", "1", "--verify",
             str(sig_path), str(data_path)],
            capture_output=True, text=True, env=env)
        valid = ""
        for line in res.stdout.splitlines():
            if line.startswith("[GNUPG:] VALIDSIG "):
                valid = line.split()[2]
                break
        if res.returncode != 0 or valid != expected_fpr:
            raise PacmanError(
                f"firma Pacman inválida para {data_path.name}: "
                f"{(res.stderr or res.stdout).strip()[:300]}")
        return valid


def verify_package_pgpsig(archive: Path, pgpsig_b64: str,
                          key_file: Path, expected_fpr: str) -> str:
    """Verifica ``%PGPSIG%`` (base64) contra el archivo del paquete."""
    if not pgpsig_b64:
        raise PacmanError("paquete sin %PGPSIG%")
    try:
        raw = base64.b64decode(pgpsig_b64.encode(), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise PacmanError(f"%PGPSIG% base64 inválido: {exc}") from exc
    with tempfile.TemporaryDirectory(prefix="termux-m21-pkgsig-") as tmp:
        sig = Path(tmp) / "pkg.sig"
        sig.write_bytes(raw)
        return verify_detached_signature(archive, sig, key_file, expected_fpr)


def normalize_record(rec: dict, source: str, arch: str,
                     base_url: str = "") -> dict:
    """Convierte un registro de ``.db`` Pacman al modelo común del resolvedor."""
    filename = rec.get("filename") or f"{rec['name']}-{rec['version']}-{rec['arch']}.pkg.tar.xz"
    url = (base_url.rstrip("/") + "/" + arch + "/" + filename) if base_url else filename
    return {
        "name": rec["name"],
        "version": rec["version"],
        "arch": rec["arch"] or arch,
        "filename": filename,
        "sha256": rec.get("sha256", ""),
        "url": url,
        "depends": parse_dep_field(rec.get("depends")),
        "pre_depends": [],
        "recommends": parse_dep_field(rec.get("optdepends")),
        "provides": parse_dep_field(rec.get("provides")),
        "conflicts": parse_dep_field(rec.get("conflicts")),
        "breaks": [],
        "replaces": parse_dep_field(rec.get("replaces")),
        "essential": False,
        "description": rec.get("desc", ""),
        "homepage": rec.get("url", ""),
        "license": rec.get("license", []),
        "source": source,
        "format": "pacman",
        "extra": {
            "base": rec.get("base", ""),
            "packager": rec.get("packager", ""),
            "builddate": rec.get("builddate", ""),
            "groups": rec.get("groups", []),
            "pgpsig": rec.get("pgpsig", ""),
        },
    }
