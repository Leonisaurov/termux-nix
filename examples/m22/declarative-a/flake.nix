{
  description = "M22.3 proyecto declarativo A (termux multiarch + termuxpkgs + s2-zlib 1.4)";

  inputs = {
    termux.url = "tarball+https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots/termux-multiarch-e4531ccf032c23b910cbc0e932ccc59e99d2a65968fcc66a13405745d5575698.tar.gz";
    nixpkgs.follows = "termux";
  };

  outputs = { self, termux, nixpkgs }:
    let
      systems = [ "x86_64-android" "aarch64-android" ];
      forAll = f: builtins.listToAttrs
        (map (s: { name = s; value = f s; }) systems);
    in {
      packages = forAll (system:
        let
          pkgs = termux.packages.${system};
          tp = termux.lib.termuxpkgsBySystem.${system};
          zlib = pkgs.s2-zlib;
          demo = tp.mkDerivation {
            pname = "m22-declarative-a";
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
              description = "Demo M22.3 A enlazado contra S2 zlib 1.4";
              mainProgram = "zdemo";
              platforms = [ system ];
            };
          };
        in {
          default = demo;
          demo = demo;
          "s2-zlib" = zlib;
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
            name = "m22-declarative-a-shell";
            packages = [ pkgs.bash pkgs.coreutils pkgs.s2-zlib ];
            shellHook = "export M22_DECL_A=1";
          };
        });
      checks = forAll (system: { default = self.packages.${system}.demo; });
    };
}
