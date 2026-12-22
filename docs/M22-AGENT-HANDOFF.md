# M22 — Traspaso a agente sucesor (cierre de sesión 2026-12-22)

Documento operativo para retomar Termux Nix con contexto vacío. No sustituye al
mandato maestro `/home/leonisauro/Downloads/Termux-Nix-M22-PROMPT-MAESTRO.md`
(leerlo por secciones) ni a `RESEARCH.md`, `PLAN.md`, `AGENTS.md`,
`docs/M22-ROADMAP.md`, `HANDOFF.md` y `PROGRESS.md`.

## 1. Estado exacto de Git

- Repositorio: `/home/leonisauro/Develop/Termux/Nix`
- Rama actual: `main`
- `HEAD` local = `origin/main` = **`9f6347498f245bca44b1e7556c8ee0d5ad66d29f`**
  (`fix(p0.1): limpia avisos ShellCheck en mantenimiento`).
- Árbol de trabajo de `main`: **limpio** (sin modificados, sin staged, sin
  untracked). No hay transacción, escritura ni merge a medias.
- `git fetch origin --prune` ejecutado al cierre: solo actualizó tags
  (`nar-*`); no hay commits nuevos en `origin/main`.
- Remoto: `origin https://github.com/Leonisaurov/termux-nix.git`.
- Sin force-push; historial preservado.

Ramas relevantes y worktrees (todos preexistentes; **no tocar sin revisar**):

| Rama | Worktree | SHA | Notas |
|---|---|---|---|
| `main` | `/home/leonisauro/Develop/Termux/Nix` | `9f63474` | base de trabajo M22/P0 |
| `builder/m20-repair-vim` | `~/.local/share/opencode/worktree/0a81ee/m20-repair-vim` | `124ed63` | rama histórica |
| `builder/m20-uxmig-real` | `~/.local/share/opencode/worktree/0a81ee/m20-uxmig-real` | `4aa5e5e` | rama histórica |
| `continuation/m21-multirepo` | `/home/leonisauro/Develop/.tmp/wt-m21-cont` | `deea915` | sincronizada con origin |
| `feat/m21-multirepo` | `/home/leonisauro/Develop/.tmp/wt-m21` | `cdedf94` | **worktree con 2 untracked** (`scripts/multirepo-catalog.py`, `tests/test_multirepo_catalog.py`) |
| `fix/m20-native-nix-ux` | `/home/leonisauro/Develop/.tmp/wt-native-ux` | `ee8353e` | sincronizada |
| `s2-repro` | `~/.local/share/opencode/worktree/0a81ee/s2-repro` | `755ad9d` | rama histórica |
| `wt/android` | `/home/leonisauro/Develop/.tmp/wt-android` | `2b7c8bb` | rama histórica |
| `wt/catalog` | `/home/leonisauro/Develop/.tmp/wt-catalog` | `485fc15` | rama histórica |
| `wt/docs` | `~/.local/share/opencode/worktree/0a81ee/docs-audit` | `1a5462d` | rama histórica |
| `wt/m15` | `/home/leonisauro/Develop/.tmp/wt-m15` | `62b8483` | rama histórica |
| `wt/m20-tx-fault` | `~/.local/share/opencode/worktree/0a81ee/m20-tx-fault` | `71353ea` | rama histórica |
| `wt/perf` | `/home/leonisauro/Develop/.tmp/wt-perf` | `21bc52f` | rama histórica |
| `wt/profile` | `/home/leonisauro/Develop/.tmp/wt-profile` | `2a8db8e` | rama histórica |
| `wt/remote` | `/home/leonisauro/Develop/.tmp/wt-remote` | `b29f44e` | rama histórica |
| `wt/s2p1` | `/home/leonisauro/Develop/.tmp/wt-s2p1` | `6c6c82a` | rama histórica |
| `wt/s2pkg` | `/home/leonisauro/Develop/.tmp/wt-s2pkg` | `47aa88f` | rama histórica |
| `wt/termux-16k-apk` | `~/.local/share/opencode/worktree/0a81ee/termux-16k-apk` | `e1a1274` | rama histórica |

Worktrees en `detached HEAD` (18) también conservados. Varios de los worktrees
`0a81ee/*` tienen modificaciones/untracked antiguas de sesiones previas (p. ej.
`activation-perf`, `agente-a-ci`, `agente-c-frontend`, `agente-d-activacion`,
`android-validation`, `catalog-ci`, `ci-impact`, `compat-audit`, `m14-autonomy`,
`m15-c-build`, `s2-autonomy`, `termuxpkgs`). No se tocaron en esta sesión; si
se reutiliza alguno, comparar antes con `main` para no perder trabajo.

## 2. Objetivos completados y abiertos

### Pista correctiva P0 (prioritaria antes de M22 pleno)

| Objetivo | Estado | Evidencia/commit |
|---|---|---|
| P0.1 mantenimiento Python/dpkg nativo | **Implementado y probado localmente** (160 tests) | `f494ddf`, limpieza ShellCheck `9f63474`; CI `lint` `50983430733` success |
| P0.2 cierre común S1/S2 y conflictos | **Implementado y probado localmente** (145 tests) | `a00fc50` |
| P0.3 bootstrap seguro/recuperable | **Implementado y probado localmente** (62 tests) | `0f6bdf8` |
| P0.4 gate fresco permanente (AVD x86_64 + MicroVM aarch64) | **NO implementado**; solo auditoría de infraestructura hecha | árbol limpio en `9f63474`; diseño en §4 |
| Release correctiva `v0.3.1-m21` | **NO publicada** | requiere `bootstrap.yml` con secret `TERMUX_CATALOG_METADATA_KEY` |

### M22

| Fase | Estado |
|---|---|
| M22.0 auditoría y baseline | **Completado** (documentado en `docs/M22-ROADMAP.md`) |
| M22.1 política de fallos/reverificación 404/410 | **Implementado + tests locales (84 OK)**, commits `261cc90`, `84d68ee`; sync programado real ya operativo en M21 (ver evidencia `m21-tur-drain-2026-12-22.json`) — falta evidencia M22 explícita si el mandato la exige |
| M22.2 S2 real multiarch | **Parcial**: 12 paquetes en `s2/packages.json`, `gen-flake.py --reuse-flake-tar` (`bd4b346`), retiro `libmagic` (`416e696`), CI `ci/android-s2-p1-m22.sh` + modo `s2m22` (`e128ba9`), fixture (`943953b`). **Falta**: regenerar/verificar flake publicado con los 10 S2 nuevos, ejecutar P1 x86_64 (`android-emulator.yml` modo `s2m22`) y P1 aarch64 4 KiB en MicroVM, y escribir `verified: true`/`verifiedArches`/binding solo con P1 real |
| M22.3 flakes declarativos (lock, dos versiones, update selectivo, rollback/GC/perfil) | **Pendiente** |
| M22.4 termuxpkgs y compatibilidad externa desde flake publicado | **Pendiente** |
| M22.5 benchmark/retención/pins | **Pendiente** |
| M22.6 Pacman/16 KiB acotado | **Pendiente** |
| M22.7 candidato `v0.4.0-m22-rc1` y release | **Pendiente** (no publicar nada sin gates + autorización) |

## 3. Implementaciones realizadas y archivos relevantes

- **P0.1**:
  - `scripts/termux-nix-maint-compat.py`: adaptador nativo
    `py3compile`/`py3clean` (bytecode en `$PREFIX`, nunca en store) y fachada
    `dpkg`/`dpkg-query` solo lectura con delegación a `*.pre-termux-nix` y sin
    DB ficticia.
  - `scripts/termux-nix-activate`: shims en `$TOOL_DIR`/`$PREFIX/bin` con
    `maint-output_has_error` (tracebacks/errores enmascarados), logs
    `maintenance.log.tsv`/`maintenance-pending.tsv`, obligatorios con rollback,
    opcionales pendientes, `maint_migrate_legacy` (marcador
    `maintenance.migrated`), `maint_retry_pending`, `write_maint_shims`,
    restauración en `switch_to_apt`; `TERMUX_NIX_FAULT_AT`.
  - `scripts/termux-nix`: `manager()` ignora la fachada dpkg;
    `switch_to_apt` restaura shims.
  - `scripts/audit-maintenance.py`: auditoría offline con `--json`, `--out`,
    `--fail-on`.
  - Empaquetado en `scripts/build-bootstrap.sh` y `scripts/nix-bootstrap-init`.
- **P0.2**:
  - `scripts/termux-nix-closure.py` (`verify`/`snapshot`): dependencias
    Debian con planes previos, Conflicts/Breaks, múltiples versiones/ABI/
    procedencia, colisiones reales de ficheros/symlinks-a-dir en `$PREFIX`;
    filtra S2 (`nix-support/termux-s2`).
  - Integrado en `scripts/termux-nix` (`verify_transaction`), hook de perfil
    y `scripts/termux-nix-activate` (Python y fallback bash); rechazo revierte
    perfil/generación; S2 no se materializa en `$PREFIX` ni entra en cierre S1.
- **P0.3**:
  - `scripts/termux-nix-bootstrap`: staging `mktemp` + trap, comprobación de
    espacio (`df -Pk`/`gzip -l`+reserva), rechazo de tipos especiales y
    saneo setuid/setgid, journal/estado privados (600/700), rescue escapado,
    swap `mv` estable fuera de ambos prefijos con recuperación
    (`swap_with_mv`/`recover_mv_swap`), reversión coherente, `cmd_rollback`
    con journal en prefijo inactivo, `cleanup --dest DIR --yes` protegido.
  - `scripts/termux-nix`: `bootstrap` despacha argumentos directos.
- **M22.1**:
  - `scripts/failure-policy.py`, `scripts/catalog-checkpoint.py`,
    `scripts/repo-sync.py`, `scripts/repo-pilot.py`, `scripts/build-catalog.sh`
    y tests asociados.
- **M22.2**:
  - `s2/packages.json`, `scripts/gen-flake.py`, `scripts/classify-autonomy.py`,
    `scripts/s2-adapt.py`, `ci/android-s2-p1-m22.sh`,
    `ci/s2-*.sh`, `.github/workflows/s2-package.yml`,
    `.github/workflows/android-emulator.yml` (modo `s2m22`).
- **Infraestructura existente reutilizable para P0.4** (no modificada en la
  última sesión):
  - `ci/android-full.sh` (`--install-only`, `prepare_base_termux`,
    `phase_a_install`, `login_exec`, `profile_*`, re-exec `--post-swap`).
  - `ci/android-s2-p1-m22.sh`, `ci/android-m21-migration.sh`,
    `ci/android-canaries.sh` (patrón de re-exec con `env -i` y login shell).
  - `.github/workflows/android-emulator.yml` (modos, push glob, evidence).
  - `.github/workflows/m21-proot-matrix.yml` (job MicroVM aarch64, `--extra`,
    `--network`, `run-microvm.py`, `ci/m21-proot-matrix.sh`).
  - `ci/m21-proot-matrix.sh` (asserts estrictos PASS/SKIP/FAIL).

## 4. Decisiones arquitectónicas y justificación

- **Nix nativo sobre Bionic/Termux**, sin glibc/proot/chroot/root/SELinux;
  store en `$PREFIX/nix/store`. Restricciones duras de `AGENTS.md`.
- **Sin hardlinks asumidos** (SELinux app data): `auto-optimise-store = false`,
  sin `nix-store --optimise`; bootstrap extrae con `--hard-dereference`.
- **Builds/validaciones pesadas solo en GitHub Actions**; en local solo
  lectura/análisis/lint/tests unitarios ligeros. Validación funcional M22 por
  CI: AVD Android x86_64 4 KiB + MicroVM aarch64 con Termux base real.
  Teléfono físico no es gate obligatorio.
- **P0.1**: un script que sale 0 pero imprime traceback/dpkg error es fallo;
  obligatorios revierten, opcionales quedan pendientes para reintento
  idempotente; nunca se toca el store.
- **P0.2**: S2 es autónomo (se ejecuta desde store sin materializar en
  `$PREFIX`); cierre S1 no incluye S2; colisiones reales en `$PREFIX`.
- **P0.3**: journal/estado privados; el prefijo anterior del swap (`$PREFIX-n`)
  es respaldo recuperable y `cleanup` se niega a borrarlo mientras sea
  `old_prefix` activo; staging en el mismo FS para atomicidad; no se confía en
  nombres fijos.
- **M22.1**: 404/410 son reverificables con TTL base 900 s, backoff hasta
  21600 s y 3 confirmaciones independientes; sufijo `-confirmed` es permanente
  duro; no-op real por comparación de filas.
- **Diseño acordado para P0.4 (aún no implementado)**:
  1. `ci/android-fresh-p0.sh` ejecutable en AVD y MicroVM: re-exec a login
     shell, `HOME` aislado (`TERMUX_HOME` p. ej.
     `/data/data/com.termux/files/home/p0-fresh-home`) con validación de ruta
     segura y sentinelas/respaldo para comprobar preservación de HOME y
     backups.
  2. Instalar bootstrap firmado real con `android-full.sh --install-only`
     (sin `switch_to_apt`).
  3. Primera operación en login: `pkg install hello`; verificar
     `python -c 'import ssl, ctypes, sqlite3'`, shims `py3compile`/`py3clean`
     y existencia/contenido de `maintenance.log.tsv` /
     `maintenance-pending.tsv` (mantenimiento inicial).
  4. `pkg update` / `pkg upgrade`; `nix profile upgrade --all`; instalar
     Vim/Neovim/Git/ripgrep y verificar ejecución, dependencias y perfil.
  5. Idempotencia (por salida/rc/generación; `pkg upgrade` moderno es no-op
     con mensaje `todo está ya en la versión del catálogo`) y rollback de
     generaciones.
  6. Volver a APT con `termux-nix-bootstrap rollback --yes` (NO
     `switch_to_apt`, que exige `switch.journal`); verificar `pkg`/APT real y
     HOME/backups.
  7. Restaurar Nix: tras rollback el prefijo Nix queda en `$PREFIX-n`, hacer
     `cleanup --dest "$PREFIX-n" --yes`, y reinstalación fresca
     (`prepare` + `install --swap --yes`) o reconciliación/rollback según
     estado.
  8. Controles negativos reales con el motor instalado
     `$PREFIX/nix/bin/termux-nix-activate` y fixture sintético en `$HOME`:
     traceback enmascarado (`failed-masked` + rollback), fallo de postinst
     obligatorio, y `TERMUX_NIX_FAULT_AT=after-link` (SIGKILL 137, sin falso
     PASS y recuperación coherente).
  9. Formato: `PASS`/`FAIL`/`SKIP` y `RESULTADO: FAILS=N`; fail-closed.
  10. Workflow focalizado `p0-fresh-gate.yml`: job AVD x86_64 reutilizando
      `android-emulator.yml` con modo nuevo `freshp0` (añadir a options,
      description, validaciones fail-closed 4k/release, step con HOME aislado
      y upload `freshp0.log`), más job MicroVM aarch64. En MicroVM **no** usar
      `prepare-nix-rootfs.py` (impone bootstrap empaquetado y sustituye
      `usr/`); usar entorno base de `termux setup` / `termux env create
      --arch aarch64`, inyectar scripts con `--extra` en
      `build-rootfs-image.py`, arrancar `run-microvm.py --network` y ejecutar
      el gate dentro del guest con red y `pkg`/`apt-get` reales.
  11. Actualizar tests estáticos: lista exacta de modos en
      `tests/test_android_update_flow.py` y
      `tests/test_ci_plan.py` (assert de `options:`), y crear
      `tests/test_p0_fresh_gate.py`.

## 5. Resultados de pruebas locales y CI

### Locales (ligeras, sin builds pesados)

- P0.1: `tests.test_audit_maintenance`, `test_activation`,
  `test_bootstrap_switch`, `test_native_ux` = **160 OK**; tras limpieza
  ShellCheck `test_activation` = **105 OK**; `bash -n` OK.
- P0.2: `test_m13_profile` + `test_activation` = **145 OK**; `py_compile` y
  `bash -n` OK.
- P0.3: `test_bootstrap_prefix` + `test_bootstrap_switch` = **62 OK**;
  `bash -n` OK.
- M22.1: `test_failure_policy`, `test_catalog_checkpoint`, `test_repo_sync`,
  `test_repo_pilot`, `test_isolate_prefetch_failures` = **84 OK**;
  `py_compile` OK.
- M22.2: `gen-flake`/S2 tests = **59 OK**; `tests/test_validate_catalog.py`
  OK.
- `test_ci_plan`: 42 OK tras corregir fixtures `s2m22`.

### CI (consulta `gh run list` al cierre)

- **`50983430733`** `lint` sobre `9f63474`: **success** (HEAD actual).
- **`50981301551`** `flake-eval` sobre `f2fd43c`: success.
- **`50981301583`** `s2-package` sobre `f2fd43c`: success.
- `50981301534` `catalog` sobre `f2fd43c`: success.
- `50982147645` `lint` sobre `aa97967`: failure (corregido por `9f63474`,
  re-verificado en `50983430733`).
- `50973879763` `s2-package` sobre `416e696`: success; `50973879752` `pages`:
  success.
- `50981301531` `lint` sobre `f2fd43c`: failure (corregido por `aa97967`/
  `9f63474`).

### Ejecuciones pendientes de revisar

- **Ninguna en curso ni en cola** en el momento del cierre
  (`gh run list --status in_progress/queued` → `[]`).
- Vigilar futuros disparos programados de `repo-sync` (deben seguir siendo
  no-op con `sync_complete=true` y sin publicar cambios); no cancelar runs
  válidos.

## 6. Hallazgos adversariales corregidos y pendientes

Corregidos:
- Traceback/dpkg error enmascarado con exit 0 en postinst (P0.1).
- Shims `py3compile`/`py3clean`/`dpkg` en `$PREFIX/bin` colisionando con
  binarios reales (se respaldan `.pre-termux-nix` y se restauran al volver a
  APT).
- `manager()` confundía la fachada `dpkg` con APT real.
- S2 materializado en `$PREFIX` o incluido en cierre S1 (P0.2).
- Colisiones de versiones/ABI/procedencia y conflictos Debian no detectados
  antes de activar (P0.2).
- Swap parcial/no atómico, journal legible por otros, tipos especiales,
  setuid/setgid, `cleanup` borrando respaldo APT/HOME (P0.3).
- `libmagic` retirado del lote S2 por `elf-embedded-prefix` detectado en
  build real (`50972032565`).
- Falso `pkg update` no-op por `${@:3}` en scripts de migración M21
  (corregido en su momento).
- `pkg install` moderno sin atajo de “ya instalado”; `pkg upgrade` no-op
  honesto (usado para idempotencia P0.4).

Pendientes:
- P0.4 no implementado ni ejecutado.
- `v0.3.1-m21` no publicada; sin firma no sirve para el gate P0.4.
- Flake publicado en Pages debe verificarse/regenerarse para exponer los 10
  candidatos S2 nuevos antes de P1 x86_64 (`mode=s2m22`); P1 aarch64 4 KiB en
  MicroVM pendiente.
- `verified-s2` no debe marcarse sin P1 real por artefacto/arquitectura.
- Auditoría P0.1 masiva offline no posible localmente (no hay store/NAR local
  completo del catálogo; solo subset en `/tmp/opencode/s2probe`).
- Nuevas incidencias reproducidas en el teléfono físico llegarán en el
  documento maestro complementario del usuario; **no resolverlas** con este
  traspaso.

## 7. Cuellos de botella conocidos

- `bootstrap.yml` exige el secret `TERMUX_CATALOG_METADATA_KEY` para firmar
  el manifiesto; no pedir/imprimir el secreto. Sin él no hay bootstrap firmado
  real para P0.4 ni release `v0.3.1-m21`.
- Entorno local sin `shellcheck`, `sudo`, `/data/data` ni ADB; el lint de
  shell se valida en CI (`lint`).
- MicroVM aarch64 en CI usa TCG (lento) y construye kernel/runtime pineados;
  reutilizar cachés de `.github/workflows/m21-proot-matrix.yml`.
- El teléfono físico es compartido/desconectado a propósito; no usarlo como
  gate por defecto ni asumir conexión persistente.
- Builds S2 pueden consumir tiempo de CI; usar NAR/pins/snapshots existentes,
  sin reconstruir catálogos main/miles de paquetes.

## 8. Artefactos construidos, reutilizados y publicados

- **No se publicó ni modificó ninguna release, tag, pin, snapshot, caché
  firmada ni artefacto histórico en esta última sesión.**
- Estables/candidatos intactos:
  - `v0.3.0-m21` (Latest) y `v0.3.0-m21-rc2` (Pre-release).
  - Bootstraps M21 RC2: x86_64 SHA-256
    `f7abe9f57db734f691232a79169518839c8874f5422178c5bff0d9556e4aa0e9`
    (size 113935664); aarch64 SHA-256
    `d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12`
    (size 112136160).
- Tags `nar-*` y releases `nar-s2-x86_64-79`, `nar-s2-aarch64-69`,
  `nar-pilot-termux-tur-*` existentes; no tocar.
- Evidencia en `docs/evidence/`: `m21-final-2026-12-21.*`,
  `m21-rc2-2026-12-21.json`, `m21-tur-drain-2026-12-22.json`,
  `m21-resume-2026-12-22.json`, `m16`, `m18`–`m21-android-2026-12-21`,
  `m21-pacman-2026-12-21`, `m20/*`.
- **No existe aún `docs/evidence/m22/`**; crearlo al registrar evidencia M22
  (IDs CI, SHA, PASS/FAIL/SKIP/BLOCKED).

## 9. Bloqueos reales y posibles soluciones

- **Teléfono físico B6 desconectado**: no bloquea P0.4/M22; usar AVD x86_64
  y MicroVM aarch64 en CI. Cuando vuelva a estar disponible, validar solo
  SELinux/seccomp reales con operaciones reversibles y staging.
- **Release `v0.3.1-m21` sin publicar**: depende del secret
  `TERMUX_CATALOG_METADATA_KEY` en GitHub; el usuario debe confirmar que está
  configurado y autorizar el dispatch de `bootstrap.yml` con
  `release_tag=v0.3.1-m21`. Revisar antes si `--latest=true` (el tag no es
  `*-rc*`) es lo deseado; no publicar sin autorización.
- **16 KiB (B22)**: kernel BUG AVD 16 KiB / APK oficial / aarch64 real
  dependen de upstream; P2 acotado, no bloquea P0/M22 4 KiB.
- **Flake publicado sin los 10 S2 nuevos**: regenerar/publicar flake desde la
  receta vigente (reutilizando snapshots/NAR permitidos) antes de P1 x86_64.
- **Sin store local completo**: auditoría masiva solo en CI o con subset
  testimonial documentado.

## 10. Próximas acciones concretas (por prioridad)

1. **P0.4 implementación** (sin tocar releases ni teléfono):
   - Crear `ci/android-fresh-p0.sh` según §4.
   - Crear `tests/test_p0_fresh_gate.py` (tests estáticos: comandos, HOME
     aislado, `pkg install hello` primero, rollback APT, mantenimiento,
     controles negativos, `RESULTADO: FAILS=`, `bash -n`).
   - Añadir modo `freshp0` en `.github/workflows/android-emulator.yml`
     (options/description de ambos bloques, validaciones fail-closed
     4k/release, step con `TERMUX_HOME` aislado, upload `freshp0.log`).
   - Actualizar listas exactas de modos en
     `tests/test_android_update_flow.py` y `tests/test_ci_plan.py`.
   - Crear `.github/workflows/p0-fresh-gate.yml` con job AVD x86_64 (reuse
     `android-emulator.yml`, `mode=freshp0`) y job MicroVM aarch64 (entorno
     base `termux setup`/`env create --arch aarch64`, `--extra` de scripts,
     `run-microvm.py --network`, ejecución del gate en guest).
   - Tests ligeros, `bash -n`, commit/push, verificar `lint` y lanzar
     `p0-fresh-gate.yml` solo contra release firmado real.
2. **Publicar bootstrap correctivo `v0.3.1-m21`**:
   - Confirmar con el usuario el secret y la decisión `--latest`; luego
     dispatch de `.github/workflows/bootstrap.yml` con
     `release_tag=v0.3.1-m21` (ambas arches, pre-release/latest según
     corresponda).
   - Ejecutar gate P0.4 contra `v0.3.1-m21` firmado; registrar evidencia en
     `docs/evidence/m22/` y actualizar docs/Pages con instrucciones reales de
     actualización/recuperación/reinstalación.
3. **Retomar M22.2**:
   - Verificar flake publicado con los 10 candidatos S2 nuevos.
   - Ejecutar P1 x86_64 (`android-emulator.yml` modo `s2m22`) y P1 aarch64
     4 KiB (`m21-proot-matrix.yml`/MicroVM con entorno base o bootstrap
     publicado según corresponda).
   - Solo con P1 real por arch marcar `verified: true`/`verifiedArches`/
     `evidence`/`run`/`review`/`binding` por artefacto.
4. **M22.3–M22.7** según mandato maestro: fixture declarativo end-to-end,
   lock, dos versiones, update selectivo, rollback/GC/perfil compartido;
   termuxpkgs/compatibilidad externa; benchmark/retención/pins; Pacman/16 KiB;
   candidato firmado `v0.4.0-m22-rc1` con `--latest=false`; promoción estable
   solo con gates y autorización.
5. Al cerrar cada sesión: actualizar `docs/M22-ROADMAP.md`, `HANDOFF.md`,
   `PROGRESS.md`; dejar `main` limpio, commiteado y sincronizado; registrar
   RUN_ID y PASS/FAIL/SKIP/BLOCKED.

## 11. Comandos para retomar sin repetir trabajo

```bash
cd /home/leonisauro/Develop/Termux/Nix
git status -sb
git fetch origin --prune
git rev-parse HEAD origin/main
gh run list --limit 15 --json databaseId,workflowName,status,conclusion,headSha,url
gh run list --status in_progress --json databaseId,workflowName,headSha,url
gh run list --status queued --json databaseId,workflowName,headSha,url
```

Tests ligeros de referencia (sin builds pesados):

```bash
python3 -m unittest tests.test_activation tests.test_audit_maintenance \
  tests.test_bootstrap_prefix tests.test_bootstrap_switch \
  tests.test_pkg_frontend tests.test_m13_profile
python3 -m unittest tests.test_failure_policy tests.test_catalog_checkpoint \
  tests.test_repo_sync tests.test_repo_pilot \
  tests.test_isolate_prefetch_failures
python3 -m unittest tests.test_android_update_flow tests.test_ci_plan
python3 -m unittest tests.test_gen_flake tests.test_s2_packages \
  tests.test_validate_catalog
python3 -m py_compile scripts/*.py
bash -n ci/android-*.sh scripts/termux-nix scripts/termux-nix-activate \
  scripts/termux-nix-bootstrap
```

Lanzar/consultar CI (sin publicar releases salvo autorización explícita):

```bash
gh workflow run android-emulator.yml \
  -f mode=s2m22 -f page_size=4k -f termux_apk_source=release \
  -f release_tag=v0.3.1-m21
gh workflow run p0-fresh-gate.yml   # cuando exista el workflow P0.4
gh run view <RUN_ID> --log-failed
```

Para bootstrap/release (solo tras confirmación del usuario y con secret ya
configurado; nunca imprimir el secreto):

```bash
gh workflow run bootstrap.yml -f release_tag=v0.3.1-m21
gh release view v0.3.1-m21
```

Evidencia y estado:

```bash
ls -la docs/evidence/m22/ 2>/dev/null || echo "sin docs/evidence/m22 aún"
sed -n '1,80p' docs/M22-ROADMAP.md
tail -n 80 HANDOFF.md
tail -n 80 PROGRESS.md
```


---

## Actualización sesión 32 (2026-12-22)

El estado anterior (base `9f63474`) queda como histórico. La sesión 32
implementó sobre esa base P0.A–P0.E (regresiones E1–E7): planificador común
S1 en `termux-nix-closure.py plan` integrado en hook y `pkg`; escritor único
de registro y render unificado de ambos `nix.conf` con stage/commit/journal
de fuentes; paridad de mantenimiento Python/dpkg y restauración de shims;
receta v3 opt-in para symlinks; gate fresco `ci/android-fresh-p0.sh` + modo
`freshp0` + `p0-fresh-gate.yml` (AVD x86_64 4 KiB y MicroVM aarch64 4 KiB);
auditoría de identidad/fan-out. Evidencia local y límites en `PROGRESS.md`
(entrada M22 P0 sesión 32), `docs/M22-P0-AUDIT.md`,
`docs/M22-P0E-IDENTITY.md` y ADR-0010/0011/0012. `v0.3.1-m21` sigue sin
publicar; no se tocó teléfono físico ni releases/cachés/pins.
