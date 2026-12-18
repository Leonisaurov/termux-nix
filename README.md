# Nix for Termux

Port **nativo** de [Nix](https://github.com/NixOS/nix) a **Termux oficial sobre
Android** (Bionic), con el store dentro del directorio escribible de Termux, y
un ecosistema de paquetes basado en el catálogo nativo de Termux.

No es "ejecutar la distro Nix dentro de Termux": es adaptar Nix para que sea el
gestor de paquetes de Termux. Sin glibc, sin PRoot/chroot, sin root, sin
sustituir la app oficial de Termux.

## Estado (corte 2026-12-18 final; bootstrap `m18` x86_64
`397a4624…b004` / aarch64 `2d9bb67e…1094`). Producto publicado y validado de
punta a punta en AVD/CI y **teléfono físico aarch64** desde M10.1 (2026-12-13;
Release estable `m10.1`) y con M13–M16 verificados con límites:

- M13 validado en AVD x86_64 (`mode=full` `50153305530`, `FAILS=0`, fase D
  v1→v2/conffiles/migración/GC/concurrencia) y **en teléfono físico aarch64
  SM-G781U** (Android 13 SDK 33, aarch64, SELinux Enforcing por adb shell,
  Seccomp 2, PAGE_SIZE 4096): bootstrap m18 aarch64 `2d9bb67e…1094` por swap
  firmado (prefijo anterior `usr-n`, home conservado);
  `dev/device-validate-m13.sh --with-interrupt` **`RESULTADO: FAILS=0`** (63
  PASS, 1 SKIP SELinux por permisos de app; log
  `$HOME/m18-validate/validate-clean.log`) con pkg update/install/remove/
  rollback, nix profile add/remove/rollback, pkg rollback ripgrep, upgrade
  no-op, perfil adicional, GC, `nix profile upgrade --all` compartido (rc=0,
  sin actualizaciones pendientes), firmas de caché (`nix store verify
  --sigs-needed 1` hello/ripgrep/jq), flake remoto `tarball+https` con
  `narHash` y jq firmado, SIGKILL de `pkg install git` + recuperación y
  `nix-store --verify --check-contents`; sonda syscall en
  `$HOME/m18-syscall-probe.json`. Límite: el upgrade real v1→v2 sobre perfil
  compartido se verificó en AVD (`50153305530`); en teléfono fue `nix profile
  upgrade --all` no-op.
- Rendimiento AVD x86_64 (`mode=bench` `50194438466`, `BENCH OK`, bootstrap
  `m18`): `pkg_upgrade_noop` 0.370/0.386 s, `activation_noop` 0.328 s,
  `pkg_install_hello_cold` 8.202 s, `pkg_install_ripgrep_cold` 6.565 s,
  `nix_profile_add_ripgrep` 4.697 s; objetivos 1–3/1–5 s aún no alcanzados en
  install/profile add. **Benchmark físico m18 `BENCH OK`**: `pkg_update`
  5.119 s, `hello_cold` 27.446 s (plan 8.276/delta_scan 8.307/link 4.744/
  compact 3.562), `ripgrep_cold` 25.740 s, `git_deps_cold` 26.050 s,
  `pkg_upgrade_noop` 2.459/2.434 s, `resolve_flake_hello` 0.231 s,
  `pkg_reinstall_hello` 10.930 s, `remove_ripgrep` 25.130 s, `ripgrep_warm`
  25.684 s, `remove_hello` 24.319 s, `pkg_rollback` 21.135 s,
  `nix_profile_add_ripgrep` 20.657 s, `activation_activate/noop`
  1.540/1.539 s (`noop_check` 1.001/0.998 s), `nix_store_gc` 0.596 s; el
  teléfono ejecuta scripts del bootstrap m18 (sin optimizaciones `5731c56`) y
  es más lento que AVD x86_64.
- S2: **`s2-ripgrep` es `verified-s2` vigente solo en x86_64 4 KiB**, con
  binding completo verificado (`5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, scripts y
  patchelf 0.19.3 `38861b17…`/`3acab15a…`). Evidencia: build reproducible
  `50218401752`, P1 publicado `50220527508` (`FAILS=0`: `termux#s2-ripgrep`,
  eval/build, `rg` real en `env -i`, refs/cierre sin `.deb`, firma
  `--sigs-needed 1`, perfil alt/rollback/remove, GC con root, `$PREFIX`/
  store intactos; además `termux#s2-zlib` en perfil alterno gen2) y
  `s2-package` `50222568419` success (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`; cache S2 x86_64 4509
  narinfos / aarch64 4775); snapshot x86_64 `01aca19b…` incluye
  `verified-s2`; crítico modo B (APROBAR CON CONDICIONES) y tests
  actualizados. `s2-zlib` sigue `verified:false` (`static:autonomous`),
  pendiente de P1 funcional específico publicado y binding/review; su run
  `50217416621` falló solo por exigir `path-adaptable` (corregido).
- M15 validado en AVD x86_64 exclusivamente desde el flake publicado
  (`tarball+https`): `50198793747`, `50202722848`/`50209211898` (Python) y
  **`50229981149` success `FAILS=0`** (snapshot `01aca19b…`,
  `termuxpkgsSha256=06b47de1…`): C/C++/Autotools/CMake/Meson/Python y
  **Rust/Cargo, Go, Node.js y Java/OpenJDK 21 y 17** reales con verificación
  ELF/RUNPATH/wrapper y sin `.deb` nuevos; `npm` SKIP honesto (no está en el
  flake); diagnósticos previos `50226431261`/`50228247668` históricos.
  M15/16 KiB en teléfono y aarch64 en AVD pendientes.
- M16 flake remoto agregador multiarch: **`remote-flake` `50219656058`
  success `FAILS=0 SKIPS=0`** (agregador `4ffa70a3…`, snapshots `88fec2b9…`/
  `79f753bf…`): coherencia del agregador, lock remoto con `narHash`,
  show/check, plantillas, hello histórico, par `ruff 0.17.7` (histórico
  `b2f77fbf…`) vs `0.17.8` (vigente), snapshot firmado e índice archivado,
  `git+https://github.com/NixOS/templates`, actualización independiente
  aarch64 y auditoría de retención en job aparte. Histórico `50210051238`
  (estado previo). B13/B14 siguen abiertos como infraestructura (sin GC
  automático de NAR huérfanos).
- Android 15/16 KiB: fallback `run-as` validado (`50205220141`, `FAILS=0`,
  `PAGE_SIZE=16384`, 1502 segmentos ELF64 LOAD ≥16 KiB, eval local, SKIP de
  red). APK master `e2b18af…` build/verificado `50216747519` (build CI
  reproducible sin prometer bit a bit); smoke **`50217694942` success
  `FAILS=0`** (APK verificada, `PAGE_SIZE=16384`, `manual=0`, Nix 2.36,
  prefetch local, copy firmado de hello desde cache y ejecución, flake
  search); `mode=full` master `50218435443`/`50225103074`: **69 PASS** en
  Fases A/B/C y luego **kernel panic/reboot del AVD ps16k** justo en `nix
  flake check local trivial` (limitación de la emulación 16 KiB x86_64, no
  FAIL de aserción); `50219448508` falló por HTTP 429 de Maven Central
  (Gradle, externo). APK oficial v0.118.3 y aarch64 real 16 KiB pendientes
  upstream (B22); el fallback no es store inmutable para GC/instalación.
- Catálogo x86_64 (B16, segunda tanda): lotes 1..10 publicados, **40/40 cada
  uno** (lote 1 `50213437952` 34 paths nuevos; 2..9 40 paths nuevos);
  snapshots `97b47953…`→`5faa98d4…`→`88fec2b9…`→`3d749964…`→`b0a13160…`→
  `f03a687d…`→`50288166…`→`79af581e…`→`709453f2…`→`748474fd…`; **2869 expuestos, 195
  gaps (todos mismatch, 0 dep), 5 lotes** (`779edd7`,
  `ci/catalog-batches-x86_64.tsv`); lote 10 `50231006292` publicado (`50232311147`, `748474fd…`); lotes restantes en cola (sin
  resultado). Snapshot aarch64 `1773173c…` (`publish` `50230012487`) con
  nuevas plantillas/S2. Histórico: 2549/515/13, 2589/475/12, 2466/598/15 y
  auditoría inicial 2410/654/17; `octomap-static` no instalable aparte.
- Teléfono físico aarch64: **validado m18** (ver M13 arriba); el usuario lo
  desconecta a propósito. Límite: upgrade real v1→v2 sobre perfil compartido
  solo en AVD; M15/S2-zlib P1/16 KiB en teléfono pendientes. La decisión 2026-12-08
  de dejarlo fuera de alcance quedó sustituida por la de 2026-12-13/14
  (prioritario como referencia de SELinux/seccomp, con validación por defecto
  en AVD CI).

Detalle y límites exactos: `HANDOFF.md` («Estado vigente»), `BLOCKERS.md`,
`docs/TESTING-RESULTS.md`, `docs/ANDROID-VALIDATION.md` y
`docs/TESTING-MATRIX.md`. Lo verificado de M10.1 se conserva abajo como base
histórica del producto:

- Nix **2.36.0** compila y enlaza para Bionic; el store vive en
  `$PREFIX/nix/store` (sin `/nix`, sin root). Evaluador, derivaciones,
  perfiles, generaciones, rollback, GC, export/import NAR, binary cache
  firmada y sustitución funcionan en Termux Runtime x86_64.
- Recetas de termux-packages (`libblake3`, `libgc` con C++ y `nix`) verdes en
  CI x86_64 y aarch64; los `.deb` se publican en el Release `nix-debs`.
- Catálogos `main` completos convertidos: x86_64 (3056 paquetes) y aarch64
  (3061), con checkpoint por huella y sincronización periódica.
- Binary cache HTTP plana completa y auditada en ambas arquitecturas:
  narinfos firmados con la clave de producción en GitHub Pages y NAR
  individuales en Releases, consumible con `require-sigs` sin descargar el
  catálogo completo.
- Bootstrap independiente `usr-n` (prefijo completo con Nix, store, perfil,
  configuración, catálogo y `bin/pkg`), instalable con swap atómico y
  rollback; `pkg` nativo con update, upgrade, install, remove, reinstall,
  rollback, search, info, files y clean.
- Activación por generaciones en `$PREFIX` con conffiles a 3 vías, journal y
  rollback, validada en Termux Runtime y DroidLoom x86_64 (Android real
  emulado). Transacciones completas: snapshot y rollback de efectos de
  scripts de mantenimiento y de update-alternatives (incl. interrupción).
- Confianza de extremo a extremo: índice APT verificado contra el
  InRelease firmado, catálogo y manifiestos firmados (verificación
  obligatoria en cliente, sin excepciones), SHA256 fijados en CI.
- El propio Nix, libblake3 y termux-nix están en el catálogo como
  paquetes propios: `pkg upgrade nix` entre builds reales de CI,
  demostrado con rollback. Excepción conocida: `octomap-static` está
  convertido pero no instalable (su dependencia `octomap (= 1.10.1)`
  no existe en el índice actual, que trae 2.0.1; la instalación lo
  rechaza con la violación explícita en vez de degradar).
- Catálogo como flake moderno (`termux`): `nix search termux …`, `nix build
  termux#hello`, `nix profile add termux#…`, `nix shell` y `nix run`
  reutilizan los store paths de la binary cache firmada sin descargar `.deb`
  en evaluación ni reconstruir (M12; `docs/FLAKE-DESIGN.md`). Registro local
  `termux` en el bootstrap; la sincronización del flake va firmada con
  `pkg update`.
- CI focalizada: `build.yml` (arch/packages/eval_only, caches por receta),
  `catalog.yml` (arch/packages canario con `build-catalog.sh --package`),
  `flake-eval.yml`, `scripts/impact.py` + `scripts/ci-plan.py` y toolchain
  fijado por revisión/digest (`ci/termux-packages.rev`, `ci/toolchain.conf`);
  el teléfono y el AVD validan la matriz funcional cuando corresponde
  (`docs/CI-PIPELINE.md`).
- M13 (validado en AVD x86_64, ver arriba; detalle histórico M10.1): `pkg` y
  `nix profile` comparten el perfil por defecto
  (`$HOME/.nix-profile` → `$PREFIX/nix/var/nix/profiles/default`);
  `pkg install/remove/upgrade/rollback` usan la CLI nativa `nix profile`
  conservando procedencia del flake (`termux#...`), el parche 0008 serializa
  con `<profile>.lock` y el hook `termux-nix-profile-hook` activa en `$PREFIX`
  tras un `nix profile` directo. `pkg update` es transaccional: verifica un
  `snapshot.json` firmado que ata catálogo + flake + manifiesto y activa el
  snapshot con un único cambio atómico (`current`), con snapshots históricos
  archivados en el Release `catalog-snapshots` (`docs/PROFILE-MIGRATION.md`,
  `docs/PATCHES.md`).
- M14/M15/M16 (validados con los límites de arriba): clasificador estático y
  S2 reproducible con patchelf fijado, binding y `s2-ripgrep` `verified-s2`
  x86_64 (`scripts/classify-autonomy.py`, `scripts/s2-adapt.py`,
  `s2/packages.json`, `docs/S2-AUTONOMY.md`, `docs/S2-PACKAGES.md`), biblioteca
  `termuxpkgs` (`stdenv`/`mkDerivation`/`mkShell`/overlays/fetchers) en el
  flake publicado (`templates.default/cxx/autotools/cmake/meson/python` y
  Rust/Go/Node/Java validadas en `mode=m15` `50229981149`; `docs/TERMUXPKGS.md`),
  flake remoto agregador multiarch validado `50219656058`
  (`docs/REMOTE-FLAKE.md`), matriz de compatibilidad y de pruebas P0/P1/P2
  (`docs/COMPATIBILITY.md`, `docs/TESTING-MATRIX.md`), y validación Android
  nivel 2 + benchmarks reales (`ci/android-full.sh`, `ci/android-bench.sh`,
  `docs/ANDROID-VALIDATION.md`).

Pendiente prioritario: B16 lotes restantes en cola (lote 10 `50231006292` publicado; `748474fd…`)
(corte lote 9 `779edd7`: 2869 expuestos, 195 gaps todos mismatch, 0 dep, 6
lotes; histórico 2549/515/13 y 2589/475/12); Android 15/16 KiB: flujo normal
con APK oficial v0.118.3 y aarch64 real pendientes upstream B22 (APK master
smoke `50217694942` PASS y `mode=full` 69 PASS con kernel panic del AVD ps16k
en el flake check trivial; no PASS del full completo); `s2-zlib` P1 funcional
específico publicado pendiente (sigue `static:autonomous`); M15/16 KiB en
teléfono y aarch64 en AVD; rendimiento de `pkg install` cold y `nix profile
add` (benchmark físico m18 más lento que AVD; scripts m18 sin `5731c56`).
Teléfono físico aarch64: **validado m18** (`FAILS=0`, 63 PASS, 1 SKIP; log
`$HOME/m18-validate/validate-clean.log`), límite upgrade real v1→v2 sobre
perfil compartido solo en AVD; M15/S2-zlib/16 KiB en teléfono pendientes. El
dispositivo lo desconecta el usuario a propósito (prioritario como referencia
de SELinux/seccomp, no laboratorio por defecto; ver `HANDOFF.md`,
`PROGRESS.md`, `TESTING.md` y `docs/TESTING-MATRIX.md`).

Los builds lentos (Nix completo, aarch64) corren en **GitHub Actions**
(`.github/workflows/build.yml`, contenedor oficial de termux-packages); en
local solo se hacen pruebas rápidas.

## Documentación

| Documento | Contenido |
| --- | --- |
| [Guía web](https://leonisaurov.github.io/termux-nix/) | qué es el proyecto, estado real y cómo cambiar a Nix |
| [`HANDOFF.md`](HANDOFF.md) | **punto de entrada para retomar**: di «prosigue» |
| [`RESEARCH.md`](RESEARCH.md) | auditoría, referencias fijadas, evidencia del build y del store |
| [`PLAN.md`](PLAN.md) | plan maestro por fases, gates y riesgos |
| [`DEPENDENCIES.md`](DEPENDENCIES.md) | grafo de dependencias y disponibilidad en Termux |
| [`PACKAGE-CONVERSION.md`](PACKAGE-CONVERSION.md) | estrategias Termux `.deb` → Nix store |
| [`BOOTSTRAP-DESIGN.md`](BOOTSTRAP-DESIGN.md) | diseño del bootstrap Nix para Termux |
| [`TESTING.md`](TESTING.md) | matriz de pruebas por niveles de evidencia |
| [`PROGRESS.md`](PROGRESS.md) | bitácora verificable de sesiones |
| [`docs/PATCHES.md`](docs/PATCHES.md) | parches de port y causa raíz |
| [`docs/PROFILE-MIGRATION.md`](docs/PROFILE-MIGRATION.md) | M13: perfil compartido `pkg` ↔ `nix profile`, hook y migración |
| [`docs/FLAKE-DESIGN.md`](docs/FLAKE-DESIGN.md) | flake perezoso, snapshots firmados y `termuxpkgs` |
| [`docs/TERMUXPKGS.md`](docs/TERMUXPKGS.md) | M15: `stdenv`, `mkDerivation`, `mkShell`, overlays y toolchain |
| [`docs/S2-AUTONOMY.md`](docs/S2-AUTONOMY.md) | M14: clasificación y estrategia de paquetes autónomos |
| [`docs/S2-PACKAGES.md`](docs/S2-PACKAGES.md) | S2: derivaciones reproducibles en catálogo y flake |
| [`docs/REMOTE-FLAKE.md`](docs/REMOTE-FLAKE.md) | M16: flake remoto oficial multiarch y pins |
| [`docs/CATALOG-SYNC.md`](docs/CATALOG-SYNC.md) | B16: brecha catálogo→flake y lotes focalizados |
| [`docs/COMPATIBILITY.md`](docs/COMPATIBILITY.md) | M16: auditoría de compatibilidad con Nix 2.36 |
| [`docs/TESTING-MATRIX.md`](docs/TESTING-MATRIX.md) | matriz de pruebas P0/P1/P2 y selección por impacto |
| [`docs/ANDROID-VALIDATION.md`](docs/ANDROID-VALIDATION.md) | validación nivel 2 y benchmarks en AVD |
| [`docs/adr/`](docs/adr/) | decisiones arquitectónicas |

## Restricciones

Ver [`AGENTS.md`](AGENTS.md). Resumen: plataforma Termux oficial, Nix y
dependencias en Android/Bionic, paquetes del catálogo compatibles con Termux,
sin glibc como sustituto, sin PRoot/chroot/QEMU/Docker/VM en el producto, sin
root, sin app propia, sin wrappers de APT presentados como port, sin nixpkgs
GNU/Linux como sustituto del ecosistema Termux.

Termux Runtime (`dev/`) es solo el laboratorio de desarrollo; el destino es
Android real con Termux oficial.

## Licencia

GPL-3.0-or-later para este proyecto. Nix es LGPL-2.1; cada paquete de Termux
conserva su licencia. Ver [`LICENSE`](LICENSE).
