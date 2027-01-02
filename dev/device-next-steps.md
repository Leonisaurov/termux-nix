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
# alternativa: adb devices | grep -q ANON-DEVICE-01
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

## 7. B6 — longitud de store paths / shebang (TX, sin `run-as`)

Estado: **BLOQUEADO por hardware no disponible (2026-12-18)**. El intento del
2026-12-18T06:27Z registró `adb devices -l` vacío y `tx status` →
`tx: no hay dispositivo adb online` en
`docs/evidence/m18/phone-unavailable-2026-12-18.log`. La APK oficial de Termux
no es debuggable (propiedad upstream de la APK oficial), así que no se usa
`run-as`: transferir y ejecutar con TX (uid de Termux), invocando el script
con `bash` porque Android no tiene `/usr/bin/env`.

El script ejecuta las sondas por `execve` directo desde `python3` en un
proceso hijo (`os.execve`, sin `os.execvp`/`env`/`sh`/`bash` ni fallback
POSIX ante `ENOEXEC`) y valida antes un control negativo obligatorio con
intérprete inexistente; si falta `python3` o el control no falla, reporta
`SHEBANG_EXECUTOR=skip|unavailable` y ambas sondas quedan honestas (`skip` o
fallo, nunca `ok`). Con el ejecutor verificado mide:
- `SHEBANG_EXECUTOR`: `direct:python3-os.execve (control negativo fallo como esperado)`.
- `SHEBANG_LIMIT`: longitud máxima de intérprete que ejecuta por `execve`
  directo, por búsqueda binaria determinista con rutas sintéticas bajo `$WORK`
  (tope de sondeo 512; si lo alcanza añade `SHEBANG_LIMIT_NOTE`).
- `SHEBANG_STORE`: busca un bash real en
  `$PREFIX/nix/store/*-termux-bash-*/bin/bash` (o `*-bash-*`) y ejecuta por
  `execve` directo un script con ese shebang; si no hay bash real en el store,
  simula bajo `$WORK` una ruta con la longitud derivada del candidato
  realista `$PREFIX/nix/store/<32>-termux-bash-5.3.20-aarch64/bin/bash`,
  verificando que la longitud construida coincide con `SHEBANG_STORE_LEN`. Si
  no puede medir (sin intérprete, sin `python3` o control fallido) reporta
  `skip`/`failed` con motivo; nunca `ok` falso. `SHEBANG_STORE_SOURCE`
  (`real`/`simulated`) y `SHEBANG_STORE_PATH` documentan la ruta usada.
- `SHEBANG_LONG` (sonda sintética previa) queda solo como dato informativo.
  La sonda sintética de límite usa `/system/bin/sh` y, solo si no existe en
  el host Linux, `/bin/sh` (en el teléfono siempre es `/system/bin/sh`); el
  candidato del store no cambia.

Corregido localmente: sintaxis, `--help`, `--json --out` en directorio con
espacios, `env -i` sin `TMPDIR` y `TMPDIR` inválido (fallback a
`$PREFIX/tmp` con `mkdir -p`, sin escribir en `/tmp`), error claro para
`--out` sin valor, y verificación directa en Linux: intérprete symlink de
300 chars falla por `execve`, control negativo falla como esperado,
`SHEBANG_LIMIT` coincide con el límite real del host (~253/255), y el store
simulado da `ok` <= límite y `failed` > límite. Falta la ejecución en el
teléfono.

Comandos exactos cuando `tx status` detecte el SM-G781U:

```bash
sha256sum scripts/device-validate.sh
adb push scripts/device-validate.sh /data/local/tmp/device-validate.sh
tx exec 'mkdir -p $HOME/b6-validate && cp /data/local/tmp/device-validate.sh $HOME/b6-validate/device-validate.sh && chmod 755 $HOME/b6-validate/device-validate.sh && sha256sum $HOME/b6-validate/device-validate.sh'
mkdir -p ~/Develop/.tmp/device-b6
tx exec --timeout-ms 300000 'PREFIX=/data/data/com.termux/files/usr; TMPDIR=/data/data/com.termux/files/usr/tmp; PATH=/data/data/com.termux/files/usr/bin:/system/bin:/system/xbin:$PATH; export PREFIX TMPDIR PATH; bash $HOME/b6-validate/device-validate.sh --out $HOME/b6-validate/device-validate.txt' 2>&1 | tee ~/Develop/.tmp/device-b6/run.log
tx exec 'cat $HOME/b6-validate/device-validate.txt' > ~/Develop/.tmp/device-b6/device-validate.txt
tx exec 'sha256sum $HOME/b6-validate/device-validate.txt; id; uname -m; getconf PAGE_SIZE; grep ^Seccomp: /proc/self/status' | tee ~/Develop/.tmp/device-b6/env.log
adb shell getenforce | tee ~/Develop/.tmp/device-b6/selinux.txt
```

- Comprobar que el `sha256sum` remoto del script coincide con el local antes
  de ejecutar. Si Termux no puede leer `/data/local/tmp`, usar `tx new` y
  `tx send` en trozos ≤4000 B revalidando el sha256 final.
- `tx exec` sin login puede no incluir `$PREFIX/bin` en `PATH`: por eso se
  exportan `PREFIX`, `TMPDIR` (con ruta absoluta, sin expandir `$PREFIX`
  dentro del mismo `export`) y `PATH` en el comando. `tx exec` admite como
  máximo 300000 ms; el script es corto. El script además usa `$PREFIX/tmp`
  como fallback si `TMPDIR` falta o no es escribible.
- `SELinux` desde la app puede devolver `?`; se lee con `adb shell getenforce`
  (esperado `Enforcing`).
- No usar `pm clear` ni borrar `$HOME/b6-validate`; es reanudable. El script
  crea el directorio padre de `--out` y escribe con `*.tmp` + `mv`.

Criterio de cierre (solo con ejecución real): `UID` de app (no root),
`SHEBANG_EXECUTOR` en modo directo verificado con control negativo,
`SHEBANG_LIMIT` numérico `>= SHEBANG_STORE_LEN`, `SHEBANG_STORE=ok`
(evidencia real si existe bash en store; si no, simulado con ruta y longitud
verificadas y documentadas en `SHEBANG_STORE_SOURCE`/`SHEBANG_STORE_PATH`;
un `skip` justificado por falta de entorno/dispositivo no cierra B6), y sin
fallos relevantes en el resto del informe. No se exige `SHEBANG_LONG=ok`
(es solo informativo). Archivar `run.log`, `device-validate.txt`, `env.log` y
`selinux.txt` en `docs/evidence/b6/` con un README que indique fecha UTC y
sha256 del script y del informe. Sin esa evidencia B6 sigue BLOQUEADO.
