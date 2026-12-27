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
#   D. Consolidación M13: fixture v1/v2, procedencia flake, conffiles del
#      usuario, GC de generaciones y concurrencia pkg + nix profile.
#   E. Perfil compartido por defecto: `nix profile upgrade --all` real (sin
#      --profile) reutilizando los fixtures v1/v2 de D, rollback cruzado,
#      conffiles (3 vías), dependencias, GC e interrupción SIGKILL con
#      recuperación; restaura perfil/$PREFIX/activation/journal/conffiles.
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
    sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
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

copy_local_file() { # src dst (tolera mismo inodo por ruta equivalente)
    if [ -e "$2" ] && [ "$1" -ef "$2" ]; then
        return 0
    fi
    cp -f -- "$1" "$2"
}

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

    local artifact_for_prepare manifest_for_prepare prep_sha=''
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
            # Ya descargados y verificados aquí: pasar los ficheros locales
            # a prepare evita una segunda descarga idéntica dentro del guest.
            # prepare sigue verificando la firma del manifiesto con la clave
            # embarcada y el sha256 (--sha256) antes de extraer.
            artifact_for_prepare="$dl/$tarname"
            manifest_for_prepare="$dl/$tarname.json"
            prep_sha=$check_sha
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
            # Materializar copias locales en $dl (P0 las exige ahí para la
            # reinstalación fresca); prepare trabaja sobre las copias
            # verificadas y no hay descarga duplicada.
            copy_local_file "$artifact_url" "$dl/$tarname" \
                || { bad "no se pudo copiar el artefacto local al HOME"; return 1; }
            copy_local_file "$manifest_url" "$dl/$tarname.json" \
                || { bad "no se pudo copiar el manifiesto local al HOME"; return 1; }
            copy_local_file "${manifest_url}.sig" "$dl/$tarname.json.sig" \
                || { bad "no se pudo copiar la firma local al HOME"; return 1; }
            artifact_for_prepare="$dl/$tarname"
            manifest_for_prepare="$dl/$tarname.json"
            prep_sha=$sha_expected
            ;;
    esac

    echo "== termux-nix-bootstrap prepare --artifact $artifact_for_prepare --manifest $manifest_for_prepare"
    local prep_t=${P0_PREPARE_TIMEOUT:-5400} inst_t=${P0_INSTALL_TIMEOUT:-7200}
    local prep_args=(prepare --artifact "$artifact_for_prepare" --manifest "$manifest_for_prepare")
    [ -z "$prep_sha" ] || prep_args+=(--sha256 "$prep_sha")
    local t0=$SECONDS elapsed rc=0
    timeout "$prep_t" "$script" "${prep_args[@]}" || rc=$?
    elapsed=$((SECONDS - t0))
    if [ "$rc" -eq 0 ]; then
        ok "bootstrap prepare (firma y sha256 verificados, ${elapsed}s)"
    else
        bad "bootstrap prepare (rc=$rc, ${elapsed}s)"
        return 1
    fi

    # Banco Termux Runtime (no Android real): los shims de compatibilidad
    # viven en el prefijo base y no forman parte del bootstrap distribuido.
    # Tras el swap el prefijo nuevo debe conservarlos para ejecutar binarios
    # en el rootfs del laboratorio; en Android real no existen y es no-op.
    local runtime_dest=${PREFIX}-n runtime_lib
    for runtime_lib in libbionic-compat.so libuidshim.so; do
        [ -f "$PREFIX/lib/$runtime_lib" ] || continue
        if [ ! -d "$runtime_dest/lib" ]; then
            bad "prefijo nuevo sin lib/ para conservar $runtime_lib del runtime"
            return 1
        fi
        if [ ! -e "$runtime_dest/lib/$runtime_lib" ]; then
            if ! cp -a "$PREFIX/lib/$runtime_lib" \
                    "$runtime_dest/lib/$runtime_lib"; then
                bad "no se pudo conservar $runtime_lib del runtime en $runtime_dest"
                return 1
            fi
            echo "info: shim de runtime $runtime_lib llevado a $runtime_dest"
        fi
    done

    echo "== termux-nix-bootstrap install --swap --yes"
    t0=$SECONDS; rc=0
    timeout "$inst_t" "$script" install --swap --yes || rc=$?
    elapsed=$((SECONDS - t0))
    if [ "$rc" -eq 0 ]; then
        ok "bootstrap install --swap --yes (${elapsed}s)"
    else
        bad "bootstrap install --swap --yes (rc=$rc, ${elapsed}s)"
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
        NIX_CONFIG="${NIX_CONFIG:-}" \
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

profile_target() { # profile -> directorio de generación resuelto
    local link=$1 target
    while [ -L "$link" ]; do
        target=$(readlink "$link") || return 1
        case "$target" in
            /*) link=$target ;;
            *) link=$(dirname "$link")/$target ;;
        esac
    done
    printf '%s\n' "$link"
}

profile_generation_links() { # [profile] -> basenames de enlaces de generación
    local prof=${1:-$PREFIX/nix/var/nix/profiles/default}
    local dir base f
    dir=$(dirname "$prof")
    base=$(basename "$prof")
    for f in "$dir/$base"-*-link; do
        [ -L "$f" ] && basename "$f"
    done | sort
}

profile_json_paths() { # [profile] -> storePaths activos (uno por línea)
    local prof=${1:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
out = set()
for el in data.get("elements", {}).values():
    if not isinstance(el, dict) or not el.get("active", True):
        continue
    for p in el.get("storePaths", []) or []:
        out.add(p)
for p in sorted(out):
    print(p)
'
}

profile_json_has_path() { # path [profile]
    local want=$1 prof=${2:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, sys
want = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for el in data.get("elements", {}).values():
    if not isinstance(el, dict) or not el.get("active", True):
        continue
    if want in (el.get("storePaths", []) or []):
        sys.exit(0)
sys.exit(1)
' "$want"
}

profile_json_provenance_ok() { # path url_substr attr_substr [profile]
    local want=$1 url_pat=$2 attr_pat=$3 prof=${4:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, sys
want, url_pat, attr_pat = sys.argv[1:4]
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for el in data.get("elements", {}).values():
    if not isinstance(el, dict):
        continue
    if want in (el.get("storePaths", []) or []):
        url = str(el.get("originalUrl", "") or "")
        attr = str(el.get("attrPath", "") or "")
        if url_pat in url and attr_pat in attr:
            sys.exit(0)
        sys.stderr.write("procedencia inesperada: url=%r attr=%r\n" % (url, attr))
        sys.exit(1)
sys.exit(1)
' "$want" "$url_pat" "$attr_pat"
}

profile_element_for() { # nombre/patrón [profile] -> nombre de elemento
    local pat=$1 prof=${2:-} json
    if [ -n "$prof" ]; then
        json=$(timeout 60 nix profile list --profile "$prof" --json 2>/dev/null) || return 1
    else
        json=$(timeout 60 nix profile list --json 2>/dev/null) || return 1
    fi
    printf '%s' "$json" | python3 -c '
import json, os, sys
pat = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for name, el in sorted(data.get("elements", {}).items()):
    if not isinstance(el, dict):
        continue
    if name == pat or name.endswith("." + pat):
        print(name)
        sys.exit(0)
    for p in el.get("storePaths", []) or []:
        if ("-" + pat + "-") in os.path.basename(p):
            print(name)
            sys.exit(0)
sys.exit(1)
' "$pat"
}

profile_element_count() { # nombre [profile] -> nº de elementos (nombre/attrPath) para ese paquete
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
count = 0
for name, el in data.get("elements", {}).items():
    if not isinstance(el, dict):
        continue
    attr = str(el.get("attrPath", "") or "")
    if (name == pat or name.endswith("." + pat)
            or attr == pat or attr.endswith("." + pat)):
        count += 1
print(count)
' "$pat"
}

check_single_new_generation() { # before_file after_file profile
    local before=$1 after=$2 prof=$3 cur
    cur=$(readlink "$prof" 2>/dev/null || true)
    python3 - "$before" "$after" "$cur" <<'PY'
import sys
before = set(open(sys.argv[1]).read().split())
after = set(open(sys.argv[2]).read().split())
cur = sys.argv[3]
new = sorted(after - before)
removed = sorted(before - after)
if len(new) == 1 and not removed and cur in new:
    sys.exit(0)
sys.stderr.write("before=%s after=%s new=%s removed=%s current=%s\n"
                 % (sorted(before), sorted(after), new, removed, cur))
sys.exit(1)
PY
}

locks_free() { # fichero-lock...: falla si alguno sigue retenido
    local f
    for f in "$@"; do
        [ -e "$f" ] || continue
        if command -v flock >/dev/null 2>&1; then
            if ! timeout 10 flock -n "$f" true >/dev/null 2>&1; then
                return 1
            fi
        fi
    done
    return 0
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
    # Evita SIGPIPE de pkg al cerrar grep -q pronto bajo pipefail.
    local out
    out=$(timeout 60 pkg list-installed 2>/dev/null) || return 1
    grep -Eq "(^|[[:space:]])$1(-|$)" <<< "$out"
}

path_present() { # path
    [ -e "$1" ] || [ -L "$1" ]
}

phase_c_checks() {
    echo "== Fase C: matriz pkg <-> nix profile en sesión normal"
    echo "contexto: uid=$(id -u 2>/dev/null) arch=$(uname -m) PATH=$PATH"

    run_expect "pkg update" 600 pkg update

    # Perfil legacy del bootstrap (nix-env) antes de la primera escritura de
    # nix profile: generación previa, manifest.nix y store paths previos.
    local prof_dir="$PREFIX/nix/var/nix/profiles"
    local profile="$prof_dir/default"
    local legacy_target legacy_links_before legacy_paths_file legacy_prev_link=''
    local legacy_manifest=''
    legacy_links_before=$(profile_generation_links "$profile")
    legacy_target=$(profile_target "$profile" 2>/dev/null || true)
    legacy_paths_file="$HOME/android-full-legacy-paths-before.txt"
    if [ -n "$legacy_target" ] && [ -f "$legacy_target/manifest.nix" ]; then
        legacy_manifest=manifest.nix
        ok "perfil legacy: generación previa con manifest.nix ($legacy_target)"
    elif [ -n "$legacy_target" ] && [ -f "$legacy_target/manifest.json" ]; then
        legacy_manifest=manifest.json
        if python3 - "$legacy_target/manifest.json" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(2)
els = data.get("elements")
if data.get("version") != 3 or not isinstance(els, dict):
    sys.exit(3)
fish = els.get("fish")
if not isinstance(fish, dict):
    sys.exit(4)
if not str(fish.get("attrPath", "")).endswith(".fish"):
    sys.exit(5)
if fish.get("originalUrl") not in ("flake:termux", "termux"):
    sys.exit(6)
PY
        then
            ok "perfil bootstrap moderno: generación previa con manifest.json v3 ($legacy_target)"
        else
            bad "perfil bootstrap moderno: manifest.json v3 sin elementos canónicos de flake"
        fi
    else
        bad "perfil legacy: falta manifest.nix/manifest.json en '${legacy_target:-vacío}'"
    fi
    if profile_json_paths "$profile" > "$legacy_paths_file" 2>/dev/null \
            && [ -s "$legacy_paths_file" ]; then
        ok "perfil legacy: store paths previos capturados ($(wc -l < "$legacy_paths_file" | tr -d ' '))"
    elif timeout 60 nix-env -p "$profile" -q --out-path 2>/dev/null \
            | awk 'NF { print $NF }' | sort -u > "$legacy_paths_file" \
            && [ -s "$legacy_paths_file" ]; then
        ok "perfil legacy: store paths previos capturados con nix-env"
    else
        bad "perfil legacy: no se pudieron capturar los store paths previos"
        : > "$legacy_paths_file"
    fi
    if [ -n "$legacy_target" ]; then
        local _leg_link
        for _leg_link in $legacy_links_before; do
            if [ "$(profile_target "$prof_dir/$_leg_link" 2>/dev/null || true)" = "$legacy_target" ]; then
                legacy_prev_link=$_leg_link
                break
            fi
        done
    fi

    run_expect "pkg install hello" 1200 pkg install hello
    expect_out "hello ejecuta" "Hello, world!" 60 hello

    local new_target
    new_target=$(profile_target "$profile" 2>/dev/null || true)
    if [ -n "$new_target" ] && [ -f "$new_target/manifest.json" ] \
            && python3 - "$new_target/manifest.json" "$legacy_paths_file" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception as exc:
    sys.stderr.write("manifest.json ilegible: %s\n" % exc)
    sys.exit(2)
if data.get("version") != 3 or not isinstance(data.get("elements"), dict):
    sys.stderr.write("manifest.json no es v3 con elements\n")
    sys.exit(2)
paths = set()
for el in data["elements"].values():
    if isinstance(el, dict):
        paths.update(el.get("storePaths", []) or [])
prev = [l.strip() for l in open(sys.argv[2]) if l.strip()]
missing = [p for p in prev if p not in paths]
if missing:
    sys.stderr.write("faltan store paths previos: %s\n" % ", ".join(missing[:5]))
    sys.exit(1)
PY
    then
        ok "migración legacy: manifest.json v3 conserva los store paths previos"
    else
        bad "migración legacy: manifest.json ausente o sin los store paths previos"
    fi
    local _prev_manifest_ok=0
    if [ -n "$legacy_target" ]; then
        if [ "$legacy_manifest" = manifest.nix ] && [ -f "$legacy_target/manifest.nix" ]; then
            _prev_manifest_ok=1
        elif [ "$legacy_manifest" = manifest.json ] && [ -f "$legacy_target/manifest.json" ]; then
            _prev_manifest_ok=1
        fi
    fi
    if [ -n "$legacy_target" ] && [ -n "$legacy_prev_link" ] \
            && [ -L "$prof_dir/$legacy_prev_link" ] \
            && [ "$(profile_target "$prof_dir/$legacy_prev_link" 2>/dev/null || true)" = "$legacy_target" ] \
            && [ "$_prev_manifest_ok" -eq 1 ] \
            && [ -n "$new_target" ] && [ "$new_target" != "$legacy_target" ]; then
        ok "migración legacy: generación previa enlazada y recuperable ($legacy_prev_link -> $legacy_target)"
    else
        bad "migración legacy: generación previa no enlazada/recuperable (link='${legacy_prev_link:-?}' target='${legacy_target:-?}')"
    fi
    if [ -n "$legacy_target" ] && [ -n "$new_target" ] \
            && [ "$new_target" != "$legacy_target" ] && [ -d "$new_target" ]; then
        ok "migración legacy: nueva generación visible tras la primera escritura"
    else
        bad "migración legacy: no se creó una generación nueva"
    fi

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

    # nano viene como semilla del bootstrap (puede ser una versión más nueva
    # que la fila del catálogo publicado en este momento). Retirarlo primero
    # permite probar la instalación real desde el catálogo sin una colisión
    # de ficheros entre la semilla y la versión del catálogo.
    if pkg_has nano; then
        run_expect "pkg remove nano (preparación de pkg install)" 900 pkg remove nano
    fi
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

# Fixture v1/v2 compartido entre fases D (consolidación) y E (perfil default
# compartido). Los paths construidos en D se reutilizan en E sin reconstruir.
FX_ROOT=''
FX_SNAP1=''
FX_SNAP2=''
FX_ORIG_CURRENT=''
FX_ORIG_SNAPSHOT=''
FX_FOO_V1=''
FX_FOO_V2=''
FX_DEP_V1=''
FX_DEP_V2=''

fx_write_flake() { # flake_dir system version build_bash coreutils_bin [orig_flake]
    local flake=$1 sys=$2 ver=$3 build_bash=$4 core_bin=$5 orig_flake=${6:-}
    mkdir -p "$flake"
    python3 - "$flake/flake.nix" "$sys" "$ver" "$PREFIX" "$build_bash" "$core_bin" "$orig_flake" <<'PY'
import sys
out, system, version, prefix, bash, corebin, orig = sys.argv[1:8]
arch = system.split("-", 1)[0]
if orig:
    header = '''{
  description = "termux-nix fixture foo v__VERSION__ (con catálogo base)";
  inputs.orig.url = "path:__ORIG__";
  outputs = { self, orig }:
    let'''
    footer = '''      base = orig.packages.${system} or {};
    in {
      packages.${system} = base // { foo = foo; "foo-dep" = dep; };
      legacyPackages.${system} = base // { foo = foo; "foo-dep" = dep; };
    };
}
'''
else:
    header = '''{
  description = "termux-nix fixture foo v__VERSION__";
  outputs = { self }:
    let'''
    footer = '''    in {
      packages.${system} = { foo = foo; "foo-dep" = dep; };
      legacyPackages.${system} = { foo = foo; "foo-dep" = dep; };
    };
}
'''
text = header + """
      system = "__SYSTEM__";
      version = "__VERSION__";
      prefix = "__PREFIX__";
      depScript = builtins.toFile "build-foo-dep-1.0.sh" ''
        set -eu
        mkdir -p "$out/bin" "$out/lib" "$out/nix-support"
        echo '#!${prefix}/bin/bash' > "$out/bin/foo-dep"
        echo 'echo foo-dep-1.0' >> "$out/bin/foo-dep"
        chmod 755 "$out/bin/foo-dep"
        echo 'foo-dep-1.0' > "$out/lib/libfoo.txt"
        echo 'pkg=foo-dep' > "$out/nix-support/termux-meta"
        echo 'version=1.0' >> "$out/nix-support/termux-meta"
        echo 'arch=__ARCH__' >> "$out/nix-support/termux-meta"
      '';
      dep = builtins.derivation {
        name = "termux-foo-dep-1.0";
        system = system;
        builder = "__BASH__";
        args = [ depScript ];
        PATH = "__COREUTILS__";
      };
      buildScript = builtins.toFile "build-foo-${version}.sh" ''
        set -eu
        mkdir -p "$out/bin" "$out/etc" "$out/nix-support/control"
        echo '#!${prefix}/bin/bash' > "$out/bin/foo"
        echo 'echo foo-${builtins.head (builtins.splitVersion version)}' >> "$out/bin/foo"
        chmod 755 "$out/bin/foo"
        echo 'foo-conf-${version}' > "$out/etc/foo.conf"
        printf '%s\\n' "$1" > "$out/etc/foo.dep"
        echo '${prefix}/etc/foo.conf' > "$out/nix-support/control/conffiles"
        echo 'pkg=foo' > "$out/nix-support/termux-meta"
        echo 'version=${version}' >> "$out/nix-support/termux-meta"
        echo 'arch=__ARCH__' >> "$out/nix-support/termux-meta"
      '';
      foo = builtins.derivation {
        name = "termux-foo-${version}";
        system = system;
        builder = "__BASH__";
        args = [ buildScript "${dep}" ];
        PATH = "__COREUTILS__";
      };
""" + footer
text = (text.replace("__SYSTEM__", system)
        .replace("__VERSION__", version)
        .replace("__PREFIX__", prefix)
        .replace("__BASH__", bash)
        .replace("__COREUTILS__", corebin)
        .replace("__ARCH__", arch)
        .replace("__ORIG__", orig))
with open(out, "w") as fh:
    fh.write(text)
PY
}

fx_write_snapshot() { # snap_dir catalog_src name version out_path [dep_name dep_version dep_out_path]
    local snap=$1 cat_src=$2 name=$3 ver=$4 out_path=$5
    local dep_name=${6:-} dep_ver=${7:-} dep_path=${8:-}
    mkdir -p "$snap/termux-flake"
    python3 - "$cat_src" "$snap" "$name" "$ver" "$out_path" \
        "$dep_name" "$dep_ver" "$dep_path" <<'PY'
import os, sys
src, snap, name, ver, path, dep_name, dep_ver, dep_path = sys.argv[1:9]
lines = []
if src and os.path.isfile(src):
    lines = open(src, encoding="utf-8", errors="replace").read().splitlines()
names = {name}
rows = [(name, ver, path)]
pkg_rows = [(name, name, path)]
if dep_name:
    names.add(dep_name)
    rows.append((dep_name, dep_ver, dep_path))
    pkg_rows.append((dep_name, dep_name, dep_path))
lines = [l for l in lines if l.strip() and l.split("\t", 1)[0] not in names]
lines.extend(f"{n}\t{v}\t{p}" for n, v, p in rows)
with open(os.path.join(snap, "catalog.tsv"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
with open(os.path.join(snap, "termux-flake", "packages.tsv"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(f"{n}\t{a}\t{p}" for n, a, p in pkg_rows) + "\n")
PY
}

fx_set_current() { # target (relativo a $PREFIX/nix/etc o absoluto)
    local target=$1 link="$PREFIX/nix/etc/current" tmp="$PREFIX/nix/etc/.current.fx.$$"
    local base new old stable="$PREFIX/nix/etc/termux-flake"
    ln -s "$target" "$tmp" || return 1
    mv -Tf "$tmp" "$link" || return 1
    case "$target" in
        /*) base=$target ;;
        *) base="$PREFIX/nix/etc/$target" ;;
    esac
    if [ -d "$base/termux-flake" ]; then
        new="$PREFIX/nix/etc/.termux-flake.fx.$$"
        old="$PREFIX/nix/etc/.termux-flake.old.fx.$$"
        rm -rf "$new" "$old"
        cp -a "$base/termux-flake" "$new" || { rm -rf "$new"; return 1; }
        if [ -e "$stable" ] || [ -L "$stable" ]; then
            mv "$stable" "$old" || { rm -rf "$new"; return 1; }
        fi
        if ! mv "$new" "$stable"; then
            if [ -e "$old" ] || [ -L "$old" ]; then
                mv "$old" "$stable" || true
            fi
            rm -rf "$new"
            return 1
        fi
        rm -rf "$old"
    fi
    return 0
}

phase_d_checks() {
    echo "== Fase D: consolidación M13 (fixture v1/v2, conffiles, GC y concurrencia)"
    local prof_dir="$PREFIX/nix/var/nix/profiles"
    local profile="$prof_dir/default"
    local conf_dir="$PREFIX/nix/etc"
    local current_link="$conf_dir/current"
    local orig_current='' orig_snapshot='' catalog_src=''
    local state_lock="$PREFIX/nix/var/lib/termux-nix/lock.flock"

    orig_current=$(readlink "$current_link" 2>/dev/null || true)
    orig_snapshot=$(readlink -f "$current_link" 2>/dev/null || true)
    if [ -z "$orig_current" ] || [ -z "$orig_snapshot" ] \
            || [ ! -f "$orig_snapshot/catalog.tsv" ] \
            || [ ! -f "$orig_snapshot/termux-flake/flake.nix" ]; then
        bad "fixture foo: snapshot current original ausente ('${orig_current:-?}')"
        return 1
    fi
    catalog_src="$orig_snapshot/catalog.tsv"
    if [ -f "$conf_dir/flake-registry.json" ] \
            && grep -qF "$conf_dir/termux-flake" "$conf_dir/flake-registry.json" \
            && [ -d "$conf_dir/termux-flake" ] \
            && [ ! -L "$conf_dir/termux-flake" ] \
            && [ -f "$conf_dir/termux-flake/flake.nix" ] \
            && cmp -s "$conf_dir/termux-flake/flake.nix" \
                "$conf_dir/current/termux-flake/flake.nix" \
            && grep -q '"templates"' "$conf_dir/flake-registry.json"; then
        ok "fixture foo: registro termux/templates apunta a ruta estable (directorio real sincronizado con current/termux-flake)"
    else
        bad "fixture foo: registro termux/templates no apunta a ruta estable (directorio real sincronizado con current/termux-flake)"
        return 1
    fi

    local sys build_bash coreutils_bin
    sys="$(uname -m)-android"
    build_bash=$(readlink -f "$PREFIX/bin/bash" 2>/dev/null || true)
    coreutils_bin=$(dirname "$(readlink -f "$PREFIX/bin/mkdir" 2>/dev/null || true)")
    case "$build_bash" in
        */nix/store/*/bin/bash) ;;
        *)
            build_bash=''
            ;;
    esac
    case "$coreutils_bin" in
        */nix/store/*/bin) ;;
        *)
            coreutils_bin=''
            ;;
    esac
    if [ -z "$build_bash" ] || [ -z "$coreutils_bin" ]; then
        local build_out='' bp=''
        if build_out=$(timeout 900 nix build --no-link --print-out-paths \
                termux#bash termux#coreutils 2>/dev/null); then
            while IFS= read -r bp; do
                [ -n "$bp" ] || continue
                case "${bp##*/}" in
                    *-bash-*) build_bash="$bp/bin/bash" ;;
                    *-coreutils-*) coreutils_bin="$bp/bin" ;;
                esac
            done <<< "$build_out"
        fi
    fi
    if [ ! -x "$build_bash" ] || [ ! -x "$coreutils_bin/mkdir" ]; then
        bad "fixture foo: sin builder bash/coreutils del store ('$build_bash', '$coreutils_bin')"
        return 1
    fi
    ok "fixture foo: builder del store listo ($build_bash; PATH=$coreutils_bin)"

    local fx snap1 snap2 foo_v1='' foo_v2='' dep_v1='' dep_v2=''
    fx=$(mktemp -d "$HOME/android-full-fixture.XXXXXX") || {
        bad "fixture foo: no se pudo crear directorio temporal en \$HOME"
        return 1
    }
    snap1="$fx/snap1"
    snap2="$fx/snap2"
    # El snapshot expone foo/foo-dep y además el catálogo base (input orig)
    # para que la fase E pueda ejecutar `nix profile upgrade --all` sobre el
    # perfil compartido por defecto sin fallar al reevaluar hello/nano/git.
    fx_write_flake "$snap1/termux-flake" "$sys" "1.0" "$build_bash" "$coreutils_bin" \
        "$orig_snapshot/termux-flake"
    fx_write_flake "$snap2/termux-flake" "$sys" "2.0" "$build_bash" "$coreutils_bin" \
        "$orig_snapshot/termux-flake"
    if ! foo_v1=$(timeout 900 nix build --no-link --print-out-paths \
            "path:$snap1/termux-flake#foo" 2>"$fx/build-v1.err"); then
        bad "fixture foo: build v1 desde flake local"
        tail -n 5 "$fx/build-v1.err" || true
        return 1
    fi
    foo_v1=$(printf '%s\n' "$foo_v1" | tail -n 1)
    if ! foo_v2=$(timeout 900 nix build --no-link --print-out-paths \
            "path:$snap2/termux-flake#foo" 2>"$fx/build-v2.err"); then
        bad "fixture foo: build v2 desde flake local"
        tail -n 5 "$fx/build-v2.err" || true
        return 1
    fi
    foo_v2=$(printf '%s\n' "$foo_v2" | tail -n 1)
    if [ -x "$foo_v1/bin/foo" ] && [ "$("$foo_v1/bin/foo" 2>/dev/null)" = "foo-1" ] \
            && [ -x "$foo_v2/bin/foo" ] && [ "$("$foo_v2/bin/foo" 2>/dev/null)" = "foo-2" ]; then
        ok "fixture foo: derivaciones v1/v2 reales y ejecutables ($foo_v1, $foo_v2)"
    else
        bad "fixture foo: derivaciones v1/v2 no ejecutan como se espera"
        return 1
    fi
    dep_v1=$(head -n 1 "$foo_v1/etc/foo.dep" 2>/dev/null || true)
    dep_v2=$(head -n 1 "$foo_v2/etc/foo.dep" 2>/dev/null || true)
    if [ -x "$dep_v1/bin/foo-dep" ] && [ "$("$dep_v1/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ] \
            && [ "$dep_v1" = "$dep_v2" ]; then
        ok "fixture foo: dependencia foo-dep real y referenciada por v1/v2 ($dep_v1)"
    else
        bad "fixture foo: dependencia foo-dep no ejecuta o v1/v2 no comparten el cierre"
        return 1
    fi
    fx_write_snapshot "$snap1" "$catalog_src" "foo" "1.0" "$foo_v1" \
        "foo-dep" "1.0" "$dep_v1"
    fx_write_snapshot "$snap2" "$catalog_src" "foo" "2.0" "$foo_v2" \
        "foo-dep" "1.0" "$dep_v2"
    FX_ROOT=$fx
    FX_SNAP1=$snap1
    FX_SNAP2=$snap2
    FX_ORIG_CURRENT=$orig_current
    FX_ORIG_SNAPSHOT=$orig_snapshot
    FX_FOO_V1=$foo_v1
    FX_FOO_V2=$foo_v2
    FX_DEP_V1=$dep_v1
    FX_DEP_V2=$dep_v2

    local foo_conf="$PREFIX/etc/foo.conf" foo_conf_user=0
    local links_v1="$HOME/android-full-foo-links-v1.txt"
    local links_up="$HOME/android-full-foo-links-upgrade.txt"
    local gen_v1='' gen_v2='' link_v2=''

    if ! fx_set_current "$snap1"; then
        bad "fixture foo: no se pudo activar snapshot v1 en current"
        fx_set_current "$orig_current" || true
        return 1
    fi
    run_expect "pkg install foo (fixture v1)" 900 pkg install foo
    expect_exact "foo v1 ejecuta tras pkg install" "foo-1" 60 foo
    if profile_json_has_path "$foo_v1"; then
        ok "pkg install foo: perfil JSON contiene el path v1"
    else
        bad "pkg install foo: perfil JSON sin el path v1"
    fi
    if pkg_has foo; then
        ok "pkg list-installed muestra foo (fixture v1)"
    else
        bad "pkg list-installed no muestra foo (fixture v1)"
    fi
    if profile_json_provenance_ok "$foo_v1" "termux" "foo"; then
        ok "pkg install foo: procedencia flake conservada (originalUrl/attrPath)"
    else
        bad "pkg install foo: sin procedencia flake en manifest.json"
    fi
    profile_generation_links "$profile" > "$links_v1"
    cp "$links_v1" "$links_up"
    gen_v1=$(profile_target "$profile" 2>/dev/null || true)

    if [ -L "$foo_conf" ]; then
        bad "conffile foo: $foo_conf es enlace al store (nix-support/control/conffiles no llegó a la generación)"
    elif [ -f "$foo_conf" ] && grep -q 'foo-conf-1' "$foo_conf" 2>/dev/null; then
        ok "conffile foo: instalado como fichero regular (v1)"
        if printf 'usuario-m13\n' >> "$foo_conf" 2>/dev/null && grep -q 'usuario-m13' "$foo_conf"; then
            foo_conf_user=1
            ok "conffile foo: modificación del usuario aplicada"
        else
            bad "conffile foo: no se pudo modificar el conffile"
        fi
    else
        bad "conffile foo: ausente o contenido inesperado en $foo_conf"
    fi

    if ! fx_set_current "$snap2"; then
        bad "fixture foo: no se pudo activar snapshot v2 en current"
    fi
    run_expect "pkg upgrade (fixture foo v1->v2)" 900 pkg upgrade
    expect_exact "foo v2 ejecuta tras pkg upgrade" "foo-2" 60 foo
    if profile_json_has_path "$foo_v2" && ! profile_json_has_path "$foo_v1"; then
        ok "pkg upgrade foo: nix profile list --json contiene v2 y no v1"
    else
        bad "pkg upgrade foo: nix profile list --json no refleja v2"
    fi
    if pkg_has foo; then
        ok "pkg list-installed muestra foo tras pkg upgrade"
    else
        bad "pkg list-installed no muestra foo tras pkg upgrade"
    fi
    if profile_json_provenance_ok "$foo_v2" "termux" "foo"; then
        ok "pkg upgrade foo: procedencia flake conservada tras v1->v2"
    else
        bad "pkg upgrade foo: procedencia flake perdida tras v1->v2"
    fi
    expect_out "pkg info foo refleja el path v2" "$foo_v2" 60 pkg info foo
    profile_generation_links "$profile" > "$links_up.foo"
    if check_single_new_generation "$links_up" "$links_up.foo" "$profile"; then
        ok "pkg upgrade foo: una sola generación nueva visible y previas conservadas"
    else
        bad "pkg upgrade foo: generaciones inesperadas (esperado 1 nueva, 0 retiradas)"
    fi
    gen_v2=$(profile_target "$profile" 2>/dev/null || true)
    link_v2=$(basename "$(readlink "$profile" 2>/dev/null || true)")
    if [ -n "$gen_v2" ] && [ "$gen_v2" != "$gen_v1" ]; then
        ok "pkg upgrade foo: generación v2 distinta de la v1"
    else
        bad "pkg upgrade foo: la generación no cambió"
    fi
    if [ "$foo_conf_user" -eq 1 ]; then
        if [ ! -L "$foo_conf" ] && [ -f "$foo_conf" ] && grep -q 'usuario-m13' "$foo_conf"; then
            ok "conffile foo: modificación del usuario sobrevive a pkg upgrade"
        else
            bad "conffile foo: modificación del usuario perdida en pkg upgrade"
        fi
    else
        skip "conffile foo: supervivencia en pkg upgrade no comprobable (fallo previo)"
    fi

    run_expect "pkg rollback (fixture foo v2->v1)" 900 pkg rollback
    expect_exact "foo v1 vuelve tras pkg rollback" "foo-1" 60 foo
    if profile_json_has_path "$foo_v1" && ! profile_json_has_path "$foo_v2"; then
        ok "pkg rollback foo: nix profile list --json vuelve a v1"
    else
        bad "pkg rollback foo: nix profile list --json no vuelve a v1"
    fi
    if [ -n "$gen_v1" ] && [ "$(profile_target "$profile" 2>/dev/null || true)" = "$gen_v1" ] \
            && [ -n "$link_v2" ] && [ -L "$prof_dir/$link_v2" ]; then
        ok "pkg rollback foo: perfil vuelve a la generación v1 y conserva la v2"
    else
        bad "pkg rollback foo: generación v1 no restaurada o enlace v2 perdido"
    fi
    if [ "$foo_conf_user" -eq 1 ]; then
        if [ ! -L "$foo_conf" ] && [ -f "$foo_conf" ] && grep -q 'usuario-m13' "$foo_conf"; then
            ok "conffile foo: modificación del usuario sobrevive a pkg rollback"
        else
            bad "conffile foo: modificación del usuario perdida en pkg rollback"
        fi
    else
        skip "conffile foo: supervivencia en pkg rollback no comprobable (fallo previo)"
    fi

    # nix profile upgrade --all / rollback sobre procedencia flake en un perfil
    # adicional (historial limpio: v1 es la única generación anterior a v2).
    local foo_prof="$HOME/android-full-foo-profile-$$"
    local links_f1="$HOME/android-full-foo-prof-links-v1.txt"
    local links_f2="$HOME/android-full-foo-prof-links-upgrade.txt"
    local gen_f1='' gen_f2='' link_f2=''
    if ! fx_set_current "$snap1"; then
        bad "fixture foo: no se pudo volver a snapshot v1 para perfil adicional"
    fi
    run_expect "nix profile add --profile foo termux#foo (fixture v1)" 900 \
        nix profile add --profile "$foo_prof" termux#foo
    expect_exact "foo v1 del perfil adicional ejecuta" "foo-1" 60 "$foo_prof/bin/foo"
    profile_generation_links "$foo_prof" > "$links_f1"
    gen_f1=$(profile_target "$foo_prof" 2>/dev/null || true)
    if profile_json_has_path "$foo_v1" "$foo_prof"; then
        ok "nix profile add foo: perfil adicional contiene v1"
    else
        bad "nix profile add foo: perfil adicional sin v1"
    fi
    if ! fx_set_current "$snap2"; then
        bad "fixture foo: no se pudo activar snapshot v2 para perfil adicional"
    fi
    run_expect "nix profile upgrade --all (fixture flake v1->v2)" 900 \
        nix profile upgrade --profile "$foo_prof" --all
    expect_exact "foo v2 del perfil adicional ejecuta" "foo-2" 60 "$foo_prof/bin/foo"
    profile_generation_links "$foo_prof" > "$links_f2"
    if check_single_new_generation "$links_f1" "$links_f2" "$foo_prof"; then
        ok "nix profile upgrade --all: una sola generación nueva visible y previa conservada"
    else
        bad "nix profile upgrade --all: generaciones inesperadas en perfil adicional"
    fi
    if profile_json_has_path "$foo_v2" "$foo_prof"; then
        ok "nix profile upgrade --all: perfil adicional contiene v2"
    else
        bad "nix profile upgrade --all: perfil adicional sin v2"
    fi
    if profile_json_provenance_ok "$foo_v2" "termux" "foo" "$foo_prof"; then
        ok "nix profile upgrade --all: procedencia flake conservada (originalUrl/attrPath)"
    else
        bad "nix profile upgrade --all: procedencia flake perdida"
    fi
    if [ "$("$PREFIX/bin/foo" 2>/dev/null)" = "foo-1" ]; then
        ok "perfil adicional: upgrade no altera \$PREFIX (foo del principal sigue v1)"
    else
        bad "perfil adicional: nix profile upgrade alteró \$PREFIX"
    fi
    gen_f2=$(profile_target "$foo_prof" 2>/dev/null || true)
    link_f2=$(basename "$(readlink "$foo_prof" 2>/dev/null || true)")
    run_expect "nix profile rollback --profile foo (fixture flake v2->v1)" 900 \
        nix profile rollback --profile "$foo_prof"
    expect_exact "foo v1 vuelve tras nix profile rollback del perfil adicional" "foo-1" 60 "$foo_prof/bin/foo"
    if profile_json_has_path "$foo_v1" "$foo_prof" \
            && [ -n "$gen_f1" ] \
            && [ "$(profile_target "$foo_prof" 2>/dev/null || true)" = "$gen_f1" ]; then
        ok "nix profile rollback foo: perfil adicional vuelve a la generación v1"
    else
        bad "nix profile rollback foo: perfil adicional no vuelve a v1"
    fi

    if fx_set_current "$orig_current" \
            && [ "$(readlink "$current_link" 2>/dev/null || true)" = "$orig_current" ]; then
        ok "fixture foo: enlace current restaurado ($orig_current)"
    else
        bad "fixture foo: no se pudo restaurar el enlace current"
    fi

    echo "== Fase D: GC de generaciones y cierres"
    local v2_manifest_ok=0
    if [ -n "$gen_v2" ] && [ -f "$gen_v2/manifest.json" ] \
            && python3 - "$gen_v2/manifest.json" "$foo_v2" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
want = sys.argv[2]
for el in data.get("elements", {}).values():
    if want in (el.get("storePaths", []) or []):
        sys.exit(0)
sys.exit(1)
PY
    then
        v2_manifest_ok=1
    fi
    run_expect "nix store gc (fixture v1/v2 y perfiles)" 1200 nix store gc
    if [ -x "$foo_v1/bin/foo" ] && [ "$("$foo_v1/bin/foo" 2>/dev/null)" = "foo-1" ]; then
        ok "foo v1 sigue presente y ejecutable tras nix store gc"
    else
        bad "foo v1 no sobrevive a nix store gc"
    fi
    if [ "$("$PREFIX/bin/foo" 2>/dev/null)" = "foo-1" ]; then
        ok "foo activo en \$PREFIX ejecuta tras nix store gc"
    else
        bad "foo activo en \$PREFIX roto tras nix store gc"
    fi
    if [ "$v2_manifest_ok" -eq 1 ] && [ -n "$link_v2" ] \
            && [ -L "$prof_dir/$link_v2" ] \
            && [ -x "$foo_v2/bin/foo" ] && [ "$("$foo_v2/bin/foo" 2>/dev/null)" = "foo-2" ]; then
        ok "generación antigua v2 enlazada conserva su path tras GC ($link_v2)"
    else
        bad "generación antigua v2 o su path no sobrevive a GC"
    fi
    local -a active_paths=()
    mapfile -t active_paths < <(profile_json_paths 2>/dev/null || true)
    local closure_missing=0 cpath
    if [ ${#active_paths[@]} -gt 0 ]; then
        while IFS= read -r cpath; do
            [ -n "$cpath" ] || continue
            if [ ! -e "$cpath" ]; then
                closure_missing=1
                echo "cerrado ausente tras GC: $cpath"
            fi
        done < <(timeout 120 nix-store --query --requisites "${active_paths[@]}" 2>/dev/null || true)
    else
        closure_missing=1
    fi
    if [ "$closure_missing" -eq 0 ]; then
        ok "cierre del perfil completo tras nix store gc"
    else
        bad "cierre del perfil incompleto tras nix store gc"
    fi
    expect_exact "hello ejecuta tras GC (fase D)" "Hello, world!" 60 hello
    expect_out "nano ejecuta tras GC (fase D)" "GNU nano" 60 nano --version
    expect_out "git ejecuta tras GC (fase D)" "git version" 60 git --version
    if [ -x "$HOME/alt-profile/bin/hello" ]; then
        expect_exact "hello de alt-profile conservado tras GC" "Hello, world!" 60 "$HOME/alt-profile/bin/hello"
    else
        bad "hello de alt-profile ausente tras GC"
    fi
    if [ -x "$foo_prof/bin/foo" ] \
            && [ "$("$foo_prof/bin/foo" 2>/dev/null)" = "foo-1" ]; then
        ok "perfil adicional foo conserva v1 ejecutable tras GC"
    else
        bad "perfil adicional foo roto tras GC"
    fi
    if [ -n "$gen_f2" ] && [ -n "$link_f2" ] \
            && [ -L "$(dirname "$foo_prof")/$link_f2" ] && [ -d "$gen_f2" ]; then
        ok "perfil adicional foo conserva su generación v2 tras GC"
    else
        bad "perfil adicional foo perdió su generación v2 tras GC"
    fi

    echo "== Fase D: concurrencia pkg + nix profile (flock perfil/estado)"
    local nano_elem
    nano_elem=$(profile_element_for nano 2>/dev/null || true)
    [ -n "$nano_elem" ] || nano_elem=nano
    local log_p1="$HOME/android-full-conc-pkg-ripgrep.log"
    local log_p2="$HOME/android-full-conc-nix-remove-nano.log"
    local log_p3="$HOME/android-full-conc-pkg-nano.log"
    local log_p4="$HOME/android-full-conc-alt-add.log"
    : > "$log_p1"; : > "$log_p2"; : > "$log_p3"; : > "$log_p4"
    timeout 900 pkg install ripgrep > "$log_p1" 2>&1 &
    local pid1=$!
    sleep 0.3
    local overlap1=0
    kill -0 "$pid1" 2>/dev/null && overlap1=1
    timeout 900 nix profile remove "$nano_elem" > "$log_p2" 2>&1 &
    local pid2=$!
    local rc1=0 rc2=0
    wait "$pid1"; rc1=$?
    wait "$pid2"; rc2=$?
    if [ "$rc1" -eq 0 ] && [ "$rc2" -eq 0 ]; then
        ok "concurrencia perfil por defecto: pkg install ripgrep + nix profile remove $nano_elem (solapamiento=$overlap1)"
    else
        bad "concurrencia perfil por defecto falló (pkg rc=$rc1, nix rc=$rc2, solapamiento=$overlap1)"
        tail -n 10 "$log_p1" "$log_p2" || true
    fi
    if timeout 60 nix profile list --json > "$HOME/android-full-conc-profile.json" 2>/dev/null \
            && python3 - "$HOME/android-full-conc-profile.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not isinstance(data.get("elements"), dict):
    sys.exit(1)
PY
    then
        ok "concurrencia: nix profile list --json legible tras operaciones simultáneas"
    else
        bad "concurrencia: nix profile list --json ilegible"
    fi
    if timeout 60 pkg list-installed > "$HOME/android-full-conc-pkg-list.txt" 2>&1 \
            && pkg_has ripgrep && ! pkg_has nano; then
        ok "concurrencia: pkg list-installed coherente (ripgrep presente, nano ausente)"
    else
        bad "concurrencia: pkg list-installed incoherente"
        tail -n 10 "$HOME/android-full-conc-pkg-list.txt" 2>/dev/null || true
    fi
    if profile_has '-ripgrep-' && ! profile_has '-nano-' && profile_has '-hello-'; then
        ok "concurrencia: nix profile list coherente (ripgrep presente, nano ausente, hello intacto)"
    else
        bad "concurrencia: nix profile list incoherente"
    fi
    if locks_free "$profile.lock" "$state_lock"; then
        ok "concurrencia: sin locks retenidos en perfil/estado tras el solapamiento"
    else
        bad "concurrencia: queda un lock retenido en perfil/estado"
    fi

    local alt2="$HOME/android-full-alt-profile2-$$"
    timeout 900 pkg install nano > "$log_p3" 2>&1 &
    pid1=$!
    sleep 0.3
    local overlap2=0
    kill -0 "$pid1" 2>/dev/null && overlap2=1
    timeout 900 nix profile add --profile "$alt2" termux#ripgrep > "$log_p4" 2>&1 &
    pid2=$!
    rc1=0; rc2=0
    wait "$pid1"; rc1=$?
    wait "$pid2"; rc2=$?
    if [ "$rc1" -eq 0 ] && [ "$rc2" -eq 0 ]; then
        ok "concurrencia perfil adicional: pkg install nano + nix profile add --profile (solapamiento=$overlap2)"
    else
        bad "concurrencia perfil adicional falló (pkg rc=$rc1, nix rc=$rc2, solapamiento=$overlap2)"
        tail -n 10 "$log_p3" "$log_p4" || true
    fi
    if timeout 60 nix profile list --profile "$alt2" --json > "$HOME/android-full-alt2.json" 2>/dev/null \
            && profile_has '-ripgrep-' "$alt2" && profile_json_has_path "$foo_v1"; then
        ok "concurrencia: perfil adicional JSON válido y perfil principal legible"
    else
        bad "concurrencia: perfil adicional o principal ilegible"
    fi
    local alt2_rg=''
    if [ -x "$alt2/bin/rg" ]; then
        alt2_rg="$alt2/bin/rg"
    elif [ -x "$alt2/bin/ripgrep" ]; then
        alt2_rg="$alt2/bin/ripgrep"
    fi
    if [ -n "$alt2_rg" ]; then
        expect_out "ripgrep del perfil adicional concurrente ejecuta" "ripgrep" 60 "$alt2_rg" --version
    else
        bad "ripgrep ausente en perfil adicional concurrente"
    fi
    if pkg_has nano && pkg_has ripgrep; then
        ok "concurrencia: paquete principal actualizado (nano y ripgrep presentes)"
    else
        bad "concurrencia: estado principal incompleto tras pkg install nano"
    fi
    if locks_free "$profile.lock" "$state_lock" "$alt2.lock"; then
        ok "concurrencia: sin locks retenidos tras perfil adicional"
    else
        bad "concurrencia: queda un lock retenido tras perfil adicional"
    fi
}

# ---------------------------------------------------------------------------
# Fase E: actualización REAL del perfil compartido por defecto con
# `nix profile upgrade --all` (sin --profile), reutilizando los fixtures v1/v2
# de la fase D y restaurando estado (perfil, $PREFIX, activation.current,
# journal, conffiles y current del catálogo) al terminar.
# ---------------------------------------------------------------------------
PE_ACTIVE=0
PE_ROOT=''
PE_PROFILE=''
PE_PROFILE_LINK=''
PE_SAVED_GEN=''
PE_SAVED_ACTIVE=''
PE_ORIG_CURRENT=''
PE_STATE_DIR=''
PE_CURRENT_LINK=''

phase_e_restore() { # [report]
    local report=${1:-}
    [ "${PE_ACTIVE:-0}" -eq 1 ] || return 0
    PE_ACTIVE=0
    local profile=$PE_PROFILE state_dir=$PE_STATE_DIR current_link=$PE_CURRENT_LINK
    local prof_dir tmp cur_active='' restore_from='' f
    local restore_ran=0 restore_skip=''
    prof_dir=$(dirname "$profile")
    # Generación activa real antes de tocar el enlace (no confiar solo en
    # activation.current: un SIGKILL en un hook puede dejarlo obsoleto).
    restore_from=$(profile_target "$profile" 2>/dev/null || true)
    if [ -n "$PE_ORIG_CURRENT" ]; then
        fx_set_current "$PE_ORIG_CURRENT" >/dev/null 2>&1 || true
    fi
    if [ -n "$PE_PROFILE_LINK" ]; then
        tmp=$profile.pe-restore.$$
        if ln -sfn "$PE_PROFILE_LINK" "$tmp" && mv -Tf "$tmp" "$profile"; then
            :
        else
            rm -f "$tmp"
        fi
    fi
    cur_active=$(cat "$state_dir/activation.current" 2>/dev/null || true)
    local engine_rc=0
    # Se llama siempre al motor (aunque activation.current ya coincida): un
    # hook o una interrupción puede dejar enlaces de $PREFIX apuntando a otra
    # generación; el motor verifica/repara o aplica el delta hasta PE_SAVED_GEN.
    [ -n "$restore_from" ] && [ -d "$restore_from" ] || restore_from=$cur_active
    [ -n "$restore_from" ] && [ -d "$restore_from" ] || restore_from=$PE_SAVED_GEN
    if [ -n "$PE_SAVED_GEN" ] && [ -d "$PE_SAVED_GEN" ] \
            && [ -n "$restore_from" ] && [ -d "$restore_from" ] \
            && [ -f "$state_dir/activation.tsv" ] \
            && [ -x "$PREFIX/nix/bin/termux-nix-activate" ]; then
        restore_ran=1
        if ! "$PREFIX/nix/bin/termux-nix-activate" --prefix "$PREFIX" \
                --generation "$PE_SAVED_GEN" --journal "$state_dir/activation.tsv" \
                --upgrade-from "$restore_from" --on-collision keep \
                --protect "$PREFIX/bin/pkg" --protect "$PREFIX/var" \
                --protect "$PREFIX/nix" >"$HOME/android-full-phase-e-restore.log" 2>&1; then
            engine_rc=1
        fi
    else
        restore_skip="PE_SAVED_GEN='${PE_SAVED_GEN:-}' [ -d:$([ -d "${PE_SAVED_GEN:-/nonexistent}" ] && echo si || echo no)] restore_from='${restore_from:-}' [ -d:$([ -d "${restore_from:-/nonexistent}" ] && echo si || echo no)] cur_active='${cur_active:-}' journal=$([ -f "$state_dir/activation.tsv" ] && echo si || echo no) engine=$([ -x "$PREFIX/nix/bin/termux-nix-activate" ] && echo si || echo no)"
    fi
    if [ -n "$PE_SAVED_ACTIVE" ]; then
        printf '%s\n' "$PE_SAVED_ACTIVE" > "$state_dir/activation.current"
    fi
    if [ -f "$PE_ROOT/activation.tsv" ]; then
        cp -p "$PE_ROOT/activation.tsv" "$state_dir/activation.tsv"
    elif [ -f "$PE_ROOT/activation.tsv.absent" ]; then
        rm -f "$state_dir/activation.tsv"
    fi
    if [ -f "$PE_ROOT/foo.conf" ]; then
        cp -p "$PE_ROOT/foo.conf" "$PREFIX/etc/foo.conf"
    fi
    if [ -f "$PE_ROOT/foo.conf.dpkg-new" ]; then
        cp -p "$PE_ROOT/foo.conf.dpkg-new" "$PREFIX/etc/foo.conf.dpkg-new"
    else
        rm -f "$PREFIX/etc/foo.conf.dpkg-new"
    fi
    if [ -f "$PE_ROOT/links-before.txt" ]; then
        while IFS= read -r f; do
            [ -n "$f" ] || continue
            grep -qxF "$f" "$PE_ROOT/links-before.txt" 2>/dev/null && continue
            [ -L "$prof_dir/$f" ] && rm -f "$prof_dir/$f"
        done < <(profile_generation_links "$profile")
    fi
    if [ "$report" = report ]; then
        ok "Fase E: enlace current del catálogo restaurado"
        if [ "$(readlink "$current_link" 2>/dev/null || true)" = "$PE_ORIG_CURRENT" ]; then
            ok "Fase E: current -> $PE_ORIG_CURRENT"
        else
            bad "Fase E: current no restaurado ('$(readlink "$current_link" 2>/dev/null || true)')"
        fi
        if [ "$(profile_target "$profile" 2>/dev/null || true)" = "$PE_SAVED_GEN" ]; then
            ok "Fase E: perfil default restaurado a su generación inicial"
        else
            bad "Fase E: perfil default no restaurado ('$(profile_target "$profile" 2>/dev/null || true)')"
        fi
        if [ "$(cat "$state_dir/activation.current" 2>/dev/null || true)" = "$PE_SAVED_ACTIVE" ]; then
            ok "Fase E: activation.current restaurado"
        else
            bad "Fase E: activation.current no restaurado"
        fi
        if [ "$restore_ran" -eq 1 ] && [ "$engine_rc" -eq 0 ]; then
            ok "Fase E: \$PREFIX reactivado a la generación inicial"
        else
            bad "Fase E: falló la reactivación de \$PREFIX al restaurar (ran=$restore_ran rc=$engine_rc skip='$restore_skip'; ver \$HOME/android-full-phase-e-restore.log)"
            echo "--- restore log ---"
            tail -n 60 "$HOME/android-full-phase-e-restore.log" 2>/dev/null || true
            echo "--- journal bin/foo (ultimas 5) ---"
            grep -E $'\tbin/foo\t' "$state_dir/activation.tsv" 2>/dev/null | tail -n 5 || true
            echo "--- enlaces: profile=$(readlink "$profile" 2>/dev/null || true) target=$(profile_target "$profile" 2>/dev/null || true) foo=$(readlink "$PREFIX/bin/foo" 2>/dev/null || true) ---"
        fi
        if profile_generation_links "$profile" > "$PE_ROOT/links-after.txt" \
                && cmp -s "$PE_ROOT/links-before.txt" "$PE_ROOT/links-after.txt"; then
            ok "Fase E: enlaces de generación del perfil sin residuos"
        else
            bad "Fase E: enlaces de generación del perfil difieren del estado inicial"
        fi
        if [ -f "$PE_ROOT/foo.conf" ] && ! [ -L "$PREFIX/etc/foo.conf" ] \
                && cmp -s "$PE_ROOT/foo.conf" "$PREFIX/etc/foo.conf"; then
            ok "Fase E: conffile foo restaurado a su contenido inicial"
        else
            bad "Fase E: conffile foo no restaurado"
        fi
        foo_restored=$("$PREFIX/bin/foo" 2>/dev/null || true)
        foo_restored_real=$(readlink -f "$PREFIX/bin/foo" 2>/dev/null || true)
        if [ -n "$FX_FOO_V1" ] && [ "$foo_restored" = "foo-1" ] \
                && [ "$foo_restored_real" = "$FX_FOO_V1/bin/foo" ]; then
            ok "Fase E: foo v1 ejecutable y enlazado tras restaurar"
        else
            bad "Fase E: foo no vuelve a v1 enlazado tras restaurar (salida='${foo_restored:-?}', enlace='${foo_restored_real:-?}', esperado='$FX_FOO_V1/bin/foo')"
        fi
        if [ -n "$FX_DEP_V1" ] && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ]; then
            ok "Fase E: foo-dep restaurado tras el cierre de la fase"
        else
            bad "Fase E: foo-dep no restaurado tras el cierre de la fase"
        fi
    fi
    if [ -n "$PE_ROOT" ] && [ -d "$PE_ROOT" ]; then
        rm -f "$PE_ROOT"/activation.tsv "$PE_ROOT"/activation.tsv.absent \
            "$PE_ROOT"/foo.conf "$PE_ROOT"/foo.conf.dpkg-new \
            "$PE_ROOT"/foo.conf.dpkg-new.absent "$PE_ROOT"/links-before.txt \
            "$PE_ROOT"/links-after.txt 2>/dev/null || true
        rmdir "$PE_ROOT" 2>/dev/null || true
    fi
}

phase_e_run() {
    local prof_dir="$PREFIX/nix/var/nix/profiles"
    local profile=$PE_PROFILE
    local conf_dir="$PREFIX/nix/etc"
    local state_dir=$PE_STATE_DIR
    local state_lock="$state_dir/lock.flock"
    local foo_conf="$PREFIX/etc/foo.conf"
    local links_up="$HOME/android-full-phase-e-links-before-upgrade.txt"
    local links_after="$HOME/android-full-phase-e-links-after-upgrade.txt"
    local new_up_link='' new_pkg_link='' gen_v1_e='' gen_v2_e=''
    local foo_real='' foo_which='' cnt='' dep_from=''

    # Reutiliza el estado de la fase D: foo v1 se instaló en el perfil
    # compartido por defecto con `pkg install foo` (flujo real pkg ↔ nix
    # profile); si no estuviera, se instala aquí con el snapshot v1.
    if ! fx_set_current "$FX_SNAP1"; then
        bad "Fase E: no se pudo activar snapshot v1 en current"
        return 1
    fi
    if ! profile_json_has_path "$FX_FOO_V1"; then
        run_expect "pkg install foo (Fase E: fixture v1 en perfil compartido)" 900 pkg install foo
    fi
    if profile_json_has_path "$FX_FOO_V1" && ! profile_json_has_path "$FX_FOO_V2" \
            && profile_json_provenance_ok "$FX_FOO_V1" "termux" "foo"; then
        ok "Fase E: foo v1 en el perfil por defecto compartido con procedencia flake"
    else
        bad "Fase E: foo v1 no está (o no tiene procedencia flake) en el perfil por defecto"
        return 1
    fi
    expect_exact "Fase E: foo v1 ejecuta antes del upgrade" "foo-1" 60 foo
    if [ -L "$foo_conf" ] || [ ! -f "$foo_conf" ] \
            || ! grep -q 'foo-conf-1' "$foo_conf" 2>/dev/null; then
        bad "Fase E: conffile foo v1 ausente, enlazado o con contenido inesperado"
    else
        ok "Fase E: conffile foo v1 regular presente"
    fi
    if ! grep -q 'usuario-fase-e' "$foo_conf" 2>/dev/null; then
        if printf 'usuario-fase-e\n' >> "$foo_conf" 2>/dev/null \
                && grep -q 'usuario-fase-e' "$foo_conf"; then
            ok "Fase E: modificación del usuario de este escenario aplicada al conffile"
        else
            bad "Fase E: no se pudo modificar el conffile de foo"
        fi
    else
        ok "Fase E: modificación del usuario de este escenario ya presente en el conffile"
    fi
    # Quitar un .dpkg-new heredado de la fase D para comprobar la creación
    # limpia del merge de 3 vías durante el upgrade nativo.
    rm -f "$PREFIX/etc/foo.conf.dpkg-new"
    foo_real=$(readlink -f "$PREFIX/bin/foo" 2>/dev/null || true)
    case "$foo_real" in
        "$FX_FOO_V1"/*) ok "Fase E: \$PREFIX/bin/foo enlaza al path v1" ;;
        *) bad "Fase E: \$PREFIX/bin/foo no enlaza al path v1 ('${foo_real:-?}')" ;;
    esac
    if [ -x "$FX_DEP_V1/bin/foo-dep" ] \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ] \
            && timeout 120 nix-store --query --requisites "$FX_FOO_V1" 2>/dev/null \
                | grep -qxF "$FX_DEP_V1"; then
        ok "Fase E: cierre y dependencia foo-dep presentes antes del upgrade"
    else
        bad "Fase E: cierre/dependencia foo-dep incompletos antes del upgrade"
    fi
    cnt=$(profile_element_count foo 2>/dev/null || true)
    if [ "$cnt" = "1" ] && [ "$(timeout 60 pkg list-installed 2>/dev/null | grep -cx 'foo' || true)" = "1" ] \
            && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V1"; then
        ok "Fase E: pkg list-installed/info ven una sola entrada foo v1"
    else
        bad "Fase E: pkg list-installed/info incoherentes antes del upgrade (elementos=${cnt:-?})"
    fi

    profile_generation_links "$profile" > "$links_up"
    gen_v1_e=$(profile_target "$profile" 2>/dev/null || true)

    # Upgrade real del perfil compartido por defecto SIN --profile:
    # `nix profile upgrade --all` (el preflight garantiza que ~/.nix-profile
    # resuelve exactamente a $PREFIX/nix/var/nix/profiles/default y que el
    # hook activa ese perfil).
    if ! fx_set_current "$FX_SNAP2"; then
        bad "Fase E: no se pudo activar snapshot v2 en current"
        return 1
    fi
    run_expect "nix profile upgrade --all (perfil default compartido v1->v2)" 1200 \
        nix profile upgrade --all
    expect_exact "Fase E: foo v2 ejecuta inmediatamente en la misma sesión sin reiniciar" \
        "foo-2" 60 foo
    foo_which=$(command -v foo 2>/dev/null || true)
    foo_real=$(readlink -f "$PREFIX/bin/foo" 2>/dev/null || true)
    if [ "$foo_which" = "$PREFIX/bin/foo" ] && [ "${PATH%%:*}" = "$PREFIX/bin" ] \
            && [ -x "$PREFIX/bin/foo" ]; then
        ok "Fase E: PATH/enlace de la sesión resuelven foo a \$PREFIX/bin/foo"
    else
        bad "Fase E: PATH/enlace de foo incorrectos (which='${foo_which:-?}', PATH='${PATH%%:*}', real='${foo_real:-?}')"
    fi
    case "$foo_real" in
        "$FX_FOO_V2"/*) ok "Fase E: \$PREFIX/bin/foo enlaza al store path v2" ;;
        *) bad "Fase E: \$PREFIX/bin/foo no enlaza al store path v2 ('${foo_real:-?}')" ;;
    esac
    cnt=$(profile_element_count foo 2>/dev/null || true)
    if profile_json_has_path "$FX_FOO_V2" && ! profile_json_has_path "$FX_FOO_V1" \
            && profile_json_provenance_ok "$FX_FOO_V2" "termux" "foo" \
            && [ "$cnt" = "1" ]; then
        ok "Fase E: perfil JSON contiene una sola entrada foo v2 con procedencia flake"
    else
        bad "Fase E: perfil JSON tras nix profile upgrade --all no refleja foo v2 única (elementos=${cnt:-?})"
    fi
    cnt=$(timeout 60 pkg list-installed 2>/dev/null | grep -cx 'foo' || true)
    if [ "$cnt" = "1" ] && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V2"; then
        ok "Fase E: pkg list-installed/info reflejan foo v2 y una sola entrada"
    else
        bad "Fase E: pkg list-installed/info no reflejan foo v2 única (entradas=${cnt:-?})"
    fi
    profile_generation_links "$profile" > "$links_after"
    if check_single_new_generation "$links_up" "$links_after" "$profile"; then
        ok "Fase E: nix profile upgrade --all deja exactamente una generación nueva y sin intermedias"
    else
        bad "Fase E: nix profile upgrade --all dejó generaciones inesperadas (esperado 1 nueva, 0 retiradas)"
    fi
    new_up_link=$(awk 'NR==FNR{seen[$0]=1;next} !($0 in seen){print; exit}' \
        "$links_up" "$links_after")
    gen_v2_e=$(profile_target "$profile" 2>/dev/null || true)
    if [ -n "$gen_v2_e" ] && [ "$gen_v2_e" != "$gen_v1_e" ]; then
        ok "Fase E: la generación activa cambió a un path v2 distinto"
    else
        bad "Fase E: la generación activa no cambió con nix profile upgrade --all"
    fi
    if [ ! -L "$foo_conf" ] && [ -f "$foo_conf" ] \
            && grep -q 'usuario-fase-e' "$foo_conf" \
            && grep -q 'foo-conf-1' "$foo_conf"; then
        ok "Fase E: conffile modificado por el usuario sobrevive a nix profile upgrade --all"
    else
        bad "Fase E: conffile del usuario perdido o corrupto tras nix profile upgrade --all"
    fi
    if [ ! -L "$PREFIX/etc/foo.conf.dpkg-new" ] \
            && [ -f "$PREFIX/etc/foo.conf.dpkg-new" ] \
            && grep -q 'foo-conf-2' "$PREFIX/etc/foo.conf.dpkg-new"; then
        ok "Fase E: merge de 3 vías escribió foo.conf.dpkg-new con el default v2"
    else
        bad "Fase E: falta foo.conf.dpkg-new con el default v2 (semántica 3 vías)"
    fi
    dep_from=$(head -n 1 "$FX_FOO_V2/etc/foo.dep" 2>/dev/null || true)
    if [ "$dep_from" = "$FX_DEP_V1" ] \
            && timeout 120 nix-store --query --requisites "$FX_FOO_V2" 2>/dev/null \
                | grep -qxF "$FX_DEP_V1" \
            && profile_json_has_path "$FX_DEP_V1" \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ]; then
        ok "Fase E: foo v2 conserva el cierre y la dependencia foo-dep tras upgrade"
    else
        bad "Fase E: cierre/dependencia foo-dep incoherentes tras nix profile upgrade --all"
    fi

    # Rollback cruzado 1: tras `nix profile upgrade`, `pkg rollback` vuelve a v1.
    run_expect "pkg rollback (Fase E: tras nix profile upgrade, v2->v1)" 900 pkg rollback
    expect_exact "Fase E: foo v1 vuelve tras pkg rollback" "foo-1" 60 foo
    cnt=$(profile_element_count foo 2>/dev/null || true)
    if profile_json_has_path "$FX_FOO_V1" && ! profile_json_has_path "$FX_FOO_V2" \
            && profile_json_provenance_ok "$FX_FOO_V1" "termux" "foo" \
            && [ "$cnt" = "1" ] \
            && [ "$(profile_target "$profile" 2>/dev/null || true)" = "$gen_v1_e" ] \
            && [ -n "$new_up_link" ] && [ -L "$prof_dir/$new_up_link" ]; then
        ok "Fase E: pkg rollback restaura el perfil/generación v1 y conserva la v2"
    else
        bad "Fase E: pkg rollback cruzado no restaura v1/generación"
    fi
    if [ "$(timeout 60 pkg list-installed 2>/dev/null | grep -cx 'foo' || true)" = "1" ] \
            && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V1" \
            && [ ! -L "$foo_conf" ] && grep -q 'usuario-fase-e' "$foo_conf" \
            && grep -q 'foo-conf-1' "$foo_conf" \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ]; then
        ok "Fase E: pkg list-installed/info, conffile y dependencia coherentes tras pkg rollback"
    else
        bad "Fase E: estado pkg/conffile/dependencia incoherente tras pkg rollback"
    fi
    # Dejar el escenario siguiente con el historial justo en v1 (retirar solo
    # la generación v2 aislada creada por esta prueba; no toca las previas).
    if [ -n "$new_up_link" ] && [ -L "$prof_dir/$new_up_link" ] \
            && [ "$(readlink "$profile" 2>/dev/null || true)" != "$new_up_link" ]; then
        rm -f "$prof_dir/$new_up_link"
    fi
    profile_generation_links "$profile" > "$links_after"
    if cmp -s "$links_up" "$links_after"; then
        ok "Fase E: historial de generaciones de vuelta al estado v1 previo al escenario 2"
    else
        bad "Fase E: historial con residuos tras limpiar la generación v2 del escenario 1"
    fi

    # Rollback cruzado 2: `pkg upgrade` y después `nix profile rollback` (sin
    # --profile) vuelve correctamente a la generación v1.
    run_expect "pkg upgrade (Fase E: fixture v1->v2, perfil compartido)" 900 pkg upgrade
    expect_exact "Fase E: foo v2 ejecuta tras pkg upgrade" "foo-2" 60 foo
    profile_generation_links "$profile" > "$links_after"
    if check_single_new_generation "$links_up" "$links_after" "$profile"; then
        ok "Fase E: pkg upgrade deja una sola generación nueva visible"
    else
        bad "Fase E: pkg upgrade dejó generaciones inesperadas en Fase E"
    fi
    new_pkg_link=$(awk 'NR==FNR{seen[$0]=1;next} !($0 in seen){print; exit}' \
        "$links_up" "$links_after")
    if profile_json_has_path "$FX_FOO_V2" && ! profile_json_has_path "$FX_FOO_V1" \
            && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V2" \
            && [ ! -L "$foo_conf" ] && grep -q 'usuario-fase-e' "$foo_conf"; then
        ok "Fase E: pkg upgrade ve foo v2 y preserva el conffile del usuario"
    else
        bad "Fase E: pkg upgrade no deja foo v2/conffile esperados"
    fi
    run_expect "nix profile rollback (Fase E: tras pkg upgrade, v2->v1)" 900 \
        nix profile rollback
    expect_exact "Fase E: foo v1 vuelve tras nix profile rollback" "foo-1" 60 foo
    cnt=$(profile_element_count foo 2>/dev/null || true)
    if profile_json_has_path "$FX_FOO_V1" && ! profile_json_has_path "$FX_FOO_V2" \
            && [ "$cnt" = "1" ] \
            && [ "$(profile_target "$profile" 2>/dev/null || true)" = "$gen_v1_e" ] \
            && [ -n "$new_pkg_link" ] && [ -L "$prof_dir/$new_pkg_link" ]; then
        ok "Fase E: nix profile rollback restaura el perfil/generación v1 tras pkg upgrade"
    else
        bad "Fase E: nix profile rollback cruzado no restaura v1/generación"
    fi
    if [ "$(timeout 60 pkg list-installed 2>/dev/null | grep -cx 'foo' || true)" = "1" ] \
            && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V1" \
            && [ ! -L "$foo_conf" ] && grep -q 'usuario-fase-e' "$foo_conf" \
            && grep -q 'foo-conf-1' "$foo_conf" \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ]; then
        ok "Fase E: pkg list-installed/info, conffile y dependencia coherentes tras nix profile rollback"
    else
        bad "Fase E: estado pkg/conffile/dependencia incoherente tras nix profile rollback"
    fi
    if [ -n "$new_pkg_link" ] && [ -L "$prof_dir/$new_pkg_link" ] \
            && [ "$(readlink "$profile" 2>/dev/null || true)" != "$new_pkg_link" ]; then
        rm -f "$prof_dir/$new_pkg_link"
    fi

    # Cierre y dependencias tras GC: el perfil v1 activo conserva el cierre
    # completo y dep; los paths v2 históricos referenciados siguen enteros.
    run_expect "nix store gc (Fase E: cierre y dependencias)" 1200 nix store gc
    expect_exact "Fase E: foo v1 ejecuta tras nix store gc" "foo-1" 60 foo
    if [ "$(readlink -f "$PREFIX/bin/foo" 2>/dev/null || true)" = "$FX_FOO_V1/bin/foo" ] \
            && [ -x "$FX_DEP_V1/bin/foo-dep" ] \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ] \
            && timeout 120 nix-store --query --requisites "$FX_FOO_V1" 2>/dev/null \
                | grep -qxF "$FX_DEP_V1"; then
        ok "Fase E: foo v1 y foo-dep completos tras nix store gc"
    else
        bad "Fase E: foo v1/foo-dep incompletos tras nix store gc"
    fi
    local -a pe_active_paths=()
    mapfile -t pe_active_paths < <(profile_json_paths 2>/dev/null || true)
    local pe_missing=0 pe_path
    if [ ${#pe_active_paths[@]} -gt 0 ]; then
        while IFS= read -r pe_path; do
            [ -n "$pe_path" ] || continue
            [ -e "$pe_path" ] || { pe_missing=1; echo "Fase E: path activo ausente tras GC: $pe_path"; }
        done < <(timeout 120 nix-store --query --requisites "${pe_active_paths[@]}" 2>/dev/null || true)
    else
        pe_missing=1
    fi
    if [ "$pe_missing" -eq 0 ]; then
        ok "Fase E: cierre completo del perfil activo tras nix store gc"
    else
        bad "Fase E: cierre incompleto del perfil activo tras nix store gc"
    fi
    if [ -x "$FX_FOO_V2/bin/foo" ] && [ "$("$FX_FOO_V2/bin/foo" 2>/dev/null)" = "foo-2" ] \
            && [ -x "$FX_DEP_V1/bin/foo-dep" ]; then
        ok "Fase E: generación v2 histórica y su dependencia conservadas por GC"
    else
        bad "Fase E: generación v2 histórica o dependencia no sobrevive a GC"
    fi

    # Recuperación ante interrupción: SIGKILL durante `nix profile upgrade --all`
    # sobre el perfil compartido, sin lock huérfano y con reintento que converge.
    local ilog="$HOME/android-full-phase-e-interrupt.log"
    local links_int_before="$HOME/android-full-phase-e-links-before-interrupt.txt"
    local links_int_after="$HOME/android-full-phase-e-links-after-interrupt.txt"
    local delay=${INTERRUPT_DELAY:-3}
    local pid interrupted=0 use_setsid=0 int_gen='' int_foo='' cnt_int=''
    : > "$ilog"
    profile_generation_links "$profile" > "$links_int_before"
    gen_v1_e=$(profile_target "$profile" 2>/dev/null || true)
    echo "== Fase E: interrupción nix profile upgrade --all con SIGKILL tras ${delay}s"
    if command -v setsid >/dev/null 2>&1; then
        use_setsid=1
        setsid nix profile upgrade --all > "$ilog" 2>&1 &
    else
        nix profile upgrade --all > "$ilog" 2>&1 &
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
        ok "Fase E: nix profile upgrade --all interrumpido con SIGKILL"
    else
        if [ "$("$PREFIX/bin/foo" 2>/dev/null)" = "foo-2" ]; then
            skip "Fase E: nix profile upgrade --all terminó antes del SIGKILL (foo v2); interrupción no reproducible en este AVD"
        else
            bad "Fase E: nix profile upgrade --all terminó antes del SIGKILL con estado inesperado"
            tail -n 10 "$ilog" 2>/dev/null || true
        fi
    fi
    if locks_free "$profile.lock" "$state_lock"; then
        ok "Fase E: sin locks huérfanos (perfil/estado) tras la interrupción"
    else
        bad "Fase E: queda un lock huérfano tras la interrupción"
    fi
    if timeout 60 nix profile list --json > "$HOME/android-full-phase-e-after-int.json" 2>/dev/null; then
        ok "Fase E: perfil legible tras la interrupción y sin bloqueo de lock"
    else
        bad "Fase E: nix profile list --json bloqueado o ilegible tras la interrupción"
    fi
    int_gen=$(profile_target "$profile" 2>/dev/null || true)
    if [ -n "$int_gen" ] && [ -d "$int_gen" ] && [ -f "$int_gen/manifest.json" ]; then
        ok "Fase E: generación activa íntegra tras la interrupción"
    else
        bad "Fase E: generación activa a medias o ausente tras la interrupción"
    fi
    int_foo=$("$PREFIX/bin/foo" 2>/dev/null || true)
    case "$int_foo" in
        foo-1|foo-2) ok "Fase E: foo ejecutable coherente tras la interrupción ($int_foo)" ;;
        *) bad "Fase E: foo no ejecuta coherentemente tras la interrupción ('${int_foo:-?}')" ;;
    esac
    if [ ! -L "$foo_conf" ] && [ -f "$foo_conf" ] \
            && grep -q 'usuario-fase-e' "$foo_conf"; then
        ok "Fase E: conffile regular con modificación del usuario tras la interrupción"
    else
        bad "Fase E: conffile del usuario incoherente tras la interrupción"
    fi
    run_expect "nix profile upgrade --all (Fase E: reintento tras interrupción)" 1200 \
        nix profile upgrade --all
    expect_exact "Fase E: foo v2 ejecuta tras el reintento de recuperación" "foo-2" 60 foo
    profile_generation_links "$profile" > "$links_int_after"
    if check_single_new_generation "$links_int_before" "$links_int_after" "$profile"; then
        ok "Fase E: recuperación converge a una sola generación v2 íntegra"
    else
        bad "Fase E: recuperación deja generaciones residuales o no converge"
    fi
    cnt_int=$(profile_element_count foo 2>/dev/null || true)
    if profile_json_has_path "$FX_FOO_V2" && ! profile_json_has_path "$FX_FOO_V1" \
            && [ "$cnt_int" = "1" ] \
            && [ "$(timeout 60 pkg list-installed 2>/dev/null | grep -cx 'foo' || true)" = "1" ] \
            && timeout 60 pkg info foo 2>/dev/null | grep -qF "instalado: $FX_FOO_V2" \
            && [ ! -L "$foo_conf" ] && grep -q 'usuario-fase-e' "$foo_conf" \
            && [ "$("$PREFIX/bin/foo-dep" 2>/dev/null)" = "foo-dep-1.0" ] \
            && timeout 120 nix-store --query --requisites "$FX_FOO_V2" 2>/dev/null \
                | grep -qxF "$FX_DEP_V1"; then
        ok "Fase E: perfil, pkg, enlaces, conffile y cierre coherentes tras recuperación"
    else
        bad "Fase E: estado incoherente tras recuperación de la interrupción"
    fi
    if locks_free "$profile.lock" "$state_lock"; then
        ok "Fase E: sin locks retenidos tras el reintento"
    else
        bad "Fase E: queda un lock retenido tras el reintento"
    fi
}

phase_e_checks() {
    echo "== Fase E: perfil compartido por defecto con nix profile upgrade --all"
    local profile="$PREFIX/nix/var/nix/profiles/default"
    local home_profile="$HOME/.nix-profile"
    local conf_dir="$PREFIX/nix/etc"
    local current_link="$conf_dir/current"
    local state_dir="$PREFIX/nix/var/lib/termux-nix"
    local state_lock="$state_dir/lock.flock"
    local prof_target='' home_target='' json1='' json2=''

    if [ -z "$FX_ROOT" ] || [ -z "$FX_SNAP1" ] || [ -z "$FX_SNAP2" ] \
            || [ -z "$FX_FOO_V1" ] || [ -z "$FX_FOO_V2" ] || [ -z "$FX_DEP_V1" ]; then
        bad "Fase E: fixtures v1/v2 de la fase D no disponibles"
        return 1
    fi
    # Preflight del perfil por defecto compartido: `nix profile` sin --profile
    # resuelve ~/.nix-profile; debe apuntar exactamente al mismo perfil que
    # $PREFIX/nix/var/nix/profiles/default y el hook debe activar ese perfil.
    prof_target=$(profile_target "$profile" 2>/dev/null || true)
    home_target=$(readlink -f "$home_profile" 2>/dev/null || true)
    if [ -L "$home_profile" ] && [ -n "$prof_target" ] && [ -n "$home_target" ] \
            && [ "$home_target" = "$prof_target" ]; then
        ok "Fase E preflight: \$HOME/.nix-profile resuelve al perfil default compartido ($prof_target)"
    else
        bad "Fase E preflight: \$HOME/.nix-profile (${home_target:-?}) no coincide con $profile (${prof_target:-?})"
        return 1
    fi
    if timeout 60 nix profile list --json > "$HOME/android-full-phase-e-preflight-home.json" 2>/dev/null \
            && timeout 60 nix profile list --profile "$profile" --json \
                > "$HOME/android-full-phase-e-preflight-default.json" 2>/dev/null; then
        json1=$(sha256sum "$HOME/android-full-phase-e-preflight-home.json" | awk '{print $1}')
        json2=$(sha256sum "$HOME/android-full-phase-e-preflight-default.json" | awk '{print $1}')
        if [ -n "$json1" ] && [ "$json1" = "$json2" ]; then
            ok "Fase E preflight: nix profile list sin --profile coincide con --profile default"
        else
            bad "Fase E preflight: nix profile list sin --profile difiere de --profile default"
            return 1
        fi
    else
        bad "Fase E preflight: no se pudo listar el perfil default con/sin --profile"
        return 1
    fi
    if [ -x "$PREFIX/nix/bin/termux-nix-profile-hook" ] \
            && [ -z "${TERMUX_NIX_ACTIVATED_PROFILE:-}" ] \
            && [ -z "${TERMUX_NIX_NO_ACTIVATE:-}" ] \
            && [ -z "${TERMUX_NIX_PROFILE_LOCKED:-}" ]; then
        ok "Fase E preflight: hook del port presente y sin overrides que desvíen la activación"
    else
        bad "Fase E preflight: hook ausente o variables TERMUX_NIX_* que desvían el perfil/activación"
        return 1
    fi
    if [ -n "$prof_target" ] && [ -d "$prof_target" ] && [ -f "$prof_target/manifest.json" ] \
            && [ -n "$(cat "$state_dir/activation.current" 2>/dev/null || true)" ] \
            && [ "$(cat "$state_dir/activation.current" 2>/dev/null || true)" = "$prof_target" ] \
            && [ -f "$state_dir/activation.tsv" ] \
            && [ ! -L "$PREFIX/etc/foo.conf" ] && [ -f "$PREFIX/etc/foo.conf" ]; then
        ok "Fase E preflight: estado inicial coherente (perfil/activation/conffile)"
    else
        bad "Fase E preflight: estado inicial incoherente (perfil='$prof_target', activation='$(cat "$state_dir/activation.current" 2>/dev/null || true)')"
        return 1
    fi

    PE_ROOT=$(mktemp -d "$HOME/android-full-phase-e.XXXXXX") || {
        bad "Fase E: no se pudo crear directorio de respaldo en \$HOME"
        return 1
    }
    PE_PROFILE=$profile
    PE_CURRENT_LINK=$current_link
    PE_STATE_DIR=$state_dir
    PE_PROFILE_LINK=$(readlink "$profile" 2>/dev/null || true)
    PE_SAVED_GEN=$(profile_target "$profile" 2>/dev/null || true)
    PE_SAVED_ACTIVE=$(cat "$state_dir/activation.current" 2>/dev/null || true)
    PE_ORIG_CURRENT=$(readlink "$current_link" 2>/dev/null || true)
    profile_generation_links "$profile" > "$PE_ROOT/links-before.txt"
    if [ -f "$state_dir/activation.tsv" ]; then
        cp -p "$state_dir/activation.tsv" "$PE_ROOT/activation.tsv"
    else
        : > "$PE_ROOT/activation.tsv.absent"
    fi
    cp -p "$PREFIX/etc/foo.conf" "$PE_ROOT/foo.conf"
    if [ -e "$PREFIX/etc/foo.conf.dpkg-new" ]; then
        cp -p "$PREFIX/etc/foo.conf.dpkg-new" "$PE_ROOT/foo.conf.dpkg-new"
    else
        : > "$PE_ROOT/foo.conf.dpkg-new.absent"
    fi
    if [ -z "$PE_PROFILE_LINK" ] || [ -z "$PE_SAVED_GEN" ] || [ -z "$PE_SAVED_ACTIVE" ] \
            || [ -z "$PE_ORIG_CURRENT" ]; then
        bad "Fase E: no se pudo respaldar el estado inicial (perfil/current/activation)"
        return 1
    fi
    PE_ACTIVE=1
    trap phase_e_restore EXIT
    phase_e_run
    phase_e_restore report
    trap - EXIT
}

if [ "$PHASE_C" -eq 1 ]; then
    phase_c_checks
    phase_d_checks
    phase_e_checks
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
    NIX_CONFIG="${NIX_CONFIG:-}" \
    "$PREFIX/bin/bash" -l "$SELF" --phase-c
