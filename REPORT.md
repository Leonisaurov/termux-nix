# REPORT.md — estado consolidado

Fecha: 2026-12-14 (M11: teléfono físico aarch64, en curso de validación).

## Resumen

El proyecto es un producto distribuible y validado: Nix 2.36.0 nativo de
Bionic, catálogo completo de paquetes Termux convertido en ambas
arquitecturas, binary cache HTTP plana completa y auditada con firmas de
producción, y bootstrap independiente `usr-n` publicado en Releases que
reemplaza APT/DPKG. El E2E desde el artefacto publicado pasa entero en
Termux Runtime (28/28) y en DroidLoom x86_64 (Android real emulado).

M11 añade el primer fallo reproducible **en teléfono físico**: `Bad system
call` (SIGSYS) al añadir contenido al store. Causa raíz medida con `strace`
en el dispositivo: el seccomp de app de Android **mata** el proceso en
`openat2`/`fchmodat2` en vez de devolver ENOSYS, y Nix 2.36 solo degradaba
con ENOSYS. Corregido con el parche 0007 (`__ANDROID__`: fallbacks
iterativos + ENOSYS en los wrappers del builder) y `nix` revisión 2.

Estado de M11: **validado en el teléfono** con el bootstrap `m11.2`
(sha256 `7a7f5bce…`, Release). Matriz final en el dispositivo, prefijo
recién instalado: `pkg update` con firma, `hello`, `git`, remove y
reinstalación, GC real y recuperación del lock tras SIGKILL →
**FAILS=0**. Antes, con `m11.1`: `ripgrep`, `python`, `curl`, `openssl`,
`7zip`, `pkg upgrade` (no-op), `pkg rollback`. El prefijo pacman original
se retiró (el usuario autorizó borrarlo). Detalle: `PROGRESS.md` (M11),
`docs/ANDROID-CONSTRAINTS.md` (mediciones) y `HANDOFF.md`.

Deuda abierta tras M11: autoactualización de `termux-nix` por catálogo
(B18), sincronización del catálogo x86_64 (B16) y latencia de ~500-600 s
por transacción en el teléfono (deuda de rendimiento, no funcional).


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
- Catálogos `main` completos convertidos (x86_64 3056, aarch64 3061) con
  checkpoint por huella (versión, SHA256 de origen, revisión del conversor,
  dependencias transitivas en orden topológico). Sincronización periódica
  diaria demostrada: sin cambios de índice, `pendientes=0` y no se construye
  ni publica nada.
- Binary cache HTTP plana: narinfos firmados con la clave de producción
  servidos por GitHub Pages y NAR individuales como assets de Releases. Nix
  consulta el narinfo por HTTPS y descarga solo el NAR necesario (verificado
  en CI con un store limpio y `require-sigs true`).
- Activación por generaciones en `$PREFIX` con conffiles de 3 vías, journal y
  rollback; `pkg` nativo (update, upgrade, install, remove, reinstall,
  rollback, search, info, files, clean) sobre el perfil del sistema.
- Paquetes propios `nix`/`libblake3`/`termux-nix` en el catálogo
  publicado (Pages sirve `termux-nix 172.<hash>`; upgrade entre
  versiones demostrado en `dev/upgrade-demo.sh`).
- Bootstrap `usr-n`: preparación con sha256, swap atómico con
  `renameat2(RENAME_EXCHANGE)` (syscall directa; fallback con doble `mv`),
  verificación y rollback; ciclo validado en Termux Runtime con APT fuera.

## No verificado / pendiente

- E2E completo desde el artefacto publicado en ambas plataformas:
  Termux Runtime 28/28 PASS y DroidLoom x86_64 21/21 PASS en fase 2 (más
  prepare/swap/sha256 en fase 1), incluido el rollback final al prefijo APT.
- Cierre M10.1 (2026-12-13): E2E repetido en DroidLoom desde una
  instalación oficial de Termux completamente limpia (APT/DPKG
  verificados antes y después): **26 PASS / 0 FAIL**. La Release `m10.1`
  se verificó byte a byte contra el artefacto probado en ese E2E
  (sha256 525ef9c1… y firma del manifiesto).
- Una corrida de sincronización sin cambios no reconstruye ni publica nada
  (demostrado en CI); una actualización real del índice sí se procesa.
- Teléfono físico y aarch64 en dispositivo: fuera de alcance por decisión
  del usuario (2026-12-08); ver `docs/DROIDLOOM-DIFFERENCES.md`.
- El propio Nix, `libblake3` y las herramientas `termux-nix` ya están en
  el catálogo como paquetes propios actualizables (upgrade entre
  versiones demostrado con rollback; ver PROGRESS M10).
- `update-alternatives` tiene shim declarativo con rollback del registro
  y los conffiles obsoletos están resueltos; limitaciones v1 en BLOCKERS B5
  (los scripts de mantenimiento no corren en staging: sus efectos se
  registran y revierten por snapshot, no se contienen en vivo).
- `octomap-static`: convertido pero no instalable por violación de
  versión de su dependencia en el índice upstream (rechazo explícito
  al instalar; no es un defecto del conversor, que ahora la registra).
- Cadena de confianza reforzada: índice APT verificado contra InRelease
  firmado, metadatos del catálogo y manifests firmados y verificados en
  cliente, `.deb` del overlay con SHA256SUMS firmado.
- M10.1: la firma del catálogo y del manifiesto del bootstrap son
  obligatorias sin excepción (ni 404); auto-actualización real entre
  dos builds de CI demostrada (25/25 en Termux Runtime); transacciones
  con snapshot/rollback de efectos de scripts y de update-alternatives;
  Release estable `m10.1` publicada. En DroidLoom el E2E final da
  24 PASS / 1 FAIL (el prefijo restaurado ya venía sin apt-get/dpkg de
  la preparación; swap/rollback del bootstrap pasan).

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
