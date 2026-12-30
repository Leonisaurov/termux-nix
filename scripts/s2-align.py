#!/usr/bin/env python3
"""Comprueba alineación de PT_LOAD ELF para páginas de 16 KiB (o 4 KiB).

Python stdlib, offline y determinista: no ejecuta binarios del payload ni
modifica los scripts del binding S2 (``classify-autonomy.py``,
``s2-adapt.py``, ``s2-build.py``). Escanea raíces/store paths extraídos y
marca todo ELF ejecutable/compartido (ET_EXEC/ET_DYN) con algún PT_LOAD cuyo
``p_align`` sea distinto de 0 y no cumpla la página objetivo. Semántica de
``p_align``: 0 se permite según la convención ELF (sin alineación
declarada); cualquier otro valor debe ser potencia de 2 y múltiplo de la
página objetivo (``>= page_size``). Un ELF ejecutable sin PT_LOAD se
considera inválido fail-closed. Los no-ELF y scripts se ignoran; los
errores de acceso/escaneo (directorios o ficheros ilegibles) se emiten como
hallazgos ``scan-error``/``elf-unreadable`` de clase ``rebuild-required``,
nunca como ``aligned:true``.

Valida además los límites de cada PT_LOAD (``p_offset + p_filesz`` dentro
del fichero, ``p_filesz <= p_memsz``, sin desbordamiento de ``p_vaddr +
p_memsz``) y la congruencia dirección/offset para la página solicitada
(``p_vaddr % page_size == p_offset % page_size`` y, si ``p_align > 1``,
módulo ``p_align``).

Salida: JSON determinista en stdout (y en --out si se indica) con hallazgos
``elf-align-4k``, ``elf-segment-bounds`` y ``elf-segment-congruence`` de clase
``rebuild-required``, mismo formato que los findings de
``classify-autonomy.py`` (``class``, ``file``, ``type``, ``detail``).
Códigos: 0 escaneo completado (modo informe por defecto); 1 hallazgos en
``--strict`` (cualificación); 2 uso o entrada inválida. El modo informe
histórico se conserva; los consumidores que exijan cualificación deben usar
``--strict``.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from pathlib import Path

ELF_MAGIC = b"\x7fELF"
PT_LOAD = 1
ET_REL = 1
ET_EXEC = 2
ET_DYN = 3
ET_CORE = 4
DEFAULT_PAGE_SIZE = 16384
SUPPORTED_PAGE_SIZES = (4096, 16384)


def parse_elf_load_aligns(data: bytes) -> dict:
    """Parsea cabecera ELF y devuelve los p_align de sus PT_LOAD.

    No lanza excepción: ante datos truncados/inválidos devuelve ok=False y
    error legible.
    """
    result: dict = {
        "ok": False,
        "error": None,
        "bits": None,
        "endian": None,
        "e_type": None,
        "load_aligns": [],
        "loads": [],
        "file_size": len(data),
    }
    if len(data) < 4 or data[:4] != ELF_MAGIC:
        result["error"] = "no es ELF (magic inválido)"
        return result
    if len(data) < 16:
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
    fmt = "<" if endian == "little" else ">"
    result["bits"] = bits
    result["endian"] = endian

    if bits == 64:
        if len(data) < 64:
            result["error"] = "cabecera ELF64 truncada"
            return result
        hdr = struct.unpack_from(fmt + "HHIQQQIHHHHHH", data, 16)
    else:
        if len(data) < 52:
            result["error"] = "cabecera ELF32 truncada"
            return result
        hdr = struct.unpack_from(fmt + "HHIIIIIHHHHHH", data, 16)
    (e_type, _e_machine, _e_version, _e_entry, e_phoff, _e_shoff,
     _e_flags, _e_ehsize, e_phentsize, e_phnum, _e_shentsize, _e_shnum,
     _e_shstrndx) = hdr
    result["e_type"] = e_type

    ph_size = 56 if bits == 64 else 32
    if e_phnum and (e_phentsize < ph_size or e_phoff == 0):
        result["error"] = "tabla de program headers inválida"
        return result
    if e_phoff > len(data):
        result["error"] = "tabla de program headers fuera del archivo"
        return result
    avail = (len(data) - e_phoff) // e_phentsize if e_phentsize else 0
    if e_phnum > avail:
        result["error"] = "tabla de program headers truncada"
        return result

    aligns: list[int] = []
    loads: list[dict] = []
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        if bits == 64:
            packed = struct.unpack_from(fmt + "IIQQQQQQ", data, off)
            p_type, p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, \
                p_memsz, p_align = packed
        else:
            packed = struct.unpack_from(fmt + "IIIIIIII", data, off)
            p_type, p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz, \
                p_flags, p_align = packed
        if p_type == PT_LOAD:
            aligns.append(p_align)
            loads.append({
                "index": idx,
                "flags": p_flags,
                "offset": p_offset,
                "vaddr": p_vaddr,
                "filesz": p_filesz,
                "memsz": p_memsz,
                "align": p_align,
            })
    result["load_aligns"] = aligns
    result["loads"] = loads
    result["ok"] = True
    return result


def _align_ok(align: int, page_size: int) -> bool:
    """p_align 0 válido; si no, potencia de 2 múltiplo de la página."""
    if align == 0:
        return True
    if align < page_size or align % page_size != 0:
        return False
    return (align & (align - 1)) == 0


def _validate_load(seg: dict, file_size: int, page_size: int,
                   bits: int) -> list[tuple[str, str]]:
    """Valida límites y congruencia de un PT_LOAD (AND-001)."""
    issues: list[tuple[str, str]] = []
    off = seg["offset"]
    vaddr = seg["vaddr"]
    filesz = seg["filesz"]
    memsz = seg["memsz"]
    align = seg["align"]
    idx = seg["index"]
    if filesz > memsz:
        issues.append((
            "elf-segment-bounds",
            f"PT_LOAD[{idx}] p_filesz (0x{filesz:x}) > p_memsz "
            f"(0x{memsz:x})",
        ))
    if off > file_size or filesz > file_size - off:
        issues.append((
            "elf-segment-bounds",
            f"PT_LOAD[{idx}] fuera del fichero: p_offset 0x{off:x} + "
            f"p_filesz 0x{filesz:x} > tamaño 0x{file_size:x}",
        ))
    limit = 1 << bits
    if vaddr >= limit or memsz > limit - vaddr:
        issues.append((
            "elf-segment-bounds",
            f"PT_LOAD[{idx}] desborda el espacio de direcciones: "
            f"p_vaddr 0x{vaddr:x} + p_memsz 0x{memsz:x}",
        ))
    if align > 1 and (vaddr - off) % align != 0:
        issues.append((
            "elf-segment-congruence",
            f"PT_LOAD[{idx}] p_vaddr 0x{vaddr:x} y p_offset 0x{off:x} no "
            f"son congruentes módulo p_align 0x{align:x}",
        ))
    if page_size > 0 and (vaddr - off) % page_size != 0:
        issues.append((
            "elf-segment-congruence",
            f"PT_LOAD[{idx}] p_vaddr 0x{vaddr:x} y p_offset 0x{off:x} no "
            f"son congruentes módulo página 0x{page_size:x}",
        ))
    return issues


def _walk_files(root: Path, scan_errors: list[dict]):
    """Recorre una raíz de forma determinista sin seguir symlinks.

    Cualquier OSError de escaneo se registra en ``scan_errors`` en vez de
    ignorarse (fail-closed).
    """
    stack: list[tuple[Path, str]] = [(root, "")]
    while stack:
        dirpath, relbase = stack.pop()
        try:
            with os.scandir(dirpath) as scan:
                entries = sorted(scan, key=lambda e: e.name)
        except OSError as exc:
            scan_errors.append({
                "file": relbase or ".",
                "type": "scan-error",
                "detail": f"no se pudo escanear el directorio: {exc}",
            })
            continue
        subdirs: list[tuple[Path, str]] = []
        for entry in entries:
            rel = f"{relbase}/{entry.name}" if relbase else entry.name
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append((Path(entry.path), rel))
                elif entry.is_file(follow_symlinks=False):
                    yield rel, Path(entry.path)
            except OSError as exc:
                scan_errors.append({
                    "file": rel,
                    "type": "scan-error",
                    "detail": f"no se pudo inspeccionar la entrada: {exc}",
                })
                continue
        for item in reversed(subdirs):
            stack.append(item)


def _finding(rel: str, detail: str) -> dict:
    return {
        "class": "rebuild-required",
        "file": rel,
        "type": "elf-align-4k",
        "detail": detail,
    }


def check_root(root: Path | str,
               page_size: int = DEFAULT_PAGE_SIZE) -> dict:
    root = Path(root)
    findings: list[dict] = []
    scan_errors: list[dict] = []
    files_scanned = 0
    elf_files = 0
    runnable_elf_files = 0
    for rel, path in _walk_files(root, scan_errors):
        files_scanned += 1
        try:
            data = path.read_bytes()
        except OSError as exc:
            findings.append({
                "class": "rebuild-required",
                "file": rel,
                "type": "elf-unreadable",
                "detail": f"no se pudo leer: {exc}",
            })
            continue
        if not data.startswith(ELF_MAGIC):
            continue
        elf_files += 1
        info = parse_elf_load_aligns(data)
        if not info["ok"]:
            findings.append({
                "class": "rebuild-required",
                "file": rel,
                "type": "elf-invalid",
                "detail": info.get("error") or "ELF inválido",
            })
            continue
        if info["e_type"] in (ET_REL, ET_CORE):
            continue
        runnable_elf_files += 1
        if not info["load_aligns"]:
            findings.append({
                "class": "rebuild-required",
                "file": rel,
                "type": "elf-invalid",
                "detail": "ELF ejecutable/compartido sin PT_LOAD",
            })
            continue
        bad_aligns = sorted({
            align for align in info["load_aligns"]
            if not _align_ok(align, page_size)
        })
        if bad_aligns:
            listed = ", ".join(f"0x{align:x}" for align in bad_aligns)
            findings.append(_finding(
                rel,
                f"PT_LOAD p_align {listed} no cumple página "
                f"{page_size} (0x{page_size:x}; se requiere 0 o potencia "
                "de 2 múltiplo de la página)",
            ))
        # AND-001: límites y congruencia dirección/offset por segmento.
        seen: set[tuple[str, str]] = set()
        for seg in info.get("loads", []):
            for kind, detail in _validate_load(
                    seg, info.get("file_size", 0), page_size,
                    info.get("bits", 64)):
                key = (kind, detail)
                if key in seen:
                    continue
                seen.add(key)
                findings.append({
                    "class": "rebuild-required",
                    "file": rel,
                    "type": kind,
                    "detail": detail,
                })
    for err in scan_errors:
        findings.append({
            "class": "rebuild-required",
            "file": err["file"],
            "type": err["type"],
            "detail": err["detail"],
        })
    findings.sort(key=lambda f: (f["file"], f["type"], f["detail"]))
    return {
        "root": str(root),
        "class": "rebuild-required" if findings else "autonomous",
        "aligned": not findings,
        "filesScanned": files_scanned,
        "scanErrors": len(scan_errors),
        "elfFiles": elf_files,
        "runnableElfFiles": runnable_elf_files,
        "findings": findings,
    }


def scan_roots(roots: list[Path], page_size: int) -> dict:
    results = [check_root(root, page_size=page_size) for root in roots]
    by_class = {"autonomous": 0, "rebuild-required": 0}
    for res in results:
        by_class[res["class"]] += 1
    return {
        "schema": 1,
        "mode": "align",
        "pageSize": page_size,
        "classes": ["autonomous", "rebuild-required"],
        "roots": results,
        "summary": {
            "roots": len(results),
            "filesScanned": sum(r["filesScanned"] for r in results),
            "scanErrors": sum(r["scanErrors"] for r in results),
            "elfFiles": sum(r["elfFiles"] for r in results),
            "runnableElfFiles": sum(
                r["runnableElfFiles"] for r in results),
            "misaligned": sum(
                1 for r in results for f in r["findings"]
                if f["type"] == "elf-align-4k"),
            "by_class": by_class,
        },
    }


def render_json(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _collect_roots(positional: list[Path], opt_roots: list[Path],
                   scan_dirs: list[Path]) -> tuple[list[Path], str | None]:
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
        return [], "no hay raíces que escanear"
    return roots, None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Comprueba alineación PT_LOAD ELF (16 KiB opt-in) sin "
                    "tocar los scripts firmados del binding S2",
    )
    ap.add_argument("roots", nargs="*", type=Path,
                    help="raíces extraídas/store paths a escanear")
    ap.add_argument("--root", dest="opt_roots", action="append", default=[],
                    type=Path, help="raíz extraída (repetible)")
    ap.add_argument("--scan-dir", dest="scan_dirs", action="append",
                    default=[], type=Path,
                    help="directorio store: escanea sus subdirectorios")
    ap.add_argument("--page-size", type=int, choices=SUPPORTED_PAGE_SIZES,
                    default=DEFAULT_PAGE_SIZE,
                    help="tamaño de página objetivo (default: 16384); "
                         "p_align=0 permitido, otro debe ser potencia de 2 "
                         "múltiplo de la página")
    ap.add_argument("--out", type=Path, default=None,
                    help="escribe el JSON a este archivo")
    ap.add_argument("--strict", action="store_true",
                    help="cualificación: salir con 1 si hay hallazgos o "
                         "errores de escaneo (el modo por defecto es informe "
                         "y sale con 0)")
    args = ap.parse_args(argv)

    roots, error = _collect_roots(args.roots, args.opt_roots, args.scan_dirs)
    if error:
        print(f"s2-align: error: {error}", file=sys.stderr)
        return 2
    doc = scan_roots(roots, page_size=args.page_size)
    text = render_json(doc)
    if args.out is not None:
        try:
            if str(args.out.parent) not in ("", "."):
                args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"s2-align: error: no se pudo escribir {args.out}: {exc}",
                  file=sys.stderr)
            return 2
    sys.stdout.write(text)
    if args.strict and any(not root["aligned"] for root in doc["roots"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
