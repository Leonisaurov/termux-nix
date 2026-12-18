# Evidencia del teléfono físico SM-G781U — bootstrap m18 (2026-12-18)

Copia versionada y sanitizada de la evidencia capturada en el teléfono
aarch64 SM-G781U (Android 13 SDK 33, aarch64, SELinux `Enforcing` verificado
por `adb shell`, Seccomp 2, `PAGE_SIZE=4096`) durante la validación del
bootstrap **m18** aarch64 `2d9bb67ea29fcc5d23a2048b787dde27f5d6f432544f128062ab3e5749921094`.
Los originales viven en el dispositivo bajo `$HOME/m18-validate/` y
`$HOME/m18-syscall-probe.json`; estos ficheros se copiaron a
`~/Develop/.tmp/termux-nix-m18-*` en el host y no contienen claves, tokens ni
identificadores del dispositivo.

| Fichero | Origen en el teléfono | sha256 |
| --- | --- | --- |
| `validate-clean.log` | `$HOME/m18-validate/validate-clean.log` | `05b3e70bd652b5646ed52e9def5a79ade67d9f5b6654711cd4051f4bce746f51` |
| `bench.log` | `$HOME/m18-validate/bench.log` | `775b83dc093e2698372627d70c9dfedb4311d57600ee9cb5b0073537b7297a06` |
| `bench.tsv` | `$HOME/m18-validate/bench.tsv` | `c5e4d6291a33ee927917f13c78e795bf630562ca1ef0fc94ce1509ab0a8491dd` |
| `syscall-probe.json` | `$HOME/m18-syscall-probe.json` | `02983be4a7568ff67d6c481fb9b1e9533d71ad60fae83d0d69de1dd50f3b47d6` |

- `validate-clean.log`: ejecución limpia de
  `dev/device-validate-m13.sh --with-interrupt` → `RESULTADO: FAILS=0`
  (63 PASS, 1 SKIP: SELinux no legible por permisos de la app; el estado
  `Enforcing` se verificó por `adb shell`), incluidas transacciones
  `pkg`/`nix profile`, firmas de caché, flake remoto y SIGKILL con
  recuperación.
- `bench.log` / `bench.tsv`: `ci/android-bench.sh` sobre el bootstrap m18 →
  `RESULTADO: BENCH OK` (17 operaciones; tiempos del teléfono físico).
- `syscall-probe.json`: sonda `dev/device-syscall-probe.py` con syscalls
  letales confirmadas (`openat2`, `fchmodat2`, `clone3`, `open_tree`,
  `move_mount`, landlock, `epoll_pwait2`, `io_uring_setup`, `rseq`,
  `futex_waitv`).

`phone-unavailable-2026-12-18.log` guarda la comprobación literal de que el
dispositivo no estaba conectado al iniciar la sesión posterior (el usuario lo
desconecta a propósito), por lo que la medición dedicada de shebang/paths
largos (B6/P2-07) y el benchmark de un bootstrap nuevo en teléfono quedan
**BLOQUEADOS por hardware no disponible**, con el comando exacto para
retomarlos.
