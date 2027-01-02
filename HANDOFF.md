# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

## Recipe v4 RV4-3 — cierre de integración, migración y runtime privado (sesión 73, 2027-01-02)

- **Estado Git**: rama `feat/recipe-v4-immutable-builders`, PR #14 draft
  abierto y sin fusionar. Base `d6da47d036c7f2aba3d172e36583dd76f9e070ac`;
  commit de código cualificado
  `c178f888692336a3fe395381b8aed36b8f749b84`. `main` remoto, `v0.4.2-m22`
  y su distribución pública siguen intactos.
- **RV4-GAP-001 FIXED**: `scripts/recipe-v4-private-catalog.py` +
  `ci/recipe-v4-full-catalog.sh`: snapshot con los 4 componentes obligatorios
  (incluidos `.sig`), id canónico, snapshot firmado, toolchain+seed atados,
  `candidate-info.json` schema 2 firmado y verificado con consumidores reales.
- **RV4-GAP-002 FIXED**: `termux-nix-migrate-profile.py` migra elementos
  canónicos v1/v2/v3 y legacy a la generación objetivo; selección explícita
  `--package`/`--target-recipe-version`, preserva ajenos/prioridades/inactivos,
  plan con identidades exactas, locks antes de leer y verificación de plan
  obsoleto/mutación competidora.
- **RV4-GAP-003 FIXED**: backup/rollback de `current`, catálogo/firmas, vista
  estable de flake, registro, toolchain, `nix.conf` y activación; jamás
  sobrescribe snapshots content-addressed; transacción durable
  `.profile-migrate.tx` con recuperación idempotente.
- **Catálogo completo + paridad Nix**: run `53233683048` **success** (x86_64
  3073 y aarch64 3078 paquetes; 0 excluidos; `versionViolations=1`,
  `closureConflicts=49`, ciclos 0; `catalogId` x86_64
  `d73591eb…`, aarch64 `df40ab87…`). Paridad Nix 3073/3073 y 3078/3078 con 2
  procesos por arquitectura; `installabilityClaimed=false`.
- **Cualificación final**: run `53241292058` **success** sobre `c178f88`:
  fast **52/52**, fast-selinux-sim **52/52**, proot **46 PASS / 0 FAIL / 6
  SKIP** (GC no soportado por PRoot), migración real **18/18** en los tres
  backends x86_64, y MicroVM aarch64 SELinux enforcing **31 PASS / 0 FAIL /
  21 SKIP** en modo low-memory (256 MB, sin loopback; los 21 SKIP son pruebas
  de evaluación/instalación de flake y cache cubiertas en fast/proot).
  Bootstrap x86_64 sha256 `97c2a04c…`, aarch64 `5976ba6a…`; cache privada
  firmada de 142 paquetes (285 paths) por arquitectura.
- **Tests**: batería focalizada **Ran 267 tests in 61.983s, OK**; lint push
  `53241292223` y PR `53241296831` success.
- **Límites**: NPS-006 sigue STAGED; 16 KiB abierto; sin teléfono físico; sin
  publicación. Evidencia completa en
  `docs/evidence/recipe-v4-rv4-3-2027-01-01.md`.

## Recipe v4 RV4-2 — catálogo privado completo, seed firmado y locks nativos (sesión 72, 2026-12-31)

- **Estado Git**: rama `feat/recipe-v4-immutable-builders`, PR #14 draft
  abierto y sin fusionar. Base `d6da47d036c7f2aba3d172e36583dd76f9e070ac`;
  head previo `b8f7ca63723d4eae486da6e34da49fdbc47b7f36`; producción RV4-2
  `72bbda8a6fd94897e9374601f51f021a4e98d990` más correcciones
  `7bdce18`, `4830569`, `dfeedcc` y `d59eca5`. `main` remoto, `v0.4.2-m22`,
  tags, Releases, Pages, S2 bindings y cachés públicas sin cambios.
- **Locks RV4-2 (Nix revisión 6)**: `lockProfile()` usa
  `PathLocks::lockPathsRecoveringStaleContent()` (flock exclusivo → verificación
  `fstat`/`stat` dev+ino → `ftruncate` por descriptor solo bajo el flock →
  reintento si el inodo es obsoleto); nunca trunca/desenlaza un lock activo de
  otro proceso. `TermuxProfileLocks` declara `extLock` antes de `profileLock` y
  el destructor resetea `profileLock` primero; el `lockFile()` externo se
  reintenta hasta obtener el lock. Marcador nuevo:
  `termux-nix-build m13 revision 6 patch0008-native-lock-recovery`
  (`TERMUX_PKG_REVISION=6`). Regresiones runtime directas sobre `default.lock`
  contaminado con PID (add/remove/rollback sin `pkg`), lock activo no truncado,
  contención de perfiles alternativos + transacción bootstrap y orden de
  liberación; tests estáticos en `tests/test_profile_lock_contract.py`.
- **Catálogo privado completo**: v4 integrado en `gen-flake.py`
  (directo/reuse/snapshot), `gen-batch-nix.py`, `catalog-checkpoint.py`,
  `build-catalog.sh`, `repo-pilot.py`, `multirepo-catalog.py` y
  `publish-cache.sh`. Selección explícita v1/v2/v3/v4 por paquete; metadata
  obligatoria `recipeVersion`/`toolchainId`/`toolchainDigest`; `recipeSelection`,
  `recipeV4Contract`, 54 `hiddenDrvs`, `catalogId` de procedencia. Los
  catálogos sin v4 no cambian.
  - x86_64: 3077 stanzas → 3071 expuestos/reconstruidos, 0 exclusiones,
    `catalogId=6aedf2898d06064a3291c6a65d230d23a5f5037efb113909feef0f735e319724`,
    `toolchainId=termux-recipe-v4-x86_64-819b0a64f585ce60`.
  - aarch64: 3082 stanzas → 3076 expuestos/reconstruidos, 0 exclusiones,
    `catalogId=05ead7a5e52dd72d2624d5684ad2bcdcc70ec14f3b7e5d5eef620eeb29bce57c`,
    `toolchainId=termux-recipe-v4-aarch64-03cf65b9d0e641d5`.
  - Motivos explícitos: `unresolved=[]`, `missing_dependencies=[]`,
    `version_violations=1` (`tsduck-plugins` requiere `libtsduck =
    3.45.4798-2`; índice ofrece `3.46.5001`), `closure_conflicts=49`, ciclos 0,
    `gen-flake skipped=0`. No se redujo cobertura.
- **Bootstrap/cache privada**: `recipe-v4-toolchain-seed.py` verifica
  manifiesto/descriptor/export NAR/firmas Ed25519 e importa con `nix-store
  --import` verificando 108 paths; `build-bootstrap.sh` lo integra con
  `RECIPE_V4_TOOLCHAIN_{SEED,MANIFEST,EXPORT}`. `candidate-provenance.py`
  schema 2 con bloque `toolchain` firmado; `release-policy.py` conserva sus
  gates (`qualification_incomplete`, `promotionEligible=false`,
  `stableReleaseReady=false`). Workflow privado `recipe-v4-catalog.yml` sube
  solo artefactos de Actions.
- **Migración mixta y rollback**: `termux-nix-migrate-profile.py` valida
  generaciones v1–v4 y cierre lógico; `termux-nix migrate-profile` respalda
  perfil/activación/catálogo/firma/caché, aplica con `--remove-element` atómico
  cuando existe y `--rollback DIR` restaura y reactiva el estado previo.
- **Verificación local**: batería focalizada de 12 módulos de test → **Ran 250
  tests, OK**; suite completa con `tcr` → **Ran 1549 tests in 911.126s, OK
  (skipped=1)**.
- **CI verificada**: `recipe-v4-catalog` run `53078080760` **success**
  (artefactos privados firmados x86_64/aarch64); `build` run `53080009175`
  **success** (`nix_2.36.0-6_x86_64.deb` `51e2853e…`, `nix_2.36.0-6_aarch64.deb`
  `d76486a3…`, ELF PASS); `baseline-regressions` run `53083323341` **success**
  con `nix_build_run_id=53080009175`: PRoot/Fast/Fast-SELinux-sim **113/113**
  y MicroVM aarch64 SELinux enforcing **53/53**, incluidas las regresiones de
  recuperación nativa directa de `default.lock` contaminado, no truncado de
  lock activo, contención de perfiles alternativos/bootstrap y orden de
  liberación. `lint` push `53080177572` success. Evidencia en
  `docs/evidence/recipe-v4-rv4-2-2026-12-31.md` y
  `docs/evidence/recipe-v4-rv4-2/`.
- **Límites**: NPS-006 sigue STAGED; limitación Android 16 KiB abierta; sin
  tocar teléfono físico, sin Docker/QEMU/MicroVM/AVD local, sin publicar nada.

## Cierre de gaps RV4-1 (2026-12-31, continuación de sesión 71)

- **Estado**: rama `feat/recipe-v4-immutable-builders`, PR draft #14 abierto
  y **sin merge**. `v0.4.2-m22` y `origin/main` intactos. `main` local tiene
  el commit documental `e54a0e1` (misma redacción del serial; sin push).
- **Commits nuevos sobre la cualificación previa**:
  `5311025` (locks verificados por fd + EXT_LOCK antes de mutar),
  `bbeb0df` (wrapper Python con flags agrupadas y opciones con argumento),
  `c18b504` (serial -> `ANON-DEVICE-01`), `9655226` (rechazo de flags sin fd),
  `6408b6c` (paths lógicos/canónicos), `3e1b87c` (fallback al build de la
  rama), `b33bc88` (`spawnProgram` preserva fds de lock al invocar el hook) y
  `e9b40d4` (test de retención de fds).
- **Nix reconstruido real**: build run `53037473158` (push sobre `b33bc88`)
  **success**; `nix_2.36.0-5_x86_64.deb` sha256
  `45bab07bf0ba363b18a83196e8e1cf4794784e91d1ca84ff0337469cf3396e66`,
  `nix_2.36.0-5_aarch64.deb` sha256
  `32c533545d77f0e280ebd856b6c5b9c169cd35f77018c890f4c74408c7023c4f`;
  marcador `termux-nix-build m13 revision 5 patch0008-lock-fd`. La cualificación
  runtime usa este artefacto (store x86_64
  `fqa99r8inm2inpr1wypvj6l6j00y0pqk-nix-2.36.0-termux`), no el Nix revisión 4
  del bootstrap público.
- **Locks nativos**:
  - `termuxLockProfile` adquiere `EXT_LOCK` -> `<profile>.lock` antes de mutar;
    `lockProfile` verifica el fd heredado por inodo + `flock` real.
  - `pkg` exporta los fds 7/8; el hook y el Nix anidado solo omiten locks con
    descriptor verificado. `termuxActivateProfile` retiene ambos fds con
    `spawnProgram` + `FdRedirection`.
  - Run `53058542659`: Fast/PRoot/SELinux simulado **3 × 94 PASS / 0 FAIL**,
    incluyendo pkg -> bare `nix profile` -> pkg sobre el mismo perfil default,
    activación, rollback nativo, bloqueo por `EXT_LOCK`, orden
    `EXT_LOCK`->perfil y rechazo de flags sin fd/ fd inválido.
  - MicroVM aarch64 enforcing job `164304988205`: **success**;
    `RESULTADO: FAILS=0 PASS=44`;
    `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"microvm-aarch64-selinux-enforcing","failed":[],"ok":true,"passed":44,"total":44}`.
- **Python**:
  - Wrapper parsea flags agrupadas (`-BS`) y opciones con argumento (`-W`,
    `-X`, `--check-hash-based-pycs`) antes de `-I`/`-E`/`-S`.
  - Subprocesos aislados no heredan `PYTHONHOME`/`PYTHONPATH` inyectados.
  - `nix run termux#python` es ejecución autónoma del store (no ve yt-dlp del
    perfil, entorno limpio). Límite: wrapper solo cubre `$PREFIX/bin/python*`;
    ejecutar el binario del store directamente no obtiene fusión del perfil.
- **Privacidad**: serial físico sustituido por `ANON-DEVICE-01` en 41
  ficheros rastreados (83 ocurrencias), conservando SM-G781U, Android 13 SDK
  33, arm64-v8a/aarch64, 4 KiB, kernel 4.19.113, Seccomp 2 y SELinux
  enforcing. Sin referencias a los hashes previos de los ficheros redactados;
  checksums del repo verificados sin cambios. Sin reescribir historia ni tags.
- **Verificación de cierre**:
  - Build Nix (revisión 5): `53037473158` success, Validate ELF PASS.
  - Baseline runtime + MicroVM final: `53058542659`; Fast/PRoot/SELinux sim
    **94/94** cada uno; MicroVM aarch64 enforcing job `164304988205`
    **44/44 PASS**.
  - Lint push sobre `e9b40d4`: `53037626832` success,
    `Ran 1528 tests in 556.518s` / `OK (skipped=15)`, ShellCheck OK.
- **RV4-1**: lista para revisión/fusión posterior del PR #14 dentro de su
  alcance acotado; **NPS-006 sigue STAGED** y no se declara resuelto para el
  catálogo completo. Requisitos RV4-2 en `docs/RECIPE-V4.md` §8 (selección de
  catálogo v4, flake canónico, bootstrap seeds, binary cache v4 firmada,
  compatibilidad mixta, migración reversible de perfiles, rollback, transición
  de distribución pública, integración reuse/snapshot/batch/repo-pilot y
  cualificación nativa aarch64/payloads).
- **Evidencia**: `docs/evidence/recipe-v4-2026-12-31.md` §5–§6,
  `docs/PROFILE-LOCKS-AND-PYTHON.md`, `docs/PATCHES.md`.

## Recipe v4 RV4-1 y correcciones base de locks/Python (2026-12-31, sesión 71)

- **Estado Git**: rama `feat/recipe-v4-immutable-builders` sobre `main`
  `d6da47d036c7f2aba3d172e36583dd76f9e070ac` (merge G
  `2e107550d8b1dc26a54e2115af12a1ccba881f7e` preservado); sin merge a
  `main` y sin cambios en la distribución pública (`v0.4.2-m22` sigue en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`). PR draft:
  <https://github.com/Leonisaurov/termux-nix/pull/14>.
- **Recipe v4 / NPS-006 (sigue STAGED)**:
  - Implementación compartida en `scripts/termux-recipe-v4.py`, integrada en
    `scripts/termux-apt-to-nix.py` (`--recipe-version 4
    --toolchain-manifest`), `scripts/gen-flake.py` (`--recipe-v4-toolchain`),
    `scripts/build-catalog.sh` y `scripts/catalog-checkpoint.py`. Recetas
    v1/v2/v3 intactas.
  - Toolchain inmutable de 54 componentes (bash 5.3.20, dpkg 1.22.6-5,
    coreutils 9.13, findutils 4.11.0, sed 4.10 + cierre `Depends`), construido
    con la receta S1 v1 (bootstrap boundary sin ciclo). Manifiestos:
    `toolchains/recipe-v4/{x86_64,aarch64}.json`; ids/digests
    `termux-recipe-v4-x86_64-819b0a64f585ce60`
    (`sha256:819b0a64f585ce603525271ffb360c1ffc17526a8fdf497d3b350cea70ded416`)
    y `termux-recipe-v4-aarch64-03cf65b9d0e641d5`
    (`sha256:03cf65b9d0e641d592496b9aee983225cd6b4238431a4b67f917eb1b95fbdc55`).
  - Metadata congelada del piloto en `pilot/recipe-v4/Packages-{x86_64,aarch64}`
    (7 paquetes: hello, libiconv, readline, ncurses, libandroid-support,
    bzip2, libbz2) verificada contra el índice APT firmado.
  - **Paridad real con Nix 2.36.0** en x86_64 y aarch64: 7/7 paquetes PASS
    (`RESULTADO: PASS (paquetes=7, fallos=0)`), comparando builder, args,
    env, inputDrvs, inputSrcs, ATerm del .drv, hash, drvPath, outPath y
    referencias registradas.
  - **Termux Runtime Fast/PRoot/SELinux simulado** (run `52954074247`):
    `Termux Runtime proot`, `fast` y `fast-selinux-sim` success; comparación
    cross-backend success con NAR hashes idénticos y coincidentes con host.
    Pruebas negativas `mutableBashRejected`, `wrongToolchainDigest` y
    `missingBuilder` PASS en los tres backends.
  - **MicroVM aarch64 SELinux enforcing** (`job 163953365340`, run
    `52954074247`): **success**; `RESULTADO: PASS microVM aarch64 SELinux
    enforcing Recipe v4; paquetes= 7`, `selinux_enforcing_verified=true`,
    `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`, `enforce=1`. Los 7
    NAR hashes aarch64 coinciden entre los dos builds independientes.
  - No se regeneró el catálogo público ni se publicó nada. El contrato de
    migración RV4-2 está en `docs/RECIPE-V4.md` §8. NPS-006 no se declara
    resuelto para el ecosistema completo.
- **Correcciones base (independientes de Recipe v4)**:
  - **Locks**: `scripts/termux-nix`, `scripts/termux-nix-profile-hook`,
    `scripts/nix-bootstrap-init` y `scripts/termux-nix-bootstrap` dejaron de
    escribir PIDs en `<profile>.lock` (PathLocks de Nix 2.36 exige size 0),
    verifican inodo tras `flock`, recuperan locks contaminados truncando solo
    con el flock exclusivo, y el parche 0008 adquiere el lock antes de fijar
    `TERMUX_NIX_PROFILE_LOCKED=1` + `TERMUX_NIX_PROFILE_LOCKED_PATH=<profile>`.
  - **Python**: `scripts/termux-nix-activate` enlaza `bin/python*` a un wrapper
    gestionado con `PYTHONHOME=$PREFIX` y `exec -a "$0"`; un `sitecustomize.py`
    privado limpia el entorno y fija `sys._base_executable` al intérprete del
    prefijo. El postinst real de Python que borra `site-packages/pip` se
    compensa re-enlazando solo `lib/python*/site-packages/*` ausentes de la
    generación activa; directorios `materialized` ausentes se recrean.
  - **Reproducción baseline** (run `52936420291`, bootstrap público
    v0.4.2-m22): `reproduced: true`; `sys.prefix` apuntaba al store
    (`lcq2fzhb…-termux-python-3.14.11-x86_64`), `python-msgpack` existía en
    output y perfil pero `import msgpack` fallaba; `pkg install python-yt-dlp`
    fallaba en postinst de `python-pip` (`ModuleNotFoundError: No module named
    'pip'`).
  - **Cualificación runtime** (run `52971832322`, commit `4f324e5`; también
    verde en `52954122748`/`52952253696`):
    Termux Runtime proot/fast/fast-selinux-sim **3 × 59 PASS / 0 FAIL** con
    Nix 2.36.0 real; cubre locks, recuperación de lock contaminado, interop
    pkg/native Nix/rollback, Python (pip, yt-dlp, módulos puros, extensiones
    nativas, `.pth`, venv, aislamiento del store, remove/rollback) y concurrencia.
    Lint final en `52971834096` y `52971844803` success
    (**1523 tests OK, skipped=15**).
  - **MicroVM aarch64 SELinux enforcing** (`job 164013668469`, run
    `52971832322`): **success**; `RESULTADO: PASS baseline MicroVM aarch64
    SELinux enforcing`; `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"microvm-aarch64-selinux-enforcing","failed":[],"ok":true,"passed":26,"total":26}`;
    `selinux_enforcing_verified=true`,
    `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`, `enforce=1`,
    `enforce_boot=1`, `pty=true`, `accel=tcg`.
- **Límites**: no se ejecutó teléfono físico; el binario Nix de los bootstraps
  públicos v0.4.2-m22 conserva el compilado previo del parche 0008 (la fuente
  corregida se cualifica al reconstruirlo); la brecha 16 KiB Android sigue
  abierta; no se publicó ni promovió ninguna release.
- **Evidencia**: `docs/RECIPE-V4.md`,
  `docs/PROFILE-LOCKS-AND-PYTHON.md`,
  `docs/evidence/recipe-v4-2026-12-31.md`; ADR
  `docs/adr/0013-recipe-v4-immutable-builder-toolchain.md`.

## Integración final Workstream G y cierre consolidado A–G (2026-12-31, sesión 70)

- **Estado Git**: PR #13 (`fix/audit-general-robustness`,
  <https://github.com/Leonisaurov/termux-nix/pull/13>) **MERGED** en `main`
  con merge commit normal `2e107550d8b1dc26a54e2115af12a1ccba881f7e`
  (padres `8f922218c86af3a87806e5967f984dadd5adbe44` +
  `f8ec3a1c4bfa8080717f14005c996051c7a596d2`), sin squash, rebase ni
  force-push. La rama original `fix/audit-general-robustness` se conserva en
  `f8ec3a1c4bfa8080717f14005c996051c7a596d2`. `main` local y remoto
  sincronizados en `2e10755…`; el árbol de `2e10755…` es idéntico al de
  `f8ec3a1…` (`2fd5881ce235be2c22d8c7a2b9b9b203dcca4467`).
- **SHAs autoritativos de G**: producción
  `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`; checkpoint documental
  `8b8458094242d5066fc781ada75ff21e9bfdd67e`; HEAD final de evidencia
  `f8ec3a1c4bfa8080717f14005c996051c7a596d2`. Los dos commits posteriores a
  la producción (`8b84580`, `f8ec3a1`) solo modifican `HANDOFF.md`,
  `PROGRESS.md` y `docs/evidence/workstream-g-*`. El diff `8f92221..f8ec3a1`
  son 48 ficheros: 22 scripts, 20 tests, 4 de evidencia y 2 documentos; no
  hay cambio de producción posterior a `be97432`.
- **Referencias remotas verificadas**: `git ls-remote origin` confirma `main`
  `2e107550d8b1dc26a54e2115af12a1ccba881f7e`, rama G
  `f8ec3a1c4bfa8080717f14005c996051c7a596d2` y `v0.4.2-m22`
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`. PR #13: estado `MERGED`,
  `mergedAt=2026-12-31T06:50:41Z`, base `8f92221…`, head `f8ec3a1…`.
- **Cualificación G preservada (reutilizada, no repetida)**: suite completa
  **1493 tests, OK (skipped=1)**; batería focalizada G **65 tests, OK**;
  validación física acotada en SM-G781U `ANON-DEVICE-01` (Android 13, aarch64,
  4 KiB) **31 PASS / 0 FAIL**; `lint` push `52903519311`, `lint` PR
  `52903567096` y sobre `f8ec3a1` push `52915657859` / PR `52915664697`
  **success**; `catalog` push `52903519380` **success** (`catalog`/`release`
  skipped); `bootstrap-parity-qual` dispatch `52905361830` **success**
  (x86_64 y aarch64). No se repitió la validación física ni se reconstruyó Nix
  nativo: G no cambia `packages/nix`, parches C++ ni mecanismos nativos.
- **Disposiciones G preservadas**: **TN-002 FIXED** (JSON malformado, tipos
  inválidos, claves duplicadas y metadata persistida truncada/ilegible se
  rechazan con diagnóstico controlado y rc≠0, sin mutar ni publicar),
  **TN-004 FIXED** (errores de recorrido, lectura, escritura/copia/rename,
  symlinks y limpieza transaccional se propagan o reportan; las cachés
  derivadas no autoritativas, diagnósticos y limpieza temporal no bloqueante
  mantienen best-effort explícito) y **GEN-001 FIXED** (PATH con parameter
  expansion sin globbing, conservando IFS, opciones del shell, orden, filtros,
  espacios, duplicados, comodines literales y PATH ausente). Se mantienen los
  A+B+C+D+E+F guarantees y no se reabren hallazgos completados ni H-006.
- **Evidencia física G**: `docs/evidence/workstream-g-physical-2026-12-31/`
  incluye `device-check.log`, `device-check-activate.log`,
  `device-check.sh`, `device-check-activate.sh` y `SHA256SUMS`; los cuatro
  hashes verifican con `sha256sum -c SHA256SUMS` (OK).
- **Preflight de publicación (antes del merge)**: sobre el diff de G, los
  únicos workflows con trigger `push` que coinciden son `lint.yml` (todo push)
  y `catalog.yml` (paths `scripts/catalog-checkpoint.py` y
  `tests/test_catalog_checkpoint.py`). `catalog.yml` en `push` solo ejecuta
  `validate` y `check` (permisos `contents: read`); `catalog` y `release`
  quedan **skipped** porque el plan de impacto fija `allow_catalog_build=false`
  en push y el job `release` exige `workflow_dispatch` o `schedule`. Los jobs
  de mutación de `publish.yml`, `pages.yml`, `promote-release.yml`,
  `build.yml`, `s2-package.yml` y `catalog.yml` exigen `workflow_dispatch`
  explícito y `publish=true` (y política de elegibilidad en promoción).
  `build.yml`, `flake-eval.yml` y `s2-package.yml` no coinciden con ningún
  path cambiado; `bootstrap-parity-qual.yml` y `candidate-bootstrap.yml` solo
  disparan en push a `fix/bootstrap-catalog-derivation-parity`; el resto son
  `workflow_dispatch`/`workflow_call`. Los `schedule` preexistentes
  (`catalog` 03:17 UTC y `repo-sync` 04:43 UTC) no se disparan por push y no se
  modificaron. No se ejecutó ninguna mutación pública para probar las
  salvaguardas.
- **CI post-merge sobre `2e107550…`**: `lint` push `52918809871` **success**;
  `catalog` push `52918809903`: intento 1 falló en `check` por desajuste
  transitorio del índice upstream de Termux
  (`verify-termux-index: SHA256 de Packages (7d7c8166…) != el del InRelease
  firmado (64e8f9ae…)`), sin cambio de código entre intentos; intento 2
  **success** con `validate` y `check` success y `catalog`/`release`
  **skipped**. No se publicó nada.
- **Verificación local posterior al merge**: batería focalizada (regresiones G
  + `tests.test_ci_plan` + `tests.test_release_policy`) → **Ran 122 tests,
  OK** en el árbol idéntico a `2e10755…`; `git diff --check` OK.
- **Distribución pública**: `v0.4.2-m22` permanece en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50` (11 assets, publicado
  2026-12-26T23:14:26Z); sin releases, tags, snapshots, bindings, cachés
  públicos nuevos o reemplazados, ni despliegue de GitHub Pages por esta
  integración. No se ejecutaron Docker, QEMU, MicroVM, AVD/emulador local ni
  se tocó el dispositivo físico en esta sesión.

### Cierre consolidado de los siete workstreams (A–G)

**Inventario y conteo honesto.** Las matrices A–G contienen **76 entradas de
disposición** que corresponden a **75 IDs únicos**, más **H-006 refutado** por
separado. No se cuentan como 76 defectos independientes confirmados: PERF-005
aparece en C (diferido) y E (corregido), PERF-003 y TN-003 comparten el mismo
mecanismo de admisión de recursos/tamaño gzip de A, NPS-013 y NPS-015 son
reconciliaciones conjuntas B×D, y NPS-007 ya estaba resuelto por PR #3 y solo
se preserva.

1. **Correcciones de fuente integradas.**
   - **A (11)**: SEC-001..004, REL-001/002, PERF-003, TN-003, PERF-006,
     GEN-002/003.
   - **B (17)**: NPS-001..005/009/013/016, TNX-001..004/R01/R02,
     GEN-006..008.
   - **C (10)**: REL-003, H-001..005, H-007, H-008, TN-001 y PERF-005
     (diferido a E).
   - **D (17)**: NPS-006..008/010..012/014/015, AND-001..009; NPS-006 queda
     STAGED, NPS-007 preservado de PR #3 y AND-003..008 corregidos solo en el
     adaptador v2 privado.
   - **E (4)**: PERF-001/002/004/005, incluido el rebuild nativo revisión 4
     del parche 0008.
   - **F (14)**: GEN-004/005 y CI-001..012 (procedencia/manifiesto,
     política de release, salvaguardas de publicación, S2 v2 privado).
   - **G (3)**: TN-002, TN-004, GEN-001.

2. **Entornos de ejecución cualificados.**
   - Host Ubuntu y GitHub Actions: unitarios, lint, CI no publicante,
     candidatos privados firmados y AVD x86_64 4 KiB de las sesiones previas.
   - Teléfono físico **SM-G781U `ANON-DEVICE-01`** (Android 13 SDK 33, aarch64,
     kernel 4.19.113, **PAGE_SIZE=4096**, SELinux Enforcing, Seccomp 2):
     A (fresh install autorizada con `pm clear`), A+C (swap/rollback/restore,
     Vim/Neovim, concurrencia), B+D (dependencias, runtime nativo),
     F3 (candidato bootstrap coherente y S2 v2 aarch64 12/12), E
     (PERF-001/002/004/005 con Nix revisión 4) y G (31 PASS / 0 FAIL en
     directorios temporales, perfil real `default-2-link` sin cambios).
   - Cualificación limitada: muchas correcciones de fuente solo tienen
     evidencia unitaria/CI/host (p. ej. NPS-010, AND-003..009, política F y
     rutas sintéticas de G); no se presentan como validación física.

3. **Limitaciones arquitectónicas condicionales.**
   - **NPS-006: STAGED.** El builder S1 usa herramientas mutables de
     `$PREFIX/bin` (`bash`, `coreutils`, `findutils`, `dpkg-deb`);
     `s1BuilderContract` declara `stage="parity-locked-s1"`, `pinned=false`.
     Requiere **Recipe v4** y **inputs inmutables del S1 builder**, más una
     nueva generación firmada del catálogo/caché. No está corregido y no se
     cuenta como tal.
   - **B22: cualificación real de runtime Android de 16 KiB pendiente.** No hay
     evidencia de ejecución real 16 KiB: el emulador x86_64 16 KiB tiene bugs
     de kernel documentados, la APK oficial de Termux v0.118.3 es incompatible
     y no hay hardware aarch64 16 KiB. El gate `android-16k` de
     `release-policy.py` sigue `claimable=false`; SM-G781U es 4 KiB y no
     acredita 16 KiB. No bloquea la release 4 KiB.
   - Resolvedores acotados (NPS-002/003/005/016): completos solo dentro del
     universo modelado y del presupuesto `--max-search-states` (20000);
     «incomplete» nunca significa insatisfacibilidad demostrada.
   - AND-009 es análisis estático y no enumera construcciones dinámicas de
     shell. Se mantiene el best-effort explícito solo para cachés derivadas no
     autoritativas (closure/activate), diagnósticos/logging y limpieza temporal
     no bloqueante; toda autoridad/estado falla cerrado.

4. **Cualificación no disponible o pendiente.**
   - **S2 v2 es cualificación privada, distinta de la promoción pública**: los
     bindings privados firmados qualificaron 12/12 paquetes en aarch64 físico
     4 KiB con `privateOnly=true`, `published=false`, `notStable=true`,
     `stableRelease=false`, `publicBindingsModified=false`; el contrato
     `s2-v2-promotion` devuelve rc=2, `state=constructed_private`,
     `nativeExecutionQualified=false`. `s2/packages.json` y
     `scripts/s2-adapt.py` v1 públicos no cambiaron; S2 v2 no está promovido ni
     publicado.
   - **Evidencia obligatoria de release**: el inventario de política tiene 7
     casos obligatorios por arquitectura. La evaluación real de F3 solo
     acreditó `release-provenance`, `artifact-integrity` y
     `artifact-signature` en `ubuntu-host` con política local aislada
     (`--allow-local-dev`), y marcó `unavailable` los cuatro casos Android por
     arquitectura: `bootstrap-fresh-install`, `bootstrap-migration`,
     `neovim-functional` y `s2-v1-compat`. Falta también la **firma de
     producción de la evidencia de cualificación**.
   - Otros huecos no ejercitados: ejecución nativa x86_64 de S2 v2, gate
     funcional Vim/Neovim dentro del candidato bootstrap, emulador 4 KiB para
     esos casos y 16 KiB real.
   - **Política vigente**: `qualification_incomplete`,
     **`promotionEligible=false`** y **`stableReleaseReady=false`**. No se
     concede elegibilidad de release estable mientras no exista evidencia
     completa firmada que lo establezca independientemente. La publicación
     requiere autorización explícita separada.

5. **Hallazgos refutados.** H-006 (activation-cache index-validation bypass):
   refutado previamente, no reabierto y sin cambios de caché. NPS-007 (ya
   resuelto por PR #3) no se reabre.

6. **Duplicados o solapamientos históricos.** PERF-005 (C→E), PERF-003/TN-003
   (A, mismo mecanismo de recursos), NPS-013/NPS-015 (reconciliación B×D),
   NPS-007 (PR #3). Las entradas históricas se preservan para trazabilidad,
   pero no se suman como defectos independientes.

- **Siguiente**: base autoritativa para el próximo workstream: `main` en
  `2e107550d8b1dc26a54e2115af12a1ccba881f7e` (incluye A–G) más este bloque
  documental; Recipe v4 (NPS-006 e inputs inmutables del S1 builder) queda
  como siguiente trabajo autorizado, sin iniciarlo en esta sesión. No se
  publica ni promueve ningún artefacto.

## Workstream G — robustez general y manejo de errores (2026-12-30, sesión 69)

- **Estado Git**: rama `fix/audit-general-robustness` (worktree
  `/home/leonisauro/Develop/Termux/wt-workstream-g`), producción
  `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`; PR #13
  (<https://github.com/Leonisaurov/termux-nix/pull/13>) abierto contra `main`
  sin fusionar. Baseline remoto verificado `main`
  `8f922218c86af3a87806e5967f984dadd5adbe44` (integrado E `3caaefa5…`);
  `v0.4.2-m22` sigue en `5088563917c1ede8b7ed6cf00436c108faf3fb50`.
- **TN-002 (FIXED source)**: JSON malformado/tipos inválidos/claves
  duplicadas/metadata persistida truncada o ilegible ya no se convierten en
  perfil vacío, snapshot vacío, «sin spec», `initial` o fallback silencioso.
  Corregido en `termux-nix` (`profile_load` con validación de contrato y
  propagación de rc; rollback en fallos post-mutación),
  `termux-nix-closure.py` (`snapshot_manifest` fail-closed, snapshot atómico),
  `termux-nix-env.py` (spec/historial/tx estrictos, `show`/`list` sin ocultar
  errores, tx corrupto conservado), `termux-nix-bootstrap`
  (`freshness_classify` distingue `missing`/`corrupt`/`unknown`; `corrupt`
  rechazado incluso con `--allow-downgrade`), `termux-nix-migrate-profile.py`,
  `termux-nix-maint-compat.py`, `termux-nix-reconcile.py`,
  `termux-nix-profile-hook`, `termux-link.py`, `repo-sources.py`,
  `repo-sync.py`, `candidate-provenance.py`, `candidate-manifest.py`,
  `release-policy.py`, `catalog-checkpoint.py`, `pilot-checkpoint.py`,
  `site-data.py`, `validate-pages-cache.py`, `prune-snapshots.py` y
  `gen-remote-flake.py`. Se preservan A (manifiesto firmado), B
  (`SourceError`/GEN-006) y F (procedencia/cualificación).
- **TN-004 (FIXED source)**: errores de traversal, metadata, lecturas,
  escrituras/copias/renames, `find`/subprocesos, symlinks y limpieza
  transaccional se propagan o reportan; `closure-cache` no se lee ni escribe
  cuando la inspección del catálogo falla (`_closure_catalog_fingerprint`
  devuelve `None`), `termux-nix-activate` falla cerrado ante `find`/recorrido
  parcial y el shim de alternativas ante registro ilegible, y se mantienen como
  best-effort explícito las cachés derivadas no autoritativas y limpiezas no
  bloqueantes. Resolución de enlaces acotada a 40 saltos.
- **GEN-001 (FIXED source)**: `scripts/profile-d-zz-termux-nix.sh` sustituye
  `for _d in ${PATH-}` (sujeto a pathname expansion con `IFS=:`) por un bucle
  de parameter expansion sin globbing, sin tocar `IFS`/opciones del shell y sin
  procesos externos; conserva orden, filtros, espacios, duplicados, comodines
  literales, PATH ausente y descarte de entradas vacías. Regresiones en
  `tests/test_profile_path.py`.
- **Pruebas locales**: suite completa
  `TMPDIR=/home/leonisauro/Develop/.tmp/wt-workstream-g-tests tcr -r 128M -c 4 -m 3G python3 -m unittest discover -s tests -q`
  → **Ran 1493 tests in 923.311s, OK (skipped=1)**; batería focalizada G →
  **Ran 65 tests in 29.139s, OK**; `py_compile`, `bash -n`, `sh -n`,
  `git diff --check` OK. Una ejecución previa con `TMPDIR` en `/tmp` tmpfs
  falló solo por cuota de disco del entorno y un umbral de tiempo bajo
  contención; se repitieron en disco y con 4 hilos, con éxito.
- **CI no publicante sobre `be97432`**: `lint` push `52903519311` success;
  `lint` PR `52903567096` success; `catalog` push `52903519380` success
  (`catalog`/`release` skipped); `bootstrap-parity-qual` dispatch
  `52905361830` success (x86_64 + aarch64). Sin publicación ni cambios en
  `main`/tags/Releases/Pages/caché/bindings públicos.
- **Validación física acotada (SM-G781U `ANON-DEVICE-01`, 2026-12-31)**: con el
  teléfono conectado y autorizado por el usuario se ejecutaron 31 comprobaciones
  en Termux real (28 + 3), **31 PASS / 0 FAIL**, cubriendo GEN-001, JSON inválido en
  `termux-nix`/closure/env/bootstrap, recepción de errores de recorrido y
  metadata corrupta en closure/maint-compat/reconcile/activate/shim/termux-link.
  Todo se ejecutó en directorios temporales aislados; se limpió `$HOME/wg-qual`
  y `/data/local/tmp/wg-*`, y el prefijo/perfil reales quedaron sin cambios
  (`default-2-link`). Evidencia: `docs/evidence/workstream-g-physical-2026-12-31/`.
- **Evidencia**: `docs/evidence/workstream-g-general-robustness-2026-12-30.md` (§10
  validación física).
- **Límites/siguiente**: NPS-006 sigue STAGED/Recipe v4; el hueco de 16 KiB en
  Android sigue abierto; no se declaró elegibilidad de release estable; no se
  ejecutaron Docker/QEMU/MicroVM/AVD local. PR #13 queda para revisión del
  propietario; **no fusionar automáticamente**.

## Workstream E — cualificación física y fusión en `main` (2026-12-31, sesión 68)

- **Estado Git**: PR #12 (`fix/audit-profile-performance`) fusionado en `main` con merge commit `3caaefa562c0168f6daefa0cae220287dbc6178d` (padres `1455ce0b432e95450f163e7e660fa8e2592c32fc` + `bfacbd5d8ef5436adcb5d4d1f7f234f0f3942cf0`), sin squash/rebase/force-push; la rama se conserva en `bfacbd5…`. Producción E `8f2e2d508d8af1239032eec7dc92987a69ea5e5f`; evidencia física `e967c5e` y `bfacbd5`. `main` local y remoto sincronizados; `v0.4.2-m22` sigue en `5088563917c1ede8b7ed6cf00436c108faf3fb50`.
- **Cualificación física SM-G781U `ANON-DEVICE-01`** (Android 13 SDK 33, `arm64-v8a`, `PAGE_SIZE=4096`, kernel `4.19.113` aarch64): se desplegó de forma reversible el artefacto CI `nix_2.36.0-4_aarch64.deb` sha256 `5edd58fc0860460a18edf46978cd6af22e49d815bd660c823ffabdf133617810` del build PR `52860767972` (`headSha=8f2e2d5`). `strings` del binario aarch64 contiene `remove-element` y la descripción del flag; se registró en el store real como `qyzyf6gqv2l37lvjafl4xir3pgg843b0-nix-2.36.0-termux` (`termux-meta` 2.36.0-4), con `nix-store --verify-path` rc=0 y enlaces de prefijo apuntando a él. Los scripts de la rama desplegados tenían hashes `termux-nix f78e6252…`, `termux-nix-activate 00758221…`, `termux-nix-closure.py 680fdcb1…`, `termux-nix-profile-hook c269919c…`.
- **Resultados físicos** (prefijo/perfil controlados en `$HOME/we-qual/sandbox/usr`, store real, binario nativo real, el perfil real no se mutó):
  - **PERF-005**: plan S1 con retirada de `weperf-dep 1.0` + alta de `2.0` mediante una sola llamada nativa `nix profile add --remove-element … -- …` (sin `profile remove`), una única generación visible nueva (`default-5-link` → `default-7-link`, intermedia `default-6-link` retirada), manifiesto final de 24 elementos con `weperf-app`/`dep2` y sin `dep1`, entrada canónica `zlib` preservada; rollback nativo rc=0 (`switching profile from version 7 to 5`), perfil y `activation.current` en `bqvrv3v1…-profile`; locks libres y sin autointerbloqueo.
  - **PERF-001**: calentamiento full con 22 raíces; adición pequeña `mode=incremental-add`, `roots_total=23`, `roots_submitted=1`, `query_invocations=1`; no-op repetido `mode=cache`, 0 consultas y 0 generaciones; invalidación de caché → full 23 raíces; reemplazo/retirada → full 23 raíces y manifiesto correcto.
  - **PERF-002**: shim Python nuevo en el prefijo controlado (sha `94655021…`) pasó auto/manual/auto, esclavos, `--query`, retirada con fallback, limpieza de huérfanos, preservación de fichero de usuario (`PERF2_OK`), sin registro paralelo.
  - **PERF-004**: línea larga de 8200 B sin newline final: caso con `Traceback` → `failed-masked`, stderr 1819 B, `8235` B totales con presupuesto 1024, truncado explícito, 0 temporales; caso exitoso sin error → `ok`, stderr 1501 B, sin falso masked; captura directa de 8192 B → salida 1167 B (1024 B payload = 512+512, más 143 B de marcador) y estado 83 B.
- **Restauración del dispositivo**: enlaces `$PREFIX/bin/nix*` y `$PREFIX/lib/libnix*.so` devueltos a `n2fr2xq364bch8i36vb26dyv5zlfyhjc-nix-2.36.0-termux`; scripts devueltos a sus hashes iniciales (`6ce3c45a…`, `3321582b…`, `82c2884f…`, `484a579d…`); `$PREFIX/bin/update-alternatives` original `dbe1664e…`; perfil real `default-2-link` → `hqkqci173…-profile`, 109 elementos, `activation.current` vacío y sin `closure-cache`; store rev4 y paths sintéticos eliminados (`31.4 MiB` liberados), temporales `/data/local/tmp/we-*` retirados. Solo quedan `$HOME/we-qual/backup` y `logs` (1.7 MiB).
- **CI no publicante**: pré-merge de producción `8f2e2d5`: lint push `52860593770` success, lint PR `52860768103` success, build push `52860593766` success, build PR `52860767972` success, bootstrap-parity-qual `52862277856` success; head final de rama `bfacbd5`: lint push `52881854509` success, lint PR `52881860906` success, build PR `52881860859` success; post-merge `3caaefa`: lint push `52884337707` success, build push `52884337630` success.
- **Evidencia**: `docs/evidence/workstream-e-2026-12-30.md`, `docs/evidence/workstream-e-physical-2026-12-31/`, `docs/evidence/workstream-e-2026-12-30/bench-{baseline,candidate}.json`, `tests/bench_workstream_e.py`.
- **Límites/siguiente**: NPS-006 sigue STAGED/Recipe v4; el hueco de 16 KiB en Android sigue abierto; no se concedió elegibilidad de release estable; la distribución pública quedó intacta. Baseline de código para Workstream G en `main`: `3caaefa562c0168f6daefa0cae220287dbc6178d` (más este bloque documental).

## Workstream E — rendimiento y eficiencia (2026-12-30, sesión 67)

- **Estado Git**: rama `fix/audit-profile-performance` (worktree aislado `/home/leonisauro/Develop/Termux/wt-workstream-e`), producción `8f2e2d508d8af1239032eec7dc92987a69ea5e5f`; PR #12 abierto (<https://github.com/Leonisaurov/termux-nix/pull/12>) sin fusionar. `main` sigue en `1455ce0b432e95450f163e7e660fa8e2592c32fc`; `v0.4.2-m22` sigue en `5088563917c1ede8b7ed6cf00436c108faf3fb50`. Evidencia: `docs/evidence/workstream-e-2026-12-30.md`, benchmark baseline/candidate en `docs/evidence/workstream-e-2026-12-30/`.
- **PERF-001 (FIXED source)**: nuevo `termux-nix-closure.py closure` con caché por conjunto exacto de raíces/store/catálogo, adición pura = cierre previo + cierre de raíces añadidas, fallback completo ante retiradas/reemplazos/caché ausente-corrupta-incompleta, validación de rutas y chunks acotados (≤512 raíces, ≤65536 B). `termux-nix-profile-hook` lo usa en `run_closure_plan`; plan B y referencias D se ejecutan igual sobre el cierre exacto. Benchmark: 501 raíces → 1 raíz consultada; no-op 1 → 0 consultas.
- **PERF-002 (FIXED source)**: shim `update-alternatives` reescrito sobre Python3 (ya requisito del sistema) con una sola carga del registro por invocación, índices por maestro/esclavo y formato TSV/rutas públicas intactos; preserva prioridades, selección manual/auto, esclavos compartidos, huérfanos, ficheros de usuario, locks y rollback. Paridad old/new en 28 operaciones. Benchmark 500 entradas: 2001 → 1 aperturas del registro, 286.99 s → 0.25 s (maestros) y 75.27 s → 0.22 s (esclavos) en fixture.
- **PERF-004 (FIXED source)**: `run_maint` captura en streaming con presupuesto de bytes (default 65536, `TERMUX_NIX_MAINT_OUTPUT_BUDGET`), retención acotada cabecera+cola, marcador explícito de truncado, detección de error enmascarado en todo el flujo, propagación de rc y fallo cerrado del filtro; `maint_invoke` + `mode_capture` en el helper embebido + fallback awk. Fixture 1 MiB/budget 4096: replay 1 049 191 B → 4 919 B, temporal 1 048 516 B → 4 364 B, error tardío sigue `failed-masked`; `exit 7` sigue `failed`.
- **PERF-005 (FIXED mechanism, native rebuilt in CI)**: parche nativo 0008 añade a `CmdProfileAdd` el flag repetible `--remove-element <nombre-o-store-path>` y retira+añade en un único `updateProfile()`/una generación. Hook y `termux-nix` lo usan para planes con retiradas+altas; `packages/nix/build.sh` revisión 4 y marcador `m13 revision 4`. Benchmark: 2 mutaciones/2 generaciones → 1 mutación/1 generación. Binarios nativos reconstruidos x86_64+aarch64 success en CI y verificados estáticamente (`strings` contiene `remove-element`; sha256 `.deb` x86_64 `a108206f…9bebf`, aarch64 `5edd58fc…17810`).
- **Pruebas locales**: suite completa `python3 -m unittest discover -s tests -v` → **Ran 1450 tests in 621.722s, OK (skipped=1)**; baterías focalizadas: `test_m13_profile` 64 OK, `test_activation`+`test_maint_parity` 140 OK, `test_m21_m22_upgrade`+lifecycle/integrity/rollback/fault 54 OK, `test_activation_perf`+native_ux+compat_gate+tools_payload 31 OK; `py_compile`, `bash -n`, `sh -n` del shim y `git diff --check` OK.
- **CI no publicadora sobre `8f2e2d5`**: `lint` push `52860593770` success; `lint` PR `52860768103` success; `build` push `52860593766` success; `build` PR `52860767972` success (x86_64 y aarch64, Validate ELF OK); `bootstrap-parity-qual` dispatch `52862277856` success (qualify x86_64 y aarch64). Sin publicación; `main`, tags, releases, snapshots, bindings, Pages y cachés públicos intactos.
- **Límites/siguiente**: no se ejecutó validación física del binario Nix revisión 4 en el teléfono (requiere autorización separada); plan mínimo en la evidencia §8. NPS-006 sigue STAGED/Recipe v4 y la limitación 16 KiB permanece. PR #12 abierto pendiente de revisión del propietario; no hay merge ni promoción automática.

## Integración final B+D+F en `main` (2026-12-30, sesión 66)

- **Estado Git**: `main` = `d4f138198f830d2884672afdf78d2a692289ec4e` (merge normal de PR #10), sincronizado local/remoto. PR #11 fusionado en `integration/audit-dependency-native-runtime` con merge commit `b1ac7f9c3bacc8bda3d48699f8e3ac8302182f91` (padres `279bf4f372318da69ec107eb90cd21b3c0a0f0c5` + `7f638c555e4ef8595402b2ff6884314b408adb99`); PR #10 fusionado en `main` con merge commit `d4f13819…` (padres `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e` + `b1ac7f9c…`). Historia B+D+F preservada (B `38b3f5d0…`, D `1271410e…`, F1 `7c35f1c2…`/`bfde358f…`, F2 `0d414b7d…`, F3 `98714029…`, guardia CI `7f638c5`); sin squash/rebase/force-push; ramas de desarrollo conservadas. PRs #8/#9 siguen abiertos y se consideran integrados vía PR #10.
- **Verificación de árbol**: árbol de `b1ac7f9c…` idéntico al de `7f638c5` (`93712d108262282237c29d88879f67d60f336324`), que contiene B+D+F más la guardia de publicación del catálogo; PR #10 incluía la historia B+D+F y CI no publicadora en verde.
- **Salvaguardas de publicación**: `catalog.yml` job `release` exige ahora `github.event_name == 'workflow_dispatch' || 'schedule'` (nunca `push`/`pull_request`), con regresión en `tests/test_ci_plan.py`; `build.yml`/`s2-package.yml`/`publish.yml`/`pages.yml`/`promote-release.yml` conservan `workflow_dispatch` explícito con `publish=true`. Verificado en runs push: jobs `catalog`/`release`/`pages` **skipped**.
- **CI**: pre-merge sobre `7f638c5`: `lint` push `52847242730` y PR `52847249922` success, `catalog` push `52847242841` success (`catalog`/`release` skipped), `flake-eval` push `52847242752` success. Post-merge sobre `d4f1381`: `lint` `52848525673` success, `catalog` `52848525722` success (`catalog`/`release` skipped), `flake-eval` `52848525671` success, `s2-package` `52848526042` success (`build x86_64/aarch64` OK, `pages` skipped). Pruebas locales focalizadas **90 OK** y `git diff --check` OK.
- **Distribución pública intacta**: `v0.4.2-m22` sigue en `5088563917c1ede8b7ed6cf00436c108faf3fb50` con sus 11 assets del 2026-12-26; sin releases/tags/assets/snapshots/bindings/Pages nuevos ni reemplazados por esta integración; sin secretos exportados; sin Docker/QEMU/MicroVM/emulador local; sin tocar el dispositivo físico.
- **Límites preservados**: NPS-006 **STAGED** / Recipe v4 pendiente; B22 16 KiB pendiente/BLOCKED; PERF-005 diferido a Workstream E; Workstream E (incl. PERF-005/rendimiento) y G no iniciados; S2 v2 solo cualificado en privado (aarch64 físico 12/12) y no promovido; gates no ejercitados (Vim/Neovim funcional, emulador Android 4 KiB, fresh-install/migration/S2 v1 compat, x86_64 nativo); falta firma de producción de evidencia de cualificación; política `qualification_incomplete`, `promotionEligible=false`, `stableReleaseReady=false`. **Promoción estable no autorizada/no elegible.**
- **Siguiente**: Workstream E/G y Recipe v4 según autorización explícita; no reiniciar cualificación completada. Evidencia final en `docs/evidence/integration-audit-bd-2026-12-29.md` §10 y `PROGRESS.md` sesión 66.

## Workstream F3 — cualificación privada finita (2026-12-30, sesión 65)

- **Estado Git**: rama `fix/audit-snapshot-candidate-integrity` (worktree `/home/leonisauro/Develop/Termux/wt-f1-snapshot`), base de producción `9871402939248a3d145312fab856a7e96c24b154` sobre F2 `0d414b7`; PR #11 abierto sin fusionar. `main` `071dcca5…`, integración `279bf4f3…`, `v0.4.2-m22` y distribución pública intactos.
- **Implementación**: `s2-candidate-v2.yml` exporta/subir NARs privados S2 v2 a Actions (sin tocar bindings/caché pública); test asociado. Sin otros cambios de producto.
- **Aplicabilidad**: bootstrap F1 (`52735352023`/`52735356865`), repair `52735361266` y bindings S2 v2 F1 siguen aplicables; ruta schema 2 regenerada y verificada en runs `52830544884`/`52832010589` (`publish=false`, firmas/pin OK). S2 v2 aarch64 run `52832005764` reproduce 12/12 identidades y exporta NARs privados; `s2-v2-promotion` rc=2 sin cualificación nativa.
- **Política**: evaluación sobre candidatos reales con evidencia solo de casos host → `qualification_incomplete`, no elegible; publicación denegada; `v0.4.2-m22` binding verificado.
- **Sesión física ejecutada (SM-G781U `ANON-DEVICE-01`, Android 13 aarch64 4 KiB)**: firmas/hashes en dispositivo OK; `prepare`+`install --swap` con bootstrap F1 `a08d00ee…` rc=0 y procedencia/flake coherentes (`v0.4.2-m22-66-gbfde358`); `nix-store --import` del export S2 v2 (26 paths) y matriz nativa 12/12 OK (intérprete `/system/bin/linker64`, RUNPATH Android/store con dependencias presentes, sin wrappers shell, pruebas funcionales y `dlopen` OK); rollback rc=0 al B+D (`01600cbd…`, `v0.4.2-m22-62-g20df428`), limpieza de `usr-f3`/staging y `$PREFIX-n` intacto. Logs en `docs/evidence/workstream-f3-2026-12-30-physical/`.
- **Siguiente**: gates aún no ejercitados (Vim/Neovim funcional, emulador Android 4 KiB, casos de política fresh-install/migration/S2 v1 compat, x86_64 nativo/16 KiB) y falta firma de producción de evidencia de cualificación; `nativeExecutionQualified` sigue false. Detalle y hashes en `docs/evidence/workstream-f3-2026-12-30.md` y `PROGRESS.md` sesión 65. No fusionar ni publicar; NPS-006 STAGED; 16 KiB BLOCKED.

## Workstream F1 — candidatos privados coherentes y S2 v2 privado (2026-12-30, sesión 63)

- **Estado Git**: rama `fix/audit-snapshot-candidate-integrity` (worktree `/home/leonisauro/Develop/Termux/wt-f1-snapshot`), código `bfde358f094189c2f483f0ae4725635898b75c66` sobre `d53c637`; PR #11 abierto contra `integration/audit-dependency-native-runtime`, sin fusionar ni publicar. `main`, integración, tag `v0.4.2-m22` `5088563917c1`, snapshots/caché/bindings/Pages públicos intactos.
- **Implementación**: `candidate-info.json(.sig)` separado del manifiesto bootstrap schema 1; fixture coherente con pin `termuxpkgs` del source commit; `ci/prepare-frozen-catalog.py` deriva catálogo canónico del flake base y filtra `packages.json` vivo para `candidate-bootstrap`, `repair-package` y S2 v2 sin reducir inventario (`skipped=0`); `qualification-pin.py` resuelve el pin desde el tag de release; GEN-004/GEN-005 corregidos con regresiones; S2 v2 privado vía `--candidate-adapter-v2`, bindings firmados y workflow reusable/dispatchable.
- **CI verde sobre `bfde358`**: `lint` `52735276569`/`52735286261`; `candidate-bootstrap` `52735352023` (x86_64) y `52735356865` (aarch64), bundles firmados con `candidate-info`/snapshot/flake/catálogo verificados y `SHA256SUMS` OK; `repair-package` `52735361266` (`arch=both`, `publish=false`) con inventario 2928/3064, `skipped=0` y `vim` reproducible; S2 v2 privado `52735366063`/`52735370187` con 12 paquetes v2, reproducción independiente y bindings firmados (`privateOnly=true`, `published=false`, `stableRelease=false`). Hashes y detalles en `PROGRESS.md` sesión 63 y `docs/evidence/integration-audit-bd-2026-12-29.md` §9.
- **Pruebas locales**: suite completa **1410 OK (skipped=1)**; focalizadas de provenance/repair/S2/pin/declarative OK; `py_compile`, `git diff --check`, YAML y `bash -n` OK.
- **Límites/siguiente**: no se tocó el teléfono físico ni se ejecutó infraestructura pesada local; no se relanzó la matriz AVD/declarativa completa; NPS-006 sigue STAGED; hueco 16 KiB abierto; S2 v2 solo privado; no es readiness de release estable. Revisión del propietario en PR #11 y, solo con autorización explícita, promoción/publicación. **No fusionar automáticamente.**

## Estabilización baseline: reparación offline y CI de flake-eval (2026-12-27, sesión 62)

- **Estado Git**: rama `fix/flake-eval-snapshot-release-resolution` sobre `0e6b689` + `4f1c7e8` + commit de repair; sin fusionar a `main`, sin publicar/promover releases ni tocar assets/tags/Pages/`v0.4.2-m22`.
- **Segunda causa raíz (visible tras `4f1c7e8`)**: en run `52079285721`, `flake-eval` ya genera el flake desde `catalog-snapshots-2` y pasa el probe, pero `ci/flake-commands.sh` falla con `FAILS=3` (pre-eval `neovim`/`vim` + `nix flake check --no-build`) porque `builtins.pathExists` de `187aa33` en `libDirsFor` fuerza outputs base durante evaluación offline y sus `.drv` referencian `.deb` ausentes del store del runner. El run verde previo `51237903860` (`256fc2d`) es anterior a `187aa33`.
- **Corrección**: `gen-flake.py` deja de evaluar `builtins.pathExists` y emite `__TERMUX_REPAIR_LIBS__` en el wrapper; `repair-runtime.sh` filtra en build-time los `lib/` existentes del cierre y sustituye el marcador. Se mantiene el arreglo de dispositivo (no incluir `lib/` inexistentes) y todas las verificaciones del workflow.
- **Regresión**: `tests/test_gen_flake.py` y `tests/test_repair_package.py`; localmente **114 OK** (incluye tests de snapshot release, impacto/ci-plan, flake y repair), `bash -n`/`py_compile`/`git diff --check` OK.
- **Siguiente**: verificar `flake-eval` de la rama en GitHub Actions; no requiere publicación ni autorización pública. Para integrar a `main`, esperar autorización explícita. Sin cambios en B13/B14, retención o distribución pública.

## Estabilización baseline: flake-eval resuelve Release por snapshot (2026-12-27, sesión 61)

- **Estado Git**: rama `fix/flake-eval-snapshot-release-resolution` sobre `0e6b689d757985cc84cf03f33d6fa2ef6a730006`; sin fusionar a `main`, sin publicar/promover releases ni tocar assets/tags/Pages/`v0.4.2-m22`.
- **Causa raíz run `52076687277`**: `flake-eval` fijaba `releases/download/catalog-snapshots/flake-<arch>-<sid>.tar.gz`, pero el snapshot firmado vigente de Pages (`faec40c8…` x86_64, `9967d7e2…` aarch64) vive en `catalog-snapshots-2` (tope de 1000 assets, B13/B14) y el índice `snapshots-<arch>.json` registra `release=catalog-snapshots-2`. Los assets existen y responden HTTP 200; el defecto es del workflow (introducido en `d1d9f82`, previo al baseline), no de la distribución pública.
- **Corrección**: `scripts/resolve-snapshot-asset.py` fail-closed resuelve `release`/assets desde `snapshots-<arch>.json`; `flake-eval.yml` descarga el índice, resuelve la URL y mantiene verificación Ed25519 de snapshot/flake y sha256/tamaño; `impact.py`/`ci-plan.py` cablean el script a `flake-eval`; `tests/test_snapshot_asset_resolution.py` cubre resolución y workflow; `docs/CI-PIPELINE.md` actualizado. Tests locales focalizados OK; CI de la rama pendiente.
- **Siguiente**: verificar `flake-eval` de la rama en GitHub Actions; no requiere publicación ni autorización pública. Para integrar a `main`, esperar autorización explícita. Baseline listo para los workstreams de auditoría (B13/B14, retención y publicación siguen como hallazgos previos).

## Migración legacy y candidato bootstrap cualificado (2026-12-27, sesión 60)

- **Estado Git**: rama `fix/bootstrap-catalog-derivation-parity`, HEAD de código
  `923f3da12f0158bf7821b6fa1b9c9bd95b6b0405`, pusheada; `main`, tags y
  releases públicas intactas. Commits: `053dfeb`, `7d6a59f`, `d687f09`,
  `81697af`, `923f3da`.
- **Implementación**: migración de perfil legacy a flake canónico
  (`scripts/termux-nix-migrate-profile.py`, `termux-nix migrate-profile`,
  tests `tests/test_profile_migration.py` 5 OK); `CONFIG_CACHE_URL` en
  `build-bootstrap.sh`; workflow `candidate-bootstrap.yml` que firma con clave
  de producción y solo conserva artefacto de CI; `scripts/system-seeds.txt`
  con 106 semillas (añadidos `gdbm`, `libcrypt`, `libexpat`,
  `ncurses-ui-libs`, `openssl3` para cerrar el perfil sembrado).
- **Migración legacy real**: perfil de 130 elementos → 125 legacy convertidos
  a flake canónico, 3 propios y `hello`/`neovim` preservados; rollback
  restaura el manifiesto previo y reaplicar es idempotente. Evidencia en
  `docs/evidence/profile-migration-candidate-2026-12-27/`.
- **Candidato y runs finales**: `candidate-bootstrap` run `52067866535`
  success (aarch64, snapshot `ae2c5672adc83bbfb27067f363d4a7d96223e96e27047b11eb2f71e902a0436c`,
  generated `2026-12-27T06:19:57Z`, 2928 paquetes, `catalogId=2aceed19…`);
  `bootstrap-parity-qual` `52067866618` success; `lint` `52067866574`
  success. `bootstrap-aarch64.tar.gz` sha256
  `d5021a422bee0e2501361ae8aeabfdb76e954f5bee62417dad896bdbb8f17ef1`;
  `termux-nix-bootstrap`
  `f692db9d04bac24a04c87655cd0c783c1adef8efdafea6436c256f924ded09aa`;
  firmas Ed25519 y hashes verificados.
- **Cualificación física limpia final (PASS)**: SM-G781U `ANON-DEVICE-01`,
  `pm clear com.termux` autorizado, prerrequisitos, `prepare`/`install --swap
  --yes` rc=0; 17/17 comprobaciones del cualificador con 106 semillas + 3
  propios. Vim/Neovim/hello/bsdtar instalados y ejecutados, cierre de Vim con
  `libsodium`, `pkg upgrade` no-op, `pkg rollback` y reinstalación,
  persistencia tras reinicio de sesión, sin duplicados binarios ni enlaces
  rotos. Estado final del teléfono: 133 elementos, `default-8-link`,
  manifiesto
  `d60193be3e097aabf517a41afcfbb0356d6033638b3b1449e2471477aeeee7cf`.
  Evidencia en `docs/evidence/profile-migration-candidate-2026-12-27/final-923f3da/`.
- **Límites/siguiente**: no se fusionó a `main` ni se publicó/promovió nada;
  los artefactos candidatos quedan solo en CI y evidencia local hasta
  autorización explícita. No reabrir artefactos inmutables de `v0.4.2-m22`.
  B22 16 KiB, Pacman `wireshark-qt`, B13/B14 y B2 sin cambios.

## Release estable correctiva M22 `v0.4.2-m22` publicada (2026-12-26, sesión 59)

- **Estado Git**: release publicada desde el commit cualificado
  `5088563917c1ede8b7ed6cf00436c108faf3fb50` (corrección
  `dpkg --compare-versions` + ShellCheck), promovida byte a byte desde
  `v0.4.2-m22-rc1` mediante `promote-release.yml` run `52023341632`
  (success). Bootstraps reconstruidos con `bootstrap.yml` runs
  `52004088987` (x86_64) y `52004092271` (aarch64). `releases/latest` es
  **`v0.4.2-m22`**, `isDraft=false`, `isPrerelease=false`; tag en
  `5088563917c1`.
- **Artefactos**: `x86_64` `bootstrap-x86_64.tar.gz` sha256
  `7f5846898258bfa51b0813135916d7fb1c4d0716a5f7bbae1d3cb9abb046409c`
  (114934862 B), `aarch64` `bootstrap-aarch64.tar.gz` sha256
  `d253e93fde955f6b8dd4c6e59de099eca6701602ae9546f8f960593938ac4cbc`
  (112885152 B); 11 assets byte a byte idénticos a `v0.4.2-m22-rc1`,
  firmas Ed25519 `.json.sig` y sha256 verificados, `termux-nix-bootstrap` y
  claves idénticos al repo, `own_packages.termux-nix=852.5088563917c1`,
  helper embarcado `7af8df8a5776160a29f6bb02cfc3b5764b7cfa472f8d11ace2d7b20727ccc294`
  y activador `cf00c4b6c3f6279bfc78f1a1a18688373bac79121d7e5b8955bfee8a77a7fa26`
  en ambos tarballs.
- **Validación física limpia focalizada (PASS)**: SM-G781U `ANON-DEVICE-01`
  (Android 13 SDK 33, aarch64, 4 KiB, Seccomp 2, SELinux enforcing, Termux
  `0.119.0-beta.3`); `pm clear` autorizado + prerrequisitos + `prepare`
  (firma/manifiesto/sha256 verificados) + `install --swap --yes` rc=0;
  helper correcto instalado; fachada `dpkg --compare-versions`
  (`0.119.0-beta.3 lt 0.119.0` → rc=1 sin error, `0.118.0 lt 0.119.0` →
  rc=0); `pkg install hello` con activación real y 10 eventos de
  mantenimiento `ok`, 0 fallos y sin error de compatibilidad; `nix profile
  add termux#neovim` rc=0 en 21 s; `NVIM v0.13.0`, edición headless real y
  LuaJIT/LPeg OK. Evidencia en
  `docs/evidence/m22/final/clean-install-v0.4.2-2026-12-26/`.
- **Metadata/docs**: `pins/termux-nix-v0.4.2-m22.json`, `site/data.json`
  regenerado (`release.tag=v0.4.2-m22`, `previous_release=v0.4.1-m22`),
  `docs/evidence/m22/final/stable-v0.4.2-m22.json`,
  `docs/releases/v0.4.2-m22.md`, `docs/releases/v0.4.2-m22-rc1.md`,
  `README.md` y `docs/COMPATIBILITY.md` actualizados. `v0.4.1-m22` y
  `v0.3.0-m21` intactas (assets/tags sin cambios).
- **Límites**: no se repitió la campaña M22 completa ni la matriz
  AVD/MicroVM; evidencia nueva = instalación limpia focalizada del bootstrap
  correctivo en dispositivo físico. B22 16 KiB NO VERIFICADO, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 y B2 sin cambios. El teléfono queda con
  la instalación limpia de `v0.4.2-m22-rc1` (assets idénticos a la estable),
  sin GC ni limpieza manual de backups/generaciones.
- **Siguiente**: mantenimiento ordinario; no reabrir artefactos inmutables ni
  modificar releases históricas. Si se autoriza, limpiar generaciones/backups
  antiguos del dispositivo por el ciclo normal de Nix.

## Corrección `dpkg --compare-versions` sobre `v0.4.1-m22` (2026-12-26, sesión 58)

- **Estado**: corrección en `main` sobre `9cc7d2c` (release `v0.4.1-m22`
  intacta; assets no modificados). Cambios en
  `scripts/termux-nix-maint-compat.py` (comparación Debian completa con
  `--compare-versions`, validación y delegación preservada),
  `scripts/termux-nix-activate` (SC2295/SC2034) y regresiones en
  `tests/test_maint_parity.py` / `tests/test_activation.py`.
- **Validación**: tests focalizados locales OK (`test_maint_parity` 13 OK,
  activación/mantenimiento/compactación, lifecycle, M21→M22 limpio y
  `test_p0_fresh_gate`); comprobación estrecha en SM-G781U con helper nuevo
  en archivo temporal (sin mutar el dispositivo) y `nvim --version` PASS.
  ShellCheck pendiente de confirmar en lint CI tras push.
- **Siguiente**: confirmar lint CI; si se distribuye, reconstruir bootstrap
  desde el nuevo commit y publicar nueva release correctiva (`v0.4.2-m22` o
  siguiente), sin tocar `v0.4.1-m22`. No se ejecutó `nix profile add` ni se
  repitió la matriz/cualificación completa.

## Release estable correctiva M22 `v0.4.1-m22` publicada (2026-12-26, sesión 57)

- **Estado Git de partida**: `HEAD == origin/main == 33d49fc` (árbol limpio;
  commit cualificado con handoff M21→M22 sin traceback y smoke
  Neovim/OpenSSL). La release estable previa `v0.4.0-m22` (2026-12-24) y
  `v0.3.0-m21` se conservan intactas; esta release es una correctiva M22
  publicada bajo convención `v0.4.<patch>-m22` porque `v0.4.0-m22` ya estaba
  ocupada por bytes de `78403d9` y el commit cualificado es posterior.
- **Artefactos**: bootstraps reconstruidos con `bootstrap.yml` desde
  `33d49fc` (runs `51998618950` x86_64 y `51998622211` aarch64) y publicados
  primero como prerelease `v0.4.1-m22-rc1`; promovidos byte a byte a
  `v0.4.1-m22` con `promote-release.yml` run `51999332197` (tag en
  `33d49fcb05c27c9d733a38d2ff8846683b137088`). `releases/latest=v0.4.1-m22`,
  `isPrerelease=false`.
  - x86_64 `bootstrap-x86_64.tar.gz` sha256
    `0e558a8b2f9eed562224f227ba5d8f44ae832c2a04d101f23ad81ef097f6c5f3`
    (114848675 B); aarch64 `bootstrap-aarch64.tar.gz` sha256
    `1847772bd118bd324f4a61d4bc42748caad489c5d8c4617edda96d586161a00d`
    (112868885 B). Manifiestos `.json.sig` Ed25519 verificados con
    `keys/catalog-metadata.pub.pem`; `termux-nix-bootstrap` y claves idénticos
    al repo; `own_packages` `termux-nix 849.33d49fcb05c2`, Nix 2.36.0-3,
    libblake3 1.8.9-1.
- **Metadata/docs**: `docs/releases/v0.4.1-m22.md`,
  `docs/releases/v0.4.1-m22-rc1.md`, pin
  `pins/termux-nix-v0.4.1-m22.json` (reutiliza snapshots/agregador de
  `v0.4.0-m22`), `site/data.json` regenerado (`release.tag=v0.4.1-m22`,
  `previous_release=v0.4.0-m22`), `README.md` y `docs/COMPATIBILITY.md`
  actualizados, evidencia `docs/evidence/m22/final/stable-v0.4.1-m22.json`.
- **Validación reutilizada**: cualificación física M21→M22→rollback→restore
  y smoke Neovim/OpenSSL PASS en SM-G781U; sin repetir dispositivo ni CI
  amplia. Límites sin cambios: B22 16 KiB NO VERIFICADO, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 y B2; la matriz AVD/MicroVM rc3 no se
  relanzó para los nuevos bytes de bootstrap.
- **Siguiente**: tareas POST-RELEASE ya documentadas en
  `docs/M22-RELEASE-READINESS-AUDIT.md` (p. ej. `repo-sync` parcial cross-source
  y limpieza ordenada de generaciones/backups del dispositivo); no reabrir
  artefactos inmutables.

## Verificación física final del handoff M21→M22 en bb7223d (2026-12-26, sesión 55): PHYSICAL HANDOFF VERIFIED

- **Estado Git de partida**: `HEAD == origin/main == bb7223d67eb99bbb23356690470d62afea236f7a`,
  árbol limpio; evidencia nueva en
  `docs/evidence/m22/handoff-physical-verification-2026-12-26/`.
- **Resultado**: **PHYSICAL HANDOFF VERIFIED** en SM-G781U (`ANON-DEVICE-01`,
  Android 13) con hashes exactos de `bb7223d` y staging 230/230 ficheros.
- **Antes**: teléfono en línea base M21 restaurada e idéntica a
  `restored-m21-verify.json` (perfil `default-1-link -> 7hhnsb48…`, hashes
  M21, shims sin `dpkg`, sin journal/caché/payload, backup previo
  `20261226T101118Z` presente).
- **Instalación real**: `device-candidate-install.sh $HOME/tn-handoff-src` →
  rc=0; backup `20261226T191150Z`; payload `6swsx98r…candidate.20261226T191150Z`;
  manifiesto 12 entradas `9ee0fae5…` idéntico a regeneración host.
  - `pkg remove` legacy real: `removed 1 packages, kept 108 packages`
    (rc=0 implícito en la ruta de producción que aborta si falla y rc final 0).
  - Motor M22 y adaptador precargados antes de la retirada; shims instalados
    antes de los postinst; Python `19:12:49Z ok`; **sin traceback ni
    `FileNotFoundError`**; 8/8 entradas de mantenimiento `ok`; sin
    `maintenance-pending.tsv`.
  - Handoff: sin journal legacy en base limpia, la retirada fresca marcó
    `maintenance.migrated`; la caché se difirió y apareció en la primera
    activación normal M22 (`noop_safe=true`, `count=3798`,
    `journal_sha256=3cb462e5…` igual al journal de 5031 líneas).
  - Perfil `default-7-link -> drsrl77qh…`; hashes `nix/bin` M22 exactos;
    shims `py3compile`/`py3clean`/`dpkg`/`dpkg-query`/`update-alternatives`
    presentes.
- **Restore real**: `device-candidate-install.sh --restore
  $HOME/termux-nix-candidate-backup-20261226T191150Z` → rc=0; perfil, hashes
  M21, protegidos, flake, shims, estado no-lock, journal/payload ausentes y
  marcadores idénticos a `before-state.json`; helpers M22 retirados; sin
  temporales ni estado candidato. Diferencias solo esperadas: backup nuevo,
  generación histórica `default-7-link`, store path candidato nuevo y `df`.
  Backup previo intacto; sin GC; Store preservado.
- **Post-restore**: Nix 2.36.0, eval `handoff-restored-ok`, Python 3.14.11,
  `pkg run`/`pkg list`/`pkg help` operativos.
- **Alcance**: prueba decisiva en teléfono físico; en host solo staging,
  regeneración del manifiesto y comparación de snapshots. No se repitió el
  ciclo completo/smoke ni CI; tests locales previos reutilizados como apoyo
  (`m21-handoff-traceback-2026-12-26/`). M22 no promovido; `pins/`, tags,
  releases y M21 estable intactos.

## Handoff M21→M22 sin traceback de mantenimiento (2026-12-26, sesión 54)

- **Objetivo**: corregir el traceback `FileNotFoundError: .../usr/bin/dpkg`
  de la primera pasada de mantenimiento del upgrade M21→M22 antes de la
  decisión separada de release.
- **Causa raíz**: defecto de orden de handoff. El `pkg remove --force
  termux-nix` del gestor M21 ejecuta la activación de retirada con el motor
  M21 (sin shims ni adaptador P0.1), y el `postinst` de Python llama al
  `py3compile` real, que falla sin `dpkg`. El motor M22 posterior lo reintenta,
  pero el traceback inicial no debe ocurrir.
- **Corrección**:
  - `scripts/device-candidate-install.sh` precarga atómicamente
    `termux-nix-activate` y `termux-nix-maint-compat.py` del candidato en
    `$NIX_ROOT/bin` antes del `pkg remove` legacy, ejecuta `pkg remove` +
    `pkg install` legacy con `TERMUX_NIX_M21_HANDOFF=1`, y en
    `restore_payload_files_from_backup` retira helpers del candidato ausentes
    del backup.
  - `scripts/termux-nix-activate` con `TERMUX_NIX_M21_HANDOFF=1` instala shims
    y ejecuta mantenimiento en las activaciones del gestor M21, pero difiere
    la migración M21, `early_noop` y la caché derivada a la primera activación
    M22 normal.
- **Test de regresión**: `test_m21_limpio_upgrade_sin_traceback_py3compile_sin_dpkg`
  en `tests/test_m21_m22_upgrade.py`, sobre línea base M21 limpia sin journal;
  reproducía el traceback antes del fix y ahora verifica ausencia de traceback,
  shim compatible, mantenimiento `ok`, sin pendientes y estado preservado.
- **Validación**: `tests.test_m21_m22_upgrade` **14 OK**;
  `tests.test_maint_parity`, `tests.test_activation_cache_integrity`,
  `tests.test_p0_fresh_gate` **25 OK**; `bash -n`, `py_compile`,
  `git diff --check` OK. Evidencia y logs en
  `docs/evidence/m22/m21-handoff-traceback-2026-12-26/`.
- **Hashes**: `termux-nix-activate` `c03270e4…` (antes `352fcf64…`);
  `device-candidate-install.sh` `d979d2b9…` (antes `c34c355a…`);
  `termux-nix` `a3c9c2f3…` y `termux-nix-maint-compat.py` `060c257e…` sin
  cambios. Payload temporal 12 entradas: `payload-sha256` `b9d2fd1a…`.
- **Alcance/límites**: no se repitió el ciclo físico completo ni se tocó el
  teléfono (línea base M21 restaurada intacta); nuevo delta validado en fixture
  local, sin nueva ejecución física exact-hash. `pins/`, tags, releases, M21
  estable, Store y backups intactos; M22 no promovido.
- **Conclusión**: **READY FOR SEPARATE RELEASE DECISION** (decisión no
  automática; si la política exige exact-hash físico de este delta, revalidar
  los hashes nuevos en dispositivo/AVD antes de promover).

## Cualificación final M22 en dispositivo físico (2026-12-26, sesión 53): ciclo real completo PASS

- **Estado Git**: base `bed489f344f800e89d22fdb13d1b59248305b4bc`
  (`origin/main == HEAD`; añade evidencia sobre `ccf5ee5`; scripts de
  producción sin cambios respecto a `ccf5ee5`). Evidencia nueva:
  `docs/evidence/m22/final-qualification-2026-12-26/` (README, summary.json,
  logs, manifests, capturas `baseline-clean-m21.json`,
  `m22-after-upgrade-verify.json`,
  `m22-after-package-and-idempotence-verify.json`, `restored-m21-verify.json`).
  `pins/`, tags, releases y M21 estable intactos; M22 no promovido.
- **Resultado**: **PASS; QUALIFIED FOR SEPARATE RELEASE DECISION**.
- **Línea base limpia**: `pm clear com.termux` autorizado + apertura
  `TermuxActivity` (puente `tx` vivo) + `pkg install openssl-tool python
  libsqlite`; bootstrap oficial `v0.3.0-m21` (`bootstrap-aarch64.tar.gz` sha
  `d39274cf…`, manifiesto `0c2af439…` firma OK con
  `keys/catalog-metadata.pub.pem`, script `1056b161…`) `prepare` + `install
  --swap --yes` rc=0. Base M21: perfil `default-1-link -> 7hhnsb48…`
  (109 elementos, `nix profile list --json` sha `bba31da1…`), sin journal/
  caché/`maintenance.migrated`/payload; hashes M21 `b5ca4126…`/`b6df36f3…`,
  `pkg` `a1e8a720…`.
- **Staging exacto**: `git archive bed489f … scripts nix keys` sha
  `d9b7afb8…`, 230/230 hashes verificados en dispositivo (`$HOME/tn-final-src`).
- **Ciclo real en SM-G781U `ANON-DEVICE-01`** (Android 13 SDK 33, Termux
  `0.119.0-beta.3` 1022, Nix 2.36.0, Python 3.14.11):
  - Upgrade producción `device-candidate-install.sh $HOME/tn-final-src` rc=0;
    backup `…20261226T101118Z`; candidato
    `k9bidmx3w72v9kb4rk62llvwnxg3rbad-termux-nix-671.d1d9f824ea4c.candidate.20261226T101118Z`;
    perfil `default-3-link -> hm0s0smy…-profile`; manifiesto payload 12
    entradas sha `16fc521d…`, 12/12 coinciden store/vivo/fuente y reproducible
    en host; `nix/bin` vivo = hashes M22 exactos (`a3c9c2f3…`, `352fcf64…`,
    `060c257e…`, …).
  - Mantenimiento: `maintenance.migrated` y log 537 B; primer intento de
    `py3compile` falló no fatal por ausencia de `dpkg`; reintento con adaptador
    compatible dejó `python` y `termux-exec` `ok`, pendientes solo cabecera
    (44 B).
  - Journal 3805 líneas sha `9e3a10b7…`; reconciliación
    `relink→materialized→materialized-diverted→relink` de `lib/python3.14`;
    caché `noop_safe=true` (`count=3798`).
  - Smoke real: `nix --version` 2.36.0, `nix eval` real `nix-ok`, Python
    `ssl/ctypes/sqlite3` `py-ok`, `pkg run python3` OK; `pkg install cowsay`
    rc=0 y ejecución correcta; `pkg remove cowsay` rc=0 (`kept 111`), perfil
    `default-5-link`.
  - Idempotencia: 2 activaciones rc=0, journal 4825 líneas sha `b6db25fe…`
    sin cambios, perfil/caché igual, `noop_safe=true`, payload `all_ok=true`.
  - Rollback: 3× `pkg rollback` rc=0 hasta `default-1-link -> 7hhnsb48…`,
    hashes M21 restaurados.
  - `--restore` del backup rc=0; perfil 109 elementos/`bba31da1…`, hashes
    `nix/bin`/`pkg`/protegidos/shims idénticos a la base, sin journal/caché/
    `maintenance.migrated`/shims M22; solo locks vacíos nuevos, generaciones
    históricas `default-3/4/5-link` y `lib/python3.14` symlink directo al
    mismo `realpath` del store (equivalencia canónica). `nix eval` real,
    `python3`, `pkg run python3`, `pkg list` operativos tras restaurar.
- **Limitaciones**: evidencia física únicamente (sin CI/AVD: cobertura faltante
  cubierta en dispositivo, sin repetir pipelines costosos); quedan store
  candidato/backups/generaciones históricas en datos de Termux sin GC;
  traceback no fatal inicial de mantenimiento documentado y resuelto por
  reintento. **Siguiente**: decisión separada de release/promoción solo con
  autorización explícita; no tocar `pins/`, tags ni releases sin pedirla.

## Auditoría técnica final M22 (2026-12-26, sesión 52): 3 defectos corregidos

- **Base/estado**: rama `main`, base `201bd6d` (árbol limpio, `origin/main`
  igual); este bloque añade fixes, tests y evidencia de auditoría. Evidencia
  Sprint 8 física preservada sin cambios; `pins/`, `v0.4.0-m22`, tags,
  releases y base estable M21 intactos; candidato NO promovido; sin acciones
  en teléfono físico, rebuilds, GC ni borrado de store paths/backups.
- **Defectos reproducidos y corregidos**:
  1. `scripts/termux-nix-activate`: la compactación del journal (>5000 líneas)
     conservaba solo la última entrada por ruta y rompía `--rollback`/
     `deactivate` en cadenas `symlink`→`relink` (dejaba enlaces gestionados
     huérfanos) y `replaced`+`relink` (perdía backup). Ahora colapsa cadenas
     simples preservando estado inicial/final, mantiene tipos complejos y
     paridad Python/Bash. Tests: `test_compact_journal_conserva_rollback_completo`,
     `test_compact_journal_replaced_relink_restaura_backup`.
  2. `scripts/device-candidate-install.sh`: `--restore` no limpiaba estado si
     el backup no tenía `state/` (prefijo sin estado previo). El backup crea
     siempre `backup/state` y el restore limpia/restaura journal, caché y
     marcadores. Test: `test_restore_limpia_estado_candidato_sin_state_previo`.
  3. `scripts/device-candidate-install.sh`: el rollback automático ante fallo
     de `pkg remove`/`install`/verificación solo restauraba perfil y flake y
     dejaba journal parcial, temporales y shims del candidato. Se factorizan
     `restore_state_from_backup`/`restore_payload_files_from_backup` y
     `recover_after_failed_install` aplica el alcance completo de `--restore`.
     Tests: `test_fallo_en_pkg_restaura_estado_y_shims_automaticamente`,
     `test_restore_recupera_tras_fallo_de_instalacion`.
- **Pruebas locales (código final)**:
  `TMPDIR=/var/tmp python3 -m unittest tests.test_m21_m22_upgrade
  tests.test_maint_parity tests.test_activation
  tests.test_activation_rollback_safety tests.test_activation_cache
  tests.test_activation_cache_integrity tests.test_activation_fault_recovery
  tests.test_activation_lifecycle tests.test_tools_payload -v` →
  **200 tests OK** (428.630 s). `tests.test_activation_perf -v` aislado →
  **1 test OK** (32.054 s; en la corrida combinada de 10 módulos falló solo
  el umbral `wall_noop=5.142s < 5.0s` por carga del host, 200/201 OK).
  `bash -n`, `python3 -m py_compile`, `git diff --check` OK.
- **Hashes**: `termux-nix` `a3c9c2f3…` y `termux-nix-maint-compat.py`
  `060c257e…` sin cambios; `termux-nix-activate` `352fcf64…` (antes
  `b5abecfe…`); `device-candidate-install.sh` `8238ef64…` (antes
  `09517ea9…`). Payload temporal de verificación `payload-sha256`
  `62574e51…` (no añadido al store).
- **Riesgo/recomendación**: la evidencia física Sprint 8 es de los hashes
  previos; los scripts modificados están validados solo en fixtures locales.
  Candidato **no listo para promoción automática**; sí auditado para la
  decisión separada de release tras revalidar los hashes nuevos en CI/AVD o
  dispositivo físico si la política lo exige. Ver
  `docs/evidence/m22/audit-2026-12-26.md`.

## Sprint 8 físico (2026-12-26, sesión 51): M21 → M22 CUALIFICADO en Android físico

- **Estado Git**: base `07314f5` (`docs(m22): sprint 8 bloqueado…`, histórico
  conservado); este bloque incluye código/tests/evidencia/documentación de la
  cualificación física autorizada. `pins/`, `v0.4.0-m22`, tags, releases y
  artefactos estables intactos; candidato NO promovido; sin rebuilds ni GC.
- **Resultado**: **CUALIFICADO en Samsung SM-G781U `ANON-DEVICE-01`** sobre
  línea base M21 limpia creada tras `pm clear com.termux` autorizado y
  bootstrap oficial `v0.3.0-m21` verificado (sha `d39274cf…`, manifiesto
  `0c2af439…` + firma OK). Evidencia previa del dispositivo preservada en
  `docs/evidence/m22/sprint8-device-preserved/` (96 ficheros); registro
  bloqueado `sprint8-2026-12-26.{md,json}` intacto. Nueva evidencia:
  `docs/evidence/m22/sprint8-physical-2026-12-26.{md,json}` +
  `sprint8-physical-2026-12-26/` (logs/JSON `s8c-*`/`s8d-*`).
- **Fixes de producción** (árbol fijado en dispositivo `$HOME/tn-s8-final`):
  1. `termux-nix-maint-compat.py` registra `materialized` en el journal al
     materializar un directorio; `termux-nix-activate` lo trata como no-op
     seguro en misma generación/caché, conserva `materialized-diverted` al
     compactar y limpia backups obsoletos en registros de enlace. Corrige la
     re-colisión repetida de `lib/python3.14` con `__pycache__`.
  2. `device-candidate-install.sh` respalda el estado exacto de shims del
     prefijo (`py3compile`, `py3clean`, `dpkg`, `dpkg-query`,
     `update-alternatives` y `.pre-termux-nix`) en `prefix-shims/` y `--restore`
     los restituye byte a byte (o retira los ausentes), con fallback
     conservador para backups antiguos.
  Tests nuevos en `tests/test_activation.py`, `tests/test_maint_parity.py` y
  `tests/test_m21_m22_upgrade.py`.
- **Pruebas locales**: `TMPDIR=/var/tmp python3 -m unittest
  tests.test_m21_m22_upgrade tests.test_maint_parity tests.test_activation -v`
  → **136 tests OK** (293.704 s); `bash -n`, `py_compile` y `git diff
  --check` OK.
- **Pasada física final**:
  - Upgrade producción `device-candidate-install.sh $HOME/tn-s8-final` rc=0:
    backup `…20261226T075552Z`, candidato
    `nk50sd34…-termux-nix-671.…candidate.20261226T075552Z`, perfil
    `default-3-link -> xyqjfh…-profile`, manifiesto payload 12 entradas
    `e3f83701…`, `nix/bin` vivo coincide con la fuente fijada
    (`termux-nix` `a3c9c2f3…`, activate `b5abecfe…`, maint-compat
    `060c257e…`); workaround legacy `pkg remove --force` + `pkg install`
    ejercitado; `maintenance.migrated` presente, log postinst `ok`, pendientes
    solo cabecera; `problems=[]`.
  - Reconciliación `materialized` → `materialized-diverted` → `relink` y
    `lib/python3.14` final symlink; dos activaciones idempotentes rc=0 con
    journal 3805 líneas/sha `d3e7464a…` y perfil sin cambios; caché
    `noop_safe=true`.
  - Python `ssl/ctypes/sqlite3` OK; `pkg run python3` OK; `pkg rollback`
    rc=0 devuelve perfil `default-1-link -> 7hhnsb48…`, hashes M21
    `b5ca4126…`/`b6df36f3…`, `activate` M21 rc=0.
  - Restauración M21 `--restore` rc=0 con shims restaurados; segunda pasada
    `s8d` (backup `…20261226T075741Z`) y operación real
    `pkg install cowsay` (rc=0, ejecuta), `pkg remove cowsay` (rc=0, 1
    eliminado/111 conservados), dos activaciones idempotentes posteriores
    (journal 4817 líneas/sha `703d0cb0…`, caché `noop_safe=true`,
    `problems=[]`).
  - Restauración final rc=0: línea base M21 equivalente (perfil/109
    elementos/`profile_json_sha256` `bba31da1…`, hashes M21, shims
    `py3compile`/`py3clean` symlink, `update-alternatives` real, sin
    journal/caché/marcador/helper), `python3` M21 OK, ~5.2 GiB libres. Única
    equivalencia: `lib/python3.14` symlink directo al mismo fichero real del
    store (`realpath` idéntico) en vez de cadena por generación.
- **Estado final del dispositivo**: línea base M21 limpia restaurada (la
  instalación M22 estable anterior se sacrificó con autorización para crear la
  línea base); quedan store paths candidatos y backups en `$HOME`, sin GC ni
  borrado manual. Candidato validado no es release publicado. **Siguiente**:
  solo con autorización explícita, evaluar promoción/release del candidato y
  limpieza normal de candidatos; no tocar `pins/`, `v0.4.0-m22` ni releases.

## Sprint 8 (2026-12-26, sesión 50): cualificación física M21 → M22 — BLOQUEADA

- **Estado Git**: HEAD sincronizado con `origin/main` =
  `b335d2adb15d99a95e2f554ea75e198651d8c9fe` (Sprint 7 intacto: `2f6fe56` +
  `b335d2a`). Sin cambios de código de producción; solo evidencia/documentación
  (`docs/evidence/m22/sprint8-2026-12-26.{md,json}`). `pins/`, `v0.4.0-m22`,
  tags, releases y candidato intactos; sin rebuilds, sin repetir baterías y
  sin tocar `kpdls333…` ni GC.
- **Resultado**: **BLOQUEADO por ausencia de línea base M21 física segura**.
  No se ejecutó upgrade, rollback ni restauración en el dispositivo y no se
  mutó el estado estable (solo inspección de solo lectura).
- **Dispositivo (solo lectura)**: SM-G781U `ANON-DEVICE-01`, Android 13 SDK 33,
  `arm64-v8a`, `com.termux 0.119.0-beta.3` (1022), Nix 2.36.0, prefijo
  `/data/data/com.termux/files/usr`; único `com.termux` en usuario 0; usuario
  150 Secure Folder inaccesible (`SecurityException`); `run-as` no permitido.
  Instalación estable **M22**: perfil `default-9-link -> 4f8235…-profile`,
  157 elementos, `termux-nix` `mf59r43…-termux-nix-803.78403d953b1a`, motor
  `a4caf51a…`, manager `d7872c68…` (`s1_plan_run`=3), `pkg` `a1e8a720…`,
  `maintenance.migrated` presente; Store solo con 3 paths M22 (sin M21);
  `usr-n` es prefijo APT antiguo sin `nix/` (swap del bootstrap M22
  `43e5c4f8…`). Almacenamiento al **97%** (3.624.500 KiB libres).
- **Opciones P0**:
  - **A (sandbox separado)**: no viable; no hay otra instalación Termux
    accesible verificada y no se instalan APKs no verificados ni se cambia
    identidad/datos.
  - **B (prefijo reubicado)**: no viable; `pkg` shim hardcodea
    `PREFIX=/data/data/com.termux/files/usr`; manifiesto firmado M21 y perfil
    usan `store_dir`/generación/store paths absolutos; bootstrap `prepare`.
    `--dest`/`install` solo contempla swap con `$PREFIX` (`check_links` rechaza
    enlaces al staging); scripts de producción hardcodean el prefijo vivo; no
    se puede probar aislamiento de todas las escrituras.
  - **C (backup/restauración completo)**: no autorizado/viable; la instalación
    viva ya es M22 y sustituirla por M21 para crear la línea base degradaría el
    estable (prohibido); 97% de almacenamiento ocupado; restauración no
    demostrada independientemente y sin sandbox desechable donde probarla.
- **Procedencia M21 esperada (no instanciada)**: tag `v0.3.0-m21` commit
  `d1d9f824ea4c…`; `bootstrap-aarch64.tar.gz` sha256 `d39274cf…` (112.136.160
  B); manifiesto firmado sha256 `0c2af439…` verificado con
  `keys/catalog-metadata.pub.pem` (OK); `termux-nix` `671.d1d9f824ea4c` store
  `lj67bmpz…`, generación `7hhnsb48…`, Nix 2.36.0-3 `wg4apz…`; sin
  `payload-sha256` (introducido en M22/Sprint 6).
- **Evidencia**: `docs/evidence/m22/sprint8-2026-12-26.md` y `.json`.
  Separación: Sprint 7 es evidencia host en fixture; Sprint 6 es evidencia
  física de payload/activación; Sprint 8 solo inspección física de solo
  lectura y bloqueo. **Siguiente**: desbloquear con un dispositivo/usuario
  Android verificado y con espacio para un M21 limpio, o con un procedimiento
  autorizado de backup/restauración demostrado independientemente y con
  almacenamiento suficiente.

## Sprint 7 (2026-12-26, sesión 49): ciclo M21 → candidato M22, rollback y fallos deterministas

- **Estado Git**: base `origin/main` = `704fd58`; commit de código
  `2f6fe56` (`scripts/device-candidate-install.sh`, `scripts/termux-nix`,
  `scripts/termux-nix-activate`, tests de payload/ciclo/fallos y nuevo
  `tests/test_m21_m22_upgrade.py`) y este bloque documental/evidencia. Árbol
  limpio; `pins/`, `v0.4.0-m22` y releases intactos; candidato NO promovido;
  sin rebuild de Nix/LLVM/Neovim/OpenSSL/bootstrap/catálogo ni suite completa.
- **Cambios de producción**: el instalador de candidato elige la versión
  `termux-nix` más reciente, deriva `arch`, respalda perfil/estado/etc/flake,
  detecta gestor M21 legacy (sin `s1_plan_run`), retira la entrada previa con
  `pkg remove --force` antes de `pkg install` (evita el conflicto real de
  ficheros de Nix), verifica todo el payload contra `payload-sha256`, poda la
  generación intermedia para que `pkg rollback` vuelva a M21, itera
  `rollback_to_backup_profile`, completa la migración M22 con
  `termux-nix activate`, y `--restore` repone estado y `nix/etc`. `sync_own_tools`
  valida el manifiesto (falla cerrando; M21 sin manifiesto sigue compatible),
  limpia helpers `termux-nix*` obsoletos; `after_profile_change` falla cerrando
  ante payload inválido. Motor: punto de fallo `before-maint-migrate` (14).
- **Pruebas locales** (`TMPDIR=/var/tmp`): nuevo `tests.test_m21_m22_upgrade`
  **8 OK** (29.663 s); batería enfocada upgrade + payload + lifecycle +
  fault_recovery + `PayloadIntegrationTests` **37 OK** (74.139 s); `bash -n`,
  `py_compile`, `git diff --check` OK.
- **Fixture aislado**: estado M21 realista con payload del tag `v0.3.0-m21`
  (sin manifiesto), flake/catálogo, perfil moderno, journal legacy, paquete
  legacy con conffile/postinst, ficheros de usuario y protegidos, y los scripts
  de producción de `device-candidate-install.sh`/`termux-nix`/motor. Verifica
  candidato seleccionado, manifiesto/fuente, helpers M22, migración legacy
  (`maintenance.migrated`, log, postinst una vez, pendientes vacío), caché
  válida, preservación de usuario/protegidos/conffile, activación normal
  idempotente, segunda instalación por S1 sin duplicados ni helpers obsoletos,
  `pkg rollback` a M21 operativo y `--restore` exacto. Fallos deterministas
  probados en: antes de payload (`nix-store` falla, sin mutación), tras payload
  antes de migración (`before-maint-migrate`), durante migración
  (`before-maint-script` con pendiente reintentada), durante activación
  (`after-unlink`) y tras activar antes de metadatos (`after-link`); todos
  recuperan con `termux-nix activate` y conservan payload/manifiesto/perfil/usuario.
- **`kpdls333…` (solo lectura)**: `default-15-link -> qn1d9w…-profile` conserva
  en su elemento `termux-nix` al candidato `kpdls333…`; no hay GC-root directo
  en `var/nix/gcroots`, pero los enlaces de generación del perfil son roots, así
  que no es huérfano obsoleto demostrado. No se borró ni se ejecutó GC.
- **Dispositivo físico**: ADB conectado (`ANON-DEVICE-01`, SM-G781U), solo
  inspección de lectura; su perfil vivo no es línea base M21 limpia (gestor/
  metadatos M22 estables, `maintenance.migrated` presente). Validación física
  del ciclo M21→M22 **pendiente**; no se alteró el estado estable. Sprint 6
  sigue siendo la evidencia física de payload/activación, no de este ciclo.
- **Evidencia**: `docs/evidence/m22/sprint7-2026-12-26.md` y `.json`.
  **Siguiente**: con autorización explícita, cualificar M21→M22 en dispositivo
  con línea base M21 aislada/segura y restaurar; decidir promoción/release solo
  entonces; cualquier limpieza de `kpdls333…` por ciclo normal de Nix.

## Sprint 6 (2026-12-25/26, sesión 48): fix en payload, instalado con pkg y ejecutado en dispositivo

- **Estado Git**: base `origin/main` = `265e30c`; commit de código `3e7d520`
  (`scripts/tools-payload.py` escribe manifiesto determinista
  `nix-support/payload-sha256`; tests de manifiesto/identidad y de
  `sync_own_tools` prefiriendo candidato; nuevo `scripts/device-sprint6-check.fish`)
  y bloque documental. Árbol limpio; `pins/`, `v0.4.0-m22` y releases
  intactos; sin rebuild de Nix/LLVM/Neovim/OpenSSL/bootstrap ni suite completa
  de 282 tests.
- **Pruebas locales**: `TMPDIR=/var/tmp python3 -m unittest
  tests.test_tools_payload tests.test_activation_cache_integrity
  tests.test_activation_lifecycle tests.test_activation_fault_recovery
  tests.test_compat_gate -q` → **44 OK** (152.708 s); payload solo 7 OK;
  `bash -n`, `py_compile`, `fish -n`, `git diff --check` OK.
- **Procedencia cerrada en las cuatro capas** (SM-G781U `ANON-DEVICE-01`,
  Android 13, `arm64-v8a`, `com.termux 0.119.0-beta.3`):
  código fuente `scripts/termux-nix-activate` sha `35e0a1d3…` con fix
  (`_dir_ok_no_symlink`=3, `real_dir_no_symlink`=2) → payload de producción
  generado por `tools-payload.py` en store path
  `kpdls333…-termux-nix-803.78403d953b1a.candidate.20261226T054715Z` con
  manifiesto sha `b2c80673…` que contiene el hash del motor y meta de versión
  candidata → instalado con `device-candidate-install.sh` (`pkg install`,
  pared 147 s), perfil `qn1d9w…-profile`, `sync_own_tools` sincroniza el motor
  candidato en `$PREFIX/nix/bin` y lo conserva → ejecutado realmente por
  `device-sprint6-check.fish` desde `$PREFIX/nix/bin/termux-nix-activate`
  (sha verificado antes/después, `RESULT: OK`, **19/19 PASS**, pared 154 s,
  logs `$HOME/termux-nix-sprint6-20261226T055018Z`). Cierra el hueco de
  Sprint 5 (que usó la copia `~/tn-sprint5-src`).
- **Escenarios físicos**: fixture con directorio de paquete enlazado y
  conffiles anidados (fresco 11.1 s, no-op 1.2 s, índice corrupto 5.1 s,
  caché ausente 5.2 s, delta add/remove 11.1/10.9 s, fault `before-rollback`
  `rc=137` 6.0 s, reanudación 7.7 s) y perfil real con 5 directorios de
  paquete enlazados: primera caché 31.8 s (`noop_check` 16.189 s, journal
  15722→15722), no-op 5.4 s (`noop_check` 5.108 s), índice corrupto 16.4 s,
  caché ausente 16.2 s; `dirs` sellados solo reales (excluye `etc/termux`,
  `etc/tls-3`, `etc/apt`, `etc/fish`, `glibc/var/krb5kdc`); perfil y journal
  intactos (`profile_json_sha` `92092057…`, 157 elementos).
- **Restauración verificada**: `--restore` (pared 238 s, rc=0) devolvió
  perfil `4f8235…`, 157 elementos (`profile_json_sha` `34990197…`), motor
  estable `a4caf51a…`, flake `140023b1…`, marcadores previos; se restauraron
  byte a byte journal (`1142600a…`) y caché (`98f47e67…`/`425d95bf…`) desde
  copias previas verificadas tras reescribir el rollback las filas `relink`.
  Comparación final vs línea base: todo igual salvo el nuevo store path
  candidato `kpdls333…` que permanece en el Store (residuo inerte) y el sha
  del script transferido corregido a `ef9daf6c…`; 15.691 entradas del journal
  verificadas, 0 discrepancias; lock libre, 0 procesos, `nix 2.36.0`
  operativo.
- **Evidencia**: `docs/evidence/m22/sprint6-2026-12-25.md` y `.json`.
  Candidato NO promovido. Siguiente: solo con autorización explícita, evaluar
  promoción/release y optimización del escaneo del perfil real.

## Sprint 5 (2026-12-25/26, sesión 47): validación física, fix de caché y restauración

- **Estado Git**: base `origin/main` = `7019039` (docs Sprint 4);
  fix de código `83a0d9d` (`scripts/termux-nix-activate` +
  `tests/test_activation_cache_integrity.py`) y este bloque documental. Árbol
  limpio; `v0.4.0-m22`, `pins/` y releases intactos; sin rebuild de
  Nix/LLVM/Neovim/OpenSSL/bootstrap ni suite completa de 282 tests.
- **Defecto real**: en SM-G781U `ANON-DEVICE-01` (Android 13, Termux
  `0.119.0-beta.3`) el perfil real contiene directorios de paquete enlazados
  (`etc/termux -> generación -> store`, `etc/tls-3`, `glibc/var/krb5kdc`);
  `_cache_dir_dirs`/`cache_expected_dirs` los sellaban atravesando symlinks y
  `_build_cache_snapshot` devolvía `None`: la caché nunca se creaba en el
  perfil real. Corregido para sellar solo directorios reales sin componentes
  symlink (el padre real sigue detectando reemplazos). Añadidas dos
  regresiones: directorio de paquete enlazado con conffiles anidados y estado
  rasgado entre los dos `os.replace` de `_publish_cache` (no existía cobertura
  explícita; no se añadió `fsync`, falla cerrado).
- **Pruebas locales**: 4 módulos focales (`test_activation_cache_integrity`,
  `test_activation_cache`, `test_activation_lifecycle`,
  `test_activation_fault_recovery`) con `TMPDIR=/var/tmp` → **38 OK**
  (64.928 s); `bash -n`, `git diff --check` OK.
- **Validación física** (script `scripts/device-sprint4-check.fish` sin
  modificar; logs `$HOME/termux-nix-sprint4-20261226T052208Z`, duración
  2m22.909s): **RESULT: OK**, 12/12 PASS. Escenarios reales: primera
  activación/caché 29.753 s (`noop_check` 16.040 s), no-op cacheado 5.306 s
  (`noop_check` 5.089 s), índice corrupto reconciliado 16.120 s; fixture:
  fresco 10.644 s, no-op 1.180 s, corrupto 4.305 s, caché ausente 4.318 s,
  delta add/remove 10.038/10.048 s, rollback interrumpido 4.756 s
  (`rc=137`) y reanudado 6.567 s. Objetivos <500 ms / <2 s no alcanzados en
  físico (correctitud prioritaria); no se optimizó.
- **Restauración verificada** contra la línea base: cadena `default ->
  default-9-link -> …/4f8235…-profile`, 157 elementos y `profile_json_sha`
  idénticos; journal 15.722 líneas y sha `1142600a…` idéntico; ficheros de
  estado y protegidos idénticos; **15.691 entradas del journal verificadas
  con 0 discrepancias** de destino; caché derivada válida (`noop_safe=true`,
  `count=14474`) sin restos temporales; `activate.lock` libre, sin procesos,
  sin transacción incompleta; motor estable `a4caf51a…` y `pkg` `a1e8a720…`
  sin cambios; `nix 2.36.0` operativo. Anomalía documentada: el conteo/sha
  amplio de symlinks del snapshot preliminar difiere (48.599→14.453) por
  entradas no gestionadas/efímeras (`tmp`); la verificación autoritativa por
  journal/perfil/estado cuadra.
- **Evidencia**: `docs/evidence/m22/sprint5-2026-12-25.md` y
  `docs/evidence/m22/sprint5-2026-12-25.json`; logs en el dispositivo citado.
  El fix no se instaló en el store del dispositivo (validación con motor
  candidato en `~/tn-sprint5-src`, como Sprint 4). Sin promoción de candidato.
- **Siguiente**: si se autoriza, incorporar el fix al payload/release y
  decidir si se optimiza el escaneo del perfil real (~15k líneas) para
  acercarse a los objetivos; no tocar `v0.4.0-m22`/`pins/` sin autorización.

## Sprint 4 (2026-12-25, sesión 46): la caché derivada no compromete corrección

- **Estado Git**: rama `main`; commits de código `95348cd` (motor de
  activación: validación completa de índice/dirs/firmas, lock
  `activate.lock`, guarda de migración M21/pendientes, parseo TSV con versión
  vacía, recuperación `conffile-replaced`, `sync_own_tools` elige versión más
  reciente; tests nuevos `test_activation_fault_recovery`,
  `test_activation_lifecycle`, `test_activation_cache_integrity`) y `2682317`
  (gate: rollback interrumpido, migración M21, lock y `sync_own_tools`);
  bloque documental siguiente. `v0.4.0-m22` y `pins/` intactos; candidato NO
  promovido.
- **Diseño verificado**: la caché sigue siendo derivada y no autoritativa. Un
  hit exige mismo `upgrade-from`/generación, hashes de journal/manifiesto,
  índice íntegro (sha/count), `dirs` exactos, firmas y `protected_sig`;
  además no puede saltarse `maintenance.migrated` ni filas pendientes. Cambios
  externos invalidan/suprimen caché; rollback la invalida antes de mutar y si
  muere a mitad se reanuda. Lock de transacción serializa/rechaza sin deadlock
  tras los locks de producción.
- **Pruebas locales**: 49 OK focalizadas Sprint 4; suite principal + gate +
  empaquetado (15 módulos) **282 OK** (`TMPDIR=/var/tmp`); `bash -n`,
  `fish -n`, `py_compile`, `git diff --check` OK. Evidencia completa y
  benchmark separado (fresco/legacy, reloj de pared vs `timing: total` y
  conteos) en `docs/evidence/m22/sprint4-2026-12-25.md`; corrige la
  ambigüedad `2.975/1.834 s` de Sprint 3 en
  `docs/evidence/m22/sprint3-2026-12-25.md`.
- **Fallo de dispositivo**: SM-G781U `ANON-DEVICE-01` desconectado (`adb devices`
  vacío): **sin validación física de Sprint 4**. Preparado y no ejecutado
  `scripts/device-sprint4-check.fish` (~5 min, sin reset/reinstalar
  bootstrap/borrar Store): fixture sintético (fresca, no-op hit, índice
  corrupto, caché ausente, delta add/remove, fault `before-rollback` y
  reanudación) y perfil real con respaldo de estado, no-op cacheado y
  reconciliación; secuencia de `adb push` en la evidencia.
- **Límites**: benchmark solo overlay `/var/tmp` sintético (no comparable con
  Android físico); caché sin fsync (dos `os.replace`, falla cerrado); firmas
  de directorio no detectan edición in-place de contenido; amenaza de mismo
  usuario forjando JSON fuera del modelo.
- **Siguiente**: al reconectar el dispositivo, ejecutar la secuencia física
  preparada y registrar tiempos/conteos reales; después decidir si se añade
  fsync/limpieza de temporales o se pasa a rendimiento/promoción, solo con
  autorización explícita.

## Sprint 3 (2026-12-25, sesión 45): activación proporcional al delta

- **Estado Git**: rama `main`; commits de código `36703a9` (caché derivada
  `$ACT_STATE_DIR/activate-cache` con `meta.json` + `index.bin`, no-op cacheado,
  delta rápido por `manifest.json`, invalidación segura de rollback/fallo) y
  `5c90e2e` (gate extendido y prueba de detección), más este bloque
  documental. `v0.4.0-m22` y `pins/` intactos; candidato NO promovido.
- **Diseño**: la caché nunca es autoritativa; se valida versión, prefijo,
  store, generación, sha del journal y manifiesto, firmas `lstat` de
  directorios padre, sha del índice y `protected`/`protected_sig`. Cualquier
  ausencia, corrupción, cambio externo o mismatch cae a reconciliación
  completa. Delta rápido separa rutas propias de generación, calcula
  altas/bajas/actualizaciones y sidecars; cambios externos marcan
  `<recfile>.unsafe` y suprimen caché. Rollback invalida la caché antes de
  mutar el prefijo. Un delta interrumpido registra retiradas consumadas como
  `unlink`; los enlaces nuevos previos al SIGKILL quedan `present` (política
  documentada).
- **Pruebas locales**: 149 OK (`test_activation`, `test_activation_perf`,
  `test_activation_rollback_safety` 13, `test_activation_cache` 11,
  `test_compat_gate` 10) y 108 OK (`test_m13_profile` y suites de payload/pkg/
  UX/compat/update); `bash -n`, `py_compile`, `git diff --check` OK.
- **Rendimiento local sintético 15k** (overlay `/var/tmp`, no comparable con
  tmpfs/dispositivo): no-op 0.053 s (noop_check 0.039 s), delta add 2.975 s
  pared (1.834 s total; primer delta incluye migración M21, optimizada a un
  `readlink` por paquete), delta remove 1.851 s (1.528 s total), rollback
  0.809 s. Detalle en `docs/evidence/m22/sprint3-2026-12-25.md`.
- **Dispositivo físico**: **sin validación** en esta sesión (`adb devices`
  vacío; teléfono desconectado a propósito). Objetivos <500 ms no-op y <2 s
  remove/rollback solo tienen cota local; falta ejecutar la prueba física
  agrupada (un no-op, add/remove, rollback y enlace externo) y restaurar el
  estado.
- **Siguiente**: cuando reconecte el SM-G781U `ANON-DEVICE-01`, validar mínima y
  agrupadamente con logs a disco y restaurar; registrar tiempos reales.
  Después, solo con autorización explícita, considerar promoción.

## Sprint 2 (2026-12-25, sesión 44): payload permanente, rendimiento y gate

- **Estado Git**: rama `main`; commits de código `3b11542` (payload único
  `scripts/tools-payload.py` + bootstrap/candidato real vía `pkg install`),
  `b921fd8` (limpieza de generación intermedia en `pkg_install_modern` + test
  de integración real de payload/sync/upgrade/rollback), `e495eb2` (gate
  ampliado a editores/apps/activación/packaging), `942f3e5` (motor de
  activación con caché de rutas, readlink directo y `rollback-simple` Python).
  Este bloque documental es el commit siguiente; `origin/main` al pushear.
  `v0.4.0-m22` y `pins/` intactos; candidato NO promovido.
- **P0 permanente**: `scripts/tools-payload.py` define la única lista de
  scripts (`PAYLOAD_BIN`) y ficheros etc (`PAYLOAD_ETC`). `build-bootstrap.sh`
  lo usa para el store del bootstrap; `device-candidate-install.sh` genera un
  store path `termux-nix-<version>.candidate.<ts>` y lo instala con
  `pkg install <store-path>`, de modo que S1 sustituye el `termux-nix` previo y
  `sync_own_tools` copia desde el payload nuevo sin staging manual. La
  restauración usa flake de backup + `pkg rollback` + verificación.
- **P1 rendimiento**: optimizaciones en `scripts/termux-nix-activate`
  (caché de rutas/destinos de symlink, readlink directo, no-op sin sondeo
  Python extra, `rollback-simple` Python con fallback completo a Bash si hay
  registros complejos, `b64:`, padres symlink o `FAULT_AT`). Fixture 15k local:
  no-op 0.409→0.292 s, delta add 1.683→1.066 s, delta remove 1.690→1.053 s,
  rollback 3.695→0.311 s; journal +200/+199 B por delta y 0 en no-op; rollback
  borra journal. Detalle y mediciones en
  `docs/evidence/m22/sprint2-2026-12-25.md`.
- **Gate**: `scripts/compat-gate.py` cubre además resolución de wrappers/LuaJIT/
  LPeg/parsers Tree-sitter, overrides y ejecutables de apps, no-op/delta/
  rollback/protección de activación, y packaging (`tools-payload.py` y
  `sync_own_tools` sin rutas obsoletas). `tests/test_compat_gate.py` 9 OK.
- **Pruebas locales**: activación 114 OK (219.8 s); perf 1 OK; compat gate 9 OK;
  `test_m13_profile` 46 OK; `test_tools_payload`+pkg_frontend+native_ux+
  p2_compat+build_candidate_flake+android_update_flow 62 OK; sintaxis
  `bash -n`/`fish -n`/`py_compile`/`git diff --check` OK.
- **Validación física** (SM-G781U `ANON-DEVICE-01`, logs
  `$HOME/termux-nix-validation-20261225T071853Z`, backup
  `termux-nix-candidate-backup-20261225T071632Z`, resumen
  `$HOME/tn-sprint-validation-4.out`): `RESULT: OK`, exit 0. Neovim (run/
  shell/functional con Lua 5.1+LPeg+tree-sitter/develop), Vim edit, OpenSSL
  4.1.1+SHA-256, `pkg ins` rc=1, perfil independiente, `own_tools_payload`,
  `profile_restored`, `existing_c_project`, `candidate_restored` PASS.
  Principal: remove 9.610 s rc=0, rollback 5.797 s rc=0, no-op 644 ms rc=0
  (antes 66.446 s / 33.717 s / 5.118 s); journal 15.722→15.737→15.752→15.752
  (+15/+15/0 líneas). Gate en dispositivo contra flake candidato y scripts
  nuevos: `compat-gate: OK (6 checks)`, exit 0. Estado final:
  `activation.current == profile == 4f8235pvz8x5zvjvbxxy6iwsx82lm31n-profile`,
  `termux-nix-activate` estable `a4caf51a…`.
- **Límites**: objetivos <2 s remove/rollback y <500 ms no-op **no alcanzados**
  en teléfono (9.6 s/5.8 s/644 ms); coste restante ~45k–105k `readlink` sobre
  ~15k entradas. zstd warning y aliases LLVM cosméticos siguen sin rebuild.
  No se reconstruyó Nix/LLVM/Neovim/OpenSSL/bootstrap/catálogo.
- **Siguiente**: si se quiere acercar a los objetivos, reducir la resolución
  repetida de ~15k entradas (posible índice/cache persistente o poda de
  equivalentes) sin debilitar rollback; después validar y promover solo con
  autorización explícita.

## Release estable M22 `v0.4.0-m22` (2026-12-24, sesión 43)

- **Publicada estable:** https://github.com/Leonisaurov/termux-nix/releases/tag/v0.4.0-m22
  (`isPrerelease=false`, `releases/latest=v0.4.0-m22`), promovida con
  autorización explícita desde `v0.4.0-m22-rc3` copiando sus 11 assets byte a
  byte (workflow `promote-release` run `51550949781`; run previo
  `51550795899` falló con 403 del token de Actions al crear el release y se
  diagnosticó: release vacío creado con token de usuario y reintento verde).
  Tag estable `v0.4.0-m22` → commit `78403d953b1a20b06ea525e30a0d3341fcde69b3`
  (mismo que rc3); `v0.4.0-m22-rc1/rc2/rc3` y `v0.3.0-m21` intactos.
- **Integridad:** bootstraps `x86_64 e4ac1178…6de` (114449728 B) y
  `aarch64 43e5c4f8…33` (112551590 B) idénticos por tamaño/digest a rc3;
  firmas Ed25519 `.json.sig` reverificadas con `catalog-metadata.pub.pem`,
  claves y script bootstrap iguales al repo, URLs estables HTTP 206.
- **Metadata estable nueva:** `pins/termux-nix-v0.4.0-m22.json` (creado
  2026-12-24T09:00:31Z, expira 2027-12-24; snapshots `faec40c8…`/
  `9967d7e2…`, agregador `2ddc4c83…`), notas
  `docs/releases/v0.4.0-m22.md`, `site/data.json` regenerado con release
  `v0.4.0-m22` (`previous_release=v0.3.0-m21`), `site/index.html` actualizado
  (sin texto de candidato), evidencia
  `docs/evidence/m22/final/stable-v0.4.0-m22.json`. El manifiesto candidato
  `candidate-v0.4.0-m22-rc3.json` (`not_stable=true`) no se reutiliza como
  metadata estable.
- **Límites heredados sin rebajar:** teléfono físico ARM64 rc3/M22 **no
  validado** (B6; última validación física m18), 16 KiB **NO VERIFICADO**
  (B22), Pacman `wireshark-qt` BLOQUEADO, sandbox B2 desactivado, B13/B14
  hosting/API sin cambios.
- **Instalación/actualización/rollback/smoke:** comandos exactos en
  `docs/releases/v0.4.0-m22.md`; el sitio usa `data-site="release.tag"` y
  `site/data.json` ya apunta a `v0.4.0-m22`.

## Auditoría final M22 release-readiness (2026-12-24, sesión 42)

- **Estado:** `v0.4.0-m22-rc3` sigue pre-release y `releases/latest` sigue
  `v0.3.0-m21`; no se tocaron bytes/tags/pins. Informe completo y eficiencia
  en `docs/M22-RELEASE-READINESS-AUDIT.md`.
- **Verificado de nuevo en local:** firmas Ed25519 de bootstraps rc3,
  manifiesto/pin y agregador; `candidate-manifest.py verify` `ok=true` (10
  fuentes, `not_stable=true`); Pages sirve `faec40c8…`/`9967d7e2…` y
  agregador `2ddc4c83…`; `termux-nix-bootstrap` archivado coincide con
  `scripts/termux-nix-bootstrap`; 67 tests focalizados OK (suite completa
  RC=0 en `c94def6`).
- **UX/rollback:** evidencia rc3/m20/m19 cubre P0, `nix develop/run/shell`,
  perfiles/rollback, `doctor`/`reconcile`, preservación de config y
  reparación de symlinks; huecos honestos: matriz completa M15 de 10
  plantillas no relanzada en rc3 (histórica m19 + rc3 cxx/python/S2 P1
  verdes), `pkg search`/`nix profile remove` sin línea propia rc3 (tests e
  histórico m19), fixtures upgrade/rollback omitidos en benchmark.
- **Investigación Pacman:** no existe en el repo evidencia de un `pacman
  -Syu` con openssl/coreutils; Pacman nunca se ejecutó en dispositivo
  (`sync=false`, `usable_on_device=false`). `wireshark-qt` es independiente
  (26 deps directas sin openssl/coreutils; importación de metadatos OK,
  build/instalación BLOQUEADO). El aislamiento `known_bad` de openssl 1:3.5.2
  aarch64 es de TUR APT, no Pacman.
- **Integridad atómica/rollback:** verificado en código y tests (reemplazo
  atómico con `os.replace` en el helper Python, journal write-ahead, backups
  `cp -a`/`mv`, colisiones fail/keep/replace, rutas protegidas
  `$PREFIX/var`/`$NIX_ROOT`/`bin/pkg`, materialización reversible); sin
  defecto probado de permisos/propiedad; integración en prefijo Pacman físico
  no ejecutada (B6).
- **Hallazgo POST-RELEASE:** `repo-sync` programado `51324933075` (commit
  `1d0752d`) falló en plan por `termux-tur/libllvm-classic-flang` broken en
  dependencia cruzada con `--partial`; no afecta bytes rc3 ni instalación;
  acción: aislar cierre inverso cross-source con fixture/test. No se relanzó
  en la auditoría.
- **Recomendación:** sin bloqueadores nuevos; promover a `v0.4.0-m22` solo
  con autorización explícita, preservando bytes rc3 y `latest` hasta entonces.
  Eficiencia: cierre RC3 18 h 08 min; 8 h 56 min en intentos P0 MicroVM
  fallidos por prerrequisitos de harness (PTY, rootfs, stdin de gencat).

## Actualización M22 RC3 (sesión 39–40, corte 2026-12-23/24)

- **Estable preservada:** `v0.3.0-m21` sigue siendo `releases/latest`; pin
  `pins/termux-nix-v0.3.0-m21.json` intacto. **No se ha promovido ningún
  candidato a estable.**
- **Candidato actual:** `v0.4.0-m22-rc3` (pre-release, `latest=false`)
  firmado: bootstraps x86_64 `e4ac117844fd64a054b38e126d5314c2377ea5ffa20ef8ca2833172cc07036de`
  (114449728 B) y aarch64 `43e5c4f864e1faa197d92e7de21ab3c29efea6dac1fb14c1b2ed0d9c4a328a33`
  (112551590 B), runs `51402170090`/`51402179689`; manifiesto/pin
  `candidate-v0.4.0-m22-rc3.json` / `pin-termux-nix-v0.4.0-m22-rc3.json`
  (+ `.sig`) run `51407683797`, 10 fuentes, `not_stable=true`. Snapshots
  finales en `catalog-snapshots-2`: x86_64
  `faec40c860b9869f2626542a96d5c270f0a74ae3c8e0bc36ef2054ab4c46dade`,
  aarch64 `9967d7e238e8789ace986f6afec10c1ac28bffcd649942cd28e99818108a7dd8`;
  agregador `2ddc4c83ae471744f3938142096f1d57f27b4dcab54366d95c18465f30919e0f`;
  Pages `51407677781` sirve ambos snapshots y agregador; `termuxpkgs`
  publicado `523ae9313db79e27bcb700039fcb853442134a2c59a34b84f6103b203e8b502e`
  (incluye `exit $?` de NixOS/nix#2176) y `termux-nix 803.78403d953b1a`.
  `catalog-snapshots-2` es el segundo Release de metadatos B13/B14; los
  índices mutables siguen en `catalog-snapshots`. `rc1`/`rc2`/M21 conservan
  sus bytes.
- **Cambios clave rc3:** `scripts/termux-nix`/hook sin overrides CLI de
  timeouts (defaults 60/300/5/0 + http2/2 solo si faltan; precedencia
  `NIX_CONFIG`/CLI/usuario; clasificación de fallos y rollback), parche
  #2176 `exit $?` integrado en `nix/termuxpkgs/default.nix`, gates sin
  reintentos harness por defecto (`ALLOW_NIX2176_RETRY=1` solo diagnóstico),
  `candidate-manifest`/`publish-cache`/`prune-snapshots`/Pages/remote-flake/
  retención con `release` por snapshot, P0 fresco valida defaults sin
  `NIX_CONFIG` y fixture E5, examples fijan agregador rc3 en `flake.nix` y
  `flake.lock`.
- **Gates rc3:** P0/E1–E7 AVD x86_64 `51409466724`: fresco **97 PASS/0
  SKIP**, migración **31 PASS/1 SKIP honesto**; P1 S2 AVD `51409483154`
  **113 PASS/0 SKIP**; MicroVM aarch64 4 KiB **109 PASS/0 SKIP** SELinux
  enforcing; declarativo `51445981195` AVD **63 PASS/0 SKIP**, MicroVM
  **59 PASS/0 SKIP** SELinux enforcing (sin reintentos #2176); benchmark
  `51409500793` **BENCH FAILS=0**, 4 intentos válidos/3 seleccionados,
  22 ops, **0/22 regresiones >15%** vs baseline M21; flake remoto
  `51409507489` `FAILS=0 SKIPS=0`; retención `51409519369` `deleted=0`
  (50 snapshots, 12 963 NAR, 0 faltantes, 7 799 huérfanos candidatos,
  `orphans_complete=true`). P0 MicroVM: 97 PASS / 0 SKIP (`51504552199`, `exit_code=0`, SELinux enforcing, sin timeout, sin reintentos #2176; rootfs 6 GiB y `--pty`, `max_rss_kb=4491420`). Fallos honestos de
  iteración rc3 conservados: `p0-microvm-aarch64-51409466724-FAIL.*` (sin
  `--pty`), `p0-microvm-aarch64-51445974855-FAIL.*` (rootfs 3072 MB lleno),
  `m22decl-x86_64/aarch64-51409492938-FAIL.*` (`flake.nix` con agregador rc2).
- **Pruebas locales:** suite completa `python3 -m unittest discover -s tests
  -q` RC=0; lint del commit final verde; YAML/`bash -n` OK; revisiones
  adversariales de subagentes sin hallazgos bloqueantes pendientes.
- **Límites abiertos:** B6 teléfono físico aarch64 desconectado; B22 16 KiB
  NO VERIFICADO; Pacman `wireshark-qt` BLOQUEADO; B13/B14 (hosting NAR
  individuales/API) abiertos aunque metadata overflow resuelto con
  `catalog-snapshots-2`; B2 sandbox sin cambios; fixtures upgrade/rollback
  omitidos honestamente en benchmark.
- **Siguiente:** no promover estable sin autorización explícita; si se pide,
  promoción `v0.4.0-m22` con los bytes rc3 verificados y procedimiento de
  actualización de `docs/M22-RC3-REPORT.md`; reconectar B6 para validación
  física; 16 KiB real/APK oficial; hosting NAR sin borrar históricos.
  Detalle completo en `docs/M22-RC3-REPORT.md`, `docs/M22-RELEASE-READINESS-AUDIT.md` y `PROGRESS.md`.

## Actualización M22 (sesión 37–38, corte 2026-12-23)

- **Estable preservada:** `v0.3.0-m21` sigue siendo `releases/latest`; pin
  `pins/termux-nix-v0.3.0-m21.json` intacto. No se ha promovido ningún
  candidato a estable.
- **Candidato actual:** `v0.4.0-m22-rc2` (pre-release) firmado: bootstraps
  x86_64 `9df00a22…4202` (114457718 B) y aarch64 `6ead1ff8…f8c3`
  (112480129 B), manifiesto/pin run `51310187220` verificados con
  `keys/catalog-metadata.pub.pem` y `scripts/candidate-manifest.py verify`.
  Snapshots finales x86_64 `a855aa85…e181f3`, aarch64
  `8f68ad80…b052e2`, agregador `95c626f9…21984b0` (narHash
  `sha256-FGtgVcA…cEcw=`). `v0.4.0-m22-rc1` queda como histórico con
  evidencia de fallos MicroVM (`-FAIL.*`). Los metadatos rc2 viven en el
  Release rc2 porque `catalog-snapshots` alcanzó el tope de 1000 assets.
- **Gates AVD x86_64 4 KiB rc2:** P0 fresco `51310237420` 95 PASS/0 SKIP;
  migración 31 PASS/1 SKIP honesto (baseline E1 no reproducido); P1 S2
  `51326886033` 113 PASS/0 SKIP; declarativo `51326194694` 63 PASS/0 SKIP
  (2 reintentos `AVISO-NIX2176`); logs en
  `docs/evidence/m22/final/*-51310237420.log`, `*-51326886033.log`,
  `*-51326194694.log`. `remote-flake` `51213561459` `FAILS=0 SKIPS=0`;
  retención `51213566263` dry-run `deleted=0` (48 snapshots, 12 957 NAR, 0
  faltantes, 7 799 huérfanos candidatos); benchmark rc2 `51310382598`
  (0/22 regresiones >15%; rc1 `51202273947` histórico).
- **Gates MicroVM aarch64 4 KiB rc2 (SELinux enforcing):** P0
  FAIL 7 (87 PASS/0 SKIP, `exit_code=7`, SELinux enforcing, sin timeout; `51310237420`): `pkg install vim neovim git ripgrep` falló por timeout de 10 s del NAR `termux-tree-sitter-0.27.3-aarch64` (caché deshabilitada 60 s), con cascada en `vim/nvim/git/rg`, `pkg remove vim` y coexistencia Bionic; causa `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` (líneas 2534–2536; CLI vence a `NIX_CONFIG`), no `NixOS/nix#2176`; evidencia `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`; ver §7.5; P1 S2 `51326886033` 109 PASS/0 SKIP (1 reintento
  `AVISO-NIX2176`); declarativo `51326208447` 59 PASS/0 SKIP (4 reintentos
  `AVISO-NIX2176`); evidencia en `docs/evidence/m22/final/` y
  `docs/M22-REPORT.md` §2/§4/§5/§12.
- **Causa raíz `signal 9` (`NixOS/nix#2176`):** el diagnóstico
  `51323546503` con `nix build -vvvv` descartó OOM/timeout con 8 GiB y
  5,6 GB libres: Nix 2.36 manda SIGKILL tras el EOF prematuro de coreutils
  en builders `bash -c` de `mkToolchainDerivation`. Mitigación de harness
  `1d0752d` (reintento acotado y registrado solo para
  `termuxpkgs-(sysroot|resource-dir|cc-wrapper)`; parsers P1 anclados en
  `426b33f`). Fix de producto (`exit $?` en `mkToolchainDerivation`)
  archivado en `docs/patches/nix2176-mktoolchain-exit.patch` porque el árbol
  debe conservar `nix/termuxpkgs` con hash `ecf36329…` del snapshot rc2
  (commit `c743323`); requiere nuevo snapshot/bootstrap (rc3) y no está en
  los bytes rc2.
- **Pruebas locales:** `python3 -m unittest discover -s tests -q` **RC=0**
  sobre `426b33f`; lint `51326866571` success; `bash -n` y YAML OK.
- **Límites abiertos:** B6 teléfono físico aarch64 desconectado; B22 16 KiB
  NO VERIFICADO (BUG kernel emulado/APK oficial); Pacman `wireshark-qt`
  BLOQUEADO; B13/B14 infraestructura; B2 sandbox sin cambios; fixtures
  upgrade/rollback omitidos honestamente en benchmark; el fix de Nix #2176
  no está en bytes rc2.
- **Siguiente:** (1) no promover estable sin autorización explícita; si se
  autoriza, crear snapshot/bootstrap rc3 con el parche `exit $?`, publicar
  y repetir gates con bytes nuevos; (2) validación en teléfono físico B6 al
  reconectarlo; (3) 16 KiB real/APK oficial; (4) hosting de NAR (B13/B14)
  sin borrar históricos. Guía detallada: `docs/M22-REPORT.md`,
  `docs/M22-ROADMAP.md`, `PROGRESS.md`.

Actualización sesión 32 (2026-12-22): implementados P0.A–P0.E en árbol
(planificador S1 común, registro/nix.conf unificados y sync transaccional de
fuentes, paridad de mantenimiento Python/dpkg, receta v3 opt-in, gate fresco
`p0-fresh-gate.yml` AVD+MicroVM, auditoría fan-out), con pruebas locales
focalizadas verdes (ver `PROGRESS.md`, `docs/M22-P0-AUDIT.md`,
`docs/M22-P0E-IDENTITY.md`, ADR-0010/0011/0012). `HANDOFF.md` histórico
siguiente conservado; pendiente CI/push y ejecución del gate fresco contra
release firmado, y `v0.3.1-m21` sigue sin publicar.

Última actualización histórica: 2026-12-22. **M21 estable `v0.3.0-m21`**
(`releases/latest`, pin `pins/termux-nix-v0.3.0-m21.json`) con assets
idénticos a RC2; matriz equivalente `50933022941` verde (NDK, AVD
`repofull`, Termux Runtime Fast+sim y MicroVM aarch64+Nix) y evidencia
`docs/evidence/m21-final-2026-12-21.{json,md}`. Teléfono físico aarch64
(B6) pendiente: M21 no validado en dispositivo; diferencias
kernel/vendor-policy documentadas. `v0.2.2-m20`/`v0.2.1-m19` y
`v0.3.0-m21-rc2` conservados.

Histórico 2026-12-18: Bootstrap **m19**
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

**Actualización M21 (corte 2026-12-20 sesión 18; detalle y diario
en `docs/CONTINUATION-M20-M21.md`, sesiones 11-17, y `REPORT.md`)**:
estable sin cambios, **`v0.2.2-m20`** (`releases/latest`; pin y
`v0.2.1-m19` intactos). M21 multirrepo implementado, publicado en pilotos
x86_64 y validado en AVD x86_64 API33 4 KiB:

- **Flakes nativos por fuente** (x11/root/glibc/tur x86_64) publicados en
  Release `repo-pilots` y servidos por Pages junto al catálogo firmado,
  lock determinista y tarball reproducible firmado. `extDeps` global
  recursivo en `bdcd5f0` (el flake resuelve deps de `termux-main`).
- **Caché por fuente firmada** (`fa49779`): `nix store sign` sobre
  `file://repo-cache` al exportar, verificación fail-closed con
  `keys/cache-public.key` y publish rechaza narinfos sin
  `Sig: termux-catalog:`. Pages construye desde cero: `repo-cache` se
  publica completo; el incremento lo da `--remote-inventory` en build.
- **Gestor M21 en canal de main x86_64**: Pages sirve
  `termux-nix 567.535ec677890a`, snapshot `018415f7…` (publish
  50590224175 success). Fix `535ec67`: `_SRC_LOADED` asociativo, que
  causaba `termux: unbound variable` en `pkg upgrade` por fuente.
- **Migración distribuida M20→M21 VALIDADA en AVD**: run 50590764894
  **success, `FAILS=0`** (58 PASS, artefacto
  `android-emulator-50590764894-m21migration`): desde `v0.2.2-m20` real,
  upgrade del gestor, sync firmado, install/search/build nativo de
  `termux-x11#xeyes`, `termux-root#btop` y `termux-glibc#glibc`
  (`gencat` enlazado glibc), coexistencia con `hello` Bionic, upgrade
  conservando origen, remove y rollback.
- **TUR parcial publicado** (`agg` aislado por `known_bad` ligado al
  índice; deriva upstream sin corregir; hashes intactos).
- **Infraestructura incremental publicada** (`0bc9411`, `4142b46`,
  `717dd60`, `dd98b07`, `092f656`, `52a5876`): checkpoints persistentes por
  fuente+arch (seed desde inventario firmado, 9 columnas, receta/abi,
  presupuesto tiempo/bytes, estimaciones adaptativas), selección por cierre
  del plan, exportación solo de lo construido, shards NAR
  `nar-pilot-<src>-<arch>-N` con índice/inventario acumulados firmados y
  metadatos sin cambios no subidos; `filter-cache.py --source-plan` excluye
  de la caché e inventario de la fuente los paths ya servidos por main
  (conservando siempre los outputs del cierre); Pages valida fail-closed
  con fallback a `cache/<arch>` de main.
- **Lotes reales root x86_64**: runs `50599034122` (5), `50599560914`
  (10/10), `50600479386` y `50600958644` (build 15/15, fallos de
  publicación por metadatos vacíos corregidos en `dd98b07`/`092f656`),
  `50602254096` (15/15), `50602847994` (20/20, commit `52a5876`),
  `50603697806` (run 8 failure: seed descartó deps de main → fix
  `81f2bba` `--upstream-inventory`), `50604086452` (run 9: 32/32,
  inventario final **104 paths**, catálogo **96 filas, pendientes 0**,
  35 NAR en shard 6, 88 deps de main excluidas) y `50604907617` (run 10
  sin cambios: seed conserva 260/260, `pendientes=0`, build 212 ms sin
  construir, 0 NAR nuevos, 11 assets sin cambios, solo `checkpoint-state`
  y `metrics`). Pages `50604442221` success validada externamente: 96
  filas, cierre 260 paths (150 de main), 19 tags/251 NAR remotos reales,
  0 faltantes, inventario 104 sin duplicados de main.
- **glibc x86_64 iniciado**: plan `mode=full` sin partial falla cerrado
  por `libpulse-glibc` broken (dependencia no permitida); con
  `partial=true` el plan aísla 7 (`assimp-glibc-static`,
  `gcc-libs-dev-glibc32-static`, `libopus-glibc-static`,
  `libpam-glibc-static`, `libpulse-glibc`, `pulseaudio-glibc`,
  `spirv-llvm-translator-glibc-static`), closure **407**. Run 12
  `50605297974` success: lote 5 (`alsa-lib-glibc`, `attr-glibc`,
  `attr-glibc-static`, `bash-completion-glibc`, `box64-glibc`) 5/5,
  11 closure paths, inventario **11**, catálogo **11 filas, pendientes
  396**, shard 1 con 5 NAR, export sha256 `a2d3c083…8503`; 25.3 s de
  build. Latencia de cola: run 11 falló por plan (no cola), run 12
  success. Evidencia: `/tmp/opencode/rootbatch8`, `/tmp/opencode/rootrun10`,
  `/tmp/opencode/glibcbatch1`.
- **glibc x86_64 lotes 2-4**: run 13 `50605599301` success (lote 15,
  15/15, inventario 26, catálogo 26, pendientes 381, shard 2); run 14
  `50605948286` success (lote 25, 23/25, catálogo 49, pendientes 358, shard
  3, fallidos `libacl-glibc`/`libacl-glibc-static`). Causa raíz del fallo:
  Pages no tenía aún los shards de glibc (último deploy 08:55); el narinfo de
  la fachada `attr-glibc` daba 404 y Nix intentó construirla. **Desplegar
  Pages tras cada piloto antes del siguiente lote** (Pages `50606513649`
  success dejó `attr-glibc` 200). Run 15 `50606690964` success con
  `retry_failed=true`: 25/25 (incluidos los 2 `libacl`), 0 fallidos,
  inventario 74, catálogo 74, pendientes 333, shard 4, export sha256
  `d596585f…c91c3c`, `checkpoint-failed` sin fallidos. Evidencia:
  `/tmp/opencode/glibcbatch2..4`.
- **glibc x86_64 cerrado**: lotes 5-7 (runs 15-18): 74 → 224 → **407**
  paths, catálogo **407 filas, pendientes 0**, shards 1-7, export final
  `ecaa75c6…dc18`; run 18 `183/183`, shard 7 (183 NAR), Pages
  `50609630276` success. Plan sin `partial` falla cerrado por
  `libpulse-glibc`.
- **TUR x86_64**: run 19 `50609824216` plan ok (upstream 662, convertidos
  537, plan 504, main_deps 253, excluidos 158) pero build falló cerrado en
  el manifiesto por colisión TUR/main (`arpack-ng`, 30 colisiones dentro
  del cierre). Fix `509045c`: claves calificadas `termux-main/<n>` para main
  y `depends` reescrito con `depends_qualified`; registro de deps
  realizadas por identidad `pname+versión+sha256`. Run 20 `50610596671`
  (TUR/`partial=true`, lote 50) falló cerrado en prefetch por 404 upstream
  de `ca-certificates`/`ca-certificates-java` (assets ausentes en Release
  `0.1` de TUR); ambos aislados en `known_bad` (plan TUR 488, excluidos
  174). Run 21 `50611128333` success: lote 50/50, 0 fallidos, 65 paths
  nuevos (50 TUR + 15 deps de main por deriva), shard 1 con 65 NAR,
  inventario 67 paths, catálogo 52 filas/pendientes 436, export
  `178eb14f…`, Pages `50614355219` success (narinfos 200). Coste dominante:
  xz de `0ad-data` (~21.5 min). Run 22 `50614630043` falló cerrado en
  prefetch por `hash mismatch` upstream de `glib-cross` 2.80.5-1 (índice
  `416e34…` vs real `7c8656…`), aislado en `known_bad` (plan 487,
  excluidos 175). Run 23 `50614797340` success: lote 100/100, 0 fallidos,
  307 paths nuevos (101 propios), shard 2 con 101 NAR, inventario 168
  paths, catálogo 152 filas/pendientes 335, export `972a8000…`, flake
  `b8c59d55…`, Pages `50616387889` success (narinfos dlib/aptitude 200 vía
  shard 2). Run 24 `50616719285` success: lote 100/100, 0 fallidos, 205
  paths nuevos (103 propios), shard 3 con 103 NAR, inventario 271 paths,
  catálogo 252 filas/pendientes 235, export `07a1a3fd…`, flake
  `b0a4a3e1…`, Pages `50618423596` success (gcc-13/gcc-16 200 vía shard
  3). Run 25 `50618617128` success: lote 100/100, 0 fallidos, 294 paths
  nuevos (110 propios), shard 4 con 110 NAR, inventario 381 paths,
  catálogo 352 filas/pendientes 135, export `6c0416f4…`, flake
  `2d52f2cd…`, Pages `50620259965` success (nodejs-22/nodejs-18 200 vía
  shard 4). Run 26 `50620452800` success: lote 100/100, 0 fallidos, 333
  paths nuevos (108 propios), shard 5 con 108 NAR, inventario 489 paths,
  catálogo 452 filas/pendientes 35, export `f4ac19c2…`, flake
  `dd9dcd20…`, Pages `50623242539` success (hare/python-seledroid 200 vía
  shard 5). Run 27 `50623435125` success: lote 35/35, 0 fallidos, 185
  paths nuevos (39 propios), shard 6 con 39 NAR, inventario 528 paths,
  **catálogo 487 filas/pendientes 0**, export `bd232494…`, flake
  `c66f2c27…`, Pages `50625362293` success (nerd-fonts/topiary 200 vía
  shard 6). **TUR x86_64 cerrado** (verificación completa: 487/487 filas
  con narinfo 200 y NAR 206/200). Run 28 `50625557785` NO fue idempotente
  porque main derivó (`38d2f580…`→`e050f2d9…`): 39 paquetes TUR con deps
  de main cambiadas se reconstruyeron (63 propios), shard 7, inventario
  591 paths, catálogo 487/pendientes 0, export `03d72e09…`, Pages
  `50626424197` success. Run 29 `50626654964` success en ~1.5 min:
  pendientes 0, `nada pendiente`, `lote sin narinfos nuevos`, sin subir
  NAR, catálogo idéntico `03d72e09…`, publicación sin cambios (11
  metadatos idénticos). **Idempotencia verificada**.
- **x11 x86_64**: plan local de índices vivos: cierre **1198**,
  main_deps 572, excluidos 2 (`cinnamon-settings-daemon-static`,
  `ghostty-static`), snapshot `4c4c409d…`. Primer lote de 50 despachado
  (`partial=true`) para medir tiempos.
- **x11 x86_64 run 1** `50626917874` success (~7 min): 50/50, 0 fallidos,
  251 paths nuevos (90 propios, 161 deps main filtradas), shard 1 x11 con
  90 NAR, inventario 92 paths, catálogo 52 filas/pendientes 1146, export
  `d5451d5f…`, flake `e9d2404f…`. Pages `50627605337` falló por error
  transitorio de GitHub Pages; reintento `50627796810` success (1oom/
  alacritty 200 vía shard 1). Run 2 `50627965338` success: lote 100/100,
  0 fallidos, 262 paths nuevos (102 propios), shard 2 x11 con 102 NAR,
  inventario 194 paths, catálogo 152 filas/pendientes 1046, export
  `b042a4ee…`, flake `de05796d…`, Pages `50628627964` success
  (adwaita/dmenu 200). Run 3 `50628814210` success: lote 100/100, 0
  fallidos, 328 paths nuevos (120 propios), shard 3 x11 con 120 NAR,
  inventario 314 paths, catálogo 252 filas/pendientes 946, export
  `fe78a2ab…`, flake `8c8b275d…`, Pages `50629912649` success
  (2bwm/gtk2 200). Run 4 `50630150522` success (~17 min): main derivó a
  `4193655b…` (manifiesto `f6cdf19e…`), 100/100, 0 fallidos, 363 paths
  nuevos (124 propios), shard 4 x11 con 124 NAR, inventario 438 paths,
  catálogo 352 filas/pendientes 846, export `a45e6ab8…`, flake
  `f14f23e2…`, Pages `50632020507` success (abiword/awesome 200). Run 5
  lanzado con 100 paquetes. Run 5 `50632254481` success (~8 min):
  100/100, 0 fallidos, 348 paths nuevos (111 propios), shard 5 x11 con
  111 NAR, inventario 549 paths, catálogo 452 filas/pendientes 746,
  export `0595f26b…`, flake `9a99806d…`, Pages `50633132596` success
  (amberol/caja 200). Run 6 `50633366575` success (~11 min): 100/100, 0
  fallidos, 381 paths nuevos (121 propios), shard 6 x11 con 121 NAR,
  inventario 670 paths, catálogo 552 filas/pendientes 646, export
  `632c3399…`, flake `3331ed5c…`, Pages `50634579082` success
  (celluloid/chocolate-doom 200). Run 7 `50634831756` success (~11 min):
  100/100, 0 fallidos, 349 paths nuevos (104 propios), shard 7 x11 con
  104 NAR, inventario 774 paths, catálogo 652 filas/pendientes 546,
  export `7d2f6669…`, flake `661c3b05…`, Pages `50635978134` success
  (cola ~6 min; aterm/atril 200). Run 8 `50636899955` success (~14 min):
  100/100, 0 fallidos, 417 paths nuevos (111 propios), shard 8 x11 con
  111 NAR, inventario 885 paths, catálogo 752 filas/pendientes 446,
  export `89fa9386…`, flake `99ff07c9…`, Pages `50638434065` success
  (cinnamon-session/drawio 200). Run 9 `50638632095` success (~6 min):
  100/100, 0 fallidos, 302 paths nuevos (103 propios), shard 9 x11 con
  103 NAR, inventario 988 paths, catálogo 852 filas/pendientes 346,
  export `cccb7baf…`, flake `8a0ebf58…`, Pages `50639283172` success
  (accessibility-inspector/alligator 200). Run 10 `50639518509` success
  (~11.5 min): 100/100, 0 fallidos, 389 paths nuevos (103 propios),
  shard 10 x11 con 103 NAR, inventario 1091 paths, catálogo 952
  filas/pendientes 246, export `1a6fac28…`, flake `12202f70…`, Pages
  `50640715939` success (analitza/ark 200). Run 11 `50640978692` success
  (~13 min): 100/100, 0 fallidos, 426 paths nuevos (112 propios),
  shard 11 x11 con 112 NAR, inventario 1203 paths, catálogo 1052
  filas/pendientes 146, export `ac703893…`, flake `2afa4228…`, Pages
  `50642407790` success (albert/angelfish 200). Run 12 `50642715291`
  success pero 0/100 construidos: fallo transitorio de GitHub Pages
  (HTTP 429/503 al bajar narinfos; Nix deshabilitó la caché). Lote
  intacto (catálogo 1052 filas/pendientes 146, 0 NAR nuevos). Run 13
  `50643593398` success: select tomó 46 pendientes nuevos (no reintentó
  los 100 fallidos), 46/46 construidos, shard 12 x11 con 75 NAR,
  catálogo 1124 filas/pendientes 74 (26 fallidos resueltos en el
  cierre), inventario 1278 paths, export `db49374e…`, flake
  `7324a6aa…`, Pages `50644915046` success. Run 14 `50645147141`
  success (~18 min, `retry_failed=true`): 74/74 construidos, 0
  fallidos, 446 paths nuevos (82 propios), shard 13 x11 con 82 NAR,
  inventario 1360 paths, catálogo **1198 filas/pendientes 0**, export
  `6bfa086d…`, flake `24647f9e…`, Pages `50647075333` success
  (akonadi-calendar-tools/akregator 200). **x11 x86_64 cerrado
  1198/1198**. Run 15 `50647315652` success (~1.5 min, idempotencia):
  pendientes 0, nada reconstruido, sin NAR nuevos, catálogo
  `6bfa086d…` y flake `24647f9e…` idénticos. Verificación completa
  1360/1360 narinfos+NAR OK (incluye las 1198 filas del catálogo) con
  firma ed25519 verificada. Siguiente: aarch64 por fuente (root,
  glibc, TUR, x11).
- **root aarch64**: plan local cierre 96, main_deps 83, excluidos 3
  (`libinput`, `showmethekey`, `veracrypt`, broken upstream), snapshot
  `de59ff79…`. Run 1 `50647996479` failure en build (publish skipped):
  50/50 construidos, 0 fallidos, export 50 filas, pendientes 46, pero
  `quedan 12 narinfos nuevos sin firma termux-catalog` (12 deps de main
  construidas localmente y copiadas por `nix copy` recursivo sin firmar).
  Fix en `scripts/build-catalog.sh`: sin inventario remoto se firma y
  verifica el cierre completo (`requisites.txt`), no solo `new_paths`;
  test estático añadido. Falta `inventory-aarch64.json` firmado de main
  en `catalog-cache`: el primer publish publicará 147 paths firmados
  (deps main incluidas) y se autorepara cuando exista; no bloquea.
- **Aarch64 por fuente (corte 2026-12-20, `main` `9d3e718`)**:
  - **root aarch64 CERRADO 96/96** (inventario 260 paths, shards 1-2,
    idempotencia run 4, verificación completa 260/260).
  - **glibc aarch64 CERRADO 408/408** (inventario 459 paths, shards 1-6,
    idempotencia run 7, verificación completa 459/459).
  - **TUR aarch64**: plan 379, **377 filas firmadas**, inventario **422
    paths** (`index_sha256 c83cd12f…`), shards 1-15; `zlib` y
    `zlib-static` (1.3.1-1) quedan aislados en `checkpoint-failed`
    porque ambos `.deb` dan HTTP 404 real upstream (302 al Release 0.1 de
    termux-user-repository/dists) y main ya ofrece `termux-zlib-1.4`.
    Intentar `known_bad` recortó ~96 dependientes ya construidos
    (catálogo 377→281) y se revirtió (`9d3e718`); estado final con lote
    vacío, hashes intactos, `checkpoint-failed` con 2 entradas, firmas
    de catálogo/checkpoint-failed/inventario verificadas, run
    `50681022905` y Pages `50681226938` success.
  - **Recuperación inventario main aarch64**: `recover-main-inventory.yml`
    run `50675603026` success publicó `inventory-aarch64.json` firmado en
    `catalog-cache` (`count=5345`,
    `index_sha256=89ddf084…32a3`), verificado con `cache-inventory.py` y
    openssl; Pages `50676297752` success.
  - **Optimizaciones M21 publicadas** (`4dfda27`, `e6cc79e`): zstd nivel 3
    + compresión paralela, inventario main firmado fail-closed también en
    publish, multi-inventario fuente+main, aislamiento de fallos de
    prefetch (`--failed-out`) y medición CPU `/usr/bin/time -v`.
    Benchmark TUR r12 `50676935825`: 15 paquetes/15 paths, prefetch
    145.96 MB en 3.99 s, `realise` 3.1 s, wall 9.5 s, 109% CPU, RSS
    305 MB, caché zstd 190 MB, 4 paths deduplicados, 0 descartes de main,
    shard 12, inventario 405 paths (antes 422 con 275 deps main
    históricas duplicadas, 0 solapamiento con main).
  - **x11 aarch64 CERRADO 1204/1204**: plan de índices vivos
    (`mode=full`, `partial=true`, run `50681560842`): cierre **1204**,
    main_deps 573, excluidos 2 (`cinnamon-settings-daemon-static`,
    `ghostty-static`), índice `bc894b5b…`, snapshot `770a7631…`; total
    `.deb` 5.64 GB. Lotes r1-r14 con `partial=true`, `publish=true`,
    0 fallidos; r15 vacío de idempotencia (`lote=0`, run
    `50694640060`, sin narinfos nuevos y catálogo/inventario intactos):
    - r1 `50681671970` (25 paq., 58 paths, inventario 58, shard 1);
      r2 `50682244128` (50, 59 paths, inventario 117, shard 2);
      r3 `50684158634` (100, 101 paths, inventario 218, shard 3).
    - r4-r9 (100 cada uno): inventario 343→466→581→695→801→914,
      shards 4-9, hechos 275→775. r9 Pages `50689006512` falló por
      rate limit de API (B13); mitigado en `4c388bf`, `59fcda0`,
      `c6d6174` (1 llamada API por Release en
      `validate-pages-cache.py`/`build-pages-tree.sh`, descarga directa
      por URL, fail-closed ante 403/5xx distinguiendo 404). También
      `8d7a248` reduce descargas API del piloto vía URL directa.
    - r10 `50691615917` (100, 103 paths, inventario 1017, shard 10);
      r11 `50692130196` (100, 103 paths, inventario 1120, shard 11);
      r12 `50692741790` (100, 113 paths, inventario 1233, shard 12);
      r13 `50693274465` (100, 109 paths, inventario 1342, shard 13);
      r14 `50694073112` (29 paq., 30 paths, inventario 1372, shard 14);
      r15 `50694640060` (0 paq., 0 paths, pendientes 0).
    - **Verificación completa**: catálogo firmado **1204 filas**
      (sha256 `13ea79da…6990`), inventario firmado **1372 paths**
      (`index_sha256 4b214732…b413`), 168 deps extra; 0 filas del
      catálogo fuera del inventario; firmas ed25519 de catálogo,
      checkpoint, checkpoint-state, flake e inventario válidas;
      `checkpoint-failed` sin fallidos; Pages final
      `50694435466` success (valida closure 1902 paths, 1204 filas,
      1887 URLs remotas) y sirve catálogo e inventario idénticos por
      sha256; muestras narinfo 200 / NAR 206 en shards 1-14.
- **Estado M21**: los 4 orígenes (x11, root, glibc, TUR) están
  cerrados en x86_64 y aarch64. **Siguiente**: validar instalación
  desde la caché firmada en Android cuando el teléfono B6 esté
  disponible (y/o validación aarch64 equivalente en AVD/CI); no
  promover M21 a estable (`v0.2.2-m20`) sin ese gate.
- **TUR excluidos (157)**: 124 broken + 33 cierre inverso; 115 broken por
  58 deps ausentes, casi todas de x11 (`sdl2`, `libxkbcommon`, `gtk3`,
  `electron43`…) y 9 sin deps ausentes. `plan` solo acepta deps de la fuente
  o `termux-main`; incorporar x11 exige cierre multi-fuente o publicar
  `termux-x11` y extender `depends_qualified`. Variantes TUR y Pacman siguen
  pendientes de gate/adaptador.
- **Siguiente hito**: continuar cobertura `mode=full` por lotes con
  `coverage` y medición e2e (conversión/publicación/reanudación/descarga),
  pilotos aarch64; release M21 solo con todos los gates y teléfono B6 o
  validación aarch64 equivalente. B22 (16 KiB) y B13/B14 siguen abiertos.

**Actualización M20 (corte 2026-12-18, rebasada sobre `main` `3028358`;
commits M20 en `789c24c`; `main` añade `6ac84b9`, `69f8dca`, `f20c3e2`,
`488e68c`, `60ddd35`, `69d2f9b`, `df8bf28`, `a16b065`, `b431e14` y
`5192c97`/`2296255`/`86bc1ad`/`6451d7a`/`3def2d1`/`1268064`/`3028358` con
canarios AVD reales y lote S2)**:
la Release estable **`v0.2.1-m19`**, su pin
`pins/termux-nix-v0.2.1-m19.json` y los bootstraps m19 permanecen
**intactos**. M20 añade (y documenta en `docs/M20-ECOSYSTEM.md` + evidencia en
`docs/evidence/m20/README.md`):

- **S2 Fase A** (`scripts/s2-plan.py`, `scripts/s2-align.py`,
  `s2/candidates.json`, `ci/s2-canaries.sh --candidates*`); binding scripts
  S2 intacto, **sin `verified-s2` nuevos**: solo `s2-ripgrep` y `s2-zlib`
  x86_64 4 KiB.
- **Lote S2 estático M20** (`flake-eval` `50401753095` success, x86_64 y
  aarch64): `ci/s2-canaries.sh` default ampliado a **19 canarios** (13 base +
  `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`); clasificación
  **19/19 en ambas arquitecturas**: 0 `autonomous`, 6 `path-adaptable`
  (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8
  `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`, `zstd`,
  `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`,
  `neovim`); `verified-s2` existentes intactos, sin recetas/verificaciones
  nuevas; aarch64 runtime y 16 KiB pendientes. JSON en
  `docs/evidence/m20/s2-canaries-*.json`.
- **Canarios AVD `mode=canaries` `50404236566`** (sobre `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
  **success**. `canaries-x86_64-50404236566.log`: **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`); `canaries-evidence.json` id
  `canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22 executable
  PASS**, **21/21 functional PASS**, `nano` functional **SKIP** honesto (sin
  edición headless). Carga real de bibliotecas con ctypes/`/proc/self/maps`/
  `LD_DEBUG` (libiconv/openssl/zlib) y operaciones reales por canario; preflight
  de confianza OK y `nix build --max-jobs 0` de outPaths publicados; `pkg
  update` snapshot `9ae1aa95…` 3067 paquetes. Validación local con checkpoint
  recuperado x86 y `--evidence canaries-evidence.json`: `rc=0`, `ok=true`,
  `errors=0`, `contradictions=0`, `functional=20`, `executable=1` (nano),
  `autonomous-verified=2` (`ripgrep`, `zlib`), `installable=3040`,
  `incompatible=1` (`octomap-static`), `published=0`, total 3064. Resumen
  `docs/evidence/m20/validate-canaries-x86_64.json`; logs/evidencia/tar en
  `docs/evidence/m20/`. Run previo `50401482262`: 18 PASS/4 FAIL reales
  (`libiconv`, `cmake`, `vim`, `neovim`) corregidos en `1268064`/`3028358`;
  histórico, no PASS.
- **Validador de catálogo** (`scripts/validate-catalog.py`, 29 canarios/8
  familias): focalizadas x86_64/aarch64 rc=0 (`27 installable + 2
  autonomous-verified` / `27 installable + 2 published`, 0
  autonomous-verified); completa x86_64 antes de recovery rc=1 fail-closed
  con `errors=17` legacy de 3 columnas y `contradictions=0`.
- **Recovery de deps legacy** (`scripts/recover-catalog-deps.py` + 30 tests
  OK, crítico APROBAR, integrado en `b431e14`): x86_64 recupera 1301 legacy y
  3 stale (`asciidoc`/`mycli`/`python-ctranslate2`) ⇒ validación **0 errores,
  3061 installable, 1 incompatible (`octomap-static`), 2 autonomous-verified,
  0 published**; aarch64 con `--fallback-flake-tar` x86 y
  `--skip-fallback-conflicts` recupera 152 (144 legacy + 8 completos) ⇒
  **0 errores, 3067 installable, 1 incompatible, 1 published (`gitea` por
  conflicto real catalog-tsv `28.5.0` vs fallback/checkpoint `28.4.0`)**;
  causa de los 17: 14 paquetes dependían de 11 legacy sin deps y 3 tenían
  deps stale; método sin rebuild con `catalog.json` de `termux-flake.tar.gz`
  publicado, sin publicar nada. Ver `docs/CATALOG-SYNC.md`.
- **Compatibilidad externa** (`scripts/compat-audit.py`, 23 tests locales,
  solo estático sin Nix real/AVD; no verifica nixpkgs; límite de rutas pegadas
  a bandera como `-I/bin/sh` en `docs/EXTERNAL-COMPATIBILITY.md`).
- **B6**: `scripts/device-validate.sh` TX/`execve` directo + control
  negativo/`SHEBANG_LIMIT`/`SHEBANG_STORE` listo, pero **sigue BLOQUEADO por
  hardware no disponible** (`tx status` offline, sin medición nueva; TX en
  `dev/device-next-steps.md:161-224`).
- **Transacción**: `TERMUX_NIX_FAULT_AT` (13 puntos SIGKILL, tests Python+Bash;
  8 fallos Bash preexistentes de `NoopFastPathTests` comparados contra
  baseline `73afef8`, no ocultos).
- **16 KiB (API 36.1, `mode=full`, 16k, bootstrap m19, APK master
  `e2b18af…`)**: `50363603389` failure de entorno (`/data` ~800 MB; logcat con
  4 líneas de `hasReadColorBufferDma`); `50365998007` failure de
  entorno/emulador por assert `mapper.ranchu`/`hasReadColorBufferDma` y
  `Broken pipe (32)`; `50368296283` flags de features overridden disabled y
  persiste assert (`AVD_TARGET=unknown`, fix `488e68c`); `50371149105`
  cmdline-tools 24.0/target `android-36.1`/sysdir OK, `/data` 5.8G/4.8G
  libres pero assert y crash-loop de `system_server` (mitigación SystemUI
  deshabilitada/esperas/cache v4 en `69d2f9b`); **`50373734861`** (sobre
  `69d2f9b`) arrancó con `PAGE_SIZE=16384`, kernel `6.12.38`, sdk=36/release=16,
  `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, sysdir
  correcto, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`,
  `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb install` intento 1
  Success, pagesize/Nix 2.36/ELF>=16 KiB PASS; `full.log` **69 PASS, 0 FAIL**
  hasta `nix store gc`/nano/hello y cuelgue en `nix flake check local
  trivial` por WARNING del kernel `maple_tree.h:748`
  (`commit_merge`/`vma_shrink`/`expand_downwards`, `execve` de `bash`, PID
  28010), **timeout 124, NO PASS**; `logcat.txt` con 1 assert
  `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan fail-closed rc=1);
  sin kernel BUG/panic; no es fallo de Nix/Termux Nix. **Cierre B22**:
  emulación x86_64 16 KiB defectuosa en el kernel (BUG/panic 6.6.50 API35;
  WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1), no bloquea release
  4 KiB; APK oficial v0.118.3 y aarch64 físico 16 KiB pendientes upstream.
  Evidencia: `full-50373734861.log`, `pagesize-16k-50373734861.log`,
  `avd-config-50373734861.log`, `termux-install-50373734861.log`,
  `interim-16k-50373734861.txt` y las de los runs previos en
  `docs/evidence/m20/`.
- **CI**: `lint` **`50404227483` success** sobre `3028358`; `lint`
  **`50398577443` success** sobre `b431e14`; `lint` **`50401476137` success**
  sobre `6451d7a`; `lint` **`50401753200` success** sobre `3def2d1`;
  `flake-eval` **`50401753095` success** (x86_64 y aarch64); `catalog`
  `50401475899` success sin builds (catalog skipped); `android-emulator`
  canaries **`50404236566` success**. Histórico: `lint` `50363543873` failure
  solo por umbral RSS (`66992KB` vs `65536KB`), corregido en `6ac84b9` (cota
  160 MiB, parche `54cfd4e`; `50364392000` success); `50365987903` success
  `69f8dca`; `50368287729` success `f20c3e2`; `50373726438` success
  `69d2f9b`; `50371138721` sin resultado final informado; runs `013f9b6`
  success sin relanzar. Recovery machine-readable en
  `docs/evidence/m20/report-x86_64.json` y `report-aarch64-summary.json`.
  **Pendiente al cierre**: release consolidada y Native UX pendientes de
  integrar (no declarar); B6 bloqueado (`tx status` offline); B22/16 KiB
  emulado sin PASS; `verified-s2` sin cambios; no se borran ni automatizan
  NAR. Detalle y límites exactos en `docs/M20-ECOSYSTEM.md`.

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
| M20 ecosistema (corte documental; rebasado sobre `main` `3028358`, commits M20 en `789c24c`) | **Implementado/probado en local y CI real; canarios AVD 50404236566 success y lote S2 50401753095 success; lint 50404227483 success sobre 3028358; B22 16 KiB emulado sin PASS; release consolidada/Native UX pendientes; sin `verified-s2` nuevos** | `docs/evidence/m20/README.md`: canarios AVD `mode=canaries` `50404236566` (bootstrap m19, APK release v0.118.3, API33 4 KiB, `release_tag=m19`): **success**; `canaries-x86_64-50404236566.log` **57 PASS, 0 FAIL, 1 SKIP** (`RESULTADO: FAILS=0`); `canaries-evidence.json` 22 canarios/8 familias, **22/22 executable PASS**, **21/21 functional PASS**, `nano` SKIP honesto; validación local `validate-catalog.py --evidence` rc=0/ok=true/errors=0/contradictions=0: functional=20, executable=1 (nano), autonomous-verified=2 (ripgrep/zlib), installable=3040, incompatible=1 (octomap-static), published=0, total 3064 (`validate-canaries-x86_64.json`); run previo `50401482262` 18 PASS/4 FAIL corregido en `1268064`/`3028358` (histórico). Lote S2 estático `flake-eval` `50401753095` success x86_64/aarch64: default 19 canarios (13 base + zstd liblzma xz-utils pcre2 gzip bzip2), 19/19 clasificados en ambas: 0 autonomous, 6 path-adaptable (ripgrep,zlib,liblzma,xz-utils,pcre2,bzip2), 8 rebuild-required (hello,libiconv,openssl,python,zstd,gzip,coreutils,curl), 5 special (bash,git,jq,nano,neovim); JSON `s2-canaries-*.json`; verified-s2 existentes intactos, sin recetas nuevas; aarch64 runtime/16KiB pendientes. Recovery x86_64 1301 legacy+3 stale ⇒ 0 errores/3061 installable/1 incompatible/2 autonomous-verified/0 published; aarch64 fallback 152 (144 legacy+8 completos) ⇒ 0 errores/3067 installable/1 incompatible/1 published (`gitea` 28.5.0 vs 28.4.0); `report-x86_64.json` + `report-aarch64-summary.json`; catálogo focalizado x86_64/aarch64 rc=0. 16 KiB sin PASS (ver `docs/16K-EMULATOR.md` y `BLOCKERS.md` B22). B6 bloqueado (`tx status` offline). M19 intacta | `docs/M20-ECOSYSTEM.md`, `docs/evidence/m20/README.md`, `docs/16K-EMULATOR.md`, `docs/CATALOG-SYNC.md`, `docs/S2-AUTONOMY.md`, `docs/S2-PACKAGES.md`, `BLOCKERS.md` |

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
7. **M20 (corte documental 2026-12-18, rebasado sobre `main` `3028358`)**:
   evidencia local/real y CI archivada en `docs/evidence/m20/` (ver
   `docs/evidence/m20/README.md`). Canarios AVD `mode=canaries` `50404236566`
   sobre `3028358` (bootstrap m19, APK release v0.118.3, AVD API33 4 KiB,
   `release_tag=m19`): **success**, `canaries-x86_64-50404236566.log` 57
   PASS/0 FAIL/1 SKIP (`RESULTADO: FAILS=0`), 22 canarios/8 familias,
   22/22 executable PASS, 21/21 functional PASS (`nano` SKIP honesto),
   evidencia `canaries-evidence.json` + `canaries-logs.tar.gz`; validación
   local `validate-catalog.py --evidence` rc=0/errors=0/contradictions=0
   (`functional=20`, `executable=1`, `autonomous-verified=2`, `installable=3040`,
   `incompatible=1`, `published=0`, total 3064; `validate-canaries-x86_64.json`).
   Run previo `50401482262` 18 PASS/4 FAIL corregido en `1268064`/`3028358`
   (histórico). Lote S2 estático `flake-eval` `50401753095` success
   x86_64/aarch64: default 19 canarios (13 base + zstd, liblzma, xz-utils,
   pcre2, gzip, bzip2) 19/19: 0 autonomous, 6
   path-adaptable, 8 rebuild-required, 5 special; JSON `s2-canaries-*.json`;
   `verified-s2` sin cambios, sin recetas nuevas; aarch64 runtime/16KiB
   pendientes. Recovery deps legacy resuelto (`b431e14`, `recover-catalog-deps.py`
   30 tests OK): x86_64 0 errores/3061 installable/1 incompatible/2
   autonomous-verified/0 published; aarch64 0 errores/3067 installable/1
   incompatible/1 published (`gitea` conflicto 28.5.0 vs 28.4.0); reports en
   `docs/evidence/m20/report-x86_64.json` y `report-aarch64-summary.json`.
   16 KiB: sin PASS (emulación x86_64 defectuosa en kernel; B22 no bloquea
   release 4 KiB; aarch64 físico/APK oficial pendientes upstream). CI:
   `lint` `50404227483` success sobre `3028358`; `lint` `50398577443`
   success `b431e14`; `lint` `50401476137` success `6451d7a`; `lint`
   `50401753200` success `3def2d1`; `flake-eval` `50401753095` success;
   `catalog` `50401475899` success sin builds; canaries `50404236566`
   success; histórico de lint/16K en `PROGRESS.md`. **Pendiente**: release
   consolidada y Native UX pendientes de integrar (no declarar); B6 sigue
   **BLOQUEADO** (`tx status` offline); `verified-s2` sin cambios; no se
   borran ni automatizan NAR. Detalle: `docs/M20-ECOSYSTEM.md`,
   `docs/CATALOG-SYNC.md`, `docs/S2-AUTONOMY.md`.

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

### M21 incremental (sesión 19, corte 2026-12-21): Pacman selectivo y fix Pages

- **Commit `07958ef`** pusheado: resolución cruzada, cierre de fuentes,
  inventarios repetibles, 5 gates TUR y tests. 10 dry-run CI de gates TUR
  (ambas arquituras) `success`.
- **TUR continuous x86_64 publicado**: run `50702239627` success, 1 paquete
  (`hello-tur-continuous 0.1`), inventario 1 path
  (`yy03xhmhd7wl2cvfqn62bfm49r7s664r`), shard 1, 14 assets en
  `repo-pilots`.
- **Pacman vs APT x86_64**: comparación completa con `.db` firmadas
  (`/tmp/opencode/m21pacman/compare-x86_64.json`): 5188 nombres comunes,
  132 solo-APT, 1 solo-Pacman (`wireshark-qt`), 118 movidos de
  componente; deducción: Pacman no sustituye APT en masa.
- **Importación selectiva Pacman** (`scripts/multirepo-catalog.py`
  `pacman-import`) + tests: importa solo seleccionados/ausentes con
  cierre Pacman y reutilización APT; real `import-missing-x86_64.json`
  selecciona solo `termux-pacman-x11/wireshark-qt` (26 refs catálogo,
  0 extras Pacman). Sin commitear aún hasta el push de esta sesión.
- **Fix Pages**: `scripts/build-pages-tree.sh` deriva las fuentes de los
  catálogos firmados `catalog-<src>-<arch>.tsv` de `repo-pilots` en vez
  de lista fija; test en `tests/test_site.py`. Tras push, verificar Pages
  y `termux-tur-continuous/x86_64` (narinfo 200/NAR 206). `pages.yml`
  `50702428431` quedó ghost-queued; re-despacho `50705259042` success
  pero sin continuous por el bug.
- **Siguiente**: commit/push; verificar Pages con continuous; publicar en
  serie `tur-continuous` aarch64, `tur-multilib` x86_64+aarch64,
  `tur-on-device`, `tur-hacking`, `tur-nightly` (con Pages y narinfo
  200/NAR 206 entre lotes); reejecutar TUR estable parcial/full.

### M21 incremental (sesión 20, corte 2026-12-21): gates TUR extra publicados

- **Todos los gates TUR extra publicados y servidos por Pages en ambas
  arquituras** (catálogo firmado, inventario firmado, narinfo 200/NAR 206
  verificados en cada path): `tur-continuous` (1), `tur-multilib` (9),
  `tur-nightly` (1), `tur-on-device` (3, con dep cruzada
  `termux-tur/moarvm`), `tur-hacking` (2, con deps cruzadas root+tur).
- **Fix Pages de cierre cruzado** (`2492737`): `build-pages-tree.sh`
  ordena orígenes base primero (x11/root/glibc/tur) y pasa las cachés de
  fuentes ya montadas como `--fallback-dir` a `validate-pages-cache.py`;
  sin esto `on-device` se rechazaba fail-closed (narinfo de `moarvm` está
  en la caché de TUR, no en main). Las filas propias siguen exigiéndose en
  el stage; fallo de validación ahora imprime el motivo.
- **TUR estable re-planificado con cierre cruzado**: dry-runs CI
  `mode=full partial=true` x86_64 `50711940417` (plan 643, main 363,
  incompatibles 20, pendientes 0) y aarch64 `50713943196` (plan 649,
  main 348, incompatibles 21, pendientes 0); 156/274 filas nuevas
  resolubles y 0 publicadas perdidas. Nuevos pendientes incluyen paquetes
  grandes (chromium/brave/electron/0ad): construir en lotes acotados.
- **Cola fantasma**: Pages `50707815562` y repo-pilot `50712111278`
  quedaron `queued` sin jobs; re-despachar funciona (cancelar responde
  completed).
- **Límite**: sin validación Android/aarch64 real nueva (B6 desconectado);
  estable `v0.2.2-m20` intacto. Diario detalle: sesiones 19-20 en
  `docs/CONTINUATION-M20-M21.md`.

### M21 (sesión 22): sync incremental automatizado

- `scripts/repo-sync.py` + `.github/workflows/repo-sync.yml` (schedule
  diario solo detección; despacho manual con `build=true` y
  `publish=true` solo con `max_entries=1` que llama como reusable a
  `repo-pilot.yml`); `repo-pilot.yml` gana `workflow_call` y anota
  `pending_active` en el estado firmado. `tests/test_repo_sync.py` 12 OK,
  suite focal 89 OK. Validado en CI (`d4b0e4b`): detección `50717087789`
  success (18 entradas, 4 cambiadas: x11 y TUR en ambas arqs, 1
  seleccionada, 3 diferidas) y reusable `repo-pilot.yml` `50717170544`
  success (`build=true`, `publish=false`, x86_64, lote 2/2, 5 paths,
  `pending_active=177`, publish skipped). Estable `v0.2.2-m20` intacto;
  publicación incremental desde `repo-sync.yml` aún no ejercitada (tras
  publicar exige despachar Pages y verificar antes del lote siguiente).

### M21 (sesión 21): Pages restaurado y guardas contra runs fantasma

- **Causa del 404 de hacking/on-device**: un run fantasma de Pages
  (`50707815562`, commit viejo `3c770ff`) despertó tarde y desplegó un
  árbol con el script previo al fix de fallback cruzado; omitió esas dos
  fuentes con AVISO y pisó el despliegue bueno. No era CDN.
- **Restaurado**: Pages `50714326838` success sobre `f717c31`; todas las
  fuentes TUR extra/base responden 200 y los NAR de hacking/on-device
  pasan narinfo 200/NAR 206 en ambas arquitecturas.
- **Fix `4d5db4c`**: `build-pages-tree.sh` aborta el árbol completo si un
  catálogo firmado de `repo-pilots` no valida fail-closed (no omite la
  fuente); `pages.yml` rechaza desplegar si el generador difiere de
  `origin/main` (run rezagado con commit viejo). Tests `test_site` 16 OK.
- **AVD repofull cross-source (`42d2961`) VALIDADO**: run `50714719231`
  (AVD x86_64 4 KiB) success en 8m4s; los 5 flujos `repofull` (`xeyes`,
  `btop`, `glibc`, `nqp`, `aircrack-ng`) con `FAILS=0`, incluidas las
  deps cruzadas de `on-device` (`termux-tur/moarvm`) y `hacking`
  (`termux-root` + `termux-tur`). Fail-closed de kernel/logcat OK.
- **Verificador M21**: `scripts/m21-verify-pages.py` + evidencia
  `docs/evidence/m21-sources-2026-12-21.json` (10 fuentes publicadas,
  firmas de catálogo/inventario OK, 32 NAR 206, 0 fallos); `test_site`
  17 OK. `docs/M21-SOURCES.md` documenta estabilidad y publicación.
- **Límite**: sigue sin validación Android/aarch64 real del teléfono (B6
  desconectado); estable `v0.2.2-m20` intacto.

### M21 (sesión 23, corte 2026-12-21): TUR x86_64 488 filas, fix de Pages por deps cruzadas y candidato

- **Implementado**: política de fallos de 7 columnas con backoff
  (`failure-policy.py`), cache-buster en descargas de assets del Release
  (`041c7b8`), verificación de inventario firmado Release↔Pages (`9b58639`),
  fix de flake por arquitectura (`2cebfcc`) y fix de Pages para
  dependencias cruzadas mutuas entre fuentes (`4082992`: staging de todas
  las fuentes + validación en dos fases con fallback a `main` y a los
  stages de las demás fuentes de la misma arch).
- **Publicado**: TUR x86_64 en **488 filas** firmadas (inventario 565
  paths) tras el run `repo-sync` `50744948011` (20 paquetes grandes,
  publish success; `done_closure=488`, `failed_active=80` transitorios por
  429 en backoff, `pending_active=75`, `sync_complete=false`). Pages
  `50747242609` (commit `8fe0fa7`) **success**; verificación completa
  `m21-verify-pages.py --source termux-tur --arch x86_64 --check-nars`:
  firmas OK, 565/565 narinfo 200 + NAR 206; muestras `0ad`, `chromium`,
  `brave`, `biber-installer` y `perl-net-ssleay` desde
  `cache/repos/termux-tur-on-device/x86_64` 200/206. TUR aarch64 sigue en
  377 filas con 274 resolubles nuevas. Evidencia Pacman x86_64+aarch64 en
  `docs/evidence/m21-pacman-2026-12-21/`.
- **Validado funcionalmente (AVD x86_64 API33 4 KiB)**: repofull
  `50739866518` `FAILS=0` (5 flujos por fuente) y migración real
  M20→M21 `50743837558` `FAILS=0`; evidencia
  `docs/evidence/m21-android-2026-12-21/`. Teléfono físico aarch64 (B6)
  sigue desconectado; no sustituido por DroidLoom/Termux Runtime.
- **Siguiente**: run de recuperación acotada TUR x86_64 `50750982573`
  (`max_packages=20`, `max_seconds=1500`, publish) y bootstraps del
  candidato `v0.3.0-m21-rc1` (`50751186101` x86_64, `50751189944`
  aarch64); tras cada publish, Pages + verificación antes del siguiente
  lote. Candidato en release **prerelease** `v0.3.0-m21-rc1`; sin
  promoción: estable sigue `v0.2.2-m20` (y `v0.2.1-m19` intacta), falta
  validación física aarch64 real (B6). Pin del candidato publicado como
  asset `pin-termux-nix-v0.3.0-m21-rc1.json` en `catalog-snapshots`
  (protege snapshots x86_64 `018415f7…`/aarch64 `9480d9d5…` sin cambiar
  `pins/` del repo ni la release estable del sitio).
- **Siguiente hito**: recuperar los 80 fallidos transitorios + 75
  pendientes TUR x86_64 y planificar lotes acotados TUR aarch64 (377→274
  resolubles), con verificación 200/206 entre lotes; verificar bootstraps
  del candidato y decidir pin de snapshots sin alterar la release estable
  del sitio; M21 a estable solo con gate B6.

### M21 (sesión 24, corte 2026-12-21): lote #1 TUR x86_64 completado y candidato verificado

- **Publicado y verificado**: run `50750982573` **success** completo;
  TUR x86_64 en **506 filas** firmadas, inventario **584 paths** (+19),
  `done_closure=506`, `failed_recoverable=62` (`next_retry_at`
  `2026-12-21T07:44:50Z`), `pending_active=75`, `failed_permanent=0`,
  `sync_complete=false`; firmas OK y 19/19 paths nuevos narinfo 200 +
  NAR 206.
- **Candidato M21 (no estable)**: bootstraps `v0.3.0-m21-rc1` x86_64
  (`50751186101`) y aarch64 (`50751189944`) **success**; firmas ed25519
  de manifiestos OK y sha256/tamaño coherentes con `.sha256`/assets
  (tarballs completos no descargados localmente). Pin
  `pin-termux-nix-v0.3.0-m21-rc1.json` como asset en
  `catalog-snapshots` (snapshots x86_64 `018415f7…`, aarch64
  `9480d9d5…`), sin tocar `pins/`; sitio estable sigue `v0.2.2-m20`.
- **Siguiente**: run `50754138110` (TUR x86_64, lote #2, misma política)
  ya lanzado; tras cada publish verificar Pages/narinfo 200+NAR 206
  antes del siguiente; luego TUR aarch64 (377 filas, 274 resolubles).
  Sin promoción de M21 sin validación física aarch64 (B6).

### M21 (sesión 25, corte 2026-12-21): TUR x86_64 cerrado (644/644) y aarch64 en marcha

- **Publicado y verificado**: TUR x86_64 completado en 8 lotes
  acotados (`50750982573`, `50754138110`, `50756435404`, `50759358216`,
  `50760909407`, `50762234088`, `50764055255`, `50765345676`), todos
  **success** con Pages + verify. Estado final firmado: **644 filas**
  (= `plan_closure`), inventario **741 paths**, `done_closure=644`,
  `failed_active=0`, `failed_permanent=0`, `pending_active=0`,
  **`sync_complete=true`**; 741/741 paths con narinfo 200 + NAR 206.
- **En curso**: primer lote TUR aarch64 `50767731386` (377 filas
  publicadas, 274 resolubles nuevas; misma política acotada,
  publish→Pages→verificar por lote). Mantener aislados
  `zlib`/`zlib-static` (`known_bad` por hash, upstream 404).
- **Candidato M21 (no estable)**: sin cambios; bootstraps firmados
  `v0.3.0-m21-rc1` verificados por firma de manifiesto y pin asset en
  `catalog-snapshots`; estable sigue `v0.2.2-m20` (`v0.2.1-m19`
  intacta). Sin promoción sin validación física aarch64 (B6).
- **Siguiente**: continuar lotes acotados TUR aarch64 verificando
  narinfo 200 + NAR 206 tras cada publish hasta `sync_complete=true` (o
  clasificar fallos); no construir en local; no tocar releases estables.

### M21 (sesión 26, corte 2026-12-21): cierre completo de TUR aarch64 (647/647) y verificación final de TUR

- **TUR aarch64 cerrado**: 16 lotes acotados (`50767731386`,
  `50769849523`, `50771272911`, `50773086465`, `50774733856`,
  `50777080839`, `50778538997`, `50779967695`, `50782503739`,
  `50784152172`, `50786494712`, `50788647210`, `50790285962`,
  `50795666275`, `50799087014`, `50803392074`), todos **success** con
  publish→Pages→verify (salvo reruns documentados de #8 por Pages y #13
  por artefactos `github-pages` duplicados). Estado final firmado:
  catálogo **647 filas** (= `plan_closure`), inventario **702 paths**,
  `done_closure=647`, `failed_active=0`, `failed_permanent=0`,
  `pending_active=0`, **`sync_complete=true`**; snapshot `d9c7057b…`.
- **Fix `ced631e`**: `build-catalog.sh` pasa `--prefetch-metrics` a
  `isolate-prefetch-failures.py` para conservar `error_class`
  (`permanent:http-404`); `sources/pilots.json` aísla por hash/versión
  exactos `openssl`, `openssl-static` y `openssl-tool` TUR aarch64 (404
  upstream); cierre 650→647 sin editar hashes. Los 8 `permanent:http-404`
  del lote #14 eran transitorios upstream (respondían 206 minutos después)
  y se recuperaron con `retry_permanent=true` en el lote #15.
- **Verificación final TUR** (RC=0, sin builds;
  `docs/evidence/m21-tur-final-2026-12-21.json`):
  `m21-verify-pages.py --repo Leonisaurov/termux-nix --source termux-tur
  --arch both --check-nars --release-assets` → x86_64 644 filas / 741
  paths con **741/741** narinfo 200 + NAR 206; aarch64 647 filas / 702
  paths con **702/702** narinfo 200 + NAR 206; firmas de catálogo,
  inventario y checkpoint-state OK; `sync_complete=true` en Release para
  ambas.
- **Candidato M21 (no estable)**: sin cambios; prerelease
  `v0.3.0-m21-rc1` con bootstraps firmados y pin
  `pin-termux-nix-v0.3.0-m21-rc1.json` en `catalog-snapshots`. Estable
  sigue `v0.2.2-m20` (y `v0.2.1-m19` intacta). **No se promueve** sin
  validación física aarch64 real (B6).
- **Siguiente**: TUR sin pendientes; repo-sync diario sigue solo
  detección. Queda el gate B6 (teléfono físico aarch64 desconectado) y
  la verificación completa de tarballs de bootstrap del candidato si se
  requiere instalación; no tocar releases estables.

### M21 (sesión 27, corte 2026-12-21): RC2 publicada y CI enfocada verde; B6 pendiente

- **Latest de Releases corregido** (`88c389c`): workflows/scripts internos
  usan `--latest=false`; `bootstrap.yml` crea tags `*-rc*`/`*-alpha*`/
  `*-beta*`/`*-pre*` con `--prerelease --latest=false` y estables con
  `--latest=true`. `releases/latest` restaurado a **`v0.2.2-m20`** (verificado
  por API; `v0.2.1-m19` y `v0.3.0-m21-rc1` accesibles).
- **Manifiesto firmado de candidato** (`ce9c23b`, test `cdf58d7`,
  `scripts/candidate-manifest.py` + `.github/workflows/candidate.yml`):
  referencia los 10 snapshots deterministas (main + 9 fuentes opt-in
  `sync=true`) en ambas arquitecturas y copias inmutables con firmas
  originales en `catalog-snapshots` (162 assets `source-*`); pin
  `pin-termux-nix-v0.3.0-m21-rc2.json` y manifiesto `candidate-*.json`
  firmados con la clave de metadatos. Verificado fail-closed; 699 assets en
  `catalog-snapshots`.
- **Release `v0.3.0-m21-rc2`** (prerelease, `--latest=false`, tag
  `d1d9f82`): bootstraps x86_64 (`50891951154`, sha256 `f7abe9f5…4aa0e9`)
  y aarch64 (`50891956412`, sha256 `d39274cf…6c12`) success con manifiestos
  `.json`/`.json.sig` verificados. `releases/latest` sigue `v0.2.2-m20`.
- **`flake-eval` atado al snapshot firmado** (`d1d9f82`): `.github/workflows/
  flake-eval.yml` verifica `snapshot.json` y flake inmutable de
  `catalog-snapshots`, y genera con `--reuse-flake-tar` (mismo criterio que
  `publish`) en vez de reconstruir contra el índice APT vivo; evita deriva
  upstream (p. ej. bash omitido por 710 diferencias) y mantiene cobertura.
  Runs `50891961587` (x86_64) y `50891967206` (aarch64): **success,
  `FAILS=0`**.
- **Migración M20→M21 en AVD** (`50889179525`): **success, `FAILS=0`**
  (M20 real → upgrade → x11/root/glibc, coexistencia Bionic/glibc,
  rollback; artefacto `android-emulator-50889179525-m21migration`).
- **`repofull` con bootstrap RC2** (`50894757471`, `release_tag=
  v0.3.0-m21-rc2`): **success, `FAILS=0`** en x11, root, glibc,
  tur-on-device y tur-hacking; artefacto
  `android-emulator-50894757471-repofull`.
- **Evidencia**: `docs/evidence/m21-rc2-2026-12-21.json`.
- **B6 sigue bloqueante**: `tx status` → `no hay dispositivo adb online`;
  `adb devices` vacío. **M21 NO se promociona a estable**: `pins/` intacto
  (solo m18/m19/m20); no se añade pin de M21 a `pins/` hasta la validación
  física aarch64. Próximo paso: con teléfono disponible, ejecutar matriz TX
  de RC2 (reanudable/agrupada) y solo entonces promover `v0.3.0-m21`.

### M21 (sesión 28, corte 2026-12-22): matriz equivalente verde y promoción `v0.3.0-m21`

- **Matriz enfocada**: `m21-proot-matrix.yml` run **`50933022941` success**
  sobre `2ae154e` (producto `d1d9f82`, `proot-termux` pin
  `0317fa618432d7350f2f2d7a4bc941144cde5643`). Legs: NDK shims; AVD
  x86_64 API33 4 KiB `repofull` RC2 (5 fuentes `RESULTADO: FAILS=0`);
  Termux Runtime Fast + SELinux simulado x86_64 (`39 passed, 0 failed,
  0 skipped`, shim sin SKIP, `ns-fast` 23 PASS + hardlink UNSUPPORTED,
  `ns-fast-selinux-sim` 24 PASS hardlink `VERIFIED_SIMULATION`, política
  AOSP evaluada, corpus sin FAIL); MicroVM aarch64 + Nix RC2 (SELinux
  enforcing desde boot `enforce_boot=1`, exec 20/20, Nix `PASS=26 FAIL=0`,
  corpus microVM 11 PASS + hardlink `VERIFIED_KERNEL` + 0 FAIL).
- **Promoción**: release `v0.3.0-m21` sobre `d1d9f82`, estable,
  `releases/latest=v0.3.0-m21`, 11 assets copiados byte a byte de
  `v0.3.0-m21-rc2` y verificados (hashes, tamaños, firmas, digests) por
  `promote-release.yml` run `50935542442`. El release vacío se creó con la
  CLI local porque el `GITHUB_TOKEN` de Actions devolvió 403 al crear
  releases; el workflow sí pudo subir/verificar assets.
- **Pin definitivo**: `pins/termux-nix-v0.3.0-m21.json` desde agregador
  firmado `e7b06647…`; snapshots main x86_64 `018415f7…`, aarch64
  `9480d9d5…`. `site/data.json` regenerado (`v0.3.0-m21`,
  `previous_release=v0.2.2-m20`). Tests `test_site`/`test_remote_flake`/
  `test_retention_audit`: 48 OK.
- **Fallo corregido en el camino**: `corpus.py` del microVM marcaba `none`
  porque `usr/bin/bash` y `usr/bin/nix` del bootstrap son symlinks
  absolutos válidos en guest pero colgantes en host; el workflow construye
  una copia hardlink del entorno con esos enlaces relativos al rootfs,
  ejecuta el corpus antes de las suites que lo mutan y aísla el layout sin
  binario PRoot hermano para no autodetectar el backend híbrido. También se
  añadió `--env termux-nix` al corpus microVM para que los casos Nix se
  ejecuten de verdad.
- **Evidencia**: `docs/evidence/m21-final-2026-12-21.json` y `.md`;
  notas de release `docs/releases/v0.3.0-m21.md`.
- **Pages y release verificados**: Pages `50936173168` y lint
  `50936173057` success sobre `07f7ee1`; `data.json` desplegado sirve
  `v0.3.0-m21`/`previous_release=v0.2.2-m20`, agregador `e7b06647…` y
  snapshots `018415f7…`/`9480d9d5…`; `m21-verify-pages.py` sobre
  `termux-main` y `termux-tur` (ambas arches) con 20 NARs y 0 fallos; sonda
  directa narinfo `200` y NAR `206` (`bytes 0-31/987240`);
  `releases/latest=v0.3.0-m21`, assets idénticos a RC2 y releases antiguas
  accesibles.
- **Límite B6**: teléfono físico SM-G781U sigue desconectado (`tx: no hay
  dispositivo adb online`); M21 validado funcionalmente en matriz
  equivalente, no en teléfono. Diferencias documentadas: kernel Samsung y
  vendor/plat sepolicy reales vs Linux 6.6 + política AOSP del microVM,
  seccomp del fabricante, Fast/sim con SELinux simulado en userspace, AVD
  x86_64 4 KiB. Próximo paso: matriz TX reanudable/agrupada en teléfono
  cuando esté online.

### M21 (sesión 29, corte 2026-12-22): huella de política completa y subida reanudable

- **Implementado** (`scripts/repo-sync.py`, `.github/workflows/repo-pilot.yml`,
  `tests/test_repo_sync.py`): `policy_fingerprint` incorpora
  `system_virtual_dependencies` y `verification`/`usable_on_device`/`trust`
  de las fuentes del cierre; `checkpoint-state` se publica al final (después
  del catálogo) para que una interrupción de subida nunca deje
  `sync_complete` con catálogo viejo.
- **Probado en local**: 92 tests focalizados OK (20 de `test_repo_sync`).
- **Validado en CI** (`docs/evidence/m21-resume-2026-12-22.json`):
  - `50943381090`: deriva real de TUR (`snapshot f408bcea…`), 1043
    paths reutilizados, 20 paquetes / 36 NAR nuevos, 777/777 paths
    verificados en Pages, `pending_active=104`, `sync_complete=false`.
  - `50946685000`: reanudación independiente, 1079 paths reutilizados
    (0 descartados), 20 paquetes / 25 NAR nuevos, 802/802 paths
    verificados, `pending_active=84`.
- **Pendiente**: drenar los 84 paquetes activos de TUR x86_64 con lotes
  acotados (`repo-sync` ya los selecciona por `pendientes activos=84`);
  B6 sigue bloqueado por teléfono desconectado.

### M21 (sesión 30, corte 2026-12-22): TUR x86_64 completo, transición sin pérdida y sync continuo

- **Implementado** (`fad594b`, `cd559e5`):
  - `scripts/repo-pilot.py`: `catalog-transition` conserva catálogo y flake
    firmados previos si el catálogo nuevo de un lote parcial omite nombres
    del cierre ya publicados (verifica firmas previas y respaldo en
    inventario); los fallos permanentes del snapshot nuevo no bloquean.
  - `.github/workflows/repo-pilot.yml`: publica catálogo/flake previos en
    `preserve`; el checkpoint y el inventario siguen avanzando.
  - `.github/workflows/repo-sync.yml`: `schedule` construye/publica por
    defecto (1 entrada, 20 paquetes, 1500 s, bytes sin límite) y `chain`
    encadena `workflow_dispatch` con `auto_continue=true`/`chain_depth`
    (tope 12), esperando `rate_limit` y respetando backoff/política de
    fallos; se detiene con `changed_count=0` (`sync_complete=true`).
- **Pruebas locales**: `test_repo_pilot` + `test_repo_sync` = 48 OK; YAML y
  `py_compile` OK.
- **Validado en CI** (`docs/evidence/m21-tur-drain-2026-12-22.json`):
  - Cadena automática de 5 lotes (`50953980196`, `50957203502`,
    `50958663943`, `50959743641`, `50960820361`): todos success,
    publish→Pages→verify; filas de catálogo monótonas 560→579→599→619→
    636→641 (`missing_from_new=[]`), NARs verificados hasta 905.
  - `50959743641` tuvo 3 HTTP 404 transitorios (`stern`, `turbowarp`,
    `wine-devel`, marcados `permanent:http-404`); reintento explícito
    `50963422680` con `retry_permanent=true` los construyó: filas 641→644,
    inventario 908, Pages verificó **908/908**, estado firmado
    `done_closure=644`, `pending_active=0`, `failed_permanent=0`,
    `sync_complete=true`; `detect-next`=0 y `chain` skipped.
  - Detección fresca `50964995825` (`cd559e5`): `detect` success,
    `sync`/`detect-next`/`chain` skipped, `selected=[]`; firmas locales de
    state/catálogo/inventario OK; narinfo `200` y NAR `206` en Pages para
    los 3 paquetes nuevos.
- **Estable**: `v0.3.0-m21` y `pins/` intactos; B6 sigue desconectado.
- **Siguiente**: vigilar el próximo `schedule` de `repo-sync` (debe
  continuar solo con `auto_continue` y respetar backoff); B6 cuando esté
  online.

### M22 (sesión 31, corte 2026-12-22): M22.0 auditoría, diario y M22.1 política de fallos

- **Diario**: `docs/M22-ROADMAP.md` con checkpoint 0 (base `c6f2935`),
  inventario, matriz de gates y decisión de lote S2.
- **Implementado M22.1** (`scripts/failure-policy.py`,
  `scripts/catalog-checkpoint.py`, `scripts/repo-sync.py`,
  `scripts/repo-pilot.py`): 404/410 reverificables con TTL/backoff
  (`REVERIFY_BASE_SECONDS=900`, `REVERIFY_MAX_SECONDS=21600`,
  `REVERIFY_CONFIRMATIONS=3` confirmaciones independientes), sufijo
  `-confirmed` para falta confirmada; `catalog-checkpoint --retry-failed`
  reintenta reverificables vencidos; estado publicado añade
  `failed_reverify`/`reverify_due`/`next_verify_at` y `sync_complete` exige
  también `reverify=0`; `repo-pilot::load_permanent_failed` solo bloquea con
  falta confirmada o permanente duro (404 sin confirmar → `preserve`);
  `catalog_transition.changed` para no-op real.
- **Pruebas locales**: `tests.test_failure_policy`,
  `tests.test_catalog_checkpoint`, `tests.test_repo_sync`,
  `tests.test_repo_pilot`, `tests.test_isolate_prefetch_failures` = 84 OK;
  `py_compile` OK.
- **Siguiente**: commit M22.1; ampliar `s2/packages.json` con el lote
  autónomo multi-familia y validar en CI (`s2-package.yml` x86_64+aarch64);
  P1 por artefacto en AVD/MicroVM. B6 sigue desconectado.

### M22 P0.1 (sesión 31): mantenimiento Python/dpkg nativo

- **Implementado**: `scripts/termux-nix-maint-compat.py` (py3compile/py3clean
  en prefijo sin tocar store; fachada dpkg/dpkg-query solo lectura sin DB
  ficticia), shims y detección de fallos enmascarados en
  `scripts/termux-nix-activate` con `maintenance.log.tsv`,
  `maintenance-pending.tsv`, migración M21 y reintento idempotente;
  `scripts/termux-nix` ignora la fachada en `manager()` y la restaura al
  volver a APT; `scripts/audit-maintenance.py`; empaquetado en bootstrap.
- **Pruebas**: 160 tests OK (`test_audit_maintenance`, `test_activation`,
  `test_bootstrap_switch`, `test_native_ux`); `py_compile` y `bash -n` OK.
- **Pendiente**: P0.4 (gate fresco CI) y release
  `v0.3.1-m21`; después retomar P1/M22.3–M22.7.

### M22 P0.2/P0.3 (sesión 31): cierre S1/S2 y bootstrap recuperable

- **P0.2 (commit `a00fc50`)**: `scripts/termux-nix-closure.py` resuelve
  dependencias/Conflicts/Breaks/versión/ABI/procedencia/colisiones de
  `$PREFIX` filtrando S2; `termux-nix`, hook de perfil y motor de activación
  comparten el verificador y revierten perfil/generación ante rechazo; S2
  no se materializa en `$PREFIX` ni se añade al cierre S1. 145 tests OK.
- **P0.3 (commit `0f6bdf8`)**: `scripts/termux-nix-bootstrap` con staging
  `mktemp`, límites de espacio, rechazo de tipos especiales y saneo de
  setuid/setgid, journal/rescue privados, swap `mv` con recuperación,
  reversión coherente y `cleanup --dest DIR --yes` protegido (activo, HOME,
  respaldo APT/old_prefix). 62 tests OK.
- **CI**: `lint` corregido al alinear fixtures con modo `s2m22` (`16ef8ba`).
- **Siguiente**: P0.4 gate fresco (AVD x86_64 + MicroVM aarch64) sobre
  bootstrap firmado real, release correctiva `v0.3.1-m21`, y continuar
  P1 S2/M22.2–M22.7.

### Traspaso a agente sucesor (cierre 2026-12-22)

- **Estado**: `main` limpio y sincronizado en `9f63474` (`= origin/main`);
  sin cambios pendientes de commit ni transacciones abiertas. Sin CI en curso
  ni en cola. `lint` `50983430733` success sobre `9f63474`; `flake-eval`
  `50981301551` y `s2-package` `50981301583` success sobre `f2fd43c`.
- **Hecho en esta sesión**: solo auditoría de infraestructura para P0.4 y
  cierre documental; **no** se implementó P0.4, **no** se publicó
  `v0.3.1-m21` y no se tocaron releases/pins/snapshots/cachés.
- **Traspaso completo**: `docs/M22-AGENT-HANDOFF.md` (estado Git/worktrees,
  objetivos abiertos, decisiones, diseño P0.4, hallazgos, bloqueos, próximos
  pasos y comandos).
- **Trabajo experimental/con ramas**: worktrees preexistentes conservados
  intactos (varios con cambios sin commit; ver inventario en el traspaso).
- **Siguiente**: P0.4 (`ci/android-fresh-p0.sh`, modo `freshp0`, workflow
  `p0-fresh-gate.yml`, tests estáticos) → bootstrap firmado `v0.3.1-m21` con
  autorización del usuario → gate fresco → retomar M22.2 P1 y M22.3–M22.7.
  Nuevas incidencias del teléfono físico llegarán en documento maestro
  complementario; no resolverlas desde este traspaso.

### M22 (sesión 32, corte 2026-12-24): regresiones Neovim/OpenSSL, activación incremental y P2

- **Estado Git**: rama `main`; commits de código `e543afc` (repair vim/neovim + app openssl + builder de flake candidato), `6440f52` (compat gate + scripts de dispositivo + lint), `dba1153` (alias `pkg ins` + protección `$PREFIX/etc/nix` + tests P2), `9a6b8eb` (delta incremental de activación). Este bloque documental es el commit siguiente; `origin/main` actualizado al hacer push. Árbol limpio; sin worktrees nuevos ni procesos de fondo. `v0.4.0-m22` y `pins/` intactos; candidato NO promovido a estable.
- **Implementado P0 Neovim/Vim** (`e543afc`):
  - `scripts/gen-flake.py`: `REPAIR_REQUIREMENTS` por paquete y wrapper genérico (`mkRepairWrapper`/`repairScript`) que copia el output base, ejecuta `nix/termuxpkgs/repair-runtime.sh` y reemplaza `bin/<main>` por wrapper autocontenido (cierre de librerías, `LD_PRELOAD` de LuaJIT, `VIMRUNTIME`, `LUA_PATH`/`LUA_CPATH`, parsers Tree-sitter del cierre, `extraDeps: libc++`, poda opcional). Neovim conserva Lua 5.1/LPeg y parsers sin rebuild; Vim sigue funcionando.
  - `repair-runtime.sh`: normaliza symlinks a `$PREFIX`, elimina colgantes, expone parsers/Lua del cierre; garantiza `$out/lib` y dirs Lua aunque el output base no los traiga.
- **Implementado P0 OpenSSL** (`e543afc`): `MAIN_PROGRAMS`/`MAIN_PROGRAM_PATHS` mapean `openssl-tool` (no `openssl`); `APP_OVERRIDES = {"openssl": {"package": "openssl-tool", "path": "bin/openssl"}}` emitido en `catalog.json.appOverrides`; la app flake resuelve override fail-closed y el paquete biblioteca `openssl` no declara `mainProgram`.
- **Implementado builder candidato** (`e543afc`): `scripts/build-candidate-flake.py --base-flake DIR --out DIR [--repo-root DIR]` copia flake base y regenera `flake.nix`, metadata `catalog.json` y `termuxpkgs/` sin descargar catálogo ni reconstruir paquetes. Probado con `tests/test_build_candidate_flake.py`.
- **Implementado P1 activación** (`9a6b8eb`):
  - Enlaces nuevos apuntan al fichero real del store cuando la generación solo lo expone por symlink; delta compara equivalencia por fichero real en FS y journal; conserva enlaces modificados externamente; repara desvíos interrumpidos; `unlink` también compara por real; `apply_delta` omite cabecera y compactación si no añade registros; `early_noop` y fallback bash aceptan equivalencia canónica/legacy.
  - Benchmark sintético 15k (test `tests/test_activation_perf.py`, motor HEAD viejo vs nuevo): delta add `5.74s`/15k links cambiados/15k relinks/journal compactado → `1.81s`/0 links existentes tocados/+2 líneas (cabecera+symlink); no-op canónico `4.05s` sin atajo → `0.57s` sin tocar FS/journal. Primer delta tras instalación vieja aún paga una vez `maint_migrate_legacy` (~32s en fixture 15k) — limitación conocida, fuera de alcance.
- **Implementado P2** (`dba1153`):
  - `pkg ins` alias de `install` (help + enrutado); `--protect "$PREFIX/etc/nix"` en las 3 rutas de activación.
  - Clasificación de colisiones protegidas documentada en tests (`bin/pkg`, `bin/py3clean`, `bin/py3compile`, `nix`, `var/procps`, `var/run`, `etc/nix`; `lib/python3.14` real se conserva con `--on-collision keep`).
  - zstd: el warning viene de libarchive de Nix sin filtro libzstd y fallback a `zstd` externo; no hay arreglo ligero sin reconstruir Nix — aceptado/documentado.
  - LLVM: `termux-llvm`/`termux-libllvm` base contienen alias upstream (`llvm-dlltool→llvm-ar`, `llvm-windres→llvm-rc`, `dlltool→llvm-ar`, `dwp→llvm-dwp`, `readtapi→llvm-readtapi`, `windres→llvm-rc`); `$PREFIX/bin` final sin colgantes. Warnings atribuidos a generación temporal/buildenv; no se implementó poda ni rebuild de LLVM.
- **Gate ligero** (`6440f52`): `scripts/compat-gate.py` valida catálogo/apps, metadata y wrappers de editores, `mainProgramPath` sobre store local, protección de rutas y activación/rollback en fixture temporal; `tests/test_compat_gate.py` cubre fixture OK y fallos inyectados. `scripts/device-candidate-install.sh` instala/restaura candidato con respaldo; `scripts/device-validate-candidate.fish` valida en dispositivo y restaura el estado estable (re-sincroniza scripts candidatos antes de cada `pkg` porque `sync_own_tools` los revierte). `.github/workflows/lint.yml` añade `bash -n` de repair-runtime y device-candidate-install.
- **Pruebas locales ejecutadas**:
  - `python3 -m unittest tests.test_gen_flake tests.test_native_ux tests.test_repair_package tests.test_pkg_frontend tests.test_p2_compat tests.test_compat_gate tests.test_build_candidate_flake -q` → **84 OK** (14.06s).
  - `python3 -m unittest tests.test_activation tests.test_activation_perf -q` → **115 OK** (217.53s; log `/tmp/opencode/activation-tests.log`, warnings ResourceWarning preexistentes en tests de señales).
  - `python3 -m py_compile` de scripts nuevos/modificados, `bash -n` de `termux-nix`, `termux-nix-activate`, `device-candidate-install.sh`, `repair-runtime.sh`, `fish -n scripts/device-validate-candidate.fish` y `git diff --check`: OK.
- **Validación física ya realizada (Samsung SM-G781U `ANON-DEVICE-01`, Android 13, arm64-v8a, Termux oficial)** sobre flake candidato `$HOME/tn-candidate-flake` (generado desde `$HOME/tn-cand-src`; `termuxpkgsSha256=7e95a00a…`):
  - `nix eval`: neovim `mainProgramPath=bin/nvim`; app `openssl` → `.../g5nh0srfm1np7dyj5dqxjjp6p6zlc8h4-termux-openssl-tool-1_4.1.1-aarch64/bin/openssl`; neovim repair `p8hgb75ymyzjc5hz1jl6ifnlzplcybzw-termux-neovim-0.13.0-1-aarch64-termux-repair` (base `q83vmzl…`), vim repair `w3znbc5vqk53b5gv8gvpz3g075x51hdf-termux-vim-9.2.1550-aarch64-termux-repair`.
  - `nix run path:$HOME/tn-candidate-flake#neovim -- --version` (y `nix shell ...#neovim --command nvim --version`) → `NVIM v0.13.0`, `LuaJIT 2.1.1795877850`; también con entorno limpio `env -i`.
  - Lua/headless: `Lua 5.1`, `lpeg true table`, tree-sitter c/lua cargan; parse real C root `translation_unit`, Lua root `chunk`.
  - Vim: `--version` OK; edición headless y escritura `vim-ok` OK.
  - `nix run path:$HOME/tn-candidate-flake#openssl -- version` → `OpenSSL 4.1.1 1 Dec 2026`; SHA-256 de `abc` → `ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`.
  - Logs completos de esa sesión quedaron en el dispositivo/sesión anterior, no copiados al repo. Después se añadieron el `mkdir -p $out/lib` de repair-runtime y los cambios de activación; no se revalidaron en dispositivo.
- **Bloqueo temporal**: teléfono desconectado al cierre (`adb devices -l` vacío). No hay validación física aún del candidato de activación ni del gate en dispositivo.
- **Próximos pasos exactos**:
  1. Cuando el teléfono esté online: empaquetar repo (`scripts`, `nix/termuxpkgs`), `adb push` a `/sdcard/Download/…`, extraer en `$HOME/tn-cand-src`, ejecutar `scripts/device-candidate-install.sh $HOME/tn-cand-src` y `fish $HOME/device-validate-candidate.fish`; revisar `~/termux-nix-validation-*/perf.tsv`, `journal-stats.log`, `journal-delta.log` y confirmar restauración (`PASS candidate_restored`, perfil igual).
  2. En dispositivo ejecutar `python3 scripts/compat-gate.py --catalog $PREFIX/nix/etc/termux-flake/catalog.json --store $PREFIX/nix/store --prefix $PREFIX` (usando scripts del repo candidato) y guardar salida.
  3. Verificar `pkg ins` live (el script ya lo comprueba), tiempos de remove/rollback/no-op en perfil principal vs independiente y tamaño/registros del journal; no promover candidato ni tocar `v0.4.0-m22`.
  4. Opcional si se necesita más rendimiento: reducir el escaneo único de `maint_migrate_legacy` (32s en 15k) sin romper rollback; suprimir warning zstd requeriría rebuild de Nix; LLVM sin cambios pendientes decididos.

### M22 (sesión 32 continuación, 2026-12-25): validación física real y fix de re-activación

- **Estado Git**: `origin/main` al día tras este bloque documental; commits nuevos `187aa33` (filtro `builtins.pathExists` en `libDirsFor`), `8efb664` (equivalencia real en `stale_store_links_exist` + test), `09e6c87` (smoke `pkg ins` sin argumentos en script de dispositivo). Árbol limpio; `v0.4.0-m22` y `pins/` intactos; candidato NO promovido a estable.
- **Gate en dispositivo**: `scripts/compat-gate.py` sobre el candidato con outputs repair nuevos (`zgfiw9am…-neovim-repair`, `wyzm9kv8…-vim-repair`) → `compat-gate: OK (5 checks)` (`catalog_apps`, `editors_metadata`, `editors_wrappers`, `pkg_protection`, `activation`). La sesión previa había detectado que el output neovim viejo no tenía `$out/lib` y el cierre incluía `tree-sitter-parsers` sin `lib/`; corregido en `187aa33` y `repair-runtime.sh`.
- **Validación física final** (SM-G781U `ANON-DEVICE-01`, Android 13, arm64-v8a, Termux oficial, flake candidato `$HOME/termux-nix-candidate-flake`, backup `termux-nix-candidate-backup-20261225T062441Z`; logs `$HOME/termux-nix-validation-20261225T062449Z`):
  - `RESULT: OK`: `nvim_run_version`, `nvim_shell_version`, `nvim_functional` (Lua 5.1+LPeg+tree-sitter C/Lua), `nvim_develop`, `vim_start`, `vim_edit`, `openssl_version` 4.1.1, `openssl_sha256` abc correcto, `pkg_ins_alias` (sin args, rc=1 esperado, no toca perfil), `indep_*` (add/list/remove/rollback), `existing_c_project`, `profile_restored`, `candidate_restored`.
  - Perfil principal: `main_remove_hello` **66.446 s rc=0** (antes con doble activación: 147.760 s), `main_rollback_hello` **33.717 s rc=0** (antes 86.851 s), `main_noop` **5.118 s rc=0** (estable previo: 30–45 s en logs de validación).
  - Journal: 15.770 líneas antes → 15.785 (+15) tras remove → 15.800 (+15) tras rollback → 15.800 (0) tras noop; 5.135.441 bytes finales. Cada `pkg remove`/`rollback` registra una sola activación, sin `re-activando` ni compactación 30k→15k.
  - Medición aislada con hook Nix y motor candidato (sin `sync_own_tools`): `nix profile remove` 97.632 s, `nix profile rollback` 30.254 s, motor remove 37.931 s (plan 13.927, delta_scan 13.963, unlink 1.853, link 17.669, compact 1.659), motor rollback 29.220 s, no-op 4.982 s.
  - Restauración verificada: `activation.current == readlink -f $PREFIX/nix/var/nix/profiles/default` = `4f8235pvz8x5zvjvbxxy6iwsx82lm31n-profile`; 157 elementos con `hello`; `$PREFIX/nix/bin/termux-nix-activate` hash `a4caf51a…` (estable restaurado); sin procesos colgantes.
- **Causa raíz y fix `8efb664`**: `stale_store_links_exist` comparaba destinos como texto, así que enlaces legacy equivalentes (ruta de generación anterior que resuelve al mismo fichero real del store) disparaban una segunda activación con el motor antiguo restaurado por `sync_own_tools` en el staging candidato. Ahora usa un escaneo Python con comparación `realpath` y fallback Bash; `tests/test_pkg_frontend.py` cubre equivalente legacy (`CLEAN`) y obsoleto real (`STALE`).
- **Pruebas locales**: `python3 -m unittest tests.test_native_ux tests.test_pkg_frontend tests.test_p2_compat tests.test_compat_gate -q` → **49 OK** (18.54 s), incluyendo el nuevo test de `stale_store_links_exist`; `bash -n scripts/termux-nix`, `fish -n scripts/device-validate-candidate.fish`, `git diff --check` OK. La suite completa de activación (`115 OK`) y la de repair/gate/build (`84 OK`) se ejecutaron antes de `8efb664`; el motor `termux-nix-activate` no cambió en `8efb664`.
- **Limitaciones honestas**: `device-candidate-install.sh` no reconstruye el payload `termux-nix` del store, por lo que `sync_own_tools` revierte scripts candidatos tras cada cambio de perfil; `device-validate-candidate.fish` re-sincroniza antes de cada `pkg`. Un release real del candidato debe incluir los scripts nuevos en el payload. En dispositivo el escaneo de ~15k ficheros del motor sigue costando ~14 s por fase (plan/delta_scan) y ~18 s de link; no-op ~5 s. Warning zstd y aliases LLVM base siguen aceptados sin rebuild/prune. Siguiente: revisar si se quiere optimizar más el escaneo o promover con autorización; no tocar estable sin pedirla.

### Workstream F2 — gobernanza de release (sesión 64, 2026-12-30)

- **Estado**: rama `fix/audit-snapshot-candidate-integrity` (PR #11 abierto, sin fusionar), implementación `0d414b7` + bloque documental; F1 `7c35f1c`/`bfde358` y candidatos privados F1 reutilizados sin rebuild. `main` y `v0.4.2-m22` intactos; nada publicado.
- **Hecho**: `scripts/release-policy.py` (inventario, estados, evaluate, source-binding, publication-decision, lookup/immutabilidad/draft, s2-v2-promotion), `scripts/gh-release-state.py`, `ci/android-neovim-functional-gate.sh`, workflows endurecidos (promote draft-first, pages sin push, defaults publish=false, sin release defaults obsoletos, evidencia de entorno real), firmas de producción obligatorias y schema 2 de manifiesto con compatibilidad schema 1; `tests/test_release_policy.py` cubre CI-001..CI-012.
- **Validación**: 83 tests focalizados OK; lint push `52824062991` success; dispatches no publicantes `52825255240` (publish=false, jobs de publicación skipped), `52825250015` (pages skipped), `52825260738` (promote skipped); evidencia en `docs/evidence/workstream-f2-2026-12-30.md`.
- **Límites**: NPS-006 STAGED; hueco 16 KiB abierto; sin validación física nueva; no fusionar/publicar sin autorización explícita del propietario y evidencia de cualificación firmada completa.
