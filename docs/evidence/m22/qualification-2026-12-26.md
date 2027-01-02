# Cualificación M22 exact-hash (2026-12-26): dispositivo Android físico

Objetivo: validar los scripts de producción posteriores a la auditoría sobre un
Android/Termux real, de forma aislada y sin tocar la instalación M21 restaurada
del teléfono, y cerrar la brecha de cualificación sin relanzar un ciclo CI/AVD
costoso innecesariamente.

**Resultado: 26/26 pruebas en dispositivo físico OK; snapshot del M21 vivo
idéntico antes/después.**

**Conclusión: QUALIFIED FOR SEPARATE RELEASE DECISION**

## Estado Git y regresión detectada

- Base de auditoría: `1a43dd1e9ad0b01855833700b6f50f14f5872262`.
- Al ejecutar la inspección independiente del Escenario C en un fixture aislado
  con los scripts exactos de `1a43dd1`, se reprodujo un residuo real: tras el
  rollback automático por fallo de `pkg`/verificación quedaban
  `$HOME/termux-nix-candidate-flake` y `$HOME/.termux-nix-candidate`.
- Causa: `recover_after_failed_install` restauraba perfil, flake, estado, shims
  y scripts del payload, pero no retiraba esos intermedios del candidato.
- Corrección mínima en `scripts/device-candidate-install.sh`: retirar
  `$FLAKE_DIR.new`, `$HOME/termux-nix-candidate-flake` y
  `$HOME/.termux-nix-candidate` tras restaurar; el directorio de backup se
  conserva para diagnóstico/restauración manual.
- Prueba focal añadida/ampliada:
  `tests/test_m21_m22_upgrade.py:test_fronteras_de_fallo_restauran_alcance_completo`
  (fallos controlados en `pkg remove` legacy, `pkg install` candidato y
  verificación de payload, comprobando snapshot completo, temporales y
  residuos).
- Commit validado (fix + portabilidad de harness para Termux y snapshot M21):
  `ccf5ee5103ad0b187f7e7d08401d553b05a3ed61`.

## Hashes exactos de producción (commit validado `ccf5ee5`)

| Fichero | SHA-256 |
|---|---|
| `scripts/termux-nix` | `a3c9c2f3b7578792cde92178b7eb06c85c0c1dd15e84112b4a424f8cd1968516` |
| `scripts/termux-nix-activate` | `352fcf64ce4eed82d3a5116e745de9dcb8af76d0be08f68dea862cee86365cc1` |
| `scripts/termux-nix-maint-compat.py` | `060c257eb02c28c7734426e5f6b38f04e0ae8cb93ebf02ef29b235add4814466` |
| `scripts/device-candidate-install.sh` | `c34c355a6bc38a4413292d26adbd3d25cf89e32843744fb283d0361d7d695a35` |
| `scripts/tools-payload.py` | `7906b1e51201aaca04704a3d81e3e3ae19a130e026c9dc10f50f598c3437ad6c` |
| `scripts/gen-flake.py` | `3703bb0974e6da0322b4a54360444e090d54cba05026d2db93be239ba4073bd8` |
| `scripts/build-candidate-flake.py` | `eefb9bee977b2e76ae874be78a734f3dd7e54c38089bb8740bda6139c76f938b` |

`scripts/device-candidate-install.sh` en `1a43dd1` era
`8238ef64aa4d7a9e6d2a9e5196f6fe4b9afb5019f1083043af6612403d828dc7`; los demás
hashes de producción no cambiaron respecto a la auditoría.

## Staging y verificación en Android

- Archivo de staging generado desde el árbol exacto de `ccf5ee5` con
  `git archive HEAD ...` más instantánea exacta `git archive v0.3.0-m21`.
- `sha256sum` del archivo enviado por `adb push`:
  `ee132e3ebaa92d0baa7fe12642a6d10b1ae5b4cab45588020f60df46379cae17`.
- Manifiesto de 314 ficheros verificado en el teléfono con
  `sha256sum -c --quiet` antes y después de las pruebas:
  `314/314 OK`. Manifiesto preservado en `staged-SHA256SUMS.txt`.
- El teléfono no tiene `git`; el fixture usó la instantánea exacta de
  `v0.3.0-m21` vía `M22_QUAL_M21_TREE`. Los scripts de producción no se
  adaptaron ni reescribieron; se ejecutó su contenido exacto.
- Staging y ficheros temporales en `/data/local/tmp` retirados después.

## Entorno físico

- Dispositivo: **SM-G781U (`ANON-DEVICE-01`)**, Android 13 (API 33),
  `arm64-v8a`.
- Termux: `0.119.0-beta.3`, versionCode `1022`.
- Python: `3.14.11`.
- Kernel: `4.19.113-27223811` (`aarch64`).
- `HOME=/data/data/com.termux/files/home`,
  `PREFIX=/data/data/com.termux/files/usr`.
- Transporte: puente `tx` sobre `adb`; log `device-info.txt`.

## Protección de la instalación M21 viva

Se tomó un snapshot JSON de solo lectura antes y después de todas las pruebas:
perfil (symlink/resuelto/inodo/modo), todos los ficheros/enlaces de
`$PREFIX/nix/bin` con SHA-256/modo/inodo, árbol de `nix/etc/termux-flake`,
árbol de estado `nix/var/lib/termux-nix` (incluidos locks vivos), shims del
prefijo (`py3compile`, `py3clean`, `dpkg`, `dpkg-query`,
`update-alternatives` y `.pre-termux-nix`) y marcadores de `$HOME`.

- `live-before.json` y `live-after-final.json` son idénticos byte a byte:
  SHA-256 `dc3973d1675b6da630e38dbbd05a594b93387cead0122277a0260eb76d7a18cb`.
- No se reinstaló/limpió Termux, no se ejecutó migración real M21→M22 ni se
  tocó el prefijo vivo, Store, generaciones o paquetes.

## Escenarios en dispositivo físico (26 pruebas OK)

Las pruebas usaron prefijos temporales aislados bajo `$HOME/m22qual-ccf5ee5/tmp`
y fallos controlados; ejecutaron los scripts exactos de `ccf5ee5`.

### A — Compactación de journal y rollback: PASS

Log: `qualification-2026-12-26/scenario-A.log` — `Ran 5 tests in 40.174s OK`.

- `test_compact_journal_conserva_rollback_completo`: cadena
  `symlink -> relink`, rutas Python y Bash (`TERMUX_NIX_ACTIVATE_PYTHON=1/0`);
  journal compactado y rollback retira los enlaces gestionados.
- `test_compact_journal_replaced_relink_restaura_backup`: cadena
  `replaced + relink` en Python y Bash; rollback restaura el fichero previo
  (backup APT).
- Paridad Python/Bash, preservación de `materialized-diverted` y cabeceras
  repetidas.

### B — Restore sin estado previo: PASS

Log: `qualification-2026-12-26/scenario-B.log` — `Ran 1 test in 23.777s OK`.

- Backup con `state/` siempre presente aunque no existiera el directorio de
  estado antes del candidato.
- `--restore` limpia/restaura journal, caché derivada y marcadores, sin estado
  candidato residual.
- Locks vivos `lock.flock` y `activate.lock` conservan inodo, bytes y modo.

### C — Rollback automático ante fallos controlados: PASS

Logs: `scenario-BC-main.log` (`Ran 4 tests in 102.477s OK`) y
`scenario-C-faults.log` (`Ran 5 tests in 78.701s OK`).

- Fallos inyectados exactamente en: `pkg remove` legacy, `pkg install` del
  candidato y verificación del payload instalado.
- Inspección independiente antes/después: igualdad de snapshot (perfil,
  profile JSON, `nix/bin` vivo, flake, estado filtrado, shims y ficheros de
  usuario), restauración de journal/caché/marcadores, shims previos
  devueltos, scripts del payload restaurados, temporales y residuos del
  candidato retirados, backup conservado para diagnóstico.
- Puntos de fallo adicionales durante migración/activación/metadatos: OK.

### D — Ciclo de vida normal mínimo: PASS

Log: `qualification-2026-12-26/scenario-D.log` — `Ran 3 tests in 73.647s OK`.

- Instalación de candidato desde estado M21 de fixture, reemplazo de payload y
  preservación de estado.
- Activación normal idempotente y reinstalación sin duplicados.
- Rollback al motor M21 y restore completo.

### Payload, manifiesto y sincronización: PASS

Log: `qualification-2026-12-26/payload-tools.log` — `Ran 8 tests in 4.439s OK`.

- `tools-payload.py` genera el árbol/modos y `nix-support/payload-sha256`
  determinista; cada hash coincide con la fuente del repo.
- Los tests de instalación de candidato verifican además que el payload vivo
  (`nix/bin`, `nix/etc`) coincide con el manifiesto y con los scripts fuente.
- `sync_own_tools` instala, conserva/actualiza, prefiere candidato, rechaza
  manifiesto manipulado y limpia helpers obsoletos.

## Pruebas solo en host

- `TMPDIR=/home/leonisauro/.cache/m22-tests python3 -m unittest` (4 pruebas
  focales de compactación/restore/fronteras): `OK` (30.976 s).
- `TMPDIR=/home/leonisauro/.cache/m22-tests python3 -m unittest
  tests.test_m21_m22_upgrade tests.test_tools_payload tests.test_maint_parity`:
  `32 tests OK` (76.439 s).
- Nota: `/tmp` (tmpfs con cuota) estaba lleno durante la primera ejecución;
  se usó `/home/leonisauro/.cache/m22-tests` y los temporales se retiraron.

## CI Android / emulación

Se inspeccionó la infraestructura CI/AVD existente (p. ej.
`.github/workflows/android-emulator.yml`). No se lanzó ningún run de CI/AVD:
todos los escenarios requeridos corrieron de forma segura y reproducible en el
dispositivo físico con prefijos aislados y hashes exactos, por lo que no quedó
un escenario que exigiera emulación. No se repitió cobertura ya realizada ni se
inició un rebuild costoso.

## Limitaciones y no verificado

- La cualificación física ejerció los scripts exactos de `ccf5ee5` en
  Android/Termux real con prefijos temporales aislados y `nix`/`nix-store`/
  `pkg` de fixture. **No** se ejecutó un ciclo real completo M21→M22 con
  binario Nix real y los hashes nuevos.
- La evidencia física de ciclo real del Sprint 8
  (`docs/evidence/m22/sprint8-physical-2026-12-26.{md,json}`) corresponde a
  hashes pre-auditoría (`termux-nix-activate b5abecfe...`,
  `device-candidate-install.sh 09517ea9...`) y no se repitió, según la
  instrucción.
- Por ello, no hay evidencia de emulación CI para estos hashes exactos; la
  evidencia nueva es de dispositivo físico con fixtures aislados.
- El teléfono no tiene `git`; la instantánea del tag M21 se verificó por
  SHA-256, pero no mediante `git show` dentro del dispositivo.

## Límites respetados

Sin promoción M22, sin cambios en tags, releases de GitHub, `pins/` ni M21
estable; sin GC amplio ni borrado de Store paths/backups retenidos; sin reset
ni reinstalación de Termux; sin tocar la instalación M21 viva.
