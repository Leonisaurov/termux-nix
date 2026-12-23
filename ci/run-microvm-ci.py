#!/usr/bin/env python3
"""Arranca el runner MicroVM pinado de proot-termux como harness de CI.

No modifica el checkout pinado: importa su ``run-microvm.py`` y solo ajusta
la RAM de QEMU (``-m 256M`` por defecto) al valor de ``TERMUX_MICROVM_RAM``.
El banco de M22 ejecuta builds locales de Nix (termuxpkgs) y el default de
256 MiB provoca SIGKILL del builder por OOM en el guest; 4 GiB mantiene el
mismo kernel/init/SELinux/seccomp y deja margen para sysroot/plantillas bajo
TCG (la corrida final 51202263907 con 1 GiB murió por señal 9 al construir
termuxpkgs-sysroot; 4 GiB da margen para sysroot y plantillas).
En Android real la memoria la fija el dispositivo; esto es solo del banco.

Uso: run-microvm-ci.py RUTA_AL_RUNNER [args de run-microvm.py...]
"""
import importlib.util
import os
import re
import sys


def main() -> int:
    if len(sys.argv) < 2:
        print("uso: run-microvm-ci.py RUNNER [args...]", file=sys.stderr)
        return 2
    runner_path = os.path.abspath(sys.argv[1])
    if not os.path.isfile(runner_path):
        print(f"run-microvm-ci: no existe {runner_path}", file=sys.stderr)
        return 2
    ram = os.environ.get("TERMUX_MICROVM_RAM", "2048M")
    if not re.match(r"^[1-9][0-9]*[MG]$", ram):
        print(f"run-microvm-ci: TERMUX_MICROVM_RAM inválido: {ram!r}",
              file=sys.stderr)
        return 2
    spec = importlib.util.spec_from_file_location("trvm_runner", runner_path)
    if spec is None or spec.loader is None:
        print("run-microvm-ci: no se pudo cargar el runner", file=sys.stderr)
        return 2
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    original = mod.qemu_base
    print(f"run-microvm-ci: RAM configurada={ram}", flush=True)

    def qemu_base_with_ram(image, mode, arch="x86_64"):
        cmd, accel, error = original(image, mode, arch)
        if cmd:
            try:
                idx = cmd.index("-m")
            except ValueError as exc:
                raise SystemExit(
                    "run-microvm-ci: qemu_base sin -m; no se puede fijar RAM"
                ) from exc
            if idx + 1 >= len(cmd):
                raise SystemExit("run-microvm-ci: qemu_base con -m sin valor")
            cmd = list(cmd)
            cmd[idx + 1] = ram
        return cmd, accel, error

    mod.qemu_base = qemu_base_with_ram
    sys.argv = [runner_path] + sys.argv[2:]
    return int(mod.main())


if __name__ == "__main__":
    sys.exit(main())
