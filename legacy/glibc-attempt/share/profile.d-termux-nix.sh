# termux-nix: put Nix profiles on PATH and point nix at Termux's CA bundle.
# nix profile (>=2.14) writes to /nix/var/nix/profiles/per-user/$USER/profile;
# nix-env writes to ~/.nix-profile; /nix/var/nix/profiles/default is the
# system profile.
_nix_user=$(id -un 2>/dev/null || printf '%s' "${USER:-termux}")
_nix_paths="/nix/var/nix/profiles/default/bin:$HOME/.nix-profile/bin:/nix/var/nix/profiles/per-user/$_nix_user/profile/bin"
case ":${PATH}:" in
    *:/nix/var/nix/profiles/default/bin:*) ;;
    *) PATH="$_nix_paths:$PATH" ;;
esac
export PATH
unset _nix_user _nix_paths
if [ -z "${NIX_SSL_CERT_FILE:-}" ] && [ -n "${PREFIX:-}" ] && [ -f "$PREFIX/etc/tls/cert.pem" ]; then
    export NIX_SSL_CERT_FILE="$PREFIX/etc/tls/cert.pem"
fi
# Nix binaries are glibc ELFs. Termux preloads Bionic-compatible shims
# (LD_PRELOAD); those break glibc dynamic linking (even for ordinary tools
# installed from nixpkgs, e.g. rg: "libc.so: invalid ELF header"). In nix
# mode the session drops the preload so every Nix-provided binary works.
# Switch back with: termux-nix manager apt && exec bash -l
if [ "$(cat "$PREFIX/etc/termux-nix/manager" 2>/dev/null)" = nix ]; then
    unset LD_PRELOAD
fi
for _tn_b in nix nix-build nix-channel nix-collect-garbage nix-copy-closure \
             nix-daemon nix-env nix-hash nix-instantiate nix-prefetch-url \
             nix-shell nix-store; do
    eval "$_tn_b() { LD_PRELOAD= command $_tn_b \"\$@\"; }"
done
unset _tn_b
