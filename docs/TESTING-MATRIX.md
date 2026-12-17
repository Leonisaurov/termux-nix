# Matriz de pruebas priorizada (M16, actualizada M13–M15)

Complementa [`TESTING.md`](../TESTING.md) (niveles de evidencia),
[`docs/ANDROID-VALIDATION.md`](ANDROID-VALIDATION.md) (procedimiento AVD y
benchmarks) y [`docs/CI-PIPELINE.md`](CI-PIPELINE.md) (workflows y targets).
No sustituye a `dev/device-validate-m11.sh`, `ci/flake-eval.sh`,
`ci/android-smoke.sh`, `ci/android-full.sh` ni `ci/android-bench.sh`: fija qué
se ejecuta, con qué prioridad y qué evidencia existe **hoy**.

Etiquetas de entorno: **estático** = host/lint (sin Nix ni Android); **CI
Linux** = runner Ubuntu con Nix oficial 2.36.0 y store lógico (no dispositivo
Android); **AVD** = emulador Android x86_64 con Termux debug/`run-as` en CI;
**Termux Runtime** = nivel 2 (`TESTING.md:8-13`); **teléfono** = SM-G781U
aarch64, Android 13, SELinux Enforcing, reanudable y agrupado
(`AGENTS.md` de Termux/Nix). Coste: **rápido** (<1 min), **medio** (minutos,
CI/AVD), **caro** (AVD completo, compilación, teléfono/benchmark; requiere
`setsid`/log en disco y no asumir conexión).

## Estado de ejecución CI y AVD (corte `d9c3e7f`)

Se citan solo runs verdes confirmados; el resto es **pendiente**:

- `flake-eval` run `49947196039` (head `366f0c0`, x86_64 y aarch64): **success**
  — `nix flake show` PASS, `nix search termux hello` 0 s, `nix build
  termux#hello` 1 s mismo outPath, `nix profile add/remove/rollback` PASS,
  `nix eval` de `termuxpkgs` (import, `mkDerivation .drvPath`, `mkShell`,
  `callPackage`, `overlays`) PASS y `termuxpkgs eval-smoke: FAILS=0` en ambas
  arquitecturas. Verificado también con `gh run view 49947196039`.
- `catalog` validate run `49946069965` (head `00f9d46`): **success**.
- `lint` run `49946859931` (head `b796f7f`, commit anterior): **success**; el
  commit actual `d9c3e7f` puede tener su `lint`/`build` en curso.
- `build` rev.3 de `d9c3e7f` estaba **en curso** al escribir: no se cita como
  éxito.
- **AVD: `full` y `bench` existen pero NO se han ejecutado** en el corte
  (`docs/ANDROID-VALIDATION.md:3-6`). Los scripts `ci/android-full.sh` y
  `ci/android-bench.sh` y los modos `full`/`bench` de
  `.github/workflows/android-emulator.yml:16-27` están implementados; no hay
  `full.log`/`bench.log` ni PASS real que citar. Cualquier resultado AVD debe
  registrarse con su log; hasta entonces es `PENDIENTE`/`NO EJECUTADO`.

## P0 — necesarias para cerrar M13 (`pkg` ↔ `nix profile`)

Estas pruebas cubren los requisitos de `docs/PROFILE-MIGRATION.md:25-105` y su
implementación M13 (`docs/PROFILE-MIGRATION.md:107-155`). La matriz AVD ya no
es un script propuesto: existe `ci/android-full.sh` (fases A instalación
normal `prepare/install --swap`, B prefijo/sesión normal, C matriz funcional;
`docs/ANDROID-VALIDATION.md:32-104`) y `ci/android-bench.sh`
(`docs/ANDROID-VALIDATION.md:106-146`), ejecutados con los modos `full` y
`bench` del workflow. **Su ejecución real está pendiente**. Los tests
unitarios M13 (`tests/test_m13_profile.py`, 10 tests; `tests/test_snapshot_update.py`,
6 tests) usan Nix simulado/unitario y **no sustituyen** al AVD.

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P0-01 | Migración de perfil legacy (`manifest.nix` de `nix-env`/bootstrap) → `nix profile` sin perder store paths | AVD con bootstrap m12+ y perfil real creado por `nix-env`/bootstrap; `mode=full` | **Existente** `ci/android-full.sh` fase C: `pkg install hello` sobre el perfil compartido creado por el bootstrap (`nix-env`), luego `nix profile list` sin `--profile` y `--json`; complemento unitario `tests/test_m13_profile.py` | PASS: lista JSON parsea, contiene los paths previos, aparece `manifest.json` y la generación anterior queda enlazada. FAIL: error, paths perdidos o ausencia de generación previa | **Verificado parcialmente en AVD x86_64** (run `49985348325`, `FAILS=0`, bootstrap m13): la primera escritura de `nix profile` sobre el perfil legacy (`pkg install hello`) pasó, `nix profile list` (sin `--profile`) y `--json` válidos con hello, `pkg list-installed` coherente; la migración `manifest.nix`→`manifest.json` y la generación previa están cubiertas por `tests/test_m13_profile.py` (Nix simulado), no por aserción explícita del AVD | Medio (AVD) |
| P0-02 | Perfil compartido: `pkg install` visible en `nix profile list` | AVD con bootstrap m12+, catálogo firmado y flake local; `mode=full`; teléfono para revalidar | **Existente** `ci/android-full.sh` fase C: `pkg update; pkg install hello`; `nix profile list` y `nix profile list --json`; `pkg list-installed`; ejecución de `hello`; unitario `tests/test_m13_profile.py` | PASS: `hello` y su cierre aparecen en `nix profile list --json` y en `pkg list-installed`; perfil legible por ambas interfaces. FAIL: `nix profile list` falla, no ve el path o el perfil queda incompatible | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): PASS de `pkg install hello`, `hello ejecuta`, `nix profile list (sin --profile)`, `nix profile list --json válido/incluye hello`; teléfono y aarch64 real pendientes | Medio (AVD) / caro en teléfono |
| P0-03 | Perfil compartido: `nix profile add termux#hello` visible en `pkg list-installed` | AVD con bootstrap m12+, registro `termux` local y cache publicada; `mode=full` | **Existente** `ci/android-full.sh` fase C: `nix profile add termux#ripgrep`; `rg` inmediato en PATH; `pkg list-installed`; luego `pkg remove ripgrep` + ausencia en `nix profile list`; unitario `tests/test_m13_profile.py` | PASS: tras `nix profile add` el paquete aparece en `pkg list-installed` y su binario ejecuta en la misma sesión; FAIL: una interfaz no lo ve o falla el parseo | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `nix profile add termux#ripgrep`, ejecución inmediata de `rg`, `pkg list-installed muestra ripgrep`, `pkg remove ripgrep`, ausencia en `nix profile list`/PATH; `nix profile add` en CI `49947196039`; teléfono pendiente | Medio (AVD) |
| P0-04 | Eliminación cruzada en ambas direcciones | AVD con P0-02/P0-03; `mode=full` | **Existente** `ci/android-full.sh` fase C: `pkg remove ripgrep` → ausente en `nix profile list`/PATH; `nix profile remove hello` → ausente en `pkg list-installed`; unitario `tests/test_m13_profile.py` | PASS: cada orden borra el paquete y ambas interfaces coinciden; generación coherente y rollback disponible. FAIL: queda path en una interfaz, error de perfil incompatible o archivo residual | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `pkg remove ripgrep` con `rg` ausente de `nix profile list` y de PATH; `nix profile remove hello` con `pkg list-installed` sin hello; teléfono pendiente | Medio (AVD) |
| P0-05 | Actualización cruzada (catálogo v1→v2) con una sola generación visible y procedencia flake | AVD con mirror HTTP local/fixture v1/v2 y flake de dos versiones; `mode=full` (si el catálogo publicado no tiene dos versiones, el script marca SKIP honesto) | **Existente parcial** `ci/android-full.sh`: `pkg upgrade` no-op y `pkg reinstall hello`; el caso v1→v2 requiere fixture de dos versiones (no existe en el AVD). Unitario `tests/test_m13_profile.py` (upgrade deja una sola generación visible, conserva `attrPath`/`originalUrl`, rollback vuelve a v1) | PASS: ambas interfaces ven el path v2, una sola generación nueva, rollback vuelve a v1 sin generaciones intermedias rotas. FAIL: estado divergente, error de reproducción o generación intermedia visible | **Parcial**: run `49985348325` PASS `pkg upgrade (no-op)` y `pkg reinstall hello`; `pkg upgrade` con cambio de versión queda **SKIP honesto** (catálogo del AVD sin dos versiones); `tests/test_m13_profile.py` cubre v1→v2 con Nix simulado; falta AVD con fixture de dos versiones | Medio (AVD) |
| P0-06 | Ejecución inmediata tras instalar por cualquiera de las dos vías y PATH/login shell | AVD con bootstrap m12+; `mode=full` en una única sesión de login | **Existente** `ci/android-full.sh` fase B/C: login shell/PATH/`$HOME/.nix-profile`; `pkg install hello && hello`; `nix profile add termux#ripgrep` + `rg` inmediato; `pkg files/info`; `nix shell`/`nix run`; unitario `tests/test_m13_profile.py` | PASS: `hello` ejecuta inmediatamente tras `pkg install`; tras `nix profile add` el binario ejecuta en la misma sesión; PATH de login empieza por `$PREFIX/bin` y `pkg` no es el de APT; FAIL: comando no encontrado o APT gana en PATH | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): fase B login/PATH/`pkg` shim/registro `termux`; `hello` y `rg` ejecutan inmediatamente en la misma sesión; `nix shell`/`nix run`; teléfono M11 previo `pkg install`→`hello` | Medio (AVD) |
| P0-07 | Rollback cruzado y atomicidad por transacción | AVD con generaciones previas; `mode=full`; teléfono para revalidación | **Existente** `ci/android-full.sh` fase C: `nix profile rollback` restaura hello y ejecuta; `pkg remove hello` + `pkg rollback` restaura hello; comparar `pkg list-installed`, `nix profile list --json` y `$PREFIX/bin/hello`; unitario `tests/test_m13_profile.py` | PASS: rollback de cualquiera de las dos interfaces restaura el estado previo visible en ambas y una transacción = una generación visible. FAIL: desacople, pérdida de paths o generación intermedia que rompa rollback | **Verificado en AVD x86_64** (run `49985348325`, `FAILS=0`): `nix profile rollback` y `pkg rollback` restauran hello y ejecutan; remove+rollback cruzados; teléfono pendiente | Medio (AVD) |
| P0-08 | Recuperación tras interrupción (SIGKILL) en `pkg` y en `nix profile` | AVD o teléfono con transacción agrupada; `mode=full`; `setsid`/kill de grupo y log en disco | **Existente** `ci/android-full.sh` fase C: `pkg install git` en background, `SIGKILL` tras `INTERRUPT_DELAY` (3 s), reintento, `nix-store --verify --check-contents` y `pkg list-installed`; unitarios `tests/test_bootstrap_switch.py`/`tests/test_m13_profile.py`; **propuesto**: SIGKILL explícito durante `nix profile add/remove` | PASS: no queda lock bloqueando (`flock` liberado), perfil legible, reintento completa y no se pierde el estado anterior. FAIL: espera bloqueada, manifest corrupto o activación incoherente no recuperable | **Verificado parcialmente en AVD x86_64** (run `49985348325`, `FAILS=0`): SIGKILL a `pkg install git` tras 3 s, reintento completa, `nix-store --verify --check-contents` PASS, `pkg list-installed` legible, `git version` ejecuta; **sin prueba específica de SIGKILL durante `nix profile add/remove` nativo**; teléfono M11 previo cubrió lock/recuperación | Caro (teléfono) / medio AVD |
| P0-09 | Benchmarks reales de las transacciones M13 | AVD (`mode=bench`) y teléfono (reanudable), prefijo instalado o instalación normal previa; `TERMUX_NIX_TIMING=1` | **Existente** `ci/android-bench.sh`: `-o FILE`, TSV `operation<TAB>seconds<TAB>notes`; mide `pkg_update`, `pkg_install_*_cold`, `pkg_upgrade_noop`, `pkg_reinstall_hello`, `pkg_remove_*`, `pkg_rollback`, `nix_profile_add_ripgrep`, `activation_activate`, `nix_store_gc`; workflow `mode=bench` | PASS de medición: cada operación termina y reporta tiempos; se registra baseline y no hay regresión evidente contra 500–600 s del teléfono (M11). FAIL: timeout, error funcional o no se puede medir | **Medido en AVD x86_64** (run `49985351993`, `RESULTADO: BENCH OK`): `pkg_update` 2.16 s; `pkg_install_hello_cold` 140.2 s (`link` 106 s + `maint_pre` 22 s); `pkg_install_ripgrep_cold` 113.2 s (`delta_scan` 50.9 s + `link` 53.1 s); `pkg_install_git_deps_cold` 121.3 s (`delta_scan` 57.1 s + `link` 56.8 s); `pkg_upgrade_noop` 20.6 s; `pkg_reinstall_hello` 4.5 s; `pkg_remove_ripgrep` 115 s; `pkg_install_ripgrep_warm` 111.9 s; `pkg_remove_hello` 112.5 s; `pkg_rollback` 117.1 s; `nix_profile_add_ripgrep` 110.3 s; `activation_activate` 42.2 s (`delta_scan` 39.0 s); `nix_store_gc` 0.09 s. Cuello de botella: `delta_scan` + `link` en bash (`termux-nix-activate`); baseline teléfono 500–600 s (`PROGRESS.md:2072-2077`) | Caro (teléfono + AVD) |
| P0-10 | Actualización transaccional `pkg update` con snapshot firmado (catálogo+flake+histórico) | Unitario/CI y AVD (`mode=full`); mirror HTTP local con claves de prueba para casos de fallo; publicador `scripts/publish-cache.sh` | **Existente**: `python3 -m unittest tests.test_snapshot_update` (6 tests); cliente `scripts/termux-nix` (`snapshot_check`, `snapshots/<id>`, `current`, migración M12, retención local); publicador `scripts/publish-cache.sh` (snapshot firmado + archivo en `catalog-snapshots`, assets raíz por arquitectura); AVD `ci/android-full.sh` ejecuta `pkg update` real (sin fallos inyectados) | PASS unitario: snapshot válido migra/activa `current`, rechaza componente incoherente/firma/arquitectura/mezcla y conserva estado anterior; PASS publicador: snapshot firmado + archivo histórico. FAIL: mezcla catálogo+flake viejo o acepta sin firma | **Verificado parcialmente**: runs publish verdes con snapshot firmado e histórico (aarch64 `49977161166` snapshot `88a74861…`; x86_64 `49978100855` snapshot `e6c4c7ca…` tras corregir colisión de assets concurrentes en `d183eba`); bootstrap m13 con `snapshot publicado verificado` (`49976513544`/`49976518306`); AVD `49985348325` `pkg update` real 2.16 s (bench `49985351993`) sobre snapshot/flake; **fallos inyectados de firma/mezcla en AVD pendientes** (solo unitarios) | Medio |
| P0-11 | Perfiles adicionales, colisiones del perfil y PATH/shells | AVD con bootstrap m12+; `mode=full`; shells `bash`, `sh` | **Existente parcial** `ci/android-full.sh` fase C: `nix profile add --profile $HOME/alt-profile termux#hello` aislado del default y ejecución; fase B login/PATH; `nix shell`/`nix run` y `nix flake check` trivial; **sin prueba de colisión entre dos paquetes con fichero común** | PASS: perfil alterno aislado; colisión detectada/resuelta con prioridad explícita o documentada; `pkg` no queda tapado por el perfil; `nix shell`/`nix run` funcionan. FAIL: default contaminado, colisión silenciosa o `pkg` de APT gana | **Verificado parcialmente en AVD x86_64** (run `49985348325`, `FAILS=0`): perfil adicional contiene hello, ejecuta y no altera principal ni `$PREFIX`; `nix shell`/`nix run`/`nix search`/`nix eval`/`nix repl`; `nix flake check` trivial; **colisiones y shells `fish`/`zsh` sin cubrir** | Medio (AVD) |
| P0-12 | Revalidación P0 en teléfono físico aarch64 | Teléfono SM-G781U con bootstrap M13; transacciones agrupadas, `setsid`, log en disco; asumir desconexión del usuario (`AGENTS.md` Termux/Nix) | **Propuesto** `dev/device-validate-m13.sh` con las mismas aserciones P0-01…P0-11 (no existe aún; base `dev/device-validate-m11.sh`) | PASS: `FAILS=0` en log del teléfono con `uid` de app, SELinux Enforcing, `Seccomp: 2`; FAIL: cualquier divergencia entre interfaces o caída por seccomp/lock | **No existe** script M13 de teléfono; base M11 en `dev/device-validate-m11.sh` y `PROGRESS.md:2017-2070`; AVD M13 aún pendiente antes de teléfono | Caro (teléfono, reanudable) |

## P1 — M14 (paquetes autónomos S2) y P1 M15 (`termuxpkgs`)

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P1-01 | Paquete autónomo S2: ejecutar desde store sin materializar `$PREFIX` ni añadir el cierre al perfil | Clasificador estático ya existe; falta CI de canarios y AVD | **Existente parcial**: clasificador `scripts/classify-autonomy.py` + `ci/s2-classify.sh` + `tests/test_classify_autonomy.py` (34 tests; `docs/S2-AUTONOMY.md:3-5,178-207`); **propuesto** `ci/s2-smoke.sh` (build/adaptación de canario + `nix profile add`/prefetch en AVD sin activar S1 + GC) | PASS: binario ejecuta resolviendo libs por store paths, perfil no incluye el cierre y GC mantiene referencias; FAIL: necesita `$PREFIX/lib` o falta dependencia | **Clasificador + tests unitarios existen; sin conversión S2 ni `meta.autonomy` ni paquete autónomo verificado** (`docs/S2-AUTONOMY.md:3-5,199-207,292`); sin AVD; CI de canarios pendiente | Caro (AVD/build) |
| P1-02 | `nix develop` / `mkShell` / `print-dev-env` con entorno mínimo (bash, coreutils, compilador) | AVD con flake de prueba local y toolchain `termuxpkgs` publicado | **Existente parcial**: `mkShell` y `devShells.default` condicional (`scripts/gen-flake.py:357-399`; `nix/termuxpkgs/default.nix`), `nix eval` de `mkShell` PASS en CI run `49947196039` (`docs/TERMUXPKGS.md:161-167,262-274`). **Propuesto/pendiente** `ci/m15-devshell.sh`: `nix develop path:$FLAKE --command bash -c 'hello && $CC --version'` y `nix print-dev-env` en AVD/Termux Runtime | PASS: shell arranca sin `/bin/sh` del host, variables/herramientas del entorno están presentes y `nix develop --command` devuelve 0; FAIL: depende de `/bin/bash` del host o no resuelve `stdenv` | **Evaluación `mkShell` PASS en CI run `49947196039`** y **`nix develop (mkShell)` real PASS en AVD run `49965058332`** (`mode=m15`, bootstrap m13; verifica `mkdir` en PATH y `shellHook`); `print-dev-env` y C/clang pendientes (`docs/TERMUXPKGS.md:167,271,279-284`) | Medio (AVD) |
| P1-03 | `stdenv`/toolchain `termuxpkgs`: construir derivación C real desde fuente y ejecutarla | CI Linux/AVD con toolchain Termux; sistema `aarch64-android`/`x86_64-android` | **Existente parcial**: biblioteca `nix/termuxpkgs/` (`stdenv`, `mkDerivation`, `setup.sh`, toolchain catálogo) y `eval-smoke` (`nix/termuxpkgs/tests/eval-smoke.sh`; `ci/flake-eval.sh:226-236`). **Propuesto/pendiente** `ci/termuxpkgs-build.sh`: `nix build .#hello` desde fuente, validar ELF Bionic y ejecutar en AVD | PASS: build desde fuente produce ELF Bionic sin glibc y el binario ejecuta en AVD; FAIL: stdenv no existe, produce glibc o falla el toolchain | **`termuxpkgs eval-smoke: FAILS=0` en CI `49947196039`** y **`nix build` real de `mkDerivation` PASS en AVD x86_64 run `49965058332`** (`mode=m15`, bootstrap m13, toolchain del flake materializado; salida `termuxpkgs-native-smoke` ejecuta); compilación C con clang/binutils y aarch64 real pendientes (`docs/TERMUXPKGS.md:1-8,89-167`); `ci/termuxpkgs-build.sh` propuesto para C | Caro |
| P1-04 | Flake `termux`: `apps`, `devShells`, `templates`, `checks` completos y `nix flake check` | CI Linux con Nix oficial y cache firmada; AVD para `nix run` de un app | **Existente parcial**: salidas expuestas en `scripts/gen-flake.py:357-399` (`apps`, `devShells.default` condicional, `templates.default`, `lib.termuxpkgs`, `checks` canarios); `ci/flake-eval.sh` verifica `flake show`/search/eval/build/profile/shell + `eval-smoke` (`ci/flake-eval.sh:47-236`); `ci/android-full.sh:670-713` incluye `nix run`/`nix shell`/`nix flake check` trivial (AVD pendiente). **Propuesto/pendiente**: `nix flake check --all-systems` del flake `termux` y `nix run termux#<app>` en AVD | PASS: `flake check` del catálogo sale 0, salidas evalúan y `nix run` ejecuta en AVD; FAIL: salida ausente, check falla o app no ejecuta en Android | **CI run `49947196039`**: `nix flake show` PASS (x86_64/aarch64), `nix eval termuxpkgs`/`eval-smoke` PASS; `nix run` AVD previo (`ci/android-smoke.sh:105-112`) es de M12; **`nix flake check` del flake `termux` y apps/devShells reales en AVD pendientes**; tests `tests/test_gen_flake.py:121-130` verifican su exposición | Medio (CI) + AVD |
| P1-05 | Paquetes propios (`nix`, `libblake3`, `termux-nix`) y su actualización en el flake | CI Linux con `packages.json`/catálogo publicado que incluya paths propios | **Propuesto/pendiente** extender `scripts/gen-flake.py`/`ci/flake-eval.sh`: exponer los tres paths propios, `nix search termux nix`, `nix profile add termux#termux-nix` y actualización v1→v2 | PASS: los tres aparecen con su outPath publicado y sustituyen desde cache; FAIL: no se derivan o faltan en flake | **No existe**: `docs/FLAKE-DESIGN.md:137-138` dice que no están en el flake; sí están en catálogo (`PROGRESS.md:1633-1650`, upgrades `PROGRESS.md:1666-1675`) | Medio |
| P1-06 | Overlays de Nix (`overlays.default`) y validación en flake | CI Linux con flake de prueba que declare overlay + paquete | **Existente parcial**: biblioteca `nix/termuxpkgs/overlays.nix` evaluada en `eval-smoke` CI run `49947196039` (`nix eval ... overlays` PASS, `FAILS=0`); **propuesto/pendiente** `nix flake check` del catálogo con `overlays.default`/`overlays.<name>` y `nix build .#paquete-por-overlay` | PASS: overlay se evalúa y el paquete resultante sustituye/construye; FAIL: `flake check` falla o no se aplica el overlay | **Biblioteca overlays + eval PASS en CI run `49947196039`**; `scripts/gen-flake.py:399` expone `lib.termuxpkgs` pero **no** un output `overlays.*` del flake; `nix flake check`/build de paquete por overlay pendientes; el “overlay” actual de `packages/` son recetas termux-packages (`docs/ADDING-A-PACKAGE.md:1-11`) | Rápido/medio (CI) |

## P2 — consolidación (flakes históricos, multiarch, CLI amplia, migraciones, catálogo)

| ID | Objetivo | Precondición / entorno | Comando o script (existente o propuesto) | Criterio PASS / FAIL | Evidencia actual | Coste |
| --- | --- | --- | --- | --- | --- | --- |
| P2-01 | Flake histórico/pinneable y subcomandos de flake no usados (`metadata`, `update`, `lock`, `archive`, `init`, `new`) | CI Linux con Nix oficial y flake local/remoto de prueba; AVD para `path:` | **Existente parcial**: snapshots con id y publicación histórica en `scripts/publish-cache.sh:507-683` (firma `snapshot.json`, archivo en Release `catalog-snapshots`, retención 20; `docs/FLAKE-DESIGN.md:139-146`). **Propuesto/pendiente** `ci/flake-historical.sh`: fijar revisión por `narHash`/snapshot, generar v1/v2, probar `nix flake metadata --json`, `archive`, `lock`, `update`, `init/new` con plantilla | PASS: cada comando devuelve 0, lock/pin reproducen outPath esperado y no descargan `.deb`; FAIL: comando ausente, rompe pin o descarga árbol | **Publicador/cliente de snapshots implementados y tests unitarios** `tests/test_snapshot_update.py`; **runs publish verdes con snapshot firmado e histórico** (`49952261447`/`49952266735`, `49953545239`/`49953550196`, `49960083158`/`49960088340`; Release `catalog-snapshots` con ids `0ebd53f9…` y `10a1632c…`); `docs/FLAKE-DESIGN.md:147-149` deja lockfiles de proyecto contra snapshots concretos y flake remoto multiarch como pendientes; **sin evidencia de ejecución** de `metadata/update/lock/archive/init/new` ni pin real | Medio |
| P2-02 | Flake remoto multiarch y de terceros (`github:`, `git+https:`) con input git/flake.lock | CI Linux (red GitHub), AVD para `build/run` de un paquete canario | **Propuesto/pendiente** `ci/flake-remote.sh`: `nix flake show`, `nix build`, `nix run` de flake `github:` combinado por arquitectura; input `git+file`/`github` con `flake.lock` | PASS: resuelve lock, evalúa `system=<arch>-android`, sustituye sin `.deb` y ejecuta canario en AVD; FAIL: falla fetcher/libgit2, pin no reproducible o no hay flake combinado | **No existe**: `docs/FLAKE-DESIGN.md:147-149` (flake remoto único multiarch y lockfiles pendientes; ids de snapshot son la base); `RESEARCH.md:88-89` solo declara `libgit2`; sin ejecución de inputs git/github (`docs/COMPATIBILITY.md` §C) | Caro (red+AVD) |
| P2-03 | Compatibilidad CLI amplia (store commands no probados, profile extras, registry, config, hash/nar/derivation, log/why-depends) | CI Linux (Nix oficial con store lógico Termux) y AVD con bootstrap | **Propuesto** `ci/cli-compat.sh`: matriz de `nix store repair/delete/dump-path/make-content-addressed/copy-sigs/copy-log/build-trace/path-from-hash-part/cat/ls`, `nix profile upgrade/history/wipe-history/diff-closures`, `nix registry list/add/remove/pin/resolve`, `nix config show/check` (`nix doctor`), `nix hash`, `nix nar`, `nix derivation show`, `nix log`, `nix why-depends` | PASS: cada caso esperado (éxito o error documentado por restricción Android) con salida y código; FAIL: crash/SIGSYS, incompatibilidad de store o comportamiento no documentado | **Parcial**: varios `store`/`profile`/`flake` sin evidencia (`docs/COMPATIBILITY.md` §A, §B, §D, §E); M13 implementa `pkg` sobre `nix profile` y tests unitarios, pero sin script de matriz CLI amplia ni ejecución real AVD | Medio (CI) + AVD |
| P2-04 | Migraciones y rollback de catálogo/flake/índice publicados (snapshot, B16 x86_64, firmas) | CI Linux con mirror/release de prueba y claves efímeras; AVD para `pkg update` | **Existente parcial**: `scripts/publish-cache.sh:507-683` (snapshot firmado + histórico/retención 20), `scripts/termux-nix:1421-1699` (cliente snapshot/migración layout M12/retención local), `tests/test_snapshot_update.py`; tests `tests/test_cache_index.py`, `test_cache_validate.py`, `test_prune_index.py`, `test_catalog_checkpoint.py`. **Propuesto/pendiente**: extender a catálogo parcial/tar corrupto/índice histórico colgante/cambio de clave y verificar run publish real | PASS: índice/firma/catálogo/flake/snapshot consistentes; un fallo deja estado anterior y el checkpoint permite reconstruir; FAIL: publicación parcial, NAR huérfano o cliente acepta sin firma | **Parcial**: tests unitarios citados; runs M12 históricos `49924963285`, `49928988223`, `49930467058`, `49931407401` (`PROGRESS.md:2333-2346`); `catalog validate` `49946069965` success (head `00f9d46`); **publisher con snapshot firmado e histórico: runs publish `49952261447`/`49952266735`, `49953545239`/`49953550196`, `49960083158`/`49960088340` success (publish+pages+verify)**; bootstrap m13 verificó snapshot (`49952878455`/`49952883440`); AVD `pkg update` real pasó en la pasada parcial `49957396505`; B16 abierto (`BLOCKERS.md:23`) | Medio |
| P2-05 | Ampliación y auditoría del catálogo: sincronizar x86_64 (B16), `octomap-static`, cobertura de familias/paquetes | CI (catalog/publish) + teléfono para muestreo; coste alto de cuota/tiempo | **Propuesto** `scripts/audit-catalog.py` actual + lotes `catalog.yml -f packages=...`; `dev/family-tests.sh` ampliado a más familias; verificar `octomap-static` con violación explícita y ausencia honesta en flake | PASS: `pendientes=0` donde deba, cada paquete convertido tiene narinfo o causa documentada, familias ejecutan; FAIL: pendientes silenciosos, paquete prometido sin narinfo o binario muere en teléfono | **Parcial**: auditoría M10 x86_64 3056/aarch64 3061 (`HANDOFF.md:194-211`); family-tests 10 familias (`dev/family-tests.sh:64-95`); x86_64 ~1200 pendientes (`HANDOFF.md:72-74`); B16 abierto; `octomap-static` no instalable | Caro |
| P2-06 | Constructores remotos / SSH (`builders`, `ssh://`, `nix-store --serve`, `nix-copy-closure`) | CI Linux con dos runners/ssh y store lógico Termux; opcional AVD si aplica | **Propuesto** `ci/remote-builder.sh`: configurar `builders = ssh-ng://... <arch>-android` o `--builders`, construir derivación trivial, `nix copy --from ssh://`, `nix-copy-closure`; evaluar viabilidad en Android | PASS: derivación construida remotamente y copiada/ejecutada correctamente; FAIL: no disponible en single-user o configuración no verificable (documentar como no aplicable/limitada) | **No existe** evidencia de `builders`/ssh; tests ssh/overlays se saltan (`TESTING-RESULTS.md:101,118`); CI actual no es builder remoto Nix (`docs/CI-PIPELINE.md:31-115`) | Caro (2 máquinas) |
| P2-07 | Medición real en teléfono de shebang/paths largos y recolección de entorno (B6) | Teléfono físico SM-G781U; no requiere Nix instalado para sondas; `setsid`, log | **Existente** `scripts/device-validate.sh` (sondas `probe_hardlink`, `probe_exec`, `probe_userns`, `probe_shebang`, `nix doctor`, `eval`; `scripts/device-validate.sh:1-161`), ejecutarlo en teléfono real y guardar salida/JSON | PASS: informe completo con `SELINUX`, `HARDLINK=denied`, `unshare` y `SHEBANG_LONG` medidos; FAIL: script no corre, sonda incompleta o se asume resultado de emulador | **Parcial**: script probado en Termux Runtime (`PROGRESS.md:122-125`); **pendiente** ejecución en teléfono real; datos parciales de DroidLoom/`ANDROID-CONSTRAINTS.md:93-109`; B6 abierto (`BLOCKERS.md:13`) | Rápido/medio (teléfono) |
| P2-08 | Regresión seccomp y syscalls letales sobre binarios del catálogo | Teléfono físico (AVD no reproduce, B20); `dev/device-syscall-probe.py` y muestras de familias | **Existente** `dev/device-syscall-probe.py` (sondas por subproceso) + ampliar a binarios Rust/Go/coreutils/tar/git/python ejecutando operaciones reales; log en teléfono | PASS: Nix parcheado y binarios muestreados completan operaciones sin SIGSYS; cualquier letal se lista con paquete/syscall y queda como bloqueo/limitación. FAIL: binario muere por señal sin diagnóstico | **Parcial**: sonda de syscalls y spot check coreutils/tar en teléfono (`docs/ANDROID-CONSTRAINTS.md:178-201`; `PROGRESS.md:1935-1968`); AVD `ci/android-seccomp.sh` da SKIP honesto (`BLOCKERS.md:27`); sin cobertura de todo el catálogo | Caro (teléfono) |

## Selección por impacto (`scripts/impact.py` + `scripts/ci-plan.py` + workflows)

`python3 scripts/impact.py --git-range BASE..HEAD` (o `--changed-file F...`)
devuelve `components`, `levels`, `targets`, `rebuild` y `reevaluate`
(`scripts/impact.py:1-24`; documentado en `docs/CI-PIPELINE.md:22-29`).
`scripts/ci-plan.py` consume ese grafo, añade dependencias reales del overlay
(`TERMUX_PKG_DEPENDS`), decide arquitecturas y traduce a decisiones de
workflow (`scripts/ci-plan.py:1-29`; `tests/test_ci_plan.py`). Combinar con
los disparos reales: `lint` en todo push/PR (incluye todos los tests
unitarios); `build` por `packages/**` con plan y toolchain fijado
(`ci/termux-packages.rev`, `ci/toolchain.conf`, `scripts/toolchain-id.sh`);
`cache` por `scripts/build-cache.sh`; `flake-eval` por cambios listados de
flake/conversor/tests/`nix/termuxpkgs`/workflow; `catalog` manual y diario;
`publish`, `bootstrap` y `android-emulator` manuales
(`.github/workflows/*.yml`; resumen en `docs/CI-PIPELINE.md:3-10`).

| Cambio (ruta) | Impacto estático (`impact.py`/`ci-plan.py`) | Pruebas mínimas recomendadas | No ejecutar |
| --- | --- | --- | --- |
| `docs/**`, `site/**`, `**/*.md`, `LICENSE*` | `docs`, nivel `estatico`, target `lint`, sin build | `lint` (sintaxis/tests no aplicables) | Build, cache, flake-eval, AVD, P0/P1/P2 |
| `tests/**` | `tests`, nivel `estatico` | `lint` (`python3 -m unittest discover -s tests`; solo `tests/` si se toca un test) | Build/catálogo/AVD salvo que el test nuevo lo exija |
| `packages/<pkg>/**` | `recipes`, `estatico` + `build_focalizado`, `build:<pkg>`, `rebuild=[pkg]` | `build.yml` focalizado `packages=<pkg>` (plan decide arquitecturas); si es `nix`, arrastra `libgc`/`libblake3` por dependencia | Catálogo completo, cache completa, AVD/P0 por defecto |
| `scripts/termux-apt-to-nix.py` | `converter`, `catalog-generator`, `estatico`+`eval`, `catalog:check`, `reevaluate=true` | `catalog:check`/eval del overlay; `flake-eval` (path de workflow incluye conversor) | Reconstruir paquetes, `catalog` global |
| `scripts/catalog-checkpoint.py` | `catalog-generator`+`cache`, `estatico`+`eval`, `catalog:validate`+`catalog:check` | `catalog:validate`/`catalog:check` | Build global, AVD |
| `scripts/build-catalog.sh` | `cache`, `estatico`+`cache`+`integracion`, `catalog:validate` | `catalog:validate`; como mucho un lote focalizado si se cambia selección/construcción | Catálogo global, AVD |
| `scripts/build-cache.sh` | `cache`, `estatico`+`cache`+`integracion`, target `cache` | `cache.yml` (matriz mínima/seed hello o profile minimal según cambio); validar `build-catalog` si comparte helpers | `catalog` global, AVD |
| `scripts/publish-cache.sh`, `cache-index.py`, `rewrite-index-urls.py`, `build-pages-tree.sh`, `sign-metadata.sh` | `publish`, `estatico`+`integracion`, `publish:validate` | `publish:validate` (tests de índice/firma/prune/snapshot); verificación de un store lógico si se publica de verdad | Reconstruir catálogo, build focalizado, AVD |
| `scripts/build-bootstrap.sh`, `dev/bootstrap-e2e.sh`, `scripts/termux-nix-bootstrap`, `scripts/nix-bootstrap-init`, `scripts/termux-nix-profile-hook`, `scripts/essential.txt`, `scripts/system-seeds.txt` | `bootstrap` (+`activation` para `nix-bootstrap-init`; `frontend`/hook), `estatico`+`integracion`, target `bootstrap` | `tests/test_bootstrap_prefix.py`, `test_bootstrap_switch.py`, `test_m13_profile.py`; `bootstrap` validate/artefacto; `bootstrap-e2e`; AVD `mode=smoke`/`full` (pendiente de log) | Rebuild del catálogo completo; teléfono salvo cierre de hito |
| `scripts/termux-nix`, `scripts/termux-link.py`, `scripts/termux-nix-profile-hook` | `frontend`/`activation`, `estatico`+`integracion`, target `cache` | `tests/test_pkg_frontend.py`, `test_bootstrap_switch.py`, `test_activation.py`, `test_termux_link.py`, `test_m13_profile.py`, `test_snapshot_update.py`; **P0 M13 en AVD** (`ci/android-full.sh`) cuando corresponda; no ejecutar AVD en commits de docs | `build:<pkg>`/`catalog` global, build de Nix |
| `scripts/termux-nix-activate`, `scripts/profile-d-zz-termux-nix.sh` | `activation`, `estatico`+`integracion`, target `cache` | `tests/test_activation.py`, `test_pkg_frontend.py`, `test_m13_profile.py`; P0 M13 en AVD si cambia perfil/activación | Build/catálogo/publish |
| `scripts/gen-flake.py`, `ci/flake-eval.sh`, `nix/termuxpkgs/**`, `scripts/termuxpkgs-bundle.sh`, `**/*.nix`, `flake*` | `flake` (+`termuxpkgs`), `estatico`+`eval`, target `flake-eval`, `reevaluate=true` (`scripts/impact.py:174-185`) | `tests/test_gen_flake.py`, `tests/test_termuxpkgs.py`, `tests/test_impact.py`, `tests/test_ci_plan.py` + `ci/flake-eval.sh` en CI x86_64/aarch64; AVD `mode=smoke` o `full` solo si cambia bootstrap/flake instalado | Reconstruir paquetes, catálogo global |
| `scripts/ci-plan.py`, `ci/termux-packages.rev`, `ci/toolchain.conf`, `scripts/toolchain-id.sh` | plan/toolchain: recompila overlay/ambas archs según grafo (`scripts/ci-plan.py:189-202`; `scripts/impact.py:159-172`) | `tests/test_ci_plan.py`, `tests/test_impact.py`; `build.yml eval_only` primero; build focalizado/full según plan | Catálogo global salvo que el plan lo pida; AVD |
| `scripts/classify-autonomy.py`, `ci/s2-classify.sh` | clasificador S2 estático (sin build) | `tests/test_classify_autonomy.py`; `ci/s2-classify.sh` sobre store de prueba si hay cambio de lógica | Build/catálogo/AVD |
| `scripts/cache-validate.py` | `publish`+`cache`, `estatico`+`integracion`, `publish:validate`+`cache` | `tests/test_cache_validate.py`, `test_cache_index.py`, `publish:validate` | Build/catálogo/AVD |
| `scripts/verify-termux-index.sh`, `scripts/audit-catalog.py` | `catalog-generator`, `estatico`, `catalog:check` | `catalog:check`/auditoría focalizada | Build/cache/AVD |
| `scripts/pick-verifiable-path.py` | `cache`, `estatico`, target `cache` | `tests/test_pick_verifiable_path.py` + `publish:validate` | Build/catálogo/AVD |
| `scripts/validate-deb.sh` | `recipes`, `estatico` | `bash -n` + test de validación sobre un `.deb` de CI | Build/catálogo/AVD |
| `.github/workflows/**` | `workflows`, `estatico` | `lint` (sintaxis YAML/actionlint local si está disponible); validar el workflow tocado con `workflow_dispatch` controlado | Builds pesados salvo que el workflow cambie lógica de build/cache/catálogo |
| `keys/**` | `publish`, `estatico`+`global`, `publish:validate` | `publish:validate` + verificación de firmas y `trusted-public-keys` en un entorno limpio | Reconstruir catálogo o build |
| Ruta desconocida | `estatico` por defecto, nota de impacto | `lint` | Todo lo demás |

## Reglas para no ejecutar toda la matriz en cada commit

1. **Primero estático, siempre**: `lint` corre en push/PR
   (`.github/workflows/lint.yml:1-50`, con `python3 -m unittest discover -s
   tests -v`) y es el único obligatorio para cambios de docs, tests, workflows
   o desconocidos (`scripts/impact.py:61-66`; tests
   `tests/test_impact.py:30-43,110-120`).
2. **Calcular impacto antes de elegir targets**: ejecutar
   `python3 scripts/impact.py --git-range BASE..HEAD` y/o
   `python3 scripts/ci-plan.py --git-range BASE..HEAD`; usar `targets`/`levels`
   y no lanzar `catalog`/`publish`/`bootstrap`/`android-emulator` porque sí. Si
   el plan no incluye `build_focalizado`, no se construye ningún paquete.
3. **Un cambio de receta solo reconstruye su paquete**: `packages/<pkg>/**`
   → `build:<pkg>` focalizado (`scripts/impact.py:69-76`;
   `tests/test_impact.py:45-58`); `ci-plan.py` resuelve dependientes/arquitecturas
   y `build.yml` usa el plan (`tests/test_ci_plan.py:222-302`);
   `nix` incluye `libgc`/`libblake3` solo por dependencia de receta
   (`docs/CI-PIPELINE.md:38-55`).
4. **Reevaluar no es reconstruir**: cambios del conversor o expresiones Nix
   quedan en `eval`/`flake-eval`/`catalog:check`
   (`scripts/impact.py:78-93,164-185`); no disparan `build` ni `catalog`.
5. **P0 M13 no es por commit**: ejecutar P0 en AVD (`mode=full`,
   `ci/android-full.sh`) y benchmarks (`mode=bench`, `ci/android-bench.sh`) solo
   cuando cambien `scripts/termux-nix*`, hook/perfil, activación, bootstrap o
   flake, o en la puerta de hito/release. Agrupar las aserciones P0 en **una**
   sesión de AVD y una de teléfono (script único, `setsid`, log en disco); no
   repetir el teléfono por cada aserción. **No marcar PASS AVD sin log.**
6. **P1/P2 no bloquean commits ordinarios**: P1 se ejecuta al cerrar M14/M15 o
   cuando un cambio toque S2/`termuxpkgs`/flake outputs; P2 es mantenimiento
   periódico (release candidates, sync de catálogo, revalidación mensual). Si
   no hay evidencia de la precondición, se marca `pendiente`/`no ejecutado` y no
   se rellena con suposiciones.
7. **Escalada y parada**: si falla `lint` o un unit test, no se lanza AVD/build;
   si falla P0, no se pasa a P1/P2. Un fallo de infraestructura (red, mirror,
   Docker, límite API) se separa de un fallo de compatibilidad
   (`docs/CI-PIPELINE.md:134-140`). No se publican Releases ni se tocan
   secretos en PR (`docs/CI-PIPELINE.md:136`).
8. **Teléfono reanudable**: antes de lanzar P0/P2 en el SM-G781U, escribir la
   transacción completa en un script agrupado y ejecutarlo en background/log;
   el usuario puede desconectarlo (`AGENTS.md` de Termux/Nix; `HANDOFF.md:113-114`).
   El AVD es el laboratorio funcional por defecto
   (`HANDOFF.md:87-104`), con la salvedad de seccomp B20.

## Evidencia y huecos de esta matriz

- **Existe y está localizable**: tests unitarios (`tests/*.py`; `lint` incluye
  `python3 -m unittest discover -s tests -v`, `.github/workflows/lint.yml:45`;
  M13 `tests/test_m13_profile.py` 10 tests, `tests/test_snapshot_update.py` 6
  tests, M14 `tests/test_classify_autonomy.py` 34 tests, CI
  `tests/test_ci_plan.py`; M15 `tests/test_termuxpkgs.py`); `ci/flake-eval.sh`
  (run verde `49947196039` x86_64/aarch64; runs M12 en `PROGRESS.md:2322-2353`);
  `ci/android-smoke.sh`/`ci/android-seccomp.sh` (runs `49284041447`,
  `49289696685`, `49931016196`, `49932775844`; `PROGRESS.md:2113-2140,2354-2365`);
  `ci/android-full.sh` y `ci/android-bench.sh` **existen** (modos `full`/`bench`
  en `.github/workflows/android-emulator.yml:16-27`) pero su **ejecución AVD
  está pendiente** (`docs/ANDROID-VALIDATION.md:3-6`); `dev/device-validate-m11.sh`
  (teléfono M11), `dev/family-tests.sh`, `dev/bootstrap-e2e.sh`,
  `dev/upgrade-demo.sh`, `dev/user-envs-repro.sh`, `dev/device-syscall-probe.py`,
  `scripts/device-validate.sh`.
- **No existe todavía (propuesto en esta matriz)**: `dev/device-validate-m13.sh`,
  `ci/s2-smoke.sh`, `ci/m15-devshell.sh`, `ci/termuxpkgs-build.sh`,
  `ci/flake-historical.sh`, `ci/flake-remote.sh`, `ci/cli-compat.sh`,
  `ci/remote-builder.sh`. Cualquier resultado de estas filas debe registrarse
  como `PENDIENTE`/`NO EJECUTADO` hasta que exista comando y salida real.
  Los antiguos `ci/android-m13.sh` y `scripts/bench-m13.sh` **no existen**:
  fueron sustituidos por `ci/android-full.sh` y `ci/android-bench.sh`.
- **Fuera de la matriz (no aplicable)**: `nix-channel`/nixpkgs GNU/Linux,
  NixOS/`nixosConfigurations`/systemd y daemon multiusuario (`TESTING-RESULTS.md:57-64,113-116`;
  `docs/COMPATIBILITY.md` §E).
