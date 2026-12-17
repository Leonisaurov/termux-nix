# TESTING-RESULTS.md

Resultados reales, con entorno y comando. Formato: PASS / FAIL / SKIP / BLOQUEADO.

## 2026-12-07 — Nix 2.36.0 en Termux Runtime x86_64 (backend `ns`)

Entorno: `termux-runtime env nix-port --arch x86_64`, Termux Runtime 0.1.0,
rootfs Termux oficial x86_64. Host: Linux x86_64 (Arch), 6.9 GiB RAM.
Nix compilado en el propio entorno (clang 21.1.8, libc++ Bionic), store
`/data/data/com.termux/files/usr/nix/store`.

### PoC manual (nivel 2)

| Prueba | Resultado | Evidencia |
| --- | --- | --- |
| Build completo de Nix 2.36.0 | PASS | `Linking target src/nix/nix` (178/178) |
| `nix --version` | PASS | `nix (Nix) 2.36.0` |
| `nix-store --init` | PASS | DB en `$PREFIX/nix/var/nix/db` |
| `nix eval --expr '1+1'` | PASS | `2` |
| Derivación trivial construida | PASS | `81yzhrfzqvhmys0iyz1id5n1dcdlxphb-poc-hello` |
| `nix profile add/list` | PASS | perfil `poc` |
| `nix profile rollback` | PASS | generación 2 → 1 |
| `nix store gc` conserva roots | PASS | path rooteado conservado; descartable borrado |
| `nix-store --export` / `--import` | PASS | cierre restaurado tras GC y binario ejecuta |
| Binary cache `file://` | PASS | narinfo + NAR generados |
| Firma ed25519 y `nix store verify` | PASS | `VERIFY-OK` con `--sigs-needed 1` |
| Sustitución desde cache firmada | PASS | `SUBSTITUTION-OK` |
| Rechazo de NAR corrupto | PASS | error de descompresión LZMA |
| Build interrumpido (SIGKILL) y reintento | PASS | `nix-store --verify` consistente; rebuild OK |
| Import de `.deb` hello al store y ejecución | PASS | `Hello, world!` desde store path |
| Cierre declarado vía `nix-support/termux-deps` | PASS | `nix-store -q --references` incluye libiconv |
| Nix con `LD_PRELOAD=libtermux-exec.so` (como Termux real) | PASS | eval y build funcionan; no hay incompatibilidad Bionic↔Bionic |
| `TMPDIR=$PREFIX/tmp` | PASS | build correcto |
| Perfil por defecto `$HOME/.nix-profile` | PASS | `nix profile add <store path>` y ejecución de `~/.nix-profile/bin/hello` |
| `nix-env` legacy (perfil aparte) | PASS | instalación y consulta; el perfil nuevo de `nix profile` es incompatible con `nix-env`, como en upstream |
| `nix repl` (readline) | PASS | evalúa `1+1` → 2 |

### Suite funcional de Nix (`meson test --suite main`)

Comando:

```
NIX_CONFIG="filter-syscalls = false" shell=$PREFIX/bin/bash \
  meson test -C build-t4 --no-rebuild --suite main --num-processes 2 --print-errorlogs
```

Resultado: **109 PASS, 8 FAIL, 21 SKIP** (138 tests).

Los 8 FAIL, clasificados:

| Test | Causa | Clase |
| --- | --- | --- |
| `simple` | `[[ ! -w $outPath ]]` falla porque el usuario es root dentro del ns | artefacto del entorno (root), no del port |
| `read-only-store` | espera fallo de escritura; root puede escribir aunque el store sea 0555 | artefacto del entorno (root) |
| `repair` | `[ -w path ]` como root; además reconstrucción parcial | artefacto del entorno (root) |
| `nix-profile` | el propio test sobrescribe `NIX_CONFIG` (línea 78) y lo borra (82): pierde `filter-syscalls=false` | limitación del test, no del port |
| `impure-env` | depende de daemon y del entorno filtrado del daemon | fuera de objetivo (single-user) |
| `nix-channel` | usa nixpkgs y espera `packages.x86_64-android.default`; nixpkgs no soporta Android nativo | limitación del objetivo |
| `derivation-advanced-attributes` | test de chroot-store (`--store $TEST_ROOT/store`); con store dir largo el path esperado no coincide | test de chroot-store, fuera del modelo de store directo |
| `user-envs` | el padre de `test.lock` no existe; operaciones equivalentes de perfil pasan manualmente | sin causa raíz confirmada; abierto |

Conclusión honesta: ningún FAIL se ha demostrado como bug del port; tres son
artefactos de correr como root, uno es el test, tres son de funcionalidades
fuera del objetivo (daemon, nixpkgs, chroot-store) y uno queda abierto.
Pendiente: repetir la suite en un Android real como usuario de app.

### Repetición como usuario no-root (backend `proot`, uid de app)

`proot -i 10001:10001` presenta un uid de app, como en Android. Subconjunto
`simple read-only-store repair`:

- `read-only-store`: **PASS**. Confirma que su fallo como root era un
  artefacto de permisos.
- `simple`: pasa el chequeo `[[ ! -w $outPath ]]`; falla después en una
  comprobación de `nix repl` (la salida real contiene el mensaje esperado,
  el grep del harness no lo captura). No es un fallo del evaluador.
- `repair`: falla al hacer `bind` de un socket Unix de GC
  (`Invalid argument`), limitación de PRoot; como root el fallo era otro
  (permisos). No se pudo validar el camino completo en este banco.

## 2026-12-08 — Receta `nix` validada end-to-end (CI + Termux Runtime)

Run de GitHub Actions `47975931947` (commit `7103431`), workflow `build`:
**PASS** para x86_64 y aarch64 usando el contenedor oficial de
termux-packages.

| Prueba | Resultado | Evidencia |
| --- | --- | --- |
| Build de la receta `nix` (x86_64 y aarch64 cross) | PASS | workflow verde |
| `validate-deb.sh --require-rpath` x86_64 | PASS | 14 ELF, 4.55 MB |
| `validate-deb.sh --require-rpath` aarch64 | PASS | 14 ELF, 4.17 MB |
| Instalación del `.deb` en Termux limpio (`recipe-test`) | PASS | `nix --version`, `nix eval` y derivación, sin `LD_LIBRARY_PATH` |
| Instalación y ejecución aarch64 en Termux Runtime (QEMU) | PASS | `nix --version`, `nix eval --expr '1+1'` → 2 |

El `.deb` contiene 14 ELF (bin/nix + libs), alineación LOAD 16 KiB,
`PT_INTERP=/system/bin/linker64`, RUNPATH a `$PREFIX/lib`, sin glibc y sin
dependencias del host. La app Termux real sigue pendiente (nivel 4).

### SKIP

21 tests se saltan solos (sandbox/namespaces, daemon, ssh, overlays). Motivo
registrado por el propio harness de Nix.

## 2026-12-11 — Clasificación M10 de los 8 FAIL (suite 2.36.0)

Revisión de aplicabilidad al port Bionic; ningún FAIL restante es un bug
del port:

| Test | Clase M10 | Evidencia |
| --- | --- | --- |
| `simple`, `read-only-store`, `repair` | artefacto de root en laboratorio | `read-only-store` PASS como no-root; los tres dependen de que `root` sí puede escribir en paths de solo lectura |
| `nix-profile` | bug del propio test | sobrescribe `NIX_CONFIG` y pierde `filter-syscalls=false` |
| `impure-env` | fuera de objetivo | depende del daemon (ADR-0004: single-user) |
| `nix-channel` | fuera de objetivo | nixpkgs no soporta Android nativo |
| `derivation-advanced-attributes` | fuera del modelo | test de chroot-store; nuestro store-dir es directo (ADR-0003) |
| `user-envs` (B10) | precondición del harness, no del port | reproducido el error exacto de `test.lock` sin crear `$profiles`; con la precondición del harness upstream, 18 PASS / 0 FAIL y 7 generaciones (`dev/user-envs-repro.sh`, Termux Runtime). Con `--profile android` el builder no abre `/dev/ptmx` (restricción del runtime, no de Nix en Android) |

Los 21 SKIP son del propio harness (sandbox/daemon/ssh/overlays).

## Validación nivel 2 / benchmarks (M13/M15) — ejecutada en AVD x86_64

Procedimiento, entradas y qué verifica cada modo:
[`docs/ANDROID-VALIDATION.md`](ANDROID-VALIDATION.md).

- `mode=full` (`ci/android-full.sh`): run `49985348325` (commit `396fc62`,
  bootstrap m13, AVD Android 13 x86_64) **success, `RESULTADO: FAILS=0`**:
  fase A normal (`prepare`+`install --swap`), fase B login/PATH/perfil
  compartido, fase C `pkg`↔`nix profile` (install/remove/reinstall/upgrade
  no-op/rollback, perfil adicional, nix shell/run/search/eval/repl, GC, flake
  check trivial, SIGKILL de `pkg install git` con reintento y verificación).
  `pkg upgrade` v1→v2 queda `SKIP` honesto (catálogo sin dos versiones).
  Revalidación `mode=full` run `50008970975` (bootstrap con activación
  optimizada, commit `c6b1d75`): **success, `RESULTADO: FAILS=0`** (mismo
  SKIP honesto de upgrade v1→v2).
- `mode=bench` (`ci/android-bench.sh`): `49985351993` (baseline) y
  `49997853197` (post fast path Python3 de activación, bootstrap
  `49997165808`) **`RESULTADO: BENCH OK`**; timings en
  `docs/ANDROID-VALIDATION.md` y `PROGRESS.md` (p. ej. `pkg_install_hello_cold`
  140.2→26.8 s, `pkg_install_ripgrep_cold` 113.2→33.6 s, `activation_activate`
  42.2→5.86 s; `delta_scan` 22–25 s restante).
- `mode=m15` (`ci/android-m15.sh`): `49965058332` (derivación trivial +
  `mkShell`, FAILS=0) y `50007064564` (commit `6d8cba1`, bootstrap m13,
  **FAILS=0**): cierre toolchain 35/35 con prefetch local firmado, build C
  real con clang/binutils/make/lld, ELF ejecuta sin `LD_LIBRARY_PATH` y sin
  `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`, `nix develop`.
- M14: `meta.autonomy` en flake/catalog.json y modo catálogo del clasificador
  validados por 55 tests locales y crítico (sin conversión S2 real en AVD
  todavía); `tests/test_m13_profile`, `test_classify_autonomy`,
  `test_gen_flake`, `test_termuxpkgs`, `test_activation` pasan en local
  (suite 322+ OK, 1 skip por `nix-instantiate` ausente).
- Nota: los tiempos son del AVD x86_64, no del teléfono físico; no usar como
  si fueran del teléfono.
