#!/usr/bin/env python3
"""Detección de deriva y lote acotado para fuentes M21 (`sync=true`).

No descarga nada ni ejecuta Nix: consume los índices firmados ya verificados
por ``repo-sources.py fetch`` y los ``checkpoint-state-<fuente>-<arch>.json``
firmados que publica ``repo-pilot.yml`` en el Release ``repo-pilots``.

Subcomandos:
  sources     lista las fuentes Debian opt-in con `sync=true` y gate piloto
              (excluye ``termux-main``, que sincroniza ``catalog.yml``).
  compare     compara el snapshot verificado de cada fuente/arquitectura con
              el estado firmado publicado. Marca deriva si:
                - no hay estado publicado (primera publicación),
                - cambian snapshot o index_sha256,
                - el estado publicado declara ``pending_active > 0`` (un lote
                  acotado anterior no terminó el cierre del snapshot).
              Verifica la firma ed25519 del estado publicado y falla cerrado
              ante ausencia de firma, firma inválida, índice no verificado o
              metadatos incoherentes. Ordena la deriva por prioridad y
              selecciona como mucho ``--max-entries`` entradas; el resto queda
              en ``deferred`` para la siguiente ejecución.
  mark-state  tras construir/exportar un lote, anota en el estado del
              checkpoint ``plan_closure``, ``done_closure``,
              ``pending_active`` (cierre sin construir ni marcar fallido),
              ``failed_active`` y ``sync_complete`` para que ``compare`` sepa
              si el snapshot actual aún tiene trabajo pendiente.

Uso:
  scripts/repo-sync.py sources --config sources/repos.json \
      --pilots sources/pilots.json
  scripts/repo-sync.py compare --fetch-dir fetch --published-dir published \
      --pubkey keys/catalog-metadata.pub.pem --arch both --max-entries 1 \
      --out sync-report.json --github-output "$GITHUB_OUTPUT"
  scripts/repo-sync.py mark-state --plan plan.json \
      --done out/catalog-done-x86_64.tsv --failed out/catalog-failed-x86_64.tsv \
      --state out/catalog-state-x86_64.json --arch x86_64 \
      --out out/sync-state-summary.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources" / "repos.json"
DEFAULT_PILOTS = ROOT / "sources" / "pilots.json"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
ARCH_ORDER = {"x86_64": 0, "aarch64": 1}
RECIPE_VERSION_DEFAULT = "1"
POLICY_SOURCE_FIELDS = (
    "format", "abi", "architectures", "allowed_dependencies",
    "cross_abi_policy", "cross_abi_allowlist", "allowlist", "priority",
    "sync", "stability", "key_fingerprint", "base_url", "distribution",
    "component", "db_name", "upstream", "policy", "verification",
    "usable_on_device", "trust",
)


class SyncError(Exception):
    """Error de configuración, firma o dato incoherente (fail-closed)."""


def _load_repo_sources():
    import importlib.util
    path = Path(__file__).resolve().with_name("repo-sources.py")
    spec = importlib.util.spec_from_file_location("repo_sources_sync", path)
    if spec is None or spec.loader is None:
        raise SyncError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_json(path: Path, what: str) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"no se pudo leer {what} {path}: {exc}") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise SyncError(f"JSON inválido en {what} {path}: {exc}") from exc
    if not isinstance(doc, dict):
        raise SyncError(f"{what} no es un objeto JSON: {path}")
    return doc


def load_pilots(path: Path) -> dict:
    doc = load_json(Path(path), "pilotos")
    if doc.get("schema") != 1:
        raise SyncError(f"schema de pilotos no soportado: {doc.get('schema')!r}")
    gates = doc.get("gates")
    if not isinstance(gates, dict) or not gates:
        raise SyncError("pilotos sin gates")
    return doc


def gate_for_source(pilots: dict, sid: str) -> str:
    found = []
    for gate, spec in sorted(pilots.get("gates", {}).items()):
        if isinstance(spec, dict) and spec.get("source") == sid:
            found.append(gate)
    if not found:
        raise SyncError(f"{sid}: sin gate en pilots.json")
    if len(found) > 1:
        raise SyncError(f"{sid}: varios gates ambiguos: {', '.join(found)}")
    return found[0]


def canonical_fingerprint(value) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def closure_sources(doc: dict, sid: str) -> list[str]:
    """Cierre transitivo de allowed_dependencies (mismo orden que el workflow)."""
    sources = doc.get("sources")
    if not isinstance(sources, dict) or sid not in sources:
        raise SyncError(f"fuente desconocida: {sid}")
    seen: set[str] = set()
    order: list[str] = []

    def visit(repo: str) -> None:
        if repo in seen:
            return
        if repo not in sources:
            raise SyncError(
                f"{repo}: fuente desconocida en allowed_dependencies")
        seen.add(repo)
        for dep in sources[repo].get("allowed_dependencies") or []:
            if not isinstance(dep, str):
                raise SyncError(f"{repo}: allowed_dependencies inválido")
            visit(dep)
        order.append(repo)

    visit(sid)
    ordered = sorted(set(order))
    if "termux-main" in ordered:
        ordered.remove("termux-main")
        ordered.insert(0, "termux-main")
    return ordered


def converter_semantics_rev() -> str:
    script = Path(__file__).resolve().with_name("termux-apt-to-nix.py")
    res = subprocess.run(
        [sys.executable, str(script), "--semantics-rev"],
        capture_output=True, text=True)
    rev = (res.stdout or "").strip()
    if res.returncode != 0 or not rev:
        raise SyncError(
            f"no se pudo obtener --semantics-rev: "
            f"{(res.stderr or res.stdout or '').strip()[:200]}")
    return rev


def policy_fingerprint(doc: dict, pilots: dict, sid: str,
                       semantics_rev: str,
                       recipe_version: str = RECIPE_VERSION_DEFAULT) -> str:
    closure = closure_sources(doc, sid)
    gate = gate_for_source(pilots, sid)
    gate_spec = pilots["gates"][gate]
    payload = {
        "schema": 1,
        "source": sid,
        "semantics_rev": semantics_rev,
        "recipe_version": str(recipe_version),
        "gate": gate,
        "gate_seeds": gate_spec.get("seeds") or [],
        "gate_known_bad": gate_spec.get("known_bad") or [],
        "sources": {
            name: {field: doc["sources"][name].get(field)
                   for field in POLICY_SOURCE_FIELDS}
            for name in sorted(closure)
        },
        "repo_metapackages": doc.get("repo_metapackages") or {},
        # Dependencias virtuales del sistema: afectan a la resolución de
        # dependencias de todas las fuentes y deben invalidar la detección.
        "system_virtual_dependencies": sorted(
            doc.get("system_virtual_dependencies") or []),
    }
    return canonical_fingerprint(payload)


def dependency_fingerprint(doc: dict, sid: str, arch: str,
                           fetch_dir: Path) -> str:
    closure = closure_sources(doc, sid)
    deps = [name for name in closure if name != sid]
    metas = {}
    for dep in sorted(deps):
        meta = load_fetched_meta(Path(fetch_dir), dep, arch)
        metas[dep] = {
            field: meta.get(field)
            for field in ("source", "arch", "format", "snapshot",
                          "index_sha256", "abi", "key_fingerprint",
                          "distribution", "component", "db_name")
        }
    return canonical_fingerprint({
        "schema": 1, "source": sid, "arch": arch, "dependencies": metas})


def parse_utc(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_failure_policy():
    import importlib.util
    path = Path(__file__).resolve().with_name("failure-policy.py")
    spec = importlib.util.spec_from_file_location("failure_policy_sync", path)
    if spec is None or spec.loader is None:
        raise SyncError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def select_sources(config_doc: dict, pilots: dict,
                   wanted: list[str] | None = None) -> list[str]:
    """Fuentes Debian opt-in con sync=true y gate piloto, por prioridad."""
    sources = config_doc.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise SyncError("configuración sin sources")
    aliases: dict[str, str] = {}
    for sid, meta in sources.items():
        for alias in meta.get("aliases") or []:
            aliases[alias] = sid
    gate_sources = set()
    for gate, spec in pilots.get("gates", {}).items():
        if isinstance(spec, dict) and isinstance(spec.get("source"), str):
            gate_sources.add(spec["source"])
    candidates = []
    for sid, meta in sources.items():
        if sid == "termux-main":
            continue
        if meta.get("format") != "debian" or meta.get("sync") is not True:
            continue
        if sid not in gate_sources:
            # Toda fuente opt-in publicable debe tener gate; si aparece una
            # sync=true sin gate es un error de configuración, no se ignora.
            raise SyncError(
                f"{sid}: fuente Debian sync=true sin gate en pilots.json")
        candidates.append(sid)
    candidates.sort(key=lambda s: (-sources[s].get("priority", 0), s))
    if wanted:
        resolved = []
        for raw in wanted:
            sid = raw if raw in sources else aliases.get(raw)
            if sid is None:
                raise SyncError(f"fuente desconocida: {raw}")
            if sid not in candidates:
                raise SyncError(
                    f"{sid}: no es una fuente Debian opt-in con sync=true y gate")
            if sid not in resolved:
                resolved.append(sid)
        order = {s: i for i, s in enumerate(candidates)}
        resolved.sort(key=lambda s: order[s])
        return resolved
    return candidates


def arches_for(config_doc: dict, sid: str, arch_selector: str) -> list[str]:
    declared = config_doc["sources"][sid].get("architectures") or []
    if arch_selector == "both":
        arches = [a for a in ("x86_64", "aarch64") if a in declared]
        if not arches:
            raise SyncError(f"{sid}: sin arquitecturas soportadas declaradas")
        return arches
    if arch_selector not in ("x86_64", "aarch64"):
        raise SyncError(f"arquitectura inválida: {arch_selector}")
    if arch_selector not in declared:
        raise SyncError(
            f"{sid}: arquitectura {arch_selector} no declarada ({declared})")
    return [arch_selector]


def load_fetched_meta(fetch_dir: Path, sid: str, arch: str) -> dict:
    path = Path(fetch_dir) / sid / arch / "meta.json"
    if not path.is_file():
        raise SyncError(f"falta índice verificado {sid}/{arch}: {path}")
    doc = load_json(path, f"meta {sid}/{arch}")
    if doc.get("source") != sid:
        raise SyncError(
            f"{path}: source={doc.get('source')!r} != {sid!r}")
    if doc.get("arch") != arch:
        raise SyncError(f"{path}: arch={doc.get('arch')!r} != {arch!r}")
    if doc.get("format") != "debian":
        raise SyncError(f"{sid}/{arch}: formato no Debian en meta.json")
    if doc.get("verified") is not True:
        raise SyncError(
            f"{sid}/{arch}: índice no verificado (verified={doc.get('verified')!r})")
    for field in ("snapshot", "index_sha256"):
        value = doc.get(field)
        if not isinstance(value, str) or not HEX64.fullmatch(value):
            raise SyncError(f"{sid}/{arch}: {field} inválido: {value!r}")
    return doc


def verify_ed25519(data: Path, sig: Path, pubkey: Path) -> None:
    if not Path(pubkey).is_file():
        raise SyncError(f"falta clave pública: {pubkey}")
    try:
        proc = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
             "-rawin", "-in", str(data), "-sigfile", str(sig)],
            capture_output=True)
    except FileNotFoundError as exc:
        raise SyncError("falta openssl para verificar firmas") from exc
    if proc.returncode != 0:
        raise SyncError(
            f"firma ed25519 inválida o ausente: {data.name} "
            f"({(proc.stderr or proc.stdout).decode('utf-8', 'replace').strip()[:200]})")


def load_published_state(published_dir: Path, sid: str, arch: str,
                         pubkey: Path) -> dict | None:
    base = Path(published_dir) / f"checkpoint-state-{sid}-{arch}.json"
    sig = Path(str(base) + ".sig")
    if not base.exists() and not sig.exists():
        return None
    if not base.exists():
        raise SyncError(f"estado publicado {sid}/{arch}: firma sin fichero")
    if not sig.exists():
        raise SyncError(
            f"estado publicado {sid}/{arch} sin firma: se aborta (fail-closed)")
    if base.stat().st_size == 0:
        raise SyncError(f"estado publicado {sid}/{arch} vacío")
    verify_ed25519(base, sig, Path(pubkey))
    doc = load_json(base, f"estado publicado {sid}/{arch}")
    if doc.get("source") != sid:
        raise SyncError(
            f"estado publicado {sid}/{arch}: source={doc.get('source')!r}")
    if doc.get("arch") != arch:
        raise SyncError(
            f"estado publicado {sid}/{arch}: arch={doc.get('arch')!r}")
    for field in ("snapshot", "index_sha256"):
        value = doc.get(field)
        if not isinstance(value, str) or not HEX64.fullmatch(value):
            raise SyncError(
                f"estado publicado {sid}/{arch}: {field} inválido: {value!r}")
    pending = doc.get("pending_active")
    if pending is not None:
        if isinstance(pending, bool) or not isinstance(pending, int) or pending < 0:
            raise SyncError(
                f"estado publicado {sid}/{arch}: pending_active inválido: {pending!r}")
    for field in ("policy_fingerprint", "dependency_fingerprint"):
        value = doc.get(field)
        if value is not None and not (
                isinstance(value, str) and HEX64.fullmatch(value)):
            raise SyncError(
                f"estado publicado {sid}/{arch}: {field} inválido: {value!r}")
    for field in ("failed_recoverable", "failed_permanent", "retry_due",
                  "failed_reverify", "reverify_due"):
        value = doc.get(field)
        if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise SyncError(
                f"estado publicado {sid}/{arch}: {field} inválido: {value!r}")
    for field in ("last_sync_at", "next_retry_at", "next_verify_at"):
        value = doc.get(field)
        if value not in (None, "") and parse_utc(value) is None:
            raise SyncError(
                f"estado publicado {sid}/{arch}: {field} inválido: {value!r}")
    return doc


def compare_entry(fetch_dir: Path, published_dir: Path, sid: str, arch: str,
                  gate: str, priority: int, pubkey: Path, *,
                  doc: dict, pilots: dict, semantics_rev: str,
                  retry_permanent: bool = False,
                  now: datetime | None = None) -> dict:
    meta = load_fetched_meta(fetch_dir, sid, arch)
    published = load_published_state(published_dir, sid, arch, pubkey)
    policy_fp = policy_fingerprint(doc, pilots, sid, semantics_rev)
    dep_fp = dependency_fingerprint(doc, sid, arch, fetch_dir)
    current = now or now_utc()
    reasons: list[str] = []
    needs_retry = False
    recoverable_due = 0
    reverify_due = 0
    if published is None:
        reasons.append("sin estado publicado")
    else:
        if published["snapshot"] != meta["snapshot"]:
            reasons.append("snapshot distinto")
        if published["index_sha256"] != meta["index_sha256"]:
            reasons.append("index_sha256 distinto")
        pending = published.get("pending_active")
        if pending is not None and pending > 0:
            reasons.append(f"pendientes activos={pending}")
        pub_policy = published.get("policy_fingerprint")
        if not pub_policy:
            reasons.append("huella de política ausente (fail-closed)")
        elif pub_policy != policy_fp:
            reasons.append("política/receta distinta")
        pub_dep = published.get("dependency_fingerprint")
        if not pub_dep:
            reasons.append("huella de dependencias ausente (fail-closed)")
        elif pub_dep != dep_fp:
            reasons.append("dependencias cruzadas cambiadas")
        failed_rec = published.get("failed_recoverable") or 0
        if failed_rec > 0:
            next_retry = published.get("next_retry_at")
            retry_at = parse_utc(next_retry) if next_retry else None
            if retry_at is None or retry_at <= current:
                recoverable_due = failed_rec
                needs_retry = True
                reasons.append(f"fallos recuperables vencidos={failed_rec}")
        failed_reverify = published.get("failed_reverify") or 0
        if failed_reverify > 0:
            verify_at = parse_utc(published.get("next_verify_at") or "")
            already_due = (published.get("reverify_due") or 0) > 0
            if already_due or verify_at is None or verify_at <= current:
                reverify_due = failed_reverify
                needs_retry = True
                reasons.append(
                    f"fallos 404/410 por reverificar vencidos={failed_reverify}")
        failed_perm = published.get("failed_permanent") or 0
        if retry_permanent and failed_perm > 0:
            needs_retry = True
            reasons.append(f"fallos permanentes reintento explícito={failed_perm}")
    return {
        "source": sid,
        "gate": gate,
        "arch": arch,
        "priority": priority,
        "mode": "full",
        "partial": True,
        "status": "changed" if reasons else "unchanged",
        "reasons": reasons,
        "upstream_snapshot": meta["snapshot"],
        "upstream_index_sha256": meta["index_sha256"],
        "published_snapshot": published["snapshot"] if published else None,
        "published_index_sha256": published["index_sha256"] if published else None,
        "published_pending_active": (
            published.get("pending_active") if published else None),
        "published_sync_complete": (
            published.get("sync_complete") if published else None),
        "published_last_sync_at": (
            published.get("last_sync_at") if published else None),
        "published_failed_recoverable": (
            (published.get("failed_recoverable") or 0) if published else 0),
        "published_failed_permanent": (
            (published.get("failed_permanent") or 0) if published else 0),
        "published_failed_reverify": (
            (published.get("failed_reverify") or 0) if published else 0),
        "published_next_retry_at": (
            published.get("next_retry_at") if published else None),
        "published_next_verify_at": (
            published.get("next_verify_at") if published else None),
        "recoverable_due": recoverable_due,
        "reverify_due": reverify_due,
        "retry_failed": needs_retry,
        "policy_fingerprint": policy_fp,
        "dependency_fingerprint": dep_fp,
    }


def parse_bool(value: str, name: str) -> bool:
    if value in ("true", "True", "1"):
        return True
    if value in ("false", "False", "0"):
        return False
    raise SyncError(f"{name}: booleano inválido: {value!r}")


def parse_nonneg(value: str, name: str) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise SyncError(f"{name}: entero inválido: {value!r}") from exc
    if number < 0:
        raise SyncError(f"{name}: debe ser >= 0 ({number})")
    return number


def parse_positive(value: str, name: str) -> int:
    number = parse_nonneg(value, name)
    if number < 1:
        raise SyncError(f"{name}: debe ser >= 1 ({number})")
    return number


def cmd_sources(args: argparse.Namespace) -> int:
    rs = _load_repo_sources()
    config_path = Path(args.config)
    doc = rs.load_config(config_path)
    pilots = load_pilots(Path(args.pilots))
    sources = select_sources(doc, pilots, args.source or None)
    if args.json:
        print(json.dumps({"sources": sources}, indent=2, sort_keys=True))
    else:
        for sid in sources:
            print(sid)
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    rs = _load_repo_sources()
    config_path = Path(args.config)
    doc = rs.load_config(config_path)
    pilots = load_pilots(Path(args.pilots))
    sources = select_sources(doc, pilots, args.source or None)
    max_entries = parse_positive(args.max_entries, "--max-entries")
    max_packages = parse_nonneg(args.max_packages, "--max-packages")
    max_seconds = parse_nonneg(args.max_seconds, "--max-seconds")
    max_bytes = parse_nonneg(args.max_bytes, "--max-bytes")
    run_build = parse_bool(args.run_build, "--run-build")
    run_publish = parse_bool(args.run_publish, "--run-publish")
    if run_publish and not run_build:
        raise SyncError("--run-publish requiere --run-build")
    if run_publish and max_entries != 1:
        raise SyncError(
            "con publicación solo se permite 1 entrada por ejecución "
            "(--max-entries 1) para intercalar Pages y verificación")
    fetch_dir = Path(args.fetch_dir)
    published_dir = Path(args.published_dir)
    pubkey = Path(args.pubkey)
    retry_permanent = bool(getattr(args, "retry_permanent", False))
    semantics_rev = converter_semantics_rev()
    current = now_utc()

    entries = []
    for sid in sources:
        gate = gate_for_source(pilots, sid)
        priority = int(doc["sources"][sid].get("priority", 0))
        for arch in arches_for(doc, sid, args.arch):
            entries.append(compare_entry(
                fetch_dir, published_dir, sid, arch, gate, priority, pubkey,
                doc=doc, pilots=pilots, semantics_rev=semantics_rev,
                retry_permanent=retry_permanent, now=current))

    def fair_key(e: dict) -> tuple:
        last = parse_utc(e.get("published_last_sync_at"))
        ts = last.timestamp() if last is not None else 0.0
        return (ts, -e["priority"], e["source"],
                ARCH_ORDER.get(e["arch"], 9))

    changed = sorted(
        (e for e in entries if e["status"] == "changed"), key=fair_key)
    selected = changed[:max_entries]
    deferred = changed[max_entries:]
    matrix = [
        {"gate": e["gate"], "arch": e["arch"], "mode": e["mode"],
         "partial": e["partial"], "retry_failed": bool(e.get("retry_failed"))}
        for e in selected
    ]
    any_retry = any(e.get("retry_failed") for e in selected)

    # Estado de cada fuente/arquitectura (sin duplicar listas enormes).
    for e in entries:
        e["selected"] = any(
            s["source"] == e["source"] and s["arch"] == e["arch"]
            for s in selected)

    report = {
        "schema": 1,
        "arch_selector": args.arch,
        "sources": sources,
        "entries": entries,
        "changed": changed,
        "selected": selected,
        "deferred": deferred,
        "matrix": matrix,
        "budgets": {
            "max_entries": max_entries,
            "max_packages": max_packages,
            "max_seconds": max_seconds,
            "max_bytes": max_bytes,
        },
        "run_build": run_build,
        "run_publish": run_publish,
        "summary": {
            "entries": len(entries),
            "changed": len(changed),
            "selected": len(selected),
            "deferred": len(deferred),
            "unchanged": len(entries) - len(changed),
            "failed_recoverable": sum(
                e.get("published_failed_recoverable", 0) for e in entries),
            "failed_permanent": sum(
                e.get("published_failed_permanent", 0) for e in entries),
            "retry_due": sum(e.get("recoverable_due", 0) for e in entries),
        },
    }
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + f".tmp.{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, out)
    else:
        sys.stdout.write(text)

    if args.github_output:
        lines = [
            f"changed_count={len(changed)}",
            f"count={len(selected)}",
            f"matrix={json.dumps(matrix, separators=(',', ':'))}",
            f"run_build={'true' if run_build else 'false'}",
            f"run_publish={'true' if run_publish else 'false'}",
            f"retry_failed={'true' if any_retry else 'false'}",
            f"max_packages={max_packages}",
            f"max_seconds={max_seconds}",
            f"max_bytes={max_bytes}",
        ]
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    if args.summary:
        rows = [
            f"| `{e['source']}` | `{e['arch']}` | {e['status']} | "
            f"{', '.join(e['reasons']) or '—'} |"
            for e in entries
        ]
        md = [
            "## repo-sync: deriva de fuentes M21",
            "",
            f"Entradas: {len(entries)} · cambiadas: {len(changed)} · "
            f"seleccionadas: {len(selected)} · diferidas: {len(deferred)} · "
            f"build={'true' if run_build else 'false'} · "
            f"publish={'true' if run_publish else 'false'}",
            "",
            "| Fuente | Arch | Estado | Motivos |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            "Seleccionadas para el lote acotado: "
            + (", ".join(f"{s['gate']}/{s['arch']}" for s in selected) or "ninguna"),
            "",
        ]
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(md) + "\n")
    return 0


def _parse_names(path: Path, arch: str, what: str, missing_ok: bool) -> set[str]:
    if not path.is_file():
        if missing_ok:
            return set()
        raise SyncError(f"falta {what}: {path}")
    names: set[str] = set()
    for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            raise SyncError(f"{what} {path}:{lineno}: formato incompleto")
        name, row_arch = parts[0], parts[2]
        if not name:
            raise SyncError(f"{what} {path}:{lineno}: nombre vacío")
        if row_arch != arch:
            continue
        names.add(name)
    return names


def cmd_mark_state(args: argparse.Namespace) -> int:
    arch = args.arch
    if arch not in ("x86_64", "aarch64"):
        raise SyncError(f"arquitectura inválida: {arch!r}")
    plan = load_json(Path(args.plan), "plan")
    if plan.get("arch") != arch:
        raise SyncError(f"plan de arquitectura {plan.get('arch')!r} != {arch!r}")
    source = plan.get("source")
    if not isinstance(source, str) or not source:
        raise SyncError("plan sin source")
    closure = plan.get("closure")
    if not isinstance(closure, list) or not closure:
        raise SyncError("plan sin closure")
    closure_names: list[str] = []
    seen: set[str] = set()
    for entry in closure:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) \
                or not entry["name"]:
            raise SyncError("plan con entrada de cierre inválida")
        name = entry["name"]
        if name in seen:
            raise SyncError(f"plan con nombre duplicado en closure: {name!r}")
        seen.add(name)
        closure_names.append(name)
    for field in ("snapshot", "index_sha256"):
        value = plan.get(field)
        if not isinstance(value, str) or not HEX64.fullmatch(value):
            raise SyncError(f"plan con {field} inválido: {value!r}")

    state_path = Path(args.state)
    state = load_json(state_path, "estado del checkpoint")
    if state.get("arch") != arch:
        raise SyncError(
            f"estado de arquitectura {state.get('arch')!r} != {arch!r}")
    if state.get("source") != source:
        raise SyncError(
            f"estado de fuente {state.get('source')!r} != {source!r}")
    for field in ("snapshot", "index_sha256"):
        value = state.get(field)
        if not isinstance(value, str) or not HEX64.fullmatch(value):
            raise SyncError(f"estado con {field} inválido: {value!r}")
        if value != plan[field]:
            raise SyncError(
                f"estado.{field} ({value}) != plan.{field} ({plan[field]})")

    if not getattr(args, "fetch_dir", None):
        raise SyncError("mark-state requiere --fetch-dir para huellas")
    rs = _load_repo_sources()
    doc = rs.load_config(Path(args.config))
    pilots = load_pilots(Path(args.pilots))
    gate_for_source(pilots, source)
    semantics_rev = converter_semantics_rev()
    policy_fp = policy_fingerprint(doc, pilots, source, semantics_rev)
    dep_fp = dependency_fingerprint(
        doc, source, arch, Path(args.fetch_dir))

    done = _parse_names(Path(args.done), arch, "checkpoint done", False)
    failed_all = _parse_names(Path(args.failed), arch, "checkpoint failed", True)
    closure_set = set(closure_names)
    done_closure = closure_set & done
    failed_active = (closure_set & failed_all) - done_closure
    pending_active = closure_set - done_closure - failed_active

    fp = _load_failure_policy()
    current = fp.normalize_now(getattr(args, "now", None))
    failure_entries = [
        entry for entry in fp.load_failures(Path(args.failed), arch)
        if entry["name"] in closure_set and entry["name"] not in done_closure
    ]
    failure_summary = fp.summarize_entries(failure_entries, current)
    future_retries = []
    future_verifies = []
    for entry in failure_entries:
        klass = entry.get("error_class", "")
        retry_at = parse_utc(entry.get("next_retry_at", ""))
        if fp.is_reverifiable(klass):
            if retry_at is not None and retry_at > current:
                future_verifies.append(retry_at)
                future_retries.append(retry_at)
            continue
        if fp.is_permanent(klass):
            continue
        if retry_at is not None and retry_at > current:
            future_retries.append(retry_at)
    next_retry_at = format_utc(min(future_retries)) if future_retries else ""
    next_verify_at = (
        format_utc(min(future_verifies)) if future_verifies else "")
    sync_complete = (
        not pending_active
        and failure_summary["recoverable"] == 0
        and failure_summary["reverify"] == 0
        and failure_summary["permanent_confirmed"] == 0)

    state["plan_closure"] = len(closure_names)
    state["done_closure"] = len(done_closure)
    state["pending_active"] = len(pending_active)
    state["failed_active"] = len(failed_active)
    state["failed_recoverable"] = failure_summary["recoverable"]
    state["failed_permanent"] = failure_summary["permanent_confirmed"]
    state["failed_reverify"] = failure_summary["reverify"]
    state["reverify_due"] = failure_summary["reverify_due"]
    state["retry_due"] = failure_summary["retry_due"]
    state["next_retry_at"] = next_retry_at
    state["next_verify_at"] = next_verify_at
    state["policy_fingerprint"] = policy_fp
    state["dependency_fingerprint"] = dep_fp
    state["last_sync_at"] = format_utc(current)
    state["sync_complete"] = sync_complete
    tmp = state_path.with_name(state_path.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, state_path)

    summary = {
        "schema": 1,
        "source": source,
        "arch": arch,
        "snapshot": plan["snapshot"],
        "plan_closure": len(closure_names),
        "done_closure": len(done_closure),
        "pending_active": len(pending_active),
        "failed_active": len(failed_active),
        "failed_recoverable": failure_summary["recoverable"],
        "failed_permanent": failure_summary["permanent_confirmed"],
        "failed_reverify": failure_summary["reverify"],
        "retry_due": failure_summary["retry_due"],
        "reverify_due": failure_summary["reverify_due"],
        "next_retry_at": next_retry_at,
        "next_verify_at": next_verify_at,
        "sync_complete": sync_complete,
        "policy_fingerprint": policy_fp,
        "dependency_fingerprint": dep_fp,
        "last_sync_at": state["last_sync_at"],
    }
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--pilots", default=str(DEFAULT_PILOTS))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sources", help="fuentes Debian opt-in con gate")
    p.add_argument("--source", action="append",
                   help="limita a esta fuente (repetible)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_sources)

    p = sub.add_parser("compare", help="deriva vs estado publicado firmado")
    p.add_argument("--fetch-dir", required=True)
    p.add_argument("--published-dir", required=True)
    p.add_argument("--pubkey", default=str(ROOT / "keys" / "catalog-metadata.pub.pem"))
    p.add_argument("--arch", choices=("both", "x86_64", "aarch64"), default="both")
    p.add_argument("--max-entries", default="1")
    p.add_argument("--max-packages", default="20")
    p.add_argument("--max-seconds", default="3600")
    p.add_argument("--max-bytes", default="0")
    p.add_argument("--run-build", default="false")
    p.add_argument("--run-publish", default="false")
    p.add_argument("--retry-permanent", action="store_true")
    p.add_argument("--source", action="append",
                   help="limita a esta fuente (repetible)")
    p.add_argument("--out")
    p.add_argument("--github-output")
    p.add_argument("--summary")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("mark-state", help="anota pendientes activos en el estado")
    p.add_argument("--plan", required=True)
    p.add_argument("--done", required=True)
    p.add_argument("--failed", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--fetch-dir", required=True)
    p.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    p.add_argument("--now")
    p.add_argument("--out")
    p.set_defaults(func=cmd_mark_state)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except SyncError as exc:
        print(f"repo-sync: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"repo-sync: error de sistema de archivos: {exc}",
              file=sys.stderr)
        return 1
    except Exception as exc:
        # repo-sources.py se carga dinámicamente; sus errores de configuración
        # (SourceError) son entradas controladas, no tracebacks.
        if type(exc).__name__ == "SourceError":
            print(f"repo-sync: {exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main())
