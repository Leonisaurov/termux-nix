# Workstream A — cualificación del bootstrap usr-n (2026-12-28)

Rama: `fix/audit-bootstrap-integrity-recovery` (PR #5 abierto, sin merge ni
publicación). Base `296fedf993bc6a180eed4ad15759d2a0d5e8280b`.
Implementación: `79c4c0b`; corrección ShellCheck SC2209: `d416391`.
El artefacto candidato firmado corresponde a `d416391206b83eef759bac04d593a453250a3be8`.

## Matriz de disposición corregida (11 entradas)

| ID | Implementación (código) | Evidencia de cualificación | Estado |
|---|---|---|---|
| SEC-001 | Manifiesto firmado Ed25519 obligatorio por defecto (URL y local); `--development-policy`/`--dev-pubkey` solo desarrollo local; nunca URL; `install` exige la misma política para procedencia de desarrollo. | `tests/test_bootstrap_prefix.py::SignedManifestTests::test_explicit_development_policy_contract`; lint CI `52253039757`; paridad CI `52256039949`. | Implementado y calificado en unitarios/CI |
| SEC-002 | Firma verificada antes de consumir/copiar; copia temporal privada sin TOCTOU; hash revalidado tras extraer; procedencia persistida dentro del prefijo y sidecars, revalidada antes del swap; límites 1 MiB/JSON estricto. | `SignedManifestTests::test_valid_signed_artifact_and_tamper_rejected`, `test_invalid_and_incomplete_metadata_rejected`, `test_prepare_rejects_bad_sha256`; candidato firmado con clave de producción verificado; paridad CI. | Implementado y calificado en unitarios/CI; swap físico pendiente |
| SEC-003 | Frescura por `sha256`, `release_version` y `created_at`; bloqueo de downgrade y candidatos sin orden salvo `--allow-downgrade`; `development-unverified` explícito. | `test_freshness_classify_and_enforce_downgrade_policy`; `test_historical_manifest_compatibility`; lint CI `52253039757`. | Implementado y calificado en unitarios |
| SEC-004 | Validador JSON estricto (sin duplicados/NaN, ≤1 MiB), schema legacy 0/schema 1, claves permitidas, nombre `*.tar.gz` seguro, sha256, tamaño, arch, `created_at`, `release_version`, `own_packages`, `uncompressed_size`; históricos válidos. | `test_invalid_and_incomplete_metadata_rejected`, `test_generated_manifest_contract_accepted`, `test_production_signed_historical_manifests`; manifiesto candidato verificado con validador y firma de producción. | Implementado y calificado en unitarios; compatibilidad histórica firmada rc2/rc3 verificada |
| REL-001 | Transacción persistente fuera de ambos prefijos (`$(dirname $PREFIX)/.$(basename $PREFIX).bootstrap-tx`, modo 600), fases, journal y `rescue-swap`. | `SwapTests::test_swap_then_rollback`, `test_swap_with_forced_mv_fallback`, `test_journal_and_rescue_permissions`, `test_rollback_without_journal_fails`; lint CI. | Implementado y calificado en unitarios/CI |
| REL-002 | `prepare` sin `$DEST` parcial; compensación y `recover`/`rollback` idempotentes; restauración fallida conserva tx/journal para reintento; señales recuperables. | `test_install_verify_failure_restores_old_prefix`, `test_swap_failure_restores_old_prefix`, `test_signal_recovery_restores_original_in_all_states`, `test_rollback_failure_keeps_new_prefix_active`, `test_failed_restoration_retains_tx_then_recover_is_idempotent`, `test_recover_and_rollback_idempotent_after_success`, `test_rollback_recovers_interrupted_prepared_phase`, `test_prepare_cleans_stage_on_failed_extraction`; lint CI. | Implementado y calificado con fallos sintéticos en unitarios/CI |
| PERF-003 | Admisión de recursos: tamaño comprimido firmado, `uncompressed_size` o `gzip -t`/`gzip -l`, copia temporal contada si comparte FS, 5 % sobrecarga y reserva fija; recheck de hash y límites tras extraer. | `test_space_admission_uses_uncompressed_and_overhead`, `test_prepare_rejects_insufficient_space`, `test_corrupt_gzip_diagnosed_before_extraction`, `test_prepare_strips_setuid_and_rejects_fifo`; verificación de `uncompressed_size` del candidato (282603520 = `gzip -l`); lint CI. | Implementado y calificado en unitarios/CI |
| TN-003 | Estimación del tamaño descomprimido de gzip (no propiedad de ficheros): confía en `uncompressed_size` firmado; si falta valida `gzip -t` y usa ISIZE de `gzip -l`, detecta wrap/corrupción (`>= 4294967295` o menor que comprimido) y recalcula con `gzip -dc \| wc -c`; alimenta la admisión de espacio junto con PERF-003. | `test_space_admission_uses_uncompressed_and_overhead`, `test_corrupt_gzip_diagnosed_before_extraction`, `test_generated_manifest_contract_accepted`, `test_historical_manifest_compatibility`; candidato schema 1 con `uncompressed_size` validado. | Implementado y calificado en unitarios/CI |
| PERF-006 | `check_links` en una sola pasada `find` con patrones deduplicados y fallback portable. | `test_prepare_rejects_links_to_temp_prefix`, `test_prepare_accepts_links_to_final_prefix`, `test_prepare_strips_setuid_and_rejects_fifo`; lint CI. | Implementado y calificado en unitarios/CI |
| GEN-002 | Propiedad explícita de config/scripts/catálogo/perfil/`~/.nix-profile` con journal write-ahead, hashes y backups; escrituras atómicas tmp+mv; rollback conserva ediciones del usuario, ficheros ajenos y configuración no gestionada. | `tests/test_bootstrap_switch.py` (propiedad, backups, ediciones del usuario, ficheros ajenos, perfil regular y symlinks); lint CI. | Implementado y calificado en unitarios/CI |
| GEN-003 | `resolve_path_bounded` con máximo 40 saltos, fallo determinista en ciclos/cadenas largas; aplicado en bootstrap e `nix-bootstrap-init`. | `test_prepare_symlink_resolution_boundaries`, `test_resolve_rejects_cyclic_and_preserves_boundary`; lint CI. | Implementado y calificado en unitarios/CI |

Nota de reconciliación: el cuerpo anterior del PR mapeaba TN-003 a ownership.
El código (`scripts/termux-nix-bootstrap`, comentario `PERF-003/TN-003`) y
`BOOTSTRAP-DESIGN.md` lo agrupan con recursos como estimación del tamaño
descomprimido de gzip; ownership es GEN-002. Esta matriz corrige el mapeo.

## Descripción completa de la admisión de recursos (PERF-003/TN-003)

- **Preparación remota:** para URL se exige manifiesto de producción; se
  verifica firma y esquema antes de descargar el artefacto. La admisión usa el
  tamaño firmado del manifiesto con reserva fija de 8192 KB; la descarga usa
  `curl --max-filesize` igual al tamaño declarado. Tras descargar se comprueba
  tamaño, sha256, y coincidencia con el manifiesto.
- **Preparación local:** con manifiesto firmado se verifica primero
  firma/esquema, se exige que el tamaño local coincida con el firmado, se
  admite espacio con el tamaño firmado (reserva 8192 KB) y solo entonces se
  copia a un temporal privado; se exige fichero regular, se revalidan tamaño y
  sha256. Con `--development-policy` se admite espacio por el tamaño local
  antes de copiar.
- **Tamaño extraído (TN-003):** si el manifiesto firmado declara
  `uncompressed_size`, se usa ese valor entero. Si falta (manifiestos
  históricos o schema sin tamaño), se ejecuta `gzip -t` para rechazar gzip
  corrupto antes de extraer, se lee el ISIZE de `gzip -l` y, si es implausible
  (`>= 4294967295` o menor que el tamaño comprimido), se recalcula con
  `gzip -dc | wc -c`.
- **Admisión antes de extraer:** se calcula el espacio necesario como tamaño
  extraído más la copia temporal comprimida solo cuando `$TMPDIR` y el
  directorio de `$DEST` comparten dispositivo (`same_fs`); a todo ello se suma
  un 5 % de sobrecarga y una reserva fija por defecto de 16384 KB (8192 KB en
  descarga/copia local). Si no hay espacio, falla antes de crear `$DEST` o
  dejar temporales/staging (`test_space_admission_uses_uncompressed_and_overhead`,
  `test_prepare_rejects_insufficient_space`).
- **Durante/después de extraer:** se extrae en un staging privado bajo el
  sistema de archivos del destino; se revalida el sha256 del artefacto tras la
  extracción, se comprueban estructura obligatoria, enlaces al prefijo
  temporal en una sola pasada, ausencia de tipos especiales (fifo/socket/
  dispositivo), y se retiran bits setuid/setgid del árbol extraído. Los límites
  de trayectoria/symlink usan `resolve_path_bounded` (40 saltos). En el swap se
  admite además una reserva de 16 MB para journal y rescate.
- **Distinción:** estas medidas están implementadas y cubiertas por pruebas
  unitarias/CI más la verificación estática del candidato firmado. No está
  ejecutada todavía la instalación/swap real en Android físico (pendiente de
  autorización del propietario y disponibilidad exclusiva del dispositivo).

## Artefacto candidato firmado (AArch64)

- Workflow `candidate-bootstrap` run `52254340776` (success, 2026-12-28),
  commit `d416391206b83eef759bac04d593a453250a3be8`.
- Artefactos de Actions: `candidate-bootstrap-aarch64-52254340776`
  (id `18032059232`) y logs `candidate-bootstrap-aarch64-52254340776-logs`
  (id `18034245331`), 90 días de retención. Sin publicación en Releases,
  Pages, assets públicos ni cambios en `v0.4.2-m22`.
- `bootstrap-aarch64.tar.gz`: tamaño 72 279 145 B, sha256
  `8aaa2fc30d4bc17daa2ceb466b518fff0e7f5b03c2e940bc8db3c5fb218703b4`.
- `bootstrap-aarch64.tar.gz.json`: sha256
  `42e9253bee6d5db75c374d2c5c73b58f4f8c3e985a132b321f94eab68cadfe94`,
  firma `.json.sig` sha256
  `670ddd828ec0c1d5340785ae78c4b7edb086bd2b80effe2112a3828ce07ea439`.
- Manifiesto verificado con `keys/catalog-metadata.pub.pem` (Ed25519 OK),
  `SHA256SUMS` ok para todos los componentes, `gzip -t` OK, `gzip -l` ISIZE
  282603520 = `uncompressed_size` 282603520. Validador del instalador
  (`manifest_parse` con arch `aarch64` + `manifest_assert_artifact`) OK para
  `schema_version=1`, `artifact=bootstrap-aarch64.tar.gz`, `size=72279145`,
  `sha256=8aaa2fc3…`, `store_dir=/data/data/com.termux/files/usr/nix/store`,
  `substituter=https://leonisaurov.github.io/termux-nix/cache/aarch64`,
  `generation=/data/data/com.termux/files/usr/nix/store/47srsc5xaavwyxarc3fqd89mrkpp0jg3-profile`,
  `created_at=2026-12-28T08:14:17Z`,
  `release_version=v0.4.2-m22-23-gd416391`,
  `own_packages`: nix 2.36.0-3, libblake3 1.8.9-1, termux-nix
  `875.d416391206b8`.
- Listado tar verificado: contiene `bin/bash`, `bin/pkg`, `nix/bin/termux-nix`,
  `nix/var/nix/db/db.sqlite`, `nix/var/nix/profiles/default`,
  `nix/etc/nix.conf`, `nix/etc/catalog.tsv`.
- Firma de los metadatos candidatos `snapshot.json`, `catalog.tsv` y
  `termux-flake.tar.gz` verificada con la clave pública de producción.
- Cualificación física en Android AArch64: **pendiente**. No se ha ejecutado
  ninguna operación sobre el teléfono físico; requiere confirmación explícita
  de disponibilidad exclusiva del propietario antes de instalar/probar.

## Cualificación CI

- **Lint/unitarios** run `52253039757` (success, commit `d416391`):
  sintaxis bash, `py_compile`, `python3 -m unittest discover -s tests -v`
  (**1261 tests OK**) y ShellCheck de los scripts seleccionados. Después se
  añadieron 2 tests de regresión (históricos firmados y contrato de manifiesto
  generado); el commit de pruebas/docs se valida en el lint posterior.
- **Paridad bootstrap/catálogo** run `52256039949` (success, commit `d416391`,
  matriz aarch64 + x86_64):
  - `qualify (aarch64)`: **17 comprobaciones OK**, perfil bootstrap con
    106 semillas + 3 propios (109 elementos), 2928 paquetes coherentes
    flake↔catálogo, fish/bc/flex/libarchive/libsodium auditados, idempotencia
    de `nix profile add/remove` y wrapper Vim correcto; gates negativos
    fail-closed de catálogo manipulado y metadata manipulada con provenance.
  - `qualify (x86_64)`: **17 comprobaciones OK**, 109 elementos, 3064
    paquetes coherentes, mismos audits y gates negativos.
  - Ambos usan fixture firmada efímera (no producción), `scripts/build-bootstrap.sh`,
    `ci/qualify-profile.py --mode bootstrap --strict-catalog`; sin publicar.
- **Manifiestos históricos firmados:** rc2 y rc3 (aarch64 y x86_64) verifican
  Ed25519 con `keys/catalog-metadata.pub.pem` y parsean como schema legacy 0
  con sus sha256/tamaños exactos. Prueba nueva:
  `test_production_signed_historical_manifests`.
- **Suite de regresión existente cubierta en lint run `52253039757`:** incluye
  `tests.test_bootstrap_prefix`, `tests.test_bootstrap_switch`,
  `tests.test_profile_migration`, `tests.test_m13_profile` (perfil/bootstrap
  wiring, migración legacy, rollback), `tests.test_m21_m22_upgrade`,
  `tests.test_m22_env`, `tests.test_p0_fresh_gate` y resto de módulos
  (1261 tests en total), cubriendo
  instalación/upgrade/rollback/recovery, preservación de configuración y
  recursos del usuario, migración de perfil canónica y fallos sintéticos.

## Contrato de manifiesto para Workstream F

Documentado en `BOOTSTRAP-DESIGN.md` (“Contrato de manifiesto para Workstream
F”): ficheros/firma Ed25519 (`.json`/`.json.sig`, clave de producción), JSON
estricto ≤1 MiB, claves y valores permitidos, consistencia con `.sha256` y
artefacto, `schema_version` versionada, procedencia/frescura, y compatibilidad
legacy 0 con rc2/rc3. Cualquier cambio de claves/semántica debe subir el
esquema y actualizar el validador antes de publicar.

## Dependencias y límites

- **Workstream C:** no se tocaron coordinación de perfiles, journals de
  activación, entornos declarativos ni cambio de gestor; los cambios se
  limitan a bootstrap e init. Workstream C puede necesitar el mismo teléfono
  físico para su cualificación.
- **Límites:** no hay validación física AArch64 todavía; no se publicó nada;
  PR #5 sigue abierto sin merge; no se modificó `v0.4.2-m22` ni assets/cache/
  Pages. Los builds pesados se hicieron en GitHub Actions; no se ejecutaron
  emuladores locales ni QEMU/Docker local.
- **Recomendación:** mantener PR #5 abierto y no promover/publicar hasta
  completar la cualificación física AArch64 autorizada con el artefacto
  `8aaa2fc3…` (commit `d416391`) y revisar el commit documental/test.
