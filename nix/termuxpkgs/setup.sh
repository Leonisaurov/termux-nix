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
    make_shell="$(command -v bash)"
    case "$jobs" in ''|*[!0-9]*) jobs=1 ;; esac
    [ "$jobs" -ge 1 ] || jobs=1
    # GNU make >=4.4 crea un FIFO jobserver en el directorio de build; en
    # Android app data mkfifo puede ser denegado. Con --jobserver-style=pipe
    # (si existe) se usa pipe; si no, se serializa. NUNCA se pasa -j1.
    if [ "$jobs" -gt 1 ]; then
        if make --help 2>/dev/null | grep -q -- '--jobserver-style'; then
            make SHELL="${make_shell:-/bin/sh}" -j"$jobs" \
                --jobserver-style=pipe ${makeFlags:-} "$@"
        else
            make SHELL="${make_shell:-/bin/sh}" ${makeFlags:-} "$@"
        fi
    else
        make SHELL="${make_shell:-/bin/sh}" ${makeFlags:-} "$@"
    fi
}

is_elf() {
    local magic
    magic="$(od -An -tx1 -N4 "$1" 2>/dev/null | tr -d ' \n')"
    [ "$magic" = "7f454c46" ]
}

patchShebangs() {
    local root="$1"
    local bash_path
    bash_path="$(command -v bash)"
    [ -n "$bash_path" ] || return 0
    [ -d "$root" ] || return 0
    find "$root" -type f -perm -u+x -print0 |
    while IFS= read -r -d '' f; do
        local first=""
        IFS= read -r first < "$f" || continue
        case "$first" in
            '#!'*'/bin/sh'*|'#!'*'/bin/bash'*|'#!'*'/usr/bin/env sh'*|'#!'*'/usr/bin/env bash'*|'#! /bin/sh'*|'#! /bin/bash'*|'#! /usr/bin/env sh'*|'#! /usr/bin/env bash'*)
                sed -i "1s|^#!.*|#!${bash_path}|" "$f"
                ;;
        esac
    done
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
    if [ "${dontConfigure:-}" != "1" ]; then
        if [ -f ./configure ]; then
            # Se invoca con bash del store: el shebang #!/bin/sh no existe en
            # Android y termux-exec no está garantizado en builds Nix.
            bash ./configure --prefix="${out:?termuxpkgs: falta \$out}" ${configureFlags:-}
        elif [ -f CMakeLists.txt ]; then
            echo "termuxpkgs: CMakeLists.txt detectado; configurePhase mínimo no invoca cmake (define configurePhase/buildPhase)" >&2
        else
            echo "termuxpkgs: sin ./configure; configurePhase omitido" >&2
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
        if termuxpkgs_have_makefile; then
            termuxpkgs_make
        else
            echo "termuxpkgs: sin Makefile; buildPhase omitido (define buildPhase si aplica)" >&2
        fi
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
        if termuxpkgs_have_makefile; then
            local make_shell
            make_shell="$(command -v bash)"
            make SHELL="${make_shell:-/bin/sh}" install ${installFlags:-}
        else
            mkdir -p "${out:?termuxpkgs: falta \$out}"
        fi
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
            if [ "${dontStrip:-}" != "1" ] && command -v strip >/dev/null 2>&1; then
                find "$path" -type f -perm -u+x -print0 |
                while IFS= read -r -d '' f; do
                    if is_elf "$f"; then
                        strip --strip-unneeded "$f" 2>/dev/null ||
                            echo "termuxpkgs: aviso: strip falló en $f" >&2
                    fi
                done
            fi
            if [ "${dontPatchELF:-}" != "1" ] && command -v patchelf >/dev/null 2>&1; then
                if [ -n "${termuxpkgs_rpath:-}" ] || [ -n "${termuxpkgs_interpreter:-}" ]; then
                    find "$path" -type f -perm -u+x -print0 |
                    while IFS= read -r -d '' f; do
                        if is_elf "$f"; then
                            if [ -n "${termuxpkgs_rpath:-}" ]; then
                                patchelf --set-rpath "${termuxpkgs_rpath}" "$f" 2>/dev/null ||
                                    echo "termuxpkgs: aviso: patchelf rpath falló en $f" >&2
                            fi
                            if [ -n "${termuxpkgs_interpreter:-}" ]; then
                                patchelf --set-interpreter "${termuxpkgs_interpreter}" "$f" 2>/dev/null ||
                                    echo "termuxpkgs: aviso: patchelf interpreter falló en $f" >&2
                            fi
                        fi
                    done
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
