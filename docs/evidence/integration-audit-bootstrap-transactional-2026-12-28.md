# Integración A+C — candidato combinado (2026-12-28)

Baseline `296fedf993bc6a180eed4ad15759d2a0d5e8280b`.
A: `6082a12b83cd8277afc75cd2afe8b8a64019abfc` (PR #5, merge `6598454`).
C: `959644ef7b1ce337de44479994e2f32a6d334e38` (PR #6, merge `22a1579`).
Merges `--no-ff` sin conflictos; historias preservadas. Reconciliación
posterior en commits propios de `integration/audit-bootstrap-transactional`.

## Matriz combinada (21 entradas)

Workstream A (11): SEC-001, SEC-002, SEC-003, SEC-004, REL-001, REL-002,
PERF-003, TN-003, PERF-006, GEN-002, GEN-003 — implementadas y calificadas
en su rama (CI+físico); se reutiliza esa evidencia donde el delta combinado
no cambia la superficie (ver límites abajo).

Workstream C (10): REL-003 FIXED · H-001 FIXED · H-002 FIXED · H-003 FIXED ·
H-004 FIXED · H-005 FIXED · H-007 FIXED · H-008 FIXED · TN-001 FIXED ·
PERF-005 PARTIALLY FIXED/DEFERRED a Workstream E (mecanismo original de
mutaciones intermedias del perfil no corregido; idempotencia de shims es
otra mejora). H-006 refutado (no reabierto). NPS-007 resuelto en origen
(A), no reabierto.

## Reconciliación A×C

1. **artifact_sha256 (tx)**: el tx de bootstrap guardaba el hash del
   manifiesto en `artifact_sha256` (= `manifest_sha256`); corregido a leer
   el hash del tarball desde la procedencia verificada. Sin bump de
   `tx_version` ni validación estricta nueva: los tx legacy en dispositivos
   (con hash de manifiesto) siguen recuperables. Tests:
   `test_swap_tx_artifact_sha256_is_tarball_not_manifest`,
   `test_legacy_tx_manifest_hash_still_recoverable`.
2. **Lock externo fuera del prefijo**: los locks de C viven dentro del
   árbol que el swap intercambia (inodos móviles). Nueva jerarquía:
   `EXT_LOCK` (`$(dirname $PREFIX)/.$(basename $PREFIX).bootstrap.lock`, fd7)
   → `$PROFILE.lock` (fd8) → `$STATE_DIR/lock.flock` (fd9). Bootstrap
   (install --swap/rollback/recover, `nix-bootstrap-init` init/rollback)
   adquiere la jerarquía completa, fail-closed sin `flock`; rescue-swap:
   `flock -n` best-effort con aviso. `pkg lock_acquire`: fast-fail si tx de
   bootstrap no terminal, luego EXT_LOCK con revalidación tras adquirir;
   exporta `TERMUX_NIX_BOOTSTRAP_LOCKED=1`. Hook de perfil: `flock -n`
   sobre EXT_LOCK si el llamador no lo trae; ocupado ⇒ die fail-closed sin
   tocar journal/motor. Ciclo de vida: al intercambiar el prefijo los fds
   siguen al inodo; EXT_LOCK (fuera del árbol) mantiene exclusión pre/post.
3. **Contrato de rollback**: `profile_restore` conserva perfiles
   creados/modificados tras el bootstrap por diseño (documentado en código
   en ambas ramas); el rollback de prefijo (swap inverso) arrastra el
   perfil del prefijo restaurado. Sin restauración accidental ni activación
   global de entornos declarativos (`tx.json`/envs viven bajo el prefijo y
   viajan con su swap).

## Evidencia combinada local

- `test_bootstrap_prefix+test_bootstrap_switch+test_m13_profile+
  test_profile_migration`: 163 OK.
- Activación/mantenimiento/env/payload/lifecycle/rollback/fault/cache/p0/
  compat-gate: 220 OK.
- Total focal combinada: **383 OK**; `bash -n` y `git diff --check` OK.

## CI y pin termuxpkgs

- Reutilizado: build nativo C (52250124940 success, parche 0008), m22-
  declarative C (52250128799: checks declarativos PASS en AVD+MicroVM;
  único FAIL = pin preexistente), cualificación física A (artefacto d416391,
  evidencia en `workstream-a-bootstrap-2026-12-28-physical/`).
- Pin: la baseline en `main` tuvo success completo en 51445981195
  (2026-12-23); divergió después por rotación del snapshot publicado
  (`523ae931…` publicado ≠ `6eba6646…` árbol). Independiente de A y de C
  (sin diff en workflow ni `nix/termuxpkgs`); el run combinado mantiene el
  fallo registrado, sin suprimirlo. Corrección: dueño de
  snapshots/publicación (Workstream F). Limitación de cualificación
  restante hasta reconciliar el pin.
- Workflows a ejecutar sobre el SHA combinado: lint, build (nativo
  x86_64+aarch64), candidate-bootstrap (artefacto firmado solo-CI, con
  scripts fusionados), bootstrap-parity-qual, flake-eval, m22-declarative,
  microvm-swap-smoke si aplica.

## Cierre de cualificación (SHA 6e43b59)

CI sobre el SHA exacto `6e43b594f73bdb09c54b544607e9e05354abeda9`:
- lint SUCCESS (52268345051), build SUCCESS x86_64+aarch64 (52268351987),
  candidate-bootstrap SUCCESS (52268356458), flake-eval SUCCESS
  (52268361118), bootstrap-parity-qual SUCCESS (52268369651).
- m22-declarative (52268365497) FAILURE: job MicroVM aarch64 — único FAIL =
  pin termuxpkgs preexistente (checks declarativos PASS incl. env apply
  A1/A2); job AVD x86_64 — fallo de harness («bootstrap de Termux no quedó
  ejecutable a tiempo» tras `adb install`, antes de ejecutar código del
  candidato; flake de emulador, no regresión del SHA).
- Artefacto candidato firmado aarch64 (solo-CI): `bootstrap-aarch64.tar.gz`
  sha256 `644fc1a09896b26794eae5e3cda2a990c1265789a6473b1b75aa9e73341483a7`,
  manifiesto schema 1 `release_version=v0.4.2-m22-39-g6e43b59`, firma
  Ed25519 verificada; snapshot `c265f47b…`, catalog_id `2aceed19…`.

Físico (SM-G781U ANON-DEVICE-01, Android 13, Termux 0.119.0-beta.3; sin
`pm clear` ni reset; upgrade desde el candidato A cualificado `d416391`):
- Candidato combinado instalado con `device-candidate-install.sh` desde
  staging de 261 ficheros (git archive de `6e43b59`); backup
  `$HOME/termux-nix-candidate-backup-20261228T175436Z` (restore disponible);
  payload `a69jgjgj…-termux-nix-875.d416391206b8.candidate.20261228T175436Z`.
- Hashes en vivo == fuente: termux-nix-bootstrap `08edf906…`, termux-nix
  `6ce3c45a…`, termux-nix-activate `3321582b…`, termux-nix-profile-hook
  `484a579d…`.
- Transacciones reales PASS: `pkg install hello` (ya presente) + ejecución
  `Hello, world!`; `pkg remove hello` (removed 1, kept 109) con activación
  registrada en journal; concurrencia cooperante (install cowsay en
  background + remove simultáneo: remove falla cerrado «no instalado» sin
  corromper, install completa rc=0, cowsay ejecutable); consistencia
  perfil `default-9-link` ↔ `activation.current` (112 elementos);
  `default.lock` libre al terminar; EXT_LOCK
  (`/data/data/com.termux/files/.usr.bootstrap.lock`) presente.
- Vim 9.2 y Neovim v0.13.0 instalados y funcionales (postinst de repair
  derivations ejecutados; `nvim --headless` Lua OK).
- Switch: estado `manager=nix` sin switch previo ⇒ `--to apt` rc=1 correcto
  («no hay ningún switch que revertir»); `--to nix` rc=0 idempotente.
  (El comando es `termux-nix switch`, no `pkg switch`.)
- Logs en dispositivo: `$HOME/tn-integration-qual.log`,
  `$HOME/tn-integration-install.log`, `$HOME/tn-vim-install.log`,
  `$HOME/tn-nvim-check.log` (extracción adb bloqueada por permisos de la
  app; evidencia referenciada por ruta).

## Físico — swap firmado y hallazgo H-001 runtime (2026-12-28, sesión 2)

Con acceso exclusivo vía Termux Bridge (`tx exec`, SM-G781U `ANON-DEVICE-01`):

- **Swap de bootstrap firmado PASS:** `prepare` (firma Ed25519 production
  verificada) + `install --swap --yes` rc=0 del artefacto combinado
  (`bootstrap-aarch64.tar.gz` sha256 `644fc1a0…`, `release_version=
  v0.4.2-m22-39-g6e43b59`). Procedencia activa tras el swap:
  `artifact_sha256=644fc1a0…`, `freshness=upgrade`, `prepared_at=
  2026-12-28T19:25:21Z`; journal `phase=done`; EXT_LOCK libre al terminar.
  El `$PREFIX-n` anterior se movió a `$HOME/usr-n-prev-backup-20261228`
  (autorizado por el propietario; reversible). `pkg install cowsay`
  concurrente durante el swap completó sin corrupción (rc=0, serializado
  por EXT_LOCK — no hubo rechazo porque el swap fue más rápido que el
  arranque del competidor).
- **Persistencia PASS:** tras reinicio de sesión/bridge, gen
  `default-4-link` ↔ `activation.current` consistentes, `manager=nix`,
  `hello`/`cowsay` ejecutables.
- **HALLAZGO (bloqueante de merge hasta recompilar 0008):** `nix profile
  rollback` nativo directo entra en bucle «waiting for lock on profile»
  consumiendo CPU (PID con fd del `<profile>.lock` abierto, estado R,
  reproducido dos veces; locks libres para terceros). Causa raíz: en el
  parche 0008 el flag `TERMUX_NIX_PROFILE_LOCKED=1` se fijaba **después**
  de `termuxLockProfile`, de modo que `switchGeneration`→`lockProfile`
  intentaba readquirir el mismo flock contra su propio fd. Los tests de
  contrato emulaban la secuencia a mano sin pasar por el `nix` real, por
  eso no lo cazaron. Corrección en origen: flag antes que lock
  (`packages/nix/0008-termux-profile-hook.patch`, `docs/PATCHES.md`,
  test de orden en `tests/test_m13_profile.py` — 60 OK en local). Requiere
  recompilación CI del paquete nix y revalidación en dispositivo antes de
  merge (el artefacto firmado actual lleva el binario sin corregir; el
  rollback vía `pkg` no se ve afectado porque `pkg` ya fija el flag).
  El perfil quedó intacto en gen 4 tras matar el proceso atascado
  (`kill -9`), con journal consistente; no hubo corrupción.
- Logs en dispositivo: `$HOME/tn-swap-combined2.log`,
  `$HOME/tn-rollback-native.log`.

## Físico — revalidación H-001 con parche 0008 corregido (2026-12-28, sesión 3)

- Build CI con la corrección: `52371434897` SUCCESS (aarch64+x86_64).
  Nuevo artefacto firmado solo-CI: `bootstrap-aarch64.tar.gz` sha256
  `ad80f5788cf656e7868ce71fed536b2073bd33cd1d50d40c91e420160266399e`,
  `release_version=v0.4.2-m22-43-g71791f9`, firma Ed25519 verificada
  (run `52380176895`).
- Swap firmado en dispositivo PASS (prepare+install --swap rc=0;
  procedencia activa `ad80f578…`); el `usr-n` previo se conserva en
  `$HOME/usr-n-prev2-backup-20261228`.
- **`nix profile rollback` nativo directo PASS:** completa rc=0 sin
  cuelgue, activa la generación destino vía hook (journal registrado) y
  `activation.current` == generación real del perfil (CONSISTENT),
  locks libres. Verificado dos veces (gen 3→2 y 3→2). El primer chequeo
  de consistencia del script comparaba contra `storePaths` del manifest
  (criterio erróneo del script de prueba, no del sistema); el criterio
  correcto (generación real) da CONSISTENT.
- H-001 queda FIXED con evidencia runtime en dispositivo real con el
  binario corregido.

## Físico pendiente (bloqueante de propietario)

Nada bloqueante: swap firmado, EXT_LOCK, persistencia y rollback nativo
verificados en físico con el artefacto corregido. Opcional: restaurar el
backup (`--restore …20261228T175436Z`) o conservar el combinado firmado
ya instalado (estado actual recomendado).

## Límites

- La evidencia física de A corresponde a su artefacto (`d416391`), no al
  combinado: no sustituye la sesión física combinada anterior.
- Sin merge a `main`, sin releases/cachés/Pages; `v0.4.2-m22` intacta.

## Disposición final del pin termuxpkgs (comparación equivalente en `main`)

Run `52351980488` sobre `main` sin cambios (`296fedf993bc6a180eed4ad15
759d2a0d5e8280b`), mismos inputs de cualificación:

- Job AVD x86_64: `FAIL: termuxpkgs publicado 523ae931… != esperado
  6eba6646…`, `RESULTADO: FAILS=1` con 71 PASS declarativos — idéntico al
  fallo del candidato combinado (MicroVM `52268365497` y AVD de A/C).
- Job MicroVM aarch64: mismo `FAIL` de pin, `RESULTADO: FAILS=1`
  (run cerrado en failure). Comparación equivalente completa en ambos jobs.
- Diff `296fedf..6e43b59` en `nix/termuxpkgs`, `scripts/termuxpkgs-hash.py`
  y `.github/workflows/m22-declarative.yml`: **0 líneas** (verificado).

**Veredicto: inconsistencia preexistente de la distribución pública, no
regresión de la integración A+C ni error del fixture.** El hash publicado
en Pages (`523ae9313db79e27bcb700039fcb853442134a2c59a34b84f6103b203e8b502e`)
no coincide con el esperado computado desde el árbol del repo
(`6eba6646ea66d1d211c9b72f71e7ef83fba8985a61611110a11019d1086ee383`) ya en
`main` sin cambios. La corrección pertenece al propietario del
snapshot/publicación (Workstream F): republicar el snapshot termuxpkgs
coherente o corregir el cálculo del pin esperado. No se ha tocado ninguna
fuente de la rama de integración para «poner verde» el gate, ni se han
modificado snapshots, releases, cachés ni Pages.

Nota: el fallo de arranque del emulador AVD del run combinado
(`52268365497`, «bootstrap de Termux no quedó ejecutable a tiempo») no se
reprodujo en el run equivalente de `main` (arrancó y llegó a los checks
declarativos); es un flake de harness en una sola ocurrencia, no atribuible
al SHA combinado — el código del candidato no se ejecuta en esa fase.

## Veredicto de merge-readiness (PR #7)

- **Listo para merge tras revisión humana:** el hallazgo H-001 runtime
  quedó corregido (parche 0008), recompilado en CI (`52371434897`) y
  revalidado en dispositivo con el artefacto firmado corregido
  (`ad80f578…`). Único rojo restante: el pin termuxpkgs preexistente
  (Workstream F), reproducible en `main` sin cambios — el merge no lo
  introduce ni lo agrava; requiere aceptación explícita o corrección F.
- SHA cualificado: `6e43b594f73bdb09c54b544607e9e05354abeda9` (+ evidencia
  documental `6e7616f…`). Programa local: 383 tests focales OK. CI verde
  salvo el pin preexistente.
- Disposiciones: 20/21 FIXED/verificadas (A: 11, C: 9); PERF-005
  PARTIALLY FIXED, diferido a Workstream E (sin cambio); H-006 refutado,
  no reabierto; NPS-007 corregido en fuente por PR #3.
- Sin merge ejecutado desde esta sesión: `main` y la distribución pública
  permanecen sin cambios.
