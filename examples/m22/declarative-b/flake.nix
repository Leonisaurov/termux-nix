{
  description = "M22.3 proyecto declarativo B (termux multiarch + termuxpkgs + s2-zlib-legacy 1.3.2)";

  inputs = {
    termux.url = "tarball+https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots/termux-multiarch-374117aea1b7557af6810c211a8f4d1c6e05e9726495f82be74482c4a4a75700.tar.gz";
    nixpkgs.follows = "termux";
    legacy-x86.url = "tarball+https://github.com/Leonisaurov/termux-nix/releases/download/m22-fixtures/termux-m22-legacy-zlib-x86_64-68434d316751f8f9ee80e76a53cc7dd186ad34005c735329ac94aaf6f47d51c1.tar.gz";
    legacy-aarch64.url = "tarball+https://github.com/Leonisaurov/termux-nix/releases/download/m22-fixtures/termux-m22-legacy-zlib-aarch64-17d37b662ee9e266c964ca13a338f0bd7df0b5a56c4a46fc6cec4e617a3a276f.tar.gz";
  };

  outputs = { self, termux, nixpkgs, legacy-x86, legacy-aarch64 }:
    let
      systems = [ "x86_64-android" "aarch64-android" ];
      forAll = f: builtins.listToAttrs
        (map (s: { name = s; value = f s; }) systems);
      legacyFor = system:
        if system == "x86_64-android"
        then legacy-x86.packages.${system}.s2-zlib-legacy
        else legacy-aarch64.packages.${system}.s2-zlib-legacy;
    in {
      packages = forAll (system:
        let
          pkgs = termux.packages.${system};
          tp = termux.lib.termuxpkgsBySystem.${system};
          zlib = legacyFor system;
          demo = tp.mkDerivation {
            pname = "m22-declarative-b";
            version = "1.0";
            src = ./.;
            dontConfigure = true;
            buildInputs = [ zlib ];
            buildPhase = ''
              cc -O2 -I${zlib}/include -o zdemo zdemo.c \
                -L${zlib}/lib -lz -Wl,-rpath,${zlib}/lib
            '';
            installPhase = ''
              mkdir -p "$out/bin"
              cp zdemo "$out/bin/zdemo"
            '';
            meta = {
              description = "Demo M22.3 B enlazado contra S2 zlib legacy 1.3.2";
              mainProgram = "zdemo";
              platforms = [ system ];
            };
          };
        in {
          default = demo;
          demo = demo;
          "s2-zlib-legacy" = zlib;
          hello = pkgs.hello;
        });
      apps = forAll (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.demo}/bin/zdemo";
        };
        demo = {
          type = "app";
          program = "${self.packages.${system}.demo}/bin/zdemo";
        };
      });
      devShells = forAll (system:
        let
          pkgs = termux.packages.${system};
          tp = termux.lib.termuxpkgsBySystem.${system};
        in {
          default = tp.mkShell {
            name = "m22-declarative-b-shell";
            packages = [ pkgs.bash pkgs.coreutils (legacyFor system) ];
            shellHook = "export M22_DECL_B=legacy-zlib-1.3.2";
          };
        });
      checks = forAll (system: { default = self.packages.${system}.demo; });
    };
}
