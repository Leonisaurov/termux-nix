#!/usr/bin/env python3
"""Prefetch paralelo y acotado de los .deb de un lote (optimización M21/perf).

El ``default.nix`` histórico evalúa ``builtins.fetchurl`` paquete a paquete
durante ``nix-instantiate``; con 40 paquetes grandes esto dominaba la fase de
instanciación (hasta 139 s en el run 50232435481). Este script pide a Nix 2.36
prefetchear los ``.deb`` del lote en paralelo con el nombre y hash fijados
(``nix store prefetch-file --name ... --hash-type sha256 --expected-hash ...``),
de modo que luego la evaluación de ``builtins.fetchurl`` encuentre el path
válido y evite la descarga secuencial. No altera recetas ni store paths.

Uso:
    scripts/prefetch-debs.py --packages-json packages.json --arch x86_64 \
        --batch-file batch.txt --jobs 4 [--metrics-out metrics.json]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PREFIX = "/data/data/com.termux/files/usr"
STORE_DIR = PREFIX + "/nix/store"


def load_gen_flake():
    import importlib.util
    script = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_failure_policy():
    import importlib.util
    script = Path(__file__).resolve().with_name("failure-policy.py")
    spec = importlib.util.spec_from_file_location("failure_policy", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def safe_version(version: str) -> str:
    return version.replace(":", "_").replace("~", "_")


def store_path_exists(store_dir: str, path: str) -> bool:
    return Path(store_dir).joinpath(Path(path).name).exists()


def prefetch_one(nix_bin: str, url: str, pkg_name: str, deb_name: str,
                 sha256: str, expected_path: str, store_dir: str,
                 timeout: float, retries: int = 1,
                 retry_delay: float = 0.0) -> dict:
    t0 = time.monotonic()
    reused = store_path_exists(store_dir, expected_path)
    rc = 0
    err = ""
    out = ""
    attempts = 0
    while not reused:
        attempts += 1
        rc = 0
        err = ""
        out = ""
        cmd = [nix_bin, "store", "prefetch-file", "--json", "--name", deb_name,
               "--hash-type", "sha256", "--expected-hash", sha256, url]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout)
            rc = proc.returncode
            out = proc.stdout.strip()
            err = proc.stderr.strip()
        except subprocess.TimeoutExpired:
            rc = 124
            err = f"timeout tras {timeout}s"
        if rc == 0:
            try:
                doc = json.loads(out)
                got = doc.get("storePath", "")
                if got != expected_path:
                    rc = 1
                    err = f"storePath {got!r} != esperado {expected_path!r}"
            except json.JSONDecodeError:
                rc = 1
                err = f"salida JSON inválida: {out[:200]}"
        if rc == 0 or attempts >= max(1, retries):
            break
        if retry_delay > 0:
            time.sleep(retry_delay)
    elapsed = time.monotonic() - t0
    error_class = ""
    error_reason = ""
    if rc != 0:
        fp = load_failure_policy()
        error_class, error_reason = fp.classify_error(err, rc)
    return {
        "name": pkg_name, "deb_name": deb_name, "url": url, "sha256": sha256,
        "expected_path": expected_path, "reused": reused,
        "ok": rc == 0, "rc": rc, "seconds": round(elapsed, 3),
        "error": (error_reason or err)[:300] if rc != 0 else "",
        "error_class": error_class,
        "size": (Path(store_dir) / Path(expected_path).name).stat().st_size
        if Path(store_dir).joinpath(Path(expected_path).name).is_file() else 0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--packages-json", required=True, type=Path)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--batch-file", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--nix", default=None)
    ap.add_argument("--store-dir",
                    default=os.environ.get("NIX_STORE_DIR", STORE_DIR))
    ap.add_argument("--retries", type=int, default=2,
                    help="intentos por .deb (default 2)")
    ap.add_argument("--retry-delay", type=float, default=1.0,
                    help="segundos entre intentos (default 1)")
    ap.add_argument("--partial", action="store_true",
                    help="no falla si algunos .deb fallan; los reporta en "
                         "--failed-out para aislarlos")
    ap.add_argument("--failed-out", type=Path,
                    help="escribe un nombre de paquete por línea de los fallidos")
    ap.add_argument("--metrics-out", type=Path)
    args = ap.parse_args(argv)
    if args.jobs < 1:
        raise SystemExit("prefetch-debs: --jobs debe ser >= 1")
    nix_bin = args.nix or shutil.which("nix")
    if not nix_bin:
        raise SystemExit("prefetch-debs: falta nix en PATH")
    packages = json.loads(args.packages_json.read_text(encoding="utf-8"))
    batch = [line.strip() for line in args.batch_file.read_text().splitlines()
             if line.strip()]
    gen = load_gen_flake()
    tasks = []
    for name in batch:
        pkg = packages.get(name)
        if pkg is None:
            raise SystemExit(f"prefetch-debs: paquete ausente: {name}")
        safe = safe_version(pkg["version"])
        deb_name = f"termux-{pkg['pname']}-{safe}-{pkg['arch']}.deb"
        expected = gen.fixed_flat_path(deb_name, pkg["sha256"])
        tasks.append((name, pkg["url"], deb_name, pkg["sha256"], expected))
    t0 = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = {
            pool.submit(prefetch_one, nix_bin, url, name, deb_name, sha,
                        expected, args.store_dir, args.timeout, args.retries,
                        args.retry_delay): name
            for name, url, deb_name, sha, expected in tasks
        }
        for fut in as_completed(futs):
            res = fut.result()
            results.append(res)
            status = "reusado" if res["reused"] else ("ok" if res["ok"] else "FALLO")
            print(f"prefetch {res['name']}: {status} {res['seconds']:.2f}s",
                  file=sys.stderr)
    elapsed = time.monotonic() - t0
    results.sort(key=lambda r: r["name"])
    failed = [r for r in results if not r["ok"]]
    if args.failed_out:
        args.failed_out.parent.mkdir(parents=True, exist_ok=True)
        args.failed_out.write_text(
            "".join(r["name"] + "\n" for r in failed), encoding="utf-8")
    metrics = {
        "schema": 1,
        "jobs": args.jobs,
        "packages": len(tasks),
        "ok": len(results) - len(failed),
        "failed": len(failed),
        "failed_names": [r["name"] for r in failed],
        "reused": sum(1 for r in results if r["reused"]),
        "seconds": round(elapsed, 3),
        "sum_seconds": round(sum(r["seconds"] for r in results), 3),
        "bytes": sum(r["size"] for r in results),
        "results": results,
    }
    if args.metrics_out:
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        args.metrics_out.write_text(json.dumps(metrics, indent=2, sort_keys=True)
                                    + "\n")
    print(json.dumps({k: metrics[k] for k in
                      ("jobs", "packages", "ok", "failed", "reused",
                       "seconds", "sum_seconds", "bytes")}, sort_keys=True))
    if failed:
        for r in failed[:10]:
            print(f"prefetch-debs: {r['name']}: {r['error']}", file=sys.stderr)
        if args.partial:
            return 0
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
