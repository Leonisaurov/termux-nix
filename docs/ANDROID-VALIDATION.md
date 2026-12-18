# Validación en AVD: nivel 2 y benchmarks (M13)

Estado de ejecución real (2026-12-18; bootstrap vigente **m19** x86_64
`eeebbea2…825f` / aarch64 `65e1d4c9…c216`; m18 conservado como histórico y
validado en teléfono físico):

- **m19 (cierre de sesión; commit `6f9cd41`, `termux-nix 412.6f9cd41584fb`,
  snapshot final `9ae1aa95…`)**: `mode=bench` **`50244985688` `BENCH OK`**
  (`pkg_install_hello_cold` 7.857 s, `pkg_install_ripgrep_cold` 4.117 s,
  `pkg_remove_ripgrep` 3.025 s, `pkg_rollback` 2.322 s,
  `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s,
  `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s, perfil grande
  117 paquetes y fixture v1/v2 medidos; log/TSV en `docs/evidence/m19/`),
  `mode=m15` **`50244989868` success `FAILS=0`** (npm publicado:
  `--version 12.2.3`, instalación offline `ms 2.1.3` y ejecución con node),
  `mode=s2` **`50244994748` success `FAILS=0`** (P1/P1-publicado ripgrep y
  zlib), `mode=remote` **`50246023583` success `FAILS=0`** (agregador
  `50b7fa7e…`), `mode=full` **`50247576991` success `FAILS=0`** (193 PASS,
  2 SKIP; log `docs/evidence/m19/full-50247576991.log`, sha256
  `fab28606…faa23`). El primer intento `50244981877` terminó 1 FAIL en la
  restauración de Fase E (`bin/foo` quedó en v2 en vez de v1): si un SIGKILL
  deja el enlace ya en B y el journal en A, el motor tenía dos atajos
  (`old == source`/`cur == source`) que no sanaban el journal; corregido en
  `scripts/termux-nix-activate` (Python y bash) con tests de regresión y la
  restauración del guion usa la generación real del perfil.
- **M20 (corte documental 2026-12-18, rebasado sobre `main` `3028358`;
  commits M20 en `789c24c`)**:
  - **Canarios AVD `mode=canaries` `50404236566`** (main `3028358`, bootstrap
    m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
    **success**; `canaries-x86_64-50404236566.log` **57 PASS, 0 FAIL, 1 SKIP**
    (`RESULTADO: FAILS=0`); 22 canarios/8 familias, 22/22 executable PASS,
    21/21 functional PASS (`nano` functional SKIP honesto sin edición
    headless). Carga real de bibliotecas ctypes/`/proc/self/maps`/`LD_DEBUG`
    (libiconv/openssl/zlib) y operaciones reales (hello, jq, git, clang con
    sysroot, cmake+Ninja con `ndk-sysroot`+PREFIX, ninja, vim/neovim
    headless, python zlib, node sha256, openjdk-21, ffmpeg lavfi, mpv WAV
    null, curl/wget loopback, openssh, bash, zsh); preflight de confianza OK
    (`require-sigs`, claves exactas, substituters cache publicada) y `nix
    build --max-jobs 0` de outPaths publicados; `pkg update` snapshot
    `9ae1aa95…` 3067 paquetes. Validación local con checkpoint recuperado x86,
    `catalog.tsv`, índice x86 y `--evidence canaries-evidence.json`: `rc=0`,
    `ok=true`, `errors=0`, `contradictions=0`; `functional=20`, `executable=1`
    (nano), `autonomous-verified=2` (`ripgrep`, `zlib`), `installable=3040`,
    `incompatible=1` (`octomap-static`), `published=0`, total 3064. Evidencia
    en `docs/evidence/m20/` (`canaries-x86_64-50404236566.log`,
    `canaries-evidence.json`, `canaries-logs.tar.gz`,
    `validate-canaries-x86_64.json`). Run previo `50401482262`: 18 PASS/4 FAIL
    (`libiconv`, `cmake`, `vim`, `neovim`) corregido en `1268064`/`3028358`;
    histórico, no PASS.
  - **B6/teléfono**: `scripts/device-validate.sh` listo para TX sin `run-as`
    (`execve` directo + control negativo, `SHEBANG_LIMIT`, `SHEBANG_STORE`;
    `dev/device-next-steps.md:161-224`), pero **no hay medición nueva en
    teléfono** (`tx status` offline). B6 sigue **BLOQUEADO**; M15/16 KiB y
    benchmark m19 en teléfono también.
  - **Catálogo/recovery**: validador focalizado x86_64/aarch64 rc=0; completa
    x86_64 previa rc=1 con `errors=17` legacy; `recover-catalog-deps.py` 30
    tests OK (`b431e14`): x86_64 0 errores/3061 installable/1 incompatible/2
    autonomous-verified/0 published; aarch64 0 errores/3067 installable/1
    incompatible/1 published (`gitea` conflicto real 28.5.0 vs 28.4.0);
    reports en `docs/evidence/m20/report-x86_64.json` y
    `report-aarch64-summary.json`.
  - **S2 lote estático**: `flake-eval` `50401753095` success (x86_64/aarch64),
    default `ci/s2-canaries.sh` 19 canarios (13 base + `zstd`, `liblzma`,
    `xz-utils`, `pcre2`, `gzip`, `bzip2`), 19/19 clasificados en ambas:
    0 autonomous, 6 path-adaptable (`ripgrep`, `zlib`, `liblzma`, `xz-utils`,
    `pcre2`, `bzip2`), 8 rebuild-required (`hello`, `libiconv`, `openssl`,
    `python`, `zstd`, `gzip`, `coreutils`, `curl`), 5 special (`bash`, `git`,
    `jq`, `nano`, `neovim`); `verified-s2` existentes intactos; JSON en
    `docs/evidence/m20/s2-canaries-*.json`; aarch64 runtime/16 KiB pendientes.
  - **16 KiB**: `.github/workflows/android-emulator.yml` con `api_level`
    decimal 1–99, `kernel=`/`fingerprint=`, fail-closed kernel/lmkd,
    `avdmanager` cmdline-tools >=23/24, cache `avd-v4`, SystemUI deshabilitado
    y retry install. Runs sin PASS: `50363603389` (`/data` ~800 MB), `50365998007`
    (assert `mapper.ranchu`/`hasReadColorBufferDma`), `50368296283` (flags
    overridden disabled/`AVD_TARGET=unknown`), `50371149105` (target OK,
    assert/crash-loop `system_server`), `50373734861` (69 PASS/0 FAIL y
    cuelgue en `nix flake check local trivial` por WARNING kernel
    `maple_tree.h:748`, timeout 124); sin kernel BUG/panic. **Cierre B22**:
    emulación x86_64 16 KiB defectuosa en kernel; no bloquea release 4 KiB;
    APK oficial v0.118.3 y aarch64 físico pendientes upstream.
  - **CI final**: `lint` `50404227483` success sobre `3028358`; `lint`
    `50398577443` success `b431e14`; `lint` `50401476137` success `6451d7a`;
    `lint` `50401753200` success `3def2d1`; `flake-eval` `50401753095`
    success; `catalog` `50401475899` success sin builds; canaries
    `50404236566` success. Histórico: `50364392000` success tras failure RSS
    de `50363543873`; `50365987903`, `50368287729`, `50373726438` success;
    `50371138721` sin resultado final informado; runs `013f9b6` success sin
    relanzar. **Release consolidada y Native UX pendientes de integrar; no
    declarar.** `verified-s2` sin cambios; no se borran ni automatizan NAR.
- `mode=full` histórico m18: runs `49985348325`, `50008970975` y `50153305530`
  (más
  `50175027554`, citado en la sesión previa sin log adjunto en el repo):
  **FAILS=0** (único SKIP histórico: `pkg upgrade` no-op de catálogo base sin
  dos versiones; el v1→v2 real se prueba en la fase D). La fase D valida
  fixture `foo` v1/v2, `pkg install/upgrade/rollback`,
  `nix profile upgrade --all/rollback`, conffile de usuario preservado, GC de
  generaciones/cierres, interrupción SIGKILL y recuperación, y concurrencia
  `pkg`+`nix profile` con `flock`.
- `mode=bench`: `49985351993` (baseline), `49997853197` (post fast path
  Python3) y `50147135411` (segunda optimización) históricos, y **`50194438466`**
  (bootstrap `m18`, tercera optimización): **`RESULTADO: BENCH OK`**. Última
  medición: `pkg_update` 4.335 s; `pkg_install_hello_cold` **8.202 s**
  (`maint_pre` 1.523 + `maint_post` 1.431 s); `pkg_install_ripgrep_cold`
  **6.565 s** (`delta_scan` 1.010 s, `unlink` 0.237 s, `link` 0.785 s);
  `git_deps_cold` 7.519 s; `pkg_remove_ripgrep` 4.268 s; warm ripgrep
  4.284 s; `pkg_remove_hello` 4.205 s; `pkg_rollback` 5.235 s;
  `nix_profile_add_ripgrep` 4.697 s; `activation_activate` 0.359 s;
  `activation_noop` **0.328 s** (`noop_check` 0.169 s); `pkg_upgrade_noop`
  **0.370 s** frío / **0.386 s** caliente (antes 22.34 s); `nix_store_gc`
  0.094 s.
- `mode=m15` (flake publicado; ver más abajo): `49965058332`, `50007064564` y
  `50154403273` (mecanismo previo/declarativo, históricos), `50197783216`
  (citado sin detalle en `PROGRESS.md`), **`50198793747`** (commit `f5ac066`,
  bootstrap `m18`, **FAILS=0**: flujo exclusivamente desde el flake publicado
  `tarball+https`, `flake archive`, hash de `lib.termuxpkgsBundle`,
  `flake show/check` con build real de checks canario, `nix run #hello`,
  plantillas `default` C/Bionic, `cxx` libc++, `autotools`, `cmake` y `meson`
  con `recipes.meson` 1.12.1 pin sha256; `nix develop`, `print-dev-env
  --json` 68 variables, reutilización de store y sin `.deb` nuevos),
  **`50202722848`** (commit `1496327`, **FAILS=0**, añade plantilla `python`
  con `buildPythonApplication`) y **`50209211898`** (commit `a045b57`,
  **FAILS=0**, wrapper Python por symlink con `readlink`, snapshot
  `54c13c4d…`). Plantillas Rust/Go/Node/Java validadas en **`mode=m15`
  `50229981149` success `FAILS=0`** (snapshot `01aca19b…`,
  `termuxpkgsSha256=06b47de1…`): C/C++/Autotools/CMake/Meson/Python, Rust/
  Cargo (cfg-if 1.0.5), Go (uuid v1.6.0, CGO_ENABLED=1), Node.js (ms 2.1.3
  base64/wrapper) y Java/OpenJDK 21 y 17 reales; `npm` SKIP honesto;
  diagnósticos previos `50226431261`/`50228247668` históricos.
- `mode=s2` (cierre 2026-12-18): **`s2-ripgrep` y `s2-zlib` son
  `verified-s2` vigentes solo x86_64 4 KiB** con binding completo verificado.
  `s2-ripgrep`: `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`; build
  reproducible `50218401752`, P1 publicado `50220527508` (`FAILS=0`),
  `s2-package` `50222568419` success (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`). `s2-zlib`:
  `i1wq6hq67v6k9993j9z21zhcq1gyyi37-termux-s2-zlib-1.4-x86_64`, `narHash
  sha256:0fgf8m0gcxmphjy35013ydr75q0p362by308h4d6fd9rl3nx5bi2`, `recipeHash
  83c85d74…`, `transformHash 23f1f0de…edde`; build reproducible `50222568419`,
  P1 funcional publicado **`50240735426` `FAILS=0`** (log archivado
  `docs/evidence/m19/s2-p1-zlib-50240735426.log`: eval/build, test C
  roundtrip en `env -i`, refs/cierre con origen S1 y sin `.deb`, firma
  `--sigs-needed 1`, perfil alt/rollback/remove, GC con root y re-ejecución)
  y `s2-package` **`50242401836` success** (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]` en x86_64; aarch64
  `static:autonomous`). Ambos con scripts y patchelf 0.19.3
  `38861b17…`/`3acab15a…`; snapshot final `9ae1aa95…` los expone con
  `verified-s2`; `mode=s2` con m19 `50244994748` `FAILS=0`
  (`docs/evidence/m19/s2-50244994748.log`). Histórico `50197791076`
  invalidado al fijar patchelf 0.19.3/cambiar receta; `50154588355` P1
  parcial; `50217416621` falló solo por exigir `path-adaptable` (corregido).
- **Android 15 / 16 KiB**: el flujo normal con la APK oficial v0.118.3 sigue
  **pendiente upstream** (B22). Histórico: run `50199932278` (AVD API 35
  `google_apis_ps16k`) confirmó `PAGE_SIZE=16384` en el host, pero la APK
  oficial de Termux v0.118.3 falla al cargar su `libtermux-bootstrap.so` (ELF
  alineado a 4 KiB): `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH`
  (upstream, B22). El fallback `ci/termux-16k-extract.sh` bajo `run-as` pasó
  por diagnóstico en `50201934411` (tar de toybox y dirs 0555), `50202656572`
  (red bloqueada al uid app), `50203978377` (`builtins.currentSystem`
  inexistente en 2.36) y `50204613660` (carrera `files/home`); el run
  **`50205220141` success `FAILS=0`** validó `PAGE_SIZE=16384`, 1502 segmentos
  ELF64 LOAD ≥16 KiB, `nix`/`nix-store` 2.36.0, prefetch local, `nix eval
  1+1=2`, `builtins.storeDir` y flake search local (SKIP honestos de red con
  `SMOKE_LOCAL_ONLY=1`); el fallback deja directorios internos del store
  posiblemente 0755 (solo validación de ejecución, no store inmutable/GC) y
  el AVD x86_64 emula 16 KiB (no es aarch64 real). **APK master ampliada
  (2026-12-18)**: `ci/build-termux-16k-apk.sh` + `ci/verify-apk-16k.sh`
  (commit pineado `e2b18af452cd4a67e349e85a2de74b226613717b`; build CI
  reproducible sin prometer reproducibilidad bit a bit) compiló/verificó la
  APK en `50216747519` (ELF ≥16 KiB, bootstrap `2026.02.12-r1`, `zipalign
  OK`). Smoke **`50217694942` success `FAILS=0`**: AVD API 35
  `google_apis_ps16k` `PAGE_SIZE=16384`, `manual=0` (la APK arranca normal),
  Nix 2.36, prefetch local, copy firmado de hello desde cache y ejecución,
  flake search. `mode=full` con APK master en `50218435443`, `50225103074` y
  **`50241988373`** (6144 MB + asentamiento + `-show-kernel`; `50241136261`
  con 3072 MB murió por `lmkd` al arrancar): **69 PASS** en Fases A/B/C
  (bootstrap normal, pkg/nix profile/rollback/upgrade no-op, nano, reinstall,
  perfil alterno, nix shell/run/search/eval/repl, GC) y luego **kernel BUG**
  `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ←
  `load_elf_binary` ← `execve` de `bash` en `nix flake check local trivial`
  sobre kernel `6.6.50-android15-8-g8adecb593e9b-ab12525588` `page_shift=14`
  (evidencia `docs/evidence/16k/`); `50219448508` falló por HTTP 429 de Maven
  Central al bajar Gradle (externo). No se declara PASS del `mode=full`
  completo en 16 KiB; la APK oficial v0.118.3 y aarch64 real 16 KiB siguen
  pendientes upstream (B22).
- **Teléfono físico aarch64 (SM-G781U, Android 13 SDK 33, aarch64, SELinux
  Enforcing verificado por adb shell, Seccomp 2, PAGE_SIZE 4096) —
  validado m18**: bootstrap `m18` aarch64 `2d9bb67e…1094` instalado por swap
  firmado (prefijo anterior en `usr-n`, home conservado);
  `dev/device-validate-m13.sh --with-interrupt` pasada limpia
  **`RESULTADO: FAILS=0`** (63 PASS, 1 SKIP SELinux por permisos de app; log
  `$HOME/m18-validate/validate-clean.log`, archivado junto con `bench.log`/
  `bench.tsv` y `syscall-probe.json` en `docs/evidence/m18/`): `pkg update/install hello/remove/
  rollback`, `nix profile add/remove/rollback`, `pkg rollback` ripgrep,
  upgrade no-op, perfil adicional, GC, `nix profile upgrade --all` sobre
  perfil compartido (rc=0, sin actualizaciones pendientes), firmas de caché
  (`nix store verify --sigs-needed 1` hello/ripgrep/jq), flake remoto
  `tarball+https` con `narHash` y jq desde caché firmada, interrupción
  SIGKILL de `pkg install git` + recuperación y
  `nix-store --verify --check-contents`. Sonda syscall con letales
  `openat2`/`fchmodat2`/`clone3`/... en `$HOME/m18-syscall-probe.json`
  (archivada en `docs/evidence/m18/syscall-probe.json`).
  Límite honesto: la actualización real v1→v2 sobre perfil compartido está
  verificada en AVD x86_64 (fase E `50153305530`); en el teléfono se repitió
  `nix profile upgrade --all` no-op. Al cierre el dispositivo está desconectado
  a propósito (`adb devices -l` vacío / `tx: no hay dispositivo adb online` a
  las 06:27Z; `docs/evidence/m18/phone-unavailable-2026-12-18.log`):
  B6 (`scripts/device-validate.sh`), M15/16 KiB y benchmark m19 en teléfono
  quedan **BLOQUEADOS por hardware no disponible** (comando exacto en
  `BLOCKERS.md` B6).
- **Benchmark físico m18** (`ci/android-bench.sh`, **`RESULTADO: BENCH OK`**):
  `pkg_update` 5.119 s, `pkg_install_hello_cold` 27.446 s (plan 8.276 /
  delta_scan 8.307 / link 4.744 / compact 3.562), `pkg_install_ripgrep_cold`
  25.740 s, `git_deps_cold` 26.050 s, `pkg_upgrade_noop` 2.459 s / warm
  2.434 s, `resolve_flake_hello` 0.231 s, `pkg_reinstall_hello` 10.930 s,
  `pkg_remove_ripgrep` 25.130 s, `pkg_install_ripgrep_warm` 25.684 s,
  `pkg_remove_hello` 24.319 s, `pkg_rollback` 21.135 s,
  `nix_profile_add_ripgrep` 20.657 s, `activation_activate` 1.540 s /
  `activation_noop` 1.539 s (`noop_check` 1.001/0.998 s) y `nix_store_gc`
  0.596 s. El teléfono ejecuta scripts del bootstrap `m18` (las optimizaciones
  de `5731c56` aún no están en ese binario) y es más lento que el AVD x86_64;
  no usar tiempos AVD como si fueran del teléfono.

Este documento describe el procedimiento, las entradas y lo que verifica; no
contiene resultados inventados. Los resultados se registran también en
`docs/TESTING-RESULTS.md` / `PROGRESS.md`.

Entorno: `.github/workflows/android-emulator.yml` levanta un AVD x86_64 con KVM
y la APK debug de Termux (`run-as`, uid de app). Es el nivel 2 de validación;
no sustituye al teléfono físico (SELinux/seccomp, `docs/DROIDLOOM-DIFFERENCES.md`).

## Modos del workflow

Entradas `workflow_dispatch`:

- `mode`: `smoke` | `seccomp` | `full` | `bench` | `m15` | `s2` | `remote`
  (default `smoke`).
  - `smoke` y `seccomp`: bootstrap extraído en `~/nixboot/usr`, sin swap
    (en AVD 16 KiB con la APK oficial incompatible se extrae el prefijo bajo
    `run-as` con un tar de dispositivo y se salta la preparación con `pkg`).
  - `full`: instalación normal del bootstrap y matriz funcional de aceptación.
  - `bench`: benchmarks con `TERMUX_NIX_TIMING=1`; si el prefijo todavía no
    tiene el bootstrap, ejecuta antes `android-full.sh --install-only`.
  - `m15`: instalación normal si hace falta + flujo exclusivamente desde el
    flake publicado (`tarball+https`): `flake show/check/run`, plantillas
    `default`/`cxx`/`autotools`/`cmake`/`meson`/`python`, `nix build`,
    `develop`, `print-dev-env` y reutilización del store.
  - `s2`: clasificación/adaptación S2 y P1 en AVD (`ci/android-s2.sh`),
    incluidas las fases P1-publicado de `termux#s2-ripgrep` y
    `termux#s2-zlib` (eval/build, ejecución real, refs/cierre sin `.deb`,
    firma, perfil alterno y GC con root).
  - `remote`: flujo M16 en Android (`ci/android-m16.sh`): descarga
    `cache/termux-multiarch/latest.json` y `termux-multiarch.tar.gz` de Pages
    con `sha256` verificado, `nix flake metadata`/`show --all-systems` con
    registro de flakes vacío, eval/build/ejecución de
    `packages.x86_64-android.hello` desde el agregador remoto y proyecto
    externo con `flake.lock` que fija agregador y snapshots por `narHash`.
- `release_tag`: release del bootstrap para `full`/`bench`/`m15` (default
  `m13`).
  Se descargan del Release `termux-nix-bootstrap`,
  `bootstrap-<arch>.tar.gz`, `.sha256`, `.json` y `.json.sig`.
- `bootstrap_url` / `bootstrap_sha256`: override opcional del artefacto y su
  hash (como en `smoke`/`seccomp`).
- `termux_apk_source`: `release` (default, APK oficial `v0.118.3` y fallback
  B22 en 16 KiB) | `master` (construye en CI `termux/termux-app` en
  `termux_app_commit` con NDK 29 y verifica alineación ELF >= 16 KiB,
  `zipalign -c -P 16 4` y bootstrap `2026.02.12-r1` antes de instalar). Con
  `master`, si la APK no arranca se falla con logcat (`termux-16k-upstream.log`)
  y **no** se usa `ci/termux-16k-extract.sh`.
- `termux_app_commit`: SHA40 de `termux/termux-app` para `source=master`
  (default pineado `e2b18af452cd4a67e349e85a2de74b226613717b`; no se usa
  `master` dinámico).
- `api_level`: API del sistema (default 33).

Los logs quedan como artefactos del run: `full.log`, `bench.log`, `m15.log`,
`s2.log`, `m16.log`, `prepare.log` (smoke/seccomp), `emulator.log`,
`logcat.txt`, `dmesg.txt`, etc. `emulator.log` incluye salida de kernel con
`-show-kernel` en AVD 16 KiB (diagnóstico de reinicios).

## `ci/android-full.sh` (modo `full`)

Se ejecuta dentro de Termux como uid de la app; el formato de salida es
`PASS: ...`, `FAIL: ...`, `SKIP: ...`, `RESULTADO: FAILS=N` y exit code =
FAILS.

### Fase A — instalación normal (Termux base antes del swap)

1. Fija el mirror oficial de Termux (`packages-cf.termux.dev`) con
   `TERMUX_PKG_NO_MIRROR_SELECT=1` (evita que `termux-tools` elija mirrors
   rotos), ejecuta `pkg update` (con reintentos) e instala `curl`,
   `openssl-tool`+`openssl` (la CLI `openssl` está separada de la librería) y
   `libsqlite3` si faltan con `DEBIAN_FRONTEND=noninteractive`,
   `--force-confold` y stdin cerrado.
2. Descarga del Release el script `termux-nix-bootstrap`, el tar del
   bootstrap, `.sha256`, el manifiesto `.json` y su firma `.json.sig`; verifica
   el sha256.
3. Ejecuta el flujo normal del usuario:
   `termux-nix-bootstrap prepare --artifact <URL> --manifest <URL>` (la firma
   del manifiesto se verifica con la clave de metadatos embarcada y el sha256
   que declara) e `install --swap --yes`, sin `--dest` ni ajustes de test.
4. Tras el swap re-entra con el bash del prefijo nuevo para las fases B y C.

Variables: `RELEASE_TAG` (default `m13`), `RELEASE_REPO` (default
`Leonisaurov/termux-nix`), `BOOTSTRAP_URL`, `BOOTSTRAP_MANIFEST`,
`BOOTSTRAP_SHA256`, `BOOTSTRAP_SCRIPT`, `INTERRUPT_DELAY` (default 3 s).

`--install-only` ejecuta solo la fase A y una verificación mínima
(`bin/bash`, `nix --version`, `bin/pkg help`); lo usa `android-bench.sh`.

### Fase B — prefijo nuevo en sesión normal

Con un shell de login de Termux simulado (`env -i` con `HOME`/`PREFIX`/
`PATH=$PREFIX/bin:...` y `bash -l`, sin exports propios extra):

- `$PREFIX/bin/bash` ejecuta y `nix --version` responde.
- `bin/pkg` existe y el login shell resuelve `pkg` al shim `$PREFIX/bin/pkg`
  (no al `pkg` de APT del perfil de Nix).
- `$HOME/.nix-profile` apunta al perfil por defecto
  (`$PREFIX/nix/var/nix/profiles/default`), o `nix profile list --json` sin
  `--profile` coincide con `--profile $PREFIX/nix/var/nix/profiles/default`.
- El `PATH` del login shell empieza por `$PREFIX/bin` y no conserva
  `~/.nix-profile/bin` ni `.../nix/var/nix/profiles/default/bin`;
  `etc/profile.d/zz-termux-nix.sh` normaliza el `PATH`.
- El registro `termux` resuelve (`nix search --json termux hello`).

### Fase C — matriz `pkg` ↔ `nix profile`

Toda la fase corre en una única sesión de login (para que el "inmediato en la
misma sesión" sea real):

- `pkg update`; `pkg install hello`; `hello` imprime `Hello, world!`;
  `nix profile list` (sin `--profile`) y `--json` muestran hello (JSON válido).
- `nix profile add termux#ripgrep`; `ripgrep --version`/`rg --version` funciona
  inmediatamente sin reiniciar; `pkg list-installed` muestra ripgrep.
- `pkg remove ripgrep`: desaparece de `nix profile list` y de `PATH`.
- `nix profile remove` de hello: desaparece de `pkg list-installed`.
- `nix profile rollback` restaura hello y ejecuta; tras `pkg remove hello`,
  `pkg rollback` restaura hello y ejecuta.
- `pkg install nano` (paquete con dependencias; sustituye a `vim`, cuya
  activación superaba el timeout en AVD); `nano --version`,
  `pkg list-installed`, `pkg info nano`, `pkg files nano`.
- `pkg upgrade` no-op. El upgrade con cambio de versión se marca `SKIP`
  honesto si el catálogo del AVD no tiene dos versiones del mismo paquete.
- `pkg reinstall hello` y ejecución.
- Perfil adicional `nix profile add --profile $HOME/alt-profile termux#hello`:
  contiene hello, ejecuta, y no cambia el perfil principal ni `$PREFIX`
  (comparación de generación, JSON y enlace de `$PREFIX/bin/hello`).
- `nix shell termux#hello --command hello`, `nix run termux#hello`,
  `nix search termux python`, `nix eval`, `nix repl` no interactivo,
  `nix store gc` conservando lo instalado, y `nix flake check` de un flake
  trivial local.
- Interrupción: `pkg install git` en segundo plano, `SIGKILL` tras
  `INTERRUPT_DELAY` segundos, reintento y comprobación de que termina;
  `nix-store --verify --check-contents` y `pkg list-installed` legibles. Si
  el comando acaba antes del kill, se registra `SKIP` honesto con el motivo.
- Nota: la comprobación de flake trivial usa `checks.<system>.trivial` (Nix
  2.36 exige el nivel de sistema en `checks`).

## `ci/android-bench.sh` (modo `bench`)

Se ejecuta dentro de Termux. Si el prefijo aún no tiene bootstrap, llama a
`$HOME/android-full.sh --install-only` (flujo normal con `RELEASE_TAG` y
`BOOTSTRAP_*`) y luego entra en una sesión de login de Termux. Acepta
`-h`/`--help` y `-o`/`--out FILE` (TSV; también `BENCH_TSV`, default
`$HOME/android-bench.tsv`).

Cada operación se mide con `TERMUX_NIX_TIMING=1` y resolución de milisegundos
(`EPOCHREALTIME` o `date +%s%N`), capturando la salida y las líneas
`timing: <fase> <seg>` de `termux-nix`/`termux-nix-activate`. Emite TSV:

```
operation<TAB>seconds<TAB>notes
```

con notas que incluyen la etiqueta de la operación, las fases de timing y el
código de salida si falla. Operaciones medidas: `pkg_update`,
`pkg_install_hello_cold`, `pkg_install_ripgrep_cold`,
`pkg_install_git_deps_cold`, `pkg_upgrade_noop`, `pkg_reinstall_hello`,
`pkg_remove_ripgrep`, `pkg_install_ripgrep_warm`, `pkg_remove_hello`,
`pkg_rollback` (incluye activación de generación existente),
`nix_profile_add_ripgrep`, `activation_activate` (motor de activación sobre la
generación actual, si `termux-nix` está en PATH) y `nix_store_gc`. Además de
las mediciones focalizadas: `pkg_upgrade_noop_large_profile`, instalación/retiro
y rollback de `neovim` con perfil grande (`pkg_install_neovim_large_profile`,
`pkg_remove_neovim_large_profile`, `pkg_rollback_large_profile`,
`activation_large_profile`), `s2_ripgrep_build_run` (resolver
`termux#s2-ripgrep` y ejecutarlo con `env -i PATH=/system/bin` si el flake
publicado lo expone) y `pkg_upgrade_real_fixture`/`pkg_rollback_fixture`
(fixture local v1/v2 de `foo` con el patrón de la fase D). Las filas no
aplicables se registran como SKIP honesto con 0.000 s y la misma estructura de
tres columnas. Al final imprime el TSV y un resumen legible, y termina con
`RESULTADO: BENCH OK` o `RESULTADO: BENCH FAILS=N`.

Notas de interpretación:

- **cold**: primera instalación en el AVD (el store local aún no tiene el
  cierre; se descarga de la binary cache firmada y Nix puede guardar el
  narinfo en su caché local).
- **warm**: repetición tras `pkg remove` en el mismo AVD; Nix conserva el path
  en el store mientras hay raíces de generaciones del perfil y el narinfo en
  su caché, así que no debería haber descarga de NAR. No se vacía el store a
  propósito: vaciarlo destruiría el prefijo instalado y no es un flujo de
  usuario normal.
- Los tiempos del AVD (KVM, x86_64) no equivalen a los de un teléfono real;
  sirven para comparar antes/después (M12 vs M13) dentro del mismo entorno.
- `pkg upgrade` con cambio de versión no se mide si el catálogo publicado no
  tiene dos versiones del mismo paquete.

## Cómo leer resultados

- En `full.log`: buscar `RESULTADO: FAILS=N`; con N>0 revisar cada `FAIL:`.
  Los `SKIP:` indican comprobaciones no aplicables en ese AVD (se registra el
  motivo).
- En `bench.log`: el bloque `== TSV` y el `== resumen`, y la línea
  `RESULTADO: BENCH OK`/`BENCH FAILS=N`; los logs por operación quedan en
  `$HOME/android-bench-work/<operación>.log` dentro del AVD (se pierden al
  destruirlo; el timing relevante está en las notas del TSV y en `bench.log`).
- Ambos scripts usan `timeout` en las operaciones que pueden colgarse para que
  el job no quede bloqueado indefinidamente.

## `ci/android-m15.sh` (modo `m15`)

Valida en Android derivaciones nativas de `termuxpkgs` y el toolchain del
catálogo **exclusivamente desde el flake publicado** por
`tarball+https://.../termux-flake.tar.gz` (desde `50198793747`), sin copia de
`nix/termuxpkgs` del checkout de CI:

1. Instala el bootstrap normal (`android-full.sh --install-only`) si el
   prefijo no lo tiene y entra en sesión de login de Termux.
2. `pkg update` sincroniza snapshot/flake. El workflow pasa
   `M15_EXPECT_TERMUXPKGS_SHA256` (calculado con `scripts/termuxpkgs-hash.py`)
   y el script verifica `termuxpkgs.sha256`/`lib.termuxpkgsBundle` contra ese
   hash; si el snapshot es anterior al commit o no coincide, falla claro.
3. `nix flake metadata`/`flake show --all-systems`/`flake check` del flake
   publicado (`flake check` con build real de checks canario), `nix run
   #hello`, y verifica que el store inicial no trae el toolchain con
   `require-sigs = true`.
4. Por cada plantilla (`default`, `cxx`, `autotools`, `cmake`, `meson`,
   `python`, `rust`, `go`, `node`, `java`): `nix flake init -t` con el
   registro local (`termux#<plantilla>`) **sin editar `flake.nix`**,
   `flake metadata`/`flake lock` local con ruta estable, `nix build` y
   ejecución real. Además prueba `nix flake init` (default vía `templates`),
   `nix flake new -t termux#default`/`termux#cxx` y un proyecto remoto con
   `nix flake lock --override-input termux <URL publicada inmutable>` sin
   editar la plantilla (lock portable sin rutas del dispositivo). Cubre
   C/Bionic, C++/libc++, Autoconf/Automake (`autoreconf -fi`+`./configure`+
   `make install`), CMake real, Meson/Ninja con `recipes.meson` 1.12.1 pin
   sha256, Python (`buildPythonApplication`, ejecución directa y por symlink
   con `readlink`), Rust/Go/Node/Java.
5. Comprueba materialización automática del toolchain desde la cache firmada
   sin `.deb` nuevos, ausencia de `$PREFIX/lib`/RUNPATH ajeno, ejecución con
   `env -u LD_LIBRARY_PATH`, `nix develop` no interactivo verificando que
   `SHELL` es el bash del store, que no aparece
   `cannot find flake 'flake:nixpkgs'` (gracias a
   `inputs.nixpkgs.follows = "termux"` y
   `legacyPackages.<system>.bashInteractive`), y
   `print-dev-env --json` (68 variables), y repite el build comparando
   `outPath`, manifiesto del store idéntico y log sin `downloading`/`copying
   path`. `NIX_CONFIG` del runner usa `http2=false`, `http-connections=2`,
   `max-substitution-jobs=1`, `connect-timeout=10`,
   `stalled-download-timeout=30` y `filetransfer-retry-attempts=3`, con
   `timeout -k`; la configuración distribuida del bootstrap incluye
   `http2=false` y `http-connections=2` (migrables con `pkg update` o
   `termux-nix reconcile` sin pisar claves personalizadas).

Evidencia vigente: `50198793747` (commit `f5ac066`, bootstrap `m18`,
`FAILS=0`: flake publicado, C/C++/Autoconf/CMake/Meson, `nix run`, `flake
check` real, `nix develop`, `print-dev-env --json`, reutilización de store),
`50202722848` (commit `1496327`, `FAILS=0`, añade plantilla Python) y
`50209211898` (commit `a045b57`, `FAILS=0`, wrapper Python por symlink,
snapshot `54c13c4d…`) y **`50229981149` success `FAILS=0`** (snapshot
`01aca19b…`, `termuxpkgsSha256=06b47de1…`: plantillas Rust/Cargo, Go
(`CGO_ENABLED=1`), Node.js y Java/OpenJDK 21 y 17 reales con verificación
ELF/RUNPATH/wrapper; `npm` SKIP honesto). Mecanismo anterior (copia de
`nix/termuxpkgs` del checkout, prefetch local manual y sysroot/resource en
`$HOME`) quedó validado en `49965058332`/`50007064564`/`50154403273`
(`FAILS=0`) y es **histórico**: el script actual no lo ejecuta. **Estado
vigente (2026-12-18)**: las plantillas Rust/Go/Node/Java están implementadas,
expuestas en el flake (`7e14176`/`72fa827`) y **validadas en AVD x86_64**
(`mode=m15` `50229981149`); aarch64 en AVD/teléfono para M15, build de
checks del catálogo completo y Android 15 16 KiB con flujo normal de Termux
(B22) siguen pendientes. El teléfono físico aarch64 sí validó la matriz base
m18 (ver arriba), no así M15/S2-zlib P1/16 KiB.

**Evidencia del propietario en teléfono físico (2026-12-18, rama
`fix/m20-native-nix-ux`)**: con el input `termux` corregido a la ruta local
activa y `http2=false`/`http-connections=2`, el propietario confirmó en el
teléfono físico que el toolchain se descarga, `nix develop` entra y ejecuta
`termux-mkShell-ok`, `clang` está disponible, `nix build` termina y
`result/bin/tp-c` devuelve `termux-packages C OK`; también neovim (~20 s),
git, `nix shell`, `nix run`, flakes manuales con catálogo remoto y
`nix build` remoto con `result/bin/hello`. No hay RUN_ID/log de CI adjunto:
se registra como observación del propietario en
`docs/evidence/owner-phone-2026-12-18.md`, no como PASS de CI; la matriz
`mode=m15` ampliada (plantillas sin editar, lock remoto, `flake init/new`,
`doctor` si existe) queda pendiente de publicar snapshot/bootstrap y
ejecutarse en CI/AVD.

## Estado de plataformas / API y de los scripts nuevos

- **Android 13 x86_64 (AVD CI)**: entorno con ejecución real registrada
  arriba (`mode=full`, `bench`, `m15`), más la matriz `ci/android-full.sh`
  fase D (fixture v1/v2, migración, conffiles, concurrencia, GC),
  `mode=m15` exclusivamente publicado y `mode=s2` con P1 publicado
  (`50220527508`, `s2-ripgrep` `verified-s2`; histórico `50197791076`
  invalidado); no sustituye al teléfono físico (SELinux/seccomp reales).
- **Android 15+ / páginas de 16 KiB**: AVD API 35 `google_apis_ps16k`
  ejecutado (`50199932278`, `50202656572`, `50203978377`): `PAGE_SIZE=16384`
  confirmado, **1502 segmentos ELF64 LOAD >=16 KiB**, `nix` y `nix-store`
  2.36.0 ejecutan, `nix store prefetch-file` local y `flake search` PASS.
  La APK oficial de Termux v0.118.3 no carga en 16 KiB (`libtermux-bootstrap.so`
  alineado a 4 KiB: `dlopen failed: empty/missing DT_HASH/DT_GNU_HASH`,
  upstream termux-app#5156, B22) y Android 15 bloquea la red al uid de la
  app tras el crash; por eso el camino 16 KiB usa `ci/termux-16k-extract.sh`
  bajo `run-as` y `SMOKE_LOCAL_ONLY=1` (SKIP honestos de cache/flake remoto
  y validación local `nix eval`). Run **`50205220141` success `FAILS=0`**:
  `PAGE_SIZE=16384`, 1502 segmentos ELF64 LOAD >=16 KiB, `nix`/`nix-store`
  2.36.0, prefetch local, `nix eval 1+1=2`, `builtins.storeDir` y flake
  search (flake local del bootstrap, no el publicado); SKIP de cache/flake
  build-run. El fallback deja directorios internos del store posiblemente
  0755 (solo validación de ejecución, no store inmutable para GC/instalación).
  `mode=full`/`m15` en 16 KiB con Termux normal (APK oficial) siguen
  pendientes de una APK upstream compatible; el AVD x86_64 emula páginas de
  16 KiB, no es aarch64 real.
  **APK master validada en smoke y parcialmente en full (2026-12-18)**:
  `ci/build-termux-16k-apk.sh` construye en Actions `termux/termux-app` en el
  commit pineado `e2b18af452cd4a67e349e85a2de74b226613717b` (NDK
  `29.0.14206865`, `compileSdk 36`, tarball del commit, solo `CI=true`) y
  `ci/verify-apk-16k.sh APK` comprueba que cada `lib/**/*.so` (x86_64 y
  arm64-v8a si existen) tiene `PT_LOAD` con `p_align >= 0x4000`, que el zip
  bootstrap embebido en `libtermux-bootstrap.so` es `2026.02.12-r1` (sha256
  por ABI) y `zipalign -c -P 16 4` (fail-closed con `REQUIRE_ZIPALIGN=1`). El
  workflow expone `termux_apk_source=master` y `termux_app_commit` (default el
  SHA pineado); con `master` instala esa APK verificada y no usa el fallback
  `ci/termux-16k-extract.sh`, que queda solo para `source=release`. La APK
  master se compiló/verificó en `50216747519`; el smoke **`50217694942`
  success `FAILS=0`** valida la APK (ELF ≥16 KiB, bootstrap
  `2026.02.12-r1`, `zipalign OK`), AVD API 35 `ps16k` `PAGE_SIZE=16384`,
  `manual=0`, Nix 2.36, prefetch local, copy firmado de hello desde cache y
  ejecución y flake search. `mode=full` con APK master (`50218435443`, `50225103074` y
  **`50241988373`**): **69 PASS** en Fases A/B/C (bootstrap normal, pkg/nix
  profile/rollback/upgrade no-op, nano, reinstall, perfil alterno, nix
  shell/run/search/eval/repl, GC), seguido de **kernel BUG** `mm/internal.h:1340`
  en `vma_expand` ← `setup_arg_pages` ← `load_elf_binary` ← `execve` de
  `bash` justo en `nix flake check local trivial`, sobre kernel
  `6.6.50-android15-8-g8adecb593e9b-ab12525588` con `page_shift=14` (BUG de la
  emulación 16 KiB x86_64, no aserción FAIL). Diagnóstico 2026-12-18:
  `50241136261` con `-memory 3072` falló antes de la matriz porque
  `lowmemorykiller` mató `com.termux` (RSS 119 MB) al arrancar; el workflow
  pasó a `-memory 6144` + 30 s de asentamiento y `-show-kernel` en AVD
  16 KiB; `dmesg` dentro de `run-as` está denegado por SELinux
  (`klogctl: Permission denied`), por eso la traza se captura con
  `-show-kernel` en `emulator.log` (evidencia archivada en
  `docs/evidence/16k/`: `panic-50241988373.txt`,
  `full-50241988373.log`, `pagesize-50241988373.log`). No hay workaround de
  usuario para el BUG del kernel emulado; `50219448508` falló por HTTP 429 de
  Maven Central al bajar Gradle (externo). No se declara PASS del `mode=full`
  completo en 16 KiB ni del flujo con APK oficial v0.118.3, que sigue rota
  upstream (B22); aarch64 real 16 KiB sigue pendiente.
- **aarch64 físico (SM-G781U, Android 13 SDK 33, aarch64)**: **validado m18
  (2026-12-18)**. `dev/device-validate-m13.sh --with-interrupt` con bootstrap
  `m18` aarch64 `2d9bb67e…1094` instalado por swap firmado (prefijo anterior
  en `usr-n`, home conservado; SELinux `Enforcing` verificado por adb shell,
  `Seccomp: 2`, `PAGE_SIZE 4096`) dio **`RESULTADO: FAILS=0`** (63 PASS,
  1 SKIP por permisos de app para consultar SELinux; log
  `$HOME/m18-validate/validate-clean.log`, archivado junto con `bench.log`/
  `bench.tsv` y `syscall-probe.json` en `docs/evidence/m18/`): `pkg update/install hello/remove/
  rollback`, `nix profile add/remove/rollback`, `pkg rollback` ripgrep,
  upgrade no-op, perfil adicional, GC, `nix profile upgrade --all` sobre el
  perfil compartido (rc=0, sin actualizaciones pendientes), firmas de caché
  (`nix store verify --sigs-needed 1` hello/ripgrep/jq), flake remoto
  `tarball+https` con `narHash` y jq desde cache firmada, interrupción SIGKILL
  de `pkg install git` + recuperación y `nix-store --verify --check-contents`.
  Sonda syscall con letales `openat2`/`fchmodat2`/`clone3`/... en
  `$HOME/m18-syscall-probe.json`. Límite: la actualización real v1→v2 sobre
  perfil compartido está verificada en AVD x86_64 (fase E `50153305530`); en
  el teléfono se repitió `nix profile upgrade --all` no-op. M15/S2-zlib P1/16 KiB
  en teléfono siguen pendientes. El teléfono ejecuta scripts del bootstrap
  `m18` (las optimizaciones de `5731c56` aún no están en ese binario) y su
  benchmark es más lento que el AVD x86_64 (ver arriba).
- **Matriz CLI en runner Linux (`ci/cli-compat.sh`)**: **ejecutada en CI**
  (`flake-eval` run `50139759319`, x86_64 y aarch64): `PASS=54 SKIP=2
  FAIL=0` en ambas; valida Nix 2.36 oficial con store lógico Termux, no
  Bionic/SELinux/seccomp. SKIP honestos: `copy-sigs` y `nix-copy-closure`.

## `ci/cli-compat.sh` (matriz CLI en runner Linux)

Objetivo: ejecutar de forma real los comandos de `docs/COMPATIBILITY.md`
§A/B/D/E que figuraban como "implementada sin evidencia suficiente", en un
runner Ubuntu con **Nix 2.36.0 oficial** y el **store lógico de Termux**
(`NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_CONF_DIR`,
`NIX_LOG_DIR`). No duplica los flakes (`ci/flake-commands.sh`/`flake-eval.sh`)
ni lanza builds de paquetes del catálogo: usa archivos temporales y
derivaciones triviales con `/bin/sh` del runner (`sandbox = false`).

Invocación en CI (mismas variables que `flake-eval.yml`):

```bash
bash ci/cli-compat.sh
```

Requisitos de entorno:

- `NIX_STORE_DIR`, `NIX_STATE_DIR`, `NIX_CONF_DIR` del store lógico Termux;
  `nix.conf` con `experimental-features = nix-command flakes`,
  `sandbox = false` y `system = <arch>-android` (o el del host).
- `NIX_LOG_DIR` para `nix log`/`copy-log` (si falta, el script usa uno
  temporal); `python3`, `curl`, `timeout` (coreutils), `/bin/sh`; `git`
  opcional (si falta, el `nix profile upgrade` real es SKIP honesto).
- Aísla el registro de usuario y la caché de fetchers en `$tmp`
  (`NIX_CONFIG_HOME`, `NIX_CACHE_HOME`); no toca el registro real del runner.

Salida: una línea `PASS: ...`/`FAIL: ...`/`SKIP: ...` por caso con motivo y
`RESULTADO: FAILS=N`; exit code = FAILS. PASS exige comportamiento esperado
con salida/efecto real (no rc=0 con salida vacía).

Casos cubiertos y expectativa:

- **Perfiles** (perfiles temporales): `nix profile history`,
  `diff-closures`, `wipe-history` sobre paths triviales añadidos con
  `nix store add-file`/`profile add` (formato real 2.36: `Version N`,
  `Version 1 -> 2:`, `∅ -> ...`); `nix profile upgrade --all` sobre paths
  no-flake (aviso documentado, rc 0) y upgrade real con fixture git local
  `git+file://` que cambia `1.0 -> 2.0` (path nuevo verificado en el perfil).
- **Registro**: `nix registry add/list/pin/resolve/remove` con
  `flake-registry`/`--registry` temporal (`$tmp`), sin red.
- **Config**: `nix config show`, `show --json`, `show <setting>`,
  `nix doctor` (alias deprecated de `config check`) y `nix config check`
  con checks `[PASS]`.
- **Hash/NAR**: `nix hash file` (SRI/base16 contrastado con sha256 real),
  `to-sri`/`to-base32`/`convert`/`path` (contrastado con sha256 del NAR),
  `nix nar pack/ls/cat/dump-path` (NAR real y contenido extraído).
- **Derivación trivial**: `nix derivation show` (JSON 2.36), `nix log`,
  `nix store copy-log --to file://...` + `nix log --store file://...`,
  `nix why-depends` entre derivación trivial y su input/referencia,
  `nix store build-trace info --json` (con `--extra-experimental-features
  ca-derivations`), `nix store repair` (corrompe el path trivial y lo
  repara desde su deriver; si el entorno exige root/daemon/sustituto se
  clasifica SKIP honesto con motivo).
- **Store**: `nix store add/add-file/add-path` (coincidencia con
  `nix-store --add`/`--add-fixed`), `cat`, `ls --json`,
  `path-from-hash-part`, `delete` (path sin roots), `dump-path`,
  `make-content-addressed --json`; `nix-store --dump`/`--restore` (incluido
  pipe directo `nix store dump-path | nix-store --restore`) y
  `nix-store --export/--import` (delete + import en el mismo store).
- **SKIP honestos**: `nix store copy-sigs` (no hay binary cache con firmas
  en el runner) y `nix-copy-closure` (requiere ssh/segundo host; no se
  ejecuta ssh falso).
- **Limitación Android vs no aplicable**: este runner valida la lógica CLI y
  el formato de Nix oficial con store lógico Termux, pero **no** Bionic,
  SELinux, seccomp ni el binario del port; no es build de catálogo ni
  payload Android. Las derivaciones triviales usan `/bin/sh` del host y
  `sandbox = false`. La validación Android sigue siendo `mode=full/m15` en
  AVD y `dev/device-validate-m13.sh` en teléfono.

## `dev/device-validate-m13.sh` (teléfono físico aarch64)

Script reanudable (actualizado en `dcdccc1`; **ejecutado en el SM-G781U el
2026-12-18 con bootstrap m18**; log `$HOME/m18-validate/validate-clean.log` (archivado en `docs/evidence/m18/validate-clean.log`),
`RESULTADO: FAILS=0`, 63 PASS, 1 SKIP por permisos de app), basado en
`dev/device-validate-m11.sh`, para M13: una transacción agrupada,
reanudable y con log en disco, segura para uid de app sin root. **No** usa
`pm clear`, no desinstala Termux, no toca root/SELinux/seccomp, no ejecuta
builds ni rutas del host, y solo hace `rm -f` de su pid temporal.

Lanzamiento dentro de Termux (copiar el script al teléfono y ejecutarlo con
el bash del prefijo):

```bash
bash dev/device-validate-m13.sh                 # sin test destructivo
bash dev/device-validate-m13.sh --with-interrupt # incluye SIGKILL a pkg install git
# re-ejecución tras desconexión: mismo comando; continúa por estado
```

- El script se re-ejecuta con **`setsid`** y redirige salida a
  `$HOME/m13-validate/validate.log` (`>>`); el pid queda en
  `$STATE_DIR/pid`.
- Variables: `TERMUX_HOME` (default `$HOME`/`/data/data/com.termux/files/home`),
  `PREFIX` (default `/data/data/com.termux/files/usr`), `VALIDATE_LOG`
  (default `$HOME/m13-validate/validate.log`), `VALIDATE_STATE` (default
  `$HOME/m13-validate/state`), `INTERRUPT_DELAY` (default 3 s). Opciones:
  `--with-interrupt`, `--force`, `--log FILE`, `--state-dir DIR`.
- Reanudable: cada paso completado deja marcador en `$STATE_DIR/done`; al
  relanzar se registra `SKIP` por reanudación y se detecta el estado real
  (perfil/PATH/`pkg`) antes de mutar, con timeouts en toda operación
  `pkg`/`nix`.
- Contexto/invariantes: `uid` de app (no 0), arquitectura `aarch64`,
  `getenforce` = `Enforcing` (o `SKIP` si no hay herramienta), `Seccomp: 2`
  en `/proc/self/status`, `nix --version`, `manager=nix` (vía
  `termux-nix status`/archivo `manager` si existe), `pkg` resolviendo al
  shim `$PREFIX/bin/pkg`.
- Matriz: `pkg update`; `pkg install hello` + ejecución; `nix profile list`
  y `--json` compartidos con el perfil por defecto; `pkg remove hello` +
  `pkg rollback`; `nix profile add termux#ripgrep` con ejecución inmediata;
  `nix profile remove`/`rollback` de ripgrep; `pkg remove`/`pkg rollback`
  cruzados; `pkg upgrade`; perfil adicional
  `nix profile add --profile $HOME/alt-profile termux#hello` aislado;
  `nix store gc` conservando hello/ripgrep.
- Interrupción: **solo** con `--with-interrupt`; sin la opción se registra
  `SKIP` con motivo. Con la opción: retira `git` si estaba, lanza
  `pkg install git` bajo `setsid`, mata el grupo con `SIGKILL` tras
  `INTERRUPT_DELAY`, verifica `nix-store --verify --check-contents`,
  `pkg list-installed` y `nix profile list --json`, reintenta la instalación
  y ejecuta `git --version`.
- Snapshots `$STATE_DIR/snapshot-before.txt` y `snapshot-after.txt` (uid,
  arch, SELinux, Seccomp, versión de Nix, manager, hash/censo del perfil,
  tamaño del store, `pkg list-installed`) y comprobación de que
  uid/arch/SELinux/Seccomp no cambian.
- Salida: `PASS`/`FAIL`/`SKIP` y `RESULTADO: FAILS=N` (exit code = FAILS).
  Resultado vigente (2026-12-18, bootstrap m18 aarch64 `2d9bb67e…1094`):
  **`RESULTADO: FAILS=0`**, 63 PASS y 1 SKIP honesto de SELinux por permisos
  de app; log `$HOME/m18-validate/validate-clean.log` (archivado en `docs/evidence/m18/validate-clean.log`); sonda syscall en
  `$HOME/m18-syscall-probe.json`. Límite: la actualización real v1→v2 sobre
  perfil compartido no se repitió en teléfono (solo `nix profile upgrade
  --all` no-op); sigue verificada en AVD x86_64 (`50153305530`).
