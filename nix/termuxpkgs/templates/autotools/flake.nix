{
  description = "Proyecto Autoconf/Automake real sobre termux + termuxpkgs";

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
      termuxPrefix =
        let p = builtins.dirOf (builtins.dirOf builtins.storeDir);
        in if builtins.match "/data/.*" p != null
           then p
           else throw "termuxpkgs-autotools: storeDir ${builtins.storeDir} no está bajo /data/ (prefijo Termux); no se puede reubicar el prefijo";

      # autoconf/automake del catálogo llevan el prefijo Termux incrustado en
      # sus scripts y datos; esta derivación los copia a un prefijo del store y
      # reescribe esas rutas, con perl/m4/bash del catálogo enlazados.
      autotools = tp.mkDerivation {
        pname = "termuxpkgs-autotools-relocated";
        version = "1.0";
        dontUnpack = true;
        dontConfigure = true;
        dontBuild = true;
        phases = [ "installPhase" "fixupPhase" ];
        installPhase = ''
          mkdir -p "$out"
          cp -a ${catalog.autoconf.outPath}/. "$out"/
          chmod -R u+w "$out"
          cp -a ${catalog.automake.outPath}/. "$out"/
          chmod -R u+w "$out"
          grep -Il '${termuxPrefix}' -r "$out" | while IFS= read -r f; do
            sed -i "s|${termuxPrefix}|$out|g" "$f"
          done
          # Los .m4f congelados llevan longitudes de registro internas: si se
          # reescribe el prefijo dentro, m4 los rechaza ("expecting line
          # feed"). Se retiran y autom4te los regenera desde los .m4 ya
          # reubicados (documentado: si falta FILE.m4f usa FILE.m4).
          find "$out" -name '*.m4f' -delete
          ln -sf ${catalog.perl.outPath}/bin/perl "$out/bin/perl"
          ln -sf ${catalog.m4.outPath}/bin/m4 "$out/bin/m4"
          ln -sf ${catalog.bash.outPath}/bin/bash "$out/bin/sh"
        '';
        meta = {
          description = "autoconf/automake del catálogo con prefijo reubicado al store";
        };
      };

      hello = tp.mkDerivation {
        pname = "termuxpkgs-autotools-hello";
        version = "1.0";
        src = ./.;
        preConfigure = ''
          # perl del catálogo tiene @INC con el prefijo Termux; se añade la
          # librería estándar de su store a PERL5LIB antes de autoreconf.
          PERL5LIB=""
          for base in ${catalog.perl.outPath}/lib/perl5; do
            for d in "$base"/5.* "$base"/5.*/* "$base"/site_perl/5.* "$base"/site_perl/5.*/*; do
              [ -d "$d" ] || continue
              if [ -z "$PERL5LIB" ]; then
                PERL5LIB="$d"
              else
                PERL5LIB="$PERL5LIB:$d"
              fi
            done
          done
          export PERL5LIB
          autoreconf -fi
        '';
        nativeBuildInputs = [
          autotools
          catalog.perl
          catalog.m4
          catalog.bash
        ] ++ (if builtins.hasAttr "libandroid-utimes" catalog
              then [ catalog.libandroid-utimes ]
              else [ ]);
        meta = {
          description = "Proyecto real con autoreconf -fi, ./configure y make install";
          mainProgram = "tp-autotools";
        };
      };

      devShell = tp.mkShell {
        name = "termuxpkgs-autotools-shell";
        packages = [ catalog.bash catalog.coreutils catalog.make catalog.clang ];
        shellHook = ''
          echo termux-mkShell-autotools-ok
        '';
      };
    in {
      packages.${system} = {
        default = hello;
        hello = hello;
      };
      apps.${system} = {
        default = {
          type = "app";
          program = "${hello}/bin/tp-autotools";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-autotools";
        };
      };
      devShells.${system}.default = devShell;
    };
}
