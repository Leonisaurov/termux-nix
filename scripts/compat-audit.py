#!/usr/bin/env python3
"""Auditoría estática offline de compatibilidad con el ecosistema Nix externo (M20).

Python stdlib, sin red, sin ejecutar payloads ni invocar Nix/readelf/ldd.
Dos modos fail-closed:

  derivations   Lee un JSON estilo `nix derivation show` (mapa drvPath ->
                objeto derivación, o un único objeto derivación) y valida:
                `system` exactamente `<arch>-android`; `builder`, `args` y
                `env` sin `/nix/store` ajeno al store configurado, sin
                `/usr/bin`, `/bin/bash`/`/bin/sh` de Linux, sin rutas glibc
                típicas ni `extra-platforms = ...linux`; coherencia del
                drvPath, outputs e inputs con el store configurado.
                Allowlist de builder: `$PREFIX/bin/...`, el store configurado
                (normalmente `$PREFIX/nix/store/...`) y `/system/bin/...`.
                El builder legítimo `$PREFIX/bin/bash` y un PATH con
                `$PREFIX/bin` NO se rechazan.

  store-paths   Valida una o varias raíces extraídas (`--store-path`, repetible)
                con `scripts/classify-autonomy.py` (importado, sin duplicar
                reglas). Acepta `autonomous`; `path-adaptable` solo con
                `--allow-adaptable` (se reporta como warning). Rechaza
                `wrapper`, `rebuild-required`, `special`, glibc explícita
                (PT_INTERP/DT_NEEDED), otro `e_machine` si `--arch` aplica y
                raíces sin ningún ELF/script reconocible. Nunca ejecuta el
                payload.

Salida: JSON determinista (claves ordenadas, entradas y hallazgos
ordenados) en stdout (y en `--out` si se indica) + resumen humano en stderr
(se omite con `--json`). Códigos: 0 todo compatible, 1 incompatibilidades,
2 uso/entrada inválida (nunca PASS).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import posixpath
import re
import shlex
import stat
import sys
from pathlib import Path

SCHEMA = 1
DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
DEFAULT_ARCH = "x86_64"
SUPPORTED_ARCHS = ("x86_64", "aarch64")
ELF_MACHINE_BY_ARCH = {"x86_64": "x86_64", "aarch64": "aarch64"}

# Rutas típicas de ecosistema GNU/Linux/glibc que no existen en Termux/Bionic.
# Los lookbehind evitan confundir sufijos dentro de `$PREFIX/...` (p. ej.
# `/data/data/com.termux/files/usr/bin/bash` o .../store/...-bash/bin/bash).
FOREIGN_STORE_RE = re.compile(
    r"(?<![A-Za-z0-9._+/-])/nix/store(?:/[A-Za-z0-9+._?=-]+)*")
USR_BIN_RE = re.compile(r"(?<![A-Za-z0-9._+/-])/usr/bin(?=$|[/\s:'\",;])")
LINUX_SHELL_RE = re.compile(
    r"(?<![A-Za-z0-9._+/-])/bin/(?:bash|sh)(?![A-Za-z0-9._+/-])")
GLIBC_REF_RE = re.compile(r"(?:ld-linux|ld-musl)")
GLIBC_SONAME_RE = re.compile(r"(?<![A-Za-z0-9._])libc\.so\.6(?![A-Za-z0-9._])")
EXTRA_PLATFORMS_RE = re.compile(r"extra-platforms\s*[:=]\s*([^\n;]*)")
# Componente `..` como token/ruta en builder/args/env (no confunde `a..b`).
TRAVERSAL_TEXT_RE = re.compile(
    r"(?:^|[/=:\s;,'\"(])\.\.(?:/|$|[\s;,:='\"()])")
# Token de ruta absoluta para normalizar con posixpath.normpath antes de
# aplicar las regex de detección.
ABS_PATH_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9._+/-])/[^\s:;,'\"()<>|&`]*")

MAX_INPUT_BYTES = 64 * 1024 * 1024

# Whitelist fail-closed de claves de derivación (formato antiguo y Nix 2.36
# con `inputs.drvs`/`inputs.srcs`). Cualquier otra clave => error de entrada.
DERIVATION_KEYS = frozenset({
    "name",
    "system",
    "builder",
    "args",
    "env",
    "outputs",
    "inputDrvs",
    "inputSrcs",
    "inputs",
    "drvPath",
})
INPUT_KEYS = frozenset({"drvs", "srcs"})
INPUT_DRV_VALUE_KEYS = frozenset({"outputs", "dynamicOutputs"})
DOCUMENT_KEYS = frozenset({"derivations", "version"})

# Sonames glibc típicos que delatan un binario no Bionic aunque el store
# configurado sea /nix/store (caso auditado explícitamente).
GLIBC_NEEDED_SONAMES = frozenset({
    "libc.so.6",
    "libm.so.6",
    "libdl.so.2",
    "libpthread.so.0",
    "librt.so.1",
    "libresolv.so.2",
})

SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}

_CLASSIFIER_MODULE = None


class AuditInputError(Exception):
    """Error de uso/entrada o estructura inválida (código 2, nunca PASS)."""


def _load_classifier():
    global _CLASSIFIER_MODULE
    if _CLASSIFIER_MODULE is None:
        path = Path(__file__).resolve().parent / "classify-autonomy.py"
        if not path.is_file():
            raise AuditInputError(
                f"classify-autonomy.py no encontrado junto al script: {path}")
        spec = importlib.util.spec_from_file_location(
            "compat_audit_classify_autonomy", path)
        if spec is None or spec.loader is None:
            raise AuditInputError("no se pudo cargar classify-autonomy.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _CLASSIFIER_MODULE = module
    return _CLASSIFIER_MODULE


def _norm_store(prefix: str, store_dir: str | None) -> str:
    if store_dir is not None and str(store_dir) != "":
        return str(store_dir).rstrip("/") or "/"
    pref = prefix.rstrip("/") or "/"
    return pref + "/nix/store"


def _is_store_direct_child(value: str, store_dir: str) -> bool:
    if not isinstance(value, str) or not value.startswith("/"):
        return False
    if "\x00" in value:
        return False
    sd = store_dir.rstrip("/") or "/"
    if posixpath.normpath(value) != value:
        return False
    if posixpath.dirname(value) != sd:
        return False
    base = posixpath.basename(value)
    return base not in ("", ".", "..")


def _has_dotdot_component(value: str) -> bool:
    return ".." in value.split("/")


def _norm_abs_path(value: str) -> str:
    """normpath POSIX colapsando también `//` inicial (normpath preserva `//`)."""
    norm = posixpath.normpath(value)
    if norm.startswith("//"):
        norm = "/" + norm.lstrip("/")
    return norm


def _normalize_text_paths(text: str) -> str:
    """Normaliza TODO token de ruta absoluto antes de aplicar las regex.

    Colapsa `//` inicial, `.` y `..` (p. ej. `//bin/sh`, `/./bin/sh`,
    `/bin/./sh`, `//usr/bin/env` quedan como `/bin/sh` o `/usr/bin/env`).
    """
    def repl(match: re.Match) -> str:
        return _norm_abs_path(match.group(0))

    return ABS_PATH_TOKEN_RE.sub(repl, text)


def _finding(severity: str, code: str, entry: str, detail: str,
             field: str = "") -> dict:
    return {
        "severity": severity,
        "code": code,
        "entry": entry,
        "field": field,
        "detail": detail,
    }


def _snippet(text: str, start: int, end: int, radius: int = 48) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    chunk = text[lo:hi].replace("\n", "\\n").replace("\r", "\\r")
    return chunk[:200]


# ---------------------------------------------------------------------------
# Derivaciones
# ---------------------------------------------------------------------------

def _scan_text_field(entry: str, field: str, text: str, store_dir: str,
                     findings: list) -> None:
    raw_text = text
    # `$ORIGIN/../lib` es una ruta relativa de runtime válida para RUNPATH/
    # RPATH; no es una ruta del sistema de archivos del build.
    traversal_text = re.sub(
        r"\$(?:\{ORIGIN\}|ORIGIN)(?:/\.\.)+", "$ORIGIN", raw_text)
    traversal = TRAVERSAL_TEXT_RE.search(traversal_text)
    if traversal:
        findings.append(_finding(
            "error", "drv-path-traversal", entry,
            f"componente `..` no permitido en ruta: "
            f"{_snippet(traversal_text, traversal.start(), traversal.end())}",
            field,
        ))
    # Normaliza tokens de ruta absolutos antes de escanear: evita que el
    # lookbehind de las regex se burle con `$PREFIX/bin/../../../../bin/sh`.
    text = _normalize_text_paths(raw_text)
    if store_dir != "/nix/store":
        match = FOREIGN_STORE_RE.search(text)
        if match:
            findings.append(_finding(
                "error", "drv-foreign-store-ref", entry,
                f"referencia a /nix/store ajeno al store configurado "
                f"({store_dir}): {_snippet(text, match.start(), match.end())}",
                field,
            ))
    match = USR_BIN_RE.search(text)
    if match:
        findings.append(_finding(
            "error", "drv-linux-binary-path", entry,
            f"ruta /usr/bin de Linux: "
            f"{_snippet(text, match.start(), match.end())}",
            field,
        ))
    match = LINUX_SHELL_RE.search(text)
    if match:
        findings.append(_finding(
            "error", "drv-linux-binary-path", entry,
            f"intérprete Linux /bin/bash|/bin/sh: "
            f"{_snippet(text, match.start(), match.end())}",
            field,
        ))
    match = GLIBC_REF_RE.search(text)
    if match:
        findings.append(_finding(
            "error", "drv-glibc-ref", entry,
            f"referencia a cargador glibc/musl: "
            f"{_snippet(text, match.start(), match.end())}",
            field,
        ))
    match = GLIBC_SONAME_RE.search(text)
    if match:
        findings.append(_finding(
            "error", "drv-glibc-ref", entry,
            f"referencia a libc.so.6 (glibc): "
            f"{_snippet(text, match.start(), match.end())}",
            field,
        ))
    match = EXTRA_PLATFORMS_RE.search(text)
    if match and "linux" in match.group(1).lower():
        findings.append(_finding(
            "error", "drv-extra-platforms-linux", entry,
            f"extra-platforms habilita plataformas Linux/glibc: "
            f"{_snippet(text, match.start(), match.end())}",
            field,
        ))


# Banderas de compilador/enlazador que llevan una ruta (AND-009).
# Se reconocen forma exacta + argumento separado, forma unida `-I/path` y
# forma `--flag=/path`. El orden importa: prefijos largos antes que `-I`/`-L`.
_SHORT_PATH_FLAGS = (
    "-isystem", "-idirafter", "-iquote", "-isysroot", "-iprefix",
    "-iwithprefixbefore", "-iwithprefix", "-include", "-imacros",
    "-rpath-link", "-rpath", "-I", "-L", "-F", "-B",
)
_LONG_PATH_FLAGS = (
    "--sysroot", "--include-directory", "--library-directory",
)


def _split_flag_tokens(text: str) -> list[str]:
    """Divide un campo en tokens tipo shell sin ejecutar nada."""
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.replace("\n", " ").replace("\t", " ").split()


def _flag_paths_in_tokens(
        tokens: list[str]) -> list[tuple[str, str, int, int]]:
    """Extrae (bandera, ruta, idx_bandera, idx_valor) de tokens."""
    out: list[tuple[str, str, int, int]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None

        if tok.startswith(("-Wl,", "-Wp,")):
            for flag, value, _fi, _vi in _flag_paths_in_tokens(
                    tok[4:].split(",")):
                out.append((flag, value, i, i))
            i += 1
            continue
        if tok == "-Xlinker" and nxt is not None and not nxt.startswith("-"):
            out.append(("-Xlinker", nxt, i, i + 1))
            i += 2
            continue

        handled = False
        for flag in _LONG_PATH_FLAGS:
            if tok == flag and nxt is not None and not nxt.startswith("-"):
                out.append((flag, nxt, i, i + 1))
                i += 2
                handled = True
                break
            if tok.startswith(flag + "="):
                out.append((flag, tok[len(flag) + 1:], i, i))
                i += 1
                handled = True
                break
        if handled:
            continue

        for flag in _SHORT_PATH_FLAGS:
            if tok == flag and nxt is not None and not nxt.startswith("-"):
                out.append((flag, nxt, i, i + 1))
                i += 2
                handled = True
                break
            if tok.startswith(flag) and len(tok) > len(flag):
                rest = tok[len(flag):]
                if flag in ("-include", "-imacros", "-iprefix",
                            "-iwithprefix", "-iwithprefixbefore",
                            "-rpath", "-rpath-link") and rest.startswith("-"):
                    continue
                if rest.startswith("="):
                    rest = rest[1:]
                if rest:
                    out.append((flag, rest, i, i))
                    i += 1
                    handled = True
                    break
        if handled:
            continue
        i += 1
    return out


def _flag_path_allowed(path: str, prefix: str, store_dir: str) -> bool:
    """Allowlist para rutas absolutas en banderas de compilación/enlace."""
    if not path.startswith("/"):
        return True
    norm = _norm_abs_path(path)
    pref = prefix.rstrip("/") or "/"
    sd = store_dir.rstrip("/") or "/"
    if norm == pref or norm.startswith(pref + "/"):
        return True
    if norm == sd or norm.startswith(sd + "/"):
        return True
    if norm.startswith("/system/") or norm == "/system":
        return True
    if norm in ("/dev/null", "/dev/stdin", "/dev/stdout", "/dev/stderr"):
        return True
    return False


def _audit_flag_paths_tokens(entry: str, tokens: list[str],
                             fields: list[str], prefix: str,
                             store_dir: str, findings: list) -> None:
    """Valida rutas unidas o separadas en banderas (AND-009)."""
    rpath_flags = {"-rpath", "-rpath-link", "--rpath", "--rpath-link"}
    for flag, value, flag_idx, value_idx in _flag_paths_in_tokens(tokens):
        field = fields[value_idx] if value_idx < len(fields) else fields[-1]
        flag_field = (fields[flag_idx]
                      if flag_idx < len(fields) else field)
        if not value or value == "-":
            continue
        if flag in rpath_flags and value.startswith("$"):
            # Rutas de runtime como $ORIGIN/../lib son legítimas.
            continue
        if _has_dotdot_component(value):
            findings.append(_finding(
                "error", "drv-path-traversal", entry,
                f"componente `..` en ruta de bandera {flag}: {value!r}",
                flag_field if flag_field else field,
            ))
            continue
        if value.startswith("$"):
            continue
        if not _flag_path_allowed(value, prefix, store_dir):
            findings.append(_finding(
                "error", "drv-flag-path-outside-allowlist", entry,
                f"ruta {value!r} de {flag} fuera de la allowlist "
                f"({prefix.rstrip('/')}, {store_dir}, /system)",
                field,
            ))
        _scan_text_field(entry, field, value, store_dir, findings)


def _audit_flag_paths(entry: str, field: str, text: str, prefix: str,
                      store_dir: str, findings: list) -> None:
    tokens = _split_flag_tokens(text)
    _audit_flag_paths_tokens(
        entry, tokens, [field] * len(tokens), prefix, store_dir, findings)


def _builder_allowed(builder: str, prefix: str, store_dir: str) -> bool:
    if not isinstance(builder, str) or not builder.startswith("/"):
        return False
    if "\x00" in builder or _has_dotdot_component(builder):
        return False
    norm = _norm_abs_path(builder)
    if not norm.startswith("/"):
        return False
    pref = prefix.rstrip("/") or "/"
    sd = store_dir.rstrip("/") or "/"
    if norm == pref or norm.startswith(pref + "/bin/"):
        return True
    if norm == sd or norm.startswith(sd + "/"):
        return True
    if norm.startswith("/system/bin/"):
        return True
    return False


def _is_derivation_object(obj: dict) -> bool:
    return any(k in obj for k in ("outputs", "builder", "system"))


def _output_path(entry_id: str, out_name: str, value) -> str:
    if isinstance(value, str):
        path = value
    elif isinstance(value, dict):
        path = value.get("path")
    else:
        raise AuditInputError(
            f"derivación {entry_id}: output {out_name!r} con tipo inválido")
    if not isinstance(path, str) or not path:
        raise AuditInputError(
            f"derivación {entry_id}: output {out_name!r} sin path válido")
    return path


def _parse_derivation_document(doc) -> list[tuple[str, dict]]:
    if not isinstance(doc, dict) or not doc:
        raise AuditInputError(
            "documento de derivaciones vacío o no es un objeto JSON")
    if "derivations" in doc or "version" in doc:
        unknown = sorted(set(doc) - DOCUMENT_KEYS)
        if unknown:
            raise AuditInputError(
                "claves top-level no reconocidas en documento: "
                + ", ".join(unknown))
        if "derivations" not in doc:
            raise AuditInputError(
                "documento con `version` sin `derivations`")
        if "version" in doc:
            version = doc["version"]
            if (not isinstance(version, int) or isinstance(version, bool)
                    or version <= 0):
                raise AuditInputError(
                    "`version` del documento debe ser entero positivo")
        derivations = doc["derivations"]
        if not isinstance(derivations, dict) or not derivations:
            raise AuditInputError(
                "`derivations` debe ser un objeto no vacío")
        entries: list[tuple[str, dict]] = []
        for key, value in derivations.items():
            if not isinstance(key, str) or not key:
                raise AuditInputError("clave de derivación inválida")
            if not isinstance(value, dict):
                raise AuditInputError(
                    f"derivación {key}: se esperaba un objeto JSON")
            entries.append((key, value))
        return entries
    if _is_derivation_object(doc):
        return [("", doc)]
    entries = []
    for key, value in doc.items():
        if not isinstance(key, str) or not key:
            raise AuditInputError("clave de derivación inválida")
        if not isinstance(value, dict):
            raise AuditInputError(
                f"derivación {key}: se esperaba un objeto JSON")
        entries.append((key, value))
    if not entries:
        raise AuditInputError("no hay derivaciones en el documento")
    return entries


def _audit_store_path_value(entry: str, field: str, value: str,
                            store_dir: str, code: str, findings: list,
                            label: str) -> None:
    if _has_dotdot_component(value):
        findings.append(_finding(
            "error", "drv-path-traversal", entry,
            f"componente `..` no permitido en {label}: {value!r}", field,
        ))
    if not _is_store_direct_child(value, store_dir):
        findings.append(_finding(
            "error", code, entry,
            f"{label} {value!r} no es hijo directo normalizado del store "
            f"configurado ({store_dir})", field,
        ))


def _parse_input_targets(display_id: str,
                         drv: dict) -> list[tuple[str, str, str]]:
    """Valida `inputDrvs`/`inputSrcs` (antiguo) o `inputs.drvs`/`srcs` (Nix 2.36)."""
    targets: list[tuple[str, str, str]] = []
    has_new = "inputs" in drv
    has_old = "inputDrvs" in drv or "inputSrcs" in drv
    if has_new and has_old:
        raise AuditInputError(
            f"derivación {display_id}: no mezclar `inputs` con "
            f"`inputDrvs`/`inputSrcs`")
    if has_new:
        inputs = drv["inputs"]
        if not isinstance(inputs, dict):
            raise AuditInputError(
                f"derivación {display_id}: `inputs` debe ser objeto")
        unknown = sorted(set(inputs) - INPUT_KEYS)
        if unknown:
            raise AuditInputError(
                f"derivación {display_id}: claves no reconocidas en `inputs`: "
                + ", ".join(unknown))
        drvs = inputs.get("drvs", {})
        if not isinstance(drvs, dict):
            raise AuditInputError(
                f"derivación {display_id}: `inputs.drvs` debe ser objeto")
        if any(not isinstance(k, str) for k in drvs):
            raise AuditInputError(
                f"derivación {display_id}: clave de inputs.drvs inválida")
        for key in sorted(drvs):
            value = drvs[key]
            if isinstance(value, list):
                if any(not isinstance(v, str) for v in value):
                    raise AuditInputError(
                        f"derivación {display_id}: inputs.drvs[{key!r}] debe "
                        f"ser lista de strings")
            elif isinstance(value, dict):
                unknown_val = sorted(set(value) - INPUT_DRV_VALUE_KEYS)
                if unknown_val:
                    raise AuditInputError(
                        f"derivación {display_id}: claves no reconocidas en "
                        f"inputs.drvs[{key!r}]: " + ", ".join(unknown_val))
                outs = value.get("outputs", [])
                if not isinstance(outs, list) or any(
                        not isinstance(v, str) for v in outs):
                    raise AuditInputError(
                        f"derivación {display_id}: "
                        f"inputs.drvs[{key!r}].outputs debe ser lista de strings")
                dyn = value.get("dynamicOutputs", {})
                if not isinstance(dyn, dict):
                    raise AuditInputError(
                        f"derivación {display_id}: "
                        f"inputs.drvs[{key!r}].dynamicOutputs debe ser objeto")
                if any(not isinstance(k, str) for k in dyn):
                    raise AuditInputError(
                        f"derivación {display_id}: clave de "
                        f"inputs.drvs[{key!r}].dynamicOutputs inválida")
                for dk in sorted(dyn):
                    dv = dyn[dk]
                    field = f"inputs.drvs.{key}.dynamicOutputs.{dk}"
                    if isinstance(dv, str):
                        if dv.startswith("/"):
                            targets.append((field, dv, field))
                    elif isinstance(dv, list):
                        if any(not isinstance(x, str) for x in dv):
                            raise AuditInputError(
                                f"derivación {display_id}: {field} debe ser "
                                f"lista de strings")
                        for idx, item in enumerate(dv):
                            if item.startswith("/"):
                                targets.append((
                                    f"{field}[{idx}]", item,
                                    "inputs.drvs.dynamicOutputs",
                                ))
                    else:
                        raise AuditInputError(
                            f"derivación {display_id}: {field} tipo inválido")
            else:
                raise AuditInputError(
                    f"derivación {display_id}: inputs.drvs[{key!r}] tipo inválido")
            targets.append((f"inputs.drvs.{key}", key, "inputs.drvs"))
        srcs = inputs.get("srcs", [])
        if not isinstance(srcs, list) or any(
                not isinstance(v, str) for v in srcs):
            raise AuditInputError(
                f"derivación {display_id}: `inputs.srcs` debe ser lista de strings")
        for value in sorted(srcs):
            targets.append(("inputs.srcs", value, "inputs.srcs"))
    else:
        input_drvs = drv.get("inputDrvs", {})
        if not isinstance(input_drvs, dict):
            raise AuditInputError(
                f"derivación {display_id}: `inputDrvs` debe ser objeto")
        if any(not isinstance(k, str) for k in input_drvs):
            raise AuditInputError(
                f"derivación {display_id}: clave de inputDrvs inválida")
        for key in sorted(input_drvs):
            value = input_drvs[key]
            if not isinstance(value, list) or any(
                    not isinstance(v, str) for v in value):
                raise AuditInputError(
                    f"derivación {display_id}: inputDrvs[{key!r}] debe ser "
                    f"lista de strings")
            targets.append((f"inputDrvs.{key}", key, "inputDrvs"))
        input_srcs = drv.get("inputSrcs", [])
        if not isinstance(input_srcs, list) or any(
                not isinstance(v, str) for v in input_srcs):
            raise AuditInputError(
                f"derivación {display_id}: `inputSrcs` debe ser lista de strings")
        for value in sorted(input_srcs):
            targets.append(("inputSrcs", value, "inputSrcs"))
    return targets


def _validate_derivation_object(entry_id: str, drv: dict,
                                arch: str, prefix: str,
                                store_dir: str) -> tuple[str, dict, list]:
    """Valida estructura; los errores de forma son AuditInputError (código 2)."""
    if not isinstance(drv, dict):
        raise AuditInputError(f"derivación {entry_id}: objeto esperado")
    drv_path = None
    if "drvPath" in drv:
        drv_path = drv["drvPath"]
        if not isinstance(drv_path, str) or not drv_path:
            raise AuditInputError(
                f"derivación {entry_id or '(inline)'}: `drvPath` debe ser "
                f"string no vacía")
        if not entry_id:
            entry_id = drv_path
    display_id = entry_id or "(inline)"
    unknown_keys = sorted(set(drv) - DERIVATION_KEYS)
    if unknown_keys:
        raise AuditInputError(
            f"derivación {display_id}: claves no reconocidas: "
            + ", ".join(unknown_keys))

    system = drv.get("system")
    if not isinstance(system, str) or not system:
        raise AuditInputError(
            f"derivación {display_id}: falta `system` (string no vacío)")
    builder = drv.get("builder")
    if not isinstance(builder, str) or not builder:
        raise AuditInputError(
            f"derivación {display_id}: falta `builder` (string no vacío)")
    outputs = drv.get("outputs")
    if not isinstance(outputs, dict) or not outputs:
        raise AuditInputError(
            f"derivación {display_id}: `outputs` debe ser un objeto no vacío")
    output_paths: dict[str, str] = {}
    for out_name in outputs:
        if not isinstance(out_name, str) or not out_name:
            raise AuditInputError(
                f"derivación {display_id}: nombre de output inválido")
        output_paths[out_name] = _output_path(
            display_id, out_name, outputs[out_name])

    args = drv.get("args", [])
    if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
        raise AuditInputError(
            f"derivación {display_id}: `args` debe ser lista de strings")
    env = drv.get("env", {})
    if not isinstance(env, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in env.items()):
        raise AuditInputError(
            f"derivación {display_id}: `env` debe ser objeto str->str")

    targets = _parse_input_targets(display_id, drv)
    if "name" in drv and not isinstance(drv["name"], str):
        raise AuditInputError(
            f"derivación {display_id}: `name` debe ser string")

    expected_system = f"{arch}-android"
    if system != expected_system:
        if not system.endswith("-android"):
            code = "drv-system-not-android"
            detail = (f"system={system!r} no es Android; "
                      f"esperado {expected_system!r}")
        else:
            code = "drv-system-arch-mismatch"
            detail = (f"system={system!r} no coincide con la arquitectura "
                      f"configurada ({expected_system!r})")
        findings = [_finding("error", code, display_id, detail, "system")]
    else:
        findings = []

    drv_paths: list[tuple[str, str]] = []
    if entry_id:
        drv_paths.append(("drvPath", entry_id))
    if drv_path is not None and drv_path != entry_id:
        drv_paths.append(("drvPath", drv_path))
    for field, value in drv_paths:
        _audit_store_path_value(
            display_id, field, value, store_dir, "drv-path-store-mismatch",
            findings, "drvPath")

    for out_name in sorted(output_paths):
        _audit_store_path_value(
            display_id, f"outputs.{out_name}", output_paths[out_name],
            store_dir, "drv-output-store-mismatch", findings,
            f"output {out_name}")

    for field, value, label in sorted(targets):
        _audit_store_path_value(
            display_id, field, value, store_dir,
            "drv-input-store-mismatch", findings, label)

    if not _builder_allowed(builder, prefix, store_dir):
        findings.append(_finding(
            "error", "drv-builder-outside-allowlist", display_id,
            f"builder={builder!r} fuera de la allowlist "
            f"({prefix.rstrip('/')}/bin, {store_dir}, /system/bin)",
            "builder",
        ))

    _scan_text_field(display_id, "builder", builder, store_dir, findings)
    for index, value in enumerate(args):
        _scan_text_field(display_id, f"args[{index}]", value,
                         store_dir, findings)
    if args:
        _audit_flag_paths_tokens(
            display_id, list(args), [f"args[{i}]" for i in range(len(args))],
            prefix, store_dir, findings)
    for key in sorted(env):
        field = f"env.{key}"
        _scan_text_field(display_id, field, env[key], store_dir, findings)
        _audit_flag_paths(display_id, field, env[key], prefix, store_dir,
                          findings)
    # Deduplica hallazgos idénticos (p. ej. ruta separada vista por el
    # escaneo de texto y por el validador de banderas).
    deduped: list[dict] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for f in findings:
        key = (f["severity"], f["code"], f["entry"], f["field"],
               f["detail"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(f)
    findings[:] = deduped

    entry = {
        "kind": "derivation",
        "id": display_id,
        "name": drv.get("name", ""),
        "system": system,
        "builder": builder,
        "outputs": {name: output_paths[name] for name in sorted(output_paths)},
        "compatible": not any(f["severity"] == "error" for f in findings),
    }
    return display_id, entry, findings


def audit_derivations(doc, arch: str, prefix: str,
                      store_dir: str | None) -> dict:
    if arch not in SUPPORTED_ARCHS:
        raise AuditInputError(f"arquitectura no soportada: {arch!r}")
    sd = _norm_store(prefix, store_dir)
    parsed = _parse_derivation_document(doc)
    # Orden determinista por id independientemente del orden del JSON de entrada.
    ordered: list[tuple[str, str, dict]] = []
    for key, drv in parsed:
        if key:
            ident = key
        else:
            candidate = drv.get("drvPath")
            ident = candidate if isinstance(candidate, str) and candidate \
                else "(inline)"
        ordered.append((ident, key, drv))
    ordered.sort(key=lambda item: item[0])
    entries: list[dict] = []
    findings: list[dict] = []
    for _, key, drv in ordered:
        _, entry, entry_findings = _validate_derivation_object(
            key, drv, arch, prefix, sd)
        entries.append(entry)
        findings.extend(entry_findings)
    findings.sort(key=lambda f: (
        SEVERITY_RANK[f["severity"]], f["code"], f["entry"],
        f["field"], f["detail"]))
    compatible = not any(f["severity"] == "error" for f in findings)
    return _document(
        mode="derivations", arch=arch, prefix=prefix, store_dir=sd,
        allow_adaptable=False, entries=entries, findings=findings,
        compatible=compatible,
    )


# ---------------------------------------------------------------------------
# Store paths externos
# ---------------------------------------------------------------------------

def _iter_regular_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            full = Path(dirpath) / name
            try:
                st = full.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            try:
                rel = full.relative_to(root).as_posix()
            except ValueError:
                rel = str(full)
            yield rel, full


def _inspect_payload(root: Path, classifier) -> tuple[bool, list[tuple[str, str]]]:
    """Detecta ELF/script reconocible y rutas glibc explícitas sin ejecutar."""
    recognized = False
    glibc_hits: list[tuple[str, str]] = []
    for rel, path in _iter_regular_files(root):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if data.startswith(b"\x7fELF"):
            recognized = True
            info = classifier.parse_elf(data)
            if not info.get("ok"):
                continue
            interp = info.get("interp")
            if interp:
                base = interp.rsplit("/", 1)[-1]
                if ("ld-linux" in interp or "ld-musl" in interp
                        or base in ("ld.so", "ld.so.1")):
                    glibc_hits.append((
                        "store-path-glibc-interp",
                        f"{rel}: PT_INTERP no Bionic: {interp}",
                    ))
            for soname in info.get("needed", []):
                base = soname.rsplit("/", 1)[-1]
                if (base in GLIBC_NEEDED_SONAMES
                        or base.startswith("libc.so.6")):
                    glibc_hits.append((
                        "store-path-glibc-needed",
                        f"{rel}: DT_NEEDED glibc: {soname}",
                    ))
        elif data.startswith(b"#!"):
            recognized = True
    return recognized, glibc_hits


def _audit_one_store_path(path_str: str, arch: str, prefix: str,
                          store_dir: str, allow_adaptable: bool) -> tuple[dict, list]:
    if arch not in SUPPORTED_ARCHS:
        raise AuditInputError(f"arquitectura no soportada: {arch!r}")
    if not path_str or "\x00" in path_str:
        raise AuditInputError(f"store path inválido: {path_str!r}")
    root = Path(path_str)
    if not root.exists():
        raise AuditInputError(f"store path inexistente: {path_str}")
    if not root.is_dir():
        raise AuditInputError(f"store path no es directorio: {path_str}")
    try:
        with os.scandir(root):
            pass
    except OSError as exc:
        raise AuditInputError(
            f"store path sin permisos de lectura: {path_str}: {exc}")

    classifier = _load_classifier()
    try:
        result = classifier.classify_root(
            root, prefix=prefix, store_dir=store_dir)
    except Exception as exc:  # fail-closed: jamás PASS por excepción
        raise AuditInputError(
            f"clasificador falló para {path_str}: "
            f"{type(exc).__name__}: {exc}")

    cls = result.get("class")
    if cls not in classifier.CLASSES:
        raise AuditInputError(
            f"clase inesperada del clasificador para {path_str}: {cls!r}")

    entry_id = result.get("root", str(root))
    findings: list[dict] = []

    accepted_classes = {"autonomous"}
    if allow_adaptable:
        accepted_classes.add("path-adaptable")
    if cls not in accepted_classes:
        findings.append(_finding(
            "error", "store-path-class-unsupported", entry_id,
            f"clase {cls} no aceptada (solo autonomous"
            + (", path-adaptable con --allow-adaptable)" if allow_adaptable
               else "; path-adaptable requiere --allow-adaptable)"),
        ))
    if cls == "path-adaptable" and allow_adaptable:
        findings.append(_finding(
            "warning", "store-path-adaptable-allowed", entry_id,
            "clase path-adaptable aceptada explícitamente con "
            "--allow-adaptable; requiere adaptación de rutas en empaquetado",
        ))

    for f in result.get("findings", []):
        f_cls = f.get("class")
        if f_cls == "autonomous":
            continue
        code = "classifier-" + str(f.get("type", "unknown"))
        detail = f"{f_cls}: {f.get('file', '')}: {f.get('detail', '')}"
        if allow_adaptable and f_cls == "path-adaptable":
            findings.append(_finding(
                "warning", code, entry_id,
                f"permitido por --allow-adaptable; {detail}",
            ))
        else:
            findings.append(_finding("error", code, entry_id, detail))

    if cls == "autonomous" and not any(
            f["severity"] == "error" for f in findings):
        # Sin hallazgos de error del clasificador; sigue la inspección propia.
        pass

    expected_machine = ELF_MACHINE_BY_ARCH[arch]
    architectures = sorted(set(result.get("architectures") or []))
    bad_arch = [a for a in architectures if a != expected_machine]
    if bad_arch:
        findings.append(_finding(
            "error", "store-path-arch-mismatch", entry_id,
            f"e_machine {', '.join(bad_arch)} no coincide con --arch "
            f"{arch} (esperado {expected_machine})",
        ))

    recognized, glibc_hits = _inspect_payload(root, classifier)
    if not recognized:
        findings.append(_finding(
            "error", "store-path-unrecognized", entry_id,
            "sin ELF ni script reconocible en la raíz del store path",
        ))
    for code, detail in sorted(glibc_hits):
        findings.append(_finding("error", code, entry_id, detail))

    entry = {
        "kind": "store-path",
        "id": entry_id,
        "pname": result.get("pname", ""),
        "class": cls,
        "compatible": not any(f["severity"] == "error" for f in findings),
    }
    if architectures:
        entry["architectures"] = architectures
    return entry, findings


def audit_store_paths(paths: list[str], arch: str, prefix: str,
                      store_dir: str | None,
                      allow_adaptable: bool) -> dict:
    if arch not in SUPPORTED_ARCHS:
        raise AuditInputError(f"arquitectura no soportada: {arch!r}")
    sd = _norm_store(prefix, store_dir)
    if not paths:
        raise AuditInputError("se requiere al menos un --store-path")
    unique_paths = sorted(set(paths))
    entries: list[dict] = []
    findings: list[dict] = []
    for path_str in unique_paths:
        entry, entry_findings = _audit_one_store_path(
            path_str, arch, prefix, sd, allow_adaptable)
        entries.append(entry)
        findings.extend(entry_findings)
    entries.sort(key=lambda e: e["id"])
    findings.sort(key=lambda f: (
        SEVERITY_RANK[f["severity"]], f["code"], f["entry"],
        f["field"], f["detail"]))
    compatible = not any(f["severity"] == "error" for f in findings)
    return _document(
        mode="store-paths", arch=arch, prefix=prefix, store_dir=sd,
        allow_adaptable=allow_adaptable, entries=entries,
        findings=findings, compatible=compatible,
    )


# ---------------------------------------------------------------------------
# Documento, CLI y salida
# ---------------------------------------------------------------------------

def _document(*, mode: str, arch: str, prefix: str, store_dir: str,
              allow_adaptable: bool, entries: list, findings: list,
              compatible: bool) -> dict:
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    compatible_entries = sum(1 for e in entries if e.get("compatible"))
    return {
        "schema": SCHEMA,
        "mode": mode,
        "arch": arch,
        "prefix": prefix,
        "storeDir": store_dir,
        "allowAdaptable": bool(allow_adaptable),
        "compatible": bool(compatible),
        "entries": entries,
        "findings": findings,
        "summary": {
            "total": len(entries),
            "compatible": compatible_entries,
            "incompatible": len(entries) - compatible_entries,
            "errors": errors,
            "warnings": warnings,
        },
    }


def error_document(*, mode: str, message: str, arch: str, prefix: str,
                   store_dir: str | None, allow_adaptable: bool) -> dict:
    sd = _norm_store(prefix, store_dir)
    return {
        "schema": SCHEMA,
        "mode": mode,
        "arch": arch,
        "prefix": prefix,
        "storeDir": sd,
        "allowAdaptable": bool(allow_adaptable),
        "compatible": False,
        "error": message,
        "entries": [],
        "findings": [],
        "summary": {
            "total": 0,
            "compatible": 0,
            "incompatible": 0,
            "errors": 0,
            "warnings": 0,
        },
    }


def json_document(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def format_summary(doc: dict) -> str:
    lines = [
        f"mode: {doc['mode']}",
        f"arch: {doc['arch']}",
        f"prefix: {doc['prefix']}",
        f"storeDir: {doc['storeDir']}",
        f"compatible: {'true' if doc['compatible'] else 'false'}",
        f"entries: {doc['summary']['total']} "
        f"(compatible {doc['summary']['compatible']}, "
        f"incompatible {doc['summary']['incompatible']})",
        f"findings: {doc['summary']['errors']} error, "
        f"{doc['summary']['warnings']} warning",
    ]
    if doc.get("error"):
        lines.append(f"error: {doc['error']}")
    for entry in doc["entries"]:
        lines.append(
            f"{'OK' if entry['compatible'] else 'NO'}\t{entry['kind']}\t"
            f"{entry['id']}")
    for finding in doc["findings"]:
        if finding["severity"] == "error":
            lines.append(
                f"  {finding['severity']}\t{finding['code']}\t"
                f"{finding['entry']}\t{finding['detail']}")
    return "\n".join(lines) + "\n"


def _write_out(path: Path, text: str) -> bool:
    try:
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"error: no se pudo escribir {path}: {exc}", file=sys.stderr)
        return False
    return True


def _read_text_source(source: str) -> str:
    """Lee entrada UTF-8 con límite de tamaño; errores => AuditInputError."""
    if source == "-":
        stream = getattr(sys.stdin, "buffer", None)
        if stream is not None:
            try:
                data = stream.read(MAX_INPUT_BYTES + 1)
            except OSError as exc:
                raise AuditInputError(f"no se pudo leer stdin: {exc}")
            if len(data) > MAX_INPUT_BYTES:
                raise AuditInputError(
                    f"stdin: tamaño excede el máximo permitido "
                    f"({MAX_INPUT_BYTES} bytes)")
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AuditInputError(
                    f"stdin: entrada no es UTF-8 válido: {exc}")
        try:
            text = sys.stdin.read(MAX_INPUT_BYTES + 1)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise AuditInputError(
                f"no se pudo leer stdin: {type(exc).__name__}: {exc}")
        if len(text) > MAX_INPUT_BYTES:
            raise AuditInputError(
                f"stdin: tamaño excede el máximo permitido "
                f"({MAX_INPUT_BYTES} bytes)")
        return text
    path = Path(source)
    if not path.is_file():
        raise AuditInputError(f"entrada inexistente o no es archivo: {path}")
    try:
        with path.open("rb") as handle:
            # Lectura acotada (evita TOCTOU entre stat y read y archivos gigantes).
            data = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise AuditInputError(f"no se pudo leer {path}: {exc}")
    if len(data) > MAX_INPUT_BYTES:
        raise AuditInputError(
            f"{path}: tamaño excede el máximo permitido "
            f"({MAX_INPUT_BYTES} bytes)")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AuditInputError(f"{path}: entrada no es UTF-8 válido: {exc}")


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--arch", choices=SUPPORTED_ARCHS, default=DEFAULT_ARCH,
        help=f"arquitectura Android objetivo (default: {DEFAULT_ARCH})")
    common.add_argument(
        "--prefix", default=DEFAULT_PREFIX,
        help=f"prefijo lógico de Termux (default: {DEFAULT_PREFIX})")
    common.add_argument(
        "--store-dir", default=None,
        help="store lógico configurado (default: $PREFIX/nix/store)")
    common.add_argument(
        "--out", type=Path, default=None,
        help="escribe el JSON a este archivo")
    common.add_argument(
        "--json", action="store_true",
        help="stdout solo JSON (omite el resumen humano en stderr)")

    ap = argparse.ArgumentParser(
        description="Auditoría estática offline de compatibilidad con el "
                    "ecosistema Nix externo (Termux/Bionic, fail-closed)")
    sub = ap.add_subparsers(dest="command", required=True)
    p_drv = sub.add_parser(
        "derivations", parents=[common],
        help="audita JSON estilo `nix derivation show`")
    p_drv.add_argument(
        "input", nargs="?", default="-",
        help="archivo JSON de derivaciones, o - para stdin (default: -)")
    p_store = sub.add_parser(
        "store-paths", parents=[common],
        help="audita raíces extraídas de store paths externos")
    p_store.add_argument(
        "--store-path", dest="store_paths", action="append", default=[],
        required=True,
        help="raíz extraída de un store path (repetible)")
    p_store.add_argument(
        "--allow-adaptable", action="store_true",
        help="acepta la clase path-adaptable reportándola como warning")
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    mode = args.command
    prefix = args.prefix
    store_dir = args.store_dir
    allow_adaptable = bool(getattr(args, "allow_adaptable", False))
    error_message = None
    result = None
    try:
        if mode == "derivations":
            text = _read_text_source(args.input)
            try:
                doc = json.loads(text)
            except json.JSONDecodeError as exc:
                raise AuditInputError(f"JSON inválido: {exc}")
            except RecursionError as exc:
                raise AuditInputError(
                    f"JSON demasiado profundo: {type(exc).__name__}")
            except ValueError as exc:
                raise AuditInputError(
                    f"JSON inválido: {type(exc).__name__}: {exc}")
            result = audit_derivations(
                doc, args.arch, prefix, store_dir)
        else:
            result = audit_store_paths(
                list(args.store_paths), args.arch, prefix, store_dir,
                allow_adaptable)
    except AuditInputError as exc:
        error_message = str(exc)
    except (UnicodeDecodeError, RecursionError, ValueError, OSError) as exc:
        error_message = f"entrada inválida: {type(exc).__name__}: {exc}"

    if error_message is not None:
        result = error_document(
            mode=mode, message=error_message, arch=args.arch, prefix=prefix,
            store_dir=store_dir, allow_adaptable=allow_adaptable)
        text = json_document(result)
        if args.out and not _write_out(args.out, text):
            sys.stdout.write(text)
            return 2
        sys.stdout.write(text)
        print(f"error: {error_message}", file=sys.stderr)
        if not args.json:
            sys.stderr.write(format_summary(result))
        return 2

    text = json_document(result)
    if args.out and not _write_out(args.out, text):
        return 2
    sys.stdout.write(text)
    if not args.json:
        sys.stderr.write(format_summary(result))
    return 0 if result["compatible"] else 1


if __name__ == "__main__":
    sys.exit(main())
