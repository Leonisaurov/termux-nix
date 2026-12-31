# Workstream G — Robustez general y manejo de errores (2026-12-30)

## 1. Baseline, rama y SHAs

- **Baseline autoritativo verificado** (`git ls-remote origin refs/heads/main`):
  `8f922218c86af3a87806e5967f984dadd5adbe44` (incluye la integración
  cualificada de Workstream E `3caaefa562c0168f6daefa0cae220287dbc6178d`).
- **Rama**: `fix/audit-general-robustness` (aislada desde `origin/main`).
- **Worktree aislado**: `/home/leonisauro/Develop/Termux/wt-workstream-g`.
- **Commit de producción**: `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`
  (`fix(audit): harden metadata validation, filesystem error propagation and PATH normalization (Workstream G)`).
- **PR**: <https://github.com/Leonisaurov/termux-nix/pull/13>
  (`OPEN` contra `main`, **sin fusionar**).
- **Distribución pública**: `main` remoto sigue en
  `8f922218c86af3a87806e5967f984dadd5adbe44`; `v0.4.2-m22` sigue en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`. No se tocaron releases, tags,
  assets, snapshots, bindings, cachés públicos ni Pages.
- **Entorno de cualificación**: pruebas locales ligeras, validación estática
  y workflows no publicantes de GitHub Actions; posteriormente, con el
  teléfono conectado y autorizado por el usuario, validación física acotada en
  SM-G781U `ANON-DEVICE-01` (Android 13, aarch64, `uid=10780`, Python 3.14.11,
  bash 5.3.20) el 2026-12-31 (§10). No se ejecutó Docker/QEMU/MicroVM/AVD ni
  emulador local. No se modificó ningún parche nativo de C++ ni se requiere
  rebuild de Nix.

## 2. Disposición final

| ID | Disposición | Mecanismo | Evidencia |
|---|---|---|---|
| **TN-002** | **FIXED (source + regresiones + CI)** | Lectores/validadores de metadata y fronteras CLI rechazan JSON malformado, tipos raíz inesperados, campos obligatorios ausentes, tipos incorrectos, estructuras anidadas inválidas, versiones de schema no soportadas, claves duplicadas y metadata persistida truncada/ilegible con diagnóstico controlado y estado distinto de cero, sin mutar ni publicar. | `tests/test_closure_plan.py` (`ClosureInputRobustnessTests`), `tests/test_m22_env.py`, `tests/test_m13_profile.py` (`ProfileJsonRobustnessTests`), `tests/test_bootstrap_prefix.py`, `tests/test_maint_parity.py`, `tests/test_native_ux.py`, `tests/test_profile_migration.py`, `tests/test_repo_sources.py`, `tests/test_candidate_provenance.py`, `tests/test_candidate_manifest.py`, `tests/test_release_policy.py`, `tests/test_catalog_checkpoint.py`, `tests/test_site.py`, `tests/test_pages_cache.py`, `tests/test_remote_flake.py`, `tests/test_repo_sync.py`; suite completa y lint CI. |
| **TN-004** | **FIXED (source + regresiones + CI)** | Fallos de recorrido de filesystem, lecturas de metadata, escrituras/copias/renames, inspección de enlaces simbólicos y limpieza/restauración transaccional se propagan o se reportan de forma controlada en vez de convertirse en éxito/valor vacío. La caché de cierre E y la reconciliación incremental no usan inspección fallida como evidencia. | `tests/test_closure_plan.py` (`test_unreadable_catalog_disables_closure_cache`, `test_unreadable_metadata_or_generation_dir_fails_plan`), `tests/test_activation_cache_integrity.py` (recorrido de generación y snapshot de mantenimiento con directorios ilegibles), `tests/test_activation.py` (registro de alternativas ilegible), `tests/test_bootstrap_prefix.py` (fallo de `find` en `check_links`/`prepare`), `tests/test_m22_env.py` (fallo de restauración/limpieza conserva transacción), `tests/test_maint_parity.py`, `tests/test_native_ux.py`, `tests/test_termux_link.py`; suite completa y lint CI. |
| **GEN-001** | **FIXED (source + regresiones + CI)** | `scripts/profile-d-zz-termux-nix.sh` deja de partir PATH con `for _d in ${PATH-}` sin protección de glob; nuevo bucle con parameter expansion que no expande comodines ni cambia IFS/opciones del shell y conserva orden, filtros, espacios, duplicados, comodines literales y semántica de entradas vacías. | `tests/test_profile_path.py` (6 pruebas en bash/sh/dash con comodines con y sin coincidencia, espacios, duplicados, PATH ausente/vacío, entradas vacías, opciones del shell, `set -u` y source repetido); suite completa y lint CI. |

No se reabrieron NPS-006 (sigue **STAGED** / Recipe v4), el hueco de
**16 KiB** en Android ni H-006. La distribución pública y `v0.4.2-m22`
quedaron intactas.

## 3. TN-002 — JSON malformado y manejo de entradas inválidas

### Rutas de producción afectadas y causas raíz confirmadas

- **`scripts/termux-nix` (`profile_load`)**:
  - `python3 -c` se ejecutaba dentro de una sustitución de proceso
    (`< <(...)`) que descartaba su código de salida; el bloque Python hacía
    `except Exception: data = {}`. Un JSON inválido de `nix profile list
    --json` se convertía en un perfil vacío y la función devolvía 0.
  - Muchos llamadores usaban `profile_load || true`, incluido el guard de
    paquetes `Essential` en el backend legacy. Un fallo de lectura del perfil
    podía saltar ese guard o hacer que un `install`/`upgrade`/`list` tratara
    el perfil como vacío.
- **`scripts/termux-nix-closure.py` (`snapshot_manifest` y lectores de
  snapshot)**:
  - `snapshot_manifest` hacía `except Exception: data = {}` y escribía un
    snapshot vacío con código 0. El hook de perfil confiaba en ese código 0
    para construir `base`/solicitadas y podía planificar sobre un perfil
    incompleto.
  - `read_snapshot`, `read_path_list` y las lecturas de lista de candidatos
    lanzaban excepciones no controladas o ignoraban líneas inválidas.
  - `_closure_catalog_fingerprint` devolvía el literal `"unreadable"` ante un
    error de lectura y ese valor se usaba como huella válida de caché.
- **`scripts/termux-nix-env.py`**:
  - `_read_json_snapshot` devolvía `None` para JSON inválido/ilegible;
    `_recover_transaction` borraba silenciosamente un `tx.json` corrupto;
    `cmd_show` capturaba el error del spec guardado y lo presentaba como
    `(sin spec)`; `cmd_list` sustituía un fallo de `nix profile list` por
    `paths=[]`.
  - Faltaba validación estricta de UTF-8, claves duplicadas, NaN y tipos del
    spec/historial; `schema: true` pasaba `== 1`.
- **`scripts/termux-nix-bootstrap` (`freshness_classify`)**: `load()` capturaba
  cualquier excepción y devolvía `None`; un `bootstrap-artifact.json`
  instalado pero corrupto/ilegible se clasificaba como `initial`, y el
  llamador en `cmd_prepare` además hacía `2>/dev/null || printf 'initial'`.
  Eso podía autorizar un downgrade como si fuera instalación inicial.
- **`scripts/termux-nix-migrate-profile.py`**: `ProfilePlan.__init__` y
  `verify` llamaban `.get()` sin comprobar que el JSON raíz fuera objeto;
  elementos no-dict del manifiesto provocaban `AttributeError` en pasadas
  posteriores; las lecturas de `catalog.json`, `packages.tsv`, catálogo y
  plan no tenían manejo controlado.
- **`scripts/termux-nix-maint-compat.py`**: `candidate_store_dirs` capturaba
  `(OSError, ValueError)` y, ante un `manifest.json` ilegible o malformado,
  caía al journal como si el manifest faltara; `meta_of` ignoraba errores de
  lectura de `termux-meta`.
- **`scripts/termux-nix-reconcile.py`**: `profile_store_paths` hacía
  `except Exception: pass`; `read_alts`/`manual_map` devolvían vacío ante
  `OSError`; una escritura fallida de `activation.current` se ignoraba tras
  declarar `fixed`; `nix.conf` ilegible se ignoraba.
- **`scripts/termux-nix-profile-hook`**: `list_profile_paths` no validaba
  tipos de elementos/`storePaths`/rutas y no distinguía estructura inesperada;
  el plan S1 se parseaba sin validar objeto/listas.
- **`scripts/termux-link.py`**: el rollback hacía `json.loads` por línea sin
  validación de esquema; una línea truncada o un record inválido lanzaba una
  excepción no controlada y podía dejar el journal sin diagnóstico claro.
- **`scripts/repo-sources.py`**: `load_config` solo capturaba `OSError` y
  `JSONDecodeError` (no UTF-8 inválido, claves duplicadas/NaN), aceptaba
  `schema: true` y no validaba tipos de `repo_metapackages`/
  `system_virtual_dependencies`; `snapshot-id`/`inventory` usaban `json.loads`
  directo. Se reutiliza `SourceError` y la validación existente de GEN-006
  (`base_url`), sin crear un sistema de validación paralelo.
- **`scripts/repo-sync.py`**: `repo-sources.py` se carga dinámicamente y su
  `SourceError` escapaba de `main` como traceback.
- **`scripts/candidate-provenance.py`, `scripts/candidate-manifest.py`,
  `scripts/release-policy.py`**: JSON estricto (duplicados/constantes no
  JSON), `snapshot.json` de fixture sin captura en provenance, `size` booleano
  aceptado como int, y `openssl` ausente como error no controlado.
- **`scripts/catalog-checkpoint.py`, `scripts/pilot-checkpoint.py`,
  `scripts/repo-sync.py`**: UTF-8 inválido no controlado; en
  `catalog-checkpoint.py` `load_state` devolvía `{}` ante JSON corrupto y los
  subcomandos hacían `json.loads` directo.
- **`scripts/site-data.py`**: un `pins/*.json` corrupto se saltaba en
  silencio (podía elegir una release estable equivocada); la escritura de
  salida no era atómica ni capturaba errores.
- **`scripts/validate-pages-cache.py`, `scripts/prune-snapshots.py`,
  `scripts/gen-remote-flake.py`**: errores de lectura/JSON de assets,
  snapshot o índices no se convertían en diagnóstico controlado; tipos raíz
  inesperados y entradas de índice no-objeto no se rechazaban.

### Correcciones implementadas

- Se añadió parseo JSON estricto local en cada lector de metadata crítico
  (rechazo de claves duplicadas y `NaN`/`Infinity`) y captura explícita de
  `OSError`/`UnicodeDecodeError`/`JSONDecodeError`, con mensajes prefijados por
  el script y códigos de salida no cero.
- `scripts/termux-nix`:
  - `profile_load` valida `nix profile list --json` (objeto raíz, `elements`
    objeto, elementos objeto, `active` booleano, `storePaths` lista de rutas
    absolutas) y propaga el código de error del parser; `profile_load_or_empty`
    solo permite perfil vacío si el perfil realmente no existe, y
    `profile_load_or_die` se usa en consultas/mutaciones previas.
  - Las cargas posteriores a una mutación se comprobaron antes de revertir:
    los caminos `install`/`upgrade`/`reinstall`/backend legacy hacen rollback
    del perfil si la relectura falla, en lugar de abortar dejando la mutación.
  - El guard `Essential` ya no puede saltarse ante un fallo de lectura.
  - `s1_plan_extract` valida objeto y listas de strings; la resolución de
    enlaces del perfil está acotada a 40 saltos.
- `scripts/termux-nix-closure.py`:
  - `snapshot_manifest` falla cerrado ante manifiesto ilegible, JSON inválido,
    raíz no-objeto, versión distinta de 3, `elements` inválido, elemento no
    objeto, `active` no booleano, `storePaths` no lista o ruta inexistente;
    escribe el snapshot de forma atómica (tmp + `os.replace`) y nunca deja una
    salida parcial.
  - `read_snapshot`/`read_path_list`/`load_catalog`/`load_prev` usan lecturas
    comprobadas; las rutas de snapshot ausentes/formato inválido se rechazan
    en vez de tratarse como perfil vacío.
- `scripts/termux-nix-env.py`:
  - Specs, historial y `tx.json` se leen con JSON estricto y validación
    estructural; el spec guardado inválido falla en `show` y `apply` en lugar de
    presentarse como ausente.
  - Un `tx.json` corrupto **se conserva** como evidencia y provoca error
    controlado; las restauraciones de enlace fallidas conservan la transacción.
    La historia/spec inválidos se detectan antes de mutar el perfil.
  - `cmd_list` propaga errores; `load_saved_spec` distingue ausencia de fichero
    ilegible.
- `scripts/termux-nix-bootstrap`: `freshness_classify` distingue
  `missing`/`corrupt`/`unknown`; un manifiesto instalado corrupto devuelve
  `corrupt` y `enforce_freshness` lo rechaza con diagnóstico incluso con
  `--allow-downgrade`. Se eliminó el `2>/dev/null || printf 'initial'` del
  llamador.
- `scripts/termux-nix-migrate-profile.py`: lectura JSON estricta y comprobaciones
  de objeto/lista antes de `.get()`; elementos no-objeto se reportan como
  errores de plan y nunca llegan a `AttributeError`; escritura de salida
  controlada.
- `scripts/termux-nix-maint-compat.py`: manifest ausente sigue usando el
  journal (contrato existente), pero un manifest presente malformado/ilegible
  falla con `termux-nix maint error:`; los errores de recorrido de paquetes y
  de lectura de metadata se reportan con código 1.
- `scripts/termux-nix-reconcile.py`: manifest de generación inválido, registro
  de alternativas/`alternatives.current` ilegible y `nix.conf` ilegible se
  reportan como ítems de error; fallos de escritura de `activation.current` ya
  no se declaran `fixed`; copias de respaldo fallidas abortan la escritura.
- `scripts/termux-nix-profile-hook`: validación de `nix profile list --json` y
  del plan S1; fallos de retirada de generaciones intermedias se reportan y
  revierten el perfil; resolución de enlaces acotada a 40 saltos.
- `scripts/termux-link.py`: el journal se valida completamente antes de mutar;
  JSON inválido, tipo raíz incorrecto, `path`, `kind`, `sha256` o `source`
  inválidos devuelven error y conservan el journal. Un fallo de E/S durante
  link/rollback devuelve error controlado y conserva el journal.
- `scripts/repo-sources.py`: JSON estricto, validación de tipos adicionales y
  errores controlados en CLI; `scripts/repo-sync.py` traduce `SourceError`
  del módulo cargado dinámicamente a `repo-sync: ...` con rc 1.
- `scripts/candidate-provenance.py`, `scripts/candidate-manifest.py`,
  `scripts/release-policy.py`: JSON estricto, validación de `size`/`schema`,
  captura de `snapshot.json` de fixture y de `openssl` ausente.
- `scripts/catalog-checkpoint.py`: `load_state` distingue ausencia (permitida)
  de fichero existente corrupto (fallo controlado); `packages.json` se valida
  como objeto de entradas objeto; `main` captura errores controlados.
- `scripts/site-data.py`: pins corruptos fallan con `site-data: error:`;
  carga JSON estricta y escritura atómica.
- `scripts/validate-pages-cache.py`, `scripts/prune-snapshots.py`,
  `scripts/gen-remote-flake.py`: validación de tipos y errores de lectura/JSON
  controlados; `prune-snapshots` valida raíz de snapshot, entradas del índice
  y `assets-file`.

### Preservación de contratos previos

- Manifiesto firmado del bootstrap (Workstream A): sin cambios en
  `manifest_parse`, firma Ed25519, claves/valores permitidos ni compatibilidad
  schema 0/1. `tests.test_bootstrap_prefix` pasa completo.
- Validación de fuentes y persistencia atómica de snapshots (Workstream B):
  `repo-sources.py` conserva `validate_config`/`SourceError` y la ruta de
  staging + `_atomic_replace_dir`; se amplía su rigor de JSON y tipos.
- Procedencia y cualificación de candidatos (Workstream F): `candidate-info`,
  `release-policy` y schemas de evidencia conservan sus claves y reglas; las
  regresiones F pasan completas.
- GEN-006: la validación de `base_url` obligatoria sigue siendo la de
  `repo-sources.validate_config`; no se añadió otro validador de schema.

## 4. TN-004 — Manejo y propagación de errores de filesystem

### Rutas y causas confirmadas

- `scripts/termux-nix-closure.py`: `os.walk` de `path_files`/`payload_signature`
  ignoraba errores de subdirectorios; lecturas de metadata/control/termux-deps
  devolvían vacío ante `OSError`; `find`/snapshot y escrituras de salida podían
  ocultar errores; la huella de catálogo `"unreadable"` se aceptaba para caché.
- `scripts/termux-nix-activate`:
  - `_iter_find` no comprobaba el código de retorno de `find` (stderr iba a
    `/dev/null`), por lo que un snapshot de mantenimiento podía ser parcial.
  - `_load_manifest_map` convertía un fallo de lectura en un manifiesto vacío.
  - `iter_gen_files` ignoraba `OSError` de `os.scandir` y de entradas.
  - Las líneas bash `find "$GENERATION" ... || true` de activación fresca y
    delta aceptaban una lista parcial como completa.
  - El shim `update-alternatives` trataba un registro/`alternatives.current`
    ilegible como vacío y podía sobrescribir el registro.
- `scripts/termux-nix-env.py`: `_generation_links` ignoraba `OSError` (podía
  hacer creer que no había generaciones previas y borrar enlaces legítimos);
  `_cleanup_new_links` ignoraba fallos de `unlink`; `cmd_rollback` ignoraba el
  resultado de `_restore_profile_link`.
- `scripts/termux-nix-bootstrap`: `check_links`, la búsqueda de tipos
  especiales y la de bits setuid/setgid usaban `2>/dev/null`/`|| true`, de modo
  que un `find` fallido equivalía a árbol limpio; el llamador de frescura
  ocultaba errores con `2>/dev/null || printf 'initial'`.
- `scripts/termux-nix-reconcile.py`: errores de `os.walk`, de listado de
  snapshots y de escritura de `activation.current` se ignoraban o se
  convertían en listas vacías.
- `scripts/termux-nix-maint-compat.py`: `os.walk` de paquetes y de directorios
  explícitos ignoraba errores de recorrido.
- `scripts/termux-link.py`: `os.walk` y errores de E/S de rollback no se
  propagaban/controlaban; el journal podía perderse o quedar sin diagnóstico.
- `scripts/validate-pages-cache.py`: `os.walk` de narinfos ignoraba errores y
  `assets-file` ilegible no se traducía a `ValidationError`.
- `scripts/termux-nix` (`profile_current_path`) y hook (`resolve_link`):
  resolución de enlaces sin cota de saltos (podía entrar en ciclo sin fin).

### Correcciones implementadas

- **Recorridos fail-closed**: `os.walk(..., onerror=...)` en closure,
  maint-compat, reconcile y validate-pages-cache; `iter_gen_files` y
  `_iter_find` de la activación fallan ante error de recorrido; `find` bash de
  activación fresca/delta ya no usa `|| true`; `check_links`, tipos especiales
  y setuid/setgid del bootstrap fallan si `find` falla; el fallback de
  `-lname` solo se usa si `find` indica predicado no soportado.
- **Lecturas de metadata**: errores de lectura de `termux-meta`, campos de
  control, `termux-deps`, manifest de perfil, registro de alternativas,
  journal de activación y `assets-file` producen diagnóstico controlado en
  lugar de vacío. La ausencia esperada (p. ej. manifest ausente en un postinst
  fresco de maint-compat) mantiene su fallback documentado.
- **Escrituras/copias/renames**: escritura atómica y comprobada en snapshot de
  cierre, publish del registro de flakes y salida de site-data; fallo de
  backup de reconcile aborta la escritura; `activation.current` de reconcile se
  publica con tmp + `os.replace` y su fallo se reporta; errores de retirada de
  enlaces intermedios del hook se reportan y revierten; `_clear_transaction` y
  `_recover_transaction` de env conservan `tx.json` si no se pueden completar.
- **Limpieza transaccional vs best-effort**: se mantienen como best-effort
  explícito las cachés derivadas y limpiezas no autoritativas: escritura/prune
  de `closure-cache` (si falla se ignora y se ejecuta el cierre completo),
  publicación de `activate-cache` (si falla, una activación posterior hace
  reconciliación completa; la caché nunca es autoritativa), `log_event` de
  maint-compat y borrado de temporales en `finally`/traps. Un fallo de
  inspección, de metadata persistida o de write de estado/transacción no se
  clasifica como best-effort: falla cerrado y no autoriza mutación/publicación.
- **Caché de cierre E y reconciliación incremental**:
  - `_closure_catalog_fingerprint` devuelve `None` si el catálogo existe pero no
    se puede leer; `closure_query` no lee ni escribe caché en ese caso y ejecuta
    el cierre completo.
  - `_closure_roots_fingerprint` ya invalidaba la caché si `os.stat` falla; se
    mantiene.
  - `_closure_cache_read` solo reutiliza si el checksum, schema, store, raíces,
    huella, catálogo y existencia de todas las rutas valida; cualquier fallo de
    inspección produce miss y no se persiste una clave con huella inválida.
  - La activación usa `_validate_cache`/`_fast_delta_plan` con fallback a
    reconciliación completa ante caché ausente/corrupta/truncada; un error de
    recorrido en la generación o del prefijo durante el snapshot de
    mantenimiento aborta de forma controlada en vez de producir una lista
    parcial.
- **Enlaces simbólicos**: resolución acotada a 40 saltos en `termux-nix` y
  `termux-nix-profile-hook`; errores de `readlink` devuelven fallo controlado.
  `termux-link.py` valida el journal completo (incluidos enlaces) antes de
  revertir.

## 5. GEN-001 — Expansión no intencional de pathname en PATH

- **Componente original**: `scripts/profile-d-zz-termux-nix.sh`, líneas 8-19
  de
  <https://github.com/Leonisaurov/termux-nix/blob/9f7a871ba864b6cec5219a50998dddbe50aaeaf1/scripts/profile-d-zz-termux-nix.sh#L8-L19>.
- **Causa raíz confirmada**: el script hacía
  `IFS=:; for _d in ${PATH-}; do ...`. Asignar `IFS=:` no desactiva la
  expansión de nombres de ruta: un `*`, `?` o `[...]` literal en una entrada
  de PATH se expandía contra el directorio actual, sustituyendo el directorio
  de búsqueda previsto por los nombres de fichero coincidentes (o dejando de
  coincidir si no había match, con semántica dependiente del filesystem).
- **Corrección**: nuevo bucle con parameter expansion pura:
  `_rest=${PATH-}`, extracción de cada campo con `${_rest%%:*}` y
  `${_rest#*:}` y `case "$_d"` para aplicar exactamente los filtros existentes
  (`""`, `/data/data/com.termux/files/usr/bin`, `*/.nix-profile/bin`,
  `*/nix/var/nix/profiles/*/bin`). No usa globbing, no cambia `IFS`, no cambia
  `set -f`/otras opciones del shell y no lanza procesos externos en el arranque
  normal.
- **Semántica preservada**: `$PREFIX/bin` sigue primero; se conserva el orden,
  los duplicados, los directorios con espacios y los comodines literales; las
  entradas vacías se descartan igual que antes; `PATH` no definido produce solo
  `$PREFIX/bin`; el script es idempotente al sourcearse repetidamente.
- **Regresiones**: `tests/test_profile_path.py` ejecuta el script real con
  `bash`, `dash` y `sh` (según disponibilidad), con ficheros que coinciden con
  `*`, `A?` y `[A]A`, patrones sin coincidencia, espacios, duplicados,
  entradas vacías, `PATH` no definido, `set -u`, `IFS` personalizado,
  `set -f` fijado/desfijado y doble source.

## 6. Regresiones y resultados locales

### Comando de suite completa

```sh
TMPDIR=/home/leonisauro/Develop/.tmp/wt-workstream-g-tests \
  tcr -r 128M -c 4 -m 3G python3 -m unittest discover -s tests -q
```

Salida final (exit 0):

```
Ran 1493 tests in 923.311s

OK (skipped=1)
```

Nota de entorno: una ejecución previa con `TMPDIR` apuntando al `/tmp` tmpfs
del host falló únicamente con `OSError: [Errno 122] Disk quota exceeded` al
crear el fixture de 15 000 ficheros de `test_activation_perf`; se repitió en
un directorio temporal de disco y la suite completa pasó. En esa primera
ejecución el único fallo fue el umbral de tiempo de `test_activation_perf`
bajo contención del host; el test aislado pasó (`Ran 1 test in 23.705s OK`) y
la suite final con 4 hilos pasó completa.

### Batería focalizada de regresiones G

```sh
python3 -m unittest tests.test_profile_path \
  tests.test_closure_plan.ClosureInputRobustnessTests \
  tests.test_closure_plan.ClosureQueryCacheTests.test_unreadable_catalog_disables_closure_cache \
  tests.test_m22_env \
  tests.test_m13_profile.ProfileJsonRobustnessTests \
  tests.test_m13_profile.HookTests.test_hook_rechaza_json_invalido_de_profile_list_y_revierte \
  tests.test_termux_link tests.test_repo_sources.MetadataRobustnessTests \
  tests.test_pages_cache tests.test_activation_cache_integrity -q
```

Salida final (exit 0):

```
Ran 65 tests in 29.139s

OK
```

### Validación estática

```sh
python3 -m py_compile scripts/*.py tests/*.py
bash -n scripts/termux-nix scripts/termux-nix-activate \
  scripts/termux-nix-profile-hook scripts/termux-nix-bootstrap \
  scripts/nix-bootstrap-init
sh -n scripts/profile-d-zz-termux-nix.sh
git diff --check
```

Todas devolvieron exit 0 (`syntax-ok`, `diff-check-ok`). `shellcheck` no está
instalado en el host local; el lint de CI ejecuta ShellCheck sobre
`scripts/termux-nix` y `scripts/termux-nix-activate`.

## 7. CI no publicante (GitHub Actions)

Todos los workflows se ejecutaron sobre el commit de producción exacto
`be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`:

- `lint` push: run **52903519311** — **success**.
- `lint` pull_request (PR #13): run **52903567096** — **success**.
- `catalog` push: run **52903519380** — **success**; jobs `validate` y
  `check` success, `catalog` y `release` **skipped** (push no publica).
- `bootstrap-parity-qual` dispatch (no publica; x86_64 + aarch64):
  run **52905361830** — **success** (verificado en `<https://github.com/Leonisaurov/termux-nix/actions/runs/52905361830>`).

Sin publicación, sin promoción y sin modificar `main` ni `v0.4.2-m22`.

## 8. Limitaciones y declaraciones explícitas

- Se realizó validación física acotada en el teléfono (31 PASS / 0 FAIL, §10)
  usando solo directorios temporales bajo `$HOME/wg-qual`; el prefijo y perfil
  reales quedaron sin cambios (`default-2-link`). No se requiere rebuild nativo
  de Nix: no se cambiaron `packages/nix`, parches C++ ni mecanismos nativos.
  Los cambios de runtime se validaron además con la suite de tests local y CI
  no publicante.
- No se ejecutaron Docker, QEMU, MicroVM ni emuladores locales.
- NPS-006 permanece **STAGED** hasta la migración separada a Recipe v4; el
  hueco de 16 KiB en Android permanece abierto. No se declara elegibilidad de
  release estable.
- Los errores de cachés derivadas (closure cache, activate cache) y de
  logging/temporales no autoritativos siguen siendo best-effort deliberado y
  siempre degradan a camino completo o no bloquean una operación ya válida.
- Los tests de permisos usan `chmod 0` y se saltan como root; el runner local y
  GitHub Actions no son root.
- No se fusionó el PR y no se promovió/publicó ningún artefacto.

## 9. PR y estado de merge

- PR: <https://github.com/Leonisaurov/termux-nix/pull/13>
  (`fix/audit-general-robustness` contra `main`, estado `OPEN`).
- Resultado: listo para revisión del propietario; **no fusionar** sin su
  aprobación. La distribución pública y `v0.4.2-m22` no cambiaron.

## 10. Validación física acotada en SM-G781U (2026-12-31)

Con el teléfono físico conectado y autorizado por el usuario, se desplegaron
temporalmente los scripts de producción de `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`
en `/data/local/tmp/wg-scripts2.tar.gz` (sha256 del tar
`36d4242dac1ed0b7ef9ece94ac3310b61044a2e9dc29645830d239b3aa9998ef`,
extraído a `$HOME/wg-qual/scripts`) y se ejecutaron dos baterías acotadas.
Todas las pruebas usaron directorios temporales bajo `$HOME/wg-qual/work*`; no
se modificaron `$PREFIX` real, el perfil real, el store real ni la distribución
pública.

### 10.1 Batería principal

Comando remoto:

```sh
tx exec 'bash /data/local/tmp/wg-device-check.sh' --timeout-ms 300000
```

Salida (código remoto 0; log completo en
`docs/evidence/workstream-g-physical-2026-12-31/device-check.log`):

```text
== entorno físico
uid=10780 arch=aarch64 python=Python 3.14.11
bash=5.3.20(1)-release prefix_real=/data/data/com.termux/files/usr
perfil_real_antes=default-2-link
== GEN-001: PATH sin pathname expansion
PASS: GEN-001 bash PATH literal (/data/data/com.termux/files/usr/bin:/data/data/com.termux/files/home/wg-qual/work/glob/*:/data/data/com.termux/files/home/wg-qual/work/glob/A?:/data/data/com.termux/files/home/wg-qual/work/glob/no-match-*:/data/data/com.termux/files/home/wg-qual/work/glob/dir with spaces:/data/data/com.termux/files/home/wg-qual/work/glob/foo:/data/data/com.termux/files/home/wg-qual/work/glob/foo:/usr/bin|:)
PASS: GEN-001 sh PATH literal (/data/data/com.termux/files/usr/bin:/data/data/com.termux/files/home/wg-qual/work/glob/*:/data/data/com.termux/files/home/wg-qual/work/glob/A?:/data/data/com.termux/files/home/wg-qual/work/glob/no-match-*:/data/data/com.termux/files/home/wg-qual/work/glob/dir with spaces:/data/data/com.termux/files/home/wg-qual/work/glob/foo:/data/data/com.termux/files/home/wg-qual/work/glob/foo:/usr/bin|:)
PASS: GEN-001 bash source repetido y set -f preservado
PASS: GEN-001 sh source repetido y set -f preservado
== TN-002: termux-nix rechaza nix profile list --json inválido
PASS: TN-002 termux-nix JSON inválido (syntax, rc=1)
PASS: TN-002 termux-nix JSON inválido (top-list, rc=1)
PASS: TN-002 termux-nix JSON inválido (elements-list, rc=1)
PASS: TN-002 termux-nix JSON inválido (duplicate, rc=1)
PASS: TN-002 termux-nix JSON inválido (storepath-type, rc=1)
PASS: TN-002 termux-nix no creó perfil al fallar
== TN-002: closure snapshot fail-closed
PASS: TN-002 closure snapshot rechazado (syntax, rc=1)
PASS: TN-002 closure snapshot rechazado (top-list, rc=1)
PASS: TN-002 closure snapshot rechazado (version, rc=1)
PASS: TN-002 closure snapshot rechazado (element, rc=1)
PASS: TN-002 closure snapshot rechazado (storepaths, rc=1)
PASS: TN-002 closure snapshot rechazado (missing-path, rc=1)
PASS: TN-002 closure snapshot válido
== TN-002: termux-nix-env spec/tx corruptos
PASS: TN-002 env spec JSON inválido (rc=2)
PASS: TN-002 env tx corrupto conservado y error controlado (rc=1)
PASS: TN-002 env show detecta spec guardada corrupta (rc=2)
== TN-002: bootstrap freshness con metadata instalada corrupta
PASS: TN-002 freshness_classify corrupto -> corrupt
PASS: TN-002 enforce_freshness rechaza corrupto incluso con ALLOW_DOWNGRADE (rc=1)
== TN-004: recorrido ilegible en closure
PASS: TN-004 closure verify falla con generación ilegible (rc=1)
== TN-004: closure cache desactivada si catálogo ilegible
PASS: TN-004 closure no usa ni escribe caché con catálogo ilegible
== TN-004: maint-compat y reconcile con manifest corrupto
PASS: TN-004 maint-compat manifest corrupto falla controlado (rc=1)
PASS: TN-004 reconcile manifest corrupto se reporta como error (rc=1)
== TN-004: termux-link journal malformado
PASS: TN-004 termux-link journal malformado conservado (rc=1)
== comprobación de no mutación del prefijo/perfil real
PASS: prefijo/perfil real sin cambios (profile=default-2-link)
RESULTADO: PASS=28 FAIL=0
```

### 10.2 Batería de activación y shim de alternativas

Comando remoto:

```sh
tx exec 'bash /data/local/tmp/wg-device-check-activate.sh' --timeout-ms 300000
```

Salida (código remoto 0; log completo en
`docs/evidence/workstream-g-physical-2026-12-31/device-check-activate.log`):

```text
== TN-004: termux-nix-activate con generación ilegible
PASS: TN-004 activate falla con generación ilegible sin enlazar en /data/data/com.termux/files/home/wg-qual/work-act/act/usr (rc=1)
== TN-004: shim update-alternatives con registro ilegible
PASS: TN-004 shim alternatives rechaza registro ilegible y lo conserva (rc=1)
PASS: prefijo/perfil real sin cambios (profile=default-2-link)
RESULTADO: PASS=3 FAIL=0
```

Total físico: **31 PASS, 0 FAIL**. Al terminar se eliminó `$HOME/wg-qual`
y los temporales `/data/local/tmp/wg-*` y `/sdcard/wg-scripts.tar.gz`. La
comprobación final del dispositivo mostró `default-2-link` como destino del
perfil real y los mismos `stat` de `$PREFIX/nix/var/nix/profiles/default` y
`$PREFIX/nix/bin/termux-nix` antes/después:
`66325:1186048:18:2026-12-29 23:32:13.000000000 -0600` y
`66325:1186077:209797:2026-12-29 23:32:08.000000000 -0600`.

Las capturas de log y scripts reproducibles están en
`docs/evidence/workstream-g-physical-2026-12-31/` con `SHA256SUMS`.
