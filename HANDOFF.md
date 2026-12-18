# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-18 (3ª sesión: bootstrap definitivo **m18**
x86_64 `397a4624…b004` / aarch64 `2d9bb67e…1094`; 3ª optimización de
rendimiento; S2 con P1 completo y `s2-ripgrep` `verified-s2` x86_64; M15
desde flake publicado con C/C++/Autotools/CMake/Meson/Python; M16 remoto
multiarch revalidado; lote 1 B16 publicado (2453 expuestos, 611 gaps); 16 KiB
con la APK oficial de Termux bloqueado upstream B22 y bootstrap Nix validado
en AVD API 35 16 KiB bajo `run-as`).

## Estado en una frase (M13–M16, 2026-12-18)

Sobre `main` (HEAD de la sesión, ver `git log -1`; bootstrap **m18**):
M13 sigue verificado en AVD (`mode=full`, incluida fase D) y la 3ª
optimización (`mode=bench` `50194438466`, `BENCH OK`) da `pkg_upgrade_noop`
0.370 s frío/0.386 s caliente, `activation_noop` 0.328 s y
`pkg_install_hello_cold` 8.202 s (`maint_pre` 1.523 s + `maint_post` 1.431 s);
quedan `pkg_install_ripgrep_cold` 6.565 s y `nix_profile_add_ripgrep` 4.697 s.
S2 tiene P1 completo en AVD (`mode=s2` `50197791076`, `FAILS=0`: ripgrep/zlib,
referencias registradas/verificadas, dos versiones de zlib con test C,
perfiles alternos/rollback, GC y rechazo de `/nix/store` colgante); tras
crítico modo B solo `s2-ripgrep` queda `verified-s2` (x86_64 4 KiB, evidencia
`50197791076`, snapshot `04bc74fc…`), `s2-zlib` sin verificar. M15 valida
**exclusivamente el flake publicado** (`mode=m15` `50198793747` y
`50202722848`, `FAILS=0`): store inicial sin toolchain, materialización desde
cache firmada sin `.deb` nuevos, plantillas default/C, cxx, autotools, cmake,
meson (receta PyPI fijada) y python (`buildPythonApplication`, incluida
ejecución por symlink en `50209211898`, snapshot `54c13c4d…`), `flake
check` con build real de canarios, `nix run #hello`, `nix develop`,
`print-dev-env --json` y reutilización de store. M16 publica el agregador
multiarch (`latest.json` firmado, snapshots inmutables) y `remote-flake`
`50210051238` (`FAILS=0 SKIPS=0`) valida agregador `e16c22a3…`, snapshots
`54c13c4d…`/`79f753bf…`, plantillas incluida `python`, lock remoto con
`narHash`, checks reales multiarch, recuperación histórica y actualización
independiente aarch64. B16: lote 1
(`catalog` `50201995056`, 39/39, 37 paths nuevos, tar 133) publicado por
`publish` `50203067239` (snapshot `1c80bd8e…`) y lote parcial 2
(`catalog` `50204757651`, 11/11, 9 paths nuevos) por `publish`
`50205254288` (snapshot `aa5b28c3…`), flake con **2466 paquetes expuestos**
y brecha regenerada: **598 gaps** (595 mismatch + 3 dep) en 15 lotes. Android
15 16 KiB: la APK oficial de Termux v0.118.3 no carga (`libtermux-bootstrap.so`
4 KiB, `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH`, upstream B22); el
fallback `ci/termux-16k-extract.sh` bajo `run-as` quedó verde en
`mode=smoke` `50205220141` (`FAILS=0`): `PAGE_SIZE=16384`, 1502 segmentos
ELF64 LOAD ≥16 KiB, `nix`/`nix-store` 2.36.0, prefetch local, `nix eval
1+1=2`, `builtins.storeDir` y flake search (SKIP honestos de cache/flake
remoto por red bloqueada al uid app); el flujo normal de Termux en 16 KiB
sigue pendiente upstream. Teléfono físico aarch64: desconectado por el
usuario; reanudar `dev/device-validate-m13.sh` al reconectar.

## M11 — lo verificado en el teléfono (2026-12-13/14)

- **Causa raíz**: `strace -f` en el dispositivo → `SIGSYS`,
  `si_syscall=__NR_openat2`, `si_code=SYS_SECCOMP`. El filtro de app **mata**
  en vez de devolver ENOSYS; Nix 2.36 solo caía al fallback con ENOSYS.
  Letales además: `fchmodat2`, `clone3`, `open_tree`, `move_mount`, landlock,
  `epoll_pwait2`, `io_uring_setup`, `rseq`, `futex_waitv`. Degradan:
  `close_range`, `statx`, `memfd_create`, `copy_file_range`, `membarrier`,
  `capget`, `renameat2`, `pidfd_open`. Sonda de regresión:
  `dev/device-syscall-probe.py`.
- **Corrección**: `packages/nix/0007-android-seccomp-syscalls.patch`
  (`__ANDROID__`: sin vías rápidas, fallbacks iterativos; wrappers del builder
  devuelven ENOSYS). `TERMUX_PKG_REVISION=2`. CI `build` verde en ambas
  arquitecturas; `.deb` `nix_2.36.0-2` publicado.
- **Bootstrap final `m11.2`** (Release, sha256 `7a7f5bce…`, manifiesto
  firmado): instalación por swap validada en el teléfono; prefijo Nix activo,
  `termux-nix` en PATH, `manager=nix`.
- **Matriz funcional** (`dev/device-validate-m11.sh`): `pkg update` con firma
  obligatoria, `hello`, `ripgrep`, `git`, `python`, `curl`, `openssl`, `7zip`,
  remove/reinstall/upgrade/rollback, GC real (`27 store paths deleted`) y lock
  tras SIGKILL: **FAILS=0** en la ronda final.
- **Defectos corregidos por la matriz**: lock huérfano tras SIGKILL (ahora
  `flock` + fallback PID), journal sin compactar (42k → ~4k líneas), `status`
  del bootstrap, `bin/termux-nix` ausente y doble activación por transacción.
- **Precondición de cache**: los cierres de los siete paquetes se copian con
  `require-sigs` desde la cache publicada en un store limpio (7/7).

## Lo que NO hay que repetir

- No volver a diagnosticar el `Bad system call` como SELinux, hardlinks o
  sandbox: es seccomp de app y está medido con `strace` (parche 0007).
- No actualizar los scripts del gestor copiándolos a `$PREFIX/nix/bin`:
  `sync_own_tools` los revierte desde el store path en cada transacción. La
  vía es el `termux-nix` del catálogo (ver B18, hoy abierto).
- No reutilizar un `--out-dir` de `build-cache.sh` entre ejecuciones (mezcla
  claves efímeras), ni elegir `.deb` por glob en el Release `nix-debs`: usar
  el `SHA256SUMS-<arch>` firmado.
- No ejecutar builds lentos en local: la política es CI. En el teléfono no se
  compila nada (solo diagnóstico y validación).
- No asumir hardlinks en Termux (EACCES medido en el teléfono).
- No asumir que `openat2`/`fchmodat2` devuelven ENOSYS en Android: matan.
- No reabrir `store-dir` (ADR-0003) ni la versión de Nix (ADR-0002).
- No ejecutar `nix build` en AVD con HTTP/2 hacia los assets grandes de
  GitHub: se cuelga sin progreso; usar `http2=false` más límites de conexión
  (`http-connections=4`, `max-substitution-jobs=4`) y `timeout -k`. El
  fallo de red de `publish` (`connection reset by peer`) es transitorio: el
  script ya reintenta y devuelve 75; no reconstruir el catálogo por eso.
- No confundir rutas del store bajo `$PREFIX/nix/store/...` con fugas del
  prefijo mutable en RUNPATH/shebangs (adaptador/validador S2).
- No asumir que los ficheros del store son escribibles: los conffiles se
  copian con `chmod u+w`; el staging de S2 se hace escribible antes de
  `patchelf`; el bootstrap en runner Linux usa
  `TERMUX_NIX_ACTIVATE_HOST_TOOLS=1` para no contaminar herramientas del host
  con `LD_LIBRARY_PATH=$PREFIX/lib`.
- Las aserciones de "sin .deb" deben comparar contra los `.deb` iniciales del
  bootstrap (las semillas ya los traen como inputSrcs históricos).

## Pendiente (siguiente hito sugerido)

1. **Teléfono físico aarch64**: reconectar (`tx status` sin dispositivo en
   esta sesión; el usuario lo desconecta a propósito) y reanudar
   `dev/device-validate-m13.sh --with-interrupt` (script con `printf`
   corregido en `118bd11`, log en `$HOME/m13-validate/validate.log`; la
   ejecución previa hizo `pkg update` y quedó en `pkg install hello`) con
   bootstrap `m18`/`m13`, más `dev/device-syscall-probe.py` y contraste de
   rendimiento físico. La validación 16 KiB real en teléfono aarch64 sigue
   pendiente.
2. **Android 15 / 16 KiB (B22)**: el bootstrap Nix ya está validado en AVD
   `google_apis_ps16k` bajo `run-as` (run `50205220141`, `FAILS=0`, smoke
   local sin red); la APK oficial Termux v0.118.3 sigue rota upstream
   (termux-app#5156). Cuando exista APK 16 KiB, probar el flujo normal
   `mode=smoke`/`mode=full` con `m18`; aarch64 real/16 KiB sigue pendiente.
3. **M15 siguiente**: añadir y validar plantillas/ejemplos Node, Rust, Go y
   Java (openjdk-17/21 ya publicados en el flake tras B16 lote 1); probar
   `nix flake check` con build de checks del catálogo completo; aarch64 real
   y teléfono.
4. **M14/S2**: ampliar canarios `path-adaptable`/`wrapper`, verificar zlib
   con evidencia P1 que clasifique `autonomous` y declarar cada `verified-s2`
   solo con evidencia y revisión crítica; sin reproducibilidad bit a bit
   prometida con `patchelf` host 0.18.0 vs `inputDrv` 0.19.3.
5. **M16**: añadir `git+https` explícito y auditoría de retención real de NAR
   (B14); el agregador remoto, pins, lockfiles, recuperación histórica y
   actualización independiente aarch64 ya están verdes (`50204027113`).
6. **Rendimiento**: objetivos aún no alcanzados: `nix profile add` 4.697 s
   (objetivo 1–3 s) y `pkg install` cold 6.565–8.202 s (objetivo 1–5 s);
   `pkg_upgrade_noop` 0.370 s y `activation_noop` 0.328 s ya cumplen.
   Candidatos: `plan`/`delta_scan` (~1 s cada uno) y `link` (~0.8–1.5 s).
7. **Catálogo/CI (B16)**: quedan 598 gaps (595 mismatch + 3 dep) en 15 lotes
   regenerados (`ci/catalog-batches-x86_64.tsv`, snapshot `aa5b28c3…`);
   seguir con los lotes, regenerar gaps tras cada publicación y vigilar
   B13/B14 (límites API/hosting); `octomap-static` no instalable sigue aparte.

## Validación en CI (M11b, decisión del usuario 2026-12-14)

Toda la validación va por **GitHub Actions con emulador Android**
(`.github/workflows/android-emulator.yml`): AVD x86_64 API 33 con KVM, APK
debug de Termux (`run-as`, uid de app), bootstrap extraído en el data dir y
scripts de `ci/` ejecutados dentro de Termux. No se usa DroidLoom ni Termux
Runtime.

- `mode=smoke` (run `49284041447`): `nix --version`, prefetch local, `copy`
  firmado de hello y `Hello, world!` -> **4/4 PASS**.
- `mode=seccomp` (run `49289696685`): rev.1 (sin parche) **sobrevive** en el
  AVD -> SKIP honesto; rev.2 PASS. El emulador no reproduce el seccomp del
  teléfono (B20); el SIGSYS se prueba en el teléfono.
- Trampas ya resueltas en el workflow: `adb` fuera de PATH, `ANDROID_AVD_HOME`
  al crear el AVD, `run-as` sin shell (todo en scripts, no `bash -c`),
  `libsqlite`/`curl` con `pkg`, mirror oficial fijo, `DEBIAN_FRONTEND=
  noninteractive` para el conffile de openssl, `PATH`/`TMPDIR`/rutas absolutas
  bajo `run-as`.

## Entorno de laboratorio

- `termux-runtime` (repo local `~/Develop/C/proot-termux/termux-runtime`,
  0.1.0): entornos `recipe-test` (x86_64) y `nix-port-aarch64`.
- DroidLoom disponible en este host (skill `droidloom-launch`).
- Artefactos de CI en `~/Develop/.tmp/termux-nix-build/artifacts-*`
  (temporales).
- Teléfono físico SM-G781U por ADB + `tx` (skill `termux-bridge`): **el
  usuario lo desconecta cuando lo usa**; las pruebas deben ser reanudables.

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

## Mapa de documentación

`RESEARCH.md` (evidencia) · `PLAN.md` (fases) · `ARCHITECTURE.md` (diseño
real) · `DEPENDENCIES.md` · `PACKAGE-CONVERSION.md` · `BOOTSTRAP-DESIGN.md` ·
`TESTING.md` + `docs/TESTING-RESULTS.md` · `PROGRESS.md` (bitácora) ·
`BLOCKERS.md` · `REPORT.md` · `docs/adr/` · `docs/ANDROID-CONSTRAINTS.md`
(mediciones en teléfono físico) · `docs/REMOTE-CACHE.md` ·
`docs/CI-PIPELINE.md` · `docs/DROIDLOOM-DIFFERENCES.md` ·
`docs/PATCHES.md` (0007) · `docs/PROOT-SANDBOX.md` ·
`docs/TERMUX-RUNTIME-FINDINGS.md` · `docs/TERMUX-PACKAGES-NOTES.md` ·
`docs/PROFILE-MIGRATION.md` · `docs/TERMUXPKGS.md` · `docs/S2-AUTONOMY.md` ·
`docs/COMPATIBILITY.md` · `docs/TESTING-MATRIX.md` · `docs/ANDROID-VALIDATION.md` ·
guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).

Pendiente (mantenimiento, no bloqueante):

- El propio Nix se actualiza publicando un bootstrap nuevo (no está en el
  catálogo de paquetes; el resto de dependencias sí se actualizan con
  `pkg upgrade`).
- Teléfono físico y aarch64 en dispositivo: **validado en M11** (esta sección es histórica); antes, por decisión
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
(entonces fuera de alcance; M11 lo validó); staging de scripts de mantenimiento (B5 v1).
La revalidación por el bump `apt-semantics-2` ya corrió en CI (catálogo
completo verde); el E2E con el bootstrap M10.1 final pasa 28/28 en
Termux Runtime y **26/26 en DroidLoom desde una instalación oficial
completamente limpia** (APT/DPKG verificados antes y después, cero
fallos, sin reparaciones manuales), con la Release `m10.1` verificada
byte a byte contra el artefacto probado. `octomap-static` queda
convertido pero no instalable: su dependencia `octomap (= 1.10.1)` no
existe en el índice actual (2.0.1); el gestor lo rechaza al instalar
con la violación explícita.

## M8 (cerrado) — activación S1 por generaciones y `pkg` nativo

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

Teléfono físico y aarch64 en dispositivo: **M11 lo validó**; históricamente fuera de alcance (se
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
3. Teléfono físico y aarch64 en dispositivo: **M11 lo validó**; históricamente fuera de alcance,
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
