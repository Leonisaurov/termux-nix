# REPORT.md — estado consolidado

Fecha: 2026-12-10 (sesión M9e).

## Resumen

El proyecto ya produce un producto distribuible en construcción: Nix 2.36.0
nativo de Bionic, un catálogo completo de paquetes Termux convertidos,
una binary cache HTTP consumible con firmas de producción y un bootstrap
independiente `usr-n` que reemplaza APT/DPKG. Lo que queda es terminar la
publicación incremental de la cache por arquitectura y validar el bootstrap
completo de punta a punta desde los artefactos publicados.

## Verificado

Nivel 2 (Termux Runtime x86_64/aarch64) y nivel 3 en DroidLoom x86_64 donde se
indica:

- Build completo de Nix 2.36.0 con clang/libc++ de Termux; evaluador, store
  SQLite, derivaciones, perfiles, generaciones, rollback, GC, export/import
  NAR, binary cache firmada y sustitución.
- Rechazo de artefacto corrupto o clave desconocida; recuperación tras build
  interrumpido.
- Recetas `libblake3`, `libgc` (C++ habilitado) y `nix` validadas con el motor
  real de termux-packages; CI `build` verde x86_64 y aarch64. `.deb` publicados
  en el Release `nix-debs`.
- Catálogo `main` x86_64 completo convertido (3056 paquetes) con checkpoint por
  huella (versión, SHA256 de origen, revisión del conversor, dependencias
  transitivas). aarch64 en conversión por lotes.
- Binary cache HTTP plana: narinfos firmados con la clave de producción
  servidos por GitHub Pages y NAR individuales como assets de Releases. Nix
  consulta el narinfo por HTTPS y descarga solo el NAR necesario (verificado
  en CI con un store limpio y `require-sigs true`).
- Activación por generaciones en `$PREFIX` con conffiles de 3 vías, journal y
  rollback; `pkg` nativo (update, upgrade, install, remove, reinstall,
  rollback, search, info, files, clean) sobre el perfil del sistema.
- Bootstrap `usr-n`: preparación con sha256, swap atómico con
  `renameat2(RENAME_EXCHANGE)` (syscall directa; fallback con doble `mv`),
  verificación y rollback; ciclo validado en Termux Runtime con APT fuera.

## No verificado / pendiente

- Bootstrap completo generado en CI e instalado de punta a punta desde su
  Release (en curso).
- Publicación de todos los tars del catálogo en la cache plana (límite de la
  API de GitHub; ver `BLOCKERS.md` B13/B14).
- Catálogo aarch64 completo.
- DroidLoom para el bootstrap final; teléfono físico y aarch64 en dispositivo
  fuera de alcance por decisión del usuario (2026-12-08).
- Alternativas (`update-alternatives`) y casos límite de conffiles.

## Decisiones clave

- Nix 2.36.0 (ADR-0002), Meson.
- Store `$PREFIX/nix/store` (ADR-0003, aceptada).
- Single-user sin daemon (ADR-0004).
- Sandbox desactivado por defecto; proot experimental (ADR-0005).
- Conversión de paquetes S1 + S2 selectiva (ADR-0007).
- CI construye, el dispositivo descarga (ADR-0008).
- Bootstrap con pasos de cambio de gestor (ADR-0009).

## Riesgos principales

1. Comportamiento en Android real (permisos, SELinux, userns, `/data/data`
   symlink, límites de tamaño de path/shebang).
2. Límite de la API de GitHub y hosting de NAR individuales (infraestructura,
   no diseño).
3. Semántica de conffiles/scripts al administrar `$PREFIX` con Nix.
