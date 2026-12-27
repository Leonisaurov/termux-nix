#!/usr/bin/env python3
"""Prepara una fixture de snapshot firmada para cualificar el bootstrap.

Parte de un snapshot público YA firmado por la clave de metadatos del repo
(snapshot.json + termux-flake.tar.gz + catalog.tsv y sus .sig), verifica
todos los bytes con `keys/catalog-metadata.pub.pem`, añade la procedencia que
falte al catalog.json del flake, deriva un catalog.tsv canónico con el mismo
validador que usa el bootstrap y firma la fixture con una clave efímera.

No publica nada ni toca releases: la fixture vive en un directorio temporal y
el bootstrap la consume a través de un proxy local en el job de CI.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

STORE_DIR = "/data/data/com.termux/files/usr/nix/store"


def die(msg: str) -> None:
    raise SystemExit(f"fixture: {msg}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, text=True, capture_output=capture)
    if proc.returncode != 0:
        out = (proc.stdout or "") + (proc.stderr or "")
        die(f"falló {' '.join(cmd)} (rc={proc.returncode})\n{out[-4000:]}")
    return proc


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["curl", "-fsSL", "--retry", "5", "--connect-timeout", "20",
         "-o", str(dest), url])


def verify_sig(pubkey: Path, data: Path, sig: Path) -> None:
    if not sig.is_file():
        die(f"falta firma: {sig}")
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(data), "-sigfile", str(sig)],
        text=True, capture_output=True)
    if proc.returncode != 0:
        die(f"firma inválida para {data.name}: {proc.stderr.strip()}")


def load_gen_flake(repo: Path):
    path = repo / "scripts" / "gen-flake.py"
    spec = importlib.util.spec_from_file_location("gen_flake_fixture", path)
    if spec is None or spec.loader is None:
        die(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify_component(snapshot: dict, name: str, path: Path) -> None:
    meta = (snapshot.get("components") or {}).get(name)
    if not isinstance(meta, dict):
        die(f"snapshot sin componente {name}")
    got_size = path.stat().st_size
    got_sha = sha256_file(path)
    if got_sha != meta.get("sha256"):
        die(f"sha256 de {name} no coincide con snapshot: {got_sha}")
    if "size" in meta and int(meta["size"]) != got_size:
        die(f"tamaño de {name} no coincide con snapshot: {got_size}")


def safe_extract(tar_path: Path, out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            p = Path(member.name)
            if p.is_absolute() or ".." in p.parts:
                die(f"entrada insegura en {tar_path.name}: {member.name!r}")
        try:
            tf.extractall(out_dir, filter="data")
        except TypeError:
            tf.extractall(out_dir)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", required=True, choices=["x86_64", "aarch64"])
    ap.add_argument("--upstream-url", required=True)
    ap.add_argument("--work-dir", required=True, type=Path)
    ap.add_argument("--fixture-dir", required=True, type=Path)
    ap.add_argument("--metadata-key", required=True, type=Path)
    ap.add_argument("--repo-root", required=True, type=Path)
    ap.add_argument("--recipe-version", default="1")
    args = ap.parse_args(argv)

    repo = args.repo_root.resolve()
    upstream_base = args.upstream_url.rstrip("/")
    work = args.work_dir.resolve()
    upstream = work / "upstream"
    flake_src = work / "flake-src"
    fixture = args.fixture_dir.resolve()
    if upstream.exists():
        shutil.rmtree(upstream)
    if flake_src.exists():
        shutil.rmtree(flake_src)
    if fixture.exists():
        shutil.rmtree(fixture)
    upstream.mkdir(parents=True)
    fixture.mkdir(parents=True)

    upstream_pub = repo / "keys" / "catalog-metadata.pub.pem"
    if not upstream_pub.is_file():
        die(f"falta clave pública de metadatos: {upstream_pub}")
    if not args.metadata_key.is_file():
        die(f"falta clave efímera: {args.metadata_key}")

    snap_path = upstream / "snapshot.json"
    snap_sig = upstream / "snapshot.json.sig"
    download(f"{upstream_base}/snapshot.json", snap_path)
    download(f"{upstream_base}/snapshot.json.sig", snap_sig)
    verify_sig(upstream_pub, snap_path, snap_sig)
    try:
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    except Exception as exc:
        die(f"snapshot.json ilegible: {exc}")
    if snapshot.get("schema") != 1 or snapshot.get("arch") != args.arch:
        die(f"snapshot inesperado: schema={snapshot.get('schema')} "
            f"arch={snapshot.get('arch')}")

    needed = ["termux-flake.tar.gz", "termux-flake.tar.gz.sig",
              "catalog.tsv", "catalog.tsv.sig"]
    for name in needed:
        dest = upstream / name
        download(f"{upstream_base}/{name}", dest)
        verify_component(snapshot, name, dest)
    verify_sig(upstream_pub, upstream / "termux-flake.tar.gz",
               upstream / "termux-flake.tar.gz.sig")
    verify_sig(upstream_pub, upstream / "catalog.tsv",
               upstream / "catalog.tsv.sig")

    safe_extract(upstream / "termux-flake.tar.gz", flake_src)
    catalog_path = flake_src / "catalog.json"
    if not catalog_path.is_file():
        die("termux-flake.tar.gz sin catalog.json")
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    if data.get("arch") != args.arch or data.get("system") != f"{args.arch}-android":
        die("catalog.json arch/system no coincide con la arquitectura")
    if data.get("storeDir") != STORE_DIR:
        die(f"catalog.json storeDir inesperado: {data.get('storeDir')!r}")

    gen = load_gen_flake(repo)
    converter_rev = run(
        [sys.executable, str(repo / "scripts" / "termux-apt-to-nix.py"),
         "--semantics-rev"], capture=True).stdout.strip()
    if not converter_rev:
        die("no se obtuvo --semantics-rev del conversor")

    prov = data.get("provenance")
    if prov is not None:
        if not isinstance(prov, dict):
            die("provenance no es un objeto")
        conv_existing = prov.get("converterRev")
        recipe_existing = prov.get("recipeVersion")
        if not isinstance(conv_existing, str) or not conv_existing \
                or not isinstance(recipe_existing, str) or not recipe_existing:
            die("provenance existente sin converterRev/recipeVersion")
        computed = gen.catalog_provenance(data, conv_existing, recipe_existing)
        for key in ("arch", "system", "storeDir", "metadataRev",
                    "derivationRev", "closureRev", "hiddenDrvsRev",
                    "catalogId"):
            if prov.get(key) != computed[key]:
                die(f"provenance existente incoherente: {key}")
        # Se conserva la procedencia original si ya era válida.
    else:
        prov = gen.catalog_provenance(data, converter_rev,
                                      args.recipe_version)
        data["provenance"] = prov
    catalog_path.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8")

    flake_out = fixture / "termux-flake.tar.gz"
    run(["tar", "-czf", str(flake_out), "-C", str(flake_src), "."])

    catalog_out = fixture / "catalog.tsv"
    run([sys.executable, str(repo / "scripts" / "termux-catalog-parity.py"),
         "write-catalog", "--flake-dir", str(flake_src),
         "--out", str(catalog_out)])

    seeds_file = repo / "scripts" / "system-seeds.txt"
    run([sys.executable, str(repo / "scripts" / "termux-catalog-parity.py"),
         "verify", "--flake-dir", str(flake_src),
         "--catalog-tsv", str(catalog_out), "--arch", args.arch,
         "--store-dir", STORE_DIR,
         "--own-name", "nix", "--own-name", "libblake3",
         "--own-name", "termux-nix",
         "--seeds-file", str(seeds_file), "--seed", "python",
         "--strict-catalog", "--require-provenance"])

    sign_script = repo / "scripts" / "sign-metadata.sh"
    run(["bash", str(sign_script), str(args.metadata_key),
         str(flake_out), str(catalog_out)])

    comp_names = ["catalog.tsv", "catalog.tsv.sig",
                  "termux-flake.tar.gz", "termux-flake.tar.gz.sig"]
    comps = {}
    for name in comp_names:
        p = fixture / name
        comps[name] = {"sha256": sha256_file(p), "size": p.stat().st_size}
    canonical = {
        "arch": args.arch,
        "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                       for k, v in sorted(comps.items())},
    }
    sid = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    snap = {
        "schema": 1,
        "arch": args.arch,
        "snapshot": sid,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "components": comps,
    }
    snap_out = fixture / "snapshot.json"
    snap_out.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
    run(["bash", str(sign_script), str(args.metadata_key), str(snap_out)])

    print(f"fixture lista: arch={args.arch} catalogId={prov.get('catalogId')} "
          f"snapshot={sid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
