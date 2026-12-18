{
  description = "Proyecto Go con módulo vendorizado sobre termux + termuxpkgs (Android/Bionic)";

  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
    let
      tp = termux.lib.termuxpkgs;
      system = tp.system;
      catalog = termux.packages.${system};

      # Dependencias de runtime de golang/clang presentes en el catálogo.
      goInputs = map (n: builtins.getAttr n catalog)
        (builtins.filter (n: builtins.hasAttr n catalog) [
          "golang" "clang" "libc++" "libandroid-support" "resolv-conf"
        ]);

      hello = tp.mkDerivation {
        pname = "termuxpkgs-go-smoke";
        version = "1.0";
        src = ./.;
        nativeBuildInputs = goInputs;
        dontConfigure = true;
        dontBuild = false;
        buildPhase = ''
          export GOCACHE="$TMPDIR/go-cache"
          export GOPATH="$TMPDIR/go-path"
          export GOTOOLCHAIN=local
          export CGO_ENABLED=0
          export GOPROXY=off
          export GOSUMDB=off
          mkdir -p "$GOCACHE" "$GOPATH"
          go build -trimpath -mod=vendor -o tp-go .
        '';
        installPhase = ''
          mkdir -p "$out/bin"
          install -m 0755 tp-go "$out/bin/tp-go"
        '';
        meta = {
          description = "Go real con módulo github.com/google/uuid v1.6.0 vendorizado (sin red)";
          mainProgram = "tp-go";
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
          program = "${hello}/bin/tp-go";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-go";
        };
      };
    };
}
