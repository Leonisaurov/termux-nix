# Compatibilidad real con Nix 2.36.0 (auditoría M16)

Estado: auditoría M16 actualizada sobre `main` (`7d4a437` o posterior); la base
original de la auditoría fue `1631cbd`. Se incorporan los hechos verificados de
M13/M14/M15/M16 y los runs de CI disponibles; solo se citan runs confirmados
verdes y lo no ejecutado se marca pendiente.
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

Estado de ejecución CI citado en esta actualización (corte `7d4a437`, 2026-12-17):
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
   del teléfono (`BLOCKERS.md:27`; `PROGRESS.md:2126-2140`) y sus modos
   `full`/`bench` de M13 están pendientes de ejecución.
4. **Termux Runtime/DroidLoom ≠ teléfono.** Termux Runtime es un host Linux
   (nivel 2, `TESTING.md:8-13`); DroidLoom tiene SELinux deshabilitado y kernel
   del host (`docs/ANDROID-CONSTRAINTS.md:111-129`);
   `docs/DROIDLOOM-DIFFERENCES.md:18-26`. Los resultados de hardlinks, seccomp,
   `unshare` y selinux solo son concluyentes en el teléfono físico.

## A. Comandos CLI principales de Nix

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix build` (flake/cache y build local) | **compatible parcialmente** | Flake: `ci/flake-eval.sh:117-147`, run `49947196039` (x86_64/aarch64, head `366f0c0`); AVD `ci/android-smoke.sh:94-104` (`49931016196`, `49932775844`); **M15 build real en AVD** run `50007064564` (`termuxpkgs.mkDerivation` C con clang/binutils/make/lld, ELF ejecuta); legacy `PROGRESS.md:58-67`; `TESTING-RESULTS.md:20,47` | CI Linux (Nix oficial Ubuntu x86_64/aarch64), AVD Android x86_64, Termux Runtime x86_64 | `nix build termux#hello` sustituye el path firmado; M15 construye una derivación propia C en AVD x86_64 con el toolchain del catálogo; no hay build de paquetes del catálogo desde recetas en Android (S1) ni aarch64/teléfono. |
| `nix run` | **compatible y verificada** | `ci/android-smoke.sh:105-112`; `PROGRESS.md:2354-2359` (AVD smoke `49931016196`, final `49932775844`); `scripts/gen-flake.py:371-387` (`apps`); `ci/flake-eval.sh:51-59` + run `49947196039` (`nix flake show` PASS) | AVD Android x86_64 (M12), CI Linux (exposición de `apps`) | Verificado `nix run termux#hello` en AVD M12; el flake ahora expone `apps.<system>` para canarios con `meta.mainProgram` y se verificó su evaluación/`flake show` en CI run `49947196039`, pero **falta ejecución AVD posterior a `apps`** (`ci/android-full.sh:666-668` incluye `nix shell`/`nix run termux#hello`, pendiente de run). Sin prueba en teléfono físico. |
| `nix shell` | **compatible parcialmente** | `ci/flake-eval.sh:213-220`; run `49947196039` (x86_64/aarch64); AVD `ci/android-full.sh` fase C incluye `nix shell termux#hello --command hello` (`docs/ANDROID-VALIDATION.md:97-98`) pero **AVD pendiente** | CI Linux (Nix oficial Ubuntu) | En CI evalúa/construye el entorno y ejecuta `/bin/true`; `android-full.sh` existe para probar `nix shell termux#hello --command hello` en Android pero no se ha ejecutado aún (sin log AVD). |
| `nix develop` | **compatible y verificada** | Comando `src/nix/develop.cc:765`; `devShells.default` condicional en `scripts/gen-flake.py`; `mkShell` en `nix/termuxpkgs`; **`nix develop (mkShell)` PASS en AVD** runs `49965058332` y `50007064564` (bash/coreutils en PATH y `shellHook`); `docs/TERMUXPKGS.md`; CI `49947196039` evaluación | AVD Android x86_64, CI Linux (evaluación) | Verificado en AVD x86_64 con `mkShell` propio; `nix print-dev-env` y `nix develop` de un proyecto con C/Makefile interactivo no ejecutados aún; aarch64/teléfono pendientes. |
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
| `nix profile add` | **compatible y verificada** | AVD x86_64 run `49985348325` (`FAILS=0`): `nix profile add termux#ripgrep` + `rg` inmediato, `pkg list-installed`, perfil adicional `--profile`; CI `ci/flake-eval.sh` run `49947196039`; `tests/test_m13_profile.py`; parche 0008 `scripts/termux-nix-profile-hook` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Verificado en perfil compartido + hook 0008 con activación inmediata; teléfono/aarch64 real pendientes. |
| `nix profile remove` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile remove hello` + `pkg list-installed` sin hello y `pkg remove ripgrep` + ausencia en `nix profile list`/PATH; CI `49947196039`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64) | Eliminación cruzada real verificada con `pkg`; teléfono/aarch64 real pendientes. |
| `nix profile rollback` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile rollback` restaura hello y ejecuta; `pkg remove hello`+`pkg rollback` cruzan; CI `ci/flake-eval.sh` run `49947196039`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Rollback nativo sobre perfil compartido con activación inmediata; teléfono pendiente. |
| `nix profile list` | **compatible y verificada** | AVD x86_64 run `49985348325`: `nix profile list` sin `--profile` y `--json` válido con hello; CI `49947196039`; `scripts/termux-nix`; `tests/test_m13_profile.py` | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Incluye perfil por defecto `$HOME/.nix-profile` y migración implícita del perfil del bootstrap; teléfono pendiente. |
| `nix profile upgrade` | **compatible y verificada (CI Linux)** | `src/nix/profile.cc:694-738`; `ci/cli-compat.sh` run `50139759319` (x86_64/aarch64): `nix profile upgrade --all` real con flake git local `1.0 -> 2.0` (path nuevo, `version=2.0`), `history` con 1.0/2.0 y aviso en paths no-flake; `tests/test_m13_profile.py`; AVD run `49985348325` solo `pkg upgrade` no-op y `reinstall` | CI Linux (store lógico Termux); AVD v1→v2 verificado en `mode=full` `50153305530` (fase D) | `pkg` conserva procedencia flake; el fixture v1→v2 se ejecuta en `ci/android-full.sh` fase D. |
| `nix profile history` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: `nix profile history` (Version 1/2 y ficheros `hist-a.txt`/`hist-b.txt`), historia del flake git 1.0/2.0 | CI Linux | Sin ejecución en AVD/teléfono. |
| `nix profile wipe-history` | **compatible y verificada (CI Linux)** | `ci/cli-compat.sh` run `50139759319`: deja una sola generación | CI Linux | `pkg clean` usa `nix-collect-garbage` (`scripts/termux-nix:2336`), no `wipe-history`. |
| `nix profile diff-closures` | **compatible y verificada (CI Linux)** | `src/nix/diff-closures.cc:147`; `ci/cli-compat.sh` run `50139759319`: `Version 1 -> 2:` con `hist-b.txt` | CI Linux | Sin ejecución en AVD/teléfono. |
| Perfiles adicionales (`--profile`) | **compatible y verificada** | `ci/flake-eval.sh:149-151`; `tests/test_m13_profile.py`; AVD `mode=full` runs `49985348325`/`50008970975`: `alt-profile` contiene hello, ejecuta y no altera principal/`$PREFIX`; fixture de perfil adicional v1/v2 en `ci/android-full.sh` fase D | CI Linux, Termux Runtime, AVD x86_64 | El hook solo actúa sobre el perfil por defecto; los perfiles adicionales son roots de GC independientes. |
| Generaciones de perfil (`nix-env --list-generations`, `pkg rollback`) | **compatible y verificada** | `dev/device-validate-m11.sh:60-64`; `PROGRESS.md:2025-2043`; `dev/user-envs-repro.sh:119-124`; `tests/test_bootstrap_switch.py:340-356` | Teléfono físico aarch64, Termux Runtime x86_64, Droidloom/AE (E2E) | 7 generaciones en `dev/user-envs-repro.sh` (18 PASS/0 FAIL, `TESTING-RESULTS.md:116`); `pkg rollback` verificado en teléfono M11. En M13 el backend moderno retira generaciones intermedias para dejar una sola visible (`tests/test_m13_profile.py:564-607`). |
| **Perfil compartido `pkg` ↔ `nix profile`** (migración `manifest.nix` → `manifest.json`) | **compatible y verificada** | AVD x86_64 runs `49985348325` y `50008970975` (`mode=full`, bootstrap m13, `FAILS=0`): `pkg update/install/remove/reinstall/rollback/upgrade(no-op)` y `nix profile add/remove/rollback/list` sobre el mismo perfil; migración legacy explícita (manifest.nix→manifest.json, paths previos y generación anterior conservados); `tests/test_m13_profile.py`; parche 0008 | AVD Android x86_64, CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Matriz real verde; `pkg upgrade` v1→v2 verificado con fixture en fase D (`50153305530`) y en CI Linux; teléfono/aarch64 pendientes. |
| **Activación tras `nix profile` directo** | **compatible y verificada** | Hook + parche 0008 `scripts/termux-nix-profile-hook`; AVD x86_64 run `49985348325`: `nix profile add termux#ripgrep` ejecuta inmediatamente en la misma sesión y `nix profile remove/rollback` actualizan PATH/perfil; `tests/test_m13_profile.py` (delta, reversión de activación fallida, cierre/limpieza de intermedios) | AVD Android x86_64, CI Linux | Verificado en AVD x86_64 con perfil por defecto; perfil adicional verificado con `nix profile add --profile` (sin hook de activación); teléfono pendiente. |

## C. Flakes, inputs, registry y outputs

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| Flake local `termux` (`path:` + registro local) | **compatible y verificada** | `ci/flake-eval.sh:47-236`; run `49947196039` (x86_64/aarch64); `ci/android-smoke.sh:78-115`; `scripts/build-bootstrap.sh:247-279`; `PROGRESS.md:2322-2353,2354-2359` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake generado en `$PREFIX/nix/etc/termux-flake`, entrada `termux` → `path:` en `flake-registry.json`; verificado en AVD con bootstrap m12. Sin ejecución en teléfono físico. |
| `nix flake show` | **compatible y verificada** | `ci/flake-eval.sh:47-59`; run `49947196039` x86_64/aarch64 (head `366f0c0`, `nix flake show` PASS); `PROGRESS.md:2326-2331` (`flake show` 1 s; runs `49922571997`, `49926116364`) | CI Linux (x86_64/aarch64) | Verificado que no fuerza `drvPath` ni descarga `.deb`; el flake expone ahora también `apps`, `devShells` condicional, `templates.default` y `lib.termuxpkgs` (`scripts/gen-flake.py:357-399`); no probado en AVD/teléfono. |
| `nix build termux#hello` / sustitución desde flake | **compatible y verificada** | `ci/flake-eval.sh:117-147`; `ci/android-smoke.sh:94-104`; `PROGRESS.md:2326-2332,2354-2359` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Mismo `outPath` publicado (`k6n3wg…`/`f5yblrg…`), sin `.deb` y solo +4 paths del cierre; `require-sigs`. |
| `nix flake metadata` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319` x86_64/aarch64: `metadata --json` de `path:` y del alias `termux` (`url`/`description`/`resolved`/`locked`/`locks`/`path`), salida humana y metadata con `flake.lock` | CI Linux | Nix 2.36 expone `locks` (contenido de `flake.lock`), no `inputs` top-level; sin prueba AVD/teléfono. |
| `nix flake check` | **compatible y verificada** | `ci/flake-commands.sh` run `50139759319`: `nix flake check --no-build --offline` del catálogo (sin `.deb`, delta acotado) y flake trivial con `checks.<system>.trivial` (eval + build del check); `ci/android-full.sh` AVD runs `49985348325`/`50008970975`: `nix flake check` de flake trivial local | CI Linux x86_64/aarch64, AVD Android x86_64 | El del catálogo se evalúa con `--no-build` (no reconstruye paquetes); el build de check trivial se verificó en CI/AVD. |
| `nix flake update` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: fixture con inputs `path:`/`git+file://`/`tarball+file://`, `update <input>`, `--update-input` (alias 2.36) y update global actualizan `narHash`/`rev` y la evaluación; copia del flake del catálogo sin inputs: `flake update --offline` rc=0 | CI Linux x86_64/aarch64 | El flake del catálogo no declara inputs; el fixture prueba el flujo real. |
| `nix flake lock` / lockfiles | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` y `ci/flake-remote.sh` run `50139759319`: crea `flake.lock` con `narHash`/`rev`, segundo lock no lo cambia, pin por `rev`/`narHash` reproduce evaluación offline, metadata valida `locks.nodes`; inputs `path:`/`git+file://`/`tarball+file://` | CI Linux x86_64/aarch64 | El flake del catálogo no tiene `flake.lock` (sin inputs); lockfiles de proyecto contra snapshots remotos publicados y `narHash` del snapshot siguen en diseño (`docs/FLAKE-DESIGN.md`). |
| `nix flake init` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `nix flake init -t path:flake#default` copia la plantilla byte a byte; evaluación offline del proyecto con `--override-input`; plantilla multiarch (`x86_64-android`/`aarch64-android`) | CI Linux x86_64/aarch64 | La plantilla usa inputs de dispositivo que en CI se fijan con `--override-input`; sin prueba AVD/teléfono. |
| `nix flake new` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `nix flake new -t path:flake#default DIR` copia todos los ficheros byte a byte y `flake show` offline lista hello | CI Linux x86_64/aarch64 | Igual que `init`; en AVD/teléfono pendiente. |
| `nix flake archive` | **compatible y verificada (CI Linux, `--to file://`)** | `ci/flake-commands.sh` run `50139759319`: `archive --json --to file://` de fixture (raíz + inputs, narinfos en destino) y del catálogo (solo fuente, sin `.deb`); `ssh://` no probado | CI Linux x86_64/aarch64 | — |
| Inputs `path:` / flakes locales | **compatible y verificada** | `ci/flake-eval.sh:49,68,112,126` (`path:$flake_dir`); `scripts/build-bootstrap.sh:265-275`; `ci/android-smoke.sh:80-85`; `PROGRESS.md:2275-2278,2347-2351` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake local sin inputs y registro local; verificado. |
| Inputs `git` / `git+file` / `git+https` | **compatible parcialmente (CI Linux, `git+file://`)** | `ci/flake-commands.sh` y `ci/flake-remote.sh` run `50139759319`: fixture git local con `rev`/`narHash`, lock/update/pin; `github:` probado en `flake-remote` | CI Linux x86_64/aarch64 | `git+https://` explícito y AVD/teléfono sin evidencia. |
| Inputs `github:` / flakes de terceros (no nixpkgs) | **compatible y verificada (CI Linux)** | `ci/flake-remote.sh` run `50139759319`: input `github:NixOS/templates` resuelve `rev`/`narHash` (sin nixpkgs); fallo de red => SKIP honesto | CI Linux x86_64/aarch64 (red GitHub) | El registro de producción apunta solo a `termux` local; en AVD/teléfono sin probar. |
| Flake remoto `github:` del catálogo combinado / pin por `narHash` | **pendiente** | `docs/FLAKE-DESIGN.md:147-149` (flake remoto único multiarch y lockfiles contra snapshots siguen pendientes; base: ids de snapshot); `scripts/publish-cache.sh:604-683` archiva snapshots históricos; sin evidencia de ejecución | Ninguno | El flake se genera por arquitectura por separado; snapshots con id ya disponibles como base para pin/lockfiles, pero flake remoto multiarch sin implementar. |
| Flakes de `nixpkgs` GNU/Linux | **no aplicable** | `TESTING-RESULTS.md:58,114` (`nix-channel`/nixpkgs no soporta Android nativo); `RESEARCH.md:146-158` (store dir distinto, cache.nixos.org no reutilizable; warning `PROGRESS.md:86-87`); sin evidencia de ejecución | Ninguno | El ecosistema objetivo es Termux/Bionic, no nixpkgs glibc. |
| `apps.<system>` del flake `termux` | **compatible y verificada** | Expuesto en `scripts/gen-flake.py` (`apps.${system}` con `meta.mainProgram`); `nix flake show` CI `49947196039`; AVD runs `49985348325`/`50008970975`: `nix run termux#hello` PASS y ejecuta | AVD Android x86_64, CI Linux (x86_64/aarch64) | `apps` de canarios con `mainProgram`; sin prueba en teléfono. |
| `devShells.<system>` / `mkShell` | **compatible y verificada** | `nix/termuxpkgs/default.nix` (`mkShell`, `stdenv`); `docs/TERMUXPKGS.md`; `scripts/gen-flake.py` (`hasToolchain`, `devShells.default` condicional); CI run `49947196039` (`eval-smoke`/`nix eval mkShell`); AVD runs `49965058332`, `50007064564` (`nix develop` real) | AVD Android x86_64, CI Linux (evaluación Nix real) | `devShells.default` condicionado al toolchain del catálogo; `mkShell` validado en AVD x86_64; build C real validado aparte con `mkDerivation` + Makefile; aarch64/teléfono pendientes. |
| `templates` del flake `termux` | **compatible y verificada (CI Linux)** | `ci/flake-commands.sh` run `50139759319`: `init`/`new` de `path:flake#default`, copia byte a byte, plantilla multiarch y evaluación offline con `--override-input`; `tests/test_flake_commands.py` | CI Linux x86_64/aarch64 | En AVD/teléfono pendiente; la plantilla usa input local del dispositivo por defecto. |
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
| `pkg update` transaccional con snapshot firmado (`snapshot.json`, catálogo+flake atados, histórico) | **compatible y verificada** | Cliente `scripts/termux-nix` (`snapshot_check`, `snapshots/<id>`, `current`, migración M12, retención local); publicador `scripts/publish-cache.sh` (snapshot firmado, histórico en `catalog-snapshots` retención 20, assets raíz por arquitectura); `tests/test_snapshot_update.py` (6 tests); runs publish `49977161166` (aarch64 `88a74861…`) y `49978100855` (x86_64 `e6c4c7ca…`) success; bootstrap `49976513544`/`49976518306` verifican snapshot publicado; AVD `49985348325` `pkg update` real (2.16 s) | AVD Android x86_64, CI Linux (publicador/Pages/verify), bootstrap x86_64/aarch64 | Actualización real en AVD sobre snapshot firmado y publicación concurrente corregida (`d183eba`); fallos inyectados de firma/mezcla en AVD solo cubiertos por tests unitarios; teléfono pendiente. |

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
| Construcción nativa de paquetes del catálogo en Android (compilación real) | **compatible parcialmente** | Biblioteca `nix/termuxpkgs/` (`stdenv`, `mkDerivation`, `mkShell`, overlays, `buildPythonApplication`); AVD `mode=m15` `50198793747` (commit `f5ac066`, bootstrap `m18`, flake publicado `tarball+https`, `FAILS=0`): C/Bionic, C++/libc++, Autoconf/Automake real, CMake real, Meson/Ninja real (receta `recipes.meson` 1.12.1 pin sha256), toolchain resuelto automáticamente sin `.deb` nuevos, `print-dev-env` y reutilización de store; CI `50154723369` eval-smoke con `inputDrvs` | AVD Android x86_64; CI Linux (evaluación) | Los paquetes publicados del catálogo siguen siendo S1 (`.deb`); plantilla Python validada en AVD (`50202722848` y `50209211898`, directa y por symlink); aarch64/teléfono/16 KiB pendientes. |
| Paquetes autónomos S2 (clasificación, adaptación y `meta.autonomy`) | **compatible parcialmente (P1 completo en AVD; `s2-ripgrep` `verified-s2` solo x86_64 4 KiB)** | `scripts/classify-autonomy.py` + `ci/s2-canaries.sh` run `50139759319` (13/13 canarios: 0 autonomous, 2 path-adaptable ripgrep/zlib, 6 rebuild-required, 5 special); `ci/android-s2.sh` AVD `50197791076` (`mode=s2`, bootstrap `m18`, `FAILS=0`): `ripgrep` adaptado `autonomous` con referencias de grafo registradas/verificadas, `rg` real en `env -i PATH=/system/bin`, zlib 1.4 adaptada y zlib 1.3.1 construida coexistiendo con test C, perfiles alternos/rollback, GC adversarial, `$PREFIX`/store original intactos y `/nix/store` colgante rechazado; revisión crítica modo B aprobó solo `s2-ripgrep` (`s2/packages.json`, snapshot `04bc74fc…`) | CI Linux (clasificación real), AVD x86_64 4 KiB; tests unitarios | `s2-zlib` sigue sin verificar (la zlib 1.4 adaptada es `path-adaptable`; zlib131 no evidencia al catálogo); límite `patchelf` host 0.18.0 vs `inputDrv` 0.19.3 (sin reproducibilidad bit a bit prometida); sin conversión masiva S1→S2; aarch64 y teléfono/16 KiB pendientes. |
| Constructores remotos (`builders`, `--builders`, `ssh://`) | **pendiente** | No hay configuración `builders` en nix.conf ni scripts; `build.yml`/`catalog.yml` usan Nix oficial en runner (`docs/CI-PIPELINE.md:31-89`); tests ssh/overlays se saltan (`TESTING-RESULTS.md:101,118`); `src/nix/copy.md:20-35` describe ssh no probado; sin evidencia de ejecución | Ninguno | CI no actúa como builder remoto de Nix: genera cache firmada y NARs (ADR-0008). No hay evidencia de `build-hook`/`build-remote`; además `docs/PROOT-SANDBOX.md:56-57` lo menciona solo como idea. |
| `stdenv` / `mkShell` / toolchain `termuxpkgs` | **compatible y verificada (AVD x86_64; aarch64/teléfono pendientes)** | Biblioteca `nix/termuxpkgs/`; `docs/TERMUXPKGS.md`; `scripts/gen-flake.py` con `appendContext`/`inputDrvs`; CI `50139759319`/`50154723369` eval-smoke FAILS=0; AVD `mode=m15` `50198793747` (`FAILS=0`, bootstrap `m18`, flake publicado `tarball+https`): toolchain declarativo sin prefetch/sysroot manual, C/Bionic, C++/libc++, Autoconf/Automake real, CMake real, Meson/Ninja real (receta `recipes.meson`), `nix develop`, `print-dev-env --json` (68 variables), reutilización de store y `nix run #hello`; AVD previos `49965058332`/`50007064564`/`50154403273` | AVD Android x86_64, CI Linux x86_64/aarch64 | Plantilla Python publicada en `6489b06` (validación en curso); aarch64 real, teléfono y 16 KiB pendientes. |
| Sandbox de builds (`sandbox=true`, namespaces/chroot) | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:28-39,174` (teléfono `unshare` EINVAL/EPERM); `BLOCKERS.md:9` (B2 abierto); `docs/adr/0005-sandbox.md`; `scripts/build-bootstrap.sh:296` (`sandbox = false`); parches 0004/0007 (`docs/PATCHES.md:44-54,79-126`) | Teléfono físico aarch64 (restricción medida); DroidLoom x86_64 permite unshare con SELinux off | No hay aislamiento de builds en el teléfono; `sandbox = false` documentado; el modo proot queda experimental y no es sandbox de seguridad (`docs/adr/0005-sandbox.md`). |
| `nixbld` / usuarios de build | **no aplicable** | `docs/adr/0004-single-user-no-daemon.md`; `scripts/build-bootstrap.sh:295` (`build-users-group =`); `RESEARCH.md:257-258`; `PROGRESS.md:121-124`; sin evidencia de ejecución | Ninguno | Builds con el uid de la app Termux; sin usuarios del sistema. |
| NixOS (`nixosConfigurations`, modules, systemd) | **no aplicable** | No hay `nixosConfigurations`/módulos en el flake generado (`scripts/gen-flake.py:383-400`); `docs/CI-PIPELINE.md:73-74` (`test_*` no NixOS); `docs/ACTIVATION-DESIGN.md:1-110` usa capa propia de activación, no systemd; `docs/FLAKE-DESIGN.md:1-149`; sin evidencia de ejecución | Ninguno | **No se promete NixOS**: Android no tiene systemd/NixOS; la activación es por generaciones/journal/rollback propia. |
| Seccomp de app (`openat2`, `fchmodat2`, etc.) en Nix | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:178-201`; `PROGRESS.md:1917-1968`; `docs/PATCHES.md:79-126`; `BLOCKERS.md:24` (B17); `ci/android-seccomp.sh:34-54`; `BLOCKERS.md:27` (B20) | Teléfono físico aarch64 (verificado prefetch/copy tras parche 0007); AVD x86_64 no reproduce (SKIP honesto) | El filtro mata con SIGSYS; Nix parcheado fallback iterativo; cualquier binario del catálogo (Rust/Go) que sondee letales podría morir igual; la matriz ejecuta operaciones reales y `dev/device-syscall-probe.py` es la regresión. |
| Longitud de store paths / shebang / `MaxNameLen=211` | **pendiente** | `BLOCKERS.md:13` (B6); `docs/ANDROID-CONSTRAINTS.md:93-109`; `scripts/device-validate.sh:99-112` (sonda); `PROGRESS.md:122-125` (solo ejecutada en Termux Runtime; Android real pendiente); sin evidencia de ejecución en dispositivo | Ninguno en dispositivo (riesgo) | Store dir 41 chars vs `/nix/store` (+31); shebang hacia `$PREFIX` (~60 chars) o store largo; falta medición real en teléfono. |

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
   `50154723369` y AVD `mode=m15` `50154403273` (**FAILS=0**) lo confirman sin
   prefetch/sysroot manual; CMake/Meson quedan SKIP porque los paquetes no
   están publicados, y aarch64/teléfono/16 KiB siguen pendientes.
2. **M14/S2 sin paquetes verificados**: la clasificación real de 13 canarios
   (`50139759319`) no dio ningún `autonomous` (0; 2 `path-adaptable`, 6
   `rebuild-required`, 5 `special`) y no hay `verified-s2`; la adaptación
   real con `patchelf` y P1 parcial (`env -i`, snapshot `$PREFIX`, root/GC) se
   validaron en AVD `mode=s2` `50154588355` (**FAILS=0**); siguen pendientes
   P1 completo (dos versiones/rollback) y cualquier `verified-s2`.
3. **Bloqueo de sistema del teléfono**: seccomp letal en binarios del catálogo
   (parche 0007 cubre Nix; B17/B20) y falta revalidación en el teléfono
   aarch64 con bootstrap m13; el AVD no reproduce ese seccomp.
4. **Sandbox ausente y builds impuros**: sin `unshare` en teléfono;
   `sandbox = false` (ADR-0005); reproducibilidad de derivaciones propias
   depende de PATH/flags declarados, no de aislamiento.
5. **Hardlinks**: `store optimise`/`auto-optimise-store` no disponibles en
   teléfono (`docs/ANDROID-CONSTRAINTS.md`); bootstrap sin hardlinks.
6. **Cobertura del catálogo**: x86_64 con paquetes pendientes de sincronizar
   (B16) y `octomap-static` no instalable; el flake omite lo no publicado.
7. **Shebang/nombres largos (B6)** sin medir en teléfono; `ci/android-m15.sh`
   usa wrappers/flag `-fno-termux-rpath` para no incrustar rutas del sysroot.
8. **Publicación/infraestructura**: reintentos de `publish-cache.sh` ya
   cubren cortes transitorios y snapshots idempotentes; B13 (API rate limit)
   y B14 (hosting de NAR individuales; Pages 1 GB no aloja el store) siguen
   abiertos. La retención es finita (20 snapshots por arquitectura, NAR
   compartidos por store path y sujetos a la disponibilidad de Releases).
9. **Flake remoto multiarch y lockfiles contra snapshots**: diseño y pruebas
   de comandos en CI (`50139759319`), pero el flake agregador remoto oficial
   con `narHash` de snapshot y política de publicación aún no existe; el
   flake del catálogo se publica por arquitectura.
10. **Datos de configuración del usuario**: la activación ya descubre
    conffiles por paquete (sin depender de `nix-support` en la raíz de la
    generación) y conserva modificaciones del usuario en upgrade/rollback
    (tests de activación); falta su confirmación en el run AVD nuevo.

## Huecos de cobertura que requieren prueba real

- `ci/android-full.sh` fase D (fixture v1/v2, conffiles, migración, GC,
  concurrencia) y `mode=bench` con bootstrap `ce16af8f…`: **verificados** en
  `50153305530` (`FAILS=0`) y `50147135411` (`BENCH OK`).
- `ci/android-m15.sh` modo `m15` declarativo: **verificado** en `50154403273`
  (`FAILS=0`, C/C++/configure/`nix develop`); builds CMake/Meson/Ninja reales
  siguen pendientes porque `cmake`/`meson` no están en el catálogo publicado.
  `ci/android-s2.sh` modo `s2`: **verificado parcialmente** en `50154588355`
  (P1 parcial ripgrep); P1 completo/`verified-s2` pendiente.
- Teléfono físico aarch64 con `dev/device-validate-m13.sh` (no ejecutado; no
  hay dispositivo conectado vía `tx` en esta sesión) y sondas
  `scripts/device-validate.sh`/`dev/device-syscall-probe.py` para B6/B17.
- P1 completo S2 (dos versiones reales, entorno aislado sin `$PREFIX`,
  rollback/GC) y cualquier `verified-s2`; conversión real de más canarios
  `path-adaptable`/`wrapper` si el AVD la demuestra.
- `nix-copy-closure`, `nix store copy-sigs`, constructores remotos y ssh sin
  entorno de dos máquinas; aarch64/teléfono para los comandos CLI verificados
  solo en CI Linux.
- Flake agregador remoto multiarch/lockfiles contra snapshots publicados,
  Android 15+ con páginas de 16 KiB, CMake/Meson reales en AVD,
  `apps`/`templates`/`print-dev-env` en AVD, teléfono aarch64 y sincronización
  completa de x86_64 (B16).
