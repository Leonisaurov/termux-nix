# Evidencia AVD 16 KiB x86_64 — `mode=full` APK Termux master

Corte 2026-12-18. AVD API 35 `google_apis_ps16k` x86_64 (kernel
`6.6.50-android15-8-g8adecb593e9b-ab12525588`, `page_shift=14` emulando
páginas de 16 KiB; `PAGE_SIZE=16384` confirmado). APK construida en CI desde
`termux/termux-app` commit `e2b18af452cd4a67e349e85a2de74b226613717b`.

| Run | Configuración | Resultado |
| --- | --- | --- |
| `50217694942` | smoke master 16 KiB | **success `FAILS=0`** (`manual=0`, Nix 2.36, hello firmado) |
| `50241136261` | full master 16 KiB, `-memory 3072` | failure antes de la matriz: `lowmemorykiller: Kill 'com.termux'` (rss 119 MB) al arrancar; `logcat.txt` + `termux-16k-upstream.log` del run |
| `50241988373` | full master 16 KiB, `-memory 6144`, espera 30 s de asentamiento y `-show-kernel` | **failure**: 69 PASS en Fases A/B/C (bootstrap normal, pkg/nix profile, nano, reinstall, upgrade no-op, perfil alt, nix shell/run/search/eval/repl, GC) y **kernel BUG** al ejecutar `nix flake check local trivial` |

`full-50241988373.log` (180 líneas, 69 PASS) termina en
`== nix flake check local trivial` y muestra `building '…-termux-nix-trivial-check.drv'`.
`panic-50241988373.txt` (emulator.log con `-show-kernel`) contiene:

```
[  275.284867] ------------[ cut here ]------------
[  275.285990] kernel BUG at mm/internal.h:1340!
[  275.287060] invalid opcode: 0000 [#1] PREEMPT SMP PTI
[  275.288179] CPU: 0 PID: 25902 Comm: bash ...
[  275.293718] RIP: 0010:vma_expand+0x249/0x260
...
 setup_arg_pages+0x56b/0x780
 load_elf_binary+0x426/0xf20
 bprm_execve+0x39d/0x6b0
 do_execveat_common+0x2e9/0x370
 __x64_sys_execve+0x39/0x50
...
[  275.384206] Kernel panic - not syncing: Fatal exception
```

Causa: BUG del kernel GKI 6.6.50-android15 **bajo emulación de páginas de
16 KiB en x86_64** (`page_shift=14`): `vma_expand()` (mm/internal.h:1340)
desde `setup_arg_pages()` al preparar la pila de un `execve` de `bash`
(lanzado por `nix flake check` para el builder trivial). No es una aserción
FAIL del producto ni OOM (con 3072 MB el OOM/lmkd mataba antes de empezar; con
6144 MB se supera y el BUG aparece de forma determinista). `dmesg` dentro de
`run-as` está denegado por SELinux (`klogctl: Permission denied`), por eso se
añadió `-show-kernel` en AVD 16 KiB para capturar la traza; `pagesize.log`
confirma `PAGE_SIZE=16384 (esperado=16384)`. No se declara PASS del
`mode=full` completo en 16 KiB; el límite es de la emulación x86_64 16 KiB
(kernel/imagen `google_apis_ps16k`) y el flujo normal con APK oficial
v0.118.3 sigue roto upstream (B22). aarch64 real 16 KiB sigue pendiente.
