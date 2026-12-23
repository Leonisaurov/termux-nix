{
  description = "M22.4 proyecto externo adaptado: cJSON 1.7.18 fijado con termuxpkgs";

  inputs = {
    termux.url = "tarball+https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots-2/termux-multiarch-2ddc4c83ae471744f3938142096f1d57f27b4dcab54366d95c18465f30919e0f.tar.gz";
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
          src = tp.fetchurl {
            url = "https://github.com/DaveGamble/cJSON/archive/refs/tags/v1.7.18.tar.gz";
            sha256 = "3aa806844a03442c00769b83e99970be70fbef03735ff898f4811dd03b9f5ee5";
            name = "cJSON-1.7.18.tar.gz";
          };
          cjson = tp.mkDerivation {
            pname = "cjson";
            version = "1.7.18";
            src = src;
            dontConfigure = true;
            dontFixup = true;
            buildPhase = ''
              cc -O2 -fPIC -shared -I. -o libcjson.so cJSON.c
            '';
            installPhase = ''
              mkdir -p "$out/include" "$out/lib"
              cp cJSON.h "$out/include/"
              cp libcjson.so "$out/lib/"
            '';
            meta = {
              description = "cJSON 1.7.18 (upstream fijado) construido con termuxpkgs";
              mainProgram = "jsontest";
              platforms = [ system ];
            };
          };
          demo = tp.mkDerivation {
            pname = "m22-external-cjson";
            version = "1.0";
            src = ./.;
            dontConfigure = true;
            buildInputs = [ cjson ];
            buildPhase = ''
              cc -O2 -I${cjson}/include -o jsontest jsontest.c \
                -L${cjson}/lib -lcjson -Wl,-rpath,${cjson}/lib
            '';
            installPhase = ''
              mkdir -p "$out/bin"
              cp jsontest "$out/bin/jsontest"
            '';
            meta = {
              description = "Demo M22.4 que enlaza libcjson del proyecto externo";
              mainProgram = "jsontest";
              platforms = [ system ];
            };
          };
        in {
          default = demo;
          demo = demo;
          cjson = cjson;
        });
      apps = forAll (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.demo}/bin/jsontest";
        };
        demo = {
          type = "app";
          program = "${self.packages.${system}.demo}/bin/jsontest";
        };
      });
      devShells = forAll (system:
        let
          pkgs = termux.packages.${system};
          tp = termux.lib.termuxpkgsBySystem.${system};
        in {
          default = tp.mkShell {
            name = "m22-external-cjson-shell";
            packages = [ pkgs.bash pkgs.coreutils self.packages.${system}.cjson ];
            shellHook = "export M22_EXTERNAL_CJSON=1";
          };
        });
      checks = forAll (system: { default = self.packages.${system}.demo; });
    };
}
