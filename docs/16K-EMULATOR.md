# Emulación 16 KiB en `android-emulator`: estado, análisis de kernels y experimento CI

Corte 2026-12-18. Este documento describe el estado **real** del AVD x86_64 con
páginas de 16 KiB, por qué falla la imagen API 35 actual, qué imágenes de API
con punto (`36.1`, `37.0`, …) deben probarse y cómo el workflow
`.github/workflows/android-emulator.yml` ejecuta el experimento de forma
fail-closed. **No se declara ningún resultado de un run que todavía no se ha
ejecutado**: los resultados nuevos se anotarán en `PROGRESS.md` /
`docs/TESTING-RESULTS.md` / `docs/ANDROID-VALIDATION.md` cuando existan logs.
Al corte 2026-12-18 el experimento 16 KiB emulado cerró sin PASS:
`50363603389` falló por `/data` ~800 MB; `50365998007` por assert
`mapper.ranchu`/`hasReadColorBufferDma`; `50368296283` mantuvo el assert con
`AVD_TARGET=unknown` (cmdline-tools rev 12.0); `50371149105` confirmó
cmdline-tools 24/target OK pero el assert persistió; **`50373734861`** (sobre
`69d2f9b`, SystemUI deshabilitado, esperas estables, retry install,
cmdline-tools 24, `/data` 5.8G) logró **69 PASS, 0 FAIL** y luego se colgó en
`nix flake check local trivial` por un **WARNING del kernel**
`maple_tree.h:748` (`commit_merge`/`vma_shrink`/`expand_downwards` durante
`execve` de `bash`, PID 28010) y terminó por **timeout 124**: **NO PASS** por
defecto de la emulación x86_64 `page_shift=14`, no por Nix/Termux Nix. El
`logcat.txt` tiene 1 assert `mapper.ranchu`/`hasReadColorBufferDma` temprano
(detectado por el scan fail-closed, rc=1; no hubo kernel BUG/panic). B22 queda
documentado como limitación de la emulación 16 KiB x86_64 que **no bloquea la
release 4 KiB**; aarch64 físico 16 KiB y APK oficial v0.118.3 siguen pendientes
upstream. Evidencia de este run: `docs/evidence/m20/full-50373734861.log`,
`pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
`termux-install-50373734861.log` e `interim-16k-50373734861.txt`.

## Estado actual (API 35, imagen `google_apis_ps16k`)

Evidencia archivada en `docs/evidence/16k/`:

| Run | Configuración | Resultado |
| --- | --- | --- |
| `50217694942` | `mode=smoke`, 16 KiB, APK Termux master `e2b18af4…` | **success `FAILS=0`** (`manual=0`; `PAGE_SIZE=16384`, Nix 2.36) |
| `50241136261` | `mode=full`, 16 KiB, `-memory 3072` | failure antes de la matriz: `lowmemorykiller: Kill 'com.termux'` (RSS 119 MB) al arrancar |
| `50241988373` | `mode=full`, 16 KiB, `-memory 6144`, 30 s de asentamiento y `-show-kernel` | **failure**: 69 PASS en Fases A/B/C y **kernel BUG** al ejecutar `nix flake check local trivial` |
| `50363603389` | `mode=full`, API 36.1 `google_apis_ps16k`, APK master, `-memory 6144` | booteó (`PAGE_SIZE=16384`, kernel `6.12.38`); **failure** al instalar la APK: userdata de solo ~800 MB (`Requested internal only, but not enough space`), no es BUG de kernel ni fallo del producto |
| `50365998007` | `mode=full`, API 36.1, userdata 4 GiB, APK master | booteó (`PAGE_SIZE=16384`, kernel `6.12.38`, `df /data` 3.8G/2.9G libres); **failure** por assert `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma` en `surfaceflinger`/`RegionSampling` (API 36+ con render software), no por espacio ni BUG de kernel ni de Nix; el workaround de features se probó en `50368296283` sin evitar el assert |
| `50368296283` | `mode=full`, API 36.1, userdata 4 GiB, flags `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`, APK master | **failure**: flags overridden disabled (`emulator.log:6-7`), persiste assert `mapper.ranchu`/`hasReadColorBufferDma` en `logcat.txt` (4 líneas; detectado por scan fail-closed), `avd-config.log` con `AVD_TARGET=unknown`; sin kernel BUG/panic; causa probable `cmdline-tools` rev 12.0 con API decimal; fix `488e68c` (cmdline-tools >=23/24, cache v3) |
| `50371149105` | `mode=full`, API 36.1, cmdline-tools 24.0, target=android-36.1/sysdir OK, `/data` 5.8G/4.8G libres, flags features, APK master | **failure**: booteó (`PAGE_SIZE=16384`, kernel `6.12.38`), persiste el assert `mapper.ranchu`/`hasReadColorBufferDma` y crash-loop de `system_server`; mitigación SystemUI deshabilitada + esperas + cache v4 aplicada para el siguiente intento |
| `50373734861` | `mode=full`, API 36.1, `69d2f9b`, SystemUI deshabilitado, esperas estables, retry install, cmdline-tools 24, `/data` 5.8G/4.7G libres, APK master | **failure final por timeout 124, NO PASS**: `PAGE_SIZE=16384`, kernel `6.12.38`, `sdk=36/release=16`, `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, sysdir OK, `SYSTEMUI_DISABLED=1`, `SYSTEM_STABLE=1`, `adb install` intento 1 Success; **69 PASS, 0 FAIL** (fases A/B/C hasta `nix store gc`/nano/hello) y cuelgue en `nix flake check local trivial`; `emulator.log` con WARNING `maple_tree.h:748` (`commit_merge`/`vma_shrink`/`expand_downwards`, `execve` de `bash`, PID 28010), familia del BUG de emulación `page_shift=14`; `logcat.txt` con 1 assert `mapper.ranchu`/`hasReadColorBufferDma` alrededor del arranque (scan fail-closed rc=1); sin kernel BUG/panic |

Datos del run `50241988373` (`docs/evidence/16k/pagesize-50241988373.log`,
`full-50241988373.log`, `panic-50241988373.txt`):

- AVD API 35 `google_apis_ps16k` x86_64, `PAGE_SIZE=16384` (confirmado).
- Kernel `6.6.50-android15-8-g8adecb593e9b-ab12525588` con `page_shift=14`
  (emulación de páginas de 16 KiB en x86_64): líneas `Linux version ...` y
  `Command line: ... page_shift=14 ...` presentes en
  `panic-50241988373.txt`.
- `full-50241988373.log` termina en `== nix flake check local trivial` tras
  69 PASS; `panic-50241988373.txt` (46 líneas, extracto de `emulator.log` con
  `-show-kernel`) contiene exactamente al inicio:

```
[  275.362834] RIP: 0010:vma_expand+0x249/0x260
...
[  275.384206] Kernel panic - not syncing: Fatal exception
```

y después el arranque del kernel tras el reinicio (`Linux version ...`,
`Command line: ... page_shift=14 ...`). El extracto archivado **no** incluye
`kernel BUG at mm/internal.h:1340!`, ni el stack de llamadas
(`setup_arg_pages`, `load_elf_binary`, `bprm_execve`, `__x64_sys_execve`): esas
líneas son del diagnóstico reportado, no están en el archivo archivado y no se
citan como si lo estuvieran.

Diagnóstico reportado (no verificable en `panic-50241988373.txt`): BUG de la
emulación x86_64 16 KiB por la aserción `MAS_BUG_ON` de `vma_iter_config()` en
`mm/internal.h:1340` desde `setup_arg_pages()` al preparar la pila de `execve`
de `bash`; **no** es una aserción `FAIL` del producto ni un OOM. Con 3072 MB el
problema era lmkd; con 6144 MB se alcanza el flujo normal y el kernel paniquea
de forma determinista. `dmesg` bajo `run-as` está denegado por SELinux
(`klogctl: Permission denied`), por eso `-show-kernel` es necesario para
capturar la traza en `emulator.log`.

Conclusión honesta: en API 35 `google_apis_ps16k`, `mode=full` 16 KiB **no
pasa**; el `mode=full` completo en 16 KiB sigue pendiente de una imagen con un
kernel sin esa aserción (o de aarch64 real).

## Intento API 36.1 (`50363603389`): arranque 6.12 correcto, fallo de espacio de datos

El run `50363603389` (`mode=full`, `api_level=36.1`, `page_size=16k`,
`termux_apk_source=master`) **booteó correctamente** el AVD API 36.1
`google_apis_ps16k` con:

- `PAGE_SIZE=16384`.
- Kernel `6.12.38-android16-5-gbb9513914902-ab13996879`.
- `sdk=36`, `release=16`, `fingerprint=google/sdk_gphone16k_x86_64/emu64xa16k:16/BE4B.251210.005/14574095:userdebug/dev-keys`
  (log externo en `~/Develop/.tmp/m20-16k-run/android-emulator-50363603389-full/pagesize.log`).
- La APK master se construyó y verificó OK (`APK_SIZE=38368400`).

El run **NO es PASS**: falló al instalar la APK master con:

```
adb: failed to install ... android.os.ParcelableException: java.io.IOException: Requested internal only, but not enough space
```

El log del kernel de ese run muestra `userdata` (`/dev/block/vdc`) de solo
`204800 blocks` (~800 MB; `e2fsck: 6657/204800 blocks`). Es un límite de
tamaño de la partición de datos del AVD, **no** un fallo del producto ni el BUG
de kernel 6.6 de API 35; el arranque con kernel 6.12 sí se confirmó.

Corrección aplicada al workflow para el reintento:

- `Create AVD` fija `disk.dataPartition.size=4096M` en
  `$ANDROID_AVD_HOME/nix.avd/config.ini` (crea o actualiza la clave y verifica
  que quedó escrita) y falla si no puede fijarla.
- La cache del AVD pasa a `avd-v2-...` para no restaurar el userdata de
  800 MB de la key v1; el emulador arranca con `-partition-size 4096
  -wipe-data` para crear una imagen de datos nueva de ≥4 GiB.
- `pagesize.log` incluye `df -h /data` para diagnóstico del espacio de datos;
  no se falla por capacidad, solo si `df` falla de verdad.

## Reintento API 36.1 (`50365998007`): userdata 4 GiB OK, fallo por `hasReadColorBufferDma` (API 36+ software)

El run `50365998007` (`mode=full`, `api_level=36.1`, `page_size=16k`,
`termux_apk_source=master`) booteó el AVD con `PAGE_SIZE=16384`, kernel
`6.12.38-android16-5-gbb9513914902-ab13996879` y userdata de 4 GiB correcto
(`df /data`: 3.8G de capacidad, 2.9G libres), pero **falló**:

- En `logcat.txt` aparece repetido
  `F mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
  en `surfaceflinger`/`RegionSampling` (SIGABRT); `system_server` muere y
  `adb install` falla con
  `Failure calling service package: Broken pipe (32)`.
- **No** es fallo de espacio (userdata 4 GiB correcto), ni BUG del kernel
  6.12, ni fallo de Nix/producto.
- Es un bug conocido del emulador/gralloc de API 36+ con render software
  headless (SwiftShader/cpuvulkan), reportado en Google Issue Tracker
  **546200928** y **557246813**.
- Workaround del host aplicado en `Boot AVD`:
  `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`. Hace
  que el host no anuncie `ReadColorBufferDma`, de modo que
  `featureInfo()->hasReadColorBufferDma` queda false en el guest y se evita el
  assert en SurfaceFlinger y system_server/TaskSnapshotPersister. Se aplica
  solo a `PAGE_SIZE=16k` o API ≥ 36 (no cambia API 33/4k), no altera
  kernel/SELinux, y se conservan `-gpu swiftshader_indirect`, `-show-kernel`,
  `-memory 6144`, `-partition-size 4096`, `-wipe-data` y `-accel on`.
- `cmdline-tools` antiguo (rev 12.0) con API decimal puede escribir
  `target=android-0` en `config.ini` y agravar/causar el crash. El workflow
  ahora registra `target=` en `avd-config.log` (subido como artefacto) y emite
  un AVISO si `target=android-0` con API decimal; no bloquea aún porque el
  workaround de features puede funcionar y el AVD arrancó con la imagen
  correcta.
- El step fail-closed revisa también `mapper.ranchu: Assertion failed` /
  `hasReadColorBufferDma`: un crash de gralloc/SurfaceFlinger aunque no tumbe la
  instalación/matriz es FAIL explícito, no PASS. Verificado sobre los
  artefactos reales: `50365998007` tiene el assert en `logcat.txt` (rc=1); el
  `logcat.txt` archivado de `50363603389` también contiene 4 líneas del assert
  (rc=1 con el scan actualizado; su fallo reportado original fue el espacio de
  datos).

## Reintento API 36.1 (`50368296283`): flags de features insuficientes, `AVD_TARGET=unknown` por cmdline-tools antiguo

El run `50368296283` (`mode=full`, API 36.1, userdata 4 GiB, APK master)
incluyó `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`:
los flags se aceptaron pero `emulator.log:6-7` los muestra overridden
disabled, y **persiste** el mismo assert
`mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
en `logcat.txt` (el step fail-closed lo detectó correctamente y marcó FAIL; no
es PASS ni BUG de kernel 6.12/Nix).

Dato clave del artefacto `avd-config.log`: `AVD_TARGET=unknown` (`config.ini`
sin `target=`). Documentación/búsqueda verificada indica que `cmdline-tools`
antiguo (el runner ubuntu-24.04 trae rev 12.0) **no soporta API con punto**
(`36.1`): configura mal el AVD (target ausente/`android-0`) y causa el crash
gfxstream/mapper. Referencias: limitación de `cmdline-tools` 12.0 con API
decimal y Google Issue Tracker 546200928.

Corrección aplicada al workflow:

- En `Create AVD`, para API decimal (`*.*`) se selecciona un `avdmanager` de
  `cmdline-tools` **>= 23**: primero se intenta instalar `cmdline-tools;24.0`
  con el `sdkmanager` existente (`--sdk_root="$SDK"`) y se busca
  `bin/avdmanager` bajo `$SDK/cmdline-tools/*` cuyo `Pkg.Revision` tenga
  major >= 23; si no aparece, se descarga y extrae el zip oficial
  `commandlinetools-linux-17093898_latest.zip` (172 MB,
  `https://dl.google.com/android/repository/commandlinetools-linux-17093898_latest.zip`,
  contiene `cmdline-tools/`) en `$RUNNER_TEMP/cmdline-tools-24` y se usa su
  `bin/avdmanager` con `ANDROID_SDK_ROOT=$SDK`.
- `avd-config.log` (subido como artefacto) registra la revisión de
  cmdline-tools usada (`CMDLINE_TOOLS_REVISION`), el `AVDMANAGER` elegido, el
  `AVD_TARGET` y el `AVD_IMAGESYSDIR` (`image.sysdir.1`/`sysdir`) del
  `config.ini` (parser tolera espacios opcionales alrededor de `=`, formato
  real `image.sysdir.1 = system-images/...`). La validación prefiere
  `image.sysdir.1` apuntando a
  `system-images/android-${API}/google_apis_ps16k/x86_64` (el esperado de
  `AVD_IMAGE`): `avdmanager` nuevo puede no escribir línea `target=`, así que
  su ausencia con `image.sysdir.1` correcto **no** invalida el AVD y se
  registra como OK; solo `target=android-0` o `image.sysdir.1` ausente/no
  coincidente emiten AVISO claro (sin PASS). Si `target=android-36.1` aparece,
  se registra OK junto al sysdir.
- El fallback por `python3 -m zipfile -e` hace `chmod +x` sobre
  `.../cmdline-tools/bin/*` tras extraer (zipfile no preserva el bit +x) para
  que `find_recent_avdmanager` encuentre `avdmanager` ejecutable.
- Se mantienen los flags de features actuales (no hicieron daño; pueden
  seguir), `-partition-size 4096`, `-wipe-data`, `-gpu swiftshader_indirect`,
  `-show-kernel`, `-memory 6144` y `-accel on`; la cache del AVD pasa a
  `avd-v3-...` para no reutilizar el AVD v2 con target malo.

El siguiente intento con estos mismos inputs fue `50371149105` (cache v3,
cmdline-tools 24): ver sección siguiente. No se declara PASS de `mode=full`
16 KiB hasta que exista un run que termine `FAILS=0` con la APK instalada,
`AVD_TARGET=target=android-36.1` (o esperado) y la matriz completa.

## Reintento API 36.1 (`50371149105`): cmdline-tools 24/target OK, assert de gralloc persiste; mitigación SystemUI

El run `50371149105` (`mode=full`, API 36.1, APK master) arrancó con
`cmdline-tools` 24.0, `target=android-36.1`, `sysdir` correcto, `/data` con
5.8G de capacidad y 4.8G libres, kernel `6.12.38-android16-5-gbb9513914902-ab13996879`
y `PAGE_SIZE=16384`. La APK llegó a instalarse parcialmente, pero el run
**falló**:

- Persiste el assert
  `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
  en `surfaceflinger`/`RegionSampling` pese a
  `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`
  (overridden disabled en `emulator.log`).
- El crash-loop reinicia `system_server`; `adb install`/la espera de
  `run-as bash` falla (`Install Termux` failure) y el step fail-closed marca
  rc=1 (detecta el assert). **No es PASS** ni fallo del kernel 6.12/Nix: es el
  bug conocido del emulador/gralloc de API 36+ con render software (Google
  Issue Tracker 546200928/557246813).
- El listener `RegionSamplingThread` que dispara el assert lo registra
  SystemUI. Como es un AVD headless sin UI, se aplica una mitigación de entorno
  (sin tocar kernel/SELinux): deshabilitar SystemUI.

Mitigación aplicada al workflow:

- En `Boot AVD`, para `PAGE_SIZE=16k` o API >= 36, tras `sys.boot_completed=1`:
  `adb shell pm disable-user --user 0 com.android.systemui` reintentando hasta
  30 veces con `sleep 2`; si no se logra, falla cerrado con mensaje claro.
- Espera fail-closed de sistema estable: `adb shell service check package`
  debe contener `found` y el PID de `surfaceflinger` debe existir y mantenerse
  constante ~12 s (6 muestras × 2 s, deadline 180 s); si no se logra, falla
  cerrado.
- `sys.user.0.ce_available` best-effort: se registra; si la propiedad existe y
  no es `true`/`1`, se espera hasta 60 s; si no existe, no se falla.
- `pagesize.log` registra `SYSTEMUI_DISABLED`, `SYSTEM_STABLE`
  (PID/ticks) y `SYSCE_AVAILABLE`.
- En `Install Termux`, antes de `adb install -r` se espera a que
  `service check package` devuelva `found` (hasta 60 × 2 s); `adb install -r`
  se reintenta hasta 3 veces solo si el error es
  `Broken pipe`/`Can't find service`/`Failure calling service package`,
  registrando cada intento en `termux-install.log` y fallando si persiste. No
  se oculta ningún fallo: el scan fail-closed permanece.
- Cache del AVD a `avd-v4-...` para evitar el AVD v3 contaminado por el
  crash-loop; se conservan flags de features, `cmdline-tools >=23/24`,
  `-partition-size 4096`, `-wipe-data`, `-show-kernel`, `-memory 6144` y
  `-accel on`.

Límite de la mitigación: deshabilitar SystemUI no valida la UI/SystemUI de
API 36; sí valida shell/Nix/kernel/páginas de 16 KiB en headless. El teléfono
físico real sigue siendo la referencia para SELinux/seccomp y UI/gestor real.
El siguiente reintento con estos cambios fue `50373734861` (sobre `69d2f9b`,
cache v4): ver sección siguiente. No se declara PASS de `mode=full` 16 KiB
hasta que exista un run que termine `FAILS=0` con la APK instalada, el scan
fail-closed en verde y la matriz completa.

## Cierre 16 KiB emulado x86_64 (`50373734861`): 69 PASS, WARN de kernel y timeout 124

El run `50373734861` (`mode=full`, API 36.1, `page_size=16k`, bootstrap m19,
APK master `e2b18af…`, `release_tag=m19`, sobre `69d2f9b`) arrancó y validó el
entorno:

- `PAGE_SIZE=16384`, kernel `6.12.38-android16-5-gbb9513914902-ab13996879`,
  `sdk=36/release=16`; `pagesize.log` con `SYSTEMUI_DISABLED=1`,
  `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true` y `df -h /data` 5.8G con 4.7G
  libres.
- `avd-config.log` con `CMDLINE_TOOLS_REVISION=24.0`,
  `AVD_TARGET=target=android-36.1`, `AVDMANAGER` y
  `AVD_IMAGESYSDIR=system-images/android-36.1/google_apis_ps16k/x86_64/`.
- `termux-install.log`: `adb install -r` intento 1/3 `Success`.
- `pagesize.log`: Nix 2.36.0 y ELF64 LOAD >=16 KiB PASS (56 segmentos;
  `RESULTADO: FAILS=0`).

Resultado final: **failure por timeout 124, NO PASS**.

- `full-50373734861.log`: **69 PASS, 0 FAIL** (fases A/B/C hasta `nix store
  gc`/nano/hello) y termina en `== nix flake check local trivial`; el check se
  cuelga.
- `emulator.log` registra **WARNING del kernel** `maple_tree.h:748` en
  `commit_merge`/`vma_shrink`/`expand_downwards` durante `execve` de `bash`
  (PID 28010; `vma_expand` -> `relocate_vma_down` -> `setup_arg_pages` ->
  `load_elf_binary`), típico de la emulación x86_64 con `page_shift=14`
  (familia del BUG anterior, ahora WARN en kernel 6.12.38); el proceso queda
  colgado hasta `timeout` (exit 124). **No es fallo de Nix/Termux Nix.**
- `logcat.txt` contiene además 1 assert `mapper.ranchu`/`hasReadColorBufferDma`
  alrededor del arranque (19:44:39) pese a los flags de features; el scan
  fail-closed lo detecta (rc=1). **No hubo kernel BUG/panic.**

Evidencia archivada: `docs/evidence/m20/full-50373734861.log` (10104 B, sha256
`d2cca26e…21c52`), `pagesize-16k-50373734861.log` (1091 B, sha256
`c789efc1…92ad84`), `avd-config-50373734861.log` (423 B, sha256
`278196c1…4eef6a`), `termux-install-50373734861.log` (66 B, sha256
`e415db2d…70e0f5`) e `interim-16k-50373734861.txt` (2181 B, sha256
`aac807fb…a4a118a`).

### Cierre honesto de B22

La emulación x86_64 de páginas de 16 KiB sigue **defectuosa en el kernel**:
en API 35/6.6.50 se observó kernel BUG/panic en `vma_expand` durante
`nix flake check local trivial` (`50241988373`); en API 36.1/6.12.38 la misma
familia se manifiesta como WARNING `maple_tree.h:748` y cuelgue hasta timeout
(`50373734861`), además de un assert `mapper.ranchu` en `logcat.txt` temprano.
No hay PASS de `mode=full` 16 KiB emulado y no se atribuye a Nix ni al producto.
Esta limitación de la emulación **no bloquea la release 4 KiB** (validada junto
al resto de la matriz); la validación en **aarch64 físico 16 KiB** y con la APK
oficial v0.118.3 sigue **pendiente upstream** (B22).

## Análisis de kernels por imagen de API

Datos de imagen/kernel verificados hasta el corte (no sustituyen a la
ejecución del experimento):

| Imagen `google_apis_ps16k;x86_64;android-…` | Kernel esperado | `vma_iter_config` / `MAS_BUG_ON` | Emulador mínimo |
| --- | --- | --- | --- |
| `android-35` | `6.6.50-android15` (confirmado en `50241988373`: `panic-50241988373.txt` con `Linux version` y `Command line: ... page_shift=14`; `pagesize-50241988373.log` no trae `kernel=`) | Conserva la aserción: kernel panic en `mode=full` | — |
| `android-36` | `6.6.66` (esperado; confirmar con `uname -r`) | Conserva `MAS_BUG_ON`: mismo riesgo de BUG, no es la vía esperada | — |
| `android-36.1` | `6.12.38-android16-5-gbb9513914902-ab13996879` (confirmado en `50363603389`; arrancó el AVD, sin PASS de `mode=full`; `50373734861` llegó a 69 PASS y se colgó por WARNING `maple_tree.h:748`, timeout 124) | En 6.12 `vma_iter_config` ya no tiene la aserción, pero la emulación x86_64 16 KiB sigue defectuosa en el kernel (WARNING `maple_tree.h:748`/cuelgue en `execve` de `bash`) | emulador `>= 35.4.9` |
| `android-37.0` | `6.12.x` (esperado; confirmar con `uname -r`) | En 6.12 `vma_iter_config` ya no tiene la aserción | emulador `>= 37.2.11` |
| `android-37.2` | `6.12.x` (esperado; confirmar con `uname -r`) | En 6.12 `vma_iter_config` ya no tiene la aserción | emulador último estable |

El workflow instala el paquete `emulator` último estable del SDK (no fija
versión); con el estado de release notes verificado el 2026-12-18 la rama
estable incluye 37.3.x, que cumple los mínimos anteriores. No se fija versión
salvo que un run demuestre que hace falta.

El workflow ahora acepta `api_level` entero 1–99 o decimal con punto y construye
`AVD_IMAGE=system-images;android-${API};google_apis_ps16k;x86_64` tal cual
(p. ej. `android-36.1`). `pagesize.log` registra además `kernel=` (`uname -r`)
y `fingerprint=` (`ro.build.fingerprint`) junto a `arch`, `sdk` y `release`,
para distinguir sin ambigüedad kernels 6.6 de 6.12 en el artefacto. El kernel
6.12 esperado **no** es un PASS automático del workflow: se verifica
manualmente en `pagesize.log` del run como criterio de aceptación (el step
fail-closed solo comprueba ausencia de BUG/panic/kill en los logs).

## Riesgo de lmkd (no se oculta)

En imágenes `ps16k` x86_64 36/37 con ~3 GB de RAM hay un riesgo reportado
upstream de que `lmkd` mate `com.termux` (como ya pasó en `50241136261` con
API 35 y 3072 MB). El workflow ya usa `-memory 6144` en 16 KiB, espera 30 s de
asentamiento tras el arranque y conserva `-show-kernel`. No se reduce memoria
ni se silencia el kill: `Collect evidence` (`if: always()`) genera
`logcat.txt`/`dmesg.txt` antes del step final fail-closed, y ese step revisa
`emulator.log`, `logcat.txt` y `dmesg.txt` (si existe) buscando
`kernel BUG at`, `Kernel panic`, `mm/internal.h`, `lowmemorykiller`/`lmkd` y
kills/`Reclaim` de `com.termux` (solo tags `lmkd`/`lowmemorykiller` con padding
variable y OOM del kernel `Killed process N (com.termux)`; una mención de
`ActivityManager` a `com.termux` no dispara el FAIL). Falla si aparece
cualquiera de ellos y también si falta o está vacío `emulator.log` o
`logcat.txt` (fail-closed, sin PASS falso).

## Alternativas descartadas

- **Alterar el kernel** (p. ej. `panic_on_oops=0`, desactivar
  `page_size_emulation`, parches al GKI): cambiaría el objeto de validación y
  podría convertir un BUG del kernel en corrupción silenciosa o un PASS falso.
  No se añaden flags que alteren el kernel; `-show-kernel`, `-memory 6144` y
  `-accel on` se mantienen.
- **Ocultar o reclasificar el fallo** (ignorar `mm/internal.h`/panic, marcar
  SKIP, reintentar hasta pasar, o considerar éxito los 69 PASS previos): el
  `mode=full` no completó `nix flake check local trivial`, así que no es PASS.
- **Asumir que API 36 arregla el BUG**: API 36 usa 6.6.66, que conserva
  `MAS_BUG_ON`; la vía esperada es 6.12 (API 36.1/37.x), a confirmar con el
  experimento.
- **Usar el teléfono físico o DroidLoom en lugar del AVD**: decisión del
  usuario 2026-12-14 (M11), la matriz funcional va por CI con AVD; el teléfono
  físico queda para SELinux/seccomp reales, no como laboratorio por defecto.
- **Validar en aarch64 real**: no hay dispositivo aarch64 16 KiB disponible;
  x86_64 `ps16k` **emula** 16 KiB (`page_shift=14`) y no modela el kernel de un
  teléfono real. El resultado del experimento no se extrapola a aarch64.

## Experimento CI exacto a ejecutar

El primer intento con estos inputs (`50363603389`) verificó el arranque
API 36.1/kernel 6.12; `50365998007` confirmó userdata 4 GiB correcto y el
assert `hasReadColorBufferDma`; `50368296283` mantuvo el assert y mostró
`AVD_TARGET=unknown` por cmdline-tools rev 12.0; `50371149105` confirmó
cmdline-tools 24.0/target=android-36.1/sysdir OK y que el assert persiste
incluso con los flags de features. El run **`50373734861`** (`69d2f9b`, cache
v4, SystemUI deshabilitado + esperas estables + retry install) obtuvo **69
PASS, 0 FAIL**, pero se colgó en `nix flake check local trivial` por WARNING
`maple_tree.h:748` de la emulación x86_64 16 KiB y terminó por **timeout 124,
sin PASS**; ver "Cierre honesto de B22". No se lanza `workflow_dispatch` ni
push desde la sesión que preparó este cambio. Los inputs son:

- `mode=full`
- `api_level=36.1`
- `page_size=16k`
- `termux_apk_source=master`
- `termux_app_commit=e2b18af452cd4a67e349e85a2de74b226613717b` (default pineado)
- `release_tag=m13` (default) o el release vigente que se indique; no afecta a
  la comprobación de kernel.

Fallback documentado si `android-36.1` no está disponible en el repositorio
del SDK: repetir con `api_level=37.0` (requiere emulador `>= 37.2.11`, que el
runner instala como último estable) y, si hiciera falta, `api_level=37.2`.
Cada intento debe registrar `pagesize.log` con `kernel=` y `fingerprint=`.

## Criterios PASS / FAIL del experimento

PASS solo si se cumplen **todos**:

1. El step `Verify AVD page size` termina con `PAGE_SIZE=16384` dentro del AVD
   y, en revisión manual del `pagesize.log` del run, `kernel=6.12.x` (no
   `6.6.x`) y el `fingerprint`/`sdk` corresponden a la imagen solicitada. El
   workflow registra `kernel=` y `fingerprint=` pero no convierte el kernel
   6.12 en PASS automático; esa comprobación es criterio manual del run.
2. `emulator.log`, `logcat.txt` y `dmesg.txt` (si existe) existen y el step
   fail-closed confirma que no contienen `kernel BUG at`, `Kernel panic`,
   `mm/internal.h`, `lowmemorykiller`/`lmkd`, kills de `com.termux` ni
   `mapper.ranchu: Assertion failed`/`hasReadColorBufferDma`.
3. El modo `full` termina con `FAILS=0` y la matriz completa incluye
   `nix flake check local trivial` ejecutado sin crash (no vale quedarse en los
   69 PASS previos al check).
4. La APK master se construyó/verificó en el run (ELF LOAD ≥16 KiB, bootstrap
   `2026.02.12-r1`, `zipalign -P 16`) y `termux_apk_source=master` no usó el
   fallback `run-as`.
5. En `pagesize.log` de API ≥ 36 o `16k`, `SYSTEMUI_DISABLED=1` y
   `SYSTEM_STABLE=1` (sistema estable tras deshabilitar SystemUI); falla
   cerrado si SystemUI no se puede deshabilitar o el sistema queda inestable.
6. En revisión manual de `avd-config.log` del run con API decimal,
   `CMDLINE_TOOLS_REVISION` es >= 23 y `AVD_IMAGESYSDIR`
   (`image.sysdir.1`/`sysdir`) apunta a `system-images/android-36.1/google_apis_ps16k/x86_64`
   (o al esperado de `AVD_IMAGE`). No se exige línea `target=` si
   `image.sysdir.1` es correcto (avdmanager nuevo puede omitirla); si
   `AVD_TARGET=target=android-36.1` aparece, se registra OK, pero
   `target=android-0` o sysdir ausente/no coincidente no es PASS aunque el
   resto pase.

Es FAIL si:

- El kernel reportado es 6.6.x (imagen API 35/36), aunque el run llegue a
  ejecutar parte de la matriz.
- Aparece kernel BUG/panic, `mm/internal.h`, o lmkd/lowmemorykiller mata
  `com.termux` (en `emulator.log`, `logcat.txt` o `dmesg.txt`).
- Falta o está vacío `emulator.log`/`logcat.txt`, o falta `PAGE_SIZE=16384`
  (fail-closed, sin PASS falso).
- En API decimal, `avd-config.log` muestra `CMDLINE_TOOLS_REVISION` < 23,
  `AVD_TARGET=target=android-0` o `AVD_IMAGESYSDIR` ausente/no coincide con la
  imagen pedida: configuración de AVD inválida por cmdline-tools antiguo (run
  `50368296283`), FAIL de entorno y no PASS. La ausencia de línea `target=` no
  es FAIL por sí sola si `image.sysdir.1` es correcto.
- El job falla por una aserción de la matriz, un paso de red/build/APK o
  infraestructura; se reporta como FAIL con su causa, no se confunde con PASS.
  En particular, `Requested internal only, but not enough space` al instalar la
  APK (userdata insuficiente, run `50363603389`) es FAIL de entorno: no es PASS
  ni se atribuye al kernel; se reintenta con la partición de datos ≥4 GiB.
  El assert `mapper.ranchu: ... hasReadColorBufferDma` en
  `surfaceflinger`/`RegionSampling` (run `50365998007`, API 36+ render
  software) también es FAIL de entorno/emulador, no de Nix ni del kernel; se
  reintenta con el workaround de features.
- `Install Termux` falla y `adb install -r` no completa tras los reintentos
  permitidos (`termux-install.log`), o `SYSTEMUI_DISABLED=1`/`SYSTEM_STABLE=1`
  no aparecen en `pagesize.log` para API ≥ 36/16k (fail-closed).
- `nix flake check local trivial` no llega a ejecutarse/completarse.

Un PASS del experimento será válido **para esa imagen x86_64 emulando 16 KiB
con emulador último estable**; no demuestra Android 15 API 35 ni un kernel de
dispositivo aarch64 real, ni el flujo con la APK oficial v0.118.3 (B22).

## Límites

- **Emulación, no dispositivo**: `page_shift=14` en x86_64 emula páginas de
  16 KiB; la imagen `ps16k` y el kernel GKI de emulador no equivalen al kernel
  de un teléfono Android real ni a Android 15 API 35.
- **No valida aarch64 real**: la alineación ELF ≥16 KiB de la APK master se
  verifica estáticamente por ABI, pero la ejecución 16 KiB en aarch64 real
  sigue pendiente (B22).
- **API decimal de preview**: `36.1`/`37.x` son versiones de imagen con punto;
  su disponibilidad y kernel pueden cambiar entre revisiones del SDK/emulador.
  El `uname -r` y `fingerprint` del run mandan.
- **Riesgo lmkd**: en 16 KiB emulado con GMS de fondo la presión de memoria es
  real; un kill de `com.termux` es FAIL (no se oculta con más memoria sin
  registrarlo ni se interpreta como éxito).
- **Seccomp/SELinux**: el AVD no reproduce el seccomp del teléfono físico
  (B20); estas pruebas no sustituyen la validación de dispositivo.

## Fuentes

- Evidencia local del corte: `docs/evidence/16k/README.md`,
  `docs/evidence/16k/full-50241988373.log`,
  `docs/evidence/16k/pagesize-50241988373.log`,
  `docs/evidence/16k/panic-50241988373.txt`, y en `docs/evidence/m20/`:
  `pagesize-16k-50363603389.log`, `interim-16k-50363603389.txt`,
  `pagesize-16k-50365998007.log`, `interim-16k-50365998007.txt`,
  `pagesize-16k-50368296283.log`, `avd-config-50368296283.log`,
  `interim-16k-50368296283.txt`, `full-50373734861.log`,
  `pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
  `termux-install-50373734861.log`, `interim-16k-50373734861.txt`; estado en
  `docs/ANDROID-VALIDATION.md` y `BLOCKERS.md` (B22).
- Google Issue Tracker del assert `hasReadColorBufferDma` en emulador API 36+
  con render software: https://issuetracker.google.com/issues/546200928 y
  https://issuetracker.google.com/issues/557246813 (verificados 2026-12-18).
- Workflow y pasos citados: `.github/workflows/android-emulator.yml`.
- Documentación Android de páginas de 16 KiB (verificada 2026-12-18):
  https://developer.android.com/guide/practices/page-sizes
- Notas de release del Android Emulator (verificadas 2026-12-18; mínimo de
  RAM de 4 GB para API 37 en 36.6.11, rama estable 37.2/37.3):
  https://developer.android.com/studio/releases/emulator
- Issue upstream de Termux sobre soporte 16 KiB (verificado 2026-12-18):
  https://github.com/termux/termux-app/issues/5156
