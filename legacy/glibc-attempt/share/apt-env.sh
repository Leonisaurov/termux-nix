# termux-nix: environment shims for Termux package tools.
# termux-runtime's ns backend runs the guest as root, where apt refuses to
# work and needs the Bionic compat + fake-uid shims. On a real (non-root)
# Termux device the inherited environment must be left alone.
PREFIX_GUEST="${PREFIX:-/data/data/com.termux/files/usr}"
if [ "$(id -u)" = 0 ]; then
    _tn_ldp=""
    for _tn_lib in "$PREFIX_GUEST/lib/libbionic-compat.so" "$PREFIX_GUEST/lib/libuidshim.so"; do
        [ -f "$_tn_lib" ] && _tn_ldp="${_tn_ldp:+$_tn_ldp }$_tn_lib"
    done
    if [ -n "$_tn_ldp" ]; then
        LD_PRELOAD="$_tn_ldp"
        export LD_PRELOAD
    fi
    unset _tn_ldp _tn_lib
fi
