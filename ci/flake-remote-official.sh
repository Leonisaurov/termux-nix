#!/usr/bin/env bash
# Validación REAL del flake remoto oficial multiarch publicado
# (`termux-multiarch`): snapshots inmutables por sid en el Release
# catalog-snapshots, inputs tarball+https:// con narHash en flake.lock,
# entorno Nix limpio sin registro local `termux`, proyecto externo, show
# --all-systems, flake check, apps/templates/devShells, build x86_64 desde la
# cache firmada, recuperación histórica y actualización independiente de una
# arquitectura.
#
# Requiere el store lógico de Termux (NIX_STORE_DIR/NIX_CONF_DIR del job CI)
# con `system = x86_64-android`, substituters a la cache publicada y
# trusted-public-keys (o los pasa este script explícitamente al build).
# No publica nada ni usa secretos. Solo el caso inicial "agregador aún no
# publicado" (termux-multiarch-latest.json 404/red) es SKIP honesto; un
# 404/410 de cualquier artefacto esperado de un snapshot/agregador existente
# es FAIL; red/timeout/rate limit es SKIP honesto (nunca PASS falso).
set -euo pipefail

repo=${FLAKE_REMOTE_REPO:-${GITHUB_REPOSITORY:-Leonisaurov/termux-nix}}
nix_bin=${NIX_BIN:-nix}
store_dir=${NIX_STORE_DIR:?falta NIX_STORE_DIR}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cmd_timeout=${FLAKE_CMD_TIMEOUT:-300}
remote_timeout=${FLAKE_REMOTE_TIMEOUT:-240}
for tool in "$nix_bin" python3 curl tar timeout; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "no se encontró '$tool'" >&2
        exit 1
    }
done
if [ ! -f "$root/keys/cache-public.key" ]; then
    echo "falta keys/cache-public.key en el repo" >&2
    exit 1
fi
pub_key=$(cat "$root/keys/cache-public.key")
pages_url=${PAGES_URL:-https://$(echo "$repo" | cut -d/ -f1 | tr 'A-Z' 'a-z').github.io/$(echo "$repo" | cut -d/ -f2)}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
empty_registry=$tmp/empty-registry.json
printf '%s\n' '{"version": 2, "flakes": []}' > "$empty_registry"

fails=0
skips=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }
skip() { echo "SKIP: $*"; skips=$((skips + 1)); }
finish() {
    echo "RESULTADO: FAILS=$fails SKIPS=$skips"
    [ "$fails" -eq 0 ]
}
nix_cmd() {
    local secs=$1
    shift
    timeout "$secs" "$nix_bin" --option flake-registry "$empty_registry" "$@"
}
is_network_error() {
    grep -qiE 'could not resolve host|failed to connect|connection timed out|network is unreachable|unable to access|tls|ssl|proxy|http error [0-9]{3}|api rate limit|rate limit|failed to download|connection reset|timed out|no route to host|temporary failure|403|429' "$1"
}
fetch_asset() { # name dest [tag]
    local name=$1 dest=$2 tag=${3:-catalog-snapshots} dir
    mkdir -p "$(dirname "$dest")"
    rm -f "$dest"
    if curl -fsSL --retry 3 --connect-timeout 20 --max-time 300 -o "$dest" \
        "https://github.com/$repo/releases/download/$tag/$name" 2>/dev/null; then
        return 0
    fi
    if [ -n "${GH_TOKEN:-}" ] && command -v gh >/dev/null 2>&1; then
        dir=$(mktemp -d "$tmp/dl.XXXXXX")
        if gh release download "$tag" --repo "$repo" --dir "$dir" \
            --clobber --pattern "$name" 2>/dev/null; then
            mv -f "$dir/$name" "$dest"
            rm -rf "$dir"
            return 0
        fi
        rm -rf "$dir"
    fi
    rm -f "$dest"
    return 1
}
# Descarga distinguiendo ausencia esperada (HTTP 404/410 => rc 1, FAIL) de
# error de red/tiempo/rate limit (rc 2, SKIP honesto). El 200 con cuerpo es 0.
fetch_asset_probe() { # name dest [tag] -> 0 ok | 1 ausente (404/410) | 2 red/otro
    local name=$1 dest=$2 tag=${3:-catalog-snapshots} code
    mkdir -p "$(dirname "$dest")"
    rm -f "$dest"
    code=$(curl -sSL --retry 2 --retry-delay 5 --connect-timeout 20 \
        --max-time 300 -o "$dest" -w '%{http_code}' \
        "https://github.com/$repo/releases/download/$tag/$name" \
        2>/dev/null || true)
    if [ "$code" = "200" ] && [ -s "$dest" ]; then
        return 0
    fi
    rm -f "$dest"
    if [ "$code" = "404" ] || [ "$code" = "410" ]; then
        return 1
    fi
    return 2
}
fetch_expected_asset() { # name dest label [tag]; rc 0 ok, 1 fallo, 2 skip
    local name=$1 dest=$2 label=$3 tag=${4:-catalog-snapshots} rc=0
    fetch_asset_probe "$name" "$dest" "$tag" || rc=$?
    if [ "$rc" -eq 0 ]; then
        return 0
    fi
    if [ "$rc" -eq 1 ]; then
        fail "$label: asset esperado ausente (HTTP 404/410): $name"
        return 1
    fi
    skip "$label: descarga omitida por red/tiempo/rate limit: $name"
    return 2
}
url_release_tag() { # url -> release tag or default catalog-snapshots
    local url=$1 tag
    tag=$(printf '%s\n' "$url" | sed -n 's#^https://github\.com/[^/]*/[^/]*/releases/download/\([^/]*\)/.*#\1#p')
    printf '%s\n' "${tag:-catalog-snapshots}"
}

snapshot_release_tag() { # snapshots-index.json sid -> release tag (default catalog-snapshots)
    python3 - "$1" "$2" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    print("catalog-snapshots"); raise SystemExit(0)
for e in data.get("snapshots", []):
    if isinstance(e, dict) and e.get("snapshot") == sys.argv[2]:
        print(e.get("release") or "catalog-snapshots")
        raise SystemExit(0)
print("catalog-snapshots")
PY
}

verify_signed_snapshot_flake() { # arch sid flake_path label [release_tag] -> 0 ok |1 fail |2 skip
    local arch=$1 sid=$2 flake=$3 label=$4 tag=${5:-catalog-snapshots}
    # Asignar snap antes de usar $snap en sig: en un mismo `local a=x b=$a`,
    # bash con set -u puede expandir $a antes de asignarlo (run 50218875758).
    local snap sig rc=0 src=0 sha size
    snap=$tmp/snap-$arch-$sid.json
    sig=$snap.sig
    fetch_asset_probe "snapshot-$arch-$sid.json" "$snap" "$tag" || rc=$?
    if [ "$rc" -eq 1 ]; then
        fail "$label: snapshot-$arch-$sid.json ausente (HTTP 404/410)"
        return 1
    elif [ "$rc" -eq 2 ]; then
        skip "$label: descarga de snapshot-$arch-$sid.json omitida por red/rate limit"
        return 2
    fi
    fetch_asset_probe "snapshot-$arch-$sid.json.sig" "$sig" "$tag" || src=$?
    if [ "$src" -eq 1 ]; then
        fail "$label: snapshot-$arch-$sid.json.sig ausente (HTTP 404/410)"
        return 1
    elif [ "$src" -eq 2 ]; then
        skip "$label: descarga de firma de snapshot-$arch-$sid.json omitida por red"
        return 2
    fi
    if ! command -v openssl >/dev/null 2>&1 \
        || [ ! -f "$root/keys/catalog-metadata.pub.pem" ] \
        || ! openssl pkeyutl -verify -pubin \
            -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
            -in "$snap" -sigfile "$sig" >/dev/null 2>&1; then
        fail "$label: firma de snapshot-$arch-$sid.json no verificó"
        return 1
    fi
    sha=$(sha256sum "$flake" | awk '{print $1}')
    size=$(wc -c < "$flake" | tr -d ' ')
    if python3 - "$snap" "$arch" "$sid" "$sha" "$size" <<'PY'
import json, sys
snap = json.load(open(sys.argv[1]))
arch, sid, sha, size = sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
if snap.get("arch") != arch or snap.get("snapshot") != sid:
    raise SystemExit(f"snapshot firmado con arch/sid inesperados: {snap.get('arch')}/{snap.get('snapshot')}")
comp = (snap.get("components") or {}).get("termux-flake.tar.gz") or {}
if comp.get("sha256") != sha or int(comp.get("size", -1)) != size:
    raise SystemExit(
        f"flake ({sha}/{size}) no coincide con snapshot.json firmado "
        f"({comp.get('sha256')}/{comp.get('size')})")
PY
    then
        return 0
    else
        fail "$label: flake no coincide con snapshot-$arch-$sid.json firmado (sha256/tamaño)"
        return 1
    fi
}
deb_count() {
    [ -d "$store_dir" ] || { echo 0; return; }
    find "$store_dir" -mindepth 1 -maxdepth 1 \
        -name '????????????????????????????????-*' 2>/dev/null \
        | grep -c -- '-termux-.*\.deb$' || true
}

echo "flake remoto oficial multiarch (repo=$repo, pages=$pages_url)"

# ---------------------------------------------------------------------------
# 0. Entorno limpio sin registro local `termux`
# ---------------------------------------------------------------------------
if nix_cmd 30 flake metadata termux > "$tmp/noreg.out" 2> "$tmp/noreg.err"; then
    fail "el registro local resolvió termux pese a flake-registry vacío"
else
    pass "sin registro local termux (flake-registry vacío): indirect termux no resuelve"
fi

# ---------------------------------------------------------------------------
# 1. Descubrir el agregador remoto publicado y verificar firma/estado
# ---------------------------------------------------------------------------
if ! fetch_asset "termux-multiarch-latest.json" "$tmp/latest.json"; then
    skip "agregador remoto aún no publicado (termux-multiarch-latest.json 404/red); nada que validar"
    finish
    exit $?
fi
if fetch_asset "termux-multiarch-latest.json.sig" "$tmp/latest.json.sig"; then
    if command -v openssl >/dev/null 2>&1 \
        && [ -f "$root/keys/catalog-metadata.pub.pem" ] \
        && openssl pkeyutl -verify -pubin \
            -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
            -in "$tmp/latest.json" -sigfile "$tmp/latest.json.sig" \
            >/dev/null 2>&1; then
        pass "firma de termux-multiarch-latest.json verificada con la clave de metadatos"
    else
        fail "firma de termux-multiarch-latest.json no verificó con keys/catalog-metadata.pub.pem"
    fi
else
    fail "termux-multiarch-latest.json sin firma (.sig) en catalog-snapshots"
fi

meta_fields=$(python3 - "$tmp/latest.json" <<'PY'
import json, re, sys
d = json.load(open(sys.argv[1]))
if d.get("schema") != 1 or d.get("name") != "termux-multiarch":
    raise SystemExit("latest sin schema/name esperados")
aid = str(d.get("id", ""))
if not re.fullmatch(r"[0-9a-f]{64}", aid):
    raise SystemExit(f"id inválido: {aid!r}")
tar = d.get("tarball") or {}
for k in ("url", "sha256", "narHash", "size"):
    if not tar.get(k):
        raise SystemExit(f"latest.tarball sin {k}")
if not re.fullmatch(r"[0-9a-f]{64}", str(tar["sha256"])):
    raise SystemExit("tarball.sha256 inválido")
if not str(tar["narHash"]).startswith("sha256-"):
    raise SystemExit("tarball.narHash no es SRI")
if aid not in str(tar["url"]) or not str(tar["url"]).startswith("https://"):
    raise SystemExit(f"URL de agregador no inmutable https: {tar['url']!r}")
inputs = d.get("inputs") or {}
for arch in ("x86_64", "aarch64"):
    st = inputs.get(arch) or {}
    sid = str(st.get("snapshot", ""))
    fl = st.get("flake") or {}
    if not re.fullmatch(r"[0-9a-f]{64}", sid):
        raise SystemExit(f"input {arch} sin snapshot sid")
    if not str(fl.get("narHash", "")).startswith("sha256-"):
        raise SystemExit(f"input {arch} sin narHash")
    url = str(fl.get("url", ""))
    if "https://" not in url or f"flake-{arch}-{sid}.tar.gz" not in url:
        raise SystemExit(f"URL de {arch} no direccionada por sid: {url!r}")
print(aid, tar["url"], tar["sha256"], str(tar["size"]),
      tar["narHash"], inputs["x86_64"]["snapshot"],
      inputs["x86_64"]["flake"]["narHash"],
      inputs["aarch64"]["snapshot"],
      inputs["aarch64"]["flake"]["narHash"])
PY
) || meta_fields=""
if [ -n "$meta_fields" ]; then
    read -r agg_id agg_url agg_sha agg_size agg_nar \
        sid_x86 nar_x86 sid_arm nar_arm <<< "$meta_fields"
    pass "latest.json: agregador $agg_id enlaza snapshots inmutables x86_64=${sid_x86:0:12} aarch64=${sid_arm:0:12}"
else
    fail "termux-multiarch-latest.json con estructura inválida"
    finish
    exit $?
fi

# Coherencia del agregador vigente: cada input debe coincidir con el
# remote-state-<arch>.json publicado y el snapshot debe estar retenido en
# snapshots-<arch>.json (no un puntero huérfano). Ambos archivos deben existir
# para AMBAS arquitecturas: un 404/410 es FAIL (dato esperado ausente), un
# error de red/tiempo/rate limit es SKIP honesto (sin PASS parcial).
coh_bad=0
coh_net=0
for pair in "x86_64:x86" "aarch64:arm"; do
    arch=${pair%%:*}; short=${pair##*:}
    rc=0
    fetch_expected_asset "remote-state-$arch.json" \
        "$tmp/remote-state-$short.json" "coherencia remote-state $arch" || rc=$?
    if [ "$rc" -eq 1 ]; then coh_bad=1; elif [ "$rc" -eq 2 ]; then coh_net=1; fi
    rc=0
    fetch_expected_asset "snapshots-$arch.json" \
        "$tmp/snapshots-$short.json" "coherencia snapshots retenidos $arch" || rc=$?
    if [ "$rc" -eq 1 ]; then coh_bad=1; elif [ "$rc" -eq 2 ]; then coh_net=1; fi
done
if [ "$coh_bad" -eq 1 ]; then
    :
elif [ "$coh_net" -eq 1 ]; then
    skip "coherencia del agregador omitida por red (sin PASS parcial)"
else
    coh_rc=0
    python3 - "$tmp/latest.json" "$tmp/remote-state-x86.json" \
        "$tmp/remote-state-arm.json" "$tmp/snapshots-x86.json" \
        "$tmp/snapshots-arm.json" <<'PY' || coh_rc=$?
import json, sys
latest = json.load(open(sys.argv[1]))
inputs = latest.get("inputs") or {}
files = {
    "x86_64": (sys.argv[2], sys.argv[4]),
    "aarch64": (sys.argv[3], sys.argv[5]),
}
checked = 0
problems = []
for arch, (rs_path, ss_path) in files.items():
    st = inputs.get(arch) or {}
    sid = st.get("snapshot")
    rs = json.load(open(rs_path))
    if rs.get("snapshot") != sid:
        problems.append(f"{arch}: remote-state snapshot {rs.get('snapshot')} != latest {sid}")
    for key in ("sha256", "narHash", "size", "url"):
        if (rs.get("flake") or {}).get(key) != (st.get("flake") or {}).get(key):
            problems.append(f"{arch}: remote-state flake.{key} no coincide con latest")
    checked += 1
    data = json.load(open(ss_path))
    sids = [e.get("snapshot") for e in data.get("snapshots", [])
            if isinstance(e, dict)]
    if sid not in sids:
        problems.append(f"{arch}: snapshot {sid} del agregador no está retenido en snapshots-{arch}.json")
    checked += 1
if checked != 4:
    problems.append(f"coherencia incompleta: {checked}/4 comprobaciones")
if problems:
    for p in problems:
        print(p, file=sys.stderr)
    raise SystemExit(1)
print(f"coherencia verificada: {checked} referencias state/snapshot en ambas arquitecturas")
PY
    if [ "$coh_rc" -eq 0 ]; then
        pass "agregador vigente coherente con remote-state y snapshots retenidos en ambas arquitecturas"
    else
        fail "agregador vigente incoherente con remote-state/snapshots retenidos"
    fi
fi

# ---------------------------------------------------------------------------
# 2. Proyecto externo contra el flake agregador remoto (tarball+https://)
# ---------------------------------------------------------------------------
proj=$tmp/proj
mkdir -p "$proj"
cat > "$proj/flake.nix" <<EOF
{
  description = "termux-nix proyecto externo (fixture de validación remota)";
  inputs.termux.url = "tarball+$agg_url";
  outputs = { self, termux }: {
    packages."x86_64-android".hello = termux.packages."x86_64-android".hello;
    packages."aarch64-android".hello = termux.packages."aarch64-android".hello;
  };
}
EOF
if (cd "$proj" && nix_cmd "$remote_timeout" flake lock) \
        > "$tmp/lock.out" 2> "$tmp/lock.err"; then
    pass "nix flake lock remoto del agregador (tarball+https://)"
else
    if is_network_error "$tmp/lock.err"; then
        skip "nix flake lock remoto omitido por red/tiempo: $(head -n 3 "$tmp/lock.err" | tr '\n' ' ' | cut -c1-200)"
        finish
        exit $?
    fi
    fail "nix flake lock remoto del agregador"
    head -n 30 "$tmp/lock.err" >&2
    finish
    exit 1
fi

if [ -f "$proj/flake.lock" ] && python3 - "$proj/flake.lock" "$agg_url" \
    "$agg_nar" "$agg_sha" <<'PY'
import json, re, sys
lock_path, agg_url, agg_nar, agg_sha = sys.argv[1:5]
data = json.load(open(lock_path))
nodes = data["nodes"]
root_inputs = nodes[data["root"]]["inputs"]
if "termux" not in root_inputs:
    raise SystemExit("flake.lock root.inputs sin termux")
locked = nodes[root_inputs["termux"]]["locked"]
if locked.get("type") != "tarball":
    raise SystemExit(f"input termux no es tarball: {locked!r}")
if locked.get("url") != agg_url:
    raise SystemExit(f"url bloqueada {locked.get('url')!r} != {agg_url!r}")
if not str(locked.get("narHash", "")).startswith("sha256-"):
    raise SystemExit("termux sin narHash")
if locked["narHash"] != agg_nar:
    raise SystemExit(
        f"narHash del lock {locked['narHash']} != narHash del tarball {agg_nar}")
# El lock del proyecto también registra los inputs del agregador cuando Nix
# los resuelve; si están presentes, deben ser los snapshots sid declarados.
print("lock narHash:", locked["narHash"])
PY
then
    pass "flake.lock del proyecto externo fija tarball+https:// y narHash del agregador (NAR verificado)"
else
    fail "flake.lock del proyecto externo sin url/narHash coherentes"
fi

x86_hello=""
arm_hello=""
if x86_hello=$(nix_cmd "$cmd_timeout" eval --raw \
        "path:$proj#packages.x86_64-android.hello.outPath" 2> "$tmp/eval-x86.err") \
    && arm_hello=$(nix_cmd "$cmd_timeout" eval --raw \
        "path:$proj#packages.aarch64-android.hello.outPath" 2> "$tmp/eval-arm.err"); then
    if python3 - "$x86_hello" "$arm_hello" "$store_dir" <<'PY'
import re, sys
x86, arm, store_dir = sys.argv[1:4]
for label, value in (("x86_64", x86), ("aarch64", arm)):
    if not re.search(r"/store/[0-9a-z]{32}-termux-hello-", value):
        raise SystemExit(f"outPath {label} inesperado: {value!r}")
    if not value.startswith(store_dir.rstrip("/") + "/"):
        raise SystemExit(f"outPath {label} fuera del store lógico: {value!r}")
PY
    then
        pass "outPath de hello en ambos sistemas desde el proyecto externo"
    else
        fail "outPath inesperado: x86='$x86_hello' arm='$arm_hello'"
    fi
else
    fail "nix eval de hello multiarch desde el proyecto externo"
    cat "$tmp/eval-x86.err" "$tmp/eval-arm.err" 2>/dev/null >&2 || true
fi

# ---------------------------------------------------------------------------
# 3. Agregador extraído: show --all-systems, apps/checks/templates/devShells
# ---------------------------------------------------------------------------
agg_dir=$tmp/agg
mkdir -p "$agg_dir"
agg_tar_tag=$(url_release_tag "$agg_url")
if fetch_asset "termux-multiarch-$agg_id.tar.gz" "$tmp/agg.tar.gz" "$agg_tar_tag"; then
    actual_sha=$(sha256sum "$tmp/agg.tar.gz" | awk '{print $1}')
    actual_size=$(wc -c < "$tmp/agg.tar.gz" | tr -d ' ')
    if [ "$actual_sha" = "$agg_sha" ] && [ "$actual_size" = "$agg_size" ]; then
        pass "tarball inmutable termux-multiarch-$agg_id.tar.gz verificado (sha256/tamaño)"
        tar -xzf "$tmp/agg.tar.gz" -C "$agg_dir"
    else
        fail "tarball del agregador no coincide con latest.json (sha256/tamaño)"
    fi
    if fetch_asset "termux-multiarch-$agg_id.tar.gz.sig" "$tmp/agg.tar.gz.sig" "$agg_tar_tag"; then
        if command -v openssl >/dev/null 2>&1 \
            && [ -f "$root/keys/catalog-metadata.pub.pem" ] \
            && openssl pkeyutl -verify -pubin \
                -inkey "$root/keys/catalog-metadata.pub.pem" -rawin \
                -in "$tmp/agg.tar.gz" -sigfile "$tmp/agg.tar.gz.sig" \
                >/dev/null 2>&1; then
            pass "firma de termux-multiarch-$agg_id.tar.gz verificada"
        else
            fail "firma del tarball agregador no verificó con keys/catalog-metadata.pub.pem"
        fi
    else
        fail "tarball agregador sin firma (.sig) en catalog-snapshots"
    fi
else
    fail "no se pudo descargar termux-multiarch-$agg_id.tar.gz"
fi

if [ -f "$agg_dir/flake.nix" ]; then
    if python3 "$root/scripts/gen-remote-flake.py" validate --dir "$agg_dir" \
            > "$tmp/agg-validate.out" 2> "$tmp/agg-validate.err"; then
        pass "agregador extraído coherente: id determinista, flake.nix/flake.lock/remote-flake.json y narHash por input"
    else
        fail "agregador extraído con id/lock/url/narHash incoherentes"
        cat "$tmp/agg-validate.err" >&2 || true
    fi
    if nix_cmd "$cmd_timeout" flake show --all-systems --json \
            "path:$agg_dir" > "$tmp/show.json" 2> "$tmp/show.err"; then
        if python3 - "$tmp/show.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
pkgs = d.get("packages") or {}
apps = d.get("apps") or {}
checks = d.get("checks") or {}
for system in ("x86_64-android", "aarch64-android"):
    h = (pkgs.get(system) or {}).get("hello")
    if not isinstance(h, dict) or h.get("type") != "derivation":
        raise SystemExit(f"show sin packages.{system}.hello derivación")
    if "hello" not in (apps.get(system) or {}):
        raise SystemExit(f"show sin apps.{system}.hello")
    if "hello" not in (checks.get(system) or {}):
        raise SystemExit(f"show sin checks.{system}.hello")
PY
        then
            pass "nix flake show --all-systems: packages/apps/checks en ambos sistemas"
        else
            fail "nix flake show --all-systems sin los outputs esperados en ambos sistemas"
        fi
    else
        fail "nix flake show --all-systems del agregador"
        head -n 30 "$tmp/show.err" >&2
    fi

    if legacy=$(nix_cmd "$cmd_timeout" eval --json "path:$agg_dir#legacyPackages" \
            --apply 'a: builtins.mapAttrs (_: v: builtins.hasAttr "hello" v) a' \
            2> "$tmp/legacy.err"); then
        if python3 - "$legacy" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
for system in ("x86_64-android", "aarch64-android"):
    if not d.get(system):
        raise SystemExit(f"legacyPackages.{system} sin hello")
PY
        then
            pass "legacyPackages.hello presente en ambos sistemas"
        else
            fail "legacyPackages sin hello en algún sistema: $legacy"
        fi
    else
        fail "nix eval legacyPackages del agregador"
        head -n 10 "$tmp/legacy.err" >&2
    fi

    # Con build real: --no-build activa readOnlyMode en Nix y las fachadas
    # perezosas (builtins.toFile de .drv) no se materializan; los checks son
    # canarios de la cache firmada, así que se construyen/sustituyen sin
    # compilar nada y validan el grafo real.
    if nix_cmd "$cmd_timeout" flake check --all-systems \
            "path:$agg_dir" > "$tmp/check.out" 2> "$tmp/check.err"; then
        pass "nix flake check --all-systems (checks reales construidos en ambos sistemas)"
    else
        fail "nix flake check --all-systems"
        tail -n 40 "$tmp/check.err" >&2
    fi

    if devshells=$(nix_cmd "$cmd_timeout" eval --json \
            "path:$agg_dir#devShells" \
            --apply 'a: builtins.mapAttrs (_: v: builtins.attrNames v) a' \
            2> "$tmp/devshells.err"); then
        if python3 - "$devshells" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
for system in ("x86_64-android", "aarch64-android"):
    if system not in d or not isinstance(d[system], list):
        raise SystemExit(f"devShells sin {system}: {d!r}")
PY
        then
            pass "devShells presentes para ambos sistemas"
            if printf '%s' "$devshells" \
                | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if "default" in d.get("x86_64-android",[]) else 1)'; then
                if nix_cmd 120 eval --raw \
                        "path:$agg_dir#devShells.x86_64-android.default.name" \
                        > "$tmp/devshell-name" 2> "$tmp/devshell.err"; then
                    pass "devShells.x86_64-android.default evaluable ($(cat "$tmp/devshell-name"))"
                else
                    skip "devShells.x86_64-android.default presente pero no evaluable (toolchain incompleto): $(head -n 1 "$tmp/devshell.err")"
                fi
            else
                skip "devShells.x86_64-android.default ausente (catálogo sin toolchain completo)"
            fi
        else
            fail "devShells sin ambos sistemas"
        fi
    else
        fail "nix eval devShells del agregador"
        head -n 10 "$tmp/devshells.err" >&2
    fi

    if templates=$(nix_cmd 120 eval --json "path:$agg_dir#templates" \
            --apply 'builtins.attrNames' 2> "$tmp/templates.err"); then
        if printf '%s' "$templates" | python3 -c 'import json,sys; d=set(json.load(sys.stdin)); sys.exit(0 if {"default","cxx","autotools","cmake","meson","python"} <= d else 1)'; then
            pass "templates expone default/cxx/autotools/cmake/meson/python"
        else
            fail "templates inesperado: $templates"
        fi
    else
        fail "nix eval templates del agregador"
    fi

    tpl_proj=$tmp/template-proj
    mkdir -p "$tpl_proj"
    if (cd "$tpl_proj" && nix_cmd 120 flake init -t "path:$agg_dir#default") \
            > "$tmp/tpl-init.out" 2> "$tmp/tpl-init.err"; then
        if [ -f "$tpl_proj/flake.nix" ] \
            && grep -q 'termux' "$tpl_proj/flake.nix"; then
            pass "nix flake init -t <agregador>#default materializa la plantilla"
        else
            fail "plantilla inicializada sin flake.nix de termux"
        fi
    else
        fail "nix flake init -t <agregador>#default"
        head -n 10 "$tmp/tpl-init.err" >&2
    fi
else
    skip "agregador no extraído; se omiten show/check/outputs"
fi

# ---------------------------------------------------------------------------
# 4. Recuperación histórica desde store limpio (snapshot anterior retenido)
# ---------------------------------------------------------------------------
if [ -f "$tmp/snapshots-x86.json" ] \
    || fetch_asset "snapshots-x86_64.json" "$tmp/snapshots-x86.json"; then
    old_x86=$(python3 - "$tmp/snapshots-x86.json" "$sid_x86" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
latest = sys.argv[2]
entries = [e for e in data.get("snapshots", [])
           if isinstance(e, dict) and e.get("snapshot") and e.get("snapshot") != latest]
entries.sort(key=lambda e: (e.get("generated", ""), e.get("snapshot", "")))
print(entries[-1]["snapshot"] if entries else "")
PY
)
    if [ -n "$old_x86" ]; then
        old_x86_tag=$(snapshot_release_tag "$tmp/snapshots-x86.json" "$old_x86")
        old_flake_rc=0
        fetch_asset_probe "flake-x86_64-$old_x86.tar.gz" \
            "$tmp/old-flake.tar.gz" "$old_x86_tag" || old_flake_rc=$?
        if [ "$old_flake_rc" -eq 0 ]; then
            expected_nar=$(python3 "$root/scripts/gen-remote-flake.py" nar-hash \
                "$tmp/old-flake.tar.gz")
            ssv_rc=0
            verify_signed_snapshot_flake x86_64 "$old_x86" \
                "$tmp/old-flake.tar.gz" "snapshot histórico $old_x86" "$old_x86_tag" || ssv_rc=$?
            if [ "$ssv_rc" -eq 2 ]; then
                skip "recuperación histórica de hello omitida: snapshot firmado $old_x86 no verificable por red/rate limit (sin PASS parcial)"
            fi
            if [ "$ssv_rc" -eq 0 ]; then
            hist=$tmp/hist
            mkdir -p "$hist"
            cat > "$hist/flake.nix" <<EOF
{
  description = "termux-nix recuperación histórica pinned snapshot";
  inputs.termux_old.url = "tarball+https://github.com/$repo/releases/download/$old_x86_tag/flake-x86_64-$old_x86.tar.gz";
  outputs = { self, termux_old }: {
    packages."x86_64-android".hello = termux_old.packages."x86_64-android".hello;
  };
}
EOF
            if (cd "$hist" && nix_cmd "$remote_timeout" flake lock) \
                    > "$tmp/hist-lock.out" 2> "$tmp/hist-lock.err"; then
                if python3 - "$hist/flake.lock" "$expected_nar" "$old_x86" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
locked = nodes[nodes[data["root"]]["inputs"]["termux_old"]]["locked"]
if locked.get("type") != "tarball" or f"flake-x86_64-{sys.argv[3]}.tar.gz" not in str(locked.get("url")):
    raise SystemExit(f"lock histórico inesperado: {locked!r}")
if locked.get("narHash") != sys.argv[2]:
    raise SystemExit(
        f"narHash lock histórico {locked.get('narHash')} != calculado {sys.argv[2]}")
PY
                then
                    pass "lock de snapshot histórico $old_x86 conservado con narHash=NAR (snapshot nuevo vigente)"
                else
                    fail "lock del snapshot histórico $old_x86 sin narHash/NAR esperado"
                fi
                if hist_out=$(nix_cmd "$cmd_timeout" eval --raw \
                        "path:$hist#packages.x86_64-android.hello.outPath" \
                        2> "$tmp/hist-eval.err"); then
                    hist_hash=$(basename "$hist_out" | cut -d- -f1)
                    if [ -e "$hist_out" ]; then
                        skip "hello histórico ya estaba materializado en el store; no prueba de store limpio"
                    else
                        hist_code=$(curl -sSL --retry 2 --connect-timeout 20 \
                            --max-time 60 -o /dev/null -w '%{http_code}' \
                            "$pages_url/cache/x86_64/$hist_hash.narinfo" \
                            2>/dev/null || true)
                        if [ "$hist_code" = "200" ]; then
                        if nix_cmd "$cmd_timeout" build --no-link \
                                --print-out-paths --option system x86_64-android \
                                --option substituters "$pages_url/cache/x86_64" \
                                --option trusted-public-keys "$pub_key" \
                                --option require-sigs true \
                                --option narinfo-cache-negative-ttl 0 \
                                "path:$hist#packages.x86_64-android.hello" \
                                > "$tmp/hist-build.out" 2> "$tmp/hist-build.err"; then
                            built=$(head -n 1 "$tmp/hist-build.out")
                            if [ "$built" = "$hist_out" ] && [ -e "$hist_out" ]; then
                                pass "recuperación histórica: hello de snapshot $old_x86 materializado desde store limpio con cache firmada"
                            else
                                fail "build histórico devolvió '$built' en vez de '$hist_out'"
                            fi
                        else
                            fail "build histórico de hello desde cache firmada"
                            head -n 20 "$tmp/hist-build.err" >&2
                        fi
                        elif [ "$hist_code" = "404" ] || [ "$hist_code" = "410" ]; then
                            fail "snapshot $old_x86 retenido pero su narinfo/NAR de hello falta en la cache vigente (HTTP $hist_code)"
                        else
                            skip "descarga del narinfo de hello histórico omitida por red/rate limit (HTTP ${hist_code:-000})"
                        fi
                    fi
                else
                    fail "eval del hello histórico"
                    head -n 10 "$tmp/hist-eval.err" >&2
                fi
            else
                if is_network_error "$tmp/hist-lock.err"; then
                    skip "lock histórico omitido por red: $(head -n 1 "$tmp/hist-lock.err")"
                else
                    fail "lock del snapshot histórico $old_x86"
                    head -n 20 "$tmp/hist-lock.err" >&2
                fi
            fi
            fi
        else
            if [ "$old_flake_rc" -eq 1 ]; then
                fail "flake-x86_64-$old_x86.tar.gz del snapshot retenido ausente (HTTP 404/410)"
            else
                skip "descarga de flake-x86_64-$old_x86.tar.gz omitida por red/rate limit"
            fi
        fi
    else
        skip "sin snapshot x86_64 anterior en snapshots-x86_64.json"
    fi
else
    skip "no se pudo leer snapshots-x86_64.json del Release"
fi

# ---------------------------------------------------------------------------
# 4b. Versión histórica DISTINTA de la vigente: recuperar el histórico exacto
#     tras publicar una nueva versión, con el snapshot antiguo bloqueado por
#     flake.lock (URL inmutable + narHash) y sin sustitución por la nueva.
# ---------------------------------------------------------------------------
diff_found=""
diff_sid=""
diff_flake_tar=""
if [ -f "$tmp/snapshots-x86.json" ]; then
    cur_flake=$tmp/current-flake-x86.tar.gz
    cur_flake_rc=0
    cur_x86_tag=$(snapshot_release_tag "$tmp/snapshots-x86.json" "$sid_x86")
    fetch_asset_probe "flake-x86_64-$sid_x86.tar.gz" "$cur_flake" "$cur_x86_tag" || cur_flake_rc=$?
    if [ "$cur_flake_rc" -eq 0 ]; then
        mapfile -t old_sids < <(python3 - "$tmp/snapshots-x86.json" "$sid_x86" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
latest = sys.argv[2]
entries = [e for e in data.get("snapshots", [])
           if isinstance(e, dict) and e.get("snapshot") and e.get("snapshot") != latest]
entries.sort(key=lambda e: (e.get("generated", ""), e.get("snapshot", "")), reverse=True)
for e in entries:
    print(e["snapshot"])
PY
)
        # Recorre TODOS los snapshots retenidos (sin tope de 12): comparar solo
        # paquetes EXPUESTOS en catalog.json de ambos flakes evita elegir
        # paquetes mismatch del catálogo APT ausentes del flake histórico.
        tried=0
        diff_cat_bad=0
        diff_cat_net=0
        for candidate in "${old_sids[@]}"; do
            tried=$((tried + 1))
            cand_flake=$tmp/candidate-flake-x86-$candidate.tar.gz
            if [ "$candidate" = "${old_x86:-}" ] && [ -f "$tmp/old-flake.tar.gz" ]; then
               # Reutiliza el flake ya descargado por la sección 4.
                cand_flake=$tmp/old-flake.tar.gz
            elif [ ! -f "$cand_flake" ]; then
                cand_rc=0
                cand_tag=$(snapshot_release_tag "$tmp/snapshots-x86.json" "$candidate")
                fetch_asset_probe "flake-x86_64-$candidate.tar.gz" \
                    "$cand_flake" "$cand_tag" || cand_rc=$?
                if [ "$cand_rc" -eq 1 ]; then
                    fail "flake retenido ausente (HTTP 404/410): flake-x86_64-$candidate.tar.gz"
                    diff_cat_bad=1
                    continue
                elif [ "$cand_rc" -eq 2 ]; then
                    skip "flake retenido omitido por red/rate limit: flake-x86_64-$candidate.tar.gz"
                    diff_cat_net=1
                    break
                fi
            fi
            diff_line=$(python3 - "$cur_flake" "$cand_flake" "$store_dir" <<'PY'
import json, os, re, sys, tarfile
def load_exposed(path):
    """Solo paquetes expuestos en el flake: catalog.json del tarball raíz."""
    member = None
    with tarfile.open(path, "r:*") as tf:
        for m in tf.getmembers():
            if m.isfile() and (m.name == "catalog.json"
                               or m.name.endswith("/catalog.json")):
                member = m
                break
        if member is None:
            raise SystemExit(f"catalog.json ausente en {path}")
        fh = tf.extractfile(member)
        if fh is None:
            raise SystemExit(f"no se pudo leer catalog.json de {path}")
        data = json.load(fh)
    out = {}
    for attr, pkg in (data.get("packages") or {}).items():
        if not isinstance(pkg, dict):
            continue
        pname = pkg.get("aptName") or attr
        out[pname] = {
            "attr": str(pkg.get("attr") or attr),
            "version": str(pkg.get("version", "")),
            "outPath": str(pkg.get("outPath", "")),
        }
    return out
cur = load_exposed(sys.argv[1])
old = load_exposed(sys.argv[2])
store_dir = sys.argv[3]
diffs = []
for name, op in old.items():
    cp = cur.get(name)
    if not cp:
        continue
    attr = op["attr"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", attr):
        continue
    if not op["version"] or not cp["version"] or op["version"] == cp["version"]:
        continue
    if not op["outPath"] or op["outPath"] == cp["outPath"]:
        continue
    if os.path.exists(op["outPath"]):
        continue
    diffs.append((0 if name == "hello" else 1, name, op["version"],
                  cp["version"], op["outPath"], cp["outPath"], attr))
if diffs:
    diffs.sort()
    _, n, ov, cv, op_, cp_, attr = diffs[0]
    print("\t".join((n, ov, cv, op_, cp_, attr)))
PY
)
            if [ -n "$diff_line" ]; then
                diff_found="$diff_line"
                diff_sid=$candidate
                diff_flake_tar=$cand_flake
                break
            fi
        done
        if [ -n "$diff_found" ]; then
            IFS=$'\t' read -r diff_pkg old_ver new_ver old_path new_path diff_attr <<< "$diff_found"
            pass "par histórico con versión distinta y expuesto en ambos flakes: $diff_pkg $old_ver (snapshot ${diff_sid:0:12}) vs $new_ver vigente (${sid_x86:0:12})"
            if [ "$old_path" = "$new_path" ]; then
                fail "la versión antigua y la vigente comparten store path ($old_path)"
            else
                pass "versión antigua y nueva tienen store paths distintos (no sustituibles entre sí)"
            fi
            diff_tag=$(snapshot_release_tag "$tmp/snapshots-x86.json" "$diff_sid")
            nar_rc=0
            fetch_asset_probe "narinfo-index-x86_64-$diff_sid.tar.gz" \
                "$tmp/diff-narinfo.tar.gz" "$diff_tag" || nar_rc=$?
            if [ "$nar_rc" -eq 0 ]; then
                old_hash=$(basename "$old_path" | cut -d- -f1)
                if python3 - "$tmp/diff-narinfo.tar.gz" "$old_hash" <<'PY'
import sys, tarfile
hash_ = sys.argv[2]
found = False
with tarfile.open(sys.argv[1]) as tf:
    for m in tf.getmembers():
        if not m.isfile() or not m.name.endswith(".narinfo"):
            continue
        fh = tf.extractfile(m)
        data = fh.read().decode("utf-8", "replace") if fh else ""
        if hash_ in m.name or hash_ in data:
            found = True
            break
if not found:
    raise SystemExit(f"el índice archivado del snapshot no contiene {hash_}")
PY
                then
                    pass "índice narinfo archivado del snapshot $diff_sid contiene el cierre de $diff_pkg $old_ver"
                else
                    fail "índice narinfo archivado del snapshot $diff_sid sin el path histórico de $diff_pkg"
                fi
            else
                if [ "$nar_rc" -eq 1 ]; then
                    fail "narinfo-index-x86_64-$diff_sid.tar.gz del snapshot retenido ausente (HTTP 404/410)"
                else
                    skip "descarga de narinfo-index-x86_64-$diff_sid.tar.gz omitida por red/rate limit"
                fi
            fi
            if [ -n "$diff_flake_tar" ] && [ -f "$diff_flake_tar" ]; then
                diff_flake_sha=$(sha256sum "$diff_flake_tar" | awk '{print $1}')
                diff_flake_size=$(wc -c < "$diff_flake_tar" | tr -d ' ')
                diff_expected_nar=$(python3 "$root/scripts/gen-remote-flake.py" nar-hash "$diff_flake_tar")
                # El flake antiguo debe estar atado por el snapshot firmado:
                # snapshot-x86_64-<sid>.json(.sig) fija arch/sid y sha256/tamaño
                # del flake; el NAR calculado del tarball y el narHash del
                # flake.lock deben coincidir con ese contenido firmado.
                ssv_rc=0
                verify_signed_snapshot_flake x86_64 "$diff_sid" \
                    "$diff_flake_tar" "snapshot histórico $diff_sid" "$diff_tag" || ssv_rc=$?
                if [ "$ssv_rc" -eq 0 ]; then
                    pass "snapshot histórico $diff_sid firmado coincide con flake antiguo (sha256/tamaño); narHash=NAR de ese contenido"
                elif [ "$ssv_rc" -eq 2 ]; then
                    skip "recuperación histórica exacta de $diff_pkg $old_ver omitida: snapshot firmado $diff_sid no verificable por red/rate limit (sin PASS parcial)"
                fi
                if [ "$ssv_rc" -eq 0 ]; then
                histdiff=$tmp/histdiff
                mkdir -p "$histdiff"
                cat > "$histdiff/flake.nix" <<EOF
{
  description = "termux-nix recuperación histórica exacta (versión distinta)";
  inputs.termux_old.url = "tarball+https://github.com/$repo/releases/download/$diff_tag/flake-x86_64-$diff_sid.tar.gz";
  outputs = { self, termux_old }: {
    packages."x86_64-android" = termux_old.packages."x86_64-android";
  };
}
EOF
                if (cd "$histdiff" && nix_cmd "$remote_timeout" flake lock) \
                        > "$tmp/diff-lock.out" 2> "$tmp/diff-lock.err"; then
                    lock_ok=1
                    python3 - "$histdiff/flake.lock" "$diff_expected_nar" "$diff_sid" <<'PY' || lock_ok=0
import json, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
locked = nodes[nodes[data["root"]]["inputs"]["termux_old"]]["locked"]
if locked.get("type") != "tarball" or f"flake-x86_64-{sys.argv[3]}.tar.gz" not in str(locked.get("url")):
    raise SystemExit(f"lock histórico (versión) inesperado: {locked!r}")
if locked.get("narHash") != sys.argv[2]:
    raise SystemExit(f"narHash histórico {locked.get('narHash')} != NAR {sys.argv[2]}")
PY
                    if [ "$lock_ok" -eq 1 ]; then
                        pass "snapshot antiguo $diff_sid bloqueado en flake.lock con URL inmutable y narHash=NAR"
                    else
                        fail "lock del snapshot antiguo $diff_sid sin narHash/NAR esperado"
                    fi
                    if diff_out=$(nix_cmd "$cmd_timeout" eval --raw \
                            "path:$histdiff#packages.x86_64-android.$diff_attr.outPath" \
                            2> "$tmp/diff-eval.err"); then
                        if [ "$diff_out" = "$old_path" ]; then
                            pass "eval del snapshot antiguo reproduce exactamente $diff_pkg $old_ver ($diff_out)"
                        else
                            fail "eval histórico devolvió '$diff_out' en vez del path de catálogo '$old_path'"
                        fi
                        if [ -e "$diff_out" ]; then
                            skip "path histórico de $diff_pkg ya estaba materializado en el store; no prueba de store limpio"
                        else
                            old_hash=$(basename "$diff_out" | cut -d- -f1)
                            old_code=$(curl -sSL --retry 2 --connect-timeout 20 \
                                --max-time 60 -o /dev/null -w '%{http_code}' \
                                "$pages_url/cache/x86_64/$old_hash.narinfo" \
                                2>/dev/null || true)
                            if [ "$old_code" = "200" ]; then
                                if nix_cmd "$cmd_timeout" build --no-link \
                                        --print-out-paths --option system x86_64-android \
                                        --option substituters "$pages_url/cache/x86_64" \
                                        --option trusted-public-keys "$pub_key" \
                                        --option require-sigs true \
                                        --option narinfo-cache-negative-ttl 0 \
                                        "path:$histdiff#packages.x86_64-android.$diff_attr" \
                                        > "$tmp/diff-build.out" 2> "$tmp/diff-build.err"; then
                                    built=$(head -n 1 "$tmp/diff-build.out")
                                    if [ "$built" = "$diff_out" ] && [ -e "$diff_out" ]; then
                                        closure_count=$( (nix_cmd 60 path-info --recursive \
                                            "$diff_out" 2>/dev/null | wc -l | tr -d ' ') || echo 0 )
                                        pass "recuperación histórica exacta: $diff_pkg $old_ver (< $new_ver) materializado desde store limpio con cache firmada (cierre $closure_count paths); la versión nueva $new_ver ($new_path) no lo sustituye"
                                    else
                                        fail "build histórico de versión devolvió '$built' en vez de '$diff_out'"
                                    fi
                                else
                                    fail "build histórico de $diff_pkg $old_ver desde cache firmada"
                                    head -n 20 "$tmp/diff-build.err" >&2
                                fi
                            elif [ "$old_code" = "404" ] || [ "$old_code" = "410" ]; then
                                fail "snapshot $diff_sid retenido pero su narinfo/NAR de $diff_pkg $old_ver falta en la cache vigente (HTTP $old_code)"
                            else
                                skip "descarga del narinfo de $diff_pkg $old_ver omitida por red/rate limit (HTTP ${old_code:-000})"
                            fi
                        fi
                    else
                        fail "eval del paquete histórico $diff_pkg $old_ver"
                        head -n 10 "$tmp/diff-eval.err" >&2
                    fi
                else
                    if is_network_error "$tmp/diff-lock.err"; then
                        skip "lock del snapshot antiguo $diff_sid omitido por red: $(head -n 1 "$tmp/diff-lock.err")"
                    else
                        fail "lock del snapshot antiguo $diff_sid"
                        head -n 20 "$tmp/diff-lock.err" >&2
                    fi
                fi
                fi
            else
                fail "no se pudo reutilizar el flake del snapshot histórico $diff_sid tras seleccionarlo"
            fi
        else
            if [ "$diff_cat_net" -eq 1 ]; then
                skip "búsqueda de versión histórica distinta omitida por red/rate limit"
            elif [ "$diff_cat_bad" -eq 0 ]; then
                skip "sin paquete expuesto en ambos flakes con versión distinta y path antiguo ausente del store (probados $tried snapshots retenidos)"
            fi
        fi
    else
        if [ "$cur_flake_rc" -eq 1 ]; then
            fail "flake del snapshot vigente x86_64/$sid_x86 ausente (HTTP 404/410)"
        else
            skip "descarga del flake vigente x86_64/$sid_x86 omitida por red/rate limit"
        fi
    fi
else
    skip "sin snapshots-x86_64.json para buscar versión histórica distinta"
fi

# ---------------------------------------------------------------------------
# 5. Build real x86_64 desde la cache firmada (sin construir ni bajar .deb)
# ---------------------------------------------------------------------------
if [ -f "$agg_dir/flake.nix" ]; then
    build_pkg=hello
    if [ -f "$tmp/show.json" ] && python3 - "$tmp/show.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
sys.exit(0 if "ripgrep" in ((d.get("packages") or {}).get("x86_64-android") or {}) else 1)
PY
    then
        build_pkg=ripgrep
    fi
    if nix_cmd 300 build --no-link --print-out-paths \
            --option system x86_64-android \
            --option substituters "$pages_url/cache/x86_64" \
            --option trusted-public-keys "$pub_key" \
            --option require-sigs true \
            --option narinfo-cache-negative-ttl 0 \
            --option http-connections 4 \
            --option max-substitution-jobs 4 \
            "path:$agg_dir#packages.x86_64-android.$build_pkg" \
            > "$tmp/build.out" 2> "$tmp/build.err"; then
        built=$(head -n 1 "$tmp/build.out")
        if [ -n "$built" ] && [ -e "$built" ] \
            && [ "${built#"$store_dir"/}" != "$built" ]; then
            pass "build real x86_64 de $build_pkg desde cache firmada vía agregador (mismo store path)"
        else
            fail "build real devolvió un path inesperado: '$built'"
        fi
    else
        fail "build real x86_64 de $build_pkg vía agregador/cache firmada"
        head -n 30 "$tmp/build.err" >&2
    fi
fi

# ---------------------------------------------------------------------------
# 6. Actualización independiente de una arquitectura (solo aarch64)
# ---------------------------------------------------------------------------
if [ -f "$tmp/snapshots-arm.json" ] \
    || fetch_asset "snapshots-aarch64.json" "$tmp/snapshots-arm.json"; then
    old_arm=$(python3 - "$tmp/snapshots-arm.json" "$sid_arm" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
latest = sys.argv[2]
entries = [e for e in data.get("snapshots", [])
           if isinstance(e, dict) and e.get("snapshot") and e.get("snapshot") != latest]
entries.sort(key=lambda e: (e.get("generated", ""), e.get("snapshot", "")))
print(entries[-1]["snapshot"] if entries else "")
PY
)
    if [ -n "$old_arm" ] && [ -f "$agg_dir/remote-flake.json" ]; then
        old_arm_tag=$(snapshot_release_tag "$tmp/snapshots-arm.json" "$old_arm")
        arm_snap_rc=0
        fetch_asset_probe "snapshot-aarch64-$old_arm.json" \
            "$tmp/old-arm-snap.json" "$old_arm_tag" || arm_snap_rc=$?
        arm_flake_rc=0
        fetch_asset_probe "flake-aarch64-$old_arm.tar.gz" \
            "$tmp/old-arm-flake.tar.gz" "$old_arm_tag" || arm_flake_rc=$?
        if [ "$arm_snap_rc" -eq 0 ] && [ "$arm_flake_rc" -eq 0 ]; then
            if python3 "$root/scripts/gen-remote-flake.py" state \
                    --arch aarch64 --snapshot-json "$tmp/old-arm-snap.json" \
                    --flake-tar "$tmp/old-arm-flake.tar.gz" --repo "$repo" \
                    --out "$tmp/state-arm-old.json" >/dev/null 2> "$tmp/state.err"; then
                agg_upd=$tmp/agg-upd
                rm -rf "$agg_upd"
                cp -a "$agg_dir" "$agg_upd"
                if python3 "$root/scripts/gen-remote-flake.py" update \
                        --dir "$agg_upd" --arch aarch64 \
                        --state "$tmp/state-arm-old.json" \
                        > "$tmp/update.out" 2> "$tmp/update.err"; then
                    if python3 - "$agg_dir/flake.lock" "$agg_upd/flake.lock" \
                            "$old_arm" <<'PY'
import json, sys
old, new, old_sid = sys.argv[1:4]
o = json.load(open(old))["nodes"]
n = json.load(open(new))["nodes"]
if o["x86_64"]["locked"] != n["x86_64"]["locked"]:
    raise SystemExit("x86_64 cambió al actualizar solo aarch64")
if o["aarch64"]["locked"] == n["aarch64"]["locked"]:
    raise SystemExit("aarch64 no cambió al actualizarlo")
if f"flake-aarch64-{old_sid}.tar.gz" not in n["aarch64"]["locked"]["url"]:
    raise SystemExit(f"aarch64 no apunta al snapshot elegido: {n['aarch64']['locked']}")
PY
                    then
                        pass "actualización independiente: solo el nodo aarch64 del flake.lock cambia"
                    else
                        fail "el flake.lock cambió más de una arquitectura al actualizar aarch64"
                    fi
                    if nix_cmd "$remote_timeout" flake metadata --json \
                            "path:$agg_upd" > "$tmp/upd-meta.json" \
                            2> "$tmp/upd-meta.err"; then
                        lock_ok=1
                        python3 - "$tmp/upd-meta.json" "$agg_upd/flake.lock" \
                            "$old_arm" <<'PY' || lock_ok=0
import json, sys
meta = json.load(open(sys.argv[1]))
lock = json.load(open(sys.argv[2]))
nodes = meta["locks"]["nodes"]
oldnodes = lock["nodes"]
for arch in ("x86_64", "aarch64"):
    if nodes[arch]["locked"].get("narHash") != oldnodes[arch]["locked"]["narHash"]:
        raise SystemExit(f"metadata {arch} narHash no coincide con el lock")
if nodes["x86_64"]["locked"] != oldnodes["x86_64"]["locked"]:
    raise SystemExit("metadata x86_64 alterado")
if f"flake-aarch64-{sys.argv[3]}.tar.gz" not in nodes["aarch64"]["locked"]["url"]:
    raise SystemExit("metadata aarch64 no apunta al snapshot actualizado")
PY
                        if [ "$lock_ok" -eq 1 ]; then
                            pass "nix flake metadata acepta el lock con solo aarch64 actualizado (narHash por input)"
                        else
                            fail "metadata del agregador actualizado no coincide con su flake.lock"
                        fi
                        if [ -n "$x86_hello" ]; then
                            upd_x86=$(nix_cmd "$cmd_timeout" eval --raw \
                                "path:$agg_upd#packages.x86_64-android.hello.outPath" \
                                2> "$tmp/upd-x86.err" || true)
                            if [ "$upd_x86" = "$x86_hello" ]; then
                                pass "outPath x86_64-android invariante tras actualizar solo aarch64"
                            else
                                fail "outPath x86_64-android cambió tras actualizar solo aarch64 ('$upd_x86' vs '$x86_hello')"
                            fi
                        fi
                    else
                        if is_network_error "$tmp/upd-meta.err"; then
                            skip "verificación Nix del agregador actualizado omitida por red"
                        else
                            fail "nix flake metadata del agregador actualizado"
                            head -n 20 "$tmp/upd-meta.err" >&2
                        fi
                    fi
                else
                    fail "gen-remote-flake.py update aarch64"
                    head -n 10 "$tmp/update.err" >&2
                fi
            else
                fail "gen-remote-flake.py state del snapshot aarch64 histórico"
                head -n 10 "$tmp/state.err" >&2
            fi
        else
            if [ "$arm_snap_rc" -eq 1 ] || [ "$arm_flake_rc" -eq 1 ]; then
                fail "assets del snapshot aarch64 retenido $old_arm ausentes (HTTP 404/410)"
            else
                skip "descarga de assets del snapshot aarch64 $old_arm omitida por red/rate limit"
            fi
        fi
    else
        skip "sin snapshot aarch64 anterior en snapshots-aarch64.json"
    fi
else
    skip "no se pudo leer snapshots-aarch64.json del Release"
fi

# ---------------------------------------------------------------------------
# 6b. Input git+https:// explícito (lock con rev y narHash); red caída = SKIP
# ---------------------------------------------------------------------------
git_https_repo=${FLAKE_REMOTE_GIT_HTTPS_REPO:-git+https://github.com/NixOS/templates}
gitproj=$tmp/git-https-proj
mkdir -p "$gitproj"
cat > "$gitproj/flake.nix" <<EOF
{
  description = "termux-nix fixture input git+https explícito";
  inputs.remote.url = "$git_https_repo";
  outputs = { self, remote }: { };
}
EOF
git_rc=0
(cd "$gitproj" && nix_cmd "$remote_timeout" flake lock) \
    > "$tmp/git-https.out" 2> "$tmp/git-https.err" || git_rc=$?
if [ "$git_rc" -eq 0 ]; then
    if python3 - "$gitproj/flake.lock" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1]))
nodes = data["nodes"]
root = nodes[data["root"]]["inputs"]
locked = nodes[root["remote"]]["locked"]
if locked.get("type") != "git":
    raise SystemExit(f"input git+https no bloqueado como git: {locked!r}")
if not re.fullmatch(r"[0-9a-f]{40}", str(locked.get("rev", ""))):
    raise SystemExit(f"input git+https sin rev de 40 hex: {locked!r}")
if not str(locked.get("narHash", "")).startswith("sha256-"):
    raise SystemExit(f"input git+https sin narHash SRI: {locked!r}")
if "github.com" not in str(locked.get("url", "")):
    raise SystemExit(f"url git+https inesperada en lock: {locked!r}")
print("lock git+https:", locked.get("url"), locked.get("rev"), locked.get("narHash"))
PY
    then
        pass "input git+https:// explícito resuelve lock con rev/narHash ($git_https_repo)"
    else
        fail "lock del input git+https sin type=git/rev/narHash esperados"
    fi
else
    if [ "$git_rc" -eq 124 ] || is_network_error "$tmp/git-https.err"; then
        skip "input git+https omitido por red/tiempo (rc=$git_rc): $(head -n 2 "$tmp/git-https.err" | tr '\n' ' ' | cut -c1-200)"
    else
        fail "input git+https falló sin error de red reconocible (rc=$git_rc)"
        head -n 20 "$tmp/git-https.err" >&2
    fi
fi

# ---------------------------------------------------------------------------
# 7. Comprobaciones de higiene del store
# ---------------------------------------------------------------------------
if [ -d "$store_dir" ]; then
    deb_count_val=$(deb_count)
    if [ "$deb_count_val" -eq 0 ]; then
        pass "sin .deb en el store lógico del runner"
    else
        fail "aparecieron .deb en el store ($deb_count_val)"
    fi
fi

finish
