# termux-nix: put Nix profiles on PATH and point nix at Termux's CA bundle.
case ":${PATH}:" in
    *:/nix/var/nix/profiles/default/bin:*) ;;
    *) PATH="/nix/var/nix/profiles/default/bin:$HOME/.nix-profile/bin:$PATH" ;;
esac
export PATH
if [ -z "${NIX_SSL_CERT_FILE:-}" ] && [ -n "${PREFIX:-}" ] && [ -f "$PREFIX/etc/tls/cert.pem" ]; then
    export NIX_SSL_CERT_FILE="$PREFIX/etc/tls/cert.pem"
fi
# Nix binaries are glibc ELFs. Termux preloads Bionic-compatible shims
# (LD_PRELOAD); those break glibc dynamic linking, so nix commands run with
# the preload cleared. Termux binaries in the same shell are unaffected.
for _tn_b in nix nix-build nix-channel nix-collect-garbage nix-copy-closure \
             nix-daemon nix-env nix-hash nix-instantiate nix-prefetch-url \
             nix-shell nix-store; do
    eval "$_tn_b() { LD_PRELOAD= command $_tn_b \"\$@\"; }"
done
unset _tn_b
