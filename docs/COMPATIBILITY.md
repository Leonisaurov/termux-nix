# Compatibilidad real con Nix 2.36.0 (auditoría M16)

Estado: auditoría de solo lectura sobre el árbol base `1631cbd` (worktree M16).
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
| **implementada sin evidencia suficiente** | El comando existe en el binario Nix 2.36.0 y/o en el código del repo, pero **no hay ejecución registrada** en este repositorio. |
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
   Las ejecuciones registradas de paquetes del catálogo son un subconjunto
   (p. ej. `hello`, `ripgrep`, `git`, `python`, `curl`, `openssl`, `7zip`,
   `nano`, `fish`; `PROGRESS.md:2025-2035`, `PROGRESS.md:2152-2165`,
   `PROGRESS.md:2196-2202`) y `family-tests.sh` prueba 10 familias en Termux
   Runtime (`dev/family-tests.sh:64-95`, `PROGRESS.md:1697-1707`).
3. **CI con Nix oficial en Ubuntu ≠ dispositivo Android.** `flake-eval` corre
   sobre Ubuntu 24.04 e instala el tarball oficial de Nix 2.36.0, con el store
   lógico de Termux (`ci/flake-eval.sh:1-13`; `.github/workflows/flake-eval.yml:47-86`);
   valida evaluación, store paths, firmas y `nix profile`, pero no ejecuta el
   binario Bionic ni las restricciones Android. El AVD x86_64 de CI sí ejecuta
   el binario Bionic de Termux bajo `run-as`, pero **no reproduce** el seccomp
   del teléfono (`BLOCKERS.md:27`; `PROGRESS.md:2126-2140`).
4. **Termux Runtime/DroidLoom ≠ teléfono.** Termux Runtime es un host Linux
   (nivel 2, `TESTING.md:8-13`); DroidLoom tiene SELinux deshabilitado y kernel
   del host (`docs/ANDROID-CONSTRAINTS.md:111-129`);
   `docs/DROIDLOOM-DIFFERENCES.md:18-26`. Los resultados de hardlinks, seccomp,
   `unshare` y selinux solo son concluyentes en el teléfono físico.

## A. Comandos CLI principales de Nix

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix build` (flake/cache y build local) | **compatible parcialmente** | Flake: `ci/flake-eval.sh:117-147`, `PROGRESS.md:2326-2332` (runs x86_64 `49922571997`, `aarch64` `49926116364`), AVD `ci/android-smoke.sh:94-104` (`49931016196`, `49932775844`). Legacy local: `PROGRESS.md:58-67`; `TESTING-RESULTS.md:20,47` | CI Linux (Nix oficial Ubuntu), AVD Android x86_64, Termux Runtime x86_64 | `nix build termux#hello` solo **sustituye** el path firmado (no construye); no hay evidencia de `nix build` de una derivación de paquete real en Android ni en teléfono. |
| `nix run` | **compatible y verificada** | `ci/android-smoke.sh:105-112`; `PROGRESS.md:2354-2359` (AVD smoke `49931016196`, final `49932775844`); fallback por `meta.mainProgram` en `docs/FLAKE-DESIGN.md:125-129` | AVD Android x86_64 | Verificado `nix run termux#hello`; el flake no expone `apps.<system>` (se usa el fallback de `packages`). Sin prueba en teléfono físico. |
| `nix shell` | **compatible parcialmente** | `ci/flake-eval.sh:213-220`; `PROGRESS.md:2326-2330` (runs flake-eval) | CI Linux (Nix oficial Ubuntu) | Solo evalúa/construye el entorno y ejecuta `/bin/true`; no se probó shell interactivo ni `nix shell` en Android (donde `/bin/true` no existe; el shell del sistema es `$PREFIX`). |
| `nix develop` | **implementada sin evidencia suficiente** | Comando registrado en `src/nix/develop.cc:765`; `docs/PROFILE-MIGRATION.md:79-84` lo menciona como precedencia de PATH; sin evidencia de ejecución | Ninguno | Requiere `devShells`/`mkShell`/`stdenv` del ecosistema `termuxpkgs` (M15). No hay `devShells.<system>` en el flake generado (`scripts/gen-flake.py:348-356`). |
| `nix repl` | **compatible y verificada** | `TESTING-RESULTS.md:36`; `PROGRESS.md:89-98` (suite y PoC) | Termux Runtime x86_64 | Verificado `nix repl` con readline y `1+1 -> 2`; sin prueba en teléfono/AVD. El test `simple` del harness tiene un grep propio fallido (`TESTING-RESULTS.md:74-76`). |
| `nix eval` | **compatible y verificada** | `TESTING-RESULTS.md:19`; `PROGRESS.md:65,2004,2038`; `dev/device-validate-m11.sh:30`; `ci/flake-eval.sh:105-115` | Termux Runtime, teléfono físico (aarch64), CI Linux | Verificado `1+1 -> 2`, metadatos del flake y eval con GC pesado en el teléfono. |
| `nix search` | **compatible y verificada** | `ci/flake-eval.sh:60-103`; AVD `ci/android-smoke.sh:86-93`; `PROGRESS.md:2326-2331,2357`; `docs/FLAKE-DESIGN.md:88-102` | CI Linux (x86_64 y aarch64), AVD Android x86_64 | Verificado sobre el flake `termux` (0 s, sin `.deb`, sin materializar catálogo). `nix search nixpkgs` no es objetivo (ver C). |
| `nix copy` | **compatible y verificada** | `TESTING-RESULTS.md:25,27`; `PROGRESS.md:313-335,407-452,1965-1966`; AVD `ci/android-smoke.sh:66-76`; `scripts/build-cache.sh:168-175` | Termux Runtime x86_64, Droidloom x86_64, AVD x86_64, teléfono físico aarch64 | Verificado `--to file://`, `--from file://`, HTTP y HTTPS con `require-sigs`; rechazo de clave desconocida y NAR corrupto. `--from ssh://` no verificado. |
| `nix path-info` | **compatible y verificada** | `PROGRESS.md:421` (Droidloom M6b); `docs/REMOTE-CACHE.md:53-61`; `scripts/termux-nix:1476` (`pkg info`) | Droidloom x86_64, CI Linux (verificación de cache) | Sin ejecución citada en teléfono físico; `pkg info` del frontend usa este comando. |
| `nix log` / `nix store copy-log` | **implementada sin evidencia suficiente** | `src/nix/log.cc:49`, `src/nix/store-copy-log.cc:39`; sin evidencia de ejecución | Ninguno | — |
| `nix bundle` / `nix edit` / `nix fmt` / `nix formatter` | **implementada sin evidencia suficiente** | `src/nix/bundle.cc:134`, `src/nix/edit.cc:64`, `src/nix/formatter.cc:150`; sin evidencia de ejecución | Ninguno | Comandos auxiliares de Nix 2.36; no usados por el producto. |

## B. Perfiles, generaciones y `nix profile`

Nix 2.36 registra los subcomandos `add`, `remove`, `upgrade`, `list`,
`diff-closures`, `history`, `rollback`, `wipe-history` y el alias
`install -> add` en `src/nix/profile.cc:999-1017`. El perfil por defecto del
port es `$PREFIX/nix/var/nix/profiles/default` (`scripts/termux-nix:27-29`,
`docs/PROFILE-MIGRATION.md:10-11`), operado hoy por `pkg` con `nix-env`.

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix profile add` | **compatible y verificada** | `ci/flake-eval.sh:149-157`; `PROGRESS.md:2326-2330`; PoC `TESTING-RESULTS.md:21,34`; `PROGRESS.md:68` | CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Verificado sobre perfil temporal limpio con `termux#hello` y sobre `$HOME/.nix-profile`. **No** verificado sobre el perfil compartido `$PREFIX/nix/var/nix/profiles/default` creado por `pkg`/`nix-env` (M13). |
| `nix profile remove` | **compatible y verificada** | `ci/flake-eval.sh:181-187`; `PROGRESS.md:2330` | CI Linux (x86_64/aarch64) | Mismo límite: perfil moderno temporal, no el perfil compartido ni teléfono. |
| `nix profile rollback` | **compatible y verificada** | `ci/flake-eval.sh:188-211`; PoC `TESTING-RESULTS.md:22`; `PROGRESS.md:68` | CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Verificado vuelta a generación anterior en perfil temporal/PoC; no sobre perfil compartido con `manifest.json` migrado. |
| `nix profile list` | **compatible parcialmente** | Moderno: `ci/flake-eval.sh:158-175,194-211`. Legacy: soporte en `src/nix/profile.cc:180-190`; diseño M13 `docs/PROFILE-MIGRATION.md:40-45` | CI Linux (x86_64/aarch64), Termux Runtime x86_64 | `--json` verificado con `manifest.json` moderno; **no hay evidencia** de listar el perfil legacy `manifest.nix` real del bootstrap (`pkg install` → `nix profile list`, P0 M13). |
| `nix profile upgrade` | **implementada sin evidencia suficiente** | `src/nix/profile.cc:694-738`; sin evidencia de ejecución en el repo | Ninguno | Depende de flake de origen; no hay test de upgrade de elementos añadidos por `pkg` (store paths sin fuente flake) ni de `termux#…`. Requiere prueba M13. |
| `nix profile history` | **implementada sin evidencia suficiente** | `src/nix/profile.cc:887-897`; sin evidencia de ejecución | Ninguno | — |
| `nix profile wipe-history` | **implementada sin evidencia suficiente** | `src/nix/profile.cc:961-985`; sin evidencia de ejecución | Ninguno | `pkg clean` usa `nix-collect-garbage` (`scripts/termux-nix:1548`), no `wipe-history`. |
| `nix profile diff-closures` | **implementada sin evidencia suficiente** | `src/nix/profile.cc:848-858`; `src/nix/diff-closures.cc:147`; sin evidencia de ejecución | Ninguno | — |
| Perfiles adicionales (`--profile`) | **compatible y verificada** | `ci/flake-eval.sh:149-151` (`$tmp/profile`); PoC perfil `poc` `TESTING-RESULTS.md:21` | CI Linux (x86_64/aarch64), Termux Runtime x86_64 | Verificado en perfiles distintos del default; falta probar `--profile` en AVD/teléfono y la convivencia con el perfil compartido. |
| Generaciones de perfil (`nix-env --list-generations`, `pkg rollback`) | **compatible y verificada** | `dev/device-validate-m11.sh:60-64`; `PROGRESS.md:2025-2043`; `dev/user-envs-repro.sh:119-124`; `tests/test_bootstrap_switch.py:340-356` | Teléfono físico aarch64, Termux Runtime x86_64, Droidloom/AE (E2E) | 7 generaciones en `dev/user-envs-repro.sh` (18 PASS/0 FAIL, `TESTING-RESULTS.md:116`); `pkg rollback` verificado en teléfono. |
| **Perfil compartido `pkg` ↔ `nix profile`** (migración `manifest.nix` → `manifest.json`) | **pendiente** | Diseño y fases en `docs/PROFILE-MIGRATION.md:1-105`; hoy `pkg` usa `nix-env` (`scripts/termux-nix:219,355-362,1078,1192,1208,1543`); sin implementación M13; sin evidencia de ejecución | Ninguno | Objetivo M13; no está implementado ni hay evidencia de migración real en AVD/teléfono. |
| **Activación tras `nix profile` directo** | **pendiente** | `docs/PROFILE-MIGRATION.md:68-78`; la activación actual solo la disparan `pkg`/`termux-nix` (`scripts/termux-nix:623-666`); sin hook para `nix profile` directo; sin evidencia de ejecución | Ninguno | Opciones a/b/c (hook `profile.d`, extensión del port, S2) sin decidir. |

## C. Flakes, inputs, registry y outputs

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| Flake local `termux` (`path:` + registro local) | **compatible y verificada** | `ci/flake-eval.sh:47-223`; `ci/android-smoke.sh:78-115`; `scripts/build-bootstrap.sh:247-279`; `PROGRESS.md:2322-2353,2354-2359` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake generado en `$PREFIX/nix/etc/termux-flake`, entrada `termux` → `path:` en `flake-registry.json`; verificado en AVD con bootstrap m12. Sin ejecución en teléfono físico. |
| `nix flake show` | **compatible y verificada** | `ci/flake-eval.sh:47-58`; `PROGRESS.md:2326-2331` (`flake show` 1 s; runs `49922571997`, `49926116364`) | CI Linux (x86_64/aarch64) | Verificado que no fuerza `drvPath` ni descarga `.deb`; no probado en AVD/teléfono. |
| `nix build termux#hello` / sustitución desde flake | **compatible y verificada** | `ci/flake-eval.sh:117-147`; `ci/android-smoke.sh:94-104`; `PROGRESS.md:2326-2332,2354-2359` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Mismo `outPath` publicado (`k6n3wg…`/`f5yblrg…`), sin `.deb` y solo +4 paths del cierre; `require-sigs`. |
| `nix flake metadata` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:204-310` (`metadata`/`info`); sin evidencia de ejecución en el repo | Ninguno | `nix flake show`/`search`/`eval` cubren parte de la información, pero el subcomando no se ejecutó en ninguna prueba citada. |
| `nix flake check` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:319-880,1590`; el flake expone `checks` con canarios (`scripts/gen-flake.py:348-356`); sin evidencia de ejecución | Ninguno | `checks` solo contiene canarios ya empaquetados (`docs/FLAKE-DESIGN.md:125-129`); no se ejecutó `nix flake check` ni en CI ni en AVD. |
| `nix flake update` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:69-145,1599`; sin evidencia de ejecución | Ninguno | El flake del catálogo no declara inputs; no hay test de actualización de inputs. |
| `nix flake lock` / lockfiles | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:145-204,1594`; sin evidencia de ejecución; `docs/FLAKE-DESIGN.md:137-142` dice que no hay pin histórico todavía | Ninguno | No existe `flake.lock` en el flake generado (`scripts/gen-flake.py:316-357`); lockfiles de terceros sin probar. |
| `nix flake init` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:1011-1031,1593`; sin evidencia de ejecución | Ninguno | No hay `templates` en el flake del catálogo. |
| `nix flake new` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:1031-1051,1596`; sin evidencia de ejecución | Ninguno | Necesita plantilla; `templates` pendiente (M15). |
| `nix flake archive` | **implementada sin evidencia suficiente** | Comando `src/nix/flake.cc:1087-1172,1589`; sin evidencia de ejecución | Ninguno | No se probó archivar inputs ni `--to file://`/`ssh://`. |
| Inputs `path:` / flakes locales | **compatible y verificada** | `ci/flake-eval.sh:49,68,112,126` (`path:$flake_dir`); `scripts/build-bootstrap.sh:265-275`; `ci/android-smoke.sh:80-85`; `PROGRESS.md:2275-2278,2347-2351` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Flake local sin inputs y registro local; verificado. |
| Inputs `git` / `git+file` / `git+https` | **implementada sin evidencia suficiente** | Nix compilado con `libgit2` (`RESEARCH.md:88-89`); fetcher en `src/nix/flake.cc`; sin evidencia de ejecución | Ninguno | No hay test de flake con input git ni de `flake.lock` en el repo. |
| Inputs `github:` / flakes de terceros (no nixpkgs) | **implementada sin evidencia suficiente** | Fetchers de Nix 2.36 (`src/nix/flake.cc`; `src/nix/flake.md:93-100`); sin evidencia de ejecución en el repo | Ninguno | El registro de producción apunta solo a `termux` local; no se probó red/github en AVD ni teléfono. |
| Flake remoto `github:` del catálogo combinado / pin por `narHash` | **pendiente** | `docs/FLAKE-DESIGN.md:137-142` (“flake combinado para github queda pendiente”; pin por `narHash` pendiente); sin evidencia de ejecución | Ninguno | El flake se genera por arquitectura por separado; el tarball publicado es la revisión vigente. |
| Flakes de `nixpkgs` GNU/Linux | **no aplicable** | `TESTING-RESULTS.md:58,114` (`nix-channel`/nixpkgs no soporta Android nativo); `RESEARCH.md:146-158` (store dir distinto, cache.nixos.org no reutilizable; warning `PROGRESS.md:86-87`); sin evidencia de ejecución | Ninguno | El ecosistema objetivo es Termux/Bionic, no nixpkgs glibc. |
| `apps.<system>` del flake `termux` | **pendiente** | `scripts/gen-flake.py:348-356` solo expone `packages`, `legacyPackages`, `checks`; `docs/FLAKE-DESIGN.md:125-129` (M15); `nix run` funciona por fallback `packages`/`meta.mainProgram`; sin evidencia de ejecución | Ninguno (salida ausente) | `nix run termux#hello` sí pasa (ver A); `nix flake show` no ofrece `apps`. |
| `devShells.<system>` / `mkShell` | **pendiente** | `docs/FLAKE-DESIGN.md:125-129`; `HANDOFF.md:81-83`; `PROGRESS.md:2373-2374`; sin salida generada en `scripts/gen-flake.py:348-356`; sin evidencia de ejecución | Ninguno | Depende de `stdenv`/`mkShell`/toolchain `termuxpkgs` (M15). |
| `templates` del flake `termux` | **pendiente** | `docs/FLAKE-DESIGN.md:125-129`; sin salida en `scripts/gen-flake.py:348-356`; sin evidencia de ejecución | Ninguno | No hay plantillas ni `nix flake new/init` probado. |
| `overlays` de Nix (lenguaje/flake) | **pendiente** | `src/nix/flake-check.md:50-64` documenta validación de overlays; `scripts/gen-flake.py:348-356` no declara `overlays`; sin evidencia de ejecución | Ninguno | No confundir con el **overlay de recetas** de termux-packages en `packages/` (ver `docs/ADDING-A-PACKAGE.md:1-11`), que sí se construye en CI. |
| Registro local `flake-registry` (entrada `termux`) | **compatible y verificada** | `scripts/build-bootstrap.sh:265-275`; `ci/flake-eval.sh:60-71`; `ci/android-smoke.sh:82-85`; `PROGRESS.md:2275-2278,2347-2351` | CI Linux (x86_64/aarch64), AVD Android x86_64 | Escritura directa del JSON; resolución vía setting `flake-registry` verificada. |
| Subcomandos `nix registry list/add/remove/pin/resolve` | **implementada sin evidencia suficiente** | Registro en `src/nix/registry.cc:236-269`; el repo escribe el JSON con scripts (`scripts/build-bootstrap.sh:265-275`, `scripts/termux-nix:1236-1240`), sin invocar `nix registry`; sin evidencia de ejecución | Ninguno | No probado en AVD/teléfono; el registro global/github no se usa en producción (se fija registro local en `nix.conf`, `scripts/build-bootstrap.sh:292-308`). |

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
| `nix store repair` | **implementada sin evidencia suficiente** | Suite `repair`: fallo como root y fallo de bind de socket en proot (`TESTING-RESULTS.md:55,67-79,111`); sin PASS registrado | Ninguno (solo intentos fallidos de entorno) | No hay evidencia de reparación real como uid de app en dispositivo; no se ha demostrado bug del port, pero tampoco funcionamiento. |
| `nix store delete` | **implementada sin evidencia suficiente** | Comando `src/nix/store-delete.cc:67`; `scripts/build-catalog.sh:519` evita borrar `.deb` con `nix-store --delete`; sin evidencia de ejecución | Ninguno | — |
| `nix store add` / `add-file` / `add-path` / `nix-store --add-fixed` | **compatible parcialmente** | Suite `add`/`add-scanning` PASS en `PROGRESS.md:89-98`; `nix-store --add-fixed` usado en `scripts/build-bootstrap.sh:168,190` y en `dev/upgrade-demo.sh:70`; `TESTING-RESULTS.md:20` | Termux Runtime x86_64, CI Linux (`bootstrap` genera paths propios) | `add`/`add-scanning` verificados en suite Termux Runtime; `add-file`/`add-path` como subcomandos nuevos no citados individualmente; sin prueba en AVD/teléfono. |
| `nix-store --export` / `--import` | **compatible y verificada** | `TESTING-RESULTS.md:24`; `PROGRESS.md:70-71` | Termux Runtime x86_64 | Cierre restaurado tras GC y binario ejecuta; no probado en teléfono/AVD. |
| `nix store dump-path` / `nix-store --dump` / `--restore` | **implementada sin evidencia suficiente** | Comandos en `src/nix/dump-path.cc:38`, `src/nix/nix-store/nix-store.cc:1172-1181`; sin evidencia de ejecución | Ninguno | — |
| `nix store make-content-addressed` | **implementada sin evidencia suficiente** | `src/nix/make-content-addressed.cc:58`; sin evidencia de ejecución | Ninguno | — |
| Resto de `nix store ...` (`copy-sigs`, `copy-log`, `build-trace`, `submit-output`, `path-from-hash-part`, `cat`, `ls`) | **implementada sin evidencia suficiente** | Registro en `src/nix/sigs.cc:98`, `store-copy-log.cc:39`, `build-trace.cc:29,77,114`, `store-submit-output.cc:44`, `path-from-hash-part.cc:39`, `cat.cc:123`, `ls.cc:161`; sin evidencia de ejecución | Ninguno | Se listan como huecos; no hay tests ni uso en scripts del repo. |
| `nix store info` | **compatible y verificada** | `ANDROID-CONSTRAINTS.md:143-158`; `PROGRESS.md:2004,2038,1911` (teléfono staging `nix --version`, `nix eval`, `nix store info`, `nix store ping` remoto); `dev/device-validate-m11.sh:31` | Teléfono físico aarch64 (M11) | `nix store info` <1 s en el teléfono; `nix store ping` remoto citado en staging (`PROGRESS.md:1910-1912`). |
| Cache remota HTTP plana (`substituters`, narinfos firmados, NAR en Releases) | **compatible y verificada** | `docs/REMOTE-CACHE.md:1-77`; `PROGRESS.md:313-335,407-452,1392-1436,2082-2150,2322-2359`; `scripts/publish-cache.sh:209-216`; `TESTING-RESULTS.md:25,27` | Termux Runtime x86_64, Droidloom x86_64, AVD Android x86_64, teléfono físico aarch64 | Verificado sustitución con `require-sigs` en todos esos entornos; `cache.nixos.org` no sirve por el store dir distinto (`RESEARCH.md:146-158`). |

## E. Comandos legacy aplicables y daemon

| Funcionalidad | Clasificación | Evidencia (archivo:línea / run) | Entorno verificado | Notas / límites |
| --- | --- | --- | --- | --- |
| `nix-env` (perfil, `-i`, `-e`, `-q`, `--set`, `--rollback`) | **compatible y verificada** | `TESTING-RESULTS.md:35`; `PROGRESS.md:2017-2070`; `dev/user-envs-repro.sh:92-124`; `tests/test_bootstrap_switch.py:324-424` | Termux Runtime x86_64, Droidloom x86_64, teléfono físico aarch64, CI AVD (bootstrap m12) | Es el motor actual de `pkg`/`bootstrap` (`scripts/termux-nix:219,355-362,1078,1192,1208,1543`; `scripts/build-bootstrap.sh:213-220`). Upstream advierte que un perfil tocado por `nix profile` deja de ser compatible con `nix-env` (`src/nix/profile.md:1-35`; `TESTING-RESULTS.md:35`), riesgo central de M13. |
| `nix-env --upgrade` / `-u` con expresión local | **compatible parcialmente** | `dev/user-envs-repro.sh:115` (upgrade foo -> 2.0); `TESTING-RESULTS.md:116`; `PROGRESS.md:1680-1686` | Termux Runtime x86_64 | Verificado con `-f ./user-envs.nix` en el harness; no hay evidencia con `nixpkgs`/`<nixpkgs>` (no aplicable en Android). |
| `nix-store` (legacy: init, realise, query, verify, add-fixed, export/import) | **compatible parcialmente** | `TESTING-RESULTS.md:18,24,29,31`; `PROGRESS.md:62,70-71,93-98,286-287`; `scripts/build-cache.sh:125-175`; `scripts/build-bootstrap.sh:111,137-144,168,190` | Termux Runtime x86_64, CI Linux | Varias operaciones verificadas; `--optimise` limitada por Android (D), `--delete`/`--dump`/`--restore` sin evidencia; `--serve` no probado. |
| `nix-build` | **compatible y verificada** | `PROGRESS.md:320-323,407-423` (Droidloom M6b `nix-build ... -A hello` desde HTTP, ejecuta `Hello, world!`); `TESTING-RESULTS.md:20`; `PROGRESS.md:66-67` | Termux Runtime x86_64, Droidloom x86_64 | Verificado sustitución desde cache firmada sin builds y derivación trivial local; no en teléfono físico. |
| `nix-instantiate` | **compatible y verificada** | `PROGRESS.md:282-288` (Termux Runtime, `NIX_STORE_DIR` override); `scripts/build-cache.sh:126`; `scripts/build-catalog.sh:347-353`; `scripts/build-bootstrap.sh:137-144`; runs `cache`/`catalog`/`bootstrap` (p. ej. `47983026154`, `49929903762`) | Termux Runtime x86_64, CI Linux | En CI corre con Nix oficial Ubuntu y store lógico; no es ejecución nativa Android. |
| `nix-collect-garbage` | **compatible y verificada** | `PROGRESS.md:2031,2163`; `dev/device-validate-m11.sh:62-63`; `ANDROID-CONSTRAINTS.md:152`; `scripts/termux-nix:1548`; `dev/upgrade-demo.sh:47,75` | Teléfono físico aarch64, Termux Runtime x86_64 | `pkg clean` lo invoca; GC real `27 store paths deleted` verificado en el teléfono. |
| `nix-shell` (legacy) | **implementada sin evidencia suficiente** | Registrado en `src/nix/nix-build/nix-build.cc:738`; sin evidencia de ejecución en el repo | Ninguno | Requiere `stdenv`/nixpkgs; no hay evidencia de que funcione con el catálogo Termux. |
| `nix-channel` | **no aplicable** | `TESTING-RESULTS.md:58,114` (falla: usa nixpkgs y espera `packages.x86_64-android.default`; nixpkgs no soporta Android nativo); `PROGRESS.md:97` | Ninguno (FAIL clasificado fuera de objetivo) | Sustituido por registro local `termux`/`pkg update`. |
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
| Construcción nativa de paquetes del catálogo en Android (compilación real) | **pendiente** | Política CI builds / device only descarga (`HANDOFF.md:60-62`; `docs/adr/0008-ci-builds-device-substitutes.md`); M14/M15 `HANDOFF.md:81-83`; `PROGRESS.md:2373-2374`; sin evidencia de ejecución | Ninguno | Hoy los paquetes se importan desde `.deb` S1 (no compilación desde fuente); no existe `stdenv`/toolchain `termuxpkgs` nativo. No confundir con los builds de recetas Nix en CI (`build.yml`) ni con la cache. |
| Constructores remotos (`builders`, `--builders`, `ssh://`) | **pendiente** | No hay configuración `builders` en nix.conf ni scripts; `build.yml`/`catalog.yml` usan Nix oficial en runner (`docs/CI-PIPELINE.md:31-89`); tests ssh/overlays se saltan (`TESTING-RESULTS.md:101,118`); `src/nix/copy.md:20-35` describe ssh no probado; sin evidencia de ejecución | Ninguno | CI no actúa como builder remoto de Nix: genera cache firmada y NARs (ADR-0008). No hay evidencia de `build-hook`/`build-remote`; además `docs/PROOT-SANDBOX.md:56-57` lo menciona solo como idea. |
| `stdenv` / `mkShell` / toolchain `termuxpkgs` | **pendiente** | `docs/FLAKE-DESIGN.md:125-129`; `HANDOFF.md:81-83`; `PROGRESS.md:2373-2374`; `docs/PROFILE-MIGRATION.md:65-67,79-84`; sin evidencia de ejecución | Ninguno | M14/M15; sin evidencia de `nix develop`/`mkShell` ni build desde fuente nativo. |
| Sandbox de builds (`sandbox=true`, namespaces/chroot) | **limitada por Android** | `docs/ANDROID-CONSTRAINTS.md:28-39,174` (teléfono `unshare` EINVAL/EPERM); `BLOCKERS.md:9` (B2 abierto); `docs/adr/0005-sandbox.md`; `scripts/build-bootstrap.sh:296` (`sandbox = false`); parches 0004/0007 (`docs/PATCHES.md:44-54,79-126`) | Teléfono físico aarch64 (restricción medida); DroidLoom x86_64 permite unshare con SELinux off | No hay aislamiento de builds en el teléfono; `sandbox = false` documentado; el modo proot queda experimental y no es sandbox de seguridad (`docs/adr/0005-sandbox.md`). |
| `nixbld` / usuarios de build | **no aplicable** | `docs/adr/0004-single-user-no-daemon.md`; `scripts/build-bootstrap.sh:295` (`build-users-group =`); `RESEARCH.md:257-258`; `PROGRESS.md:121-124`; sin evidencia de ejecución | Ninguno | Builds con el uid de la app Termux; sin usuarios del sistema. |
| NixOS (`nixosConfigurations`, modules, systemd) | **no aplicable** | No hay `nixosConfigurations`/módulos en el flake generado (`scripts/gen-flake.py:348-356`); `docs/CI-PIPELINE.md:73-74` (`test_*` no NixOS); `docs/ACTIVATION-DESIGN.md:1-110` usa capa propia de activación, no systemd; `docs/FLAKE-DESIGN.md:1-142`; sin evidencia de ejecución | Ninguno | **No se promete NixOS**: Android no tiene systemd/NixOS; la activación es por generaciones/journal/rollback propia. |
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
  systemd (`scripts/gen-flake.py:348-356`; `docs/ACTIVATION-DESIGN.md`);
  el producto es gestión de paquetes Termux con un flake de catálogo.
- **nixpkgs**: `nix-channel`/nixpkgs GNU/Linux no aplica
  (`TESTING-RESULTS.md:58,114`); el ecosistema es Termux/Bionic.

## Riesgos y brechas principales

1. **M13 sin ejecución real (P0)**: perfil compartido `pkg` ↔ `nix profile`,
   migración `manifest.nix` → `manifest.json`, primera escritura, listado
   legacy, eliminación/actualización/rollback cruzados, activación tras
   `nix profile` directo y benchmarks reales. Solo hay diseño
   (`docs/PROFILE-MIGRATION.md:1-105`) y tests unitarios con `nix-env`
   simulado (`tests/test_bootstrap_switch.py`, `tests/test_pkg_frontend.py`).
2. **Latencia de transacciones**: 500–600 s por transacción en el teléfono
   SM-G781U, dominada por `nix-env -i` (~4.000 enlaces) y el journal en bash
   (`PROGRESS.md:2072-2077`; `docs/ANDROID-CONSTRAINTS.md:143-158`); M12
   midió mejoras sintéticas locales de activación (`PROGRESS.md:2289-2298`),
   pero no hay medición real post-M12 en AVD/teléfono.
3. **Seccomp letal** en binarios del catálogo: el parche cubre Nix; un paquete
   Rust/Go que sondee `openat2`/`fchmodat2`/etc. puede morir con SIGSYS
   (`BLOCKERS.md:24`; `docs/ANDROID-CONSTRAINTS.md:197-201`). La matriz ejecuta
   operaciones reales, pero la cobertura es por familias, no todo el catálogo.
4. **Sandbox ausente y builds impuros**: sin `unshare` en teléfono;
   `sandbox = false` (ADR-0005); riesgo de reproducibilidad/aislamiento
   documentado, no resuelto; proot experimental no es sandbox de seguridad.
5. **Hardlinks**: `store optimise`/`auto-optimise-store` no disponibles;
   bootstrap y Nix deben seguir sin hardlinks (`docs/ANDROID-CONSTRAINTS.md:55-68`;
   `BLOCKERS.md:13-15`).
6. **Cobertura del catálogo**: catálogo x86_64 con ~1200 pendientes por deriva
   del índice APT (`HANDOFF.md:72-74`; `PROGRESS.md:2370-2372`); `octomap-static`
   convertido pero no instalable (`HANDOFF.md:207-210`; `README.md:41-44`);
   flake omite honestamente lo no publicado (`docs/FLAKE-DESIGN.md:65-69`).
7. **Shebang / nombres largos** sin medir en teléfono (`BLOCKERS.md:13`;
   `docs/ANDROID-CONSTRAINTS.md:93-109`); `MaxNameLen=211` está calculado para
   `/nix/store`.
8. **Infraestructura de publicación**: B13 (límite API GitHub) y B14 (hosting
   de NAR individuales; Pages 1 GB no aloja el store) abiertos
   (`BLOCKERS.md:20-21`; `docs/REMOTE-CACHE.md:66-77`).
9. **Inconsistencia documental sobre B18**: `BLOCKERS.md:25` lo lista abierto
   y `HANDOFF.md:55-57` dice abierto, mientras `PROGRESS.md:2142-2145` afirma
   que se corrigió el nombre `own-cache` por `github.run_id`. No hay una
   revalidación en dispositivo citada; se trata como no cerrado a efectos de
   auditoría.
10. **M14/M15 pendientes**: paquetes autónomos S2, `stdenv`/`mkShell`/
    toolchain `termuxpkgs`, overlays de Nix, `apps`/`devShells`/`templates`
    completos y `checks` reales (`HANDOFF.md:81-83`; `PROGRESS.md:2366-2374`;
    `docs/FLAKE-DESIGN.md:123-142`).

## Huecos de cobertura que requieren prueba real (sin rellenar con suposiciones)

- `pkg install` → `nix profile list --json`; `nix profile add termux#…` →
  `pkg list-installed`; migración de perfil legacy real; `manifest.json` y
  generación `-N-link`; `nix profile upgrade/history/wipe-history/diff-closures`;
  perfiles adicionales y colisiones entre elementos del perfil.
- Eliminación/actualización/rollback cruzados entre `pkg` y `nix profile`;
  activación tras `nix profile` directo; recuperación tras SIGKILL durante una
  escritura de `nix profile`.
- Benchmark real post-M12 con `TERMUX_NIX_TIMING=1` en AVD y teléfono;
  actualización transaccional de `catalog.tsv` + `termux-flake.tar.gz`
  (firma inválida/ausente, fallo a mitad de `mv`, rollback del flake anterior).
- `nix develop`/`mkShell`/`stdenv`/toolchain native; `nix flake check`;
  `apps`/`devShells`/`templates`; `nix shell` ejecutando un binario real en
  AVD/teléfono (no `/bin/true` de Ubuntu).
- Inputs git/github, `flake.lock`, `nix flake update/metadata/archive/init/new`,
  flake remoto `github:` combinado, flakes de terceros y subcomandos
  `nix registry list/add/remove/pin/resolve`.
- `nix store repair` como uid de app, `nix store delete`, `dump-path`/
  `--dump`/`--restore`, `make-content-addressed`, `copy-sigs`, `copy-log`,
  `build-trace`, `submit-output`, `path-from-hash-part`, `store cat/ls`.
- `nix-copy-closure`, `nix-store --serve`, constructores remotos
  (`builders`/`--builders`/`ssh://`); no hay prueba en dos máquinas.
- Ejecución real de `scripts/device-validate.sh` en teléfono físico (sondas
  shebang/hardlink/userns/exec/SELinux) y medición de shebang/paths largos
  (B6). Hasta entonces, los datos de Android son de Termux Runtime/DroidLoom
  o limitados al SM-G781U.
- Cobertura de catálogo completo (no solo canarios/familias): ejecutar
  binarios representativos de todas las familias y buscar syscalls letales
  (`dev/device-syscall-probe.py`), además de sincronizar x86_64 (B16) y
  verificar `octomap-static` y paquetes omitidos por el flake.
- Pruebas en teléfono de `nix flake` (M12 solo se validó en CI x86_64/aarch64 y
  AVD x86_64; el teléfono citado seguía en `m11.2` sin flake, `PROGRESS.md:2152-2165`).
