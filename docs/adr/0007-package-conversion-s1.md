# ADR-0007: conversión de paquetes Termux con S1 (prefijo fusionado)

- Estado: aceptada como estrategia base; S2 queda como refinamiento selectivo
- Fecha: 2026-12-07
- Contexto: los paquetes oficiales de Termux se construyen para un `$PREFIX`
  mutable. Una muestra de 20 `.deb` mostró 438/440 ELF con
  `RUNPATH=/data/data/com.termux/files/usr/lib` y 438 con la cadena
  `$PREFIX` incrustada. Reescribir todo a store paths (S2) implicaría tocar
  cientos de binarios por decena de paquetes y romper heurísticas.
- Decisión: importar el payload del `.deb` a un store path con el layout de
  `$PREFIX`, preservar las referencias internas a `$PREFIX`, declarar el
  cierre Termux en `nix-support/termux-deps` (referencias Nix reales) y
  materializar las generaciones en `$PREFIX` por symlinks con journal y
  rollback (`scripts/termux-link.py` es el prototipo).
- Consecuencias: se conservan store inmutable, hashes, cierre, perfiles,
  generaciones, GC y rollback. No hay aislamiento por paquete en runtime; los
  conffiles y scripts de mantenimiento necesitan capa propia. La unidad de
  consistencia en runtime es la generación, no el paquete.
- Evidencia: `PACKAGE-CONVERSION.md`; cierres `hello`, `ripgrep`, `git`,
  `python` y `bash` construidos y ejecutados.
