#!/usr/bin/env python3
"""Checkpoint persistente por fuente+arquitectura para pilotos M21.

Prepara los archivos que consume ``build-catalog.sh`` a partir de la
publicación previa (inventario firmado + checkpoint firmado) y del plan de la
fuente, de modo que un lote nuevo:

  * no reconstruye paquetes ya publicados (semilla desde el inventario
    firmado: solo si el outPath reconstruido coincide EXACTAMENTE con el
    storePath publicado y está en el inventario),
  * conserva las entradas previas del checkpoint cuyo path sigue en el
    inventario (si desapareciera del inventario se descarta y se reconstruye),
  * mantiene los fallidos previos (salvo que ya estén hechos),
  * vincula el estado al índice upstream, snapshot, ABI, receta, store-dir y
    revisión del conversor.

El checkpoint en sí (TSV nombre<TAB>output<TAB>arch<TAB>versión<TAB>sha256<TAB>
conv<TAB>deps<TAB>receta<TAB>abi) lo escribe/lee ``catalog-checkpoint.py``;
este script solo lo siembra y valida el estado previo.

Subcomandos:
  seed   escribe catalog-done-<arch>.tsv, catalog-state-<arch>.json y
         catalog-failed-<arch>.tsv en --out-dir (y resumen JSON).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = "/data/data/com.termux/files/usr/nix/store"


class CheckpointError(Exception):
    pass


def load_json(path: Path, what: str) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise CheckpointError(f"no se pudo leer {what} {path}: {exc}") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise CheckpointError(f"JSON inválido en {what} {path}: {exc}") from exc
    if not isinstance(doc, dict):
        raise CheckpointError(f"{what} no es un objeto JSON: {path}")
    return doc


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_failure_policy():
    script = Path(__file__).resolve().with_name("failure-policy.py")
    spec = importlib.util.spec_from_file_location("failure_policy_pilot_ckpt", script)
    if spec is None or spec.loader is None:
        raise CheckpointError(f"no se pudo cargar {script}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_gen_flake():
    script = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake_pilot_ckpt", script)
    if spec is None or spec.loader is None:
        raise CheckpointError(f"no se pudo cargar {script}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def output_hash(store_path: str) -> str:
    base = store_path.rsplit("/", 1)[-1]
    return base.split("-", 1)[0]


def parse_done_lines(text: str, arch: str) -> dict[str, str]:
    """Devuelve nombre -> línea canónica (preserva formato original)."""
    out: dict[str, str] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise CheckpointError(f"checkpoint previo línea {lineno}: formato incompleto")
        name, store_path, row_arch = parts[0], parts[1], parts[2]
        if not name or not store_path.startswith("/"):
            raise CheckpointError(f"checkpoint previo línea {lineno}: campos inválidos")
        if row_arch != arch:
            continue
        if name in out:
            raise CheckpointError(f"checkpoint previo: entrada duplicada {name!r}")
        out[name] = "\t".join(parts)
    return out


def path_backed(store_path: str, inv_paths_list: list) -> bool:
    """True si algún inventario firmado respalda exactamente el store path."""
    h = output_hash(store_path)
    for inv_paths in inv_paths_list:
        if not isinstance(inv_paths, dict):
            continue
        entry = inv_paths.get(h)
        if isinstance(entry, dict) and entry.get("storePath") == store_path:
            return True
    return False


def seed_done_from_inventory(manifest: dict, drvs: dict, arch: str,
                             inv_paths_list: list, converter_rev: str,
                             recipe_version: str, abi: str) -> dict[str, str]:
    """Entradas hechas para paths publicados cuyo outPath coincide exacto.

    ``inv_paths_list`` combina el inventario de la fuente (paths propios) y
    el de main (dependencias ya publicadas en main). Un hash presente con
    otro store path no marca el paquete como hecho.
    """
    if not any(isinstance(x, dict) and x for x in inv_paths_list):
        raise CheckpointError("inventario previo sin paths")
    lines: dict[str, str] = {}
    for name in sorted(manifest):
        pkg = manifest[name]
        info = drvs.get(name)
        if info is None:
            continue
        out_path = info["out_path"]
        if not path_backed(out_path, inv_paths_list):
            continue
        deps = []
        for dep in pkg.get("depends", []):
            di = drvs.get(dep)
            if di is not None:
                deps.append(di["out_path"])
        lines[name] = "\t".join([
            name, out_path, arch, pkg.get("version", ""),
            pkg.get("sha256", ""), converter_rev, " ".join(deps),
            str(recipe_version), abi])
    return lines


def cmd_seed(args: argparse.Namespace) -> int:
    plan = load_json(args.plan, "plan")
    manifest = load_json(args.manifest, "manifiesto")
    arch = args.arch
    if plan.get("schema") != 1:
        raise CheckpointError(f"schema de plan no soportado: {plan.get('schema')!r}")
    if plan.get("arch") != arch:
        raise CheckpointError(
            f"plan de arquitectura {plan.get('arch')!r} != {arch!r}")
    source = plan.get("source")
    if not isinstance(source, str) or not source:
        raise CheckpointError("plan sin source")
    abi = plan.get("abi") or ""
    if not isinstance(abi, str):
        raise CheckpointError("plan con abi inválido")
    index_sha = plan.get("index_sha256")
    snapshot = plan.get("snapshot")
    if not isinstance(index_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", index_sha):
        raise CheckpointError(f"plan con index_sha256 inválido: {index_sha!r}")
    if not isinstance(snapshot, str) or not re.fullmatch(r"[0-9a-f]{64}", snapshot):
        raise CheckpointError(f"plan con snapshot inválido: {snapshot!r}")
    if not manifest or not isinstance(manifest, dict):
        raise CheckpointError("manifiesto vacío o inválido")
    recipe_version = str(args.recipe_version)
    converter_rev = args.converter_rev
    if not converter_rev:
        raise CheckpointError("falta --converter-rev")
    store_dir = args.store_dir or DEFAULT_STORE

    # Estado previo: validar identidad fuente/arquitectura; ABI o receta
    # distintos invalidan la reutilización de entradas (los store paths
    # cambiarían).
    prev_state: dict = {}
    reuse_prev = True
    if args.prev_state and Path(args.prev_state).is_file():
        prev_state = load_json(Path(args.prev_state), "estado previo")
        if prev_state.get("source") and prev_state["source"] != source:
            raise CheckpointError(
                f"estado previo de fuente {prev_state['source']!r} != {source!r}")
        if prev_state.get("arch") and prev_state["arch"] != arch:
            raise CheckpointError(
                f"estado previo de arquitectura {prev_state['arch']!r} != {arch!r}")
        if prev_state.get("abi") and abi and str(prev_state["abi"]) != abi:
            reuse_prev = False
        if prev_state.get("recipe_version") is not None \
                and str(prev_state["recipe_version"]) != recipe_version:
            reuse_prev = False

    # Reconstrucción única del manifiesto: el store path canónico decide si
    # una entrada previa sigue siendo válida para el plan actual.
    gen = load_gen_flake()
    try:
        drvs = gen.reconstruct(manifest, f"{arch}-android")
    except SystemExit as exc:
        raise CheckpointError(f"no se pudo reconstruir el manifiesto: {exc}") from exc

    inventory = None
    inv_paths = None
    if args.inventory:
        inventory = load_json(Path(args.inventory), "inventario previo")
        if inventory.get("arch") != arch:
            raise CheckpointError(
                f"inventario previo de arquitectura {inventory.get('arch')!r} != {arch!r}")
        inv_paths = inventory.get("paths")
        if not isinstance(inv_paths, dict) or not inv_paths:
            raise CheckpointError("inventario previo sin paths")
    upstream_paths_list: list[dict] = []
    upstream_arg = getattr(args, "upstream_inventory", None) or []
    if isinstance(upstream_arg, (str, Path)):
        upstream_arg = [upstream_arg]
    for up_path in upstream_arg:
        up_path = Path(up_path)
        upstream = load_json(up_path, f"inventario upstream ({up_path.name})")
        if upstream.get("arch") != arch:
            raise CheckpointError(
                f"inventario upstream {up_path.name} de arquitectura "
                f"{upstream.get('arch')!r} != {arch!r}")
        up_paths = upstream.get("paths")
        if not isinstance(up_paths, dict) or not up_paths:
            raise CheckpointError(
                f"inventario upstream {up_path.name} sin paths")
        upstream_paths_list.append(up_paths)
    upstream_all = list(upstream_paths_list)

    done: dict[str, str] = {}
    kept_prev = 0
    dropped_prev = 0
    if args.prev_done and Path(args.prev_done).is_file() and reuse_prev:
        raw = parse_done_lines(Path(args.prev_done).read_text(encoding="utf-8"), arch)
        for name, line in raw.items():
            if name not in manifest or name not in drvs:
                dropped_prev += 1
                continue
            store_path = line.split("\t")[1]
            if store_path != drvs[name]["out_path"]:
                # El manifiesto actual reconstruye otro store path (versión,
                # receta o dependencia cambiaron): la entrada previa es de un
                # catálogo anterior y debe volver a construirse.
                dropped_prev += 1
                continue
            if inv_paths is not None or upstream_all:
                if not path_backed(store_path, [inv_paths, *upstream_all]):
                    # Checkpoint dice hecho pero ningún inventario firmado
                    # (fuente, main o fuentes cruzadas) lo respalda: se
                    # descarta y vuelve a pendiente.
                    dropped_prev += 1
                    continue
            done[name] = line
            kept_prev += 1

    seeded = 0
    if inventory is not None or upstream_all:
        fresh = seed_done_from_inventory(manifest, drvs, arch,
                                         [inv_paths, *upstream_all],
                                         converter_rev, recipe_version, abi)
        for name, line in fresh.items():
            if name in done:
                continue
            done[name] = line
            seeded += 1

    # Fallidos previos: se conservan los que siguen en el manifiesto y no
    # están hechos. Se preserva el formato extendido de failure-policy
    # (nombre, first_failed_at, arch, error_class, attempts, next_retry_at,
    # reason) para mantener backoff y contadores entre ejecuciones; las
    # entradas históricas de 3 columnas se conservan tal cual.
    fp = load_failure_policy()
    failed_lines: list[str] = []
    failed_kept = 0
    if args.prev_failed and Path(args.prev_failed).is_file():
        for line in Path(args.prev_failed).read_text(
                encoding="utf-8", errors="replace").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3 or parts[2] != arch:
                continue
            name = parts[0]
            if name in manifest and name not in done:
                entry = fp.parse_failure_line(line)
                if entry is not None:
                    failed_lines.append(fp.format_failure_line(entry))
                    failed_kept += 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    done_path = out_dir / f"catalog-done-{arch}.tsv"
    tmp = done_path.with_name(done_path.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        for name in sorted(done):
            fh.write(done[name] + "\n")
    os.replace(tmp, done_path)

    failed_path = out_dir / f"catalog-failed-{arch}.tsv"
    tmp = failed_path.with_name(failed_path.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        for line in sorted(set(failed_lines)):
            fh.write(line + "\n")
    os.replace(tmp, failed_path)

    state = {
        "format": 3,
        "source": source,
        "arch": arch,
        "abi": abi,
        "recipe_version": recipe_version,
        "store_dir": store_dir,
        "converter_rev": converter_rev,
        "index_sha256": index_sha,
        "upstream_index_sha256": index_sha,
        "snapshot": snapshot,
        "manifest_sha256": sha256_file(Path(args.manifest)),
        "seeded_from_inventory": seeded,
        "kept_from_prev": kept_prev,
    }
    state_path = out_dir / f"catalog-state-{arch}.json"
    tmp = state_path.with_name(state_path.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, state_path)

    pending = sorted(n for n in manifest
                     if n not in done and n not in {l.split("\t")[0] for l in failed_lines})
    summary = {
        "source": source,
        "arch": arch,
        "manifest_packages": len(manifest),
        "done": len(done),
        "seeded_from_inventory": seeded,
        "kept_from_prev": kept_prev,
        "dropped_prev": dropped_prev,
        "failed_kept": failed_kept,
        "pending_estimate": len(pending),
        "reuse_prev": reuse_prev,
        "upstream_inventories": len(upstream_all),
        "upstream_index_sha256": index_sha,
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seed", help="siembra checkpoint desde inventario/previo")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    p.add_argument("--converter-rev", required=True)
    p.add_argument("--store-dir", default=DEFAULT_STORE)
    p.add_argument("--recipe-version", default="1")
    p.add_argument("--inventory", type=Path)
    p.add_argument("--upstream-inventory", type=Path, action="append",
                   default=None,
                   help="inventario firmado upstream (repetible: main y "
                        "fuentes cruzadas); respalda sus deps")
    p.add_argument("--prev-done", type=Path)
    p.add_argument("--prev-state", type=Path)
    p.add_argument("--prev-failed", type=Path)
    p.add_argument("--out-dir", required=True, type=Path)
    p.set_defaults(func=cmd_seed)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except CheckpointError as exc:
        print(f"pilot-checkpoint: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
