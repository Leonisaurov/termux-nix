# termuxpkgs

Biblioteca Nix mínima para construir paquetes y entornos propios sobre el
catálogo Termux (`termux`, ver `docs/FLAKE-DESIGN.md`) en Android/Bionic.

No importa `<nixpkgs>`, no usa glibc, no asume root ni sandbox de Nix y no
duplica el catálogo: los paquetes existentes siguen siendo las fachadas
publicadas en la binary cache firmada.

## Uso rápido

```nix
# En un flake con el catálogo `termux` como input (o el registro local):
let
  system = "x86_64-android";
  catalog = termux.packages.${system};
  tp = import ./termuxpkgs/default.nix { pkgs = catalog; inherit system; };
in {
  # Derivación real de Nix (builder = bash del store/catálogo).
  hello = tp.mkDerivation {
    pname = "hello-propio";
    version = "1.0";
    src = tp.fetchurl {
      url = "https://example.invalid/hello-1.0.tar.gz";
      sha256 = tp.lib.fakeSha256; # descubrir el hash real en un build
    };
    buildInputs = [ catalog.coreutils ];
    meta = {
      description = "Ejemplo";
      mainProgram = "hello";
    };
  };

  shell = tp.mkShell {
    packages = [ catalog.bash catalog.coreutils catalog.git ];
    shellHook = ''echo "CC=$CC"'';
  };
}
```

## API expuesta

`import ./default.nix { pkgs; system ? "x86_64-android"; overrides ? {}; overlays ? []; }`

- `lib`: subconjunto mínimo de utilidades puras (`callPackage`, `callPackageWith`,
  `makeOverridable`, `mapAttrs`, `filterAttrs`, `optionalAttrs`, `splitVersion`,
  `hasPrefix`, `getExe`, `getExe'`, `fakeSha256`, `fakeHash`, `concatStringsSep`,
  `optionalString`, `escapeShellArg`, `writeText`, `writeShellScript`,
  `writeShellScriptBin`, `runCommand`, `writeText`, `overrideAttrs`, ...).
- `stdenv`: herramientas del catálogo, `shell` (bash del store), `setup`
  (`setup.sh` con las fases) y `mkDerivation`/`mkShell`. `isAndroid = true`,
  `isLinux = false`.
- `toolchain`: derivaciones reales del toolchain en el store (`sysroot`,
  `resourceDir`, `wrapper` de clang/clang++ con `--sysroot`,
  `-resource-dir`, `-fuse-ld=lld` y `-fno-termux-rpath`), sin preparar
  directorios en `$HOME` ni consultar el store al evaluar. `mkDerivation`
  exporta `CC`/`CXX` a los wrappers y `LD_LIBRARY_PATH` con el cierre de
  runtime como `inputDrvs` reales (las fachadas del catálogo llevan contexto
  de string Nix en `outPath`).
- `mkDerivation`: derivación Nix real (`derivation` nativo) con `pname`,
  `version`, `name`, `src`, `srcs`, `patches`, `buildInputs`,
  `nativeBuildInputs`, `propagatedBuildInputs`, `configureFlags`, `makeFlags`,
  `installFlags`, fases personalizadas (`buildPhase`, `installPhase`, ...),
  hooks (`postInstall`, `postPatch`, ...), `outputs` múltiples, `meta`,
  `passthru`, `env` extra, `dont*` y `overrideAttrs`.
- `mkShell`: derivación de entorno de desarrollo con cierre de inputs y
  `shellHook` (pensada para `nix develop`), sin llamar a `stdenv.mkDerivation`.
- `fetchurl` / `fetchzip` / `fetchTarball`: envoltorios perezosos sobre
  `builtins.fetchurl` / `builtins.fetchTarball`; exigen `sha256` o `hash` y
  fallan con un error claro si faltan (no se evalúa/descarga nada si no se
  fuerza).
- `callPackage`, `callPackageWith`, `callPackages`, `overlays`
  (`composeExtension`, `composeManyExtensions`, `applyOverlays`),
  `packagesFromDirectory` / `mkPackages`, `templates`
  (`default`, `cxx`, `autotools`, `cmake`, `meson`, `python`, `rust`, `go`,
  `node`, `java`, `hello-flake`),
  `buildPythonApplication` (wrapper Python puro con python del catálogo),
  `recipes` (`recipes.meson` desde sdist PyPI fijado por URL+sha256),
  `termuxpkgs` (helpers propios: `nix`, `termuxNix`, `fromCatalog`,
  `mkPackage`, `overlayFor`).
- `overrides`: añade o sustituye paquetes del catálogo antes de construir el
  `stdenv`; `overlays`: lista de overlays `final: prev: { ... }` aplicada
  sobre el catálogo.

## Fases de construcción (`setup.sh`)

`bash --noprofile --norc -e -o pipefail setup.sh` con `PATH` acotado a:

`bash coreutils findutils gawk grep sed tar gzip bzip2 xz-utils patch make
binutils clang pkg-config patchelf git` (del catálogo o `overrides`).

Fases: `unpackPhase`, `patchPhase`, `configurePhase` (`./configure` con bash
del store, CMake con `cmake -S . -B build` y Meson con `meson setup build`),
`buildPhase` (`make` con `SHELL` = bash del store, `cmake --build`,
`ninja -C build`), `installPhase` (`make install`, `cmake --install`,
`ninja -C build install` o `$out`), `fixupPhase` (reescritura de shebangs
`/bin/sh`/`/bin/bash` y `#!/usr/bin/env <interp>` resuelto con el PATH del
store, `strip` de ELF, rpath/interpreter con `patchelf` si se pide).
Funciones `runHook`, `patchShebangs`, `genericBuild`; hooks de entorno y
personalización de fases por argumentos de `mkDerivation`. `cmake`/`meson`/
`ninja` deben estar en `nativeBuildInputs` si el proyecto los usa.

## Limitaciones conocidas

- **Sin sandbox de Nix**: en Android se ejecuta con `sandbox = false`
  (ver `docs/adr/0005-sandbox.md`). El aislamiento entre builds no existe;
  el `PATH` acotado y las herramientas declaradas son la garantía mínima.
- **Dependencias del catálogo con `inputDrvs`**: las fachadas del flake
  `termux` llevan contexto Nix en `outPath` (apuntando al `.drv` de la propia
  fachada con `outputs = [ "out" ]`), así que `mkDerivation` declara sus
  dependencias del catálogo en `inputDrvs` y Nix las materializa/sustituye
  desde la cache firmada. El contexto no aparece en `name`/`meta`.
- **Sin glibc**: el toolchain son los paquetes Bionic/Termux del catálogo
  (`clang`, `binutils`, `libc++`, ...); no se usa compilador ni sysroot de
  GNU/Linux. El sysroot fusionado (`ndk-sysroot`) y el `resource-dir`
  (`clang` + `libcompiler-rt`) son derivaciones declarativas en el store.
- **Plantillas de lenguajes**: `rust` (Cargo offline con crate `cfg-if` 1.0.5
  vendorizada y sysroot fusionado `rust` + `rust-std-*`), `go` (módulo con
  `github.com/google/uuid` v1.6.0 vendorizado), `node` (Node.js con dependencia
  npm `ms` 2.1.3 vendorizada y `package-lock.json` fijado) y `java`
  (OpenJDK 17/21 con `javac`/`jar`/`java` y wrapper con `LD_LIBRARY_PATH` al
  store). Los ejemplos `examples/hello-{rust,go,node,java}` son copia
  sincronizada de esas plantillas.
- **CMake/Meson/Ninja**: `setup.sh` soporta detectar y construir con esos
  sistemas si sus paquetes están en el catálogo y en `nativeBuildInputs`; la
  validación real en CI depende de que `cmake`/`meson` estén publicados en la
  cache firmada (si faltan se reporta SKIP/FAIL honesto, no PASS).
- `fetchurl`/`fetchzip` no descargan en evaluación si no se fuerza el
  resultado; con hash incorrecto el error de Nix es el habitual.
- `writeText` usa `builtins.toFile` (texto puro materializado al evaluar),
  no una derivación como en nixpkgs; `writeShellScriptBin`/`runCommand` sí
  generan derivaciones reales.
- La validación en AVD de la nueva resolución declarativa (sin prefetch ni
  sysroot en `$HOME`) y de C++/CMake/Meson queda pendiente de ejecutar en CI
  por el mantenedor; no se declara validada en dispositivo ni en aarch64.
