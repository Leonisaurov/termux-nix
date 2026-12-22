#!/usr/bin/env python3
"""Política persistente de fallos para lotes M21 (backoff y clasificación).

Clasifica errores de descarga/prefetch/construcción en:

  * ``permanent:<motivo>``  (hash/storePath incorrecto o falta confirmada):
    no se reintenta automáticamente; requiere corrección upstream o revisión
    explícita (``--retry-permanent``).
  * ``permanent:http-404`` / ``permanent:http-410`` (reverificable): un 404
    de GitHub Releases puede ser indisponibilidad temporal. Se agenda una
    reverificación con TTL/backoff y, tras ``REVERIFY_CONFIRMATIONS``
    observaciones independientes, pasa a ``permanent:http-404-confirmed``
    (o ``-410-confirmed``) y deja de reintentarse. Nunca altera hashes.
  * ``transient:<motivo>``  (HTTP 403/408/425/429/5xx, timeout, red): se
    reintenta con backoff exponencial persistente entre ejecuciones.

Formato TSV (7 columnas, compatible con el formato histórico de 3):

    name <TAB> first_failed_at <TAB> arch <TAB> error_class <TAB> \
        attempts <TAB> next_retry_at <TAB> reason

Las líneas antiguas de 3 columnas se aceptan como ``transient:legacy`` con
``next_retry_at`` vacío (vencidas de inmediato). Cualquier parser que use
este módulo conserva ``first_failed_at`` y ``attempts`` al reintentar.

Subcomandos:
  classify  clasifica un texto de error y devuelve JSON.
  record    fusiona fallos nuevos en el TSV (conserva historial, incrementa
            intentos, calcula ``next_retry_at`` y elimina los ya resueltos si
            se pasa --done-file).
  summary   resume permanentes/recuperables/vencidos para un arch.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKOFF_BASE_SECONDS = 300
BACKOFF_MAX_SECONDS = 86400
REVERIFY_BASE_SECONDS = 900
REVERIFY_MAX_SECONDS = 21600
REVERIFY_CONFIRMATIONS = 3
CLASSES = ("permanent", "transient")
_REVERIFY_RE = re.compile(r"^permanent:http-(?:404|410)$")
FAILED_FIELDS = ("name", "first_failed_at", "arch", "error_class",
                 "attempts", "next_retry_at", "reason")

_CODE_RE = re.compile(
    r"\b(?:http(?:\s+error)?|status|code|error)[^\d\n]{0,12}"
    r"(4\d\d|5\d\d)\b", re.IGNORECASE)
_BARE_CODE_RE = re.compile(
    r"\b(404|403|408|410|425|429|500|502|503|504)\b")
_CODE_PHRASE_RE = re.compile(
    r"\b(4\d\d|5\d\d)\s+(?:not found|forbidden|too many requests|"
    r"request timeout|gone|internal server error|bad gateway|"
    r"service unavailable|gateway timeout)\b", re.IGNORECASE)
_HASH_RE = re.compile(
    r"hash mismatch|expected[- ]hash|integrity|sha256 mismatch|"
    r"storePath .* != esperado|hash .* mismatch|bad hash", re.IGNORECASE)
_TIMEOUT_RE = re.compile(r"timeout|timed out|time out", re.IGNORECASE)
_NET_RE = re.compile(
    r"could not resolve|connection (?:reset|refused|closed)|"
    r"network is unreachable|temporary failure in name resolution|"
    r"ssl|tls|eof|broken pipe|remote end closed|curl.*\((?:6|7|18|28|35|52|56)\)",
    re.IGNORECASE)
_LOCAL_RE = re.compile(
    r"command not found|no such file or directory|permission denied",
    re.IGNORECASE)


class FailurePolicyError(Exception):
    pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str) -> datetime | None:
    if not value:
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


def normalize_now(value: str | datetime | None) -> datetime:
    if value is None:
        return now_utc()
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0)
    dt = parse_time(str(value))
    if dt is None:
        raise FailurePolicyError(f"timestamp inválido: {value!r}")
    return dt


def classify_error(text: str | None, rc: int | None = None) -> tuple[str, str]:
    """Devuelve (error_class, motivo) con prefijo permanent:/transient:."""
    raw = " ".join(str(text or "").split())
    lowered = raw.lower()
    code = ""
    for rx in (_CODE_RE, _CODE_PHRASE_RE, _BARE_CODE_RE):
        m = rx.search(raw)
        if m:
            code = m.group(1)
            break
    if code:
        if code in ("404", "410"):
            return "permanent:http-" + code, f"HTTP {code}"
        if code == "403":
            return "transient:http-403", "HTTP 403 (rate limit/prohibido temporal)"
        if code in ("408", "425", "429"):
            return f"transient:http-{code}", f"HTTP {code} (reintentable)"
        if code.startswith("5"):
            return f"transient:http-{code}", f"HTTP {code} (error de servidor)"
    if _HASH_RE.search(raw or "") or (
            lowered and "mismatch" in lowered and "hash" in lowered):
        return "permanent:hash-mismatch", (
            raw[:300] or "hash/descarga no coincide")
    if _TIMEOUT_RE.search(raw or ""):
        return "transient:timeout", raw[:300] or "timeout"
    if _NET_RE.search(raw or ""):
        return "transient:network", raw[:300] or "error de red"
    if _LOCAL_RE.search(raw or ""):
        return "permanent:local", raw[:300] or "error local"
    if rc == 124:
        return "transient:timeout", raw[:300] or "timeout"
    if rc is not None and rc != 0:
        return "transient:unknown", (
            raw[:300] or f"fallo con rc={rc}")
    return "transient:unknown", raw[:300] or "fallo desconocido"


def normalize_class(error_class: str | None, reason: str = "",
                    rc: int | None = None) -> tuple[str, str]:
    klass = (error_class or "").strip()
    if klass and (" " not in klass) and ":" in klass:
        head, detail = klass.split(":", 1)
        if head in CLASSES and detail:
            return klass, reason[:300]
    if klass in CLASSES and reason:
        return f"{klass}:{reason}", reason[:300]
    return classify_error(reason, rc)


def is_permanent(error_class: str) -> bool:
    return str(error_class or "").startswith("permanent:")


def is_transient(error_class: str) -> bool:
    return str(error_class or "").startswith("transient:")


def is_reverifiable(error_class: str) -> bool:
    """404/410 aún no confirmados: se reintentan con TTL acotado."""
    return bool(_REVERIFY_RE.match(str(error_class or "").strip()))


def is_confirmed_permanent(error_class: str) -> bool:
    """Permanente que no se reintenta automáticamente."""
    return is_permanent(error_class) and not is_reverifiable(error_class)


def retry_delay_seconds(attempts: int) -> int:
    attempts = max(1, int(attempts or 1))
    return min(BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)),
               BACKOFF_MAX_SECONDS)


def reverify_delay_seconds(attempts: int) -> int:
    attempts = max(1, int(attempts or 1))
    return min(REVERIFY_BASE_SECONDS * (2 ** (attempts - 1)),
               REVERIFY_MAX_SECONDS)


def is_due(entry: dict, now: datetime) -> bool:
    """Vence si es transitorio o 404/410 reverificable y ya pasó su fecha."""
    klass = entry.get("error_class", "")
    if is_permanent(klass):
        if not is_reverifiable(klass):
            return False
    next_at = parse_time(entry.get("next_retry_at", ""))
    return next_at is None or next_at <= now


def _clean(value: str, limit: int = 300) -> str:
    text = " ".join(str(value or "").replace("\t", " ").split())
    return text[:limit]


def parse_failure_line(line: str, default_arch: str | None = None) -> dict | None:
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    parts = line.split("\t")
    if len(parts) < 3:
        return None
    name = parts[0].strip()
    ts = parts[1].strip()
    arch = parts[2].strip()
    if not name or not arch:
        return None
    result = {
        "name": name,
        "first_failed_at": ts,
        "arch": arch,
        "error_class": "transient:legacy",
        "attempts": 1,
        "next_retry_at": "",
        "reason": "",
        "legacy": True,
    }
    if len(parts) >= 4 and parts[3].strip():
        klass, _ = normalize_class(parts[3], " ".join(parts[6:]) if len(parts) > 6 else "")
        result["error_class"] = klass
        result["legacy"] = False
    if len(parts) >= 5:
        try:
            result["attempts"] = max(1, int(parts[4].strip() or "1"))
        except ValueError:
            result["attempts"] = 1
    if len(parts) >= 6:
        result["next_retry_at"] = parts[5].strip()
    if len(parts) >= 7:
        result["reason"] = _clean("\t".join(parts[6:]))
    if default_arch and arch != default_arch:
        pass
    return result


def load_failures(path: Path | str | None, arch: str | None = None) -> list[dict]:
    if not path:
        return []
    p = Path(path)
    if not p.is_file():
        return []
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        entry = parse_failure_line(line)
        if entry is None:
            continue
        if arch is not None and entry["arch"] != arch:
            continue
        key = (entry["name"], entry["arch"])
        if key in seen:
            continue
        seen.add(key)
        entries.append(entry)
    return entries


def format_failure_line(entry: dict) -> str:
    return "\t".join([
        _clean(entry["name"], 256),
        _clean(entry.get("first_failed_at", ""), 64),
        _clean(entry.get("arch", ""), 32),
        _clean(entry.get("error_class", "transient:unknown"), 120),
        str(max(1, int(entry.get("attempts", 1) or 1))),
        _clean(entry.get("next_retry_at", ""), 64),
        _clean(entry.get("reason", ""), 300),
    ])


def load_all_lines(path: Path | str | None) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if not path:
        return out
    p = Path(path)
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        entry = parse_failure_line(line)
        if entry is None:
            continue
        out[(entry["name"], entry["arch"])] = entry
    return out


def write_failures(path: Path | str, entries: dict[tuple[str, str], dict]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        for key in sorted(entries):
            fh.write(format_failure_line(entries[key]) + "\n")
    os.replace(tmp, p)


def done_names(path: Path | str | None, arch: str) -> set[str]:
    names: set[str] = set()
    if not path:
        return names
    p = Path(path)
    if not p.is_file():
        return names
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 3 and parts[2] == arch and parts[0]:
            names.add(parts[0])
    return names


def record_failures(path: Path | str, arch: str, failures: list[dict],
                    now: datetime | str | None = None,
                    done_file: Path | str | None = None) -> dict:
    """Fusiona fallos nuevos con el TSV persistente y aplica backoff."""
    if arch not in ("x86_64", "aarch64"):
        raise FailurePolicyError(f"arquitectura inválida: {arch!r}")
    current = normalize_now(now)
    entries = load_all_lines(path)
    # Limpia fallos de este arch que ya estén hechos (p. ej. resueltos por
    # otra vía) y normaliza el resto al formato canónico de 7 columnas.
    done = done_names(done_file, arch)
    if done:
        for key in list(entries):
            if key[1] == arch and key[0] in done:
                del entries[key]
    new_count = 0
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        name = _clean(failure.get("name", ""), 256)
        if not name:
            continue
        reason = _clean(failure.get("reason", ""), 300)
        rc = failure.get("rc")
        try:
            rc = int(rc) if rc is not None and rc != "" else None
        except (TypeError, ValueError):
            rc = None
        klass, reason = normalize_class(failure.get("error_class"), reason, rc)
        key = (name, arch)
        prev = entries.get(key)
        independent = True
        if prev is not None:
            first = prev.get("first_failed_at") or format_time(current)
            prev_next = parse_time(prev.get("next_retry_at", ""))
            if is_reverifiable(klass) and is_reverifiable(prev.get("error_class", "")):
                # Confirmaciones independientes: no cuenta una observación
                # anterior al TTL acordado (p. ej. un reintento prematuro).
                if prev_next is not None and current < prev_next:
                    independent = False
            attempts = max(1, int(prev.get("attempts", 1) or 1)) + (
                1 if independent else 0)
        else:
            first = format_time(current)
            attempts = 1
            new_count += 1
        if is_reverifiable(klass):
            if attempts >= REVERIFY_CONFIRMATIONS:
                klass = klass + "-confirmed"
                next_retry = ""
            else:
                if prev is not None and not independent \
                        and prev.get("next_retry_at"):
                    next_retry = prev["next_retry_at"]
                else:
                    delay = reverify_delay_seconds(attempts)
                    next_retry = format_time(current + timedelta(seconds=delay))
        elif is_permanent(klass):
            next_retry = ""
        else:
            delay = retry_delay_seconds(attempts)
            next_retry = format_time(current + timedelta(seconds=delay))
        entries[key] = {
            "name": name,
            "first_failed_at": first,
            "arch": arch,
            "error_class": klass,
            "attempts": attempts,
            "next_retry_at": next_retry,
            "reason": reason,
        }
    write_failures(path, entries)
    return summarize_entries(
        [e for e in entries.values() if e.get("arch") == arch], current)


def summarize_entries(entries: list[dict], now: datetime | str | None = None) -> dict:
    current = normalize_now(now)
    permanent = []
    confirmed = []
    reverifiable = []
    recoverable = []
    due = []
    reverify_due = []
    for entry in entries:
        klass = entry.get("error_class", "")
        if is_permanent(klass):
            permanent.append(entry["name"])
            if is_reverifiable(klass):
                reverifiable.append(entry["name"])
                if is_due(entry, current):
                    reverify_due.append(entry["name"])
                    due.append(entry["name"])
            else:
                confirmed.append(entry["name"])
        else:
            recoverable.append(entry["name"])
            if is_due(entry, current):
                due.append(entry["name"])
    return {
        "total": len(entries),
        "permanent": len(permanent),
        "permanent_confirmed": len(confirmed),
        "reverify": len(reverifiable),
        "recoverable": len(recoverable),
        "retry_due": len(due),
        "reverify_due": len(reverify_due),
        "permanent_names": sorted(permanent),
        "confirmed_names": sorted(confirmed),
        "reverify_names": sorted(reverifiable),
        "recoverable_names": sorted(recoverable),
        "retry_due_names": sorted(due),
        "reverify_due_names": sorted(reverify_due),
    }


def summarize_file(path: Path | str | None, arch: str,
                   now: datetime | str | None = None) -> dict:
    return summarize_entries(load_failures(path, arch), now)


def cmd_classify(args: argparse.Namespace) -> int:
    klass, reason = classify_error(args.text, args.rc)
    print(json.dumps({"error_class": klass, "reason": reason,
                      "permanent": is_permanent(klass),
                      "reverifiable": is_reverifiable(klass)},
                     sort_keys=True))
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    failures: list[dict] = []
    if args.records_json:
        if args.records_json == "-":
            doc = json.load(sys.stdin)
        else:
            doc = json.loads(Path(args.records_json).read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            doc = doc.get("failures") or doc.get("entries") or []
        if not isinstance(doc, list):
            raise FailurePolicyError("--records-json debe ser una lista JSON")
        failures.extend(doc)
    # Forma compacta: nombre<TAB>motivo (opcionalmente TAB error_class).
    for raw in args.record or []:
        parts = raw.split("\t")
        if not parts or not parts[0].strip():
            continue
        entry = {"name": parts[0].strip()}
        if len(parts) >= 2:
            entry["reason"] = parts[1].strip()
        if len(parts) >= 3:
            entry["error_class"] = parts[2].strip()
        failures.append(entry)
    path = Path(args.failed_file)
    summary = record_failures(
        path, args.arch, failures, now=args.now, done_file=args.done_file)
    print(json.dumps(summary, sort_keys=True))
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    summary = summarize_file(args.failed_file, args.arch, now=args.now)
    print(json.dumps(summary, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("classify")
    p.add_argument("--text", default="")
    p.add_argument("--rc", type=int, default=None)
    p.set_defaults(func=cmd_classify)
    p = sub.add_parser("record")
    p.add_argument("--failed-file", required=True, type=Path)
    p.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    p.add_argument("--records-json", help="lista JSON (o - para stdin)")
    p.add_argument("--record", action="append", default=[],
                   help="nombre<TAB>motivo[<TAB>clase] (repetible)")
    p.add_argument("--done-file", type=Path)
    p.add_argument("--now")
    p.set_defaults(func=cmd_record)
    p = sub.add_parser("summary")
    p.add_argument("--failed-file", required=True, type=Path)
    p.add_argument("--arch", required=True, choices=("x86_64", "aarch64"))
    p.add_argument("--now")
    p.set_defaults(func=cmd_summary)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (FailurePolicyError, OSError, json.JSONDecodeError) as exc:
        print(f"failure-policy: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
