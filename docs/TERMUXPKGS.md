# termuxpkgs (M15): biblioteca Nix propia sobre el catálogo Termux

Estado: **implementado e integrado en el flake**. Antes de este cambio,
evaluación smoke PASS en CI (`49947196039`) y builds reales validados en AVD
Android x86_64: derivación nativa trivial, `mkShell`/`nix develop`
(`50007064564` y `49965058332`) y build C real con `clang`/`binutils`/`make`/
`lld` (`50007064564`, `FAILS=0`), con prefetch manual y sysroot/resource-dir
preparados en `$HOME`. Este cambio M15 sustituye ese mecanismo por contexto
de derivación en las fachadas y derivaciones declarativas del toolchain
(sysroot, resource-dir y wrappers de clang) y elimina el prefetch manual de
`ci/android-m15.sh`; su validación en CI/AVD queda **pendiente de ejecutar**
(el mantenedor añadirá los IDs nuevos). aarch64 real, teléfono físico,
alineación 16 KiB, C++/CMake/Meson reales y `apps`/`templates` en AVD siguen
pendientes; no se declara validado en dispositivo hasta la matriz P1 en
teléfono.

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
flujo de evaluación (sin red, sin construir, perezoso):
  flake `termux`  ──► packages.<system> (fachadas con outPath/drvPath perezosos
                           │              y contexto appendContext en outPath)
                           ▼
  import nix/termuxpkgs/default.nix { pkgs; system; overrides; overlays }
                           │
        ┌──────────────────┼───────────────────┐
        ▼                  ▼                   ▼
       lib             mkDerivation         mkShell / fetch*
   (puras)          derivation nativo     (drv reales, perezosos)
                           │
                           ├── toolchain declarativo (derivaciones):
                           │   sysroot fusionado, resource-dir y wrappers
                           │   cc/c++/clang/clang++ con flags de clang
                           ▼
     .drv con builder = bash del store/catálogo + setup.sh
     PATH acotado a bash/coreutils/findutils/.../clang/binutils/patchelf/git
     inputDrvs reales para tools, cierre de runtime, buildInputs y toolchain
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

Expone `shell` (ruta del bash del store), `cc`, `ccWrapper`, `tools`,
`toolchain`, `setup` (path de `setup.sh`), `phases`, `initialPath`,
`isAndroid = true`, `isLinux = false` y `hostPlatform`/`buildPlatform`
mínimos. `toolchain` contiene las derivaciones `sysroot`, `resourceDir`,
`wrapper` y `lld`, además de `sysrootPath`, `resourceDirPath`, `ccBin` y
`flags`; se exporta también en el attrset superior (`termuxpkgs.toolchain`).

## Modelo de construcción en Android/Bionic

- **Builder**: `bash` del catálogo/store con
  `args = [ "--noprofile" "--norc" "-e" "-o" "pipefail" <setup.sh> ]`.
  `setup.sh` se añade como input source del store; no se usa `/bin/sh` ni
  `/usr/bin/env` (no existen en Android).
- **PATH reproducible**: se compone solo con `<paquete>/bin` de las 17
  herramientas anteriores más los `buildInputs`/`nativeBuildInputs`/
  `propagatedBuildInputs` declarados. No se añaden rutas del host. Android
  no tiene glibc ni `/bin`; no se asume sandbox de Nix.
- **LD_LIBRARY_PATH reproducible y declarado**: los paquetes S1 del catálogo
  conservan `RUNPATH=$PREFIX/lib`; en store-only no hay symlinks en
  `$PREFIX/lib`. El builder exporta `LD_LIBRARY_PATH` (no sobrescribible por
  `env`) con `<outPath>/lib` del cierre de runtime del toolchain
  (`toolchainRuntimePackages`: `libc++ libllvm lld llvm ndk-sysroot
  libcompiler-rt zlib zstd libffi ncurses ncurses-ui-libs libxml2
  libandroid-glob libiconv liblzma libandroid-support
  libandroid-posix-semaphore glib pcre2 libcrypt openssl openssl3
  ca-certificates readline libsqlite libexpat libbz2 gdbm python
  resolv-conf`, filtrado por presencia en el catálogo/overrides), de las 17
  `requiredTools` y de los `buildInputs`/`nativeBuildInputs`/
  `propagatedBuildInputs` del usuario. Las rutas salen de `outPath` con
  contexto Nix: cada paquete presente queda declarado como `inputDrv` real de
  la derivación (no se consulta el store al evaluar). Las entradas a
  directorios `lib/` inexistentes se ignoran en el enlazador dinámico.
- **Fases** en `setup.sh`: al inicio asegura `TMPDIR`/`HOME` escribibles
  (el builder Nix usa el directorio de build; Android no tiene `/tmp`).
  - `unpackPhase`: `src` directorio o tarball (`tar -xf` con gzip/bzip2/xz
    del catálogo); `srcs` múltiples; detecta un único directorio raíz;
    `.zip` no soportado en el mínimo (usar fase personalizada). Tras copiar
    un `src` directorio del store (modo 0555) hace `chmod -R u+w .` para que
    el cwd/build siga siendo escribible (sin esto `clang` y `make` fallaban
    con `Permission denied` en `TMPDIR`/FIFO jobserver).
  - `patchPhase`: `patch -p1 < parche` para `patches`.
  - `configurePhase`: detecta y ejecuta `bash ./configure --prefix=$out
    $configureFlags` (bash del store evita el shebang `#!/bin/sh`), CMake
    (`cmake -S . -B build`, con `-G Ninja` si `ninja` está en PATH) o Meson
    (`meson setup build --prefix=$out --libdir=lib`), pasando `cmakeFlags` /
    `mesonFlags`; `cmake`/`meson`/`ninja` deben estar en `nativeBuildInputs`.
    Si ninguno existe, omite con aviso. La validación real de CMake/Meson
    depende de que esos paquetes estén publicados en la cache firmada (en
    `ci/android-m15.sh` se omiten con SKIP honesto si faltan del catálogo).
  - `buildPhase`: para Makefile usa `make SHELL=$(command -v bash)` con `-j`
    (`NIX_BUILD_CORES`) y `--jobserver-style=pipe` si make lo soporta
    (evita el FIFO jobserver en app data); sin `>1` ejecuta serial (nunca
    `-j1`). Para CMake usa `cmake --build build --parallel`; para Meson
    `ninja -C build` (o `meson compile -C build`); sin Makefile omite.
  - `installPhase`: `make install $installFlags`, `cmake --install build`,
    `ninja -C build install` / `meson install -C build`, o `mkdir -p $out`.
    Crea todos los directorios de `outputs`.
  - `fixupPhase`: `patchShebangs` (reescribe `#!/bin/sh` y `#!/bin/bash` a la
    ruta del bash del store, y `#!/usr/bin/env <interp>` resolviendo
    `<interp>` con `command -v` en el PATH del store; si no se resuelve avisa
    y conserva el shebang), `strip --strip-unneeded` de ELF si
    `dontStrip != 1`, y `patchelf` de rpath/interpreter solo si se define
    `env.termuxpkgs_rpath` / `termuxpkgs_interpreter` y
    `dontPatchELF != 1`.
  - Hooks: `preUnpack/postUnpack/.../postFixup/postPhases`, y fases
    personalizadas vía argumentos `buildPhase`, `installPhase`, etc. (se
    pasan como `termuxpkgs_custom_<fase>` y `runHook` las evaluúa).
- **Dependencias del catálogo con contexto**: las fachadas de `termux` son
  attrsets con `outPath`/`drvPath` perezosos. En `gen-flake.py`, `outPath`
  lleva contexto Nix añadido con `builtins.appendContext`:
  `{ "<p.drvPath>" = { outputs = [ "out" ]; }; }` (la clave es la cadena de
  `catalog.json`, sin contexto, y el `.drv` de la fachada se materializa con
  `builtins.toFile` tras forzar recursivamente `deepSeq depDrvs` con
  `builtins.seq`). `drvPath` devuelve ese `toFile` perezoso; `meta`, `name`,
  `pname`, `version`, `description` y `mainProgram` no llevan contexto.
  `mkDerivation` propaga el contexto de `outPath` al pasar
  `buildInputs`/`nativeBuildInputs`/`propagatedBuildInputs`, `PATH`,
  `LD_LIBRARY_PATH`, `src`/`srcs`, `CC`/`CXX` y el toolchain al entorno de la
  derivación: el `.drv` nuevo declara el `.drv` de cada fachada en
  `inputDrvs`, y Nix materializa/sustituye ese cierre desde la cache firmada
  sin consultar el store al evaluar. `nix search`/`nix flake show` no fuerzan
  `outPath`/`drvPath` y no materializan el catálogo; solo al forzar un
  paquete se materializa su cierre de `.drv`.
- **Toolchain declarativo**: `termuxpkgs` crea derivaciones reales en el
  store para el sysroot fusionado (`<sysroot>/usr/{include,lib}` ->
  `ndk-sysroot`), el `resource-dir` fusionado (`include` de `clang` +
  `lib/linux` de `libcompiler-rt`) y un wrapper de clang (`cc`/`c++`/
  `clang`/`clang++`) que pasa `--sysroot`, `-resource-dir`, `-fuse-ld=lld` y
  `-fno-termux-rpath` sin flags manuales del proyecto. `CC`/`CXX` apuntan a
  esos wrappers; `AR`/`RANLIB`/`STRIP`/`OBJCOPY`/... a `binutils` del
  catálogo, `LD` a `lld` si está presente (si no, a `binutils`),
  `PKG_CONFIG` a `pkg-config` y `PATCHELF` a `patchelf`. Son binarios
  Bionic/Termux; no se usa glibc, sysroot GNU/Linux ni compilador del host.
  El wrapper C++ añade `-stdlib=libc++` y usa headers/libs de `libc++` del
  catálogo (enlaza estático si existe `libc++.a`); la validación C++ en AVD
  queda pendiente. Las derivaciones del toolchain son `inputDrvs` reales de
  cada `mkDerivation` (vía `CC`/`CXX`, `PATH`, `LD_LIBRARY_PATH` y
  `TERMUXPKGS_SYSROOT`/`TERMUXPKGS_RESOURCE_DIR`).
  `ci/android-m15.sh` ya **no** hace prefetch manual con `curl` ni prepara
  sysroot/resource en `$HOME`: comprueba que el store inicial no trae el
  toolchain, verifica `require-sigs = true` y lanza un `nix build` del
  proyecto para que Nix resuelva y sustituya el cierre desde la cache firmada.
  El test C real (con biblioteca dinámica y `$ORIGIN`) se ejecuta sin
  `LD_LIBRARY_PATH` extra; el parser ELF64 dinámico comprueba que no hay
  `DT_RPATH`/`DT_RUNPATH` fuera de `$ORIGIN`. El runner incluye C++ y proyectos
  `configure`/CMake/Meson (estos dos últimos solo si `cmake`/`meson` están en
  el catálogo publicado; si faltan se reporta SKIP honesto, y si fallan al
  construir, FAIL). El workflow empuja `nix/termuxpkgs` del commit bajo prueba
  a `$HOME/android-m15-termuxpkgs` y el script exige esa copia (no la del
  flake publicado en el snapshot, que puede ser anterior), comprobando que
  contiene el export `LD_LIBRARY_PATH = ldLibraryPath` y el toolchain
  declarativo (`TERMUXPKGS_SYSROOT`). La validación de este nuevo diseño en
  AVD/CI está pendiente de ejecutar; los runs `50007064564`/`49965058332`
  corresponden al mecanismo anterior con prefetch manual. La alineación de
  16 KiB en Android 15+ y aarch64/teléfono real siguen pendientes; ver
  limitaciones.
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
`nativeBuildInputs`, `propagatedBuildInputs`, `configureFlags`, `cmakeFlags`,
`mesonFlags`, `makeFlags`, `installFlags`, fases personalizadas
(`unpackPhase`, `patchPhase`, `configurePhase`, `buildPhase`, `installPhase`,
`fixupPhase`), hooks (`pre*`/`post*`/`postPhases`), `outputs` (múltiples),
`meta` (`description`, `homepage`, `license`, `platforms`, `mainProgram`),
`passthru`, `dontUnpack/dontPatch/dontConfigure/dontBuild/dontInstall/
dontFixup/dontStrip/dontPatchELF/dontPatchShebang` y `env` extra. Sanitiza
`:` `~` `/` y espacios en el nombre de store. Propaga contexto Nix de
`src`/`srcs` (los paths se interpolan, copiándolos al store), inputs y
toolchain; los campos `meta`/`name`/`pname`/`version` no llevan contexto.
Devuelve una derivación real (`derivation` nativo, `system = system`) con
`overrideAttrs`, `pname`, `version`, `meta` y `passthru` fusionado.

### `mkShell`

Derivación real (no llama a `stdenv.mkDerivation`, evitando el ciclo) con
cierre de `packages`/`buildInputs`/`nativeBuildInputs`/`inputsFrom`,
instalación trivial de marcador `$out/termuxpkgs-shell`, `shellHook` en
`env` y en `passthru`. Validada en AVD x86_64 con `nix develop
--command bash -c` (bash/coreutils en PATH y `shellHook`).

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
| Toolchain | gcc/clang + binutils de nixpkgs | `clang`, `binutils`, `libc++`, etc. del catálogo Termux; sysroot/resource-dir/wrappers como derivaciones propias |
| Sandbox | usualmente activado | `sandbox = false` en Android; sin aislamiento |
| Dependencias del catálogo | `inputDrvs` normales | `outPath` con contexto (`appendContext` al `.drv` de la fachada); `inputDrvs` reales |
| Fases | amplias (cmake/meson/python/etc.) | 6 fases mínimas + configure/CMake/Meson/Ninja + fases personalizadas |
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

## Integración en `gen-flake.py` (aplicada)

`scripts/gen-flake.py` copia `nix/termuxpkgs/` y `templates/default` al flake
publicado, y expone:

1. `lib.termuxpkgs` (import `./termuxpkgs/default.nix`);
2. `packages.<system>`/`legacyPackages.<system>` con las fachadas publicadas
   (mismos `outPath` firmados) más `packages.tsv` para `pkg`;
3. `apps.<system>` con `meta.mainProgram` (`hello`, `ripgrep`, `vim`, `python`,
   `git`, `nano`, etc.);
4. `devShells.<system>.default` condicional a que el catálogo tenga el
   toolchain completo (validado con `nix develop` en AVD);
5. `templates.default` → `templates/default` (flujo `termuxpkgs` de proyecto);
6. `checks.<system>` con canarios;
7. `nix/termuxpkgs/**` dispara `flake-eval` sin build (`ci-plan.py`/workflows).

`ci/flake-eval.sh` invoca `nix/termuxpkgs/tests/eval-smoke.sh`. La plantilla
`nix/termuxpkgs/examples/hello-flake/` sigue como ejemplo adicional; `nix flake
init/new` y `apps`/`templates` en AVD quedan pendientes de validación.

## Pruebas P1 (estado y criterios)

Objetivo P1: derivaciones nativas reales sobre el catálogo, sin glibc ni
sandbox, verificadas con Nix 2.36 real.

| P1 | Criterio de aceptación | Estado en este cambio |
| --- | --- | --- |
| Derivaciones nativas reales | `mkDerivation` produce `.drv` con `derivation` nativo, builder bash del store, `system = <arch>-android` | **Validado en AVD** (run `49965058332`, `mode=m15`, bootstrap m13): `nix build` de `termuxpkgs-native-smoke` ejecuta (`termuxpkgs-native-ok`); eval en CI (`eval-smoke`) PASS también |
| `mkDerivation` | `pname/version/src/patches/inputs/flags/outputs/meta/passthru/dont*` y `overrideAttrs` evaluables | **Validado** en AVD run `49965058332` y CI run `49947196039` |
| `mkShell` | `mkShell` evalúa como derivación con `shellHook`; `nix develop` funcional | **Validado** en AVD run `49965058332`: `nix develop ... --command bash -c` con coreutils en PATH y `shellHook` del mkShell |
| Toolchain | `clang`/`binutils`/`pkg-config`/`patchelf` del catálogo construyen un binario Bionic y `validate-deb`/ELF pasa | **Validación previa en AVD x86_64** (run `50007064564`, `mode=m15`, commit `6d8cba1`, `FAILS=0`): cierre de 35 paquetes materializado con prefetch local `file://` manual, sysroot/resource en `$HOME`, `hello.c` con Makefile compilado por clang/binutils/make/lld, ELF ejecuta sin `LD_LIBRARY_PATH` (`termuxpkgs-c-ok`) y sin `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`. El diseño actual (contexto de derivación + toolchain declarativo sin prefetch) queda **pendiente de validar en el próximo run AVD**; aarch64/teléfono real pendientes |
| Entornos de desarrollo | `devShells` con cierre de inputs y `shellHook` | **Validado** en AVD (`49965058332` y `50007064564`): `nix develop` de `mkShell` con bash/coreutils en PATH y `shellHook`; C/make/Makefile reales validados en el mismo run |
| Build focalizado | construir un paquete propio concreto sin recompilar el catálogo y reutilizando la cache firmada | **Validado parcialmente en AVD x86_64** (`50007064564`): build C real desde fuentes/Makefile con el toolchain del catálogo sin recompilar el catálogo; derivación trivial y `mkShell` también; aarch64/teléfono y paquetes del catálogo siguen S1 |
| Reutilización de cachés | las fachadas siguen sustituyéndose por el mismo `outPath` firmado (`require-sigs`) | **Preservado**: fachadas y `gen-flake.py` mantienen el mismo outPath firmado; añaden `packages.tsv`, `termuxpkgs/`, `templates/`, `apps`, `devShells` y `lib.termuxpkgs` sin `.deb` en evaluación |

## Limitaciones honestas

- **Validación actual**: los runs históricos (`eval-smoke` CI `49947196039`,
  AVD `49965058332`/`50007064564`) validaron la versión previa. Este cambio
  M15 implementa y deja **pendiente de validar en el próximo run**:
  (a) `outPath` de fachadas con `appendContext` y su propagación a `inputDrvs`
  de `mkDerivation`/`mkShell`; (b) sysroot/resource-dir/wrappers de clang como
  derivaciones declarativas, sin prefetch manual ni preparación en `$HOME`;
  (c) validación en AVD x86_64 de C++ con libc++ y de CMake/Meson si esos
  paquetes están en la cache firmada publicada; (d) que el store inicial sin
  toolchain lo obtiene automáticamente de la cache con `require-sigs = true`.
  Queda pendiente además: aarch64 en AVD/teléfono real, alineación 16 KiB,
  paquetes con `configure`/CMake/Meson reales si no están publicados,
  `nix flake check` del flake del catálogo y `apps`/`templates` (`nix run`/
  `nix flake init`) en AVD.
- **Relocalización del toolchain (diseño nuevo pendiente de validar en AVD)**:
  las rutas del catálogo son S1 (`RUNPATH=$PREFIX/lib`); `termuxpkgs` exporta
  `LD_LIBRARY_PATH` con el cierre en store, cuyas rutas llevan contexto Nix y
  quedan declaradas como `inputDrvs`. Las derivaciones `toolchainSysroot`
  (`<out>/usr/{include,lib}` -> `ndk-sysroot`), `toolchainResource`
  (`include` de `clang` + `lib/linux` de `libcompiler-rt`) y
  `toolchainCcWrapper` (`cc`/`c++`/`clang`/`clang++` con `--sysroot`,
  `-resource-dir`, `-fuse-ld=lld`, `-fno-termux-rpath`) se construyen en el
  store; el proyecto no pasa flags manuales ni prepara directorios en
  `$HOME`. `ci/android-m15.sh` comprueba que el store inicial no trae el
  toolchain, exige `require-sigs` y comprueba que tras el `nix build` el
  cierre está en el store sin `.deb`. En `setup.sh` el builder define
  `TMPDIR`/`HOME` escribibles y hace `chmod -R u+w .` tras unpack (un `src`
  directorio del store es 0555 y `cp -a` dejaba el cwd sin escritura,
  rompiendo `make`/`clang`); `make` evita el FIFO jobserver con
  `--jobserver-style=pipe` (o serial). El binario final se comprueba sin
  `LD_LIBRARY_PATH` extra, sin `$PREFIX/lib` incrustado y sin
  `DT_RPATH`/`DT_RUNPATH` ajenos a `$ORIGIN` (parser ELF64 dinámico); layouts
  asumidos a validar: `ndk-sysroot` (`include/` + `lib/`), `libcompiler-rt`
  (`lib/clang/*/lib/linux/libclang_rt.builtins-*.a`), `clang`
  (`lib/clang/*/include/stddef.h` y `bin/clang`), `lld/bin/ld.lld`.
  aarch64/teléfono real, 16 KiB y otros layouts quedan pendientes.
- **Contexto de derivación materializado en evaluación**: forzar
  `outPath`/`drvPath` de un paquete ejecuta `seq`/`deepSeq` y `builtins.toFile`
  para su cierre de `.drv` (archivos de texto, no outputs ni `.deb`). `nix
  search`/`nix flake show` no lo fuerzan; `meta`/`name` no llevan contexto.
  `builtins.appendContext` llama a `ensurePath` sobre la clave del `.drv` (en
  modo read-only Nix lo omite); si un entorno materializara `outPath` durante
  la evaluación se escribirían `.drv` en el store, comportamiento esperado de
  este diseño. No se inventan `outPath`: siguen siendo los firmados.
- **`sandbox = false`**: no hay aislamiento; es una decisión de la
  plataforma (`docs/adr/0005-sandbox.md`). No se promete sandbox.
- **Fases mínimas**: `setup.sh` cubre `configure`, CMake y Meson/Ninja con
  detección automática, pero `autoreconf`/`zip`/`unzip` no se ejecutan; se
  cubren con fases personalizadas o paquetes del catálogo añadidos a
  `nativeBuildInputs`. La validación real de CMake/Meson depende de su
  publicación en la cache firmada (si faltan, el runner reporta SKIP honesto;
  si están y fallan, FAIL). C++ usa libc++ del catálogo y enlaza estático si
  existe `libc++.a`; queda pendiente validarlo en AVD.
- **`writeText`** es `builtins.toFile` (no derivación), por lo que no admite
  referencias con contexto de la misma forma que nixpkgs.
- **Evaluación de `fetchurl`**: `builtins.fetchurl`/`fetchTarball` son
  perezosos y no descargan salvo que se fuerce el resultado; los hashes
  SRI/hex se pasan tal cual a `sha256` del primop (si Nix 2.36 rechaza
  alguna forma, usar hex/base32; validar en CI).
- **Integración en `gen-flake.py`**: aplicada (copia `termuxpkgs/` y
  `templates/default`, expone `apps`, `devShells.default` condicional,
  `templates.default` y `lib.termuxpkgs`; `packages.tsv` para `pkg`).
