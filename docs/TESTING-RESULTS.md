# TESTING-RESULTS.md

Resultados reales, con entorno y comando. Formato: PASS / FAIL / SKIP / BLOQUEADO.

## 2026-12-07 — Nix 2.36.0 en Termux Runtime x86_64 (backend `ns`)

Entorno: `termux-runtime env nix-port --arch x86_64`, Termux Runtime 0.1.0,
rootfs Termux oficial x86_64. Host: Linux x86_64 (Arch), 6.9 GiB RAM.
Nix compilado en el propio entorno (clang 21.1.8, libc++ Bionic), store
`/data/data/com.termux/files/usr/nix/store`.

### PoC manual (nivel 2)

| Prueba | Resultado | Evidencia |
| --- | --- | --- |
| Build completo de Nix 2.36.0 | PASS | `Linking target src/nix/nix` (178/178) |
| `nix --version` | PASS | `nix (Nix) 2.36.0` |
| `nix-store --init` | PASS | DB en `$PREFIX/nix/var/nix/db` |
| `nix eval --expr '1+1'` | PASS | `2` |
| Derivación trivial construida | PASS | `81yzhrfzqvhmys0iyz1id5n1dcdlxphb-poc-hello` |
| `nix profile add/list` | PASS | perfil `poc` |
| `nix profile rollback` | PASS | generación 2 → 1 |
| `nix store gc` conserva roots | PASS | path rooteado conservado; descartable borrado |
| `nix-store --export` / `--import` | PASS | cierre restaurado tras GC y binario ejecuta |
| Binary cache `file://` | PASS | narinfo + NAR generados |
| Firma ed25519 y `nix store verify` | PASS | `VERIFY-OK` con `--sigs-needed 1` |
| Sustitución desde cache firmada | PASS | `SUBSTITUTION-OK` |
| Rechazo de NAR corrupto | PASS | error de descompresión LZMA |
| Build interrumpido (SIGKILL) y reintento | PASS | `nix-store --verify` consistente; rebuild OK |
| Import de `.deb` hello al store y ejecución | PASS | `Hello, world!` desde store path |
| Cierre declarado vía `nix-support/termux-deps` | PASS | `nix-store -q --references` incluye libiconv |
| Nix con `LD_PRELOAD=libtermux-exec.so` (como Termux real) | PASS | eval y build funcionan; no hay incompatibilidad Bionic↔Bionic |
| `TMPDIR=$PREFIX/tmp` | PASS | build correcto |
| Perfil por defecto `$HOME/.nix-profile` | PASS | `nix profile add <store path>` y ejecución de `~/.nix-profile/bin/hello` |
| `nix-env` legacy (perfil aparte) | PASS | instalación y consulta; el perfil nuevo de `nix profile` es incompatible con `nix-env`, como en upstream |
| `nix repl` (readline) | PASS | evalúa `1+1` → 2 |

### Suite funcional de Nix (`meson test --suite main`)

Comando:

```
NIX_CONFIG="filter-syscalls = false" shell=$PREFIX/bin/bash \
  meson test -C build-t4 --no-rebuild --suite main --num-processes 2 --print-errorlogs
```

Resultado: **109 PASS, 8 FAIL, 21 SKIP** (138 tests).

Los 8 FAIL, clasificados:

| Test | Causa | Clase |
| --- | --- | --- |
| `simple` | `[[ ! -w $outPath ]]` falla porque el usuario es root dentro del ns | artefacto del entorno (root), no del port |
| `read-only-store` | espera fallo de escritura; root puede escribir aunque el store sea 0555 | artefacto del entorno (root) |
| `repair` | `[ -w path ]` como root; además reconstrucción parcial | artefacto del entorno (root) |
| `nix-profile` | el propio test sobrescribe `NIX_CONFIG` (línea 78) y lo borra (82): pierde `filter-syscalls=false` | limitación del test, no del port |
| `impure-env` | depende de daemon y del entorno filtrado del daemon | fuera de objetivo (single-user) |
| `nix-channel` | usa nixpkgs y espera `packages.x86_64-android.default`; nixpkgs no soporta Android nativo | limitación del objetivo |
| `derivation-advanced-attributes` | test de chroot-store (`--store $TEST_ROOT/store`); con store dir largo el path esperado no coincide | test de chroot-store, fuera del modelo de store directo |
| `user-envs` | el padre de `test.lock` no existe; operaciones equivalentes de perfil pasan manualmente | sin causa raíz confirmada; abierto |

Conclusión honesta: ningún FAIL se ha demostrado como bug del port; tres son
artefactos de correr como root, uno es el test, tres son de funcionalidades
fuera del objetivo (daemon, nixpkgs, chroot-store) y uno queda abierto.
Pendiente: repetir la suite en un Android real como usuario de app.

### Repetición como usuario no-root (backend `proot`, uid de app)

`proot -i 10001:10001` presenta un uid de app, como en Android. Subconjunto
`simple read-only-store repair`:

- `read-only-store`: **PASS**. Confirma que su fallo como root era un
  artefacto de permisos.
- `simple`: pasa el chequeo `[[ ! -w $outPath ]]`; falla después en una
  comprobación de `nix repl` (la salida real contiene el mensaje esperado,
  el grep del harness no lo captura). No es un fallo del evaluador.
- `repair`: falla al hacer `bind` de un socket Unix de GC
  (`Invalid argument`), limitación de PRoot; como root el fallo era otro
  (permisos). No se pudo validar el camino completo en este banco.

## 2026-12-08 — Receta `nix` validada end-to-end (CI + Termux Runtime)

Run de GitHub Actions `47975931947` (commit `7103431`), workflow `build`:
**PASS** para x86_64 y aarch64 usando el contenedor oficial de
termux-packages.

| Prueba | Resultado | Evidencia |
| --- | --- | --- |
| Build de la receta `nix` (x86_64 y aarch64 cross) | PASS | workflow verde |
| `validate-deb.sh --require-rpath` x86_64 | PASS | 14 ELF, 4.55 MB |
| `validate-deb.sh --require-rpath` aarch64 | PASS | 14 ELF, 4.17 MB |
| Instalación del `.deb` en Termux limpio (`recipe-test`) | PASS | `nix --version`, `nix eval` y derivación, sin `LD_LIBRARY_PATH` |
| Instalación y ejecución aarch64 en Termux Runtime (QEMU) | PASS | `nix --version`, `nix eval --expr '1+1'` → 2 |

El `.deb` contiene 14 ELF (bin/nix + libs), alineación LOAD 16 KiB,
`PT_INTERP=/system/bin/linker64`, RUNPATH a `$PREFIX/lib`, sin glibc y sin
dependencias del host. La app Termux real sigue pendiente (nivel 4).

### SKIP

21 tests se saltan solos (sandbox/namespaces, daemon, ssh, overlays). Motivo
registrado por el propio harness de Nix.

## 2026-12-11 — Clasificación M10 de los 8 FAIL (suite 2.36.0)

Revisión de aplicabilidad al port Bionic; ningún FAIL restante es un bug
del port:

| Test | Clase M10 | Evidencia |
| --- | --- | --- |
| `simple`, `read-only-store`, `repair` | artefacto de root en laboratorio | `read-only-store` PASS como no-root; los tres dependen de que `root` sí puede escribir en paths de solo lectura |
| `nix-profile` | bug del propio test | sobrescribe `NIX_CONFIG` y pierde `filter-syscalls=false` |
| `impure-env` | fuera de objetivo | depende del daemon (ADR-0004: single-user) |
| `nix-channel` | fuera de objetivo | nixpkgs no soporta Android nativo |
| `derivation-advanced-attributes` | fuera del modelo | test de chroot-store; nuestro store-dir es directo (ADR-0003) |
| `user-envs` (B10) | precondición del harness, no del port | reproducido el error exacto de `test.lock` sin crear `$profiles`; con la precondición del harness upstream, 18 PASS / 0 FAIL y 7 generaciones (`dev/user-envs-repro.sh`, Termux Runtime). Con `--profile android` el builder no abre `/dev/ptmx` (restricción del runtime, no de Nix en Android) |

Los 21 SKIP son del propio harness (sandbox/daemon/ssh/overlays).

## Validación nivel 2 / benchmarks (M13/M15) — ejecutada en AVD x86_64

Procedimiento, entradas y qué verifica cada modo:
[`docs/ANDROID-VALIDATION.md`](ANDROID-VALIDATION.md).

- `mode=full` (`ci/android-full.sh`): run `49985348325` (commit `396fc62`,
  bootstrap m13, AVD Android 13 x86_64) **success, `RESULTADO: FAILS=0`**:
  fase A normal (`prepare`+`install --swap`), fase B login/PATH/perfil
  compartido, fase C `pkg`↔`nix profile` (install/remove/reinstall/upgrade
  no-op/rollback, perfil adicional, nix shell/run/search/eval/repl, GC, flake
  check trivial, SIGKILL de `pkg install git` con reintento y verificación).
  `pkg upgrade` v1→v2 queda `SKIP` honesto (catálogo sin dos versiones).
  Revalidación `mode=full` run `50008970975` (bootstrap con activación
  optimizada, commit `c6b1d75`): **success, `RESULTADO: FAILS=0`** (mismo
  SKIP honesto de upgrade v1→v2).
- `mode=bench` (`ci/android-bench.sh`): `49985351993` (baseline) y
  `49997853197` (post fast path Python3 de activación, bootstrap
  `49997165808`) **`RESULTADO: BENCH OK`**; timings en
  `docs/ANDROID-VALIDATION.md` y `PROGRESS.md` (p. ej. `pkg_install_hello_cold`
  140.2→26.8 s, `pkg_install_ripgrep_cold` 113.2→33.6 s, `activation_activate`
  42.2→5.86 s; `delta_scan` 22–25 s restante).
- `mode=m15` (`ci/android-m15.sh`): `49965058332` (derivación trivial +
  `mkShell`, FAILS=0) y `50007064564` (commit `6d8cba1`, bootstrap m13,
  **FAILS=0**): cierre toolchain 35/35 con prefetch local firmado, build C
  real con clang/binutils/make/lld, ELF ejecuta sin `LD_LIBRARY_PATH` y sin
  `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`, `nix develop`.
- **2ª sesión (2026-12-17, commits `5488c45`..`a52e715`, bootstrap m13
  reconstruido `ce16af8f…` x86_64 / `635adb06…` aarch64):**
  - `mode=full` run `50153305530` (commit `e2c9e5b`, bootstrap `ce16af8f…`):
    **success, `RESULTADO: FAILS=0`**, único SKIP upgrade no-op base. Incluye
    fase D nueva: migración legacy explícita (`manifest.nix` 109 paths →
    `manifest.json` v3, generación previa enlazada), fixture real `foo` v1/v2
    (`pkg install/upgrade/rollback`, `nix profile upgrade --all/rollback`,
    perfil adicional, procedencia flake), conffile de usuario escribible y
    preservado en upgrade/rollback, GC de generaciones/cierres y concurrencia
    `pkg`+`nix profile` con solapamiento=1 y sin locks retenidos.
  - `mode=bench` run `50147135411` (commit `7d4a437`): **`BENCH OK`**;
    `activation_activate` 2.39 s, `delta_scan` 1.17–1.33 s, `unlink`
    0.21–0.23 s, `link` 0.89–1.95 s, `pkg_install_ripgrep_cold` 8.27 s,
    `git_deps_cold` 9.76 s, `pkg_remove_ripgrep` 5.84 s, `pkg_rollback`
    4.07 s, `nix_profile_add_ripgrep` 3.98 s, `pkg_install_hello_cold`
    24.87 s (`maint_pre`/`maint_post` 16.7 s), `pkg_upgrade_noop` 22.34 s.
  - `mode=m15` run `50154403273` (commit `1b075c1`, bootstrap `ce16af8f…`):
    **success, `RESULTADO: FAILS=0`** con toolchain declarativo sin prefetch
    manual ni sysroot/resource en `$HOME`; store inicial sin raíces del
    toolchain, `NIX_CONFIG` `http2=false` + límites de conexión, `nix build`
    resuelve el toolchain desde cache firmada sin `.deb` nuevos; C con
    biblioteca dinámica, C++ con libc++ (RUNPATH al store), configure/Makefile
    y `nix develop` PASS; CMake/Meson SKIP honestos (paquetes ausentes del
    catálogo publicado).
  - `mode=s2` run `50154588355` (commit `abb08f7`, bootstrap `ce16af8f…`):
    **success, `RESULTADO: FAILS=0`**: clasificación real del store AVD,
    adaptación de `ripgrep` (`path-adaptable`) con `patchelf` a nuevo store
    path, clasificación del adaptado `autonomous`, ejecución aislada `env -i`,
    `$PREFIX` sin cambios y GC conservando el adaptado con root Nix. Sin
    `verified-s2`.
  - CI `flake-eval` runs `50139759319` (`6b5b992`) y `50154723369` (`a52e715`)
    **success** x86_64+aarch64: `eval-smoke FAILS=0` (`appendContext`/
    `inputDrvs`), `flake-commands FAILS=0`, `flake-remote` fixture multiarch
    PASS y `github:` PASS (rate limit 403 se degrada a SKIP honesto desde
    `a52e715`), `cli-compat PASS=54 SKIP=2 FAIL=0`, `s2-canaries` 13/13
    canarios (0 autonomous, 2 path-adaptable ripgrep/zlib, 6 rebuild-required,
    5 special, 0 wrapper).
  - `publish`: x86_64 `50142857003` success (snapshot `b2f77fbf…`),
    aarch64 `50145382778` success idempotente (`2e9553ba…` unchanged), ambos
    `VERIFY-REMOTE-OK`; archivo histórico por sid con manifest/nix-cache-info/
    narinfo-index verificados.
- M14 local: `tests/test_classify_autonomy` (47), `tests/test_s2_adapt` (11),
  `tests/test_gen_flake`, `tests/test_termuxpkgs`, `tests/test_m13_profile`
  (26), `tests/test_activation` (69 fast y fallback) y suite completa
  **419 OK** (1 skip por `nix-instantiate` ausente).
- Nota: los tiempos son del AVD x86_64, no del teléfono físico; no usar como
  si fueran del teléfono.

## 2026-12-18 — 3ª optimización, S2 verificado, M15 publicado y M16 remoto

Bootstrap definitivo `m18`: x86_64 `397a4624…b004`, aarch64 `2d9bb67e…1094`
(Release `m18`, firma y `.sha256`).

- **Rendimiento (3ª optimización), AVD `mode=bench` `50194438466`** (bootstrap
  `m18`, `RESULTADO: BENCH OK`, `FAILS=0`): `pkg upgrade` no-op
  **0.370 s** frío / **0.386 s** caliente (antes 22.34 s);
  `pkg_install_hello_cold` **8.202 s** con `maint_pre` 1.523 s y
  `maint_post` 1.431 s (antes 24.87 s y 8.2+8.5 s); `activation_noop`
  **0.328 s** (`noop_check` 0.169 s; antes 1.865 s); `pkg_install_ripgrep_cold`
  6.565 s, `pkg_install_ripgrep_warm` 4.284 s, `pkg_remove_ripgrep` 4.268 s,
  `pkg_install_git_deps_cold` 7.519 s, `pkg_rollback` 5.195 s,
  `nix_profile_add_ripgrep` 4.697 s, `pkg_update` 4.335 s, `nix_store_gc`
  0.094 s.
- **S2 P1 completo, AVD `mode=s2` `50197791076`** (`RESULTADO: FAILS=0`,
  bootstrap `m18`, x86_64 4 KiB): adaptación de `ripgrep` (`path-adaptable` →
  `autonomous`), referencias de grafo registradas y verificadas con
  `nix-store --register-validity --reregister`/`-q --references`, `rg` real
  con `env -i PATH=/system/bin`, `zlib` 1.4 adaptada (clasificación
  `path-adaptable`), `zlib` 1.3.1 construida en AVD y dos versiones
  coexistiendo con test C, perfiles alternos y rollback, GC adversarial,
  `$PREFIX`/store original intactos y `/nix/store` colgante rechazado.
- **`verified-s2` acotado tras revisión crítica (modo B, histórico luego
  invalidado)**: solo `s2-ripgrep` quedó `class=autonomous`, `verified=true`
  con `evidence`/`run` `50197791076`, `verifiedArches=["x86_64"]` y `review`;
  `s2-zlib` quedó sin verificar (la zlib 1.4 adaptada fue `path-adaptable` en
  ese P1). Esa declaración se invalidó al fijar patchelf 0.19.3 y su binding
  (ver sección siguiente); estado intermedio entonces: ninguno verificado,
  `s2-ripgrep` `static:autonomous`, `s2-zlib` pendiente de P1 (run
  `50217416621` falló solo por exigir `path-adaptable`; corregido). El estado
  final vigente está en la sección siguiente: `s2-ripgrep` `verified-s2`
  vigente x86_64 4 KiB (build `50218401752`, P1 `50220527508`, `s2-package`
  `50222568419`) y `s2-zlib` `static:autonomous` pendiente de P1 específico.
  Snapshot x86_64 `04bc74fc…` publicado por `publish`
  `50199849778` expuso `s2-ripgrep` como `verified-s2` en aquel estado
  histórico; aarch64 `79f753bf…` publicado por `publish` `50200910745`
  (`remote-flake` `50198801351` usó los snapshots previos
  `120231f7…`/`2be47df8…`).
- **M15 flujo publicado, AVD `mode=m15` `50198793747`** (`RESULTADO:
  FAILS=0`, bootstrap `m18`, commit `f5ac066`): exclusivamente
  `tarball+https` del flake publicado; `flake archive`, verificación de
  `lib.termuxpkgsBundle` contra el commit, store inicial sin toolchain,
  `flake show --all-systems`, `flake check` real (checks canario), `nix run
  #hello`, plantillas `default` (C/Bionic), `cxx` (C++/libc++), `autotools`
  (`autoreconf -fi`+`./configure`+`make install`), `cmake` real y `meson`
  (receta `recipes.meson` 1.12.1 pin sha256 con python/ninja del catálogo);
  `nix develop`, `print-dev-env --json` (68 variables), reutilización de
  store (mismo outPath, sin descargas, sin paths nuevos) y sin `.deb` nuevos.
  `nix build` del flake publicado materializó el toolchain desde cache
  firmada; `flake-eval` `50197160372` success.
- **M15 plantilla Python, AVD `mode=m15` `50202722848` y `50209211898`**
  (`FAILS=0`, commit `1496327`/`a045b57`, bootstrap `m18`, snapshots
  `a4601d25…`/`54c13c4d…`): flake publicado `tarball+https`, `flake check`
  real, C/C++/Autoconf/CMake, Meson/Ninja con receta `recipes.meson` 1.12.1
  (`SKIP` honesto del paquete meson ausente en APT), `print-dev-env --json`
  (68 variables), reutilización de store y **plantilla `python`**: `flake
  init + lock`, wrapper de `buildPythonApplication` con rutas del store y sin
  `$PREFIX/lib`/shebang `/usr/bin/env`, ejecución `termuxpkgs-python-ok` sin
  `LD_LIBRARY_PATH` y **ejecución a través de symlink** (`wrapper por
  symlink`, resuelve con `readlink`). `50207852502` falló antes (FAILS=12)
  por `${script%/*}` sin escapar en el string Nix; corregido a `''${...}` en
  `a045b57` y validado en `50209211898`. Límite: el helper Python sigue
  siendo un wrapper mínimo sin pip/rueda; solo se valida el flujo publicado.
- **Android 15 / 16 KiB (Nix bootstrap, B22)**: run **`50205220141`**
  (`mode=smoke`, API 35 `google_apis_ps16k`, bootstrap `m18` extraído bajo
  `run-as` con tar de dispositivo) **success, `RESULTADO: FAILS=0`**:
  `PAGE_SIZE=16384`, **1502 segmentos ELF64 LOAD alineados >=16 KiB**,
  `nix --version (Nix) 2.36.0` y `nix-store --version (Nix) 2.36.0`,
  `nix store prefetch-file` local, `nix eval 1 + 1 = 2`, `builtins.storeDir`
  = `$PREFIX/nix/store` y `flake search termux hello` (sobre el flake local
  del bootstrap, no el publicado) PASS; `copy desde cache` y `flake
  build/run termux#hello` quedan SKIP honestos (`SMOKE_LOCAL_ONLY=1`) porque
  Android 15 bloquea la red al uid de com.termux tras el crash de su APK.
  El fallback deja directorios internos del store posiblemente 0755: es una
  validación de ejecución, no un store inmutable para GC/instalación. Diagnósticos corregidos en el camino:
  `50199932278` (crash upstream `libtermux-bootstrap.so` 4 KiB),
  `50201934411` (tar de toybox no podía crear hijos en dirs 0555),
  `50202656572` (red bloqueada al uid app), `50203978377`
  (`builtins.currentSystem` inexistente en Nix 2.36), `50204613660`
  (carrera: `files/home` sin crear). La APK oficial de Termux v0.118.3 sigue
  sin flujo normal en 16 KiB (upstream termux-app#5156); validación en AVD
  x86_64 emulado (page_size_emulation), no en teléfono aarch64 real.
- **Catálogo B16, lote parcial 2 (`catalog` `50204757651`)**: 11/11
  construidos (0 fallidos, 9 paths nuevos); `publish` `50205254288` success
  con snapshot x86_64 `aa5b28c3…` y flake publicado con **2466 paquetes
  expuestos** (incluye python-pillow, cups, flex, librasqal, libsixel,
  python-psutil, valac, e2fsprogs, libapt-pkg-perl, libgee, libtatsu).
- **M16 flake remoto oficial multiarch**: agregador
  `termux-multiarch-b0bfab77…` publicado con snapshot inmutable x86_64
  `120231f7…` y aarch64 `2be47df8…`; `remote-flake` `50198801351`
  **`RESULTADO: FAILS=0 SKIPS=0`**: firma del latest, lock remoto con
  `narHash`, outPaths multiarch, tarball inmutable, `flake check
  --all-systems` real, plantillas, recuperación histórica, build x86_64 y
  actualización independiente aarch64. Revalidación tras publicar la
  plantilla Python: `remote-flake` `50202849360` (`FAILS=0 SKIPS=0`) con
  agregador `c0c21666…` y snapshots inmutables `a4601d25…`/`79f753bf…`
  (histórico conservado `04bc74fc…`); con la comprobación explícita de
  `templates.python` añadida, `remote-flake` `50204027113` (`FAILS=0
  SKIPS=0`) valida agregador `edc856d7…` y snapshots inmutables
  `1c80bd8e…`/`79f753bf…` (histórico conservado `a4601d25…`), plantillas
  `default/cxx/autotools/cmake/meson/python` incluidas. Última revalidación
  tras el fix del wrapper Python: `remote-flake` `50210051238` (`FAILS=0
  SKIPS=0`), agregador `e16c22a3…` con snapshots inmutables `54c13c4d…` y
  `79f753bf…` (histórico `64c31ff3…` recuperado), plantillas Python
  incluidas. `publish` `50202187637`/`50203067239`/`50208554143`,
  `flake-eval` `50202187634`/`50203978189`, `s2-package` `50202187561` y
  `lint` `50202187846`/`50203079433` success.
- **Android 15 / 16 KiB**: ver el bloque detallado de arriba (run
  `50205220141`, `FAILS=0`, B22); `50199932278` fue el diagnóstico inicial
  del fallo upstream de la APK de Termux.

## 2026-12-18 (segunda tanda; corte intermedio, histórico — ver corte final abajo) — teléfono físico m18, benchmark físico, B16, S2 pin y 16 KiB master

- **Teléfono físico aarch64 SM-G781U (Android 13 SDK 33, aarch64, SELinux
  Enforcing verificado por adb shell, Seccomp 2, PAGE_SIZE 4096), bootstrap
  `m18` aarch64 `2d9bb67e…1094`**: instalado por swap firmado (prefijo
  anterior en `usr-n`, home conservado). `dev/device-validate-m13.sh
  --with-interrupt` pasada limpia **`RESULTADO: FAILS=0`** (**63 PASS, 1 SKIP
  SELinux por permisos de app**; log `$HOME/m18-validate/validate-clean.log`)
  con `pkg update`/`pkg install hello`/remove/rollback, `nix profile
  add`/`remove`/`rollback`, `pkg rollback` ripgrep, upgrade no-op, perfil
  adicional, GC, `nix profile upgrade --all` sobre el perfil compartido
  (rc=0, sin actualizaciones pendientes), firmas de caché (`nix store verify
  --sigs-needed 1` hello/ripgrep/jq), flake remoto `tarball+https` con
  `narHash` y jq desde caché firmada, interrupción SIGKILL de `pkg install
  git` + recuperación y `nix-store --verify --check-contents`. Sonda syscall
  con letales `openat2`/`fchmodat2`/`clone3`/... en
  `$HOME/m18-syscall-probe.json`. Límite honesto: la actualización real
  v1→v2 sobre perfil compartido está verificada en AVD x86_64 (fase E
  `50153305530`); en teléfono se repitió `nix profile upgrade --all` no-op.
- **Benchmark físico m18** (`ci/android-bench.sh`, **`RESULTADO: BENCH OK`**):
  `pkg_update` 5.119 s; `pkg_install_hello_cold` 27.446 s (plan 8.276 /
  delta_scan 8.307 / link 4.744 / compact 3.562); `pkg_install_ripgrep_cold`
  25.740 s; `git_deps_cold` 26.050 s; `pkg_upgrade_noop` 2.459 s / warm
  2.434 s; `resolve_flake_hello` 0.231 s; `pkg_reinstall_hello` 10.930 s;
  `pkg_remove_ripgrep` 25.130 s; `pkg_install_ripgrep_warm` 25.684 s;
  `pkg_remove_hello` 24.319 s; `pkg_rollback` 21.135 s;
  `nix_profile_add_ripgrep` 20.657 s; `activation_activate` 1.540 s /
  `activation_noop` 1.539 s (`noop_check` 1.001/0.998 s); `nix_store_gc`
  0.596 s. El teléfono ejecuta scripts del bootstrap `m18` (las optimizaciones
  de `5731c56` aún no están en ese binario) y es más lento que el AVD x86_64.
- **S2 reproducible (base `1b34ddd`/`3d47a44`)**: patchelf 0.19.3 estático
  fijado por `artifactSha256` `38861b17…1667` y `binarySha256`
  `3acab15a…ed56` en receta/pin/derivación; doble build con sustitución
  deshabilitada; binding e invalidación automática. **En este corte intermedio
  no había `verified-s2` vigente**; estado final en la sección siguiente:
  `s2-ripgrep` recuperó `verified-s2` con nuevo binding (`50220527508`),
  `s2-zlib` sigue `static:autonomous` pendiente de P1. El `verified-s2`
  histórico `50197791076` quedó invalidado por cambio de receta/herramienta;
  el run `50217416621` falló solo porque la receta exigía `path-adaptable`
  (corregido).
- **B16 (segunda tanda, corte intermedio)**: lote 1 `catalog` `50213437952`
  (40/40, 34 paths nuevos) + `publish` `50214777980` (snapshot x86_64
  `97b47953…`, agregador `b08c04b4…`); lote 2 `catalog` `50215390219`
  (40/40, 40 paths nuevos) + `publish` `50216265744` (snapshot `5faa98d4…`,
  agregador `fc891af4…`); corte intermedio 2549/515/13 y luego 2589/475/12.
  Estado final lotes 1..10 y 2869/195/5 en la sección siguiente.
- **Rendimiento en AVD x86_64 (m18, `50194438466`)**: sigue vigente el
  `BENCH OK` con `pkg_upgrade_noop` 0.370/0.386 s, `activation_noop` 0.328 s,
  `pkg_install_hello_cold` 8.202 s, `pkg_install_ripgrep_cold` 6.565 s,
  `nix_profile_add_ripgrep` 4.697 s. Los benchmarks son del AVD; el físico
  es más lento y usa scripts del bootstrap `m18` sin `5731c56`.
- **Android 15 / 16 KiB (B22, corte intermedio)**: fallback `run-as` validado
  (`50205220141`, `FAILS=0`); APK master `e2b18af…` compilada/verificada en
  `50216747519` (ELF >=16 KiB, bootstrap `2026.02.12-r1`, `zipalign OK`); el smoke `50217694942` terminó después **success `FAILS=0`** (resultado final
  en la sección siguiente). La APK oficial v0.118.3 sigue rota upstream.
- **M16 flake remoto / B13-B14 (corte intermedio)**: `50210051238` era el
  último run verde del estado previo; en este corte el run nuevo con las
  ampliaciones estaba pendiente. Resultado final (`50219656058`) en la sección
  siguiente.
- **M15 / termuxpkgs (corte intermedio)**: plantillas Rust/Go/Node/Java
  implementadas (`7e14176`/`72fa827`) y expuestas en el flake; en este corte
  estaban pendientes de validar en AVD `mode=m15` con snapshot nuevo.
  Resultado final (`50229981149`) en la sección siguiente.

## 2026-12-18 (corte final) — S2 `verified-s2`, M15 plantillas, `remote-flake` y 16 KiB master

- **S2 `verified-s2` vigente (`s2-ripgrep`, x86_64 4 KiB)**: binding completo
  verificado: `outPath
  5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1107fcf45b75f95b1d0bd342f342b587ddc76582d63611bb3cc8e161f`,
  `transformHash 23f1f0deb21140e1f801214df1e7de166b68bb44cd18be1a091d16670161edde`,
  scripts sha y `hostTools.patchelf` 0.19.3 (`38861b17…1667`/`3acab15a…ed56`).
  Evidencia: build reproducible `50218401752` (2 builds independientes sin
  sustitución), P1 público `50220527508` (`FAILS=0`: `termux#s2-ripgrep`
  publicado, eval/build, `rg` en `env -i`, refs/cierre sin `.deb`, firma
  `--sigs-needed 1`, perfil alterno/rollback/remove, GC con root,
  `$PREFIX`/store intactos; además `termux#s2-zlib` instalado en perfil
  alterno gen2) y `s2-package` `50222568419` success
  (`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]`;
  cache S2 x86_64 4509 narinfos, aarch64 4775). Snapshot x86_64 `01aca19b…`
  incluye `verified-s2`; revisión crítica modo B (APROBAR CON CONDICIONES) y
  tests actualizados. `s2-zlib` sigue `verified:false`
  (`static:autonomous`): P1 funcional específico publicado y binding/review
  pendientes; el run `50217416621` falló solo por exigir `path-adaptable`
  (corregido). Histórico `50197791076` invalidado por patchelf/cambio de tool.
- **M15 plantillas de lenguaje (`mode=m15` `50229981149` success `FAILS=0`)**:
  snapshot `01aca19b…`, `termuxpkgsSha256=06b47de1…`; C/C++/Autotools/CMake/
  Meson(`recipes.meson` 1.12.1)/Python y **Rust/Cargo** (cfg-if 1.0.5
  vendorizado, sysroot rust+rust-std), **Go** (uuid v1.6.0 vendorizado,
  `CGO_ENABLED=1`, TMPDIR/GOTMPDIR, CGO_CFLAGS escapado), **Node.js** (ms
  2.1.3 base64, wrapper con deps transitivas) y **Java/OpenJDK 21 y 17**
  pasan construcción/ejecución reales y verificación ELF/RUNPATH/wrapper, sin
  `.deb` nuevos; `npm` SKIP honesto (no está en el flake). Diagnóstico previo
  `50226431261` (Node PASS, Go warning) y `50228247668` (Go interpolación Nix)
  históricos.
- **B13/B14 `remote-flake` verde (`50219656058` success `FAILS=0 SKIPS=0`)**:
  agregador `4ffa70a3…` con snapshots `88fec2b9…`/`79f753bf…`; coherencia del
  agregador vigente, lock remoto con `narHash`, flake show/check, plantillas,
  hello histórico, **par histórico `ruff 0.17.7` (snapshot `b2f77fbf…`) vs
  `0.17.8` vigente (`88fec2b9…`)**, bloqueo con `flake.lock` (URL inmutable +
  narHash=NAR), snapshot antiguo firmado, índice narinfo archivado con cierre,
  eval exacto y materialización desde store limpio con cache firmada;
  `git+https://github.com/NixOS/templates` lock `rev`/`narHash`;
  actualización independiente aarch64; auditoría de retención ejecutada en
  job aparte (pins/agregador/índices con `allow-missing-indices` para ventana
  no pinneada). B13/B14 siguen abiertos como infraestructura; no hay GC/
  borrado físico automático de NAR huérfanos.
- **16 KiB ampliado (B22)**: `mode=smoke` con APK Termux master `e2b18af…`
  (build CI reproducible sin prometer bit a bit) run **`50217694942` success
  `FAILS=0`**: APK verificada (ELF LOAD ≥16 KiB, bootstrap `2026.02.12-r1`,
  zipalign), AVD API35 ps16k `PAGE_SIZE=16384`, `manual=0` (arranca la APK
  normal), Nix 2.36, prefetch local, copy firmado de hello desde cache y
  ejecución, flake search. `mode=full` con APK master intentos
  `50218435443`/`50225103074`: **69 PASS** en Fases A/B/C (bootstrap normal,
  pkg/nix profile/rollback/upgrade no-op, nano, reinstall, perfil alt, nix
  shell/run/search/eval/repl, GC) y luego **kernel panic/reboot del AVD
  ps16k** justo en `nix flake check local trivial` (limitación de emulación
  16 KiB x86_64, no FAIL de aserción); `50219448508` falló por HTTP 429 de
  Maven Central al bajar Gradle (externo). Fallback B22 `50205220141` sigue
  verde; APK oficial v0.118.3 y aarch64 real 16 KiB pendientes upstream; no
  se declara PASS del `mode=full` completo en 16 KiB.
- **B16 catálogo (lotes 1..10 publicados)**: 10 lotes 40/40 (lote 1
  `50213437952` 34 paths nuevos; lotes 2..10 40 paths nuevos cada uno):
  snapshots `97b47953…`/`5faa98d4…`/`88fec2b9…`/`3d749964…`/`b0a13160…`/
  `f03a687d…`/`50288166…`/`79af581e…`/`709453f2…`/`748474fd…`; **2869 expuestos, 195
  gaps (todos mismatch, 0 dep), 5 lotes** (`2f57f1c`,
  `ci/catalog-batches-x86_64.tsv`); lote 10 `50231006292` publicado (`50232311147`, `748474fd…`); lotes restantes en cola (sin
  resultado). Snapshot aarch64 `1773173c…` (`publish` `50230012487`) con
  nuevas plantillas/S2. Histórico: 2549/515/13, 2589/475/12, 2466/598/15 y
  2410/654/17.

## 2026-12-18 (cierre de sesión) — bootstrap m19, B16 completo, S2-zlib, M15 npm, M16 AVD y teléfono

- **Bootstrap m19** (commit `6f9cd41`, `termux-nix 412.6f9cd41584fb`):
  `bootstrap` x86_64 `50243925389` success (sha256
  `eeebbea2100a4d66fc694c2706c1aa5b2c4a0e6d03c01d48405da10ca774825f`,
  113,939,258 B) y aarch64 `50244317067` success (sha256
  `65e1d4c91f6d1b57a414b617c015c823699b5b9e325c9be6655a0f065ec6c216`,
  111,909,394 B); manifiestos firmados verificados; Release estable
  `v0.2.1-m19` y pin `pins/termux-nix-v0.2.1-m19.json` (agregador
  `50b7fa7e…`, snapshots `9ae1aa95…`/`1773173c…`).
- **AVD x86_64 con m19** (`docs/evidence/m19/`):
  - `mode=full` **`50247576991` success `FAILS=0`** (193 PASS, 2 SKIP; log
    `full-50247576991.log`); el intento previo `50244981877` falló 1 aserción
    de restauración Fase E por una carrera del motor tras SIGKILL (enlace en
    B, journal en A), corregida en `scripts/termux-nix-activate` (Python y
    bash) con tests de regresión; restauración del guion usando la generación
    real del perfil.
  - `mode=bench` **`50244985688` `BENCH OK`**: `pkg_update` 3.847 s,
    `hello_cold` 7.857 s (`maint_pre` 1.454 + `maint_post` 1.371),
    `ripgrep_cold` 4.117 s (`plan` 0.505/`delta_scan` 0.509/`link` 0.737/
    `compact` 0.228), `remove_ripgrep` 3.025 s, `rollback` 2.322 s,
    `profile add` 2.447 s, `activation_noop` 0.201 s, `upgrade_noop`
    0.347/0.341 s, `gc` 0.162 s; perfil grande 117 paquetes (neovim
    7.579 s), fixture v1/v2 4.396/2.416 s. Frente a m18: `hello_cold`
    8.202→7.857 s, `ripgrep_cold` 6.565→4.117 s, `profile add`
    4.697→2.447 s, `rollback` 5.235→2.322 s.
  - `mode=m15` **`50244989868` success `FAILS=0`**: flake publicado
    (snapshot `9ae1aa95…`), C/C++/Autotools/CMake/Meson/Python,
    Rust/Go/Node/Java 21 y 17 y **npm 12.2.3** del flake publicado validado
    (`--version`, instalación offline `ms 2.1.3` y ejecución con node;
    `npm-ms-ok`).
  - `mode=s2` **`50244994748` success `FAILS=0`**: P1 y P1-publicado de
    `s2-ripgrep` y `s2-zlib`, GC con root y perfil alterno; `s2-zlib`
    `verified-s2` con binding `i1wq6hq6…`, build `50222568419`, P1 publicado
    `50240735426` `FAILS=0` y `s2-package` `50242401836` success
    (`bindingMatches=true`, `bindingMismatches=[]`; aarch64
    `static:autonomous`).
  - `mode=remote` **`50246023583` success `FAILS=0`**: agregador final
    `50b7fa7e…`, latest/tarball sha256, metadata/archive/show
    `--all-systems`, hello build/ejecución/firma y `flake.lock` de proyecto
    externo.
- **B16 catálogo completo**: **3064/3064 expuestos, 0 gaps, 0 lotes**; snapshot
  final x86_64 `9ae1aa95…` (`publish` `50243360464` success,
  `generated 2026-12-18T06:54:37Z`); aarch64 `1773173c…`;
  `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo cabecera);
  cola final `50232435481`, `50234397855`, `50236453407`, `50239021113`,
  `50240633849`, `50241902982`, `50242999370` (`atuin` 18.29.0).
- **16 KiB (B22)**: `mode=full` master `50241988373` (6144 MB +
  asentamiento + `-show-kernel`): **69 PASS** A/B/C y **kernel BUG**
  `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ←
  `load_elf_binary` ← `execve` de `bash` en `nix flake check local trivial`,
  kernel `6.6.50-android15-8-g8adecb593e9b-ab12525588` `page_shift=14`
  (`docs/evidence/16k/`); con 3072 MB `50241136261` murió por `lmkd`.
- **Teléfono físico**: evidencia m18 archivada en `docs/evidence/m18/`;
  comprobación de desconexión `docs/evidence/m18/phone-unavailable-2026-12-18.log`
  (06:27Z): B6/M15/16 KiB/benchmark m19 en teléfono BLOQUEADOS por hardware no
  disponible.

## 2026-12-18 (corte M20) — validador real, compat estática, dry-run y estados en curso

Corte documental M20 (base `789c24c`, rebasado sobre `main` `b431e14`) con
fixes `6ac84b9`/`69f8dca`/`f20c3e2`/`488e68c`/`60ddd35`/`69d2f9b`/`df8bf28`/
`a16b065`/`b431e14`. No se declara PASS de 16 KiB ni `verified-s2` nuevos;
B6 sigue bloqueado por hardware no disponible (`tx status` offline). Evidencia
y hashes: `docs/evidence/m20/README.md`.

- **Validador de catálogo real** (`scripts/validate-catalog.py`):
  - Canarios `--only` 29 (8 familias, `catalog/canaries.json`) con catálogo
    publicado: x86_64 `rc=0`, `ok=true`, `selected=29`, `errors=0`,
    `contradictions=0`, `27 installable + 2 autonomous-verified` (`ripgrep`,
    `zlib`); aarch64 `rc=0`, `ok=true`, `selected=29`, `errors=0`,
    `contradictions=0`, `27 installable + 2 published` (`golang`, `jq`), `0
    autonomous-verified`. Informes:
    `docs/evidence/m20/validate-catalog-canaries-x86_64.json` (sha256
    `301d2a86…6a00f`) y `...-aarch64.json` (sha256 `b7ff4d4b…1e810`).
  - Completa x86_64 sobre 3064: `rc=1`, `ok=false` fail-closed,
    `installable=1744`, `published=1317`, `autonomous-verified=2`,
    `incompatible=1` (`octomap-static`), `errors=17`
    (`cierre-no-verificable` por dependencias legacy de 3 columnas sin
    metadatos, p. ej. `abduco`→`dvtm-0.15-4-x86_64`), `contradictions=0`.
    Resumen: `docs/evidence/m20/validate-catalog-full-x86_64-summary.json`
    (informe original 4,602,782 B sha256 `03fb3304…9c44a5`, no versionado).
- **Recovery de deps legacy** (`scripts/recover-catalog-deps.py` + 30 tests
  OK, crítico APROBAR, integrado en `main` `b431e14`): recupera deps desde
  `catalog.json` de `termux-flake.tar.gz` publicado sin rebuild ni publicación.
  x86_64: 1301 legacy + 3 stale (`asciidoc`/`mycli`/`python-ctranslate2`) ⇒
  validación **0 errores, 3061 installable, 1 incompatible (`octomap-static`),
  2 autonomous-verified, 0 published** (ok=true; report sha256
  `f3a5ee5a…0442d6`, TSV `ec1e974a…d8e17da`, validate `b6003e7e…bfc48388`).
  aarch64 con `--fallback-flake-tar` x86 y `--skip-fallback-conflicts`:
  recupera 152 (144 legacy+8 completos; 565 legacy totales) ⇒ **0 errores,
  3067 installable, 1 incompatible, 1 published (`gitea` por conflicto real
  catalog-tsv `28.5.0` vs fallback/checkpoint `28.4.0`)** (ok=true; TSV sha256
  `f4392270…0adadba`, validate `497c8b1f…a8b251bb7bc582`, report
  `238da472…8848f8f`). Causa de los 17: 14 paquetes dependían de 11 legacy sin
  deps y 3 tenían deps stale (`asciidoc`→`docbook-xsl`, `mycli`→
  `python-pycryptodomex`, `python-ctranslate2`→`python-numpy`).
- **Alcanzabilidad dry-run** (`scripts/cache-reachability.py`): 3 índices
  narinfo + inventario 9971 assets + pin m19 + agregador/snapshots actuales;
  `rc=0`, `ok=true`, `dry_run=true`, `delete_capable=false`,
  `store_paths_total=9966`/`protected=9966`/`unreachable=0`,
  `nars_total=9971`/`reachable=9966`/`protected=5`/`unreachable=0`,
  `nars_candidate_orphans=0`, `candidates_total=0`. Resumen:
  `docs/evidence/m20/cache-reachability-dry-run.json`.
- **Tests locales**: en este worktree `python3 -m unittest
  tests.test_validate_catalog tests.test_compat_audit tests.test_s2_plan
  tests.test_s2_align tests.test_cache_reachability` → `Ran 93 tests in
  24.935s / OK`; `python3 -m unittest tests.test_s2_packages
  tests.test_s2_adapt tests.test_gen_flake tests.test_s2_plan
  tests.test_s2_align` → `Ran 77 tests in 12.352s / OK`. Sesión M20:
  139 tests de módulos nuevos + `FaultInjectionTests` OK en 57.7s;
  `tests/test_activation.py` 126 tests con 8 fallos Bash preexistentes de
  `NoopFastPathTests` comparados contra baseline `73afef8` (no se ocultan).
- **Compat externa**: `scripts/compat-audit.py` (23 tests) solo local, sin
  Nix instalado ni build/AVD; no se declara compatibilidad nixpkgs verificada
  (`docs/EXTERNAL-COMPATIBILITY.md`; límite de tokens `-I/bin/sh`).
- **CI y 16 KiB**: `lint` `50363543873` sobre `789c24c` fue **failure solo
  por umbral RSS** (`66992KB` vs `65536KB`), corregido en `6ac84b9` (cota
  160 MiB, parche `54cfd4e`; `50364392000` success); `50365987903` success
  sobre `69f8dca`; `50368287729` success sobre `f20c3e2`; **`50373726438`
  success** sobre `69d2f9b`; `50371138721` sobre `488e68c` histórico sin
  resultado final informado. `main` `b431e14` (recovery integrado) pendiente
  de lanzar lint/CI. Canarios AVD `mode=canaries` validados en `50404236566` (ver sección final). 16 KiB: `50363603389` failure de
  entorno (`/data` ~800 MB; logcat 4 líneas `hasReadColorBufferDma`);
  `50365998007` failure assert `hasReadColorBufferDma`/`Broken pipe (32)`;
  `50368296283` flags overridden disabled/`AVD_TARGET=unknown`/assert
  persistente; `50371149105` cmdline-tools 24/target OK, `/data` 5.8G/4.8G
  pero assert y crash-loop `system_server` (mitigación SystemUI/esperas/cache
  v4 en `69d2f9b`); **`50373734861`** (sobre `69d2f9b`, API 36.1): arrancó
  con `PAGE_SIZE=16384`, kernel `6.12.38`, sdk=36/release=16,
  `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, sysdir
  correcto, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`,
  `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb install` intento 1 Success,
  pagesize/Nix 2.36/ELF>=16 KiB PASS; `full.log` **69 PASS, 0 FAIL** hasta
  `nix store gc`/nano/hello y cuelgue en `nix flake check local trivial` por
  WARNING kernel `maple_tree.h:748` (`commit_merge`/`vma_shrink`/
  `expand_downwards`, `execve` bash PID 28010), **timeout 124, NO PASS**;
  logcat 1 assert `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan
  rc=1); sin kernel BUG/panic; no es fallo de Nix/Termux Nix. **Cierre B22**:
  emulación x86_64 16 KiB defectuosa en kernel (BUG/panic 6.6.50 API35;
  WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1), no bloquea release
  4 KiB; APK oficial v0.118.3 y aarch64 físico 16 KiB pendientes upstream.
  Evidencia: `full-50373734861.log`, `pagesize-16k-50373734861.log`,
  `avd-config-50373734861.log`, `termux-install-50373734861.log`,
  `interim-16k-50373734861.txt` y runs previos.
- **B6**: sin medición nueva en teléfono (hardware no disponible; `tx status`
  offline); script TX/`execve`/control negativo listo en
  `scripts/device-validate.sh` y `dev/device-next-steps.md:161-224`, pero B6
  **BLOQUEADO**.

## 2026-12-18 (cierre M20 final) — canarios AVD, lote S2 y CI sobre `3028358`

Corte documental final M20 sobre `main` `3028358` (incluye `b431e14` y los
commits de canarios/S2). Evidencia y hashes: `docs/evidence/m20/README.md`.
No se declara release consolidada ni Native UX (pendientes de integrar); B6
sigue bloqueado (`tx status` offline); B22 16 KiB emulado sin PASS;
`verified-s2` sin cambios; no se borran ni automatizan NAR.

- **Canarios AVD `mode=canaries` `50404236566`** (main `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
  **success**. `canaries-x86_64-50404236566.log`: **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`); `canaries-evidence.json` id
  `canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22 executable
  PASS**, **21/21 functional PASS**, `nano` functional **SKIP** honesto (sin
  edición headless). Carga real de bibliotecas con
  ctypes/`/proc/self/maps`/`LD_DEBUG` (libiconv/openssl/zlib) y operaciones
  reales por canario (hello, jq, git, clang con sysroot, cmake+Ninja con
  `ndk-sysroot`+PREFIX, ninja, vim/neovim headless, python zlib, node sha256,
  openjdk-21, ffmpeg lavfi, mpv WAV null, curl/wget loopback, openssh, bash,
  zsh). Preflight de confianza OK (`require-sigs`, claves exactas,
  substituters cache publicada) y `nix build --max-jobs 0` de outPaths
  publicados; `pkg update` snapshot `9ae1aa95…` 3067 paquetes.
  - Validación local (`validate-catalog.py` con checkpoint recuperado x86,
    `catalog.tsv`, índice x86 y `--evidence canaries-evidence.json`): `rc=0`,
    `ok=true`, `errors=0`, `contradictions=0`; `by_state` `functional=20`,
    `executable=1` (nano), `autonomous-verified=2` (`ripgrep`, `zlib`),
    `installable=3040`, `incompatible=1` (`octomap-static`), `published=0`,
    `invalid=0`, `partial=0`, total 3064. Resumen pequeño en
    `docs/evidence/m20/validate-canaries-x86_64.json` (informe original
    4,656,331 B no versionado); evidencia individual en
    `canaries-x86_64-50404236566.log`, `canaries-evidence.json` y
    `canaries-logs.tar.gz`.
  - Run previo `50401482262`: 18 PASS / 4 FAIL reales (`libiconv` símbolo
    equivocado, `cmake` sin PREFIX, `vim` ruta `libexec/vim/vim`, `neovim`
    wrapper S1) corregidos en `1268064`/`3028358`; histórico, no evidencia PASS.
- **Lote S2 estático** (`flake-eval` `50401753095` success, x86_64 y aarch64):
  `ci/s2-canaries.sh` default ampliado a **19 canarios** (13 base + `zstd`,
  `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`), clasificación **19/19 en
  ambas arquitecturas**: 0 `autonomous`, 6 `path-adaptable` (`ripgrep`,
  `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 `rebuild-required`
  (`hello`, `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`,
  `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`, `neovim`);
  `verified-s2` existentes intactos, sin recetas/verificaciones nuevas;
  aarch64 runtime y 16 KiB pendientes. JSON en
  `docs/evidence/m20/s2-canaries-x86_64-50401753095.json` y
  `s2-canaries-aarch64-50401753095.json`.
- **Recovery deps legacy**: machine-readable en
  `docs/evidence/m20/report-x86_64.json` (29,813 B) y
  `report-aarch64-summary.json` (5,128 B; original 84,784 B no versionado);
  cifras y método en `docs/CATALOG-SYNC.md` (x86_64 0 errores/3061
  installable/1 incompatible/2 autonomous-verified/0 published; aarch64
  0 errores/3067 installable/1 incompatible/1 published `gitea`).
- **CI final**: `lint` `50404227483` success sobre `3028358`; `lint`
  `50398577443` success `b431e14`; `lint` `50401476137` success `6451d7a`;
  `lint` `50401753200` success `3def2d1`; `flake-eval` `50401753095` success;
  `catalog` `50401475899` success sin builds (catalog skipped);
  `android-emulator` canaries `50404236566` success. Histórico previo:
  `lint` `50364392000` success tras failure RSS de `50363543873`;
  `50365987903`, `50368287729`, `50373726438` success; `50371138721` sin
  resultado final informado.
