# Validación en AVD: nivel 2 y benchmarks (M13)

Estado de ejecución real (2026-12-17): `mode=full` run `49985348325` (commit
`396fc62`, bootstrap m13) **FAILS=0**; `mode=bench` run `49985351993`
(baseline) y `49997853197` (post fast path Python3 de activación, bootstrap
`49997165808`) **RESULTADO: BENCH OK** con TSV real: `pkg_update` 4.23 s,
`pkg_install_hello_cold` 26.8 s, `pkg_install_ripgrep_cold` 33.6 s,
`activation_activate` 5.86 s (delta_scan 1.57 s), `link` de transacción
0.5–1.7 s; `mode=m15` run `49965058332` **FAILS=0** (instalación normal +
`mkDerivation`/`mkShell` nativos en AVD) y run `50007064564` (commit
`6d8cba1`, bootstrap m13) **FAILS=0** para la ampliación de build C real:
`termuxpkgs` del repositorio, cierre toolchain 35/35 (prefetch local `file://`
firmado), sysroot/resource-dir, `mkDerivation` trivial, compilación C con
`clang`/`binutils`/`make`/`lld` (ELF ejecuta sin `LD_LIBRARY_PATH`:
`termuxpkgs-c-ok`; sin `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`) y
`nix develop`. Este documento describe el procedimiento, las entradas y lo
que verifica; no contiene resultados inventados. Los resultados se registran
también en `docs/TESTING-RESULTS.md` / `PROGRESS.md`.

Entorno: `.github/workflows/android-emulator.yml` levanta un AVD x86_64 con KVM
y la APK debug de Termux (`run-as`, uid de app). Es el nivel 2 de validación;
no sustituye al teléfono físico (SELinux/seccomp, `docs/DROIDLOOM-DIFFERENCES.md`).

## Modos del workflow

Entradas `workflow_dispatch`:

- `mode`: `smoke` | `seccomp` | `full` | `bench` | `m15` (default `smoke`).
  - `smoke` y `seccomp`: se mantienen como en M11b (bootstrap extraído en
    `~/nixboot/usr`, sin swap).
  - `full`: instalación normal del bootstrap y matriz funcional de aceptación.
  - `bench`: benchmarks con `TERMUX_NIX_TIMING=1`; si el prefijo todavía no
    tiene el bootstrap, ejecuta antes `android-full.sh --install-only`.
  - `m15`: instalación normal si hace falta + build nativo de una derivación
    `termuxpkgs` (`mkDerivation` trivial, build C real con Makefile y
    clang/binutils/make/lld del catálogo, `mkShell`/`nix develop`); usa la
    copia de `nix/termuxpkgs` del commit empujada por el workflow, no la del
    flake publicado.
- `release_tag`: release del bootstrap para `full`/`bench`/`m15` (default
  `m13`).
  Se descargan del Release `termux-nix-bootstrap`,
  `bootstrap-<arch>.tar.gz`, `.sha256`, `.json` y `.json.sig`.
- `bootstrap_url` / `bootstrap_sha256`: override opcional del artefacto y su
  hash (como en `smoke`/`seccomp`).
- `api_level`: API del sistema (default 33).

Los logs quedan como artefactos del run: `full.log`, `bench.log`, `m15.log`,
`prepare.log` (smoke/seccomp), `emulator.log`, `logcat.txt`, etc.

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
generación actual, si `termux-nix` está en PATH) y `nix_store_gc`. Al final
imprime el TSV y un resumen legible, y termina con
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
catálogo, usando la copia de `nix/termuxpkgs` del **commit bajo prueba**
(empujada por el workflow a `$HOME/android-m15-termuxpkgs`; el script exige
esa copia y comprueba `LD_LIBRARY_PATH = ldLibraryPath`), no la copia del
flake publicado:

1. Instala el bootstrap normal (`android-full.sh --install-only`) si el
   prefijo no lo tiene y entra en sesión de login de Termux.
2. `pkg update` sincroniza snapshot/flake; verifica el flake local y la copia
   de `nix/termuxpkgs` del repositorio.
3. `nix build termux#bash termux#coreutils` materializa el builder.
4. Calcula el cierre transitivo de `clang binutils make pkg-config patchelf`
   desde `deps` de `catalog.json` (fallback medido si faltan `deps`/raíces),
   lo prefetcha con `curl` a una cache local `file://` (narinfo+NAR firmados
   de la cache publicada; Nix sigue con `require-sigs`/`trusted-public-keys`,
   `fallback=false`) y hace `nix build` de las 35 salidas.
5. Prepara en `$HOME` sysroot (`ndk-sysroot`) y resource-dir (`clang` +
   `libcompiler-rt`) fusionados con symlinks; crea un flake de proyecto con
   `termux` como input `path:` local y `tp.mkDerivation`/`tp.mkShell`:
   derivación trivial (`#native`), proyecto C real `hello.c`+`Makefile`
   compilado con `clang`/`binutils`/`make`/`lld`, y `apps.default`.
6. `nix build` del C debe producir ELF y ejecutarlo sin `LD_LIBRARY_PATH`
   extra (`termuxpkgs-c-ok`); un parser ELF64 de la sección dinámica verifica
   que no hay `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN` y se escanean bytes
   prohibidos (`$PREFIX/lib`, sysroot, resource). `nix develop` de `mkShell`
   verifica PATH/coreutils y `shellHook`.

Evidencia: run `49965058332` (derivación trivial + `mkShell`/`nix develop`,
`FAILS=0`) y run `50007064564` (commit `6d8cba1`, bootstrap m13, x86_64):
**`FAILS=0`** con prefetch local (11 NARs), cierre 35/35, build C real, ELF
ejecutado sin `LD_LIBRARY_PATH` y sin RUNPATH no-`$ORIGIN`, y `nix develop`.
Runs intermedios fallidos/diagnóstico: `49985344874`, `49987384513`,
`49993119778`, `49997171148`, `50001979347`, `50003302910`, `50004368057`,
`50005482660` (sintaxis Nix, descarga colgada, `TMPDIR`/cwd 0555 por `cp -a`
de dir store; corregidos en `8d5b5b3`, `7f...`/`7aadf8f`, `1fc8155`,
`6d8cba1`). Pendiente: aarch64 real/teléfono, Android 15 16 KiB,
`configure`/CMake/Meson, `nix flake check` del flake del catálogo y
`nix flake init/new`.
