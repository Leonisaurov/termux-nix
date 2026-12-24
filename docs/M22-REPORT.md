# Termux Nix M22 — Informe final de gates, evidencia y límites

> **Nota de actualización:** este documento conserva la matriz y los
> hallazgos del candidato histórico **`v0.4.0-m22-rc2`**. El candidato actual
> es **`v0.4.0-m22-rc3`** (pre-release; `releases/latest` sigue
> `v0.3.0-m21`), con la política de descargas configurable, el fix
> `NixOS/nix#2176` integrado y snapshots en `catalog-snapshots-2`; su informe
> y evidencia vigentes están en **`docs/M22-RC3-REPORT.md`**.

Corte: 2026-12-23 (UTC). Base estable preservada: **`v0.3.0-m21`**
(`releases/latest`, pin `pins/termux-nix-v0.3.0-m21.json`). Candidato M22
final: **`v0.4.0-m22-rc2`** (pre-release, `--latest=false`), construido desde
el commit `c9fab97` con las optimizaciones de bootstrap/harness; el candidato
previo `v0.4.0-m22-rc1` (`fad5920`) se conserva inmutable como histórico con
sus fallos MicroVM documentados en `-FAIL.*` (P0 MicroVM no cupo en el máximo
de 6 h de CI con el bootstrap lento; AVD y P1 sí pasaron). No se ha promovido
ningún candidato a `latest` ni se han reescrito tags, snapshots, pins o NAR
históricos.

> Regla de lectura: este informe no convierte SKIP ni bloques P2 en PASS.
> Cada fila distingue CI host, AVD x86_64 4 KiB, MicroVM aarch64 4 KiB
> (SELinux enforcing + seccomp), Termux Runtime/Fast, teléfono físico y
> 16 KiB. Limitación conocida de rc2: Nix 2.36 upstream `NixOS/nix#2176`
> (SIGKILL tras EOF prematuro de coreutils en builders `bash -c`) afecta a
> derivaciones triviales de toolchain; el fix de producto queda como parche
> para rc3 y los gates rc2 usan un reintento acotado y registrado (§7.4).

## 1. Candidato y artefactos publicados

- Release **`v0.4.0-m22-rc2`** (pre-release; `isLatest=false`; `latest`
  sigue `v0.3.0-m21`), creada por `bootstrap.yml` desde el commit
  `c9fab97` (bootstraps `51309020712` x86_64 y `51309025825` aarch64,
  ambos success):
  - `bootstrap-x86_64.tar.gz`: sha256 `9df00a22edf5b004412b99327b3a04d5850854d9d446686c7c09d92e54bc4202` (114457718 B).
  - `bootstrap-aarch64.tar.gz`: sha256 `6ead1ff8fb851213e8c4a846703db1d48dcb2690cb59a8e718733fe54ca8f8c3` (112480129 B).
  - manifiestos `.json` y `.json.sig` verificados localmente con
    `keys/catalog-metadata.pub.pem` (ambas firmas verificadas OK;
    evidencia `docs/evidence/m22/final/rc2-bootstrap/`).
  - `termux-nix-bootstrap` incluido en la release coincide con
    `scripts/termux-nix-bootstrap` (`f692db9d…09aa`); `cache-public.key` y
    `catalog-metadata.pub.pem` presentes.
- Candidato anterior **`v0.4.0-m22-rc1`** (`fad5920`): bootstraps x86_64
  `979b837c…41701` (114512058 B), aarch64 `78303a3d…99edc` (112478695 B),
  manifiesto/pin `51213877587`; se conserva para trazabilidad histórica.
  La matriz de gates final de §2/§4/§5/§9 corresponde a rc2; rc1 tiene P1 y
  AVD x86_64 verdes, pero P0/declarativo MicroVM agotaron presupuesto TCG y
  no se presentan como PASS.
- Snapshots inmutables de Pages tras publicar la caché propia del candidato:
  - x86_64 snapshot `a855aa8542896773e57b387404cac75ddc0e636c9c28522e88c5b482518e51f3`, flake
    `flake-x86_64-a855aa8542896773e57b387404cac75ddc0e636c9c28522e88c5b482518e51f3.tar.gz`;
  - aarch64 snapshot `8f68ad80e0061e98f6c8c8c3dee18b54cb768cd84f9ec0b6eeb87e1825b052e2`, flake
    `flake-aarch64-8f68ad80e0061e98f6c8c8c3dee18b54cb768cd84f9ec0b6eeb87e1825b052e2.tar.gz`;
  - agregador `termux-multiarch-95c626f9707f81482b1ad676e6f3fabf704aeb21129624626c9f5b1f421984b0.tar.gz`, narHash
    `sha256-FGtgVcA4r8WVARtV0T5Tn2mND/+WEEp1hoffslXcEcw=`.
- Manifiesto firmado `candidate-v0.4.0-m22-rc2.json` y pin
  `pin-termux-nix-v0.4.0-m22-rc2.json` verificados localmente con
  `scripts/candidate-manifest.py verify` y `openssl` (workflow `candidate.yml`
  run `51310187220`, success; evidencia en `docs/evidence/m22/final/`).
  Como `catalog-snapshots` alcanzó el tope de 1000 assets de GitHub
  Releases (B13/B14), las copias inmutables idénticas del snapshot
  `95c626f` se reutilizaron byte a byte en `catalog-snapshots` y los 4
  metadatos del candidato se publicaron en el Release `v0.4.0-m22-rc2`.
- Evidencia versionada en `docs/evidence/m22/`; las publicaciones previas
  `v0.3.1-m21`, `v0.3.1-m21-rc2`, `v0.4.0-m22-pre1/pre2/pre3` y
  `v0.4.0-m22-rc1` se conservan como históricas. Los bytes finales del
  candidato son `v0.4.0-m22-rc2`.

## 2. P0 — Hotfix M21 / E1–E7 (P0.A–P0.E)

Implementado y revisado adversarialmente antes de los gates
(`docs/M22-P0-REPORT.md`, ADR-0010/0011/0012):

- **P0.A (E2/E5)** planificador S1 común `scripts/termux-nix-closure.py plan`
  (equivalencia por payload, proveedores, versión/canal/ABI, colisiones,
  orden removes→adds) integrado en hook de perfil y `pkg` moderno/legado.
- **P0.B (E3/E4)** registro de flakes y `nix.conf` unificados/reconstruidos
  atómicamente; stage firmado transaccional catálogo↔flake↔lock de fuentes
  en `pkg update`, con rollback/journal.
- **P0.C (E1/E6)** adaptador de mantenimiento nativo Python/dpkg
  (`termux-nix-maint-compat.py`, errores uniformes, bytecode en `$PREFIX`,
  sin DB dpkg ficticia, shims restaurados en rollback/deactivate); receta v3
  opt-in normaliza symlinks internos/externos para artefactos nuevos sin
  mutar NAR históricos.
- **P0.D (E7)** `ci/android-fresh-p0.sh` + `p0-fresh-gate.yml` (AVD
  x86_64 y MicroVM aarch64): instalación fresca firmada, HOME aislado,
  sentinelas, primera operación `pkg install hello`, mantenimiento Python,
  `pkg update/upgrade`, `nix profile upgrade --all`, E1–E7, fuentes,
  glibc-runner/binutils con `grun`/`ld.bfd`/`gencat`, controles negativos con
  motor real, rollback APT/cleanup/reinstalación fresca.
- **P0.E** auditoría `docs/M22-P0E-IDENTITY.md`; causa de E5 documentada sin
  rediseño de identidad.
- **Bootstrap swap** portable (`mv` helper fuera de ambos prefijos con
  `LD_LIBRARY_PATH` solo si el helper enlaza libs del prefijo; recuperación
  por señal corregida y probada en todos los estados; cleanup con fallback
  sin `rm`). En el banco MicroVM se materializa `/system` real fuera del
  prefijo (TR-007) y se llevan los shims del runtime al prefijo nuevo solo
  en el harness; en Android real `/system` es independiente y no hay shims.

### Gates P0 sobre `v0.4.0-m22-rc2`

| Gate | Entorno | Resultado | Evidencia |
|---|---|---|---|
| P0 fresco firmado | AVD x86_64 4 KiB | PASS (SUCCESS; `RESULTADO: FAILS=0`, 95 PASS, 0 SKIP) | run `51310237420` job AVD; `docs/evidence/m22/final/p0-fresh-x86_64-51310237420.log` |
| P0 fresco firmado + SELinux enforcing | MicroVM aarch64 4 KiB | FAIL (87 PASS, 7 FAIL, 0 SKIP; `exit_code=7`, sin timeout, SELinux enforcing verificado; ver §7.5) | run `51310237420` job microVM; `docs/evidence/m22/final/p0-microvm-aarch64-51310237420-FAIL.log`, `docs/evidence/m22/final/p0-microvm-aarch64-51310237420-FAIL.json` |
| Migración real M21→candidato (Pages) | AVD x86_64 4 KiB | PASS (SUCCESS; `RESULTADO: FAILS=0`, 31 PASS, 1 SKIP honesto: el baseline M21 no reprodujo E1 en ese AVD; log conservado) | run `51310237420` job migrate; `docs/evidence/m22/final/p0-migrate-x86_64-51310237420.log` |
| Swap portable + `/dev/ptmx` | MicroVM aarch64 4 KiB | PASS (smoke `51156613585`, `51173331474`) | `docs/evidence/m22/smoke/swap-51156613585.{log,json}`, `docs/evidence/m22/smoke/swap-51173331474.{log,json}` |

Histórico rc1 (`51202258208`): AVD P0 fresco/migración pasaron con los
mismos 95 PASS/0 SKIP y 31 PASS/1 SKIP; sus MicroVM P0 están en
`-FAIL.*` por timeouts de harness y no se convierten en PASS. Ver §7.4
(`signal 9` corregido en harness rc2) y §7.5 (P0 MicroVM rc2 FAIL 7 por
timeouts NAR 10 s y `dl_opts`).

Los gates AVD/MicroVM exigen `RESULTADO: FAILS=0`, `PASS>0`, sin SKIP no
justificado y para MicroVM `selinux_enforcing_verified=true` en el JSON de
`run-microvm.py`. Cualquier FAIL deja el job en rojo (fail-closed).

## 3. M22.1 — Estabilidad, transacciones y canal rolling

- Política de fallos reanudable (`scripts/failure-policy.py`): 404/410 son
  revertibles con TTL/backoff y confirmaciones independientes; el catálogo
  previo solo cede ante faltas permanentes confirmadas; `catalog-checkpoint`
  reintenta solo las recuperables vencidas; el estado publicado expone
  `failed_reverify`/`reverify_due`/`sync_complete`.
- Transición/no-op/publicación atómica cubiertos por tests con fixtures
  (`test_failure_policy`, `test_catalog_checkpoint`, `test_repo_sync`,
  `test_repo_pilot`, `test_isolate_prefetch_failures`); el schedule rolling y
  los drenajes reales se validaron operativamente en M21
  (`50963422680`, `50964995825`, TUR 644/647 filas, `sync_complete=true`).
- `pkg update` staged/committed con journal y recuperación; si la firma o
  coherencia falla no se mezclan snapshots. Evidencia del gate P0 de
  migración en §2.

## 4. M22.2 — S2 reproducible y funcional en ambas arquitecturas

- **Receta**: 12 paquetes en `s2/packages.json`, ≥4 familias (búsqueda:
  `ripgrep`; compresión/bibliotecas: `zlib`, `lzma`, `bz2`, `brotli`, `pigz`,
  `zip`; libs de plataforma: `libffi`, `libexpat`, `libandroid-support`;
  texto/utilidades: `dos2unix`, `sl`). Todas `autonomous`, patchelf 0.19.3
  fijado por sha256 de tarball y binario; derivaciones input-addressed
  reconstruidas offline; dos builds independientes sin sustitución.
- **Bindings**: `s2/packages.json` publica `bindings` por arquitectura
  (`x86_64` y `aarch64`) con outPath, narHash, versión, recipeHash,
  transformHash, scripts y tools; `verifiedArches=["x86_64","aarch64"]`.
  Manifiestos publicados `s2-cache`: 12 paths por arquitectura (run de
  verificación `51113679923`, `generated 2026-12-22T16:47:51Z` x86_64 y
  `16:48:34Z` aarch64).
- **P1 x86_64 4 KiB** (AVD): rc2 run `51326886033` job AVD
  `PASS (SUCCESS; RESULTADO: FAILS=0, 113 PASS, 0 SKIP, 0 FAIL)`;
  evidencia `docs/evidence/m22/final/s2-p1-x86_64-51326886033.log`.
  Histórico rc1: `51202263907` (113 PASS), `51315350029` (rc2 113 PASS con
  harness previo); el fallo de parser `51325661911` se conserva como `-FAIL`.
- **P1 aarch64 4 KiB** (MicroVM SELinux enforcing rc2): run `51326886033`
  job MicroVM `PASS (SUCCESS; RESULTADO: FAILS=0, 109 PASS, 0 SKIP, 0 FAIL)`;
  1 reintento `AVISO-NIX2176` en `termuxpkgs-sysroot`; JSON `exit_code=0`,
  `signal=0`, `timed_out=false`, `selinux_enforcing_verified=true`,
  `enforce/enforce_boot=1`, `max_rss_kb=3081272`, `boot_ms=5850.1`; evidencia
  `docs/evidence/m22/final/s2-p1-aarch64-51326886033.log`, `.json`.
  Histórico rc1: `51222877465` (113 PASS/0 SKIP, 2 GiB; `final/s2-p1-aarch64-51222877465.{log,json}`).
  Los 109 PASS de rc2 son los mismos checks S2/P1; la diferencia de 4 con AVD
  son pasos de instalación/descarga del bootstrap propios del harness AVD.
  Verifica para los 12 atributos:
  identidad arch/system/outPath/binding, `nix eval`, `nix build` del
  publicado, ELF de arquitectura correcta, firma de cache
  (`require-sigs`/`--sigs-needed 1`), clasificación real `autonomous`,
  referencias/cierre con origen S1 y sin `.deb`, operaciones reales
  `pigz`/`brotli`/`zip`/`dos2unix`, tests C enlazados a `liblzma`/`libbz2`/
  `libexpat`, perfil alterno, GC con root y prefijo inmutable.
  - P1 pre3 aarch64 `51156341636` (base `v0.4.0-m22-pre3` con bindings aún
    sin marcar) pasó los 12 paquetes/operaciones; el run final rc1 valida
    además `verified-s2`/binding publicado en la flake del snapshot nuevo.
- **Dos versiones**: fixture legacy zlib 1.3.2 reproducible (workflow
  `m22-legacy-zlib.yml` `51065099055`, Release `m22-fixtures`, NARs en cache
  principal); P1 funcional con `s2-zlib` 1.4 y legacy 1.3.2 conviviendo en
  proyectos/perfiles y GC (gate M22.3).
- **Revisión adversarial**: binding multiarch y gen-flake revisados por
  subagentes; se corrigió la propagación silenciosa de `hashInput=""` en
  `gen-flake` (ahora fail-closed solo para entradas que S2 consume y perezoso
  para el resto) con regresión en `tests/test_gen_flake.py`.

## 5. M22.3 — Entornos declarativos y perfiles

- `scripts/termux-nix-env.py` instalado por el bootstrap:
  `termux-nix env plan|apply|diff|rollback|show|run|list`; perfiles nombrados
  aislados en `$NIX_ROOT/var/nix/profiles/declarative/`, generaciones con
  historial/rollback, lock y roots GC.
- Flake agregador `termux-multiarch` expone `lib.termuxpkgsBySystem` por
  arquitectura además de `lib.termuxpkgs`; proyectos externos consumen el
  tarball inmutable y lock con inputs anidados.
- Ejemplos reales en `examples/m22/`: `declarative-a` (S2 `zlib` 1.4),
  `declarative-b` (fixture `zlib` 1.3.2), `external-cjson` (cJSON 1.7.18,
  sha256 corregido y toolchain `termuxpkgs`). Locks actualizados al snapshot
  `95c626f9707f81482b1ad676e6f3fabf704aeb21129624626c9f5b1f421984b0`.
- Gate `ci/android-m22-declarative.sh`:
  - AVD x86_64 4 KiB rc2 (run `51326194694` sobre `c743323`): PASS
    (SUCCESS; `RESULTADO: FAILS=0`, 63 PASS, 0 FAIL, 0 SKIP;
    `termuxpkgs` `ecf36329…` coincide con el snapshot rc2; 2 reintentos
    `AVISO-NIX2176` registrados en `resource-dir`/`sysroot`); evidencia
    `docs/evidence/m22/final/m22decl-x86_64-51326194694.log`. El intento
    `51324890890` (`1d0752d`) falló solo por hash del checkout al probar el
    fix de termuxpkgs (`523ae931…` vs snapshot) y se conserva como `-FAIL`.
  - MicroVM aarch64 4 KiB rc2 (run `51326208447` sobre `c743323`): PASS
    (SUCCESS; `RESULTADO: FAILS=0`, 59 PASS, 0 FAIL, 0 SKIP; JSON
    `exit_code=0`, `signal=0`, `timed_out=false`,
    `selinux_enforcing_verified=true`, `enforce/enforce_boot=1`,
    `max_rss_kb=3215508`, `boot_ms=4168.9`); 4 reintentos `AVISO-NIX2176`
    registrados en `termuxpkgs-sysroot` (1+3); `termuxpkgs` `ecf36329…`
    coincide con snapshot rc2; evidencia
    `docs/evidence/m22/final/m22decl-aarch64-51326208447.{log,json}`.
  - Histórico rc1: AVD `51218186993` 63 PASS/0 SKIP; MicroVM
    `51272491438` 59 PASS/0 SKIP con 8 GiB; fallos MicroVM rc1/rc2 previos
    conservados en `-FAIL.*` (`51222881673`, `51246393723`); los fallos de
    toolchain rc2 se conservan en `final/*-FAIL.{log,json}`.
  - El gate comprueba: locks portables sin rutas locales; metadata
    multiarch; store limpio para outPaths de fixture; dos builds/versiones
    coexistentes; `nix run`/`shell`/`develop`/`print-dev-env`/`flake check`;
    actualización selectiva de un lock sin tocar el otro; `termux-nix env`
    plan/apply/rollback/show/list/run; perfil B coexistente; GC conserva
    raíces activas y rollback tras GC; proyectos `cxx`/`python` publicados y
    cJSON externo; perfil compartido restaurado. Evidencia pre3 AVD
    `51091156902` (63 PASS, `RESULTADO: FAILS=0`) en
    `docs/evidence/m22/m22decl-x86_64-pre3-51091156902.log`.

## 6. M22.4 — termuxpkgs y compatibilidad externa

- `termuxpkgs` publicado en el flake (`lib.termuxpkgs`/`termuxpkgsBySystem`,
  `termuxpkgs.sha256` verificado contra el checkout); plantillas C/C++/
  Autotools/CMake/Meson/Python/Rust/Go/Node/Java existentes y gate M22.3
  construye `cxx`/`python` en ambas arquitecturas (MicroVM aarch64 incluido)
  desde el flake publicado.
- Proyecto externo adaptado `external-cjson` fija cJSON 1.7.18 por URL y
  sha256 (`3aa806844a03442c00769b83e99970be70fbef03735ff898f4811dd03b9f5ee5`),
  compila `libcjson.so` y un demo enlazado con `termuxpkgs.mkDerivation`;
  ejecuta en `env -i` verificando versión y parseo (`cjson-project=termux-nix
  n=42 ok=true version=1.7.18`).
- `docs/EXTERNAL-COMPATIBILITY.md` mantiene la clasificación de recetas
  externas; no se declara compatibilidad general con nixpkgs GNU/Linux.
- **Parche propuesto para el builder de toolchain (`NixOS/nix#2176`)**:
  `4541fc1` añadió `exit $?` final en `mkToolchainDerivation`
  (`nix/termuxpkgs/default.nix`, `toolchainSysroot`, `toolchainResource`,
  `toolchainCcWrapper`) para que bash siga siendo el proceso que sale y no se
  reemplace por `ln`/`mkdir` (coreutils cierra stdout/stderr antes de salir y
  Nix 2.36 manda SIGKILL tras el EOF, ver §7.4). El workflow declarativo
  compara el hash del checkout con el snapshot publicado: ese cambio produjo
  `523ae931… != ecf363…` y falló la corrida `51324890890` (62 PASS
  funcionales y 2 reintentos `AVISO-NIX2176`, 1 FAIL solo por el hash). Por
  eso `c743323` restaura `nix/termuxpkgs` al snapshot rc2 y conserva el diff
  en `docs/patches/nix2176-mktoolchain-exit.patch`; **no está aplicado en
  rc2** y requiere nuevo snapshot/bootstrap (rc3) para validarse como
  producto.

## 7. M22.5 — Rendimiento, retención y distribución

### 7.1 Benchmark comparable (AVD x86_64, mismo entorno)

- Baseline M21 (`v0.3.0-m21`): run `51074595862` success con 3 repeticiones
  válidas (intentos 2–4; intento 1 falló por la regresión E2 conocida de
  `pkg install git`: colisión libcurl, documentada y no ocultada); 22
  operaciones comparables, fixtures reales omitidos (`pkg_upgrade_real_fixture`,
  `pkg_rollback_fixture`, "no se pudo instalar fixture foo v1"). JSON/log en
  `docs/evidence/m22/bench-baseline-m21-51074595862.{json,log}`.
- Candidato final `v0.4.0-m22-rc2`: run `51310382598` **SUCCESS**
  (`RESULTADO: BENCH FAILS=0`), 4 intentos válidos, 3 seleccionados
  (`valid-2.tsv`..`valid-4.tsv`), 22 operaciones comparables; fixtures
  `pkg_rollback_fixture`/`pkg_upgrade_real_fixture` omitidos honestamente por
  la misma causa del harness/baseline. JSON/log en
  `docs/evidence/m22/candidate-bench-rc2-51310382598.{json,log}`.
- Comparativa de medianas rc2 vs baseline M21: 0/22 operaciones con
  regresión >15%; `activation_activate/noop/large_profile` −92,7–92,8%
  (3,45 s → 0,25 s), `nix_store_gc` −12,1%, `nix_profile_add_ripgrep` −4,7%,
  `pkg_update` −3,2%, resto entre −3,8% y +2,6%
  (`pkg_install_ripgrep_cold` +2,6%, `pkg_remove_hello` +2,2%,
  `s2_ripgrep_build_run` +1,3%). No se observa la regresión general de
  `pkg`/perfil que sí apareció en el run rc1 `51202273947` de 2026-12-22
  (3 reps válidas, intento 4 `fail-rc3`, 18/22 ops >15% en ese entorno);
  rc1 se conserva como evidencia histórica de ruido/regresión de ese run
  (`candidate-bench-51202273947.{json,log}`), sin ocultarlo ni borrarlo.

### 7.2 Retención, pins y publicación

- `scripts/audit-retention.py --json-out` produce informe JSON puro;
  `m22-retention.yml` descarga todos los índices retenidos y registra 404
  históricos como índices ausentes sin emitir plan de poda inseguro. Run
  final `51213566263` `SUCCESS`:
  25 snapshots x86_64 / 23 aarch64 retenidos (4/2 pinneados), 48 snapshots comprobados, 12 957 NAR alcanzables, 0 faltantes, 0 índices ausentes, plan seguro de 7 799 huérfanos candidatos y `deleted=0`; **deleted=0** (solo dry-run, no se borró nada).
- `publish.yml` Pages x86_64/aarch64 del candidato: runs
  `51211713464`, `51211718794`
  (`SUCCESS ambos (validate, publish, Pages y verify con sustitución firmada)`); snapshots inmutables y agregador
  `95c626f9707f81482b1ad676e6f3fabf704aeb21129624626c9f5b1f421984b0`; `verify` sustituye desde cache firmada. El canal rolling
  avanza por snapshot; los pins históricos y agregadores previos siguen
  alcanzables (auditoría de retención).
- `s2-package.yml` run `51113679923` success (12/12 S2 ambas arch, Pages
  público); `lint` sobre el commit final ``51213562225` (`f288726`), `51234497878` (`120801e`), `51236055034` (`829bb51`), `51237903822` (`256fc2d`)`.
- B13/B14 permanecen como límites de infraestructura (API GitHub y host de
  NAR individuales); no hay GC física automática de NAR.

### 7.3 Orquestación y cuello de botella MicroVM aarch64 (incluida en rc2)

Medición sobre los logs de los gates MicroVM (evidencia
`docs/evidence/m22/final/` y fallos previos conservados en este informe):

| Fase | Medición observada |
|---|---|
| Arranque MicroVM (QEMU+kernel+init+SELinux/seccomp) | `boot_ms` 5 396–5 508 ms; `prep_ms` 42–50 ms; `max_rss_kb` 2,36–2,40 GB (QEMU) |
| Bootstrap firmado (`prepare` + `install --swap`) dentro del guest | 2 446–2 505 s + 2 238–2 422 s por gate (~80 min); P0 lo repite dos veces (~160 min) |
| Descarga/verificación de NARs en el guest | fallos `Operation timed out after 10000 milliseconds` y caché deshabilitada 60 s en la corrida declarativa final inicial; con `NIX_CONFIG` 60/300 s y reintentos pasó a banner/estado de reintento |
| Builds locales bajo TCG (`termuxpkgs-sysroot`/`resource-dir`) | 1 GiB insuficiente en P1 `51202263907`; los `signal 9` con 2–8 GiB no eran OOM sino `NixOS/nix#2176` (EOF prematuro de coreutils + `SIGKILL` de Nix; diagnóstico `51323546503`, §7.4); fix de producto `4541fc1` (`exit $?`) pendiente de snapshot/rc3; mitigación de harness `1d0752d` con reintento acotado y registrado |
| Ejecución funcional/tests | dominada por bootstrap+red+compilaciones TCG; no hay benchmark de rendimiento en MicroVM (TCG no es teléfono) |

Causa raíz dominante identificada en `scripts/termux-nix-bootstrap`:
`check_links()` ejecutaba `readlink` como proceso externo por **cada** enlace
simbólico del store (decenas de miles), dos veces por instalación
(`prepare` e `install`). Bajo KVM es rápido; bajo TCG aarch64 explicaba
~40 min por fase. Corregido en el commit `120801e` usando `find -lname`
(lectura del destino dentro de `find`, con fallback portable) y verificado
con un microbenchmark local de 10 000 enlaces: 12,46 s → 0,35 s (~35×);
semántica conservada (rechazo de enlaces al prefijo temporal/destino,
aceptación de enlaces al prefijo final). Además:
- `120801e`: `ci/android-full.sh` reutiliza el artefacto/manifiesto/firma
  ya descargados y verificados (sin doble descarga de 112 MB), pasa
  `--sha256` a `prepare`; `ci/run-microvm-ci.py` admite RAM configurable y
  los jobs M22 fijan `TERMUX_MICROVM_RAM=4096M` (default del harness 2 GiB
  para no afectar smokes); falla si el runner no expone `-m`.
- `829bb51` + `256fc2d`: prefetch fail-closed del bootstrap firmado en
  `/system/etc/trvm-prefetch/` desde el host (el guest sigue verificando
  firma con la clave embebida y `--sha256`; no se confía en el host), copia
  local materializada en HOME para P0, propagación de `NIX_CONFIG` en
  `env -i`, y correcciones de revisión adversarial (`.sha256` vacío
  fail-closed, `PREFETCH_ENABLED` explícito, default de tag declarativo).
- La prueba de descarga nativa en Android sigue independiente: los jobs
  AVD descargan el bootstrap y los NAR reales dentro del guest; los gates
  MicroVM rc1 y rc2 usan descarga real nativa aarch64 en P1 (sin prefetch);
  el prefetch de bootstrap (solo transporte) no sustituye esa cobertura.
- **Alcance**: estas optimizaciones están incluidas en los bytes de
  `v0.4.0-m22-rc2` (`c9fab97`); `v0.4.0-m22-rc1` (`fad5920`) queda como
  histórico con sus fallos MicroVM en `-FAIL.*`. La promoción estable sigue
  prohibida sin autorización y requiere repetir gates si cambian bytes.
- **No aplicado**: proxy de caché NAR en host (`10.0.2.2`) y runner ARM
  self-hosted con KVM; `ubuntu-24.04-arm` de GitHub es ARM nativo pero no
  expone `/dev/kvm`, por lo que los gates MicroVM siguen en TCG y se
  etiqueta `host_limitation` sin afirmar rendimiento real.

### 7.4 Causa raíz de `signal 9` en builders triviales: `NixOS/nix#2176`

La hipótesis inicial de OOM por RAM (1 GiB en P1 rc1) explicaba el primer
fallo MicroVM, pero no los `signal 9` posteriores con 4/6/8 GiB y
`MemAvailable` de 5,6–7,9 GB. La corrida diagnóstica
`51323546503` (commit `50e38ff`, AVD x86_64 8 GiB, log completo en
`docs/evidence/m22/final/nix2176-diag-x86_64-51323546503.log`) lo aisló con
`nix build -vvvv`:

- `guest memoria: MemTotal=8130968kB MemAvailable=5626572kB
  SwapTotal=6098220kB`; `ulimit -t` ilimitado; `nix.conf` de
  `$PREFIX/nix/etc` y `$PREFIX/etc/nix/nix.conf` idénticos, sin config de
  usuario; `nix config show` con `timeout=0`, `max-silent-time=0`,
  `max-build-log-size=0`, `max-jobs=1`, `sandbox=false`,
  `filter-syscalls=false`.
- El primer `nix build` directo falló en 17,38 s y el log `-vvvv` muestra:
  `executing builder .../termux-bash-5.3.20-x86_64/bin/bash`, args
  `-c ...`, `building ...termuxpkgs-resource-dir.drv: got EOF`,
  `killing process 7741`, `builder process ... finished`, y
  `Reason: builder failed due to signal 9 (Killed)`. El mismo build repetido
  inmediatamente después (y tres derivaciones triviales) pasó; no hubo
  OOM/lmkd en `logcat-kernel` ni `dmesg`. El `kill` lo emite el propio Nix
  en `unprepareBuild()` tras recibir EOF del log, no un OOM del guest.
- Mecanismo (`NixOS/nix#2176`): los builders de `mkToolchainDerivation` usan
  `bash -c '...; ln -s ...'`; bash reemplaza su proceso por el último comando
  coreutils, y GNU coreutils cierra stdout/stderr en su `atexit`
  (`close_stdout`) antes de salir. Nix 2.36 toma ese EOF como fin del build y
  envía `SIGKILL` al grupo de procesos; bajo contención de CPU (AVD/TCG) el
  `SIGKILL` llega antes de que el proceso termine y el build se marca como
  `signal 9`. Los fallos son probabilísticos (la misma derivación pasa al
  reintentar), y de ahí que A/B/CJSON fallaran al inicio y `env apply`/
  plantillas pasaran después en la misma corrida.
- **Corrección de producto (pendiente de snapshot/rc3):** el diff de
  `4541fc1` añade `exit $?` final en `mkToolchainDerivation`
  (`nix/termuxpkgs/default.nix`) y su test estático; se conserva en
  `docs/patches/nix2176-mktoolchain-exit.patch` porque el árbol debe mantener
  el hash `ecf36329…` del snapshot rc2 que exige el gate (commit `c743323`
  revierte el cambio en el árbol). No está incluido en los bytes inmutables
  de `v0.4.0-m22-rc2` (snapshot `95c626f`, bootstrap
  `51309020712`/`51309025825`), así que no se declara corregido en rc2;
  requiere nuevo snapshot/bootstrap (`rc3`) y repetir los gates que
  correspondan.
- **Mitigación de harness para validar rc2 (`1d0752d`):** wrapper de `nix`
  en `PATH` que reintenta hasta 5 veces **solo** si stderr contiene
  `builder failed due to signal 9 (Killed)` y el `.drv` es
  `termuxpkgs-(sysroot|resource-dir|cc-wrapper)`; registra cada reintento
  (`AVISO: NixOS/nix#2176 ...`) en `NIX2176_RETRY_LOG` y lo imprime como
  `AVISO-NIX2176` en el resumen de `finish()`. No altera assertions, firmas,
  hashes ni convierte FAIL/SKIP en PASS; los resultados de los gates rc2
  indican cuántos reintentos ocurrieron. El wrapper captura stderr y lo
  reproduce al final, por lo que en scripts que fusionan `2>&1` puede quedar
  después de stdout; el commit `426b33f` ancla los parsers de outPath de P1
  (`ci/android-s2-p1-m22.sh`) al inicio de línea (`^/...nix/store/...`) para
  no confundir `copying path ...` con la salida (fallo real conservado en
  `final/s2-p1-x86_64-51325661911-FAIL.log`, corregido y relanzado). El
  límite upstream de Nix 2.36 para builders de usuarios externos sin wrapper
  sigue existiendo.

### 7.5 P0 MicroVM rc2 `51310237420`: FAIL 7 por timeout NAR de 10 s y `dl_opts` hardcodeados

El job P0 MicroVM aarch64 rc2 `51310237420` completó toda la matriz (2 h 58 min
de test, sin timeout ni OOM; `boot_ms=10715676.5` incluye el arranque TCG y
`selinux_enforcing_verified=true`, `exit_code=7`, `max_rss_kb=3947724`) con
**87 PASS, 7 FAIL, 0 SKIP**; evidencia conservada en
`docs/evidence/m22/final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`:

- `pkg install vim neovim git ripgrep (E2)` falló al descargar un NAR de
  `termux-tree-sitter-0.27.3-aarch64` desde `nar-aarch64-36/0yzghygl….nar.xz`:
  `Timeout was reached (28) Operation timed out after 10049 milliseconds with
  0 bytes received`; la caché quedó deshabilitada 60 s y el cierre de
  `termux-neovim` no pudo materializarse (`no se pudo resolver/descargar:
  termux#vim termux#neovim termux#git termux#ripgrep`). Falla la transacción
  completa y por eso fallan además `vim --version`, `nvim --version`,
  `git --version`, `rg --version`.
- En cascada: `pkg remove vim` (`termux-nix: no instalado: vim`) y
  `coexistencia Bionic rota tras glibc` (el check usa `vim`/`git` ausentes).
  El resto de P0/E1–E7 (swap, firmas, fuentes, glibc/`grun`, `gencat`,
  `ld.bfd`, rollback APT, SIGKILL, rollback y reinstalación fresca) pasó.
- **Causa raíz:** `scripts/termux-nix` fija en `NIX_PROFILE_DL_OPTS`
  `--option stalled-download-timeout 60 --option connect-timeout 10
  --option filetransfer-retry-attempts 3` (líneas 2534–2536) para el camino
  moderno de `pkg install/profile`; las opciones de línea de comandos de Nix
  tienen prioridad sobre `NIX_CONFIG`, así que el `connect-timeout=60` del
  harness P0 no se aplicó y el NAR murió a los 10 s. Bajo slirp/TCG un NAR
  grande sin primeros bytes en 10 s es esperable; en AVD x86_64 el mismo gate
  pasó 95 PASS/0 SKIP (`51310237420`). Es un defecto real de producto en el
  manager de rc2 (mismo patrón que el fallo de `pkg install vim` de rc1
  `51250276023`), no `NixOS/nix#2176` (no hay `signal 9` en este fallo).
- **No corregido en rc2:** el bootstrap rc2 es inmutable. Para rc3: hacer
  configurables o menos agresivos esos timeouts en `scripts/termux-nix`
  (p.ej. respetar `NIX_CONFIG`/opciones del usuario y usar 60/300/5 como el
  harness), añadir test de regresión y repetir P0 MicroVM; como mitigación de
  harness sería posible precargar/retentar el cierre firmado, pero no se
  aplicó ni se declara PASS. El gate P0/E1–E7 en MicroVM rc2 queda **FAIL 7**
  documentado; no se convierte en SKIP ni se oculta tras el PASS de AVD.

## 8. M22.6 — Pacman y Android 16 KiB (acotado)

- Informe completo: `docs/M22-PACMAN-16K-REPORT.md`.
- **Pacman**: `m22-pacman.yml` `51067615941` success x86_64+aarch64; 10
  orígenes firmados; única ausencia real `wireshark-qt`; comparación e
  importación selectiva documentadas. Slice funcional build/install de
  `wireshark-qt`: **BLOQUEADO** por coste/tamaño del paquete y ausencia de un
  exclusivo Pacman pequeño; evidencia en `docs/evidence/m22/pacman-51067615941/`.
- **16 KiB**: `docs/evidence/16k/` y `docs/16K-EMULATOR.md`; emulación
  x86_64 16 KiB bloqueada por BUG del kernel (`mm/internal.h`/`vma_expand`,
  WARNING `maple_tree.h` en API 36.1), APK oficial v0.118.3 incompatible
  (upstream) y sin hardware aarch64 16 KiB. Estado: **NO VERIFICADO**; la
  ruta estable 4 KiB no se bloquea por ello. No se declara soporte 16 KiB.

## 9. Matriz de evidencia por entorno (M22.7)

| Capacidad / gate | CI host Linux | AVD x86_64 4 KiB | MicroVM aarch64 4 KiB (SELinux enforcing/seccomp) | Fast/SELinux sim | Teléfono físico aarch64 | 16 KiB |
|---|---|---|---|---|---|---|
| P0/E1–E7 fresco firmado | tests + lint | PASS 95 PASS/0 SKIP (`51310237420`) | FAIL 87 PASS/7 FAIL/0 SKIP (`51310237420`, exit_code=7, SELinux enforcing; NAR timeout 10 s por `dl_opts` hardcodeados, §7.5) | histórico M21/P0 Fast no gate nuevo | **BLOQUEADO** B6 (desconectado) | no verificado |
| Migración M21→candidato | — | PASS 31 PASS/1 SKIP honesto (`51310237420`) | no aplica en este corte | — | — | no verificado |
| S2 12 paquetes/bindings/P1 | build reproducible `51113679923` | PASS 113 PASS/0 SKIP (`51326886033`) | PASS 109 PASS/0 SKIP (`51326886033`, 1 reintento #2176) | — | — | no verificado |
| Declarativo M22.3/M22.4 | eval/locks tests | PASS 63 PASS/0 SKIP (`51326194694`, 2 reintentos #2176) | PASS 59 PASS/0 SKIP (`51326208447`, 4 reintentos #2176) | — | — | no verificado |
| `termuxpkgs` plantillas/base | flake-eval | PASS dentro de `m22decl` (`51326194694`) | PASS dentro de `m22decl` (`51326208447`) | — | M15 solo base m18 histórico | no verificado |
| Benchmark M22.5 | — | baseline `51074595862` / candidato rc2 `51310382598` (0/22 >15%) | TCG: no benchmark comparable | — | no ejecutado (B6) | no verificado |
| Retención/pins dry-run | `51213566263` | — | — | — | — | — |
| Flake remoto oficial multiarch | `remote-flake` `51213561459` | no aplica AVD; CI Linux `51213561459` PASS (`FAILS=0 SKIPS=0`) (si aplica) | — | — | — | — |
| Pacman compare/import | `51067615941` | — | — | — | — | — |
| Release candidato/firmas/pin | `51310187220` | — | — | — | — | — |

## 10. Revisión adversarial y correcciones confirmadas

Subagentes DeepSeek (`target: free`) revisaron P0.A/P0.C, P0.B/P0.D/E6,
binding multiarquitectura y los cambios de swap/MicroVM/retención. Hallazgos
confirmados y disposición:

- **Corregidos**: `recover_mv_swap` restauraba/terminaba mal en `moving_b` y
  no restauraba original en `moving_bak`; test de regresión de los 6 estados;
  `gen-flake` propagaba `hashInput=""` si fallaba el cálculo de una entrada
  base (ahora solo se calcula para S1 consumido por S2 y falla cerrado; las
  entradas base no usadas se omiten sin propagar vacío); `audit-retention.py`
  no escribía JSON puro al fallar temprano (ahora `--json-out` en todo camino);
  `android-full.sh` omitía shims si faltaba `lib/`; `make_stable_mv` usa
  `LD_LIBRARY_PATH` solo si el helper vive en el prefijo y cubre libs de
  ambos prefijos/store; `cleanup_stable_mv` tiene fallback sin `rm`;
  MicroVM: `/system` real fuera del prefijo, harness copiado a HOME antes del
  swap, y `--pty` para `/dev/pts` que Nix 2.36 exige en builds locales.
- **Revisión adversarial de optimizaciones (commits `120801e`/`829bb51`/
  `256fc2d`/`52a2610`/`c9fab97`/`1ad7d69`)**: corregidos `.sha256` vacío fail-open en el
  prefetch, inyección condicionada a `PREFETCH_ENABLED`, copia local que
  tolera el mismo inodo, propagación de `NIX_CONFIG` en re-exec, default de
  RAM acotado y sonda de memoria; `gen-flake` encadena `hiddenDrvs` base y
  falla cerrado si un `inputDrv` histórico no es materializable para un
  paquete publicado (además de mapear deps por atributo); `candidate-manifest`
  exige coherencia de `content_rev` entre roles y, tras chocar con el tope de
  1000 assets de `catalog-snapshots` (B13/B14), reutiliza las copias
  inmutables idénticas y publica los metadatos en el Release del candidato.
- **Causas raíz de fallos intermedios MicroVM (documentadas y no ocultadas)**:
  P1 `51202263907` murió con 1 GiB (reintento 2 GiB `51222877465` verde);
  declarativo `51222881673` falló con 2 GiB y timeout de rollback 1200 s
  (evidencia `-FAIL`); reintento `51246393723` con 4 GiB pasó rollback y la
  mayoría de pruebas pero dos builders triviales (`resource-dir`/`sysroot`)
  murieron por `signal 9` (guest `3998464 kB` con sonda `51271120530`, sin
  cgroup/swap). Se probó 8 GiB (`52a2610`): `51272491438` pasó, pero
  posteriormente rc2 volvió a fallar con 8 GiB en AVD y MicroVM. La
  atribución a OOM de los `signal 9` con 2–8 GiB quedó **refutada** por el
  diagnóstico `51323546503` (§7.4): es `NixOS/nix#2176` (Nix manda SIGKILL
  tras EOF prematuro de coreutils en builders `bash -c`). P0 `51202258208`
  falló con 1 GiB por timeouts de 300/1800 s que dejaron el estado de perfil
  incoherente y por el `install` de reinstalación limitado a 1800 s (evidencia
  `-FAIL`); reintento `51250276023` con 4 GiB y timeouts acotados.
- **Limitaciones aceptadas**: `NixOS/nix#2176` (Nix 2.36 manda SIGKILL
  tras el EOF prematuro de coreutils en builders `bash -c`; ver §7.4): los
  bytes rc2 no llevan el fix de producto; el harness reintenta solo el patrón
  exacto de toolchain y lo registra; el parche `exit $?` queda en
  `docs/patches/nix2176-mktoolchain-exit.patch` para el próximo
  snapshot/bootstrap; SIGHUP/SIGKILL durante swap no se capturan
  (journal/rescue permiten recuperar); validación física aarch64 B6 sigue
  bloqueada por hardware; sandbox Nix permanece desactivado (B2); B13/B14 sin
  hosting alternativo; 16 KiB sin PASS; Pacman slice pesado no construido.

## 11. Evidencia y reproducción

- Directorio `docs/evidence/m22/` (logs/JSON de runs citados). Los `.log`
  están forzados en git pese a la regla general de `.gitignore` para logs.
- Reproducción principal (candidato `v0.4.0-m22-rc2`):
  - `gh workflow run p0-fresh-gate.yml -f release_tag=v0.4.0-m22-rc2`
  - `gh workflow run m22-s2-p1.yml -f release_tag=v0.4.0-m22-rc2`
  - `gh workflow run m22-declarative.yml -f release_tag=v0.4.0-m22-rc2`
  - `gh workflow run android-emulator.yml -f mode=m22bench -f release_tag=v0.4.0-m22-rc2 -f page_size=4k`
  - `gh workflow run m22-retention.yml`
  - `gh workflow run remote-flake.yml`
  - `gh workflow run candidate.yml -f tag=v0.4.0-m22-rc2 -f stable_release=v0.3.0-m21 -f publish=true`
- La guía de usuario actualizada está en `README.md`, `site/index.html` y
  `docs/S2-PACKAGES.md`; el sitio sirve `site/data.json` regenerado por
  `scripts/build-pages-tree.sh` con los `verified-s2` de ambas arquitecturas.
- Fallos y diagnósticos conservados: `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`
  (P0 MicroVM rc2: 7 FAIL por timeout NAR 10 s; §7.5),
  `-FAIL.*` históricos de rc1/rc2,
  `final/nix2176-diag-x86_64-51323546503.log` (prueba `NixOS/nix#2176`),
  `final/m22decl-x86_64-51324890890-FAIL.log` (mismatch de hash del checkout
  al probar el fix antes de revertirlo; wrapper con 2 reintentos correctos),
  `final/s2-p1-x86_64-51325661911-FAIL.log` (parser de stderr con wrapper;
  corregido `426b33f`).

## 12. Estado honesto y siguiente roadmap

- **PASS verificables**: P0/E1–E7 fresco firmado y migración en AVD x86_64
  `51310237420` (95 PASS/0 SKIP; 31 PASS/1 SKIP honesto). S2 12/12 P1 en AVD
  x86_64 `51326886033` (113 PASS/0 SKIP) y MicroVM aarch64 `51326886033` (109
  PASS/0 SKIP, SELinux enforcing, 1 reintento `AVISO-NIX2176`). Declarativos
  M22.3/M22.4 en AVD x86_64 `51326194694` (63 PASS/0 SKIP, 2 reintentos
  `AVISO-NIX2176`) y MicroVM aarch64 `51326208447` (59 PASS/0 SKIP, SELinux
  enforcing, 4 reintentos `AVISO-NIX2176`). Build reproducible S2; benchmark
  rc2 `51310382598` (0/22 regresiones >15%); retención
  `51213566263` `deleted=0`; flake remoto `51213561459` `FAILS=0 SKIPS=0`;
  release candidato firmado con `latest=v0.3.0-m21`.
- **FAIL**: rc2 P0 MicroVM `51310237420`: 7 FAIL/87 PASS/0 SKIP (`exit_code=7`, SELinux enforcing, sin timeout): `pkg install vim neovim git ripgrep` falló por timeout de 10 s del NAR `termux-tree-sitter-0.27.3-aarch64` (caché deshabilitada 60 s) y causó cascada en `vim/nvim/git/rg`, `pkg remove vim` y coexistencia Bionic; causa `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` (no #2176), evidencia `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`; ver §7.5. Históricos conservados: rc1 P0 MicroVM `51202258208` (24 FAIL) y `51250276023` (timeout), declarativos rc1 `51222881673` (8 FAIL) y `51246393723` (3 FAIL), y fallos de iteración rc2 AVD declarativo `51324890890` (1 FAIL por hash del checkout al probar el fix, revertido `c743323`), P1 AVD `51325661911` (13 FAIL por parser de stderr del wrapper, corregido `426b33f`), además de intentos de entorno APK Termux en AVD `51310243289`/`51313255417`. No hay otro FAIL abierto en los gates rc2 AVD/P1/declarativo.
- **SKIP**: 1 SKIP honesto en la migración M21→candidato AVD rc2 (el baseline
  M21 no reprodujo E1 en ese AVD, log conservado en
  `final/p0-migrate-x86_64-51310237420.log`); fixtures de upgrade/rollback
  reales omitidos en el benchmark (limitación conocida del harness, idéntica
  en baseline y candidato); resto de gates exigidos 0 SKIP.
- **BLOQUEADO / NO VERIFICADO**: teléfono físico aarch64 B6 (desconectado por
  el usuario); 16 KiB operativo/APK oficial (B22); slice funcional Pacman
  `wireshark-qt`; B13/B14 de infraestructura; sandbox Nix B2.
- **Siguiente roadmap (fuera de este cierre)**: (1) no promover `v0.4.0-m22`
  a estable: rc2 tiene P0 MicroVM FAIL 7 por `dl_opts` hardcodeados (§7.5) y
  Nix 2.36 upstream #2176 (§7.4); crear rc3 con `scripts/termux-nix` timeouts
  configurables/60-300-5, parche `exit $?` para snapshot, reconstruir
  bootstrap/manifiesto y repetir gates (incluido P0 MicroVM, ~3 h TCG); solo
  entonces promoción estable con autorización explícita; (2) validación en teléfono físico B6 al reconectarlo
  (backup/rollback, TX app); (3) experimento aarch64 real 16 KiB / APK
  oficial upstream; (4) slice Pacman pequeño o presupuesto autorizado para
  `wireshark-qt`; (5) evaluación de hosting de NAR (B13/B14) sin borrar
  históricos.
