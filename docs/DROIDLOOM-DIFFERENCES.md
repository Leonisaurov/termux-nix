# DroidLoom frente a un Android físico

DroidLoom es un emulador AOSP x86_64 (Android 17, API 37) disponible en este
host. Sus resultados son **nivel 3** de `TESTING.md`: Android real de verdad,
pero no un teléfono. Este documento fija qué no se puede concluir de él.

## Lo que sí ejercita

- Rutas y permisos del sistema Android: `/data/data/com.termux` como symlink,
  data dir de la app, `/sdcard` restringido por scoped storage.
- Execución de binarios Bionic con `interp` `/system/bin/linker64`.
- La app Termux real (UI, sesiones, entrada por `input`, captura por display
  virtual).
- El kernel Android y sus syscalls base.

## Diferencias que importan al producto

| Tema | DroidLoom | Android físico (Termux) |
| --- | --- | --- |
| SELinux | **Deshabilitado** en este AOSP (`getenforce` no existe) | Enforcing; la política de Termux deniega operaciones en app data |
| Hardlinks (`link(2)`) | **Funcionan** (confirmado en `$PREFIX/tmp`) | **Se asume denegado** por SELinux en app data (corrección del usuario, 2026-12-07). Nix funciona sin ellos: `auto-optimise-store = false` |
| User namespaces | `unshare(CLONE_NEWUSER\|CLONE_NEWNS)` OK en contexto de app targetSdk 28; `unshare -Ur` falla por `/proc/self/uid_map: Read-only filesystem` | Suele denegarse en contexto de app; se sondea en runtime y el sandbox de Nix queda desactivado por defecto (ADR-0005) |
| Permisos / identidad | Emulador con build de producción; `adb root` no disponible; `run-as` falla (`setegid(AID_PACKAGE_INFO): Operation not permitted`) | App data con dueño `u0_aNNN`; sin root no se lee desde fuera; el runtime de laboratorio corre como root y por eso difiere |
| W^X | No ejercitado | Restricciones de exec de la app y de `seccomp` del vendor |
| Espacio / OOM killer | Disco y RAM del host | Límites reales de la app, killer del sistema, almacenamiento compartido |
| Binder / `getprop` | Emulador | Vendor y HAL propios; algunas propiedades faltan o difieren |
| Captura / UI | Display virtual obligatorio (el display 0 es FLAG_SECURE) | Igual en concepto, distinta latencia |
| Arquitectura | Solo x86_64 | aarch64 es la mayoría real: la matriz base M13/m18 se validó en teléfono físico aarch64 SM-G781U (2026-12-18, `FAILS=0`, log `$HOME/m18-validate/validate-clean.log`); M15/S2-zlib P1/16 KiB en teléfono siguen pendientes. DroidLoom no emula aarch64. |

## Regla

Una prueba en DroidLoom no cierra un riesgo que depende de SELinux,
hardlinks, namespaces o espacio real: se marca como nivel 3 y se documenta la
diferencia. No se modifica el entorno para ocultar una incompatibilidad
(AGENTS.md); si algo falla por SELinux se prueba con la política real, no
deshabilitándola.
