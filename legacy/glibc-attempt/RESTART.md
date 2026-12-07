# RESTART / Handoff — estado al detener la sesión

Fecha: 2026-12-07. El usuario pidió detener todo y documentar el estado como
«mal hecho» para reiniciar en una próxima sesión. Esto es un parte honesto:
lo verificado, lo no verificado y lo que hay que rehacer o decidir.

## TL;DR

- El repo existe y está publicado: https://github.com/Leonisaurov/termux-nix
  (público). Los últimos cambios de esta sesión están **commiteados**.
- Lo único realmente **verificado** con salida de comandos: el smoke test de
  x86_64 dentro de termux-runtime emulado (`13 passed, 0 failed`) y, antes de
  la reestructuración, aarch64 (setup/verify/switch/pkg install).
- **Después de la reestructuración aarch64 NO se ha vuelto a probar.**
- Nix «nativo» en un teléfono real exige `/nix` en la raíz, y sin root Android
  no lo permite: sin root no hay Nix nativo (solo proot/custom-prefix). Esto
  es un límite del objetivo, no un bug que se pueda parchear.
- No se ha probado en hardware real (ni tablet ni teléfono).

## Qué hay ahora en el repo

```
install.sh                 instalador para Termux real (--check/--switch/--apt/--restore/--reset/--su)
bin/termux-nix             frontend dentro de Termux (install/remove/list/search/upgrade/manager/doctor/pkg)
share/pkg                  shim de pkg (despacha a Nix o a pkg.apt)
share/apt-shim             shim de apt/apt-get (pass-through o bloqueo con pistas)
share/apt-env.sh           reañade shims Bionic/uid para APT SOLO si id -u = 0 (emulación)
share/profile.d-termux-nix.sh  PATH, CA, wrappers nix y unset LD_PRELOAD en modo nix
share/nix.conf             flakes, sandbox=false, filter-syscalls=false, build-users-group vacío
lib/nix-release.sh         Nix 2.36.0 fijado + URL/sha256 x86_64 y aarch64
dev/termux-runtime-harness harness SOLO desarrollo (setup/push/run/shell/env/doctor)
dev/smoke.sh               flujo automatizado contra el Termux emulado
docs/ARCHITECTURE.md       diseño y problemas resueltos
docs/TESTING.md            matriz de pruebas (DESACTUALIZADO tras la reestructuración)
README.md                  uso en dispositivo real primero, desarrollo después
.github/workflows/lint.yml  bash -n + shellcheck (verde en el último push)
```

## Qué está verificado (y con qué)

- x86_64, backend `ns` (nativo) dentro de termux-runtime:
  `dev/smoke.sh --arch x86_64` → `13 passed, 0 failed`, cubriendo
  install.sh --switch, `nix --version/eval/build/run hello`, `pkg install`,
  ejecución de `rg`, `pkg list`, apt bloqueado, escape hatch, `pkg uninstall`,
  `install.sh --apt` y apt funcionando de nuevo.
- aarch64, PRoot+QEMU (antes de la reestructuración): setup, verify
  (version/eval/build/run hello/flakes), switch, `pkg install hello`,
  apt bloqueado y vuelta a apt.
- Lint CI en GitHub: verde.

## Qué está mal hecho / abierto (para rehacer o decidir)

1. **aarch64 sin re-verificar** tras mover `guest/` → `bin/` + `share/` y
   separar `dev/`. El smoke aarch64 con la estructura nueva no se ejecutó.
2. **`docs/TESTING.md` está desactualizado** (habla de la estructura vieja).
3. **Objetivo «nativo sin root»**: no es alcanzable con los binarios oficiales
   de Nix (`/nix/store` hardcodeado; `/` es read-only en Android). Decidir:
   - (a) solo con root/su (lo que hace `install.sh --su`), o
   - (b) proot al estilo nix-on-droid (no «nativo»), o
   - (c) Nix con store prefijado en `$PREFIX/nix` (build propio, WIP en otros
     proyectos, no soportado upstream).
   La sesión se construyó para (a).
4. **Fidelidad de emulación vs realidad**: termux-runtime emula un Termux
   donde `/` es escribible y el usuario es root. En un teléfono real eso no
   ocurre. `install.sh --check` está pensado para diagnosticar el caso real,
   pero **nunca se ha ejecutado en un teléfono**.
5. **LD_PRELOAD**: en modo nix la sesión hace `unset LD_PRELOAD` (los binarios
   Nix son glibc y el preload Bionic los rompe: `libc.so: invalid ELF header`).
   Es un compromiso: desactiva termux-exec en esa sesión. Nadie lo ha validado
   en un dispositivo real.
6. **Shims en `$PREFIX/bin`**: un `pkg upgrade` de termux-tools puede
   sobrescribirlos; hay que re-ejecutar `install.sh --switch`.
7. **`install.sh --su`**: no probado con su/Magisk real ni con SELinux; la
   creación de `/nix` como root puede quedar bloqueada por contexto SELinux.
8. **Deps del instalador**: asume `curl tar xz sha256sum` presentes en Termux
   base; solo se comprobó en el rootfs emulado.
9. **Repositorio público**: ya hay commits publicados; si se quiere «empezar de
   cero», decidir si se reescribe la historia o se continúa.
10. **No se tocó termux-runtime** (ni un archivo en
    `/home/leonisauro/Develop/C/proot-termux`): no hay nada que revertir ahí.

## Cómo retomar

```sh
cd /home/leonisauro/Develop/Termux/Nix
git log --oneline -5

# desarrollo/pruebas en Linux (termux-runtime emula Termux):
dev/termux-runtime-harness setup --arch x86_64
dev/smoke.sh --arch x86_64
dev/smoke.sh --arch aarch64      # PENDIENTE: nunca ejecutado con la estructura nueva

# dispositivo real (Termux):
./install.sh --check
./install.sh --su               # solo si hay root y /nix no existe
./install.sh --switch
```

Entornos de prueba ya existentes en `~/.termux-runtime`:
`termux-nix` (x86_64 y aarch64, con Nix instalado) y `smoke-termux-nix`
(x86_64). Para empezar limpio: `dev/termux-runtime-harness env delete
smoke-termux-nix --arch x86_64` (o `--reset` desde install.sh dentro del
entorno).
