#!/usr/bin/env python3
import hashlib
import json
import os
import platform
import sys
from pathlib import Path

HOME = Path(os.environ["HOME"])
PREFIX = Path(os.environ["PREFIX"])


def hash_tree(root):
    out = {}
    if not root.exists() and not root.is_symlink():
        return {"__missing__": True}
    if root.is_symlink():
        return {"__symlink__": os.readlink(root)}
    if root.is_file():
        st = root.stat()
        return {
            "sha256": hashlib.sha256(root.read_bytes()).hexdigest(),
            "mode": oct(st.st_mode & 0o777),
            "ino": st.st_ino,
        }
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        st = p.lstat()
        mode = oct(st.st_mode & 0o777)
        if p.is_symlink():
            out[rel] = {"type": "link", "target": os.readlink(p), "mode": mode}
        elif p.is_dir():
            out[rel] = {"type": "dir", "mode": mode}
        elif p.is_file():
            out[rel] = {
                "type": "file",
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                "mode": mode,
                "ino": st.st_ino,
            }
        else:
            out[rel] = {"type": "other", "mode": mode}
    return out


def one(path):
    st = path.lstat() if path.exists() or path.is_symlink() else None
    if st is None:
        return {"exists": False}
    if path.is_symlink():
        return {
            "exists": True,
            "type": "link",
            "target": os.readlink(path),
            "resolved": os.path.realpath(path),
            "ino": st.st_ino,
            "mode": oct(st.st_mode & 0o777),
        }
    if path.is_file():
        return {
            "exists": True,
            "type": "file",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "ino": st.st_ino,
            "mode": oct(st.st_mode & 0o777),
        }
    return {"exists": True, "type": "other"}


nix_root = PREFIX / "nix"
profile = nix_root / "var/nix/profiles/default"
state = nix_root / "var/lib/termux-nix"
flake = nix_root / "etc/termux-flake"
snap = {
    "env": {
        "uname": list(os.uname()),
        "python": sys.version,
        "platform": platform.platform(),
        "HOME": str(HOME),
        "PREFIX": str(PREFIX),
    },
    "profile": one(profile),
    "nix_bin": hash_tree(nix_root / "bin"),
    "flake_dir": hash_tree(flake),
    "state_dir": hash_tree(state),
    "shims": {
        name: one(PREFIX / "bin" / name)
        for name in (
            "pkg", "py3compile", "py3compile.pre-termux-nix",
            "py3clean", "py3clean.pre-termux-nix",
            "dpkg", "dpkg.pre-termux-nix",
            "dpkg-query", "dpkg-query.pre-termux-nix",
            "update-alternatives", "update-alternatives.pre-termux-nix",
        )
    },
    "home_markers": {
        name: one(HOME / name)
        for name in (
            ".termux-nix-candidate-backup",
            ".termux-nix-candidate-store",
            "termux-nix-candidate-flake",
            ".termux-nix-candidate",
        )
    },
}
print(json.dumps(snap, sort_keys=True, indent=2))
