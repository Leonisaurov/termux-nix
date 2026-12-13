# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-13 (cierre de validación M10.1). Último commit
de producto: el del cierre M10.1 (`git log -1`). Detalle: `PROGRESS.md`
M9a-M10.1. El desarrollo principal está cerrado; el proyecto queda en
mantenimiento (sync diaria del catálogo y nuevas versiones de Nix cuando
correspondan). La validación física sigue aplazada por decisión del usuario.
CI `build` verde (run `48428370316`): `nix` x86_64 y aarch64; los `.deb` de
`nix`, `libgc` y `libblake3` se publican en el Release `nix-debs`.
CI `cache` verde (run `47983026154`): cache firmada x86_64 y aarch64; el
artefacto x86_64 se sustituyó en `recipe-test` sin builds. M6 validado además
en Android real x86_64 (Droidloom): hello sustituido desde la cache de CI y
ejecutado; corregido el `postinst` que no creaba `var/nix`.
M7 validado en Termux Runtime x86_64 (nivel 2) y en Droidloom x86_64
(Android real emulado, nivel 3, `fails=0`): bootstrap del store/perfil desde
la cache firmada y switch reversible de `pkg` APT↔Nix.
M9f: **producto publicado y validado de punta a punta**. Catálogos completos
(x86_64 3056, aarch64 3061), cache plana completa y auditada en ambas
arquitecturas (3329 y 3207 narinfos; Pages desplegado solo tras auditoría
verde), bootstraps `usr-n` publicados en el Release `bootstrap` para ambas
arquitecturas, sincronización periódica demostrada (corrida sin cambios:
`pendientes=0`, construcción saltada) y E2E desde el artefacto publicado:
28/28 PASS en Termux Runtime y 21/21 PASS en fase 2 en DroidLoom x86_64
(share/swap/sha256 en fase 1), con rollback final al prefijo APT en ambos.
Teléfono físico y aarch64 en dispositivo quedan **fuera de alcance por
ahora** (se retoman solo si el usuario lo pide, 2026-12-08). Releases sí está
en alcance y es el mecanismo de distribución.

## Estado en una frase

Nix 2.36.0 es un binario Bionic nativo con store en `$PREFIX/nix/store`,
validado en Termux Runtime x86_64/aarch64 (QEMU) y en Android real emulado
x86_64 (DroidLoom). La binary cache HTTP plana está **completa y auditada**
en ambas arquitecturas (narinfos firmados con la clave de producción en
Pages, NAR individuales en Releases, `require-sigs` activo), los catálogos
están completos (3056 y 3061 paquetes), los bootstraps `usr-n` están
publicados y el E2E desde el artefacto publicado pasa entero en ambas
plataformas. Lo que queda es mantenimiento: la sincronización periódica
sigue convirtiendo actualizaciones del índice, y el teléfono físico /
aarch64 en dispositivo permanecen fuera de alcance por decisión del usuario.

## Lo que NO hay que repetir

- No re-auditar el intento anterior: está en `legacy/glibc-attempt/` y
  auditado en `RESEARCH.md` §2.
- No volver a portar Nix a Bionic desde cero: los parches están en
  `packages/nix/*.patch` y documentados en `docs/PATCHES.md`.
- No cambiar `store-dir`: `$PREFIX/nix/store` está decidido (ADR-0003) y
  cambiarlo invalida todos los hashes.
- No ejecutar builds lentos en local (QEMU/Docker): la política es CI.
- No asumir hardlinks en Termux (SELinux deniega `link(2)`, corrección del
  usuario). `auto-optimise-store = false`.
- No asumir que el sandbox de Nix funciona: se sondea en runtime. El modo
  proot está autorizado como experimental y Nix nunca corre bajo proot.
- No reutilizar un `--out-dir` de `build-cache.sh` entre ejecuciones: la cache
  existente no se sobrescribe y se mezclan firmas de claves efímeras distintas.
- Nix cachea `.narinfo` en `$HOME/.cache/nix/binary-cache-v8.sqlite`; si una
  firma válida se rechaza, borra esa cache antes de depurar otra cosa.
- No reabrir teléfono físico ni aarch64 en dispositivo hasta que el usuario lo
  pida (2026-12-08). Releases sí está en alcance: publicar ahí lo que deba
  consumirse de forma coherente.
- El `pkg` del sistema solo lo toca `termux-nix switch`; el estado y el
  journal viven en `$PREFIX/nix/var/lib/termux-nix`.

## Verificado (nivel 2, Termux Runtime)

- Nix nativo: eval, store SQLite, derivaciones, perfiles, generaciones,
  rollback, GC, export/import NAR, binary cache firmada, sustitución,
  rechazo de artefacto corrupto y recuperación tras interrupción.
- `LD_PRELOAD=libtermux-exec.so`, `TMPDIR=$PREFIX/tmp` y perfil
  `$HOME/.nix-profile` funcionan.
- Suite funcional: 109 PASS / 8 FAIL / 21 SKIP; fallos clasificados en
  `docs/TESTING-RESULTS.md`.
- Recetas `libblake3`, `libgc` (C++) y `nix` con el motor real de
  termux-packages; `.deb` de Nix instalado y ejecutado en x86_64 y aarch64.
- Conversor `scripts/termux-apt-to-nix.py`: cierres de `hello`, `ripgrep`,
  `git`, `python`, `bash` construidos y ejecutados; catálogo completo resuelto
  (3041/3046, sin ciclos, `valkey` sin resolver).
- Activación S1: `scripts/termux-link.py` con colisiones, journal, rollback y
  merge de conffiles de 3 vías.
- Bootstrap M7: `scripts/nix-bootstrap-init` importa el perfil firmado desde
  la cache HTTP, lo activa, instala `termux-nix` y deja journal/rollback;
  `scripts/termux-nix switch --to nix|apt` cambia `pkg` reversiblemente y el
  frontend `pkg` instala/ejecuta/desinstala paquetes del catálogo.
- Activación S1 M8: `scripts/termux-nix-activate` materializa la generación en
  `$PREFIX` con conffiles de 3 vías, colisiones y journal rollback;
  `termux-nix activate/deactivate` validado en Termux Runtime y Droidloom.

Validado en Android real x86_64: Droidloom (emulador AOSP, Android 17,
SELinux deshabilitado). No validado: teléfono físico ni aarch64 en
dispositivo (fuera de alcance por ahora).

## M7 (cerrado) — bootstrap mínimo y switch de coexistencia

Cerrado a nivel 2 (Termux Runtime x86_64) y nivel 3 (Droidloom x86_64,
Android 17, `=== M7 device end fails=0 ===`); el artefacto de bootstrap de CI
aún no se ha ejecutado. Detalle: `PROGRESS.md`.

- `scripts/nix-bootstrap-init`: store/DB, `nix.conf` propio en
  `$PREFIX/nix/etc`, perfil importado con firma verificada y activado con
  `nix-env --set`, catálogo, `termux-nix`, journal y `--rollback`. Si el
  perfil no trae `nix`, importa el binario de la capa 0 como store path.
- `scripts/termux-nix`: `switch --to nix|apt`, `--rollback`, `status` y
  frontend `pkg` (`install/remove/upgrade/search/info/list-installed/files/
  run/clean`, escape `--apt`).
- `scripts/build-cache.sh --profile --catalog`: perfil firmado,
  `bootstrap.env` y `catalog.tsv` dentro de la cache; `cache.yml` los sube.
- Criterios M7 1-5 validados en `recipe-test`; el 6 es parcial (cache local,
  no artefacto de CI).

Pendiente: lanzar `cache` con seeds `bash coreutils ca-certificates hello` y
decidir si `nix` entra al perfil desde CI en vez del puente de la capa 0.
(teléfono y aarch64 en dispositivo: fuera de alcance por ahora.)

## M9 (en curso) — bootstrap independiente `usr-n`, catálogo y cache remota

Objetivo del producto principal: prefijo Nix propio sin APT ni DPKG y catálogo
`main` completo convertido y publicado.

Hecho y verificado (nivel 2, Termux Runtime x86_64):

- `scripts/termux-nix-bootstrap` (`termux-nix bootstrap`): `prepare` de un
  artefacto tar.gz con sha256, validación de estructura y enlaces, `install
  --swap` con intercambio atómico `renameat2(RENAME_EXCHANGE)` (invocado por
  `syscall` porque Bionic no exporta el símbolo), verificación y rollback
  automático, `rollback` manual y `status`. Journal y `rescue-swap` dentro del
  prefijo nuevo. Extracción con `--hard-dereference` (SELinux puede denegar
  hardlinks).
- Ciclo validado en `recipe-test`: swap usr↔usr-n, bash/nix/pkg del prefijo
  nuevo, APT ausente, rollback, segundo swap y `pkg install/run/remove bc` sin
  APT. Tests: `tests/test_bootstrap_prefix.py`.
- `scripts/build-catalog.sh` + `.github/workflows/catalog.yml`: conversión del
  catálogo completo por lotes con checkpoint por huella, `--keep-going`,
  cache incremental firmada, sincronización periódica (`schedule`) y
  reintentos.
- `scripts/catalog-checkpoint.py`: detecta cambios por versión, SHA256 de
  origen, revisión del conversor y store paths de dependencias (transitivo).
- `scripts/publish-cache.sh` + `scripts/cache-index.py` + `publish.yml`:
  binary cache HTTP plana. Verifica cada NAR (FileHash/FileSize/NarHash/
  NarSize), re-firma los narinfos con la clave de producción, reescribe la URL
  a un NAR individual de Release y publica el índice en Pages. Reanudable por
  estado y por assets del Release.
- `scripts/build-bootstrap.sh` + `bootstrap.yml`: ensambla el prefijo `usr-n`
  completo en el runner (cierre de semillas desde la cache plana, `.deb` de Nix
  y libblake3 como store paths, perfil, activación, nix.conf, catálogo,
  `bin/pkg`, failsafe) y lo empaqueta para `termux-nix bootstrap`.
- `pkg update/upgrade/reinstall/rollback/files` reales sobre el perfil.

Hecho y verificado (M9f):

1. **Cache plana completa**: todos los tars publicados y auditados en ambas
   arquitecturas (3329 narinfos x86_64, 3207 aarch64; cruce nombre+FileSize
   contra el inventario paginado de Releases: 0 ausentes). Causa raíz de los
   «miles de NAR sin asset»: URLs en hex contra assets en base32; corregido
   sin re-subir nada (`rewrite-index-urls.py`).
2. **Bootstrap completo en CI**: `bootstrap-<arch>.tar.gz` + sha256 + manifest
   + instalador + clave pública en el Release `bootstrap` (x86_64 106 MB,
   aarch64 104 MB), generados desde la cache plana.
3. **E2E en Termux Runtime** (`dev/bootstrap-e2e.sh`): 28/28 PASS desde el
   artefacto publicado (swap, repo remoto, install/upgrade/remove/rollback,
   recuperación al prefijo APT).
4. **DroidLoom**: E2E completo en Android real emulado x86_64
   (`dev/droidloom-bootstrap-e2e{,-2}.sh`): 21/21 PASS en fase 2; rollback
   devolvió el prefijo APT.
5. **Sincronización incremental demostrada**: una corrida programada sin
   cambios de índice reporta `pendientes=0` y salta la construcción; las
   actualizaciones reales del índice se procesan por huella (versión, SHA256,
   conversor, dependencias transitivas en orden topológico).

Pendiente (mantenimiento, no bloqueante):

- El propio Nix se actualiza publicando un bootstrap nuevo (no está en el
  catálogo de paquetes; el resto de dependencias sí se actualizan con
  `pkg upgrade`).
- Teléfono físico y aarch64 en dispositivo: fuera de alcance por decisión
  del usuario; ver `docs/DROIDLOOM-DIFFERENCES.md` para lo que DroidLoom no
  ejercita (SELinux, hardlinks, namespaces).

## M10 (cerrado) — consolidación: gestor en el catálogo, confianza y semántica

Hecho y verificado:

1. **Paquetes propios en el catálogo**: `nix`, `libblake3` y `termux-nix`
   se publican como paths firmados (tar `catalog-cache-<arch>-*` del
   workflow `bootstrap` -> `publish`); filas en `catalog.tsv` vía
   `own-catalog.tsv`. `pkg upgrade nix|termux-nix|libblake3` funciona con
   rollback; el rollback usa el `nix-env` capturado al inicio de la
   transacción y los scripts del gestor se resincronizan desde el store
   path tras cada cambio de perfil (`sync_own_tools`: el builder de
   nix-env no fusiona el árbol `nix/` del payload en la generación).
   Versión de `termux-nix` monótona: `<nº commits>.<hash corto>`.
2. **Semántica de dependencias**: comparador Debian real (epoch, `~`,
   revisión), alternativas completas con restricciones aplicadas,
   Provides/Conflicts/Breaks/Replaces con versión en el manifiesto,
   violaciones y conflictos del cierre en `report.json` (no silenciosos:
   en el índice real, 1 violación `octomap-static` y 44 pares
   Conflicts/Breaks). `SEMANTICS_REV` en el conversor sustituye al hash
   del archivo para no invalidar el catálogo por retoques inocuos.
3. **Activación**: shim `update-alternatives` en shell puro (sin awk),
   scripts con `$2` y `DPKG_MAINTSCRIPT_*`, `postrm upgrade` en delta,
   conffiles obsoletos (sin modificar = retiran con backup; modificados =
   se conservan). B5 mitigado con limitaciones documentadas.
4. **Confianza**: el índice APT se verifica contra el `InRelease` firmado
   (`scripts/verify-termux-index.sh`, fingerprint
   `CC72CF8B…E57CF20C` fijado) en catalog/cache/bootstrap; el tarball de
   Nix 2.36.0 va con SHA256 fijado; `catalog.tsv`, manifests y
   `SHA256SUMS` de `.deb` se firman con ed25519 (clave de metadatos,
   secretos `TERMUX_CATALOG_METADATA_KEY`) y el cliente los verifica
   (fail-closed salvo 404 explícito en la transición).
5. **Upgrades reales demostrados**: `dev/upgrade-demo.sh` (Termux
   Runtime): `nix`, `libblake3`, `termux-nix` y `hello` de catálogo entre
   versiones distintas v1->v2 con `pkg upgrade`, no-op detectado y
   rollback a v1 (15 PASS / 0 FAIL). Fixtures de payload etiquetados como
   tales (symlinks a binarios reales + marcador); el mecanismo es el real.
6. **Suite de Nix**: los 8 FAIL clasificados (docs/TESTING-RESULTS.md
   M10); B10 cerrado con causa raíz (precondición del harness) y
   reproducción 18/18 con 7 generaciones (`dev/user-envs-repro.sh`).
7. **Sync sin intervención**: `--retry-failed` por fin cableado en el
   workflow (los fallidos ya no quedan fuera para siempre), release por
   artefacto presente, cadena a `publish` con reintentos y sin `|| true`.
8. **Auditoría F8**: `scripts/audit-catalog.py` distingue
   convertido/instalable/verificado (muestra HEAD): x86_64 3056/3056,
   aarch64 3061/3061 sin narinfo ausente; pruebas por familia
   (`dev/family-tests.sh`, desde la cache HTTPS con `require-sigs`):
   20 PASS / 0 FAIL en 10 familias.

Pendiente (mantenimiento): teléfono físico / aarch64 en dispositivo
(fuera de alcance 2026-12-08); staging de scripts de mantenimiento (B5 v1).
La revalidación por el bump `apt-semantics-2` ya corrió en CI (catálogo
completo verde); el E2E con el bootstrap M10.1 final pasa 28/28 en
Termux Runtime y **26/26 en DroidLoom desde una instalación oficial
completamente limpia** (APT/DPKG verificados antes y después, cero
fallos, sin reparaciones manuales), con la Release `m10.1` verificada
byte a byte contra el artefacto probado. `octomap-static` queda
convertido pero no instalable: su dependencia `octomap (= 1.10.1)` no
existe en el índice actual (2.0.1); el gestor lo rechaza al instalar
con la violación explícita.

## M8 (en curso) — activación S1 por generaciones y `pkg` nativo

Objetivo: tras el bootstrap de coexistencia, materializar la generación del
perfil en `$PREFIX` (excepto `nix/`) con journal y rollback, y que `pkg`
opere el perfil del sistema en lugar de solo el perfil de usuario.

Hecho y validado (nivel 2 `recipe-test` y nivel 3 Droidloom, `fails=0`):

- `scripts/termux-nix-activate` en bash: enlaces, conffiles de 3 vías,
  colisiones `fail|keep|replace`, journal TSV con backup, `--dry-run`,
  `--revert`, `--rollback` y `--store` para staging.
- `termux-nix activate|deactivate`; `status` muestra la activación.
- Activación real con `keep`: 221 colisiones conservadas, `hello` ejecuta,
  `deactivate` lo retira. 12 tests nuevos (45 en total).
- Delta de generaciones (`--upgrade-from` con journal activo) y auto-rollback
  en fallo: el journal consolidado revierte el delta (vuelve a A) y luego A.
- `pkg install/remove/upgrade` activan la nueva generación en transacción; si
  la activación falla se revierte el perfil con `nix-env --rollback`.
  Validado en `recipe-test` y Droidloom (`fails=0`). Suite: 56 tests.
- Espacio: store 95M; cierre activado ≈35M (126 store paths reales).

Criterio de aceptación restante:

1. Scripts `postinst/prerm`: primer tramo OK (por paquete, con orden dpkg y
   rollback); faltan shims declarativos y contención de escrituras.
2. Activación del prefijo completo en modo principal: **validada de punta a
   punta en Termux Runtime y en Droidloom** (activar cierre de sistema,
   sistema usable, `pkg install/remove`, `rescue`, `deactivate` y APT
   intacto). En Droidloom el APT ya está cerrado: solo quedan `apt`, `dpkg`
   y `nix` registrados (sesión M8g). En Termux Runtime se activó el mismo
   cierre completo y se validó el ciclo del gestor (M8h); la poda de APT en
   Runtime queda pendiente.

### Siguiente paso

Sesión M8g: el mantenimiento ya no se cuelga (stdin cerrado + `timeout 600`)
y Droidloom corre entero desde el cierre con APT reducido a `apt`/`dpkg`/`nix`.
Pendiente:

- Quinta ronda del crítico sobre `2738739`/`484aeb1` y los cambios de M8g.
- Repetir poda y verificación en Termux Runtime.
- Probar `pkg install/remove` tras la poda (ciclo del gestor Nix sin APT).

Teléfono físico y aarch64 en dispositivo: fuera de alcance por ahora (se
retoman solo si el usuario lo pide). Releases sí está en alcance.

Procedimiento de recuperación si una poda forzada deja el prefijo sin shell:
ejecutar el motor directamente con el bash del store
(`$GEN/bin/bash $PREFIX/nix/bin/termux-nix-activate --prefix ... --generation
... --journal ... --on-collision replace --protect bin/pkg --protect var`).
Detalle en `PROGRESS.md` (M8g).

### Riesgos de M8

- Colisiones con archivos administrados por APT: un enlace de Nix sobre un
  archivo de APT rompe la desinstalación de APT.
- Scripts `postinst/prerm` y alternativas (B5).
- Rollback de conffiles modificados por el usuario.
- Tamaño del cierre activado en `$PREFIX` (espacio).

## M6 (cerrado) — binary cache firmada del catálogo

Cerrado para x86_64; los pendientes están al final. Detalle: `PROGRESS.md`.

Objetivo: que un Termux limpio instale paquetes del catálogo **descargando**
desde nuestra cache, sin compilar (ADR-0008).

Criterio de aceptación:

1. CI genera objetos del store (NAR + narinfo) para un catálogo pequeño
   (`hello`, `ripgrep`, `git`) con el **mismo store path** que produciría el
   Nix del dispositivo.
2. `narinfo` firmados (ed25519) y `nix-cache-info` con
   `StoreDir: /data/data/com.termux/files/usr/nix/store`.
3. En un Termux limpio, con `substituters` y `trusted-public-keys` apuntando
   a la cache, `nix copy --from` / `nix profile install` descarga y ejecuta
   sin builds locales.
4. Un artefacto corrupto o firmado con clave desconocida se rechaza.
5. Publicación en GitHub Releases/Pages **solo con autorización**; en la
   sesión de desarrollo se usan artifacts y una clave efímera.

### Cómo generar los objetos de la cache en CI (resuelto: A′)

En Nix 2.36 el store-dir es un **setting de runtime** (`store`, cuyo default
sale de `NIX_STORE_DIR`/`NIX_STORE`), no una constante de compilación. Por eso
no hay que recompilar Nix para Ubuntu: el runner usa el tarball oficial
2.36.0 con `NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_LOG_DIR` y
`NIX_CONF_DIR` propios, más un prefijo Termux falso
(`/data/data/com.termux/files/usr/bin/{bash,dpkg-deb,...}` → herramientas del
host, creado con `sudo`). Las derivaciones llevan `system = $arch-android`
(setting `system`) y el payload del `.deb` nunca se ejecuta: solo se
desempaqueta con `dpkg-deb -x`, así que un runner x86_64 sirve también para
aarch64.

Paridad verificada en x86_64 (Nix oficial de Ubuntu ↔ `recipe-test`): los
`.drv` y las salidas de hello/libiconv coinciden exactamente en el path.
Detalle y comandos: `PROGRESS.md`, sesión M6.

### Estado de M6

Hecho y verificado:

- `scripts/build-cache.sh`: catálogo → build → firma ed25519 → `nix copy
  --to file://…` + verificación de la cache exportada; `nix-cache-info` con
  el `StoreDir` de Termux.
- `.github/workflows/cache.yml`: matriz x86_64/aarch64, tarball oficial,
  prefijo falso, índice APT, artefacto con cache + clave pública + manifest.
  Run `47983026154` **verde** en ambos arches.
- Sustitución real en `recipe-test` por HTTP: sin builds, tanto con una
  cache local como con el artefacto descargado del run de CI; clave
  desconocida y NAR corrupto rechazados.
- Android real (Droidloom x86_64, Android 17): Nix 2.36.0 instalado desde el
  `.deb` de CI + `libblake3` del overlay; hello y libiconv sustituidos desde
  la cache de CI por HTTP (`adb reverse`) con los mismos store paths, sin
  builds, y `hello` ejecuta `Hello, world!`. Clave desconocida rechazada para
  un output (`lacks a signature by a trusted key`).
- Defecto corregido: el `postinst` no creaba `${PREFIX}/nix/var/nix` y Nix caía
  a un chroot store en `~/.local/share/nix/root`; ahora crea `var/nix` y
  `var/log/nix` (`packages/nix/build.sh`), verificado reinstalando el `.deb`
  del run `47986769477` en Droidloom.

Pendiente:

1. `nix profile install` desde la cache.
2. Publicación en Releases, `substituters` en `nix.conf` y claves reales en
   secrets (Releases sí está en alcance; claves reales con autorización).
3. Teléfono físico y aarch64 en dispositivo: fuera de alcance por ahora,
   solo si el usuario lo pide.

## Entorno de laboratorio

- `termux-runtime` (repo local `~/Develop/C/proot-termux/termux-runtime`,
  versión 0.1.0). Envs locales: solo `recipe-test` (x86_64, instalación
  limpia del .deb) con snapshots `m7-start`/`m8-start`; se conserva hasta
  cerrar el modo principal y luego se poda. Los demás entornos de
  laboratorio (`nix-port`, `nix-port-aarch64`, `smoke-termux-nix`,
  `termux-nix`, `recipe-final`) se borraron para liberar espacio: se
  recrean con `dev/README.md` y los artefactos de CI/Releases.
- Contenedor Docker `termux-nix-builder` (parado) con termux-packages y el
  overlay ya inyectado; se recrea con `scripts/run-docker.sh`.
- Artefactos de CI descargados en `~/Develop/.tmp/termux-nix-build/artifacts-*`
  (temporales, no forman parte del repo).
- Dispositivo real: Droidloom está disponible en este host para
  comprobaciones puntuales (skill `droidloom-launch`); el trabajo normal va
  contra Termux Runtime.
- Comandos de laboratorio: `dev/README.md`.

## Decisiones cerradas

| Decisión | ADR |
| --- | --- |
| Port nativo Bionic, sin glibc/proot para Nix | 0001 |
| Nix 2.36.0 | 0002 |
| Store `$PREFIX/nix/store` | 0003 |
| Single-user, sin daemon | 0004 |
| Sandbox: none default, nix si se puede, proot experimental autorizado | 0005 |
| Restructura del repo y legacy | 0006 |
| Conversión S1 base + S2 selectiva | 0007 |
| CI construye, dispositivo descarga | 0008 |
| Bootstrap mínimo con pasos de cambio de gestor | 0009 |

## Riesgos abiertos

- Dispositivo físico: permisos, SELinux, userns, W^X, espacio.
- Límite de la API de GitHub para `GITHUB_TOKEN` y hosting de NAR
  individuales (infraestructura; `BLOCKERS.md` B13/B14).
- Límite de shebang/path con store largo en kernels Android antiguos.
- Conffiles/scripts de mantenimiento y colisiones en la activación completa.
- Tamaño del bootstrap y restricciones de la app Termux.
- Mantenimiento del overlay `libgc`.

## Mapa de documentación

`RESEARCH.md` (evidencia) · `PLAN.md` (fases) · `ARCHITECTURE.md` (diseño
real) · `DEPENDENCIES.md` · `PACKAGE-CONVERSION.md` · `BOOTSTRAP-DESIGN.md` ·
`TESTING.md` + `docs/TESTING-RESULTS.md` · `PROGRESS.md` (bitácora) ·
`BLOCKERS.md` · `REPORT.md` · `docs/adr/` · `docs/ANDROID-CONSTRAINTS.md` ·
`docs/REMOTE-CACHE.md` (binary cache HTTP plana) ·
`docs/CI-PIPELINE.md` (workflows) ·
`docs/DROIDLOOM-DIFFERENCES.md` (emulador vs Android físico) ·
`docs/PROOT-SANDBOX.md` · `docs/TERMUX-RUNTIME-FINDINGS.md` ·
`docs/TERMUX-PACKAGES-NOTES.md` · guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).
