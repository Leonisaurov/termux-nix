# Diario de continuación M20–M21

Actualizado: 2026-12-19 (UTC). Mantener este archivo al día tras cada hito y
antes de cualquier compactación de contexto. Sin credenciales ni datos
personales.

## Estado de recuperación (Fase A)

### Refs y HEAD (comprobado 2026-12-19)

- Checkout principal: `/home/leonisauro/Develop/Termux/Nix`, rama `main` @
  `ad7bd053a1466bb056f6f7421a17255a57cac254` == `origin/main`, árbol limpio.
- `origin/feat/m21-multirepo` @ `cdedf946c28833b678b1162e56818e25ca9010d0`.
- `origin/fix/m20-native-nix-ux` @ `ee8353e082c35f6bc21af0bb06aedac5ddc96dea`
  (PR #1 fusionado; histórico, no reaplicar).
- Tags remotos: `m19` @ `6f9cd415`, `m20` @ `232b6f5d`, `m20-bootstrap-products`
  @ `a15c37d2`; `m18` @ `aeaa4cdc`. El tag `m20` apunta al merge Native UX, no
  al HEAD actual de main.
- Release `v0.2.2-m20` (pre-release, 11 assets) y `v0.2.1-m19` (estable
  anterior) preservadas. Assets NAR por release `nar-x86_64-*`/`nar-aarch64-*`
  (al corte `nar-x86_64-71`, `nar-aarch64-64`), `repair-cache`,
  `staging-ux-*` históricos.

### Worktrees y trabajo recuperado

- `Develop/.tmp/wt-m21` (`feat/m21-multirepo` @ `cdedf946`): 9 commits
  exclusivos sobre base común `a15c37d`, 3 commits por detrás de main
  (`d7dc6995`, `6c17c4a6`, `ad7bd053`). **Trabajo sin commit recuperado**:
  `scripts/multirepo-catalog.py` (965 líneas) y
  `tests/test_multirepo_catalog.py` (549 líneas), 22 tests OK en local. Se
  conserva el worktree original; se integrará en worktree nuevo basado en main
  corregido.
- `Develop/.tmp/wt-native-ux` (`fix/m20-native-nix-ux` @ `ee8353e`): limpio,
  ya integrado en main vía merge `232b6f5`.
- `builder/m20-uxmig-real` @ `4aa5e5e` (worktree opencode `m20-uxmig-real`):
  limpio, commits ya llevados a main en `57e7c5f`/`a15c37d` (verificar patch
  equivalence antes de descartar nada).
- `builder/m20-repair-vim` @ `124ed63` (worktree `m20-repair-vim`): limpio,
  trabajo de reparación Vim integrado en `c19332d` (paridad por verificar).
- Resto de worktrees `opencode/0a81ee/*` y `Develop/.tmp/wt-*`: hitos previos
  (M13–M20), la mayoría limpios y ya integrados o históricos; no borrar.
  Worktrees sucios relevantes de hitos antiguos (sin cambios desde antes del
  corte): `activation-perf`, `agente-a-ci`, `agente-c-frontend`,
  `agente-d-activacion`, `android-validation`, `catalog-ci`, `ci-impact`,
  `compat-audit`, `m14-autonomy`, `m15-c-build`, `s2-autonomy`, `termuxpkgs`.
  No son de M20/M21; preservar sin tocar.

### Decisiones de base

- Base de integración M20: `main` @ `ad7bd053` + correcciones B1/B2 en
  commits pequeños (sin reescribir historia ni tocar tags).
- Base de integración M21: worktree nuevo desde `main` corregido, fusionando
  `feat/m21-multirepo` y resolviendo conflictos archivo por archivo
  (`scripts/publish-cache.sh`, `scripts/gen-flake.py`, `catalog.yml`,
  `publish.yml`, `PROGRESS.md`) preservando las protecciones de flake parcial
  y `catalog.json` de main. El trabajo sin commit `multirepo-catalog.py` se
  añade como commit propio coherente.

### Últimos runs observados (corte 2026-12-19)

| Run | Workflow | SHA | Resultado | Nota |
| --- | --- | --- | --- | --- |
| 50454078822/23 | bootstrap | ad7bd053 | success | x86_64/aarch64; re-medir hashes si cambia contenido |
| 50453578859/88539 | publish | ad7bd053 | success | no confundir build con release validada |
| 50453313847 | lint | cdedf946 | success | rama M21 |
| 50452823193 | catalog | 58c27bf9 | success | catalog/release skipped |
| 50452756185 | android-emulator | ad7bd053 | **failure** | uxmigration: falso negativo generaciones (B1) |
| 50452751780 | lint | ad7bd053 | **failure** | SC2178/SC2128 `missing` en ensure_flake_conf (B2) |
| 50428813420 | android-emulator | 6c17c4a6 | failure | uno de 7 AVD; otros 6 success |
| 50428650121 / 50451954799 / 50452318349 | catalog-bench | 2d5197c5 | success | compresión xz vs zstd |

### Artefactos/pins protegidos y coste CI

- No tocar store paths/NAR históricos ni recomprimir. Firmas y claves de
  producción intactas. No ejecutar catálogo completo ni builds locales.
- CI focalizada: lint (push), tests unitarios ligeros, uxmigration AVD solo
  tras el fix, luego matriz impactada.

### Avance 2026-12-19 (sesión 2)

- `lint` run **50466561112** sobre `c1598e4`: **success** (syntax, unit tests,
  ShellCheck). Confirma B2 en CI.
- Gate `android-emulator mode=uxmigration` run **50466827062** sobre `c1598e4`
  lanzado 08:44 UTC (en curso al escribir; paso
  `Run UX migration from m19 inside Termux` activo).
- **M21 integrado** en worktree `/home/leonisauro/Develop/.tmp/wt-m21-cont`,
  rama `continuation/m21-multirepo` (empujada, 3 commits):
  - `2413b6a` merge `origin/feat/m21-multirepo` (auto-merge limpio, sin
    conflictos; protecciones de main de `publish-cache.sh`/flakes parciales
    preservadas);
  - `fe88272` fix(catalog): `--include-hashes` siempre explícito en
    `seed-cache` (lote sin referencias no siembra todo el inventario) y
    `cleanup-cache` fail-closed (aborta antes de publicar si no limpia);
  - `32ebb6c` feat(multirepo): `scripts/multirepo-catalog.py` +
    `tests/test_multirepo_catalog.py` (trabajo recuperado de `wt-m21`);
  - `scripts/impact.py` + `tests/test_impact.py`: reglas para
    `cache-inventory.py`, `gen-batch-nix.py`, `prefetch-debs.py`,
    `prepare-remote-inventory.sh` (componente cache, sin build/global) y
    `repo-sources.py`/`pacman_db.py`/`multirepo-catalog.py`/`sources/repos.json`
    (solo `catalog:check`). 66 tests `test_impact`/`test_ci_plan`/
    `test_build_catalog` OK; `bash -n`, `py_compile` OK; 59 tests propios OK.
- CI de la rama M21 (`32ebb6c`):
  - `lint` **50467024677**: **success**.
  - `flake-eval` **50467024735**: **success**.
  - `catalog` **50467024714**: **success** (sin builds, plan de impacto).
  - `catalog-bench` **50467332274** (`packages=jq htop tmux`, `arch=x86_64`,
    `compression=zstd`, nivel 3, `parallel_compression=true`,
    `prefetch_jobs=4`, `recipe_version=1`, `run_baseline=false`):
    **success**. Validación real en CI del pipeline M21 con fixture no
    publicado (`.bench1`):
    - inventario remoto: fallback firmado `pages-signed-manifest+release-narinfo-index`
      (Pages aún sin `inventory.json`), 4968 paths, `index_sha256`
      `0d1b7655…`, `http_requests=4`;
    - prefetch paralelo 3/3 OK (1.363 s, 820972 B);
    - instanciación híbrida: `batch=3`, `closure=9`, **`facades=6`** (deps
      publicadas como fachadas), 3 derivaciones reales construidas;
    - exportación: **3 paths nuevos** (`paths_exported=3`), sin duplicados
      (`duplicates_avoided=6`, `duplicate_ratio=0.0`), `nix copy
      --no-recursive`, compresión zstd 3 (3 NAR, 1003276 B);
    - `cleanup-cache`: 6 narinfos sembrados retirados (`removed_narinfos=6`,
      `removed_nars=0`, `kept=3`); cache exportada **solo 3 narinfos/NAR**;
    - `nix store verify --sigs-needed 1` OK sobre la cache exportada;
    - duración total del lote: 3.805 s; fases: prefetch 1.756 s,
      realise 1.014 s, sign-export 0.285 s.
  - Conclusión: el fix de fachadas para deps no publicadas y el dedupe de
    exportación quedan **probados en CI real con lote pequeño**; no se activó
    `recipe_version=2` sobre main ni se publicó catálogo completo.

## Fases

### Fase A — completada (recuperación e inventario)

- Inventariados todos los worktrees; `git fetch`/`ls-remote` accesibles con
  credencial del helper de git (no impresa). Sin stashes. Sin pérdida de
  trabajo: único trabajo sin commit relevante es `multirepo-catalog.py` +
  test en `wt-m21`.

### Fase B — en curso

- **B1 HECHO (local, pendiente CI real):** `ci/android-ux-migration.sh`
  - nuevo `normalize_path` y enumerador `profile_generation_links` por
    glob/array sin `ls`, salida `nombre<TAB>destino` normalizado;
  - `check_generations_kept` verifica nombre+destino, `-L`, destino `-d/-e`,
    detecta enlace perdido, renumerado/reutilizado, colgante y lista vacía;
  - capturas en `generations.txt` y `generations-rb.txt` usan el enumerador;
  - `dump_generations` usa el enumerador;
  - `profile_links_restore` usa `ln -s` sin `-f` (seguro ante carrera; sigue
    bajo `lock_acquire` en todos sus usos);
  - `tests/test_ux_migration_generations.py`: prueba real con symlinks a
    directorios con archivos dentro + controles negativos (9 casos);
    `test_android_update_flow.py` actualizado. 83 tests relacionados OK.
- **B2 HECHO (local):** `scripts/termux-nix` `ensure_flake_conf`: `missing`
  escalar renombrado a `conf_missing` (elimina SC2178/SC2128 sin suprimir
  avisos). `bash -n` OK; `ProfileLinksRestoreTests` OK.
- Siguiente acción: commit + push, observar `lint` de push, disparar
  `android-emulator` `mode=uxmigration` sobre el SHA corregido; revisar si
  el cambio en `scripts/termux-nix` exige nuevo bootstrap (sí: el gestor va
  embebido en bootstrap) y coordinar publicación sin romper hashes.

### Fase C — pendiente

- Integrar `feat/m21-multirepo` + `multirepo-catalog.py` en worktree nuevo
  desde main corregido; resolver conflictos; auditar inventario/fachadas/
  zstd/firmas; validar con fixture aislado y lote pequeño CI.

### Fases D/E/F — pendientes

- D: contrastar `sources/repos.json` con upstream, conectar
  `repo-sources.py`/`pacman_db.py`/`multirepo-catalog.py` al pipeline, UX
  `pkg` por fuente opt-in, pilotos X11/glibc/root/TUR.
- E: compatibilidad, S2 (lote focalizado path-adaptable), 16 KiB, retención.
- F: informe final, release/estable solo con gates; preservar m19.
