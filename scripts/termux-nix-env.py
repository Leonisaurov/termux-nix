#!/usr/bin/env python3
"""Perfiles declarativos de Termux Nix (pequeño planificador sobre Nix).

No sustituye a Nix: usa ``nix build`` para resolver y materializar los
paquetes declarados, ``nix profile`` para mantener generaciones Nix reales en
un perfil aislado por nombre y ``nix profile rollback`` para recuperar la
generación anterior. El perfil compartido por defecto y los paquetes
instalados manualmente no se tocan.

Cada perfil vive en ``$NIX_ROOT/var/nix/profiles/declarative/<nombre>`` (sus
generaciones son GC roots de Nix). El estado declarativo (spec + historial
lógico por apply) vive en ``$NIX_ROOT/var/lib/termux-nix/envs/<nombre>``.

Spec JSON (schema 1):
  {
    "schema": 1,
    "flake": "tarball+https://.../termux-multiarch-<id>.tar.gz",
    "packages": ["s2-zlib", "hello"],
    "variables": {"FOO": "bar"}
  }

Subcomandos:
  plan --profile NOMBRE [--spec FILE] [--json]
  diff --profile NOMBRE [--spec FILE] [--json]     alias de plan
  apply --profile NOMBRE [--spec FILE] --yes [--json]
  rollback --profile NOMBRE --yes [--json]
  show --profile NOMBRE [--json]
  run --profile NOMBRE -- COMANDO [ARGS...]
  list [--json]
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SPEC_KEYS = {"schema", "flake", "packages", "variables", "description"}
BUILD_TIMEOUT = int(os.environ.get("TERMUX_NIX_ENV_BUILD_TIMEOUT", "900"))
PROFILE_TIMEOUT = int(os.environ.get("TERMUX_NIX_ENV_TIMEOUT", "300"))


class EnvError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def _prefix() -> Path:
    return Path(os.environ.get("PREFIX") or "/data/data/com.termux/files/usr")


def nix_root() -> Path:
    return Path(os.environ.get("NIX_ROOT") or (_prefix() / "nix"))


def profiles_dir() -> Path:
    return nix_root() / "var/nix/profiles/declarative"


def state_dir() -> Path:
    return nix_root() / "var/lib/termux-nix/envs"


def nix_bin() -> str:
    return os.environ.get("NIX_BIN") or "nix"


def nix_env() -> dict:
    env = dict(os.environ)
    if not env.get("NIX_CONF_DIR"):
        conf = nix_root() / "etc"
        if (conf / "nix.conf").is_file():
            env["NIX_CONF_DIR"] = str(conf)
    return env


def validate_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise EnvError(f"nombre de perfil inválido: {name!r}", 2)
    if name in (".", ".."):
        raise EnvError(f"nombre de perfil inválido: {name!r}", 2)
    return name


def profile_path(name: str) -> Path:
    return profiles_dir() / validate_name(name)


def profile_state(name: str) -> Path:
    return state_dir() / validate_name(name)


def spec_path_default(name: str) -> Path:
    return profile_state(name) / "spec.json"


def history_path(name: str) -> Path:
    return profile_state(name) / "history.json"


def lock_path(name: str) -> Path:
    return profile_state(name) / "lock"


def tx_path(name: str) -> Path:
    return profile_state(name) / "tx.json"


def _strict_json_loads(text: str, what: str, code: int = 1):
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise EnvError(f"{what}: clave duplicada: {key}", code)
            doc[key] = value
        return doc

    def no_const(value):
        raise EnvError(f"{what}: constante JSON no permitida: {value}", code)

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except EnvError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise EnvError(f"{what}: JSON inválido: {exc}", code) from exc


def _load_json_file(path: Path, what: str, code: int = 1):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EnvError(f"no se pudo leer {what} ({path}): {exc}", code) from exc
    except UnicodeDecodeError as exc:
        raise EnvError(
            f"{what} no es UTF-8 válido ({path}): {exc}", code) from exc
    return _strict_json_loads(text, what, code)


def validate_spec(raw) -> dict:
    if not isinstance(raw, dict):
        raise EnvError("spec debe ser un objeto JSON", 2)
    unknown = sorted(set(raw) - SPEC_KEYS)
    if unknown:
        raise EnvError(f"spec con claves desconocidas: {unknown}", 2)
    if type(raw.get("schema")) is not int or raw.get("schema") != 1:
        raise EnvError("spec.schema debe ser 1", 2)
    flake = raw.get("flake")
    if not isinstance(flake, str) or not flake.strip():
        raise EnvError("spec.flake debe ser texto no vacío", 2)
    flake = flake.strip()
    if any(c.isspace() for c in flake):
        raise EnvError("spec.flake no puede contener espacios", 2)
    packages = raw.get("packages")
    if not isinstance(packages, list) or not packages:
        raise EnvError("spec.packages debe ser una lista no vacía", 2)
    clean_packages: list[str] = []
    for item in packages:
        if not isinstance(item, str) or not item.strip() \
                or any(c.isspace() for c in item) or "#" in item:
            raise EnvError(f"spec.packages contiene atributo inválido: {item!r}", 2)
        if item in clean_packages:
            raise EnvError(f"spec.packages duplicado: {item!r}", 2)
        clean_packages.append(item)
    variables = raw.get("variables", {})
    if not isinstance(variables, dict):
        raise EnvError("spec.variables debe ser un objeto", 2)
    clean_vars: dict[str, str] = {}
    for key, value in variables.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise EnvError(f"variable inválida en spec.variables: {key!r}", 2)
        if not isinstance(value, str):
            raise EnvError(f"valor de variable no textual: {key!r}", 2)
        clean_vars[key] = value
    description = raw.get("description", "")
    if not isinstance(description, str):
        raise EnvError("spec.description debe ser texto", 2)
    out = {
        "schema": 1,
        "flake": flake,
        "packages": clean_packages,
        "variables": clean_vars,
    }
    if description:
        out["description"] = description
    return out


def load_spec_file(path: Path) -> dict:
    try:
        raw = _load_json_file(path, "spec", 2)
    except EnvError as exc:
        raise EnvError(str(exc), 2) from exc
    return validate_spec(raw)


def load_saved_spec(name: str) -> dict:
    path = spec_path_default(name)
    if not os.path.lexists(path):
        raise EnvError(f"perfil {name!r} sin spec declarativo guardado ({path})")
    if not path.is_file():
        raise EnvError(f"spec declarativo no es un fichero legible: {path}")
    return load_spec_file(path)


def _run_nix(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [nix_bin(), *args], capture_output=True, text=True,
            timeout=timeout, env=nix_env(), check=False)
    except FileNotFoundError as exc:
        raise EnvError("no se encontró 'nix' en PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise EnvError(f"nix {' '.join(args[:2])} agotó {timeout}s") from exc


def resolve_packages(spec: dict) -> dict[str, str]:
    flake = spec["flake"]
    resolved: dict[str, str] = {}
    for attr in spec["packages"]:
        installable = f"{flake}#{attr}"
        proc = _run_nix([
            "build", "--no-link", "--print-out-paths", installable,
        ], BUILD_TIMEOUT)
        if proc.returncode != 0:
            tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-12:])
            raise EnvError(
                f"nix build {installable} falló (rc={proc.returncode})\n{tail}")
        paths = [line.strip() for line in proc.stdout.splitlines()
                 if line.strip()]
        uniq = sorted(set(paths))
        if len(uniq) != 1 or not uniq[0].startswith("/"):
            raise EnvError(
                f"nix build {installable} devolvió salidas inesperadas: {paths!r}")
        path = uniq[0]
        if not os.path.isdir(path):
            raise EnvError(f"salida de {installable} no es directorio: {path}")
        resolved[attr] = path
    return resolved


def active_paths(name: str) -> list[str]:
    profile = profile_path(name)
    if not os.path.lexists(profile):
        return []
    proc = _run_nix([
        "profile", "list", "--profile", str(profile), "--json",
    ], PROFILE_TIMEOUT)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-8:])
        raise EnvError(
            f"nix profile list --profile {profile} falló (rc={proc.returncode})\n{tail}")
    try:
        doc = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise EnvError(f"salida JSON inválida de nix profile list: {exc}") from exc
    elements = doc.get("elements", doc) if isinstance(doc, dict) else doc
    paths: set[str] = set()
    if isinstance(elements, dict):
        iterable = elements.values()
    elif isinstance(elements, list):
        iterable = elements
    else:
        raise EnvError("estructura inesperada en nix profile list --json")
    for el in iterable:
        if not isinstance(el, dict):
            continue
        if el.get("active") is False:
            continue
        for path in el.get("storePaths") or []:
            if isinstance(path, str) and path.startswith("/"):
                paths.add(path)
    return sorted(paths)


def make_plan(name: str, spec: dict) -> dict:
    resolved = resolve_packages(spec)
    desired = sorted(set(resolved.values()))
    current = active_paths(name)
    current_set, desired_set = set(current), set(desired)
    add = sorted(desired_set - current_set)
    remove = sorted(current_set - desired_set)
    keep = sorted(current_set & desired_set)
    path_attrs: dict[str, list[str]] = {}
    for attr, path in resolved.items():
        path_attrs.setdefault(path, []).append(attr)
    profile = profile_path(name)
    link = os.readlink(profile) if os.path.islink(profile) else None
    return {
        "schema": 1,
        "profile": str(profile),
        "profileName": name,
        "link": link,
        "flake": spec["flake"],
        "resolved": resolved,
        "desired": desired,
        "current": current,
        "add": add,
        "remove": remove,
        "keep": keep,
        "changed": bool(add or remove),
        "noop": not (add or remove),
        "pathAttrs": path_attrs,
    }


def format_plan(plan: dict) -> str:
    lines = [f"perfil: {plan['profileName']} ({plan['profile']})",
             f"flake: {plan['flake']}",
             f"actual: {len(plan['current'])} paths; deseado: {len(plan['desired'])} paths"]
    if plan["noop"]:
        lines.append("NO-OP: el perfil ya coincide con la spec")
    for path in plan["add"]:
        attrs = ",".join(plan["pathAttrs"].get(path, []))
        lines.append(f"ADD    {path}" + (f"  [{attrs}]" if attrs else ""))
    for path in plan["remove"]:
        lines.append(f"REMOVE {path}")
    for path in plan["keep"]:
        attrs = ",".join(plan["pathAttrs"].get(path, []))
        lines.append(f"KEEP   {path}" + (f"  [{attrs}]" if attrs else ""))
    return "\n".join(lines)


def _validate_history(doc, path) -> list[dict]:
    if not isinstance(doc, list):
        raise EnvError(f"historial declarativo inválido ({path}): se esperaba una lista")
    for idx, entry in enumerate(doc):
        if not isinstance(entry, dict):
            raise EnvError(
                f"historial declarativo inválido ({path}): entrada {idx} no es objeto")
        link = entry.get("link")
        if link is not None and not isinstance(link, str):
            raise EnvError(
                f"historial declarativo inválido ({path}): link de entrada {idx}")
        paths = entry.get("paths")
        if paths is not None and (
                not isinstance(paths, list)
                or any(not isinstance(p, str) for p in paths)):
            raise EnvError(
                f"historial declarativo inválido ({path}): paths de entrada {idx}")
        if entry.get("spec") is not None:
            try:
                validate_spec(entry["spec"])
            except EnvError as exc:
                raise EnvError(
                    f"historial declarativo inválido ({path}): "
                    f"spec de entrada {idx}: {exc}", 1) from exc
    return doc


def read_history(name: str) -> list[dict]:
    path = history_path(name)
    if not os.path.lexists(path):
        return []
    if not path.is_file():
        raise EnvError(f"historial declarativo no es un fichero legible ({path})")
    doc = _load_json_file(path, "historial declarativo")
    return _validate_history(doc, path)


def write_json_atomic(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        # Fsync del directorio padre para que el rename sea durable.
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ProfileLock:
    def __init__(self, name: str):
        self.name = name
        self.fh = None

    def __enter__(self):
        path = lock_path(self.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(path, "w", encoding="utf-8")
        try:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.fh.close()
            self.fh = None
            raise EnvError(f"perfil {self.name!r} ocupado por otra operación") from exc
        return self

    def __exit__(self, *exc):
        if self.fh is not None:
            try:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            finally:
                self.fh.close()
                self.fh = None


def _profile_link(name: str) -> str | None:
    profile = profile_path(name)
    if os.path.islink(profile):
        return os.readlink(profile)
    return None


def _generation_links(name: str) -> list[str]:
    """Enlaces de generación (<perfil>-N-link) presentes en el directorio."""
    profile = profile_path(name)
    parent = profile.parent
    prefix_name = profile.name + "-"
    out: list[str] = []
    try:
        if parent.is_dir():
            for entry in sorted(parent.iterdir(), key=lambda e: e.name):
                if (entry.name.startswith(prefix_name)
                        and entry.name.endswith("-link")
                        and entry.is_symlink()):
                    out.append(str(entry))
    except OSError as exc:
        raise EnvError(
            f"no se pudieron inspeccionar las generaciones de {name!r}: {exc}") from exc
    return out


def _restore_profile_link(name: str, target: str | None) -> bool:
    """Fija el enlace del perfil a ``target`` (o lo borra si es None)."""
    profile = profile_path(name)
    try:
        if target is None:
            if os.path.lexists(profile):
                os.unlink(profile)
            return not os.path.lexists(profile)
        profile.parent.mkdir(parents=True, exist_ok=True)
        tmp = profile.parent / f".{profile.name}.restore.{os.getpid()}"
        try:
            os.unlink(tmp)
        except OSError:
            pass
        os.symlink(target, tmp)
        os.replace(tmp, profile)
        return _profile_link(name) == target
    except OSError:
        return False


def _read_json_snapshot(path: Path, what: str, code: int = 1):
    if not os.path.lexists(path):
        return None
    if not path.is_file():
        raise EnvError(f"{what} no es un fichero legible: {path}", code)
    return _load_json_file(path, what, code)


def _cleanup_new_links(name: str, before_links: list[str],
                       keep_target: str | None = None) -> None:
    """Elimina enlaces de generación creados tras la instantánea previa."""
    keep = {os.path.normpath(p) for p in before_links
            if isinstance(p, str)}
    keep_base = os.path.basename(keep_target) if keep_target else None
    failed = []
    for link in _generation_links(name):
        if os.path.normpath(link) in keep:
            continue
        if keep_base and os.path.basename(link) == keep_base:
            continue
        if keep_target:
            try:
                if os.path.realpath(link) == os.path.realpath(keep_target):
                    continue
            except OSError:
                pass
        try:
            os.unlink(link)
        except FileNotFoundError:
            continue
        except OSError as exc:
            failed.append(f"{link}: {exc}")
    if failed:
        raise EnvError(
            "no se pudieron retirar enlaces de generación nuevos: "
            + "; ".join(failed))


def _transaction_snapshot(name: str, op: str) -> dict:
    spec_path = spec_path_default(name)
    before_spec = _read_json_snapshot(spec_path, "spec guardado", 2)
    if before_spec is not None:
        before_spec = validate_spec(before_spec)
    hist_path = history_path(name)
    before_history = _read_json_snapshot(hist_path, "historial guardado")
    if before_history is not None:
        before_history = _validate_history(before_history, hist_path)
    return {
        "schema": 1,
        "op": op,
        "before_link": _profile_link(name),
        "before_links": _generation_links(name),
        "before_spec": before_spec,
        "before_history": before_history,
    }


def _write_transaction(name: str, tx: dict) -> None:
    write_json_atomic(tx_path(name), tx)


def _clear_transaction(name: str) -> None:
    try:
        os.unlink(tx_path(name))
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise EnvError(f"no se pudo retirar {tx_path(name)}: {exc}") from exc


def _recover_transaction(name: str) -> bool:
    """Recupera una transacción pendiente (tx.json) bajo ProfileLock.

    Restaura el enlace del perfil (o lo elimina si before_link era None),
    retira enlaces de generación nuevos conservando before_links, restaura
    spec/history e elimina tx.json. Un tx.json ilegible o una restauración
    fallida conservan el fichero como evidencia y fallan de forma controlada.
    """
    txp = tx_path(name)
    if not os.path.lexists(txp):
        return False
    if not txp.is_file():
        raise EnvError(f"transacción pendiente no legible: {txp}")
    try:
        tx = _load_json_file(txp, "transacción pendiente")
    except EnvError as exc:
        raise EnvError(
            f"transacción pendiente ilegible ({txp}); se conserva: {exc}") from exc
    if not isinstance(tx, dict):
        raise EnvError(
            f"transacción pendiente inválida ({txp}); se conserva")
    before_link = tx.get("before_link")
    if before_link is not None and not isinstance(before_link, str):
        raise EnvError(
            f"transacción pendiente inválida ({txp}): before_link")
    if not before_link:
        before_link = None
    raw_links = tx.get("before_links")
    if raw_links is not None and (
            not isinstance(raw_links, list)
            or any(not isinstance(p, str) for p in raw_links)):
        raise EnvError(
            f"transacción pendiente inválida ({txp}): before_links")
    before_links = raw_links or []
    before_spec = tx.get("before_spec")
    if before_spec is not None:
        before_spec = validate_spec(before_spec)
    before_history = tx.get("before_history")
    if before_history is not None:
        before_history = _validate_history(
            before_history, f"{txp}:before_history")
    _cleanup_new_links(name, before_links, before_link)
    if not _restore_profile_link(name, before_link):
        raise EnvError(
            f"no se pudo restaurar el perfil {name!r} desde {txp}; "
            "se conserva la transacción pendiente")
    spec_file = spec_path_default(name)
    if before_spec is None:
        try:
            if os.path.lexists(spec_file):
                os.unlink(spec_file)
        except OSError as exc:
            raise EnvError(
                f"no se pudo retirar {spec_file}: {exc}") from exc
    else:
        write_json_atomic(spec_file, before_spec)
    hist_file = history_path(name)
    if before_history is None:
        try:
            if os.path.lexists(hist_file):
                os.unlink(hist_file)
        except OSError as exc:
            raise EnvError(
                f"no se pudo retirar {hist_file}: {exc}") from exc
    else:
        write_json_atomic(hist_file, before_history)
    _clear_transaction(name)
    return True


def _rollback_to_link(name: str, target: str | None) -> bool:
    profile = profile_path(name)
    if target is None:
        return False
    for _ in range(100):
        if _profile_link(name) == target:
            return True
        proc = _run_nix([
            "profile", "rollback", "--profile", str(profile),
        ], PROFILE_TIMEOUT)
        if proc.returncode != 0:
            return False
    return _profile_link(name) == target


def _rollback_until(name: str, before_link: str | None,
                    before_paths: list[str]) -> bool:
    profile = profile_path(name)
    if before_link is None:
        return False
    for _ in range(100):
        if _profile_link(name) == before_link:
            try:
                return active_paths(name) == sorted(before_paths)
            except EnvError:
                return False
        proc = _run_nix([
            "profile", "rollback", "--profile", str(profile),
        ], PROFILE_TIMEOUT)
        if proc.returncode != 0:
            return False
    return (_profile_link(name) == before_link
            and active_paths(name) == sorted(before_paths))


def cmd_plan(args) -> int:
    name = validate_name(args.profile)
    spec_file = Path(args.spec) if args.spec else spec_path_default(name)
    spec = load_spec_file(spec_file)
    plan = make_plan(name, spec)
    if args.json:
        print(json.dumps(plan, indent=2, sort_keys=True))
    else:
        print(format_plan(plan))
    return 0


def cmd_apply(args) -> int:
    name = validate_name(args.profile)
    spec_source = Path(args.spec) if args.spec else spec_path_default(name)
    if not args.yes:
        spec = load_spec_file(spec_source)
        plan = make_plan(name, spec)
        print(format_plan(plan))
        raise EnvError("aplicar modifica el perfil; repite con --yes", 2)
    with ProfileLock(name):
        _recover_transaction(name)
        spec = load_spec_file(spec_source)
        plan = make_plan(name, spec)
        if not args.json:
            print(format_plan(plan))
        if plan["noop"]:
            # Actualiza la declaración aunque no cambie el perfil (p.ej. vars).
            old_spec = None
            if os.path.lexists(spec_path_default(name)):
                old_spec = load_saved_spec(name)
            if old_spec == spec:
                write_json_atomic(spec_path_default(name), spec)
            else:
                # La spec declarada cambia sin tocar el perfil: registra la
                # entrada para que rollback no se salte este estado declarado.
                history = read_history(name)
                tx = _transaction_snapshot(name, "apply-noop")
                _write_transaction(name, tx)
                try:
                    entry = {
                        "appliedAt": datetime.datetime.now(
                            datetime.timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "link": _profile_link(name),
                        "paths": plan["desired"],
                        "resolved": plan["resolved"],
                        "spec": spec,
                    }
                    history.append(entry)
                    write_json_atomic(history_path(name), history)
                    write_json_atomic(spec_path_default(name), spec)
                except Exception:
                    _recover_transaction(name)
                    raise
                _clear_transaction(name)
            if args.json:
                print(json.dumps(dict(plan, applied=False, noop=True),
                                 indent=2, sort_keys=True))
            return 0
        profile = profile_path(name)
        tx = _transaction_snapshot(name, "apply")
        before_link = tx["before_link"]
        before_links = tx["before_links"]
        # Leer el estado previo antes de abrir la transacción: un fallo aquí
        # no debe convertirse en una lista vacía que confunda el rollback.
        before_paths = active_paths(name)
        history = read_history(name)
        _write_transaction(name, tx)
        ok = True
        try:
            profile.parent.mkdir(parents=True, exist_ok=True)
            for path in plan["add"]:
                proc = _run_nix([
                    "profile", "add", "--profile", str(profile), path,
                ], PROFILE_TIMEOUT)
                if proc.returncode != 0:
                    tail = "\n".join(
                        (proc.stderr or proc.stdout or "").splitlines()[-10:])
                    raise EnvError(
                        f"nix profile add {path} falló (rc={proc.returncode})\n{tail}")
            for path in plan["remove"]:
                proc = _run_nix([
                    "profile", "remove", "--profile", str(profile), path,
                ], PROFILE_TIMEOUT)
                if proc.returncode != 0:
                    tail = "\n".join(
                        (proc.stderr or proc.stdout or "").splitlines()[-10:])
                    raise EnvError(
                        f"nix profile remove {path} falló (rc={proc.returncode})\n{tail}")
            after_paths = active_paths(name)
            if after_paths != plan["desired"]:
                raise EnvError(
                    "el perfil activo no coincide con el conjunto deseado tras apply")
        except EnvError:
            ok = False
            if before_link is None:
                # Primer apply: no hay generación previa a la que volver;
                # retira el perfil y los enlaces de generación creados y
                # re-propaga el error original.
                _cleanup_new_links(name, before_links)
                if not _restore_profile_link(name, None):
                    raise EnvError(
                        "apply falló y no se pudo retirar el perfil creado")
                _recover_transaction(name)
                raise
            restored = _rollback_until(name, before_link, before_paths)
            if not restored:
                raise EnvError(
                    "apply falló y no se pudo restaurar la generación previa; "
                    "revisa `nix profile list --profile` y el historial")
            _clear_transaction(name)
            raise
        if not ok:
            return 1
        entry = {
            "appliedAt": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "link": _profile_link(name),
            "paths": plan["desired"],
            "resolved": plan["resolved"],
            "spec": spec,
        }
        history.append(entry)
        write_json_atomic(history_path(name), history)
        write_json_atomic(spec_path_default(name), spec)
        _clear_transaction(name)
        result = dict(plan, applied=True, noop=False)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"APPLIED: {len(plan['add'])} add, {len(plan['remove'])} remove; "
                  f"generación {_profile_link(name)}")
        return 0


def cmd_rollback(args) -> int:
    name = validate_name(args.profile)
    if not args.yes:
        raise EnvError("rollback modifica el perfil; repite con --yes", 2)
    with ProfileLock(name):
        _recover_transaction(name)
        history = read_history(name)
        if len(history) < 2:
            raise EnvError(
                f"perfil {name!r} sin generación declarativa anterior")
        profile = profile_path(name)
        current_entry = history[-1]
        target_entry = history[-2]
        target_link = target_entry.get("link")
        target_paths = sorted(target_entry.get("paths") or [])
        if not isinstance(target_link, str) or not target_link:
            raise EnvError("historial declarativo sin enlace de generación objetivo")
        tx = _transaction_snapshot(name, "rollback")
        before_link = tx["before_link"]
        _write_transaction(name, tx)
        if not _rollback_to_link(name, target_link):
            if not _restore_profile_link(name, before_link):
                raise EnvError(
                    f"no se pudo volver a la generación {target_link} ni "
                    f"restaurar {before_link}; se conserva la transacción")
            _clear_transaction(name)
            raise EnvError(
                f"no se pudo volver a la generación {target_link} con nix profile rollback")
        now_paths = active_paths(name)
        if now_paths != target_paths:
            # Restaura el enlace pre-rollback antes de fallar para no dejar
            # el perfil en una generación incoherente con el historial.
            if not _restore_profile_link(name, before_link):
                raise EnvError(
                    "la generación tras rollback no coincide y no se pudo "
                    f"restaurar {before_link}; se conserva la transacción")
            _clear_transaction(name)
            raise EnvError(
                "la generación tras rollback no coincide con el estado declarado anterior")
        history.pop()
        write_json_atomic(history_path(name), history)
        write_json_atomic(spec_path_default(name), target_entry.get("spec"))
        _clear_transaction(name)
        result = {
            "schema": 1,
            "profile": str(profile),
            "profileName": name,
            "from": current_entry.get("link"),
            "to": _profile_link(name),
            "paths": now_paths,
            "spec": target_entry.get("spec"),
        }
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"ROLLBACK: {name} -> {result['to']} "
                  f"({len(now_paths)} paths)")
        return 0


def cmd_show(args) -> int:
    name = validate_name(args.profile)
    profile = profile_path(name)
    paths = active_paths(name)
    spec_file = spec_path_default(name)
    spec = None
    if os.path.lexists(spec_file):
        # Un spec guardado inválido es un error visible, no «sin spec».
        spec = load_spec_file(spec_file)
    history = read_history(name)
    result = {
        "schema": 1,
        "profile": str(profile),
        "profileName": name,
        "exists": os.path.lexists(profile),
        "link": _profile_link(name),
        "paths": paths,
        "spec": spec,
        "historyGenerations": len(history),
    }
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"perfil: {name} ({profile})")
        print(f"enlace: {result['link']}")
        print(f"spec: {spec_file if spec else '(sin spec)'}")
        for path in paths:
            print(f"  {path}")
        if spec and spec.get("variables"):
            print("variables: " + " ".join(
                f"{k}={v}" for k, v in sorted(spec["variables"].items())))
    return 0


def cmd_run(args) -> int:
    name = validate_name(args.profile)
    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise EnvError("run requiere un comando tras --", 2)
    spec = load_saved_spec(name)
    profile = profile_path(name)
    if not os.path.lexists(profile):
        raise EnvError(f"perfil {name!r} no aplicado")
    env = dict(os.environ)
    env.update(spec.get("variables") or {})
    env["TERMUX_NIX_ENV"] = name
    bindir = str(profile / "bin")
    env["PATH"] = bindir + ":" + env.get("PATH", "")
    try:
        os.execvpe(cmd[0], cmd, env)
    except FileNotFoundError as exc:
        raise EnvError(f"comando no encontrado: {cmd[0]}") from exc
    return 0


def cmd_list(args) -> int:
    names: set[str] = set()
    if state_dir().is_dir():
        for entry in state_dir().iterdir():
            if entry.is_dir() and NAME_RE.fullmatch(entry.name):
                names.add(entry.name)
    if profiles_dir().is_dir():
        for entry in profiles_dir().iterdir():
            if NAME_RE.fullmatch(entry.name):
                names.add(entry.name)
    out = []
    for name in sorted(names):
        paths = active_paths(name)
        out.append({"name": name, "profile": str(profile_path(name)),
                    "exists": os.path.lexists(profile_path(name)),
                    "paths": paths})
    if args.json:
        print(json.dumps({"schema": 1, "profiles": out},
                         indent=2, sort_keys=True))
    else:
        for item in out:
            print(f"{item['name']}\t{len(item['paths'])} paths\t"
                  f"{'activo' if item['exists'] else 'sin perfil'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="termux-nix env",
                                 description="Perfiles declarativos Termux Nix")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="muestra el diff sin cambiar el perfil")
    p_plan.add_argument("--profile", required=True)
    p_plan.add_argument("--spec", default=None)
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=cmd_plan)

    p_diff = sub.add_parser("diff", help="alias de plan")
    p_diff.add_argument("--profile", required=True)
    p_diff.add_argument("--spec", default=None)
    p_diff.add_argument("--json", action="store_true")
    p_diff.set_defaults(func=cmd_plan)

    p_apply = sub.add_parser("apply", help="aplica la spec en generación Nix")
    p_apply.add_argument("--profile", required=True)
    p_apply.add_argument("--spec", default=None)
    p_apply.add_argument("--yes", action="store_true")
    p_apply.add_argument("--json", action="store_true")
    p_apply.set_defaults(func=cmd_apply)

    p_rb = sub.add_parser("rollback", help="vuelve a la generación declarativa anterior")
    p_rb.add_argument("--profile", required=True)
    p_rb.add_argument("--yes", action="store_true")
    p_rb.add_argument("--json", action="store_true")
    p_rb.set_defaults(func=cmd_rollback)

    p_show = sub.add_parser("show", help="muestra perfil, spec y variables")
    p_show.add_argument("--profile", required=True)
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(func=cmd_show)

    p_run = sub.add_parser("run", help="ejecuta un comando con variables y PATH del perfil")
    p_run.add_argument("--profile", required=True)
    p_run.add_argument("command", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=cmd_run)

    p_list = sub.add_parser("list", help="lista perfiles declarativos")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except EnvError as exc:
        print(f"termux-nix env: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"termux-nix env: error de sistema de archivos: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
