# dev/ — laboratorio Termux Runtime

Termux Runtime emula un userland Termux genuino en Linux. **No es el
producto**: sirve para compilar y probar sin dispositivo. Una prueba aquí no
equivale a Android real (`TESTING.md`).

## Entornos usados

| Nombre | Arch | Backend | Uso |
| --- | --- | --- | --- |
| `nix-port` | x86_64 | `ns` | build y pruebas rápidas de Nix |
| `nix-port-aarch64` | aarch64 | PRoot + QEMU | build del objetivo real (lento) |

Crear/entrar:

```sh
termux-runtime env create nix-port --arch x86_64
termux-runtime run --arch x86_64 --env nix-port -- bash
```

## Instalar paquetes dentro del entorno

El entorno corre como root (backend ns) y apt se niega; `termux-runtime
install` inyecta los shims correctos:

```sh
termux-runtime install --arch x86_64 --env nix-port clang meson ninja ...
```

En aarch64 (cross), el runtime puede precargar un `libuidshim.so` del host; ver
TR-001 en `docs/TERMUX-RUNTIME-FINDINGS.md`. Workaround de laboratorio: copiar
el shim aarch64 del propio runtime al `$PREFIX/lib` del entorno.

## Acceso al código

Cuando se ejecuta `termux-runtime run` con el cwd en un directorio, ese
directorio aparece en el guest como `/host`. Ejemplo: con cwd en el fuente de
Nix, `/host/build-a64` es el build dir.

## Build de Nix en el laboratorio

Opciones usadas (todas las rutas absolutas son necesarias):

```
meson setup build-t4 \
  -Dlibstore:store-dir=$PREFIX/nix/store \
  -Dlocalstatedir=$PREFIX/nix/var \
  -Dlibstore:log-dir=$PREFIX/nix/var/log/nix \
  -Dsysconfdir=$PREFIX/etc \
  -Dlibutil:sh-program=$PREFIX/bin/sh \
  -Dlibstore:sandbox-shell=sh \
  -Dlibstore:lsof-program=lsof \
  -Dlibstore:seccomp-sandboxing=disabled \
  -Dlibcmd:readline-flavor=readline \
  -Dlibexpr:gc=enabled \
  -Dunit-tests=false -Dfunctional-tests=false -Ddoc-gen=false \
  -Djson-schema-checks=false
```

Compilaciones pesadas con `tcr` (cgroups), p. ej.:

```sh
tcr -c 4 -m 3G -r 256M -j 2 -- termux-runtime run ... -- bash -lc 'ninja -C build-t4 -j2'
```

`-r 256M` baja la reserva de RAM; en esta máquina (6.9 GiB) el default de 1G
hacía que tcr matara el grupo.

## Configuración de Nix en el entorno

`$PREFIX/etc/nix/nix.conf`:

```
experimental-features = nix-command flakes
build-users-group =
sandbox = false
filter-syscalls = false
allow-symlinked-store = true
ssl-cert-file = $PREFIX/etc/tls/cert.pem
```

`allow-symlinked-store` es obligatorio porque `/data/data/com.termux` es un
symlink. `filter-syscalls = false` porque el build deshabilita seccomp.

## Validar las recetas con el motor real de termux-packages

1. Clonar `termux/termux-packages` aparte e inyectar el overlay:

```sh
for recipe in packages/*/; do
  name="${recipe%/}"; name="${name##*/}"
  rm -rf termux-packages/packages/$name
  cp -a "$recipe" termux-packages/packages/$name
done
```

2. Con Docker (recomendado, es el camino de CI):

```sh
CONTAINER_NAME=termux-nix-builder TERMUX_DOCKER_RUN_EXTRA_ARGS="--cpus=4 --memory=4g" \
  ./scripts/run-docker.sh bash -lc \
  'cd /home/builder/termux-packages && ./build-package.sh -a x86_64 -f libgc'
```

`CONTAINER_NAME` distinto es necesario si ya existe un contenedor
`termux-package-builder` creado con otros mounts: `run-docker.sh` reutiliza el
contenedor existente y no aplica volúmenes nuevos.

3. On-device dentro de Termux Runtime (backend `proot`, uid no-root):

```sh
termux-runtime run --arch x86_64 --env nix-port --backend proot -- bash -lc \
  'cd /host && LD_PRELOAD=$PREFIX/lib/libtermux-exec.so:$PREFIX/lib/libbionic-compat.so \
   bash ./build-package.sh -f libgc'
```

Hace falta invocar `bash` explícitamente (Termux no tiene `/bin/bash`) y
precargar `termux-exec`. En builds que ejecuten `autogen.sh` hacen falta
`autoconf automake libtool`.

## Suite funcional

```sh
NIX_CONFIG="filter-syscalls = false" shell=$PREFIX/bin/bash \
  meson test -C build-t4 --no-rebuild --suite main --num-processes 2 \
  --print-errorlogs
```

Resultados y clasificación: `docs/TESTING-RESULTS.md`.
