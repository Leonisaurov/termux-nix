# Workstream D — reconciliación autoritativa de 17 hallazgos (2026-12-28)

Rama: `fix/audit-native-android-runtime` (PR #9, draft; worktree
`/home/leonisauro/Develop/Termux/wt-workstream-d`).

- Baseline `origin/main`: `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`.
- HEAD previo de código: `6be65f4928f1135b5577b0f0c13e30188324a3ca`.
- HEAD previo de evidencia: `bbc6be2115c21a9a3c19f24133a396988e9c25a6`.
- **HEAD de código de esta ronda: `1271410eec6688ba5400db8464b91efe8921e7ee`**
  (`fix(gen-flake): trace and preserve immutable logical references`), que
  sigue a `9075771ddf922c451de110012397373b0377db8b`
  (`fix(workstream-d): reconcile 17 audit findings and version S2 adapter v2`);
  este documento se actualiza en un commit posterior de evidencia.
- Definiciones: las 17 entradas siguientes usan la redacción autoritativa del
  propietario (NPS-006/007/008/010/011/012/014/015 y AND-001…009), que
  sustituye la matriz reconstruida anterior.

Leyenda de disposición:

- **FIXED**: corrección implementada en fuente + regresión local ejecutada.
- **IMPLEMENTED / PARTIAL**: mecanismo implementado y probado localmente, con
  coordinación o cualificación de runtime pendiente y declarada.
- **PRESERVED**: corrección previa verificada y conservada sin regresión.
- **STAGED**: migración arquitectónica declarada explícitamente; no se
  presenta como corregida.
- **GAP**: falta evidencia de runtime/infraestructura requerida.

## Matriz autoritativa (17 entradas)

| ID | Definición autoritativa | Implementación / evidencia | Aserciones de regresión | Limitación real restante |
|---|---|---|---|---|
| **NPS-006** | Herramientas del builder S1 mutables y no declaradas en `gen-flake.py` (`derivation_script_v2`, `aterm_drv`, `reconstruct`). Implementar toolchain explícitamente fijado donde sea viable o reportar la limitación real de una migración por etapas, sin clasificar la evaluación offline como corrección. | **STAGED**. `S1_BUILDER_CONTRACT` en `scripts/gen-flake.py` declara `stage="parity-locked-s1"`, `pinned=false`, builder/PATH en `$PREFIX/bin`, herramientas mutables (`bash`, `coreutils`, `findutils`, `dpkg-deb`), motivo y migración a Recipe v4/inputs inmutables del store; se expone como `s1BuilderContract` en `catalog.json` de las tres rutas (`reuse`, `snapshot`, `fresh`) y como output del flake. La evaluación offline sin `builtins.pathExists` se mantiene, pero **no cuenta como corrección**. | `tests/test_gen_flake.py::GenFlakeTests::test_nps006_contrato_builder_s1_declarado` verifica `schema=1`, `stage=parity-locked-s1`, `pinned=false`, herramientas mutables, migración Recipe v4 y output del flake. | Las derivaciones S1 publicadas siguen fijadas por paridad de `.drv`/`outPath` firmados a `$PREFIX/bin/bash` y herramientas mutables del prefijo. Falta migrar a inputs inmutables del store (Recipe v4) y reconstruir/publicar nueva generación de catálogo y caché firmada; no está corregido en esta ronda. |
| **NPS-007** | Descubrimiento de librerías de runtime en tiempo de evaluación; ya resuelto por PR #3. Preservar filtrado en build y no reabrir. | **PRESERVED**. El helper de reparación mantiene `__TERMUX_REPAIR_LIBS__` y el wrapper lo sustituye en build; el filtrado de `lib/` del cierre no se hace en evaluación y no se añade `builtins.pathExists`. | `tests/test_gen_flake.py::GenFlakeTests::test_neovim_repair_metadata_y_helpers` (`__TERMUX_REPAIR_LIBS__`, ausencia de `builtins.pathExists`) y `tests/test_repair_package.py::RepairScriptBehaviorTests::test_filtra_lib_del_cierre_en_wrapper`. | Sin reapertura; no hay limitación nueva. |
| **NPS-008** | Dependencias transitivas de runtime incompletas; ejemplo Neovim compensando con reparación la falta de `libandroid-spawn`→`libc++`. Establecer modelo de propiedad de la dependencia y cualificación nativa representativa; coordinar metadatos con B. | **IMPLEMENTED** en propiedad de metadatos; **PARTIAL** en cualificación Android. `RUNTIME_DEPENDENCY_OWNERS = {"libandroid-spawn": ["libc++"]}` en `gen-flake.py`; soporte opcional de `runtimeDeps` por paquete del catálogo con validación; `meta.runtimeDeps`; `libClosureFor` expande `runtimeDeps` recursivamente; se eliminó `extraDeps` de la reparación de Neovim; `compat-gate.py` falla si Neovim declara `extraDeps` o si `libandroid-spawn` no posee `runtimeDeps` con dependencias presentes. | `tests/test_gen_flake.py::GenFlakeTests::test_neovim_repair_metadata_y_helpers` (sin `extraDeps`; `libandroid-spawn.meta.runtimeDeps == ["libc++"]`; `runtimeDeps` en flake); `tests/test_compat_gate.py` (gate detecta metadatos de editores inválidos); `tests/test_build_candidate_flake.py::BuildCandidateFlakeTests::test_regenera_metadata_apps_y_termuxpkgs`. | B debe publicar `runtimeDeps` en el catálogo combinado cuando corresponda; D conserva el mapa explícito del propietario mientras tanto. Falta ejecución nativa representativa de Neovim/libandroid-spawn en Android con esta propiedad; no se declara cualificación de runtime Android nueva. |
| **NPS-010** | En `nix/termuxpkgs/default.nix`, `mkDerivation` fusionaba build, native build y propagated inputs en un único entorno. Evaluar roles de build/host/runtime/propagated preservando compatibilidad y cualificar roles distintos. | **IMPLEMENTED** en fuente. `PATH` = `ccWrapperBin` + `basePath` + bins de `nativeBuildInputs` únicamente; bins de `buildInputs`/`propagatedBuildInputs` solo en variables de rol `TERMUXPKGS_*_BIN_PATH`; `LD_LIBRARY_PATH` de build conserva las tres rutas de librerías (necesario para compilar/enlazar), pero se separan `TERMUXPKGS_*_LIB_PATH` y `TERMUXPKGS_*_INPUTS`; resultado con `dependencyRoles`; nombres clásicos `buildInputs`/`nativeBuildInputs`/`propagatedBuildInputs` y `LD_LIBRARY_PATH` preservados. | `tests/test_termuxpkgs.py::TermuxpkgsStaticTests::test_nps010_roles_de_dependencias_separados` verifica PATH sin `buildInputs`/`propagated`, variables de rol separadas y `dependencyRoles`, y compatibilidad de env clásico; `tests/test_termuxpkgs.py::test_ld_library_path_del_toolchain` preserva el cierre de runtime. | No hay Nix local; la evaluación/build real que ejercite `dependencyRoles` con paquetes nativos en Android/aarch64 queda pendiente de CI/AVD. No se sustituyó por correcciones de shebang. |
| **NPS-011** | `fixupPhase()` de `nix/termuxpkgs/setup.sh` aceptaba silenciosamente transformaciones ELF fallidas. Verificar invariante original y conservar correcciones de librerías compartidas no ejecutables y fallo fatal de patchelf requerido. | **PRESERVED / FIXED** en `setup.sh`. `fixupPhase` valida arquitectura ELF aunque `dontStrip`/`dontPatchELF` estén activos, procesa ELF EXEC/DYN incluidas `.so` sin bit ejecutable y trata fallos de patchelf como fatales; conserva validación de intérprete Bionic y rechazo glibc. | `tests/test_native_runtime.py::SetupFixupTests::test_fixup_falla_por_arquitectura_incorrecta`, `test_fixup_acepta_x86_64_y_strip_compartida_sin_ejec`, `test_patchelf_por_binario_rpath_compartida_y_fallo_fatal`, `test_rechaza_interprete_glibc`. | Sin regresión abierta; la ejecución en dispositivo/AVD de un build real que dispare el fallo fatal no se repitió en esta sesión local. |
| **NPS-012** | Argumentos del intérprete de shebang perdidos en `patchShebangs()` de `setup.sh`. Verificar regresión original y conservar corrección. | **PRESERVED / FIXED** en `setup.sh`. `termuxpkgs_rewrite_shebang` reescribe in-place sin `sed` interpolado; conserva argumentos directos (`#!/bin/sh -e`), `env -S`, CRLF, ausencia de salto final, rutas con espacios/`&`, modo/inodo y solo lee `#!` si el prefijo binario coincide. | `tests/test_native_runtime.py::SetupFixupTests::test_patch_shebangs_conserva_argumentos_y_sin_newline`; `tests/test_termuxpkgs.py::TermuxpkgsStaticTests::test_patch_shebangs_resuelve_env_generico`. | El adaptador S2 independiente tenía su propia ruta (`s2-adapt.py`), cubierta aparte por AND-005 en el candidato v2 privado; no se declara corregida la ruta pública v1 bloqueada por bindings. |
| **NPS-014** | Contaminación de entorno en wrappers de reparación Vim/Neovim de `gen-flake.py`: rutas de librerías, preload y variables Lua/Vim podían afectar procesos hijos ajenos. Aislar descubrimiento local/dependencia sin eliminar compatibilidad necesaria. | **FIXED** en `gen-flake.py`. El wrapper resuelve su cadena de symlinks antes de limpiar entorno, hace `unset LD_LIBRARY_PATH LD_PRELOAD VIMRUNTIME LUA_PATH LUA_CPATH LUA_PATH_5_1 LUA_CPATH_5_1`, fija `LD_LIBRARY_PATH` solo al output/cierre declarado (sin concatenar el heredado) y `LD_PRELOAD` solo a la librería de preload prevista; mantiene `VIMRUNTIME`/parser/Lua locales del paquete. `compat-gate.py` rechaza la concatenación heredada. | `tests/test_gen_flake.py::GenFlakeTests::test_neovim_repair_metadata_y_helpers` (unset explícito, ausencia de `${LD_LIBRARY_PATH:+...}`/`${LD_PRELOAD:+...}`, `preload_lib`, `repairMeta.env`); `tests/test_compat_gate.py::CompatGateTests` preserva el gate de wrappers/preload. | Falta ejecución nativa nueva de Vim/Neovim reparados en Android para cerrar la cualificación de runtime; no se tocó el dispositivo en esta sesión. |
| **NPS-015** | Un proveedor lógico más nuevo no reemplaza necesariamente referencias inmutables de store embebidas en una derivación ya construida; componentes `gen-flake.py` y `termux-nix-closure.py`. Trazar selección lógica contra referencias reales y coordinar con B; no confundir diagnósticos de alineación. | **IMPLEMENTED en D; coordinación B pendiente (PARTIAL)**. `trace_logical_references()` parsea `inputDrvs` del `drvContent` base y compara cada `drvPath` incrustado con el proveedor lógicamente seleccionado; la derivación construida conserva su referencia inmutable (no se sustituye por el proveedor nuevo). En reutilización y snapshot el `.drv` histórico se materializa como `hiddenDrvs` desde el flake base (verificando el store path `toFile` y resolviendo referencias transitivas), el paquete expone `hiddenInputs` y `logicalReferences` (`declaredDeps`, `embeddedInputDrvs`, `selectedProviderDrvs`, `historicalInputDrvs`, `missingProviderDrvs`) y la procedencia incluye `logicalReferences` en la identidad de derivación. Si una referencia histórica no es materializable, la entrada se omite con diagnóstico; si una receta S2 requiere esa entrada como origen/cierre/herramienta, se falla cerrado (`requerido por S2 no materializable`). Si falta proveedor seleccionado se mantiene el diagnóstico existente de dependencia no expuesta. No usa diagnósticos de alineación. | `tests/test_gen_flake.py::GenFlakeTests::test_nps015_traza_referencia_logica_y_preserva_entrada_base` (traza stale/missing y `ok`; en reutilización preserva `drvContent` con el `inputDrv` histórico, lo materializa en `hiddenDrvs` con contenido idéntico, expone `hiddenInputs` y `logicalReferences` frente al proveedor seleccionado; referencia ausente del flake base omite la entrada con diagnóstico sin `hiddenDrvs`); `tests/test_gen_flake.py::GenFlakeTests::test_reuse_no_propaga_hash_input_vacio_a_s2` verifica fallo cerrado cuando S2 requiere la entrada no materializable. | B-owned `scripts/termux-nix-closure.py` no se modificó; falta acordar y validar en sesión combinada B+D el contrato de cierre completo cuando B seleccione proveedores lógicos a nivel de cierre. Esta implementación D cubre la traza y materialización de referencias en `gen-flake.py`, no "todo el mecanismo B+D". |
| **AND-001** | `scripts/s2-align.py`: la validación estática ELF debe incluir límites de segmentos aplicables, requisitos de alineación y congruencia dirección-offset para la página solicitada; `p_align` grande no basta. | **FIXED** en `s2-align.py`. Valida `p_offset+p_filesz` dentro del fichero, `p_filesz<=p_memsz`, alineación válida de `p_align` (incluye `0` según ELF), y congruencia `(p_vaddr - p_offset) % align == 0` (usando `p_align` cuando excede la página) con findings `elf-segment-bounds`/`elf-segment-congruence`; fixtures ELF sintéticos benignos y deterministas. | `tests/test_s2_align.py::S2AlignTests::test_and001_bounds_y_congruencia_se_validan`, `test_and001_congruencia_p_align_mayor_que_pagina`, además de truncados/sin PT_LOAD/p_align inválido. | Evidencia estática únicamente; no acredita ejecución en runtime Android 16 KiB (gap de infraestructura abajo). |
| **AND-002** | Salida de calificación de alineación: modo informe devolvía éxito con ficheros incompatibles o errores de escaneo. Preservar report-only si se requiere y establecer modo estricto explícito o consumidor equivalente; verificar llamadores CI reales. | **FIXED** en `s2-align.py`. Se añadió `--strict`: devuelve `1` si hay incompatibles o errores de escaneo; el modo informe por defecto conserva salida `0` documentada. Los llamadores reales verificados con `grep` son solo documentación/tests/scripts sin invocación automática en CI: **no existe consumidor CI actual** que deba forzarse; el contrato enforceable es `--strict`. | `tests/test_s2_align.py::S2AlignTests::test_and002_strict_exit_status_y_modo_informe` verifica exit `0` report-only, exit `1` strict con incompatibles, exit `0` strict limpio y exit `1` strict ante error de escaneo. | No se añadió un nuevo llamador CI en esta ronda; quien integre la auditoría como gate debe usar `--strict`. |
| **AND-003** | `s2-adapt.py` `Adapter.adapt_elf()`: revisar semántica heredada `DT_RPATH` y conversión a `DT_RUNPATH` de Android; validar etiquetas dinámicas y resolución representativa. | **FIXED en candidato privado v2** (`scripts/s2-adapt-v2.py`, `ADAPTER_VERSION=2`). Convierte `DT_RPATH` legado con `patchelf --set-rpath` (nunca `--force-rpath`); valida que no persista `DT_RPATH` y que el `DT_RUNPATH` resultante coincida con el esperado; metadatos `convertedFrom: RPATH` y `adapterVersion`. El script público v1 y `s2/packages.json` quedan intactos (sha públicos preservados). | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and003_rpath_converted_to_runpath_and_validated` (ELF resultante sin RPATH y RUNPATH `$ORIGIN/../lib`; log patchelf con `--set-rpath`, sin `--force-rpath`; metadatos); `test_and003_rejects_patchelf_leaving_legacy_rpath` (fallo ante DT_RPATH persistente); `test_public_v1_adapter_hash_and_candidate_bindings`. | No está publicado: los bindings públicos fijan v1. Falta promoción de Workstream F (nueva generación firmada, caché y validación de publicación) y resolución dinámica representativa en dispositivo/AVD; no se declara resuelto el flujo S2 público. |
| **AND-004** | `s2-adapt.py` `make_wrapper()`/`adapt_text_file()`: conservar intérprete Android o del store inmutable ya válido cuando no sea necesario reemplazarlo; no eliminar el contrato de intérprete original sin ruta equivalente. | **FIXED en candidato privado v2**. Al envolver un script con `#!/system/bin/*` o intérprete bajo store inmutable, el wrapper ejecuta ese intérprete y el script real conserva su shebang original sin neutralización; metadatos sin `wrapper-shebang-neutralized`. | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and004_preserves_valid_system_interpreter_on_wrap`, `test_and004_preserves_valid_store_interpreter_on_wrap`. | Misma limitación de publicación/F y de ejecución Android representativa que AND-003. |
| **AND-005** | `s2-adapt.py`: preservar semántica de argumento opcional de shebang compatible con kernel y tratar `env -S` por separado; la reparación genérica de `setup.sh` no corrige esta ruta independiente. | **FIXED en candidato privado v2**. Conserva el argumento opcional crudo del shebang directo; parsea `env -S` con `shlex.split` y lo mantiene como `/system/bin/env -S ...` cuando hay múltiples argumentos; resuelve `env` simple a intérprete/mapeo directo; el wrapper genera `exec_argv` con argumentos separados para `env -S` y un solo argumento crudo kernel para shebang directo. | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and005_preserves_raw_optional_shebang_argument`, `test_and005_env_s_kept_separately_and_simple_env_mapped`, `test_and005_env_s_wrapper_preserves_separate_arguments`. | Misma limitación de publicación/F y de ejecución Android representativa que AND-003. |
| **AND-006** | `s2-adapt.py` `make_wrapper()`: el wrapper debe localizar su ejecutable previsto al invocarse mediante perfiles Nix, symlinks externos o cadenas de symlinks válidas. | **FIXED en candidato privado v2**. El wrapper resuelve su propia cadena de symlinks (`readlink` iterativo) antes de calcular el directorio real y ejecutar el binario objetivo. | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and006_and007_symlink_chain_and_isolated_ld_library_path` ejecuta de verdad en host el wrapper (shebang adaptado a `/bin/sh`) a través de dos niveles de symlinks y comprueba ejecución correcta. | Prueba de ejecución host con `/bin/sh`; no es ejecución Android 4 KiB/16 KiB. Publicación pendiente F (misma limitación S2). |
| **AND-007** | `s2-adapt.py`: distinguir resolución aislada de dependencias S2 de comportamiento de compatibilidad explícitamente documentado; verificar ejecución representativa sin dependencias globales no declaradas. | **FIXED en candidato privado v2**. El wrapper hace `unset LD_LIBRARY_PATH LD_PRELOAD` antes de fijar `LD_LIBRARY_PATH` solo con las `--closure-lib` declaradas; no concatena el entorno heredado ni conserva `LD_PRELOAD`. | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and006_and007_symlink_chain_and_isolated_ld_library_path` ejecuta con `LD_LIBRARY_PATH=/inherited/evil` y `LD_PRELOAD=/inherited/evil.so` heredados y verifica que el hijo ve solo la librería del cierre y `LD_PRELOAD` sin definir. | Ejecución representativa solo en host; falta cualificación Android y publicación F. |
| **AND-008** | `s2-adapt.py` `replacement_entries()`/`rewrite_rpath_entries()`: preservar semántica de directorio de librerías por objeto (ejecutables, librerías anidadas y plugins) sin asumir que todos los directorios originales son intercambiables. | **FIXED en candidato privado v2**. `$ORIGIN` se calcula por profundidad del objeto: `bin/tool`→`$ORIGIN/../lib`, `lib/foo/plugin.so`→`$ORIGIN/../../lib`, objeto en raíz→`$ORIGIN/lib`; se preservan componentes para plugins anidados. | `tests/test_s2_adapt_v2.py::S2AdaptV2Tests::test_and008_per_object_directory_origin_runpath` verifica RUNPATH distinto por ubicación en el árbol adaptado. | Misma limitación de publicación/F y ejecución Android representativa que AND-003. |
| **AND-009** | `compat-audit.py` omite rutas pegadas a banderas de compilador/enlazador; inspeccionar validación de argumentos unidos y separados, incluyendo include dirs, library dirs y sysroot, con fixtures sintéticos controlados. | **FIXED** en `compat-audit.py`. Se analizan tokens de `args`/`env` con `shlex.split`: formas exactas separadas, unidas (`-I/path`, `-L/path`), `--flag=/path`, `-Wl,...`/`-Wp,...`, `-Xlinker`; se validan `-I`, `-L`, `-isystem`, `-idirafter`, `-iquote`, `-isysroot`, `-iprefix`, `-include`, `-imacros`, `-rpath`, `-rpath-link`, `--sysroot`, `--include-directory`, `--library-directory`, `-B`, `-F`; rutas absolutas fuera de allowlist (`$PREFIX`, store configurado, `/system`, `/dev/null`/stdio) generan `drv-flag-path-outside-allowlist`, y `..` genera `drv-path-traversal`; `$ORIGIN/../lib` en rpath relativo se permite. | `tests/test_compat_audit.py::CompatAuditCliTests::test_and009_rutas_en_banderas_unidas_y_separadas` (11 ataques: `-I/path`, `-I/bin/sh`, `-L/nix/store/...`, `-isystem /usr/include`, `-L /lib`, `--sysroot=...`, `--sysroot /bin/bash`, `-Wl,-rpath,...`, `-Wl,-L/usr/lib`, `NIX_CFLAGS_COMPILE`, traversal en bandera); `test_and009_banderas_legitimas_siguen_compatibles`. | Sigue siendo análisis estático: construcciones dinámicas de shell/variables no enumerables escapan al análisis; auditoría con Nix real/AVD sigue pendiente de CI. El límite antiguo de tokens pegados a bandera quedó resuelto. |

## Correcciones completadas en esta ronda

1. **`scripts/s2-align.py`**: AND-001 (bounds + congruencia por página/`p_align`) y
   AND-002 (`--strict` exit 1; report-only por defecto exit 0).
2. **`scripts/compat-audit.py`**: AND-009 (rutas en banderas unidas/separadas,
   `-Wl`/`-Xlinker`, allowlist, traversal; `$ORIGIN/../..` legítimo en rpath).
3. **`nix/termuxpkgs/default.nix`**: NPS-010 (roles separados de dependencias,
   PATH solo con nativeBuildInputs, variables de rol y `dependencyRoles`).
4. **`scripts/gen-flake.py`**:
   - NPS-008: `RUNTIME_DEPENDENCY_OWNERS` (`libandroid-spawn`→`libc++`),
     `runtimeDeps` del catálogo/meta, cierre recursivo, sin `extraDeps` de
     Neovim;
   - NPS-006: `S1_BUILDER_CONTRACT` explícito, marcado `pinned=false` y
     `stage=parity-locked-s1` (limitación declarada, no corregida);
   - NPS-014: wrapper de reparación aislado (symlinks, unset de variables
     heredadas, rutas solo del cierre/preload previsto);
   - NPS-015: traza de proveedor lógico contra `inputDrvs` inmutables de
     entradas base reutilizadas; conserva la referencia histórica mediante
     `hiddenDrvs`/`hiddenInputs` y `logicalReferences` (también en
     procedencia), omite con diagnóstico si no es materializable y falla
     cerrado si S2 requiere esa entrada; no sustituye la referencia por el
     proveedor lógico seleccionado.
5. **`scripts/compat-gate.py`**: verifica propiedad NPS-008 de
   `libandroid-spawn`/`runtimeDeps` y ausencia de `extraDeps` de Neovim;
   rechazo de concatenación heredada de entorno en wrappers (NPS-014).
6. **`scripts/s2-adapt-v2.py`** y **`tests/fixtures/s2-adapter-v2-candidate-bindings.json`**:
   implementación candidata privada versionada (`ADAPTER_VERSION=2`, sha256
   `13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8`), con
   correcciones AND-003…008 y bindings candidatos privados. **No modifican**
   `scripts/s2-adapt.py` (sha256 público v1
   `c3345721066700c2d8ebe4a6341d84f724d37ba059961188ef040fd06758be57`) ni
   `s2/packages.json` ni contenedores de integridad (`validate-catalog.py` /
   `s2-package.py` intactos).
7. **Regresiones nuevas/actualizadas**: `tests/test_s2_adapt_v2.py` (10 tests),
   `test_s2_align.py` (14), `test_compat_audit.py` (25), `test_gen_flake.py`,
   `test_termuxpkgs.py`, `test_compat_gate.py`,
   `test_build_candidate_flake.py`. Los scripts propiedad de B
   (`multirepo-catalog.py`, `pacman_db.py`, `termux-apt-to-nix.py`,
   `termux-nix-closure.py`, `repo-sources.py`, `repo-sync.py`,
   `repo-pilot.py`, `repo-source-closure.py`) no se modificaron.

## Estrategia de compatibilidad S2 y migración Workstream F

- **v1 pública intacta**: `scripts/s2-adapt.py` (sha256 `c3345721…8be57`) y
  `s2/packages.json` conservan los hashes publicados; los checks de integridad
  (`validate-catalog.py`, `s2-package.py`) no se debilitaron.
- **v2 candidata privada**: `scripts/s2-adapt-v2.py`
  (`ADAPTER_VERSION = 2`, sha256 `13cb105c…2029e8`), fixture privado
  `tests/fixtures/s2-adapter-v2-candidate-bindings.json` y 10 regresiones en
  `tests/test_s2_adapt_v2.py`; los tests verifican además que el hash público
  v1 no cambió y que el fixture candidato no sustituye `s2/packages.json`.
- **Promoción pendiente (Workstream F)**: crear una nueva generación de
  bindings firmados S2 con el adaptador v2, regenerar evidencia de caché y
  validar el contrato de publicación. Hasta esa promoción, las correcciones
  AND-003…008 no se declaran publicadas ni disponibles en los bindings
  públicos.

## Evidencia local ejecutada (esta ronda)

Comandos ligeros, sin Nix local, Docker, QEMU, MicroVM, emulador ni
dispositivo:

- `python3 -m unittest tests.test_s2_adapt_v2 tests.test_s2_adapt \
  tests.test_s2_align tests.test_compat_audit tests.test_compat_gate \
  tests.test_gen_flake tests.test_build_candidate_flake tests.test_termuxpkgs \
  tests.test_s2_packages tests.test_validate_catalog \
  tests.test_native_runtime tests.test_repair_package -q` →
  **209 tests OK, 1 skipped** (skip por ausencia de Nix local).
- `sha256sum scripts/s2-adapt.py scripts/s2-adapt-v2.py` → hashes públicos/
  candidato esperados (arriba).
- `bash -n nix/termuxpkgs/setup.sh nix/termuxpkgs/repair-runtime.sh scripts/validate-deb.sh` → OK.
- `python3 -m py_compile scripts/gen-flake.py scripts/compat-audit.py \
  scripts/s2-align.py scripts/s2-adapt-v2.py scripts/compat-gate.py` → OK.
- `git diff --check` → OK.
- Reproducción local del paso `Generar flake desde el snapshot publicado` con
  el snapshot x86_64 `faec40c8…` descargado: `--reuse-flake-tar` produjo
  **3064 paquetes, `skipped=0`, `reusedFlakeCatalog=true`**, 12 paquetes S2,
  14 `hiddenDrvs` (0 referencias faltantes) y 9 paquetes con
  `hiddenInputs`/`logicalReferences`; sin Nix local (solo generación Python).
- `python3 -m unittest tests.test_gen_flake -q` → 29 OK tras el ajuste.

## CI no publicadora sobre `1271410eec6688ba5400db8464b91efe8921e7ee`

Workflows disparados por push de rama (sin releases, snapshots, cachés,
bindings ni Pages):

- **lint** — run `52404785541` (`shell`): **success** (10m16s), incluye
  syntax check, `unittest discover -s tests -v` y ShellCheck.
  <https://github.com/Leonisaurov/termux-nix/actions/runs/52404785541>
- **flake-eval** — run `52404785422`: **success** en `aarch64` y `x86_64`
  (plan + ambos jobs, ~49s cada uno), incluye generación del flake desde el
  snapshot publicado con reutilización (`skipped=0`), prueba con Nix 2.36.0
  oficial sin construir paquetes, subcomandos de flake, remoto/lockfiles,
  CLI y canarios S2. <https://github.com/Leonisaurov/termux-nix/actions/runs/52404785422>

Nota: el primer empuje (run de código `9075771ddf92`) había fallado en
`flake-eval` (`52403505857`) porque NPS-015 rechazaba entradas base
publicadas con `inputDrv` históricos legítimos; se corrigió en `1271410`
trazando y materializando esas referencias como `hiddenDrvs` (ver NPS-015).
No se disparó `build.yml` (publicación de `.deb`/release), ni
`android-emulator.yml`, ni ningún workflow de publicación; no se ejecutó
dispositivo físico ni infraestructura 16 KiB en esta sesión.

## 4 KiB vs 16 KiB (hueco exacto mantenido)

- **4 KiB Android real** (SM-G781U `ANON-DEVICE-01`, Android 13): la evidencia
  física previa de A+C (Vim/Neovim, `pkg`, perfil) es de 4 KiB y **no** se
  reutiliza como prueba de 16 KiB. No se tocó el dispositivo en esta sesión.
- **16 KiB Android**: no hay teléfono aarch64 16 KiB ni AVD local utilizable;
  `docs/16K-EMULATOR.md` documenta inestabilidad/BUG de kernel del AVD
  `google_apis_ps16k` x86_64. La validación estática (`s2-align.py`,
  `validate-deb.sh`, `s2-adapt-v2.py` con ELF sintéticos) y las pruebas de
  host **no** acreditan ejecución en runtime Android 16 KiB. El hueco
  permanece: falta un entorno Android/Bionic 16 KiB real o emulador estable
  documentado con `PAGE_SIZE=16384`, y registrar ejecución de binarios.
  `validate-deb.sh` es estático; no sustituye esa evidencia.

## Coordinación y requisitos restantes

- **Workstream B**: D implementó la traza NPS-015 en `gen-flake.py` y el
  contrato de metadatos NPS-008 (`runtimeDeps`), sin editar scripts B. Queda
  coordinar el contrato de proveedores lógicos a nivel de
  `termux-nix-closure.py` y una sesión combinada B+D de validación; B debe
  publicar `runtimeDeps` del catálogo cuando corresponda.
- **Workstream F**: promover bindings firmados S2 v2, evidencia de caché y
  publicación; el pin/snapshot de `termuxpkgs` queda fuera de D.
- **Física**: sesión exclusiva acordada con el propietario para validación
  combinada B+D en `ANON-DEVICE-01` (4 KiB), sin `pm clear`, sin desinstalar
  Termux ni resetear datos, con staging/backup reversible y logs en disco.
- **Cualificación nativa**: ejecutar en Android un paquete/candidato que
  ejercite realmente las rutas corregidas (NPS-008/010/014 y AND-003…008) y
  mantener columnas separadas metadata/expuesto/construido/instalado/
  ejecutado/calificado por arquitectura y tamaño de página.

## Límites de alcance

- Sin merge a `main`, sin release/snapshot/caché/bindings/Pages públicos.
- NPS-006 permanece **STAGED** (limitación real de paridad S1); NPS-015 tiene
  implementación D pero coordinación de cierre B pendiente; NPS-008 tiene
  metadatos corregidos pero ejecución nativa representativa pendiente;
  AND-003…008 están corregidos en candidato privado v2, no publicados;
  el gap de runtime 16 KiB no se cierra con validación estática.
