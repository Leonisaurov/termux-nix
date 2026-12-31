# Cualificación física AArch64 — Workstream A bootstrap usr-n (2026-12-28)

Dispositivo: Samsung SM-G781U `ANON-DEVICE-01`, Android 13 (SDK 33), arm64-v8a
(aarch64), 4 KiB, Seccomp 2, SELinux enforcing, Termux
`0.119.0-beta.3` (APK de investigación con puente `tx`).

Autorización explícita del propietario para fresh install con
`pm clear com.termux`. Rama
`fix/audit-bootstrap-integrity-recovery` (PR #5 abierto, sin merge ni
publicación). Artefacto y scripts corresponden al commit
`d416391206b83eef759bac04d593a453250a3be8`; `f946d63` añade tests, contrato
y esta evidencia sin modificar los scripts ni el artefacto candidato.

## Artefacto candidato

- Workflow `candidate-bootstrap` run `52254340776` (success, 2026-12-28).
- `bootstrap-aarch64.tar.gz` sha256
  `8aaa2fc30d4bc17daa2ceb466b518fff0e7f5b03c2e940bc8db3c5fb218703b4`
  (72 279 145 B).
- Manifiesto `bootstrap-aarch64.tar.gz.json` sha256
  `42e9253bee6d5db75c374d2c5c73b58f4f8c3e985a132b321f94eab68cadfe94`
  y firma `.json.sig` sha256
  `670ddd828ec0c1d5340785ae78c4b7edb086bd2b80effe2112a3828ce07ea439`.
- `release_version=v0.4.2-m22-23-gd416391`, `schema_version=1`,
  `uncompressed_size=282603520`, `termux-nix=875.d416391206b8`.
- Scripts transferidos y verificados por sha256:
  `termux-nix-bootstrap` `358549d4ce5194f4e1cda87400680a53ca3286ae906ade0d02c232a55604db0f`;
  `nix-bootstrap-init`
  `1aed4c3119a7fba52c829ffe76fb25552ab0890565e32943aa898730c3643ba5`.

## Secuencia ejecutada

1. `pm clear com.termux` (autorizado), apertura de `TermuxActivity`, puente
   `tx` activo; prefijo limpio sin `nix`.
2. Prerrequisitos con `pkg install -y openssl-tool python libsqlite curl`
   (`Python 3.14.11`).
3. Transferencia por HTTP local con `adb reverse` y `sha256sum -c SHA256SUMS`
   OK para artefacto, manifiesto, firma, `.sha256` y scripts.
4. `termux-nix-bootstrap prepare --artifact ... --manifest ... --sha256
   8aaa2fc3... --dest $PREFIX-n` → rc=0; firma de producción verificada,
   manifiesto schema 1 válido, frescura `initial`.
5. `termux-nix-bootstrap install --swap --yes --dest $PREFIX-n` → rc=0;
   `bash-ok`, `nix (Nix) 2.36.0`, perfil por defecto enlazado y prefijo
   anterior conservado en `$PREFIX-n`.
6. `python3 qualify-profile.py --mode bootstrap --arch aarch64 --prefix
   $PREFIX --home $HOME/qual-home-a --seeds-file system-seeds.txt
   --strict-catalog` → **QUALIFY OK: 17 comprobaciones**; perfil bootstrap de
   106 semillas + 3 propios (109 elementos), 2928 paquetes coherentes
   flake↔catálogo, auditorías fish/bc/flex/libarchive/libsodium, Vim eval,
   ciclo de vida `nix profile add/remove/readd` idempotente.
7. Manifiesto manipulado (cambio de `release_version`): sin firma → rc=1,
   `falta la firma del manifiesto`; con firma original copiada → rc=1,
   `la firma del manifiesto NO es válida`; `$PREFIX-bad` no se creó.
8. `pkg install hello` → rc=0; `hello` → `Hello, world!`.
   `pkg upgrade` → rc=0 (`todo está ya en la versión del catálogo`).
   `pkg rollback` → rc=0, perfil 110→109 elementos, `hello` ausente
   (rc=127); `pkg install hello` → rc=0 y `hello` de nuevo OK.
   Identidad `hello` en store
   `f5yblrg454rdwys7317vvjp0yj1kklxl-termux-hello-2.12.3-1-aarch64`,
   coincidente con `nix eval termux#packages.aarch64-android.hello.outPath`.
9. Rollback/restore del bootstrap con marcadores: se crearon marcadores en
   `$HOME`, `$HOME/.config/termux-nix-test` y `$PREFIX/etc`. `rollback --yes`
   → rc=0; prefijo activo sin `nix` y marcador del prefijo conservado en
   `$PREFIX-n`; `install --swap --yes --dest $PREFIX-n` → rc=0; prefijo
   candidato activo de nuevo con los tres marcadores intactos, `nix
   2.36.0`, `hello` y `fish 4.10.0` funcionales.
10. Reinicio de sesión (`am force-stop com.termux` + reapertura): `tx` vivo;
    persisten `nix`, `hello`, `fish`, gestor Nix, perfil de 110 elementos
    (`sha256 c4639f293d9137bd6405068fdc856fe160d895640a5ecfb6876f6b44888014ca`),
    activación (5131 entradas), procedencia de producción y marcadores.
11. Limpieza: temporales de cualificación, artefacto transferido y marcadores
    retirados del teléfono; se conserva `$HOME/termux-nix-bootstrap`
    (sha256 `358549d4...db0f`). Servidor HTTP local y `adb reverse` retirados.
    El dispositivo queda con el candidato activo y el prefijo base anterior en
    `$PREFIX-n`.

## Resultados

Todos los pasos anteriores terminaron con los códigos indicados y salidas en
los logs de este directorio. La evidencia estructurada está en
`summary.json`; el reporte de la cualificación de perfil está en
`qual-report.json` y los logs de preparación, instalación, transferencia,
`pkg`, rechazo de manifiesto, rollback/restore y reinicio de sesión en los
ficheros `.log`/`.txt` adjuntos.

## Límites

- Las rutas sintéticas adicionales (fallo de swap, señales, restauración
  fallida, espacio insuficiente, gzip corrupto, límites de symlinks) siguen
  cubiertas por la suite unitaria/CI y no se repitieron en el teléfono.
- Observación no funcional: el campo `artifact_sha256` del fichero de
  transacción guarda el sha256 del manifiesto copiado (`bootstrap-artifact.json`);
  el journal del swap y la procedencia guardan el sha256 correcto del
  artefacto. No afectó a prepare/install/rollback/restore ni a la revalidación
  de procedencia.
- Nada se publicó ni se fusionó; `v0.4.2-m22`, Releases, Pages, assets y tags
  de cache permanecen intactos.
