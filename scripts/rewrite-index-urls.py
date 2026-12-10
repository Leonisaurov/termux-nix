#!/usr/bin/env python3
"""Repara las URLs de un índice de narinfos acumulado.

Una versión anterior de cache-index.py escribía la URL del NAR con el
FileHash en hexadecimal, mientras los assets subidos a Releases llevaban el
nombre base32 de Nix (el nombre del fichero en la cache). Las URLs daban 404
aunque el asset existía. Este script reescribe el basename de cada URL a la
forma base32 derivada del FileHash del propio narinfo — sin tocar firmas: la
URL no forma parte de la huella firmada.

Uso: rewrite-index-urls.py DIR_ÍNDICE (modifica los .narinfo in situ e
imprime cuántas URLs cambiaron).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cache_index", HERE / "cache-index.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def main() -> int:
    index = Path(sys.argv[1])
    changed = 0
    total = 0
    for path in sorted(index.glob("*.narinfo")):
        text = path.read_text()
        info = ci.parse_narinfo(text)
        url = info.get("URL", "")
        fh = info.get("FileHash")
        if not url or not fh:
            continue
        total += 1
        suffix = ".nar.xz" if url.endswith(".nar.xz") else ""
        new_name = ci.encode_nix32(ci.parse_hash(fh)[1]) + suffix
        old_name = url.rsplit("/", 1)[-1]
        if old_name == new_name:
            continue
        new_url = url[:len(url) - len(old_name)] + new_name
        lines = [f"URL: {new_url}" if line.startswith("URL: ") else line
                 for line in text.splitlines()]
        path.write_text("\n".join(lines) + "\n")
        changed += 1
    print(f"URLs reescritas: {changed}/{total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
