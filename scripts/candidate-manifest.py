#!/usr/bin/env python3
"""Manifiesto firmado y referencias inmutables de un candidato M21.

Un candidato de release debe referenciar sin ambigüedad los snapshots
definitivos de TODAS las fuentes (termux-main y las fuentes opt-in con
``sync=true``), no solo los snapshots de termux-main. Los assets de
``repo-pilots`` tienen nombres mutables (``catalog-<src>-<arch>.tsv``), por lo
que este script:

  1. descarga/lee los metadatos publicados y verifica firmas Ed25519;
  2. comprueba la identidad determinista de snapshot por fuente/arquitectura
     (``repo-sources.py snapshot_id``) y la coherencia inventario/checkpoint;
  3. copia catálogo, inventario, checkpoint-state, flake e índice de narinfos
     a nombres inmutables ``source-<src>-<arch>-<sid>-...`` (las firmas
     existentes se copian byte a byte y se conservan);
  4. genera ``candidate-<tag>.json`` con hashes, tamaños y URLs inmutables de
     todas las fuentes y arquitecturas, y un pin ``pin-termux-nix-<tag>.json``
     para los snapshots de main y el agregador vigente;
  5. firma manifiesto y pin con la clave de metadatos si se pasa ``--key-file``;
  6. ``verify`` valida el manifiesto (firma, cobertura de fuentes, URLs por
     snapshot, hashes y coherencia con ``sources/repos.json``) fail-closed.

Uso:
  candidate-manifest.py build --tag v0.3.0-m21-rc2 --rp-dir DIR --cs-dir DIR \\
      --out-dir OUT [--key-file KEY.pem] [--created ISO] [--expires YYYY-MM-DD]
  candidate-manifest.py verify --manifest FILE [--sig FILE] [--pubkey FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import remote_flake_lib as rfl  # noqa: E402

DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
DEFAULT_PUBKEY = ROOT / "keys" / "catalog-metadata.pub.pem"
DEFAULT_REPO = "Leonisaurov/termux-nix"
ARCHES = ("x86_64", "aarch64")
COMMIT40_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SRI_RE = re.compile(r"^sha256-[A-Za-z0-9+/=]+$")


class ManifestError(Exception):
    pass


def _load_repo_sources():
    spec = importlib.util.spec_from_file_location(
        "repo_sources", SCRIPTS / "repo-sources.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_signature(path: Path, sig: Path, pubkey: Path) -> None:
    if not path.is_file() or not sig.is_file():
        raise ManifestError(f"falta fichero o firma: {path.name}")
    r = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
         "-rawin", "-in", str(path), "-sigfile", str(sig)],
        capture_output=True, text=True)
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
        raise ManifestError(f"firma inválida para {path.name}: {detail[0]}")


def sign_file(key: Path, path: Path) -> Path:
    script = SCRIPTS / "sign-metadata.sh"
    r = subprocess.run(["bash", str(script), str(key), str(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise ManifestError(
            f"firmado de {path.name} falló: {r.stderr.strip()[-300:]}")
    return Path(str(path) + ".sig")


def release_url(repo: str, tag: str, asset: str) -> str:
    return f"https://github.com/{repo}/releases/download/{tag}/{asset}"


def _safe_asset_name(name: str) -> None:
    if not name or "/" in name or name in (".", "..") or "\\" in name:
        raise ManifestError(f"nombre de asset inválido: {name!r}")


def sync_sources(config: Path):
    rs = _load_repo_sources()
    try:
        doc = rs.load_config(config, check_keys=False)
    except rs.SourceError as exc:
        raise ManifestError(f"config de fuentes inválida: {exc}") from exc
    return rs, doc, {
        sid: src for sid, src in sorted(doc["sources"].items())
        if src.get("sync") and src.get("format") == "debian"
    }


def expected_snapshot(rs, src: dict, sid: str, arch: str,
                      index_sha256: str) -> str:
    meta = {
        "source": sid,
        "arch": arch,
        "format": src["format"],
        "distribution": src.get("distribution", ""),
        "component": src.get("component", src.get("db_name", "")),
        "index_sha256": index_sha256,
        "key_fingerprint": src.get("key_fingerprint", ""),
        "abi": src.get("abi", ""),
    }
    return rs.snapshot_id(meta)


def _strict_json_loads(text: str, what: str):
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ValueError(f"clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise ValueError(f"constante JSON no permitida: {value}")

    return json.loads(text, object_pairs_hook=no_dups,
                      parse_constant=no_const)


def _load_json(path: Path, what: str) -> dict:
    try:
        doc = _strict_json_loads(
            path.read_text(encoding="utf-8"), what)
    except Exception as exc:
        raise ManifestError(f"{what} ilegible ({path.name}): {exc}") from exc
    if not isinstance(doc, dict):
        raise ManifestError(f"{what} no es un objeto JSON")
    return doc


def _rows(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines()
               if line.strip())


def build_main_entry(snap_idx: dict, latest_input: dict, arch: str,
                     cs_dir: Path, repo: str) -> dict:
    sid = latest_input.get("snapshot")
    if not isinstance(sid, str) or not HEX64_RE.match(sid):
        raise ManifestError(f"main/{arch}: snapshot inválido en agregador")
    entry = None
    for item in snap_idx.get("snapshots", []):
        if isinstance(item, dict) and item.get("snapshot") == sid:
            entry = item
            break
    if entry is None:
        raise ManifestError(
            f"main/{arch}: snapshot {sid} del agregador ausente del índice")
    assets = entry.get("assets") or {}
    components = entry.get("components") or {}
    flake = latest_input.get("flake") or {}
    for key in ("sha256", "narHash", "url"):
        if not isinstance(flake.get(key), str) or not flake[key]:
            raise ManifestError(f"main/{arch}: flake del agregador sin {key}")
    comp_flake = components.get("termux-flake.tar.gz")
    if isinstance(comp_flake, dict):
        if comp_flake.get("sha256") != flake.get("sha256"):
            raise ManifestError(
                f"main/{arch}: sha256 del flake no coincide con snapshot")
        if comp_flake.get("size") not in (None, flake.get("size")):
            raise ManifestError(
                f"main/{arch}: tamaño del flake no coincide con snapshot")
    if sid not in flake.get("url", ""):
        raise ManifestError(
            f"main/{arch}: URL del flake no direccionada por snapshot")
    release = entry.get("release") or "catalog-snapshots"
    if not isinstance(release, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", release):
        raise ManifestError(f"main/{arch}: release de snapshot inválido: {release!r}")
    arts = {}
    for comp, meta in sorted(components.items()):
        asset = assets.get(comp)
        if not isinstance(asset, str):
            raise ManifestError(f"main/{arch}: componente {comp} sin asset")
        sha = meta.get("sha256") if isinstance(meta, dict) else None
        if not isinstance(sha, str) or not HEX64_RE.match(sha):
            raise ManifestError(
                f"main/{arch}: componente {comp} con sha256 inválido")
        arts[comp] = {
            "asset": asset,
            "url": release_url(repo, release, asset),
            "sha256": sha,
            "size": meta.get("size"),
        }
    return {
        "source": "termux-main",
        "arch": arch,
        "snapshot": sid,
        "generated": entry.get("generated", ""),
        "release": release,
        "flake": dict(flake),
        "artifacts": arts,
    }


def build_source_entry(rs, src: dict, sid: str, arch: str,
                       rp_dir: Path, out_immutable: Path,
                       repo: str, pubkey: Path,
                       release_tag: str = "catalog-snapshots") -> dict:
    short = sid.removeprefix("termux-")
    names = {
        "catalog": f"catalog-{sid}-{arch}.tsv",
        "inventory": f"inventory-{sid}-{arch}.json",
        "checkpoint_state": f"checkpoint-state-{sid}-{arch}.json",
        "flake": f"termux-{short}-{arch}-flake.tar.gz",
        "narinfo_index": f"narinfo-index-{sid}-{arch}.tar.gz",
    }
    for role in ("catalog", "inventory", "checkpoint_state", "flake"):
        srgb = rp_dir / f"{names[role]}.sig"
        if not (rp_dir / names[role]).is_file() or not srgb.is_file():
            raise ManifestError(
                f"{sid}/{arch}: faltan {names[role]} o su firma en {rp_dir}")
    if not (rp_dir / names["narinfo_index"]).is_file():
        raise ManifestError(
            f"{sid}/{arch}: falta {names['narinfo_index']} en {rp_dir}")

    ck = _load_json(rp_dir / names["checkpoint_state"],
                    f"checkpoint-state {sid}/{arch}")
    if ck.get("source") != sid or ck.get("arch") != arch:
        raise ManifestError(
            f"{sid}/{arch}: checkpoint-state de otra fuente/arquitectura")
    # `format` del checkpoint-state es la versión del convertidor (p. ej. 3),
    # no el formato de fuente; el ABI sí debe coincidir con la config.
    if ck.get("abi") != src["abi"]:
        raise ManifestError(f"{sid}/{arch}: checkpoint-state ABI no coincide")
    idx_sha = ck.get("index_sha256")
    if not isinstance(idx_sha, str) or not HEX64_RE.match(idx_sha):
        raise ManifestError(f"{sid}/{arch}: index_sha256 inválido en checkpoint")
    snap = ck.get("snapshot")
    if not isinstance(snap, str) or not HEX64_RE.match(snap):
        raise ManifestError(f"{sid}/{arch}: snapshot inválido en checkpoint")
    calc = expected_snapshot(rs, src, sid, arch, idx_sha)
    if calc != snap:
        raise ManifestError(
            f"{sid}/{arch}: snapshot no determinista ({snap} != {calc})")
    inv = _load_json(rp_dir / names["inventory"], f"inventario {sid}/{arch}")
    if inv.get("arch") != arch:
        raise ManifestError(f"{sid}/{arch}: inventario de otra arquitectura")
    count = inv.get("count")
    paths = inv.get("paths")
    if not isinstance(count, int) or count < 0:
        raise ManifestError(f"{sid}/{arch}: count inválido en inventario")
    if not isinstance(paths, dict) or len(paths) != count:
        raise ManifestError(
            f"{sid}/{arch}: count del inventario no coincide con paths")
    if not isinstance(inv.get("index_sha256"), str) or not HEX64_RE.match(
            inv["index_sha256"]):
        raise ManifestError(f"{sid}/{arch}: index_sha256 inválido en inventario")
    rows = _rows(rp_dir / names["catalog"])
    if not src.get("architectures") or arch not in src["architectures"]:
        raise ManifestError(f"{sid}: arquitectura {arch} no declarada")

    # Verificar firmas de los artefactos publicados antes de copiarlos.
    for role in ("catalog", "inventory", "checkpoint_state", "flake"):
        verify_signature(rp_dir / names[role], rp_dir / f"{names[role]}.sig",
                         pubkey)

    out_immutable.mkdir(parents=True, exist_ok=True)
    # El conjunto de copias inmutables de este snapshot ya fue publicado en
    # catalog-snapshots (Release con tope de 1000 assets): conservamos la
    # revisión basada en catalog.tsv para reutilizar esos assets existentes
    # byte a byte y no agotar el tope del Release; verify_manifest exige que
    # todos los roles compartan la misma revisión. Un endurecimiento futuro
    # de content_rev sobre todos los payloads requiere un Release de metadatos
    # nuevo (B13/B14), no reescribir assets ya publicados.
    content_rev = sha256_file(rp_dir / names["catalog"])[:12]
    prefix = f"source-{sid}-{arch}-{snap}-{content_rev}"
    immutable = {
        "catalog": (prefix + "-catalog.tsv", "catalog"),
        "inventory": (prefix + "-inventory.json", "inventory"),
        "checkpoint_state": (prefix + "-checkpoint-state.json",
                             "checkpoint_state"),
        "flake": (prefix + "-flake.tar.gz", "flake"),
        "narinfo_index": (prefix + "-narinfo-index.tar.gz",
                          "narinfo_index"),
    }
    entries: dict[str, dict] = {}
    for role, (asset, src_key) in immutable.items():
        _safe_asset_name(asset)
        src_path = rp_dir / names[src_key]
        dst = out_immutable / asset
        shutil.copyfile(src_path, dst)
        if sha256_file(dst) != sha256_file(src_path):
            raise ManifestError(f"{sid}/{arch}: copia corrupta de {asset}")
        info = {
            "asset": asset,
            "url": release_url(repo, release_tag, asset),
            "sha256": sha256_file(dst),
            "size": dst.stat().st_size,
        }
        if role != "narinfo_index":
            sig_src = rp_dir / f"{names[src_key]}.sig"
            sig_asset = asset + ".sig"
            _safe_asset_name(sig_asset)
            shutil.copyfile(sig_src, out_immutable / sig_asset)
            verify_signature(dst, out_immutable / sig_asset, pubkey)
            info["sig_asset"] = sig_asset
            info["sig_url"] = release_url(repo, release_tag, sig_asset)
        if role == "catalog":
            info["rows"] = rows
        elif role == "inventory":
            info["count"] = count
            info["index_sha256"] = inv["index_sha256"]
        entries[role] = info

    return {
        "source": sid,
        "arch": arch,
        "snapshot": snap,
        "format": src["format"],
        "abi": src["abi"],
        "distribution": src.get("distribution", ""),
        "component": src.get("component", src.get("db_name", "")),
        "index_sha256": idx_sha,
        "upstream_index_sha256": ck.get("upstream_index_sha256", ""),
        "manifest_sha256": ck.get("manifest_sha256", ""),
        "sync_complete": ck.get("sync_complete"),
        "rows": rows,
        "count": count,
        "artifacts": entries,
    }


def cmd_build(args: argparse.Namespace) -> int:
    tag = args.tag
    if not tag or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" for c in tag):
        raise ManifestError(f"tag inválido: {tag!r}")
    irt = args.immutable_release_tag
    if not isinstance(irt, str) or not irt or any(
            c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" for c in irt):
        raise ManifestError(f"immutable_release_tag inválido: {irt!r}")
    repo = args.repo
    rp_dir = args.rp_dir
    cs_dir = args.cs_dir
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    imm_dir = out_dir / "immutable"
    if imm_dir.exists():
        shutil.rmtree(imm_dir)
    imm_dir.mkdir(parents=True)
    pubkey = args.pubkey

    latest_path = cs_dir / "termux-multiarch-latest.json"
    latest_sig = cs_dir / "termux-multiarch-latest.json.sig"
    verify_signature(latest_path, latest_sig, pubkey)
    latest = _load_json(latest_path, "agregador termux-multiarch-latest")
    if not isinstance(latest.get("inputs"), dict):
        raise ManifestError("agregador sin inputs")
    for arch in ARCHES:
        if not isinstance(latest["inputs"].get(arch), dict):
            raise ManifestError(f"agregador sin input {arch}")

    source_commit = getattr(args, "source_commit", None)
    if not isinstance(source_commit, str) or not COMMIT40_RE.match(source_commit):
        raise ManifestError(
            "source_commit obligatorio y SHA completo de 40 hex (CI-012)")

    created = args.created or datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    try:
        created_dt = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except ValueError as exc:
        raise ManifestError(f"created inválido: {created!r}") from exc
    expires = args.expires or (created_dt + timedelta(days=365)).strftime(
        "%Y-%m-%d")

    rs, _doc, sync_srcs = sync_sources(args.config)
    if "termux-main" not in sync_srcs:
        raise ManifestError("sources/repos.json sin termux-main sync=true")

    sources: dict[str, dict[str, dict]] = {}
    # termux-main: snapshots existentes en catalog-snapshots (inmutables por sid).
    main_entry: dict[str, dict] = {}
    for arch in ARCHES:
        snap_idx_path = cs_dir / f"snapshots-{arch}.json"
        snap_idx = _load_json(snap_idx_path, f"snapshots-{arch}.json")
        main_entry[arch] = build_main_entry(
            snap_idx, latest["inputs"][arch], arch, cs_dir, repo)
    sources["termux-main"] = main_entry

    for sid, src in sorted(sync_srcs.items()):
        if sid == "termux-main":
            continue
        per_arch = {}
        for arch in ARCHES:
            if arch not in src.get("architectures", []):
                continue
            per_arch[arch] = build_source_entry(
                rs, src, sid, arch, rp_dir, imm_dir, repo, pubkey,
                release_tag=args.immutable_release_tag)
        if not per_arch:
            raise ManifestError(f"{sid}: sin arquitecturas publicadas")
        sources[sid] = per_arch

    manifest = {
        "schema": 2,
        "kind": "termux-nix-release-candidate",
        "tag": tag,
        "release_tag": tag,
        "source_commit": source_commit,
        "created": created,
        "expires": expires,
        "not_stable": True,
        "stable_release": args.stable_release,
        "aggregator": {
            "id": latest.get("id"),
            "sha256": (latest.get("tarball") or {}).get("sha256"),
            "size": (latest.get("tarball") or {}).get("size"),
            "narHash": (latest.get("tarball") or {}).get("narHash"),
            "url": (latest.get("tarball") or {}).get("url"),
        },
        "source_count": len(sources),
        "sources": sources,
        "notes": (
            "Candidato M21 no estable. Cada fuente/arquitectura referencia un "
            "snapshot determinista y copias inmutables en catalog-snapshots "
            "firmadas por la clave de metadatos; las fuentes opt-in conservan "
            "su firma Ed25519 original."),
    }
    manifest_path = out_dir / f"candidate-{tag}.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    if args.key_file:
        sign_file(args.key_file, manifest_path)

    # Pin solo en el Release (nunca en pins/ mientras el candidato no sea estable):
    # site-data.py toma el pin más reciente de pins/*.json como release visible.
    pin_doc = rfl.make_pin(
        name=f"termux-nix-{tag}",
        states={a: latest["inputs"][a] for a in ARCHES},
        description=(
            f"Candidato M21 {tag} (NO estable): snaps main "
            f"x86_64={main_entry['x86_64']['snapshot'][:8]} "
            f"aarch64={main_entry['aarch64']['snapshot'][:8]}; "
            f"{len(sources)} fuentes en candidate-{tag}.json; "
            f"estable sigue {args.stable_release}"),
        created=created,
        expires=expires,
        aggregator=latest)
    pin_path = out_dir / f"pin-termux-nix-{tag}.json"
    pin_path.write_text(rfl.json_out(pin_doc), encoding="utf-8")
    if args.key_file:
        sign_file(args.key_file, pin_path)

    # Validación interna fail-closed del manifiesto recién generado.
    verify_manifest(manifest, args.config, repo, pubkey=None)
    print(json.dumps({
        "candidate": str(manifest_path),
        "pin": str(pin_path),
        "sources": len(sources),
        "immutable_assets": len(list(imm_dir.iterdir())),
        "main": {a: main_entry[a]["snapshot"] for a in ARCHES},
    }, sort_keys=True))
    return 0


def verify_manifest(doc: dict, config: Path, repo: str,
                    pubkey: Path | None = None,
                    manifest_path: Path | None = None,
                    sig_path: Path | None = None) -> None:
    if pubkey is not None and manifest_path is not None and sig_path is not None:
        verify_signature(manifest_path, sig_path, pubkey)
    if not isinstance(doc, dict) or type(doc.get("schema")) is not int \
            or doc.get("schema") not in (1, 2):
        raise ManifestError("manifiesto con schema no soportado")
    if doc.get("schema") == 2:
        # CI-012: manifiestos nuevos ligan el commit fuente completo.
        sc = doc.get("source_commit")
        if not isinstance(sc, str) or not COMMIT40_RE.match(sc):
            raise ManifestError(
                "manifiesto schema 2 sin source_commit SHA completo de 40 hex")
        st = doc.get("release_tag")
        if not isinstance(st, str) or st != doc.get("tag"):
            raise ManifestError(
                "manifiesto schema 2 sin release_tag ligado al tag")
    if doc.get("kind") != "termux-nix-release-candidate":
        raise ManifestError("kind de manifiesto inesperado")
    if doc.get("not_stable") is not True:
        raise ManifestError("un candidato debe declarar not_stable=true")
    for key in ("tag", "created", "stable_release"):
        if not isinstance(doc.get(key), str) or not doc[key]:
            raise ManifestError(f"manifiesto sin {key}")
    agg = doc.get("aggregator")
    if not isinstance(agg, dict):
        raise ManifestError("manifiesto sin aggregator")
    rfl.validate_aggregator_ref(agg)
    sources = doc.get("sources")
    if not isinstance(sources, dict):
        raise ManifestError("manifiesto sin sources")
    rs, _cfg, sync_srcs = sync_sources(config)
    expected = set(sync_srcs)
    got = set(sources)
    if got != expected:
        raise ManifestError(
            f"cobertura de fuentes incompleta: faltan {sorted(expected - got)}, "
            f"sobran {sorted(got - expected)}")
    if doc.get("source_count") != len(sources):
        raise ManifestError("source_count no coincide con sources")
    for sid, src in sorted(sync_srcs.items()):
        per_arch = sources.get(sid)
        if not isinstance(per_arch, dict):
            raise ManifestError(f"{sid}: entrada no es objeto")
        for arch in src.get("architectures", []):
            entry = per_arch.get(arch)
            if not isinstance(entry, dict):
                raise ManifestError(f"{sid}/{arch}: falta entrada")
            snap = entry.get("snapshot")
            if not isinstance(snap, str) or not HEX64_RE.match(snap):
                raise ManifestError(f"{sid}/{arch}: snapshot inválido")
            if sid == "termux-main":
                flake = entry.get("flake")
                if not isinstance(flake, dict) or not isinstance(
                        flake.get("url"), str) or snap not in flake["url"]:
                    raise ManifestError(
                        f"main/{arch}: flake sin URL direccionada por snapshot")
                if not isinstance(flake.get("narHash"), str) or not SRI_RE.match(
                        flake["narHash"]):
                    raise ManifestError(f"main/{arch}: narHash inválido")
                if not isinstance(flake.get("sha256"), str) or not HEX64_RE.match(
                        flake["sha256"]):
                    raise ManifestError(f"main/{arch}: sha256 inválido")
                release = entry.get("release") or "catalog-snapshots"
                if not isinstance(release, str) or not re.fullmatch(
                        r"[A-Za-z0-9._-]+", release):
                    raise ManifestError(f"main/{arch}: release inválido")
                arts = entry.get("artifacts")
                if not isinstance(arts, dict) or not arts:
                    raise ManifestError(f"main/{arch}: faltan artefactos")
                for comp, info in arts.items():
                    if not isinstance(info, dict):
                        raise ManifestError(
                            f"main/{arch}: artefacto {comp} inválido")
                    if not isinstance(info.get("url"), str) or not info[
                            "url"].startswith(
                            f"https://github.com/{repo}/releases/download/"
                            f"{release}/"):
                        raise ManifestError(
                            f"main/{arch}: URL no inmutable en {comp}")
                    if not isinstance(info.get("sha256"), str) or not HEX64_RE.match(
                            info["sha256"]):
                        raise ManifestError(
                            f"main/{arch}: sha256 inválido en {comp}")
                continue
            idx_sha = entry.get("index_sha256")
            if not isinstance(idx_sha, str) or not HEX64_RE.match(idx_sha):
                raise ManifestError(f"{sid}/{arch}: index_sha256 inválido")
            calc = expected_snapshot(rs, src, sid, arch, idx_sha)
            if calc != snap:
                raise ManifestError(
                    f"{sid}/{arch}: snapshot no determinista en manifiesto")
            arts = entry.get("artifacts")
            if not isinstance(arts, dict):
                raise ManifestError(f"{sid}/{arch}: faltan artefactos")
            expected_suffixes = {
                "catalog": "catalog.tsv",
                "inventory": "inventory.json",
                "checkpoint_state": "checkpoint-state.json",
                "flake": "flake.tar.gz",
                "narinfo_index": "narinfo-index.tar.gz",
            }
            source_revs = set()
            legacy_prefix = (f"source-{sid}-{arch}-{snap}-")
            for role, suffix in expected_suffixes.items():
                info = arts.get(role)
                if not isinstance(info, dict):
                    raise ManifestError(f"{sid}/{arch}: falta artefacto {role}")
                asset = info.get("asset")
                if not isinstance(asset, str) or not re.fullmatch(
                        rf"source-{re.escape(sid)}-{re.escape(arch)}-"
                        rf"{re.escape(snap)}-(?:[0-9a-f]{{12}}-)?"
                        rf"{re.escape(suffix)}", asset):
                    raise ManifestError(
                        f"{sid}/{arch}: asset de {role} no es inmutable")
                tail = "-" + suffix
                mid = asset[len(legacy_prefix):-len(tail)]
                if mid and re.fullmatch(r"[0-9a-f]{12}", mid):
                    source_revs.add(mid)
                else:
                    source_revs.add("legacy:" + role)
                url = info.get("url")
                expected_prefix = (
                    f"https://github.com/{repo}/releases/download/")
                if not isinstance(url, str) or not url.startswith(expected_prefix) \
                        or not url.endswith("/" + asset):
                    raise ManifestError(
                        f"{sid}/{arch}: URL de {role} no direccionada por snapshot")
                rel_part = url[len(expected_prefix):]
                tag_part = rel_part.split("/", 1)[0] if "/" in rel_part else ""
                if not tag_part or not re.fullmatch(r"[A-Za-z0-9._-]+", tag_part):
                    raise ManifestError(
                        f"{sid}/{arch}: release inválido en URL de {role}")
                if not isinstance(info.get("sha256"), str) or not HEX64_RE.match(
                        info["sha256"]):
                    raise ManifestError(
                        f"{sid}/{arch}: sha256 inválido en {role}")
                if not isinstance(info.get("size"), int) or info["size"] < 0:
                    raise ManifestError(
                        f"{sid}/{arch}: tamaño inválido en {role}")
                if role != "narinfo_index":
                    sig_asset = asset + ".sig"
                    if info.get("sig_asset") != sig_asset:
                        raise ManifestError(
                            f"{sid}/{arch}: falta firma de {role}")
                    sig_url = info.get("sig_url")
                    if not isinstance(sig_url, str) or sig_url != release_url(
                            repo, tag_part, sig_asset):
                        raise ManifestError(
                            f"{sid}/{arch}: URL de firma inválida en {role}")
            if len(source_revs) > 1:
                raise ManifestError(
                    f"{sid}/{arch}: content_rev inconsistente entre roles")


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        doc = _strict_json_loads(
            args.manifest.read_text(encoding="utf-8"), "manifiesto")
    except Exception as exc:
        raise ManifestError(f"manifiesto ilegible: {exc}") from exc
    sig = args.sig or Path(str(args.manifest) + ".sig")
    verify_manifest(doc, args.config, args.repo, pubkey=args.pubkey,
                    manifest_path=args.manifest, sig_path=sig)
    if args.pin is not None:
        pins = rfl.load_pins([args.pin])
        if not pins:
            raise ManifestError("pin ausente")
        pin = pins[0][1]
        for arch in ARCHES:
            pin_sid = ((pin.get("snapshots") or {}).get(arch) or {}).get(
                "snapshot")
            man_sid = ((doc.get("sources") or {}).get("termux-main") or {}).get(
                arch, {}).get("snapshot")
            if pin_sid != man_sid:
                raise ManifestError(
                    f"pin {arch}={pin_sid} != manifiesto main={man_sid}")
        if pin.get("aggregator", {}).get("id") != doc["aggregator"].get("id"):
            raise ManifestError("agregador del pin no coincide con manifiesto")
    print(json.dumps({
        "ok": True,
        "tag": doc["tag"],
        "sources": len(doc["sources"]),
        "main": {a: doc["sources"]["termux-main"][a]["snapshot"]
                 for a in ARCHES},
    }, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--tag", required=True)
    b.add_argument("--source-commit", required=True,
                   help="Commit fuente completo (40 hex) ligado al candidato")
    b.add_argument("--rp-dir", required=True, type=Path)
    b.add_argument("--cs-dir", required=True, type=Path)
    b.add_argument("--out-dir", required=True, type=Path)
    b.add_argument("--repo", default=DEFAULT_REPO)
    b.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    b.add_argument("--pubkey", type=Path, default=DEFAULT_PUBKEY)
    b.add_argument("--key-file", type=Path, default=None)
    b.add_argument("--immutable-release-tag", default="catalog-snapshots")
    b.add_argument("--stable-release", default="v0.2.2-m20")
    b.add_argument("--created", default=None)
    b.add_argument("--expires", default=None)
    b.set_defaults(func=cmd_build)
    v = sub.add_parser("verify")
    v.add_argument("--manifest", required=True, type=Path)
    v.add_argument("--sig", type=Path, default=None,
                   help="firma del manifiesto (vacío: <manifest>.sig)")
    v.add_argument("--pin", type=Path, default=None)
    v.add_argument("--repo", default=DEFAULT_REPO)
    v.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    v.add_argument("--pubkey", type=Path, default=DEFAULT_PUBKEY)
    v.set_defaults(func=cmd_verify)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except ManifestError as exc:
        print(f"candidate-manifest: FAIL {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
