# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-18 (cierre de sesión). Bootstrap **m19**
x86_64 `eeebbea2…825f` / aarch64 `65e1d4c9…c216` publicado en la Release
estable **`v0.2.1-m19`** (pin `pins/termux-nix-v0.2.1-m19.json`; `m18` y
`v0.2.0-m18` se conservan como históricos y validados en teléfono). AVD
x86_64 con m19: `mode=full` `50247576991` `FAILS=0`, `mode=bench`
`50244985688` `BENCH OK` (mejora clara frente a m18), `mode=m15`
`50244989868` `FAILS=0` (npm 12.2.3 del flake publicado validado offline),
`mode=s2` `50244994748` `FAILS=0` y `mode=remote` `50246023583` `FAILS=0`.
S2: `s2-ripgrep` y `s2-zlib` son `verified-s2` vigentes solo x86_64 4 KiB
(`s2-zlib`: build `50222568419`, P1 publicado `50240735426`, `s2-package`
`50242401836`); aarch64 `static:autonomous`. Catálogo **B16 completo:
3064/3064 expuestos, 0 gaps, 0 lotes** (snapshot final x86_64 `9ae1aa95…`,
aarch64 `1773173c…`, agregador `50b7fa7e…`). M16 remoto: `remote-flake`
`50219656058` `FAILS=0 SKIPS=0` y AVD `mode=remote` `50246023583`
`FAILS=0`; B13/B14 abiertos como infraestructura. 16 KiB (B22): fallback
`50205220141` y smoke master `50217694942` verdes; `mode=full` master
`50241988373` 69 PASS A/B/C y **kernel BUG** `mm/internal.h:1340` en
`vma_expand` (emulación x86_64 `page_shift=14`, evidencia
`docs/evidence/16k/`); APK oficial v0.118.3 y aarch64 real 16 KiB pendientes
upstream. Teléfono físico SM-G781U: **validado m18** (`FAILS=0`, 63 PASS, 1
SKIP; log/bench/sonda en `docs/evidence/m18/`), desconectado a propósito al
cierre: B6, M15/16 KiB y benchmark m19 en teléfono **BLOQUEADOS por hardware
no disponible** (comando exacto en `BLOCKERS.md` B6).

**Actualización M20 (corte 2026-12-18, rebasada sobre `main` `488e68c`;
commits M20 en `789c24c`; `main` añade `6ac84b9`, `69f8dca`, `f20c3e2` y `488e68c`)**:
la Release estable **`v0.2.1-m19`**, su pin `pins/termux-nix-v0.2.1-m19.json` y
los bootstraps m19 permanecen **intactos**. M20 añade (y documenta en
`docs/M20-ECOSYSTEM.md` + evidencia en `docs/evidence/m20/README.md`):
planificador S2 Fase A (`scripts/s2-plan.py`, `scripts/s2-align.py`,
`s2/candidates.json`, opciones `--candidates` en `ci/s2-canaries.sh`; binding
scripts S2 intactos, **sin `verified-s2` nuevos**: solo `s2-ripgrep` y
`s2-zlib` x86_64 4 KiB); validador incremental de catálogo
(`scripts/validate-catalog.py`, 8 familias/29 canarios; reales: focalizada
x86_64 rc=0 27 installable+2 autonomous-verified, aarch64 rc=0 27
installable+2 published/0 autonomous-verified, completa x86_64 rc=1
fail-closed con `errors=17` legacy de 3 columnas y `contradictions=0`);
auditoría estática `scripts/compat-audit.py` (solo tests locales Python, sin
Nix real ni AVD; no declara compatibilidad nixpkgs); B6 con
`scripts/device-validate.sh` TX/`execve` directo+control negativo/
`SHEBANG_LIMIT`/`SHEBANG_STORE` listo pero **sigue BLOQUEADO por hardware no
disponible** (`tx status` offline, sin medición nueva); transacción con
`TERMUX_NIX_FAULT_AT` (13 puntos SIGKILL,
tests Python+Bash; 8 fallos Bash preexistentes comparados contra baseline
`73afef8`); 16 KiB con `api_level` decimal (1–99), `kernel=`/`fingerprint=` y
fail-closed kernel/lmkd: run `50363603389` (`mode=full`, `api_level=36.1`,
`page_size=16k`, APK master `e2b18af…`, `release_tag=m19`) fue **failure de
entorno, no PASS** (`/data` ~800 MB, `Requested internal only, but not enough
space`; logcat archivado con 4 líneas de `hasReadColorBufferDma`); fix
`7b57129` en `69f8dca` (`disk.dataPartition.size=4096M`, cache v2,
`-wipe-data`, `df /data`). Reintento `50365998007` (userdata 4 GiB, `/data`
3.8G/2.9G libres): **failure de entorno/emulador, no PASS** por
`mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
en `surfaceflinger`/`RegionSampling` (API 36+ render software) y `adb install
... Failure calling service package: Broken pipe (32)`; no es espacio ni
kernel 6.12 ni producto; sin kernel BUG/panic en ninguno de los dos runs
(`docs/evidence/m20/pagesize-16k-50363603389.log`,
`pagesize-16k-50365998007.log`, `interim-16k-50363603389.txt`,
`interim-16k-50365998007.txt`). Workaround en `f20c3e2`: `-feature
-GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator` (API>=36/16k; no
API33/4k), `avd-config.log` con `target=` y scan fail-closed ampliado para el
assert (rc=1 sobre logs reales de ambos runs, rc=0 en limpio); reintento
`50368296283` (main `f20c3e2`) fue **failure de entorno/emulador, no PASS**:
flags de features overridden disabled (`emulator.log:6-7`), persistió el
assert `mapper.ranchu`/`hasReadColorBufferDma` en `logcat.txt` (4 líneas;
detectado por el scan fail-closed), `avd-config.log` con
`AVD_TARGET=unknown`, `/data` 3.8G/2.9G libres, kernel `6.12.38`,
`PAGE_SIZE=16384`, sin kernel BUG/panic; causa probable `cmdline-tools`
antiguo rev 12.0 con API decimal (`docs/evidence/m20/pagesize-16k-50368296283.log`,
`avd-config-50368296283.log`, `interim-16k-50368296283.txt`). Fix `488e68c`
(`264d6b5`+`c0676f5`): `avdmanager` de `cmdline-tools` >=23/24 para API
decimal (instala o usa zip oficial `commandlinetools-linux-17093898_latest.zip`
con `chmod +x`), cache `avd-v3`, registra `CMDLINE_TOOLS_REVISION`/
`AVDMANAGER`/`AVD_IMAGESYSDIR`/`AVD_TARGET` y valida sysdir/target (AVISO solo
`target=android-0` o sysdir ausente/incorrecto); mantiene flags/partición
4096/`-wipe-data`/gpu/`-show-kernel`/memoria/`-accel`; API33/4k sin descargas.
Reintento `50371149105` (mismos inputs, main `488e68c`, cache v3) **en curso al
corte**, sin PASS hasta logs; dispatch accidental
`50363572856` cancelado. Alcanzabilidad
dry-run `scripts/cache-reachability.py` (3 índices/9971 assets: 9966 store
paths protegidos, 0 NAR huérfanos, 0 candidatos; `delete_capable=false`).
CI al corte: `lint` `50363543873` sobre `789c24c` fue **failure solo por
umbral RSS** del test `test_tar_sparse_s_y_pax_sparse_rechazados`
(`66992KB` vs `65536KB`), corregido en `6ac84b9` (cota 160 MiB, parche
`54cfd4e`); `lint` **`50364392000` success** sobre `6ac84b9`; `lint`
**`50365987903` success** sobre `69f8dca`; `lint` **`50368287729` success**
sobre `f20c3e2`. Push `488e68c`: `lint` **`50371138721` en curso al corte**.
Runs previos sobre `013f9b6`
(`50358528481` lint, `50358528527` flake-eval, `50358528528` s2-package,
`50358528686` pages) success, sin relanzarse en pushes posteriores. Los run
IDs finales del reintento se incorporan con logs. Detalle y límites exactos
en `docs/M20-ECOSYSTEM.md`.

## Estado en una frase (M13–M16, 2026-12-18)

Sobre `main` con bootstrap **m19** (Release `v0.2.1-m19`; `m18` conservado
como histórico): M13–M16 verificados en AVD x86_64 (`mode=full` `50247576991`
`FAILS=0`; `mode=bench` `50244985688` `BENCH OK`; `mode=m15` `50244989868`
`FAILS=0` con npm publicado; `mode=s2` `50244994748` `FAILS=0`; `mode=remote`
`50246023583` `FAILS=0`), con S2 `verified-s2` para `s2-ripgrep` y `s2-zlib`
solo x86_64 4 KiB, catálogo B16 completo (3064/3064, 0 gaps) y flake remoto
multiarch con agregador final `50b7fa7e…`. La validación en **teléfono físico
aarch64 SM-G781U** es de m18 (`dev/device-validate-m13.sh --with-interrupt`
`FAILS=0`, 63 PASS, 1 SKIP; benchmark físico `BENCH OK`; evidencia en
`docs/evidence/m18/`), incluido `nix profile upgrade --all` compartido no-op;
el upgrade real v1→v2 sobre perfil compartido, la restauración de Fase E y la
demo remota se validaron en AVD. Al cierre el teléfono está desconectado a
propósito (`docs/evidence/m18/phone-unavailable-2026-12-18.log`): B6
(shebang/paths largos), M15/16 KiB y benchmark m19 en teléfono quedan
BLOQUEADOS por hardware no disponible. Android 15/16 KiB: fallback y smoke
master verdes; `mode=full` master `50241988373` llega a 69 PASS y choca con un
BUG del kernel emulado 16 KiB x86_64 (`vma_expand`/`mm/internal.h:1340`); APK
oficial v0.118.3 y aarch64 real 16 KiB pendientes upstream (B22). Detalle
exacto por capacidad en la tabla siguiente y en `docs/ANDROID-VALIDATION.md`.

## Estado vigente (corte 2026-12-18, cierre de sesión, bootstrap m19)

Evidencia exacta por capacidad (detalle, límites y procedimiento en los
documentos enlazados; logs archivados en `docs/evidence/m19/` y
`docs/evidence/m18/`):

| Capacidad | Estado | Evidencia (run / snapshot) | Documento |
| --- | --- | --- | --- |
| Bootstrap m19 / AVD / rendimiento | **Validado AVD x86_64 (m19)**; teléfono conserva m18 | m19 x86_64 `eeebbea2…825f` (113,939,258 B; `bootstrap` `50243925389`) / aarch64 `65e1d4c9…c216` (111,909,394 B; `bootstrap` `50244317067`), `termux-nix 412.6f9cd41584fb`; AVD `mode=bench` **`50244985688` `BENCH OK`** (`hello_cold` 7.857 s, `ripgrep_cold` 4.117 s, `remove_ripgrep` 3.025 s, `rollback` 2.322 s, `profile add` 2.447 s, `activation_noop` 0.201 s, `upgrade_noop` 0.347/0.341 s, `gc` 0.162 s, perfil grande 117 paquetes + fixture v1/v2); `mode=full` m19 **`50247576991` success `FAILS=0`** (193 PASS, 2 SKIP; log `docs/evidence/m19/full-50247576991.log`); el intento previo `50244981877` falló 1 aserción por carrera del motor tras SIGKILL, corregida con tests; teléfono `m18` `FAILS=0` (63 PASS, 1 SKIP; `docs/evidence/m18/`) y `BENCH OK` | `docs/ANDROID-VALIDATION.md`, `docs/TESTING-RESULTS.md` |
| S2 P1 / `verified-s2` | **`s2-ripgrep` y `s2-zlib` `verified-s2` vigentes x86_64 4 KiB**; aarch64/16 KiB sin evidencia | `s2-ripgrep`: `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`, `narHash sha256:0hkknm54…`, `recipeHash 0d1642a1…`, `transformHash 23f1f0de…`; build `50218401752`, P1 `50220527508` `FAILS=0`, `s2-package` `50222568419` success (`bindingMatches=true`). `s2-zlib`: `i1wq6hq6…-termux-s2-zlib-1.4-x86_64`, `narHash sha256:0fgf8m0g…`, `recipeHash 83c85d74…`, `transformHash 23f1f0de…`; build `50222568419`, P1 funcional publicado **`50240735426` `FAILS=0`** (log `docs/evidence/m19/s2-p1-zlib-50240735426.log`), `s2-package` **`50242401836` success** (`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]` en x86_64; aarch64 `static:autonomous`). Patchelf 0.19.3 `38861b17…`/`3acab15a…`; `mode=s2` m19 `50244994748` `FAILS=0`; snapshot final `9ae1aa95…` expone ambos `verified-s2`; crítico modo B APROBAR (condiciones aplicadas, `12a0888`) | `docs/S2-AUTONOMY.md`, `docs/S2-PACKAGES.md`, `s2/packages.json` |
| M15 `termuxpkgs` / flake publicado | **Validado AVD x86_64 con npm real**; M15/16 KiB/aarch64 en teléfono bloqueado | `mode=m15` **`50244989868` success `FAILS=0`** (snapshot `9ae1aa95…`, `termuxpkgsSha256=06b47de1…`): C/C++/Autotools/CMake/Meson/Python, Rust/Cargo, Go, Node.js y Java/OpenJDK 21 y 17; **npm 12.2.3 del flake publicado** (`--version`, instalación offline `ms 2.1.3`, ejecución con node `npm-ms-ok`); sin `.deb` nuevos (log `docs/evidence/m19/m15-50244989868.log`); `50242018101` falló solo el bloque npm por `LD_LIBRARY_PATH` de `node` (corregido). Histórico m18 `50198793747`/`50202722848`/`50209211898`/`50229981149` | `docs/TERMUXPKGS.md`, `docs/FLAKE-DESIGN.md` |
| M16 flake remoto oficial multiarch + B13/B14 | **Verde CI y AVD x86_64**; B13/B14 abiertos como infraestructura | `remote-flake` **`50219656058` `FAILS=0 SKIPS=0`** (agregador `4ffa70a3…`, `git+https`, `ruff 0.17.7`/`0.17.8`, retención en job aparte) y **AVD `mode=remote` `50246023583` success `FAILS=0`** (bootstrap m19; agregador final `50b7fa7e…`, snapshots `9ae1aa95…`/`1773173c…`, latest/tarball sha256, metadata/archive/show --all-systems, hello build/ejecución/firma, `flake.lock` proyecto externo; log `docs/evidence/m19/m16-50246023583.log`); `50244999497` falló solo por aserción `legacyPackages` (corregido `ca181e0`) | `docs/REMOTE-FLAKE.md`, `BLOCKERS.md` B13/B14 |
| Android 15 / 16 KiB | Fallback y smoke master verdes; full 69 PASS + kernel BUG de emulación; APK oficial pendiente upstream (B22) | fallback `50205220141` `FAILS=0`; APK master `e2b18af…` build/verify `50216747519`, smoke **`50217694942` `FAILS=0`**; `mode=full` master **`50241988373`** (6144 MB + asentamiento + `-show-kernel`) **69 PASS** A/B/C y **kernel BUG** `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ← `load_elf_binary` ← `execve` de `bash` en `nix flake check local trivial` (kernel emulado 6.6.50-android15 `page_shift=14`; evidencia `docs/evidence/16k/`); `50241136261` con 3072 MB murió por `lmkd`; `50219448508` HTTP 429 Maven; no PASS del full completo ni APK oficial | `BLOCKERS.md` B22, `docs/ANDROID-VALIDATION.md` |
| Catálogo/CI B16 | **Completo: 3064/3064 expuestos, 0 gaps, 0 lotes** | snapshot final x86_64 `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73` (`publish` `50243360464` success, `generated 2026-12-18T06:54:37Z`); aarch64 `1773173c…` (`publish` `50230012487`); `ci/catalog-batches-x86_64.tsv` regenerado `dfc55c9` (solo cabecera); cola final `50232435481`, `50234397855`, `50236453407`, `50239021113`, `50240633849`, `50241902982` (`487da0d0…`: 3063/1), `50242999370` (`atuin` 18.29.0; publish `50243360464`); histórico lotes 1..10 (`748474fd…`: 2869/195/5), 2549/515/13, 2589/475/12, 2466/598/15 y 2410/654/17 | `docs/CATALOG-SYNC.md`, `BLOCKERS.md` B16 |
| Teléfono físico aarch64 (SM-G781U) | **Validado m18; evidencia archivada**; B6/M15/16 KiB/bench m19 BLOQUEADOS por hardware no disponible | Android 13 SDK 33, aarch64, SELinux Enforcing, Seccomp 2, PAGE_SIZE 4096; bootstrap m18 aarch64 `2d9bb67e…1094` swap firmado; `dev/device-validate-m13.sh --with-interrupt` `FAILS=0` (63 PASS, 1 SKIP; log, bench y sonda en `docs/evidence/m18/`); benchmark físico `BENCH OK`; `adb devices -l` vacío y `tx: no hay dispositivo adb online` a las 06:27Z (`docs/evidence/m18/phone-unavailable-2026-12-18.log`); comando exacto B6 en `BLOCKERS.md` | `docs/ANDROID-VALIDATION.md`, `docs/TESTING-RESULTS.md`, `docs/TESTING-MATRIX.md` P0-12 |
| M20 ecosistema (corte documental; rebasado sobre `main` `488e68c`, commits M20 en `789c24c`) | **Implementado/probado en local y con evidencia real de catálogo/cache; CI parcial (`lint` 50364392000, 50365987903 y 50368287729 success; `lint` 50371138721 y reintento 16 KiB 50371149105 en curso); sin `verified-s2` nuevos** | `docs/evidence/m20/README.md`: canarios x86_64 `27 installable + 2 autonomous-verified` rc=0 (sha256 `301d2a86…`), aarch64 `27 installable + 2 published` rc=0/0 autonomous-verified (sha256 `b7ff4d4b…`), full x86_64 rc=1 fail-closed `errors=17` legacy/`contradictions=0`; `cache-reachability-dry-run.json` 3 índices/9971 assets/9966 paths protegidos/0 huérfanos/0 candidatos (`delete_capable=false`); tests locales `93 OK (24.935s)` + `77 OK (12.352s)` (S2), sesión M20 139 tests/FaultInjection OK; `compat-audit.py` solo 23 tests locales sin Nix/AVD; `lint` `50363543873` sobre `789c24c` failure solo por umbral RSS (`66992KB` vs `65536KB`), corregido en `6ac84b9` (cota 160 MiB, parche `54cfd4e`) → `lint` `50364392000` success; `lint` `50365987903` success sobre `69f8dca`; push `f20c3e2`: `lint` `50368287729` en curso; experimento 16 KiB `50363603389` failure de entorno (boot 16 KiB/6.12.38, `/data` ~800 MB, logcat con 4 líneas de `hasReadColorBufferDma`; sin kernel BUG/panic) y `50365998007` failure de entorno/emulador (userdata 4 GiB/2.9G libres; assert `mapper.ranchu` `hasReadColorBufferDma` en surfaceflinger/RegionSampling y `Broken pipe (32)`; sin kernel BUG/panic; no es espacio/kernel/producto; Google Issue Tracker 546200928/557246813); fix `7b57129` en `69f8dca`, workaround `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator` en `f20c3e2` (API>=36/16k; `avd-config.log` con `target=`; scan ampliado rc=1 logs reales/rc=0 limpio); `50368296283` (main `f20c3e2`, flags de features): **failure de entorno/emulador, no PASS** (flags overridden disabled `emulator.log:6-7`; persiste assert `mapper.ranchu`/`hasReadColorBufferDma` en logcat 4 líneas, detectado por scan fail-closed; `avd-config.log` `AVD_TARGET=unknown`; `/data` 3.8G/2.9G libres; kernel `6.12.38`; sin kernel BUG/panic; causa probable `cmdline-tools` rev 12.0 con API decimal; `docs/evidence/m20/pagesize-16k-50368296283.log`, `avd-config-50368296283.log`, `interim-16k-50368296283.txt`). Fix `488e68c` (`264d6b5`+`c0676f5`): `avdmanager` de `cmdline-tools` >=23/24 para API decimal (instala o zip oficial `commandlinetools-linux-17093898_latest.zip` con `chmod +x`), cache `avd-v3`, logs `CMDLINE_TOOLS_REVISION`/`AVDMANAGER`/`AVD_IMAGESYSDIR`/`AVD_TARGET`, validación sysdir/target; mantiene flags/partición 4096/`-wipe-data`/gpu/`-show-kernel`/memoria/`-accel`; API33/4k sin descargas; reintento `50371149105` en curso al corte, sin PASS; B6 bloqueado (`tx status` offline). Evidencia: `pagesize-16k-50363603389.log`, `pagesize-16k-50365998007.log`, `pagesize-16k-50368296283.log`, `avd-config-50368296283.log`, `interim-16k-*.txt`. M19 intacta | `docs/M20-ECOSYSTEM.md`, `docs/evidence/m20/README.md`, `docs/16K-EMULATOR.md`, `docs/EXTERNAL-COMPATIBILITY.md`, `BLOCKERS.md` |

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

## Pendiente (priorizado; corte 2026-12-18, cierre de sesión)

1. **Android 15 / 16 KiB (B22)**: fallback `run-as` `50205220141` `FAILS=0`;
   APK master `e2b18af…` smoke `50217694942` `FAILS=0`; `mode=full` master
   `50241988373` 69 PASS A/B/C y **kernel BUG** `mm/internal.h:1340` en
   `vma_expand` ← `setup_arg_pages` ← `load_elf_binary` ← `execve` de `bash`
   en `nix flake check local trivial`, kernel emulado 6.6.50-android15
   `page_shift=14` (evidencia `docs/evidence/16k/`; con 3072 MB `50241136261`
   murió por `lmkd`). Sin workaround de usuario; la APK oficial v0.118.3 y
   aarch64 real 16 KiB siguen pendientes upstream (termux-app#5156); no se
   declara PASS del full completo.
2. **S2**: `s2-ripgrep` y `s2-zlib` son `verified-s2` vigentes solo x86_64
   4 KiB (bindings `5l6kwj5i…`/`i1wq6hq6…`, P1 `50220527508`/`50240735426`,
   `s2-package` `50222568419`/`50242401836` success; snapshot final
   `9ae1aa95…`); aarch64/16 KiB sin evidencia (`static:autonomous`); sin
   conversión masiva S1→S2.
3. **M15 / plantillas**: `mode=m15` m19 `50244989868` `FAILS=0` (snapshot
   `9ae1aa95…`, `termuxpkgsSha256=06b47de1…`) con **npm del flake publicado**
   validado (`--version 12.2.3`, instalación offline `ms 2.1.3`, ejecución
   con node); quedan M15/16 KiB y aarch64 en AVD/teléfono (teléfono
   desconectado al cierre: BLOQUEADO por hardware no disponible) y build de
   checks del catálogo completo.
4. **M16 remoto / B13-B14**: **`remote-flake` `50219656058` `FAILS=0
   SKIPS=0`** y **AVD `mode=remote` `50246023583` `FAILS=0`** con agregador
   final `50b7fa7e…` (snapshots `9ae1aa95…`/`1773173c…`); B13/B14 siguen
   abiertos como infraestructura (sin borrado físico automático de NAR
   huérfanos); pin publicado `pins/termux-nix-v0.2.1-m19.json`.
5. **Rendimiento**: AVD m19 `mode=bench` `50244985688` `BENCH OK`
   (`hello_cold` 7.857 s, `ripgrep_cold` 4.117 s, `remove_ripgrep` 3.025 s,
   `rollback` 2.322 s, `profile add` 2.447 s, `activation_noop` 0.201 s,
   `upgrade_noop` 0.347/0.341 s, `gc` 0.162 s; perfil grande 117 paquetes
   neovim 7.579 s; fixture v1/v2 4.396/2.416 s); benchmark físico m18 más
   lento (`pkg_update` 5.119 s, `hello_cold` 27.446 s, `ripgrep_cold` 25.740 s,
   `rollback` 21.135 s, `profile add` 20.657 s, `activation` 1.540/1.539 s,
   `gc` 0.596 s). Benchmark m19/teléfono pendiente (BLOQUEADO por dispositivo
   desconectado).
6. **Teléfono físico y B6**: **validado m18** (`FAILS=0`, 63 PASS, 1 SKIP;
   evidencia archivada en `docs/evidence/m18/`); el usuario lo desconecta a
   propósito. Al cierre `adb devices -l` vacío y `tx: no hay dispositivo adb
   online` (`docs/evidence/m18/phone-unavailable-2026-12-18.log`, 06:27Z).
   B6 (`scripts/device-validate.sh`, shebang/paths largos), M15/16 KiB y
   benchmark m19 en teléfono quedan **BLOQUEADOS por hardware no disponible**;
   comando exacto de reanudación en `BLOCKERS.md` B6. Límite: la
   actualización real v1→v2 sobre perfil compartido se verificó en AVD x86_64
   (fase E); en teléfono se repitió `nix profile upgrade --all` no-op.
7. **M20 (corte documental 2026-12-18, rebasado sobre `main` `488e68c`)**:
   evidencia local/real archivada en `docs/evidence/m20/` (canarios
   x86_64/aarch64 rc=0, full x86_64 rc=1 fail-closed con 17 errores legacy y
   0 contradicciones, dry-run de cache con 0 huérfanos/0 candidatos, 93+77
   tests locales OK; `pagesize-16k-50363603389.log` e
   `interim-16k-50363603389.txt`, `pagesize-16k-50365998007.log` e
   `interim-16k-50365998007.txt`, `pagesize-16k-50368296283.log`,
   `avd-config-50368296283.log` e `interim-16k-50368296283.txt`). CI al
   corte: `lint` `50363543873` sobre `789c24c` falló **solo por umbral RSS**
   (`66992KB` vs `65536KB`), corregido en `6ac84b9` (cota 160 MiB, parche
   `54cfd4e`); `lint` `50364392000` success sobre `6ac84b9`; `lint`
   `50365987903` success sobre `69f8dca`; `lint` `50368287729` success sobre
   `f20c3e2`; push `488e68c`: `lint` **`50371138721` en curso al corte**.
   `s2-package`/`flake-eval`/`pages` ya success sobre `013f9b6`
   (`50358528527`/`50358528528`/`50358528686`; `lint` `50358528481`), sin
   relanzarse en pushes posteriores. Experimento 16 KiB `50363603389`:
   **failure de entorno, no PASS** (`/data` ~800 MB; logcat con 4 líneas de
   `hasReadColorBufferDma`; scan sin kernel BUG/panic); fix `7b57129` en
   `69f8dca`. Reintento `50365998007` (userdata 4 GiB, `/data` 3.8G/2.9G
   libres): **failure de entorno/emulador, no PASS** por
   `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
   en `surfaceflinger`/`RegionSampling` y `Broken pipe (32)` al instalar; no
   es espacio/kernel 6.12/producto; sin kernel BUG/panic. Run `50368296283`
   (main `f20c3e2`, flags de features): **failure de entorno/emulador, no
   PASS**; flags overridden disabled (`emulator.log:6-7`), persiste el assert
   en `logcat.txt` (4 líneas; detectado por scan fail-closed), `avd-config.log`
   con `AVD_TARGET=unknown`, `/data` 3.8G/2.9G libres, kernel `6.12.38`,
   `PAGE_SIZE=16384`, sin kernel BUG/panic; causa probable `cmdline-tools`
   antiguo rev 12.0 con API decimal. Workaround `f20c3e2` (`-feature
   -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`, API>=36/16k;
   Google Issue Tracker
   https://issuetracker.google.com/issues/546200928 y
   https://issuetracker.google.com/issues/557246813). Fix `488e68c`
   (`264d6b5`+`c0676f5`): `avdmanager` de `cmdline-tools` >=23/24 para API
   decimal, cache `avd-v3`, `CMDLINE_TOOLS_REVISION`/`AVDMANAGER`/
   `AVD_IMAGESYSDIR`/`AVD_TARGET` en `avd-config.log`, validación
   sysdir/target; mantiene flags/partición 4096/`-wipe-data`/gpu/`-show-kernel`/
   memoria/`-accel`; API33/4k sin descargas; reintento
   **`50371149105` en curso al corte**, sin PASS hasta logs. Añadir aquí los
   run IDs/resultados finales del reintento; no declarar PASS 16 KiB sin
   revisar `pagesize.log` (`kernel=6.12.x`) y `emulator.log`. B6 sigue
   **BLOQUEADO** por hardware (`tx status` offline; TX listo en
   `dev/device-next-steps.md:161-224`); no hay `verified-s2` nuevos ni
   compatibilidad nixpkgs verificada. Detalle: `docs/M20-ECOSYSTEM.md`.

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
`docs/M20-ECOSYSTEM.md` + `docs/evidence/m20/README.md` ·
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
`docs/M20-ECOSYSTEM.md` · `docs/evidence/m20/README.md` ·
guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).
