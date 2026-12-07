# Añadir o modificar un paquete del overlay

El overlay vive en `packages/<nombre>/` y se inyecta en un clon de
`termux/termux-packages` reemplazando `packages/<nombre>/`.

## 1. Crear la receta

Mínimo `packages/<nombre>/build.sh`:

```bash
TERMUX_PKG_HOMEPAGE=...
TERMUX_PKG_DESCRIPTION="..."
TERMUX_PKG_LICENSE="..."
TERMUX_PKG_LICENSE_FILE="..."          # relativo a $TERMUX_PKG_SRCDIR
TERMUX_PKG_MAINTAINER="@Leonisaurov"
TERMUX_PKG_VERSION=...
TERMUX_PKG_SRCURL=https://.../v${TERMUX_PKG_VERSION}.tar.gz
TERMUX_PKG_SHA256=...                  # verificar siempre
TERMUX_PKG_DEPENDS="..."               # runtime
TERMUX_PKG_BUILD_DEPENDS="..."         # solo build
TERMUX_PKG_EXTRA_CONFIGURE_ARGS="..."   # meson/cmake/autotools
```

Si se parte de una receta existente de termux-packages, cópiala entera y
documenta qué cambia y por qué. Los parches van en el mismo directorio como
`*.patch` y se aplican ordenados con `patch -p1` desde `$TERMUX_PKG_SRCDIR`
(con sustitución de `@TERMUX_PREFIX@` y similares).

## 2. Probar la receta con el motor real

Desde un clon de termux-packages con el overlay inyectado:

```bash
CONTAINER_NAME=termux-nix-builder TERMUX_DOCKER_RUN_EXTRA_ARGS="--cpus=4 --memory=4g" \
  ./scripts/run-docker.sh bash -lc \
  'cd /home/builder/termux-packages && ./build-package.sh -a x86_64 -f <nombre>'
```

- `-f` fuerza rebuild si la versión ya está instalada en el contenedor.
- Si el paquete depende de otro del overlay (p. ej. `nix` de `libgc` y
  `libblake3`), constrúyelos antes en el mismo contenedor.
- En on-device (Termux Runtime) ver `dev/README.md`: hace falta backend
  `proot`, `bash` explícito y `LD_PRELOAD` con `libtermux-exec.so`.

## 3. Validar el artefacto

```bash
scripts/validate-deb.sh --arch x86_64 termux-packages/output/<pkg>_<ver>_x86_64.deb
```

Comprueba arquitectura ELF, `PT_INTERP` de Android, dependencias glibc y
RPATH/RUNPATH sospechosos. No basta con que compile.

## 4. Documentar

- Actualiza `DEPENDENCIES.md` si aparece una dependencia nueva.
- Añade el resultado a `PROGRESS.md` (comando + salida).
- Si requiere un parche no obvio, documéntalo en `docs/PATCHES.md` con causa
  raíz.
- Si cambia una decisión de arquitectura, crea un ADR en `docs/adr/`.
