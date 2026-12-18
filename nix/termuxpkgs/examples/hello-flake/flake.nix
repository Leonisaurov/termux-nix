{
  description = "Proyecto mínimo sobre termux + termuxpkgs (Android/Bionic)";

  # Flake del catálogo que instala el bootstrap en el dispositivo. En CI o
  # contra un snapshot publicado se fija con:
  #   nix flake lock --override-input termux tarball+https://.../termux-flake.tar.gz
  # Registro local de Termux Nix (cómodo y sin red). Para un flake.lock
  # portable entre dispositivos, fija el input a un snapshot remoto inmutable:
  #   nix flake lock --override-input termux tarball+https://<url-del-snapshot>
  inputs.termux.url = "flake:termux";
  # `nix develop` busca bashInteractive en su input nixpkgs; en este
  # proyecto lo sigue al catálogo Termux (sin alias global nixpkgs).
  inputs.nixpkgs.follows = "termux";

  outputs = { self, termux, nixpkgs }:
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
