#!/usr/bin/env python3
"""Extrae el payload de un .deb de Nix a un tar.gz `nix-2.36.0-termux/`.

Lo usa el pipeline de Termux Runtime CI para inyectar el Nix reconstruido de
la rama en un rootfs efímero sin depender de dpkg-deb en el runner.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tarfile
import tempfile
from pathlib import Path


def read_ar(path: Path) -> dict[str, bytes]:
    data = path.read_bytes()
    if not data.startswith(b"!<arch>\n"):
        raise SystemExit(f"no es un archivo ar: {path}")
    members: dict[str, bytes] = {}
    pos = 8
    while pos + 60 <= len(data):
        hdr = data[pos:pos + 60]
        pos += 60
        raw_name = hdr[0:16].decode("ascii", "replace").strip()
        if not raw_name:
            continue
        name = raw_name.rstrip("/")
        try:
            size = int(hdr[48:58].decode("ascii").strip())
        except ValueError:
            raise SystemExit(f"cabecera ar inválida en {path}")
        body = data[pos:pos + size]
        pos += size
        if size % 2:
            pos += 1
        members[name] = body
    return members


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--deb", required=True, type=Path)
    ap.add_argument("--out-tar", required=True, type=Path)
    ap.add_argument("--expected-marker", default="")
    ap.add_argument("--json-out", type=Path)
    args = ap.parse_args()

    deb = args.deb.resolve()
    members = read_ar(deb)
    data_names = [n for n in members if n.startswith("data.tar")]
    if not data_names:
        raise SystemExit(f"el .deb no contiene data.tar*: {deb}")
    control = members.get("control.tar.xz") or members.get("control.tar.gz") \
        or members.get("control.tar")
    version = ""
    if control:
        try:
            with tarfile.open(fileobj=io.BytesIO(control), mode="r:*") as tf:
                for m in tf.getmembers():
                    if m.name.lstrip("./") == "control":
                        text = tf.extractfile(m).read().decode("utf-8", "replace")
                        for line in text.splitlines():
                            if line.startswith("Version:"):
                                version = line.split(":", 1)[1].strip()
        except tarfile.TarError:
            pass

    tmp = Path(tempfile.mkdtemp(prefix="nix-deb-"))
    try:
        with tarfile.open(fileobj=io.BytesIO(members[data_names[0]]),
                           mode="r:*") as tf:
            tf.extractall(tmp)
        candidates = [
            tmp / "data" / "data" / "com.termux" / "files" / "usr",
            tmp / "data" / "com.termux" / "files" / "usr",
            tmp / "usr",
        ]
        payload = next((p for p in candidates
                        if (p / "bin" / "nix").exists()), None)
        if payload is None:
            raise SystemExit(f"no se encontró usr/bin/nix dentro de {deb}")
        marker_path = payload / "share" / "nix" / "termux-build-marker.txt"
        marker = marker_path.read_text(encoding="utf-8").strip() \
            if marker_path.is_file() else ""
        if args.expected_marker and marker != args.expected_marker:
            raise SystemExit(
                f"marker inesperado en {deb}: {marker!r} "
                f"(esperado {args.expected_marker!r})")
        bin_path = payload / "bin" / "nix"
        meta = {
            "deb": deb.name,
            "deb_sha256": hashlib.sha256(deb.read_bytes()).hexdigest(),
            "version": version,
            "marker": marker,
            "nix_sha256": hashlib.sha256(bin_path.read_bytes()).hexdigest(),
            "payload_tar_sha256": "",
        }
        args.out_tar.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(args.out_tar, "w:gz") as out:
            out.add(payload, arcname="nix-2.36.0-termux")
        meta["payload_tar_sha256"] = hashlib.sha256(
            args.out_tar.read_bytes()).hexdigest()
        text = json.dumps(meta, indent=2, sort_keys=True)
        if args.json_out:
            args.json_out.write_text(text + "\n", encoding="utf-8")
        print(text)
    finally:
        for dp, dns, fns in os.walk(tmp, topdown=False):
            try:
                os.chmod(dp, os.stat(dp).st_mode | stat.S_IWUSR)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
