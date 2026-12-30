#!/usr/bin/env python3
"""Adapta un store path S1 de Termux-Nix a un NUEVO store path S2 (sin tocar el origen).

Versión 2 (privada/candidata) del adaptador S2. Mantiene la interfaz de
``scripts/s2-adapt.py`` (v1, cuyo SHA-256 está fijado en los bindings S2
publicados) pero corrige los hallazgos AND-003..AND-008:

- AND-003: convierte DT_RPATH legado a DT_RUNPATH y valida las etiquetas
  dinámicas resultantes (nunca conserva DT_RPATH con --force-rpath).
- AND-004: conserva un intérprete ya válido (/system/bin/* o store inmutable);
  no lo descarta al crear un wrapper.
- AND-005: conserva la semántica del kernel para el argumento opcional del
  shebang y trata ``env -S`` por separado.
- AND-006: el wrapper resuelve cadenas de symlinks antes de localizar su
  ejecutable real.
- AND-007: el wrapper no hereda LD_LIBRARY_PATH/LD_PRELOAD del llamador.
- AND-008: RUNPATH se calcula por directorio del objeto (executables,
  bibliotecas anidadas y plugins usan ``$ORIGIN`` relativo a su ubicación).

Provenance: ADAPTER_VERSION = 2. Los bindings públicos S2 siguen usando
s2-adapt.py v1; la promoción de v2 requiere una migración de contrato de
publicación coordinada con Workstream F.

Transformación determinista, solo Python stdlib (+ patchelf opcional para ELF):

- Copia el árbol a un staging temporal conservando permisos y symlinks.
- ELF: reescribe RUNPATH/RPATH que apuntan a ``$PREFIX`` (p.ej. ``$PREFIX/lib``)
  hacia las rutas ``lib/`` del cierre de store (``--closure-lib DIR`` repetible)
  o hacia ``$ORIGIN/../lib``. Usa ``--patchelf PATH``; si un ELF lo necesita y no
  se pasa patchelf, clasifica el origen y falla limpio (nunca finge).
- Shebangs ``#!$PREFIX/bin/...``: se reescriben al intérprete del store cuando
  hay mapeo (``--map OLD=NEW`` o ``--interpreter NAME=STORE_PATH``).
- Wrappers reproducibles (``--wrap REL``): ``#!/system/bin/sh`` + ``exec`` con
  ``LD_LIBRARY_PATH`` de las ``--closure-lib``, sin timestamps ni rutas del host.
- Texto/config: ``--text-map OLD=NEW`` reescribe solo en datos estáticos bajo
  ``share/``, ``lib/pkgconfig/`` y ``lib/cmake/`` (nunca ``etc/``/``var/`` ni
  metadatos); sin la opción no se toca.
- Conserva ``nix-support/termux-meta`` y añade ``nix-support/termux-s2`` con
  origen (basename), clase estática y transformaciones ordenadas.
- Con ``--store-dir`` registra el resultado con ``nix-store --add`` (NIX_STORE_DIR
  apuntando al store indicado) y devuelve/imprime el nuevo path. Valida con
  manifiesto SHA-256 que el path origen no se altera.

Uso:
  s2-adapt.py --root STORE_PATH [--prefix PREFIX]
      [--closure-lib DIR ...] [--rpath-mode auto|origin|closure]
      [--patchelf PATH] [--map OLD=NEW ...] [--interpreter NAME=STORE ...]
      [--text-map OLD=NEW ...] [--wrap REL ...]
      [--store-dir STORE_DIR] [--nix-store PATH]
      [--stage-parent DIR] [--keep-stage] [--out FILE] [--json]

Códigos: 0 ok; 1 error de adaptación/IO; 2 error de uso.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ADAPTER_VERSION = 2
DEFAULT_PREFIX = "/data/data/com.termux/files/usr"
SCRIPT_DIR = Path(__file__).resolve().parent


class AdaptError(Exception):
    """Error de adaptación (se reporta limpio, sin traceback)."""


def _load_classifier():
    path = SCRIPT_DIR / "classify-autonomy.py"
    if not path.is_file():
        raise AdaptError(f"clasificador inexistente junto al adaptador: {path}")
    spec = importlib.util.spec_from_file_location("classify_autonomy", path)
    if spec is None or spec.loader is None:
        raise AdaptError(f"no se pudo cargar el clasificador: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Manifiesto determinista y copia
# ---------------------------------------------------------------------------

def tree_manifest(root: Path) -> str:
    """SHA-256 determinista de un árbol (contenido, modo, symlinks, tipos)."""
    h = hashlib.sha256()

    def walk(dirpath: Path, relbase: str) -> None:
        entries = sorted(os.scandir(dirpath), key=lambda e: e.name)
        for entry in entries:
            rel = f"{relbase}/{entry.name}" if relbase else entry.name
            st = entry.stat(follow_symlinks=False)
            mode = stat.S_IMODE(st.st_mode)
            if stat.S_ISLNK(st.st_mode):
                target = os.readlink(entry.path)
                h.update(f"L\0{rel}\0{mode:o}\0{target}\0".encode(
                    "utf-8", "surrogateescape"))
            elif stat.S_ISDIR(st.st_mode):
                h.update(f"D\0{rel}\0{mode:o}\0".encode())
                walk(Path(entry.path), rel)
            elif stat.S_ISREG(st.st_mode):
                digest = hashlib.sha256()
                with open(entry.path, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        digest.update(chunk)
                h.update(
                    f"F\0{rel}\0{mode:o}\0{digest.hexdigest()}\0".encode())
            else:
                h.update(
                    f"O\0{rel}\0{mode:o}\0{stat.S_IFMT(st.st_mode):o}\0".encode())

    walk(root, "")
    return h.hexdigest()


def walk_regular(root: Path) -> list[tuple[str, Path]]:
    """Lista regular files (sin seguir symlinks) en orden determinista."""
    out: list[tuple[str, Path]] = []

    def walk(dirpath: Path, relbase: str) -> None:
        entries = sorted(os.scandir(dirpath), key=lambda e: e.name)
        for entry in entries:
            rel = f"{relbase}/{entry.name}" if relbase else entry.name
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    walk(Path(entry.path), rel)
                elif entry.is_file(follow_symlinks=False):
                    out.append((rel, Path(entry.path)))
            except OSError as exc:
                raise AdaptError(f"no se pudo inspeccionar {rel}: {exc}") from exc

    walk(root, "")
    return out


# ---------------------------------------------------------------------------
# Parseo de opciones de mapeo
# ---------------------------------------------------------------------------

def parse_pairs(values: list[str], option: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise AdaptError(f"{option} espera OLD=NEW, recibido: {item!r}")
        old, new = item.split("=", 1)
        if not old or not new:
            raise AdaptError(f"{option} con OLD o NEW vacío: {item!r}")
        if old in result and result[old] != new:
            raise AdaptError(
                f"{option} ambiguo para {old!r}: {result[old]!r} vs {new!r}")
        result[old] = new
    return result


def parse_interpreters(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise AdaptError(
                f"--interpreter espera NAME=STORE_PATH, recibido: {item!r}")
        name, store_path = item.split("=", 1)
        if not name or "/" in name:
            raise AdaptError(
                f"--interpreter NAME inválido ({item!r}): sin '/' y no vacío")
        if not store_path.startswith("/"):
            raise AdaptError(
                f"--interpreter STORE_PATH debe ser absoluto: {store_path!r}")
        if name in result and result[name] != store_path:
            raise AdaptError(
                f"--interpreter ambiguo para {name!r}: "
                f"{result[name]!r} vs {store_path!r}")
        result[name] = store_path
    return result


def normalize_maps(maps: dict[str, str], option: str,
                   absolute_new: bool) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for old, new in maps.items():
        if absolute_new and not new.startswith("/"):
            raise AdaptError(f"{option}: NEW debe ser absoluto: {new!r}")
        items.append((old, new))
    # Determinista: coincidencias más largas primero, luego orden alfabético.
    items.sort(key=lambda kv: (-len(kv[0]), kv[0]))
    return items


def resolve_interpreter(interp: str, args: list[str],
                        interpreters: dict[str, str],
                        maps: list[tuple[str, str]]) -> tuple[str | None, list[str]]:
    """Resuelve un intérprete de shebang a store/ruta mapeada."""
    if interp in ("/usr/bin/env", "env"):
        if not args:
            return None, []
        name = args[0]
        if name in interpreters:
            return interpreters[name], args[1:]
        return None, args[1:]
    base = os.path.basename(interp)
    if base in interpreters:
        return interpreters[base], args
    for old, new in maps:
        if interp == old or interp.startswith(old + "/"):
            suffix = interp[len(old):]
            return new + suffix, args
    return None, args


def _norm_path(value: str) -> str:
    value = value.rstrip("/")
    return value or "/"


def store_roots(prefix: str = DEFAULT_PREFIX,
                store_dir: str | Path | None = None) -> tuple[str, ...]:
    """Raíces de store lógicas aceptadas (paridad con classify-autonomy)."""
    pref = _norm_path(prefix)
    roots: list[str] = []
    if pref != "/":
        roots.append(pref + "/nix/store")
    if store_dir is not None and str(store_dir) != "":
        sd = _norm_path(str(store_dir))
        if sd not in roots:
            roots.append(sd)
    return tuple(roots)


def is_store_path(value: str, prefix: str = DEFAULT_PREFIX,
                  store_dir: str | Path | None = None) -> bool:
    """True si ``value`` está dentro de una raíz de store configurada.

    Por defecto solo ``$PREFIX/nix/store``; ``/nix/store`` se rechaza salvo
    que ``store_dir`` sea realmente ``/nix/store`` (fail-closed en Termux).
    """
    if not value:
        return False
    for root in store_roots(prefix, store_dir):
        if value == root or value.startswith(root + "/"):
            return True
    return False


def is_dangling_store_path(value: str, prefix: str = DEFAULT_PREFIX,
                           store_dir: str | Path | None = None) -> bool:
    if not value or is_store_path(value, prefix, store_dir):
        return False
    return value == "/nix/store" or value.startswith("/nix/store/")


def is_prefix_path(value: str, prefix: str = DEFAULT_PREFIX,
                   store_dir: str | Path | None = None) -> bool:
    """Ruta mutable del prefijo (NO store): RUNPATH/shebang a reescribir."""
    if is_store_path(value, prefix, store_dir):
        return False
    pref = _norm_path(prefix)
    return value == pref or value.startswith(pref + "/")


def store_path_parent(value: str, prefix: str = DEFAULT_PREFIX,
                      store_dir: str | Path | None = None) -> str | None:
    """Dado ``<store>/<name>/...`` devuelve ``<store>/<name>`` si es válido."""
    if not value:
        return None
    for root in store_roots(prefix, store_dir):
        if value == root or not value.startswith(root + "/"):
            continue
        rest = value[len(root) + 1:]
        first = rest.split("/", 1)[0]
        if first:
            return root + "/" + first
    return None


def split_rpath(values: list[str]) -> list[str]:
    entries: list[str] = []
    for value in values:
        for entry in value.split(":"):
            entry = entry.strip()
            if entry and entry not in entries:
                entries.append(entry)
    return entries


# ---------------------------------------------------------------------------
# Adaptación
# ---------------------------------------------------------------------------

class Adapter:
    def __init__(self, *, root: Path, prefix: str, classifier,
                 patchelf: str | None, closure_libs: list[str],
                 rpath_mode: str, shebang_maps: list[tuple[str, str]],
                 interpreters: dict[str, str],
                 text_maps: list[tuple[str, str]], wraps: set[str],
                 shebang_max: int, store_dir: str | Path | None = None):
        self.root = root
        self.prefix = prefix
        self.classifier = classifier
        self.patchelf = patchelf
        self.closure_libs = closure_libs
        self.rpath_mode = rpath_mode
        self.shebang_maps = shebang_maps
        self.interpreters = interpreters
        self.text_maps = text_maps
        self.wraps = wraps
        self.shebang_max = shebang_max
        self.store_dir = store_dir
        self.transforms: list[dict] = []
        self.origin_class = "autonomous"

    def add_transform(self, type_: str, file: str, **extra) -> None:
        item = {"type": type_, "file": file}
        item.update(extra)
        self.transforms.append(item)

    def classify_origin(self) -> None:
        res = self.classifier.classify_root(
            self.root, prefix=self.prefix, store_dir=self.store_dir)
        cls = res.get("class", "rebuild-required")
        self.origin_class = cls
        if cls in ("rebuild-required", "special"):
            reason = (res.get("reasons") or ["sin detalle"])[0]
            raise AdaptError(
                f"path origen clasificado como {cls} (no adaptable sin "
                f"recompilación/revisión manual): {reason}")

    # -- ELF ---------------------------------------------------------------

    def object_dir(self, rel: str) -> str:
        """Directorio raíz del objeto dentro del output para ``$ORIGIN``."""
        parts = rel.split("/")
        # bin/<exe> y lib/<lib> -> raíz del output; plugins/árboles anidados
        # conservan sus componentes para que $ORIGIN apunte al directorio
        # real del objeto.
        parent = parts[:-1]
        if not parent:
            return "."
        return "/".join(parent)

    def replacement_entries(self, rel: str | None = None) -> list[str]:
        repl: list[str] = []
        # AND-008: $ORIGIN es relativo al directorio del objeto. Para
        # bin/<exe> y lib/<lib> el lib/ del paquete está en ../lib; para un
        # plugin anidado lib/foo/bar.plugin.so también sube a ../lib dentro
        # de su propio directorio, pero el cierre de store es absoluto y
        # común. Se calcula la profundidad hasta la raíz del output.
        rel_origin = "$ORIGIN/../lib"
        if rel is not None:
            parts = rel.split("/")
            dirs = len(parts) - 1
            if dirs <= 0:
                rel_origin = "$ORIGIN/lib"
            else:
                rel_origin = "$ORIGIN/" + "../" * dirs + "lib"
        if self.rpath_mode == "origin":
            repl = [rel_origin]
        elif self.rpath_mode == "closure":
            repl = list(self.closure_libs)
        else:  # auto
            repl = list(self.closure_libs)
            if rel_origin not in repl:
                repl.append(rel_origin)
        return repl

    def rewrite_rpath_entries(self, entries: list[str],
                              rel: str | None = None) -> tuple[list[str], bool]:
        repl = self.replacement_entries(rel)
        out: list[str] = []
        changed = False
        for entry in entries:
            if is_prefix_path(entry, self.prefix, self.store_dir):
                changed = True
                for r in repl:
                    if r not in out:
                        out.append(r)
            elif entry not in out:
                out.append(entry)
        return out, changed

    def adapt_elf(self, rel: str, path: Path) -> None:
        data = path.read_bytes()
        info = self.classifier.parse_elf(data)
        if not info.get("ok"):
            raise AdaptError(
                f"ELF inválido/truncado en {rel}: "
                f"{info.get('error') or 'sin detalle'}")
        runpath_old = split_rpath(info.get("runpath") or [])
        rpath_old = split_rpath(info.get("rpath") or [])
        run_changed = any(
            is_prefix_path(e, self.prefix, self.store_dir) for e in runpath_old)
        rp_changed = any(
            is_prefix_path(e, self.prefix, self.store_dir) for e in rpath_old)
        if not run_changed and not rp_changed:
            return
        if run_changed and rp_changed:
            raise AdaptError(
                f"{rel}: RPATH y RUNPATH simultáneos con prefijo; revisión manual")
        interp = info.get("interp")
        if interp is not None and interp not in (
                "/system/bin/linker64", "/system/bin/linker"):
            raise AdaptError(
                f"{rel}: PT_INTERP no Bionic ({interp!r}); no adaptable")
        if not self.patchelf:
            res = self.classifier.classify_root(
                self.root, prefix=self.prefix, store_dir=self.store_dir)
            cls = res.get("class", "desconocida")
            detail = (res.get("reasons") or ["sin detalle"])[0]
            entries = runpath_old if run_changed else rpath_old
            raise AdaptError(
                f"ELF {rel} requiere reescritura de RUNPATH/RPATH "
                f"({':'.join(entries)}) y no se pasó --patchelf "
                f"(clase estática origen: {cls}: {detail})")
        if not (Path(self.patchelf).is_file()
                and os.access(self.patchelf, os.X_OK)):
            raise AdaptError(f"--patchelf no es ejecutable: {self.patchelf}")

        # AND-003: DT_RPATH legado se convierte a DT_RUNPATH (Android/bionic
        # no usa DT_RPATH). Nunca se pasa --force-rpath. Si existen RUNPATH
        # válidos se conservan antes de los entries reescritos.
        converted_from_rpath = bool(rp_changed)
        if rp_changed:
            old_value = ":".join(rpath_old)
            base_entries = [e for e in runpath_old
                            if not is_prefix_path(e, self.prefix, self.store_dir)]
            converted, _ = self.rewrite_rpath_entries(rpath_old, rel)
            new_entries = list(base_entries)
            for entry in converted:
                if entry not in new_entries:
                    new_entries.append(entry)
        else:
            new_entries, _ = self.rewrite_rpath_entries(runpath_old, rel)
            old_value = ":".join(runpath_old)
        cmd = [self.patchelf, "--set-rpath", ":".join(new_entries), str(path)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AdaptError(f"patchelf falló en {rel}: {exc}") from exc
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip().splitlines()
            msg = err[-1] if err else f"rc={proc.returncode}"
            raise AdaptError(f"patchelf falló en {rel}: {msg}")

        # Verificación: el ELF reescrito ya no debe tener prefijo en RPATH/RUNPATH,
        # no debe conservar DT_RPATH legado y DT_RUNPATH debe coincidir con lo
        # solicitado.
        new_info = self.classifier.parse_elf(path.read_bytes())
        if not new_info.get("ok"):
            raise AdaptError(f"ELF inválido tras patchelf en {rel}")
        if split_rpath(new_info.get("rpath") or []):
            raise AdaptError(
                f"{rel}: DT_RPATH persiste tras patchelf; se requiere "
                "DT_RUNPATH para Android")
        got_runpath = split_rpath(new_info.get("runpath") or [])
        if got_runpath != new_entries:
            raise AdaptError(
                f"{rel}: DT_RUNPATH resultante {got_runpath!r} no coincide "
                f"con el esperado {new_entries!r}")
        for tag in ("runpath", "rpath"):
            remaining = split_rpath(new_info.get(tag) or [])
            bad = [e for e in remaining
                   if is_prefix_path(e, self.prefix, self.store_dir)]
            dangling = [e for e in remaining
                        if is_dangling_store_path(e, self.prefix, self.store_dir)]
            if bad:
                raise AdaptError(
                    f"{rel}: {tag.upper()} con prefijo persiste tras patchelf: "
                    + ":".join(bad))
            if dangling:
                raise AdaptError(
                    f"{rel}: {tag.upper()} con /nix/store colgante/no "
                    "configurado tras patchelf: " + ":".join(dangling))
        extra = {}
        if converted_from_rpath:
            extra["convertedFrom"] = "RPATH"
        self.add_transform(
            "elf-rpath", rel, tag="RUNPATH", old=old_value,
            new=":".join(new_entries), **extra)

    # -- shebang / texto / wrapper ----------------------------------------

    def parse_shebang(self, text: str) -> tuple[str, str] | None:
        """Devuelve (intérprete, argumento opcional crudo) con semántica del
        kernel: todo lo que sigue tras el intérprete es un único argumento
        opcional (salvo que ``env -S`` lo interprete después)."""
        if not text.startswith("#!"):
            return None
        first = text.splitlines()[0]
        rest = first[2:].strip()
        if not rest:
            return ("", "")
        parts = rest.split(None, 1)
        interp = parts[0]
        tail = parts[1].strip() if len(parts) > 1 else ""
        return (interp, tail)

    def interpreter_is_valid(self, interp: str) -> bool:
        """Intérprete ya válido en Android o en un store inmutable."""
        if not interp or not interp.startswith("/"):
            return False
        if any(part == ".." for part in interp.split("/")):
            return False
        if interp.startswith("/system/bin/"):
            return True
        return is_store_path(interp, self.prefix, self.store_dir)

    def resolve_command_token(self, token: str) -> str | None:
        """Resuelve un nombre o ruta de intérprete a ruta store/absoluta."""
        if self.interpreter_is_valid(token):
            return token
        base = os.path.basename(token)
        if token in self.interpreters:
            return self.interpreters[token]
        if base in self.interpreters and "/" not in token:
            return self.interpreters[base]
        if is_prefix_path(token, self.prefix, self.store_dir):
            if base in self.interpreters:
                return self.interpreters[base]
        for old, new in self.shebang_maps:
            if token == old or token.startswith(old + "/"):
                resolved = new + token[len(old):]
                if is_store_path(resolved, self.prefix, self.store_dir) or \
                        resolved.startswith("/system/bin/"):
                    return resolved
        return None

    def parse_env_tail(self, rel: str, tail: str) -> tuple[bool, list[str]]:
        stripped = tail.strip()
        if not stripped:
            raise AdaptError(f"{rel}: shebang env sin comando")
        if stripped == "-S" or stripped.startswith("-S ") or \
                stripped.startswith("-S\t"):
            rest = stripped[2:].strip()
            try:
                tokens = shlex.split(rest, posix=True)
            except ValueError as exc:
                raise AdaptError(
                    f"{rel}: env -S con comillas inválidas: {exc}") from exc
            if not tokens:
                raise AdaptError(f"{rel}: env -S sin comando")
            return True, tokens
        # Sin -S el kernel pasa todo el resto como UN argumento a env; no se
        # reinterpreta con split() (a diferencia de v1).
        if any(ch.isspace() for ch in stripped):
            raise AdaptError(
                f"{rel}: shebang env sin -S con espacios en el comando; "
                "usa 'env -S' o un intérprete directo")
        return False, [stripped]

    def env_executable(self, rel: str, interp: str) -> str:
        if os.path.basename(interp) == "env" and self.interpreter_is_valid(interp):
            return interp
        resolved = self.resolve_command_token(interp)
        if resolved and (is_store_path(resolved, self.prefix, self.store_dir)
                         or resolved.startswith("/system/bin/")):
            return resolved
        if is_prefix_path(interp, self.prefix, self.store_dir):
            raise AdaptError(
                f"{rel}: shebang {interp!r} bajo prefijo sin mapeo; "
                "usa --interpreter o --map")
        # /usr/bin/env no existe en Android; el env de plataforma es válido.
        return "/system/bin/env"

    def analyze_shebang(self, rel: str, interp: str, tail: str) -> dict:
        """Clasifica un shebang para reescritura y/o wrapper.

        Devuelve ``exec_argv`` (programa y argumentos previos al script para
        exec explícito), ``neutralize`` (si el wrapper debe neutralizar el
        shebang original) y ``new_shebang`` (primera línea reescrita o None
        para preservar).
        """
        if not interp:
            raise AdaptError(f"{rel}: shebang vacío")
        is_env = os.path.basename(interp) == "env"
        if is_env:
            try:
                uses_s, tokens = self.parse_env_tail(rel, tail)
            except AdaptError:
                if self.interpreter_is_valid(interp):
                    return {"kind": "valid", "exec_argv": [interp, tail]
                            if tail else [interp], "neutralize": False,
                            "new_shebang": None}
                if is_prefix_path(interp, self.prefix, self.store_dir):
                    raise
                return {"kind": "unmapped", "exec_argv": None,
                        "neutralize": False, "new_shebang": None}
            command, cmd_args = tokens[0], tokens[1:]
            resolved = self.resolve_command_token(command)
            if resolved is None:
                if self.interpreter_is_valid(interp):
                    return {"kind": "valid",
                            "exec_argv": [interp, tail] if tail else [interp],
                            "neutralize": False, "new_shebang": None}
                if is_prefix_path(interp, self.prefix, self.store_dir):
                    raise AdaptError(
                        f"{rel}: shebang env {interp!r} bajo prefijo sin mapeo; "
                        "usa --interpreter o --map")
                return {"kind": "unmapped", "exec_argv": None,
                        "neutralize": False, "new_shebang": None}
            exec_argv = [resolved] + cmd_args
            # Si el env original y su comando ya son válidos, preservarlo.
            if self.interpreter_is_valid(interp) and self.interpreter_is_valid(command):
                return {"kind": "valid",
                        "exec_argv": [interp, tail] if tail else [interp],
                        "neutralize": False, "new_shebang": None}
            # Render de shebang sin wrapper: el kernel solo admite un
            # argumento opcional; env -S se conserva explícitamente cuando
            # hay varios argumentos o espacios.
            if not cmd_args:
                new_first = "#!" + resolved
            elif len(cmd_args) == 1 and not any(
                    ch.isspace() for ch in cmd_args[0]):
                new_first = "#!" + resolved + " " + cmd_args[0]
            else:
                env_exe = self.env_executable(rel, interp)
                new_first = ("#!" + env_exe + " -S "
                             + shlex.join([resolved] + cmd_args))
            return {"kind": "mapped", "exec_argv": exec_argv,
                    "neutralize": True, "new_shebang": new_first}
        # Intérprete directo.
        if self.interpreter_is_valid(interp):
            argv = [interp] + ([tail] if tail else [])
            return {"kind": "valid", "exec_argv": argv,
                    "neutralize": False, "new_shebang": None}
        resolved = self.resolve_command_token(interp)
        if resolved is None:
            if is_prefix_path(interp, self.prefix, self.store_dir):
                raise AdaptError(
                    f"{rel}: shebang {interp!r} bajo prefijo sin mapeo; "
                    "usa --interpreter NAME=STORE o --map PREFIX=STORE")
            return {"kind": "unmapped", "exec_argv": None,
                    "neutralize": False, "new_shebang": None}
        # Conserva el argumento opcional crudo (sin tokenizar ni normalizar).
        argv = [resolved] + ([tail] if tail else [])
        new_first = "#!" + resolved + ((" " + tail) if tail else "")
        return {"kind": "mapped", "exec_argv": argv,
                "neutralize": True, "new_shebang": new_first}

    def rewrite_first_line(self, path: Path, text: str, new_first: str) -> None:
        lines = text.splitlines(keepends=True)
        lines[0] = new_first + ("\n" if lines and lines[0].endswith("\n")
                                else "")
        if len(lines) > 1 and not lines[0].endswith("\n"):
            lines[0] += "\n"
        path.write_text("".join(lines), encoding="utf-8")

    def make_wrapper(self, rel: str, path: Path, original_mode: int,
                     exec_argv: list[str] | None,
                     neutralize: bool) -> None:
        parent = path.parent
        real_name = path.name + ".s2-real"
        real_path = parent / real_name
        if real_path.exists() or real_path.is_symlink():
            raise AdaptError(
                f"no se puede envolver {rel}: ya existe {real_name}")

        # Solo neutralizar el shebang original cuando fue reemplazado por un
        # intérprete resuelto explícitamente. Un intérprete ya válido se
        # conserva (AND-004).
        data = path.read_bytes()
        if neutralize and b"\x00" not in data and data.startswith(b"#!"):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            if text:
                old_line = text.splitlines()[0]
                comment = "# termux-s2 wrapper target (shebang original neutralizado)"
                self.rewrite_first_line(path, text, comment)
                self.add_transform(
                    "wrapper-shebang-neutralized", rel, old=old_line)

        os.replace(path, real_path)
        lines = [
            "#!/system/bin/sh",
            "# termux-s2 wrapper v2 (determinista, sin timestamps)",
            "unset LD_LIBRARY_PATH LD_PRELOAD",
            "self=$0",
            'while [ -L "$self" ]; do',
            '  link=$(readlink "$self") || break',
            '  case "$link" in',
            '    /*) self=$link ;;',
            '    *) self="$(dirname -- "$self")/$link" ;;',
            '  esac',
            'done',
            'd=$(CDPATH= cd -- "$(dirname -- "$self")" && pwd)',
        ]
        if self.closure_libs:
            joined = ":".join(self.closure_libs)
            # AND-007: sin concatenar la ruta heredada del llamador.
            lines.append("LD_LIBRARY_PATH='" + joined + "'")
            lines.append("export LD_LIBRARY_PATH")
        if exec_argv:
            cmd = ["exec"] + [shlex.quote(a) for a in exec_argv]
            cmd.append(f'"$d/{real_name}"')
            cmd.append('"$@"')
            lines.append(" ".join(cmd))
        else:
            lines.append(f'exec "$d/{real_name}" "$@"')
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(path, original_mode)
        self.add_transform(
            "wrapper", rel,
            detail=f"interpreter={exec_argv[0] if exec_argv else 'exec'}",
            real=real_name, adapterVersion=ADAPTER_VERSION)

    def adapt_text_file(self, rel: str, path: Path) -> None:
        if rel == "nix-support/termux-s2":
            return
        if rel.startswith("nix-support/control/"):
            return
        data = path.read_bytes()
        if data.startswith(b"\x7fELF") or b"\x00" in data:
            return
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return  # binario/opaco: no se toca
        original_mode = stat.S_IMODE(path.lstat().st_mode)

        shebang = self.parse_shebang(text)
        if rel in self.wraps:
            if shebang is None:
                self.make_wrapper(rel, path, original_mode, None, False)
                return
            interp, tail = shebang
            info = self.analyze_shebang(rel, interp, tail)
            self.make_wrapper(rel, path, original_mode,
                              info["exec_argv"], info["neutralize"])
            if info["kind"] == "mapped":
                self.add_transform(
                    "wrapper-interpreter", rel,
                    old=f"#!{interp}" + (f" {tail}" if tail else ""),
                    new=info["new_shebang"])
            return
        if shebang is not None:
            interp, tail = shebang
            info = self.analyze_shebang(rel, interp, tail)
            if info["kind"] == "mapped":
                new_first = info["new_shebang"]
                if len(new_first.encode("utf-8")) > self.shebang_max:
                    raise AdaptError(
                        f"{rel}: shebang reescrito demasiado largo "
                        f"({len(new_first.encode('utf-8'))} > "
                        f"{self.shebang_max}); usa --wrap {rel}")
                old_first = text.splitlines()[0]
                self.rewrite_first_line(path, text, new_first)
                text = path.read_text(encoding="utf-8")
                self.add_transform(
                    "shebang", rel, old=old_first, new=new_first)

        # Texto estático: solo si hay --text-map y el fichero está en una
        # ubicación de datos no mutable.
        if self.text_maps and (
                rel.startswith("share/")
                or rel.startswith("lib/pkgconfig/")
                or rel.startswith("lib/cmake/")):
            new_text = text
            applied: list[tuple[str, str]] = []
            for old, new in self.text_maps:
                if old in new_text:
                    new_text = new_text.replace(old, new)
                    applied.append((old, new))
            if applied:
                path.write_bytes(new_text.encode("utf-8"))
                os.chmod(path, original_mode)
                for old, new in applied:
                    self.add_transform("text", rel, old=old, new=new)

    # -- orquestación ------------------------------------------------------

    def adapt(self, staging: Path) -> None:
        self.classify_origin()
        # ELF primero.
        for rel, path in walk_regular(staging):
            data = path.read_bytes()
            if data.startswith(b"\x7fELF"):
                self.adapt_elf(rel, path)
        # Scripts/texto/wrappers.
        missing_wraps = set(self.wraps)
        for rel, path in walk_regular(staging):
            if rel in missing_wraps:
                missing_wraps.discard(rel)
            data = path.read_bytes()
            if rel in self.wraps and (
                    data.startswith(b"\x7fELF") or b"\x00" in data):
                mode = stat.S_IMODE(path.lstat().st_mode)
                self.make_wrapper(rel, path, mode, None, False)
                continue
            self.adapt_text_file(rel, path)
        if missing_wraps:
            raise AdaptError(
                "--wrap apunta a ficheros inexistentes: "
                + ", ".join(sorted(missing_wraps)))

        # Metadatos deterministas.
        self.transforms.sort(
            key=lambda t: json.dumps(t, sort_keys=True, ensure_ascii=False))
        meta_dir = staging / "nix-support"
        if meta_dir.exists() and not meta_dir.is_dir():
            raise AdaptError("nix-support existe y no es directorio")
        meta_dir.mkdir(exist_ok=True)
        meta_lines = [
            "schema=1",
            f"adapter_version={ADAPTER_VERSION}",
            f"origin={self.root.name}",
            f"origin_class={self.origin_class}",
            f"prefix={self.prefix}",
            f"rpath_mode={self.rpath_mode}",
            f"closure_lib_count={len(self.closure_libs)}",
        ]
        for lib in self.closure_libs:
            meta_lines.append(f"closure_lib={lib}")
        meta_lines.append(f"transform_count={len(self.transforms)}")
        for tr in self.transforms:
            meta_lines.append(
                "transform=" + json.dumps(
                    tr, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
        s2_meta = meta_dir / "termux-s2"
        s2_meta.write_text("\n".join(meta_lines) + "\n", encoding="utf-8")
        os.chmod(s2_meta, 0o644)


# ---------------------------------------------------------------------------
# Registro en store y main
# ---------------------------------------------------------------------------

def collect_references(store_dir: Path | None, prefix: str,
                       closure_libs: list[str],
                       interpreters: dict[str, str],
                       maps: list[tuple[str, str]],
                       text_maps: list[tuple[str, str]],
                       explicit: list[str] | None = None) -> list[str]:
    """Referencias del grafo Nix que el path adaptado usa de verdad.

    Se derivan del cierre en RUNPATH (``--closure-lib``), intérpretes de
    shebang y mapeos de texto/ruta. Solo se incluyen store paths existentes
    (directorios) para no registrar referencias inválidas.
    """
    candidates: list[str] = []

    def add_value(value: str) -> None:
        ref = store_path_parent(value, prefix, store_dir)
        if ref and ref not in candidates:
            candidates.append(ref)

    for lib in closure_libs:
        add_value(lib)
    for value in interpreters.values():
        add_value(value)
    for _old, new in maps:
        add_value(new)
    for _old, new in text_maps:
        add_value(new)
    for value in explicit or []:
        if not is_store_path(value, prefix, store_dir):
            raise AdaptError(
                f"--reference no es un store path configurado: {value!r} "
                f"(raíces: {', '.join(store_roots(prefix, store_dir))})")
        ref = store_path_parent(value, prefix, store_dir)
        if not ref:
            raise AdaptError(f"--reference inválido: {value!r}")
        if ref not in candidates:
            candidates.append(ref)
    return [ref for ref in candidates if Path(ref).is_dir()]


def register_references(exe: Path, store_dir: Path, new_path: str,
                        references: list[str]) -> None:
    """Registra referencias del grafo en Nix 2.36.

    ``nix-store --add`` registra el path con ``references`` vacío
    (``store-api.cc``/``local-store.cc`` en 2.36); para que GC conserve el
    cierre se re-registra la validez con ``--register-validity --reregister``
    (formato de ``decodeValidPathInfo`` sin hashes: path, deriver vacío,
    número de referencias y cada referencia) y se verifica con
    ``nix-store --query --references``.
    """
    env = os.environ.copy()
    env["NIX_STORE_DIR"] = str(store_dir)
    validity = f"{new_path}\n\n{len(references)}\n"
    validity += "".join(f"{ref}\n" for ref in references)
    try:
        proc = subprocess.run(
            [str(exe), "--register-validity", "--reregister"],
            input=validity, capture_output=True, text=True,
            timeout=300, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AdaptError(f"nix-store --register-validity falló: {exc}") from exc
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = err[-1] if err else f"rc={proc.returncode}"
        raise AdaptError(
            f"nix-store --register-validity falló (rc={proc.returncode}): {msg}")
    try:
        verify = subprocess.run(
            [str(exe), "--query", "--references", new_path],
            capture_output=True, text=True, timeout=120, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AdaptError(
            f"nix-store --query --references falló: {exc}") from exc
    if verify.returncode != 0:
        err = (verify.stderr or verify.stdout or "").strip().splitlines()
        msg = err[-1] if err else f"rc={verify.returncode}"
        raise AdaptError(
            f"nix-store --query --references falló (rc={verify.returncode}): {msg}")
    got = {ln.strip() for ln in verify.stdout.splitlines() if ln.strip()}
    missing = [ref for ref in references if ref not in got]
    if missing:
        raise AdaptError(
            "referencias no registradas en Nix para el adaptado: "
            + ", ".join(missing))


def add_to_store(staging: Path, store_dir: Path, nix_store: str,
                 references: list[str] | None = None) -> str:
    exe = Path(nix_store)
    if not (exe.is_file() and os.access(str(exe), os.X_OK)):
        raise AdaptError(f"nix-store no ejecutable: {nix_store}")
    if not store_dir.is_dir():
        raise AdaptError(f"--store-dir inexistente o no es directorio: {store_dir}")
    env = os.environ.copy()
    env["NIX_STORE_DIR"] = str(store_dir)
    try:
        proc = subprocess.run(
            [str(exe), "--add", str(staging)],
            capture_output=True, text=True, timeout=600, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AdaptError(f"nix-store --add falló: {exc}") from exc
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = err[-1] if err else f"rc={proc.returncode}"
        raise AdaptError(f"nix-store --add falló (rc={proc.returncode}): {msg}")
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        raise AdaptError("nix-store --add no devolvió ningún store path")
    new_path = lines[-1]
    if not os.path.isabs(new_path):
        raise AdaptError(f"nix-store --add devolvió un path no absoluto: {new_path!r}")
    if not Path(new_path).is_dir():
        raise AdaptError(
            f"nix-store --add devolvió un path inexistente: {new_path}")
    refs = [ref for ref in (references or []) if ref != new_path]
    if refs:
        register_references(exe, store_dir, new_path, refs)
    return new_path


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Adapta un store path S1 de Termux-Nix a un nuevo store path S2",
    )
    ap.add_argument("--root", type=Path, required=True,
                    help="store path/raíz S1 de origen (nunca se modifica)")
    ap.add_argument("--prefix", default=DEFAULT_PREFIX,
                    help=f"prefijo lógico de Termux (default: {DEFAULT_PREFIX})")
    ap.add_argument("--closure-lib", dest="closure_libs", action="append",
                    default=[], metavar="DIR",
                    help="directorio lib/ del cierre de store (repetible)")
    ap.add_argument("--rpath-mode", choices=("auto", "origin", "closure"),
                    default="auto",
                    help="reescritura de RUNPATH/RPATH (default: auto)")
    ap.add_argument("--patchelf", default=None,
                    help="ruta al binario patchelf (necesario para ELF con prefijo)")
    ap.add_argument("--map", dest="maps", action="append", default=[],
                    metavar="OLD=NEW",
                    help="mapea prefijo de intérprete de shebang (repetible)")
    ap.add_argument("--interpreter", action="append", default=[],
                    metavar="NAME=STORE_PATH",
                    help="mapea nombre de intérprete a ruta del store (repetible)")
    ap.add_argument("--text-map", action="append", default=[],
                    metavar="OLD=NEW",
                    help="reescribe texto bajo share/ y lib/{pkgconfig,cmake}/")
    ap.add_argument("--wrap", action="append", default=[], metavar="REL",
                    help="crea wrapper reproducible en REL (repetible)")
    ap.add_argument("--shebang-max", type=int, default=255,
                    help="longitud máxima del shebang reescrito (default: 255)")
    ap.add_argument("--reference", dest="references", action="append",
                    default=[], metavar="STORE_PATH",
                    help="referencia de grafo Nix a registrar explícitamente "
                         "(además de las derivadas de --closure-lib/mapas)")
    ap.add_argument("--store-dir", type=Path, default=None,
                    help="NIX_STORE_DIR donde registrar con nix-store --add; "
                         "también raíz de store lógica aceptada (/nix/store "
                         "solo si se configura --store-dir /nix/store)")
    ap.add_argument("--nix-store", default=None,
                    help="binario nix-store (default: nix-store en PATH)")
    ap.add_argument("--stage-parent", type=Path, default=None,
                    help="directorio padre del staging temporal")
    ap.add_argument("--keep-stage", action="store_true",
                    help="conserva el staging tras nix-store --add")
    ap.add_argument("--out", type=Path, default=None,
                    help="escribe el JSON de resultado en este fichero")
    ap.add_argument("--json", action="store_true",
                    help="stdout JSON en vez del nuevo store path")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    staging: Path | None = None
    parent: Path | None = None
    created_parent = False
    added = False
    keep_result = False
    try:
        root = Path(os.path.abspath(str(args.root)))
        if not root.is_dir():
            raise AdaptError(f"--root inexistente o no es directorio: {root}")
        if args.shebang_max < 32:
            raise AdaptError("--shebang-max demasiado pequeño (< 32)")
        prefix = args.prefix.rstrip("/") or "/"

        closure_libs: list[str] = []
        for raw in args.closure_libs:
            lib = os.path.normpath(raw)
            if not lib.startswith("/"):
                raise AdaptError(
                    f"--closure-lib debe ser ruta absoluta: {raw!r}")
            if not Path(lib).is_dir():
                raise AdaptError(
                    f"--closure-lib inexistente o no es directorio: {lib}")
            if lib not in closure_libs:
                closure_libs.append(lib)
        if args.rpath_mode == "closure" and not closure_libs:
            raise AdaptError("--rpath-mode closure requiere --closure-lib")

        shebang_maps = normalize_maps(
            parse_pairs(args.maps, "--map"), "--map", absolute_new=True)
        interpreters = parse_interpreters(args.interpreter)
        text_maps = normalize_maps(
            parse_pairs(args.text_map, "--text-map"), "--text-map",
            absolute_new=False)

        wraps: set[str] = set()
        for raw in args.wrap:
            rel = raw.lstrip("./") if raw.startswith("./") else raw
            if not rel or rel.startswith("/") or ".." in rel.split("/"):
                raise AdaptError(f"--wrap REL inválido: {raw!r}")
            wraps.add(rel)
        # Validar que los --wrap existen en el origen.
        for rel in sorted(wraps):
            if not (root / rel).is_file() or (root / rel).is_symlink():
                raise AdaptError(f"--wrap no es un fichero regular del origen: {rel}")

        if args.patchelf is not None:
            p = Path(args.patchelf)
            if not (p.is_file() and os.access(str(p), os.X_OK)):
                raise AdaptError(f"--patchelf no ejecutable: {args.patchelf}")

        store_dir = None
        nix_store = None
        if args.store_dir is not None:
            store_dir = Path(os.path.abspath(str(args.store_dir)))
            if not store_dir.is_dir():
                raise AdaptError(
                    f"--store-dir inexistente o no es directorio: {store_dir}")
            if root == store_dir or root in store_dir.parents:
                raise AdaptError("--store-dir no puede estar dentro de --root")
            nix_store = args.nix_store or shutil.which("nix-store")
            if not nix_store:
                raise AdaptError(
                    "no se encontró nix-store en PATH; pasa --nix-store PATH")

        for ref in args.references:
            if not is_store_path(ref, prefix, store_dir):
                raise AdaptError(
                    f"--reference no es un store path configurado: {ref!r} "
                    f"(raíces: {', '.join(store_roots(prefix, store_dir))})")
            if not Path(ref).is_dir():
                raise AdaptError(f"--reference inexistente: {ref}")

        if args.stage_parent is not None:
            parent_base = Path(os.path.abspath(str(args.stage_parent)))
            if not parent_base.is_dir():
                raise AdaptError(
                    f"--stage-parent inexistente o no es directorio: {parent_base}")
        else:
            tmp_base = os.environ.get("TMPDIR") or tempfile.gettempdir()
            parent_base = Path(tmp_base)
            if not parent_base.is_dir():
                raise AdaptError(f"TMPDIR inexistente: {parent_base}")

        manifest_before = tree_manifest(root)
        classifier = _load_classifier()
        adapter = Adapter(
            root=root, prefix=prefix, classifier=classifier,
            patchelf=args.patchelf, closure_libs=closure_libs,
            rpath_mode=args.rpath_mode, shebang_maps=shebang_maps,
            interpreters=interpreters, text_maps=text_maps, wraps=wraps,
            shebang_max=args.shebang_max, store_dir=store_dir)

        parent = Path(tempfile.mkdtemp(prefix="s2-adapt-", dir=str(parent_base)))
        created_parent = True
        staging = parent / f"{root.name}-s2"
        try:
            shutil.copytree(root, staging, symlinks=True)
        except (OSError, shutil.Error) as exc:
            raise AdaptError(f"no se pudo copiar el árbol al staging: {exc}") from exc
        # El store origen es inmutable (directorios 0555, ficheros 0444).
        # El staging es una copia mutable: dar permiso de escritura al dueño
        # (conservando bits de ejecución) antes de que patchelf, los wrappers
        # o los metadatos modifiquen la copia. El origen no se toca.
        for dirpath, _dirnames, filenames in os.walk(staging):
            try:
                os.chmod(dirpath, os.lstat(dirpath).st_mode | 0o200)
            except OSError as exc:
                raise AdaptError(
                    f"no se pudo hacer escribible el staging {dirpath}: {exc}") from exc
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                try:
                    if os.path.islink(fp):
                        continue
                    os.chmod(fp, os.lstat(fp).st_mode | 0o200)
                except OSError as exc:
                    raise AdaptError(
                        f"no se pudo hacer escribible el staging {fp}: {exc}") from exc

        adapter.adapt(staging)

        result = classifier.classify_root(
            staging, prefix=prefix, store_dir=store_dir)
        result_class = result.get("class", "rebuild-required")
        if result_class in ("rebuild-required", "special"):
            reason = (result.get("reasons") or ["sin detalle"])[0]
            raise AdaptError(
                f"el path adaptado sigue clasificando como {result_class} "
                f"(fail-closed, no se registra): {reason}")

        references = collect_references(
            store_dir, prefix, closure_libs, interpreters, shebang_maps,
            text_maps, explicit=args.references)

        # Metadatos deterministas: registrar las referencias de grafo.
        s2_meta = staging / "nix-support" / "termux-s2"
        if references and s2_meta.is_file():
            with open(s2_meta, "a", encoding="utf-8") as fh:
                for ref in references:
                    fh.write(f"reference={ref}\n")
            os.chmod(s2_meta, 0o644)

        if store_dir is not None:
            new_path = add_to_store(
                staging, store_dir, nix_store or "nix-store",
                references=references)
            added = True
        else:
            new_path = str(staging)
            keep_result = True  # sin --store-dir el staging ES el resultado

        manifest_after = tree_manifest(root)
        if manifest_before != manifest_after:
            raise AdaptError(
                "el path origen cambió durante la adaptación "
                f"({manifest_before} != {manifest_after})")

        doc = {
            "schema": 1,
            "adapterVersion": ADAPTER_VERSION,
            "mode": "adapt",
            "origin": str(root),
            "originBasename": root.name,
            "originClass": adapter.origin_class,
            "originUnchanged": True,
            "originManifest": manifest_before,
            "newPath": new_path,
            "storeDir": str(store_dir) if store_dir is not None else "",
            "prefix": prefix,
            "rpathMode": args.rpath_mode,
            "closureLibs": closure_libs,
            "references": [r for r in references if r != new_path],
            "referencesRegistered": bool(
                store_dir is not None and [r for r in references if r != new_path]),
            "transforms": adapter.transforms,
            "resultClass": result_class,
            "termuxS2": "nix-support/termux-s2",
        }
        text = json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if args.out is not None:
            try:
                if str(args.out.parent) not in ("", "."):
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text, encoding="utf-8")
            except OSError as exc:
                raise AdaptError(f"no se pudo escribir --out {args.out}: {exc}") from exc
        if args.json:
            sys.stdout.write(text)
        else:
            sys.stdout.write(new_path + "\n")
        return 0
    except AdaptError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if parent is not None and created_parent:
            if args.keep_stage or keep_result:
                pass
            else:
                shutil.rmtree(parent, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
