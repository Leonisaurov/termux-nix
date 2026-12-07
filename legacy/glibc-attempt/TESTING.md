# Testing

## Automated smoke test

```sh
tests/smoke.sh --arch x86_64    # native backend (ns)
tests/smoke.sh --arch aarch64   # PRoot + QEMU on an x86_64 host
```

It runs `setup`, checks `nix --version`/eval/build/run, switches to `nix`,
checks `pkg install`, `pkg list`, the apt block, the apt escape hatch and
`pkg uninstall`, then switches back to `apt` and checks apt works again.

## Manual verification

```sh
./bin/termux-nix setup
./bin/termux-nix verify        # version, eval, build/run hello, flake metadata
```

## Results recorded

Host: x86_64 Linux (Arch), termux-runtime 0.1.0, Nix 2.36.0.

### x86_64 (ns backend, native)

- `setup` (official x86_64-linux Nix tarball): PASS
- `verify`: PASS (nix 2.36.0, eval, `nixpkgs#hello` build + run,
  flake metadata)
- `switch --to nix`: `pkg install ripgrep`, `pkg list`, `pkg search`,
  `pkg uninstall`, `apt update` blocked (rc=1), `termux-nix apt-get update`
  escape hatch: PASS
- `switch --to apt`: `apt-get update` and `pkg update` work through the
  shims: PASS
- interactive shell hook (`bash -ic 'nix --version'` with the Bionic
  preload set): PASS

### aarch64 (PRoot + QEMU on x86_64)

- `setup` (official aarch64-linux Nix tarball): PASS
- `verify`: PASS (nix 2.36.0, eval, `nixpkgs#hello` build + run,
  flake metadata)
- `switch --to nix`: `pkg install hello`, `pkg list`, running the installed
  `hello`, `apt update` blocked (rc=1): PASS
- `switch --to apt`: PASS

### Not covered

- Real Android/Termux device (no termux-runtime there): the guest files are
  plain POSIX sh and the runtime-specific shims are inert when not root, but
  this has not been executed on a phone yet.
- armv7/i686: no official Nix release tarball, apt-only.
