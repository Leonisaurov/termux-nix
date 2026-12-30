# Workstream B — repository dependency resolution (2026-12-28)

## 1. Baseline, branch and SHAs

- Baseline: `origin/main` at `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`.
- Worktree: `/home/leonisauro/Develop/Termux/wt-workstream-b`.
- Branch: `fix/audit-repository-dependency-resolution`.
- Workstream: B of the consolidated audit remediation program (resolver,
  Pacman adapter, repository config/snapshot/CLI consistency).
- Production commits in this qualification:
  - `b7f2099` — resolver, Pacman adapter and snapshot/config consistency
    corrections plus regression suite.
  - `4c4195d` — accept alpm version comparators in Pacman `Provides` metadata
    (fix for real TUR metadata caught by `m22-pacman`).
  - `07df000` — complete virtual-provider traversal, explicit platform
    virtuals, bounded closure convergence/final collision validation,
    runtime/build cycle separation in converter and closure planner, and
    `SEMANTICS_REV` bump.
  - `6ca115dc77f931f6d1cfb763758d53600e114fa0` — shared resolver option
    analysis, exhaustive bounded provider selection for selective Pacman
    subset imports (NPS-003), and deterministic bounded backtracking fallback
    with distinct solution/unsatisfiable/incomplete outcomes in the multirepo
    resolver and closure planner (NPS-016). Report semantics revision is
    `m21-multirepo-3:<format>`.
  - `38b3f5d04055fad80f10be89ca7d5bd234d85ae6` — keep unrelated closure
    paths in the bounded-search starting state and only allow removing
    automatic dependency-alternative candidates, so file collisions with
    closure paths remain fatal (regression caught by the profile-hook test).
    Final production SHA for this qualification.
- Isolation: local `main` checkout untouched; no public release, snapshot,
  Pages, cache, tag, `v0.4.2-m22` or device changes; no local Docker/QEMU/
  MicroVM/emulator/Android execution.

## 2. Scope and preserved invariants

Workstream B owns 17 findings: `NPS-001`, `NPS-002`, `NPS-003`, `NPS-004`,
`NPS-005`, `NPS-009`, `NPS-013`, `NPS-016`, `TNX-001`, `TNX-002`, `TNX-003`,
`TNX-004`, `TNX-R01`, `TNX-R02`, `GEN-006`, `GEN-007`, `GEN-008`.
`TNX-003` is not Workstream A's `TN-003` (gzip uncompressed-size estimation).

Preserved without reopening: Workstream A authentication/provenance/ownership/
recovery/bootstrap safeguards; Workstream C transaction/locking/external lock
hierarchy; profile migration; bootstrap/catalog derivation parity; signed
snapshot asset resolution; publication guards; physical-device evidence.
`H-006` and `NPS-007` were not reopened. `termuxpkgs` pins and the canonical
signed flake/catalog contracts were not hidden or altered (the pin mismatch
remains visible and out of scope).

## 3. Branch reconciliation matrix (selective integration only)

| Source branch | Reviewed commits | Decision | Traceability |
|---|---|---|---|
| `fix/m21-provider-version-fallback` | `0d39909`, `5080f5a`, `a3d7977` | Integrated resolver/import semantics and regression fixtures; adapted to complete candidate handling, OR groups, final consistency and diagnostics. | `scripts/multirepo-catalog.py`, `scripts/pacman_db.py`, `tests/test_multirepo_catalog.py`; findings NPS-001/002/003/013/016, TNX-R01. |
| `fix/repo-pilot-partial-cross-source` | `f63fac9` | Integrated partial-planner fix for broken cross-source closures and its regression test, without importing unrelated docs/ledger files. | `scripts/repo-pilot.py`, `tests/test_repo_pilot.py`; finding NPS-003/NPS-004 closure isolation. |
| `fix/aarch64-flake-exposure-gap` | `a939b1a`, `096d33c`, `e56edaa`, `c8bab3a`, `af8ba1d` | Selectively integrated only the non-publishing comparison fixes (`package_count`, `_source_summary`) and test/workflow count usage. Did not import branch evidence snapshots or make flake/catalog exposure claims beyond evidence. | `scripts/pacman-compare.py`, `.github/workflows/m22-pacman.yml`, `tests/test_pacman_compare.py`. |
| `canary/bat-aarch64-qualified` | remote `origin/canary/bat-aarch64-qualified` | Reviewed as evidence/workflow-only; not imported. No resolver correctness or publication functionality taken from the canary branch. | No code imported; canary artifacts/publication untouched. |

No branch was merged wholesale; no remote branch was modified or deleted.

## 4. Authoritative disposition of the 17 findings

Labels used below: **source-corrected** (named mechanism fixed in source with
local regressions; qualification status in §8), **partial/conditional**
(known limitation documented, not claimed complete), **boundary** (corrected
inside Workstream B, external ownership explicitly coordinated).

| ID | Mechanism / authoritative definition | Implementation commit(s) | Regression assertion(s) | Remaining uncovered path | State |
|---|---|---|---|---|---|
| NPS-001 | Unversioned virtual providers must not satisfy versioned dependencies (`termux-apt-to-nix.py` `candidates_for()`/resolution; multirepo resolver; closure planner). | `b7f2099` (resolver/closure versioned capability check, converter no version inheritance); `07df000` (explicit provider options and platform behavior). | `tests.test_converter.ConverterRegressionTests.test_version_satisfies_none_no_cumple_restriccion`, `test_provides_sin_version_no_satisface_restriccion`; `tests.test_multirepo_catalog.ResolverSemanticsTests.test_provides_sin_version_no_satisface_restriccion`; `tests.test_closure_plan.ClosurePlanTests.test_nps001_provee_sin_version_no_satisface_restriccion_en_closure`. | None identified in the three selection paths; real fetched TUR/Debian metadata is exercised by `m22-pacman` CI, but host-Python backend differences remain host-dependent (covered by TNX-R02 controlled failure). | Source-corrected |
| NPS-002 | A rejected version-incompatible alternative must not mark a package broken if another eligible alternative satisfies; violation only when no alternative satisfies. | `b7f2099` (resolver OR groups, converter alternatives); `07df000` (converter per-group analysis and healthy-option selection, broken propagation); `6ca115d`, `38b3f5d` (shared resolver option analysis and bounded alternative/provider reconsideration in resolver, selective Pacman import and closure planner). | `tests.test_converter.ConverterRegressionTests.test_alternativa_fallida_no_contamina_grupo_y_virtual_con_restriccion`, `test_alternative_fallback_when_first_missing`; `tests.test_multirepo_catalog.ResolverSemanticsTests.test_grupo_or_con_alternativa_ausente_resuelve_la_sana`, `test_proveedor_broken_no_bloquea_proveedor_sano`, `test_nps016_reconsideracion_coordinada_de_proveedor`; `tests.test_closure_plan` NPS-002/016 cases; selective import `test_nps003_multiples_proveedores_no_descarta_candidato_sano_posterior`, `test_nps003_or_cruzado_repo_elige_alternativa_sana_posterior`. | Bounded search is limited by `--max-search-states` (default 20000 states) and by the modeled candidate universe (configured repos/ABI/version/capability/conflict rules); budget exhaustion is reported as incomplete, not unsatisfiable. No profile mutation or physical-device installation was performed. | Source-corrected (bounded search) |
| NPS-003 | Catalog expansion must traverse the complete eligible provider set of a virtual capability, not only the first provider / a selection among already-included packages. | `07df000` (legacy converter `enqueue_all_providers`, seed virtual expansion and all satisfying providers queued; broken-provider propagation); `b7f2099` (multirepo resolver complete provider indexing/fixpoint; partial pilot isolation); `6ca115d`, `38b3f5d` (shared `Resolver.dependency_options`/`analyze_dependency_group`; selective Pacman import explores all eligible catalog/system/Pacman options via deterministic bounded backtracking with visited-state deduplication and final independent validation). | `tests.test_converter.ConverterRegressionTests.test_expansion_recorre_todos_los_proveedores_y_evita_roto`; `tests.test_multirepo_catalog.ResolverSemanticsTests.test_proveedor_broken_no_bloquea_proveedor_sano`; `SelectivePacmanImportTests.test_nps003_multiples_proveedores_no_descarta_candidato_sano_posterior`, `test_nps003_or_cruzado_repo_elige_alternativa_sana_posterior`, `test_nps016_cambio_coordinado_de_proveedor_por_conflicto`, `test_nps016_combinacion_insatisfacible_conflicto`, `test_nps016_presupuesto_agotado_no_es_insatisfacibilidad`, `test_nps016_determinismo_repetido`; `tests.test_repo_pilot` partial cross-source isolation tests. | Selective import remains intentionally partial (only packages reachable from seeds plus reusable catalog/system capabilities), with bounded search (`--max-search-states`, default 20000) and the same candidate-universe limits as NPS-016. No device installation of the resulting store paths was performed. | Source-corrected (catalog expansion and subset import) |
| NPS-004 | Closure planner must index/resolve by capability, not only package name; installation-time dependency satisfaction must be verified. | `b7f2099` (`entry_has_provide`, `options_for_group` scanning all candidates by capability/Provides, final consistency in `plan_closure`); `07df000` (capability regression and final validation). | `tests.test_closure_plan.ClosurePlanTests.test_nps004_resuelve_proveedor_por_capacidad_versionada`, `test_nps001_provee_sin_version_no_satisface_restriccion_en_closure`, `tests.test_repo_pilot` manifest/closure tests. | Closure planner is validated against synthetic/prebuilt store metadata locally and in CI unit tests; no profile mutation/installation was executed on the physical device (out of scope). | Source-corrected |
| NPS-005 | Closure planning must terminate boundedly, fail explicitly on budget exhaustion, and validate final dependencies/conflicts/collisions before authorizing profile mutation. | `07df000` (`converged` flag, `--max-rounds`/automatic budget, explicit non-convergence error, independent final validation of dependencies, conflicts, runtime cycles and file collisions; `converged` in JSON output); `6ca115d`, `38b3f5d` (greedy fast path preserved, bounded backtracking fallback with `--max-search-states`, explicit `resolution_status` and search stats; final independent validation retained). | `tests.test_closure_plan.ClosurePlanTests.test_nps005_presupuesto_agotado_falla_explicito`, `test_colision_de_archivos_entre_seleccionados_rechaza`, `test_dependencia_exacta_incompatible_rechaza_con_cadena`, `test_nps016_insatisfacible_por_versiones_exactas_en_conflicto`, `test_nps016_presupuesto_agotado_busqueda_incompleta`, `test_nps016_determinismo_y_camino_greedy`, plus final consistency checks in `plan_closure`. | Final validation proves consistency of the selected set within the modeled candidate universe; budget exhaustion yields `incomplete`, never proof of unsatisfiability. Explicit `--max-rounds` preserves its historical non-convergence contract (iteration-budget message). Profile mutation itself remains outside this workstream run. | Source-corrected (consistency, boundedness and bounded search fallback) |
| NPS-009 | Unknown dependencies must not disappear as virtual; require explicit platform capability handling and unsatisfied dependency reporting. | `07df000` (legacy converter `PLATFORM_VIRTUAL_DEPENDENCIES = {sh, libc}` aligned with `sources/repos.json:system_virtual_dependencies`; unknown unconstrained deps become explicit missing diagnostics/broken owner); `b7f2099` (resolver uses only explicit config virtuals and reports unresolved groups/missing alternatives). | `tests.test_converter.ConverterRegressionTests.test_dependencia_desconocida_no_se_convierte_en_virtual`, `test_capacidades_de_plataforma_alineadas_con_repos_json`; `tests.test_multirepo_catalog.ResolverSemanticsTests.test_virtual_de_sistema_satisfecho_y_virtual_con_restriccion_roto`, `test_dependencia_ausente_con_diagnostico_explicito`; `tests.test_repo_sources` config validation. | Platform capabilities are an explicit static allowlist (`sh`, `libc`); no runtime probing of device capabilities is done (by design, keeps resolution deterministic and fail-closed). | Source-corrected |
| NPS-013 | Circular dependency handling must distinguish valid runtime cycles from impossible build cycles, consistently between converter and derivation reconstruction. | `b7f2099` (build deps separated from runtime graph/cycles in resolver/closure; `build_depends_groups`; build deps never enter runtime closure); `07df000` (converter reports `runtime_cycles` and `build_cycles` separately; closure planner reports valid runtime cycles in `runtime_cycles` without treating them as fatal profile-plan errors; warning text states Workstream D boundary). | `tests.test_converter.ConverterRegressionTests.test_ciclos_runtime_y_build_se_reportan_separados`; `tests.test_multirepo_catalog.ResolverSemanticsTests.test_dependencias_de_build_no_contaminan_ciclos_de_runtime`; `tests.test_closure_plan.ClosurePlanTests.test_nps013_ciclo_runtime_valido_se_informa_no_es_error`, `test_nps009_dependencia_de_build_no_participa_en_planificacion`. | **Boundary with Workstream D:** `scripts/gen-flake.py reconstruct()` still rejects any cycle in `depends` because Nix derivation `inputDrvs` cannot be cyclic; Workstream B did not modify D independently. `runtime_cycles` from converter must be treated by D/consumers as metadata, while `build_cycles` are invalid for reconstruction. | Source-corrected in B; D integration boundary documented |
| NPS-016 | Greedy highest-version selection plus iterative corrections is not a globally complete solver; coordinated multi-package changes must be handled or limitation documented accurately. | `b7f2099` (greedy selection + bounded fixpoint + final consistency/diagnostics); `07df000` (explicit bounded convergence failure and docstring stating non-global completeness); `6ca115d`, `38b3f5d` (deterministic bounded backtracking with canonical visited-state deduplication and controlled budget: per-package conflict fallback in `Resolver`, cross-package selection search in closure planner and selective Pacman import; final independent validation; distinct `solution`/`unsatisfiable`/`incomplete` outcomes). | `tests.test_multirepo_catalog.ResolverSemanticsTests.test_nps016_reconsideracion_coordinada_de_proveedor`, `test_nps016_insatisfacible_por_conflicto_demostrado`, `test_nps016_presupuesto_resolvedor_incompleto_no_insatisfacible`, `test_nps016_camino_greedy_y_determinismo`, `test_nps013_ciclo_runtime_valido_en_resolvedor`; `SelectivePacmanImportTests` NPS-016 tests; `tests.test_closure_plan` NPS-016 tests (coordinated provider/version, conflict reconsideration, OR/runtime-cycle/conflict, exact-version unsat, budget incomplete, determinism/greedy fast path). | **Resolved within supported model and bounded resources, not an unconditional completeness claim:** exact search only over the modeled candidate universe (configured repos/ABI/version/capability/conflict/file-collision rules); unsupported dependency semantics still fail closed; default budget 20000 visited states (`--max-search-states`); budget exhaustion is reported as `incomplete` and never as proof of unsatisfiability. Greedy fast path remains the ordinary-install path; search only activates when greedy selections conflict or fail to converge. | Source-corrected (bounded coordinated search); completeness bounded by model and budget |
| TNX-001 | Pacman split/base package metadata family. | `b7f2099` (`pacman_db.py` parses `base`/`pkgbase`, `split_package`, `.db` split metadata, package archive metadata). | `tests.test_pacman_db` `test_pkg_archive_pkgbase_split_y_operaciones_no_soportadas`, `test_load_db_lee_desc_depends_y_elige_mayor_version`; `tests.test_multirepo_catalog.test_repo_pacman_se_importa_sin_concatenar`. | Original literal audit title not recovered; ID retained as mechanism family. Adapter parses metadata only; it does not execute pacman or install packages. | Source-corrected (mechanism family) |
| TNX-002 | Pacman version/release/epoch comparison family. | `b7f2099` (`parse_version`/`compare_versions` epoch/pkgver/pkgrel and tilde; version satisfaction in resolver/import). | `tests.test_pacman_db.VersionTests.test_compare_versions_epoch_y_pkgrel`, `test_parse_version`, `test_version_satisfies`, `test_version_satisfies_requires_declared_version`; `tests.test_pacman_compare.test_normaliza_epoch_y_release_de_empaquetado`. | Original literal audit title not recovered; comparison is pure Python deterministic, not a live `vercmp` differential beyond real metadata comparison CI. | Source-corrected (mechanism family) |
| TNX-003 | OpenPGP signing subkeys accepted only under the pinned primary fingerprint. | `b7f2099` (`verify_detached_signature` checks pinned primary from `VALIDSIG`, `verify_package_pgpsig`; InRelease path accepts subkey under pinned primary and propagates timeout). | `tests.test_pacman_db` `test_verify_detached_signature_acepta_subclave_de_primaria` (and wrong-primary rejection); `tests.test_repo_sources.test_verify_inrelease_propaga_timeout_y_acepta_subclave`. | Requires `gpg` and keys in environment; real signed source verification is exercised by `m22-pacman` CI, not by local fake signatures only. | Source-corrected (mechanism family) |
| TNX-004 | Install-script / unsupported Pacman operations must be reported rather than dropped. | `b7f2099` (`parse_install` extracts known hooks, records unsupported functions/commands; package archive records unreadable/empty `.INSTALL` as unsupported operations). | `tests.test_pacman_db` `test_pkg_archive_pkgbase_split_y_operaciones_no_soportadas`, `test_parse_pkg_archive_metadatos_scripts_conffiles_alternativas`. | Unsupported operations are explicitly reported, not translated/executed; actual hook execution semantics remain outside the metadata adapter. | Source-corrected (mechanism family) |
| TNX-R01 | OR alternatives must not be lost when flattened; downstream OR-group consumption must be verified, not just parser output. | `b7f2099` (`parse_dep_groups` preserves logical OR groups per line in `.db`/desc; `normalize_record`/`parse_pacman_packages` propagate `depends_groups`); `07df000` downstream integration tests; `6ca115d`, `38b3f5d` shared option analysis and bounded OR alternative/provider search in selective import. | `tests.test_pacman_db` `test_parse_dep_groups_preserva_or_y_operadores_alpm`, `test_load_db_depends_separado_preserva_grupos_or`; `tests.test_multirepo_catalog.PacmanAdapterIntegrationTests.test_tnx_r01_or_pacman_se_consume_en_resolver_downstream`, `test_tnx_r01_import_selectivo_consume_grupo_or_pacman`, `SelectivePacmanImportTests.test_nps003_or_cruzado_repo_elige_alternativa_sana_posterior`; Debian OR tests in `ResolverSemanticsTests`. | Selective import consumes OR groups with bounded search over all eligible options; completeness remains bounded by budget/model as documented for NPS-016. | Source-corrected (parser + downstream resolver/import) |
| TNX-R02 | zstd archive support must not depend silently on host Python/backend; equivalent parsing via supported backends and controlled failure when none available. | `b7f2099` (adapter fallback `compression.zstd` / `zstandard` / `zstd` binary, explicit error); `07df000` (resource leak fix and backend-equivalence/controlled-failure regressions). | `tests.test_pacman_db` `test_zstd_db_se_lee_o_falla_explicito`, `test_tnx_r02_zstd_backends_equivalentes_y_fallo_controlado` (Python `zstandard` fallback equivalence, binary fallback equivalence, corrupt binary error, no-backend error). | Unit test uses controlled fake decompressed payload to exercise dispatch without host dependency; real `.db`/`.pkg.tar.zst` parsing is exercised by `m22-pacman` CI where `zstd` binary is explicitly installed. | Source-corrected |
| GEN-006 | Missing mandatory `base_url` must fail controlled validation. | `b7f2099` (`repo-sources.py` schema validation requires `base_url`, checks types, controlled `SourceError`). | `tests.test_repo_sources.test_config_base_url_obligatoria_y_errores_controlados`, `test_config_real_valida_y_claves_coinciden`. | None identified; config fixture uses local test paths. | Source-corrected |
| GEN-007 | Failed local snapshot refresh must not leave inconsistent/partial generations. | `b7f2099` (staging directory, verify index/signature/count before atomic swap; previous generation preserved on failure; inventory atomic). | `tests.test_repo_sources.test_fetch_source_atomico_preserva_snapshot_previo_al_fallar`, `test_fetch_all_inventario_incluye_fallos_y_meta_previo`. | Real network refresh not run locally; `m22-pacman` CI performs signed fetch of real sources. No public snapshots were modified. | Source-corrected |
| GEN-008 | JSON and human source listing must apply the same source filters (`--include-disabled`). | `b7f2099` (`repo-sources.py list` applies shared filter; JSON and human output use same selected set; InRelease timeout/inventory parity). | `tests.test_repo_sources.test_list_json_y_humano_filtran_igual_include_disabled`, `test_cli_list_json_y_index_url`, `test_verify_inrelease_propaga_timeout_y_acepta_subclave`. | Display-only CLI paths covered by unit/subprocess tests; no publication/Pages action performed. | Source-corrected |

## 5. Pacman adapter details

- `parse_dep_groups` preserves logical OR dependency groups from `depends`/
  `makedepends`; `parse_dep_field` retains the flat historical view for
  Provides/Conflicts/Optdepends. Unsupported operators (`!=`, `==`, `<>`, …)
  and invalid names fail closed with `PacmanError`.
- Split packages preserve `base`/`pkgbase` and `split_package`; `depends` and
  `depends`-file entries merge per package directory; `build_depends` uses
  `makedepends` separately from runtime dependencies.
- `.INSTALL` parsing reports unsupported functions/commands and unsupported
  package operation files explicitly in `unsupported_operations`.
- `.db`/`.pkg.tar.*` reading supports zstd through `compression.zstd`,
  `zstandard`, or the `zstd` binary; absent all three it raises an explicit
  unsupported error instead of silently ignoring compression. The declaring
  comparison workflow `.github/workflows/m22-pacman.yml` installs/checks the
  `zstd` binary explicitly; local tests cover backend dispatch with controlled
  payloads and controlled failure when no backend is available.
- OpenPGP detached signatures accept a signing subkey only when the
  `VALIDSIG` primary-key fingerprint equals the pinned primary fingerprint;
  wrong primary keys, bad signatures and failures still fail closed.
- `%PROVIDES%` accepts alpm version comparators (real TUR metadata publishes
  e.g. `mesa<22.3.3-2`); the declared version is exposed as the capability
  version, while unsupported operators remain rejected by the dependency
  parser. This was verified against the fetched `termux-pacman-tur` x86_64
  `.db` (436 packages parsed, `mesa` providers indexed).

## 6. Repository config, atomic snapshots and CLI details

- `sources/repos.json` validation requires `base_url` (http/https/file),
  controlled error types and deterministic validation order.
- `fetch_source` downloads verifies and writes into a hidden staging
  directory next to the destination, then atomically replaces the generation.
  A failed download, signature check, package count or metadata write leaves
  the previous snapshot intact and cleans staging directories.
- `verify_inrelease` now receives the configured timeout for its InRelease
  fetch and accepts subkeys under the pinned primary fingerprint.
- `fetch-all` computes package counts before the atomic swap, writes the
  inventory atomically, includes failures, and retains prior metadata for
  failed/unfetched attempted sources.

## 7. Revision provenance, root causes and commit traceability

- `SEMANTICS_REV` was advanced from `apt-semantics-2` to `apt-semantics-3`
  in `07df000` because converter selection/dependency semantics changed
  (complete virtual-provider traversal, versioned `Provides` satisfaction,
  OR-group health handling, explicit platform virtual allowlist). This is
  intentionally a revision-contract change without editing public snapshots:
  `scripts/build-catalog.sh` records `--semantics-rev`, and
  `scripts/repo-sync.py` obtains `converter_semantics_rev()` and includes it
  (together with `system_virtual_dependencies`) in `policy_fingerprint`, so
  old (`apt-semantics-2`) and new (`apt-semantics-3`) catalog/checkpoint
  provenance are distinguishable. Existing public evidence and historical
  test fixture strings with `apt-semantics-2` were left untouched.
- Root causes corrected:
  - Provider/version semantics dropped alternatives when a literal existed,
    inherited package versions for unversioned `Provides`, flattened Pacman
    OR groups, and lacked complete provider traversal/final consistency.
  - Legacy converter expansion only enqueued the first provider; unknown
    unconstrained dependencies were silently treated as virtual instead of
    explicit platform capabilities; OR analysis could let a broken provider
    mask a healthy one.
  - Closure planner lacked explicit convergence failure/budget exhaustion and
    independent final file-collision validation; runtime cycles were treated
    as fatal instead of valid runtime metadata separate from build cycles.
  - Pacman `Provides` with alpm comparators (real TUR `mesa<22.3.3-2`) was
    over-rejected until `4c4195d`.
  - Subkey rejection was caused by comparing only `VALIDSIG` field 2 (signer
    fingerprint) with the pinned primary; InRelease had the same defect.
  - Non-atomic refresh wrote index/signature/meta in place before counting;
    `base_url` was indexed before validation; `list --json` ignored
    `--include-disabled`; batch inventory discarded failed sources' prior
    metadata and `verify_inrelease` omitted timeout propagation.

## 8. Tests executed locally

Commands (no Docker/QEMU/emulator/device):

```
python3 -m unittest tests.test_converter tests.test_closure_plan tests.test_pacman_db tests.test_multirepo_catalog tests.test_repo_sync tests.test_repo_sources -q
python3 -m unittest tests.test_repo_pilot tests.test_pacman_compare tests.test_recover_catalog_deps tests.test_incremental_recovery tests.test_catalog_checkpoint tests.test_gen_flake tests.test_docs_commands -q
python3 -m py_compile scripts/*.py tests/*.py
git diff --check
```

Result summary on final production changes (`38b3f5d`):
- Focused Workstream B modules: **152 tests OK** in 15.554 s (offline
  expected messages from repo-sync failure-path tests only). This includes
  `test_multirepo_catalog` **50 tests OK** and `test_closure_plan`
  **23 tests OK** with the new bounded-search fixtures and the closure-path
  collision regression, plus regressions for NPS-001/003/004/005/009/013/016,
  TNX-R01/R02 and converter `apt-semantics-3`.
- Broader related modules (pilot, compare, catalog recovery/checkpoint,
  gen-flake, docs commands): **122 tests OK** in 8.707 s.
- Profile-hook/closure/resolver combined focused run: **132 tests OK** in
  77.787 s (`test_m13_profile`, `test_closure_plan`,
  `test_multirepo_catalog`).
- `py_compile` and `git diff --check`: clean (no whitespace errors).
- Historical baseline full discovery before these final hardening edits:
  **1324 tests, OK (skipped=1)** in 856.405 s (recorded in earlier evidence).
  Local execution used no Docker/QEMU/MicroVM/emulator or physical device.

### 8.1 NPS-003 / NPS-016 bounded resolution architecture and measurements

- Shared resolver semantics: `Resolver.dependency_options()`,
  `Resolver.allowed_repo_ids()` and `Resolver.analyze_dependency_group()` are
  reused by catalog analysis, selective Pacman import, and conflict checks.
  Repository policy, ABI compatibility, capability `Provides` versions, OR
  alternatives and deterministic ordering are not reimplemented per caller.
- Greedy fast path: ordinary resolution keeps the historical selection
  (first healthy option / self-provider); `search.visited_states` reflects
  one state per package and `search.method` stays `greedy`. Bounded search
  activates only when selected dependency edges conflict (resolver), when
  greedy leaves selection errors or auto budget does not converge without an
  explicit `--max-rounds` (closure planner), or during selective Pacman
  subset search over all eligible options.
- Bounded search: deterministic DFS with canonical visited-state
  deduplication, controlled budget (`--max-search-states`, default 20000),
  and final independent validation of dependencies, conflicts, allowed
  repos and selected coverage before accepting a solution.
- Outcome distinction: `solution`; `unsatisfiable` (exhaustive search of the
  modeled candidate universe with no valid assignment); `incomplete`
  (budget exhausted; message explicitly says search incomplete and does not
  prove unsatisfiability). Unsupported dependency syntax still fails closed
  during parsing.
- Targeted fixtures added: multiple eligible providers in selective Pacman
  import (bad earlier provider never discards good later provider);
  coordinated provider change across conflicts; cross-repo OR alternative;
  unsatisfiable conflict/exact-version combinations; valid runtime cycles
  (reported, not fatal); search-budget exhaustion (`incomplete`); repeated
  deterministic byte-identical output; ordinary-install greedy path.
- Resource measurements (local synthetic fixtures, 20 iterations each,
  Python 3 process baseline RSS included; no Docker/QEMU/MicroVM/emulator):

  | Scenario | Mean wall time | Visited states | Max RSS |
  |---|---|---|---|
  | Catalog build fixture (5 repos, 29 selected, 1 runtime cycle) | 0.011828 s | greedy (`0` search fallback/budget stats) | 29528 KiB |
  | Selective Pacman import, 3 candidates with bad first provider | 0.004348 s | 3 (`bounded-backtracking`) | 29596 KiB |
  | Closure plan, ordinary single package | 0.143675 s | 1 (`greedy`) | 28168 KiB |
  | Closure plan, coordinated provider fallback | 0.151648 s | 2 (`bounded-backtracking`) | 28224 KiB |

  Timing includes subprocess/import overhead for closure scenarios; greedy
  and fallback costs are comparable on these fixtures and no ordinary-path
  regression was observed. The closure regression test
  `test_busqueda_no_descarta_cierre_ajeno_para_ocultar_colision` verifies
  that unrelated closure paths are never pruned to hide a file collision.

## 9. CI qualification runs

GitHub Actions runs on branch `fix/audit-repository-dependency-resolution`
(no release/Pages/snapshot/tag publication was triggered):

- Historical implementation commits:
  - `b7f2099`: `lint` push **52395132725** success; validation-only `catalog`
    push **52395133072** success; `flake-eval` push **52395132809** success
    x86_64/aarch64; `m22-pacman` dispatch **52395142199** **failure** due real
    TUR `Provides: mesa<22.3.3-2` (fixed in `4c4195d`).
  - `4c4195d`: `lint` push **52395452858** success; PR lint **52395463009**
    success; `m22-pacman` dispatch **52395465819** success both arches
    (x86_64: `termux-main=3068`, `termux-pacman-main=3063`,
    `termux-pacman-tur=436`, `termux-tur=690`, `union.apt_only=154`,
    `pacman_only=0`; aarch64: `termux-main=3073`,
    `termux-pacman-main=3068`, `termux-pacman-tur=436`,
    `termux-tur=697`, `union.apt_only=153`, `pacman_only=0`; artifacts
    `m22-pacman-x86_64-52395465819`, `m22-pacman-aarch64-52395465819`).
- Intermediate bounded-search production commit
  `6ca115dc77f931f6d1cfb763758d53600e114fa0`:
  - `flake-eval` dispatch **52674201697**: success (`x86_64`).
  - `m22-pacman` dispatch **52674197454**: success both arches, all 10 signed
    sources verified; x86_64 `main=3073`, `pacman-main=3068`,
    `pacman-tur=436`, `tur=694`, `union.apt_only=158`, `pacman_only=0`;
    aarch64 `main=3078`, `pacman-main=3073`, `pacman-tur=436`,
    `tur=701`, `union.apt_only=157`, `pacman_only=0`.
  - `lint` push **52674060721** / PR **52674064642**: **failure** in
    full-discovery `test_m13_profile.HookTests`
    (`test_hook_verifica_colision_y_revierte_sin_activar`) because the new
    closure search could drop an unrelated closure path to hide a file
    collision. Fixed in `38b3f5d` and covered by
    `test_busqueda_no_descarta_cierre_ajeno_para_ocultar_colision`.
- Final changed production SHA `07df00052dcee6eee08ebaf8320171c9dd8ac6d0`:
  - `catalog` push **52401588966**: success (validation-only impact path, no
    catalog build/release publication).
  - `flake-eval` push **52401588939**: success; `plan` + matrix `x86_64` and
    `aarch64` both success.
  - `lint` push **52401589016**: success (11m14s; Syntax check + Unit tests
    + ShellCheck). PR `pull_request` **52401595111**: success.
  - `m22-pacman` dispatch **52401628631**: success both arches, all 10
    fetched signed sources verified (`verified: true` in artifacts):
    - `x86_64`: `termux-main=3068`, `termux-pacman-main=3063`,
      `termux-pacman-tur=436`, `termux-tur=690`, `termux-glibc=414`,
      `termux-pacman-glibc=409`, `termux-x11=1209`,
      `termux-pacman-x11=1201`, `termux-root=99`, `termux-pacman-root=98`;
      `union.apt_only=154`, `pacman_only=0`.
    - `aarch64`: `termux-main=3073`, `termux-pacman-main=3068`,
      `termux-pacman-tur=436`, `termux-tur=697`, `termux-glibc=415`,
      `termux-pacman-glibc=410`, `termux-x11=1215`,
      `termux-pacman-x11=1207`, `termux-root=99`, `termux-pacman-root=98`;
      `union.apt_only=153`, `pacman_only=0`.
    - Evidence artifacts: `m22-pacman-x86_64-52401628631` and
      `m22-pacman-aarch64-52401628631` (`compare-*.json`,
      `import-missing-*.json`, `summary-*.json`).
- Final production SHA `38b3f5d04055fad80f10be89ca7d5bd234d85ae6`:
  - `flake-eval` dispatch **52676679903**: success (`plan` +
    `flake-eval (x86_64)`).
  - `m22-pacman` dispatch **52676676675**: success both arches, all 10 signed
    sources verified (`all_sources_verified: true`; `pacman_only=0`,
    `selective_import.selected_packages=0` because Pacman-only set is empty):
    - `x86_64`: `termux-main=3073`, `termux-pacman-main=3068`,
      `termux-pacman-tur=436`, `termux-tur=694`, `termux-glibc=414`,
      `termux-pacman-glibc=409`, `termux-x11=1205`,
      `termux-pacman-x11=1197`, `termux-root=98`, `termux-pacman-root=97`;
      `union.apt_only=158`, `pacman_only=0`.
    - `aarch64`: `termux-main=3078`, `termux-pacman-main=3073`,
      `termux-pacman-tur=436`, `termux-tur=701`, `termux-glibc=415`,
      `termux-pacman-glibc=410`, `termux-x11=1211`,
      `termux-pacman-x11=1203`, `termux-root=98`, `termux-pacman-root=97`;
      `union.apt_only=157`, `pacman_only=0`.
    - Evidence artifacts: `m22-pacman-x86_64-52676676675` and
      `m22-pacman-aarch64-52676676675` (`compare-*.json`,
      `import-missing-*.json`, `summary-*.json`).
  - `lint` push **52676612877**: success (8m34s; Syntax check + Unit tests
    + ShellCheck). PR `pull_request` **52676617493**: success.
  - Catalog validation: `scripts/termux-apt-to-nix.py`, checkpoint,
    `build-catalog.sh` and the catalog workflow path filters were unchanged
    since `07df000` (validation-only `catalog` push **52401588966** success);
    the full test discovery in `lint` on `38b3f5d` includes catalog/checkpoint/
    impact suites. No catalog build or release was triggered.
  - Bootstrap/catalog parity: no bootstrap or signed snapshot asset code
    changed; `flake-eval` on `38b3f5d` covers flake generation/evaluation
    against the published signed snapshot. No publication/Pages/cache/release
    action occurred.

## 10. Identity, canonical contract and D/F coordination

- Package identity fields (`repo/name/arch/package_arch/version/provenance/
  artifact_sha256/abi`) and signed snapshot IDs are unchanged in shape; the
  multirepo resolver report semantics revision advances from
  `m21-multirepo-2:<format>` to `m21-multirepo-3:<format>` to mark bounded
  coordinated search, `resolution_status` and per-report `search` stats.
  Output schema remains backward compatible (additive fields). The
  closure-planner fix in `38b3f5d` preserves this same provenance contract.
- Legacy converter `SEMANTICS_REV` remains `apt-semantics-3`: converter
  selection semantics were not changed by `6ca115d`/`38b3f5d` (the new work is in the
  multirepo resolver, selective import and closure planner), so
  `build-catalog --semantics-rev`, `repo-sync.converter_semantics_rev()` and
  `policy_fingerprint` inputs are unchanged and no catalog/checkpoint
  fingerprint migration is required. Public signed snapshots and public
  catalog/flake contracts were not rewritten.
- Workstream D (catalog/flake publication) and F (integration/release)
  coordination: no publication, snapshot promotion, cache/Pages updates or
  release edits were performed; D/F must consume the corrected resolver and
  snapshot semantics only after owner review/merge. No overlap with
  Workstream A/C ownership, auth, transactions or device evidence.
- NPS-013 integration assumption with Workstream D: runtime dependency
  cycles are valid prebuilt-package metadata and are reported separately as
  `runtime_cycles`; build dependency cycles are reported as `build_cycles`
  and remain impossible to reconstruct as Nix derivation `inputDrvs`.
  `scripts/gen-flake.py` was not modified by Workstream B and still rejects
  cyclic derivation dependencies.
- NPS-015 integration assumption with Workstream D: D's logical-reference
  tracking must keep mapping `inputDrvs` to the selected provider and
  preserve immutable store references when consuming the new resolver/import
  selections; Workstream B emits qualified provider identities
  (`repo/name`, capability alternatives, version/ABI metadata) and does not
  weaken or rewrite store-reference immutability in derivation construction.

## 11. Remaining qualification, PR and invariants

- Remaining: owner review/merge; publish/deploy qualification is intentionally
  out of scope and remains with D/F and public release owners. NPS-016 is
  source-corrected with deterministic bounded search for the modeled
  constraint universe; no unconditional completeness claim is made beyond
  supported semantics and resource budget, and explicit `--max-rounds`
  retains its historical iteration-budget contract. NPS-003 selective
  Pacman subset import now evaluates all eligible providers/alternatives
  within the same bounded-search guarantees. The physical device was not
  used for this workstream (not needed for repository/resolver behavior; no
  Android/SELinux claims made).
- PR: https://github.com/Leonisaurov/termux-nix/pull/8 (base `main`, head
  `fix/audit-repository-dependency-resolution`, state OPEN). Production
  implementation `38b3f5d04055fad80f10be89ca7d5bd234d85ae6` has CI
  qualification recorded in §9; the following evidence/docs commit is
  non-production and preserves the same production SHA.
- Public invariants: remote `main` remains at
  `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`; `v0.4.2-m22`, Releases, Pages,
  cache/snapshots and tags were not modified; no public release or snapshot
  was replaced; no branch was deleted or rewritten; no `termuxpkgs` pin
  mismatch was hidden. The earlier failed `m22-pacman` run on superseded
  commit `b7f2099` did not publish anything.
