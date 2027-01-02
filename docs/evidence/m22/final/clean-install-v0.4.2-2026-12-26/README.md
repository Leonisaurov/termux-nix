# Validación limpia focalizada en Android físico — bootstrap `v0.4.2-m22-rc1` (2026-12-26)

Dispositivo: Samsung SM-G781U `ANON-DEVICE-01`, Android 13 (SDK 33), arm64-v8a
(aarch64), 4 KiB, Seccomp 2, SELinux enforcing, Termux
`0.119.0-beta.3` (APK versionCode 1022, puente `tx`). `TERMUX_VERSION=0.119.0-beta.3`.

Objetivo: cualificar la instalación fresca del bootstrap aarch64 correctivo
`v0.4.2-m22-rc1` (mismos bytes que la estable promovida `v0.4.2-m22`) en
teléfono físico, sin repetir la campaña M22 completa. El autor autorizó
borrar la instalación anterior del teléfono (`pm clear com.termux`), con
precedente en sesiones 51/53.

## Artefacto instalado

- `bootstrap-aarch64.tar.gz` sha256
  `d253e93fde955f6b8dd4c6e59de099eca6701602ae9546f8f960593938ac4cbc`
  (112885152 B), manifest `bootstrap-aarch64.tar.gz.json` y firma Ed25519
  verificados por `termux-nix-bootstrap` (`sha256 f692db9d…`) al hacer
  `prepare` contra `keys/catalog-metadata.pub.pem`.
- Commit cualificado `5088563917c1ede8b7ed6cf00436c108faf3fb50`; provenance
  embarcada `termux-nix 852.5088563917c1`.

## Secuencia ejecutada

1. `pm clear com.termux` (autorizado) + abrir `TermuxActivity`; puente `tx`
   vivo de nuevo; bootstrap base de la APK en `$PREFIX`.
2. `pkg update` + `pkg install openssl-tool python libsqlite curl`
   (prerrequisitos; OpenSSL 4.1.1, Python 3.14.11).
3. `termux-nix-bootstrap prepare --artifact $HOME/bootstrap-aarch64.tar.gz
   --manifest $HOME/bootstrap-aarch64.tar.gz.json --sha256 d253e93f…` →
   rc=0; sha256, firma del manifiesto y sha256 del manifiesto verificados.
4. `termux-nix-bootstrap install --swap --yes` → rc=0 (`bash-ok`,
   `nix (Nix) 2.36.0`, perfil por defecto enlazado).
5. Primera operación real: `pkg update` y `pkg install hello` → rc=0;
   activación completa (5208 líneas de journal) y mantenimiento real de
   `termux-tools`/`coreutils`/`python`/`util-linux`/`less`/`termux-exec`/
   `mandoc`/`nano`; `hello` → `Hello, world!`.
6. `nix profile add termux#neovim` → rc=0 en 21 s (20 paths desde la caché
   firmada); mantenimiento `lua51` y `neovim` `ok`.
7. `nvim --version` → `NVIM v0.13.0` (LuaJIT 2.1.1795877850); arranque real
   headless sin variables de entorno manuales editando
   `$HOME/nvim-startup-test.txt` (`initial` → `nvim-ok`, rc=0); Lua/LPeg
   OK (`lua-ok`, `true`).

## Resultados exigidos

| Comprobación | Resultado | Evidencia |
|---|---|---|
| Helper instalado por bootstrap | PASS: `$PREFIX/nix/bin/termux-nix-maint-compat.py` y copia de estado sha256 `7af8df8a5776160a29f6bb02cfc3b5764b7cfa472f8d11ace2d7b20727ccc294`; `termux-nix-activate` `cf00c4b6…` | `helper-check.log`, `device-info.txt` |
| `dpkg --compare-versions` por fachada instalada | PASS: `0.119.0-beta.3 lt 0.119.0` → rc=1 sin salida/error; `0.118.0 lt 0.119.0` → rc=0; epoch/tilde OK; argumentos inválidos → rc=2 | `dpkg-facade.log` |
| Mantenimiento de instalación fresca sin error de compatibilidad | PASS: 10 eventos de mantenimiento `ok`, 0 `failed`/`failed-masked`, 0 coincidencias de `operación no soportada`/`compare-versions` en logs y `maintenance.log.tsv` sha256 `fa67fd64…` | `maintenance.log.tsv`, `maintenance-check.txt`, `maintenance.log` |
| `nix profile add termux#neovim` | PASS: rc=0, 20 paths, entrada de perfil activa `termux-neovim-0.13.0-1-aarch64` | `nix-profile-add-neovim.log` |
| `nvim --version` + arranque real | PASS: `NVIM v0.13.0`; edición headless y guardado verificados; LuaJIT/LPeg OK | `neovim-check.txt` |

## Límites

- No se repitió la campaña M22 completa ni la matriz AVD/MicroVM; esta
  evidencia cubre la validación limpia focalizada del bootstrap correctivo.
- El Termux del dispositivo es la APK de investigación con puente `tx` y
  bootstrap base basado en pacman; los prerrequisitos se instalaron con
  `pkg install` como en el flujo documentado. La instalación new se hizo
  desde ese prefijo base limpio.
- El teléfono queda con la instalación limpia de `v0.4.2-m22-rc1`, cuyos
  assets son byte a byte los de la estable `v0.4.2-m22`; sin GC ni limpieza
  manual de backups/generaciones.
