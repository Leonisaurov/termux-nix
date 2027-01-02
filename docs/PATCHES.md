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

## 0007 — Android seccomp mata el proceso en `openat2`/`fchmodat2` (SIGSYS)

- Archivos: `src/libutil/unix/file-system-at.cc`,
  `src/libstore/linux/build/linux-derivation-builder.cc`.
- Síntoma: en un teléfono físico (SM-G781U, Android 13, kernel 4.19,
  SELinux Enforcing, targetSdk 28), cualquier operación de Nix que añade
  contenido al store muere con `Bad system call` (señal 31): el usuario lo
  vio en `termux-nix` línea 102 (`nix_tool()`, que ejecuta el binario nix
  en la 107); reproducido con `nix store prefetch-file` y `nix copy`
  (rc=159, al copiar el primer path). `nix --version`, `eval` y GC en seco
  funcionaban. En Termux Runtime y DroidLoom no se reproducía.
- Causa raíz: Nix 2.36 intenta primero `syscall(__NR_openat2)` con
  `RESOLVE_BENEATH|RESOLVE_NO_SYMLINKS` (`openFileEnsureBeneathNoSymlinks`)
  y solo retrocede al recorrido iterativo con `openat` si el kernel
  devuelve ENOSYS; idéntico patrón con `fchmodat2` en
  `fchmodatTryNoFollow` (su único caller es `_deletePath`, el borrado del
  GC sobre directorios 0555). Los headers del toolchain definen
  `__NR_openat2`/`__NR_fchmodat2`, así que el código se compila. Pero bajo
  el filtro seccomp de app de Android esas syscalls no están en la
  allowlist y el resultado es `SECCOMP_RET_KILL_PROCESS`: el proceso muere
  con SIGSYS antes de poder retroceder. Verificado por `strace -f` en el
  teléfono: `si_syscall=__NR_openat2, si_code=SYS_SECCOMP` justo tras
  crear el tmpdir del store; sondas en subprocesos confirman el mismo
  comportamiento letal para `fchmodat2` (452), `clone3` (435),
  `open_tree` (428), `move_mount` (429), landlock (444-446),
  `io_uring_setup` (425), `rseq` (293), `epoll_pwait2` (441) y
  `futex_waitv` (449), mientras `close_range` (436) degrada a ENOSYS y
  `statx`/`memfd_create`/`copy_file_range`/`membarrier`/`capget`/
  `renameat2` devuelven error normal. En los laboratorios no se veía
  porque el kernel del host sí soporta `openat2` y su seccomp lo permite.
- Parche: en `__ANDROID__`, no compilar las vías rápidas
  (`HAVE_OPENAT2`/`HAVE_FCHMODAT2` a 0) y usar los fallbacks iterativos
  ya existentes (el mismo recorrido que usa FreeBSD); en el builder de
  sandbox, los wrappers de `open_tree`/`move_mount`/landlock devuelven
  -1 con `errno = ENOSYS` en Android para que los callers («no
  disponible») fallen limpio en vez de morir por señal. El sandbox sigue
  desactivado en nuestras configs (`sandbox = false`), así que los
  wrappers del builder son solo defensa ante una activación manual.
- Coste aceptado: `__ANDROID__` también se define en DroidLoom, que
  pierde la vía rápida de `openat2` aunque allí funcione; el fallback
  mantiene el contrato (salvo códigos de error ante symlinks: `ELOOP`
  pasa a `ENOTDIR`→`SymlinkNotAllowed`, ambos fallan seguro). Nix no se
  ejecuta bajo esas syscalls en ningún Android, con independencia del
  kernel: la decisión es no intentarlas nunca en la plataforma.
- Verificado: `patch -p1 --dry-run` limpio sobre el tarball oficial
  2.36.0 (sha256 fijado en la receta); revalidación en CI y en el
  teléfono físico pendiente al crear el parche (M11).

## 0008 — Integración de `nix profile` con el prefijo Termux (M13)

- Archivos: `src/nix/profile.cc`, `src/libstore/profiles.cc`,
  `src/libstore/include/nix/store/pathlocks.hh`,
  `src/libstore/pathlocks.cc` (`packages/nix/0008-termux-profile-hook.patch`).
- Problema 1 (concurrencia): en Nix 2.36 `nix profile add/remove/upgrade` no
  adquieren el lock del perfil (solo `rollback`/`createGeneration` usaban
  `PathLocks`), por lo que dos procesos o `pkg` + `nix profile` podían perder
  actualizaciones. Parche (revisión 5): `termuxLockProfile` adquiere la misma
  jerarquía que `termux-nix`/hook: primero `EXT_LOCK`
  (`.<basename(PREFIX)>.bootstrap.lock`, hermano del prefijo) y después
  `<profile>.lock` (vía `lockProfile`), al inicio de add/remove/upgrade y,
  para `rollback` con `!dryRun`, antes de `switchGeneration`. La mutación
  nativa no toca el perfil hasta obtener ambos locks. `PathLocks` expone el
  descriptor del lock (`getDescriptor`) para heredarlo al hook.
- Herencia verificada (no por flags): `pkg` exporta los descriptores con
  flock ya adquirido (`TERMUX_NIX_BOOTSTRAP_LOCKED_FD`,
  `TERMUX_NIX_PROFILE_LOCKED_FD`); `termux-nix-profile-hook` y Nix solo
  omiten una adquisición si el descriptor apunta al inodo vigente del lock
  (`fstat`/`stat`, dev+ino) y el `flock(LOCK_EX|LOCK_NB)` real funciona. Un
  flag/path sin descriptor válido se rechaza explícitamente
  (`TERMUX_NIX_PROFILE_LOCKED=1 requiere TERMUX_NIX_PROFILE_LOCKED_FD
  válido` / `lock del perfil heredado inválido`). Nix pasa ambos descriptores
  al hook e invoca los `nix profile` anidados del hook con la misma posesión
  verificable; `lockProfile` de `profiles.cc` verifica el descriptor heredado
  para que `switchGeneration` no se autointerbloquee en rollback.
- Problema 2 (activación S1): un `nix profile add` directo cambia la
  generación pero no materializa `$PREFIX`, de modo que el programa no era
  ejecutable sin ejecutar `pkg` ni reiniciar sesión. Parche: tras mutar el
  perfil, `nix` invoca `$PREFIX/nix/bin/termux-nix-profile-hook` (configurable
  con `TERMUX_NIX_PROFILE_HOOK`; omitible con `TERMUX_NIX_NO_ACTIVATE=1`). El
  hook es un script del port, no reemplaza la CLI de Nix: solo actúa sobre el
  perfil predeterminado activado, completa el cierre S1 en una única
  generación visible (retira enlaces intermedios), activa con
  `termux-nix-activate` (journal/conffiles/rollback) y revierte el enlace del
  perfil si la activación falla. Si el hook falla, la orden `nix` devuelve
  error. En `rollback` (no `dryRun`), `CmdProfileRollback` toma ambos locks
  antes de `switchGeneration` y los mantiene durante toda la activación
  (pasando sus descriptores a `lockProfile`); el hook verifica esos
  descriptores y omite el `flock` fd7 solo si son válidos. Si el hook se
  invoca sin variables heredadas (p. ej. rollback directo sin el parche),
  mantiene la ruta de fallback con `flock` `<profile>.lock` (con verificación
  de inodo y de contenido no vacío) durante la activación y la eventual
  reversión. Los fallos retiran las generaciones nuevas de la transacción para
  que no envenenen el siguiente `rollback`; si además no se puede restaurar
  una generación previa válida, el hook lo informa explícitamente y devuelve
  error.
- Por qué es correcto: preserva la semántica de `nix profile` (manifest.json,
  generaciones, rollback) y añade las garantías que el modelo S1 de Termux
  necesita; el hook solo existe en el port (script instalado por el bootstrap
  y por el paquete `termux-nix`), y puede desactivarse por completo con
  `TERMUX_NIX_NO_ACTIVATE=1`. Con S2 los paquetes autónomos dejarán de
  necesitar esta activación.
- Problema 3 (PERF-005, Workstream E): un plan S1 con retiradas y altas hacía
  dos mutaciones (`nix profile remove` y `nix profile add`) y creaba una
  generación intermedia extra. `CmdProfileAdd` acepta ahora
  `--remove-element <nombre-o-store-path>` repetible: retira esos elementos
  del manifiesto antes de añadir los instalables y llama a `updateProfile`
  una sola vez, de modo que la retirada y el alta del plan quedan en una única
  generación atómica (con el mismo `termuxLockProfile` y `termuxActivateProfile`
  del parche). El hook y `termux-nix` usan esta primitiva únicamente cuando el
  plan tiene ambas partes; una retirada o alta sola conserva la operación
  nativa simple. No se reescribe el manifiesto vivo fuera de Nix.
- Problema 4 (RV4-2, revisión 6): la vía nativa `lockProfile()` delegaba en
  `PathLocks::lockPaths()` upstream, que reintenta indefinidamente un
  `<profile>.lock` no vacío (locks heredados contaminados con PID). Se añade
  `PathLocks::lockPathsRecoveringStaleContent()`: adquiere primero el `flock`
  exclusivo, comprueba que el descriptor sigue correspondiendo al pathname
  vigente (`fstat`/`stat`, `dev+ino`), y solo entonces trunca por el descriptor
  con `ftruncate(fd, 0)`; nunca trunca ni desenlaza el lock activo de otro
  proceso, y reintenta si el inodo fue desenlazado/sustituido. `lockProfile()`
  la usa y la ruta heredada verifica y recupera su propio lock tras poseer el
  `flock`. El retorno de `lockFile()` se comprueba en bucles de reintento (no
  se ignora una interrupción `EINTR` ni una adquisición fallida).
- Problema 5 (RV4-2, revisión 6): `TermuxProfileLocks` declaraba `profileLock`
  antes que `extLock`; C++ destruye miembros en orden inverso, por lo que se
  soltaba `EXT_LOCK` antes de que `PathLocks` liberara y borrara
  `<profile>.lock`. Ahora `extLock` se declara primero y el destructor resetea
  explícitamente `profileLock` antes de cerrar `extLock`, garantizando el orden
  también ante excepciones.
- Verificación: compilación real en CI (`build.yml`, artefacto de la
  revisión 6 con marker `termux-nix-build m13 revision 6
  patch0008-native-lock-recovery`), ejecución en Termux Runtime
  Fast/PRoot/SELinux simulado y MicroVM aarch64 enforcing
  (`baseline-regressions.yml`, incluidas regresiones de recuperación nativa
  directa de `default.lock` contaminado, no truncado de lock activo y
  contención entre perfiles alternativos y transacción bootstrap), y tests
  unitarios del hook, backend moderno y contrato de locks en
  `tests/test_m13_profile.py` y `tests/test_profile_lock_contract.py`.

## Sin parche: opciones upstream

- `-Dlibcmd:readline-flavor=readline` evita `editline.pc` (Termux no lo
  provee; libedit no es compat).
- `-Dlibstore:sandbox-shell=sh` define `HAVE_EMBEDDED_SANDBOX_SHELL=0` y
  `SANDBOX_SHELL`; sin esto el código usa `#if HAVE_EMBEDDED_SANDBOX_SHELL`
  con el macro indefinido (`-Werror,-Wundef`).
- `-Dlibstore:seccomp-sandboxing=disabled`.


## Sin parche upstream 0009 — `mkToolchainDerivation` y NixOS/nix#2176 (M22 rc3)

- Archivo: `nix/termuxpkgs/default.nix` (no es parche del código de Nix; es
  una derivación propia de termuxpkgs). Diff original conservado en
  `docs/patches/nix2176-mktoolchain-exit.patch` y aplicado en `v0.4.0-m22-rc3`.
- Problema: con Nix 2.36 un builder `bash -c '...; coreutils'` puede recibir
  `SIGKILL` tras el EOF prematuro de stdout/stderr que coreutils cierra en su
  `atexit` (`NixOS/nix#2176`), observado en `termuxpkgs-sysroot`,
  `resource-dir` y `cc-wrapper` bajo carga (AVD/TCG).
- Corrección: añade un `exit $?` final (builtin de bash) para que bash no se
  reemplace por coreutils como último proceso y el estado de salida se
  conserve; no cambia el contrato ni los paths de entrada de la derivación
  más allá del hash del builder, por lo que se requiere snapshot/bootstrap
  nuevos (rc3). Test estático en `tests/test_termuxpkgs.py`.
- Verificación: gates rc3 sin wrapper de reintentos (`ALLOW_NIX2176_RETRY=1`
  solo para diagnóstico explícito; los reintentos ya no se activan por
  defecto).
