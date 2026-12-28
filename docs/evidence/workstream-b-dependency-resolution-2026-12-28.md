# Workstream B — repository dependency resolution (2026-12-28)

## 1. Baseline, branch and SHAs

- Baseline: `origin/main` at `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`.
- Worktree: `/home/leonisauro/Develop/Termux/wt-workstream-b`.
- Branch: `fix/audit-repository-dependency-resolution`.
- Workstream: B of the consolidated audit remediation program (resolver,
  Pacman adapter, repository config/snapshot/CLI consistency).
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
remains visible and out of scope; see §11).

## 3. Branch reconciliation matrix (selective integration only)

| Source branch | Reviewed commits | Decision | Traceability |
|---|---|---|---|
| `fix/m21-provider-version-fallback` | `0d39909`, `5080f5a`, `a3d7977` | Integrated resolver/import semantics and regression fixtures; adapted to complete candidate handling, OR groups, final consistency and diagnostics. | `scripts/multirepo-catalog.py`, `scripts/pacman_db.py`, `tests/test_multirepo_catalog.py`; findings NPS-001/002/003/013/016, TNX-R01. |
| `fix/repo-pilot-partial-cross-source` | `f63fac9` | Integrated partial-planner fix for broken cross-source closures and its regression test, without importing unrelated docs/ledger files. | `scripts/repo-pilot.py`, `tests/test_repo_pilot.py`; finding NPS-003/NPS-004 closure isolation. |
| `fix/aarch64-flake-exposure-gap` | `a939b1a`, `096d33c`, `e56edaa`, `c8bab3a`, `af8ba1d` | Selectively integrated only the non-publishing comparison fixes (`package_count`, `_source_summary`) and test/workflow count usage. Did not import branch evidence snapshots or make flake/catalog exposure claims beyond evidence. | `scripts/pacman-compare.py`, `.github/workflows/m22-pacman.yml`, `tests/test_pacman_compare.py`. |
| `canary/bat-aarch64-qualified` | remote `origin/canary/bat-aarch64-qualified` | Reviewed as evidence/workflow-only; not imported. No resolver correctness or publication functionality taken from the canary branch. | No code imported; canary artifacts/publication untouched. |

No branch was merged wholesale; no remote branch was modified or deleted.

## 4. Disposition of the 17 findings

The finding IDs are not defined in repository audit files; dispositions map
the prompt requirements to implemented code and regression tests.

| ID | Disposition | Implementation | Regression evidence | State |
|---|---|---|---|---|
| NPS-001 | Corrected | Capability index keeps literal packages plus all `Provides` (versioned/unversioned); consistent provider indexing for Debian/Pacman; unversioned capability cannot satisfy a version constraint; legacy converter no longer inherits package version for `Provides`. | `ResolverSemanticsTests::test_provides_sin_version_no_satisface_restriccion`, fixture provider tests, `ConverterRegressionTests::test_provides_sin_version_no_satisface_restriccion`. | Implemented, locally tested |
| NPS-002 | Corrected | Failed OR/alternative candidates no longer poison a group; complete candidate options are collected per group; diagnostics emitted only when no alternative satisfies. | `test_grupo_or_con_alternativa_ausente_resuelve_la_sana`, `test_alternativa_fallida_no_contamina_grupo_y_virtual_con_restriccion`. | Implemented, locally tested |
| NPS-003 | Corrected | Greedy fixpoint over the loaded multirepo closure: a broken package/provider does not block a healthy provider; partial pilot rejects seeds with broken cross-source closure while retaining independent seeds. | `test_proveedor_broken_no_bloquea_proveedor_sano`, `test_plan_parcial_aisla_broken_transitivo_en_fuente_cruzada`. | Implemented, locally tested |
| NPS-004 | Corrected | Final consistency validation verifies every manifest edge exists and covers each declared dependency group (including self-`Provides`), plus final hard errors in selective Pacman import and closure planner. | Fixture build consistency, `test_falla_cerrado_sin_dependencia`, closure plan suite, selective import tests. | Implemented, locally tested |
| NPS-005 | Corrected | Missing vs satisfied virtual dependencies are distinguished: unconstrained system virtuals satisfy groups; constrained virtuals or absent capabilities are explicit broken/missing diagnostics. | `test_virtual_de_sistema_satisfecho_y_virtual_con_restriccion_roto`, `test_dependencia_ausente_con_diagnostico_explicito`, converter virtual/missing test. | Implemented, locally tested |
| NPS-009 | Corrected | Runtime/build dependency graphs are separated (`Build-Depends`, `build-depends-indep/arch`, Pacman `makedepends`); runtime cycles and build cycles are reported separately and build deps never enter runtime closure/cycles. | `test_dependencias_de_build_no_contaminan_ciclos_de_runtime`; closure runtime-cycle validation. | Implemented, locally tested |
| NPS-013 | Corrected | Resolver output carries explicit package/repo/version/capability/dependency/provider/constraint/diagnostic fields (`depends_qualified`, `broken_reasons`, `unresolved_groups`, `version_violations`, `missing_alternatives`, `cross_abi_denied`, `consistency_errors`, `build_depends`). | Resolver fixtures and `ResolverSemanticsTests`. | Implemented, locally tested |
| NPS-016 | Corrected | Selective Pacman import matches literals then same-repo providers against the declarable `Provides` version (no package-version fallback), validates empty/source groups and final closure consistency. | Existing pacman-import tests plus final consistency checks in `scripts/multirepo-catalog.py`. | Implemented, locally tested |
| TNX-001 | Corrected | Legacy converter selects literal/providers without version inheritance and enqueues providers that satisfy the declared constraint; conflict checks use declared provider versions only. | `test_provides_sin_version_no_satisface_restriccion`, `test_versioned_provides_resolution`. | Implemented, locally tested |
| TNX-002 | Corrected | Legacy OR alternatives try all candidates and only emit version violations if no candidate satisfies; version-constrained alternatives prefer satisfying providers. | `test_alternativa_fallida_no_contamina_grupo_y_virtual_con_restriccion`, `test_alternative_fallback_when_first_missing`. | Implemented, locally tested |
| TNX-003 | Corrected | Legacy unsourced dependencies are split into satisfied system virtuals (unconstrained unknown capability) and `missing_dependencies` (constrained virtual or catalogo ausente); owner marked broken. Not related to `TN-003`. | `test_alternativa_fallida_no_contamina_grupo_y_virtual_con_restriccion`, `test_version_satisfies_none_no_cumple_restriccion`. | Implemented, locally tested |
| TNX-004 | Corrected | Build metadata separated from runtime in catalog and closure entries; runtime closure checks reject unsatisfied runtime dependencies/conflicts/cycles without counting build dependencies. | `test_dependencias_de_build_no_contaminan_ciclos_de_runtime`, `tests/test_closure_plan.py`. | Implemented, locally tested |
| TNX-R01 | Corrected | Version/release/epoch comparison uses Debian/Pacman semantics; `version_satisfies(..., None, constraint)` fails closed; OR groups in Pacman metadata are preserved per line instead of flattened. | `VersionTests`, `PacmanAdapterRegressionTests`, converter version tests. | Implemented, locally tested |
| TNX-R02 | Corrected | Closure final consistency revalidates dependencies/conflicts and runtime cycles; Pacman signature verification accepts subkeys only when pinned primary fingerprint matches and still requires `VALIDSIG`/success under the existing trust policy (also applied to InRelease). | `test_verify_detached_signature_acepta_subclave_de_primaria`, `test_verify_inrelease_propaga_timeout_y_acepta_subclave`, `test_closure_plan.py`. | Implemented, locally tested |
| GEN-006 | Corrected | `base_url` is mandatory in config; invalid/missing types produce controlled `SourceError` (no raw `KeyError`); `priority` rejects bool; aliases/key_file/format validated. | `test_config_base_url_obligatoria_y_errores_controlados`. | Implemented, locally tested |
| GEN-007 | Corrected | Snapshot refresh is staged in a temporary generation and swapped only after index/signature verification and package counting; failures preserve prior index/sig/meta; `fetch-all` counts packages inside the atomic generation; inventory writes are atomic. | `test_fetch_source_atomico_preserva_snapshot_previo_al_fallar`, `test_load_db_...`, zstd test. | Implemented, locally tested |
| GEN-008 | Corrected | JSON and human `list` honor the same `--include-disabled` filtering; InRelease verification receives the configured timeout; batch inventory records failures and preserves previous verified metadata for failed sources; comparison counts are truthful. | `test_list_json_y_humano_filtran_igual_include_disabled`, `test_fetch_all_inventario_incluye_fallos_y_meta_previo`, `test_verify_inrelease_propaga_timeout_y_acepta_subclave`, `test_source_summary_reports_index_package_count`. | Implemented, locally tested |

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
  `zstd` binary explicitly; unit tests skip only when neither Python module
  nor binary is available in the local environment.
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

## 7. Root causes and commit traceability

- Provider/version semantics originally dropped alternatives when a literal
  existed, inherited package versions for unversioned `Provides`, flattened
  Pacman OR groups, and had no final consistency/complete provider fixpoint.
  Fixed in the Workstream B commit set, incorporating the reviewed commits
  `0d39909`, `5080f5a`, `a3d7977` and `f63fac9`; comparison reporting from
  `a939b1a`/`096d33c`.
- Subkey rejection was caused by comparing only `VALIDSIG` field 2 (signer
  fingerprint) with the pinned primary; InRelease had the same defect.
- Non-atomic refresh wrote index/signature/meta in place before counting;
  `base_url` was indexed before validation; `list --json` ignored
  `--include-disabled`; batch inventory discarded failed sources' prior
  metadata and `verify_inrelease` omitted timeout propagation.

## 8. Tests executed locally

Commands (no Docker/QEMU/emulator/device):

```
python3 -m py_compile scripts/*.py tests/*.py
python3 -m unittest tests.test_multirepo_catalog -v
python3 -m unittest tests.test_pacman_db -v
python3 -m unittest tests.test_repo_sources -v
python3 -m unittest tests.test_converter -v
python3 -m unittest tests.test_repo_pilot -v
python3 -m unittest tests.test_closure_plan -v
python3 -m unittest tests.test_pacman_compare -v
python3 -m unittest discover -s tests -q
git diff --check
```

Result summary: targeted modules passed (resolver 35 tests, Pacman 15,
repo-sources 19, converter 15, pilot 28, closure plan, pacman compare 4);
full discovery passed: **1324 tests, OK (skipped=1)** in 856.405 s. After the
final hardening edits (`_count_packages` explicit Pacman error, CI zstd
declaration, `.pkg.tar.zst` regression), the affected modules
(`tests.test_pacman_db`, `tests.test_repo_sources`) passed again (34 tests),
`py_compile` and `git diff --check` were clean. Local execution used no
Docker/QEMU/MicroVM/emulator or physical device.

## 9. CI qualification runs

GitHub Actions runs on branch `fix/audit-repository-dependency-resolution`
(no release/Pages/snapshot/tag publication was triggered):

- Baseline implementation commit `b7f2099`:
  - `lint` push **52395132725**: success (8m-class job; unit tests + ShellCheck).
  - `catalog` push **52395133072**: success, validation-only (`allow_catalog_build=false`,
    `catalog_action=check`; no catalog build/release job).
  - `flake-eval` push **52395132809**: success; matrix `x86_64` and `aarch64`
    both success.
  - `m22-pacman` workflow_dispatch **52395142199**: **failure**, both arches,
    caught real TUR metadata `Provides: mesa<22.3.3-2` being over-rejected by
    the new operator check (root cause fixed in `4c4195d`, regression test
    added).
- Corrected code commit `4c4195d` (`fix(pacman): accept alpm comparators in
  Provides metadata`):
  - `lint` push **52395452858**: success (9m26s), Unit tests + ShellCheck.
  - `lint` pull_request (PR #8) **52395463009**: success (8m12s).
  - `m22-pacman` workflow_dispatch **52395465819**: success for both
    architectures, all 10 fetched signed sources verified:
    - `x86_64`: 20s; sources verified counts include `termux-main=3068`,
      `termux-pacman-main=3063`, `termux-pacman-tur=436`,
      `termux-tur=690`, `termux-glibc=414`, `termux-pacman-glibc=409`,
      `termux-x11=1209`, `termux-pacman-x11=1201`, `termux-root=99`,
      `termux-pacman-root=98`; `union.apt_only=154`, `pacman_only=0`,
      selective import selected 0 (no new missing packages).
    - `aarch64`: 14s; `termux-main=3073`,
      `termux-pacman-main=3068`, `termux-pacman-tur=436`,
      `termux-tur=697`, `termux-glibc=415`, `termux-pacman-glibc=410`,
      `termux-x11=1215`, `termux-pacman-x11=1207`, `termux-root=99`,
      `termux-pacman-root=98`; `union.apt_only=153`, `pacman_only=0`,
      selective import selected 0.
  - Evidence artifacts uploaded by run `52395465819`:
    `m22-pacman-x86_64-52395465819` and `m22-pacman-aarch64-52395465819`
    (`compare-*.json`, `import-missing-*.json`, `summary-*.json`).
- The docs-only evidence update after `4c4195d` is validated by the normal
  `lint` push/pull_request workflow on the final PR head; no code path changes
  are introduced by that docs commit.

## 10. Identity, canonical contract and D/F coordination

- Package identity fields (`repo/name/arch/package_arch/version/provenance/
  artifact_sha256/abi`) and signed snapshot IDs are unchanged in shape; the
  multirepo resolver report semantics revision advances from
  `m21-multirepo-1:<format>` to `m21-multirepo-2:<format>` to mark the new
  resolution/consistency semantics.
- Legacy converter `SEMANTICS_REV` remains `apt-semantics-2`; existing signed
  catalog/flake contracts were not rewritten, and `termuxpkgs` pin mismatch is
  not hidden or altered.
- Workstream D (catalog/flake publication) and F (integration/release)
  coordination: no publication, snapshot promotion, cache/Pages updates or
  release edits were performed; D/F must consume the corrected resolver and
  snapshot semantics only after owner review/merge. No overlap with Workstream
  A/C ownership, auth, transactions or device evidence.

## 11. Remaining qualification, PR and invariants

- Remaining: review/merge approval by owner; publish/deploy qualification is
  intentionally out of scope and remains with D/F and public release owners.
  The physical device was not used for this workstream (not needed for
  repository/resolver behavior; no Android/SELinux claims made).
- PR: https://github.com/Leonisaurov/termux-nix/pull/8 (base `main`, head
  `fix/audit-repository-dependency-resolution`, state OPEN). Merge readiness:
  code commit `4c4195d` has green `lint` (push + PR), `m22-pacman`
  (x86_64/aarch64), `flake-eval` (x86_64/aarch64), and validation-only
  `catalog`; only the docs-only evidence commit following it remains to be
  covered by the automatic PR lint check. No blocking code failure remains.
- Public invariants: remote `main` remains at
  `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`; `v0.4.2-m22`, Releases, Pages,
  cache/snapshots and tags were not modified; no public release or snapshot
  was replaced; no branch was deleted or rewritten; no `termuxpkgs` pin
  mismatch was hidden. One earlier Workstream B `m22-pacman` run on superseded
  commit `b7f2099` failed due to real TUR `Provides` metadata and was fixed in
  `4c4195d`; it did not publish anything.
