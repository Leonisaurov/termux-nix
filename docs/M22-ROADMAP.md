# M22 — Diario reanudable y estado de gates

Mandato: `Termux-Nix-M22-PROMPT-MAESTRO.md` (referencia externa, no se copia).
Base estable que debe conservarse: `v0.3.0-m21` (pins, snapshots y NAR históricos).

## Checkpoint 0 — M22.0 auditoría y baseline (2026-12-22)

```text
SHA / rama / worktree: c6f293536b4e0b2a4e766ccc1a9fbfb38db6e1fd / main / checkout principal limpio
Frente y gate: M22.0 (auditoría) completado; M22.1 implementado en árbol local
Runs de referencia: lint 50965478992 success (c6f2935);
  repo-sync dispatch 50964995825 success (idempotencia, detect sin cambios;
  el schedule real no se había ejercitado con evidencia propia al corte);
  repo-sync drain 50963422680 success (TUR x86_64 644/644, 908 paths,
  sync_complete=true, failed_permanent=0).
Release vigente: v0.3.0-m21 latest; v0.3.0-m21-rc2, v0.2.2-m20, v0.2.1-m19 conservadas.
```

### Inventario de capacidades verificadas al corte

- **Sync rolling**: `repo-sync.yml` con schedule diario `43 4 * * *`, dispatch,
  encadenamiento `auto_continue`/`chain_depth` (tope 12), presupuesto
  20 paquetes/1500 s, backoff persistente y política de fallos en
  `scripts/failure-policy.py`. Catálogo main con TUR x86_64 completo.
- **S2**: `s2-ripgrep` y `s2-zlib` `verified-s2` solo x86_64 4 KiB con binding
  exacto; aarch64 degrada a `static:autonomous`. `s2-build` reproducible en
  runner Nix 2.36; `s2-package.yml` construye x86_64+aarch64 y publica en
  `nar-s2-<arch>-N`/`s2-cache`. `patchelf 0.19.3` fijado por sha256 de
  artefacto y binario. `ci/android-s2.sh` hace P1 x86_64 en AVD (ripgrep y
  zlib), sin P1 aarch64 todavía.
- **Flakes/termuxpkgs**: flake generado y publicado, `termuxpkgs` con
  plantillas C/C++/Autotools/CMake/Meson/Python/Rust/Go/Node/Java probadas
  en AVD x86_64; faltan pruebas aarch64 y ejemplos declarativos M22.
- **Rendimiento/retención/Pacman/16 KiB**: infraestructura existente
  (`catalog-bench.yml`, `cache-reachability.py`, comparador Pacman, APK
  master 16 KiB) sin reporte M22 aún.
- **Bloqueos vigentes**: B6 teléfono aarch64 desconectado (no es gate M22);
  B22 16 KiB (kernel AVD / APK oficial / hardware) pendiente upstream.

### Matriz de gates M22

| Gate | Fase | Estado inicial | Evidencia |
|---|---|---|---|
| Auditoría y baseline | M22.0 | implementado (este documento) | git, releases, runs citados |
| Reverificación 404/410 con TTL, transición parcial/no-op/publicación atómica | M22.1 | implementado + tests unitarios locales (84 OK) | `tests/test_failure_policy.py`, `test_catalog_checkpoint.py`, `test_repo_sync.py`, `test_repo_pilot.py` |
| Sync programado real + recuperación con fixtures | M22.1 | pendiente (tests cubren fixtures; falta evidencia de run real) | — |
| S2 ≥8 paquetes, ≥4 familias, x86_64 y aarch64 4 KiB con binding y P1 real | M22.2 | en curso: recetas ampliadas, sin builds/P1 aún | sonda clasificador local (`path-adaptable`/`autonomous`) |
| Flakes declarativos (lock, dos versiones S2, update independiente, rollback/GC) | M22.3 | pendiente | — |
| termuxpkgs y compatibilidad externa desde flake publicado, aarch64 | M22.4 | pendiente | — |
| Benchmark comparativo y retención/pins sin borrado | M22.5 | pendiente | — |
| Pacman slice y 16 KiB acotado | M22.6 | pendiente | — |
| Candidato `v0.4.0-m22-rc1`, matriz y release | M22.7 | pendiente | — |

### Decisiones M22.1

- `permanent:http-404`/`http-410` son **reverificables**: TTL base 900 s con
  backoff exponencial hasta 21600 s y `REVERIFY_CONFIRMATIONS=3`
  observaciones independientes (no cuenta un reintento antes de
  `next_retry_at`). Al tercer fallo pasan a `permanent:http-404-confirmed`
  (o `-410-confirmed`), permanente duro sin reintento salvo
  `--retry-permanent`.
- Permanentes duros (`hash-mismatch`, `local`, `-confirmed`) nunca
  auto-reintentan.
- `catalog-checkpoint.py --retry-failed` reintenta reverificables vencidos sin
  `--retry-permanent`; `repo-sync.py` publica `failed_reverify`,
  `reverify_due`, `next_verify_at` y `sync_complete` exige
  `recoverable=0`, `reverify=0` y `permanent_confirmed=0`.
- `repo-pilot.py::load_permanent_failed` solo considera faltas confirmadas o
  permanentes duros; un 404 sin confirmar hace `preserve` del catálogo previo.
- `catalog_transition` calcula `changed` comparando filas (no-op real).

### Decisión de lote S2 (M22.2) antes de construir

Mínimo necesario: 8 paquetes distintos, ≥4 familias, ambas arquitecturas 4 KiB.
Candidatos `autonomous` verificados con la sonda del clasificador (x86_64;
aarch64 se valida en CI y P1):

| Paquete | Familia | closureDeps | Transform extra |
|---|---|---|---|
| ripgrep (existente) | búsqueda/texto | pcre2 | — |
| zlib (existente) | compresión | — | — |
| liblzma | compresión | — | — |
| libbz2 | compresión | — | — |
| brotli | compresión | — | — |
| pigz | compresión CLI | zlib | — |
| zip | archivo | libandroid-support, libbz2 | — |
| dos2unix | texto | libandroid-support | — |
| sl | terminal/aplicación | ncurses | — |
| libffi | biblioteca/sistema | — | — |
| libexpat | biblioteca/XML | — | — |
| libandroid-support | biblioteca/sistema | — | — |

Descartados de este lote: pcre2 (script `bin/pcre2-config` con prefijo en
texto → `path-adaptable`), bzip2/xz-utils/unzip (scripts/shebangs con prefijo
→ `path-adaptable` o intérpretes no presentes en cierre), lz4/libzopfli
(symlinks colgantes o dependencia libc++), file (libmagic S1 con RUNPATH de
prefijo; requiere S2-sobre-S2, fuera de este lote). `libmagic` se retiró tras
el build real (run 50972032565): `lib/libmagic.so` tiene 2 rutas de prefijo
embebidas en datos (`elf-embedded-prefix`), clasificado `rebuild-required` por
`s2-adapt.py`; el lote queda con 12 paquetes (10 nuevos) y ≥4 familias.

### Siguiente acción exacta

1. Commit M22.1 + diario.
2. Añadir recetas S2 del lote y actualizar `tests/test_s2_packages.py`;
   tests ligeros locales; push dispara `s2-package.yml` (x86_64+aarch64) y
   se registra run/binding reproducible.
3. P1 x86_64 AVD y aarch64 MicroVM para los artefactos publicados; solo
   entonces `verified: true` con binding.
4. M22.3/M22.4 desde flake publicado.

### P0.1 — mantenimiento Python/dpkg (sesión 31)

- **Implementado**: adaptador nativo `scripts/termux-nix-maint-compat.py`
  (py3compile/py3clean sobre `$PREFIX`, fachada dpkg/dpkg-query de solo
  lectura con errores explícitos y delegación a `*.pre-termux-nix`, sin DB
  dpkg ficticia); shims en `termux-nix-activate` con detección de errores
  enmascarados, registro `maintenance.log.tsv`, pendientes opcionales,
  migración M21 y reintento idempotente; `manager()` ignora la fachada;
  `switch_to_apt` restaura shims; `scripts/audit-maintenance.py` offline;
  empaquetado en bootstrap.
- **Pruebas**: 160 tests locales OK; `py_compile`/`bash -n` OK.
- **Siguiente**: P0.2 (cierre/conflictos y rollback perfil+prefijo) y P0.3
  (bootstrap prepare/rollback/exchange).

### P0.2 — resolución común de cierre S1/S2 (commit `a00fc50`)

- **Implementado**: `scripts/termux-nix-closure.py` (`verify`/`snapshot`)
  verifica dependencias Debian con planes previos, Conflicts/Breaks,
  múltiples versiones/procedencia/ABI del mismo paquete S1 y colisiones
  reales de ficheros/symlinks-a-dir en `$PREFIX` entre store paths; filtra
  S2 (`nix-support/termux-s2`). `termux-nix::verify_transaction`, hook de
  perfil y motor `termux-nix-activate` (Python y fallback bash) usan el
  mismo criterio; `pkg` no materializa roots S2 ni los añade al cierre S1;
  el hook verifica antes de activar y revierte perfil/generación si falla.
  El helper se empaqueta en bootstrap/init.
- **Pruebas**: 145 tests `test_m13_profile` + `test_activation` OK; nuevos
  casos de colisión con rollback, versión/ABI/procedencia, dependencia
  incumplida, S2 en perfil sin prefijo/cierre y no materialización S2.
- **Limitación**: shellcheck se valida en CI `lint`; sin store/NAR local
  completo para auditoría masiva.

### P0.3 — bootstrap seguro y recuperable (commit `0f6bdf8`)

- **Implementado** en `scripts/termux-nix-bootstrap`: staging con
  `mktemp -d` y trap de limpieza; rechazo de `DEST == PREFIX`, symlinks y
  destino existente; comprobación de espacio (`df -Pk`, reserva) antes de
  descargar/extraer; rechazo de fifos/dispositivos/sockets y retirada de
  setuid/setgid en staging; journal/estado 700 y journal/rescue 600/700;
  rescate generado sin `sed`; `mv` estable fuera de ambos prefijos con
  recuperación ante fallo/señal; si falla `verify_prefix`, revierte y solo
  marca `phase=reverted` si la reversión tuvo éxito, dejando el journal en
  el prefijo inactivo; `cmd_rollback` actualiza el journal en el prefijo
  nuevo inactivo y no contamina el prefijo APT; nuevo subcomando
  `cleanup --dest DIR --yes` que rechaza prefijo activo, HOME/su ancestro,
  `old_prefix` del journal (respaldo APT), rutas no-prefijo y symlinks.
- **Pruebas**: 62 tests `test_bootstrap_prefix` + `test_bootstrap_switch`
  OK (21 nuevos de P0.3); `bash -n` OK.
- **Siguiente**: P0.4 gate fresco CI (AVD x86_64 y MicroVM aarch64) con
  bootstrap firmado real y release correctiva `v0.3.1-m21`.

### Cierre de sesión 2026-12-22 — traspaso

- **Base Git**: `main` = `origin/main` = `9f63474`, árbol limpio; sin CI en
  curso ni en cola; `lint` `50983430733` success.
- **P0.4**: **no implementado**. Solo auditoría de infraestructura y diseño
  documentado en `docs/M22-AGENT-HANDOFF.md` (§4): HOME aislado, `pkg install
  hello` primero, mantenimiento Python/dpkg, update/upgrade/perfil/rollback,
  vuelta a APT con `termux-nix-bootstrap rollback --yes`, reinstalación
  fresca, controles negativos reales y MicroVM aarch64 con entorno base
  (sin `prepare-nix-rootfs.py`).
- **Release**: `v0.3.1-m21` sigue **sin publicar**; `v0.3.0-m21`,
  `v0.3.0-m21-rc2`, pins, snapshots y cachés intactos.
- **Traspaso**: `docs/M22-AGENT-HANDOFF.md` contiene estado Git/worktrees,
  completado vs abierto, decisiones, pruebas/RUN_ID, hallazgos, bloqueos,
  artefactos y próximos pasos ordenados.
- **Nuevas incidencias del teléfono físico**: llegarán en documento maestro
  complementario; no se abordan en este cierre.

### P0.A–P0.E y gate P0.4 (sesión 32, corte 2026-12-22)

- **P0.A (E2/E5):** `scripts/termux-nix-closure.py plan` resuelve proveedores
  S1 por identidad lógica (payload equivalente salvo `termux-deps`, versión/
  canal/ABI, Provides/Conflicts/Breaks, colisiones reales) antes de mutar el
  perfil. Hook de perfil y `pkg` (install/upgrade/reinstall/legacy) usan el
  mismo plan; un plan fallido no toca perfil. `tests/test_closure_plan.py`,
  `tests/test_m13_profile.py` (E2/E5 directo + hook + pkg).
- **P0.B (E3/E4):** `_flake_registry_write` reconstruye atómicamente registro
  desde estado (termux/templates, fuentes habilitadas válidas, entradas
  ajenas por ID exacto); `_repo_conf_render` escribe en ambos nix.conf la
  unión deduplicada de substituters (main intacto, require-sigs=true) y
  `ensure_flake_conf` + reconcile es idempotente. `pkg update` hace stage
  firmado completo de fuentes (catálogo↔flake↔lock) antes de main, commit con
  backup/journal/recover; fallo de firma/coherencia no mezcla generaciones.
  `tests/test_repo_config_tx.py`.
- **P0.C (E1/E6):** adaptador de mantenimiento con errores uniformes
  detectables (`termux-nix maint error:`), `-V`/`-f`/filter_public/py3clean por
  tag/dpkg façade (dirs/symlinks, glob, más campos), restauración de shims en
  rollback/deactivate y `PATH` de mantenimiento con shims primero;
  `tests/test_maint_parity.py`, `tests/test_activation.py`. Receta v3 opt-in
  (`scripts/termux-recipe-v3.py`) normaliza symlinks de `glibc-runner`/
  `ld.bfd`/`LICENSE` en artefactos nuevos sin tocar NAR v1/v2; propagada por
  converter/gen-flake/gen-batch/build-catalog/multirepo/repo-pilot;
  `tests/test_recipe_v3.py`.
- **P0.D (E7/P0.4):** `ci/android-fresh-p0.sh` (HOME aislado, sentinelas,
  bootstrap firmado, primera operación/mantenimiento Python, E1–E7, fuentes,
  glibc-runner, rollback APT/cleanup/reinstalación, controles negativos con
  motor real), modo `freshp0` en `android-emulator.yml` y workflow
  `p0-fresh-gate.yml` (AVD x86_64 4K + MicroVM aarch64 4K con Termux base
  real). `tests/test_p0_fresh_gate.py`.
- **P0.E:** `scripts/audit-fanout.py` + `docs/M22-P0E-IDENTITY.md` (causa E5,
  límites y opciones); sin rediseño de identidad en hotfix.
- **Pendiente al corte:** ejecutar gate fresco en CI contra artefactos
  publicados; publicar `v0.3.1-m21` requiere autorización/secret del
  propietario (no se toca latest hasta gates). M22.2/M22.3–M22.7 siguen en
  curso tras P0.

## Sesiones 34+ — implementación y evidencia M22.2–M22.6

### M22.2 — S2 reproducible multiarquitectura

- **Receta y bindings**: `s2/packages.json` amplía a 12 paquetes/≥4 familias
  (`ripgrep`, `zlib`, `liblzma`, `libbz2`, `libffi`, `libexpat`,
  `libandroid-support`, `brotli`, `pigz`, `zip`, `dos2unix`, `sl`). El
  esquema admite `bindings` por arquitectura con validación estricta; el
  builder conserva patchelf 0.19.3 fijado y dos builds independientes sin
  sustitución.
- **Publicación S2**: `s2-package.yml` construyó y publicó los 12 outputs en
  ambas arquitecturas; manifiestos `s2-cache` (x86_64/aarch64, 12 paths) con
  narinfos/NAR firmados en `nar-s2-*` y `s2-cache`. Evidencia de manifiestos
  usados: run de verificación `51113679923` (ambas arch: 12/12, `generated`
  2026-12-22T16:47:51Z/16:48:34Z, mismos store paths que el lote publicado).
- **P1 x86_64 AVD**: pre3 `51082134292` job AVD success; reejecución
  `51108728283` job AVD success; salida `RESULTADO: FAILS=0`, sin SKIP.
- **Legacy zlib 1.3.2**: workflow `m22-legacy-zlib.yml` `51065099055`
  success; Release `m22-fixtures` con bundles inmutables x86/aarch64
  verificados reproducibles dos veces; NARs servidos en la cache principal.
  Permite dos versiones S2 coexistiendo (1.4 y 1.3.2) en perfiles/proyectos
  separados; evidencia en `docs/evidence/m22/legacy-zlib-51065099055/`.
- **P1 aarch64 MicroVM**: primer intento pre3 `51082134292` falló en el swap
  por el workaround TR-007 del banco ( `/system` dentro del prefijo);
  corregido en CI materializando `/system` real fuera del prefijo y copiando
  los shims del runtime al prefijo nuevo. El siguiente intento
  `51128294974` ya pasó instalación firmada, swap y los 12 paquetes S2
  (identidad, eval, build, ELF, firma, clasificación y cierre); falló solo
  el test C de bibliotecas porque Nix 2.36 abre un PTY para builds locales y
  el MicroVM sin `--pty` no tenía `/dev/pts`. Corregido usando `--pty` en el
  MicroVM de P1/M22.3, normalizando CR del log y validando `/dev/ptmx` con
  el smoke `51156613585` (PASS). El rerun final de P1 pre3 es
  `51156341636`.
- **Revisión adversarial** (subagente DeepSeek): encontró y se corrigieron
  recuperación de swap en `moving_b`/`moving_bak`, `hashInput` vacío
  fail-open en `gen-flake.py`, `cleanup_stable_mv` sin `rm`, cobertura
  simétrica de libs del prefijo, JSON de retención y shims de runtime. Tests
  de regresión añadidos (incl. recuperación por señal y hashInput S2).

### M22.3 / M22.4 — declarativo, termuxpkgs y externo

- `scripts/termux-nix-env.py` (`termux-nix env plan|apply|diff|rollback|show|run|list`)
  empaquetado en bootstrap; perfiles aislados bajo
  `$NIX_ROOT/var/nix/profiles/declarative/`, historial/rollback, locks y GC
  roots.
- Agregador multiarch expone `lib.termuxpkgsBySystem` por sistema; ejemplos
  `examples/m22/{declarative-a,declarative-b,external-cjson}` con locks
  portables contra snapshot inmutable y fixture legacy. `external-cjson`
  fija cJSON 1.7.18 con sha256 corregido (`3aa80684…9f5ee5`).
- Gate `ci/android-m22-declarative.sh`: AVD x86_64 debug pre3
  `51091156902` **63 PASS / 0 FAIL / 0 SKIP**, `RESULTADO: FAILS=0`
  (evidencia `docs/evidence/m22/m22decl-x86_64-pre3-51091156902.log`);
  MicroVM aarch64 final y AVD final se reportan al cierre.

### M22.5 — benchmark, retención y publicación incremental

- Benchmark protocolo 4 intentos/3 repeticiones válidas; baseline M21
  `51074595862` success con 3 valid reps (intentos 2–4; intento 1 falló por
  E2 conocido en baseline M21); 22 operaciones comparables, fixtures de
  upgrade/rollback omitidos honestamente. Evidencia
  `docs/evidence/m22/bench-baseline-m21-51074595862.{log,json}`.
- Auditoría de retención `m22-retention.yml`: primer intento falló por
  doble causa (descarga de índice ausente y stdout humano mezclado con JSON);
  corregido `--json-out` puro y descarga que registra 404 como índice
  histórico ausente sin emitir plan inseguro. Run `51110957063` success:
  25 snapshots x86_64 / 23 aarch64 retenidos (4/2 pinneados), 12955 NAR
  alcanzables, 0 faltantes, 5 índices históricos aarch64 no descargados
  documentados, `orphans_complete=false` y **deleted=0**; no se borró nada.
- `publish` Pages y `s2-package` publican caché incremental; se corrigen
  reutilización de flake base con deps históricas (`gen-flake` fail-closed
  para S2) y reintentos de upload/release.

### M22.6 — Pacman y 16 KiB

- `m22-pacman.yml` run `51067615941` success en ambas arquitecturas:
  10 fuentes verificadas por índice firmado; diferencia real única
  `wireshark-qt`; importación selectiva y metadatos comprobados. Build
  funcional/instalación de `wireshark-qt` queda **BLOQUEADO** por coste/
  tamaño y falta de slice Pacman exclusivo pequeño (informe
  `docs/M22-PACMAN-16K-REPORT.md`).
- 16 KiB sigue **NO VERIFICADO**: evidencia de kernel BUG en emulación
  `page_shift=14` (`docs/evidence/16k/`, `docs/16K-EMULATOR.md`); APK oficial
  v0.118.3 y hardware aarch64 16 KiB pendientes upstream. No bloquea 4 KiB.

### Cierre M22 (sesión 34–38, corte 2026-12-23)

- **Candidato:** `v0.4.0-m22-rc2` pre-release (latest sigue `v0.3.0-m21`),
  bootstraps firmados `9df00a22…4202` (x86_64) y `6ead1ff8…f8c3`
  (aarch64); snapshots finales x86_64 `a855aa85…e181f3`, aarch64
  `8f68ad80…b052e2`, agregador `95c626f9…21984b0`; manifiesto/pin
  `51310187220` verificados; retención dry-run `51213566263` `deleted=0`;
  `remote-flake` `51213561459` `FAILS=0 SKIPS=0`.
- **AVD x86_64 4 KiB:** P0 `51310237420` 95 PASS/0 SKIP; migración 31
  PASS/1 SKIP honesto; P1 `51326886033` 113 PASS/0 SKIP; declarativo
  `51326194694` 63 PASS/0 SKIP (2 reintentos `AVISO-NIX2176`).
- **MicroVM aarch64 4 KiB:** P0 FAIL 7 (87 PASS/0 SKIP, `exit_code=7`, SELinux enforcing, sin timeout; `51310237420`): `pkg install vim neovim git ripgrep` falló por timeout de 10 s del NAR `termux-tree-sitter-0.27.3-aarch64` (caché deshabilitada 60 s), con cascada en `vim/nvim/git/rg`, `pkg remove vim` y coexistencia Bionic; causa `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` (líneas 2534–2536; CLI vence a `NIX_CONFIG`), no `NixOS/nix#2176`; evidencia `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`; ver §7.5; P1 `51326886033` 109
  PASS/0 SKIP (1 reintento `AVISO-NIX2176`); declarativo `51326208447` 59
  PASS/0 SKIP (4 reintentos `AVISO-NIX2176`); evidencia en
  `docs/evidence/m22/final/`. Causa raíz del cuello de botella medida y
  corregida en main post-rc1 (`120801e`): `check_links` hacía un `readlink`
  externo por enlace (~80 min/gate; P0 dos veces); `find -lname` reduce
  10 000 enlaces de 12.46 s a 0.35 s en host; prefetch fail-closed de
  bootstrap en `/system`, sin doble descarga y 8 GiB en jobs M22
  (`829bb51`, `256fc2d`, `52a2610`).
- **Causa raíz `signal 9` (`NixOS/nix#2176`):** diagnóstico `51323546503`
  con `nix build -vvvv` descartó OOM/timeouts con 8 GiB y 5,6 GB libres:
  Nix 2.36 manda SIGKILL tras el EOF prematuro de coreutils en builders
  `bash -c` de toolchain. Mitigación de harness `1d0752d` (reintento
  acotado/registrado solo para `termuxpkgs-(sysroot|resource-dir|cc-wrapper)`;
  parsers P1 anclados en `426b33f`). Fix de producto (`exit $?` en
  `mkToolchainDerivation`) archivado en
  `docs/patches/nix2176-mktoolchain-exit.patch` para el próximo
  snapshot/bootstrap; no está en bytes rc2.
- **Límites:** B6 físico desconectado; 16 KiB sin PASS; Pacman
  `wireshark-qt` BLOQUEADO; B13/B14; B2; benchmark rc2 comparativo
  `51310382598` con 0/22 regresiones >15% (rc1 `51202273947` histórico con
  18/22 >15%); fixtures upgrade/rollback omitidas honestamente. Promoción
  estable solo con autorización explícita y revalidación de bytes; teléfono
  físico, 16 KiB real y hosting de NAR siguen fuera de este cierre.

### Cierre RC3 (sesión 39–40, corte 2026-12-23/24)

- **Candidato:** `v0.4.0-m22-rc3` pre-release (latest `v0.3.0-m21`),
  bootstraps `e4ac1178…6de`/`43e5c4f8…33`, manifiesto/pin `51407683797`,
  snapshots `faec40c8…`/`9967d7e2…` y agregador `2ddc4c83…` en
  `catalog-snapshots-2` (B13/B14), Pages `51407677781`.
- **Cambios:** descargas configurables sin overrides CLI (defaults
  60/300/5/0, precedencia `NIX_CONFIG`/usuario, clasificación y rollback),
  parche `exit $?` #2176 integrado (`termuxpkgs 523ae931…`), gates sin
  reintentos harness por defecto, P0 valida defaults sin `NIX_CONFIG` y
  fixture E5, publicación/retención/candidato/Pages/remote-flake/auditoría
  con `release` por snapshot, `cache-reachability` con `release`.
- **Gates:** P0 AVD 97/0 + migración 31/1 SKIP (`51409466724`); P1 AVD
  113/0 (`51409483154`) y MicroVM 109/0; declarativo AVD 63/0 y MicroVM
  59/0 (`51445981195`); benchmark 0/22 regresiones >15% (`51409500793`);
  flake remoto `FAILS=0 SKIPS=0` (`51409507489`); retención `deleted=0`
  (`51409519369`); P0 MicroVM 97 PASS / 0 SKIP (`51504552199`, `exit_code=0`, SELinux enforcing, sin timeout, sin reintentos #2176; rootfs 6 GiB y `--pty`, `max_rss_kb=4491420`). Fallos de iteración rc3
  conservados en `-FAIL.*`: P0 MicroVM `51409466724` (sin `--pty`),
  `51445974855` (rootfs 3072 MB lleno), declarativo `51409492938`
  (`flake.nix` con agregador rc2).
- **Límites:** B6 desconectado, B22 16 KiB NO VERIFICADO, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 abiertos, B2 sandbox off; AVD/MicroVM
  no son teléfono. Promoción a `v0.4.0-m22` solo con autorización explícita.
  Informe: `docs/M22-RC3-REPORT.md`.

### Promoción estable M22 (2026-12-24)

- `v0.4.0-m22-rc3` promovida a estable **`v0.4.0-m22`** con autorización
  explícita, sin rebuild: workflow `51550949781` (release vacío creado por
  token de usuario tras 403 del token de Actions en `51550795899`), 11
  assets idénticos verificados, tag en `78403d953b1a`; pin
  `pins/termux-nix-v0.4.0-m22.json`, notas
  `docs/releases/v0.4.0-m22.md`, `site/data.json` con release `v0.4.0-m22`.
  `releases/latest=v0.4.0-m22`; rc3 y anteriores conservados; límites
  B6/B22/Pacman/B13-B14/B2 sin cambios.
