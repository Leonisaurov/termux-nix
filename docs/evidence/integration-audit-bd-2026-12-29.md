# Integración B+D — candidato combinado (2026-12-29)

## 1. Baseline, ramas, merges y SHAs

- **Baseline `main`**: `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`.
- **Worktree**: `/home/leonisauro/Develop/Termux/wt-integration-bd`.
- **Rama de integración**: `integration/audit-dependency-native-runtime`.
- **PR combinado**: <https://github.com/Leonisaurov/termux-nix/pull/10>
  (`OPEN`, contra `main`, **sin fusionar**).
- **Workstream B**
  - Rama original: `fix/audit-repository-dependency-resolution` (PR #8, sin modificar).
  - Producción: `38b3f5d04055fad80f10be89ca7d5bd234d85ae6`.
  - Evidencia de rama: `bfa721f993f08f5fbc2d916f9c91217b290793b8`.
  - Merge `--no-ff`: `228137ce03b8d6bde5b986b42791379a951083fe`
    (padres `071dcca5…` + `bfa721f9…`), historia preservada.
- **Workstream D**
  - Rama original: `fix/audit-native-android-runtime` (PR #9, sin modificar).
  - Producción: `1271410eec6688ba5400db8464b91efe8921e7ee`.
  - Evidencia de rama: `be2d7afa5924583e22b036bb56296f089936a536`.
  - Merge `--no-ff`: `9c18ac7c52f3ab4c3b550ef0315ee3ce425b6ff3`
    (padres `228137ce…` + `be2d7afa…`), historia preservada.
- **Producción de la integración**:
  `20df42880a3d6ba59c9dbeae835875ef6d8f5246`
  (`fix(integration): reconcile NPS-013 runtime cycles and NPS-015 logical references`).
  **Evidencia**: el commit de este documento (registrado en PR #10).
- No se modificaron `main`, las ramas originales, releases, snapshots,
  cachés, Pages, bindings públicos ni tags. `v0.4.2-m22` permanece en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`. No se ejecutó infraestructura
  local Docker/QEMU/MicroVM/emulador.
- **Sesión física autorizada (2026-12-29/30)**: se cualificó el teléfono
  SM-G781U `ANON-DEVICE-01` (Android 13, aarch64, 4 KiB) con instalación
  reversible del bundle privado `20df4288…` + reconstrucción local no
  publicada de su flake B+D para runtime. Resultado detallado en §7.

## 2. Reconciliación NPS-013 y NPS-015

### NPS-013 — ciclos runtime válidos, `inputDrvs` Nix acíclicos

Contrato implementado de extremo a extremo (conversor → catálogo → derivación):

- `depends` conserva el grafo runtime declarado completo (un ciclo Debian
  runtime es metadato válido).
- `termux-apt-to-nix.py` corta de forma determinista las aristas de retorno
  (DFS con raíces ordenadas y orden original de dependencias) y registra
  `nixInputDepends` / `cycleDroppedDeps` **solo** en paquetes afectados;
  `default.nix` usa `effectiveDepends`; el informe añade
  `nix_cycle_back_edges`.
- `gen-flake.py reconstruct()` acepta `nixInputDepends` o aplica el mismo
  corte; valida que un `nixInputDepends` no introduzca aristas ajenas a
  `depends` ni ciclos, y falla cerrado ante ciclos de build declarados.
- El catálogo expone `declaredDeps` / `droppedRuntimeDeps` solo cuando
  difieren de `deps`; el cierre `libClosure` incluye `declaredDeps` para que
  el cierre runtime efectivo conserve las aristas del ciclo.
- Los catálogos acíclicos no añaden campos y mantienen bytes/derivaciones
  idénticos (regresión explícita).
- Regresiones: `tests/test_converter.py` (manifiesto, `default.nix`,
  `nix_cycle_back_edges`, acíclico byte-idéntico) y `tests/test_gen_flake.py`
  (ciclo runtime aceptado con corte determinista, ciclo de build rechazado,
  `nixInputDepends` cíclico rechazado, metadatos de catálogo).

### NPS-015 — proveedores lógicos B + referencias inmutables de store D

- `scripts/termux-nix-closure.py`: añade `termux_deps_refs()` (lectura de
  rutas de store desde `nix-support/termux-deps`), `Entry.nix_refs`, y traza
  `logicalReferences` / `preservedReferences`. Distingue proveedor lógico
  seleccionado (`entry_has_provide`) de referencias embebidas; preserva
  referencias históricas y **falla cerrado** solo si falta una referencia
  embebida bajo el store actual (`args.store`).
- `scripts/gen-flake.py`: `trace_logical_references()` acepta mapas
  opcionales de proveedores lógicos de B (`logical_provider_drvs`,
  `provider_qualified`), añade `providerSources`,
  `selectedProviderQualified` y `effectiveRuntimeClosure`; conserva
  materializadas las referencias históricas (`hiddenDrvs`/`hiddenInputs`),
  no sustituye referencias inmutables embebidas por un proveedor lógico más
  nuevo y mantiene el fallo cerrado si una entrada requerida por S2 no es
  materializable. Las entradas base de reutilización/snapshot llevan
  `qualified` / `dependsQualified` / `provides`, expuestos solo cuando están
  presentes (catálogos acíclicos sin cambios de bytes).
- Regresiones: `tests/test_closure_plan.py` (preservación de referencias
  históricas, fallo cerrado si falta referencia embebida) y
  `tests/test_gen_flake.py` (traza stale/missing/ok, proveedor lógico
  cualificado de B, materialización `hiddenDrvs`, cierre efectivo y
  preservación de binding/identidad para catálogos sin cambios).

## 3. Matriz combinada B+D (34 entradas)

### Workstream B (17)

| ID | Estado | Implementación / regresión | Límite real restante |
|---|---|---|---|
| NPS-001 | Corregido en fuente | Proveedores virtuales sin versión no satisfacen restricciones versionadas en conversor, resolvedor y closure (`test_converter`, `test_multirepo_catalog`, `test_closure_plan`). | Metadatos reales cubiertos por `m22-pacman` CI; backend Python hospedado cubierto por TNX-R02. |
| NPS-002 | Corregido en fuente | Alternativa rechazada no contamina grupo OR sano; análisis compartido de opciones y reconsideración acotada. | Búsqueda acotada por `--max-search-states` (20000) y universo modelado; agotamiento = `incomplete`. |
| NPS-003 | Corregido en fuente | Travesía completa de proveedores elegibles; import selectivo Pacman explora alternativas con backtracking acotado determinista y validación final independiente. | Import selectivo parcial por diseño; mismos límites de modelo/presupuesto. |
| NPS-004 | Corregido en fuente | Closure planifica por capacidad/`Provides`, verifica satisfacción final. | Sin mutación de perfil ni instalación física en esta integración. |
| NPS-005 | Corregido en fuente | Convergencia acotada, fallo explícito por presupuesto, validación final de dependencias/conflictos/colisiones; camino greedy conservado. | La consistencia se prueba dentro del universo modelado; mutación de perfil fuera de alcance. |
| NPS-009 | Corregido en fuente | Virtuales de plataforma explícitos (`sh`, `libc`); desconocidas se reportan rotas/ausentes, sin desaparecer. | Allowlist estática determinista, sin sondeo de dispositivo. |
| **NPS-013** | **Reconciliado y probado en dispositivo** | Ciclos runtime válidos como metadatos; corte determinista a `inputDrvs` Nix acíclicos en conversor y `gen-flake reconstruct()`; `nixInputDepends`/`cycleDroppedDeps` condicionales; ciclos de build y `nixInputDepends` cíclicos fallan cerrado; `declaredDeps` conserva cierre runtime efectivo. Regresiones `test_converter` + `test_gen_flake` + `test_closure_plan`; **físico:** 127 tests (incl. `test_nps013_*`) OK en Android aarch64 y ausencia de campos en catálogo acíclico real. | Sin ciclo de build verificado en runtime Nix físico; la semántica Nix queda cualificada en fuente + tests en dispositivo + CI. |
| NPS-016 | Corregido en fuente (búsqueda acotada) | Búsqueda determinista acotada con deduplicación de estados, camino greedy, resultados distintos `solution`/`unsatisfiable`/`incomplete`, validación final independiente. | Completitud acotada al modelo y presupuesto (default 20000 estados); no es una promesa de completitud incondicional. |
| TNX-001 | Corregido en fuente (familia) | `pacman_db.py` parsea `base`/`pkgbase`, split packages, `.db` y archivos de paquete. | Solo metadatos; no ejecuta pacman ni instala. |
| TNX-002 | Corregido en fuente (familia) | Comparación epoch/pkgver/pkgrel y tilde; satisfacción de versiones en resolvedor/import. | Python puro; comparación con metadatos reales en `m22-pacman`. |
| TNX-003 | Corregido en fuente (familia) | Firma OpenPGP acepta subclave solo bajo primaria fijada; `InRelease` propaga timeout. | Requiere `gpg`/claves; firmas reales en `m22-pacman` CI. |
| TNX-004 | Corregido en fuente (familia) | `.INSTALL` y operaciones no soportadas se reportan explícitamente. | No traduce ni ejecuta hooks reales. |
| TNX-R01 | Corregido en fuente | Grupos OR preservados en parser y consumidos downstream por resolvedor/import selectivo con búsqueda acotada. | Completitud acotada por presupuesto/modelo. |
| TNX-R02 | Corregido en fuente | zstd con fallback `compression.zstd` / `zstandard` / binario `zstd` y fallo explícito si no hay backend. | Parsing real con `zstd` instalado en `m22-pacman` CI. |
| GEN-006 | Corregido en fuente | `base_url` obligatoria con validación tipada y errores controlados. | Sin limitación nueva. |
| GEN-007 | Corregido en fuente | Refresh local a staging + verificación + swap atómico; generación previa preservada al fallar. | Refresh real de red en `m22-pacman`; snapshots públicos intactos. |
| GEN-008 | Corregido en fuente | Filtros de `list` (`--include-disabled`) compartidos entre JSON y salida humana. | Sin limitación nueva. |

### Workstream D (17)

| ID | Estado | Implementación / regresión | Límite real restante |
|---|---|---|---|
| **NPS-006** | **STAGED** | `S1_BUILDER_CONTRACT` declara `stage=parity-locked-s1`, `pinned=false`, builder/PATH en `$PREFIX/bin`, herramientas mutables (`bash`, `coreutils`, `findutils`, `dpkg-deb`), motivo y migración a Recipe v4; expuesto como `s1BuilderContract` en `catalog.json` y output del flake. `test_nps006_contrato_builder_s1_declarado`. | Derivaciones S1 publicadas siguen fijadas por paridad de `.drv`/`outPath` a herramientas mutables del prefijo. **No corregido**; requiere Recipe v4 (ver §7). |
| NPS-007 | Preservado | Filtrado de `lib/` del cierre en wrapper de reparación; sin `builtins.pathExists` en evaluación. Regresiones `test_gen_flake`, `test_repair_package`. | Sin reapertura. |
| NPS-008 | Implementado en fuente; **cualificado en Android con flake reconstruido** | `RUNTIME_DEPENDENCY_OWNERS = {"libandroid-spawn": ["libc++"]}`, `runtimeDeps` del catálogo/meta, cierre recursivo, sin `extraDeps` de Neovim; `compat-gate.py` lo exige. **Físico:** `libandroid-spawn` declara `runtimeDeps=["libc++"]`, ELF con `DT_NEEDED libc++_shared.so`, carga OK con la ruta del proveedor Nix; wrapper de Neovim incluye `libc++` y ejecuta LuaJIT/tree-sitter. | El catálogo/flake instalado por el bundle firmado es el snapshot público (`2026-12-17T10:46:33Z`) y no lleva `runtimeDeps`; falta publicar el catálogo combinado B+D (sin publicación en esta sesión). |
| NPS-010 | Implementado en fuente | `default.nix`: `PATH` solo con `nativeBuildInputs`; `buildInputs`/`propagated` en variables de rol `TERMUXPKGS_*`; `dependencyRoles`; compatibilidad de env clásico. Regresiones `test_termuxpkgs`. | Falta build/evaluación real con paquetes nativos en Android/aarch64. |
| NPS-011 | Preservado / corregido | `fixupPhase` valida ELF con `dontStrip`/`dontPatchELF`, procesa `.so` no ejecutables y trata fallo de `patchelf` como fatal; intérprete Bionic/glibc. Regresiones `test_native_runtime`. | Sin ejecución nueva de build real que dispare el fallo fatal en dispositivo/AVD. |
| NPS-012 | Preservado / corregido; **probado en dispositivo** | `termuxpkgs_rewrite_shebang` conserva argumentos directos, `env -S`, CRLF, sin newline final, espacios/`&`, modo/inodo. Regresiones `test_native_runtime`, `test_termuxpkgs`; **físico:** `test_patch_shebangs_conserva_argumentos_y_sin_newline` OK en Android aarch64 (bash real del dispositivo). | Ruta pública S2 v1 bloqueada por bindings; cubierta aparte en candidato v2 (AND-005). |
| NPS-014 | Corregido en fuente; **cualificado en Android** | Wrappers Vim/Neovim resuelven symlinks y limpian `LD_LIBRARY_PATH`/`LD_PRELOAD`/variables Lua/Vim heredadas; fijan solo cierre/preload previsto; `compat-gate.py` rechaza concatenación heredada. Regresiones `test_gen_flake`, `test_compat_gate`. **Físico:** Vim 9.2 reparado (`vim-ok`, entorno hostil rc=0) y Neovim 0.13.0 reparado (LuaJIT, lpeg, tree-sitter C/Lua, `functional-ok`) con wrappers que hacen `unset` y fijan solo su cierre. | El flake reconstruido localmente no se publica; la generación pública sigue siendo el snapshot anterior. |
| **NPS-015** | **Reconciliado y probado en dispositivo** | Traza de proveedor lógico cualificado (B) contra referencias inmutables embebidas (D); `logicalReferences`/`preservedReferences`, `providerSources`, `selectedProviderQualified`, `effectiveRuntimeClosure`; referencias históricas materializadas en `hiddenDrvs`; no se sustituye una referencia inmutable embebida; fallo cerrado si falta referencia embebida/materialización requerida por S2. Regresiones `test_closure_plan` + `test_gen_flake`. **Físico:** catálogo reconstruido expone trazas reales en `c-toxcore-static` y `fcgiwrap` (proveedor seleccionado distinto de la referencia histórica embebida, `hiddenDrvs/hiddenInputs` presentes y materializados en store, `drvPath` evaluable); 127 tests en dispositivo incl. preservación/fallo cerrado. | Sin publicación de nueva generación del catálogo combinado. |
| AND-001 | Corregido en fuente (estático) | `s2-align.py` valida límites de segmentos, `p_filesz<=p_memsz`, `p_align` y congruencia `(p_vaddr-p_offset) % align`. Regresiones `test_s2_align`. | Evidencia estática; no acredita runtime Android 16 KiB. |
| AND-002 | Corregido en fuente | `s2-align.py --strict` devuelve 1 con incompatibles/errores; modo informe conserva 0. Regresión `test_and002_strict_exit_status_y_modo_informe`. | No existe consumidor CI automático actual; el contrato enforceable es `--strict`. |
| AND-003 | Corregido en candidato privado v2 | `s2-adapt-v2.py` convierte `DT_RPATH` a `DT_RUNPATH` con `--set-rpath`, valida ausencia de RPATH persistente; metadatos `convertedFrom`/`adapterVersion`. Regresiones `test_s2_adapt_v2`. | No publicado: bindings públicos fijan v1. Requiere promoción F y resolución dinámica representativa en Android. |
| AND-004 | Corregido en candidato privado v2 | Wrapper conserva intérprete `/system/bin/*` o store inmutable válido; no neutraliza shebang innecesariamente. Regresiones `test_s2_adapt_v2`. | Misma limitación de publicación F y ejecución Android que AND-003. |
| AND-005 | Corregido en candidato privado v2 | Conserva argumento opcional crudo del shebang directo; parsea `env -S` con `shlex.split` y lo mantiene separado; `exec_argv` correcto. Regresiones `test_s2_adapt_v2`. | Misma limitación F/Android. |
| AND-006 | Corregido en candidato privado v2 | Wrapper resuelve su cadena de symlinks antes de localizar directorio real/ejecutable. Regresión de ejecución host real con dos symlinks. | Ejecución host `/bin/sh`, no Android 4/16 KiB; publicación pendiente F. |
| AND-007 | Corregido en candidato privado v2 | Wrapper hace `unset LD_LIBRARY_PATH LD_PRELOAD` y fija solo `LD_LIBRARY_PATH` del cierre declarado. Regresión de ejecución host con entorno heredado malicioso. | Misma limitación F/Android. |
| AND-008 | Corregido en candidato privado v2 | `$ORIGIN` por profundidad del objeto (`bin/`→`../lib`, `lib/foo/`→`../../lib`, raíz→`lib`) preservando plugins anidados. Regresión `test_and008_per_object_directory_origin_runpath`. | Misma limitación F/Android. |
| AND-009 | Corregido en fuente (estático) | `compat-audit.py` inspecciona args/env con `shlex.split`: flags unidas/separadas, `-Wl`/`-Xlinker`, `--sysroot`, allowlist y traversal; rpath `$ORIGIN/../..` legítimo. Regresiones `test_compat_audit` (11 ataques + legítimos). | Análisis estático: construcciones dinámicas de shell no enumerables escapan; auditoría con Nix real/AVD pendiente. |

Resumen: **17 entradas B + 17 entradas D = 34**. B mantiene su 17/17 en
fuente; D conserva 1 STAGED (NPS-006), NPS-008/NPS-012/NPS-014/NPS-015
cualificados en Android con el flake/catálogo reconstruido localmente (sin
publicar el catálogo combinado), AND-003…008 corregidos en candidato privado
no publicado, y las dos coordinaciones B×D (NPS-013, NPS-015) reconciliadas
en el SHA `20df4288…` y probadas en dispositivo.

## 4. CI no publicadora sobre `20df42880a3d6ba59c9dbeae835875ef6d8f5246`

Todos los runs siguientes apuntan al SHA combinado exacto y verificaron que
no se modificaron releases, snapshots, Pages, cachés ni bindings públicos.

| Workflow / evento | Run | Resultado | Detalle |
|---|---|---|---|
| `lint` push | `52687056628` | **success** | `shell`: syntax check, `unittest discover -s tests -v`, ShellCheck. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687056628> |
| `lint` pull_request (PR #10) | `52687123891` | **success** | Mismo gate en el PR. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687123891> |
| `catalog` push | `52687056424` | **success** (solo validación) | `allow_catalog_build=false`; jobs `check` y `validate` success, `catalog` y `release` **skipped**. No publicó. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687056424> |
| `flake-eval` push | `52687056394` | **success** | `plan` + `flake-eval (x86_64)` + `flake-eval (aarch64)`. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687056394> |
| `m22-pacman` dispatch | `52687259366` | **success** | `compare (x86_64)` y `compare (aarch64)`. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687259366> |
| `bootstrap-parity-qual` dispatch | `52687263433` | **success** | `qualify (aarch64)` y `qualify (x86_64)`; artefactos `parity-qual-aarch64-52687263433` (sha256 `81d944b6cad1faf1dea4267b11e0bcc151d3a904f51a3f1fe3727ff30fe9c0e7`), `parity-qual-x86_64-52687263433` (sha256 `766e6f7db5c61b20425ad77fad461ee9d54598d10142f431fbb98cb1ded5c70b`). No publica. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687263433> |
| `candidate-bootstrap` dispatch x86_64 | `52687271015` | **success** | Fixture firmada con clave de producción verificada contra `keys/catalog-metadata.pub.pem`; `catalogId=ae8b8ca1bc51b8e5857a966f24049edaf8d7433bc79860591774e10d8de17cdc`, `snapshot=da8d5f41dcfd444f7bdb8a5152973b139a07b6f7094debfce3f04174f8dc9700`. Solo artefactos de Actions. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687271015> |
| `candidate-bootstrap` dispatch aarch64 | `52687267295` | **success** | Misma verificación con clave de producción; `catalogId=cb79364b1fa87720f274b1c8031e50e66075b465ee2e18057e4ba0c80e09e56a`, `snapshot=1ef405c846543c267f4af7bd6202fddfb8bdd4ead1b9d53864e5ea8f21cb0fad`. Solo artefactos de Actions. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687267295> |
| `build` dispatch (`libgc libblake3`, `eval_only=false`) | `52687335668` | **success** | `plan` + `build (x86_64, libgc libblake3, true, true, false)` + `build (aarch64, libgc libblake3, true, true, false)`. `want_nix=false`, por lo que el paso de publicación `.deb`/release no se ejecuta. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687335668> |
| `s2-package` dispatch (`publish=false`) | `52687340757` | **success** | `validate`, `build (x86_64)`, `build (aarch64)` success; `pages` **skipped**; sin paso de publicación. Artefactos `s2-build-x86_64-52687340757` (sha256 `ab56e8b5f526d35256cde582dc19fd45593cf394658d27ba424ef13fae0e9840`) y `s2-build-aarch64-52687340757` (sha256 `dbf411c962014fe716cf956941fb3631036b782a7b227c8c8f516a34d77b4496`). <https://github.com/Leonisaurov/termux-nix/actions/runs/52687340757> |
| `android-emulator` dispatch (`mode=smoke`, `api_level=33`, `page_size=4k`) | `52687348849` | **success** | AVD x86_64 API 33, `PAGE_SIZE=4096`; smoke dentro de Termux: `nix --version` (Nix 2.36.0), `prefetch local`, `copy desde cache`, `hello ejecuta`, `FAILS=0`; artefacto `android-emulator-52687348849-smoke` (sha256 `fd99223b2168a65254a9086a2da98b819ca785be48f8e2fa2275fc901a9586e1`). Solo 4 KiB x86_64; sin 16 KiB. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687348849> |
| `repair-package` dispatch (`publish=false`) | `52687345236` | **failure (preexistente, no regresión)** | `validate` success; `build (x86_64)` y `build (aarch64)` fallan porque el índice `Packages` vivo de `packages-cf.termux.dev` ya no coincide con el `catalog.tsv` firmado publicado: `gen-flake` omite 1256/1817 paquetes (`salida reconstruida no coincide con catalog.tsv`) y no expone `vim` S1. `pages` skipped (no publicó). **Paridad comprobada contra `main` baseline `071dcca5…`**: mismo `skipped=1256`, `packages=1817`, mismo resultado; es deriva de snapshot/índice upstream, no de esta integración. <https://github.com/Leonisaurov/termux-nix/actions/runs/52687345236> |

Comprobaciones de no publicación: `gh release list` no muestra releases
nuevas (las últimas `nar-*` son del 2026-12-28); `git ls-remote --tags`
conserva `v0.4.2-m22` en `50885639…`; `git ls-remote` confirma `main` en
`071dcca5…` y las ramas originales B/D en `bfa721f9…` / `be2d7afa…`.

## 5. Regresiones locales

Sobre el árbol reconciliado (antes de commit `20df4288…`):

- `python3 -m unittest tests.test_gen_flake tests.test_converter
  tests.test_closure_plan tests.test_multirepo_catalog tests.test_catalog_parity
  tests.test_catalog_checkpoint -q` → **172 tests OK**.
- `python3 -m unittest tests.test_m13_profile tests.test_m21_m22_upgrade
  tests.test_s2_adapt_v2 tests.test_s2_adapt tests.test_compat_audit
  tests.test_compat_gate tests.test_native_runtime
  tests.test_build_candidate_flake tests.test_termuxpkgs -q` →
  **168 tests OK (skipped=1)** (skip por ausencia de Nix local).
- Batería previa snapshot/source/checkpoint → **142 tests OK**.
- `python3 -m py_compile scripts/gen-flake.py scripts/termux-apt-to-nix.py
  scripts/termux-nix-closure.py` y `git diff --check` → OK.
- El run `lint` CI (`52687056628` / `52687123891`) ejecuta además
  `unittest discover -s tests -v` completo y ShellCheck → success.

## 6. Artefactos privados firmados (solo Actions)

Los bundles candidatos se firmaron con la clave de producción (la firma se
verificó contra `keys/catalog-metadata.pub.pem` dentro del workflow) y se
subieron únicamente como artefactos privados de Actions. **No** se publicaron
en Releases, caché, snapshot ni Pages.

| Arch | Run | Artefacto | Tamaño | Digest SHA-256 | `catalogId` / `snapshot` |
|---|---|---|---|---|---|
| aarch64 | `52687267295` | `candidate-bootstrap-aarch64-52687267295` (artifact id `18213568706`) | 74 950 590 B | `sha256:f53654fbe52c62f3c2ca948ca9aeeb789bd5a31f6381c125424f0c8a93e6efcf` | `cb79364b1fa87720f274b1c8031e50e66075b465ee2e18057e4ba0c80e09e56a` / `1ef405c846543c267f4af7bd6202fddfb8bdd4ead1b9d53864e5ea8f21cb0fad` |
| x86_64 | `52687271015` | `candidate-bootstrap-x86_64-52687271015` (artifact id `18213294466`) | 75 460 880 B | `sha256:95309874a8f8ec62c99abd7184407940ac748df268a736c4bba6b295a0bb0a1f` | `ae8b8ca1bc51b8e5857a966f24049edaf8d7433bc79860591774e10d8de17cdc` / `da8d5f41dcfd444f7bdb8a5152973b139a07b6f7094debfce3f04174f8dc9700` |

Los logs de proxy asociados son `candidate-bootstrap-<arch>-<run>-logs`
(251 B, digests `sha256:e2e183a9…` y `sha256:d3007efb…`). El bundle incluye
`SHA256SUMS`, `bootstrap-<arch>.tar.gz`, `bootstrap-<arch>.tar.gz.json`
(firmado y verificado), `candidate-info.json`, `snapshot.json(.sig)`,
`termux-flake.tar.gz(.sig)` y `catalog.tsv(.sig)`. Esta es una **cualificación
privada de candidato**, no una distribución pública.

## 7. Cualificación física, 16 KiB y requisitos restantes

### Dispositivo físico — cualificación B+D ejecutada (2026-12-29/30)

Teléfono SM-G781U `ANON-DEVICE-01`, acceso vía `tx` con `setsid` y logs en
disco (`$HOME/bd-qual/`). No se ejecutó Docker/QEMU/MicroVM/emulador local.
No se hizo `pm clear`, no se desinstaló Termux, no se borraron ficheros de
usuario ni se tocaron SELinux/root/particiones.

**Características registradas:**

- Android 13 (SDK 33), security patch `2025-10-01`, modelo SM-G781U,
  `arm64-v8a` / `aarch64`, kernel `4.19.113-27223811`.
- **`PAGE_SIZE=4096` (4 KiB)**; no se declara 16 KiB.
- SELinux `Enforcing` (`getenforce`), contexto del proceso
  `u:r:untrusted_app_27:s0:c12,c259,c512,c768`.
- `Seccomp: 2`, `NoNewPrivs: 0`; uid `u0_a780` (`uid=10780`).
- Termux app `0.119.0-beta.3`; `termux-tools 1.46.0+really1.45.0-1`.
- Al iniciar la sesión **no había entorno A+C ni Nix previo** en el
  teléfono: el prefijo era un bootstrap pacman fresco de la sesión. No se
  borró nada del usuario; los scratch A+C previos se preservaron en host
  (`/tmp/opencode/aplusc-preserved/`) antes de liberar espacio en
  `/data/local/tmp`. El prefijo pacman anterior quedó como respaldo `usr-n`.

**Verificación del artefacto privado (reutilizado exacto):**

- Worktree `integration/audit-dependency-native-runtime`, producción
  `20df42880a3d6ba59c9dbeae835875ef6d8f5246`, evidencia HEAD previa
  `c1dd19e38b7895c0fe50f9f9bb54f58b8640e26e`.
- `candidate-bootstrap-aarch64-52687267295` de run `52687267295` (id de
  artefacto `18213568706`, 74 950 590 B, digest
  `sha256:f53654fbe52c62f3c2ca948ca9aeeb789bd5a31f6381c125424f0c8a93e6efcf`).
- `bootstrap-aarch64.tar.gz` interno: 72 324 396 B, sha256
  `01600cbda97c87e85890ab9c22f65dfe69b86d12159636ed2c7f453899d824a5`;
  manifiesto sha256
  `e868ff8c9c45cc69268df8c33e48167df6170bab9555b0f81e495cd41c177304`;
  firma sha256
  `e2400cee817fa60bbe3566d993e2111267623233a3475b1864bbfdc27e33f468`.
- `SHA256SUMS` y firmas Ed25519 de `bootstrap-aarch64.tar.gz.json`,
  `snapshot.json`, `termux-flake.tar.gz` y `catalog.tsv` verificadas contra
  `keys/catalog-metadata.pub.pem`; hash interno coincide con manifiesto,
  `candidate-info.json` y metadatos del artefacto de Actions. No se
  sustituyó por el artefacto A+C ni por `v0.4.2-m22` público.

**Grupo 1 — bootstrap y paridad de perfil: PASS**

- `prepare` + `install --swap --yes` rc=0; swap `usr` ↔ `usr-n`; Nix
  `2.36.0`. Procedencia activa:
  `auth_policy=production`, `artifact_sha256=01600cb…`,
  `manifest_sha256=e868ff8c…`, `release_version=v0.4.2-m22-62-g20df428`,
  `freshness=initial`, `generation=hqkqci173m2sxkiqb05687k6jkmpd80v-profile`.
- `$HOME/.nix-profile` y `$PREFIX/nix/var/nix/profiles/default` resuelven a
  la misma generación `hqkqci173…` (`default -> default-2-link`); generación
  previa `default-1-link` conservada; `nix profile list --json` devuelve los
  elementos del perfil con `originalUrl=flake:termux`.
- Scripts instalados en `$PREFIX/nix/bin` coinciden byte a byte con
  `20df4288…`: `termux-nix-closure.py` `82c2884f…`, `termux-nix-migrate-profile.py`
  `f84e5cd1…`, `termux-nix-profile-hook` `484a579d…`, `termux-nix-bootstrap`
  `08edf906…`, `termux-nix` `6ce3c45a…`, `termux-nix-activate` `3321582b…`,
  `termux-nix-env.py` `c388b94d…`.
- Wrapper de perfil `$PREFIX/bin/pkg` (shim al frontend `termux-nix pkg`)
  responde `--help` rc=0.
- **Matiz de procedencia:** el flake/catálogo **instalado por el bundle
  firmado** es la instantánea pública firmada
  (`generated=2026-12-17T10:46:33Z`, `count=2928`, flake sha256
  `f7e2fc2e278a4afb701ce1db41922012ab89b34eb0333c3f6d9f5da56f1b0b4a`,
  catálogo `e1ed1f49…`): `libandroid-spawn` **no** declara `runtimeDeps` en
  ese catálogo. El bundle re-firma el snapshot público; no regenera el flake
  desde B+D. Por eso la cualificación de runtime B+D se hizo con un flake
  reconstruido localmente (sin publicar) en `$HOME/bd-flake` desde
  `scripts/gen-flake.py` (`fed1a2da…`) + `catalog.tsv` firmado del candidato:
  flake `d49d01e7…`, catálogo `fccacebb…`, `catalogId=4b359b50…`,
  `runtimeDeps=["libc++"]` en `libandroid-spawn`, `hiddenDrvs=6` y trazas
  NPS-015 reales.

**Grupo 2 — resolución de dependencias corregida (NPS-013/NPS-015, proveedores
alternativos, referencias lógicas): PASS en dispositivo**

- En el teléfono, con el árbol fuente `20df4288…` y fixtures del repo:
  `python3 -m unittest -v tests.test_gen_flake tests.test_closure_plan
  tests.test_multirepo_catalog tests.test_converter` → **127 tests OK**
  (25.089 s). Incluye ciclos runtime válidos NPS-013, rechazo de ciclos de
  build, preservación/fallo cerrado NPS-015, alternativas OR/proveedores
  virtuales y selección por capacidad.
- Catálogo reconstruido real: `c-toxcore-static` declara `deps=["c-toxcore"]`,
  `hiddenInputs=[…kgyjqc0y…-termux-c-toxcore-0.2.23-aarch64.drv]`,
  `logicalReferences` con `embeddedInputDrvs=[kgyjqc0y…]`,
  `selectedProviderDrvs={c-toxcore: jfhjdds5…}`,
  `effectiveRuntimeClosure=[jfhjdds5…, kgyjqc0y…]`,
  `providerSources={"c-toxcore": "same-name-attr"}`. `fcgiwrap` análogo con
  `embeddedInputDrvs=[lf19p0v0…fcgi-2.4.7]` y proveedor seleccionado
  `infb9h9i…fcgi-2.4.11`; ambos `hiddenInputs` existen en el store
  (`exists=True`) y `nix eval …drvPath` evalúa. El catálogo real no tiene
  ciclos runtime, por lo que los campos NPS-013 condicionales quedan ausentes
  (contrato de bytes intacto); la semántica de ciclos se cubrió con las
  regresiones anteriores en dispositivo.

**Grupo 3 — runtime nativo (Vim, Neovim, libandroid-spawn/libc++, exec/ELF,
shebang, wrappers de perfil, aislamiento): PASS en dispositivo**

- Derivaciones reales producidas/ejecutadas:
  - `libc++`: `3xc4qnjl2npfk3b2pn9g9z9ri036nf9r-termux-libc++-30-aarch64`
    (`libc++_shared.so`).
  - `libandroid-spawn`: `7j0qjizd91f2vngnazbp4yfmp5c77r2q-termux-libandroid-spawn-0.3-aarch64`;
    `lib/libandroid-spawn.so` ELF aarch64 con cadenas `DT_NEEDED`
    `libc++_shared.so`, `libc.so`, `libdl.so`; `ctypes.CDLL` carga OK con
    `LD_LIBRARY_PATH=<libc++>/lib`. Control negativo: también carga sin
    `LD_LIBRARY_PATH` porque el prefijo Termux tiene su propio
    `$PREFIX/lib/libc++_shared.so`; se registra así y **no** se usa como
    prueba de aislamiento. La evidencia de cierre es que el wrapper/closure
    B+D incluye el `libc++` del store.
  - Vim reparado: drv `mkz0j2kkp75lxvl3k217kn7hfk5k322k-…-termux-repair.drv`,
    out `brhanndcw8d5pmv8489ds2xxdayxs26-termux-vim-9.2.1550-aarch64-termux-repair`;
    `VIM - Vi IMproved 9.2` (patches 1-228, 230-1550); edición headless
    escribe `vim-ok`; con `LD_LIBRARY_PATH=/tmp/evil`, `VIMRUNTIME=/tmp/evil`,
    `LUA_PATH=/tmp/evil`, `LUA_CPATH=/tmp/evil` sale rc=0; wrapper
    `VIM_WRAPPER_ISOLATION=PASS` (hace `unset` y fija solo su cierre).
  - Neovim reparado: drv `4zalcvqf37gkn5m84l2hcsqja5d69mxs-…-termux-repair.drv`,
    out `xahrkz3a6kjziskp21ym475sdivyvki6-termux-neovim-0.13.0-1-aarch64-termux-repair`;
    `NVIM v0.13.0`, LuaJIT 2.1; wrapper
    `NVIM_WRAPPER_ISOLATION=PASS` y `NVIM_CLOSURE_LIBCXX=PASS` (incluye la
    ruta `3xc4qnjl…libc++-30/lib`); con entorno hostil, Lua `lpeg` carga,
    tree-sitter C/Lua parsea (`root_c translation_unit`, `root_lua chunk`),
    escribe `nvim-ok` y devuelve `functional-ok` rc=0.
  - Shebang/argumentos: `test_patch_shebangs_conserva_argumentos_y_sin_newline`
    sobre `nix/termuxpkgs/setup.sh` en el teléfono → OK (conserva `-e -x`,
    `env bash -e`, `env -S`, CRLF, sin newline, nombres con espacios/`&`).
- Todo se ejecutó con el flake reconstruido local desde fuente `20df4288…`;
  no se publicó ni se sustituyó el snapshot público.

**Grupo 4 — S2 v2: NO DISPONIBLE (no aprobado)**

- No existe artefacto/bindings privados construidos de S2 v2. El run público
  `52687340757` (`s2-package`, `publish=false`) produce el artefacto S2 v1
  público inspeccionado en host; existe el script privado
  `scripts/s2-adapt-v2.py` y el fixture
  `tests/fixtures/s2-adapter-v2-candidate-bindings.json`, pero no un
  candidato v2 construido con bindings privados. Se registra **unavailable**,
  no pass. La vía física S2 v2 y AND-003…008 siguen pendientes de promoción
  firmada en F.

**Grupo 5 — persistencia transaccional, rollback y reinicio de Termux: PASS**

- Rollback real: `termux-nix-bootstrap rollback --yes` rc=0; transacción
  `20261230T061905Z.30175` pasa a `phase=rolled-back` (`rolled_back_at`
  `2026-12-30T06:51:07Z`), `usr` vuelve al prefijo pacman anterior, el
  candidato queda en `usr-n`, `nix` deja de estar en el prefijo activo.
- Restauración real del candidato sin re-descargar: `install --swap --yes
  --dest /data/data/com.termux/files/usr-n` rc=0; nuevo `txid`
  `20261230T065110Z.5861`, journal `phase=done`, transacción `committed`
  (`2026-12-30T06:51:11Z`), procedencia y generación idénticas
  (`hqkqci173…`), `nix 2.36.0`, wrapper `pkg --help` rc=0, Vim/Neovim
  post-restore rc=0.
- Marcadores de usuario antes/después de rollback/restore/reinicio con
  sha256 idéntico: `$HOME/bd-qual/user-marker.txt`
  `4c16d7d45b9906b2c9f0dd5c94f5b89d2c129906e4bae1f64a1f3b3940b9e342` y
  `$HOME/.config/tn-bd-marker`
  `e2deea4700cbb0024af37970a5263151d3624beb2b504272ca62eb1da07ba714`.
- **Reinicio de Termux:** `adb shell am force-stop com.termux` +
  relanzamiento de `com.termux/.HomeActivity` (pid nuevo `7193`, token de
  bridge nuevo en logcat, `tx status` ok). Tras el reinicio: `nix 2.36.0`,
  procedencia `v0.4.2-m22-62-g20df428`, perfil `hqkqci173…`, marcadores
  idénticos, Vim/Neovim/`libandroid-spawn`/`libc++` presentes y ejecutables,
  `STATUS_FROM_STAGED_RC=0`, `PKG_HELP_RC=0`.

**Estado final del dispositivo y recuperación:**

- `usr` = prefijo candidato B+D activo; `usr-n` = prefijo pacman anterior
  conservado como respaldo de rollback; sidecars `usr-n.provenance`,
  `usr-n.sha256`; transacción `.usr.bootstrap-tx` `phase=committed`; journal
  `phase=done`; lock `.usr.bootstrap.lock` presente. `/data` 108 G total,
  ~107 G usado, ~970 MiB libres (100 %, sin cambios destructivos).
- Logs completos en dispositivo `$HOME/bd-qual/group3a.log`,
  `group3b.log`, `group4.log`, `group4c*.log`, `group5.log`,
  `group6-{pre,post}.log`; copia en host
  `/tmp/opencode/bd-qual/final-logs/bd-qual/`.
- **Fallos preexistentes, sin ocultar ni debilitar:** `repair-package` run
  `52687345236` failure por deriva del índice `Packages` upstream; desajuste
  de pin `termuxpkgs`; NPS-006/Recipe v4 STAGED; promoción pública pendiente
  de S2 v2. Ninguno se declara corregido por esta sesión física.

### Hueco 16 KiB (explícito, no cerrado)

- No hay teléfono aarch64 16 KiB ni AVD local utilizable; el AVD de CI
  ejecutado es x86_64 **4 KiB**. La validación estática (`s2-align.py`,
  `validate-deb.sh`, `s2-adapt-v2.py` con ELF sintéticos) y las pruebas host
  **no** acreditan ejecución en Android/Bionic con `PAGE_SIZE=16384`.
- Para cerrar el hueco hace falta un entorno Android/Bionic 16 KiB real o
  emulador estable documentado con `PAGE_SIZE=16384`, registrar ejecución de
  binarios por arquitectura/tamaño de página, y separar columnas
  metadata/expuesto/construido/instalado/ejecutado/calificado. El adaptador
  S2 v2 privado y `s2-align --strict` quedan listos para esa validación, pero
  no la sustituyen.

### Requisitos para Workstream F (S2 v2 y publicación)

- Promover una nueva generación firmada de bindings S2 con el adaptador v2
  (`scripts/s2-adapt-v2.py`, `ADAPTER_VERSION=2`, sha256
  `13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8`),
  regenerar evidencia de caché y validar el contrato de publicación.
- La v1 pública permanece intacta: `scripts/s2-adapt.py` sha256
  `c3345721066700c2d8ebe4a6341d84f724d37ba059961188ef040fd06758be57`,
  `s2/packages.json` y checks de integridad sin debilitar. Hasta esa promoción,
  AND-003…008 se declaran **corregidos en candidato privado**, no publicados.
- El desajuste de pin/snapshot de `termuxpkgs` sigue siendo responsabilidad F,
  visible y sin ocultar ni modificar snapshots públicos.
- **Actualización F1 (2026-12-30)**: en la rama F1 (PR #11) ya se construyeron
  bindings S2 v2 privados y firmados en CI para aarch64 y x86_64, con el
  adaptador v2 y el pin resuelto desde el tag de release; siguen siendo
  privados y no publicados. Detalle en §9.

### Requisitos para NPS-006 / Recipe v4 (STAGED)

- Migrar el builder S1 de `$PREFIX/bin` mutable a inputs inmutables del store
  (`bash`, `coreutils`, `findutils`, `dpkg-deb` fijados), con toolchain
  explícitamente fijado y `s1BuilderContract.pinned=true` (hoy
  `stage=parity-locked-s1`, `pinned=false`).
- Reconstruir y publicar una nueva generación de catálogo/caché firmada con
  paridad de derivaciones verificada; no se declara corregido en esta ronda
  ni se cuenta la evaluación offline como corrección.

### Distinción de estados

- **Corrección en fuente**: B (17/17) y D (mecanismos NPS-007…015, AND-001/002/009
  y AND-003…008 en el script privado v2), más reconciliación NPS-013/NPS-015.
- **Cualificación privada de candidato**: bundles `candidate-bootstrap`
  firmados en artefactos de Actions y `s2-adapt-v2.py` con bindings
  candidatos privados; no distribuidos.
- **Distribución pública**: sin cambios; `v0.4.2-m22`, Releases, Pages,
  snapshots, caché y bindings públicos intactos.

## 8. Estado de readiness

El PR combinado #10 está **abierto y listo para revisión**, con CI no
publicadora en verde sobre el SHA de producción `20df4288…`, regresiones
locales en verde y cualificación física B+D en SM-G781U completada:
bootstrap/perfil, dependencias NPS-013/NPS-015, runtime nativo
Vim/Neovim/libandroid-spawn/libc++/shebang/wrappers, rollback/restore y
persistencia tras reinicio de Termux **PASS**. En la integración B+D original
S2 v2 estaba **unavailable**; la rama F1 (PR #11) ya cualificó en privado S2
v2 con bindings firmados para ambas arquitecturas y candidatos coherentes
(§9), sin publicarlos ni promoverlos, y el hueco 16 KiB sigue **abierto**.
**No debe fusionarse** hasta revisión del propietario. Los bloqueos abiertos
que quedan son externos al código de integración física: infraestructura real
16 KiB, publicación/promoción de S2 v2 y de un catálogo/flake combinado con
`runtimeDeps`/referencias lógicas, y migración Recipe v4 para NPS-006.


## 9. Workstream F1 — coherencia, procedencia y cualificación privada S2 v2 (2026-12-30)

- **Rama y PR**: `fix/audit-snapshot-candidate-integrity`, worktree
  `/home/leonisauro/Develop/Termux/wt-f1-snapshot`, PR #11
  (<https://github.com/Leonisaurov/termux-nix/pull/11>) abierto contra
  `integration/audit-dependency-native-runtime`, **sin fusionar**. Código:
  `d53c63774b11162c75bede5f7ea31f84a0ba461e` +
  `bfde358f094189c2f483f0ae4725635898b75c66`. `main` `071dcca5…`,
  integración `279bf4f3…` y `v0.4.2-m22` `5088563917c1` intactos; sin tocar
  snapshots, caché, bindings públicos, tags, Releases ni Pages.
- **Procedencia y manifiesto**: `scripts/candidate-provenance.py` y
  `ci/build-candidate-fixture.py` generan `candidate-info.json(.sig)` como
  metadato separado (schema 1, `private_only=true`, `published=false`,
  `not_stable=true`, `stable_release=false`, source commit/ref y hashes de
  snapshot/flake/catálogo/termuxpkgs), sin modificar el manifiesto bootstrap
  schema 1 ni añadir claves a su contrato.
- **Entrada congelada coherente**: `ci/prepare-frozen-catalog.py` deriva
  `catalog.tsv` canónico del flake base publicado y filtra `packages.json`
  vivo a ese inventario para `gen-flake.py --reuse-flake-tar`, usado por
  fixture candidata, `repair-package.yml` y `s2-candidate-v2.yml`. Causa raíz
  de los fallos previos sobre `d53c637`: el `catalog.tsv` público arm tenía
  144 filas ausentes del flake y el índice APT vivo añadía altas nuevas no
  publicadas; `gen-flake` falla cerrado ante `skipped>0`. En `bfde358` el
  inventario expuesto se conserva completo (aarch64 2928, x86_64 3064) y
  `skipped=0`.
- **Pin y GEN-004/GEN-005**: `scripts/qualification-pin.py` resuelve el pin
  `termuxpkgs` desde el tag de release en `m22-declarative.yml` y
  `android-emulator.yml`; `scripts/prune-snapshots.py` verifica NARs también
  en el retorno temprano rc=3 (GEN-004) y rechaza retención negativa antes de
  mutar preservando retención cero (GEN-005), con regresiones en
  `tests/test_remote_flake.py`, `tests/test_qualification_pin.py` y
  `tests/test_m22_declarative.py`.
- **CI no publicadora sobre `bfde358`**:

| Workflow / run | Resultado | Evidencia |
|---|---|---|
| `lint` `52735276569` (push) y `52735286261` (PR) | success | sin cambios públicos |
| `candidate-bootstrap` x86_64 `52735352023` | success | artefacto `candidate-bootstrap-x86_64-52735352023` id `18233893374`, 75 490 885 B, digest `sha256:0dfb93f197c9d5a0b00576315bdaa6ccd3569882b6172e323b8871bbbd66b4a1` |
| `candidate-bootstrap` aarch64 `52735356865` | success | artefacto `candidate-bootstrap-aarch64-52735356865` id `18232794835`, 74 940 899 B, digest `sha256:2ee46a4c359ab1801e1f7f91fd0a930128e2466fefcf8bc7c8748848af0c9dab` |
| `repair-package` `52735361266` (`arch=both`, `publish=false`) | success | artefactos `repair-build-aarch64-52735361266` id `18233548998` (1 134 095 B, `sha256:074281a2…`) y `repair-build-x86_64-52735361266` id `18232794653` (1 199 515 B, `sha256:f12be67c…`) |
| S2 v2 privado `52735366063` (aarch64) | success | artefacto `s2-candidate-v2-aarch64-52735366063` id `18234366976`, 85 278 B, `sha256:21328d6c…` |
| S2 v2 privado `52735370187` (x86_64) | success | artefacto `s2-candidate-v2-x86_64-52735370187` id `18234692759`, 85 172 B, `sha256:9c052a06…` |

- **Candidatos privados firmados**: snapshot x86_64
  `136746d7d81b81c107a928385600910c78054c0f147506bc11e9941a235f6792`,
  `catalogId` `eea92db0…`, bootstrap sha256
  `bce927fc6699a05f87599073f6d2c07732e765ce85f767c0e04cf5939c566213`;
  snapshot aarch64
  `d24fd2311dfa69a7d28fd8567e33013fc9c7a684459720ca47ab3f32f3582cab`,
  `catalogId` `4b359b50…`, bootstrap sha256
  `a08d00ee1d792459981f4ef091566ff9ba0fda0c3d6e127403b48c3d78cfc6f5`.
  En ambos bundles `SHA256SUMS` completo verificó OK y las firmas Ed25519 de
  `candidate-info.json`, `snapshot.json`, `catalog.tsv`, `termux-flake.tar.gz`
  y manifiesto bootstrap se verificaron con `keys/catalog-metadata.pub.pem`.
- **Reparación**: `repair-package` congelado usa inventario 2928/3064 con
  `skipped=0`; `vim` construido dos veces de forma reproducible e
  independiente (`aarch64` narHash `sha256:1jz74wdv…`, `x86_64` narHash
  `sha256:1jxpr85k…`), sin referencia directa S1 ni symlinks rotos/absolutos;
  0 fallos de validate/build.
- **S2 v2 privado**: 12 paquetes candidatos v2 en ambas arquitecturas,
  `adapterVersion=2`, `s2Skipped=0`, reproducción independiente en dos builds
  con store/estado frescos y sustituto desactivado, `privateOnly=true`,
  `published=false`, `notStable=true`, `stableRelease=false`,
  `publicBindingsModified=false`, `candidateAdapterSha256=13cb105c…`,
  `publicAdapterV1Sha256=c3345721…` y `publicRecipeSha256=5e6e97b4…`.
  Bindings privados firmados: aarch64 sha256
  `7c01d6490fe673bf9e5599a836a5b8be67c0a734990b54e74a0dbcf0555e9c72`
  (firma `d8dd62b8…`), x86_64 sha256
  `d7c9885c949dd7027bf4d2474a59aba96ee061407ca4260ca430753b67a24ded`
  (firma `6d4ec761…`), ambas firmas verificadas OK. `s2/packages.json` y
  `scripts/s2-adapt.py` públicos no cambiaron.
- **Pruebas locales**: suite completa **1410 OK (skipped=1)**; focalizadas de
  provenance/repair/S2/pin/declarative OK; `py_compile`, `git diff --check`,
  YAML y `bash -n` OK; reproducción local congelada con `skipped=0` en ambas
  arquitecturas. No se ejecutó Docker/QEMU/MicroVM/emulador local ni se
  modificó el teléfono físico en F1; no se relanzó la matriz AVD/declarativa
  pesada (el pin queda cubierto por tests unitarios y estáticos).
- **Límites**: NPS-006 sigue STAGED; hueco 16 KiB abierto; S2 v2 y candidatos
  son privados de Actions, no distribuidos ni promovidos; no se declara
  readiness de release estable. **Siguiente**: revisión del propietario en PR
  #11 y, solo con autorización explícita, promoción/publicación.

## 10. Integración final B+D+F en `main` (2026-12-30, sesión 66)

> Esta sección actualiza el estado de la §8: el propietario autorizó la
> integración de fuentes de PR #11 y PR #10 con merges normales, sin por ello
> habilitar promoción ni publicación estable.

- **SHA autoritativo de integración de fuentes en `main`**:
  `d4f138198f830d2884672afdf78d2a692289ec4e`. El bloque documental que añade
  esta sección es el commit inmediatamente posterior en `main` y no cambia
  código fuente.
- **Secuencia de merges normales**:
  - PR #11 (`fix/audit-snapshot-candidate-integrity` →
    `integration/audit-dependency-native-runtime`), HEAD `7f638c555e4ef8595402b2ff6884314b408adb99`,
    merge commit `b1ac7f9c3bacc8bda3d48699f8e3ac8302182f91`, padres
    `279bf4f372318da69ec107eb90cd21b3c0a0f0c5` + `7f638c55…`.
  - PR #10 (`integration/audit-dependency-native-runtime` → `main`), HEAD
    `b1ac7f9c…`, merge commit `d4f13819…`, padres
    `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e` + `b1ac7f9c…`.
  - Sin squash, rebase ni force-push; ramas de desarrollo conservadas. PRs
    #8 y #9 siguen abiertos y quedan integrados vía PR #10.
- **Historia preservada**: B producción `38b3f5d04055fad80f10be89ca7d5bd234d85ae6`,
  D producción `1271410eec6688ba5400db8464b91efe8921e7ee`, F1
  `7c35f1c24f182b33a4958515ca875bb2f91c88b5`/`bfde358f094189c2f483f0ae4725635898b75c66`,
  F2 `0d414b7d6bc70fcc1c4e81ca7cb72ccfb8adf68d`, F3
  `9871402939248a3d145312fab856a7e96c24b154` y corrección CI `7f638c5`
  presentes en integración y `main`. El árbol de `b1ac7f9c…` es idéntico al
  de `7f638c5` (`93712d108262282237c29d88879f67d60f336324`).
- **Salvaguardas de publicación verificadas**:
  - `.github/workflows/catalog.yml`: job `release` exige
    `github.event_name == 'workflow_dispatch' || github.event_name == 'schedule'`;
    nunca publica en `push`/`pull_request`; regresión en
    `tests/test_ci_plan.py`.
  - `build.yml`, `s2-package.yml`, `publish.yml`, `pages.yml` y
    `promote-release.yml`: mutación pública solo con `workflow_dispatch`
    explícito y `publish=true` (más política de elegibilidad en promoción);
    sin rutas de mutación automática en push/PR.
  - Verificado en runs push: `catalog` y `release` **skipped**; `pages`
    **skipped** en `s2-package`.
- **CI pre-merge (`7f638c5`)**: `lint` push `52847242730` success; `lint` PR
  `52847249922` success; `catalog` push `52847242841` success
  (`catalog`/`release` skipped); `flake-eval` push `52847242752` success.
- **CI post-merge no publicadora (`d4f1381`)**: `lint` `52848525673` success;
  `catalog` `52848525722` success (`validate`/`check` OK, `catalog`/`release`
  skipped); `flake-eval` `52848525671` success (x86_64/aarch64); `s2-package`
  `52848526042` success (`validate`, `build x86_64/aarch64`, `pages` skipped).
  Pruebas locales focalizadas: **90 OK** (`test_release_policy`,
  `test_candidate_manifest`, `test_candidate_provenance`,
  `test_s2_candidate_v2`, `test_ci_plan`, `test_p0_fresh_gate`,
  `test_android_update_flow`); `git diff --check` OK.
- **Distribución pública sin cambios**: tag `v0.4.2-m22` sigue en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50` con sus 11 assets del
  2026-12-26; sin releases/tags/assets/snapshots/bindings/Pages nuevos o
  reemplazados por la integración; sin exportación de secretos de firma; sin
  Docker/QEMU/MicroVM/emulador local; dispositivo físico no modificado.
- **Matriz de disposición actualizada B+D+F**:

| Elemento | Estado | Evidencia / límite |
| --- | --- | --- |
| Integración B+D | Fusionada en `main` vía PR #10 | merge `9c18ac7`/`228137c`, producción `20df428`, evidencia §1–§8 |
| Workstream F1 (procedencia, candidatos privados, S2 v2 privado) | Fusionado en `main` vía PR #11→#10 | `bfde358`; runs `52735352023`/`52735356865`/`52735361266` |
| Workstream F2 (política/gobernanza/salvaguardas) | Fusionado en `main`; `catalog` guard añadido en `7f638c5` | `0d414b7`; `workstream-f2-2026-12-30.md` |
| Workstream F3 (schema 2 privado, NARs S2 v2, sesión física acotada) | Fusionado en `main`; evidencia preservada | `9871402`; runs `52832010589`/`52832005764`; `workstream-f3-2026-12-30.md` |
| NPS-006 / Recipe v4 | **STAGED / pendiente** | sin cambio; requiere Recipe v4 |
| B22 Android 16 KiB | **Pendiente/BLOCKED** | sin entorno/hardware real 16 KiB; SM-G781U es 4 KiB |
| PERF-005 | **Diferido a Workstream E** | mecanismo de mutaciones intermedias de perfil no corregido |
| Workstreams E y G | **No iniciados** | baseline autoritativo `main` `d4f13819…` |
| S2 v2 | Cualificado en privado aarch64 12/12; **no promovido** | `s2-v2-promotion` rc=2 `constructed_private`, `nativeExecutionQualified=false`; bindings públicos v1 intactos |
| Gates no ejercitados | **Pendientes** | Vim/Neovim funcional, emulador 4 KiB, fresh-install/migration/S2 v1 compat, x86_64 nativo |
| Firma de producción de evidencia de cualificación | **Ausente** | política real `qualification_incomplete`, `signaturesVerified=false`, `--allow-local-dev` |
| Elegibilidad release estable | **NO concedida** | `promotionEligible=false`, `stableReleaseReady=false`; publicación requiere autorización explícita |

- **Límites y siguiente**: se preservan NPS-006 STAGED/Recipe v4 pendiente,
  B22 16 KiB pendiente/BLOCKED, PERF-005 diferido a Workstream E, hallazgos
  E/G no iniciados, S2 v2 privado sin promoción pública, casos de cualificación
  no ejercitados, x86_64 nativo pendiente y ausencia de evidencia firmada de
  producción; la promoción a release estable **no fue autorizada ni
  concedida**. No se reabrió cualificación completada ni se tocó el
  dispositivo físico. Baseline autoritativo para futuros Workstreams E/G:
  `main` `d4f138198f830d2884672afdf78d2a692289ec4e` (más este bloque
  documental).
