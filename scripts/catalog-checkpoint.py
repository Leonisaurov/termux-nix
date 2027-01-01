#!/usr/bin/env python3
"""Checkpoint incremental del catálogo Termux→Nix.

El checkpoint antiguo (nombre, store path, arch) solo evitaba repetir por
nombre: una versión nueva del .deb o un cambio en el conversor no se
detectaban. Aquí cada entrada guarda la huella con la que se construyó:

    nombre <TAB> output <TAB> arch <TAB> version <TAB> sha256 <TAB> \
        revisión-conversor <TAB> store-paths-de-dependencias

y un archivo de estado por arquitectura (``catalog-state-<arch>.json``) fija
el store-dir, la revisión del conversor y el sha256 del índice APT.

Un paquete está pendiente si:
  - no tiene entrada,
  - cambió su versión o el SHA256 del .deb de origen,
  - cambió la revisión del conversor o el store-dir (afecta a todos),
  - cambió el store path de alguna dependencia directa (propagado de forma
    transitiva por punto fijo: si A se reconstruye, B que depende de A también),
  - estaba marcado como fallido y no se pide --retry-failed.

Las entradas antiguas de 3 columnas se aceptan: se comparan por la versión
extraída del nombre del store path y se rellenan con la huella actual (el
catálogo se reconstruyó con el conversor actual, así que es correcto hasta
el próximo cambio). ``--strict-legacy`` las marca pendientes en su lugar.

``--verify-outputs`` reconstruye la salida esperada con ``gen-flake.py`` y
marca pendientes (motivo ``output-mismatch``) los paquetes cuyo store path
registrado difiere del que produce el catálogo actual; así un desajuste de
salida en entradas legacy no queda invisible en el checkpoint. Está desactivado
por defecto (sin él la selección es solo por huella/versión).

Uso:
    catalog-checkpoint.py select --packages-json FILE --done-file FILE \
        --arch ARCH --state-file FILE --converter-rev REV --store-dir DIR \
        --max-packages N [--offset N] [--failed-file FILE] [--retry-failed] \
        [--reset-done] [--strict-legacy] [--verify-outputs] \
        --pending-out FILE --batch-out FILE [--reasons-out FILE]
    catalog-checkpoint.py record --packages-json FILE --done-file FILE \
        --arch ARCH --converter-rev REV --realised FILE
    catalog-checkpoint.py catalog --done-file FILE --packages-json FILE \
        --output FILE
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path


class CheckpointError(Exception):
    """JSON de entrada malformado o ilegible."""


def load_json_checked(path: Path, what: str):
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise CheckpointError(f"no se pudo leer {what} ({p}): {exc}") from exc
    except UnicodeDecodeError as exc:
        raise CheckpointError(
            f"{what} no es UTF-8 válido ({p}): {exc}") from exc

    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise CheckpointError(f"{what}: clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise CheckpointError(
            f"{what}: constante JSON no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except CheckpointError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise CheckpointError(f"{what}: JSON inválido ({p}): {exc}") from exc


def load_spec(path) -> dict:
    doc = load_json_checked(Path(path), "packages.json")
    if not isinstance(doc, dict):
        raise CheckpointError("packages.json debe ser un objeto JSON")
    for name, pkg in doc.items():
        if not isinstance(name, str) or not isinstance(pkg, dict):
            raise CheckpointError(
                f"packages.json: entrada inválida para {name!r}")
    return doc


def safe_version(version: str) -> str:
    """La versión que aparece en el nombre del store path (converter)."""
    return version.replace(":", "_").replace("~", "_")


def package_metadata_rev(name: str, pkg: dict) -> str:
    """Revisión de la metadata de un paquete que influye en su derivación.

    Cubre nombre, versión, arquitectura, sistema, URL/SHA256 del .deb,
    dependencias (en orden, porque forman la lista de inputDrvs) y la receta
    por paquete. Un cambio en cualquiera de estos campos invalida su
    derivación y, por propagación, las de sus dependientes.
    """
    import hashlib
    payload = {
        "pname": pkg.get("pname", name),
        "version": pkg.get("version", ""),
        "arch": pkg.get("arch", ""),
        "system": pkg.get("system", ""),
        "url": pkg.get("url", ""),
        "sha256": pkg.get("sha256", ""),
        "depends": list(pkg.get("depends", [])),
        "recipe_version": pkg.get("recipe_version", 1),
    }
    # Solo los paquetes Recipe v4 añaden la identidad del toolchain: los
    # históricos conservan el mismo metadata_rev y sus checkpoints públicos.
    if pkg.get("recipe_version") == 4:
        payload["toolchainId"] = pkg.get("toolchainId", "")
        payload["toolchainDigest"] = pkg.get("toolchainDigest", "")
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def catalog_metadata_rev(spec: dict) -> str:
    """Digest canónico de la metadata de todos los paquetes del spec."""
    import hashlib
    revs = {name: package_metadata_rev(name, pkg)
            for name, pkg in sorted(spec.items())}
    raw = json.dumps(revs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def parse_done(path: Path) -> dict[tuple[str, str], dict]:
    entries: dict[tuple[str, str], dict] = {}
    if not path.exists():
        return entries
    for line in path.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, output, arch = parts[0], parts[1], parts[2]
        entry = {
            "name": name,
            "output": output,
            "arch": arch,
            "version": None,
            "sha256": None,
            "conv": None,
            "recipe": None,
            "abi": None,
            "deps": [],
            "metadata_rev": None,
            "legacy": len(parts) < 7,
        }
        if len(parts) >= 7:
            entry["version"] = parts[3] or None
            entry["sha256"] = parts[4] or None
            entry["conv"] = parts[5] or None
            entry["deps"] = [d for d in parts[6].split() if d]
        if len(parts) >= 8:
            entry["recipe"] = parts[7] or None
        if len(parts) >= 9:
            entry["abi"] = parts[8] or None
        if len(parts) >= 10:
            entry["metadata_rev"] = parts[9] or None
        entries[(name, arch)] = entry
    return entries


def store_path_version(output: str) -> str:
    """Versión embebida en el nombre de un store path termux-<name>-<ver>-<arch>.

    Solo es una aproximación (la versión puede contener guiones); para comparar
    entradas legacy se usa legacy_matches, que compara el nombre completo.
    """
    base = output.rsplit("/", 1)[-1]
    m = re.match(r"^[0-9a-z]+-termux-.+-(.+)-[^-]+$", base)
    return m.group(1) if m else ""


def legacy_matches(output: str, name: str, version: str, arch: str) -> bool:
    """¿El store path corresponde a termux-<name>-<version>-<arch|all>?"""
    base = output.rsplit("/", 1)[-1]
    prefix = base.split("-", 1)[1] if "-" in base else base
    for ver in {version, safe_version(version)}:
        for a in {arch, "all"}:
            if prefix == f"termux-{name}-{ver}-{a}":
                return True
    return False


def load_gen_flake():
    """Carga gen-flake.py (nombre con guiones) para reconstruir outPaths."""
    import importlib.util
    script = Path(__file__).resolve().with_name("gen-flake.py")
    spec = importlib.util.spec_from_file_location("gen_flake", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_failure_policy():
    """Carga failure-policy.py (clasificación y backoff persistentes)."""
    import importlib.util
    script = Path(__file__).resolve().with_name("failure-policy.py")
    spec = importlib.util.spec_from_file_location("failure_policy", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mismatched_outputs(spec: dict, entries: dict, arch: str,
                         toolchain_path: str | None = None) -> set[str]:
    """Nombres cuyo store path registrado difiere del reconstruido actual."""
    gen = load_gen_flake()
    toolchain = None
    if any(isinstance(p, dict) and p.get("recipe_version") == 4
           for p in spec.values()):
        if not toolchain_path:
            raise CheckpointError(
                "hay paquetes Recipe v4 y falta --toolchain-manifest")
        toolchain = gen.load_recipe_v4_toolchain(
            Path(toolchain_path), f"{arch}-android")
    drvs = gen.reconstruct(spec, f"{arch}-android", toolchain=toolchain)
    bad: set[str] = set()
    for name in sorted(spec):
        entry = entries.get((name, arch))
        if entry is None:
            continue
        info = drvs.get(name)
        if info is not None and info["out_path"] != entry["output"]:
            bad.add(name)
    return bad


def load_state(path: Path) -> dict:
    if not os.path.lexists(path):
        return {}
    if not path.is_file():
        raise CheckpointError(f"state no es un fichero legible: {path}")
    doc = load_json_checked(path, "state del checkpoint")
    if not isinstance(doc, dict):
        raise CheckpointError("state del checkpoint debe ser un objeto JSON")
    return doc


def load_toolchain_digest(path: str | None) -> str:
    if not path:
        return ""
    import importlib.util
    script = Path(__file__).resolve().with_name("termux-recipe-v4.py")
    spec = importlib.util.spec_from_file_location("recipe_v4_checkpoint", script)
    if spec is None or spec.loader is None:
        return ""
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        manifest = mod.load_toolchain(Path(path))
    except mod.RecipeV4Error as exc:
        raise CheckpointError(f"toolchain Recipe v4 inválido: {exc}") from exc
    return manifest.get("toolchainDigest", "")


def cmd_select(args: argparse.Namespace) -> int:
    spec = load_spec(args.packages_json)
    args._toolchain_digest = load_toolchain_digest(
        getattr(args, "toolchain_manifest", None))
    allowed: set[str] | None = None
    if getattr(args, "only_names_file", None):
        raw_allowed = Path(args.only_names_file).read_text().splitlines()
        allowed = {n.strip() for n in raw_allowed if n.strip()}
        if not allowed:
            raise SystemExit("--only-names-file vacío")
    done_path = Path(args.done_file)
    entries = parse_done(done_path)
    state = load_state(Path(args.state_file))
    global_stale = ""
    if state.get("store_dir") and state["store_dir"] != args.store_dir:
        global_stale = "store-dir"
    elif state.get("converter_rev") and state["converter_rev"] != args.converter_rev:
        global_stale = "conversor"
    elif state.get("recipe_version") is not None \
            and str(state.get("recipe_version")) != str(args.recipe_version):
        global_stale = "receta"
    elif args.abi and state.get("abi") and str(state["abi"]) != args.abi:
        global_stale = "abi"

    fp = load_failure_policy()
    now = fp.normalize_now(getattr(args, "now", None))
    failure_entries: dict[str, dict] = {}
    if args.failed_file and Path(args.failed_file).exists():
        for entry in fp.load_failures(args.failed_file, args.arch):
            failure_entries[entry["name"]] = entry
    failed: set[str] = set()
    retry_candidates: set[str] = set()
    if not args.retry_failed:
        failed = set(failure_entries)
    else:
        retry_permanent = bool(getattr(args, "retry_permanent", False))
        for name, entry in failure_entries.items():
            klass = entry["error_class"]
            if fp.is_reverifiable(klass):
                # 404/410 aún no confirmados: reintento acotado con TTL.
                if fp.is_due(entry, now):
                    retry_candidates.add(name)
                else:
                    failed.add(name)
            elif fp.is_permanent(klass):
                if retry_permanent:
                    retry_candidates.add(name)
                else:
                    failed.add(name)
            elif fp.is_due(entry, now):
                retry_candidates.add(name)
            else:
                failed.add(name)

    # Verificación opcional de salida reconstruida (B16): detecta también
    # entradas legacy cuyo outPath ya no coincide con el catálogo actual.
    mismatched: set[str] = set()
    if args.verify_outputs:
        mismatched = mismatched_outputs(
            spec, entries, args.arch,
            toolchain_path=getattr(args, "toolchain_manifest", None))

    # Huella actual de cada paquete y motivo de reconstrucción.
    reasons: dict[str, str] = {}
    current_output: dict[str, str] = {}
    for name in sorted(spec):
        pkg = spec[name]
        entry = entries.get((name, args.arch))
        if args.reset_done or entry is None:
            reasons[name] = "nuevo" if not args.reset_done else "reset"
            continue
        current_output[name] = entry["output"]
        if global_stale:
            reasons[name] = global_stale
            continue
        if name in mismatched:
            reasons[name] = "output-mismatch"
            continue
        if entry["legacy"]:
            if args.strict_legacy:
                reasons[name] = "legacy"
                continue
            if not legacy_matches(entry["output"], name, pkg["version"], args.arch):
                reasons[name] = "version"
                continue
            # Huella desconocida: se acepta la actual (el catálogo se
            # reconstruyó con este conversor) y se detectará a partir de ahora.
            continue
        if entry["version"] != pkg["version"]:
            reasons[name] = "version"
        elif entry["sha256"] and entry["sha256"] != pkg["sha256"]:
            reasons[name] = "sha256"
        elif entry["conv"] and entry["conv"] != args.converter_rev:
            reasons[name] = "conversor"
        elif entry["recipe"] and entry["recipe"] != str(args.recipe_version):
            reasons[name] = "receta"
        elif args.recipe_version == "4" and state.get("toolchain_digest") \
                and getattr(args, "_toolchain_digest", "") \
                and state.get("toolchain_digest") \
                != getattr(args, "_toolchain_digest", ""):
            reasons[name] = "toolchain"
        elif entry["metadata_rev"] and \
                entry["metadata_rev"] != package_metadata_rev(name, pkg):
            reasons[name] = "metadata"
        elif args.abi and entry["abi"] and entry["abi"] != args.abi:
            reasons[name] = "abi"

    # Propagación transitiva: si una dependencia se reconstruye, sus
    # dependientes también (su input-addressed store path cambia). Las
    # entradas legacy no registraron dependencias: se validan por versión
    # hasta su primera reconstrucción (documentado en HANDOFF).
    changed = True
    while changed:
        changed = False
        for name in sorted(spec):
            if name in reasons:
                continue
            entry = entries.get((name, args.arch))
            if entry is None or entry["legacy"]:
                continue
            for dep in spec[name].get("depends", []):
                if dep in reasons:
                    reasons[name] = f"dep:{dep}"
                    changed = True
                    break
                dep_entry = entries.get((dep, args.arch))
                if dep_entry and entry["deps"] \
                        and dep_entry["output"] not in entry["deps"]:
                    reasons[name] = f"dep-path:{dep}"
                    changed = True
                    break

    pending_all = [n for n in sorted(spec) if n in reasons and n not in failed]
    candidate_names = sorted(spec) if allowed is None else sorted(set(spec) & allowed)
    pending = [n for n in pending_all if allowed is None or n in allowed]
    # Orden topológico (dependencias primero): sin esto, un dependiente
    # alfabéticamente anterior a su dependencia (2ping < python) se construye
    # contra la ruta vieja, queda pendiente por dep:* y el lote se repite.
    pending_set = set(pending)
    dependents: dict[str, list[str]] = {}
    indegree: dict[str, int] = {}
    for name in pending:
        deps = [d for d in spec[name].get("depends", []) if d in pending_set]
        indegree[name] = len(deps)
        for dep in deps:
            dependents.setdefault(dep, []).append(name)
    import heapq
    ready = [n for n in pending if indegree[n] == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        name = heapq.heappop(ready)
        ordered.append(name)
        for dependent in dependents.get(name, []):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, dependent)
    if len(ordered) < len(pending):  # ciclo residual: orden alfabético
        ordered.extend(n for n in pending if n not in ordered)
    pending = ordered
    selected = pending[args.offset:args.offset + args.max_packages]
    # Presupuesto por ejecución (tiempo/almacenamiento): estimación por
    # paquete desde el estado (media medida en runs anteriores) o valores
    # por defecto. Se toma siempre al menos 1 paquete para progresar.
    est_secs = args.estimate_seconds
    if est_secs is None:
        est_secs = float(state.get("est_seconds_per_package") or 30.0)
    est_bytes = args.estimate_bytes
    if est_bytes is None:
        est_bytes = int(state.get("est_bytes_per_package") or (50 * 1024 * 1024))
    max_seconds = float(getattr(args, "max_seconds", 0) or 0)
    max_bytes = int(getattr(args, "max_bytes", 0) or 0)
    budget_limited = False
    batch: list[str] = []
    est_total_secs = 0.0
    est_total_bytes = 0
    if max_seconds > 0 or max_bytes > 0:
        for name in selected:
            next_secs = est_total_secs + est_secs
            next_bytes = est_total_bytes + est_bytes
            if batch and ((max_seconds > 0 and next_secs > max_seconds)
                          or (max_bytes > 0 and next_bytes > max_bytes)):
                budget_limited = True
                break
            batch.append(name)
            est_total_secs = next_secs
            est_total_bytes = next_bytes
    else:
        batch = list(selected)
        est_total_secs = len(batch) * est_secs
        est_total_bytes = len(batch) * est_bytes
    print(f"catalogo={len(candidate_names)} hechos={len(candidate_names) - len(pending)} "
          f"pendientes={len(pending)} lote={len(batch)}"
          + (" (limitado por presupuesto)" if budget_limited else ""))
    if args.reasons_out:
        with open(args.reasons_out, "w") as fh:
            for name in sorted(reasons):
                if allowed is not None and name not in allowed:
                    continue
                if name not in failed or args.retry_failed:
                    fh.write(f"{name}\t{reasons[name]}\n")
    with open(args.pending_out, "w") as fh:
        for name in pending:
            fh.write(name + "\n")
    with open(args.batch_out, "w") as fh:
        for name in batch:
            fh.write(name + "\n")
    summary_out = getattr(args, "summary_out", None)
    if summary_out:
        reason_counts: dict[str, int] = {}
        for name, reason in reasons.items():
            if allowed is not None and name not in allowed:
                continue
            if name in failed and not args.retry_failed:
                continue
            key = reason.split(":", 1)[0]
            reason_counts[key] = reason_counts.get(key, 0) + 1
        summary = {
            "catalog": len(candidate_names),
            "done": len(candidate_names) - len(pending),
            "pending": len(pending),
            "batch": len(batch),
            "batch_names": batch,
            "failed": len(failed & set(candidate_names)),
            "offset": args.offset,
            "max_packages": args.max_packages,
            "max_seconds": max_seconds,
            "max_bytes": max_bytes,
            "budget_limited": budget_limited,
            "estimate_seconds_per_package": est_secs,
            "estimate_bytes_per_package": est_bytes,
            "estimated_seconds": est_total_secs,
            "estimated_bytes": est_total_bytes,
            "global_stale": global_stale,
            "reason_counts": reason_counts,
            "failed_permanent": sum(
                1 for n in failed
                if n in failure_entries and fp.is_permanent(
                    failure_entries[n]["error_class"])),
            "failed_backoff": sum(
                1 for n in failed
                if n in failure_entries and not fp.is_permanent(
                    failure_entries[n]["error_class"])),
            "failed_reverify": sum(
                1 for n in failed
                if n in failure_entries and fp.is_reverifiable(
                    failure_entries[n]["error_class"])),
            "retry_due": len(retry_candidates & (set(pending_all) | set(spec))),
            "retry_permanent": bool(getattr(args, "retry_permanent", False)),
            "now": fp.format_time(now),
        }
        with open(summary_out, "w") as fh:
            json.dump(summary, fh, indent=2, sort_keys=True)
            fh.write("\n")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    spec = load_spec(args.packages_json)
    done_path = Path(args.done_file)
    entries = parse_done(done_path)
    # Outputs nuevos del lote (un output por paquete).
    realised: dict[str, str] = {}
    if Path(args.realised).exists():
        for line in Path(args.realised).read_text().splitlines():
            parts = line.split("\t")
            if len(parts) == 2:
                realised[parts[0]] = parts[1]
    # Estado final nombre→output: checkpoint + lote (el lote manda).
    outputs = {name: e["output"] for (name, arch), e in entries.items()
               if arch == args.arch}
    for name, out in realised.items():
        entries.pop((name, args.arch), None)  # se reescribe con huella completa
        outputs[name] = out
    lines: dict[tuple[str, str], str] = {}
    for (name, arch), e in entries.items():
        if e["legacy"]:
            lines[(name, arch)] = "\t".join(
                [e["name"], e["output"], e["arch"]])
            continue
        row = [e["name"], e["output"], e["arch"], e["version"] or "",
               e["sha256"] or "", e["conv"] or "", " ".join(e["deps"]),
               e["recipe"] or "", e["abi"] or "",
               e.get("metadata_rev") or ""]
        # No añadir columnas 8-10 vacías a entradas de 7 columnas previas.
        if not e["recipe"] and not e["abi"] and not e.get("metadata_rev"):
            row = row[:7]
        elif not e.get("metadata_rev"):
            row = row[:9]
        lines[(name, arch)] = "\t".join(row)
    new = 0
    for name, out in realised.items():
        pkg = spec.get(name, {})
        deps = []
        for dep in pkg.get("depends", []):
            path = outputs.get(dep)
            if path:
                deps.append(path)
        lines[(name, args.arch)] = "\t".join([
            name, out, args.arch, pkg.get("version", ""),
            pkg.get("sha256", ""), args.converter_rev, " ".join(deps),
            str(getattr(args, "recipe_version", "1")),
            getattr(args, "abi", "") or "",
            package_metadata_rev(name, pkg)])
        new += 1
    tmp = done_path.with_suffix(done_path.suffix + ".tmp")
    with open(tmp, "w") as fh:
        for key in sorted(lines):
            fh.write(lines[key] + "\n")
    os.replace(tmp, done_path)
    print(f"checkpoint: {len(lines)} entradas ({new} nuevas)")
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    """catalog.tsv para pkg: nombre, versión, store path."""
    spec = load_spec(args.packages_json)
    entries = parse_done(Path(args.done_file))
    rows = []
    for (name, _arch), e in sorted(entries.items()):
        version = e["version"] or spec.get(name, {}).get("version", "") \
            or store_path_version(e["output"])
        rows.append(f"{name}\t{version}\t{e['output']}")
    Path(args.output).write_text("".join(r + "\n" for r in rows))
    print(f"catalog.tsv: {len(rows)} paquetes")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sel = sub.add_parser("select")
    sel.add_argument("--packages-json", required=True)
    sel.add_argument("--done-file", required=True)
    sel.add_argument("--arch", required=True)
    sel.add_argument("--state-file", required=True)
    sel.add_argument("--converter-rev", required=True)
    sel.add_argument("--store-dir", required=True)
    sel.add_argument("--max-packages", type=int, required=True)
    sel.add_argument("--offset", type=int, default=0)
    sel.add_argument("--failed-file")
    sel.add_argument("--retry-failed", action="store_true",
                     help="reintenta fallidos transitorios cuyo backoff venció")
    sel.add_argument("--retry-permanent", action="store_true",
                     help="con --retry-failed, reintenta también permanentes")
    sel.add_argument("--now", help="timestamp UTC de referencia (pruebas)")
    sel.add_argument("--reset-done", action="store_true")
    sel.add_argument("--strict-legacy", action="store_true")
    sel.add_argument("--verify-outputs", action="store_true",
                     help="reconstruye outPath y marca pendientes los "
                          "desajustes (incluidas entradas legacy)")
    sel.add_argument("--pending-out", required=True)
    sel.add_argument("--batch-out", required=True)
    sel.add_argument("--reasons-out")
    sel.add_argument("--recipe-version", default="1")
    sel.add_argument("--toolchain-manifest", default=None)
    sel.add_argument("--only-names-file",
                     help="limitar el lote a estos nombres (cierre del plan)")
    sel.add_argument("--abi", default="")
    sel.add_argument("--summary-out")
    sel.add_argument("--max-seconds", type=float, default=0)
    sel.add_argument("--max-bytes", type=int, default=0)
    sel.add_argument("--estimate-seconds", type=float, default=None)
    sel.add_argument("--estimate-bytes", type=int, default=None)
    sel.set_defaults(func=cmd_select)

    rec = sub.add_parser("record")
    rec.add_argument("--packages-json", required=True)
    rec.add_argument("--done-file", required=True)
    rec.add_argument("--arch", required=True)
    rec.add_argument("--converter-rev", required=True)
    rec.add_argument("--realised", required=True)
    rec.add_argument("--recipe-version", default="1")
    rec.add_argument("--abi", default="")
    rec.set_defaults(func=cmd_record)

    cat = sub.add_parser("catalog")
    cat.add_argument("--done-file", required=True)
    cat.add_argument("--packages-json", required=True)
    cat.add_argument("--output", required=True)
    cat.set_defaults(func=cmd_catalog)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (CheckpointError, OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"catalog-checkpoint: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
