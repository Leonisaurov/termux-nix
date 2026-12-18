# M20-ECOSYSTEM.md — estado M20 al corte 2026-12-18

Documento de síntesis del corte **M20** rebasado sobre `main` `3028358`
(commits M20 de producto/documentación en `789c24c`; `main` añade `6ac84b9`,
`69f8dca`, `f20c3e2`, `488e68c`, `60ddd35`, `69d2f9b`, `df8bf28`, `a16b065`,
`b431e14` con recovery de deps legacy y `5192c97`/`2296255`/`86bc1ad`/
`6451d7a`/`3def2d1`/`1268064`/`3028358` con canarios AVD reales y lote S2;
sin tocar código/workflows/site/pins/recetas en este cierre documental). Cada
sección separa **verificado local/CI con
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
- **Lote S2 estático M20** (`flake-eval` `50401753095` success, x86_64 y
  aarch64): `ci/s2-canaries.sh` default ampliado a **19 canarios** (13 base +
  `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`), clasificados
  **19/19 en ambas arquitecturas**: 0 `autonomous`, 6 `path-adaptable`
  (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8
  `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`, `zstd`,
  `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`,
  `neovim`); `verified-s2` existentes intactos, sin recetas/verificaciones
  nuevas; aarch64 runtime y 16 KiB pendientes. JSON en
  `docs/evidence/m20/s2-canaries-x86_64-50401753095.json` y
  `s2-canaries-aarch64-50401753095.json`.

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
  - Completa x86_64 (antes de recovery): `rc=1`, `ok=false` fail-closed,
    `by_state` `installable=1744`, `published=1317`,
    `autonomous-verified=2`, `incompatible=1` (`octomap-static` verificado),
    `errors=17` (`cierre-no-verificable` por dependencias legacy de 3 columnas
    sin metadatos, p. ej. `abduco`→`dvtm-0.15-4-x86_64`), `contradictions=0`;
    resumen `docs/evidence/m20/validate-catalog-full-x86_64-summary.json`
    (informe original de 4.6 MB no versionado).
- **Recovery de deps legacy (integrante de `main` `b431e14`)**:
  `scripts/recover-catalog-deps.py` + `tests/test_recover_catalog_deps.py`
  (30 tests OK, crítico APROBAR; commits `df8bf28`, `a16b065`, `b431e14`).
  Método **sin rebuild ni publicación**: toma el checkpoint
  `catalog-done-<arch>.tsv` y el `catalog.json` ya publicado dentro de
  `termux-flake.tar.gz` (o suelto), valida checkpoint/catalog.json, resuelve
  `deps` a store paths del checkpoint y escribe TSV de 7 columnas (legacy
  recuperada con `conv=deps-recovered-catalog-json`, `version` existente o de
  catalog.json/`--catalog-tsv`, `sha256` vacío), repara deps stale si el store
  path difiere, y falla cerrado ante ambigüedad/versión/outPath/conflicto.
  `--fallback-flake-tar`/`--fallback-catalog-json` permiten nombres/deps/
  versiones de otra arquitectura (nunca sus outPaths; la versión debe
  coincidir); `--skip-fallback-conflicts` deja explícitamente el paquete sin
  recuperar y lo lista. `--report` no puede coincidir con una entrada (rc 2) y
  falla cerrado si el catálogo primario no declara arch.
  - **x86_64**: recupera 1301 legacy y 3 stale (`asciidoc`/`mycli`/
    `python-ctranslate2`) ⇒ validación completa **0 errores, 3061 installable,
    1 incompatible (`octomap-static`), 2 autonomous-verified, 0 published**
    (ok=true, selected 3064). Informe
    `/home/leonisauro/Develop/.tmp/m20-catalog-recovery/report-x86_64.json`
    (29813 B, sha256 `f3a5ee5a…0442d6`), TSV recuperado (1292549 B, sha256
    `ec1e974a…d8e17da`) y validación (4648591 B, sha256 `b6003e7e…bfc48388`).
  - **aarch64** con `--fallback-flake-tar` x86 y `--skip-fallback-conflicts`:
    recupera 152 mediante fallback (144 legacy + 8 completos) ⇒ validación
    **0 errores, 3067 installable, 1 incompatible, 1 published** (`gitea` por
    conflicto real catalog-tsv `28.5.0` vs fallback/checkpoint `28.4.0`,
    reportado en `fallback_conflicts`); además 565 legacy recuperadas en total,
    `legacy_unrecoverable=['gitea']`, ok=true, selected 3069. TSV recuperado
    1347179 B sha256 `f4392270…0adadba`; validación 4662969 B sha256
    `497c8b1f…a8b251bb7bc582`; informe 84784 B sha256
    `238da472…8848f8f`; `termux-flake-aarch64.tar.gz` 1410665 B sha256
    `cfab3c78…fb5c32d`. El fallback x86 usado tiene sha256
    `88a37fef…89d39fd` (member `catalog.json` `17d83d6a…c132991ac`).
  - **Causa exacta de los 17 errores**: 14 paquetes dependían de 11 entradas
    legacy sin deps (`googletest`, `dvtm`, `docbook-xsl`, `miniupnpc`,
    `librevenge`, `libclc`, `python-pycryptodomex`, `python-numpy`, `natpmpc`,
    `libdvbcsa`, `libasio`) y 3 tenían deps stale (`asciidoc`→`docbook-xsl`,
    `mycli`→`python-pycryptodomex`, `python-ctranslate2`→`python-numpy`).
    `affected_roots` x86_64 = 17 (abduco, aidl, asciidoc, i2pd, i2pd-static,
    libcdr, libcdr-static, libzmf, libzmf-static, mesa-opencl-icd-rusticl,
    mycli, python-ctranslate2, ravencoin, ravencoin-static, transmission,
    tvheadend, websocketpp).
  - No se publica nada ni se inventan metadatos; `sha256` de la entrada legacy
    queda vacío y `conv` marca el origen.
- **Límites**: `recipeHash`/`transformHash` no se recalculan offline;
  `binding.scripts` solo con `--scripts-dir`; `binding.tools` no se ejecuta;
  sin `--base-url` no hay red. Tras `recover-catalog-deps` los 17 errores
  legacy quedan resueltos en la validación offline (x86/aarch64); la
  validación de ejecución funcional sigue siendo la matriz P1/AVD.
- **Canarios AVD `mode=canaries` (`50404236566`, success)**: run sobre
  `main` `3028358`, bootstrap m19, APK release v0.118.3, AVD x86_64 API33
  4 KiB, `release_tag=m19`. `canaries-x86_64-50404236566.log`: **57 PASS,
  0 FAIL, 1 SKIP** (`RESULTADO: FAILS=0`); `canaries-evidence.json` id
  `canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22 executable
  PASS**, **21/21 functional PASS**, `nano` functional **SKIP** honesto (sin
  edición headless). Carga real de bibliotecas con
  ctypes/`/proc/self/maps`/`LD_DEBUG` (libiconv/openssl/zlib) y operaciones
  reales por canario (hello, jq, git, clang con sysroot, cmake+Ninja con
  `ndk-sysroot`+PREFIX, ninja, vim/neovim headless, python zlib, node sha256,
  openjdk-21, ffmpeg, mpv, curl/wget loopback, openssh, bash, zsh); preflight
  de confianza OK y `nix build --max-jobs 0` de outPaths publicados;
  `pkg update` snapshot `9ae1aa95…` 3067 paquetes.
  - Validación local con checkpoint recuperado x86, `catalog.tsv`, índice x86
    y `--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
    `contradictions=0`; `functional=20`, `executable=1` (nano),
    `autonomous-verified=2` (`ripgrep`, `zlib`), `installable=3040`,
    `incompatible=1` (`octomap-static`), `published=0`, total 3064. Resumen
    `docs/evidence/m20/validate-canaries-x86_64.json`; evidencia individual
    `canaries-x86_64-50404236566.log`, `canaries-evidence.json` y
    `canaries-logs.tar.gz`.
  - Run previo `50401482262`: 18 PASS / 4 FAIL reales (`libiconv` símbolo
    equivocado, `cmake` sin PREFIX, `vim` ruta `libexec/vim/vim`, `neovim`
    wrapper S1), corregidos en `1268064`/`3028358`; histórico, no PASS.
  - Recovery machine-readable en `docs/evidence/m20/report-x86_64.json` y
    `report-aarch64-summary.json`.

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
  Reintento **`50371149105`** (mismos inputs, main `488e68c`, cache v3):
  **failure de entorno/emulador, no PASS**; cmdline-tools 24.0 y target/sysdir
  OK, `/data` 5.8G/4.8G libres, pero persiste el assert y crash-loop de
  `system_server` (`Install Termux` falla; scan fail-closed rc=1); mitigación
  SystemUI deshabilitada + esperas estables + cache v4 en `69d2f9b`.
- **Run `50373734861` (sobre `69d2f9b`) — failure final timeout 124, NO PASS**:
  arrancó con `PAGE_SIZE=16384`, kernel `6.12.38-android16-5-gbb9513914902-ab13996879`,
  sdk36/release16, `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`,
  sysdir correcto, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`,
  `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb install` intento 1 Success
  y pagesize/Nix 2.36/ELF LOAD >=16 KiB PASS; `full.log` **69 PASS, 0 FAIL**
  hasta `nix store gc`/nano/hello y cuelgue en `nix flake check local trivial`.
  `emulator.log` registra WARNING del kernel `maple_tree.h:748` en
  `commit_merge`/`vma_shrink`/`expand_downwards` durante `execve` de `bash`
  (PID 28010; `vma_expand`→`relocate_vma_down`→`setup_arg_pages`→`load_elf_binary`),
  típico de la emulación x86_64 con `page_shift=14` (familia del BUG anterior,
  ahora WARN en 6.12.38), y el proceso queda colgado hasta timeout (exit 124);
  `logcat.txt` con 1 assert `mapper.ranchu`/`hasReadColorBufferDma` temprano
  (scan fail-closed rc=1); sin kernel BUG/panic. **No es fallo de Nix/Termux
  Nix; no hay PASS 16 KiB; aarch64 físico sigue sin evidencia.** Evidencia:
  `docs/evidence/m20/full-50373734861.log`,
  `pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
  `termux-install-50373734861.log` e `interim-16k-50373734861.txt`.
- **Cierre B22**: la emulación x86_64 16 KiB sigue defectuosa en el kernel
  (BUG/panic en 6.6.50 API35; WARNING `maple_tree.h:748` + cuelgue/timeout en
  6.12.38 API36.1); **no bloquea la release 4 KiB**; APK oficial v0.118.3 y
  aarch64 físico 16 KiB siguen pendientes upstream. Un dispatch accidental
  `50363572856` con `release_tag` erróneo (`m20exp`) fue cancelado. Los
  criterios PASS/FAIL están en `docs/16K-EMULATOR.md`; el kernel 6.12 esperado
  se verifica en `pagesize.log`, no es PASS automático del workflow.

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
  - `python3 -m unittest tests.test_recover_catalog_deps` → 30 tests OK.
  - Sesión M20: 139 tests de módulos nuevos + `FaultInjectionTests` OK en
    57.7s (ver §5); crítico modo B APROBAR en los slices correspondientes.
- **CI al corte**:
  - `lint` **`50404227483` success** sobre `3028358`; `lint`
    **`50398577443` success** sobre `b431e14`; `lint` **`50401476137`
    success** sobre `6451d7a`; `lint` **`50401753200` success** sobre
    `3def2d1`; `flake-eval` **`50401753095` success** (x86_64 y aarch64,
    incluye lote S2 de 19 canarios); `catalog` `50401475899` success sin
    builds (catalog skipped); `android-emulator` canaries **`50404236566`
    success**.
  - Histórico: `lint` `50363543873` failure solo RSS (`66992KB` vs `65536KB`)
    corregido en `6ac84b9` (cota 160 MiB, parche `54cfd4e`; `50364392000`
    success); `50365987903` success `69f8dca`; `50368287729` success
    `f20c3e2`; `50373726438` success `69d2f9b`; `50371138721` sin resultado
    final informado; runs `013f9b6` success sin relanzar.
- **Evidencia de resultados**: `docs/evidence/m20/README.md` (tabla de
  ficheros, hashes); nuevos artefactos `canaries-x86_64-50404236566.log`,
  `canaries-evidence.json`, `canaries-logs.tar.gz`,
  `validate-canaries-x86_64.json`, `s2-canaries-x86_64-50401753095.json`,
  `s2-canaries-aarch64-50401753095.json`, `report-x86_64.json` y
  `report-aarch64-summary.json`, además de la evidencia 16 KiB previa.

## 9. Límites, bloqueados y siguientes pasos

- **No cerrado / bloqueado**: B6 (hardware no disponible; sin medición en
  teléfono; `tx status` offline; comando TX en `BLOCKERS.md:13`); B22/16 KiB
  (emulación x86_64 16 KiB defectuosa en kernel: BUG/panic 6.6.50 API35;
  WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1; no bloquea release
  4 KiB; APK oficial v0.118.3 y aarch64 físico 16 KiB pendientes upstream; no
  PASS del full 16 KiB; último run `50373734861` 69 PASS/0 FAIL y timeout
  124); B13/B14 (límites de API GitHub/hosting de NAR, sin GC automático);
  B19 mitigado por lote sin identificación del tar histórico. Catálogo:
  recovery de 17 errores legacy resuelto (`b431e14`), sin publicar; canarios
  AVD `50404236566` success y validación local 0 errores; lote S2 estático
  19/19 clasificado.
- **Sin cambios de alcance**: no se añaden `verified-s2` ni recetas nuevas,
  no se declara compatibilidad nixpkgs verificada, no se tocan `site/`,
  `.github/`, `scripts/`, `tests/`, `pins/`, `s2/`, `nix/`, `catalog/` en
  este commit documental; el flujo de canarios/lote S2 es código ya integrado
  en `main` `3028358`. Release estable `v0.2.1-m19` y
  `pins/termux-nix-v0.2.1-m19.json` intactos; no se borran ni automatizan NAR.
- **Siguiente paso**: follow-up para release consolidada y Native UX
  (pendientes de integrar; no declarar); B6 sigue bloqueado hasta medición
  real en teléfono (`tx status` offline); si `mode=full` 16 KiB se retoma,
  revisar `pagesize.log` (`kernel=6.12.x`) y `emulator.log`; aarch64 runtime y
  16 KiB pendientes.
