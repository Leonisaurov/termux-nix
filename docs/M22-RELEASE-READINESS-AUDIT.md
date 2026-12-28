# M22 — auditoría final de release readiness (2026-12-24)

Corte: `c94def6` (árbol limpio antes de este informe). Base estable
preservada: **`v0.3.0-m21`** (`releases/latest`). Candidato inmutable:
**`v0.4.0-m22-rc3`** (pre-release, `isPrerelease=true`, `latest=false`).
Esta auditoría **no** reconstruyó artefactos, no reescribió tags/pins/bytes
y no promovió nada a estable en su ejecución inicial. **Actualización
2026-12-24:** con autorización explícita posterior, `v0.4.0-m22-rc3` fue
promovida a estable **`v0.4.0-m22`** con 11 assets idénticos, tag en
`78403d953b1a`, pin `pins/termux-nix-v0.4.0-m22.json`, workflow
`51550949781` y `releases/latest=v0.4.0-m22`; ver
`docs/releases/v0.4.0-m22.md` y
`docs/evidence/m22/final/stable-v0.4.0-m22.json`. Reutiliza la evidencia de
`docs/M22-RC3-REPORT.md` y añade verificaciones locales rápidas y la
reconstrucción de tiempos desde Git y GitHub Actions.

## 1. Resumen ejecutivo

- **Recomendación:** `v0.4.0-m22-rc3` está listo para promoción a
  `v0.4.0-m22` **solo con autorización explícita** y dentro del alcance
  documentado **4 KiB**; no hay bloqueadores técnicos nuevos para ese alcance.
- **Sin bloqueadores nuevos (`BLOCKER`)** para el producto. Los límites
  históricos B6 (teléfono físico), B22 (16 KiB), Pacman `wireshark-qt`,
  B13/B14 (hosting/API) y B2 (sandbox) siguen documentados y no se rebajan.
- **Criptografía y distribución verificadas en local:** firmas Ed25519 de
  bootstraps rc3, manifiesto/pin, snapshots/agregador validan con
  `keys/catalog-metadata.pub.pem`; `candidate-manifest.py verify` da
  `ok=true` (10 fuentes, `not_stable=true`, main `faec40c8…`/`9967d7e2…`);
  Pages sirve los mismos snapshots y agregador; `releases/latest` sigue
  `v0.3.0-m21`.
- **Hallazgo operativo no bloqueante:** el run programado de `repo-sync`
  `51324933075` falló en el plan por una dependencia cruzada de
  `termux-tur/libllvm-classic-flang` marcada broken en modo parcial. No afecta
  a los bytes ni a la instalación de rc3; se clasifica `POST-RELEASE` con
  causa y acción mínima abajo.
- **Eficiencia:** el cierre RC3 consumió **18 h 08 min** desde el commit de
  cierre rc2 hasta el lint final; **8 h 56 min** fueron intentos P0 MicroVM
  fallidos por requisitos de harness (no por el producto), dentro de
  12 h 34 min de intentos P0 secuenciales.

## 2. Objetivos M22 frente a lo realmente completado

| Objetivo M22 | Estado | Evidencia / matiz |
|---|---|---|
| M22.0 auditoría y baseline | Completado | `docs/M22-ROADMAP.md`, baseline `c6f2935`. |
| M22.1 reverificación 404/410, transición atómica y sync rolling | Parcial (fix cross-source probado localmente; schedule aún no repetido) | Implementación y tests; `repo-sync` dispatch/schedule reales verdes `50964995825`, `51052971627`; el schedule `51324933075` falló por paquete cross-source de TUR. Resolución local `POST-RELEASE-001`; ver §5.3 y `docs/evidence/post-release-ledger.md`. |
| M22.2 S2 ≥8 paquetes, ≥4 familias, ambas arquitecturas 4 KiB, binding y P1 | Completado | 12 paquetes `verified-s2` x86_64/aarch64; P1 rc3 AVD 113 PASS/0 SKIP y MicroVM 109/0 (`51409483154`); builds reproducibles. |
| M22.3 flakes declarativos (lock, dos versiones S2, update selectivo, rollback/GC) | Completado | rc3 declarativo AVD 63/0 y MicroVM 59/0 (`51445981195`); `nix flake init/new`, `nix develop/run`, `termux-nix env`, GC/rollback. |
| M22.4 termuxpkgs y compatibilidad externa desde flake publicado, aarch64 | Completado en el alcance declarado | rc3 declarativo en AVD/MicroVM: `termuxpkgs 523ae931…`, plantillas `default`/`cxx`/`python`, proyecto externo cJSON. Matriz completa M15 de 10 plantillas: evidencia histórica m19 AVD; no se relanzó entera en rc3 (§4). |
| M22.5 benchmark, retención/pins sin borrado, publicación | Completado (con límites) | Benchmark rc3 `BENCH FAILS=0`, 0/22 regresiones >15% (`51409500793`); retención dry-run `deleted=0`, 50 snapshots/12 963 NAR/0 faltantes (`51409519369`); B13/B14 abiertos. |
| M22.6 Pacman acotado y 16 KiB | Parcial / bloqueado documentado | Comparación e importación selectiva firmadas `51067615941`; `wireshark-qt` sin build/instalación ni ejecución Pacman; 16 KiB **NO VERIFICADO** (B22). |
| M22.7 candidato, matriz y release | Completado | rc1/rc2 históricos inmutables; rc3 pre-release firmado con todos los gates alcanzables verdes; promoción estable pendiente de autorización. |

## 3. Capacidades verificadas y evidencia

- **P0/E1–E7 e instalación/upgrade/rollback:** AVD x86_64 97 PASS/0 SKIP
  (`51409466724`); migración M21→rc3 31 PASS/1 SKIP honesto; MicroVM aarch64
  4 KiB SELinux enforcing 97 PASS/0 SKIP (`51504552199`, `exit_code=0`, sin
  reintentos #2176); incluye defaults 60/300/5/0 sin `NIX_CONFIG`,
  E2/E5, glibc/grun/ld.bfd/gencat, GC, SIGKILL y rollback/reinstalación.
- **S2 y declarativo:** P1 12/12 en AVD/MicroVM; declarativo 63/59 PASS con
  `nix flake init`/`new`, dos versiones zlib S2, cJSON externo, `nix
  develop/run/shell`, env apply/rollback/GC.
- **Benchmark:** 4 intentos válidos/3 seleccionados, 22 ops comparables,
  0/22 regresiones >15% vs baseline M21; activación −92.9..−93.6%; fixtures
  upgrade/rollback omitidos honestamente (igual que baseline).
- **Integridad criptográfica (verificada de nuevo en esta auditoría):**
  `openssl pkeyutl -verify` OK para `bootstrap-{x86_64,aarch64}.tar.gz.json`,
  `candidate-v0.4.0-m22-rc3.json`, `pin-termux-nix-v0.4.0-m22-rc3.json` y
  `termux-multiarch-latest.json`; sha256 declarados en `.sha256` coinciden con
  los manifiestos; `termux-nix-bootstrap` archivado coincide byte a byte con
  `scripts/termux-nix-bootstrap`; `candidate-manifest.py verify` (con pin y
  pubkey) `ok=true`.
- **Suite local:** en `c94def6` la suite completa
  `python3 -m unittest discover -s tests -q` terminó **RC=0**; en esta
  auditoría 67 tests focalizados (`test_download_policy`,
  `test_cache_reachability`, `test_retention_audit`, `test_remote_flake`,
  `test_native_ux`) **OK**; lint `51537772578` verde sobre `c94def6`.

## 4. UX M20/M21 — qué evidencia cubre cada flujo

| Flujo | Evidencia existente | Hueco honesto |
|---|---|---|
| `nix flake init/new` y plantillas | rc3 declarativo AVD/MicroVM: `init`/`new -t termux#default` y build/run de `cxx`/`python`; CI histórico `flake-commands`; m19 AVD `mode=m15` `50244989868` validó las 10 plantillas (C/C++/Autotools/CMake/Meson/Python/Rust/Go/Node/Java 21/17). | La matriz completa de 10 plantillas no se relanzó sobre rc3; sí lo hicieron `default/cxx/python` y el toolchain S2 P1 en ambas arquitecturas. |
| `nix develop` / `nix run` / `nix shell` | rc3 declarativo AVD/MicroVM (`nix develop proyectoA`, `nix run path:proyectoA#demo`, `nix shell …hello`) y P0 `nix shell/run termux#hello`; m19 `mode=m15` `nix develop` no interactivo y `print-dev-env`. | Ninguno relevante; telemetría física aarch64 pendiente (B6). |
| Perfil add/remove/rollback | rc3 P0: `nix profile add` (fish/vim/glibc), `pkg rollback`, `nix profile upgrade --all`, perfil alterno aislado; m19 full `50247576991`: `nix profile remove`, `nix profile rollback`, rollback adicional, upgrade/rollback compartido; tests `test_m13_profile`/`test_activation`/`test_bootstrap_switch`. | `nix profile remove` no se reejecutó en el gate rc3; cubierto por tests locales y evidencia m19. |
| Búsqueda e instalación | rc3 P0 `nix search termux hello` y `pkg install hello/ripgrep/vim/neovim/git`; M21/S2 y M20 publicados; `pkg search` cubierto por tests unitarios (`test_pkg_frontend`, `pkg search` en `scripts/termux-nix`). | `pkg search` no tiene línea propia en log AVD rc3; es comando local de catálogo y la suite completa está verde. |
| `doctor` / `reconcile` | M20 migración real m19→m20 AVD `50466827062`: doctor detecta, reconcile migra `flake.nix` con backup, conserva lock y es idempotente; tests `test_native_ux` verdes ahora. | No se añadió gate AVD específico en rc3; el código de diagnóstico está cubierto por tests locales y P0 conserva config/registro. |
| Reparación de symlinks colgantes | M20 `50466827062`: `reconcile` repara `view`/`ex`/alternatives y Vim vuelve a ejecutar; `test_native_ux` doctor/reconcile; `test_activation` colisiones/rollback. | Sin reejecución AVD en rc3 de la reparación de alternatives; sin defecto nuevo observado. |
| Preservación de configuración | rc3 P0 AVD/MicroVM: HOME/config preservados tras bootstrap, defaults sin `NIX_CONFIG`, rollback/cleanup/reinstalación; M20 `50466827062`: nix.conf personalizado/max-jobs/modos conservados y `doctor --no-scan-home` sano. | Ninguno relevante. |
| Upgrade y recuperación de fallos | rc3 P0 `pkg update/upgrade`, `nix profile upgrade --all`, SIGKILL/rollback; migración real M21→rc3; P1/declarativo/benchmark; M20 upgrade real de gestor por `pkg upgrade termux-nix`. | Fixtures de upgrade/rollback del benchmark siguen omitidos honestamente. |

## 5. Regresiones históricas investigadas

### 5.1 Pacman, `pacman -Syu` y `wireshark-qt`

- **No existe evidencia en el repositorio** de un incidente ejecutado de
  `pacman -Syu` con resolución de dependencias de `openssl`/`coreutils`:
  `grep -R` de `Syu`/equivalentes no encuentra registros, y M21/M22 nunca
  ejecutaron Pacman en dispositivo (`termux-pacman-*` tienen `sync=false`,
  `usable_on_device=false` en `sources/repos.json` y
  `docs/M21-SOURCES.md`). Por tanto no se puede confirmar ni atribuir causa;
  si existe un caso upstream debe aportarse log para investigarlo aparte.
- **`wireshark-qt` es independiente:** es el único paquete genuinamente
  ausente de la unión APT/Pacman en ambas arquitecturas; la importación
  selectiva (`m22-pacman.yml` `51067615941`) reutiliza 26 referencias del
  catálogo APT. Sus 26 dependencias directas en `import-missing-*.json` no
  incluyen `openssl` ni `coreutils`. El bloqueo es de coste/tamaño y ausencia
  de un slice Pacman pequeño exclusivo; no se construyó ni instaló.
- **Hallazgo relacionado pero distinto (APT/TUR, no Pacman):** el aislamiento
  hash-pinned de `openssl`/`openssl-static`/`openssl-tool` 1:3.5.2 aarch64 en
  `sources/pilots.json` corresponde a .deb 404 de TUR (y `coreutils` es
  `rebuild-required` S2), no a una fallo de resolución Pacman. No se
  modificaron paquetes del sistema.

### 5.2 Cambio atómico y rollback / integridad de filesystem

- **Bóveda atómica:** el motor principal (helper Python embebido en
  `scripts/termux-nix-activate`) reemplaza symlinks con `os.replace` sobre un
  temporal, y registra write-ahead antes de mutar; el rollback restaura
  enlaces/directorios/backups desde journal (`test_activation`: relink,
  colisión con `--on-collision keep|replace`, rollback de symlink a
  directorio, SIGKILL en fases, materialización/desmaterialización con
  contenido de usuario preservado).
- **Permisos/propiedad:** los respaldos usan `cp -a`/`mv`/`cp -p`; en Android
  Termux todo pertenece al UID de la app (no hay `chown` ni root). El
  bootstrap extrae con `tar -p --hard-dereference` y elimina setuid/setgid.
  Los conffiles se copian desde store 0444 y se hacen `u+w` deliberadamente
  (semántica dpkg); el usuario conserva sus cambios. No se encontró un
  defecto probado de cambio de permisos/propiedad; sigue siendo un invariante
  verificado por tests y no una auditoría de sistema de archivos completo.
- **Ficheros bajo `$PREFIX` y Pacman:** colisiones con archivos existentes
  **fallan por defecto**; `keep` conserva; `replace` respalda el original
  entero (copia `cp -a`) antes de mutar y solo lo restaura en rollback;
  `$PREFIX/var`, `$NIX_ROOT` y `bin/pkg` están protegidos; los directorios
  symlink del store se materializan solo cuando el path los atraviesa y su
  contenido de usuario se desvía/restaura. La integración real sobre un
  prefijo Pacman físico no se ejecutó (B6): es un límite de evidencia, no un
  defecto observado.
- **Hallazgo no bloqueante ya documentado:** `pkg_install_legacy` no invoca
  sugerencia de `rollback_profile_to` tras fallo de `nix-env -i` (el perfil
  no cambia porque `nix-env` falla antes); queda `POST-RELEASE`.

### 5.3 Otros hallazgos operativos

- **`repo-sync` programado `51324933075` (2026-12-23T11:49Z, commit
  `1d0752d`): failure.** El job `plan` del gate `tur-on-device` x86_64 falló:
  `repo-pilot: termux-tur: paquete 'libllvm-classic-flang' broken:
  dependencia ausente en repos permitidos`. Causa: en modo `--partial`,
  `repo-pilot.py` excluye paquetes broken y su cierre inverso solo para la
  fuente objetivo (`termux-tur-on-device`), no para fuentes cruzadas
  (`termux-tur`) alcanzadas por `repo_deps`; el paquete roto upstream
  (requiere `binutils-is-llvm` fuera de fuentes permitidas) aborta el plan.
  `scripts/repo-pilot.py` no cambió después de `1d0752d` hasta `c94def6`, así
  que el riesgo persiste en el próximo schedule; no se relanzó en esta
  auditoría (no afecta al producto instalado ni a rc3). Clasificación
  `POST-RELEASE`; siguiente acción mínima: aislar el cierre inverso cross-source
  de paquetes broken en `--partial` (o excluir explícitamente la entrada
  upstream con fixture) y añadir test de regresión.
- **Resolución local `POST-RELEASE-001` (base `0e6b689`, 2026-12-28):**
  `scripts/repo-pilot.py` ahora recorre el cierre de cada semilla en modo
  `--partial` y excluye solo semillas que alcanzan una dependencia broken en
  otra fuente (también a través de intermediarios); las semillas sanas siguen
  planificándose. El cierre exportado no contiene la dependencia rota y las
  rutas inválidas restantes conservan el rechazo fail-closed. Fixture sintético
  root → `termux-x11/xapp-wrapper` → broken `termux-x11/xapp`; negativa strict
  y positiva partial verificadas por `python3 -m unittest tests.test_repo_pilot
  -v` (**28 OK**), incluyendo invocación real `repo-pilot.py plan --partial
  --json`. No se ejecutó `repo-sync` ni se publicaron catálogos. El siguiente
  paso es observar el próximo schedule ordinario; no relanzar ni despachar
  `repo-sync` desde esta auditoría.
- **Canal rolling de Pages vs release estable:** `cache/<arch>/snapshot.json`
  es el canal firmado vigente y ya sirve los snapshots rc3
  `faec40c8…`/`9967d7e2…` aunque `releases/latest` siga `v0.3.0-m21`. Esto es
  el diseño de catálogo continuo existente, no una promoción de tag; la
  migración real M21→rc3 sobre Pages oficial (`51409466724`) pasó. No se
  tocaron tags ni `latest`; si en el futuro se quiere congelar el canal para
  estables, es una decisión de producto aparte.

## 6. Distribución e infraestructura

- **Proveniencia firmada:** verificada localmente (firmas, sha256, tamaños,
  script bootstrap); `termux-nix 803.78403d953b1a` y `termuxpkgs 523ae931…`
  coherentes en manifiestos y reporte.
- **Snapshots/agregador/Pages:** x86_64 `faec40c8…`, aarch64 `9967d7e2…`,
  agregador `2ddc4c83…`; HTTP 200/206 en Pages y Release; `remote-flake`
  `51409507489` `FAILS=0 SKIPS=0`; `candidate-manifest.py verify` OK.
- **NARs y API (B13/B14):** alojados como assets de Releases de GitHub con
  narinfos en Pages; `catalog-snapshots-2` resuelve el tope de 1000 assets de
  `catalog-snapshots` para snapshots nuevos y pins. Implicación práctica:
  publicado y verificable hoy, pero sin servidor propio de NAR, sin garantía
  de archivo permanente de GitHub Releases y sin GC físico automático de
  7 799 huérfanos candidatos (`deleted=0`). B13/B14 permanecen `ACCEPTED
  LIMITATION`; cualquier exportación/GC física futura debe ser explícita y
  preserve pins/históricos.
- **Retención:** run `51409519369`: 50 snapshots retenidos (x86_64 26,
  aarch64 24), 12 963 NAR alcanzables, 0 faltantes, 12 961 compartidos,
  `orphans_complete=true`, `deleted=0`; pins de M21/rc2 presentes. El publish
  rc3 retiró solo metadatos de 2 snapshots antiguos no pinneados fuera de
  ventana (`709453f2…`, `2e9553ba…`), con diff archivado; no tocó NAR
  históricos ni releases inmutables.
- **Descargas y rollback:** defaults 60/300/5/0 + http2=false/http-connections=2
  solo cuando faltan; `NIX_CONFIG`/CLI/usuario prevalecen; clasificación de
  firma/integridad, HTTP 4xx, 5xx/429, stalled, conexión/DNS;
  `test_download_policy` y P0 fresco verdes (incluye manifiesto/firma
  alterados rechazados y rollback de generación). `require-sigs=true` y
  clave de confianza verificados en P0 y remote-flake.

## 7. Compatibilidad Android (claims separados)

| Entorno | Claim permitido | Evidencia |
|---|---|---|
| AVD x86_64, 4 KiB | Funcional y validado para rc3 | P0 97/0, migración 31/1 SKIP, P1 113/0, declarativo 63/0, benchmark 0/22 >15%; `51409466724`, `51409483154`, `51445981195`, `51409500793`. |
| MicroVM aarch64, 4 KiB, SELinux enforcing | Funcional en emulador Linux 6.6 con SELinux enforcing/TCG; **no** teléfono | P0 97/0 `51504552199`, P1 109/0 y declarativo 59/0 `51445981195`; seccomp perfil android13-app-target28-aarch64; sin reintentos #2176. |
| Teléfono físico Android ARM64 | **No validado para rc3**; última validación física real m18 (matriz M13 63 PASS/1 SKIP, benchmark y sonda syscall) | B6 desconectado a propósito; AVD/MicroVM no sustituyen el teléfono. |
| Android 16 KiB | **NO VERIFICADO**; no declarar compatible | B22: BUG kernel emulado `vma_expand`/`maple_tree`, APK oficial v0.118.3 incompatible, sin hardware aarch64 16 KiB; no bloquea 4 KiB. |

## 8. Funcionalidad de usuario y resultados de regresión

- Instalación fresca firmada, primera operación `pkg install hello`,
  mantenimiento Python/dpkg nativo, `pkg update/upgrade`, perfiles Nix y
  rollback: PASS en AVD y MicroVM rc3.
- S2 12 paquetes en ambas arquitecturas, binding exacto y P1 real; declarativo
  con dos versiones coexistentes, cJSON externo, `env` y GC: PASS.
- Rendimiento: sin regresiones >15% en 22 operaciones; mejoras de activación
  −92.9..−93.6%, GC −22.7%, perfil add −16.4%; `s2_ripgrep_build_run` +11.0%
  (dentro del umbral). No se ejecutó benchmark en MicroVM TCG (no comparable)
  ni en teléfono (B6).
- M20/M21 UX: evidencias m19/m20 y rc3 listadas en §4; único hueco residual
  es la matriz completa de plantillas M15 sin relanzar en rc3 y
  `pkg profile remove`/`pkg search` sin línea nueva rc3, cubiertos por suite
  local y evidencia histórica.

## 9. Clasificación final de issues y promoción

| Issue | Clasificación | Motivo / siguiente paso |
|---|---|---|
| B6 teléfono físico rc3 sin validar | `ACCEPTED LIMITATION` | Hardware desconectado; AVD/MicroVM son matriz equivalente; reconectar y ejecutar `dev/device-validate-m13.sh` al disponible. |
| B22 16 KiB / APK oficial | `ACCEPTED LIMITATION` | Bloqueo upstream/kernel emulado; no bloquea 4 KiB. |
| Pacman `wireshark-qt` | `ACCEPTED LIMITATION` | Metadata/importación verificadas; build funcional requiere presupuesto/slice pequeño. |
| B13/B14 hosting/API NAR | `ACCEPTED LIMITATION` | Workaround `catalog-snapshots-2` operativo; sin hosting propio/archivo garantizado/GC física. |
| B2 sandbox Nix | `ACCEPTED LIMITATION` | Sin user namespaces en Termux/Android; `sandbox=false` documentado. |
| `POST-RELEASE-001` `repo-sync` schedule `51324933075` fallo plan cross-source | **FIX LOCAL; CI PENDIENTE** | `repo-pilot --partial` y regresión sintética pasan; sin cambios a releases/catálogos. Siguiente: observar el próximo schedule ordinario antes de un drenaje TUR on-device. |
| `pkg_install_legacy` mensaje rollback, `nix_tool_diag` nombre predecible, `notes` “Candidato M21” heredado | `POST-RELEASE` | Hardening/documentación sin cambiar bytes rc3. |
| Matriz M15 10 plantillas no relanzada completa en rc3 | `POST-RELEASE` | Evidencia histórica m19 + rc3 cxx/python/S2 P1 verdes; opcional revalidar en próxima campaña. |
| Incidente reportado `pacman -Syu` openssl/coreutils | `POST-RELEASE` (sin evidencia) | No existe en el repo; aportar log de dispositivo para investigar; independiente de `wireshark-qt`. |
| NixOS/nix#2176 `Signal 9` en builders | `RESOLVED` | `exit $?` integrado en rc3; gates rc3 sin reintentos harness (`ALLOW_NIX2176_RETRY` solo diagnóstico). |
| Overrides de descarga/timeouts y clasificación de fallos | `RESOLVED` | Defaults respetando usuario/NIX_CONFIG; tests + P0 fresco. |
| Agregador rc2 obsoleto en `examples/m22` | `RESOLVED` | `flake.nix` y lock fijados a S2 `2ddc4c83…`; test anti-deriva; declarativo rc3 verde. |
| Fallos P0 MicroVM `--pty`/rootfs/`gencat` | `RESOLVED` | Corregidos en `7062dd5`/`3a208c3`/`0f6be35`; `---FAIL.*` históricos conservados; P0 rc3 97/0. |
| Integridad criptográfica y retención sin borrado | `RESOLVED` | Firmas/sha256 verificadas de nuevo; retención `deleted=0`; pins intactos. |

**Promoción recomendada:** promover `v0.4.0-m22-rc3` a `v0.4.0-m22` estable
solo bajo autorización explícita del autor, copiando/retaggeando los bytes
verificados sin modificar rc3, sin tocar rc1/rc2/M21 y manteniendo
`releases/latest` en `v0.3.0-m21` hasta esa orden. No se requieren cambios de
código adicionales para el alcance 4 KiB; los ítems `POST-RELEASE` no
bloquean la promoción, pero deben quedar visibles.

## 10. Informe de eficiencia (reconstrucción con evidencia)

Metodología: timestamps UTC de commits (`git log`) y de GitHub Actions
(`created_at`/`updated_at`/jobs). Las duraciones son reales; el desglose de
“trabajo activo” frente a espera no siempre es distinguible, por lo que se
etiqueta como intervalo transcurrido cuando corresponde.

### Ventana global

- **M22 completo:** 2026-12-22T04:25:29Z (primer commit M22, `261cc90`) a
  2026-12-24T07:44:13Z (lint final rc3): **51 h 18 min 44 s** (~2 días).
  En la fase previa a RC3 (hasta el cierre rc2 `254c9b1`,
  2026-12-23T13:35:57Z) se registraron **298 workflow runs** (200 success,
  **80 failure**, 18 cancelled) en GitHub Actions; incluye iteraciones
  rc1/rc2, ajustes de MicroVM/AVD, diagnóstico #2176 y publicación.
- **Cierre RC3:** 2026-12-23T13:35:57Z → 2026-12-24T07:44:13Z = **18 h 08 min
  16 s**. Si se mide desde el primer push de código rc3 (`625e600`,
  17:51:24Z): **13 h 52 min 49 s**. En esa ventana: 39 runs (30 success,
  6 failure, 3 cancelled; los 3 cancelled son duplicados de bootstrap/publish
  por concurrencia y los 2 lint failure de `625e600` se corrigieron en
  `0580ff4`).

### Desglose RC3

| Fase | Ventana UTC | Duración | Notas |
|---|---|---:|---|
| Implementación + auditorías adversariales (hasta primer push rc3) | 13:35:57–17:51:24 | **4 h 15 min 27 s** | Incluye hueco desde cierre rc2; commits `625e600`/`0580ff4`/`78403d9`; sin CI en ese intervalo. |
| Publicación de artefactos (bootstraps, snapshots, Pages, candidate/pin) | 17:51:24–18:40:31 | **49 min 07 s** | 2× bootstrap, 2× publish, Pages, candidate; 2 lint failure corregidos; límite de API por `gh run watch` masivo ~19:20 UTC obligó a monitorización cada 300 s. |
| Lanzamiento de gates + primera ola concurrente | 18:40:48–21:40:14 | 2 h 59 min 26 s | P0 run 1; AVD/migración terminaron 18:51/18:52; P1 41m, benchmark 16m, flake remoto 6m, retención 2m; declarativo falló a los 81m. |
| Reintentos P0 MicroVM + fixes (hasta P0 PASS) | 21:48:11–07:34:01 | 9 h 45 min 50 s | 3 intentos secuenciales más fix turnarounds; P0 es el cuello de botella. |
| Documentación final + commit + lint | 07:34:01–07:44:13 | **10 min 12 s** | `c94def6`, push y lint `51537772578` success. |

### Coste de los fallos de harness/ejemplos y retries

- **P0 MicroVM rc3 (4 intentos secuenciales):**
  1. `51409466724` 18:40:48–21:40:14 = **2 h 59 min 26 s** (MicroVM
     18:46:13–21:40:14 = 2 h 54 min 01 s): FAIL 7 por falta de `--pty` en
     harness.
  2. `51445974855` 21:48:11–23:57:53 = **2 h 09 min 42 s**: FAIL 3 por rootfs
     3072 MB lleno tras E2.
  3. `51468742631` 00:00:09–03:46:35 = **3 h 46 min 26 s**: FAIL 1 por
     `gencat` leyendo stdin del PTY.
  4. `51504552199` 03:55:24–07:34:01 = **3 h 38 min 37 s**: PASS 97/0.
  - Total intentos = **12 h 34 min 11 s**; **8 h 55 min 34 s** (≈71 % de
    esos intentos, ≈49 % del cierre RC3) fueron intentos fallidos por
    prerrequisitos de harness no validados antes de lanzar (PTY, capacidad de
    rootfs, stdin EOF). Los turnarounds de fix tras cada fallo fueron cortos
    (≈8, 2 y 9 min), pero cada intento cuesta 2–4 h TCG.
- **Declarativo rc3 `51409492938`:** falló a los 80 min por `examples/m22`
  con `flake.nix` aún apuntando al agregador rc2; el retry `51445981195`
  (77 min) corrió solapado con el intento 2 de P0, por lo que no añadió
  tiempo de pared al camino crítico, pero sí un run fallido evitable por una
  comprobación de coherencia `flake.nix`↔`flake.lock` antes de lanzar.
- **Sin dependencias secuenciales evitables principales:** los gates de P1,
  benchmark, flake remoto y retención se lanzaron en paralelo y se
  reutilizaron; la secuencialidad dominante fue P0 MicroVM porque cada fallo
  requería un commit de harness y re-ejecutar el mismo gate (no se relaunchó
  la matriz completa). Aun así, validar prerrequisitos de harness y lock de
  ejemplos antes del primer lanzamiento habría ahorrado ~8–9 h.
- **Coste total de la auditoría actual:** desde `2026-12-24T08:26:03Z`
  hasta el commit de cierre `45f9b7f` (2026-12-24T08:36:25Z) = **10 min
  22 s** de trabajo, más ~8 min de espera del lint `51547014764` (success),
  con verificaciones locales baratas y sin lanzar CI pesada ni reconstruir
  artefactos.

## 11. Estado de cierre

- `main` contiene este informe y las actualizaciones mínimas de punteros;
  árbol limpio tras commit/push.
- `v0.4.0-m22-rc3`, rc2, rc1 y `v0.3.0-m21` conservan bytes/tags/pins;
  `releases/latest` sigue `v0.3.0-m21`.
- No se ejecutó promoción a estable.
