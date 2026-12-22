#!/usr/bin/env python3
"""Auditoría offline de scripts de mantenimiento (preinst/postinst/prerm/postrm).

Recorre rutas del catálogo convertido (store Nix o árbol extraído) buscando
``nix-support/control/{preinst,postinst,prerm,postrm}`` y clasifica cada
dependencia hacia APT/dpkg/servicios del sistema:

  native-compat          cubierto por termux-nix sin APT/dpkg real
                         (update-alternatives, py3compile/py3clean nativos,
                         consultas dpkg -L/-S/-s/-W/-l de la fachada).
  adaptation-needed      requiere adaptación adicional (apt-get/apt,
                         dpkg-divert/dpkg-trigger, lecturas de
                         /var/lib/dpkg, auxiliares de sistema).
  real-incompatibility   operación incompatible con Termux sin root
                         (dpkg mutante, modprobe/mount/systemctl, etc.).
  unnecessary-justified  comprobación o auxiliar opcional que no afecta a la
                         corrección (guards `command -v dpkg`, cachés
                         opcionales de iconos/desktop/mime).

No modifica nada, no usa red y no ejecuta los scripts. Salida legible o JSON
(``--json``) para evidencia; ``--fail-on`` permite gates de catálogo.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SCRIPTS = ("preinst", "postinst", "prerm", "postrm")
CLASSES = (
    "native-compat",
    "adaptation-needed",
    "real-incompatibility",
    "unnecessary-justified",
)
# Prioridad: la clase más grave determina la clasificación del script.
SEVERITY = {
    "unnecessary-justified": 0,
    "native-compat": 1,
    "adaptation-needed": 2,
    "real-incompatibility": 3,
}

RULES = [
    # (clase, token, motivo, regex)
    ("real-incompatibility", "dpkg-mutating",
     "dpkg mutante (instalar/desinstalar/configurar) no soportado sin dpkg real",
     re.compile(r"\bdpkg(?:-query)?\b[^\n;|&]*"
                r"(?:\s(?:-i|-r|-P|--install|--remove|--purge|--unpack|"
                r"--configure|--force-[\w-]+)\b)")),
    ("real-incompatibility", "system-service",
     "servicio/systemd/init del sistema anfitrión sin equivalente en Termux",
     re.compile(r"\b(?:systemctl|service\s+\S+|update-rc\.d|invoke-rc\.d|"
                r"deb-systemd-(?:invoke|helper)|chroot)\b")),
    ("real-incompatibility", "kernel-or-mount",
     "operación de kernel/montaje privilegiada",
     re.compile(r"\b(?:modprobe|insmod|rmmod|mount\s|umount\s|"
                r"update-grub|update-initramfs)\b")),
    ("real-incompatibility", "dpkg-state-file",
     "acceso directo a la base/estado de dpkg",
     re.compile(r"/var/lib/dpkg(?:/|\b)|/var/log/dpkg\.log")),
    ("adaptation-needed", "apt-get",
     "invoca APT; en Termux Nix no hay dpkg/apt gestionando el prefijo",
     re.compile(r"\b(?:apt-get|aptitude|apt-cache|apt)\b")),
    ("adaptation-needed", "dpkg-divert",
     "dpkg-divert requiere capa de desvío propia",
     re.compile(r"\bdpkg-divert\b")),
    ("adaptation-needed", "dpkg-trigger",
     "disparadores dpkg no existen en la activación Nix",
     re.compile(r"\bdpkg-trigger\b")),
    ("adaptation-needed", "dpkg-reconfigure",
     "dpkg-reconfigure requiere dpkg real",
     re.compile(r"\bdpkg-reconfigure\b")),
    ("adaptation-needed", "dpkg-deb",
     "dpkg-deb fuera del mantenimiento Nix",
     re.compile(r"\bdpkg-deb\b")),
    ("adaptation-needed", "system-cache",
     "herramienta de caché/catálogo del sistema (puede requerir adaptación)",
     re.compile(r"\b(?:ldconfig|update-ca-certificates|"
                r"update-fonts-dir|mkfontscale)\b")),
    ("native-compat", "update-alternatives",
     "cubierto por el shim nativo update-alternatives",
     re.compile(r"\bupdate-alternatives\b")),
    ("native-compat", "py3compile-py3clean",
     "cubierto por el adaptador nativo de bytecode Python",
     re.compile(r"\b(?:py3compile|py3clean|debpython)\b")),
    ("native-compat", "dpkg-query-readonly",
     "consulta de solo lectura cubierta por la fachada dpkg limitada",
     re.compile(r"\b(?:dpkg-query|dpkg)\b[^\n;|&]*"
                r"(?:\s(?:-L|-S|-s|-W|-l|--listfiles|--search|--status|"
                r"--show|--list|--print-architecture)\b|"
                r"--showformat=)")),
    ("unnecessary-justified", "guard-dpkg-apt",
     "solo comprueba presencia de dpkg/apt (guard); no depende de ellos",
     re.compile(r"\b(?:command\s+-v|which|type)\s+(?:dpkg|dpkg-query|"
                r"apt-get|apt|update-alternatives)\b|"
                r"\[\s*[!-][a-z]?\s+\"?[^\]\n]*/bin/(?:dpkg|apt-get)\"?\s*\]")),
    ("unnecessary-justified", "optional-cache-tool",
     "regenerador opcional de cachés (no afecta a la corrección del paquete)",
     re.compile(r"\b(?:update-desktop-database|gtk-update-icon-cache|"
                r"fc-cache|update-mime-database|update-fonts-scale)\b")),
]

# Directivas que ya ejecuta la activación Nix (no requieren clasificación
# aparte si aparecen en comentarios o cabeceras shebang).
HEADER_RE = re.compile(r"^#!")


def classify_line(line: str):
    hits = []
    for cls, token, reason, rx in RULES:
        if rx.search(line):
            hits.append((cls, token, reason))
    return hits


def classify_script(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {
            "path": str(path),
            "script": path.name,
            "class": "real-incompatibility",
            "tokens": [],
            "error": str(exc),
        }
    tokens = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if HEADER_RE.match(stripped) or stripped.startswith("#"):
            continue
        for cls, token, reason in classify_line(line):
            # Lo más grave gana si el mismo token aparece en varias formas.
            prev = tokens.get(token)
            if prev is None or SEVERITY[cls] > SEVERITY[prev["class"]]:
                tokens[token] = {
                    "class": cls,
                    "token": token,
                    "reason": reason,
                    "line": lineno,
                    "text": line.strip()[:160],
                }
    if tokens:
        worst = max((t["class"] for t in tokens.values()),
                    key=lambda c: SEVERITY[c])
        script_class = worst
    else:
        script_class = "none"
    return {
        "path": str(path),
        "script": path.name,
        "class": script_class,
        "tokens": sorted(tokens.values(),
                         key=lambda t: (-SEVERITY[t["class"]], t["token"])),
    }


def find_scripts(root: Path):
    """Scripts de mantenimiento bajo root (store paths o árbol extraído)."""
    out = []
    if not root.is_dir():
        return out
    direct = root / "nix-support" / "control"
    if direct.is_dir():
        for name in SCRIPTS:
            p = direct / name
            if p.is_file():
                out.append(p)
        return out
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        # Profundidad: store/<hash-pkg>/nix-support/control/<script>
        if os.path.basename(dirpath) == "control" and \
                os.path.basename(os.path.dirname(dirpath)) == "nix-support":
            for name in SCRIPTS:
                p = Path(dirpath) / name
                if p.is_file():
                    out.append(p)
            dirnames[:] = []
    return out


def scripts_from_journal(journal: Path):
    """Store paths de paquetes activos en un journal de activación TSV."""
    roots = []
    seen = set()
    try:
        with journal.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3 or parts[0] in ("kind",):
                    continue
                if parts[0] not in ("symlink", "relink", "present", "replaced",
                                    "conffile-new", "conffile-replaced"):
                    continue
                src = parts[2]
                if not src.startswith("/"):
                    continue
                # store/<hash>-pkg/rel -> store/<hash>-pkg; prefijo lógico
                # guardado en el journal es el target real del paquete.
                parts_path = Path(src).parts
                try:
                    idx = parts_path.index("store")
                except ValueError:
                    continue
                if idx + 1 >= len(parts_path):
                    continue
                pkg = Path(*parts_path[:idx + 2])
                key = str(pkg)
                if key in seen:
                    continue
                seen.add(key)
                if pkg.is_dir():
                    roots.append(pkg)
    except OSError:
        pass
    return roots


def package_of(script_path: Path) -> str:
    # script_path = <pkg>/nix-support/control/<script>
    support = script_path.parent.parent
    meta = support / "termux-meta"
    try:
        for line in meta.read_text(encoding="utf-8",
                                   errors="replace").splitlines():
            if line.startswith("pkg="):
                return line[4:]
    except OSError:
        pass
    return support.parent.name


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Audita scripts de mantenimiento de paquetes Termux/Nix")
    ap.add_argument("--root", action="append", default=[],
                    help="directorio de paquete/store a auditar (repetible)")
    ap.add_argument("--journal", action="append", default=[],
                    help="journal de activación TSV del que leer store paths")
    ap.add_argument("--json", action="store_true", help="salida JSON")
    ap.add_argument("--out", help="escribir informe a este archivo")
    ap.add_argument("--fail-on", default="",
                    help="lista de clases que hacen fallar el gate "
                         "(p.ej. real-incompatibility,adaptation-needed)")
    args = ap.parse_args(argv)

    roots = []
    seen_roots = set()
    for r in args.root:
        p = Path(r)
        if p.is_file() and p.name.endswith(".tsv"):
            rp = p.resolve()
            if str(rp) not in seen_roots:
                seen_roots.add(str(rp))
                roots.extend(scripts_from_journal(p))
            continue
        if not p.is_dir():
            print("audit-maintenance: no existe el directorio: %s" % r,
                  file=sys.stderr)
            return 2
        if str(p.resolve()) not in seen_roots:
            seen_roots.add(str(p.resolve()))
            roots.append(p)
    for j in args.journal:
        p = Path(j)
        if not p.is_file():
            print("audit-maintenance: no existe el journal: %s" % j,
                  file=sys.stderr)
            return 2
        roots.extend(scripts_from_journal(p))

    seen_files = set()
    results = []
    for root in roots:
        for sp in find_scripts(root):
            key = str(sp.resolve())
            if key in seen_files:
                continue
            seen_files.add(key)
            res = classify_script(sp)
            res["package"] = package_of(sp)
            results.append(res)
    results.sort(key=lambda r: (r.get("package", ""), r["path"]))

    summary = {c: 0 for c in CLASSES}
    summary["none"] = 0
    counts = {}
    for r in results:
        counts[r["class"]] = counts.get(r["class"], 0) + 1
        for t in r.get("tokens", []):
            summary[t["class"]] += 1
    report = {
        "tool": "termux-nix-audit-maintenance",
        "scripts_total": len(results),
        "scripts_by_class": counts,
        "tokens_by_class": summary,
        "scripts": results,
    }

    if args.json:
        text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    else:
        lines = []
        lines.append("auditoría de mantenimiento: %d scripts" % len(results))
        for c in CLASSES:
            lines.append("  %-22s scripts=%d tokens=%d" % (
                c, counts.get(c, 0), summary[c]))
        for r in results:
            lines.append("")
            lines.append("%s [%s] paquete=%s" % (
                r["script"], r["class"], r.get("package", "?")))
            lines.append("  %s" % r["path"])
            for t in r.get("tokens", []):
                lines.append("  - %s (%s): %s [línea %d]" % (
                    t["token"], t["class"], t["reason"], t["line"]))
        text = "\n".join(lines) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)

    fail_on = [c.strip() for c in args.fail_on.split(",") if c.strip()]
    unknown = [c for c in fail_on if c not in CLASSES]
    if unknown:
        print("audit-maintenance: clase desconocida en --fail-on: %s"
              % ",".join(unknown), file=sys.stderr)
        return 2
    for c in fail_on:
        if any(r["class"] == c or any(t["class"] == c
                                      for t in r.get("tokens", []))
               for r in results):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
