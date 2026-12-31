#!/usr/bin/env python3
"""Reconciliación idempotente de una instalación Termux Nix existente.

Diagnostica y (con --fix) repara de forma segura y reversible:
  - registro de flakes (termux/templates -> ruta estable),
  - enlace estable del flake local y snapshot `current` / catalog.tsv,
  - nix.conf (registro, system, red conservadora) sin pisar claves propias,
  - plantillas antiguas en proyectos de $HOME (ruta absoluta obsoleta),
  - update-alternatives ausente/desactualizado y alternativas sin registrar,
  - enlaces de activación faltantes en el prefijo.

No borra store, perfiles, generaciones, HOME ni configuraciones del usuario.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

FIX = "--fix" in sys.argv[1:]
AS_JSON = "--json" in sys.argv[1:]
SKIP_HOME = "--no-scan-home" in sys.argv[1:]

prefix = os.environ.get("PREFIX", "/data/data/com.termux/files/usr")
nix_root = os.environ.get("NIX_ROOT", os.path.join(prefix, "nix"))
conf_dir = os.environ.get("NIX_CONF_DIR", os.path.join(nix_root, "etc"))
state_dir = os.path.join(nix_root, "var", "lib", "termux-nix")
# El shim update-alternatives persiste su registro en $PREFIX/var/lib (fuera
# de $PREFIX/nix y protegido de la activación): no confundirlo con state_dir.
alts_dir = os.path.join(prefix, "var", "lib", "termux-nix")
snap_root = os.path.join(conf_dir, "snapshots")
store = os.path.join(nix_root, "store")
profile = os.environ.get("TERMUX_NIX_PROFILE",
                         os.path.join(nix_root, "var", "nix", "profiles", "default"))
arch = os.environ.get("TERMUX_NIX_ARCH") or os.uname().machine
stable_path = os.path.join(conf_dir, "termux-flake")
registry_path = os.path.join(conf_dir, "flake-registry.json")
current_path = os.path.join(conf_dir, "current")

items = []


def add(status, code, detail):
    items.append({"status": status, "code": code, "detail": detail})


def atomic_write(path, data, backup=True):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    if backup and os.path.exists(path):
        bak = path + ".termux-nix.bak"
        if not os.path.exists(bak):
            try:
                shutil.copy2(path, bak)
            except OSError as exc:
                raise OSError(
                    f"no se pudo respaldar {path} en {bak}: {exc}") from exc
    fd, tmp = tempfile.mkstemp(prefix=".reconcile.", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.path.exists(path):
            try:
                st = os.stat(path)
                os.chmod(tmp, st.st_mode & 0o777)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_symlink(target, link):
    directory = os.path.dirname(link) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, ".reconcile-link.%d.%d" % (os.getpid(), time.time_ns()))
    try:
        os.symlink(target, tmp)
        os.replace(tmp, link)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_snapshot_dir(root):
    try:
        snap = json.load(open(os.path.join(root, "snapshot.json"),
                              encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, f"snapshot.json ilegible: {exc}"
    if not isinstance(snap, dict) or snap.get("schema") != 1:
        return False, "snapshot schema inválido"
    if snap.get("arch") != arch:
        return False, f"snapshot arch {snap.get('arch')!r} != {arch!r}"
    comps = snap.get("components")
    if not isinstance(comps, dict):
        return False, "snapshot sin components"
    required = ("catalog.tsv", "catalog.tsv.sig",
                "termux-flake.tar.gz", "termux-flake.tar.gz.sig")
    for name in required:
        if name not in comps:
            return False, f"falta componente {name}"
    for name, meta in comps.items():
        if not isinstance(meta, dict) or not isinstance(meta.get("sha256"), str):
            return False, f"componente inválido: {name}"
        path = os.path.join(root, name)
        if name in required and not os.path.isfile(path):
            return False, f"falta fichero {name}"
        if not os.path.isfile(path):
            continue
        try:
            h = sha256_file(path)
        except OSError as exc:
            return False, f"no se pudo leer {name}: {exc}"
        if h != meta["sha256"]:
            return False, f"sha256 no coincide para {name}"
        if "size" in meta:
            try:
                actual_size = os.path.getsize(path)
            except OSError as exc:
                return False, f"no se pudo leer el tamaño de {name}: {exc}"
            if actual_size != meta["size"]:
                return False, f"tamaño no coincide para {name}"
    canonical = {
        "arch": snap["arch"],
        "components": {
            k: {"sha256": v.get("sha256"), "size": v.get("size")}
            for k, v in sorted(comps.items())
        },
    }
    digest = hashlib.sha256(json.dumps(
        canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if snap.get("snapshot") != digest:
        return False, "id de snapshot no coincide"
    return True, digest


def profile_generation():
    link = profile
    values = 0
    while os.path.islink(link) and values < 20:
        try:
            target = os.readlink(link)
        except OSError:
            return None
        link = target if os.path.isabs(target) else os.path.join(os.path.dirname(link), target)
        values += 1
    return os.path.realpath(link) if os.path.isdir(link) else None


def profile_store_paths(gen):
    paths = set()
    if not gen:
        return paths
    mf = os.path.join(gen, "manifest.json")
    if os.path.lexists(mf):
        try:
            with open(mf, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            add("error", "manifest-invalido",
                f"{mf} ilegible o JSON inválido: {exc}")
            data = None
        if data is not None:
            if not isinstance(data, dict) \
                    or not isinstance(data.get("elements"), dict):
                add("error", "manifest-invalido",
                    f"{mf}: sin 'elements' como objeto")
            else:
                for el in data["elements"].values():
                    if not isinstance(el, dict) or not el.get("active", True):
                        continue
                    sps = el.get("storePaths")
                    if not isinstance(sps, list):
                        add("error", "manifest-invalido",
                            f"{mf}: storePaths inválido en un elemento")
                        continue
                    for p in sps:
                        if isinstance(p, str):
                            paths.add(p)
    # Fallback: enlaces de la generación a paquetes del store.
    store_real = os.path.realpath(store)

    def walk_error(exc):
        add("error", "generation-walk",
            f"no se pudo recorrer la generación {gen}: {exc}")

    for root, dirs, files in os.walk(gen, followlinks=False,
                                       onerror=walk_error):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for name in files:
            p = os.path.join(root, name)
            try:
                real = os.path.realpath(p)
            except OSError:
                continue
            for base in (store, store_real):
                pre = base.rstrip("/") + "/"
                if real.startswith(pre):
                    top = real[len(pre):].split("/", 1)[0]
                    if re.match(r"^[0-9a-z]{32}-", top):
                        paths.add(os.path.join(store, top))
                    break
    return paths


def run_tool(argv, env=None, timeout=120):
    try:
        return subprocess.run(argv, env=env, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except Exception as exc:  # noqa: BLE001
        class R:
            returncode = 1
            stdout = ""
            stderr = str(exc)
        return R()


# ---------------------------------------------------------------------------
# 1. Snapshot current y ruta estable
# ---------------------------------------------------------------------------
current_valid = False
current_dir = None
if os.path.islink(current_path):
    resolved = os.path.realpath(current_path)
    if os.path.isdir(resolved) and os.path.isfile(
            os.path.join(resolved, "termux-flake", "flake.nix")):
        current_dir = resolved
        snapjson = os.path.join(resolved, "snapshot.json")
        if os.path.isfile(snapjson):
            ok, info = verify_snapshot_dir(resolved)
            current_valid = ok
            if not ok:
                add("issue", "snapshot-current-invalido", info)
        else:
            # snapshot legacy (sin snapshot.json): se acepta como transitorio.
            current_valid = True
            add("warning", "snapshot-legacy", f"current apunta a {resolved} sin snapshot.json")
    else:
        add("issue", "snapshot-current-roto",
            f"current -> {os.readlink(current_path)} no contiene flake.nix")
else:
    add("issue", "snapshot-current-ausente", "no existe el enlace current")

if not current_valid:
    candidates = []
    if os.path.isdir(snap_root):
        try:
            snap_names = os.listdir(snap_root)
        except OSError as exc:
            add("error", "snapshot-listado",
                f"no se pudo listar {snap_root}: {exc}")
            snap_names = []
        for name in snap_names:
            d = os.path.join(snap_root, name)
            if not os.path.isdir(d) or os.path.islink(d):
                continue
            if os.path.isfile(os.path.join(d, "snapshot.json")):
                ok, info = verify_snapshot_dir(d)
                if ok:
                    try:
                        mtime = os.path.getmtime(d)
                    except OSError:
                        continue
                    candidates.append((mtime, name, d, info))
    candidates.sort(reverse=True)
    if candidates:
        _mt, name, d, info = candidates[0]
        if FIX:
            atomic_symlink(os.path.join("snapshots", name), current_path)
            current_valid = True
            current_dir = d
            add("fixed", "snapshot-current-recuperado",
                f"current -> snapshots/{name} ({info[:12]}…)")
        else:
            add("issue", "snapshot-recuperable",
                f"se puede recuperar el snapshot válido {name}")
    else:
        # layout legacy sin `current`: la ruta estable contiene el flake
        if not (os.path.isfile(os.path.join(stable_path, "flake.nix"))):
            add("error", "snapshot-sin-valido",
                "no hay snapshot válido ni flake legacy en la ruta estable")

if current_valid and current_dir:
    for link_name, target in (("catalog.tsv", "current/catalog.tsv"),
                              ("catalog.tsv.sig", "current/catalog.tsv.sig")):
        lp = os.path.join(conf_dir, link_name)
        if not os.path.exists(os.path.join(current_dir, link_name)):
            continue
        if os.path.islink(lp) and os.readlink(lp) == target:
            continue
        add("issue", f"{link_name}-enlace", f"{lp} no apunta a {target}")
        if FIX:
            if os.path.exists(lp) and not os.path.islink(lp):
                try:
                    shutil.copy2(lp, lp + ".termux-nix.bak")
                except OSError:
                    pass
            atomic_symlink(target, lp)
            add("fixed", f"{link_name}-enlace", f"{lp} -> {target}")

def stable_tree_digest(root):
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir != ".":
            st = os.lstat(dirpath)
            h.update(b"D\0" + rel_dir.encode() + b"\0"
                     + oct(st.st_mode & 0o7777).encode() + b"\0")
        for name in filenames:
            p = os.path.join(dirpath, name)
            rel = os.path.relpath(p, root)
            st = os.lstat(p)
            if os.path.islink(p):
                h.update(b"L\0" + rel.encode() + b"\0"
                         + os.readlink(p).encode() + b"\0")
            else:
                h.update(b"F\0" + rel.encode() + b"\0"
                         + oct(st.st_mode & 0o7777).encode() + b"\0")
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                h.update(b"\0")
    return h.hexdigest()


def stable_matches_current():
    if not (os.path.isdir(stable_path) and not os.path.islink(stable_path)
            and os.path.isfile(os.path.join(stable_path, "flake.nix"))):
        return False
    if not (current_valid and current_dir and os.path.isfile(
            os.path.join(current_dir, "termux-flake", "flake.nix"))):
        return False
    try:
        return (stable_tree_digest(stable_path)
                == stable_tree_digest(os.path.join(current_dir, "termux-flake")))
    except OSError:
        return False


stable_real_dir = (os.path.isfile(os.path.join(stable_path, "flake.nix"))
                   and not os.path.islink(stable_path))
stable_ok = stable_matches_current()
if not stable_ok:
    if current_valid and current_dir and os.path.isfile(
            os.path.join(current_dir, "termux-flake", "flake.nix")):
        add("issue", "flake-estable",
            f"{stable_path} no es una copia actualizada de current/termux-flake")
        if FIX:
            src = os.path.join(current_dir, "termux-flake")
            tmp = stable_path + ".reconcile-new.%d" % os.getpid()
            old_moved = None
            try:
                if os.path.isdir(tmp) and not os.path.islink(tmp):
                    shutil.rmtree(tmp)
                elif os.path.lexists(tmp):
                    os.unlink(tmp)
                shutil.copytree(src, tmp, symlinks=True)
                if os.path.lexists(stable_path):
                    legacy = os.path.join(
                        os.path.dirname(snap_root),
                        "legacy-stable-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                        + "-%d" % os.getpid())
                    os.makedirs(legacy, exist_ok=True)
                    dest = os.path.join(legacy, "termux-flake")
                    if os.path.islink(stable_path):
                        os.symlink(os.readlink(stable_path), dest)
                        os.unlink(stable_path)
                    else:
                        shutil.move(stable_path, dest)
                    old_moved = dest
                    add("fixed", "flake-estable",
                        f"contenido previo conservado en {dest}")
                os.rename(tmp, stable_path)
                add("fixed", "flake-estable",
                    f"{stable_path} sincronizado con current/termux-flake")
            except OSError as exc:
                if os.path.isdir(tmp) and not os.path.islink(tmp):
                    shutil.rmtree(tmp, ignore_errors=True)
                if old_moved and not os.path.lexists(stable_path):
                    try:
                        if os.path.islink(old_moved):
                            os.symlink(os.readlink(old_moved), stable_path)
                        else:
                            shutil.move(old_moved, stable_path)
                    except OSError:
                        pass
                add("error", "flake-estable",
                    f"no se pudo sincronizar {stable_path}: {exc}")
            stable_ok = stable_matches_current()
        if not stable_ok and not any(
                i["code"] == "flake-estable" and i["status"] == "error"
                for i in items):
            add("error", "flake-estable",
                f"{stable_path} no quedó como copia de current/termux-flake")
    elif stable_real_dir:
        add("warning", "flake-legacy",
            f"{stable_path} es un directorio legacy válido; se conserva")
    else:
        add("error", "flake-ausente", "no existe el flake local en la ruta estable")

# ---------------------------------------------------------------------------
# 2. Registro de flakes (termux y templates -> ruta estable; extras propios)
# ---------------------------------------------------------------------------
registry_ok = False
kept = []
registry_corrupt = False
if os.path.isfile(registry_path):
    try:
        data = json.load(open(registry_path, encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 2 \
                or not isinstance(data.get("flakes"), list):
            raise ValueError("version/flakes inválidos")
        found = {}
        parsed_kept = []
        for entry in data["flakes"]:
            if not isinstance(entry, dict):
                raise ValueError("entrada de registro no es objeto")
            origin = entry.get("from")
            if not isinstance(origin, dict):
                origin = {}
            target = entry.get("to")
            if target is not None and not isinstance(target, dict):
                raise ValueError("entrada con 'to' inválido")
            fid = origin.get("id")
            if fid in ("termux", "templates"):
                found[fid] = (target or {}).get("path")
            else:
                parsed_kept.append(entry)
        kept = parsed_kept
        registry_ok = all(found.get(fid) == stable_path
                          for fid in ("termux", "templates"))
        if not registry_ok:
            add("issue", "flake-registry",
                f"termux/templates deben apuntar a {stable_path}")
    except Exception as exc:  # noqa: BLE001
        kept = []
        registry_corrupt = True
        add("issue", "flake-registry-corrupto", str(exc))
else:
    add("issue", "flake-registry-ausente", f"falta {registry_path}")

if not registry_ok:
    if FIX and not registry_corrupt and (stable_ok or stable_real_dir) \
            and os.path.isfile(os.path.join(stable_path, "flake.nix")):
        flakes = [
            {"from": {"type": "indirect", "id": fid},
             "to": {"type": "path", "path": stable_path}}
            for fid in ("termux", "templates")
        ] + kept
        try:
            atomic_write(registry_path, (json.dumps(
                {"version": 2, "flakes": flakes}, indent=2) + "\n").encode(),
                backup=False)
            add("fixed", "flake-registry",
                f"termux y templates -> {stable_path}")
        except OSError as exc:
            add("error", "flake-registry", f"no se pudo escribir: {exc}")
    elif registry_corrupt:
        add("warning", "flake-registry-pendiente",
            "registro corrupto: no se sobrescribe automáticamente; revísalo y repite el diagnóstico")
    elif not registry_ok:
        add("warning", "flake-registry-pendiente",
            "se corregirá cuando la ruta estable sea copia actual de current/termux-flake o exista un flake legacy")

# ---------------------------------------------------------------------------
# 3. nix.conf: no pisar claves personalizadas
# ---------------------------------------------------------------------------
conf_paths = [os.path.join(conf_dir, "nix.conf"),
              os.path.join(prefix, "etc", "nix", "nix.conf")]
conf_texts = {}
for conf in conf_paths:
    if not os.path.lexists(conf):
        continue
    try:
        with open(conf, encoding="utf-8", errors="replace") as fh:
            conf_texts[conf] = fh.read()
    except OSError as exc:
        add("error", "nix-conf-ilegible",
            f"no se pudo leer {conf}: {exc}")
        continue


def conf_values(key):
    pat = re.compile(r"(?m)^\s*%s\s*=\s*(.*)$" % re.escape(key))
    vals = []
    for conf, text in conf_texts.items():
        m = pat.search(text)
        if m:
            vals.append((conf, m.group(1).strip()))
    return vals


def conf_key_present(key):
    return bool(conf_values(key))


for key in ("flake-registry", "system", "http2", "http-connections",
            "connect-timeout", "stalled-download-timeout",
            "filetransfer-retry-attempts", "narinfo-cache-negative-ttl"):
    vals = conf_values(key)
    if len({v for _c, v in vals}) > 1:
        add("warning", "nix-conf-conflicto",
            f"{key} difiere entre ficheros nix.conf: "
            + ", ".join(f"{c}={v}" for c, v in vals))

reg_vals = conf_values("flake-registry")
bad_reg = [(c, v) for c, v in reg_vals if v != registry_path]
if bad_reg:
    add("warning", "nix-conf-registry-personalizado",
        f"{bad_reg[0][0]}: flake-registry = {bad_reg[0][1]} (se respeta)")
http2_vals = conf_values("http2")
bad_http2 = [(c, v) for c, v in http2_vals if v not in ("false", "0", "no")]
if bad_http2:
    add("warning", "nix-conf-http2-personalizado",
        f"{bad_http2[0][0]}: http2 = {bad_http2[0][1]} (se respeta)")

for conf in conf_paths:
    if conf not in conf_texts or os.path.islink(conf):
        continue
    text = conf_texts[conf]
    added = []
    # Las claves se comprueban en el conjunto de ambos ficheros: si el
    # usuario definió una en cualquiera, no se añade en el otro (el de
    # NIX_CONF_DIR tiene precedencia y anularía su elección).
    if not conf_key_present("flake-registry"):
        added.append(f"# Flake del catálogo (termux-nix)\nflake-registry = {registry_path}")
    if not conf_key_present("system") and arch in ("x86_64", "aarch64"):
        added.append(f"system = {arch}-android")
    if not conf_key_present("http2"):
        added.append("# Red conservadora de termux-nix (HTTP/2 se cuelga con assets grandes)\nhttp2 = false")
    if not conf_key_present("http-connections"):
        added.append("http-connections = 2")
    net_defaults = (
        ("connect-timeout", "60"),
        ("stalled-download-timeout", "300"),
        ("filetransfer-retry-attempts", "5"),
        ("narinfo-cache-negative-ttl", "0"),
    )
    for key, default in net_defaults:
        if not conf_key_present(key):
            added.append(f"# Defaults de descarga termux-nix (solo si faltan)\n{key} = {default}")
    if added:
        add("issue", "nix-conf", f"{conf}: faltan {', '.join(a.splitlines()[0] for a in added)}")
        if FIX:
            try:
                atomic_write(conf, (text.rstrip("\n") + "\n\n" + "\n".join(added) + "\n").encode(),
                             backup=True)
                add("fixed", "nix-conf", f"{conf}: claves añadidas (backup .termux-nix.bak)")
            except OSError as exc:
                add("error", "nix-conf", f"{conf}: {exc}")

# ---------------------------------------------------------------------------
# 4. Plantillas/proyectos obsoletos en $HOME (solo ruta antigua a flake:termux)
# ---------------------------------------------------------------------------
OLD_INPUT_RE = re.compile(
    r'(?P<indent>[ \t]*)inputs\.termux\.url[ \t]*=[ \t]*'
    r'"path:/data/data/com\.termux/files/usr/nix/etc/(?:current/)?termux-flake";')


def scan_home():
    home = os.environ.get("HOME", "")
    if SKIP_HOME or not home or not os.path.isdir(home):
        return
    skip_dirs = {".nix-profile", ".cache", ".git", ".local", "node_modules",
                 "nix", "Android", "storage", "tmp", ".termux"}
    for root, dirs, files in os.walk(home, followlinks=False):
        rel = os.path.relpath(root, home)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = [d for d in dirs
                   if d not in skip_dirs and not d.startswith(".")
                   and not os.path.islink(os.path.join(root, d))]
        if depth >= 4:
            dirs[:] = []
        if "flake.nix" not in files:
            continue
        path = os.path.join(root, "flake.nix")
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "path:/data/data/com.termux/files/usr/nix/etc/" not in text:
            continue
        m = OLD_INPUT_RE.search(text)
        if not m:
            continue
        indent = m.group("indent")
        new = OLD_INPUT_RE.sub(f'{indent}inputs.termux.url = "flake:termux";', text)
        changed = ["inputs.termux.url -> flake:termux"]
        # Añadir follows de nixpkgs si no hay input nixpkgs explícito y la
        # firma de outputs admite el argumento (evita el aviso de bashInteractive).
        if "inputs.nixpkgs" not in new:
            out_re = re.compile(r'(outputs\s*=\s*\{)([^}]*)(\}:)')
            om = out_re.search(new)
            can = False
            if om and "..." in om.group(2):
                can = True
            elif om and re.fullmatch(r"\s*self\s*,\s*termux\s*,?\s*", om.group(2)):
                new = out_re.sub(lambda x: x.group(1) + x.group(2).rstrip()
                                 + (", nixpkgs " if not x.group(2).rstrip().endswith(",") else " nixpkgs ")
                                 + x.group(3), new, count=1)
                can = True
            if can:
                follows = f'{indent}# Resuelve bashInteractive de `nix develop` en termux.\n{indent}inputs.nixpkgs.follows = "termux";\n'
                # inserción segura tras la línea reemplazada
                line_end = new.find("\n", new.find('inputs.termux.url = "flake:termux";'))
                if line_end != -1:
                    new = new[:line_end + 1] + follows + new[line_end + 1:]
                changed.append("inputs.nixpkgs.follows = termux")
            else:
                add("warning", "plantilla-sin-follows",
                    f"{path}: añade a mano inputs.nixpkgs.follows = \"termux\" si usas nix develop")
        add("issue", "plantilla-obsoleta", f"{path}: {', '.join(changed)}")
        if FIX:
            bak = path + ".termux-nix.bak"
            try:
                if not os.path.exists(bak):
                    shutil.copy2(path, bak)
                atomic_write(path, new.encode(), backup=False)
                add("fixed", "plantilla-obsoleta", f"{path} (backup {os.path.basename(bak)})")
            except OSError as exc:
                add("error", "plantilla-obsoleta", f"{path}: {exc}")
        lock = os.path.join(root, "flake.lock")
        if os.path.isfile(lock):
            try:
                ltext = open(lock, encoding="utf-8", errors="replace").read()
            except OSError:
                ltext = ""
            if "termux-flake" in ltext and "path" in ltext:
                add("warning", "flake-lock-ruta-local",
                    f"{lock}: lock con ruta local; usa nix flake lock --override-input termux <URL inmutable>")


scan_home()

# ---------------------------------------------------------------------------
# 5. Alternativas y activación (pak/engine)
# ---------------------------------------------------------------------------
def engine_shell():
    for cand in (os.path.join(prefix, "bin", "bash"), os.path.join(prefix, "bin", "sh")):
        if os.path.exists(cand):
            return cand
    return shutil.which("bash") or "bash"


def run_engine_install_tools():
    engine = os.path.join(nix_root, "bin", "termux-nix-activate")
    if not os.path.isfile(engine):
        add("error", "motor-ausente", f"falta {engine}")
        return False
    env = dict(os.environ)
    env["PREFIX"] = prefix
    env["NIX_ROOT"] = nix_root
    env["NIX_CONF_DIR"] = conf_dir
    journal_dir = state_dir
    try:
        os.makedirs(journal_dir, exist_ok=True)
    except OSError:
        pass
    journal = os.path.join(journal_dir, "activation.tsv")
    r = run_tool([engine_shell(), engine, "--prefix", prefix,
                  "--journal", journal, "--install-tools"],
                 env=env, timeout=120)
    if r.returncode != 0:
        add("error", "update-alternatives-instalar",
            (r.stderr or r.stdout or "rc=%d" % r.returncode).strip()[:300])
        return False
    return True


shim = os.path.join(prefix, "bin", "update-alternatives")
if not (os.path.isfile(shim) and os.access(shim, os.X_OK)):
    add("issue", "update-alternatives-ausente", f"falta {shim}")
    if FIX and run_engine_install_tools():
        add("fixed", "update-alternatives-ausente", f"{shim} instalado")
else:
    try:
        head = open(shim, "rb").read(4096)
    except OSError:
        head = b""
    if b"termux-nix update-alternatives" not in head:
        add("warning", "update-alternatives-externo",
            f"{shim} no parece el shim de termux-nix; se respeta")
    if b"<\x00" in head or b"\x00" in head:
        add("issue", "update-alternatives-corrupto", f"{shim} no es un script de texto")
        if FIX and run_engine_install_tools():
            add("fixed", "update-alternatives-corrupto", f"{shim} reinstalado")

alts_reg = os.path.join(alts_dir, "alternatives.tsv")
alts_cur = os.path.join(alts_dir, "alternatives.current")


def read_alts():
    masters = []
    slaves = []
    if not os.path.lexists(alts_reg):
        return masters, slaves
    try:
        lines = open(alts_reg, encoding="utf-8", errors="replace").read().splitlines()
    except OSError as exc:
        add("error", "alternatives-registro-ilegible",
            f"no se pudo leer {alts_reg}: {exc}")
        return masters, slaves
    for line in lines:
        parts = line.split("\t")
        if parts and parts[0] == "@slave" and len(parts) >= 6:
            slaves.append(parts[1:6])
        elif len(parts) >= 4 and parts[0]:
            masters.append(parts[:4])
    return masters, slaves


def manual_map():
    out = {}
    if os.path.lexists(alts_cur):
        try:
            for line in open(alts_cur, encoding="utf-8", errors="replace").read().splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    out[parts[0]] = parts[1]
        except OSError as exc:
            add("error", "alternatives-current-ilegible",
                f"no se pudo leer {alts_cur}: {exc}")
    return out


def run_refresh_alts():
    if not (os.path.isfile(shim) and os.access(shim, os.X_OK)):
        return False
    env = dict(os.environ)
    env["PREFIX"] = prefix
    r = run_tool([shim, "--refresh-all"], env=env, timeout=120)
    if r.returncode != 0:
        add("error", "alternatives-refresh",
            (r.stderr or r.stdout or "rc=%d" % r.returncode).strip()[:300])
        return False
    return True


def verify_alts():
    masters, slaves = read_alts()
    manual = manual_map()
    bad = []
    names = []
    for name, link, path, prio in masters:
        if name not in names:
            names.append(name)
    for name in names:
        rows = [r for r in masters if r[0] == name]
        if not rows:
            continue
        link = rows[0][1]
        selected = None
        if name in manual:
            for _n, _l, p, _pr in rows:
                if p == manual[name] and (os.path.exists(p) or os.path.islink(p)):
                    selected = p
                    break
        if selected is None:
            best_prio = None
            for _n, _l, p, pr in rows:
                if not (os.path.exists(p) or os.path.islink(p)):
                    continue
                try:
                    v = int(pr)
                except ValueError:
                    v = 0
                if selected is None or v > best_prio:
                    selected = p
                    best_prio = v
        etc_link = os.path.join(prefix, "etc", "alternatives", name)
        if selected is None:
            bad.append(f"{name}: sin candidato existente")
            continue
        if not os.path.islink(etc_link) or os.readlink(etc_link) != selected:
            bad.append(f"{name}: etc/alternatives no apunta al seleccionado")
        if not os.path.islink(link) or os.readlink(link) != etc_link:
            bad.append(f"{name}: enlace público {link} incorrecto")
        for master_name, candidate, sname, slink, spath in slaves:
            if master_name != name or candidate != selected:
                continue
            setc = os.path.join(prefix, "etc", "alternatives", sname)
            if not os.path.islink(setc) or os.readlink(setc) != spath:
                bad.append(f"{name}/{sname}: esclavo etc/alternatives incorrecto")
            if not os.path.islink(slink) or os.readlink(slink) != setc:
                bad.append(f"{name}/{sname}: enlace público {slink} incorrecto")
    return masters, slaves, bad


masters, slaves, alt_bad = verify_alts()
if alt_bad:
    add("issue", "alternatives-enlaces", "; ".join(alt_bad[:8]))
    if FIX and run_refresh_alts():
        masters, slaves, alt_bad = verify_alts()
        if alt_bad:
            add("error", "alternatives-enlaces", "; ".join(alt_bad[:8]))
        else:
            add("fixed", "alternatives-enlaces", "enlaces refrescados")

# Packages installed (manifest.json o enlaces de la generación)
gen = profile_generation()
pkg_paths = sorted(profile_store_paths(gen))
expected_links = []  # (pkg, version, link, name, path)
unregistered_pairs = set()

install_re = re.compile(
    r'--install\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?\s+"?([^"\s]+)"?')

for pdir in pkg_paths:
    postinst = os.path.join(pdir, "nix-support", "control", "postinst")
    if not os.path.isfile(postinst):
        continue
    try:
        ptext = open(postinst, encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    if "--install" not in ptext:
        continue
    joined = ptext.replace("\\\n", " ")
    found = install_re.findall(joined)
    if not found:
        continue
    meta = {}
    try:
        for line in open(os.path.join(pdir, "nix-support", "termux-meta"),
                         encoding="utf-8", errors="replace"):
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                meta[k] = v
    except OSError:
        pass
    pkg_name = meta.get("pkg", os.path.basename(pdir))
    pkg_ver = meta.get("version", "")
    reg_names = {(n, p) for n, _l, p, _pr in masters}
    missing = [(link, name, path) for link, name, path in found
               if (name, path) not in reg_names]
    if missing:
        for _link, name, path in missing:
            unregistered_pairs.add((name, path))
        add("issue", "alternatives-sin-registrar",
            f"{pkg_name}: " + ", ".join(n for _l, n, _p in missing))
        if FIX and os.path.isfile(shim) and os.access(shim, os.X_OK):
            marker = "Automatically added by termux_step_create_alternatives"
            endmark = "# End automatically added section"
            si = ptext.find(marker)
            ei = ptext.find(endmark, si)
            if si >= 0 and ei >= 0:
                section = "#!/bin/sh\n" + ptext[si:ei + len(endmark)] + "\n"
                fd, tmp = tempfile.mkstemp(prefix=".reconcile-alts.", suffix=".sh",
                                           dir=state_dir if os.path.isdir(state_dir) else None)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(section)
                    env = dict(os.environ)
                    env["PREFIX"] = prefix
                    env["PATH"] = os.path.join(prefix, "bin") + ":" + env.get("PATH", "/system/bin")
                    shell = os.path.join(prefix, "bin", "sh")
                    if not os.path.exists(shell):
                        shell = shutil.which("sh") or "/system/bin/sh"
                    r = run_tool([shell, tmp, "configure", pkg_ver], env=env, timeout=120)
                    if r.returncode != 0:
                        add("error", "alternatives-registrar",
                            f"{pkg_name}: {(r.stderr or r.stdout).strip()[:300]}")
                    else:
                        add("fixed", "alternatives-sin-registrar",
                            f"{pkg_name}: postinst alternatives ejecutado")
                finally:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
    for link, name, path in found:
        expected_links.append((pkg_name, link, name, path))

if FIX and any(i["code"] == "alternatives-sin-registrar" and i["status"] == "fixed" for i in items):
    run_refresh_alts()
    masters, slaves, alt_bad = verify_alts()
    if alt_bad:
        add("error", "alternatives-enlaces", "; ".join(alt_bad[:8]))

registered_after = {(n, p) for n, _l, p, _pr in masters}
for pkg_name, link, name, path in expected_links:
    if (name, path) in unregistered_pairs \
            and (name, path) not in registered_after:
        # Ya reportado como alternatives-sin-registrar; en doctor sin -fix
        # no es un error adicional que el enlace aún no exista.
        continue
    if not os.path.lexists(link):
        add("error", "executable-sin-enlace",
            f"{pkg_name}: {link} (alternativa {name}) no existe tras reconciliar")

# Enlaces de activación faltantes de la generación activa.
if gen:
    missing_links = []

    def missing_walk_error(exc):
        add("error", "activacion-walk",
            f"no se pudo recorrer la generación {gen}: {exc}")

    try:
        for root, dirs, files in os.walk(
                gen, followlinks=False, onerror=missing_walk_error):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
            for name in files:
                source = os.path.join(root, name)
                rel = os.path.relpath(source, gen)
                if rel.startswith("nix-support/control/") or rel == "manifest.json":
                    continue
                target = os.path.join(prefix, rel)
                if not (os.path.islink(target) or os.path.lexists(target)):
                    missing_links.append(rel)
    except OSError as exc:
        add("error", "activacion-walk", str(exc))
    if missing_links:
        add("issue", "activacion-enlaces",
            f"{len(missing_links)} enlaces faltantes (p.ej. {missing_links[0]})")
        if FIX:
            engine = os.path.join(nix_root, "bin", "termux-nix-activate")
            journal = os.path.join(state_dir, "activation.tsv")
            if os.path.isfile(engine):
                env = dict(os.environ)
                env["PREFIX"] = prefix
                env["NIX_ROOT"] = nix_root
                env["NIX_CONF_DIR"] = conf_dir
                argv = [engine_shell(), engine, "--prefix", prefix,
                        "--generation", gen, "--journal", journal,
                        "--on-collision", "keep", "--protect", os.path.join(prefix, "bin", "pkg"),
                        "--protect", os.path.join(prefix, "var"),
                        "--protect", nix_root]
                if os.path.isfile(journal):
                    prev = ""
                    try:
                        prev = open(os.path.join(state_dir, "activation.current"),
                                    encoding="utf-8").read().strip()
                    except OSError:
                        pass
                    if not prev:
                        prev = gen
                    if prev == gen:
                        argv += ["--upgrade-from", gen]
                    else:
                        add("warning", "activacion-generacion",
                            f"journal de activación de otra generación ({prev!r}); no se repara automáticamente")
                        argv = []
                if argv:
                    r = run_tool(argv, env=env, timeout=300)
                    if r.returncode != 0:
                        add("error", "activacion-enlaces",
                            (r.stderr or r.stdout).strip()[:300])
                    else:
                        try:
                            os.makedirs(state_dir, exist_ok=True)
                            marker = os.path.join(state_dir, "activation.current")
                            tmp_marker = marker + ".tmp.%d" % os.getpid()
                            with open(tmp_marker, "w", encoding="utf-8") as fh:
                                fh.write(gen + "\n")
                            os.replace(tmp_marker, marker)
                        except OSError as exc:
                            add("error", "activacion-current",
                                f"no se pudo publicar activation.current: {exc}")
                        else:
                            add("fixed", "activacion-enlaces",
                                f"enlaces reparados para {os.path.basename(gen)}")
            else:
                add("error", "motor-ausente", f"falta {engine}")

# ---------------------------------------------------------------------------
# Salida
# ---------------------------------------------------------------------------
errors = [i for i in items if i["status"] == "error"]
if AS_JSON:
    print(json.dumps({"schema": 1, "prefix": prefix, "fix": FIX,
                      "ok": not errors, "items": items}, indent=2, sort_keys=True))
else:
    labels = {"ok": "OK", "issue": "AVISO", "fixed": "CORREGIDO",
              "warning": "AVISO", "error": "ERROR"}
    for item in items:
        print(f"{labels.get(item['status'], item['status'])}: "
              f"{item['code']}: {item['detail']}")
    if not items:
        print("OK: sin problemas detectados")
    if FIX:
        changed = sum(1 for i in items if i["status"] == "fixed")
        print(f"RESULTADO: reconciliado ({changed} cambios, {len(errors)} errores)")
    else:
        issues = sum(1 for i in items if i["status"] in ("issue", "warning", "error"))
        print(f"RESULTADO: diagnóstico ({issues} hallazgos, {len(errors)} errores; usa --fix)")
sys.exit(1 if errors else 0)
