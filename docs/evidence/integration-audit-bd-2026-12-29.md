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
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`. Tampoco se tocó el teléfono
  físico ni se ejecutó infraestructura local Docker/QEMU/MicroVM/emulador.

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
| **NPS-013** | **Reconciliado en integración** | Ciclos runtime válidos como metadatos; corte determinista a `inputDrvs` Nix acíclicos en conversor y `gen-flake reconstruct()`; `nixInputDepends`/`cycleDroppedDeps` condicionales; ciclos de build y `nixInputDepends` cíclicos fallan cerrado; `declaredDeps` conserva cierre runtime efectivo. Regresiones `test_converter` + `test_gen_flake` + `test_closure_plan`. | Sin ciclo de build verificado en runtime físico; la semántica Nix queda cualificada en fuente + CI. |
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
| NPS-008 | Implementado en fuente; parcial en Android | `RUNTIME_DEPENDENCY_OWNERS = {"libandroid-spawn": ["libc++"]}`, `runtimeDeps` del catálogo/meta, cierre recursivo, sin `extraDeps` de Neovim; `compat-gate.py` lo exige. | B debe publicar `runtimeDeps` en catálogo combinado; falta ejecución nativa representativa Neovim/libandroid-spawn en Android. |
| NPS-010 | Implementado en fuente | `default.nix`: `PATH` solo con `nativeBuildInputs`; `buildInputs`/`propagated` en variables de rol `TERMUXPKGS_*`; `dependencyRoles`; compatibilidad de env clásico. Regresiones `test_termuxpkgs`. | Falta build/evaluación real con paquetes nativos en Android/aarch64. |
| NPS-011 | Preservado / corregido | `fixupPhase` valida ELF con `dontStrip`/`dontPatchELF`, procesa `.so` no ejecutables y trata fallo de `patchelf` como fatal; intérprete Bionic/glibc. Regresiones `test_native_runtime`. | Sin ejecución nueva de build real que dispare el fallo fatal en dispositivo/AVD. |
| NPS-012 | Preservado / corregido | `termuxpkgs_rewrite_shebang` conserva argumentos directos, `env -S`, CRLF, sin newline final, espacios/`&`, modo/inodo. Regresiones `test_native_runtime`, `test_termuxpkgs`. | Ruta pública S2 v1 bloqueada por bindings; cubierta aparte en candidato v2 (AND-005). |
| NPS-014 | Corregido en fuente | Wrappers Vim/Neovim resuelven symlinks y limpian `LD_LIBRARY_PATH`/`LD_PRELOAD`/variables Lua/Vim heredadas; fijan solo cierre/preload previsto; `compat-gate.py` rechaza concatenación heredada. Regresiones `test_gen_flake`, `test_compat_gate`. | Falta ejecución nativa nueva de Vim/Neovim reparados en Android. |
| **NPS-015** | **Reconciliado en integración** | Traza de proveedor lógico cualificado (B) contra referencias inmutables embebidas (D); `logicalReferences`/`preservedReferences`, `providerSources`, `selectedProviderQualified`, `effectiveRuntimeClosure`; referencias históricas materializadas en `hiddenDrvs`; no se sustituye una referencia inmutable embebida; fallo cerrado si falta referencia embebida/materialización requerida por S2. Regresiones `test_closure_plan` + `test_gen_flake`. | Falta cualificación de runtime Android con un caso real de proveedor lógico sustituido frente a referencia histórica; sin publicación de nueva generación. |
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
fuente; D conserva 1 STAGED (NPS-006), 1 implementado/parcial (NPS-008), 1
corregido en candidato privado no publicado (AND-003…008), y las dos
coordinaciones B×D (NPS-013, NPS-015) quedan reconciliadas en el SHA
`20df4288…`.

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

### Dispositivo físico (pendiente de autorización)

- **No se modificó ni se cualificó el teléfono físico SM-G781U
  (`RFCNB036HWV`, Android 13) en esta sesión.** Cualquier sesión física
  requiere confirmación separada del propietario y acceso exclusivo antes de
  tocar el dispositivo.
- La evidencia física previa de A+C es de **4 KiB** y no se reutiliza como
  prueba de la integración B+D ni de 16 KiB.
- Sesión física combinada propuesta (solo tras autorización): upgrade
  reversible con staging y respaldo del prefijo, **sin `pm clear`**, sin
  desinstalar Termux ni borrar datos, ejecución con `setsid`/log en disco,
  agrupada y reanudable, registrando `PAGE_SIZE=4096` (aarch64 4 KiB) y sin
  declarar 16 KiB.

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
publicadora en verde sobre el SHA de producción `20df4288…` y regresiones
locales en verde. **No debe fusionarse** hasta revisión del propietario. Los
bloqueos abiertos son externos al código de integración: autorización/acceso
exclusivo para la sesión física SM-G781U, infraestructura real 16 KiB,
promoción firmada S2 v2 en F y migración Recipe v4 para NPS-006.
