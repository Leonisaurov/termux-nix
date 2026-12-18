{
  description = "Proyecto Python mínimo sobre termux + termuxpkgs (Android/Bionic)";

  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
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
