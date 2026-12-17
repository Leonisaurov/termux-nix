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
  `packagesFromDirectory` / `mkPackages`, `templates` (plantilla
  `hello-flake`), `termuxpkgs` (helpers propios: `nix`, `termuxNix`,
  `fromCatalog`, `mkPackage`, `overlayFor`).
- `overrides`: añade o sustituye paquetes del catálogo antes de construir el
  `stdenv`; `overlays`: lista de overlays `final: prev: { ... }` aplicada
  sobre el catálogo.

## Fases de construcción (`setup.sh`)

`bash --noprofile --norc -e -o pipefail setup.sh` con `PATH` acotado a:

`bash coreutils findutils gawk grep sed tar gzip bzip2 xz-utils patch make
binutils clang pkg-config patchelf git` (del catálogo o `overrides`).

Fases: `unpackPhase`, `patchPhase`, `configurePhase` (`./configure` con bash
del store), `buildPhase` (`make` con `SHELL` = bash del store), `installPhase`
(`make install` o `$out`), `fixupPhase` (poda de shebangs rotos `/bin/sh`,
`strip` de ELF, rpath/interpreter con `patchelf` si se pide). Funciones
`runHook`, `patchShebangs`, `genericBuild`; hooks de entorno y personalización
de fases por argumentos de `mkDerivation`.

## Limitaciones conocidas

- **Sin sandbox de Nix**: en Android se ejecuta con `sandbox = false`
  (ver `docs/adr/0005-sandbox.md`). El aislamiento entre builds no existe;
  el `PATH` acotado y las herramientas declaradas son la garantía mínima.
- **Dependencias del catálogo sin `inputDrvs`**: las fachadas de `termux` no
  tienen contexto de string Nix; sus `outPath` se pasan como rutas de store
  en el entorno. El `.drv` nuevo no declara sus `.drv` como `inputDrvs`. Con
  `sandbox = false` el builder ve el store si esas salidas ya están
  materializadas/sustituidas; no se reconstruyen solas.
- **Sin glibc**: el toolchain son los paquetes Bionic/Termux del catálogo
  (`clang`, `binutils`, `libc++`, ...); no se usa compilador ni sysroot de
  GNU/Linux.
- `configurePhase` mínimo no ejecuta `cmake`/`meson`/`ninja`: se define una
  fase personalizada o un paquete/overlay.
- `fetchurl`/`fetchzip` no descargan en evaluación si no se fuerza el
  resultado; con hash incorrecto el error de Nix es el habitual.
- `writeText` usa `builtins.toFile` (texto puro materializado al evaluar),
  no una derivación como en nixpkgs; `writeShellScriptBin`/`runCommand` sí
  generan derivaciones reales.
- Construir en dispositivo/AVD y validar `nix develop`, toolchain y `fixup`
  está **pendiente** (M15): esta biblioteca aún no se valida como "construida"
  hasta que `ci/flake-eval.sh` y el AVD lo ejecuten.
