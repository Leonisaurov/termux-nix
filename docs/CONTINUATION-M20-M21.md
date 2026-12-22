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
- **Bootstraps v0.2.2-m20 reconstruidos sobre `c1598e4`** (runs
  **50467505991** x86_64 y **50467508616** aarch64, ambos **success**;
  validate + bootstrap):
  - x86_64: `bootstrap-x86_64.tar.gz` sha256
    `4809bbbf5e341cea7d00fe345f9d78853311f8bf986020678f78b3c32ff21a60`,
    113986317 B, gestor `termux-nix-493.c1598e489087`
    (`i9mhjnpicm7rjlpyrklrcf6g2j376fgv`);
  - aarch64: `bootstrap-aarch64.tar.gz` sha256
    `d34f0331f7671ac3616445eec6cf5f220a525fbfa5c68aa72c5ad5a453f3279d`,
    112106670 B, gestor `termux-nix-493.c1598e489087`
    (`pn6c1cyf6qls13f3l48cfbvs60a007bg`);
  - firma de ambos `.json.sig` verificada con
    `keys/catalog-metadata.pub.pem` (openssl pkeyutl: Signature Verified
    Successfully), `sha256`/`size` del manifiesto coinciden con el asset
    `.sha256`, clave pública del repo idéntica a la asset de la release;
  - `own-cache-x86_64-50467505991.tar.gz` / `own-cache-aarch64-50467508616.tar.gz`
    subidos a `catalog-cache`. **Pages aún sirve el gestor 490.ad7bd053**
    (`catalog.tsv`: `termux-nix 490.ad7bd053a146`; manifest generado
    06:21); publicar el `own-cache` nuevo requiere un run de `publish` por
    arquitectura tras validar el gate.
- **Fase D — fetches reales (local, sin builds)**:
  - `repo-sources.py validate` OK; `fetch` real de `termux-main`, `termux-x11`
    y `termux-tur` contra InRelease firmado OK (`verified: true`);
  - `fetch-all --arch x86_64` real de las 10 fuentes Debian `sync=true`
    (Termux main/x11/root/glibc + TUR + 5 componentes) OK: 5599 paquetes
    (main 3069, x11 1202, root 100, glibc 415, tur 657, …), snapshots
    deterministas por contenido;
  - `fetch-all --all --arch x86_64` real de las 18 fuentes (incluye las 8
    Pacman, redirección 301 seguida) OK: p. ej. pacman-main 3061, x11 1187
    con `db-sig` verificado;
  - `multirepo-catalog.py convert` x86_64 sobre el árbol real Debian
    (10 repos): 5528 paquetes, `cross_edges=15`, `cross_abi_denied=1`,
    `broken=21`, 0 ciclos; los `broken` inspeccionados son reales de upstream
    (`octomap-static 1.10.1` exige `octomap=1.10.1` y upstream tiene 2.0.1;
    `tsduck-plugins 3.45.4798-2` exige `libtsduck=3.45.4798-2` y hay
    3.46.5001), no fallos del resolvedor;
  - `convert --include-disabled` sobre las 18 fuentes: 10733 paquetes,
    18 repos, `cross_abi_denied=9` (cgct/glibc aislados), 13 grupos no
    resueltos, 29 broken; `validate` rc=0;
  - `scripts/impact.py`/tests M21 sin cambios desde el run verde.
- `lint` **50467944615** sobre `5df6dea` (diario) lanzado 08:57 UTC.
- **Gate `uxmigration` 50466827062 sobre `c1598e4`: PASS (`success`,
  `RESULTADO: FAILS=0`)**. Migración real m19→m20 en AVD x86_64 vía Pages
  oficial sin staging:
  - 86 PASS, 0 FAIL; bootstrap m19 `termux-nix-412.6f9cd41584fb` →
    gestor del catálogo `termux-nix-490.ad7bd053a146`;
  - `pkg update` (m19) y `pkg upgrade termux-nix` (sha `80cc2cf9…` →
    `4451a59e…`), segundo `pkg update` con snapshot `dd3c8f0d…`;
  - preservados HOME (hash/modo), store (338 paths), 2 generaciones, lockfile
    y `nix.conf` personalizado; doctor/reconcile idempotentes;
  - `vim` reparado con alternatives, coexistencia `nix build termux#vim`,
    `pkg remove` y `pkg rollback` (restaura generación, hello, config/HOME,
    348 paths y 5 generaciones); `nix flake init`/`-t termux#default` OK;
  - único SKIP: `pkg install vim` bajo m19 falló (bug de m19 documentado;
    vim se validó ya migrado);
  - `Verify page size...`: `PAGE_SIZE=4096`, ELF64 LOAD ≥16 KiB, Nix 2.36.0.
  - Evidencia: `docs/evidence/m20/uxmigration-50466827062.log` (269 líneas,
    sha256 `591f567d…`).
- `lint` **50467944615** sobre `5df6dea`: **success**.
- Rama M21: merge `d57da46` con main; commit `4a291c8` añade
  `docs/evidence/m21-multirepo-2026-12-19/README.md` (18 fuentes reales).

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

## Avance 2026-12-19 (sesión 3) — cierre estable M20

- **Publicación de los bootstraps reconstruidos y despliegue de Pages**:
  - primer intento `publish` **50468491929** (x86_64, `max_tars=10`,
    `deploy_pages=true`, `verify=true`, sin `base_flake_url`): **failure** en
    `gen-flake` al derivar 377 paquetes del índice APT en vivo respecto a
    `catalog.tsv` publicado; el estado ya había procesado
    `own-cache-x86_64-50467505991.tar.gz` (`shard_next=73`, NAR en
    `nar-x86_64-72`). Causa: falta de `base_flake_url` para reutilizar
    `catalog.json`/S2 publicados (protección d7dc699).
  - Reintento con `base_flake_url` del flake publicado de cada arquitectura:
    - `publish` x86_64 **50468934674**: **success** completo (validate,
      publish firmado, Pages, verify con `require-sigs=true`);
    - `publish` aarch64 **50468937386**: **success** completo.
  - Pages sirve `termux-nix 493.c1598e489087` en ambas arquitecturas:
    - x86_64 `i9mhjnpicm7rjlpyrklrcf6g2j376fgv-termux-nix-493.c1598e489087`,
      snapshot `148bd83d036c8aa4d5926e8e4f5503174b55086205dfb9ac02fc11e04b631e13`
      (4969 narinfos, `generated 2026-12-19T09:10:34Z`);
    - aarch64 `pn6c1cyf6qls13f3l48cfbvs60a007bg-termux-nix-493.c1598e489087`,
      snapshot `9480d9d558490ff0548b5cb0e8730c9569e5c7bccf397b7affdd70f7e1d09afb`
      (5008 narinfos, `generated 2026-12-19T09:10:24Z`).
  - Agregador multiarch actualizado: id
    `1afdb0fafe1a5726ecc828a0ad70b65f026245865a71b2a9225bbc13c76b0c3f`,
    tarball sha256 `7548477af4fa5ede6e678825e9564ea6d4a2bb3d543541a18505421f9957bc41`,
    size 1260, `generated 2026-12-19T09:10:34Z`; flake x86_64 sha256
    `852eede6…` y aarch64 sha256 `7d2cd7d2…`.
- **Release estable M20 promovida**:
  - `v0.2.2-m20` editada: título `termux-nix v0.2.2-m20`,
    `isPrerelease=false`, `releases/latest` = `v0.2.2-m20`; notas completas
    con cambios, validación, hashes de bootstraps (`4809bbbf…1a60` /
    `d34f0331…d79d`), gestor 493.c1598e4, snapshots y límites (B6/B22).
  - `v0.2.1-m19` intacta (release y pin); assets m19 sin tocar.
  - Assets verificados: `.sha256` coincide con manifiestos `.json`, firmas
    `.json.sig` verificadas con `keys/catalog-metadata.pub.pem`
    (Signature Verified Successfully), `size` coincide.
- **Pin M20 creado**: `pins/termux-nix-v0.2.2-m20.json` generado con
  `gen-remote-flake.py pin --aggregator-file` (snapshots/flake/agregador
  derivados del agregador publicado); assets HEAD 200 y tamaños exactos
  (flake x86 1488741 B, aarch 1413959 B, agregador 1260 B); índices
  `narinfo-index-<arch>-<sid>.tar.gz` presentes (3518444 / 3323467 B);
  46 tests `test_remote_flake`/`test_retention_audit`/`test_site` OK.
- **Sitio**: `site/data.json` regenerado con `site-data.py` desde el pin
  nuevo: release `v0.2.2-m20`, `previous_release=v0.2.1-m19`, bootstraps,
  snapshots/narinfos y agregador `1afdb0fa…`; README actualizado al estado
  M20 estable (histórico m19/m18 conservado).
- E1 (comprobación local ligera): `tests.test_activation` 99 tests OK
  (incluye `NoopFastPathTests`, 13 puntos de SIGKILL y paridad Python/Bash);
  sin fallos preexistentes observados en el árbol actual.
- Fase B: cerrada salvo confirmación remota final de pin/auditoría en CI
  (`remote-flake` opcional) y sin hardware físico (B6 bloqueado).

## Avance 2026-12-19 (sesión 4) — M21 en main, fix de auditoría de retención

- **M21 integrado en `main`** con merge normal (`f171904`, sin reescribir
  historia; rama `continuation/m21-multirepo` `deea915` empujada). CI
  focalizada sobre `f171904`: `lint` 50469577744 success, `flake-eval`
  50469577735 success, `s2-package` 50469577844 success, `pages` 50469577775
  success; `catalog` push 50469577826 pendiente (solo validate/check).
  `catalog` programado nocturno 50469524066 (schedule existente sobre
  `eaec2fc`, lotes incrementales de 150) quedó en curso: no es catálogo
  completo y se observa sin relanzarlo.
- **Causa raíz del fallo `remote-flake` 50469521388**: `audit-retention`
  exige documento retenido para todo agregador fijado por pin vigente
  (`missing_aggregator_pins`), pero `ci/audit-retention-download.sh` solo
  descargaba `termux-multiarch-latest.json`. Los pins m18 (`23e19bd8…`) y
  m19 (`50b7fa7e…`) fijan agregadores inmutables cuyos assets
  `termux-multiarch-<id>.tar.gz` sí existen.
- **Fix** (commit `43c5fb3`, pushed): `audit-retention-download.sh` descarga
  cada agregador fijado por pin (`pins/*.json` + `pin-*.json` remotos),
  verifica sha256 y tamaño contra el pin, valida `id` del
  `remote-flake.json` extraído y lo deja en `$dest/aggregators/<id>.json`;
  `remote-flake.yml` pasa todos esos `--aggregator-file` a la auditoría.
  Además los snapshots de todos los agregadores fijados entran en
  `required-sids.txt` para sus índices narinfo.
  - Verificación local ligera (solo descargas HTTP a `/tmp`):
    `bash ci/audit-retention-download.sh /tmp/opencode/audit-dryrun` rc=0;
    `audit-retention.py ... --allow-missing-indices` rc=0 con PASS para
    agregadores `1afdb0fa` (m20), `23e19bd8` (m18) y `50b7fa7e` (m19),
    `missing_aggregator_pins=[]`; hashes observados m18
    `9a66fd19…`/1271 B, m19 `0b22d628…`/1268 B, m20 `7548477a…`/1260 B
    coinciden con sus pins.
  - `remote-flake` relanzado: **50469898146** sobre `43c5fb3` (en curso al
    escribir); `lint` 50469898528 encolado.
- Siguiente: Fase D (validación de fuentes, UX `pkg repo`/selector por
  fuente opt-in sin tocar `termux#` ni identidad v1, pilotos por gate).

## Avance 2026-12-19 (sesión 5) — Fase D UX: `pkg repo` y selector por fuente

- **CI del fix de retención confirmada**: `remote-flake` **50469898146**
  sobre `43c5fb3` **success**; log de auditoría:
  `PASS retenidos x86_64: 23 snapshots (3 pinneados)`,
  `PASS retenidos aarch64: 20 snapshots (2 pinneados)`,
  `PASS agregador 1afdb0fafe1a -> x86_64=148bd83d036c aarch64=9480d9d55849 (pin)`,
  `PASS agregador 23e19bd8e6e6 -> x86_64=748474fd84c8 aarch64=1773173c4ca7 (pin)`,
  `PASS agregador 50b7fa7e92f2 -> x86_64=9ae1aa95e777 aarch64=1773173c4ca7 (pin)`,
  `PASS NAR compartidos retenidos: 9738 (no se podan)`.
  `lint` 50469898528 también success. `catalog` programado 50469524066 sigue
  en curso (lotes incrementales sobre `eaec2fc`), sin relanzar.
- **D2 validación previa** (sesión 4): `repo-sources.py validate` OK con 18
  fuentes; tests `test_repo_sources`/`test_pacman_db`/`test_multirepo_catalog`
  45 OK; entradas extra del índice APT dan 404 y no se añaden.
- **Fase D UX implementada** en `scripts/termux-nix` (commit `8b956dd`):
  - Tabla embebida (`repo_rows`) con 18 fuentes en paridad exacta con
    `sources/repos.json` (id, alias, formato, abi, trust, estabilidad,
    prioridad, sync, arqs, metapaquete, `usable_on_device`); test de paridad
    en `tests/test_repo_ux.py`.
  - Estado persistido atómico en `$CONF_DIR/repos.enabled` (escritura tmp+mv);
    `termux-main` siempre habilitada y no deshabilitable.
  - `pkg repo list|status|enable|disable|help`. `enable` acepta id, alias y
    metapaquetes (`x11-repo`→`termux-x11`, `root-repo`, `glibc-repo`,
    `tur-repo`); rechaza `sync=false` (Pacman, solo inventariado) y
    `usable_on_device=false` (CGCT linux-host); avisa de fuentes
    community/experimental y de ABI glibc separada. `disable` no borra
    instalaciones, perfil, locks ni snapshots.
  - `pkg install x11-repo` (y combinado con `-y`) habilita la fuente sin
    instalar paquetes; no sustituye main ni activa fuentes por defecto.
  - Selector `FUENTE#PAQUETE` en `pkg install/info/files` y
    `pkg search --repo FUENTE PATRÓN` / `FUENTE#PATRÓN`: resuelve contra
    `$CONF_DIR/repos/<id>/catalog-<arch>.tsv`; fail-closed si la fuente no
    está habilitada, si no hay catálogo por fuente publicado o si el paquete
    no está en la fuente. `termux#vim`, `nixpkgs#…` y store paths conservan su
    camino sin cambios.
  - Búsqueda por fuente muestra fuente/paquete/versión/path; main conserva su
    formato clásico.
  - `scripts/termux-nix` queda en 132871 B: los tests que pasaban el script
    completo por `bash -c` (límite 128 KiB de Linux por argumento) se
    adaptaron a `bash -s` por stdin sin cambiar aserciones
    (`tests/test_pkg_frontend.py`, `tests/test_m13_profile.py`).
- **Pruebas locales**: `tests.test_repo_ux` 12 OK; batería frontend/native/
  flake/m13/snapshot/cli 129 OK; `bash -n scripts/termux-nix` OK. `lint`
  50471013595 sobre `8b956dd` en curso (incluye descubrimiento completo y
  ShellCheck).
- Límite conocido: aún no existe pipeline publicado de catálogo *por fuente*
  (`$CONF_DIR/repos/<id>/catalog-<arch>.tsv`); `pkg repo status` lo reporta
  como `sin-publicar` y el selector falla cerrado hasta publicarlo.
- Siguiente: pipeline/publicación por fuente (snapshot firmado + catálogo
  TSV por arch/repo con procedencia) y pilotos por gate (X11, glibc, root,
  TUR) en CI; flake/registro opt-in `termux-x11#…` etc. sin tocar flake
  `termux#` ni identidad v1. Después Fases E/F e informe final.

## Avance 2026-12-19 (sesión 6) — D2/D4: aarch64 real, pilotos por gate y exportador TSV

- **Evidencia aarch64 real** (commit `b7e0286`):
  `repo-sources.py fetch-all --arch aarch64 --all` 18 fuentes **OK**;
  `multirepo-catalog.py validate --arch aarch64` rc=0; `convert
  --include-disabled` rc=0: 10760 paquetes en 17 repos, 28 `broken`,
  10 grupos no resueltos, 9 denegadas por ABI, 0 ciclos.
  - `convert` sin `--source` ahora omite fuentes que no declaran la
    arquitectura pedida (`termux-pacman-cgct` linux-host en aarch64) y las
    reporta en `excluded_sources` de `catalog.json`/`report.json`; pedirlas
    explícitamente con `--source` sigue fallando cerrado. Test añadido.
- **Pilotos por gate** (commit `d570faa`):
  - `sources/pilots.json`: x11 (`xeyes`), glibc (`glibc`, `bash-glibc`),
    root (`btop`, `hdparm`, `tcpdump`, privileged), tur (`afio`, `agg`,
    `ansiweather`), semillas verificadas contra índices reales.
  - `scripts/repo-pilot.py plan`: resuelve cierre desde el catálogo convertido
    usando solo fuente + `termux-main`; fail-closed ante semilla ausente,
    paquete broken, dependencia cruzada, fuente sync=false/usable_on_device=false,
    termux-main como gate, arq no declarada o catálogo con lista agregada.
  - `export-tsv`: genera `catalog-<arch>.tsv` atómico desde plan + mapa
    `nombre<TAB>versión<TAB>store-path`; verifica versión, prefijo de store de
    Termux, formato `hash-nombre`, directorio físico opcional (`--verify-dir`) y
    rechaza paths fuera del cierre (main/otros) salvo `--allow-extra`.
  - Planes reales x86_64 y aarch64: x11 2 paquetes + 6 deps main; glibc 6
    paquetes + 0 deps main; root 3 + 3; tur 3 + 3. Probado `pkg repo enable
    x11` + `pkg info x11#xeyes` sobre TSV exportado (aarch64).
  - `.github/workflows/repo-pilot.yml` (workflow_dispatch): descarga y verifica
    índices firmados de main + fuente del gate, convierte solo esas 2 fuentes y
    publica plan/reportes como artefacto; sin builds ni schedule.
    Dispatch real **50471559039** (gate x11, x86_64) **success**:
    snapshot `a0d4dca9e133…`, cierre `libxmu, xeyes`, deps main
    `libx11, libxcb, libxext, libxi, libxrender, libxt`, artefacto
    `repo-pilot-plan-x11-x86_64` (78376 B).
- **Corrección ShellCheck** (commit `112ed9f`): `lint` había fallado en
  `8b956dd`/`fdb61bb`/`b7e0286` por SC2034 (`REPO_ARCHES` sin uso) y SC2086
  (`printf '%s\n' $_REPO_ENABLED`). Ahora `repo_enable` valida la
  arquitectura actual contra `REPO_ARCHES` y `repo_state_write` usa bucle.
  `bash -n` OK; `test_repo_ux` + `test_pkg_frontend` 42 OK; `lint` 50471599782
  sobre `112ed9f` **success** (ShellCheck y descubrimiento completo de tests
  verdes en CI, incluidas `test_repo_pilot`/`test_repo_ux`).
- Pruebas nuevas: `tests/test_repo_pilot.py` 8 OK; `test_multirepo_catalog`
  23 OK; `test_repo_sources`/`test_pacman_db`/`test_repo_ux` OK.
- `scripts/impact.py` actualizado (commit `2714b30`) para clasificar
  `repo-pilot.py`/`sources/pilots.json` en el grupo multirrepo (`catalog:check`,
  sin builds).
- Siguiente: build piloto real en CI (convertir cierre con build-catalog o
  builder por fuente, generar mapa de paths y `export-tsv`), firmar snapshot
  por fuente y publicar catálogo `repos/<id>/catalog-<arch>.tsv` + entrada en
  flake/registro opt-in (`termux-x11#…` etc.) sin tocar `termux#` ni v1;
  después gates x11→glibc→root→tur, Fases E/F e informe final.


## Avance 2026-12-19 (sesión 7) — Build piloto real por fuente en CI

- **Manifiesto combinado** (`scripts/repo-pilot.py manifest`): a partir del plan
  y del árbol convertido (fuente + termux-main), une el cierre del gate y el
  cierre transitivo de `main_deps` en un `packages.json` + `default.nix` v1.
  Falla cerrado ante colisión de nombres fuente/main con paquetes distintos,
  paquete broken, dependencia ausente o divergencia plan/manifiesto (índice
  derivado). No toca el catálogo de `main` ni reescribe identidades.
- **`build-catalog.sh --manifest-dir DIR`**: omite la conversión del índice y
  usa el manifiesto externo (fail-closed si falta `--index` sin manifiesto o
  si falta `packages.json`/`default.nix`). Mismo pipeline de siempre:
  selección, instanciación (fachadas con `--remote-inventory`), firma y
  exportación a cache; `--dry-run` incluido. Tests: `test_manifest` +
  `test_paths` (repo-pilot) y `test_manifest_dir_*` (build-catalog).
- **`repo-pilot.py paths`**: extrae `nombre<TAB>versión<TAB>path` del
  checkpoint `catalog-done-<arch>.tsv` solo para el cierre (fail-closed si
  falta alguno o la versión no coincide con el plan).
- **Job `build` en `repo-pilot.yml`** (opt-in `build=true`): Nix 2.36 + prefijo
  falso (igual que `catalog.yml`), índices firmados de main + fuente, plan,
  manifiesto, build cerrado con la clave de producción si el secret existe
  (`TERMUX_CACHE_SECRET_KEY`) y exportación `catalog-<arch>.tsv` verificado
  contra el store físico. Artefacto `repo-pilot-build-<gate>-<arch>`.
- **Dispatch real 50519757184** (gate x11, x86_64, build=true) **success** en
  `plan` y `build`: snapshot `d3cb1ee9…`, cierre `libxmu, xeyes` (17 paquetes
  totales con el cierre main), 0 fallidos, 17 narinfo firmados.
  `repos/termux-x11/catalog-x86_64.tsv`:

  ```
  libxmu<tab>1.3.1<tab>/data/data/com.termux/files/usr/nix/store/2yzycjd0…-termux-libxmu-1.3.1-x86_64
  xeyes <tab>1.3.1<tab>/data/data/com.termux/files/usr/nix/store/p7hf7wrq…-termux-xeyes-1.3.1-x86_64
  ```

- **Estado `publish`**: los runs 50473471653/50473473464 (dispatch manual)
  fallaron por deriva del índice APT en vivo (`fcgiwrap` reconstruido con
  otro store path; el pipeline pide reuso de `base_flake_url`). No es una
  regresión de código; es el mecanismo anti-deriva existente. Queda anotado
  para tratarlo vía `base_flake_url` o reconstrucción de lote cuando se
  publique de nuevo.
- Siguiente: repetir el build piloto en los demás gates (glibc→root→tur) y en
  aarch64, publicar snapshot por fuente firmado (Release/Pages) sin tocar el
  catálogo de `main`, conectar `$CONF_DIR/repos/<id>/catalog-<arch>.tsv`
  (descarga/verificación en `pkg update`) y validar el selector
  `termux-x11#xeyes` end-to-end en AVD. Después Fases E/F e informe final.
- Commits: `352528a` (feat build piloto), `2018aab` (fix YAML duplicado).

## Avance 2026-12-19 (sesión 8) — 5 builds piloto verificados, TUR bloqueado upstream, publicación por fuente

- **5 builds piloto reales en CI (artefactos descargados y verificados, 0 fallidos)**:
  x11/x86_64 run 50519757184 (17 narinfos; `libxmu`, `xeyes`);
  x11/aarch64 run 50520029600 (17 narinfos);
  glibc/x86_64 run 50520031394 (6 narinfos, cierre completo);
  root/x86_64 run 50520033511 (9 narinfos);
  root/aarch64 run 50520346969 success (9 narinfos, `btop/hdparm/tcpdump`);
  glibc/aarch64 run 50520344922 success (6 narinfos). `lint` 50520015205 success.
- **TUR bloqueado por deriva upstream (probado)**: pilotos tur/x86_64 runs
  50520035345 y 50520261635 fallaron en `prefetch-debs:
  termux-agg-1.3.0-x86_64.deb: error: hash mismatch`. Descarga local completa
  (`https://tur.kcubeterm.com/pool/tur/agg_1.3.0_x86_64.deb`, 302 → GitHub
  tur-dists): SHA256 real `5143c9aa…` ≠ índice TUR `887fc5b1…`. Fallo cerrado
  correcto; TUR queda bloqueado hasta corrección upstream. No es regresión.
- **Publicación por fuente implementada (este commit)**: 
  - `repo-pilot.yml`: input `publish` (job `publish` needs build); firma
    `catalog-<arch>.tsv` con `sign-metadata.sh` + `TERMUX_CATALOG_METADATA_KEY`,
    verifica con `keys/catalog-metadata.pub.pem`, exporta NARs del cierre
    (`nix copy` a `repo-cache/`, incluido en artefacto build) y publica en el
    Release dedicado `repo-pilots` (`catalog-<src>-<arch>.tsv[.sig]`,
    `narinfo-index-<src>-<arch>.tar.gz`, `repo-cache-<src>-<arch>.tar.gz`)
    sin tocar `catalog-cache`/`nar-<arch>-*` de main.
  - `scripts/build-pages-tree.sh`: sirve los catálogos en
    `cache/repos/<id>/<arch>/catalog-<arch>.tsv[.sig]` (+ narinfos) solo si la
    firma ed25519 verifica; nunca pisa `cache/<arch>` de main.
  - `scripts/termux-nix`: `repo_sync_catalogs()` tras el commit de `pkg update`:
    para cada fuente opt-in habilitada (sync=1, usable_on_device) descarga
    TSV+sig desde el raíz de caché, verifica firma obligatoria y formato
    `nombre<TAB>versión<TAB>path`, y atomiza en
    `$CONF_DIR/repos/<id>/catalog-<arch>.tsv`; ante fallo conserva el local.
    `pkg repo status` ya no dice "solo main": `sin catálogo local; ejecuta pkg update`.
  - Tests locales: `test_repo_ux + test_pkg_frontend + test_repo_pilot` 53 OK;
    `bash -n` y YAML OK. ShellCheck no disponible en local: lo cubre CI `lint`.
- Pendiente tras este commit: dispatch `build=true publish=true` (x11/x86_64)
  y verificar Release `repo-pilots` + Pages; después `termux-x11#xeyes`
  end-to-end (AVD → teléfono); reintentar TUR tras upstream.
- `publish` de main sigue fallando por deriva APT (`fcgiwrap`, runs
  50473471653/50473473464); mecanismo anti-deriva existente, sin regresión.

## Avance 2026-12-19 (sesión 9) — Publicación por fuente cerrada en CI/Pages

- **Publicación real por fuente verificada**: runs `repo-pilot` con
  `build=true publish=true` success: x11/x86_64 50524823305 (tras fix
  `05fe5aa` al store lógico en "Exportar NARs"), x11/aarch64 50525037096,
  root/x86_64 50525035169, root/aarch64 50525029026; glibc/aarch64/x86_64
  50525033165/50525031048 en cierre de publish en el momento de esta nota
  (assets glibc-aarch64 ya visibles). `lint` 50524824694 success y
  `pages` 50524958238 success sobre `05fe5aa`.
- **Release dedicado `repo-pilots`** con, por fuente/arch: `catalog-<src>-<arch>.tsv[.sig]`
  (firmado con clave de metadatos, verificado localmente con
  `keys/catalog-metadata.pub.pem`: SIG_OK), `narinfo-index-<src>-<arch>.tar.gz`
  y `repo-cache-<src>-<arch>.tar.gz` (NARs). Sin tocar `catalog-cache` ni
  `nar-<arch>-*` de `main` ni la identidad v1.
- **Pages** sirve `cache/repos/<id>/<arch>/catalog-<arch>.tsv` (p. ej.
  termux-x11/x86_64 200 con `libxmu`/`xeyes`); se despachó un nuevo `pages`
  para recoger root/glibc recién publicados.
- **Cliente**: `repo_sync_catalogs()` en `pkg update` (commit `3108c3c`)
  descarga y verifica (firma obligatoria + formato) cada catálogo por
  fuente habilitada y lo atomiza en `$CONF_DIR/repos/<id>/catalog-<arch>.tsv`;
  ante fallo conserva el anterior. Tests ligeros 53 OK.
- Pendiente: TUR sigue bloqueado por deriva upstream de `agg`
  (SHA real `5143c9aa…` ≠ índice `887fc5b1…`); validar `termux-x11#xeyes`
  end-to-end (AVD → teléfono, B6); `publish` de main con deriva `fcgiwrap`.

## Avance 2026-12-19 (sesión 10) — Validación AVD por fuente: causa raíz y fix

- **Pages por fuente verificado 6/6**: tras refresh `pages` 50525303806
  success, HTTP 200 en `cache/repos/<id>/<arch>/catalog-<arch>.tsv` para
  termux-x11/root/glibc × x86_64/aarch64; firma X11 verificada localmente
  (`SIG_OK`, `libxmu`/`xeyes` 1.3.1). `lint` 50524824694/50525332103 success.
- **Modo AVD `repofull` añadido** (`929f97c`): opción en `android-emulator.yml`
  (4 KiB + APK release) + `ci/android-repofull.sh` (instala bootstrap vía
  `android-full.sh --install-only` si falta; `pkg repo enable termux-x11`;
  `pkg update`; catálogo por fuente con `xeyes`; `pkg info/install
  termux-x11#xeyes`; binario en store). Fix de tests de lista de modos
  (`6da43ba`): `lint` 50525753192 success, `flake-eval` 50525753104 y
  `catalog` 50525753148 success.
- **Primer `repofull` 50525437976 FAILED (evidencia)**: Fase A OK
  (bootstrap m13 `ce16af8f…` verificado, `nix 2.36.0`, `FAILS=0`), pero
  `pkg repo enable termux-x11` falló en silencio (5 FAILs en cadena;
  `Process completed with exit code 5`). Causa raíz: el bootstrap m13
  instala un `termux-nix` anterior **sin** `pkg repo`; ningún modo CI
  actualizaba el gestor desde el checkout. No es fallo del sync (nunca
  llegó a habilitarse la fuente).
- **Fix `f36217b`**: el workflow empuja `scripts/termux-nix` del checkout a
  `$HOME/termux-nix-manager` y `android-repofull.sh` lo copia a
  `$PREFIX/nix/bin/termux-nix` (ruta canónica; symlink `$PREFIX/bin/termux-nix`)
  antes de `repo enable`, cuya salida ya no se silencia
  (`repofull-enable.log`). Añadido `repofull.log` al artefacto de evidencia.
  Tests ligeros 59 OK (`test_android_update_flow`, `test_android_canaries`,
  `test_ci_plan`), YAML OK. Relanzado `repofull` run 50526220572.

- **Validación AVD por fuente CERRADA (X11)**: run 50528111043 success con
  evidencia completa (`FAILS=0`): gestor del checkout, `repo enable
  termux-x11`, `pkg update`, sync firmado con `xeyes`, `pkg info` e
  `install termux-x11#xeyes`, binario en
  `.../p7hf7wrq…-termux-xeyes-1.3.1-x86_64/bin/xeyes`. Dos fallos previos
  depurados y cerrados: (a) bootstrap m13 sin `pkg repo` (fix `f36217b`,
  gestor del checkout); (b) binary cache por fuente mal servida en Pages
  (solo narinfos en `narinfo/`, sin `nix-cache-info` ni NARs): fix
  `c5b0781` sirve `repo-cache-…tar.gz` completo en la raíz
  `cache/repos/<id>/<arch>/` y el cliente añade ese substituter vía
  `--option extra-substituters` solo al instalar por selector (firma
  obligatoria intacta, `nix.conf` de main sin tocar). Pages verificado:
  `nix-cache-info`, narinfo y NAR 200. Un intento intermedio (50527870370)
  falló por infraestructura (`ZipFile unknown archive` al instalar la
  imagen del emulador), no por regresión; tests ligeros 127 OK.
- **Ampliación**: `ci/android-repofull.sh` parametrizado
  (`REPOFULL_SOURCE/PKG/BIN`, defaults X11) y el modo `repofull` valida en
  el mismo AVD `termux-x11#xeyes` + `termux-root#btop`. Glibc queda para
  el paso siguiente (su selector instala también en el prefijo glibc).
  TUR sigue bloqueado por deriva upstream de `agg`.
- **Validación AVD ampliada X11+Root CERRADA**: run 50528846296 success
  (`FAILS=0` en ambas): `termux-x11#xeyes` y `termux-root#btop`
  (binario `…-termux-btop-1.4.8-x86_64/bin/btop`) en el mismo AVD, con
  `repo enable`, sync firmado, `info` e `install` por fuente. Evidencia en
  artefacto `android-emulator-50528846296-repofull` (`repofull.log`).
- **Siguiente**: añadir `termux-glibc#glibc` al mismo modo `repofull`
  (`REPOFULL_BIN=none`: glibc no trae binario en `bin/`; se verifica el
  path del store). TUR sigue bloqueado por deriva upstream de `agg`.
- **Validación AVD tres fuentes CERRADA**: run 50529727050 success
  (`FAILS=0` en x11/root/glibc). Glibc: `pkg install termux-glibc#glibc`
  materializó `…-termux-glibc-2.44-x86_64/glibc/bin/gencat` (el path trae
  subdirectorio `glibc/bin/`, no `bin/` directo). Evidencia:
  artefacto `android-emulator-50529727050-repofull` (`repofull.log`).
  Quedan cerrados en AVD x86_64 4 KiB: enable + sync firmado + info +
  install por selector contra binary cache firmada por fuente, sin tocar
  la identidad v1 de termux-main. TUR sigue bloqueado por deriva upstream.
- **TUR reconfirmado bloqueado (2026-12-19, sesión 10 cierre)**: índice TUR
  vigente sigue declarando `agg 1.3.0` SHA256 `887fc5b1…` Size 2660412;
  el `.deb` real sigue dando `5143c9aa…` (2695592 B). Deriva upstream sin
  cambios; el piloto TUR fallará cerrado en `prefetch-debs` hasta que
  upstream corrija el índice. No se toca el hash a mano (fail-closed).
- **Fase F (informe final) cerrada en lo alcanzable sin hardware ni
  upstream**: `REPORT.md` actualizado a 2026-12-19 con evidencia AVD
  (tres fuentes), estado M20 estable / M21 en `main` (HEAD `15a3eb0`) y
  bloqueos explícitos (TUR deriva upstream, B6 teléfono desconectado,
  B22 16 KiB kernel, B13/B14 infraestructura). `lint` success sobre
  `212f301` (50530457442), `01261a5` (50530477500) y `15a3eb0`
  (50530688338). Sin release nueva: la estable sigue siendo `v0.2.2-m20`
  y M21 no se promueve hasta cerrar teléfono (B6) o nueva validación
  aarch64 en dispositivo; TUR no se publica hasta corrección upstream.

## Sesión 11 (2026-12-20) — flakes por fuente publicados, TUR parcial y canal M21

- **Flakes por fuente CERRADOS en CI** (tras la serie de fallos de formato
  ya documentada en sesiones anteriores): `--source-flake`+`extDeps`,
  lock determinista en Python, nombre de tarball sin prefijo duplicado.
  Pilotos en verde completo y publicados en Release `repo-pilots`:
  x11/x86_64 (50574643086), root/x86_64 (50575084023), glibc/x86_64
  (50575085775). Pages sirve 200 en catálogo, flake, inventario y
  `nix-cache-info` de las tres fuentes (inventario como `inventory.json`).
- **TUR parcial PUBLICADO** (50575670672, HEAD `3026807`): exclusión
  declarativa `known_bad` en `sources/pilots.json` ligada al `index_sha256`
  vigente (`887fc5b1…efd1`); si upstream corrige el índice, la exclusión
  caduca sola. Catálogo parcial (235 B, solo sanos), flake, inventario y
  caché delta en Release; Pages TUR 200. `agg` no se publicará hasta la
  corrección upstream; hashes jamás editados.
- **Script de migración AVD corregido** (`e7489bd`, `9335caf`): `timeout`
  no ejecuta funciones shell (se usan `tpkg`/`tnix` directos);
  `find -L` sobre el perfil symlink (`hello` estaba instalado pero
  invisible sin `-L`); `hello` verificado ejecutando; parámetros
  `bin`/`extra` de `check_source` bien desplazados; diagnóstico con logs
  visibles en el job, snapshot local vs remoto y reintento de ciclo
  update+upgrade (`45b5fd3`).
- **Gestor M21 publicado en el canal de main** (x86_64): bootstrap
  50577098093 (HEAD `9335caf`) subió `own-cache-x86_64-50577098093.tar.gz`;
  publish 50577458525 falló por deriva APT (`gen-flake` omite 418
  paquetes); reintento con `base_flake_url` del snapshot M20
  (`148bd83d…`, mismo mecanismo que cerró M20) → **50577826390 success**
  completo (publish firmado, Pages, verify con `require-sigs=true`).
  Pages sirve ahora `termux-nix 555.9335caf4341b` en
  `cache/x86_64/snapshot.json` (`f4148af7…`, generado 03:55Z) y el narinfo
  nuevo en el shard `nar-x86_64-74`. Antes de este publish el canal
  seguía en `493.c1598e489087` (M20): por eso el AVD 50576413604 cerraba
  en FAILS=24 con "gestor distribuido sin pkg repo".
- **Migración M20→M21 en AVD: AÚN SIN CERRAR, causa raíz encontrada.**
  Runs 50578321081 y 50579114180 (ambos FAILS=22): `hello` ejecuta y los
  PASS de update/upgrade eran **no-ops en verde**: `tpkg`/`tnix` usaban
  `${@:3}`, que salta también el subcomando (`$1`=duración, `$2`=subcomando
  real); `termux-nix pkg` sin subcomando imprime la ayuda (sin líneas
  `pkg repo`: es el gestor M20) y sale 0, así que el catálogo local quedó
  clavado en `493.c1598e489087` y nunca hubo snapshot `current`. El
  volcado de logs de ciclo (`45b5fd3`) lo hizo visible en el job. Fix
  `${@:2}` en `f6268d2` (+ comentario anti-regresión); relanzado como run
  50579689680. No declarar validado el producto distribuido hasta
  `FAILS=0` con ejecución real.
- **Siguiente**: cerrar `m21migration` (FAILS=0); ampliar cobertura
  `mode=full` por lotes con `coverage` y medición e2e; pilotos aarch64.
  Release M21 solo con gates (teléfono B6 sigue desconectado; estable
  sigue `v0.2.2-m20`).

## Sesión 12 (2026-12-20) — extDeps recursivo, gzip reproducible y caché firmada

- **`extDeps` recursivo** (`bdcd5f0`): el flake por fuente fallaba al forzar
  `builtins.toFile` con `store path '…-termux-libuuid-2.42.4-x86_64.drv' does
  not exist` (run 50587395656). Causa: `toFile` exige que los store paths
  referenciados en el contenido existan; el flake llamaba `toFile` directo
  sobre cada extDep sin forzar sus deps. Solución: `catalog.json` lleva tabla
  global `extDeps = { "<drvName>": { content, deps: [drvNames] } }`, cada
  paquete expone `extDeps` (lista), y `flake.nix` materializa recursivamente
  (`extDrvPaths`/`drvPathByDrvName`) antes de cada `toFile`. Tests
  `test_gen_source_flake` 8/8 estables (gzip con `mtime=0`, `09d59d2`).
- **Caché por fuente sin firma: causa raíz del rechazo de Nix**
  (`ignoring substitute … not signed by any of the keys in
  'trusted-public-keys'`, btop en 50587395656). Con inventario remoto no hay
  paths nuevos → `build-catalog` no ejecuta `nix store sign`; el paso
  "Exportar NARs" hacía `nix copy --to file://repo-cache` y exportaba los
  narinfos SIN `Sig:`. La verificación del build tenía `|| true`. Fix
  (`fa49779`): el export firma `repo-cache` con `CACHE_SECRET_KEY`
  (`nix store sign --store file://repo-cache --all`), verifica fail-closed
  con `keys/cache-public.key` (y `NIX_STORE_DIR` de Termux, commit previo
  `04a427f` que solo fallaba por `/nix/store`), y publish aborta si algún
  narinfo de `repo-cache` no tiene `Sig: termux-catalog:`. Runs x11/root/
  glibc/tur 50588675051/50588678917/50588683063/50588687506 success;
  cachés 9/9 (root), 17/17 (x11) firmadas. Pages 50588893788 success:
  sirve narinfos con `Sig: termux-catalog:`, flake `extDeps` global (x11 15,
  root 6, tur 20, glibc 0 sin faltantes) y catálogo 200.
- **Pages se construye desde cero**: `repo-pilot.yml` conserva el asset
  `repo-cache` COMPLETO (se quitó `cleanup-cache` a delta, `fe06b19`); el
  ahorro incremental lo da `build-catalog --remote-inventory*`. Publish
  reutiliza el inventario firmado previo si el lote no trae narinfos nuevos
  (`0c81e05`), `mkdir -p out/cache` (`e677c1e`).
- **Migración AVD `m21migration`** relanzada con flakes `fa49779` y caché
  firmada (run 50589053349); pendiente de resultado.
- **Bug del cliente en `pkg upgrade` por fuente** (`termux-nix:3251: termux:
  unbound variable`, run 50589053349 FAILS=2 y solo ese fallo): `_SRC_LOADED`
  se declaraba escalar (`_SRC_LOADED=''`), así que `_SRC_LOADED[$id]` se
  evaluaba como índice aritmético (`termux-x11` → variable `termux` no
  ligada bajo `set -u`). Fix (`535ec67`): `_SRC_LOADED` array asociativo +
  test de regresión `test_repo_catalog_load_bajo_set_u` (31 tests OK).
  Gestor republicado en canal main x86_64: bootstrap 50589872185 success
  (`own-cache-x86_64-50589872185.tar.gz`), publish 50590224175 success
  (validate/publish/pages/verify) con `base_flake_url` del snapshot
  `f4148af7…`; Pages sirve `termux-nix 567.535ec677890a` y snapshot
  `018415f7e50b11a1ee44bffc41e8c500235b56757e0338bef8ee84dd0c4bc73a`.
- **MIGRACIÓN M20→M21 DISTRIBUIDA VALIDADA EN AVD (x86_64 API33 4 KiB)**:
  run 50590764894 success, artefacto
  `android-emulator-50590764894-m21migration` (`m21migration.log`):
  **RESULTADO: FAILS=0, 58 PASS**. Migración real M20 (`v0.2.2-m20`, sin
  copiar el checkout): `pkg update` snapshot firmado, upgrade del gestor
  desde el catálogo, `pkg repo` presente, sync firmado de catálogo+flake+
  inventario con cache firmada (narinfos con `Sig: termux-catalog:`),
  `pkg install`/`nix search`/`nix build` nativo de `termux-x11#xeyes`,
  `termux-root#btop` (funcional --help; exige root por diseño) y
  `termux-glibc#glibc` (`gencat` ejecuta enlazado glibc), coexistencia
  `hello` Bionic sin `LD_LIBRARY_PATH`, upgrade conservando origen,
  remove por selector, rollback y avance de generación. Cierra el gate de
  producto distribuido M20→M21; quedan cobertura `mode=full`, análisis
  e2e y pilotos aarch64, y la release M21 sigue supeditada a teléfono B6.
- **Cobertura exacta `mode=full` (plan, sin build) en x86_64** (runs
  50591711005 x11, 50591714307 root; 50591966608 glibc, 50591969804 TUR tras
  el fix `c4c0609`):
  - `termux-x11`: upstream=1200 convertidos=1198 plan=1198 main_deps=572
    incompatibles=2 pendientes=0.
  - `termux-root`: upstream=99 convertidos=96 plan=96 main_deps=83
    incompatibles=3 pendientes=0.
  - `termux-glibc`: upstream=414 convertidos=408 plan=407 main_deps=2
    incompatibles=7 pendientes=0.
  - `termux-tur`: upstream=661 convertidos=537 plan=504 main_deps=253
    incompatibles=157 pendientes=0 (incluye `agg` aislado por `known_bad` y
    broken/cierre inverso).
  Fix `c4c0609`: el modo parcial ahora aísla TODO paquete `broken`/
  `known_bad` del manifiesto con su cierre inverso, aunque sea dependencia
  (antes `abuse` en TUR y `libpulse-glibc` en glibc abortaban el cierre por
  ser alcanzados como dependencia, no como semilla). Tests
  `test_repo_pilot` 15/15 (incl. `test_plan_parcial_aisla_broken_como_dependencia`).
  `coverage.json` se sube ahora en el artefacto `repo-pilot-plan-*`.

## Sesión 13 (2026-12-20) — checkpoints persistentes, lotes incrementales, shards y Pages fail-closed

- **Checkpoints persistentes por fuente+arch** (`0bc9411`):
  `scripts/pilot-checkpoint.py` (seed/record/export) reconstruye `drvs` una
  sola vez; conserva `prev-done` solo si `store_path` coincide con el
  `out_path` actual del plan y está respaldado por el inventario firmado
  (`inventory-<src>-<arch>.json`); siembra desde inventario; conserva
  fallidos previos; estado formato 3. Checkpoint de 9 columnas
  (`name, output, arch, version, sha256, conv, deps, recipe, abi`) con
  `--recipe-version`/`--abi`, `global_stale` (store-dir, conversor, receta,
  abi), `--summary-out` y presupuesto `--max-seconds`/`--max-bytes` con
  estimaciones adaptativas persistidas (`est_seconds_per_package` 30 s /
  `est_bytes_per_package` 50 MiB por defecto, siempre ≥1 paquete).
- **Selección por cierre del plan** (`0bc9411` + `4142b46`):
  `catalog-checkpoint.py select --only-names-file` limita los candidatos al
  cierre del plan de la fuente; las dependencias pendientes de main siguen
  propagando `dep:` pero no se seleccionan. `export-catalog` exporta solo
  filas del cierre construidas en el checkpoint (verifica store path
  reconstruido, versión y cierre transitivo en checkpoint o inventario);
  `gen-source-flake.py` falla cerrado si un paquete expuesto depende de otro
  de la misma fuente sin publicar.
- **Sustitutores y reintentos** (`4142b46`, `717dd60`): cada build usa
  `--option extra-substituters` acumulando main + fuente y `nix.conf` gana el
  bloque `# termux-nix-fuente:<id>` (sin tocar el `nix.conf` de main ni
  `require-sigs`); tras un reintento se eliminan de fallidos los paquetes
  construidos.
- **Publicación por shards sin reempaquetar** (`0bc9411`): los NAR nuevos
  van a `nar-pilot-<src>-<arch>-N`; el índice
  `narinfo-index-<src>-<arch>.tar.gz` se arma con `export-narinfos` del
  inventario previo + los narinfos nuevos reescritos a la URL del shard; se
  publican inventario acumulado firmado, `checkpoint-*` y
  `metrics-<src>-<arch>.json`; `repo-cache` histórico no se reescribe; los
  assets sin cambios no se suben ("publicación sin cambios").
- **Validación fail-closed de Pages** (`0bc9411`):
  `scripts/validate-pages-cache.py` verifica el cierre transitivo de cada
  fila, narinfo local o de shard, NAR local o asset real de Releases y, tras
  `092f656`, dependencias propias de main mediante `--fallback-dir
  cache/<arch>`; `build-pages-tree.sh` no publica una fuente si falta un NAR.
- **Metadatos vacíos firmados** (`dd98b07`): `sign-metadata.sh` mantiene la
  convención de firma vacía para entrada vacía y el publish acepta
  `checkpoint-failed` vacío; un fichero previo sin firma se ignora con aviso
  y una firma inválida aborta. Tests: `test_pilot_checkpoint`,
  `test_catalog_checkpoint`, `test_incremental_recovery`, `test_pages_cache`,
  `test_build_catalog`, `test_cache_inventory`, `test_repo_pilot` (140 tests
  en verde al cierre de la sesión).

## Sesión 14 (2026-12-20) — lotes reales root x86_64, reutilización de main y publicación robusta

- **Run real 1** `50599034122` success (root/x86_64, lote 5): 4/5
  construidos (1 fallido), shard 1, catálogo 4 filas.
- **Run real 2** `50599560914` success (lote 10, retry): 10/10,
  `new_paths=78`, `closure_paths=85`, `total_ms=164228`; 78 NAR (~193 MB) en
  shard 2; inventario 91; catálogo 14 filas. Pages `50600341588` success:
  14 filas, 89 narinfos, 0 faltantes.
- **Run real 3** `50600479386`: build success (15/15, 23 paths, 46 closure,
  `total_ms=87996`), publicación failure en `openssl pkeyutl` por
  `checkpoint-failed` vacío; corregido en `dd98b07`.
- **Run real 4** `50600958644`: build success (15/15, 23 paths); shard 3 con
  23 NAR, inventario 114, catálogo 29; publicación failure con
  `gh release upload` HTTP 400 `Bad Content-Length` sobre
  `checkpoint-failed-termux-root-x86_64.tsv` (0 bytes) y estado parcial de
  assets. Fix `092f656`: publish escribe `# sin fallidos` cuando el fichero
  está vacío y sube metadatos uno a uno con comprobación `-s` y reintentos;
  un checkpoint previo sin firma se ignora con aviso (el inventario firmado
  es la autoridad) y una firma inválida aborta. Pages `50601552054` success:
  29 filas, inventario 114, validación externa 112 narinfos, 0 faltantes.
- **Run 5** `50601557853` cancelado tras ~6 min en `queued` sin jobs;
  relanzado como run 6 (`50602254096`). Es latencia de la cola de Actions.
- **Run 6** `50602254096` success: seed `kept_from_prev=114`,
  `pending_estimate=146`; lote 15 (`libaio-static` … `bindfs`) 15/15, 0
  fallidos, `new_paths=22`, `closure_paths=63`, `total_ms=17826` (prefetch
  5755, instantiate 2997, realise 4463, sign-export 5058); inventario de
  main verificado (5347 paths); 22 NAR en shard 4; inventario 136; 14
  metadatos publicados (incluido `checkpoint-failed` = `# sin fallidos`);
  catálogo 44 filas, pendientes 52. Pages validada tras el run: 44 filas,
  inventario 136, 135 narinfos, 0 faltantes, shard 4 HEAD 200.
  **Hallazgo**: `out/cache` incluía 5 deps de main (`libblkid`, `libgcrypt`,
  `liblz4`, `libtinyxml2`, `libgpg-error`) que se publicaron en shard 4: el
  `--keep-checkpoint` de `filter-cache` conservaba todas las filas de
  `catalog-done`, que también contiene filas de dependencias del cierre.
- **Fix del filtro** `52a5876`: `scripts/filter-cache.py` acepta
  `--source-plan plan.json` y limita el keep a los nombres del cierre del
  catálogo; las deps de main se excluyen aunque estén en el checkpoint.
  Tests nuevos `test_source_plan_no_conserva_dependencias_de_main` y
  `test_plan_invalido_falla_cerrado`; YAML y shell verificados, 140 tests OK.
- **Run 7** `50602847994` success (commit `52a5876`): seed
  `kept_from_prev=136`; lote 20 (`dislocker` … `nwipe`) 20/20, 0 fallidos;
  **caso real de reutilización de main**: `out/cache` trajo 58 narinfos,
  `filter-cache --source-plan` excluyó 38 deps de main (37.2 MB) y conservó
  20 propios (14.1 MB); el acumulado previo de 136 pasó a 49 (87 excluidos,
  incluidas las 5 duplicadas antiguas); `total_ms=53671` (instantiate 18286,
  prefetch 7214, realise 6846, sign-export 20015); closure 106; 20 NAR en
  shard 5; inventario final **69 paths** (0 duplicados de main; 3 locales + 66
  de shard); catálogo **64 filas**, pendientes 32; `checkpoint-failed` sin
  cambios. Pages del run success: 64 filas, inventario 69, validación externa
  del cierre **193 paths (75 root + 118 main), 0 faltantes**, shard 5 HEAD
  200. La validación manual con `HEAD` por narinfo sufrió un timeout
  transitorio en `libseccomp` (reintentado con concurrencia: 200).
- **Siguiente lote exacto (run 8)**: los 32 paquetes restantes de root
  x86_64 — `containerd`, `dockerd`, `minikube`, `openvpn`, `pciutils`,
  `pixiewps`, `runc`, `simple-mtpfs`, `smartmontools`, `squashfuse`,
  `squashfuse-static`, `sshfs`, `tcplay-veracrypt`,
  `tcplay-veracrypt-static`, `termshark`, `testdisk`,
  `thin-provisioning-tools`, `tinc`, `tshark`, `usbutils`, `v4l-utils`,
  `vlan`, `vnstat`, `vnstati`, `wavemon`, `wimlib`, `wireless-tools`,
  `wireless-tools-static`, `wpa-supplicant`, `wush`, `zmap`, `zmap-static`
  (`max_packages=32`, `retry_failed=false`). Después: glibc x86_64
  (`mode=full`, lotes 5→10→25), TUR (`partial=true`), x11 y aarch64.


## Sesión 15 (2026-12-20) — root x86_64 cerrado, run sin cambios y arranque glibc

- **Run 8** `50603697806` **failure** (commit `f14e59c`): construyó 32/32
  (32 paquetes de root), pero el seed descartó 125 filas al no estar sus
  paths en el inventario filtrado de la fuente; `select` las vio pendientes y
  propagó `dep:` a 47 paquetes ya hechos; `export-catalog` falló cerrado
  (`dependencias sin store path publicado/construido: dislocker:ruby …`).
  Causa: las filas de deps de main del checkpoint necesitan el inventario
  firmado de main. Fix `81f2bba`: `pilot-checkpoint.py seed
  --upstream-inventory` (descargado y verificado de `catalog-cache` en el
  workflow) respalda y siembra paths contra `[inventario fuente, inventario
  main]`; tests `test_dep_de_main_respaldada_por_inventario_upstream` y
  `test_upstream_no_respalda_path_con_otro_hash`.
- **Run 9** `50604086452` **success** (commit `81f2bba`): seed `done=225`
  (`kept_from_prev=194`, `dropped_prev=0`, `seeded_from_inventory=31`,
  `pending_estimate=35`); select `catalog 96 done 64 pending 32`; lote
  32/32 (`openvpn`…`zmap-static`), 0 fallidos, `new_paths=123`,
  `closure_paths=129`, `cache_nar_file_bytes=177954980`, `total_ms=122820`
  (sign-export 90204, instantiate 13164, prefetch 8425, realise 7522);
  `filter-cache` excluyó 88 deps de main (51.5 MB) y conservó 35 propios
  (126.5 MB); acumulado 69/69; 35 NAR en **shard 6**; inventario **104
  paths** (0 duplicados de main); catálogo **96 filas, pendientes 0**;
  export sha256 `34c37328…ba286`; 12 metadatos. Pages `50604442221`
  **success**, validado externamente: 96 filas, cierre 260 paths (150
  resueltos desde `cache/x86_64`), 19 tags/251 URLs remotas comprobadas
  contra assets reales, 9 NAR locales `HEAD 200` en Pages, firmas
  catálogo/inventario OK, inventario Pages 104.
- **Run 10** `50604907617` **success** (commit `81f2bba`, sin cambios,
  `retry_failed=false`): seed `done=260 kept_from_prev=260 dropped_prev=0
  pending_estimate=0`; select `catalog 96 done 96 pending 0 batch 0`; build
  "nada pendiente: el checkpoint está al día" (`total_ms=212`); export
  catálogo 96 filas con el mismo sha256 `34c37328…ba286`; publish "lote sin
  narinfos nuevos: no se recomprime ni sube ningún NAR", acumulado 104 sin
  cambios; 11 assets "sin cambios"; solo se subieron
  `checkpoint-state-termux-root-x86_64.json(.sig)` y `metrics-…json`; no se
  creó shard 7. Prueba de re-ejecución sin cambios: no reconstruye ni
  publica NAR.
- **Run 11** `50605167725` **plan failure** (glibc/x86_64, `mode=full`,
  `partial=false`, lote 5): `repo-pilot: termux-glibc: paquete
  'libpulse-glibc' broken: dependencia no permitida por política de
  fuentes`. Es el caso que el modo parcial aísla; se usa `partial=true`
  para glibc (root completo se hizo sin partial).
- **Run 12** `50605297974` **success** (glibc/x86_64, `mode=full`,
  `partial=true`, `max_packages=5`, commit `81f2bba`): plan closure **407**,
  main_deps 2, excluidos **7** (`assimp-glibc-static`,
  `gcc-libs-dev-glibc32-static`, `libopus-glibc-static`,
  `libpam-glibc-static`, `libpulse-glibc`, `pulseaudio-glibc`,
  `spirv-llvm-translator-glibc-static`); seed `done=57`
  (`seeded_from_inventory=57`: 51 deps de main + 6 del piloto previo,
  `pending_estimate=401`); select `catalog 407 done 6 pending 401`; lote 5
  (`alsa-lib-glibc`, `attr-glibc`, `attr-glibc-static`,
  `bash-completion-glibc`, `box64-glibc`) 5/5, 0 fallidos, `new_paths=5`,
  `closure_paths=11`, `cache_nar_file_bytes=10516488`, `total_ms=25322`
  (sign-export 18724, realise 3782, prefetch 1829); `filter-cache` sobre
  `out/cache`: 5/5 propios, 0 excluidos; acumulado 6→**11**; 5 NAR en
  **shard 1** de glibc; inventario **11 paths**; catálogo **11 filas,
  pendientes 396**; export sha256 `a2d3c083…8503`; 14 metadatos
  publicados. Medido: 5 paquetes glibc ≈ 25 s de build (setup ~2 min de
  Actions). Siguiente lote glibc: 15 paquetes (`max_packages=15`), después
  subir según tiempos.


## Sesión 16 (2026-12-20) — glibc x86_64 lotes 2-4, causa raíz de libacl y Pages

- **Run 13** `50605599301` **success** (glibc/x86_64, lote 15, commit
  `874e11f`): seed `done=62 kept_from_prev=62`; select `catalog 407 done 26
  pending 381 batch 15` (`brotli-glibc`…`giflib-utils-glibc`); 15/15, 0
  fallidos, `new_paths=15`, `closure_paths=21`, `cache_nar_file_bytes=59323228`,
  `total_ms=68989` (sign-export 59056, realise 4486, prefetch 3554); shard 2
  con 15 NAR; inventario 26; catálogo 26 filas, pendientes 381; export sha256
  `1a9369b7…c0af0`; 14 metadatos.
- **Run 14** `50605948286` **success** (glibc/x86_64, lote 25): seed
  `done=77 kept_from_prev=77`; select batch 25; **23/25**, fallidos
  `libacl-glibc` y `libacl-glibc-static`; `new_paths=23`, `closure_paths=29`,
  `total_ms=34355`; shard 3 con 23 NAR; inventario 49; catálogo 49 filas,
  pendientes 358; export sha256 `f2148cb3…2f8a`; 14 metadatos.
  **Causa raíz**: el lote instanció `attr-glibc` (fachada de shard 1 ya
  publicada en el inventario firmado) pero Pages aún no tenía desplegados los
  shards de glibc (último deploy `50604442221` era de root/08:55). El
  substituter de Pages devolvía 404 para el narinfo de `attr-glibc`
  (`z5a0zc…`), así que Nix intentó construir la fachada y falló en cascada
  (`Cannot build attr-glibc.drv: Reason: 1 dependency failed` →
  `libacl-glibc` y `libacl-glibc-static`). No es incompatibilidad del paquete
  ni bug de reutilización: la publicación incluye los shards en el Release,
  pero **el deploy de Pages es parte del flujo y debe despacharse tras cada
  piloto antes del siguiente lote**.
- **Pages `50606513649` success** tras run 14: narinfo de `attr-glibc`
  responde 200 en `cache/repos/termux-glibc/x86_64`.
- **Run 15** `50606690964` **success** (glibc/x86_64, lote 25,
  `retry_failed=true`): seed `done=100`, `failed_kept=2`, `kept_from_prev=100`,
  `pending_estimate=356`; select incluye `libacl-glibc` y
  `libacl-glibc-static` primero y luego 23 nuevos; **25/25, 0 fallidos**,
  `new_paths=25`, `closure_paths=32`, `cache_nar_file_bytes=15926596`,
  `total_ms=27474` (prefetch 9606, realise 5604, sign-export 11831); publish
  base acumulada 49 → 74 narinfos, `narinfos_new=25`, `nars_new=25`, **shard
  4** con 25 NAR, inventario acumulado **74 paths**; catálogo **74 filas,
  pendientes 333**; export sha256 `d596585f…c91c3c`; `checkpoint-failed`
  vacío → `# sin fallidos`; 14 metadatos. Siguiente lote: `max_packages=50`
  (medido: 25 paquetes ≈ 27 s de build; el coste dominante es el setup de
  Actions ~2 min por run).
- **Run 16** `50607160051` **success** (glibc/x86_64, lote 50,
  Pages `50607000494` success antes): seed `done=125 kept_from_prev=125`;
  select `catalog 407 done 74 pending 333 batch 50`; **50/50**, 0 fallidos,
  `new_paths=50`, `closure_paths=61`, `cache_nar_file_bytes=31086524`,
  `total_ms=36769` (prefetch 11818, realise 6714, sign-export 16392); shard
  **5** con 50 NAR; inventario **124**; catálogo **124 filas, pendientes
  283**; export sha256 `a490143c…6144`; 12 metadatos.
- **Run 17** `50607597057` **success** (glibc/x86_64, lote 100,
  Pages `50607448419` success antes): select `done 124 pending 283 batch
  100`; **100/100**, 0 fallidos, `new_paths=100`, `closure_paths=129`,
  `cache_nar_file_bytes=49016460`, `total_ms=53641` (prefetch 18177, realise
  10908, sign-export 22618); shard **6** con 100 NAR; inventario **224**;
  catálogo **224 filas, pendientes 183**; export sha256 `6d15fa18…d338`;
  12 metadatos. Con 100 paquetes el build sigue en ~54 s: el cuello es el
  setup de Actions y el deploy de Pages, no la conversión.
- **Análisis TUR (excluidos 157, sin cambios de código todavía)**:
  `report.json` de TUR tiene 661 paquetes, 124 `broken_packages`, 157
  excluidos = 124 broken + 33 no-broken en cierre inverso. 115 de los 124
  broken tienen `unresolved_groups` (58 deps únicas ausentes; las principales
  son de x11: `sdl2` 37, `libxkbcommon` 22, `sdl2-mixer` 17, `electron43` 17,
  `sdl2-image` 17, `sdl2-compat` 14, `gtk3` 13, `sdl2-ttf` 13,
  `hicolor-icon-theme` 13, `xdg-utils` 12, `glew`/`glu` 10, `libevdev` 9,
  `sdl` 8, `gtk4`/`libadwaita` 5…). Los 9 broken sin deps ausentes son
  `flang-16`, `gcc-9..12`, `libllvm-16-static`, `python-scipy-static`,
  `rust-nightly-wasm32-unknown-unknown`, `wcslib-static`. El workflow convierte
  solo `termux-main,$src` y `repo-pilot.py plan` solo acepta dependencias de
  la fuente o de `termux-main` (cualquier otra fuente permitida por
  `repos.json` — p. ej. `termux-x11` para TUR — terminaría como missing y
  broken). Para incorporar deps x11 legítimas de TUR hace falta soporte de
  cierre multi-fuente en `plan`/publicación o convertir y publicar
  `termux-x11` como fuente previa y extender `depends_qualified`; queda como
  hito siguiente. Variantes TUR (`continuous`, `multilib`, `on-device`,
  `hacking`, `nightly`) están en `repos.json` con `sync=true`, sin gates en
  `pilots.json`; Pacman (`termux-pacman-*`) tiene `sync=false` (`cgct`
  `usable_on_device=false`) y requiere adaptador/decision de alcance.
- **Run 18** `50608132030` **success** (glibc/x86_64, lote final 183,
  Pages `50607942995` success antes): select `done 224 pending 183 batch
  183`; **183/183**, 0 fallidos, `new_paths=183`, `nars_new=183`, **shard 7**
  con 183 NAR, inventario acumulado **407 paths**, catálogo **407 filas,
  pendientes 0**, export sha256
  `ecaa75c6ec8725a294a1edf3cf74715bf982dfef7287cf1c063357f19da8dc18`, 12
  metadatos. Pages `50609630276` **success**.
- **glibc x86_64 CERRADO**: 407/407 paths publicados y firmados en shards
  1-7; 7 excluidos `broken` (`assimp-glibc-static`,
  `gcc-libs-dev-glibc32-static`, `libopus-glibc-static`,
  `libpam-glibc-static`, `libpulse-glibc`, `pulseaudio-glibc`,
  `spirv-llvm-translator-glibc-static`); plan sin `partial` sigue fallando
  cerrado por `libpulse-glibc`. Evidencia logs: `/tmp/opencode/glibcbatch1..7`
  (la descarga del artefacto del lote 183 falló por cuota de `/tmp`; el log
  del run sí está).

## Sesión 17 (2026-12-20) — TUR x86_64: colisiones TUR/main y primer lote

- **Run 19** `50609824216` (TUR/x86_64, `mode=full`, `partial=true`, lote 50,
  commit `874e11f`): `plan` **success** (`coverage`: upstream 662,
  convertidos 537, plan 504, main_deps 253, incompatibles 158, pendientes 0);
  `build` **failure** en *Manifiesto combinado del cierre*:
  `repo-pilot: colisión de nombres entre termux-tur y termux-main:
  'arpack-ng' (paquetes distintos)`.
- **Diagnóstico de colisiones**: 110 nombres comunes entre TUR (662) y main
  (3064) con paquetes distintos; dentro del cierre TUR (504) + cierre
  transitivo de main_deps (375 paths) hay **30 colisiones** (`arpack-ng`,
  `ca-certificates`, `ca-certificates-java`, `glib`, `gobject-introspection`,
  `libdav1d`, `libdrm`, `libffi`, `libixion`, `libkeyfinder`, `liblangtag`,
  `libpng`, `librevenge`, `libwebp`, `libwebrtc-audio-processing`, `libwpd`,
  `libxml2`, `libxml2-python`, `pcre2`, `python`, `python-brotli`,
  `python-numpy`, `python-pillow`, `python-pycryptodomex`, `python-scipy`,
  `qrupdate-ng`, `suitesparse`, `sundials`, `termux-tools`,
  `vulkan-loader-generic`). `depends` y `depends_qualified` están alineados
  1:1 en ambos manifiestos (TUR califica `termux-tur/...` o
  `termux-main/...`; main solo `termux-main/...`).
- **Fix `509045c`** (`scripts/repo-pilot.py`, `scripts/build-catalog.sh`,
  `tests/test_repo_pilot.py`): en `build_manifest`, cuando la fuente y main
  tienen el mismo nombre con paquetes distintos, la fuente conserva la clave
  simple y main viaja como `termux-main/<nombre>`; `depends` se reescribe con
  `depends_qualified` (falla cerrado si falta/está desalineado o si un repo
  calificado no es la fuente/main); el reporte incluye `collisions`. Las
  identidades no cambian (`gen-flake.reconstruct` usa `pname`/versión/sha256).
  En `build-catalog.sh`, el registro de dependencias realizadas busca por
  identidad `pname+versión+sha256` (no por clave simple), de modo que una
  dependencia de main calificada o nueva por deriva del índice se anota con
  su clave correcta. Tests: 61 OK (`test_repo_pilot`,
  `test_pilot_checkpoint`, `test_catalog_checkpoint`, `test_gen_batch_nix`).
  Validación local con catálogo TUR real: manifiesto 879 claves (504+375, 30
  calificadas), 0 deps ausentes; `gen-batch-nix` sobre
  `gobject-introspection` (cierre 23, 20 fachadas) y `pilot-checkpoint seed`
  con inventario de main (334 sembradas) sin errores.
- **Nota de deriva de main (2026-12-20 08:42 UTC)**: el índice vivo de
  `termux-main` ya actualizó `python` a 3.14.11 (y reconstruyó `glib`
  2.90.3 con ese python), mientras el inventario firmado de
  `catalog-cache` es de 06:21 UTC; 41 paths del cierre de main no están aún
  en la caché de main. `seed` los deja pendientes, `gen-batch-nix` los
  construye como derivaciones reales y `filter-cache` los conserva en la
  caché/inventario de la fuente mientras no estén en el inventario de main
  (cuando main los publique, se excluyen y los respalda su inventario).
- **Run 20** `50610596671` (commit `509045c`, TUR/x86_64,
  `partial=true`, `max_packages=50`) **failure en build** (10:02:34 UTC):
  seed OK (`done=336 pending_estimate=543`), select 504/2/502 lote 50,
  prefetch 48/50 OK (1.84 GB) pero falló cerrado en dos `.deb`:
  `termux-ca-certificates-1_2025.09.09-all.deb` y
  `termux-ca-certificates-java-1_2025.09.09-all.deb` con HTTP 404
  (`https://tur.kcubeterm.com/pool/tur/ca-certificates_1:2025.09.09_all.deb`).
- **Diagnóstico run 20**: el host TUR redirige a assets del Release `0.1` de
  `termux-user-repository/dists`; `arpack-ng` (también con época) existe
  (200) pero el Release `0.1` no tiene ningún asset `ca-certificates*`
  (404 verificado con la API de releases). Es deriva/roto upstream, no un
  bug de URL/época. Cierre inverso dentro del plan TUR: solo
  `ca-certificates-java` depende de `ca-certificates` (el resto usa el de
  main). **Fix de datos**: añadidos ambos a `known_bad` de TUR (ligados a
  versión `1:2025.09.09` y sha256 del índice) en `sources/pilots.json`.
  Plan local con catálogo TUR real: closure **488**, main_deps 244,
  excluidos 174, 0 pendientes.
- **Run 21** `50611128333` **success** (commit `f0f1aa4`, TUR/x86_64,
  `partial=true`, lote 50, índice TUR nuevo `25af71f…` con deriva respecto
  al de 10:04): seed `done=332 pending_estimate=527 manifest_packages=859`;
  plan closure 488, main_deps 244, excluidos 174; prefetch **50/50**
  (`1804393576` bytes, 126.7s, 4 jobs); instanciar `actual=234 batch=50
  closure=249 facades=15`; construir **50/50, 0 fallidos** (50 TUR + 15 deps
  de main por deriva = 65 paths nuevos); export/firma de 234 paths
  (~21.5 min por xz de `0ad-data` 1.45 GB); catálogo **52 filas,
  pendientes 436**, export sha256
  `178eb14fc4ed54552cd682b9a3a906116d514d00bdefb9a9c4051150a9d6254d`;
  flake tar sha256 `0bea7516…a77d`; publish filtró 169 deps de main
  (663.7 MB) y conservó 65 propios (1.83 GB), **shard 1** (`nar-pilot-termux-tur-x86_64-1`,
  65 NAR), inventario **67 paths**, `narinfos_new=65`, `nars_new=65`,
  14 metadatos. Pages `50614355219` **success**; narinfos nuevos
  (`w72vm9y…` astrometry.net-data-basic, `wcqj0vy…` 0ad-data) responden
  **200** en `cache/repos/termux-tur/x86_64/`.
- **Nota de rendimiento TUR**: el lote 1 tardó ~32 min total; el coste
  dominante fue la exportación/compresión xz del NAR de `0ad-data`
  (~21.5 min). Próximos lotes: 100 paquetes para amortizar setup/Pages,
  vigilando paquetes de datos grandes (`flare-data`, `hedgewars-data`, etc.).
- **Run 22** `50614630043` **failure en build** (40 s, commit `6aab8e5`,
  TUR/x86_64, `partial=true`, lote 100): seed OK (`done=397
  kept_from_prev=397 pending_estimate=462`); prefetch **99/100** (1.19 GB,
  13.8 s) y falló cerrado por `hash mismatch` en
  `termux-glib-cross-2.80.5-1-all.deb`: el índice declara
  `416e34db…1eefa6` y el `.deb` real hashea `7c865656…fc4fb29` (deriva
  upstream verificada, igual que `agg`). No hay dependientes de `glib-cross`
  en el cierre TUR x86_64. **Fix de datos**: `glib-cross` añadido a
  `known_bad` de TUR (`sources/pilots.json`); plan local: closure **487**,
  main_deps 244, excluidos 175.
- **Run 23** `50614797340` **success** (~15 min, commit `802c7b2`,
  TUR/x86_64, `partial=true`, lote 100): índices TUR snapshot
  `de408d64…` (size 333595); manifiesto combinado 858 paquetes sha
  `f195181b…`; seed `done=397 kept_from_prev=397 pending_estimate=462`;
  select `catalogo=487 hechos=52 pendientes=435 lote=100`; prefetch
  **100/100** (`1189128084` bytes, 22.6 s, 4 jobs); instanciar
  `actual=318 batch=100 closure=318 facades=0`; construir **100/100,
  0 fallidos**; checkpoint `+218 deps del cierre` → 498 entradas (318
  nuevas); lote listo **307 paths nuevos**; export/firma ~8 min;
  catálogo **152 filas, pendientes 335**, export sha256
  `972a80002e9b3453a373d9d063423550d0b1e7a90a806a9dd75c07b579ceb1cf`;
  flake tar sha256 `b8c59d55…2c82`; publish filtró **206 deps de main**
  (373.9 MB) y conservó **101 propios** (1.184 GB); **shard 2**
  (`nar-pilot-termux-tur-x86_64-2`, 101 NAR); inventario acumulado
  **168 paths**; `narinfos_total=168`, `narinfos_new=101`, `nars_new=101`;
  12 metadatos. Pages `50616387889` **success**; narinfos nuevos
  `mciysayls1gvphc48sad404f4f0qdrbs` (dlib) y
  `4r3fv5cz1w6c804jgmwpw81r75xfvjh0` (aptitude) responden **200**, con
  URL a shard 2 y NAR 206.
- **Nota de rendimiento TUR**: el lote 1 tardó ~32 min total; el lote 2
  (100 paquetes, 1.19 GB de `.deb`) ~15 min. Se mantiene lote de 100.
- **Run 24** `50616719285` **success** (~17 min, TUR/x86_64,
  `partial=true`, lote 100): seed `done=498 kept_from_prev=498
  pending_estimate=360`; select `catalogo=487 hechos=152 pendientes=335
  lote=100`; prefetch **100/100** (`1465840032` bytes, 24.9 s, 4 jobs);
  instanciar `actual=210 batch=100 closure=211 facades=1`; construir
  **100/100, 0 fallidos**; checkpoint `+111 deps del cierre` → 601
  entradas (211 nuevas); lote listo **205 paths nuevos**; export/firma
  ~10.5 min; catálogo **252 filas, pendientes 235**, export sha256
  `07a1a3fdbbc2fd703bd3851d6fcc10be28862a9bcc526e8af2919a7333bb0711`;
  flake tar sha256 `b0a4a3e1…f468`; publish filtró **102 deps de main**
  (107.7 MB) y conservó **103 propios** (1.458 GB); **shard 3**
  (`nar-pilot-termux-tur-x86_64-3`, 103 NAR); inventario acumulado
  **271 paths**; `narinfos_new=103`, `nars_new=103`; 12 metadatos.
  Pages `50618423596` **success**; narinfos `2ynnmmw…` (gcc-13) y
  `zqdirsw4…` (gcc-16) responden **200** con URL a shard 3 y NAR 206.
- **Run 25** `50618617128` **success** (~16 min, TUR/x86_64,
  `partial=true`, lote 100): select `catalogo=487 hechos=252
  pendientes=235 lote=100`; prefetch **100/100** (`1540173696` bytes,
  24.1 s, 4 jobs); instanciar `actual=302 batch=100 closure=304
  facades=2`; construir **100/100, 0 fallidos**; checkpoint `+204 deps
  del cierre` → 711 entradas (304 nuevas); lote listo **294 paths
  nuevos**; export/firma ~9.7 min; catálogo **352 filas, pendientes
  135**, export sha256
  `6c0416f41d49645da632690bf270c36faf824e41b82dd70d76579108a4c06534`;
  flake tar sha256 `2d52f2cd…22b7`; publish filtró **184 deps de main**
  (235.9 MB) y conservó **110 propios** (1.554 GB); **shard 4**
  (`nar-pilot-termux-tur-x86_64-4`, 110 NAR); inventario acumulado
  **381 paths**; `narinfos_new=110`, `nars_new=110`; 12 metadatos.
  Pages `50620259965` **success**; narinfos `0a29i4mg…` (nodejs-22) y
  `fp4f9l41…` (nodejs-18) responden **200** con URL a shard 4 y NAR 206.
- **Run 26** `50620452800` **success** (~27 min, TUR/x86_64,
  `partial=true`, lote 100): select `catalogo=487 hechos=352
  pendientes=135 lote=100`; prefetch **100/100** (`2642620744` bytes,
  37.4 s, 4 jobs); instanciar `actual=349 batch=100 closure=351
  facades=2`; construir **100/100, 0 fallidos**; checkpoint `+251 deps
  del cierre` → 819 entradas (351 nuevas); lote listo **333 paths
  nuevos**; export/firma ~16.7 min; catálogo **452 filas, pendientes
  35**, export sha256
  `f4ac19c21caf96fdb5dc11b12e08fea754feda08cf11af75e7b806ea9d8c367e`;
  flake tar sha256 `dd9dcd20…d8e4`; publish filtró **225 deps de main**
  (416.9 MB) y conservó **108 propios** (2.636 GB); **shard 5**
  (`nar-pilot-termux-tur-x86_64-5`, 108 NAR); inventario acumulado
  **489 paths**; `narinfos_new=108`, `nars_new=108`; 12 metadatos.
  Pages `50623242539` **success**; narinfos `b755kgry…` (hare) y
  `jnfv2lsc…` (python-seledroid) responden **200** con URL a shard 5 y
  NAR 206.
- **Run 27** `50623435125` **success** (~18 min, TUR/x86_64,
  `partial=true`, lote 35): índice TUR volvió a derivar (snapshot
  `1beace7f…`, upstream_index_sha256 `da52a6c7…`; seed `done=819
  pending_estimate=39 manifest_packages=858`); select `catalogo=487
  hechos=452 pendientes=35 lote=35`; prefetch **35/35** (`3473244308`
  bytes, 21.9 s, 4 jobs); instanciar `actual=201 batch=35 closure=203
  facades=2`; construir **35/35, 0 fallidos**; checkpoint `+168 deps del
  cierre` → 858 entradas (203 nuevas); lote listo **185 paths nuevos**;
  export/firma ~9.7 min; catálogo **487 filas, pendientes 0**, export
  sha256 `bd232494b0812ba29d188d3a663fc717da77c28ebdf5030a40f67a7deda65f56`;
  flake tar sha256 `c66f2c27…1797`; publish filtró **146 deps de main**
  (119.2 MB) y conservó **39 propios** (3.519 GB); **shard 6**
  (`nar-pilot-termux-tur-x86_64-6`, 39 NAR); inventario acumulado
  **528 paths**; `narinfos_new=39`, `nars_new=39`; 12 metadatos.
  Pages `50625362293` **success**; narinfos `xgjnp6j2…` (nerd-fonts) y
  `qxmwyyrj…` (topiary) responden **200** con URL a shard 6 y NAR 206.
- **TUR x86_64 cerrado**: 487/487 filas del cierre, pendientes 0,
  inventario 528 paths, shards 1-6, manifiesto `5250189b…` (858 paquetes).
  Queda pendiente la pasada de idempotencia (run 28) y verificación
  completa de narinfos/NAR del catálogo.
- **Run 28** `50625557785` **success** (~8 min, TUR/x86_64): NO fue pasada
  sin cambios: el índice de main derivó (`38d2f580…`→`e050f2d9…`) y el
  manifiesto combinado cambió (`5250189b…`→`573ee075…`); seed `done=795
  dropped_prev=63 pending_estimate=63`; select `catalogo=487 hechos=448
  pendientes=39 lote=39` (39 paquetes TUR cuyas deps de main cambiaron de
  identidad); prefetch 39/39; construir **39/39, 0 fallidos**; lote listo
  **297 paths nuevos**; catálogo 487 filas/pendientes 0, export sha256
  `03d72e092330a59483ff8764175aafd4cd1a3ee1c972a1b61c1c00e429cb4cdc`;
  publish conservó 63 propios y **shard 7** (`nar-pilot-termux-tur-x86_64-7`,
  63 NAR); inventario acumulado **591 paths**; `narinfos_new=63`,
  `nars_new=63`. Pages `50626424197` **success**; narinfos `yrdmzqzn…`
  (3dstool), `wmdlii78…` (aptitude), `9sc6a7ja…` (ansiweather) responden
  200 vía shard 7 y NAR 206. **Lección**: con índices vivos, la
  idempotencia exige que main y TUR no deriven entre runs.
- **Run 29** `50626654964` **success** (~1.5 min, TUR/x86_64,
  idempotencia): mismos snapshots (main `e050f2d9…`, TUR `1beace7f…`) y
  manifiesto `573ee075…`; seed `done=858 dropped_prev=0
  pending_estimate=0`; select `catalogo=487 hechos=487 pendientes=0
  lote=0`; `nada pendiente: el checkpoint está al día`; catálogo 487
  filas/pendientes 0 con export sha256 idéntico
  `03d72e09…`; `lote sin narinfos nuevos: no se recomprime ni sube
  ningún NAR`; publish `publicación sin cambios` (solo 3 metadatos
  actualizados, 11 sin cambios). **Idempotencia verificada**.
- **x11 x86_64**: plan local (índices vivos, `--full --partial`):
  cierre 1198, main_deps 572, excluidos 2
  (`cinnamon-settings-daemon-static`, `ghostty-static`), snapshot
  `4c4c409d…`. Lote inicial 50.
- **Run 1 x11** `50626917874` **success** (~7 min, commit `9ce9efb`,
  x11/x86_64, `partial=true`, lote 50): snapshot main `e050f2d9…`, x11
  `4c4c409d…`, manifiesto `96e1bde7…` (1894 claves); seed `done=536
  pending_estimate=1358`; select `catalogo=1198 hechos=2 pendientes=1196
  lote=50`; prefetch **50/50** (`112401408` bytes, 17.7 s, 4 jobs);
  instanciar `actual=251 batch=50 closure=267 facades=16`; construir
  **50/50, 0 fallidos**; checkpoint `+217 deps del cierre` → 626 entradas
  (267 nuevas); lote listo **251 paths nuevos**; export/firma ~2.5 min;
  catálogo **52 filas, pendientes 1146**, export sha256
  `d5451d5fb769959bcd8587be56a68eebd31970e3fd71d5157d0d40e5fc974ea5`;
  flake tar sha256 `e9d2404f…2a24`; publish filtró **161 deps de main**
  (187.8 MB) y conservó **90 propios** (173.9 MB); **shard 1 x11**
  (`nar-pilot-termux-x11-x86_64-1`, 90 NAR); inventario acumulado 92
  paths; `narinfos_new=90`, `nars_new=90`; 14 metadatos. Pages
  `50627605337` falló por error transitorio de GitHub Pages
  (`Deployment failed, try again later`; artefacto 127 MB subido OK);
  reintento `50627796810` **success**; narinfos `lzwhg9nb…` (1oom) y
  `xw2g0qc3…` (alacritty) responden **200** con URL a shard 1 y NAR 206.
- **Run 2 x11** `50627965338` **success** (~7 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=52
  pendientes=1146 lote=100`; prefetch **100/100** (`410468912` bytes,
  21.0 s, 4 jobs); instanciar `actual=290 batch=100 closure=292
  facades=2`; construir **100/100, 0 fallidos**; checkpoint `+192 deps
  del cierre` → 728 entradas; lote listo **262 paths nuevos**; export
  ~2.7 min; catálogo **152 filas, pendientes 1046**, export sha256
  `b042a4ee53f38008e0533133daf852beb5b1c7979f22115a7e047ae047a1ff8e`;
  flake tar sha256 `de05796d…1ce8`; publish filtró 160 deps de main
  (96.3 MB), conservó 102 propios (408.1 MB); **shard 2 x11**
  (`nar-pilot-termux-x11-x86_64-2`, 102 NAR); inventario 194 paths;
  `narinfos_new=102`, `nars_new=102`; 12 metadatos. Pages
  `50628627964` **success**; narinfos `44p9f8an…` (adwaita-icon-theme) y
  `c8gx5ghc…` (dmenu) responden **200** vía shard 2 y NAR 206.
- **Run 3 x11** `50628814210` **success** (~10 min, x11/x86_64,
  `partial=true`, lote 100): prefetch 100/100 (`899613500` bytes, 29.9 s);
  instanciar `actual=370 batch=100 closure=375 facades=5`; construir
  **100/100, 0 fallidos**; checkpoint `+275 deps` → 848 entradas; lote
  listo **328 paths nuevos**; catálogo **252 filas, pendientes 946**,
  export sha256
  `fe78a2ab21544ba3419b5c2549eb0754619bb4e64f81204b953cc9125ed8a441`;
  flake `8c8b275d…4f71`; publish filtró 208 deps main (199.5 MB), conservó
  120 propios (916.2 MB); **shard 3 x11** (`nar-pilot-termux-x11-x86_64-3`,
  120 NAR); inventario 314 paths; `narinfos_new=120`, `nars_new=120`;
  12 metadatos. Pages `50629912649` **success**; narinfos `a0d8kfmr…`
  (2bwm) y `lwp9na53…` (gtk2) responden **200** vía shard 3 y NAR 206.
- **Run 4 x11** `50630150522` **success** (~17 min, x11/x86_64,
  `partial=true`, lote 100): main derivó a snapshot `4193655b…`
  (manifiesto `f6cdf19e…`; x11 sigue `4c4c409d…`); seed `done=848
  dropped_prev=0`; select `catalogo=1198 hechos=252 pendientes=946
  lote=100`; prefetch **100/100** (`967444604` bytes, 50.1 s, 4 jobs);
  instanciar `actual=436 batch=100 closure=446 facades=10`; construir
  **100/100, 0 fallidos**; checkpoint `+346 deps` → 972 entradas; lote
  listo **363 paths nuevos**; catálogo **352 filas, pendientes 846**,
  export sha256
  `a45e6ab8cd065ebf230d580c7f1ad3648ce213444f518f622cbea1563bc11b1a`;
  flake `f14f23e2…328f`; publish filtró 239 deps main (355.7 MB),
  conservó 124 propios (988.4 MB); **shard 4 x11**
  (`nar-pilot-termux-x11-x86_64-4`, 124 NAR); inventario 438 paths;
  `narinfos_new=124`, `nars_new=124`; 12 metadatos. Pages
  `50632020507` **success**; narinfos `08s1mr8b…` (abiword) y
  `1fvviklp…` (awesome) responden **200** vía shard 4 y NAR 206.
- **Run 5 x11** `50632254481` **success** (~8 min, x11/x86_64,
  `partial=true`, lote 100): main estable `4193655b…` (manifiesto
  `f6cdf19e…`); select `catalogo=1198 hechos=352 pendientes=846
  lote=100`; prefetch 100/100 (`163434568` bytes, 28.5 s); instanciar
  `actual=443 batch=100 closure=452 facades=9`; construir **100/100, 0
  fallidos**; checkpoint `+352 deps` → 1083 entradas; lote listo **348
  paths nuevos**; catálogo **452 filas, pendientes 746**, export sha256
  `0595f26b63886016fd2a5cb7bde3bb7266ebea80b80204f8e559d56823e5b025`;
  flake `9a99806d…d7b7`; publish filtró 237 deps main (153.6 MB),
  conservó 111 propios (170.2 MB); **shard 5 x11**
  (`nar-pilot-termux-x11-x86_64-5`, 111 NAR); inventario 549 paths;
  `narinfos_new=111`, `nars_new=111`; 12 metadatos. Pages
  `50633132596` **success**; narinfos `mbq9bisb…` (amberol) e
  `i507xbma…` (caja) responden **200** vía shard 5 y NAR 206.
- **Run 6 x11** `50633366575` **success** (~11 min, x11/x86_64,
  `partial=true`, lote 100): main `4193655b…` estable; select
  `catalogo=1198 hechos=452 pendientes=746 lote=100`; prefetch 100/100
  (`346570440` bytes, 30.5 s); instanciar `actual=496 batch=100
  closure=511 facades=15`; construir **100/100, 0 fallidos**; checkpoint
  `+411 deps` → 1204 entradas; lote listo **381 paths nuevos**; catálogo
  **552 filas, pendientes 646**, export sha256
  `632c33994c686550bdbe6c3c5f8a44ed94542096861407ecfdfdf87845345507`;
  flake `3331ed5c…3690`; publish filtró 260 deps main (188.2 MB),
  conservó 121 propios (372.0 MB); **shard 6 x11**
  (`nar-pilot-termux-x11-x86_64-6`, 121 NAR); inventario 670 paths;
  `narinfos_new=121`, `nars_new=121`; 12 metadatos. Pages
  `50634579082` **success**; narinfos `q6zz2bz3…` (celluloid) y
  `d2i7jzvz…` (chocolate-doom) responden **200** vía shard 6 y NAR 206.
- **Run 7 x11** `50634831756` **success** (~11 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=552
  pendientes=646 lote=100`; prefetch 100/100 (`221261664` bytes, 31.7 s);
  instanciar `actual=483 batch=100 closure=494 facades=11`; construir
  **100/100, 0 fallidos**; checkpoint `+394 deps` → 1308 entradas; lote
  listo **349 paths nuevos**; catálogo **652 filas, pendientes 546**,
  export sha256
  `7d2f66694bf5c2816e233c0b0b12ae3f70e9d3b33ec9ef0138805b693a3e348c`;
  flake `661c3b05…4493`; publish filtró 245 deps main (183.4 MB),
  conservó 104 propios (224.2 MB); **shard 7 x11**
  (`nar-pilot-termux-x11-x86_64-7`, 104 NAR); inventario 774 paths;
  `narinfos_new=104`, `nars_new=104`; 12 metadatos. Pages
  `50635978134` quedó en cola ~6 min y luego **success**; narinfos
  `58bzivaq…` (aterm) y `x9j8walf…` (atril) responden **200** vía shard
  7 y NAR 206.
- **Run 8 x11** `50636899955` **success** (~14 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=652
  pendientes=546 lote=100`; prefetch 100/100 (`605143636` bytes, 38.6 s);
  instanciar `actual=589 batch=100 closure=606 facades=17`; construir
  **100/100, 0 fallidos**; checkpoint `+506 deps` → 1419 entradas; lote
  listo **417 paths nuevos**; catálogo **752 filas, pendientes 446**,
  export sha256
  `89fa938624b412d663c7b0f7f24952c89ad21757fa4fc091d910609a683144c5`;
  flake `99ff07c9…47b5`; publish filtró 306 deps main (227.1 MB),
  conservó 111 propios (613.2 MB); **shard 8 x11**
  (`nar-pilot-termux-x11-x86_64-8`, 111 NAR); inventario 885 paths;
  `narinfos_new=111`, `nars_new=111`; 12 metadatos. Pages
  `50638434065` **success**; narinfos `3xm0g47j…` (cinnamon-session) y
  `abqsscvz…` (drawio) responden **200** vía shard 8 y NAR 206.
- **Run 9 x11** `50638632095` **success** (~6 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=752
  pendientes=446 lote=100`; prefetch 100/100 (`123452412` bytes, 16.0 s);
  instanciar `actual=377 batch=100 closure=384 facades=7`; construir
  **100/100, 0 fallidos**; checkpoint `+284 deps` → 1522 entradas; lote
  listo **302 paths nuevos**; catálogo **852 filas, pendientes 346**,
  export sha256
  `cccb7baf4efa162f8e9e158da7d23240bb477ce13271dffdd1e577af71ed0cd4`;
  flake `8a0ebf58…3d43`; publish filtró 199 deps main (140.6 MB),
  conservó 103 propios (130.0 MB); **shard 9 x11**
  (`nar-pilot-termux-x11-x86_64-9`, 103 NAR); inventario 988 paths;
  `narinfos_new=103`, `nars_new=103`; 12 metadatos. Pages
  `50639283172` **success**; narinfos `gzmk7frv…`
  (accessibility-inspector) y `5jswi7xm…` (alligator) responden **200**
  vía shard 9 y NAR 206.
- **Run 10 x11** `50639518509` **success** (~11.5 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=852
  pendientes=346 lote=100`; prefetch 100/100 (`343438844` bytes, 37.7 s);
  instanciar `actual=545 batch=100 closure=554 facades=9`; construir
  **100/100, 0 fallidos**; checkpoint `+454 deps` → 1625 entradas; lote
  listo **389 paths nuevos**; catálogo **952 filas, pendientes 246**,
  export sha256
  `1a6fac2876061545725b89d425bad134aecdcea7efb271b86953f2de036f449d`;
  flake `12202f70…5b63`; publish filtró 286 deps main (404.8 MB),
  conservó 103 propios (354.7 MB); **shard 10 x11**
  (`nar-pilot-termux-x11-x86_64-10`, 103 NAR); inventario 1091 paths;
  `narinfos_new=103`, `nars_new=103`; 12 metadatos. Pages
  `50640715939` **success**; narinfos `02wk3g6p…` (analitza) y
  `jp9407kx…` (ark) responden **200** vía shard 10 y NAR 206.
- **Run 11 x11** `50640978692` **success** (~13 min, x11/x86_64,
  `partial=true`, lote 100): select `catalogo=1198 hechos=952
  pendientes=246 lote=100`; prefetch 100/100 (`519373812` bytes, 26.6 s);
  instanciar `actual=647 batch=100 closure=657 facades=10`; construir
  **100/100, 0 fallidos**; checkpoint `+557 deps` → 1737 entradas; lote
  listo **426 paths nuevos**; catálogo **1052 filas, pendientes 146**,
  export sha256
  `ac703893b89f259734f14a065acc51c7a15cfc4ab229af11941a9081e8c893d7`;
  flake `2afa4228…78fa`; publish filtró 314 deps main (303.6 MB),
  conservó 112 propios (565.8 MB); **shard 11 x11**
  (`nar-pilot-termux-x11-x86_64-11`, 112 NAR); inventario 1203 paths;
  `narinfos_new=112`, `nars_new=112`; 12 metadatos. Pages
  `50642407790` **success**; narinfos `8mri0xg1…` (albert) y
  `5vxl7yys…` (angelfish) responden **200** vía shard 11 y NAR 206.
- **Run 12 x11** `50642715291` **success** pero lote construido **0/100
  (fallidos 100)**: causa raíz **infra transitoria de GitHub Pages**
  (HTTP 429 `Too Many Requests` y 503 "Unicorn" al descargar narinfos de
  la caché; Nix deshabilitó la caché por 60 s y fallaron los 100). No es
  defecto de paquetes: el lote quedó intacto (catálogo 1052 filas,
  pendientes 146, 0 NAR nuevos, 5 metadatos sin cambios, inventario 1203).
  Pages `50643268634` success. **Reintentar el mismo lote**.
- **Run 13 x11** `50643593398` **success** (~11 min, x11/x86_64,
  `partial=true`, lote 46; reintento tras 429): seed `done=1737
  failed_kept=100 pending_estimate=57`; select `catalogo=1198
  hechos=1152 pendientes=46 lote=46` (el select con `retry_failed=false`
  no reintenta los 100 fallidos); prefetch 46/46 (`311118708` bytes,
  16.9 s); instanciar `actual=716 batch=46 closure=737 facades=21`;
  construir **46/46, 0 fallidos**; `these 74 derivations will be built`
  (46 + deps/fachadas); checkpoint 1812 entradas (737 nuevas); lote
  listo **367 paths nuevos**; catálogo **1124 filas, pendientes 74**
  (26 de los 100 fallidos del 429 quedaron resueltos en el cierre; los
  74 restantes quedan en `checkpoint-failed`), export sha256
  `db49374e9ca6b97a48c4ad34000c1ed200014de6b731483ad142522ac73a1c0b`;
  flake `7324a6aa…2603`; publish filtró 292 deps main (213.1 MB),
  conservó 75 propios (345.4 MB); **shard 12 x11**
  (`nar-pilot-termux-x11-x86_64-12`, 75 NAR); inventario 1278 paths;
  `narinfos_new=75`, `nars_new=75`; 14 metadatos. Pages
  `50644915046` **success**; narinfos `gwjnvf1s…`
  (plasma-browser-integration) y `f5rn7bv5…` (zen-browser) responden
  **200** vía shard 12 y NAR 206.
- **Run 14 x11** `50645147141` **success** (~18 min, x11/x86_64,
  `partial=true`, `retry_failed=true`, lote 74): seed `done=1812
  failed_kept=74 pending_estimate=74`; select `catalogo=1198 hechos=1124
  pendientes=74 lote=74`; prefetch 74/74 (`525953240` bytes, 39.5 s);
  instanciar `actual=825 batch=74 closure=841 facades=16`; construir
  **74/74, 0 fallidos** (`fallidos: 0`); checkpoint `+767 deps` → 1894
  entradas (841 nuevas); lote listo **446 paths nuevos**; catálogo
  **1198 filas, pendientes 0**, export sha256
  `6bfa086d4cf92d34dac2be0e112c0171becdb45ec07d9b486d3a96de6367232e`;
  flake `24647f9e…6839`; publish filtró 364 deps main (424.3 MB),
  conservó 82 propios (525.1 MB); **shard 13 x11**
  (`nar-pilot-termux-x11-x86_64-13`, 82 NAR); inventario 1360 paths;
  `narinfos_new=82`, `nars_new=82`; 14 metadatos. Pages
  `50647075333` **success**; narinfos `aldgfr6h…`
  (akonadi-calendar-tools) y `mxyaprhx…` (akregator) responden **200**
  vía shard 13 y NAR 206. **x11 x86_64 CERRADO 1198/1198**.
- **Run 15 x11** `50647315652` **success** (~1.5 min, idempotencia):
  mismos índices (main `4193655b…`, x11 `4c4c409d…`, manifiesto
  `f6cdf19e…`); select `catalogo=1198 hechos=1198 pendientes=0 lote=0`;
  `nada pendiente: el checkpoint está al día`; catálogo 1198 filas,
  pendientes 0, export sha256 idéntico
  `6bfa086d…6367232e`; flake `24647f9e…6839` idéntico; `lote sin
  narinfos nuevos: no se recomprime ni sube ningún NAR`; publicación
  sin cambios (3 metadatos, 10 si cambios). **Idempotencia x11
  verificada**.
- **Verificación completa x11 x86_64**: catálogo firmado descargado y
  firma ed25519 verificada con `keys/catalog-metadata.pub.pem` (sha256
  `6bfa086d…63232e`); inventario 1360 paths; verificación HTTP de los
  **1360/1360** narinfos (200) y NAR (Range 0-0, 206/200) contra Pages
  con 0 fallos; las 1198 filas del catálogo están todas en el
  inventario.
- **Siguiente**: aarch64 por fuente (empezar por root, luego glibc, TUR
  y x11).

## Aarch64 por fuente — root aarch64

- Plan local de índices vivos (`--full --partial`): cierre **96**,
  main_deps 83, excluidos 3 por `broken` upstream (`libinput`,
  `showmethekey`, `veracrypt`), snapshot root `de59ff79…`.
- **Run 1 root/aarch64** `50647996479` **failure en build** (publish
  skipped; 50/50 construidos, 0 fallidos, export 50 filas, pendientes
  46): el guard del workflow falló con `quedan 12 narinfos nuevos sin
  firma termux-catalog`. Causa raíz: sin inventario remoto (primera
  publicación) no hay `--remote-inventory`, así que `nix copy --to
  file://out/cache` es recursivo y exporta los 147 paths del cierre,
  pero `nix store sign` solo firmaba los 50 outputs (`new_paths`); las
  12 dependencias de main construidas localmente en el runner (python,
  glib, libpcsclite, pcscd, libnghttp3, libngtcp2, libcurl, curl,
  termux-tools, bash, python-pip, bash-completion) llegaron a la caché
  sin firma.
- **Fix (commit siguiente)**: en `scripts/build-catalog.sh`, sin
  `remote_inventory` se define `sign_paths` con todo `requisites.txt`,
  se firma (`nix store sign ... "${sign_paths[@]}"`) y se verifica el
  cierre completo; con `remote_inventory` se mantiene `sign_paths=new_paths`
  y `--no-recursive`. Test estático en `tests/test_build_catalog.py`
  (`test_firma_cierre_completo_sin_inventario_remoto`); `bash -n` y 60
  tests (`test_build_catalog`, `test_filter_cache`, `test_repo_pilot`,
  `test_pilot_checkpoint`) OK.
- **Nota `inventory-aarch64.json`**: solo existe `inventory-x86_64.json`
  (y `.sig`) en `catalog-cache`; `narinfo-index-aarch64.tar.gz` y los
  `catalog-cache-aarch64-*` sí están (state aarch64: 75 tars procesados,
  0 pendientes). Sin inventario firmado de main aarch64, `seed` no
  respalda deps de main y publish no las filtra: el primer publish de
  root aarch64 incluirá en la caché/inventario de la fuente los 147
  paths firmados (incluidas deps main); se autorepara cuando exista
  inventario de main. No bloquea el lote.
- **Run 2 root/aarch64** `50649239393` **success** (~5 min) con el fix
  `059d9a5`: `catalogo=96 hechos=0 pendientes=96 lote=50`; 50/50
  construidos, 0 fallidos; checkpoint 147 entradas; `caché nueva
  firmada: 147 narinfos`; export 50 filas/pendientes 46, sha256
  `f3989565…`; flake `cae34d17…`; publish sin inventario main (aviso,
  no filtra): 147 narinfos/NAR nuevos en shard 1
  (`nar-pilot-termux-root-aarch64-1`), inventario 147 paths, 14
  metadatos. Pages `50649871788` **success**; `arp-scan`
  (`xpf8nf21…`) narinfo 200 con `Sig: termux-catalog` y NAR Range 206.
- **Run 3 root/aarch64** `50650113768` **success** (~3.5 min):
  `catalogo=96 hechos=50 pendientes=46 lote=46`; 46/46 construidos, 0
  fallidos; checkpoint 260 entradas (172 nuevas); `firma y exportación
  (113 paths)`, 113 narinfos firmados; export **96 filas/pendientes 0**,
  sha256 `01f862e0…`; manifest sha256 `c37296a6…`; flake
  `31fef694…`; publish 113 NAR nuevos en shard 2, inventario **260
  paths**, 12 metadatos. Pages `50650577926` **success**; `wush`
  (`3agkxs76…`) narinfo 200 firmado, NAR shard 2 Range 206.
- **Run 4 root/aarch64** `50650886168` **success** (idempotencia):
  `catalogo=96 hechos=96 pendientes=0 lote=0`, `nada pendiente: el
  checkpoint está al día`, 0 narinfos/NAR nuevos, `3 metadatos`; export
  `01f862e0…`, manifest `c37296a6…` y flake `31fef694…` idénticos.
- **Verificación completa root/aarch64**: firmas ed25519 del catálogo
  (96 filas) e inventario (260 paths) OK; 260/260 narinfos 200 + NAR
  Range 206/200, 0 fallos; 96/96 filas presentes en el inventario.
  **Root aarch64 CERRADO 96/96**.

## Aarch64 por fuente — glibc aarch64

- Plan local de índices vivos (`--full --partial`): upstream 415,
  convertidos 409, cierre **408**, main_deps 2, excluidos 7 (6 broken:
  `assimp-glibc-static`, `gcc-libs-dev-glibc32-static`,
  `libopus-glibc-static`, `libpam-glibc-static`, `libpulse-glibc`,
  `spirv-llvm-translator-glibc-static`; cierre inverso incluye
  `pulseaudio-glibc`), snapshot glibc `d609fa29…`, main `2ac2c12c…`.
- **Runs glibc/aarch64**:
  - Run 1 `50651129373` **success** (lote 15): 15/15, export 15
    filas/pendientes 393, sha `570135cd…`, flake `8f7aec3f…`, shard 1
    con 15 NAR, inventario 15 paths. Pages `50651398308` success;
    `ca-certificates-glibc` 200/206.
  - Run 2 `50651604375` **success** (lote 25): 25/25, export 40
    filas/pendientes 368, sha `fe4db274…`, flake `cbd1afac…`, shard 2
    con 25 NAR, inventario 40 paths. Pages `50651963757` success;
    `linux-api-headers-glibc` 200/206.
  - Run 3 `50652205676` **success** (lote 50): 50/50, export 90
    filas/pendientes 318, sha `9a4f37d0…`, flake `dfa7592e…`, shard 3
    con 50 NAR, inventario 90 paths. Pages `50652484994` success;
    `liblz4-glibc-static` 200/206.
  - Run 4 `50652772052` **success** (lote 100): 100/100, export 190
    filas/pendientes 218, sha `daee523e…`, flake `d4b34c73…`, shard 4
    con 100 NAR, inventario 190 paths. Pages `50653104879` success;
    `libsndfile-glibc` 200/206.
  - Run 5 `50653349257` **success** (lote 100): 100/100 (101 paths),
    export 290 filas/pendientes 118, sha `4de59ad0…`, flake `3b2bf754…`,
    shard 5 con 101 NAR, inventario 291 paths. Pages `50653665819`
    success; `python-xcbgen-glibc` 200/206.
  - Run 6 `50653871754` **success** (~11 min, lote 118): 118/118, 168
    paths nuevos, export **408 filas/pendientes 0**, sha `ccedbd32…`,
    manifest `69df4af6…`, flake `bc35e809…`, shard 6 con 168 NAR,
    inventario **459 paths**, 12 metadatos. Pages `50655104113`
    success; `elfutils-glibc` shard 6 200/206.
  - Run 7 `50655353663` **success** (idempotencia): 0 pendientes, 0
    narinfos/NAR nuevos, 3 metadatos, export `ccedbd32…` y flake
    `bc35e809…` idénticos.
- **Verificación completa glibc/aarch64**: firmas ed25519 catálogo (408
  filas) e inventario (459 paths) OK; 459/459 narinfos 200 + NAR
  206/200, 0 fallos; 408/408 filas en inventario. **Glibc aarch64
  CERRADO 408/408**.
- **Siguiente**: TUR aarch64 (plan local con `known_bad`/partial).

## Aarch64 por fuente — TUR aarch64

- Plan local de índices vivos (`--full --partial`): upstream 670,
  convertidos 544, cierre **379**, main_deps 168, broken 126, cierre
  inverso excluido 291, snapshot TUR `cffee9f8…`, índice
  `72e703d0…`, main `f154f5f1…`.
- **`known_bad` aarch64 para `agg`**: el manifiesto aarch64 declara
  `sha256=11118e0b…` para `agg_1.3.0_aarch64.deb` (HTTP 200, 2694940 B)
  pero el `.deb` real hashea `c8c933ca…`; se añadió entrada declarativa
  ligada a versión/sha (sin tocar hashes). `glib-cross`,
  `ca-certificates` y `ca-certificates-java` también coinciden con sus
  entradas `known_bad` existentes y quedan aislados con su cierre
  inverso.
- **Siguiente**: lote 1 TUR/aarch64 (25 paquetes).

- **Lotes TUR/aarch64 (r1-r15, 25→15 paquetes)**:
  - r1 `50655667367` success: 25/25, 199 paths firmados, shard 1,
    inventario 199; r2..r11b construyeron el resto hasta 346/379,
    shards 1-11, con el fix de firma sin inventario remoto `059d9a5`
    y `agg` aarch64 aislado por `known_bad`.
  - **Recuperación inventario main aarch64** (`recover-main-inventory.yml`
    run `50675603026` success): `inventory-aarch64.json` firmado en
    `catalog-cache`, `count=5345`,
    `index_sha256=89ddf0846635008583a5e7c5d127e9ea95bff07cc70e9db73017527dc67332a3`,
    verificado con `cache-inventory.py`/openssl; Pages `50676297752`
    success; `cache/aarch64/inventory.json` HTTP 200 (5,642,360 B).
  - **Optimizaciones (commits `4dfda27`, `e6cc79e`)**: zstd nivel 3 +
    compresión paralela, inventario main firmado fail-closed también
    en publish, multi-inventario (fuente + main), aislamiento de fallos
    de prefetch con `--failed-out`, y medición CPU `/usr/bin/time -v`.
  - **Benchmark r12** `50676935825` success (15 paquetes, 15 paths):
    prefetch 145,964,812 B en 3.988 s; build `realise` 3.1 s, wall
    9.5 s, 109% CPU, RSS 305 MB; `phases_ms`: prefetch 4579, realise
    3122, sign-export 1070, verify 215, checkpoint 119; dedup 4 paths
    evitados; `cleanup` 2 inventarios (6010 remotos, 4 narinfos
    eliminados, 0 NAR); caché zstd 190,090,597 B; filtro temprano 0
    descartes de main; shard 12 con 15 NAR; inventario **405** paths
    (275 deps main históricas ya no se duplican, 0 solapamiento con
    main); Pages `50677189213` success.
  - r13 `50678028918` success (7 paquetes, 7 paths, `ufoai-data`
    1.26 GB NAR): shard 13, inventario 412; Pages `50678674713`
    success, `ufoai-data` narinfo 200/NAR 206.
  - r14 `50678952194` success (3 paquetes, 3 paths): shard 14,
    inventario 415; Pages `50679415312` success, `widelands-data`
    200/206.
  - r15 `50679736771` success (lote 8, prefetch con 404 de `zlib` y
    `zlib-static`, aislamiento de 2, 6 construidos/7 paths): shard 15,
    inventario 422; Pages `50680264707` success, `xonotic-data`
    200/206.
  - **Cierre TUR aarch64**: `zlib_1.3.1-1_aarch64.deb` y
    `zlib-static_1.3.1-1_aarch64.deb` devuelven HTTP 404 real en
    upstream (302 a Release 0.1 de termux-user-repository/dists) y main
    ya ofrece `termux-zlib-1.4`; se probaron como `known_bad` (commit
    `79b9ee9`) pero el cierre inverso recortó ~96 dependientes ya
    construidos (catálogo 377→281), así que se revirtió (`9d3e718`).
    Estado final: plan 379, **377 filas firmadas**, `zlib`/`zlib-static`
    aislados en `checkpoint-failed` (lote vacío sin tocar hashes),
    inventario **422** paths (`index_sha256 c83cd12f…`), run
    `50681022905` success y Pages `50681226938` success; firmas
    catálogo/checkpoint-failed/inventario verificadas.
- **Siguiente**: x11 aarch64 (plan 1204, main_deps 573, excluidos 2,
  snapshot `770a7631…`).

## Aarch64 por fuente — x11 aarch64

- Plan de índices vivos (`mode=full`, `partial=true`, run plan
  `50681560842` success): cierre **1204**, main_deps 573, excluidos 2
  (`cinnamon-settings-daemon-static`, `ghostty-static`), índice
  `bc894b5b…`, snapshot `770a7631…`; total `.deb` del cierre 5.64 GB
  (mayores: `supertux-data` 271 MB, `plasma-workspace-wallpapers`
  266 MB, `hangover-wine` 263 MB, `chromium` 164 MB).
- **r1** `50681671970` success (25 paquetes): 25/25, 58 paths nuevos
  (caché zstd 104.8 MB), shard 1 (`nar-pilot-termux-x11-aarch64-1`),
  inventario 58; Pages `50681955938` success; `alacritty`
  (`djcky3lj…`) narinfo 200/NAR 206.
- **r2** `50682244128` success (50 paquetes, 173 MB prefetch en 6.1 s):
  50/50, 59 paths nuevos (NAR 222.6 MB), shard 2, inventario 117,
  catálogo 75 filas; Pages `50682537308` en cola de runners al corte
  (verificación pendiente antes de r3).
- **Siguiente lote exacto**: r3 x11/aarch64 con 100 paquetes tras
  confirmar Pages success y narinfo/NAR del shard 2.

### X11 aarch64 r3-r9 y límite de API de Pages (B13)

- **r3** `50684158634` success (100 paquetes, 101 paths, 582 MB NAR):
  shard 3, inventario 218, catálogo 175 filas (hechos); Pages
  `50684503770` success; muestra `020q0cfp…` narinfo 200/NAR 206.
- **r4** `50684817073` success: 100 paquetes, 125 paths (815 MB NAR),
  shard 4, inventario 343, hechos 275; Pages `50685313645` success;
  shard 4 verificado 200/206.
- **r5** `50685554052` success: 100 paquetes, 123 paths (1.06 GB NAR),
  shard 5, inventario 466, hechos 375; Pages `50686023395` success;
  shard 5 verificado 200/206.
- **r6** `50686353623` success: 100 paquetes, 115 paths (283 MB NAR),
  shard 6, inventario 581, hechos 475; Pages `50686828946` success.
- **r7** `50687116809` success: 100 paquetes, 114 paths (486 MB NAR),
  shard 7, inventario 695, hechos 575; Pages `50687645191` success.
- **r8** `50687946959` success: 100 paquetes, 106 paths (256 MB NAR),
  shard 8, inventario 801, hechos 675; Pages `50688286795` success.
- **r9** `50688565589` success: 100 paquetes, 113 paths (1.09 GB NAR),
  shard 9, inventario 914, hechos 775, pendientes ~429.
- **Pages `50689006512` FALLÓ por rate limit de API de GitHub (B13)**:
  `API rate limit exceeded for installation` al listar assets de
  `nar-aarch64-2` y en `configure-pages`; no se publicó el catálogo de
  x11/aarch64 (fail-closed). Runs `50689182919`, `50689353746`,
  `50689577584`, `50689711391` fallaron igual mientras el cupo seguía
  agotado. Además se detectó que `gh release download` reporta
  "release not found" incluso con HTTP 403; el script antiguo lo
  trataba como ausencia y podía construir un árbol sin cachés.
- **Fixes de consumo/fail-closed en Pages**:
  - `4c388bf`: `validate-pages-cache.py` obtiene todos los assets por
    tag en una sola llamada (`releases/tags/<tag>`), eliminando la
    paginación 1+N por shard; test añadido.
  - `59fcda0`/`c6d6174`: `build-pages-tree.sh` descarga assets de cada
    Release con una sola llamada `gh api` y baja cada asset por su URL
    directa con `curl`; distingue HTTP 404 (ausencia esperada) de
    rate limit/5xx (aborta fail-closed con `ERROR`).
  - Suite local `test_site`+`test_pages_cache`: 28 tests OK.
- **Siguiente**: esperar reinicio del cupo de API, despachar Pages
  (verificar success, shard 9 y catálogo x11/aarch64), y reanudar bucle
  desde r10 hasta cerrar 1204/1204 (quedan ~429 pendientes, 5 lotes).


### Cierre x11 aarch64 (1204/1204)

- **Reanudación tras B13**: cupo de API renovado a las ~22:57 UTC;
  Pages `506916...`/r9 reintentos hasta run `50691473972` success a las
  22:57:26; shard 9 verificado (`066zf7g…` narinfo 200/NAR 206).
- **r10-r15** (lotes de 100/29/0, `partial=true`, `publish=true`):
  - r10 `50691615917` success: 100 paq., 103 paths (145.6 MB NAR),
    shard 10, inventario 1017; Pages `50691948459` success; shard 10
    200/206.
  - r11 `50692130196` success: 100 paq., 103 paths (454.7 MB NAR),
    shard 11, inventario 1120; Pages `50692535382` success.
  - r12 `50692741790` success: 100 paq., 113 paths (709.1 MB NAR),
    shard 12, inventario 1233; Pages `50693081795` success.
  - r13 `50693274465` success: 100 paq., 109 paths (1.19 GB NAR),
    shard 13, inventario 1342; Pages `50693915233` success.
  - r14 `50694073112` success: 29 paq., 30 paths (256.6 MB NAR),
    shard 14, inventario **1372 paths**, hechos 1204; Pages
    `50694435466` success; shard 14 200/206.
  - r15 `50694640060` success (idempotencia, `lote=0`): 0 paquetes,
    sin narinfos nuevos, nada firmado ni subido, inventario 1372,
    `pendientes=0`; catálogo/inventario sin cambios.
- **Verificación completa offline + Pages**:
  - Firmas openssl ed25519 OK: catálogo, checkpoint (1902 filas),
    checkpoint-state, flake `termux-x11-flake.tar.gz`.
  - `cache-inventory.py verify`: arch aarch64, count 1372,
    `index_sha256=4b2147322f46808990a9cd24763d238cc7ad7b1d852f59a4f44407f4dbeab413`.
  - Catálogo 1204 filas (sha256 `13ea79da873091c8e2b697e2f281f89dd1c1b654debbdc33f54e11942dac6990`),
    0 filas ausentes del inventario (168 paths extra de deps),
    `checkpoint-failed` sin fallidos.
  - Pages `50694435466` validó fail-closed `closure_paths=1902`,
    `fallback_paths=515`, `narinfos=1387`, `rows=1204`; catálogo e
    inventario servidos idénticos por sha256; muestras narinfo 200 /
    NAR 206 en shards 1-14.
- **Estado**: los 4 orígenes cerrados en x86_64 y aarch64; pendiente
  validación de instalación desde caché firmada en Android (teléfono
  B6 desconectado) o validación aarch64 equivalente antes de promover
  M21.

### M21 incremental (sesión 18, corte 2026-12-20): resolución cruzada de fuentes

- **Objetivo**: cerrar la resolución real entre fuentes permitidas
  (TUR→x11/root/on-device) y generalizar el pipeline a los 5 componentes
  extra de TUR sin repetir catálogos ni builds pesados.
- **Auditoría offline con el resolvedor real** (`scripts/multirepo-catalog.py`
  sobre índices descargados, metadatos sintéticos `verified=False` con
  `--allow-unverified`): 10 fuentes (main, x11, root, glibc, tur,
  tur-continuous, tur-multilib, tur-on-device, tur-hacking, tur-nightly).
  - TUR estable aristas cruzadas x86_64/aarch64: main 1690/1686, x11
    289/294, on-device 1/1; seleccionados 663/670, rotos 11/10.
  - on-device: seleccionados 49 (main 255, tur 9, x11 41, 0 rotos);
    hacking: 18 (main 63, root 4, tur 2, 0 rotos); nightly 16 (main 7,
    0 rotos); multilib 11 (main 1, 0 rotos); continuous 1 (0 rotos).
  - TUR estable resoluble con cierre cruzado: x86_64 647 (16 excluidos),
    aarch64 655 (15 excluidos); frente a catálogos publicados
    (487/377 filas) aparecen 160/278 filas resolubles nuevas y **0 filas
    publicadas perdidas**.
  - Motivos de rotos: violaciones de versión (`flang-16`, `gcc-9/10/11/12`,
    `libllvm-16-static`, `python-scipy-static`,
    `rust-nightly-wasm32-unknown-unknown`, `wcslib-static`) y deps
    permitidas ausentes (`hangover` solo x86_64, `libllvm-classic-flang`
    requiere `binutils-is-llvm`).
- **Auditoría zlib (prioridad 2)**: main tiene `zlib 1.4`; TUR aarch64
  `zlib 1.3.1-1` (`354368c6…`) y `zlib-static 1.3.1-1` (`b796ad20…`);
  los 2 `.deb` de TUR devuelven 404 real upstream en ambas arquituras
  (302→Release 0.1→404). De 100 paquetes TUR que mencionan zlib sin
  versión, todos resuelven a `termux-main/zlib`; solo `zlib-static` TUR
  fija `zlib (= 1.3.1-1)`. Catálogo TUR aarch64 publicado sin fila zlib
  e inventario con 0 paths zlib; añadir x11/root/on-device no cambió
  `depends_qualified` de 0 filas publicadas de TUR aarch64. `known_bad`
  ligado a hash para `zlib`/`zlib-static` aarch64.
- **Componentes extra TUR verificados upstream** (InRelease 2026-12-20
  21:53:29 UTC; 6 componentes HTTP 200 en ambas arquituras; clave
  `43EEC3A2…260667D1`): continuous 1 pkg/0.0 MB, multilib 11/3.9 MB,
  on-device 49/~540 MB, hacking 18/~1.0 GB, nightly 16/~380 MB.
- **Implementado (sin commitear aún en la sesión)**:
  - `scripts/repo-pilot.py`: `build_plan` recorre todas las fuentes
    permitidas validando `allowed_dependencies`, política ABI
    (`cross_abi_policy`/allowlist por nombre de dependencia), snapshot y
    ABI del catálogo, presencia/rotos; `main_deps` directas desde
    cualquier paquete incluido; `repo_deps` cierre transitivo no-main;
    plan con `cross_sources` y `counts.repo_deps`. Claves de manifiesto:
    fuente del gate siempre simple; el resto simple salvo colisión de
    nombre entre paquetes distintos, que pasan a `repo/name`; misma
    identidad `(version, sha256, url)` puede compartir clave simple;
    `depends` reescrito vía `depends_qualified` (`(repo,name)->key`).
    `reverse_closure_excluded(manifest, bad, sid)` usa deps calificadas
    de la misma fuente: aislar TUR `zlib` solo excluye TUR/zlib y
    `zlib-static`, no usuarios de `termux-main/zlib`.
  - Validación offline: TUR full+partial x86_64 closure 643, main 363,
    repo_deps 80 (x11 79 + on-device 1), excluidos 20, publicados
    perdidos 0; aarch64 closure 649, main 348, repo_deps 82 (x11 81 +
    on-device 1), excluidos 21 (incluye zlib+zlib-static), publicados
    perdidos 0; usuarios de main/zlib 93/94 conservados; manifiestos OK
    (x86_64 1206 claves, 35 colisiones, 4 claves cualificadas no-main).
    Flake por fuente generado con manifiesto/catálogo sintético de
    cierre (643 paquetes) OK.
  - Nuevos gates en `sources/pilots.json` validados offline ambas
    arquituras: `tur-continuous` closure 1/main 0; `tur-multilib`
    closure 9/main 1; `tur-on-device` closure 3/main 6/repo 1
    (`termux-tur`); `tur-hacking` closure 2/main 12/repo 4
    (`termux-root`, `termux-tur`); `tur-nightly` closure 1/main 0;
    `tur` gate closure 3/main 3.
  - `scripts/repo-source-closure.py` (nuevo): cierre transitivo de
    `allowed_dependencies` (`--gate`/`--source`, `--json`); tests
    `tests/test_repo_source_closure.py`. TUR →
    `termux-main,termux-tur,termux-tur-on-device,termux-x11`; hacking →
    `termux-main,termux-root,termux-tur,termux-tur-hacking,termux-tur-on-device,termux-x11`.
  - Inventarios múltiples: `--upstream-inventory` repetible en
    `pilot-checkpoint.py` y `cache-index.py`; `--inventory` repetible en
    `filter-cache.py`; cada uno valida arch y paths y se fusiona para
    seed/filtrado/validación. Tests añadidos (incluye arch incorrecta).
  - Workflow `.github/workflows/repo-pilot.yml`: añadidos 5 gates TUR;
    plan/build calculan cierre de fuentes y descargan/validan/ convierten
    todas las fuentes del cierre; en build los inventarios cruzados
    firmados de `repo-pilots` se verifican si existen (HTTP 404 = sin
    publicar, sus deps se construyen en la fuente actual) y firma
    ausente/inválida aborta fail-closed; se pasan repetidos como seed y
    como `--extra-inventory` a `build-catalog.sh`; substituters de Pages
    incluyen las fuentes cruzadas. Publish calcula `CROSS_SOURCES`,
    descarga/verifica inventarios cruzados y los pasa repetidos a
    `filter-cache.py` (`--inventory`) y `cache-index.py`
    (`--upstream-inventory`). YAML validado con PyYAML.
  - Cliente `scripts/termux-nix`: `repo_dependency_closure` (paridad
    con `sources/repos.json` vía test, excluye `termux-main`),
    `repo_substituters_add` y `repo_conf_upsert_substituter` incluyen
    los substituters del cierre; test verifica bloques, extracción y
    `remove` sin tocar otros bloques ni main.
- **Verificación local**: 118 tests focales OK
  (`test_repo_pilot`, `test_multirepo_catalog`, `test_repo_sources`,
  `test_repo_source_closure`, `test_pilot_checkpoint`,
  `test_filter_cache`, `test_cache_index`, `test_repo_ux`,
  `test_gen_source_flake`); `test_repo_ux` 14 OK; `bash -n
  scripts/termux-nix` OK; `py_compile` de scripts tocados OK; YAML OK.
- **Límite vigente**: teléfono B6 desconectado; sin validación Android
  real nueva; estable sigue `v0.2.2-m20`. No se ejecutaron builds
  pesados locales.
- **Siguiente**: commit/push; despachos CI dry-run (`build=false`,
  `publish=false`) de gates TUR pequeños en ambas arquituras; publicar
  primero `tur-continuous`/`tur-multilib` (y luego on-device/hacking/
  nightly) con `publish=true`, despachar `pages.yml` y verificar
  narinfo 200/NAR 206; reejecutar TUR estable parcial/full para confirmar
  cobertura cruzada sin pérdida; prioridad 4 comparar APT vs Pacman.

### M21 incremental (sesión 19, corte 2026-12-21): Pacman vs APT, importación selectiva y fix de Pages

- **Commit previo `07958ef`** (resolución cruzada, cierre de fuentes,
  inventarios repetibles, 5 gates TUR, tests y diario): pusheado a `main`.
  10 despachos CI dry-run (`build=false`, `publish=false`) de los gates TUR
  (`tur-continuous`, `tur-multilib`, `tur-on-device`, `tur-hacking`,
  `tur-nightly`) en x86_64 y aarch64: todos `success`; planes coherentes
  (p. ej. on-device plan 3/main 6/repo 1 `termux-tur`; hacking plan 2/main
  12/repo 4 `termux-root`+`termux-tur`; multilib plan 9/main 1; nightly
  plan 1; continuous 1).
- **Primer gate público TUR continuous x86_64**: run `50702239627`
  `success`; construido `hello-tur-continuous 0.1` 1/1, caché firmada
  verificada contra `keys/cache-public.key`, catálogo 1 fila, inventario
  1 path (`yy03xhmhd7wl2cvfqn62bfm49r7s664r`, NAR
  `0azjb42mgm6mbp17bmxyvmcwfn4zrqw39w9d6pxhzisa5b56zfc8.nar.zst`,
  `index_sha256 37b722c8…ee3ee`), shard 1, 14 assets publicados en
  `repo-pilots` (inventario descargado y verificado: count 1).
- **Bug/fix Pages**: `pages.yml` `50702428431` quedó `queued` 26 min sin
  jobs; re-despacho `50705259042` `success` (01:08:43Z) pero su log no
  contiene `termux-tur-continuous`: `scripts/build-pages-tree.sh` tenía
  lista fija `for src in termux-x11 termux-root termux-glibc termux-tur`.
  Corregido para derivar las fuentes de los catálogos firmados presentes
  en `repo-pilots` (`catalog-<src>-x86_64.tsv` / `-aarch64.tsv`,
  ordenadas y únicas); un catálogo sin firme válida sigue sin servirse.
  Test `test_site` añadido (`test_build_pages_deriva_fuentes_de_catalogos_firmados`).
  **Pendiente de desplegar y verificar** narinfo 200/NAR 206 de
  `termux-tur-continuous/x86_64` tras el push (el workflow se dispara por
  `scripts/build-pages-tree.sh`).
- **Comparación APT vs Pacman x86_64 (signed `.db` verificadas, 5
  componentes: main/x11/root/glibc/tur)**:
  - Conteos APT/Pacman: main 3064/3061 (comunes 3060); x11 1200/1187
    (1186); root 99/97 (97); glibc 414/409 (409); tur 663/436 (436).
  - Unión: 5188 nombres comunes, 132 solo-APT, 1 solo-Pacman
    `wireshark-qt` (`4.6.10-0`); 118 nombres movidos de componente (p. ej.
    `v4l-utils` en pacman-main vs apt-root).
  - Brechas reales de versión (normalizando separadores Debian/Pacman):
    main 14 todas Pacman más viejo; x11 236 todas más viejas (KDE 26.08 vs
    26.12); root 2 más viejas; glibc 0; TUR 41 (39 viejas, 2 nuevas
    `libmongocrypt`/`libmongocrypt-static` 2.3.0-3 vs apt `1:1.13.2-2`).
    Diff de `provides` solo en TUR (`mesa-zink-dev`, `osmesa-zink`).
  - Evidencia: `/tmp/opencode/m21pacman/{compare-x86_64.json,version-gaps.json}`;
    fetch firmado y catálogos convertidos en `/tmp/opencode/m21pacman/`.
- **Importación selectiva Pacman implementada** (`scripts/multirepo-catalog.py`,
  subcomando `pacman-import` + `selective_pacman_import`): sin copiar el
  repo completo; semillas `--include` o `--select-missing` (nombres
  ausentes del catálogo APT indicado con `--from-catalog`); cierre de
  dependencias dentro de fuentes Pacman permitidas; reutiliza paquete APT
  si cubre nombre+versión; salida metadatos `import.json` con
  `dependency_resolution` y snapshots; falla cerrado ante dependencia no
  cubierta, nombre ambiguo, fuente no seleccionada o solapamiento sin
  `--allow-overlap`. Tests `SelectivePacmanImportTests` (sin duplicación,
  cierre, versión no satisfecha, reutilización catálogo/sistema,
  solapamiento, select-missing, fallo cerrado, CLI y `sync=false`).
  - Importación real x86_64 (`import-missing-x86_64.json`): de 5190
    paquetes índice selecciona solo `termux-pacman-x11/wireshark-qt`, 26
    referencias de dependencias reutilizadas del catálogo APT, 0 extras de
    cierre Pacman, 0 paquetes duplicados.
- **Verificación local**: `python3 -m unittest tests.test_site
  tests.test_pages_cache tests.test_multirepo_catalog tests.test_pacman_db`
  67 OK; `bash -n scripts/build-pages-tree.sh` OK; `py_compile` OK.
- **Límite vigente**: teléfono B6 desconectado; sin validación Android
  real nueva; estable sigue `v0.2.2-m20`. Sin builds pesados locales.
- **Siguiente**: commit/push (Pacman selectivo + tests + fix Pages +
  diario); esperar Pages por push o despachar y verificar
  `termux-tur-continuous/x86_64` narinfo 200/NAR 206 y catálogo/inventario;
  publicar los gates TUR pequeños restantes en serie (tras cada uno:
  `pages.yml`, esperar éxito, verificar narinfo 200/NAR 206); reejecutar
  TUR estable parcial/full para confirmar cierre cruzado; continuar
  validación Android en AVD CI y automatización incremental.

### M21 incremental (sesión 20, corte 2026-12-21): 5 gates TUR extra publicados y Pages con cierre cruzado

- **Fix Pages desplegado** (`3c770ff` derivación de fuentes desde catálogos
  firmados; `2492737` respaldo fail-closed de cachés cruzadas): Pages
  `50705757067` success publicó `termux-tur-continuous/x86_64` (1 fila,
  1 path, narinfo 200, NAR 206); verificado catálogo/inventario/firma.
- **Publicación serial de los 10 gates TUR extra (gate x86_64+aarch64)**,
  cada uno con `repo-pilot.yml` build+publish `success`, seguido de
  `pages.yml` success y verificación externa de catálogo/inventario/narinfo
  200/NAR 206 de todos los paths del inventario:
  - `tur-continuous` aarch64: run `50705977058`, Pages `50706163331`;
    1 fila (`hello-tur-continuous`), 1 path `bsn394vcms…`.
  - `tur-multilib` x86_64: run `50706396046`, Pages `50706597325`;
    9 filas, 9 paths (`lib32-*`), 1 dep main resuelta por fallback.
  - `tur-multilib` aarch64: run `50706868875`, Pages `50707038264`;
    9 filas, 9 paths.
  - `tur-nightly` x86_64: run `50707274044`, Pages `50707439740`;
    1 fila (`hello-tur-nightly`), 1 path.
  - `tur-nightly` aarch64: run `50707672830`, Pages ghost-queued
    `50707815562` sin jobs; re-despacho `50709506842` success; 1 fila,
    1 path.
  - `tur-on-device` x86_64: run `50709724452` (3 paquetes, cierre cruzado
    `termux-tur/moarvm` y 6 deps main); Pages `50709910711` **rechazó
    fail-closed** la caché porque `validate-pages-cache.py` solo usaba
    `cache/<arch>` de main como respaldo y el narinfo de `moarvm` está en
    `cache/repos/termux-tur/x86_64`. Fix `2492737`: `build-pages-tree.sh`
    pasa como `--fallback-dir` las cachés de fuentes ya montadas y ordena
    los orígenes base primero (x11/root/glibc/tur); las filas propias
    siguen exigiendo narinfo en `$stage`. Pages `50710296437` success
    publicó catálogo/caché: 3 filas (`hello-tur-on-device`, `nqp`,
    `perl-net-ssleay`), 3 paths, cierre 16 paths (13 fallback).
  - `tur-on-device` aarch64: run `50710588594`, Pages `50710777398`;
    3 filas, 3 paths, cierre cruzado verificado.
  - `tur-hacking` x86_64: run `50711006197` (2 paquetes; cierre cruzado
    `termux-root/{ethtool,iw}` y `termux-tur/{libnids,libnsl}`); Pages
    `50711240434`; 2 filas (`aircrack-ng`, `dsniff`), 2 paths.
  - `tur-hacking` aarch64: run `50711484677`, Pages `50711669162`;
    2 filas, 2 paths.
- **TUR estable con cierre cruzado verificado offline/CI**: dry-run
  `mode=full partial=true` con los 5 componentes ya publicados:
  x86_64 run `50711940417` success → upstream 663, convertidos 652, plan
  643, main_deps 363, incompatibles 20, pendientes 0; aarch64 run
  `50713943196` success (primer intento `50712111278` ghost-queued 15 min
  sin jobs, re-despachado) → upstream 670, convertidos 660, plan 649,
  main_deps 348, incompatibles 21, pendientes 0. Frente a lo publicado
  (487/377 filas) hay 156/274 filas nuevas resolubles y **0 publicadas
  perdidas**; los nuevos pendientes incluyen paquetes grandes
  (`chromium`, `brave`, `electron`, `0ad`, etc.) que requieren lotes
  acotados y presupuesto, no se construyen sin control.
- **Infra**: cola de Actions volvió a presentar runs fantasma `queued`
  sin jobs (`pages` y `repo-pilot`); re-despachar desbloquea, cancelar
  responde "completed". Mantener verificación tras cada despacho.
- **Verificación local**: `tests.test_site`, `tests.test_pages_cache`,
  `tests.test_multirepo_catalog`, `tests.test_pacman_db` (67 tests antes
  del último cambio de sitio) y `tests.test_site` 16 OK tras el fix de
  fallback; `bash -n scripts/build-pages-tree.sh` OK.
- **Límite vigente**: sin validación Android/aarch64 real nueva (B6
  desconectado); estable sigue `v0.2.2-m20`. Sin builds pesados locales.
- **Siguiente**: continuar prioridades 5-8 (validación Android en AVD CI,
  automatización de sync incremental, docs/Pages por fuente y estabilidad,
  candidato M21 verificable): lotes acotados de TUR estable para las
  nuevas filas resolubles; opcional repetir comparación Pacman aarch64.

### M21 (sesión 21, corte 2026-12-21): regresión de Pages por run fantasma rezagado y guardas fail-closed

- **Diagnóstico del 404 de `termux-tur-hacking` y `termux-tur-on-device`**:
  no fue propagación CDN. El run fantasma de Pages `50707815562` (creado
  01:29 con el commit viejo `3c770ff`, antes del fix de fallback cruzado
  `2492737`) despertó a las 02:14 y desplegó un árbol con su script viejo:
  la validación de `hacking` y `on-device` falló (sus deps cruzadas están
  en `termux-root`/`termux-tur`) y el script viejo las omitía con AVISO y
  seguía; `actions/deploy-pages` reportó success y pisó el Pages bueno de
  `50711669162` (`head_sha=2492737`).
- **Restauración**: re-despacho Pages `50714326838` sobre `main` (`f717c31`)
  success; verificación externa 200 de `catalog-<arch>.tsv`/`nix-cache-info`
  en todas las fuentes TUR extra y base, y narinfo 200 + NAR 206 para todos
  los paths de `hacking` y `on-device` en x86_64/aarch64 (2/2 y 3/3).
- **Fix `4d5db4c`**:
  - `scripts/build-pages-tree.sh`: si un catálogo **firmado** presente en
    `repo-pilots` no valida fail-closed, ya no se omite con AVISO: se
    aborta el árbol completo (`exit 1`) conservando el último Pages válido.
    Un catálogo sin firma válida sigue sin servirse.
  - `.github/workflows/pages.yml`: paso "No desplegar con un generador
    obsoleto" que hace `git fetch --depth=1 origin main` y aborta si
    `build-pages-tree.sh`, `validate-pages-cache.py`, `site-data.py` o el
    propio workflow difieren de `origin/main`; impide que un run rezagado
    de un commit viejo pise el despliegue actual.
  - `tests/test_site.py`: asserts de ambas guardas; `tests.test_site` 16 OK.
- **AVD CI cross-source**: `42d2961` añade a `mode=repofull` dos
  invocaciones más: `termux-tur-on-device#nqp` (dep cruzada
  `termux-tur/moarvm`) y `termux-tur-hacking#aircrack-ng` (deps cruzadas
  `termux-root` y `termux-tur`), con el mismo cliente del checkout.
  Run `50714719231` despachado; resultado pendiente.
- **Pages post-fix verificado**: run push `50714627848` (main `4d5db4c`)
  success; pasó el paso "No desplegar con un generador obsoleto" y
  desplegó `4d5db4c`; `hacking` y `on-device` (x86_64/aarch64) validados y
  servidos 200; NAR 206 comprobado.

- **Verificador reproducible de fuentes M21**:
  `scripts/m21-verify-pages.py` verifica firmas de catálogo e inventario
  (ed25519 + `cache-inventory.py`) de las 10 fuentes Debian `sync=true` en
  ambas arquitecturas y comprueba narinfo 200/NAR 206 de los NAR del cierre
  de las 5 fuentes TUR extra (32 paths); fail-closed con código != 0.
  Evidencia `docs/evidence/m21-sources-2026-12-21.json`: 10/10 fuentes
  publicadas, 32 NAR comprobados, 0 fallos. `tests.test_site` 17 OK.
- **Docs/Pages por fuente y estabilidad (prioridad 7)**:
  `docs/M21-SOURCES.md` documenta las 10 fuentes Debian (estabilidad, sync,
  prioridad, `allowed_dependencies`), las 7 Pacman `sync=false`, el estado
  publicado verificado por arquitectura (filas x86_64/aarch64), la política
  de estabilidad (estable sigue `v0.2.2-m20`; M21 solo opt-in) y los límites
  de TUR (156/274 filas resolubles nuevas). Enlazado desde la sección técnica
  del sitio; Pages push `50715189791` (main `b84984c`) success, sitio 200 con
  el enlace, catálogos `hacking/aarch64` y `on-device/x86_64` 200.
  `tests.test_site` 16 OK.

### M21 (sesión 22, corte 2026-12-21): automatización de sync incremental

- **`scripts/repo-sync.py`** (nuevo):
  - `sources`: lista las 9 fuentes Debian opt-in con `sync=true` y gate
    piloto, ordenadas por prioridad (`termux-x11` → … → `termux-tur-*`);
    excluye `termux-main` (lo cubre `catalog.yml`) y Pacman (`sync=false`).
  - `compare`: lee `fetch/<fuente>/<arch>/meta.json` verificados y
    `published/checkpoint-state-<fuente>-<arch>.json[.sig]`, valida la
    firma ed25519 con `keys/catalog-metadata.pub.pem`, detecta estado
    ausente, snapshot/índice distinto o `pending_active>0`, ordena por
    prioridad y selecciona hasta `max_entries`; escribe `sync-report.json`,
    salidas `GITHUB_OUTPUT`, resumen markdown y matriz de lote. Falla
    cerrado ante meta no verificado/ausente, estado sin firma o con firma
    inválida, o `source`/`arch` incoherente. `--run-publish` exige
    `--run-build` y `--max-entries 1`.
  - `mark-state`: tras exportar un lote, anota `plan_closure`,
    `done_closure`, `pending_active`, `failed_active` y `sync_complete` en
    `catalog-state-<arch>.json` (atómico) validando source/arch/snapshot/
    índice; falla cerrado en incoherencias.
- **`.github/workflows/repo-sync.yml`** (nuevo): `schedule` diario
  (`43 4 * * *`) solo detección (fetch/verificación firmada de índices
  opt-in por arquitectura, descarga de estados firmados de `repo-pilots`,
  `compare`, artefacto `repo-sync-report` y resumen; no construye ni
  publica). `workflow_dispatch` manual con `arch`, `max_entries`,
  `build`, `publish`, `max_packages`, `max_seconds`, `max_bytes`; con
  `build=true` llama como reusable a `repo-pilot.yml` (`secrets: inherit`,
  `permissions: contents: write`, `max-parallel: 1`). Si publica, el
  operador debe despachar `pages.yml`, esperar éxito y verificar narinfo
  200 + NAR 206 antes del siguiente lote.
- **`.github/workflows/repo-pilot.yml`**: añadido trigger `workflow_call`
  con los mismos inputs/tipos que `workflow_dispatch` (que pasan de
  `choice` a `string` para compatibilidad) y secretos `TERMUX_CACHE_SECRET_KEY`/
  `TERMUX_CATALOG_METADATA_KEY`; validación de `arch`/`mode`; paso
  `mark-state` tras exportar (incluido en el artefacto como
  `out/sync-state-summary.json`). Se evita el dispatch cruzado entre
  workflows con `GITHUB_TOKEN` y se conserva la secuencia Pages/verificación
  entre lotes publicados.
- **Tests**: `tests/test_repo_sync.py` (12 tests: selección/orden de
  fuentes, lote acotado y diferido, `pending_active`, estado no publicado,
  firma ausente/inválida, meta no verificado/ausente, estado incoherente,
  restricciones de `publish`, `mark-state` pendiente/completo/error y
  asserts estáticos de workflows). Suite focal
  (`repo_sync`, `repo_sources`, `repo_pilot`, `pilot_checkpoint`,
  `recover_main_inventory`, `site`): **89 tests OK**; YAML parsea con
  ambos triggers e inputs idénticos.
- **Límite conocido**: los `checkpoint-state-*.json` publicados existentes
  no tienen `pending_active`; `compare` lo trata como 0 y solo detecta
  deriva por snapshot/índice o estado no publicado. Las 156/274 filas
  resolubles nuevas de TUR no se detectan como `pending_active` hasta que
  un lote nuevo regenere el estado con `mark-state` o cambie el snapshot
  upstream. El programado sigue siendo solo detección (sin auto-publicar ni
  despachar Pages).
- **Validación en GitHub Actions** (commit `d4b0e4b`):
  - Run `50717087789` (schedule/dispatch, `build=false`, `arch=both`):
    **success**; `detect` 18 entradas (9 fuentes × 2 arqs), 4 cambiadas
    (`termux-x11` y `termux-tur` en x86_64/aarch64: snapshot e
    `index_sha256` distintos), 14 sin cambios, 1 seleccionada y 3 diferidas;
    job `sync` omitido; artefacto `repo-sync-report` descargado y revisado.
  - Run `50717170544` (`arch=x86_64`, `build=true`, `publish=false`,
    `max_entries=1`, `max_packages=2`, `max_seconds=600`): **success**;
    `detect` → `sync (x11, x86_64, full, true)` invocó `repo-pilot.yml`
    como reusable (`plan` 13s, `build` 52s, `publish` skipped). Lote 2/2
    construido, 5 paths nuevos, `mark-state` escribió
    `plan_closure=1198`, `done_closure=1021`, `pending_active=177`,
    `failed_active=0`, `sync_complete=false` y la evidencia
    `sync-state-summary.json`. No se publicó nada; estable sigue
    `v0.2.2-m20`; sin validación física aarch64 nueva (B6).
- **Estado**: cambios commiteados y empujados a `main`.

### M21 (sesión 23, corte 2026-12-21): recuperación TUR x86_64, fallo Pages por deps cruzadas mutuas y candidato M21

- **Política de fallos (7 columnas) y cache-buster**:
  - `scripts/failure-policy.py` clasifica `transient:*` (403/408/425/429/
    5xx, timeout, red, con backoff exponencial 300 s→86400 s) frente a
    `permanent:*` (404/410, hash/storePath); TSV persistente de 7 columnas
    (`name`, `first_failed_at`, `arch`, `error_class`, `attempts`,
    `next_retry_at`, `reason`) compatible con líneas legacy de 3. Nunca se
    edita un hash ni se usa `require-sigs=false`.
  - `repo-sync.py compare` solo reintenta fallos recuperables vencidos
    (`retry_due`) y distingue `failed_recoverable`/`failed_permanent`;
    `sync_complete` exige `pending_active=0` y sin fallos recuperables.
  - `041c7b8` añade cache-buster a las descargas de assets del Release
    reemplazados (evita CDN obsoleto) y reintento por contenido; `9b58639`
    verifica el inventario firmado del Release contra el de Pages en vez
    del índice upstream. `25b9caf`/`c1bbef0` compactan la política de
    reintento en un solo input (`retry_failed`) dentro del límite de 10
    inputs de `workflow_dispatch`; `71eb3dc` concede `pages`/`id-token`
    al job `sync` que invoca el flujo reusable con despliegue. `a0c409e`
    integra la política de fallos con backoff, huellas de sync,
    verificación publicada y comparación Pacman.
- **Comparación APT vs Pacman en ambas arquitecturas**: evidencia en
  `docs/evidence/m21-pacman-2026-12-21/` (`compare-<arch>.json`,
  `import-missing-<arch>.json`, `summary-<arch>.json`, README). Índices
  firmados verificados (InRelease APT + `.db.sig` Pacman) para 10 orígenes
  por arquitectura; unión de 5188/5189 nombres comunes, 132/131 solo-APT,
  1 solo-Pacman (`wireshark-qt` en ambas), movimientos de componente y
  brechas reales de versión documentadas. Importación selectiva: solo
  `termux-pacman-x11/wireshark-qt` (1 de 5190/5202), 26 referencias
  reutilizadas del catálogo APT, 0 duplicados; no se sustituye APT en masa.
- **Fix de flake por arquitectura (`2cebfcc`)**: el asset de `repo-pilots`
  no incluía la arquitectura y Pages servía en `x86_64` el flake de
  `aarch64` (primer `m21migration` `50739870697` falló con `FAILS=4`).
  Ahora se publica `termux-<fuente>-<arch>-flake.tar.gz` y Pages lo
  renombra al nombre esperado por arquitectura; los 18 flakes publicados
  se verificaron por firma y coincidencia con su catálogo.
- **Evidencia Android AVD (x86_64 API33 4 KiB)**: commit `8fe0fa7` +
  `docs/evidence/m21-android-2026-12-21/README.md`:
  - `mode=repofull` run `50739866518` **success, `FAILS=0`**:
    `termux-x11#xeyes`, `termux-root#btop`, `termux-glibc#glibc`
    (`gencat` enlazado glibc), `termux-tur-on-device#nqp` (dep cruzada
    `termux-tur/moarvm`), `termux-tur-hacking#aircrack-ng` (deps cruzadas
    root+tur).
  - `mode=m21migration` run `50743837558` **success, `FAILS=0`**:
    migración real no destructiva M20 (`v0.2.2-m20`) → M21 desde el canal
    distribuido (upgrade del gestor, sync firmado de catálogo/flake/
    inventario, `pkg repo`, `nix search`/`nix build` nativos, coexistencia
    Bionic, upgrade/remove/rollback).
  - Teléfono físico aarch64 (B6) sigue desconectado; no se usa
    DroidLoom/Termux Runtime como sustituto. Estable sigue `v0.2.2-m20`.
- **TUR x86_64 run `50744948011`** (commit `2cebfcc`, `source=termux-tur`,
  `arch=x86_64`, `max_packages=20`, `publish=true`): detect/plan/build/
  publish **success**; construyó 20 paquetes grandes (chromium, brave,
  electron, firefox, 0ad, etc.), artefacto 1.37 GB, catálogo pasó a **488
  filas**, `done_closure=488`, `failed_active=80` (transitorios por HTTP
  429 de Pages en backoff), `pending_active=75`, `retry_due=80`,
  `sync_complete=false`. El deploy de Pages falló **fail-closed** y
  `verify` quedó skipped.
- **Causa raíz del fallo de Pages y fix `4082992`**: dependencias cruzadas
  mutuas entre `termux-tur` y `termux-tur-on-device`
  (`termux-tur/biber-installer` depende de
  `termux-tur-on-device/perl-net-ssleay`; `on-device/moarvm` depende de
  `termux-tur`). El inventario de on-device ya contiene `perl-net-ssleay`;
  `termux-tur` lo deduplica correctamente, pero `build-pages-tree.sh`
  validaba cada fuente solo contra cachés ya montadas y la primera en
  orden no veía a la otra. Fix: staging de todas las fuentes y validación
  en dos fases (fallback a `main` + stages de las demás fuentes de la
  misma arch); las filas propias siguen exigiendo narinfo en su stage.
  `tests.test_site` 17 OK y `bash -n` OK.
- **Pages verificado**: run manual `50747242609` (commit `8fe0fa7`)
  **success** (07:04:56Z). Verificación externa de TUR x86_64 con
  cache-buster: catálogo **488 filas**; narinfo 200 + NAR 206 para
  `0ad`, `chromium`, `brave`, `biber-installer` y para
  `perl-net-ssleay` desde `cache/repos/termux-tur-on-device/x86_64`.
  Verificación completa con `scripts/m21-verify-pages.py --source
  termux-tur --arch x86_64 --check-nars`: firmas de catálogo e inventario
  OK, inventario **565 paths**, **565/565** narinfo 200 + NAR 206 (un
  `503` transitorio en `rv8qqd0v…` pasó a 200/206 al reintentar).
- **Recuperación acotada TUR x86_64 en curso**: desepechado
  `repo-sync.yml` `50750982573` (commit `8fe0fa7`, `source=termux-tur`,
  `arch=x86_64`, `max_entries=1`, `build=true`, `publish=true`,
  `max_packages=20`, `max_seconds=1500`, `max_bytes=0`) para reintentar
  los 80 fallidos recuperables vencidos y avanzar los 75 pendientes; al
  corte quedaba `queued`. TUR aarch64 sigue en **377 filas** con 274 filas
  resolubles nuevas pendientes.
- **Candidato M21 sin promoción**: release **prerelease**
  `v0.3.0-m21-rc1` creada con notas de candidato (estable sigue
  `v0.2.2-m20`; `v0.2.1-m19` intacta). Bootstraps firmados despachados
  vía `bootstrap.yml` con `release_tag=v0.3.0-m21-rc1` sobre `main`
  `8fe0fa7`: runs `50751186101` (x86_64) y `50751189944` (aarch64), al
  corte `queued`.
- **Pin de snapshots del candidato sin promoción**: asset
  `pin-termux-nix-v0.3.0-m21-rc1.json` subido a `catalog-snapshots`
  (no a `pins/` del repo, para que `site-data.py` siga eligiendo
  `v0.2.2-m20` como release estable del sitio). Fija x86_64
  `018415f7…` (flake sha256 `4ac59ea4…`, narHash
  `sha256-oMFEJVuz7JjzWlTIv7XtjAZDHM70e9FRAmj/hoZTwjM=`) y aarch64
  `9480d9d5…` (flake sha256 `7d2cd7d2…`, narHash
  `sha256-Jd4tPt5WmubaKnIBZGl4d01n9Q8VWijnq4RmgoCHamc=`); validado con
  `remote_flake_lib.validate_pin` y ambos `narinfo-index-<arch>-<sid>.tar.gz`
  archivados existen en el Release. Protege la poda de retención sin
  alterar la release estable.

### M21 (sesión 24, corte 2026-12-21): lote TUR x86_64 #1 completado, bootstraps del candidato y pin

- **Run `50750982573` (TUR x86_64, commit `8fe0fa7`)**: `success`
  completo (`detect`, `plan`, `build`, `publish`, `pages/deploy` y
  `verify`, más `detect-next`). Reintentó fallidos recuperables
  (backoff vencido) con `max_packages=20`, `max_seconds=1500`,
  `max_bytes=0`.
  - Catálogo firmado: **506 filas** (+18 respecto a 488), inventario
    **584 paths** (+19 paths sin remociones).
  - Checkpoint-state firmado: `plan_closure=643`, `done_closure=506`,
    `failed_active=62`, `failed_recoverable=62`, `failed_permanent=0`,
    `pending_active=75`, `sync_complete=false`, `next_retry_at`
    `2026-12-21T07:44:50Z`, snapshot
    `c0f2455eb267e894d26790a7caa2710382ad0a3ad3c4d02e2b3611fcf53ce39b`.
  - Firmas ed25519 verificadas localmente: `catalog-x86_64.tsv`,
    `inventory-termux-tur-x86_64.json`,
    `checkpoint-state-termux-tur-x86_64.json` OK.
  - Paths nuevos verificados externamente: **19/19** narinfo 200 + NAR
    206 (`electron-jumbo`, `electron21`..`electron26`,
    `electron-jumbo-host-tools`, `electron-deps`, `electron-26-all`,
    `dbgate`, `deckcraft`, `davegnukem`, `dillo`, `efte`, `libsearpc`,
    `dosemu2`, `effectcraft`, `edex-ui`).
  - `checkpoint-failed-termux-tur-x86_64.tsv`: 62 filas (7 columnas).
- **Bootstraps candidato `v0.3.0-m21-rc1`**:
  - Runs `50751186101` (x86_64) y `50751189944` (aarch64) **success**
    (`validate` + `bootstrap`).
  - Assets publicados en la prerelease: `bootstrap-x86_64.tar.gz`
    113,818,819 bytes (sha256 `beef5adfa10c9282a50637956980c762274d40dcc7d7fa101a68e9e5146b9cec`)
    y `bootstrap-aarch64.tar.gz` 112,100,276 bytes (sha256
    `4f467df4eda16f6bcae2c390e19409ea9c91e7c1331501a4fabe3be55834062c`),
    con manifiestos `.json`, `.sha256` y firmas `.json.sig`; firmas
    ed25519 de ambos manifiestos verificadas OK, sha256/tamaño del
    manifiesto coinciden con los de `.sha256` y con el asset. Los
    tarballs completos no se descargaron localmente (regla de descargas
    ligeras); su hash completo queda por verificar en CI/dispositivo si
    se requiere instalación.
- **Pin del candidato**: asset `pin-termux-nix-v0.3.0-m21-rc1.json` en
  `catalog-snapshots` (no en `pins/` del repo). Snapshots protegidos:
  x86_64 `018415f7…` y aarch64 `9480d9d5…`; índices
  `narinfo-index-<arch>-<sid>.tar.gz` presentes. `site-data.py` sigue
  resolviendo `v0.2.2-m20` como release estable.
- **Siguiente**: run `50754138110` (TUR x86_64, misma política) lanzado
  tras verificar el lote #1; continuar lotes acotados hasta resolver
  los 62 recuperables + 75 pendientes (o clasificar fallos), luego TUR
  aarch64 (377 filas, 274 resolubles). No se promueve M21; B6 sigue
  pendiente.
- **Run `50754138110` (lote #2 TUR x86_64, commit `8fe0fa7`)**: **success**
  completo (`detect`→`detect-next`). Catálogo firmado **526 filas**,
  inventario **604 paths** (+20 sin remociones), checkpoint:
  `done_closure=526`, `failed_recoverable=44` (`retry_due=44`,
  `next_retry_at=""`), `pending_active=73`, `failed_permanent=0`,
  `sync_complete=false`, snapshot `c0f2455e…` (sin cambio upstream).
  Firmas ed25519 de catálogo/inventario/checkpoint OK y **20/20** paths
  nuevos verificados narinfo 200 + NAR 206 (designcraft, freeciv,
  freeciv-static, doukutsu-rs, fastcompmgr, ffmpeg7, ffmpeg5.1,
  filmcraft, github-desktop, gtkcord4, ffplayout, extremetuxracer,
  freetube, gridcraft, gnome-sudoku, gnome-mahjongg, gnome-chess, flare,
  gl-117, gdevelop). `checkpoint-failed`: 44 filas.
- **Run `50756435404` (lote #3 TUR x86_64)**: lanzado tras verificar el
  lote #2; al corte `queued`.
- **Run `50756435404` (lote #3 TUR x86_64, commit `8fe0fa7`)**:
  **success** completo. Upstream cambió de snapshot (`1921cdae…`);
  `plan_closure=644`, catálogo firmado **545 filas** (+19), inventario
  **626 paths** (+22 sin remociones), `done_closure=545`,
  `failed_recoverable=25` (`retry_due=25`, `next_retry_at=""`),
  `pending_active=74`, `failed_permanent=0`, `sync_complete=false`.
  Firmas ed25519 OK y **22/22** paths nuevos verificados narinfo 200 +
  NAR 206 (libcef/host-tools/for-brow6el/dev, cefsimple, lbreakouthd,
  hedgewars, lincity, imlib2, libftgl2, hurrican, joplin-desktop, hyper,
  manaplus, gwc, icewm, lierolibre, libheif, logseq, chromium-bsu,
  lightcraft, keyfinder-cli, effectcraft 0.27.0). `checkpoint-failed`:
  25 filas.
- **Run `50759358216` (lote #4 TUR x86_64)**: lanzado tras verificar el
  lote #3; al corte `queued`.
- **Run `50759358216` (lote #4 TUR x86_64, commit `8fe0fa7`)**:
  **success** completo. Catálogo firmado **563 filas** (+18), inventario
  **646 paths** (+20 sin remociones), `done_closure=563`,
  `failed_recoverable=9` (`retry_due=7`, `next_retry_at`
  `2026-12-21T08:33:31Z`), `pending_active=72`, `failed_permanent=0`,
  `sync_complete=false`, snapshot `1921cdae…`. Firmas ed25519 OK y
  **20/20** paths nuevos verificados narinfo 200 + NAR 206 (mockoon,
  octave/octave-x/octave-static/octave-x-static, mongodb-compass,
  neverball, openimageio, netron, naev, opencv, neverputt, openarena,
  mesa-zink y ICDs swrast/freedreno, megaglest, graphicsmagick,
  openclonk, mrrescue). `checkpoint-failed`: 9 filas.
- **Run `50760909407` (lote #5 TUR x86_64)**: lanzado tras verificar el
  lote #4; al corte `queued`.
- **Run `50760909407` (lote #5 TUR x86_64, commit `8fe0fa7`)**:
  **success** completo (con `retry_failed` aún no vencido, avanzó
  pendientes). Catálogo firmado **584 filas** (+21), inventario **668
  paths** (+22 sin remociones), `done_closure=584`,
  `failed_recoverable=8` (`retry_due=8`, `next_retry_at=""`),
  `pending_active=52`, `failed_permanent=0`, `sync_complete=false`,
  snapshot `1921cdae…`. Firmas ed25519 OK y **22/22** paths nuevos
  verificados narinfo 200 + NAR 206 (pingus, pulsar/static, ppsspp,
  php7/7.2/apache/fpm/pgsql, ardentryst, librequake, photocraft,
  redisinsight, pencil, openssl1.1, recoil, libgd, python-pygame,
  rawtherapee, python-kivy, redeclipse, quakespasm). `checkpoint-failed`:
  8 filas.
- **Run `50762234088` (lote #6 TUR x86_64)**: lanzado tras verificar el
  lote #5; al corte `queued`.
- **Run `50762234088` (lote #6 TUR x86_64, commit `8fe0fa7`)**:
  **success** completo con `retry_failed=true`. Catálogo firmado **604
  filas** (+20), inventario **692 paths** (+24 sin remociones),
  `done_closure=604`, `failed_active=0`, `failed_recoverable=0`,
  `failed_permanent=0` (`checkpoint-failed` = `# sin fallidos`),
  `pending_active=40`, `sync_complete=false`, snapshot `1921cdae…`.
  Firmas ed25519 OK y **24/24** paths nuevos verificados narinfo 200 +
  NAR 206 (responsively, nodejs 12/16, openssl1.1 tool/static,
  ruby-2/ruby-ri/ruby-is-ruby2, lure-of-the-temptress, libcaca,
  drascula, scorched3d, nub, flight-of-the-amazon-queen,
  gst-plugins-good, wxwidgets, rscode, rumdl, osmesa-zink,
  beneath-a-steel-sky, scummvm, webkit2gtk-4.1, pdfcraft, marsshooter).
- **Run `50764055255` (lote #7 TUR x86_64)**: lanzado tras verificar el
  lote #6 (40 pendientes restantes); al corte `queued`.
- **Run `50764055255` (lote #7 TUR x86_64, commit `8fe0fa7`)**:
  **success** completo. Catálogo firmado **624 filas** (+20), inventario
  **721 paths** (+29 sin remociones), `done_closure=624`,
  `failed_active=0`, `failed_permanent=0`, `pending_active=20`,
  `sync_complete=false`, snapshot `1921cdae…`. Firmas ed25519 OK y
  **29/29** paths nuevos verificados narinfo 200 + NAR 206 (simutrans,
  sdl-gfx/static, supertuxkart, trigger-rally, skyseg-ncnn, shark,
  seahorse-adventures, chromaprint, tabby/tabbyml, sonik, python-opencv,
  stash, searchandrescue, graphviz, serein, streamtube, webkitgtk-6.0,
  switcheroo, tmux-sixel, sdlpal, opencv-python, libncnn, mpv, libsixel,
  freedroidrpg, imagemagick, sdl3-ttf).
- **Run `50765345676` (lote #8 TUR x86_64, cierre de los 20 restantes)**:
  lanzado tras verificar el lote #7; al corte `queued`.
- **Run `50765345676` (lote #8 TUR x86_64, cierre)**: **success**
  completo. Catálogo firmado **644 filas** (= `plan_closure`), inventario
  **741 paths** (+20 sin remociones), `done_closure=644`,
  `failed_active=0`, `failed_permanent=0`, `pending_active=0`,
  **`sync_complete=true`** (`next_retry_at=""`), snapshot `1921cdae…`.
  Firmas ed25519 OK y **20/20** paths nuevos verificados narinfo 200 +
  NAR 206 (youtube-tui, xfdashboard/static, wordcraft, wine
  devel/stable/staging, vhs, ufoai, vectorcraft, wesnoth, upbrr, xonotic,
  xpenguins, virglrenderer-mesa-zink, zaz, vkquake, warmux, turbowarp,
  widelands). `checkpoint-failed` = `# sin fallidos`.
  - **Cierre TUR x86_64**: 644/644 paquetes, 741 paths publicados y
    verificados (565 en la verificación completa inicial + 176 nuevos
    verificados por lote: 19+20+22+20+22+24+29+20), 0 fallidos
    recuperables/permanentes. Estable sigue `v0.2.2-m20`; no se toca
    ninguna release publicada.
- **Run `50767731386` (primer lote TUR aarch64)**: lanzado tras cerrar
  x86_64, misma política (`max_packages=20`, `max_seconds=1500`,
  `publish=true`); aarch64 sigue en **377 filas** publicadas con 274
  resolubles nuevas (zlib/zlib-static aislados en `known_bad` por hash
  upstream 404); al corte `queued`.
- **Run `50767731386` (lote #1 TUR aarch64, commit `3c9d827`)**:
  **success** completo. Snapshot nuevo `d9c7057b…` (`plan_closure=650`);
  catálogo firmado **382 filas** (+5 sobre 377), inventario **413 paths**
  (25 paths nuevos respecto a `turpub3`), `done_closure=382`,
  `failed_active=0` (`checkpoint-failed` = `# sin fallidos`),
  `pending_active=268`, `sync_complete=false`. Firmas ed25519 OK y
  **25/25** paths nuevos verificados narinfo 200 + NAR 206 (pipewire,
  electron43, beets, firefox, abuse-frabs, bazel9, 3dstool, brave,
  chromium, browsh, libx265, another-redis-desktop-manager, blockbench,
  adwaita-icon-theme, boxedwine, bililive-go, blueprint-compiler, …).
- **Run `50769849523` (lote #2 TUR aarch64)**: **success** completo.
  Catálogo firmado **402 filas** (+20), inventario **433 paths** (+20 sin
  remociones), `done_closure=402`, `failed_active=0`,
  `pending_active=248`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **20/20** paths nuevos verificados narinfo 200 +
  NAR 206 (efte, dlib, electron21/22/jumbo/jumbo-host-tools/electron-deps,
  codex, dillo, deckcraft, davegnukem, doukutsu-rs, dpp, designcraft,
  edex-ui, dbgate, djstub/djstub-cross, clanbomber, effectcraft).
- **Run `50771272911` (lote #3 TUR aarch64)**: **success** completo.
  Catálogo firmado **422 filas** (+20), inventario **453 paths** (+20 sin
  remociones), `done_closure=422`, `failed_active=0`,
  `pending_active=228`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **20/20** paths nuevos verificados narinfo 200 +
  NAR 206 (freeciv/static, ffplayout, gl-117, electron24/25/26/26-all,
  feedr, freetube, ffmpeg7/5.1, gdevelop, fastcompmgr, electron23,
  filmcraft, flare, github-desktop, extremetuxracer, g-ir-scanner).
- **Run `50773086465` (lote #4 TUR aarch64)**: **success** completo.
  Catálogo firmado **442 filas** (+20), inventario **478 paths** (+25 sin
  remociones), `done_closure=442`, `failed_active=0`,
  `pending_active=208`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **25/25** paths nuevos verificados narinfo 200 +
  NAR 206 (libheif, gloox/static, itstool, hangover/hangover-wine, gwc,
  0ad, gridcraft, instfd, glib-bin, libxml2-python, libsearpc, hurrican,
  gnome-mahjongg, dosemu2, joplin-desktop, imlib2, hyper, icewm, gtkcord4,
  hedgewars, gnome-sudoku, gnutls, gnome-chess).
- **Run `50774733856` (lote #5 TUR aarch64)**: **success** completo.
  Catálogo firmado **462 filas** (+20), inventario **498 paths** (+20 sin
  remociones), `done_closure=462`, `failed_active=0`,
  `pending_active=188`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **20/20** paths nuevos verificados narinfo 200 +
  NAR 206 (lierolibre, manaplus, libcef-for-brow6el/dev/host-tools,
  cefsimple-for-brow6el, libmongoc/static, lightcraft, libxml2-python/
  static, libmongocrypt/static, logseq, marsshooter, libftgl2,
  keyfinder-cli, lincity, lbreakouthd, chromium-bsu).
- **Run `50777080839` (lote #6 TUR aarch64)**: **success** completo.
  Catálogo firmado **482 filas** (+20), inventario **520 paths** (+22 sin
  remociones), `done_closure=482`, `failed_active=0`,
  `pending_active=168`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **22/22** paths nuevos verificados narinfo 200 +
  NAR 206 (meli, codelldb, neverputt, mesa-zink + ICD swrast/freedreno,
  mongodb, notmuch, megaglest, nodejs 18/20/22/24, mongodb-compass,
  netron, neverball, libgmime, moviebox-tui, mockoon, naev, code-server,
  mrrescue).
- **Run `50778538997` (lote #7 TUR aarch64)**: **success** completo.
  Catálogo firmado **499 filas** (+17), inventario **539 paths** (+19 sin
  remociones), `done_closure=499`, `failed_active=3` (`failed_recoverable=3`,
  `failed_permanent=0`, `next_retry_at=2026-12-21T10:23:00Z`),
  `pending_active=148`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **19/19** paths nuevos verificados narinfo 200 +
  NAR 206 (partialzip, nodejs 12/16, opencv, openclonk,
  openssl1.1/tool/static, octave/octave-x/octave-static/octave-x-static,
  osmesa-zink, graphicsmagick, nub, openarena, ograph-rs, openimageio,
  pacutils).
- **Run `50779967695` (lote #8 TUR aarch64, `retry_failed=true`)**:
  publish y Pages **success**, `verify` falló de forma **transitoria**
  (Pages sirvió catálogo de 499 filas con la firma nueva: firma inválida
  durante >2.5 min); **rerun `--failed` success** (verify + detect-next).
  Estado firmado final: catálogo **516 filas** (+17), inventario **557
  paths** (+18 sin remociones), `done_closure=516`, `failed_active=3`
  (`openssl`, `openssl-static`, `openssl-tool`, `prefetch-failed`,
  intento 2, `next_retry_at=2026-12-21T10:36:50Z`), `pending_active=131`,
  `sync_complete=false`, snapshot `d9c7057b…`. Firmas ed25519 OK y
  **18/18** paths nuevos verificados narinfo 200 + NAR 206 externamente
  (php7, php7.2/apache/fpm/pgsql, python 3.13/ensurepip-wheels/
  cryptography/brotli, libgd, pybind11, ppsspp, photocraft, pdfcraft,
  pulsar/static, pingus, pencil).
- **Run `50782503739` (lote #9 TUR aarch64, `retry_failed=true`)**: **success**
  completo. Catálogo firmado **530 filas** (+14), inventario **571 paths**
  (+14 sin remociones), `done_closure=530`, `failed_active=6`
  (`openssl`/`openssl-static`/`openssl-tool` intento 3, `prefetch-failed`,
  `next_retry_at=2026-12-21T11:02:04Z`; `astrometry.net`/`-static`
  `transient:dep-blocked` por `python-fitsio`; `python-fitsio`
  `prefetch-failed` intento 1, `next_retry_at=2026-12-21T10:47:04Z`),
  `failed_permanent=0`, `pending_active=114`, `sync_complete=false`,
  snapshot `d9c7057b…`. Firmas ed25519 OK y **14/14** paths nuevos
  verificados narinfo 200 + NAR 206 (python-opengl, kivy, numpy/static,
  pandas, optree, ply, hf-xet, pillow, future, ml-dtypes, h5py,
  mitmproxy-wireguard, polars-runtime-32).
- **Run `50784152172` (lote #10 TUR aarch64, `retry_failed=true`)**:
  **success** completo. Catálogo firmado **550 filas** (+20), inventario
  **592 paths** (+21 sin remociones), `done_closure=550`,
  `failed_active=3` (`openssl`/`openssl-static`/`openssl-tool` intento 3,
  `prefetch-failed`, `next_retry_at=2026-12-21T11:02:04Z`),
  `pending_active=97`, `sync_complete=false`, snapshot `d9c7057b…`.
  `python-fitsio` y `astrometry.net`/`-static` se recuperaron. Firmas
  ed25519 OK y **21/21** paths nuevos verificados narinfo 200 + NAR 206
  (ardentryst, scipy 1.18.1/1/2, tls-client, python-pygame, astrometry.net
  y static, seledroid, python-fitsio, pycryptodomex, scikit-image,
  tiktoken, polars + runtime compat/64, python-static/tkinter,
  tokenizers, selenium-is-seledroid, pywavelets).
- **Run `50786494712` (lote #11 TUR aarch64, `retry_failed=true`)**:
  **success** completo. Catálogo firmado **567 filas** (+17), inventario
  **609 paths** (+17 sin remociones), `done_closure=567`,
  `failed_active=3` (`openssl`/`openssl-static`/`openssl-tool` intento 4,
  `prefetch-failed`, `next_retry_at=2026-12-21T11:49:37Z`),
  `pending_active=80`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **17/17** paths nuevos verificados narinfo 200 +
  NAR 206 (python-is-python3.10/11/12/13, python3.10/11/12/13 +
  tkinter/static, yt-dlp).
- **Run `50788647210` (lote #12 TUR aarch64)**: **success** completo.
  Catálogo firmado **587 filas** (+20), inventario **629 paths** (+20 sin
  remociones), `done_closure=587`, `failed_active=3` (openssl/static/tool
  aún `transient:unknown` en el estado de este run), `pending_active=60`,
  `sync_complete=false`, snapshot `d9c7057b…`. Firmas ed25519 OK y
  **20/20** paths nuevos verificados narinfo 200 + NAR 206 (python3.7/
  3.8/3.9 + static/tkinter/is-python, quakespasm, librequake, recoil,
  rebuild-detector, rawtherapee, redeclipse, redisinsight, responsibly).
- **Causa raíz de openssl y corrección (`ced631e`)**: los `.deb` de
  TUR aarch64 `openssl`/`openssl-static`/`openssl-tool` `1:3.5.2` dan
  HTTP 404 upstream (el índice TUR los declara, el Release `0.1` solo
  publica `3.0.3-1`). `build-catalog.sh` no pasaba `--prefetch-metrics`
  a `isolate-prefetch-failures.py`, por lo que el `permanent:http-404`
  real de `prefetch-debs.py` se registraba como `transient:unknown`.
  Corregido el paso de métricas y añadidos los 3 hashes exactos a
  `known_bad` de TUR (misma política que zlib: caduca si upstream corrige
  índice/versión; sin editar hashes). Tests unitarios 32/32 OK. El cierre
  TUR aarch64 pasa de 650 a 647 al excluir los 3 canarios openssl.
- **Run `50790285962` (lote #13 TUR aarch64, ya con `known_bad` openssl y
  fix de `error_class`)**: **success** final. Catálogo firmado **607 filas**
  (+20), inventario **653 paths** (+24 sin remociones), `plan_closure=647`
  (openssl/static/tool fuera del cierre), `done_closure=607`,
  `failed_active=0`, `pending_active=40`, `sync_complete=false`,
  snapshot `d9c7057b…`. El primer deploy de Pages falló por error
  transitorio de la API de Actions (`Fetching artifact metadata failed`);
  rerun `--failed` falló a su vez por dos artefactos `github-pages`
  duplicados; se borraron ambos artefactos efímeros del run y el rerun
  completó Pages + verify + detect-next. Firmas ed25519 OK y **24/24**
  paths nuevos verificados narinfo 200 + NAR 206 (scummvm, gst-plugins-good,
  ruby/ri/is-ruby2, freedroidrpg, rustc-nightly + cranelift, flight-of-the-
  amazon-queen, lure-of-the-temptress, sdl-gfx/static, rucola, rumdl,
  libcaca, sdlpal, wxwidgets, sdl3-ttf, scorched3d, beneath-a-steel-sky,
  rscode, drascula, seahorse-adventures, webkit2gtk-4.1). El TSV de
  fallidos quedó vacío (`# sin fallidos`).
- **Run `50795666275` (lote #14 TUR aarch64)**: **success** completo.
  Catálogo firmado **619 filas** (+12), inventario **673 paths** (+20 sin
  remociones), `plan_closure=647`, `done_closure=619`,
  `failed_active=8` (`failed_permanent=8`, `failed_recoverable=0`),
  `pending_active=20`, `sync_complete=false`, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **20/20** paths nuevos verificados narinfo 200 +
  NAR 206 (shark, supertuxkart, switcheroo, tmux-sixel, opencv-python
  variantes, imagemagick, tabby, sonik, chromaprint, graphviz, serein,
  libsixel, solana, libncnn, skyseg-ncnn, smartdns, stash, tabbyml,
  webkitgtk-6.0).
- **Fallos `permanent:http-404` del lote #14**: ahora la corrección de
  `error_class` registra los 404 como permanentes (antes eran
  `transient:unknown`). Los 8 paquetes (`searchandrescue`, `simutrans`,
  `streamtube`, `surreal`, `termux-install`, `trigger-rally`, `turbowarp`,
  `ufoai`) dieron HTTP 404 durante el prefetch en CI (12:03–12:04Z), pero
  al verificarlos externamente minutos después todos sus `.deb` responden
  **206** (redirección a `tur-dists/<pkg>/releases`), por lo que parecen
  404 transitorios de upstream/GitHub y **no** se añaden a `known_bad`.
  Se reintentarán explícitamente con `retry_permanent=true`.
- **Run `50799087014` (lote #15 TUR aarch64, `retry_permanent=true`)**:
  **success** completo. Catálogo firmado **639 filas** (+20), inventario
  **694 paths** (+21 sin remociones), `plan_closure=647`,
  `done_closure=639`, `failed_active=0`, `pending_active=8`,
  `sync_complete=false`, snapshot `d9c7057b…`. Los 8 `permanent:http-404`
  del lote #14 se recuperaron y construyeron (confirmando que eran 404
  transitorios upstream); no se añadieron a `known_bad`. Firmas ed25519 OK
  y **21/21** paths nuevos verificados narinfo 200 + NAR 206 (vhs, mpv,
  wesnoth, vkquake, vomit, searchandrescue, trigger-rally, wine
  stable/staging/devel, vectorcraft, termux-install, turbowarp, surreal,
  ufoai, upbrr, widelands, streamtube, warmux, simutrans,
  virglrenderer-mesa-zink). TSV de fallidos vacío.
- **Run `50803392074` (lote #16 TUR aarch64)**: **success** completo.
  Catálogo firmado **647 filas** (= `plan_closure`), inventario **702
  paths** (+8 sin remociones), `done_closure=647`, `failed_active=0`,
  `pending_active=0`, **`sync_complete=true`**, snapshot `d9c7057b…`.
  Firmas ed25519 OK y **8/8** paths nuevos verificados narinfo 200 + NAR
  206 (xonotic, zerotier-one, zaz, xfdashboard + static, wordcraft,
  xpenguins, youtube-tui). TSV de fallidos vacío.
- **TUR aarch64 cerrado (16 lotes acotados, todos con publish→Pages→verify)**:
  cierre final 647/647, 702/702 paths. Verificación completa final
  reproducible sin builds: `python3 scripts/m21-verify-pages.py --repo
  Leonisaurov/termux-nix --source termux-tur --arch both --check-nars
  --release-assets --out docs/evidence/m21-tur-final-2026-12-21.json`
  → **RC=0**; x86_64 644 filas/741 paths con **741/741** narinfo 200 +
  NAR 206, aarch64 647 filas/702 paths con **702/702** narinfo 200 + NAR
  206; firmas de catálogo/inventario/checkpoint-state OK y
  `sync_complete=true` en Release para ambas arquitecturas.
- **Candidato M21 sin cambios ni promoción**: prerelease
  `v0.3.0-m21-rc1`, bootstraps firmados y pin
  `pin-termux-nix-v0.3.0-m21-rc1.json` en `catalog-snapshots`; estable
  sigue `v0.2.2-m20` (`v0.2.1-m19` intacta). B6 (teléfono físico aarch64)
  sigue desconectado y es requisito para promover M21 a estable.

### M21 (sesión 27, corte 2026-12-21): RC2, latest corregido y CI enfocada verde

- **Corrección `releases/latest`** (`88c389c`): `repo-pilot.yml`,
  `catalog.yml`, `build.yml`, `cache.yml`, `repair-package.yml`,
  `publish-cache.sh` y `publish-s2.sh` publican con `--latest=false`;
  `bootstrap.yml` distingue tags prerelease (`*-rc*`/`*-alpha*`/`*-beta*`/
  `*-pre*`) con `--prerelease --latest=false` de estables con
  `--latest=true`. `v0.2.2-m20` restaurado como `isLatest`; API
  `releases/latest` devuelve `v0.2.2-m20`.
- **Manifiesto de candidato con snapshots definitivos** (`ce9c23b`, test
  `cdf58d7`): `scripts/candidate-manifest.py` + `.github/workflows/
  candidate.yml` verifican `termux-multiarch-latest.json` firmado, cada
  `checkpoint-state-<src>-<arch>.json` (identidad determinista
  `repo-sources.py snapshot_id`), inventario/catálogo y firmas Ed25519 de
  flake/catálogo/inventario/checkpoint, copian esos metadatos a nombres
  inmutables `source-<src>-<arch>-<sid>-*` en `catalog-snapshots` y generan
  `candidate-<tag>.json` y `pin-termux-nix-<tag>.json` firmados. Run
  `50891094434` success: 10 fuentes, 162 assets inmutables, 699 assets en
  `catalog-snapshots`; verificación posterior con `candidate-manifest.py
  verify` y `openssl pkeyutl -verify` OK; pin fuera de `pins/` para no
  alterar la release estable visible.
- **Release RC2**: `v0.3.0-m21-rc2` (prerelease, `--latest=false`, tag
  `d1d9f82`). Bootstraps `50891951154` x86_64 (sha256
  `f7abe9f57db734f691232a79169518839c8874f5422178c5bff0d9556e4aa0e9`,
  113935664 B) y `50891956412` aarch64 (sha256
  `d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12`,
  112136160 B) success; manifiestos `.json` y `.json.sig` verificados.
- **`flake-eval` reproducible** (`d1d9f82`): el workflow descarga
  `snapshot.json` y su firma, verifica el flake inmutable del snapshot en
  `catalog-snapshots` contra `snapshot.json` (sha256/tamaño + firma) y
  genera con `--reuse-flake-tar`; excluye la deriva del índice APT vivo
  (el run `50889157923` había omitido 710 paquetes por deriva, incluido
  `bash`, y fallado en `bashInteractive`). Runs `50891961587` (x86_64) y
  `50891967206` (aarch64): success `FAILS=0`.
- **Validación CI enfocada**: `m21migration` `50889179525` success
  `FAILS=0` (M20→M21, x11/root/glibc, coexistencia y rollback; commit
  `ce9c23b`, sin cambios de producto en `d1d9f82`); `repofull`
  `50894757471` success `FAILS=0` con bootstrap RC2 en x11, root, glibc,
  tur-on-device y tur-hacking; `lint` `50890987546`/`50891827699` success.
- **Fallo test y duplicados**: `candidate` `50889132198` falló por tmpdir
  `/tmp/opencode` del test (corregido en `cdf58d7`); el push del tag disparó
  runs duplicados de `build`/`catalog`/`lint`/`flake-eval` (workflows
  `push` sin filtro de rama), cancelados sin ejecutar builds pesados.
- **Evidencia**: `docs/evidence/m21-rc2-2026-12-21.json`.
- **Sin promoción**: B6 sigue bloqueado (`tx: no hay dispositivo adb
  online`, `adb devices` vacío); `pins/` intacto y `releases/latest` sigue
  `v0.2.2-m20`. M21 solo pasará a estable tras la matriz física aarch64 de
  RC2.

### M21 (sesión 28, corte 2026-12-22): matriz equivalente verde y promoción `v0.3.0-m21`

- **Matriz enfocada**: `m21-proot-matrix.yml` `50933022941` **success**
  (4 patas: NDK; AVD x86_64 4 KiB `repofull` RC2 con 5 fuentes
  `FAILS=0`; Fast+sim x86_64 `39 passed, 0 failed, 0 skipped`,
  `ns-fast-selinux-sim` 24 PASS hardlink `VERIFIED_SIMULATION`, política
  AOSP evaluada; MicroVM aarch64+Nix con `enforce_boot=1`, exec 20/20,
  Nix `PASS=26 FAIL=0`, corpus 11 PASS + hardlink `VERIFIED_KERNEL`).
- **Promoción**: `v0.3.0-m21` estable sobre `d1d9f82`, `releases/latest`;
  11 assets byte a byte de RC2 verificados por `promote-release.yml`
  `50935542442`; pin `pins/termux-nix-v0.3.0-m21.json` desde agregador
  `e7b06647…`; `site/data.json` regenerado (`previous_release=v0.2.2-m20`);
  48 tests de sitio/pins/retención OK.
- **Correcciones de CI**: resolución de symlinks absolutos del bootstrap
  RC2 en copia hardlink del entorno para corpus microVM, corpus antes de
  suites mutantes, layout sin PRoot hermano y `--env termux-nix`.
- **Límite**: B6 (teléfono físico aarch64) sigue desconectado; M21 se
  declara validado funcionalmente en matriz equivalente, no en teléfono;
  diferencias de kernel/vendor-policy documentadas en
  `docs/evidence/m21-final-2026-12-21.md`.
- **Evidencia**: `docs/evidence/m21-final-2026-12-21.json` y `.md`;
  `docs/releases/v0.3.0-m21.md`.

### M21 (sesión 29, corte 2026-12-22): detección de política del resolvedor y publicación reanudable

- **Implementado**: `policy_fingerprint` incluye
  `system_virtual_dependencies` y `verification`/`usable_on_device`/`trust`;
  `checkpoint-state` se publica al final (después del catálogo); 92 tests
  focalizados OK.
- **Validado en CI** (`docs/evidence/m21-resume-2026-12-22.json`):
  - `repo-sync` `50943381090`: detectó deriva real de TUR
    (`snapshot f408bcea…`), reutilizó 1043 paths, construyó 20 paquetes
    (36 NAR nuevos), publicó y Pages verificó 777/777 paths con firmas;
    `pending_active=104`, `sync_complete=false`.
  - `repo-sync` `50946685000`: seleccionado por `pendientes activos=104`,
    reutilizó 1079 paths (0 descartados), construyó 20 paquetes (25 NAR
    nuevos), verificó 802/802 paths; `pending_active=84`.
  - Ambos terminaron `success` con publish→Pages→verify y `detect-next`
    seleccionando el lote siguiente; publicación reanudable demostrada.
- **Pendiente**: drenar 84 paquetes activos de TUR x86_64; B6 sigue
  desconectado.

### M21 (sesión 30, corte 2026-12-22): drenaje TUR, transición atómica y sync continuo

- **Implementado** (`fad594b`, `cd559e5`): guarda `catalog-transition` en
  `repo-pilot.py` que conserva catálogo/flake firmados previos si un lote
  parcial de un snapshot nuevo omitiría nombres del cierre ya publicados
  (con firmas e inventario verificados; fallos permanentes no bloquean);
  `repo-sync.yml` programa por defecto build/publicación acotada y encadena
  lotes hasta `sync_complete=true` con `rate_limit`, backoff y tope.
- **Validado en CI** (`docs/evidence/m21-tur-drain-2026-12-22.json`):
  - Cadena automática de 5 lotes: `50953980196`→`50957203502`→`50958663943`
    →`50959743641`→`50960820361`, todos success; catálogo 560→579→599→619
    →636→641 sin decrecer (`missing_from_new=[]`), NARs verificados hasta
    905.
  - 3 HTTP 404 transitorios (`stern`, `turbowarp`, `wine-devel`) en
    `50959743641`; reintento explícito `50963422680` con
    `retry_permanent=true`: catálogo 641→644, inventario 908, **908/908**
    NARs verificados, estado firmado `done_closure=644`,
    `pending_active=0`, `failed_permanent=0`, `sync_complete=true`;
    `detect-next`=0 y `chain` skipped.
  - Detección fresca `50964995825` sobre `cd559e5`: `detect` success,
    `sync`/`detect-next`/`chain` skipped, `selected=[]` (idempotencia).
    Firmas locales OK; Pages narinfo `200` y NAR `206` para los 3 paquetes.
- **Pruebas locales**: `test_repo_pilot` + `test_repo_sync` 48 OK.
- **Límite**: B6 (teléfono físico) sigue desconectado; `v0.3.0-m21` y
  `pins/` intactos.
