{
  description = "Proyecto C++ mínimo sobre termux + termuxpkgs (Android/Bionic)";

  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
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
