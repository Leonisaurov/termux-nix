#!/usr/bin/env python3
"""Tests de scripts/cache-reachability.py (alcanzabilidad y dry-run)."""
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cache-reachability.py"

# Cota anti-amplificación de memoria en subproceso: el baseline de Python del
# runner puede rondar 60-70 MiB, así que 160 MiB deja margen sin permitir
# amplificaciones de payloads (sparse/PAX) que escalan a cientos de MiB.
MAX_TEST_RSS_KB = 160 * 1024


def sid_for(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def store_path(h: str, name: str) -> str:
    return f"/data/data/com.termux/files/usr/nix/store/{h}-{name}"


def asset_url(h: str, tag: str = "nar-x86_64-1") -> str:
    return f"https://github.com/o/r/releases/download/{tag}/{h}.nar.xz"


def asset_key(h: str, tag: str = "nar-x86_64-1") -> str:
    return f"{tag}/{h}.nar.xz"


def write_index_dir(base: Path, name: str,
                    entries: list[tuple[str, str, list[str]]]) -> Path:
    """entries: [(hash, nombre, [referencias basename...])]."""
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    for h, pkg, refs in entries:
        refs_text = " ".join(refs)
        (d / f"{h}.narinfo").write_text(
            f"StorePath: {store_path(h, pkg)}\n"
            f"URL: {asset_url(h)}\n"
            "Compression: xz\n"
            f"FileHash: sha256:{'f' * 52}\n"
            f"NarHash: sha256:{'e' * 52}\n"
            f"References: {refs_text}\n"
            "Sig: termux-catalog-1:AAAA\n",
            encoding="utf-8")
    return d


def make_tar_index(base: Path, name: str, entries: list[tuple[str, str, list[str]]],
                   with_own_catalog: bool = False) -> Path:
    d = base / f"src-{name}"
    write_index_dir(base, f"src-{name}", entries)
    d = base / f"src-{name}"
    if with_own_catalog:
        (d / "own-catalog.tsv").write_text("pkg\t1.0\t/dummy\n")
    tar_path = base / name
    with tarfile.open(tar_path, "w:gz") as tf:
        for f in sorted(d.iterdir()):
            tf.add(f, arcname=f"./{f.name}")
    return tar_path


def write_assets(path: Path, keys: list[str]) -> Path:
    path.write_text("".join(k + "\n" for k in sorted(keys)), encoding="utf-8")
    return path


def make_pin_doc(name: str, sids_by_arch: dict[str, str]) -> dict:
    snapshots = {}
    for arch, sid in sids_by_arch.items():
        snapshots[arch] = {
            "snapshot": sid,
            "flake": {
                "sha256": "a" * 64,
                "size": 10,
                "narHash": "sha256-" + "A" * 43 + "=",
                "url": ("https://github.com/o/r/releases/download/"
                        f"catalog-snapshots/flake-{arch}-{sid}.tar.gz"),
            },
        }
    return {
        "schema": 1,
        "pin": name,
        "description": "pin de prueba",
        "created": "2026-12-18T00:00:00Z",
        "expires": None,
        "snapshots": snapshots,
    }


def write_special_bomb(path: Path, kind: str,
                       size: int = 50 * 1024 * 1024) -> None:
    """Tar gzip válido con cabecera PAX (x) o GNU longname (L) de 50 MiB."""
    if kind not in ("pax", "gnu"):
        raise ValueError(kind)
    body = tarfile.TarInfo("payload")
    body.type = (tarfile.XHDTYPE if kind == "pax"
                 else tarfile.GNUTYPE_LONGNAME)
    body.size = size
    header = body.tobuf(tarfile.USTAR_FORMAT)
    following = tarfile.TarInfo("placeholder.narinfo")
    following.size = 0
    following_header = following.tobuf(tarfile.USTAR_FORMAT)
    chunk = b"a" * (1 << 20)
    with gzip.open(path, "wb", compresslevel=6) as gz:
        gz.write(header)
        if kind == "pax":
            # Registro PAX válido: "<len> comment=<valor>\n" de tamaño exacto.
            prefix = f"{size} comment=".encode()
            remaining = size - len(prefix) - 1
            gz.write(prefix)
            while remaining > 0:
                n = min(remaining, len(chunk))
                gz.write(chunk[:n])
                remaining -= n
            gz.write(b"\n")
        else:
            # GNU longname: nombre de `size-1` bytes + NUL.
            remaining = size - 1
            while remaining > 0:
                n = min(remaining, len(chunk))
                gz.write(chunk[:n])
                remaining -= n
            gz.write(b"\0")
        # size es múltiplo de 512: no hay padding extra.
        gz.write(following_header)
        gz.write(b"\0" * 1024)


def make_special_legit_tar(base: Path, tar_name: str, h: str,
                           fmt: int) -> Path:
    """Tar pequeño con cabecera PAX x o GNU L legítima (nombre largo)."""
    pkg = "termux-special-1-x86_64"
    data = (
        f"StorePath: {store_path(h, pkg)}\n"
        f"URL: {asset_url(h)}\n"
        "References: \n"
    ).encode()
    arcname = "d" * 120 + f"/{h}.narinfo"
    tar_path = base / tar_name
    with tarfile.open(tar_path, "w:gz", format=fmt) as tf:
        ti = tarfile.TarInfo(arcname)
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    return tar_path


def _pax_record(key: bytes, value: bytes) -> bytes:
    total = len(key) + len(value) + 3
    while True:
        digits = str(total).encode()
        new_total = len(digits) + 1 + len(key) + 1 + len(value) + 1
        if new_total == total:
            break
        total = new_total
    return str(total).encode() + b" " + key + b"=" + value + b"\n"


def write_pax_tar(path: Path, records: list[tuple[bytes, bytes]]) -> None:
    payload = b"".join(_pax_record(k, v) for k, v in records)
    ti = tarfile.TarInfo("pax_header")
    ti.type = tarfile.XHDTYPE
    ti.size = len(payload)
    header = ti.tobuf(tarfile.USTAR_FORMAT)
    nxt = tarfile.TarInfo("placeholder.narinfo")
    nxt.size = 0
    nxt.type = tarfile.REGTYPE
    nxt_header = nxt.tobuf(tarfile.USTAR_FORMAT)
    with gzip.open(path, "wb", compresslevel=6) as gz:
        gz.write(header)
        gz.write(payload)
        pad = (-len(payload)) % 512
        if pad:
            gz.write(b"\0" * pad)
        gz.write(nxt_header)
        gz.write(b"\0" * 1024)


def _tar_octal12(value: int) -> bytes:
    return f"{value:011o}\0".encode()


def write_sparse_bomb(path: Path, size: int = 20 * 1024 * 1024) -> None:
    """Tar GNU sparse (tipo S) con extensión encadenada y payload de `size`."""
    ti = tarfile.TarInfo("sparse.narinfo")
    ti.type = tarfile.GNUTYPE_SPARSE
    ti.size = size
    ti.mode = 0o644
    header = bytearray(ti.tobuf(tarfile.USTAR_FORMAT))
    # Cabecera sparse GNU antigua: 4 structs offset/numbytes en 386..482,
    # byte 482 isextended, origsize octal en 483..495.
    header[386:398] = _tar_octal12(0)
    header[398:410] = _tar_octal12(size)
    header[482] = 1
    header[483:495] = _tar_octal12(size)
    header[148:156] = b" " * 8
    checksum = sum(header)
    header[148:156] = f"{checksum:06o}\0 ".encode()
    ext1 = bytearray(512)
    ext1[504] = 1  # continúa con otra extensión sparse
    ext2 = bytearray(512)
    with gzip.open(path, "wb", compresslevel=6) as gz:
        gz.write(header)
        gz.write(ext1)
        gz.write(ext2)
        chunk = b"\0" * (1 << 20)
        remaining = size
        while remaining > 0:
            n = min(remaining, len(chunk))
            gz.write(chunk[:n])
            remaining -= n
        gz.write(b"\0" * 1024)


def make_agg_state(arch: str, sid: str) -> dict:
    return {
        "schema": 1,
        "arch": arch,
        "snapshot": sid,
        "generated": "2026-12-18T00:00:00Z",
        "flake": {
            "sha256": "b" * 64,
            "size": 12,
            "narHash": "sha256-" + "B" * 43 + "=",
            "url": ("https://github.com/o/r/releases/download/"
                    f"catalog-snapshots/flake-{arch}-{sid}.tar.gz"),
        },
    }


class CacheReachabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def run_cli(self, *args, **kwargs):
        cmd = [sys.executable, str(SCRIPT), *[str(a) for a in args]]
        return subprocess.run(cmd, capture_output=True, text=True, **kwargs)

    def run_cli_measured(self, *args, time_limit: float = 2.0):
        """Ejecuta el script y devuelve (rc, stdout, stderr, elapsed, maxrss KB)."""
        out_path = self.base / "measured.out"
        err_path = self.base / "measured.err"
        cmd = [sys.executable, str(SCRIPT), *[str(a) for a in args]]
        with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
            proc = subprocess.Popen(cmd, stdout=fo, stderr=fe)
            start = time.monotonic()
            timed_out = False
            while True:
                pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
                if pid != 0:
                    break
                if time.monotonic() - start > time_limit:
                    proc.kill()
                    _, status, ru = os.wait4(proc.pid, 0)
                    timed_out = True
                    break
                time.sleep(0.005)
            elapsed = time.monotonic() - start
            rc = os.waitstatus_to_exitcode(status)
            proc.returncode = rc
        stdout = out_path.read_text(encoding="utf-8", errors="replace")
        stderr = err_path.read_text(encoding="utf-8", errors="replace")
        if timed_out:
            raise AssertionError(
                f"timeout >{time_limit}s ejecutando {cmd}: {stderr}")
        return rc, stdout, stderr, elapsed, ru.ru_maxrss

    def parse(self, proc):
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)

    def assert_fail_closed(self, proc, report: Path | None = None,
                           fragment: str | None = None):
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn('"candidates"', proc.stdout)
        if fragment:
            self.assertIn(fragment, proc.stderr)
        if report is not None:
            self.assertFalse(report.exists(),
                             "un informe de error no debe escribir --report")

    def snapshot_inputs(self, paths: list[Path]) -> dict:
        state = {}
        for path in paths:
            files = [path] if path.is_file() else sorted(path.rglob("*"))
            for f in files:
                if f.is_file():
                    st = f.stat()
                    state[str(f)] = (st.st_mtime_ns, f.read_bytes())
        return state

    def test_grafo_transitivo_candidatos_y_sin_modificar_entradas(self):
        idx = write_index_dir(self.base, "idx-current", [
            ("a" * 32, "termux-a-1-x86_64", ["b" * 32 + "-termux-b-1-x86_64"]),
            ("b" * 32, "termux-b-1-x86_64", ["c" * 32 + "-termux-c-1-x86_64"]),
            ("c" * 32, "termux-c-1-x86_64", []),
            ("d" * 32, "termux-d-1-x86_64", []),
        ])
        inv = write_assets(self.base / "assets.txt", [
            asset_key("a" * 32), asset_key("b" * 32),
            asset_key("c" * 32), asset_key("d" * 32),
            "nar-x86_64-1/orphan.nar.xz",
        ])
        report = self.base / "report.json"
        before = self.snapshot_inputs([idx, inv])
        proc = self.run_cli(
            "--index", idx, "--root", store_path("a" * 32, "termux-a-1-x86_64"),
            "--assets", inv, "--report", report)
        data = self.parse(proc)
        self.assertEqual(self.snapshot_inputs([idx, inv]), before)
        self.assertEqual(proc.stdout, report.read_text(encoding="utf-8"))
        self.assertTrue(data["dry_run"])
        self.assertTrue(data["summary"]["dry_run"])
        self.assertFalse(data["summary"]["delete_capable"])

        sp = data["store_paths"]
        a = store_path("a" * 32, "termux-a-1-x86_64")
        b = store_path("b" * 32, "termux-b-1-x86_64")
        c = store_path("c" * 32, "termux-c-1-x86_64")
        d = store_path("d" * 32, "termux-d-1-x86_64")
        self.assertEqual(sp[a]["status"], "protected")
        self.assertEqual(sp[b]["status"], "reachable")
        self.assertEqual(sp[c]["status"], "reachable")
        self.assertEqual(sp[d]["status"], "unreachable")
        self.assertEqual(sp[a]["protected_by"], [f"root:{a}"])
        self.assertEqual(sp[b]["protected_by"], [f"root:{a}"])
        self.assertEqual(sp[c]["protected_by"], [f"root:{a}"])

        nars = data["nars"]
        for h in ("a" * 32, "b" * 32, "c" * 32):
            self.assertEqual(nars[asset_key(h)]["status"], "reachable")
        self.assertEqual(nars[asset_key("d" * 32)]["status"], "unreachable")
        self.assertEqual(
            nars["nar-x86_64-1/orphan.nar.xz"]["status"], "candidate-orphan")

        candidates = data["candidates"]
        self.assertEqual(
            [(cand["kind"], cand["id"]) for cand in candidates],
            [("nar", asset_key("d" * 32)),
             ("nar", "nar-x86_64-1/orphan.nar.xz"),
             ("store_path", d)])
        self.assertEqual(candidates, sorted(
            candidates, key=lambda x: (x["kind"], x["id"])))
        self.assertIn("candidates_sha256", data["hashes"])
        self.assertIn("report_sha256", data["hashes"])
        self.assertEqual(data["summary"]["candidates_total"], 3)

    def test_pin_y_snapshot_historico_protegen_y_comparten_cierre(self):
        sid_pin = sid_for("pinned")
        sid_hist = sid_for("historic")
        idx_pin = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid_pin}", [
                ("1" * 32, "termux-pin-1-x86_64",
                 ["2" * 32 + "-termux-shared-1-x86_64"]),
            ])
        idx_hist = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid_hist}", [
                ("2" * 32, "termux-shared-1-x86_64", []),
                ("3" * 32, "termux-hist-1-x86_64", []),
            ])
        pin_path = self.base / "pins" / "release-1.json"
        pin_path.parent.mkdir()
        pin_path.write_text(json.dumps(
            make_pin_doc("release-1", {"x86_64": sid_pin})), encoding="utf-8")
        snap_idx = self.base / "snapshots-x86_64.json"
        snap_idx.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "retention": 20,
            "note": "", "pins": ["release-1"], "aggregators": [],
            "snapshots": [{
                "snapshot": sid_hist, "arch": "x86_64",
                "generated": "2026-12-17T00:00:00Z",
                "components": {}, "assets": {},
            }],
        }), encoding="utf-8")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("1" * 32), asset_key("2" * 32),
            asset_key("3" * 32), "nar-x86_64-1/otro-huerfano.nar.xz",
            f"catalog-snapshots/flake-x86_64-{sid_pin}.tar.gz",
        ])
        proc = self.run_cli(
            "--index", idx_pin, "--index", idx_hist,
            "--pin", pin_path, "--snapshot", snap_idx, "--assets", inv)
        data = self.parse(proc)
        p_pin = store_path("1" * 32, "termux-pin-1-x86_64")
        p_shared = store_path("2" * 32, "termux-shared-1-x86_64")
        p_hist = store_path("3" * 32, "termux-hist-1-x86_64")
        self.assertEqual(data["store_paths"][p_pin]["status"], "protected")
        self.assertEqual(data["store_paths"][p_pin]["protected_by"],
                         ["pin:release-1"])
        self.assertEqual(data["store_paths"][p_hist]["status"], "protected")
        self.assertIn(f"snapshot:{sid_hist}",
                      data["store_paths"][p_hist]["protected_by"])
        self.assertEqual(data["store_paths"][p_shared]["status"], "protected")
        self.assertEqual(sorted(data["store_paths"][p_shared]["protected_by"]),
                         sorted(["pin:release-1", f"snapshot:{sid_hist}"]))
        self.assertEqual(data["nars"][asset_key("2" * 32)]["status"],
                         "reachable")
        self.assertEqual(
            data["nars"]["nar-x86_64-1/otro-huerfano.nar.xz"]["status"],
            "candidate-orphan")
        self.assertEqual(
            [c["id"] for c in data["candidates"]],
            ["nar-x86_64-1/otro-huerfano.nar.xz"])

    def test_lockfile_protege_snapshot_y_store_path(self):
        sid = sid_for("lock-sid")
        idx_sid = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid}", [
                ("4" * 32, "termux-lock-1-x86_64",
                 ["5" * 32 + "-termux-dep-1-x86_64"]),
            ])
        idx_cur = write_index_dir(self.base, "idx-current", [
            ("5" * 32, "termux-dep-1-x86_64", []),
            ("6" * 32, "termux-out-1-x86_64",
             ["5" * 32 + "-termux-dep-1-x86_64"]),
        ])
        lock = self.base / "flake.lock"
        lock.write_text(json.dumps({
            "nodes": {
                "root": {"inputs": {"catalog": "catalog"}},
                "catalog": {
                    "locked": {
                        "type": "tarball",
                        "url": ("https://github.com/o/r/releases/download/"
                                f"catalog-snapshots/flake-x86_64-{sid}.tar.gz"),
                        "narHash": "sha256-" + "C" * 43 + "=",
                    },
                },
                "proyecto": {
                    "locked": {
                        "type": "path",
                        "outPath": store_path("6" * 32,
                                              "termux-out-1-x86_64"),
                    },
                },
            },
            "root": "root",
            "version": 7,
        }), encoding="utf-8")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("4" * 32), asset_key("5" * 32),
            asset_key("6" * 32),
        ])
        proc = self.run_cli(
            "--index", idx_sid, "--index", idx_cur,
            "--lockfile", lock, "--assets", inv)
        data = self.parse(proc)
        p_sid = store_path("4" * 32, "termux-lock-1-x86_64")
        p_dep = store_path("5" * 32, "termux-dep-1-x86_64")
        p_out = store_path("6" * 32, "termux-out-1-x86_64")
        self.assertEqual(data["store_paths"][p_sid]["status"], "protected")
        self.assertIn(f"lockfile:{lock}:sid:{sid}",
                      data["store_paths"][p_sid]["protected_by"])
        self.assertEqual(data["store_paths"][p_out]["status"], "protected")
        self.assertIn(f"lockfile:{lock}",
                      data["store_paths"][p_out]["protected_by"])
        self.assertEqual(data["store_paths"][p_dep]["status"], "reachable")
        self.assertEqual(
            sorted(data["store_paths"][p_dep]["protected_by"]),
            sorted([f"lockfile:{lock}:sid:{sid}", f"lockfile:{lock}"]))
        self.assertEqual(data["candidates"], [])

    def test_referencias_circulares_no_cuelgan(self):
        idx = write_index_dir(self.base, "idx-current", [
            ("7" * 32, "termux-a-1-x86_64", ["8" * 32 + "-termux-b-1-x86_64"]),
            ("8" * 32, "termux-b-1-x86_64", ["7" * 32 + "-termux-a-1-x86_64"]),
            ("9" * 32, "termux-c-1-x86_64", ["a" * 32 + "-termux-d-1-x86_64"]),
            ("a" * 32, "termux-d-1-x86_64", ["9" * 32 + "-termux-c-1-x86_64"]),
        ])
        inv = write_assets(self.base / "assets.txt", [
            asset_key(h) for h in ("7" * 32, "8" * 32,
                                   "9" * 32, "a" * 32)
        ])
        proc = self.run_cli(
            "--index", idx,
            "--root", store_path("7" * 32, "termux-a-1-x86_64"),
            "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(
            data["store_paths"][store_path("7" * 32, "termux-a-1-x86_64")]["status"],
            "protected")
        self.assertEqual(
            data["store_paths"][store_path("8" * 32, "termux-b-1-x86_64")]["status"],
            "reachable")
        self.assertEqual(
            data["store_paths"][store_path("9" * 32, "termux-c-1-x86_64")]["status"],
            "unreachable")
        self.assertEqual(
            data["store_paths"][store_path("a" * 32, "termux-d-1-x86_64")]["status"],
            "unreachable")

    def test_release_manifest_protege_assets_storepaths_y_snapshot(self):
        sid = sid_for("release-sid")
        idx_sid = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid}", [
                ("b" * 32, "termux-rel-1-x86_64", []),
            ])
        idx_cur = write_index_dir(self.base, "idx-current", [
            ("c" * 32, "termux-out-1-x86_64", []),
        ])
        rel = self.base / "release-manifest.json"
        rel.write_text(json.dumps({
            "schema": 1,
            "release": "v1",
            "arch": "x86_64",
            "storePaths": [store_path("c" * 32, "termux-out-1-x86_64")],
            "assets": ["nar-x86_64-1/asset-protegido.nar.xz"],
            "snapshots": [sid],
        }), encoding="utf-8")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("b" * 32), asset_key("c" * 32),
            "nar-x86_64-1/asset-protegido.nar.xz",
            "nar-x86_64-1/huerfano.nar.xz",
        ])
        proc = self.run_cli(
            "--index", idx_sid, "--index", idx_cur,
            "--release-manifest", rel, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(
            data["store_paths"][store_path("b" * 32, "termux-rel-1-x86_64")]["status"],
            "protected")
        self.assertEqual(
            data["store_paths"][store_path("c" * 32, "termux-out-1-x86_64")]["status"],
            "protected")
        self.assertEqual(
            data["nars"]["nar-x86_64-1/asset-protegido.nar.xz"]["status"],
            "protected")
        self.assertIn(f"release:{rel}",
                      data["nars"]["nar-x86_64-1/asset-protegido.nar.xz"]["protected_by"])
        self.assertEqual(
            [c["id"] for c in data["candidates"]],
            ["nar-x86_64-1/huerfano.nar.xz"])

    def test_aggregator_protege_sus_snapshots(self):
        sx = sid_for("agg-x")
        sa = sid_for("agg-a")
        idx_x = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sx}", [
                ("d" * 32, "termux-x-1-x86_64", []),
            ])
        idx_a = write_index_dir(
            self.base, f"narinfo-index-aarch64-{sa}", [
                ("e" * 32, "termux-a-1-aarch64", []),
            ])
        agg_id = "f" * 64
        tarball_asset = (
            f"catalog-snapshots/termux-multiarch-{agg_id}.tar.gz")
        flake_x_asset = f"catalog-snapshots/flake-x86_64-{sx}.tar.gz"
        flake_a_asset = f"catalog-snapshots/flake-aarch64-{sa}.tar.gz"
        agg_doc = {
            "schema": 1,
            "name": "termux-multiarch",
            "id": agg_id,
            "generated": "",
            "tarball": {
                "url": ("https://github.com/o/r/releases/download/"
                        f"{tarball_asset}"),
                "name": f"termux-multiarch-{agg_id}.tar.gz",
                "sha256": "1" * 64,
                "size": 10,
                "narHash": "sha256-" + "D" * 43 + "=",
            },
            "inputs": {
                "x86_64": make_agg_state("x86_64", sx),
                "aarch64": make_agg_state("aarch64", sa),
            },
            "lock_version": 7,
        }
        agg = self.base / "termux-multiarch-latest.json"
        agg.write_text(json.dumps(agg_doc), encoding="utf-8")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("d" * 32), asset_key("e" * 32),
            tarball_asset, flake_x_asset, flake_a_asset,
        ])
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", agg, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(
            data["store_paths"][store_path("d" * 32, "termux-x-1-x86_64")]["status"],
            "protected")
        self.assertEqual(
            data["store_paths"][store_path("e" * 32, "termux-a-1-aarch64")]["status"],
            "protected")
        for asset in (tarball_asset, flake_x_asset, flake_a_asset):
            self.assertEqual(data["nars"][asset]["status"], "protected", msg=asset)
            self.assertEqual(
                data["nars"][asset]["protected_by"],
                [f"aggregator:{agg}"], msg=asset)
        self.assertEqual(data["candidates"], [])

        # Falta un asset protegido por el agregador ⇒ fail-closed.
        inv_missing = write_assets(self.base / "assets-missing.txt", [
            asset_key("d" * 32), asset_key("e" * 32),
            tarball_asset, flake_x_asset,
        ])
        report = self.base / "report-agg.json"
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", agg, "--assets", inv_missing, "--report", report)
        self.assert_fail_closed(proc, report, "assets ausentes")

        # `assets` declarados en el agregador también se protegen.
        with_assets = dict(agg_doc)
        with_assets["assets"] = ["catalog-snapshots/agg-extra.json"]
        agg2 = self.base / "latest-with-assets.json"
        agg2.write_text(json.dumps(with_assets), encoding="utf-8")
        inv_extra = write_assets(self.base / "assets-extra.txt", [
            asset_key("d" * 32), asset_key("e" * 32),
            tarball_asset, flake_x_asset, flake_a_asset,
            "catalog-snapshots/agg-extra.json",
        ])
        data = self.parse(self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", agg2, "--assets", inv_extra))
        self.assertEqual(
            data["nars"]["catalog-snapshots/agg-extra.json"]["status"],
            "protected")
        self.assertEqual(
            data["nars"]["catalog-snapshots/agg-extra.json"]["protected_by"],
            [f"aggregator:{agg2}"])
        self.assertEqual(data["candidates"], [])

        # Formato real `remote-flake.json` (claves exactas de
        # remote_flake_lib.write_aggregator): sin tarball, sigue siendo
        # válido y protege los flakes de los inputs.
        remote_doc = {
            "schema": 1,
            "id": agg_id,
            "inputs": {
                "x86_64": make_agg_state("x86_64", sx),
                "aarch64": make_agg_state("aarch64", sa),
            },
            "lock_version": 7,
        }
        self.assertEqual(
            sorted(remote_doc), ["id", "inputs", "lock_version", "schema"])
        remote = self.base / "remote-flake.json"
        remote.write_text(json.dumps(remote_doc), encoding="utf-8")
        inv_flakes = write_assets(self.base / "assets-flakes.txt", [
            asset_key("d" * 32), asset_key("e" * 32),
            flake_x_asset, flake_a_asset,
        ])
        data = self.parse(self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", remote, "--assets", inv_flakes))
        self.assertEqual(data["candidates"], [])
        for asset in (flake_x_asset, flake_a_asset):
            self.assertEqual(data["nars"][asset]["status"], "protected", msg=asset)
            self.assertEqual(
                data["nars"][asset]["protected_by"],
                [f"aggregator:{remote}"], msg=asset)

        # `tarball` presente pero inválido ⇒ fail-closed.
        bad_tarball = json.loads(json.dumps(agg_doc))
        bad_tarball["tarball"] = {"name": "sin-url.tar.gz"}
        bad1 = self.base / "agg-bad-tarball.json"
        bad1.write_text(json.dumps(bad_tarball), encoding="utf-8")
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", bad1, "--assets", inv, "--report", report)
        self.assert_fail_closed(proc, report, "tarball")

        # Falta `flake.url` ⇒ fail-closed.
        no_flake_url = json.loads(json.dumps(agg_doc))
        del no_flake_url["inputs"]["aarch64"]["flake"]["url"]
        bad2 = self.base / "agg-no-flake-url.json"
        bad2.write_text(json.dumps(no_flake_url), encoding="utf-8")
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--aggregator", bad2, "--assets", inv, "--report", report)
        self.assert_fail_closed(proc, report, "url")

    def test_directorio_y_tar_ignoran_own_catalog_y_soportan_json(self):
        sid = sid_for("own-cat")
        tar_idx = make_tar_index(
            self.base, f"narinfo-index-x86_64-{sid}.tar.gz",
            [("1" * 32, "termux-tar-1-x86_64", [])],
            with_own_catalog=True)
        dir_idx = write_index_dir(self.base, "idx-dir", [
            ("2" * 32, "termux-dir-1-x86_64", []),
        ])
        (dir_idx / "own-catalog.tsv").write_text("x\t1\t/y\n")
        json_idx = self.base / "index.json"
        h3 = "3" * 32
        json_idx.write_text(json.dumps({
            "schema": 1,
            "snapshot": sid_for("json-sid"),
            "arch": "x86_64",
            "paths": {
                h3: {
                    "store_path": store_path(h3, "termux-json-1-x86_64"),
                    "url": asset_url(h3),
                    "references": [],
                },
            },
        }), encoding="utf-8")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("1" * 32), asset_key("2" * 32), asset_key(h3),
        ])
        proc = self.run_cli(
            "--index", tar_idx, "--index", dir_idx, "--index", json_idx,
            "--root", store_path("1" * 32, "termux-tar-1-x86_64"),
            "--root", store_path("2" * 32, "termux-dir-1-x86_64"),
            "--snapshot", sid_for("json-sid"), "--assets", inv)
        data = self.parse(proc)
        ignored = data["ignored_entries"]
        self.assertTrue(any(x.endswith(":own-catalog.tsv") for x in ignored))
        self.assertEqual(len(ignored), 2)
        self.assertEqual(
            data["store_paths"][store_path(h3, "termux-json-1-x86_64")]["status"],
            "protected")
        self.assertEqual(data["candidates"], [])

    def test_errores_fail_closed_y_sin_informe(self):
        empty = self.base / "empty"
        empty.mkdir()
        report = self.base / "report.json"
        proc = self.run_cli("--index", empty, "--root",
                            store_path("1" * 32, "x"), "--report", report)
        self.assert_fail_closed(proc, report, "vacío")

        # Índice JSON con clave desconocida.
        bad_json = self.base / "bad.json"
        bad_json.write_text(json.dumps({
            "schema": 1, "paths": {"1" * 32: {
                "StorePath": store_path("1" * 32, "x"),
                "URL": asset_url("1" * 32),
                "campoDesconocido": True,
            }},
        }), encoding="utf-8")
        proc = self.run_cli("--index", bad_json, "--root",
                            store_path("1" * 32, "x"), "--report", report)
        self.assert_fail_closed(proc, report, "claves desconocidas")

        # Narinfo sin StorePath.
        bad_dir = self.base / "bad-dir"
        bad_dir.mkdir()
        (bad_dir / "x.narinfo").write_text(f"URL: {asset_url('x')}\n")
        proc = self.run_cli("--index", bad_dir, "--root",
                            store_path("1" * 32, "x"), "--report", report)
        self.assert_fail_closed(proc, report, "falta StorePath")

        # Tar corrupto.
        bad_tar = self.base / "bad.tar.gz"
        bad_tar.write_bytes(b"no es un tar")
        proc = self.run_cli("--index", bad_tar, "--root",
                            store_path("1" * 32, "x"), "--report", report)
        self.assert_fail_closed(proc, report, "tar ilegible")

        # Índice válido sin raíces.
        idx = write_index_dir(self.base, "idx-current", [
            ("1" * 32, "termux-x-1-x86_64", []),
        ])
        inv = write_assets(self.base / "assets.txt", [asset_key("1" * 32)])
        proc = self.run_cli("--index", idx, "--assets", inv,
                            "--report", report)
        self.assert_fail_closed(proc, report, "sin raíces")

        # Referencia colgante.
        dangling = write_index_dir(self.base, "dangling", [
            ("2" * 32, "termux-a-1-x86_64",
             ["f" * 32 + "-termux-missing-1-x86_64"]),
        ])
        proc = self.run_cli(
            "--index", dangling,
            "--root", store_path("2" * 32, "termux-a-1-x86_64"),
            "--report", report)
        self.assert_fail_closed(proc, report, "referencia sin narinfo")

        # Asset de raíz protegida ausente del inventario.
        empty_inv = self.base / "empty-assets.txt"
        empty_inv.write_text("")
        proc = self.run_cli(
            "--index", idx, "--root", store_path("1" * 32, "termux-x-1-x86_64"),
            "--assets", empty_inv, "--report", report)
        self.assert_fail_closed(proc, report, "assets ausentes")

        # Snapshot sin índice asociado.
        proc = self.run_cli("--index", idx, "--snapshot", sid_for("nope"),
                            "--assets", inv, "--report", report)
        self.assert_fail_closed(proc, report, "sin índice narinfo asociado")

        # Pin con clave desconocida.
        pin_bad = self.base / "pin-bad.json"
        doc = make_pin_doc("bad", {"x86_64": sid_for("whatever")})
        doc["extra"] = 1
        pin_bad.write_text(json.dumps(doc), encoding="utf-8")
        proc = self.run_cli("--index", idx, "--pin", pin_bad,
                            "--assets", inv, "--report", report)
        self.assert_fail_closed(proc, report, "claves desconocidas")

    def test_determinismo_y_reporte_identico(self):
        idx = write_index_dir(self.base, "idx-current", [
            ("4" * 32, "termux-a-1-x86_64", ["5" * 32 + "-termux-b-1-x86_64"]),
            ("5" * 32, "termux-b-1-x86_64", []),
            ("6" * 32, "termux-c-1-x86_64", []),
        ])
        inv = write_assets(self.base / "assets.txt", [
            asset_key("4" * 32), asset_key("5" * 32), asset_key("6" * 32),
            "nar-x86_64-1/z.nar.xz", "nar-x86_64-1/a.nar.xz",
        ])
        args = ["--index", idx,
                "--root", store_path("4" * 32, "termux-a-1-x86_64"),
                "--assets", inv, "--dry-run"]
        proc1 = self.run_cli(*args)
        proc2 = self.run_cli(*args)
        self.assertEqual(proc1.returncode, 0, msg=proc1.stderr)
        self.assertEqual(proc1.stdout, proc2.stdout)
        data = json.loads(proc1.stdout)
        self.assertEqual(
            [c["id"] for c in data["candidates"] if c["kind"] == "nar"],
            [asset_key("6" * 32), "nar-x86_64-1/a.nar.xz",
             "nar-x86_64-1/z.nar.xz"])

    def test_pin_real_m19_protege_assets_y_falta_fail_closed(self):
        pin_path = ROOT / "pins" / "termux-nix-v0.2.1-m19.json"
        pin_doc = json.loads(pin_path.read_text(encoding="utf-8"))
        sid_x = pin_doc["snapshots"]["x86_64"]["snapshot"]
        sid_a = pin_doc["snapshots"]["aarch64"]["snapshot"]
        idx_x = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid_x}", [
                ("1" * 32, "termux-x-1-x86_64", []),
            ])
        idx_a = write_index_dir(
            self.base, f"narinfo-index-aarch64-{sid_a}", [
                ("2" * 32, "termux-a-1-aarch64", []),
            ])
        flake_x = f"catalog-snapshots/flake-x86_64-{sid_x}.tar.gz"
        flake_a = f"catalog-snapshots/flake-aarch64-{sid_a}.tar.gz"
        agg_id = pin_doc["aggregator"]["id"]
        agg_asset = f"catalog-snapshots/termux-multiarch-{agg_id}.tar.gz"
        inv = write_assets(self.base / "assets.txt", [
            asset_key("1" * 32), asset_key("2" * 32),
            flake_x, flake_a, agg_asset,
        ])
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--pin", pin_path, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(data["candidates"], [])
        for asset in (flake_x, flake_a, agg_asset):
            self.assertEqual(data["nars"][asset]["status"], "protected")
            self.assertEqual(
                data["nars"][asset]["protected_by"],
                ["pin:termux-nix-v0.2.1-m19"])

        # Si falta un asset protegido por el pin, fail-closed sin informe.
        inv_missing = write_assets(self.base / "assets-missing.txt", [
            asset_key("1" * 32), asset_key("2" * 32),
            flake_x, flake_a,
        ])
        report = self.base / "report.json"
        proc = self.run_cli(
            "--index", idx_x, "--index", idx_a,
            "--pin", pin_path, "--assets", inv_missing, "--report", report)
        self.assert_fail_closed(proc, report, "assets ausentes")
        self.assertIn("COMPLETO", proc.stderr)
        self.assertIn("catalog-snapshots", proc.stderr)

    def test_pin_solo_agregador_protege_su_asset(self):
        idx = write_index_dir(self.base, "idx-current", [
            ("3" * 32, "termux-root-1-x86_64", []),
        ])
        agg_id = "d" * 64
        pin_path = self.base / "pin-agg.json"
        pin_path.write_text(json.dumps({
            "schema": 1,
            "pin": "solo-agregador",
            "description": "",
            "created": "2026-12-18T00:00:00Z",
            "expires": None,
            "snapshots": {},
            "aggregator": {
                "id": agg_id,
                "sha256": "e" * 64,
                "size": 100,
                "narHash": "sha256-" + "E" * 43 + "=",
                "url": ("https://github.com/o/r/releases/download/"
                        f"catalog-snapshots/termux-multiarch-{agg_id}.tar.gz"),
            },
        }), encoding="utf-8")
        agg_asset = f"catalog-snapshots/termux-multiarch-{agg_id}.tar.gz"
        inv = write_assets(self.base / "assets.txt", [
            asset_key("3" * 32), agg_asset,
        ])
        proc = self.run_cli(
            "--index", idx,
            "--root", store_path("3" * 32, "termux-root-1-x86_64"),
            "--pin", pin_path, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(data["candidates"], [])
        self.assertEqual(data["nars"][agg_asset]["status"], "protected")
        self.assertEqual(data["nars"][agg_asset]["protected_by"],
                         ["pin:solo-agregador"])

    def test_snapshot_json_protege_assets_declarados(self):
        sid = sid_for("snap-assets")
        idx = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid}", [
                ("4" * 32, "termux-s-1-x86_64", []),
            ])
        snap_doc = self.base / "snapshots-x86_64.json"
        snap_doc.write_text(json.dumps({
            "schema": 1, "arch": "x86_64", "retention": 20, "note": "",
            "pins": [], "aggregators": [],
            "snapshots": [{
                "snapshot": sid, "arch": "x86_64",
                "generated": "2026-12-18T00:00:00Z",
                "components": {},
                "assets": {
                    "snapshot.json": f"snapshot-x86_64-{sid}.json",
                    "narinfo-index": f"narinfo-index-{sid}.tar.gz",
                },
            }],
        }), encoding="utf-8")
        snap_asset = f"catalog-snapshots/snapshot-x86_64-{sid}.json"
        narinfo_asset = (
            f"catalog-snapshots/narinfo-index-{sid}.tar.gz")
        inv = write_assets(self.base / "assets.txt", [
            asset_key("4" * 32), snap_asset, narinfo_asset,
        ])
        proc = self.run_cli(
            "--index", idx, "--snapshot", snap_doc, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(data["candidates"], [])
        for asset in (snap_asset, narinfo_asset):
            self.assertEqual(data["nars"][asset]["status"], "protected")
            self.assertEqual(data["nars"][asset]["protected_by"],
                             [f"snapshot:{sid}"])

    def test_tar_truncado_y_bomba_comprimida_fallan_controlado(self):
        idx = make_tar_index(
            self.base, "narinfo-index-x86_64-" + sid_for("trunc") + ".tar.gz",
            [("5" * 32, "termux-t-1-x86_64", [])])
        raw = idx.read_bytes()
        idx.write_bytes(raw[: len(raw) // 2])
        report = self.base / "report.json"
        proc = self.run_cli(
            "--index", idx,
            "--root", store_path("5" * 32, "termux-t-1-x86_64"),
            "--report", report)
        self.assert_fail_closed(proc, report, "tar ilegible")
        self.assertIn("cache-reachability: ERROR", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

        # Bomba: cabecera tar que declara 200 MiB con cuerpo ausente; debe
        # fallar por límite antes de leer/descomprimir.
        bomb = self.base / "bomb.tar.gz"
        ti = tarfile.TarInfo("bomb.narinfo")
        ti.size = 200 * 1024 * 1024
        bomb.write_bytes(gzip.compress(ti.tobuf(tarfile.USTAR_FORMAT)))
        start = time.monotonic()
        proc = self.run_cli(
            "--index", bomb,
            "--root", store_path("6" * 32, "termux-b-1-x86_64"),
            "--report", report)
        elapsed = time.monotonic() - start
        self.assert_fail_closed(proc, report, "excede el límite")
        self.assertIn("cache-reachability: ERROR", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertLess(elapsed, 5.0)

    def test_lockfile_anidado_profundo_controlado(self):
        sid = sid_for("deep")
        idx = write_index_dir(
            self.base, f"narinfo-index-x86_64-{sid}", [
                ("7" * 32, "termux-deep-1-x86_64", []),
            ])
        inv = write_assets(self.base / "assets.txt", [asset_key("7" * 32)])
        # Anidamiento moderado: el recorrido iterativo encuentra el snapshot.
        nested = {"snapshot": sid}
        for _ in range(150):
            nested = {"x": nested}
        locked_ok = self.base / "locked-ok.json"
        locked_ok.write_text(json.dumps({
            "nodes": {"root": {"deep": nested}},
            "root": "root", "version": 7,
        }), encoding="utf-8")
        proc = self.run_cli(
            "--index", idx, "--lockfile", locked_ok, "--assets", inv)
        data = self.parse(proc)
        self.assertEqual(
            data["store_paths"][store_path("7" * 32, "termux-deep-1-x86_64")]["status"],
            "protected")

        # Anidamiento extremo: error controlado rc=2, sin traceback.
        depth = 3000
        body = ('{"nodes":{"root":' + '{"x":' * depth
                + '{"snapshot":"' + sid + '"}' + '}' * depth
                + '},"root":"root","version":7}')
        locked_bad = self.base / "locked-bad.json"
        locked_bad.write_text(body, encoding="utf-8")
        report = self.base / "report.json"
        proc = self.run_cli(
            "--index", idx, "--lockfile", locked_bad,
            "--assets", inv, "--report", report)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("cache-reachability: ERROR", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn('"candidates"', proc.stdout)
        self.assertFalse(report.exists())

    def test_tar_plano_y_pax_gnu_legitimos_siguen_funcionando(self):
        h_plain = "a" * 32
        plain_data = (
            f"StorePath: {store_path(h_plain, 'termux-plain-1-x86_64')}\n"
            f"URL: {asset_url(h_plain)}\n"
            "References: \n"
        ).encode()
        plain_tar = self.base / "plain.tar"
        with tarfile.open(plain_tar, "w") as tf:
            ti = tarfile.TarInfo(f"{h_plain}.narinfo")
            ti.size = len(plain_data)
            tf.addfile(ti, io.BytesIO(plain_data))
        inv = write_assets(self.base / "assets-plain.txt",
                           [asset_key(h_plain)])
        data = self.parse(self.run_cli(
            "--index", plain_tar,
            "--root", store_path(h_plain, "termux-plain-1-x86_64"),
            "--assets", inv))
        self.assertEqual(
            data["store_paths"][store_path(
                h_plain, "termux-plain-1-x86_64")]["status"],
            "protected")

        cases = [
            (tarfile.PAX_FORMAT, "pax-legit.tar.gz", "b" * 32, b"x"),
            (tarfile.GNU_FORMAT, "gnu-legit.tgz", "c" * 32, b"L"),
        ]
        for fmt, name, h, expected_type in cases:
            path = make_special_legit_tar(
                self.base, name, h, fmt)
            with gzip.open(path, "rb") as gz:
                first_header = gz.read(512)
            self.assertEqual(first_header[156:157], expected_type,
                             msg=f"{name} no generó cabecera {expected_type!r}")
            inv = write_assets(
                self.base / f"assets-{name}.txt", [asset_key(h)])
            data = self.parse(self.run_cli(
                "--index", path,
                "--root", store_path(h, "termux-special-1-x86_64"),
                "--assets", inv))
            self.assertEqual(
                data["store_paths"][store_path(
                    h, "termux-special-1-x86_64")]["status"],
                "protected")
            self.assertEqual(data["candidates"], [])

    def test_pax_y_gnu_50mib_bloqueados_antes_de_leer(self):
        for kind, suffix, expected_type in (
                ("pax", ".tar.gz", b"x"), ("gnu", ".tgz", b"L")):
            bomb = self.base / f"{kind}-bomb{suffix}"
            write_special_bomb(bomb, kind, 50 * 1024 * 1024)
            self.assertLess(bomb.stat().st_size, 200_000)
            with gzip.open(bomb, "rb") as gz:
                first_header = gz.read(512)
            self.assertEqual(first_header[156:157], expected_type)
            report = self.base / f"report-{kind}.json"
            start = time.monotonic()
            proc = self.run_cli(
                "--index", bomb,
                "--root", store_path("9" * 32, "termux-x-1-x86_64"),
                "--report", report, timeout=2.0)
            elapsed = time.monotonic() - start
            self.assertEqual(proc.returncode, 2,
                             msg=f"{kind}: {proc.stderr}")
            self.assertIn("cache-reachability: ERROR", proc.stderr)
            self.assertIn("excede el límite", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse(report.exists())
            self.assertLess(elapsed, 2.0)

    def test_tar_sparse_s_y_pax_sparse_rechazados(self):
        # Tar GNU sparse tipo S (20 MiB) con cadena de extensiones.
        sparse_tar = self.base / "sparse.tar.gz"
        write_sparse_bomb(sparse_tar, 20 * 1024 * 1024)
        with gzip.open(sparse_tar, "rb") as gz:
            first_header = gz.read(512)
        self.assertEqual(first_header[156:157], b"S")
        report = self.base / "report-sparse.json"
        rc, stdout, stderr, elapsed, rss = self.run_cli_measured(
            "--index", sparse_tar,
            "--root", store_path("d" * 32, "termux-x-1-x86_64"),
            "--report", report)
        self.assertEqual(rc, 2, msg=stderr)
        self.assertIn("cache-reachability: ERROR", stderr)
        self.assertIn("miembro tar sparse", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertNotIn('"candidates"', stdout)
        self.assertFalse(report.exists())
        self.assertLess(elapsed, 2.0)
        self.assertLess(rss, MAX_TEST_RSS_KB)

        cases = [
            # PAX GNU.sparse.map gigante (8 MiB, comprimido ~KB): bloqueado
            # por el tope de cabecera especial (64 KiB) antes de leer.
            ("sparse-map-8m.tar.gz",
             [(b"GNU.sparse.map", b"0,1," * (8 * 1024 * 1024 // 4))],
             "excede el límite"),
            # GNU.sparse.map pequeño bajo el tope de cabecera: rechazo de
            # clave sparse en la validación previa (antes de super()).
            ("sparse-map-small.tar.gz",
             [(b"GNU.sparse.map", b"0,1," * (40 * 1024 // 4))],
             "clave sparse"),
            # GNU sparse 1.0: rechazo antes de que tarfile lea su BLOCKSIZE.
            ("sparse-major.tar.gz",
             [(b"GNU.sparse.major", b"1"), (b"GNU.sparse.minor", b"0")],
             "clave sparse"),
            # PAX multi-record (>512) dentro del tope de 64 KiB.
            ("pax-many-records.tar.gz",
             [(b"comment", b"x")] * 513,
             "512 records"),
            # Valor PAX gigante (>16 KiB) dentro del tope de 64 KiB.
            ("pax-giant-value.tar.gz",
             [(b"comment", b"a" * (32 * 1024))],
             "valor PAX"),
        ]
        for name, records, fragment in cases:
            path = self.base / name
            write_pax_tar(path, records)
            report = self.base / f"report-{name}.json"
            rc, stdout, stderr, elapsed, rss = self.run_cli_measured(
                "--index", path,
                "--root", store_path("e" * 32, "termux-x-1-x86_64"),
                "--report", report)
            self.assertEqual(rc, 2, msg=f"{name}: {stderr}")
            self.assertIn("cache-reachability: ERROR", stderr,
                          msg=f"{name}: {stderr}")
            self.assertIn(fragment, stderr, msg=f"{name}: {stderr}")
            self.assertNotIn("Traceback", stderr, msg=name)
            self.assertNotIn('"candidates"', stdout, msg=name)
            self.assertFalse(report.exists(), msg=name)
            self.assertLess(elapsed, 2.0, msg=f"{name}: {elapsed}s")
            self.assertLess(rss, MAX_TEST_RSS_KB,
                            msg=f"{name}: rss={rss}KB")
        self.assertLess(
            (self.base / "sparse-map-8m.tar.gz").stat().st_size, 200_000)

    def test_sin_api_de_borrado_y_dry_run_unico(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for forbidden in ("unlink(", "os.remove", "shutil.rmtree",
                          "rmtree(", "subprocess.", "os.system"):
            self.assertNotIn(forbidden, source)
        idx = write_index_dir(self.base, "idx-current", [
            ("7" * 32, "termux-a-1-x86_64", []),
        ])
        inv = write_assets(self.base / "assets.txt", [asset_key("7" * 32)])
        for flag in ("--delete", "--prune", "--apply", "--remove"):
            proc = self.run_cli(
                "--index", idx,
                "--root", store_path("7" * 32, "termux-a-1-x86_64"),
                "--assets", inv, flag)
            self.assertNotEqual(proc.returncode, 0)
        proc = self.run_cli(
            "--index", idx,
            "--root", store_path("7" * 32, "termux-a-1-x86_64"),
            "--assets", inv, "--dry-run")
        data = self.parse(proc)
        self.assertTrue(data["dry_run"])
        self.assertTrue(data["ok"])
        # Nada en el índice/inventario se borra.
        self.assertTrue((idx / ("7" * 32 + ".narinfo")).is_file())
        self.assertTrue(inv.is_file())


if __name__ == "__main__":
    unittest.main()
