#!/usr/bin/env bash
# install.sh - install Nix and the termux-nix package-manager shims in Termux.
#
# Run this INSIDE Termux (a real device, or a Termux environment emulated by
# termux-runtime for development).
#
# Usage:
#   ./install.sh                 install Nix and the guest files (manager stays apt)
#   ./install.sh --check         diagnose this device/environment and exit
#   ./install.sh --switch        install, then switch the package manager to nix
#   ./install.sh --apt           switch the package manager back to apt
#   ./install.sh --restore       restore the stock Termux package tools
#   ./install.sh --reset         delete the Nix installation before installing
#   ./install.sh --su            allow using su to create /nix if missing
#
# Why /nix: official Nix binaries are hardcoded to the store /nix/store. On a
# stock Android phone / is read-only for apps, so /nix can only be created by
# root (su / Magisk) - or by running Nix inside proot/chroot (what
# nix-on-droid does). This installer explains that precisely when it applies.
#
# Environment: NIX_INSTALL_DIR (default /nix), TERMUX_NIX_NO_PROMPT=1.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=/dev/null
. "$HERE/lib/nix-release.sh"

NIX_DIR="${NIX_INSTALL_DIR:-/nix}"
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/termux-nix"
PREFIX="${PREFIX:-}"
STATE_DIR=""
SWITCH=0
APT=0
RESTORE=0
RESET=0
CHECK=0
ALLOW_SU=0

say() { printf '%s\n' "$*"; }
ok()  { printf '  ok  %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
bad() { printf 'termux-nix: %s\n' "$*" >&2; }
die() { bad "$*"; exit 1; }

usage() { sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'; }

# --- termux detection -------------------------------------------------------

require_termux() {
  case "$PREFIX" in
    *com.termux*|*com.termux.*) ;;
    *) die "this installer must run inside Termux (PREFIX is '$PREFIX'); from a Linux host use dev/termux-runtime-harness" ;;
  esac
  [ -d "$PREFIX" ] || die "PREFIX '$PREFIX' does not exist"
  STATE_DIR="$PREFIX/etc/termux-nix"
}

# --- architecture -----------------------------------------------------------

detect_arch() {
  case "$(uname -m)" in
    aarch64|arm64) ARCH=aarch64 ;;
    x86_64|amd64)  ARCH=x86_64 ;;
    armv7l|armv8l|arm|i686|i386)
      die "no official Nix release tarball for $(uname -m); Nix here supports aarch64 and x86_64 (ARMv7/i686 stay apt-only)" ;;
    *) die "unsupported architecture: $(uname -m)" ;;
  esac
}

tarball_url() {
  case "$ARCH" in
    x86_64) printf '%s\n' "$TERMUX_NIX_TARBALL_URL_X86_64" ;;
    aarch64) printf '%s\n' "$TERMUX_NIX_TARBALL_URL_AARCH64" ;;
  esac
}

tarball_sha() {
  case "$ARCH" in
    x86_64) printf '%s\n' "$TERMUX_NIX_TARBALL_SHA256_X86_64" ;;
    aarch64) printf '%s\n' "$TERMUX_NIX_TARBALL_SHA256_AARCH64" ;;
  esac
}

# --- capabilities -----------------------------------------------------------

nix_dir_writable() { [ -d "$NIX_DIR" ] && [ -w "$NIX_DIR" ]; }

can_mkdir_nix() { mkdir -p "$NIX_DIR" 2>/dev/null; }

nix_bin() {
  for b in "$HOME/.nix-profile/bin/nix" "$NIX_DIR/var/nix/profiles/default/bin/nix"; do
    [ -x "$b" ] && { printf '%s\n' "$b"; return 0; }
  done
  return 1
}

describe() {
  say "termux-nix device check"
  say "  prefix        $PREFIX"
  say "  arch          $(uname -m)${ARCH:+ -> $ARCH}"
  say "  uid           $(id -u) ($(id -un 2>/dev/null || echo ?))"
  say "  nix dir       $NIX_DIR $(nix_dir_writable && echo '(writable)' || echo '(missing or not writable)')"
  if command -v su >/dev/null 2>&1; then
    say "  su            available ($(command -v su))"
  else
    say "  su            not available"
  fi
  if b=$(nix_bin); then say "  nix           $b"; else say "  nix           not installed"; fi
  if [ -n "$STATE_DIR" ] && [ -f "$STATE_DIR/manager" ]; then
    say "  manager       $(cat "$STATE_DIR/manager")"
  fi
  if command -v getprop >/dev/null 2>&1; then
    say "  android       API $(getprop ro.build.version.sdk 2>/dev/null || echo ?) ($(getprop ro.product.cpu.abi 2>/dev/null || echo ?))"
  fi
}

# --- /nix provisioning ------------------------------------------------------

ensure_nix_dir() {
  nix_dir_writable && { ok "$NIX_DIR is writable"; return 0; }
  if can_mkdir_nix && [ -w "$NIX_DIR" ]; then
    ok "created $NIX_DIR"
    return 0
  fi
  if [ "$(id -u)" = 0 ]; then
    die "root cannot create $NIX_DIR: mount / read-write first (mount -o remount,rw /) or use a Magisk overlay"
  fi
  if command -v su >/dev/null 2>&1; then
    local answer="n"
    if [ "$ALLOW_SU" = 1 ]; then
      answer="y"
    elif [ "${TERMUX_NIX_NO_PROMPT:-0}" != 1 ] && [ -t 0 ]; then
      printf 'Nix needs %s, and Android keeps / read-only for apps.\nCreate it with su (root)? [y/N] ' "$NIX_DIR" >&2
      read -r answer || answer="n"
    fi
    case "$answer" in
      y|Y|yes|YES)
        say "creating $NIX_DIR with su"
        su -c "mkdir -p '$NIX_DIR' && chown $(id -u):$(id -g) '$NIX_DIR'" \
          || die "su could not create $NIX_DIR (SELinux may also block writes there)"
        nix_dir_writable || die "$NIX_DIR was created but is not writable by $(id -un); check ownership/SELinux"
        ok "created $NIX_DIR via su"
        return 0
        ;;
    esac
  fi
  cat >&2 <<EOF
termux-nix: cannot create $NIX_DIR.

Official Nix binaries require the store at $NIX_DIR/store, and Android
mounts / read-only for apps. Without root there is no way to create it
from Termux:

  - rooted device: rerun with --su (or: su -c "mkdir -p $NIX_DIR && chown $(id -u):$(id -g) $NIX_DIR")
  - no root: use a proot-based environment such as nix-on-droid
  - this check just passed if you are inside a chroot-like environment
    (termux-runtime), where / is writable

EOF
  exit 1
}

# --- nix installation -------------------------------------------------------

fetch_tarball() {
  local url sha file
  url=$(tarball_url)
  sha=$(tarball_sha)
  for tool in curl tar xz sha256sum; do
    command -v "$tool" >/dev/null 2>&1 || die "missing '$tool'; install it with: pkg install curl tar xz-utils coreutils"
  done
  mkdir -p "$CACHE_DIR"
  file="$CACHE_DIR/nix-$TERMUX_NIX_NIX_VERSION-$ARCH-linux.tar.xz"
  if [ -f "$file" ] && printf '%s  %s\n' "$sha" "$file" | sha256sum -c - >/dev/null 2>&1; then
    printf '%s\n' "$file"
    return 0
  fi
  say "downloading $url"
  curl -fL --retry 3 -o "$file.part" "$url" >&2 || die "download failed"
  printf '%s  %s\n' "$sha" "$file.part" | sha256sum -c - >&2 || { rm -f "$file.part"; die "sha256 mismatch for $url"; }
  mv "$file.part" "$file"
  printf '%s\n' "$file"
}

installed_nix() { nix_bin >/dev/null 2>&1; }

install_nix() {
  if installed_nix; then
    ok "Nix already installed ($(nix_bin))"
    return 0
  fi
  local tb
  tb=$(fetch_tarball)
  say "unpacking Nix $TERMUX_NIX_NIX_VERSION"
  local src="$CACHE_DIR/src"
  rm -rf "$src"; mkdir -p "$src"
  tar -xJ -f "$tb" -C "$src"
  local d
  d=$(ls -d "$src"/nix-*-linux | head -n 1)
  [ -d "$d" ] || die "unexpected tarball layout"
  # Nix binaries are glibc ELFs; Termux preloads a Bionic shim
  # (libtermux-exec.so) that glibc cannot load - clear it for the installer.
  (
    cd "$d"
    unset LD_PRELOAD LD_LIBRARY_PATH
    export USER="${USER:-$(id -un 2>/dev/null || echo termux)}"
    # build-users-group: Termux has no nixbld group.
    # sandbox/filter-syscalls: no user namespaces / seccomp BPF under Android.
    export NIX_CONFIG="build-users-group =
sandbox = false
filter-syscalls = false"
    [ -n "${NIX_SSL_CERT_FILE:-}" ] || [ ! -f "$PREFIX/etc/tls/cert.pem" ] || export NIX_SSL_CERT_FILE="$PREFIX/etc/tls/cert.pem"
    NIX_BECOME=true ./install --no-daemon --yes --no-channel-add --no-modify-profile
  ) || die "Nix installer failed (retry with: ./install.sh --reset)"
  installed_nix || die "Nix installer finished but nix is not found; check $HOME/.nix-profile"
  ok "Nix $TERMUX_NIX_NIX_VERSION installed"
}

# --- guest files ------------------------------------------------------------

deploy_guest_files() {
  say "deploying termux-nix files into $PREFIX"
  install -m 755 "$HERE/bin/termux-nix" "$PREFIX/bin/termux-nix"
  mkdir -p "$STATE_DIR" "$PREFIX/etc/profile.d"
  install -m 644 "$HERE/share/apt-env.sh" "$STATE_DIR/apt-env.sh"
  install -m 644 "$HERE/share/profile.d-termux-nix.sh" "$PREFIX/etc/profile.d/termux-nix.sh"
  [ -f "$STATE_DIR/manager" ] || printf 'apt\n' > "$STATE_DIR/manager"

  # nix.conf: /etc is read-only on a real device, so the per-user config is
  # the reliable location; use /etc/nix only when it is writable.
  if mkdir -p /etc/nix 2>/dev/null && [ -w /etc/nix ]; then
    install -m 644 "$HERE/share/nix.conf" /etc/nix/nix.conf
    ok "nix.conf -> /etc/nix/nix.conf"
  else
    mkdir -p "$HOME/.config/nix"
    install -m 644 "$HERE/share/nix.conf" "$HOME/.config/nix/nix.conf"
    ok "nix.conf -> $HOME/.config/nix/nix.conf"
  fi

  # Login shells read etc/profile (which sources profile.d); interactive
  # shells only read ~/.bashrc.
  touch "$HOME/.bashrc"
  if ! grep -q "termux-nix/profile hook" "$HOME/.bashrc"; then
    {
      printf '\n# termux-nix/profile hook\n'
      printf '[ -f "$PREFIX/etc/profile.d/termux-nix.sh" ] && . "$PREFIX/etc/profile.d/termux-nix.sh"\n'
    } >> "$HOME/.bashrc"
  fi
  ok "guest files deployed"
}

# --- manager switch ---------------------------------------------------------

switch_to_nix() {
  nix_bin >/dev/null 2>&1 || die "Nix is not installed yet"
  local c
  for c in pkg apt apt-get; do
    [ -e "$PREFIX/bin/$c.apt" ] || cp -p "$PREFIX/bin/$c" "$PREFIX/bin/$c.apt"
  done
  install -m 755 "$HERE/share/pkg" "$PREFIX/bin/pkg"
  install -m 755 "$HERE/share/apt-shim" "$PREFIX/bin/apt"
  install -m 755 "$HERE/share/apt-shim" "$PREFIX/bin/apt-get"
  printf 'nix\n' > "$STATE_DIR/manager"
  ok "package manager switched to nix (pkg drives Nix; apt is disabled)"
}

switch_to_apt() {
  printf 'apt\n' > "$STATE_DIR/manager"
  ok "package manager switched back to apt (shims stay installed and pass through)"
}

restore_stock() {
  local c
  for c in pkg apt apt-get; do
    if [ -e "$PREFIX/bin/$c.apt" ]; then mv -f "$PREFIX/bin/$c.apt" "$PREFIX/bin/$c"; fi
  done
  rm -f "$STATE_DIR/manager"
  ok "stock Termux package tools restored"
}

# --- main -------------------------------------------------------------------

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1; shift ;;
    --switch) SWITCH=1; shift ;;
    --apt) APT=1; shift ;;
    --restore) RESTORE=1; shift ;;
    --reset) RESET=1; shift ;;
    --su) ALLOW_SU=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

require_termux
detect_arch

if [ "$CHECK" = 1 ]; then
  describe
  exit 0
fi

if [ "$RESTORE" = 1 ]; then
  restore_stock
  exit 0
fi

if [ "$RESET" = 1 ] && [ -e "$NIX_DIR/store" ]; then
  say "resetting the Nix installation in $NIX_DIR"
  # The store is read-only; PRoot-style fake roots cannot override DAC.
  chmod -R u+w "$NIX_DIR" 2>/dev/null || true
  rm -rf "$NIX_DIR/store" "$NIX_DIR/var" "$HOME/.nix-profile"
fi

ensure_nix_dir
install_nix
deploy_guest_files

if [ "$SWITCH" = 1 ]; then
  switch_to_nix
elif [ "$APT" = 1 ]; then
  switch_to_apt
else
  say "manager left at '$(cat "$STATE_DIR/manager" 2>/dev/null || echo apt)'"
fi

say ""
say "done. Restart Termux or run: source ~/.bashrc"
say "  nix --version"
say "  ./install.sh --switch     # make pkg drive Nix"
