# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-09 (sesión M9a). Último commit de producto: el
de la sesión M9a (`git log -1`). Detalle: `PROGRESS.md` M8h-M8j y M9a.
CI `build` verde (último run `47986769477`, con el `postinst` corregido):
`nix` compilado para x86_64 y aarch64.
CI `cache` verde (run `47983026154`): cache firmada x86_64 y aarch64; el
artefacto x86_64 se sustituyó en `recipe-test` sin builds. M6 validado además
en Android real x86_64 (Droidloom): hello sustituido desde la cache de CI y
ejecutado; corregido el `postinst` que no creaba `var/nix`. Teléfono físico y
aarch64 en dispositivo quedan **fuera de alcance por ahora** (se retoman solo
si el usuario lo pide, 2026-12-08). La publicación de Releases está en
alcance.
M7 validado en Termux Runtime x86_64 (nivel 2) y en Droidloom x86_64
(Android real emulado, nivel 3, `fails=0`): bootstrap del store/perfil desde
la cache firmada y switch reversible de `pkg` APT↔Nix (detalle en
`PROGRESS.md`). El workflow `cache` ya genera perfil y catálogo, pero el
artefacto de bootstrap con el perfil mínimo aún no se ha lanzado en CI.

## Estado en una frase

Nix 2.36.0 ya es un binario Bionic nativo que funciona con store en
`$PREFIX/nix/store`; las recetas de termux-packages construyen el `.deb` en
GitHub Actions y se ha validado en Termux Runtime x86_64 y aarch64 (QEMU) y
en Android real x86_64 (Droidloom). La binary cache firmada se genera en CI
con paridad de store paths verificada y ya se consume en el dispositivo. El
bootstrap mínimo (`nix-bootstrap-init`) y el cambio de gestor en coexistencia
(`termux-nix switch`) funcionan en Termux Runtime x86_64 y Droidloom; la
activación S1 (`termux-nix activate/deactivate`) está validada en ambos y le
falta integrarse en `pkg`. Teléfono físico y aarch64 en dispositivo están
fuera de alcance por ahora; Releases sigue en alcance.

## Lo que NO hay que repetir

- No re-auditar el intento anterior: está en `legacy/glibc-attempt/` y
  auditado en `RESEARCH.md` §2.
- No volver a portar Nix a Bionic desde cero: los parches están en
  `packages/nix/*.patch` y documentados en `docs/PATCHES.md`.
- No cambiar `store-dir`: `$PREFIX/nix/store` está decidido (ADR-0003) y
  cambiarlo invalida todos los hashes.
- No ejecutar builds lentos en local (QEMU/Docker): la política es CI.
- No asumir hardlinks en Termux (SELinux deniega `link(2)`, corrección del
  usuario). `auto-optimise-store = false`.
- No asumir que el sandbox de Nix funciona: se sondea en runtime. El modo
  proot está autorizado como experimental y Nix nunca corre bajo proot.
- No reutilizar un `--out-dir` de `build-cache.sh` entre ejecuciones: la cache
  existente no se sobrescribe y se mezclan firmas de claves efímeras distintas.
- Nix cachea `.narinfo` en `$HOME/.cache/nix/binary-cache-v8.sqlite`; si una
  firma válida se rechaza, borra esa cache antes de depurar otra cosa.
- No reabrir teléfono físico ni aarch64 en dispositivo hasta que el usuario lo
  pida (2026-12-08). Releases sí está en alcance: publicar ahí lo que deba
  consumirse de forma coherente.
- El `pkg` del sistema solo lo toca `termux-nix switch`; el estado y el
  journal viven en `$PREFIX/nix/var/lib/termux-nix`.

## Verificado (nivel 2, Termux Runtime)

- Nix nativo: eval, store SQLite, derivaciones, perfiles, generaciones,
  rollback, GC, export/import NAR, binary cache firmada, sustitución,
  rechazo de artefacto corrupto y recuperación tras interrupción.
- `LD_PRELOAD=libtermux-exec.so`, `TMPDIR=$PREFIX/tmp` y perfil
  `$HOME/.nix-profile` funcionan.
- Suite funcional: 109 PASS / 8 FAIL / 21 SKIP; fallos clasificados en
  `docs/TESTING-RESULTS.md`.
- Recetas `libblake3`, `libgc` (C++) y `nix` con el motor real de
  termux-packages; `.deb` de Nix instalado y ejecutado en x86_64 y aarch64.
- Conversor `scripts/termux-apt-to-nix.py`: cierres de `hello`, `ripgrep`,
  `git`, `python`, `bash` construidos y ejecutados; catálogo completo resuelto
  (3041/3046, sin ciclos, `valkey` sin resolver).
- Activación S1: `scripts/termux-link.py` con colisiones, journal, rollback y
  merge de conffiles de 3 vías.
- Bootstrap M7: `scripts/nix-bootstrap-init` importa el perfil firmado desde
  la cache HTTP, lo activa, instala `termux-nix` y deja journal/rollback;
  `scripts/termux-nix switch --to nix|apt` cambia `pkg` reversiblemente y el
  frontend `pkg` instala/ejecuta/desinstala paquetes del catálogo.
- Activación S1 M8: `scripts/termux-nix-activate` materializa la generación en
  `$PREFIX` con conffiles de 3 vías, colisiones y journal rollback;
  `termux-nix activate/deactivate` validado en Termux Runtime y Droidloom.

Validado en Android real x86_64: Droidloom (emulador AOSP, Android 17,
SELinux deshabilitado). No validado: teléfono físico ni aarch64 en
dispositivo (fuera de alcance por ahora).

## M7 (cerrado) — bootstrap mínimo y switch de coexistencia

Cerrado a nivel 2 (Termux Runtime x86_64) y nivel 3 (Droidloom x86_64,
Android 17, `=== M7 device end fails=0 ===`); el artefacto de bootstrap de CI
aún no se ha ejecutado. Detalle: `PROGRESS.md`.

- `scripts/nix-bootstrap-init`: store/DB, `nix.conf` propio en
  `$PREFIX/nix/etc`, perfil importado con firma verificada y activado con
  `nix-env --set`, catálogo, `termux-nix`, journal y `--rollback`. Si el
  perfil no trae `nix`, importa el binario de la capa 0 como store path.
- `scripts/termux-nix`: `switch --to nix|apt`, `--rollback`, `status` y
  frontend `pkg` (`install/remove/upgrade/search/info/list-installed/files/
  run/clean`, escape `--apt`).
- `scripts/build-cache.sh --profile --catalog`: perfil firmado,
  `bootstrap.env` y `catalog.tsv` dentro de la cache; `cache.yml` los sube.
- Criterios M7 1-5 validados en `recipe-test`; el 6 es parcial (cache local,
  no artefacto de CI).

Pendiente: lanzar `cache` con seeds `bash coreutils ca-certificates hello` y
decidir si `nix` entra al perfil desde CI en vez del puente de la capa 0.
(teléfono y aarch64 en dispositivo: fuera de alcance por ahora.)

## M9 (en curso) — bootstrap independiente `usr-n` y catálogo completo

Objetivo del producto principal: prefijo Nix propio sin APT ni DPKG y catálogo
`main` completo convertido y publicado.

Hecho y verificado (nivel 2, Termux Runtime x86_64):

- `scripts/termux-nix-bootstrap` (`termux-nix bootstrap`): `prepare` de un
  artefacto tar.gz con sha256, validación de estructura y enlaces, `install
  --swap` con intercambio atómico `renameat2(RENAME_EXCHANGE)` (invocado por
  `syscall` porque Bionic no exporta el símbolo), verificación y rollback
  automático, `rollback` manual y `status`. Journal y `rescue-swap` dentro del
  prefijo nuevo.
- Ciclo validado en `recipe-test`: swap usr↔usr-n, bash/nix/pkg del prefijo
  nuevo, APT ausente, rollback, segundo swap y `pkg install/run/remove bc` sin
  APT. Tests: `tests/test_bootstrap_prefix.py` (7).
- `scripts/build-catalog.sh` + `.github/workflows/catalog.yml`: conversión del
  catálogo completo por lotes con checkpoint done/failed, `--keep-going`,
  cache incremental firmada y publicación en Releases.

Pendiente:

1. Catálogo: **main x86_64 completo, 3056/3056** en el Release
   `catalog-cache` (tars troceados a <2 GiB, checkpoint
   `catalog-done-x86_64.tsv`). La reanudación no descarga la cache
   (`download_cache=false`). aarch64: encadenando lotes.
2. **Re-firmar los tars publicados con la clave de producción estable**
   (M9d): la cache se firmó con claves efímeras por lote y
   `trusted-public-keys.txt` no las contiene, así que `require-sigs true`
   rechaza todo path. La pública está en `keys/cache-public.key`; la secreta
   es el secret `TERMUX_CACHE_SECRET_KEY` y `~/.config/termux-nix/cache-secret.key`.
   Comando verificado en recipe-test: `nix store sign --store file://<cache>
   --all --key-file <secreta>` (después `nix store verify --all
   --sigs-needed 1 --trusted-public-keys "$(cat keys/cache-public.key)"`).
   Se hace tar a tar en CI: descargar, extraer, firmar, re-empaquetar y subir
   con `--clobber`; el bootstrap de `v0.1.0-m8` también.
3. Generador del bootstrap distribuible en CI (empaquetar store+árbol activado
   desde la cache firmada y publicarlo en Releases) y E2E desde el artefacto.
4. Validación en DroidLoom del bootstrap instalado.

## M8 (en curso) — activación S1 por generaciones y `pkg` nativo

Objetivo: tras el bootstrap de coexistencia, materializar la generación del
perfil en `$PREFIX` (excepto `nix/`) con journal y rollback, y que `pkg`
opere el perfil del sistema en lugar de solo el perfil de usuario.

Hecho y validado (nivel 2 `recipe-test` y nivel 3 Droidloom, `fails=0`):

- `scripts/termux-nix-activate` en bash: enlaces, conffiles de 3 vías,
  colisiones `fail|keep|replace`, journal TSV con backup, `--dry-run`,
  `--revert`, `--rollback` y `--store` para staging.
- `termux-nix activate|deactivate`; `status` muestra la activación.
- Activación real con `keep`: 221 colisiones conservadas, `hello` ejecuta,
  `deactivate` lo retira. 12 tests nuevos (45 en total).
- Delta de generaciones (`--upgrade-from` con journal activo) y auto-rollback
  en fallo: el journal consolidado revierte el delta (vuelve a A) y luego A.
- `pkg install/remove/upgrade` activan la nueva generación en transacción; si
  la activación falla se revierte el perfil con `nix-env --rollback`.
  Validado en `recipe-test` y Droidloom (`fails=0`). Suite: 56 tests.
- Espacio: store 95M; cierre activado ≈35M (126 store paths reales).

Criterio de aceptación restante:

1. Scripts `postinst/prerm`: primer tramo OK (por paquete, con orden dpkg y
   rollback); faltan shims declarativos y contención de escrituras.
2. Activación del prefijo completo en modo principal: **validada de punta a
   punta en Termux Runtime y en Droidloom** (activar cierre de sistema,
   sistema usable, `pkg install/remove`, `rescue`, `deactivate` y APT
   intacto). En Droidloom el APT ya está cerrado: solo quedan `apt`, `dpkg`
   y `nix` registrados (sesión M8g). En Termux Runtime se activó el mismo
   cierre completo y se validó el ciclo del gestor (M8h); la poda de APT en
   Runtime queda pendiente.

### Siguiente paso

Sesión M8g: el mantenimiento ya no se cuelga (stdin cerrado + `timeout 600`)
y Droidloom corre entero desde el cierre con APT reducido a `apt`/`dpkg`/`nix`.
Pendiente:

- Quinta ronda del crítico sobre `2738739`/`484aeb1` y los cambios de M8g.
- Repetir poda y verificación en Termux Runtime.
- Probar `pkg install/remove` tras la poda (ciclo del gestor Nix sin APT).

Teléfono físico y aarch64 en dispositivo: fuera de alcance por ahora (se
retoman solo si el usuario lo pide). Releases sí está en alcance.

Procedimiento de recuperación si una poda forzada deja el prefijo sin shell:
ejecutar el motor directamente con el bash del store
(`$GEN/bin/bash $PREFIX/nix/bin/termux-nix-activate --prefix ... --generation
... --journal ... --on-collision replace --protect bin/pkg --protect var`).
Detalle en `PROGRESS.md` (M8g).

### Riesgos de M8

- Colisiones con archivos administrados por APT: un enlace de Nix sobre un
  archivo de APT rompe la desinstalación de APT.
- Scripts `postinst/prerm` y alternativas (B5).
- Rollback de conffiles modificados por el usuario.
- Tamaño del cierre activado en `$PREFIX` (espacio).

## M6 (cerrado) — binary cache firmada del catálogo

Cerrado para x86_64; los pendientes están al final. Detalle: `PROGRESS.md`.

Objetivo: que un Termux limpio instale paquetes del catálogo **descargando**
desde nuestra cache, sin compilar (ADR-0008).

Criterio de aceptación:

1. CI genera objetos del store (NAR + narinfo) para un catálogo pequeño
   (`hello`, `ripgrep`, `git`) con el **mismo store path** que produciría el
   Nix del dispositivo.
2. `narinfo` firmados (ed25519) y `nix-cache-info` con
   `StoreDir: /data/data/com.termux/files/usr/nix/store`.
3. En un Termux limpio, con `substituters` y `trusted-public-keys` apuntando
   a la cache, `nix copy --from` / `nix profile install` descarga y ejecuta
   sin builds locales.
4. Un artefacto corrupto o firmado con clave desconocida se rechaza.
5. Publicación en GitHub Releases/Pages **solo con autorización**; en la
   sesión de desarrollo se usan artifacts y una clave efímera.

### Cómo generar los objetos de la cache en CI (resuelto: A′)

En Nix 2.36 el store-dir es un **setting de runtime** (`store`, cuyo default
sale de `NIX_STORE_DIR`/`NIX_STORE`), no una constante de compilación. Por eso
no hay que recompilar Nix para Ubuntu: el runner usa el tarball oficial
2.36.0 con `NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_LOG_DIR` y
`NIX_CONF_DIR` propios, más un prefijo Termux falso
(`/data/data/com.termux/files/usr/bin/{bash,dpkg-deb,...}` → herramientas del
host, creado con `sudo`). Las derivaciones llevan `system = $arch-android`
(setting `system`) y el payload del `.deb` nunca se ejecuta: solo se
desempaqueta con `dpkg-deb -x`, así que un runner x86_64 sirve también para
aarch64.

Paridad verificada en x86_64 (Nix oficial de Ubuntu ↔ `recipe-test`): los
`.drv` y las salidas de hello/libiconv coinciden exactamente en el path.
Detalle y comandos: `PROGRESS.md`, sesión M6.

### Estado de M6

Hecho y verificado:

- `scripts/build-cache.sh`: catálogo → build → firma ed25519 → `nix copy
  --to file://…` + verificación de la cache exportada; `nix-cache-info` con
  el `StoreDir` de Termux.
- `.github/workflows/cache.yml`: matriz x86_64/aarch64, tarball oficial,
  prefijo falso, índice APT, artefacto con cache + clave pública + manifest.
  Run `47983026154` **verde** en ambos arches.
- Sustitución real en `recipe-test` por HTTP: sin builds, tanto con una
  cache local como con el artefacto descargado del run de CI; clave
  desconocida y NAR corrupto rechazados.
- Android real (Droidloom x86_64, Android 17): Nix 2.36.0 instalado desde el
  `.deb` de CI + `libblake3` del overlay; hello y libiconv sustituidos desde
  la cache de CI por HTTP (`adb reverse`) con los mismos store paths, sin
  builds, y `hello` ejecuta `Hello, world!`. Clave desconocida rechazada para
  un output (`lacks a signature by a trusted key`).
- Defecto corregido: el `postinst` no creaba `${PREFIX}/nix/var/nix` y Nix caía
  a un chroot store en `~/.local/share/nix/root`; ahora crea `var/nix` y
  `var/log/nix` (`packages/nix/build.sh`), verificado reinstalando el `.deb`
  del run `47986769477` en Droidloom.

Pendiente:

1. `nix profile install` desde la cache.
2. Publicación en Releases, `substituters` en `nix.conf` y claves reales en
   secrets (Releases sí está en alcance; claves reales con autorización).
3. Teléfono físico y aarch64 en dispositivo: fuera de alcance por ahora,
   solo si el usuario lo pide.

## Entorno de laboratorio

- `termux-runtime` (repo local `~/Develop/C/proot-termux/termux-runtime`,
  versión 0.1.0). Envs locales: solo `recipe-test` (x86_64, instalación
  limpia del .deb) con snapshots `m7-start`/`m8-start`; se conserva hasta
  cerrar el modo principal y luego se poda. Los demás entornos de
  laboratorio (`nix-port`, `nix-port-aarch64`, `smoke-termux-nix`,
  `termux-nix`, `recipe-final`) se borraron para liberar espacio: se
  recrean con `dev/README.md` y los artefactos de CI/Releases.
- Contenedor Docker `termux-nix-builder` (parado) con termux-packages y el
  overlay ya inyectado; se recrea con `scripts/run-docker.sh`.
- Artefactos de CI descargados en `~/Develop/.tmp/termux-nix-build/artifacts-*`
  (temporales, no forman parte del repo).
- Dispositivo real: Droidloom está disponible en este host para
  comprobaciones puntuales (skill `droidloom-launch`); el trabajo normal va
  contra Termux Runtime.
- Comandos de laboratorio: `dev/README.md`.

## Decisiones cerradas

| Decisión | ADR |
| --- | --- |
| Port nativo Bionic, sin glibc/proot para Nix | 0001 |
| Nix 2.36.0 | 0002 |
| Store `$PREFIX/nix/store` | 0003 |
| Single-user, sin daemon | 0004 |
| Sandbox: none default, nix si se puede, proot experimental autorizado | 0005 |
| Restructura del repo y legacy | 0006 |
| Conversión S1 base + S2 selectiva | 0007 |
| CI construye, dispositivo descarga | 0008 |
| Bootstrap mínimo con pasos de cambio de gestor | 0009 |

## Riesgos abiertos

- Dispositivo físico: permisos, SELinux, userns, W^X, espacio.
- Límite de shebang/path con store largo en kernels Android antiguos.
- Conffiles/scripts de mantenimiento y colisiones en la activación completa.
- Tamaño del bootstrap y restricciones de la app Termux.
- Mantenimiento del overlay `libgc`.

## Mapa de documentación

`RESEARCH.md` (evidencia) · `PLAN.md` (fases) · `ARCHITECTURE.md` (diseño
real) · `DEPENDENCIES.md` · `PACKAGE-CONVERSION.md` · `BOOTSTRAP-DESIGN.md` ·
`TESTING.md` + `docs/TESTING-RESULTS.md` · `PROGRESS.md` (bitácora) ·
`BLOCKERS.md` · `REPORT.md` · `docs/adr/` · `docs/ANDROID-CONSTRAINTS.md` ·
`docs/PROOT-SANDBOX.md` · `docs/TERMUX-RUNTIME-FINDINGS.md` ·
`docs/TERMUX-PACKAGES-NOTES.md` · guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).
