#!/usr/bin/env python3
"""Lookup fail-closed de un Release de GitHub (CI-006).

Solo un HTTP 404 explícito y confirmado significa "ausente". Cualquier
error de autenticación, red, rate limit o respuesta ambigua se clasifica como
error y nunca autoriza crear/sobrescribir un release. Emite el JSON que
consume ``release-policy.py lookup-state``.

Uso: gh-release-state.py --repo OWNER/REPO --tag TAG [--gh-bin gh]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys


def lookup(repo: str, tag: str, gh_bin: str = "gh") -> dict:
    proc = subprocess.run(
        [gh_bin, "api", f"repos/{repo}/releases/tags/{tag}"],
        capture_output=True, text=True)
    if proc.returncode == 0:
        try:
            rel = json.loads(proc.stdout)
        except Exception as exc:
            return {"ok": False, "status": None,
                    "error": f"respuesta JSON ilegible: {exc}",
                    "confirmedAbsent": False}
        if not isinstance(rel, dict) or rel.get("tag_name") != tag:
            return {"ok": False, "status": 200,
                    "error": "respuesta de release ambigua o de otro tag",
                    "confirmedAbsent": False}
        return {"ok": True, "status": 200, "release": rel}
    err = (proc.stderr or "") + (proc.stdout or "")
    # Solo 404 + mensaje exacto de ausencia confirma que no existe.
    is_404 = "HTTP 404" in err and "Not Found" in err
    if is_404:
        return {"ok": False, "status": 404, "confirmedAbsent": True,
                "error": err.strip()[-300:]}
    return {"ok": False, "status": None, "confirmedAbsent": False,
            "error": err.strip()[-500:] or f"gh rc={proc.returncode}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--gh-bin", default="gh")
    args = ap.parse_args(argv)
    result = lookup(args.repo, args.tag, args.gh_bin)
    try:
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().with_name("release-policy.py")
        spec = importlib.util.spec_from_file_location("release_policy_lk", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        state = mod.classify_release_lookup(result)
    except Exception as exc:
        state = {"state": "error", "detail": str(exc)}
    print(json.dumps(state, sort_keys=True))
    if state["state"] == "error":
        print(f"gh-release-state: lookup falló cerrado: {state.get('detail')}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
