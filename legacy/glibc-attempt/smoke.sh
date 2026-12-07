#!/usr/bin/env bash
# Smoke test inside a termux-runtime emulated Termux:
#   install.sh → nix checks → --switch → pkg install/list/uninstall →
#   apt blocked → escape hatch → --apt → apt works again.
#
#   dev/smoke.sh --arch x86_64|aarch64 [--env NAME]
#
# Requires: termux-runtime, network access to packages-cf.termux.dev,
# releases.nixos.org and cache.nixos.org.
# Commands passed after `--` are single-quoted on purpose: they run inside the
# Termux environment.
# shellcheck disable=SC2016
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
H="$ROOT/dev/termux-runtime-harness"
ENV_NAME=smoke-termux-nix
PASS=0
FAIL=0
arch_args=()

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch_args+=(--arch "$2"); shift 2 ;;
    --env) ENV_NAME="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

h() { "$H" "${arch_args[@]}" --env "$ENV_NAME" "$@"; }
in_env() { h run -- "$@"; }

check() { # check DESCRIPTION COMMAND...
  local desc="$1"; shift
  if "$@" >/dev/null 2>&1; then
    printf 'PASS  %s\n' "$desc"; PASS=$((PASS + 1))
  else
    printf 'FAIL  %s\n' "$desc"; FAIL=$((FAIL + 1))
  fi
}

h setup || { echo "harness setup failed"; exit 1; }
h push  || { echo "harness push failed"; exit 1; }

in_env bash -lc 'bash "$HOME/termux-nix/install.sh" --switch' || { echo "install.sh --switch failed"; exit 1; }

check "nix --version"        in_env bash -lc 'nix --version'
check "nix eval"            in_env bash -lc 'test "$(nix eval --impure --expr "1+1")" = 2'
check "nix build hello"     in_env bash -lc 'nix build --no-link nixpkgs#hello'
check "nix run hello"       in_env bash -lc 'test "$(nix run nixpkgs#hello)" = "Hello, world!"'
check "manager is nix"      in_env bash -lc 'test "$(cat $PREFIX/etc/termux-nix/manager)" = nix'
check "pkg install works"   in_env bash -lc 'pkg install ripgrep'
check "rg runs"             in_env bash -lc 'rg --version'
check "pkg list shows rg"   in_env bash -lc 'pkg list | grep -q ripgrep'
check "apt blocked in nix mode" in_env bash -lc '! apt update'
check "apt escape hatch works"  in_env bash -lc 'termux-nix apt-get update'
check "pkg uninstall works" in_env bash -lc 'pkg uninstall ripgrep'

in_env bash -lc 'bash "$HOME/termux-nix/install.sh" --apt' || { echo "install.sh --apt failed"; exit 1; }

check "manager is apt"     in_env bash -lc 'test "$(cat $PREFIX/etc/termux-nix/manager)" = apt'
check "apt works in apt mode" in_env bash -lc 'apt-get update'

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
