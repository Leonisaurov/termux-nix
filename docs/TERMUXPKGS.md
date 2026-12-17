# termuxpkgs (M15): biblioteca Nix propia sobre el catálogo Termux

Estado: **implementado en evaluación estática y smoke de evaluación**;
**pendiente** de build real en CI/AVD y de integración en `gen-flake.py`.
No se declara validado en dispositivo hasta ejecutar la matriz P1 en un AVD
Android y en el teléfono.

## Objetivo y alcance

`termuxpkgs` es una biblioteca Nix mínima para construir paquetes y entornos
propios sobre el catálogo Termux (`termux`) en Android/Bionic:

- **No** importa `<nixpkgs>`, **no** usa glibc, **no** asume root, hardlinks
  ni sandbox de Nix.
- **No** duplica el catálogo: los paquetes publicados siguen siendo las
  fachadas del flake `termux` sustituidas desde la binary cache firmada.
- Aporta `stdenv` (sobre los paquetes del catálogo), `mkDerivation` con
  `derivation` nativo, `mkShell`, `fetchurl`/`fetchzip` perezosos,
  `callPackage`, overlays, plantillas y helpers para paquetes propios.
- Su builder es el `bash` del store/catálogo, invocado con
  `--noprofile --norc -e -o pipefail`, y un `PATH` acotado a las herramientas
  declaradas del catálogo.

Archivos:

| Ruta | Función |
| --- | --- |
| `nix/termuxpkgs/default.nix` | Punto de entrada y API principal. |
| `nix/termuxpkgs/lib.nix` | Utilidades puras mínimas (sin nixpkgs). |
| `nix/termuxpkgs/overlays.nix` | `composeExtension`, `composeManyExtensions`, `applyOverlays`. |
| `nix/termuxpkgs/setup.sh` | Fases de construcción y `runHook`/`patchShebangs`. |
| `nix/termuxpkgs/examples/hello-flake/` | Plantilla de flake de proyecto. |
| `nix/termuxpkgs/tests/eval-smoke.sh` | Smoke de evaluación con Nix 2.36 (sin construir). |
| `scripts/termuxpkgs-bundle.sh` | Copia `nix/termuxpkgs/` a `DEST/termuxpkgs/` del flake generado. |
| `tests/test_termuxpkgs.py` | Tests estáticos ligeros (Python stdlib). |

## Arquitectura

```
flujo de evaluación (sin red, sin construir):
  flake `termux`  ──► packages.<system> (fachadas con outPath/drvPath perezosos)
                           │
                           ▼
  import nix/termuxpkgs/default.nix { pkgs; system; overrides; overlays }
                           │
        ┌──────────────────┼───────────────────┐
        ▼                  ▼                   ▼
       lib             mkDerivation         mkShell / fetch*
   (puras)          derivation nativo     (drv reales, perezosos)
                           │
                           ▼
     .drv con builder = bash del store/catálogo + setup.sh
     PATH acotado a bash/coreutils/findutils/.../clang/binutils/patchelf/git
```

El resultado de `import ./nix/termuxpkgs/default.nix { pkgs; ... }` es un
attrset con `lib`, `stdenv`, `mkDerivation`, `mkShell`, `fetchurl`,
`fetchzip`, `fetchTarball`, `callPackage`, `callPackageWith`, `callPackages`,
`overlays`, `packages`/`pkgs` (catálogo con overrides/overlays), `catalog`
(el `pkgs` original), `tools`, `termuxpkgs`, `packagesFromDirectory` /
`mkPackages`, `templates`, `examples`, `writeText`,
`writeShellScript`/`writeShellScriptBin`, `runCommand`/`runCommandLocal`.

### `lib`

Subconjunto deliberadamente pequeño, implementado sobre `builtins` de Nix
2.36: `callPackage`, `callPackageWith`, `makeOverridable`, `fix`, `mapAttrs`,
`filterAttrs`, `optionalAttrs`, `attrByPath`, `splitVersion`, `hasPrefix`,
`hasSuffix`, `hasInfix`, `optionalString`, `concatStringsSep`,
`escapeShellArg`, `escapeShellArgs`, `getExe`, `getExe'`, `getBin`,
`makeBinPath`, `getOutPath`, `fakeSha256`, `fakeSha512`, `fakeHash`,
`writeText`, `writeShellScript`, `writeShellScriptBin`, `runCommand`,
`runCommandLocal`, `overrideAttrs`, `unique`, `flatten`, etc. No se copia
masivamente la API de nixpkgs; lo que falte se añade en un overlay o en el
proyecto.

### `stdenv`

Construido sobre los paquetes del catálogo (`pkgs` + `overrides` +
`overlays`). Herramientas requeridas: `bash`, `coreutils`, `findutils`,
`gawk`, `grep`, `sed`, `tar`, `gzip`, `bzip2`, `xz-utils`, `patch`, `make`,
`binutils`, `clang`, `pkg-config`, `patchelf`, `git`. Si falta alguna, la
biblioteca falla con un `throw` que lista las ausentes y remite a `overrides`.

Expone `shell` (ruta del bash del store), `cc`, `tools`, `setup` (path de
`setup.sh`), `phases`, `initialPath`, `isAndroid = true`, `isLinux = false`
y `hostPlatform`/`buildPlatform` mínimos.

## Modelo de construcción en Android/Bionic

- **Builder**: `bash` del catálogo/store con
  `args = [ "--noprofile" "--norc" "-e" "-o" "pipefail" <setup.sh> ]`.
  `setup.sh` se añade como input source del store; no se usa `/bin/sh` ni
  `/usr/bin/env` (no existen en Android).
- **PATH reproducible**: se compone solo con `<paquete>/bin` de las 17
  herramientas anteriores más los `buildInputs`/`nativeBuildInputs`/
  `propagatedBuildInputs` declarados. No se añaden rutas del host. Android
  no tiene glibc ni `/bin`; no se asume sandbox de Nix.
- **LD_LIBRARY_PATH reproducible**: los paquetes S1 del catálogo conservan
  `RUNPATH=$PREFIX/lib`; en store-only no hay symlinks en `$PREFIX/lib`. El
  builder exporta `LD_LIBRARY_PATH` (no sobrescribible por `env`) con
  `<outPath>/lib` del cierre de runtime del toolchain
  (`toolchainRuntimePackages`: `libc++ libllvm lld llvm ndk-sysroot
  libcompiler-rt zlib zstd libffi ncurses ncurses-ui-libs libxml2
  libandroid-glob libiconv liblzma libandroid-support
  libandroid-posix-semaphore glib pcre2 libcrypt openssl openssl3
  ca-certificates readline libsqlite libexpat libbz2 gdbm python
  resolv-conf`, filtrado por presencia en el catálogo/overrides), de las 17
  `requiredTools` y de los `buildInputs`/`nativeBuildInputs`/
  `propagatedBuildInputs` del usuario. Las entradas a directorios `lib/`
  inexistentes se ignoran en el enlazador dinámico; no se consulta el store
  al evaluar.
- **Fases** en `setup.sh`:
  - `unpackPhase`: `src` directorio o tarball (`tar -xf` con gzip/bzip2/xz
    del catálogo); `srcs` múltiples; detecta un único directorio raíz;
    `.zip` no soportado en el mínimo (usar fase personalizada).
  - `patchPhase`: `patch -p1 < parche` para `patches`.
  - `configurePhase`: ejecuta `bash ./configure --prefix=$out
    $configureFlags` (bash del store evita el shebang `#!/bin/sh`); no invoca
    `cmake`/`meson`/`ninja` (se define `configurePhase`/`buildPhase`).
  - `buildPhase`: `make SHELL=$(command -v bash) -j${NIX_BUILD_CORES:-1}
    $makeFlags` (paralelismo moderado por PhantomProcessKiller de Android
    12+); si no hay Makefile, omite.
  - `installPhase`: `make SHELL=... install $installFlags` o `mkdir -p $out`.
    Crea todos los directorios de `outputs`.
  - `fixupPhase`: `patchShebangs` (reescribe shebangs `#!/bin/sh`,
    `#!/bin/bash`, `#!/usr/bin/env ...` a la ruta del bash del store),
    `strip --strip-unneeded` de ELF si `dontStrip != 1`, y `patchelf` de
    rpath/interpreter solo si se define `env.termuxpkgs_rpath` /
    `termuxpkgs_interpreter` y `dontPatchELF != 1`.
  - Hooks: `preUnpack/postUnpack/.../postFixup/postPhases`, y fases
    personalizadas vía argumentos `buildPhase`, `installPhase`, etc. (se
    pasan como `termuxpkgs_custom_<fase>` y `runHook` las evaluúa).
- **Dependencias del catálogo**: las fachadas de `termux` son attrsets con
  `outPath`/`drvPath` perezoso y sin contexto de string Nix. `mkDerivation`
  pasa sus `outPath` como variables de entorno (`buildInputs`,
  `nativeBuildInputs`, `propagatedBuildInputs`, `PATH`). El `.drv` nuevo
  **no** añade `inputDrvs` para esas fachadas; con `sandbox = false` el
  builder las ve si ya están en el store (sustituidas por la cache firmada o
  construidas antes). No se reconstruyen automáticamente desde el `.drv`
  nuevo.
- **Toolchain**: `CC`/`CXX` apuntan a `clang`/`clang++` del catálogo,
  `AR`/`RANLIB`/`LD`/`STRIP`/... a `binutils` del catálogo,
  `PKG_CONFIG` a `pkg-config` y `PATCHELF` a `patchelf`. Son binarios
  Bionic/Termux; no se usa glibc, sysroot GNU/Linux ni compilador del host.
  `clang` usa `lld` como enlazador por defecto: el proyecto debe declarar
  `lld` en `nativeBuildInputs` (o `overrides`) para tener `ld.lld` en `PATH`.
  `ci/android-m15.sh` materializa el cierre transitivo de
  `clang/binutils/make/pkg-config/patchelf` desde `deps` de `catalog.json`
  (con lista medida de fallback filtrada por el catálogo si faltan `deps` o
  raíces), prepara en `$HOME` un sysroot fusionado (`usr/include` y
  `usr/lib` -> `ndk-sysroot`) y un `resource-dir` fusionado
  (`include` de `clang` + `lib/linux` de `libcompiler-rt`), y compila un
  `hello.c` real con `--sysroot`, `-resource-dir`, `-fuse-ld=lld` y
  `-fno-termux-rpath` (evita incrustar el sysroot transitorio como RUNPATH).
  El binario resultante se ejecuta sin `LD_LIBRARY_PATH` extra; el test
  verifica ELF, ausencia de bytes de `$PREFIX/lib`/sysroot/resource y, con un
  parser ELF64 de la sección dinámica, que no hay `DT_RPATH`/`DT_RUNPATH`
  fuera de `$ORIGIN`. El workflow empuja `nix/termuxpkgs` del commit bajo
  prueba a `$HOME/android-m15-termuxpkgs` y el script exige esa copia (no la
  del flake publicado en el snapshot, que puede ser anterior) y comprueba que
  contiene el export `LD_LIBRARY_PATH = ldLibraryPath`. La relocalización real
  del toolchain en AVD (alineación de 16 KiB en Android 15+,
  `/system/bin/linker64`, headers Bionic) está **implementada en el script
  pero pendiente de ejecutar en AVD**; ver limitaciones.
- **Shebangs y nombres**: un shebang hacia el store de Termux puede superar
  el límite clásico de 255 bytes del kernel Android; se recomienda nombres
  cortos y wrappers (ver `docs/ANDROID-CONSTRAINTS.md`). `setup.sh` reescribe
  shebangs a la ruta del bash del store; es una limitación a validar en
  dispositivo.
- **Hardlinks**: no se asumen; `auto-optimise-store = false` y ninguna fase
  crea hardlinks.
- **`sandbox = false`**: sin aislamiento de Nix; las garantías reales son
  reproducibilidad de entorno de la derivación (`PATH`/flags declarados) y
  que el builder usa solo herramientas del catálogo, no aislamiento del
  filesystem. Ver `docs/adr/0005-sandbox.md`.

### `mkDerivation`

Acepta `pname`, `version`, `name`, `src`, `srcs`, `patches`, `buildInputs`,
`nativeBuildInputs`, `propagatedBuildInputs`, `configureFlags`, `makeFlags`,
`installFlags`, fases personalizadas (`unpackPhase`, `patchPhase`,
`configurePhase`, `buildPhase`, `installPhase`, `fixupPhase`), hooks
(`pre*`/`post*`/`postPhases`), `outputs` (múltiples), `meta`
(`description`, `homepage`, `license`, `platforms`, `mainProgram`),
`passthru`, `dontUnpack/dontPatch/dontConfigure/dontBuild/dontInstall/
dontFixup/dontStrip/dontPatchELF/dontPatchShebang` y `env` extra. Sanitiza
`:` `~` `/` y espacios en el nombre de store. Devuelve una derivación real
(`derivation` nativo, `system = system`) con `overrideAttrs`, `pname`,
`version`, `meta` y `passthru` fusionado.

### `mkShell`

Derivación real (no llama a `stdenv.mkDerivation`, evitando el ciclo) con
cierre de `packages`/`buildInputs`/`nativeBuildInputs`/`inputsFrom`,
instalación trivial de marcador `$out/termuxpkgs-shell`, `shellHook` en
`env` y en `passthru`. Pensada para `nix develop`; la ejecución real de
`nix develop` en Nix 2.36 sobre Android está pendiente de validación en AVD.

### `fetchurl` / `fetchzip` / `fetchTarball`

Envoltorios perezosos sobre `builtins.fetchurl`/`builtins.fetchTarball`.
Aceptan `url`, `sha256` o `hash`, `name`. Si falta el hash, el `throw` ocurre
antes de tocar la red con un mensaje explícito (`termuxpkgs.fetchurl: falta
el hash ...`). No descargan al evaluar si el resultado no se fuerza.
`fetchzip` es alias de `fetchTarball` (no hace strip adicional propio).

### `overlays`, `callPackage` y paquetes propios

- `overlays.composeExtension f g`, `overlays.composeManyExtensions list` y
  `overlays.applyOverlays base list` (fixpoint con `prev //` para que los
  paquetes base sigan visibles).
- `overrides` se fusiona sobre `pkgs` antes de los overlays; los overlays
  reciben `final: prev:` estándar.
- `callPackage` usa un scope con el catálogo + `lib`, `stdenv`,
  `mkDerivation`, `mkShell`, `fetch*`, `system` y devuelve `override`.
- `termuxpkgs` expone `nix`, `termuxNix` (fachadas `nix`/`termux-nix` del
  catálogo), `fromCatalog`, `mkPackage`, `overlayFor` y `packages`.
- `packagesFromDirectory dir scope` / `mkPackages` cargan `*.nix` de un
  directorio y los pasan por `callPackageWith`.
- `templates.default`/`templates.hello-flake` apuntan a
  `examples/hello-flake` (flujo con `termux#...`, `mkDerivation`, `mkShell`,
  `apps` y `devShells`).

## Diferencias con el `stdenv` de nixpkgs

| Aspecto | nixpkgs | termuxpkgs |
| --- | --- | --- |
| Dependencia | `<nixpkgs>` completo | solo `builtins` + catálogo Termux |
| Plataforma | GNU/Linux/macOS, glibc/musl | Android/Bionic (Termux), sin glibc |
| Builder | `stdenv` generado con setup de nixpkgs | `bash` del store + `setup.sh` mínimo |
| Toolchain | gcc/clang + binutils de nixpkgs | `clang`, `binutils`, `libc++`, etc. del catálogo Termux |
| Sandbox | usualmente activado | `sandbox = false` en Android; sin aislamiento |
| Dependencias del catálogo | `inputDrvs` normales | store paths sin contexto; sin `inputDrvs` para fachadas |
| Fases | amplias (cmake/meson/python/etc.) | 6 fases mínimas + fases personalizadas |
| `writeText` | derivación | `builtins.toFile` (texto puro) |
| Hardlinks | permitidos/optimise | no asumidos (SELinux los deniega) |
| Catálogo | paquetes construidos por nixpkgs | fachadas publicadas del flake `termux` |

## Migración progresiva y fachadas publicadas

1. **Se conservan** todas las fachadas actuales de `packages.<system>` del
   flake `termux` y sus `outPath` firmados; no se reescribe su `.drv` ni se
   duplica su catálogo.
2. **Paquetes propios/nuevos** (`packages/nix`, `packages/libgc`,
   `packages/libblake3`, etc.) se declaran como derivaciones nativas reales
   con `termuxpkgs.mkDerivation`/`overlays` y se integran mediante un overlay
   sobre el catálogo (más adelante `gen-flake.py` podrá exponerlos además de
   las fachadas publicadas).
3. **Sin romper** `nix search`, `nix flake show`, `nix build termux#hello`,
   `nix profile` ni la sustitución desde la binary cache firmada: las
   fachadas siguen perezosas; las derivaciones nuevas solo se evalúan al
   forzarlas.
4. **`overrides`** permite inyectar herramientas ausentes o sustitutos sin
   tocar el catálogo; **overlays** agregan paquetes y entornos propios.

## Integración planificada en `gen-flake.py` (pendiente)

No se ha modificado `gen-flake.py` en este cambio. Pasos previstos:

1. **Bundle**: llamar a `scripts/termuxpkgs-bundle.sh "$out_dir"` tras
   generar `flake.nix`/`catalog.json` para copiar la biblioteca a
   `$out_dir/termuxpkgs/`. El script es idempotente y no toca `flake.nix`;
   puede usarse también en `publish-cache.sh` antes de empaquetar
   `termux-flake.tar.gz` (fuera del alcance de este cambio).
2. **`lib`**: exponer en el flake `lib = import ./termuxpkgs/default.nix;`
   (o un wrapper que reciba `pkgs`/`system`), para que consumidores usen
   `termux.lib.termuxpkgs`.
3. **`packages.<system>` / `legacyPackages.<system>`**: mantener las
   fachadas publicadas y, opcionalmente, fusionar paquetes propios
   construidos con `mkDerivation` mediante un overlay/`maybe pkgs` (sin
   sustituir los `outPath` publicados si coinciden).
4. **`templates`**: exponer `templates.default = { description; path =
   ./termuxpkgs/examples/hello-flake; }` (el bundle incluye `examples/`).
5. **`devShells.<system>`**: añadir un shell de desarrollo del catálogo
   (`termuxpkgs.mkShell { packages = [ ... ]; shellHook = ...; }`) cuando el
   `mkShell` esté validado con `nix develop` en AVD.
6. **`apps.<system>`**: generar apps a partir de `meta.mainProgram`/
   `passthru` (o `getExe`) para los paquetes propios y, si se decide, para
   canarios del catálogo; `nix run termux#<pkg>` ya funciona por fallback de
   `packages` con `meta.mainProgram`.
7. **`checks.<system>`**: mantener los canarios y añadir un check de
   evaluación de `termuxpkgs` (equivalente a `eval-smoke.sh`).
8. **Workflow**: añadir `nix/termuxpkgs/**`, `docs/TERMUXPKGS.md`,
   `scripts/termuxpkgs-bundle.sh` y `tests/test_termuxpkgs.py` a los `paths`
   de `flake-eval.yml` y al `validate` de `lint.yml` cuando se apruebe el
   cambio de workflows (no tocado ahora por alcance).

`ci/flake-eval.sh` ya invoca `nix/termuxpkgs/tests/eval-smoke.sh` después de
las pruebas del flake; si `$FLAKE_DIR/termuxpkgs/default.nix` no existe,
`eval-smoke.sh` usa `$REPO_ROOT/nix/termuxpkgs` como fallback.

## Pruebas P1 (estado y criterios)

Objetivo P1: derivaciones nativas reales sobre el catálogo, sin glibc ni
sandbox, verificadas con Nix 2.36 real.

| P1 | Criterio de aceptación | Estado en este cambio |
| --- | --- | --- |
| Derivaciones nativas reales | `mkDerivation` produce `.drv` con `derivation` nativo, builder bash del store, `system = <arch>-android` | **Validado en AVD** (run `49965058332`, `mode=m15`, bootstrap m13): `nix build` de `termuxpkgs-native-smoke` ejecuta (`termuxpkgs-native-ok`); eval en CI (`eval-smoke`) PASS también |
| `mkDerivation` | `pname/version/src/patches/inputs/flags/outputs/meta/passthru/dont*` y `overrideAttrs` evaluables | **Validado** en AVD run `49965058332` y CI run `49947196039` |
| `mkShell` | `mkShell` evalúa como derivación con `shellHook`; `nix develop` funcional | **Validado** en AVD run `49965058332`: `nix develop ... --command bash -c` con coreutils en PATH y `shellHook` del mkShell |
| Toolchain | `clang`/`binutils`/`pkg-config`/`patchelf` del catálogo construyen un binario Bionic y `validate-deb`/ELF pasa | **Validado en AVD x86_64** (run `50007064564`, `mode=m15`, commit `6d8cba1`, `FAILS=0`): cierre de 35 paquetes materializado (prefetch local `file://` firmado), sysroot/resource fusionados, `hello.c` con Makefile compilado por clang/binutils/make/lld, ELF ejecuta sin `LD_LIBRARY_PATH` (`termuxpkgs-c-ok`) y sin `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`; aarch64/teléfono real pendientes |
| Entornos de desarrollo | `devShells` con cierre de inputs y `shellHook` | **Validado** en AVD (`49965058332` y `50007064564`): `nix develop` de `mkShell` con bash/coreutils en PATH y `shellHook`; C/make/Makefile reales validados en el mismo run |
| Build focalizado | construir un paquete propio concreto sin recompilar el catálogo y reutilizando la cache firmada | **Validado parcialmente en AVD x86_64** (`50007064564`): build C real desde fuentes/Makefile con el toolchain del catálogo sin recompilar el catálogo; derivación trivial y `mkShell` también; aarch64/teléfono y paquetes del catálogo siguen S1 |
| Reutilización de cachés | las fachadas siguen sustituyéndose por el mismo `outPath` firmado (`require-sigs`) | **Preservado**: fachadas y `gen-flake.py` mantienen el mismo outPath firmado; añaden `packages.tsv`, `termuxpkgs/`, `templates/`, `apps`, `devShells` y `lib.termuxpkgs` sin `.deb` en evaluación |

## Limitaciones honestas

- **Validación actual**: `eval-smoke` PASS en CI (`49947196039`), builds
  nativos triviales (`mkDerivation`), `mkShell`/`nix develop` y **build C
  real** (Makefile + clang/binutils/make/lld del catálogo) PASS en AVD
  x86_64 (`50007064564`, bootstrap m13, `FAILS=0`); antes `49965058332`.
  Queda pendiente: aarch64 en AVD/teléfono real, paquetes con
  `configure`/CMake/Meson reales, `nix flake check` del flake del catálogo,
  y `apps`/`templates` (`nix run`/`nix flake init`) en AVD.
- **Relocalización del toolchain (validada en AVD x86_64)**: las rutas del
  catálogo son S1 (`RUNPATH=$PREFIX/lib`); `termuxpkgs` exporta
  `LD_LIBRARY_PATH` con el cierre en store y `ci/android-m15.sh` lo
  materializa (35 paquetes; prefetch `curl` a cache local `file://` firmada
  para evitar descargas colgadas de Nix en el AVD), prepara un sysroot y
  resource-dir fusionados en `$HOME` y compila `hello.c` con `--sysroot`,
  `-resource-dir`, `-fuse-ld=lld`, `-fno-termux-rpath`. En `setup.sh` el
  builder define `TMPDIR`/`HOME` escribibles y hace `chmod -R u+w .` tras
  unpack (un `src` directorio del store es 0555 y `cp -a` dejaba el cwd sin
  escritura, rompiendo `make`/`clang`); `make` evita el FIFO jobserver con
  `--jobserver-style=pipe` (o serial). El binario final se comprueba sin
  `LD_LIBRARY_PATH`, sin `$PREFIX/lib` ni rutas del sysroot incrustadas y sin
  `DT_RPATH`/`DT_RUNPATH` ajenos a `$ORIGIN` (parser ELF64 dinámico); layouts
  asumidos y validados en x86_64: `ndk-sysroot` (`include/` + `lib/`),
  `libcompiler-rt` (`lib/clang/*/lib/linux/libclang_rt.builtins-*.a`),
  `clang` (`lib/clang/*/include/stddef.h` y `bin/clang`), `lld/bin/ld.lld`.
  aarch64/teléfono real y otros layouts de paquetes quedan pendientes.
- **`inputDrvs` incompletos** para dependencias del catálogo (fachadas sin
  contexto de string): `mkDerivation` no garantiza que Nix materialice o
  sustituya los `buildInputs` del catálogo antes de construir; el usuario
  debe tenerlos en el store (por ejemplo con `nix build termux#<pkg>` o un
  `mkShell` que los incluya). Mejorarlo requiere que `gen-flake.py` añada
  contexto o un mecanismo de dependencias, fuera de este cambio.
- **`sandbox = false`**: no hay aislamiento; es una decisión de la
  plataforma (`docs/adr/0005-sandbox.md`). No se promete sandbox.
- **Fases mínimas**: no hay cmake/meson/ninja/ninja/autoreconf/zip/unzip en
  `setup.sh`; se cubren con fases personalizadas o paquetes del catálogo
  añadidos a `nativeBuildInputs`.
- **`writeText`** es `builtins.toFile` (no derivación), por lo que no admite
  referencias con contexto de la misma forma que nixpkgs.
- **Evaluación de `fetchurl`**: `builtins.fetchurl`/`fetchTarball` son
  perezosos y no descargan salvo que se fuerce el resultado; los hashes
  SRI/hex se pasan tal cual a `sha256` del primop (si Nix 2.36 rechaza
  alguna forma, usar hex/base32; validar en CI).
- **Integración en `gen-flake.py`**: aplicada (copia `termuxpkgs/` y
  `templates/default`, expone `apps`, `devShells.default` condicional,
  `templates.default` y `lib.termuxpkgs`; `packages.tsv` para `pkg`).
