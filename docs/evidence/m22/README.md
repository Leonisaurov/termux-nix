# Evidencia M22 (corte 2026-12-22/23 UTC)

Logs y JSON de CI utilizados por `docs/M22-REPORT.md`,
`docs/M22-ROADMAP.md`, `PROGRESS.md` y `HANDOFF.md`. Los `.log` se versionan
con `git add -f` por la regla general de `.gitignore`. No incluye
credenciales ni datos personales. Los archivos `-FAIL.*` conservan corridas
fallidas reales (no se convierten en SKIP ni se borran).

| Archivo / directorio | Run(s) | Contenido |
|---|---|---|
| `legacy-zlib-51065099055/` | `51065099055` | fixture S2 zlib 1.3.2 reproducible x86_64/aarch64 (dos builds, bundles, outPaths y NAR) |
| `pacman-51067615941/` | `51067615941` | comparación APT/Pacman firmada e importación selectiva, ambas arquitecturas |
| `bench-baseline-m21-51074595862.{log,json}` | `51074595862` | benchmark baseline M21 (3 reps válidas, 22 ops, fixtures omitidos) |
| `candidate-bench-51202273947.{log,json}` | `51202273947` | benchmark candidato `v0.4.0-m22-rc1` (3 reps, 22 ops comparables) |
| `pre3/` | `51173980232` | P1 S2 pre3 x86_64/aarch64 (113 PASS por arquitectura, base del binding multiarch) |
| `smoke/swap-51156613585.{log,json}`, `smoke/swap-51173331474.{log,json}` | `51156613585`, `51173331474` | smoke MicroVM: swap portable, HOME, `/dev/ptmx` con `--pty`; wrapper 1/2 GiB |
| `smoke/swap-51271120530-4096M.{log,json}` | `51271120530` | sonda `MemTotal=3998464 kB`, sin cgroup/swap, 4096M efectivos; swap sigue PASS |
| `final/p0-fresh-x86_64-51202258208.log` | `51202258208` | P0 fresco AVD x86_64 4 KiB: 95 PASS, 0 FAIL/SKIP |
| `final/p0-migrate-x86_64-51202258208.log` | `51202258208` | migración M21→candidato AVD: 31 PASS, 1 SKIP honesto del baseline E1 |
| `final/p0-microvm-aarch64-51202258208-FAIL.{log,json}` | `51202258208` | P0 MicroVM rc1 con 1 GiB: 24 FAIL/70 PASS; timeouts + estado incoherente, causa raíz corregida en harness |
| `final/p0-microvm-aarch64-51250276023.{log,json}` | `51250276023` | P0 MicroVM rc1 4 GiB, timeouts acotados (`skip_avd=true`) — resultado final en el informe |
| `final/s2-p1-x86_64-51202263907.log` | `51202263907` | P1 S2 12/12 en AVD x86_64 (113 PASS, 0 SKIP) |
| `final/s2-p1-aarch64-51222877465.{log,json}` | `51222877465` | P1 S2 12/12 en MicroVM aarch64 4 KiB 2 GiB (113 PASS, 0 SKIP, SELinux enforcing) |
| `final/m22decl-x86_64-51202269315.log` | `51202269315` | gate declarativo AVD pre-locks finales (63 PASS) |
| `final/m22decl-x86_64-51218186993.log` | `51218186993` | gate declarativo AVD con locks finales 95c626 (63 PASS, FAILS=0) |
| `final/m22decl-aarch64-51222881673-FAIL.{log,json}` | `51222881673` | declarativo MicroVM rc1 con 2 GiB: FAIL 8 (OOM sysroot + rollback 1200 s TCG) |
| `final/m22decl-aarch64-51246393723-FAIL.{log,json}` | `51246393723` | declarativo MicroVM rc1 con 4 GiB: FAIL 3 (`signal 9` intermitente en builders triviales; rollback ya pasó) |
| `final/m22decl-aarch64-51272491438.{log,json}` | `51272491438` | declarativo MicroVM aarch64 8 GiB: PASS 59 PASS/0 FAIL/0 SKIP, SELinux enforcing |
| `final/retention-51213566263-{summary.json,report.json,orphans.txt}` | `51213566263` | auditoría retención: 48 snapshots, 12957 NAR, 0 faltantes, plan 7799 huérfanos, `deleted=0` |
| `final/remote-flake-51213561459.log` | `51213561459` | flake remoto oficial multiarch: `RESULTADO: FAILS=0 SKIPS=0` (agregador 95c626f, snapshots finales) |
| `final/candidate-v0.4.0-m22-rc1.{json,json.sig}`, `final/pin-termux-nix-v0.4.0-m22-rc1.{json,json.sig}` | `51213877587` | candidato anterior rc1 firmado (histórico, verificado localmente) |
| `final/rc2-bootstrap/` | `51309020712`, `51309025825` | bootstraps rc2: manifiestos/firmas/sha256 verificados, script bootstrap y claves públicas |
| `final/candidate-v0.4.0-m22-rc2.{json,json.sig}`, `final/pin-termux-nix-v0.4.0-m22-rc2.{json,json.sig}` | `51310187220` | candidato final rc2 firmado (verificado localmente; metadatos en Release rc2 por tope de 1000 assets de catalog-snapshots) |
| `final/p0-fresh-x86_64-51310237420.log` | `51310237420` | P0 fresco rc2 AVD x86_64 4 KiB: PASS 95 PASS/0 SKIP (`RESULTADO: FAILS=0`) |
| `final/p0-migrate-x86_64-51310237420.log` | `51310237420` | migración M21→rc2 AVD x86_64 4 KiB: PASS 31 PASS/1 SKIP honesto (baseline E1 no reproducido) |
| `final/nix2176-diag-x86_64-51323546503.log` | `51323546503` | diagnóstico AVD (commit `50e38ff` con bloque DIAG temporal; **no es gate**): `nix build -vvvv` muestra `got EOF` → `killing process 7741` → `builder failed due to signal 9 (Killed)` en `termuxpkgs-resource-dir` con 8 GiB y 5,6 GB libres; el reintento inmediato pasa. Prueba de `NixOS/nix#2176` (Nix manda SIGKILL tras EOF de coreutils), no OOM ni timeout |
| `final/m22decl-x86_64-51324890890-FAIL.log` | `51324890890` | AVD declarativo rc2 sobre `1d0752d`: 62 PASS funcionales y 2 reintentos `AVISO-NIX2176` correctos, pero 1 FAIL por hash `termuxpkgs` del checkout (`523ae931…` tras `4541fc1`) != snapshot rc2 (`ecf36329…`); corregido con revert `c743323` y parche archivado; se conserva como fallo real |
| `final/m22decl-x86_64-51326194694.log` | `51326194694` | AVD declarativo rc2 final sobre `c743323`: PASS 63 PASS/0 FAIL/0 SKIP, `RESULTADO: FAILS=0`; 2 reintentos `AVISO-NIX2176` (resource-dir/sysroot) registrados; `termuxpkgs` ecf363 coincide con snapshot rc2 |
| `final/s2-p1-x86_64-51325661911-FAIL.log` | `51325661911` | AVD P1 S2 rc2 sobre `1d0752d`: 13 FAIL porque el wrapper NixOS/nix#2176 reproduce stderr después de stdout y `tail -n1` de `nix build ... 2>&1` tomaba `copying path ...` como outPath; `426b33f` ancla los parsers a `^/...nix/store/...`; fallo real conservado |
| `final/s2-p1-x86_64-51326886033.log` | `51326886033` | AVD P1 S2 rc2 final sobre `426b33f`: PASS 113 PASS/0 SKIP/0 FAIL, `RESULTADO: FAILS=0`; parsers anclados, sin reintentos #2176 en este run |
| `final/s2-p1-aarch64-51326886033.{log,json}` | `51326886033` | MicroVM aarch64 4 KiB P1 S2 rc2 final: PASS 109 PASS/0 SKIP/0 FAIL, `exit_code=0`, SELinux enforcing verificado, 1 reintento `AVISO-NIX2176` en `termuxpkgs-sysroot` |
| `final/m22decl-aarch64-51326208447.{log,json}` | `51326208447` | MicroVM aarch64 4 KiB declarativo rc2 final sobre `c743323`: PASS 59 PASS/0 SKIP/0 FAIL, `exit_code=0`, SELinux enforcing verificado, 4 reintentos `AVISO-NIX2176` en `termuxpkgs-sysroot` |
| `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}` | `51310237420` | P0/E1–E7 MicroVM aarch64 4 KiB rc2: **FAIL 7 / 87 PASS / 0 SKIP** (`exit_code=7`, sin timeout, SELinux enforcing): `pkg install vim/neovim/git/ripgrep` cayó por timeout NAR 10 s (`termux-tree-sitter-0.27.3-aarch64`, caché off 60 s), cascada `pkg remove vim` y coexistencia Bionic; causa `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` (no #2176) |

Límites: teléfono físico aarch64 B6 desconectado; 16 KiB sin PASS operativo;
slice funcional Pacman `wireshark-qt` no construido (BLOQUEADO en
`docs/M22-PACMAN-16K-REPORT.md`); fallos MicroVM TCG conservados en `-FAIL.*`.
La hipótesis inicial de OOM para los `signal 9` con 2–8 GiB fue refutada por
el diagnóstico `51323546503`: es `NixOS/nix#2176` (Nix 2.36 manda SIGKILL
tras el EOF prematuro de coreutils en builders `bash -c` de toolchain); el
diff de fix (`4541fc1`, `exit $?` en `mkToolchainDerivation`) está en
`docs/patches/nix2176-mktoolchain-exit.patch` (revertido del árbol en
`c743323` para conservar el hash `ecf36329…` del snapshot rc2) y requiere
nuevo snapshot/bootstrap; el harness rc2 (`1d0752d`, parsers P1 anclados en
`426b33f`) reintenta solo ese patrón en toolchain y registra `AVISO-NIX2176`
en los logs de gate. **P0 MicroVM rc2 `51310237420` es FAIL 7/87 PASS** por
timeouts NAR de 10 s causados por `NIX_PROFILE_DL_OPTS` hardcodeado en
`scripts/termux-nix` (no #2176; ver `docs/M22-REPORT.md` §7.5), conservado en
`final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`; no se oculta ni se
convierte en SKIP. Optimizaciones post-rc1 (`120801e`, `829bb51`, `256fc2d`,
`52a2610`, `c9fab97`, `1ad7d69`) están en rc2; ver `docs/M22-REPORT.md`
§7.3–§7.5 y §10.
