# termux-nix

Nix as the package manager for the Termux userland, developed and tested
inside [termux-runtime](https://github.com/Leonisaurov/proot-termux) (the
Termux compatibility layer for Linux), and deployable to a real Termux
installation.

It provisions a Termux environment through `termux-runtime`, installs the
official Nix release inside it, and can switch the package manager of that
environment between the stock `apt`/`pkg` and `nix`, in the spirit of
[termux-pacman](https://github.com/termux-pacman/pacman-for-termux).

```
termux-nix setup                  # create env, install Nix 2.36.0, deploy shims
termux-nix switch --to nix        # pkg now drives Nix; apt is disabled
termux-nix run -- pkg install git # nix profile install nixpkgs#git
termux-nix verify                # version, eval, build, run and flakes checks
termux-nix switch --to apt       # back to stock apt (shims stay transparent)
```

## Why

Termux ships apt/dpkg. Nix brings reproducibility, atomic upgrades and
rollbacks, per-user profiles without root, and `nixpkgs`'s package set. This
project installs Nix natively (no proot container for Nix itself), then makes
the familiar Termux commands (`pkg install`, `pkg list`, `pkg search`,
`pkg upgrade`) speak Nix so the switch is invisible to muscle memory.

## Quick start

Requirements: `termux-runtime` in `PATH`, plus its own host requirements
(user namespaces for native execution, `qemu-user` for aarch64 on x86_64).

```sh
git clone https://github.com/Leonisaurov/termux-nix
cd termux-nix

./bin/termux-nix doctor           # host + guest capabilities
./bin/termux-nix setup           # x86_64 by default (host arch)
./bin/termux-nix verify
./bin/termux-nix switch --to nix
```

Then:

```sh
./bin/termux-nix shell
# inside the Termux environment:
pkg install ripgrep
rg --version
nix run nixpkgs#hello
```

### aarch64

The same flow works for the 64-bit ARM Termux userland; on an x86_64 host
termux-runtime selects its PRoot + QEMU backend:

```sh
./bin/termux-nix --arch aarch64 setup
./bin/termux-nix --arch aarch64 verify
./bin/termux-nix --arch aarch64 switch --to nix
```

On a real aarch64 Termux device (non-root), the same guest files apply
directly; see `docs/ARCHITECTURE.md` for the differences.

## Commands

| Command | Meaning |
| --- | --- |
| `doctor` | host backend report + guest state |
| `setup` | provision rootfs/env, download and install Nix, deploy guest files |
| `switch --to nix\|apt` | flip the package manager state |
| `status` | current manager, Nix version |
| `run [--] cmd...` | run a command in the environment |
| `shell` | interactive shell |
| `verify` | end-to-end checks (PASS/FAIL) |
| `restore` | put the stock Termux package tools back |
| `env ...` | passthrough to `termux-runtime env` |

Common options: `--arch x86_64|aarch64|armv7|i686`, `--env NAME`,
`--backend auto|ns|proot`. Environment: `TERMUX_RUNTIME` (launcher path),
`TERMUX_RUNTIME_STORE` (runtime store), `TERMUX_NIX_ENV` (default env name).

### Guest-side (`termux-nix` inside the environment)

`termux-nix install`, `remove`, `list`, `search`, `info`, `upgrade`,
`manager [nix|apt]`, `doctor`, `apt`/`apt-get` (escape hatch to the real APT),
`pkg` (the `pkg` shim backend).

### pkg compatibility

With the manager set to `nix`:

| `pkg` command | Nix backend |
| --- | --- |
| `pkg install X` | `nix profile install nixpkgs#X` |
| `pkg uninstall X` | `nix profile remove X` |
| `pkg list-installed` | `nix profile list` |
| `pkg search Q` | `nix search nixpkgs Q` |
| `pkg upgrade` | `nix profile upgrade --all` |
| `pkg update` | no-op (flake registry resolves nixpkgs) |
| `pkg files/depends` | not supported (see the hint it prints) |

`apt` and `apt-get` are shims: in `nix` state they refuse with a hint; in
`apt` state they pass through to the real binaries.

## How it works

1. `termux-runtime` provisions a genuine Termux OCI rootfs (Bionic userland).
2. `termux-nix setup` creates a named environment (`termux-nix`) and streams
   the official Nix release tarball into it (sha256-pinned), running the
   upstream single-user installer with Termux-appropriate settings.
3. Guest files (`termux-nix`, `pkg`/`apt`/`apt-get` shims, `profile.d` hook)
   are deployed into `$PREFIX`.
4. `switch --to nix` backs up the stock tools as `*.apt`, installs the shims
   and writes `$PREFIX/etc/termux-nix/manager`.

Details, including the two Bionic/glibc pitfalls solved, are in
`docs/ARCHITECTURE.md`.

## Tested matrix

| Target | Backend | Result |
| --- | --- | --- |
| x86_64 | ns (native) | setup, verify, switch, pkg install/search/list/uninstall, apt block/escape, switch back |
| aarch64 | PRoot + QEMU | setup, verify, switch, pkg install/list, apt block, switch back |

`docs/TESTING.md` records the exact commands and outputs.

## Limitations

- Nix builds run with the sandbox disabled (`sandbox = false`): unprivileged
  user namespaces for build isolation are not guaranteed inside
  Termux/termux-runtime backends. Substitution from the binary cache covers
  the normal workflow.
- `pkg files` and `pkg depends` have no Nix equivalent yet.
- The shims live in `$PREFIX/bin` and can be overwritten by a Termux package
  upgrade; re-run `termux-nix switch --to nix` afterwards.
- The Nix release tarballs are x86_64/aarch64 only; armv7/i686 remain apt-only.

## License

GPL-3.0-or-later. Nix itself is LGPL-2.1; the Nix release tarball is
downloaded from releases.nixos.org and verified by sha256.
