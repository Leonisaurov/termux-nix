{
  description = "Proyecto Go con módulo vendorizado sobre termux + termuxpkgs (Android/Bionic)";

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
          # Go ignora go.mod si el cwd es la raíz de TMPDIR del builder Nix
          # (medido en AVD mode=m15: "ignoring go.mod in system temp root").
          # Fijar TMPDIR/GOTMPDIR a un subdirectorio evita esa heurística.
          export TMPDIR="$PWD/.termuxpkgs-tmp"
          export GOTMPDIR="$TMPDIR/go-tmp"
          export GOCACHE="$TMPDIR/go-cache"
          export GOPATH="$TMPDIR/go-path"
          export GOTOOLCHAIN=local
          # En Android Go exige enlazado externo (cgo): con CGO_ENABLED=0
          # falla con "android/amd64 requires external (cgo) linking".
          # El CC/cc wrapper del termuxpkgs (clang + sysroot + lld) enlaza.
          export CGO_ENABLED=1
          # El wrapper CC añade -fuse-ld=lld globalmente; en compilacion (-c)
          # clang lo marca como argumento no usado y Go lo eleva a error.
          export CGO_CFLAGS="''${CGO_CFLAGS:-} -Wno-error=unused-command-line-argument"
          export CGO_CXXFLAGS="''${CGO_CXXFLAGS:-} -Wno-error=unused-command-line-argument"
          export GOPROXY=off
          export GOSUMDB=off
          mkdir -p "$GOTMPDIR" "$GOCACHE" "$GOPATH"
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
