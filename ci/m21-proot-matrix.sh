#!/usr/bin/env bash
# Verificaciones fail-closed de la matriz M21 RC2 contra proot-termux.
# Solo orquesta comprobaciones: no modifica el checkout pineado de proot-termux.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PROOT_COMMIT="0317fa618432d7350f2f2d7a4bc941144cde5643"
RC2_TAG="v0.3.0-m21-rc2"
RC2_TAG_COMMIT="d1d9f824ea4c56f2227a29b3d15458b072034f9e"

CANDIDATE_ASSET="candidate-v0.3.0-m21-rc2.json"
CANDIDATE_SHA="1cd2b7dadcc55f94247a04111b46b1405bad9938d8023a95837eda77b7ea6a2a"
CANDIDATE_SIG_SHA="a2dd5f760050ab2f3ababac740b44fae5d1f76eb740236f5fce58490e0ff5d14"
PIN_ASSET="pin-termux-nix-v0.3.0-m21-rc2.json"
PIN_SHA="31d6bc309e8149281ade9883440b39e7ea8a65c9fd497b07720498e40ed4c701"
PIN_SIG_SHA="8bd33b8273632b1ce2817aad7f18649db74f3a1c7a868cb12448d3684908bbc7"

MAIN_X86_SNAPSHOT="018415f7e50b11a1ee44bffc41e8c500235b56757e0338bef8ee84dd0c4bc73a"
MAIN_AARCH64_SNAPSHOT="9480d9d558490ff0548b5cb0e8730c9569e5c7bccf397b7affdd70f7e1d09afb"
AGGREGATOR_ID="e7b0664736610f44e072cf14577004ad454d8f950c3f91379d7abb8d63c30561"
PUBLIC_KEY_NAME="termux-catalog:uBAnBNJofT62+/hOuvI1ZWMc8s7+RSJLK2U2TbEqtIw="

BOOT_X86_SHA="f7abe9f57db734f691232a79169518839c8874f5422178c5bff0d9556e4aa0e9"
BOOT_X86_SIZE="113935664"
BOOT_AARCH64_SHA="d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12"
BOOT_AARCH64_SIZE="112136160"

die() { printf 'm21-proot-matrix: FAIL %s\n' "$*" >&2; exit 1; }
log() { printf 'm21-proot-matrix: %s\n' "$*"; }

sha256_of() { sha256sum "$1" | awk '{print $1}'; }

fetch() {
  local url="$1" out="$2"
  mkdir -p "$(dirname "$out")"
  curl -fL --retry 3 --max-time 900 -o "$out.part" "$url"
  mv "$out.part" "$out"
}

cmd_verify_candidate() {
  local out="${1:-${RUNNER_TEMP:-/tmp/opencode}/m21-proot/candidate}"
  mkdir -p "$out"
  local base="https://github.com/Leonisaurov/termux-nix/releases/download/catalog-snapshots"
  for asset in "$CANDIDATE_ASSET" "$CANDIDATE_ASSET.sig" "$PIN_ASSET" "$PIN_ASSET.sig"; do
    [ -s "$out/$asset" ] || fetch "$base/$asset" "$out/$asset"
  done
  [ "$(sha256_of "$out/$CANDIDATE_ASSET")" = "$CANDIDATE_SHA" ] ||
    die "sha256 de $CANDIDATE_ASSET no coincide con el pineado"
  [ "$(sha256_of "$out/$CANDIDATE_ASSET.sig")" = "$CANDIDATE_SIG_SHA" ] ||
    die "sha256 de $CANDIDATE_ASSET.sig no coincide con el pineado"
  [ "$(sha256_of "$out/$PIN_ASSET")" = "$PIN_SHA" ] ||
    die "sha256 de $PIN_ASSET no coincide con el pineado"
  [ "$(sha256_of "$out/$PIN_ASSET.sig")" = "$PIN_SIG_SHA" ] ||
    die "sha256 de $PIN_ASSET.sig no coincide con el pineado"

  local pub="$REPO_ROOT/keys/catalog-metadata.pub.pem"
  openssl pkeyutl -verify -pubin -inkey "$pub" -rawin \
    -in "$out/$CANDIDATE_ASSET" -sigfile "$out/$CANDIDATE_ASSET.sig" >/dev/null ||
    die "firma Ed25519 inválida del manifiesto de candidato"
  openssl pkeyutl -verify -pubin -inkey "$pub" -rawin \
    -in "$out/$PIN_ASSET" -sigfile "$out/$PIN_ASSET.sig" >/dev/null ||
    die "firma Ed25519 inválida del pin de candidato"

  python3 "$REPO_ROOT/scripts/candidate-manifest.py" verify \
    --manifest "$out/$CANDIDATE_ASSET" \
    --sig "$out/$CANDIDATE_ASSET.sig" \
    --pin "$out/$PIN_ASSET" \
    --pubkey "$pub" >/dev/null ||
    die "candidate-manifest.py verify falló"

  python3 - "$out/$CANDIDATE_ASSET" "$out/$PIN_ASSET" \
    "$MAIN_X86_SNAPSHOT" "$MAIN_AARCH64_SNAPSHOT" "$AGGREGATOR_ID" \
    "$RC2_TAG" "$PUBLIC_KEY_NAME" <<'PY'
import json, sys
manifest, pin = sys.argv[1], sys.argv[2]
want_x86, want_arm, want_agg, want_tag, want_key = sys.argv[3:8]
doc = json.load(open(manifest))
pindoc = json.load(open(pin))
assert doc["tag"] == want_tag, doc.get("tag")
assert doc["not_stable"] is True
assert doc["stable_release"] == "v0.2.2-m20", doc.get("stable_release")
assert doc["source_count"] == len(doc["sources"]) == 10, doc.get("source_count")
assert doc["aggregator"]["id"] == want_agg, doc["aggregator"].get("id")
main = doc["sources"]["termux-main"]
assert main["x86_64"]["snapshot"] == want_x86, main["x86_64"].get("snapshot")
assert main["aarch64"]["snapshot"] == want_arm, main["aarch64"].get("snapshot")
assert pindoc.get("pin") == f"termux-nix-{want_tag}", pindoc.get("pin")
assert "NO estable" in pindoc.get("description", ""), pindoc.get("description")
assert pindoc["aggregator"]["id"] == want_agg, pindoc.get("aggregator")
assert pindoc["snapshots"]["x86_64"]["snapshot"] == want_x86
assert pindoc["snapshots"]["aarch64"]["snapshot"] == want_arm
print(f"candidate manifest OK: tag={want_tag} sources={doc['source_count']} agg={want_agg[:12]}")
PY
  log "manifiesto y pin de candidato RC2 verificados en $out"
}

cmd_verify_bootstrap() {
  local arch="${1:?uso: verify-bootstrap ARCH CACHE_DIR}"
  local cache="${2:-${RUNNER_TEMP:-/tmp/opencode}/m21-proot/bootstrap-$arch}"
  local expected_sha expected_size
  case "$arch" in
    x86_64) expected_sha="$BOOT_X86_SHA"; expected_size="$BOOT_X86_SIZE" ;;
    aarch64) expected_sha="$BOOT_AARCH64_SHA"; expected_size="$BOOT_AARCH64_SIZE" ;;
    *) die "arquitectura no soportada: $arch" ;;
  esac
  mkdir -p "$cache"
  local base="https://github.com/Leonisaurov/termux-nix/releases/download/$RC2_TAG"
  local tar="$cache/bootstrap-$arch.tar.gz"
  local meta="$tar.json"
  if [ ! -s "$tar" ]; then
    log "descargando bootstrap $arch de $RC2_TAG"
    fetch "$base/bootstrap-$arch.tar.gz" "$tar"
  fi
  for suffix in "" ".json" ".json.sig" ".sha256"; do
    local name="bootstrap-$arch.tar.gz$suffix"
    [ -s "$cache/$name" ] || fetch "$base/$name" "$cache/$name"
  done
  [ "$(sha256_of "$tar")" = "$expected_sha" ] ||
    die "sha256 del bootstrap $arch no coincide con el pineado"
  [ "$(stat -c %s "$tar")" = "$expected_size" ] ||
    die "tamaño del bootstrap $arch no coincide con el pineado"
  local pub="$REPO_ROOT/keys/catalog-metadata.pub.pem"
  openssl pkeyutl -verify -pubin -inkey "$pub" -rawin \
    -in "$meta" -sigfile "$meta.sig" >/dev/null ||
    die "firma Ed25519 inválida del manifiesto bootstrap $arch"
  grep -q "$expected_sha" "$cache/bootstrap-$arch.tar.gz.sha256" ||
    die "asset .sha256 del bootstrap $arch no referencia el hash esperado"
  python3 - "$meta" "$tar" "$arch" "$expected_sha" "$expected_size" "$PUBLIC_KEY_NAME" <<'PY'
import json, os, sys
meta, tar, arch, want_sha, want_size, want_key = sys.argv[1:7]
doc = json.load(open(meta))
assert doc.get("arch") == arch, doc.get("arch")
assert doc.get("artifact") == f"bootstrap-{arch}.tar.gz", doc.get("artifact")
assert doc.get("sha256") == want_sha, doc.get("sha256")
assert str(doc.get("size")) == want_size, doc.get("size")
assert os.path.getsize(tar) == int(want_size)
assert doc.get("public_key") == want_key, doc.get("public_key")
want = {
    "nix": "2.36.0-3",
    "libblake3": "1.8.9-1",
    "termux-nix": "671.d1d9f824ea4c",
}
own = {p.get("name"): p.get("version") for p in doc.get("own_packages", [])}
assert own == want, own
print(f"bootstrap manifest OK: arch={arch} sha256={want_sha[:12]} own_packages={own}")
PY
  log "bootstrap RC2 $arch verificado en $cache"
}

cmd_verify_checkouts() {
  local proot="${1:?uso: verify-checkouts PROOT_DIR TERMUX_NIX_DIR}"
  local nix="${2:?uso: verify-checkouts PROOT_DIR TERMUX_NIX_DIR}"
  [ -d "$proot/.git" ] || die "checkout de proot-termux ausente: $proot"
  [ -d "$nix/.git" ] || die "checkout de termux-nix ausente: $nix"
  local got_proot got_nix
  got_proot="$(git -C "$proot" rev-parse HEAD)"
  got_nix="$(git -C "$nix" rev-parse HEAD)"
  [ "$got_proot" = "$PROOT_COMMIT" ] ||
    die "proot-termux HEAD=$got_proot != $PROOT_COMMIT"
  [ "$got_nix" = "$RC2_TAG_COMMIT" ] ||
    die "termux-nix RC2 HEAD=$got_nix != $RC2_TAG_COMMIT"
  log "checkouts pineados OK: proot-termux=$got_proot termux-nix=$got_nix"
}

cmd_assert_compat_log() {
  local file="${1:?uso: assert-compat-log LOG}"
  [ -s "$file" ] || die "log de compatibilidad ausente o vacío: $file"
  python3 - "$file" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
lines = text.splitlines()
bad = [ln for ln in lines if ln.startswith(("FAIL:", "SKIP:"))]
assert not bad, "hay FAIL/SKIP en la salida:\n" + "\n".join(bad[:20])
summary = None
for ln in lines:
    m = re.fullmatch(r"Android compatibility tests: (\d+) passed, (\d+) failed, (\d+) skipped", ln.strip())
    if m:
        summary = tuple(map(int, m.groups()))
assert summary is not None, "falta resumen Android compatibility tests"
passed, failed, skipped = summary
assert failed == 0 and skipped == 0, summary
assert passed >= 25, f"pocas pruebas PASS: {summary}"
required = [
    "PASS: policy packs validate (hashes + BPF headers + SELinux pack)",
    "PASS: seccomp policy packs reproducible from pinned sources",
    "PASS: termux policy validate",
    "PASS: SELinux evaluator denies link and labels decision simulated",
    "PASS: authentic AOSP 13 policy: targetSdk28 untrusted_app_27 executes app data, link denied",
    "PASS: authentic AOSP 13 policy: targetSdk30 untrusted_app_30 denies app-data execute (W^X)",
    "PASS: fast-backend SELinux enforcement plan derived from AOSP policy pack",
    "PASS: fast ns backend passed seccomp reference cases",
    "PASS: fast ns simulated-SELinux profile passed all reference cases",
    "PASS: fast profile kills openat2 with SIGSYS (rc=159)",
    "PASS: M11 unpatched probe dies by SIGSYS",
    "PASS: M11 patched portable fallback succeeds",
    "PASS: kernel419 profile emulates Linux 4.19 close_range ENOSYS",
    "PASS: kernel419 profile emulates Linux 4.19 pidfd_open ENOSYS",
    "PASS: standard seccomp profile does not fake SELinux (hardlink allowed)",
    "PASS: simulated SELinux profile returns EACCES on hardlink",
    "PASS: fast profile runs as app uid 10001 and exposes read-only getprop",
    "PASS: simulated libselinux shim: label APIs, TRDC allow/deny/unsupported matrix, invalid setfilecon and restore overlay",
    "PASS: hybrid PRoot android profile preserves bpf emulation (errno=38)",
    "PASS: --selinux real fails closed on fast backend",
    "PASS: --fidelity microvm fails closed when unavailable",
    "PASS: corpus classification: Nix eval JSON, termux-nix pkg cases, APT NOT_APPLICABLE and per-backend SELinux classes",
]
missing = [p for p in required if p not in text]
assert not missing, "faltan PASS requeridos:\n" + "\n".join(missing)
print(f"compat log OK: passed={passed} failed={failed} skipped={skipped}")
PY
  log "log de compatibilidad estricto OK (sin SKIP/FAIL)"
}

cmd_assert_differential() {
  local file="${1:?uso: assert-differential REPORT fast|sim}"
  local mode="${2:?uso: assert-differential REPORT fast|sim}"
  python3 - "$file" "$mode" <<'PY'
import json, sys
report = json.load(open(sys.argv[1]))
mode = sys.argv[2]
envs = {e["name"]: e for e in report.get("environments", [])}
def unsupported_cases(env):
    return {k for k, v in env.get("cases", {}).items()
            if v.get("classification") == "UNSUPPORTED"}
def check(name, min_pass, allowed_unsupported, allowed_limit=False):
    assert name in envs, f"entorno ausente: {name}; presentes={sorted(envs)}"
    env = envs[name]
    c = env["counts"]
    assert c.get("FAIL", 0) == 0, (name, c)
    assert c.get("PASS", 0) >= min_pass, (name, c)
    assert unsupported_cases(env) == set(allowed_unsupported), \
        (name, sorted(unsupported_cases(env)), allowed_unsupported)
    assert c.get("NOT_TESTED", 0) == 0, (name, c)
    if not allowed_limit:
        assert c.get("HOST_LIMITATION", 0) == 0, (name, c)
    return c
def case_class(env, case):
    return envs[env]["cases"][case]["classification"]
if mode == "fast":
    c_host = check("host-seccomp", 23, allowed_unsupported={"hardlink"})
    c_fast = check("ns-fast", 23, allowed_unsupported={"hardlink"})
    proot_env = envs.get("proot-android")
    assert proot_env is not None, f"entorno ausente: proot-android; presentes={sorted(envs)}"
    expected_unsupported = {
        k for k, v in proot_env["cases"].items()
        if v["reference_class"] in ("seccomp-lethal", "seccomp-graceful", "selinux")
    }
    for k, v in proot_env["cases"].items():
        want = "UNSUPPORTED" if k in expected_unsupported else "PASS"
        assert v["classification"] == want, ("proot-android", k, want, v)
    c_proot = check("proot-android",
                    len(proot_env["cases"]) - len(expected_unsupported),
                    allowed_unsupported=expected_unsupported)
    for env_name in ("host-seccomp", "ns-fast"):
        for case in ("openat2", "m11_rev1", "m11_rev2", "close_range", "symlink"):
            assert case_class(env_name, case) == "PASS", (env_name, case,
                envs[env_name]["cases"][case])
    print("differential fast OK:", {"host-seccomp": c_host, "ns-fast": c_fast, "proot-android": c_proot})
elif mode == "sim":
    c_fast = check("ns-fast", 23, allowed_unsupported={"hardlink"})
    c_sim = check("ns-fast-selinux-sim", 24, allowed_unsupported=set())
    assert case_class("ns-fast-selinux-sim", "hardlink") == "PASS", \
        envs["ns-fast-selinux-sim"]["cases"]["hardlink"]
    print("differential simulated SELinux OK:", {"ns-fast": c_fast, "ns-fast-selinux-sim": c_sim})
else:
    raise SystemExit(f"modo desconocido: {mode}")
PY
  log "differential ($mode) OK"
}

cmd_assert_corpus() {
  local file="${1:?uso: assert-corpus REPORT fast|microvm}"
  local mode="${2:?uso: assert-corpus REPORT fast|microvm}"
  python3 - "$file" "$mode" <<'PY'
import json, sys
report = json.load(open(sys.argv[1]))
mode = sys.argv[2]
assert report.get("failed") is False, report.get("failed")
envs = {e["name"]: e for e in report.get("environments", [])}
def case_class(env, case_id):
    return env["cases"][case_id]["classification"]
for e in report.get("environments", []):
    assert e["counts"].get("FAIL", 0) == 0, (e["name"], e["counts"])
for chk in report.get("policy_checks", []):
    assert chk["classification"] != "FAIL", chk
ids = {c["id"]: c for c in report.get("policy_checks", [])}
for need in ("AOSP file_contexts linker label",
             "AOSP seapp targetSdk28 domain",
             "AOSP app-data contextual override"):
    assert need in ids and ids[need]["classification"] == "VERIFIED_SIMULATION", (need, ids.get(need))
if mode == "fast":
    for name in ("ns-fast", "ns-fast-selinux-sim"):
        assert name in envs, f"entorno ausente: {name}; presentes={sorted(envs)}"
        assert envs[name]["counts"].get("PASS", 0) >= 10, (name, envs[name]["counts"])
        assert envs[name]["counts"].get("HOST_LIMITATION", 0) == 0, (name, envs[name]["counts"])
    assert case_class(envs["ns-fast-selinux-sim"], "hardlink_selinux") == "VERIFIED_SIMULATION", \
        envs["ns-fast-selinux-sim"]["cases"]["hardlink_selinux"]
    print("corpus fast/simulated OK:", {n: envs[n]["counts"] for n in ("ns-fast", "ns-fast-selinux-sim")})
elif mode == "microvm":
    assert "microvm" in envs, f"entorno microvm ausente; presentes={sorted(envs)}"
    mv = envs["microvm"]
    assert mv["counts"].get("FAIL", 0) == 0, mv["counts"]
    assert mv["counts"].get("VERIFIED_KERNEL", 0) >= 1, mv["counts"]
    assert case_class(mv, "hardlink_selinux") == "VERIFIED_KERNEL", mv["cases"]["hardlink_selinux"]
    for nid in ("nix_version", "nix_eval", "nix_manager_state", "nix_pkg_list"):
        assert case_class(mv, nid) == "PASS", (nid, mv["cases"][nid])
    print("corpus microVM/Nix OK:", mv["counts"])
else:
    raise SystemExit(f"modo desconocido: {mode}")
PY
  log "corpus ($mode) OK"
}

cmd_assert_microvm_exec() {
  local file="${1:?uso: assert-microvm-exec LOG}"
  [ -s "$file" ] || die "log de microVM exec ausente o vacío: $file"
  python3 - "$file" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
lines = text.splitlines()
bad = [ln for ln in lines if ln.startswith(("FAIL:", "SKIP:"))]
assert not bad, "hay FAIL/SKIP en test_microvm_exec:\n" + "\n".join(bad[:20])
m = None
for ln in lines:
    mm = re.fullmatch(r"microVM exec tests: (\d+) passed, (\d+) failed", ln.strip())
    if mm:
        m = tuple(map(int, mm.groups()))
assert m is not None, "falta resumen microVM exec tests"
passed, failed = m
assert failed == 0 and passed >= 20, m
required = [
    "PASS: command args/env/cwd/stdout/stderr/exit(7) propagate under enforcing=1 from boot",
    "PASS: provisioned Termux Bionic binary executes under untrusted_app_27",
    "PASS: real kernel SELinux denies hardlink in untrusted_app_27 (ln fails, file absent)",
    "PASS: per-file xattr labels effective: root dir unreadable, /dev/null+urandom usable, app context exact",
    "PASS: default profile traps lethal openat2 with SIGSYS in guest (signal 31, rc=159)",
    "PASS: allowlisted close_range reaches kernel (kernel 6.6 rc=0)",
    "PASS: kernel419 profile emulates Linux 4.19 gap (close_range ENOSYS)",
    "PASS: seccomp off leaves syscall unfiltered (openat2 reaches kernel)",
    "PASS: Termux Nix M11 regression: rev1 openat2 probe dies SIGSYS under app profile",
    "PASS: Termux Nix M11 regression: rev2 portable fallback succeeds under app profile",
    "PASS: microVM interactive PTY: tty/input/Ctrl+C SIGINT/terminal resize",
    "PASS: termux run --profile android --fidelity microvm runs a guest command",
]
missing = [p for p in required if p not in text]
assert not missing, "faltan PASS requeridos:\n" + "\n".join(missing)
print(f"microVM exec log OK: passed={passed} failed={failed}")
PY
  log "controles SELinux/seccomp del microVM OK"
}

cmd_assert_microvm_guest() {
  local log_file="${1:?uso: assert-microvm-guest LOG META}"
  local meta_file="${2:?uso: assert-microvm-guest LOG META}"
  [ -s "$log_file" ] || die "log del guest microVM ausente o vacío: $log_file"
  [ -s "$meta_file" ] || die "meta del microVM ausente o vacío: $meta_file"
  python3 - "$log_file" "$meta_file" <<'PY'
import json, re, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
meta = json.load(open(sys.argv[2]))
assert meta.get("ok") is True, meta.get("error") or meta
assert meta.get("mode") == "exec", meta.get("mode")
assert meta.get("selinux_enforcing_verified") is True, meta
assert meta.get("context_check_ok") is True and meta.get("enforce_check_ok") is True, meta
assert str(meta.get("enforce")) == "1", meta.get("enforce")
assert str(meta.get("enforce_boot")) == "1", meta.get("enforce_boot")
assert (meta.get("context") or "").startswith("u:r:untrusted_app_27:s0:"), meta.get("context")
lines = text.splitlines()
bad = [ln for ln in lines if ln.startswith("FAIL:")]
assert not bad, "FAIL en guest Nix microVM:\n" + "\n".join(bad[:20])
m = None
for ln in lines:
    mm = re.search(r"RESULTADO: PASS=(\d+) FAIL=(\d+)", ln)
    if mm:
        m = tuple(map(int, mm.groups()))
assert m is not None, "falta RESULTADO del guest Nix microVM"
passed, failed = m
assert failed == 0 and passed >= 10, m
required = [
    "PASS: new prefix bash runs",
    "PASS: Nix binary is the Termux port 2.36.0",
    "PASS: Nix build marker is termux-nix m13",
    "PASS: native termux-nix frontend exists",
    "PASS: pkg is the native termux-nix frontend",
    "PASS: bootstrap state manager is nix",
    "PASS: nix.conf enforces signed substitution",
    "PASS: nix.conf uses HTTPS substituters",
    "PASS: nix eval --json 1+1 -> 2",
    "PASS: nix build termux#hello reuses signed store path and executes",
    "PASS: pkg update (signed snapshot/catalog/flake)",
    "PASS: nix profile rollback restores hello in disposable profile",
]
missing = [p for p in required if p not in text]
assert not missing, "faltan PASS requeridos del guest Nix:\n" + "\n".join(missing)
print(f"guest Nix microVM OK: passed={passed} failed={failed} context={meta.get('context')}")
PY
  log "suite funcional Nix RC2 dentro del microVM aarch64 OK"
}

cmd_assert_nix_report() {
  local file="${1:?uso: assert-nix-report REPORT}"
  [ -s "$file" ] || die "informe funcional Nix ausente: $file"
  python3 - "$file" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
assert r.get("ok") is True, r
assert r.get("timed_out") is False, r
assert r.get("rc") == 0, r
assert r.get("failed") == 0, r
assert r.get("passed", 0) >= 10, r
print(f"nix functional report OK: backend={r.get('backend')} passed={r.get('passed')} failed={r.get('failed')} elapsed={r.get('elapsed_s')}s")
PY
  log "informe funcional Nix x86_64 OK"
}

cmd_usage() {
  cat <<'EOF'
Uso: ci/m21-proot-matrix.sh <comando> [args]
  verify-candidate [OUT_DIR]
  verify-bootstrap <x86_64|aarch64> [CACHE_DIR]
  verify-checkouts <PROOT_DIR> <TERMUX_NIX_DIR>
  assert-compat-log <LOG>
  assert-differential <REPORT.json> <fast|sim>
  assert-corpus <REPORT.json> <fast|microvm>
  assert-microvm-exec <LOG>
  assert-microvm-guest <LOG> <META.json>
  assert-nix-report <REPORT.json>
EOF
}

main() {
  local cmd="${1:-}"
  [ -n "$cmd" ] || { cmd_usage >&2; exit 2; }
  shift || true
  case "$cmd" in
    verify-candidate) cmd_verify_candidate "$@" ;;
    verify-bootstrap) cmd_verify_bootstrap "$@" ;;
    verify-checkouts) cmd_verify_checkouts "$@" ;;
    assert-compat-log) cmd_assert_compat_log "$@" ;;
    assert-differential) cmd_assert_differential "$@" ;;
    assert-corpus) cmd_assert_corpus "$@" ;;
    assert-microvm-exec) cmd_assert_microvm_exec "$@" ;;
    assert-microvm-guest) cmd_assert_microvm_guest "$@" ;;
    assert-nix-report) cmd_assert_nix_report "$@" ;;
    -h|--help|help) cmd_usage ;;
    *) cmd_usage >&2; exit 2 ;;
  esac
}

main "$@"
