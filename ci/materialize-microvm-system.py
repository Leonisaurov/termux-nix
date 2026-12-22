#!/usr/bin/env python3
"""Saca /system del prefijo en un rootfs Termux Runtime para el MicroVM de CI.

En Android real /system es una partición independiente del prefijo de la app.
En el rootfs de termux-docker, en cambio, /system es un symlink a
data/com.termux/files/usr/opt/aosp (TR-007). Eso rompe cualquier swap de
prefijo en el banco de pruebas porque el linker desaparece durante el
intercambio y los binarios nuevos no encontrarían /system tras completarlo.

Este script mueve el árbol opt/aosp a un /system real en la raíz del rootfs
de la imagen MicroVM. Es una adaptación exclusiva del banco de pruebas: no
modifica proot-termux ni el producto, y no se ejecuta en Android real.
"""
import os
import sys


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: materialize-microvm-system.py ROOTFS")
    root = os.path.abspath(sys.argv[1])
    system = os.path.join(root, "system")
    if not os.path.islink(system):
        if os.path.isdir(system):
            print(f"system already materialized: {system}")
            return 0
        raise SystemExit(f"rootfs has no /system: {root}")
    target = os.path.realpath(system)
    if not target.startswith(root + os.sep):
        raise SystemExit(f"/system target escapes rootfs: {target}")
    if not os.path.isdir(target):
        raise SystemExit(f"/system target missing: {target}")
    tmp = os.path.join(root, ".system-moved")
    if os.path.exists(tmp):
        raise SystemExit(f"temporary path already exists: {tmp}")
    os.rename(target, tmp)
    os.unlink(system)
    os.rename(tmp, system)
    for rel in ("bin/linker64", "bin/sh"):
        p = os.path.join(system, rel)
        if not os.path.exists(p):
            raise SystemExit(f"materialized /system missing {rel}: {p}")
    print(f"materialized /system outside prefix: {system}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
