# ANDROID-CONSTRAINTS.md

Hechos sobre Android real que condicionan el port, con fuente. Se marcan como
`verificado en fuente` o `pendiente de dispositivo`.

## Ejecución de binarios

- Termux ejecuta programas **nativamente** en Android, sin emulación ni
  contenedor, enlazados contra Bionic (`/system/lib[64]`). Proot/QEMU/chroot
  son opcionales, no el modelo de Termux.
  Fuente: Termux wiki, "Termux execution environment"
  (github.com/termux/termux-packages/wiki/Termux-execution-environment).
- Consecuencia: nuestro producto debe ser ELF Bionic con
  `PT_INTERP=/system/bin/linker64`. Verificado en nuestro PoC.

## W^X y ejecución desde app data

- Android 10 (target SDK 29) prohíbe `execve()` sobre archivos en el home
  escribible de la app (política W^X). Termux evita la restricción porque no
  apunta a API 29; por eso se distribuye fuera de Play Store.
  Fuentes: Termux wiki "Termux and Android 10"; termux/termux-app#1072.
- Consecuencia: Nix podrá ejecutar binarios desde `$PREFIX`/store mientras la
  app Termux mantenga su target SDK actual. Es un riesgo externo que hay que
  documentar y probar en dispositivo, no algo que nuestro port controle.
- Algunos dispositivos restringen `execve()` incluso con SDK <= 28; en esos
  casos Termux no funciona en absoluto (no es específico de Nix).

## User namespaces y sandbox

- Android no garantiza user namespaces sin privilegios: hay dispositivos con
  el kernel configurado para deshabilitarlos y otros donde la política de
  seccomp/SELinux los bloquea (`unshare --user` → EPERM).
  Fuentes: termux-packages#2916; discusión deepseek-harness#136;
  nix-on-droid#252 y blog.msdqn.dev/post/nix-on-android (sandbox de Nix solo
  con kernel propio con `CONFIG_USER_NS`; nix-on-droid usa `sandbox = false`).
- Consecuencia: la decisión de sandbox debe ser **detección en runtime**,
  nunca asumida. `sandbox = false` por defecto hasta probar en el dispositivo
  (ADR-0005). Si funciona, se activa; si no, se documenta la falta de
  aislamiento.

## Rutas de datos de la app

- El directorio privado de Termux es `/data/data/com.termux` (o
  `/data/user/<id>/com.termux`). En Android < 11 `/data/user/0` era symlink a
  `/data/data`; en Android >= 11 `/data/data` se monta en `/data/user/0`.
  Puede haber componentes symlink según versión/dispositivo.
  Fuente: Termux wiki, "Termux file system layout".
- Consecuencia: `allow-symlinked-store = true` es seguro; el store no debe
  asumir un único spelling canónico. `$PREFIX` lógico se mantiene estable.

## Almacenamiento

- La app data vive normalmente en ext4 o f2fs, con soporte de symlinks y
  atributos POSIX. Fuente: Termux wiki, mismo artículo.
- **Corrección (usuario, 2026-12-07): en Termux normal no se pueden crear
  hardlinks.** Aunque ext4/f2fs los soporta, SELinux del dominio de app
  (`untrusted_app`) deniega `link(2)` en el almacenamiento privado:
  `ln: failed to create hard link: Permission denied` / EACCES.
  Fuentes: r/termux "Creating hard links - permission denied"; dshdocs.com
  "EACCES on link()"; StackOverflow "Is Android M not allowing hard links?".
  La afirmación original se basaba en el wiki de layout del sistema de
  archivos, que describe el sistema de archivos, no la política SELinux.
- Consecuencia: Nix **no puede usar hardlinks** en el producto:
  `auto-optimise-store` debe quedar en `false` (default) y
  `nix-store --optimise` no es una función soportada en Termux. El único uso
  de hardlinks en Nix 2.36 es `optimise-store.cc` (deduplicación opcional), no
  el store normal, perfiles ni GC, así que no bloquea el port. El test
  funcional `optimise-store` debe esperarse fallido/saltado en dispositivo.
- El espacio disponible lo limita la partición de datos del usuario, no un
  sandbox.

## Páginas de 16 KiB (Android 15+)

- Android 15 admite dispositivos con páginas de 16 KiB; Google Play exige que
  las apps nativas de 64 bits estén alineadas a 16 KiB. Termux ha reconstruido
  sus paquetes para ello (termux-packages#21688 cerrado).
  Fuente: termux/termux-packages#21688, termux/termux-app#4185.
- **La APK oficial de Termux v0.118.3 (y v0.119.0-beta.3) todavía no carga en
  16 KiB**: sus `libtermux.so`/`libtermux-bootstrap.so` tienen LOAD alineados a
  4 KiB y en el AVD API 35 `google_apis_ps16k` el linker falla con
  `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH` (medido en
  `50199932278`; seguimiento upstream termux/termux-app#5156). Es un límite
  de la APK, no de los binarios Nix del bootstrap (alineados a 16 KiB): la
  validación 16 KiB del bootstrap se hace bajo `run-as` con el fallback de CI
  (B22), sin presentar el flujo normal de Termux como validado en 16 KiB.
- Medido: `libblake3` y `libgc` construidos con el toolchain de termux-packages
  tienen `LOAD ... Align 0x4000` (16 KiB). `scripts/validate-deb.sh` ahora
  falla si un ELF64 tiene algún LOAD con alineación menor.
- Consecuencia: cualquier artefacto nuestro debe salir del toolchain de
  termux-packages, no de un clang suelto con alineación por defecto de 4 KiB.

## Límites de procesos en Android 12+

- Android 12 introduce `PhantomProcessKiller` y un máximo global de ~32
  procesos hijos "fantasma" para apps en segundo plano; los procesos que
  consumen CPU pueden matarse. Fuente: docs de restricciones de Android 12.
- Consecuencia: los builds de Nix deben correr con Termux en primer plano y
  con paralelismo moderado (`-j`), no como servicio en background. Es una
  limitación de la plataforma, no del port.

## Longitud de paths y shebang

- `PATH_MAX` en `/data` medido en Droidloom: 4096.
- El shebang lo parsea el kernel con un buffer limitado históricamente a 256
  bytes (`BINPRM_BUF_SIZE`). En Droidloom (que usa el kernel del host, 7.3.6)
  se midió que funcionan shebangs de 4003+ bytes, pero eso refleja el kernel
  del host, no los kernels típicos de teléfonos Android (4.14–6.6). No se
  puede concluir que en un dispositivo real no haya límite.
- Con store dir de 41 chars, un shebang
  `#!/data/data/com.termux/files/usr/nix/store/<32>-<nombre>/bin/bash` mide
  84 + len(nombre). Con el límite clásico de 255, nombres de paquete >171
  chars romperían. Los imports S1 conservan shebangs hacia `$PREFIX`
  (~60 chars), así que el riesgo se concentra en paquetes construidos por Nix
  con nombres largos.
- Mitigación: nombres cortos, wrappers en vez de shebang largo, y validación
  en dispositivo. `MaxNameLen=211` de Nix está calculado para `/nix/store`
  (255 total), no para nuestro store.

## Mediciones en Droidloom (2026-12-08, Android API 37, x86_64)

Sonda propia `dev/android-probe` (APK targetSdk 28, app uid 10118,
`SELinux Disabled` en este emulador; el kernel es el del host 7.3.6):

| Comprobación | Resultado | Lectura |
| --- | --- | --- |
| `unshare(CLONE_NEWUSER\|CLONE_NEWNS)` | **OK** | la política seccomp de app de Android 37 no lo bloquea |
| `unshare(CLONE_NEWUSER)` + uid/gid map + `unshare(CLONE_NEWNS)` | **OK** | el sandbox de Nix podría funcionar si el kernel lo permite |
| exec de binario copiado a `files/` | **OK** | targetSdk 28 (como Termux) evita W^X |
| `link()` en `files/` | **OK** | pero SELinux está Disabled: **no** contradice la restricción de hardlinks en un dispositivo real con SELinux enforcing |
| `/proc/self/attr/current` | vacío | SELinux deshabilitado en el emulador |
| `PATH_MAX` | 4096 | |
| `getFilesDir()` | `/data/user/0/com.termux.nixprobe/files` | el path canónico de app es `/data/user/0/...`; `/data/data` es el alias montado |

Conclusión: el emulador desbloquea la duda de seccomp (unshare permitido) y de
W^X con targetSdk 28, pero **no** modela SELinux enforcing ni el kernel de un
teléfono. `sandbox` sigue siendo detección en runtime; en dispositivo con
SELinux enforcing los hardlinks se asumen denegados (corrección del usuario).

## Lo que sigue pendiente de dispositivo

- Permisos reales del uid de app sobre `$PREFIX/nix`.
- SELinux concreto del dispositivo.
- `unshare` disponible o no.
- Límite real de longitud de path/shebang.
- Comportamiento del zip de bootstrap en la app Termux.
- Espacio y rendimiento reales.

Nada de esto se puede cerrar con emulación; requiere el script de validación en
un teléfono.

## Latencia medida (SM-G781U, aarch64, Android 13)

| Operación | Tiempo |
| --- | --- |
| `nix --version`, `nix eval`, `nix store info` | < 1 s |
| `pkg update` (descarga + firma del catálogo) | 1 s |
| `pkg install` (primera activación del cierre, ~4.000 entradas) | 572 s |
| `pkg install` (delta) | 493-597 s |
| `pkg remove` | 515 s |
| GC real (`nix-collect-garbage -d`, 27 paths) | 1 s |
| `pkg upgrade` sin cambios | no-op inmediato |

El cuello es `nix-env -i` (reconstruye el entorno de usuario con ~4.000
enlaces) más el recorrido del journal en bash; no es el evaluador ni el store.
La compactación del journal (M11) evita que la latencia crezca con el uso pero
no la reduce. Es deuda de rendimiento conocida, no un fallo funcional.


## Medido en teléfono físico (2026-12-13, SM-G781U, Android 13, aarch64)

Termux custom con control externo (`tx`, skill `termux-bridge`), uid de app
`u0_a780`, contexto `u:r:untrusted_app_27:s0:c12,c259,c512,c768`, targetSdk
28, `Seccomp: 2` en `/proc/self/status`, SELinux **Enforcing**, kernel
`4.19.113` Samsung, página de **4 KiB**. Diferencias con la Termux oficial:

| Tema | Medido | Nota |
| --- | --- | --- |
| Gestor de paquetes | **pacman**, no APT/DPKG (`apt`, `dpkg` ausentes) | el bootstrap de coexistencia con APT no aplica; el prefijo se sustituye por el usr-n de Nix |
| Hardlinks (`link(2)`) | **EACCES** ("Permission denied") | confirma la restricción; `auto-optimise-store = false` |
| Symlinks | OK | |
| SQLite | OK | |
| `unshare` (NEWUSER/NEWNS) | **EINVAL / EPERM** | sandbox de Nix no disponible: `sandbox = false` |
| `getenforce` desde la app | "Permission denied" | el estado se lee con `adb shell getenforce` → `Enforcing` |
| Página | 4096 | el toolchain de termux-packages sigue alineando a 16 KiB; ambos válidos |

### Seccomp de app: syscalls que MATAN con SIGSYS

Bajo el filtro de app, varias syscalls **no devuelven ENOSYS**: el kernel mata
el proceso (`SECCOMP_RET_KILL_PROCESS`, señal 31). Medido con
`dev/device-syscall-probe.py` (cada sonda en un subproceso) y confirmado con
`strace -f`:

- Letales: `openat2` (437), `fchmodat2` (452), `clone3` (435), `open_tree`
  (428), `move_mount` (429), `landlock_create_ruleset`/`add_rule`/
  `restrict_self` (444-446), `epoll_pwait2` (441), `io_uring_setup` (425),
  `rseq` (293), `futex_waitv` (449).
- Degradan con error normal: `close_range` (436, ENOSYS), `statx`, `memfd_create`,
  `copy_file_range`, `membarrier`, `capget`, `renameat2`, `pidfd_open`.

Consecuencia de diseño: **no se puede sondear una syscall nueva esperando
ENOSYS**. Un binario que intenta `openat2` "por si el kernel lo soporta" muere
en Android aunque el kernel lo tenga. Es el fallo `Bad system call` de Nix
2.36 (parche 0007: no intentar `openat2`/`fchmodat2` en `__ANDROID__`).

Lo que esto implica para el catálogo: un paquete del catálogo (Rust/Go,
coreutils, tar…) podría usar alguna de las letales. Se comprobó `coreutils`
`cp`/`chmod`/`rm` y `tar` del cierre: ninguna de las letales apareció en
`strace`, y `close_range` degrada. La matriz de validación incluye ejecutar
las operaciones reales (instalar, ejecutar, borrar, GC) para detectarlo.

