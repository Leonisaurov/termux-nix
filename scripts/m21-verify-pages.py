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
import os
import subprocess
import sys
import tempfile
import time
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


def download_retry(url: str, dest: Path, attempts: int = 4) -> int:
    code = 0
    sep = "&" if "?" in url else "?"
    for i in range(attempts):
        # Los assets del Release reemplazados pueden seguir servidos desde
        # la caché CDN con la URL pelada; la query única evita el obsoleto.
        attempt_url = url
        if "/releases/download/" in url:
            attempt_url = f"{url}{sep}cb={time.time_ns()}-{i}"
        code = download(attempt_url, dest)
        if code == 200:
            return code
        if code in (403, 404, 410):
            break
        time.sleep(min(2 * (i + 1), 8))
    return code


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


def verify_release_state(source: str, arch: str, repo: str,
                         inventory_doc: dict | None, workdir: Path) -> dict:
    """Verifica checkpoint-state firmado del Release repo-pilots."""
    out = {"available": False}
    if not repo:
        out["error"] = "falta --repo/GITHUB_REPOSITORY para release-assets"
        return out
    base = f"https://github.com/{repo}/releases/download/repo-pilots"
    name = f"checkpoint-state-{source}-{arch}.json"
    state = workdir / f"release-{source}-{arch}-state.json"
    sig = workdir / f"release-{source}-{arch}-state.json.sig"
    code = download_retry(f"{base}/{name}", state)
    if code != 200:
        out["error"] = f"checkpoint-state HTTP {code}"
        return out
    out["available"] = True
    out["url"] = f"{base}/{name}"
    code = download_retry(f"{base}/{name}.sig", sig)
    if code != 200:
        out["signature_ok"] = False
        out["error"] = f"firma checkpoint-state HTTP {code}"
        return out
    out["signature_ok"] = verify_openssl(state, sig)
    if not out["signature_ok"]:
        out["error"] = "firma de checkpoint-state inválida"
        return out
    try:
        doc = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        out["error"] = f"checkpoint-state JSON inválido: {exc}"
        return out
    if doc.get("source") != source or doc.get("arch") != arch:
        out["error"] = (
            f"checkpoint-state source/arch incoherente: "
            f"{doc.get('source')}/{doc.get('arch')}")
        return out
    out["snapshot"] = doc.get("snapshot")
    out["index_sha256"] = doc.get("index_sha256")
    out["sync_complete"] = doc.get("sync_complete")
    out["policy_fingerprint"] = doc.get("policy_fingerprint")
    out["dependency_fingerprint"] = doc.get("dependency_fingerprint")
    # El inventario de Pages se copia verbatim del inventario firmado del
    # Release repo-pilots: verificamos el asset firmado del Release y lo
    # comparamos con lo que sirve Pages. El index_sha256 del checkpoint-state
    # es el del índice de la fuente upstream y no es comparable con éste.
    inv_name = f"inventory-{source}-{arch}.json"
    rel_inv = workdir / f"release-{source}-{arch}-inventory.json"
    rel_sig = workdir / f"release-{source}-{arch}-inventory.json.sig"
    inv_state = {"available": False, "url": f"{base}/{inv_name}"}
    code = download_retry(f"{base}/{inv_name}", rel_inv)
    if code != 200:
        inv_state["error"] = f"inventario Release HTTP {code}"
        out["release_inventory"] = inv_state
        out["error"] = inv_state["error"]
        return out
    inv_state["available"] = True
    code = download_retry(f"{base}/{inv_name}.sig", rel_sig)
    if code != 200:
        inv_state["signature_ok"] = False
        inv_state["error"] = f"firma inventario Release HTTP {code}"
        out["release_inventory"] = inv_state
        out["error"] = inv_state["error"]
        return out
    inv_state["signature_ok"] = verify_inventory(rel_inv, rel_sig, arch)
    if not inv_state["signature_ok"]:
        inv_state["error"] = "firma de inventario Release inválida"
        out["release_inventory"] = inv_state
        out["error"] = inv_state["error"]
        return out
    try:
        rel_doc = json.loads(rel_inv.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        inv_state["error"] = f"inventario Release JSON inválido: {exc}"
        out["release_inventory"] = inv_state
        out["error"] = inv_state["error"]
        return out
    inv_state["count"] = rel_doc.get("count")
    inv_state["index_sha256"] = rel_doc.get("index_sha256")
    out["release_inventory"] = inv_state
    inv_index = (inventory_doc or {}).get("index_sha256")
    rel_index = rel_doc.get("index_sha256")
    if not rel_index or not inv_index or rel_index != inv_index:
        out["error"] = (
            f"inventario Release index_sha256 ({rel_index}) != "
            f"inventario Pages ({inv_index})")
    return out


def verify_arch(source: str, arch: str, base_url: str, workdir: Path,
                check_nars: bool, nar_limit: int = 0,
                verify_release_assets: bool = False, repo: str = "") -> dict:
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
        total = len(work)
        if nar_limit and nar_limit > 0:
            work = work[:nar_limit]
        ok = 0
        bad = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for h, passed, reason in pool.map(check_one_nar, work):
                if passed:
                    ok += 1
                else:
                    bad.append({"hash": h, "reason": reason})
        out["inventory"]["narinfos_checked"] = len(work)
        out["inventory"]["nar_total"] = total
        out["inventory"]["nar_limited"] = len(work) < total
        out["inventory"]["nars_checked"] = ok
        out["inventory"]["nars_bad"] = bad
    if verify_release_assets:
        out["release_state"] = verify_release_state(
            source, arch, repo, doc, workdir)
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
    ap.add_argument("--arch", choices=("both", "x86_64", "aarch64"),
                    default="both")
    ap.add_argument("--check-nars", action="store_true",
                    help="comprueba NAR de todas las fuentes seleccionadas")
    ap.add_argument("--nar-limit", type=int, default=0,
                    help="límite de NAR por fuente/arch (0 = todos)")
    ap.add_argument("--release-assets", action="store_true",
                    help="verifica checkpoint-state firmado en Release repo-pilots")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = ap.parse_args(argv)
    if args.nar_limit < 0:
        ap.error("--nar-limit debe ser >= 0")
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
    arches = (ARCHES if args.arch == "both" else (args.arch,))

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
            for arch in arches:
                info = verify_arch(
                    sid, arch, args.base_url, workdir,
                    args.check_nars or sid in full,
                    nar_limit=args.nar_limit,
                    verify_release_assets=args.release_assets,
                    repo=args.repo)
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
                    state = info.get("release_state")
                    if args.release_assets and (
                            not state or not state.get("available")
                            or not state.get("signature_ok")
                            or state.get("error")):
                        detail = (state or {}).get("error") or "ausente"
                        failures.append(
                            f"{sid}/{arch}: checkpoint-state Release inválido ({detail})")
            sources.append(entry)

    doc = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "base_url": args.base_url,
        "stable_release_note": (
            "Evidencia de fuentes M21 publicadas; la release estable sigue "
            "siendo la del pin más reciente y no se modifica aquí."),
        "arch_selector": args.arch,
        "full_nar_sources": sorted(full),
        "release_assets": bool(args.release_assets),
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
