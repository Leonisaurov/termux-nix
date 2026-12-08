# Notas del motor termux-packages (para recetas del overlay)

Fuente: `termux/termux-packages` `cd6999b` investigado el 2026-12-07.

## Ciclo de una receta

`build-package.sh` sourcea `packages/<pkg>/build.sh` y ejecuta:
get_source → (hostbuild) → toolchain → patch → configure → make → install →
massage → empaquetado (`build-package.sh:763-819`).

- `TERMUX_PREFIX=/data/data/com.termux/files/usr` (`scripts/properties.sh`).
- `TERMUX_PKG_SRCURL`/`SHA256` admiten escalar o array.
- `TERMUX_PKG_DEPENDS` = runtime (se instala para enlazar);
  `TERMUX_PKG_BUILD_DEPENDS` = solo build.
- Fuente `git+...`: clona la rama `v$VERSION` salvo `TERMUX_PKG_GIT_BRANCH`.
- `TERMUX_PKG_SRCDIR` por defecto `$TERMUX_TOPDIR/$NAME/src`.
- `TERMUX_PKG_BUILD_IN_SRC=true` usa srcdir como builddir.
- Parches: `*.patch` del directorio del paquete, con sustitución previa de
  `@TERMUX_PREFIX@`, `@TERMUX_HOME@`, etc., aplicados con `patch -p1` desde
  `$TERMUX_PKG_SRCDIR`.
- Configure Meson: `--prefix $TERMUX_PREFIX --libdir ... --includedir ...` +
  `$TERMUX_PKG_EXTRA_CONFIGURE_ARGS`.
- CMake: `CMAKE_INSTALL_PREFIX`, `CMAKE_SKIP_INSTALL_RPATH=ON`,
  `BUILD_TESTING=OFF`.
- Install: `ninja install`/`make install` directo a `$TERMUX_PREFIX`.
- Massage: strip de `bin/lib/lib32/libexec`, `termux-elf-cleaner`, arreglo de
  shebangs, `TERMUX_PKG_RM_AFTER_INSTALL`, split estático automático,
  subpaquetes.
- Conffiles: `TERMUX_PKG_CONFFILES`, relativos al prefix.
- Subpaquetes: `<pkg>.subpackage.sh` con `TERMUX_SUBPKG_INCLUDE/...`.

## casos relevantes

- `meson` NO es paquete Termux: `termux_setup_meson.sh` descarga Meson
  1.11.0 y aplica parches; en on-device requiere `python3`.
- `pacman` es la referencia de receta portable
  (`packages/pacman/build.sh:8-24`), con args Meson de prefix/sysconfdir/
  localstatedir y hooks de debscripts.
- NDK r30, API mínima 24 por defecto (`TERMUX_PKG_API_LEVEL` la sube);
  el toolchain usa libc++ de Termux, no el del NDK.
- `TERMUX_PKG_HOSTBUILD` (default false) corre `termux_step_host_build` antes
  de parchear; no lo necesita Nix.
- Tests no se ejecutan nunca en el motor.

## Quirks encontrados al empaquetar Nix

- `libgc` no instala `gc/gc_cpp.h` ni `gc/gc_allocator.h`; la receta del
  overlay añade `--enable-cplusplus`. Los métodos de `gc_cleanup` son inline,
  no hace falta `libgccpp` al enlazar.
- `toml11` solo publica config de CMake. En cross build Meson no usa el CMake
  del PATH (`allow_default_for_cross=false`); la receta genera un `toml11.pc`
  y el parche 0005 hace que Nix prefiera pkg-config.
- Bionic antiguo no exporta `glob`/`globfree`; hay que depender de
  `libandroid-glob` y enlazar `-landroid-glob` con `-L$PREFIX/lib` (Meson no
  añade esa ruta por un link arg crudo).
- Los comentarios `#` dentro de `TERMUX_PKG_EXTRA_CONFIGURE_ARGS` se pasan a
  Meson como argumentos: los comentarios van fuera de la variable.
- Contaminación del `.deb`: el empaquetado por timestamp (`tar -N`) puede
  arrastrar dependencias y herramientas instaladas durante el build (Python de
  Meson, util-linux, etc.). La receta de Nix hace un snapshot del prefijo en
  `termux_step_post_configure` y en `termux_step_post_massage` elimina del
  staging todo path que ya existía antes de instalar Nix. Así el `.deb`
  contiene solo lo que instala Nix.
- RUNPATH: el script de configure de Meson vacía `LDFLAGS`, así que se pierde
  el `-Wl,-rpath=$PREFIX/lib` del toolchain. Aunque se pase `-rpath` por
  `cpp_link_args` (Meson lo muestra en su resumen), el ELF cruzado instalado
  no lo lleva. La receta de Nix lo fija con `patchelf --set-rpath` en
  `post_make_install` y falla si `bin/nix` queda sin RUNPATH.

## Aplicación al proyecto

- Nuestra receta `packages/nix/build.sh` pasa todas las rutas absolutas
  (`store-dir`, `localstatedir`, `log-dir`, `sysconfdir`, `sh-program`) porque
  los defaults de Nix son `/nix/...` y `/bin/sh`.
- `sandbox-shell=sh` evita `-Werror=undef` en `HAVE_EMBEDDED_SANDBOX_SHELL`.
- `lsof-program=lsof` evita hornear el lsof del host de build.
- `libgc` del overlay habilita la interfaz C++ que Nix incluye.
