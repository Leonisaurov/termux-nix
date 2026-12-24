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

## Actualización M20/M21 (2026-12-20, sesiones 10-14)

Estado: **M20 estable** (`v0.2.2-m20`, `releases/latest`; `v0.2.1-m19` y su
pin intactos) y **M21 multirrepo integrado en `main`** (HEAD `81f2bba`).
Sin tocar la identidad v1 de `termux-main` (`recipe_version=1`), sus
store paths, locks, firmas ni releases NAR.

**Implementado y publicado** (evidencia en Release `repo-pilots` y Pages):

- **Flakes nativos por fuente** (x11, root, glibc, tur x86_64) publicados
  junto al catálogo firmado, con lock determinista y `extDeps` global
  recursivo (`bdcd5f0`) para que el flake de una fuente resuelva deps de
  `termux-main` (`toFile` exige los `.drv` referenciados ya existentes).
  Tarball reproducible firmado (`GzipFile(mtime=0)`).
- **Caché por fuente firmada** (`fa49779`): el export firma `repo-cache`
  con `CACHE_SECRET_KEY` (`nix store sign --store file://repo-cache --all`)
  y verifica fail-closed con `keys/cache-public.key`; publish aborta si
  algún narinfo carece de `Sig: termux-catalog:`. El asset `repo-cache` se
  mantiene completo (Pages se construye desde cero); el ahorro incremental
  lo da `build-catalog --remote-inventory*`.
- **TUR parcial**: exclusión declarativa `known_bad` de `agg` ligada al
  índice vigente; el resto del reparto se publica y sirve en Pages.
- **Gestor M21 en canal de main x86_64**: Pages sirve
  `termux-nix 567.535ec677890a`, snapshot
  `018415f7e50b11a1ee44bffc41e8c500235b56757e0338bef8ee84dd0c4bc73a`
  (publish 50590224175 success con validate/publish/pages/verify).
  Fix `535ec67`: `_SRC_LOADED` array asociativo (evitaba `termux: unbound
  variable` en `pkg upgrade` por fuente bajo `set -u`).

**Validado funcionalmente en AVD x86_64 API33 4 KiB**:

- **Migración distribuida M20→M21**: run 50590764894 **success,
  `FAILS=0`**, 58 PASS (artefacto
  `android-emulator-50590764894-m21migration`): desde `v0.2.2-m20` real
  (sin copiar el checkout) `pkg update` firmado, upgrade del gestor desde
  el catálogo, `pkg repo`, sync firmado de catálogo+flake+inventario,
  `pkg install`/`nix search`/`nix build` nativo de `termux-x11#xeyes` y
  `termux-root#btop` (funcional `--help`; btop exige root por diseño),
  `termux-glibc#glibc` con `gencat` ejecutando enlazado glibc y coexistencia
  con `hello` Bionic sin `LD_LIBRARY_PATH`, upgrade conservando origen,
  remove por selector, rollback y avance de generación.
- **Por fuente en AVD** (`mode=repofull`, run 50529727050): `FAILS=0` en
  x11/root/glibc con enable + sync firmado + info + install por selector.
- **Cobertura incremental root x86_64 cerrada**: 96/96 paquetes, inventario
  104 paths sin duplicados de main, pendientes 0, 35 NAR en shard 6; cierre
  validado en Pages (96 filas, 260 paths, 150 de main, 0 faltantes). Run 10
  sin cambios: `pendientes=0`, build 212 ms sin construir, 0 NAR publicados,
  assets sin cambios (solo `checkpoint-state`/`metrics`); fix `81f2bba`
  (`seed --upstream-inventory`) evita re-pendientes de deps de main.
- **glibc x86_64 cerrado**: closure 407, 7 aislados por `broken`
  (`libpulse-glibc` y estáticos); lotes 5, 15, 25 (23 fallidos por Pages
  desactualizado, reintentados 25/25), 50, 100 y 183 → **407/407 paths**,
  catálogo **407 filas, pendientes 0**, shards 1-7, export final
  `ecaa75c6…dc18`; run 18 `50608132030` y Pages `50609630276` success.
  Regla operativa: desplegar Pages tras cada piloto antes del lote
  siguiente. Plan sin `partial` falla cerrado como se esperaba.
- **TUR x86_64**: plan 504 paquetes (upstream 662, convertidos 537,
  main_deps 253, excluidos 158) falló cerrado en el manifiesto por 30
  colisiones de nombres TUR/main (110 totales). Fix `509045c`: main viaja
  como `termux-main/<nombre>` con `depends` reescrito vía
  `depends_qualified`; identidades de store path sin cambios; tests 61 OK;
  manifiesto local 879 claves y 0 deps ausentes. Run 20 `50610596671`
  despachado (lote 50, `partial=true`); run 20 falló cerrado en prefetch
  por 404 upstream de `ca-certificates`/`ca-certificates-java` (assets
  ausentes en el Release `0.1` de TUR), aislados en `known_bad` (plan TUR
  488, excluidos 174). Run 21 success: 50/50, 0 fallidos, 65 NAR nuevos
  (shard 1), inventario 67 paths, catálogo 52 filas/pendientes 436,
  export `178eb14f…`, Pages `50614355219`; 15 deps de main construidas
  por deriva del índice. Run 22 falló en prefetch por hash mismatch
  upstream de `glib-cross` (aislado en `known_bad`, plan 487). Run 23
  success: lote 100/100, 0 fallidos, 307 paths nuevos (101 propios; 206
  deps main filtradas), shard 2 con 101 NAR, inventario 168 paths,
  catálogo 152 filas/pendientes 335, export `972a8000…`, flake
  `b8c59d55…`, Pages `50616387889` success (narinfos 200 vía shard 2).
  Run 24 success: lote 100/100, 0 fallidos, 205 paths nuevos (103
  propios; 102 deps main filtradas), shard 3 con 103 NAR, inventario 271
  paths, catálogo 252 filas/pendientes 235, export `07a1a3fd…`, flake
  `b0a4a3e1…`, Pages `50618423596` success (narinfos 200 vía shard 3).
  Run 25 success: lote 100/100, 0 fallidos, 294 paths nuevos (110
  propios; 184 deps main filtradas), shard 4 con 110 NAR, inventario 381
  paths, catálogo 352 filas/pendientes 135, export `6c0416f4…`, flake
  `2d52f2cd…`, Pages `50620259965` success (narinfos 200 vía shard 4).
  Run 26 success: lote 100/100, 0 fallidos, 333 paths nuevos (108
  propios; 225 deps main filtradas), shard 5 con 108 NAR, inventario 489
  paths, catálogo 452 filas/pendientes 35, export `f4ac19c2…`, flake
  `dd9dcd20…`, Pages `50623242539` success (narinfos 200 vía shard 5).
  Run 27 success: lote 35/35, 0 fallidos, 185 paths nuevos (39 propios;
  146 deps main filtradas), shard 6 con 39 NAR, inventario 528 paths,
  **TUR x86_64 cerrado con 487 filas/pendientes 0**, export `bd232494…`,
  flake `c66f2c27…`, Pages `50625362293` success (narinfos 200 vía shard
  6). Run 28 no fue idempotente por deriva de main (`38d2f580…`→
  `e050f2d9…`): 39 paquetes TUR reconstruidos (63 propios), shard 7,
  inventario 591 paths, catálogo 487/pendientes 0, export `03d72e09…`,
  Pages `50626424197`; verificación completa 487/487 narinfos y NAR OK.
  Run 29 success (~1.5 min) con índices estables: pendientes 0, nada
  reconstruido, sin NAR nuevos, catálogo idéntico `03d72e09…` e
  idempotencia verificada.
- **x11 x86_64**: plan local cierre 1198, main_deps 572, excluidos 2
  (`cinnamon-settings-daemon-static`, `ghostty-static`); run 1 success
  (~7 min): 50/50, 0 fallidos, 251 paths nuevos (90 propios), shard 1 x11
  con 90 NAR, inventario 92 paths, catálogo 52 filas/pendientes 1146,
  export `d5451d5f…`, flake `e9d2404f…`; Pages reintentado y success
  (`50627796810`). Run 2 success: 100/100, 0 fallidos, 262 paths nuevos
  (102 propios), shard 2 con 102 NAR, inventario 194 paths, catálogo 152
  filas/pendientes 1046, export `b042a4ee…`, flake `de05796d…`, Pages
  `50628627964` success. Run 3 success: 100/100, 328 paths nuevos (120
  propios), shard 3 con 120 NAR, inventario 314 paths, catálogo 252
  filas/pendientes 946, export `fe78a2ab…`, flake `8c8b275d…`. Run 4
  success (~17 min): main derivó (`4193655b…`), 100/100, 363 paths
  nuevos (124 propios), shard 4 con 124 NAR, inventario 438 paths,
  catálogo 352 filas/pendientes 846, export `a45e6ab8…`, flake
  `f14f23e2…`, Pages `50632020507` success. Run 5 success: 100/100, 348
  paths nuevos (111 propios), shard 5 con 111 NAR, inventario 549 paths,
  catálogo 452 filas/pendientes 746, export `0595f26b…`, flake
  `9a99806d…`, Pages `50633132596` success. Run 6 success (~11 min):
  100/100, 381 paths nuevos (121 propios), shard 6 con 121 NAR,
  inventario 670 paths, catálogo 552 filas/pendientes 646, export
  `632c3399…`, flake `3331ed5c…`, Pages `50634579082` success. Run 7
  success (~11 min): 100/100, 349 paths nuevos (104 propios), shard 7
  con 104 NAR, inventario 774 paths, catálogo 652 filas/pendientes 546,
  export `7d2f6669…`, flake `661c3b05…`, Pages `50635978134` success.
  Run 8 success (~14 min): 100/100, 417 paths nuevos (111 propios),
  shard 8 con 111 NAR, inventario 885 paths, catálogo 752
  filas/pendientes 446, export `89fa9386…`, flake `99ff07c9…`, Pages
  `50638434065` success. Run 9 success (~6 min): 100/100, 302 paths
  nuevos (103 propios), shard 9 con 103 NAR, inventario 988 paths,
  catálogo 852 filas/pendientes 346, export `cccb7baf…`, flake
  `8a0ebf58…`, Pages `50639283172` success. Run 10 success (~11.5 min):
  100/100, 389 paths nuevos (103 propios), shard 10 con 103 NAR,
  inventario 1091 paths, catálogo 952 filas/pendientes 246, export
  `1a6fac28…`, flake `12202f70…`, Pages `50640715939` success. Run 11
  success (~13 min): 100/100, 426 paths nuevos (112 propios), shard 11
  con 112 NAR, inventario 1203 paths, catálogo 1052 filas/pendientes
  146, export `ac703893…`, flake `2afa4228…`, Pages `50642407790`
  success. Run 12 falló el lote 0/100 por rate-limit/infra de GitHub
  Pages (HTTP 429/503 en narinfos; fallo transitorio, sin cambios en
  catálogo/NAR); run 13 success: 46/46 construidos, shard 12 con 75 NAR,
  catálogo 1124 filas/pendientes 74, inventario 1278 paths, export
  `db49374e…`, flake `7324a6aa…`, Pages `50644915046` success; run 14
  con `retry_failed=true` lanzado para los 74 fallidos. Run 14 success
  (~18 min): 74/74, 0 fallidos, 446 paths nuevos (82 propios), shard 13
  con 82 NAR, inventario 1360 paths, catálogo **1198 filas/pendientes
  0**, export `6bfa086d…`, flake `24647f9e…`, Pages `50647075333`
  success. **x11 x86_64 cerrado**; run 15 de idempotencia success
  (~1.5 min): pendientes 0, sin reconstrucción/NAR nuevos, catálogo y
  flake idénticos; verificación completa 1360/1360 narinfos+NAR OK
  (1198 filas del catálogo, firma ed25519 verificada).
- **root aarch64**: plan local cierre 96, main_deps 83, excluidos 3;
  run 1 `50647996479` failure en build (publish skipped): 50/50
  construidos, 0 fallidos, export 50 filas, pendientes 46, pero el guard
  rechazó `quedan 12 narinfos nuevos sin firma termux-catalog`. Las 12
  eran deps de main construidas localmente en el runner que `nix copy`
  recursivo (sin inventario remoto) copió a la caché sin firmar. Fix en
  `scripts/build-catalog.sh`: sin inventario remoto se firma y verifica
  el cierre completo (`requisites.txt`), no solo los outputs del lote;
  test estático añadido. Falta `inventory-aarch64.json` firmado de main
  en `catalog-cache` (75 tars aarch64 ya procesados): sin él, el primer
  publish de root aarch64 publicará 147 paths firmados (deps main
  incluidas) y se autorepara cuando exista inventario; no bloquea.
- Catálogo `termux-main` (3067 paquetes) y su flake siguen intactos en Pages;
  los pilotos no pisan `catalog-cache`/`nar-<arch>-*`.

Bloqueos y límites explícitos (no declarados como cerrados):

- **Cobertura completa y pilotos aarch64**: los gates publicados son
  pilotos (`mode=gate`, `partial` en TUR). Planes `mode=full` x86_64
  medidos (sin build) con cobertura exacta: x11 1200 upstream/1198
  convertidos/1198 en plan (2 incompatibles), root 99/96/96 (3), glibc
  414/408/407 (7), TUR 661/537/504 (157 incompatibles, `agg` aislado);
  pendientes=0 en todas. Falta ejecutar `mode=full` por lotes (build +
  publicación incremental), medir e2e y publicar aarch64. Es lo que resta
  para declarar M21 completo.
- **TUR**: `agg 1.3.0` sigue bloqueado por deriva upstream (índice SHA256
  `887fc5b1…` ≠ `.deb` real `5143c9aa…`), aislado por `known_bad`; no se
  publica hasta que upstream corrija y no se editan hashes.
- **Teléfono físico aarch64 (B6)**: desconectado a propósito por el
  usuario; la validación en dispositivo real queda pendiente de
  reconexión. Lo validado es AVD x86_64 4 KiB, no teléfono.
- **16 KiB (B22)**: emulación x86_64 16 KiB defectuosa en kernel
  (BUG/WARNING upstream); no bloquea el estable 4 KiB. APK oficial
  v0.118.3 y aarch64 real 16 KiB pendientes upstream.
- **Infraestructura (B13/B14)**: límites de API de GitHub y hosting NAR
  en Releases/Pages siguen abiertos; retención auditada en dry-run, sin
  borrado de NAR.
- **`publish` de `main`**: sensible a deriva APT (`fcgiwrap`); mecanismo
  anti-deriva existente (`base_flake_url`/reconstrucción), sin regresión
  atribuida a M21.

**Release M21**: no promovida. La estable sigue `v0.2.2-m20`; M21 se
publica solo con todos los gates (cobertura, aarch64 y teléfono B6 o
validación aarch64 equivalente).

Detalle operativo y diario completo: `docs/CONTINUATION-M20-M21.md`
(sesiones 4-13), `HANDOFF.md` y `BLOCKERS.md`.


### M21 incremental (sesión 14)

- Checkpoints persistentes por fuente+arch, lotes configurables con
  presupuesto de tiempo/bytes, publicación por shards de NAR y validación
  fail-closed de Pages con fallback a la caché de main (`0bc9411` ..
  `52a5876`).
- Root x86_64 real acumulado: 64/96 paquetes publicados y validados en
  Pages (catálogo 64 filas, inventario 69 paths sin duplicados de main,
  cierre de 193 paths sin faltantes, NAR en shards 1-5); pendientes 32.
  Run `50602847994` (20 paquetes, 53.7 s de build) reutilizó 38 deps de
  main sin re-subirlas (fix `52a5876`). Runs previos: `50599034122`,
  `50599560914`, `50600479386`, `50600958644`, `50602254096` (fallos de
  publicación por metadatos vacíos corregidos en `dd98b07`/`092f656`).
- Siguiente: cerrar root (32 restantes), glibc/TUR/x11 x86_64 y aarch64;
  diario en `docs/CONTINUATION-M20-M21.md` sesiones 13-14.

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

### M21 incremental (sesión 15, corte 2026-12-20)

- **Aarch64 por fuente**: root 96/96 cerrado (260 paths), glibc
  408/408 cerrado (459 paths), TUR 377/379 publicado con inventario
  422 paths (`zlib`/`zlib-static` aislados por 404 real upstream; no se
  tocaron hashes; intento de `known_bad` revertido en `9d3e718` porque
  recortaba dependientes ya construidos). x11 aarch64 en curso: plan
  1204 (main_deps 573, excluidos 2), r1 25/25 (58 paths, shard 1),
  r2 50/50 (59 paths, shard 2, inventario 117); Pages r2 en cola al
  corte.
- **Inventario main aarch64 recuperado y publicado**:
  `inventory-aarch64.json` firmado en `catalog-cache` (5345 paths,
  `index_sha256 89ddf084…32a3`), run `50675603026` success, Pages
  `50676297752` success, verificado HTTP 200.
- **Optimizaciones**: zstd nivel 3 + compresión paralela, multi-inventario
  fail-closed (fuente + main firmado), aislamiento de fallos de prefetch
  y medición CPU `/usr/bin/time -v` (`4dfda27`, `e6cc79e`). Benchmark
  TUR aarch64 r12 `50676935825`: 15 paquetes/15 paths, wall 9.5 s,
  109% CPU, RSS 305 MB, caché zstd 190 MB, 4 paths deduplicados, 0
  descartes de main, shard 12, inventario 405 paths con 0 solapamiento
  con main.
- **Pendiente**: cerrar x11 aarch64 (1204), verificar instalación desde
  caché firmada en Android si hay dispositivo, release M21 solo con
  todos los gates y teléfono B6 o validación aarch64 equivalente.

### M21 incremental (sesión 16, corte 2026-12-20)

- **x11 aarch64**: r3-r9 publicados (lotes de 100, 0 fallidos):
  inventario 914 paths, hechos 775/1204, shards 1-9. Pages de r3-r8
  success y verificados (narinfo 200/NAR 206). El run de Pages de r9
  (`50689006512`) falló por **rate limit de API de GitHub (B13)**
  (`API rate limit exceeded for installation`), sin publicar el
  catálogo; los reintentos seguían limitados.
- **Mitigación B13**: `validate-pages-cache.py` lista assets por tag en
  una sola llamada (`4c388bf`); `build-pages-tree.sh` descarga assets
  de cada Release con una llamada `gh api` + URLs directas (`59fcda0`,
  `c6d6174`) y falla cerrado ante HTTP 403/5xx distinguiendo 404 (el
  `gh release download` reportaba "release not found" también con rate
  limit). Tests `test_site`+`test_pages_cache` 28 OK.
- **Siguiente**: aguardar renovación del cupo, despachar Pages,
  verificar shard 9 y reanudar r10..r14 hasta 1204/1204.

### M21 incremental (sesión 17, cierre 2026-12-20)

- **x11 aarch64 CERRADO 1204/1204**: r10-r14 completaron el cierre
  (inventario 1372 paths, 14 shards) y r15 vacío confirmó idempotencia
  (`pendientes=0`, sin narinfos nuevos). Firmas ed25519 de catálogo,
  checkpoint, checkpoint-state, flake e inventario verificadas; 1204
  filas del catálogo todas presentes en el inventario (1372 paths,
  `index_sha256 4b214732…b413`); catálogo e inventario servidos por
  Pages idénticos a la Release; muestras narinfo 200/NAR 206 en shards
  1-14; Pages `50694435466` success con validación closure 1902 paths.
- **Mitigación B13 (rate limit API) publicada**: `4c388bf`, `59fcda0`,
  `c6d6174` (1 llamada API por Release en Pages, descarga directa por
  URL, fail-closed ante 403/5xx distinguiendo 404) y `8d7a248`
  (descargas de estado previo del piloto por URL directa).
- **Estado**: M21 cerrado en los 4 orígenes x86_64 y aarch64; estable
  sigue `v0.2.2-m20`. Pendiente: validación de instalación desde caché
  firmada en Android (teléfono B6 desconectado) o validación aarch64
  equivalente.

### M21 incremental (sesión 18, corte 2026-12-20): resolución cruzada de fuentes

- **Diseño implementado**: el plan de `scripts/repo-pilot.py` recorre el
  cierre de fuentes permitidas (`allowed_dependencies`), valida ABI,
  snapshot y dependencias, separa `main_deps` directas y `repo_deps`
  transitivas no-main, expone `cross_sources` y aplica claves
  cualificadas `repo/name` solo ante colisión de nombre (preservando
  identidades compartidas y el cierre inverso por fuente). Workflow
  descarga/verifica/construye el cierre de fuentes y consume
  inventarios cruzados firmados (fail-closed; 404 = aún sin publicar).
  Cliente `termux-nix` añade substituters del cierre y un CLI
  `scripts/repo-source-closure.py` calcula el cierre.
- **Evidencia offline con resolvedor real**: TUR estable gana 160 filas
  resolubles x86_64 (487→647) y 278 aarch64 (377→655) con 0 publicadas
  perdidas; x11 289/294 y on-device 1/1 aristas hacia TUR. zlib TUR
  aarch64 (1.3.1-1) sigue aislado por 404 upstream; 93/94 usuarios de
  zlib en TUR usan `termux-main/zlib` y se conservan. Cinco gates TUR
  nuevos validados offline en ambas arquituras.
- **Tests**: 118 tests focales OK; cliente 14 OK; paridad de cierre
  cliente↔repos.json; YAML y sintaxis OK.
- **Estado**: cambios listos para commit; sin validación aarch64/Android
  nueva (B6 desconectado); estable `v0.2.2-m20` intacto.

### M21 (sesión 19, corte 2026-12-21): Pacman selectivo y fix de publicación Pages

- **Resolución cruzada (`07958ef`)**: 10 dry-runs CI de gates TUR en
  ambas arquituras `success`; primer gate publicado `tur-continuous`
  x86_64 (run `50702239627`, 1 paquete, 1 path, shard 1, 14 assets en
  `repo-pilots`).
- **APT vs Pacman x86_64**: 5 fuentes Pacman firmadas verificadas;
  5188 nombres comunes, 132 solo-APT, 1 solo-Pacman (`wireshark-qt`),
  118 movidos de componente; brechas de versión reales (TUR 39 Pacman
  más viejo, 2 más nuevo). No se sustituye APT en masa.
- **Importación selectiva Pacman**: `pacman-import` implementado y
  probado; real `import-missing-x86_64.json` selecciona solo
  `termux-pacman-x11/wireshark-qt` con 26 deps reutilizadas de APT y 0
  extras Pacman.
- **Pages**: lista fija de fuentes corregida a derivación desde catálogos
  firmados; pendiente desplegar y verificar continuous (narinfo 200/NAR
  206). 67 tests locales OK.
- **Estado**: estable sigue `v0.2.2-m20`; sin validación aarch64/Android
  nueva (teléfono B6 desconectado).

### M21 (sesión 20, corte 2026-12-21): gates TUR extra y Pages con deps cruzadas

- **10 gates TUR extra publicados/verificados** (x86_64+aarch64):
  continuous, multilib, nightly, on-device y hacking; catálogos e
  inventarios firmados servidos por Pages con todos los narinfo 200 y NAR
  206 comprobados. Evidencia de runs en
  `docs/CONTINUATION-M20-M21.md` sesión 20.
- **Pages** corregido con `3c770ff` (fuentes derivadas de catálogos
  firmados) y `2492737` (fallback fail-closed a cachés de fuentes ya
  montadas para deps cruzadas; fallo de validación ahora visible).
- **TUR estable**: dry-runs de plan con cierre cruzado x86_64 (643,
  0 perdidas, 156 nuevas) y aarch64 (649, 0 perdidas, 274 nuevas);
  pendientes grandes requieren lotes acotados.
- **Estado**: estable `v0.2.2-m20`; sin validación Android real nueva
  (B6 desconectado).

### M21 (sesión 21): incidente de Pages por run fantasma y guardas

- **Incidente**: el run fantasma Pages `50707815562` (commit viejo
  `3c770ff`) despertó a las 02:14 y desplegó un árbol donde la validación
  omitía `termux-tur-hacking` y `termux-tur-on-device` (aún sin fallback
  cruzado), pisando el despliegue bueno de `50711669162`.
- **Recuperación**: Pages `50714326838` (`f717c31`) success; catálogos
  firmados, inventarios y NAR de todas las fuentes verificados 200/206 en
  ambas arquitecturas.
- **Guardas (`4d5db4c`)**: un catálogo firmado inválido aborta el árbol de
  Pages en vez de omitirse; un run cuyo generador difiere de `origin/main`
  no despliega. `tests.test_site` 16 OK.
- **AVD repofull cross-source VALIDADO**: run `50714719231` success
  (8m4s); 5 flujos `FAILS=0` (`xeyes`, `btop`, `glibc`,
  `on-device#nqp`, `hacking#aircrack-ng`) con deps cruzadas resueltas
  desde Pages y sin fallos de kernel/logcat.
- **Verificación M21 reproducible**: `scripts/m21-verify-pages.py` +
  `docs/evidence/m21-sources-2026-12-21.json`: 10/10 fuentes firmadas
  verificadas en ambas arquitecturas y 32 NAR (TUR extra) 206, 0 fallos;
  `docs/M21-SOURCES.md` publica fuentes/estabilidad/cobertura.
- **Estado**: estable `v0.2.2-m20`; sin validación física aarch64 nueva.

### M21 (sesión 22): automatización de sync incremental

- `scripts/repo-sync.py` (detección de deriva por fuente/arch con estados
  firmados, selección acotada por prioridad y anotación de pendientes
  activos), `.github/workflows/repo-sync.yml` (schedule solo detección +
  despacho manual que reutiliza `repo-pilot.yml`) y `repo-pilot.yml`
  reutilizable (`workflow_call`, `mark-state`).
- `tests/test_repo_sync.py` 12 tests; suite focal 89 OK; YAML válido.
- **Validado en Actions** (`d4b0e4b`): `50717087789` detección success
  (18 entradas, 4 cambiadas, 14 sin cambios, 1 seleccionada, 3 diferidas);
  `50717170544` reusable `repo-pilot.yml` success (`build=true`,
  `publish=false`, lote 2/2, 5 paths, `mark-state` `pending_active=177`,
  `publish` skipped).
- **Estado**: estable `v0.2.2-m20`; sin validación física aarch64 nueva.

### M21 (sesión 23, corte 2026-12-21): recuperación TUR x86_64 y candidato M21

- **Política de fallos y verificación**: `failure-policy.py` con TSV de
  7 columnas y backoff exponencial (300 s→86400 s) separa errores
  transitorios de permanentes; `repo-sync.py` solo reintenta recuperables
  vencidos y no declara `sync_complete` con pendientes/fallos recuperables.
  Cache-buster + reintento por contenido en descargas de Release
  (`041c7b8`); inventario firmado del Release se compara con Pages
  (`9b58639`). Nunca `require-sigs=false` ni hashes editados.
- **Pacman x86_64+aarch64**: comparación firmada (10 orígenes/arch) e
  importación selectiva (`wireshark-qt` únicamente) documentadas en
  `docs/evidence/m21-pacman-2026-12-21/`.
- **AVD x86_64 API33 4 KiB**: `repofull` `50739866518` y migración real
  M20→M21 `50743837558`, ambos `FAILS=0`; evidencia en
  `docs/evidence/m21-android-2026-12-21/`. Teléfono aarch64 B6 sigue
  desconectado (no sustituido por DroidLoom/Termux Runtime).
- **TUR x86_64**: run `50744948011` publicó 20 paquetes grandes y llevó
  el catálogo a **488 filas** (inventario 565 paths), con 80 fallidos
  transitorios (429 de Pages, en backoff) y 75 pendientes
  (`sync_complete=false`). El fallo de Pages por deps cruzadas mutuas
  `termux-tur`↔`termux-tur-on-device` se corrigió en `4082992`
  (staging + validación en dos fases); Pages `50747242609` **success** y
  verificación completa 565/565 narinfo 200 + NAR 206, incluidas muestras
  `0ad`/`chromium`/`brave`/`biber-installer` y `perl-net-ssleay` en
  on-device. TUR aarch64 sigue en 377 filas con 274 resolubles nuevas.
- **Candidato M21 (no estable)**: release **prerelease**
  `v0.3.0-m21-rc1`; bootstraps firmados despachados por `bootstrap.yml`
  para x86_64 (`50751186101`) y aarch64 (`50751189944`). Pin del
  candidato en asset `pin-termux-nix-v0.3.0-m21-rc1.json` de
  `catalog-snapshots` (no en `pins/` del repo) para proteger snapshots
  sin alterar el sitio estable. `v0.2.2-m20` y `v0.2.1-m19` intactos;
  M21 no se promueve sin validación física aarch64 real (B6).
- **Implementado/publicado/validado**: implementado y publicado según lo
  anterior; validado funcionalmente en AVD x86_64 (repofull+migración).
  No validado en teléfono aarch64.

### M21 (sesión 24, corte 2026-12-21): lote TUR x86_64 verificado y bootstraps del candidato

- **TUR x86_64 run `50750982573`** (commit `8fe0fa7`, 20 paquetes,
  publish+Pages+verify): **success**; catálogo firmado **506 filas**,
  inventario **584 paths** (+19), checkpoint `done_closure=506`,
  `failed_recoverable=62` (backoff vencido de nuevo a las 07:44:50Z),
  `pending_active=75`, `failed_permanent=0`, `sync_complete=false`.
  Firmas ed25519 de catálogo/inventario/checkpoint OK y 19/19 paths
  nuevos narinfo 200 + NAR 206. Siguiente lote `50754138110` en marcha.
- **Candidato `v0.3.0-m21-rc1`**: bootstraps firmados x86_64
  (`50751186101`) y aarch64 (`50751189944`) **success**; manifiestos
  `.json` con firma ed25519 verificada OK y sha256/tamaño coherentes con
  `.sha256` y assets. Pin `pin-termux-nix-v0.3.0-m21-rc1.json` subido a
  `catalog-snapshots` como asset (snapshots x86_64 `018415f7…`, aarch64
  `9480d9d5…`), sin tocar `pins/` del repo: el sitio sigue estable en
  `v0.2.2-m20` y `v0.2.1-m19` intacta. Sin promoción sin B6.

### M21 (sesión 25, corte 2026-12-21): cierre completo de TUR x86_64 (644/644) e inicio de TUR aarch64

- **TUR x86_64 completado**: lotes #1-#8 (`50750982573`, `50754138110`,
  `50756435404`, `50759358216`, `50760909407`, `50762234088`,
  `50764055255`, `50765345676`) todos **success** con publish+Pages+verify;
  catálogo firmado final **644 filas** (= `plan_closure`), inventario
  **741 paths**, `done_closure=644`, `failed_active=0`,
  `failed_permanent=0`, `pending_active=0`, **`sync_complete=true`**.
  Firmas ed25519 de catálogo/inventario/checkpoint OK; los 176 paths
  nuevos de los lotes se verificaron uno a uno narinfo 200 + NAR 206
  (adicionales a los 565 de la verificación completa inicial = 741/741).
  Upstream snapshot final `1921cdae…`; `checkpoint-failed` = `# sin
  fallidos`.
- **TUR aarch64 iniciado**: run `50767731386` (misma política acotada,
  `max_packages=20`, `max_seconds=1500`, publish) lanzado; estado
  publicado 377 filas, 274 resolubles nuevas; `zlib`/`zlib-static`
  aislados por `known_bad` (hash upstream 404) sin tocar hashes.
- **Candidato M21 (no estable)**: sin cambios en la release
  `v0.3.0-m21-rc1` (prerelease) ni en el pin asset; estable sigue
  `v0.2.2-m20` y `v0.2.1-m19` intacta. B6 (teléfono aarch64) pendiente.

### M21 (sesión 26, corte 2026-12-21): cierre completo de TUR aarch64 y verificación final

- **TUR aarch64 completado**: 16 lotes acotados (#1-#16) todos
  **success** con publish→Pages→verify; catálogo final **647 filas**
  (= cierre), inventario **702 paths**, `done_closure=647`,
  `failed_active=0`, `pending_active=0`, **`sync_complete=true`**.
  `openssl`/`openssl-static`/`openssl-tool` TUR aarch64 aislados por
  `known_bad` (404 upstream) y fix `ced631e` para conservar
  `error_class` de prefetch; los 8 404 transitorios del lote #14 se
  recuperaron con `retry_permanent=true` en el #15.
- **Verificación final reproducible** RC=0
  (`docs/evidence/m21-tur-final-2026-12-21.json`): TUR x86_64 644 filas /
  741 paths con 741/741 narinfo 200 + NAR 206; TUR aarch64 647 filas /
  702 paths con 702/702 narinfo 200 + NAR 206; firmas ed25519 de
  catálogo, inventario y checkpoint-state OK; `sync_complete=true` en
  Release para ambas arquitecturas.
- **Candidato M21 (no estable)**: sin cambios, prerelease
  `v0.3.0-m21-rc1`; estable `v0.2.2-m20` y `v0.2.1-m19` intactos. Sin
  promoción sin validación física aarch64 (B6).

## Actualización M21 estable (2026-12-22, sesión 28)

Estado: **M21 estable `v0.3.0-m21`** (`releases/latest`; pin
`pins/termux-nix-v0.3.0-m21.json`; `v0.2.2-m20` y `v0.2.1-m19` intactas;
`v0.3.0-m21-rc2` conservada como prerelease histórica). Assets del release
estable copiados byte a byte de RC2 y verificados.

Matriz equivalente `m21-proot-matrix.yml` run **`50933022941` success**:
NDK shims; AVD x86_64 API33 4 KiB `repofull` RC2 (5 fuentes `FAILS=0`);
Termux Runtime Fast + SELinux simulado x86_64 (`39 passed, 0 failed,
0 skipped`, `ns-fast-selinux-sim` 24 PASS, hardlink
`VERIFIED_SIMULATION`); MicroVM aarch64 con SELinux enforcing desde boot,
exec 20/20, Nix `PASS=26 FAIL=0` y hardlink `VERIFIED_KERNEL`. Evidencia en
`docs/evidence/m21-final-2026-12-21.{json,md}` y notas en
`docs/releases/v0.3.0-m21.md`.

Límite: teléfono físico aarch64 (B6) desconectado; M21 validado
funcionalmente en matriz equivalente, no en teléfono. Diferencias abiertas:
kernel Samsung y vendor/plat sepolicy reales frente a Linux 6.6 + política
AOSP del microVM, seccomp del fabricante, SELinux simulado en userspace en
Fast y AVD x86_64 4 KiB. Pendiente repetir matriz TX en hardware real.

Verificación desplegada (2026-12-22): Pages `50936173168` y lint
`50936173057` success sobre `07f7ee1`; `data.json` sirve `v0.3.0-m21` con
`previous_release=v0.2.2-m20`, agregador `e7b06647…` y snapshots
`018415f7…`/`9480d9d5…`; `m21-verify-pages.py` sobre `termux-main` y
`termux-tur` (ambas arquitecturas) comprobó 20 NARs con 0 fallos; sonda
directa narinfo `200` y NAR `206`; `releases/latest=v0.3.0-m21`, assets
idénticos a RC2 y releases anteriores accesibles.

## M22 (corte 2026-12-22/23): P0.A–P0.E, S2 multiarch, declarativos y candidato `v0.4.0-m22-rc2`

- **Estable preservada:** **`v0.3.0-m21`** (`releases/latest`, pin
  `pins/termux-nix-v0.3.0-m21.json`); no se ha promovido ningún candidato.
- **Candidato:** `v0.4.0-m22-rc2` (pre-release; bootstraps firmados
  x86_64 `9df00a22…4202` 114457718 B y aarch64 `6ead1ff8…f8c3`
  112480129 B; manifiesto y pin `51310187220`; `v0.4.0-m22-rc1` queda como
  histórico; snapshots finales
  x86_64 `a855aa85…e181f3`, aarch64 `8f68ad80…b052e2`, agregador
  `95c626f9…21984b0` narHash `sha256-FGtgVcA…cEcw=`; `remote-flake`
  `51213561459` success `FAILS=0 SKIPS=0`).
- **Implementado y validado:** P0.A–P0.E (planificador S1 común, sync
  transaccional de fuentes, mantenimiento Python/dpkg, receta v3 opt-in,
  swap recuperable y harness MicroVM `/system`/`--pty`); 12 paquetes S2
  `verified-s2` con bindings x86_64+aarch64; M22.3/M22.4 (`termux-nix env`,
  locks inmutables, dos versiones zlib, cJSON externo, plantillas
  cxx/python); benchmark comparativo; retención dry-run `51213566263`
  (48 snapshots, 12 957 NAR, 0 faltantes, 7 799 huérfanos candidatos,
  `deleted=0`); Pacman comparación/importación selectiva `51067615941`.
- **Gates rc2:** AVD x86_64 4 KiB: P0 fresco `51310237420` 95 PASS/0 SKIP;
  migración 31 PASS/1 SKIP honesto (baseline E1 no reproducido);
  P1 S2 `51326886033` 113 PASS/0 SKIP; declarativo `51326194694` 63 PASS/0
  SKIP (2 reintentos `AVISO-NIX2176`). MicroVM aarch64 4 KiB SELinux
  enforcing: P0 FAIL 7 (87 PASS/0 SKIP, `exit_code=7`, SELinux enforcing, sin timeout; `51310237420`): `pkg install vim neovim git ripgrep` falló por timeout de 10 s del NAR `termux-tree-sitter-0.27.3-aarch64` (caché deshabilitada 60 s), con cascada en `vim/nvim/git/rg`, `pkg remove vim` y coexistencia Bionic; causa `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` (líneas 2534–2536; CLI vence a `NIX_CONFIG`), no `NixOS/nix#2176`; evidencia `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`; ver §7.5; P1 S2 `51326886033` 109 PASS/0 SKIP
  (1 reintento `AVISO-NIX2176`); declarativo `51326208447` 59 PASS/0 SKIP
  (4 reintentos `AVISO-NIX2176`). Evidencia en
  `docs/evidence/m22/final/` y `docs/M22-REPORT.md` §2/§4/§5/§12.
- **Causa raíz `signal 9` (`NixOS/nix#2176`):** diagnóstico `51323546503`
  con `nix build -vvvv` mostró `got EOF` → `killing process` →
  `builder failed due to signal 9` con 8 GiB y 5,6 GB libres: no era OOM ni
  timeout, sino el SIGKILL de Nix 2.36 tras el EOF prematuro de coreutils en
  builders `bash -c` de toolchain. Mitigación de harness `1d0752d` (reintento
  acotado solo para `termuxpkgs-(sysroot|resource-dir|cc-wrapper)` y
  registrado como `AVISO-NIX2176`; parsers de P1 anclados en `426b33f`). El
  fix de producto (`exit $?` en `mkToolchainDerivation`) queda en
  `docs/patches/nix2176-mktoolchain-exit.patch` pendiente de nuevo
  snapshot/bootstrap; no se declara corregido en rc2.
- **Rendimiento y límites:** benchmark rc2 `51310382598` success: 4 intentos
  válidos, 3 seleccionados, 22 ops comparables, **0/22 con regresión
  >15%**; activación −92,7–92,8% (3,45 s → 0,25 s), `nix_store_gc` −12,1%,
  `nix_profile_add_ripgrep` −4,7%, resto −3,8%…+2,6%; fixtures
  upgrade/rollback omitidos honestamente igual que baseline (el run rc1
  `51202273947` con 18/22 >15% queda como histórico de ruido). `wireshark-qt`
  Pacman BLOQUEADO por coste; 16 KiB NO VERIFICADO (BUG kernel emulado/APK
  oficial, B22); B13/B14 abiertos; B6 teléfono físico desconectado; B2
  sandbox sin cambios. Optimizaciones rc2 (`120801e`, `829bb51`, `256fc2d`,
  `52a2610`, `c9fab97`, `1ad7d69`) documentadas en `docs/M22-REPORT.md`
  §7.3/§7.4: `check_links` sin fork por enlace (10 000 enlaces: 12.46 s →
  0.35 s en host), sin doble descarga, prefetch fail-closed de bootstrap en
  `/system`, RAM 8 GiB en jobs M22; la hipótesis OOM para `signal 9` con
  4–8 GiB quedó refutada.
- **Evidencia completa:** `docs/M22-REPORT.md`, `docs/M22-ROADMAP.md`,
  `docs/M22-PACMAN-16K-REPORT.md`, `docs/evidence/m22/` y
  `docs/evidence/16k/`.

## M22 RC3 (corte 2026-12-23/24): política de descargas, NixOS/nix#2176 y candidato `v0.4.0-m22-rc3`

- **Estable preservada:** `v0.3.0-m21` (`releases/latest`, pin
  `pins/termux-nix-v0.3.0-m21.json`). Candidato `v0.4.0-m22-rc3`
  pre-release, sin promoción.
- **Artefactos firmados:** bootstraps x86_64 `e4ac1178…6de` (114449728 B,
  run `51402170090`) y aarch64 `43e5c4f8…33` (112551590 B, run
  `51402179689`); manifiesto/pin `candidate-v0.4.0-m22-rc3.json` /
  `pin-termux-nix-v0.4.0-m22-rc3.json` (+ firmas, run `51407683797`, 10
  fuentes, `not_stable=true`); snapshots finales en `catalog-snapshots-2`
  (B13/B14): x86_64 `faec40c8…`, aarch64 `9967d7e2…`, agregador
  `2ddc4c83…`; Pages `51407677781` sirve ambos y el agregador.
- **Producto rc3:** política de descargas configurable (defaults 60/300/5/0
  y http2=false/http-connections=2 solo si faltan; `NIX_CONFIG`, CLI y
  claves explícitas respetadas; sin overrides en `pkg`/hook; clasificación
  de fallos y rollback transaccional); `exit $?` en `mkToolchainDerivation`
  (`NixOS/nix#2176`) con termuxpkgs `523ae931…`; gates sin reintentos harness
  por defecto; P0 valida defaults sin `NIX_CONFIG` y fixture E5; publicación
  y retención entienden `release` por snapshot.
- **Gates rc3:** AVD x86_64 4 KiB: P0 fresco `51409466724` **97 PASS/0
  SKIP**, migración **31 PASS/1 SKIP honesto**; P1 S2 `51409483154`
  **113 PASS/0 SKIP**; declarativo `51445981195` **63 PASS/0 SKIP**;
  benchmark `51409500793` **BENCH FAILS=0** (0/22 regresiones >15%;
  activación −92.9..−93.6%, `nix_store_gc` −22.7%). MicroVM aarch64 4 KiB
  SELinux enforcing: P1 S2 `51409483154` **109 PASS/0 SKIP**; declarativo
  `51445981195` **59 PASS/0 SKIP**; P0/E1–E7 97 PASS / 0 SKIP (`51504552199`, `exit_code=0`, SELinux enforcing, sin timeout, sin reintentos #2176; rootfs 6 GiB y `--pty`, `max_rss_kb=4491420`). Flake remoto
  `51409507489` `FAILS=0 SKIPS=0`; retención `51409519369` `deleted=0`
  (50 snapshots, 12 963 NAR, 0 faltantes, 7 799 huérfanos candidatos).
- **Fallos de iteración conservados (no PASS):** P0 MicroVM
  `51409466724` FAIL 7 (harness sin `--pty`), P0 MicroVM `51445974855`
  FAIL 3 (rootfs 3072 MB lleno), declarativo `51409492938` FAIL 6 AVD/3
  MicroVM (`flake.nix` con agregador rc2); logs `-FAIL.*` en
  `docs/evidence/m22/final/` y causa/fix en `docs/M22-RC3-REPORT.md`.
- **Límites:** B6 físico desconectado; B22 16 KiB NO VERIFICADO; Pacman
  `wireshark-qt` BLOQUEADO; B13/B14 hosting/API de NAR abiertos; B2 sin
  cambios; AVD/MicroVM no sustituyen teléfono. El informe completo está en
  `docs/M22-RC3-REPORT.md` (la matriz rc2 sigue en `docs/M22-REPORT.md`).

## M22 estable `v0.4.0-m22` (2026-12-24)

- **Promoción:** `v0.4.0-m22-rc3` → estable `v0.4.0-m22` con autorización
  explícita; 11 assets copiados byte a byte (workflow `51550949781`, run
  previo `51550795899` con 403 del token de Actions al crear el release,
  resuelto con release vacío del token de usuario y reintento). Tag en
  `78403d953b1a`; `rc1/rc2/rc3/M21` y sus bytes/pins intactos.
- **Metadata:** pin estable `pins/termux-nix-v0.4.0-m22.json`, notas
  `docs/releases/v0.4.0-m22.md`, `site/data.json` con release `v0.4.0-m22`
  y `previous_release=v0.3.0-m21`, evidencia
  `docs/evidence/m22/final/stable-v0.4.0-m22.json`; firmas/sha256/URLs
  estables reverificadas; `releases/latest=v0.4.0-m22`.
- **Límites:** B6 teléfono físico no validado en M22, B22 16 KiB NO
  VERIFICADO, Pacman `wireshark-qt` BLOQUEADO, B13/B14 abiertos, B2 sandbox
  desactivado, fixtures benchmark omitidos; auditoría y eficiencia en
  `docs/M22-RELEASE-READINESS-AUDIT.md`.
