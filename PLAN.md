# PLAN.md — plan maestro

Estado: **v0 (2026-12-07)**. Se revisa al cerrar cada hito. Las fases pueden
reordenarse solo con justificación técnica registrada en `PROGRESS.md`.

Progreso al 2026-12-13 (cierre M10.1): todas las fases cerradas. Fase 1
(build nativo x86_64/aarch64 en CI, recetas `libblake3`, `libgc` y `nix`);
Fases 2/3 (store, evaluador, derivaciones, GC, perfiles, cache firmada);
Fase 4 con ambos catálogos completos (x86_64 3056, aarch64 3061; excepción
conocida: `octomap-static` convertido pero no instalable por violación de
versión upstream); Fase 5 (activación S1 y `pkg` nativo completo validados
en Termux Runtime y DroidLoom); Fase 6 (binary cache HTTP plana completa y
auditada en Pages + Releases); Fase 7 (checkpoint por huella + sync diaria
sin intervención); Fases 8/9 (bootstrap `usr-n` publicado, Release estable
`m10.1`); Fase 10 (E2E desde artefactos publicados: 28/28 Termux Runtime,
26/26 DroidLoom desde instalación oficial limpia). El plan queda cerrado;
el proyecto sigue en mantenimiento.

Decisiones 2026-12-08: store `$PREFIX/nix` (ADR-0003 aceptada), conversión
S1 base + S2 selectiva (ADR-0007), single-user sin daemon (ADR-0004), sandbox
configurable con sonda en runtime y prioridad al modo sin sandbox; el modo
proot queda **autorizado como experimental** (ADR-0005). Los builds lentos se
ejecutan en GitHub Actions, no en local (política del usuario); en local solo
pruebas rápidas. aarch64 se valida por cross-build en CI. Distribución:
CI construye y el dispositivo solo descarga (ADR-0008); bootstrap mínimo con
pasos de cambio de gestor al estilo pacman-for-termux (ADR-0009). GC del
evaluador: se mantiene Boehm GC real vía overlay `libgc` con C++.

Estado adicional: workflow `build` verde en x86_64 y aarch64; `.deb` de Nix
instalado y probado en Termux Runtime x86_64 y aarch64 (QEMU).

## Principios

- Primero se valida la hipótesis más arriesgada, con el experimento más
  pequeño posible.
- Nada se declara hecho por compilar: cada hito tiene un gate ejecutable.
- El producto nunca depende de Termux Runtime ni de una distro glibc.
- Se reutiliza el ecosistema Termux existente antes de reconstruir.

## Fases

### Fase 0 — Auditoría, investigación y arquitectura

Objetivo: entender el terreno y descartar la arquitectura incorrecta.

- Auditoría del intento anterior → `RESEARCH.md` §2.
- Repos de referencia fijados por commit → `RESEARCH.md` §1.
- Versión de Nix fijada: 2.36.0 → `RESEARCH.md` §3.
- Grafo de dependencias inicial → `RESEARCH.md` §4 / `DEPENDENCIES.md`.
- Plan adversarial → §Riesgos de este documento.

Gate: el repo documenta misión, restricciones, auditoría y plan; las
suposiciones críticas tienen experimento asignado.

### Fase 1 — Infraestructura de compilación y dependencias

Objetivo: compilar Nix para Bionic de forma reproducible.

- Overlay de paquetes sobre `termux-packages` (estructura del DNF for Termux).
- Recetas propias: `libblake3` (no existe en Termux) y lo que falte.
- Parches Nix versionados: Meson `android`→tratamiento linux; `sync_file_range`;
  los que aparezcan con causa raíz documentada.
- Toolchain: clang de Termux (no NDK obligatorio; evaluar NDK para CI).
- Matriz: aarch64 principal; x86_64 como laboratorio rápido.

Gate: `nix --version` nativo, `readelf -d` sin glibc, `DT_NEEDED` resueltas
contra `$PREFIX/lib`, sin RUNPATH al host.

### Fase 2 — Núcleo de Nix ejecutando nativo

Objetivo: evaluador, store y operaciones básicas en Bionic.

- `nix eval`, `nix-store --init`, crear/leer la DB SQLite.
- Derivación mínima construida y ejecutada.
- Señales, procesos hijos, locks, concurrencia.
- Decisión de sandbox con evidencia (`unshare` en Android real vs laboratorio).

Gate: script reproducible que evalúa, construye, ejecuta y hace GC de una
derivación trivial; sin sandbox se documenta la pérdida de aislamiento.

### Fase 3 — Store nativo para Termux

Objetivo: store/estado/perfiles compatibles con las restricciones de Android.

- Ruta lógica y física (`$PREFIX/nix/store` como candidata), estado en
  `$PREFIX/nix/var`, config en `$PREFIX/etc/nix`.
- Perfiles, generaciones, GC roots, rollback.
- Compatibilidad con sustituters y hashes al cambiar el store dir.

Gate: instalar/actualizar/desinstalar/rollback/GC de un paquete con el store
en Termux, con log de cada operación.

### Fase 4 — Primeros paquetes Termux en Nix

Objetivo: validar la conversión con paquetes pequeños y crecientes.

Secuencia: paquete propio mínimo → .deb simple → con librería dinámica → con
dependencias transitivas → con scripts → con conffiles → con rutas absolutas →
bash/coreutils/grep/sed/tar/curl/openssl/git/python.

- Comparar estrategias en `PACKAGE-CONVERSION.md`.
- Cada fallo: causa raíz + test de regresión.

Gate: instalar, ejecutar, actualizar, desinstalar y recuperar el paquete en un
entorno limpio.

### Fase 5 — Resolución de dependencias, perfiles e integración con $PREFIX

Objetivo: que Nix administre un conjunto coherente del sistema Termux.

- Depends/Pre-Depends/Provides/Conflicts/Replaces/versiones.
- Colisiones, conffiles, scripts de mantenimiento, permisos, symlinks.
- Modalidad A (coexistencia) primero; B (gestor principal) después.

Gate: perfil de sistema con utilidades esenciales funcionando sin APT
operativo en un entorno desechable.

### Fase 6 — Binary cache propia

Objetivo: cache NAR/narinfo firmada para el store de Termux.

- Generación, firma, claves fuera del repo, verificación end-to-end.
- Cadena de confianza desde el .deb de Termux hasta el artefacto Nix.

Gate: `nix copy --from` con firma válida; rechazo de artefacto corrupto o
firmado con clave desconocida.

### Fase 7 — Catálogo ampliado y sincronización incremental

Objetivo: cubrir la mayor parte del `main` de Termux.

- Índice firmado de APT, hashes, checkpoints, reanudación.
- Informe de cobertura honesto; incompatibles listados uno a uno.

Gate: catálogo publicado con informe de cobertura reproducible.

### Fase 8 — Instalador seguro en modalidad coexistente

Objetivo: instalar Nix junto a APT sin dañar el sistema.

- Detección de dispositivo, backup, desinstalación, no tocar `/system`.
- Pruebas en entorno desechable primero.

Gate: instalación y desinstalación limpias en Termux Runtime y script de
validación para dispositivo físico.

### Fase 9 — Bootstrap y gestor principal

Objetivo: arrancar Termux con Nix como gestor único.

- Resolver dependencias circulares del bootstrap.
- Generar árbol raíz relativo a `$PREFIX` + metadata de la app Termux.
- Recuperación y rollback si el bootstrap falla.

Gate: entorno desechable arranca sin APT operativo, instala/actualiza/revierte.

### Fase 10 — Validación extensa

- Matriz de pruebas de la sección 15 del encargo.
- Dispositivo Android físico (cuando haya acceso): script único de recolección.
- Seguridad, recuperación, documentación de distribución.

## Riesgos y experimentos (plan adversarial)

| # | Riesgo | Experimento mínimo | Estado |
| - | ------ | ------------------ | ------ |
| R1 | Bionic rompe Nix en más sitios | build+run x86_64 en Termux Runtime | cerrado (build+run repetidos en CI y dispositivo emulado) |
| R2 | Sin user namespaces no hay sandbox | `unshare(CLONE_NEWUSER)` en dispositivo | pendiente |
| R3 | Cambiar store dir invalida caches | narinfo/hash con store dir distinto | pendiente |
| R4 | .deb depende de `$PREFIX` mutable | analizar DT_NEEDED/RPATH de un .deb real | pendiente |
| R5 | Bootstrap circular (Nix necesita shell/bash del sistema) | inventario de dependencias del primer arranque | pendiente |
| R6 | SQLite/locks/fsync en Android | test concurrente + corte simulado | pendiente |
| R7 | Builders sin usuarios `nixbld` | `build-users-group=` vacío + derivación trivial | pendiente |
| R8 | Termux Runtime produce falsos positivos | repetir hitos clave en dispositivo o emulador Android | pendiente |
| R9 | `$PREFIX` administrado por dos gestores | diseño de convivencia y backups | pendiente |
| R10 | Espacio y límites de Android (app data) | medir store mínimo y bootstrap | pendiente |
