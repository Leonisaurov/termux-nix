#!/usr/bin/env bash
# setup.sh: fases de construcción mínimas de termuxpkgs.
#
# Se ejecuta con el bash del catálogo Termux:
#   bash --noprofile --norc -e -o pipefail setup.sh
# No asume sandbox de Nix, glibc, /bin/sh, /usr/bin/env ni hardlinks.
# PATH lo fija la derivación a las herramientas declaradas del catálogo;
# este script no lo amplía con rutas del host.

set -eo pipefail

# Android no tiene /tmp escribible y el entorno del builder Nix no define
# TMPDIR/HOME: clang y otras herramientas fallan con "unable to make
# temporary file: Permission denied". Se usa el directorio de build de Nix
# (cwd) o $TMPDIR si ya es writable.
if [ -z "${TMPDIR:-}" ] || [ ! -d "$TMPDIR" ] || [ ! -w "$TMPDIR" ]; then
    TMPDIR="${NIX_BUILD_TOP:-$PWD}/.termuxpkgs-tmp"
    mkdir -p "$TMPDIR"
    export TMPDIR
fi
if [ -z "${HOME:-}" ] || [ ! -w "$HOME" ]; then
    HOME="${NIX_BUILD_TOP:-$PWD}"
    export HOME
fi

: "${termuxpkgs_phases:=unpackPhase patchPhase configurePhase buildPhase installPhase fixupPhase}"

runHook() {
    local hook="$1"
    local var="termuxpkgs_${hook}"
    local body=""
    if declare -p "$var" >/dev/null 2>&1; then
        body="${!var}"
    fi
    if [ -n "$body" ]; then
        eval "$body"
    elif declare -F "$hook" >/dev/null 2>&1; then
        "$hook"
    fi
}

termuxpkgs_make_output_dirs() {
    local o path
    for o in ${termuxpkgs_outputs:-out}; do
        eval "path=\${$o-}"
        if [ -n "$path" ]; then
            mkdir -p "$path"
        fi
    done
}

termuxpkgs_have_makefile() {
    [ -f Makefile ] || [ -f makefile ] || [ -f GNUmakefile ]
}

termuxpkgs_make() {
    local make_shell jobs="${NIX_BUILD_CORES:-1}"
    make_shell="$(command -v bash || true)"
    [ -n "$make_shell" ] || {
        echo "termuxpkgs: bash no está en PATH para SHELL de make" >&2
        return 1
    }
    case "$jobs" in ''|*[!0-9]*) jobs=1 ;; esac
    [ "$jobs" -ge 1 ] || jobs=1
    # GNU make >=4.4 crea un FIFO jobserver en el directorio de build; en
    # Android app data mkfifo puede ser denegado. Con --jobserver-style=pipe
    # (si existe) se usa pipe; si no, se serializa. NUNCA se pasa -j1.
    if [ "$jobs" -gt 1 ]; then
        if make --help 2>/dev/null | grep -q -- '--jobserver-style'; then
            make SHELL="$make_shell" -j"$jobs" \
                --jobserver-style=pipe ${makeFlags:-} "$@"
        else
            make SHELL="$make_shell" ${makeFlags:-} "$@"
        fi
    else
        make SHELL="$make_shell" ${makeFlags:-} "$@"
    fi
}

is_elf() {
    local magic
    magic="$(od -An -tx1 -N4 "$1" 2>/dev/null | tr -d ' \n')"
    [ "$magic" = "7f454c46" ]
}

termuxpkgs_rewrite_shebang() {
    local f="$1" newline="$2" tmp
    tmp="${f}.termuxpkgs-shebang.$$"
    if ! TERMUXPKGS_SHEBANG="$newline" awk '
        NR == 1 { print ENVIRON["TERMUXPKGS_SHEBANG"]; next }
        { print }
    ' "$f" > "$tmp"; then
        rm -f -- "$tmp"
        return 1
    fi
    # Reescribir in-place para conservar modo, inodo y enlaces internos.
    if ! cat -- "$tmp" > "$f"; then
        rm -f -- "$tmp"
        return 1
    fi
    rm -f -- "$tmp"
}

patchShebangs() {
    local root="$1"
    local bash_path
    bash_path="$(command -v bash || true)"
    [ -n "$bash_path" ] || return 0
    [ -d "$root" ] || return 0
    while IFS= read -r -d '' f; do
        # Evitar leer binarios enormes: comprobar solo el prefijo "#!".
        local magic=""
        IFS= read -r -n 2 magic < "$f" || true
        [ "$magic" = "#!" ] || continue
        local first=""
        IFS= read -r first < "$f" || true
        first="${first%$'\r'}"
        case "$first" in
            '#!'*) ;;
            *) continue ;;
        esac
        local rest="${first#\#!}"
        rest="${rest#"${rest%%[![:space:]]*}"}"
        local interp="${rest%%[[:space:]]*}"
        local args=""
        if [ "$interp" != "$rest" ]; then
            args="${rest#"$interp"}"
        fi
        local newline=""
        case "$interp" in
            /usr/bin/env|/bin/env)
                local envrest="${args#"${args%%[![:space:]]*}"}"
                # /usr/bin/env -S <interp> [args]: descartar -S.
                if [ "$envrest" = "-S" ] || [[ "$envrest" == "-S "[![:space:]]* ]]; then
                    envrest="${envrest#-S}"
                    envrest="${envrest#"${envrest%%[![:space:]]*}"}"
                fi
                local name="${envrest%%[[:space:]]*}"
                local envargs=""
                if [ "$name" != "$envrest" ]; then
                    envargs="${envrest#"$name"}"
                fi
                [ -n "$name" ] || continue
                local target=""
                case "$name" in
                    sh|bash) target="$bash_path" ;;
                    *) target="$(command -v "$name" 2>/dev/null || true)" ;;
                esac
                if [ -n "$target" ] && [ -x "$target" ]; then
                    newline="#!${target}${envargs}"
                else
                    echo "termuxpkgs: aviso: shebang '$first' sin intérprete resoluble en $f" >&2
                    continue
                fi
                ;;
            /bin/sh|/usr/bin/sh|/bin/bash|/usr/bin/bash)
                # Conservar argumentos del intérprete (p. ej. "-e").
                newline="#!${bash_path}${args}"
                ;;
            *)
                continue
                ;;
        esac
        termuxpkgs_rewrite_shebang "$f" "$newline" || {
            echo "termuxpkgs: error: no se pudo reescribir el shebang de $f" >&2
            return 1
        }
    done < <(find "$root" -type f -perm -u+x -print0)
}

termuxpkgs_elf_machine_ok() {
    local f="$1" system="${TERMUXPKGS_SYSTEM:-}"
    [ -n "$system" ] || return 0
    local expected=""
    case "${system%%-*}" in
        x86_64) expected='X86-64' ;;
        aarch64) expected='AArch64' ;;
        i686|i386) expected='80386' ;;
        arm|armv7l) expected='ARM' ;;
        *) return 0 ;;
    esac
    if ! command -v readelf >/dev/null 2>&1; then
        echo "termuxpkgs: aviso: readelf no está en PATH; no se valida arquitectura ELF de $f" >&2
        return 0
    fi
    local machine
    machine="$(readelf -h "$f" 2>/dev/null | awk -F: '/Machine:/{gsub(/^[ \t]+/,"",$2); print $2; exit}')"
    if [ -z "$machine" ]; then
        echo "termuxpkgs: error: no se pudo leer ELF Machine de $f" >&2
        return 1
    fi
    case "$machine" in
        *"$expected"*) return 0 ;;
    esac
    echo "termuxpkgs: error: ELF de arquitectura '$machine' no corresponde a '$system' en $f" >&2
    return 1
}

termuxpkgs_elf_is_runnable() {
    local f="$1"
    if command -v readelf >/dev/null 2>&1; then
        readelf -h "$f" 2>/dev/null | grep -qE 'Type:[[:space:]]+(EXEC|DYN)'
    else
        return 0
    fi
}

termuxpkgs_patch_interpreter_ok() {
    local interp="$1"
    case "$interp" in
        /*) ;;
        *) return 1 ;;
    esac
    case "$interp" in
        *ld-linux*|*ld-musl*|/lib/*|/lib64/*|/usr/lib/*|/usr/lib64/*)
            return 1
            ;;
    esac
    return 0
}

unpack_one() {
    local archive="$1"
    if [ -d "$archive" ]; then
        cp -a "$archive"/. .
        # Los directorios del store Nix son 0555: cp -a sobre "." aplicaría
        # ese modo al directorio de build (y dejaría el cwd sin escritura,
        # rompiendo make/clang/TMPDIR). Se restaura escritura del usuario.
        chmod -R u+w .
        sourceRoot="."
        return 0
    fi
    case "$archive" in
        *.zip)
            echo "termuxpkgs: fuente .zip no soportada por unpackPhase (falta unzip en el catálogo mínimo); define unpackPhase" >&2
            return 1
            ;;
        *)
            tar -xf "$archive"
            # por si el archivo trae modos de solo lectura (store Nix)
            chmod -R u+w .
            ;;
    esac
    local -a entries
    shopt -s nullglob
    entries=(*)
    shopt -u nullglob
    if [ "${#entries[@]}" -eq 1 ] && [ -d "${entries[0]}" ]; then
        sourceRoot="${entries[0]}"
    else
        sourceRoot="."
    fi
}

unpackPhase() {
    runHook preUnpack
    if [ -n "${termuxpkgs_custom_unpackPhase:-}" ]; then
        eval "$termuxpkgs_custom_unpackPhase"
        runHook postUnpack
        return
    fi
    if [ "${dontUnpack:-}" = "1" ]; then
        runHook postUnpack
        return
    fi
    local src_arg="${src:-}"
    local srcs_arg="${srcs:-}"
    local unpacked=0
    sourceRoot="."
    if [ -n "$srcs_arg" ]; then
        local one
        for one in $srcs_arg; do
            unpack_one "$one"
            unpacked=1
        done
    elif [ -n "$src_arg" ]; then
        unpack_one "$src_arg"
        unpacked=1
    fi
    if [ "$unpacked" = "0" ]; then
        echo "termuxpkgs: sin src/srcs y dontUnpack != 1; unpackPhase omitido" >&2
        sourceRoot="."
    fi
    if [ -n "${sourceRoot:-}" ] && [ "$sourceRoot" != "." ]; then
        cd "$sourceRoot"
    fi
    runHook postUnpack
}

patchPhase() {
    runHook prePatch
    if [ -n "${termuxpkgs_custom_patchPhase:-}" ]; then
        eval "$termuxpkgs_custom_patchPhase"
        runHook postPatch
        return
    fi
    if [ "${dontPatch:-}" != "1" ]; then
        local p
        for p in ${patches:-}; do
            echo "termuxpkgs: aplicando parche $p" >&2
            patch -p1 < "$p"
        done
    fi
    runHook postPatch
}

configurePhase() {
    runHook preConfigure
    if [ -n "${termuxpkgs_custom_configurePhase:-}" ]; then
        eval "$termuxpkgs_custom_configurePhase"
        runHook postConfigure
        return
    fi
    termuxpkgs_build_system="make"
    termuxpkgs_build_dir="."
    if [ "${dontConfigure:-}" != "1" ]; then
        if [ -f ./configure ]; then
            # Se invoca con bash del store: el shebang #!/bin/sh no existe en
            # Android y termux-exec no está garantizado en builds Nix.
            bash ./configure --prefix="${out:?termuxpkgs: falta \$out}" ${configureFlags:-}
        elif [ -f CMakeLists.txt ]; then
            termuxpkgs_build_system="cmake"
            termuxpkgs_build_dir="build"
            if ! command -v cmake >/dev/null 2>&1; then
                echo "termuxpkgs: CMakeLists.txt detectado pero 'cmake' no está en PATH; añade cmake a nativeBuildInputs" >&2
                return 1
            fi
            if command -v ninja >/dev/null 2>&1; then
                cmake -S . -B "$termuxpkgs_build_dir" -G Ninja \
                    -DCMAKE_INSTALL_PREFIX="${out:?termuxpkgs: falta \$out}" ${cmakeFlags:-}
            else
                cmake -S . -B "$termuxpkgs_build_dir" \
                    -DCMAKE_INSTALL_PREFIX="${out:?termuxpkgs: falta \$out}" ${cmakeFlags:-}
            fi
        elif [ -f meson.build ]; then
            termuxpkgs_build_system="meson"
            termuxpkgs_build_dir="build"
            if ! command -v meson >/dev/null 2>&1; then
                echo "termuxpkgs: meson.build detectado pero 'meson' no está en PATH; añade meson a nativeBuildInputs" >&2
                return 1
            fi
            meson setup "$termuxpkgs_build_dir" \
                --prefix="${out:?termuxpkgs: falta \$out}" --libdir=lib ${mesonFlags:-}
        else
            echo "termuxpkgs: sin ./configure/CMakeLists.txt/meson.build; configurePhase omitido" >&2
        fi
    fi
    runHook postConfigure
}

buildPhase() {
    runHook preBuild
    if [ -n "${termuxpkgs_custom_buildPhase:-}" ]; then
        eval "$termuxpkgs_custom_buildPhase"
        runHook postBuild
        return
    fi
    if [ "${dontBuild:-}" != "1" ]; then
        local jobs="${NIX_BUILD_CORES:-1}"
        case "$jobs" in ''|*[!0-9]*) jobs=1 ;; esac
        [ "$jobs" -ge 1 ] || jobs=1
        case "${termuxpkgs_build_system:-make}" in
            cmake)
                if command -v cmake >/dev/null 2>&1; then
                    cmake --build "${termuxpkgs_build_dir:-build}" --parallel "$jobs"
                else
                    echo "termuxpkgs: buildPhase cmake sin 'cmake' en PATH" >&2
                    return 1
                fi
                ;;
            meson)
                if command -v ninja >/dev/null 2>&1; then
                    ninja -C "${termuxpkgs_build_dir:-build}"
                elif command -v meson >/dev/null 2>&1; then
                    meson compile -C "${termuxpkgs_build_dir:-build}"
                else
                    echo "termuxpkgs: buildPhase meson sin ninja/meson en PATH" >&2
                    return 1
                fi
                ;;
            *)
                if termuxpkgs_have_makefile; then
                    termuxpkgs_make
                else
                    echo "termuxpkgs: sin Makefile; buildPhase omitido (define buildPhase si aplica)" >&2
                fi
                ;;
        esac
    fi
    runHook postBuild
}

installPhase() {
    termuxpkgs_make_output_dirs
    runHook preInstall
    if [ -n "${termuxpkgs_custom_installPhase:-}" ]; then
        eval "$termuxpkgs_custom_installPhase"
        runHook postInstall
        return
    fi
    if [ "${dontInstall:-}" != "1" ]; then
        termuxpkgs_make_output_dirs
        case "${termuxpkgs_build_system:-make}" in
            cmake)
                if command -v cmake >/dev/null 2>&1; then
                    cmake --install "${termuxpkgs_build_dir:-build}"
                else
                    echo "termuxpkgs: installPhase cmake sin 'cmake' en PATH" >&2
                    return 1
                fi
                ;;
            meson)
                if command -v ninja >/dev/null 2>&1; then
                    ninja -C "${termuxpkgs_build_dir:-build}" install
                elif command -v meson >/dev/null 2>&1; then
                    meson install -C "${termuxpkgs_build_dir:-build}"
                else
                    echo "termuxpkgs: installPhase meson sin ninja/meson en PATH" >&2
                    return 1
                fi
                ;;
            *)
                if termuxpkgs_have_makefile; then
                    local make_shell
                    make_shell="$(command -v bash || true)"
                    [ -n "$make_shell" ] || {
                        echo "termuxpkgs: bash no está en PATH para SHELL de make install" >&2
                        return 1
                    }
                    make SHELL="$make_shell" install ${installFlags:-}
                else
                    mkdir -p "${out:?termuxpkgs: falta \$out}"
                fi
                ;;
        esac
    fi
    runHook postInstall
}

fixupPhase() {
    runHook preFixup
    if [ -n "${termuxpkgs_custom_fixupPhase:-}" ]; then
        eval "$termuxpkgs_custom_fixupPhase"
        runHook postFixup
        return
    fi
    if [ "${dontFixup:-}" != "1" ]; then
        termuxpkgs_make_output_dirs
        local o path
        for o in ${termuxpkgs_outputs:-out}; do
            eval "path=\${$o-}"
            [ -n "$path" ] || continue
            [ -d "$path" ] || continue
            if [ "${dontPatchShebang:-}" != "1" ]; then
                patchShebangs "$path"
            fi
            if [ -n "${TERMUXPKGS_SYSTEM:-}" ] && command -v readelf >/dev/null 2>&1; then
                while IFS= read -r -d '' f; do
                    if is_elf "$f"; then
                        termuxpkgs_elf_machine_ok "$f" || return 1
                    fi
                done < <(find "$path" -type f -print0)
            fi
            if [ "${dontStrip:-}" != "1" ] && command -v strip >/dev/null 2>&1; then
                while IFS= read -r -d '' f; do
                    if is_elf "$f"; then
                        if termuxpkgs_elf_is_runnable "$f"; then
                            strip --strip-unneeded "$f" 2>/dev/null ||
                                echo "termuxpkgs: aviso: strip falló en $f" >&2
                        fi
                    fi
                done < <(find "$path" -type f -print0)
            fi
            if [ "${dontPatchELF:-}" != "1" ] && command -v patchelf >/dev/null 2>&1; then
                if [ -n "${termuxpkgs_rpath:-}" ] || [ -n "${termuxpkgs_interpreter:-}" ]; then
                    if [ -n "${termuxpkgs_interpreter:-}" ] &&
                        ! termuxpkgs_patch_interpreter_ok "${termuxpkgs_interpreter}"; then
                        echo "termuxpkgs: error: intérprete ELF no Android/Bionic: ${termuxpkgs_interpreter}" >&2
                        return 1
                    fi
                    while IFS= read -r -d '' f; do
                        if is_elf "$f"; then
                            termuxpkgs_elf_is_runnable "$f" || continue
                            if [ -n "${termuxpkgs_rpath:-}" ]; then
                                if ! patchelf --set-rpath "${termuxpkgs_rpath}" "$f" 2>/dev/null; then
                                    echo "termuxpkgs: error: patchelf --set-rpath falló en $f" >&2
                                    return 1
                                fi
                            fi
                            if [ -n "${termuxpkgs_interpreter:-}" ] &&
                                patchelf --print-interpreter "$f" >/dev/null 2>&1; then
                                if ! patchelf --set-interpreter "${termuxpkgs_interpreter}" "$f" 2>/dev/null; then
                                    echo "termuxpkgs: error: patchelf --set-interpreter falló en $f" >&2
                                    return 1
                                fi
                            fi
                        fi
                    done < <(find "$path" -type f -print0)
                fi
            fi
        done
    fi
    runHook postFixup
}

genericBuild() {
    local phase
    for phase in $termuxpkgs_phases; do
        if declare -F "$phase" >/dev/null 2>&1; then
            "$phase"
        else
            echo "termuxpkgs: fase desconocida '$phase'" >&2
            exit 1
        fi
    done
    runHook postPhases
}

genericBuild
