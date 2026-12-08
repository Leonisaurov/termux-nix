# PATCHES.md — parches de port y su causa raíz

Cada parche debe explicar qué falla, por qué, y por qué el parche es correcto.
Se aplican sobre Nix 2.36.0. Aún no están formalizados como archivos `.patch`;
el PoC los aplica sobre la copia de build. Al crear la receta se convierten en
`packages/nix/*.patch` numerados.

## 0001 — Meson: tratar Android como Linux

- Archivos: `src/libutil/meson.build`, `src/libstore/meson.build`,
  `src/libstore/unix/meson.build`.
- Síntoma 1: `fatal error: 'nix/util/cgroup.hh' file not found`.
- Síntoma 2 (enlazado): `undefined symbol: nix::ChrootDerivationBuilder::...`
  porque `chroot-derivation-builder.cc` no se compila.
- Causa: en Termux/Bionic `host_machine.system()`/`target_machine.system()`
  es `android`; Nix ejecuta `subdir('linux')` y compila fuentes Linux solo si
  `== 'linux'`, pero el código C++ usa `#ifdef __linux__` (definido en
  Android) e incluye headers de `src/libutil/linux/include`.
- Parche: `(host_machine.system() == 'linux' or host_machine.system() == 'android')`
  y lo mismo para `target_machine` en `src/libstore/unix/meson.build`.
- Riesgo: compila código Linux (cgroups, namespaces) en Android. Es lo correcto
  porque el kernel es Linux; las llamadas que Android restrinja fallarán en
  runtime y se manejan como decisión aparte (sandbox).

## 0002 — Bionic no tiene `sync_file_range`

- Archivo: `src/libutil/file-descriptor.cc`.
- Síntoma: `no member named 'sync_file_range'` y `SYNC_FILE_RANGE_WRITE`
  indefinido.
- Causa: Bionic no declara esa función/constantes.
- Parche: en `__ANDROID__`, no hacer nada en `startFsync()`. Es una
  optimización de rendimiento; el `fsync` posterior (comentario del propio
  código) garantiza la durabilidad.

## 0003 — Bionic no declara `setdomainname`

- Archivo: `src/libstore/linux/build/linux-derivation-builder.cc`.
- Síntoma: `use of undeclared identifier 'setdomainname'`.
- Causa: Bionic no expone el wrapper; el kernel sí tiene el syscall.
- Parche: en `__ANDROID__`, `::syscall(SYS_setdomainname, ...)`.
- Nota: solo se ejecuta en el camino de sandbox; con `sandbox = false` no se
  usa, pero debe compilar.

## 0004 — fallback de `sandbox-shell` en cross-compilación

- Archivo: `src/libstore/meson.build`.
- Síntoma: `#if HAVE_EMBEDDED_SANDBOX_SHELL` con el macro indefinido
  (`-Werror,-Wundef`) si `find_program(sandbox-shell)` no encuentra nada.
- Causa: en build cruzado `find_program` solo ve el host, no el target; si no
  hay busybox, no se define ni `HAVE_EMBEDDED_SANDBOX_SHELL` ni `SANDBOX_SHELL`.
- Parche: rama `else` que define `HAVE_EMBEDDED_SANDBOX_SHELL=0` y
  `SANDBOX_SHELL=/system/bin/sh` (shell de Android en el target). La receta
  pasa `-Dlibstore:sandbox-shell=/system/bin/sh` para que sea determinista.
- Nota: con `sandbox = false` es inerte; no se presenta como sandbox funcional.

## 0005 — toml11 por pkg-config primero

- Archivo: `src/libexpr/meson.build`.
- Síntoma: en cross build, `Dependency lookup for toml11 with method 'cmake'
  failed: CMake binary for machine host machine not found`.
- Causa: Meson busca CMake para la máquina host (target) y no cae al CMake
  del PATH (`allow_default_for_cross=False`); toml11 solo publica config de
  CMake. Pasar un `--cross-file` extra con `[binaries] cmake` no surtió efecto
  en CI (dos intentos).
- Parche: intentar `pkg-config` primero y caer a `cmake` si no existe.
- Complemento en la receta: `termux_step_pre_configure` genera un
  `toml11.pc` mínimo (header-only) en el prefijo si no existe, con versión
  leída de `toml11ConfigVersion.cmake`.
- Verificado: suite funcional x86_64 local (pkg-config encontraba toml11);
  CI pendiente al escribir esto.

## 0006 — `libgc` con interfaz C++ (receta del overlay, no parche de Nix)

- Archivo: `packages/libgc/build.sh` (copia de la receta de Termux).
- Síntoma: `fatal error: 'gc/gc_cpp.h' file not found` al compilar `libexpr`.
- Causa: la receta oficial no pasa `--enable-cplusplus`; bdwgc no instala
  `gc_cpp.h`, `gc_allocator.h` ni `libgccpp`.
- Solución: añadir `--enable-cplusplus` al configure.
- Verificado: build con el motor de termux-packages (on-device x86_64 y
  contenedor Docker x86_64), headers instalados.

## Sin parche: opciones upstream

- `-Dlibcmd:readline-flavor=readline` evita `editline.pc` (Termux no lo
  provee; libedit no es compat).
- `-Dlibstore:sandbox-shell=sh` define `HAVE_EMBEDDED_SANDBOX_SHELL=0` y
  `SANDBOX_SHELL`; sin esto el código usa `#if HAVE_EMBEDDED_SANDBOX_SHELL`
  con el macro indefinido (`-Werror,-Wundef`).
- `-Dlibstore:seccomp-sandboxing=disabled`.
