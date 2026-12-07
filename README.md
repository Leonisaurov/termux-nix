# termux-nix

Nix as the package manager for Termux.

It installs the official Nix release inside Termux and switches the package
manager between the stock `apt`/`pkg` and `nix`, so `pkg install`, `pkg list`,
`pkg search` and `pkg upgrade` keep working while Nix manages the userland.
Inspired by [termux-pacman](https://github.com/termux-pacman/pacman-for-termux).

The repo is standalone: `install.sh` + `bin/` + `share/` + `lib/` are all you
need on a device. `dev/` contains an optional harness that emulates a Termux
environment on a Linux host (via `termux-runtime`) for development and tests;
it is not used by the device installer.

## Reality check: where can Nix live?

Official Nix binaries are hardcoded to the store at `/nix/store`. On a stock
Android phone `/` is read-only for apps, so `/nix` can only be created:

- **with root** (`su`, Magisk, ...): create `/nix` once, then everything runs
  natively as the Termux user;
- **inside proot/chroot**: what [nix-on-droid](https://github.com/nix-community/nix-on-droid)
  does (no root, but Nix runs under proot).

`./install.sh --check` tells you exactly which case your device is in. If
`/nix` is missing and there is no `su`, the installer explains it and stops.

## Install on a real device (Termux)

```sh
pkg install git
git clone https://github.com/Leonisaurov/termux-nix
cd termux-nix

./install.sh --check     # diagnose: arch, /nix, su, existing nix
./install.sh             # install Nix + the termux-nix shims
./install.sh --switch    # make pkg drive Nix (apt stays as escape hatch)
```

On a rooted device where `/nix` does not exist yet:

```sh
./install.sh --su        # asks before running su; creates /nix owned by you
./install.sh --switch
```

Then restart Termux (or `source ~/.bashrc`) and:

```sh
nix --version
pkg install ripgrep
```

### Switching back

```sh
./install.sh --apt       # pkg/apt return to the stock manager (shims pass through)
./install.sh --restore   # remove the shims entirely
./install.sh --reset     # delete the Nix installation (store + profile)
```

## pkg compatibility

With the manager set to `nix`:

| `pkg` command | Nix backend |
| --- | --- |
| `pkg install X` | `nix profile add nixpkgs#X` |
| `pkg uninstall X` | `nix profile remove X` |
| `pkg list-installed` | `nix profile list` |
| `pkg search Q` | `nix search nixpkgs Q` |
| `pkg upgrade` | `nix profile upgrade --all` |
| `pkg update` | no-op (the flake registry resolves nixpkgs) |
| `pkg files/depends` | not supported (prints the Nix equivalent) |

`apt`/`apt-get` are shims: they refuse in `nix` state with a hint, and pass
through in `apt` state. Escape hatch: `termux-nix apt-get update`.

The guest frontend also works directly:

```sh
termux-nix install git     # nix profile add nixpkgs#git
termux-nix list
termux-nix search ripgrep
termux-nix manager nix     # flip the state without the installer
termux-nix doctor
```

## aarch64

`install.sh` detects the machine (`aarch64` or `x86_64`) and uses the matching
official Nix tarball. On an ARMv7/i686 device there is no official tarball and
the installer says so (apt remains the manager).

## Bionic vs glibc: what is real and what is emulation

Nix never runs "on Bionic": its binaries are glibc ELFs and the Android kernel
loads their glibc loader from `/nix/store/.../ld-linux-*.so.2`, exactly as on
any Linux. Two things follow:

- Termux sets `LD_PRELOAD=libtermux-exec.so` (a Bionic shim). glibc cannot
  load a Bionic library, so **nix commands must run with `LD_PRELOAD`
  cleared** - on a real phone too. `profile.d-termux-nix.sh` installs shell
  wrappers that do exactly that for `nix`, `nix-env`, `nix-store`, ...
  Termux binaries in the same shell keep the preload.
- Builds run with `sandbox = false`, because Android has no unprivileged user
  namespaces for Nix's build sandbox; binary-cache substitution covers the
  normal workflow.

The `uid`/Bionic shims that `apt` needs only exist for the emulation case
(guest running as root) and are inert on a phone: `share/apt-env.sh` does
nothing unless `id -u` is 0.

## Development on Linux (termux-runtime)

`dev/termux-runtime-harness` provisions a genuine Termux userland on this
host through `termux-runtime` (native `ns` backend on x86_64, PRoot + QEMU
for aarch64), pushes this repo into it and runs commands - so `install.sh`
runs unmodified against an emulated Termux:

```sh
dev/termux-runtime-harness setup --arch x86_64
dev/termux-runtime-harness push
dev/termux-runtime-harness run -- bash ~/termux-nix/install.sh --switch
dev/termux-runtime-harness shell

dev/smoke.sh --arch x86_64      # full automated flow
dev/smoke.sh --arch aarch64     # same flow under PRoot + QEMU
```

In that emulation `/` is a writable rootfs and the guest is root, so the
installer takes the "native" path; on a phone the same code hits the real
`/nix` permission check instead. See `docs/TESTING.md` for recorded results.

## How it works

1. `install.sh` verifies Termux, architecture, tools and `/nix` writability.
2. It downloads the official Nix release tarball (sha256-pinned in
   `lib/nix-release.sh`) and runs the upstream single-user installer with
   Termux-appropriate settings (no daemon, no `nixbld`, no sandbox).
3. Guest files are installed in `$PREFIX`: `termux-nix`, the `pkg`/`apt`
   shims, a `profile.d` hook and `nix.conf` (`/etc/nix` when writable, else
   `~/.config/nix`).
4. `--switch` backs up `pkg`/`apt`/`apt-get` as `*.apt`, installs the shims
   and writes `$PREFIX/etc/termux-nix/manager`.

See `docs/ARCHITECTURE.md` for the design and the pitfalls solved.

## License

GPL-3.0-or-later. Nix itself is LGPL-2.1 and is downloaded from
releases.nixos.org, verified by sha256.
