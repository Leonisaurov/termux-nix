{
  description = "Proyecto Meson/Ninja real sobre termux + termuxpkgs (Android/Bionic)";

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

      # Meson no está en termux-main APT; la receta de termuxpkgs lo construye
      # desde el sdist fijado de PyPI (URL + sha256 versionados) y usa el
      # python del catálogo. Si falta python/ninja el runner M15 lo marca SKIP.
      meson = tp.recipes.meson;

      hello = tp.mkDerivation {
        pname = "termuxpkgs-meson-smoke";
        version = "1.0";
        src = ./.;
        nativeBuildInputs = [ meson catalog.ninja catalog.python ];
        meta = {
          description = "Build Meson/Ninja (configurePhase de termuxpkgs)";
          mainProgram = "tp-meson";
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
          program = "${hello}/bin/tp-meson";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-meson";
        };
      };
    };
}
