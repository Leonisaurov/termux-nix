# Siguientes pasos en dispositivo físico y AVD 16 KiB

Documento operativo para cuando `tx status` detecte el teléfono SM-G781U
(Termux oficial/custom accesible por el puente `tx`, skill `termux-bridge`).
No se ha ejecutado todavía en dispositivo en esta ronda: todo resultado queda
pendiente de log real. No usar root, `pm clear`, desinstalar Termux ni tocar
SELinux/seccomp; el usuario puede desconectar el teléfono, así que cada prueba
es reanudable y deja log en disco.

## 0. Comprobar dispositivo (fail-closed)

```bash
tx status
# alternativa: adb devices | grep -q RFCNB036HWV
```

Si `tx status` no ve el dispositivo, **no** se inventa un resultado: se registra
`BLOQUEADO` con el comando y la salida, y se reintenta cuando el usuario
reconecte. Antes de empezar, comprobar el entorno de la app y del bootstrap:

```bash
tx exec 'id; uname -m; getconf PAGE_SIZE; cat /proc/self/status | grep ^Seccomp:; command -v nix && nix --version'
# SELinux desde la app suele dar "Permission denied"; se lee desde adb shell:
adb shell getenforce
```

Esperado en el teléfono: `uid` de app (no 0), `aarch64`, `Seccomp: 2`,
`SELinux: Enforcing`, kernel `4.19.113`, `PAGE_SIZE=4096`. El gestor de esa
Termux es `pacman` (no APT/DPKG); no ejecutar `pkg update` de APT asumiendo
otro entorno.

## 1. Transferir scripts al teléfono

```bash
mkdir -p ~/Develop/.tmp/device-m13
adb push dev/device-validate-m13.sh /data/local/tmp/device-validate-m13.sh
adb push dev/device-syscall-probe.py /data/local/tmp/device-syscall-probe.py
adb push ci/android-bench.sh /data/local/tmp/android-bench.sh
tx exec 'mkdir -p $HOME/m13-validate && cp /data/local/tmp/device-validate-m13.sh /data/local/tmp/device-syscall-probe.py /data/local/tmp/android-bench.sh $HOME/m13-validate/ && chmod 755 $HOME/m13-validate/*.sh $HOME/m13-validate/*.py && ls -l $HOME/m13-validate'
```

Si SELinux impidiera leer `/data/local/tmp` desde Termux, copiar el contenido
con una sesión de Termux (`tx new`/`tx send` en trozos ≤4000 B) y verificar
`sha256sum` contra el host antes de ejecutar. No continuar con copias
parciales.

## 2. Sonda seccomp (`dev/device-syscall-probe.py`)

Se ejecuta antes de la matriz para confirmar el filtro real del teléfono:

```bash
tx exec 'python3 $HOME/m13-validate/device-syscall-probe.py --json' \
  | tee ~/Develop/.tmp/device-m13/syscall-probe.json
```

La sonda lanza cada syscall en un subproceso. Se espera que `openat2` y
`fchmodat2` (y `clone3`, `open_tree`, `move_mount`, landlock, `epoll_pwait2`,
`io_uring_setup`, `rseq`, `futex_waitv`) sean **letales** con SIGSYS; no usar
`--require-graceful openat2,fchmodat2` porque la expectativa es que maten. El
valor de regresión es que el Nix parcheado (rev.2) y las operaciones reales de
la matriz sobrevivan sin `Bad system call`.

## 3. Matriz M13 reanudable (`dev/device-validate-m13.sh`)

```bash
tx exec --timeout-ms 7200000 \
  'bash $HOME/m13-validate/device-validate-m13.sh --with-interrupt' \
  2>&1 | tee ~/Develop/.tmp/device-m13/launch.log
```

El script se re-ejecuta con `setsid` y escribe en disco
`$HOME/m13-validate/validate.log` (estado en
`$HOME/m13-validate/state/done`). Si `tx` se corta o el usuario desconecta el
teléfono, relanzar **el mismo comando**: los pasos con marcador se saltan por
reanudación. Leer el avance y el cierre:

```bash
tx exec 'tail -n 40 $HOME/m13-validate/validate.log'
tx exec 'grep -E "^(FAIL:|RESULTADO:)" $HOME/m13-validate/validate.log; echo rc-log=$?'
tx exec 'cat $HOME/m13-validate/validate.log' > ~/Develop/.tmp/device-m13/validate.log
```

Criterio PASS: `RESULTADO: FAILS=0` en el log del teléfono, con `uid` de app,
`SELinux Enforcing`, `Seccomp: 2`, `manager=nix` y snapshots antes/después
coherentes. Los `SKIP` honestos (p. ej. interrupción no solicitada) se
registran; no rellenar con suposiciones. Para no repetir el test destructivo
de SIGKILL a `pkg install git`, lanzar sin `--with-interrupt` si solo se
reanuda; con la opción es una sola transacción agrupada.

## 4. Benchmark físico con `ci/android-bench.sh`

Con el prefijo ya instalado por la matriz (o si falta, `android-bench.sh`
invoca `$HOME/android-full.sh --install-only` si está en `$HOME`), medir los
tiempos reales del teléfono:

```bash
tx exec --timeout-ms 7200000 \
  'RELEASE_TAG=m13 bash $HOME/m13-validate/android-bench.sh -o $HOME/m13-validate/bench.tsv' \
  2>&1 | tee ~/Develop/.tmp/device-m13/bench.log
tx exec 'cat $HOME/m13-validate/bench.tsv' > ~/Develop/.tmp/device-m13/bench.tsv
tx exec 'tail -n 20 $HOME/m13-validate/bench.log'
```

Salida esperada: TSV `operation<TAB>seconds<TAB>notes`, resumen legible y
`RESULTADO: BENCH OK` (o `BENCH FAILS=N`). Usar `TERMUX_NIX_TIMING=1` lo fuerza
el propio script. Los tiempos del teléfono aarch64 (kernel 4.19) no son
comparables con el AVD x86_64; sirven como línea base física y para detectar
regresiones de `pkg`/`nix profile`/activación.

## 5. Evidencia a archivar

- `syscall-probe.json` y `validate.log` con `FAILS=0` (o `FAIL:` concretos).
- `bench.tsv` y `bench.log`.
- `adb shell getenforce`, `tx exec 'id; uname -m; getconf PAGE_SIZE'`.
- Copiar al informe solo resúmenes; no pegar tokens del puente (`tx token`).

## 6. AVD Android 15+ y páginas de 16 KiB (CI, sin ejecución aún)

Estado: **pendiente de ejecución**. El workflow
`.github/workflows/android-emulator.yml` añade el input opcional
`page_size` (`4k` default | `16k`). Hechos con fuente:

- `x86_64` **no soporta** páginas de 16 KiB nativas. Cuttlefish/emulador las
  emulan con el kernel 6.6 GKI y `page_size_emulation` (`page_shift=14`).
  Fuente: <https://source.android.com/docs/core/architecture/16kb-page-size/getting-started-cf-x86-64-pgagnostic>.
- Android 15 (API 35) publica imágenes de emulador experimentales de 16 KB
  para x86_64 y arm64-v8a; se seleccionan en el SDK Manager como
  *Google APIs Experimental 16 KB Page Size* y se arrancan con la imagen
  `system-images;android-35;google_apis_ps16k;x86_64` (la variante `ps16k`).
  Fuente: <https://developer.android.com/guide/practices/page-sizes#16kb-emulator>.
  La comprobación oficial es `adb shell getconf PAGE_SIZE` → `16384`
  (`https://developer.android.com/guide/practices/page-sizes#test`).
- No se usa un flag `-page-size` inventado: la página la fija la imagen
  `ps16k`. `page_size=16k` exige `api_level >= 35` y falla en cerrado si el
  AVD devuelve otro `PAGE_SIZE`.
- Si la imagen `ps16k` no está disponible, el AVD no arranca o
  `getconf PAGE_SIZE` no da 16384, el job **FAIL** y deja el log en
  `pagesize.log`; no hay PASS falso. `ci/android-pagesize.sh` comprueba dentro
  de Termux `PAGE_SIZE`, la alineación `LOAD` de los ELF64 del bootstrap
  (≥ 0x4000) y la ejecución real de `nix --version` y `nix-store --version`
  (reporta rc/stderr si el linker rechaza un ELF por alineación).

Dispatch para probar API 35 / 16 KiB (cuando el orquestador lo lance):

```bash
gh workflow run android-emulator.yml \
  -f api_level=35 -f page_size=16k -f mode=smoke -f release_tag=m13
# API 35 con páginas de 4 KiB:
gh workflow run android-emulator.yml \
  -f api_level=35 -f page_size=4k -f mode=smoke -f release_tag=m13
# Matriz funcional completa en Android 15 16 KiB:
gh workflow run android-emulator.yml \
  -f api_level=35 -f page_size=16k -f mode=full -f release_tag=m13
```

Artefactos del run: `android-emulator-<run_id>-<mode>` con `pagesize.log`,
`emulator.log`, `smoke.log`/`full.log`/etc. `smoke` y `seccomp` usan el
bootstrap extraído en `~/nixboot/usr`; `full`/`bench`/`m15`/`s2` instalan el
bootstrap normal en el prefijo antes de la comprobación de binarios.
