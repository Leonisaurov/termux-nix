# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-18 (segunda tanda tras merge de `main`:
bootstrap definitivo **m18** x86_64 `397a4624…b004` / aarch64
`2d9bb67e…1094`; **teléfono físico aarch64 SM-G781U validado**
(`dev/device-validate-m13.sh --with-interrupt`, `FAILS=0`, 63 PASS, 1 SKIP;
benchmark físico `BENCH OK`); S2 con patchelf 0.19.3 fijado por sha256 y
`s2-ripgrep` `verified-s2` vigente x86_64 4 KiB (binding, P1 `50220527508`,
`s2-package` `50222568419`; `s2-zlib` `static:autonomous` pendiente P1);
M15 desde flake publicado con C/C++/Autotools/CMake/Meson/Python y
plantillas Rust/Go/Node/Java **validadas** en `mode=m15` `50229981149`
(`FAILS=0`, snapshot `01aca19b…`); M16 remoto **`remote-flake` `50219656058`
`FAILS=0 SKIPS=0`** (agregador `4ffa70a3…`, `ruff 0.17.7`/`0.17.8`,
`git+https`, auditoría de retención en job aparte); B16 segunda tanda con
lotes 1..10 publicados: **2869 expuestos, 195 gaps (todos mismatch, 0 dep), 6
lotes**, lote 10 `50231006292` publicado (`50232311147`, `748474fd…`); lotes restantes en cola; 16 KiB con fallback AVD validado y
APK master `e2b18af…`: smoke `50217694942` **`FAILS=0`** (`manual=0`),
`mode=full` `50218435443`/`50225103074` **69 PASS** A/B/C y kernel panic del
AVD ps16k en `nix flake check local trivial` (emulación); APK oficial v0.118.3
y aarch64 real 16 KiB pendientes upstream B22).

## Estado en una frase (M13–M16, 2026-12-18)

Sobre `main` (HEAD de la sesión, ver `git log -1`; bootstrap **m18**):
M13 está verificado en AVD (`mode=full` `50153305530`, incluida fase D) y
**en teléfono físico aarch64 SM-G781U** (Android 13 SDK 33, SELinux Enforcing
verificado por adb shell, Seccomp 2, PAGE_SIZE 4096): bootstrap m18 aarch64
`2d9bb67e…1094` instalado por swap firmado (prefijo anterior en `usr-n`, home
conservado); `dev/device-validate-m13.sh --with-interrupt` **`RESULTADO:
FAILS=0`** (63 PASS, 1 SKIP SELinux por permisos de app; log
`$HOME/m18-validate/validate-clean.log`) con pkg update/install/remove/
rollback, nix profile add/remove/rollback, pkg rollback ripgrep, upgrade
no-op, perfil alternativo, GC, `nix profile upgrade --all` compartido (rc=0,
sin actualizaciones pendientes), firmas de caché (`nix store verify
--sigs-needed 1` hello/ripgrep/jq), flake remoto `tarball+https` con `narHash`
y jq desde caché firmada, SIGKILL de `pkg install git` + recuperación y
`nix-store --verify --check-contents`; sonda syscall en
`$HOME/m18-syscall-probe.json`. Límite: la actualización real v1→v2 sobre
perfil compartido se verificó en AVD x86_64 (fase E `50153305530`); en
teléfono se repitió `nix profile upgrade --all` no-op.
Rendimiento AVD `mode=bench` `50194438466` (`BENCH OK`): `pkg_upgrade_noop`
0.370/0.386 s, `activation_noop` 0.328 s, `pkg_install_hello_cold` 8.202 s,
`pkg_install_ripgrep_cold` 6.565 s, `nix_profile_add_ripgrep` 4.697 s.
Benchmark físico m18 `BENCH OK`: `pkg_update` 5.119 s, `hello_cold` 27.446 s
(plan 8.276/delta_scan 8.307/link 4.744/compact 3.562), `ripgrep_cold`
25.740 s, `git_deps_cold` 26.050 s, `pkg_upgrade_noop` 2.459/2.434 s,
`resolve_flake_hello` 0.231 s, `pkg_reinstall_hello` 10.930 s,
`remove_ripgrep` 25.130 s, `ripgrep_warm` 25.684 s, `remove_hello` 24.319 s,
`pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s,
`activation_activate/noop` 1.540/1.539 s (`noop_check` 1.001/0.998 s),
`nix_store_gc` 0.596 s; el teléfono ejecuta scripts del bootstrap m18 (sin
optimizaciones de `5731c56`) y es más lento que AVD x86_64.
S2: **`s2-ripgrep` es `verified-s2` vigente solo en x86_64 4 KiB**, con
binding completo verificado (`5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
`narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
`recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, scripts y
patchelf 0.19.3 `38861b17…`/`3acab15a…`). Evidencia: build reproducible
`50218401752` (dos builds sin sustitución), P1 publicado `50220527508`
(`FAILS=0`: `termux#s2-ripgrep`, eval/build, `rg` en `env -i`, refs/cierre
sin `.deb`, firma `--sigs-needed 1`, perfil alt/rollback/remove, GC root,
`$PREFIX`/store intactos; además `termux#s2-zlib` en perfil alterno gen2) y
`s2-package` `50222568419` success (`autonomy=verified-s2`,
`bindingMatches=true`, `bindingMismatches=[]`; cache S2 x86_64 4509/aarch64
4775 narinfos); snapshot `01aca19b…` incluye `verified-s2`; crítico modo B
aprobó con condiciones y tests actualizados. Histórico `50197791076` quedó
invalidado por patchelf/cambio de receta. `s2-zlib` sigue `verified:false`
(`static:autonomous`), pendiente P1 funcional específico y binding/review; su
run `50217416621` falló solo por exigir `path-adaptable` (corregido).
M15 valida **exclusivamente el flake publicado** (`mode=m15` `50198793747`,
`50202722848`, `50209211898` y **`50229981149` success `FAILS=0`**, snapshot
`01aca19b…`, `termuxpkgsSha256=06b47de1…`): C/C++/Autotools/CMake/Meson/
Python y Rust/Cargo, Go (uuid v1.6.0, CGO_ENABLED=1), Node.js (ms 2.1.3
base64/wrapper) y Java/OpenJDK 21 y 17 reales con verificación ELF/RUNPATH/
wrapper y sin `.deb` nuevos; `npm` SKIP honesto. M16: **`remote-flake`
`50219656058` `FAILS=0 SKIPS=0`** (agregador `4ffa70a3…`, snapshots
`88fec2b9…`/`79f753bf…`, coherencia, `git+https://github.com/NixOS/templates`,
par `ruff 0.17.7` (`b2f77fbf…`)/`0.17.8`, snapshot firmado/índice archivado,
actualización independiente aarch64 y auditoría de retención en job aparte);
`50210051238` es histórico previo; B13/B14 siguen abiertos como
infraestructura (sin GC automático de NAR huérfanos).
B16: segunda tanda con lotes 1..10 publicados (40/40 cada uno; lote 1
`50213437952` 34 paths nuevos, lotes 2..10 40 paths nuevos; snapshots
`97b47953…`→`5faa98d4…`→`88fec2b9…`→`3d749964…`→`b0a13160…`→`f03a687d…`→
`50288166…`→`79af581e…`→`709453f2…`→`748474fd…`); **2869 expuestos, 195 gaps (todos
mismatch, 0 dep), 5 lotes** (`2f57f1c`, `ci/catalog-batches-x86_64.tsv`);
lote 10 `50231006292` **publicado** (`publish` `50232311147`, snapshot `748474fd…`); lotes restantes en cola (sin resultado declarado); snapshot aarch64
`1773173c…` (`publish` `50230012487`) con nuevas plantillas/S2. Histórico:
2466/598/15, 2549/515/13, 2589/475/12 y 2410/654/17. Android 15 16 KiB: APK oficial v0.118.3 rota upstream (B22); fallback
`run-as` `50205220141` (`FAILS=0`); APK master `e2b18af…` build/verify
`50216747519` y smoke **`50217694942` success `FAILS=0`** (`PAGE_SIZE=16384`,
`manual=0`, Nix 2.36, prefetch local, copy firmado hello/cache y ejecución,
flake search); `mode=full` master `50218435443`/`50225103074`: 69 PASS
Fases A/B/C y luego kernel panic/reboot del AVD ps16k justo en `nix flake
check local trivial` (limitación de emulación, no FAIL de aserción);
`50219448508` HTTP 429 Maven Central (Gradle, externo); no se declara PASS
del `mode=full` completo en 16 KiB ni del flujo con APK oficial.

## Estado vigente (corte 2026-12-18, bootstrap m18)

Evidencia exacta por capacidad (detalle, límites y procedimiento en los
documentos enlazados):

| Capacidad | Estado | Evidencia (run / snapshot) | Documento |
| --- | --- | --- | --- |
| Bootstrap m18 y prefijo / rendimiento | Validado AVD x86_64 y teléfono aarch64 m18 | m18 x86_64 `397a4624…b004` / aarch64 `2d9bb67e…1094`; AVD `mode=full` `50153305530` `FAILS=0`; AVD `mode=bench` `50194438466` `BENCH OK` (0.370/0.386 s noop; 8.202 hello; 6.565 ripgrep; 4.697 profile add); teléfono `dev/device-validate-m13.sh --with-interrupt` `FAILS=0` (63 PASS, 1 SKIP; log `$HOME/m18-validate/validate-clean.log`); benchmark físico `BENCH OK` (más lento; scripts m18 sin `5731c56`) | `docs/ANDROID-VALIDATION.md`, `docs/TESTING-RESULTS.md` |
| S2 P1 / `verified-s2` | **`s2-ripgrep` `verified-s2` vigente x86_64 4 KiB**; `s2-zlib` `static:autonomous` pendiente P1; aarch64/16 KiB en AVD y S2-zlib P1/M15/16 KiB en teléfono pendientes (base M13/m18 del teléfono validada) | Binding `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`, `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`, `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, patchelf 0.19.3 `38861b17…`/`3acab15a…`; build `50218401752`, P1 `50220527508` `FAILS=0`, `s2-package` `50222568419` success (`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]`; cache x86_64 4509/aarch64 4775 narinfos); snapshot `01aca19b…`; crítico modo B aprobó con condiciones. Histórico `50197791076` invalidado por patchelf/cambio de receta; `s2-zlib` run `50217416621` falló solo por exigir `path-adaptable` (corregido) | `docs/S2-AUTONOMY.md`, `docs/S2-PACKAGES.md`, `s2/packages.json` |
| M15 `termuxpkgs` / flake publicado | Validado AVD x86_64 incluido Rust/Go/Node/Java; M15/16 KiB en teléfono y aarch64 en AVD pendientes | `mode=m15` `50198793747`/`50202722848`/`50209211898`/`50229981149` `FAILS=0`: C/C++/Autotools/CMake/Meson/Python y Rust/Cargo, Go (uuid v1.6.0, CGO_ENABLED=1), Node.js (ms 2.1.3 base64/wrapper) y Java/OpenJDK 21 y 17 reales; snapshot `01aca19b…`, `termuxpkgsSha256=06b47de1…`; `npm` SKIP honesto; diagnósticos `50226431261`/`50228247668` históricos | `docs/TERMUXPKGS.md`, `docs/FLAKE-DESIGN.md` |
| M16 flake remoto oficial multiarch + B13/B14 | **Verde en CI**; B13/B14 abiertos como infraestructura | `remote-flake` **`50219656058` `FAILS=0 SKIPS=0`**: agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`, coherencia, `git+https://github.com/NixOS/templates`, par `ruff 0.17.7` (`b2f77fbf…`)/`0.17.8`, snapshot firmado/índice archivado, actualización independiente aarch64 y auditoría de retención en job aparte; `50210051238` histórico previo | `docs/REMOTE-FLAKE.md`, `BLOCKERS.md` B13/B14 |
| Android 15 / 16 KiB | Fallback AVD validado; APK master smoke verde y full 69 PASS con kernel panic de emulación; APK oficial pendiente upstream (B22) | fallback `mode=smoke` `50205220141` `FAILS=0`; APK master `e2b18af…` build/verify `50216747519`, smoke **`50217694942` success `FAILS=0`** (`PAGE_SIZE=16384`, `manual=0`, Nix 2.36, prefetch local, copy firmado hello/cache y ejecución, flake search); `mode=full` master `50218435443`/`50225103074`: 69 PASS A/B/C y kernel panic/reboot AVD ps16k en `nix flake check local trivial` (emulación, no FAIL de aserción); `50219448508` HTTP 429 Maven Central (externo); no PASS del full completo ni APK oficial | `BLOCKERS.md` B22, `docs/ANDROID-VALIDATION.md` |
| Catálogo/CI B16 | Lotes 1..10 publicados: 2869 expuestos, 195 gaps (todos mismatch, 0 dep), 5 lotes; lote 10 `50231006292` publicado (`50232311147`, `748474fd…`); TSV regenerado `2f57f1c`; lotes restantes en cola | Lotes 40/40: 1 `50213437952` (34 paths)→`97b47953…`, 2 `50215390219`→`5faa98d4…`, 3 `50216959137`→`88fec2b9…`, 4 `50218871516`→`3d749964…`, 5 `50221739143`→`b0a13160…`, 6 `50223496520`→`f03a687d…`, 7 `50225721953`→`50288166…`, 8 `50227349098`→`79af581e…`, 9 `50229080290`→`709453f2…`; `2f57f1c`, `ci/catalog-batches-x86_64.tsv`; snapshot aarch64 `1773173c…` (`publish` `50230012487`). Histórico: 2549/515/13, 2589/475/12, 2466/598/15 y 2410/654/17 | `docs/CATALOG-SYNC.md`, `BLOCKERS.md` B16 |
| Teléfono físico aarch64 (SM-G781U) | **Validado m18**; límite real v1→v2 compartido en AVD | Android 13 SDK 33, aarch64, SELinux Enforcing (adb shell), Seccomp 2, PAGE_SIZE 4096; bootstrap m18 aarch64 `2d9bb67e…1094` swap firmado (prefijo previo `usr-n`, home conservado); `FAILS=0` (63 PASS, 1 SKIP SELinux; `$HOME/m18-validate/validate-clean.log`); sonda `$HOME/m18-syscall-probe.json`; upgrade real v1→v2 solo AVD `50153305530`, teléfono `nix profile upgrade --all` no-op | `docs/ANDROID-VALIDATION.md`, `docs/TESTING-RESULTS.md`, `docs/TESTING-MATRIX.md` P0-12 |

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

## Pendiente (priorizado; corte 2026-12-18, segunda tanda)

1. **B16 (catálogo x86_64)**: lotes 1..10 publicados (40/40 cada uno);
   **2869 expuestos, 195 gaps (todos mismatch, 0 dep), 5 lotes**
   (`2f57f1c`, `ci/catalog-batches-x86_64.tsv`); lote 10 `50231006292`
   publicado (`publish` `50232311147`, snapshot `748474fd…`) y lotes
   restantes en cola (batch2 `50232435481` catalog success/publish
   `50233745634` success; siguiente `50234397855` en curso; sin resultado
   declarado). Snapshot aarch64 `1773173c…` (`publish` `50230012487`) con
   nuevas plantillas/S2. Seguir con los lotes, regenerar gaps tras cada
   publicación; vigilar B13/B14/B19; `octomap-static` no instalable aparte.
2. **Android 15 / 16 KiB (B22)**: fallback `run-as` validado
   (`50205220141`, `FAILS=0`). APK master `e2b18af…`: smoke `50217694942`
   **success `FAILS=0`** (`PAGE_SIZE=16384`, `manual=0`, Nix 2.36, prefetch
   local, copy firmado hello/cache y ejecución, flake search); `mode=full`
   `50218435443`/`50225103074`: 69 PASS A/B/C y kernel panic/reboot AVD ps16k
   en `nix flake check local trivial` (emulación, no FAIL de aserción);
   `50219448508` HTTP 429 Maven Central (externo). La APK oficial v0.118.3 y
   aarch64 real 16 KiB siguen pendientes upstream (termux-app#5156); no se
   declara PASS del `mode=full` completo.
3. **S2**: `s2-ripgrep` es `verified-s2` vigente x86_64 4 KiB (binding
   `5l6kwj5i…`, P1 `50220527508`, build `50218401752`, `s2-package`
   `50222568419` success, snapshot `01aca19b…`); queda `s2-zlib` P1 funcional
   específico publicado y binding/review (`verified:false`,
   `static:autonomous`; run `50217416621` falló solo por exigir
   `path-adaptable`, corregido); aarch64/16 KiB y M15/S2-zlib P1/16 KiB en teléfono
   pendientes; sin conversión masiva S1→S2.
4. **M15 / plantillas**: Rust/Go/Node/Java/OpenJDK 21 y 17 **validadas** en
   `mode=m15` `50229981149` `FAILS=0` (snapshot `01aca19b…`,
   `termuxpkgsSha256=06b47de1…`, `npm` SKIP honesto); quedan M15/16 KiB en
   teléfono, aarch64 en AVD y build de checks del catálogo completo.
5. **M16 remoto / B13-B14**: **`remote-flake` `50219656058` `FAILS=0
   SKIPS=0`** con agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`,
   `git+https://github.com/NixOS/templates`, par `ruff 0.17.7`/`0.17.8`,
   snapshot firmado/índice archivado y auditoría de retención en job aparte;
   B13/B14 siguen abiertos como infraestructura (sin borrado físico automático
   de NAR huérfanos); validar agregador en AVD/teléfono pendiente.
6. **Rendimiento**: AVD `50194438466` mantiene `pkg_upgrade_noop`
   0.370/0.386 s y `activation_noop` 0.328 s; benchmark físico m18
   `BENCH OK` es más lento (teléfono ejecuta scripts del bootstrap m18 sin
   optimizaciones de `5731c56`): `pkg_update` 5.119 s, `hello_cold` 27.446 s
   (plan 8.276/delta_scan 8.307/link 4.744/compact 3.562), `ripgrep_cold`
   25.740 s, `pkg_upgrade_noop` 2.459/2.434 s, `resolve_flake_hello` 0.231 s,
   `pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s,
   `activation_activate/noop` 1.540/1.539 s, `nix_store_gc` 0.596 s.
   Siguen por encima del objetivo `pkg install` cold y `nix profile add`;
   los scripts nuevos (`5731c56`) aún no están en el binario m18 del teléfono.
7. **Teléfono físico**: **validado m18** (`FAILS=0`, 63 PASS, 1 SKIP; log
   `$HOME/m18-validate/validate-clean.log`; sonda
   `$HOME/m18-syscall-probe.json`); el dispositivo sigue siendo compartido y
   el usuario lo desconecta a propósito. Límite: la actualización real v1→v2
   sobre perfil compartido se verificó en AVD x86_64 (fase E `50153305530`);
   en teléfono se repitió `nix profile upgrade --all` no-op. M15/S2-zlib P1/16 KiB
   real en teléfono quedan pendientes.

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
`docs/S2-PACKAGES.md` · `docs/REMOTE-FLAKE.md` · `docs/CATALOG-SYNC.md` ·
`docs/FLAKE-DESIGN.md` · `docs/COMPATIBILITY.md` ·
`docs/TESTING-MATRIX.md` · `docs/ANDROID-VALIDATION.md` · `docs/ACTIVATION-DESIGN.md` ·
guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).

Pendiente (mantenimiento, no bloqueante):

- El propio Nix se actualiza publicando un bootstrap nuevo (no está en el
  catálogo de paquetes; el resto de dependencias sí se actualizan con
  `pkg upgrade`).
- Teléfono físico aarch64: M11 validó bootstrap/parche 0007 y la
  revalidación M13/m18 se ejecutó en 2026-12-18 (`dev/device-validate-m13.sh
  --with-interrupt`, `FAILS=0`, 63 PASS, 1 SKIP SELinux; log
  `$HOME/m18-validate/validate-clean.log`; sonda
  `$HOME/m18-syscall-probe.json`). El usuario lo desconecta a propósito; no es
  «fuera de alcance», es prioritario (`AGENTS.md`;
  `docs/ANDROID-VALIDATION.md`). Límite: la actualización real v1→v2 sobre
  perfil compartido solo se verificó en AVD x86_64; M15/S2-zlib P1/16 KiB en
  teléfono pendientes. Ver `docs/DROIDLOOM-DIFFERENCES.md` para lo que
  DroidLoom no ejercita (SELinux, hardlinks, namespaces).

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

Pendiente (mantenimiento): staging de scripts de mantenimiento (B5 v1) y
M15/S2-zlib P1/16 KiB en teléfono físico (la matriz base M13/m18 del teléfono ya se
validó el 2026-12-18, `FAILS=0`; no bloqueante para CI AVD).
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

Teléfono físico aarch64: M11 validó bootstrap/parche 0007 y M13/m18 se
revalidó el 2026-12-18 (`dev/device-validate-m13.sh --with-interrupt`,
`FAILS=0`, log `$HOME/m18-validate/validate-clean.log`; límite: upgrade real
v1→v2 sobre perfil compartido solo en AVD x86_64; el usuario lo desconecta a
propósito). Releases sí está en alcance.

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
3. Teléfono físico aarch64: **M11 validó bootstrap/parche 0007 y M13/m18 se
   revalidó el 2026-12-18** (`dev/device-validate-m13.sh --with-interrupt`,
   `FAILS=0`, 63 PASS, 1 SKIP; log `$HOME/m18-validate/validate-clean.log`);
   el usuario lo desconecta al usarlo; M15/S2-zlib P1/16 KiB en teléfono pendientes.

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
`docs/TERMUX-PACKAGES-NOTES.md` · `docs/S2-AUTONOMY.md` · `docs/S2-PACKAGES.md` ·
`docs/REMOTE-FLAKE.md` · `docs/CATALOG-SYNC.md` · `docs/TERMUXPKGS.md` ·
`docs/COMPATIBILITY.md` · `docs/TESTING-MATRIX.md` · `docs/ANDROID-VALIDATION.md` ·
guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).
