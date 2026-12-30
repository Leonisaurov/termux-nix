# Workstream F3 — cualificación privada finita de candidatos B+D+F (2026-12-30, sesión 65)

## 1. Resumen, SHAs de producción y evidencia

- **Base de producción final (rama F, PR #11)**: `9871402939248a3d145312fab856a7e96c24b154`
  (`fix(workstream-f3): export private S2 v2 NARs for physical qualification`),
  sobre `347eab7a520025b6e959bbeec7e5acd42722840d` (evidencia F2) y
  `0d414b7d6bc70fcc1c4e81ca7cb72ccfb8adf68d` (producción F2).
- **Referencias preservadas**: `main` `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e`;
  integración B+D `integration/audit-dependency-native-runtime` PR #10 HEAD
  `279bf4f372318da69ec107eb90cd21b3c0a0f0c5`; tag público `v0.4.2-m22`
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`; PR #11 abierto contra
  integración, sin fusionar. Publicación deshabilitada.
- **Cambio F3**: únicamente `.github/workflows/s2-candidate-v2.yml` añade la
  exportación privada de NARs y su índice `packages-<arch>.json` como
  artefacto de Actions (sin publicar ni tocar caché/bindings públicos), y
  `tests/test_s2_candidate_v2.py` exige ese transporte y prohíbe
  `publish-s2.sh`. No cambia la generación ni la verificación de paquetes.
- **SHAs de evidencia**: `docs/evidence/workstream-f2-2026-12-30.md`
  (F2, commit `347eab7a…`); este documento se registra en el commit
  documental siguiente sobre `9871402939248a3d145312fab856a7e96c24b154`.

## 2. Aplicabilidad de artefactos F1 vs F2

El delta F2 `0d414b7` frente a la evidencia F1 `7c35f1c` toca la ruta del
manifiesto firmado schema 2 (`scripts/candidate-manifest.py`,
`scripts/candidate-provenance.py`, `candidate.yml`) y salvaguardas de
publicación/política. Permanecen sin cambios entre F1 y F2:
`scripts/build-bootstrap.sh`, `ci/build-candidate-fixture.py`,
`scripts/gen-flake.py`, `ci/prepare-frozen-catalog.py`, `scripts/s2-adapt-v2.py`,
`scripts/s2-package.py`, `scripts/s2-verify.py`,
`scripts/s2-candidate-v2-bindings.py`, `candidate-bootstrap.yml` y
`repair-package.yml` en su generación de artefactos.

Por tanto:

- **Candidatos bootstrap F1 aplicables** sin reconstrucción: aarch64 run
  `52735356865`, x86_64 run `52735352023`, ambos sobre
  `bfde358f094189c2f483f0ae4725635898b75c66`. Verificados de nuevo localmente:
  `SHA256SUMS` completo OK; firmas Ed25519 de `candidate-info.json`,
  `snapshot.json`, `termux-flake.tar.gz` y `catalog.tsv` OK con
  `keys/catalog-metadata.pub.pem`; `candidate-provenance.py verify` OK en
  ambas arquitecturas; snapshot aarch64 `d24fd2311dfa69a7d28fd8567e33013fc9c7a684459720ca47ab3f32f3582cab`,
  catalogId `4b359b503bb293d315539b03cc1b455e6fc7625d0a779bbad3947a2949c0b291`;
  snapshot x86_64 `136746d7d81b81c107a928385600910c78054c0f147506bc11e9941a235f6792`,
  catalogId `eea92db010607762698a403dfad4c954f42144b1db9a6233153ad4809bb313da`;
  `termuxpkgs` `3ccb64be80f22eca78f1c605a92526b568bd83656f5105acdd440b9dff914650`
  en ambos.
- **Repair F1 aplicable**: run `52735361266` (`arch=both`, `publish=false`,
  inventario 2928/3064, `skipped=0`).
- **S2 v2**: el comportamiento de construcción no cambió; la única novedad es
  el transporte privado de NARs. El run nuevo aarch64 `52832005764` reproduce
  exactamente las identidades firmadas F1 (12/12 `outPath`, `narHash`,
  `drvPath`, `transformHash` y `adapterSha256` coinciden con el run F1
  `52735366063`).
- **Ruta schema 2 sí requería candidato nuevo**: generado y verificado en dos
  runs privados (`52830544884` sobre `347eab7` y `52832010589` sobre
  `9871402`), sin publicar.

## 3. Identidades firmadas exactas

### Candidato schema 2 privado (ruta cambiada por F2)

- Run `52832010589`, workflow `candidate.yml` dispatch:
  `tag=v0.4.3-m22-f3-final-20261230`, `stable_release=v0.4.2-m22`,
  `publish=false`, ref `fix/audit-snapshot-candidate-integrity`,
  `source_commit=9871402939248a3d145312fab856a7e96c24b154`,
  `release_tag=tag`, `stable_release=v0.4.2-m22`, 10 fuentes, schema 2.
- Hashes: manifiesto `9521ba87b4cf67e5caecebcbf75e0c3ca9f8dd85cca4aad920373667f04638d4`;
  firma `41766766e06087459ab85d73171cab78d5c278c2c0f13f7bfb53651c161d76cd`;
  pin `f95233d9185ac10e90718bd44f6eb02db79a4dfd5dd43ace3078c75e37609bcc`;
  firma pin `83fbb034602035d20d8df091d23f5f07984e708f3d4098fa6134a760085e9363`.
- Verificación local: `candidate-manifest.py verify --pin --sig --repo`
  OK; firma Ed25519 del manifiesto y pin OK; paso de publicación omitido.
- Primera validación equivalente: run `52830544884`, tag
  `v0.4.3-m22-f3-schema2-20261230`, `source_commit=347eab7a…`, manifiesto
  `774f5ad347a9a12be79070c391fe9278862c137994931250d608714ceccdaf9c`,
  pin `ddd70e430bff1e967afaf4a116c64299ef242a47f7ae464b409efeffc1dbf605`,
  también verificado.

### S2 v2 privado aarch64 con transporte de NARs

- Run `52832005764`, `candidate-bootstrap.yml` `mode=s2-candidate-v2`,
  `arch=aarch64`, success; `adapterVersion=2`,
  `candidateAdapterSha256=13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8`,
  12 paquetes (`s2-brotli`, `s2-dos2unix`, `s2-libandroid-support`,
  `s2-libbz2`, `s2-libexpat`, `s2-libffi`, `s2-liblzma`, `s2-pigz`,
  `s2-ripgrep`, `s2-sl`, `s2-zip`, `s2-zlib`), `privateOnly=true`,
  `published=false`, `notStable=true`, `stableRelease=false`,
  `publicBindingsModified=false`, reproducibilidad `builds=2`,
  `independent=true`, `ok=true`, store/estado frescos y sustituto S2
  desactivado.
- Bindings firmados: sha256 `66e0dda7259ca9abf48e3f9d32899eaaa3cff4ce46f1e4185f8769ca1e780d90`,
  firma `6f93269533a5d1f969a529d89520bda0d4053c492b5ebb9ef11ca1a233428896`,
  Ed25519 verificada OK; commit `9871402939248a3d145312fab856a7e96c24b154`.
- Transporte privado: `s2-candidate-v2-nars-aarch64.export` sha256
  `879dfbdfa50990406e89658bc0272c1e2fbea1acef17a711b052875d31aa4268`
  (`SHA256SUMS` OK), índice `packages-aarch64.json` sha256
  `6202dd82e7801dcb6c369a73ee4dae8c530f21b4159641c4f4cc26eaf87c17c3`;
  12/12 `outPath` y `drvPath` coinciden exactamente con bindings firmados.
  El export es un cierre `nix-store --export` de los outputs y todos sus
  requisitos para staging físico; no se subió a caché pública.
- Contrato de promoción privado (`s2-promotion-contract-verified-aarch64.json`,
  sha256 `81db47979a279ddd3e1d6b0cd2d695e61246af0f95a86fc12a4ffe2b61ee369f`):
  `nativeExecutionQualified=false`, `promotionReady=false`,
  `publicationPerformed=false`, `state=constructed_private`, razón
  `native-execution-qualification-missing`; `release-policy.py
  s2-v2-promotion` rc=2. Bindings públicos v1 y `s2/packages.json`
  intactos.

## 4. Generación y verificación schema 2

- `candidate.yml` emite `schema: 2` con `source_commit` de 40 hex obligatorio,
  `release_tag == tag`, `stable_release`, 10 fuentes y digests; `verify`
  acepta schema 1 histórico y schema 2 estricto. Ambos runs privados
  pasaron verificación de firma, pin, commit y repo; el artefacto contiene
  solo manifiesto/pin/firmas y no se creó release ni tag público.
- No se usó aceptación histórica F1 como prueba de construcción schema 2: se
  generó y verificó un candidato nuevo sobre la ruta cambiada.

## 5. Resultados físicos (candidato bootstrap coherente y S2 v2)

**NO EJECUTADO — bloqueado por ausencia de dispositivo.** Durante toda la
sesión `adb devices -l` no listó dispositivos, `lsusb` no mostró Samsung
(`04e8`) y `tx status` respondió `no hay dispositivo adb online`. El teléfono
SM-G781U `RFCNB036HWV` es compartido y se desconecta a propósito; no se
ejecutó ninguna orden en dispositivo, no se modificó Termux ni su prefijo,
no se tocó SELinux/root/particiones y no se hizo `pm clear`.

Quedan por ejecutar, con artefactos ya disponibles y staging reversible:

1. Bundle aarch64 F1 (`bootstrap-aarch64.tar.gz` sha256
   `a08d00ee1d792459981f4ef091566ff9ba0fda0c3d6e127403b48c3d78cfc6f5`,
   manifest/sidecar y `candidate-info` firmados) con su flake/catálogo
   coherentes; se comprobó estáticamente en `catalog.json` del bundle que
   `libandroid-spawn.meta.runtimeDeps=["libc++"]`, `vim`/`neovim` conservan
   `deps`/`meta.repair` y el inventario incluye los 2928 paquetes del flake.
2. Flujo físico agrupado y reanudable (log en `$HOME/f3-qual/`): verificar
   firmas/procedencia en dispositivo, `prepare` en `$PREFIX-n` y
   `install --swap --yes` preservando el prefijo B+D anterior como respaldo,
   comprobar `runtimeDeps`/`declaredDeps`, `libandroid-spawn`/libc++,
   Vim/Neovim, symlinks de perfil y aislamiento de wrappers; rollback al
   entorno B+D.
3. Matriz nativa finita S2 v2 aarch64: importar el export privado en el store
   del candidato, verificar `outPath`/`narHash`, ejecutar los 12 binarios vía
   symlinks de perfil/wrappers, comprobar RUNPATH Android, resolución de
   librerías nativas y preservación de intérprete; sin tocar bindings
   públicos.
4. Matriz x86_64/emulador Android 4 KiB y gate funcional Neovim en Android
   real/emulador: no ejecutados (ver §7).

## 6. Evaluación de política de release sobre candidatos reales

Se evaluó `scripts/release-policy.py evaluate` con los `candidate-info.json`
firmados reales F1 aarch64 y x86_64, commit esperado `bfde358f…`, y evidencia
construida solo con casos realmente observados en host (`release-provenance`,
`artifact-integrity`, `artifact-signature` = `passed` en `ubuntu-host`; los
cuatro casos Android obligatorios por arquitectura marcados `unavailable`).
Se usó `--allow-local-dev` porque no hay firma de evidencia con la clave de
producción ni workflow de firma de evidencia de cualificación; por ello
`signaturesVerified=false` y `localDevPolicy=true` (no se presenta como
evidencia de producción firmada).

- aarch64 y x86_64: rc=2, `state=qualification_incomplete`,
  `promotionEligible=false`, `stableReleaseReady=false`; razones
  `mandatory-case-unavailable:bootstrap-fresh-install/<arch>`,
  `bootstrap-migration`, `neovim-functional`, `s2-v1-compat`. No se
  fabricaron pases para entornos no ejecutados.
- `publication-decision`: push → denegado; dispatch `publish=false` →
  denegado; dispatch `publish=true` con `qualification_incomplete` →
  denegado; solo dispatch explícito `publish=true` en
  `authorized_for_publication` se permite. `s2-v2-promotion` real rc=2 por
  falta de cualificación nativa; `source-binding` de `v0.4.2-m22` verifica
  contra `5088563917c1ede8b7ed6cf00436c108faf3fb50` y rechaza otro commit.

## 7. Casos de cualificación no disponibles

- **SM-G781U / Android físico 4 KiB**: sesión física bloqueada por
  desconexión ADB; no ejecutados bootstrap coherente ni S2 v2 nativa aarch64.
- **Android emulador 4 KiB (x86_64/aarch64) y gate Neovim Android**: no
  ejecutados en esta sesión; no se reclama pase.
- **Android 16 KiB**: sin infraestructura ni dispositivo 16 KiB; gate
  `android-16k` BLOCKED, no acreditable; SM-G781U es 4 KiB y no se declara
  16 KiB.
- **Firma de producción de evidencia de cualificación**: no existe aún
  workflow/operación autorizada que firme evidencia de cualificación con la
  clave de producción; la evaluación real quedó en política local aislada y
  el estado sigue no elegible.
- **x86_64 S2 v2 físico/nativo**: el transporte de NARs se añadió para el
  run aarch64 (requisito físico); no se reclama ejecución x86_64.

## 8. Matriz de disposición actualizada B+D+F

| Elemento | Estado | Evidencia / límite |
| --- | --- | --- |
| B+D integración | Implementado; CI/evidencia previa preservada | branch `279bf4f3…`; sin cambios en esta sesión |
| F1 candidatos bootstrap x86_64/aarch64 | Construido/verificado; aplicable | runs `52735352023`/`52735356865`; firmas/procedencia OK |
| F1 repair-package | Construido/verificado; aplicable | run `52735361266`, `skipped=0`, `vim` reproducible |
| S2 v2 privado aarch64 | Construido, firmado, reproducible, NARs privados exportados; cualificación nativa pendiente | run `52832005764`, 12/12 identidades; `nativeExecutionQualified=false` |
| S2 v2 privado x86_64 | Construido/firmado F1; aplicable | run `52735370187`; sin ejecución física |
| Candidato schema 2 | Construido/verificado privado; no elegible | runs `52832010589`/`52830544884`; publicación omitida |
| Política de release | Implementada y probada localmente; evaluación real incompleta | `qualification_incomplete`, rc=2; sin firma de evidencia de producción |
| NPS-006 | STAGED (sin cambio) | no promocionado |
| B22 16 KiB | Pendiente/BLOCKED | sin entorno/hardware 16 KiB |
| Promoción estable | No autorizada / no elegible | requiere evidencia firmada completa y autorización explícita |
| Publicación/PRs | Deshabilitada; PR #10 y #11 abiertos sin fusionar | `main`, tags, releases, Pages, caché y bindings intactos |

## 9. Estado del dispositivo y rutas de recuperación

- Último estado: sin dispositivo ADB (`adb devices` vacío, `tx status` sin
  dispositivo online). El teléfono puede reconectarse después; la sesión
  física debe ejecutarse con `setsid`, log persistente y pasos reanudables.
- No se alteró el entorno B+D instalado; cualquier sesión futura debe usar
  staging en `$PREFIX-n` y `install --swap --yes` preservando el prefijo
  anterior, con rollback (`termux-nix-bootstrap rollback`/rescue) y sin
  borrar datos de usuario ni `pm clear`.
- Artefactos listos en host: bundle aarch64 F1 y export S2 v2 en
  `/tmp/opencode/f3/artifacts/` (descargables de nuevo desde run
  `52735356865` y `52832005764`); evidencia de política en
  `/tmp/opencode/f3/real-evidence/`.

## 10. Readiness PR #10 / PR #11

- PR #10 (B+D) y PR #11 (F) siguen abiertos con sus cabezas esperadas; F3
  empujó `9871402939248a3d145312fab856a7e96c24b154` a
  `fix/audit-snapshot-candidate-integrity` y no fusionó nada.
- PR #11 no está listo para promoción/publicación estable: faltan ejecución
  física/Android 4 KiB y evidencia firmada completa; x86_64/16 KiB y casos
  no ejercitados permanecen explícitamente sin acreditar. No se mergeó a
  `main`, no se publicó ni promovió ningún release y no se tocó
  `v0.4.2-m22`.
