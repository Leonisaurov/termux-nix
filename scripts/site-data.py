#!/usr/bin/env python3
"""Genera site/data.json para la página oficial de Termux Nix.

La página no mantiene a mano la versión estable, los bootstrap publicados,
la versión de Nix, las cantidades del catálogo, las plantillas ni el estado
de compatibilidad: los toma de este JSON.

Fuentes (todas verificables en el repositorio o en lo publicado):
- pins/*.json: última release estable (el pin más reciente por `created`).
- Release de GitHub de esa tag: manifiestos bootstrap-<arch>.tar.gz.json y
  su .sha256 (se comprueba que ambos coincidan).
- cache/<arch> del árbol de Pages (o de lo publicado si no hay --cache-dir):
  manifest.json, catalog.tsv, snapshot.json y termux-flake.tar.gz.
- cache/termux-multiarch/latest.json (o su copia publicada): agregador
  remoto multiarch vigente.
- s2/packages.json: atributos S2 con `verified` y sus arquitecturas.
- nix/termuxpkgs/templates: plantillas realmente disponibles.

Uso:
    python3 scripts/site-data.py --out site/data.json
    python3 scripts/site-data.py --out DEST/data.json --cache-dir DEST/cache

En la publicación de Pages, scripts/build-pages-tree.sh lo invoca con el
árbol ya descargado; si la red falla, se conserva site/data.json versionado.
No escribe informes de sesiones ni artefactos de agentes.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tarfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWN_PACKAGES = {"nix", "libblake3", "termux-nix"}
# Orden de presentación de las plantillas publicadas en el flake termux.
TEMPLATE_ORDER = [
    "default", "cxx", "autotools", "cmake", "meson",
    "python", "rust", "go", "node", "java",
]
ARCHES = ["x86_64", "aarch64"]


def log(msg: str) -> None:
    print(f"site-data: {msg}", file=sys.stderr)


def http_get(url: str, timeout: int = 30):
    """Descarga una URL pública. Devuelve None solo ante 404.

    Los errores de red/otros códigos se propagan para que el publicador
    pueda decidir (no se inventan datos).
    """
    req = urllib.request.Request(
        url, headers={"User-Agent": "termux-nix-site-data/1"})
    last_err = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            last_err = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
    raise RuntimeError(f"no se pudo descargar {url}: {last_err}")


def _strict_json_loads(text: str, what: str):
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise RuntimeError(
                    f"JSON inválido en {what}: clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise RuntimeError(
            f"JSON inválido en {what}: constante no permitida: {value}")

    try:
        return json.loads(text, object_pairs_hook=no_dups,
                          parse_constant=no_const)
    except RuntimeError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"JSON inválido en {what}: {exc}") from exc


def load_json_bytes(raw: bytes, what: str):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"JSON inválido en {what}: {exc}") from exc
    return _strict_json_loads(text, what)


def latest_pins(repo_root: Path):
    pins = []
    for path in sorted((repo_root / "pins").glob("*.json")):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"pin ilegible ({path}): {exc}") from exc
        data = _strict_json_loads(text, str(path))
        if not isinstance(data, dict):
            raise RuntimeError(f"pin no es un objeto JSON: {path}")
        pin = data.get("pin")
        if not isinstance(pin, str) or not pin:
            raise RuntimeError(f"pin sin campo 'pin' válido: {path}")
        match = re.search(r"(v\d+(?:\.\d+)*(?:-[A-Za-z0-9._-]+)?)", pin)
        if not match:
            raise RuntimeError(f"pin sin tag de release reconocible: {path}")
        entry = dict(data)
        entry["_release_tag"] = match.group(1)
        pins.append(entry)
    pins.sort(key=lambda item: str(item.get("created", "")), reverse=True)
    return pins


def choose_release(args, repo_root: Path):
    pins = latest_pins(repo_root)
    if args.release:
        tag = args.release
    elif pins:
        tag = pins[0]["_release_tag"]
    else:
        raise RuntimeError(
            "no hay pins/*.json con release estable; pasa --release TAG")
    previous = None
    for pin in pins:
        if pin.get("_release_tag") != tag:
            previous = pin.get("_release_tag")
            break
    return tag, previous, pins


def read_local_or_http(local_path: Path | None, url: str, offline: bool):
    if local_path is not None and local_path.is_file():
        return local_path.read_bytes()
    if offline:
        return None
    return http_get(url)


def read_release_archive(repo: str, tag: str, arch: str,
                         local_dir: Path | None, offline: bool):
    base = f"https://github.com/{repo}/releases/download/{tag}"
    name = f"bootstrap-{arch}.tar.gz"
    manifest_name = name + ".json"
    sha_name = name + ".sha256"
    manifest_local = local_dir / manifest_name if local_dir else None
    sha_local = local_dir / sha_name if local_dir else None
    manifest_raw = read_local_or_http(
        manifest_local, f"{base}/{manifest_name}", offline)
    if manifest_raw is None:
        return None
    manifest = load_json_bytes(manifest_raw, f"manifiesto {manifest_name}")
    if manifest.get("arch") != arch:
        raise RuntimeError(
            f"el manifiesto de {name} declara arch={manifest.get('arch')!r}")
    sha_actual = manifest.get("sha256")
    if not isinstance(sha_actual, str) or not re.fullmatch(r"[0-9a-f]{64}", sha_actual):
        raise RuntimeError(f"manifiesto {manifest_name} sin sha256 válido")
    sha_raw = read_local_or_http(sha_local, f"{base}/{sha_name}", offline)
    if sha_raw is not None:
        published = sha_raw.decode("utf-8", "replace").strip().split()
        if not published or published[0] != sha_actual:
            raise RuntimeError(
                f"{sha_name} no coincide con el sha256 del manifiesto")
    size = manifest.get("size")
    if not isinstance(size, int) or size <= 0:
        size = 0
    return {
        "asset": name,
        "url": f"{base}/{name}",
        "manifest_url": f"{base}/{manifest_name}",
        "manifest_sig_url": f"{base}/{manifest_name}.sig",
        "sha256_url": f"{base}/{sha_name}",
        "sha256": sha_actual,
        "size": size,
        "size_human": f"{size / (1024 * 1024):.0f} MB" if size else "—",
        "manifest": manifest,
    }


def nix_version_from_manifests(manifests: dict):
    for arch in ARCHES:
        manifest = manifests.get(arch)
        if not manifest:
            continue
        for pkg in manifest.get("own_packages", []):
            if pkg.get("name") == "nix" and pkg.get("version"):
                full = str(pkg["version"])
                match = re.match(r"([0-9]+(?:\.[0-9]+)*)", full)
                return {
                    "version": match.group(1) if match else full,
                    "package_version": full,
                }
    return {"version": None, "package_version": None}


def tar_member(tar: tarfile.TarFile, suffix: str):
    for name in tar.getnames():
        cleaned = name[2:] if name.startswith("./") else name
        if cleaned == suffix:
            member = tar.getmember(name)
            fileobj = tar.extractfile(member)
            return fileobj.read() if fileobj else None
    return None


def inspect_cache_arch(arch: str, cache_dir: Path | None,
                       pages_base: str, offline: bool):
    local = cache_dir / arch if cache_dir else None
    base_url = f"{pages_base}/cache/{arch}"
    result = {
        "apt_packages": None,
        "catalog_rows": None,
        "flake_exposed": None,
        "narinfos": None,
        "generated": None,
        "flake_generated": None,
        "snapshot": None,
        "templates": [],
        "substituter": base_url,
    }

    raw = read_local_or_http(
        local / "manifest.json" if local else None,
        f"{base_url}/manifest.json", offline)
    if raw:
        manifest = load_json_bytes(raw, f"cache/{arch}/manifest.json")
        result["catalog_rows"] = manifest.get("catalog_rows")
        result["narinfos"] = manifest.get("narinfos")
        result["generated"] = manifest.get("generated")
        if isinstance(manifest.get("public_key"), str):
            result["public_key"] = manifest["public_key"]

    raw = read_local_or_http(
        local / "catalog.tsv" if local else None,
        f"{base_url}/catalog.tsv", offline)
    if raw:
        names = set()
        rows = 0
        for line in raw.decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            rows += 1
            name = line.split("\t", 1)[0]
            if name and name not in OWN_PACKAGES:
                names.add(name)
        result["apt_packages"] = len(names)
        if result["catalog_rows"] is None:
            result["catalog_rows"] = rows

    raw = read_local_or_http(
        local / "snapshot.json" if local else None,
        f"{base_url}/snapshot.json", offline)
    if raw:
        snap = load_json_bytes(raw, f"cache/{arch}/snapshot.json")
        if isinstance(snap.get("snapshot"), str):
            result["snapshot"] = snap["snapshot"]
        if not result["generated"] and snap.get("generated"):
            result["generated"] = snap.get("generated")

    raw = read_local_or_http(
        local / "termux-flake.tar.gz" if local else None,
        f"{base_url}/termux-flake.tar.gz", offline)
    if raw:
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
                catalog_raw = tar_member(tar, "catalog.json")
                if catalog_raw:
                    catalog = load_json_bytes(
                        catalog_raw, f"cache/{arch}/termux-flake/catalog.json")
                    packages = catalog.get("packages")
                    if isinstance(packages, dict):
                        result["flake_exposed"] = len(packages)
                    elif isinstance(catalog.get("count"), int):
                        result["flake_exposed"] = catalog["count"]
                    result["flake_generated"] = catalog.get("generated")
                templates = set()
                for name in tar.getnames():
                    cleaned = name[2:] if name.startswith("./") else name
                    match = re.match(r"^templates/([^/]+)/flake\.nix$", cleaned)
                    if match:
                        templates.add(match.group(1))
                result["templates"] = sorted(templates)
        except (tarfile.TarError, RuntimeError) as exc:
            log(f"AVISO: termux-flake.tar.gz de {arch} ilegible: {exc}")

    return result


def repo_templates(repo_root: Path):
    base = repo_root / "nix" / "termuxpkgs" / "templates"
    found = []
    if base.is_dir():
        for child in base.iterdir():
            if child.is_dir() and (child / "flake.nix").is_file():
                found.append(child.name)
    return found


def order_templates(names):
    known = [name for name in TEMPLATE_ORDER if name in names]
    extras = sorted(name for name in names if name not in TEMPLATE_ORDER)
    return known + extras


def read_s2(repo_root: Path):
    path = repo_root / "s2" / "packages.json"
    verified = {arch: [] for arch in ARCHES}
    packages = {}
    if not path.is_file():
        return {"verified": verified, "packages": packages}
    data = json.loads(path.read_text(encoding="utf-8"))
    for name, entry in (data.get("packages") or {}).items():
        if not isinstance(entry, dict):
            continue
        if entry.get("verified") is True:
            attrs = entry.get("verifiedArches") or []
            attr = entry.get("attr") or name
            packages[attr] = {
                "origin": entry.get("origin"),
                "class": entry.get("class"),
                "arches": sorted(str(a) for a in attrs),
            }
            for arch in attrs:
                if arch in verified and attr not in verified[arch]:
                    verified[arch].append(attr)
    for arch in verified:
        verified[arch] = sorted(verified[arch])
    return {"verified": verified, "packages": packages}


def read_remote_flake(cache_dir: Path | None, pages_base: str,
                      offline: bool, pins):
    local = cache_dir / "termux-multiarch" / "latest.json" if cache_dir else None
    raw = read_local_or_http(
        local, f"{pages_base}/cache/termux-multiarch/latest.json", offline)
    latest = None
    if raw:
        latest = load_json_bytes(raw, "termux-multiarch/latest.json")
    if isinstance(latest, dict) and latest.get("id"):
        tarball = latest.get("tarball") or {}
        agg_id = str(latest["id"])
        return {
            "id": agg_id,
            "id_short": agg_id[:12],
            "url": tarball.get("url"),
            "sha256": tarball.get("sha256"),
            "nar_hash": tarball.get("narHash"),
            "size": tarball.get("size"),
            "generated": latest.get("generated"),
            "latest_url": f"{pages_base}/cache/termux-multiarch/latest.json",
            "source": "latest.json",
        }
    for pin in pins:
        agg = pin.get("aggregator")
        if isinstance(agg, dict) and agg.get("id"):
            agg_id = str(agg["id"])
            return {
                "id": agg_id,
                "id_short": agg_id[:12],
                "url": agg.get("url"),
                "sha256": agg.get("sha256"),
                "nar_hash": agg.get("narHash"),
                "size": agg.get("size"),
                "generated": pin.get("created"),
                "latest_url": f"{pages_base}/cache/termux-multiarch/latest.json",
                "source": "pin",
            }
    return None


def build_data(args):
    repo_root = Path(args.repo_root).resolve()
    repo = args.repo
    owner, _, repo_name = repo.partition("/")
    if not owner or not repo_name:
        raise RuntimeError(f"repositorio inválido: {repo!r}")
    pages_base = f"https://{owner.lower()}.github.io/{repo_name}"
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else None
    local_manifests = (Path(args.release_manifests_dir).resolve()
                       if args.release_manifests_dir else None)
    tag, previous_tag, pins = choose_release(args, repo_root)

    manifests = {}
    bootstrap = {}
    for arch in ARCHES:
        info = read_release_archive(
            repo, tag, arch, local_manifests, args.offline)
        if info is None:
            log(f"AVISO: {tag} no publica bootstrap-{arch}.tar.gz.json")
            bootstrap[arch] = {"available": False}
            continue
        manifests[arch] = info.pop("manifest")
        bootstrap[arch] = {"available": True, **info}

    nix = nix_version_from_manifests(manifests)
    if not nix.get("version"):
        raise RuntimeError("no se pudo determinar la versión de Nix desde "
                           "los manifiestos del bootstrap")

    templates_found = set()
    architectures = {}
    for arch in ARCHES:
        cache_info = inspect_cache_arch(
            arch, cache_dir, pages_base, args.offline)
        templates_found.update(cache_info.pop("templates", []) or [])
        entry = dict(bootstrap.get(arch) or {"available": False})
        entry["catalog"] = cache_info
        architectures[arch] = entry

    if not templates_found:
        templates_found.update(repo_templates(repo_root))
    templates = order_templates(templates_found)

    s2 = read_s2(repo_root)
    remote = read_remote_flake(cache_dir, pages_base, args.offline, pins)
    if remote is None:
        log("AVISO: sin termux-multiarch/latest.json ni pin con agregador")

    verified_s2 = s2["verified"]
    s2_x86 = ", ".join(verified_s2.get("x86_64", [])) or "ninguno"
    s2_arm = ", ".join(verified_s2.get("aarch64", [])) or "ninguno"
    available_arches = [a for a in ARCHES
                        if architectures[a].get("available")]
    phone_note = "Teléfono aarch64 · Android 13 (API 33)"
    if previous_tag:
        phone_note += f" · validación base sobre {previous_tag}"
    compatibility = {
        "avd": "AVD x86_64 · Android 13 (API 33)",
        "phone": phone_note,
        "page_4k": "Validado",
        "page_16k": "Experimental (APK oficial pendiente upstream)",
        "s1": "Predeterminado",
        "s2_x86_64": s2_x86,
        "s2_aarch64": s2_arm,
        "templates_validation": (
            "Plantillas publicadas validadas en AVD x86_64 y MicroVM aarch64 4 KiB; "
            "teléfono físico y 16 KiB pendientes"),
        "catalog_note": (
            "Estar expuesto en el flake no implica que el paquete se haya "
            "ejecutado individualmente en Android"),
    }

    def safe(arch, *keys):
        cur = architectures.get(arch, {})
        for key in keys:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(key)
        return cur

    summary = {
        "architectures": ", ".join(available_arches) or "—",
        "templates": ", ".join(templates) or "—",
        "s2_x86_64": s2_x86,
        "s2_aarch64": s2_arm,
        "catalog_x86_64": safe("x86_64", "catalog", "apt_packages"),
        "catalog_aarch64": safe("aarch64", "catalog", "apt_packages"),
        "flake_x86_64": safe("x86_64", "catalog", "flake_exposed"),
        "flake_aarch64": safe("aarch64", "catalog", "flake_exposed"),
        "bootstrap_x86_64": safe("x86_64", "size_human"),
        "bootstrap_aarch64": safe("aarch64", "size_human"),
    }

    return {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "repository": repo,
        "repository_url": f"https://github.com/{repo}",
        "pages_url": f"{pages_base}/",
        "previous_release": previous_tag,
        "release": {
            "tag": tag,
            "kind": "stable",
            "url": f"https://github.com/{repo}/releases/tag/{tag}",
            "bootstrap_name": "termux-nix-bootstrap",
            "bootstrap_url": (
                f"https://github.com/{repo}/releases/download/{tag}/"
                "termux-nix-bootstrap"),
            "metadata_key_url": (
                f"https://github.com/{repo}/releases/download/{tag}/"
                "catalog-metadata.pub.pem"),
        },
        "nix": nix,
        "store_dir": (
            manifests.get(available_arches[0], {}).get("store_dir")
            if available_arches else None
        ) or "/data/data/com.termux/files/usr/nix/store",
        "architectures": architectures,
        "templates": templates,
        "counts": {
            "templates": len(templates),
            "s2_verified": sum(len(v) for v in verified_s2.values()),
        },
        "s2": s2,
        "remote_flake": remote,
        "compatibility": compatibility,
        "summary": summary,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="-", help="salida JSON (- = stdout)")
    ap.add_argument("--repo-root", default=str(ROOT))
    ap.add_argument("--repo", default="Leonisaurov/termux-nix")
    ap.add_argument("--release", default="",
                    help="tag estable (default: pin más reciente)")
    ap.add_argument("--cache-dir", default="",
                    help="directorio cache/ local (site | árbol Pages)")
    ap.add_argument("--release-manifests-dir", default="",
                    help="directorio local con bootstrap-<arch>.tar.gz.json "
                         "y .sha256 (para pruebas/offline)")
    ap.add_argument("--offline", action="store_true",
                    help="no hace HTTP; exige ficheros locales")
    args = ap.parse_args(argv)
    try:
        data = build_data(args)
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if args.out == "-":
            sys.stdout.write(text)
        else:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.name + f".tmp.{os.getpid()}")
            try:
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, out)
            except OSError:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
            log(f"escrito {out} (release {data['release']['tag']}, "
                f"plantillas {len(data['templates'])})")
    except Exception as exc:  # mensaje claro, rc=1
        print(f"site-data: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
