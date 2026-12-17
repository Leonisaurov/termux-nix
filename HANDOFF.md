# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-17 (2ª sesión: activación incremental
`delta_scan`/`unlink` en Python, conffiles por paquete y escribibles, S2
clasificación real + adaptador/P1 en AVD, M15 con `appendContext`/`inputDrvs`
y toolchain declarativo validado en AVD, M16 comandos de flake/lockfiles +
publish robusto/idempotente, fixtures M13 v1→v2/concurrencia/GC, cli-compat
y publicación de snapshots `b2f77fbf…`/`2e9553ba…`).

## Estado en una frase (M13–M16)

Sobre `main` (último commit de código `a52e715`; docs posteriores): `pkg` y `nix profile` comparten perfil/generación
(M13 validado en AVD x86_64 `mode=full` runs `49985348325`, `50008970975` y
`50153305530` con `FAILS=0`, incluida fase D de fixture v1→v2, conffiles,
migración legacy, GC y concurrencia); la activación tiene fast path Python y
`mode=bench` `50147135411` mide `activation_activate` 2.39 s, `delta_scan`
1.17–1.33 s, `unlink` 0.21–0.23 s, `pkg_install_ripgrep_cold` 8.27 s,
`pkg_rollback` 4.07 s, `nix_profile_add_ripgrep` 3.98 s. M14 tiene
clasificador fail-closed de symlinks, adaptador determinista S2, clasificación
real de 13 canarios en CI (`50139759319`; 0 autonomous, 2 path-adaptable
ripgrep/zlib, 6 rebuild-required, 5 special) y P1 parcial en AVD con ripgrep
adaptado, `env -i`, snapshot de `$PREFIX` y GC (run `50154588355`); sin
`verified-s2`. M15: `gen-flake.py` emite contexto `appendContext`
(`inputDrvs` reales, run `50154723369` eval-smoke) y `termuxpkgs` resuelve
toolchain/sysroot/resource/libc++ declarativamente sin prefetch manual en AVD
(`mode=m15` run `50154403273`, `FAILS=0`: C, C++, biblioteca dinámica,
configure/Makefile, `nix develop`; CMake/Meson SKIP por paquetes ausentes del
catálogo publicado). M16: `flake-commands`/`flake-remote`/`cli-compat` verdes
en CI (`50139759319`, `50154723369`; 54 PASS/2 SKIP CLI), publish con
reintentos/rc=75 y snapshot idempotente (`50142857003`, `50145382778`), docs
de retención; falta el flake agregador remoto multiarch. `publish-cache.sh`
y los workflows están cableados; bootstrap `m13` reconstruido con
`ce16af8f…` (x86_64) y `635adb06…` (aarch64).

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

1. **Teléfono físico aarch64**: ejecutar `dev/device-validate-m13.sh`
   (reanudable, `setsid`, log en disco; no había dispositivo conectado por
   `tx` en esta sesión) con bootstrap `m13` y validar SELinux/seccomp reales,
   instalación/upgrade/rollback/GC y `dev/device-syscall-probe.py`.
2. **M15 siguiente**: CMake/Meson/Ninja reales cuando el catálogo publique
   esos paquetes; `nix flake check` con build de checks del catálogo;
   aarch64 real (bootstrap `635adb06…`) y Android 15+ 16 KiB.
3. **M14/S2**: extender P1 a dos versiones reales en entorno aislado,
   adaptar/verificar más canarios `path-adaptable`/`wrapper` y declarar
   `verified-s2` solo con evidencia P1 y revisión.
4. **M16**: flake agregador remoto multiarch con snapshots inmutables y
   `narHash`; lockfiles de proyecto contra snapshots publicados; auditar
   retención real de NAR (B14).
5. **Rendimiento**: atacar `pkg_upgrade_noop` (~22 s de plan) y
   `maint_pre`/`maint_post` de `pkg_install_hello_cold` (~16.7 s) si se
   busca instalación <10 s uniforme; `delta_scan`/`unlink` ya están ~1.3 s.
6. **Catálogo/CI**: sincronizar x86_64 pendiente (B16, ~1200 paquetes) por
   lotes focalizados; B18 verificado en código/run aarch64 `50033360224` y
   own-cache nuevos `50141910958`/`50152464626` (actualizar `BLOCKERS.md`);
   B13/B14 (límites API/hosting) siguen abiertos.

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
