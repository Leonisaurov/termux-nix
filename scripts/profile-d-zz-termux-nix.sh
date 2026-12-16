# termux-nix (bootstrap): $PREFIX/bin debe ir ANTES que los binarios del
# perfil de Nix en el PATH. El cierre trae termux-tools, cuyo bin/pkg es el de
# APT; si el perfil va delante, `pkg install` ejecuta APT y falla con
# "None of the mirrors are accessible" en un prefijo sin APT (medido en el
# teléfono, 2026-12-16). Los paquetes instalados con pkg se materializan en
# $PREFIX/bin mediante termux-nix-activate, así que el perfil no necesita
# estar en PATH. Se sourcea desde $PREFIX/etc/profile.
_np=
_oldifs=$IFS
IFS=:
for _d in ${PATH-}; do
    case "$_d" in
        ""|/data/data/com.termux/files/usr/bin|*/.nix-profile/bin|*/nix/var/nix/profiles/*/bin)
            continue ;;
    esac
    _np="${_np:+$_np:}$_d"
done
IFS=$_oldifs
PATH="/data/data/com.termux/files/usr/bin${_np:+:$_np}"
export PATH
unset _np _oldifs _d
