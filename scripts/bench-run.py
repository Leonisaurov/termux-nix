#!/usr/bin/env python3
"""Ejecuta un comando de benchmark con log timestamped y métricas rusage.

Uso: scripts/bench-run.py --log LOG [--metrics-out JSON] -- CMD [ARGS...]
Cada línea de salida se registra como ``<elapsed_s>\t<line>`` para poder
comparar fases entre la versión antigua (sin --metrics-out) y la nueva.
"""
from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--metrics-out", type=Path)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise SystemExit("bench-run: falta comando")
    args.log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    rc = 0
    with args.log.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                bufsize=1)
        assert proc.stdout is not None
        for line in proc.stdout:
            elapsed = time.monotonic() - t0
            log.write(f"{elapsed:.6f}\t{line}")
            log.flush()
            sys.stdout.write(line)
            sys.stdout.flush()
        rc = proc.wait()
    elapsed = time.monotonic() - t0
    ru_self = resource.getrusage(resource.RUSAGE_CHILDREN)
    metrics = {
        "schema": 1,
        "command": cmd,
        "returncode": rc,
        "seconds": round(elapsed, 3),
        "user_seconds": round(ru_self.ru_utime, 3),
        "sys_seconds": round(ru_self.ru_stime, 3),
        "maxrss_kb": int(ru_self.ru_maxrss),
        "log": str(args.log),
    }
    if args.metrics_out:
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        args.metrics_out.write_text(json.dumps(metrics, indent=2,
                                              sort_keys=True) + "\n")
    print(json.dumps(metrics, sort_keys=True), file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
