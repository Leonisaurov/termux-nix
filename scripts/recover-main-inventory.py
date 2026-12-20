#!/usr/bin/env python3
"""Recupera y firma ``inventory-<arch>.json`` de termux-main sin reconstruir.

El índice publicado ``narinfo-index-<arch>.tar.gz`` de ``catalog-cache`` puede
contener narinfos nuevos añadidos por un run fallido cuyo manifiesto firmado
quedó en un subconjunto anterior. Este script NO inventa ni modifica hashes:
verifica criptográficamente todo lo publicado y construye el inventario con el
mismo formateador que ``cache-inventory.py build``.

Verificaciones fail-closed:
  * cada narinfo del índice tiene firma Ed25519 de ``keys/cache-public.key``
    (nombre de clave Nix + fingerprint 1;storePath;narHash;narSize;refs)
  * cada URL apunta a un asset de shard publicado cuyo tamaño y digest
    sha256 de GitHub coinciden con FileSize/FileHash del narinfo
  * el cierre de referencias está completo dentro del índice
  * el catálogo firmado (metadata key) existe y cada outPath está en el índice
  * el manifiesto firmado (metadata key) coincide con el índice completo o con
    un subconjunto exacto (p. ej. excluyendo el shard del último run fallido),
    y esa discrepancia se documenta en el reporte
  * el inventario resultante se firma con la clave de metadatos y se verifica

Uso:
  recover-main-inventory.py --arch aarch64 --index-dir DIR \
      --catalog-tsv catalog-aarch64.tsv --catalog-sig catalog-aarch64.tsv.sig \
      --manifest manifest.json --manifest-sig manifest.json.sig \
      --cache-public-key keys/cache-public.key \
      --metadata-pubkey keys/catalog-metadata.pub.pem \
      --repo Leonisaurov/termux-nix --out inventory-aarch64.json \
      [--sign-key META_KEY_PEM] [--assets-dir DIR] [--report report.json]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )
except ImportError as exc:  # pragma: no cover - mensaje de entorno
    raise SystemExit(
        "recover-main-inventory: falta python3-cryptography (Ed25519)"
    ) from exc

ROOT = Path(__file__).resolve().parents[1]
NIX32_ALPHABET = "0123456789abcdfghijklmnpqrsvwxyz"
NIX32_STORE = re.compile(r"^[0-9a-z]{32}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _load_cache_inventory():
    path = ROOT / "scripts" / "cache-inventory.py"
    spec = importlib.util.spec_from_file_location("cache_inventory_rec", path)
    if spec is None or spec.loader is None:
        raise SystemExit("recover-main-inventory: no se pudo cargar cache-inventory.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ci = _load_cache_inventory()


class RecoveryError(Exception):
    pass


def decode_nix32_sha256(text: str) -> bytes:
    """Decodifica un sha256 en nix32 (52 chars) a sus 32 bytes."""
    if len(text) != 52 or any(c not in NIX32_ALPHABET for c in text):
        raise RecoveryError(f"hash nix32 inválido: {text!r}")
    out = bytearray()
    acc = 0
    bits = 0
    for ch in reversed(text):
        acc |= NIX32_ALPHABET.index(ch) << bits
        bits += 5
        if bits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            bits -= 8
    if bits:
        out.append(acc & 0xFF)
    # 52*5=260 bits = 32 bytes + 4 bits de padding; Nix emite 33er byte 0.
    if len(out) != 33 or out[32] != 0:
        raise RecoveryError(f"padding nix32 inválido en {text!r}")
    return bytes(out[:32])


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_openssl(file_path: Path, sig_path: Path, pubkey: Path) -> None:
    if not file_path.is_file() or not sig_path.is_file():
        raise RecoveryError(f"falta fichero o firma: {file_path}")
    res = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(file_path), "-sigfile", str(sig_path)],
        capture_output=True, text=True)
    if res.returncode != 0:
        raise RecoveryError(
            f"firma inválida para {file_path.name}: "
            f"{(res.stderr or res.stdout).strip()[:300]}")


def parse_cache_key(path: Path) -> tuple[str, Ed25519PublicKey, str]:
    if not path.is_file():
        raise RecoveryError(f"falta clave pública de cache: {path}")
    raw = path.read_text(encoding="utf-8").strip()
    if ":" not in raw:
        raise RecoveryError(f"formato de clave de cache inválido: {path}")
    name, b64 = raw.split(":", 1)
    try:
        key_bytes = base64.b64decode(b64, validate=True)
    except Exception as exc:
        raise RecoveryError(f"base64 inválido en {path}") from exc
    if len(key_bytes) != 32:
        raise RecoveryError(f"clave Ed25519 inválida en {path}")
    return name, Ed25519PublicKey.from_public_bytes(key_bytes), raw


def verify_narinfo_signature(info: dict, key_name: str,
                             pubkey: Ed25519PublicKey,
                             store_dir: str) -> None:
    store_path = info.get("StorePath", "")
    refs = info.get("references", [])
    full_refs = sorted(store_dir + "/" + r for r in refs)
    message = (
        f"1;{store_path};{info.get('NarHash', '')};"
        f"{info.get('NarSize', '')};{','.join(full_refs)}"
    ).encode()
    sigs = []
    for raw in info.get("sigs", []):
        if ":" in raw:
            sig_name, sig_b64 = raw.split(":", 1)
            if sig_name == key_name:
                sigs.append(sig_b64)
    if not sigs:
        raise RecoveryError(f"narinfo sin firma de {key_name}: {store_path}")
    valid = 0
    for sig_b64 in sigs:
        try:
            sig = base64.b64decode(sig_b64, validate=True)
        except Exception as exc:
            raise RecoveryError(f"firma base64 inválida en {store_path}") from exc
        if len(sig) != 64:
            raise RecoveryError(f"firma Ed25519 con longitud inválida en {store_path}")
        try:
            pubkey.verify(sig, message)
            valid += 1
        except Exception as exc:
            raise RecoveryError(
                f"firma Ed25519 inválida en {store_path}") from exc
    if valid != len(sigs):
        raise RecoveryError(f"firmas inconsistentes en {store_path}")


def parse_release_url(url: str, repo: str) -> tuple[str, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        raise RecoveryError(f"URL de NAR fuera de GitHub Releases: {url}")
    parts = parsed.path.strip("/").split("/")
    if len(parts) != 6 or parts[2] != "releases" or parts[3] != "download":
        raise RecoveryError(f"URL de NAR con formato inesperado: {url}")
    owner_repo = f"{parts[0]}/{parts[1]}".lower()
    if owner_repo != repo.lower():
        raise RecoveryError(f"URL de NAR de otro repositorio: {url}")
    tag, asset = parts[4], parts[5]
    if not tag or not asset or parsed.query or parsed.fragment:
        raise RecoveryError(f"URL de NAR inválida: {url}")
    return tag, asset


def validate_narinfos(index_dir: Path, arch: str, repo: str,
                      key_name: str, pubkey: Ed25519PublicKey,
                      store_dir: str) -> tuple[dict[str, dict], dict[str, bytes],
                                               dict[str, set[str]]]:
    files = sorted(index_dir.glob("*.narinfo"))
    if not files:
        raise RecoveryError(f"no hay narinfos en {index_dir}")
    parsed: dict[str, dict] = {}
    raw_by_hash: dict[str, bytes] = {}
    tags_by_hash: dict[str, str] = {}
    for path in files:
        stem = path.stem
        if not NIX32_STORE.match(stem):
            raise RecoveryError(f"nombre de narinfo inválido: {path.name}")
        raw = path.read_bytes()
        info = ci.parse_narinfo(raw.decode("utf-8", errors="strict"))
        store_path = info.get("StorePath", "")
        if not store_path.startswith(store_dir + "/"):
            raise RecoveryError(
                f"{path.name}: StorePath fuera de {store_dir}: {store_path}")
        basename = store_path.rsplit("/", 1)[-1]
        if basename.split("-", 1)[0] != stem:
            raise RecoveryError(
                f"{path.name}: StorePath no coincide con el hash del fichero")
        for field in ("URL", "FileHash", "FileSize", "NarHash", "NarSize"):
            if not info.get(field):
                raise RecoveryError(f"{path.name}: falta {field}")
        try:
            file_size = int(info["FileSize"])
            nar_size = int(info["NarSize"])
        except ValueError as exc:
            raise RecoveryError(f"{path.name}: tamaño inválido") from exc
        if file_size < 0 or nar_size < 0:
            raise RecoveryError(f"{path.name}: tamaño negativo")
        for field in ("FileHash", "NarHash"):
            value = info.get(field, "")
            if not value.startswith("sha256:"):
                raise RecoveryError(f"{path.name}: {field} no es sha256")
            digest = decode_nix32_sha256(value[len("sha256:"):])
            if field == "FileHash":
                info["_file_sha256"] = digest.hex()
        tag, asset = parse_release_url(info["URL"], repo)
        if asset != basename:
            # El nombre del NAR no tiene por qué ser el basename del store
            # path; solo validamos que no esté vacío y sea coherente con URL.
            pass
        verify_narinfo_signature(info, key_name, pubkey, store_dir)
        parsed[stem] = info
        raw_by_hash[stem] = raw
        tags_by_hash[stem] = tag
    # Cierre de referencias exacto (basenames completos de StorePath).
    basenames = {info["StorePath"].rsplit("/", 1)[-1]
                 for info in parsed.values()}
    missing = []
    for stem, info in parsed.items():
        for ref in info.get("references", []):
            if ref not in basenames:
                missing.append((info["StorePath"], ref))
    if missing:
        raise RecoveryError(
            f"cierre de referencias incompleto: {len(missing)} ausentes "
            f"(p. ej. {missing[:3]})")
    # Todas las referencias deben pertenecer al mismo storeDir.
    for stem, info in parsed.items():
        for ref in info.get("references", []):
            if ref not in basenames:
                raise RecoveryError(f"referencia ausente en {stem}")
    by_tag: dict[str, set[str]] = {}
    for stem, tag in tags_by_hash.items():
        by_tag.setdefault(tag, set()).add(stem)
    return parsed, raw_by_hash, by_tag


def index_sha_from(raw_by_hash: dict[str, bytes],
                   exclude: set[str] | None = None) -> str:
    h = hashlib.sha256()
    skip = exclude or set()
    for stem in sorted(raw_by_hash):
        if stem in skip:
            continue
        h.update(raw_by_hash[stem])
    return h.hexdigest()


def _github_get(url: str, token: str) -> object:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "termux-nix-recover-inventory",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (403, 429) and attempt < 3:
                time.sleep(5 * attempt)
                continue
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise RecoveryError(
                f"GitHub API {exc.code} en {url}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            break
    raise RecoveryError(f"no se pudo consultar GitHub API {url}: {last_err}")


def fetch_tag_assets(tag: str, repo: str, token: str) -> list[dict]:
    rel = _github_get(
        f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token)
    if not isinstance(rel, dict) or not isinstance(rel.get("id"), int):
        raise RecoveryError(f"release {tag} sin id")
    release_id = rel["id"]
    assets: list[dict] = []
    page = 1
    while True:
        batch = _github_get(
            f"https://api.github.com/repos/{repo}/releases/{release_id}/assets"
            f"?per_page=100&page={page}", token)
        if not isinstance(batch, list):
            raise RecoveryError(f"assets de {tag} con formato inválido")
        assets.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return assets


def load_assets_dir(assets_dir: Path, tags: set[str]) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {}
    for path in sorted(assets_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RecoveryError(f"JSON de assets ilegible: {path}") from exc
        tag = None
        if isinstance(data, dict) and data.get("tag_name") in tags:
            tag = data["tag_name"]
        elif path.stem in tags:
            tag = path.stem
        if tag is None:
            continue
        if isinstance(data, dict) and isinstance(data.get("assets"), list):
            assets = data["assets"]
        elif isinstance(data, list):
            assets = data
        else:
            raise RecoveryError(f"assets con formato inválido en {path}")
        found[tag] = assets
    missing = sorted(tags - set(found))
    if missing:
        raise RecoveryError(
            f"faltan metadatos de assets para {len(missing)} shards: "
            f"{missing[:5]}")
    return found


def verify_assets(parsed: dict[str, dict], repo: str,
                  assets_by_tag: dict[str, list[dict]]) -> dict:
    by_tag: dict[str, dict[str, dict]] = {}
    for tag, assets in assets_by_tag.items():
        names: dict[str, dict] = {}
        for asset in assets:
            if not isinstance(asset, dict):
                raise RecoveryError(f"asset inválido en {tag}")
            name = asset.get("name")
            if not isinstance(name, str) or not name:
                raise RecoveryError(f"asset sin nombre en {tag}")
            if name in names:
                raise RecoveryError(f"asset duplicado {tag}/{name}")
            names[name] = asset
        by_tag[tag] = names
    verified = 0
    total_bytes = 0
    for stem, info in sorted(parsed.items()):
        tag, name = parse_release_url(info["URL"], repo)
        asset = by_tag.get(tag, {}).get(name)
        if asset is None:
            raise RecoveryError(
                f"NAR ausente en GitHub Releases: {tag}/{name} ({stem})")
        size = asset.get("size")
        digest = asset.get("digest")
        if not isinstance(size, int) or size != int(info["FileSize"]):
            raise RecoveryError(
                f"tamaño de asset no coincide para {tag}/{name}: "
                f"asset={size} narinfo={info['FileSize']}")
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            raise RecoveryError(
                f"asset sin digest sha256 verificable: {tag}/{name}")
        if digest.split(":", 1)[1].lower() != info["_file_sha256"]:
            raise RecoveryError(
                f"digest de asset no coincide con FileHash en {tag}/{name}")
        verified += 1
        total_bytes += size
    return {
        "nar_assets_verified": verified,
        "nar_bytes_verified": total_bytes,
        "shards_verified": len(by_tag),
    }


def verify_catalog(catalog: Path, sig: Path, pubkey: Path,
                   parsed: dict[str, dict]) -> dict:
    verify_openssl(catalog, sig, pubkey)
    rows = 0
    by_path = {info["StorePath"] for info in parsed.values()}
    bad = []
    for lineno, line in enumerate(
            catalog.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 3:
            raise RecoveryError(
                f"catálogo firmado: línea {lineno} con columnas insuficientes")
        rows += 1
        out_path = cols[2]
        if out_path not in by_path:
            bad.append((lineno, out_path))
    if bad:
        raise RecoveryError(
            f"catálogo firmado tiene {len(bad)} outPath fuera del índice "
            f"(p. ej. {bad[:3]})")
    return {"catalog_rows_verified": rows, "catalog_sha256": sha256_file(catalog)}


def verify_manifest(manifest: Path, sig: Path, pubkey: Path,
                    arch: str, raw_by_hash: dict[str, bytes],
                    tags_by_hash: dict[str, str],
                    cache_key_text: str, catalog_rows: int) -> dict:
    verify_openssl(manifest, sig, pubkey)
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RecoveryError(f"manifiesto firmado ilegible: {exc}") from exc
    if not isinstance(doc, dict):
        raise RecoveryError("manifiesto firmado no es un objeto")
    if doc.get("arch") != arch:
        raise RecoveryError(
            f"manifiesto de arch {doc.get('arch')!r}, esperado {arch!r}")
    count = doc.get("narinfos")
    index_sha = doc.get("index_sha256")
    if not isinstance(count, int) or count < 0:
        raise RecoveryError("manifiesto sin narinfos válido")
    if not isinstance(index_sha, str) or not HEX64.match(index_sha):
        raise RecoveryError("manifiesto con index_sha256 inválido")
    if doc.get("catalog_rows") is not None and doc["catalog_rows"] != catalog_rows:
        raise RecoveryError(
            f"manifiesto catalog_rows={doc['catalog_rows']} != catálogo {catalog_rows}")
    if doc.get("public_key") and doc["public_key"].strip() != cache_key_text:
        raise RecoveryError("public_key del manifiesto no coincide con la clave de cache")
    full_count = len(raw_by_hash)
    full_sha = index_sha_from(raw_by_hash)
    if count == full_count and index_sha == full_sha:
        return {
            "status": "matches_full_index",
            "manifest_narinfos": count,
            "manifest_index_sha256": index_sha,
            "excluded_tags": [],
            "excluded_narinfos": 0,
        }
    delta = full_count - count
    if delta <= 0:
        raise RecoveryError(
            f"manifiesto firmado no coincide: {count} narinfos vs {full_count}")
    by_tag: dict[str, set[str]] = {}
    for stem, tag in tags_by_hash.items():
        by_tag.setdefault(tag, set()).add(stem)
    candidates = [tag for tag, stems in by_tag.items() if len(stems) == delta]
    matches = []
    for tag in candidates:
        if count != full_count - len(by_tag[tag]):
            continue
        if index_sha_from(raw_by_hash, exclude=by_tag[tag]) == index_sha:
            matches.append(tag)
    if len(matches) != 1:
        raise RecoveryError(
            "manifiesto firmado no coincide con el índice ni excluyendo un "
            f"único shard (delta={delta}, candidatos={candidates})")
    tag = matches[0]
    return {
        "status": "matches_subset_excluding_single_shard",
        "manifest_narinfos": count,
        "manifest_index_sha256": index_sha,
        "excluded_tags": [tag],
        "excluded_narinfos": len(by_tag[tag]),
        "full_narinfos": full_count,
        "full_index_sha256": full_sha,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arch", required=True, choices=["aarch64", "x86_64"])
    ap.add_argument("--index-dir", required=True, type=Path)
    ap.add_argument("--catalog-tsv", required=True, type=Path)
    ap.add_argument("--catalog-sig", required=True, type=Path)
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--manifest-sig", required=True, type=Path)
    ap.add_argument("--cache-public-key", required=True, type=Path)
    ap.add_argument("--metadata-pubkey", required=True, type=Path)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--sign-key", type=Path,
                    help="clave privada Ed25519 de metadatos para firmar")
    ap.add_argument("--assets-dir", type=Path,
                    help="directorio con JSON de assets por shard (offline)")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--store-dir", default=ci.DEFAULT_STORE_DIR)
    args = ap.parse_args(argv)
    try:
        if args.store_dir != ci.DEFAULT_STORE_DIR:
            raise RecoveryError(
                f"storeDir esperado {ci.DEFAULT_STORE_DIR}, recibido {args.store_dir}")
        key_name, pubkey, key_text = parse_cache_key(args.cache_public_key)
        # El índice contiene su public.key: si existe debe ser idéntica.
        embedded_key = args.index_dir / "public.key"
        if embedded_key.is_file():
            emb = embedded_key.read_text(encoding="utf-8").strip()
            if emb != key_text:
                raise RecoveryError("public.key del índice no coincide con keys/cache-public.key")
        cache_info = args.index_dir / "nix-cache-info"
        if cache_info.is_file():
            lines = cache_info.read_text(encoding="utf-8").splitlines()
            if f"StoreDir: {args.store_dir}" not in lines:
                raise RecoveryError("nix-cache-info del índice con StoreDir inesperado")
        parsed, raw_by_hash, by_tag = validate_narinfos(
            args.index_dir, args.arch, args.repo, key_name, pubkey,
            args.store_dir)
        tags = set(by_tag)
        if args.assets_dir is not None:
            if not args.assets_dir.is_dir():
                raise RecoveryError(f"no existe --assets-dir: {args.assets_dir}")
            assets_by_tag = load_assets_dir(args.assets_dir, tags)
        else:
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
            if not token:
                raise RecoveryError(
                    "sin --assets-dir se requiere GH_TOKEN/GITHUB_TOKEN para la API")
            assets_by_tag = {tag: fetch_tag_assets(tag, args.repo, token)
                             for tag in sorted(tags)}
        asset_info = verify_assets(parsed, args.repo, assets_by_tag)
        catalog_info = verify_catalog(
            args.catalog_tsv, args.catalog_sig, args.metadata_pubkey, parsed)
        # El catálogo embebido en el índice debe ser el mismo firmado.
        embedded_catalog = args.index_dir / "catalog.tsv"
        if embedded_catalog.is_file() and (
                embedded_catalog.read_bytes() != args.catalog_tsv.read_bytes()):
            raise RecoveryError(
                "catalog.tsv del índice difiere del catálogo firmado de catalog-cache")
        tags_by_hash = {stem: tag
                        for tag, stems in by_tag.items() for stem in stems}
        manifest_info = verify_manifest(
            args.manifest, args.manifest_sig, args.metadata_pubkey, args.arch,
            raw_by_hash, tags_by_hash, key_text,
            catalog_info["catalog_rows_verified"])
        # Inventario con el mismo formateador que cache-inventory.py build.
        doc = ci.build_inventory(args.index_dir, args.arch,
                                 store_dir=args.store_dir)
        if doc["index_sha256"] != index_sha_from(raw_by_hash):
            raise RecoveryError("index_sha256 del inventario no coincide con el índice")
        if doc["count"] != len(parsed):
            raise RecoveryError("count del inventario no coincide con narinfos")
        ci.validate_inventory(doc, arch=args.arch)
        ci.write_json(args.out, doc)
        sig_out = args.out.with_name(args.out.name + ".sig")
        if args.sign_key is not None:
            if not args.sign_key.is_file():
                raise RecoveryError(f"no existe --sign-key: {args.sign_key}")
            res = subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(args.sign_key),
                 "-rawin", "-in", str(args.out), "-out", str(sig_out)],
                capture_output=True, text=True)
            if res.returncode != 0:
                raise RecoveryError(
                    f"no se pudo firmar el inventario: "
                    f"{(res.stderr or res.stdout).strip()[:300]}")
            verify_openssl(args.out, sig_out, args.metadata_pubkey)
        elif sig_out.exists():
            # No dejar una firma vieja junto a un inventario nuevo.
            sig_out.unlink()
        report = {
            "schema": 1,
            "arch": args.arch,
            "repo": args.repo,
            "store_dir": args.store_dir,
            "index_sha256": doc["index_sha256"],
            "inventory_count": doc["count"],
            "inventory_sha256": sha256_file(args.out),
            "inventory_signed": args.sign_key is not None,
            "signature_verified": args.sign_key is not None,
            "public_key": key_name,
            "manifest": manifest_info,
            "catalog": catalog_info,
            "assets": asset_info,
            "references_closure_verified": True,
            "narinfo_signatures_verified": len(parsed),
        }
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        print(json.dumps(report, sort_keys=True))
        return 0
    except (RecoveryError, ci.InventoryError) as exc:
        print(f"recover-main-inventory: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
