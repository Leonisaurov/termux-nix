#!/usr/bin/env python3
"""Pin de fuente para cualificación (release/candidato) sin confundir checkouts.

Un gate que instala un bootstrap publicado debe comparar el ``termuxpkgs``
empaquetado en su flake con la FUENTE de esa generación (el commit del tag
del release o el commit/candidate-info del candidato), no con el HEAD del
checkout que lanza el workflow. De lo contrario cualquier cambio posterior en
``nix/termuxpkgs`` se reporta como desajuste del snapshot publicado.

Subcomandos:
  source-hash --repo DIR --ref REF [--format hash|json]
      Resuelve REF a commit, extrae ``nix/termuxpkgs`` de ese commit con
      ``git archive`` y calcula el sha256 determinista (gen-flake.bundle_sha256).
  verify-candidate --candidate-info FILE [--sig FILE] [--pubkey FILE]
      [--fixture-dir DIR] [--flake-dir DIR] [--repo-root DIR]
      [--expected-source-commit SHA]
      Valida candidate-info firmado y su coherencia con fuente/flake/snapshot.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PinError(Exception):
    pass


def _load_module(name: str, path: Path):
    if not path.is_file():
        raise PinError(f"falta {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PinError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str, binary: bool = False):
    proc = subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=not binary)
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="replace") if binary else proc.stderr
        raise PinError(f"git {' '.join(args)} falló: {err.strip()[-500:]}")
    return proc.stdout


def source_provenance(repo: Path, ref: str) -> dict:
    repo = repo.resolve()
    if not repo.is_dir():
        raise PinError(f"repo inexistente: {repo}")
    commit = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    if not commit:
        raise PinError(f"no se pudo resolver {ref!r} a commit")
    with tempfile.TemporaryDirectory(prefix="qual-pin-") as tmp:
        tar_path = Path(tmp) / "src.tar"
        tar_path.write_bytes(_git(repo, "archive", commit, "nix/termuxpkgs",
                                  binary=True))
        out = Path(tmp) / "src"
        out.mkdir()
        with tarfile.open(tar_path, "r:") as tf:
            for member in tf.getmembers():
                p = Path(member.name)
                if p.is_absolute() or ".." in p.parts:
                    raise PinError(f"entrada insegura en git archive: {member.name!r}")
            try:
                tf.extractall(out, filter="data")
            except TypeError:
                tf.extractall(out)
        tp = out / "nix" / "termuxpkgs"
        if not tp.is_dir():
            raise PinError(f"el commit {commit} no contiene nix/termuxpkgs")
        gen = _load_module("gen_flake_qual_pin", ROOT / "scripts" / "gen-flake.py")
        digest = gen.bundle_sha256(tp)
    return {"ref": ref, "commit": commit, "termuxpkgs_sha256": digest}


def verify_candidate(args) -> dict:
    mod = _load_module("candidate_provenance_qual_pin",
                       ROOT / "scripts" / "candidate-provenance.py")
    return mod.verify_candidate(
        candidate_info=args.candidate_info, sig=args.sig,
        pubkey=args.pubkey, fixture_dir=args.fixture_dir,
        flake_dir=args.flake_dir, repo_root=args.repo_root,
        expected_commit=args.expected_source_commit)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sh = sub.add_parser("source-hash")
    sh.add_argument("--repo", required=True, type=Path)
    sh.add_argument("--ref", required=True)
    sh.add_argument("--format", choices=("hash", "json"), default="json")
    vc = sub.add_parser("verify-candidate")
    vc.add_argument("--candidate-info", required=True, type=Path)
    vc.add_argument("--sig", type=Path, default=None)
    vc.add_argument("--pubkey", type=Path, default=None)
    vc.add_argument("--fixture-dir", type=Path, default=None)
    vc.add_argument("--flake-dir", type=Path, default=None)
    vc.add_argument("--repo-root", type=Path, default=None)
    vc.add_argument("--expected-source-commit", default=None)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "source-hash":
            info = source_provenance(args.repo, args.ref)
            if args.format == "hash":
                print(info["termuxpkgs_sha256"])
            else:
                print(json.dumps(info, sort_keys=True))
            return 0
        doc = verify_candidate(args)
        print(f"qualification-pin: ok commit={doc['source']['commit']} "
              f"arch={doc['arch']} termuxpkgs={doc['flake']['termuxpkgs_sha256']}")
        return 0
    except Exception as exc:
        print(f"qualification-pin: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
