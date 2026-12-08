# REPORT.md — estado consolidado

Fecha: 2026-12-07 (sesión 1).

## Resumen

Se descartó el enfoque anterior (Nix glibc sobre `/nix` con root o proot) y se
demostró la hipótesis central del proyecto: **Nix 2.36.0 compila, enlaza y
funciona como programa nativo de Bionic**, con el store dentro de Termux
(`$PREFIX/nix/store`), sin glibc, PRoot, chroot ni root en el producto.

## Verificado (nivel 2, Termux Runtime x86_64)

Nota de alcance: 3041 de 3046 entradas del catálogo `main` aarch64 resuelven
en un dry-run del conversor, sin ciclos, con `valkey` como única dependencia
sin resolver. No es una medida de compatibilidad de build.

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
- Recetas `libblake3`, `libgc` (C++ habilitado) y `nix` validadas con el motor
  real de termux-packages. Workflow `build` de GitHub Actions **verde** para
  x86_64 y aarch64 (cross). Los `.deb` de `nix` (14 ELF, 16 KiB, RUNPATH,
  sin glibc) se instalaron y probaron en Termux Runtime x86_64 y aarch64
  (QEMU): `nix --version`, `nix eval` y derivación construida.

## CI y plataforma (2026-12-08)

- Workflows `lint` y `build` en GitHub Actions; `lint` verde. `build` itera
  sobre el contenedor oficial de termux-packages para x86_64 y aarch64
  (cross-compilación real, no QEMU local).
- Decisión del usuario: builds lentos en Actions, no en local.
- Decisiones aceptadas: store `$PREFIX/nix` (ADR-0003), conversión S1+S2
  (ADR-0007), single-user sin daemon (ADR-0004), sandbox configurable con
  prioridad al modo sin sandbox (ADR-0005).
- Sonda Android propia en Droidloom (API 37, SELinux deshabilitado):
  `unshare` user+mount OK en contexto de app targetSdk 28; exec desde app data
  OK; hardlink OK solo por SELinux deshabilitado (en dispositivo real se
  asume denegado). No sustituye a un teléfono real.
- Hardlinks: corrección del usuario; Nix funciona sin ellos
  (`auto-optimise-store = false`).

## No verificado / pendiente

- **Dispositivo Android físico** (nivel 4): todo lo de permisos reales,
  SELinux, user namespaces, espacio y comportamiento de la app Termux.
- **aarch64**: validado a nivel 2 (cross build en CI + ejecución bajo QEMU en
  Termux Runtime). Falta ejecución en un dispositivo aarch64 real.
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
