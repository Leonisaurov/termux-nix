#!/data/data/com.termux/files/usr/bin/bash
# Validación de nivel 2 (M13) en un AVD desechable: instalación NORMAL de
# Termux-Nix con el mecanismo real del bootstrap (prepare + install --swap, sin
# ajustes exclusivos de test) y matriz funcional de aceptación sobre el prefijo
# nuevo.
#
# Se ejecuta como el uid de la app (run-as com.termux), normalmente:
#   adb shell run-as com.termux files/usr/bin/env \
#     HOME=/data/data/com.termux/files/home \
#     PREFIX=/data/data/com.termux/files/usr \
#     RELEASE_TAG=m12 \
#     files/usr/bin/bash files/home/android-full.sh
#
# Fases:
#   A. Termux base: mirror oficial, pkg update, curl/openssl si faltan; descarga
#      del Release el script termux-nix-bootstrap, el tar, .sha256, .json y
#      .json.sig; ejecuta prepare --artifact URL --manifest URL (firma remota) e
#      install --swap --yes.
#   B. Prefijo nuevo (sesión normal de login): bash, nix, pkg, perfil por
#      defecto compartido, PATH de login y profile.d/zz-termux-nix.sh, registro
#      termux.
#   C. Matriz pkg <-> nix profile (tabla de aceptación M13).
#
# Uso: android-full.sh [--install-only] [--post-swap] [--phase-c]
#   --install-only  solo fase A + verificación mínima (lo usa android-bench.sh)
#   --post-swap / --phase-c son internos (re-exec tras el swap y sesión login).
#
# Variables de entorno:
#   RELEASE_TAG        release del bootstrap (default m12)
#   RELEASE_REPO       owner/repo del Release (default Leonisaurov/termux-nix)
#   BOOTSTRAP_URL      URL o fichero bootstrap-<arch>.tar.gz (default Release)
#   BOOTSTRAP_MANIFEST URL o fichero del manifiesto .json (default <artifact>.json)
#   BOOTSTRAP_SHA256   sha256 esperado (opcional; si no, se lee del .sha256)
#   BOOTSTRAP_SCRIPT   ruta local de termux-nix-bootstrap (opcional)
#   INTERRUPT_DELAY    segundos antes del SIGKILL (default 3)
#
# Formato: PASS/FAIL/SKIP por comprobación, "RESULTADO: FAILS=N" al final y
# exit code = FAILS. Sin set -e para poder contar todos los fallos.

INSTALL_ONLY=0
POST_SWAP=0
PHASE_C=0
usage() {
    sed -n '2,35p' "$0" | sed 's/^# \{0,1\}//'
}
for arg in "$@"; do
    case "$arg" in
        --install-only) INSTALL_ONLY=1 ;;
        --post-swap) POST_SWAP=1 ;;
        --phase-c) PHASE_C=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "argumento desconocido: $arg" >&2; exit 2 ;;
    esac
done

FAIL=${INITIAL_FAIL:-0}
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP: %s\n' "$1"; }
finish() { printf 'RESULTADO: FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
export HOME="$TERMUX_HOME"
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export PREFIX

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in
    /*) ;;
    *) SELF="$(pwd)/$SELF" ;;
esac

# En una sesión normal de login (fase C) PATH/TMPDIR vienen de Termux y del
# perfil; no los pisamos. En las fases A/B solo damos lo mínimo que run-as no
# trae (PATH/TMPDIR de Termux, igual que ci/termux-prepare.sh).
if [ "$PHASE_C" -eq 0 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$TMPDIR" 2>/dev/null || true
fi

prepare_base_termux() {
    echo "== Fase A: Termux base (mirror oficial, pkg update y herramientas)"
    # Los mirrors aleatorios de Termux sufren desincronización (medido en CI):
    # se fija el oficial, como hace ci/termux-prepare.sh.
    mkdir -p "$PREFIX/etc/apt" 2>/dev/null || true
    printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
        > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
    # termux-tools puede re-seleccionar un mirror aleatorio (algunos devuelven
    # 404 en Packages): con NO_MIRROR_SELECT se respeta el mirror oficial.
    export TERMUX_PKG_NO_MIRROR_SELECT=1

    local attempt=1 updated=0
    while [ "$attempt" -le 3 ]; do
        echo "-- base Termux: pkg update (intento $attempt)"
        if yes | timeout 600 pkg update; then
            updated=1
            break
        fi
        attempt=$((attempt + 1))
        sleep 10
    done
    if [ "$updated" -eq 1 ]; then
        ok "base Termux: pkg update"
    else
        bad "base Termux: pkg update"
        return 1
    fi

    local missing=()
    command -v curl >/dev/null 2>&1 || missing+=(curl)
    if ! command -v openssl >/dev/null 2>&1; then
        # Termux separa la librería (openssl) de la CLI (openssl-tool): el
        # bootstrap usa `openssl pkeyutl` para verificar el manifiesto firmado.
        missing+=(openssl-tool openssl)
    fi
    [ -e "$PREFIX/lib/libsqlite3.so" ] || missing+=(libsqlite)
    if [ "${#missing[@]}" -gt 0 ]; then
        echo "-- base Termux: apt-get install ${missing[*]}"
        # dpkg abre un prompt de conffile para openssl.cnf: sin
        # DEBIAN_FRONTEND=noninteractive y stdin cerrado falla (medido en CI).
        if DEBIAN_FRONTEND=noninteractive timeout 900 apt-get -y \
                -o Dpkg::Options::="--force-confold" install "${missing[@]}" \
                < /dev/null; then
            ok "base Termux: instalados ${missing[*]}"
        else
            bad "base Termux: apt-get install ${missing[*]}"
            return 1
        fi
    else
        ok "base Termux: curl/openssl/libsqlite3 ya presentes"
    fi

    if command -v curl >/dev/null 2>&1 && command -v openssl >/dev/null 2>&1; then
        ok "base Termux: curl y openssl disponibles"
    else
        bad "base Termux: falta curl u openssl"
        return 1
    fi
    return 0
}

phase_a_install() {
    prepare_base_termux || return 1

    local repo=${RELEASE_REPO:-${GITHUB_REPOSITORY:-Leonisaurov/termux-nix}}
    local tag=${RELEASE_TAG:-m13}
    local base="https://github.com/$repo/releases/download/$tag"
    local arch
    arch=$(uname -m)
    local tarname="bootstrap-$arch.tar.gz"
    local artifact_input=${BOOTSTRAP_URL:-}
    local artifact_url=${artifact_input:-$base/$tarname}
    local manifest_url=${BOOTSTRAP_MANIFEST:-${artifact_url}.json}
    local sha_expected=${BOOTSTRAP_SHA256:-}
    local dl="$HOME/nix-bootstrap-download"
    mkdir -p "$dl"

    local script
    if [ -n "${BOOTSTRAP_SCRIPT:-}" ] && [ -f "${BOOTSTRAP_SCRIPT}" ]; then
        script=$BOOTSTRAP_SCRIPT
        ok "bootstrap script local: $script"
    else
        script="$dl/termux-nix-bootstrap"
        echo "-- descargando $base/termux-nix-bootstrap"
        if curl -fsSL --retry 3 --connect-timeout 15 -o "$script" \
                "$base/termux-nix-bootstrap"; then
            chmod 755 "$script"
            ok "descarga termux-nix-bootstrap ($tag)"
        else
            bad "descarga termux-nix-bootstrap ($base/termux-nix-bootstrap)"
            return 1
        fi
    fi

    local artifact_for_prepare manifest_for_prepare
    case "$artifact_url" in
        http://*|https://*)
            echo "-- descargando $artifact_url"
            if curl -fsSL --retry 3 --connect-timeout 15 \
                    -o "$dl/$tarname" "$artifact_url"; then
                ok "descarga bootstrap tar ($tarname)"
            else
                bad "descarga bootstrap tar ($artifact_url)"
                return 1
            fi
            local want=''
            if curl -fsSL --retry 3 --connect-timeout 15 \
                    -o "$dl/$tarname.sha256" "${artifact_url}.sha256"; then
                want=$(awk '{print $1; exit}' "$dl/$tarname.sha256")
                ok "descarga bootstrap .sha256"
            else
                if [ -z "$sha_expected" ]; then
                    bad "descarga bootstrap .sha256 (${artifact_url}.sha256)"
                    return 1
                fi
                echo "AVISO: sin .sha256 remoto; se usa BOOTSTRAP_SHA256"
            fi
            if [ -n "$sha_expected" ] && [ -n "$want" ] \
                    && [ "$sha_expected" != "$want" ]; then
                bad "BOOTSTRAP_SHA256 ($sha_expected) difiere del .sha256 ($want)"
                return 1
            fi
            local check_sha=${sha_expected:-$want}
            if [ -z "$check_sha" ]; then
                bad "sin sha256 para verificar el bootstrap"
                return 1
            fi
            local got
            got=$(sha256sum "$dl/$tarname" | awk '{print $1}')
            if [ "$got" = "$check_sha" ]; then
                ok "sha256 del bootstrap verificado ($got)"
            else
                bad "sha256 del bootstrap no coincide (esperado $check_sha, real $got)"
                return 1
            fi
            echo "-- descargando manifiesto $manifest_url y su firma"
            if curl -fsSL --retry 3 --connect-timeout 15 \
                    -o "$dl/$tarname.json" "$manifest_url"; then
                ok "descarga manifiesto .json"
            else
                bad "descarga manifiesto ($manifest_url)"
                return 1
            fi
            if curl -fsSL --retry 3 --connect-timeout 15 \
                    -o "$dl/$tarname.json.sig" "${manifest_url}.sig"; then
                ok "descarga manifiesto .json.sig"
            else
                bad "descarga firma del manifiesto (${manifest_url}.sig)"
                return 1
            fi
            # Flujo normal del usuario: prepare con URL y manifiesto remotos
            # (el bootstrap verifica la firma del manifiesto con la clave de
            # metadatos embarcada y el sha256 que declara).
            artifact_for_prepare=$artifact_url
            manifest_for_prepare=$manifest_url
            ;;
        *)
            if [ ! -f "$artifact_url" ]; then
                bad "no existe el artefacto local: $artifact_url"
                return 1
            fi
            if [ ! -f "$manifest_url" ]; then
                bad "no existe el manifiesto local: $manifest_url"
                return 1
            fi
            if [ ! -f "${manifest_url}.sig" ]; then
                bad "falta la firma del manifiesto local: ${manifest_url}.sig"
                return 1
            fi
            if [ -n "$sha_expected" ]; then
                local got_local
                got_local=$(sha256sum "$artifact_url" | awk '{print $1}')
                if [ "$got_local" = "$sha_expected" ]; then
                    ok "sha256 local verificado ($got_local)"
                else
                    bad "sha256 local no coincide (esperado $sha_expected, real $got_local)"
                    return 1
                fi
            fi
            artifact_for_prepare=$artifact_url
            manifest_for_prepare=$manifest_url
            ;;
    esac

    echo "== termux-nix-bootstrap prepare --artifact $artifact_for_prepare --manifest $manifest_for_prepare"
    if timeout 1500 "$script" prepare --artifact "$artifact_for_prepare" \
            --manifest "$manifest_for_prepare"; then
        ok "bootstrap prepare (firma y sha256 verificados)"
    else
        bad "bootstrap prepare (rc=$?)"
        return 1
    fi

    echo "== termux-nix-bootstrap install --swap --yes"
    if timeout 600 "$script" install --swap --yes; then
        ok "bootstrap install --swap --yes"
    else
        bad "bootstrap install --swap --yes (rc=$?)"
        return 1
    fi
    return 0
}

login_exec() { # timeout command-string
    local t=$1
    timeout "$t" env -i \
        HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        "$PREFIX/bin/bash" -l -c "$2"
}

profile_has() { # pattern [profile]
    local pat=$1 prof=${2:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, sys
pat = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for name, el in data.get("elements", {}).items():
    paths = el.get("storePaths", []) or []
    if pat in name or any(pat in p.rsplit("/", 1)[-1] for p in paths):
        sys.exit(0)
sys.exit(1)
' "$pat"
}

phase_b_checks() {
    echo "== Fase B: prefijo nuevo y sesión normal (uid=$(id -u 2>/dev/null) arch=$(uname -m))"

    if [ -x "$PREFIX/bin/bash" ] \
            && [ "$(login_exec 60 'printf %s bash-ok' 2>/dev/null)" = "bash-ok" ]; then
        ok "bin/bash ejecuta en shell de login"
    else
        bad "bin/bash no ejecuta en shell de login"
    fi

    local out
    out=$(login_exec 60 'nix --version' 2>&1)
    if printf '%s' "$out" | grep -q 'nix (Nix)'; then
        ok "nix --version en login shell ($(printf '%s' "$out" | head -n1))"
    else
        bad "nix --version en login shell ('$out')"
    fi

    if [ -x "$PREFIX/bin/pkg" ]; then
        local pkgpath
        pkgpath=$(login_exec 60 'command -v pkg' 2>/dev/null)
        if [ "$pkgpath" = "$PREFIX/bin/pkg" ]; then
            ok "login shell resuelve pkg al shim de $PREFIX/bin/pkg"
        else
            bad "login shell pkg -> '${pkgpath:-vacío}' (esperado $PREFIX/bin/pkg)"
        fi
        if login_exec 60 'pkg help >/dev/null 2>&1' >/dev/null 2>&1; then
            ok "pkg help"
        else
            bad "pkg help"
        fi
    else
        bad "bin/pkg ausente en el prefijo nuevo"
    fi

    local def_link="$PREFIX/nix/var/nix/profiles/default"
    local def_real='' prof_ok=0 detail=''
    def_real=$(readlink -f "$def_link" 2>/dev/null || true)
    if [ -L "$HOME/.nix-profile" ]; then
        local nixprof_real
        nixprof_real=$(readlink -f "$HOME/.nix-profile" 2>/dev/null || true)
        if [ -n "$def_real" ] && [ "$nixprof_real" = "$def_real" ]; then
            prof_ok=1
            detail="\$HOME/.nix-profile -> $def_link"
        fi
    fi
    if [ "$prof_ok" -eq 0 ]; then
        local j1 j2
        j1=$(login_exec 60 'nix profile list --json' 2>/dev/null || true)
        j2=$(login_exec 60 "nix profile list --profile '$def_link' --json" 2>/dev/null || true)
        if [ -n "$j1" ] && [ "$j1" = "$j2" ]; then
            prof_ok=1
            detail="nix profile list --json coincide con --profile $def_link"
        fi
    fi
    if [ "$prof_ok" -eq 1 ]; then
        ok "perfil por defecto compartido ($detail)"
    else
        bad "perfil por defecto: \$HOME/.nix-profile no apunta a '$def_real' y nix profile list no coincide con '$def_link'"
    fi

    local lp first
    lp=$(login_exec 60 'printf %s "$PATH"' 2>/dev/null || true)
    first=${lp%%:*}
    if [ "$first" = "$PREFIX/bin" ]; then
        ok "PATH de login shell empieza con $PREFIX/bin"
    else
        bad "PATH de login shell no empieza con $PREFIX/bin: '$lp'"
    fi
    case ":$lp:" in
        *":$HOME/.nix-profile/bin:"*|*":$PREFIX/nix/var/nix/profiles/default/bin:"*)
            bad "PATH de login shell conserva directorios del perfil de Nix: '$lp'" ;;
        *)
            ok "PATH de login shell sin directorios del perfil de Nix" ;;
    esac

    local hook="$PREFIX/etc/profile.d/zz-termux-nix.sh"
    if [ -f "$hook" ]; then
        local hpath hgood=0
        hpath=$(env -i HOME="$HOME" PREFIX="$PREFIX" \
            PATH="$HOME/.nix-profile/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin" \
            "$PREFIX/bin/bash" -c '. "$1"; printf %s "$PATH"' bash "$hook" 2>/dev/null || true)
        case "$hpath" in
            "$PREFIX/bin"|"$PREFIX/bin:"*) hgood=1 ;;
        esac
        case ":$hpath:" in
            *".nix-profile"*|*"/nix/var/nix/profiles/"*) hgood=0 ;;
        esac
        if [ "$hgood" -eq 1 ]; then
            ok "profile.d/zz-termux-nix.sh deja \$PREFIX/bin delante"
        else
            bad "profile.d/zz-termux-nix.sh no normaliza PATH ('$hpath')"
        fi
    else
        bad "falta $hook"
    fi

    local search_json="$HOME/android-full-search.json"
    local search_err="$HOME/android-full-search.err"
    if login_exec 180 'nix search --json termux hello' \
            > "$search_json" 2> "$search_err"; then
        if python3 - "$search_json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not any("hello" in k for k in data):
    sys.exit(1)
PY
        then
            ok "registro termux resuelve (nix search termux hello)"
        else
            bad "nix search termux hello sin resultados de hello"
        fi
    else
        bad "nix search termux hello"
        tail -n 5 "$search_err" 2>/dev/null || true
    fi
}

run_expect() { # desc timeout command...
    local desc=$1 t=$2
    shift 2
    echo "== $desc"
    timeout "$t" "$@"
    local rc=$?
    if [ "$rc" -eq 0 ]; then
        ok "$desc"
    else
        bad "$desc (rc=$rc)"
    fi
    return "$rc"
}

expect_out() { # desc pattern timeout command...
    local desc=$1 pat=$2 t=$3
    shift 3
    local out rc
    out=$(timeout "$t" "$@" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -qF -- "$pat"; then
        ok "$desc"
        printf '%s\n' "$out" | head -n 2
    else
        bad "$desc (rc=$rc, se esperaba '$pat')"
        printf '%s\n' "$out" | tail -n 20
    fi
}

expect_exact() { # desc expected timeout command...
    local desc=$1 want=$2 t=$3
    shift 3
    local out rc
    out=$(timeout "$t" "$@" 2>&1)
    rc=$?
    out=$(printf '%s' "$out" | tr -d '\r')
    local trimmed
    trimmed=${out%$'\n'}
    if [ "$rc" -eq 0 ] && [ "$trimmed" = "$want" ]; then
        ok "$desc"
    else
        bad "$desc (rc=$rc, se esperaba '$want', salida '$trimmed')"
    fi
}

pkg_has() { # name
    timeout 60 pkg list-installed 2>/dev/null \
        | grep -Eq "(^|[[:space:]])$1(-|$)"
}

path_present() { # path
    [ -e "$1" ] || [ -L "$1" ]
}

phase_c_checks() {
    echo "== Fase C: matriz pkg <-> nix profile en sesión normal"
    echo "contexto: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"

    run_expect "pkg update" 600 pkg update

    run_expect "pkg install hello" 1200 pkg install hello
    expect_out "hello ejecuta" "Hello, world!" 60 hello

    if timeout 60 nix profile list > "$HOME/android-full-profile-list.txt" 2>&1; then
        if grep -qi 'hello' "$HOME/android-full-profile-list.txt"; then
            ok "nix profile list (sin --profile) muestra hello"
        else
            bad "nix profile list (sin --profile) no muestra hello"
            head -n 10 "$HOME/android-full-profile-list.txt"
        fi
    else
        bad "nix profile list (sin --profile) falló"
    fi

    if timeout 60 nix profile list --json > "$HOME/android-full-profile.json" 2>/dev/null \
            && python3 - "$HOME/android-full-profile.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not isinstance(data.get("elements"), dict):
    sys.exit(1)
PY
    then
        ok "nix profile list --json válido"
    else
        bad "nix profile list --json inválido"
    fi
    if profile_has '-hello-'; then
        ok "nix profile list --json incluye hello"
    else
        bad "nix profile list --json no incluye hello"
    fi

    # Rollback pkg en transacción limpia (antes de mezclar rollbacks nativos).
    run_expect "pkg remove hello (preparación de pkg rollback)" 600 pkg remove hello
    if pkg_has hello; then
        bad "hello sigue tras pkg remove"
    else
        ok "hello ausente tras pkg remove"
    fi
    run_expect "pkg rollback" 900 pkg rollback
    if profile_has '-hello-' && pkg_has hello; then
        ok "hello vuelve al perfil tras pkg rollback"
    else
        bad "hello no vuelve al perfil tras pkg rollback"
    fi
    expect_out "hello ejecuta tras pkg rollback" "Hello, world!" 60 hello

    run_expect "nix profile add termux#ripgrep" 1200 nix profile add termux#ripgrep
    local rgcmd=''
    if command -v ripgrep >/dev/null 2>&1; then
        rgcmd=ripgrep
    elif command -v rg >/dev/null 2>&1; then
        rgcmd=rg
    fi
    if [ -n "$rgcmd" ]; then
        expect_out "ripgrep ejecuta inmediatamente en la misma sesión ($rgcmd)" \
            "ripgrep" 60 "$rgcmd" --version
    else
        bad "ripgrep no está en PATH tras nix profile add (misma sesión)"
    fi

    if pkg_has ripgrep; then
        ok "pkg list-installed muestra ripgrep"
    else
        bad "pkg list-installed no muestra ripgrep"
    fi

    run_expect "pkg remove ripgrep" 900 pkg remove ripgrep
    if profile_has '-ripgrep-'; then
        bad "ripgrep sigue en nix profile list tras pkg remove"
    else
        ok "ripgrep ausente de nix profile list tras pkg remove"
    fi
    hash -r
    if ! path_present "$PREFIX/bin/rg" && ! path_present "$PREFIX/bin/ripgrep" \
            && ! command -v rg >/dev/null 2>&1 && ! command -v ripgrep >/dev/null 2>&1; then
        ok "rg ausente de PATH tras pkg remove"
    else
        bad "rg sigue en PATH tras pkg remove"
    fi

    # nix profile remove de hello: localizar nombre/path en el manifiesto JSON.
    local sel_file="$HOME/android-full-hello-selectors.txt"
    local nix_rm_log="$HOME/android-full-nix-remove.log"
    : > "$nix_rm_log"
    : > "$sel_file"
    if timeout 60 nix profile list --json > "$HOME/android-full-profile.json" 2>/dev/null; then
        python3 - "$HOME/android-full-profile.json" > "$sel_file" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
cands = []
for name, el in data.get("elements", {}).items():
    paths = el.get("storePaths", []) or []
    bases = [p.rsplit("/", 1)[-1] for p in paths]
    if "hello" in name or any("-hello-" in b for b in bases):
        if name and name not in cands:
            cands.append(name)
        for p, b in zip(paths, bases):
            if "-hello-" in b and p not in cands:
                cands.append(p)
seen = []
for c in cands:
    if c not in seen:
        seen.append(c)
print("\n".join(seen))
PY
    fi
    local removed=0 cand
    if [ -s "$sel_file" ]; then
        while IFS= read -r cand; do
            [ -n "$cand" ] || continue
            if timeout 600 nix profile remove "$cand" >> "$nix_rm_log" 2>&1; then
                echo "nix profile remove: selector usado '$cand'"
                removed=1
                break
            fi
        done < "$sel_file"
    fi
    if [ "$removed" -eq 1 ]; then
        ok "nix profile remove hello"
    else
        bad "nix profile remove hello"
        tail -n 10 "$nix_rm_log"
    fi
    if pkg_has hello; then
        bad "pkg list-installed sigue mostrando hello tras nix profile remove"
    else
        ok "pkg list-installed sin hello tras nix profile remove"
    fi

    run_expect "nix profile rollback" 900 nix profile rollback
    if profile_has '-hello-'; then
        ok "hello vuelve al perfil tras nix profile rollback"
    else
        bad "hello no vuelve al perfil tras nix profile rollback"
    fi
    expect_out "hello ejecuta tras nix profile rollback" "Hello, world!" 60 hello

    run_expect "pkg install nano (paquete con dependencias)" 1200 pkg install nano
    expect_out "nano ejecuta" "GNU nano" 60 nano --version
    if pkg_has nano; then
        ok "pkg list-installed muestra nano"
    else
        bad "pkg list-installed no muestra nano"
    fi
    expect_out "pkg info nano" "nano" 60 pkg info nano
    expect_out "pkg files nano" "bin/nano" 60 pkg files nano

    run_expect "pkg upgrade (no-op)" 600 pkg upgrade
    skip "pkg upgrade con cambio de versión: no hay dos versiones del mismo paquete en el catálogo del AVD (requiere catálogo con dos versiones)"

    run_expect "pkg reinstall hello" 900 pkg reinstall hello
    expect_out "hello ejecuta tras pkg reinstall" "Hello, world!" 60 hello

    # Perfil adicional: no debe tocar el perfil principal ni $PREFIX.
    local main_relink_before main_json_before hello_link_before
    local main_relink_after main_json_after hello_link_after
    main_relink_before=$(readlink "$PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
    main_json_before=$(timeout 60 nix profile list --profile "$PREFIX/nix/var/nix/profiles/default" --json 2>/dev/null | sha256sum | awk '{print $1}')
    hello_link_before=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    run_expect "nix profile add --profile \$HOME/alt-profile termux#hello" 1200 \
        nix profile add --profile "$HOME/alt-profile" termux#hello
    if profile_has '-hello-' "$HOME/alt-profile"; then
        ok "perfil adicional contiene hello"
    else
        bad "perfil adicional sin hello"
    fi
    expect_out "hello del perfil adicional ejecuta" "Hello, world!" 60 "$HOME/alt-profile/bin/hello"
    main_relink_after=$(readlink "$PREFIX/nix/var/nix/profiles/default" 2>/dev/null || true)
    main_json_after=$(timeout 60 nix profile list --profile "$PREFIX/nix/var/nix/profiles/default" --json 2>/dev/null | sha256sum | awk '{print $1}')
    hello_link_after=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    if [ "$main_relink_before" = "$main_relink_after" ] \
            && [ "$main_json_before" = "$main_json_after" ] \
            && [ "$hello_link_before" = "$hello_link_after" ]; then
        ok "perfil adicional no altera el perfil principal ni \$PREFIX"
    else
        bad "perfil adicional alteró el perfil principal/\$PREFIX"
    fi

    expect_out "nix shell termux#hello --command hello" "Hello, world!" 300 \
        nix shell termux#hello --command hello
    expect_out "nix run termux#hello" "Hello, world!" 300 nix run termux#hello
    expect_out "nix search termux python" "python" 180 nix search termux python
    expect_out "nix eval (1+1=2)" "2" 60 nix eval --expr '1+1'

    local repl_out repl_rc
    repl_out=$(printf '1+41\n' | timeout 120 nix repl 2>&1)
    repl_rc=$?
    if [ "$repl_rc" -eq 0 ] && printf '%s' "$repl_out" | grep -q '42'; then
        ok "nix repl no interactivo (1+41 -> 42)"
    else
        bad "nix repl no interactivo (rc=$repl_rc)"
        printf '%s\n' "$repl_out" | tail -n 10
    fi

    local hello_store_before hello_store_dir
    hello_store_before=$(readlink -f "$PREFIX/bin/hello" 2>/dev/null || true)
    hello_store_dir=''
    if [ -n "$hello_store_before" ]; then
        hello_store_dir=$(dirname "$(dirname "$hello_store_before")")
    fi
    run_expect "nix store gc" 1200 nix store gc
    if [ -n "$hello_store_dir" ] && [ -x "$hello_store_dir/bin/hello" ]; then
        ok "hello raíz conservado tras nix store gc"
    else
        bad "hello borrado por nix store gc"
    fi
    expect_out "hello ejecuta tras nix store gc" "Hello, world!" 60 hello
    expect_out "nano ejecuta tras nix store gc" "GNU nano" 60 nano --version

    local fdir="$HOME/android-full-flake"
    local bash_real sys
    mkdir -p "$fdir"
    bash_real=$(readlink -f "$PREFIX/bin/bash" 2>/dev/null || true)
    [ -n "$bash_real" ] || bash_real="$PREFIX/bin/bash"
    sys="$(uname -m)-android"
    cat > "$fdir/flake.nix" <<EOF
{
  description = "termux-nix trivial flake check";
  outputs = { self }: {
    checks."$sys" = {
      trivial = builtins.derivation {
        name = "termux-nix-trivial-check";
        system = "$sys";
        builder = "$bash_real";
        args = [ "-c" "echo ok > \$out" ];
      };
    };
  };
}
EOF
    run_expect "nix flake check local trivial" 600 nix flake check "path:$fdir"

    # Recuperación tras SIGKILL a mitad de una instalación (lock/journal).
    local ilog="$HOME/android-full-interrupt.log"
    local delay=${INTERRUPT_DELAY:-3}
    : > "$ilog"
    echo "== interrupción: pkg install git con SIGKILL tras ${delay}s"
    local pid interrupted=0 use_setsid=0
    if command -v setsid >/dev/null 2>&1; then
        use_setsid=1
        setsid pkg install git > "$ilog" 2>&1 &
    else
        pkg install git > "$ilog" 2>&1 &
    fi
    pid=$!
    sleep "$delay"
    if kill -0 "$pid" 2>/dev/null; then
        if [ "$use_setsid" -eq 1 ]; then
            kill -9 -- -"$pid" 2>/dev/null || kill -9 "$pid" 2>/dev/null || true
        else
            kill -9 "$pid" 2>/dev/null || true
        fi
        interrupted=1
    fi
    wait "$pid" 2>/dev/null || true
    if [ "$interrupted" -eq 1 ]; then
        ok "pkg install git interrumpido con SIGKILL"
    else
        if command -v git >/dev/null 2>&1; then
            skip "pkg install git terminó antes del SIGKILL (no se pudo probar la recuperación)"
        else
            bad "pkg install git terminó antes de la interrupción con error"
            tail -n 10 "$ilog"
        fi
    fi
    if ! command -v git >/dev/null 2>&1; then
        local git_log="$HOME/android-full-git-retry.log"
        echo "== pkg install git (reintento tras interrupción)"
        if timeout 1500 pkg install git > "$git_log" 2>&1; then
            ok "pkg install git (reintento tras interrupción)"
        else
            local git_rc=$?
            bad "pkg install git (reintento tras interrupción) (rc=$git_rc)"
            tail -n 30 "$git_log" || true
            ls -l "$PREFIX/bin/git" 2>&1 || true
        fi
    fi
    if timeout 300 nix-store --verify --check-contents >/dev/null 2>&1; then
        ok "nix-store --verify --check-contents tras interrupción"
    else
        bad "nix-store --verify --check-contents tras interrupción"
    fi
    if timeout 120 pkg list-installed > "$HOME/android-full-after-interrupt.txt" 2>&1; then
        ok "pkg list-installed legible tras interrupción (estado no roto)"
    else
        bad "pkg list-installed falla tras interrupción"
        tail -n 5 "$HOME/android-full-after-interrupt.txt"
    fi
    expect_out "git ejecuta tras la recuperación" "git version" 60 git --version
}

if [ "$PHASE_C" -eq 1 ]; then
    phase_c_checks
    finish
fi

if [ "$POST_SWAP" -eq 0 ]; then
    if ! phase_a_install; then
        finish
    fi
    export INITIAL_FAIL=$FAIL
    if [ "$INSTALL_ONLY" -eq 1 ]; then
        exec "$PREFIX/bin/bash" "$SELF" --post-swap --install-only
    else
        exec "$PREFIX/bin/bash" "$SELF" --post-swap
    fi
fi

if [ "$INSTALL_ONLY" -eq 1 ]; then
    echo "== verificación mínima tras swap (--install-only)"
    if [ -x "$PREFIX/bin/bash" ] \
            && timeout 60 "$PREFIX/bin/bash" -c 'printf %s bash-ok' 2>/dev/null | grep -qx bash-ok; then
        ok "bin/bash presente y ejecuta"
    else
        bad "bin/bash no ejecuta tras el swap"
    fi
    nix_out=$(timeout 60 nix --version 2>&1)
    if printf '%s' "$nix_out" | grep -q 'nix (Nix)'; then
        ok "nix --version ($(printf '%s' "$nix_out" | head -n1))"
    else
        bad "nix --version tras el swap ('$nix_out')"
    fi
    if [ -x "$PREFIX/bin/pkg" ] && timeout 60 pkg help >/dev/null 2>&1; then
        ok "bin/pkg presente y responde"
    else
        bad "bin/pkg ausente o pkg help falla tras el swap"
    fi
    finish
fi

phase_b_checks
echo "== Fase C: se entra en una sesión de login normal de Termux"
export INITIAL_FAIL=$FAIL
exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
    TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
    PATH="$PREFIX/bin:/system/bin:/system/xbin" INITIAL_FAIL="$FAIL" \
    "$PREFIX/bin/bash" -l "$SELF" --phase-c
