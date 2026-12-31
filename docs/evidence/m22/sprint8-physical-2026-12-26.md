# Sprint 8 físico (2026-12-26): cualificación real M21 → M22, rollback y restauración

Objetivo: completar en Android físico el ciclo genuino M21 → candidato M22 desde
una línea base M21 limpia, verificando procedencia de artefactos, migración,
idempotencia, operación normal de paquetes, rollback y `--restore`, sin
promover el candidato ni tocar `pins/`, `v0.4.0-m22`, tags o releases.

**Resultado: CUALIFICADO en dispositivo físico.** El registro histórico de
Sprint 8 bloqueado (`sprint8-2026-12-26.md`/`.json`, commit `07314f5`) se
conserva intacto; esta pasada autorizada borró el entorno Termux para crear una
línea base M21 limpia y ejecutó el ciclo completo con el candidato corregido.

## Dispositivo y procedencia

- Samsung SM-G781U `ANON-DEVICE-01`, Android 13 (SDK 33), `arm64-v8a`.
- `com.termux` oficial `0.119.0-beta.3` (`versionCode=1022`) conservado; solo
  se borraron sus datos con `pm clear com.termux` (decisión autorizada) y se
  reinstaló el bootstrap M21 en el prefijo vivo `/data/data/com.termux/files/usr`.
- Nix `2.36.0`; `nix` y `pkg` operativos durante todo el ciclo.
- Evidencia previa del dispositivo preservada antes del borrado en
  `docs/evidence/m22/sprint8-device-preserved/` (96 ficheros, 688 KiB):
  validaciones Sprint 4/5/6, validaciones candidatas y scripts de medición.
  No sustituye esta evidencia física; la instalación M22 estable anterior no se
  usó como línea base.
- Artefactos oficiales M21 descargados desde la release `v0.3.0-m21`
  (`d1d9f824ea4c56f2227a29b3d15458b072034f9e`):
  - `bootstrap-aarch64.tar.gz` sha256
    `d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12`;
  - manifiesto `bootstrap-aarch64.tar.gz.json` sha256
    `0c2af4398626a2ad0e2615b61ff45cbd44f69fbe16b7e196f92473e7b6c0ad4b`,
    firma verificada con `keys/catalog-metadata.pub.pem`
    (`openssl pkeyutl -verify -pubin -inkey … -rawin`) → OK;
  - script `termux-nix-bootstrap` sha256
    `1056b161c619846cf5f1ee98cc49aaad6a31d9f96d09929017edab4063b7b5ca`.
- Línea base M21 limpia tras bootstrap `prepare` + `install --swap --yes`
  (rc=0; logs `s8c-m21-prepare.log`, `s8c-m21-install.log`):
  - perfil `default-1-link -> 7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`
    (109 elementos, `profile_json_sha256`
    `bba31da1c368084a7521d9db4713d6796062940d06ac1d6bb27f672af939008c`);
  - elemento `termux-nix` =
    `/data/data/com.termux/files/usr/nix/store/lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c`;
  - sin `nix-support/payload-sha256`, sin `activation.tsv`, sin
    `maintenance.migrated`, sin caché;
  - `py3compile`/`py3clean` symlinks al perfil, `update-alternatives` binario
    real (sha `dbe1664e…`), `dpkg`/`dpkg-query` ausentes;
  - hashes M21: `termux-nix` `b5ca4126…`, `termux-nix-activate` `b6df36f3…`,
    `pkg` `a1e8a720…`.
  Captura completa en `s8c-m21-baseline.json` (y pasada previa en
  `m21-baseline-clean2.json`).

## Defectos encontrados y corregidos en esta sesión

1. **Idempotencia tras materializar directorios (`lib/python3.14`)**: el
   adaptador `termux-nix-maint-compat.py` convertía un symlink de `$PREFIX` en
   directorio real (por `__pycache__` de postinst de Python) sin registrar
   `materialized` en el journal. El motor volvía a ver colisiones/relinks en
   cada activación y la caché no podía ser no-op segura. Correcciones:
   - `scripts/termux-nix-maint-compat.py`: registra `materialized` en
     `activation.tsv` al materializar un directorio.
   - `scripts/termux-nix-activate`: `materialized` es no-op seguro en misma
     generación y en validación de caché; la compactación conserva
     `materialized-diverted`; los registros de enlace limpian metadata de
     backup obsoleta; reconciliación `materialized` → `materialized-diverted`
     → `relink` verificada en físico.
   - tests nuevos/ajustados en `tests/test_activation.py` y
     `tests/test_maint_parity.py`.
2. **Restauración `--restore` incompleta del prefijo**: al restaurar un backup
   M21 quedaban los shims de mantenimiento (`py3compile`, `py3clean`, `dpkg`,
   `dpkg-query`) en `$PREFIX/bin` apuntando a un adaptador ya inexistente, y
   `update-alternatives` podía quedar sustituido. Corrección:
   - `scripts/device-candidate-install.sh` respalda en `prefix-shims/` el
     estado exacto de esos binarios y sus `.pre-termux-nix`, y `--restore` los
     devuelve byte a byte (o retira los que no existían); para backups antiguos
     sin `prefix-shims` aplica reparación conservadora.
   - test nuevo en `tests/test_m21_m22_upgrade.py`
     (`test_restore_devuelve_shims_previos_y_retira_los_propios`).

Fuente candidata usada en dispositivo: árbol de trabajo fijado en
`$HOME/tn-s8-final`; hashes en dispositivo/host coincidentes:
`termux-nix` `a3c9c2f3…`, `termux-nix-activate` `b5abecfe…`,
`termux-nix-maint-compat.py` `060c257e…`. El store candidato generado contiene
el manifiesto `nix-support/payload-sha256` de 12 entradas y todos los ficheros
vivos de `nix/bin` verificados coinciden con él (`problems=[]`).

## Ciclo físico ejecutado (pasada final `s8c`/`s8d`)

### 1. Upgrade de producción M21 → candidato M22 (`s8c-install.log`)

`bash $HOME/tn-s8-final/scripts/device-candidate-install.sh $HOME/tn-s8-final`
→ rc=0.

- Backup: `$HOME/termux-nix-candidate-backup-20261226T075552Z`; manifiesto de
  shims previos: `py3compile`/`py3clean`/`update-alternatives` presentes,
  `dpkg`/`dpkg-query` y `.pre-termux-nix` ausentes.
- Ruta de conflicto legacy: gestor M21 sin plan S1 → `pkg remove --force` de
  `termux-nix` previo y `pkg install` del candidato (log: “gestor anterior sin
  plan S1: retirando termux-nix previo con pkg remove”).
- Candidato:
  `nk50sd34wfj9l6aaiyivzfc7fij4vqsj-termux-nix-671.d1d9f824ea4c.candidate.20261226T075552Z`.
- Perfil resultante:
  `default-3-link -> xyqjfhfh4h6zy8wk1k74f1zp39cl8gwm-profile`; elemento
  `termux-nix` = candidato; manifiesto payload 12 entradas sha
  `e3f83701…`; `nix/bin` vivo = fuente fijada.
- Mantenimiento: `maintenance.migrated` presente; `maintenance.log.tsv` con
  postinst `python` y `termux-exec` en estado `ok`; pendientes solo cabecera.
- Reconciliación del journal: `materialized` (adapter) + posterior
  `materialized-diverted` + `relink`; `$PREFIX/lib/python3.14` final es symlink
  al store de Python y no queda materializado. Journal 3805 líneas, sha
  `d3e7464a…`; caché `noop_safe=true` (`count=3798`).
- Verificación independiente: `problems=[]` (`s8c-m22-verify.json`).

### 2. Idempotencia (`s8c-act-1.log`, `s8c-act-2.log`)

Dos activaciones consecutivas `$PREFIX/bin/termux-nix activate --on-collision
keep` → rc=0; journal permanece en 3805 líneas / sha `d3e7464a…` y el perfil
no cambia; `colisiones conservadas: 0`.

### 3. Operación normal

- `$PREFIX/bin/python3 -c 'import ssl, ctypes, sqlite3; print("py-ok")'`
  → `py-ok`; `$PREFIX/bin/pkg run python3 …` → `pkg-py-ok`.
- Rollback soportado `$PREFIX/bin/pkg rollback` → rc=0, perfil
  `default-1-link -> 7hhnsb48…`; `termux-nix`/`termux-nix-activate` vuelven a
  hashes M21 `b5ca4126…`/`b6df36f3…`, helpers M22 retirados y `termux-nix
  activate` M21 rc=0 (journal compactado 7597→3795; `s8c-rollback.log`,
  `s8c-m21-act.log`).
- Restauración documentada
  `device-candidate-install.sh --restore $HOME/termux-nix-candidate-backup-20261226T075552Z`
  → rc=0; `shims del prefijo restaurados desde backup`; perfil/estado M21
  restaurados (`s8c-restore.log`, `s8c-after-restore.json`). Coincide con la
  línea base salvo locks esperados (`activate.lock`, `lock.flock`) y el enlace
  canónico `lib/python3.14` (mismo `realpath` al store, texto directo al store).
- Segunda pasada de producción (`s8d-install.log`, backup
  `…20261226T075741Z`) con candidato
  `mzs8x32i8sihsm12p7jx1w5vk36m8nrj-termux-nix-…candidate.20261226T075741Z`,
  perfil `default-5-link`→`pxhs6g…-profile`, manifiesto `6609215f…` (12
  entradas), `problems=[]`.
- Operación real de paquete (`s8d-pkg-install.log`, `s8d-pkg-remove.log`):
  - `$PREFIX/bin/pkg install cowsay` → rc=0; `cowsay termux-nix` muestra el
    mensaje correcto; perfil `default-6-link`.
  - `$PREFIX/bin/pkg remove cowsay` → rc=0 (`removed 1 packages, kept 111`),
    `cowsay` ausente; perfil `default-7-link`; dos activaciones posteriores
    idempotentes: journal 4817 líneas / sha `703d0cb0…` sin cambios; caché
    `noop_safe=true` (`count=4792`), `maintenance.migrated` presente, log
    `ok`, pendientes solo cabecera; verificación `problems=[]`
    (`s8d-m22-verify.json`).
- Restauración final (`s8d-restore.log`): rc=0, shims restaurados desde
  backup, perfil `default-1-link -> 7hhnsb48…`, `termux-nix`/motor M21,
  `pkg` `a1e8a720…`, sin `activation.tsv`/caché/`maintenance.migrated`/helper
  candidato; `$PREFIX/lib/python3.14` symlink canónico con `realpath` al mismo
  `s4s04jfin…-termux-python-3.14.11-aarch64/lib/python3.14`; `python3` M21
  `import ssl, ctypes, sqlite3` OK; 109 elementos de perfil y
  `profile_json_sha256` idénticos a la línea base; 5.2 GiB libres (~96%).
  Los store paths candidatos y backups permanecen en el dispositivo (no se
  ejecutó GC ni se borraron a mano).

### Pruebas locales de host

- `TMPDIR=/var/tmp python3 -m unittest tests.test_m21_m22_upgrade
  tests.test_maint_parity tests.test_activation -v` → **136 tests OK**
  (293.704 s), incluidos el ciclo M21→M22, fallos deterministas, rollback y
  restauración de shims.
- `bash -n scripts/device-candidate-install.sh scripts/termux-nix-activate
  scripts/termux-nix`, `python3 -m py_compile` de scripts/tests modificados y
  `git diff --check` → OK.

## Criterios de aceptación

| Criterio | Estado |
|---|---|
| Línea base M21 limpia y verificada en Android físico | **PASS** |
| Upgrade de producción M21→M22 con payload identificado y verificado | **PASS** |
| Workaround de conflicto legacy (`pkg remove --force` + `pkg install`) | **PASS** |
| Migración de mantenimiento/adaptador y reconciliación del journal | **PASS** |
| Idempotencia tras activaciones repetidas (journal/perfil sin cambios) | **PASS** |
| Operación real `pkg install` + ejecución + `pkg remove` | **PASS** |
| Rollback soportado a M21 | **PASS** |
| `--restore` documentado y restitución de shims del prefijo | **PASS** |
| Consistencia final perfil/estado/motor/filesystem | **PASS** (única equivalencia: enlace `lib/python3.14` canónico con mismo `realpath`) |
| Evidencia previa preservada y registro bloqueado intacto | **PASS** |

## Limitaciones y estado final

- El candidato validado es el árbol de trabajo fijado (`tn-s8-final`), no un
  release publicado. No se promovió M22, no se cambiaron pins/tags/releases ni
  artefactos estables. El teléfono queda en línea base M21 limpia restaurada
  (la instalación M22 estable anterior se sacrificó con autorización para esta
  cualificación).
- Quedan store paths candidatos y directorios de backup en `$HOME`; no se
  ejecutó GC ni limpieza destructiva.
- El enlace `$PREFIX/lib/python3.14` tras `--restore` apunta directamente al
  mismo fichero real del store que la cadena por generación de la línea base
  (no es byte-idéntico como texto, sí equivalente por `realpath`).
- La evidencia física anterior del dispositivo está en
  `sprint8-device-preserved/`; los logs/JSON de esta pasada están en este
  directorio (`s8c-*`, `s8d-*`, `s8_verify_m22.py`, `s8_capture.py`).
