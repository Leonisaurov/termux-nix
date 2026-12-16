#!/usr/bin/env python3
"""Valida los NAR de un lote de la cache antes de firmarlo/publicarlo.

Un lote puede traer narinfos de paths ya publicados (el dedupe de
build-catalog borra el NAR local pero deja el narinfo) o un NAR
truncado/corrupto (B19: Lzma "No progress is possible"). En ambos casos
`nix store verify --all` aborta y bloquea los tars posteriores.

Reglas:
  - narinfo con NAR ausente/corrupto y hash YA publicado en el índice:
    se descarta solo el narinfo local (no se toca el checkpoint);
  - narinfo con NAR ausente/corrupto y hash NO publicado: se descarta el
    narinfo (y el NAR si existe) y se retira su hash del checkpoint para
    que el próximo run del catálogo lo reconstruya. Se marca el checkpoint
    como modificado para que publish lo suba al Release.
  - cualquier otro fallo de lectura se trata como corrupto (fail closed).

Uso:
    cache-validate.py --cache-dir DIR --index-dir DIR \
        --checkpoint FILE [--marker FILE] [--report FILE]
"""
from __future__ import annotations

import argparse
import base64
import bz2
import hashlib
import json
import lzma
import subprocess
import sys
from pathlib import Path

NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"


def field(text: str, name: str) -> str:
    for line in text.splitlines():
        if line.startswith(name + ": "):
            return line[len(name) + 2:].strip()
    return ""


def decode_nix32(value: str) -> bytes:
    out = bytearray(32)
    n = len(value)
    for p, ch in enumerate(value):
        v = NIX32.index(ch)
        for bit in range(5):
            if (v >> bit) & 1:
                b = (n - 1 - p) * 5 + bit
                if b // 8 < len(out):
                    out[b // 8] |= 1 << (b % 8)
    return bytes(out)


def hash_bytes(value: str) -> bytes:
    """sha256:<nix32> | sha256:<base64> | sha256-<base64> → bytes."""
    value = value.strip()
    if value.startswith("sha256-"):
        return base64.b64decode(value[len("sha256-"):])
    if ":" in value:
        _algo, value = value.split(":", 1)
    if len(value) == 52 and all(c in NIX32 for c in value):
        return decode_nix32(value)
    return base64.b64decode(value)


def validate_nar(nar: Path | None, text: str) -> str:
    """Devuelve '' si el NAR es válido o el motivo si está roto."""
    # Fail closed: un narinfo sin los campos de contenido completos no se
    # puede verificar y no debe firmarse/publicarse.
    for req in ("FileHash", "FileSize", "NarHash", "NarSize"):
        if not field(text, req):
            return f"falta {req}"
    if nar is None or not nar.is_file():
        return "NAR ausente"
    try:
        fh = field(text, "FileHash")
        fsize = field(text, "FileSize")
        fh_stream = hashlib.sha256()
        fsize_stream = 0
        with open(nar, "rb") as raw:
            for chunk in iter(lambda: raw.read(1 << 20), b""):
                fh_stream.update(chunk)
                fsize_stream += len(chunk)
        if hash_bytes(fh) != fh_stream.digest():
            return "FileHash no coincide"
        if int(fsize) != fsize_stream:
            return "FileSize no coincide"
        compression = field(text, "Compression") or "bzip2"
        nh_stream = hashlib.sha256()
        nsize_stream = 0
        if compression in ("", "none"):
            ctx = open(nar, "rb")
            with ctx:
                for chunk in iter(lambda: ctx.read(1 << 20), b""):
                    nh_stream.update(chunk)
                    nsize_stream += len(chunk)
        elif compression == "xz":
            with lzma.open(nar, "rb") as ctx:
                for chunk in iter(lambda: ctx.read(1 << 20), b""):
                    nh_stream.update(chunk)
                    nsize_stream += len(chunk)
        elif compression == "bzip2":
            with bz2.open(nar, "rb") as ctx:
                for chunk in iter(lambda: ctx.read(1 << 20), b""):
                    nh_stream.update(chunk)
                    nsize_stream += len(chunk)
        elif compression == "zstd":
            proc = subprocess.Popen(["zstd", "-dc", str(nar)],
                                    stdout=subprocess.PIPE)
            assert proc.stdout is not None
            for chunk in iter(lambda: proc.stdout.read(1 << 20), b""):
                nh_stream.update(chunk)
                nsize_stream += len(chunk)
            if proc.wait() != 0:
                raise RuntimeError("zstd falló")
        else:
            return f"compresión no soportada: {compression}"
        nh = field(text, "NarHash")
        nsize = field(text, "NarSize")
        if hash_bytes(nh) != nh_stream.digest():
            return "NarHash no coincide"
        if int(nsize) != nsize_stream:
            return "NarSize no coincide"
    except Exception as exc:  # lzma corrupto, etc.
        return f"NAR ilegible ({exc})"
    return ""


def validate(cache: Path, index: Path, done: Path) -> dict:
    dropped = 0
    incomplete: set[str] = set()
    corrupt: list[str] = []
    cache_root = cache.resolve()
    for info in sorted(cache.glob("*.narinfo")):
        text = info.read_text(errors="replace")
        url = field(text, "URL")
        nar: Path | None = None
        reason = ""
        if not url:
            reason = "sin URL"
        else:
            candidate = (cache / url).resolve()
            if not candidate.is_relative_to(cache_root):
                # No leer ni borrar nada fuera de la cache (path traversal).
                reason = "URL fuera de la cache"
            else:
                nar = candidate
                reason = validate_nar(nar, text)
        if not reason:
            continue
        if (index / info.name).is_file():
            # Ya hay copia previa válida publicada: no se toca checkpoint.
            info.unlink()
            dropped += 1
            continue
        info.unlink()
        if nar is not None and nar.is_file():
            nar.unlink()
        incomplete.add(info.stem)
        corrupt.append(f"{info.stem}: {reason}")
    changed = False
    removed = 0
    if incomplete and done.is_file():
        lines = done.read_text(errors="replace").splitlines()

        def hash_of(line: str) -> str:
            parts = line.split("\t")
            return parts[1].rsplit("/", 1)[-1].split("-", 1)[0] if len(parts) > 1 else ""

        kept = [line for line in lines if hash_of(line) not in incomplete]
        removed = len(lines) - len(kept)
        done.write_text("".join(line + "\n" for line in kept))
        changed = True
    return {
        "dropped_published_duplicates": dropped,
        "incomplete_removed": len(incomplete),
        "checkpoint_paths_removed": removed,
        "checkpoint_changed": changed,
        "corrupt": corrupt,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", required=True, type=Path)
    ap.add_argument("--index-dir", required=True, type=Path)
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--marker", type=Path)
    ap.add_argument("--report", type=Path)
    args = ap.parse_args()
    result = validate(args.cache_dir, args.index_dir, args.checkpoint)
    print(f"cache-validate: narinfo descartados (ya publicados): "
          f"{result['dropped_published_duplicates']}; paths retirados del "
          f"checkpoint para reconstruir: {result['incomplete_removed']}",
          file=sys.stderr)
    for item in result["corrupt"][:20]:
        print(f"cache-validate:   corrupto: {item}", file=sys.stderr)
    if result["checkpoint_changed"] and args.marker:
        args.marker.write_text("1\n")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
