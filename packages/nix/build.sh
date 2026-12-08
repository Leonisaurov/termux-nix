TERMUX_PKG_HOMEPAGE=https://nixos.org/
TERMUX_PKG_DESCRIPTION="The purely functional package manager"
TERMUX_PKG_LICENSE="LGPL-2.1"
TERMUX_PKG_LICENSE_FILE="COPYING"
TERMUX_PKG_MAINTAINER="@Leonisaurov"
TERMUX_PKG_VERSION=2.36.0
TERMUX_PKG_SRCURL=https://github.com/NixOS/nix/archive/refs/tags/${TERMUX_PKG_VERSION}.tar.gz
TERMUX_PKG_SHA256=9e1efb11f65046ea2b02d2a57c07369e354ac619938d638051fff083fcdc5be3
TERMUX_PKG_AUTO_UPDATE=true
TERMUX_PKG_DEPENDS="bash, boost, brotli, libandroid-glob, libarchive, libblake3, libc++, libcurl, libgc, libgit2, libsodium, libsqlite, lowdown, lsof, nlohmann-json, openssl, readline, toml11, zstd"
TERMUX_PKG_BUILD_DEPENDS="bison, flex"
TERMUX_PKG_CONFFILES="etc/nix/nix.conf"

# -D*c_link_args: Bionic viejo no exporta glob/globfree (libandroid-glob) y
# Meson no hereda el -rpath=$PREFIX/lib que el toolchain pondría vía LDFLAGS
# (el script de configure lo vacía). Sin RUNPATH, nix no encuentra sus .so.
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
-Dc_link_args=-Wl,-L$TERMUX_PREFIX/lib,-landroid-glob,-rpath,$TERMUX_PREFIX/lib
-Dcpp_link_args=-Wl,-L$TERMUX_PREFIX/lib,-landroid-glob,-rpath,$TERMUX_PREFIX/lib
-Dunit-tests=false
-Dfunctional-tests=false
-Ddoc-gen=false
-Djson-schema-checks=false
"

# En build cruzado Meson no encuentra Boost por sí solo (no hay .pc y el
# sysroot es el prefijo Termux): hay que indicarle la raíz.
termux_step_pre_configure() {
	export BOOST_ROOT="$TERMUX_PREFIX"
	export BOOST_INCLUDEDIR="$TERMUX_PREFIX/include"
	export BOOST_LIBRARYDIR="$TERMUX_PREFIX/lib"
	# toml11 solo instala config de CMake, y Meson en cross build no usa el
	# CMake del PATH para la máquina host. Se publica un toml11.pc mínimo
	# (header-only) y el parche 0005 hace que Nix prefiera pkg-config.
	if [ ! -f "$TERMUX_PREFIX/lib/pkgconfig/toml11.pc" ]; then
		local toml11_version
		toml11_version=$(sed -n 's/.*PACKAGE_VERSION "\([0-9.]*\)".*/\1/p' \
			"$TERMUX_PREFIX/lib/cmake/toml11/toml11ConfigVersion.cmake" 2>/dev/null | head -n1)
		: "${toml11_version:=4.4.0}"
		mkdir -p "$TERMUX_PREFIX/lib/pkgconfig"
		cat > "$TERMUX_PREFIX/lib/pkgconfig/toml11.pc" <<-EOF
			prefix=$TERMUX_PREFIX
			includedir=\${prefix}/include
			Name: toml11
			Description: TOML parser for C++
			Version: $toml11_version
			Cflags: -I\${includedir}
		EOF
	fi
}

termux_step_create_debscripts() {
	# El store/estado no viene en el .deb: sin estos directorios Nix cae a un
	# chroot store en ~/.local/share/nix/root.
	cat <<-EOF > ./postinst
		#!${TERMUX_PREFIX}/bin/sh
		mkdir -p "${TERMUX_PREFIX}/nix/store" "${TERMUX_PREFIX}/nix/var"
	EOF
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

	# Diagnóstico de CI: el RUNPATH debe existir antes del massage.
	llvm-readelf -d "$TERMUX_PREFIX/bin/nix" | grep -E 'RUNPATH|RPATH' \
		|| echo "DIAG: bin/nix SIN RUNPATH tras install"
	llvm-readelf -d "$TERMUX_PREFIX/lib/libnixutil.so" | grep -E 'RUNPATH|RPATH' \
		|| echo "DIAG: libnixutil.so SIN RUNPATH tras install"
}
