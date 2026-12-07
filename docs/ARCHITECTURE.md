# Architecture

## Pieces

| Piece | Where | Role |
| --- | --- | --- |
| `bin/termux-nix` | host | provisions the environment through `termux-runtime`, downloads/verifies the Nix tarball, runs the installer, deploys guest files, switches the manager |
| `guest/termux-nix` | `$PREFIX/bin` | Nix frontend and `pkg` backend inside the Termux userland |
| `guest/pkg` | `$PREFIX/bin` | `pkg` shim: dispatches to Nix or to the stock `pkg.apt` |
| `guest/apt-shim` | `$PREFIX/bin/apt`, `apt-get` | pass-through in apt state, refusal with hints in nix state |
| `guest/apt-env.sh` | `$PREFIX/etc/termux-nix` | restores Bionic/uid shims for APT when the guest runs as root |
| `guest/profile.d-termux-nix.sh` | `$PREFIX/etc/profile.d` | PATH, CA bundle, and `nix` wrappers that clear the Bionic preload |
| `guest/nix.conf` | `/etc/nix` or `~/.config/nix` | experimental features, sandbox off, no `nixbld` group |
| `lib/nix-release.sh` | repo | pinned Nix version, tarball URLs and sha256 |

## Environment model

Everything happens inside a named `termux-runtime` environment
(`termux-nix` by default), i.e. a full copy of the genuine Termux OCI rootfs:

- `--arch x86_64` on an x86_64 host: native execution through user/mount
  namespaces (`ns` backend).
- `--arch aarch64` on an x86_64 host: PRoot + `qemu-aarch64` (`proot` backend,
  selected automatically). Slower, but the same userland and the same files.

The Nix store lives at `/nix` inside that rootfs, owned by the guest user.

## Install flow

1. `termux-runtime setup --arch ARCH` (only if the rootfs is missing).
2. `termux-runtime env create termux-nix --arch ARCH` (only if missing).
3. The Nix release tarball is downloaded on the host, sha256-verified against
   `lib/nix-release.sh`, and streamed to the guest over stdin. No host path
   is exposed to the guest, so this works identically for `ns` and `proot`.
4. The upstream single-user installer runs inside the guest with
   `--no-daemon --yes --no-channel-add --no-modify-profile`.

Why the official installer instead of a hand-rolled copy: it copies the store
with the right permissions, loads the Nix database (`.reginfo`), creates the
default profile and installs the CA bundle path correctly.

## Pitfalls solved (and how)

### 1. Bionic compat preload breaks glibc binaries

`termux-runtime`'s `ns` backend preloads `libbionic-compat.so` for Termux
(Bionic) binaries. Nix binaries are glibc ELFs. The shim's `NEEDED libc.so`
is resolved by the glibc loader against the Nix glibc, whose `libc.so` is a
GNU ld *linker script* rather than an ELF object:

```
error while loading shared libraries: /nix/store/...-glibc-2.44-57/lib/libc.so: invalid ELF header
```

Fix: Nix-side processes run with `LD_PRELOAD` cleared (the host CLI wrapper,
the `pkg` shim, the guest frontend, and shell wrapper functions in
`profile.d`). Termux binaries in the same shell keep the preload.

### 2. `nixbld` group missing

The official 2.36 tarball defaults `build-users-group = nixbld`, which does
not exist on Termux:

```
error: the group 'nixbld' specified in 'build-users-group' does not exist
```

Fix: `NIX_CONFIG` clears it during installation, and `nix.conf` sets
`build-users-group =`.

### 3. APT refuses to run as root

In the `ns` backend the guest runs as (namespace) root; Termux's apt refuses
to run as root and needs the fake-uid shim:

```
Ability to run this command as root has been disabled permanently for safety purposes.
```

Fix: `apt-env.sh` re-adds `libbionic-compat.so` + `libuidshim.so` only when
`id -u` is 0, so a real non-root device is untouched.

### 4. tar ownership

Host archives carry the host uid; the namespace maps only root. Guest
extraction uses `tar --no-same-owner`.

### 5. QEMU cannot load the seccomp BPF filter

Cross-architecture runs (aarch64 under PRoot + QEMU) fail during `nix-env`:

```
error: unable to load seccomp BPF program: Invalid argument
```

Fix: `filter-syscalls = false` both in `NIX_CONFIG` at install time and in
`nix.conf`.

### 6. Read-only store cleanup under PRoot

After a failed install, `rm -rf /nix/store` fails: the store directories are
mode 0555, and PRoot's fake root does not provide `CAP_DAC_OVERRIDE`.
`termux-nix setup --reset` runs `chmod -R u+w /nix` before deleting.

### 7. `sandbox = false`

Unprivileged user namespaces for Nix build isolation are not guaranteed in
Termux or inside termux-runtime's backends, so `nix.conf` disables the
sandbox. Binary-cache substitution covers the normal install workflow.

## Switch semantics

State: `$PREFIX/etc/termux-nix/manager` = `apt` (default) or `nix`.

`switch --to nix`:
- backs up `pkg`, `apt`, `apt-get` as `*.apt` (once),
- installs the shims,
- writes `nix`.

`switch --to apt`:
- writes `apt` only. The shims stay installed and pass through to the real
  binaries (they re-add the root shims when needed). This keeps APT usable
  both in termux-runtime and on a device.

`restore`: moves `*.apt` back and removes the state file (uninstall path).

## aarch64

- Host x86_64: `termux-runtime` uses PRoot + QEMU; everything above applies
  unchanged, just slower. The Nix tarball is the official
  `aarch64-linux` release; substitutions come from `cache.nixos.org`'s
  `aarch64-linux` store.
- Real aarch64 Termux device: copy this repo, run the guest part directly
  (`guest/termux-nix`, shims, hook) as the Termux user; install Nix with the
  `aarch64-linux` tarball. No root is required and `apt-env.sh` stays inert.

## Runtime notes for termux-runtime

Two observations were reported upstream while developing this:

1. `ns` backend leaks host environment variables (`DBUS_SESSION_BUS_ADDRESS`,
   `GNOME_SETUP_DISPLAY`, `OLDPWD`, ...) into the guest.
2. The `ns` backend preloads `libbionic-compat.so` globally, which breaks
   glibc binaries unless they clear `LD_PRELOAD`.

Both are documented here; termux-nix works around them without patching the
runtime.
