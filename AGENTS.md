# AGENTS.md — Nix for Termux

## Misión

Portar **Nix** de forma verdaderamente nativa a **Termux oficial sobre
Android** (Bionic), con un Nix store dentro de rutas escribibles de Termux, y
construir el ecosistema necesario para que Nix administre paquetes nativos de
Termux y pueda sustituir a APT como gestor del sistema.

No estamos adaptando Termux para ejecutar una distribución de Nix: adaptamos
Nix para que sea el gestor de paquetes nativo de Termux.

## Restricciones duras (no negociables)

1. Plataforma objetivo: Termux oficial en Android.
2. Nix y sus dependencias portados a Android/Bionic.
3. Los paquetes del catálogo principal deben ser compatibles con Termux.
4. Nada de glibc como sustituto de Bionic.
5. Nada de PRoot, chroot, QEMU, Docker, VM ni otra distro GNU/Linux como
   dependencia del producto final en un teléfono real.
6. Sin root, sin tocar SELinux, bootloader ni particiones.
7. Sin sustituir la app oficial de Termux.
8. Nada de wrappers de APT/DPKG presentados como port de Nix.
9. Nada de usar nixpkgs GNU/Linux como sustituto del ecosistema Termux.
10. No alterar Termux Runtime para dar capacidades que Android no tendría.
11. Los artefactos de usuario deben funcionar sin Termux Runtime.
12. Éxito = comportamiento verificado, no compilación ni `nix --version`.

Termux Runtime es el laboratorio; Android real es el destino. Una prueba en
Termux Runtime no equivale a una prueba en dispositivo.

## Estado del repo

- El intento anterior (Nix glibc + `/nix` con root o proot) está **descartado**
  como producto. Ver `RESEARCH.md` §2 para la auditoría.
- Se conservan el harness de Termux Runtime (`dev/`) y los *pitfalls*
  documentados, adaptados al nuevo producto.
- Versión de Nix seleccionada: **2.36.0** (Meson). Store decidido:
  `$PREFIX/nix/store` (ADR-0003).
- Los builds lentos se hacen en GitHub Actions (`build.yml`); en local solo
  pruebas rápidas.

## Reglas para agentes

- Al empezar una sesión nueva, lee `HANDOFF.md`: contiene el estado, lo que no
  hay que repetir y el siguiente hito con criterios de aceptación.

- Documenta en `PROGRESS.md` cada sesión: objetivo, comandos, salida, fallos,
  causa raíz, limitaciones y siguiente paso.
- No declares un hito `validado` sin salida de comando y, si es visual o de
  comportamiento en dispositivo, sin captura o log del dispositivo.
- Distingue siempre: planificado / implementado / compilado / probado en
  Termux Runtime / validado en Android real.
- No apliques un parche sin entender y documentar el problema que resuelve
  (`docs/PATCHES.md` o comentario en el parche).
- No uses binarios precompilados de GNU/Linux en el producto.
- No modifiques `termux-runtime` para hacer pasar una prueba; si encuentras un
  defecto, documenta caso mínimo, diferencia con Android real y propuesta
  independiente.
- Commits con historia preservada: nunca reescribas el historial del usuario.
- Consulta `RESEARCH.md`, `PLAN.md` y `docs/adr/` antes de reabrir decisiones.
- **No asumir hardlinks en Termux.** SELinux deniega `link(2)` en app data
  (corrección del usuario 2026-12-07; ver `docs/ANDROID-CONSTRAINTS.md`). Nix
  funciona sin ellos: `auto-optimise-store = false`, `nix-store --optimise`
  no soportado. Cualquier diseño que necesite hardlinks debe declararlo.
- **No ejecutar builds lentos en local** (QEMU/Docker): van a GitHub Actions
  (`build.yml`). En local solo pruebas rápidas.
- **Alcance de plataformas** (decisión del usuario 2026-12-13, M11): teléfono
  físico aarch64 conectado por ADB y validación en dispositivo real son
  **prioritarios** y están autorizados; el fallo en el teléfono (`Bad system
  call` en `termux-nix`) es el bug principal a corregir. Termux Runtime y
  DroidLoom complementan, nunca sustituyen, la validación física. El teléfono
  es personal: sin `pm clear`, sin desinstalar Termux, sin root/SELinux/
  seccomp tocados; operaciones reversibles con staging y respaldo del prefijo
  anterior. **Releases sí está en alcance** y es prioritario: lo que deba
  consumirse de forma coherente se publica ahí.
- **El teléfono se comparte** (corrección del usuario 2026-12-14, M11): el
  usuario lo usa mientras se prueba y **lo desconecta a propósito**; no es un
  fallo de USB. Diseñar cada prueba en el dispositivo para ser **reanudable y
  agrupada** (una transacción con varios paquetes mejor que una por paquete),
  ejecutarla con `setsid` y log en disco, y no asumir que el dispositivo
  seguirá conectado al terminar. Al desbloquear DroidLoom/emuladores en CI se
  prefiere esa vía para lo que no dependa de SELinux del teléfono.
- **Toda validación va por CI con emuladores** (decisión del usuario
  2026-12-14, M11): no usar DroidLoom ni Termux Runtime para validar. La
  matriz funcional se ejecuta en un AVD Android (x86_64) dentro de GitHub
  Actions, con Termux instalado y el bootstrap de Nix; los resultados y logs
  se publican como artefactos del run. El teléfono físico sigue siendo la
  referencia para SELinux/seccomp reales, pero no el laboratorio por defecto.

## Lecciones M22 — eficiencia y prerrequisitos de campañas CI (2026-12-24)

- Antes de lanzar una campaña CI costosa (AVD/MicroVM/TCG), validar en local
  o con un smoke mínimo: capacidad del rootfs (no 3072 MB para el P0
  completo), disponibilidad de PTY (`--pty`) y stdin no interactivo
  (`</dev/null` en comandos que leen stdin, p. ej. `gencat`), herramientas,
  red, pins/locks de snapshots y coherencia `flake.nix`↔`flake.lock` y
  configuración.
- Tras un fallo, identificar la causa raíz y reintentar solo el gate afectado
  (`skip_avd=true`, filtros de workflow, etc.); tras dos fallos por la misma
  causa, cambiar de enfoque o documentar el bloqueo. Nunca relanzar la matriz
  completa "por si acaso".
- Evitar fan-out redundante de workflows y `gh run watch` masivo: usar un
  monitor en segundo plano de baja frecuencia (≥300 s) o un watch único, y
  respetar el rate limit de la API (5000/h del usuario).
- No reconstruir artefactos inmutables ni promover releases sin autorización;
  reutilizar evidencia verde y copiar bytes ya verificados.
