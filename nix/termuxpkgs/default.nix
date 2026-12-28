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
#     perezoso). Su `outPath` lleva contexto de string Nix (appendContext al
#     .drv de la fachada con outputs = [ "out" ]), así que al pasarlo al
#     entorno de una derivación nueva Nix añade el `inputDrv` correspondiente
#     y materializa/sustituye el cierre desde la cache firmada.
#   - El toolchain (sysroot fusionado, resource-dir y wrappers de clang con
#     --sysroot/-resource-dir/-fuse-ld=lld/-fno-termux-rpath) son derivaciones
#     reales e inputs de cada mkDerivation; no se preparan directorios a mano
#     en $HOME ni se consulta el store al evaluar.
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
  # de este cierre (y de las herramientas requeridas y buildInputs). Las
  # rutas salen de outPath con contexto Nix: los paquetes presentes quedan
  # declarados como inputDrvs reales de la derivación. Los ausentes en el
  # catálogo/overrides se omiten: son opcionales; los 17 `requiredTools`
  # siguen siendo obligatorios y se comprueban arriba.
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
    "libandroid-utimes"
    "libandroid-spawn"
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
    # Cierre de cmake en el catálogo: binarios S1 con RUNPATH a $PREFIX/lib
    # necesitan sus .so en LD_LIBRARY_PATH del builder.
    "jsoncpp"
    "libarchive"
    "libcurl"
    "libnghttp2"
    "libnghttp3"
    "libngtcp2"
    "libssh2"
    "libuv"
    "rhash"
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
  clangOut = toolOut "clang";
  binutilsBin = "${toolOut "binutils"}/bin";
  pkgConfigBin = "${toolOut "pkg-config"}/bin";
  patchelfBin = "${toolOut "patchelf"}/bin";

  basePath = builtins.concatStringsSep ":"
    (map (name: binPathOf (builtins.getAttr name tools)) requiredTools);
  coreutilsBin = "${toolOut "coreutils"}/bin";

  hasNdkSysroot = builtins.hasAttr "ndk-sysroot" effectivePkgs;
  hasCompilerRt = builtins.hasAttr "libcompiler-rt" effectivePkgs;
  hasLld = builtins.hasAttr "lld" effectivePkgs;
  hasLibcxx = builtins.hasAttr "libc++" effectivePkgs;

  ndkOut =
    if hasNdkSysroot
    then outPathOf (builtins.getAttr "ndk-sysroot" effectivePkgs)
    else "";
  crtOut =
    if hasCompilerRt
    then outPathOf (builtins.getAttr "libcompiler-rt" effectivePkgs)
    else "";
  lldOut =
    if hasLld
    then outPathOf (builtins.getAttr "lld" effectivePkgs)
    else "";
  libcxxOut =
    if hasLibcxx
    then outPathOf (builtins.getAttr "libc++" effectivePkgs)
    else "";

  # Derivación interna mínima para el propio toolchain (sin pasar por
  # mkDerivation, que ya depende de estas derivaciones). Builder = bash del
  # catálogo y PATH solo coreutils; las herramientas pesadas no son necesarias
  # para crear symlinks/wrappers.
  # `exit $?` final (builtin) evita que bash `-c` reemplace su proceso por la
  # última herramienta coreutils: coreutils cierra stdout/stderr en su atexit
  # antes de salir y Nix 2.36 interpreta ese EOF como fin de build y manda
  # SIGKILL al grupo (NixOS/nix#2176); bajo carga (AVD/TCG) el build falla con
  # "builder failed due to signal 9". Con bash como proceso final, el EOF llega
  # dentro de su salida normal y el estado se conserva.
  mkToolchainDerivation = name: script:
    derivation {
      inherit name system;
      builder = bashPath;
      args = [ "--noprofile" "--norc" "-e" "-o" "pipefail" "-c" (script + "\nexit $?") ];
      PATH = coreutilsBin;
      LD_LIBRARY_PATH = runtimeLibPath;
    };

  # Sysroot fusionado: <out>/usr/{include,lib} -> ndk-sysroot. Clang recibe
  # --sysroot=<out> (el layout validado es root con usr/include y usr/lib).
  toolchainSysroot =
    if hasNdkSysroot
    then mkToolchainDerivation "termuxpkgs-sysroot" ''
      mkdir -p "$out/usr"
      if [ ! -d "${ndkOut}/include" ] || [ ! -d "${ndkOut}/lib" ]; then
        echo "termuxpkgs: ndk-sysroot sin include/ o lib/: ${ndkOut}" >&2
        exit 1
      fi
      ln -s "${ndkOut}/include" "$out/usr/include"
      ln -s "${ndkOut}/lib" "$out/usr/lib"
    ''
    else null;

  # Resource-dir fusionado: include de clang + lib/linux de libcompiler-rt.
  toolchainResource =
    if hasCompilerRt
    then mkToolchainDerivation "termuxpkgs-resource-dir" ''
      inc=""
      for d in "${clangOut}"/lib/clang/*/include; do
        if [ -f "$d/stddef.h" ]; then inc="$d"; break; fi
      done
      if [ -z "$inc" ]; then
        echo "termuxpkgs: clang sin lib/clang/*/include/stddef.h en ${clangOut}" >&2
        exit 1
      fi
      reslib=""
      for d in "${crtOut}"/lib/clang/*/lib; do
        if [ -d "$d/linux" ] && ls "$d"/linux/libclang_rt.builtins-*.a >/dev/null 2>&1; then
          reslib="$d"; break
        fi
      done
      if [ -z "$reslib" ]; then
        echo "termuxpkgs: libcompiler-rt sin lib/clang/*/lib/linux/libclang_rt.builtins-*.a en ${crtOut}" >&2
        exit 1
      fi
      mkdir -p "$out"
      ln -s "$inc" "$out/include"
      ln -s "$reslib" "$out/lib"
    ''
    else null;

  toolchainFlagsList =
    (if hasNdkSysroot then [ "--sysroot=${outPathOf toolchainSysroot}" ] else [ ])
    ++ (if hasCompilerRt then [ "-resource-dir=${outPathOf toolchainResource}" ] else [ ])
    ++ (if hasLld then [ "-fuse-ld=lld" ] else [ ])
    ++ [ "-fno-termux-rpath" ];
  toolchainFlags = builtins.concatStringsSep " " toolchainFlagsList;
  toolchainCxxFlags =
    toolchainFlags + (if hasLibcxx then " -stdlib=libc++" else "");
  lldPathPrefix = if hasLld then "${lldOut}/bin:" else "";

  ccWrapperScript = ''
    #!${bashPath}
    export PATH=${lldPathPrefix}$PATH
    exec "${clangOut}/bin/clang" ${toolchainFlags} "$@"
  '';

  cxxLibFlagsSnippet =
    if hasLibcxx
    then ''
      if [ -d "${libcxxOut}/include/c++/v1" ]; then
        cxxflags="$cxxflags -isystem ${libcxxOut}/include/c++/v1"
      fi
      if [ -d "${libcxxOut}/lib" ]; then
        cxxflags="$cxxflags -L${libcxxOut}/lib"
        # libc++_shared.so vive en el store; RUNPATH al store evita depender
        # de $PREFIX/lib y de LD_LIBRARY_PATH en tiempo de ejecución.
        cxxflags="$cxxflags -Wl,-rpath,${libcxxOut}/lib"
      fi
      if [ -f "${libcxxOut}/lib/libc++.a" ]; then
        cxxflags="$cxxflags -static-libstdc++"
      fi
    ''
    else "";

  cxxWrapperScript = ''
    #!${bashPath}
    export PATH=${lldPathPrefix}$PATH
    cxxflags="${toolchainCxxFlags}"
    ${cxxLibFlagsSnippet}
    exec "${clangOut}/bin/clang++" $cxxflags "$@"
  '';

  # Wrappers cc/c++/clang/clang++: el proyecto/Makefile/configure/CMake/Meson
  # compila sin flags manuales; los flags viven en la derivación y las rutas
  # del toolchain son sus inputDrvs.
  toolchainCcWrapper = mkToolchainDerivation "termuxpkgs-cc-wrapper" ''
    mkdir -p "$out/bin"
    cat > "$out/bin/clang" <<'TERMUXPKGS_CC_EOF'
    ${ccWrapperScript}
    TERMUXPKGS_CC_EOF
    cat > "$out/bin/clang++" <<'TERMUXPKGS_CXX_EOF'
    ${cxxWrapperScript}
    TERMUXPKGS_CXX_EOF
    chmod 0755 "$out/bin/clang" "$out/bin/clang++"
    ln -s clang "$out/bin/cc"
    ln -s clang++ "$out/bin/c++"
    # Termux empaqueta binutils con prefijo 'g' (gar/granlib/gnm/...); los
    # Makefiles/configure clásicos invocan 'ar'/'ranlib'/'nm'. Se exponen
    # alias en el wrapper para que el toolchain sea usable sin parches.
    ${builtins.concatStringsSep "\n" (map (pair:
      let parts = builtins.split ":" pair;
          name = builtins.elemAt parts 0;
          target = builtins.elemAt parts 2;
      in
        "if [ -x \"${binutilsBin}/${target}\" ]; then ln -s \"${binutilsBin}/${target}\" \"$out/bin/${name}\"; fi")
      [ "ar:gar" "ranlib:granlib" "nm:gnm" "objcopy:gobjcopy"
        "objdump:gobjdump" "readelf:greadelf" "strip:gstrip"
        "ld:ld.bfd" ])}
  '';

  ccWrapperBin = "${outPathOf toolchainCcWrapper}/bin";
  sysrootEnvPath =
    if hasNdkSysroot then outPathOf toolchainSysroot else "";
  resourceEnvPath =
    if hasCompilerRt then outPathOf toolchainResource else "";

  # `"${./setup.sh}"` añade setup.sh como input source del store al evaluar
  # la derivación; el builder recibe su path y lo ejecuta con bash.
  setupScriptArg = "${./setup.sh}";

  coerceEnvValue = v:
    if builtins.isBool v then (if v then "1" else "")
    else if builtins.isNull v then ""
    else if builtins.isInt v then builtins.toString v
    else if builtins.isList v then
      builtins.concatStringsSep " " (map coerceEnvValue v)
    else if builtins.isPath v then "${v}"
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
      # NPS-010: roles separados. No se fusionan las tres listas en un único
      # PATH/LD_LIBRARY_PATH:
      #   - nativeBuildInputs: herramientas ejecutadas durante el build
      #     (host/toolchain) -> PATH y libs para ejecutarlas.
      #   - buildInputs: librerías/headers objetivo usados al compilar y
      #     enlazar -> solo libs de build, nunca bins en PATH.
      #   - propagatedBuildInputs: dependencias de runtime que los
      #     consumidores deben heredar -> libs de build y variables de rol
      #     explícitas para que el cierre las propague.
      nativeBuildInputBins = map binPathOf nativeBuildInputs;
      buildInputBins = map binPathOf buildInputs;
      propagatedBuildInputBins = map binPathOf propagatedBuildInputs;
      nativeBuildInputLibPath =
        builtins.concatStringsSep ":" (map libPathOf nativeBuildInputs);
      buildInputLibPath =
        builtins.concatStringsSep ":" (map libPathOf buildInputs);
      propagatedBuildInputLibPath =
        builtins.concatStringsSep ":" (map libPathOf propagatedBuildInputs);

      pathValue = builtins.concatStringsSep ":"
        ([ ccWrapperBin ] ++ [ basePath ] ++ nativeBuildInputBins);

      inputLibPath = builtins.concatStringsSep ":"
        (builtins.filter (p: p != "")
          [ nativeBuildInputLibPath buildInputLibPath
            propagatedBuildInputLibPath ]);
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
      cmakeFlagsArg = args.cmakeFlags or [ ];
      mesonFlagsArg = args.mesonFlags or [ ];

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
        # Variables de rol separadas (no sustituyen los nombres clásicos).
        TERMUXPKGS_NATIVE_BUILD_INPUTS = coerceEnvValue nativeBuildInputs;
        TERMUXPKGS_BUILD_INPUTS = coerceEnvValue buildInputs;
        TERMUXPKGS_PROPAGATED_BUILD_INPUTS =
          coerceEnvValue propagatedBuildInputs;
        TERMUXPKGS_NATIVE_BUILD_INPUT_BIN_PATH =
          builtins.concatStringsSep ":" nativeBuildInputBins;
        TERMUXPKGS_BUILD_INPUT_BIN_PATH =
          builtins.concatStringsSep ":" buildInputBins;
        TERMUXPKGS_PROPAGATED_BUILD_INPUT_BIN_PATH =
          builtins.concatStringsSep ":" propagatedBuildInputBins;
        TERMUXPKGS_NATIVE_BUILD_INPUT_LIB_PATH = nativeBuildInputLibPath;
        TERMUXPKGS_BUILD_INPUT_LIB_PATH = buildInputLibPath;
        TERMUXPKGS_PROPAGATED_BUILD_INPUT_LIB_PATH =
          propagatedBuildInputLibPath;
        configureFlags = coerceEnvValue configureFlagsArg;
        makeFlags = coerceEnvValue makeFlagsArg;
        installFlags = coerceEnvValue installFlagsArg;
        cmakeFlags = coerceEnvValue cmakeFlagsArg;
        mesonFlags = coerceEnvValue mesonFlagsArg;
        CC = "${ccWrapperBin}/cc";
        CXX = "${ccWrapperBin}/c++";
        # binutils de Termux trae gar/granlib/...; los alias viven en el
        # wrapper del toolchain, no en binutils/bin.
        AR = "${ccWrapperBin}/ar";
        RANLIB = "${ccWrapperBin}/ranlib";
        LD =
          if hasLld
          then "${lldOut}/bin/ld.lld"
          else "${ccWrapperBin}/ld";
        STRIP = "${ccWrapperBin}/strip";
        OBJCOPY = "${ccWrapperBin}/objcopy";
        OBJDUMP = "${ccWrapperBin}/objdump";
        NM = "${ccWrapperBin}/nm";
        READELF = "${ccWrapperBin}/readelf";
        # CMake de Termux lee $PREFIX/include/android/api-level.h para
        # determinar Android; en store-only el prefijo es el sysroot.
        PREFIX =
          if hasNdkSysroot
          then "${outPathOf toolchainSysroot}/usr"
          else "";
        PKG_CONFIG = "${pkgConfigBin}/pkg-config";
        PATCHELF = "${patchelfBin}/patchelf";
        TERMUXPKGS_SYSTEM = system;
        TERMUXPKGS_SHELL = bashPath;
        TERMUXPKGS_SYSROOT = sysrootEnvPath;
        TERMUXPKGS_RESOURCE_DIR = resourceEnvPath;
      };

      userEnv = builtins.mapAttrs (_: coerceEnvValue) (args.env or { });
      controlledEnv = {
        inherit pname version;
        PATH = pathValue;
        LD_LIBRARY_PATH = ldLibraryPath;
        # Shell determinista del entorno: sin SHELL el bash del builder
        # inicializa la variable desde passwd (<PREFIX>/bin/login) y `nix
        # develop --command` la hereda en lugar del bash del catálogo.
        SHELL = bashPath;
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
        dependencyRoles = {
          nativeBuildInputs = nativeBuildInputs;
          buildInputs = buildInputs;
          propagatedBuildInputs = propagatedBuildInputs;
        };
        overrideAttrs = f: mkDerivation (oldAttrs // (f oldAttrs));
      };
    in result;

  # Python del catálogo (runtime) y helper mínimo para aplicaciones Python
  # puras (p.ej. Meson): copia el árbol desempaquetado a $out/lib/<pname> y
  # genera un wrapper en $out/bin/<mainProgram> que ejecuta entryPoint con el
  # python3 del catálogo y PYTHONPATH apuntando a la copia. Sin pip/red.
  pythonPkg =
    if builtins.hasAttr "python" effectivePkgs
    then builtins.getAttr "python" effectivePkgs
    else throw (
      "termuxpkgs.buildPythonApplication: falta 'python' del catálogo termux; "
      + "añádelo con overrides/overlays o publica el paquete"
    );
  pythonBin = "${outPathOf pythonPkg}/bin/python3";

  buildPythonApplication = args:
    let
      pname = args.pname or (throw "termuxpkgs.buildPythonApplication: falta `pname`");
      version = args.version or "";
      mainProgram = args.mainProgram or pname;
      entryPoint = args.entryPoint or "${mainProgram}.py";
      defaultInstallPhase = ''
        mkdir -p "$out/lib/${pname}" "$out/bin"
        cp -a . "$out/lib/${pname}/"
        cat > "$out/bin/${mainProgram}" <<'TERMUXPKGS_PY_APP_EOF'
#!${bashPath}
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
export PYTHONPATH="$out_dir/lib/${pname}"
exec "${pythonBin}" "$out_dir/lib/${pname}/${entryPoint}" "$@"
TERMUXPKGS_PY_APP_EOF
        chmod 0755 "$out/bin/${mainProgram}"
      '';
    in
      mkDerivation (args // {
        inherit pname version;
        nativeBuildInputs = (args.nativeBuildInputs or [ ]) ++ [ pythonPkg ];
        dontConfigure = args.dontConfigure or true;
        dontBuild = args.dontBuild or true;
        phases = args.phases or [ "unpackPhase" "patchPhase" "installPhase" "fixupPhase" ];
        installPhase = args.installPhase or defaultInstallPhase;
        meta = (args.meta or { }) // {
          mainProgram = (args.meta or { }).mainProgram or mainProgram;
        };
      });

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
        else if builtins.isPath fn || builtins.isString fn then import fn
        else throw "termuxpkgs.callPackage: se esperaba una función o ruta Nix";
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

  toolchain = {
    sysroot = if hasNdkSysroot then toolchainSysroot else null;
    resourceDir = if hasCompilerRt then toolchainResource else null;
    wrapper = toolchainCcWrapper;
    lld = if hasLld then builtins.getAttr "lld" effectivePkgs else null;
    sysrootPath = sysrootEnvPath;
    resourceDirPath = resourceEnvPath;
    ccBin = ccWrapperBin;
    bin = ccWrapperBin;
    flags = toolchainFlags;
  };

  scope = effectivePkgs // {
    inherit system callPackage callPackageWith callPackages;
    inherit stdenv mkDerivation mkShell fetchurl fetchzip fetchTarball;
    inherit buildPythonApplication;
    inherit toolchain;
    lib = libFinal;
    pkgs = effectivePkgs;
  };

  stdenv = {
    inherit system mkDerivation mkShell toolchain;
    inherit (tools) bash clang binutils make patch git;
    tools = tools;
    cc = tools.clang;
    ccWrapper = ccWrapperBin;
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

  # Recetas reproducibles propias (fuentes fijadas por URL+sha256; sin
  # descarga abierta). Se evalúan de forma perezosa: solo al forzarlas.
  recipes = {
    meson = callPackage ./recipes/meson.nix { };
  };

  templates = {
    default = {
      description = "Proyecto mínimo C con termux + termuxpkgs (Android/Bionic)";
      path = ./templates/default;
    };
    cxx = {
      description = "Proyecto C++ mínimo con termux + termuxpkgs (Android/Bionic)";
      path = ./templates/cxx;
    };
    autotools = {
      description = "Proyecto Autoconf/Automake real con termuxpkgs";
      path = ./templates/autotools;
    };
    cmake = {
      description = "Proyecto CMake real con termuxpkgs";
      path = ./templates/cmake;
    };
    meson = {
      description = "Proyecto Meson/Ninja real con termuxpkgs";
      path = ./templates/meson;
    };
    python = {
      description = "Proyecto Python mínimo con termux + termuxpkgs (Android/Bionic)";
      path = ./templates/python;
    };
    rust = {
      description = "Proyecto Rust/Cargo con crate vendorizada sobre termux + termuxpkgs";
      path = ./templates/rust;
    };
    go = {
      description = "Proyecto Go con módulo vendorizado sobre termux + termuxpkgs";
      path = ./templates/go;
    };
    node = {
      description = "Proyecto Node.js con dependencia npm vendorizada sobre termux + termuxpkgs";
      path = ./templates/node;
    };
    java = {
      description = "Proyecto Java/OpenJDK (javac/jar/java) sobre termux + termuxpkgs";
      path = ./templates/java;
    };
    "hello-flake" = helloFlakeTemplate;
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
  inherit toolchain;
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
  inherit recipes;
  buildPythonApplication = buildPythonApplication;
  termuxpkgs = termuxpkgsSelf;
  packagesFromDirectory = packagesFromDirectory;
  mkPackages = packagesFromDirectory;
  inherit templates;
  examples = {
    helloFlake = ./examples/hello-flake;
    helloRust = ./examples/hello-rust;
    helloGo = ./examples/hello-go;
    helloNode = ./examples/hello-node;
    helloJava = ./examples/hello-java;
  };
  writeText = writeText;
  writeShellScript = writeShellScript;
  writeShellScriptBin = writeShellScriptBin;
  runCommand = runCommand;
  runCommandLocal = runCommandLocal;
}
