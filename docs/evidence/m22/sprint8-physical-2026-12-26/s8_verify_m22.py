#!/usr/bin/env python3
import hashlib, json, os, subprocess, sys
from pathlib import Path

P = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
N = P / "nix"
STATE = N / "var/lib/termux-nix"
HOME = Path.home()
PROFILE = N / "var/nix/profiles/default"

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(65536), b""):
            h.update(b)
    return h.hexdigest()

def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except Exception as e:
        return {"error": str(e)}

cand = Path((HOME / ".termux-nix-candidate-store").read_text().strip())
backup = Path((HOME / ".termux-nix-candidate-backup").read_text().strip())
manifest = cand / "nix-support/payload-sha256"
problems = []
checked_payload = 0
checked_live = {}
for line in manifest.read_text().splitlines():
    if not line:
        continue
    digest, rel = line.split("  ", 1)
    src = cand / rel
    if not src.is_file():
        problems.append("missing payload file: " + rel)
        continue
    if sha(src) != digest:
        problems.append("payload hash mismatch: " + rel)
    checked_payload += 1
    if rel.startswith("nix/bin/"):
        live = N / "bin" / rel[len("nix/bin/"):]
    elif rel.startswith("nix/etc/"):
        live = N / "etc" / rel[len("nix/etc/"):]
    else:
        continue
    if not live.is_file():
        problems.append("missing live file: " + str(live))
    elif sha(live) != digest:
        problems.append("live hash mismatch: " + str(live))
    else:
        checked_live[str(live.relative_to(P))] = digest

try:
    prof_json = json.loads(subprocess.check_output(
        [str(P / "bin/nix"), "profile", "list", "--profile", str(PROFILE), "--json"],
        stderr=subprocess.DEVNULL, timeout=60))
except Exception as e:
    prof_json = {"error": str(e)}
    problems.append("profile list failed: " + str(e))

tn = ((prof_json.get("elements") or {}).get("termux-nix") or {})
tn_paths = tn.get("storePaths") or []
if tn_paths != [str(cand)]:
    problems.append("profile termux-nix != candidate")

meta = read_json(STATE / "activate-cache/meta.json")
cache = {k: meta.get(k) for k in
         ("version", "prefix", "store", "generation", "noop_safe", "count",
          "journal_sha256")}
if not cache.get("noop_safe"):
    problems.append("cache noop_safe is not true")
if cache.get("generation") != os.path.realpath(PROFILE):
    problems.append("cache generation does not match profile")

maintenance_log = (STATE / "maintenance.log.tsv").read_text().splitlines() if (STATE / "maintenance.log.tsv").is_file() else []
pending = (STATE / "maintenance-pending.tsv").read_text().splitlines() if (STATE / "maintenance-pending.tsv").is_file() else []
journal_lines = (STATE / "activation.tsv").read_text().splitlines() if (STATE / "activation.tsv").is_file() else []
kinds = {}
for line in journal_lines[1:]:
    if not line or line == "kind\tpath\tsource\tsha256\tbackup":
        continue
    k = line.split("\t", 1)[0]
    kinds[k] = kinds.get(k, 0) + 1
py314 = P / "lib/python3.14"
py314_state = {
    "is_symlink": py314.is_symlink(),
    "link_target": os.readlink(py314) if py314.is_symlink() else None,
    "is_dir": py314.is_dir(),
}
if not py314.is_symlink():
    problems.append("lib/python3.14 is not a symlink after activation")

live_bins = {}
for name in ("termux-nix", "termux-nix-activate", "termux-nix-maint-compat.py",
             "termux-nix-profile-hook", "termux-nix-closure.py",
             "termux-nix-env.py", "termux-nix-reconcile.py"):
    f = N / "bin" / name
    live_bins[name] = sha(f) if f.is_file() else None

out = {
    "prefix": str(P),
    "backup": str(backup),
    "candidate_store": str(cand),
    "candidate_meta": (cand / "nix-support/termux-meta").read_text().splitlines(),
    "payload_manifest_sha256": sha(manifest),
    "payload_entries": checked_payload,
    "checked_live": checked_live,
    "profile_link": os.readlink(PROFILE) if PROFILE.is_symlink() else None,
    "profile_target": os.path.realpath(PROFILE),
    "profile_elements": len(prof_json.get("elements") or {}),
    "profile_termux_nix": tn_paths,
    "activation_current": (STATE / "activation.current").read_text().strip() if (STATE / "activation.current").is_file() else None,
    "journal_lines": len(journal_lines),
    "journal_sha256": sha(STATE / "activation.tsv") if (STATE / "activation.tsv").is_file() else None,
    "journal_kinds": kinds,
    "journal_materialized": [l for l in journal_lines if l.startswith("materialized\t")],
    "journal_py314_tail": [l for l in journal_lines if "/lib/python3.14\t" in l][-5:],
    "py314": py314_state,
    "maintenance_migrated": (STATE / "maintenance.migrated").is_file(),
    "maintenance_pending_lines": len(pending),
    "maintenance_log": maintenance_log,
    "maintenance_log_all_ok": bool(maintenance_log[1:]) and all(
        l.split("\t")[1] == "ok" for l in maintenance_log[1:]),
    "cache": cache,
    "live_bins": live_bins,
    "pkg_sha256": sha(P / "bin/pkg"),
    "state_files": sorted(p.name for p in STATE.iterdir()),
    "protected": {
        rel: (sha(P / rel) if (P / rel).is_file() else None)
        for rel in ("bin/pkg", "etc/nix/nix.conf", "nix/etc/nix.conf",
                    "nix/etc/termux-flake/catalog.json",
                    "nix/etc/termux-flake/flake.nix")
    },
    "collision_count": kinds.get("collision", 0),
    "df": subprocess.check_output(["df", "-Pk", str(P)]).decode().splitlines()[-1],
    "problems": problems,
}
print(json.dumps(out, indent=2, sort_keys=True))
sys.exit(1 if problems else 0)
