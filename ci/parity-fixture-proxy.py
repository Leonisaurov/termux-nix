#!/usr/bin/env python3
"""Proxy HTTP mínimo para la fixture de cualificación del bootstrap.

Sirve los metadatos firmados de la fixture (snapshot.json, catálogo y flake
tar con sus firmas) en la raíz y reenvía el resto de peticiones (narinfo,
nix-cache-info) a la cache pública upstream. Los NAR se descargan directamente
desde la URL absoluta del narinfo (Release de GitHub), igual que en producción.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

FIXTURE_FILES = {
    "snapshot.json", "snapshot.json.sig",
    "termux-flake.tar.gz", "termux-flake.tar.gz.sig",
    "catalog.tsv", "catalog.tsv.sig",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture-dir", required=True, type=Path)
    ap.add_argument("--upstream-url", required=True)
    ap.add_argument("--port-file", required=True, type=Path)
    args = ap.parse_args(argv)

    fixture = args.fixture_dir.resolve()
    upstream = args.upstream_url.rstrip("/")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *a):  # silencio; el job guarda su log
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _handle(self) -> None:
            parsed = urlparse(self.path)
            name = parsed.path.lstrip("/")
            if name in FIXTURE_FILES:
                path = fixture / name
                if not path.is_file():
                    self._send(404, b"not found\n", "text/plain")
                    return
                ctype = "application/json" if name.endswith(".json") else (
                    "application/octet-stream" if name.endswith(".gz")
                    else "text/plain; charset=utf-8")
                self._send(200, path.read_bytes(), ctype)
                return
            target = upstream + "/" + name
            if parsed.query:
                target += "?" + parsed.query
            req = urllib.request.Request(target, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    body = resp.read()
                    ctype = resp.headers.get("Content-Type", "application/octet-stream")
                    self._send(resp.status, body, ctype)
            except urllib.error.HTTPError as exc:
                body = exc.read()
                self._send(exc.code, body, "text/plain")
            except Exception as exc:
                body = f"proxy: error upstream {target}: {exc}\n".encode()
                self._send(502, body, "text/plain")

        def do_GET(self):
            self._handle()

        def do_HEAD(self):
            self._handle()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    args.port_file.write_text(str(port) + "\n", encoding="utf-8")
    print(json.dumps({"port": port, "fixture": str(fixture),
                      "upstream": upstream}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
