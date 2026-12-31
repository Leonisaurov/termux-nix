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

**EJECUTADO en SM-G781U `ANON-DEVICE-01`** (Android 13, aarch64, PAGE_SIZE 4096
en Python, SELinux enforcing, uid 10780; sin root, sin tocar SELinux, sin
`pm clear` y sin borrar datos de usuario). El teléfono fue liberado por el
owner para la sesión; los logs crudos quedan en
`docs/evidence/workstream-f3-2026-12-30-physical/`.

1. **Verificación en dispositivo**: bundle aarch64 F1 copiado a
   `$HOME/f3-qual/bundle`; `sha256sum -c SHA256SUMS` OK; firmas Ed25519 con
   `openssl pkeyutl -verify` y `catalog-metadata.pub.pem` OK para
   `candidate-info.json`, `snapshot.json`, `termux-flake.tar.gz` y
   `catalog.tsv`; manifest `bootstrap-aarch64.tar.gz.json` sha256
   `7ccbe11ad2dcf94f36d197a78d2a006417ef48bc66454fea633eac23c6fc1f08`.
   Export S2 v2: `SHA256SUMS` OK; bindings sha256
   `66e0dda7259ca9abf48e3f9d32899eaaa3cff4ce46f1e4185f8769ca1e780d90`;
   índice `packages-aarch64.json` sha256
   `6202dd82e7801dcb6c369a73ee4dae8c530f21b4159641c4f4cc26eaf87c17c3`.
2. **Bootstrap coherente**: `termux-nix-bootstrap prepare --artifact
   bootstrap-aarch64.tar.gz --manifest bootstrap-aarch64.tar.gz.json
   --sha256 a08d00ee1d792459981f4ef091566ff9ba0fda0c3d6e127403b48c3d78cfc6f5
   --dest /data/data/com.termux/files/usr-f3` rc=0 (firma de producción
   verificada, manifiesto válido, sha adicional verificado, frescura
   `upgrade`). `install --dest ... --swap --yes` rc=0: `$PREFIX` pasa al
   candidato y el prefijo B+D anterior queda intacto en `usr-f3`. Procedencia
   activa: `artifact_sha256=a08d00ee…`, `manifest_schema=1`,
   `release_version=v0.4.2-m22-66-gbfde358`, generación
   `adm8cg5jr8pb49p7grwg0kq905mdf6j4-profile`; Nix 2.36.0 y perfil
   `$HOME/.nix-profile -> $PREFIX/nix/var/nix/profiles/default` operativos;
   243 entradas en el store.
   El `catalog.json` embebido en `$PREFIX/nix/etc/termux-flake` coincide
   (sha256 `83d23376b3216d5215698c7dea76f4222a827958871604370ceffca2b815cbf3`)
   con el extraído del bundle firmado: 2928 paquetes,
   `libandroid-spawn.meta.runtimeDeps=["libc++"]`, `vim`/`neovim` conservan
   `deps` y `meta.repair`, y `libc++` está realizado en el store
   (`3xc4qnjl…-termux-libc++-30-aarch64`). Los outPaths de
   `libandroid-spawn`, `vim` repair y `neovim` repair del catálogo no están
   realizados en el store del bootstrap, por lo que no se ejecutó el gate
   funcional de Vim/Neovim (sigue pendiente en §7). Symlinks de perfil
   comprobados: `$PREFIX/bin/{bash,nix,brotli,dos2unix}` existen y apuntan a
   targets existentes del store.
3. **Matriz nativa S2 v2 aarch64**: `nix-store --import` del export privado
   importó 26 paths; los 12 `outPath` firmados están presentes y
   `nix-store --verify-path` OK. Todos los binarios ejecutables son ELF con
   intérprete `/system/bin/linker64`; las librerías no llevan intérprete; sin
   `DT_NEEDED` de glibc; `DT_RUNPATH` es `$ORIGIN/../lib` y/o rutas de store
   del candidato (`termux-libandroid-support-29-1`, `termux-zlib-1.4`,
   `termux-pcre2-10.50`, `termux-ncurses`, `termux-libbz2-1.0.8-8`), todas
   presentes en ese store; no hay wrappers shell en `bin/` y los symlinks
   internos (`mac2unix -> dos2unix`, `unix2mac -> unix2dos`) quedan dentro del
   paquete. Pruebas funcionales: brotli roundtrip OK, dos2unix CRLF→LF OK,
   pigz roundtrip OK, ripgrep 16.0.0 `--version` y búsqueda OK, sl arranca
   (rc=124 por timeout esperado), zip crea archivo y se lee con `zipfile` OK;
   `dlopen` OK para `libandroid-support.so`, `libbz2.so.1.0.8`,
   `libexpat.so.1.14.0`, `libffi.so`, `liblzma.so.5.8.5` y `libz.so.1.4`.
   Resultado: 12/12 paquetes verificados, `checks_failed=[]`,
   `packages_with_warnings=[]`; `matrix.json` sha256
   `054adae1abd0aedb16d60792f9474ab5ad26d414c00615f2e505a873f621c21b`.
   Los 12 outputs S2 se ejecutaron directamente desde el store (no se
   añadieron a un perfil Nix); las comprobaciones de symlinks de perfil son
   del perfil base del candidato.
4. **Rollback y limpieza**: `termux-nix-bootstrap rollback --yes` rc=0;
   vuelve el prefijo B+D activo en `usr` con `artifact_sha256`
   `01600cbda97c87e85890ab9c22f65dfe69b86d12159636ed2c7f453899d824a5`,
   `release_version=v0.4.2-m22-62-g20df428`, generación
   `hqkqci173m2sxkiqb05687k6jkmpd80v-profile`, Nix 2.36.0 y perfil correcto.
   `$HOME/bd-flake`, `$HOME/tn-bd-src` y el respaldo preexistente
   `$PREFIX-n` quedaron intactos. Se eliminó únicamente nuestro prefijo
   inactivo `usr-f3` con `cleanup --dest ... --yes` (rc=0) y nuestro staging
   `$HOME/f3-qual`; espacio libre final ~1.3G, sin borrar datos de usuario.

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
- La sesión física posterior (§5) no cambia esta evaluación: no hay firma de
  producción de la evidencia de cualificación y los casos obligatorios no
  ejercitados siguen sin acreditar. El contrato de promoción S2 v2 generado
  antes de la sesión sigue `nativeExecutionQualified=false`; no se fabrican
  pases ni se publica.

## 7. Casos de cualificación no disponibles

- **SM-G781U / Android físico 4 KiB**: ejecutado en alcance acotado (§5):
  bootstrap coherente con firmas/procedencia/flake y swap/rollback, y matriz
  nativa S2 v2 aarch64 12/12. No cubre el gate funcional Neovim ni los casos
  de política `bootstrap-fresh-install`, `bootstrap-migration` y
  `s2-v1-compat` como pruebas completas.
- **Gate funcional Vim/Neovim en Android**: no ejecutado; en el candidato
  bootstrap solo se verificó la metadata coherente del catálogo y `libc++`
  realizado, no los outPaths repair de Vim/Neovim.
- **Android emulador 4 KiB (x86_64/aarch64)**: no ejecutado en esta sesión;
  no se reclama pase.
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
| Bootstrap coherente físico SM-G781U 4 KiB | Ejecutado: prepare/swap/firmas/procedencia/flake OK; rollback OK | §5; logs en `docs/evidence/workstream-f3-2026-12-30-physical/` |
| S2 v2 privado aarch64 | Construido, firmado, reproducible, NARs exportados; matriz nativa física aarch64 12/12 OK | run `52832005764`; §5; contrato previo sigue `nativeExecutionQualified=false` hasta evidencia firmada |
| S2 v2 privado x86_64 | Construido/firmado F1; aplicable | run `52735370187`; sin ejecución física |
| Candidato schema 2 | Construido/verificado privado; no elegible | runs `52832010589`/`52830544884`; publicación omitida |
| Política de release | Implementada y probada localmente; evaluación real incompleta | `qualification_incomplete`, rc=2; sin firma de evidencia de producción |
| NPS-006 | STAGED (sin cambio) | no promocionado |
| B22 16 KiB | Pendiente/BLOCKED | sin entorno/hardware 16 KiB |
| Promoción estable | No autorizada / no elegible | requiere evidencia firmada completa y autorización explícita |
| Publicación/PRs | Deshabilitada; PR #10 y #11 abiertos sin fusionar | `main`, tags, releases, Pages, caché y bindings intactos |

## 9. Estado del dispositivo y rutas de recuperación

- Estado final de la sesión: B+D activo de nuevo en `/data/data/com.termux/files/usr`
  (`artifact_sha256=01600cbda97c87e85890ab9c22f65dfe69b86d12159636ed2c7f453899d824a5`,
  `release_version=v0.4.2-m22-62-g20df428`, Nix 2.36.0); nuestro candidato
  inactivo `usr-f3` y nuestro staging `$HOME/f3-qual` fueron eliminados; el
  respaldo preexistente `$PREFIX-n`, `$HOME/bd-flake` y `$HOME/tn-bd-src`
  siguen intactos; ~1.3G libres. El teléfono es compartido y puede
  desconectarse otra vez.
- Rutas de recuperación: la sesión usó staging en
  `/data/data/com.termux/files/usr-f3` (sin sobrescribir `$PREFIX-n`) con
  `install --swap --yes`, `rollback --yes` y `cleanup --dest ... --yes`.
  Cualquier sesión futura debe repetir ese flujo con `setsid`, log
  persistente, pasos reanudables y sin borrar datos de usuario ni `pm clear`.
- Evidencia cruda de la sesión en
  `docs/evidence/workstream-f3-2026-12-30-physical/`; artefactos fuente en
  host en `/tmp/opencode/f3/artifacts/` (descargables de nuevo desde runs
  `52735356865` y `52832005764`) y evaluación de política en
  `/tmp/opencode/f3/real-evidence/`.

## 10. Readiness PR #10 / PR #11

- PR #10 (B+D) y PR #11 (F) siguen abiertos con sus cabezas esperadas;
  `fix/audit-snapshot-candidate-integrity` tiene producción F3
  `9871402939248a3d145312fab856a7e96c24b154` y commit de evidencia
  `0fd1ea4d151098132649f153059997dc910e10af`, más la actualización
  documental de esta sesión; no se fusionó nada.
- PR #11 no está listo para promoción/publicación estable: ya se ejecutó la
  sesión física 4 KiB acotada, pero siguen faltando evidencia firmada completa
  de producción y casos no ejercitados (Neovim funcional, emulador, migración,
  S2 v1 compat, x86_64 nativo, 16 KiB). No se mergeó a `main`, no se publicó
  ni promovió ningún release y no se tocó `v0.4.2-m22`.
