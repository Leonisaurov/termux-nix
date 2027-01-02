# Compatibilidad real con Nix 2.36.0 (auditoría M16)

Estado: auditoría M16 actualizada sobre `main` (`7d4a437` o posterior) con
corte de estado vigente 2026-12-18; la base original de la auditoría fue
`1631cbd`. Se incorporan los hechos verificados de M13/M14/M15/M16 y los runs
de CI disponibles de 2026-12-17 y 2026-12-18; solo se citan runs confirmados
verdes y lo no ejecutado se marca pendiente. Ver el estado vigente por
capacidad en `HANDOFF.md` (sección «Estado vigente») y el detalle en
`docs/TESTING-RESULTS.md`, `docs/ANDROID-VALIDATION.md` y
`docs/TESTING-MATRIX.md`.
Alcance: port **nativo Bionic/Android**, single-user, store lógico
`$PREFIX/nix/store`, sin daemon y con `sandbox = false` por defecto
(`docs/adr/0001-native-bionic-port.md`, `docs/adr/0003-store-location.md`,
`docs/adr/0004-single-user-no-daemon.md`, `docs/adr/0005-sandbox.md`).

## Cómo leer esta auditoría

Categorías usadas en todas las matrices:

| Categoría | Significado operativo |
| --- | --- |
| **compatible y verificada** | Hay ejecución registrada con PASS en al menos un entorno del repo, con archivo/línea y, si consta, run de CI. |
| **compatible parcialmente** | Una parte del comando/flujo tiene ejecución PASS, pero falta un escenario relevante (perfil compartido, Android real, ejecución nativa, etc.). |
| **implementada sin evidencia suficiente** | El comando existe en el binario Nix 2.36.0 y/o en el código del repo (con tests unitarios locales o con Nix simulado en algunos casos), pero **no hay ejecución real registrada** (CI/AVD/teléfono) que verifique el flujo completo. |
| **pendiente** | Funcionalidad planificada en M13/M14/M15 o no cableada en el producto; no hay implementación verificable todavía. |
| **limitada por Android** | La función existe, pero Android/Bionic/SELinux/seccomp impiden o restringen su uso; hay medición o decisión documentada. |
| **no aplicable** | Fuera del objetivo del port (p. ej. NixOS, daemon multiusuario, nixpkgs GNU/Linux). |

Entornos citados: **CI Linux** = runner Ubuntu con Nix oficial 2.36.0 y store
lógico de Termux (no es dispositivo Android); **AVD Android** = emulador Android
x86_64 con Termux debug APK y `run-as` de CI; **Termux Runtime** = userland
Termux sobre host Linux (nivel 2 de `TESTING.md`); **DroidLoom** = emulador
Android x86_64 con SELinux deshabilitado; **teléfono físico** = SM-G781U,
aarch64, Android 13, SELinux Enforcing.

Toda fila sin ejecución registrada dice literalmente **sin evidencia de
ejecución**. Las referencias `src/nix/...` son a la fuente de Nix 2.36.0
(tag `88907193c54fcd5184cf59d14b693188e2875168`; copia local
`/tmp/opencode/nix-src`), no a archivos del producto.

Estado de ejecución CI citado en esta actualización (corte `7d4a437`,
2026-12-17, histórico de la redacción inicial):
- `flake-eval` run `50139759319` (head `6b5b992`, x86_64 y aarch64) **success**:
  `nix flake show/search/build/profile/shell`, `termuxpkgs eval-smoke`
  (`FAILS=0`, contexto `appendContext` e `inputDrvs`), `flake-commands`
  (`FAILS=0`), `flake-remote` (`FAILS=0 SKIPS=0`), `cli-compat`
  (`PASS=54 SKIP=2 FAIL=0`) y `s2-canaries` (13/13 canarios clasificados en
  ambas arquitecturas). Run previo verde `49947196039` (base M12/M15).
- `publish`: x86_64 run `50142857003` **success** (snapshot `b2f77fbf…`,
  `VERIFY-REMOTE-OK`); aarch64 run `50145382778` **success** e **idempotente**
  (`snapshot sin cambios funcionales: 2e9553ba…`, `VERIFY-REMOTE-OK`). Fallos
  transitorios documentados: `50033366166` (`connection reset of peer` al
  descargar un tar, antes de los reintentos) y `50142864507` (solo deploy de
  Pages: `Fetching artifact metadata failed`, resuelto en el reintento).
- AVD x86_64: `mode=full` runs `49985348325` y `50008970975` **FAILS=0**;
  `mode=bench` `49985351993`/`49997853197` **BENCH OK**; `mode=m15`
  `49965058332`/`50007064564` **FAILS=0**. La matriz nueva de esta ronda
  (`mode=full/m15/bench/s2` con activación optimizada, fixtures M13 y
  toolchain declarativo) se registra en `PROGRESS.md` y
  `docs/ANDROID-VALIDATION.md` con su log; no se marca PASS sin run.
- `lint`/`catalog`/`bootstrap`: lint verde en los commits integrados; bootstrap
  `m13` reconstruido en runs `50141910958` (x86_64, sha256 `77f7f708…`) y
  `50141918414` (aarch64, sha256 `81c1deed…`).

Estado vigente (corte 2026-12-18 cierre, bootstrap `m19` x86_64
`eeebbea2…825f` / aarch64 `65e1d4c9…c216`; `m18` validado en teléfono
físico y conservado como histórico):

- **AVD x86_64 Android 13 (m19, commit `6f9cd41`, snapshot final
  `9ae1aa95…`)**: `mode=bench` **`50244985688` `BENCH OK`**
  (`pkg_install_hello_cold` 7.857 s, `pkg_install_ripgrep_cold` 4.117 s,
  `pkg_remove_ripgrep` 3.025 s, `pkg_rollback` 2.322 s,
  `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s,
  `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s, perfil grande y
  fixture v1/v2; log/TSV en `docs/evidence/m19/`); `mode=m15`
  **`50244989868` success `FAILS=0`** (flake publicado; plantillas C/C++/
  Autotools/CMake/Meson/Python, Rust/Go/Node/Java 21 y 17; **npm 12.2.3**
  del flake publicado: `--version`, instalación offline `ms 2.1.3` y
  ejecución con node); `mode=s2` **`50244994748` success `FAILS=0`**
  (`s2-ripgrep` y `s2-zlib` `verified-s2` x86_64 4 KiB; bindings
  `5l6kwj5i…`/`i1wq6hq6…`, builds `50218401752`/`50222568419`, P1
  `50220527508`/`50240735426`, `s2-package` `50222568419`/`50241836`
  success `bindingMatches=true`, `bindingMismatches=[]`; aarch64
  `static:autonomous`); `mode=remote` **`50246023583` success `FAILS=0`**
  (agregador `50b7fa7e…`, snapshots `9ae1aa95…`/`1773173c…`);
  `mode=full` m19 **`50247576991` success `FAILS=0`** (193 PASS, 2 SKIP; log
  `docs/evidence/m19/full-50247576991.log`); el intento previo `50244981877`
  falló 1 aserción de restauración Fase E por una carrera del motor tras
  SIGKILL (enlace en B con journal en A), corregida en
  `scripts/termux-nix-activate` (Python y bash) con tests de regresión.
  Históricos m18: `mode=full` `50153305530`, `mode=bench` `50194438466`,
  `mode=m15` `50198793747`/`50202722848`/`50209211898`/`50229981149`,
  `mode=s2` `50220527508`/`50218401752`/`50222568419`;
  `50217694942` smoke 16 KiB.
- **Teléfono físico aarch64 SM-G781U** (Android 13 SDK 33, aarch64, SELinux
  Enforcing verificado por adb shell, Seccomp 2, PAGE_SIZE 4096): bootstrap
  `m18` aarch64 `2d9bb67e…1094` instalado por swap firmado (prefijo anterior
  `usr-n`, home conservado); `dev/device-validate-m13.sh --with-interrupt`
  **`FAILS=0`** (63 PASS, 1 SKIP SELinux por permisos de app; log, benchmark
  y sonda archivados en `docs/evidence/m18/`): pkg update/install/remove/
  rollback, nix profile add/remove/rollback, pkg rollback ripgrep, upgrade
  no-op, perfil adicional, GC, `nix profile upgrade --all` compartido (rc=0),
  firmas de caché, flake remoto `tarball+https` con `narHash` y jq firmado,
  SIGKILL de `pkg install git` + recuperación y
  `nix-store --verify --check-contents`; benchmark físico m18 `BENCH OK`.
  Límite: actualización real v1→v2 sobre perfil compartido solo en AVD
  (`50153305530`); en teléfono fue no-op. Al cierre el dispositivo está
  desconectado a propósito (`docs/evidence/m18/phone-unavailable-2026-12-18.log`):
  B6/M15/16 KiB/benchmark m19 en teléfono **BLOQUEADOS por hardware no
  disponible** (comando en `BLOCKERS.md` B6).
- **CI Linux**: `remote-flake` **`50219656058` (`FAILS=0 SKIPS=0`)**;
  B13/B14 abiertos como infraestructura; `s2-package` `50242401836` success;
  `lint` success en los commits integrados.
- **Catálogo B16**: **completo, 3064/3064 expuestos, 0 gaps (0 lotes)**;
  `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo cabecera);
  snapshot final x86_64 `9ae1aa95…` (`publish` `50243360464` success),
  aarch64 `1773173c…` (`publish` `50230012487`). Cola final `50232435481`,
  `50234397855`, `50236453407`, `50239021113`, `50240633849`, `50241902982`,
  `50242999370` (`atuin` 18.29.0), todos `catalog` success. Histórico:
  lotes 1..10 (2869/195/5), 2549/515/13, 2589/475/12, 2466/598/15 y
  2410/654/17. `octomap-static` no instalable aparte (restricción
  `octomap=1.10.1` vs 2.0.1; no es gap del flake).
- **Android 15 / 16 KiB (B22)**: fallback `50205220141` `FAILS=0`; APK
  master smoke `50217694942` `FAILS=0`; `mode=full` master `50241988373`
  (6144 MB + asentamiento + `-show-kernel`) **69 PASS** A/B/C y **kernel
  BUG** `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ←
  `load_elf_binary` ← `execve` de `bash` en `nix flake check local trivial`
  (kernel emulado 6.6.50-android15 `page_shift=14`; evidencia
  `docs/evidence/16k/`; el extracto archivado contiene `vma_expand` y
  `Kernel panic`, la línea `mm/internal.h:1340` es diagnóstico reportado
  según `docs/16K-EMULATOR.md:21-57`); antes `50241136261` con 3072 MB murió
  por `lmkd`. API oficial v0.118.3 y aarch64 real 16 KiB pendientes upstream.
  `50363603389` (API 36.1): failure de entorno por `/data` ~800 MB, logcat 4
  líneas `hasReadColorBufferDma`; `50365998007`: failure assert
  `mapper.ranchu`/`hasReadColorBufferDma` y `Broken pipe (32)` (userdata 4
  GiB, Google Issue Tracker 546200928/557246813); `50368296283`: flags
  overridden disabled, assert persiste y `AVD_TARGET=unknown` (fix `488e68c`
  cmdline-tools >=23/24/cache v3); `50371149105`: cmdline-tools 24/target OK,
  `/data` 5.8G/4.8G libres, pero assert y crash-loop `system_server`
  (mitigación SystemUI/esperas/cache v4 en `69d2f9b`); **`50373734861`**:
  `PAGE_SIZE=16384`, kernel `6.12.38`, `CMDLINE_TOOLS_REVISION=24.0`,
  `AVD_TARGET=target=android-36.1`/sysdir OK, `/data` 5.8G/4.7G libres,
  `SYSTEMUI_DISABLED=1`, `SYSTEM_STABLE=1`, install intento 1 Success,
  **69 PASS, 0 FAIL** y cuelgue en `nix flake check local trivial` por
  WARNING kernel `maple_tree.h:748` (`commit_merge`/`vma_shrink`/
  `expand_downwards`, `execve` bash PID 28010), **timeout 124, NO PASS**;
  logcat 1 assert `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan
  rc=1); sin kernel BUG/panic; no es fallo de Nix/Termux Nix. **Cierre B22**:
  emulación x86_64 16 KiB defectuosa en kernel (BUG/panic 6.6.50 API35;
  WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1); **no bloquea release
  4 KiB**; APK oficial v0.118.3 y aarch64 físico 16 KiB pendientes upstream.
  Evidencia en `docs/evidence/m20/` (`full-50373734861.log`,
  `pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
  `termux-install-50373734861.log`, `interim-16k-50373734861.txt` y runs
  previos). CI: `lint` `50373726438` success sobre `69d2f9b`; `50365987903`
  success; `50368287729` success; `50364392000` success (tras failure RSS de
  `50363543873`); `50371138721` histórico sin resultado final; `main`
  `b431e14` (recovery integrado) pendiente de lint/CI. Catálogo M20:
  `scripts/recover-catalog-deps.py` recupera deps legacy (x86_64 0
  errores/3061 installable; aarch64 0 errores/3067 installable/1 published
  `gitea`), sin publicar (`docs/CATALOG-SYNC.md`). B6 bloqueado (`tx status`
  offline); `verified-s2` sin cambios; no se borran NAR.
- **Canarios AVD `mode=canaries` `50404236566` (M20, main `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`)**:
  **success**; `canaries-x86_64-50404236566.log` **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`), 22 canarios/8 familias, 22/22 executable PASS, 21/21
  functional PASS (`nano` functional SKIP honesto). Validación local
  `--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
  `contradictions=0` (`functional=20`, `executable=1`, `autonomous-verified=2`
  ripgrep/zlib, `installable=3040`, `incompatible=1`, `published=0`, total
  3064). Run previo `50401482262`: 18 PASS/4 FAIL corregido en
  `1268064`/`3028358` (histórico). CI final: `lint` `50404227483` success
  sobre `3028358`, `lint` `50398577443`/`50401476137`/`50401753200` success,
  `flake-eval` `50401753095` success, `catalog` `50401475899` success sin
  builds, canaries `50404236566` success. Native UX y M20 están integrados en
  `main` y publicados en la release consolidada M20 (fixture, caché firmada,
  Vim reparado y bootstraps definitivos; evidencia final en
  `docs/evidence/m20/README.md` y `PROGRESS.md`); `verified-s2` sin cambios;
  no se borran ni automatizan NAR.

## Distinciones obligatorias (no mezclar niveles)

1. **Evaluar paquetes aarch64 en runner x86_64 Linux ≠ ejecutar nativo en
   dispositivo Android.** La generación de cache usa el Nix oficial de Ubuntu
   con `NIX_STORE_DIR=$PREFIX/nix/store`, `system=$arch-android` y un prefijo
   Termux falso; el payload del `.deb` nunca se ejecuta, solo se desempaqueta
   con `dpkg-deb -x` (`PROGRESS.md:290-311`). Por eso un runner x86_64 produce
   store paths aarch64 idénticos, pero eso **no prueba** ELF Bionic ni
   seccomp/SELinux en el teléfono.
2. **Presencia en el flake ≠ ejecución verificada del paquete.** El flake
   reconstruye el `.drv` y expone store paths publicados (`docs/FLAKE-DESIGN.md:25-69`);
   que un paquete figure en `catalog.json` o que `hello` se ejecute no
   significa que los ~2.000+ paquetes expuestos se hayan ejecutado en Android.
   M15 añade `apps`, `devShells`, `templates` y `termuxpkgs` al flake, y el
   `eval-smoke` de CI (run `49947196039`) es **evaluación**, no un build ni una
   ejecución en Android (`ci/flake-eval.sh:226-236`; `docs/TERMUXPKGS.md:1-8,262-284`).
   Las ejecuciones registradas de paquetes del catálogo son un subconjunto
   (p. ej. `hello`, `ripgrep`, `git`, `python`, `curl`, `openssl`, `7zip`,
   `nano`, `fish`; `PROGRESS.md:2025-2035`, `PROGRESS.md:2152-2165`,
   `PROGRESS.md:2196-2202`) y `family-tests.sh` prueba 10 familias en Termux
   Runtime (`dev/family-tests.sh:64-95`, `PROGRESS.md:1697-1707`).
3. **CI con Nix oficial en Ubuntu ≠ dispositivo Android.** `flake-eval` corre
   sobre Ubuntu 24.04 e instala el tarball oficial de Nix 2.36.0, con el store
   lógico de Termux (`ci/flake-eval.sh:1-13`; `.github/workflows/flake-eval.yml:47-86`);
   valida evaluación, store paths, firmas, `nix profile` y `termuxpkgs
   eval-smoke` (run verde `49947196039` en x86_64/aarch64), pero no ejecuta el
   binario Bionic ni las restricciones Android. El AVD x86_64 de CI sí ejecuta
   el binario Bionic de Termux bajo `run-as`, pero **no reproduce** el seccomp
   del teléfono (`BLOCKERS.md:29`; `PROGRESS.md:2126-2140`); los modos
   `full`/`bench`/`m15`/`s2` se ejecutaron en AVD x86_64
   (`50153305530`/`50194438466`/`50198793747`/`50229981149`, y `s2`
   vigente `50220527508`, histórico `50197791076`) y el 16 KiB con fallback
   bajo `run-as` (`50205220141`) y smoke de APK master `50217694942` en AVD
   emulado.
4. **Termux Runtime/DroidLoom ≠ teléfono.** Termux Runtime es un host Linux
   (nivel 2, `TESTING.md:8-13`); DroidLoom tiene SELinux deshabilitado y kernel
   del host (`docs/ANDROID-CONSTRAINTS.md:111-129`);
   `docs/DROIDLOOM-DIFFERENCES.md:18-26`. Los resultados de hardlinks, seccomp,
   `unshare` y selinux solo son concluyentes en el teléfono físico.

## A. Comandos CLI principales de Nix

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix build` (flake/cache y build local) | **compatible parcialmente** | Flake: `ci/flake-eval.sh:117-147`, run `49947196039` (x86_64/aarch64, head `366f0c0`); AVD `ci/android-smoke.sh:94-104` (`49931016196`, `49932775844`); **M15 build real en AVD desde flake publicado** `50198793747`/`50202722848`/`50209211898` (C/C++/Autotools/CMake/Meson/Python con el toolchain del catálogo; ELF ejecuta; previo con prefetch manual `50007064564`, histórico); legacy `PROGRESS.md:58-67`; `TESTING-RESULTS.md:20,47` | CI Linux (Nix oficial Ubuntu x86_64/aarch64), AVD Android x86_64, Termux Runtime x86_64 | `nix build termux#hello` sustituye el path firmado; M15 construye derivaciones propias en AVD x86_64 con el toolchain del catálogo desde la cache firmada; los paquetes publicados del catálogo siguen siendo S1 (`.deb`) y no hay build nativo de recetas del catálogo en Android ni aarch64/teléfono. |
| `nix run` | **compatible y verificada** | `ci/android-smoke.sh:105-112`; `PROGRESS.md:2354-2359` (AVD smoke `49931016196`, final `49932775844`); `scripts/gen-flake.py:371-387` (`apps`); `ci/flake-eval.sh:51-59` + run `49947196039` (`nix flake show` PASS); AVD `mode=full` `49985348325`/`50008970975` y `mode=m15` `50198793747` (`nix run termux#hello`) | AVD Android x86_64, CI Linux (exposición de `apps`) | Verificado `nix run termux#hello` en AVD M12 y en `mode=full`/`mode=m15` con bootstrap m13/m18; teléfono/aarch64 pendientes. |
| `nix shell` | **compatible y verificada** | `ci/flake-eval.sh:213-220`; run `49947196039` (x86_64/aarch64); AVD `mode=full` `49985348325` (`nix shell termux#hello --command hello` en fase C), `mode=s2` histórico `50197791076` y vigente `50220527508` (`nix shell <adaptado>` / `rg` en `env -i`); `docs/ANDROID-VALIDATION.md` | CI Linux (Nix oficial Ubuntu), AVD Android x86_64 | En CI evalúa/construye el entorno y ejecuta `/bin/true`; en AVD x86_64 se ejecutó `nix shell` con hello y con el adaptado S2; teléfono/aarch64 pendientes. |
| `nix develop` | **compatible y verificada** | Comando `src/nix/develop.cc:649-687` (resuelve `bashInteractive` del input `nixpkgs` del proyecto o del registro); `devShells.default` condicional en `scripts/gen-flake.py`; `mkShell` en `nix/termuxpkgs`; **`nix develop (mkShell)` PASS en AVD** runs `49965058332`, `50007064564`, `50154403273`, `50198793747`/`50202722848`/`50209211898`; `docs/TERMUXPKGS.md`; CI `49947196039`/`50139759319`/`50154723369` | AVD Android x86_64, CI Linux (evaluación) | Verificado en AVD/telefono físico con `mkShell` propio y M15 en corridas previas; Native UX integrado en `main` añade en el flake `legacyPackages.<system>.bashInteractive = bash` y en las plantillas `inputs.nixpkgs.follows = "termux"`, eliminando el aviso `cannot find flake 'flake:nixpkgs'` sin alias global y respetando un `nixpkgs` explícito. La validación de la rama en `mode=m15` `50412372296` (commit `b9f553e`, staging `staging-ux-50411895203`) pasó con `nix develop --command` y `SHELL` del store sin el aviso; `flake-eval` aarch64 `50413700924` PASS; evidencia histórica en `docs/evidence/ux-2026-12-18/README.md`. La validación definitiva de la release M20 (Pages oficial, bootstrap `v0.2.2-m20`) está en `docs/evidence/m20/README.md`. El teléfono físico con bootstrap publicado confirmó `termux-mkShell-ok`, clang, `nix build` y `result/bin/tp-c` (observación del propietario 2026-12-18 en `docs/evidence/owner-phone-2026-12-18.md`). |
| Alternativas y ejecutables de paquetes Termux (`vim`, `update-alternatives`) | **implementado y con pruebas unitarias** | `scripts/termux-nix-activate` instala `$PREFIX/bin/update-alternatives` (el postinst upstream exige esa ruta) y soporta maestros/esclavos (`--slave`), prioridades, `--set`/`--auto`, `--remove`, `--query`, `--list`, lock y refresco; `tests/test_activation.py` cubre guard upstream, esclavos, rollback y limpieza; `scripts/audit-symlinks.py` clasifica enlaces colgantes; `scripts/gen-flake.py` usa `mainProgramPath` real en `apps` y genera una derivación derivada autocontenida para paquetes cuyo ejecutable principal sale de `bin/` (caso `vim`), sin tocar el NAR S1 original | CI local/unitario | Reparación en instalaciones existentes vía `termux-nix doctor`/`reconcile` (incluye ejecutar la sección de alternativas del postinst; el registro se lee en `$PREFIX/var/lib/termux-nix/alternatives.tsv`, la misma ruta que usa el shim); la derivación derivada expone `bin/vim`, `rview` y `rvim` con destinos existentes y no arrastra el paquete base al cierre del perfil (sin aviso `skipping dangling symlink` ni colisión en `nix profile add`/`pkg install`/`nix shell`/`nix run`); el NAR S1 original queda inventariado por `scripts/audit-symlinks.py` (`alternatives-expected`) sin modificar el store. Validado en AVD x86_64 `50412372296` (`pkg install vim`, edición real, `pkg rollback`/`pkg remove vim` limpian enlaces, `reconcile` idempotente, `nix profile add termux#vim` sin avisos, `nix run`/`nix shell`) y en la validación final M20 (`docs/evidence/m20/README.md`): la derivación reparada `-termux-repair` se publica firmada en `repair-cache`/`nar-repair-<arch>-N` (`x86_64` `vcz4j6fn…`, NarHash `sha256:1m6v0mag…`; `aarch64` `7zapqbj6…`, `sha256:1yfw7xpf…`), reproducible en dos builds limpios y sin enlaces dependientes del prefijo mutable; `nix build --max-jobs 0 termux#vim` se sustituye de la caché sin copia local de 35 MB. Migración real m19→m20 en `mode=uxmigration` y coexistencia con Vim base/alternatives en `docs/evidence/m20/`; `flake-eval` aarch64 `50413700924` PASS; ver `docs/evidence/ux-2026-12-18/`. |
| `termux-nix doctor` / `reconcile` | **implementado y con pruebas unitarias** | `scripts/termux-nix-reconcile.py` + `cmd_reconcile` en `scripts/termux-nix`; `tests/test_native_ux.py` cubre reparación de layout legacy (registro, `current`, ruta estable, `nix.conf`, plantilla obsoleta, alternatives) e idempotencia, preservando configuraciones personalizadas, store/perfil/generaciones; `doctor` diagnóstico sin modificar | Unitario (Python) | `--fix` es transaccional por archivo (tmp+rename), deja backups `.termux-nix.bak` y no borra el store; en AVD se prueba cuando el bootstrap publicado incluya el script nuevo. Validado en AVD x86_64: `50412372296` (`doctor` detecta enlaces alternatives rotos con error y `reconcile` repara/idempotente), migración histórica `50413692897` y migración real m19→m20 desde artefactos definitivos publicados (`pkg update` → `pkg upgrade termux-nix` → `pkg update` → `doctor`/`reconcile`, con preservación de permisos/HOME/store/perfil/generaciones/lockfiles y `pkg rollback`; `docs/evidence/m20/README.md`). `pkg update` sincroniza de forma transaccional `current`, ruta estable, registro y catálogo, con rollback completo ante fallo y backup del flake anterior (`tests/test_snapshot_update.py`). |
| Compatibilidad legacy (`NIX_PATH`, `default.nix`, `shell.nix`, `nix-build`, `nix-shell`, `nix-env`, `nix repl`) | **pruebas añadidas en CI Linux** | `ci/cli-compat.sh` ampliado: `nix-build default.nix`, `nix-shell shell.nix --run`, `NIX_PATH` con `import <legacy>`, `nix-env --set/-q` sobre perfil temporal y `nix repl` no interactivo; `docs/COMPATIBILITY.md` mantiene la distinción `nix-shell`/nixpkgs host no aplicable | CI Linux (Nix 2.36) | Sin `nixpkgs` GNU/Linux; `shell.nix`/`default.nix` propios con derivaciones triviales del catálogo/host; `nix-env --upgrade` con `<nixpkgs>` no aplica. |
| `nix repl` | **compatible y verificada** | `TESTING-RESULTS.md:36`; `PROGRESS.md:89-98` (suite y PoC) | Termux Runtime x86_64 | Verificado `nix repl` con readline y `1+1 -> 2`; sin prueba en teléfono/AVD. El test `simple` del harness tiene un grep propio fallido (`TESTING-RESULTS.md:74-76`). |
| `nix eval` | **compatible y verificada** | `TESTING-RESULTS.md:19`; `PROGRESS.md:65,2004,2038`; `dev/device-validate-m11.sh:30`; `ci/flake-eval.sh:105-115,226-236`; run `49947196039` (`nix eval` de `termuxpkgs`: import, mkDerivation `.drvPath`, mkShell, callPackage, overlays PASS en CI) | Termux Runtime, teléfono físico (aarch64), CI Linux | Verificado `1+1 -> 2`, metadatos del flake, eval con GC pesado en el teléfono y evaluación de `termuxpkgs` en CI; la evaluación de `mkDerivation` no es un build real. |
| `nix search` | **compatible y verificada** | `ci/flake-eval.sh:60-103`; run `49947196039` (x86_64/aarch64, `nix search termux hello` 0 s); AVD `ci/android-smoke.sh:86-93`; `PROGRESS.md:2326-2331,2357`; `docs/FLAKE-DESIGN.md:88-111` | CI Linux (x86_64 y aarch64), AVD Android x86_64 | Verificado sobre el flake `termux` (0 s, sin `.deb`, sin materializar catálogo). `nix search nixpkgs` no es objetivo (ver C). |
| `nix copy` | **compatible y verificada** | `TESTING-RESULTS.md:25,27`; `PROGRESS.md:313-335,407-452,1965-1966`; AVD `ci/android-smoke.sh:66-76`; `scripts/build-cache.sh:168-175` | Termux Runtime x86_64, Droidloom x86_64, AVD x86_64, teléfono físico aarch64 | Verificado `--to file://`, `--from file://`, HTTP y HTTPS con `require-sigs`; rechazo de clave desconocida y NAR corrupto. `--from ssh://` no verificado. |
| `nix path-info` | **compatible y verificada** | `PROGRESS.md:421` (Droidloom M6b); `docs/REMOTE-CACHE.md:53-61`; `scripts/termux-nix:1476` (`pkg info`) | Droidloom x86_64, CI Linux (verificación de cache) | Sin ejecución citada en teléfono físico; `pkg info` del frontend usa este comando. |
| `nix log` / `nix store copy-log` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `nix log` de build local, `nix store copy-log --to file://` + `nix log --store file://` | CI Linux | Sin prueba AVD/teléfono. |
| `nix hash` (`file`/`path`/`to-sri`/`to-base32`/`convert`) | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `hash file` base16/SRI contrastados con `hashlib`, `to-sri`/`to-base32` vs `convert`, `hash path` vs `sha256(NAR)` | CI Linux | `to-sri` es alias deprecado en 2.36; sin AVD/teléfono. |
| `nix nar` (`pack`/`ls`/`cat`/`dump-path`) | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `nar pack`, `ls --json`, `cat`, `dump-path` (alias deprecado) coinciden | CI Linux | Sin AVD/teléfono. |
| `nix derivation show` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: JSON de derivación trivial (`cli-compat-main`) | CI Linux | En Nix 2.36 `inputs.drvs` serializa claves por nombre de store path; sin AVD. |
| `nix why-depends` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `main -> dep` en derivaciones triviales | CI Linux | Sin AVD/teléfono. |
| `nix config show` / `nix config check` (`nix doctor`) | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `config show` (texto/JSON/clave), `doctor` (alias deprecado) y `config check` con checks `[PASS]` | CI Linux | `nix doctor` es alias de `config check` en 2.36; sin AVD. |
| `nix bundle` / `nix edit` / `nix fmt` / `nix formatter` | **implementada sin evidencia suficiente** | `src/nix/bundle.cc:134`, `src/nix/edit.cc:64`, `src/nix/formatter.cc:150`; sin evidencia de ejecución | Ninguno | Comandos auxiliares de Nix 2.36; no usados por el producto. |

## B. Perfiles, generaciones y `nix profile`

Nix 2.36 registra los subcomandos `add`, `remove`, `upgrade`, `list`,
`diff-closures`, `history`, `rollback`, `wipe-history` y el alias
`install -> add` en `src/nix/profile.cc:999-1017`. El perfil por defecto del
port es `$PREFIX/nix/var/nix/profiles/default` (`scripts/termux-nix:29`,
`docs/PROFILE-MIGRATION.md:109-114`). M13 está **implementado y validado en AVD
x86_64** (`mode=full` runs `49985348325` y `50008970975`, `FAILS=0`): `pkg`
usa `nix profile list/add/remove/upgrade/rollback` sobre ese perfil con
fallback `nix-env`; el bootstrap instala `termux-nix-profile-hook` y enlaza
`$HOME/.nix-profile` al perfil por defecto. `ci/android-full.sh` incluye
fixtures reales v1→v2, migración legacy explícita, conffiles, GC y
concurrencia (ver `docs/PROFILE-MIGRATION.md`); la evidencia AVD de la ronda
nueva se anota cuando termine el run.

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix profile add` | **compatible y verificada** | AVD x86_64 run `49985348325` (`FAILS=0`): `nix profile add termux#ripgrep` + `rg` inmediato, `pkg list-installed`, perfil adicional `--profile`; CI `ci/flake-eval.sh` run `49947196039`; teléfono físico m18 `nix profile add/remove/rollback` y perfil adicional (`dev/device-validate-m13.sh --with-interrupt`, `FAILS=0`, 63 PASS, 1 SKIP; log `$HOME/m18-validate/validate-clean.log`); `tests/test_m13_profile.py`; parche 0008 `scripts/termux-nix-profile-hook` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64, teléfono físico aarch64 | Verificado en perfil compartido + hook 0008 con activación inmediata y en teléfono físico m18; M15/S2 P1 en teléfono pendientes. |
| `nix profile remove` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile remove hello` + `pkg list-installed` sin hello y `pkg remove ripgrep` + ausencia en `nix profile list`/PATH; teléfono físico m18: `nix profile remove/rollback`, `pkg remove`/rollback y `pkg rollback ripgrep` (`dev/device-validate-m13.sh --with-interrupt`, `FAILS=0`; log `$HOME/m18-validate/validate-clean.log`); CI `49947196039`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64), teléfono físico aarch64 | Eliminación cruzada real verificada con `pkg` en AVD y teléfono físico m18; M15/S2-zlib P1/16 KiB en teléfono pendientes. |
| `nix profile rollback` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile rollback` restaura hello y ejecuta; `pkg remove hello`+`pkg rollback` cruzan; teléfono físico m18: `nix profile rollback`/`pkg rollback` (incl. ripgrep) pasan en `dev/device-validate-m13.sh --with-interrupt` (`FAILS=0`; log `$HOME/m18-validate/validate-clean.log`); CI `ci/flake-eval.sh` run `49947196039`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64, teléfono físico aarch64 | Rollback nativo sobre perfil compartido con activación inmediata en AVD y teléfono m18. |
| `nix profile list` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile list` sin `--profile` y `--json` válido con hello; teléfono físico m18: perfil compartido y `nix profile list` en `dev/device-validate-m13.sh --with-interrupt` (`FAILS=0`; log `$HOME/m18-validate/validate-clean.log`); CI `49947196039`; `scripts/termux-nix`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64, teléfono físico aarch64 | Incluye perfil por defecto `$HOME/.nix-profile` y migración implícita del perfil del bootstrap; verificado AVD y teléfono m18. |
| `nix profile upgrade` | **compatible y verificada** | `src/nix/profile.cc:694-738`; `ci/cli-compat.sh` run `50139759319` (x86_64/aarch64): `nix profile upgrade --all` real con flake git local `1.0 -> 2.0` (path nuevo, `version=2.0`), `history` con 1.0/2.0 y aviso en paths no-flake; `tests/test_m13_profile.py`; AVD `50153305530` fase D valida `pkg install/upgrade/rollback`, `nix profile upgrade --all/rollback` con fixture `foo` v1/v2 y perfil adicional; teléfono físico m18: `nix profile upgrade --all` sobre perfil compartido rc=0 sin actualizaciones pendientes (log `$HOME/m18-validate/validate-clean.log`) | CI Linux (store lógico Termux); AVD x86_64; teléfono físico aarch64 (no-op) | `pkg` conserva procedencia flake; en `mode=full` `49985348325`/`50008970975` solo `pkg upgrade` no-op y `reinstall`; el fixture v1→v2 real se ejecuta en `ci/android-full.sh` fase D (`50153305530`) y también en teléfono se repitió no-op; la actualización real v1→v2 en perfil compartido no se repitió en teléfono. |
| `nix profile history` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `nix profile history` (Version 1/2 y ficheros `hist-a.txt`/`hist-b.txt`), historia del flake git 1.0/2.0 | CI Linux | Sin ejecución en AVD/teléfono. |
| `nix profile wipe-history` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: deja una sola generación | CI Linux | `pkg clean` usa `nix-collect-garbage` (`scripts/termux-nix:2336`), no `wipe-history`. |
| `nix profile diff-closures` | **compatible y verificada (CI Linux)** | `src/nix/diff-closures.cc:147`; `ci/cli-compat.sh` run `50139759319`: `Version 1 -> 2:` con `hist-b.txt` | CI Linux | Sin ejecución en AVD/teléfono. |
| Perfiles adicionales (`--profile`) | **compatible y verificada** | `ci/flake-eval.sh:149-151`; `tests/test_m13_profile.py`; AVD `mode=full` runs `49985348325`/`50008970975`: `alt-profile` contiene hello, ejecuta y no altera principal/`$PREFIX`; fixture de perfil adicional v1/v2 en `ci/android-full.sh` fase D | CI Linux, Termux Runtime, AVD x86_64 | El hook solo actúa sobre el perfil por defecto; los perfiles adicionales son roots de GC independientes. |
| Generaciones de perfil (`nix-env --list-generations`, `pkg rollback`) | **compatible y verificada** | `dev/device-validate-m11.sh:60-64`; `PROGRESS.md:2025-2043`; `dev/user-envs-repro.sh:119-124`; `tests/test_bootstrap_switch.py:340-356` | Teléfono físico aarch64, Termux Runtime x86_64, Droidloom/AE (E2E) | 7 generaciones en `dev/user-envs-repro.sh` (18 PASS/0 FAIL, `TESTING-RESULTS.md:116`); `pkg rollback` verificado en teléfono M11. En M13 el backend moderno retira generaciones intermedias para dejar una sola visible (`tests/test_m13_profile.py:564-607`). |
| **Perfil compartido `pkg` ↔ `nix profile`** (migración `manifest.nix` → `manifest.json`) | **compatible y verificada** | AVD x86_64 runs `49985348325` y `50008970975` (`mode=full`, bootstrap m13, `FAILS=0`): `pkg update/install/remove/reinstall/rollback/upgrade(no-op)` y `nix profile add/remove/rollback/list` sobre el mismo perfil; migración legacy explícita (manifest.nix→manifest.json, paths previos y generación anterior conservados); `tests/test_m13_profile.py`; parche 0008 | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64, teléfono físico aarch64 | Matriz real verde en AVD y teléfono m18 (perfil compartido, add/remove/rollback); `pkg upgrade` v1→v2 real verificado con fixture en fase D (`50153305530`) y en CI Linux; en teléfono se repitió `nix profile upgrade --all` no-op. |
| **Activación tras `nix profile` directo** | **compatible y verificada** | Hook + parche 0008 `scripts/termux-nix-profile-hook`; AVD x86_64 run `49985348325`: `nix profile add termux#ripgrep` ejecuta inmediatamente en la misma sesión y `nix profile remove/rollback` actualizan PATH/perfil; `tests/test_m13_profile.py` (delta, reversión de activación fallida, cierre/limpieza de intermedios) | AVD Android x86_64, CI Linux, teléfono físico aarch64 | Verificado en AVD x86_64 con perfil por defecto; perfil adicional verificado con `nix profile add --profile` (sin hook de activación); teléfono físico m18: add/remove/rollback/perfil adicional PASS en matriz M13 (`FAILS=0`, log `$HOME/m18-validate/validate-clean.log`). |

## C. Flakes, inputs, registry y outputs

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| Flake local `termux` (`path:` + registro local) | **compatible y verificada** | `ci/flake-eval.sh:47-236`; run `49947196039` (x86_64/aarch64); `ci/android-smoke.sh:78-115`; `scripts/build-bootstrap.sh`; `PROGRESS.md:2322-2353`; pruebas nuevas `tests/test_native_ux.py`/`ci/flake-commands.sh` (registro `termux` y `templates` -> ruta estable `$PREFIX/nix/etc/termux-flake`, directorio real sincronizado desde el snapshot) | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake generado en la ruta estable `$PREFIX/nix/etc/termux-flake` (directorio real; `current` es el enlace atómico al snapshot), entradas `termux` y `templates` en `flake-registry.json`, conservando entradas personalizadas; verificado en AVD x86_64 con bootstrap M20 y actualización real m19→m20 desde Pages oficial (evidencia en `docs/evidence/m20/README.md`). |
| `nix flake init` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `nix flake init -t path:flake#default` copia la plantilla byte a byte; evaluación offline con `--override-input`; plantilla multiarch (`x86_64-android`/`aarch64-android`); ampliado en M20/Native UX: `nix flake init` sin `-t` usando `templates.default`, `-t termux#cxx`, `nix flake new` y lock remoto inmutable con `--override-input` sin editar `flake.nix` | CI Linux x86_64/aarch64 | Las plantillas usan `inputs.termux.url = "flake:termux"` (sin ruta absoluta) e `inputs.nixpkgs.follows = "termux"`; el lock local usa el registro y el remoto usa URL inmutable; `mode=m15` valida init/lock/build sin editar la plantilla. |
| `nix flake show` | **compatible y verificada** | `ci/flake-eval.sh:47-59`; run `49947196039` x86_64/aarch64 (head `366f0c0`, `nix flake show` PASS); `PROGRESS.md:2326-2331` (`flake show` 1 s; runs `49922571997`, `49926116364`) | CI Linux (x86_64/aarch64) | Verificado que no fuerza `drvPath` ni descarga `.deb`; el flake expone ahora también `apps`, `devShells` condicional, `templates.default` y `lib.termuxpkgs` (`scripts/gen-flake.py:357-399`); no probado en AVD/teléfono. |
| `nix build termux#hello` / sustitución desde flake | **compatible y verificada** | `ci/flake-eval.sh:117-147`; `ci/android-smoke.sh:94-104`; `PROGRESS.md:2326-2332,2354-2359` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Mismo `outPath` publicado (`k6n3wg…`/`f5yblrg…`), sin `.deb` y solo +4 paths del cierre; `require-sigs`. |
| `nix flake metadata` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319` x86_64/aarch64: `metadata --json` de `path:` y del alias `termux` (`url`/`description`/`resolved`/`locked`/`locks`/`path`), salida humana y metadata con `flake.lock` | CI Linux | Nix 2.36 expone `locks` (contenido de `flake.lock`), no `inputs` top-level; sin prueba AVD/teléfono. |
| `nix flake check` | **compatible y verificada** | `ci/flake-commands.sh` run `50139759319`: `nix flake check --no-build --offline` del catálogo (sin `.deb`, delta acotado) y flake trivial con `checks.<system>.trivial` (eval + build del check); `ci/android-full.sh` AVD runs `49985348325`/`50008970975`: `nix flake check` de flake trivial local; AVD `mode=m15` `50198793747`/`50202722848`: `nix flake check` del flake publicado con build real de checks canario | CI Linux x86_64/aarch64, AVD Android x86_64 | El del catálogo completo se evalúa con `--no-build` en CI (no reconstruye paquetes); el build real de checks canario y del check trivial se verificó en AVD/CI. |
| `nix flake update` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: fixture con inputs `path:`/`git+file://`/`tarball+file://`, `update <input>`, `--update-input` (alias 2.36) y update global actualizan `narHash`/`rev` y la evaluación; copia del flake del catálogo sin inputs: `flake update --offline` rc=0 | CI Linux x86_64/aarch64 | El flake del catálogo no declara inputs; el fixture prueba el flujo real. |
| `nix flake lock` / lockfiles | **compatible y verificada** | `ci/flake-commands.sh` y `ci/flake-remote.sh` run `50139759319`: crea `flake.lock` con `narHash`/`rev`, segundo lock no lo cambia, pin por `rev`/`narHash` reproduce evaluación offline, metadata valida `locks.nodes`; inputs `path:`/`git+file://`/`tarball+file://`; M15 `50198793747`/`50209211898` valida lock de proyectos contra el flake publicado `tarball+https` con `narHash`; M16 `remote-flake` `50219656058` (`FAILS=0 SKIPS=0`) valida lock remoto del agregador `4ffa70a3…` (snapshots `88fec2b9…`/`79f753bf…`), `git+https://github.com/NixOS/templates` con `rev`/`narHash` y par histórico `ruff 0.17.7`/`0.17.8`; teléfono físico m18: flake remoto `tarball+https` con `narHash` y jq desde caché firmada (log `$HOME/m18-validate/validate-clean.log`) | CI Linux x86_64/aarch64; AVD x86_64 M15; teléfono físico aarch64 | Consulta publicada y lock remoto validados en CI (`50219656058`) y en AVD `mode=remote`; en teléfono m18 se resolvió flake remoto `tarball+https` con `narHash`; m20 conserva lockfiles en la actualización m19→m20 (`docs/evidence/m20/README.md`). |
| `nix flake init` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `nix flake init -t path:flake#default` copia la plantilla byte a byte; evaluación offline con `--override-input`; plantilla multiarch (`x86_64-android`/`aarch64-android`); ampliado en M20/Native UX: `nix flake init` sin `-t` usando `templates.default`, `-t termux#cxx`, `nix flake new` y lock remoto inmutable con `--override-input` sin editar `flake.nix` | CI Linux x86_64/aarch64 | Las plantillas usan `inputs.termux.url = "flake:termux"` (sin ruta absoluta) e `inputs.nixpkgs.follows = "termux"`; el lock local usa el registro y el remoto usa URL inmutable; `mode=m15` valida init/lock/build sin editar la plantilla contra Pages oficial y bootstrap M20 (`docs/evidence/m20/`). |
| `nix flake new` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `nix flake new -t path:flake#default DIR` copia todos los ficheros byte a byte y `flake show` offline lista hello | CI Linux x86_64/aarch64 | Igual que `init`; en AVD/teléfono pendiente. |
| `nix flake archive` | **compatible y verificada (CI Linux, `--to file://`)** | `ci/flake-commands.sh` run `50139759319`: `archive --json --to file://` de fixture (raíz + inputs, narinfos en destino) y del catálogo (solo fuente, sin `.deb`); `ssh://` no probado | CI Linux x86_64/aarch64 | — |
| Inputs `path:` / flakes locales | **compatible y verificada** | `ci/flake-eval.sh:49,68,112,126` (`path:$flake_dir`); `scripts/build-bootstrap.sh:265-275`; `ci/android-smoke.sh:80-85`; `PROGRESS.md:2275-2278,2347-2351`; M15 `ci/android-m15.sh` usa el flake publicado por `tarball+https` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake local sin inputs y registro local; en M15 el flujo de usuario entra por el flake publicado `tarball+https` con `narHash`. |
| Inputs `git` / `git+file` / `git+https` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` y `ci/flake-remote.sh` run `50139759319`: fixture git local con `rev`/`narHash`, lock/update/pin; `github:` probado en `flake-remote`; M15 `50198793747`/`50209211898` valida `tarball+https` del flake publicado; M16 `50219656058` (`FAILS=0 SKIPS=0`): lock remoto con `narHash` y `git+https://github.com/NixOS/templates` con `type=git`, `rev` de 40 hex y `narHash` SRI | CI Linux x86_64/aarch64 | `git+https://` explícito validado en CI; AVD/teléfono sin prueba de `git+https`. |
| Inputs `github:` / flakes de terceros (no nixpkgs) | **compatible y verificada (CI Linux)** | `ci/flake-remote.sh` run `50139759319`: input `github:NixOS/templates` resuelve `rev`/`narHash` (sin nixpkgs); fallo de red => SKIP honesto | CI Linux x86_64/aarch64 (red GitHub) | El registro de producción apunta solo a `termux` local; en AVD/teléfono sin probar. |
| Flake remoto `github:` del catálogo combinado / pin por `narHash` | **compatible y verificada (CI Linux)** | `docs/REMOTE-FLAKE.md`; `ci/flake-remote-official.sh` + `remote-flake` **`50219656058` (`FAILS=0 SKIPS=0`)**: agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`, coherencia del agregador vigente, lock remoto `narHash`, show/check, plantillas, hello histórico, par `ruff 0.17.7` (`b2f77fbf…`)/`0.17.8`, snapshot firmado + índice archivado, `git+https://github.com/NixOS/templates`, actualización independiente aarch64 y auditoría de retención en job aparte; `50210051238` (`e16c22a3…`) histórico previo; teléfono m18 resolvió flake remoto `tarball+https` con `narHash`/jq firmado | CI Linux x86_64; teléfono físico aarch64 (flake remoto) | Runner Linux no sustituye Android/AVD; B13/B14 siguen abiertos como infraestructura (sin GC automático de NAR huérfanos); validación del agregador en AVD/teléfono pendiente. |
| Flakes de `nixpkgs` GNU/Linux | **no aplicable** | `TESTING-RESULTS.md:58,114` (`nix-channel`/nixpkgs no soporta Android nativo); `RESEARCH.md:146-158` (store dir distinto, cache.nixos.org no reutilizable; warning `PROGRESS.md:86-87`); sin evidencia de ejecución | Ninguno | El ecosistema objetivo es Termux/Bionic, no nixpkgs glibc. |
| `apps.<system>` del flake `termux` | **compatible y verificada** | Expuesto en `scripts/gen-flake.py` (`apps.${system}` con `meta.mainProgram`); `nix flake show` CI `49947196039`; AVD runs `49985348325`/`50008970975`: `nix run termux#hello` PASS y ejecuta | AVD Android x86_64, CI Linux (x86_64/aarch64) | `apps` de canarios con `mainProgram`; sin prueba en teléfono. |
| `devShells.<system>` / `mkShell` | **compatible y verificada** | `nix/termuxpkgs/default.nix` (`mkShell`, `stdenv`); `docs/TERMUXPKGS.md`; `scripts/gen-flake.py` (`hasToolchain`, `devShells.default` condicional); CI run `49947196039` (`eval-smoke`/`nix eval mkShell`); AVD runs `49965058332`, `50007064564` (`nix develop` real) | AVD Android x86_64, CI Linux (evaluación Nix real) | `devShells.default` condicionado al toolchain del catálogo; `mkShell` validado en AVD x86_64; build C real validado aparte con `mkDerivation` + Makefile; aarch64/teléfono pendientes. |
| `templates` del flake `termux` | **compatible y verificada** | `ci/flake-commands.sh` run `50139759319`: `init`/`new` de `path:flake#default`, copia byte a byte, plantilla multiarch y evaluación offline con `--override-input`; `tests/test_flake_commands.py`; ampliado en M20/Native UX: registro `templates` para `nix flake init` sin `-t`, `termux#cxx`, lock local/remoto y `bashInteractive`; AVD `mode=m15` M20 (`default/cxx/autotools/cmake/meson/python/rust/go/node/java`, sin editar `flake.nix`, Pages oficial) | CI Linux x86_64/aarch64, AVD Android x86_64 | Plantillas con `flake:termux` + `inputs.nixpkgs.follows = "termux"`; `nix develop` usa `legacyPackages.<system>.bashInteractive` del catálogo sin alias global `nixpkgs`; la matriz ampliada está validada en AVD x86_64 M20 (`docs/evidence/m20/`); aarch64/teléfono pendientes de ejecución física. |
| `overlays` de Nix (lenguaje/flake) | **compatible parcialmente** | `nix/termuxpkgs/overlays.nix` (`composeExtension`, `composeManyExtensions`, `applyOverlays`); `docs/TERMUXPKGS.md:177-192`; run `49947196039`: `nix eval ... overlays` PASS y `termuxpkgs eval-smoke: FAILS=0`; `scripts/gen-flake.py:399` expone `lib.termuxpkgs` (no `overlays.*` como output del flake) | CI Linux (evaluación de la biblioteca) | La biblioteca `termuxpkgs` y sus overlays se evalúan en CI; no hay output flake `overlays.default` ni `nix flake check` del flake del catálogo; no confundir con el **overlay de recetas** de termux-packages en `packages/` (`docs/ADDING-A-PACKAGE.md:1-11`). |
| Registro local `flake-registry` (entrada `termux`) | **compatible y verificada** | `scripts/build-bootstrap.sh:265-275`; `ci/flake-eval.sh:60-71`; `ci/android-smoke.sh:82-85`; `PROGRESS.md:2275-2278,2347-2351` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Escritura directa del JSON; resolución vía setting `flake-registry` verificada. |
| Subcomandos `nix registry list/add/remove/pin/resolve` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `add`/`list`/`resolve`/`pin`/`remove` con registro temporal | CI Linux | El registro de producción se escribe con scripts (`build-bootstrap.sh`); sin AVD/teléfono. |

## D. Store, GC, cache remota, firmas y NAR

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix store gc` y roots de GC | **compatible y verificada** | `TESTING-RESULTS.md:23`; `PROGRESS.md:69,2004,2025-2032`; `ANDROID-CONSTRAINTS.md:152`; `dev/device-validate-m11.sh:62-64` | Termux Runtime x86_64, teléfono físico aarch64 | GC real en teléfono (`nix-collect-garbage -d`, 27 paths, 5.2 MiB), conserva roots; suite `gc`/`gc-closure`/`gc-concurrent`/`selfref-gc`/`lang-gc` recomendados en `TESTING.md:43-44` pasan en la suite PoC (`TESTING-RESULTS.md:47`). |
| `nix-collect-garbage -d` | **compatible y verificada** | `PROGRESS.md:2031,2163`; `dev/device-validate-m11.sh:62-64`; `scripts/termux-nix:1548` (`pkg clean`) | Teléfono físico aarch64, Termux Runtime x86_64 | Usado por `pkg clean`; `--delete-older-than` no citado en ejecución. |
| `nix store sign` / `nix key generate-secret` / `convert-secret-to-public` (ed25519) | **compatible y verificada** | `TESTING-RESULTS.md:26`; `scripts/build-cache.sh:149-175`; `scripts/build-catalog.sh:328-331,525`; `scripts/publish-cache.sh:209-216`; `PROGRESS.md:315-317,2322-2339` | Termux Runtime x86_64, CI Linux | Firma ed25519 de narinfos/cache; clave de producción en secrets (`docs/REMOTE-CACHE.md:25-32`). |
| `nix store verify` / `require-sigs` / `trusted-public-keys` | **compatible y verificada** | `TESTING-RESULTS.md:26-28`; `scripts/build-cache.sh:173-175`; `scripts/publish-cache.sh:211-216`; `docs/REMOTE-CACHE.md:53-61`; `PROGRESS.md:324-335` | Termux Runtime x86_64, Droidloom x86_64, CI Linux, AVD | `VERIFY-OK` con `--sigs-needed 1`; verificación de contenido/firma en publish; rechazo de clave desconocida y NAR corrupto (ver fila siguiente). |
| Rechazo de clave desconocida / NAR corrupto | **compatible y verificada** | `PROGRESS.md:324-335` (Termux Runtime); `PROGRESS.md:447-452` (Droidloom, `lacks a signature by a trusted key`); `TESTING-RESULTS.md:27-28` | Termux Runtime x86_64, Droidloom x86_64 | Prueba negativa de `nix copy --from` HTTP con clave falsa y NAR con byte volteado; `file://` es store confiado (`PROGRESS.md:333-335`). |
| `nix store optimise` / `auto-optimise-store` | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:55-68,171` (hardlinks `EACCES` en teléfono); `BLOCKERS.md:13-15`; `scripts/build-bootstrap.sh:292-304` (`auto-optimise-store = false`) | Teléfono físico aarch64 (restricción medida) | `link(2)` denegado por SELinux en app data; Nix funciona sin hardlinks; el test `optimise-store` puede pasar en Termux Runtime (host Linux) pero no es representativo del teléfono. |
| `nix store prefetch-file` | **compatible y verificada** | `PROGRESS.md:1963-1964` (teléfono, rc=0 tras parche 0007); `ci/android-smoke.sh:62-64`; `PROGRESS.md:2119-2123,2356-2357` | Teléfono físico aarch64, AVD Android x86_64 | En el teléfono sin parche moría por SIGSYS (`PROGRESS.md:1910-1931`, `docs/PATCHES.md:79-126`); verificado HTTP local; `--json` usado por `scripts/termux-nix:188-196`. |
| `nix store repair` | **compatible parcialmente (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: repara un path trivial desde su deriver local; sin daemon/root requerido en ese caso | CI Linux | Sin evidencia como uid de app en dispositivo ni reparación de paths del catálogo. |
| `nix store delete` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: elimina path sin roots | CI Linux | Sin AVD/teléfono. |
| `nix store add` / `add-file` / `add-path` / `nix-store --add-fixed` | **compatible y verificada (CI Linux) + parcialmente en Termux Runtime** | `ci/cli-compat.sh` run `50139759319`: `add-file`, `add-path`, `add`, `nix-store --add` y `--add-fixed sha256 --recursive` coinciden; suite `add`/`add-scanning` en Termux Runtime (`TESTING-RESULTS.md:20`); usado por `build-bootstrap.sh` | CI Linux, Termux Runtime x86_64 | Sin AVD/teléfono para los subcomandos nuevos. |
| `nix-store --export` / `--import` | **compatible y verificada** | `ci/cli-compat.sh` run `50139759319`: `--export`, delete, `--import` y verificación de contenido; `TESTING-RESULTS.md:24`/`PROGRESS.md:70-71` (cierre restaurado en Termux Runtime) | CI Linux, Termux Runtime x86_64 | Sin teléfono/AVD citado. |
| `nix store dump-path` / `nix-store --dump` / `--restore` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `store dump-path`, `nix-store --dump`/`--restore` y pipe directo | CI Linux | Sin AVD/teléfono. |
| `nix store make-content-addressed` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: reescribe derivación trivial a content-addressed y el path existe | CI Linux | Sin AVD/teléfono. |
| Resto de `nix store ...` (`copy-sigs`, `copy-log`, `build-trace`, `submit-output`, `path-from-hash-part`, `cat`, `ls`) | **compatible parcialmente (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `copy-log`, `build-trace info --json` (con `ca-derivations`/`opaquePath`), `path-from-hash-part`, `cat`, `ls --json` PASS; `copy-sigs` SKIP honesto (sin cache firmada accesible en el paso CLI); `submit-output` sin evidencia | CI Linux | `submit-output` y `copy-sigs`/ssh pendientes; sin AVD. |
| `nix store info` | **compatible y verificada** | `ANDROID-CONSTRAINTS.md:143-158`; `PROGRESS.md:2004,2038,1911` (teléfono staging `nix --version`, `nix eval`, `nix store info`, `nix store ping` remoto); `dev/device-validate-m11.sh:31` | Teléfono físico aarch64 (M11) | `nix store info` <1 s en el teléfono; `nix store ping` remoto citado en staging (`PROGRESS.md:1910-1912`). |
| Cache remota HTTP plana (`substituters`, narinfos firmados, NAR en Releases) | **compatible y verificada** | `docs/REMOTE-CACHE.md:1-77`; `PROGRESS.md:313-335,407-452,1392-1436,2082-2150,2322-2359`; `scripts/publish-cache.sh:209-216`; `TESTING-RESULTS.md:25,27`; run `49947196039` (flake-eval sustituye con `require-sigs`) | Termux Runtime x86_64, Droidloom x86_64, AVD Android x86_64, teléfono físico aarch64, CI Linux (Nix oficial Ubuntu) | Verificado sustitución con `require-sigs` en todos esos entornos; `cache.nixos.org` no sirve por el store dir distinto (`RESEARCH.md:146-158`). |
| `pkg update` transaccional con snapshot firmado (`snapshot.json`, catálogo+flake atados, histórico) | **compatible y verificada** | Cliente `scripts/termux-nix` (`snapshot_check`, `snapshots/<id>`, `current`, migración M12, retención local); publicador `scripts/publish-cache.sh` (snapshot firmado, histórico en `catalog-snapshots` retención 20, assets raíz por arquitectura); `tests/test_snapshot_update.py` (6 tests); runs publish `49977161166` (aarch64 `88a74861…`) y `49978100855` (x86_64 `e6c4c7ca…`) success; bootstrap `49976513544`/`49976518306` verifican snapshot publicado; AVD `49985348325` `pkg update` real; teléfono físico m18 `pkg update`, firmas de caché (`nix store verify --sigs-needed 1` hello/ripgrep/jq) y flake remoto `tarball+https` con `narHash` (log `$HOME/m18-validate/validate-clean.log`) | AVD Android x86_64, CI Linux (publicador/Pages/verify), bootstrap x86_64/aarch64, teléfono físico aarch64 | Actualización real en AVD sobre snapshot firmado y en teléfono m18 con firmas/flake remoto; fallos inyectados de firma/mezcla en AVD solo cubiertos por tests unitarios; actualización real v1→v2 sobre perfil compartido sigue solo en AVD (`50153305530`), teléfono fue no-op. |

## E. Comandos legacy aplicables y daemon

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix-env` (perfil, `-i`, `-e`, `-q`, `--set`, `--rollback`) | **compatible y verificada** | `TESTING-RESULTS.md:35`; `PROGRESS.md:2017-2070`; `dev/user-envs-repro.sh:92-124`; `tests/test_bootstrap_switch.py:324-424` | Termux Runtime x86_64, Droidloom x86_64, teléfono físico aarch64, CI AVD (bootstrap m12) | Verificado históricamente y como fallback del backend moderno (`scripts/termux-nix:201-292,2230-2242`). El bootstrap sigue creando el perfil inicial con `nix-env` (`scripts/build-bootstrap.sh:216`) y M13 lo migra en la primera escritura de `nix profile` (`docs/PROFILE-MIGRATION.md:148-151`). Upstream advierte que un perfil tocado por `nix profile` deja de ser compatible con `nix-env` (`src/nix/profile.md:1-35`): riesgo de convivencia documentado en M13. |
| `nix-env --upgrade` / `-u` con expresión local | **compatible parcialmente** | `dev/user-envs-repro.sh:115` (upgrade foo -> 2.0); `TESTING-RESULTS.md:116`; `PROGRESS.md:1680-1686` | Termux Runtime x86_64 | Verificado con `-f ./user-envs.nix` en el harness; no hay evidencia con `nixpkgs`/`<nixpkgs>` (no aplicable en Android). |
| `nix-store` (legacy: init, realise, query, verify, add-fixed, export/import) | **compatible y verificada parcialmente** | `ci/cli-compat.sh` run `50139759319`: `--add`, `--add-fixed`, `--dump`/`--restore`, `--export`/`--import`; `TESTING-RESULTS.md:18,24,29,31`; `scripts/build-cache.sh`/`build-bootstrap.sh`; `scripts/build-catalog.sh:519`; `--serve` no probado | CI Linux, Termux Runtime x86_64 | `--optimise` limitada por Android (D); `--delete`/`--serve` sin evidencia; sin teléfono. |
| `nix-build` | **compatible y verificada** | `PROGRESS.md:320-323,407-423` (Droidloom M6b `nix-build ... -A hello` desde HTTP, ejecuta `Hello, world!`); `TESTING-RESULTS.md:20`; `PROGRESS.md:66-67` | Termux Runtime x86_64, Droidloom x86_64 | Verificado sustitución desde cache firmada sin builds y derivación trivial local; no en teléfono físico. |
| `nix-instantiate` | **compatible y verificada** | `PROGRESS.md:282-288` (Termux Runtime, `NIX_STORE_DIR` override); `scripts/build-cache.sh:126`; `scripts/build-catalog.sh:347-353`; `scripts/build-bootstrap.sh:137-144`; runs `cache`/`catalog`/`bootstrap` (p. ej. `47983026154`, `49929903762`) | Termux Runtime x86_64, CI Linux | En CI corre con Nix oficial Ubuntu y store lógico; no es ejecución nativa Android. |
| `nix-collect-garbage` | **compatible y verificada** | `PROGRESS.md:2031,2163`; `dev/device-validate-m11.sh:62-63`; `ANDROID-CONSTRAINTS.md:152`; `scripts/termux-nix:1548`; `dev/upgrade-demo.sh:47,75` | Teléfono físico aarch64, Termux Runtime x86_64 | `pkg clean` lo invoca; GC real `27 store paths deleted` verificado en el teléfono. |
| `nix-shell` (legacy) | **implementada sin evidencia suficiente** | Registrado en `src/nix/nix-build/nix-build.cc:738`; sin evidencia de ejecución en el repo | Ninguno | Requiere `stdenv`/nixpkgs; no hay evidencia de que funcione con el catálogo Termux. |
| `nix-channel` | **no aplicable** | `TESTING-RESULTS.md:58,114` (falla: usa nixpkgs y espera `packages.x86_64-android.default`; nixpkgs no soporta Android nativo); `PROGRESS.md:97`; sin evidencia de ejecución válida | Ninguno (FAIL clasificado fuera de objetivo) | Sustituido por registro local `termux`/`pkg update`. |
| `nix-copy-closure` | **implementada sin evidencia suficiente** | Registrado en `src/nix/nix-copy-closure/nix-copy-closure.cc:71`; sin evidencia de ejecución; tests ssh se saltan (`TESTING-RESULTS.md:101,118`) | Ninguno | Requiere ssh/remoto; no hay prueba en Android. |
| `nix-daemon` / multiusuario | **no aplicable** | `docs/adr/0004-single-user-no-daemon.md` (single-user, sin daemon, `build-users-group =`); `TESTING-RESULTS.md:57,113` (`impure-env` fuera de objetivo); `scripts/build-bootstrap.sh:295`; sin evidencia de ejecución | Ninguno | Android no tiene usuarios `nixbld` ni daemon; impossible/out of scope. |
| `nix upgrade-nix` | **no aplicable** | `src/nix/upgrade-nix.cc:212`; actualización del propio Nix vía bootstrap/catálogo (`HANDOFF.md:143-147,200-201`; `PROGRESS.md:156-166`); sin evidencia de ejecución de `upgrade-nix` | Ninguno | El producto actualiza Nix publicando bootstrap nuevo `usr-n` y por catálogo; no se usa `upgrade-nix`. |

## F. Derivaciones, entornos, builders y restricciones Android

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| Evaluación/instanciación de derivaciones (`nix eval`, `nix-instantiate`) | **compatible y verificada** | `TESTING-RESULTS.md:19,20`; `PROGRESS.md:65-67,282-288`; `scripts/build-cache.sh:124-128`; `scripts/build-catalog.sh:347-364`; paridad de store paths `PROGRESS.md:297-311` | Termux Runtime x86_64, CI Linux (Nix oficial Ubuntu con store lógico) | Verificado eval y derivaciones triviales/catálogo; en CI el payload `.deb` no se ejecuta, solo `dpkg-deb -x` (`PROGRESS.md:290-303`). |
| Construcción de derivación trivial local (bash + `$out`) | **compatible y verificada** | `PROGRESS.md:56-67,78-79`; `TESTING-RESULTS.md:20`; suite `build`/`add`/`parallel`/`check`/`repair` en `TESTING.md:41-42` y resultado global `TESTING-RESULTS.md:47` | Termux Runtime x86_64 | Trivial PoC; `repair` de la suite falla por artefacto de root/proot (`TESTING-RESULTS.md:55,67-79,111`); no build de paquete real en Android. |
| Evaluación/construcción de cache aarch64 en runner x86_64 Linux | **compatible y verificada** | `PROGRESS.md:290-311,1537-1584`; `scripts/build-catalog.sh:347-364`; `docs/CI-PIPELINE.md:57-89`; runs `cache` `47983026154`, `catalog`/`publish`/`bootstrap` citados en `PROGRESS.md` | CI Linux (x86_64 Ubuntu, Nix oficial, `system=$arch-android`) | **No es ejecución nativa Android**: los `.deb` aarch64 se desempaquetan en el host; los store paths coinciden con los del dispositivo (`PROGRESS.md:297-311`), pero no se ejecuta ELF aarch64 ni se prueba seccomp/SELinux. |
| Ejecución nativa de paquetes aarch64/x86_64 en dispositivo | **compatible y verificada** | Teléfono: `PROGRESS.md:2017-2070,2152-2165,2196-2202`; AVD: `ci/android-smoke.sh:66-76`; Termux Runtime familias: `dev/family-tests.sh:64-95`; Droidloom E2E `PROGRESS.md:1838-1848` | Teléfono físico aarch64, AVD x86_64, Droidloom x86_64, Termux Runtime x86_64 | Subconjunto representativo (hello, ripgrep, git, python, curl, openssl, 7zip, nano, fish; familias hello/bc/python/curl/git/openssl/7zip/coreutils/libxml2/sqlite); **no** todo el catálogo. Catálogo nativo depende de S1/activación. |
| Construcción nativa de paquetes del catálogo en Android (compilación real) | **compatible parcialmente** | Biblioteca `nix/termuxpkgs/` (`stdenv`, `mkDerivation`, `mkShell`, overlays, `buildPythonApplication`); AVD `mode=m15` `50198793747` (`f5ac066`, `m18`, `FAILS=0`), **`50229981149` success `FAILS=0`** y **m19 `50244989868` success `FAILS=0`** (snapshot final `9ae1aa95…`, `termuxpkgsSha256=06b47de1…`: C/C++/Autotools/CMake/Meson/Python, **Rust/Cargo, Go, Node.js y Java/OpenJDK 21 y 17** reales con ELF/RUNPATH/wrapper, sin `.deb` nuevos; **`npm` 12.2.3** del flake publicado con instalación offline `ms 2.1.3` y ejecución con node; log `docs/evidence/m19/m15-50244989868.log`); CI `50154723369` eval-smoke con `inputDrvs` | AVD Android x86_64; CI Linux (evaluación) | Los paquetes publicados del catálogo siguen siendo S1 (`.deb`); Python, Rust, Go, Node y Java/npm validados en AVD x86_64; M15/16 KiB en teléfono y aarch64 en AVD pendientes (teléfono base validado m18, desconectado al cierre). |
| Paquetes autónomos S2 (clasificación, adaptación y `meta.autonomy`) | **compatible parcialmente (`s2-ripgrep` y `s2-zlib` `verified-s2` vigentes x86_64 4 KiB)** | `scripts/classify-autonomy.py` + `ci/s2-canaries.sh` run `50139759319` (13/13 canarios: 0 autonomous, 2 path-adaptable ripgrep/zlib, 6 rebuild-required, 5 special); lote M20 `flake-eval` `50401753095` success en x86_64 y aarch64: 19/19 canarios (13 base + `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`): 0 autonomous, 6 path-adaptable (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 rebuild-required (`hello`, `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`, `curl`), 5 special (`bash`, `git`, `jq`, `nano`, `neovim`); `verified-s2` existentes intactos, sin recetas nuevas; **`s2-ripgrep` `verified-s2`**: binding `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`, `narHash sha256:0hkknm54…`, `recipeHash 0d1642a1…`, `transformHash 23f1f0de…`; build `50218401752`, P1 publicado `50220527508` `FAILS=0`, `s2-package` `50222568419` success. **`s2-zlib` `verified-s2`**: binding `i1wq6hq6…-termux-s2-zlib-1.4-x86_64`, `narHash sha256:0fgf8m0g…`, `recipeHash 83c85d74…`, `transformHash 23f1f0de…`; build `50222568419`, P1 funcional publicado **`50240735426` `FAILS=0`** (log `docs/evidence/m19/s2-p1-zlib-50240735426.log`), `s2-package` **`50242401836` success** (`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]` en x86_64; aarch64 `static:autonomous`). Patchelf 0.19.3 `38861b17…`/`3acab15a…`; `mode=s2` m19 `50244994748` `FAILS=0`; snapshot final `9ae1aa95…` expone ambos; crítico modo B APROBAR (condiciones aplicadas en `12a0888`). Histórico `50197791076` invalidado por patchelf/cambio de receta | CI Linux, AVD x86_64 4 KiB, tests unitarios | `s2-zlib`/`s2-ripgrep` `verified-s2` solo x86_64 4 KiB; aarch64/16 KiB y P1 en teléfono pendientes; sin conversión masiva S1→S2. |
| Adaptador S2 versionado (correcciones AND-003…008) | **implementado como candidato privado v2; bindings públicos v1 intactos; promoción F pendiente** | `scripts/s2-adapt-v2.py` (`ADAPTER_VERSION=2`, sha256 `13cb105c…2029e8`); `tests/test_s2_adapt_v2.py` (10 tests); `tests/fixtures/s2-adapter-v2-candidate-bindings.json`; `scripts/s2-adapt.py` v1 público sha256 `c3345721…8be57` y `s2/packages.json` sin cambios | Solo tests locales Python stdlib + ejecución host de wrapper con `/bin/sh`; sin build S2 ni AVD/teléfono en esta sesión | Convierte `DT_RPATH`→`DT_RUNPATH` y valida etiquetas, conserva intérpretes válidos, preserva argumentos de shebang/`env -S`, resuelve symlinks y aísla `LD_LIBRARY_PATH`/`LD_PRELOAD`, `$ORIGIN` por objeto. Workstream F debe promover nuevos bindings firmados y evidencia de caché/publicación antes de declararlo publicado. |
| Constructores remotos (`builders`, `--builders`, `ssh://`) | **pendiente** | No hay configuración `builders` en nix.conf ni scripts; `build.yml`/`catalog.yml` usan Nix oficial en runner (`docs/CI-PIPELINE.md:31-89`); tests ssh/overlays se saltan (`TESTING-RESULTS.md:101,118`); `src/nix/copy.md:20-35` describe ssh no probado; sin evidencia de ejecución | Ninguno | CI no actúa como builder remoto de Nix: genera cache firmada y NARs (ADR-0008). No hay evidencia de `build-hook`/`build-remote`; además `docs/PROOT-SANDBOX.md:56-57` lo menciona solo como idea. |
| `stdenv` / `mkShell` / toolchain `termuxpkgs` | **compatible y verificada (AVD x86_64)** | Biblioteca `nix/termuxpkgs/`; `docs/TERMUXPKGS.md`; `scripts/gen-flake.py` con `appendContext`/`inputDrvs`; CI `50139759319`/`50154723369`/`50202187634`/`50203978189` eval-smoke FAILS=0; AVD `mode=m15` `50198793747`, **`50229981149`** y **m19 `50244989868` success `FAILS=0`** (snapshot final `9ae1aa95…`, `termuxpkgsSha256=06b47de1…`): toolchain declarativo, C/C++/Autotools/CMake/Meson/Python y Rust/Go/Node/Java/OpenJDK 21 y 17 reales, `nix develop`, `print-dev-env --json` (68 variables), reutilización de store, `nix run #hello` y `npm` publicado validado | AVD Android x86_64, CI Linux x86_64/aarch64 | Plantillas Python, Rust, Go, Node y Java validadas en AVD x86_64; M15/16 KiB en teléfono y aarch64 en AVD pendientes (teléfono base validado m18, desconectado al cierre). |
| Sandbox de builds (`sandbox=true`, namespaces/chroot) | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:28-39,174` (teléfono `unshare` EINVAL/EPERM); `BLOCKERS.md:9` (B2 abierto); `docs/adr/0005-sandbox.md`; `scripts/build-bootstrap.sh:296` (`sandbox = false`); parches 0004/0007 (`docs/PATCHES.md:44-54,79-126`) | Teléfono físico aarch64 (restricción medida); DroidLoom x86_64 permite unshare con SELinux off | No hay aislamiento de builds en el teléfono; `sandbox = false` documentado; el modo proot queda experimental y no es sandbox de seguridad (`docs/adr/0005-sandbox.md`). |
| `nixbld` / usuarios de build | **no aplicable** | `docs/adr/0004-single-user-no-daemon.md`; `scripts/build-bootstrap.sh:295` (`build-users-group =`); `RESEARCH.md:257-258`; `PROGRESS.md:121-124`; sin evidencia de ejecución | Ninguno | Builds con el uid de la app Termux; sin usuarios del sistema. |
| NixOS (`nixosConfigurations`, modules, systemd) | **no aplicable** | No hay `nixosConfigurations`/módulos en el flake generado (`scripts/gen-flake.py:383-400`); `docs/CI-PIPELINE.md:73-74` (`test_*` no NixOS); `docs/ACTIVATION-DESIGN.md:1-110` usa capa propia de activación, no systemd; `docs/FLAKE-DESIGN.md:1-149`; sin evidencia de ejecución | Ninguno | **No se promete NixOS**: Android no tiene systemd/NixOS; la activación es por generaciones/journal/rollback propia. |
| Seccomp de app (`openat2`, `fchmodat2`, etc.) en Nix | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:178-201`; `PROGRESS.md:1917-1968`; `docs/PATCHES.md:79-126`; `BLOCKERS.md:24` (B17); `ci/android-seccomp.sh:34-54`; `BLOCKERS.md:27` (B20) | Teléfono físico aarch64 (verificado prefetch/copy tras parche 0007); AVD x86_64 no reproduce (SKIP honesto) | El filtro mata con SIGSYS; Nix parcheado fallback iterativo; cualquier binario del catálogo (Rust/Go) que sondee letales podría morir igual; la matriz ejecuta operaciones reales y `dev/device-syscall-probe.py` es la regresión. |
| Longitud de store paths / shebang / `MaxNameLen=211` | **pendiente (B6 BLOQUEADO por hardware no disponible; `tx status` offline)** | `BLOCKERS.md:13` (B6); `docs/ANDROID-CONSTRAINTS.md:93-109`; `scripts/device-validate.sh:125-167,281-311,328-376,395-413` (sonda `execve` directo con control negativo, `SHEBANG_LIMIT` y `SHEBANG_STORE`; verificado solo en local/script, sin medición en dispositivo); `dev/device-next-steps.md:161-224` (TX sin `run-as`); `PROGRESS.md:122-125` (histórico Termux Runtime; Android real pendiente); sin evidencia de ejecución en dispositivo | Ninguno en dispositivo (riesgo) | Store dir 41 chars vs `/nix/store` (+31); shebang hacia `$PREFIX` (~60 chars) o store largo; falta medición real en teléfono (desconectado al cierre). |
| Auditoría estática de compatibilidad externa (`compat-audit.py`) | **implementada y probada en local; compatibilidad externa NO verificada** | `scripts/compat-audit.py`; `tests/test_compat_audit.py` (25 tests); `docs/EXTERNAL-COMPATIBILITY.md`; `docs/evidence/workstream-d-native-runtime-2026-12-28.md` | Solo tests locales Python stdlib (sin Nix, sin build, sin AVD/teléfono) | Fail-closed sobre JSON de derivaciones Nix 2.36 (`inputs.drvs`/`inputs.srcs`) y store paths (Bionic/glibc/arquitectura/store ajeno/traversal); sin ejecutar payload; AND-009 valida rutas unidas y separadas en banderas de compilador/enlazador (`-I`, `-L`, `-isystem`, `--sysroot`, `-Wl,...`, `-Xlinker`) con allowlist; Nix real/AVD pendiente de CI. |

## Diferencias por Android/Bionic (resumen operativo)

- **Sin glibc**: Nix y sus dependencias se compilan contra Bionic/libc++
  (`docs/adr/0001-native-bionic-port.md`, `TESTING-RESULTS.md:95-97`); las
  binary caches de `/nix/store` **no** sirven porque el store dir entra en el
  hash (`RESEARCH.md:146-158`; warning verificado en `PROGRESS.md:86-87`). El
  producto usa cache propia con `StoreDir: /data/data/com.termux/files/usr/nix/store`
  (`docs/REMOTE-CACHE.md:18`).
- **Sin daemon / usuarios**: instalación single-user, `build-users-group =`,
  builds con el uid de la app (`docs/adr/0004-single-user-no-daemon.md`;
  `scripts/build-bootstrap.sh:295`). No hay `nixbld`.
- **Sin sandbox nativo**: `unshare` denegado en el teléfono
  (`EINVAL/EPERM`, `docs/ANDROID-CONSTRAINTS.md:174`); `sandbox = false`
  (`scripts/build-bootstrap.sh:296`); el sandbox de Nix no es un límite de
  seguridad en este entorno; `docs/adr/0005-sandbox.md` deja proot solo como
  experimental.
- **Hardlinks denegados**: SELinux `untrusted_app` deniega `link(2)` en app
  data (`docs/ANDROID-CONSTRAINTS.md:55-68,171`); `auto-optimise-store = false`;
  `nix store optimise` no soportada; bootstrap empaqueta con
  `--hard-dereference` (`BLOCKERS.md:14`).
- **Seccomp de app**: syscalls letales (`openat2`, `fchmodat2`, etc.) matan con
  SIGSYS (`docs/ANDROID-CONSTRAINTS.md:178-201`; `docs/PATCHES.md:79-126`);
  parche 0007 aplicado y verificado en teléfono; el AVD no lo reproduce
  (`BLOCKERS.md:27`).
- **Rutas y symlinks**: `/data/data/com.termux` puede ser symlink;
  `allow-symlinked-store = true` en configs (`scripts/build-bootstrap.sh:298`;
  `docs/ANDROID-CONSTRAINTS.md:41-49`); `ssl-cert-file = $PREFIX/etc/tls/cert.pem`
  evita el fallback `/nix/var/...` (`scripts/build-bootstrap.sh:301`;
  `RESEARCH.md:199-202`).
- **Límites de procesos Android 12+**: `PhantomProcessKiller` y ~32 procesos
  hijos fantasma; los builds deben correr en primer plano y con paralelismo
  moderado (`docs/ANDROID-CONSTRAINTS.md:84-91`). No es un fallo del port.
- **W^X / targetSdk**: ejecutar binarios desde app data depende de que Termux
  mantenga targetSdk ≤ 28; medido OK en DroidLoom y funciona en teléfono
  (`docs/ANDROID-CONSTRAINTS.md:16-26,118-124`); riesgo externo de la app.
- **Shebang/path**: `PATH_MAX` medido 4096; límite clásico de shebang 255;
  store dir 41 chars hace paths ~31 chars más largos que `/nix/store`;
  `MaxNameLen=211` fijo (`docs/ANDROID-CONSTRAINTS.md:93-109`; `BLOCKERS.md:13`).
  Pendiente de medición real en teléfono.
- **NixOS**: **no se promete** NixOS, `nixosConfigurations`, modules ni
  systemd (`scripts/gen-flake.py:383-400`; `docs/ACTIVATION-DESIGN.md`);
  el producto es gestión de paquetes Termux con un flake de catálogo.
- **nixpkgs**: `nix-channel`/nixpkgs GNU/Linux no aplica
  (`TESTING-RESULTS.md:58,114`); el ecosistema es Termux/Bionic.

## Riesgos y brechas principales

1. **Toolchain declarativo M15 (validado en AVD x86_64)**: `gen-flake.py`
   expone contexto `appendContext`/`inputDrvs` y `termuxpkgs` modela
   sysroot/resource/CC/CXX/libc++ como derivaciones; CI `50139759319`/
   `50154723369` y AVD `mode=m15` `50198793747`/`50202722848`/`50209211898`/
   **`50229981149`** (**FAILS=0**, snapshot `01aca19b…`,
   `termuxpkgsSha256=06b47de1…`) lo confirman con C/C++/Autotools/CMake/
   Meson/Python y **Rust/Go/Node/Java/OpenJDK 21 y 17** reales (`npm` SKIP
   honesto); M15/16 KiB en teléfono y aarch64 en AVD pendientes.
2. **M14/S2 con `s2-ripgrep` y `s2-zlib` `verified-s2` vigentes solo x86_64
   4 KiB**: bindings completos verificados. `s2-ripgrep`
   (`5l6kwj5i…-termux-s2-ripgrep-16.0.0-x86_64`, `narHash
   sha256:0hkknm54…`, `recipeHash 0d1642a1…e161f`, `transformHash
   23f1f0de…edde`): build reproducible `50218401752`, P1 `50220527508`
   (`FAILS=0`), `s2-package` `50222568419` success (`autonomy=verified-s2`,
   `bindingMatches=true`, `bindingMismatches=[]`). `s2-zlib`
   (`i1wq6hq6…-termux-s2-zlib-1.4-x86_64`, `narHash sha256:0fgf8m0g…`,
   `recipeHash 83c85d74…`, `transformHash 23f1f0de…edde`): build reproducible
   `50222568419`, P1 funcional publicado `50240735426` `FAILS=0` (eval/build,
   test C roundtrip en `env -i`, refs/cierre con origen S1 sin `.deb`, firma
   `--sigs-needed 1`, perfil alt/rollback/remove, GC con root y re-ejecución;
   log en `docs/evidence/m19/s2-p1-zlib-50240735426.log`) y `s2-package`
   `50242401836` success (`autonomy=verified-s2`, `bindingMatches=true`,
   `bindingMismatches=[]`). Ambos con scripts y patchelf 0.19.3
   `38861b17…`/`3acab15a…`; snapshot final `9ae1aa95…` los expone con
   `verified-s2` en x86_64 y `static:autonomous` en aarch64. Histórico
   `50197791076` invalidado por patchelf/cambio de receta, `50154588355` P1
   parcial y `50217416621` falló solo por exigir `path-adaptable` (corregido);
   sin conversión masiva S1→S2.
3. **Bloqueo de sistema del teléfono**: seccomp letal en binarios del catálogo
   (parche 0007 cubre Nix; B17/B20). Teléfono físico m18 validado
   (`dev/device-validate-m13.sh --with-interrupt`, `FAILS=0`, 63 PASS, 1 SKIP;
   log/sonda archivados en `docs/evidence/m18/`), pero el AVD no reproduce ese
   seccomp; al cierre el teléfono está desconectado a propósito, por lo que
   B6/M15/16 KiB/benchmark m19 en teléfono quedan BLOQUEADOS por hardware no
   disponible (`docs/evidence/m18/phone-unavailable-2026-12-18.log`; comando
   exacto en `BLOCKERS.md` B6).
4. **Sandbox ausente y builds impuros**: sin `unshare` en teléfono;
   `sandbox = false` (ADR-0005); reproducibilidad de derivaciones propias
   depende de PATH/flags declarados, no de aislamiento.
5. **Hardlinks**: `store optimise`/`auto-optimise-store` no disponibles en
   teléfono (`docs/ANDROID-CONSTRAINTS.md`); bootstrap sin hardlinks.
6. **Cobertura del catálogo**: x86_64 **completo, 3064/3064 expuestos, 0 gaps
   (0 lotes)**, `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo
   cabecera), snapshot final `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`
   (`publish` `50243360464` success; cola final `50232435481`, `50234397855`,
   `50236453407`, `50239021113`, `50240633849`, `50241902982`, `50242999370`
   —este último `atuin` 18.29.0 por actualización del índice APT—); snapshot
   aarch64 `1773173c…` (`publish` `50230012487`). `octomap-static` sigue
   convertido pero no instalable aparte (restricción `octomap (= 1.10.1)` vs
   2.0.1; no es gap del flake). Histórico: 2869/195/5 (lote 10
   `50231006292`/publish `50232311147`/`748474fd…`), 2549/515/13,
   2589/475/12, 2466/598/15 y auditoría 2410/654/17.
7. **Shebang/nombres largos (B6) BLOQUEADO por hardware no disponible**: la
   matriz M13/m18 del teléfono usa store real y pasa (`FAILS=0`, evidencia en
   `docs/evidence/m18/validate-clean.log`), pero la medición dedicada
   `scripts/device-validate.sh` no se ejecutó: `adb devices -l` vacío y
   `tx status` → `tx: no hay dispositivo adb online`
   (`docs/evidence/m18/phone-unavailable-2026-12-18.log`, 06:27Z). Comando
   exacto de reanudación en `BLOCKERS.md` B6; `ci/android-m15.sh` usa
   wrappers/flag `-fno-termux-rpath` para no incrustar rutas del sysroot.
8. **Publicación/infraestructura**: reintentos de `publish-cache.sh` ya
   cubren cortes transitorios y snapshots idempotentes; publicaciones
   `50203067239`/`50205254288`/`50208554143`/`50230012487` success; B13 (API
   rate limit) y B14 (hosting de NAR individuales; Pages 1 GB no aloja el
   store) siguen abiertos como infraestructura. `audit-retention.py`,
   retención cableada en publish, snapshot firmado gateado, `git+https` y par
   de versiones históricas implementados y ejecutados en `50219656058`; no
   hay GC/borrado físico automático de NAR huérfanos; retención finita (20
   snapshots por arquitectura, NAR compartidos por store path, sujetos a
   GitHub/exportación).
9. **Flake remoto multiarch y lockfiles contra snapshots**: **`remote-flake`
   `50219656058` (`FAILS=0 SKIPS=0`)**, agregador `4ffa70a3…`, snapshots
   `88fec2b9…`/`79f753bf…`, coherencia, `git+https://github.com/NixOS/
   templates`, par `ruff 0.17.7` (`b2f77fbf…`)/`0.17.8`, snapshot firmado +
   índice archivado, actualización independiente aarch64 y auditoría de
   retención en job aparte; `50210051238` (`e16c22a3…`) es histórico previo.
   Teléfono m18 resolvió flake remoto `tarball+https` con `narHash`/jq
   firmado; validación del agregador en AVD/teléfono pendiente.
10. **Datos de configuración del usuario**: la activación ya descubre
    conffiles por paquete (sin depender de `nix-support` en la raíz de la
    generación) y conserva modificaciones del usuario en upgrade/rollback
    (tests de activación); en teléfono m18 se validó conffile/rollback dentro
    de la matriz M13; falta su confirmación en un run AVD nuevo si cambia la
    activación.

## Huecos de cobertura que requieren prueba real

- `ci/android-full.sh` fase D (fixture v1/v2, conffiles, migración, GC,
  concurrencia) y `mode=bench` con bootstrap `m18`: **verificados** en AVD
  `50153305530` (`FAILS=0`) y `50194438466` (`BENCH OK`); versiones previas
  `50147135411`/`ce16af8f…` históricas. Teléfono físico m18: benchmark
  `BENCH OK` (más lento; scripts del bootstrap m18 sin `5731c56`).
- `ci/android-m15.sh` modo `m15`: **verificado** en `50198793747` (C/C++/
  Autoconf/CMake/Meson reales), `50202722848` (Python), `50209211898` (wrapper
  por symlink) y **`50229981149` success `FAILS=0`** (snapshot `01aca19b…`,
  `termuxpkgsSha256=06b47de1…`: Rust/Cargo, Go, Node.js y Java/OpenJDK 21 y
  17 reales, `npm` SKIP honesto); previo declarativo `50154403273` histórico.
  M15/16 KiB en teléfono y aarch64 en AVD pendientes.
- `ci/android-s2.sh` modo `s2`: **`s2-ripgrep` y `s2-zlib` `verified-s2`
  vigentes x86_64 4 KiB**: bindings `5l6kwj5i…`/`i1wq6hq6…`, `narHash
  sha256:0hkknm54…`/`0fgf8m0g…`, builds reproducibles `50218401752`/
  `50222568419`, P1 publicados `50220527508`/`50240735426`, `s2-package`
  `50222568419`/`50242401836` success (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]` en x86_64); snapshot final
  `9ae1aa95…`. P1 histórico `50197791076` invalidado por patchelf/cambio de
  receta; `50217416621` falló por clase esperada (corregido).
- Teléfono físico aarch64: `dev/device-validate-m13.sh --with-interrupt`
  **ejecutado** el 2026-12-18 con bootstrap m18 (`FAILS=0`, 63 PASS, 1 SKIP,
  log `$HOME/m18-validate/validate-clean.log` y sonda
  `$HOME/m18-syscall-probe.json`, archivados en `docs/evidence/m18/`). Límite:
  upgrade real v1→v2 sobre perfil compartido solo en AVD (`50153305530`); en
  teléfono fue no-op. Medición dedicada de shebang/paths
  (`scripts/device-validate.sh`, B6) **BLOQUEADA por hardware no disponible**
  (`adb devices -l` vacío / `tx: no hay dispositivo adb online` a las 06:27Z;
  evidencia `docs/evidence/m18/phone-unavailable-2026-12-18.log`); teléfono
  desconectado a propósito por el usuario.
- Android 15+ / 16 KiB: fallback bajo `run-as` validado en AVD `50205220141`
  (`FAILS=0`, páginas 16 KiB emuladas; solo ejecución local, sin store
  inmutable/GC); APK master `e2b18af…` build/verify `50216747519` y smoke
  **`50217694942` success `FAILS=0`** (`PAGE_SIZE=16384`, `manual=0`, Nix
  2.36, prefetch local, copy firmado hello/cache y ejecución, flake search);
  `mode=full` master `50218435443`/`50225103074` y **`50241988373`** (con
  `-memory 6144`, asentamiento y `-show-kernel`; `50241136261` con 3072 MB
  murió por `lowmemorykiller`): **69 PASS** A/B/C y **kernel BUG**
  `mm/internal.h:1340` en `vma_expand` ← `setup_arg_pages` ← `load_elf_binary`
  ← `execve` de `bash` en `nix flake check local trivial`, sobre kernel
  emulado `6.6.50-android15` `page_shift=14` (evidencia
  `docs/evidence/16k/`); `50219448508` HTTP 429 Maven Central (externo). APK
  oficial v0.118.3 y aarch64 real 16 KiB pendientes upstream (B22); no PASS
  del full completo.
- `nix-copy-closure`, `nix store copy-sigs`, constructores remotos y ssh sin
  entorno de dos máquinas; aarch64/teléfono para los comandos CLI verificados
  solo en CI Linux.
- Flake remoto: **`remote-flake` `50219656058` (`FAILS=0 SKIPS=0`)** con
  agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`, par `ruff
  0.17.7`/`0.17.8`, `git+https`, snapshot firmado/índice archivado y
  auditoría de retención en job aparte; B13/B14 abiertos como infraestructura
  (sin borrado físico automático de NAR huérfanos); validación del agregador
  en AVD/teléfono pendiente.
- Sincronización completa de x86_64 (B16): **3064 expuestos, 0 gaps (0 lotes)**
  (`ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9`, solo cabecera;
  snapshot final `9ae1aa95…`, `publish` `50243360464` success; snapshot
  aarch64 `1773173c…`, `publish` `50230012487`; `docs/CATALOG-SYNC.md`).
  Cola final de lotes focalizados `50232435481`, `50234397855`, `50236453407`,
  `50239021113`, `50240633849`, `50241902982`, `50242999370` success.
  `octomap-static` no instalable aparte (violación de versión de `octomap`,
  no es gap del flake). Histórico: 2869/195/5, 2549/515/13, 2589/475/12,
  2466/598/15 y 2410/654/17.

## Actualización M22 (candidato `v0.4.0-m22-rc2`, corte 2026-12-23)

- **S2**: 12 paquetes `verified-s2` en x86_64 y aarch64 4 KiB con binding
  exacto, evidencia P1 real AVD/MicroVM y reproducibilidad de dos builds;
  el antiguo estado “solo x86_64” queda como histórico de M20/M21. Detalle en
  `docs/M22-REPORT.md` §4 y `docs/S2-PACKAGES.md`.
- **Declarativo/M22.4**: `termux-nix env`, locks inmutables, dos versiones S2
  coexistentes, cJSON externo y plantillas `cxx`/`python` validados en AVD
  x86_64 y MicroVM aarch64 4 KiB (`m22-declarative.yml`, evidencia
  `docs/evidence/m22/`). El teléfono físico aarch64 (B6) sigue sin esta
  validación porque está desconectado; no se hereda el PASS de AVD.
- **P0/E1–E7**: AVD x86_64 rc2 PASS (fresco 95 PASS/0 SKIP; migración 31
  PASS/1 SKIP honesto, `51310237420`). MicroVM aarch64 rc2 **FAIL 7/87
  PASS** (`51310237420`): timeout de 10 s de un NAR (`termux-tree-sitter-0.27.3`)
  por `NIX_PROFILE_DL_OPTS` hardcodeado en `scripts/termux-nix` del bootstrap
  rc2, con cascada E2; no es OOM ni `NixOS/nix#2176`. Ver §2/§7.5 de
  `docs/M22-REPORT.md`; la evidencia FAIL se conserva.
- **P2/límites**: Pacman queda en comparación/importación selectiva con
  `wireshark-qt` BLOQUEADO por coste; 16 KiB sigue NO VERIFICADO por BUG de
  emulación y APK oficial pendiente upstream (B22); B13/B14 sin hosting
  alternativo; rendimiento del candidato con regresiones medidas y
  documentadas en `docs/M22-REPORT.md` §7.1.

## Actualización M22 RC3 (corte 2026-12-23/24)

- **Candidato `v0.4.0-m22-rc3` pre-release** (latest sigue `v0.3.0-m21`):
  política de descargas configurable sin overrides CLI (defaults 60/300/5/0
  + http2=false/http-connections=2; precedencia de `NIX_CONFIG`/CLI/claves
  existentes; clasificación firma/HTTP/temporal/stalled/conexión), fix
  `exit $?` de `NixOS/nix#2176` en `mkToolchainDerivation`, P0/E1–E7,
  S2, declarativos, benchmark y metadata `catalog-snapshots-2`.
- **Gates:** AVD x86_64 4 KiB: P0 fresco 97 PASS/0 SKIP y migración 31
  PASS/1 SKIP honesto (`51409466724`), P1 113/0 (`51409483154`),
  declarativo 63/0 (`51445981195`), benchmark 0/22 regresiones >15%
  (`51409500793`). MicroVM aarch64 4 KiB SELinux enforcing: P1 109/0 y
  declarativo 59/0 (sin reintentos #2176); P0 97 PASS / 0 SKIP (`51504552199`, `exit_code=0`, SELinux enforcing, sin timeout, sin reintentos #2176; rootfs 6 GiB y `--pty`, `max_rss_kb=4491420`). Flake
  remoto `FAILS=0 SKIPS=0` y retención `deleted=0`.
- **Límites:** MicroVM/AVD no equivalen a teléfono físico (B6
  desconectado); 16 KiB (B22) NO VERIFICADO; Pacman `wireshark-qt`
  BLOQUEADO; B13/B14 abiertos; B2 sandbox desactivado. Detalle y evidencia
  en `docs/M22-RC3-REPORT.md` y `docs/evidence/m22/final/`.

## Actualización M22 estable (2026-12-24)

- **`v0.4.0-m22` promovida estable** desde `v0.4.0-m22-rc3` con bytes
  idénticos; `releases/latest=v0.4.0-m22` y pin
  `pins/termux-nix-v0.4.0-m22.json`. Los claims de ejecución no cambian por
  promover: AVD x86_64 4 KiB y MicroVM aarch64 4 KiB SELinux enforcing rc3
  siguen siendo la evidencia; **teléfono físico ARM64 no validado en M22**
  (B6), **16 KiB NO VERIFICADO** (B22), Pacman `wireshark-qt` BLOQUEADO,
  B13/B14 y B2 abiertos. Detalle en `docs/releases/v0.4.0-m22.md` y
  `docs/M22-RELEASE-READINESS-AUDIT.md`.

## Actualización M22 correctiva (2026-12-26)

- **`v0.4.1-m22` promovida estable** desde `v0.4.1-m22-rc1` con bytes
  idénticos; `releases/latest=v0.4.1-m22`, tag en el commit cualificado
  `33d49fcb05c27c9d733a38d2ff8846683b137088` y pin
  `pins/termux-nix-v0.4.1-m22.json` (mismos snapshots/agregador que
  `v0.4.0-m22`). Bootstraps reconstruidos con `bootstrap.yml` desde
  `33d49fc`: gestor `termux-nix 849.33d49fcb05c2`; incluye handoff M21→M22
  sin traceback, activación/caché con rollback y compactación completa,
  payload `payload-sha256`, wrappers Vim/Neovim y OpenSSL, y gate de
  compatibilidad.
- **Validación física:** ciclo completo M21→M22→rollback→restore **PASS** en
  SM-G781U `ANON-DEVICE-01` (Android 13 SDK 33, Termux 0.119.0-beta.3) y smoke
  Neovim 0.13.0 + OpenSSL 4.1.1 **PASS** sin `LD_LIBRARY_PATH`/`LD_PRELOAD`
  manuales. Evidencia en `docs/evidence/m22/`.
- **Límites sin cambios:** B22 16 KiB **NO VERIFICADO**, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 abiertos, B2 sandbox desactivado. El
  teléfono físico sí quedó validado para el flujo M21→M22 y el smoke, pero
  la matriz AVD/MicroVM rc3 no se relanzó para los nuevos bytes de bootstrap;
  detalle en `docs/releases/v0.4.1-m22.md`.

## Actualización M22 correctiva `v0.4.2-m22` (2026-12-26)

- **`v0.4.2-m22` promovida estable** desde `v0.4.2-m22-rc1` con bytes
  idénticos; `releases/latest=v0.4.2-m22`, tag en el commit cualificado
  `5088563917c1ede8b7ed6cf00436c108faf3fb50` y pin
  `pins/termux-nix-v0.4.2-m22.json` (mismos snapshots/agregador que
  `v0.4.0-m22`). Bootstraps reconstruidos con `bootstrap.yml` desde
  `5088563917c1`: gestor `termux-nix 852.5088563917c1`; corrige
  `dpkg --compare-versions` en la fachada de mantenimiento (incluido
  `TERMUX_VERSION=0.119.0-beta.3 lt 0.119.0`) y limpia ShellCheck de
  `termux-nix-activate` (SC2295/SC2034).
- **Validación limpia focalizada:** **PASS** en SM-G781U `ANON-DEVICE-01`
  (Android 13 SDK 33, aarch64, 4 KiB, Seccomp 2, SELinux enforcing, Termux
  `0.119.0-beta.3`) con el bootstrap aarch64 `v0.4.2-m22-rc1` (idéntico a
  `v0.4.2-m22`): `pm clear` autorizado + prerrequisitos + `prepare`/`install
  --swap --yes` rc=0; helper `7af8df8a…c294`; fachada
  `dpkg --compare-versions` operativa; `pkg install hello` con 10 eventos de
  mantenimiento `ok` y 0 errores de compatibilidad; `nix profile add
  termux#neovim` rc=0; `NVIM v0.13.0`, edición headless real y LuaJIT/LPeg
  OK. Evidencia en `docs/evidence/m22/final/clean-install-v0.4.2-2026-12-26/`.
- **Límites sin cambios:** B22 16 KiB **NO VERIFICADO**, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 abiertos, B2 sandbox desactivado. No se
  repitió la campaña M22 completa ni la matriz AVD/MicroVM; la evidencia
  nueva es la instalación limpia focalizada del bootstrap correctivo. Detalle
  en `docs/releases/v0.4.2-m22.md`.
