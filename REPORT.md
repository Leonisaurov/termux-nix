# REPORT.md — estado consolidado

Fecha: 2026-12-19 (actualización M20/M21, sesión 10; el cuerpo histórico
M11 siguiente se conserva como referencia).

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

## Actualización M20/M21 (2026-12-19, sesión 10)

Estado: **M20 estable** (`v0.2.2-m20`, `releases/latest`; `v0.2.1-m19` y su
pin intactos) y **M21 multirrepo integrado en `main`** (HEAD `01261a5`).
Sin tocar la identidad v1 de `termux-main` (`recipe_version=1`), sus
store paths, locks, firmas ni releases NAR.

Verificado con evidencia reproducible:

- **Por fuente en AVD x86_64 4 KiB** (`mode=repofull`, un solo AVD):
  run 50529727050 **success, `FAILS=0`** en `termux-x11#xeyes`,
  `termux-root#btop` y `termux-glibc#glibc`: `pkg repo enable`,
  `pkg update` con sync del catálogo firmado por fuente, `pkg info` e
  `install` por selector contra la binary cache firmada por fuente
  (`extra-substituters` solo en esa descarga; `nix.conf` de main intacto
  y `require-sigs` sin relajar). Artefacto
  `android-emulator-50529727050-repofull` (`repofull.log`).
- **Publicación por fuente**: Release `repo-pilots` (catálogos firmados
  `.tsv[.sig]`, `narinfo-index-*.tar.gz`, `repo-cache-*.tar.gz` por
  fuente/arch) sin pisar `catalog-cache`/`nar-<arch>-*` de main; Pages
  sirve `cache/repos/<id>/<arch>/` con `nix-cache-info`, narinfos y NARs
  (HTTP 200 verificado). Fixes cerrados: gestor del checkout en AVD
  (bootstrap m13 sin `pkg repo`, `f36217b`) y binary cache completa en
  Pages + substituter por fuente en el cliente (`c5b0781`).
- **CI ligera reciente**: `lint` success sobre `8b99e5c` (50529724657),
  `7ec3945` (50528848097) y `b75cf89` (50527871812); `pages` success
  50526992519. Tests ligeros locales en verde (127 en el lote afectado
  por el fix de caché por fuente).

Bloqueos y límites explícitos (no declarados como cerrados):

- **TUR**: bloqueado por deriva upstream de `agg` (índice SHA256
  `887fc5b1…` ≠ `.deb` real `5143c9aa…`); fallo cerrado correcto en
  `prefetch-debs`. Páginas TUR: 404 hasta que el piloto publique.
- **Teléfono físico aarch64 (B6)**: desconectado a propósito por el
  usuario; la validación por fuente en dispositivo real queda pendiente
  de reconexión. Lo validado arriba es AVD x86_64 4 KiB, no teléfono.
- **16 KiB (B22)**: emulación x86_64 16 KiB defectuosa en kernel
  (BUG/WARNING upstream); no bloquea el estable 4 KiB. APK oficial
  v0.118.3 y aarch64 real 16 KiB pendientes upstream.
- **Infraestructura (B13/B14)**: límites de API de GitHub y hosting NAR
  en Releases/Pages siguen abiertos; retención auditada en dry-run, sin
  borrado de NAR.
- **`publish` de `main`**: sensible a deriva APT (`fcgiwrap`); mecanismo
  anti-deriva existente (`base_flake_url`/reconstrucción), sin regresión
  atribuida a M21.

Detalle operativo y diario completo: `docs/CONTINUATION-M20-M21.md`
(sesiones 4-10), `HANDOFF.md` y `BLOCKERS.md`.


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
