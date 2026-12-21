#!/usr/bin/env python3
"""Índice HTTP plano para la binary cache del catálogo Termux.

Convierte una cache Nix local (narinfos + NAR) en un índice consumible por
HTTPS:

  - verifica cada NAR: FileHash/FileSize del archivo comprimido y
    NarHash/NarSize del NAR descomprimido;
  - comprueba que las referencias de cada narinfo existen en el índice;
  - reescribe ``URL:`` a una URL absoluta del NAR (los NAR se publican como
    assets individuales de Releases y los narinfos en GitHub Pages);
  - deduplica NAR idénticos (mismo FileHash) y reparte los nuevos en shards
    de tamaño acotado;
  - cruza el checkpoint del catálogo: ningún paquete marcado como convertido
    puede quedarse sin narinfo.

La firma no se hace aquí: el workflow firma la cache con la clave de
producción antes de indexar (``nix store sign``) y verifica con
``nix store verify --check-contents``. Este script solo comprueba hashes,
tamaños, referencias y estructura.

Uso:
    cache-index.py --cache-dir DIR --index-dir DIR --nar-dir DIR \
        --arch ARCH --nar-base-template URL --shard-start N \
        [--max-assets-per-shard N] [--checkpoint FILE] [--manifest FILE] \
        [--shards-out FILE] [--catalog-out FILE] [--source NAME]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

NIX32 = "0123456789abcdfghijklmnpqrsvwxyz"


def parse_hash(value: str) -> tuple[str, bytes]:
    """sha256:<nix32> | sha256:<base64> | sha256-<base64> → (algo, bytes)."""
    value = value.strip()
    algo = "sha256"
    if value.startswith("sha256-"):
        body = value[len("sha256-"):]
        import base64
        return algo, base64.b64decode(body)
    if ":" in value:
        algo, value = value.split(":", 1)
    if len(value) == 52 and all(c in NIX32 for c in value):
        return algo, decode_nix32(value)
    import base64
    return algo, base64.b64decode(value)


def decode_nix32(s: str) -> bytes:
    # Nix imprime el hash del bit más significativo al menos significativo:
    # el carácter s[p] cubre los bits que empiezan en (len-1-p)*5, LSB-first.
    out = bytearray((len(s) * 5) // 8)
    length = len(s)
    for p, ch in enumerate(s):
        n = length - 1 - p
        v = NIX32.index(ch)
        for b in range(5):
            if (v >> b) & 1:
                bit = n * 5 + b
                if bit // 8 < len(out):
                    out[bit // 8] |= 1 << (bit % 8)
    return bytes(out)


def encode_nix32(data: bytes) -> str:
    length = (len(data) * 8 - 1) // 5 + 1
    chars = []
    for n in range(length - 1, -1, -1):
        b = n * 5
        i, j = b // 8, b % 8
        c = data[i] >> j
        if i < len(data) - 1:
            c |= data[i + 1] << (8 - j)
        chars.append(NIX32[c & 0x1F])
    return "".join(chars)


def parse_narinfo(text: str) -> dict:
    info: dict = {"references": [], "sig": []}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(": ")
        if not sep:
            key, _, value = line.partition(":")
            value = value.strip()
        key = key.strip()
        if key == "References":
            info["references"] = [r for r in value.split() if r]
        elif key == "Sig":
            info["sig"].append(value)
        else:
            info[key] = value
    return info


def nar_hash_stream(path: Path, compression: str) -> tuple[str, int]:
    """sha256 y tamaño del NAR descomprimido, en streaming."""
    h = hashlib.sha256()
    size = 0
    if compression in ("", "none"):
        opener = open(path, "rb")
    elif compression == "xz":
        opener = lzma.open(path, "rb")
    elif compression == "zstd":
        proc = subprocess.Popen(["zstd", "-dc", str(path)],
                               stdout=subprocess.PIPE)
        assert proc.stdout is not None
        for chunk in iter(lambda: proc.stdout.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
        if proc.wait() != 0:
            raise SystemExit(f"zstd falló al descomprimir {path}")
        return h.hexdigest(), size
    else:
        raise SystemExit(f"compresión no soportada: {compression!r} en {path}")
    with opener as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def file_hash(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_existing(index_dir: Path) -> dict[str, dict]:
    entries: dict[str, dict] = {}
    if not index_dir.exists():
        return entries
    for info_path in index_dir.glob("*.narinfo"):
        info = parse_narinfo(info_path.read_text(errors="replace"))
        if "StorePath" in info:
            entries[info_path.stem] = info
    return entries


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", required=True, type=Path)
    ap.add_argument("--index-dir", required=True, type=Path)
    ap.add_argument("--nar-dir", type=Path,
                    help="copia opcional de los NAR para subir (si falta se "
                         "usa el archivo original de la cache)")
    ap.add_argument("--arch", required=True)
    ap.add_argument("--nar-base-template", required=True,
                    help="URL con {arch}, {shard} y opcionalmente {run}")
    ap.add_argument("--run", default="0")
    ap.add_argument("--shard-start", type=int, default=1)
    ap.add_argument("--max-assets-per-shard", type=int, default=900)
    ap.add_argument("--checkpoint", type=Path)
    ap.add_argument("--manifest", type=Path)
    ap.add_argument("--shards-out", type=Path)
    ap.add_argument("--catalog-out", type=Path)
    ap.add_argument("--source", default="")
    ap.add_argument("--upstream-inventory", type=Path, action="append",
                    default=None,
                    help="inventario firmado upstream (repetible: main y "
                         "fuentes cruzadas); sus paths satisfacen referencias")
    ap.add_argument("--require-complete", action="store_true",
                    help="falla si una entrada del checkpoint no tiene narinfo")
    args = ap.parse_args()
    upstream_names: set[str] = set()
    upstream_hashes: set[str] = set()
    upstream_args = args.upstream_inventory or []
    if isinstance(upstream_args, Path):
        upstream_args = [upstream_args]
    for upstream_path in upstream_args:
        try:
            doc = json.loads(upstream_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: inventario upstream ilegible {upstream_path}: {exc}",
                  file=sys.stderr)
            return 1
        paths = doc.get("paths")
        if not isinstance(paths, dict):
            print(f"ERROR: inventario upstream sin 'paths': {upstream_path}",
                  file=sys.stderr)
            return 1
        for key, entry in paths.items():
            if not isinstance(entry, dict):
                continue
            sp = entry.get("storePath")
            if not isinstance(sp, str) or not sp.startswith("/"):
                continue
            base = sp.rsplit("/", 1)[-1]
            if base.split("-", 1)[0] != key:
                continue
            upstream_names.add(base)
            upstream_hashes.add(key)

    cache_dir: Path = args.cache_dir
    index_dir: Path = args.index_dir
    nar_dir: Path | None = args.nar_dir
    index_dir.mkdir(parents=True, exist_ok=True)
    if nar_dir is not None:
        nar_dir.mkdir(parents=True, exist_ok=True)

    existing = load_existing(index_dir)
    # fileHash → URL ya publicada (de narinfos existentes).
    url_by_filehash: dict[str, str] = {}
    for info in existing.values():
        url = info.get("URL", "")
        fh = info.get("FileHash")
        if url and fh:
            url_by_filehash[parse_hash(fh)[1].hex()] = url
    max_shard = args.shard_start - 1
    for url in url_by_filehash.values():
        marker = url.rsplit("/", 2)[-2] if url.count("/") >= 2 else ""
        if "-" in marker:
            try:
                max_shard = max(max_shard, int(marker.rsplit("-", 1)[1]))
            except ValueError:
                pass
    shard = max(args.shard_start, max_shard + 1)
    shard_count: dict[int, int] = {}

    # NARs nuevos que hay que subir: (shard, filehash, ruta local).
    uploads: list[tuple[int, str, Path]] = []
    new_infos = 0
    verified = 0
    missing_nar: list[str] = []
    bad: list[str] = []
    refs_missing: list[str] = []

    narinfos = sorted(cache_dir.glob("*.narinfo"))
    if not narinfos:
        raise SystemExit(f"no hay narinfos en {cache_dir}")

    # Primero se conoce el conjunto completo de paths (para validar referencias).
    all_infos: dict[str, dict] = {}
    for path in narinfos:
        info = parse_narinfo(path.read_text(errors="replace"))
        if "StorePath" not in info:
            bad.append(f"{path.name}: sin StorePath")
            continue
        all_infos[path.stem] = info
    known_names = {info["StorePath"].rsplit("/", 1)[-1]
                   for info in list(all_infos.values()) + list(existing.values())}
    known_names |= upstream_names

    for hash_part, info in sorted(all_infos.items()):
        if hash_part in existing:
            continue
        store_path = info["StorePath"]
        if not store_path.startswith("/") or store_path.rsplit("/", 1)[-1].split("-")[0] != hash_part:
            bad.append(f"{hash_part}: StorePath incoherente {store_path}")
            continue
        rel = info.get("URL")
        if not rel:
            bad.append(f"{hash_part}: sin URL")
            continue
        nar_path = cache_dir / rel
        if not nar_path.is_file():
            missing_nar.append(f"{hash_part}: {rel}")
            continue
        compression = info.get("Compression", "bzip2")
        fh = parse_hash(info["FileHash"])[1].hex() if info.get("FileHash") else None
        actual_fh, actual_size = file_hash(nar_path)
        if fh and fh != actual_fh:
            bad.append(f"{hash_part}: FileHash no coincide")
            continue
        if info.get("FileSize") and int(info["FileSize"]) != actual_size:
            bad.append(f"{hash_part}: FileSize no coincide")
            continue
        if actual_size >= 2_000_000_000:
            # Límite de asset de GitHub Release: no se puede publicar así.
            bad.append(f"{hash_part}: NAR de {actual_size} B supera el límite de 2 GB")
            continue
        actual_nar, actual_nar_size = nar_hash_stream(nar_path, compression)
        if parse_hash(info["NarHash"])[1].hex() != actual_nar:
            bad.append(f"{hash_part}: NarHash no coincide")
            continue
        if int(info.get("NarSize", "0")) != actual_nar_size:
            bad.append(f"{hash_part}: NarSize no coincide")
            continue
        for ref in info.get("references", []):
            if ref not in known_names and ref != store_path.rsplit("/", 1)[-1]:
                refs_missing.append(f"{hash_part}: referencia {ref}")
        verified += 1

        fhash = actual_fh
        base_name = Path(rel).name
        suffix = base_name[base_name.find("."):] if "." in base_name else ".nar"
        if fhash in url_by_filehash:
            url = url_by_filehash[fhash]
        else:
            if shard_count.get(shard, 0) >= args.max_assets_per_shard:
                shard += 1
            # El nombre del asset es el nombre del NAR en la cache (base32 de
            # Nix), que es también el basename del fichero que se sube. Usar
            # el FileHash en hex generaba URLs a assets inexistentes.
            url = args.nar_base_template.format(
                arch=args.arch, shard=shard, run=args.run) + f"/{base_name}"
            shard_count[shard] = shard_count.get(shard, 0) + 1
            url_by_filehash[fhash] = url
            uploads.append((shard, fhash, nar_path, suffix))
        # URL absoluta: Nix la respeta tal cual (parseURLRelative).
        info["URL"] = url
        text = []
        order = ["StorePath", "URL", "Compression", "FileHash", "FileSize",
                 "NarHash", "NarSize", "References", "Deriver"]
        for key in order:
            if key == "References":
                text.append("References: " + " ".join(info.get("references", [])))
            elif key in info and info[key] not in (None, ""):
                text.append(f"{key}: {info[key]}")
        for sig in info.get("sig", []):
            text.append(f"Sig: {sig}")
        if info.get("CA"):
            text.append(f"CA: {info['CA']}")
        (index_dir / f"{hash_part}.narinfo").write_text("\n".join(text) + "\n")
        new_infos += 1

    # NARs a subir: copia local opcional, deduplicada por filehash.
    upload_files = []
    for shard_id, fhash, src, suffix in uploads:
        upload_files.append((shard_id, fhash, src, suffix))
    if nar_dir is not None:
        upload_files = []
        for shard_id, fhash, src, suffix in uploads:
            dst = nar_dir / f"{fhash}{suffix}"
            if not dst.exists():
                shutil.copyfile(src, dst)
            upload_files.append((shard_id, fhash, dst, suffix))

    # Shards para el workflow: shard<TAB>filehash<TAB>ruta.
    if args.shards_out:
        with open(args.shards_out, "w") as fh:
            for shard_id, fhash, path, _suffix in sorted(upload_files):
                fh.write(f"{shard_id}\t{fhash}\t{path}\n")

    # Catálogo pkg desde el checkpoint (nombre, versión, store path).
    catalog_rows = 0
    if args.catalog_out and args.checkpoint and args.checkpoint.exists():
        rows = []
        for line in args.checkpoint.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) < 3 or parts[2] != args.arch:
                continue
            name, out = parts[0], parts[1]
            version = parts[3] if len(parts) >= 7 and parts[3] else ""
            if not version:
                # Entrada legacy: el nombre del store path es
                # <hash>-termux-<name>-<version>-<arch|all>.
                base = out.rsplit("/", 1)[-1]
                base = base.split("-", 1)[1] if "-" in base else base
                prefix = f"termux-{name}-"
                if base.startswith(prefix):
                    version = base[len(prefix):]
                    for suffix in (f"-{args.arch}", "-all"):
                        if version.endswith(suffix):
                            version = version[:-len(suffix)]
                            break
            rows.append(f"{name}\t{version}\t{out}")
        args.catalog_out.parent.mkdir(parents=True, exist_ok=True)
        args.catalog_out.write_text("".join(r + "\n" for r in rows))
        catalog_rows = len(rows)

    # Paquetes del checkpoint sin narinfo: el checkpoint no puede mentir.
    missing_checkpoint: list[str] = []
    if args.checkpoint and args.checkpoint.exists():
        have = set(existing) | {p.stem for p in index_dir.glob("*.narinfo")}
        for line in args.checkpoint.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) < 3 or parts[2] != args.arch:
                continue
            h = parts[1].rsplit("/", 1)[-1].split("-", 1)[0]
            if h not in have:
                missing_checkpoint.append(f"{parts[0]}: {parts[1]}")

    index_infos = sorted(index_dir.glob("*.narinfo"))
    index_sha = hashlib.sha256()
    for p in index_infos:
        index_sha.update(p.read_bytes())
    nars_on_disk = len(list(nar_dir.glob("*.nar*"))) if nar_dir and nar_dir.exists() else 0

    manifest = {
        "arch": args.arch,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": args.source,
        "nar_base_template": args.nar_base_template,
        "narinfos_total": len(index_infos),
        "narinfos_verified_this_run": verified,
        "narinfos_new": new_infos,
        "nars_new": len(uploads),
        "nars_dedup": nars_on_disk,
        "shards": sorted(shard_count),
        "index_sha256": index_sha.hexdigest(),
        "catalog_rows": catalog_rows,
        "missing_nar": missing_nar,
        "bad": bad,
        "references_missing": refs_missing,
        "missing_checkpoint": missing_checkpoint,
        "upstream_paths": len(upstream_hashes),
    }
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: manifest[k] for k in (
        "arch", "narinfos_total", "narinfos_new", "nars_new", "shards",
        "catalog_rows")}, indent=2))
    problems = len(missing_nar) + len(bad)
    if args.require_complete:
        problems += len(missing_checkpoint) + len(refs_missing)
    if refs_missing:
        print(f"aviso: {len(refs_missing)} referencias aún sin narinfo "
              "(al final del índice completo se verifican)", file=sys.stderr)
    if missing_checkpoint:
        print(f"aviso: {len(missing_checkpoint)} entradas del checkpoint sin "
              "narinfo en el índice parcial (se verifica al completar)",
              file=sys.stderr)
    if problems:
        print(f"ERROR: {problems} problemas", file=sys.stderr)
        for key in ("bad", "missing_nar", "references_missing", "missing_checkpoint"):
            for item in manifest[key][:20]:
                print(f"  {key}: {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
