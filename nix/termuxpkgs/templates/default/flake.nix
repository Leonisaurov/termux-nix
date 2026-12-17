{
  description = "Proyecto mínimo sobre termux + termuxpkgs (Android/Bionic)";

  # Flake del catálogo que instala el bootstrap en el dispositivo. En CI o
  # contra un snapshot publicado se fija con:
  #   nix flake lock --override-input termux tarball+https://.../termux-flake.tar.gz
  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
    let
      # Sistemas Android/Bionic del flake publicado: x86_64-android o
      # aarch64-android; termuxpkgs viene ya enlazado al sistema del catálogo.
      tp = termux.lib.termuxpkgs;
      system = tp.system;
      catalog = termux.packages.${system};

      hello = tp.mkDerivation {
        pname = "termuxpkgs-c-smoke";
        version = "1.0";
        src = ./.;
        dontConfigure = true;
        installPhase = ''
          make PREFIX="$out" install
        '';
        meta = {
          description = "Build C real con biblioteca dinámica y toolchain del catálogo";
          homepage = "https://example.invalid/termuxpkgs-hello";
          license = "MIT";
          platforms = [ system ];
          mainProgram = "tp-c";
        };
      };

      devShell = tp.mkShell {
        name = "termuxpkgs-hello-shell";
        packages = [ catalog.bash catalog.coreutils catalog.make catalog.clang ];
        shellHook = ''
          echo termux-mkShell-ok
        '';
      };
    in {
      packages.${system} = {
        default = hello;
        hello = hello;
      };

      apps.${system} = {
        default = {
          type = "app";
          program = "${hello}/bin/tp-c";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-c";
        };
      };

      devShells.${system}.default = devShell;
    };
}
