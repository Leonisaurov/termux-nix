#!/usr/bin/env python3
"""Genera el flake nativo firmado de UNA fuente opt-in (M21).

Reutiliza el generador del flake de termux-main (`gen-flake.py`) sobre el
manifiesto combinado del piloto (fuente + cierre transitivo de main ya
construido), con el `catalog.tsv` por fuente como filtro de coincidencia
exacta de store paths. El resultado es un tarball `termux-<src>-flake.tar.gz`
con flake.nix + flake.lock + packages.tsv + catalog.json, firmado con la
clave de metadatos del catálogo.

El cliente (`pkg update`) lo verifica fail-closed (firma Ed25519 y
coherencia packages.tsv <-> catalog-<arch>.tsv) y lo instala en
$CONF_DIR/repos/<id>/termux-flake/, registrándolo como flake indirecto
`termux-<src>` en flake-registry.json. A partir de ahí:

  nix search termux-x11 xeyes
  nix build  termux-x11#xeyes
  nix run    termux-x11#xeyes
  nix shell  termux-x11#xeyes
  nix develop / nix profile add termux-x11#xeyes

funcionan sin pasar por el wrapper `pkg FUENTE#PAQUETE`.

flakes sin inputs externos: el flake generado no declara inputs, así que
`nix flake lock` lo bloquea offline y el lock es reproducible (mismo
contenido + mismo narHash). Si el generador dejara un lock previo, se
regenera siempre.

Uso:
  gen-source-flake.py --source termux-x11 --arch x86_64 \
    --packages-json manifest/packages.json \
    --catalog-tsv repos/termux-x11/catalog-x86_64.tsv \
    --out-dir out/source-flake --key-file meta.key \
    [--nix /path/a/nix] [--no-lock]
"""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


def die(msg: str) -> None:
    print(f"gen-source-flake: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, **kw)


def make_lock(flake_dir: Path, nix: str | None = None) -> dict:
    """Escribe flake.lock determinista para un flake SIN inputs.

    El flake generado por gen-flake.py no declara `inputs`, así que su
    lock es trivial y no depende de red ni del entorno: mismo formato
    que construye `main` en remote_flake_lib.py (version 7, nodo root
    sin inputs). No se invoca `nix flake lock`: en el runner de CI ese
    comando retorna 0 sin materializar el lock en el directorio pasado
    como argumento (runs 50573671881/50573865136), y depender de su
    ubicación exacta es frágil. Si un día el flake declarara inputs,
    este lock dejaría de ser válido y habría que volver a `nix flake lock`.
    """
    if not (flake_dir / "flake.nix").is_file():
        die("make_lock: falta flake.nix en el directorio del flake")
    lock = {
        "nodes": {"root": {"inputs": {}}},
        "root": "root",
        "version": 7,
    }
    text = json.dumps(lock, indent=2, sort_keys=True) + "\n"
    (flake_dir / "flake.lock").write_text(text, encoding="utf-8")
    # Verificación: el lock escrito debe parsear y ser el esperado.
    back = json.loads((flake_dir / "flake.lock").read_text(encoding="utf-8"))
    if back != lock:
        die("make_lock: flake.lock escrito no coincide con el esperado")
    return lock


def sign(key: Path, target: Path) -> Path:
    script = ROOT / "scripts" / "sign-metadata.sh"
    r = run(["bash", str(script), str(key), str(target)])
    if r.returncode != 0:
        die(f"firmado de {target.name} falló: {r.stderr.strip()[-300:]}")
    return Path(str(target) + ".sig")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="id de la fuente (termux-<src>)")
    ap.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    ap.add_argument("--packages-json", required=True, type=Path,
                    help="manifiesto combinado del piloto (packages.json)")
    ap.add_argument("--catalog-tsv", required=True, type=Path,
                    help="catalog-<arch>.tsv por fuente (filtro exacto)")
    ap.add_argument("--out-dir", required=True, type=Path,
                    help="directorio del flake (se crea limpio)")
    ap.add_argument("--key-file", type=Path, default=None,
                    help="clave privada Ed25519 de metadatos (firma el tarball)")
    ap.add_argument("--nix", default=None, help="ruta al binario nix (default: PATH)")
    ap.add_argument("--no-lock", action="store_true",
                    help="no generar flake.lock (solo tests ligeros sin Nix)")
    ap.add_argument("--generated", default=None)
    args = ap.parse_args(argv)

    src = args.source
    if not src.startswith("termux-") or src == "termux-main":
        die(f"--source debe ser una fuente opt-in termux-<src>, no {src!r}")
    if not args.packages_json.is_file():
        die(f"no existe el manifiesto combinado: {args.packages_json}")
    if not args.catalog_tsv.is_file():
        die(f"no existe el catálogo por fuente: {args.catalog_tsv}")

    out_dir = args.out_dir
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    # El manifiesto combinado del piloto (multirepo-catalog.py) no trae los
    # campos que gen-flake.py reconstruye (pname/arch/system): se adapta en
    # un packages.json efímero SIN tocar la receta v1 (mismos url/sha256/
    # depends => mêmes outPaths que publica el catálogo por fuente).
    # El manifiesto combinado se pasa COMPLETO (con las deps de main):
    # gen-flake.py --source-flake expone solo los attrs de la fuente y
    # materializa las deps de main como extDeps (.drv), sin vaciar el
    # flake por fuente (run 50572500371).
    adapted = _adapt_manifest(args.packages_json, args.arch, out_dir.parent)
    gen = ROOT / "scripts" / "gen-flake.py"
    cmd = [sys.executable, str(gen),
           "--packages-json", str(adapted),
           "--arch", args.arch,
           "--catalog-tsv", str(args.catalog_tsv),
           "--out-dir", str(out_dir),
           "--source-flake"]
    if args.generated:
        cmd += ["--generated", args.generated]
    r = run(cmd)
    if r.returncode != 0:
        die(f"gen-flake falló (rc={r.returncode}):\n{r.stderr[-1500:]}")

    # packages.tsv debe coincidir EXACTAMENTE con el catálogo por fuente:
    # gen-flake omite lo que no coincide con --catalog-tsv, así que un flake
    # parcial es un error, no un piloto '
    tsv = out_dir / "packages.tsv"
    flake_paths: dict[str, str] = {}
    if tsv.is_file():
        for line in tsv.read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            if len(f) >= 3:
                flake_paths[f[0]] = f[2]
    cat_paths: dict[str, str] = {}
    for line in args.catalog_tsv.read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        if len(f) >= 3:
            cat_paths[f[0]] = f[2]
    if not flake_paths:
        die("el flake generado no expone ningún paquete del catálogo por fuente")
    bad = sorted(k for k, v in flake_paths.items() if cat_paths.get(k) != v)
    missing = sorted(set(cat_paths) - set(flake_paths))
    if bad:
        die(f"packages.tsv incoherente con el catálogo en: {', '.join(bad[:8])}")
    if missing:
        die(f"el flake omite paquetes del catálogo por fuente: {', '.join(missing[:8])}…")
    # Fail-closed en lotes parciales: un paquete expuesto no puede depender de
    # otro paquete de la MISMA fuente que aún no está en el catálogo (no
    # tendría narinfo publicado). Las deps de termux-main van como extDeps y
    # se publican en la binary cache de main.
    manifest_doc = json.loads(args.packages_json.read_text(encoding="utf-8"))
    source_names = {
        n for n, p in manifest_doc.items()
        if isinstance(p, dict) and p.get("repo") == src
    }
    unpublished_deps: list[str] = []
    for name in sorted(flake_paths):
        pkg = manifest_doc.get(name) or {}
        for dep in pkg.get("depends", []):
            if dep == name:
                continue
            if dep in source_names and dep not in flake_paths:
                unpublished_deps.append(f"{name}->{dep}")
    if unpublished_deps:
        die("paquetes expuestos con dependencia de la fuente no publicada: "
            + ", ".join(unpublished_deps[:8]))

    if not (out_dir / "flake.nix").is_file():
        die("gen-flake no creó flake.nix")

    lock_info: dict = {}
    if not args.no_lock:
        # Sin inputs: lock determinista en Python (ver make_lock). Ya no
        # se requiere binario nix; --nix se acepta por compatibilidad.
        lock = make_lock(out_dir, args.nix)
        lock_info = {"version": lock.get("version"), "root": lock.get("root")}

    # Tarball reproducible (orden fijo, mtime 0): mismo contenido => mismo
    # sha256 y mismo narHash en cliente. El gzip se escribe con mtime=0 y
    # sin nombre interno: `tarfile.open(..., "w:gz")` mete el mtime actual
    # en la cabecera gzip y el tarball cambiaba entre ejecuciones
    # (test_genera_tarball_reproducible intermitente).
    tar_name = f"termux-{src.removeprefix('termux-')}-flake.tar.gz"
    tar_path = out_dir.parent / tar_name
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    with open(tar_path, "wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
            with tarfile.open(fileobj=gz, mode="w",
                              format=tarfile.PAX_FORMAT) as tf:
                for p in sorted(q for q in out_dir.rglob("*") if q.is_file()):
                    info = tf.gettarinfo(str(p),
                                         arcname=str(p.relative_to(out_dir)))
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    with open(p, "rb") as fh:
                        tf.addfile(info, fh)

    sig = None
    if args.key_file:
        sig = sign(args.key_file, tar_path)

    report = {
        "schema": 1,
        "source": src,
        "arch": args.arch,
        "flake_tar": tar_name,
        "flake_tar_sha256": _sha256(tar_path),
        "signed": bool(sig),
        "packages": len(flake_paths),
        "names": sorted(flake_paths),
        "lock": lock_info,
    }
    (out_dir / "source-flake.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _adapt_manifest(src: Path, arch: str, workdir: Path) -> Path:
    """Convierte el manifiesto del conversor M21 al formato que espera
    gen-flake.py (pname/arch/system + url/sha256/depends intactos)."""
    data = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        die(f"manifiesto vacío o inválido: {src}")
    out: dict[str, dict] = {}
    for name, pkg in sorted(data.items()):
        if not isinstance(pkg, dict):
            die(f"{src}: paquete {name!r} no es un objeto")
        # Si ya trae el formato de gen-flake, se respeta tal cual.
        if pkg.get("pname") and pkg.get("arch"):
            out[name] = dict(pkg)
            continue
        missing = [k for k in ("version", "url", "sha256") if not pkg.get(k)]
        if missing:
            die(f"{src}: paquete {name!r} sin campos obligatorios {missing}")
        entry = dict(pkg)
        entry["pname"] = pkg.get("name") or name
        entry["arch"] = pkg.get("arch") or arch
        entry.setdefault("system", f"{arch}-android")
        out[name] = entry
    dst = workdir / ".adapted-packages.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    return dst


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
