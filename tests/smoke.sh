#!/usr/bin/env bash
# Smoke test: setup → verify → switch to nix → pkg install → apt blocked →
# escape hatch → switch back to apt → pkg still works.
#
#   tests/smoke.sh --arch x86_64 [--env termux-nix]
#
# Requires: termux-runtime, network access to packages-cf.termux.dev and
# cache.nixos.org. Run from the repo root or anywhere (paths are resolved).
set -uo pipefail

# Commands passed after `--` are single-quoted on purpose: they run inside the
# Termux environment.
# shellcheck disable=SC2016

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TN="$ROOT/bin/termux-nix"
ENV_NAME=smoke-termux-nix
PASS=0
FAIL=0

check() { # check DESCRIPTION COMMAND...
  local desc="$1"; shift
  if "$@" >/dev/null 2>&1; then
    printf 'PASS  %s\n' "$desc"; PASS=$((PASS + 1))
  else
    printf 'FAIL  %s\n' "$desc"; FAIL=$((FAIL + 1))
  fi
}

in_env() { "$TN" --env "$ENV_NAME" "$@" ; }

arch_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --arch) arch_args+=(--arch "$2"); shift 2 ;;
    --env) ENV_NAME="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

"$TN" "${arch_args[@]}" --env "$ENV_NAME" setup || { echo "setup failed"; exit 1; }

check "nix --version"            in_env run -- sh -c 'nix --version'
check "nix eval"                in_env run -- sh -c 'test "$(nix eval --impure --expr "1+1")" = 2'
check "nix build hello"         in_env run -- sh -c 'nix build --no-link nixpkgs#hello'
check "nix run hello"           in_env run -- sh -c 'test "$(nix run nixpkgs#hello)" = "Hello, world!"'

in_env switch --to nix || { echo "switch to nix failed"; exit 1; }
check "manager is nix"          in_env run -- sh -c 'test "$(cat $PREFIX/etc/termux-nix/manager)" = nix'
check "pkg install works"       in_env run -- sh -c 'pkg install ripgrep'
check "rg runs"                 in_env run -- sh -c '$HOME/.nix-profile/bin/rg --version'
check "pkg list shows rg"       in_env run -- sh -c 'pkg list | grep -q ripgrep'
check "apt blocked in nix mode"  in_env run -- sh -c '! apt update'
check "apt escape hatch works"  in_env run -- sh -c 'termux-nix apt-get update'
check "pkg uninstall works"     in_env run -- sh -c 'pkg uninstall ripgrep'

in_env switch --to apt || { echo "switch to apt failed"; exit 1; }
check "manager is apt"         in_env run -- sh -c 'test "$(cat $PREFIX/etc/termux-nix/manager)" = apt'
check "apt works in apt mode"   in_env run -- sh -c 'apt-get update'

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
