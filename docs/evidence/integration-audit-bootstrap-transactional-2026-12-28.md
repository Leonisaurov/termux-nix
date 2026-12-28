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

## Físico pendiente (bloqueante de propietario)

El dispositivo contiene el candidato cualificado de A. Falta, con acceso
exclusivo autorizado: upgrade al artefacto combinado → coordinación
bootstrap↔transacciones C (swap con pkg concurrente rechazado fail-closed,
`install`/`rollback`/`recover` con EXT_LOCK) → switch apt/nix → activación
nativa y `nix profile rollback` → migración canónica o preservación →
journal/tx recovery → Vim/Neovim (derivaciones repair modificadas) →
persistencia tras reinicio de sesión. Sin reset/`pm clear`. Registrar
hashes exactos del artefacto combinado, SHA fuente y logs.

## Límites

- La evidencia física de A corresponde a su artefacto (`d416391`), no al
  combinado: no sustituye la sesión física combinada anterior.
- Sin merge a `main`, sin releases/cachés/Pages; `v0.4.2-m22` intacta.
