# TESTING.md

Matriz de pruebas con **niveles de evidencia diferenciados**. Una prueba en un
nivel no implica la del siguiente. Nunca se marca `validado` sin salida real.

## Niveles

| Nivel | Dónde | Qué prueba | Qué no prueba |
| --- | --- | --- | --- |
| 1. Estático | host | compilación, `readelf`/`llvm-readelf`, DT_NEEDED, ABI, RUNPATH, símbolos, rutas absolutas, ausencia de glibc/host | ejecución |
| 2. Termux Runtime | Linux host | ejecución funcional en un userland Termux genuino (Bionic + linker Android) | restricciones SEAndroid/kernel de un teléfono |
| 3. Android emulado | emulador Android | servicios Android, kernel, restricciones del sandbox de apps | hardware real |
| 4. Dispositivo físico | Termux oficial en Android | validación final sin root ni PRoot | nada: es el oráculo final |

## Comandos de nivel 1

```sh
readelf -h  bin/nix
readelf -l  bin/nix | grep INTERP
readelf -d  bin/nix | grep -E 'NEEDED|RPATH|RUNPATH'
nm -D      bin/nix | grep ' U '
# fallar si aparece glibc, /nix/store de otro proyecto o rutas del host
```

Criterio: ELF aarch64/x86_64 Android, `PT_INTERP=/system/bin/linker64`,
sin `libc.so.6`/`ld-linux-*`, sin RUNPATH fuera de `$PREFIX`/store propio.

## Nivel 2: suite de Nix en Termux Runtime

Nix 2.36 ya corre su suite funcional con store no estándar
(`tests/functional/common/vars.sh` fija `NIX_STORE_DIR=$TEST_ROOT/store`).
Infraestructura necesaria: bash, coreutils, jq, git, tar, xz, busybox
(opcional), `nix` compilado. `sandbox = false`, `build-users-group =`,
`substituters =`.

Subconjunto mínimo recomendado (nombres de `tests/functional`):

- store/paths: `path-from-hash-part.sh`, `short-path-literals.sh`,
  `absolute-path-literals.sh`, `eval-store.sh`, `read-only-store.sh`,
  `path-info.sh`, `store-info.sh`
- build: `build.sh`, `add.sh`, `add-scanning.sh`, `parallel.sh`, `check.sh`,
  `repair.sh`
- GC: `gc.sh`, `gc-closure.sh`, `gc-concurrent.sh`, `selfref-gc.sh`,
  `lang-gc.sh`
- perfiles: `nix-profile.sh`, `user-envs.sh`
- NAR/DB: `nars.sh`, `export.sh`, `export-graph.sh`, `dump-db.sh`,
  `db-migration.sh`, `register-validity.sh`
- firmas/cache: `signing.sh`, `binary-cache.sh`, `binary-cache-compression.sh`,
  `referrers.sh`, `optimise-store.sh`

Se saltan automáticamente los tests que necesitan daemon, ssh, sandbox o
`/bin/sh` (no existe en Termux). Hay que documentar cuáles se saltaron y por
qué.

## Pruebas funcionales mínimas del producto

- arranque del gestor; evaluación de expresiones; registro de store paths
- creación/lectura de la DB; derivación mínima; descarga desde binary cache
- validación de firmas; instalación/resolución/ejecución de paquetes
- actualización, desinstalación, generaciones, rollback, GC
- conservación de datos y conffiles
- interrupción de transacciones; concurrencia; recuperación
- rechazo de artefactos corruptos
- ausencia de dependencias del host
- funcionamiento sin el gestor anterior (modalidad principal)

## Nivel 4: script de validación en dispositivo

Cuando no haya teléfono disponible, se entrega un script reproducible que
recoja en una sola ejecución: `getprop` (ABI, API, SELinux), `uname`,
`readlink -f $PREFIX`, capacidades (userns, exec en app data), versiones,
`nix doctor`, tests funcionales y logs. El resultado se marca `PENDIENTE DE
VALIDACIÓN FÍSICA` hasta que se ejecute en un teléfono.

## Registro de resultados

Cada resultado va a `PROGRESS.md` o `docs/TESTING-RESULTS.md` con: fecha,
entorno (commit de Termux Runtime, arch), comando literal, salida, y
clasificación: PASS / FAIL / SKIP (motivo) / BLOQUEADO (evidencia).
