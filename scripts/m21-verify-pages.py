#!/usr/bin/env python3
"""Verifica las fuentes M21 publicadas en Pages (solo lectura HTTP).

Para cada fuente `sync=true` de `sources/repos.json` (excluye Pacman) y cada
arquitectura, descarga el catálogo y el inventario firmados, valida sus
firmas ed25519 con `keys/catalog-metadata.pub.pem` (y `cache-inventory.py`),
cuenta filas y, para las fuentes indicadas en `--full-nar-sources`, comprueba
narinfo 200 y NAR 206 (Range) de todos los paths del inventario. Fail-closed:
una firma inválida o un NAR no resoluble hace terminar con código != 0.

No modifica nada ni promueve releases: es evidencia reproducible de lo que
Pages sirve actualmente.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBKEY = ROOT / "keys" / "catalog-metadata.pub.pem"
ARCHES = ("x86_64", "aarch64")
DEFAULT_FULL = (
    "termux-tur-continuous",
    "termux-tur-multilib",
    "termux-tur-nightly",
    "termux-tur-on-device",
    "termux-tur-hacking",
)


def fetch(url: str, timeout: int = 30):
    req = urllib.request.Request(
        url, headers={"User-Agent": "termux-nix-m21-verify/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, b""


def download(url: str, dest: Path) -> int:
    code, body = fetch(url)
    if code == 200:
        dest.write_bytes(body)
    return code or 0


def verify_openssl(data: Path, sig: Path) -> bool:
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(PUBKEY),
         "-rawin", "-in", str(data), "-sigfile", str(sig)],
        capture_output=True)
    return proc.returncode == 0


def verify_inventory(inv: Path, sig: Path, arch: str) -> bool:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "cache-inventory.py"),
         "verify", "--inventory", str(inv), "--sig", str(sig),
         "--pubkey", str(PUBKEY), "--arch", arch],
        capture_output=True)
    return proc.returncode == 0


def check_one_nar(args: tuple[str, str, str]) -> tuple[str, bool, str]:
    base, h, store_path = args
    code, body = fetch(f"{base}/{h}.narinfo")
    if code != 200:
        return h, False, f"narinfo HTTP {code}"
    url = ""
    for line in body.decode("utf-8", "replace").splitlines():
        if line.startswith("URL: "):
            url = line[5:].strip()
            break
    if not url:
        return h, False, "narinfo sin URL"
    if not url.startswith(("http://", "https://")):
        url = f"{base}/{url}"
    req = urllib.request.Request(
        url, headers={"User-Agent": "termux-nix-m21-verify/1",
                      "Range": "bytes=0-31"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = resp.status
            resp.read(32)
    except urllib.error.HTTPError as exc:
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return h, False, f"NAR error: {exc}"
    if status not in (200, 206):
        return h, False, f"NAR HTTP {status}"
    return h, True, ""


def verify_arch(source: str, arch: str, base_url: str, workdir: Path,
                check_nars: bool) -> dict:
    if source == "termux-main":
        base = f"{base_url}/cache/{arch}"
        cat_name = "catalog.tsv"
    else:
        base = f"{base_url}/cache/repos/{source}/{arch}"
        cat_name = f"catalog-{arch}.tsv"
    out = {"url": base, "published": False}
    cat = workdir / f"{source}-{arch}-{cat_name}"
    sig = workdir / f"{source}-{arch}-{cat_name}.sig"
    if download(f"{base}/{cat_name}", cat) != 200:
        return out
    if download(f"{base}/{cat_name}.sig", sig) != 200:
        out["error"] = "catálogo sin firma"
        return out
    out["published"] = True
    out["catalog_url"] = f"{base}/{cat_name}"
    out["catalog_sha256"] = hashlib.sha256(cat.read_bytes()).hexdigest()
    rows = [line for line in cat.read_text(
        encoding="utf-8", errors="replace").splitlines() if line.strip()]
    out["rows"] = len(rows)
    out["catalog_signature_ok"] = verify_openssl(cat, sig)
    if not out["catalog_signature_ok"]:
        out["error"] = "firma de catálogo inválida"
        return out

    inv_url = f"{base}/inventory.json"
    inv = workdir / f"{source}-{arch}-inventory.json"
    inv_sig = workdir / f"{source}-{arch}-inventory.json.sig"
    if download(inv_url, inv) != 200:
        out["inventory"] = {"available": False}
        return out
    if download(inv_url + ".sig", inv_sig) != 200:
        out["inventory"] = {"available": True, "signature_ok": False,
                            "error": "inventario sin firma"}
        return out
    inv_ok = verify_inventory(inv, inv_sig, arch)
    doc = json.loads(inv.read_text(encoding="utf-8"))
    paths = doc.get("paths") or {}
    out["inventory"] = {
        "available": True,
        "sha256": hashlib.sha256(inv.read_bytes()).hexdigest(),
        "signature_ok": inv_ok,
        "count": doc.get("count", len(paths)),
        "index_sha256": doc.get("index_sha256"),
        "url": inv_url,
    }
    if not inv_ok:
        out["inventory"]["error"] = "firma de inventario inválida"
        return out
    out["inventory"]["narinfos_checked"] = 0
    out["inventory"]["nars_checked"] = 0
    if check_nars:
        work = []
        for h, meta in paths.items():
            store = meta.get("storePath", "") if isinstance(meta, dict) else ""
            work.append((base, h, store))
        ok = 0
        bad = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for h, passed, reason in pool.map(check_one_nar, work):
                if passed:
                    ok += 1
                else:
                    bad.append({"hash": h, "reason": reason})
        out["inventory"]["narinfos_checked"] = len(work)
        out["inventory"]["nars_checked"] = ok
        out["inventory"]["nars_bad"] = bad
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url",
                    default="https://leonisaurov.github.io/termux-nix")
    ap.add_argument("--repo-root", default=str(ROOT))
    ap.add_argument("--out", default="-")
    ap.add_argument("--full-nar-sources", default=",".join(DEFAULT_FULL),
                    help="fuentes cuyos NAR se comprueban por completo")
    ap.add_argument("--source", action="append", default=[],
                    help="limita a estas fuentes (repetible)")
    args = ap.parse_args(argv)
    root = Path(args.repo_root).resolve()
    repos = json.loads((root / "sources" / "repos.json").read_text(
        encoding="utf-8"))["sources"]
    full = {s for s in args.full_nar_sources.split(",") if s}
    want = set(args.source) or None
    selected = []
    for sid, meta in repos.items():
        if meta.get("format") != "debian" or meta.get("sync") is not True:
            continue
        if want is not None and sid not in want:
            continue
        selected.append((sid, meta))
    selected.sort(key=lambda kv: -kv[1].get("priority", 0))

    failures = []
    sources = []
    with tempfile.TemporaryDirectory(prefix="m21verify-") as tmp:
        workdir = Path(tmp)
        for sid, meta in selected:
            entry = {
                "source": sid,
                "stability": meta.get("stability"),
                "sync": meta.get("sync"),
                "arches": {},
            }
            for arch in ARCHES:
                info = verify_arch(sid, arch, args.base_url, workdir,
                                   sid in full)
                entry["arches"][arch] = info
                if info.get("published"):
                    if not info.get("catalog_signature_ok"):
                        failures.append(f"{sid}/{arch}: catálogo inválido")
                    inv = info.get("inventory") or {}
                    if inv.get("available") and not inv.get("signature_ok"):
                        failures.append(f"{sid}/{arch}: inventario inválido")
                    if inv.get("nars_bad"):
                        failures.append(
                            f"{sid}/{arch}: {len(inv['nars_bad'])} NAR malos")
            sources.append(entry)

    doc = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "base_url": args.base_url,
        "stable_release_note": (
            "Evidencia de fuentes M21 publicadas; la release estable sigue "
            "siendo la del pin más reciente y no se modifica aquí."),
        "full_nar_sources": sorted(full),
        "sources": sources,
        "summary": {
            "sources": len(sources),
            "published_sources": sum(
                1 for s in sources
                if any(a.get("published") for a in s["arches"].values())),
            "nars_checked": sum(
                (a.get("inventory") or {}).get("nars_checked", 0)
                for s in sources for a in s["arches"].values()),
            "failures": failures,
        },
    }
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    if failures:
        for f in failures:
            print(f"m21-verify: FAIL: {f}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
