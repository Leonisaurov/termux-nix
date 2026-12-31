# Evidencia — migración de perfil legacy y candidato bootstrap (2026-12-27)

Rama `fix/bootstrap-catalog-derivation-parity` (no fusionada, sin publicar).
Commit final de código cualificado: `923f3da12f0158bf7821b6fa1b9c9bd95b6b0405`.
Dispositivo: SM-G781U `ANON-DEVICE-01`, aarch64, Android 13, Termux
`0.119.0-beta.3` (APK de investigación con puente `tx`).

## Migración del perfil legacy real (antes del borrado autorizado)

- Perfil legacy de 130 elementos migrado con `termux-nix migrate-profile`:
  125 elementos `termux-<aptName>` → 125 elementos canónicos de flake
  `packages.aarch64-android.<attr>`, 3 propios conservados y 2 ajenos
  preservados (`hello`, `neovim`).
- `rollback-check.txt`: `nix profile rollback` restaura el manifiesto previo;
  reaplicar la migración produce el perfil canónico; dry-run posterior informa
  perfil ya canónico; `add fish` repetido no cambia generación.
- Ficheros: `manifest.before.json`, `manifest.after.json`, `migrate-run.log`,
  `post-migration-check.txt`, `rollback-check.txt`,
  `candidate-verify.txt` (primer candidato), `fresh-*` (primera instalación
  limpia fallida antes de corregir semillas).

## Candidato final publicado solo como artefacto de CI

- Workflow `candidate-bootstrap` run `52067866535` (commit `923f3da`),
  success. `bootstrap-parity-qual` run `52067866618` success (x86_64, 17
  comprobaciones); `lint` run `52067866574` success.
- Hashes: `bootstrap-aarch64.tar.gz`
  `d5021a422bee0e2501361ae8aeabfdb76e954f5bee62417dad896bdbb8f17ef1`;
  `termux-nix-bootstrap`
  `f692db9d04bac24a04c87655cd0c783c1adef8efdafea6436c256f924ded09aa`.
- Snapshot aarch64 `ae2c5672adc83bbfb27067f363d4a7d96223e96e27047b11eb2f71e902a0436c`
  (generated `2026-12-27T06:19:57Z`), 2928 paquetes, 106 semillas + 3 propios,
  `provenance.catalogId=2aceed19cc475ff18dff06f8a3f43d08c6f2e367330cf9e736db4a617abe3f41`.
  Firmas Ed25519 y hashes verificados (`final-923f3da/candidate-verify.txt`).

## Cualificación física limpia final (`final-923f3da/`)

- `pm clear com.termux`, prerrequisitos, `prepare`/`install --swap --yes` rc=0
  (`prereqs.log`, `download.log`, `prepare.log`, `install.log`).
- `qual-bootstrap.log/json`: `QUALIFY OK: 17 comprobaciones
  (mode=bootstrap, arch=aarch64)`; perfil 106 semillas + 3 propios.
- `vim-check.txt`: Vim 9.2.1550 instala/ejecuta/edita y su cierre incluye
  `termux-libsodium-1.0.23-aarch64`.
- `pkg-install-neovim-hello.log`, `neovim-hello-check.txt`: Neovim 0.13.0 y
  `hello` instalados/ejecutados; identidad canónica y sin proveedores binarios
  duplicados.
- `pkg-upgrade.log`, `rollback-check.txt`: `pkg upgrade` no-op; `pkg rollback`
  revierte correctamente; se reinstalan `neovim hello bsdtar`.
- `final-packages-check.txt`: fish/bc/flex/libarchive/bsdtar/vim/neovim/hello/
  libsodium canónicos, ejecución real, `bsdtar` funciona, 0 symlinks de `bin`
  rotos, 0 intérpretes shebang ausentes, 0 proveedores binarios duplicados,
  133 elementos, generación `b5zwbjxbdnzjhcw9lsac0hk3k4nyr888-profile`,
  manifiesto `d60193be3e097aabf517a41afcfbb0356d6033638b3b1449e2471477aeeee7cf`.
- `session-restart-check.txt`: tras force-stop y reapertura de Termux
  persisten comandos, perfil, activación, configuración de Nix y registry.
- `final/` (renombrado `intermediate-d687f09/`) conserva la cualificación
  previa del candidato `d687f09`; el candidato final es `final-923f3da/`.
- Infraestructura temporal retirada: servidor HTTP local detenido, `adb
  reverse` eliminado y temporales de cualificación/pruebas borrados del
  dispositivo. Se conserva `$HOME/termux-nix-bootstrap` instalado por el
  procedimiento de usuario.

## Límites

- Nada se fusionó a `main` ni se publicó/promovió release; `v0.4.2-m22` y tags
  históricos intactos; los artefactos candidatos solo existen en CI y en esta
  evidencia local.
