# Matriz de pruebas priorizada (M16, corte 2026-12-18, bootstrap m19)

Complementa [`TESTING.md`](../TESTING.md) (niveles de evidencia),
[`docs/ANDROID-VALIDATION.md`](ANDROID-VALIDATION.md) (procedimiento AVD y
benchmarks) y [`docs/CI-PIPELINE.md`](CI-PIPELINE.md) (workflows y targets).
No sustituye a `dev/device-validate-m11.sh`, `ci/flake-eval.sh`,
`ci/android-smoke.sh`, `ci/android-full.sh` ni `ci/android-bench.sh`: fija qué
se ejecuta, con qué prioridad y qué evidencia existe **hoy**.

Etiquetas de entorno: **estático** = host/lint (sin Nix ni Android); **CI
Linux** = runner Ubuntu con Nix oficial 2.36.0 y store lógico (no dispositivo
Android); **AVD** = emulador Android x86_64 con Termux debug/`run-as` en CI;
**Termux Runtime** = nivel 2 (`TESTING.md:8-13`); **teléfono** = SM-G781U
aarch64, Android 13, SELinux Enforcing, reanudable y agrupado
(`AGENTS.md` de Termux/Nix). Coste: **rápido** (<1 min), **medio** (minutos,
CI/AVD), **caro** (AVD completo, compilación, teléfono/benchmark; requiere
`setsid`/log en disco y no asumir conexión).

## Estado de ejecución CI y AVD (corte 2026-12-18, bootstrap m19)

Runs verdes confirmados; lo no ejecutado queda pendiente. Corte anterior
2026-12-17 (`a52e715`): `flake-eval` `50139759319`/`50154723369` success en
ambos arches (`eval-smoke` FAILS=0, `flake-commands`/`flake-remote` FAILS=0,
`cli-compat` PASS=54 SKIP=2 FAIL=0, `s2-canaries` 13/13 clasificados: 0
autonomous, 2 path-adaptable ripgrep/zlib, 6 rebuild-required, 5 special).

Estado vigente (2026-12-18 cierre de sesión, bootstrap m19):

- **AVD x86_64 con bootstrap m19** (commit `6f9cd41`; snapshot final
  `9ae1aa95…`): `mode=full` **`50247576991` success `FAILS=0`** (193 PASS,
  2 SKIP; log `docs/evidence/m19/full-50247576991.log`; el intento previo
  `50244981877` falló 1 aserción de restauración Fase E por una carrera del
  motor tras SIGKILL, corregida con tests); `mode=bench` **`50244985688`
  `BENCH OK`** (log/TSV `docs/evidence/m19/`; `hello_cold` 7.857 s,
  `ripgrep_cold` 4.117 s, `remove_ripgrep` 3.025 s, `rollback` 2.322 s,
  `profile add` 2.447 s, `activation_noop` 0.201 s, `upgrade_noop`
  0.347/0.341 s, `gc` 0.162 s; perfil grande 117 paquetes neovim 7.579 s y
  fixture v1/v2 4.396/2.416 s); `mode=m15` **`50244989868` `FAILS=0`**
  (npm 12.2.3 publicado, offline `ms 2.1.3`, ejecución con node); `mode=s2`
  **`50244994748` `FAILS=0`** (P1/P1-publicado de ripgrep y zlib);
  `mode=remote` **`50246023583` `FAILS=0`** (agregador final `50b7fa7e…`,
  snapshots `9ae1aa95…`/`1773173c…`, M16 en Android).
- **S2 vigente**: `s2-ripgrep` (binding `5l6kwj5i…`, build `50218401752`,
  P1 `50220527508`, `s2-package` `50222568419`) y `s2-zlib` (binding
  `i1wq6hq6…`, build `50222568419`, P1 funcional publicado `50240735426`
  `FAILS=0`, `s2-package` `50242401836` success `bindingMatches=true`,
  `bindingMismatches=[]`) son `verified-s2` vigentes solo x86_64 4 KiB;
  aarch64 `static:autonomous`; snapshot final `9ae1aa95…` expone ambos.

Estado M20 (corte documental 2026-12-18, rebasado sobre `main` `3028358`;
commits M20 en `789c24c`):

- **Canarios AVD `mode=canaries` `50404236566`** (main `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
  **success**; `canaries-x86_64-50404236566.log` **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`); 22 canarios/8 familias, 22/22 executable PASS, 21/21
  functional PASS (`nano` functional SKIP honesto). Validación local
  `--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
  `contradictions=0`; `functional=20`, `executable=1`, `autonomous-verified=2`
  (`ripgrep`, `zlib`), `installable=3040`, `incompatible=1`
  (`octomap-static`), `published=0`, total 3064. Run previo `50401482262`
  18 PASS/4 FAIL (`libiconv`, `cmake`, `vim`, `neovim`) corregido en
  `1268064`/`3028358` (histórico). Evidencia `canaries-x86_64-50404236566.log`,
  `canaries-evidence.json`, `canaries-logs.tar.gz`,
  `validate-canaries-x86_64.json`.
- **Lote S2 estático** (`flake-eval` `50401753095` success, x86_64 y aarch64):
  default `ci/s2-canaries.sh` 19 canarios (13 base + `zstd`, `liblzma`,
  `xz-utils`, `pcre2`, `gzip`, `bzip2`), clasificación **19/19** en ambas
  arquitecturas: 0 `autonomous`, 6 `path-adaptable` (`ripgrep`, `zlib`,
  `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 `rebuild-required` (`hello`,
  `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`, `curl`), 5
  `special` (`bash`, `git`, `jq`, `nano`, `neovim`); `verified-s2`
  existentes intactos, sin recetas nuevas; aarch64 runtime/16 KiB pendientes.
  JSON `s2-canaries-x86_64-50401753095.json`/`s2-canaries-aarch64-50401753095.json`.
- **Catálogo/recovery**: canarios publicados x86_64/aarch64 rc=0; completa
  x86_64 previa a recovery rc=1 con `errors=17` legacy; `recover-catalog-deps.py`
  (30 tests OK, `b431e14`) x86_64 0 errores/3061 installable/1 incompatible/2
  autonomous-verified/0 published, aarch64 0 errores/3067 installable/1
  incompatible/1 published (`gitea` conflicto real 28.5.0 vs 28.4.0); reports
  `report-x86_64.json` y `report-aarch64-summary.json`.
- **Compat externa**: `scripts/compat-audit.py` 23 tests locales, sin Nix
  real/AVD (`docs/EXTERNAL-COMPATIBILITY.md`); no verifica nixpkgs.
- **Alcanzabilidad dry-run**: `scripts/cache-reachability.py` 18 tests;
  corrida real 3 índices/9971 assets → 9966 paths protegidos, 0 huérfanos,
  0 candidatos, `delete_capable=false`.
- **Transacción**: `TERMUX_NIX_FAULT_AT` 14 puntos SIGKILL (incluye `before-maint-migrate` para el límite M21→M22) y tests Python+Bash;
  8 fallos Bash preexistentes de `NoopFastPathTests` comparados contra
  baseline `73afef8` (no ocultos).
- **Tests locales M20**: `Ran 93 tests in 24.935s / OK`, `Ran 77 tests in
  12.352s / OK`, `tests/test_recover_catalog_deps.py` 30 tests OK.
- **CI y 16 KiB**: `lint` `50404227483` success sobre `3028358`; `lint`
  `50398577443` success `b431e14`; `lint` `50401476137` success `6451d7a`;
  `lint` `50401753200` success `3def2d1`; `flake-eval` `50401753095` success;
  `catalog` `50401475899` success sin builds; `android-emulator` canaries
  `50404236566` success. Histórico: `50364392000` success tras failure RSS de
  `50363543873`; `50365987903`, `50368287729`, `50373726438` success;
  `50371138721` sin resultado final informado; runs `013f9b6` success sin
  relanzar. 16 KiB sin PASS: `50363603389` failure entorno (`/data` ~800 MB),
  `50365998007` failure assert `hasReadColorBufferDma`, `50368296283` flags
  overridden disabled/`AVD_TARGET=unknown`, `50371149105` cmdline-tools 24/
  target OK pero assert/crash-loop `system_server`, `50373734861` 69 PASS/0
  FAIL y cuelgue en `nix flake check local trivial` por WARNING kernel
  `maple_tree.h:748`, timeout 124; ninguno con kernel BUG/panic. **Cierre
  B22**: emulación x86_64 16 KiB defectuosa en kernel; no bloquea release
  4 KiB; APK oficial v0.118.3 y aarch64 físico pendientes upstream. B6
  bloqueado (`tx status` offline); `verified-s2` sin cambios; release
  consolidada/Native UX pendientes de integrar (no declarar); no se borran ni
  automatizan NAR.

Estado histórico (2026-12-18, segunda tanda; bootstrap m18):

- `flake-eval` `50202187634`/`50203978189` y `lint` `50202187846`/`50203079433`
  success; `publish` `50203067239`/`50205254288`/`50208554143` y
  `s2-package` `50199845957`/`50202187561` success.
- `remote-flake` `50210051238` **`RESULTADO: FAILS=0 SKIPS=0`** con agregador
  `e16c22a3…`, snapshots inmutables `54c13c4d…`/`79f753bf…`, histórico
  `64c31ff3…` (previos `50198801351`, `50202849360`, `50204027113`) es el
  último run verde del **estado previo**; las ampliaciones B13/B14
  (`audit-retention`, retención en publish, snapshot firmado gateado,
  `git+https`, par de versiones históricas) están implementadas con tests
  offline, **pendientes de run nuevo tras el merge** (sin PASS nuevo).
  Teléfono físico m18 resolvió flake remoto `tarball+https` con `narHash` y
  jq firmado.
- AVD x86_64:
  - `mode=full` `49985348325`/`50008970975`/`50153305530` **FAILS=0** (último
    con fase D: fixture v1→v2, conffiles, migración, GC, concurrencia; único
    SKIP histórico: upgrade no-op de catálogo base). `50175027554` aparece
    citado en `docs/ANDROID-VALIDATION.md` sin log adjunto en el repo.
  - `mode=bench` `50194438466` **`BENCH OK`** (bootstrap `m18`, 3ª
    optimización): `pkg_upgrade_noop` 0.370 s frío/0.386 s caliente,
    `activation_noop` 0.328 s, `pkg_install_hello_cold` 8.202 s
    (`maint_pre` 1.523 s + `maint_post` 1.431 s),
    `pkg_install_ripgrep_cold` 6.565 s, `nix_profile_add_ripgrep` 4.697 s,
    `pkg_rollback` 5.195 s, `nix_store_gc` 0.094 s; previos `50147135411`,
    `49997853197` y `49985351993`. **Benchmark físico m18 `BENCH OK`**
    (teléfono): `pkg_update` 5.119 s, `hello_cold` 27.446 s (plan 8.276 /
    delta_scan 8.307 / link 4.744 / compact 3.562), `ripgrep_cold` 25.740 s,
    `git_deps_cold` 26.050 s, `pkg_upgrade_noop` 2.459/2.434 s,
    `resolve_flake_hello` 0.231 s, `pkg_reinstall_hello` 10.930 s,
    `remove_ripgrep` 25.130 s, `ripgrep_warm` 25.684 s, `remove_hello`
    24.319 s, `pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s,
    `activation_activate/noop` 1.540/1.539 s, `nix_store_gc` 0.596 s; el
    teléfono ejecuta scripts del bootstrap m18 (sin optimizaciones `5731c56`)
    y es más lento que AVD.
  - `mode=m15` `50198793747` (commit `f5ac066`, flake publicado
    `tarball+https`; C/C++/Autoconf/CMake/Meson reales), `50202722848`
    (plantilla Python), `50209211898` (wrapper Python por symlink, snapshot
    `54c13c4d…`) y **`50229981149` success `FAILS=0`** (snapshot `01aca19b…`,
    `termuxpkgsSha256=06b47de1…`): Rust/Cargo (cfg-if 1.0.5, sysroot),
    Go (uuid v1.6.0, `CGO_ENABLED=1`, TMPDIR/GOTMPDIR, CGO_CFLAGS escapado),
    Node.js (ms 2.1.3 base64/wrapper) y Java/OpenJDK 21 y 17 reales con
    ELF/RUNPATH/wrapper, `npm` SKIP honesto; previos `50154403273`/
    `50007064564`/`49965058332` y diagnósticos `50226431261`/`50228247668`
    históricos.
  - `mode=s2` **`s2-ripgrep` `verified-s2` vigente x86_64 4 KiB**: binding
    completo `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
    `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
    `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, scripts y
    patchelf 0.19.3 `38861b17…`/`3acab15a…`; build reproducible `50218401752`,
    P1 publicado `50220527508` (`FAILS=0`: `termux#s2-ripgrep`, eval/build,
    `rg` en `env -i`, refs/cierre sin `.deb`, firma `--sigs-needed 1`, perfil
    alt/rollback/remove, GC root, `$PREFIX`/store intactos; además
    `termux#s2-zlib` en perfil alterno gen2) y `s2-package` `50222568419`
    success (`autonomy=verified-s2`, `bindingMatches=true`,
    `bindingMismatches=[]`; cache S2 x86_64 4509/aarch64 4775 narinfos);
    snapshot `01aca19b…` incluye `verified-s2`; crítico modo B aprobó con
    condiciones. Histórico `50197791076` (x86_64 4 KiB, snapshot
    `04bc74fc…`) quedó invalidado por patchelf/cambio de receta; P1 parcial
    `50154588355`. `s2-zlib` pasó después a `verified-s2` x86_64 4 KiB
    (build `50222568419`, P1 `50240735426`, `s2-package` `50242401836`; ver
    corte vigente arriba); run `50217416621` falló solo por exigir
    `path-adaptable` (corregido).
  - `mode=smoke` Android 15/16 KiB: fallback `50205220141` **success
    `FAILS=0`** (`ci/termux-16k-extract.sh` bajo `run-as`, `PAGE_SIZE=16384`,
    1502 segmentos ELF64 LOAD >=16 KiB, `nix`/`nix-store` 2.36.0, prefetch
    local, `nix eval 1+1=2`, `builtins.storeDir`, flake search local; SKIP
    honestos de red). APK master `e2b18af…` build/verify `50216747519` (ELF
    ≥16 KiB, bootstrap `2026.02.12-r1`, `zipalign OK`) y smoke
    **`50217694942` success `FAILS=0`** (`PAGE_SIZE=16384`, `manual=0`,
    Nix 2.36, prefetch local, copy firmado hello desde cache y ejecución,
    flake search). `mode=full` master **`50241988373`** (6144 MB + asentamiento
    + `-show-kernel`): 69 PASS Fases A/B/C y luego **kernel BUG**
    `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ←
    `load_elf_binary` ← `execve` de `bash` en `nix flake check local trivial`
    (kernel emulado 6.6.50-android15 `page_shift=14`; evidencia
    `docs/evidence/16k/`; con 3072 MB `50241136261` murió por `lmkd`);
    `50219448508` HTTP 429 Maven Central (Gradle, externo). APK oficial
    v0.118.3 y aarch64 real 16 KiB pendientes upstream (B22).
- Bootstrap vigente **`m19`**: x86_64 `eeebbea2…825f` (113,939,258 B;
  `bootstrap` `50243925389`), aarch64 `65e1d4c9…c216` (111,909,394 B;
  `bootstrap` `50244317067`), `termux-nix 412.6f9cd41584fb` (optimizaciones
  `5731c56`/`2e08b70`). Histórico `m18`: x86_64 `397a4624…b004`, aarch64
  `2d9bb67e…1094` (validado en teléfono físico).
- Catálogo B16 **completo**: **3064/3064 expuestos, 0 gaps (0 lotes)**;
  `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo cabecera);
  snapshot final x86_64
  `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`
  (`publish` `50243360464` success, `generated 2026-12-18T06:54:37Z`);
  aarch64 `1773173c…` (`publish` `50230012487`). Cola final `catalog`:
  `50232435481`, `50234397855`, `50236453407`, `50239021113`,
  `50240633849`, `50241902982` (`487da0d0…`: 3063/1), `50242999370`
  (`atuin` 18.29.0). Histórico: lotes 1..10 (`748474fd…`: 2869/195/5),
  2549/515/13, 2589/475/12, 2466/598/15 y 2410/654/17. `octomap-static` no
  instalable aparte (violación de versión de `octomap`, no es gap del flake).

- Teléfono físico aarch64 SM-G781U (Android 13 SDK 33, aarch64, SELinux
  Enforcing por adb shell, Seccomp 2, PAGE_SIZE 4096): **validado m18** con
  bootstrap `2d9bb67e…1094` instalado por swap firmado (prefijo anterior
  `usr-n`, home conservado); `dev/device-validate-m13.sh --with-interrupt`
  **`RESULTADO: FAILS=0`** (63 PASS, 1 SKIP SELinux por permisos de app; log,
  benchmark y sonda archivados en `docs/evidence/m18/`). Límite: upgrade real
  v1→v2 sobre perfil compartido solo en AVD (`50153305530`); en teléfono
  `nix profile upgrade --all` no-op. Al cierre el dispositivo está
  desconectado a propósito (`adb devices -l` vacío / `tx: no hay dispositivo
  adb online` a las 06:27Z; `docs/evidence/m18/phone-unavailable-2026-12-18.log`):
  B6/M15/16 KiB/benchmark m19 en teléfono BLOQUEADOS por hardware no
  disponible (comando exacto en `BLOCKERS.md` B6).

## P0 — necesarias para cerrar M13 (`pkg` ↔ `nix profile`)

Estas pruebas cubren los requisitos de `docs/PROFILE-MIGRATION.md:25-105` y su
implementación M13 (`docs/PROFILE-MIGRATION.md:107-155`). La matriz AVD existe
(`ci/android-full.sh` fases A/B/C/D y `ci/android-bench.sh`) y se ejecutó en
AVD x86_64: `full` `49985348325`/`50008970975`/`50153305530` (`FAILS=0`) y
`bench` `49985351993`/`49997853197`/`50147135411` (`BENCH OK`). Tests
unitarios M13 (`tests/test_m13_profile.py` 26 tests;
`tests/test_snapshot_update.py` incluido en `lint`) complementan, no
sustituyen, al AVD.

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P0-01 | Migración de perfil legacy (`manifest.nix` de `nix-env`/bootstrap) → `nix profile` sin perder store paths | AVD con bootstrap m12+ y perfil real creado por `nix-env`/bootstrap; `mode=full` | **Existente** `ci/android-full.sh` fase C: `pkg install hello` sobre el perfil compartido creado por el bootstrap (`nix-env`), luego `nix profile list` sin `--profile` y `--json`; complemento unitario `tests/test_m13_profile.py` | PASS: lista JSON parsea, contiene los paths previos, aparece `manifest.json` y la generación anterior queda enlazada. FAIL: error, paths perdidos o ausencia de generación previa | **Verificado parcialmente en AVD x86_64** (run `49985348325`, `FAILS=0`, bootstrap m13): la primera escritura de `nix profile` sobre el perfil legacy (`pkg install hello`) pasó, `nix profile list` (sin `--profile`) y `--json` válidos con hello, `pkg list-installed` coherente; la migración `manifest.nix`→`manifest.json` y la generación previa están cubiertas por `tests/test_m13_profile.py` (Nix simulado), no por aserción explícita del AVD | Medio (AVD) |
| P0-02 | Perfil compartido: `pkg install` visible en `nix profile list` | AVD con bootstrap m12+, catálogo firmado y flake local; `mode=full`; teléfono para revalidar | **Existente** `ci/android-full.sh` fase C: `pkg update; pkg install hello`; `nix profile list` y `nix profile list --json`; `pkg list-installed`; ejecución de `hello`; unitario `tests/test_m13_profile.py` | PASS: `hello` y su cierre aparecen en `nix profile list --json` y en `pkg list-installed`; perfil legible por ambas interfaces. FAIL: `nix profile list` falla, no ve el path o el perfil queda incompatible | **Verificado en AVD x86_64** (runs `49985348325` y revalidación `50008970975`, ambos `FAILS=0`): PASS de `pkg install hello`, `hello ejecuta`, `nix profile list (sin --profile)`, `nix profile list --json válido/incluye hello`; teléfono y aarch64 real pendientes | Medio (AVD) / caro en teléfono |
| P0-03 | Perfil compartido: `nix profile add termux#hello` visible en `pkg list-installed` | AVD con bootstrap m12+, registro `termux` local y cache publicada; `mode=full` | **Existente** `ci/android-full.sh` fase C: `nix profile add termux#ripgrep`; `rg` inmediato en PATH; `pkg list-installed`; luego `pkg remove ripgrep` + ausencia en `nix profile list`; unitario `tests/test_m13_profile.py` | PASS: tras `nix profile add` el paquete aparece en `pkg list-installed` y su binario ejecuta en la misma sesión; FAIL: una interfaz no lo ve o falla el parseo | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `nix profile add termux#ripgrep`, ejecución inmediata de `rg`, `pkg list-installed muestra ripgrep`, `pkg remove ripgrep`, ausencia en `nix profile list`/PATH; `nix profile add` en CI `49947196039`; teléfono físico m18: `nix profile add`/remove/rollback y perfil adicional en `dev/device-validate-m13.sh --with-interrupt` (`FAILS=0`; log `$HOME/m18-validate/validate-clean.log`) | Medio (AVD) |
| P0-04 | Eliminación cruzada en ambas direcciones | AVD con P0-02/P0-03; `mode=full` | **Existente** `ci/android-full.sh` fase C: `pkg remove ripgrep` → ausente en `nix profile list`/PATH; `nix profile remove hello` → ausente en `pkg list-installed`; unitario `tests/test_m13_profile.py` | PASS: cada orden borra el paquete y ambas interfaces coinciden; generación coherente y rollback disponible. FAIL: queda path en una interfaz, error de perfil incompatible o archivo residual | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `pkg remove ripgrep` con `rg` ausente de `nix profile list` y de PATH; `nix profile remove hello` con `pkg list-installed` sin hello; teléfono físico m18: remove/rollback y pkg rollback ripgrep PASS (`FAILS=0`; log `$HOME/m18-validate/validate-clean.log`) | Medio (AVD) |
| P0-05 | Actualización cruzada (catálogo v1→v2) con una sola generación visible y procedencia flake | AVD con fixture local de dos versiones (`ci/android-full.sh` fase D) o catálogo con dos versiones | **Existente**: `ci/android-full.sh` fase D crea flake local `foo` v1/v2 con `builtins.derivation` y snapshots; prueba `pkg install foo`→`pkg upgrade`→`pkg rollback` y `nix profile upgrade --all`/rollback en perfil adicional (`docs/ANDROID-VALIDATION.md`); unitario `tests/test_m13_profile.py` | PASS: ambas interfaces ven v2, una sola generación nueva visible, procedencia conservada, rollback vuelve a v1 y no quedan generaciones intermedias rotas. FAIL: estado divergente o generación intermedia visible | **Verificado en AVD x86_64** (run `50153305530`, commit `e2c9e5b`, bootstrap `ce16af8f…`, `FAILS=0`): fixture v1/v2 PASS (`pkg install foo`, `pkg upgrade`, rollback, `nix profile upgrade --all`, perfil adicional, procedencia); `pkg upgrade` no-op del catálogo base sigue `SKIP` honesto | Medio (AVD) |
| P0-06 | Ejecución inmediata tras instalar por cualquiera de las dos vías y PATH/login shell | AVD con bootstrap m12+; `mode=full` en una única sesión de login | **Existente** `ci/android-full.sh` fase B/C: login shell/PATH/`$HOME/.nix-profile`; `pkg install hello && hello`; `nix profile add termux#ripgrep` + `rg` inmediato; `pkg files/info`; `nix shell`/`nix run`; unitario `tests/test_m13_profile.py` | PASS: `hello` ejecuta inmediatamente tras `pkg install`; tras `nix profile add` el binario ejecuta en la misma sesión; PATH de login empieza por `$PREFIX/bin` y `pkg` no es el de APT; FAIL: comando no encontrado o APT gana en PATH | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): fase B login/PATH/`pkg` shim/registro `termux`; `hello` y `rg` ejecutan inmediatamente en la misma sesión; `nix shell`/`nix run`; teléfono M11 previo `pkg install`→`hello` | Medio (AVD) |
| P0-07 | Rollback cruzado y atomicidad por transacción | AVD con generaciones previas; `mode=full`; teléfono para revalidación | **Existente** `ci/android-full.sh` fase C: `nix profile rollback` restaura hello y ejecuta; `pkg remove hello` + `pkg rollback` restaura hello; comparar `pkg list-installed`, `nix profile list --json` y `$PREFIX/bin/hello`; unitario `tests/test_m13_profile.py` | PASS: rollback de cualquiera de las dos interfaces restaura el estado previo visible en ambas y una transacción = una generación visible. FAIL: desacople, pérdida de paths o generación intermedia que rompa rollback | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `nix profile rollback` y `pkg rollback` restauran hello y ejecutan; remove+rollback cruzados; teléfono físico m18: `nix profile rollback`/`pkg rollback` (incl. ripgrep) PASS (`FAILS=0`; log `$HOME/m18-validate/validate-clean.log`) | Medio (AVD) |
| P0-08 | Recuperación tras interrupción (SIGKILL) en `pkg` y en `nix profile` | AVD o teléfono con transacción agrupada; `mode=full`; `setsid`/kill de grupo y log en disco | **Existente** `ci/android-full.sh` fase C: `pkg install git` en background, `SIGKILL` tras `INTERRUPT_DELAY` (3 s), reintento, `nix-store --verify --check-contents` y `pkg list-installed`; unitarios `tests/test_bootstrap_switch.py`/`tests/test_m13_profile.py`; `tests/test_activation.py` cubre SIGKILL durante postinst del delta | PASS: no queda lock bloqueando (`flock` liberado), perfil legible, reintento completa y no se pierde el estado anterior. FAIL: espera bloqueada, manifest corrupto o activación incoherente no recuperable | **Verificado en AVD x86_64** (runs `49985348325`/`50008970975`/`50153305530`): SIGKILL a `pkg install git`, reintento, `nix-store --verify --check-contents`, `git version`; paridad fast/fallback de rollback manual tras SIGKILL en `tests/test_activation.py`; sin prueba específica de SIGKILL durante `nix profile add/remove` nativo | Caro (teléfono) / medio AVD |
| P0-09 | Benchmarks reales de las transacciones M13 y activación incremental | AVD (`mode=bench`) y teléfono (reanudable), prefijo instalado; `TERMUX_NIX_TIMING=1` | **Existente** `ci/android-bench.sh`: TSV `operation<TAB>seconds<TAB>notes`; mide `pkg_update`, `pkg_install_*`, `pkg_remove_*`, `pkg_rollback`, `nix_profile_add_ripgrep`, `activation_activate`, `nix_store_gc` | PASS: cada operación termina y reporta tiempos; comparar baseline/post y registrar fases (`delta_scan`/`unlink`/`link`/`maint_*`) | **Medido en AVD x86_64**: baseline `49985351993`, post fast-path `49997853197`, 2ª optimización `50147135411` (`BENCH OK`); **última 3ª optimización `50194438466`** (bootstrap `m18`, `BENCH OK`): `pkg_upgrade_noop` 0.370 s frío/0.386 s caliente (antes 22.34 s), `activation_noop` 0.328 s, `pkg_install_hello_cold` 8.202 s, `pkg_install_ripgrep_cold` 6.565 s, `nix_profile_add_ripgrep` 4.697 s, `pkg_rollback` 5.195 s, `nix_store_gc` 0.094 s. **Benchmark físico m18 `BENCH OK`** (teléfono; scripts bootstrap m18 sin `5731c56`, más lento): `pkg_update` 5.119 s, `hello_cold` 27.446 s (plan 8.276/delta_scan 8.307/link 4.744/compact 3.562), `ripgrep_cold` 25.740 s, `git_deps_cold` 26.050 s, `pkg_upgrade_noop` 2.459/2.434 s, `resolve_flake_hello` 0.231 s, `pkg_reinstall_hello` 10.930 s, `remove_ripgrep` 25.130 s, `ripgrep_warm` 25.684 s, `remove_hello` 24.319 s, `pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s, `activation_activate/noop` 1.540/1.539 s (`noop_check` 1.001/0.998 s), `nix_store_gc` 0.596 s. **m19 `mode=bench` `50244985688` `BENCH OK`** (log/TSV en `docs/evidence/m19/`): `pkg_update` 3.847 s, `pkg_install_hello_cold` 7.857 s (`maint_pre` 1.454 + `maint_post` 1.371), `pkg_install_ripgrep_cold` 4.117 s (`plan` 0.505/`delta_scan` 0.509/`link` 0.737/`compact` 0.228), `pkg_remove_ripgrep` 3.025 s, `pkg_rollback` 2.322 s, `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s, `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s, perfil grande 117 paquetes (neovim 7.579 s) y fixture v1/v2 (4.396/2.416 s). Histórico AVD: `50147135411` con `activation_activate` 2.39 s, `delta_scan` 1.17–1.33 s, `unlink` 0.21–0.23 s, `pkg_install_ripgrep_cold` 8.27 s, `pkg_rollback` 4.07 s | Caro (teléfono + AVD) |
| P0-10 | Actualización transaccional `pkg update` con snapshot firmado (catálogo+flake+histórico) | Unitario/CI y AVD (`mode=full`); mirror HTTP local con claves de prueba para casos de fallo; publicador `scripts/publish-cache.sh` | **Existente**: `tests/test_snapshot_update.py`; cliente `scripts/termux-nix` (`snapshot_check`, `snapshots/<id>`, `current`); publicador `scripts/publish-cache.sh` (snapshot firmado, archivo por sid con manifest/nix-cache-info/narinfo-index, assets raíz por arch, reintentos rc=75); AVD `ci/android-full.sh` `pkg update` real | PASS unitario: snapshot válido/rechazo incoherencia/firma/arquitectura/mezcla; PASS publicador: snapshot firmado, histórico y no-op idempotente; FAIL: mezcla o acepta sin firma | **Verificado parcialmente**: publish x86_64 `50142857003` success (snapshot `b2f77fbf…`) y aarch64 `50145382778` success idempotente (`2e9553ba…` unchanged), ambos `VERIFY-REMOTE-OK`; bootstrap m13 `50152464626`/`50152471076` verificaron snapshot; AVD `pkg update` real en `mode=full`; fallos inyectados de firma/mezcla en AVD solo cubiertos por tests unitarios | Medio |
| P0-11 | Perfiles adicionales, colisiones del perfil y PATH/shells | AVD con bootstrap m13; `mode=full`; shells `bash`, `sh` | **Existente** `ci/android-full.sh` fase C/D: `nix profile add --profile $HOME/alt-profile termux#hello`, perfil adicional `foo` v1/v2 y concurrencia; fase B login/PATH; `nix shell`/`nix run`; `nix flake check` trivial; colisiones cubiertas por `tests/test_activation.py` y conflicto real de `nix profile` (nano semilla) resuelto en test | PASS: perfil alterno aislado y genera su propia generación; `pkg` no queda tapado; `nix shell`/`nix run` funcionan; locks libres | **Verificado en AVD x86_64** (runs `49985348325`/`50008970975`/`50153305530`): perfiles adicionales y concurrencia `pkg`+`nix profile` (solapamiento=1) PASS, sin locks retenidos; shells `fish`/`zsh` y colisión explícita entre dos paquetes con fichero común en `nix profile add` quedan sin cubrir | Medio (AVD) |
| P0-12 | Revalidación P0 en teléfono físico aarch64 | Teléfono SM-G781U con bootstrap M13; transacciones agrupadas, `setsid`, log en disco; asumir desconexión | **Existente** `dev/device-validate-m13.sh` (reanudable, `setsid`/log, sin root/builds; interrupción opcional); base `dev/device-validate-m11.sh` | PASS: `FAILS=0` en log del teléfono con uid app, SELinux Enforcing, `Seccomp: 2`; FAIL: divergencia o caída | **Verificado en teléfono físico SM-G781U (2026-12-18, bootstrap m18 aarch64 `2d9bb67e…1094`)**: Android 13 SDK 33, aarch64, SELinux Enforcing verificado por adb shell, Seccomp 2, PAGE_SIZE 4096; swap firmado (prefijo anterior `usr-n`, home conservado); `dev/device-validate-m13.sh --with-interrupt` **`RESULTADO: FAILS=0`** (63 PASS, 1 SKIP SELinux por permisos de app; log `$HOME/m18-validate/validate-clean.log`): pkg update/install hello/remove/rollback, nix profile add/remove/rollback, pkg rollback ripgrep, upgrade no-op, perfil adicional, GC, `nix profile upgrade --all` compartido (rc=0, sin actualizaciones pendientes), firmas de caché (`nix store verify --sigs-needed 1` hello/ripgrep/jq), flake remoto `tarball+https` con `narHash` y jq firmado, SIGKILL de `pkg install git` + recuperación, `nix-store --verify --check-contents`; sonda syscall en `$HOME/m18-syscall-probe.json`. Límite: upgrade real v1→v2 sobre perfil compartido solo en AVD (`50153305530`); en teléfono fue `nix profile upgrade --all` no-op | Caro (teléfono, reanudable) |

## P1 — M14 (paquetes autónomos S2) y P1 M15 (`termuxpkgs`)

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P1-01 | Paquete autónomo S2: ejecutar desde store sin materializar `$PREFIX` ni añadir el cierre al perfil | Clasificador y adaptador listos; AVD `mode=s2` | **Existente**: `scripts/classify-autonomy.py`, `scripts/s2-adapt.py`, `ci/s2-canaries.sh`, `ci/android-s2.sh`, `tests/test_classify_autonomy.py` (47), `tests/test_s2_adapt.py` (11); run CI `50139759319` (13 canarios: 0 autonomous, 2 path-adaptable ripgrep/zlib, 6 rebuild-required, 5 special) | PASS: binario adaptado ejecuta con `env -i` sin `$PREFIX/lib`, `$PREFIX` sin cambios, root/GC conserva el adaptado, clasificación del adaptado autónoma. FAIL: necesita `$PREFIX/lib` o falta dependencia | **`s2-ripgrep` `verified-s2` vigente x86_64 4 KiB (2026-12-18)**: binding `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`, `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`, `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, scripts y patchelf 0.19.3 `38861b17…`/`3acab15a…`; build reproducible `50218401752`; P1 publicado `50220527508` `FAILS=0` (eval/build `termux#s2-ripgrep`, `rg` en `env -i`, refs/cierre sin `.deb`, firma `--sigs-needed 1`, perfil alt/rollback/remove, GC root, `$PREFIX`/store intactos; además `termux#s2-zlib` instalado en perfil alterno gen2); `s2-package` `50222568419` success (`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]`; cache S2 x86_64 4509/aarch64 4775 narinfos); snapshot `01aca19b…` expone `verified-s2`; crítico modo B aprobó con condiciones. Histórico `50197791076` invalidado por patchelf/cambio de receta. `s2-zlib` es `verified-s2` vigente x86_64 4 KiB (binding `i1wq6hq6…`, `narHash sha256:0fgf8m0g…`, build `50222568419`, P1 publicado `50240735426` `FAILS=0`, `s2-package` `50242401836` success `bindingMatches=true`); aarch64 queda `static:autonomous`. Histórico `50217416621` falló solo por exigir `path-adaptable` (corregido). Límite sin reproducibilidad bit a bit prometida; aarch64/16 KiB y M15/S2-zlib P1/16 KiB en teléfono pendientes | Caro (AVD/build) |
| P1-02 | `nix develop` / `mkShell` / `print-dev-env` con entorno mínimo (bash, coreutils, compilador) | AVD con flake de prueba local y toolchain `termuxpkgs` publicado | **Existente**: `mkShell` y `devShells.default` condicional (`scripts/gen-flake.py`; `nix/termuxpkgs/default.nix`), `ci/android-m15.sh` ejecuta `nix develop path:$proj --command bash -c` y `nix print-dev-env --json` | PASS: shell arranca sin `/bin/sh` host, variables/herramientas presentes y `--command` rc=0; FAIL: depende de `/bin/bash` host o no resuelve stdenv | **`nix develop (mkShell)` y `print-dev-env` reales PASS en AVD** (`49965058332`, `50007064564`, `50154403273`, `50198793747`): bash/coreutils en PATH y `shellHook`; `print-dev-env --json` válido con 68 variables y rutas del store (run `50198793747`) | Medio (AVD) |
| P1-03 | `stdenv`/toolchain `termuxpkgs`: construir derivación C/C++ real desde fuente y ejecutarla | AVD con toolchain declarativo del catálogo | **Existente**: biblioteca `nix/termuxpkgs/` (contexto `appendContext`, toolchain sysroot/resource/CC/CXX declarativos), `ci/android-m15.sh` (store inicial sin toolchain, `NIX_CONFIG` http2=false, sin prefetch manual), `eval-smoke` en CI | PASS: build desde fuente produce ELF Bionic sin glibc que ejecuta en AVD, sin `.deb` nuevos; FAIL: stdenv ausente, glibc o fallo de toolchain | **Verificado en AVD x86_64** (`mode=m15` `50198793747`, commit `f5ac066`, `m18`, `FAILS=0`): flake publicado por `tarball+https`, toolchain materializado automáticamente desde cache firmada sin `.deb` nuevos, C/Bionic, C++/libc++, Autoconf/Automake (`autoreconf -fi`+`./configure`+`make install`), CMake real, Meson/Ninja real (receta `recipes.meson` 1.12.1 pin sha256) y plantilla Python `buildPythonApplication` (`50202722848` y `50209211898`, `FAILS=0`, incluida ejecución por symlink con `readlink`), `env -u LD_LIBRARY_PATH` OK, `nix develop`; CI `50154723369` eval-smoke `inputDrvs` OK. **`mode=m15` `50229981149` success `FAILS=0`** (snapshot `01aca19b…`, `termuxpkgsSha256=06b47de1…`): Rust/Cargo (cfg-if 1.0.5), Go (uuid v1.6.0, CGO_ENABLED=1, TMPDIR/GOTMPDIR), Node.js (ms 2.1.3 base64/wrapper) y Java/OpenJDK 21 y 17 reales con ELF/RUNPATH/wrapper; `npm` SKIP honesto en aquel snapshot. **m19 `mode=m15` `50244989868` success `FAILS=0`** (snapshot `9ae1aa95…`, log `docs/evidence/m19/m15-50244989868.log`): mismo flujo publicado con **`npm` validado** (`nix build termux#npm` 12.2.3, `--version`, instalación offline `ms 2.1.3` y ejecución con node; `npm-ms-ok`); `50242018101` falló solo el bloque npm por `LD_LIBRARY_PATH` de `node` (corregido). M15/16 KiB en teléfono y aarch64 en AVD pendientes (base M13/m18 del teléfono validada; teléfono desconectado al cierre) | Caro |
| P1-04 | Flake `termux`: `apps`, `devShells`, `templates`, `checks` completos y `nix flake check` | CI Linux con Nix oficial y cache firmada; AVD para `nix run` | **Existente**: salidas en `scripts/gen-flake.py`; `ci/flake-eval.sh`, `ci/flake-commands.sh`, `ci/flake-remote.sh`; `nix flake check --no-build` del catálogo y check trivial con build | PASS: `flake check`/`show`/`metadata`/`init`/`new` y `nix run` AVD funcionan; FAIL: salida ausente/check falla | **Verificado en AVD** (`mode=m15` `50198793747`, `50202722848`, `50209211898` y **`50229981149`**, `FAILS=0`): `flake show --all-systems` (packages/apps/devShells/checks/templates), `flake check` con build real de checks canario, `nix run #hello`, `flake init -t` + lock con `narHash` para default/cxx/autotools/cmake/meson/python/rust/go/node/java; Rust/Go/Node/Java y OpenJDK 21/17 validados en `50229981149` (snapshot `01aca19b…`). **M16 remoto** **`50219656058` (`FAILS=0 SKIPS=0`)**: agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`, coherencia, `git+https://github.com/NixOS/templates`, par `ruff 0.17.7` (`b2f77fbf…`)/`0.17.8`, snapshot firmado/índice archivado, actualización independiente aarch64 y auditoría de retención en job aparte; previos `50198801351`/`50202849360`/`50204027113`/`50210051238` históricos. CI `flake-commands`/`flake-remote` PASS (`50139759319`/`50154723369`) | Medio (CI)+AVD |
| P1-05 | Paquetes propios (`nix`, `libblake3`, `termux-nix`) y su actualización en el flake | CI Linux con catálogo publicado que incluya paths propios | **Existente parcial**: catálogo/`own-cache` con `nix`, `libblake3`, `termux-nix` (publish x86_64 `50142857003` procesó own-cache nuevos), `pkg upgrade termux-nix`; el flake generado expone solo paquetes de `packages.json` y aún no los tres propios | PASS: los tres aparecen en flake y sustituyen desde cache; FAIL: faltan | **No completado**: los propios siguen en catálogo/cache (`own-cache`), no derivados en el flake; pendiente (`docs/FLAKE-DESIGN.md`) | Medio |
| P1-06 | Overlays de Nix (`overlays.default`) y validación en flake | CI Linux con flake de prueba que declare overlay + paquete | **Existente parcial**: `nix/termuxpkgs/overlays.nix` evaluado en `eval-smoke` (`50154723369` PASS, `FAILS=0`); `lib.termuxpkgs` expuesto; no hay output `overlays.default` en el flake | PASS: overlay evalúa y paquete resultante construye/sustituye; FAIL: flake check/output ausente | **Biblioteca overlays + eval CI PASS**; `flake check` y build de paquete por overlay pendientes; el overlay de recetas sigue en `packages/` | Rápido/medio (CI) |

## P2 — consolidación (flakes históricos, multiarch, CLI amplia, migraciones, catálogo)

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P2-01 | Flake histórico/pinneable y subcomandos de flake (`metadata`, `update`, `lock`, `archive`, `init`, `new`) | CI Linux con Nix oficial y flake local/remoto de prueba; AVD para `path:` | **Existente**: `ci/flake-commands.sh` y `ci/flake-remote.sh`; snapshots por sid y archivo en `catalog-snapshots` (manifest/nix-cache-info/narinfo-index/flake) con retención 20 | PASS: todos los comandos devuelven 0, lock/pin reproducen outPath sin `.deb`; FAIL: comando ausente o pin roto | **Verificado en CI/AVD**: `flake-commands`/`flake-remote` PASS (`50139759319`/`50154723369`); snapshots publicados (`b2f77fbf…`/`2e9553ba…`, luego `04bc74fc…`/`79f753bf…`); `mode=m15` `50198793747` valida `flake lock` de proyectos externos contra el flake publicado por `tarball+https` con `narHash`; `remote-flake` `50198801351` valida recuperación histórica de snapshot y lockfile de proyecto contra el agregador multiarch | Medio |
| P2-02 | Flake remoto multiarch y de terceros (`github:`, `git+https:`) con input git/flake.lock | CI Linux (red GitHub), AVD para `build/run` de canario | **Existente**: `ci/flake-remote.sh` fixture multiarch, lock/pin/update, `github:NixOS/templates` con SKIP honesto si red/rate limit; agregador remoto oficial `termux-multiarch-latest.json`/tarball inmutable publicado con `narHash` y pins | PASS: resuelve lock, evalúa ambos sistemas, pin reproducible y github; FAIL: fetcher/lock roto | **Verificado en CI** (`remote-flake` **`50219656058` `FAILS=0 SKIPS=0`**; previos `50198801351`/`50202849360`/`50204027113`/`50210051238` históricos): agregador `4ffa70a3…`, snapshots inmutables `88fec2b9…`/`79f753bf…`, coherencia del agregador vigente, lock remoto con `narHash`, outPaths/hello multiarch, tarball inmutable, `flake check --all-systems` real, plantillas, recuperación histórica y actualización independiente aarch64, **`git+https://github.com/NixOS/templates`** con `rev`/`narHash`, par histórico **`ruff 0.17.7` (snapshot `b2f77fbf…`) vs `0.17.8` (`88fec2b9…`)**, snapshot firmado + índice archivado y auditoría de retención en job aparte. Fixture y `github:` PASS en `50154723369`. Teléfono m18 resolvió flake remoto `tarball+https` con `narHash`/jq firmado; **AVD `mode=remote` `50246023583` success `FAILS=0`** (bootstrap m19; agregador final `50b7fa7e…`, snapshots `9ae1aa95…`/`1773173c…`, latest/tarball sha256, metadata/archive/show, hello build+ejecución+firma, `flake.lock` proyecto externo; log `docs/evidence/m19/m16-50246023583.log`). Histórico `50244999497` falló solo por exigir `legacyPackages` en `flake show --json` (corregido). B13/B14 abiertos como infraestructura (sin GC automático de NAR huérfanos); teléfono pendiente (desconectado al cierre) | Caro (red+AVD) |
| P2-03 | Compatibilidad CLI amplia (store, profile extras, registry, config, hash/nar/derivation, log/why-depends) | CI Linux (Nix oficial con store lógico Termux) | **Existente**: `ci/cli-compat.sh` cableado en `flake-eval.yml` | PASS: cada caso con salida/efecto real; FAIL: crash o comportamiento no documentado | **Verificado en CI** (`50139759319`, x86_64+aarch64): `PASS=54 SKIP=2 FAIL=0`; SKIP honestos `copy-sigs` (sin cache firmada en ese paso) y `nix-copy-closure` (ssh); `submit-output` sin prueba; no sustituye AVD/teléfono | Medio (CI)+AVD |
| P2-04 | Migraciones y rollback de catálogo/flake/índice publicados (snapshot, B16 x86_64, firmas) | CI Linux con mirror/release de prueba y claves efímeras; AVD para `pkg update` | **Existente parcial**: `scripts/publish-cache.sh` (reintentos/rc=75, snapshot idempotente, archivo histórico verificado, retención 20), `scripts/termux-nix` cliente, `tests/test_snapshot_update.py`; AVD `pkg update` real | PASS: índice/firma/catálogo/flake/snapshot consistentes; fallo deja estado anterior y no hay churn; FAIL: publicación parcial o acepta sin firma | **Verificado parcialmente**: publish x86_64 `50142857003` success (procesó tar pendiente + own-cache nuevos), aarch64 `50145382778` success idempotente (`unchanged`), ambos `VERIFY-REMOTE-OK`; bootstrap `50152464626`/`50152471076`; AVD `pkg update` en full `50153305530`; fallos inyectados de firma/mezcla en AVD solo unitarios; B16 abierto | Medio |
| P2-05 | Ampliación y auditoría del catálogo: sincronizar x86_64 (B16), `octomap-static`, cobertura | CI (catalog/publish) + teléfono para muestreo | **Existente**: `scripts/audit-catalog.py`, lotes `catalog.yml`; `catalog`/`publish` de esta ronda procesaron catálogo/own-cache | PASS: `pendientes=0` donde deba, cada convertido con narinfo; FAIL: pendientes silenciosos | **Completo (B16 cerrado)**: **3064/3064 expuestos, 0 gaps (0 lotes)**; `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo cabecera); snapshot final `9ae1aa95…` (`publish` `50243360464` success); aarch64 `1773173c…`; cola final `50232435481`, `50234397855`, `50236453407`, `50239021113`, `50240633849`, `50241902982`, `50242999370` (`atuin` 18.29.0), todos `catalog` success; `docs/CATALOG-SYNC.md`. Histórico: lotes 1..10 (2869/195/5), 2549/515/13, 2589/475/12, 2466/598/15 y 2410/654/17. `octomap-static` no instalable aparte (violación de versión `octomap=1.10.1` vs 2.0.1; no es gap del flake) | Caro |
| P2-06 | Constructores remotos / SSH (`builders`, `ssh://`, `nix-store --serve`, `nix-copy-closure`) | CI Linux con dos runners/ssh | **Propuesto** `ci/remote-builder.sh`; `cli-compat` marca `nix-copy-closure` como SKIP | PASS: derivación construida remotamente y copiada/ejecutada; FAIL no disponible/verificable | **Sin evidencia**: no hay entorno de dos máquinas/ssh; documentado como pendiente | Caro |
| P2-07 | Medición real en teléfono de shebang/paths largos (B6) | Teléfono físico SM-G781U | **Existente** `scripts/device-validate.sh`; pendiente ejecutar | PASS: informe completo con SELinux/hardlink/unshare/shebang | **BLOQUEADO por hardware no disponible (2026-12-18T06:27Z)**: el teléfono físico m18 validó la matriz M13 (`FAILS=0`, log `$HOME/m18-validate/validate-clean.log`, archivado en `docs/evidence/m18/validate-clean.log`) y la sonda syscall, pero la medición de shebang/paths largos (`scripts/device-validate.sh`) no se ejecutó: `adb devices -l` vacío y `tx status` → `tx: no hay dispositivo adb online` (`docs/evidence/m18/phone-unavailable-2026-12-18.log`); el usuario desconecta el teléfono a propósito. Comando exacto para retomar en `BLOCKERS.md` B6; dato de DroidLoom/Runtime no concluyente | Rápido/medio |
| P2-08 | Regresión seccomp y syscalls letales sobre binarios del catálogo | Teléfono físico (AVD no reproduce, B20) | **Existente** `dev/device-syscall-probe.py`; ampliar ejecución real | PASS: Nix parcheado y muestras completan operaciones sin SIGSYS | **Revalidado en teléfono físico m18 (2026-12-18)**: sonda syscall con letales `openat2`/`fchmodat2`/`clone3`/... en `$HOME/m18-syscall-probe.json`; el AVD da SKIP honesto (`BLOCKERS.md` B20) | Caro |

## Selección por impacto (`scripts/impact.py` + `scripts/ci-plan.py` + workflows)

`python3 scripts/impact.py --git-range BASE..HEAD` (o `--changed-file F...`)
devuelve `components`, `levels`, `targets`, `rebuild` y `reevaluate`
(`scripts/impact.py:1-24`; documentado en `docs/CI-PIPELINE.md:22-29`).
`scripts/ci-plan.py` consume ese grafo, añade dependencias reales del overlay
(`TERMUX_PKG_DEPENDS`), decide arquitecturas y traduce a decisiones de
workflow (`scripts/ci-plan.py:1-29`; `tests/test_ci_plan.py`). Combinar con
los disparos reales: `lint` en todo push/PR (incluye todos los tests
unitarios); `build` por `packages/**` con plan y toolchain fijado
(`ci/termux-packages.rev`, `ci/toolchain.conf`, `scripts/toolchain-id.sh`);
`cache` por `scripts/build-cache.sh`; `flake-eval` por cambios listados de
flake/conversor/tests/`nix/termuxpkgs`/workflow; `catalog` manual y diario;
`publish`, `bootstrap` y `android-emulator` manuales
(`.github/workflows/*.yml`; resumen en `docs/CI-PIPELINE.md:3-10`).

| Cambio (ruta) | Impacto estático (`impact.py`/`ci-plan.py`) | Pruebas mínimas recomendadas | No ejecutar |
| --- | --- | --- | --- |
| `docs/**`, `site/**`, `**/*.md`, `LICENSE*` | `docs`, nivel `estatico`, target `lint`, sin build | `lint` (sintaxis/tests no aplicables) | Build, cache, flake-eval, AVD, P0/P1/P2 |
| `tests/**` | `tests`, nivel `estatico` | `lint` (`python3 -m unittest discover -s tests`; solo `tests/` si se toca un test) | Build/catálogo/AVD salvo que el test nuevo lo exija |
| `packages/<pkg>/**` | `recipes`, `estatico` + `build_focalizado`, `build:<pkg>`, `rebuild=[pkg]` | `build.yml` focalizado `packages=<pkg>` (plan decide arquitecturas); si es `nix`, arrastra `libgc`/`libblake3` por dependencia | Catálogo completo, cache completa, AVD/P0 por defecto |
| `scripts/termux-apt-to-nix.py` | `converter`, `catalog-generator`, `estatico`+`eval`, `catalog:check`, `reevaluate=true` | `catalog:check`/eval del overlay; `flake-eval` (path de workflow incluye conversor) | Reconstruir paquetes, `catalog` global |
| `scripts/catalog-checkpoint.py` | `catalog-generator`+`cache`, `estatico`+`eval`, `catalog:validate`+`catalog:check` | `catalog:validate`/`catalog:check` | Build global, AVD |
| `scripts/build-catalog.sh` | `cache`, `estatico`+`cache`+`integracion`, `catalog:validate` | `catalog:validate`; como mucho un lote focalizado si se cambia selección/construcción | Catálogo global, AVD |
| `scripts/build-cache.sh` | `cache`, `estatico`+`cache`+`integracion`, target `cache` | `cache.yml` (matriz mínima/seed hello o profile minimal según cambio); validar `build-catalog` si comparte helpers | `catalog` global, AVD |
| `scripts/publish-cache.sh`, `cache-index.py`, `rewrite-index-urls.py`, `build-pages-tree.sh`, `sign-metadata.sh` | `publish`, `estatico`+`integracion`, `publish:validate` | `publish:validate` (tests de índice/firma/prune/snapshot); verificación de un store lógico si se publica de verdad | Reconstruir catálogo, build focalizado, AVD |
| `scripts/build-bootstrap.sh`, `dev/bootstrap-e2e.sh`, `scripts/termux-nix-bootstrap`, `scripts/nix-bootstrap-init`, `scripts/termux-nix-profile-hook`, `scripts/essential.txt`, `scripts/system-seeds.txt` | `bootstrap` (+`activation` para `nix-bootstrap-init`; `frontend`/hook), `estatico`+`integracion`, target `bootstrap` | `tests/test_bootstrap_prefix.py`, `test_bootstrap_switch.py`, `test_m13_profile.py`; `bootstrap` validate/artefacto; `bootstrap-e2e`; AVD `mode=smoke`/`full` (pendiente de log) | Rebuild del catálogo completo; teléfono salvo cierre de hito |
| `scripts/termux-nix`, `scripts/termux-link.py`, `scripts/termux-nix-profile-hook` | `frontend`/`activation`, `estatico`+`integracion`, target `cache` | `tests/test_pkg_frontend.py`, `test_bootstrap_switch.py`, `test_activation.py`, `test_termux_link.py`, `test_m13_profile.py`, `test_snapshot_update.py`; **P0 M13 en AVD** (`ci/android-full.sh`) cuando corresponda; no ejecutar AVD en commits de docs | `build:<pkg>`/`catalog` global, build de Nix |
| `scripts/termux-nix-activate`, `scripts/profile-d-zz-termux-nix.sh` | `activation`, `estatico`+`integracion`, target `cache` | `tests/test_activation.py`, `test_pkg_frontend.py`, `test_m13_profile.py`; P0 M13 en AVD si cambia perfil/activación | Build/catálogo/publish |
| `scripts/gen-flake.py`, `ci/flake-eval.sh`, `nix/termuxpkgs/**`, `scripts/termuxpkgs-bundle.sh`, `**/*.nix`, `flake*` | `flake` (+`termuxpkgs`), `estatico`+`eval`, target `flake-eval`, `reevaluate=true` (`scripts/impact.py:174-185`) | `tests/test_gen_flake.py`, `tests/test_termuxpkgs.py`, `tests/test_impact.py`, `tests/test_ci_plan.py` + `ci/flake-eval.sh` en CI x86_64/aarch64; AVD `mode=smoke` o `full` solo si cambia bootstrap/flake instalado | Reconstruir paquetes, catálogo global |
| `scripts/ci-plan.py`, `ci/termux-packages.rev`, `ci/toolchain.conf`, `scripts/toolchain-id.sh` | plan/toolchain: recompila overlay/ambas archs según grafo (`scripts/ci-plan.py:189-202`; `scripts/impact.py:159-172`) | `tests/test_ci_plan.py`, `tests/test_impact.py`; `build.yml eval_only` primero; build focalizado/full según plan | Catálogo global salvo que el plan lo pida; AVD |
| `scripts/classify-autonomy.py`, `ci/s2-classify.sh` | clasificador S2 estático (sin build) | `tests/test_classify_autonomy.py`; `ci/s2-classify.sh` sobre store de prueba si hay cambio de lógica | Build/catálogo/AVD |
| `scripts/cache-validate.py` | `publish`+`cache`, `estatico`+`integracion`, `publish:validate`+`cache` | `tests/test_cache_validate.py`, `test_cache_index.py`, `publish:validate` | Build/catálogo/AVD |
| `scripts/verify-termux-index.sh`, `scripts/audit-catalog.py` | `catalog-generator`, `estatico`, `catalog:check` | `catalog:check`/auditoría focalizada | Build/cache/AVD |
| `scripts/pick-verifiable-path.py` | `cache`, `estatico`, target `cache` | `tests/test_pick_verifiable_path.py` + `publish:validate` | Build/catálogo/AVD |
| `scripts/validate-deb.sh` | `recipes`, `estatico` | `bash -n` + test de validación sobre un `.deb` de CI | Build/catálogo/AVD |
| `.github/workflows/**` | `workflows`, `estatico` | `lint` (sintaxis YAML/actionlint local si está disponible); validar el workflow tocado con `workflow_dispatch` controlado | Builds pesados salvo que el workflow cambie lógica de build/cache/catálogo |
| `keys/**` | `publish`, `estatico`+`global`, `publish:validate` | `publish:validate` + verificación de firmas y `trusted-public-keys` en un entorno limpio | Reconstruir catálogo o build |
| Ruta desconocida | `estatico` por defecto, nota de impacto | `lint` | Todo lo demás |

## Reglas para no ejecutar toda la matriz en cada commit

1. **Primero estático, siempre**: `lint` corre en push/PR
   (`.github/workflows/lint.yml:1-50`, con `python3 -m unittest discover -s
   tests -v`) y es el único obligatorio para cambios de docs, tests, workflows
   o desconocidos (`scripts/impact.py:61-66`; tests
   `tests/test_impact.py:30-43,110-120`).
2. **Calcular impacto antes de elegir targets**: ejecutar
   `python3 scripts/impact.py --git-range BASE..HEAD` y/o
   `python3 scripts/ci-plan.py --git-range BASE..HEAD`; usar `targets`/`levels`
   y no lanzar `catalog`/`publish`/`bootstrap`/`android-emulator` porque sí. Si
   el plan no incluye `build_focalizado`, no se construye ningún paquete.
3. **Un cambio de receta solo reconstruye su paquete**: `packages/<pkg>/**`
   → `build:<pkg>` focalizado (`scripts/impact.py:69-76`;
   `tests/test_impact.py:45-58`); `ci-plan.py` resuelve dependientes/arquitecturas
   y `build.yml` usa el plan (`tests/test_ci_plan.py:222-302`);
   `nix` incluye `libgc`/`libblake3` solo por dependencia de receta
   (`docs/CI-PIPELINE.md:38-55`).
4. **Reevaluar no es reconstruir**: cambios del conversor o expresiones Nix
   quedan en `eval`/`flake-eval`/`catalog:check`
   (`scripts/impact.py:78-93,164-185`); no disparan `build` ni `catalog`.
5. **P0 M13 no es por commit**: ejecutar P0 en AVD (`mode=full`,
   `ci/android-full.sh`) y benchmarks (`mode=bench`, `ci/android-bench.sh`) solo
   cuando cambien `scripts/termux-nix*`, hook/perfil, activación, bootstrap o
   flake, o en la puerta de hito/release. Agrupar las aserciones P0 en **una**
   sesión de AVD y una de teléfono (script único, `setsid`, log en disco); no
   repetir el teléfono por cada aserción. **No marcar PASS AVD sin log.**
6. **P1/P2 no bloquean commits ordinarios**: P1 se ejecuta al cerrar M14/M15 o
   cuando un cambio toque S2/`termuxpkgs`/flake outputs; P2 es mantenimiento
   periódico (release candidates, sync de catálogo, revalidación mensual). Si
   no hay evidencia de la precondición, se marca `pendiente`/`no ejecutado` y no
   se rellena con suposiciones.
7. **Escalada y parada**: si falla `lint` o un unit test, no se lanza AVD/build;
   si falla P0, no se pasa a P1/P2. Un fallo de infraestructura (red, mirror,
   Docker, límite API) se separa de un fallo de compatibilidad
   (`docs/CI-PIPELINE.md:134-140`). No se publican Releases ni se tocan
   secretos en PR (`docs/CI-PIPELINE.md:136`).
8. **Teléfono reanudable**: antes de lanzar P0/P2 en el SM-G781U, escribir la
   transacción completa en un script agrupado y ejecutarlo en background/log;
   el usuario puede desconectarlo (`AGENTS.md` de Termux/Nix; `HANDOFF.md:113-114`).
   El AVD es el laboratorio funcional por defecto
   (`HANDOFF.md:87-104`), con la salvedad de seccomp B20.

## Evidencia y huecos de esta matriz

- **Existe y se ejecutó (vigente 2026-12-18 cierre, bootstrap m19; m18 histórico/telefono)**:
  `ci/android-full.sh` (`mode=full` m19 **`50247576991` `FAILS=0`**; m18
  `49985348325`/`50008970975`/`50153305530`; histórico m19 `50244981877` 1
  FAIL restauración Fase E por carrera del motor, corregida),
  `ci/android-bench.sh` (`mode=bench` m19 **`50244985688` `BENCH OK`**;
  m18 `50194438466` y previos `50147135411`/`49997853197`/`49985351993`;
  benchmark físico m18 `BENCH OK`),
  `ci/android-m15.sh` (`mode=m15` m19 **`50244989868` `FAILS=0`** con npm
  publicado; m18 `50198793747`/`50202722848`/`50209211898`/`50229981149`;
  histórico `50154403273`/`50007064564`/`49965058332`),
  `ci/android-s2.sh` (`mode=s2` **`50244994748` `FAILS=0`**; P1 publicados
  `50220527508` ripgrep y `50240735426` zlib; builds `50218401752`/
  `50222568419`; `s2-package` `50222568419`/`50242401836` success; históricos
  `50197791076`/`50154588355`), `ci/android-m16.sh` (`mode=remote`
  **`50246023583` `FAILS=0`**), `ci/termux-16k-extract.sh` +
  `ci/android-smoke.sh` (`mode=smoke` fallback 16 KiB `50205220141`),
  `ci/build-termux-16k-apk.sh` + `ci/verify-apk-16k.sh` (APK master
  `50216747519` build/verify; smoke **`50217694942` success `FAILS=0`**;
  `mode=full` master `50241988373` (6144 MB + asentamiento + `-show-kernel`):
  69 PASS A/B/C + kernel BUG `mm/internal.h:1340`/`vma_expand` en flake check
  trivial; antes `50241136261` lmkd con 3072 MB; `50219448508` HTTP 429
  Maven; evidencia `docs/evidence/16k/`), `ci/flake-eval.sh` +
  `ci/flake-commands.sh` + `ci/flake-remote.sh`
  + `ci/cli-compat.sh` + `ci/s2-canaries.sh` (`50139759319`/`50154723369`;
  `flake-eval` `50202187634`/`50203978189`), `remote-flake`
  **`50219656058` (`FAILS=0 SKIPS=0`)** e histórico `50210051238`,
  `scripts/catalog-flake-gap.py` + B16 completo (**3064/3064 expuestos, 0
  gaps, 0 lotes; `dfc55c9`; snapshot `9ae1aa95…`**),
  `tests/*` (unitarios), `dev/device-validate-m11.sh`,
  `dev/device-validate-m13.sh` (`--with-interrupt` en teléfono físico m18,
  `FAILS=0`, 63 PASS, 1 SKIP; log archivado `docs/evidence/m18/`),
  `dev/family-tests.sh`, `dev/bootstrap-e2e.sh`, `dev/upgrade-demo.sh`,
  `dev/device-syscall-probe.py` (sonda `$HOME/m18-syscall-probe.json`,
  archivada en `docs/evidence/m18/`), `scripts/device-validate.sh`
  (BLOQUEADO por teléfono desconectado: `docs/evidence/m18/phone-unavailable-2026-12-18.log`).
- **Pendiente de ejecución o entorno**: `dev/device-validate.sh`/medición
  dedicada shebang/paths en teléfono (B6, **BLOQUEADO por hardware no
  disponible**: `adb devices -l` vacío y `tx: no hay dispositivo adb online`
  a las 06:27Z; comando exacto en `BLOCKERS.md` B6); `mode=full` m19 requiere
  corregir/repetir la restauración de Fase E; M15/16 KiB/benchmark m19 en
  teléfono BLOQUEADOS por el mismo dispositivo desconectado; Android 15 16
  KiB: flujo normal con APK oficial v0.118.3 y aarch64 real pendientes
  upstream B22 (APK master smoke PASS y full 69 PASS con **kernel BUG** de
  emulación `vma_expand`/`mm/internal.h:1340`; evidencia `docs/evidence/16k/`;
  no PASS del full completo); aarch64 en AVD para M15/S2; `ci/remote-builder.sh`/ssh;
  `nix store copy-sigs`/`submit-output`; retención física de NAR B13/B14
  (límite de infraestructura; agregador validado en AVD `50246023583`).
- **Reglas de no reconstrucción**: cambios de `scripts/*.py`, `ci/*.sh`,
  `nix/termuxpkgs/**` o `scripts/gen-flake.py` se validan con `lint` y
  `flake-eval`/scripts de eval; no disparan `build`/`catalog` global. Un
  cambio de receta `packages/<pkg>/**` solo reconstruye ese paquete y sus
  dependientes (`scripts/impact.py`/`ci-plan.py`); en 2026-12-18 no se
  reconstruyó el catálogo completo, solo lotes focalizados B16 y derivaciones
  propias M15/S2 desde la cache firmada.
- **Fuera de alcance (no aplicable)**: `nix-channel`/nixpkgs GNU/Linux,
  NixOS/`nixosConfigurations`/systemd y daemon multiusuario.
