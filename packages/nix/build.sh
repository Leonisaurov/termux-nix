TERMUX_PKG_HOMEPAGE=https://nixos.org/
TERMUX_PKG_DESCRIPTION="The purely functional package manager"
TERMUX_PKG_LICENSE="LGPL-2.1"
TERMUX_PKG_LICENSE_FILE="COPYING"
TERMUX_PKG_MAINTAINER="@Leonisaurov"
TERMUX_PKG_VERSION=2.36.0
TERMUX_PKG_SRCURL=https://github.com/NixOS/nix/archive/refs/tags/${TERMUX_PKG_VERSION}.tar.gz
TERMUX_PKG_SHA256=9e1efb11f65046ea2b02d2a57c07369e354ac619938d638051fff083fcdc5be3
TERMUX_PKG_AUTO_UPDATE=true
TERMUX_PKG_DEPENDS="bash, boost, brotli, libarchive, libblake3, libc++, libcurl, libgc, libgit2, libsodium, libsqlite, lowdown, lsof, nlohmann-json, openssl, readline, toml11, zstd"
TERMUX_PKG_BUILD_DEPENDS="bison, flex"
TERMUX_PKG_CONFFILES="etc/nix/nix.conf"

TERMUX_PKG_EXTRA_CONFIGURE_ARGS="
-Dlibstore:store-dir=$TERMUX_PREFIX/nix/store
-Dlocalstatedir=$TERMUX_PREFIX/nix/var
-Dlibstore:log-dir=$TERMUX_PREFIX/nix/var/log/nix
-Dsysconfdir=$TERMUX_PREFIX/etc
-Dlibutil:sh-program=$TERMUX_PREFIX/bin/sh
-Dlibstore:sandbox-shell=/system/bin/sh
-Dlibstore:lsof-program=lsof
-Dlibstore:seccomp-sandboxing=disabled
-Dlibcmd:readline-flavor=readline
-Dlibexpr:gc=enabled
-Dunit-tests=false
-Dfunctional-tests=false
-Ddoc-gen=false
-Djson-schema-checks=false
--cross-file=$TERMUX_PKG_TMPDIR/cmake-cross.ini
"

# En build cruzado Meson no encuentra Boost por sí solo (no hay .pc y el
# sysroot es el prefijo Termux): hay que indicarle la raíz.
termux_step_pre_configure() {
	export BOOST_ROOT="$TERMUX_PREFIX"
	export BOOST_INCLUDEDIR="$TERMUX_PREFIX/include"
	export BOOST_LIBRARYDIR="$TERMUX_PREFIX/lib"
	# Meson busca CMake para la máquina host (target) en cross builds y no
	# acepta el CMake por defecto del PATH. Se lo damos explícito.
	printf '[binaries]\ncmake = %s\n' "'$(command -v cmake)'" \
		> "$TERMUX_PKG_TMPDIR/cmake-cross.ini"
}

termux_step_post_make_install() {
	mkdir -p "$TERMUX_PREFIX/etc/nix"
	cat > "$TERMUX_PREFIX/etc/nix/nix.conf" <<-EOF
		# Nix for Termux: instalación single-user, sin daemon ni usuarios nixbld.
		experimental-features = nix-command flakes
		build-users-group =
		# Android no permite el sandbox de Nix (namespaces de usuario).
		sandbox = false
		# Bionic/no seccomp en el build: requerido por el builder de Nix.
		filter-syscalls = false
		# $PREFIX contiene symlinks (/data/data -> /data/user/0 en Android).
		allow-symlinked-store = true
		# SELinux de Termux deniega link(2): no usar la optimización por hardlinks.
		auto-optimise-store = false
		ssl-cert-file = $TERMUX_PREFIX/etc/tls/cert.pem
	EOF
}
