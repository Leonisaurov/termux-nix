# Termux Nix M22 RC3 — informe técnico y evidencia

Corte: 2026-12-23. Base estable preservada: **`v0.3.0-m21`**
(`releases/latest`, pin `pins/termux-nix-v0.3.0-m21.json`). Candidato:
**`v0.4.0-m22-rc3`** (pre-release, `latest=false`), sin promover a estable.
`v0.4.0-m22-rc2`, `v0.4.0-m22-rc1`, `v0.3.0-m21` y releases anteriores
conservan sus bytes/tags; no se reescribió historia ni evidencia histórica.
La matriz rc2 y sus fallos honestos quedan en `docs/M22-REPORT.md`.
Auditoría final de release readiness, UX, rollback, infraestructura y
eficiencia: `docs/M22-RELEASE-READINESS-AUDIT.md`.

> **Promoción ejecutada (2026-12-24):** con autorización explícita,
> `v0.4.0-m22-rc3` fue promovida a estable **`v0.4.0-m22`** copiando sus 11
> assets byte a byte; `v0.4.0-m22` es `releases/latest`, el tag apunta a
> `78403d953b1a` y `v0.4.0-m22-rc3` conserva sus bytes como prerelease
> histórica. Notas estables: `docs/releases/v0.4.0-m22.md`.

> Lectura honesta: la validación MicroVM aarch64 4 KiB con SELinux enforcing
> se ejecuta en un emulador Linux 6.6, no en teléfono físico (B6 sigue
> desconectado). 16 KiB (B22) sigue **NO VERIFICADO**; Pacman `wireshark-qt`
> sigue **BLOQUEADO**; B13/B14 de hosting/API de NAR permanecen abiertos.

## 1. Candidato, artefactos y coherencia criptográfica

- **Release `v0.4.0-m22-rc3`** (pre-release; `releases/latest` sigue
  `v0.3.0-m21`), bootstraps firmados construidos en `78403d9`:
  - `bootstrap-x86_64.tar.gz`: sha256
    `e4ac117844fd64a054b38e126d5314c2377ea5ffa20ef8ca2833172cc07036de`
    (114449728 B), run `51402170090`.
  - `bootstrap-aarch64.tar.gz`: sha256
    `43e5c4f864e1faa197d92e7de21ab3c29efea6dac1fb14c1b2ed0d9c4a328a33`
    (112551590 B), run `51402179689`.
  - `.json` + `.json.sig` verificados con
    `keys/catalog-metadata.pub.pem`; `termux-nix-bootstrap` coincide con
    `scripts/termux-nix-bootstrap`; paquete propio `termux-nix`
    `803.78403d953b1a`; evidencia
    `docs/evidence/m22/final/rc3-bootstrap/`.
- **Snapshots inmutables nuevos** en Release `catalog-snapshots-2`
  (segundo Release de metadatos por tope de 1000 assets de
  `catalog-snapshots`, B13/B14; los índices mutables siguen en
  `catalog-snapshots` y cada entrada registra `release`):
  - x86_64 final `faec40c860b9869f2626542a96d5c270f0a74ae3c8e0bc36ef2054ab4c46dade`;
    flake sha256 `b37770f1cda8056c3f392c1d102e7b792e3acd434d88f2c1caa042505f558dd9`
    (1499636 B), narHash
    `sha256-ewHvbGx4xsAwKkViRJSP/eUor287p8ZhE1T5M5iek9Y=`.
  - aarch64 final `9967d7e238e8789ace986f6afec10c1ac28bffcd649942cd28e99818108a7dd8`;
    flake sha256 `bfbc5a4ac8a0f4e956ef7d7c3a5eee04e7aef00db0b6526e4ef0db59a639b1eb`
    (1429056 B), narHash
    `sha256-hOTFMF3oCyVAPzEYfgwBnMFxqAlzIJIW9N02DF/BGtk=`.
  - agregador `2ddc4c83ae471744f3938142096f1d57f27b4dcab54366d95c18465f30919e0f`,
    narHash `sha256-hHhKdaLavjxii705Y3ERlrzQzdFCbU4GmTtu32qQ1eg=`,
    tarball en `catalog-snapshots-2/termux-multiarch-2ddc....tar.gz`;
    `termux-multiarch-latest.json` firmado en `catalog-snapshots`.
  - borradores intermedios de la misma corrida de publicación:
    `b1a4446e…`/`92561eeb…` (snapshot S1, usado por ejemplos declarativos
    antes del bootstrap final) y sus agregadores; se conservan en
    `catalog-snapshots-2` como históricos inmutables sin promover nada.
- **Manifiesto y pin firmados** `candidate-v0.4.0-m22-rc3.json` y
  `pin-termux-nix-v0.4.0-m22-rc3.json` (+ `.sig`), generados y publicados
  por `candidate.yml` run `51407683797`: 10 fuentes, `not_stable=true`,
  agregador `2ddc4c83…`, `releases/latest=v0.3.0-m21`. Verificados
  localmente con `scripts/candidate-manifest.py verify` y `openssl`; las
  15 URLs nuevas de main (x86_64/aarch64: catálogo, manifiesto, nix-cache-info,
  flake y firmas) y del agregador responden HTTP 200; las 162 URLs de fuentes
  opt-in reutilizan byte a byte las copias inmutables verificadas de rc2.
- **Pages** run `51407677781` success sirve `cache/x86_64/snapshot.json`
  `faec40c8…`, `cache/aarch64/snapshot.json` `9967d7e2…` y
  `cache/termux-multiarch/latest.json` `2ddc4c83…`; `site/data.json`
  actualizado a los mismos datos.
- **Termuxpkgs publicado** en ambos flakes: sha256
  `523ae9313db79e27bcb700039fcb853442134a2c59a34b84f6103b203e8b502e`
  (incluye `exit $?` de `mkToolchainDerivation`); catálogo S2 con
  `termux-nix 803.78403d953b1a` coherente con el bootstrap final.

## 2. Correcciones de producto en RC3

### 2.1 Política de descargas (`scripts/termux-nix`, hook de perfil)

- Se eliminaron los overrides CLI (`--option connect-timeout 10`,
  `stalled-download-timeout 60`, `filetransfer-retry-attempts 3`,
  `narinfo-cache-negative-ttl 0`) que tenían prioridad sobre `NIX_CONFIG` y
  sobre `nix.conf` del usuario (`NIX_PROFILE_DL_OPTS=()`; hook sin
  opciones de descarga).
- Defaults del producto solo si la clave no está definida en ningún
  `nix.conf`: `connect-timeout = 60`, `stalled-download-timeout = 300`,
  `filetransfer-retry-attempts = 5`, `narinfo-cache-negative-ttl = 0`
  (además de `http2 = false`, `http-connections = 2`). `NIX_CONFIG`, CLI y
  claves explícitas existentes mantienen precedencia; bootstrap y
  `nix-bootstrap-init` escriben esos defaults; `reconcile`/`doctor` y M15
  los conocen.
- Clasificación de fallos (`nix_failure_classify`/`nix_failure_explain`):
  firma/integridad, HTTP 4xx, disponibilidad temporal 5xx/429, transferencia
  detenida, conexión/DNS; el stderr se conserva, no se ignoran firmas ni se
  convierten fallos en éxito, y rollback transaccional sigue vigente para
  `pkg install/upgrade/reinstall`, `nix profile add/remove` vía hook y
  `pkg` legado. `nix build/shell/develop` directos usan la misma
  configuración efectiva de `nix.conf`/`NIX_CONFIG`.
- Pruebas: `tests/test_download_policy.py` (defaults solo si faltan,
  precedencia de claves existentes, clasificación de las seis categorías,
  descarga lenta válida que no invalida la transacción, timeout con
  rollback de generación y firma rechazada sin éxito falso),
  `test_pkg_frontend`, `test_native_ux`.
- P0 fresco ya no inyecta `NIX_CONFIG`: valida los defaults reales del
  bootstrap (`nix config show` exige 60/300/5/0, http2/2, `require-sigs`,
  `max-jobs=2` del usuario).

### 2.2 NixOS/nix#2176 (`nix/termuxpkgs/default.nix`)

- Integrado `exit $?` final en `mkToolchainDerivation`
  (`docs/patches/nix2176-mktoolchain-exit.patch`), con test estático en
  `tests/test_termuxpkgs.py`; hash de termuxpkgs `523ae931…` publicado en
  los flakes rc3. Los reintentos de harness quedan **desactivados por
  defecto**; solo se activan con `ALLOW_NIX2176_RETRY=1` explícito y se
  registran como `AVISO-NIX2176`. Los gates rc3 corren sin wrapper para
  demostrar que el producto corrige el fallo por sí mismo.

### 2.3 Metadatos y publicación (B13/B14)

- `publish-cache.sh`/`publish.yml` aceptan `SNAPSHOT_TAG` (e
  `INDEX_TAG`), publicando assets inmutables de snapshot nuevos y tarball
  del agregador en `catalog-snapshots-2` y manteniendo índices mutables en
  `catalog-snapshots`; `prune-snapshots.py` registra `release` por entrada,
  valida pins/agregadores también en reruns rc=3 y escribe
  `removed-out` con `release<TAB>asset` para borrar del Release correcto.
- `candidate-manifest.py` construye URLs por `release` de la entrada,
  soporta `--immutable-release-tag`, valida URL/hash/tamaño/firmas de las
  fuentes opt-in (bloque muerto corregido) y `verify` es fail-closed;
  `build-pages-tree.sh`, `ci/flake-remote-official.sh`,
  `ci/audit-retention-download.sh`, `m22-retention.yml` y `candidate.yml`
  derivan el Release de cada artefacto.
- La retención (ventana 20 + pins) retiró 22 assets de los dos snapshots
  más antiguos no pinneados fuera de ventana (`709453f2…` x86_64 y
  `2e9553ba…` aarch64, ambos del 2026-12-18; detalle en
  `docs/evidence/m22/final/rc3-snapshot/retention-index-diff.txt`);
  rc2 (`a855aa85…`/`8f68ad80…`) y M21 quedan protegidos por pins (rc2 pin
  copiado a `catalog-snapshots-2` y pin rc3 en `catalog-snapshots`). No se
  tocaron NARs históricos ni los releases inmutables rc1/rc2/M21.
- Retención rc3 run `51409519369` success: 50 snapshots retenidos
  (x86_64 26, aarch64 24), 12 963 NAR alcanzables, 0 faltantes, 12 961
  compartidos, 7 799 huérfanos candidatos, `orphans_complete=true`,
  `missing_indices=0`, `deleted=0`; evidencia
  `docs/evidence/m22/final/retention-51409519369-*`.
- Flake remoto rc3 run `51409507489` success: `RESULTADO: FAILS=0 SKIPS=0`
  sobre agregador `2ddc4c83…`/snapshots `faec40c8…`, `9967d7e2…`,
  recuperación histórica y actualización independiente; evidencia
  `docs/evidence/m22/final/remote-flake-51409507489.log`.

## 3. Validación focalizada y gates RC3

### Matriz final de gates RC3

| Gate | Entorno | Resultado | Evidencia |
|---|---|---|---|
| Bootstrap rc3 x86_64/aarch64 | CI host | PASS (firmas/sha256 verificados; `termux-nix` `803.78403d953b1a`) | `final/rc3-bootstrap/`; runs `51402170090`, `51402179689` |
| Candidate manifiesto/pin | CI host | PASS (`ok:true`, 10 fuentes, `not_stable`, latest `v0.3.0-m21`) | `final/candidate-v0.4.0-m22-rc3.json*`, `final/pin-termux-nix-v0.4.0-m22-rc3.json*`; run `51407683797` |
| Pages snapshot/agregador | CI host | PASS (sirve `faec40c8…`/`9967d7e2…` y agregador `2ddc4c83…`) | `final/rc3-snapshot/`; run `51407677781` |
| Flake remoto oficial | CI host | PASS (`RESULTADO: FAILS=0 SKIPS=0`) | `final/remote-flake-51409507489.log` |
| Retención dry-run | CI host | PASS (`deleted=0`, 50 snapshots, 12 963 NAR, 0 faltantes, 7 799 huérfanos candidatos, `orphans_complete=true`) | `final/retention-51409519369-*` |
| P0/E1–E7 fresco AVD x86_64 4 KiB | AVD | PASS 97 PASS/0 SKIP (`RESULTADO: FAILS=0`; valida defaults 60/300/5/0 sin NIX_CONFIG, E5, E2, glibc, GC, rollback) | run `51409466724` job AVD; `final/p0-fresh-x86_64-51409466724.log` |
| Migración M21→rc3 AVD x86_64 4 KiB | AVD | PASS 31 PASS/1 SKIP honesto (baseline E1 no reproducido en ese AVD) | run `51409466724` job migrate; `final/p0-migrate-x86_64-51409466724.log` |
| P0/E1–E7 + SELinux enforcing MicroVM aarch64 4 KiB | MicroVM | PASS **97 PASS/0 SKIP/0 FAIL** (`exit_code=0`, SELinux enforcing, sin timeout) | run `51504552199`; `final/p0-microvm-aarch64-51504552199.{log,json}` |
| S2 P1 AVD x86_64 4 KiB | AVD | PASS 113 PASS/0 SKIP/0 FAIL (`RESULTADO: FAILS=0`) | run `51409483154`; `final/s2-p1-x86_64-51409483154.log` |
| S2 P1 MicroVM aarch64 4 KiB | MicroVM | PASS 109 PASS/0 SKIP/0 FAIL (`exit_code=0`, SELinux enforcing, sin reintentos #2176) | run `51409483154`; `final/s2-p1-aarch64-51409483154.{log,json}` |
| Declarativo M22.3/M22.4 AVD x86_64 | AVD | PASS 63 PASS/0 SKIP/0 FAIL (`RESULTADO: FAILS=0`) | run `51445981195`; `final/m22decl-x86_64-51445981195.log` |
| Declarativo M22.3/M22.4 MicroVM aarch64 | MicroVM | PASS 59 PASS/0 SKIP/0 FAIL (`exit_code=0`, SELinux enforcing, sin reintentos #2176) | run `51445981195`; `final/m22decl-aarch64-51445981195.{log,json}` |
| Benchmark M22.5 rc3 vs baseline M21 | AVD x86_64 | PASS `BENCH FAILS=0`, 4 intentos válidos (3 seleccionados), 22 ops, **0/22 regresiones >15%**; fixtures upgrade/rollback omitidos honestamente | run `51409500793`; `final/candidate-bench-rc3-51409500793.{log,json}` |

**Fallos de iteración rc3 conservados honestamente (no convertidos en PASS):**

- P0 MicroVM `51409466724`: FAIL 7 / 89 PASS / 0 SKIP. La descarga E2 ya
  pasó con los defaults rc3, pero el harness MicroVM no pasaba `--pty` y
  Nix 2.36 falló con `opening pseudoterminal master: No such file or
  directory`, con cascada en E2; evidencia
  `final/p0-microvm-aarch64-51409466724-FAIL.{log,json}`. Corregido con
  `--pty` + `tr -d '\r'` en `7062dd5`.
- P0 MicroVM `51445974855`: FAIL 3 / 94 PASS / 0 SKIP tras `--pty`; E2 y
  E5 pasaron, pero el rootfs de 3072 MB se llenó (`No space left on
  device` en `nix profile upgrade --all`), y `gencat` falló; evidencia
  `final/p0-microvm-aarch64-51445974855-FAIL.{log,json}`. Rootfs subido a
  6144 MB en `3a208c3`.
- P0 MicroVM `51468742631`: FAIL 1 / 96 PASS / 0 SKIP; único fallo
  `glibc/bin/gencat no ejecuta`. Causa de harness: con `--pty`, stdin es
  PTY y `gencat` sin argumentos lee stdin hasta agotar `timeout 60` dos
  veces; con stdin EOF (host/`qemu-aarch64`) devuelve rc=0. Evidencia
  `final/p0-microvm-aarch64-51468742631-FAIL.{log,json}`. Corregido en
  `0f6be35` con `</dev/null`; reintento `51504552199` **PASS 97 PASS/0 SKIP**
  (`exit_code=0`, SELinux enforcing, sin timeout, sin reintentos #2176).
- AVD P0 fresco/migración rc3 `51409466724` se reutilizan como evidencia
  válida tras las correcciones de harness posteriores: mismo release rc3,
  mismos bytes de bootstrap/snapshot y `ci/android-fresh-p0.sh` sin cambios
  para AVD (solo cambiaron workflow MicroVM `--pty`/rootfs y `</dev/null` de
  `gencat` tras el `--pty`). P1 S2 y benchmark rc3 se reutilizan igualmente
  (mismos artefactos y scripts sin cambios).
- Declarativo `51409492938`: AVD FAIL 6 y MicroVM FAIL 3 porque
  `examples/m22/*/flake.lock` fijaba rc3 pero `flake.nix` aún declaraba
  `inputs.termux.url` del agregador rc2 `95c626f9…`; Nix usó el flake
  viejo sin `exit $?` y falló `termuxpkgs-sysroot` por `signal 9`
  (cascada en `demo_a_out`/`env show`, B verify). Logs
  `final/m22decl-x86_64-51409492938-FAIL.log`,
  `final/m22decl-aarch64-51409492938-FAIL.{log,json}`. Corregido en
  `7062dd5` fijando `flake.nix`+lock al agregador S2 `2ddc4c83…` con test
  anti-deriva; reintento `51445981195` PASS en AVD y MicroVM.

## 4. Revisión adversarial

Tres subagentes DeepSeek en modo solo lectura auditaron: (1) política de
descargas; (2) soporte `catalog-snapshots-2`/retención/candidato; (3)
gates P0/S2/declarativos y evidencia reutilizable. Hallazgos altos
corregidos antes de RC3: test `test_pkg_frontend` afectado por defaults,
M15 con valores viejos, `verify_manifest` con bloque muerto, P0 sin
aseverar defaults, clasificador con solapamientos, y fixture E5 de dos
store paths del mismo paquete en P0 fresco. Revisión final en
`PROGRESS.md`.

## 5. Límites y bloqueos externos

- Teléfono físico aarch64 B6 desconectado: MicroVM/AVD no son teléfono.
- 16 KiB (B22): kernel emulado BUG / APK oficial pendiente; no verificado.
- Pacman `wireshark-qt`: BLOQUEADO (coste/slice); resto del slice M22.6
  histórico en `docs/M22-PACMAN-16K-REPORT.md`.
- B13/B14: `catalog-snapshots-2` resuelve el tope de metadatos, pero el
  hosting de NAR individuales sigue en Releases/GitHub y sin servidor
  propio; no hay GC físico automático de huérfanos.
- B2 sandbox Nix desactivado; B6/B22/B13/B14 no bloquean promoción
  funcional de rc3 en 4 KiB, pero la promoción a estable sigue requiriendo
  autorización explícita.
- **Hallazgos no bloqueantes documentados (hardening futuro, sin cambiar
  bytes rc3):** `pkg_install_legacy` en fallo de `nix-env -i` no llama a
  `rollback_profile_to` antes de morir (el perfil no cambia porque `nix-env`
  falla antes de switch, pero el mensaje “perfil sin cambios” no se
  verifica explícitamente); `nix_tool_diag` usa nombre predecible
  `termux-nix-nixerr.$$` y fallback `/tmp`; las `notes`/`description` del
  manifiesto/pin rc3 heredan literal “Candidato M21” del esquema aunque
  `tag=v0.4.0-m22-rc3` y `not_stable=true` son correctos; `cache-reachability`
  se corrigió para `release` tras la revisión final (tooling, no producto).

## 6. Procedimiento de actualización / promoción preparado

Instalación fresca: descargar bootstrap rc3 del Release, verificar
`.json`+`.json.sig` y `.sha256`, `termux-nix-bootstrap prepare` e
`install --swap --yes`; y `pkg update`. Actualización desde M21/rc2:
`pkg update`, `pkg upgrade termux-nix`, `pkg update` (el gestor rc3
respeta la configuración existente y defaults nuevos; `termux-nix
reconcile` añade claves faltantes). No ejecutar `prepare`/`install --swap`
sobre Nix ya activo; volver a APT con `termux-nix bootstrap rollback --yes`
y `cleanup`. Promoción a `v0.4.0-m22` estable: solo con autorización
explícita, re-publicando/copando bytes verificados sin mover `latest` en
este cierre; `releases/latest` sigue siendo `v0.3.0-m21`.
