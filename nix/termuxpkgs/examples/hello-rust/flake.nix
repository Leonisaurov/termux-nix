{
  description = "Proyecto Rust/Cargo real sobre termux + termuxpkgs (Android/Bionic)";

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

      rust = catalog.rust;
      stdPkg =
        if system == "aarch64-android"
        then "rust-std-aarch64-linux-android"
        else "rust-std-x86-64-linux-android";
      rustStd =
        if builtins.hasAttr stdPkg catalog
        then catalog.${stdPkg}
        else throw ("termuxpkgs-rust: falta " + stdPkg + " en el catálogo publicado");

      # Dependencias de runtime del toolchain Rust (se filtran por presencia).
      rustInputs = map (n: builtins.getAttr n catalog)
        (builtins.filter (n: builtins.hasAttr n catalog) [
          "rust" "clang" "libandroid-execinfo" "libc++" "libllvm" "lld"
          "openssl" "zlib" "llvm"
        ]) ++ [ rustStd ];

      # En Termux `rust` y `rust-std-*` son paquetes separados que se solapan
      # en $PREFIX/lib/rustlib. En store-only se fusionan con symlinks en un
      # sysroot propio para que rustc lo encuentre sin tocar el prefijo.
      rustSysroot = tp.mkDerivation {
        pname = "termuxpkgs-rust-sysroot";
        version = "1.0";
        dontUnpack = true;
        dontConfigure = true;
        dontBuild = true;
        dontFixup = true;
        phases = [ "installPhase" ];
        installPhase = ''
          mkdir -p "$out/lib/rustlib"
          link_rustlib() {
            src="$1"
            [ -d "$src" ] || return 0
            (cd "$src" && find . -type d -print) | while IFS= read -r d; do
              mkdir -p "$out/lib/rustlib/$d"
            done
            (cd "$src" && find . \( -type f -o -type l \) -print) | while IFS= read -r f; do
              ln -sf "$src/$f" "$out/lib/rustlib/$f"
            done
          }
          link_rustlib "${rust.outPath}/lib/rustlib"
          link_rustlib "${rustStd.outPath}/lib/rustlib"
        '';
      };

      rustc = tp.mkDerivation {
        pname = "termuxpkgs-rustc-sysroot-wrapper";
        version = "1.0";
        dontUnpack = true;
        dontConfigure = true;
        dontBuild = true;
        dontFixup = true;
        phases = [ "installPhase" ];
        installPhase = ''
          mkdir -p "$out/bin"
          cat > "$out/bin/rustc" <<'TERMUXPKGS_RUSTC_EOF'
#!${catalog.bash.outPath}/bin/bash
exec "${rust.outPath}/bin/rustc" --sysroot "${rustSysroot.outPath}" "$@"
TERMUXPKGS_RUSTC_EOF
          chmod 0755 "$out/bin/rustc"
        '';
      };

      triple =
        if system == "aarch64-android" then "aarch64-linux-android"
        else "x86_64-linux-android";
      rustLinkFlags = builtins.concatStringsSep " "
        (map (p: "-Clink-arg=-L${p.outPath}/lib") rustInputs
         ++ [ "-Clink-arg=-Wl,-rpath,${builtins.concatStringsSep ":"
                (map (p: "${p.outPath}/lib") rustInputs)}" ]);

      hello = tp.mkDerivation {
        pname = "termuxpkgs-rust-smoke";
        version = "1.0";
        src = ./.;
        nativeBuildInputs = rustInputs;
        dontConfigure = true;
        buildPhase = ''
          export CARGO_HOME="$TMPDIR/cargo-home"
          export CARGO_TARGET_DIR="$PWD/target"
          mkdir -p "$CARGO_HOME"
          export RUSTC="${rustc}/bin/rustc"
          export RUSTFLAGS="-Clink-arg=--target=${triple} ${rustLinkFlags}"
          cargo build --release --offline --locked
        '';
        installPhase = ''
          mkdir -p "$out/bin"
          install -m 0755 target/release/tp-rust "$out/bin/tp-rust"
        '';
        meta = {
          description = "Rust/Cargo real con crate cfg-if 1.0.5 vendorizada (sin red)";
          mainProgram = "tp-rust";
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
          program = "${hello}/bin/tp-rust";
        };
        hello = {
          type = "app";
          program = "${hello}/bin/tp-rust";
        };
      };
    };
}
