# Corrección del traceback de mantenimiento en el handoff M21 → M22 (2026-12-26)

Objetivo: caracterizar y corregir el traceback
`FileNotFoundError: .../usr/bin/dpkg` observado durante la primera pasada de
mantenimiento del upgrade M21 → M22 en SM-G781U, antes de la decisión separada
de release de M22. Sin repetir el ciclo físico completo, sin tocar el teléfono
(la línea base M21 restaurada queda intacta), sin tocar `pins/`, tags,
releases, M21 estable ni Store/backups, y sin promover M22.

**Conclusión: READY FOR SEPARATE RELEASE DECISION** (decisión de release no
automática; ver «Alcance de la validación»).

## Causa raíz

El contrato de handoff no estaba cerrado en el orden de activaciones:

1. En una línea base M21 limpia (perfil/enlaces sin journal de activación),
   `device-candidate-install.sh` detecta el gestor M21 legacy y ejecuta
   `pkg remove --force termux-nix` antes de instalar el candidato.
2. Ese `pkg` M21 ejecuta la activación de retirada con su propio motor
   `$NIX_ROOT/bin/termux-nix-activate` (M21), que no tiene adaptador
   `termux-nix-maint-compat.py`, no instala shims `dpkg`/`py3compile` y no
   detecta errores de salida de mantenimiento.
3. La activación de retirada ejecuta los `postinst` de los paquetes restantes;
   el `postinst` de Python invoca `py3compile` real del perfil, que intenta
   ejecutar `$PREFIX/bin/dpkg`. En M21 limpio no existe `dpkg`, de modo que se
   imprime el traceback (`FileNotFoundError`) aunque el `postinst` termine con
   rc=0.
4. Más tarde, cuando el candidato M22 ya está instalado y se ejecuta la
   activación M22, el motor nuevo instala los shims, migra mantenimiento y
   reintenta los pendientes con éxito. Por eso el fallo observado era no fatal,
   pero el traceback quedaba como ruido/error no gestionado en la primera fase
   del upgrade.

Clasificación: **defecto de orden de handoff M21 → M22**, no comportamiento
esperado que deba tolerarse.

Evidencia del fallo original:
`docs/evidence/m22/final-qualification-2026-12-26/m22-final-candidate-install.log`
(primera pasada de mantenimiento del `pkg remove` M21 → reintento posterior con
el adaptador M22).

## Corrección

- `scripts/device-candidate-install.sh`:
  - En la ruta legacy, antes de `pkg remove --force termux-nix`, precarga de
    forma atómica `termux-nix-activate` y `termux-nix-maint-compat.py` del
    payload candidato en `$NIX_ROOT/bin` (el backup de `nix/bin` ya existe).
  - Ejecuta `pkg remove` y `pkg install` con `TERMUX_NIX_M21_HANDOFF=1` solo
    en esa ruta legacy, para que las activaciones del gestor M21 usen el motor
    M22 con sus shims.
  - `restore_payload_files_from_backup` retira helpers del candidato que no
    existían en el backup antes de restaurar los originales, manteniendo
    exacta la recuperación/rollback.
- `scripts/termux-nix-activate`:
  - Con `TERMUX_NIX_M21_HANDOFF=1`, el motor precargado instala los shims y
    ejecuta el mantenimiento durante las activaciones del gestor M21, pero
    difiere la migración M21 (marcador/pendientes), el atajo `early_noop` y la
    caché derivada a la primera activación M22 normal (sin la variable).
  - La activación normal M22 conserva sin cambios la migración de
    mantenimiento, reintento de pendientes y publicación de caché.

## Regresión y validación local

Nuevo test en `tests/test_m21_m22_upgrade.py`:
`test_m21_limpio_upgrade_sin_traceback_py3compile_sin_dpkg`.

- Modela la línea base M21 limpia (sin journal de activación) y un paquete
  legacy con `py3compile` que imprime el traceback exacto de `dpkg` ausente.
- Antes de la corrección reproducía el traceback durante el `pkg remove`
  legacy.
- Con la corrección: sin traceback en el log de instalación, se ejecuta el
  shim compatible y no el `py3compile` legacy, el log de mantenimiento marca
  `ok`, no quedan pendientes, se materializa `__pycache__` y se preserva el
  estado de usuario/protegidos/conffile.

Resultados locales (logs adjuntos):

- `upgrade-tests.log`: `tests.test_m21_m22_upgrade` → **14 tests OK**
  (85.974 s), incluidos todos los fallos deterministas, restore/rollback y el
  nuevo test.
- `related-tests.log`: `tests.test_maint_parity`,
  `tests.test_activation_cache_integrity`, `tests.test_p0_fresh_gate` →
  **25 tests OK** (14.909 s).
- `bash -n` sobre los scripts modificados, `py_compile` sobre el test y
  `scripts/termux-nix-maint-compat.py`, y `git diff --check` OK.

## Payload y hashes

Payload temporal de verificación generado con `scripts/tools-payload.py`
(12 entradas, no añadido al Store): `payload-sha256` adjunto, sha256 de
fichero `b9d2fd1a16b5e992304a82be016c784bd4a87b81c158004c667a5e9465e98fdd`.

| Fichero | SHA-256 |
|---|---|
| `scripts/termux-nix` | `a3c9c2f3b7578792cde92178b7eb06c85c0c1dd15e84112b4a424f8cd1968516` |
| `scripts/termux-nix-activate` | `c03270e44bb9f80e4349b9088de50a51a60c93fdecfff3dca7f49b70a5b864b2` |
| `scripts/termux-nix-maint-compat.py` | `060c257eb02c28c7734426e5f6b38f04e0ae8cb93ebf02ef29b235add4814466` |
| `scripts/device-candidate-install.sh` | `d979d2b94e32489c2fef600c9cc17def620e6866b5ea3fbc8b1256f1b08f4cb7` |

El manifiesto del payload generado enumera `nix/bin/termux-nix-activate` con
`c03270e4…`, coherente con el fichero fuente; `termux-nix` y
`termux-nix-maint-compat.py` conservan sus hashes de la cualificación final.

## Alcance de la validación

- No se repitió el ciclo físico M21 → M22 → rollback → `--restore`; la
  cualificación física completa previa
  (`docs/evidence/m22/final-qualification-2026-12-26/`) fue PASS sobre el árbol
  de `ccf5ee5` (`activate` `352fcf64…`, `install` `c34c355a…`).
- El delta actual cambia `scripts/termux-nix-activate` y
  `scripts/device-candidate-install.sh`; queda validado con la reproducción
  enfocada y las suites locales listadas arriba. El teléfono se mantiene en la
  línea base M21 restaurada, sin reescritura ni disturbio.
- La decisión separada de release debe considerar que este delta no tiene una
  nueva ejecución física exact-hash; si la política de release lo exige,
  corresponde revalidar en dispositivo/AVD los hashes nuevos antes de promover.
