# termuxpkgs (M15): biblioteca Nix propia sobre el catálogo Termux

Estado: **implementado, integrado en el flake y validado en AVD Android
x86_64**. Contexto de derivación con `appendContext`/`inputDrvs` verificado en
CI (`flake-eval` runs `50139759319`/`50154723369`, `eval-smoke FAILS=0`) y
flujo publicado completo validado en AVD (`mode=m15` run `50198793747`, commit
`f5ac066`, bootstrap `m18`, **`FAILS=0`**). Validación final de plantillas de
lenguajes en AVD: `mode=m15` **`50229981149` success `FAILS=0`** (snapshot
`01aca19b…`, `termuxpkgsSha256=06b47de1…`) y, con bootstrap m19 y snapshot
final `9ae1aa95…`, **`50244989868` success `FAILS=0`** (log en
`docs/evidence/m19/m15-50244989868.log`): C/C++/Autotools/CMake/
Meson(`recipes.meson` 1.12.1)/Python y **Rust/Cargo, Go, Node.js y
Java/OpenJDK 21 y 17** con ejecución real, verificación ELF/RUNPATH/wrapper y
sin `.deb` nuevos; **`npm` del flake publicado validado**: `npm --version`
`12.2.3`, instalación offline real del tarball vendorizado `ms 2.1.3` y
ejecución con `node` (`npm-ms-ok`). Histórico: `50242018101` falló solo el
bloque npm (`FAILS=2`) por faltar el cierre de `node` en `LD_LIBRARY_PATH`
(`libcares.so`), corregido en `2a308b1`/`6f9cd41`.
Runs previos de diagnóstico (`50226431261` Node PASS/Go warning y
`50228247668` Go interpolación Nix) son históricos. El runner `mode=m15`
valida el flujo del usuario final **exclusivamente desde el flake publicado
por `tarball+https`** (sin copia de `nix/termuxpkgs` del checkout): metadata,
`flake show/check/run`, `flake init -t <publicado>#<plantilla>`, `flake lock`
con `narHash`, `nix build`/ejecución, `nix develop`, `print-dev-env --json`,
reutilización del store, y proyectos reales C, C++, Autoconf/Automake
(`autoreconf -fi`+`./configure`+`make install`), CMake, Meson/Ninja (receta
`termuxpkgs.recipes.meson` con sdist fijado de PyPI por URL+sha256 y python
del catálogo), Rust, Go, Node y Java. El workflow calcula
`M15_EXPECT_TERMUXPKGS_SHA256` (`scripts/termuxpkgs-hash.py`) y el script
compara el hash del árbol `termuxpkgs` publicado (`termuxpkgs.sha256` y
`lib.termuxpkgsBundle`): si el snapshot publicado es anterior al commit,
**falla claro**; por eso `mode=m15` exige publicar un snapshot nuevo antes de
lanzar el AVD.
El store inicial no trae raíces del toolchain: `nix build` resuelve
toolchain/sysroot/resource/libc++ automáticamente desde la cache firmada
(`require-sigs`, sin prefetch manual ni sysroot en `$HOME`, sin `.deb` nuevos),
y los binarios C/C++/Autotools/CMake/Meson/Rust/Go/Node/Java ejecutan sin
`LD_LIBRARY_PATH` extra y sin RUNPATH ajeno a `$ORIGIN`/store. La
configuración distribuida del bootstrap incluye la red conservadora validada
en teléfono físico (`http2 = false`, `http-connections = 2`, timeouts y
reintentos); `pkg update`/`reconcile` la añaden si falta sin pisar claves
personalizadas. Las plantillas usan `inputs.termux.url = "flake:termux"`
(registro local, sin ruta absoluta) e `inputs.nixpkgs.follows = "termux"`;
el flake expone `legacyPackages.<system>.bashInteractive = bash` del catálogo
para que `nix develop` no intente resolver `nixpkgs#bashInteractive` por la
red ni muestre el aviso `cannot find flake 'flake:nixpkgs'`, respetando a la
vez un input `nixpkgs` explícito del proyecto. Para un lock portable se usa
`nix flake lock --override-input termux tarball+<snapshot-inmutable>` sin
editar la plantilla. La plantilla
Python (`buildPythonApplication`) está publicada desde el commit `6489b06` y
validada en AVD por `mode=m15` runs `50202722848` y `50209211898`
(`FAILS=0`: wrapper con `readlink` para symlinks, ejecución directa y por
symlink `termuxpkgs-python-ok` sin `LD_LIBRARY_PATH`). El teléfono físico
aarch64 validó la matriz base M13/m18 (`dev/device-validate-m13.sh
--with-interrupt`, `FAILS=0`, 63 PASS, 1 SKIP; log archivado en
`docs/evidence/m18/`), pero **M15 y 16 KiB en teléfono y
aarch64 en AVD siguen pendientes** (teléfono desconectado al cierre); no se
declara validado M15 en dispositivo.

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
| `nix/termuxpkgs/recipes/meson.nix` | Receta Meson desde sdist PyPI fijado (URL+sha256) con `buildPythonApplication` y python del catálogo. |
| `nix/termuxpkgs/templates/{default,cxx,autotools,cmake,meson,python,rust,go,node,java}/` | Plantillas publicadas por `gen-flake.py` y usadas por `nix flake init -t`. |
| `nix/termuxpkgs/examples/hello-flake/` | Ejemplo completo (copia sincronizada de `templates/default`). |
| `nix/termuxpkgs/examples/hello-{rust,go,node,java}/` | Ejemplos sincronizados de las plantillas de lenguajes (mismos fuentes, lockfiles y vendor). |
| `nix/termuxpkgs/tests/eval-smoke.sh` | Smoke de evaluación con Nix 2.36 (sin construir). |
| `scripts/termuxpkgs-bundle.sh` | Copia `nix/termuxpkgs/` a `DEST/termuxpkgs/` del flake generado. |
| `scripts/termuxpkgs-hash.py` | Hash determinista del árbol `termuxpkgs` (mismo algoritmo que `gen-flake.py`; lo usa el workflow M15). |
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
`mkPackages`, `templates` (default/cxx/autotools/cmake/meson/python/rust/go/
node/java/hello-flake), `examples` (hello-flake/hello-rust/hello-go/
hello-node/hello-java), `buildPythonApplication`, `recipes` (`recipes.meson`),
`writeText`, `writeShellScript`/`writeShellScriptBin`,
`runCommand`/`runCommandLocal`.

### `buildPythonApplication` y `recipes.meson`

Helper mínimo para aplicaciones Python puras sin pip ni red: copia el árbol
desempaquetado a `$out/lib/<pname>`, añade el `python` del catálogo a
`nativeBuildInputs` (como `inputDrv` real) y genera `$out/bin/<mainProgram>`
con `PYTHONPATH` y `exec` del `python3` del catálogo. Acepta `pname`,
`version`, `src`, `entryPoint` (por defecto `<mainProgram>.py`),
`mainProgram`, `installPhase`, `meta`, etc.

`recipes.meson` (en `nix/termuxpkgs/recipes/meson.nix`) empaqueta Meson
1.12.1 desde el sdist fijado de PyPI (`url` + `sha256` versionados, sin
descarga abierta) con `buildPythonApplication` y `entryPoint = "meson.py"`.
Meson no existe en termux-main APT; esta es la vía mínima reproducible en el
AVD mientras no se publique un paquete Meson en la cache del catálogo. Si se
publica `meson` en el flake, la plantilla M15 lo prefiere (`catalog.meson`);
si falta `ninja` o `python`, el runner reporta `SKIP` honesto. La publicación
del paquete Meson en el catálogo requeriría un frente de CI de overlay/cache
(recipe `packages/meson` + build firmado y entrada en `packages.json`), que no
se simula aquí.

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
    ruta del bash del store conservando argumentos directos como `-e`,
    `#!/usr/bin/env <interp>`/`env -S <interp>` resolviendo `<interp>` con
    `command -v` en el PATH del store; si no se resuelve avisa y conserva el
    shebang; reescribe in-place sin romper CRLF/ficheros sin salto final),
    valida que todo ELF corresponda a `TERMUXPKGS_SYSTEM` aunque
    `dontStrip`/`dontPatchELF` estén activos, hace `strip --strip-unneeded`
    de ELF EXEC/DYN (incluidas bibliotecas sin bit ejecutable) si
    `dontStrip != 1`, y aplica `patchelf` de rpath a todo ELF EXEC/DYN y de
    interpreter solo a ficheros con `PT_INTERP` cuando se define
    `env.termuxpkgs_rpath` / `termuxpkgs_interpreter` y
    `dontPatchELF != 1`. Un intérprete no Android/Bionic o un fallo de
    `patchelf` es fatal.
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
  El wrapper C++ añade `-stdlib=libc++`, usa headers/libs de `libc++` del
  catálogo y añade `-Wl,-rpath,<libc++>/lib` (store) para que
  `libc++_shared.so` se resuelva sin `LD_LIBRARY_PATH` ni `$PREFIX/lib`
  (validado en AVD `50154403273`; si existe `libc++.a` se conserva el intento
  de enlace estático). Las derivaciones del toolchain son `inputDrvs` reales de
  cada `mkDerivation` (vía `CC`/`CXX`, `PATH`, `LD_LIBRARY_PATH` y
  `TERMUXPKGS_SYSROOT`/`TERMUXPKGS_RESOURCE_DIR`).
  `ci/android-m15.sh` (flujo vigente desde `50198793747`) **no** usa prefetch
  manual con `curl`, no prepara sysroot/resource en `$HOME` ni copia
  `nix/termuxpkgs` del checkout: entra por
  `nix flake metadata tarball+https://.../termux-flake.tar.gz`, y el workflow
  pasa `M15_EXPECT_TERMUXPKGS_SHA256` (calculado con
  `scripts/termuxpkgs-hash.py`); el script verifica `termuxpkgs.sha256` y
  `lib.termuxpkgsBundle` contra ese hash y falla claro si el snapshot es
  anterior al commit o no coincide. Comprueba que el store inicial no trae el
  toolchain, verifica `require-sigs = true` y lanza un `nix build` del
  proyecto para que Nix resuelva y sustituya el cierre desde la cache firmada.
  El test C real (con biblioteca dinámica y `$ORIGIN`) se ejecuta sin
  `LD_LIBRARY_PATH` extra; el parser ELF64 dinámico comprueba que no hay
  `DT_RPATH`/`DT_RUNPATH` fuera de `$ORIGIN` o del store Nix (`$PREFIX/nix/
  store/` o `/nix/store/`). El runner incluye C++ y proyectos `configure`/
  CMake/Meson (los dos últimos solo si `cmake`/`meson` están en el catálogo
  publicado; si faltan se reporta SKIP honesto, y si fallan al construir,
  FAIL), además de la plantilla Python (`buildPythonApplication`) y su
  ejecución directa y por symlink con `readlink`. `NIX_CONFIG` del runner usa
  `http2=false`, `http-connections=4`, `max-substitution-jobs=4`,
  `connect-timeout=10`, `stalled-download-timeout=30` y
  `filetransfer-retry-attempts=3`, con `timeout -k` en los `nix build`/`nix
  develop` para que un SIGTERM atrapado no bloquee el job. Validación vigente
  en AVD x86_64 (`FAILS=0`): `50198793747` (commit `f5ac066`, bootstrap `m18`:
  plantillas default/cxx/autotools/cmake/meson), `50202722848` (commit
  `1496327`, añade plantilla Python) y `50209211898` (commit `a045b57`,
  wrapper Python por symlink, snapshot `54c13c4d…`). Mecanismo anterior
  (prefetch manual/copia del checkout) validado en `50154403273` (AVD, C/C++/
  `nix develop`/`print-dev-env`) y runs `49965058332`/`50007064564`, hoy
  histórico. La alineación de 16 KiB en Android 15+ y **M15** en
  aarch64/teléfono siguen pendientes (la base M13/m18 del teléfono sí está
  validada); ver limitaciones.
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
- `templates.default`/`templates.cxx`/`templates.autotools`/
  `templates.cmake`/`templates.meson`/`templates.python`/
  `templates.rust`/`templates.go`/`templates.node`/`templates.java` y
  `templates.hello-flake` publican
  proyectos completos que consumen el flake `termux` y usan
  `termux.lib.termuxpkgs` (sin input `termuxpkgs` aparte), con `apps`,
  `devShells` y fuentes en el mismo directorio. `examples/hello-flake` es
  copia sincronizada de `templates/default`; `examples/hello-{rust,go,node,java}`
  lo son de sus plantillas respectivas (verificado por tests).
- `rust`/`go`/`node`/`java` construyen proyectos reales con lockfiles fijados
  y dependencias vendorizadas (sin red en el build): `rust` con Cargo
  `--offline --locked` y crate `cfg-if` 1.0.5, fusionando `rust` +
  `rust-std-*` en un sysroot del store para `rustc --sysroot`; `go` con
  `-mod=vendor` y `github.com/google/uuid` v1.6.0; `node` con Node.js y el
  tarball npm `ms` 2.1.3 cuya integridad coincide con `package-lock.json`
  (verificada offline por `verify.js`); `java` con `javac`/`jar`/`java` de
  `openjdk-21` (o `openjdk-17` como fallback, y variantes `openjdk17`/
  `openjdk21`) usando la ruta real `$jdk/lib/jvm/java-<ver>-openjdk` y wrapper
  con `LD_LIBRARY_PATH` al store. `npm` no se ejecuta en el build de la
  plantilla (la dependencia está vendorizada), pero el runner M15 con el
  snapshot final `9ae1aa95…` **sí lo valida desde el flake publicado**:
  `nix build termux#npm` (`12.2.3`) y `termux#nodejs`, `npm --version`,
  `npm install --offline` del tarball vendorizado `ms 2.1.3` y ejecución con
  `node` (`npm-ms-ok`), con el cierre del store en `LD_LIBRARY_PATH`
  (el node S1 necesita `libcares.so` y demás deps directas).
- `autotools` reubica los scripts/datos de `autoconf`/`automake` del catálogo
  a un prefijo del store (sustituyendo el prefijo Termux incrustado) y enlaza
  `perl`/`m4`/`sh` del catálogo; el proyecto ejecuta `autoreconf -fi`,
  `./configure` y `make install` reales con `preConfigure` y exporta
  `PERL5LIB` a la librería estándar del perl del catálogo. `cmake` incluye
  `catalog.cmake`/`catalog.ninja` si están publicados; `meson` usa
  `tp.recipes.meson` + `catalog.ninja` + `catalog.python`.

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

`scripts/gen-flake.py` copia `nix/termuxpkgs/` completo (`default.nix`,
`lib.nix`, `overlays.nix`, `setup.sh`, `recipes/`, `templates/`, `examples/`,
`tests/`) y `templates/*` al flake publicado; escribe `termuxpkgs.sha256`
(hash determinista del árbol empaquetado, `bundle_sha256`) y lo expone como
`lib.termuxpkgsBundle`. Expone:

1. `lib.termuxpkgs` (import `./termuxpkgs/default.nix`) y
   `lib.termuxpkgsBundle`;
2. `packages.<system>`/`legacyPackages.<system>` con las fachadas publicadas
   (mismos `outPath` firmados) más `packages.tsv` para `pkg`;
3. `apps.<system>` con `meta.mainProgram` (`hello`, `ripgrep`, `vim`, `python`,
   `git`, `nano`, etc.);
4. `devShells.<system>.default` condicional a que el catálogo tenga el
   toolchain completo (validado con `nix develop` en AVD);
5. `templates.{default,cxx,autotools,cmake,meson,python,rust,go,node,java}`
   con proyectos completos (`src`/fuentes incluidas; `nix flake init -t
   <flake>#<plantilla>`); `termuxpkgs/examples/hello-{flake,rust,go,node,java}`
   se copian con el árbol `termuxpkgs/` y se exponen en
   `lib.termuxpkgs.examples`;
6. `checks.<system>` con canarios;
7. `nix/termuxpkgs/**` dispara `flake-eval` sin build (`ci-plan.py`/workflows).

El flujo `mode=m15` (`ci/android-m15.sh`) no copia `nix/termuxpkgs` del
checkout: entra por `nix flake metadata tarball+https://.../termux-flake.tar.gz`,
verifica el árbol/hashes publicados contra `M15_EXPECT_TERMUXPKGS_SHA256`
(calculado por el workflow con `scripts/termuxpkgs-hash.py`; si el snapshot
es anterior al commit, falla), ejecuta `flake show --all-systems`, `flake
check --no-build`, `nix run #hello`, y por cada plantilla `flake init -t`,
`flake lock` con el input reescrito al `tarball+https` (sin registro local),
`nix build`, ejecución y parser ELF. Tras el primer build comprueba la
materialización automática del toolchain sin `.deb` nuevos y la ausencia de
`$PREFIX/lib`/RUNPATH ajeno; valida `nix develop` no interactivo,
`nix print-dev-env --json` (PATH/CC/LD_LIBRARY_PATH/TERMUXPKGS_SYSROOT del
store, `bashFunctions` no vacío) y repite el build comparando `outPath`,
manifiesto del store (idéntico) y log sin `downloading`/`copying path`.
Mantiene `NIX_CONFIG` conservador (`http2=false`, `http-connections=4`,
`max-substitution-jobs=4`, timeouts) y exige `require-sigs=true`.

El presupuesto de `timeout` literales del script suma **3300 s** (<7200 s;
máximo 600 s por comando). La validación en AVD `mode=m15` de este flujo
requiere un **snapshot publicado con `termuxpkgs.sha256` y las plantillas
esperadas** cuyo hash coincida con `M15_EXPECT_TERMUXPKGS_SHA256`; si falta o
es anterior al commit, el script falla de forma explícita en la verificación
de hash en lugar de dar un PASS falso con una biblioteca anterior. Validado
así en `50198793747`, `50202722848` y `50209211898`; `ci/flake-eval.sh`
invoca `nix/termuxpkgs/tests/eval-smoke.sh`.

## Plantillas de lenguajes (Rust/Cargo, Go, Node.js/npm, Java/OpenJDK)

Estado: **implementadas, empaquetadas y validadas en AVD `mode=m15`**
(`50229981149` **success `FAILS=0`**, snapshot `01aca19b…`,
`termuxpkgsSha256=06b47de1…`) en `nix/termuxpkgs/templates/`, expuestas por
`gen-flake.py`: C/C++/Autotools/CMake/Meson/Python más **Rust/Cargo, Go,
Node.js y Java/OpenJDK 21 y 17** con construcción y ejecución reales,
verificación ELF/RUNPATH/wrapper y sin `.deb` nuevos; **`npm` validado** en
m19 `50244989868` (`npm --version 12.2.3` + instalación offline `ms 2.1.3` y
ejecución con node; log `docs/evidence/m19/m15-50244989868.log`). Histórico
de diagnóstico: `50226431261`
(Node PASS, warning Go) y `50228247668` (interpolación Nix en Go), superados
por `50229981149`.

Catálogo publicado x86_64 consultado para esta implementación (`cache/x86_64/catalog.tsv`
y snapshot `termux-flake.tar.gz` con `catalog.json`: 2466 paquetes,
`generated=2026-12-17T04:46:34Z`; consulta histórica previa a B16; el snapshot
del run M15 final es `50244989868` (snapshot `9ae1aa95…`; antes `01aca19b…`/`50229981149`); el corte B16 final es `9ae1aa95` con 3064
expuestos):

| Herramienta | En flake publicado | Detalle |
| --- | --- | --- |
| `rust` | sí (`1.100.1-1`) | Incluye `rustc` y `cargo`; sus deps (`clang`, `libllvm`, `lld`, `libc++`, `openssl`, `zlib`, `libandroid-execinfo`) están expuestas. |
| `rust-std-x86-64-linux-android` | sí (`1.100.1-1`) | Necesario: en Termux `rust` y `rust-std-*` son paquetes separados que se solapan en `$PREFIX/lib/rustlib`. |
| `golang` | sí (`3:1.27.5`) | Provee `go`; `go`/`cargo` no son paquetes sueltos en termux-main. |
| `nodejs` | sí (`26.15.0-1`) | Provee `node`; desde Node ≥25.3 (Termux) ya **no** bundlea npm. `nodejs-lts` también expuesto. |
| `npm` | sí (`12.2.3`) | Expuesto en el flake final (`9ae1aa95…`); M15 valida `npm --version`, instalación offline de `ms 2.1.3` y ejecución con node (`50244989868`). |
| `openjdk-17` / `openjdk-21` | sí (`17.0.21.1`, `21.0.13.1`) | Instalan `$out/lib/jvm/java-{17,21}-openjdk`; el wrapper usa `javac`/`jar`/`java` de esa ruta y `LD_LIBRARY_PATH` al store. |
| `cmake`, `ninja` | sí | Ya validados en M15. |
| `meson` | no | No existe como paquete APT; se usa `tp.recipes.meson`. |

Implementación:

- `templates/rust`: `Cargo.toml`/`Cargo.lock` reales con crate `cfg-if` 1.0.5
  (`=1.0.5`, `checksum` en lock) y `vendor/cfg-if/` con
  `.cargo-checksum.json`; `.cargo/config.toml` apunta `crates-io` a
  `vendored-sources`. El flake fusiona `rust` + `rust-std-*` en
  `termuxpkgs-rust-sysroot` (symlinks al store de `lib/rustlib`) y un wrapper
  `rustc --sysroot <store>`; `cargo build --release --offline --locked` sin
  red. Enlaza con `--target=<triple>` y rpath al `libc++` del store.
- `templates/go`: `go.mod`/`go.sum` reales con
  `github.com/google/uuid v1.6.0` y `vendor/` (+`vendor/modules.txt`);
  `TMPDIR`/`GOTMPDIR` en subdirectorio del build, `GOTOOLCHAIN=local`,
  `GOPROXY=off`, `CGO_ENABLED=1` (Android exige enlazado externo cgo: con
  `CGO_ENABLED=0` falla `requires external (cgo) linking`), `CC` del
  termuxpkgs (clang+sysroot+lld) y `CGO_CFLAGS`/`CGO_CXXFLAGS` con
  interpolación Nix escapada (`482c483`), `go build -trimpath -mod=vendor`
  sin red; binario `tp-go` con marcador `termuxpkgs-go-ok`. En AVD
  `50229981149` Go pasa construcción/ejecución real con cgo y wrapper;
  diagnóstico host previo (`GOOS=android GOARCH=amd64 CGO_ENABLED=1
  CC=clang -tags netgo`) confirmó la firma Bionic de `getnameinfo`.
- `templates/node`: `package.json` y `package-lock.json` (lockfileVersion 3)
  con dependencia npm real `ms` 2.1.3; el tarball de registry se vendoriza en
  base64 (`vendor/ms-2.1.3.tgz.b64`, misma integridad `sha512` que el
  lockfile) y `verify.js` lo comprueba offline; el build reconstruye el
  tarball con `base64 -d`, lo extrae y ejecuta Node sin red ni npm. Wrapper
  `tp-node` con `LD_LIBRARY_PATH` al store de `nodejs` y sus deps
  directas/transitivas (`libc++`, `openssl`, `openssl3`, `ca-certificates`,
  `c-ares`, `libicu`, `libsqlite`, `zlib`, `libffi`, `resolv-conf`) y
  soporte de symlink. En AVD `50229981149` Node pasa construcción y
  ejecución real (base64/wrapper); con el flake final `9ae1aa95…` y m19
  `50244989868` se valida además `npm` real del flake publicado (`--version
  12.2.3`, instalación offline `ms 2.1.3`, ejecución con node); sin red en
  el build de la plantilla (dependencia vendorizada con `base64 -d`).
- `templates/java`: `src/Main.java` compila con `javac` y empaqueta con
  `jar --create --main-class Main`; wrapper `tp-java` ejecuta
  `$jdk/lib/jvm/java-<ver>-openjdk/bin/java -jar` con `JAVA_HOME` y
  `LD_LIBRARY_PATH` a las librerías del JDK y deps del catálogo. El paquete
  por defecto usa `openjdk-21` si está expuesto (si no `openjdk-17`), y el
  flake expone además `packages.<system>.openjdk17` y `.openjdk21` cuando
  existen; M15 `50229981149` validó **Java/OpenJDK 21 y 17** con ejecución
  real y verificación ELF/RUNPATH/wrapper.
- `examples/hello-rust`, `examples/hello-go`, `examples/hello-node`,
  `examples/hello-java`: copias sincronizadas de las plantillas (tests
  comparan bytes); también se copian con `termuxpkgs/` y se exponen en
  `lib.termuxpkgs.examples`.

`ci/android-m15.sh` añade bloques focalizados (después de Python, antes del
chequeo final de `.deb`) que solo construyen cada plantilla si el paquete
requerido está en `catalog.json` (si falta: `SKIP` honesto; si está y falla:
`FAIL`), reutilizando el mismo `build_template`/`prep_template` (snapshot
publicado por `tarball+https` + `flake lock`). La lista de ficheros exigidos
del snapshot publicado incluye ahora las plantillas y ejemplos nuevos.
Rust exige `rust` **y** el `rust-std-*` de la arquitectura; Node exige
`nodejs`; Java exige `openjdk-17` u `openjdk-21`. No se añaden descargas ni
builds del catálogo. `build_template` guarda stdout de `nix build` en
`$HOME/android-m15-build-<tpl>[-<attr>].out`, captura `rc`, y ante fallo
imprime `wc -c` y `cat` de stderr y stdout aunque estén vacíos (y avisa si
`rc>=128`, p.ej. 139=SIGSEGV).

## Pruebas P1 (estado y criterios)

Objetivo P1: derivaciones nativas reales sobre el catálogo, sin glibc ni
sandbox, verificadas con Nix 2.36 real.

| P1 | Criterio de aceptación | Estado vigente (2026-12-18; histórico por runs) |
| --- | --- | --- |
| Derivaciones nativas reales | `mkDerivation` produce `.drv` con `derivation` nativo, builder bash del store, `system = <arch>-android`, con `inputDrvs` reales del catálogo | **Validado en AVD** (`49965058332` y `50154403273` históricos; flujo publicado `50198793747`/`50202722848`/`50209211898`, `mode=m15`, `FAILS=0`); CI `eval-smoke` (`50139759319`/`50154723369`/`50202187634`/`50203978189`) comprueba contexto `appendContext`, `inputDrvs` de hello y `meta` sin contexto |
| `mkDerivation` | `pname/version/src/patches/inputs/flags/outputs/meta/passthru/dont*` y `overrideAttrs` evaluables | **Validado** en AVD run `49965058332` y CI run `49947196039` |
| `mkShell` | `mkShell` evalúa como derivación con `shellHook`; `nix develop` funcional | **Validado** en AVD run `49965058332` y en `mode=m15` `50198793747`/`50202722848` (`nix develop` y `print-dev-env --json` con 68 variables): coreutils en PATH y `shellHook` |
| Toolchain | `clang`/`binutils`/`pkg-config`/`patchelf` del catálogo construyen un binario Bionic y ELF ejecuta sin `LD_LIBRARY_PATH` ni RUNPATH mutable | **Validado en AVD x86_64**: `50154403273` (mecanismo declarativo previo) y flujo exclusivamente publicado `50198793747` (`f5ac066`, m18, `FAILS=0`): store inicial sin raíces del toolchain, materialización automática desde cache firmada sin `.deb` nuevos, C real con biblioteca dinámica (`tp-c`), C++ con libc++ (`tp-cxx`), Autoconf/Automake (`autoreconf -fi`+`./configure`+`make install`), CMake real, Meson/Ninja con `recipes.meson` 1.12.1 pin sha256 y Python (`50202722848`/`50209211898`); RUNPATH solo `$ORIGIN`/store. Plantillas Rust/Go/Node/Java/OpenJDK 21 y 17 validadas en `mode=m15` `50229981149` y **`50244989868`** (`FAILS=0`, snapshot `9ae1aa95…`, con `npm` publicado validado). Mecanismo previo con prefetch manual en `50007064564` (histórico). M15 en aarch64/teléfono y 16 KiB pendientes (base M13/m18 del teléfono validada; hardware desconectado al cierre) |
| Entornos de desarrollo | `devShells` con cierre de inputs y `shellHook` | **Validado** en AVD (`49965058332`, `50007064564` históricos; `50198793747`/`50202722848` flujo publicado): `nix develop` de `mkShell` con bash/coreutils en PATH y `shellHook`; `print-dev-env --json` (68 variables); C/make/Makefile reales validados |
| Build focalizado | construir un paquete propio concreto sin recompilar el catálogo y reutilizando la cache firmada | **Validado en AVD x86_64** (`50007064564` y flujo publicado `50198793747`/`50202722848`/`50209211898`): build C/C++/Autotools/CMake/Meson/Python desde fuentes con el toolchain del catálogo sin recompilar el catálogo; derivación trivial y `mkShell` también; aarch64/teléfono y paquetes del catálogo siguen S1 |
| Reutilización de cachés | las fachadas siguen sustituyéndose por el mismo `outPath` firmado (`require-sigs`) | **Preservado**: fachadas y `gen-flake.py` mantienen el mismo outPath firmado; añaden `packages.tsv`, `termuxpkgs/`, `templates/`, `apps`, `devShells` y `lib.termuxpkgs` sin `.deb` en evaluación; reutilización de store verificada en `50198793747` (mismo outPath, sin descargas) |

## Limitaciones honestas

- **UX nativa (2026-12-18, rama `fix/m20-native-nix-ux`)**: registro local
  con `termux` y `templates`, ruta estable compatible
  `$PREFIX/nix/etc/termux-flake` como directorio real sincronizado con el
  snapshot (`current` sigue siendo el enlace atómico), plantillas sin
  rutas absolutas (`flake:termux` + `inputs.nixpkgs.follows = "termux"`),
  alias `bashInteractive`, `http2=false`/`http-connections=2` distribuidos,
  `update-alternatives` completo (maestro/esclavos, prioridades, manual/auto,
  lock, rollback) instalado en `$PREFIX/bin`, `termux-nix doctor/reconcile` y
  auditoría incremental `scripts/audit-symlinks.py`. `nix profile` usa
  `mainProgramPath` real para apps y, para paquetes cuyo ejecutable principal
  sale de `bin/` (caso `vim`: `libexec/vim/vim`), construye una derivación
  derivada autocontenida (`-termux-repair`) que copia el artefacto S1 sin
  tocar el store original y añade `bin/<main>` (`bin/vim`): al no usar
  symlinks absolutos al paquete base, el cierre del perfil S1 no lo duplica ni
  choca con él en `buildEnv`; los enlaces relativos (`bin/rview -> vim`,
  `rvim`, `libexec/vim/ex...`) quedan válidos y los colgantes ajenos
  (licencia) se omiten, de modo que `nix profile add`/`nix shell`/`nix run
  termux#vim` no muestran `skipping dangling symlink` y exponen `bin/vim`,
  `bin/rview` y `rvim` (antes el envoltorio enlazaba al paquete base: el
  cierre lo añadía al perfil, chocaba en `buildEnv` y los avisos seguían
  apareciendo). La auditoría incremental `scripts/audit-symlinks.py` sigue
  inventariando los enlaces del NAR S1 sin modificar el store ni NAR
  históricos; la derivación derivada conserva `orig` y el `.drv` del paquete
  base en su entrada para trazabilidad.
- **Validación actual**: `eval-smoke` CI (`50139759319`, `50154723369`)
  verifica `appendContext`/`inputDrvs`, `meta` sin contexto y build de hello
  sin `.deb`; el AVD `mode=m15` `50198793747` (commit `f5ac066`, bootstrap
  `m18`) valida el flujo exclusivamente publicado: C, C++/libc++, Autoconf/
  Automake, CMake, Meson/Ninja, `nix develop`, `print-dev-env --json`,
  `nix run #hello`, `flake check` con build real de checks canario y
  reutilización de store; plantilla Python validada en `50202722848` y
  `50209211898` (también por symlink). Plantillas Rust/Go/Node/Java/OpenJDK
  21+17 **validadas en AVD `mode=m15` `50229981149`** (snapshot `01aca19b…`,
  `termuxpkgsSha256=06b47de1…`, `FAILS=0`, sin `.deb` nuevos; `npm` SKIP
  honesto). Quedan pendientes: aarch64 en AVD, M15/16 KiB en teléfono (la
  matriz base M13/m18 del teléfono se validó el 2026-12-18 con `FAILS=0`) y
  build de checks del catálogo completo (hoy solo canarios en AVD y
  `--no-build` en CI).
- **Relocalización del toolchain (validada en AVD x86_64 `50154403273`/`50198793747`)**:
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
  `DT_RPATH`/`DT_RUNPATH` ajenos a `$ORIGIN` o al store Nix (parser ELF64
  dinámico); layouts validados en x86_64: `ndk-sysroot` (`include/`+`lib/`),
  `libcompiler-rt` (`lib/clang/*/lib/linux/libclang_rt.builtins-*.a`),
  `clang` (`lib/clang/*/include/stddef.h` y `bin/clang`), `lld/bin/ld.lld`.
  aarch64/teléfono real para M15 y 16 KiB, y otros layouts quedan pendientes
  (la base M13/m18 del teléfono ya se validó).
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
- **Fases mínimas**: `setup.sh` no ejecuta `autoreconf` en
  `configurePhase` por defecto; la plantilla `autotools` lo hace en
  `preConfigure` y el runner valida `autoreconf -fi` + `./configure` +
  `make install` reales con los paquetes `autoconf`/`automake`/`m4`/`perl`
  del catálogo reubicados a un prefijo del store (sus scripts traen el
  prefijo Termux incrustado y perl su `@INC`; se reescriben y se exporta
  `PERL5LIB`). `cmake` y `meson` dependen de que los paquetes estén en el
  catálogo/receta: si `cmake` falta se reporta `SKIP` honesto; si está y
  falla, `FAIL`. Meson no está en termux-main APT; se valida con
  `recipes.meson` fijado por sha256 desde PyPI y python del catálogo; para
  publicarlo como paquete del catálogo falta el frente de CI de overlay/cache
  (recipe `packages/meson` + build firmado + entrada en `packages.json`).
  C++ usa libc++ del catálogo, RUNPATH al store para `libc++_shared.so` y
  enlaza estático si existe `libc++.a`; C++/Autotools/CMake/Meson validados
  en AVD `50198793747`.
- **`writeText`** es `builtins.toFile` (no derivación), por lo que no admite
  referencias con contexto de la misma forma que nixpkgs.
- **Evaluación de `fetchurl`**: `builtins.fetchurl`/`fetchTarball` son
  perezosos y no descargan salvo que se fuerce el resultado; `recipes.meson`
  lleva URL y sha256 fijados (sin descarga abierta); los hashes SRI/hex se
  pasan tal cual a `sha256` del primop (si Nix 2.36 rechaza alguna forma,
  usar hex/base32; validar en CI).
- **Integración en `gen-flake.py`**: aplicada (copia `termuxpkgs/` completo,
  `recipes/`, `templates/`, `examples/`, escribe `termuxpkgs.sha256`, expone
  `apps`, `devShells.default` condicional, `templates.*`,
  `lib.termuxpkgsBundle` y `lib.termuxpkgs`; `packages.tsv` para `pkg`).
  `mode=m15` ya no usa copia del checkout y exige snapshot publicado nuevo
  antes del AVD.

## Actualización M22.4 (candidato `v0.4.0-m22-rc2`, 2026-12-23)

El gate declarativo `m22-declarative.yml` valida desde el flake publicado:
`lib.termuxpkgsBySystem` por arquitectura, plantillas `cxx`/`python`
construidas y ejecutadas en AVD x86_64 y MicroVM aarch64 4 KiB, y el proyecto
externo `examples/m22/external-cjson` (cJSON 1.7.18 fijado por sha256,
`libcjson.so` + demo enlazado, ejecución en `env -i` con
`cjson-project=termux-nix n=42 ok=true version=1.7.18`), además de los
proyectos declarativos A/B con dos versiones S2 de zlib y perfiles
`termux-nix env`. Resultados y límites en `docs/M22-REPORT.md` y
`docs/evidence/m22/`; la matriz aarch64 queda cubierta en MicroVM con
SELinux enforcing (no en teléfono físico B6, desconectado).

### Corrección de `NixOS/nix#2176` en `mkToolchainDerivation` (posterior a rc2)

Los builders de `mkToolchainDerivation` (`termuxpkgs-sysroot`,
`termuxpkgs-resource-dir`, `termuxpkgs-cc-wrapper`) usan `bash -c` y podían
terminar en una orden coreutils (`ln`/`mkdir`). Bash reemplaza su proceso por
ese último comando y GNU coreutils cierra stdout/stderr en su `atexit`
(`close_stdout`) antes de salir; Nix 2.36 interpreta el EOF del log como fin
del build y manda `SIGKILL` al grupo antes de que el proceso termine
(`NixOS/nix#2176`). Bajo carga (AVD/TCG) esto produce
`builder failed due to signal 9 (Killed)`. El diff de `4541fc1` añade un
`exit $?` final (builtin de bash) al script de `mkToolchainDerivation`, de
modo que bash sigue siendo el proceso que sale y el estado se conserva.
**Alcance rc2:** ese diff se conservó en
`docs/patches/nix2176-mktoolchain-exit.patch`; el árbol quedó restaurado al
snapshot rc2 en `c743323` porque el gate declarativo verifica que el hash de
`nix/termuxpkgs` coincide con el snapshot publicado (`ecf36329…`), y el
cambio daba `523ae931…` (run `51324890890`, 1 FAIL solo por hash). El
snapshot `95c626f` y el bootstrap `v0.4.0-m22-rc2` son inmutables y
conservan la versión anterior.

**Aplicado en `v0.4.0-m22-rc3`:** el parche se integró en
`nix/termuxpkgs/default.nix` (hash `523ae9313db79e27bcb700039fcb853442134a2c59a34b84f6103b203e8b502e`)
y se publicó en snapshot nuevos (`catalog-snapshots-2`, sin tocar rc2/M21).
Los gates rc3 corren sin wrapper de reintentos; `ALLOW_NIX2176_RETRY=1` es
solo una protección diagnóstica explícita y registrada. La configuración
de red del bootstrap rc3 usa defaults `connect-timeout=60`,
`stalled-download-timeout=300`, `filetransfer-retry-attempts=5`,
`narinfo-cache-negative-ttl=0` y `http2=false`/`http-connections=2`,
respetando `NIX_CONFIG`, CLI y claves existentes. Resultados y evidencia en
`docs/M22-REPORT.md` y `docs/evidence/m22/`.
