# Workstream E — Performance and resource efficiency (2026-12-30)

## 1. Baseline, rama y SHAs

- **Integración fuente cualificada**: `d4f138198f830d2884672afdf78d2a692289ec4e`.
- **`main` remoto verificado** (`git ls-remote origin refs/heads/main`):
  `1455ce0b432e95450f163e7e660fa8e2592c32fc` (preserva A+B+C+D+F).
- **Rama de trabajo**: `fix/audit-profile-performance`.
- **Worktree aislado**: `/home/leonisauro/Develop/Termux/wt-workstream-e`.
- **Commit de producción**: `8f2e2d508d8af1239032eec7dc92987a69ea5e5f`
  (`perf(workstream-e): incremental closure, indexed alternatives, bounded maint output, atomic profile plan`).
- **PR**: <https://github.com/Leonisaurov/termux-nix/pull/12>
  (`OPEN`, contra `main`, **sin fusionar**).
- **Distribución pública**: `main` sigue en `1455ce0…`; `v0.4.2-m22` sigue en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`. No se tocaron releases, tags,
  assets, snapshots, bindings, cachés públicos ni Pages. No se ejecutó
  Docker/QEMU/MicroVM/emulador local ni se modificó el teléfono físico.
- **Cualificación física**: ejecutada el 2026-12-31 en SM-G781U `ANON-DEVICE-01`
  con el binario Nix revisión 4 reconstruido en CI; logs en
  `docs/evidence/workstream-e-physical-2026-12-31/` y resumen en §8.
- **Benchmark emparejado**:
  - Baseline: `docs/evidence/workstream-e-2026-12-30/bench-baseline.json`
    (`git_head=1455ce0b432e95450f163e7e660fa8e2592c32fc`).
  - Candidato: `docs/evidence/workstream-e-2026-12-30/bench-candidate.json`
    (`git_head=8f2e2d508d8af1239032eec7dc92987a69ea5e5f`).

## 2. Disposición autoritativa

| ID | Disposición | Mecanismo corregido | Evidencia principal |
|---|---|---|---|
| **PERF-001** | **FIXED (source + local regressions + physical confirmation)** | Cierre incremental/cacheado por conjunto exacto de raíces inmutables; adición pura = cierre previo + cierre de raíces añadidas; cualquier otro caso (retirada, reemplazo, caché ausente/corrupta/incompleta, cambio de catálogo) cae a cierre completo; argumentos acotados por chunks. | `scripts/termux-nix-closure.py` (`closure_query`), `scripts/termux-nix-profile-hook` (`run_closure_plan`), `tests/test_closure_plan.py::ClosureQueryCacheTests`, `tests/test_m13_profile.py::HookTests::test_hook_cierre_incremental_solo_consulta_raiz_nueva`; benchmark PERF-001. |
| **PERF-002** | **FIXED (source + local regressions + physical confirmation)** | Registro `alternatives.tsv` parseado una vez por invocación y consultado con índices en memoria; `refresh()` y `cleanup_orphan_slaves()` dejan de escanear el registro por cada esclavo; formato, prioridades, selección manual/auto, esclavos compartidos, huérfanos, rollback y ficheros de usuario preservados. | `scripts/termux-nix-activate` (`write_alternatives_shim`, Python embebido), `tests/test_activation.py` (nuevos y existentes de alternatives), paridad old/new en 28 operaciones; benchmark PERF-002. |
| **PERF-004** | **FIXED (source + local regressions + physical confirmation)** | Captura en streaming con presupuesto de bytes (por defecto 65536, configurable con `TERMUX_NIX_MAINT_OUTPUT_BUDGET`), retención acotada cabecera+cola, marcador explícito de truncado, detección de errores enmascarados sobre todo el flujo (no solo lo retenido), rc del subproceso preservado, fallo cerrado del filtro y sin deadlocks de tubería. | `scripts/termux-nix-activate` (`_nix_activate.py::mode_capture`, `maint_invoke`, `run_maint`), `tests/test_activation.py::MaintenanceTests::test_salida_mantenimiento_acotada_y_error_tardio_detectado`, `test_salida_mantenimiento_acotada_conserva_fallo_de_script`; benchmark PERF-004. |
| **PERF-005** | **FIXED (source + CI native rebuild + physical qualification)** | Nueva primitiva nativa `--remove-element` repetible en `nix profile add` (parche 0008): retira del manifiesto y añade en una sola transacción/una sola generación. Hook y `termux-nix` la usan cuando el plan S1 tiene retiradas y altas; se conserva la primitiva simple cuando solo hay una parte. | `packages/nix/0008-termux-profile-hook.patch` (`CmdProfileAdd`), `scripts/termux-nix-profile-hook`, `scripts/termux-nix`, `tests/test_m13_profile.py::HookTests::test_hook_plan_combinado_es_una_sola_mutacion`, `PkgModernTests::test_upgrade_plan_combinado_batch_sin_remove_intermedio`, `test_patch_0008_expone_remove_element_atomico`; benchmark PERF-005; build nativo CI. |

PERF-003 y PERF-006 no se reabrieron. NPS-006 (STAGED/Recipe v4) y
la limitación 16 KiB de Android permanecen sin cambios.

## 3. Causas raíz y mecanismos de producción cambiados

### PERF-001 — consultas del cierre de perfil completo durante la reconciliación

- **Causa raíz**: `run_closure_plan()` en `scripts/termux-nix-profile-hook`
  recolectaba todas las raíces S1 activas del perfil actual y ejecutaba
  `nix-store --query --requisites` sobre todas ellas en cada mutación, aunque
  solo cambiara un paquete. Además construía la lista de argumentos sin cota.
- **Corrección**:
  - Nuevo subcomando `closure` en `scripts/termux-nix-closure.py`.
  - Caché por hash de `(schema, store real, sha256 de catalog.tsv, conjunto
    ordenado de raíces)`, con payload verificada por checksum, huella de
    las raíces y comprobación de que todas las rutas cacheadas siguen
    existiendo. Una entrada corrupta, incompleta, con rutas desaparecidas o
    con catálogo distinto se descarta.
  - Si el conjunto de raíces nuevas es una adición pura de un conjunto previo
    cacheado, reutiliza el cierre previo y consulta únicamente las raíces
    añadidas. Si falta caché previa, hay retiradas, reemplazos, altas y bajas
    mezcladas o falla cualquier validación, se recalcula el cierre completo.
  - Las consultas se trocean en chunks deterministas (`≤512` raíces y
    `≤65536` bytes por invocación) para evitar `ARG_MAX` ilimitado.
  - El planificador S1 B (proveedores virtuales, búsqueda acotada) y las
    referencias lógicas/inmutables D se ejecutan igual que antes sobre el
    cierre exacto; no se cachea el plan.
  - El hook llama al helper y conserva el mensaje y el fallo cerrado ante error
    de consulta; un fallo nunca escribe caché ni se reporta como éxito.

### PERF-002 — procesamiento cuadrático del registro de alternativas

- **Causa raíz**: el shim `update-alternatives` embebido en
  `scripts/termux-nix-activate` volvía a recorrer todo `alternatives.tsv`
  dentro de bucles anidados: `cleanup_orphan_slaves()` por cada esclavo
  antiguo, y `refresh()` por cada esclavo no activo (comprobación de esclavo
  activo y `slave_name_used_by_other_master`).
- **Corrección**:
  - El shim conserva la ruta pública, el aviso de versión y el mismo formato
    TSV/estado `$PREFIX/var/lib/termux-nix/alternatives.{tsv,current}`.
    El wrapper shell localiza `python3` (el motor ya lo exige y está en
    `scripts/system-seeds.txt`) y ejecuta una implementación Python única,
    sin registro paralelo.
  - `State.load()` parsea el registro una vez por invocación; `State` conserva
    el orden exacto de líneas y `build_index()` construye índices por maestro
    y por nombre de esclavo. `refresh()` y `cleanup_orphan_slaves()` operan
    sobre esos índices en tiempo lineal, preservando prioridades, empate
    determinista, selección manual/auto, esclavos compartidos, candidatos
    inexistentes/inactivos, limpieza de huérfanos y no borrado de entradas
    de usuario.
  - Se mantienen el lock por directorio con PID y liberación al fallar, la
    escritura atómica del registro/current y todos los mensajes y códigos de
    salida. La equivalencia old/new se verificó con 28 operaciones sucesivas
    comparando stdout/stderr/rc/registro/current/enlaces.

### PERF-004 — salida temporal sin cota en `run_maint()`

- **Causa raíz**: stdout+stderr del script de mantenimiento se redirigían a
  un fichero temporal sin límite y se reanalizaban después con
  `maint_output_has_error()`. El timeout no limita bytes; un script podía
  llenar disco y un error enmascarado fuera de la ventana retenida no se veía
  si se truncaba.
- **Corrección**:
  - `run_maint()` ejecuta el script dentro de una tubería cuyo consumidor es
    `capture` (en el helper Python embebido `_nix_activate.py`, o fallback
    awk equivalente cuando `TERMUX_NIX_ACTIVATE_PYTHON=0`).
  - El consumidor lee continuamente todo el flujo (sin bloqueo de tubería),
    detecta los mismos patrones de error enmascarado en **todas** las líneas,
    conserva como máximo un presupuesto de bytes (mitad inicial + mitad
    final; default 65536, override `TERMUX_NIX_MAINT_OUTPUT_BUDGET`), escribe
    un marcador explícito `salida de mantenimiento truncada: … bytes totales,
    presupuesto … bytes`, y registra estado `masked`/`truncated` en un
    fichero de estado acotado.
  - El código de salida del subproceso se obtiene de `PIPESTATUS[0]`; si el
    filtro falla se fuerza fallo cerrado. Se preservan `timeout`, señales y
    la limpieza de `maint-out.*`/`maint-status.*`. Los errores enmascarados
    detectados fuera de la ventana siguen produciendo `failed-masked` y nunca
    se convierten en éxito.

### PERF-005 — múltiples mutaciones intermedias del perfil

- **Causa raíz**: un plan S1 con `remove` y `add` ejecutaba por separado
  `nix profile remove` y `nix profile add`, creando generaciones
  intermedias y dos mutaciones del perfil. El shim idempotente previo no
  corregía este mecanismo.
- **Corrección nativa**:
  - `packages/nix/0008-termux-profile-hook.patch` añade a `CmdProfileAdd`
    el flag repetible `--remove-element <nombre-o-store-path>` y un bucle que
    retira esas entradas del `ProfileManifest` antes de construir/añadir los
    instalables; `updateProfile()` se llama una sola vez y conserva
    `termuxLockProfile`/`termuxActivateProfile` y la corrección H-001 del
    rollback.
  - `scripts/termux-nix-profile-hook` (`run_closure_plan`) y
    `scripts/termux-nix` (`pkg_install_modern`, `pkg_upgrade_modern`,
    `pkg_reinstall_modern`) usan una única llamada con `--remove-element`
    cuando hay retiradas y altas; si solo hay una parte, mantienen la
    operación nativa simple. Se preservan los locks A+C, el orden de
    indicadores de lock heredados, los marcadores de dependencia explícitos,
    los paquetes ajenos, identidades de flake, validación de colisiones y
    rollback.
  - `packages/nix/build.sh` sube revisión a `4` y el marcador a
    `m13 revision 4` para distinguir el binario nativo reconstruido.
- Se preserva el fallo cerrado ante errores; si el binario nativo antiguo no
  tuviera la primitiva, la operación combinada falla sin mutación y no se
  pretende atomicidad que no exista.

## 4. Mediciones antes/después emparejadas

Comando reproducible:

```sh
python3 tests/bench_workstream_e.py --root <checkout> \
  --out <result.json> --sizes 10,50,100,250,500
```

El script usa fixtures sintéticos deterministas, el mismo script de benchmark y
los mismos datos para baseline (`main` 1455ce0…) y candidato (8f2e2d5…). Los
tiempos son de pared/CPU del entorno local con Nix simulado; los conteos de
operaciones son deterministas. En PERF-001 el `nix-store` simulado tiene coste
fijo y el candidato añade el proceso del helper de caché: **no se afirma aquí una
reducción de tiempo de pared para PERF-001**; sí se demuestra la reducción
determinista de raíces consultadas y consultas en no-op. En PERF-002/004/005 la
mejora de tiempo y espacio sí se observa y se reporta.

### PERF-001

`entries` = paquetes previos; `profile_roots` = entries+1 (se añade uno nuevo).
Baseline consulta todas las raíces; candidato solo la nueva tras calentar la
caché, y 0 en la repetición no-op.

| entries | profile_roots | base consultas | base raíces | base wall s | base CPU s | base maxRSS kB | base no-op consultas | base no-op raíces | cand consultas | cand raíces | cand modo | cand wall s | cand CPU s | cand maxRSS kB | cand no-op consultas | cand no-op raíces |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| 10 | 11 | 1 | 11 | 0.370489 | 0.370301 | 25256 | 1 | 11 | 1 | 1 | incremental-add | 0.608786 | 0.602399 | 26908 | 0 | 0 |
| 50 | 51 | 1 | 51 | 0.396266 | 0.395651 | 25256 | 1 | 51 | 1 | 1 | incremental-add | 0.694034 | 0.687926 | 26908 | 0 | 0 |
| 100 | 101 | 1 | 101 | 0.422325 | 0.421521 | 25416 | 1 | 101 | 1 | 1 | incremental-add | 0.700663 | 0.693139 | 27064 | 0 | 0 |
| 250 | 251 | 1 | 251 | 0.492040 | 0.490026 | 25800 | 1 | 251 | 1 | 1 | incremental-add | 0.773487 | 0.764557 | 27508 | 0 | 0 |
| 500 | 501 | 1 | 501 | 0.638712 | 0.633687 | 27268 | 1 | 501 | 1 | 1 | incremental-add | 0.951007 | 0.939732 | 28972 | 0 | 0 |

### PERF-002

`--refresh-all` sobre:
- **slaves** (`sizes` primeros registros): 1 maestro, 2 candidatos, `entries`
  esclavos por candidato (`registry_rows = 2 + 2*entries`). Baseline escanea en
  bucle anidado esclavos no activos; candidato índice O(N).
- **masters** (`sizes` siguientes): `entries` maestros con 2 candidatos cada uno
  (`registry_rows = 2*entries`). Baseline reescanea el registro por cada maestro;
  candidato parsea una vez.

`registry_open_count` = número determinista de `openat()` de `alternatives.tsv`
observados con `strace -f -e trace=openat` (una apertura de más en baseline
equivale a un escaneo más de registro).

| entries | registry_rows | operación | base aperturas | base wall s | base CPU s | base maxRSS kB | cand aperturas | cand wall s | cand CPU s | cand maxRSS kB |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 22 | --refresh-all (slaves) | 15 | 0.246677 | 0.246474 | 27268 | 1 | 0.077997 | 0.068048 | 28972 |
| 50 | 102 | --refresh-all (slaves) | 55 | 1.512426 | 1.491339 | 27268 | 1 | 0.083294 | 0.077879 | 28972 |
| 100 | 202 | --refresh-all (slaves) | 105 | 4.043788 | 3.959445 | 27268 | 1 | 0.112257 | 0.100719 | 28972 |
| 250 | 502 | --refresh-all (slaves) | 255 | 19.732069 | 18.457435 | 27268 | 1 | 0.143715 | 0.129342 | 28972 |
| 500 | 1002 | --refresh-all (slaves) | 505 | 75.266202 | 67.235091 | 27268 | 1 | 0.218868 | 0.197504 | 28972 |
| 10 | 20 | --refresh-all (masters) | 41 | 0.443981 | 0.383920 | 27268 | 1 | 0.078564 | 0.069196 | 28972 |
| 50 | 100 | --refresh-all (masters) | 201 | 4.427344 | 3.789231 | 27268 | 1 | 0.085435 | 0.078410 | 28972 |
| 100 | 200 | --refresh-all (masters) | 401 | 12.749187 | 11.677600 | 27268 | 1 | 0.104882 | 0.095249 | 28972 |
| 250 | 500 | --refresh-all (masters) | 1001 | 79.239192 | 69.814759 | 27268 | 1 | 0.154567 | 0.139645 | 28972 |
| 500 | 1000 | --refresh-all (masters) | 2001 | 286.985564 | 258.791274 | 27268 | 1 | 0.248525 | 0.222047 | 28972 |

El JSON también registra `--query editor` para el escenario `slaves`; las
pérdidas de tiempo no crecen cuadráticamente en el candidato.

### PERF-004

Salida bruta sintética aproximada (líneas `printf '%0100d\n'`), script con
`exit 0` + error tardío `Traceback (most recent call last):` o `exit 7`.
`replay` = bytes de stderr del motor; `temp pico` = pico observado por polling de
`maint-out.*`/`maint-status.*`; `temp determinista` = tamaño final de fichero
de captura + estado al invocar directamente el helper candidato con la misma
entrada/presupuesto.

| caso | bruto aprox B | budget B | base replay B | base temp pico B | base truncado | base masked | cand replay B | cand temp pico B | cand temp determinista B | cand truncado | cand masked | cand engine rc |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|---|---|---:|
| output_1KiB_budget_4096 | 1024 | 4096 | 1717 | 1045 | False | True | 1717 | 1162 | 972 | False | True | 1 |
| output_1KiB_budget_65536 | 1024 | 65536 | 1718 | 1045 | False | True | 1718 | 1163 | 973 | False | True | 1 |
| output_64KiB_budget_4096 | 65536 | 4096 | 66156 | 65483 | False | True | 4915 | 4360 | 4326 | True | True | 1 |
| output_64KiB_budget_65536 | 65536 | 65536 | 66157 | 65483 | False | True | 66157 | 65603 | 57164 | False | True | 1 |
| output_1024KiB_budget_4096 | 1048576 | 4096 | 1049191 | 1048516 | False | True | 4919 | 4364 | 4328 | True | True | 1 |
| output_1024KiB_budget_65536 | 1048576 | 65536 | 1049192 | 1048516 | False | True | 66363 | 65809 | 65773 | True | True | 1 |
| output_1024KiB_budget_4096_exit7 | 1048576 | 4096 | 1049009 | 1048481 | False | False | 4772 | 4330 | 4328 | True | False | 1 |

Notas: el caso `64KiB_budget_65536` tiene salida real ligeramente inferior a
65536 B, por lo que correctamente **no** trunca en ambos lados. En todos los
casos con salida > presupuesto el candidato reporta truncado explícitamente,
mantiene detección de error enmascarado incluso cuando el `Traceback` queda
fuera de la ventana, y conserva `failed`/`failed-masked` en
`maintenance.log.tsv` (nunca convierte un fallo en éxito). No quedan ficheros
temporales `maint-out.*`/`maint-status.*` (`leftover_temp_files=0`).

### PERF-005

Reconciliación con retirada de `libdep 1.0` + alta de `libdep 2.0` y nueva
raíz que depende de `>=2.0`, sobre un perfil base de `entries` paquetes.
Baseline hace 2 mutaciones (`profile remove` + `profile add`) y crea 2
generaciones; candidato hace 1 mutación (`profile add --remove-element`) y
crea 1 generación.

| entries | base mutaciones | base remove | base add | base generaciones | base wall s | cand mutaciones | cand remove | cand add | cand generaciones | cand wall s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 2 | 1 | 1 | 2 | 0.601538 | 1 | 0 | 1 | 1 | 0.489971 |
| 50 | 2 | 1 | 1 | 2 | 0.651450 | 1 | 0 | 1 | 1 | 0.520949 |
| 100 | 2 | 1 | 1 | 2 | 0.773538 | 1 | 0 | 1 | 1 | 0.552919 |
| 250 | 2 | 1 | 1 | 2 | 0.779376 | 1 | 0 | 1 | 1 | 0.639760 |
| 500 | 2 | 1 | 1 | 2 | 1.046054 | 1 | 0 | 1 | 1 | 0.789877 |

En todos los casos el resultado final conserva `new_app` y `new_dep` y no
conserva `old_dep`.

## 5. Evidencia de regresión y correctitud transaccional

Comandos y resultados locales (sintéticos; sin dispositivo):

- `python3 -m unittest tests.test_closure_plan.ClosureQueryCacheTests -q`
  → **7 OK** (caché exacta, adición incremental, retirada/reemplazo,
  invalidación por catálogo, caché corrupta/incompleta, fallo no cacheado,
  chunking de argumentos).
- `python3 -m unittest tests.test_m13_profile -q` → **64 OK** (incluye
  hook add/remove/upgrade, cierre incremental, plan combinado batch,
  lock externo, rollback/fault recovery, primitiva nativa 0008).
- `python3 -m unittest tests.test_activation tests.test_maint_parity -q`
  → **140 OK** (motor de activación, mantenimiento, alternativas, rollback,
  paridad fast/fallback).
- `python3 -m unittest tests.test_m21_m22_upgrade
  tests.test_activation_lifecycle tests.test_activation_cache_integrity
  tests.test_activation_rollback_safety tests.test_activation_fault_recovery -q`
  → **54 OK**.
- `python3 -m unittest tests.test_activation_perf tests.test_native_ux
  tests.test_compat_gate tests.test_tools_payload -q` → **31 OK**.
- `python3 -m unittest discover -s tests -v` → **Ran 1450 tests in 621.722s, OK (skipped=1)**.
- `python3 -m py_compile scripts/termux-nix-closure.py
  tests/bench_workstream_e.py tests/test_closure_plan.py
  tests/test_activation.py tests/test_m13_profile.py` y `bash -n
  scripts/termux-nix scripts/termux-nix-activate
  scripts/termux-nix-profile-hook packages/nix/build.sh` → OK.
- `sh -n`/`bash -n` sobre el shim generado de `update-alternatives` → OK.
- Paridad old/new del shim de alternativas: 28 operaciones sucesivas
  (`--install`, `--query`, `--list`, `--set`, `--auto`, `--refresh-all`,
  `--remove`, `--remove-all`, errores de prioridad y candidato inexistente)
  → `EQUIVALENT` (stdout, stderr, rc, registro, current y enlaces idénticos).

Cobertura de los casos pedidos:

- Adición pequeña a perfil grande: `test_hook_cierre_incremental_solo_consulta_raiz_nueva`.
- Retirada y reemplazo de dependencias: `ClosureQueryCacheTests.test_removal_and_replacement_fall_back_to_full`, `test_m13_profile` replacement tests.
- Cambio de catálogo e invalidación de caché: `test_catalog_change_invalidates_cache`.
- Referencias históricas inmutables: regresiones D existentes en `test_closure_plan` (`NPS-015`) y contrato de cierre sin sustituir referencias embebidas.
- Reconciliación de proveedor alternativo: tests B (`NPS-001/002/004/016`) en `test_closure_plan` y `test_m13_profile`.
- Prioridad/orphan cleanup de alternatives: `test_alternatives_registro_grande_indexado_prioridad_y_huerfanos`, `test_update_alternatives_*`, `test_update_alternatives_respeta_fichero_usuario_al_retirar`.
- Truncado de salida de mantenimiento y error tardío: `test_salida_mantenimiento_acotada_y_error_tardio_detectado` (fast y fallback; incluye `dpkg: error` fuera de ventana).
- Código de salida fallido de mantenimiento: `test_salida_mantenimiento_acotada_conserva_fallo_de_script`.
- Adiciones+retiradas combinadas: `test_hook_plan_combinado_es_una_sola_mutacion`, `test_upgrade_plan_combinado_batch_sin_remove_intermedio`, `test_patch_0008_expone_remove_element_atomico`.
- Contención de lock nativo: `HookTests` de locks/rollback existentes y `test_patch_rollback_toma_lock_antes_de_switch`.
- Reconciliación interrumpida/rollback: `test_activation_fault_recovery`, `test_sigterm_during_postinst_rolls_back`, `test_fallo_cierre_*`, `test_fallo_de_activacion_revierte_perfil`.
- Consistencia de activación: `test_remove_activa_delta_y_actualiza_current`, `test_mismo_target_llama_al_motor_para_verificar_enlaces`, `test_upgrade_deja_una_sola_generacion_visible_y_conserva_procedencia`.
- No-op repetido: `repeated_noop_closure_query_invocations=0` en el benchmark PERF-001 y `test_second_activation_does_not_rewrite_identical_shims`.

## 6. CI

Todos los runs apuntan al SHA de producción
`8f2e2d508d8af1239032eec7dc92987a69ea5e5f`:

| Workflow / evento | Run | Resultado | Detalle |
|---|---|---|---|
| `lint` push | `52860593770` | **success** | `<https://github.com/Leonisaurov/termux-nix/actions/runs/52860593770>` — syntax check, `unittest discover -s tests -v` (1450 tests OK, skipped=1), ShellCheck. |
| `lint` pull_request (PR #12) | `52860768103` | **success** | `<https://github.com/Leonisaurov/termux-nix/actions/runs/52860768103>` — mismo gate en el PR. |
| `build` pull_request (PR #12) | `52860767972` | **success** | `<https://github.com/Leonisaurov/termux-nix/actions/runs/52860767972>` — `plan` success; `build (x86_64, nix, true, true, true)` success; `build (aarch64, nix, true, true, true)` success; `Validate ELF` y upload OK; publicación no ejecutada (evento pull_request). |
| `build` push | `52860593766` | **success** | `<https://github.com/Leonisaurov/termux-nix/actions/runs/52860593766>` — `plan` success; `build (x86_64, nix, true, true, true)` success; `build (aarch64, nix, true, true, true)` success; `Validate ELF` y upload OK; publicación no ejecutada (evento push). |
| `bootstrap-parity-qual` workflow_dispatch | `52862277856` | **success** | `<https://github.com/Leonisaurov/termux-nix/actions/runs/52862277856>` — `qualify (x86_64)` success y `qualify (aarch64)` success; sin publicación. |

No se ejecutó `m22-declarative`/`android-emulator` contra esta rama porque
dependen de un bootstrap público con Nix `2.36.0-3` (sin la primitiva nativa
nueva) o de publicar un candidato, lo que no está autorizado; la validación
física del binario reconstruido queda en §8. `bootstrap-parity-qual` sí
ejercitó la construcción del bootstrap y la ejecución del hook/helper con Nix
real en ambos arches.

## 7. Cambios de integración nativa de Nix

- Archivo: `packages/nix/0008-termux-profile-hook.patch`.
- Cambio: en `CmdProfileAdd` se añade el flag repetible
  `--remove-element <nombre-o-store-path>` y la retirada previa de esos
  elementos del `ProfileManifest`; ambas partes se aplican con un único
  `updateProfile()` y una sola generación.
- Se aplica sobre Nix 2.36.0 con el parche 0008 previo ya integrado; hunk de
  rollback/H-001 intacto (`setenv` antes de `lockProfile`, restauración del
  flag previo, `TERMUX_NIX_PROFILE_LOCKED=1` respetado por `lockProfile`).
- `packages/nix/build.sh`: `TERMUX_PKG_REVISION=4`,
  `termux-nix-build m13 revision 4`.
- Rebuild y ELF validados por `build.yml` run `52860767972` (x86_64 y
  aarch64 success). Artefactos descargados del run y verificados localmente:
  - `nix_2.36.0-4_x86_64.deb` sha256
    `a108206f6c9c8a86366122fd39a9690dc3e752964fa25636ca1bda7e0289bebf`;
    `usr/bin/nix` ELF 64-bit x86-64 Android 24, `strings` contiene
    `remove-element` y `Remove a profile element (name or store path) before
    adding, in the same generation.` (1 coincidencia).
  - `nix_2.36.0-4_aarch64.deb` sha256
    `5edd58fc0860460a18edf46978cd6af22e49d815bd660c823ffabdf133617810`;
    `usr/bin/nix` ELF 64-bit ARM aarch64 Android 24, mismas cadenas
    nativas verificadas.
- El binario nativo reconstruido se desplegó de forma reversible en el store
  real del teléfono para la cualificación física (§8) y se retiró al
  restaurar el entorno; **no se publicó** en `nix-debs`.

## 8. Cualificación física en dispositivo Android (2026-12-31)

### 8.1 Dispositivo y artefacto

- **Dispositivo**: Samsung SM-G781U `ANON-DEVICE-01`
  (`ro.product.device=r8q`), Android 13 (`ro.build.version.sdk=33`),
  `arm64-v8a`, `PAGE_SIZE=4096`, kernel Linux `4.19.113` aarch64 Android,
  Termux uid `u0_a780` (`untrusted_app_27`), vía ADB + Termux Bridge
  (`tx status`: `ok puerto=9077 pid=7193 version=1`).
- **Artefacto nativo**: `nix_2.36.0-4_aarch64.deb` del run de CI
  `52860767972` (`headSha=8f2e2d508d8af1239032eec7dc92987a69ea5e5f`).
  - SHA-256 esperado y obtenido:
    `5edd58fc0860460a18edf46978cd6af22e49d815bd660c823ffabdf133617810`.
  - `usr/bin/nix` ELF 64-bit ARM aarch64 Android 24, sha256
    `9d8af7e19d6a1961487a16a8bce3d41e34756c619c94f34ad763e7a826b4e7b6`;
    `strings` contiene `remove-element` y `Remove a profile element (name or
    store path) before adding, in the same generation.`
  - Registrado en store real como
    `/data/data/com.termux/files/usr/nix/store/qyzyf6gqv2l37lvjafl4xir3pgg843b0-nix-2.36.0-termux`
    (`nix-store --add-fixed --recursive sha256`, `termux-meta`:
    `pkg=nix`, `version=2.36.0-4`, `arch=aarch64`, `nix-store --verify-path`
    rc=0). Los enlaces de `$PREFIX/bin/nix*` y `$PREFIX/lib/libnix*.so` se
    dirigieron a ese store path y `nix profile add --help` mostró
    `· --remove-element element`. `$PREFIX/bin/nix --version` y `nix-store
    --version` devolvieron `nix (Nix) 2.36.0`.
- **Scripts de gestión**: se desplegaron las versiones de la rama en
  `$PREFIX/nix/bin/` con hashes verificados:
  `termux-nix f78e6252…a6e2b`, `termux-nix-activate 00758221…81813`,
  `termux-nix-closure.py 680fdcb1…55a9`,
  `termux-nix-profile-hook c269919c…deaf21`.
- **Respaldo**: `$HOME/we-qual/backup/` con scripts, `update-alternatives`,
  `prefix-links.tsv` (destinos previos), estado de activation y perfil.
- **Aislamiento**: la sesión mutó un prefijo/perfil controlados en
  `$HOME/we-qual/sandbox/usr` (`.../nix/var/nix/profiles/default`) usando el
  store real y el binario Nix revisión 4 real; el perfil por defecto real
  (`default-2-link` → `hqkqci173…-profile`, 109 elementos,
  `activation.current` vacío, `$PREFIX/bin/update-alternatives` original) no
  se modificó.

### 8.2 PERF-001 en el dispositivo

Se sembró un perfil controlado con 20 raíces sintéticas S1 más la entrada
canónica de flake `termux#zlib` (21 elementos). Primera ejecución del hook
(cierre en frío) con consulta completa: `roots_total=22`,
`roots_submitted=22`, `query_invocations=1`, `mode=full`.

- **Adición pequeña** (`newroot`): `roots_total=23`, `paths_total=23`,
  `roots_submitted=1`, `query_invocations=1`, `cache_hit=true`,
  `mode=incremental-add`, `duration_s=0.132957`; se creó exactamente
  `default-5-link` (una generación) y se activó
  `share/we-qual-test/newroot.txt`. Tiempo de pared del comando (incluyendo
  activación real del motor en el dispositivo): `28.597971865 s`
  (`timing: total 10.212 s` del motor).
- **No-op repetido** (hook sobre el mismo perfil/generación):
  `mode=cache`, `query_invocations=0`, `roots_submitted=0`,
  `cache_hit=true`, `duration_s=0.007775`; rc=0, mismos `default-*-link`,
  mismo `activation.current`, sin generación nueva. Pared medida:
  `20.411652024 s` (la variabilidad es del entorno del dispositivo;
  `timing: noop_check 0.960 s`, `timing: total 0.960 s`).
- **Invalidación de caché** (se eliminó `$STATE_DIR/closure-cache`):
  `mode=full`, `roots_total=23`, `roots_submitted=23`,
  `query_invocations=1`, `cache_hit=false`, `duration_s=0.184940`; rc=0, sin
  generación nueva, `activation.current` coherente.
- **Reemplazo/retirada** (perfil pasa de 23 raíces con `newroot` a 23 raíces
  con `replacement` mediante `nix profile add --remove-element newroot --
  replacement`): `mode=full`, `roots_submitted=23`, `query_invocations=1`,
  `cache_hit=false`; manifiesto final: `newroot_present=false`,
  `replacement_present=true`, `dep1_present=true`, 23 elementos. Tiempo de
  pared: `29.025258791 s`.

### 8.3 PERF-005 en el dispositivo

Sobre el perfil controlado se añadió `weperf-app 1.0` cuyo NAR referencia
`weperf-dep 2.0` y cuyo `control/depends` exige
`weperf-dep (>= 2.0)`, con `weperf-dep 1.0` ya activo como dependencia
automática (sin marcador explícito).

- **Una sola mutación reconciliada**: el log del wrapper nativo registra la
  llamada padre `profile add … app` y después exactamente
  `profile add … --remove-element <store-weperf-dep-1.0> -- <store-weperf-dep-2.0>`
  (sin `profile remove`), seguida de `profile list`. La salida nativa muestra
  `removing 'termux-weperf-dep'` y el hook
  `termux-nix-profile-hook: plan S1: reconciliando 1 retiradas y 1 altas en una generación`.
- **Una sola generación visible nueva**: antes `default-5-link`; tras la
  transacción `default-7-link`, con `default-6-link` (la generación
  intermedia creada por la llamada padre) retirada por el hook. El perfil
  final y `activation.current` apuntan ambos a
  `/data/data/com.termux/files/usr/nix/store/apnw12862hipisn01xasiylk3p9b2y5d-profile`.
- **Manifiesto final correcto**: 24 elementos; `termux-weperf-app` y
  `termux-weperf-dep` (`2.0`) presentes; `dep1_present=false`; las 20 bases
  y la entrada canónica `zlib` (`originalUrl=flake:termux`,
  `attrPath=packages.aarch64-android.zlib`) se conservan; el fichero activado
  `share/we-qual-test/app-dep-ref.txt` contiene la ruta de `dep2`.
- **Datos del cierre en esa operación**: `roots_total=24`, `paths_total=25`
  (incluye `dep2` en el cierre), `roots_submitted=1`, `query_invocations=1`,
  `cache_hit=true`, `mode=incremental-add`, `duration_s=0.141219`.
- **Rollback nativo**: `nix profile rollback --profile <sandbox>` rc=0,
  pared `15.095538215 s`; salida `switching profile from version 7 to 5`;
  perfil vuelve a `default-5-link` →
  `bqvrv3v1fnsmiy00vwpxck0lj0mpjv3g-profile`; `activation.current` coincide;
  manifiesto con 23 elementos: `dep1_present=true`, `dep2_present=false`,
  `app_present=false`, `newroot_present=true`. Solo se registró la llamada
  `profile rollback` (sin autointerbloqueo).
- **Locks y consistencia**: tras la secuencia, `ACT_MATCHES_PROFILE=yes`;
  `.usr.bootstrap.lock`, `lock.flock` y `activate.lock` libres (se comprobó
  con `flock -n`), sin procesos residuales. La operación combinada nativa usó
  la primitiva `--remove-element` en un único `updateProfile()` y respetó
  `TERMUX_NIX_PROFILE_LOCKED=1` / `TERMUX_NIX_NO_ACTIVATE=1` del hook.

### 8.4 PERF-002 en el dispositivo

El shim `update-alternatives` generado por el motor nuevo en el prefijo
controlado (sha256 `94655021170fdabd37246e497b439f797dcb921fe939db0c4dc5efaf78464af1`)
contiene la implementación Python (`class State`, `def refresh`, `def
cleanup_orphan_slaves`). Secuencia ejecutada con entradas controladas:

- dos candidatos del maestro `wequal-editor` (prioridades 10 y 20; el 20
  gana), esclavo `wequal-editor.1.gz`: selección automática correcta;
- `--set` manual al candidato 10: maestro y esclavo cambian;
- `--auto`: vuelve al candidato 20;
- `--query wequal-editor`: salida completa con ambos candidatos y esclavo;
- `--remove wequal-editor <candidato 20>`: cae al candidato 10 y actualiza el
  esclavo;
- `--remove wequal-editor`: desaparecen maestro, enlace público y esclavo
  huérfano; el registro queda vacío para ese maestro;
- fichero propiedad del usuario en la ruta pública: tras `--remove
  wequal-user`, el fichero regular conserva `user-owned-content`, el enlace de
  `etc/alternatives` desaparece y el registro queda limpio.

Resultado: `PERF2_OK`.

### 8.5 PERF-004 en el dispositivo

Ejecutado con el motor nuevo real y `TERMUX_NIX_MAINT_OUTPUT_BUDGET=1024`
sobre fixtures controlados (script de mantenimiento real en Termux):

- **Línea muy larga (8200 bytes) + `Traceback` final sin newline final**:
  rc=1, `STDERR_BYTES=1819`, marcador
  `salida de mantenimiento truncada: 8235 bytes totales, presupuesto 1024 bytes; se conservan 512 iniciales y 512 finales`,
  `MASKED=1`, `maintenance.log.tsv` con `failed-masked`, `LEFTOVER=0`.
- **Línea muy larga (8200 bytes) única, sin newline final, salida 0**:
  `maintenance.log.tsv` `ok`, `STDERR_BYTES=1501`, truncado explícito,
  `MASKED=0`, sin falso error enmascarado, fichero del paquete activado,
  `LEFTOVER=0`.
- **Captura directa del helper embebido** (entrada de 8192 bytes en una sola
  línea sin newline, presupuesto 1024): fichero de salida `1167` bytes =
  `512` cabecera + `512` cola (presupuesto de payload `1024`) + `143` bytes
  de marcador; fichero de estado `83` bytes; marcador exacto
  `[termux-nix-activate: salida de mantenimiento truncada: 8192 bytes totales, presupuesto 1024 bytes; se conservan 512 iniciales y 512 finales]`;
  `masked=0`, `truncated=1`. Por tanto el presupuesto configurable es de
  payload (1024 B) y el overhead acotado añadido es el marcador (143 B) más
  metadatos de estado (83 B); el total retenido (~1250 B) no depende del
  tamaño de la salida bruta.

### 8.6 Estado final del dispositivo (restaurado)

- Se restauraron los enlaces de `$PREFIX/bin/nix*` y
  `$PREFIX/lib/libnix*.so` desde `backup/prefix-links.tsv`: apuntan de nuevo
  a `n2fr2xq364bch8i36vb26dyv5zlfyhjc-nix-2.36.0-termux` (Nix 2.36.0-3).
- Se restauraron los scripts de `$PREFIX/nix/bin/` con los hashes iniciales:
  `termux-nix 6ce3c45a…`, `termux-nix-activate 3321582b…`,
  `termux-nix-closure.py 82c2884f…`, `termux-nix-profile-hook 484a579d…`;
  `$PREFIX/bin/update-alternatives` conserva su sha inicial `dbe1664e…`.
- Perfil real por defecto: `default-2-link` →
  `hqkqci173m2sxkiqb05687k6jkmpd80v-profile`, 109 elementos,
  `activation.current` vacío, sin `closure-cache`.
- Se eliminaron del store el path de Nix revisión 4
  (`qyzyf6gqv2l37lvjafl4xir3pgg843b0-nix-2.36.0-termux`, 31.4 MiB liberados)
  y los paths sintéticos de prueba (`weperf-*`, `we-sandbox-*`,
  `ref-test`, `*weperf-refbuild-test*`), y los temporales de
  `/data/local/tmp/we-*`. `$PREFIX/bin/nix --version` responde `nix (Nix)
  2.36.0`; el espacio libre queda en 1.4 GiB (99 % usado).
- Se conservan únicamente `$HOME/we-qual/backup` y `$HOME/we-qual/logs`
  (1.7 MiB) como rutas de recuperación/evidencia. No se modificaron datos de
  usuario ni el perfil real.

## 9. PR y disponibilidad de merge

- PR: <https://github.com/Leonisaurov/termux-nix/pull/12> — **OPEN** contra
  `main`.
- La cualificación física del §8 se completó sin regresiones de producción
  pendientes; el merge condicional autorizado se realiza como merge commit
  normal después de publicar esta evidencia y verificar CI. No se publica ni
  se promueve release estable.

## 10. Confirmación de `main` y distribución pública sin cambios

- `git ls-remote origin refs/heads/main` → `1455ce0b432e95450f163e7e660fa8e2592c32fc`.
- `git ls-remote origin refs/tags/v0.4.2-m22` → `5088563917c1ede8b7ed6cf00436c108faf3fb50`.
- Solo se creó/empujó la rama `fix/audit-profile-performance` y se abrió el
  PR #12; no se hizo merge a `main`, no se publicaron releases, no se
  modificaron snapshots, bindings, tags, Pages ni cachés públicos.
- Se preservan `v0.4.2-m22`, la limitación explícita de 16 KiB Android y
  NPS-006/Recipe v4 sin cambios.
