TERMUX_PKG_HOMEPAGE=https://github.com/BLAKE3-team/BLAKE3
TERMUX_PKG_DESCRIPTION="BLAKE3 cryptographic hash function"
TERMUX_PKG_LICENSE="Apache-2.0, CC0-1.0"
TERMUX_PKG_LICENSE_FILE="../LICENSE_A2, ../LICENSE_CC0"
TERMUX_PKG_MAINTAINER="@Leonisaurov"
TERMUX_PKG_VERSION=1.8.9
TERMUX_PKG_REVISION=1
TERMUX_PKG_SRCURL=https://github.com/BLAKE3-team/BLAKE3/archive/refs/tags/${TERMUX_PKG_VERSION}.tar.gz
TERMUX_PKG_SHA256=e5c4e4cc0cf38530aa34ed9db3579e0bcfb8a130029f724196a7e8ec9be69748
TERMUX_PKG_AUTO_UPDATE=true
TERMUX_PKG_EXTRA_CONFIGURE_ARGS="
-DBUILD_SHARED_LIBS=ON
-DBLAKE3_USE_TBB=OFF
"

# El CMakeLists real de la implementación C está en c/ (project libblake3).
termux_step_pre_configure() {
	TERMUX_PKG_SRCDIR="$TERMUX_PKG_SRCDIR/c"
}

termux_step_post_make_install() {
	mkdir -p "$TERMUX_PREFIX/share/libblake3"
	printf 'termux-nix-build m10.1 revision 1\n' > "$TERMUX_PREFIX/share/libblake3/termux-build-marker.txt"
}
