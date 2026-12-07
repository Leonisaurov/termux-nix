# REPORT.md — estado consolidado

Fecha: 2026-12-07 (sesión 1).

## Resumen

Se descartó el enfoque anterior (Nix glibc sobre `/nix` con root o proot) y se
demostró la hipótesis central del proyecto: **Nix 2.36.0 compila, enlaza y
funciona como programa nativo de Bionic**, con el store dentro de Termux
(`$PREFIX/nix/store`), sin glibc, PRoot, chroot ni root en el producto.

## Verificado (nivel 2, Termux Runtime x86_64)

- Build completo de Nix 2.36.0 con clang 21/libc++ de Termux.
- Evaluador, store SQLite, derivaciones, perfiles, generaciones, rollback,
  GC, export/import NAR.
- Binary cache local firmada (ed25519), verificación y sustitución.
- Rechazo de artefacto corrupto; recuperación tras build interrumpido.
- Importación de `.deb` oficiales al store y ejecución desde el store.
- Cierre de dependencias declarado y visible en la DB de Nix.
- Suite funcional: 109 PASS / 8 FAIL / 21 SKIP; los FAIL clasificados como
  artefactos del entorno o funcionalidad fuera del objetivo, ninguno
  demostrado como bug del port.
- Convertidor prototipo Termux APT → Nix: `hello`, `ripgrep` y los cierres de
  `git` (14), `python` (17) y `bash` (48) construidos; `git`, `python` y `bash`
  ejecutan desde el store.
- Recetas `libblake3` y `libgc` (C++ habilitado) validadas con el motor real de
  termux-packages, tanto en on-device (Termux Runtime) como en el contenedor
  Docker oficial (x86_64). Receta `nix`: build en contenedor en curso.

## No verificado / pendiente

- **Dispositivo Android físico** (nivel 4): todo lo de permisos reales,
  SELinux, user namespaces, espacio y comportamiento de la app Termux.
- **aarch64**: entorno creado; toolchain/deps instalándose bajo QEMU al
  escribir esto. Aún no hay build aarch64.
- Validación de las recetas `packages/` con el motor real de termux-packages
  y su CI.
- Scripts de mantenimiento, conffiles, alternativas, colisiones del catálogo.
- Bootstrap completo y sustitución de APT (diseño en `BOOTSTRAP-DESIGN.md`).
- Binary cache remota y catálogo publicado.

## Decisiones clave

- Nix 2.36.0 (ADR-0002), Meson.
- Store propuesto: `$PREFIX/nix/store` (ADR-0003, propuesta).
- Single-user sin daemon (ADR-0004).
- Sandbox: desactivado por ahora, pendiente de prueba en dispositivo
  (ADR-0005).
- Conversión de paquetes: S1 (prefijo fusionado) como núcleo, S2 selectiva
  (PACKAGE-CONVERSION.md).

## Riesgos principales

1. Comportamiento en Android real (permisos, SELinux, userns, `/data/data`
   symlink, límites de tamaño de path/shebang).
2. Validar que las recetas producen el mismo resultado que el build manual.
3. Semántica de conffiles/scripts al administrar `$PREFIX` con dos modelos
   (Nix inmutable vs prefijo mutable).
4. aarch64 bajo QEMU es lento; el camino de producto es termux-packages
   cross-compile/CI.
