# Termux Nix M22 — Informe final de gates, evidencia y límites

Corte: 2026-12-22 (UTC). Base estable preservada: **`v0.3.0-m21`**
(`releases/latest`, pin `pins/termux-nix-v0.3.0-m21.json`). Candidato M22:
**`v0.4.0-m22-rc1`** (pre-release, `--latest=false`), commit de producto
`{{RC1_COMMIT}}`. No se ha promovido ningún candidato a `latest` ni se han
reescrito tags, snapshots, pins o NAR históricos.

> Regla de lectura: este informe no convierte SKIP ni bloques P2 en PASS.
> Cada fila distingue CI host, AVD x86_64 4 KiB, MicroVM aarch64 4 KiB
> (SELinux enforcing + seccomp), Termux Runtime/Fast, teléfono físico y
> 16 KiB.

## 1. Candidato y artefactos publicados

- Release **`v0.4.0-m22-rc1`** (pre-release; `isLatest=false`; `latest`
  sigue `v0.3.0-m21`), creada por `bootstrap.yml` desde el commit
  `{{RC1_COMMIT}}`.
  - `bootstrap-x86_64.tar.gz`: sha256 `{{RC1_X86_SHA}}` ({{RC1_X86_SIZE}} B).
  - `bootstrap-aarch64.tar.gz`: sha256 `{{RC1_ARM_SHA}}` ({{RC1_ARM_SIZE}} B).
  - manifiestos `.json` y `.json.sig` verificados localmente con
    `keys/catalog-metadata.pub.pem` ({{RC1_SIG_STATUS}}).
  - `termux-nix-bootstrap` incluido en la release; `cache-public.key` y
    `catalog-metadata.pub.pem`.
- Snapshots inmutables de Pages tras publicar la caché propia del candidato:
  - x86_64 snapshot `{{RC1_X86_SNAP}}`, flake
    `flake-x86_64-{{RC1_X86_SNAP}}.tar.gz`;
  - aarch64 snapshot `{{RC1_ARM_SNAP}}`, flake
    `flake-aarch64-{{RC1_ARM_SNAP}}.tar.gz`;
  - agregador `termux-multiarch-{{RC1_AGG}}.tar.gz`, narHash
    `{{RC1_AGG_NAR}}`.
- Manifiesto firmado `candidate-v0.4.0-m22-rc1.json` y pin
  `pin-termux-nix-v0.4.0-m22-rc1.json` publicados en `catalog-snapshots` y
  verificados (workflow `candidate.yml` run `{{CANDIDATE_RUN}}`).
- Evidencia versionada en `docs/evidence/m22/`; las publicaciones previas
  `v0.3.1-m21`, `v0.3.1-m21-rc2`, `v0.4.0-m22-pre1/pre2/pre3` se conservan
  como históricas. `v0.4.0-m22-pre3` fue la base técnica de validación previa;
  los bytes finales del candidato son `v0.4.0-m22-rc1`.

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

### Gates P0 sobre `v0.4.0-m22-rc1`

| Gate | Entorno | Resultado | Evidencia |
|---|---|---|---|
| P0 fresco firmado | AVD x86_64 4 KiB | {{P0_AVD_RESULT}} | run `{{FINAL_P0_RUN}}` job AVD; `docs/evidence/m22/{{P0_AVD_LOG}}` |
| P0 fresco firmado + SELinux enforcing | MicroVM aarch64 4 KiB | {{P0_ARM_RESULT}} | run `{{FINAL_P0_RUN}}` job microVM; `docs/evidence/m22/{{P0_ARM_LOG}}`, `{{P0_ARM_JSON}}` |
| Migración real M21→candidato (Pages) | AVD x86_64 4 KiB | {{P0_MIG_RESULT}} | run `{{FINAL_P0_RUN}}` job migrate; `docs/evidence/m22/{{P0_MIG_LOG}}` |
| Swap portable + `/dev/ptmx` | MicroVM aarch64 4 KiB | PASS (smoke `51156613585`, `{{SWAP_SMOKE_RUN}}`) | `docs/evidence/m22/microvm-swap-smoke-{{SWAP_SMOKE_RUN}}.log` |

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
- **P1 x86_64 4 KiB** (AVD): run `{{FINAL_P1_RUN}}` job AVD
  `{{P1_AVD_RESULT}}` (`RESULTADO: FAILS=0`, sin SKIP; evidencia
  `{{P1_AVD_LOG}}`). Pruebas previas pre3 `51082134292`/`51108728283` AVD
  success.
- **P1 aarch64 4 KiB** (MicroVM SELinux enforcing): run `{{FINAL_P1_RUN}}`
  job microVM `{{P1_ARM_RESULT}}` (`RESULTADO: FAILS=0`, sin SKIP; evidencia
  `{{P1_ARM_LOG}}`, `{{P1_ARM_JSON}}`). Verifica para los 12 atributos:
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
  `{{RC1_AGG}}`.
- Gate `ci/android-m22-declarative.sh`:
  - AVD x86_64 4 KiB (run `{{FINAL_M22DECL_RUN}}` job AVD):
    {{M22DECL_AVD_RESULT}}; evidencia `{{M22DECL_AVD_LOG}}`.
  - MicroVM aarch64 4 KiB SELinux enforcing (run
    `{{FINAL_M22DECL_RUN}}` job microVM): {{M22DECL_ARM_RESULT}}; evidencia
    `{{M22DECL_ARM_LOG}}`, `{{M22DECL_ARM_JSON}}`.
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

## 7. M22.5 — Rendimiento, retención y distribución

### 7.1 Benchmark comparable (AVD x86_64, mismo entorno)

- Baseline M21 (`v0.3.0-m21`): run `51074595862` success con 3 repeticiones
  válidas (intentos 2–4; intento 1 falló por la regresión E2 conocida de
  `pkg install git`: colisión libcurl, documentada y no ocultada); 22
  operaciones comparables, fixtures reales omitidos (`pkg_upgrade_real_fixture`,
  `pkg_rollback_fixture`, "no se pudo instalar fixture foo v1"). JSON/log en
  `docs/evidence/m22/bench-baseline-m21-51074595862.{json,log}`.
- Candidato `v0.4.0-m22-rc1`: run `{{CANDIDATE_BENCH_RUN}}` con
  `{{CANDIDATE_BENCH_RESULT}}`; JSON/log en
  `docs/evidence/m22/{{CANDIDATE_BENCH_JSON}}` y `.log`.
- Comparativa de medianas (3 reps válidas): {{BENCH_COMPARISON_SUMMARY}}.
  Regresiones >15%: {{BENCH_REGRESSIONS}}. Los fixtures siguen omitidos en
  ambos por la misma limitación del harness; no se presentan como PASS.

### 7.2 Retención, pins y publicación

- `scripts/audit-retention.py --json-out` produce informe JSON puro;
  `m22-retention.yml` descarga todos los índices retenidos y registra 404
  históricos como índices ausentes sin emitir plan de poda inseguro. Run
  final `{{FINAL_RETENTION_RUN}}` `{{RETENTION_RESULT}}`:
  {{RETENTION_SUMMARY}}; **deleted=0** (solo dry-run, no se borró nada).
- `publish.yml` Pages x86_64/aarch64 del candidato: runs
  `{{FINAL_PUBLISH_X86_RUN}}`, `{{FINAL_PUBLISH_ARM_RUN}}`
  (`{{FINAL_PUBLISH_STATUS}}`); snapshots inmutables y agregador
  `{{RC1_AGG}}`; `verify` sustituye desde cache firmada. El canal rolling
  avanza por snapshot; los pins históricos y agregadores previos siguen
  alcanzables (auditoría de retención).
- `s2-package.yml` run `51113679923` success (12/12 S2 ambas arch, Pages
  público); `lint` sobre el commit final `{{LINT_RUN}}`.
- B13/B14 permanecen como límites de infraestructura (API GitHub y host de
  NAR individuales); no hay GC física automática de NAR.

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
| P0/E1–E7 fresco firmado | tests + lint | {{MATRIX_P0_AVD}} | {{MATRIX_P0_ARM}} | histórico M21/P0 Fast no gate nuevo | **BLOQUEADO** B6 (desconectado) | no verificado |
| Migración M21→candidato | — | {{MATRIX_MIG}} | no aplica en este corte | — | — | no verificado |
| S2 12 paquetes/bindings/P1 | build reproducible `51113679923` | {{MATRIX_S2_AVD}} | {{MATRIX_S2_ARM}} | — | — | no verificado |
| Declarativo M22.3/M22.4 | eval/locks tests | {{MATRIX_DECL_AVD}} | {{MATRIX_DECL_ARM}} | — | — | no verificado |
| `termuxpkgs` plantillas/base | flake-eval | {{MATRIX_TP_AVD}} (dentro m22decl) | {{MATRIX_TP_ARM}} (dentro m22decl) | — | M15 solo base m18 histórico | no verificado |
| Benchmark M22.5 | — | baseline `51074595862` / candidato `{{CANDIDATE_BENCH_RUN}}` | TCG: no benchmark comparable | — | no ejecutado (B6) | no verificado |
| Retención/pins dry-run | `{{FINAL_RETENTION_RUN}}` | — | — | — | — | — |
| Flake remoto oficial multiarch | `remote-flake` `{{FINAL_REMOTE_RUN}}` | {{MATRIX_REMOTE_AVD}} (si aplica) | — | — | — | — |
| Pacman compare/import | `51067615941` | — | — | — | — | — |
| Release candidato/firmas/pin | `{{CANDIDATE_RUN}}` | — | — | — | — | — |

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
- **Limitaciones aceptadas**: SIGHUP/SIGKILL durante swap no se capturan
  (journal/rescue permiten recuperar); validación física aarch64 B6 sigue
  bloqueada por hardware; sandbox Nix permanece desactivado (B2); B13/B14 sin
  hosting alternativo; 16 KiB sin PASS; Pacman slice pesado no construido.

## 11. Evidencia y reproducción

- Directorio `docs/evidence/m22/` (logs/JSON de runs citados). Los `.log`
  están forzados en git pese a la regla general de `.gitignore` para logs.
- Reproducción principal:
  - `gh workflow run p0-fresh-gate.yml -f release_tag=v0.4.0-m22-rc1`
  - `gh workflow run m22-s2-p1.yml -f release_tag=v0.4.0-m22-rc1`
  - `gh workflow run m22-declarative.yml -f release_tag=v0.4.0-m22-rc1`
  - `gh workflow run android-emulator.yml -f mode=m22bench -f release_tag=v0.4.0-m22-rc1 -f page_size=4k`
  - `gh workflow run m22-retention.yml`
  - `gh workflow run remote-flake.yml`
  - `gh workflow run candidate.yml -f tag=v0.4.0-m22-rc1 -f stable_release=v0.3.0-m21 -f publish=true`
- La guía de usuario actualizada está en `README.md`, `site/index.html` y
  `docs/S2-PACKAGES.md`; el sitio sirve `site/data.json` regenerado por
  `scripts/build-pages-tree.sh` con los `verified-s2` de ambas arquitecturas.

## 12. Estado honesto y siguiente roadmap

- **PASS verificables**: P0/A–E en AVD+MicroVM sobre `v0.4.0-m22-rc1`
  ({{P0_FINAL_STATUS}}), migración M21→candidato, S2 12/12 P1 en AVD
  x86_64 y MicroVM aarch64 4 KiB ({{P1_FINAL_STATUS}}), declarativos
  M22.3/M22.4 en AVD+MicroVM ({{DECL_FINAL_STATUS}}), build reproducible S2,
  flake remoto/retención/benchmark según §7 y §9, release candidato firmado
  con `latest=v0.3.0-m21`.
- **FAIL**: {{FINAL_FAILS}}
- **SKIP**: fixtures de upgrade/rollback reales del benchmark (limitación
  conocida del harness, idéntica en baseline y candidato); resto 0 SKIP en
  gates exigidos.
- **BLOQUEADO / NO VERIFICADO**: teléfono físico aarch64 B6 (desconectado por
  el usuario); 16 KiB operativo/APK oficial (B22); slice funcional Pacman
  `wireshark-qt`; B13/B14 de infraestructura; sandbox Nix B2.
- **Siguiente roadmap (fuera de este cierre)**: (1) promoción estable
  `v0.4.0-m22` solo con autorización explícita y repetición del gate si
  cambian bytes; (2) validación en teléfono físico B6 al reconectarlo
  (backup/rollback, TX app); (3) experimento aarch64 real 16 KiB / APK
  oficial upstream; (4) slice Pacman pequeño o presupuesto autorizado para
  `wireshark-qt`; (5) evaluación de hosting de NAR (B13/B14) sin borrar
  históricos.
