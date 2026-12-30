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
    ``group:name:priority:link:root`` y funciones ``alter_group_*``);
  - paquetes divididos (``%BASE%``) y campos adicionales (``build_depends``);
  - compresión zstd (``.db``/``.pkg.tar.zst``) usando zstandard del entorno o
    el binario ``zstd``; si ninguno está disponible falla de forma explícita;
  - operaciones no soportadas (scripts desconocidos, operadores de versión
    ajenos a alpm, formatos de archivo desconocidos) se reportan/fallan en
    vez de ignorarse en silencio.

Las entradas ``depends`` de una base Pacman son tokens por línea; ``a|b`` es
un grupo OR lógico y se conserva como grupo (no se aplana a dependencias
independientes). ``parse_dep_field`` conserva la vista plana histórica para
campos como ``provides``/``conflicts``/``optdepends``.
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


def version_satisfies(version: str | None, op: str | None,
                      wanted: str | None) -> bool:
    if not op or not wanted:
        return True
    if version is None or version == "":
        # Una capacidad sin versión declarada no satisface una restricción.
        return False
    c = compare_versions(version, wanted)
    return {
        "=": c == 0,
        ">=": c >= 0,
        "<=": c <= 0,
        ">": c > 0,
        "<": c < 0,
    }.get(op, False)


UNSUPPORTED_DEP_OPS = ("!=", "==", "<>", "~=", "=>", "=<")
_NAME_RE = re.compile(r"^[A-Za-z0-9_+@.-]+$")


def _split_dep_alt(token: str) -> tuple[str, str | None, str | None]:
    token = token.strip()
    # optdepends: "foo: descripción" (el nombre puede llevar ops, p. ej.
    # "foo>=1.0: descripción"); se descarta la descripción tras ":".
    if ":" in token:
        head, _, tail = token.partition(":")
        if not tail or tail[0].isspace():
            token = head.strip()
    for bad_op in UNSUPPORTED_DEP_OPS:
        if bad_op in token:
            raise PacmanError(
                f"operador de dependencia no soportado en {token!r}: {bad_op}")
    for op in VERSION_OPS:
        if op in token:
            name, _, ver = token.partition(op)
            name = name.strip()
            if not _NAME_RE.match(name):
                raise PacmanError(
                    f"dependencia Pacman inválida {token!r}: nombre {name!r}")
            return name, op, ver.strip() or None
    if not token:
        return "", None, None
    if not _NAME_RE.match(token):
        raise PacmanError(f"dependencia Pacman inválida: {token!r}")
    return token, None, None


def split_dep(token: str) -> tuple[str, str | None, str | None]:
    """Primera alternativa de un token Pacman -> (nombre, op, versión)."""
    return _split_dep_alt(token.strip().split("|")[0])


def parse_dep_groups(value: str | list[str] | None) -> list[list[dict]]:
    """Dependencias Pacman preservando grupos OR lógicos (``a|b``).

    Cada línea del campo es un grupo; ``|`` separa alternativas dentro del
    mismo grupo. Los campos de descripción de ``optdepends`` se descartan al
    analizar cada alternativa.
    """
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    groups: list[list[dict]] = []
    for raw in items:
        line = str(raw).strip()
        if not line:
            continue
        alts = []
        for alt in line.split("|"):
            if not alt.strip():
                continue
            name, op, ver = _split_dep_alt(alt)
            if name:
                alts.append({"name": name, "op": op, "version": ver})
        if alts:
            groups.append(alts)
    return groups


def parse_dep_field(value: str | list[str] | None) -> list[dict]:
    """Vista plana de dependencias Pacman en registros con op/versión.

    Acepta una entrada por línea (formato de ``desc``/``.PKGINFO``) con
    alternativas ``a|b`` y descripciones de ``optdepends`` (``a: texto``).
    Sin descripción, separa también tokens separados por espacios o comas,
    como en las líneas plegadas de índices Debian. Para ``depends`` usa
    ``parse_dep_groups`` si necesitas conservar los grupos OR.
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
                name, op, ver = _split_dep_alt(alt)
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
        "depends_groups": parse_dep_groups(many("DEPENDS")),
        "makedepends": many("MAKEDEPENDS"),
        "makedepends_groups": parse_dep_groups(many("MAKEDEPENDS")),
        "optdepends": many("OPTDEPENDS"),
        "provides": many("PROVIDES"),
        "conflicts": many("CONFLICTS"),
        "replaces": many("REPLACES"),
        "raw_fields": fields,
    }


def _zstd_decompress_file(path: Path) -> bytes:
    """Descomprime un archivo zstd para alimentar tarfile.

    Orden: módulo ``compression.zstd`` (Python >= 3.14 compilado con zstd),
    ``zstandard`` del entorno, o el binario ``zstd``. Si nada está disponible
    falla de forma explícita (no se ignora la compresión).
    """
    try:
        from compression import zstd as _zstd  # type: ignore
        return _zstd.decompress(path.read_bytes())
    except ImportError:
        pass
    try:
        import zstandard as _zstd_mod  # type: ignore
        with path.open("rb") as fh:
            with _zstd_mod.ZstdDecompressor().stream_reader(fh) as r:
                return r.read()
    except ImportError:
        pass
    if shutil.which("zstd"):
        res = subprocess.run(["zstd", "-dc", str(path)],
                             capture_output=True, check=False)
        if res.returncode == 0:
            return res.stdout
        raise PacmanError(
            f"zstd falló al descomprimir {path.name}: "
            f"{res.stderr.decode('utf-8', 'replace').strip()[:200]}")
    raise PacmanError(
        f"{path.name}: compresión zstd no soportada en este Python "
        f"(sin compression.zstd/zstandard ni binario zstd)")


def _open_tar(path: Path):
    """Abre un tar Pacman comprimido (xz/gzip/bzip2/zstd) o falla explícito."""
    path = Path(path)
    try:
        return tarfile.open(path, "r:*")
    except tarfile.ReadError as exc:
        # tarfile sin zstd deja ReadError; detectar por magia zstd o extensión.
        head = path.read_bytes()[:4]
        if head == b"\x28\xb5\x2f\xfd" or path.name.endswith(".zst"):
            import io as _io
            data = _zstd_decompress_file(path)
            try:
                return tarfile.open(fileobj=_io.BytesIO(data), mode="r:")
            except tarfile.TarError as exc2:
                raise PacmanError(
                    f"archivo zstd inválido {path.name}: {exc2}") from exc2
        raise PacmanError(f"archivo tar Pacman ilegible {path.name}: {exc}") from exc


def _tar_member_base_identity(member_name: str) -> str:
    """Devuelve el nombre de directorio ``<name>-<ver>`` de un miembro .db."""
    parts = member_name.rstrip("/").split("/")
    return parts[-2] if len(parts) >= 2 else ""


def load_db(path: Path) -> dict[str, dict]:
    """Lee un ``.db`` Pacman y devuelve nombre -> registro normalizado.

    En un ``.db`` estándar cada paquete tiene ``<name>-<ver>/desc`` y
    ``<name>-<ver>/depends``; se indexan por directorio para no mezclar
    registros de paquetes distintos y se unen ambos ficheros. Se conserva la
    versión mayor por nombre y los campos ``base``/``makedepends`` (paquetes
    divididos).
    """
    result: dict[str, dict] = {}
    by_dir: dict[str, dict] = {}
    tf = _open_tar(path)
    try:
        for member in tf.getmembers():
            base = member.name.rstrip("/").split("/")[-1]
            if base not in ("desc", "depends") or not member.isfile():
                continue
            dirname = _tar_member_base_identity(member.name) or member.name
            fh = tf.extractfile(member)
            if fh is None:
                continue
            text = fh.read().decode("utf-8", "replace")
            d = by_dir.setdefault(dirname, {})
            parsed = parse_desc(text)
            if base == "desc":
                # desc es la fuente de identidad; depends puede haber llegado
                # antes y se conserva.
                prev_depends = d.get("depends") or []
                prev_groups = d.get("depends_groups") or []
                for key in ("name", "version", "base", "desc", "url", "arch",
                            "filename", "sha256", "md5sum", "csize", "isize",
                            "packager", "builddate", "pgpsig", "license",
                            "groups", "raw_fields"):
                    if parsed.get(key) not in (None, "", [], {}):
                        d[key] = parsed[key]
                d["depends"] = list(dict.fromkeys(
                    list(prev_depends) + list(parsed.get("depends") or [])))
                d["depends_groups"] = prev_groups + [
                    g for g in parsed.get("depends_groups") or []
                    if g not in prev_groups]
                for key in ("makedepends", "optdepends", "provides",
                            "conflicts", "replaces"):
                    if parsed.get(key):
                        d[key] = list(dict.fromkeys(
                            list(d.get(key) or []) + list(parsed[key])))
            else:
                for key in ("depends", "makedepends", "optdepends", "provides",
                            "conflicts", "replaces"):
                    if parsed.get(key):
                        d[key] = list(dict.fromkeys(
                            list(d.get(key) or []) + list(parsed[key])))
        for d in by_dir.values():
            if not d.get("name"):
                continue
            d.setdefault("depends", [])
            d.setdefault("makedepends", [])
            d["depends_groups"] = parse_dep_groups(d.get("depends") or [])
            d["makedepends_groups"] = parse_dep_groups(
                d.get("makedepends") or [])
            d["id"] = f"{d['name']}-{d['version']}"
            old = result.get(d["name"])
            if old is None or compare_versions(d["version"], old["version"]) > 0:
                result[d["name"]] = d
    finally:
        tf.close()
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


def parse_install_script(text: str) -> dict:
    """Extrae funciones shell de ``.INSTALL`` y lista operaciones no soportadas.

    Devuelve ``{"scripts": {hook: body}, "unsupported": [...]}``. Las
    funciones oficiales de mantenimiento se conservan; cualquier otra función
    u operación fuera del contrato Pacman se registra en ``unsupported`` en
    vez de ignorarse en silencio.
    """
    scripts: dict[str, str] = {}
    unsupported: list[dict] = []
    pattern = re.compile(
        r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\)\s*\{")
    lines = text.splitlines()
    for m in pattern.finditer(text):
        name = m.group(1)
        depth = 1
        i = m.end()
        while i < len(text) and depth:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        line_no = text[:m.start()].count("\n") + 1
        body = text[m.end():i - 1].strip()
        if name in MAINT_SCRIPTS:
            scripts[name] = body
        else:
            unsupported.append({
                "kind": "install-script-function",
                "name": name,
                "line": line_no,
                "reason": "función de .INSTALL no soportada por el adaptador",
            })
    # Llamadas/órdenes shell que el adaptador no puede ejecutar de forma
    # portable (solo se reportan; no se ejecuta nada).
    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        for forbidden, reason in (
            ("systemctl", "systemd no existe en Termux/Android"),
            ("ldconfig", "ldconfig no se ejecuta en el adaptador"),
        ):
            if re.search(r"\b" + re.escape(forbidden) + r"\b", stripped):
                unsupported.append({
                    "kind": "install-script-command",
                    "name": forbidden,
                    "line": idx,
                    "reason": reason,
                })
    return {"scripts": scripts, "unsupported": unsupported}


def _parse_install_script(text: str) -> dict[str, str]:
    """Compatibilidad: solo el mapa de scripts de mantenimiento conocidos."""
    return parse_install_script(text)["scripts"]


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
    tf = _open_tar(path)
    try:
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
        parsed_install = parse_install_script(install)
        scripts = parsed_install["scripts"]
        unsupported = list(parsed_install["unsupported"])
        if not install and ".INSTALL" in by_name:
            unsupported.append({
                "kind": "install-script-empty",
                "name": ".INSTALL",
                "line": 0,
                "reason": ".INSTALL vacío o ilegible",
            })
        # Archivos especiales/metadatos que el adaptador no sabe procesar.
        for m in members:
            name = _tar_member_name(m.name)
            if name in (".PKGINFO", ".INSTALL", ".MTREE", ".BUILDINFO",
                        ".CHANGELOG") or name.endswith(".sig"):
                continue
            if name.endswith((".install", ".hook")) or name.startswith("usr/share/libalpm/"):
                unsupported.append({
                    "kind": "package-operation-file",
                    "name": name,
                    "line": 0,
                    "reason": "archivo de operación/gancho no soportado",
                })
        clean_alts = [a for a in alternatives if "_file" not in a]
        raw_alts = [a for a in alternatives if "_file" in a]
        scalar = pkginfo.get("scalar", {})
        multi = pkginfo.get("multi", {})
        depends_groups = parse_dep_groups(multi.get("depend") or [])
        makedepends_groups = parse_dep_groups(multi.get("makedepend") or [])
        return {
            "name": scalar.get("pkgname", ""),
            "version": scalar.get("pkgver", ""),
            "base": multi.get("pkgbase", [""])[0] if multi.get("pkgbase") else "",
            "split_package": bool(
                multi.get("pkgbase")
                and multi["pkgbase"][0]
                and multi["pkgbase"][0] != scalar.get("pkgname", "")),
            "desc": scalar.get("pkgdesc", ""),
            "url": scalar.get("url", ""),
            "arch": scalar.get("arch", ""),
            "packager": scalar.get("packager", ""),
            "builddate": scalar.get("builddate", ""),
            "depends": parse_dep_field(multi.get("depend") or []),
            "depends_groups": depends_groups,
            "build_depends": parse_dep_field(multi.get("makedepend") or []),
            "build_depends_groups": makedepends_groups,
            "optdepends": parse_dep_field(multi.get("optdepend") or []),
            "provides": parse_dep_field(multi.get("provides") or []),
            "conflicts": parse_dep_field(multi.get("conflict") or []),
            "replaces": parse_dep_field(multi.get("replaces") or []),
            "conffiles": multi.get("backup") or [],
            "scripts": scripts,
            "unsupported_operations": unsupported,
            "alternatives": clean_alts,
            "alternative_files": raw_alts,
            "files": files,
            "license": multi.get("license") or [],
            "groups": multi.get("group") or [],
        }
    finally:
        tf.close()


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
        primary = ""
        for line in res.stdout.splitlines():
            if line.startswith("[GNUPG:] VALIDSIG "):
                fields = line.split()
                valid = fields[2] if len(fields) > 2 else ""
                # El fingerprint primario aparece al final si firmó una
                # subclave; si no, el propio firmante es la primaria.
                primary = fields[11] if len(fields) > 11 else valid
                break
        if res.returncode != 0 or not valid:
            raise PacmanError(
                f"firma Pacman inválida para {data_path.name}: "
                f"{(res.stderr or res.stdout).strip()[:300]}")
        if valid != expected_fpr and primary != expected_fpr:
            raise PacmanError(
                f"firma Pacman de {data_path.name} hecha por {valid} "
                f"(primaria {primary or 'desconocida'}), esperado {expected_fpr}")
        # La confianza sigue fijada a la primaria configurada; una subclave
        # solo se acepta si gpg confirma que pertenece a esa primaria.
        if primary and primary != expected_fpr:
            raise PacmanError(
                f"firma Pacman de {data_path.name} con primaria {primary}, "
                f"esperado {expected_fpr}")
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
    depends_groups = (
        rec.get("depends_groups") if isinstance(rec.get("depends_groups"),
                                                list) else None)
    if depends_groups is None:
        raw_dep = rec.get("depends")
        if isinstance(raw_dep, list) and raw_dep and isinstance(raw_dep[0],
                                                               dict):
            # Lista ya normalizada de parse_dep_field: cada dict es un token;
            # se agrupan por nombre repetido no es posible; conservar como
            # grupos unitarios y aplanar para compatibilidad.
            depends_groups = [[d] for d in raw_dep if isinstance(d, dict)]
            depends_flat = list(raw_dep)
        else:
            depends_groups = parse_dep_groups(raw_dep)
            depends_flat = parse_dep_field(raw_dep)
    else:
        depends_groups = [
            [d for d in (g if isinstance(g, list) else [g])
             if isinstance(d, dict)]
            for g in depends_groups
        ]
        depends_groups = [g for g in depends_groups if g]
        depends_flat = (
            list(rec.get("depends"))
            if isinstance(rec.get("depends"), list)
            and (not rec["depends"] or isinstance(rec["depends"][0], dict))
            else [alt for group in depends_groups for alt in group])
    return {
        "name": rec["name"],
        "version": rec["version"],
        "arch": rec["arch"] or arch,
        "filename": filename,
        "sha256": rec.get("sha256", ""),
        "url": url,
        "depends": depends_flat,
        "depends_groups": depends_groups,
        "build_depends": (
            parse_dep_field(rec.get("makedepends"))
            if not isinstance(rec.get("build_depends"), list)
            else rec.get("build_depends")),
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
