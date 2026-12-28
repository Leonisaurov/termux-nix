# Workstream D — runtime nativo Android/Bionic (2026-12-28)

Rama: `fix/audit-native-android-runtime` (worktree aislado
`/home/leonisauro/Develop/Termux/wt-workstream-d`).

- Baseline `origin/main`: `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`
  (merge PR #7, integración A+C).
- HEAD de código cualificado en CI: `6be65f4928f1135b5577b0f0c13e30188324a3ca`
  (commit inicial de correcciones `e13334b606d993ceec6d85a631bde8eecdec9d5b`;
  el commit de este documento es posterior y solo añade evidencia).
- Alcance de código: `scripts/gen-flake.py`, `nix/termuxpkgs/` (setup,
  repair, default), validación de `.deb` y regresiones nativas. Scripts
  propiedad de Workstream B no se modificaron. `scripts/s2-adapt.py` se dejó
  intacto: sus `binding.scripts` sha256 forman parte de los datos publicados
  de S2 (`s2/packages.json`) y cambiarlo invalidaría esa integridad sin
  regenerar/publicar bindings (fuera de alcance).

> **Límite de trazabilidad de definiciones**: el programa consolidado de
> auditoría referencia 17 hallazgos históricos (NPS-006/007/008/010/011/012/014/015
> y AND-001…009), pero el informe fuente con sus definiciones literales no
> está en el repositorio, en `origin/main`, en las ramas remotas ni en
> `docs/`. La única mención previa localizada es NPS-007 en la evidencia de
> integración A+C (PR #3 movió el filtrado de `lib/` del cierre a tiempo de
> build). La matriz siguiente reconstruye cada entrada a partir de los
> mecanismos reales de la superficie D y declara el alcance revalidado; no
> inventa la redacción histórica. Cualquier hallazgo fuera de los mecanismos
> listados abajo sigue **no localizado** y no se declara dispuesto.

## Matriz de disposición (17 entradas reconstruidas)

Leyenda de estado: **FIXED** = corrección en fuente + regresión local
ejecutada; **PRESERVED** = comportamiento/evidencia previa verificada sin
regresión; **GAP** = mecanismo/diagnóstico implementado pero falta
cualificación de runtime requerida.

| ID | Ámbito revalidado en D | Disposición | Evidencia |
|---|---|---|---|
| NPS-006 | Evaluación offline del flake sin `builtins.pathExists` ni realización de outputs base; materialización perezosa de `.drv` con `toFile`+`appendContext` | **PRESERVED** | `tests/test_gen_flake.py` (incl. `test_filtra_lib_del_cierre_en_wrapper`), generación local de flake sin Nix ni red; sin cambios en el generador ATerm |
| NPS-007 | Filtrado de directorios `lib/` del cierre en `repair-runtime.sh` a tiempo de build (PR #3) | **PRESERVED** | Helper generado mantiene `__TERMUX_REPAIR_LIBS__`; wrapper lo sustituye en build; regresión de `test_gen_flake.py` verde |
| NPS-008 | `scripts/validate-deb.sh`: PT_INTERP real de Android (`/system/bin/linker64` en ELF64, `/system/bin/linker` en ELF32), NEEDED glibc ampliados y `p_align` de `PT_LOAD` ≥ 16 KiB potencia de 2 | **FIXED** | `tests/test_native_runtime.py::ValidateDebTests`; rechazo de binario glibc de host y de `.deb` sin ELF |
| NPS-010 | `patchShebangs`: conserva argumentos directos (`#!/bin/sh -e`), CRLF, fichero sin salto final, rutas con espacios/`&`, reescritura in-place sin interpolar sed | **FIXED** | `test_patch_shebangs_conserva_argumentos_y_sin_newline` |
| NPS-011 | `fixupPhase`: valida arquitectura ELF (`Machine` contra `TERMUXPKGS_SYSTEM`) aunque `dontStrip`/`dontPatchELF` estén activos; `strip` de ELF ejecutables/DYN | **FIXED** | `test_fixup_falla_por_arquitectura_incorrecta`, `test_fixup_acepta_x86_64_y_strip_compartida_sin_ejec` |
| NPS-012 | `fixupPhase`/patchelf: `rpath` en todo ELF ejecutable/DYN (incl. `.so`) y solo `interpreter` en ficheros con `PT_INTERP`; fallo de patchelf ahora es fatal (antes aviso) | **FIXED** | `test_patchelf_por_binario_rpath_compartida_y_fallo_fatal` |
| NPS-014 | `repair-runtime.sh`: contención canónica de symlinks (`realpath`), limpieza sin escape lexical `${out}/../fuera`, no crear `out/lib` a través de symlink | **FIXED** | `test_enlace_absoluto_lexical_pero_fuera_de_out_se_elimina` |
| NPS-015 | Diagnóstico de alineación 16 KiB: `s2-align.py` (permite `p_align=0` según ELF) frente a `validate-deb.sh` estricto para distribuibles; distinción documentada | **GAP** de runtime 16 KiB; diagnóstico **FIXED** | `tests/test_s2_align.py` (13 OK) y `ValidateDebTests`; sin infraestructura Android 16 KiB real para ejecutar (ver abajo) |
| AND-001 | Shebang: interpretar `#!` solo tras comprobar prefijo binario, preservar modo/inodo y fallar si la reescritura no puede aplicarse | **FIXED** | `tests/test_native_runtime.py::SetupFixupTests` |
| AND-002 | Shebang `#!/usr/bin/env -S <interp> [args]` reconocido en `setup.sh`, conservando argumentos | **FIXED** (en `termuxpkgs`; `s2-adapt.py` intacto por integridad de bindings S2) | `test_patch_shebangs_conserva_argumentos_y_sin_newline` |
| AND-003 | Rechazo de intérpretes ELF no Bionic/relativos o glibc/musl (`ld-linux*`, `ld-musl*`, `/lib*`, `/usr/lib*`) | **FIXED** | `test_rechaza_interprete_glibc` |
| AND-004 | Extracción ELF `fixup`: validar y reescribir también librerías compartidas sin bit ejecutable; no depender de `find -perm -u+x` | **FIXED** | `test_fixup_acepta_x86_64_y_strip_compartida_sin_ejec`, `test_patchelf_...` |
| AND-005 | `repair-runtime.sh`: validar `prune_paths`, `parser_dir` y `lua_root` (relativas, sin `..`, dentro de `$out`) y fallar cerrado | **FIXED** | `test_rechaza_podas_y_rutas_de_parser_lua_que_escapan` |
| AND-006 | Enlaces Tree-sitter/Lua: comprobar contención canónica del destino real dentro de `$out` o del cierre; avisar y omitir fuera del cierre | **FIXED** | `test_parsers_y_lua_no_siguen_symlinks_fuera_del_cierre` |
| AND-007 | Enlaces absolutos a `$PREFIX` en repair: resolver destino real y solo reescribir si queda contenido en `$out`/cierre | **FIXED** | `RepairContainmentTests` + `repair_package` verdes |
| AND-008 | Gen-flake repair: precondiciones de `out`/`orig`/`main_name` validadas antes de copiar; preserva wrapper autocontenido y derivación base en traza | **FIXED** | `test_neovim_repair_metadata_y_helpers` y tests de `gen_flake` verdes |
| AND-009 | Frontera de afirmaciones: `validate-deb`/`s2-align` son estáticos; no acreditan ejecución 16 KiB en Android; evidencia 4 KiB no se extrapola | **GAP** declarado, sin falsa afirmación | Ver secciones «4 KiB vs 16 KiB» y «Límites» |

## Correcciones implementadas

1. **`nix/termuxpkgs/setup.sh`**
   - `termuxpkgs_rewrite_shebang` con `awk` + reescritura in-place vía
     `cat` (conserva inodo/modo; evita metacaracteres de `sed`).
   - `patchShebangs` lee solo si el prefijo es `#!`, admite ficheros sin
     salto final/CRLF, conserva argumentos del intérprete directo y quita
     `-S` de `/usr/bin/env`.
   - `termuxpkgs_elf_machine_ok`, `termuxpkgs_elf_is_runnable`,
     `termuxpkgs_patch_interpreter_ok`.
   - `fixupPhase` valida arquitectura, hace `strip` y `rpath` en todo ELF
     EXEC/DYN y trata fallos de patchelf como fatales.
2. **`nix/termuxpkgs/repair-runtime.sh`**
   - Canonicalización de `out`/cierre con `realpath`; helpers de contención.
   - Validación de rutas de poda/parser/Lua y de destinos de symlinks.
   - `mkdir -p "$out/lib"` tras la limpieza y solo si `out/lib` no es symlink.
3. **`scripts/validate-deb.sh`**
   - Extracción exacta de `Requesting program interpreter:` y expectativa
     Android según clase ELF.
   - Detección glibc ampliada (`libm.so.6`, `librt.so.1`, `libresolv.so.2`,
     `ld-linux*`).
   - Alineación `p_align` de 64 bits: ≥ 16 KiB y potencia de 2; se documenta
     que aquí `p_align=0` se rechaza deliberadamente, a diferencia de
     `s2-align.py`.
4. **`scripts/s2-adapt.py`** — sin cambios: se revirtió el intento de añadir
   `env -S` porque `binding.scripts` de S2 fija el sha256 del script real;
   modificar el script exige regenerar bindings publicados (fuera de alcance).
5. **`scripts/gen-flake.py`**
   - Guarda explícita de precondiciones en el script de reparación.
6. **Regresiones nuevas**
   - `tests/test_native_runtime.py` (10 tests): shebangs, dictamen de
     arquitectura, strip de `.so`, patchelf por ELF/fallo fatal, intérprete
     glibc, contención de repair, parsers/Lua, validación de `.deb`.

## Reconciliación de ramas históricas

- **`fix/flake-eval-snapshot-release-resolution`**: ya integrada en
  `main` mediante PR #3 (`071dcca5…`). Se conserva su implementación
  (resolución de snapshot/release y filtrado de `lib/` en build); no se
  re-mergea.
- **`fix/aarch64-flake-exposure-gap`**: sus commits son evidencia del gap
  aarch64 (`docs/evidence/aarch64-flake-gap-2026-12-28.json`) más cambios
  no-D en `README.md`, `site/index.html` y `scripts/pacman-compare.py`. No se
  hizo merge/cherry-pick: se referencia la evidencia y se evita importar
  cambios de sitio/distribución ajenos a D. El gap de exposición aarch64
  permanece como insumo de calificación (no se convierte en claim de paquete
  construido/ejecutado).
- **`canary/bat-aarch64-qualified` (PR #4, draft)**: añade
  `.github/workflows/bat-aarch64-qual.yml` y
  `docs/evidence/bat-aarch64-canary-packages.json`, además de los mismos
  cambios no-D. Su check `qualify` está en `FAILURE`
  (`headRefOid aacebf7358cb76e1025ea633c06b0f5ade4e3349`) y el PR sigue
  draft. No se mergeó ni se copió su workflow; `bat` aarch64 no se declara
  calificado en D. Se reutiliza únicamente como referencia de evidencia y
  límite.

## Evidencia local ejecutada

Comandos ligeros (sin Nix, Docker, emulador ni dispositivo):

- `bash -n nix/termuxpkgs/setup.sh nix/termuxpkgs/repair-runtime.sh scripts/validate-deb.sh` → OK.
- `python3 -m py_compile scripts/gen-flake.py tests/test_native_runtime.py tests/test_s2_adapt.py` → OK.
- `git diff --check` → OK.
- `python3 -m unittest tests.test_native_runtime tests.test_repair_package tests.test_termuxpkgs tests.test_s2_align tests.test_s2_adapt tests.test_gen_flake -v` → **95 OK, 1 skipped** (skip por ausencia de Nix local en el test existente de Nix).
- `python3 -m unittest tests.test_validate_catalog.ValidateCatalogTests.test_integridad_datos_repo_y_receta_s2_real tests.test_validate_catalog.ValidateCatalogTests.test_s2_scripts_conjunto_canonico_desde_scripts_dir -v` → **2 OK** (integridad de bindings S2 preservada tras revertir `s2-adapt.py`).

## CI sobre el SHA exacto

Workflows no publicadores disparados por push de rama (sin releases,
snapshots, cachés ni Pages):

- **lint `52395224947`** — SUCCESS (shell: syntax check, unit tests,
  ShellCheck). El primer intento en `e13334b` (`52393600199`) falló solo por
  los dos tests de integridad de bindings S2 al tocar `scripts/s2-adapt.py`;
  se revirtió ese archivo en `6be65f4` y el run sobre el SHA corregido quedó
  verde.
- **flake-eval `52395224550`** — SUCCESS en ambos jobs: `flake-eval (x86_64)`
  y `flake-eval (aarch64)` (validación estática, generación de flake contra
  snapshot publicado, comandos de flake, remoto/lockfiles, CLI y canarios S2).
- No se ejecutó build/publicación de `.deb` (`build.yml` publica release en
  dispatch), ni emulador/AVD, ni MicroVM, ni dispositivo físico en esta
  sesión. `build.yml` no se disparó porque el diff no toca `packages/**`.
  Resultado de arquitectura: sólo evaluación de flake x86_64 y aarch64; no
  hay ejecución nativa Android nueva que acreditar.

## 4 KiB vs 16 KiB (evidencia y hueco exacto)

- **4 KiB Android real** (SM-G781U `RFCNB036HWV`, Android 13): la evidencia
  física previa de A+C (Vim/Neovim, `pkg`, perfil) es de 4 KiB y no se
  reutiliza como prueba de 16 KiB. En esta sesión no se ejecutó validación
  física ni se tocó/reseteó el dispositivo.
- **16 KiB Android**: no hay teléfono aarch64 16 KiB ni AVD local utilizable;
  `docs/16K-EMULATOR.md` documenta que el AVD `google_apis_ps16k` x86_64
  tropieza con BUG de emulación de kernel y con fallos de render/espacio
  según imagen. La validación estática (`s2-align.py`, `validate-deb.sh`) y
  las pruebas con ELF de host **no** acreditan ejecución en runtime Android
  16 KiB. Hueco: falta ejecutar un candidato Android/Bionic en un entorno
  16 KiB real (o emulador estable documentado) y registrar `PAGE_SIZE=16384`
  con los binarios de D; no se declara compatibilidad 16 KiB hasta entonces.

## Requisitos físicos restantes

- Coordinar una sesión exclusiva con el propietario para la validación
  combinada B+D en `RFCNB036HWV` (4 KiB), sin `pm clear`, sin desinstalar
  Termux, sin resetear datos y con backup/staging reversible del prefijo.
- Revalidar en dispositivo las derivaciones `termux-repair` afectadas
  (al menos Vim/Neovim ya cualificados en A+C) y cualquier `.deb` nuevo del
  canal de build; no sustituir el entorno activo sin autorización.
- 16 KiB runtime permanece pendiente por falta de infraestructura; no se
  sustituye por evidencia de Ubuntu runner, inspección ELF o dispositivo
  4 KiB.

## Contrato de integración B + D

Propiedad de código: B conserva `scripts/multirepo-catalog.py`,
`scripts/pacman_db.py`, `scripts/termux-apt-to-nix.py`,
`scripts/termux-nix-closure.py`, `scripts/repo-sources.py`,
`scripts/repo-sync.py`, `scripts/repo-pilot.py`,
`scripts/repo-source-closure.py`. D no los edita; estos son los requisitos
de interfaz:

1. **Catálogo de entrada a D**: manifiesto/JSON por paquete con `pname`,
   `version`, `arch`, `url`, `sha256`, `depends`, `recipe_version` (1/2/3) y
   metadatos de reparación (`meta.repair` cuando aplique), más la procedencia
   ya usada por `gen-flake.py`; B no debe filtrar directorios `lib/` del
   cierre en evaluación ni introducir `builtins.pathExists` en la evaluación
   offline.
2. **Resolución de cierre**: B entrega nombres de dependencias/cierre
   estables; D resuelve rutas de store y aplica filtrado/rpath/repair en
   build. Cualquier ruta adicional (parser/Lua/poda) debe ser relativa al
   output y declararse en metadatos; D valida contención y falla cerrado.
3. **Estado de cualificación separado**: el reporte combinado debe mantener
   columnas distintas para metadata presente / expuesto en flake /
   construido / instalado / ejecutado en Android / calificado por
   arquitectura y tamaño de página. Un paquete con metadatos (p. ej. `bat`
   aarch64) no hereda ejecución ni calificación 16 KiB.
4. **Pin y snapshots**: la inconsistencia del pin `termuxpkgs` corresponde a
   F; B y D no deben suprimir el check ni modificar snapshots públicos para
   poner verde. D aporta hash de `nix/termuxpkgs` y tests; F republica o
   corrige el pin.
5. **Dispositivo compartido**: B+D usan una única sesión exclusiva acordada
   con el propietario, staging/backup reversible y logs en disco; no reset,
   no `pm clear`, no reemplazo del prefijo activo fuera de la transacción
   autorizada. La calificación 16 KiB necesita infraestructura adicional
   explícita.

## Límites

- Sin merge a `main`, sin push de publicación, releases, snapshots, cachés,
  Pages ni cambios de assets públicos; `v0.4.2-m22` intacta.
- El dispositivo físico y la infraestructura 16 KiB no se usaron en esta
  sesión local; las afirmaciones de ejecución quedan limitadas a los tests
  ligeros y a la evidencia histórica citada.
