{
  description = "Ejemplo de flake de proyecto sobre termux + termuxpkgs (Android/Bionic)";

  # Consume el flake del catálogo `termux` (registro local del bootstrap en
  # dispositivo) y la biblioteca termuxpkgs (input no-flake).
  #
  # En CI o en otra ruta:
  #   nix build --override-input termux path:/ruta/termux-flake .#hello
  #   nix develop --override-input termux path:/ruta/termux-flake
  inputs = {
    termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";
    termuxpkgs = {
      url = "path:../..";
      flake = false;
    };
  };

  outputs = { self, termux, termuxpkgs }:
    let
      # El flake del catálogo se publica por arquitectura; se generan las
      # salidas para el sistema que exponga `termux` (x86_64-android o
      # aarch64-android). En CI se fijan los inputs con --override-input.
      supportedSystems = [ "x86_64-android" "aarch64-android" ];
      mkOutputs = system:
        let
          catalog = termux.packages.${system} or null;
        in
        if catalog == null then { } else
        let
          tp = import "${termuxpkgs}/default.nix" {
            pkgs = catalog;
            inherit system;
          };

          hello = tp.mkDerivation {
            pname = "termuxpkgs-hello";
            version = "1.0.0";
            src = tp.writeText "hello.c" ''
              #include <stdio.h>
              int main(void) {
                puts("hello desde termuxpkgs");
                return 0;
              }
            '';
            dontUnpack = true;
            buildPhase = ''
              "$CC" -O2 -o hello "$src"
            '';
            installPhase = ''
              mkdir -p "$out/bin"
              install -m 0755 hello "$out/bin/hello"
            '';
            meta = {
              description = "Canario propio construido con termuxpkgs";
              homepage = "https://example.invalid/termuxpkgs-hello";
              license = "MIT";
              platforms = [ system ];
              mainProgram = "hello";
            };
          };

          devShell = tp.mkShell {
            name = "termuxpkgs-hello-shell";
            packages = [ catalog.bash catalog.coreutils catalog.hello ];
            shellHook = ''
              echo "termuxpkgs devShell: CC=$CC PKG_CONFIG=$PKG_CONFIG"
            '';
          };
        in {
          packages.${system} = {
            inherit hello;
            # Fachada publicada del catálogo termux, sin duplicar el store path.
            "catalog-hello" = catalog.hello;
          };

          apps.${system} = {
            hello = {
              type = "app";
              program = "${hello}/bin/hello";
            };
            "termux-hello" = {
              type = "app";
              program = tp.lib.getExe catalog.hello;
            };
          };

          devShells.${system}.default = devShell;
        };
    in
      builtins.foldl' (acc: s: acc // mkOutputs s) { } supportedSystems;
}
