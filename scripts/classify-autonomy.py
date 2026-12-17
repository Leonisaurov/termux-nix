#!/usr/bin/env python3
"""Clasifica la autonomía S2 de un store path (o raíz extraída) de Termux.

Analizador estático puro Python (stdlib, offline): NO ejecuta binarios del
payload y no llama a readelf/ldd/patchelf. Lee ELF (32/64, little/big endian),
scripts, texto/configuración, symlinks (fail-closed sin seguirlos) y metadatos
`nix-support/termux-{meta,deps}` (ignora `termux-s2` y `control/`).

Clases (de menor a mayor dependencia funcional):
  autonomous        ya funciona aislado del $PREFIX global.
  path-adaptable    se adapta reescribiendo rutas en empaquetado (RUNPATH,
                    shebang, datos de texto).
  wrapper           necesita un wrapper de entorno (shebang env, LIBRARY_PATH,
                    PYTHONPATH, PERL5LIB, config/environment con prefijo).
  rebuild-required  necesita recompilar o revisión manual (rutas $PREFIX
                    embebidas en binarios, RUNPATH ausente/externo, ELF
                    truncado/no verificable).
  special           requisitos especiales de Android/sistema (setuid, daemons,
                    comandos privilegiados, libs de framework Android).

Precedencia determinista para la clase principal:
  special > rebuild-required > wrapper > path-adaptable > autonomous

Uso:
  classify-autonomy.py --root STORE_PATH [--prefix PREFIX] [--pname NAME]
  classify-autonomy.py --scan-dir STORE [--prefix PREFIX] [--out FILE]
  classify-autonomy.py --json ROOT1 ROOT2 ...
  classify-autonomy.py --catalog-tsv catalog.tsv --store-dir STORE_DIR \
      [--arch ARCH] [--prefix PREFIX] [--out FILE] [--json]

Modo catálogo (``--catalog-tsv``): lee ``catalog.tsv`` de 3 columnas
(nombre, versión, store path lógico), busca cada store path como
``STORE_DIR/<basename>`` (store ya extraído, sin ejecutar payload) y emite
un JSON determinista compatible con ``gen-flake.py --autonomy-json``:
``{"packages": {"<apt_name>": {"class": "<clase>", "storePath": "<store>"}}}``.
Lo ausente en el store, de otra arquitectura (sufijo ``-x86_64``/``-aarch64``
con ``--arch``), inválido o que haga fallar al clasificador se omite y se
anota en ``omitted`` (fail-closed: nunca se marca ``autonomous`` por error).

Salida: JSON determinista en stdout (y en --out si se indica) + resumen
humano en stderr (se omite con --json). Códigos: 0 ok, 2 error de uso/IO.
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import posixpath
import re
import stat
import struct
import sys
from pathlib import Path

DEFAULT_PREFIX = "/data/data/com.termux/files/usr"

# Rutas absolutas a /nix/store que no estén precedidas por otro carácter de
# ruta (evita confundir $PREFIX/nix/store, que es el store lógico de Termux).
STORE_REF_BYTES_RE = re.compile(
    rb"(?<![A-Za-z0-9._+/-])/nix/store(?:/[A-Za-z0-9+._?=-]+)*")
STORE_REF_STR_RE = re.compile(
    r"(?<![A-Za-z0-9._+/-])/nix/store(?:/[A-Za-z0-9+._?=-]+)*")


def _norm_path(value: str) -> str:
    value = value.rstrip("/")
    return value or "/"


def store_roots(prefix: str = DEFAULT_PREFIX,
                store_dir: str | Path | None = None) -> tuple[str, ...]:
    """Raíces de store lógicas aceptadas.

    En Termux el store lógico por defecto es ``$PREFIX/nix/store``. La raíz
    ``/nix/store`` solo se acepta si se configura explícitamente
    (``--store-dir /nix/store`` o una raíz de store real bajo ``/nix/store``).
    """
    pref = _norm_path(prefix)
    roots: list[str] = []
    if pref != "/":
        roots.append(pref + "/nix/store")
    if store_dir is not None and str(store_dir) != "":
        sd = _norm_path(str(store_dir))
        if sd not in roots:
            roots.append(sd)
    return tuple(roots)


def is_store_path(value: str, prefix: str = DEFAULT_PREFIX,
                  store_dir: str | Path | None = None) -> bool:
    """True si ``value`` está dentro de una raíz de store configurada."""
    if not value:
        return False
    for root in store_roots(prefix, store_dir):
        if value == root or value.startswith(root + "/"):
            return True
    return False


def is_dangling_store_path(value: str, prefix: str = DEFAULT_PREFIX,
                           store_dir: str | Path | None = None) -> bool:
    """True si es una ruta ``/nix/store/...`` que NO es el store configurado.

    En Termux ``/nix/store`` cuelga (el store real es ``$PREFIX/nix/store``):
    fail-closed, nunca se trata como autónoma salvo configuración explícita.
    """
    if not value or is_store_path(value, prefix, store_dir):
        return False
    return value == "/nix/store" or value.startswith("/nix/store/")


def is_prefix_path(value: str, prefix: str = DEFAULT_PREFIX,
                   store_dir: str | Path | None = None) -> bool:
    """Ruta mutable del prefijo (NO store): RUNPATH/shebang a reescribir."""
    if is_store_path(value, prefix, store_dir):
        return False
    pref = _norm_path(prefix)
    return value == pref or value.startswith(pref + "/")


def dangling_store_refs_bytes(data: bytes, prefix: str = DEFAULT_PREFIX,
                              store_dir: str | Path | None = None) -> list[tuple[int, str]]:
    if is_store_path("/nix/store", prefix, store_dir):
        return []
    refs: list[tuple[int, str]] = []
    for match in STORE_REF_BYTES_RE.finditer(data):
        value = match.group(0).decode("utf-8", "replace")
        if not is_store_path(value, prefix, store_dir):
            refs.append((match.start(), value))
    return refs


def dangling_store_refs_str(text: str, prefix: str = DEFAULT_PREFIX,
                            store_dir: str | Path | None = None) -> list[tuple[int, str]]:
    if is_store_path("/nix/store", prefix, store_dir):
        return []
    refs: list[tuple[int, str]] = []
    for match in STORE_REF_STR_RE.finditer(text):
        value = match.group(0)
        if not is_store_path(value, prefix, store_dir):
            refs.append((match.start(), value))
    return refs

# Orden de precedencia: primero el más restrictivo.
CLASSES = (
    "autonomous",
    "path-adaptable",
    "wrapper",
    "rebuild-required",
    "special",
)
PRECEDENCE = (
    "special",
    "rebuild-required",
    "wrapper",
    "path-adaptable",
    "autonomous",
)
RANK = {name: idx for idx, name in enumerate(PRECEDENCE)}

# Bibliotecas del sistema Bionic/Android que el linker resuelve sin prefijo.
BIONIC_SYSTEM_SONAMES = frozenset({
    "libc.so",
    "libm.so",
    "libdl.so",
    "liblog.so",
    "libandroid.so",
})

# Bibliotecas de framework Android que un paquete de usuario no debe enlazar.
ANDROID_FRAMEWORK_SONAMES = frozenset({
    "libandroid_runtime.so",
    "libbinder.so",
    "libcutils.so",
    "libgui.so",
    "libui.so",
    "libutils.so",
})

ENV_VAR_RE = re.compile(
    r"\b(?:PATH|LD_LIBRARY_PATH|LIBRARY_PATH|LD_PRELOAD|PERL5LIB|PYTHONPATH|"
    r"RUBYLIB|GEM_PATH|GEM_HOME|NODE_PATH|GOPATH|CLASSPATH|"
    r"PKG_CONFIG_PATH|XDG_DATA_DIRS|XDG_CONFIG_DIRS|MANPATH|INFOPATH)\b"
)
PRIV_RE = re.compile(
    r"(?:/system/(?:bin|xbin)/su|(?<![\w.])sudo(?![\w])|(?<![\w.])run-as(?![\w]))"
)
STORE_HASH_NAME_RE = re.compile(r"^[0-9a-z]{32}-(.+)$")

# Constantes ELF.
ELF_MAGIC = b"\x7fELF"
ET_REL = 1
ET_EXEC = 2
ET_DYN = 3
ET_CORE = 4

PT_LOAD = 1
PT_DYNAMIC = 2
PT_INTERP = 3

DT_NULL = 0
DT_NEEDED = 1
DT_STRTAB = 5
DT_STRSZ = 10
DT_SONAME = 14
DT_RPATH = 15
DT_RUNPATH = 29

ELF_MACHINES = {
    3: "x86",
    8: "mips",
    20: "ppc",
    21: "ppc64",
    40: "arm",
    62: "x86_64",
    183: "aarch64",
    243: "riscv",
}

METADATA_FILES = {
    "nix-support/termux-meta",
    "nix-support/termux-deps",
}
CONTROL_PREFIX = "nix-support/control/"


# ---------------------------------------------------------------------------
# Parser ELF puro Python
# ---------------------------------------------------------------------------

def _unpack(fmt: str, data: bytes, offset: int):
    size = struct.calcsize(fmt)
    if offset < 0 or offset + size > len(data):
        return None
    return struct.unpack_from(fmt, data, offset)


def parse_elf(data: bytes) -> dict:
    """Parsea cabecera, program headers y PT_DYNAMIC de un ELF.

    Nunca lanza excepción por datos truncados o basura: devuelve un dict con
    ok=False/truncated=True y los campos parciales que se hayan podido leer.
    """
    result: dict = {
        "ok": False,
        "error": None,
        "truncated": False,
        "bits": None,
        "endian": None,
        "e_type": None,
        "kind": None,
        "machine": None,
        "machine_name": None,
        "interp": None,
        "needed": [],
        "rpath": [],
        "runpath": [],
        "soname": None,
        "has_dynamic": False,
        "string_ranges": [],
    }

    if len(data) < 4 or data[:4] != ELF_MAGIC:
        result["error"] = "no es ELF (magic inválido)"
        return result
    if len(data) < 16:
        result["truncated"] = True
        result["error"] = "cabecera ELF truncada"
        return result

    ei_class = data[4]
    ei_data = data[5]
    if ei_class not in (1, 2):
        result["error"] = f"clase ELF desconocida ({ei_class})"
        return result
    if ei_data not in (1, 2):
        result["error"] = f"endianness ELF desconocida ({ei_data})"
        return result

    bits = 32 if ei_class == 1 else 64
    endian = "little" if ei_data == 1 else "big"
    result["bits"] = bits
    result["endian"] = endian
    fmt = "<" if endian == "little" else ">"

    if bits == 64:
        if len(data) < 64:
            result["truncated"] = True
            result["error"] = "cabecera ELF64 truncada"
            return result
        hdr = _unpack(fmt + "HHIQQQIHHHHHH", data, 16)
    else:
        if len(data) < 52:
            result["truncated"] = True
            result["error"] = "cabecera ELF32 truncada"
            return result
        hdr = _unpack(fmt + "HHIIIIIHHHHHH", data, 16)
    if hdr is None:
        result["truncated"] = True
        result["error"] = "cabecera ELF incompleta"
        return result

    (e_type, e_machine, _e_version, _e_entry, e_phoff, _e_shoff,
     _e_flags, _e_ehsize, e_phentsize, e_phnum, _e_shentsize, _e_shnum,
     _e_shstrndx) = hdr
    result["e_type"] = e_type
    result["machine"] = e_machine
    result["machine_name"] = ELF_MACHINES.get(e_machine, f"machine-{e_machine}")

    if e_type == ET_REL:
        result["kind"] = "rel"
    elif e_type == ET_EXEC:
        result["kind"] = "exec"
    elif e_type == ET_DYN:
        result["kind"] = "dyn"
    elif e_type == ET_CORE:
        result["kind"] = "core"
    else:
        result["kind"] = "other"

    ph_size = 56 if bits == 64 else 32
    phentsize = e_phentsize
    if e_phnum and (phentsize < ph_size or e_phoff == 0):
        result["truncated"] = True
        result["error"] = "tabla de program headers inválida"
        return result

    phdrs = []
    if e_phnum:
        if e_phoff > len(data):
            result["truncated"] = True
        else:
            avail = (len(data) - e_phoff) // phentsize if phentsize else 0
            if e_phnum > avail:
                result["truncated"] = True
            for i in range(min(e_phnum, avail)):
                off = e_phoff + i * phentsize
                if bits == 64:
                    packed = _unpack(fmt + "IIQQQQQQ", data, off)
                    if packed is None:
                        result["truncated"] = True
                        break
                    (p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz,
                     p_memsz, p_align) = packed
                else:
                    packed = _unpack(fmt + "IIIIIIII", data, off)
                    if packed is None:
                        result["truncated"] = True
                        break
                    (p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz,
                     p_flags, p_align) = packed
                phdrs.append({
                    "type": p_type,
                    "flags": p_flags,
                    "offset": p_offset,
                    "vaddr": p_vaddr,
                    "paddr": p_paddr,
                    "filesz": p_filesz,
                    "memsz": p_memsz,
                    "align": p_align,
                })

    load_segments = []
    dynamic_segments = []
    for ph in phdrs:
        if ph["type"] == PT_LOAD:
            load_segments.append(ph)
        elif ph["type"] == PT_INTERP:
            off = ph["offset"]
            size = ph["filesz"]
            if off > len(data):
                result["truncated"] = True
                continue
            if off + size > len(data):
                result["truncated"] = True
                size = max(0, len(data) - off)
            raw = data[off:off + size].split(b"\x00", 1)[0]
            result["interp"] = raw.decode("utf-8", "replace")
        elif ph["type"] == PT_DYNAMIC:
            dynamic_segments.append(ph)

    if result["interp"] is not None and result["e_type"] == ET_DYN:
        result["kind"] = "pie"

    if dynamic_segments:
        result["has_dynamic"] = True
        entry_size = 16 if bits == 64 else 8
        dyn_fmt = fmt + ("qQ" if bits == 64 else "iI")
        entries: list[tuple[int, int]] = []
        for ph in dynamic_segments:
            off = ph["offset"]
            size = ph["filesz"]
            if off > len(data):
                result["truncated"] = True
                continue
            if off + size > len(data):
                result["truncated"] = True
                size = max(0, len(data) - off)
            pos = off
            end = off + size
            while pos + entry_size <= end:
                packed = _unpack(dyn_fmt, data, pos)
                if packed is None:
                    result["truncated"] = True
                    break
                tag, val = packed
                entries.append((tag, val))
                pos += entry_size
                if tag == DT_NULL:
                    break

        strtab_vaddr = None
        strsz = None
        string_refs: list[tuple[int, int, int]] = []
        for tag, val in entries:
            if tag == DT_STRTAB and strtab_vaddr is None:
                strtab_vaddr = val
            elif tag == DT_STRSZ and strsz is None:
                strsz = val
            elif tag in (DT_NEEDED, DT_SONAME, DT_RPATH, DT_RUNPATH):
                string_refs.append((tag, val, tag))

        if string_refs:
            if strtab_vaddr is None:
                result["error"] = "DT_STRTAB ausente con referencias de cadena"
                return result

            def vaddr_to_offset(vaddr: int):
                for seg in load_segments:
                    start = seg["vaddr"]
                    end = start + seg["filesz"]
                    if start <= vaddr < end:
                        return seg["offset"] + (vaddr - start)
                # Fallback permisivo para ELF sintéticos sin PT_LOAD mapeado.
                if 0 <= vaddr < len(data):
                    return vaddr
                return None

            strtab_off = vaddr_to_offset(strtab_vaddr)
            if strtab_off is None or strtab_off >= len(data):
                result["error"] = "DT_STRTAB fuera del archivo"
                return result
            max_len = len(data) - strtab_off
            if strsz is None:
                strsz = max_len
            elif strtab_off + strsz > len(data):
                result["truncated"] = True
                strsz = max_len
            strtab_end = min(strtab_off + int(strsz), len(data))

            def get_string(str_off: int):
                start = strtab_off + int(str_off)
                if start < strtab_off or start >= strtab_end:
                    return "", None
                end = data.find(b"\x00", start, strtab_end)
                if end == -1:
                    result["truncated"] = True
                    end = strtab_end
                value = data[start:end].decode("utf-8", "replace")
                return value, (start, end - start)

            for tag, val, _ in string_refs:
                value, span = get_string(val)
                if span is not None:
                    result["string_ranges"].append(
                        {"offset": span[0], "length": span[1], "tag": tag}
                    )
                if tag == DT_NEEDED:
                    result["needed"].append(value)
                elif tag == DT_RPATH:
                    result["rpath"].append(value)
                elif tag == DT_RUNPATH:
                    result["runpath"].append(value)
                elif tag == DT_SONAME:
                    result["soname"] = value

    if result["truncated"] and result["error"] is None:
        result["error"] = "ELF truncado"
    if result["error"] is None:
        result["ok"] = True
    return result


# ---------------------------------------------------------------------------
# Utilidades de hallazgos y prefijo
# ---------------------------------------------------------------------------

def finding(cls: str, file: str, type_: str, detail: str) -> dict:
    return {"class": cls, "file": file, "type": type_, "detail": detail}


def prefix_refs_bytes(data: bytes, prefix: bytes) -> list[tuple[int, str]]:
    """Devuelve (posición, 'store'|'prefix') para cada aparición del prefijo.

    Las referencias a `<prefix>/nix/store/...` son referencias Nix válidas a
    otro store path y no cuentan como fuga al prefijo mutable.
    """
    refs: list[tuple[int, str]] = []
    if not prefix:
        return refs
    start = 0
    while True:
        idx = data.find(prefix, start)
        if idx < 0:
            break
        after = idx + len(prefix)
        suffix = data[after:after + 12]
        kind = "store" if suffix.startswith(b"/nix/store/") else "prefix"
        refs.append((idx, kind))
        start = after
    return refs


def prefix_refs_str(text: str, prefix: str) -> list[tuple[int, str]]:
    refs: list[tuple[int, str]] = []
    if not prefix:
        return refs
    start = 0
    while True:
        idx = text.find(prefix, start)
        if idx < 0:
            break
        after = idx + len(prefix)
        suffix = text[after:after + 12]
        kind = "store" if suffix.startswith("/nix/store/") else "prefix"
        refs.append((idx, kind))
        start = after
    return refs


def _line_at(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end < 0:
        end = len(text)
    return text[start:end].strip()[:160]


def _snippet_bytes(data: bytes, pos: int, prefix_len: int) -> str:
    lo = max(0, pos - 24)
    hi = min(len(data), pos + prefix_len + 56)
    chunk = data[lo:hi]
    printable = "".join(
        chr(b) if 32 <= b < 127 else "." for b in chunk
    )
    return printable


# ---------------------------------------------------------------------------
# Análisis de archivos
# ---------------------------------------------------------------------------

def _analyze_shebang(rel: str, line: str, prefix: str, findings: list,
                     store_dir: str | Path | None = None) -> None:
    rest = line[2:].strip()
    if not rest:
        findings.append(finding(
            "wrapper", rel, "shebang-empty",
            "shebang sin intérprete; requiere wrapper",
        ))
        return
    interp = rest.split(None, 1)[0]
    if interp == "/usr/bin/env" or interp == "env":
        findings.append(finding(
            "wrapper", rel, "shebang-env",
            f"shebang {line!r} usa /usr/bin/env (no existe en Android)",
        ))
    elif is_store_path(interp, prefix, store_dir):
        findings.append(finding(
            "autonomous", rel, "shebang-store",
            f"intérprete en store path: {interp}",
        ))
    elif is_dangling_store_path(interp, prefix, store_dir):
        findings.append(finding(
            "rebuild-required", rel, "shebang-dangling-store",
            f"intérprete /nix/store colgante/no configurado: {interp}",
        ))
    elif interp == prefix or interp.startswith(prefix + "/"):
        findings.append(finding(
            "path-adaptable", rel, "shebang-prefix",
            f"intérprete bajo prefijo mutable: {interp}",
        ))
    elif interp.startswith("/system/bin/"):
        findings.append(finding(
            "autonomous", rel, "shebang-system",
            f"intérprete del sistema Android: {interp}",
        ))
    elif interp.startswith("/bin/") or interp.startswith("/usr/"):
        findings.append(finding(
            "wrapper", rel, "shebang-system-path",
            f"intérprete {interp} no existe en Android; requiere wrapper",
        ))
    elif interp.startswith("/"):
        findings.append(finding(
            "wrapper", rel, "shebang-other",
            f"intérprete absoluto no estándar: {interp}",
        ))
    else:
        findings.append(finding(
            "wrapper", rel, "shebang-relative",
            f"intérprete relativo no soportado por el kernel: {interp}",
        ))


def _analyze_text(rel: str, data: bytes, prefix: str, findings: list,
                  store_dir: str | Path | None = None) -> None:
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    is_script = text.startswith("#!")
    if is_script and lines:
        _analyze_shebang(rel, lines[0], prefix, findings, store_dir)

    # Comandos privilegiados / Android-específicos.
    for lineno, line in enumerate(lines, 1):
        m = PRIV_RE.search(line)
        if m:
            findings.append(finding(
                "special", rel, "privileged-command",
                f"línea {lineno}: {line.strip()[:120]}",
            ))
            break

    dangling_lines: list[tuple[int, str, str]] = []
    bad_lines: list[tuple[int, str]] = []
    for lineno, line in enumerate(lines, 1):
        if is_script and lineno == 1:
            continue
        drefs = dangling_store_refs_str(line, prefix, store_dir)
        if drefs:
            dangling_lines.append((lineno, line, drefs[0][1]))
        refs = prefix_refs_str(line, prefix)
        if any(kind == "prefix" for _, kind in refs):
            bad_lines.append((lineno, line))

    if dangling_lines:
        first_lineno, first_line, first_ref = dangling_lines[0]
        if is_script:
            dtype = "script-dangling-store"
        elif rel.startswith("etc/"):
            dtype = "config-dangling-store"
        else:
            dtype = "text-dangling-store"
        findings.append(finding(
            "rebuild-required", rel, dtype,
            f"/nix/store colgante/no configurado ({first_ref}); "
            f"línea {first_lineno}: {first_line.strip()[:120]}",
        ))

    if not bad_lines:
        if is_script and not any(
            f["file"] == rel and f["class"] != "special" for f in findings
        ):
            findings.append(finding(
                "autonomous", rel, "script-autonomous",
                "script sin dependencia del prefijo",
            ))
        return

    first_lineno, first_line = bad_lines[0]
    env_hit = any(ENV_VAR_RE.search(line) for _, line in bad_lines)
    detail = f"línea {first_lineno}: {first_line.strip()[:120]}"
    if env_hit:
        findings.append(finding(
            "wrapper", rel, "script-env-prefix" if is_script else "config-env-prefix",
            f"variable de entorno con prefijo; {detail}",
        ))
    elif is_script:
        findings.append(finding(
            "path-adaptable", rel, "script-prefix",
            f"ruta de prefijo reescribible en script; {detail}",
        ))
    elif rel.startswith("etc/"):
        findings.append(finding(
            "wrapper", rel, "config-prefix",
            f"configuración con prefijo bajo etc/; {detail}",
        ))
    else:
        findings.append(finding(
            "path-adaptable", rel, "text-prefix",
            f"ruta de prefijo reescribible en texto; {detail}",
        ))


def _analyze_elf(rel: str, data: bytes, prefix: str, findings: list,
                 store_dir: str | Path | None = None) -> dict:
    info = parse_elf(data)
    if not info["ok"]:
        if info.get("truncated"):
            findings.append(finding(
                "rebuild-required", rel, "elf-truncated",
                info.get("error") or "ELF truncado; no se puede demostrar autonomía",
            ))
        else:
            findings.append(finding(
                "rebuild-required", rel, "elf-invalid",
                info.get("error") or "ELF inválido; no se puede demostrar autonomía",
            ))
        return info

    before = len(findings)
    e_type = info["e_type"]
    if e_type == ET_REL:
        findings.append(finding(
            "rebuild-required", rel, "elf-relocatable",
            "objeto ELF relocatable (ET_REL) no enlazado",
        ))
        return info
    if e_type == ET_CORE:
        findings.append(finding(
            "special", rel, "elf-core",
            "core dump ELF (ET_CORE)",
        ))
        return info

    interp = info["interp"]
    needed = info["needed"]
    prefix_b = prefix.encode("utf-8", "replace")

    # Referencias al prefijo en el binario, descontando las que ya se
    # explican por DT_RPATH/DT_RUNPATH o por store paths Nix.
    accounted: set[int] = set()
    for span in info["string_ranges"]:
        if span["tag"] in (DT_RPATH, DT_RUNPATH):
            for pos in range(span["offset"], span["offset"] + span["length"]):
                accounted.add(pos)
    embedded: list[int] = []
    for pos, kind in prefix_refs_bytes(data, prefix_b):
        if kind == "store":
            continue
        if pos in accounted:
            continue
        embedded.append(pos)
    dangling_embedded: list[tuple[int, str]] = []
    for pos, ref in dangling_store_refs_bytes(data, prefix, store_dir):
        if pos in accounted:
            continue
        dangling_embedded.append((pos, ref))

    needed_system = []
    needed_non_system = []
    for soname in needed:
        base = os.path.basename(soname)
        if soname.startswith("/system/"):
            findings.append(finding(
                "special", rel, "elf-needed-system-absolute",
                f"DT_NEEDED absoluto de sistema: {soname}",
            ))
        elif soname.startswith("/") or soname.startswith(prefix + "/"):
            findings.append(finding(
                "rebuild-required", rel, "elf-needed-absolute",
                f"DT_NEEDED con ruta absoluta: {soname}",
            ))
        elif base in BIONIC_SYSTEM_SONAMES:
            needed_system.append(soname)
        elif base in ANDROID_FRAMEWORK_SONAMES:
            findings.append(finding(
                "special", rel, "elf-android-framework-dep",
                f"DT_NEEDED de framework Android: {soname}",
            ))
        else:
            needed_non_system.append(soname)

    has_dynamic = info["has_dynamic"]
    is_static = not has_dynamic and interp is None
    if is_static:
        if embedded:
            findings.append(finding(
                "rebuild-required", rel, "elf-embedded-prefix",
                f"{len(embedded)} ruta(s) de prefijo embebida(s); "
                f"ej.: {_snippet_bytes(data, embedded[0], len(prefix_b))}",
            ))
        if dangling_embedded:
            findings.append(finding(
                "rebuild-required", rel, "elf-dangling-store",
                f"{len(dangling_embedded)} referencia(s) a /nix/store "
                f"colgante/no configurado; ej.: {dangling_embedded[0][1]}",
            ))
        if len(findings) == before:
            findings.append(finding(
                "autonomous", rel, "elf-static",
                f"ELF estático ({info['bits']} bits, {info['machine_name']})",
            ))
        return info

    # PT_INTERP: Bionic espera /system/bin/linker64 o /system/bin/linker.
    if interp is not None:
        if interp in ("/system/bin/linker64", "/system/bin/linker"):
            pass
        elif is_store_path(interp, prefix, store_dir):
            findings.append(finding(
                "autonomous", rel, "elf-interp-store",
                f"intérprete ELF en store path: {interp}",
            ))
        elif is_dangling_store_path(interp, prefix, store_dir):
            findings.append(finding(
                "rebuild-required", rel, "elf-interp-dangling-store",
                f"PT_INTERP a /nix/store colgante/no configurado: {interp}",
            ))
        elif interp == prefix or interp.startswith(prefix + "/"):
            findings.append(finding(
                "rebuild-required", rel, "elf-interp-prefix",
                f"PT_INTERP bajo prefijo mutable: {interp}",
            ))
        elif "ld-linux" in interp or "ld-musl" in interp or "ld.so" in interp:
            findings.append(finding(
                "rebuild-required", rel, "elf-interp-glibc",
                f"PT_INTERP no Bionic: {interp}",
            ))
        elif interp.startswith("/system/"):
            findings.append(finding(
                "special", rel, "elf-interp-system",
                f"PT_INTERP de sistema no estándar: {interp}",
            ))
        else:
            findings.append(finding(
                "rebuild-required", rel, "elf-interp-unknown",
                f"PT_INTERP desconocido: {interp}",
            ))
    elif e_type == ET_EXEC and needed:
        findings.append(finding(
            "rebuild-required", rel, "elf-missing-interp",
            "ELF ejecutable dinámico sin PT_INTERP",
        ))

    # RPATH/RUNPATH.
    rp_entries: list[tuple[str, str]] = []
    for value in info["rpath"]:
        for entry in value.split(":"):
            entry = entry.strip()
            if entry:
                rp_entries.append(("RPATH", entry))
    for value in info["runpath"]:
        for entry in value.split(":"):
            entry = entry.strip()
            if entry:
                rp_entries.append(("RUNPATH", entry))

    has_rp = bool(rp_entries)
    for tag_name, entry in rp_entries:
        if (
            entry == "$ORIGIN"
            or entry.startswith("$ORIGIN/")
            or entry == "${ORIGIN}"
            or entry.startswith("${ORIGIN}/")
        ):
            continue
        if is_store_path(entry, prefix, store_dir):
            continue
        if is_dangling_store_path(entry, prefix, store_dir):
            findings.append(finding(
                "rebuild-required", rel, "elf-runpath-dangling-store",
                f"{tag_name} apunta a /nix/store colgante/no configurado: {entry}",
            ))
            continue
        if entry == prefix or entry.startswith(prefix + "/"):
            findings.append(finding(
                "path-adaptable", rel, "elf-runpath-prefix",
                f"{tag_name} apunta al prefijo mutable: {entry}",
            ))
        else:
            findings.append(finding(
                "rebuild-required", rel, "elf-runpath-external",
                f"{tag_name} apunta a ruta externa: {entry}",
            ))

    if needed_non_system and not has_rp:
        findings.append(finding(
            "rebuild-required", rel, "elf-missing-runpath",
            "NEEDED fuera de sistema sin RUNPATH/RPATH: "
            + " ".join(needed_non_system),
        ))

    if embedded:
        findings.append(finding(
            "rebuild-required", rel, "elf-embedded-prefix",
            f"{len(embedded)} ruta(s) de prefijo embebida(s); "
            f"ej.: {_snippet_bytes(data, embedded[0], len(prefix_b))}",
        ))
    if dangling_embedded:
        findings.append(finding(
            "rebuild-required", rel, "elf-dangling-store",
            f"{len(dangling_embedded)} referencia(s) a /nix/store "
            f"colgante/no configurado; ej.: {dangling_embedded[0][1]}",
        ))

    if len(findings) == before:
        if needed_non_system:
            detail = "ELF con NEEDED no-sistema bajo $ORIGIN: " + " ".join(needed_non_system)
            type_ = "elf-origin-relative"
        else:
            detail = "ELF dinámico con NEEDED solo Bionic"
            type_ = "elf-dynamic-bionic"
        findings.append(finding("autonomous", rel, type_, detail))
    return info


# ---------------------------------------------------------------------------
# Recorrido de una raíz y documento
# ---------------------------------------------------------------------------

def _analyze_symlink(rel: str, path: Path, root: Path, prefix: str,
                     findings: list, store_dir: str | Path | None = None) -> None:
    """Clasifica un symlink sin seguirlo (fail-closed).

    - relativo interno válido (destino existe dentro de la raíz): normal.
    - relativo que escapa de la raíz, colgante o en ciclo: rebuild-required.
    - absoluto al store configurado existente o /system: permitido (autonomous).
    - absoluto a /nix/store no configurado/colgante: rebuild-required.
    - absoluto al prefijo mutable: path-adaptable.
    - absoluto fuera de store/prefijo/sistema: rebuild-required.
    """
    try:
        target = os.readlink(path)
    except OSError as exc:
        findings.append(finding(
            "rebuild-required", rel, "symlink-unreadable",
            f"no se pudo leer symlink: {exc}",
        ))
        return
    if not target:
        findings.append(finding(
            "rebuild-required", rel, "symlink-invalid",
            "symlink con destino vacío",
        ))
        return
    prefix_norm = prefix.rstrip("/") or "/"

    if not os.path.isabs(target):
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        joined = posixpath.join(parent_rel, target) if parent_rel else target
        cand = posixpath.normpath(joined)
        if cand == ".." or cand.startswith("../"):
            findings.append(finding(
                "rebuild-required", rel, "symlink-escapes-root",
                f"symlink relativo escapa de la raíz: {target}",
            ))
            return
        target_path = root / cand
        try:
            os.stat(target_path)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                findings.append(finding(
                    "rebuild-required", rel, "symlink-cycle",
                    f"ciclo de symlinks: {target}",
                ))
            elif exc.errno in (errno.ENOENT, errno.ENOTDIR):
                findings.append(finding(
                    "rebuild-required", rel, "symlink-dangling",
                    f"symlink colgante: {target}",
                ))
            else:
                findings.append(finding(
                    "rebuild-required", rel, "symlink-unreadable",
                    f"no se pudo resolver symlink {target}: {exc}",
                ))
            return
        return

    target_norm = posixpath.normpath(target)
    store_like = (
        is_store_path(target_norm, prefix, store_dir)
        or is_dangling_store_path(target_norm, prefix, store_dir)
    )
    if store_like:
        if not is_store_path(target_norm, prefix, store_dir):
            # Fail-closed: /nix/store no es el store lógico de Termux salvo
            # configuración explícita; aunque el host lo tenga, no es válido
            # para el dispositivo.
            findings.append(finding(
                "rebuild-required", rel, "symlink-dangling",
                f"symlink a store /nix/store colgante/no configurado: {target_norm}",
            ))
            return
        # Un symlink a un store configurado debe resolverse a un path
        # existente; si está colgante no se marca autónomo.
        try:
            os.stat(target_norm)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                findings.append(finding(
                    "rebuild-required", rel, "symlink-cycle",
                    f"ciclo de symlinks al store: {target_norm}",
                ))
            elif exc.errno in (errno.ENOENT, errno.ENOTDIR):
                findings.append(finding(
                    "rebuild-required", rel, "symlink-dangling",
                    f"symlink a store colgante: {target_norm}",
                ))
            else:
                findings.append(finding(
                    "rebuild-required", rel, "symlink-unreadable",
                    f"no se pudo resolver symlink al store {target_norm}: {exc}",
                ))
            return
        findings.append(finding(
            "autonomous", rel, "symlink-store",
            f"symlink a store Nix: {target_norm}",
        ))
    elif target_norm == prefix_norm or target_norm.startswith(prefix_norm + "/"):
        findings.append(finding(
            "path-adaptable", rel, "symlink-prefix",
            f"symlink a prefijo mutable: {target_norm}",
        ))
    elif target_norm.startswith("/system/"):
        findings.append(finding(
            "autonomous", rel, "symlink-system",
            f"symlink a ruta del sistema Android: {target_norm}",
        ))
    else:
        findings.append(finding(
            "rebuild-required", rel, "symlink-external",
            f"symlink absoluto fuera de store/prefijo permitido: {target_norm}",
        ))


def _walk_files(root: Path):
    """Recorre determinísticamente sin seguir symlinks (los reporta)."""
    stack: list[tuple[Path, str]] = [(root, "")]
    while stack:
        dirpath, relbase = stack.pop()
        try:
            entries = sorted(os.scandir(dirpath), key=lambda e: e.name)
        except OSError as exc:
            yield relbase or ".", None, exc
            continue
        subdirs: list[tuple[Path, str]] = []
        for entry in entries:
            rel = f"{relbase}/{entry.name}" if relbase else entry.name
            try:
                if entry.is_symlink():
                    yield rel, Path(entry.path), None
                elif entry.is_dir(follow_symlinks=False):
                    subdirs.append((Path(entry.path), rel))
                elif entry.is_file(follow_symlinks=False):
                    yield rel, Path(entry.path), None
            except OSError as exc:
                yield rel, None, exc
        # LIFO: invertir para procesar en orden ascendente determinista.
        for item in reversed(subdirs):
            stack.append(item)


def _pname_from_root(root: Path, meta: dict, explicit: str | None) -> str:
    if explicit:
        return explicit
    if meta.get("pname"):
        return meta["pname"]
    base = root.name
    match = STORE_HASH_NAME_RE.match(base)
    return match.group(1) if match else base


def classify_root(
    root: Path | str,
    prefix: str = DEFAULT_PREFIX,
    pname: str | None = None,
    store_dir: str | Path | None = None,
) -> dict:
    root = Path(root)
    findings: list[dict] = []
    meta: dict = {}
    pname_from_meta = None
    declared_deps: list[str] = []
    architectures: list[str] = []

    for rel, path, err in _walk_files(root):
        if err is not None or path is None:
            findings.append(finding(
                "rebuild-required", rel, "unreadable",
                f"no se pudo leer: {err}",
            ))
            continue
        rel = rel.replace(os.sep, "/")

        try:
            mode = path.lstat().st_mode
        except OSError as exc:
            findings.append(finding(
                "rebuild-required", rel, "unreadable",
                f"no se pudo stat: {exc}",
            ))
            continue

        if stat.S_ISLNK(mode):
            _analyze_symlink(rel, path, root, prefix, findings, store_dir)
            continue

        if mode & (stat.S_ISUID | stat.S_ISGID):
            findings.append(finding(
                "special", rel, "setuid-setgid",
                "archivo con bit setuid/setgid",
            ))

        if (
            rel.startswith("etc/service/")
            or rel.startswith("etc/init.d/")
            or rel.startswith("var/service/")
        ):
            findings.append(finding(
                "special", rel, "daemon-service",
                f"archivo de servicio/daemon: {rel}",
            ))

        if rel in ("bin/su", "bin/sudo"):
            findings.append(finding(
                "special", rel, "privileged-binary",
                f"binario privilegiado: {rel}",
            ))

        if rel == "nix-support/termux-meta":
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                findings.append(finding(
                    "rebuild-required", rel, "unreadable", f"no se pudo leer: {exc}",
                ))
                continue
            meta["termux_meta"] = text
            pname_from_meta = None
            for line in text.splitlines():
                if line.startswith("pkg="):
                    value = line.split("=", 1)[1].strip()
                    if value:
                        pname_from_meta = value
                    break
            if pname_from_meta is None and text:
                # Formato antiguo del fixture: "nombre versión ..."
                first = text.splitlines()[0].strip()
                if first:
                    pname_from_meta = first.split()[0]
            if pname_from_meta:
                meta["pname"] = pname_from_meta
            continue
        if rel == "nix-support/termux-deps":
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                findings.append(finding(
                    "rebuild-required", rel, "unreadable", f"no se pudo leer: {exc}",
                ))
                continue
            declared_deps = [line.strip() for line in text.splitlines() if line.strip()]
            # Los deps pueden venir separados por espacios en una línea.
            if len(declared_deps) == 1:
                declared_deps = text.split()
            meta["declared_deps"] = declared_deps
            continue
        if rel.startswith(CONTROL_PREFIX):
            # Metadata de mantenimiento dpkg (postinst/prerm/conffiles):
            # no es payload de runtime S2; se conserva para la capa S1.
            continue
        if rel == "nix-support/termux-s2":
            # Metadatos deterministas del adaptador S2 (origen/clase/
            # transformaciones): no son payload ejecutable y no deben contar
            # como fuga de prefijo al reclasificar un path adaptado.
            continue

        try:
            data = path.read_bytes()
        except OSError as exc:
            findings.append(finding(
                "rebuild-required", rel, "unreadable",
                f"no se pudo leer: {exc}",
            ))
            continue

        if data.startswith(ELF_MAGIC):
            info = _analyze_elf(rel, data, prefix, findings, store_dir)
            if info.get("machine_name"):
                architectures.append(info["machine_name"])
        elif b"\x00" not in data:
            _analyze_text(rel, data, prefix, findings, store_dir)
        else:
            prefix_b = prefix.encode("utf-8", "replace")
            refs = [pos for pos, kind in prefix_refs_bytes(data, prefix_b)
                    if kind == "prefix"]
            if refs:
                findings.append(finding(
                    "rebuild-required", rel, "binary-prefix",
                    f"binario no-ELF con prefijo embebido; "
                    f"ej.: {_snippet_bytes(data, refs[0], len(prefix_b))}",
                ))
            dangling = dangling_store_refs_bytes(data, prefix, store_dir)
            if dangling:
                findings.append(finding(
                    "rebuild-required", rel, "binary-dangling-store",
                    f"binario no-ELF con /nix/store colgante/no configurado; "
                    f"ej.: {dangling[0][1]}",
                ))

    # Orden final estable por archivo/tipo para el JSON, independiente de la
    # precedencia usada para elegir la clase principal.
    findings.sort(key=lambda f: (f["file"], f["type"], f["class"], f["detail"]))

    if findings:
        principal = min(
            (f["class"] for f in findings),
            key=lambda c: RANK[c],
        )
    else:
        principal = "autonomous"

    reasons_set = set()
    for f in findings:
        reasons_set.add(f"{f['class']}: {f['file']}: {f['type']}: {f['detail']}")
    if not findings:
        reasons = ["sin hallazgos: no se detectó dependencia del prefijo"]
    else:
        reasons = sorted(reasons_set, key=lambda line: (
            RANK[line.split(":", 1)[0]],
            line,
        ))

    result = {
        "root": str(root),
        "pname": _pname_from_root(root, {"pname": pname_from_meta}, pname),
        "class": principal,
        "findings": findings,
        "reasons": reasons,
        "meta": meta,
    }
    if architectures:
        result["architectures"] = sorted(set(architectures))
    return result


def classify_roots(
    roots: list[Path | str],
    prefix: str = DEFAULT_PREFIX,
    pname: str | None = None,
    store_dir: str | Path | None = None,
) -> dict:
    results = []
    counts = {c: 0 for c in CLASSES}
    for root in roots:
        res = classify_root(root, prefix=prefix, pname=pname, store_dir=store_dir)
        results.append(res)
        counts[res["class"]] = counts.get(res["class"], 0) + 1
    return {
        "schema": 1,
        "prefix": prefix,
        "storeRoots": list(store_roots(prefix, store_dir)),
        "classes": list(CLASSES),
        "precedence": list(PRECEDENCE),
        "results": results,
        "summary": {
            "total": len(results),
            "by_class": {c: counts[c] for c in CLASSES},
        },
    }


def json_document(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def format_summary(doc: dict) -> str:
    lines = [
        f"prefix: {doc['prefix']}",
        f"total: {doc['summary']['total']}",
    ]
    for cls in CLASSES:
        lines.append(f"  {cls}: {doc['summary']['by_class'].get(cls, 0)}")
    for res in doc["results"]:
        lines.append(f"{res['class']}\t{res['pname']}\t{res['root']}")
        if res["class"] != "autonomous" and res["reasons"]:
            lines.append(f"  reason: {res['reasons'][0]}")
    return "\n".join(lines) + "\n"


def collect_roots(
    positional: list[Path],
    opt_roots: list[Path],
    scan_dirs: list[Path],
) -> tuple[list[Path], str | None]:
    roots: list[Path] = []
    for root in list(positional) + list(opt_roots):
        if not root.is_dir():
            return [], f"root inexistente o no es directorio: {root}"
        roots.append(root)
    for scan_dir in scan_dirs:
        if not scan_dir.is_dir():
            return [], f"--scan-dir inexistente o no es directorio: {scan_dir}"
        try:
            entries = sorted(os.scandir(scan_dir), key=lambda e: e.name)
        except OSError as exc:
            return [], f"no se pudo leer {scan_dir}: {exc}"
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    roots.append(Path(entry.path))
            except OSError:
                continue
    if not roots:
        return [], "no hay raíces que clasificar"
    return roots, None


def load_catalog_tsv(path: Path) -> dict[str, dict]:
    """Lee catalog.tsv de 3 columnas (nombre, versión, store path)."""
    rows: dict[str, dict] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, version, store_path = parts[0].strip(), parts[1], parts[2].strip()
        if not name or not store_path:
            continue
        rows[name] = {"version": version, "storePath": store_path}
    return rows


def _store_basename(store_path: str) -> str | None:
    base = store_path.rstrip("/").rsplit("/", 1)[-1]
    if base in ("", ".", "..") or "/" in base:
        return None
    return base


def _arch_matches(store_path: str, arch: str | None) -> bool:
    """Filtra paths de otra arquitectura cuando se conoce el sufijo.

    Los nombres sin sufijo de arquitectura reconocido (p. ej. paquetes
    propios del catálogo) se aceptan: `catalog.tsv` ya es por arquitectura,
    así que un path inexistente en el store se omite más adelante.
    """
    if not arch:
        return True
    base = _store_basename(store_path) or ""
    for candidate in ("x86_64", "aarch64", "all"):
        if base.endswith("-" + candidate):
            return candidate == arch or candidate == "all"
    return True


def generate_catalog_autonomy(
    catalog_tsv: Path,
    store_dir: Path,
    arch: str | None = None,
    prefix: str = DEFAULT_PREFIX,
) -> dict:
    """Clasifica un store extraído según catalog.tsv (sin ejecutar payload).

    Emite un documento determinista compatible con gen-flake.py
    --autonomy-json. Cualquier fallo individual (store ausente, arquitectura
    distinta, clasificador que lanza, clase inesperada) se omite y anota en
    ``omitted``: fail-closed, nunca se inventa ``autonomous``.
    """
    rows = load_catalog_tsv(Path(catalog_tsv))
    store_dir = Path(store_dir)
    if not store_dir.is_dir():
        raise NotADirectoryError(f"store-dir inexistente o no es directorio: {store_dir}")
    packages: dict[str, dict] = {}
    omitted: dict[str, str] = {}
    counts = {c: 0 for c in CLASSES}
    for name in sorted(rows):
        row = rows[name]
        store_path = row["storePath"]
        if not _arch_matches(store_path, arch):
            omitted[name] = f"arquitectura distinta de {arch}"
            continue
        base = _store_basename(store_path)
        if base is None:
            omitted[name] = f"store path inválido: {store_path}"
            continue
        root = store_dir / base
        if not root.is_dir():
            omitted[name] = "store path ausente en --store-dir"
            continue
        try:
            result = classify_root(
                root, prefix=prefix, pname=name, store_dir=store_dir)
        except Exception as exc:  # fail-closed: jamás autonomous por excepción
            omitted[name] = f"clasificador falló: {type(exc).__name__}: {exc}"
            continue
        cls = result.get("class")
        if cls not in CLASSES:
            omitted[name] = f"clase inesperada: {cls!r}"
            continue
        packages[name] = {"class": cls, "storePath": store_path}
        counts[cls] = counts.get(cls, 0) + 1
    return {
        "schema": 1,
        "mode": "catalog",
        "arch": arch or "",
        "prefix": prefix,
        "storeRoots": list(store_roots(prefix, store_dir)),
        "classes": list(CLASSES),
        "packages": packages,
        "omitted": {k: omitted[k] for k in sorted(omitted)},
        "summary": {
            "catalog": len(rows),
            "classified": len(packages),
            "omitted": len(omitted),
            "by_class": {c: counts[c] for c in CLASSES},
        },
    }


def format_catalog_summary(doc: dict) -> str:
    lines = [
        f"prefix: {doc['prefix']}",
        f"arch: {doc.get('arch') or '(sin filtro)'}",
        f"catalog: {doc['summary']['catalog']}",
        f"classified: {doc['summary']['classified']}",
        f"omitted: {doc['summary']['omitted']}",
    ]
    for cls in CLASSES:
        lines.append(f"  {cls}: {doc['summary']['by_class'].get(cls, 0)}")
    for name in sorted(doc["omitted"]):
        lines.append(f"omitted\t{name}\t{doc['omitted'][name]}")
    return "\n".join(lines) + "\n"


def _write_json_out(path: Path, text: str) -> bool:
    try:
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"error: no se pudo escribir {path}: {exc}", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Clasificador estático de autonomía S2 para store paths Termux-Nix",
    )
    ap.add_argument("roots", nargs="*", type=Path,
                    help="raíces extraídas / store paths a clasificar")
    ap.add_argument("--root", dest="opt_roots", action="append", default=[],
                    type=Path, help="store path o raíz extraída (repetible)")
    ap.add_argument("--scan-dir", dest="scan_dirs", action="append", default=[],
                    type=Path, help="directorio store: clasifica sus subdirectorios")
    ap.add_argument("--catalog-tsv", type=Path, default=None,
                    help="catalog.tsv (nombre, versión, store path) para modo catálogo")
    ap.add_argument("--store-dir", type=Path, default=None,
                    help="directorio store extraído para --catalog-tsv; "
                         "también se acepta como raíz de store lógica "
                         "(default lógica: $PREFIX/nix/store; /nix/store solo "
                         "si se configura --store-dir /nix/store)")
    ap.add_argument("--arch", default=None,
                    help="filtra por arquitectura en modo --catalog-tsv")
    ap.add_argument("--prefix", default=DEFAULT_PREFIX,
                    help=f"prefijo lógico de Termux (default: {DEFAULT_PREFIX})")
    ap.add_argument("--pname", help="nombre del paquete (solo con una raíz)")
    ap.add_argument("--out", type=Path, help="escribe el JSON a este archivo")
    ap.add_argument("--json", action="store_true",
                    help="stdout solo JSON (omite el resumen humano en stderr)")
    args = ap.parse_args(argv)

    if args.catalog_tsv is not None:
        if args.store_dir is None:
            print("error: --catalog-tsv requiere --store-dir", file=sys.stderr)
            return 2
        if args.roots or args.opt_roots or args.scan_dirs or args.pname:
            print("error: --catalog-tsv no admite raíces ni --pname",
                  file=sys.stderr)
            return 2
        if not args.catalog_tsv.is_file():
            print(f"error: catalog.tsv inexistente: {args.catalog_tsv}",
                  file=sys.stderr)
            return 2
        if not args.store_dir.is_dir():
            print(f"error: --store-dir inexistente o no es directorio: "
                  f"{args.store_dir}", file=sys.stderr)
            return 2
        try:
            doc = generate_catalog_autonomy(
                args.catalog_tsv, args.store_dir,
                arch=args.arch, prefix=args.prefix)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        text = json_document(doc)
        if args.out and not _write_json_out(args.out, text):
            return 2
        sys.stdout.write(text)
        if not args.json:
            sys.stderr.write(format_catalog_summary(doc))
        return 0

    roots, error = collect_roots(args.roots, args.opt_roots, args.scan_dirs)
    if error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.pname and len(roots) != 1:
        print("error: --pname requiere exactamente una raíz", file=sys.stderr)
        return 2

    doc = classify_roots(roots, prefix=args.prefix, pname=args.pname,
                         store_dir=args.store_dir)
    text = json_document(doc)

    if args.out and not _write_json_out(args.out, text):
        return 2

    sys.stdout.write(text)
    if not args.json:
        sys.stderr.write(format_summary(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
