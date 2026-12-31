#!/usr/bin/env python3
"""Genera/actualiza el flake agregador remoto multiarch de termux-nix.

Subcomandos:
  nar-hash PATH [--json]
      Calcula el narHash SRI (sha256-...) de un directorio o tar.gz, con la
      misma serialización NAR que Nix (`nix hash path`/`flake.lock`).
  state --arch A --snapshot-json FILE --flake-tar FILE --out FILE
        [--repo OWNER/REPO] [--flake-url-template TMPL]
      Construye el estado inmutable de una arquitectura (sid, sha256, tamaño,
      narHash y URL direccionada por snapshot) a partir del snapshot firmado.
  generate --x86-state FILE --aarch-state FILE --out-dir DIR
      Genera flake.nix + flake.lock (version 7, narHash por input) + metadata
      remote-flake.json. Los inputs apuntan a URLs inmutables por sid.
  update --dir DIR --arch A --state FILE [--flake-url-template TMPL]
      Actualiza SOLO la arquitectura indicada conservando la otra (flakes
      incrementales por arquitectura).
  pin --name NAME --out FILE [--x86-state FILE] [--aarch-state FILE]
      [--aggregator-file FILE] [--description TEXTO] [--created ISO]
      [--expires YYYY-MM-DD]
      Escribe un manifiesto de pin (pins/<nombre>.json) que protege esos
      snapshots y, opcionalmente, un tarball agregador inmutable (id, sha256,
      narHash y URL). Con --aggregator-file (termux-multiarch-latest.json) los
      snapshots de sus inputs se derivan si no se pasan estados.
  validate --dir DIR
      Valida un agregador extraído (flake.nix/flake.lock/remote-flake.json):
      id determinista, URLs inmutables y narHash de cada input coherente.
  latest --dir DIR --tar FILE --repo OWNER/REPO --out FILE
      Escribe termux-multiarch-latest.json (id, URL inmutable, sha256/size/
      narHash del tarball y estados por arquitectura) para publicación/Pages.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import remote_flake_lib as rfl  # noqa: E402


def cmd_nar_hash(args: argparse.Namespace) -> int:
    path = args.path
    if path.is_dir():
        nar = rfl.nar_hash_tree(path)
    elif path.is_file() and (path.name.endswith((".tar.gz", ".tgz", ".tar"))
                             or args.tar):
        nar = rfl.nar_hash_tar(path)
    else:
        rfl._die(f"ruta no soportada para nar-hash: {path}")
    if args.json:
        print(json.dumps({"path": str(path), "narHash": nar}, sort_keys=True))
    else:
        print(nar)
    return 0


def cmd_state(args: argparse.Namespace) -> int:
    state = rfl.make_state(args.arch, args.snapshot_json, args.flake_tar,
                           args.repo, args.flake_url_template)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rfl.json_out(state), encoding="utf-8")
    print(json.dumps({"arch": state["arch"], "snapshot": state["snapshot"],
                      "narHash": state["flake"]["narHash"],
                      "url": state["flake"]["url"]}, sort_keys=True))
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    x86 = json.loads(args.x86_state.read_text(encoding="utf-8"))
    arm = json.loads(args.aarch_state.read_text(encoding="utf-8"))
    meta = rfl.write_aggregator(args.out_dir, {"x86_64": x86, "aarch64": arm})
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    state = json.loads(args.state.read_text(encoding="utf-8"))
    meta = rfl.update_aggregator(args.dir, args.arch, state,
                                 template=args.flake_url_template,
                                 repo=args.repo)
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


def cmd_pin(args: argparse.Namespace) -> int:
    states = {}
    if args.x86_state:
        states["x86_64"] = json.loads(args.x86_state.read_text(encoding="utf-8"))
    if args.aarch_state:
        states["aarch64"] = json.loads(
            args.aarch_state.read_text(encoding="utf-8"))
    aggregator = None
    if args.aggregator_file:
        raw = json.loads(args.aggregator_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            rfl._die("documento de agregador inválido")
        agg_inputs = raw.get("inputs") if isinstance(raw.get("inputs"), dict) else None
        tarball = raw.get("tarball") if isinstance(raw.get("tarball"), dict) else {}
        if raw.get("id") and tarball:
            aggregator = {
                "id": raw["id"],
                "sha256": tarball.get("sha256"),
                "size": tarball.get("size"),
                "narHash": tarball.get("narHash"),
                "url": tarball.get("url"),
            }
        elif raw.get("id") and raw.get("lock_version") is not None:
            # remote-flake.json sin tarball: el pin de agregador necesita la
            # URL/sha del latest; se rechaza para no fijar referencias a medias.
            rfl._die("--aggregator-file requiere termux-multiarch-latest.json "
                     "(con tarball sha256/url/narHash)")
        else:
            rfl._die("--aggregator-file sin id/tarball de agregador")
        if agg_inputs is not None and not states:
            states = {a: agg_inputs[a] for a in rfl.SUPPORTED_ARCHES
                      if isinstance(agg_inputs.get(a), dict)}
    doc = rfl.make_pin(args.name, states, description=args.description or "",
                       created=args.created, expires=args.expires,
                       aggregator=aggregator)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rfl.json_out(doc), encoding="utf-8")
    out = {"pin": doc["pin"],
           "snapshots": {a: s["snapshot"]
                         for a, s in doc["snapshots"].items()}}
    if doc.get("aggregator"):
        out["aggregator"] = doc["aggregator"]["id"]
    print(json.dumps(out, sort_keys=True))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    result = rfl.validate_aggregator_dir(args.dir)
    print(json.dumps(result, sort_keys=True))
    return 0


def cmd_latest(args: argparse.Namespace) -> int:
    meta = json.loads((Path(args.dir) / "remote-flake.json").read_text(
        encoding="utf-8"))
    aid = meta["id"]
    tar_path = Path(args.tar)
    tar_bytes = tar_path.read_bytes()
    sha = hashlib.sha256(tar_bytes).hexdigest()
    nar = rfl.nar_hash_tar(tar_path)
    url_tmpl = (args.aggregator_url_template
                or rfl.DEFAULT_AGGREGATOR_URL_TEMPLATE)
    if "{id}" not in url_tmpl:
        rfl._die("la plantilla del agregador debe contener {id}")
    agg_url = url_tmpl.format(repo=args.repo, id=aid, tar=tar_path.name)
    latest = {
        "schema": 1,
        "name": rfl.AGGREGATOR_NAME,
        "id": aid,
        "generated": args.generated or "",
        "tarball": {
            "url": agg_url,
            "name": f"{rfl.AGGREGATOR_NAME}-{aid}.tar.gz",
            "sha256": sha,
            "size": len(tar_bytes),
            "narHash": nar,
        },
        "inputs": meta["inputs"],
        "lock_version": meta.get("lock_version", 7),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rfl.json_out(latest), encoding="utf-8")
    print(json.dumps({"id": aid, "url": agg_url, "narHash": nar,
                      "sha256": sha}, sort_keys=True))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("nar-hash")
    p.add_argument("path", type=Path)
    p.add_argument("--tar", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_nar_hash)

    p = sub.add_parser("state")
    p.add_argument("--arch", required=True, choices=rfl.SUPPORTED_ARCHES)
    p.add_argument("--snapshot-json", required=True, type=Path)
    p.add_argument("--flake-tar", required=True, type=Path)
    p.add_argument("--repo", default="Leonisaurov/termux-nix")
    p.add_argument("--flake-url-template", default=None)
    p.add_argument("--out", required=True, type=Path)
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("generate")
    p.add_argument("--x86-state", required=True, type=Path)
    p.add_argument("--aarch-state", required=True, type=Path)
    p.add_argument("--out-dir", required=True, type=Path)
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("update")
    p.add_argument("--dir", required=True, type=Path)
    p.add_argument("--arch", required=True, choices=rfl.SUPPORTED_ARCHES)
    p.add_argument("--state", required=True, type=Path)
    p.add_argument("--flake-url-template", default=None)
    p.add_argument("--repo", default="Leonisaurov/termux-nix")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("pin")
    p.add_argument("--name", required=True)
    p.add_argument("--x86-state", type=Path, default=None)
    p.add_argument("--aarch-state", type=Path, default=None)
    p.add_argument("--aggregator-file", type=Path, default=None)
    p.add_argument("--description", default="")
    p.add_argument("--created", default=None)
    p.add_argument("--expires", default=None)
    p.add_argument("--out", required=True, type=Path)
    p.set_defaults(func=cmd_pin)

    p = sub.add_parser("validate")
    p.add_argument("--dir", required=True, type=Path)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("latest")
    p.add_argument("--dir", required=True, type=Path)
    p.add_argument("--tar", required=True, type=Path)
    p.add_argument("--repo", required=True)
    p.add_argument("--aggregator-url-template", default=None)
    p.add_argument("--generated", default=None)
    p.add_argument("--out", required=True, type=Path)
    p.set_defaults(func=cmd_latest)

    args = ap.parse_args()
    try:
        return args.func(args)
    except (rfl.FlakeError, OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"gen-remote-flake: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
