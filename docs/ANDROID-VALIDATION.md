# Validación en AVD: nivel 2 y benchmarks (M13)

Estado de ejecución real (2026-12-18; bootstrap definitivo **m18** x86_64
`397a4624…b004` / aarch64 `2d9bb67e…1094`):

- `mode=full` runs `49985348325`, `50008970975`, `50153305530` y
  `50175027554`: **FAILS=0** (único SKIP histórico: `pkg upgrade` no-op de
  catálogo base sin dos versiones; el v1→v2 real se prueba en la fase D). La
  fase D valida fixture `foo` v1/v2, `pkg install/upgrade/rollback`, `nix
  profile upgrade --all/rollback`, conffile de usuario preservado, GC de
  generaciones/cierres, interrupción SIGKILL y recuperación, y concurrencia
  `pkg`+`nix profile` con `flock`.
- `mode=bench`: `49985351993` (baseline), `49997853197` (post fast path
  Python3), `50147135411` (segunda optimización) y **`50194438466`**
  (bootstrap `m18`, tercera optimización): **`RESULTADO: BENCH OK`**. Última
  medición: `pkg_update` 4.335 s; `pkg_install_hello_cold` **8.202 s**
  (`maint_pre` 1.523 + `maint_post` 1.431 s); `pkg_install_ripgrep_cold`
  **6.565 s** (`delta_scan` 1.010 s, `unlink` 0.237 s, `link` 0.785 s);
  `git_deps_cold` 7.519 s; `pkg_remove_ripgrep` 4.268 s; warm ripgrep
  4.284 s; `pkg_remove_hello` 4.205 s; `pkg_rollback` 5.235 s;
  `nix_profile_add_ripgrep` 4.697 s; `activation_activate` 0.359 s;
  `activation_noop` **0.328 s** (`noop_check` 0.169 s); `pkg_upgrade_noop`
  **0.370 s** frío / **0.386 s** caliente (antes 22.34 s); `nix_store_gc`
  0.094 s.
- `mode=m15`: `49965058332`, `50007064564`, `50154403273`, `50197783216` y
  **`50198793747`** (commit `f5ac066`, bootstrap `m18`, **FAILS=0**): flujo
  exclusivamente desde el flake publicado (`tarball+https`), `flake archive`,
  hash de `lib.termuxpkgsBundle` contra el commit, store inicial sin
  toolchain, `flake show/check` (check con build real de canarios), `nix run
  #hello`, plantillas `default` (C/Bionic), `cxx` (libc++), `autotools`
  (`autoreconf -fi`+`./configure`+`make install`), `cmake`, `meson`
  (`recipes.meson` 1.12.1 pin sha256) y `python` (publicada en `6489b06`,
  validación en curso); `nix develop`, `print-dev-env --json` (68 variables),
  reutilización de store y sin `.deb` nuevos.
- `mode=s2` `50154588355` (P1 parcial) y **`50197791076`** (commit `118bd11`,
  bootstrap `m18`, **FAILS=0**, P1 completo): `ripgrep` adaptado
  `autonomous` con referencias de grafo registradas/verificadas, `rg` real en
  `env -i PATH=/system/bin`, `zlib` 1.4 adaptada y `zlib` 1.3.1 construida
  coexistiendo con test C, perfiles alternos/rollback, GC adversarial,
  `$PREFIX`/store original intactos y `/nix/store` colgante rechazado. Tras
  revisión crítica (modo B) solo `s2-ripgrep` queda `verified-s2` (`x86_64`,
  evidencia `50197791076`, snapshot `04bc74fc…`); `s2-zlib` sin verificar.
- **Android 15 / 16 KiB**: `mode=smoke` API 35 `google_apis_ps16k` run
  `50199932278` confirmó `PAGE_SIZE=16384` en el host AVD, pero la APK
  oficial de Termux v0.118.3 falla al cargar su `libtermux-bootstrap.so`
  (ELF alineado a 4 KiB): `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH`
  (upstream, B22). Run `50201934411` usó fallback bajo `run-as` con
  `/system/bin/tar`, pero el tar de toybox no pudo crear hijos dentro de
  directorios 0555 del store; corregido en `1496327` relajando modos de
  directorio en un tar de dispositivo y restaurando 0555 tras extraer; run
  `50202656572` en curso.

Este documento describe el procedimiento, las entradas y lo que verifica; no
contiene resultados inventados. Los resultados se registran también en
`docs/TESTING-RESULTS.md` / `PROGRESS.md`.

Entorno: `.github/workflows/android-emulator.yml` levanta un AVD x86_64 con KVM
y la APK debug de Termux (`run-as`, uid de app). Es el nivel 2 de validación;
no sustituye al teléfono físico (SELinux/seccomp, `docs/DROIDLOOM-DIFFERENCES.md`).

## Modos del workflow

Entradas `workflow_dispatch`:

- `mode`: `smoke` | `seccomp` | `full` | `bench` | `m15` | `s2` (default
  `smoke`).
  - `smoke` y `seccomp`: bootstrap extraído en `~/nixboot/usr`, sin swap
    (en AVD 16 KiB con la APK oficial incompatible se extrae el prefijo bajo
    `run-as` con un tar de dispositivo y se salta la preparación con `pkg`).
  - `full`: instalación normal del bootstrap y matriz funcional de aceptación.
  - `bench`: benchmarks con `TERMUX_NIX_TIMING=1`; si el prefijo todavía no
    tiene el bootstrap, ejecuta antes `android-full.sh --install-only`.
  - `m15`: instalación normal si hace falta + flujo exclusivamente desde el
    flake publicado (`tarball+https`): `flake show/check/run`, plantillas
    `default`/`cxx`/`autotools`/`cmake`/`meson`/`python`, `nix build`,
    `develop`, `print-dev-env` y reutilización del store.
  - `s2`: clasificación/adaptación S2 y P1 en AVD (`ci/android-s2.sh`).
- `release_tag`: release del bootstrap para `full`/`bench`/`m15` (default
  `m13`).
  Se descargan del Release `termux-nix-bootstrap`,
  `bootstrap-<arch>.tar.gz`, `.sha256`, `.json` y `.json.sig`.
- `bootstrap_url` / `bootstrap_sha256`: override opcional del artefacto y su
  hash (como en `smoke`/`seccomp`).
- `termux_apk_source`: `release` (default, APK oficial `v0.118.3` y fallback
  B22 en 16 KiB) | `master` (construye en CI `termux/termux-app` en
  `termux_app_commit` con NDK 29 y verifica alineación ELF >= 16 KiB,
  `zipalign -c -P 16 4` y bootstrap `2026.02.12-r1` antes de instalar). Con
  `master`, si la APK no arranca se falla con logcat (`termux-16k-upstream.log`)
  y **no** se usa `ci/termux-16k-extract.sh`.
- `termux_app_commit`: SHA40 de `termux/termux-app` para `source=master`
  (default pineado `e2b18af452cd4a67e349e85a2de74b226613717b`; no se usa
  `master` dinámico).
- `api_level`: API del sistema (default 33).

Los logs quedan como artefactos del run: `full.log`, `bench.log`, `m15.log`,
`prepare.log` (smoke/seccomp), `emulator.log`, `logcat.txt`, etc.

## `ci/android-full.sh` (modo `full`)

Se ejecuta dentro de Termux como uid de la app; el formato de salida es
`PASS: ...`, `FAIL: ...`, `SKIP: ...`, `RESULTADO: FAILS=N` y exit code =
FAILS.

### Fase A — instalación normal (Termux base antes del swap)

1. Fija el mirror oficial de Termux (`packages-cf.termux.dev`) con
   `TERMUX_PKG_NO_MIRROR_SELECT=1` (evita que `termux-tools` elija mirrors
   rotos), ejecuta `pkg update` (con reintentos) e instala `curl`,
   `openssl-tool`+`openssl` (la CLI `openssl` está separada de la librería) y
   `libsqlite3` si faltan con `DEBIAN_FRONTEND=noninteractive`,
   `--force-confold` y stdin cerrado.
2. Descarga del Release el script `termux-nix-bootstrap`, el tar del
   bootstrap, `.sha256`, el manifiesto `.json` y su firma `.json.sig`; verifica
   el sha256.
3. Ejecuta el flujo normal del usuario:
   `termux-nix-bootstrap prepare --artifact <URL> --manifest <URL>` (la firma
   del manifiesto se verifica con la clave de metadatos embarcada y el sha256
   que declara) e `install --swap --yes`, sin `--dest` ni ajustes de test.
4. Tras el swap re-entra con el bash del prefijo nuevo para las fases B y C.

Variables: `RELEASE_TAG` (default `m13`), `RELEASE_REPO` (default
`Leonisaurov/termux-nix`), `BOOTSTRAP_URL`, `BOOTSTRAP_MANIFEST`,
`BOOTSTRAP_SHA256`, `BOOTSTRAP_SCRIPT`, `INTERRUPT_DELAY` (default 3 s).

`--install-only` ejecuta solo la fase A y una verificación mínima
(`bin/bash`, `nix --version`, `bin/pkg help`); lo usa `android-bench.sh`.

### Fase B — prefijo nuevo en sesión normal

Con un shell de login de Termux simulado (`env -i` con `HOME`/`PREFIX`/
`PATH=$PREFIX/bin:...` y `bash -l`, sin exports propios extra):

- `$PREFIX/bin/bash` ejecuta y `nix --version` responde.
- `bin/pkg` existe y el login shell resuelve `pkg` al shim `$PREFIX/bin/pkg`
  (no al `pkg` de APT del perfil de Nix).
- `$HOME/.nix-profile` apunta al perfil por defecto
  (`$PREFIX/nix/var/nix/profiles/default`), o `nix profile list --json` sin
  `--profile` coincide con `--profile $PREFIX/nix/var/nix/profiles/default`.
- El `PATH` del login shell empieza por `$PREFIX/bin` y no conserva
  `~/.nix-profile/bin` ni `.../nix/var/nix/profiles/default/bin`;
  `etc/profile.d/zz-termux-nix.sh` normaliza el `PATH`.
- El registro `termux` resuelve (`nix search --json termux hello`).

### Fase C — matriz `pkg` ↔ `nix profile`

Toda la fase corre en una única sesión de login (para que el "inmediato en la
misma sesión" sea real):

- `pkg update`; `pkg install hello`; `hello` imprime `Hello, world!`;
  `nix profile list` (sin `--profile`) y `--json` muestran hello (JSON válido).
- `nix profile add termux#ripgrep`; `ripgrep --version`/`rg --version` funciona
  inmediatamente sin reiniciar; `pkg list-installed` muestra ripgrep.
- `pkg remove ripgrep`: desaparece de `nix profile list` y de `PATH`.
- `nix profile remove` de hello: desaparece de `pkg list-installed`.
- `nix profile rollback` restaura hello y ejecuta; tras `pkg remove hello`,
  `pkg rollback` restaura hello y ejecuta.
- `pkg install nano` (paquete con dependencias; sustituye a `vim`, cuya
  activación superaba el timeout en AVD); `nano --version`,
  `pkg list-installed`, `pkg info nano`, `pkg files nano`.
- `pkg upgrade` no-op. El upgrade con cambio de versión se marca `SKIP`
  honesto si el catálogo del AVD no tiene dos versiones del mismo paquete.
- `pkg reinstall hello` y ejecución.
- Perfil adicional `nix profile add --profile $HOME/alt-profile termux#hello`:
  contiene hello, ejecuta, y no cambia el perfil principal ni `$PREFIX`
  (comparación de generación, JSON y enlace de `$PREFIX/bin/hello`).
- `nix shell termux#hello --command hello`, `nix run termux#hello`,
  `nix search termux python`, `nix eval`, `nix repl` no interactivo,
  `nix store gc` conservando lo instalado, y `nix flake check` de un flake
  trivial local.
- Interrupción: `pkg install git` en segundo plano, `SIGKILL` tras
  `INTERRUPT_DELAY` segundos, reintento y comprobación de que termina;
  `nix-store --verify --check-contents` y `pkg list-installed` legibles. Si
  el comando acaba antes del kill, se registra `SKIP` honesto con el motivo.
- Nota: la comprobación de flake trivial usa `checks.<system>.trivial` (Nix
  2.36 exige el nivel de sistema en `checks`).

## `ci/android-bench.sh` (modo `bench`)

Se ejecuta dentro de Termux. Si el prefijo aún no tiene bootstrap, llama a
`$HOME/android-full.sh --install-only` (flujo normal con `RELEASE_TAG` y
`BOOTSTRAP_*`) y luego entra en una sesión de login de Termux. Acepta
`-h`/`--help` y `-o`/`--out FILE` (TSV; también `BENCH_TSV`, default
`$HOME/android-bench.tsv`).

Cada operación se mide con `TERMUX_NIX_TIMING=1` y resolución de milisegundos
(`EPOCHREALTIME` o `date +%s%N`), capturando la salida y las líneas
`timing: <fase> <seg>` de `termux-nix`/`termux-nix-activate`. Emite TSV:

```
operation<TAB>seconds<TAB>notes
```

con notas que incluyen la etiqueta de la operación, las fases de timing y el
código de salida si falla. Operaciones medidas: `pkg_update`,
`pkg_install_hello_cold`, `pkg_install_ripgrep_cold`,
`pkg_install_git_deps_cold`, `pkg_upgrade_noop`, `pkg_reinstall_hello`,
`pkg_remove_ripgrep`, `pkg_install_ripgrep_warm`, `pkg_remove_hello`,
`pkg_rollback` (incluye activación de generación existente),
`nix_profile_add_ripgrep`, `activation_activate` (motor de activación sobre la
generación actual, si `termux-nix` está en PATH) y `nix_store_gc`. Además de
las mediciones focalizadas: `pkg_upgrade_noop_large_profile`, instalación/retiro
y rollback de `neovim` con perfil grande (`pkg_install_neovim_large_profile`,
`pkg_remove_neovim_large_profile`, `pkg_rollback_large_profile`,
`activation_large_profile`), `s2_ripgrep_build_run` (resolver
`termux#s2-ripgrep` y ejecutarlo con `env -i PATH=/system/bin` si el flake
publicado lo expone) y `pkg_upgrade_real_fixture`/`pkg_rollback_fixture`
(fixture local v1/v2 de `foo` con el patrón de la fase D). Las filas no
aplicables se registran como SKIP honesto con 0.000 s y la misma estructura de
tres columnas. Al final imprime el TSV y un resumen legible, y termina con
`RESULTADO: BENCH OK` o `RESULTADO: BENCH FAILS=N`.

Notas de interpretación:

- **cold**: primera instalación en el AVD (el store local aún no tiene el
  cierre; se descarga de la binary cache firmada y Nix puede guardar el
  narinfo en su caché local).
- **warm**: repetición tras `pkg remove` en el mismo AVD; Nix conserva el path
  en el store mientras hay raíces de generaciones del perfil y el narinfo en
  su caché, así que no debería haber descarga de NAR. No se vacía el store a
  propósito: vaciarlo destruiría el prefijo instalado y no es un flujo de
  usuario normal.
- Los tiempos del AVD (KVM, x86_64) no equivalen a los de un teléfono real;
  sirven para comparar antes/después (M12 vs M13) dentro del mismo entorno.
- `pkg upgrade` con cambio de versión no se mide si el catálogo publicado no
  tiene dos versiones del mismo paquete.

## Cómo leer resultados

- En `full.log`: buscar `RESULTADO: FAILS=N`; con N>0 revisar cada `FAIL:`.
  Los `SKIP:` indican comprobaciones no aplicables en ese AVD (se registra el
  motivo).
- En `bench.log`: el bloque `== TSV` y el `== resumen`, y la línea
  `RESULTADO: BENCH OK`/`BENCH FAILS=N`; los logs por operación quedan en
  `$HOME/android-bench-work/<operación>.log` dentro del AVD (se pierden al
  destruirlo; el timing relevante está en las notas del TSV y en `bench.log`).
- Ambos scripts usan `timeout` en las operaciones que pueden colgarse para que
  el job no quede bloqueado indefinidamente.

## `ci/android-m15.sh` (modo `m15`)

Valida en Android derivaciones nativas de `termuxpkgs` y el toolchain del
catálogo, usando la copia de `nix/termuxpkgs` del **commit bajo prueba**
(empujada por el workflow a `$HOME/android-m15-termuxpkgs`; el script exige
esa copia y comprueba `LD_LIBRARY_PATH = ldLibraryPath`), no la copia del
flake publicado:

1. Instala el bootstrap normal (`android-full.sh --install-only`) si el
   prefijo no lo tiene y entra en sesión de login de Termux.
2. `pkg update` sincroniza snapshot/flake; verifica el flake local y la copia
   de `nix/termuxpkgs` del repositorio.
3. `nix build termux#bash termux#coreutils` materializa el builder.
4. Calcula el cierre transitivo de `clang binutils make pkg-config patchelf`
   desde `deps` de `catalog.json` (fallback medido si faltan `deps`/raíces),
   lo prefetcha con `curl` a una cache local `file://` (narinfo+NAR firmados
   de la cache publicada; Nix sigue con `require-sigs`/`trusted-public-keys`,
   `fallback=false`) y hace `nix build` de las 35 salidas.
5. Prepara en `$HOME` sysroot (`ndk-sysroot`) y resource-dir (`clang` +
   `libcompiler-rt`) fusionados con symlinks; crea un flake de proyecto con
   `termux` como input `path:` local y `tp.mkDerivation`/`tp.mkShell`:
   derivación trivial (`#native`), proyecto C real `hello.c`+`Makefile`
   compilado con `clang`/`binutils`/`make`/`lld`, y `apps.default`.
6. `nix build` del C debe producir ELF y ejecutarlo sin `LD_LIBRARY_PATH`
   extra (`termuxpkgs-c-ok`); un parser ELF64 de la sección dinámica verifica
   que no hay `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN` y se escanean bytes
   prohibidos (`$PREFIX/lib`, sysroot, resource). `nix develop` de `mkShell`
   verifica PATH/coreutils y `shellHook`.

Evidencia: `49965058332`/`50007064564`/`50154403273` (mecanismo previo y
declarativo, `FAILS=0`) y, ya **exclusivamente desde el flake publicado**,
`50198793747` (`f5ac066`) y `50202722848` (`1496327`) con bootstrap `m18`
(`FAILS=0`): `flake archive` + hash de `lib.termuxpkgsBundle`, store inicial
sin toolchain, `flake show/check` (checks reales), `nix run #hello`,
plantillas default/C, cxx, autotools, cmake, meson (receta `recipes.meson`
1.12.1 pin sha256) y python (`buildPythonApplication`), `nix develop`,
`print-dev-env --json` (68 variables), reutilización de store y sin `.deb`
nuevos. El bloque histórico `Preparar sysroot/resource` descrito arriba ya
no se ejecuta: el script actual usa exclusivamente `tarball+https` del flake
publicado y exige que `M15_EXPECT_TERMUXPKGS_SHA256` coincida con el
snapshot. Pendiente: aarch64 real/teléfono, resto de lenguajes
(Node/Rust/Go/Java), build de checks del catálogo completo y Android 15
16 KiB con flujo normal de Termux.

## Estado de plataformas / API y de los scripts nuevos

- **Android 13 x86_64 (AVD CI)**: entorno con ejecución real registrada
  arriba (`mode=full`, `bench`, `m15`), más la matriz `ci/android-full.sh`
  fase D (fixture v1/v2, migración, conffiles, concurrencia, GC),
  `mode=m15` exclusivamente publicado y `mode=s2` con P1 completo
  (`50197791076`); no sustituye al teléfono físico (SELinux/seccomp reales).
- **Android 15+ / páginas de 16 KiB**: AVD API 35 `google_apis_ps16k`
  ejecutado (`50199932278`, `50202656572`, `50203978377`): `PAGE_SIZE=16384`
  confirmado, **1502 segmentos ELF64 LOAD >=16 KiB**, `nix` y `nix-store`
  2.36.0 ejecutan, `nix store prefetch-file` local y `flake search` PASS.
  La APK oficial de Termux v0.118.3 no carga en 16 KiB (`libtermux-bootstrap.so`
  alineado a 4 KiB: `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH`,
  upstream termux-app#5156, B22) y Android 15 bloquea la red al uid de la
  app tras el crash; por eso el camino 16 KiB usa `ci/termux-16k-extract.sh`
  bajo `run-as` y `SMOKE_LOCAL_ONLY=1` (SKIP honestos de cache/flake remoto
  y validación local `nix eval`). Run **`50205220141` success `FAILS=0`**:
  `PAGE_SIZE=16384`, 1502 segmentos ELF64 LOAD >=16 KiB, `nix`/`nix-store`
  2.36.0, prefetch local, `nix eval 1+1=2`, `builtins.storeDir` y flake
  search (flake local del bootstrap, no el publicado); SKIP de cache/flake
  build-run. El fallback deja directorios internos del store posiblemente
  0755 (solo validación de ejecución, no store inmutable para GC/instalación).
  `mode=full`/`m15` en 16 KiB con Termux normal siguen pendientes de una APK
  upstream compatible; el AVD x86_64 emula páginas de 16 KiB, no es aarch64
  real.
  **Implementado para CI (pendiente de ejecución, sin PASS declarado)**:
  `ci/build-termux-16k-apk.sh` construye en Actions `termux/termux-app` en el
  commit pineado `e2b18af452cd4a67e349e85a2de74b226613717b` (NDK
  `29.0.14206865`, `compileSdk 36`, tarball del commit, solo `CI=true`) y
  `ci/verify-apk-16k.sh APK` comprueba que cada `lib/**/*.so` (x86_64 y
  arm64-v8a si existen) tiene `PT_LOAD` con `p_align >= 0x4000`, que el zip
  bootstrap embebido en `libtermux-bootstrap.so` es `2026.02.12-r1` (sha256
  por ABI) y `zipalign -c -P 16 4` (fail-closed con `REQUIRE_ZIPALIGN=1`). El
  workflow expone `termux_apk_source=master` y `termux_app_commit` (default el
  SHA pineado); con `master` instala esa APK verificada y no usa el fallback
  `ci/termux-16k-extract.sh`, que queda solo para `source=release`. Este
  camino aún no se ha ejecutado en CI: no hay run ni resultado que declarar.
- **aarch64 físico (SM-G781U, Android 13)**: **pendiente**; el script nuevo
  `dev/device-validate-m13.sh` existe y sustituye la base M11, pero **no se
  ha ejecutado todavía** en el teléfono (sin log/evidencia). Requiere que el
  usuario lo lance cuando el dispositivo esté disponible (es reanudable).
- **Matriz CLI en runner Linux (`ci/cli-compat.sh`)**: **ejecutada en CI**
  (`flake-eval` run `50139759319`, x86_64 y aarch64): `PASS=54 SKIP=2
  FAIL=0` en ambas; valida Nix 2.36 oficial con store lógico Termux, no
  Bionic/SELinux/seccomp. SKIP honestos: `copy-sigs` y `nix-copy-closure`.

## `ci/cli-compat.sh` (matriz CLI en runner Linux)

Objetivo: ejecutar de forma real los comandos de `docs/COMPATIBILITY.md`
§A/B/D/E que figuraban como "implementada sin evidencia suficiente", en un
runner Ubuntu con **Nix 2.36.0 oficial** y el **store lógico de Termux**
(`NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_CONF_DIR`,
`NIX_LOG_DIR`). No duplica los flakes (`ci/flake-commands.sh`/`flake-eval.sh`)
ni lanza builds de paquetes del catálogo: usa archivos temporales y
derivaciones triviales con `/bin/sh` del runner (`sandbox = false`).

Invocación en CI (mismas variables que `flake-eval.yml`):

```bash
bash ci/cli-compat.sh
```

Requisitos de entorno:

- `NIX_STORE_DIR`, `NIX_STATE_DIR`, `NIX_CONF_DIR` del store lógico Termux;
  `nix.conf` con `experimental-features = nix-command flakes`,
  `sandbox = false` y `system = <arch>-android` (o el del host).
- `NIX_LOG_DIR` para `nix log`/`copy-log` (si falta, el script usa uno
  temporal); `python3`, `curl`, `timeout` (coreutils), `/bin/sh`; `git`
  opcional (si falta, el `nix profile upgrade` real es SKIP honesto).
- Aísla el registro de usuario y la caché de fetchers en `$tmp`
  (`NIX_CONFIG_HOME`, `NIX_CACHE_HOME`); no toca el registro real del runner.

Salida: una línea `PASS: ...`/`FAIL: ...`/`SKIP: ...` por caso con motivo y
`RESULTADO: FAILS=N`; exit code = FAILS. PASS exige comportamiento esperado
con salida/efecto real (no rc=0 con salida vacía).

Casos cubiertos y expectativa:

- **Perfiles** (perfiles temporales): `nix profile history`,
  `diff-closures`, `wipe-history` sobre paths triviales añadidos con
  `nix store add-file`/`profile add` (formato real 2.36: `Version N`,
  `Version 1 -> 2:`, `∅ -> ...`); `nix profile upgrade --all` sobre paths
  no-flake (aviso documentado, rc 0) y upgrade real con fixture git local
  `git+file://` que cambia `1.0 -> 2.0` (path nuevo verificado en el perfil).
- **Registro**: `nix registry add/list/pin/resolve/remove` con
  `flake-registry`/`--registry` temporal (`$tmp`), sin red.
- **Config**: `nix config show`, `show --json`, `show <setting>`,
  `nix doctor` (alias deprecated de `config check`) y `nix config check`
  con checks `[PASS]`.
- **Hash/NAR**: `nix hash file` (SRI/base16 contrastado con sha256 real),
  `to-sri`/`to-base32`/`convert`/`path` (contrastado con sha256 del NAR),
  `nix nar pack/ls/cat/dump-path` (NAR real y contenido extraído).
- **Derivación trivial**: `nix derivation show` (JSON 2.36), `nix log`,
  `nix store copy-log --to file://...` + `nix log --store file://...`,
  `nix why-depends` entre derivación trivial y su input/referencia,
  `nix store build-trace info --json` (con `--extra-experimental-features
  ca-derivations`), `nix store repair` (corrompe el path trivial y lo
  repara desde su deriver; si el entorno exige root/daemon/sustituto se
  clasifica SKIP honesto con motivo).
- **Store**: `nix store add/add-file/add-path` (coincidencia con
  `nix-store --add`/`--add-fixed`), `cat`, `ls --json`,
  `path-from-hash-part`, `delete` (path sin roots), `dump-path`,
  `make-content-addressed --json`; `nix-store --dump`/`--restore` (incluido
  pipe directo `nix store dump-path | nix-store --restore`) y
  `nix-store --export/--import` (delete + import en el mismo store).
- **SKIP honestos**: `nix store copy-sigs` (no hay binary cache con firmas
  en el runner) y `nix-copy-closure` (requiere ssh/segundo host; no se
  ejecuta ssh falso).
- **Limitación Android vs no aplicable**: este runner valida la lógica CLI y
  el formato de Nix oficial con store lógico Termux, pero **no** Bionic,
  SELinux, seccomp ni el binario del port; no es build de catálogo ni
  payload Android. Las derivaciones triviales usan `/bin/sh` del host y
  `sandbox = false`. La validación Android sigue siendo `mode=full/m15` en
  AVD y `dev/device-validate-m13.sh` en teléfono.

## `dev/device-validate-m13.sh` (teléfono físico aarch64)

Script nuevo (no ejecutado todavía en el SM-G781U; **pendiente** de log real)
basado en `dev/device-validate-m11.sh`, para M13: una transacción agrupada,
reanudable y con log en disco, segura para uid de app sin root. **No** usa
`pm clear`, no desinstala Termux, no toca root/SELinux/seccomp, no ejecuta
builds ni rutas del host, y solo hace `rm -f` de su pid temporal.

Lanzamiento dentro de Termux (copiar el script al teléfono y ejecutarlo con
el bash del prefijo):

```bash
bash dev/device-validate-m13.sh                 # sin test destructivo
bash dev/device-validate-m13.sh --with-interrupt # incluye SIGKILL a pkg install git
# re-ejecución tras desconexión: mismo comando; continúa por estado
```

- El script se re-ejecuta con **`setsid`** y redirige salida a
  `$HOME/m13-validate/validate.log` (`>>`); el pid queda en
  `$STATE_DIR/pid`.
- Variables: `TERMUX_HOME` (default `$HOME`/`/data/data/com.termux/files/home`),
  `PREFIX` (default `/data/data/com.termux/files/usr`), `VALIDATE_LOG`
  (default `$HOME/m13-validate/validate.log`), `VALIDATE_STATE` (default
  `$HOME/m13-validate/state`), `INTERRUPT_DELAY` (default 3 s). Opciones:
  `--with-interrupt`, `--force`, `--log FILE`, `--state-dir DIR`.
- Reanudable: cada paso completado deja marcador en `$STATE_DIR/done`; al
  relanzar se registra `SKIP` por reanudación y se detecta el estado real
  (perfil/PATH/`pkg`) antes de mutar, con timeouts en toda operación
  `pkg`/`nix`.
- Contexto/invariantes: `uid` de app (no 0), arquitectura `aarch64`,
  `getenforce` = `Enforcing` (o `SKIP` si no hay herramienta), `Seccomp: 2`
  en `/proc/self/status`, `nix --version`, `manager=nix` (vía
  `termux-nix status`/archivo `manager` si existe), `pkg` resolviendo al
  shim `$PREFIX/bin/pkg`.
- Matriz: `pkg update`; `pkg install hello` + ejecución; `nix profile list`
  y `--json` compartidos con el perfil por defecto; `pkg remove hello` +
  `pkg rollback`; `nix profile add termux#ripgrep` con ejecución inmediata;
  `nix profile remove`/`rollback` de ripgrep; `pkg remove`/`pkg rollback`
  cruzados; `pkg upgrade`; perfil adicional
  `nix profile add --profile $HOME/alt-profile termux#hello` aislado;
  `nix store gc` conservando hello/ripgrep.
- Interrupción: **solo** con `--with-interrupt`; sin la opción se registra
  `SKIP` con motivo. Con la opción: retira `git` si estaba, lanza
  `pkg install git` bajo `setsid`, mata el grupo con `SIGKILL` tras
  `INTERRUPT_DELAY`, verifica `nix-store --verify --check-contents`,
  `pkg list-installed` y `nix profile list --json`, reintenta la instalación
  y ejecuta `git --version`.
- Snapshots `$STATE_DIR/snapshot-before.txt` y `snapshot-after.txt` (uid,
  arch, SELinux, Seccomp, versión de Nix, manager, hash/censo del perfil,
  tamaño del store, `pkg list-installed`) y comprobación de que
  uid/arch/SELinux/Seccomp no cambian.
- Salida: `PASS`/`FAIL`/`SKIP` y `RESULTADO: FAILS=N` (exit code = FAILS).
  Resultado esperado según P0-12: `FAILS=0` en el log del teléfono con
  `uid` de app, SELinux `Enforcing` y `Seccomp: 2`. **Estado actual: no
  ejecutado; pendiente de lanzarlo y adjuntar el log.**
