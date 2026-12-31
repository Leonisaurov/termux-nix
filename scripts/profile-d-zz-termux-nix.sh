# termux-nix (bootstrap): $PREFIX/bin debe ir ANTES que los binarios del
# perfil de Nix en el PATH. El cierre trae termux-tools, cuyo bin/pkg es el de
# APT; si el perfil va delante, `pkg install` ejecuta APT y falla con
# "None of the mirrors are accessible" en un prefijo sin APT (medido en el
# teléfono, 2026-12-16). Los paquetes instalados con pkg se materializan en
# $PREFIX/bin mediante termux-nix-activate, así que el perfil no necesita
# estar en PATH. Se sourcea desde $PREFIX/etc/profile.
#
# GEN-001: no usar `for _d in ${PATH-}` con IFS=: (eso sigue aplicando
# pathname expansion y expandiría comodines literales del PATH contra el
# sistema de archivos). El bucle con parameter expansion sólo parte por `:`,
# no toca IFS ni opciones del shell y conserva el orden, los duplicados, los
# espacios y los caracteres literales. Las entradas vacías se descartan, igual
# que antes.
_np=
_rest=${PATH-}
while [ -n "$_rest" ]; do
    case "$_rest" in
        *:*) _d=${_rest%%:*}; _rest=${_rest#*:} ;;
        *) _d=$_rest; _rest= ;;
    esac
    case "$_d" in
        ""|/data/data/com.termux/files/usr/bin|*/.nix-profile/bin|*/nix/var/nix/profiles/*/bin)
            continue ;;
    esac
    _np="${_np:+$_np:}$_d"
done
PATH="/data/data/com.termux/files/usr/bin${_np:+:$_np}"
export PATH
unset _np _rest _d
