# Verificación física final del handoff M21→M22 en `bb7223d` (2026-12-26)

Objetivo: validar en el dispositivo físico SM-G781U (`ANON-DEVICE-01`) la
corrección de orden del handoff M21→M22 de `bb7223d`, sin repetir el ciclo
completo ni la suite de smoke, sin GC/borrado de backups o Store, sin tocar
M21 estable, `pins/`, tags, releases, y sin promover M22.

**Resultado: PHYSICAL HANDOFF VERIFIED** — hashes exactos de `bb7223d`
pasaron la retirada legacy M21 real, el handoff de shims M22, la primera
activación normal M22 y la restauración M21 con `--restore`.

## 1. Verificación previa

- `HEAD == origin/main == bb7223d67eb99bbb23356690470d62afea236f7a`, árbol de
  trabajo limpio antes de la prueba.
- Evidencia previa revisada:
  `docs/evidence/m22/m21-handoff-traceback-2026-12-26/` y
  `docs/evidence/m22/final-qualification-2026-12-26/`.
- El teléfono seguía en la línea base M21 restaurada. Captura independiente
  `before-state.json` comparada con `restored-m21-verify.json`:
  - perfil `default-1-link -> 7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`,
    109 elementos;
  - hashes `nix/bin` M21 exactos (`termux-nix` `b5ca4126…`, `activate`
    `b6df36f3…`), `pkg` `a1e8a720…`, protegidos y flake iguales;
  - shims `py3compile`/`py3clean` symlinks al perfil `7hhnsb48…`,
    `update-alternatives` `dbe1664e…`; `dpkg*` ausentes;
  - estado solo con `bootstrap-swap.tsv`, `failsafe`, `manager`,
    `rescue-swap` y locks vacíos; sin journal, caché, `payload-sha256` ni
    `maintenance.migrated`; backup previo
    `termux-nix-candidate-backup-20261226T101118Z` presente.
- Staging exacto de `bb7223d` (`scripts`, `nix`, `keys`):
  - `tn-handoff-src.tar.gz` sha256
    `02e991d5d0780f77e3cb8301fe92b079bfe997cd920f3d032a03f90406214cc2`;
  - manifiesto `staged-SHA256SUMS.txt` (230 ficheros, sha256
    `9cef4ea94866fac98e52fe0c45ea6c4fb5d4da1498f30b45a197cc0cdddd8fac`)
    verificado en el teléfono con `sha256sum -c --quiet` →
    `STAGE_MANIFEST_OK` (`$HOME/tn-handoff-src`).
- Hashes exactos usados en el dispositivo (coinciden con `hashes.txt`):
  `termux-nix` `a3c9c2f3…`, `termux-nix-activate` `c03270e4…`,
  `termux-nix-maint-compat.py` `060c257e…`,
  `device-candidate-install.sh` `d979d2b9…`.

## 2. Prueba física exact-hash: instalación normal de producción

Comando real en el teléfono (ruta de producción sin secuencia simulada):

```
bash $HOME/tn-handoff-src/scripts/device-candidate-install.sh $HOME/tn-handoff-src
```

Resultado: **rc=0** (`handoff-install.log`).

- Backup nuevo: `$HOME/termux-nix-candidate-backup-20261226T191150Z`.
- Payload candidato:
  `/data/data/com.termux/files/usr/nix/store/6swsx98rpalas5f7fp7wp1pi37cglmv7-termux-nix-671.d1d9f824ea4c.candidate.20261226T191150Z`
  (`671.d1d9f824ea4c.candidate.20261226T191150Z`).
- Manifiesto de payload: 12 entradas, sha256
  `9ee0fae517d14fa6dfc7e2576a63af7d1855e345569789d9030e256e19962625`;
  regenerado en host con `scripts/tools-payload.py` desde el árbol exacto y
  **idéntico** al del dispositivo; `all_ok=true` (store, vivo y fuente).
- Retirada legacy M21 real (`candidate-install.log`):
  - salida: `removing 'termux-nix'` / `removed 1 packages, kept 108 packages`;
  - estado de salida 0: el instalador de producción aborta si `pkg remove`
    falla y la instalación completa terminó rc=0;
  - antes de invocar los postinst, el motor M22 precargado dejó los shims
    (`py3compile previo conservado en ...pre-termux-nix`, `py3clean…`) y el
    adaptador `termux-nix-maint-compat.py` (`060c257e…`, mtime 13:12:04);
  - postinst de Python ejecutado a las `19:12:49Z`: `ok`, **sin traceback ni
    `FileNotFoundError`**; las 8 entradas de `maintenance.log.tsv` están `ok`
    (sha256 `d71cd5a5…`, 1930 B);
  - `maintenance-pending.tsv` ausente (no quedaron pendientes) y
    `maintenance.migrated` presente (0 B, 13:12:55).
- Diferimiento/cierre del handoff:
  - en la línea base M21 limpia no existía journal legacy; la activación
    fresca de retirada ejecutó los postinst con los shims M22 y marcó
    `maintenance.migrated` (no había migración de journal pendiente);
  - la caché derivada **no** se escribió durante el handoff: `activate-cache`
    aparece a las 13:13:30, en la primera activación normal M22, con
    `noop_safe=true`, `count=3798`, generación
    `drsrl77qh8ypzyblzr11zy036vkklpkm-profile` y `journal_sha256`
    `3cb462e5…` idéntico al journal (`activation.tsv`, 5031 líneas, mismo
    sha256);
  - activación normal final registró `upgrade ... colisiones conservadas: 0`
    y reparó `libtermux-exec-ld-preload.so`.
- Perfil: `default-7-link ->
  drsrl77qh8ypzyblzr11zy036vkklpkm-profile`, 109 elementos.
- Hashes vivos `nix/bin` M22 exactos (`termux-nix` `a3c9c2f3…`,
  `termux-nix-activate` `c03270e4…`, `maint-compat` `060c257e…`).
- Shims presentes: `py3compile`, `py3compile.pre-termux-nix`, `py3clean`,
  `py3clean.pre-termux-nix`, `dpkg`, `dpkg-query`, `update-alternatives`.
- Evidencia: `handoff-install.log`, `candidate-install.log`,
  `after-upgrade.json`, `maintenance.log.tsv`.

## 3. Restore de producción y verificación

```
bash $HOME/tn-handoff-src/scripts/device-candidate-install.sh --restore \
  $HOME/termux-nix-candidate-backup-20261226T191150Z
```

Resultado: **rc=0** (`handoff-restore.log`:
`shims del prefijo restaurados desde backup`, `restaurado …`).

Comparación independiente `after-restore.json` contra `before-state.json`
(con `verify_device.py` solo lectura):

- **Idénticos**: perfil (`default-1-link`, 109 elementos, mismo
  `json_sha256`), `profile_link`, `profile_target`, hashes `nix/bin` M21,
  protegidos (`pkg` `a1e8a720…`, `nix.conf`, flake), `flake_tree`,
  `lib_python3_14`, `python3`, `nix_version`, `pkg_help_rc`,
  `prefix_shims` (`py3compile`/`py3clean` symlinks al perfil `7hhnsb48…`,
  `update-alternatives` `dbe1664e…`), estado no-lock
  (`bootstrap-swap.tsv`, `failsafe`, `manager`, `rescue-swap`), journal
  ausente, payload ausente, `home_markers`.
- Helpers M22 retirados de `$PREFIX/nix/bin` y del estado
  (`termux-nix-maint-compat.py` ausente) y sin ficheros temporales de
  candidato/migración.
- `dpkg*` ausentes de nuevo; sin `activate-cache`, `activation.tsv`,
  `maintenance.*` ni `activation.backup`.
- Diferencias esperadas únicamente: backup nuevo, generación histórica
  `default-7-link`, store path del candidato nuevo y `df` (sin GC ni borrado).
  El backup previo `20261226T101118Z` permanece intacto
  (`candidate-install.log` sha256 `12c6dd15…`).
- Función restaurada (`restored-post-check.log`): `nix (Nix) 2.36.0`,
  eval `handoff-restored-ok`, Python/SSL/SQLite `py-ok 3.14.11`, `pkg run`
  `pkg-py-ok`, `pkg list` ok, `pkg help` muestra el shim M21 de termux-nix.

## Físico vs local y límites

- **En dispositivo físico**: staging y verificación de hashes, comparación
  de línea base, instalación real de producción, retirada legacy M21,
  activaciones M22, comprobación de shims/adaptador/mantenimiento/journal/
  caché/perfil/payload, `--restore` real y verificación posterior.
- **Solo en host local**: generación del archivo/manifiesto de staging,
  regeneración independiente del manifiesto del payload (coincidió con el
  dispositivo) y comparación de snapshots.
- **Evidencia local reutilizada** (no reejecutada en esta sesión):
  `docs/evidence/m22/m21-handoff-traceback-2026-12-26/upgrade-tests.log`
  (14 OK) y `related-tests.log` (25 OK).
- No se repitió el ciclo completo ni smoke de Nix/paquetes; no se lanzó CI
  costoso (no fue necesario: el escenario se validó en el teléfono físico).
- No se ejecutó GC, no se borraron backups ni Store paths; M21 estable,
  `pins/`, tags y releases intactos; M22 no promovido.
