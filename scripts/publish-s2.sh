#!/usr/bin/env bash
# Publica una cache S2 local (narinfos + NAR) en la cache HTTP plana del
# catálogo, reutilizando cache-index.py y sign-metadata.sh sin tocar
# catalog.tsv, el checkpoint ni el flake publicado por publish-cache.sh.
#
# Flujo:
#   1. firma los narinfos con la clave de producción y verifica firmas/NAR
#      (`nix store sign`/`nix store verify`, require-sigs equivalente);
#   2. descarga el índice acumulado `narinfo-index-<arch>.tar.gz` del Release
#      `catalog-cache` y fusiona los narinfos S2 nuevos con cache-index.py
#      (`--require-complete`: toda referencia debe existir en el índice);
#   3. sube los NAR nuevos a Releases `nar-s2-<arch>-<shard>` y VERIFICA que
#      cada asset existe antes de tocar el índice;
#   4. re-empaqueta y sube el índice actualizado al Release `catalog-cache`
#      (los NAR van primero; el índice solo cuando están verificados);
#   5. genera `s2-manifest-<arch>.json` con los paths/atributos publicados,
#      lo firma con la clave de metadatos si existe y lo publica en el
#      Release `s2-cache` (el despliegue en Pages lo hace el workflow
#      s2-package.yml con build-pages-tree.sh).
#
# Variables:
#   ARCH              x86_64|aarch64 (obligatoria)
#   REPO              owner/repo (obligatoria)
#   WORK              directorio de trabajo (obligatorio)
#   CACHE_DIR         cache local S2 (default $WORK/s2-cache-$ARCH)
#   KEY_FILE          clave secreta ed25519 de la cache (si falta, solo dev)
#   PUBLIC_KEY_FILE   clave pública de la cache (obligatoria)
#   SOURCE_TAG        Release con narinfo-index (default catalog-cache)
#   NAR_TAG_PREFIX    prefijo de tags de NAR (default nar-s2-$ARCH)
#   RUN_ID            identificador del run (default local)
#   MAX_ASSETS        NAR por shard (default 900)
#   S2_TAG            Release del manifiesto (default s2-cache)
#   MANIFEST_BASENAME nombre base del manifiesto (default s2-manifest;
#                     p.ej. repair-manifest para caches de reparación)
#   CACHE_SOURCE      valor de --source para cache-index.py (default s2-$ARCH)
#   S2_PACKAGES_JSON  s2-packages.json para anotar attr/autonomía (opcional)
#   METADATA_KEY_FILE clave ed25519 de metadatos para firmar el manifiesto
#   LOCAL_ONLY=1      no llama a gh ni sube nada (validación local)
#   GH_TOKEN          token para gh (salvo LOCAL_ONLY=1)
set -euo pipefail
export LC_ALL=C
export NIX_CONFIG="${NIX_CONFIG:-experimental-features = nix-command flakes}"

: "${ARCH:?falta ARCH}" "${REPO:?falta REPO}" "${WORK:?falta WORK}"
CACHE_DIR=${CACHE_DIR:-$WORK/s2-cache-$ARCH}
SOURCE_TAG=${SOURCE_TAG:-catalog-cache}
NAR_TAG_PREFIX=${NAR_TAG_PREFIX:-nar-s2-$ARCH}
RUN_ID=${RUN_ID:-local}
MAX_ASSETS=${MAX_ASSETS:-900}
S2_TAG=${S2_TAG:-s2-cache}
MANIFEST_BASENAME=${MANIFEST_BASENAME:-s2-manifest}
CACHE_SOURCE=${CACHE_SOURCE:-s2-$ARCH}
S2_PACKAGES_JSON=${S2_PACKAGES_JSON:-}
METADATA_KEY_FILE=${METADATA_KEY_FILE:-}
KEY_FILE=${KEY_FILE:-}
LOCAL_ONLY=${LOCAL_ONLY:-0}
PUBLIC_KEY_FILE=${PUBLIC_KEY_FILE:-}
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export NIX_STORE_DIR=${NIX_STORE_DIR:-/data/data/com.termux/files/usr/nix/store}
export NIX_CONF_DIR=${NIX_CONF_DIR:-$WORK/nix-conf-publish-s2}

die() { echo "publish-s2: $*" >&2; exit 1; }
note() { echo "publish-s2: $*" >&2; }

command -v python3 >/dev/null || die "falta python3"
command -v tar >/dev/null || die "falta tar"
if [ "$LOCAL_ONLY" != 1 ]; then
    command -v gh >/dev/null || die "falta gh (o usa LOCAL_ONLY=1)"
    [ -n "${GH_TOKEN:-}" ] || die "falta GH_TOKEN"
fi
[ -d "$CACHE_DIR" ] || die "no existe CACHE_DIR: $CACHE_DIR"
compgen -G "$CACHE_DIR/*.narinfo" >/dev/null \
    || die "CACHE_DIR sin narinfos: $CACHE_DIR"
[ -n "$PUBLIC_KEY_FILE" ] && [ -s "$PUBLIC_KEY_FILE" ] \
    || die "falta PUBLIC_KEY_FILE válido"
mkdir -p "$WORK" "$NIX_CONF_DIR"
printf '%s\n' 'experimental-features = nix-command flakes' \
    > "$NIX_CONF_DIR/nix.conf"

INDEX=$WORK/publish-s2-index-$ARCH
rm -rf "$INDEX"
mkdir -p "$INDEX"

# Descarga/verifica un asset del Release con reintentos.
download_asset() { # tag name dest
    local tag=$1 name=$2 dest=$3 tmp attempt
    tmp=$(mktemp -d "$WORK/dl-s2.XXXXXX")
    for attempt in 1 2 3 4; do
        rm -f "$tmp/$name"
        if gh release download "$tag" --repo "$REPO" --dir "$tmp" \
                --pattern "$name" --clobber >/dev/null 2>&1; then
            if [ -s "$tmp/$name" ]; then
                mv -f "$tmp/$name" "$dest"
                rm -rf "$tmp"
                return 0
            fi
        fi
        note "descarga de $tag/$name falló (intento $attempt); reintentando"
        sleep $((attempt * 5))
    done
    rm -rf "$tmp"
    return 1
}

upload_asset() { # tag file  (asset mutable: índice/manifiesto)
    local tag=$1 file=$2 attempt
    for attempt in 1 2 3 4; do
        if gh release upload "$tag" "$file" --repo "$REPO" --clobber \
                >/dev/null 2>&1; then
            return 0
        fi
        note "subida de $(basename "$file") a $tag falló (intento $attempt)"
        sleep $((attempt * 10))
    done
    return 1
}

upload_asset_immutable() { # tag file  (NAR: nunca sobrescribir)
    local tag=$1 file=$2 attempt
    for attempt in 1 2 3 4; do
        if gh release upload "$tag" "$file" --repo "$REPO" \
                >/dev/null 2>&1; then
            return 0
        fi
        note "subida inmutable de $(basename "$file") a $tag falló (intento $attempt)"
        sleep $((attempt * 10))
    done
    return 1
}

release_lookup_state() { # tag -> imprime present|absent; rc!=0 si error/ambiguo
    local tag=$1 out rc=0
    out=$(python3 "$SCRIPT_DIR/gh-release-state.py" --repo "$REPO" --tag "$tag" 2>/dev/null) || rc=$?
    [ "$rc" -eq 0 ] || return 1
    printf '%s' "$out" | python3 -c \
        'import json,sys; print(json.load(sys.stdin)["state"])' 2>/dev/null
}

ensure_release() { # tag title notes  (lookup fail-closed)
    local tag=$1 title=$2 notes=$3 attempt state
    for attempt in 1 2 3 4; do
        if state=$(release_lookup_state "$tag"); then
            case "$state" in
                present) return 0 ;;
                absent)
                    if gh release create "$tag" --repo "$REPO" --title "$title" \
                            --latest=false --notes "$notes" >/dev/null 2>&1; then
                        return 0
                    fi
                    # Carrera con otro run: re-verificar de forma fail-closed.
                    state=$(release_lookup_state "$tag") || return 1
                    [ "$state" = present ] && return 0
                    ;;
                *) return 1 ;;
            esac
        else
            # Error de auth/red/ambiguo: nunca asumir ausencia.
            return 1
        fi
        sleep $((attempt * 5))
    done
    return 1
}

release_asset_names() { # tag outfile
    local tag=$1 out=$2 attempt
    for attempt in 1 2 3 4; do
        if gh release view "$tag" --repo "$REPO" --json assets \
                --jq '.assets[].name' > "$out" 2>/dev/null; then
            return 0
        fi
        sleep $((attempt * 5))
    done
    return 1
}

# 1) Firma y verificación de la cache local.
if [ -n "$KEY_FILE" ]; then
    [ -f "$KEY_FILE" ] || die "no existe KEY_FILE: $KEY_FILE"
    note "firmando narinfos con la clave de producción"
    nix store sign --store "file://$CACHE_DIR" --all --key-file "$KEY_FILE"
    note "verificando firmas y contenido"
    nix store verify --store "file://$CACHE_DIR" --all --sigs-needed 1 \
        --option trusted-public-keys "$(cat "$PUBLIC_KEY_FILE")"
elif [ "$LOCAL_ONLY" = 1 ]; then
    # Política local de desarrollo aislada: solo validación local sin publicar.
    note "AVISO: sin KEY_FILE; validación local sin firmar (LOCAL_ONLY=1)"
else
    die "publicación de producción exige KEY_FILE (firma de producción; CI-005)"
fi

# 2) Índice acumulado previo (si existe).
old_tar=$WORK/narinfo-index-$ARCH.old.tar.gz
rm -f "$old_tar"
old_sha=""
if [ "$LOCAL_ONLY" != 1 ]; then
    assets=$WORK/publish-s2-assets-$ARCH.txt
    if gh release view "$SOURCE_TAG" --repo "$REPO" --json assets \
            --jq '.assets[].name' > "$assets" 2>/dev/null \
            && grep -qxF "narinfo-index-$ARCH.tar.gz" "$assets"; then
        download_asset "$SOURCE_TAG" "narinfo-index-$ARCH.tar.gz" "$old_tar" \
            || die "no se pudo descargar narinfo-index-$ARCH.tar.gz"
    else
        note "sin narinfo-index-$ARCH.tar.gz previo en $SOURCE_TAG"
    fi
fi
if [ -f "$old_tar" ]; then
    tar -xzf "$old_tar" -C "$INDEX" \
        || die "índice previo corrupto: $old_tar"
    old_sha=$(sha256sum "$old_tar" | awk '{print $1}')
    note "índice previo: $(find "$INDEX" -name '*.narinfo' | wc -l) narinfos"
fi

# 3) Fusionar narinfos S2 nuevos (valida hashes, tamaños, referencias).
SHARDS=$WORK/s2-shards-$ARCH.tsv
: > "$SHARDS"
python3 "$SCRIPT_DIR/cache-index.py" \
    --cache-dir "$CACHE_DIR" \
    --index-dir "$INDEX" \
    --arch "$ARCH" \
    --nar-base-template "https://github.com/$REPO/releases/download/$NAR_TAG_PREFIX-{shard}" \
    --run "$RUN_ID" \
    --shard-start 1 \
    --max-assets-per-shard "$MAX_ASSETS" \
    --shards-out "$SHARDS" \
    --manifest "$WORK/s2-index-manifest-$ARCH.json" \
    --source "$CACHE_SOURCE" \
    --require-complete || die "cache-index.py rechazó la cache S2 o faltan referencias"

# 4) Subir NAR primero y verificar cada asset antes de tocar el índice.
if [ "$LOCAL_ONLY" != 1 ] && [ -s "$SHARDS" ]; then
    for shard in $(cut -f1 "$SHARDS" | sort -un); do
        tag="$NAR_TAG_PREFIX-$shard"
        ensure_release "$tag" "$tag" \
            "NAR S2 de la binary cache termux-nix ($ARCH). Assets individuales." \
            || die "no se pudo crear/leer el Release $tag"
        mapfile -t files < <(awk -F'\t' -v s="$shard" '$1 == s { print $3 }' "$SHARDS")
        existing=$WORK/publish-s2-existing-$ARCH-$shard.txt
        release_asset_names "$tag" "$existing" \
            || die "no se pudieron listar assets de $tag"
        for f in "${files[@]}"; do
            b=$(basename "$f")
            if grep -qxF "$b" "$existing"; then
                continue
            fi
            upload_asset_immutable "$tag" "$f" \
                || die "no se pudo subir $(basename "$f") a $tag"
        done
        # Verificación explícita: ningún asset prometido puede faltar.
        ok=0
        for attempt in 1 2 3; do
            release_asset_names "$tag" "$existing" || true
            missing=0
            for f in "${files[@]}"; do
                grep -qxF "$(basename "$f")" "$existing" || missing=1
            done
            if [ "$missing" -eq 0 ]; then
                ok=1
                break
            fi
            sleep $((attempt * 5))
        done
        [ "$ok" -eq 1 ] || die "hay NAR del lote ausentes en $tag"
        note "shard $tag: ${#files[@]} NAR verificados"
    done
fi

# 5) Índice actualizado (determinista) y subida tras los NAR.
new_tar=$WORK/narinfo-index-$ARCH.tar.gz
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -czf "$new_tar" -C "$INDEX" .
new_sha=$(sha256sum "$new_tar" | awk '{print $1}')
if [ -n "$old_sha" ] && [ "$new_sha" = "$old_sha" ]; then
    note "índice sin cambios funcionales; no se re-publica"
else
    if [ "$LOCAL_ONLY" != 1 ]; then
        ensure_release "$SOURCE_TAG" "$SOURCE_TAG" \
            "Cache del catálogo termux-nix" \
            || die "no se pudo leer/crear el Release $SOURCE_TAG"
        upload_asset "$SOURCE_TAG" "$new_tar" \
            || die "no se pudo subir narinfo-index-$ARCH.tar.gz"
        verified_index=0
        for attempt in 1 2 3; do
            release_asset_names "$SOURCE_TAG" "$WORK/publish-s2-source-assets-$ARCH.txt" \
                || { sleep $((attempt * 5)); continue; }
            if grep -qxF "narinfo-index-$ARCH.tar.gz" \
                    "$WORK/publish-s2-source-assets-$ARCH.txt"; then
                verified_index=1
                break
            fi
            sleep $((attempt * 5))
        done
        [ "$verified_index" -eq 1 ] || die "índice subido no verificable en $SOURCE_TAG"
    else
        note "LOCAL_ONLY=1: índice actualizado en $new_tar"
    fi
fi

# 6) Manifiesto (S2 o reparación según MANIFEST_BASENAME; firmado con la
# clave de metadatos si existe).
MANIFEST=$WORK/${MANIFEST_BASENAME}-$ARCH.json
python3 - "$CACHE_DIR" "$INDEX" "$MANIFEST" "$ARCH" "$REPO" "$RUN_ID" \
    "$SOURCE_TAG" "$NAR_TAG_PREFIX" "$PUBLIC_KEY_FILE" "$S2_PACKAGES_JSON" <<'PY'
import json, sys, time
from pathlib import Path
(cache_dir, index_dir, manifest_out, arch, repo, run_id, source_tag,
 nar_prefix, pub_key, s2_json) = sys.argv[1:11]
by_path = {}
if s2_json and Path(s2_json).is_file():
    data = json.loads(Path(s2_json).read_text(encoding="utf-8"))
    for attr, pkg in (data.get("packages") or {}).items():
        if isinstance(pkg, dict) and pkg.get("outPath"):
            by_path[pkg["outPath"]] = {
                "attr": attr,
                "origin": pkg.get("origin", ""),
                "version": pkg.get("version", ""),
                "arch": pkg.get("arch", ""),
                "autonomy": (pkg.get("meta") or {}).get("autonomy", ""),
                "recipeHash": pkg.get("recipeHash", ""),
                "transformHash": pkg.get("transformHash", ""),
                "scriptSha256": pkg.get("scriptSha256", {}),
                "hostTools": pkg.get("hostTools", {}),
                "binding": pkg.get("binding", {}),
                "evidence": pkg.get("evidence", ""),
                "run": pkg.get("run", ""),
            }
paths = []
index = Path(index_dir)
for info_path in sorted(Path(cache_dir).glob("*.narinfo")):
    fields = {}
    for line in info_path.read_text(errors="replace").splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            fields[k.strip()] = v.strip()
    store_path = fields.get("StorePath", "")
    hash_part = info_path.stem
    extra = by_path.get(store_path, {})
    indexed = index / f"{hash_part}.narinfo"
    url = ""
    if indexed.is_file():
        for line in indexed.read_text(errors="replace").splitlines():
            if line.startswith("URL: "):
                url = line[len("URL: "):].strip()
    nar_hash = fields.get("NarHash", "")
    if extra.get("autonomy") == "verified-s2":
        binding = extra.get("binding") or {}
        if (binding.get("outPath") != store_path
                or binding.get("narHash") != nar_hash):
            raise SystemExit(
                f"verified-s2 sin binding exacto para {store_path}: "
                f"binding={binding.get('outPath')}/{binding.get('narHash')} "
                f"real={store_path}/{nar_hash}")
    paths.append({
        "storePath": store_path,
        "attr": extra.get("attr", ""),
        "origin": extra.get("origin", ""),
        "version": extra.get("version", ""),
        "arch": extra.get("arch", ""),
        "autonomy": extra.get("autonomy", ""),
        "recipeHash": extra.get("recipeHash", ""),
        "transformHash": extra.get("transformHash", ""),
        "scriptSha256": extra.get("scriptSha256", {}),
        "hostTools": extra.get("hostTools", {}),
        "binding": extra.get("binding", {}),
        "evidence": extra.get("evidence", ""),
        "run": extra.get("run", ""),
        "references": fields.get("References", "").split(),
        "narHash": nar_hash,
        "fileHash": fields.get("FileHash", ""),
        "url": url,
    })
paths.sort(key=lambda p: p["storePath"])
doc = {
    "schema": 1,
    "arch": arch,
    "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "run": run_id,
    "repo": repo,
    "source_tag": source_tag,
    "nar_tag_prefix": nar_prefix,
    "public_key": Path(pub_key).read_text(encoding="utf-8").strip(),
    "paths": paths,
}
Path(manifest_out).write_text(
    json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps({"paths": len(paths), "arch": arch}, sort_keys=True))
PY
if [ -n "$METADATA_KEY_FILE" ]; then
    [ -f "$METADATA_KEY_FILE" ] || die "no existe METADATA_KEY_FILE: $METADATA_KEY_FILE"
    bash "$SCRIPT_DIR/sign-metadata.sh" "$METADATA_KEY_FILE" "$MANIFEST"
    note "manifiesto firmado: $MANIFEST.sig"
elif [ "$LOCAL_ONLY" = 1 ]; then
    note "AVISO: sin METADATA_KEY_FILE; $(basename "$MANIFEST") sin firmar (LOCAL_ONLY=1)"
else
    die "publicación de producción exige METADATA_KEY_FILE (firma de producción; CI-005)"
fi
if [ "$LOCAL_ONLY" != 1 ]; then
    ensure_release "$S2_TAG" "$S2_TAG" \
        "Manifiestos de publicación S2 de termux-nix" \
        || die "no se pudo crear/leer el Release $S2_TAG"
    upload_asset "$S2_TAG" "$MANIFEST" \
        || die "no se pudo subir $(basename "$MANIFEST")"
    [ -f "$MANIFEST.sig" ] || die "manifiesto publicado sin firma (CI-005)"
    upload_asset "$S2_TAG" "$MANIFEST.sig" \
        || die "no se pudo subir $(basename "$MANIFEST").sig"
    note "manifiesto publicado en $S2_TAG/$(basename "$MANIFEST")"
else
    note "LOCAL_ONLY=1: manifiesto en $MANIFEST"
fi
note "publicación S2 terminada ($ARCH): $(find "$INDEX" -name '*.narinfo' | wc -l) narinfos en el índice"
