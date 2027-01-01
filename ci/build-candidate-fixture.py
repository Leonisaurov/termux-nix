#!/usr/bin/env python3
"""Genera una fixture candidata COHERENTE con el checkout actual (sin publicar).

A diferencia de ``ci/prepare-parity-fixture.py`` (que parte del snapshot
público y solo le añade procedencia antes de re-firmarlo), este script:

1. descarga y verifica el snapshot/flake/catalog públicos firmados (generación
   base inmutable) usando la clave pública de metadatos;
2. convierte/lee el índice APT en vivo a ``packages.json``;
3. regenera el flake desde el checkout actual reutilizando la generación base
   como respaldo (``gen-flake.py --reuse-flake-tar``), de modo que el flake
   candidato incorpora el ``nix/termuxpkgs`` y la metadata actuales, conserva
   los outPaths S1 publicados y recalcula ``provenance.catalogId``;
4. falla cerrado si algún paquete del catálogo se omite, si el hash de
   ``termuxpkgs`` del flake candidato no coincide con el del checkout o si la
   paridad catálogo/flake no es estricta;
5. firma flake, catalog.tsv, snapshot.json y ``candidate-info.json`` con la
   clave de metadatos proporcionada (en CI, la clave de producción sin
   exportarla fuera del runner) y deja el bundle en ``--fixture-dir``.

No publica nada: los artefactos solo viven en el runner/artefacto privado de
Actions. ``candidate-info.json`` es metadato separado; el manifiesto de
bootstrap mantiene su contrato schema 1 sin cambios.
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
    raise SystemExit(f"candidate-fixture: {msg}")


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


def verify_sig(pubkey: Path, data: Path, sig: Path) -> None:
    if not sig.is_file():
        die(f"falta firma: {sig}")
    proc = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(data), "-sigfile", str(sig)],
        text=True, capture_output=True)
    if proc.returncode != 0:
        die(f"firma inválida para {data.name}: {proc.stderr.strip()}")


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


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        die(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["curl", "-fsSL", "--retry", "5", "--connect-timeout", "20",
         "-o", str(dest), url])


def build_candidate(*, arch: str, repo_root: Path, work_dir: Path,
                    fixture_dir: Path, metadata_key: Path, packages_json: Path,
                    base_snapshot_path: Path, base_snapshot_sig: Path,
                    base_flake_tar: Path, base_catalog_tsv: Path,
                    upstream_pub: Path, source_commit: str,
                    source_ref: str, recipe_version: str = "1",
                    generated: str | None = None,
                    base_generated: str | None = None,
                    seeds_file: Path | None = None,
                    seeds: list[str] | None = None,
                    toolchain_manifest: Path | None = None,
                    toolchain_export: Path | None = None) -> dict:
    """Núcleo reutilizable: base ya descargada/firmada -> fixture candidata."""
    repo = repo_root.resolve()
    work = work_dir.resolve()
    fixture = fixture_dir.resolve()
    if fixture.exists():
        shutil.rmtree(fixture)
    fixture.mkdir(parents=True)
    work.mkdir(parents=True, exist_ok=True)

    if not repo.joinpath("scripts", "gen-flake.py").is_file():
        die(f"repo sin scripts/gen-flake.py: {repo}")
    if not metadata_key.is_file():
        die(f"falta clave de metadatos: {metadata_key}")
    if not packages_json.is_file():
        die(f"falta packages.json: {packages_json}")

    # Verificar la generación base antes de reutilizarla.
    verify_sig(upstream_pub, base_snapshot_path, base_snapshot_sig)
    try:
        base_snap = json.loads(base_snapshot_path.read_text(encoding="utf-8"))
    except Exception as exc:
        die(f"snapshot base ilegible: {exc}")
    if base_snap.get("schema") != 1 or base_snap.get("arch") != arch:
        die(f"snapshot base inesperado: schema={base_snap.get('schema')} "
            f"arch={base_snap.get('arch')}")
    base_comps = base_snap.get("components") or {}
    for name, path in (("termux-flake.tar.gz", base_flake_tar),
                       ("catalog.tsv", base_catalog_tsv)):
        meta = base_comps.get(name)
        if not isinstance(meta, dict):
            die(f"snapshot base sin componente {name}")
        if sha256_file(path) != meta.get("sha256"):
            die(f"sha256 base de {name} no coincide con snapshot")
        if "size" in meta and int(meta["size"]) != path.stat().st_size:
            die(f"tamaño base de {name} no coincide con snapshot")
    verify_sig(upstream_pub, base_flake_tar,
               Path(str(base_flake_tar) + ".sig"))
    verify_sig(upstream_pub, base_catalog_tsv,
               Path(str(base_catalog_tsv) + ".sig"))

    base_flake_dir = work / "base-flake"
    safe_extract(base_flake_tar, base_flake_dir)
    gen = load_module("gen_flake_candidate_fixture", repo / "scripts" / "gen-flake.py")

    converter_rev = run(
        [sys.executable, str(repo / "scripts" / "termux-apt-to-nix.py"),
         "--semantics-rev"], capture=True).stdout.strip()
    if not converter_rev:
        die("no se obtuvo --semantics-rev del conversor")

    if generated is None:
        base_cat_doc = json.loads(
            (base_flake_dir / "catalog.json").read_text(encoding="utf-8"))
        generated = (base_cat_doc.get("generated")
                     or base_generated
                     or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    # Entrada congelada coherente: el catalog.tsv público puede contener filas
    # de una generación que el flake base no expone, y el índice vivo puede
    # traer altas nuevas ajenas a la generación publicada. Se deriva el
    # catálogo canónico del flake base (inventario real expuesto) y se filtra
    # packages.json a esos paquetes; gen-flake falla cerrado si omite alguno.
    frozen_catalog = work / "base-catalog-canonical.tsv"
    frozen_packages = work / "packages-frozen.json"
    run([sys.executable, str(repo / "ci" / "prepare-frozen-catalog.py"),
         "--base-flake-dir", str(base_flake_dir),
         "--packages-json", str(packages_json),
         "--out-catalog", str(frozen_catalog),
         "--out-packages", str(frozen_packages)])

    flake_dir = work / "candidate-flake"
    if flake_dir.exists():
        shutil.rmtree(flake_dir)
    report_path = work / "candidate-flake-report.json"
    s2_recipe = repo / "s2" / "packages.json"
    cmd = [
        sys.executable, str(repo / "scripts" / "gen-flake.py"),
        "--packages-json", str(frozen_packages),
        "--catalog-tsv", str(frozen_catalog),
        "--arch", arch,
        "--out-dir", str(flake_dir),
        "--generated", generated,
        "--report", str(report_path),
        "--reuse-flake-tar", str(base_flake_tar),
        "--converter-rev", converter_rev,
        "--recipe-version", recipe_version,
    ]
    if str(recipe_version) == "4":
        if toolchain_manifest is None:
            die("--recipe-version 4 requiere --toolchain-manifest")
        cmd += ["--recipe-v4-toolchain", str(toolchain_manifest)]
    if s2_recipe.is_file():
        cmd += ["--s2-packages", str(s2_recipe)]
    run(cmd)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("skipped"):
        detail = report.get("skipped_detail") or {}
        sample = "; ".join(f"{k}: {v}" for k, v in
                           sorted(detail.items())[:5])
        die(f"gen-flake omitió {report.get('skipped')} paquetes del catálogo "
            f"base (no se publica un candidato incompleto): {sample}")
    if int(report.get("packages") or 0) <= 0:
        die("el flake candidato no expuso ningún paquete")

    # Coherencia del catálogo candidato y provenance estricta.
    cat_tsv = fixture / "catalog.tsv"
    run([sys.executable, str(repo / "scripts" / "termux-catalog-parity.py"),
         "write-catalog", "--flake-dir", str(flake_dir),
         "--out", str(cat_tsv)])
    seeds_file = seeds_file or repo / "scripts" / "system-seeds.txt"
    seeds = list(seeds) if seeds else ["python"]
    verify_cmd = [sys.executable, str(repo / "scripts" / "termux-catalog-parity.py"),
                  "verify", "--flake-dir", str(flake_dir),
                  "--catalog-tsv", str(cat_tsv), "--arch", arch,
                  "--store-dir", STORE_DIR,
                  "--own-name", "nix", "--own-name", "libblake3",
                  "--own-name", "termux-nix",
                  "--seeds-file", str(seeds_file),
                  "--strict-catalog", "--require-provenance"]
    for seed in seeds:
        verify_cmd += ["--seed", seed]
    run(verify_cmd)

    prov_mod = load_module(
        "candidate_provenance_fixture", repo / "scripts" / "candidate-provenance.py")
    source_tp = prov_mod.source_termuxpkgs_hash(repo)
    flake_tp = prov_mod.flake_termuxpkgs_hash(flake_dir)
    if flake_tp != source_tp:
        die(f"flake candidato termuxpkgs {flake_tp} != checkout {source_tp}")
    if report.get("termuxpkgsSha256") not in (None, source_tp):
        die("informe de gen-flake con termuxpkgs distinto al checkout")
    if sha256_file(flake_dir / "catalog.json") and not cat_tsv.is_file():
        die("catalog.tsv candidato ausente")

    flake_out = fixture / "termux-flake.tar.gz"
    run(["tar", "--sort=name", "--mtime=@0", "--owner=0", "--group=0",
         "--numeric-owner", "-czf", str(flake_out), "-C", str(flake_dir), "."])
    sign_script = repo / "scripts" / "sign-metadata.sh"
    run(["bash", str(sign_script), str(metadata_key), str(flake_out),
         str(cat_tsv)])

    comp_names = ["catalog.tsv", "catalog.tsv.sig",
                  "termux-flake.tar.gz", "termux-flake.tar.gz.sig"]
    comps = {}
    for name in comp_names:
        p = fixture / name
        comps[name] = {"sha256": sha256_file(p), "size": p.stat().st_size}
    canonical = {
        "arch": arch,
        "components": {k: {"sha256": v["sha256"], "size": v["size"]}
                       for k, v in sorted(comps.items())},
    }
    sid = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    snap = {
        "schema": 1,
        "arch": arch,
        "snapshot": sid,
        "generated": created,
        "components": comps,
    }
    snap_out = fixture / "snapshot.json"
    snap_out.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
    run(["bash", str(sign_script), str(metadata_key), str(snap_out)])

    all_comps = dict(comps)
    for name in ("snapshot.json", "snapshot.json.sig"):
        p = fixture / name
        all_comps[name] = {"sha256": sha256_file(p), "size": p.stat().st_size}

    base_cat_sha = sha256_file(base_catalog_tsv)
    base_flake_sha = sha256_file(base_flake_tar)
    base_tp = ""
    if (base_flake_dir / "termuxpkgs.sha256").is_file():
        base_tp = (base_flake_dir / "termuxpkgs.sha256").read_text(
            encoding="utf-8").strip()
    candidate_toolchain = None
    if toolchain_manifest is not None:
        if toolchain_export is None:
            die("--toolchain-manifest requiere --toolchain-export")
        if not Path(toolchain_manifest).is_file():
            die(f"no existe --toolchain-manifest: {toolchain_manifest}")
        if not Path(toolchain_export).is_file():
            die(f"no existe --toolchain-export: {toolchain_export}")
        seed_mod = load_module(
            "recipe_v4_toolchain_seed_fixture",
            repo / "scripts" / "recipe-v4-toolchain-seed.py")
        seed_doc = seed_mod.build_descriptor(
            Path(toolchain_manifest), Path(toolchain_export))
        tc_manifest = fixture / "recipe-v4-toolchain.json"
        tc_export = fixture / "toolchain-export.nar"
        shutil.copyfile(toolchain_manifest, tc_manifest)
        shutil.copyfile(toolchain_export, tc_export)
        run(["bash", str(sign_script), str(metadata_key), str(tc_manifest)])
        candidate_toolchain = {
            "required": True,
            "recipeVersion": 4,
            "toolchainId": seed_doc["toolchainId"],
            "toolchainDigest": seed_doc["toolchainDigest"],
            "manifestSha256": seed_doc["manifestSha256"],
            "exportSha256": seed_doc["exportSha256"],
            "exportSize": seed_doc["exportSize"],
            "initialTrust": "keys/catalog-metadata.pub.pem",
            "importMechanism": "nix-store --import",
        }
    info = prov_mod.build_info(
        arch=arch, source_commit=source_commit, source_ref=source_ref,
        source_tp_hash=source_tp, flake_dir=flake_dir, snapshot=snap,
        components=all_comps,
        base={
            "snapshot": base_snap.get("snapshot", ""),
            "generated": base_snap.get("generated", ""),
            "catalog_sha256": base_cat_sha,
            "flake_sha256": base_flake_sha,
            "termuxpkgs_sha256": base_tp,
        },
        created=created, toolchain=candidate_toolchain)
    info_path = fixture / "candidate-info.json"
    info_path.write_text(json.dumps(info, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    run(["bash", str(sign_script), str(metadata_key), str(info_path)])

    # Verificación final fail-closed de la fixture generada.
    try:
        prov_mod.verify_candidate(
            candidate_info=info_path, pubkey=upstream_pub,
            fixture_dir=fixture, flake_dir=flake_dir, repo_root=repo,
            expected_commit=source_commit)
    except prov_mod.ProvenanceError as exc:
        die(f"verificación de procedencia falló: {exc}")
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", required=True, choices=["x86_64", "aarch64"])
    ap.add_argument("--upstream-url", required=True)
    ap.add_argument("--work-dir", required=True, type=Path)
    ap.add_argument("--fixture-dir", required=True, type=Path)
    ap.add_argument("--metadata-key", required=True, type=Path)
    ap.add_argument("--repo-root", required=True, type=Path)
    ap.add_argument("--packages-index", type=Path, default=None,
                    help="índice Packages vivo ya verificado")
    ap.add_argument("--packages-json", type=Path, default=None,
                    help="packages.json ya convertido (alternativa para tests)")
    ap.add_argument("--source-commit", default=None)
    ap.add_argument("--source-ref", default="")
    ap.add_argument("--recipe-version", default="1")
    ap.add_argument("--toolchain-manifest", type=Path, default=None,
                    help="manifiesto del toolchain inmutable Recipe v4")
    ap.add_argument("--toolchain-export", type=Path, default=None,
                    help="export NAR del cierre del toolchain Recipe v4")
    ap.add_argument("--upstream-pubkey", type=Path, default=None,
                    help="clave pública para verificar la base (default repo)")
    ap.add_argument("--seeds-file", type=Path, default=None,
                    help="semillas de paridad (default scripts/system-seeds.txt)")
    ap.add_argument("--seed", action="append", default=None,
                    help="semilla obligatoria (repetible; default python)")
    args = ap.parse_args(argv)

    if bool(args.packages_index) == bool(args.packages_json):
        die("se requiere --packages-index o --packages-json (uno solo)")
    repo = args.repo_root.resolve()
    work = args.work_dir.resolve()
    if work.exists():
        shutil.rmtree(work)
    upstream = work / "upstream"
    upstream.mkdir(parents=True)
    fixture = args.fixture_dir.resolve()
    if fixture.exists():
        shutil.rmtree(fixture)

    upstream_pub = args.upstream_pubkey or (
        repo / "keys" / "catalog-metadata.pub.pem")
    if not upstream_pub.is_file():
        die(f"falta clave pública de metadatos: {upstream_pub}")
    if not args.metadata_key.is_file():
        die(f"falta clave de metadatos: {args.metadata_key}")

    base_url = args.upstream_url.rstrip("/")
    snap_path = upstream / "snapshot.json"
    snap_sig = upstream / "snapshot.json.sig"
    download(f"{base_url}/snapshot.json", snap_path)
    download(f"{base_url}/snapshot.json.sig", snap_sig)
    verify_sig(upstream_pub, snap_path, snap_sig)
    try:
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    except Exception as exc:
        die(f"snapshot.json ilegible: {exc}")
    if snapshot.get("schema") != 1 or snapshot.get("arch") != args.arch:
        die(f"snapshot inesperado: schema={snapshot.get('schema')} "
            f"arch={snapshot.get('arch')}")
    base_flake = upstream / "termux-flake.tar.gz"
    base_catalog = upstream / "catalog.tsv"
    for name, dest in (("termux-flake.tar.gz", base_flake),
                       ("termux-flake.tar.gz.sig",
                        upstream / "termux-flake.tar.gz.sig"),
                       ("catalog.tsv", base_catalog),
                       ("catalog.tsv.sig", upstream / "catalog.tsv.sig")):
        download(f"{base_url}/{name}", dest)
        if not name.endswith(".sig"):
            verify_component(snapshot, name, dest)
    verify_sig(upstream_pub, base_flake, upstream / "termux-flake.tar.gz.sig")
    verify_sig(upstream_pub, base_catalog, upstream / "catalog.tsv.sig")

    if args.packages_json:
        packages_json = args.packages_json.resolve()
        if not packages_json.is_file():
            die(f"packages.json inexistente: {packages_json}")
    else:
        meta_dir = work / "packages-meta"
        meta_dir.mkdir(parents=True)
        conv_cmd = [sys.executable, str(repo / "scripts" / "termux-apt-to-nix.py"),
                     "--index", str(args.packages_index.resolve()),
                     "--arch", args.arch, "--all", "--out-dir", str(meta_dir),
                     "--recipe-version", str(args.recipe_version)]
        if str(args.recipe_version) == "4":
            if args.toolchain_manifest is None:
                die("--recipe-version 4 requiere --toolchain-manifest")
            conv_cmd += ["--toolchain-manifest", str(args.toolchain_manifest)]
        run(conv_cmd)
        packages_json = meta_dir / "packages.json"
        if not packages_json.is_file():
            die("el conversor no generó packages.json")

    commit = args.source_commit
    if not commit:
        proc = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              capture_output=True, text=True)
        commit = proc.stdout.strip() if proc.returncode == 0 else ""
    if not commit:
        die("no se pudo determinar source commit")
    ref = args.source_ref
    if not ref:
        proc = subprocess.run(
            ["git", "-C", str(repo), "describe", "--tags", "--always",
             "--dirty"], capture_output=True, text=True)
        ref = proc.stdout.strip() if proc.returncode == 0 else ""

    info = build_candidate(
        arch=args.arch, repo_root=repo, work_dir=work, fixture_dir=fixture,
        metadata_key=args.metadata_key, packages_json=packages_json,
        base_snapshot_path=snap_path, base_snapshot_sig=snap_sig,
        base_flake_tar=base_flake, base_catalog_tsv=base_catalog,
        upstream_pub=upstream_pub, source_commit=commit, source_ref=ref,
        recipe_version=args.recipe_version,
        base_generated=snapshot.get("generated", ""),
        seeds_file=args.seeds_file, seeds=args.seed,
        toolchain_manifest=args.toolchain_manifest,
        toolchain_export=args.toolchain_export)
    print(f"fixture candidata coherente lista: arch={args.arch} "
          f"snapshot={info['snapshot']} catalogId={info['flake']['catalog_id']} "
          f"termuxpkgs={info['flake']['termuxpkgs_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
