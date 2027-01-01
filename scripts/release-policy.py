#!/usr/bin/env python3
"""Política de release, cualificación y publicación (Workstream F2).

Un único módulo implementa las decisiones que antes estaban repartidas entre
workflows y scripts:

- modelo de estados de release distinguible;
- binding tag/commit de origen (CI-001);
- decisión de publicación explícita y separada de push/PR (CI-002/006);
- elegibilidad de promoción ligada a evidencia firmada y política (CI-003);
- semántica draft-first y comprobación de inmutabilidad fail-closed
  (CI-004/CI-006);
- inventario de cualificación obligatorio versionado (CI-011);
- clasificación de entorno 16 KiB real frente a inspección/host/emulación
  (CI-008);
- contrato de promoción futura S2 v2 sin publicar (sección 5).

Subcomandos:
  inventory
  evaluate --candidate-info FILE --pubkey FILE --evidence FILE
           [--candidate-sig FILE] [--evidence-sig FILE]
           --expected-source-commit SHA [--require-16k-claim]
           [--allow-local-dev] [--json]
  source-binding --repo DIR --tag TAG --commit SHA
  publication-decision --event EVENT --publish BOOL --state STATE
           [--pages] [--publication-completed]
  lookup-state --result-json FILE
  immutability --expected FILE --actual FILE
  draft-state --plan FILE --release FILE
  s2-v2-promotion --bindings FILE --sig FILE --pubkey FILE --repro FILE
           --commit SHA --adapter-sha SHA [--native-evidence FILE]
           [--repo-root DIR] [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEX64 = re.compile(r"^[0-9a-f]{64}$")
COMMIT40 = re.compile(r"^[0-9a-f]{40}$")
ARCHES = ("x86_64", "aarch64")

POLICY_VERSION = 1
EVIDENCE_SCHEMA = 1
EVIDENCE_KIND = "termux-nix-qualification-evidence"
AUTHORIZATION_KIND = "termux-nix-publication-authorization"

# Estados distinguibles del ciclo de vida (sección 4).
RELEASE_STATES = (
    "constructed_private",
    "integrity_verified",
    "qualification_incomplete",
    "qualification_failed",
    "qualification_passed",
    "promotion_eligible",
    "authorized_for_publication",
    "complete_stable_release",
)
STATE_INDEX = {name: i for i, name in enumerate(RELEASE_STATES)}

# Orden lineal permitido (las ramas de fallo/incompleto no retroceden a
# elegibles sin nueva evidencia).
_TRANSITIONS = {
    "constructed_private": {
        "integrity_verified", "qualification_incomplete",
        "qualification_failed"},
    "integrity_verified": {
        "qualification_incomplete", "qualification_failed",
        "qualification_passed"},
    "qualification_incomplete": {"qualification_failed",
                                  "qualification_passed"},
    "qualification_failed": set(),
    "qualification_passed": {"promotion_eligible"},
    "promotion_eligible": {"authorized_for_publication"},
    "authorized_for_publication": {"complete_stable_release"},
    "complete_stable_release": set(),
}

# Entornos distinguibles. Solo los *_16k con ejecución real acreditan 16 KiB.
ENVIRONMENTS = (
    "static-elf",
    "ubuntu-host",
    "android-emulator-4k",
    "android-physical-4k",
    "android-emulator-16k",
    "android-physical-16k",
)
ACTUAL_16K_ENVS = {"android-emulator-16k", "android-physical-16k"}
ANDROID_4K_ENVS = {"android-emulator-4k", "android-physical-4k"}
ANDROID_RUNTIME_ENVS = ACTUAL_16K_ENVS | ANDROID_4K_ENVS
CASE_STATUSES = {
    "passed", "failed", "skipped", "unavailable", "not_run",
}
PASSING = {"passed"}


def _inventory_cases():
    """Inventario obligatorio versionado (CI-011)."""
    cases = []
    def add(case_id, environments, description, arches=ARCHES):
        for arch in arches:
            cases.append({
                "id": case_id,
                "arch": arch,
                "mandatory": True,
                "environments": sorted(environments),
                "description": description,
            })
    integrity_envs = {"ubuntu-host", "android-emulator-4k",
                      "android-physical-4k", "android-emulator-16k",
                      "android-physical-16k"}
    add("release-provenance", integrity_envs,
        "candidate-info firmado liga commit completo, flake y snapshot")
    add("artifact-integrity", integrity_envs,
        "digests/tamaños de todos los componentes coinciden")
    add("artifact-signature", integrity_envs,
        "firmas de producción válidas (candidato y metadatos)")
    add("bootstrap-fresh-install", ANDROID_RUNTIME_ENVS,
        "instalación fresca del bootstrap candidato en Android")
    add("bootstrap-migration", ANDROID_RUNTIME_ENVS,
        "migración desde release previa en Android")
    add("neovim-functional", ANDROID_RUNTIME_ENVS,
        "gate funcional Neovim: runtime, Lua, libs nativas, edición/ejecución")
    add("s2-v1-compat", ANDROID_RUNTIME_ENVS,
        "bindings y verificación S2 v1 pública preservados")
    # Gate de capacidad 16 KiB: no es obligatorio declarar la capacidad, pero
    # si se declara debe tener ejecución real y no puede acreditarse con
    # inspección estática, host Ubuntu ni emulación 4 KiB.
    for case_id in ("android-16k-fresh-install", "android-16k-runtime"):
        for arch in ARCHES:
            cases.append({
                "id": case_id,
                "arch": arch,
                "mandatory": False,
                "capability": "android-16k",
                "environments": sorted(ACTUAL_16K_ENVS),
                "description": "ejecución real Android PAGE_SIZE=16384",
            })
    return {
        "policyVersion": POLICY_VERSION,
        "cases": cases,
        "capabilities": {
            "android-16k": {
                "claimable": False,
                "requiredCases": [
                    "android-16k-fresh-install", "android-16k-runtime"],
                "actualEnvironments": sorted(ACTUAL_16K_ENVS),
                "pageSizeBytes": 16384,
                "note": (
                    "Sin infraestructura Android 16 KiB disponible: el gate "
                    "queda BLOCKED y no se puede declarar soporte 16 KiB."),
            },
        },
    }


def mandatory_inventory() -> dict:
    return _inventory_cases()


class PolicyError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: Path, what: str) -> dict:
    def no_dups(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ValueError(f"clave duplicada: {key}")
            doc[key] = value
        return doc

    def no_const(value):
        raise ValueError(f"constante JSON no permitida: {value}")

    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"),
                         object_pairs_hook=no_dups, parse_constant=no_const)
    except Exception as exc:
        raise PolicyError(f"{what} ilegible ({path}): {exc}") from exc
    if not isinstance(doc, dict):
        raise PolicyError(f"{what} no es un objeto JSON")
    return doc


def verify_signature(pubkey: Path, data: Path, sig: Path) -> None:
    if not Path(pubkey).is_file():
        raise PolicyError(f"falta clave pública: {pubkey}")
    if not Path(data).is_file() or not Path(sig).is_file():
        raise PolicyError(f"falta {Path(data).name} o su firma")
    try:
        proc = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
             "-rawin", "-in", str(data), "-sigfile", str(sig)],
            capture_output=True, text=True)
    except OSError as exc:
        raise PolicyError(
            f"no se pudo ejecutar openssl para {Path(data).name}: {exc}") from exc
    if proc.returncode != 0:
        raise PolicyError(
            f"firma inválida para {Path(data).name}: "
            f"{proc.stderr.strip()[-300:]}")


def _load_candidate_provenance():
    path = ROOT / "scripts" / "candidate-provenance.py"
    spec = importlib.util.spec_from_file_location(
        "candidate_provenance_release_policy", path)
    if spec is None or spec.loader is None:
        raise PolicyError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_s2_bindings():
    path = ROOT / "scripts" / "s2-candidate-v2-bindings.py"
    spec = importlib.util.spec_from_file_location(
        "s2_candidate_v2_bindings_policy", path)
    if spec is None or spec.loader is None:
        raise PolicyError(f"no se pudo cargar {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def validate_state_transition(current: str, target: str) -> None:
    if current not in STATE_INDEX:
        raise PolicyError(f"estado de origen desconocido: {current!r}")
    if target not in STATE_INDEX:
        raise PolicyError(f"estado destino desconocido: {target!r}")
    if target not in _TRANSITIONS[current]:
        raise PolicyError(
            f"transición de release inválida: {current} -> {target}")


def derive_qualification_state(cases: list, inventory: dict, arch: str,
                               require_16k_claim: bool) -> dict:
    """Valida casos contra inventario; distingue todos los resultados."""
    if not isinstance(cases, list):
        raise PolicyError("cases debe ser una lista")
    seen = {}
    for item in cases:
        if not isinstance(item, dict):
            raise PolicyError("caso de cualificación no es objeto")
        cid = item.get("id")
        car = item.get("arch")
        status = item.get("status")
        env = item.get("environment")
        if not isinstance(cid, str) or not cid:
            raise PolicyError("caso sin id")
        if car not in ARCHES:
            raise PolicyError(f"caso {cid}: arch inválida {car!r}")
        if status not in CASE_STATUSES:
            raise PolicyError(f"caso {cid}: status inválido {status!r}")
        if env not in ENVIRONMENTS:
            raise PolicyError(f"caso {cid}: environment inválido {env!r}")
        key = (cid, car)
        if key in seen:
            raise PolicyError(f"caso duplicado: {cid}/{car}")
        seen[key] = item

    required = [c for c in inventory["cases"]
                if c.get("mandatory") and c["arch"] == arch]
    reasons = []
    outcomes = {}
    for spec in required:
        key = (spec["id"], spec["arch"])
        item = seen.get(key)
        if item is None:
            outcomes[f"{spec['id']}/{arch}"] = "missing"
            reasons.append(f"mandatory-case-missing:{spec['id']}/{arch}")
            continue
        status = item["status"]
        outcomes[f"{spec['id']}/{arch}"] = status
        if status not in PASSING:
            reasons.append(f"mandatory-case-{status}:{spec['id']}/{arch}")
            continue
        if item["environment"] not in spec["environments"]:
            reasons.append(
                f"mandatory-case-environment-not-accepted:{spec['id']}/{arch}:"
                f"{item['environment']}")
    failed = any(v in ("failed",) for v in outcomes.values())
    incomplete = any(v in ("missing", "skipped", "unavailable", "not_run")
                     for v in outcomes.values())
    env_reasons = [r for r in reasons
                   if r.startswith("mandatory-case-environment")]
    if not reasons:
        state = "qualification_passed"
    elif failed:
        state = "qualification_failed"
    elif env_reasons and not incomplete and any(
            v == "passed" for v in outcomes.values()):
        state = "qualification_failed"
    else:
        state = "qualification_incomplete"

    # Gate 16 KiB: separa evidencia real de inspección/host/emulación 4 KiB.
    claimed = bool(require_16k_claim)
    if not claimed:
        for item in cases:
            caps = item.get("capabilities") or []
            if "android-16k" in caps and item.get("status") == "passed":
                claimed = True
    capability = {
        "android-16k": {
            "claimed": claimed,
            "state": "not-claimed",
            "reasons": [],
        }
    }
    if claimed:
        cap_spec = inventory["capabilities"]["android-16k"]
        cap_reasons = []
        for case_id in cap_spec["requiredCases"]:
            item = seen.get((case_id, arch))
            if item is None:
                cap_reasons.append(f"16k-case-missing:{case_id}/{arch}")
                continue
            if item.get("status") != "passed":
                cap_reasons.append(
                    f"16k-case-{item.get('status')}:{case_id}/{arch}")
            if item.get("environment") not in ACTUAL_16K_ENVS:
                cap_reasons.append(
                    f"16k-not-actual-execution:{case_id}/{arch}:"
                    f"{item.get('environment')}")
            if item.get("pageSizeBytes") != 16384 \
                    or item.get("actualExecution") is not True:
                cap_reasons.append(
                    f"16k-missing-page-size-evidence:{case_id}/{arch}")
        capability["android-16k"] = {
            "claimed": True,
            "state": "blocked" if cap_reasons else "passed",
            "reasons": cap_reasons,
        }
        if cap_reasons:
            reasons.extend(cap_reasons)
            state = ("qualification_failed"
                     if state == "qualification_passed"
                     else state)

    return {
        "state": state,
        "policyVersion": inventory["policyVersion"],
        "arch": arch,
        "outcomes": outcomes,
        "reasons": reasons,
        "capabilities": capability,
    }


def evaluate_evidence(*, candidate_info: Path, pubkey: Path,
                      evidence: Path,
                      candidate_sig: Path | None = None,
                      evidence_sig: Path | None = None,
                      expected_source_commit: str,
                      require_16k_claim: bool = False,
                      allow_local_dev: bool = False) -> dict:
    """Evalúa elegibilidad de promoción de un candidato privado."""
    if not isinstance(expected_source_commit, str) \
            or not COMMIT40.match(expected_source_commit):
        raise PolicyError(
            "expected-source-commit debe ser SHA completo de 40 hex")
    prov_mod = _load_candidate_provenance()
    candidate_sig = candidate_sig or Path(str(candidate_info) + ".sig")
    evidence_sig = evidence_sig or Path(str(evidence) + ".sig")
    try:
        info = prov_mod.verify_candidate(
            candidate_info=candidate_info, sig=candidate_sig,
            pubkey=None if allow_local_dev else pubkey,
            expected_commit=expected_source_commit)
    except Exception as exc:
        raise PolicyError(f"candidato inválido: {exc}") from exc
    if not allow_local_dev:
        verify_signature(pubkey, evidence, evidence_sig)
    ev = _load_json(evidence, "evidencia de cualificación")
    required = {
        "schema", "kind", "policyVersion", "source", "candidate",
        "artifacts", "cases", "generated",
    }
    allowed = required | {"capabilityClaims", "authorization"}
    missing = required - set(ev)
    extra = set(ev) - allowed
    if missing or extra:
        raise PolicyError(
            f"evidencia con claves inesperadas (faltan={sorted(missing)}, "
            f"sobran={sorted(extra)})")
    if ev["schema"] != EVIDENCE_SCHEMA or ev["kind"] != EVIDENCE_KIND:
        raise PolicyError("evidencia con schema/kind no soportado")
    if ev["policyVersion"] != POLICY_VERSION:
        raise PolicyError(
            f"evidencia de política obsoleta: {ev['policyVersion']} != "
            f"{POLICY_VERSION}")
    source = ev["source"]
    if not isinstance(source, dict) or not isinstance(
            source.get("commit"), str) \
            or not COMMIT40.match(source["commit"]):
        raise PolicyError("evidencia sin source.commit SHA completo")
    if source["commit"] != info["source"]["commit"]:
        raise PolicyError(
            f"evidencia de otro commit: {source['commit']} != "
            f"{info['source']['commit']}")
    if source["commit"] != expected_source_commit:
        raise PolicyError("source.commit no coincide con el esperado")
    if source.get("releaseTag") and source.get("releaseTagCommit"):
        if not COMMIT40.match(source["releaseTagCommit"]) \
                or source["releaseTagCommit"] != source["commit"]:
            raise PolicyError("releaseTagCommit no coincide con source.commit")
    cand = ev["candidate"]
    if not isinstance(cand, dict):
        raise PolicyError("evidencia sin candidate")
    if cand.get("arch") != info["arch"]:
        raise PolicyError("arch de evidencia no coincide con candidato")
    if cand.get("snapshot") != info["snapshot"]:
        raise PolicyError("snapshot de evidencia no coincide con candidato")
    if cand.get("catalogId") != info["flake"]["catalog_id"]:
        raise PolicyError("catalogId de evidencia no coincide con candidato")
    if cand.get("termuxpkgsSha256") != info["flake"]["termuxpkgs_sha256"]:
        raise PolicyError("termuxpkgs de evidencia no coincide con candidato")
    comps = cand.get("components")
    if comps != info["components"]:
        raise PolicyError(
            "components de evidencia no coinciden con candidate-info")
    arts = ev["artifacts"]
    if not isinstance(arts, dict) or not arts:
        raise PolicyError("evidencia sin artifacts")
    for name, digest in arts.items():
        if not isinstance(name, str) or not isinstance(digest, str) \
                or not HEX64.match(digest):
            raise PolicyError(f"artifact inválido en evidencia: {name!r}")
    for name, meta in info["components"].items():
        if arts.get(name) != meta["sha256"]:
            raise PolicyError(
                f"digest de artefacto {name} no coincide con candidate-info")
    # Evidencia de otra generación: los componentes ya se comprobaron; además
    # cualquier artifact extra declarado debe ser consistente con el archivo
    # de evidencia (si se aporta fixture no aplica aquí).
    claims = ev.get("capabilityClaims") or {}
    if not isinstance(claims, dict):
        raise PolicyError("capabilityClaims inválido")
    claim_16k = bool(claims.get("android-16k")) or require_16k_claim
    verdict = derive_qualification_state(
        ev["cases"], mandatory_inventory(), info["arch"], claim_16k)
    state = verdict["state"]
    if state == "qualification_passed":
        # Un estado elegible sigue sin estar autorizado a publicar.
        next_state = "promotion_eligible"
    elif state == "qualification_failed":
        next_state = "qualification_failed"
    else:
        next_state = "qualification_incomplete"
    result = {
        "state": next_state,
        "promotionEligible": next_state == "promotion_eligible",
        "qualification": verdict,
        "candidate": {
            "commit": info["source"]["commit"],
            "arch": info["arch"],
            "snapshot": info["snapshot"],
            "catalogId": info["flake"]["catalog_id"],
            "termuxpkgsSha256": info["flake"]["termuxpkgs_sha256"],
            "artifacts": arts,
            "toolchain": info.get("toolchain") or {},
        },
        "policyVersion": POLICY_VERSION,
        "signaturesVerified": not allow_local_dev,
        "localDevPolicy": bool(allow_local_dev),
        "stableReleaseReady": False,
        "note": (
            "promotion_eligible no autoriza publicación; se requiere una "
            "autorización explícita y el contrato de release draft-first"),
    }
    auth = ev.get("authorization")
    if auth is not None:
        if not isinstance(auth, dict) or auth.get("kind") != AUTHORIZATION_KIND:
            raise PolicyError("authorization inválida")
        if auth.get("sourceCommit") != source["commit"]:
            raise PolicyError("authorization de otro commit")
        if next_state == "promotion_eligible":
            validate_state_transition("promotion_eligible",
                                      "authorized_for_publication")
            result["state"] = "authorized_for_publication"
            result["authorized"] = True
    return result


def verify_source_binding(repo: Path, tag: str, commit: str) -> dict:
    """CI-001: asocia tag de release con commit completo exacto."""
    if not isinstance(commit, str) or not COMMIT40.match(commit):
        raise PolicyError(
            f"commit debe ser SHA completo de 40 hex: {commit!r}")
    if not isinstance(tag, str) or not tag or "/" in tag or ".." in tag:
        raise PolicyError(f"tag inválido: {tag!r}")
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify",
         f"refs/tags/{tag}^{{commit}}"],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise PolicyError(
            f"tag {tag} no resuelve a commit: "
            f"{proc.stderr.strip()[-300:]}")
    actual = proc.stdout.strip()
    if not COMMIT40.match(actual):
        raise PolicyError(f"tag {tag} apunta a commit no completo: {actual}")
    if actual != commit:
        raise PolicyError(
            f"tag {tag} apunta a {actual}, no a {commit}")
    return {"tag": tag, "commit": actual, "verified": True}


def decide_publication(*, event: str, publish: bool, state: str,
                       pages: bool = False,
                       publication_completed: bool = False) -> dict:
    """CI-002/CI-006: solo publicación explícita desde workflow_dispatch."""
    reasons = []
    allowed = True
    if event in ("push", "pull_request", "pull_request_target", "schedule"):
        allowed = False
        reasons.append(f"evento no autorizado para publicar: {event}")
    elif event not in ("workflow_dispatch", "workflow_call"):
        allowed = False
        reasons.append(f"evento desconocido para publicación: {event}")
    if publish is not True:
        allowed = False
        reasons.append("publish no es explícitamente true")
    if state not in ("authorized_for_publication", "promotion_eligible"):
        allowed = False
        reasons.append(f"estado no elegible para publicar: {state}")
    if pages:
        if not publication_completed:
            allowed = False
            reasons.append("Pages requiere publicación completada")
        # El estado debe seguir siendo elegible (o explícitamente autorizado):
        # un estado fallido/incompleto/privado nunca llega a Pages.
        if state not in ("promotion_eligible", "authorized_for_publication"):
            allowed = False
            reasons.append("Pages requiere estado elegible/autorizado")
    return {
        "allowed": allowed,
        "event": event,
        "publish": bool(publish),
        "state": state,
        "pages": bool(pages),
        "publicationCompleted": bool(publication_completed),
        "reasons": reasons,
    }


def classify_release_lookup(result: dict) -> dict:
    """CI-006: distingue ausencia confirmada de error/ambiguo."""
    if not isinstance(result, dict):
        raise PolicyError("resultado de lookup no es objeto")
    if result.get("ok") is True:
        rel = result.get("release")
        if rel is None:
            raise PolicyError("lookup ok sin release (ambiguo)")
        return {"state": "present", "release": rel}
    status = result.get("status")
    error = result.get("error")
    # Solo un 404 explícito y sin error ambiguo confirma ausencia.
    if status == 404 and result.get("confirmedAbsent") is True:
        return {"state": "absent"}
    if status == 404 and result.get("confirmedAbsent") is None \
            and not error:
        raise PolicyError(
            "404 sin confirmación explícita: estado ambiguo, fail-closed")
    detail = error or f"status={status}"
    return {"state": "error", "detail": str(detail)}


def check_immutable_release(expected: dict, actual: dict) -> dict:
    """CI-006: nunca autoriza sobrescribir un release existente."""
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        raise PolicyError("expected/actual deben ser objetos")
    tag = expected.get("tag")
    commit = expected.get("commit")
    assets = expected.get("assets")
    if not isinstance(tag, str) or not isinstance(commit, str) \
            or not COMMIT40.match(commit) \
            or not isinstance(assets, dict) or not assets:
        raise PolicyError("expected inválido")
    if actual.get("tag_name") != tag:
        raise PolicyError(
            f"release existente con tag distinto: {actual.get('tag_name')!r}")
    if actual.get("target_commitish") not in (commit, None):
        raise PolicyError(
            f"release existente apunta a {actual.get('target_commitish')!r}")
    if actual.get("target_commitish") is None:
        raise PolicyError("release existente sin commit verificable")
    if actual.get("draft") is not False or actual.get("prerelease") is not False:
        raise PolicyError("release destino existente no es estable publicado")
    a_assets = actual.get("assets")
    if not isinstance(a_assets, list):
        raise PolicyError("assets del release existente ilegibles")
    actual_map = {}
    for a in a_assets:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            raise PolicyError("asset existente inválido")
        actual_map[a["name"]] = {
            "size": a.get("size"),
            "digest": a.get("digest"),
        }
    if set(actual_map) != {str(k) for k in assets}:
        raise PolicyError(
            f"assets existentes difieren: {sorted(actual_map)} vs "
            f"{sorted(str(k) for k in assets)}")
    for name, meta in assets.items():
        got = actual_map[str(name)]
        want_sha = meta.get("sha256") if isinstance(meta, dict) else None
        want_size = meta.get("size") if isinstance(meta, dict) else None
        if got.get("size") != want_size:
            raise PolicyError(f"tamaño existente difiere para {name}")
        if want_sha is not None:
            digest = got.get("digest")
            if digest != f"sha256:{want_sha}":
                raise PolicyError(
                    f"digest existente no verificable o distinto para {name}: "
                    f"{digest!r}")
    return {"immutable": True, "tag": tag, "assets": len(assets)}


def draft_release_state(plan: dict, release: dict | None) -> dict:
    """CI-004: draft-first; un fallo deja draft incompleto reanudable."""
    if not isinstance(plan, dict):
        raise PolicyError("plan inválido")
    target = plan.get("tag")
    commit = plan.get("commit")
    required = plan.get("required_assets")
    if not isinstance(target, str) or not target \
            or not isinstance(commit, str) or not COMMIT40.match(commit) \
            or not isinstance(required, list) or not required:
        raise PolicyError("plan inválido o incompleto")
    if release is None:
        return {
            "state": "draft_needed",
            "tag": target,
            "commit": commit,
            "missing": sorted(required),
            "publicVisible": False,
        }
    if not isinstance(release, dict):
        raise PolicyError("release inválido")
    if release.get("tag_name") != target:
        raise PolicyError(f"release destino no coincide: {target}")
    if release.get("target_commitish") not in (commit, None):
        raise PolicyError("release apunta a otro commit")
    if release.get("target_commitish") is None:
        raise PolicyError("release sin commit verificable")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise PolicyError("assets ilegibles")
    present = {a.get("name") for a in assets
               if isinstance(a, dict) and a.get("name")}
    missing = sorted(n for n in required if n not in present)
    draft = release.get("draft")
    if draft is True:
        if missing:
            return {
                "state": "draft_incomplete",
                "tag": target,
                "commit": commit,
                "missing": missing,
                "publicVisible": False,
                "resumable": True,
            }
        return {
            "state": "ready_to_finalize",
            "tag": target,
            "commit": commit,
            "missing": [],
            "publicVisible": False,
        }
    if draft is False:
        if missing:
            raise PolicyError(
                "release estable publicado con assets incompletos: "
                f"faltan {missing}")
        return {
            "state": "complete_stable_release",
            "tag": target,
            "commit": commit,
            "missing": [],
            "publicVisible": True,
        }
    raise PolicyError("estado draft/prerelease del release ambiguo")


def s2_v2_promotion(*, bindings: Path, sig: Path, pubkey: Path,
                    reproducibility: Path, source_commit: str,
                    adapter_sha: str,
                    native_evidence: Path | None = None,
                    repo_root: Path = ROOT) -> dict:
    """Contrato de promoción futura S2 v2 sin publicar (sección 5)."""
    if not COMMIT40.match(source_commit or ""):
        raise PolicyError("source_commit debe ser SHA completo de 40 hex")
    if not HEX64.match(adapter_sha or ""):
        raise PolicyError("adapter_sha debe ser sha256 hex de 64")
    bind_mod = _load_s2_bindings()
    verify_signature(pubkey, bindings, sig)
    doc = _load_json(bindings, "bindings S2 v2")
    try:
        bind_mod.verify_document(
            doc, repo_root=repo_root, arch=doc.get("arch"),
            commit=source_commit)
    except Exception as exc:
        raise PolicyError(f"bindings S2 v2 inválidos: {exc}") from exc
    if doc.get("adapterVersion") != 2:
        raise PolicyError("adapterVersion != 2")
    if doc.get("candidateAdapterSha256") != adapter_sha:
        raise PolicyError("adapter sha no coincide")
    if doc.get("commit") != source_commit:
        raise PolicyError("source commit de bindings no coincide")
    if doc.get("privateOnly") is not True or doc.get("published") is not False:
        raise PolicyError("bindings S2 v2 no son privados")
    arch = doc.get("arch")
    if arch not in ARCHES:
        raise PolicyError("arch de bindings inválida")
    repro = _load_json(reproducibility, "reproducibilidad S2 v2")
    if repro.get("ok") is not True or repro.get("adapterVersion") != 2:
        raise PolicyError("reproducibilidad S2 v2 no válida")
    if repro.get("builds") != 2 or repro.get("independent") is not True:
        raise PolicyError("reproducibilidad S2 v2 incompleta")
    pkg_names = sorted((doc.get("packages") or {}).keys())
    if not pkg_names:
        raise PolicyError("bindings sin paquetes")
    if sorted(repro.get("packages") or []) != pkg_names:
        raise PolicyError("reproducibilidad de otros paquetes")
    if repro.get("arch") != arch:
        raise PolicyError("reproducibilidad de otra arquitectura")
    checks = {
        "adapterVersion": True,
        "adapterDigest": True,
        "signedBinding": True,
        "sourceCommit": True,
        "packageIdentities": True,
        "derivationIdentities": all(
            isinstance(p.get("drvPath"), str) and p["drvPath"]
            for p in doc["packages"].values()),
        "artifactIntegrity": all(
            isinstance((p.get("binding") or {}).get("outPath"), str)
            and (p["binding"]["outPath"]).startswith("/")
            and isinstance((p.get("binding") or {}).get("narHash"), str)
            and p["binding"]["narHash"].startswith("sha256:")
            for p in doc["packages"].values()),
        "reproducibility": True,
    }
    if not checks["derivationIdentities"] or not checks["artifactIntegrity"]:
        raise PolicyError("identidades de paquete/derivación/artefacto incompletas")
    reasons = []
    native = None
    if native_evidence is None:
        reasons.append("native-execution-qualification-missing")
    else:
        native = _load_json(native_evidence, "evidencia nativa S2 v2")
        if native.get("sourceCommit") != source_commit:
            reasons.append("native-source-commit-mismatch")
        if native.get("adapterVersion") != 2 \
                or native.get("adapterSha256") != adapter_sha:
            reasons.append("native-adapter-mismatch")
        if native.get("arch") != arch:
            reasons.append("native-arch-mismatch")
        if native.get("environment") not in ANDROID_RUNTIME_ENVS:
            reasons.append("native-environment-not-android-runtime")
        if native.get("actualExecution") is not True:
            reasons.append("native-not-actual-execution")
        if native.get("status") != "passed":
            reasons.append(f"native-status-{native.get('status')}")
        if sorted(native.get("packages") or []) != pkg_names:
            reasons.append("native-packages-mismatch")
        if "(4 KiB:" in str(native.get("environment", "")):
            reasons.append("native-environment-invalid")
        # 16 KiB declarado exige evidencia real 16 KiB (no 4 KiB).
        if native.get("claims16k") is True and \
                native.get("environment") not in ACTUAL_16K_ENVS:
            reasons.append("native-16k-claim-without-16k-evidence")
    ready = not reasons and not doc.get("publicBindingsModified")
    state = ("promotion_eligible" if ready
             else "constructed_private")
    return {
        "state": state,
        "promotionReady": ready,
        "publicationPerformed": False,
        "publicBindingsModified": False,
        "arch": arch,
        "sourceCommit": source_commit,
        "adapterVersion": 2,
        "adapterSha256": adapter_sha,
        "packages": pkg_names,
        "checks": checks,
        "nativeExecutionQualified": native is not None and not any(
            r.startswith("native-") for r in reasons),
        "reasons": reasons,
        "note": (
            "La promoción pública de S2 v2 queda bloqueada hasta acreditar "
            "ejecución nativa Android y autorización explícita; los bindings "
            "v1 públicos y s2/packages.json no se modifican."),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("inventory")

    ev = sub.add_parser("evaluate")
    ev.add_argument("--candidate-info", required=True, type=Path)
    ev.add_argument("--candidate-sig", type=Path, default=None)
    ev.add_argument("--pubkey", required=True, type=Path)
    ev.add_argument("--evidence", required=True, type=Path)
    ev.add_argument("--evidence-sig", type=Path, default=None)
    ev.add_argument("--expected-source-commit", required=True)
    ev.add_argument("--require-16k-claim", action="store_true")
    ev.add_argument("--allow-local-dev", action="store_true")
    ev.add_argument("--json", action="store_true")

    sb = sub.add_parser("source-binding")
    sb.add_argument("--repo", required=True, type=Path)
    sb.add_argument("--tag", required=True)
    sb.add_argument("--commit", required=True)

    pd = sub.add_parser("publication-decision")
    pd.add_argument("--event", required=True)
    pd.add_argument("--publish", required=True)
    pd.add_argument("--state", required=True)
    pd.add_argument("--pages", action="store_true")
    pd.add_argument("--publication-completed", action="store_true")

    lk = sub.add_parser("lookup-state")
    lk.add_argument("--result-json", required=True, type=Path)

    im = sub.add_parser("immutability")
    im.add_argument("--expected", required=True, type=Path)
    im.add_argument("--actual", required=True, type=Path)

    ds = sub.add_parser("draft-state")
    ds.add_argument("--plan", required=True, type=Path)
    ds.add_argument("--release", type=Path, default=None)

    s2 = sub.add_parser("s2-v2-promotion")
    s2.add_argument("--bindings", required=True, type=Path)
    s2.add_argument("--sig", required=True, type=Path)
    s2.add_argument("--pubkey", required=True, type=Path)
    s2.add_argument("--repro", required=True, type=Path)
    s2.add_argument("--commit", required=True)
    s2.add_argument("--adapter-sha", required=True)
    s2.add_argument("--native-evidence", type=Path, default=None)
    s2.add_argument("--repo-root", type=Path, default=ROOT)
    s2.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "inventory":
            print(json.dumps(mandatory_inventory(), indent=2,
                             sort_keys=True))
            return 0
        if args.cmd == "evaluate":
            res = evaluate_evidence(
                candidate_info=args.candidate_info, pubkey=args.pubkey,
                evidence=args.evidence, candidate_sig=args.candidate_sig,
                evidence_sig=args.evidence_sig,
                expected_source_commit=args.expected_source_commit,
                require_16k_claim=args.require_16k_claim,
                allow_local_dev=args.allow_local_dev)
            print(json.dumps(res, indent=2, sort_keys=True))
            return 0 if res["promotionEligible"] or \
                res["state"] == "authorized_for_publication" else 2
        if args.cmd == "source-binding":
            print(json.dumps(
                verify_source_binding(args.repo, args.tag, args.commit),
                sort_keys=True))
            return 0
        if args.cmd == "publication-decision":
            publish = str(args.publish).strip().lower() in ("true", "1", "yes")
            res = decide_publication(
                event=args.event, publish=publish, state=args.state,
                pages=args.pages,
                publication_completed=args.publication_completed)
            print(json.dumps(res, sort_keys=True))
            return 0 if res["allowed"] else 3
        if args.cmd == "lookup-state":
            res = classify_release_lookup(
                _load_json(args.result_json, "lookup"))
            print(json.dumps(res, sort_keys=True))
            return 0 if res["state"] in ("present", "absent") else 1
        if args.cmd == "immutability":
            res = check_immutable_release(
                _load_json(args.expected, "expected"),
                _load_json(args.actual, "actual"))
            print(json.dumps(res, sort_keys=True))
            return 0
        if args.cmd == "draft-state":
            rel = None
            if args.release is not None:
                rel = _load_json(args.release, "release")
            res = draft_release_state(
                _load_json(args.plan, "plan"), rel)
            print(json.dumps(res, sort_keys=True))
            return 0
        if args.cmd == "s2-v2-promotion":
            res = s2_v2_promotion(
                bindings=args.bindings, sig=args.sig, pubkey=args.pubkey,
                reproducibility=args.repro, source_commit=args.commit,
                adapter_sha=args.adapter_sha,
                native_evidence=args.native_evidence,
                repo_root=args.repo_root)
            print(json.dumps(res, indent=2, sort_keys=True))
            return 0 if res["promotionReady"] else 2
    except PolicyError as exc:
        print(f"release-policy: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
