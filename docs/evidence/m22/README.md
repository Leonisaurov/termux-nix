# Evidencia M22 (corte 2026-12-22/23 UTC)

Logs y JSON de CI utilizados por `docs/M22-RC3-REPORT.md` (rc3),
`docs/M22-REPORT.md` (rc2 histórico), `docs/M22-ROADMAP.md`, `PROGRESS.md`
y `HANDOFF.md`. Los `.log` se versionan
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
| `final/candidate-v0.4.0-m22-rc3.{json,json.sig}`, `final/pin-termux-nix-v0.4.0-m22-rc3.{json,json.sig}` | `51407683797` | candidato rc3 firmado: 10 fuentes, `not_stable=true`, latest `v0.3.0-m21`, agregador `2ddc4c83…`; verificado localmente con `candidate-manifest.py verify`+openssl |
| `final/rc3-bootstrap/` | `51402170090`, `51402179689` | bootstraps rc3: `e4ac1178…`/`43e5c4f8…`, manifiestos/firmas/sha256 verificados, `termux-nix 803.78403d953b1a` |
| `final/rc3-snapshot/` | `51403900674`, `51406459060`, `51407677781` | `termux-multiarch-latest.json` firmado (agregador `2ddc4c83…`), índices `snapshots-{x86_64,aarch64}.json` con entradas `release=catalog-snapshots-2` y diff de retención `retention-index-diff.txt` (2 snapshots antiguos no pinneados retirados; rc2/M21 protegidos) |
| `final/remote-flake-51409507489.log` | `51409507489` | flake remoto rc3: `RESULTADO: FAILS=0 SKIPS=0` sobre agregador `2ddc4c83…`, snapshots `faec40c8…`/`9967d7e2…` |
| `final/retention-51409519369-{summary.json,report.json,orphans.txt}` | `51409519369` | retención rc3: 50 snapshots, 12 963 NAR alcanzables, 0 faltantes, 7 799 huérfanos candidatos, `orphans_complete=true`, `missing_indices=0`, `deleted=0` |
| `final/p0-fresh-x86_64-51409466724.log` | `51409466724` | P0 fresco rc3 AVD x86_64 4 KiB: PASS 97 PASS/0 SKIP (`RESULTADO: FAILS=0`); valida defaults 60/300/5/0 sin NIX_CONFIG, fixture E5, E2 y glibc |
| `final/p0-migrate-x86_64-51409466724.log` | `51409466724` | migración M21→rc3 AVD x86_64: PASS 31 PASS/1 SKIP honesto (baseline E1 no reproducido) |
| `final/p0-microvm-aarch64-51409466724-FAIL.{log,json}` | `51409466724` | P0 MicroVM rc3 FAIL 7/89 PASS: descarga E2 ya pasó, pero harness sin `--pty` dio `opening pseudoterminal master: No such file or directory`; corregido en `7062dd5` |
| `final/p0-microvm-aarch64-51445974855-FAIL.{log,json}` | `51445974855` | P0 MicroVM rc3 con `--pty`: FAIL 3/94 PASS; E2/E5 pasaron y el rootfs de 3072 MB se llenó (`No space left on device` en `nix profile upgrade --all` y `gencat`); rootfs subido a 6144 MB en `3a208c3` |
| `final/p0-microvm-aarch64-51468742631-FAIL.{log,json}` | `51468742631` | P0 MicroVM rc3 con rootfs 6 GiB y `--pty`: FAIL 1/96 PASS; solo `glibc/bin/gencat` leía stdin del PTY y agotaba dos `timeout 60`; corregido con `</dev/null` en `0f6be35` (binario aarch64 verificado rc=0/36 B bajo `qemu-aarch64` con EOF) |
| `final/s2-p1-x86_64-51409483154.log` | `51409483154` | P1 S2 rc3 AVD x86_64: PASS 113 PASS/0 SKIP/0 FAIL (`RESULTADO: FAILS=0`), sin reintentos #2176 |
| `final/s2-p1-aarch64-51409483154.{log,json}` | `51409483154` | P1 S2 rc3 MicroVM aarch64 4 KiB: PASS 109 PASS/0 SKIP/0 FAIL, `exit_code=0`, SELinux enforcing, sin reintentos #2176 |
| `final/m22decl-x86_64-51409492938-FAIL.log` | `51409492938` | declarativo rc3 AVD FAIL 6: `flake.nix` seguía declarando agregador rc2 `95c626f9…` pese a lock S2; usó flake viejo sin `exit $?` -> `signal 9` en sysroot y cascada; corregido en `7062dd5` |
| `final/m22decl-aarch64-51409492938-FAIL.{log,json}` | `51409492938` | declarativo rc3 MicroVM FAIL 3 por la misma causa (`flake.nix` con agregador rc2); evidencia conservada |
| `final/m22decl-x86_64-51445981195.log` | `51445981195` | declarativo rc3 AVD final sobre `7062dd5`: PASS 63 PASS/0 SKIP/0 FAIL, sin reintentos #2176 |
| `final/m22decl-aarch64-51445981195.{log,json}` | `51445981195` | declarativo rc3 MicroVM final: PASS 59 PASS/0 SKIP/0 FAIL, `exit_code=0`, SELinux enforcing, sin reintentos #2176 |
| `final/candidate-bench-rc3-51409500793.{log,json}` | `51409500793` | benchmark rc3 vs baseline M21: `BENCH FAILS=0`, 4 intentos válidos/3 seleccionados, 22 ops, 0/22 regresiones >15% (activación −92.9..−93.6%) |
| `final/p0-microvm-aarch64-51504552199.{log,json}` | `51504552199` | P0/E1–E7 MicroVM aarch64 4 KiB rc3 final sobre `0f6be35` (`skip_avd=true`): **PASS 97 PASS/0 SKIP/0 FAIL**, `exit_code=0`, SELinux enforcing, `pty=true`, `max_rss_kb=4491420`, sin reintentos #2176; rootfs 6 GiB y `gencat </dev/null` |
| `audit-2026-12-26.md` | — | auditoría técnica final M22 sobre `201bd6d`: 3 defectos corregidos (compactación de journal y rollback, `--restore` sin `state/`, recuperación automática ante fallo de `pkg`), 5 tests de regresión; 200 tests OK en 9 módulos + perf aislado OK; evidencia Sprint 8 física intacta; sin promoción/tags/pins cambios |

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

**Cierre RC3:** todos los gates alcanzables rc3 quedaron verdes con evidencia
en esta carpeta (`p0-*51504552199*`, `s2-p1-*-51409483154`, `m22decl-*-51445981195`,
`candidate-bench-rc3-51409500793`, `remote-flake-51409507489`,
`retention-51409519369`, `rc3-bootstrap/`, `rc3-snapshot/`,
`candidate-v0.4.0-m22-rc3.*`). Los `-FAIL` rc3 documentan solo fallos de
iteración de harness (sin `--pty`, rootfs 3072 MB, `gencat` bajo PTY y
`flake.nix` con agregador rc2), corregidos antes de los PASS finales; no se
borró ni convirtió ningún fallo. `releases/latest` sigue `v0.3.0-m21`.

**Auditoría final 2026-12-24:** firmas/sha256/pin y Pages reverificados en
local; `repo-sync` programado `51324933075` (plan TUR cross-source) queda como
hallazgo POST-RELEASE sin impacto en bytes rc3. Ver
`docs/M22-RELEASE-READINESS-AUDIT.md`.

**Promoción estable 2026-12-24:** `v0.4.0-m22-rc3` promovida a
**`v0.4.0-m22`** estable con autorización explícita sin rebuild; 11 assets
idénticos a rc3, tag en `78403d953b1a`, workflow `51550949781` (creación del
release con token de usuario tras 403 del token de Actions en `51550795899`),
lint final y pin `pins/termux-nix-v0.4.0-m22.json`. Evidencia:
`final/stable-v0.4.0-m22.json`; límites B6/B22/Pacman/B13-B14/B2 sin
cambios. `v0.4.0-m22-rc3` y anteriores permanecen intactos.
