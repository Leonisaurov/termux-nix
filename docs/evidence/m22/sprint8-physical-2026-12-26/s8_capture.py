#!/usr/bin/env python3
import hashlib, json, os, subprocess, sys
from pathlib import Path

P = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
N = P / "nix"
STATE = N / "var/lib/termux-nix"
HOME = Path.home()

def sha(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(65536), b""):
                h.update(b)
        return h.hexdigest()
    except OSError:
        return None

def tree_hash(root):
    root = Path(root)
    if not root.exists():
        return None
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + (sha(p) or "").encode() + b"\n")
    return {"files": len(files), "sha256": h.hexdigest()}

profile = N / "var/nix/profiles/default"
fl = {}
try:
    pl = subprocess.check_output(
        [str(P / "bin/nix"), "profile", "list", "--profile", str(profile), "--json"],
        stderr=subprocess.DEVNULL, timeout=60)
    fl = json.loads(pl)
    fl = {"elements": len(fl.get("elements") or {}),
          "termux_nix": ((fl.get("elements") or {}).get("termux-nix") or {}).get("storePaths")}
except Exception as e:
    fl = {"error": str(e)}

state_files = {}
if STATE.is_dir():
    for p in sorted(STATE.iterdir()):
        if p.is_file():
            state_files[p.name] = {"size": p.stat().st_size, "sha256": sha(p)}
        elif p.is_dir():
            state_files[p.name] = {"dir": True, "tree": tree_hash(p)}

bin_files = {}
if (N / "bin").is_dir():
    for p in sorted((N / "bin").iterdir()):
        if p.is_file():
            bin_files[p.name] = sha(p)

protected = {}
for rel in ["bin/pkg", "etc/nix/nix.conf", "nix/etc/nix.conf",
            "etc/termux-tools/termux-properties", "etc/alternatives.tsv",
            "nix/etc/termux-flake/catalog.json", "nix/etc/termux-flake/flake.nix"]:
    protected[rel] = sha(P / rel)

flake_tree = tree_hash(N / "etc/termux-flake")

def path_state(path):
    if path.is_symlink():
        return {"symlink": os.readlink(path)}
    if path.is_file():
        return {"file": sha(path), "size": path.stat().st_size,
                "mode": oct(path.stat().st_mode & 0o777)}
    if path.exists():
        return {"other": True}
    return None

prefix_shims = {}
for name in ("py3compile", "py3compile.pre-termux-nix",
             "py3clean", "py3clean.pre-termux-nix",
             "dpkg", "dpkg.pre-termux-nix",
             "dpkg-query", "dpkg-query.pre-termux-nix",
             "update-alternatives", "update-alternatives.pre-termux-nix"):
    st = path_state(P / "bin" / name)
    if st is not None:
        prefix_shims[name] = st
py314 = P / "lib/python3.14"
py314_state = {"symlink": os.readlink(py314)} if py314.is_symlink() else (
    {"dir": True} if py314.is_dir() else None)
meta = {}
tp = P / "nix/store/lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c/nix-support/termux-meta"
if tp.is_file():
    for line in tp.read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            meta[k] = v

out = {
    "prefix": str(P),
    "profile_link": os.readlink(profile) if profile.is_symlink() else None,
    "profile_target": os.path.realpath(profile),
    "profile_json_sha256": sha(HOME / "m21-baseline-profile.json"),
    "profile": fl,
    "bin_sha256": bin_files,
    "flake_tree": flake_tree,
    "prefix_shims": prefix_shims,
    "lib_python3_14": py314_state,
    "state_files": state_files,
    "protected": protected,
    "termux_meta": meta,
    "termux_meta_sha256": sha(P / "nix/store/lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c/nix-support/termux-meta"),
    "store_has_payload_sha256": (P / "nix/store/lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c/nix-support/payload-sha256").exists(),
    "maintenance_migrated": (STATE / "maintenance.migrated").exists(),
    "usr_n_exists": (P.parent / "usr-n").is_dir(),
    "df": subprocess.check_output(["df", "-Pk", str(P)]).decode().splitlines()[-1],
}
print(json.dumps(out, sort_keys=True, indent=2))
