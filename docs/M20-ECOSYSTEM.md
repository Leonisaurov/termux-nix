# M20-ECOSYSTEM.md — estado M20 al corte 2026-12-18

Documento de síntesis del corte **M20** rebasado sobre `main` `488e68c`
(commits M20 de producto/documentación en `789c24c`; `main` añade `6ac84b9`,
`69f8dca`, `f20c3e2` y `488e68c` con `264d6b5`+`c0676f5`; sin tocar
código/workflows/site/pins/recetas en este cierre documental). Cada sección separa **verificado local/CI con
log** de **diseño/pendiente**. No se declara `verified-s2` nuevo, ni B6
cerrado, ni PASS del `mode=full` 16 KiB, ni compatibilidad verificada de
nixpkgs externo.

Evidencia de este corte: [`docs/evidence/m20/README.md`](evidence/m20/README.md).

## 1. S2 Fase A: planificador por lotes y alineación 16 KiB

- **Implementado y probado en local**: `scripts/s2-plan.py` (docstring 1-37;
  salida determinista, `--candidates`/`--candidates-csv`, `--catalog-tsv`,
  `--packages-json`, `--recipe`, `--autonomy-json`, `--arch`, `--max-batch`,
  `--out-tsv`; `unresolvedDeps` explícito y sin inventar `verified-s2` ni
  escribir la receta) y `scripts/s2-align.py` (docstring 1-22; opt-in
  `--page-size` con `DEFAULT_PAGE_SIZE=16384`, `SUPPORTED_PAGE_SIZES=(4096,
  16384)`, fallo fail-closed en ELF ejecutable sin `PT_LOAD` o ilegible).
  Candidatos iniciales en `s2/candidates.json` (21 nombres;
  `[pcre2, libiconv, openssl, zstd, liblzma, xz-utils, gzip, bzip2, tar,
  bash, coreutils, sed, grep, findutils, jq, curl, git, nano, vim, python,
  perl]`). `ci/s2-canaries.sh` acepta `--candidates FILE` o
  `--candidates-csv LISTA` (`ci/s2-canaries.sh:14,21,78-89,130-165`).
- **Binding intacto**: `classify-autonomy.py`, `s2-adapt.py` y `s2-build.py`
  siguen byte a byte como en `73afef8`; los `verified-s2` vigentes
  (`s2-ripgrep`, `s2-zlib`, solo x86_64 4 KiB) no se invalidan
  (`docs/S2-PACKAGES.md`, `docs/S2-AUTONOMY.md`). Este corte documental no
  modifica `s2/packages.json` ni recetas.
- **Evidencia local real**: en el worktree,
  `python3 -m unittest tests.test_s2_packages tests.test_s2_adapt
  tests.test_gen_flake tests.test_s2_plan tests.test_s2_align` →
  `Ran 77 tests in 12.352s / OK`; la sesión M20 registra además 111 tests S2
  en el worktree y revisión crítica modo B APROBAR. La corrida de CI
  `s2-package` `50358528528` (sobre `013f9b6`) fue success y no se relanzó en
  pushes posteriores; tras `6ac84b9` el `lint` `50364392000` fue success
  (ver §8 y `docs/evidence/m20/README.md`).
- **Pendiente**: no hay conversión masiva S1→S2 ni nuevos `verified-s2`;
  aarch64/16 KiB sin evidencia P1; el planificador no mide autonomía real
  (`--autonomy-json` sale de `classify-autonomy.py`; sin él la clase es
  `unknown`).

## 2. Validación incremental del catálogo publicado

- **Implementado y probado**: `scripts/validate-catalog.py` (docstring 1-89;
  capas `published`/`installable`/`executable`/`functional`/
  `autonomous-verified`/`incompatible`/`partial`, cierre transitivo, binding
  S2 atado a narinfo/checkpoint/scripts/hostTools, `--catalog-tsv`,
  `--only`/`--family`/`--changed-from`, known-issue verificable). Registro
  `catalog/canaries.json` (8 familias, 29 canarios únicos; incluye `openssh`)
  y `catalog/known-issues.json` (`octomap-static`). Tests
  `tests/test_validate_catalog.py`.
- **Evidencia local real** (`docs/evidence/m20/README.md` §1):
  - Focalizada canarios x86_64: `rc=0`, `selected=29`, `errors=0`,
    `contradictions=0`, `ok=true`, `27 installable + 2 autonomous-verified`
    (`ripgrep`, `zlib`), informe
    `docs/evidence/m20/validate-catalog-canaries-x86_64.json` (sha256
    `301d2a86…6a00f`).
  - Focalizada canarios aarch64: `rc=0`, `selected=29`, `errors=0`,
    `contradictions=0`, `ok=true`, `27 installable + 2 published` (`golang`,
    `jq`), `0 autonomous-verified` (coherente con S2 solo x86_64), informe
    `docs/evidence/m20/validate-catalog-canaries-aarch64.json` (sha256
    `b7ff4d4b…1e810`).
  - Completa x86_64: `rc=1`, `ok=false` fail-closed, `by_state`
    `installable=1744`, `published=1317`, `autonomous-verified=2`,
    `incompatible=1` (`octomap-static` verificado), `errors=17`
    (`cierre-no-verificable` por dependencias legacy de 3 columnas sin
    metadatos, p. ej. `abduco`→`dvtm-0.15-4-x86_64`), `contradictions=0`;
    resumen `docs/evidence/m20/validate-catalog-full-x86_64-summary.json`
    (informe original de 4.6 MB no versionado).
- **Límites**: `recipeHash`/`transformHash` no se recalculan offline;
  `binding.scripts` solo con `--scripts-dir`; `binding.tools` no se ejecuta;
  sin `--base-url` no hay red; los 17 errores legacy no se cierran sin
  metadatos (no se inventan `executable`/`functional`).

## 3. Auditoría de compatibilidad externa (`compat-audit.py`)

- **Implementado y probado solo en local**: `scripts/compat-audit.py` y
  `tests/test_compat_audit.py` (23 tests), documentado en
  [`docs/EXTERNAL-COMPATIBILITY.md`](EXTERNAL-COMPATIBILITY.md). Auditoría
  fail-closed de derivaciones JSON estilo Nix 2.36 (`inputs.drvs`/`inputs.srcs`)
  y store paths extraídos (Bionic/glibc/arquitectura, store `/nix/store`
  ajeno, traversal `..`/`//`/`.`, límite de entrada 64 MiB, whitelist de
  claves, allowlist de builder), sin ejecutar payloads ni invocar Nix.
- **Límite añadido**: una ruta absoluta pegada a una bandera sin separador
  (p. ej. `-I/bin/sh`) no se normaliza como token de ruta absoluto por el
  lookbehind del analizador estático (`scripts/compat-audit.py:65-66`), por
  lo que requiere revisión humana; además, en el entorno local **no hay Nix
  instalado**, no se ejecutó `nix derivation show`, ni build real, ni
  AVD/teléfono. La validación con Nix real y AVD queda pendiente de CI. No se
  declara compatibilidad verificada de ningún paquete nixpkgs externo.

## 4. B6: validación por TX sin `run-as` y sonda de shebang

- **Implementado**: `scripts/device-validate.sh` ejecuta la sonda de shebang
  por `execve` directo desde `python3` en hijo, con control negativo
  obligatorio (`#!/nonexistent-shebang-control/b6`); sin `python3` o sin
  control fallido reporta `SHEBANG_EXECUTOR=skip|unavailable` y nunca `ok`
  (`scripts/device-validate.sh:169-231`). Mide `SHEBANG_LIMIT` con tope 512
  (`:51,:282-299`), `SHEBANG_STORE` real o simulado y documentado
  (`SHEBANG_STORE_SOURCE`/`SHEBANG_STORE_PATH`; `:318-376,:403-413`), y
  normaliza `TMPDIR`/`--out` de forma segura (`:41-50` y manejo previo).
  Procedimiento TX sin `run-as` (APK oficial no debuggable) en
  `dev/device-next-steps.md:161-224` y `BLOCKERS.md:13`.
- **Estado**: **B6 sigue BLOQUEADO por hardware no disponible**. La
  comprobación del 2026-12-18T06:27Z dio `adb devices -l` vacío y
  `tx: no hay dispositivo adb online`
  (`docs/evidence/m18/phone-unavailable-2026-12-18.log`). No hay medición
  nueva en teléfono; no se declara cerrado ni se rellena con suposiciones.

## 5. Transacción y fallos deterministas en `termux-nix-activate`

- **Implementado**: inyección determinista `TERMUX_NIX_FAULT_AT` con 13
  puntos de fallo que hacen `SIGKILL` (`kill -9 $$`) sin trap/rollback
  automático (`scripts/termux-nix-activate:60-90`, puntos `:1717`…`:3186`),
  cubriendo journal, enlaces, generación, conffiles, mantenimiento y
  rollback; tests Python+Bash en `tests/test_activation.py`
  (`FaultInjectionTests` en `:2215`).
- **Evidencia**: sesión M20: 139 tests de módulos nuevos + `FaultInjectionTests`
  OK en 57.7s; `tests/test_activation.py` 126 tests, con 8 fallos Bash
  preexistentes de `NoopFastPathTests` comparados contra baseline `73afef8`
  (no se ocultan ni se presentan como PASS); revisión crítica modo B APROBAR.
  Sin cambios de comportamiento fuera de la recuperación cubierta por tests.

## 6. 16 KiB / Android 15: API decimal, evidencia kernel y experimento

- **Implementado**: `.github/workflows/android-emulator.yml` acepta
  `api_level` entero 1–99 o decimal con punto (`36.1`, `37.x`) y construye
  `system-images;android-${API};google_apis_ps16k;x86_64` (`:150-187`),
  registra `kernel=`/`fingerprint=` en `pagesize.log`, y `Collect evidence`
  (`always()`) recoge `emulator.log`/`logcat.txt`/`dmesg.txt` antes del step
  fail-closed `always() && !cancelled()` que busca kernel BUG/panic/
  `mm/internal.h` y kills/Reclaim de `lmkd`/`lowmemorykiller` sobre
  `com.termux` (`:624-675`), sin falso positivo de `ActivityManager`.
  Referencia y límites en `docs/16K-EMULATOR.md` y
  `docs/evidence/16k/README.md`.
- **Evidencia previa (API 35)**: `mode=smoke` master `50217694942`
  success `FAILS=0`; `mode=full` master `50241988373` (6144 MB +
  asentamiento + `-show-kernel`) terminó con 69 PASS A/B/C y kernel panic
  (`RIP vma_expand`; `Kernel panic`) en `nix flake check local trivial`.
  El extracto archivado `docs/evidence/16k/panic-50241988373.txt` contiene
  `vma_expand` y el panic, pero **no** la línea `kernel BUG at
  mm/internal.h:1340` ni el stack: eso es diagnóstico reportado, según
  `docs/16K-EMULATOR.md:21-57` y `docs/evidence/16k/README.md:25-30`.
  Con 3072 MB (`50241136261`) `lmkd` mató `com.termux`.
- **Experimento `50363603389` (failure de entorno, NO PASS)**:
  `android-emulator` con `mode=full`, `api_level=36.1`, `page_size=16k`,
  `termux_apk_source=master`, commit app `e2b18af…`, `release_tag=m19`.
  Arrancó con `PAGE_SIZE=16384`, kernel
  `6.12.38-android16-5-gbb9513914902-ab13996879`, `sdk=36`, `release=16`,
  fingerprint
  `google/sdk_gphone16k_x86_64/emu64xa16k:16/BE4B.251210.005/14574095:userdebug/dev-keys`
  (`docs/evidence/m20/pagesize-16k-50363603389.log`, 269 B, sha256
  `382aedb2…f2f9`); `adb install` falló con `Requested internal only, but
  not enough space` porque `/data` del AVD era ~800 MB (`204800 blocks`). El
  scan fail-closed no reportó kernel BUG/panic (`grep -Ec ...` = 0 en
  `emulator.log`/`logcat.txt`); `dmesg` da `klogctl: Permission denied`. No se
  atribuye al producto ni al kernel 6.12; no es PASS
  (`docs/evidence/m20/interim-16k-50363603389.txt`).
- **Fix y reintento `50365998007` (failure de entorno/emulador, NO PASS)**:
  fix `7b57129` integrado en `69f8dca` (`disk.dataPartition.size=4096M`,
  cache v2, `-wipe-data`, `df /data` en `pagesize.log`). Reintento
  **`50365998007`** (`mode=full`, `api_level=36.1`, `page_size=16k`,
  `release_tag=m19`, userdata 4 GiB): booteó `PAGE_SIZE=16384`, kernel
  `6.12.38-android16-5-gbb9513914902-ab13996879`, `/data` 3.8G con 2.9G
  libres (`docs/evidence/m20/pagesize-16k-50365998007.log`, 389 B, sha256
  `45184d0c…bcf70`), pero `logcat.txt` contiene `mapper.ranchu: Assertion
  failed: !rcEnc->featureInfo()->hasReadColorBufferDma` (5 líneas de
  `hasReadColorBufferDma`, 2 de `mapper.ranchu: Assertion failed`) en
  `surfaceflinger`/`RegionSampling`; `system_server` murió y `adb install`
  dio `Failure calling service package: Broken pipe (32)`. No es espacio, ni
  kernel 6.12, ni Nix/producto: bug conocido del emulador/gralloc API 36+ con
  render software (Google Issue Tracker https://issuetracker.google.com/issues/546200928
  y https://issuetracker.google.com/issues/557246813); sin kernel
  BUG/panic (`docs/evidence/m20/interim-16k-50365998007.txt`). El `logcat.txt`
  archivado de `50363603389` ya tenía 4 líneas del mismo assert; ninguno de
  los dos runs tuvo kernel BUG/panic.
- **Run `50368296283` (flags de features) y fix `488e68c`**: con los flags
  `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`
  aplicados estos aparecen overridden disabled (`emulator.log:6-7`) y persiste
  el assert `mapper.ranchu: Assertion failed:
  !rcEnc->featureInfo()->hasReadColorBufferDma` en `logcat.txt` (4 líneas de
  `hasReadColorBufferDma`; 2 de `mapper.ranchu`), detectado por el scan
  fail-closed (FAIL); `/data` 3.8G/2.9G libres; kernel `6.12.38`;
  `PAGE_SIZE=16384`; sin kernel BUG/panic. `avd-config.log` muestra
  `AVD_TARGET=unknown` (causa probable: `cmdline-tools` antiguo rev 12.0 del
  runner con API decimal). Evidencia:
  `docs/evidence/m20/pagesize-16k-50368296283.log` (389 B, sha256
  `fa8f4924…24b56`), `avd-config-50368296283.log` (299 B, sha256
  `3fd3a1d3…c9ea5`) e `interim-16k-50368296283.txt`.
- **Fix `488e68c` (commits `264d6b5`+`c0676f5`)**: `Create AVD` resuelve
  `avdmanager` de `cmdline-tools` >=23/24 para API decimal (busca existente,
  `sdkmanager --install "cmdline-tools;24.0"` o fallback zip oficial
  `commandlinetools-linux-17093898_latest.zip` con `chmod +x` tras extracción
  Python), cache `avd-v3`, registra `CMDLINE_TOOLS_REVISION`/`AVDMANAGER`/
  `AVD_IMAGESYSDIR`/`AVD_TARGET` en `avd-config.log` y valida sysdir/target
  (AVISO solo `target=android-0` o sysdir ausente/incorrecto; `target=`
  ausente con sysdir correcto es válido); mantiene flags/partición 4096/
  `-wipe-data`/gpu/`-show-kernel`/memoria/`-accel`; API33/4k sin descargas.
  Reintento **`50371149105`** (mismos inputs, main `488e68c`, cache v3)
  **en curso al corte**; sin resultado ni PASS hasta logs. Un dispatch
  accidental `50363572856` con `release_tag` erróneo (`m20exp`) fue cancelado.
  Los criterios PASS/FAIL están en `docs/16K-EMULATOR.md`; el kernel 6.12
  esperado se verifica en `pagesize.log`, no es PASS automático del workflow.

## 7. Infraestructura dry-run: alcanzabilidad de cache

- **Implementado y probado en local**: `scripts/cache-reachability.py`
  (docstring 1-63; solo dry-run, sin APIs de borrado,
  `dry_run: true`/`delete_capable: false` en `:1382-1383`) y
  `tests/test_cache_reachability.py` (18 tests). Protege `tarball.url`/
  `flake.url` de agregador y acepta `latest.json`/`remote-flake.json` sin
  tarball; tar anti-DoS (PAX/GNU 50 MiB, sparse `S`/`GNU.sparse.*`, cabecera
  especial ≤64 KiB, records/valores acotados, tope 512 MiB descomprimidos,
  `MAX_MEMBER_BYTES` 16 MiB; `:139-148`, `:299-350`, `:698-728`).
- **Evidencia real dry-run** (`docs/evidence/m20/cache-reachability-dry-run.json`):
  3 índices narinfo, inventario 9971 assets, pin
  `pins/termux-nix-v0.2.1-m19.json`, agregador y snapshots actuales;
  `rc=0`, `ok=true`, `store_paths_total=9966`,
  `store_paths_protected=9966`, `store_paths_unreachable=0`,
  `nars_total=9971`, `nars_reachable=9966`, `nars_protected=5`,
  `nars_unreachable=0`, `nars_candidate_orphans=0`, `candidates_total=0`,
  `hashes.candidates_sha256=4f53cda1…02b945`,
  `hashes.report_sha256=c29497a8…8d68ae5`.
- **Límite**: no hay GC/borrado físico automático; el informe depende del
  inventario completo de assets (fail-closed) y no sustituye a B13/B14.

## 8. CI, tests y evidencia local al corte

- **Tests locales ejecutados en este worktree**:
  - `python3 -m unittest tests.test_validate_catalog tests.test_compat_audit
    tests.test_s2_plan tests.test_s2_align tests.test_cache_reachability` →
    `Ran 93 tests in 24.935s / OK` (32+23+9+11+18).
  - `python3 -m unittest tests.test_s2_packages tests.test_s2_adapt
    tests.test_gen_flake tests.test_s2_plan tests.test_s2_align` →
    `Ran 77 tests in 12.352s / OK`.
  - Sesión M20: 139 tests de módulos nuevos + `FaultInjectionTests` OK en
    57.7s (ver §5); crítico modo B APROBAR en los slices correspondientes.
- **CI al corte**:
  - `lint` `50363543873` sobre `789c24c`: **failure solo por el umbral RSS**
    del test `test_tar_sparse_s_y_pax_sparse_rechazados` (`66992KB` vs
    `65536KB`), sin fallo funcional; corregido en `6ac84b9` con cota anti-DoS
    de `160 MiB` (mismo parche que `54cfd4e`; baseline de Python del runner
    60–70 MiB) y reejecutado `lint` **`50364392000` success** sobre `6ac84b9`.
  - `lint` **`50365987903` success** sobre `69f8dca`; `lint`
    **`50368287729` success** sobre `f20c3e2`. Push `488e68c`: `lint`
    **`50371138721` en curso al corte** (resultado pendiente).
    `flake-eval`/`s2-package`/`pages` ya verdes sobre `013f9b6`
    (`50358528527`/`50358528528`/`50358528686`; `lint` `50358528481`), sin
    relanzarse en pushes posteriores y del estado anterior.
- **Evidencia de resultados**: `docs/evidence/m20/README.md` (tabla de
  ficheros, hashes y estado), incluidos
  `pagesize-16k-50363603389.log`, `interim-16k-50363603389.txt`,
  `pagesize-16k-50365998007.log`, `interim-16k-50365998007.txt`,
  `pagesize-16k-50368296283.log`, `avd-config-50368296283.log` e
  `interim-16k-50368296283.txt`; quedan pendientes los resultados de `lint`
  `50371138721` y del reintento 16 KiB `50371149105` cuando existan logs.

## 9. Límites, bloqueados y siguientes pasos

- **No cerrado / bloqueado**: B6 (hardware no disponible; sin medición en
  teléfono; `tx status` offline; comando TX en `BLOCKERS.md:13`); B22/16 KiB
  (`50363603389`, `50365998007` y `50368296283` failure de entorno/emulador
  sin kernel BUG/panic; fix `488e68c` para `cmdline-tools` >=23/24 y cache v3;
  reintento `50371149105` en curso; APK oficial v0.118.3 y aarch64 real 16 KiB
  pendientes upstream; no PASS del full completo); B13/B14 (límites de API
  GitHub/hosting de NAR, sin GC automático); B19 mitigado por lote pero sin
  identificación del tar histórico.
- **Sin cambios de alcance**: no se añaden `verified-s2`, no se declara
  compatibilidad nixpkgs verificada, no se tocan `site/`, `.github/`,
  `scripts/`, `tests/`, `pins/`, `s2/`, `nix/`, `catalog/` en este commit
  documental. La release estable `v0.2.1-m19` y `pins/termux-nix-v0.2.1-m19.json`
  permanecen intactos.
- **Siguiente paso**: incorporar al cerrar los run IDs finales de `lint`
  `50371138721` (sobre `488e68c`) y del reintento 16 KiB `50371149105`
  (estructura preparada en `docs/evidence/m20/README.md` y
  `PROGRESS.md`/`HANDOFF.md`); si se confirma medición B6 en teléfono,
  archivar en `docs/evidence/b6/` con README/hash; si `mode=full` 16 KiB
  termina, revisar `pagesize.log` (`kernel=6.12.x`) y `emulator.log` antes
  de declarar PASS.
