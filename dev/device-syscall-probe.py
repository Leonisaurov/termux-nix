#!/usr/bin/env python3
# device-syscall-probe: comprueba qué syscalls modernas mata el filtro seccomp
# de la app en este Android. Sirve como prueba de regresión del hallazgo M11:
# under el seccomp de app, openat2/fchmodat2 (y otras) NO devuelven ENOSYS,
# matan el proceso con SIGSYS. Cualquier biblioteca que las intente "por si
# acaso" y espere ENOSYS para degradar se lleva el proceso por delante.
#
# Uso (dentro de Termux, sin root):
#   python3 dev/device-syscall-probe.py            # informe legible
#   python3 dev/device-syscall-probe.py --json     # para CI/registro
#   python3 dev/device-syscall-probe.py --require-graceful openat2,fchmodat2
#
# Código de salida: 0 si todas las sondas pedidas con --require-graceful
# degradaron (error normal), 1 si alguna fue letal o no se pudo probar.
#
# Cada sonda se ejecuta en un subproceso: el seccomp mata el proceso, así que
# probar en el mismo proceso abortaría el informe.
import argparse
import ctypes
import json
import platform
import subprocess
import sys

# arch -> {nombre: número de syscall}. Solo las que nos constan por auditoría
# del closure de Nix y de lo que usan Rust/Go/coreutils.
NUMBERS = {
    "aarch64": {
        "openat2": 437,
        "fchmodat2": 452,
        "clone3": 435,
        "close_range": 436,
        "open_tree": 428,
        "move_mount": 429,
        "landlock_create_ruleset": 444,
        "landlock_add_rule": 445,
        "landlock_restrict_self": 446,
        "epoll_pwait2": 441,
        "io_uring_setup": 425,
        "rseq": 293,
        "futex_waitv": 449,
        "statx": 291,
        "memfd_create": 279,
        "copy_file_range": 285,
        "membarrier": 283,
        "capget": 126,
        "renameat2": 276,
        "pidfd_open": 434,
    },
    "x86_64": {
        "openat2": 437,
        "fchmodat2": 452,
        "clone3": 435,
        "close_range": 436,
        "open_tree": 428,
        "move_mount": 429,
        "landlock_create_ruleset": 444,
        "landlock_add_rule": 445,
        "landlock_restrict_self": 446,
        "epoll_pwait2": 441,
        "io_uring_setup": 425,
        "rseq": 334,
        "futex_waitv": 449,
        "statx": 332,
        "memfd_create": 319,
        "copy_file_range": 326,
        "membarrier": 324,
        "capget": 125,
        "renameat2": 316,
        "pidfd_open": 434,
    },
}

# Argumentos inocuos: solo interesa si el filtro deja llegar la llamada al
# kernel (que responderá ENOENT/EBADF/EINVAL) o si mata el proceso antes.
CALLS = {
    "openat2": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
b = ctypes.create_string_buffer(24)
r = l.syscall(NR, -100, b"/nonexistent-m11-probe", ctypes.byref(b), 24)
print("graceful", r, ctypes.get_errno())
''',
    "fchmodat2": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -100, b"/nonexistent-m11-probe", 0o644, 0)
print("graceful", r, ctypes.get_errno())
''',
    "clone3": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
b = ctypes.create_string_buffer(88)
r = l.syscall(NR, ctypes.byref(b), 0)  # size 0 -> EINVAL, no crea nada
print("graceful", r, ctypes.get_errno())
''',
    "close_range": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, 3, 3, 0)  # rango vacío sobre fds ya cerrados
print("graceful", r, ctypes.get_errno())
''',
    "open_tree": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -100, b"/nonexistent-m11-probe", 0)
print("graceful", r, ctypes.get_errno())
''',
    "move_mount": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -100, b"/nonexistent-m11-probe", -100, b"/nonexistent-m11-probe2", 0)
print("graceful", r, ctypes.get_errno())
''',
    "landlock_create_ruleset": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, None, 0, 1)  # LANDLOCK_CREATE_RULESET_VERSION
print("graceful", r, ctypes.get_errno())
''',
    "landlock_add_rule": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -1, 1, None, 0)
print("graceful", r, ctypes.get_errno())
''',
    "landlock_restrict_self": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -1, 0)
print("graceful", r, ctypes.get_errno())
''',
    "epoll_pwait2": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
b = ctypes.create_string_buffer(128)
r = l.syscall(NR, -1, ctypes.byref(b), 0, None, 0)
print("graceful", r, ctypes.get_errno())
''',
    "io_uring_setup": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
b = ctypes.create_string_buffer(128)
r = l.syscall(NR, 1, ctypes.byref(b))
print("graceful", r, ctypes.get_errno())
''',
    "rseq": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, None, 0, 0, 0)
print("graceful", r, ctypes.get_errno())
''',
    "futex_waitv": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, None, 0, 0, None, 0)
print("graceful", r, ctypes.get_errno())
''',
    "statx": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
b = ctypes.create_string_buffer(256)
r = l.syscall(NR, -100, b"/", 0, 0x7ff, ctypes.byref(b))
print("graceful", r, ctypes.get_errno())
''',
    "memfd_create": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, b"m11-probe", 0)
print("graceful", r, ctypes.get_errno())
''',
    "copy_file_range": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -1, None, -1, None, 0, 0)
print("graceful", r, ctypes.get_errno())
''',
    "membarrier": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, 0, 0)
print("graceful", r, ctypes.get_errno())
''',
    "capget": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
h = ctypes.create_string_buffer(8)
d = ctypes.create_string_buffer(512)
r = l.syscall(NR, ctypes.byref(h), ctypes.byref(d))
print("graceful", r, ctypes.get_errno())
''',
    "renameat2": r'''
import ctypes
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, -100, b"/nonexistent-m11-probe", -100, b"/nonexistent-m11-probe2", 0)
print("graceful", r, ctypes.get_errno())
''',
    "pidfd_open": r'''
import ctypes, os
l = ctypes.CDLL(None, use_errno=True)
r = l.syscall(NR, os.getpid(), 0)
print("graceful", r, ctypes.get_errno())
''',
}


def machine():
    m = platform.machine()
    return {"arm64": "aarch64", "amd64": "x86_64"}.get(m, m)


def probe(name, number):
    code = "NR = %d\n" % number + CALLS[name]
    p = subprocess.run([sys.executable, "-c", code],
                       capture_output=True, text=True)
    if p.returncode == 0 and p.stdout.startswith("graceful"):
        return {"syscall": name, "number": number, "result": "graceful",
                "detail": p.stdout.strip()}
    if p.returncode < 0:
        sig = -p.returncode
        # 31 = SIGSYS en aarch64 y x86_64 (kernel signal numbering).
        kind = "killed_by_sigsys" if sig == 31 else "killed_by_signal_%d" % sig
        return {"syscall": name, "number": number, "result": kind,
                "detail": p.stderr.strip()[:200]}
    return {"syscall": name, "number": number, "result": "error",
            "detail": (p.stdout + p.stderr).strip()[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--require-graceful", default="",
                    help="lista separada por comas que debe degradar con error normal")
    args = ap.parse_args()

    arch = machine()
    table = NUMBERS.get(arch)
    if not table:
        print("arquitectura no soportada: %s" % arch, file=sys.stderr)
        return 2

    results = [probe(name, nr) for name, nr in table.items()]
    lethal = [r for r in results if r["result"] != "graceful"]

    if args.json:
        print(json.dumps({"arch": arch, "results": results,
                          "lethal": [r["syscall"] for r in lethal]},
                         indent=2, sort_keys=True))
    else:
        print("arquitectura: %s" % arch)
        for r in results:
            print("  %-24s %3d  %s" % (r["syscall"], r["number"], r["result"]))
        print("letales: %s" % (", ".join(r["syscall"] for r in lethal) or "ninguna"))

    required = [s.strip() for s in args.require_graceful.split(",") if s.strip()]
    failed = [r for r in results
              if r["syscall"] in required and r["result"] != "graceful"]
    if failed:
        print("ERROR: estas syscalls debían degradar y no lo hacen: %s"
              % ", ".join(r["syscall"] for r in failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
