# termuxpkgs: biblioteca Nix mínima para construir paquetes y entornos propios
# sobre el catálogo Termux (`pkgs`, el flake `termux`), en Android/Bionic.
#
# Reglas de diseño:
#   - Nada de importar el canal nixpkgs ni de glibc.
#   - El builder es el bash del store/catálogo, con --noprofile --norc -e -o
#     pipefail y un PATH acotado a las herramientas declaradas.
#   - No se asume sandbox de Nix: en Android `sandbox = false`; las garantías
#     reales están documentadas en nix/termuxpkgs/README.md y docs/TERMUXPKGS.md.
#   - `pkgs` son fachadas de derivación del catálogo (con `outPath` y `drvPath`
#     perezoso). Sus rutas se pasan al entorno como store paths conocidos; al
#     no llevar contexto de string de Nix no generan `inputDrvs` en el .drv
#     nuevo. Se documenta como limitación y se apoya en el store compartido.
{ pkgs
, system ? "x86_64-android"
, overrides ? { }
, overlays ? [ ]
}:
let
  libBase = import ./lib.nix { };
  overlaysLib = import ./overlays.nix { };

  effectivePkgs = overlaysLib.applyOverlays (pkgs // overrides) overlays;

  requiredTools = [
    "bash"
    "coreutils"
    "findutils"
    "gawk"
    "grep"
    "sed"
    "tar"
    "gzip"
    "bzip2"
    "xz-utils"
    "patch"
    "make"
    "binutils"
    "clang"
    "pkg-config"
    "patchelf"
    "git"
  ];

  missingTools = builtins.filter
    (name: !(builtins.hasAttr name effectivePkgs))
    requiredTools;

  tools =
    if missingTools == [ ]
    then builtins.listToAttrs
      (map
        (name: {
          name = name;
          value = builtins.getAttr name effectivePkgs;
        })
        requiredTools)
    else throw (
      "termuxpkgs: faltan paquetes requeridos del catálogo termux: "
      + builtins.concatStringsSep ", " missingTools
      + ". Añádelos en `overrides` (o un overlay que los defina); "
      + "ver docs/TERMUXPKGS.md."
    );

  outPathOf = p:
    if builtins.isAttrs p
    then
      if builtins.hasAttr "outPath" p
      then p.outPath
      else throw "termuxpkgs: se esperaba un paquete con outPath"
    else builtins.toString p;

  binPathOf = p: "${outPathOf p}/bin";
  libPathOf = p: "${outPathOf p}/lib";

  # Paquetes de runtime del toolchain (cierre transitivo medido del catálogo
  # publicado x86_64 para clang/binutils/make/pkg-config/patchelf). Los
  # paquetes S1 conservan RUNPATH=$PREFIX/lib; en store-only no hay symlinks en
  # $PREFIX/lib, así que el builder exporta LD_LIBRARY_PATH con <outPath>/lib
  # de este cierre (y de las herramientas requeridas y buildInputs). Los
  # ausentes en el catálogo/overrides se omiten: son opcionales; los 17
  # `requiredTools` siguen siendo obligatorios y se comprueban arriba.
  toolchainRuntimePackages = [
    "libc++"
    "libllvm"
    "lld"
    "llvm"
    "ndk-sysroot"
    "libcompiler-rt"
    "zlib"
    "zstd"
    "libffi"
    "ncurses"
    "ncurses-ui-libs"
    "libxml2"
    "libandroid-glob"
    "libiconv"
    "liblzma"
    "libandroid-support"
    "libandroid-posix-semaphore"
    "glib"
    "pcre2"
    "libcrypt"
    "openssl"
    "openssl3"
    "ca-certificates"
    "readline"
    "libsqlite"
    "libexpat"
    "libbz2"
    "gdbm"
    "python"
    "resolv-conf"
  ];

  runtimePresent = builtins.filter
    (name: builtins.hasAttr name effectivePkgs)
    toolchainRuntimePackages;
  runtimePkgs = map
    (name: builtins.getAttr name effectivePkgs)
    runtimePresent;
  # Los propios paquetes de requiredTools pueden aportar libs (p.ej. clang,
  # pkg-config/glib); se incluyen también sus <outPath>/lib.
  runtimeLibPkgs = runtimePkgs
    ++ map (name: builtins.getAttr name tools) requiredTools;
  runtimeLibPath = builtins.concatStringsSep ":"
    (map libPathOf runtimeLibPkgs);

  toolOut = name: outPathOf (builtins.getAttr name tools);
  bashPath = "${toolOut "bash"}/bin/bash";
  clangBin = "${toolOut "clang"}/bin";
  binutilsBin = "${toolOut "binutils"}/bin";
  pkgConfigBin = "${toolOut "pkg-config"}/bin";
  patchelfBin = "${toolOut "patchelf"}/bin";

  basePath = builtins.concatStringsSep ":"
    (map (name: binPathOf (builtins.getAttr name tools)) requiredTools);

  # `"${./setup.sh}"` añade setup.sh como input source del store al evaluar
  # la derivación; el builder recibe su path y lo ejecuta con bash.
  setupScriptArg = "${./setup.sh}";

  coerceEnvValue = v:
    if builtins.isBool v then (if v then "1" else "")
    else if builtins.isNull v then ""
    else if builtins.isInt v then builtins.toString v
    else if builtins.isList v then
      builtins.concatStringsSep " " (map coerceEnvValue v)
    else if builtins.isPath v then builtins.toString v
    else if builtins.isAttrs v then
      (if builtins.hasAttr "outPath" v
       then v.outPath
       else throw "termuxpkgs: valor de entorno attrset sin outPath")
    else builtins.toString v;

  mkDerivation = args:
    let
      hasName = builtins.hasAttr "name" args;
      pname =
        if builtins.hasAttr "pname" args then args.pname
        else if hasName then args.name
        else "termuxpkgs-package";
      version =
        if builtins.hasAttr "version" args then args.version
        else "";
      rawName =
        if hasName then args.name
        else if version == "" then pname
        else "${pname}-${version}";
      name = builtins.replaceStrings
        [ ":" "~" "/" " " "\t" "\n" ]
        [ "_" "_" "_" "_" "_" "_" ]
        rawName;

      outputsList = args.outputs or [ "out" ];
      phases = args.phases or [
        "unpackPhase"
        "patchPhase"
        "configurePhase"
        "buildPhase"
        "installPhase"
        "fixupPhase"
      ];

      buildInputs = args.buildInputs or [ ];
      nativeBuildInputs = args.nativeBuildInputs or [ ];
      propagatedBuildInputs = args.propagatedBuildInputs or [ ];
      inputPkgs = buildInputs ++ nativeBuildInputs ++ propagatedBuildInputs;

      pathValue = basePath + (
        if inputPkgs == [ ] then ""
        else ":" + builtins.concatStringsSep ":" (map binPathOf inputPkgs)
      );

      inputLibPath = builtins.concatStringsSep ":" (map libPathOf inputPkgs);
      ldLibraryPath =
        if inputLibPath == ""
        then runtimeLibPath
        else runtimeLibPath + ":" + inputLibPath;

      metaArg = args.meta or { };
      finalMeta = metaArg // {
        platforms = metaArg.platforms or [ system ];
        description = metaArg.description or "";
        homepage = metaArg.homepage or "";
      };

      passthru = args.passthru or { };

      hookNames = [
        "preUnpack"
        "postUnpack"
        "prePatch"
        "postPatch"
        "preConfigure"
        "postConfigure"
        "preBuild"
        "postBuild"
        "preInstall"
        "postInstall"
        "preFixup"
        "postFixup"
        "postPhases"
      ];
      makeHook = hook:
        if builtins.hasAttr hook args && args.${hook} != null
        then [{
          name = "termuxpkgs_${hook}";
          value = coerceEnvValue args.${hook};
        }]
        else [ ];
      hookEnv = builtins.listToAttrs
        (builtins.concatMap makeHook hookNames);

      phaseOverrideNames = [
        "unpackPhase"
        "patchPhase"
        "configurePhase"
        "buildPhase"
        "installPhase"
        "fixupPhase"
      ];
      makePhaseOverride = phase:
        if builtins.hasAttr phase args && args.${phase} != null
        then [{
          name = "termuxpkgs_custom_${phase}";
          value = coerceEnvValue args.${phase};
        }]
        else [ ];
      phaseEnv = builtins.listToAttrs
        (builtins.concatMap makePhaseOverride phaseOverrideNames);

      dontFlags = [
        "dontUnpack"
        "dontPatch"
        "dontConfigure"
        "dontBuild"
        "dontInstall"
        "dontFixup"
        "dontStrip"
        "dontPatchELF"
        "dontPatchShebang"
      ];
      makeDontFlag = flag:
        if builtins.hasAttr flag args
        then [{
          name = flag;
          value = coerceEnvValue args.${flag};
        }]
        else [ ];
      dontEnv = builtins.listToAttrs
        (builtins.concatMap makeDontFlag dontFlags);

      srcArg = args.src or null;
      srcsArg = args.srcs or [ ];
      patchesArg = args.patches or [ ];
      configureFlagsArg = args.configureFlags or [ ];
      makeFlagsArg = args.makeFlags or [ ];
      installFlagsArg = args.installFlags or [ ];

      baseEnv = {
        inherit pname version;
        termuxpkgs_outputs = builtins.concatStringsSep " " outputsList;
        termuxpkgs_phases = builtins.concatStringsSep " " phases;
        PATH = pathValue;
        LD_LIBRARY_PATH = ldLibraryPath;
        src = if srcArg == null then "" else coerceEnvValue srcArg;
        srcs = coerceEnvValue srcsArg;
        patches = coerceEnvValue patchesArg;
        buildInputs = coerceEnvValue buildInputs;
        nativeBuildInputs = coerceEnvValue nativeBuildInputs;
        propagatedBuildInputs = coerceEnvValue propagatedBuildInputs;
        configureFlags = coerceEnvValue configureFlagsArg;
        makeFlags = coerceEnvValue makeFlagsArg;
        installFlags = coerceEnvValue installFlagsArg;
        CC = "${clangBin}/clang";
        CXX = "${clangBin}/clang++";
        AR = "${binutilsBin}/ar";
        RANLIB = "${binutilsBin}/ranlib";
        LD = "${binutilsBin}/ld";
        STRIP = "${binutilsBin}/strip";
        OBJCOPY = "${binutilsBin}/objcopy";
        OBJDUMP = "${binutilsBin}/objdump";
        NM = "${binutilsBin}/nm";
        READELF = "${binutilsBin}/readelf";
        PKG_CONFIG = "${pkgConfigBin}/pkg-config";
        PATCHELF = "${patchelfBin}/patchelf";
        TERMUXPKGS_SYSTEM = system;
        TERMUXPKGS_SHELL = bashPath;
      };

      userEnv = builtins.mapAttrs (_: coerceEnvValue) (args.env or { });
      controlledEnv = {
        inherit pname version;
        PATH = pathValue;
        LD_LIBRARY_PATH = ldLibraryPath;
        termuxpkgs_outputs = builtins.concatStringsSep " " outputsList;
        termuxpkgs_phases = builtins.concatStringsSep " " phases;
      };
      drvEnv = (baseEnv // userEnv // phaseEnv // hookEnv // dontEnv)
        // controlledEnv;

      drvArgs = drvEnv // {
        inherit name system;
        outputs = outputsList;
        builder = bashPath;
        args = [ "--noprofile" "--norc" "-e" "-o" "pipefail" setupScriptArg ];
      };

      baseResult = derivation drvArgs;

      oldAttrs = args // {
        inherit pname version;
        meta = finalMeta;
        passthru = passthru;
      };

      result = baseResult // passthru // {
        inherit pname version;
        meta = finalMeta;
        passthru = passthru;
        overrideAttrs = f: mkDerivation (oldAttrs // (f oldAttrs));
      };
    in result;

  mkShell = args:
    let
      name = args.name or "termux-shell";
      packagesArg = args.packages or [ ];
      buildInputsArg = args.buildInputs or [ ];
      nativeBuildInputsArg = args.nativeBuildInputs or [ ];
      inputsFromArg = args.inputsFrom or [ ];
      allBuildInputs = buildInputsArg ++ packagesArg ++ inputsFromArg;
      shellHook = args.shellHook or "";
      userMeta = args.meta or { };
      shellAttrs = {
        inherit name;
        pname = name;
        version = "";
        dontUnpack = true;
        dontPatch = true;
        dontConfigure = true;
        dontBuild = true;
        dontFixup = true;
        phases = [ "installPhase" ];
        buildInputs = allBuildInputs;
        nativeBuildInputs = nativeBuildInputsArg;
        installPhase = ''
          mkdir -p "$out"
          printf '%s\n' "termuxpkgs mkShell: ${name}" > "$out/termuxpkgs-shell"
        '';
        passthru = (args.passthru or { }) // { inherit shellHook; };
        env = (args.env or { }) // { shellHook = shellHook; };
        meta = userMeta // {
          description = userMeta.description or ("Entorno de desarrollo " + name);
        };
      };
    in mkDerivation (args // shellAttrs);

  fetchurl = args:
    let
      url = args.url or (throw "termuxpkgs.fetchurl: falta `url`");
      sha256 = args.sha256 or null;
      hash = args.hash or null;
      name = args.name or (builtins.baseNameOf url);
      h =
        if sha256 != null then sha256
        else if hash != null then hash
        else null;
    in
      if h == null
      then throw (
        "termuxpkgs.fetchurl: falta el hash (sha256/hash) para " + url
        + "; pásalo explícitamente (fakeHash/fakeSha256 solo para descubrirlo)"
      )
      else builtins.fetchurl { inherit url name; sha256 = h; };

  fetchTarball = args:
    let
      url = args.url or (throw "termuxpkgs.fetchTarball: falta `url`");
      sha256 = args.sha256 or null;
      hash = args.hash or null;
      name = args.name or (builtins.baseNameOf url);
      h =
        if sha256 != null then sha256
        else if hash != null then hash
        else null;
    in
      if h == null
      then throw (
        "termuxpkgs.fetchTarball: falta el hash (sha256/hash) para " + url
        + "; pásalo explícitamente (fakeHash/fakeSha256 solo para descubrirlo)"
      )
      else builtins.fetchTarball { inherit url name; sha256 = h; };

  fetchzip = args: fetchTarball args;

  callPackageWith = autoArgs: fn: suppliedArgs:
    let
      f =
        if builtins.isFunction fn then fn
        else throw "termuxpkgs.callPackage: se esperaba una función Nix";
      fargs = builtins.functionArgs f;
      provided = autoArgs // suppliedArgs;
      selected = builtins.intersectAttrs fargs provided;
      # Nix 2.36: functionArgs devuelve true si el argumento TIENE valor por
      # defecto; los requeridos son los que valen false.
      missing = builtins.filter
        (name: !fargs.${name} && !(builtins.hasAttr name selected))
        (builtins.attrNames fargs);
      result =
        if missing != [ ]
        then throw (
          "termuxpkgs.callPackage: faltan argumentos requeridos: "
          + builtins.concatStringsSep ", " missing
        )
        else f selected;
    in
      if builtins.isAttrs result
      then result // {
        override = newArgs:
          callPackageWith autoArgs fn
            (suppliedArgs //
              (if builtins.isFunction newArgs then newArgs result else newArgs));
      }
      else result;

  callPackage = callPackageWith scope;
  callPackages = fn: suppliedArgs: callPackageWith scope fn suppliedArgs;

  writeText = name: text: builtins.toFile name (builtins.toString text);

  writeShellScript = name: text:
    builtins.toFile name ("#!${bashPath}\n" + text + "\n");

  writeShellScriptBin = name: text:
    mkDerivation {
      inherit name;
      pname = name;
      version = "";
      dontUnpack = true;
      dontPatch = true;
      dontConfigure = true;
      dontBuild = true;
      dontFixup = true;
      phases = [ "installPhase" ];
      installPhase = ''
        mkdir -p "$out/bin"
        cp ${writeShellScript name text} "$out/bin/${name}"
        chmod +x "$out/bin/${name}"
      '';
    };

  runCommand = name: env: buildCommand:
    mkDerivation (env // {
      inherit name;
      pname = name;
      version = "";
      dontUnpack = true;
      dontPatch = true;
      dontConfigure = true;
      dontBuild = true;
      dontFixup = true;
      phases = [ "installPhase" ];
      installPhase = ''
        mkdir -p "$out"
        ${buildCommand}
      '';
    });

  runCommandLocal = runCommand;

  libFinal = libBase // {
    inherit callPackage callPackageWith callPackages;
    inherit writeText writeShellScript writeShellScriptBin;
    inherit runCommand runCommandLocal;
    overrideAttrs = drv: f: drv.overrideAttrs f;
  };

  scope = effectivePkgs // {
    inherit system callPackage callPackageWith callPackages;
    inherit stdenv mkDerivation mkShell fetchurl fetchzip fetchTarball;
    lib = libFinal;
    pkgs = effectivePkgs;
  };

  stdenv = {
    inherit system mkDerivation mkShell;
    inherit (tools) bash clang binutils make patch git;
    tools = tools;
    cc = tools.clang;
    shell = bashPath;
    initialPath = basePath;
    setup = ./setup.sh;
    setupScript = setupScriptArg;
    phases = [
      "unpackPhase"
      "patchPhase"
      "configurePhase"
      "buildPhase"
      "installPhase"
      "fixupPhase"
    ];
    isAndroid = true;
    isLinux = false;
    isDarwin = false;
    hostPlatform = {
      inherit system;
      isAndroid = true;
      isLinux = false;
      isDarwin = false;
    };
    buildPlatform = {
      inherit system;
      isAndroid = true;
      isLinux = false;
      isDarwin = false;
    };
  };

  packagesFromDirectory = dir: suppliedScope:
    let
      entries = builtins.readDir dir;
      files = builtins.filter
        (name: builtins.match ".*\\.nix" name != null)
        (builtins.attrNames entries);
      pkgName = name:
        builtins.substring 0 (builtins.stringLength name - 4) name;
    in builtins.listToAttrs
      (map
        (file: {
          name = pkgName file;
          value = callPackageWith suppliedScope
            (import (dir + "/${file}")) { };
        })
        files);

  helloFlakeTemplate = {
    description = "Flake de ejemplo que consume el catálogo termux y termuxpkgs";
    path = ./examples/hello-flake;
  };

  termuxpkgsSelf = {
    inherit system;
    packages = effectivePkgs;
    catalog = effectivePkgs;
    lib = libFinal;
    stdenv = stdenv;
    mkDerivation = mkDerivation;
    mkShell = mkShell;
    nix =
      if builtins.hasAttr "nix" effectivePkgs
      then builtins.getAttr "nix" effectivePkgs
      else throw "termuxpkgs: 'nix' no está presente en el catálogo/overrides";
    termuxNix =
      if builtins.hasAttr "termux-nix" effectivePkgs
      then builtins.getAttr "termux-nix" effectivePkgs
      else throw "termuxpkgs: 'termux-nix' no está presente en el catálogo/overrides";
    fromCatalog = name:
      if builtins.hasAttr name effectivePkgs
      then builtins.getAttr name effectivePkgs
      else throw (
        "termuxpkgs.fromCatalog: '" + name
        + "' no existe en el catálogo/overrides"
      );
    mkPackage = args: mkDerivation args;
    overlayFor = packages: final: prev:
      if builtins.isFunction packages
      then packages {
        inherit final prev;
        lib = libFinal;
        inherit mkDerivation callPackage;
        termuxpkgs = termuxpkgsSelf;
      }
      else packages;
    termuxpkgs = termuxpkgsSelf;
  };
in {
  inherit system;
  lib = libFinal;
  stdenv = stdenv;
  mkDerivation = mkDerivation;
  mkShell = mkShell;
  fetchurl = fetchurl;
  fetchzip = fetchzip;
  fetchTarball = fetchTarball;
  callPackage = callPackage;
  callPackageWith = callPackageWith;
  callPackages = callPackages;
  overlays = overlaysLib;
  packages = effectivePkgs;
  pkgs = effectivePkgs;
  catalog = pkgs;
  tools = tools;
  requiredTools = requiredTools;
  inherit toolchainRuntimePackages;
  toolchainRuntime = runtimePresent;
  toolchainLibPath = runtimeLibPath;
  termuxpkgs = termuxpkgsSelf;
  packagesFromDirectory = packagesFromDirectory;
  mkPackages = packagesFromDirectory;
  templates = {
    default = helloFlakeTemplate;
    "hello-flake" = helloFlakeTemplate;
  };
  examples = {
    helloFlake = ./examples/hello-flake;
  };
  writeText = writeText;
  writeShellScript = writeShellScript;
  writeShellScriptBin = writeShellScriptBin;
  runCommand = runCommand;
  runCommandLocal = runCommandLocal;
}
