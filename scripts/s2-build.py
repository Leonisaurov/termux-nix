#!/usr/bin/env python3
"""Builder determinista de una derivación S2 a partir de un store path S1.

Se ejecuta dentro del builder de la derivación S2 (en un runner Linux con el
prefijo Termux falso) con ``python3`` del host. NO ejecuta binarios Termux:
copia el store path origen, invoca el adaptador versionado ``s2-adapt.py``
(con ``classify-autonomy.py`` materializados como input sources de la
derivación) usando el ``patchelf`` fijado por ``--patchelf`` y
``--host-tool-pin`` (ruta absoluta y versión verificadas; nunca ``auto`` ni
``PATH``), y copia el resultado a ``--out`` con normalización determinista:

- permisos: directorios 0555; ficheros 0444 o 0555 si eran ejecutables;
- mtimes fijos (1 s tras epoch, sin timestamps en metadatos);
- orden de recorrido ordenado por nombre;
- añade a ``nix-support/termux-s2`` las líneas de procedencia del builder
  (``builder``, ``recipe_attr``, ``recipe_origin``, ``result_class``).

No modifica el origen: ``s2-adapt.py`` valida el manifiesto SHA-256 antes y
después de adaptar. En ``--text-map``/``--map``/``--interpreter`` el token
``@OUT@`` se sustituye por el store path de salida (``--out``), de modo que una
receta declarativa puede reescribir ``$PREFIX`` a su propio output sin conocer
el hash de antemano.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

BUILDER_ID = "s2-package-v1"
HOST_TOOL_PIN_REQUIRED = ("name", "version", "artifactUrl", "artifactSha256",
                          "binarySha256", "path")


class BuildError(Exception):
    """Error de construcción (se reporta limpio, sin traceback)."""


def _replace_out(values: list[str], out_path: str) -> list[str]:
    return [value.replace("@OUT@", out_path) for value in values]


def _copy_normalized(src: Path, dst: Path, metadata_extra: list[str]) -> None:
    if dst.exists():
        raise BuildError(f"el destino ya existe: {dst}")
    if not src.is_dir():
        raise BuildError(f"el árbol adaptado no es un directorio: {src}")
    dst.mkdir(parents=True, mode=0o755)
    dirs: list[Path] = []

    def walk(sdir: Path, ddir: Path) -> None:
        dirs.append(ddir)
        try:
            entries = sorted(os.scandir(sdir), key=lambda e: e.name)
        except OSError as exc:
            raise BuildError(f"no se pudo leer {sdir}: {exc}") from exc
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError as exc:
                raise BuildError(f"no se pudo inspeccionar {entry.path}: {exc}") from exc
            target = ddir / entry.name
            if stat.S_ISLNK(st.st_mode):
                link_target = os.readlink(entry.path)
                os.symlink(link_target, target)
            elif stat.S_ISDIR(st.st_mode):
                target.mkdir(mode=0o755)
                walk(Path(entry.path), target)
            elif stat.S_ISREG(st.st_mode):
                try:
                    shutil.copyfile(entry.path, target)
                except OSError as exc:
                    raise BuildError(f"no se pudo copiar {entry.path}: {exc}") from exc
                mode = 0o555 if (stat.S_IMODE(st.st_mode) & 0o111) else 0o444
                os.chmod(target, mode)
            else:
                raise BuildError(
                    f"tipo de fichero no soportado en el payload: {entry.path}")

    walk(src, dst)

    meta_path = dst / "nix-support" / "termux-s2"
    if not meta_path.is_file():
        raise BuildError("el árbol adaptado no contiene nix-support/termux-s2")
    base_lines = meta_path.read_text(encoding="utf-8").splitlines()
    managed = ("builder=", "recipe_attr=", "recipe_origin=", "result_class=",
               "host_tool.")
    base_lines = [line for line in base_lines if not line.startswith(managed)]
    os.chmod(meta_path, 0o644)
    meta_path.write_text("\n".join(base_lines + metadata_extra) + "\n",
                         encoding="utf-8")

    epoch_ns = 1_000_000_000
    # Ficheros y symlinks primero; directorios en orden inverso para que sus
    # mtimes no cambien al escribir hijos.
    for dirpath, _dirnames, filenames in os.walk(dst, topdown=True,
                                                 followlinks=False):
        parent = Path(dirpath)
        for name in sorted(filenames):
            fp = parent / name
            try:
                st = os.lstat(fp)
            except OSError as exc:
                raise BuildError(f"no se pudo normalizar {fp}: {exc}") from exc
            if stat.S_ISLNK(st.st_mode):
                try:
                    os.utime(fp, ns=(epoch_ns, epoch_ns), follow_symlinks=False)
                except OSError:
                    pass
                continue
            mode = 0o555 if (stat.S_IMODE(st.st_mode) & 0o111) else 0o444
            os.chmod(fp, mode)
            os.utime(fp, ns=(epoch_ns, epoch_ns))
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        os.chmod(d, 0o555)
        try:
            os.utime(d, ns=(epoch_ns, epoch_ns))
        except OSError as exc:
            raise BuildError(f"no se pudo normalizar el directorio {d}: {exc}") from exc


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_host_tool_pins(paths: list[Path]) -> dict[str, dict]:
    pins: dict[str, dict] = {}
    for raw_path in paths:
        path = Path(raw_path)
        if not path.is_file():
            raise BuildError(f"--host-tool-pin inexistente: {path}")
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BuildError(f"pin de hostTool no UTF-8 ({path}): {exc}") from exc
        fields: dict[str, str] = {}
        for line in text.splitlines():
            if not line:
                continue
            if "=" not in line:
                raise BuildError(f"pin de hostTool inválido en {path}: {line!r}")
            key, value = line.split("=", 1)
            if key in fields:
                raise BuildError(f"pin de hostTool con clave duplicada {key!r}")
            fields[key] = value
        if fields.get("schema") != "1":
            raise BuildError(f"pin de hostTool schema no soportado en {path}")
        for key in HOST_TOOL_PIN_REQUIRED:
            if not fields.get(key):
                raise BuildError(f"pin de hostTool sin {key}= en {path}")
        name = fields["name"]
        if name in pins:
            raise BuildError(f"pin de hostTool duplicado: {name!r}")
        fields["pinPath"] = str(path)
        fields["pinSha256"] = hashlib.sha256(raw).hexdigest()
        pins[name] = fields
    return pins


def run_adapt(origin: Path, out: Path, *, prefix: str, adapt_script: Path,
              classify_script: Path, patchelf: str | None,
              closure_libs: list[str], rpath_mode: str, maps: list[str],
              interpreters: dict[str, str], text_maps: list[str],
              wraps: list[str], shebang_max: int, recipe_attr: str,
              recipe_origin: str, builder_id: str,
              host_tool_pins: list[Path] | None = None,
              patchelf_version: str | None = None,
              patchelf_artifact_sha256: str | None = None,
              patchelf_binary_sha256: str | None = None
              ) -> tuple[dict, dict[str, dict]]:
    if not origin.is_dir():
        raise BuildError(f"--origin inexistente o no es directorio: {origin}")
    if not adapt_script.is_file():
        raise BuildError(f"--adapt-script inexistente: {adapt_script}")
    if not classify_script.is_file():
        raise BuildError(f"--classify-script inexistente: {classify_script}")
    pins = _load_host_tool_pins(list(host_tool_pins or []))
    if patchelf == "auto":
        raise BuildError(
            "--patchelf no admite 'auto': la herramienta debe ir fijada por "
            "ruta absoluta y --host-tool-pin")
    if patchelf is not None and not patchelf.startswith("/"):
        raise BuildError(
            f"--patchelf debe ser ruta absoluta fijada: {patchelf!r}")
    if "patchelf" in pins:
        pin = pins["patchelf"]
        if patchelf_version is not None and patchelf_version != pin["version"]:
            raise BuildError(
                f"--patchelf-version {patchelf_version!r} != pin "
                f"{pin['version']!r}")
        if patchelf_artifact_sha256 is not None \
                and patchelf_artifact_sha256 != pin["artifactSha256"]:
            raise BuildError(
                "--patchelf-artifact-sha256 no coincide con el pin")
        if patchelf_binary_sha256 is not None \
                and patchelf_binary_sha256 != pin["binarySha256"]:
            raise BuildError(
                "--patchelf-binary-sha256 no coincide con el pin")
        if not pin["path"].startswith("/"):
            raise BuildError(
                f"hostTool patchelf.path debe ser absoluto: {pin['path']!r}")
        if patchelf is not None and patchelf != pin["path"]:
            raise BuildError(
                f"--patchelf {patchelf!r} != path fijado en pin "
                f"{pin['path']!r}")
        patchelf = pin["path"]
    if patchelf is not None:
        if not (Path(patchelf).is_file() and os.access(patchelf, os.X_OK)):
            raise BuildError(f"--patchelf no ejecutable: {patchelf}")
        if "patchelf" not in pins:
            raise BuildError(
                "--patchelf requiere --host-tool-pin con la identidad fijada")
        pin = pins["patchelf"]
        actual_binary_sha = _sha256_file(Path(patchelf))
        if actual_binary_sha != pin["binarySha256"]:
            raise BuildError(
                f"sha256 del binario patchelf {patchelf} = {actual_binary_sha} "
                f"!= binarySha256 fijado {pin['binarySha256']}")
        try:
            proc = subprocess.run([patchelf, "--version"], capture_output=True,
                                  text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BuildError(f"no se pudo ejecutar {patchelf} --version: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise BuildError(
                f"{patchelf} --version falló (rc={proc.returncode}): "
                f"{detail.splitlines()[-1] if detail else 'sin detalle'}")
        version_lines = (proc.stdout or proc.stderr or "").strip().splitlines()
        got = version_lines[0].strip() if version_lines else ""
        expected = f"patchelf {pin['version']}"
        if got != expected:
            raise BuildError(
                f"patchelf {patchelf} reporta {got!r}; la receta fija "
                f"{expected!r}")
        pin["binarySha256Actual"] = actual_binary_sha

    out_abs = str(out)
    maps = _replace_out(maps, out_abs)
    text_maps = _replace_out(text_maps, out_abs)
    interpreters = {k: v.replace("@OUT@", out_abs)
                    for k, v in interpreters.items()}

    out_existed_before = out.exists()
    try:
        with tempfile.TemporaryDirectory(prefix="s2-build-") as tmp_str:
            tmp = Path(tmp_str)
            scripts = tmp / "scripts"
            scripts.mkdir()
            adapt_copy = scripts / "s2-adapt.py"
            classify_copy = scripts / "classify-autonomy.py"
            shutil.copyfile(adapt_script, adapt_copy)
            shutil.copyfile(classify_script, classify_copy)
            stage_parent = tmp / "stage"
            stage_parent.mkdir()
            result_json = tmp / "adapt-result.json"

            cmd = [sys.executable, str(adapt_copy),
                   "--root", str(origin),
                   "--prefix", prefix,
                   "--stage-parent", str(stage_parent),
                   "--out", str(result_json),
                   "--json",
                   "--rpath-mode", rpath_mode,
                   "--shebang-max", str(shebang_max)]
            for lib in closure_libs:
                cmd += ["--closure-lib", lib]
            if patchelf:
                cmd += ["--patchelf", patchelf]
            for entry in maps:
                cmd += ["--map", entry]
            for name in sorted(interpreters):
                cmd += ["--interpreter", f"{name}={interpreters[name]}"]
            for entry in text_maps:
                cmd += ["--text-map", entry]
            for rel in wraps:
                cmd += ["--wrap", rel]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True,
                                      timeout=1800)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise BuildError(f"no se pudo ejecutar s2-adapt.py: {exc}") from exc
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                raise BuildError(
                    f"s2-adapt.py falló (rc={proc.returncode}): "
                    f"{detail.splitlines()[-1] if detail else 'sin detalle'}")
            try:
                doc = json.loads(result_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise BuildError(f"resultado de s2-adapt.py ilegible: {exc}") from exc
            adapted = Path(doc.get("newPath", ""))
            if not adapted.is_dir():
                raise BuildError(
                    f"s2-adapt.py no devolvió un staging válido: {adapted}")
            try:
                adapted.resolve().relative_to(stage_parent.resolve())
            except ValueError as exc:
                raise BuildError(
                    f"el staging adaptado escapa de --stage-parent: {adapted}") from exc

            extra_meta = [
                f"builder={builder_id}",
                f"recipe_attr={recipe_attr}",
                f"recipe_origin={recipe_origin}",
                f"result_class={doc.get('resultClass', '')}",
            ]
            for name in sorted(pins):
                pin = pins[name]
                extra_meta += [
                    f"host_tool.{name}.version={pin['version']}",
                    f"host_tool.{name}.artifact_url={pin['artifactUrl']}",
                    f"host_tool.{name}.artifact_sha256={pin['artifactSha256']}",
                    f"host_tool.{name}.binary_sha256={pin['binarySha256']}",
                    f"host_tool.{name}.path={pin['path']}",
                    f"host_tool.{name}.pin_sha256={pin['pinSha256']}",
                ]
            _copy_normalized(adapted, out, extra_meta)
            return doc, pins
    except Exception:
        if not out_existed_before and out.exists():
            shutil.rmtree(out, ignore_errors=True)
        raise


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Construye una salida S2 determinista desde un store S1")
    ap.add_argument("--origin", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--prefix", default="/data/data/com.termux/files/usr")
    ap.add_argument("--adapt-script", type=Path, required=True)
    ap.add_argument("--classify-script", type=Path, required=True)
    ap.add_argument("--patchelf", default=None,
                    help="ruta absoluta a patchelf fijado (requiere --host-tool-pin)")
    ap.add_argument("--host-tool-pin", dest="host_tool_pins", action="append",
                    default=[], metavar="PATH",
                    help="pin de hostTool materializado como inputSrc (repetible)")
    ap.add_argument("--patchelf-version", default=None,
                    help="versión exacta de patchelf declarada en el .drv")
    ap.add_argument("--patchelf-artifact-sha256", default=None,
                    help="sha256 del artefacto/tarball de patchelf declarado en el .drv")
    ap.add_argument("--patchelf-binary-sha256", default=None,
                    help="sha256 del binario patchelf declarado en el .drv")
    ap.add_argument("--closure-lib", dest="closure_libs", action="append",
                    default=[])
    ap.add_argument("--rpath-mode", choices=("auto", "origin", "closure"),
                    default="auto")
    ap.add_argument("--map", dest="maps", action="append", default=[])
    ap.add_argument("--interpreter", dest="interpreters", action="append",
                    default=[], metavar="NAME=STORE")
    ap.add_argument("--text-map", dest="text_maps", action="append", default=[])
    ap.add_argument("--wrap", dest="wraps", action="append", default=[])
    ap.add_argument("--shebang-max", type=int, default=255)
    ap.add_argument("--recipe-attr", default="")
    ap.add_argument("--recipe-origin", default="")
    ap.add_argument("--builder-id", default=BUILDER_ID)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        interpreters: dict[str, str] = {}
        for item in args.interpreters:
            if "=" not in item:
                raise BuildError(
                    f"--interpreter espera NAME=STORE, recibido: {item!r}")
            name, store_path = item.split("=", 1)
            if not name or not store_path or name in interpreters:
                raise BuildError(f"--interpreter inválido o duplicado: {item!r}")
            interpreters[name] = store_path
        doc, pins = run_adapt(
            origin=Path(os.path.abspath(str(args.origin))),
            out=Path(os.path.abspath(str(args.out))),
            prefix=args.prefix,
            adapt_script=Path(args.adapt_script),
            classify_script=Path(args.classify_script),
            patchelf=args.patchelf,
            closure_libs=list(args.closure_libs),
            rpath_mode=args.rpath_mode,
            maps=list(args.maps),
            interpreters=interpreters,
            text_maps=list(args.text_maps),
            wraps=list(args.wraps),
            shebang_max=args.shebang_max,
            recipe_attr=args.recipe_attr,
            recipe_origin=args.recipe_origin,
            builder_id=args.builder_id,
            host_tool_pins=[Path(p) for p in args.host_tool_pins],
            patchelf_version=args.patchelf_version,
            patchelf_artifact_sha256=args.patchelf_artifact_sha256,
            patchelf_binary_sha256=args.patchelf_binary_sha256,
        )
        print(json.dumps({
            "schema": 1,
            "node": "s2-build",
            "builder": args.builder_id,
            "origin": doc.get("origin"),
            "originClass": doc.get("originClass"),
            "resultClass": doc.get("resultClass"),
            "transforms": len(doc.get("transforms", [])),
            "hostTools": [
                {
                    "name": name,
                    "version": pins[name]["version"],
                    "artifactSha256": pins[name]["artifactSha256"],
                    "binarySha256": pins[name]["binarySha256"],
                    "path": pins[name]["path"],
                    "pinSha256": pins[name]["pinSha256"],
                    "binarySha256Actual": pins[name].get("binarySha256Actual", ""),
                }
                for name in sorted(pins)
            ],
        }, sort_keys=True), file=sys.stderr)
        return 0
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
