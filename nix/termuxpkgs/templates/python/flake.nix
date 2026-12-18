{
  description = "Proyecto Python mínimo sobre termux + termuxpkgs (Android/Bionic)";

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

      # buildPythonApplication empaqueta el árbol y genera un wrapper con el
      # python del catálogo (inputDrv real) y PYTHONPATH al directorio de la
      # app; sin pip, sin red y sin shebang /usr/bin/env.
      hello = tp.buildPythonApplication {
        pname = "termuxpkgs-python-smoke";
        version = "1.0";
        src = ./.;
        mainProgram = "tp-python";
        entryPoint = "tp_python.py";
        meta = {
          description = "App Python real con python del catálogo y termuxpkgs";
          mainProgram = "tp-python";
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
          program = "${hello}/bin/tp-python";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-python";
        };
      };
    };
}
