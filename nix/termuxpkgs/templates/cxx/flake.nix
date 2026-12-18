{
  description = "Proyecto C++ mínimo sobre termux + termuxpkgs (Android/Bionic)";

  # Registro local de Termux Nix (cómodo y sin red). Para un flake.lock
  # portable entre dispositivos, fija el input a un snapshot remoto inmutable:
  #   nix flake lock --override-input termux tarball+https://<url-del-snapshot>
  inputs.termux.url = "flake:termux";
  # `nix develop` busca bashInteractive en su input nixpkgs; en este
  # proyecto lo sigue al catálogo Termux (sin alias global nixpkgs).
  inputs.nixpkgs.follows = "termux";

  outputs = { self, termux, nixpkgs }:
    let
      tp = termux.lib.termuxpkgs;
      system = tp.system;
      catalog = termux.packages.${system};

      hello = tp.mkDerivation {
        pname = "termuxpkgs-cxx-smoke";
        version = "1.0";
        src = ./.;
        dontConfigure = true;
        buildPhase = ''
          "$CXX" -O2 -o tp-cxx hello.cpp
        '';
        installPhase = ''
          mkdir -p "$out/bin"
          install -m 0755 tp-cxx "$out/bin/tp-cxx"
        '';
        meta = {
          description = "Build C++ real (libc++/Bionic) con toolchain del catálogo";
          mainProgram = "tp-cxx";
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
          program = "${hello}/bin/tp-cxx";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-cxx";
        };
      };
    };
}
