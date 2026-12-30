# Workstream F2 — gobernanza de release y promoción cualificada (2026-12-30)

Rama: `fix/audit-snapshot-candidate-integrity` (PR #11, sin fusionar).
Commit de implementación: `0d414b7d6bc70fcc1c4e81ca7cb72ccfb8adf68d` (sobre
F1 `7c35f1c24f182b33a4958515ca875bb2f91c88b5`).

No se fusionó PR #11 ni #10, no se modificó `main`
(`071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`), no se creó ni publicó ninguna
release/tag/asset/snapshot/binding/Pages/caché pública, no se exportaron
secretos de firma y no se tocó el dispositivo Android físico.
`v0.4.2-m22` (`5088563917c1ede8b7ed6cf00436c108faf3fb50`) y la distribución
pública permanecen intactas.

## Matriz de disposición de hallazgos

| Hallazgo | Disposición | Implementación principal | Regresiones |
|---|---|---|---|
| CI-001 binding tag/commit | RESUELTO | `release-policy.py source-binding` exige tag→commit 40 hex exacto; `promote-release.yml` lo ejecuta antes de cualquier publicación | `test_source_binding_tag_commit` |
| CI-002 publicación estable sin bypass/push | RESUELTO | `publish`/`candidate`/`repair-package`/`s2-package`/`build`/`pages`/`promote-release` con `publish` default `false` y condición `workflow_dispatch && publish==true`; `pages.yml` sin trigger `push`; `release-policy.py publication-decision` deniega push/PR/schedule | `test_push_y_pr_no_publican_y_defaults_false`, `test_candidate_publish_guard_y_source_commit`, `test_repair_package_publish_default_false`, `test_publicacion_push_pr_y_dispatch_sin_permiso` |
| CI-003 elegibilidad de promoción | RESUELTO | `release-policy.py evaluate` valida firma de producción de `candidate-info` y evidencia, liga commit fuente, arch, snapshot, catalogId, termuxpkgs, componentes y digests, y exige evidencia de todos los casos obligatorios | `test_candidato_correcto_cualificado_es_elegible_no_autorizado`, `test_evidencia_de_otro_candidato_commit_o_generacion`, `test_digest_mismatch_en_artefactos`, `test_caso_obligatorio_ausente_o_fallido`, `test_entorno_no_aceptado_no_acredita`, `test_cli_inventory_y_evaluate` |
| CI-004 publicación draft-first | RESUELTO | `promote-release.yml` crea draft, sube solo assets ausentes, verifica draft completo con `draft-state` y solo entonces finaliza; `draft_release_state` clasifica draft interrumpido/reanudable/listo | `test_draft_first_interrumpido_y_reanudacion` |
| CI-005 firmas de producción obligatorias | RESUELTO con política local aislada | `evaluate` exige firmas salvo `--allow-local-dev` (marcado `localDevPolicy=true` y rechazado por promoción); `publish-s2.sh`/`publish-cache.sh` fallan sin claves de producción fuera de `LOCAL_ONLY=1`/`ALLOW_UNSIGNED_DEV=1`; workflows exigen ambos secretos | `test_firmas_produccion_obligatorias_y_dev_local_aislado` |
| CI-006 inmutabilidad fail-closed | RESUELTO | `gh-release-state.py` solo confirma ausencia con HTTP 404+`Not Found`; auth/red/ambiguo → rc≠0. `ensure_release` de `publish-cache.sh`/`publish-s2.sh`, `build.yml`, `repair-package.yml` y `promote-release.yml` usan lookup fail-closed; NAR S2 sin `--clobber`; `immutability` compara tag/commit/assets (sha256+tamaño) y rechaza extras o cambios | `test_lookup_ambiguo_error_y_ausente_confirmado`, `test_gh_release_state_cli_fail_closed`, `test_release_existente_inmutable` |
| CI-007 sin default de release obsoleto | RESUELTO | `m22-declarative.yml`, `m22-s2-p1.yml`, `p0-fresh-gate.yml`: `release_tag`/`base_release_tag` requeridos sin default; preflight rechaza vacío u obsoleto; jobs dependen del preflight | `test_ci007_sin_default_obsoleto` |
| CI-008 hueco 16 KiB y clasificación de entorno | RESUELTO (evidencia real sigue siendo límite) | `release-policy.py` clasifica entornos (`android-emulator-4k/16k`, `android-physical-4k/16k`, `ubuntu-host`, `static-elf`) y solo `*_16k` con `pageSizeBytes=16384` y `actualExecution=true` acredita 16 KiB; `android-emulator.yml` parsea `pagesize.log` real y emite `environment-evidence.json` | `test_hueco_16k_falta_evidencia_real`, `test_entorno_no_aceptado_no_acredita`, `test_ci008_evidencia_entorno_real` |
| CI-009 regresiones de comportamiento | RESUELTO | `tests/test_release_policy.py` usa fixture candidato firmado real y ejecuta las funciones/CLI de política (no solo grep de texto) | 24 pruebas nuevas en `tests/test_release_policy.py` |
| CI-010 gate funcional Neovim finito | RESUELTO | `ci/android-neovim-functional-gate.sh`: versión, recursos runtime, dependencias nativas ELF, Lua/LPeg, edición/guardado real y ejecución de comando; integrado en `ci/android-fresh-p0.sh` y copiado en `p0-fresh-gate.yml` | `NeovimGateTests.test_gate_funcional_pasa_y_falla_cerrado` |
| CI-011 inventario obligatorio versionado | RESUELTO | `release-policy.py inventory` (`policyVersion=1`) con casos obligatorios por arch y capacidad 16 KiB opcional; `evaluate` rechaza evidencia de política antigua y casos ausentes/fallidos/no disponibles | `test_caso_obligatorio_ausente_o_fallido`, `test_cli_inventory_y_evaluate` |
| CI-012 manifiestos firmados con commit completo | RESUELTO con compatibilidad histórica | `candidate-provenance.py` acepta solo commit 40 hex; `candidate-manifest.py` emite schema 2 con `source_commit` 40 hex y `release_tag==tag`, y `verify` acepta schema 1 histórico o schema 2 estricto | `test_schema2_liga_commit_completo_y_schema1_historico_valida`, `test_candidate_info_con_commit_corto_rechazado_ci012` |

## Modelo de estado unificado

`release-policy.py` define y valida transiciones de:

`constructed_private → integrity_verified → qualification_incomplete|failed|passed → promotion_eligible → authorized_for_publication → complete_stable_release`.

La elegibilidad (`promotionEligible`) no autoriza publicación; la autorización
explícita es un objeto firmado `termux-nix-publication-authorization` ligado al
commit fuente y se exige separada de la evidencia. `decide_publication` exige
`publish=true` y evento `workflow_dispatch`/`workflow_call`; `Pages` exige
además publicación completada y estado elegible/autorizado.

## Contrato S2 v2 (sin publicar)

`release-policy.py s2-v2-promotion` verifica: versión/digest del adaptador v2,
bindings privados firmados, commit fuente, integridad de paquetes, receta
pública v1 intacta (`s2/packages.json` sha256 `5e6e97b4…`, `s2-adapt.py` sha256
`c3345721…`), reproducibilidad (`builds=2`, `independent=true`) y cualificación
de ejecución nativa Android. Sin evidencia nativa real devuelve
`promotionReady=false`, `state=constructed_private`,
`publicationPerformed=false`, `publicBindingsModified=false` y rc=2; una claim
16 KiB sin entorno 16 KiB real queda bloqueada explícitamente.
`s2-candidate-v2.yml` añade una verificación dry-run del contrato antes de subir
solo artefactos privados.

## Salvaguardas de publicación

- Defaults `publish=false` en `candidate.yml`, `repair-package.yml`,
  `publish.yml`, `s2-package.yml`, `build.yml` y `promote-release.yml`.
- `push`, `pull_request`, `pull_request_target` y `schedule` nunca publican;
  `release-policy.py publication-decision` lo impone en cada ruta.
- Una cualificación fallida/incompleta no llega a publicación: `evaluate`
  devuelve estado no elegible y `promote-release.yml` exige
  `promotionEligible===true` y `localDevPolicy===false`.
- `pages.yml` ya no tiene trigger `push`; exige `publish=true` y
  `publication_completed=true`; `publish.yml` comprueba la misma política
  antes de desplegar y su job `pages` depende de `publish` completado.
- Sin secretos a PR no confiables: `pull_request` solo ejecuta validación sin
  claves; las rutas de firma están en `workflow_dispatch`/`workflow_call`
  autorizados.
- Pruebas/CLI usan fixtures privados y mocks; no se publicó nada.

## Validación local

- `python3 -m unittest tests.test_release_policy tests.test_repair_package tests.test_candidate_manifest tests.test_candidate_provenance tests.test_s2_candidate_v2 tests.test_s2_packages tests.test_qualification_pin` → **83 OK**.
- Suite completa previa a los últimos ajustes de política Pages: 1428 pruebas, único fallo esperado en `test_repair_package` por el cambio intencional de default `publish` (corregido); el lint de CI ejecuta la suite completa y queda verde.
- `py_compile`, YAML de todos los workflows, `bash -n` de scripts modificados y `git diff --check`: OK.
- Compatibilidad F1 verificada sin reconstruir candidatos: `candidate-provenance.py verify` acepta los `candidate-info.json` firmados de F1 (`x86_64` y `aarch64`, commit `bfde358f…`, firmas Ed25519 con `keys/catalog-metadata.pub.pem`). `s2-v2-promotion` sobre bindings F1 aarch64 (`52735366063`) con evidencia nativa `unavailable` devuelve rc=2, `state=constructed_private`, `promotionReady=false`, `publicationPerformed=false`, `publicBindingsModified=false`. Los candidatos privados F1 se reutilizan sin rebuild.

## CI no publicante (GitHub Actions)

- `lint` push `52824062991` sobre `0d414b7`: **success** (shell: py_compile, `bash -n`, suite completa, ShellCheck).
- `catalog` push `52824063011`: success (sin publicación).
- `publish` dispatch `52825255240` con `publish=false`: validate success; jobs `publish`, `pages`, `verify` **skipped** (salvaguarda verificada).
- `pages` dispatch `52825250015` con `publish=false`: job `deploy` **skipped**.
- `promote-release` dispatch `52825260738` con `publish=false`: job `promote` **skipped**.

## Evidencia F1 reutilizada

- Candidatos privados: x86_64 `52735352023`, aarch64 `52735356865`.
- Repair package: `52735361266` (`publish=false`).
- S2 v2 privado: aarch64 `52735366063`, x86_64 `52735370187`.
- Lint F1: `52735276569` y `52736261` (histórico).
- Bindings públicos S2 v1 intactos; no se tocaron releases/tags/snapshots/Pages.

## Limitaciones y confirmaciones

- NPS-006 permanece **STAGED**; no se declara readiness de release estable.
- Hueco Android 16 KiB **abierto**: no hay evidencia real 16 KiB; el gate queda
  `blocked` si se declara y nunca se acredita con inspección, host Ubuntu o
  emulación 4 KiB. Sigue requiriendo confirmación física en dispositivo real.
- No se ejecutó validación física Android en F2; la cualificación física previa
  y los límites de B13/B14/B2/Pacman `wireshark-qt` no cambian.
- `promote-release.yml` requiere rutas versionadas firmadas de `candidate-info`
  y evidencia de cualificación por arquitectura; la promoción multiarch deberá
  aportar la evidencia correspondiente antes de autorizar publicación.
- Sin cambios en `s2/packages.json` ni `scripts/s2-adapt.py`; sin publicar S2 v2.
