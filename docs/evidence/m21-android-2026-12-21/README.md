# M21 — validación Android en AVD (2026-12-21)

Validación funcional en emulador Android x86_64 4 KiB dentro de GitHub
Actions (`android-emulator.yml`), sin teléfono ni DroidLoom/Termux Runtime.
El teléfono físico aarch64 (B6) sigue pendiente para SELinux/seccomp reales.

## repofull — run `50739866518` (success, operador `7cd5fe3`)

Los 5 flujos por fuente en Termux terminaron con `FAILS=0`, resolviendo
catálogo firmado, `pkg install`, binario materializado y ejecución:

- `termux-x11#xeyes`
- `termux-root#btop` (arranca y responde que exige root por diseño)
- `termux-glibc#glibc` (gencat enlazado contra glibc + coexistencia Bionic)
- `termux-tur-on-device#nqp` (dep cruzada `termux-tur/moarvm`)
- `termux-tur-hacking#aircrack-ng` (deps cruzadas root + tur)

Log: `repofull-50739866518.log`.

## m21migration — run `50743837558` (success, operador `2cebfcc`)

Migración real M20 (`v0.2.2-m20`) → M21 por el canal distribuido en el
AVD, instalando el bootstrap M20 firmado y actualizando el gestor desde
Pages sin copiar el checkout:

- `pkg update` + `pkg upgrade termux-nix` traen el gestor M21 con
  `pkg repo`.
- Cada fuente habilita catálogo y flake nativo firmados; `termux-x11` y
  `termux-root` registran `flake-registry.json`, substituter permanente en
  `nix.conf`, y pasan `nix search`/`nix build` nativos sin `pkg`.
- `termux-glibc#glibc` ejecuta un binario glibc real con coexistencia
  Bionic; `upgrade`, `remove` por selector y rollback del perfil pasan.
- Resultado final: `FAILS=0`.

El primer intento (`50739870697`, operador `7cd5fe3`) falló con
`FAILS=4`: Pages servía en `x86_64` el flake de `aarch64` porque el asset
de `repo-pilots` no incluía arquitectura. Corregido en `2cebfcc`
(`termux-<fuente>-<arch>-flake.tar.gz` en el Release, renombrado al
nombre del cliente por arquitectura en Pages); los 18 flakes publicados
se verificaron firma y coincidencia exacta con su catálogo.

Log: `m21migration-50743837558.log`.
