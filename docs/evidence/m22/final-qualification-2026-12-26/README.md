# Cualificación final M22 en dispositivo físico (2026-12-26): ciclo de producción real completo

Objetivo: cerrar la brecha de la cualificación exact-hash ejecutando el ciclo
completo de producción **M21 → candidato M22 → verificación → smoke/operación
real de Nix y paquetes → idempotencia → rollback → `--restore`** sobre el
teléfono físico SM-G781U, con el árbol exacto de producción de `ccf5ee5`
(contenido en `bed489f`) y Nix real. Sin promover M22, sin tocar `pins/`, tags
ni releases.

**Resultado: PASS en todos los pasos del ciclo real de producción.**

**Conclusión: QUALIFIED FOR SEPARATE RELEASE DECISION.**

## Commits, árbol de producción y procedencia

- Rama `main`; `origin/main` == HEAD ==
  `bed489f344f800e89d22fdb13d1b59248305b4bc` en el momento de la ejecución.
- `bed489f` solo añade la evidencia de cualificación exact-hash sobre
  `ccf5ee5103ad0b187f7e7d08401d553b05a3ed61`; el árbol de scripts de
  producción es idéntico al de `ccf5ee5`.
- Staging: `git archive bed489f … scripts nix keys` →
  `/var/tmp/m22-final/tn-final-src.tar.gz`
  sha256 `d9b7afb8d871848566773967035a3b05f79fa2820ed7442c840c1844a2b0f4a9`,
  extraído en `$HOME/tn-final-src`; manifiesto de 230 ficheros verificado en el
  teléfono con `sha256sum -c --quiet` → `STAGE_MANIFEST_OK`
  (`staged-SHA256SUMS.txt`).
- Hashes de producción verificado en host y dispositivo:
  | Fichero | SHA-256 |
  |---|---|
  | `scripts/termux-nix` | `a3c9c2f3b7578792cde92178b7eb06c85c0c1dd15e84112b4a424f8cd1968516` |
  | `scripts/termux-nix-activate` | `352fcf64ce4eed82d3a5116e745de9dcb8af76d0be08f68dea862cee86365cc1` |
  | `scripts/termux-nix-maint-compat.py` | `060c257eb02c28c7734426e5f6b38f04e0ae8cb93ebf02ef29b235add4814466` |
  | `scripts/device-candidate-install.sh` | `c34c355a6bc38a4413292d26adbd3d25cf89e32843744fb283d0361d7d695a35` |
  | `scripts/tools-payload.py` | `7906b1e51201aaca04704a3d81e3e3ae19a130e026c9dc10f50f598c3437ad6c` |
  | `scripts/gen-flake.py` | `3703bb0974e6da0322b4a54360444e090d54cba05026d2db93be239ba4073bd8` |
  | `scripts/build-candidate-flake.py` | `eefb9bee977b2e76ae874be78a734f3dd7e54c38089bb8740bda6139c76f938b` |
- Artefactos oficiales de la release estable M21 `v0.3.0-m21`
  (`d1d9f824ea4c56f2227a29b3d15458b072034f9e`) descargados con `gh release
  download` y verificados en host y dispositivo:
  - `bootstrap-aarch64.tar.gz` sha256
    `d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12`
  - `bootstrap-aarch64.tar.gz.json` sha256
    `0c2af4398626a2ad0e2615b61ff45cbd44f69fbe16b7e196f92473e7b6c0ad4b`
  - firma `bootstrap-aarch64.tar.gz.json.sig` sha256
    `4585434a7121b7f94f6a64d3230d293d09a59c06069e78159c07e60580ddb7a8`
  - verificación `openssl pkeyutl -verify -pubin -inkey
    keys/catalog-metadata.pub.pem -rawin` → `Signature Verified Successfully`
  - `termux-nix-bootstrap` sha256
    `1056b161c619846cf5f1ee98cc49aaad6a31d9f96d09929017edab4063b7b5ca`

## Entorno físico

- Samsung SM-G781U `ANON-DEVICE-01` (`device-info.txt`), Android 13 (SDK 33),
  `arm64-v8a`, kernel `4.19.113-27223811`.
- Termux oficial `0.119.0-beta.3` (`versionCode=1022`), APK no reinstalado.
- `HOME=/data/data/com.termux/files/home`,
  `PREFIX=/data/data/com.termux/files/usr`.
- Nix 2.36.0, Python 3.14.11, OpenSSL 4.1.1.
- Transporte `tx` sobre `adb`; staging en `/data/local/tmp/m22-final` y luego
  copiado a `$HOME`.

## Línea base M21 limpia

Se conservó la captura previa al borrado (`pre-wipe-state.json`: perfil M21
`default-1-link` con residuos de candidatos anteriores). Con autorización para
operar dentro de datos de Termux, se ejecutó `pm clear com.termux`, se abrió
`TermuxActivity` (el puente `tx` revivió en el mismo APK) y se instalaron
`openssl-tool python libsqlite` desde el repositorio Termux
(`fresh-pkg-install.log`, rc=0) para tener los prerrequisitos de verificación
del bootstrap.

Bootstrap oficial M21:

- `bash ./termux-nix-bootstrap prepare --artifact ./bootstrap-aarch64.tar.gz
  --manifest ./bootstrap-aarch64.tar.gz.json --sha256 d39274cf…`
  → rc=0; hash y firma de manifiesto verificados
  (`m22-final-m21-prepare.log`).
- `bash ./termux-nix-bootstrap install --swap --yes` → rc=0; `bash-ok`,
  `nix (Nix) 2.36.0`, perfil en
  `$HOME/.nix-profile -> $PREFIX/nix/var/nix/profiles/default`
  (`m22-final-m21-install.log`).
- Captura independiente (`baseline-clean-m21.json`):
  - perfil `default-1-link -> /data/data/com.termux/files/usr/nix/store/7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`,
    109 elementos, `nix profile list --json` crudo sha256
    `bba31da1c368084a7521d9db4713d6796062940d06ac1d6bb27f672af939008c`;
  - `termux-nix` =
    `lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c`;
  - generaciones `default`, `default-1-link`;
  - sin `payload-sha256`, sin `activation.tsv`, sin caché, sin
    `maintenance.migrated`; estado solo `bootstrap-swap.tsv`, `failsafe`,
    `manager`, `rescue-swap`;
  - hashes M21 `termux-nix` `b5ca4126…`, `termux-nix-activate` `b6df36f3…`,
    `pkg` `a1e8a720…`; shims `py3compile`/`py3clean` symlinks al perfil y
    `update-alternatives` real `dbe1664e…`; `dpkg*` ausentes.

## 1. Upgrade de producción M21 → candidato M22

`bash $HOME/tn-final-src/scripts/device-candidate-install.sh
$HOME/tn-final-src` → **rc=0** (`final-install.log`).

- Backup: `$HOME/termux-nix-candidate-backup-20261226T101118Z`.
- Payload candidato:
  `/data/data/com.termux/files/usr/nix/store/k9bidmx3w72v9kb4rk62llvwnxg3rbad-termux-nix-671.d1d9f824ea4c.candidate.20261226T101118Z`
  (`671.d1d9f824ea4c.candidate.20261226T101118Z`).
- Ruta legacy esperada: gestor M21 sin plan S1 → retirada de `termux-nix`
  previo con `pkg remove` e instalación del candidato.
- Manifiesto del payload: 12 entradas, sha256
  `16fc521ddd5c26f4c058ff9d4c91e22eff842e1437cde1c6d22b1a4d4210a882`,
  idéntico al regenerado en host con `scripts/tools-payload.py` desde el árbol
  exacto. Las 12 entradas coinciden con store, con `$PREFIX/nix/<rel>` vivo y
  con la fuente fijada (`payload.all_ok=true`).
- `$PREFIX/nix/bin` vivo coincide con los hashes M22 exactos (`termux-nix`
  `a3c9c2f3…`, `termux-nix-activate` `352fcf64…`, `maint-compat` `060c257e…`,
  `nix-bootstrap-init` `67c5a6dd…`, `termux-nix-bootstrap` `f692db9d…`,
  helpers `5fac20c1…`, `993da2e5…`, `013e5b50…`, `0e3874df…`).
- Perfil: `default-3-link ->
  hm0s0smyraml13dc2zqbzafk2sp0gx73-profile`, 109 elementos; elemento
  `termux-nix` = candidato.
- Mantenimiento (`m22-final-candidate-install.log`,
  `m22-after-upgrade-verify.json`):
  - `maintenance.migrated` presente (0 B).
  - `maintenance.log.tsv` 537 B, `maintenance.compat.tsv` 270987 B,
    `maintenance-pending.tsv` 44 B (solo cabecera → sin pendientes).
  - Primera pasada: postinst de `termux-python` ejecutó `py3compile` y este
    falló con `FileNotFoundError: .../usr/bin/dpkg` (esperado sin dpkg en
    M21); el motor lo registró como pendiente y reintentó con el adaptador
    compatible. Reintentos de `python` y `termux-exec` terminaron `ok`; log de
    mantenimiento capturado con entradas `ok` para `python` (3.14.11) y
    `termux-exec`.
  - `termux-exec.postinst` fijó `libtermux-exec-ld-preload.so`; se conservó
    el cambio vivo con aviso del motor.
- Reconciliación de journal/caché:
  - `activation.tsv` 3805 líneas sha256
    `9e3a10b7ce94aedcc435e2936c4cadaf35294f8888f3c5414796de7d41db4596`.
  - Cadena `relink -> materialized -> materialized-diverted -> relink` en
    `lib/python3.14` hasta symlink al store de Python.
  - `activate-cache/meta.json` `noop_safe=true`, `count=3798`,
    `journal_sha` coincide con el journal.
- Shims instalados: `py3compile`/`py3clean` adaptadores compatibles con
  `.pre-termux-nix` apuntando al perfil; `dpkg`/`dpkg-query` adaptadores
  presentes; `update-alternatives` sin cambio (`dbe1664e…`); `pkg` sin cambio
  (`a1e8a720…`).

## 2. Smoke real de Nix y operación de paquetes

Log `m22-smoke.log`, `final-pkg-install.log`, `final-pkg-remove.log`:

- `$PREFIX/bin/nix --version` → `nix (Nix) 2.36.0`.
- `nix eval --raw --expr 'builtins.concatStringsSep "-" [ "nix" "ok" ]'` →
  `nix-ok`.
- `$PREFIX/bin/python3 -c 'import ssl, ctypes, sqlite3; …'` →
  `py-ok OpenSSL 4.1.1 1 Dec 2026 3.55.0`.
- `$PREFIX/bin/pkg run python3 -c '…'` → `pkg-py-ok`; `pkg list` responde.
- `pkg install cowsay` → rc=0; `cowsay termux-nix-m22` mostró el mensaje
  correcto (rc=0); `pkg remove cowsay` → rc=0
  (`removed 1 packages, kept 111 packages`); `cowsay` ausente tras retirarlo.
- Perfil tras la operación: `default-5-link ->
  0sys57ldz0ic6f1yc1rxvn7xg3w2gd28-profile`, 111 elementos.

## 3. Idempotencia

Dos activaciones consecutivas `$PREFIX/bin/termux-nix activate --on-collision
keep` → rc=0, ambas `colisiones conservadas: 0`
(`final-act-1.log`, `final-act-2.log`).

- Journal antes/después: 4825 líneas, sha256
  `b6db25fe7359e35ed29ae2fc1e4dd74920ed2b0adad89e413c8de6588a1ca689`
  (idéntico).
- Perfil `default-5-link` y resuelto sin cambios.
- `activate-cache` `noop_safe=true`, `count=4792`, journal_sha coincide
  (`m22-after-package-and-idempotence-verify.json`).
- Payload `all_ok=true`, mantenimiento sin pendientes (`pending` 44 B).

## 4. Rollback soportado a M21

`pkg rollback` iterado mientras la generación resuelta no fuera la M21
(`final-rollback.log`): 3 pasos rc=0.

- `default-5-link → default-4-link → default-3-link → default-1-link ->
  7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`.
- En cada paso `termux-nix-activate` registró el cambio; compactación de
  journal `5845 -> 5810` y `5822 -> 5815`.
- Tras el rollback: `termux-nix`/`termux-nix-activate`/`pkg` vuelven a hashes
  M21 (`b5ca4126…`/`b6df36f3…`/`a1e8a720…`).

## 5. `--restore` documentado y verificación independiente

`bash $HOME/tn-final-src/scripts/device-candidate-install.sh --restore
$HOME/termux-nix-candidate-backup-20261226T101118Z` → **rc=0**
(`final-restore.log`): `shims del prefijo restaurados desde backup`,
`restaurado …`.

Verificación independiente (`restored-m21-verify.json`,
`restored-post-check.log`) comparada campo a campo contra
`baseline-clean-m21.json`:

- Perfil: `default-1-link -> 7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`,
  109 elementos, `nix profile list --json` crudo sha256
  `bba31da1c368084a7521d9db4713d6796062940d06ac1d6bb27f672af939008c` →
  **idéntico** a la línea base.
- Generaciones: activa `default -> default-1-link`; permanecen en
  `$PREFIX/nix/var/nix/profiles` los enlaces históricos `default-3-link`,
  `default-4-link`, `default-5-link` del ciclo (no los poda `--restore`, igual
  que en Sprint 8; el perfil activo es M21).
- Estado: idéntico a la base (`bootstrap-swap.tsv`, `failsafe`, `manager`,
  `rescue-swap` con mismos hashes); sin `activation.tsv`, caché,
  `maintenance.migrated` ni adaptadores; añadidos solo locks vacíos esperados
  `activate.lock` y `lock.flock`. `--restore` retiró el estado M22.
- Journal: ausente tras restaurar (M21 limpio no tiene journal) → `journal={}`.
- Shims: `py3compile`/`py3clean` symlinks al perfil `7hhnsb48…`,
  `update-alternatives` `dbe1664e…`; ausentes `dpkg*` y `.pre-termux-nix` →
  **idénticos** a la línea base.
- Python: `$PREFIX/bin/python3 -c 'import ssl, ctypes, sqlite3'` →
  `py-ok OpenSSL 4.1.1 1 Dec 2026 3.55.0`; `pkg run python3` →
  `pkg-py-ok-after-restore`.
- Nix: `nix --version` → `nix (Nix) 2.36.0`; eval real →
  `restored-nix-ok`; `nix profile list --json` raw sha
  `bba31da1…` (109 elementos, `termux-nix` = `lj67bmpz…`).
- Hashes: `$PREFIX/nix/bin/*` M21 exactos
  (`termux-nix` `b5ca4126…`, `activate` `b6df36f3…`, `bootstrap` `1056b161…`,
  `hook` `fc8aca8e…`, `reconcile` `d00fd316…`, `nix-bootstrap-init`
  `b2ca3f54…`), `$PREFIX/bin/pkg` `a1e8a720…`, hashes protegidos
  (`etc/nix/nix.conf`, `nix/etc/termux-flake/*`) iguales a la base.
- Funcionalidad del gestor: `pkg list` responde, `pkg help` muestra el shim
  M21 de termux-nix, `pkg run python3` funciona.
- Única equivalencia respecto a la línea base: `$PREFIX/lib/python3.14`
  apunta directamente a
  `…/s4s04jfinw9ja66mqm9ln2fjmkacf1nm-termux-python-3.14.11-aarch64/lib/python3.14`;
  la base apuntaba a `…/7hhnsb48…-user-environment/lib/python3.14`. Mismo
  `realpath`, mismo directorio real → equivalencia canónica ya documentada en
  Sprint 8.
- Marcadores de `$HOME` `.termux-nix-candidate`, `.termux-nix-candidate-store`,
  `.termux-nix-candidate-*` y backup permanecen como en Sprint 8 (no se
  ejecutó GC ni borrado manual). Store libre final ~5.2 GiB (96% ocupado).

## Criterios de aceptación

| Criterio | Estado | Evidencia |
|---|---|---|
| Dispositivo y artefactos oficiales M21 verificados (SHA-256 + firma) | **PASS** | `device-info.txt`, `m22-final-m21-prepare.log` |
| Línea base M21 limpia | **PASS** | `baseline-clean-m21.json` |
| Staging exacto de `bed489f` con 230/230 hashes | **PASS** | `staged-SHA256SUMS.txt` |
| Upgrade real M21→M22 (rc=0, payload 12/12, hashes M22 vivos) | **PASS** | `final-install.log`, `m22-after-upgrade-verify.json` |
| Migración de mantenimiento y reintento idempotente | **PASS** | `m22-final-candidate-install.log`, `m22-after-upgrade-verify.json` |
| Reconciliación journal/caché (`noop_safe=true`) | **PASS** | `m22-after-upgrade-verify.json` |
| Smoke real Nix + Python + `pkg run` | **PASS** | `m22-smoke.log` |
| `pkg install` + ejecución + `pkg remove` | **PASS** | `final-pkg-install.log`, `final-pkg-remove.log` |
| Idempotencia doble (journal/perfil/caché sin cambios) | **PASS** | `final-act-1.log`, `final-act-2.log`, `m22-after-package-and-idempotence-verify.json` |
| Rollback soportado a M21 | **PASS** | `final-rollback.log` |
| `--restore` y verificación independiente final | **PASS** | `final-restore.log`, `restored-m21-verify.json`, `restored-post-check.log` |
| `pkg`/`nix`/Python operativos tras restaurar | **PASS** | `restored-post-check.log` |

## Limitaciones y notas

- Evidencia **física** (SM-G781U). No se ejecutó CI/AVD en esta pasada por no
  ser necesario: la cobertura pendiente (ciclo real completo con Nix real) ya
  se obtuvo en el dispositivo; no se repitieron pipelines costosos.
- La primera pasada de mantenimiento emite un traceback no fatal de
  `py3compile` por ausencia de `dpkg` (esperado en M21); el mecanismo de
  reintento con adaptador compatible lo resolvió y dejó `python` y
  `termux-exec` en `ok`, sin pendientes. Comportamiento observado, no
  regresión.
- El teléfono queda en línea base M21 restaurada, con generaciones históricas
  y backups/store del ciclo en datos de Termux; no se promovió M22 ni se
  tocaron `pins/`, tags o releases.
