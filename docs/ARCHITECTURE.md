# Architecture

## Pieces

| Piece | Where | Role |
| --- | --- | --- |
| `install.sh` | device (Termux) | installs Nix, deploys the guest files, switches the manager |
| `bin/termux-nix` | guest `$PREFIX/bin` | Nix frontend and `pkg` backend inside the Termux userland |
| `share/pkg` | guest `$PREFIX/bin` | `pkg` shim: dispatches to Nix or to the stock `pkg.apt` |
| `share/apt-shim` | guest `$PREFIX/bin/apt`, `apt-get` | pass-through in apt state, refusal with hints in nix state |
| `share/apt-env.sh` | guest `$PREFIX/etc/termux-nix` | restores Bionic/uid shims for APT when the guest runs as root (emulation only) |
| `share/profile.d-termux-nix.sh` | guest `$PREFIX/etc/profile.d` | PATH, CA bundle, and `nix` wrappers that clear the Bionic preload |
| `share/nix.conf` | `/etc/nix` or `~/.config/nix` | experimental features, sandbox off, no `nixbld` group |
| `lib/nix-release.sh` | repo | pinned Nix version, tarball URLs and sha256 |
| `dev/termux-runtime-harness` | host | **development only**: emulates a Termux userland with termux-runtime |
| `dev/smoke.sh` | host | **development only**: automated flow against the emulated Termux |

`termux-runtime` is only a test bed. Nothing in `install.sh`, `bin/` or
`share/` depends on it; the device path never touches it.

## Where `/nix` lives

Official Nix binaries are hardcoded to `/nix/store`. Therefore:

- **Real device with root** (`su`, Magisk): `/nix` is created once (owned by
  the Termux uid) and Nix runs natively as the Termux user.
- **Real device without root**: `/` is read-only for apps and `/nix` cannot
  be created. The only alternatives are proot-based environments
  (nix-on-droid) or a custom-prefixed Nix build (not supported by upstream).
  `install.sh` explains this and stops.
- **Development (termux-runtime)**: the emulated Termux is a chroot-like
  rootfs where `/` is writable, so the installer takes the native path - the
  same code that runs on a rooted phone.

## Install flow (device)

1. `install.sh` verifies Termux (`PREFIX`), architecture (`aarch64`/`x86_64`),
   required tools (`curl`, `tar`, `xz`, `sha256sum`) and `/nix` writability.
2. The Nix release tarball is downloaded and sha256-verified against
   `lib/nix-release.sh`.
3. The upstream single-user installer runs with
   `--no-daemon --yes --no-channel-add --no-modify-profile`.
4. Guest files are installed in `$PREFIX`; `nix.conf` goes to `/etc/nix`
   when writable (dev/root), otherwise `~/.config/nix` (real device, where
   `/etc` is `/system/etc`).
5. `--switch` backs up `pkg`/`apt`/`apt-get` as `*.apt`, installs the shims
   and writes `$PREFIX/etc/termux-nix/manager`.

## Bionic vs glibc

Nix never runs "on Bionic". Its binaries are glibc ELFs with
`PT_INTERP=/nix/store/.../ld-linux-*.so.2`, and the kernel loads that glibc
loader directly - on Android exactly as on any Linux.

What does interact with Bionic is the `LD_PRELOAD` Termux sets for every
process (`libtermux-exec.so` on a device, `libbionic-compat.so` in
termux-runtime). glibc cannot load a Bionic preload: the Bionic library
`NEEDED`s `libc.so`, which glibc resolves to its own `libc.so` linker script
and rejects with `invalid ELF header`. Fix: clear `LD_PRELOAD` only for Nix
processes (`profile.d` wrappers, the `pkg` shim, the frontend). Termux
binaries keep it. This is what `nix-in-termux` and nix-on-droid do too.

Everything else that smells like emulation is confined to
`share/apt-env.sh`, which re-adds the Bionic/uid shims for APT **only when
`id -u` is 0** - i.e. never on a normal phone.

## Pitfalls solved

### 1. Bionic preload breaks glibc binaries

See above. Symptom: `libc.so: invalid ELF header`.

### 2. `nixbld` group missing

The official 2.36 tarball defaults `build-users-group = nixbld`:

```
error: the group 'nixbld' specified in 'build-users-group' does not exist
```

Fix: `NIX_CONFIG` clears it during installation, and `nix.conf` sets
`build-users-group =`.

### 3. APT refuses to run as root

Only relevant when the guest is root (termux-runtime `ns` backend). `apt`
says `Ability to run this command as root has been disabled`; `apt-env.sh`
preloads `libbionic-compat.so` + `libuidshim.so` in that case only.

### 4. tar ownership

Host archives carry the host uid; extraction uses `tar --no-same-owner`
(dev harness).

### 5. QEMU cannot load the seccomp BPF filter

Cross-architecture runs (aarch64 under PRoot + QEMU):

```
error: unable to load seccomp BPF program: Invalid argument
```

Fix: `filter-syscalls = false` in `NIX_CONFIG` and `nix.conf`.

### 6. Read-only store cleanup under PRoot

`rm -rf /nix/store` fails after a failed install: store dirs are 0555 and
PRoot's fake root has no `CAP_DAC_OVERRIDE`. `install.sh --reset` runs
`chmod -R u+w` before deleting.

### 7. `sandbox = false`

Nix's build sandbox needs unprivileged user namespaces, which Android does
not provide; binary-cache substitution covers the normal workflow.

## Switch semantics

State file: `$PREFIX/etc/termux-nix/manager` = `apt` (default) or `nix`.

- `install.sh --switch`: backup once (`*.apt`), install shims, state `nix`.
- `install.sh --apt`: state `apt`; shims stay and pass through.
- `install.sh --restore`: put the stock binaries back and remove the state.

## aarch64

- Real aarch64 phone: `install.sh` picks the official `aarch64-linux`
  tarball; same flow.
- Development on an x86_64 host: termux-runtime uses PRoot + QEMU; slower,
  same userland and files.

## Runtime notes for termux-runtime

Two observations from developing this (not patched, worked around):

1. The `ns` backend leaks host environment variables into the guest.
2. The `ns` backend preloads `libbionic-compat.so` globally, which breaks
   glibc binaries unless they clear `LD_PRELOAD`.
