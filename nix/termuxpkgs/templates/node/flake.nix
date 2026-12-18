{
  description = "Proyecto Node.js con dependencia npm vendorizada sobre termux + termuxpkgs (Android/Bionic)";

  inputs.termux.url = "path:/data/data/com.termux/files/usr/nix/etc/termux-flake";

  outputs = { self, termux }:
    let
      tp = termux.lib.termuxpkgs;
      system = tp.system;
      catalog = termux.packages.${system};

      node = catalog.nodejs;
      nodeDeps = map (n: builtins.getAttr n catalog)
        (builtins.filter (n: builtins.hasAttr n catalog) [
          "nodejs" "libc++" "openssl" "c-ares" "libicu" "libsqlite"
          "zlib" "libffi"
        ]);
      nodeLibPath = builtins.concatStringsSep ":"
        (map (p: "${p.outPath}/lib") nodeDeps);

      hello = tp.mkDerivation {
        pname = "termuxpkgs-node-smoke";
        version = "1.0";
        src = ./.;
        nativeBuildInputs = nodeDeps;
        dontConfigure = true;
        dontBuild = false;
        buildPhase = ''
          # Dependencia npm real vendorizada (mismo tarball que fija
          # package-lock.json); sin red y sin npm en el build.
          mkdir -p node_modules
          tar -xzf vendor/ms-2.1.3.tgz
          mv package node_modules/ms
          node verify.js
          node index.js > build-output.txt
          grep -q 'termuxpkgs-node-ok' build-output.txt
        '';
        installPhase = ''
          mkdir -p "$out/bin" "$out/lib/tp-node"
          cp -a index.js package.json package-lock.json verify.js "$out/lib/tp-node/"
          cp -a node_modules "$out/lib/tp-node/"
          cat > "$out/bin/tp-node" <<'TERMUXPKGS_NODE_EOF'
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
export NODE_PATH="$out_dir/lib/tp-node/node_modules"
export LD_LIBRARY_PATH="${nodeLibPath}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "${node.outPath}/bin/node" "$out_dir/lib/tp-node/index.js" "$@"
TERMUXPKGS_NODE_EOF
          chmod 0755 "$out/bin/tp-node"
        '';
        meta = {
          description = "Node.js real con dependencia npm ms 2.1.3 vendorizada y package-lock fijado";
          mainProgram = "tp-node";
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
          program = "${hello}/bin/tp-node";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-node";
        };
      };
    };
}
