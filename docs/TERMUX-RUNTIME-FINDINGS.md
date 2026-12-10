# Hallazgos sobre Termux Runtime (banco de pruebas)

Regla del proyecto: Termux Runtime no se modifica para hacer pasar pruebas. Si
aparece un defecto genuino se documenta aquí: comportamiento observado,
comportamiento esperado en Android real, diferencia, caso mínimo reproducible y
una posible solución independiente del proyecto Nix. No se aplica sin
autorización.

## TR-001: `termux-runtime install --arch aarch64` precarga un `libuidshim.so` del host (x86_64)

- Observado (2026-12-07, Termux Runtime 0.1.0, env `nix-port-aarch64`):
  `termux-runtime install --arch aarch64 --env ... <pkg>` (o `apt-get` con el
  shim) falla con:
  `CANNOT LINK EXECUTABLE "apt-get": ".../libuidshim.so" has unexpected e_machine: 62 (EM_X86_64)`.
- Causa: `libuidshim.so` copiado a `$PREFIX/lib` del guest es el del host
  (`file` → x86-64), mientras `libbionic-compat.so` sí es aarch64. El runtime
  tiene variantes por arquitectura en `src/libuidshim-<arch>.so`, pero la
  instalación del entorno usa la del host.
- Android real: no aplica; la app Termux es aarch64 y no necesita shims.
- Diferencia: el entorno de pruebas no representa la arquitectura del guest en
  esa librería.
- Caso mínimo: crear env aarch64 y ejecutar cualquier `apt-get` con
  `LD_PRELOAD=$PREFIX/lib/libuidshim.so`.
- Solución independiente propuesta: instalar la variante
  `libuidshim-$TARGET_ARCH.so` según `TARGET_ARCH` (como ya se hace con
  `libbionic-compat`).
- Workaround usado en el laboratorio (sin tocar el runtime): copiar
  `libuidshim-aarch64.so` al env como `libuidshim.so`.

## TR-002: el backend `ns` ejecuta como root dentro del namespace

- Observado: `id` → `uid=0(root)` en el entorno x86_64 `ns`.
- Efecto en pruebas: tests que comprueban permisos (`[[ ! -w storePath ]]`,
  `read-only-store`, `repair`) fallan aunque el código sea correcto; en Android
  Termux corre como uid de app.
- Consecuencia: las pruebas en este backend no validan semántica de permisos.
  No se corrige el runtime; se clasifican los resultados y se valida en
  dispositivo real.

## TR-003: `/data/data/com.termux` es un symlink

- Observado: en el rootfs del env, `/data/data/com.termux -> ../com.termux`.
- Efecto: Nix rechaza el store si hay symlinks en sus padres; hace falta
  `allow-symlinked-store = true` (también probable en Android real, donde
  `/data/data` suele apuntar a `/data/user/0`).

## TR-005: el prefijo real del guest es `/data/com.termux`, no `/data/data/com.termux`

- Observado: `$PREFIX` se imprime como `/data/data/com.termux/files/usr`, pero
  `/data/data/com.termux` es un symlink a `../com.termux`. El toolchain de
  termux-packages hornea RUNPATH como
  `/data/com.termux/files/usr/bin/../../usr/lib` (ruta canónica).
- Android real: `/data/data` suele ser symlink a `/data/user/0`; el RUNPATH
  horneado por el mismo toolchain sería otro. La ruta lógica `/data/data/...`
  es la estable.
- Efecto: en el laboratorio un RUNPATH `/data/com.termux/...` funciona; en un
  dispositivo real esa ruta no existe. Para validar RUNPATH hay que comparar
  contra el prefijo lógico y no dar por bueno el valor canónico del runtime.
- Caso mínimo: construir cualquier paquete con `-Wl,-rpath=$PREFIX/lib` y
  leer con `readelf -d`.
- No se modifica el runtime; se documenta y se valida en dispositivo.

## TR-006: el backend `ns` no permite anidar user namespaces aunque Android sí

- Observado: `unshare(CLONE_NEWUSER|CLONE_NEWNS)` → EPERM dentro del backend
  `ns` (ya se está dentro de un user namespace del runtime).
- Android real (Droidloom, app targetSdk 28, SELinux Disabled): una app puede
  `unshare(CLONE_NEWUSER|CLONE_NEWNS)`, mapear uid/gid y crear el mount
  namespace. Fuente: `dev/android-probe` y `ANDROID-CONSTRAINTS.md`.
- Diferencia: el resultado del laboratorio es más pesimista que el dispositivo.
  El sandbox de Nix podría funcionar en Android aunque falle en Termux Runtime.
- Caso mínimo: compilar `userns-test.c` y ejecutarlo en ambos.
- Solución independiente propuesta: permitir userns anidado en el backend `ns`
  si el kernel lo permite, o documentar que la sonda de sandbox debe hacerse en
  proot/dispositivo.

## TR-004: sin user namespaces anidados

- Observado: `unshare(CLONE_NEWUSER|CLONE_NEWNS)` → EPERM dentro del backend
  `ns` (ya se está en un userns).
- Efecto: el sandbox de Nix no se puede probar aquí. En Android real también
  se espera restringido; pendiente de evidencia en dispositivo.

## TR-007: `/system` vive dentro del prefijo, así que reemplazar `usr/` rompe el runtime

- Observado (2026-12-10, env `recipe-test`): `/system` es un enlace a
  `data/com.termux/files/usr/opt/aosp` (dentro del prefijo). Al intercambiar
  `usr` por un prefijo que no contiene `opt/aosp`, los binarios Termux dejan de
  arrancar: `CANNOT LINK EXECUTABLE ...: library "libbionic-compat.so" not found`
  o `required file not found`.
- Además, `/system/bin/linker64` y los shims `libbionic-compat.so` /
  `libuidshim.so` son parte del prefijo base, no paquetes del catálogo.
- Android real: `/system` es independiente del prefijo de la app; no aplica.
- Consecuencia: un swap `usr`↔`usr-n` en Termux Runtime solo funciona si el
  prefijo nuevo contiene una copia de `opt/aosp` y de los shims. Es un
  workaround del banco de pruebas (`dev/bootstrap-e2e.sh`), no del producto.
- Caso mínimo: extraer un prefijo sin `opt/aosp`, intercambiarlo y ejecutar
  cualquier binario Termux.
- No se modifica el runtime; en DroidLoom/Android real el E2E no necesita el
  workaround.
