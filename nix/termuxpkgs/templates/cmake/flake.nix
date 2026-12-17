{
  description = "Proyecto CMake real sobre termux + termuxpkgs (Android/Bionic)";

  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
    let
      tp = termux.lib.termuxpkgs;
      system = tp.system;
      catalog = termux.packages.${system};

      # Si cmake/ninja aún no están expuestos en el catálogo publicado, la
      # lista queda vacía y el configurePhase de termuxpkgs falla con un
      # mensaje claro; el runner M15 omite el build con SKIP honesto.
      cmakeInputs =
        (if builtins.hasAttr "cmake" catalog then [ catalog.cmake ] else [ ])
        ++ (if builtins.hasAttr "ninja" catalog then [ catalog.ninja ] else [ ]);

      hello = tp.mkDerivation {
        pname = "termuxpkgs-cmake-smoke";
        version = "1.0";
        src = ./.;
        nativeBuildInputs = cmakeInputs;
        meta = {
          description = "Build CMake (configurePhase de termuxpkgs)";
          mainProgram = "tp-cmake";
        };
      };
    in {
      packages.${system} = {
        default = hello;
        hello = hello;
      };
      apps.${system} = {
        default = {
          type = "app";
          program = "${hello}/bin/tp-cmake";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-cmake";
        };
      };
    };
}
