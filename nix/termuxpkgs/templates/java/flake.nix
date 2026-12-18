{
  description = "Proyecto Java/OpenJDK real sobre termux + termuxpkgs (Android/Bionic)";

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

      jdkDeps = map (n: builtins.getAttr n catalog)
        (builtins.filter (n: builtins.hasAttr n catalog) [
          "ca-certificates-java" "libandroid-shmem" "libandroid-spawn"
          "libiconv" "libjpeg-turbo" "zlib" "littlecms" "alsa-plugins"
        ]);

      mkJava = jdkName:
        let
          jdk = catalog.${jdkName};
          jdkVersion = if jdkName == "openjdk-21" then "21" else "17";
          jdkHome = "${jdk.outPath}/lib/jvm/java-${jdkVersion}-openjdk";
          libPath = builtins.concatStringsSep ":"
            ([ "${jdkHome}/lib" "${jdkHome}/lib/server" ]
             ++ (map (p: "${p.outPath}/lib") ([ jdk ] ++ jdkDeps)));
          drv = tp.mkDerivation {
            pname = "termuxpkgs-java-smoke-${jdkName}";
            version = "1.0";
            src = ./.;
            nativeBuildInputs = [ jdk ] ++ jdkDeps;
            dontConfigure = true;
            dontBuild = false;
            buildPhase = ''
              mkdir -p build/classes
              LD_LIBRARY_PATH="${libPath}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
                "${jdkHome}/bin/javac" -d build/classes src/Main.java
              LD_LIBRARY_PATH="${libPath}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
                "${jdkHome}/bin/jar" --create --file build/tp-java.jar \
                --main-class Main -C build/classes .
            '';
            installPhase = ''
              mkdir -p "$out/bin" "$out/lib/tp-java"
              install -m 0644 build/tp-java.jar "$out/lib/tp-java/tp-java.jar"
              cat > "$out/bin/tp-java" <<'TERMUXPKGS_JAVA_EOF'
#!${catalog.bash.outPath}/bin/bash
script="$0"
case "$script" in
  */*) ;;
  *) script=$(command -v -- "$script") ;;
esac
while [ -L "$script" ]; do
  target=$(readlink -- "$script") || break
  case "$target" in
    /*) script="$target" ;;
    *) script="''${script%/*}/$target" ;;
  esac
done
bin_dir="''${script%/*}"
out_dir="''${bin_dir%/*}"
export JAVA_HOME="${jdkHome}"
export LD_LIBRARY_PATH="${libPath}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "${jdkHome}/bin/java" -jar "$out_dir/lib/tp-java/tp-java.jar" "$@"
TERMUXPKGS_JAVA_EOF
              chmod 0755 "$out/bin/tp-java"
            '';
            meta = {
              description = "Java/OpenJDK ${jdkVersion} real (javac+jar+java) con librerías del store";
              mainProgram = "tp-java";
            };
          };
        in drv;

      preferred = if builtins.hasAttr "openjdk-21" catalog then "openjdk-21" else "openjdk-17";
      hello =
        if builtins.hasAttr preferred catalog
        then mkJava preferred
        else throw "termuxpkgs-java: faltan openjdk-17 y openjdk-21 en el catálogo publicado";
      packages = {
        default = hello;
        hello = hello;
      }
      // (if builtins.hasAttr "openjdk-21" catalog then { openjdk21 = mkJava "openjdk-21"; } else { })
      // (if builtins.hasAttr "openjdk-17" catalog then { openjdk17 = mkJava "openjdk-17"; } else { });
    in {
      packages.${system} = packages;
      apps.${system} = {
        default = {
          type = "app";
          program = "${hello}/bin/tp-java";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-java";
        };
      };
    };
}
