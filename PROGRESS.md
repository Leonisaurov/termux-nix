# PROGRESS.md

Formato por sesión: objetivo, comandos, salida, fallos, causa raíz,
limitaciones, siguiente paso. Nunca se marca `validado` sin evidencia.

## 2027-01-02 — Sesión 73: cierre RV4-3 (snapshot, migración generacional, rollback, cache privada y runtime real)

### Objetivo

Cerrar RV4-GAP-001/002/003 y cualificar en Termux Runtime un candidato Recipe
v4 privado coherente con Nix revisión 6, catálogo v4 completo firmado, seed
autenticado, cache privada firmada, migración real v1→v4 y rollback.

### Hecho

- **RV4-GAP-001 FIXED**: `scripts/recipe-v4-private-catalog.py` firma
  catálogo/flake/toolchain, construye `snapshot.json` con los 4 componentes
  obligatorios (incluidos `.sig`), calcula el id canónico, lo firma, ata el
  toolchain+seed, genera/firma `candidate-info.json` schema 2 y verifica con
  `snapshot_check()` de `scripts/termux-nix`, `candidate-provenance.py` y
  `recipe-v4-toolchain-seed.py`. `ci/recipe-v4-full-catalog.sh` exige
  `--key-file` y soporta `--nix-parity`. Tests:
  `tests/test_recipe_v4_private_catalog.py`.
- **RV4-GAP-002 FIXED**: `scripts/termux-nix-migrate-profile.py` migra
  elementos planos y canónicos Termux de otra generación, con selección
  explícita (`--package`, `--target-recipe-version`), plan con identidades
  antiguas/objetivo, `verify-source` para planes obsoletos/mutaciones
  competidoras, y subcomandos `verify-source`/`actions`. `termux-nix
  migrate-profile` toma los locks antes de leer perfil/flake/catálogo y admite
  `--plan-out`, `--apply-plan`, `--recover`.
- **RV4-GAP-003 FIXED**: backup/restore de `current`, `catalog.tsv(.sig)`,
  vista estable `termux-flake`, `flake-registry.json`, toolchain manifiesto/seed
  y firmas, `nix.conf`, `activation.current`/`activation.tsv`; nunca se
  sobrescriben snapshots content-addressed. Transacción durable
  `$STATE_DIR/.profile-migrate.tx` con fases y recuperación idempotente.
  Tests en `tests/test_profile_migration.py`.
- **Paridad Nix completa**: `scripts/verify-recipe-v4-full-parity.py` evalúa
  `packages.<system>` y `checks.<system>` con 2 procesos Nix/arquitectura:
  x86_64 3073/3073 coincidentes, aarch64 3078/3078; `.drv` materializados
  verificados; wrappers `vim`/`neovim` validados; reconciliación y motivos
  explícitos conservados; `installabilityClaimed=false`.
  - Run `53233683048` (`recipe-v4-catalog`, head `bee9ccb`) **success**:
    x86_64 `catalogId=d73591eb385f6e12d16d64d1703bdab8d3c6c4555b409763af369d227d2f014a`,
    aarch64 `catalogId=df40ab8729c538077ea03dc32cc2e76955616d5816b7d5ea5b12cf44b93f74da`.
    Inventario: x86_64 3081 stanzas→3073 paquetes, aarch64 3086→3078, 0
    excluidos, 54 hiddenDrvs; `versionViolations=1` (tsduck-plugins),
    `closureConflicts=49`, ciclos 0, `genFlakeSkipped=0`.
- **Bootstrap/cache privada**: `ci/recipe-v4-build-private-candidate.sh` +
  `ci/recipe-v4-build-private-cache.sh` + `.github/workflows/recipe-v4-integrated.yml`.
  `build-bootstrap.sh` exige seed cuando el catálogo es v4, rechaza desajustes
  y crea 108 raíces GC. Cache privada firmada: 142 paquetes de cierre, 285
  narinfos/nar files; x86_64 163 602 165 B, aarch64 157 656 788 B. Bootstrap
  Nix revisión 6 + 113 seeds de perfil + 3 propios; x86_64 sha256
  `97c2a04c43e9b307242c5c2936ea754fbc3bfcfe020d0c8b3c7ece11414dde8a`, aarch64
  `5976ba6a69ab15f06614302a91db2bbfc1cfe360e31f6013fcb3008e2f2b8bc1`.
- **Cualificación integrada final**: run `53241292058` sobre `c178f88`
  **success** (6 jobs):
  - `recipe-v4-integrated` build x86_64/aarch64 success;
  - `Termux Runtime fast (integrated v4 x86_64)` `164881214219`: **52/52
    PASS**;
  - `Termux Runtime fast-selinux-sim` `164881214276`: **52/52 PASS**;
  - `Termux Runtime proot` `164881214310`: **46 PASS / 0 FAIL / 6 SKIP**
    (skips de socket GC no soportado por PRoot);
  - migración real canónica pre-v4 + mixta + rollback: **18/18 PASS** en los
    tres backends x86_64;
  - `MicroVM aarch64 (SELinux enforcing)` `164883848790`: **31 PASS / 0 FAIL
    / 21 SKIP** en modo low-memory (256 MB sin loopback; se omiten solo las
    pruebas de flake/cache que exceden ese presupuesto, cubiertas en fast/
    proot/selinux-sim); `selinux_enforcing_verified=true`, contexto
    `u:r:untrusted_app_27:s0:c1,c256,c512,c768`, Nix revisión 6, GC y 108
    raíces inmutables verificadas.
  - Pruebas reales verificadas: sustitución de `sl` desde cache privada y
    rechazo sin firma; build real de `figlet` v4 desde `.deb` (builder = bash
    inmutable del store); Python 3.14 + pip + yt-dlp; git/ripgrep; Vim y
    Neovim funcionales; `pkg`/`nix profile` interop; reinstalación; GC; segunda
    sesión persistente.
- **Pruebas locales**: batería focalizada de 14 módulos → **Ran 267 tests in
  61.983s, OK** (log en
  `docs/evidence/recipe-v4-rv4-3-2027-01-01/focused-tests.log`).
- **CI auxiliar sobre `c178f88`**: `lint` push `53241292223` **success**;
  `lint` PR `53241296831` **success**; `build` PR `53241296919`
  **success**.

### Fallos y causa raíz durante la iteración

- El primer snapshot v4 de RV4-2 omitía los `.sig`; corregido y verificado con
  los consumidores reales (`snapshot_check`, `candidate-provenance`).
- Los artefactos de Actions v4 excluían ficheros ocultos de `termuxpkgs` en
  las subidas antiguas; añadido `include-hidden-files: true` en los workflows
  privados.
- El perfil de bootstrap incluye el conjunto de referencia
  `scripts/system-seeds.txt` porque las bibliotecas del payload de Nix
  (`libarchive`, `boost`, `libgit2`, `lowdown`, `libc++_shared`,
  `libsqlite3`, etc.) deben estar enlazadas en `$PREFIX/lib`.
- MicroVM fija `-m 256M` y no configura `lo`: el modo `RV4_LOW_MEMORY=1`
  evita la evaluación del flake completo y el servidor HTTP local, registrando
  los 21 SKIP explícitos; las mismas pruebas se ejecutan completas en fast.

### Límites y siguiente paso

- **NPS-006 sigue STAGED**; la limitación Android 16 KiB sigue abierta y no se
  declara elegibilidad de release estable.
- Cache privada: cierre de 142 paquetes; restan 2931 paquetes x86_64 y 2936
  aarch64 fuera de ese cierre (no se reconstruyen miles de paquetes).
- MicroVM ejecuta el subconjunto low-memory; la matriz completa está en
  fast/fast-selinux-sim/proot x86_64.
- No se tocó el teléfono físico ni se publicó nada; `main` y `v0.4.2-m22`
  intactos; PR #14 sigue draft.
- Evidencia completa:
  `docs/evidence/recipe-v4-rv4-3-2027-01-01.md` y
  `docs/evidence/recipe-v4-rv4-3-2027-01-01/`.

## 2026-12-07 — Sesión 1: auditoría, investigación y PoC de build nativo

### Objetivo

Auditar el intento anterior, fijar referencias, seleccionar Nix, y validar la
hipótesis más arriesgada: **¿compila y enlaza Nix para Bionic?**

### Hecho

- Auditoría del repo (commit `d76830e`): se descarta el enfoque glibc +
  `/nix`/proot; se conservan harness y pitfalls. Detalle en `RESEARCH.md` §2.
- Referencias clonadas y fijadas por commit (`RESEARCH.md` §1).
- Nix fijado a 2.36.0 (`docs/adr/0002`).
- Grafo de dependencias inventariado (`DEPENDENCIES.md`): todas las
  dependencias de Nix están en Termux salvo `libblake3`.
- Entorno de laboratorio: `termux-runtime env create nix-port --arch x86_64`
  (Termux Runtime 0.1.0, backend `ns`, rootfs Termux oficial x86_64).
- Instalados en el entorno: clang 21.1.8, make, pkg-config, git, python,
  perl, patch, tar, xz-utils, curl, openssl, libsodium, libsqlite,
  libarchive, libcurl, brotli, zstd, libgit2, nlohmann-json, lowdown,
  toml11, libedit, libgc, boost(+headers), readline, libseccomp, ninja,
  bison, flex, cmake; meson 1.12.1 vía pip.
- BLAKE3 1.8.9 compilado e instalado en el entorno (`libblake3.a` + `.pc`).
- `meson setup` de Nix 2.36.0 con
  `-Dlibstore:store-dir=$PREFIX/nix/store`,
  `-Dlocalstatedir=$PREFIX/nix/var`,
  `-Dlibcmd:readline-flavor=readline`, sandbox seccomp desactivado,
  tests/docs desactivados: **OK** (ver `RESEARCH.md` §5).

### Fallos y causa raíz

1. `-Dstore-dir` rechazado: es opción del subproyecto → `-Dlibstore:store-dir`.
2. `nix/util/cgroup.hh` no encontrado: `host_machine.system()` en Termux es
   `android`, y Nix gatea `subdir('linux')` con `== 'linux'` aunque el código
   usa `#ifdef __linux__`. Parche: tratar `android` como `linux` en esos checks.
3. `sync_file_range`/`SYNC_FILE_RANGE_WRITE` no existen en Bionic. Parche: en
   Android no hacer nada (es solo una optimización; el fsync posterior
   garantiza durabilidad).
4. `libblake3` no existe en Termux: se compiló desde fuente (PORT pendiente de
   receta formal).
5. `editline.pc` no existe en Termux: opción upstream
   `readline-flavor=readline`.

6. `gc/gc_cpp.h` y `gc/gc_allocator.h` no vienen en el paquete `libgc` de
   Termux (interfaz C++ deshabilitada). En el laboratorio se copiaron del
   fuente bdwgc 8.2.12; la receta propia debe habilitar C++.
7. `ChrootDerivationBuilder` sin definir al enlazar: `src/libstore/unix/meson.build`
   gatea `chroot-derivation-builder.cc` con `target_machine.system() == 'linux'`.
   Mismo parche android=linux.

### Resultado del PoC: ÉXITO (nivel 2, Termux Runtime x86_64)

Nix 2.36.0 compiló y enlazó en Bionic (178/178 targets, `Linking target
src/nix/nix`). Pruebas ejecutadas con el binario nativo:

- `nix --version` → `nix (Nix) 2.36.0`.
- `nix-store --init` → DB SQLite creada en `$PREFIX/nix/var/nix/db`.
  Requirió `allow-symlinked-store = true`: en Termux Runtime
  `/data/data/com.termux` es un symlink (en Android real también suele serlo).
- `nix eval --expr '1+1'` → `2`.
- Derivación trivial (`bash` + `$out`): construida en
  `$PREFIX/nix/store/81yzhrfzqvhmys0iyz1id5n1dcdlxphb-poc-hello`.
- `nix profile add/list` → OK; `nix profile rollback` de generación 2 a 1 → OK.
- `nix store gc`: conservó el path rooteado y borró el descartable → OK.
- Export/import de cierre NAR (`nix-store --export` + `--import`) tras GC →
  restaurado y ejecutable → OK.
- Binary cache de fichero: `nix copy --to file://...` → narinfo + NAR;
  `nix key generate-secret`, `nix store sign`, `nix store verify
  --sigs-needed 1` → `VERIFY-OK`. Copia de un cierre con referencias
  (`git`, 8 directas) conserva `References` en el narinfo.
- Sustitución real desde la cache firmada → `SUBSTITUTION-OK`.
- Artefacto corrupto → rechazado (error de descompresión LZMA).
- Build interrumpido con SIGKILL → `nix-store --verify` consistente y
  reconstrucción posterior correcta.
- Importación de `.deb` oficiales al store (`dpkg-deb -x` en el builder):
  `hello` ejecuta desde el store path (`Hello, world!`, resuelve
  `libiconv` vía `$PREFIX/lib`).
- Cierre declarado: `nix-support/termux-deps` con el store path de
  `libiconv`; `nix-store -q --references` lo muestra → OK.

Warning esperado y correcto: `binary cache 'https://cache.nixos.org' is for
Nix stores with prefix '/nix/store', not '<PREFIX>/nix/store'`.

### Suite funcional de Nix (nivel 2)

Con `NIX_CONFIG="filter-syscalls = false"`:

- Lote inicial: `absolute-path-literals`, `add`, `add-scanning`, `eval`,
  `nars`, `export`, `dump-db`, `register-validity`, `signing`, `binary-cache`,
  `gc`, `optimise-store`, `path-info`, `store-info` → PASS.
- `nix-profile` FAIL por el propio test: la línea 78 sobrescribe `NIX_CONFIG`
  y `unset` en 82, perdiendo `filter-syscalls=false`; no es un fallo del port.
- Suite `main` completa: en ejecución al escribir esto.

### Conversión Termux → Nix (prototipo)

- `scripts/termux-apt-to-nix.py` implementado y probado: cierres de `hello`
  (2), `ripgrep` (2) y `git` (14) construidos en el store; `hello` y
  `git` ejecutan desde el store path. `git` tiene 8 referencias directas.
- Dos bugs reales corregidos: epoch `:` en el nombre de derivación y en el
  nombre de `fetchurl`. También se corrigió el filtro de payload y se añadió
  extracción del árbol `control/` (conffiles y scripts) a
  `nix-support/control/`.
- `scripts/termux-link.py`: prototipo de activación S1 (symlinks por archivo,
  detección de colisiones, journal y rollback) probado con `hello` en un
  prefijo falso: 6 enlaces, ejecución, rollback y colisión detectada.
  Conffiles con merge de 3 vías (`--upgrade-from`): si el usuario no modificó
  se actualiza; si modificó se conserva y se escribe `.dpkg-new`; el rollback
  restaura solo si no hubo modificación posterior. Cubierto por tests.
- Tests unitarios: `python3 -m unittest discover -s tests` (14 tests, OK:
  conversor, activación y merge de conffiles).
- Dry-run del catálogo completo aarch64: 3041/3046 entradas resueltas, sin
  ciclos; `valkey` sin resolver (dependencia de `valkey-static`, ausente del
  índice). No es una medida de compatibilidad de build.
- Cierre esencial de Termux (30 semillas `Essential`): 71 paquetes, ~84 MiB
  instalados. Estimación para el bootstrap.
- `scripts/device-validate.sh`: recolección en una ejecución para dispositivo
  real (sistema, SELinux, hardlinks, exec, user namespaces, shebang, estado de
  Nix). Ejecutado en Termux Runtime para comprobar que no rompe; en Android
  real queda pendiente.
- Sonda Android propia (`dev/android-probe`) ejecutada en Droidloom (API 37,
  SELinux deshabilitado): `unshare` de user+mount namespace OK, exec desde
  app data OK con targetSdk 28, hardlink OK solo porque SELinux está
  deshabilitado (no contradice la restricción en dispositivo real).
- Repo reorganizado según ADR-0006: intento glibc movido a
  `legacy/glibc-attempt/`; README nuevo; recetas iniciales en `packages/`
  (`nix`, `libblake3`, `libgc` con C++ habilitado).
- Los 3 parches aplican limpios (`patch -p1 --dry-run`) sobre el tarball
  oficial de Nix 2.36.0; los SHA256 de Nix y BLAKE3 están fijados en las
  recetas.

### Recetas validadas con el motor real de termux-packages

Overlay inyectado en una copia del clon oficial y construido con
`build-package.sh`:

| Receta | Entorno | Resultado |
| --- | --- | --- |
| `libblake3` 1.8.9 | on-device (Termux Runtime x86_64, proot, no-root) | **PASS** (`build of 'libblake3' done`) |
| `libblake3` 1.8.9 | contenedor Docker `ghcr.io/termux/package-builder` x86_64 | **PASS** |
| `libgc` 8.2.12 + C++ | on-device (proot) | **PASS**, instala `gc/gc_cpp.h` y `gc_allocator.h` |
| `libgc` 8.2.12 + C++ | contenedor Docker x86_64 | **PASS** |
| `nix` 2.36.0 | GitHub Actions (contenedor oficial), x86_64 y aarch64 | **PASS**; `.deb` limpio con RUNPATH, instalado y ejecutado en Termux Runtime x86_64 y aarch64 (QEMU) |

Validación de los `.deb` de `nix` descargados de CI:

- `scripts/validate-deb.sh` → PASS en x86_64 y aarch64 (14 ELF cada uno,
  `PT_INTERP=/system/bin/linker64`, sin glibc, LOAD alineado a 16 KiB).
- Instalado en el entorno limpio `recipe-test`: `nix` funciona
  (`--version`, `nix-store --init`, `nix eval`, derivación construida) pero
  **faltaba RUNPATH** hacia `$PREFIX/lib`; se confirmó con
  `LD_LIBRARY_PATH=$PREFIX/lib`. Corregido en la receta añadiendo
  `-Wl,...,-rpath,$TERMUX_PREFIX/lib` a los link args (Meson vacía LDFLAGS).
- El `.deb` aarch64 se instaló en `nix-port-aarch64` y `nix --version` +
  `nix eval` funcionan bajo QEMU (con `LD_LIBRARY_PATH`).
- También faltaba crear `$PREFIX/nix/store` y `$PREFIX/nix/var`: sin ellos Nix
  cae a un chroot store en `~/.local/share/nix/root`. Añadido `postinst`.

Notas del motor: en on-device builds hay que ejecutar con
`LD_PRELOAD=$PREFIX/lib/libtermux-exec.so:...` y con `bash build-package.sh`
(no hay `/bin/bash`); como el entorno de laboratorio corre como root, se usa el
backend `proot`, que presenta uid de app (`u0_a1`). `autoreconf` hizo falta para
`libgc` (`autoconf`, `automake`, `libtool`).

### CI de recetas (GitHub Actions)

Workflow `build.yml` con matriz aarch64/x86_64 sobre el contenedor oficial de
termux-packages. Iteraciones reales:

1. Boost no encontrado en cross build → `BOOST_ROOT`/`BOOST_INCLUDEDIR`/
   `BOOST_LIBRARYDIR` en `termux_step_pre_configure`.
2. toml11 solo publica config de CMake y Meson no usa el CMake del PATH en
   cross build. Un `--cross-file` extra no surtió efecto. Solución: parche
   0005 (pkg-config primero) + `toml11.pc` mínimo generado en pre_configure.
3. `gc/gc_cpp.h` no encontrado: `-i` reinstalaba el libgc oficial sobre el
   nuestro. Se cambió a `-I` (extrae dependencias sin borrar archivos
   existentes del prefijo).
4. `-I` mantuvo los headers de libgc; el build de Nix completó en ambos arch.
5. La validación ELF falló por un bug del propio validador (la línea del
   intérprete no está adyacente a `INTERP`); corregido.
6. El `.deb` no tenía RUNPATH: Meson vacía `LDFLAGS` del toolchain. Se añadió
   `-Wl,...,-rpath,$TERMUX_PREFIX/lib` a los link args.
7. El `.deb` seguía sin RUNPATH por la caché de Actions: `restore-keys`
   restauraba `.termux-build` de una revisión anterior y se reutilizaban
   binarios viejos. Se eliminó `restore-keys`.
8. Un diagnóstico en CI mostró que `bin/nix` y `libnixutil.so` ya salen del
   `install` **sin RUNPATH**: el `-rpath` pasado a Meson no llega al ELF en el
   build cruzado, aunque Meson lo muestre en su configuración. Se sustituyó por
   `patchelf --set-rpath $PREFIX/lib` en `post_make_install` (con fallo duro si
   `bin/nix` queda sin RUNPATH).
9. `patchelf: wrong ELF type`: el bucle tocaba también objetos ET_REL; ahora
   solo procesa ET_DYN/ET_EXEC.
10. El `.deb` resultante contenía Python: Meson lo necesita en configure,
    después del timestamp, y el empaquetado captura todo lo que cambia en el
    prefijo. Se añadió `python` a BUILD_DEPENDS (se instala antes del
    timestamp). El validador además distingue ejecutables reales de
    extensiones `*.so` sin SONAME.
11. `patchelf` fallaba en objetos ET_REL; el bucle ahora solo toca ET_DYN/
    ET_EXEC y falla duro si patchelf falla.
12. Run final `7103431`: **build PASS en x86_64 y aarch64**. El `.deb` quedó
    limpio (4.55 MB / 4.17 MB, 14 ELF) con RUNPATH, validado con
    `--require-rpath`. Instalado en `recipe-test` (x86_64) y
    `nix-port-aarch64` (QEMU): `nix --version`, `nix eval` y derivación
    construida sin `LD_LIBRARY_PATH` → **recipe validada end-to-end**.
    `WORKFLOW build` verde en GitHub Actions.

El lint de GitHub Actions pasa desde el primer fix.

### aarch64

- Entorno `nix-port-aarch64` creado (Termux Runtime, PRoot+QEMU).
- Defecto de Termux Runtime documentado (TR-001): el `libuidshim.so` precargado
  era x86_64 en un guest aarch64; se usó la variante aarch64 del propio runtime
  como workaround de laboratorio, sin modificar el runtime.
- Toolchain y dependencias instaladas bajo QEMU (clang 21.1.8, meson 1.12.1 vía
  pip, BLAKE3 1.8.9 para aarch64).
- `meson setup build-a64` **OK** bajo QEMU con las mismas opciones que x86_64.
- `ninja -C build-a64 -j2` avanzó hasta **99/295** y falló en `libexpr`:
  `gc/gc_cpp.h` no existe en el entorno aarch64 (libgc sin interfaz C++).
- Decisión (instrucción del usuario): **no relanzar builds lentos en local**.
  aarch64 se valida en GitHub Actions con cross-compilación
  (`build.yml`, matriz aarch64). El entorno QEMU queda como laboratorio
  auxiliar documentado, no como vía de validación.

Documentación de relevo: `HANDOFF.md` (para retomar con «prosigue»).

### Decisiones del usuario (2026-12-08)

- Store definitivo: `$PREFIX/nix` (ADR-0003).
- Conversión: S1 base + S2 selectiva (ADR-0007).
- Sandbox: tres modos; prioridad sin sandbox; **modo proot autorizado como
  experimental** (ADR-0005). Nix nunca se ejecuta bajo proot: solo el builder.
- Bootstrap mínimo, con pasos explícitos de cambio de gestor al estilo
  pacman-for-termux (ADR-0009).
- Distribución: CI/Actions construye; el teléfono solo descarga artefactos
  precompilados de la binary cache (ADR-0008).
- GC del evaluador: la mejor opción, es decir Boehm GC real con el overlay
  `libgc` habilitado para C++.

Proot-sandbox: primer PoC manual PASS en Termux Runtime x86_64 (proot
5.1.107.104): un proceso bajo proot con binds a `$PREFIX` y `/system` no ve
`$HOME` y escribe solo en el build dir. No hay read-only real ni aislamiento
de red; el diseño está en `docs/PROOT-SANDBOX.md` y la integración con Nix
queda pendiente.

### Limitaciones

- Todo es Termux Runtime x86_64 sobre Linux, no un dispositivo Android. Las
  conclusiones de compilación Bionic son válidas; las de restricciones de
  kernel/SEAndroid no.
- `unshare(CLONE_NEWUSER|CLONE_NEWNS)` falla con EPERM en el entorno `ns`:
  sandbox de Nix no disponible (pendiente confirmar en Android real).
- aarch64 aún no probado en esta sesión.
- La app Termux solo pone `chmod 0700` a `bin/`, `libexec`, helpers de apt:
  un store dentro del bootstrap no conserva exec por sí solo
  (`BOOTSTRAP-DESIGN.md`).
- **Corrección de plataforma (usuario):** en Termux normal SELinux deniega
  `link(2)` en app data, así que no hay hardlinks. Nix 2.36 solo los usa en
  `optimise-store.cc` (opcional); `auto-optimise-store = false` y
  `nix-store --optimise` no soportado. Ver `docs/ANDROID-CONSTRAINTS.md`.

## Sesión M6: binary cache firmada (generación en CI y validación end-to-end local)

### Objetivo

Avanzar M6 (ADR-0008): que un Termux limpio instale del catálogo desde
nuestra cache firmada sin compilar.

### Hallazgo clave: el store-dir es un setting de runtime

En Nix 2.36 `StoreDirConfig::storeDir` referencia un `StoreDirSetting`
llamado `store`, cuyo valor por defecto sale de `NIX_STORE_DIR`/`NIX_STORE`
o del valor compilado (`src/libstore/store-api.cc`). Verificado en
`recipe-test`:

```
$ nix eval --raw --expr builtins.storeDir
/data/data/com.termux/files/usr/nix/store
$ NIX_STORE_DIR=/data/data/com.termux/files/usr/nix/store-test nix eval --raw --expr builtins.storeDir
/data/data/com.termux/files/usr/nix/store-test
$ NIX_STORE_DIR=... store-test nix-instantiate --expr 'derivation {... "probe" ...}'
/data/data/com.termux/files/usr/nix/store-test/7v5jax9a2p2s9ww17303x10q81d1cri9-probe.drv
```

Consecuencia: **no hace falta recompilar Nix para Ubuntu** (la opción A del
HANDOFF se simplifica a A′). En el runner basta el Nix oficial 2.36.0 con
`NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_LOG_DIR` y
`NIX_CONF_DIR` propios. El `system = $arch-android` de las derivaciones se
acepta con el setting `system`; el payload Termux nunca se ejecuta (solo
`dpkg-deb -x`), así que un runner x86_64 puede generar la cache aarch64.

### Paridad de store paths (Ubuntu oficial ↔ dispositivo)

Ubuntu: contenedor glibc con el tarball oficial
`nix-2.36.0-x86_64-linux` de releases.nixos.org. Dispositivo: `recipe-test`
(Nix 2.36.0 Bionic nativo). Mismo índice `Packages` x86_64 y mismo
`default.nix` del conversor:

| objeto | Ubuntu | recipe-test |
| --- | --- | --- |
| hello drv | `981qm0c9…-termux-hello-2.12.3-1-x86_64.drv` | idéntico |
| hello out | `k6n3wgpc…-termux-hello-2.12.3-1-x86_64` | idéntico |
| libiconv drv | `q9bh61k3…-termux-libiconv-1.19.1-x86_64.drv` | idéntico |

`nix-cache-info` de la cache generada:
`StoreDir: /data/data/com.termux/files/usr/nix/store`.

### Cache y sustitución (real en Termux Runtime x86_64)

`scripts/build-cache.sh` genera la cache firmada con clave ed25519
(`nix key generate-secret`/`convert-secret-to-public`, `nix store sign`,
`nix copy --to file://…`).

- hello: 6 paths; ripgrep+git: 45 paths, 25 MB.
- En `recipe-test`, con `substituters=http://127.0.0.1:8123` y la clave
  pública en `trusted-public-keys`, `nix-build` copia libiconv y hello desde
  la cache: **sin builds**.
- Cierre de ripgrep+git: `copying: 2  building: 0`.
- `nix copy --from file:///host/cache…` exige
  `--option trusted-public-keys`; con ella copia. Sin ella:
  `error: cannot add path … because it lacks a signature by a trusted key`
  (criterio 4: clave desconocida rechazada).
- Sustitución por HTTP con clave no confiable:
  `warning: ignoring substitute … as it's not signed by any of the keys in
  'trusted-public-keys'` y build local.
- NAR corrupto (un byte volteado): `error: Failed to open archive (Lzma
  library error: Corrupted input data)`; no sustituye (criterio 4).
- `file://` es un store confiado (`LocalBinaryCacheStore::isTrustedClient`
  → `Trusted`), por eso la verificación de firmas se probó sirviendo la cache
  por HTTP, que es un store no confiable.

### Entregables

- `scripts/build-cache.sh` (nuevo).
- `.github/workflows/cache.yml` (matriz x86_64/aarch64: tarball oficial
  2.36.0, prefijo Termux falso, índice APT, `build-cache.sh`, artefacto).
- `lint.yml`: `bash -n` + `shellcheck` del script nuevo.
- `actionlint` 1.7.12 sobre los tres workflows y `shellcheck` 0.11.0 sobre el
  script: OK.

### Pendiente / limitaciones

- El workflow `cache` aún no se ha ejecutado en GitHub Actions (no se ha
  empujado); el run verde es el siguiente paso.
- Descargar el artefacto y repetir la sustitución en un entorno limpio;
  aarch64 sigue pendiente en dispositivo real.
- Claves reales en secrets y publicación (solo con autorización).
- `nix profile install` desde la cache no se probó (sí la sustitución con
  `nix-build` y `nix copy`).
- Todo es Termux Runtime x86_64 sobre Linux, no un dispositivo Android.

### Cierre en CI (2026-12-08, UTC)

- Push `d0573eb` a `main`; workflows `lint` y `cache` verdes.
- `cache` run `47983026154`: jobs `cache (aarch64)` y `cache (x86_64)` OK;
  artefactos `cache-aarch64` y `cache-x86_64`.
- Artefacto `cache-x86_64` descargado con `gh run download` y servido por
  HTTP: sustitución en `recipe-test` con la clave pública del manifest →
  `copying: 1  building: 0` para hello. El manifest declara
  `store_dir: /data/data/com.termux/files/usr/nix/store` y el mismo path de
  hello que el dispositivo.
- Droidloom queda disponible para comprobaciones puntuales en dispositivo
  real; el resto sigue en Termux Runtime.

## Sesión M6b: cache firmada consumida en Android real (Droidloom x86_64)

### Objetivo

Consumir la cache firmada desde un Termux real en Android (Droidloom), no
desde Termux Runtime (nivel 4 del testing).

### Cómo se operó

- Droidloom (cell u1000) ya estaba corriendo; `adb devices -l`:
  `10.177.0.2:5555 ... model:Droidloom ...` (x86_64, Android 17, SDK 37,
  `getenforce` no existe: SELinux deshabilitado en este AOSP).
- `run-as` falla (`setegid(AID_PACKAGE_INFO): Operation not permitted`) y
  `adb root` no está disponible (production build). No se puede leer el data
  dir de Termux desde fuera.
- Vía usada: lanzar Termux en un display virtual
  (`cmd virtualdevice create-device`, `create-display <id>`), capturar con
  `screencap -p -d <id de 64 bits>` y teclear con
  `input -d <display> text/keyevent`. El display virtual es necesario porque
  el display 0 es FLAG_SECURE (captura negra).
- Termux no puede escribir en `/sdcard/Android/data/com.termux/files`
  (Permission denied): la salida de los scripts va a logcat
  (`/system/bin/log -t M6`) y se lee con `adb logcat -d -s M6`.

### Instalación de Nix en el dispositivo

Nix no venía instalado (`$PREFIX/nix` ausente). Script en Termux:
`apt update` + `apt install` de las dependencias del .deb + `dpkg -i` de
`libblake3` (overlay construido en el contenedor termux-packages) y del
`nix_2.36.0_x86_64.deb` del run de CI `47975931947`.

Resultado: `nix (Nix) 2.36.0` ejecutándose en Android real.

- Hardlink en `$PREFIX/tmp`: OK (SELinux deshabilitado aquí).
- `unshare -Ur`: falla (`/proc/self/uid_map: Read-only file system`) → el
  sandbox de Nix no está disponible; ya se usa `sandbox = false`.

### Sustitución desde la cache

Cache del artefacto de CI servida por HTTP en el host con
`adb reverse tcp:8127 tcp:8127`:

```
nix-build /data/local/tmp/m6-catalog/default.nix -A hello --no-out-link \
  --option substituters http://127.0.0.1:8127 \
  --option trusted-public-keys "$(cat /data/local/tmp/m6-cache.pub)" \
  --option require-sigs true
```

- Copió `k6n3wgpc…-termux-hello-2.12.3-1-x86_64` y
  `s3llfcmg…-termux-libiconv-1.19.1-x86_64` desde la cache; **sin builds**.
- `nix path-info` OK y `/bin/hello` ejecutado en el dispositivo:
  `Hello, world!`.

### Defecto encontrado y corregido

El `postinst` creaba `${PREFIX}/nix/var` pero no `${PREFIX}/nix/var/nix`, que
es el state dir que Nix comprueba; sin él Nix avisa y usa un chroot store en
`~/.local/share/nix/root`, así que el binario no aparece en la ruta lógica del
store. Reproducido en Droidloom y corregido en `packages/nix/build.sh`
(crea `var/nix` y `var/log/nix`). El .deb corregido sale del `build` de CI.

### Limitaciones

- Droidloom es un emulador Android x86_64 (AOSP), no un teléfono físico;
  SELinux está deshabilitado, así que las restricciones reales de
  SELinux/hardlinks de un Termux de teléfono no se ejercitan aquí.
- Solo x86_64; aarch64 no probado.
- Las pruebas negativas (clave desconocida, NAR corrupto) se validaron en
  Termux Runtime, no se repitieron en Droidloom.

### Cierre del defecto del postinst (Droidloom)

- `build` run `47986769477` **verde** (x86_64 y aarch64) con el postinst
  corregido. El `.deb` nuevo se reinstaló en Droidloom: el postinst instalado
  crea `var/nix` y `var/log/nix`, `nix --version` sigue OK y `nix-build hello`
  devuelve el mismo path.
- Prueba negativa en Droidloom (criterio 4): `nix copy --from http://… \
  --option trusted-public-keys <clave falsa> <output>` →
  `error: cannot add path … because it lacks a signature by a trusted key`.
  Los `.drv` y las fuentes fixed-output (`.deb`) no exigen firma: su path ya
  compromete el hash del contenido; la comprobación de firma protege las
  salidas que se instalan.

## Sesión Pages: guía pública y relevo del bootstrap

- Publicada la guía en GitHub Pages: https://leonisaurov.github.io/termux-nix/
  (`site/index.html`, workflow `pages.yml`, Pages en `build_type=workflow`).
- Verificado: workflows `pages` y `lint` verdes; `curl` devuelve HTTP 200 con
  el mismo contenido que `site/index.html`.
- `HANDOFF.md` actualizado con el siguiente hito (M7: bootstrap mínimo y
  switch de gestor en coexistencia) para retomar con «prosigue»; M6 queda
  cerrado para x86_64 con sus pendientes listados.

## Sesión M7: bootstrap mínimo y switch de gestor en coexistencia

### Objetivo

M7 de `HANDOFF.md`: que un Termux limpio instale el puente Nix, inicialice
store y perfil desde la binary cache firmada, y pueda cambiar `pkg` de APT a
Nix y volver, sin reemplazar `usr/` (ADR-0009, coexistencia).

### Entregables

- `scripts/nix-bootstrap-init`: inicializa `$PREFIX/nix/{store,var}`,
  escribe `$PREFIX/nix/etc/nix.conf` (substituters + trusted-public-keys),
  importa el perfil por la URL de la cache (firma verificada), lo activa con
  `nix-env --set` (o instala paths con `-i`), importa `catalog.tsv`,
  instala `termux-nix` y registra journal/estado. `--rollback` deshace.
  Si el perfil no trae `nix`, importa el de la capa 0 (APT) como store path.
- `scripts/termux-nix`: `status`, `switch --to nix|apt`, `switch --rollback`
  y frontend `pkg` sobre Nix (`install`, `remove`, `upgrade`, `search`,
  `info`, `list-installed`, `files`, `run`, `clean`, `--apt`).
- `scripts/build-cache.sh`: nuevas opciones `--profile`, `--catalog` y
  `--extra-path`; escribe `bootstrap.env`, `catalog.tsv` y el perfil firmado
  dentro de la cache.
- `tests/test_bootstrap_switch.py` (17 tests con `nix`/`nix-env` simulados);
  suite total 33 tests.
- `lint.yml`: `bash -n` + `shellcheck` de los dos scripts nuevos.
- `cache.yml`: genera perfil y catálogo en el artefacto; sube
  `bootstrap.env` y `catalog.tsv`.

### Validación real (nivel 2, Termux Runtime x86_64)

Entorno `recipe-test` (Nix 2.36.0 instalado del `.deb` de CI). Cache generada
dentro del propio Termux con `build-cache.sh` (semillas `bash coreutils
ca-certificates hello`, perfil incluido, clave ed25519 efímera) y servida por
HTTP en `127.0.0.1:8129` desde el host.

Bootstrap sobre un store vacío (`$PREFIX/nix` movido aparte, DB nueva):

```
nix-bootstrap-init: inicializando store en /data/data/com.termux/files/usr/nix/store
nix-bootstrap-init: importando .../6vzr5cljscv9hhzgdvknysxd95i0l791-user-environment desde http://127.0.0.1:8129
copying 51 paths...
nix-bootstrap-init: nix de la capa 0 importado al store: .../aqj6nqymmhy52bm285m0pzbyrc2vn3r6-nix-package
installing 'nix-package'
nix (Nix) 2.36.0
perfil bash: OK
nix-bootstrap-init: bootstrap completado
```

Switch y frontend:

```
$ termux-nix switch --to nix
pkg shim instalado; pkg help        -> "pkg sobre Nix (shim de termux-nix)"
pkg install hello                  -> installing 'termux-hello-2.12.3-1-x86_64'
pkg run hello                      -> Hello, world!
pkg search hello                   -> hello  2.12.3-1  /data/.../k6n3...-termux-hello...
pkg remove hello                   -> uninstalling ...
pkg install hello                  -> reinstalado
pkg --apt --version                -> "Error: Cannot run 'pkg' command as root"
termux-nix switch --rollback        -> pkg vuelve a despachar a APT
termux-nix status                  -> gestor: apt; switch: ninguno (pkg original)
```

No hubo builds durante la importación: los paths vienen de la cache firmada.
`dpkg -l nix` sigue mostrando el paquete de APT intacto tras el switch.

### Validación en Android real x86_64 (Droidloom, nivel 3)

Droidloom (AOSP Android 17, x86_64, cell `u1000`), Termux con Nix 2.36 del
`.deb` de CI. Sin root ni `run-as`: se lanzó Termux en un display virtual
(`cmd virtualdevice create-device M7` → display lógico 4), se escribió con
`input -d 4 text/keyevent` y la salida se leyó de logcat (`log -t M7`). La
cache se sirvió por HTTP desde el host con `adb reverse tcp:8129`.

- `nix-bootstrap-init --cache http://127.0.0.1:8129 ...`: store inicializado,
  perfil importado desde la cache firmada y activado; `nix --version` del
  perfil = `nix (Nix) 2.36.0`, `perfil bash: OK`, `termux-nix` y catálogo
  instalados.
- `pkg install hello` → `pkg run hello` → `Hello, world!`; `pkg remove hello`;
  reinstalación y ejecución otra vez.
- `termux-nix switch --to apt` + `status`: `gestor: apt`,
  `switch: ninguno (pkg original)`, catálogo de 4 paquetes; `dpkg -l nix`
  intacto.
- Resultado del driver: `=== M7 device end fails=0 ===`.

Primera pasada fallida (causa raíz): `nix copy --from file:///data/local/tmp/…`
intenta crear `build-trace-v2` dentro de la cache de origen y Termux no puede
escribir en `/data/local/tmp`. Con la cache por HTTP no se escribe en el
origen y además se validan las firmas de los artefactos.

### Defectos encontrados y causa raíz

1. `build-cache.sh` no fijaba `allow-symlinked-store` ni
   `auto-optimise-store`: el primer `nix-store` en Termux fallaba con
   `the path "/data/data/com.termux" is a symlink; this is not allowed`.
   Corregido en el nix.conf del script.
2. `nix-bootstrap-init` evaluaba `builtins.storeDir` antes de escribir
   `nix.conf`, con `nix-command` deshabilitado. Reordenado: primero config.
3. El catálogo no se podía importar cuando la cache era HTTP (solo se leía del
   directorio local). Añadido `--catalog FILE` y copia de `catalog.tsv` y
   `bootstrap.env` dentro de la cache.
4. Nix cachea los `.narinfo` en `$HOME/.cache/nix/binary-cache-v8.sqlite`:
   tras refirmar una cache, una respuesta vieja puede hacer rechazar firmas
   válidas (`lacks a signature by a trusted key`). En laboratorio se borra esa
   cache; en producto no hace falta si la cache se genera una sola vez con una
   sola clave.
5. Reutilizar `--out-dir` entre ejecuciones mezcla firmas de claves efímeras
   distintas (la cache existente no se sobrescribe). Recomendación: usar un
   `--out-dir` nuevo por generación; queda como guard pendiente.

### Limitaciones

- `bin/nix` del perfil comparte las librerías de `$PREFIX/lib`
  (RUNPATH del `.deb`): no es aún un cierre independiente. Eso es S2, fase
  principal.
- El runtime corre como root: los frontends de APT (`pkg`, `apt-get`) se
  niegan a ejecutarse por su propio chequeo de seguridad. La prueba de
  «APT sigue vivo» es `dpkg -l` y el paquete intacto, no ejecutar apt-get.
- Droidloom es un emulador AOSP x86_64 (nivel 3), no un teléfono físico;
  aarch64 y teléfono físico no se probaron (B1/B12 siguen abiertos).
- El artefacto de CI con perfil de bootstrap aún no se ha generado: el
  workflow ya tiene `--profile --catalog`, pero falta lanzarlo con las
  semillas del perfil mínimo y con `nix` en el perfil, que hoy se resuelve en
  el dispositivo con el puente de la capa 0.
- Release pública no autorizada (ADR-0008): todo esto es laboratorio.

### Siguiente paso

M8: activación S1 por generaciones sobre `$PREFIX` y `pkg` nativo que opere el
perfil del sistema con journal y rollback (ver `HANDOFF.md`).

## Sesión M8 (en curso): activación S1 por generaciones

### Objetivo

Materializar la generación activa del perfil en `$PREFIX` con journal y
rollback, y exponerlo desde `termux-nix`, sin depender de Python en el
dispositivo.

### Entregables

- `scripts/termux-nix-activate` (bash): enlaces al store, conffiles con merge
  de 3 vías por hashes (`--upgrade-from`), política de colisión
  `fail|keep|replace`, journal TSV con backup, `--dry-run`, `--revert` y
  `--rollback`. `--store` separa el store lógico del prefijo de activación
  (staging).
- `termux-nix activate|deactivate` y línea de activación en `status`; el
  bootstrap instala el motor junto a `termux-nix`.
- `tests/test_activation.py`: 12 tests (enlaces, colisiones, conffiles,
  upgrade 3 vías, dry-run, rollback de directorios, journal activo, rechazo
  fuera del store). Suite total: 45 tests.

### Validación (nivel 2 y 3)

`recipe-test` (Termux Runtime x86_64), generación `agyg377b…-user-environment`:

- Activación en prefijo staging + rollback: `restos staging: 0`.
- Activación sobre el prefijo real con `--on-collision keep`:
  `221 colisiones conservadas`; `$PREFIX/bin/hello` → store; `hello` imprime
  `Hello, world!`.
- `termux-nix deactivate`: `hello retirado`, `activación: ninguna`.

Droidloom x86_64 (Android 17), mismo flujo vía driver: `226 entradas`,
`221 colisiones`, `Hello, world!`, `hello-retirado`,
`=== M8 device end fails=0 ===`.

### Decisiones y límites

- Una activación activa a la vez: activar con journal existente exige
  `--revert`. El upgrade Nix→Nix con diff de generaciones queda pendiente;
  `--upgrade-from` está pensado para migrar conffiles de un prefijo de APT.
- `activate` usa `keep` por defecto: en coexistencia solo añade lo que APT no
  tiene y registra el resto como colisión.
- No es atómico por rename de staging (journal + rollback sí); los scripts de
  mantenimiento (`postinst/prerm`, B5) y la activación del prefijo completo
  (fase principal) siguen pendientes.
- `pkg install/remove` todavía no dispara la activación (criterio 3 de M8
  pendiente).

## Sesión M8b: transacción de `pkg` y delta de generaciones

### Objetivo

Que `pkg install/remove/upgrade` actualice el perfil y active la nueva
generación en una sola transacción con rollback conjunto, y que el upgrade
Nix→Nix solo toque el diff entre generaciones.

### Hecho

- `termux-nix-activate`:
  - `--upgrade-from` con journal activo hace un **delta A→B**: deshace lo que
    A puso y B ya no trae (restaura backups de APT si los había), re-enlaza lo
    cambiado y enlaza lo nuevo. El journal delta se consolida al final
    (`J + delta`); el rollback invierte primero el delta (vuelve a A) y luego
    A (vuelve al estado original).
  - Estado por path = **última operación** del journal (`link`, `absent`,
    `file`), no la primera: corrige el caso remove→install encadenado.
  - Auto-rollback: un fallo a mitad revierte lo aplicado (trap `EXIT`), así
    una activación fallida no deja el prefijo a medias.
  - Kinds nuevos de rollback: `unlink`, `relink`, `restore`.
- `termux-nix`: `pkg install/remove/upgrade` guardan la generación previa,
  operan el perfil y activan con delta (`after_profile_change`); si la
  activación falla, `nix-env --rollback` devuelve el perfil y el prefijo
  conserva la activación anterior.
- Tests: 18 del motor (delta, fallo, restore, conffiles, dry-run, rollback) y
  5 de la transacción de `pkg` con perfil falso; suite total 56.

### Validación

`recipe-test` (Termux Runtime x86_64), secuencia remove→install→hello→
remove→install→hello→deactivate:

```
upgrade registrado ... (colisiones conservadas: 221)   x3
Hello, world!
hello retirado
Hello, world!
=== M8 transacción end fails=0 ===
```

Espacio: store 95M; cierre activado 126 store paths reales ≈ 35M.

Droidloom x86_64 (Android 17), mismo driver vía `input` + logcat:

```
M8T: === M8T device end fails=0 ===   (APT intacto, store 94M)
```

### Fallo encontrado y causa raíz

El primer delta encadenado (install tras remove) decía «se conserva (cambió)»
y no re-enlazaba: el delta leía la primera entrada del path en el journal
consolidado (`symlink` de la generación anterior) en vez de la última
(`unlink`). Con el modelo de estado por última operación el ciclo
remove→install→remove→install pasa.

### Límites

- Un `dpkg-new` huérfano del paquete anterior puede quedarse hasta el
  `deactivate` (se limpia al revertir su capa).
- La activación no es atómica por rename: journal + rollback, con ventana
  entre las operaciones.
- Sin `postinst/prerm` todavía (B5) y sin activación del prefijo completo.

### Tramo B5: scripts de mantenimiento por paquete

- El motor ejecuta `nix-support/control/{preinst,postinst,prerm,postrm}` del
  store path del paquete que aporta cada archivo, no del perfil agregado
  (donde los control de todos los paquetes colisionan). Solo se ejecutan los
  paquetes cuyos targets cambian:
  - activación: `preinst` → archivos → `postinst`;
  - rollback: `prerm` → revertir → `postrm`;
  - delta: `prerm(A)` → `preinst(B)` → diff → `postinst(B)` → `postrm(A)`.
- Entorno de los scripts: `PREFIX`, `DPKG_ROOT`, `DPKG_MAINTSCRIPT_PACKAGE`,
  `PATH` con la generación y `$1` = `install`/`configure`/`upgrade`/`remove`.
- `package_dir_of` normaliza el store con `readlink -f`: en Termux Runtime
  `/data/data/com.termux/files/usr` se canonicaliza a `/data/com.termux/...`
  y el paquete no se detectaba (corregido).
- Un `postinst` que falla aborta la activación y el auto-rollback deja el
  prefijo sin restos; en `pkg`, el perfil se revierte con `--rollback`.

Validación con generación sintética (bash real, `PREFIX` real):

- `recipe-test`: `postinst configure` y `prerm remove` en el log; postinst
  que falla → `restos en prefix2: 0`, journal borrado.
- Droidloom: `=== M8M end fails=0 ===`.

### Validación final del tramo en Droidloom (M8T)

Termux en el display principal con `input text` + `keyevent` (el display
virtual no recibe input en esta sesión):
`switch --to nix`, remove/install/hello ×2, `deactivate`:
`=== M8T device end fails=0 ===`, `APT intacto`, store 95M.

## Sesión M8c: modo principal, failsafe y rescate

### Objetivo

Permitir que Nix sustituya a APT en `$PREFIX` (no solo coexistir), con un
mecanismo de rescate si el prefijo queda roto.

### Hecho

- `termux-nix activate --principal`: activa con `--on-collision replace`.
- Failsafe: antes de activar guarda `bin/{sh,bash,login,pkg,apt,apt-get,
  apt-mark,dpkg,dpkg-deb}`, `lib/{libc,libdl,libm,liblog,
  libandroid-support,libtermux-exec}.so` en
  `$PREFIX/nix/var/lib/termux-nix/failsafe/usr-critical.tar` (no se pisa si
  ya existe).
- `termux-nix rescue`: extrae el failsafe sobre el prefijo.
- Salvaguarda: `--principal` exige que la generación traiga el cierre mínimo
  `bin/{env,sh,bash,tar,ls}`; si falta algo se rechaza sin tocar nada.
- Tests: 3 del modo principal + 1 de rechazo (64 en total).

### Fallo encontrado y causa raíz

Se probó `--principal` en `recipe-test` con el cierre actual (bash,
coreutils, ca-certificates, hello): tras la activación faltaban `env`, `tail`
y `wc`, y el runtime ya no podía arrancar comandos. El cierre de 4 paquetes
no es un sistema: sustituir `usr/` con él rompe el prefijo. Recuperado con
`termux-runtime env restore recipe-test m8-start` (el rescue no se pudo
ejecutar porque el propio runtime no arrancaba sin `env`).

### Conclusión

El mecanismo está, pero el modo principal queda bloqueado hasta que exista un
cierre de sistema completo en el store/catálogo (el perfil mínimo no lo es).
La salvaguarda evita repetir el destrozo. Riesgo abierto: un rescue solo
sirve si el prefijo aún puede ejecutar algo; hace falta un canal externo.

## Sesión M8d: correcciones del crítico adversarial

Hallazgos CONFIRMADO del crítico sobre `86dfa9b`/`7254c54`/`a9d3f53`:

- **F1 (delta→restore→fallo)**: el forward de `restore` consumía el backup
  (`mv backup target`) y el rollback exigía que existiera. Ahora el rollback
  de `restore` recrea el backup desde el archivo restaurado (verificado por
  sha) y re-enlaza. Test: A reemplaza un archivo de APT, B lo retira y falla;
  el rollback de A devuelve el archivo de APT.
- **F2 (dry-run)**: `--dry-run` ejecutaba scripts de mantenimiento y escribía
  el journal real, que un upgrade posterior confundía con la capa A. Ahora no
  ejecuta mantenimiento, escribe el plan en `$JOURNAL.dry-run`, lo imprime y
  lo borra al salir; `--revert --dry-run` solo muestra el plan de reversión.
- **F3 (PATH del mantenimiento)**: en rollback no hay generación y en un
  delta el paquete puede ser de A o B. Ahora `PATH=$pkgdir/bin:$PREFIX/bin:
  /system/bin` por paquete.
- **F4 (shebang `env`)**: `#!/usr/bin/env bash` se ejecutaba como
  `env script`, que exige +x. Ahora se resuelve el intérprete real.
- **F5 (efectos del postinst)**: el auto-rollback borraba el journal y
  ocultaba los efectos del script. Ahora conserva `*.failed` y avisa; la
  contención de escrituras sigue pendiente (diseño).
- **F6/F7 (rescue/failsafe)**: el failsafe lleva checksum sha256, `rescue`
  lo verifica (y valida el tar) antes de extraer, y avisa si el respaldo
  quedó obsoleto respecto al prefijo.
- Inciertos corregidos de paso: comparación del store también en forma
  canónica (`in_store`), `BACKUP_DIR` del delta sin colisión por PID.

Validación: `python3 -m unittest discover -s tests` → 71 tests OK;
`shellcheck` OK; en `recipe-test`: dry-run imprime el plan sin log ni journal,
preinst con shebang `env` y modo 644 se ejecuta, postinst que falla conserva
`act2.tsv.failed`.

## Sesión M8e: modo principal de principio a fin en Termux Runtime

Objetivo: sustituir `usr/` con el cierre de sistema de CI y poder revertirlo.

### Fallos encontrados y causa raíz

1. **El motor se quedaba sin sus propias herramientas.** Al activar el cierre
   completo, `bin/ln` (y luego `rm`, `readlink`, `mv`) se reemplazaban a sí
   mismos: el siguiente proceso no arrancaba. Arreglo: `setup_tools` copia las
   herramientas del motor a `$JOURNAL.tools` antes de mutar nada y las pone
   primero en `PATH`; `LD_LIBRARY_PATH=$PREFIX/lib` porque los binarios de
   Termux usan `RUNPATH=$ORIGIN/../lib`.
2. **Ventana no atómica al reemplazar.** `backup_target` movía el original y
   el proceso siguiente (`ln`) ya no podía arrancar sin la lib. Arreglo:
   `backup_copy` (copia) + `ln -sfn` / `mv -fT`: el original nunca desaparece
   antes de que exista el reemplazo. Los backups ahora se restauran con
   `mv -fT` y, si el reemplazo murió a medias, el rollback devuelve el backup.
3. **`bin/pkg` (shim de termux-nix) era sustituido** por el `pkg` de
   termux-tools del cierre. Arreglo: `--protect` en el motor; `termux-nix`
   protege `$PKG_TARGET` en toda activación.
4. **El failsafe no incluía `bin/env`** (el runtime lo necesita para arrancar
   comandos) ni un kit de recuperación. Ahora guarda `env, ls, cat, cp, mv,
   rm, readlink, mkdir, sha256sum, tar` además de los binarios de APT, con
   checksum y manifiesto (hash o destino de enlace) para avisar si quedó
   obsoleto.

### Validación en recipe-test (nivel 2)

Con el cierre de sistema de CI (`profile=system`, 19 seeds) importado y el
perfil por defecto apuntando a `x86hd1...-user-environment`:

- `termux-nix activate --principal` → `rc=0`; `env`, `sh`, `bash`, `ls`,
  `grep`, `sed`, `tar`, `find` funcionan desde el cierre de Nix.
- `rescue` tras borrar `bin/env` → `rc=0`, `env` restaurado.
- `termux-nix deactivate` → `rc=0`, `dpkg -l` 153 `ii`, `bin/sh -> dash`.

### Estado

Modo principal validado en Termux Runtime. Pendiente: Droidloom (nivel 3),
prueba de `pkg install` con el shim protegido y cierre de APT completo.

## Sesión M8f: modo principal validado en Droidloom

Dispositivo: Droidloom x86_64 (Android 17), Termux en un display virtual
(`cmd virtualdevice`), comandos por `input -d <display> text` y resultados por
`logcat -s D8`. Termux APT: 103 paquetes `ii` antes y después.

Ciclo ejecutado con el cierre de sistema de CI (`profile=system`) importado y
el perfil por defecto apuntando a `x86hd1...-user-environment`:

```
activate rc=0
pkg: shim de termux-nix conservado (menciona termux-nix)
ok env / sh / bash / ls / grep / sed / tar (GNU tar 1.35) / find
apt durante Nix principal: 103
pkg install hello rc=0   → hello: Hello, world!
pkg remove hello  rc=0
rescue rc=0              → bin/env restaurado
deactivate rc=0          → apt: 103, sh: dash
=== D8 principal end fails=0 ===
```

Fallos encontrados y corregidos en el camino:

- `nix` desaparecía del perfil al activar el cierre de sistema (nix es nuestro
  port, no un paquete del catálogo de Termux): `nix_tool_path` cae ahora al
  nix del store.
- La generación sustituía `$PREFIX/var` (de procps) tapando la base de dpkg y
  rompiendo `update-alternatives`: `var` se protege en toda activación.
- `nix copy` inicializaba trazas en el directorio de cache: la cache del
  laboratorio necesita ser escribible por el usuario que corre nix (en CI
  corre como root).

## Sesión M8g: cierre de APT en Droidloom y cuelgue del mantenimiento

Dispositivo: Droidloom x86_64, Termux en display virtual, resultados por
`logcat -s D8`. Cierre completo de CI `qmhbc0k9...-user-environment` activo.

### Objetivo

Podar los paquetes de APT ya sustituidos por el cierre y dejar solo
`apt`/`dpkg` (escape hatch) y `nix` (port propio), sin que la reactivación se
cuelgue.

### Cuelgue de la reactivación (causa raíz y arreglo)

Tras `deactivate` + `dpkg -r patch`, la reactivación principal se quedó con
7 s de CPU en ~25 min y se interrumpió con Ctrl-C. El log terminaba en
`termux-exec.postinst: End` y `activación registrada`: el motor había hecho su
trabajo y el cuelgue estaba en el mantenimiento: `run_maint` ejecutaba los
postinst del cierre sin cerrar stdin, así que un postinst que lee de la
terminal espera para siempre en una sesión interactiva.

Arreglo en `scripts/termux-nix-activate`:

- `run_maint` ejecuta los scripts con `< /dev/null` y `timeout 600` cuando hay
  `timeout` (se añadió a las herramientas de `setup_tools`).
- Test nuevo `test_postinst_reading_stdin_does_not_hang`: el motor recibe como
  stdin un pipe abierto que nunca da EOF; la activación debe terminar.

### Comandos y salida

```
python3 -m unittest tests.test_activation -q   → Ran 35 tests ... OK
python3 -m unittest tests.test_bootstrap_switch -q → Ran 29 tests ... OK
bash -n scripts/termux-nix-activate             → OK
shellcheck                                     → no instalado en esta máquina
```

En Droidloom, con el motor ya parcheado:

```
motor: dev-null=14 timeout=1
delta rc=0                     (activate --principal con el journal activo)
deactivate rc=0
dpkg -r <15 paquetes>            → 3 quitados; el resto rc=1 por
                                  dependencias (libacl→attr, fish→bc,
                                  nix→brotli/zstd, apt/dpkg→zstd) o essential
activate rc=0
patch/bc/ed/gawk/less/zstd/xz    → funcionan desde el cierre de Nix
bash=ok ls=ok sh=<store>/bin/sh
```

### Poda forzada e incidencias

- `dpkg --force-depends --force-remove-essential -r` de lo que quedaba quitó
  también `bash`/`sh`/`coreutils`: la reactivación lanzada con el frontend dio
  `activate rc=126` (no hay `sh` en el prefijo) y el sistema quedó sin shell
  nuevo.
- Recuperación: ejecutar el motor directamente con el bash del store
  (`$GEN/bin/bash $PREFIX/nix/bin/termux-nix-activate ...`) → `engine rc=0`,
  prefijo completo otra vez.
- Segunda ronda forzada: `activate rc=0`; dpkg se rompe a mitad (postrm sin
  `sh`) y deja 78 `ri`, 4 `rH`, 3 `rc`.
- Cierre: limpieza de `$PREFIX/var/lib/dpkg/status` (bloques de paquetes que no
  sean `apt`/`dpkg`/`nix`), con copia `status.bak-pre-clean` y restauración si
  `dpkg -l` dejaba de funcionar.

Estado final verificado:

```
dpkg -l → solo apt, dpkg, nix (ii=3); dpkg --audit vacío
apt 2.8.4 / dpkg 1.22.6 funcionan
bash=ok  sh=<store>/bin/sh  patch=GNU patch 2.8.1
termux-nix status → gestor nix, pkg shim verificado, catálogo 99 paquetes
```

### Limitaciones

- Ningún paquete de APT se marca `ii` salvo los 3, pero la base de dpkg se
  limpió por edición directa del status (no por dpkg). Los archivos que esos
  paquetes registraban ya los provee Nix.
- El forzado masivo deja el prefijo sin shell a mitad; usar el bash del store
  para relanzar el motor es el procedimiento de recuperación.
- Falta repetir el ciclo completo en Termux Runtime y probar
  `pkg install/remove` después de la poda.

### Siguiente paso

- Quinta ronda del crítico sobre `2738739`/`484aeb1` y este cambio.
- Repetir poda y verificación en Termux Runtime.
- Probar `pkg install/remove` tras la poda para confirmar el ciclo del gestor
  Nix sin APT.

### Quinta ronda del crítico (modo B) y J1

Un CONFIRMADO de baja severidad, J1: el test
`test_postinst_reading_stdin_does_not_hang` no fallaba sin el arreglo con un
solo paquete, porque el stdin de `run_maint` es la lista del bucle
`run_maint_all` y con una sola entrada `read` ve EOF. Corregido con dos
paquetes: el `postinst` de `pkg1` hace `read` y debe verse `pkg1 leyo: `
vacío y después `postinst pkg2 configure`. Verificado por mutación (motor sin
`< /dev/null` → el test falla: `pkg1 leyo: <store>/pkg2` y pkg2 se salta).
Se añadieron además `env` a `setup_tools` y `--kill-after=30` al timeout.
Los CONFIRMADOS previos (H1, H4, H5, H6) se re-falsificaron contra HEAD y
están corregidos. Inciertos abiertos: `timeout` fuera de `FAILSAFE_LIST`,
contrato de stdin cerrado para postinst que lo consulten, LD_LIBRARY_PATH
global y atomicidad de `ln -sfn`.

### Relink de generaciones y ciclo `pkg` real (M8g ampliada)

Al probar `pkg remove bc` en Droidloom se vio que no retiraba nada: los enlaces
del prefijo apuntaban a la generación anterior y `link_file` los contaba como
colisión (3626 «conservadas»), así que el journal dejaba de ser un inventario
y el delta no podía retirar nada.

Arreglo en `scripts/termux-nix-activate`: si el enlace apunta a otra
generación pero resuelve al mismo archivo final (`readlink -f` igual), se
re-apunta al source actual y se registra como `relink` (no es colisión). Los
enlaces ya correctos también se registran (`symlink`), para que una
reactivación completa mantenga el journal íntegro. Tests nuevos:
`test_stale_link_from_other_generation_is_relinked` y
`test_reactivation_keeps_complete_inventory`; verificado por mutación
(sin el caso relink el motor muere con «colisión» y el test falla).

En Droidloom, con el perfil fijado al cierre (`nix-env --set`) y
`activation.current` coherente:

```
journal completo: 3634 líneas
pkg remove bc rc=0   → bc ausente del prefijo
pkg install bc rc=0  → bc 1.08.2
bash=ok  sh=<store>/sh  patch=GNU patch 2.8.1  apt-ii=3
```

Incidencia: escribir `activation.current` a mano sin mover el perfil a la
misma generación hace que el chequeo de coherencia aborte el cambio de `pkg`
(con razón). El perfil y `activation.current` deben fijarse juntos.

Suite: 66 tests OK.

## Sesión M8h: cierre completo y ciclo del gestor en Termux Runtime

Entorno `recipe-test` (x86_64, backend ns; el runtime ejecuta como root).
Importado el artefacto `system-cache-full` con `nix copy --from file://` y
`nix-env --set` al perfil `qmhbc0k9...`; después
`termux-nix activate --principal`.

```
apt antes: 153
copy rc=0  set rc=0
activate → "activación registrada" (colisiones conservadas: 3)
           aviso benigno: termux-exec.postinst sin getprop de Android
pkg remove bc → "Error: Cannot run 'pkg' command as root"
           (el $PREFIX/bin/pkg del entorno es el de APT; el runtime es root)
termux-nix pkg remove bc   rc=0 → bin/bc vuelve a ser el ELF de APT
           (el delta restaura el backup: correcto, APT aún lo posee)
termux-nix pkg install bc  rc=0 → bc 1.08.2 desde el cierre
sistema: bash=ok sh=sh apt-ii=153
```

Notas: el `pkg` de APT no corre como root; en el laboratorio se usa el
frontend Nix directo. La poda de APT se validó en Droidloom (M8g); en Runtime
queda pendiente si se quiere paridad total del laboratorio.

### Sexta ronda del crítico: K1, K2 y separación inventario/rollback

Dos CONFIRMADOS sobre el cambio de relink:

- K1: un `relink` registrado por `link_file` guardaba `backup=-` y el rollback
  hacía `ln -sfn "$backup"`, dejando un enlace colgante a `-`.
- K2: un enlace roto del store (generación recolectada) se trataba como
  colisión; con `keep` (el modo de `pkg`) el archivo nunca se instalaba.

Además el crítico señaló el diseño de fondo: el journal no puede ser a la vez
log de rollback e inventario. Arreglo:

- `link_file` guarda el destino anterior en los `relink` (K1) y reconoce como
  propios los enlaces rotos bajo el store, re-apuntándolos también con `keep`
  (K2).
- Nuevo tipo `present` para enlaces que ya existían: el delta lo trata como
  estado `link` y el rollback no lo toca (solo se deshace lo aplicado).
- `apply_delta` parsea `present`; `rollback_file` lo ignora.

Tests: 69 OK, y verificado por mutación (quitando el backup del relink,
convirtiendo `present` en `symlink` o desactivando la rama del enlace roto,
los tres tests nuevos fallan).

## Sesión M8i: poda de APT en Termux Runtime y lecciones del deactivate

Entorno `recipe-test` (x86_64, ns, root). Snapshot `m8h-pre-prune` tomado antes
de tocar nada.

### Intento 1 (fallido) y causa raíz

`termux-nix deactivate` con el journal de M8h (escrito por el motor anterior)
salió `rc=127` y dejó el prefijo sin herramientas (`ln`, `mkdir`, `ls`... no
existen). Causa: ese journal registraba como `symlink` (creados por esta
activación) hasta los enlaces preexistentes, así que el rollback retiró la
capa Nix entera. Es el riesgo que el crítico marcó como incierto y que el
tipo `present` (546baa1) corrige hacia adelante. Se restauró el snapshot
`m8h-pre-prune` con `termux env restore`.

### Intento 2 (éxito)

Sin `deactivate`: se aparta el journal viejo (el prefijo sigue enlazado a
Nix), se limpia el registro de dpkg (solo `apt`, `dpkg`, `nix`, con
`status.bak-pre-clean`) y se hace una activación completa con el motor nuevo.

```
apt antes: 153
status: ii=3 audit=[]
set rc=0 perfil=qmhbc0k9...
activate rc=0
journal nuevo: 3634 líneas relink=3622 collision=3
bash=ok patch=GNU patch 2.8.1
apt/dpkg/nix registrados; herramientas del cierre presentes
```

Ciclo del gestor después de la poda (`termux-nix pkg remove/install bc`):
rc=0 y bc vuelve desde una generación del cierre
(`qxlbh48...-user-environment/bin/bc`, bc 1.08.2), con `apt-ii=3`.

### Incidencia: huérfanos restaurados

Un `remove bc` anterior había restaurado 7 archivos de APT (bin/bc, dc, man,
info, doc) que dpkg ya no conocía: el delta los devolvía desde
`activation.backup`. Se borraron los huérfanos y se re-instaló bc desde el
cierre. `apply_delta` solo restaura backups de entradas `replaced` (archivos
de APT), no de `relink`, así que no hay resurrección desde generaciones Nix.

### Limitación conocida

`pkg install` de un paquete ya presente en el perfil no activa nada si la
generación no cambia; si faltara un archivo, install no lo repara.

### Estado

Runtime y Droidloom con el mismo objetivo cumplido: APT reducido a
`apt`/`dpkg`/`nix`, sistema desde Nix, ciclo del gestor funcionando.
Suite: 70 tests OK.

## Sesión M8j: Releases

Objetivo: que lo publicado sea coherente y la alternativa Nix quede lista
para consumirse.

- Primer Release publicado: `v0.1.0-m8` con `cache-x86_64.tar.gz` (69 MB,
  cierre de sistema `qmhbc0k9...`, catálogo, `bootstrap.env`, `public.key` y
  `manifest.json`). Es el mismo artefacto validado en Termux Runtime y
  Droidloom.
- `cache.yml`: input opcional `release_tag` y job `release` (contents: write)
  que empaqueta cada artefacto por arquitectura y crea o actualiza el Release
  con `gh`. Si existe el secret `TERMUX_CACHE_SECRET_KEY` se firma con clave
  estable; si no, la clave es efímera del run y va incluida.
- Probado de punta a punta: dispatch con `profile=system` y
  `release_tag=ci-release-test` (run `48190005204`): `release: success` y el
  Release de prueba contenía `cache-x86_64.tar.gz` (71.595.504 B) y
  `cache-aarch64.tar.gz` (68.180.245 B). Release de prueba borrado después.

## Sesión M9a: bootstrap independiente usr-n y conversión del catálogo por lotes

Objetivo: avanzar hacia el producto principal (prefijo Nix propio, sin APT ni
DPKG) y hacia la conversión del catálogo completo, en ese orden de riesgo.

### termux-nix-bootstrap (nuevo)

`scripts/termux-nix-bootstrap` prepara un prefijo nuevo `$PREFIX-n` desde un
artefacto (tar.gz) y lo intercambia con `$PREFIX` conservando el anterior en
`$PREFIX-n`:

- `prepare --artifact FILE|URL [--sha256 HEX] [--dest DIR]`: descarga,
  verifica sha256, extrae con `tar -xp` (modos y symlinks) y valida la
  estructura (bash, pkg, nix, DB, perfil, nix.conf) y que ningún enlace apunte
  al prefijo temporal.
- `install [--swap] [--yes]`: intercambio atómico con
  `renameat2(RENAME_EXCHANGE)`; verifica bash, nix y pkg del prefijo nuevo y
  revierte si falla. Escribe journal y `rescue-swap` dentro del prefijo nuevo.
- `rollback` y `status`.
- Integrado como `termux-nix bootstrap` y copiado por `nix-bootstrap-init`.

Fallos encontrados y causa raíz:

1. `ctypes.CDLL(None).renameat2` → `undefined symbol: renameat2`: Bionic no
   exporta el wrapper. Se invoca por `syscall(2)` con el número por
   arquitectura (x86_64 316, aarch64 276, arm 382, i686 353) y hay fallback a
   doble `mv` con reversión.
2. El journal se escribía en `$PREFIX` antes del swap, así que tras el
   intercambio quedaba en el prefijo viejo. Ahora se escribe en `$DEST` y
   pasa a `$PREFIX` con el swap (`JOURNAL_ROOT`).

Validación en Termux Runtime x86_64 (`recipe-test`, backend ns): se preparó
`usr-n` como copia del prefijo podando APT/DPKG y con `bin/pkg` nativo;
`install --swap` intercambió, `bash`, `nix` y `pkg help` del prefijo nuevo
funcionaron y `apt`/`dpkg` desaparecieron del PATH; `rollback` devolvió APT;
un segundo swap y el ciclo `pkg install/run/remove bc` funcionaron sin APT
(`bc 1.08.2` ejecutado desde el cierre). El snapshot `m8-pre-usrn` se restauró
después. Tests: `tests/test_bootstrap_prefix.py` (7, incluye swap y rollback
reales en un prefijo temporal del host).

Limitaciones: el bootstrap distribuible (generador en CI que empaquete
store+árbol activado desde la cache firmada) aún no existe; la verificación de
firmas del store se hace tras el swap (`nix store verify`), no antes de
extraer; el exchange depende de python3 (si no está, doble mv).

### Catálogo completo por lotes

`scripts/build-catalog.sh` (nuevo): convierte el catálogo completo
(`termux-apt-to-nix.py --all`, 3049 paquetes x86_64) en lotes reanudables:

- checkpoint `catalog-done.tsv` (nombre, store path, arch) y
  `catalog-failed.tsv` para no bloquearse con un paquete roto (`--keep-going`,
  `--retry-failed`);
- `--cache-url` sustituye dependencias ya publicadas y evita re-firmar
  narinfos existentes; la cache local se deduplica contra la remota;
- `--offset` para muestrear un lote representativo; `--dry-run` sin Nix.

`.github/workflows/catalog.yml` (nuevo): reanuda checkpoint/cache del
Release, construye N lotes y publica cache+checkpoint+claves acumuladas.
Sin trigger push: cada lote consume horas de runner.

Primer lote en CI (workflow_dispatch, 5 paquetes, offset 1500, Release de
prueba `catalog-cache-test`, run `48199850947`): **falló**. Dos causas raíz:

1. `nix-instantiate -A <nombre>` rompe con nombres que llevan punto
   (`aspnetcore-runtime-10.0` se interpreta como selección anidada). Se
   selecciona con `builtins.getAttr` desde una lista literal.
2. `neovim-nightly 0.13.0~dev-...`: Nix rechaza `~` (y `:`) en nombres de
   store path, tanto en el `name` del `fetchurl` del .deb como en el de la
   derivación. El converter sanea la versión en ambos.

Además, instanciar TODO el pendiente tardó 38 minutos antes de fallar; ahora
solo se instancia el lote. Ambos arreglos verificados con el Nix real del
laboratorio (neovim-nightly y aspnetcore-runtime-10.0 instancian).

Segundo lote en CI (10 paquetes, offset 1500, run `48206900054`): **verde** en
1m17s. Publicó `catalog-cache-x86_64-4.tar.gz` (19,5 MB: 36 narinfos + NARs +
`nix-cache-info`), `catalog-done-x86_64.tsv` (10 paquetes) y
`trusted-public-keys.txt` en el Release de prueba. El flujo `cache` del mismo
push también quedó verde con el converter nuevo.

Consumo verificado en Termux Runtime x86_64: extraída la cache, `nix store
verify --all --sigs-needed 1` y sustitución real de
`7bfbh...-termux-libsearpc-1_3.3.0-x86_64` con
`nix-store --realise --option substituters file://... --option require-sigs
true --option trusted-public-keys <clave del lote>` (el path se materializó en
el store). Es la prueba de que un dispositivo puede sustituir de la cache
publicada.

Tercer lote (producción, 100 paquetes × 2 lotes, Release `catalog-cache`, run
`48207541354`): **verde**. Publicó `catalog-cache-x86_64-5.tar.gz` y un
checkpoint con 200 paquetes. Defecto corregido: `trusted-public-keys.txt` se
concatenaba sin salto final y dos claves quedaban pegadas
(`...=termux-catalog...`); ahora cada clave va en su línea y se re-subió el
archivo corregido al Release.

Lotes de producción encadenados (runs `48209611479`, `48212070093`,
`48214910121`, `48220231415`, `48222247834`, `48224218021`, `48228832923`,
`48233509282`, `48237048591`, todos verdes): **catálogo `main` x86_64
completo: 3049/3049 paquetes** convertidos, firmados y publicados en el
Release `catalog-cache` (10 tars de cache), sin paquetes fallidos. Cada lote
reanuda del checkpoint anterior y solo publica sus paths nuevos.

Catálogo aarch64: EN CURSO con la misma infraestructura.

## Sesión M9b: auditoría independiente de la cache y reconstrucción

Un subagente QA auditó el Release de producción `catalog-cache` (3049 en el
checkpoint, 10 tars). **Defecto grave**: ningún tar contenía narinfo ni NAR;
solo `nix-cache-info`, `catalog-done-x86_64.tsv`, claves, `public.key` y
`batch.env`. La verificación `nix store verify --all` de cada run pasaba
trivialmente porque la cache no tenía paths que verificar.

Causa raíz: al reanudar, `catalog.yml` pasa `--cache-url "$OUT/cache"`, el
mismo directorio que la cache de salida de `build-catalog.sh`. La
deduplicación consultaba la cache remota en vivo y borraba justo los narinfos
y NARs recién copiados; el checkpoint, que no depende de la cache, seguía
avanzando.

Arreglo: se toma una foto de los narinfos remotos (`remote-snapshot.txt`)
antes de construir y `cache_has` consulta la foto cuando la cache es local.
Guarda adicional: el run falla si un output del lote no tiene su narinfo en la
cache final.

Limpieza: se borraron del Release los 10 tars vacíos y el checkpoint inválido
(copia en `build/catalog-done-x86_64.tsv.invalid-20261209`), y se normalizó
`trusted-public-keys.txt` a una clave por línea (2 claves). El catálogo x86_64
se reconvierte desde cero; el run de aarch64 en curso se canceló.

Validación del arreglo en `catalog-cache-test` (5 paquetes, offset 2600, run
`48241534271`): PENDIENTE DE RESULTADO.

### Resolución de M9b (tres defectos)

1. Deduplicación contra la propia cache de salida: cuando `--cache-url`
   resuelve al mismo directorio que la cache del run, se omite la
   deduplicación (se publica entera). Además, la foto de narinfos remotos
   evita borrar lo copiado en la misma invocación.
2. Verificación de firmas: `nix store verify --all` contra claves históricas
   fallaba con claves efímeras de otros runs (`is untrusted`); ahora cada run
   verifica solo los paths que firma, con su clave. El archivo acumulado de
   claves se sigue publicando para los consumidores.
3. Límite de GitHub Release (2 GiB por asset): un lote de 300 paquetes pesaba
   3,69 GB y la subida falló con `size must be less than 2147483648`. El
   workflow trocea a 1900 MiB (`.part-NN`) y la reanudación concatena las
   partes antes de extraer.

Runs verdes tras los arreglos: `48246315876` (tar de 1,83 GB con 400
paquetes), `48254686769` (2 partes, checkpoint 700), `48259990401`. La
reconstrucción del catálogo x86_64 sigue encadenada.

Límite conocido: la reanudación descarga toda la cache acumulada; con ~30 GB
de cache final no cabrá en el disco del runner. La vía siguiente es publicar
narinfos planos por HTTP (URL absoluta del NAR en el narinfo) para que Nix
descargue solo lo necesario.

### Cierre de la reconstrucción x86_64 (M9c)

Defectos que aparecieron al encadenar lotes, con su arreglo:

- Un lote de 300 paquetes pesa 3,69 GB y GitHub rechaza assets >= 2 GiB
  (`size must be less than 2147483648`): el workflow trocea a 1900 MiB
  (`.part-NN`) y la reanudación concatena las partes.
- La reanudación descargando toda la cache agotó el disco del runner
  (`No space left on device`) incluso liberando espacio. Se añadió el input
  `download_cache` (default false): el checkpoint `done.tsv` evita repetir y
  re-publicar; los outputs del lote se publican siempre. `new_paths` excluye
  los hashes ya registrados salvo los del lote.

Estado: **catálogo main x86_64 completo, 3056/3056** (el índice creció de
3049 a 3056 durante el día; los nuevos entran como lotes nuevos). Último run
de cierre verde con «nada pendiente». Aarch64: EN CURSO.

## Sesión M9d: cadena de confianza (clave de producción)

El segundo QA (muestra de tars 19/27/40) confirmó integridad de contenido
(718/1806 narinfos con su NAR, FileSize correcto, `nix store verify
--no-trust` OK, git y openssl ejecutan tras sustitución permisiva) pero la
cadena de confianza estaba rota: cada lote se firmó con una clave efímera
distinta y `trusted-public-keys.txt` no contenía ninguna de ellas, así que
con `require-sigs true` todo path era untrusted. Causa de fondo: claves
efímeras por invocación en vez de una clave de producción persistente.

Hecho:

- Clave de producción ed25519 generada (`termux-catalog`), pública en
  `keys/cache-public.key`. La secreta está en el secret del repo
  `TERMUX_CACHE_SECRET_KEY` y en `~/.config/termux-nix/cache-secret.key`
  (0600, fuera del repo).
- Re-firma sin materializar el store, verificada: en recipe-test,
  `nix store sign --store file://.../cache --all --key-file <secreta>` y
  `nix store verify --all --sigs-needed 1 --trusted-public-keys
  "$(cat keys/cache-public.key)"` → `VERIFY-PROD-OK`.

Pendiente: re-firmar la cache publicada (30 tars, se hace tar a tar en CI con
el mismo comando: descargar, extraer, firmar, re-empaquetar, re-subir con
--clobber) y el bootstrap de `v0.1.0-m8`. Los runs nuevos ya usan el secret
estable.

## Sesión M9e: checkpoint por huella, cache HTTP plana y bootstrap en CI

Objetivo: cerrar los tres huecos que impedían un producto distribuible (el
checkpoint solo miraba nombres, la cache publicada era un tar sin narinfo
individual y el bootstrap no se generaba en CI) sin repetir lo ya hecho.

### Checkpoint incremental por huella

`scripts/catalog-checkpoint.py` (nuevo) sustituye la selección por nombre:

- Entrada v2: `nombre, output, arch, versión, sha256 del .deb, revisión del
  conversor, store paths de dependencias`.
- Un paquete está pendiente si no tiene entrada, cambió su versión o el
  SHA256 de origen, cambió la revisión del conversor o el store-dir, o cambió
  el store path de una dependencia (propagado transitivamente por punto fijo,
  porque el path input-addressed del dependiente cambia).
- Las entradas antiguas de 3 columnas se comparan por el nombre completo del
  store path (`termux-<name>-<version>-<arch|all>`) y se rellenan al
  reconstruirse; no se fuerzan 3056 reconstrucciones solo por migrar el
  formato. `--strict-legacy` las marca pendientes si se quiere.
- `catalog-state-<arch>.json` guarda store-dir, revisión del conversor y
  sha256 del índice APT.

Verificado en local con el índice real: el x86_64 pasó de 1317 falsos
pendientes (entrada legacy mal parseada) a 69 reales: 65 actualizaciones de
versión del índice (curl 8.23→8.24, codex 0.174→0.175...) y 4 dependientes.
Tests: `tests/test_catalog_checkpoint.py` (11) + los 11 de build-catalog.

### Binary cache HTTP plana

`scripts/cache-index.py` + `scripts/publish-cache.sh` + `publish.yml`:

- Verifica cada NAR (`FileHash`/`FileSize` y `NarHash`/`NarSize`) antes de
  publicarlo; corrige el orden de bytes de la base32 de Nix (un vector real
  de narinfo lo cubre en tests).
- Reescribe `URL:` a una URL absoluta del NAR (Nix la respeta:
  `parseURLRelative`); el narinfo sigue firmado porque la URL no está en la
  huella.
- Deduplica por `FileHash` y reparte NAR en shards de 900 assets de Releases.
- Estado reanudable `cache-publish-state-<arch>.json`; un tar procesado no se
  repite y una subida cortada se reanuda leyendo los assets del Release.
- `narinfo-index-<arch>.tar.gz` acumulado + `nix-cache-info` + `catalog.tsv` +
  `manifest.json` se publican en el Release del catálogo; Pages despliega el
  índice (`build-pages-tree.sh`; `pages.yml` también lo incluye para no
  borrarlo al desplegar el sitio).
- Al completar el último tar se cruzan el checkpoint entero y las
  referencias del índice: ningún paquete convertido sin narinfo y ninguna
  referencia colgando.

Primer lote publicado (tar x86_64-19): 718 narinfos firmados con la clave de
producción y 718 NAR subidos. El job de verificación del workflow consultó el
narinfo por HTTPS (`nix path-info --store https://.../cache/x86_64`) y
materializó un path con su cierre completo con `require-sigs true` y la clave
de producción, sin cache local. El chequeo final de conteo falló por contar
`.links` del store (corregido); la sustitución en sí quedó demostrada en el
log. Aarch64 publicó su primer shard en paralelo.

### pkg real

`scripts/termux-nix`:

- `pkg update` descarga `catalog.tsv` del substituter y lo reemplaza
  atómicamente (guarda `.bak`).
- `pkg upgrade` compara cada paquete instalado con el catálogo y, si hay
  versión nueva, construye un entorno nuevo y lo fija con `nix-env --set`
  (una generación, una activación) en vez de `nix-env -u '*'`, que no hacía
  nada útil sobre paths.
- `pkg reinstall` regenera el entorno con el path del catálogo.
- `pkg rollback` vuelve la generación anterior y la activa por delta.
- `pkg files` lista los archivos del store del paquete instalado (no un
  `find` sobre el perfil).
- Concurrencia: cerrojo por directorio en `$PREFIX/nix/var/lib/termux-nix/lock`.
- Probado `pkg update` en Termux Runtime x86_64 contra Pages: 3056 paquetes.

### Bootstrap independiente en CI

`scripts/build-bootstrap.sh` + `bootstrap.yml`:

- Ensambla el prefijo final directamente en
  `/data/data/com.termux/files/usr` del runner: realiza el cierre de
  `system-seeds.txt` desde la cache plana, mete el `.deb` de Nix y libblake3
  como store paths, crea el perfil por defecto, activa el árbol con el motor
  real, escribe `nix.conf` (substituters, clave, require-sigs, ssl-cert-file),
  el catálogo y `bin/pkg`, crea el failsafe y empaqueta.
- `build.yml` publica los `.deb` de nix/libgc/libblake3 en el Release
  `nix-debs` para que el bootstrap no dependa de artefactos efímeros.
- El artefacto se instala con `termux-nix bootstrap prepare/install --swap`
  (mecanismo usr-n ya validado); `dev/bootstrap-e2e.sh` hace el ciclo completo
  en Termux Runtime.

### Consumo real de la cache plana

- `pkg update` en Termux Runtime x86_64 (`recipe-test`) contra Pages: descargó
  `catalog.tsv` (3056 paquetes) y lo reemplazó; `pkg search`, `pkg info`,
  `pkg files` y `pkg list-installed` funcionaron sobre el prefijo real.
- Verificación de sustitución en CI: con un store lógico limpio y
  `require-sigs true`, el job consultó el narinfo por HTTPS y materializó
  `termux-resolv-conf` desde `https://leonisaurov.github.io/termux-nix/cache/x86_64`,
  con el NAR descargado de su asset de Release (URL absoluta en el narinfo).
  El chequeo de conteo falló por contar `.links` del store; se corrigió el
  filtro (solo paths `<hash>-*`).

### Límite de la API de GitHub

Con varios workflows concurrentes, el `GITHUB_TOKEN` agotó su límite por hora:

```
HTTP 403: API rate limit exceeded for installation.
request ID 8930:45056:B03F9:1F2A53:6B19EDE4, 2026-12-10 00:10:13 UTC
```

El `release` del catálogo falló al subir y `publish` no pudo resolver el
Release durante minutos ("release not found"). Mitigaciones implementadas:
reanudación por estado y por lista de assets, descarga independiente de cada
asset con reintentos, espera al reset del límite antes de publicar, y subida
de NAR en paralelo por la API de uploads. Aun así el catálogo completo de NAR
individuales requiere varias horas de CI repartidas (BLOCKERS B13/B14).

### Sustitución desde la cache plana con el Nix real de Termux (Bionic)

En el entorno `recipe-test` (x86_64, backend ns), usando el Nix del `.deb` del
producto y el store real del entorno:

```
path = .../8gpi8d054qzzsw4m3zzi5rn8wvvl49ki-termux-7zip-26.06-x86_64
this path will be fetched (1.6 MiB download, 9.4 MiB unpacked)
copying path ... from 'https://leonisaurov.github.io/termux-nix/cache/x86_64'...
antes=124 despues=125 nuevos=1 cierre=1
```

Y con un cierre de 33 paths (`termux-build-essential`):

```
antes=125 despues=134 nuevos=9 cierre=33
```

Es decir: el Nix de Termux consulta el narinfo por HTTPS, acepta la firma de
producción con `require-sigs = true` y descarga solo los NAR del cierre que
faltaban (9 de 33; los otros 24 ya estaban). No se descargó el catálogo
completo. Es la validación en la plataforma objetivo (Bionic) del repositorio
remoto, no solo en el runner glibc.

### Bootstrap independiente generado en CI

`scripts/build-bootstrap.sh` + `bootstrap.yml`:

- Ensambla el prefijo en su ruta final del runner
  (`/data/data/com.termux/files/usr`): realiza el cierre de `system-seeds.txt`
  desde la cache plana (sustituyendo lo publicado y construyendo desde el
  `.deb` lo que falte), añade los payloads de `nix` y `libblake3` como store
  paths, crea el perfil por defecto, activa el árbol con el motor real
  (`--skip-maint`: los scripts de mantenimiento corren en el dispositivo en la
  primera operación de pkg), escribe `nix.conf` en `nix/etc` y `etc/nix`
  (substituters, clave, `require-sigs`, `ssl-cert-file`), el catálogo y
  `bin/pkg`, crea el failsafe y empaqueta con `--hard-dereference`.
- Gate de bibliotecas: antes de empaquetar se comprueban los `DT_NEEDED` de
  todo el payload de Nix contra el árbol activado (con la lista blanca de
  bibliotecas del sistema Android). Un cierre de semillas incompleto falla con
  la lista exacta de librerías, no genera un bootstrap roto.
- Runs verdes: `48467824564` (x86_64, primer artefacto de sistema completo) y
  `48472458116` (aarch64). Tamaño 93-106 MB (con `python` incluido).

E2E `dev/bootstrap-e2e.sh` en Termux Runtime x86_64:

- `prepare` con sha256, swap atómico, `bash`/`nix --version`/`pkg help` del
  prefijo nuevo, sin `apt-get`, perfil y DB del store, `nix.conf` con
  `require-sigs`/clave/substituters.
- `pkg update`, `install 7zip` (paquete fuera del bootstrap, desde la cache
  plana), `list-installed`, `run`, `files`, `info`, `search`, `reinstall`
  (generación nueva), `rollback`, `upgrade`, `remove`, `clean` y rollback final
  del bootstrap al prefijo APT.
- El intercambio usa `renameat2` (python3); el fallback de doble `mv` no es
  fiable en Termux Runtime porque `/system` vive dentro del prefijo (TR-007,
  documentado). En Android real `/system` es independiente.

### Causa raíz de los miles de NAR «sin asset»: nombre hex vs base32

La auditoría final reportó 2926 (x86_64) y 986 (aarch64) NAR referenciados
sin asset. Diagnóstico completo (cross-check de cada narinfo contra el
inventario paginado de Releases, nombre y FileSize):

- Los assets existían **todos** (3252/3252 y 1540/1540 tras el arreglo), con
  el FileSize correcto.
- El fallo era de nombre: cache-index.py escribía la URL con el FileHash en
  hexadecimal, pero los assets subidos llevan el nombre base32 de Nix (el
  nombre del fichero en la cache). Desde el shard 3 (cuando se dejó de copiar
  el NAR a un directorio intermedio con nombre hex) ninguna URL resolvía.
- Arreglo: `cache-index.py` usa el basename real del NAR en la cache;
  `scripts/rewrite-index-urls.py` reescribe las URLs de los índices ya
  publicados derivando el nombre base32 del FileHash (la URL no está en la
  huella firmada). No hubo que re-subir ningún NAR.
- Verificado tras el arreglo: cruce nombre+FileSize limpio en ambas
  arquitecturas, auditoría final de publish en verde con despliegue de
  Pages, e instalación real por HTTPS (`flex`, `libcurl`) con el Nix de
  Termux (Bionic) y `require-sigs=true` contra el índice desplegado.
- Dos fallos colaterales corregidos en la misma pasada:
  (a) un run sin tars nuevos subía `catalog.tsv` vacío (HTTP 400) — ahora se
  reutiliza el del índice previo y se reintenta la subida final;
  (b) un run muerto a mitad de la subida del índice lo dejaba ausente y los
  siguientes morían en la auditoría sin poder restaurarlo — recuperado
  re-subiendo el índice verificado.

## Sesión M9f: cierre — catálogo completo, cache auditada, E2E en ambas plataformas

### Catálogo y cache completos (ambas arquitecturas)

- Checkpoints finales: x86_64 3056/3056, aarch64 3061/3061.
- Cache plana auditada: x86_64 3329 narinfos, aarch64 3207; cruce de cada
  narinfo contra el inventario paginado de Releases (nombre base32 del
  FileHash + FileSize): 0 ausentes, 0 tamaños distintos en ambas.
- Ningún paquete del checkpoint sin narinfo (verificado por script).
- La selección de lotes es ahora topológica: sin esto, los dependientes
  alfabéticamente anteriores a su dependencia (p. ej. `2ping` < `python`)
  reconstruían siempre contra la ruta vieja y el catálogo aarch64 no
  progresaba (1030 hechos clavados, 0 paths nuevos por lote). Con el arreglo
  pasó de 1186 a 3061 en una noche de runs.
- Sincronización incremental demostrada en CI: corrida sin cambios de índice
  → `pendientes=0` en ambas arquitecturas y jobs de construcción saltados
  (run `48865991447`); las actualizaciones reales se procesan por huella.

### Bootstraps publicados

- Release `bootstrap`: `bootstrap-x86_64.tar.gz` (106238202 B, sha256
  verificado tras descargar) y `bootstrap-aarch64.tar.gz` (103685074 B), con
  `.sha256`, manifest JSON, instalador `termux-nix-bootstrap` y clave pública.
  Generados con `bootstrap.yml` en HEAD (incluyen `python` para renameat2 en
  el rollback, timeouts de descarga y `$PREFIX/tmp`).

### E2E desde el artefacto publicado

- Termux Runtime x86_64 (env limpio `e2e-final`, artefacto de Releases):
  **28 PASS / 0 FAIL** — prepare+swap, sin apt-get, nix.conf con
  require-sigs/clave/substituters, pkg update, install 7zip desde la cache
  HTTPS, reinstall con generación nueva, rollback de perfil, upgrade,
  remove, clean y rollback final al prefijo APT (`apt`/`dpkg` presentes).
- DroidLoom x86_64 (Android real emulado, SDK 37): fase 1 (descarga del
  artefacto de Releases, sha256, prepare, swap atómico) OK; sesión nueva en
  el prefijo bootstrap y fase 2 (`dev/droidloom-bootstrap-e2e-2.sh`):
  **21 PASS / 0 FAIL**, incluido upgrade y rollback final a APT. El cell
  quedó parado como estaba al empezar.
- Diferencias DroidLoom vs físico documentadas en
  `docs/DROIDLOOM-DIFFERENCES.md` (SELinux deshabilitado, hardlinks
  permitidos, namespaces): no se ocultan incompatibilidades.
- Encontrado en el camino: en el dispositivo el `pkg` M8 no acepta `-y` y el
  frontend viejo no conocía el catálogo nuevo; se instaló el frontend actual
  y `python` desde la cache publicada (validación extra del modo
  coexistencia). El postinst de `python` imprime un traceback de py3compile
  (espera metadata dpkg); no bloquea porque en deltas es no requerido.

### Estado de cierre

Con bootstraps descargables, repositorio remoto funcional, catálogo
completo, sincronización periódica y validación integral desde instalación
limpia, el producto cumple los criterios de cierre de M9. Quedan como
mantenimiento: actualizaciones futuras del índice (automáticas), el propio
Nix (se actualiza con bootstrap nuevo) y teléfono físico / aarch64 en
dispositivo (fuera de alcance por decisión del usuario).

## Sesión M10: consolidación definitiva

Base M9f (`19ac67a`). Auditoría por frentes con 4 subagentes + crítico
modo A (APROBAR CON CONDICIONES) y 3 rondas de modo B hasta cerrar sin
CONFIRMADO pendientes de la última ronda. 151 tests unitarios.

### F2 — Semántica del conversor (scripts/termux-apt-to-nix.py)

- Comparador de versiones Debian real (`compare_versions`: epoch, `~`,
  sufijos, revisión tras el último `-`). El anterior elegía `1.2~rc1`
  sobre `1.2`. `<`/`>` a secas = `<=`/`>=` (semántica dpkg).
- Alternativas `a | b`: se encolan TODAS y `resolve` prueba cada una con
  su restricción de versión; antes solo la primera y abortaba. Las líneas
  de continuación del índice ya no se descartan.
- Provides/Conflicts/Breaks/Replaces con (nombre, op, versión) en el
  manifiesto; violaciones de versión y conflictos del cierre en
  `report.json`. En el índice real x86_64: 1 violación
  (`octomap-static` pide `octomap (= 1.10.1)`, hay 2.0.1) y 44 pares
  Conflicts/Breaks (parejas de exclusión mutua, correctas).
- `SEMANTICS_REV` (apt-semantics-2) sustituye al hash del archivo como
  revisión del checkpoint (`--semantics-rev`): futuras ediciones inocuas
  no invalidan el catálogo; esta sí dispara una revalidación por
  sustitución (la mayoría de paths no cambian: `DEFAULT_NIX` intacto).
- `pkg install` ahora completa el cierre de dependencias en el perfil
  (antes solo instalaba los specs), comprueba Conflicts/Breaks contra lo
  instalado y `pkg remove` se niega a quitar Essential (salvo `--force`)
  comprobando por nombre real resuelto. `version_newer` con epoch.

### F3 — Activación (B5)

- Shim `update-alternatives` en shell puro (sin awk: en el PATH de los
  scripts de mantenimiento no está garantizado; una primera versión con
  awk fallaba en tests y dejaba enlaces colgantes). Estado en
  `var/lib/termux-nix/`. Limitación v1: no se revierte con el journal.
- Scripts de mantenimiento: `$2` = versión (termux-meta del dueño),
  `DPKG_MAINTSCRIPT_NAME/ARCH`, PATH con el TOOL_DIR del shim.
- Delta: `postrm upgrade` para paquetes actualizados (antes recibían
  `postrm remove`), y conffiles obsoletos: sin modificar se retiran con
  backup reversible; modificados se conservan.

### F1 — Paquetes propios en el catálogo

- `nix`/`libblake3` (de sus `.deb` del overlay, con termux-meta) y
  `termux-nix` (scripts empaquetados con layout `nix/bin`+`nix/etc`) se
  publican desde `bootstrap.yml` como tar de catálogo (`cache/`+
  `own-packages.tsv`); `publish-cache.sh` persiste `own-catalog.tsv` en
  el índice y fusiona las filas en `catalog.tsv` antes de firmar.
- Hallazgo clave: el builder de nix-env NO fusiona el árbol `nix/` del
  payload en la generación (`gen/nix/` vacío, verificado). Por eso el
  gestor se auto-actualiza vía `sync_own_tools`: tras cada cambio de
  perfil copia los scripts del store path instalado a `$PREFIX/nix/bin`
  (tmp+mv). El rollback devuelve generación y scripts a la par.
- Rollback de perfil con el `nix-env` capturado al inicio de la
  transacción (nunca el recién instalado). Versión de termux-nix
  monótona `<nº commits>.<hash>` (un hash solo no ordena como Debian).
- `$PREFIX/nix/bin` protegido en toda activación; `nix` y `termux-nix`
  marcados Essential propios en `scripts/essential.txt`.

### F4 — Cadena de confianza

- Origen: `scripts/verify-termux-index.sh` verifica el `Packages`
  contra el `InRelease` firmado (fingerprint fijado
  `CC72CF8B…E57CF20C`, clave embarcada en `keys/termux-autobuilds.gpg`
  validada por fingerprint). Usado en catalog/cache/bootstrap. Paquete
  adulterado -> rechazo probado en local.
- Tarball oficial de Nix 2.36.0 con SHA256 fijado en los workflows.
- Metadatos firmados (ed25519/openssl): `catalog.tsv` y `manifest.json`
  en publish, manifest del bootstrap, `SHA256SUMS-<arch>` de los `.deb`.
  Secreto `TERMUX_CATALOG_METADATA_KEY`; pública embarcada en
  `keys/catalog-metadata.pub.pem` y en los clientes (`pkg update`
  verifica fail-closed salvo 404 explícito de transición;
  `termux-nix-bootstrap prepare --manifest` verifica firma y sha256).

### F5 — Upgrades reales entre versiones

- `dev/upgrade-demo.sh` en Termux Runtime (prefijo falso, nix real del
  entorno): payloads v1->v2 de `nix`, `libblake3`, `termux-nix` y
  `hello` (catálogo) instalados y actualizados con `pkg upgrade`
  (versiones distintas), no-op detectado en la segunda corrida y
  rollback a v1 con scripts resincronizados: 15 PASS / 0 FAIL. Los
  payloads son fixtures etiquetados (symlinks + marcador); el mecanismo
  (catálogo -> perfil -> activación -> sync) es el de producción.

### F6 — Suite original de Nix

- Los 8 FAIL clasificados de nuevo sin aceptar «no aplicable» sin
  evidencia (tabla en docs/TESTING-RESULTS.md, M10). B10 cerrado:
  reproducido el error exacto `opening lock file .../test.lock` — el
  padre `$profiles` no existía (el harness upstream lo crea; nix-env no
  crea padres y `--switch-profile` sale 0 sin crear nada). Con la
  precondición, el núcleo de `user-envs-test-case.sh` pasa entero:
  18 PASS / 0 FAIL y 7 generaciones (`dev/user-envs-repro.sh`).
  Limitación del banco: con `--profile android` el builder no abre
  `/dev/ptmx` en Termux Runtime (restricción del runtime).

### F7 — Sincronización sin intervención

- `--retry-failed` cableado en catalog.yml (check y build): los fallidos
  ya no quedan excluidos para siempre (era CONFIRMADO del crítico).
- Release por artefacto presente (una arch que falla ya no hunde la
  otra); cadena a publish con reintentos y sin `|| true`; lotes de
  schedule 300x2. `index_sha256` deja de anunciarse como garantía (la
  comparación real es el checkpoint por huella).

### F8 — Auditoría del catálogo

- `scripts/audit-catalog.py` (convertido/instalable/verificado):
  x86_64 3056 convertidos = 3056 instalables; aarch64 3061 = 3061;
  0 narinfos ausentes; muestra HEAD (83) verde en narinfo y NAR.
  273 (x86_64) / 146 (aarch64) narinfos huérfanos de versiones viejas
  permanecen en el índice (acumulativo por diseño).
- Familias (`dev/family-tests.sh`, cache HTTPS con `require-sigs`):
  hello, bc, python, curl, git, openssl-tool, 7zip, coreutils,
  libxml2-utils, sqlite realizados y ejecutados: 20 PASS / 0 FAIL.
  (curl-r6b2 falló primero por narinfo cacheado viejo con URL hex en
  `~/.cache/nix` del entorno; aislando la caché, verde. El asset
  existe en base32.)

### Crítico (ciclos modo A/B)

Rondas B: R1 RECHAZAR (5 CONFIRMADO: cp sobre sí mismo, libgc en sumas,
enlaces colgantes del shim, fallback sin python3 inerte, fail-open de
firma) corregidos; R2 RECHAZAR (3: rc de --query, versión hash,
bypass Essential) corregidos; R3 RECHAZAR (1: shim pisaba la variable
`path` del llamante) corregido con `local` + test del caso exacto.

### Cierre publicado (tras el commit M10)

Tres defectos cazados por la propia publicación y corregidos:

- `build-bootstrap` fallaba en CI: la generación SÍ trae ficheros
  `nix/*` reales (en la demo eran symlinks y la generación salía vacía)
  y la activación intentaba respaldar `$PREFIX/nix` dentro de sí misma.
  Ahora se protege todo `$PREFIX/nix` en la activación (lo sincroniza
  `sync_own_tools`). Bootstraps verdes tras el cambio.
- La versión de `termux-nix` publicada era `1.<hash>`: el checkout de
  CI es shallow y el conteo daba 1. Con `fetch-depth: 0` la versión es
  `<nº commits>.<hash>` (Pages sirve ya `172.1a35be8…`).
- Los tars de paquetes propios colisionaban con los de catálogo
  (`catalog-cache-<arch>-<run_number>`, contadores por workflow):
  publish los saltaba como ya procesados. Namespace separado
  `own-cache-<arch>-<run_number>.tar.gz` en bootstrap y publish.
- El E2E con el primer artefacto M10 dio 27/28: `pkg update` fallaba
  porque la semilla `openssl` no trae el CLI (`openssl-tool`). Añadida
  la semilla; E2E final con el artefacto reconstruido: **28 PASS /
  0 FAIL** (`build/e2e-m10-final.log`), incluida `pkg update` con
  verificación de firma del catálogo.

Estado publicado final: bootstraps M10 en Release `bootstrap` (ambas
arquitecturas, manifest firmado verificado), catálogo revalidado en CI
por el bump de semántica, Pages con `catalog.tsv` firmado y paquetes
propios instalables en ambas arches (auditoría final: x86_64
3056/3056, aarch64 3061/3061, propios instalables). Suite local:
152 tests OK. Runs CI clave: build `48893821365`, catalog
`48893826381`, bootstraps `48910403003`/`48910407963` (+ reconstrucción
con openssl-tool `48907890757`/`48907894725`), publish
`48911481101`/`48911522278` — todos success.

## Sesión M10.1: correcciones finales y estabilización

Base M10 (`b9bc9a9`). Crítico modo A + rondas B hasta APROBAR (R12/R13
sin CONFIRMADO; R8-R11 cazaron defectos reales del propio M10.1 ya
corregidos). Suite local final: 167 tests OK. Lint CI verde.

### 1. Firma obligatoria sin excepciones

- `pkg update`: eliminada la aceptación de catálogo sin firma (antes
  HTTP 404 explícito). Descarga+verificación siempre; cualquier fallo
  (red, 404, corrupción, sin openssl) rechaza. Sin curl ya no hay
  fallback silencioso (curl/openssl son semillas garantizadas).
- Bootstrap: `prepare` con artefacto remoto exige `--manifest`
  (firmado y sha verificado); `--sha256` suelto ya no basta.
  `BOOTSTRAP-DESIGN.md` actualizado al flujo oficial.

### 2. Autoactualización real entre builds de CI

- Build A (run 48893821365): nix 2.36.0 / libblake3 1.8.9.
  Build B (run 48927178975): recetas con REVISION=1 + fichero marcador
  en el payload → nix 2.36.0-1 / libblake3 1.8.9-1. Los .deb difieren
  (sha256: nix ff13220a…→44888d0a…, blake3 68d58430…→78ba677f…);
  el ELF de bin/nix es idéntico (build determinista): el criterio
  cumplido es store path + versión de .deb distintos (observación
  del crítico modo A), no el sha del binario.
- `dev/real-upgrade-demo.sh` en Termux Runtime: instala el bootstrap
  A (172, artefacto local), `pkg update` al catálogo B,
  `pkg upgrade` (sin reponer el prefijo) y rollback x2 a A:
  **25 PASS / 0 FAIL**. El upgrade lo ejecuta el frontend A; su motor
  conserva los enlaces viejos del store y el motor B sincronizado
  re-enlaza en la siguiente transacción (verificado por aserción
  tras `pkg install 7zip`); el marcador y las versiones cambian en el
  acto. En TR las descargas paralelas de Nix se estancan a veces a
  mitad de NAR: la demo usa sustitución secuencial + reintentos
  (solo entorno de prueba).

### 3. Transacciones (scripts + alternativas)

- Snapshot previo a cada fase de mantenimiento (manifiesto del
  prefijo con sha256 por lotes, copia de ficheros regulares y del
  registro de update-alternatives), con record `altsnap` en el
  journal ANTES de ejecutar scripts (crash-consistent ante SIGKILL).
- Diffs por fase con records maint-created/modified/deleted
  verificados por sha post al revertir; el undo en vuelo contra el
  snapshot solo corre para la transacción más reciente (contra
  snapshots viejos borraría ediciones legítimas del usuario).
- Rollback del registro de alternativas (restaura ficheros y
  enlaces vía shim --refresh-all, retira los nombres añadidos).
- Directorios symlink de la generación (etc/termux → 0555 del store)
  se materializan (copia real + u+w en dirs, record `materialized`)
  antes de mover/borrar/enlazar dentro; al revertir un delta se
  DESVÍAN a backup journalizado, nunca rm -rf (no se pierde contenido
  del usuario creado dentro). `backup_target` aborta si no puede
  materializar (nunca mv a través de un symlink al store).
- Manifiesto v2: sha256sum por lotes (xargs) y base64 solo donde hay
  tab/newline/backslash; records de fase codifican rutas y backups
  raros con prefijo `b64:`.
- Tests de estado final (no de rc): efectos creados/modificados/
  borrados revertidos, alternativas restauradas, SIGTERM (trap →
  rollback automático) y SIGKILL (rollback manual) restauran el
  estado exacto. 57 tests de activación.

### 4. Dependencias

- octomap-static: el conversor conserva la arista insatisfactoria
  (marcada broken); la verificación transaccional rechaza su
  instalación con la violación a la vista. Sigue en el catálogo como
  convertido-no-instalable (bug upstream: octomap-static pide
  (= 1.10.1) y el índice trae 2.0.1).
- verify_transaction reescrito: universo = perfil final; deps de
  todo el perfil (las que ya venían rotas no se culpan a la tx);
  Conflicts/Breaks en todas direcciones (incl. candidato-vs-
  candidato); Provides versionados correctos (sin versión solo
  satisface deps sin restricción, y conflictos sin versión sí casan
  con Provides sin versión). pkg upgrade/reinstall verifican la
  generación completa antes de activar (rollback al anterior si no).
- Sin degradación silenciosa: python3 exigido en install/upgrade/
  reinstall (semilla `python` añadida a system-seeds.txt; el
  bootstrap ya lo forzaba), openssl exigido en update/prepare
  (semilla openssl-tool desde M10). Sin python3, la operación se
  rechaza con el remedio explícito.
- Los 44 pares Conflicts/Breaks del índice real son exclusiones
  mutuas entre files (p. ej. dotnet-host 8/9/10/11); quedan
  registrados por el conversor y ahora se hacen cumplir al instalar.

### 5. Validación final (artefactos publicados)

- Termux Runtime: E2E con el bootstrap final (188) **28 PASS / 0 FAIL**
  (`build/e2e-m101.log`), incluida `pkg update` con firma obligatoria.
- DroidLoom (Android real emulado, cell devuelto a stopped al cerrar):
  fase 1 PASS prepare con manifiesto firmado + swap; fase 2
  **24 PASS / 1 FAIL**. Los checks nuevos M10.1 (marcador build B,
  catálogo 2.36.0-1, openssl, update con firma) pasan; reinstall/
  rollback/upgrade/remove/clean pasan (la primera pasada falló en
  cadena por el EACCES de mirrors, corregido en esta sesión). El
  único FAIL es «APT de vuelta»: el prefijo restaurado ya VENÍA sin
  apt-get/dpkg desde la preparación de esta sesión (una activación
  legacy de coexistencia al instalar openssl-tool los retiró antes
  de la fase 1); el swap/rollback del bootstrap en sí pasa. No se
  ocultó modificando el entorno: queda registrado aquí y en el log.
- Distinción: lo M9f (swap/pkg básico) vs lo nuevo M10.1 (firma
  obligatoria, marcador/versión B, transacciones).

### 6. Release estable

Release **`m10.1`** en GitHub con bootstrap x86_64/aarch64,
.sha256 (verificados), manifest.json + .sig (verificados),
instalador termux-nix-bootstrap, claves públicas y notas de
instalación con el flujo oficial verificado (`--manifest`).
Hashes finales: x86_64 525ef9c1…, aarch64 92463d1d… (artefactos
termux-nix 188.37e2307). Pages sirve el catálogo con esos paths.

## Cierre de validación M10.1 (2026-12-13, desde e9ce7f2)

- DroidLoom con instalación oficial de Termux completamente limpia
  (`pm clear` + bootstrap oficial; APT/DPKG verificados presentes
  antes de Nix): fase 1 (manifiesto firmado obligatorio + swap) y
  fase 2 completas con **26 PASS / 0 FAIL**, incluidos APT y DPKG de
  vuelta tras el rollback del bootstrap. Sin reparaciones manuales:
  los únicos pasos previos fueron los oficiales de primer uso
  (termux-setup-storage y apt-get install -y de python/openssl-tool
  —prerequisitos documentados— con stdin /dev/null; la primera
  pasada se colgó en el prompt interactivo de conffile de openssl
  bajo dpkg, causa raíz identificada y documentada).
- Release `m10.1` verificada contra lo probado: el artefacto
  descargado de la Release da sha256 525ef9c1… (idéntico al del E2E),
  manifiesto firmado OK, `.sha256` consistente; Pages sirve
  catalog.tsv firmado con termux-nix 188.37e2307 y nix/libblake3
  build B. El cell quedó detenido (estado inicial stopped).
- Desarrollo principal cerrado: el proyecto queda en mantenimiento
  (sync diaria + nuevas versiones de Nix cuando correspondan).
  Validación física sigue aplazada por decisión del usuario.

## Sesión M11: teléfono físico aarch64 — `Bad system call` en `termux-nix`

### Objetivo

M11 (decisión del usuario 2026-12-13): validar y corregir Nix en el teléfono
físico aarch64 (SM-G781U) mediante el puente `tx` de Termux, sin compilar en el
dispositivo y sin desactivar protecciones de Android.

### Entorno medido (TX, `tx exec`, uid real de Termux)

- `uid=10780(u0_a780)`, `context=u:r:untrusted_app_27:s0:c12,c259,c512,c768`.
- Android 13 (SDK 33), `targetSdk=28`, APK versionCode 1022 (Termux custom con
  control externo), kernel `4.19.113` aarch64, **SELinux Enforcing**
  (`adb shell getenforce`; desde la app `getenforce` da "Permission denied").
- **Gestor de paquetes: pacman** (esta Termux no trae `apt`/`dpkg`): el camino
  de coexistencia con APT no aplica; el prefijo se sustituye por el `usr-n`.
- Página de 4 KiB. `Seccomp: 2` en `/proc/self/status`.
- Hardlinks: `ln` → EACCES (confirma la restricción). Symlinks y SQLite: OK.
- `unshare(NEWUSER)` → EINVAL/EPERM: sandbox de Nix no disponible.

### Reproducción del fallo

Sin Nix instalado en el prefijo, se extrajeron en staging
(`~/m11-boot`, sin swap ni cambios en `$PREFIX` salvo un `nix/store` vacío de
prueba) el bootstrap aarch64 publicado y el `.deb` `nix_2.36.0-1`.

- `nix --version`, `nix eval`, eval con GC pesado, `nix-collect-garbage
  --dry-run`, `nix store ping` remoto: **OK**.
- `nix store prefetch-file` (HTTP localhost) y `nix copy --from` (cache HTTPS):
  **rc=159, "Bad system call"** al añadir el primer path al store. Es el mismo
  fallo que ve el usuario en `scripts/termux-nix:102` (`nix_tool()`, que
  ejecuta el binario en la 107).

### Causa raíz (probada, no supuesta)

`strace -f` del `prefetch-file`:

```
openat2(15, "x", {flags=O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, mode=0666,
                 resolve=RESOLVE_NO_SYMLINKS|RESOLVE_BENEATH}, 24)
--- SIGSYS {si_signo=SIGSYS, si_code=SYS_SECCOMP,
            si_syscall=__NR_openat2, si_arch=AUDIT_ARCH_AARCH64} ---
```

Nix 2.36 (`src/libutil/unix/file-system-at.cc`) intenta `__NR_openat2` primero
y **solo** cae al recorrido iterativo con `openat` si el kernel devuelve
`ENOSYS`. El filtro seccomp de la app de Android no devuelve error: aplica
`SECCOMP_RET_KILL_PROCESS` y el proceso muere con señal 31 (SIGSYS). Lo mismo
con `fchmodat2` (452), cuyo único caller es `_deletePath` (borrado del GC sobre
directorios 0555).

Sondas por subproceso (`dev/device-syscall-probe.py`): letales `openat2`,
`fchmodat2`, `clone3`, `open_tree`, `move_mount`, landlock (444-446),
`epoll_pwait2`, `io_uring_setup`, `rseq`, `futex_waitv`; degradan con error
normal `close_range`, `statx`, `memfd_create`, `copy_file_range`,
`membarrier`, `capget`, `renameat2`, `pidfd_open`. En DroidLoom/Termux Runtime
no se veía porque el kernel del host soporta `openat2` y su seccomp lo permite.

### Corrección

- `packages/nix/0007-android-seccomp-syscalls.patch`: en `__ANDROID__`,
  `HAVE_OPENAT2`/`HAVE_FCHMODAT2` a 0 (se usa el fallback iterativo que ya
  existe, el mismo de FreeBSD) y los wrappers `open_tree`/`move_mount`/
  landlock del builder de sandbox devuelven `-1` con `errno=ENOSYS`.
- `TERMUX_PKG_REVISION=2`, marcador `m11 revision 2`.
- `docs/PATCHES.md` 0007 con causa y coste (DroidLoom también pierde la vía
  rápida; el fallback mantiene el contrato).
- `dev/device-syscall-probe.py`: prueba de regresión ejecutable en el teléfono
  (y `py_compile` en `lint`).
- `.github/workflows/bootstrap.yml`: los `.deb` se eligen por el
  `SHA256SUMS-<arch>` firmado, no por glob (`ls | head -1` podía montar el
  `nix_2.36.0-1` viejo junto al `-2`).

### Verificación en el teléfono (staging, sin swap)

Con el `.deb` `nix_2.36.0-2` (marcador `m11 revision 2`, sin
`mov w0,#437` ni `#452` en libnixutil/libnixstore) y las libs actuales del
índice (openssl 4.1.1):

- `nix store prefetch-file http://127.0.0.1/...` → **rc=0**, descargado y
  añadido al store.
- `nix copy --from https://…/cache/aarch64 <ripgrep>` → **rc=0**, 2 paths
  copiados desde HTTPS con `require-sigs`; `rg --version` → `ripgrep 16.0.0`.
- Fallback del GC probado: `openat(O_PATH|O_NOFOLLOW)` + `chmod
  /proc/self/fd/N` sobre un directorio 0555 → rc=0 y `rm -rf` posterior OK.

### Deriva detectada: OpenSSL 4 en el índice

El índice de Termux pasó a `openssl 1:4.1.1` y el `.deb` rev.2 enlaza
`libcrypto.so.4`; el catálogo publicado servía `1:3.6.5`. El `check` del
workflow reportó aarch64 811 pendientes y x86_64 3060 (checkpoint de x86_64 a
cero). Se lanzó `catalog` (lotes de 300) para resincronizar aarch64; x86_64
queda como mantenimiento (B13) en la cola de runs.

### Estado de la instalación en el teléfono (m11 / m11.1)

- Bootstrap `m11` (nix rev.2) instalado con swap en el teléfono: `bash-ok`,
  `nix 2.36.0`, `pkg update` con **firma verificada**, `pkg install hello`
  activó el cierre completo (3795 entradas del journal) y `hello` →
  `Hello, world!`. El prefijo anterior (pacman) quedó en `usr-n`.
- Defectos de UX detectados en dispositivo y corregidos:
  1. `bin/termux-nix` no existía (los scripts viven en `nix/bin`); el
     bootstrap ahora crea el symlink.
  2. `termux-nix status` decía `gestor: apt` en un prefijo sin APT; el
     bootstrap escribe `manager=nix` y `manager()` sondea `apt-get`/`dpkg`.
  3. `after_profile_change` re-activaba el delta completo en cada
     transacción (log: «re-activando con el motor actualizado»), duplicando
     el tiempo. Ahora solo re-activa si cambió el propio motor.
  4. `status` reportaba «switch: ninguno (pkg original)» con el shim del
     bootstrap; ahora distingue `nix nativo (bootstrap usr-n)`.
- `m11.1` (mismos parches + los 4 fixes) verificado **dentro del tar**
  antes de reinstalar (sha256 `2a48ff56…`): `usr/bin/termux-nix` symlink,
  `manager=nix`, marcador `m11 revision 2`, `engine_sha_before` en el
  script. Instalado con swap en `usr-m11`; `termux-nix status` → `gestor:
  nix`.
- Precondición de la batería verificada fuera del teléfono: los cierres
  completos de `hello`, `ripgrep`, `git`, `python`, `curl`, `openssl` y
  `7zip` aarch64 se copian desde la cache publicada con `require-sigs`
  (7/7 OK) en un store limpio de Termux Runtime.
- Resultados parciales de la matriz en el dispositivo (`dev/device-validate-m11.sh`):
  `nix --version`, `nix eval`, `nix store info`, `pkg update` firmado,
  `pkg install ripgrep` (497 s), `rg --version`, `pkg install python`
  (555 s), `python3 -c`, `pkg install curl` (531 s), `curl --version` y
  una descarga HTTPS: PASS. `pkg install git` terminó con **rc=143
  (SIGTERM)** a los 507 s y `git` no quedó instalado; el resto de la
  batería seguía en curso cuando el teléfono se desconectó del USB (dos
  veces).
- Latencia medida: 8-9 min por instalación incluso con el fix de la doble
  activación, dominada por `nix-env -i` (reconstruye un entorno de ~3800
  enlaces) y por el recorrido del journal en bash. Es deuda de rendimiento,
  no un fallo funcional; se documenta y se propone reducción (motor con
  menos forks o delta materializado) fuera de M11.

### Cierre funcional en el teléfono (artefacto final `m11.2`)

Sobre un prefijo recién instalado con `m11.2` (sha256
`7a7f5bce…`, scripts con lock `flock`, compactación de journal y `status`
corregido; paridad byte a byte verificada: los sha256 de
`nix/bin/termux-nix{,-activate}` del tar coinciden con los del dispositivo):

```
PASS: pkg update firmado (1s)          Signature Verified Successfully
PASS: pkg install hello (572s)         activación completa del cierre
PASS: hello (0s)                       Hello, world!
PASS: pkg install git (493s)           git 2.56.1
PASS: pkg remove hello (515s)          hello ausente
PASS: pkg install hello (de nuevo)     Hello, world!
PASS: GC real (1s)                     nix-collect-garbage -d
PASS: hello tras GC
PASS: lock liberado tras matar el grupo
PASS: pkg install nano (597s)          gestor operativo tras el lock
RESULTADO FINAL: FAILS=0
```

Antes, con `m11.1`: `nix --version`, `nix eval`, `nix store info`,
`pkg update` firmado, `pkg install ripgrep|python|curl|openssl|7zip`
(con `rg`, `python3`, `curl` HTTPS, `openssl version`, `7z i`),
`pkg remove ripgrep` + reinstalación, `pkg reinstall hello`, `pkg upgrade`
(no-op correcto), `pkg rollback`, `pkg clean` y GC real
(`27 store paths deleted, 5.2 MiB freed`). Los únicos FAIL fueron de la
propia matriz (`7z --version`, que no es una opción de 7-Zip, y
`nix store verify` sin argumento) y un `SIGTERM` externo al bridge durante
`pkg install git`; repetido, git instaló correctamente.

### Defectos encontrados por la matriz y corregidos

1. **Lock huérfano tras SIGKILL** (bloqueante): el `mkdir`-lock no se
   liberaba y el siguiente gestor esperaba 120 s y fallaba
   (`otro pkg lleva más de 120s operando`). Ahora `flock` (el kernel lo
   libera al morir el último tenedor; verificado en el teléfono matando el
   grupo) con fallback `mkdir`+PID que recupera dueños muertos y sigue
   bloqueando con dueño vivo (dos tests).
2. **Journal sin compactar**: creció de 3.795 a 42.178 líneas en diez
   transacciones y cada activación lo recorría entero. `compact_journal`
   conserva la última operación por path (semántica que ya usan
   `apply_delta` y `--rollback`) con solo builtins de bash. Medido en el
   dispositivo: `11896 -> 4086`; el journal oscila entre ~4k y ~8k.
3. **`sync_own_tools` revierte los scripts** del gestor desde el store path
   en cada transacción: actualizar `nix/bin/*` a mano no persiste. La vía
   correcta es el `termux-nix` del catálogo (autoactualización), que hoy
   queda abierta como B18.
4. **Recuperación tras interrupción**: un `activation.current` incoherente
   aborta con «activación incoherente» y revierte el perfil. Procedimiento
   validado en el teléfono: conservar copia del journal, borrar
   `activation.tsv`/`activation.current`/restos `.delta` y `termux-nix
   activate` reconstruye el inventario sin revertir nada (42.178 → 3.808
   líneas; `hello`, `rg` y `python3` siguieron funcionando).

### Limitaciones medidas (no bloquean el producto, sí el uso cómodo)

- **Latencia**: 500-600 s por transacción en este teléfono (SM-G781U,
  aarch64, Android 13), dominada por `nix-env -i` (reconstruye un entorno
  de ~4.000 enlaces) y el recorrido del journal en bash. La compactación
  evita que empeore con el uso, no la reduce. Deuda de rendimiento.
- La matriz se ejecutó en dos rondas por desconexiones del teléfono (el
  usuario lo usa mientras se prueba): cada ronda necesitó reinstalar el
  bootstrap para partir de estado limpio.

## Sesión M11b: validación en CI con emulador Android (sin teléfono)

Decisión del usuario (2026-12-14): **toda validación por CI con emuladores**;
no usar DroidLoom ni Termux Runtime. El teléfono queda como referencia de
SELinux/seccomp reales, no como laboratorio.

### Workflow `android-emulator.yml`

Basado en la receta de `Leonisaurov/mobilelab` (AVD + KVM). Levanta un AVD
x86_64 `google_apis` API 33, instala la APK **debug** de Termux (v0.118.3) para
poder usar `run-as` como uid de la app (no root), extrae el bootstrap de Nix en
el data dir y ejecuta `ci/*.sh` dentro de Termux.

Iteraciones necesarias (todas medidas en CI):

1. `adb` no estaba en PATH → añadir `platform-tools`/`emulator`.
2. `avdmanager` no dejaba el AVD donde se esperaba → fijar
   `ANDROID_AVD_HOME` y `-p`.
3. `adb wait-for-device` sin timeout colgaba el job → timeouts por comando,
   `-accel-check` y diagnóstico del emulador.
4. `run-as` no tiene shell: los globs y `bash -c` con quoting no funcionan →
   todo va en scripts versionados (`ci/termux-prepare.sh`, `ci/android-*.sh`).
5. El binario nix pide `$PREFIX/lib/libsqlite3.so` (NEEDED absoluto) y el
   Termux base no la trae: `libsqlite` + `curl` se instalan con `pkg`.
6. Los mirrors aleatorios de Termux fallan por desincronización → fijar
   `packages-cf.termux.dev` y reintentar.
7. `dpkg` abría el prompt de conffile de `openssl.cnf` → `DEBIAN_FRONTEND=
   noninteractive` + `--force-confold` (misma causa que en M10.1/DroidLoom).
8. Bajo `run-as`, `HOME` es `/data/user/0/com.termux` y no hay PATH/TMPDIR de
   Termux → rutas absolutas y exportar `PATH`/`TMPDIR` en los scripts.

### Resultados (runs reales)

`mode=smoke` (run `49284041447`, **success**):

```
nix (Nix) 2.36.0
PASS: nix --version
PASS: prefetch local
PASS: copy desde cache
PASS: hello ejecuta
RESULTADO: FAILS=0
```

`mode=seccomp` (run `49289696685`, **success**):

```
rev1: rc=0
SKIP: este AVD no mata openat2 (kernel/seccomp distinto)
rev2: rc=0
PASS: rev2 funciona con el parche
RESULTADO: FAILS=0
```

Conclusión honesta: el AVD de CI **no reproduce** el seccomp de app del
teléfono (igual que DroidLoom); el binario sin parche también sobrevive allí.
CI sirve para la matriz funcional (store, cache firmada, ejecución) y para no
depender de hardware; la prueba del SIGSYS sigue siendo el teléfono físico, ya
documentada. `ci/android-seccomp.sh` reporta SKIP en vez de un falso PASS.

### Infraestructura: B18 corregido y B19 detectado

- B18: `own-cache` pasa a nombre por `github.run_id` (antes `run_number` +
  `--clobber` repetía nombre cada día y `publish` lo saltaba).
- B19: el publish de x86_64 falla con un NAR truncado del lote
  (`Lzma: No progress`). Antes se corrigió el caso de narinfos sin NAR
  (se descartan si ya están publicados; si no, se retiran del checkpoint para
  reconstruirlos). aarch64 publica sin problema y su catálogo queda con 0
  pendientes.

## Revisión del teléfono (2026-12-16)

Estado encontrado: prefijo Nix con `m11.2` (marcador m11 revision 2),
`termux-nix 201`, gestor nix y 111 paquetes en el perfil, pero con un
`switch.journal` espurio de un `switch --to nix` ejecutado sobre un prefijo que
ya era Nix (el backup era otro shim, no APT). Se restauró el shim del
bootstrap y se retiró el journal: `switch: nix nativo (bootstrap usr-n)`.

Prueba funcional agrupada (`setsid`, ~10 min por transacción), FAILS=0:
`pkg update` firmado; `hello` y `git --version`; `pkg install ripgrep` (606 s)
+ `rg --version`; `pkg remove ripgrep` (551 s) y ausencia comprobada; `pkg
install ripgrep` de vuelta (569 s) + `rg --version`; `nix-collect-garbage -d`;
`hello` y `git` tras el GC. Estado final: gestor nix, catálogo 3068, journal
8184 líneas (compactará en la siguiente transacción).

## Sesión M11c: `pkg install fish` ejecutaba APT (perfil de Nix delante en PATH)

Síntoma reportado en el teléfono (2026-12-16): `pkg install fish` falla con
`Error: None of the mirrors are accessible`. Pantalla (`tx screen`):

```
~ $ pkg
Usage: pkg [--check-mirror] command [arguments]
A tool for managing apt packages.
...
/data/data/com.termux/files/usr/nix/var/nix/profiles/default/bin/pkg: line 135:
  .../etc/termux/mirrors/default: No such file or directory
```

Causa raíz: en la **sesión de login** el PATH era
`~/.nix-profile/bin:$PREFIX/nix/var/nix/profiles/default/bin:$PREFIX/bin`.
El perfil de Nix (generación del cierre) trae `termux-tools`, cuyo `bin/pkg`
es el de APT y gana al shim de `$PREFIX/bin/pkg`. En `tx exec` (sin login) el
PATH era solo `$PREFIX/bin` y por eso las pruebas anteriores pasaban. Además
`$PREFIX/etc/profile` y `$PREFIX/etc/bash.bashrc` son symlinks a la generación
y `profile.d/nix.sh` antepone `$NIX_LINK/bin`.

Corrección: `scripts/profile-d-zz-termux-nix.sh`, instalado como
`$PREFIX/etc/profile.d/zz-termux-nix.sh` (se sourcea desde `/etc/profile`):
saca del PATH los directorios del perfil de Nix y deja `$PREFIX/bin` primero
(los paquetes de `pkg` se materializan en `$PREFIX/bin` vía
`termux-nix-activate`, el perfil no hace falta en PATH). Añadido a
`build-bootstrap.sh` para el próximo artefacto y aplicado ya en el teléfono.

Verificación en el teléfono:

- Sesión nueva (`tx new`): `PATH=/data/data/com.termux/files/usr/bin`,
  `command -v pkg` -> `$PREFIX/bin/pkg`.
- `pkg install fish` -> descarga desde la cache, `rc=0`; `fish, version 4.9.3`;
  `journal compactado: 12207 -> 4093 líneas`; `hello` -> `Hello, world!`;
  `termux-nix status`: gestor nix, shim del bootstrap verificado.

## Sesión M12: CI focalizada, flake `termux` perezoso y rendimiento del frontend/activación

### Auditoría inicial

- `build.yml` reconstruía `libgc+libblake3+nix` en ambas arquitecturas en
  cualquier cambio de receta, con una única cache
  `termux-build-v2-<arch>-hash(packages/**)`: modificar `nix` invalidaba
  también `libgc`/`libblake3`. `catalog.yml` no permitía elegir paquete ni
  arquitectura. `lint` fallaba por SC2004 en `termux-nix-activate`.
- No existía flake; `default.nix` usa `builtins.fetchurl { url; sha256; name; }`
  (primitivo de evaluación: forzar una derivación descarga el `.deb`). Un
  flake que expusiera esas derivaciones descargaría/forzaría miles de `.deb`
  en `nix search`/`nix flake show`.
- `pkg` usaba `nix-env` con dos `nix-env -i` por transacción (incluido
  `install_missing_closure`), `awk` sobre `catalog.tsv` por cada path en
  `package_name_of`/`sync_own_tools` y un `python3` por paquete en
  `pkg upgrade`. La activación en bash hacía varias pasadas completas al
  prefijo con `readlink` por symlink y snapshots de mantenimiento completos
  aunque no hubiera scripts. Latencia medida en el teléfono (M11): 500-600 s.
- `publish` x86_64 estaba bloqueado por un NAR truncado en
  `catalog-cache-x86_64-115.tar.gz` (B19): `nix store verify` abortaba y los
  tars posteriores no se publicaban; Pages servía un índice del 2026-12-12.

### Cambios realizados

1. **CI focalizada**:
   - `scripts/impact.py` (+12 tests): grafo por rutas → componentes, niveles
     (`estatico`, `eval`, `cache`, `build_focalizado`, `integracion`,
     `global`) y targets; separa reevaluar de reconstruir.
   - `build.yml`: inputs `arch`, `packages`, `eval_only`; matriz dinámica;
     caches de `.termux-build/<pkg>` por receta; la cache de `nix` incluye
     los hashes de `libgc` y `libblake3` (fix crítico); `eval_only` no
     construye. Disparo push solo por `packages/**` (editar el workflow ya no
     lanza builds).
   - `catalog.yml`: inputs `arch` y `packages`; con paquetes explícitos omite
     `check` global y `build-catalog.sh --package` construye solo esos
     (reutilizando cache remota) en un lote.
   - `cache.yml`: solo se dispara por `scripts/build-cache.sh` (cambios de
     metadatos del conversor no lanzan caches pesadas).
   - `scripts/catalog-checkpoint.py` sin cambios; `build-catalog.sh` registra
     también las dependencias del cierre realizadas por un build focalizado
     (`termux-meta` con `version` y `sha256` iguales; sin sha no registra).
2. **Flake `termux`** (`scripts/gen-flake.py`, `docs/FLAKE-DESIGN.md`):
   - Reconstrucción offline en Python del ATerm exacto del `.drv` original
     (Nix 2.36): verificado contra `catalog.tsv` (store paths de salida) y
     `Deriver` del narinfo de `hello` (`981qm0c9…`); 2265/3049 coinciden en
     el fixture de auditoría (el resto, versiones/dependencias cambiadas).
   - `flake.nix` expone `packages.<arch>-android` y
     `legacyPackages.<arch>-android`; cada paquete es attrset
     `type="derivation"` con `outputName`, `pname`, `meta` y `drvPath`
     perezoso (`builtins.toFile`), con los `.drv` de dependencias
     materializados vía `deepSeq` antes. `nix search`/`flake show` solo leen
     type/name/meta: 0 s, 0 `.deb`, +1 path; `nix build`/`profile`/`shell`
     realizan el MISMO store path de la cache firmada sin compilar.
   - `checks.<sistema>` con canarios vía `builtins.listToAttrs`+`hasAttr`
     (Nix no tiene `builtins.filterAttrs`).
   - `gen-flake.py --catalog-tsv` solo expone salidas que coinciden con el
     catálogo publicado y cierra dependencias (un dep no expuesto omite al
     dependiente); nombres con `.` se exponen con `_`; colisiones se omiten
     en vez de abortar.
3. **Publicación/flake registry**:
   - `publish-cache.sh` prepara `packages.json` (workflow), provee
     `cache-validate.py` (valida NAR antes de firmar; campos obligatorios,
     `FileHash/FileSize/NarHash/NarSize`, xz/bzip2/zstd/none, sin path
     traversal; descarta duplicados publicados y retira del checkpoint los
     corruptos no publicados subiendo el checkpoint corregido), poda
     narinfos históricos colgantes (`prune-index.py`), regenera
     `catalog.tsv` desde el checkpoint vigente incluso sin tars nuevos,
     genera/firma `termux-flake.tar.gz` dentro del índice y falla si no
     puede leer el Release. `publish.yml` añade `packages.json`, reintenta
     deploy de Pages una vez y conserva la cadena de verificación.
   - `build-bootstrap.sh` verifica la firma del flake (fail-closed si el tar
     existe sin firma), lo extrae en `$PREFIX/nix/etc/termux-flake`, escribe
     `flake-registry.json` (`termux` → path local) y añade
     `flake-registry` + `system = <arch>-android` a `nix.conf`.
   - `pkg update` descarga/verifica el flake firmado junto al catálogo,
     lo sustituye, escribe el registro y añade las líneas a `nix.conf` de
     prefijos antiguos (con backup `.termux-nix.bak`, solo ficheros reales
     escribibles); actualiza el catálogo en memoria.
4. **Rendimiento frontend `pkg`** (`b0ae3f6`):
   - Catálogo cargado una vez en arrays asociativos; `package_name_of`
     prioriza el mapa; `profile_installed_paths` memoizado por transacción e
     invalidado en cada mutación; `sync_own_tools` usa el mapa;
     `version_newer` portado a bash puro (paridad dpkg); opciones
     `TERMUX_NIX_TIMING=1` con fases por stderr (apagado por defecto).
5. **Rendimiento activación** (`af803eb`):
   - `apply_delta`: atajo seguro sin `readlink` cuando journal ya apunta a la
     misma fuente; lista NUL de B reutilizada; menos subshells en
     `generation_targets`/`journal_targets`.
   - `maint_any` omite `maint_snapshot`/`maint_diff_records` completos si no
     hay scripts de mantenimiento que ejecutar; `maint_manifest` usa
     `find -printf` en una pasada (fallback al bucle anterior si GNU find no
     está); timing opcional. Medición sintética local (400 ficheros, forks
     con `strace -f`): fresh 12202→3350 forks, delta 21027→6573; tiempo
     combinado 21.7→7.0 s (sin scripts). Tests: 59 OK.
6. **Pruebas y CI**: `flake-eval.yml` + `ci/flake-eval.sh` (show/search/eval/
   build mismo outPath/profile add-list-remove-rollback/shell sin `.deb`,
   verifica Deriver del narinfo) y `ci/android-smoke.sh` (search/build/run
   del flake en AVD). `tests`: 212 OK en local (gen-flake, cache-validate,
   prune-index, impact, build_catalog, pkg_frontend, activation, etc.).

### Revisión crítica (`critico`, 3 rondas)

- Ronda 1: 8 hallazgos CONFIRMADO (FAILs no contados en `flake-eval`,
  `checks` con `intersectAttrs`→null, campos hash opcionales/path traversal
  en `cache-validate`, API de Release silenciosa, cache de nix sin
  libgc/libblake3, sha256 opcional en registro de deps, promesa de
  validar Deriver) → corregidos en `d5cb52a`/`9919963`/`48baca9`/
  `prune-index.py`. Un arreglo del crítico (`builtins.filterAttrs`) no
  existe en Nix; se sustituyó por `builtins.listToAttrs`+`hasAttr`.
- Ronda 2: activación `af803eb` sin bug confirmado; N1 (publicar
  catalog/flake con índice parcial), swap del flake, `urlopen` sin timeout
  → corregidos en `11baec3` (`all_processed=1` exige catalog/flake/firmas;
  backup/rollback del directorio del flake; timeout+3 reintentos).
- Ronda 3: **APROBAR**; se aplicaron además las condiciones no bloqueantes
  (`5bd6a23`: índice parcial no sube catalog/manifest firmado ni flake;
  `pkg update` restaura el flake anterior si `mv` falla).

### Evidencia CI (2026-12-16)

- `lint`: success en todos los pushes (SC2004 corregido; 212 tests local OK).
- `flake-eval` (Nix 2.36, cache firmada, `require-sigs`):
  - x86_64 `49922571997`, `49928552050`, `49929869970`: **FAILS=0**;
    `nix search` 0 s / `flake show` 1 s (0 `.deb`, +1 path);
    `nix build termux#hello` 1 s, mismo outPath `k6n3wg…`, +4 paths sin
    `.deb`; `drv reconstruido == Deriver publicado: 981qm0c9…`;
    `nix profile add/list/remove/rollback` (manifest.json) y `nix shell` OK.
  - aarch64 `49926116364`, `49928716957`: **FAILS=0**; hello `f5yblrg…`,
    Deriver `7bw61w…` reconstruido exacto; 2478 paquetes en el flake.
- `publish` aarch64 `49924963285`: success (publish/pages/verify); Pages
  sirve `cache/aarch64/termux-flake.tar.gz(.sig)` con firma válida.
- `publish` x86_64 `49924557155`: procesó tar 115 (571 NAR nuevos, shard
  `nar-x86_64-29`) y detectó la referencia histórica colgante
  (`weechat-ruby-plugin` antiguo → `weechat` sin narinfo); `prune-index.py`
  la podó y `49928988223` terminó success (publish/pages/verify), Pages con
  `cache/x86_64/termux-flake.tar.gz(.sig)` (2124 paquetes, 3035 filas).
- Build focalizado de canarios (`catalog.yml -f packages=...`):
  - x86_64 `49929942676`: 9/9 canarios, 0 fallidos, +56 dependencias del
    cierre registradas, 3 paths nuevos; publish `49930467058` success y
    flake x86_64 con 2132 paquetes y todos los canarios presentes
    (hello ripgrep vim neovim python git fish nano curl).
  - aarch64 `49931053383`: success; publish `49931407401` success; flake
    aarch64 con 2493 paquetes y todos los canarios presentes.
- `bootstrap` `m12` (x86_64 `49929903762`, aarch64 `49929909131`):
  success; log `flake del catálogo instalado ... (registro termux)`;
  sha256 x86_64 `0596aad3…`. Relanzado con el flake final de canarios:
  x86_64 `49932005210` (sha256 `89d76584…`), aarch64 `49932010265`
  (sha256 `f253ac36…`), ambos success con el flake instalado.
- `flake-eval` final con flake de canarios: x86_64 `49932016164` y aarch64
  `49932021177`, ambos success.
- `android-emulator` smoke `49931016196` (AVD Android 13 x86_64, Termux
  APK debug, run-as, bootstrap m12):
  `PASS: nix --version`, `prefetch local`, `copy desde cache`,
  `hello ejecuta`, `flake search termux hello`,
  `flake build termux#hello reutiliza el path publicado`,
  `flake run termux#hello` → **RESULTADO: FAILS=0**.

### Pendiente inmediato

- M12 cerrado: smoke final del AVD con el bootstrap `m12` definitivo
  (`49932775844`) success, `RESULTADO: FAILS=0` (nix --version, prefetch,
  copy, hello, flake search/build/run).
- M13: unificar `pkg` con `nix profile` (diseño en
  `docs/PROFILE-MIGRATION.md`), medir tiempos reales con
  `TERMUX_NIX_TIMING=1` en el AVD/teléfono, migración de perfil legacy y
  activación tras cambios directos de `nix profile`.
- Mantenimiento del catálogo: sincronizar el resto de pendientes x86_64
  (~1200 por deriva del índice APT) por lotes; el flake omite honestamente
  los no publicados.
- M14/M15: paquetes autónomos S2, `stdenv`/`mkShell`/toolchain
  `termuxpkgs`, `apps`/`devShells`/`templates` completos del flake.


## Sesión M13–M16: `pkg` ↔ `nix profile`, snapshot transaccional, CI de impacto, termuxpkgs y matrices (2026-12-16/17)

### Objetivo
Unificar `pkg` con `nix profile` sobre un perfil compartido; hacer
transaccional la actualización catálogo+flake; integrar el análisis de impacto
en CI con toolchain fijado; iniciar M14 (clasificación S2), M15 (`termuxpkgs`)
y M16 (matriz de compatibilidad y pruebas) sin compilaciones locales.

### Implementado
- **M13 perfil nativo** (`scripts/termux-nix`, `scripts/termux-nix-profile-hook`,
  `packages/nix/0008-termux-profile-hook.patch`, bootstrap):
  - backend moderno `nix profile list --json` (manifest v3) y
    `add/remove/upgrade/rollback` nativos con procedencia de flake
    (`termux#<attr>` vía `packages.tsv`), fallback a store path, cierre S1 en
    una sola invocación de `profile add`; `pkg upgrade`/`reinstall` reemplazan
    elementos y retiran enlaces de generaciones intermedias; `pkg` conserva el
    fallback `nix-env` solo si no hay binario `nix` (fixtures/legado).
  - lock `$PROFILE.lock` -> `$STATE_DIR/lock.flock` con reintento si Nix
    desenlaza el `.lock` (inodo); fallo cerrado si falta `flock` en backend
    moderno; `--priority` separado de las opciones de `nix build`; limpieza de
    generations huérfanas en fallos de verificación/activación.
  - parche 0008: `nix profile add/remove/upgrade/rollback` serializan con
    `<profile>.lock` (respetando `TERMUX_NIX_PROFILE_LOCKED=1`) e invocan el
    hook `termux-nix-profile-hook` tras mutar el perfil; el hook (script del
    port) actúa solo sobre el perfil por defecto, completa el cierre S1 en una
    generación visible, activa con `termux-nix-activate` (journal/delta/
    rollback), toma el lock del perfil en `rollback`, revierte y limpia en
    fallos. No sustituye la CLI de Nix.
  - bootstrap instala el hook, crea `$HOME/.nix-profile` -> `profiles/default`
    y `build-bootstrap.sh` verifica `snapshot.json` firmado y hashes de
    catálogo/flake si el espejo lo sirve.
- **Actualización transaccional** (`pkg_update`, `snapshot_check`,
  `publish-cache.sh`): `snapshot.json` firmado ata catalog+flake+manifest/
  nix-cache-info por sha256/tamaño/id content-addressed y arquitectura; cliente
  descarga/verifica fail-closed en staging, migra el layout M12 a
  `snapshots/<id>` + enlace `current` (cambio atómico de catálogo+flake),
  sanea temporales y retiene actual+2 anteriores; publisher archiva snapshots
  históricos direccionados por id en Release `catalog-snapshots` (retención 20,
  NAR compartidos).
- **CI de impacto y toolchain** (`scripts/ci-plan.py`, `impact.py`,
  `ci/termux-packages.rev`, `ci/toolchain.conf`, `scripts/toolchain-id.sh`,
  workflows `build/catalog/cache/flake-eval/lint`): plan por paquete/
  arquitectura/targets en push/PR (`ci-plan`), termux-packages fijado por
  commit (`8ea4558a…`), imagen builder por digest (`ghcr.io/termux/package-builder@sha256:670ab362…`),
  NDK 30/LLVM 21 verificados en checkout, caches por receta con identidad de
  toolchain y sin `packages/**` global; `cache.yml` solo manual; cambios de
  `nix/termuxpkgs/**` disparan `flake-eval` sin build.
- **M14** `scripts/classify-autonomy.py` (parser ELF puro Python, shebangs,
  rutas embebidas, `termux-meta` real `pkg=`) + `ci/s2-classify.sh` +
  `docs/S2-AUTONOMY.md` + 35 tests.
- **M15** `nix/termuxpkgs/` (`lib`, `stdenv`, `mkDerivation`, `mkShell`,
  `fetchurl/fetchzip/fetchTarball`, `callPackage` con `functionArgs` de Nix
  2.36, `overlays`, plantilla), `scripts/termuxpkgs-bundle.sh`,
  `gen-flake.py` emite `packages.tsv`, copia `termuxpkgs/`+`templates/default`,
  expone `apps`, `devShells.default` condicional, `templates.default` y
  `lib.termuxpkgs`; `ci/flake-eval.sh` ejecuta `eval-smoke.sh`; docs
  `docs/TERMUXPKGS.md`.
- **M16 y validación Android** `docs/COMPATIBILITY.md` (85 filas),
  `docs/TESTING-MATRIX.md`, `docs/ANDROID-VALIDATION.md`,
  `ci/android-full.sh` (instalación normal prepare/install --swap + matriz
  pkg↔nix profile), `ci/android-bench.sh`, `android-emulator.yml` modos
  `full`/`bench`.

### Pruebas locales
- `python3 -m unittest discover -s tests` → **305 tests OK (1 skip)**;
  incluye `test_m13_profile` (13), `test_snapshot_update` (6),
  `test_classify_autonomy` (35), `test_ci_plan` (nuevos), `test_termuxpkgs` (9).
- `lint` (run `49952947560`, commit `420b3ec`): success (shellcheck, bash -n,
  py_compile, tests).

### Evidencia CI (2026-12-17)
- `build` run `49947252780` (commit `d9c3e7f`, receta `nix` rev.3 + parche
  0008): success **x86_64 y aarch64** en 10m41s (plan focalizado: solo nix
  con deps del overlay; toolchain fijado); `.deb` `nix_2.36.0-3` publicado
  en Release `nix-debs` con `SHA256SUMS` firmado.
- `flake-eval` run `49947196039` (commit `366f0c0`, x86_64 y aarch64):
  `nix flake show`/`search` 0s/`build termux#hello` 1s mismo outPath/
  `profile add-remove-rollback` PASS; `nix eval: import, mkDerivation .drvPath,
  mkShell, callPackage, overlays` PASS; `termuxpkgs eval-smoke: FAILS=0` en
  ambas arquitecturas.
- `catalog` validate run `49946069965`: success.
- `publish` (snapshot firmado + histórico + Pages + verify):
  - x86_64 `49952261447` y aarch64 `49952266735`: success;
    Pages sirve `snapshot.json` y `termux-flake.tar.gz` con `packages.tsv`,
    `termuxpkgs/` y `templates/default`; Release `catalog-snapshots` con
    `snapshot-<arch>-<id>.json(.sig)`, catálogo y flake históricos.
  - segunda publicación tras bootstrap final: x86_64 `49953545239`,
    aarch64 `49953550196`: success (procesa `own-cache-*` pendientes).
- `bootstrap` m13 (commit `c258393`, snapshot publicado verificado):
  - pre (antes de snapshot/flake nuevos): x86_64 `49951603481`, aarch64
    `49951608478`: success.
  - final: x86_64 `49952878455` sha256 `5f8a5e29…`, aarch64 `49952883440`
    sha256 `6c5c7d6b…`: success; log `snapshot publicado verificado`.
- **Revisión crítica adversarial** (sesión `critico`, dos rondas):
  - Ronda 1 (6 CONFIRMADO): lock de `pkg` sobre inodo desenlazado; hook de
    rollback sin lock; generations huérfanas en fallos; `pname` del
    clasificador; retención local (actual+2); `--priority` pasado a
    `nix build`. Corregidos en `c258393` con tests
    (`test_m13_profile` 16 tests, `test_snapshot_update` 6).
  - Ronda 2 (3 bloqueantes): `pkg_remove_modern` sin `cleanup_new=1`; hook
    con `activation.current` vacío (bootstrap) dejaba perfil colgante al
    fallar; `nix flake check` trivial con schema inválido (`checks` sin
    nivel de sistema); además snapshot bootstrap fail-open si `.sig`
    faltaba, `rescue-swap` sin `/system/bin/mv`, defaults `m12`, y evidencia
    documental incompleta. Corregidos en `1a96662` con tests de fallo de
    remove y hook sin `activation.current`; `lint` `49965058896` success.
- AVD `android-emulator` (AVD Android 13 x86_64, Termux debug APK, `run-as`):
  - **`mode=m15` run `49965058332`** (bootstrap m13, commit `1a96662`):
    **success, `RESULTADO: FAILS=0`**. Instalación normal prepare/install
    --swap (con fallback `/system/bin/mv`), `pkg update`, flake local con
    snapshot nuevo, `nix build termux#bash termux#coreutils` (2 salidas),
    `nix build path:<proyecto>` de una derivación `termuxpkgs.mkDerivation`
    nativa real (`termuxpkgs-native-smoke-1.0` ejecuta
    `termuxpkgs-native-ok`) y `nix develop` de `mkShell` (coreutils en PATH
    y `shellHook`). Evidencia de M15 nativo en Android.
  - **`mode=full` intentos previos y causa raíz** (corregidos):
    - `49954112494`: falló en preparación de Termux base (`openssl` sin
      binario: Termux separa `openssl-tool`); corregido en `b69de7f`.
    - `49955372940`: `pkg update` base eligió mirror aleatorio roto
      (`termux.librehat.com` 404 en Packages); corregido con
      `TERMUX_PKG_NO_MIRROR_SELECT=1` en `8fe4b73` (también
      `ci/termux-prepare.sh`).
    - `49957396505`: swap fallback sin python3 falló al mover el prefijo
      (`coreutils mv` con RUNPATH absoluto a `$PREFIX/lib`); corregido en
      `c3e4723` usando `/system/bin/mv` (toybox) fuera del prefijo.
    - `49961630282`: cancelado tras detectar schema inválido de
      `nix flake check` (corregido en `1a96662`); la pasada `49957396505`
      había validado en AVD fase B completa y, en fase C, `pkg update` (4 s),
      `pkg install hello`, `nix profile list` (sin `--profile` y JSON),
      `pkg remove hello`+rollback, `nix profile add termux#ripgrep` con
      ejecución inmediata de `rg`, `pkg list-installed`, `pkg remove
      ripgrep`, `nix profile remove hello`, `nix profile rollback` y
      ejecución de `hello`; transacciones ~2 min cada una en el AVD.
    - `mode=full` run `49966061421` (commit `1a96662`, bootstrap m13):
      **FAILS=8**, todos derivados de dos defectos del test/código: `pkg
      install vim` superó 25 min (timeout; activación S1 de vim/ncurses muy
      lenta en el AVD) y el timeout dejó estado parcial que hizo fallar los
      checks dependientes; además `nix eval --raw --expr 1+1` no coacciona
      entero a string y la comprobación de GC usaba el fichero en vez del
      store path. Sí pasaron fase B, perfil compartido, `pkg update/install
      hello`, rollback cruzado, `nix profile add ripgrep`+ejecución
      inmediata, `remove` cruzado, `pkg install nano` (sustituye a vim en la
      matriz), perfil adicional, `nix shell/run/search`, `nix repl`, GC,
      `nix flake check` trivial, interrupción SIGKILL de `pkg install git` +
      reintento/verificación/recuperación. Corregido en `9c6adf3`: `pkg
      upgrade` solo actualiza si la candidata es estrictamente más nueva,
      `nano` en vez de vim, `nix eval --expr`, chequeo GC.
    - `mode=full` run `49972923181` (commit `9c6adf3`, bootstrap m13):
      **FAILS=1**, solo `pkg upgrade (no-op)`; causa: el bootstrap `m13`
      había sido ensamblado en `c258393` y su copia de `termux-nix`/hook no
      incluía los arreglos posteriores (el `pkg upgrade` estricto no estaba
      en el prefijo); se reconstruye bootstrap m13 con el commit actual y se
      relanza la matriz. Resto de checks PASS (incluida `pkg install nano`,
      GC, flake check e interrupción git).
  - **Bootstrap `m13` reconstruido** con commit `1582be1` (incluye
    `pkg upgrade` estricto): x86_64 run `49976513544` sha256
    `d452fbf8…`, aarch64 run `49976518306` sha256 `4827d26e…`; ambos
    success con `bootstrap: snapshot publicado verificado`.
  - **`mode=full` run `49978104769`** (commit `d183eba`, bootstrap m13
    reconstruido): **FAILS=2**, ambos en el bloque final de interrupción:
    tras el SIGKILL de `pkg install git` (3 s), el reintento
    `pkg install git` agotó 1500 s (rc=124) sin output visible y `git` quedó
    con `Permission denied` (sin binario completo). Todo el resto de la
    matriz pasó (fase A/B, `pkg update`, `pkg install/remove/rollback`,
    `nix profile add/remove/rollback`, `nano`, `pkg upgrade` no-op,
    `pkg reinstall`, perfil adicional, `nix shell/run/search/eval/repl`,
    GC, `nix flake check`, `nix-store --verify`). Se añade diagnóstico del
    reintento (log `$HOME/android-full-git-retry.log` + tail) y se relanza.
  - **M14** `meta.autonomy` en `gen-flake.py --autonomy-json` (unclassified
    por defecto, `static:<clase>`, `verified-s2` solo con `verified:true` y
    `evidence`/`run` no vacío — bool/0 rechazados), informe `autonomy`, modo
    `classify-autonomy.py --catalog-tsv --store-dir --arch` y wrapper
    `ci/s2-classify.sh` con esas opciones; `docs/S2-AUTONOMY.md` actualizado;
    tests 55 en los dos módulos (322 suite local). Crítico M14: 2 rondas;
    hallazgos `evidence:false/0` y wrapper corregidos en `aa429d3` y
    `33c008d`; APROBADO. Pendiente real: correr el clasificador sobre store
    extraído en AVD y adaptar canarios path-adaptable/wrapper.
  - **M15 C real** commit `949eb12` + fixes `396fc62`: `termuxpkgs` exporta
    `LD_LIBRARY_PATH` con el cierre del toolchain (`toolchainRuntimePackages`
    + requiredTools + buildInputs); `ci/android-m15.sh` materializa el cierre
    desde `deps` de `catalog.json` (fallback filtrado), prepara sysroot y
    resource-dir fusionados en `$HOME`, compila `hello.c` con clang+make,
    enlaza con lld y verifica ELF, ejecución sin `LD_LIBRARY_PATH` y ausencia
    de `$PREFIX/lib`/sysroot y de `DT_RPATH`/`DT_RUNPATH` ajenos a `$ORIGIN`
    (parser ELF64). El criticó M15 rechazó la primera versión (AVD importaba
    la copia del flake publicado, fallback no se disparaba sin `deps`, check
    clang-21 incoherente, check RUNPATH incompleto, timeouts sumaban >7200);
    corregido en `396fc62`: workflow empuja `nix/termuxpkgs` del commit a
    `$HOME/android-m15-termuxpkgs`, el script exige esa copia, concurrency
    del workflow por `mode`, y diagnóstico de reintento git en full.
  - **Revalidación full con activación optimizada**: run `50008970975`
    (commit `c6b1d75`, bootstrap m13 `79e88527…`, `mode=full`): **success,
    `RESULTADO: FAILS=0`** (único SKIP: `pkg upgrade` con cambio de versión,
    catálogo sin dos versiones). Confirma la matriz completa con el fast path
    Python3 de `termux-nix-activate`.
  - **Cierre M13 en AVD (run `49985348325`, commit `396fc62`, bootstrap m13)**:
    **`RESULTADO: FAILS=0`**. Pasaron fase A normal (swap), fase B (login
    shell, PATH, shim `pkg`, perfil compartido, registro `termux`) y fase C:
    `pkg update`, `pkg install hello`+ejecución, `nix profile list`/`--json`,
    `pkg remove hello`+`pkg rollback`, `nix profile add termux#ripgrep` con
    `rg` inmediato, `pkg list-installed`, `pkg remove ripgrep`,
    `nix profile remove hello`, `nix profile rollback`+hello, `pkg install
    nano`+ejecución+`pkg info/files`, `pkg upgrade` no-op, `pkg reinstall`,
    perfil adicional `alt-profile`, `nix shell/run/search/eval/repl`, `nix
    store gc`, `nix flake check` trivial, SIGKILL de `pkg install git` con
    reintento (2m07) + `nix-store --verify --check-contents` + `git version`.
    `pkg upgrade` con cambio de versión: SKIP honesto (catálogo sin dos
    versiones).
  - **Benchmarks reales en AVD (run `49985351993`, commit `396fc62`)**:
    **`RESULTADO: BENCH OK`** (TSV en `docs/ANDROID-VALIDATION.md`/artefacto).
    Tiempos: `pkg_update` 2.16 s; `pkg_install_hello_cold` 140.2 s
    (`maint_pre` 22.3 s + `link` 106 s); `pkg_install_ripgrep_cold` 113.2 s
    (`delta_scan` 50.9 s + `link` 53.1 s); `pkg_install_git_deps_cold`
    121.3 s (`delta_scan` 57.1 s + `link` 56.8 s); `pkg_upgrade_noop` 20.6 s;
    `pkg_reinstall_hello` 4.5 s; `pkg_remove_ripgrep` 115.0 s;
    `pkg_install_ripgrep_warm` 111.9 s; `pkg_remove_hello` 112.5 s;
    `pkg_rollback` 117.1 s; `nix_profile_add_ripgrep` 110.3 s;
    `activation_activate` 42.2 s (`delta_scan` 39.0 s); `nix_store_gc`
    0.09 s. Cuello de botella medido: `delta_scan` + `link` de
    `termux-nix-activate` en bash (~50–110 s por transacción); siguiente
    optimización atacar el motor de activación.
  - M15 C real: primer run `49985344874` **FAILS=4** por error de sintaxis
    Nix (`dynamic attribute 'x86_64-android' already defined` por repetir
    `packages.${system}.*`); corregido en `8d5b5b3` (un attrset por clave
    dinámica). Run `49987384513` **FAILS=1**: el `nix build` del cierre del
    toolchain (35 paquetes) agotó los 1800 s sin salida (en
    `49985344874` el mismo paso había tardado 15 s; causa no determinada,
    posible descarga colgada); se baja el timeout a 1200 s con `-k 15` y se
    añade diagnóstico (`tail` del log, lista de paquetes, nº de paths del
    store) en `7aadf8f`; relanzado como `49993119778`, que volvió a colgar
    `nix build` en la sustitución directa (log: 11 paths/91.5 MiB desde la
    cache, sin progreso). Arreglo operativo en `1fc8155`: `ci/android-m15.sh`
    descarga narinfo+NAR con `curl` a una cache local `file://` y Nix importa
    de ahí (conserva `require-sigs`/firmas; 11 NARs en ~23 s; `nix build`
    35/35 en 5 s). Run `50001979347` siguió fallando en el build C real:
    `clang: unable to make temporary file: Permission denied` y
    `make: jobserver mkfifo ... Permission denied`; diagnóstico con
    `preBuild` (`50004368057`/`50005482660`): el directorio de build quedaba
    `dr-xr-xr-x` (0555) porque `unpack_one` hacía `cp -a src/. .` de un `src`
    directorio del store Nix (0555). Corregido en `6d8cba1`: `chmod -R u+w .`
    tras unpack y `TMPDIR`/`HOME` escribibles en `setup.sh`; `make` usa
    `--jobserver-style=pipe` (o sin `-j1`) para no crear FIFO jobserver.
    **Run `50007064564` (commit `6d8cba1`, bootstrap m13): success,
    `RESULTADO: FAILS=0`** — toolchain C (35 paquetes) materializado,
    sysroot/resource fusionados, `nix build` C real con `clang`/`binutils`/
    `make`/`lld`, ELF ejecuta sin `LD_LIBRARY_PATH` (`termuxpkgs-c-ok`) y sin
    `DT_RPATH`/`DT_RUNPATH` ajeno a `$ORIGIN`, más derivación trivial y
    `nix develop`. M15 C real validado en AVD x86_64; aarch64/teléfono
    pendientes.
  - Bootstrap m13 aarch64 reconstruido en run `50002005955` (commit
    `1fc8155`, `snapshot publicado verificado`, sha256 `e7a79a38…`, incluye
    fast path de activación y fixes del probe). Cronología de runs M15:
    ver arriba; `49985344874`/`49987384513`/`49993119778`/`49997171148`/
    `50001979347`/`50003302910`/`50004368057`/`50005482660` fallidos o con
    diagnóstico (causas documentadas y corregidas).
  - **Optimización de activación** (commits `9d3182a`, `a938195`, `4109379`;
    crítico APROBÓ tras corregir 3 hallazgos): `termux-nix-activate` añade
    fast path Python3 (`_nix_activate.py` encapsulado) para
    `generation_targets`/`journal_targets` y `link-fresh`/`link-delta` en
    lote (symlinks atómicos, dirs, records equivalentes del journal; casos
    especiales y fallback bash intactos; `TERMUX_NIX_ACTIVATE_PYTHON=0` o
    PATH sin python3 fuerza fallback; `TERMUX_NIX_ACTIVATE_PYTHON_LOG`
    permite a los tests afirmar que fast se usó). Correcciones del crítico:
    `realpath_f` fiel a `readlink -f` (colgante con padre inexistente/bucle
    -> None; test con postinst sin doble mantenimiento), `LD_LIBRARY_PATH`
    exportado antes del probe python, probe exige `os.path.realpath(strict=)`
    (Python ≥3.10). Tests: `test_activation` 63 OK (fast y fallback), más
    m13/bootstrap 116 OK. Bootstrap x86_64 m13 reconstruido en run
    `49997165808` (sha256 `79e88527…`, snapshot publicado verificado).
  - **Benchmarks reales post-optimización** (run `49997853197`, commit
    `4109379`, bootstrap m13 `79e88527…`, `RESULTADO: BENCH OK`):
    `pkg_update` 4.23 s; `pkg_install_hello_cold` **26.8 s** (antes 140.2;
    `link` 106→1.68 s); `pkg_install_ripgrep_cold` **33.6 s** (antes 113.2;
    `delta_scan` 50.9→21.9 s, `link` 53.1→0.51 s); `pkg_install_git_deps_cold`
    32.2 s (antes 121.3); `pkg_upgrade_noop` 23.8 s; `pkg_reinstall_hello`
    5.7 s; `pkg_remove_ripgrep` 32.2 s (antes 115.0); warm ripgrep 30.4 s
    (antes 111.9); `pkg_remove_hello` 31.8 s (antes 112.5); `pkg_rollback`
    27.8 s (antes 117.1); `nix_profile_add_ripgrep` 26.4 s (antes 110.3);
    `activation_activate` **5.86 s** (antes 42.2; `delta_scan` 39→1.57 s);
    `nix_store_gc` 0.11 s. Cuello restante: `delta_scan` 22–25 s (bucles bash
    sobre journal/b_files y realpath) y `unlink` 3.8 s; siguiente candidato
    si se busca instalación en <10 s.
  - `mode=bench`: script y modo existentes; ejecución pendiente (los
    timestamps del run `49957396505` ya dan medición real de AVD: pkg update
    4 s; pkg install/remove/rollback y nix profile add/remove/rollback
    ~1m53-2m37 cada uno, dominados por la activación en bash; `pkg install
    vim` superó 9 min antes de cancelar el run).

### Publicación concurrente x86_64/aarch64: colisión de assets (corregida)

- `publish` aarch64 run `49977161166` (post-bootstrap) success con snapshot
  `88a74861…`. `publish` x86_64 run `49977156836` falló al subir el índice:
  ambos cargaban con el mismo nombre `catalog.tsv`, `snapshot.json` y firmas
  al Release compartido `catalog-cache`; `gh release upload --clobber`
  concurrente devolvió HTTP 404/422 (`ReleaseAsset.name already exists`).
- Corregido en `d183eba`: los assets de metadatos raíz se suben como
  `catalog-<arch>.tsv(.sig)` y `snapshot-<arch>.json(.sig)`; el índice
  funcional `narinfo-index-<arch>.tar.gz` (consumido por Pages) y el
  histórico `catalog-snapshots` no cambian. Test estático en
  `tests/test_snapshot_update.py`.
- Reintento x86_64 run `49978100855`: **success** (validate, publish, pages,
  verify). Snapshot publicado x86_64 `e6c4c7ca…` (Pages y release root
  `snapshot-x86_64.json` coinciden).

## Sesión 2026-12-17 (2ª) — activación incremental, S2 real, M15 declarativo, M16 y consolidación M13

Objetivo: segunda pasada de rendimiento del motor de activación, M14 real
(clasificación/adaptación/P1), corregir la representación de derivaciones de
M15 (contexto de string y toolchain declarativo), M16 (comandos de flake,
lockfiles, publicación robusta/idempotente), fixtures M13 v1→v2/concurrencia/
conffiles y validación AVD/CI.

### Cambios integrados (commits `5488c45`..`a52e715`)

- **Activación (A)**: `scripts/termux-nix-activate` mueve `delta_plan`
  (journal, find de generación, targets old/new, prerm/postinst/upgraded/
  removed, oldcf) y `unlink` al fast path Python (`unlink-delta`), `link-delta`
  cubre `materialized`/`diverted`, orden determinista fast/fallback.
  Conffiles reales: unión desde `nix-support/control/conffiles` de los
  paquetes de la generación (buildEnv omite `nix-support/` en la raíz) en
  activación fresca, delta, obsoletos y `link-fresh`/`link-delta`. Fix de
  permisos: los conffiles copiados del store (0444) se instalan escribibles
  (`chmod u+w`), incluye `.dpkg-new`. Fallback bash intacto;
  `tests/test_activation.py` 69 OK en fast y fallback (paridad journal/
  efectos, fallo I/O, SIGKILL, dry-run, rollback, conffiles por paquete,
  origen 0444/0555).
- **Bootstrap**: `TERMUX_NIX_ACTIVATE_HOST_TOOLS=1` evita exportar
  `LD_LIBRARY_PATH=$PREFIX/lib` al ensamblar en runner Linux no-Android (las
  herramientas del host colisionaban con `libcrypto.so.3` x86_64 de Termux y
  fallaban con `libdl.so`); en dispositivo/AVD se mantiene el export.
- **M14/S2 (B)**: clasificador fail-closed de symlinks (interno/escape/
  colgante/ciclo/externo/prefijo/store; store colgante ⇒ `rebuild-required`),
  ignora `nix-support/termux-s2`. `scripts/s2-adapt.py`: copia determinista a
  nuevo store path (`nix-store --add`), staging escribible preservando
  ejecución, RUNPATH shebang/wrappers/textos acotados, metadata
  `termux-s2`; `scripts/gen-flake.py --autonomy-json` restringe
  `verified-s2` a `autonomous` con evidencia válida. `ci/s2-canaries.sh`
  (clasificación real desde la cache firmada) y `ci/android-s2.sh` (modo AVD
  `s2`: clasificación real + adaptación/P1 parcial con `env -i`, snapshot de
  `$PREFIX`, root Nix y GC).
- **M15 (C)**: `gen-flake.py` añade contexto de derivación a `outPath` de
  cada fachada (`builtins.appendContext` con `{ p.drvPath = { outputs = ["out"]; }; }`
  y `seq drvPathForced`), `meta`/`name` sin contexto; `nix/termuxpkgs`
  modela toolchain declarativo (`sysroot`, `resource-dir`, wrapper `CC`/`CXX`
  con `--sysroot`, `-resource-dir`, `-fuse-ld=lld`, `-fno-termux-rpath`;
  RUNPATH de libc++ al store; `setup.sh` con fases configure/CMake/Meson y
  `patchShebangs` genérico). `ci/android-m15.sh` sin prefetch manual ni
  sysroot/resource en `$HOME`; `NIX_CONFIG` conservador (`http2=false`,
  `http-connections=4`, `max-substitution-jobs=4`, timeouts/reintentos) y
  `timeout -k`; compara `.deb` nuevos contra la lista inicial del bootstrap
  (las semillas ya traen `.deb` como inputSrcs históricos).
- **M16 (D)**: `ci/flake-commands.sh` (metadata/check --no-build/lock/update/
  archive/init/new/pin), `ci/flake-remote.sh` (fixture multiarch
  git+file/tarball+file y `github:` opcional con SKIP honesto si la red o el
  rate limit lo impiden) y `docs/FLAKE-DESIGN.md` (diseño del flake agregador
  multiarch, inmutabilidad/retención).
- **M13 (E)**: `ci/android-full.sh` fase D con fixture real `foo` v1/v2
  (builder bash/coreutils del store), `pkg install/upgrade/rollback`,
  `nix profile upgrade --all/rollback`, conffile de usuario, GC de
  generaciones/cierres y concurrencia `pkg`+`nix profile` con `flock`.
- **CLI/teléfono (F)**: `ci/cli-compat.sh` (54 PASS/2 SKIP en CI),
  `dev/device-validate-m13.sh` (reanudable, setsid/log, sin root/builds;
  no ejecutado aún en teléfono: no había dispositivo conectado por `tx`).
- **CI/publicación (G)**: `scripts/publish-cache.sh` descargas/subidas con
  reintentos/backoff y verificación de tamaño/sha256/digest/tar, `rc=75` solo
  para fallo transitorio, reintento único del step `publish`; snapshot
  idempotente (conserva `generated`, mismo id y firma si no hay cambios);
  archivo histórico por sid con manifest/nix-cache-info/narinfo-index
  verificados; `impact.py`/`ci-plan.py`/workflows cableados para los scripts
  nuevos; `docs/REMOTE-CACHE.md` con política de retención honesta.
- **Docs/auditoría**: crítico modo A (`cb0335a`) y modo B (`cb0335a..1daeecd`)
  con hallazgos confirmados corregidos (fail-open symlink, `verified-s2`
  desde clases no verificables, reintento publish, snapshot no idempotente,
  aserción `.deb` trivial, estado Nix compartido en s2-canaries, symlink
  colgante, docs obsoletos).

### Ejecuciones CI/AVD verdes de esta ronda

| Run | Workflow/modo | Head | Resultado |
| --- | --- | --- | --- |
| `50139759319` | `flake-eval` x86_64+aarch64 | `6b5b992` | success: eval-smoke FAILS=0, flake-commands FAILS=0, flake-remote FAILS=0 SKIPS=0, cli-compat PASS=54 SKIP=2 FAIL=0, s2-canaries 13/13 |
| `50154723369` | `flake-eval` x86_64+aarch64 | `a52e715` | success (github input PASS; rate limit 403 tratado como SKIP en `a52e715`) |
| `50142857003` | `publish` x86_64 | `68112f9` | success, snapshot `b2f77fbf…`, `VERIFY-REMOTE-OK` |
| `50145382778` | `publish` aarch64 | `68112f9` | success, snapshot `2e9553ba…` unchanged/idempotente, `VERIFY-REMOTE-OK` |
| `50141910958` / `50141918414` | `bootstrap` x86_64/aarch64 (`m13`) | `494474f` | success (`77f7f708…` / `81c1deed…`) |
| `50152464626` / `50152471076` | `bootstrap` x86_64/aarch64 (`m13`) | `6a0318d` | success (`ce16af8f…` / `635adb06…`); incluye conffiles escribibles |
| `50147135411` | `android-emulator mode=bench` | `7d4a437` | success, `BENCH OK` |
| `50153305530` | `android-emulator mode=full` | `e2c9e5b` | success, `FAILS=0` (único SKIP: upgrade no-op base sin dos versiones; v1→v2 en fase D) |
| `50154403273` | `android-emulator mode=m15` | `1b075c1` | success, `FAILS=0` (CMake/Meson SKIP honestos: paquetes ausentes del catálogo publicado) |
| `50154588355` | `android-emulator mode=s2` | `abb08f7` | success, `FAILS=0`: clasificación real, adaptación/P1 parcial de ripgrep (env -i, snapshot `$PREFIX`, root/GC); sin `verified-s2` |

Runs de diagnóstico/fallo corregidos (no citar como verdes): `50137560762`
(aserción eval-smoke comparaba `inputs.drvs` con store dir; Nix 2.36 serializa
por nombre), `50138115036` (plantilla hardcodeaba x86_64; PATH de derivaciones
trivial en cli-compat), `50138879708` (`sh: mkdir not found` en derivaciones
triviales sin PATH), `50140110547` (bootstrap x86_64: LD_LIBRARY_PATH de
Termux secuestraba `libcrypto.so.3` en `sha256sum`), `50147120601`
(`nix build` colgado en red HTTP/2; corregido `http2=false` + `timeout -k`),
`50147127853` y `50150453960` (conffile 0444 no modificable; requiere bootstrap
con `fcb79b5`), `50147142150`/`50150461571`/`50151696335`/`50153312044`
(canario hello rebuild-required; staging 0444 para patchelf; RUNPATH store
confundido con prefijo mutable), y `50142864507` (solo deploy Pages falló de
forma transitoria; reintento `50145382778` verde). `50033366166` (publish
x86_64 cb0335a) fue `connection reset by peer` al bajar un tar, antes de los
reintentos actuales.

### Rendimiento de activación medido en AVD x86_64 (`mode=bench`)

| Operación | baseline `49985351993` | post fast-path `49997853197` | nueva `50147135411` |
| --- | ---: | ---: | ---: |
| `activation_activate` | 42.2 s | 5.86 s | **2.39 s** |
| `delta_scan` (transacción) | — | 21.9–25 s | **1.17–1.33 s** |
| `unlink` | — | 3.8 s | **0.21–0.23 s** |
| `link` | 53–106 s | 0.51–1.68 s | 0.89–1.95 s |
| `pkg_install_hello_cold` | 140.2 s | 26.8 s | 24.9 s (maint scripts 8.2+8.5 s) |
| `pkg_install_ripgrep_cold` | 113.2 s | 33.6 s | **8.27 s** |
| `pkg_install_git_deps_cold` | 121.3 s | 32.2 s | **9.76 s** |
| `pkg_remove_ripgrep` | 115.0 s | 32.2 s | **5.84 s** |
| `pkg_install_ripgrep_warm` | 111.9 s | 30.4 s | **7.05 s** |
| `pkg_remove_hello` | 112.5 s | 31.8 s | **5.41 s** |
| `pkg_rollback` | 117.1 s | 27.8 s | **4.07 s** |
| `nix_profile_add_ripgrep` | 110.3 s | 26.4 s | **3.98 s** |
| `pkg_update` | 2.16 s | 4.23 s | 4.11 s |
| `nix_store_gc` | 0.09 s | 0.11 s | — |

Times del AVD x86_64; no equivalen al teléfono real. Cuello restante:
`pkg_install_hello_cold` tiene `maint_pre`/`maint_post` ~8.2+8.5 s por
snapshot/diff de mantenimiento de scripts de paquetes del cierre (no es
`delta_scan`), y `pkg_upgrade_noop` ~22 s en plan de resolución. `hello` cold
incluye descarga/sustitución; `ripgrep`/`git` warm/cold rondan 7–10 s.

### Clasificación real S2 (run `50139759319`, ambas arquitecturas)

13/13 canarios presentes en cache firmada: `autonomous=0`,
`path-adaptable=2` (`ripgrep`, `zlib`), `rebuild-required=6`, `special=5`,
`wrapper=0`. Cambios respecto a clasificación previa: hello pasa a
`rebuild-required` por symlink colgante de docs (`share/doc/... -> LICENSES`)
fail-closed; `ripgrep`/`zlib` son adaptables. Sin `verified-s2`.

### M15 declarativo validado en AVD (`50154403273`, `1b075c1`)

`termuxpkgs` del commit, store inicial sin raíces del toolchain (solo
`libc++` como semilla runtime), `NIX_CONFIG` con `http2=false` y subset
conservador; `nix build path:$proj#native`, C real con biblioteca dinámica
(`tp-c` ejecuta sin `LD_LIBRARY_PATH`, RUNPATH solo `$ORIGIN`/store), C++ con
`libc++` (`tp-cxx` ejecuta sin `LD_LIBRARY_PATH`, RUNPATH al store), configure/
Makefile, `nix develop`; toolchain materializado automáticamente desde cache
firmada sin `.deb` nuevos (los 106 `.deb` previos son seeds del bootstrap).
CMake y Meson/Ninja omitidos honestamente: `cmake`/`meson` no están expuestos
en el flake publicado (catálogo sin sincronizar). aarch64 real/teléfono/16 KiB
siguientes.

### Limitaciones y deuda restante

- Teléfono físico aarch64 no conectado (`tx status`: sin dispositivo): falta
  ejecutar `dev/device-validate-m13.sh` y validar seccomp/SELinux reales con
  bootstrap `m13`; aarch64 real sigue pendiente.
- CMake/Meson/Ninja reales y `apps`/`templates` en AVD pendientes; `nix flake
  check` del catálogo se verificó `--no-build`; build de checks canarios no se
  ejecutó en AVD.
- Flake agregador remoto multiarch con `narHash` de snapshot y lockfiles
  contra snapshots publicados: diseño/pruebas de comandos en CI, publicación
  del agregador pendiente.
- `pkg_upgrade_noop` (~22 s) y `maint` de `pkg_install_hello_cold`
  (~16.7 s) son siguientes candidatos de rendimiento; no se tocó el frontend.
- `nix copy --sigs`, `nix-copy-closure`, `builders`/ssh sin entorno de dos
  máquinas; `store repair` validado solo en CI Linux con deriver trivial.
- Catálogo x86_64 incompleto (B16, ~1200 paquetes pendientes por deriva del
  índice APT); `octomap-static` no instalable; Android 15+ 16 KiB sin entorno.

## 2026-12-17 — Worktree wt/catalog: B16 brecha catálogo→flake y lotes

### Objetivo

Hacer visible y planificable la brecha x86_64 entre `catalog.tsv` y el flake
(647 mismatch + 7 dependencia no expuesta en el snapshot; 1964 entradas legacy
en checkpoint) sin compilar en local.

### Hecho

- `scripts/catalog-flake-gap.py`: categorías de gap, cierre de dependencias
  desglosado (gap/publicadas), lotes focalizados ≤40 con dependencias primero y
  cierres compartidos, `--priority` (cmake/ninja/neovim, compiladores, git y
  utilidades), `--print-batches`/`--batch`, `--out-json`/`--out-tsv`, probes
  `cmake`/`ninja`/`neovim` y `no-apt` para `meson`/`cargo`/`go`.
- Snapshot x86_64 analizado: 3064 paquetes, 2410 expuestos, 654 gaps
  (mismatch=647, dep=7); 17 lotes; `cmake` mismatch (lote 1), `ninja`/`neovim`
  expuestos, `meson`/`cargo`/`go` no existen como paquete suelto en APT.
- `scripts/catalog-checkpoint.py --verify-outputs` (opt-in): reconstruye
  `outPath` con `gen-flake.py` y marca `output-mismatch` incluidas legacy;
  sobre el snapshot pasa de 107 a 654 pendientes. Default sin cambios.
- `scripts/build-catalog.sh --verify-outputs`; `catalog.yml` acepta
  `packages_file` (lista por espacios/líneas/comas), `verify_outputs` y
  valida `catalog-flake-gap.py` + `tests.test_catalog_flake_gap`.
- Artefacto `ci/catalog-batches-x86_64.tsv` (17 lotes) y `docs/CATALOG-SYNC.md`.
- Run `50164235930` (consultado solo lectura) completó `catalog (x86_64)` con
  `--package "cmake cmake-curses-gui"`: construyó `cmake` drv
  `89gp2gp0…` → out `ldi561mz…` (coincide con la reconstrucción actual) y
  `cmake-curses-gui` out `bp96fkjp…`; release success, así que tras publicar
  el checkpoint nuevo ambos dejan de ser gap.

### Comandos y salida

- `python3 -m unittest discover -s tests` → `Ran 424 tests ... OK (skipped=1)`.
- `bash -n scripts/build-catalog.sh` → OK.

### Siguiente paso

Lanzar el lote priorizado 1 (sin `cmake`/`cmake-curses-gui`, ya construidos)
con `gh workflow run catalog.yml -f arch=x86_64 -f packages="..."` (ver
`docs/CATALOG-SYNC.md`); tras publicar, regenerar con
`scripts/catalog-flake-gap.py --priority --print-batches` sobre el snapshot
actualizado y seguir con los lotes 2..17.

## Sesión 2026-12-18 — 3ª optimización, S2 verificado, M15 publicado, M16 remoto y 16 KiB

### S2 reproducibilidad y binding (frente `s2-repro`)

- Builder S2 con **patchelf 0.19.3 binario estático x86_64 fijado por
  sha256** en `s2/packages.json` `hostTools` (`artifactSha256=38861b17…1667`,
  `binarySha256=3acab15a…ed56`, ruta absoluta en el prefijo falso); `.drv`
  declara pin `inputSrc` (`host-tool-patchelf.pin`), ruta, versión, sha256 de
  artefacto y binario; `s2-build.py` rechaza `auto`/PATH y verifica
  versión/pin/hash del binario antes de usarlo.
- Workflow `s2-package` descarga el binario estático fijado (no compila, no
  apt), valida el pin del flake, pre-realiza solo el cierre S1 y ejecuta
  **dos builds limpios** (store lógico y estado Nix nuevos) con
  `--option substitute false --option substituters ''` comprobando que el
  `outPath` S2 no existía antes; compara `outPath`/`NarHash`/clase y emite
  JSON con `narHash`, `recipeHash`, `transformHash`, `scriptSha256`,
  `hostTools`, `binding` y `reproducibility`.
- `verified-s2` ligado por `binding` al artefacto exacto con invalidación
  automática (outPath/NarHash/arch/versión/receta/transform/scripts/tools);
  `s2-verify.py` recalcula hashes de scripts/receta/transform y comprueba el
  binario real; `publish-s2.sh` rechaza `verified-s2` sin binding
  coincidente. Histórico `s2-ripgrep` run `50197791076` (publicado
  `50202187561`) queda **degradado a `static:autonomous`** por el cambio de
  receta/herramienta; `s2-zlib` queda `static:autonomous` tras corregir su
  `class` a `autonomous` (con patchelf 0.19.3 fijado; el run CI `s2-package`
  `50217416621` falló por exigir `path-adaptable`), sin evidencia inventada
  y pendiente de P1 nuevo.
- Vía rápida S2: `termux-nix s2 run/build/shell/install/remove/list` (perfil
  alterno `profiles/s2/<nombre>`, sin activar `$PREFIX`, rechaza `.`/`..`) y
  flake `s2Aliases.${system}` opt-in; S1 (`packages.${system}`,
  `catalog.tsv`, activación default) intacto.
- Tests locales: `tests.test_s2_packages`, `tests.test_s2_adapt`,
  `tests.test_gen_flake`, `tests.test_pkg_frontend`,
  `tests.test_m13_profile`, `py_compile`, `bash -n`, YAML OK.
- `ci/android-s2.sh`: fase **P1-publicado** añadida (eval/build de
  `termux#s2-ripgrep` del flake publicado, fixture `env -i`, `check_adapted`,
  referencias/cierre sin `.deb`, `nix store verify --sigs-needed 1` con
  SKIP honesto si no aplica, perfil alterno/rollback/remove, root temporal y
  GC existente conservando/ejecutando el output publicado; SKIP del bloque
  si el snapshot no expone el attr). Sin ejecución AVD/CI nueva aquí.
- Pendiente: lanzar `s2-package` para nuevos outPaths reproducibles (con
  zlib ya `autonomous`) y P1 AVD x86_64/P1-publicado sobre el artefacto
  exacto antes de declarar `verified-s2`; aarch64/16 KiB sin validar.

### Objetivo

Consolidar el bootstrap definitivo `m18`: medir la 3ª optimización de
rendimiento, cerrar P1/`verified-s2` según revisión crítica, validar M15
exclusivamente desde el flake publicado (Autotools/CMake/Meson + plantilla
Python), revalidar el flake remoto multiarch tras publicar y atacar Android
15+ con páginas de 16 KiB.

### Hecho y evidencia

- **Bootstrap m18**: x86_64 `397a4624…b004`, aarch64 `2d9bb67e…1094`
  (`bootstrap` `50199905451` aarch64 y previo x86_64; firma y `.sha256`).
- **Rendimiento (`mode=bench` `50194438466`, m18, `BENCH OK`, `FAILS=0`)**:
  `pkg_upgrade_noop` 0.370 s frío / 0.386 s caliente (antes 22.34 s);
  `pkg_install_hello_cold` 8.202 s (`maint_pre` 1.523 s + `maint_post`
  1.431 s; antes 24.87 s y 8.2+8.5 s); `activation_noop` 0.328 s
  (`noop_check` 0.169 s; antes 1.865 s); `pkg_install_ripgrep_cold` 6.565 s,
  warm 4.284 s, remove 4.268 s, `git_deps_cold` 7.519 s, rollback 5.235 s,
  `nix_profile_add_ripgrep` 4.697 s, `pkg_update` 4.335 s, GC 0.094 s.
- **S2 P1 completo (`mode=s2` `50197791076`, m18, x86_64 4 KiB,
  `FAILS=0`)**: `ripgrep` adaptado `autonomous` con referencias de grafo
  registradas/verificadas (`nix-store --register-validity --reregister` +
  `-q --references`), `rg` real en `env -i PATH=/system/bin`, `zlib` 1.4
  adaptada (`path-adaptable`) y `zlib` 1.3.1 construida en AVD
  coexistiendo con test C, perfiles alternos/rollback, GC adversarial,
  `$PREFIX`/store original intactos y `/nix/store` colgante rechazado.
- **`verified-s2` según crítico modo B**: solo `s2-ripgrep` queda
  `autonomous`/`verified=true` con evidencia `50197791076`,
  `verifiedArches=["x86_64"]` y `review`; `s2-zlib` sin verificar. Límite
  documentado: `patchelf` host 0.18.0 vs `inputDrv` 0.19.3 (sin
  reproducibilidad bit a bit prometida) y AVD x86_64 4 KiB. Snapshot x86_64
  `04bc74fc…` (`publish` `50199849778`) expone `s2-ripgrep` `verified-s2`;
  `s2-package` `50199845957` y `50202187561` success.
- **M15 (`mode=m15` `50198793747`, commit `f5ac066`, m18, `FAILS=0`)**:
  flake publicado `tarball+https`, `flake archive` + hash
  `lib.termuxpkgsBundle`, store inicial sin toolchain, `flake show
  --all-systems`, `flake check` con build real de checks canario, `nix run
  #hello`, plantillas C/Bionic, C++/libc++, Autoconf/Automake real, CMake
  real y Meson/Ninja real (receta `recipes.meson` 1.12.1 pin sha256 con
  python/ninja del catálogo), `nix develop`, `print-dev-env --json` (68
  variables), reutilización de store sin descargas/paths nuevos y sin `.deb`
  nuevos. `flake-eval` `50197160372` success.
- **Plantilla Python** (`6489b06`): `nix/termuxpkgs/templates/python/`
  con `buildPythonApplication`, entrada en `default.nix`/`gen-flake.py`,
  validación en `android-m15.sh` (wrapper sin `$PREFIX/lib` ni
  `/usr/bin/env`, ejecución con `termuxpkgs-python-ok`). Snapshot x86_64
  `a4601d25…` (`publish` `50202187637`, verify OK) incluye el árbol;
  `mode=m15` `50202722848` **success `FAILS=0`**: flake check real,
  C/C++/Autoconf/CMake, Meson/Ninja con receta `recipes.meson` (SKIP honesto
  del paquete meson ausente en APT), `print-dev-env` 68 variables,
  reutilización y plantilla Python (init+lock, wrapper sin `$PREFIX/lib` ni
  `/usr/bin/env`, ejecución `termuxpkgs-python-ok`).
- **Crítico modo B y wrapper Python**: hallazgos CONFIRMADOS corregidos:
  (1) el wrapper resolvía `$0`/`dirname` y fallaba por symlink; ahora usa
  `readlink` en bucle, se valida por symlink en `ci/android-m15.sh` y en
  `50209211898` **success `FAILS=0`** (snapshot `54c13c4d…`, hash
  `ce793313…`); `50207852502` falló por `${script%/*}` sin escapar en Nix
  (`a045b57` lo corrige con `''${...}`, test estático); (2) docs B16
  corregidos (15 lotes, 3 dep); (3) HANDOFF/ESTADO actualizados; (4) B22
  documenta que el fallback deja dirs internos del store posiblemente 0755
  (solo validación de ejecución, no store inmutable/GC); `flake search` del
  smoke 16 KiB usa el flake local del bootstrap; (5) `ci/flake-remote-official.sh`
  exige `templates.python` y está cubierto en tests estáticos.
- **M16 remoto**: `remote-flake` `50202849360` **`FAILS=0 SKIPS=0`** con
  agregador `c0c21666…` y snapshots `a4601d25…`/`79f753bf…` (firma, lock
  remoto con `narHash`, outPaths multiarch, tarball inmutable, `flake check
  --all-systems` real, legacyPackages/devShells/plantillas, recuperación
  histórica `04bc74fc…`, build x86_64 y actualización independiente aarch64).
  `ci/flake-remote-official.sh` exige también `templates.python`; re-run
  `50204027113` **`FAILS=0 SKIPS=0`** con agregador `edc856d7…` y snapshots
  `1c80bd8e…`/`79f753bf…` (histórico `a4601d25…`), plantillas
  `default/cxx/autotools/cmake/meson/python` PASS; revalidación tras el fix
  del wrapper Python: `remote-flake` `50210051238` **`FAILS=0 SKIPS=0`**,
  agregador `e16c22a3…`, snapshots `54c13c4d…`/`79f753bf…`, histórico
  `64c31ff3…` recuperado.
- **Android 15 / 16 KiB (B22)**: AVD API 35 `google_apis_ps16k`
  (`50199932278`) dio `PAGE_SIZE=16384`, pero Termux APK v0.118.3 crashea
  al cargar su `libtermux-bootstrap.so` 4 KiB (`dlopen failed:
  empty/missing DT_HASH/DT_GNU_HASH`, upstream termux-app#5156). Fallback
  `ci/termux-16k-extract.sh` + tar de dispositivo: `50201934411` falló al
  chocar con directorios 0555 del store en toybox tar; corregido en
  `1496327` (relaja modos de directorio en runner, restaura 0555 en paths
  de primer nivel del store). `50202656572` pasó páginas/ELF/Nix/prefetch/
  flake search y falló solo en red (`network access blocked` para el uid de
  com.termux); `50203978377` falló por `builtins.currentSystem` inexistente
  en Nix 2.36 (se usa `builtins.storeDir`); `50204613660` falló por carrera
  `files/home` sin crear. Run **`50205220141` success `FAILS=0`**:
  `PAGE_SIZE=16384`, 1502 segmentos ELF64 LOAD >=16 KiB, `nix`/`nix-store`
  2.36.0, prefetch local, `nix eval 1+1=2`, `builtins.storeDir` y flake
  search (flake local del bootstrap) PASS, con SKIP honestos de cache/flake
  remoto bajo `SMOKE_LOCAL_ONLY=1`. El fallback deja directorios internos
  del store posiblemente 0755 (validación de ejecución, no store inmutable).
  El flujo normal de Termux en 16 KiB sigue pendiente upstream; AVD x86_64
  emulado, no aarch64 real.
- **Catálogo B16**: lote priorizado 1 (39 paquetes, sin `cmake` ya
  construido) **success** en `catalog` `50201995056`: `construidos 39/39
  (fallidos 0)`, 37 paths nuevos, tar `catalog-cache-x86_64-133.tar.gz`
  (373.550.458 B); `publish` `50203067239` success, snapshot x86_64
  `1c80bd8e…` y flake publicado con **2453 paquetes expuestos** (antes
  2412; incluye emacs/nano/ffmpeg/openjdk-17/21/libjpeg-turbo/python-numpy).
  Lote parcial 2 (`catalog` `50204757651`, 11 paquetes) **success**:
  `construidos 11/11 (fallidos 0)`, 9 paths nuevos; `publish` `50205254288`
  success, snapshot x86_64 `aa5b28c3…` y **2466 paquetes expuestos**;
  brecha regenerada: 598 gaps (595 mismatch + 3 dep) en 15 lotes,
  `ci/catalog-batches-x86_64.tsv` actualizado.

### Comandos y salida

- `python3 -m unittest tests.test_termuxpkgs tests.test_gen_flake
  tests.test_remote_flake tests.test_s2_packages` → 72 tests OK (1 skip).
- `python3 -m unittest tests.test_ci_plan` → 31 tests OK.
- `mode=m15` `50202722848` → `RESULTADO: FAILS=0` (incluye plantilla Python).
- `mode=smoke` 16 KiB `50205220141` → **success, `FAILS=0`** (smoke local
  `FAILS=0` con 2 SKIP de red; `pagesize.log` `FAILS=0`, 1502 segmentos
  ELF64 >=16 KiB, `nix-store` 2.36.0).
- `remote-flake` `50204027113` → `RESULTADO: FAILS=0 SKIPS=0`; `catalog`
  `50201995056` → 39/39 construidos; `50204757651` → 11/11 construidos.
- `mode=m15` `50209211898` → **success `FAILS=0`** (wrapper Python por
  symlink PASS, snapshot `54c13c4d…`); `publish` `50208554143` success.
- `bash -n ci/android-m15.sh ci/termux-16k-extract.sh` → OK.
- `python3 scripts/termuxpkgs-hash.py nix/termuxpkgs` →
  `dd762fd4c48eb8038093fee39717306f43310d608e44c2cd51d8226ff7c9826a`
  (coincide con `termuxpkgs.sha256` del snapshot `a4601d25…`).

### Limitaciones y siguiente paso

- 16 KiB: bootstrap Nix validado en AVD API 35 (`50205220141`, `FAILS=0`;
  páginas/ELF/Nix/eval local, sin red); el flujo normal de la APK oficial de
  Termux en 16 KiB sigue bloqueado upstream (termux-app#5156).
- M15 Python validado (`50202722848` y `50209211898`, también por symlink);
  Node/Rust/Go/Java pendientes.
- Teléfono físico desconectado (`tx`: sin dispositivo): `pkg update` OK y
  quedó en `pkg install hello` en la ejecución previa; relanzar
  `dev/device-validate-m13.sh` (reanudable) al reconectar.
- B16: lotes 1 y parcial 2 publicados (`50201995056`/`50204757651`;
  snapshots `1c80bd8e…`/`aa5b28c3…`, 2466 expuestos); quedan 598 gaps
  (595 mismatch + 3 dep) en 15 lotes regenerados; seguir con
  `ci/catalog-batches-x86_64.tsv` y regenerar tras cada publicación.
- Carrera de rendimiento: `nix profile add` 4.7 s y `pkg install` cold
  6.5–8.2 s aún por encima del objetivo 1–3/1–5 s; siguiente candidato:
  `plan`/`delta_scan` (~1 s cada uno) y `link` (~0.8–1.5 s).

## Sesión 2026-12-18 (4ª): teléfono m18, S2 verificado, M15 lenguajes, B13/B14, 16 KiB master, B16 y release

### Objetivo

Consolidar Termux Nix como producto estable: validar el bootstrap m18 en
teléfono físico aarch64, resolver S2 reproducible/`verified-s2`, ampliar
termuxpkgs (Rust/Go/Node/Java), cerrar B13/B14, atacar 16 KiB con APK
Termux master en CI, recuperar B16 por lotes, optimizar activación y publicar
release estable con evidencia real.

### Hecho y evidencia

- **Teléfono físico aarch64 SM-G781U** (Android 13 SDK 33, aarch64,
  SELinux Enforcing verificado por `adb shell`, Seccomp 2, PAGE_SIZE 4096):
  instalado bootstrap m18 `2d9bb67e…1094` por swap firmado (prefijo anterior
  en `usr-n`, home conservado). `dev/device-validate-m13.sh --with-interrupt`
  (ampliado con `m18-bootstrap`, upgrade compartido, firmas, flake remoto y
  tiempos) pasada limpia **`RESULTADO: FAILS=0`** (63 PASS, 1 SKIP SELinux por
  permisos de app) en `$HOME/m18-validate/validate-clean.log`: `pkg
  update/install/remove/rollback`, `nix profile add/remove/rollback`,
  `pkg rollback`, `nix profile upgrade --all` sobre perfil compartido (rc=0),
  firmas de caché `--sigs-needed 1` (hello/ripgrep/jq), flake remoto
  `tarball+https` con `narHash` y `jq` desde cache firmada, SIGKILL a
  `pkg install git` + recuperación, `nix-store --verify --check-contents`;
  sonda syscall con letales confirmadas. Corregido bug de helper
  `pkg_has` (SIGPIPE con `pipefail`) en `dev/device-validate-m13.sh`,
  `ci/android-full.sh` y `ci/android-bench.sh` (`95998f5`). Benchmark físico
  m18 **`RESULTADO: BENCH OK`**: `pkg_update` 5.119 s, hello cold 27.446 s
  (`plan` 8.276/delta_scan 8.307/link 4.744/compact 3.562), ripgrep cold
  25.740 s, git deps cold 26.050 s, `pkg_upgrade_noop` 2.459/2.434 s,
  `pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s,
  `activation_noop` 1.539 s, GC 0.596 s (scripts del bootstrap m18; las
  optimizaciones de `5731c56` aún no están en ese binario).
- **Rendimiento** (`5731c56`/`2e08b70`): caché de `pkg_name`/`realpath_f`,
  `lstat` único, `known_dirs`, compact de journal en Python, unlink subset,
  `maint_any` dedupe, `sync_own_tools` sin catálogo forzado,
  `verify_transaction` cache, upgrade sin recarga de perfil; bench ampliado
  (perfil grande, neovim, rollback fixture, S2 rápido); revisión crítica
  aprobada; medición AVD pendiente.
- **S2 reproducible** (`1b34ddd`/`3d47a44`/`49ee00f`/`d1e68d6`/`7d1884c`):
  patchelf 0.19.3 estático fijado por `artifactSha256=38861b17…` y
  `binarySha256=3acab15a…` en receta, pin inputSrc, `.drv`, metadata y
  binding; doble build con `--option substitute false` y store/estado nuevos
  (`50218401752` success, `s2BuilderExecutedInBothBuilds=true`); `s2-ripgrep`
  re-declarado **`verified-s2` x86_64 4 KiB** (`7d1884c`) con P1 sobre el
  paquete publicado `50220527508` (`FAILS=0`, eval/build publicado, `rg` en
  `env -i`, refs/cierre sin `.deb`, firma, perfil alt/rollback/remove, GC) y
  revalidación `s2-package` `50222568419` (`S2 s2-ripgrep autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`). `s2-zlib` corregida a
  `autonomous` (`verified:false`, sin binding; P1 publicado funcional
  pendiente). `ci/android-s2.sh` añade fase P1-publicado; `termux-nix s2`
  y `s2Aliases` en flake.
- **termuxpkgs lenguajes** (`7e14176`/`72fa827`/`5dd8741`/`2fd56c4`/`482c483`):
  plantillas/ejemplos Rust/Cargo, Go, Node.js y Java/OpenJDK con lockfiles y
  vendor reales; `mode=m15` `50229981149` **success `FAILS=0`** sobre snapshot
  `01aca19b…` (`termuxpkgsSha256=06b47de1…`): C/C++/Autotools/CMake/Meson
  (receta 1.12.1)/Python/Rust/Go/Node/Java 21 y 17 ejecutan y verifican
  ELF/RUNPATH/wrapper; `npm` SKIP honesto (no expuesto). Fixes reales: Go
  TMPDIR/GOTMPDIR, `CGO_ENABLED=1`, escape Nix `''${CGO_CFLAGS:-}`, Node
  tarball base64/wrapper deps; diagnóstico de fallo `nix build` añadido.
- **B13/B14 remoto** (`44d7689`/`6dc34b8`/`cc6e6f9`/`0aca11a`/`5316e81`):
  auditoría fail-closed de retención (`audit-retention.py`, `prune-index`
  protegido atómico, pins con agregador), 404 esperado ≠ red en CI,
  snapshot firmado gateado; `remote-flake` `50219656058` **success
  `FAILS=0 SKIPS=0`**: agregador `4ffa70a3…` con snapshots `88fec2b9…`/
  `79f753bf…`, coherencia 4/4, lock con `narHash`, checks reales multiarch,
  par histórico expuesto `ruff 0.17.7` (`b2f77fbf…`) vs `0.17.8` vigente con
  lock bloqueado y materialización exacta desde store limpio, `git+https://`
  y actualización independiente aarch64; job de auditoría de retención
  ejecutado. Límites B13/B14 de hosting NAR siguen abiertos.
- **16 KiB / Android 15**: APK Termux master pineada `e2b18af…` compilada y
  verificada en CI (ELF LOAD >=16 KiB, bootstrap 2026.02.12-r1, zipalign);
  `ci/build-termux-16k-apk.sh`/`ci/verify-apk-16k.sh` y workflow inputs
  `termux_apk_source=release|master`; smoke con master `50217694942`
  **success `FAILS=0`** (`PAGE_SIZE=16384`, `manual=0`, arranque normal,
  Nix 2.36, prefetch, copy firmado hello, ejecución). `mode=full` con master
  (`50218435443`/`50225103074`): 69 PASS en Fases A/B/C (bootstrap normal,
  `pkg`/`nix profile`, rollback, nano, reinstall, upgrade no-op, perfil alt,
  `nix shell/run/search/eval/repl`, GC) y luego **kernel panic/reboot del AVD
  ps16k** en `nix flake check local trivial` (límite de emulación, no FAIL de
  aserción); `50219448508` falló por 429 de Maven Central (externo). Fallback
  `run-as` `50205220141` sigue verde; APK oficial v0.118.3 pendiente upstream.
- **AUDIT/16 KiB workflow fixes**: `31f5e6a` omite apt en smoke si el
  bootstrap master trae curl/libsqlite3 y valida índice apt.
- **B16 catálogo**: publicados lotes 1–10 (cada uno 40/40, 0 fallidos, 40
  paths nuevos): snapshots x86_64 `97b47953` (2509), `5faa98d4` (2549),
  `88fec2b9` (2589), `3d749964` (2629), `b0a13160` (2669), `f03a687d` (2709),
  `50288166` (2749), `79af581e` (2789), `709453f2` (2829), `748474fd`
  (`2f57f1c`; 2869 expuestos, **195 gaps mismatch, 0 dep, 5 lotes**; lote 10
  `50231006292`, publish `50232311147`, snapshot `748474fd`). Snapshot aarch64 actualizado
  `1773173c…` (`50230012487`) con nuevas plantillas/S2. Resto de lotes
  encolados en runner local (`b16-queue.sh`); lote 10 publicado (`748474fd`) y batch2 `50232435481` con catalog success (publish en curso); regenerar
  `ci/catalog-batches-x86_64.tsv` al cerrar.
- **Documentación y release**: auditoría transversal (`165e4f0`, `cd46ba5`,
  `4a8fecb`, `eb5eb9b`, `1a5462d`, `769942b`) separando histórico/vigente y
  actualizando matrices; pin `pins/termux-nix-v0.2.0-m18.json` (`0b2edc3`);
  release estable **`v0.2.0-m18`** publicada con 11 assets de m18
  (bootstraps x86_64/aarch64, manifiestos firmados, `.sha256`, script y
  claves).

### Comandos y salida

- `python3 -m unittest tests.test_s2_packages tests.test_s2_adapt
  tests.test_gen_flake` → 57 OK (antes de 7d1884c), luego 40 OK tras binding;
  `tests.test_termuxpkgs tests.test_gen_flake` → 38 OK (1 skip).
- `python3 -m unittest tests.test_remote_flake tests.test_retention_audit
  tests.test_snapshot_update tests.test_prune_index tests.test_ci_plan` → 78
  OK; `tests.test_activation tests.test_pkg_frontend tests.test_m13_profile
  tests.test_termux_link` → 151 OK (perf).
- `python3 -m unittest tests.test_s2_packages tests.test_remote_flake
  tests.test_flake_commands tests.test_termuxpkgs tests.test_cli_compat
  tests.test_catalog_flake_gap tests.test_termux_16k
  tests.test_retention_audit` → 137 OK (1 skip).
- CI: `s2-package` `50222568419` success; `mode=s2` `50220527508` success
  `FAILS=0`; `mode=m15` `50229981149` success `FAILS=0`; `remote-flake`
  `50219656058` success `FAILS=0 SKIPS=0`; `mode=smoke` 16 KiB master
  `50217694942` success `FAILS=0`; `catalog` `50231006292` 40/40 success;
  `publish` `50232311147` success; `mode=full` 16 KiB master
  `50225103074` 69 PASS + reboot del AVD al final.
- `python3 scripts/termuxpkgs-hash.py nix/termuxpkgs` → `06b47de1…` (snapshot
  `01aca19b…` coincide).
- `gh release view v0.2.0-m18` → 11 assets publicados.

### Limitaciones y siguiente paso

- `s2-zlib` sigue `verified:false` (P1 funcional específico sobre publicado
  pendiente); `verified-s2` solo `s2-ripgrep` x86_64 4 KiB, sin aarch64/16 KiB.
- 16 KiB: smoke master verde; `mode=full` completo bloqueado por kernel panic
  del AVD ps16k x86_64 en `nix flake check trivial`; aarch64 real/16 KiB y
  APK oficial Termux v0.118.3 (B22) pendientes.
- B16: los 195 gaps restantes (5 lotes) están encolados/ejecutándose; tras el
  último lote regenerar `ci/catalog-batches-x86_64.tsv` y actualizar conteos.
- Optimizaciones de rendimiento (`5731c56`) pendientes de medir en AVD/telefono
  y de entrar en un bootstrap nuevo; teléfono m18 validado.
- `s2-package` aarch64 aún degrada `s2-ripgrep` a `static:autonomous` (binding
  x86_64), coherente con la evidencia; ampliar S2 y P1 a aarch64/16 KiB.

## Sesión 4b (2026-12-18, cierre de sesión): B16 completo, bootstrap m19, S2 zlib, M15 npm, M16 AVD, evidencia del teléfono y diagnóstico 16 KiB

**Objetivo**: cerrar la cola B16 y dejar el estado vigente coherente:
catálogo x86_64 completo, bootstrap con optimizaciones medido en AVD, S2
zlib verificado sobre artefacto publicado, M15 npm validado, M16 remoto en
AVD, evidencia del teléfono archivada, B6 bloqueado con comando y diagnóstico
del kernel panic 16 KiB.

### Comandos y resultados

- **B16 cierre completo**: cola heredada y lotes focalizados restantes
  (`catalog` `50232435481`, `50234397855`, `50236453407`, `50239021113`
  → snapshot `947088fe…` 3047/17; `50240633849` idempotente 35 ya expuestos;
  `50241902982` 17 gaps php*/composer/phpmyadmin/pkgfile → publish
  `50242415340`, snapshot `487da0d0…` 3063/1; `50242999370` `atuin` 18.29.0
  por actualización del índice APT → publish `50243360464`, snapshot
  `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`,
  `generated 2026-12-18T06:54:37Z`). Regeneración offline con índice APT
  verificado + `catalog.tsv` publicado + `catalog-done-x86_64.tsv`:
  ```
  catalogo=3064 expuestos=3064 gaps=0 (mismatch=0 dep=0 absent=0 collision=0 other=0)
  lotes=0 max_batch=40 modo=priority
  ```
  `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9` (solo cabecera).
  Snapshot aarch64 `1773173c…`; agregador final
  `50b7fa7e92f2cd609cff8652e47b566a33e2c550b65261239d44c9244bcf12fb`.
  `octomap-static` sigue convertido pero no instalable aparte por la
  restricción `octomap (= 1.10.1)` vs 2.0.1 (no es gap del flake).
- **S2 `s2-zlib` `verified-s2` x86_64 4 KiB**: binding verificado contra build
  reproducible `50222568419` (`outPath i1wq6hq6…-termux-s2-zlib-1.4-x86_64`,
  `narHash sha256:0fgf8m0g…`, `recipeHash 83c85d74…`, `transformHash
  23f1f0de…`, scripts y patchelf 0.19.3). P1 funcional publicado en AVD
  **`50240735426` success `FAILS=0`** (log archivado
  `docs/evidence/m19/s2-p1-zlib-50240735426.log`): eval/build de
  `termux#s2-zlib`, `lib/libz.so.1.4`, test C roundtrip en `env -i`,
  referencias/cierre con origen S1 sin `.deb`, firma `--sigs-needed 1`,
  perfil alterno add/rollback/remove, GC con root y re-ejecución tras GC.
  Receta actualizada en `12a0888` (crítico modo B: APROBAR CON CONDICIONES,
  aplicadas: refs falla si origen vacío, GC root con `bad`, `$sys` de m16
  normalizado). Re-ejecución `s2-package` **`50242401836` success**:
  x86_64 `s2-ripgrep` y `s2-zlib` `verified-s2` con
  `bindingMatches=true`, `bindingMismatches=[]`; aarch64 `static:autonomous`.
- **Bootstrap m19**: `bootstrap` x86_64 `50243925389` success y aarch64
  `50244317067` success (commit `6f9cd41`; manifiestos con
  `termux-nix 412.6f9cd41584fb`). Hashes:
  x86_64 `eeebbea2100a4d66fc694c2706c1aa5b2c4a0e6d03c01d48405da10ca774825f`
  (113,939,258 B); aarch64
  `65e1d4c91f6d1b57a414b617c015c823699b5b9e325c9be6655a0f065ec6c216`
  (111,909,394 B); firmas de manifiesto verificadas con
  `catalog-metadata.pub.pem`. Release estable `v0.2.1-m19` publicada y pin
  `pins/termux-nix-v0.2.1-m19.json` (agregador `50b7fa7e…`, snapshots
  `9ae1aa95…`/`1773173c…`, expira 2027-12-18); `v0.2.0-m18` intacta.
- **AVD x86_64 con m19**:
  - `mode=bench` **`50244985688` success `BENCH OK`** (log/TSV en
    `docs/evidence/m19/`): `pkg_update` 3.847 s, `pkg_install_hello_cold`
    7.857 s (`maint_pre` 1.454 + `maint_post` 1.371), `pkg_install_ripgrep_cold`
    4.117 s (`plan` 0.505/`delta_scan` 0.509/`link` 0.737/`compact` 0.228),
    `pkg_remove_ripgrep` 3.025 s, `pkg_rollback` 2.322 s,
    `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s,
    `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s, perfil grande
    117 paquetes (neovim 7.579 s) y fixture v1/v2 (4.396/2.416 s). Mejora
    clara frente a m18 (`hello_cold` 8.202→7.857, `ripgrep_cold` 6.565→4.117,
    `profile_add` 4.697→2.447, `rollback` 5.235→2.322).
  - `mode=m15` **`50244989868` success `FAILS=0`** (log en
    `docs/evidence/m19/m15-50244989868.log`): flake publicado snapshot
    `9ae1aa95…`, C/C++/Autotools/CMake/Meson/Python, Rust, Go, Node, Java
    21/17; **npm del flake publicado** (`12.2.3`): `--version`, instalación
    offline `ms 2.1.3` y ejecución con node (`npm-ms-ok`). Antes
    `50242018101` falló solo el bloque npm (`FAILS=2`) por `LD_LIBRARY_PATH`
    de `node` (`libcares.so`), corregido en `2a308b1`/`6f9cd41`.
  - `mode=s2` **`50244994748` success `FAILS=0`** (P1/P1-publicado ripgrep y
    zlib; log en `docs/evidence/m19/s2-50244994748.log`).
  - `mode=remote` **`50246023583` success `FAILS=0`** (agregador
    `50b7fa7e…`: latest/tarball sha256, metadata/archive/show
    --all-systems, hello build+ejecución+firma, `flake.lock` de proyecto
    externo con 3 `narHash`; log en `docs/evidence/m19/m16-50246023583.log`).
    Antes `50244999497` falló solo por exigir `legacyPackages` en
    `nix flake show --json` (Nix no los lista), corregido en `ca181e0`.
  - `mode=full`: `50244981877` terminó 1 FAIL en restauración de Fase E
    (`$PREFIX/bin/foo` quedó foo-2 en vez de foo-1). Causa: si un SIGKILL deja
    el enlace en B y el journal en A, los atajos `old == source`/`cur ==
    source` del motor (Python y bash) no sanaban el journal; corregido en
    `scripts/termux-nix-activate` con tests de regresión y la restauración
    del guion usa la generación real del perfil. Re-ejecución **`50247576991`
    success `FAILS=0`** (193 PASS, 2 SKIP; log
    `docs/evidence/m19/full-50247576991.log`, sha256 `fab28606…faa23`).
- **Diagnóstico 16 KiB**: `mode=full` master `50241136261` con `-memory 3072`
  falló antes de la matriz por `lowmemorykiller: Kill 'com.termux'` (rss
  119 MB) al arrancar; workflow ajustado a `-memory 6144`, 30 s de
  asentamiento y `-show-kernel` en AVD 16 KiB (`afae2db`). `50241988373`:
  **69 PASS** Fases A/B/C y **kernel BUG** `mm/internal.h:1340` en
  `vma_expand` ← `setup_arg_pages` ← `load_elf_binary` ← `execve` de `bash`
  en `nix flake check local trivial`, kernel
  `6.6.50-android15-8-g8adecb593e9b-ab12525588` con `page_shift=14`;
  `dmesg` denegado por SELinux. Evidencia en `docs/evidence/16k/`
  (`panic-50241988373.txt`, `full-50241988373.log`,
  `pagesize-50241988373.log`). No se declara PASS del full completo en
  16 KiB; B22 upstream sigue abierto (APK oficial v0.118.3 y aarch64 real
  16 KiB pendientes).
- **Teléfono físico y B6**: evidencia m18 archivada en `docs/evidence/m18/`
  (`validate-clean.log` sha256 `05b3e70b…`, `bench.log`/`bench.tsv`,
  `syscall-probe.json`). Comprobación de disponibilidad al cierre:
  `adb devices -l` vacío y `tx status` → `tx: no hay dispositivo adb online`
  (`docs/evidence/m18/phone-unavailable-2026-12-18.log`, 06:27Z). B6
  (`scripts/device-validate.sh`), M15/16 KiB y benchmark m19 en teléfono
  quedan **BLOQUEADOS por hardware no disponible**, con comando exacto de
  reanudación en `BLOCKERS.md` B6.
- **B13/B14/B18/B19/B21/B2**: B13/B14 abiertos como límites de
  infraestructura (auditoría/retención ejecutadas en `50219656058`); B19
  mitigado por lote (`cache-validate.py`; publicaciones
  `50239934501`/`50241299372`/`50242415340`/`50243360464` success con
  `verify`, sin identificar el tar histórico); B18 cerrado con riesgo
  residual; B21 mitigado en CI AVD; B2 abierto (`sandbox=false`, ADR-0005).
- **Tests**: `python3 -m unittest discover -s tests` → **Ran 546 tests,
  OK (skipped=1)**; `bash -n` de scripts; `lint` success en los commits
  integrados.

### Fallos, causa raíz y limitaciones

- **B16**: `atuin` apareció como gap residual al actualizarse el índice APT
  durante la sesión (`18.28.0-1`→`18.29.0`); resuelto con lote focalizado
  `atuin`.
- **M15 npm**: `node` S1 del catálogo necesita su cierre en
  `LD_LIBRARY_PATH` (`libcares.so`); el script ahora calcula `nix path-info
  -R` y lo pasa a node/npm.
- **M16**: `nix flake show --json` no lista `legacyPackages`; el script exige
  packages/apps/devShells/checks/templates y valida legacyPackages vía
  eval/lock. `nix flake archive` materializa el path (metadata no).
- **16 KiB**: OOM/lmkd con 3072 MB se corrigió con 6144 MB + asentamiento; el
  kernel BUG de `vma_expand` bajo `page_shift=14` es de la emulación x86_64
  16 KiB (no del producto).
- **Teléfono**: desconectado a propósito; no se inventan mediciones.

## Sesión M20 (2026-12-18, cierre documental): ecosistema S2 Fase A, catálogo, compat externa, transacción, 16 KiB y dry-run

**Objetivo**: documentar el corte M20 (base `main` `789c24c`, rebasado sobre
`main` `b431e14`) con evidencia verificable y honesta, sin tocar
código/workflows/site/pins/recetas y sin declarar PASS/verificaciones que no
tengan log. La Release estable `v0.2.1-m19` y su pin permanecen intactos.

### Commits del corte M20 (base `73afef8`; rebase documental sobre `main` `b431e14`)

- `36759b1` feat(activate): fallos deterministas por fase y recuperación
  Python/Bash (`TERMUX_NIX_FAULT_AT`, 13 puntos SIGKILL; `tests/test_activation.py`).
- `18df88e` feat(s2): `scripts/s2-plan.py`, `scripts/s2-align.py`,
  `s2/candidates.json`, `ci/s2-canaries.sh` con `--candidates/--candidates-csv`.
- `4e4747b` docs(b6): validación por TX sin `run-as` y sonda shebang `execve`
  directa (`scripts/device-validate.sh`, `dev/device-next-steps.md`).
- `91fd57e` ci(android-emulator): `api_level` decimal, `kernel=`/`fingerprint=`
  y fail-closed kernel/lmkd 16 KiB (`docs/16K-EMULATOR.md`).
- `013f9b6` docs(site): rediseño integral de la documentación oficial.
- `4cb7c65` feat(compat): `scripts/compat-audit.py` + tests +
  `docs/EXTERNAL-COMPATIBILITY.md`.
- `0ae7c9e` feat(catalog): `scripts/validate-catalog.py`, `catalog/canaries.json`,
  `catalog/known-issues.json`, `tests/test_validate_catalog.py`.
- `e5fb2f9` fix(catalog): `catalog-tsv` real para versiones legacy, `openssh` y
  `storePath`.
- `210f249` feat(cache): `scripts/cache-reachability.py` dry-run y candidatos
  huérfanos.
- `789c24c` fix(cache): agregador protege `tarball.url`/`flake.url` y acepta
  `remote-flake.json` sin tarball.
- `6ac84b9` test(cache): cota RSS anti-amplificación 160 MiB compatible con
  runners (mismo parche que `54cfd4e`; `tests/test_cache_reachability.py`).
- `69f8dca` ci(android-emulator): userdata AVD 4 GiB (`disk.dataPartition.size=4096M`,
  cache v2, `-wipe-data`) y log `df /data` para 16 KiB; `docs/16K-EMULATOR.md`
  con el resultado de `50363603389` (fallo de entorno, no PASS).
- `f20c3e2` ci(16k): workaround `hasReadColorBufferDma`
  (`-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator` para
  API>=36/16k), `avd-config.log` con `target=`, scan fail-closed ampliado para
  `mapper.ranchu: Assertion failed`/`hasReadColorBufferDma`; doc con
  `50365998007` y URLs Google Issue Tracker 546200928/557246813.
- `264d6b5` + `c0676f5` + `488e68c` ci(16k): para API decimal `Create AVD`
  resuelve `avdmanager` de `cmdline-tools` >=23/24 (busca existente,
  `sdkmanager --install "cmdline-tools;24.0"` o fallback zip oficial
  `commandlinetools-linux-17093898_latest.zip` con `chmod +x` tras extracción
  Python), cache `avd-v3`, registra `CMDLINE_TOOLS_REVISION`/`AVDMANAGER`/
  `AVD_IMAGESYSDIR`/`AVD_TARGET` en `avd-config.log` y valida sysdir/target
  (AVISO solo `target=android-0` o sysdir ausente/incorrecto); mantiene flags
  de features/partición 4096/`-wipe-data`/gpu/`-show-kernel`/memoria/`-accel`;
  API33/4k sin descargas; doc con run `50368296283`; crítico modo B aprobó
  condiciones.
- `60ddd35` fix(ci): parser config.ini admite espacios alrededor de `=` en
  sysdir/target; `69d2f9b` ci(16k): SystemUI deshabilitado en AVD headless
  API36+, esperas estables y reintento install (cache v4; doc con run
  `50371149105` y mitigación; 69 PASS/0 FAIL y timeout 124 en `50373734861`).
- `df8bf28` + `a16b065` + `b431e14` feat/fix(catalog):
  `scripts/recover-catalog-deps.py` (+ `tests/test_recover_catalog_deps.py`,
  30 tests OK, crítico APROBAR): recupera deps legacy/stale desde
  `catalog.json` de `termux-flake.tar.gz` publicado, con fallback de otra
  arquitectura y `--skip-fallback-conflicts`; integrado en `main` `b431e14`.

### Comandos y salida real

- En el worktree de documentación:
  `python3 -m unittest tests.test_validate_catalog tests.test_compat_audit tests.test_s2_plan tests.test_s2_align tests.test_cache_reachability`
  → `Ran 93 tests in 24.935s` / `OK` (32+23+9+11+18).
- `python3 -m unittest tests.test_s2_packages tests.test_s2_adapt tests.test_gen_flake tests.test_s2_plan tests.test_s2_align`
  → `Ran 77 tests in 12.352s` / `OK`.
- Sesión M20 registrada: 139 tests de módulos nuevos + `FaultInjectionTests`
  OK en 57.7s; `tests/test_activation.py` 126 tests con 8 fallos Bash
  preexistentes de `NoopFastPathTests` comparados contra baseline `73afef8`
  (no se ocultan ni se presentan como PASS).
- Catálogo real publicado (`catalog-done-*.tsv` + `narinfo-index-*.tar.gz` de
  la release `catalog-cache` + `catalog.tsv`):
  - `--only` 29 canarios x86_64: `rc=0`, `ok=true`, `errors=0`,
    `contradictions=0`, `27 installable + 2 autonomous-verified` (`ripgrep`,
    `zlib`); informe `docs/evidence/m20/validate-catalog-canaries-x86_64.json`
    (sha256 `301d2a8699b7b711fe3a722fbf47b0d23b017fa596e8121aba6a6dfcede6a00f`).
  - `--only` 29 canarios aarch64: `rc=0`, `ok=true`, `errors=0`,
    `contradictions=0`, `27 installable + 2 published` (`golang`, `jq`),
    `0 autonomous-verified`; informe
    `docs/evidence/m20/validate-catalog-canaries-aarch64.json` (sha256
    `b7ff4d4bb52d34cc7b1e2a2798dc3fac92c697dea170e42db194b54c8841e810`).
  - completa x86_64: `rc=1`, `ok=false` fail-closed, `selected=3064`,
    `by_state`: `installable=1744`, `published=1317`, `autonomous-verified=2`,
    `incompatible=1` (`octomap-static`), `errors=17`
    (`cierre-no-verificable` por dependencias legacy de 3 columnas sin
    metadatos, p. ej. `abduco`→`dvtm`), `contradictions=0`; resumen
    `docs/evidence/m20/validate-catalog-full-x86_64-summary.json` (informe
    original 4,602,782 B sha256
    `03fb330478bedec5c4583bd11d3d69d613337c1ceb2524936a3aeab38f9c44a5`, no
    versionado).
- Alcanzabilidad real dry-run (`scripts/cache-reachability.py`): 3 índices
  narinfo (`x86_64` `9ae1aa95…`, `aarch64` actual `25065588…`, `aarch64`
  histórico pin m19 `1773173c…`), inventario 9971 assets, pin
  `pins/termux-nix-v0.2.1-m19.json`, agregador `latest.json`, snapshots
  actuales: `rc=0`, `ok=true`, `dry_run=true`, `delete_capable=false`,
  `store_paths_total=9966`, `store_paths_protected=9966`,
  `store_paths_unreachable=0`, `nars_total=9971`, `nars_reachable=9966`,
  `nars_protected=5`, `nars_unreachable=0`, `nars_candidate_orphans=0`,
  `candidates_total=0`, `hashes.candidates_sha256=4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`,
  `hashes.report_sha256=c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5`
  (sha256 del fichero original `report.json` de 22,950,720 B:
  `5e30ad57fed0ecda8b44465df54a39f870727e2cc588a6b316ae41df99971b62`);
  resumen compacto `docs/evidence/m20/cache-reachability-dry-run.json`.
- `sha256sum docs/evidence/m20/validate-catalog-canaries-x86_64.json
  docs/evidence/m20/validate-catalog-canaries-aarch64.json` → hashes arriba
  (`301d2a86…`, `b7ff4d4b…`); resúmenes nuevos
  `validate-catalog-full-x86_64-summary.json` sha256
  `a913b2a12975f9a3e0ef05ba987b84d5c1b4ec77a455b24ffb1bb34c856e6e12` y
  `cache-reachability-dry-run.json` sha256
  `a6438ca53705dcff1c81c7fce14bc21ae3a08c341cb5ea0455e5fbe27840263c`.
- Documentación creada/actualizada: `docs/M20-ECOSYSTEM.md`,
  `docs/evidence/m20/README.md` + 16 ficheros de evidencia (incluidos
  `pagesize-16k-50363603389.log`, `interim-16k-50363603389.txt`,
  `pagesize-16k-50365998007.log`, `interim-16k-50365998007.txt`,
  `pagesize-16k-50368296283.log`, `avd-config-50368296283.log`,
  `interim-16k-50368296283.txt`, `full-50373734861.log`,
  `pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
  `termux-install-50373734861.log` e `interim-16k-50373734861.txt`),
  `README.md`, `HANDOFF.md`, `PROGRESS.md`, `BLOCKERS.md`,
  `docs/EXTERNAL-COMPATIBILITY.md`, `docs/CATALOG-SYNC.md`,
  `docs/REMOTE-CACHE.md`, `docs/S2-PACKAGES.md`, `docs/S2-AUTONOMY.md`,
  `docs/COMPATIBILITY.md` (cita B6 corregida y filas M20),
  `docs/TESTING-MATRIX.md`, `docs/TESTING-RESULTS.md`,
  `docs/ANDROID-VALIDATION.md`, `docs/16K-EMULATOR.md`.

### CI y estados al corte (rebase sobre `main` `b431e14`)

- `lint` `50363543873` sobre `789c24c`: **failure solo por umbral RSS** del
  test `test_tar_sparse_s_y_pax_sparse_rechazados` (`66992KB` vs `65536KB`),
  corregido en `6ac84b9` (cota 160 MiB, parche `54cfd4e`) y `lint`
  **`50364392000` success** sobre `6ac84b9`; `lint` **`50365987903` success**
  sobre `69f8dca`; `lint` **`50368287729` success** sobre `f20c3e2`; `lint`
  **`50373726438` success** sobre `69d2f9b`. `50371138721` sobre `488e68c`
  queda histórico sin resultado final informado en este corte. `main`
  `b431e14` (recovery integrado) tiene el siguiente lint/CI pendiente de
  lanzar al integrar recovery. `flake-eval`/`s2-package`/`pages` ya verdes
  sobre `013f9b6` (`50358528528`/`50358528527`/`50358528686`; `lint`
  `50358528481`), sin relanzarse en pushes posteriores. Canarios AVD
  `mode=canaries` en worktree pendiente de crítica/integración; no se declara.
- Experimento 16 KiB: `50363603389` failure de entorno (`/data` ~800 MB;
  logcat con 4 líneas `hasReadColorBufferDma`; sin kernel BUG/panic);
  `50365998007` failure de entorno/emulador por assert
  `mapper.ranchu`/`hasReadColorBufferDma` (userdata 4 GiB; `Broken pipe (32)`
  al instalar; workaround `f20c3e2`); `50368296283` flags de features
  overridden disabled (`emulator.log:6-7`), persiste el assert (4 líneas
  logcat), `AVD_TARGET=unknown` (causa probable cmdline-tools rev 12.0; fix
  `488e68c`); `50371149105` cmdline-tools 24.0/target `android-36.1`/sysdir
  OK, `/data` 5.8G/4.8G libres, pero persiste assert y crash-loop de
  `system_server` (`Install Termux` falla; scan rc=1; mitigación SystemUI
  deshabilitada/esperas/cache v4 en `69d2f9b`).
- **`50373734861`** (sobre `69d2f9b`, API 36.1, `mode=full`, 16k, bootstrap
  m19, APK master `e2b18af…`, `release_tag=m19`): **failure final timeout 124,
  NO PASS**. Arrancó con `PAGE_SIZE=16384`, kernel
  `6.12.38-android16-5-gbb9513914902-ab13996879`, sdk=36/release=16,
  `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, sysdir
  correcto, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`,
  `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb install` intento 1
  `Success` (`docs/evidence/m20/termux-install-50373734861.log`), pagesize/Nix
  2.36/ELF LOAD>=16 KiB PASS. `full.log` **69 PASS, 0 FAIL** hasta
  `nix store gc`/nano/hello y cuelgue en `nix flake check local trivial`;
  `emulator.log` con WARNING kernel `maple_tree.h:748` en
  `commit_merge`/`vma_shrink`/`expand_downwards` durante `execve` de `bash`
  (PID 28010; `vma_expand`→`relocate_vma_down`→`setup_arg_pages`→
  `load_elf_binary`), típico de emulación x86_64 `page_shift=14` (familia del
  BUG anterior, ahora WARN en 6.12.38) y timeout 124. `logcat.txt` con 1
  assert `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan fail-closed
  rc=1); sin kernel BUG/panic. **No es fallo de Nix/Termux Nix; no hay PASS
  16 KiB; aarch64 físico sigue sin evidencia.** Evidencia archivada:
  `full-50373734861.log` (10104 B sha256 `d2cca26e…21c52`),
  `pagesize-16k-50373734861.log` (1091 B sha256 `c789efc1…92ad84`),
  `avd-config-50373734861.log` (423 B sha256 `278196c1…4eef6a`),
  `termux-install-50373734861.log` (66 B sha256 `e415db2d…70e0f5`) e
  `interim-16k-50373734861.txt` (2181 B sha256 `aac807fb…a4a118a`).
- **Cierre B22**: emulación x86_64 16 KiB defectuosa en el kernel (BUG/panic
  6.6.50 API35; WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1); **no
  bloquea release 4 KiB**; APK oficial v0.118.3 y aarch64 físico 16 KiB
  pendientes upstream.
- **Recovery de deps legacy** (`df8bf28`/`a16b065`/`b431e14`, crítico
  APROBAR, 30 tests OK): x86_64 recupera 1301 legacy + 3 stale
  (`asciidoc`/`mycli`/`python-ctranslate2`) ⇒ validación **0 errores, 3061
  installable, 1 incompatible (`octomap-static`), 2 autonomous-verified, 0
  published** (report sha256 `f3a5ee5a…0442d6`, TSV `ec1e974a…d8e17da`,
  validate `b6003e7e…bfc48388`); aarch64 con `--fallback-flake-tar` x86 y
  `--skip-fallback-conflicts` recupera 152 (144 legacy+8 completos) ⇒ **0
  errores, 3067 installable, 1 incompatible, 1 published (`gitea` conflicto
  real catalog-tsv 28.5.0 vs fallback/checkpoint 28.4.0)** (TSV
  `f4392270…0adadba`, validate `497c8b1f…a8b251bb7bc582`, report
  `238da472…8848f8f`). Causa de los 17: 14 paquetes dependían de 11 legacy
  sin deps y 3 tenían deps stale; método sin rebuild con `catalog.json` de
  `termux-flake.tar.gz` publicado; sin publicar. Detalle en
  `docs/CATALOG-SYNC.md`.
- Dispatch accidental `50363572856` con `release_tag` erróneo (`m20exp`)
  cancelado.

### Fallos, causa raíz y limitaciones

- **Recovery de deps legacy**: resuelve los 17 errores del validador completo
  (14 paquetes dependían de 11 legacy sin deps `googletest`, `dvtm`,
  `docbook-xsl`, `miniupnpc`, `librevenge`, `libclc`,
  `python-pycryptodomex`, `python-numpy`, `natpmpc`, `libdvbcsa`, `libasio`;
  3 stale `asciidoc`→`docbook-xsl`, `mycli`→`python-pycryptodomex`,
  `python-ctranslate2`→`python-numpy`). x86_64 0 errores/3061 installable;
  aarch64 0 errores/3067 installable/1 published `gitea` (conflicto real
  28.5.0 vs 28.4.0). No se publica nada ni se inventan metadatos; `sha256`
  de legacy recuperada queda vacío y `conv=deps-recovered-catalog-json`.
- `compat-audit.py`: solo tests locales Python; no hay `nix` en este host, no
  se ejecutó `nix derivation show`/build real/AVD; límite de rutas pegadas a
  bandera (`-I/bin/sh`) documentado en `docs/EXTERNAL-COMPATIBILITY.md`.
- B6 sigue **BLOQUEADO** por hardware no disponible (`tx status` offline, sin
  medición nueva en teléfono; `adb devices -l` vacío / `tx: no hay dispositivo
  adb online` en el corte previo).
- **16 KiB**: los runs `50363603389` (`/data` ~800 MB), `50365998007` (assert
  `hasReadColorBufferDma`), `50368296283` (flags overridden disabled,
  `AVD_TARGET=unknown`), `50371149105` (cmdline-tools 24/target OK pero assert
  y crash-loop `system_server`) y `50373734861` (**69 PASS, 0 FAIL** y cuelgue
  en `nix flake check local trivial` por WARNING kernel `maple_tree.h:748`,
  timeout 124) son **failure de entorno/emulador, no PASS**; ninguno tuvo
  kernel BUG/panic. No es fallo de Nix/Termux Nix; emulación x86_64 16 KiB
  defectuosa en kernel; no bloquea release 4 KiB; aarch64 físico/APK oficial
  pendientes upstream (B22). El extracto `panic-50241988373.txt` contiene
  `vma_expand`/panic pero no la línea `mm/internal.h:1340` (diagnóstico
  reportado, ver `docs/16K-EMULATOR.md:21-57`).
- `lint` `50363543873` falló solo por umbral RSS del test
  `test_tar_sparse_s_y_pax_sparse_rechazados` (`66992KB` vs `65536KB`),
  corregido con cota 160 MiB en `6ac84b9` (parche `54cfd4e`); `lint`
  `50364392000` success sobre `6ac84b9`, `50365987903` success sobre
  `69f8dca`, `50368287729` success sobre `f20c3e2` y `50373726438` success
  sobre `69d2f9b`; `main` `b431e14` recovery integrado pendiente de lint/CI.
- `s2-plan.py`/`s2-align.py` no generan derivaciones ni verifican runtime;
  no hay `verified-s2` nuevos ni conversión masiva.
- `cache-reachability.py` es solo dry-run sin borrado; no sustituye la
  retención/GC ni cierra B13/B14. No se borran ni automatizan NAR.

### Siguiente paso

- Follow-up final con canarios AVD `mode=canaries` (worktree pendiente de
  crítica/integración; no declarar), release y Native UX; `main` `b431e14`
  (recovery integrado) pendiente de lanzar lint/CI al integrar recovery. B6
  sigue bloqueado hasta medición real en teléfono (`tx status` offline).
  `verified-s2` sin cambios; no se borran ni automatizan NAR.

## Sesión M20-final (2026-12-18): canarios AVD reales, lote S2 estático y CI final

**Objetivo**: cerrar la evidencia M20 con canarios AVD reales (`mode=canaries`),
el lote S2 estático y el estado CI final sobre `main` `3028358`; mantener
honestidad sobre B6 (bloqueado), B22/16 KiB (sin PASS), `verified-s2` sin
cambios y no declarar release consolidada ni Native UX (pendientes de
integrar).

### Hechos / comandos verificados

- **Canarios AVD `mode=canaries` run `50404236566`** sobre main `3028358`,
  bootstrap **m19**, APK release v0.118.3, AVD x86_64 API33 4 KiB,
  `release_tag=m19`: **success**. `canaries-x86_64-50404236566.log`:
  **57 PASS, 0 FAIL, 1 SKIP** (`RESULTADO: FAILS=0`); `canaries-evidence.json`
  id `canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22
  executable PASS**, **21/21 functional PASS**, `nano` functional **SKIP**
  honesto (sin edición headless). Incluye carga real de bibliotecas
  ctypes/`/proc/self/maps`/`LD_DEBUG` (libiconv/openssl/zlib) y operaciones
  reales (hello, jq, git, clang con sysroot, cmake+Ninja con
  `ndk-sysroot`+PREFIX, ninja, vim/neovim headless, python zlib, node sha256,
  openjdk-21 javac+java, ffmpeg lavfi, mpv WAV null, curl/wget HTTP loopback,
  openssh keygen/ssh -G, bash, zsh). Preflight de confianza OK y `nix build
  --max-jobs 0` materializó outPaths publicados; `pkg update` snapshot
  `9ae1aa95…` 3067 paquetes. Evidencia en `docs/evidence/m20/`:
  `canaries-x86_64-50404236566.log` (14,513 B), `canaries-evidence.json`
  (28,683 B), `canaries-logs.tar.gz` (8,971 B) y
  `validate-canaries-x86_64.json` (16,086 B).
- **Validación local** con checkpoint recuperado x86
  (`catalog-done-x86_64.recovered.tsv`), `catalog.tsv`, índice x86 y
  `--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
  `contradictions=0`; `functional=20`, `executable=1` (nano),
  `autonomous-verified=2` (`ripgrep`, `zlib`; `zlib` con evidencia funcional y
  estado S2 verificado), `installable=3040`, `incompatible=1`
  (`octomap-static`), `published=0`, `invalid=0`, `partial=0`, total 3064.
  El informe original `validate-x86_64.json` (4,656,331 B) no se versiona.
- **Run previo `50401482262`**: 18 PASS / 4 FAIL reales (`libiconv` símbolo
  equivocado, `cmake` sin PREFIX, `vim` ruta `libexec/vim/vim`, `neovim`
  wrapper S1), corregidos en `1268064`/main `3028358`; se conserva como
  histórico, no como evidencia PASS.
- **Lote S2 estático** (`flake-eval` `50401753095` success, x86_64 y
  aarch64): `ci/s2-canaries.sh` default ampliado a 19 canarios (13 base +
  `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`); clasificación
  **19/19 en ambas arquitecturas**: 0 `autonomous`, 6 `path-adaptable`
  (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8
  `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`, `zstd`,
  `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`,
  `neovim`); `verified-s2` existentes intactos, sin recetas/verificaciones
  nuevas; aarch64 runtime y 16 KiB pendientes. JSON copiados:
  `docs/evidence/m20/s2-canaries-x86_64-50401753095.json` (4,304 B) y
  `s2-canaries-aarch64-50401753095.json` (4,325 B).
- **Recovery evidence**: `docs/evidence/m20/report-x86_64.json` (29,813 B) y
  `report-aarch64-summary.json` (5,128 B; original 84,784 B no versionado);
  cifras/hashes ya documentados en la Sesión M20 y `docs/CATALOG-SYNC.md`:
  x86_64 0 errores/3061 installable/1 incompatible/2 autonomous-verified/0
  published; aarch64 0 errores/3067 installable/1 incompatible/1 published
  (`gitea` 28.5.0 vs 28.4.0).
- **CI final**: `lint` `50404227483` success sobre `3028358`; `lint`
  `50398577443` success `b431e14`; `lint` `50401476137` success `6451d7a`;
  `lint` `50401753200` success `3def2d1`; `flake-eval` `50401753095` success;
  `catalog` `50401475899` success sin builds (catalog skipped);
  `android-emulator` canaries `50404236566` success. Histórico previo:
  `50364392000` success tras failure RSS de `50363543873`; `50365987903`,
  `50368287729`, `50373726438` success; `50371138721` sin resultado final
  informado.

### Limitaciones y siguiente paso

- B6 sigue **BLOQUEADO** (`tx status` offline; sin medición en teléfono).
- B22/16 KiB emulado sigue **sin PASS** (emulación x86_64 defectuosa en
  kernel: BUG/panic 6.6.50 API35; WARNING `maple_tree.h:748` + timeout 6.12.38
  API36.1 en `50373734861` 69 PASS/0 FAIL); no bloquea release 4 KiB; aarch64
  físico 16 KiB y APK oficial v0.118.3 pendientes upstream.
- `verified-s2` sin cambios (solo `s2-ripgrep` y `s2-zlib` x86_64 4 KiB);
  no se borran ni automatizan NAR; sin publicar nada.
- **Release consolidada y Native UX quedan pendientes de integrar**; no se
  declaran en este cierre. Evidencia y hashes en
  `docs/evidence/m20/README.md` y `docs/M20-ECOSYSTEM.md`.
## Sesión UX nativa M20 (rama `fix/m20-native-nix-ux`, 2026-12-18)

Objetivo: corregir las regresiones funcionales reportadas por el propietario
en teléfono físico (flakes/registro/plantillas, Vim/alternatives, enlaces
colgantes, aviso `nix develop`/`nixpkgs`, red y reconciliación) sin
reconstruir el catálogo ni el binario Nix.

### Evidencia positiva del propietario en teléfono físico

Comunicada el 2026-12-18 (detalle en `docs/evidence/owner-phone-2026-12-18.md`;
sin RUN_ID/log de CI adjunto, se registra como observación del propietario, no
como PASS de CI): con `inputs.termux` apuntando a la ruta local activa y
`http2=false`/`http-connections=2`, el toolchain se descarga, `nix develop`
entra y ejecuta `termux-mkShell-ok`, clang está disponible, `nix build`
termina y `result/bin/tp-c` devuelve `termux-packages C OK`; neovim (~20 s),
git, `nix shell`, `nix run`, flakes manuales remotos y `nix build` de flake
remoto (`result/bin/hello`) funcionan.

### Causas raíz confirmadas y correcciones

1. **Registro/ruta obsoleta**: la plantilla apuntaba a
   `path:.../nix/etc/termux-flake`, que `pkg update` eliminaba al migrar a
   `current/termux-flake`; el registro no tenía `templates`. Ahora bootstrap y
   `pkg update` escriben `termux` y `templates` hacia la ruta estable
   `$PREFIX/nix/etc/termux-flake -> current/termux-flake`, conservando
   entradas personalizadas y compatibilidad con proyectos antiguos. Las
   plantillas usan `flake:termux` sin rutas absolutas; `nix flake init` y
   `nix flake new` usan `templates.default`.
2. **Lock local vs remoto**: las plantillas no se editan; el lock local usa
   el registro y el lock portable se obtiene con
   `nix flake lock --override-input termux <URL inmutable>` (prueba
   `ci/flake-commands.sh`, `ci/android-m15.sh`).
3. **`nix develop` y `flake:nixpkgs`**: Nix 2.36 (`develop.cc:649-687`,
   `installable-flake.cc:nixpkgsFlakeRef`) busca `bashInteractive` en el input
   `nixpkgs` del proyecto o en el registro. Se expone
   `legacyPackages.<system>.bashInteractive = bash` en el flake, las
   plantillas declaran `inputs.nixpkgs.follows = "termux"` (salida admite
   `nixpkgs`) y no se registra `nixpkgs` globalmente; un `nixpkgs` explícito
   del proyecto se respeta. Sin reconstruir Nix.
4. **Red**: se distribuye `http2 = false` y `http-connections = 2` en
   bootstrap, `nix-bootstrap-init` y `ensure_flake_conf`/reconcile (solo si
   faltan, con backup `.termux-nix.bak`, respetando `http2`/`http-connections`
   propios). Tradeoff documentado: más lento en redes ideales, sin cuelgues ni
   truncados en Android.
5. **Vim/alternatives**: el postinst upstream exige
   `[ -x $PREFIX/bin/update-alternatives ]`; el shim solo estaba en
   `$TOOL_DIR` y no procesaba `--slave`. Ahora se instala en
   `$PREFIX/bin/update-alternatives` (protegido de la activación), soporta
   maestros/esclavos, prioridades, `--set`/`--auto`, `--remove/--remove-all`,
   `--query/--display/--list`, `--refresh-all`, lock, ficheros atómicos y
   restauración en rollback (`maint_restore_alternatives`). El generador de
   apps usa `mainProgramPath` real (`vim` -> `libexec/vim/vim`) y genera un
   envoltorio de enlaces reparados para paquetes cuyo ejecutable principal
   sale de `bin/` (flujo `nix profile add`/`nix shell`/`nix run termux#vim`
   sin aviso `skipping dangling symlink`, con `bin/vim`, `rview` y `rvim`).
6. **Enlaces colgantes**: `scripts/audit-symlinks.py` audita de forma
   incremental el store existente reutilizando `nix-support`/postinst y
   clasifica `alternatives-expected`, `broken-relative`, `prefix-dangling`,
   `store-dangling`, etc., sin modificar el store ni NAR históricos. El caso
   `vim/bin/rview -> vim` del NAR S1 queda inventariado; el flake expone un
   envoltorio derivado (artefacto legítimo, trazable) para que Nix `buildenv`
   no omita esos enlaces en el perfil; no se toca el store original.
7. **Reconciliación**: `termux-nix doctor`/`reconcile` (script
   `scripts/termux-nix-reconcile.py`) diagnostica/repara registro, enlace
   estable, snapshot `current`, `catalog.tsv`, `nix.conf`, plantillas
   antiguas en `$HOME` (backup `.termux-nix.bak`), shim de alternatives y
   alternativas sin registrar reejecutando solo la sección generada de su
   postinst, y enlaces de activación vía motor; idempotente y sin borrar
   store/perfil/generaciones.
8. **CLI/docs**: `ci/cli-compat.sh` añade `nix-build default.nix`,
   `nix-shell shell.nix`, `NIX_PATH`, `nix-env` y `nix repl`;
   `site/index.html` documenta registro `templates`, `flake:termux`,
   lock remoto, red conservadora, `doctor/reconcile` y `nixpkgs.follows`;
   `tests/test_docs_commands.py` verifica los ejemplos contra
   código/CI. `mode=m15` dejó de reescribir `flake.nix` y ahora valida
   plantillas locales (registro) y remotas con lock inmutable.

### Pruebas y estado

- `python3 -m unittest tests.test_native_ux tests.test_docs_commands ...`
  (ver salida en la sesión/commit) y resto de la suite unitaria local; CI
  real pendiente de publicar snapshot/bootstrap con los cambios de scripts
  (no se publica desde esta rama concurrente con M20).
- **Revisión adversarial (`critico`, modo B)**: veredicto `APTO CON
  CORRECCIONES`, sin hallazgos críticos. Se corrigieron los medios
  confirmados: (M1) `ensure_flake_conf` y `reconcile` consultan la unión de
  claves de `$PREFIX/nix/etc/nix.conf` y `$PREFIX/etc/nix/nix.conf` antes de
  añadir y avisan de conflictos; (M2) `switch --to apt`/`--rollback` retiran
  el shim `update-alternatives` de termux-nix o restauran el binario previo
  (`*.pre-termux-nix`); (M3) la plantilla `autotools` valida que el prefijo
  derivado de `storeDir` empiece por `/data/` y falla claro fuera de Termux;
  (M4) `reconcile` reemplaza también symlinks de la ruta estable que no
  apuntan a `current/termux-flake`, conservando el anterior, y no reescribe
  el registro si la ruta sigue inválida; (M5) `atomic_symlink` del shim usa
  `mv -Tf` para reemplazar enlaces públicos que apuntan a directorios; (B1)
  un registro corrupto no se sobrescribe parcialmente; (B3) el refresco de
  esclavos respeta nombres compartidos con otro maestro. La re-revisión
  (`APTO CON OBSERVACIONES`, sin hallazgos medios/altos) señaló tres detalles
  bajos que también se corrigieron: backup obsoleto de `update-alternatives`
  apartado si el binario actual es ajeno, entradas no-dict del registro
  tratadas como corrupción y conflicto de `system` entre los dos `nix.conf`.
  Docs de
  compatibilidad ajustadas para distinguir corridas previas de la validación
  pendiente de esta rama (I3). Pruebas nuevas en `test_native_ux`,
  `test_pkg_frontend`, `test_bootstrap_switch`, `test_activation` y
  `test_termuxpkgs`. Resultado: suite enfocada **215 tests OK (skipped=1)**;
  suite completa previa a las correcciones **678 tests OK (skipped=1)**.
- Límite residual: el NAR S1 original de `vim` conserva `bin/rview -> vim`
  (inventariado por `scripts/audit-symlinks.py`); el flake expone un
  envoltorio derivado con enlaces reparados para que `nix profile add`,
  `nix shell` y `nix run termux#vim` funcionen sin avisos, sin modificar el
  store ni el NAR histórico. La auditoría incremental permite priorizar la
  regeneración legítima de cualquier otro paquete afectado. La prueba en
  teléfono físico de esta rama no se ejecutó (el propietario aportó su
  observación sobre la corrección mínima); `mode=m15` ampliado (plantillas
  locales/remotas, `vim`/alternatives) y `reconcile` en AVD quedan para la
  siguiente publicación/snapshot.

#### Cierre de validación AVD/CI de la rama (mismo 2026-12-18)

- **Staging solo prerelease** (sin tocar canales estables/Pages/catálogo):
  - x86_64 `50411895203` success (3m21s): `staging-ux-50411895203`,
    commit `b9f553e`, 3064 paquetes, `termuxpkgs=ecf36329…b8d4`, snapshot
    `8cfe25d8…f1624`; bootstrap x86_64 sha256
    `f46d8d65aabc2c7f27e672f44dec27b68f37d52c52c8680c564a2accdf9de874`.
  - aarch64 `50412414745` success (3m31s, `workflow_dispatch arch=aarch64`):
    `staging-ux-50412414745`, 2916 paquetes, mismo `termuxpkgs`, snapshot
    `4f54a7b6…093e5`.
- **CI**: `lint` `50411895134` success; `flake-eval` aarch64 `50413700924`
  success (eval/subcomandos/CLI/canarios S2, ~55s); `flake-eval` x86_64
  `50414576932` success (~54s) sobre el commit final.
- **M15 publicado en AVD x86_64** `50412372296` success **`FAILS=0`**
  (100 PASS, 9m39s) sobre `staging-ux-50411895203`/commit `b9f553e`:
  - `pkg update` + config distribuida; plantillas init/new default/cxx y
    builds reales C/C++/Autotools/CMake/Meson/Python/Rust/Go/Node/Java;
    `flake check`; `nix run #hello`.
  - `nix develop --command` con `SHELL` del store y sin aviso
    `flake:nixpkgs`; `print-dev-env --json`; reutilización del store.
  - Vim completo: `pkg install vim` ejecuta y edita archivo real;
    alternatives maestros/esclavos (`vim/ex/view/vimdiff/vimtutor/editor/vi`,
    man `vi.1.gz`/`editor.1.gz`); rotura y `doctor` reporta
    `alternatives-enlaces`+error(exit 1); `reconcile` repara, restaura
    ejecución y es idempotente; `pkg rollback`/`pkg remove vim` limpian
    enlaces/alternatives; `pkg install vim` tras rollback reinstala;
    `nix profile add termux#vim` sin avisos de colgantes; `nix run` y
    `nix shell` ejecutan Vim 9.2; sin `.deb` nuevos.
  - Causas corregidas en esta ronda: (a) wrapper Vim ahora es derivación
    autocontenida (`cp -R` real, sin symlinks al S1) y excluye el paquete
    base de `libDirsFor`, evitando colisión/warnings; (b) `SHELL=bashPath`
    en `termuxpkgs.controlledEnv` para que `nix develop --command` herede
    el bash del store; (c) `reconcile` lee `alternatives.*` en la ruta real
    del shim `$PREFIX/var/lib/termux-nix`; (d) delta del motor distingue
    `prerm upgrade` (actualizados) de `prerm remove` (retirados), con lo
    que `pkg rollback`/`pkg remove vim` limpian alternatives.
- **Migración m19→rama en AVD x86_64** `50413692897` success
  **`FAILS=0`** (6m24s) sobre staging final: perfil/generaciones/store
  `330→330`, proyecto legado/lock/`HOME`/config personalizada preservados,
  `doctor` detecta y `reconcile` migra con backup y segunda pasada
  idempotente, `nix flake init` (sin args y `-t termux#default`) y proyecto
  migrado construye/ejecuta `hello`. Corrida previa `50407937566` también
  PASS. Fallos ambientales ajenos al código, reintentados: carrera
  `TermuxInstaller` (`usr-staging`/ENOENT; `50404818448`, `50406386675`) y
  descarga de imagen corrupta (`50412380954`).
- **Evidencia archivada**: `docs/evidence/ux-2026-12-18/README.md`,
  `m15-50412372296.log`, `uxmigration-50413692897.log`.
- **Límites**: AVD disponible solo x86_64; aarch64 cubierto por staging y
  `flake-eval` pero sin ejecución funcional en AVD/teléfono; teléfono físico
  solo observación del propietario; release conjunta con M20 y fusión del
  PR #1 pendientes; workflow/marcador de staging son temporales de rama.
- **Procedimiento de actualización validado**: `pkg upgrade termux-nix` →
  `pkg update` → `termux-nix doctor` → `termux-nix reconcile` (backups
  `.termux-nix.bak`, sin borrar store/HOME/perfiles/generaciones);
  `pkg rollback` revierte generación y `termux-nix-bootstrap rollback`
  restaura el prefijo anterior si hiciera falta. No reinstalar con
  `prepare`/`install --swap` sobre una instalación activa.

### M21/perf — optimización del pipeline de catálogo (rama `feat/m21-multirepo`, 2026-12-19)

- **Objetivo**: eliminar la amplificación de exportación del catálogo (lote de
  5 → 59 paths, 54 duplicados) y medir la ganancia en CI con el mismo fixture.
- **Implementado** (`1955836`, `ec474f4`, `ffb0778`, `02b1a63`, `0081260`,
  `2d5197c`, `58c27bf`): inventario remoto firmado (fallback manifest firmado +
  `narinfo-index`), `nix copy --no-recursive` con siembra de referencias directas
  y limpieza `O(lote)`, prefetch paralelo de `.deb`, instanciación híbrida con
  fachadas, métricas por fase y `catalog-bench.yml` paired.
- **Resultado paired** (run `50428171610`, baseline `a15c37d`): total
  29.144 s → 4.400 s (**6.62x**), instanciación 10.266 s → 0.395 s con prefetch
  (26x), paths exportados 59 → 5 (11.8x), duplicados evitados 54, RSS
  457,812 → 284,772 KB, `verify` OK.
- **Compresión**: matriz en `docs/evidence/m21-perf-2026-12-19/README.md`.
  `libllvm-static` (NAR 91.8 MB): xz 209.4 s / 91.8 MB; xz parallel 64.3 s /
  93.6 MB (RSS 592 MB); zstd 3 parallel 1.97 s / 143.8 MB; zstd 9 parallel
  9.22 s / 120.3 MB. Default de `catalog.yml` pasa a zstd 3 + parallel=true;
  NAR históricos xz intactos.
- **Fallo y corrección**: `recipe_version=2` sobre inventario v1 (run
  `50452527141`) dio 0 fachadas / 59 reales y falló; además `gen-batch-nix.py`
  usaba fachada para dependencias no publicadas (bug). Corregido con lista
  `facadeNames` y test; receta v2 sigue opt-in solo para catálogos nuevos.
- **Límites**: solo x86_64 en CI; sin subida real a Releases/Pages en el
  benchmark; sin validación en teléfono/Termux.

### M21 (sesión 27, corte 2026-12-21): RC2 firmada, CI enfocada verde y latest en M20

- **Objetivo**: publicar candidato `v0.3.0-m21-rc2` con snapshots
  definitivos de todas las fuentes, corregir handling de `releases/latest`,
  revalidar en CI enfocada y no promover a estable sin B6.
- **Comandos clave**: `git commit/push` de `88c389c`, `ce9c23b`, `cdf58d7`,
  `d1d9f82`; `gh workflow run bootstrap.yml` x86_64/aarch64 RC2;
  `gh workflow run candidate.yml -f tag=v0.3.0-m21-rc2 -f publish=true`;
  `gh workflow run flake-eval.yml` x86_64/aarch64;
  `gh workflow run android-emulator.yml -f mode=m21migration`;
  `gh workflow run android-emulator.yml -f mode=repofull -f release_tag=
  v0.3.0-m21-rc2`; verificación local sin builds (`candidate-manifest.py
  verify`, `openssl pkeyutl -verify`, descarga de `.sha256`/`.json`).
- **Resultados**:
  - `candidate` `50891094434` success: manifiesto y pin firmados; 10 fuentes,
    162 assets inmutables `source-*`, 699 assets en `catalog-snapshots`;
    firmas y coherencia verificadas; `releases/latest=v0.2.2-m20`.
  - Bootstraps `50891951154` (x86_64, sha256 `f7abe9f5…`) y `50891956412`
    (aarch64, sha256 `d39274cf…`) success; manifiestos `.json.sig` válidos.
  - `flake-eval` `50891961587`/`50891967206` success `FAILS=0`.
  - `m21migration` `50889179525` success `FAILS=0`; `repofull`
    `50894757471` success `FAILS=0` en cinco fuentes con bootstrap RC2.
  - `lint` `50890987546`/`50891827699` success.
- **Fallos y causa raíz**:
  - `candidate` `50889132198` falló porque el test creaba el tmpdir en
    `/tmp/opencode` (inexistente en runner); corregido en `cdf58d7` a tempdir
    estándar.
  - `flake-eval` x86_64 `50889157923` falló en `bashInteractive` porque el
    workflow reconstruía el flake desde `Packages` APT vivo y este ya había
    derivado respecto al snapshot congelado (710 omitidos, incluido bash);
    corregido en `d1d9f82` reutilizando el flake inmutable del snapshot
    firmado (`--reuse-flake-tar`), con verificación de firma y sha256.
  - Runs duplicados de `build`/`catalog`/`lint`/`flake-eval` disparados por
    el push del tag RC2 se cancelaron para no encolar trabajo pesado.
- **Limitaciones**: B6 sigue bloqueado; `tx status` devuelve
  `no hay dispositivo adb online` y `adb devices` está vacío. No se
  promocionó M21 a estable ni se modificó `pins/`; no se descargaron los
  tarballs de bootstrap grandes en local.
- **Evidencia**: `docs/evidence/m21-rc2-2026-12-21.json`.
- **Siguiente paso**: reintentar TX cuando el teléfono esté online y
  ejecutar la matriz física aarch64 de RC2; solo con B6 verde promover
  `v0.3.0-m21`, añadir pin definitivo a `pins/`, actualizar docs/Pages y
  verificar `releases/latest` = M21 conservando releases antiguas.

### M21 (sesión 28, corte 2026-12-22): promoción estable `v0.3.0-m21` con matriz equivalente

- **Objetivo**: cerrar RC2 con matriz enfocada proot-termux (AVD
  convencional, Termux Runtime Fast+sim, MicroVM aarch64+Nix) y promover
  `v0.3.0-m21` si resultaba satisfactoria, documentando diferencias con el
  teléfono físico.
- **Comandos clave**: `git push` de commits `65aad7f`..`2ae154e`
  (workflow/helper de matriz y fix del corpus), `gh workflow run
  m21-proot-matrix.yml`, descarga de artefactos y `assert-*` del helper,
  `gh workflow run promote-release.yml`, `gh release create v0.3.0-m21`
  (CLI local para release vacío), `python3 scripts/gen-remote-flake.py pin
  --aggregator-file ...` y `python3 scripts/site-data.py`.
- **Resultados**:
  - Matriz `50933022941` **success** en las 4 patas; evidencia
    `docs/evidence/m21-final-2026-12-21.{json,md}`.
  - Fast+sim: `39 passed, 0 failed, 0 skipped`; diferencial fast/sim sin
    FAIL; corpus fast/sim sin FAIL; política AOSP evaluada.
  - MicroVM: `microvm-exec` 20/20; Nix `PASS=26 FAIL=0`;
    `selinux_enforcing_verified=true`, `enforce=1`, `enforce_boot=1`;
    corpus microVM 11 PASS + hardlink `VERIFIED_KERNEL`, 0 FAIL.
  - AVD `repofull` RC2: 5 fuentes `RESULTADO: FAILS=0`.
  - Promoción `v0.3.0-m21`: assets idénticos a RC2 verificados por
    `promote-release.yml` `50935542442`; `releases/latest=v0.3.0-m21`;
    `v0.2.2-m20`, `v0.2.1-m19`, `v0.3.0-m21-rc2` accesibles.
  - Pin definitivo `pins/termux-nix-v0.3.0-m21.json`; `site/data.json`
    actualizado; 48 tests `test_site`/`test_remote_flake`/
    `test_retention_audit` OK.
  - Pages `50936173168` y lint `50936173057` success sobre `07f7ee1`;
    `data.json` desplegado con `v0.3.0-m21`/`previous_release=v0.2.2-m20`,
    agregador `e7b06647…` y snapshots `018415f7…`/`9480d9d5…`;
    `m21-verify-pages.py` (termux-main y termux-tur, ambas arches) 20 NARs,
    0 fallos; sonda directa narinfo `200` y NAR `206`
    (`bytes 0-31/987240`). `releases/latest=v0.3.0-m21`; assets idénticos a
    RC2 y `v0.2.2-m20`/`v0.2.1-m19`/RC2 accesibles.
- **Fallos y causa raíz**:
  - Corpus microVM reportaba entorno `none`: symlinks absolutos
    `/data/data/com.termux/...` del bootstrap cuelgan en host; resuelto con
    copia hardlink del entorno y enlaces relativos, ordenando el corpus
    antes de las suites mutantes y aislándolo del PRoot hermano.
  - Sin `--env termux-nix` los casos Nix quedaban `NOT_TESTED`; añadido.
  - `promote-release.yml` falló por checkout superficial (`fetch-depth: 0`)
    y por 403 del `GITHUB_TOKEN` al crear releases; se creó el release
    vacío con CLI local y el workflow copió/verificó assets.
- **Limitaciones**: teléfono físico aarch64 B6 sigue desconectado; M21
  validado funcionalmente en matriz equivalente, no en teléfono; sin
  descarga local de tarballs de bootstrap grandes.
- **Evidencia**: `docs/evidence/m21-final-2026-12-21.json`,
  `docs/evidence/m21-final-2026-12-21.md`,
  `docs/releases/v0.3.0-m21.md`.
- **Siguiente paso**: cuando el teléfono físico aarch64 esté online,
  ejecutar la matriz TX reanudable/agrupada para cubrir las diferencias de
  kernel/política del fabricante y la instalación real del bootstrap.

### M21 (sesión 29, corte 2026-12-22): endurecimiento de detección y reanudación segura

- **Objetivo**: cerrar huecos de las prioridades 2-4 antes de validar en
  CI real: detección de cambios de política del resolvedor y publicación
  reanudable sin estados incoherentes.
- **Implementado**:
  - `scripts/repo-sync.py` `policy_fingerprint` incluye
    `system_virtual_dependencies` y los campos de fuente usados por
    resolución/canal/verificación (`verification`, `usable_on_device`,
    `trust`). Cualquier cambio de política del resolvedor marca
    `política/receta distinta` aunque el índice no cambie.
  - `.github/workflows/repo-pilot.yml`: `checkpoint-state` y su firma se
    suben al final, después del catálogo. Si una publicación se corta, el
    estado publicado sigue siendo el anterior y la siguiente detección
    vuelve a seleccionar la entrada sin reconstruir lo ya hecho; nunca
    queda un estado `sync_complete` apuntando a un catálogo viejo.
- **Pruebas locales**: `tests.test_repo_sync` (20 OK) añade casos de
  política del resolvedor (virtuales, canal/verificación), ABI/hash de
  dependencia, flujo `mark-state` completo → detección sin reselección, y
  orden de subida/`concurrency`. Suite focalizada
  `repo_sync+pilot_checkpoint+catalog_checkpoint+failure_policy+
  repo_pilot+pacman_compare`: **92 tests OK**; YAML parsea.
- **Impacto conocido**: al cambiar el payload de la huella, la próxima
  detección marcará las 18 entradas publicadas como `política/receta
  distinta` una sola vez; los lotes acotados refrescarán el estado sin
  reconstruir paquetes (reutilización por inventario/checkpoint).
- **Validado en CI (publicación real y reanudación)**:
  - `repo-sync` `50943381090` (head `6502589`, TUR x86_64, `publish=true`):
    detectó deriva real de TUR (`snapshot f408bcea…`, índice
    `c2f6a6ea…`), reutilizó 1043 paths previos, construyó 20 paquetes
    (36 NAR nuevos sobre 741), publicó 12 metadatos, desplegó Pages y
    verificó **777/777** paths con firmas válidas; estado firmado
    `done_closure=540`, `pending_active=104`, `sync_complete=false`.
  - `detect-next` del mismo run seleccionó TUR como `changed` por
    `pendientes activos=104`.
  - `repo-sync` `50946685000` (dos ejecuciones independientes): reutilizó
    1079 paths (0 descartados), construyó otros 20 paquetes (25 NAR
    nuevos sobre 777), publicó, desplegó Pages y verificó **802/802**
    paths; estado firmado `done_closure=560`, `pending_active=84`.
    Prueba de reanudación sin reconstruir lo ya hecho y de publicación
    coherente (catálogo+estado al final, Pages+NAR 206 antes del siguiente
    lote).
  - Evidencia: `docs/evidence/m21-resume-2026-12-22.json`.
- **Pendiente**: TUR x86_64 tiene 84 paquetes activos sobre el nuevo
  snapshot (drenar con lotes acotados; `sync_complete=false` correcto).
  Teléfono físico B6 sigue desconectado (`tx: no hay dispositivo adb
  online`).

### M21 (sesión 30, corte 2026-12-22): drenaje TUR x86_64, transición sin pérdida y sync programado continuo

- **Objetivo**: drenar los 84 paquetes activos de TUR x86_64 con checkpoints
  persistentes, evitar que un lote parcial reduzca el catálogo firmado durante
  la transición de snapshot y automatizar la continuación del sync programado.
- **Implementado**:
  - `scripts/repo-pilot.py` `catalog-transition`: durante una deriva de
    snapshot, si el catálogo nuevo del lote parcial omite nombres del cierre
    ya publicados en el catálogo firmado anterior, se conservan catálogo y
    flake firmados previos (verificando sus firmas y que cada fila previa
    esté respaldada por el inventario firmado). Los fallos permanentes del
    snapshot nuevo no bloquean la transición (`cd559e5`).
  - `.github/workflows/repo-pilot.yml`: la publicación consulta la transición
    y conserva catálogo/flake previos cuando falta cubrir nombres; el
    checkpoint/inventario siguen avanzando.
  - `.github/workflows/repo-sync.yml`: el `schedule` ahora construye y publica
    por defecto con presupuesto acotado (`max_entries=1`, `max_packages=20`,
    `max_seconds=1500`, `max_bytes=0`), y el job `chain` encadena el siguiente
    lote vía `workflow_dispatch` con `auto_continue=true`/`chain_depth`
    respetando `rate_limit`, backoff `next_retry_at`, política de fallos y
    tope de profundidad 12; se detiene cuando `changed_count=0`
    (`sync_complete=true`). El modo manual conserva sus valores por defecto
    (solo detecta) y puede activar `auto_continue=true`.
- **Pruebas locales**: `tests.test_repo_pilot` + `tests.test_repo_sync` 48 OK
  (incluye transición conservando catálogo previo, fallo permanente que no
  bloquea, fallback transitorio que conserva, y aserciones del workflow);
  YAML parsea; `py_compile` OK.
- **Validado en CI** (`docs/evidence/m21-tur-drain-2026-12-22.json`):
  - Cadena de 5 lotes encadenados automáticamente `50953980196`,
    `50957203502`, `50958663943`, `50959743641`, `50960820361` sobre
    `fad594b`: todos `success` con publish→Pages→verify; filas de catálogo
    siempre crecientes 560→579→599→619→636→641; `missing_from_new=[]` en
    cada publicación; NARs verificados 825→846→875→900→905; `dropped_prev`
    2 (nombres fuera del cierre nuevo) y 0 en el resto.
  - El lote `50959743641` encontró 3 HTTP 404 transitorios de GitHub
    Releases (`stern`, `turbowarp`, `wine-devel`), marcados
    `permanent:http-404`; las URLs ya respondían 200. Reintento explícito
    `50963422680` con `retry_permanent=true`: construyó los 3, publicó
    filas 641→644, inventario 905→908, Pages verificó **908/908** con
    `nars_bad=[]`; estado firmado `done_closure=644`, `plan_closure=644`,
    `pending_active=0`, `failed_permanent=0`, `sync_complete=true`.
  - `detect-next` del run final devolvió `changed_count=0` y `chain` se
    saltó. Detección fresca `50964995825` sobre `cd559e5`: `detect` success,
    `sync`/`detect-next`/`chain` skipped, `selected=[]`,
    `published_sync_complete=true` → idempotencia sin builds ni
    publicaciones.
  - Firmas verificadas localmente (state, catálogo, inventario 908 paths) y
    sonda Pages: narinfo `200`, NAR `206` para `stern`, `turbowarp`,
    `wine-devel`.
- **Estable**: `v0.3.0-m21` y `pins/` intactos; B6 sigue desconectado.

### M22 (sesión 31, corte 2026-12-22): auditoría M22.0 y M22.1 reverificación 404/410

- **Objetivo**: iniciar M22 desde `c6f2935` sin tocar M21; convertir los 404
  transitorios de Releases en reverificables acotados y hacer que un catálogo
  previo solo ceda ante faltas confirmadas.
- **Implementado**:
  - `scripts/failure-policy.py`: `is_reverifiable`, `is_confirmed_permanent`,
    `reverify_delay_seconds`; `record_failures` agenda TTL/backoff para
    404/410 y exige confirmaciones independientes (no cuenta un reintento
    prematuro) antes de marcar `permanent:http-404-confirmed`/`-410-confirmed`;
    `summarize_entries` separa `permanent_confirmed`, `reverify`,
    `reverify_due`.
  - `scripts/catalog-checkpoint.py`: `--retry-failed` reintenta
    reverificables vencidos sin `--retry-permanent`; resumen con
    `failed_reverify`.
  - `scripts/repo-sync.py`: estado publicado con `failed_reverify`,
    `reverify_due`, `next_verify_at`; validación de tipos/fechas;
    `compare_entry` selecciona cuando el TTL de reverificación venció;
    `sync_complete` exige recoverable=0, reverify=0 y permanente confirmado=0.
  - `scripts/repo-pilot.py`: `load_permanent_failed` solo cuenta faltas
    confirmadas o permanentes duros; `catalog_transition.changed`.
- **Pruebas locales**: 84 tests OK en `test_failure_policy`,
  `test_catalog_checkpoint`, `test_repo_sync`, `test_repo_pilot`,
  `test_isolate_prefetch_failures`; `py_compile` OK. Nuevos casos: fixture
  404→preserve→reintento→publish, TTL/confirmaciones, no-op real.
- **Diario**: `docs/M22-ROADMAP.md` (checkpoint 0 y matriz de gates).
- **Siguiente**: commit; recetas S2 del lote multi-familia; CI S2 y P1.

### M22 P0.1 (sesión 31): mantenimiento nativo de Python/dpkg

- **Implementado**:
  - `scripts/termux-nix-maint-compat.py`: adaptador nativo
    `py3compile`/`py3clean` (compila/limpia bytecode en `$PREFIX`, nunca en
    store) y fachada `dpkg`/`dpkg-query` de solo lectura (`-L`, `-S`, `-s`,
    `-W`, `-l`, `--print-architecture`) con errores explícitos, delegación a
    `*.pre-termux-nix` y sin DB ficticia; inventario desde
    `TERMUX_NIX_MAINT_PACKAGE_DIR`, perfil, journal y store; registro en
    `$STATE_DIR/maintenance.compat.tsv`.
  - `scripts/termux-nix-activate`: shims protegidos en `$TOOL_DIR` y
    `$PREFIX/bin` (backup `.pre-termux-nix`), captura de salida y detección
    de errores enmascarados (`Traceback`, `dpkg: error`), `maintenance.log.tsv`,
    obligatorio falla con rollback, opcional queda en
    `maintenance-pending.tsv`, migración de M21 y reintento idempotente antes
    de cada transacción.
  - `scripts/termux-nix::manager()` ignora la fachada `dpkg`;
    `switch_to_apt` restaura/retira shims.
  - `scripts/audit-maintenance.py`: auditoría offline de
    `nix-support/control/*` en 4 clases con `--json`, `--journal`, `--out`,
    `--fail-on`.
  - `scripts/build-bootstrap.sh` y `scripts/nix-bootstrap-init` empaquetan el
    adaptador.
- **Pruebas locales**: `tests.test_audit_maintenance`,
  `tests.test_activation`, `tests.test_bootstrap_switch`,
  `tests.test_native_ux` = 160 OK; `py_compile` y `bash -n` OK.
- **Limitación**: auditoría masiva offline del catálogo pendiente de store/NAR
  completo; shellcheck se valida en CI `lint`.
- **Siguiente**: P0.2 resolución común de cierre/conflictos; P0.3 bootstrap.

### M22 P0.2/P0.3 (sesión 31): cierre común S1/S2 y bootstrap seguro

- **P0.2** (`a00fc50`): `scripts/termux-nix-closure.py` (`verify`/`snapshot`)
  comprueba dependencias con planes previos, Conflicts/Breaks,
  versión/procedencia/ABI y colisiones de ficheros en `$PREFIX`, filtrando
  S2. Integrado en `termux-nix`, hook de perfil y motor de activación
  (Python y bash); el rechazo revierte perfil/generación sin tocar prefijo;
  `pkg` omite roots S2 del cierre S1. 145 tests OK en
  `test_m13_profile`/`test_activation`.
- **P0.3** (`0f6bdf8`): bootstrap con staging `mktemp`/trap, comprobación de
  espacio, rechazo de tipos especiales y saneo setuid/setgid, journal 600 y
  estado 700, rescue 700 sin `sed`, `mv` estable con recuperación, reversión
  y fase `reverted` coherentes, rollback con journal en prefijo inactivo y
  `cleanup --dest DIR --yes` protegido. 62 tests OK en
  `test_bootstrap_prefix`/`test_bootstrap_switch`.
- **CI**: corrida `50973879759` falló `lint` por fixtures que no incluían
  `s2m22`; corregido en `16ef8ba`, 42 tests OK.
- **Siguiente**: P0.4 gate fresco CI sobre bootstrap firmado real; después
  release correctiva `v0.3.1-m21` y retomar M22.2 P1/M22.3–M22.7.

### M22 — cierre y traspaso (sesión 31, 2026-12-22)

- **Objetivo**: detener ordenadamente el desarrollo y dejar el proyecto
  reanudable desde contexto vacío.
- **Comprobaciones**: `git status` limpio; `HEAD` = `origin/main` =
  `9f6347498f245bca44b1e7556c8ee0d5ad66d29f`; sin cambios sin commit en
  `main`; worktrees/ramas existentes conservados; `gh run list` sin runs
  `in_progress`/`queued`.
- **CI relevante**: `lint` `50983430733` success sobre `9f63474`;
  `flake-eval` `50981301551` y `s2-package` `50981301583` success sobre
  `f2fd43c`; `catalog` `50981301534` success.
- **Implementado**: ninguno (no se inició P0.4). Solo auditoría de
  infraestructura (android-full.sh, workflow android-emulator, MicroVM
  aarch64, motor de mantenimiento/bootstrap) y documentación de traspaso.
- **Documentos**: `docs/M22-AGENT-HANDOFF.md` (nuevo), actualización de
  `HANDOFF.md`, `PROGRESS.md` y `docs/M22-ROADMAP.md`.
- **Sin publicaciones**: `v0.3.0-m21`, `v0.3.0-m21-rc2`, tags `nar-*`, pins,
  snapshots y cachés firmadas intactos. `v0.3.1-m21` sigue sin publicar.
- **Siguiente**: P0.4 gate fresco en CI (AVD x86_64 + MicroVM aarch64) sobre
  bootstrap firmado real; luego `v0.3.1-m21` con autorización y retomar
  M22.2 P1/M22.3–M22.7. Ver `docs/M22-AGENT-HANDOFF.md` §10–§11.

### M22 P0 (sesión 32, 2026-12-22): regresiones E1–E7, P0.A–P0.E y gate fresco

- **Objetivo:** implementar correcciones de las regresiones físicas E1–E7 y
  preparar el gate fresco P0.4 sobre el producto firmado.
- **P0.A (E2/E5):** `scripts/termux-nix-closure.py plan` (planificador S1
  común: equivalentes por payload salvo `termux-deps`/metadata de grafo,
  proveedores de cierre, `Depends`/`Provides`/`Conflicts`/`Breaks`,
  versiones/canal/ABI, colisiones de ficheros, removes antes de adds).
  Integrado en `termux-nix-profile-hook` y `pkg` moderno/legado. ADR-0010.
- **P0.B (E3/E4):** `_flake_registry_write` atómico desde estado (preserva
  `termux`/`templates`, fuentes habilitadas con snapshot/flake válido y
  entradas ajenas por ID exacto); `_repo_conf_render` unión deduplicada de
  substituters en `$NIX_ROOT/etc/nix.conf` y `$PREFIX/etc/nix/nix.conf`
  (main intacto, `require-sigs=true`, idempotente); stage firmado
  catálogo↔flake↔lock de fuentes antes de main, commit con backup/journal
  `.reposync.tx` y recuperación. ADR-0011.
- **P0.C (E1/E6):** `termux-nix-maint-compat.py` con errores uniformes
  `termux-nix maint error:`, fachadas dpkg/dpkg-query/py3compile/py3clean con
  `-V`/`-p`/`-f`/tags/filter_public, directorios y symlinks-a-dir; rollback y
  deactivate restauran shims; PATH de mantenimiento prioriza `$TOOL_DIR`.
  Receta v3 opt-in (`scripts/termux-recipe-v3.py`) normaliza symlinks
  internos/externos en artefactos nuevos sin tocar NAR v1/v2; propagada por
  converter, `gen-flake.py`, `gen-batch-nix.py`, `build-catalog.sh`,
  `multirepo-catalog.py`, `repo-pilot.py` y `repo-pilot.yml`
  (`recipe_version`). ADR-0012.
- **P0.D (E7/P0.4):** `ci/android-fresh-p0.sh` (HOME aislado, sentinelas,
  bootstrap firmado, primera operación/mantenimiento Python, E1–E7, fuentes,
  registro/config, glibc-runner/grun/gencat, rollback APT, cleanup,
  reinstalación, controles negativos aislados con motor real), modo
  `freshp0` en `android-emulator.yml` y `p0-fresh-gate.yml` (AVD x86_64 4 KiB
  + MicroVM aarch64 4 KiB con rootfs Termux base real y SELinux enforcing).
- **P0.E (identidad/fan-out):** `scripts/audit-fanout.py`; auditoría
  `docs/M22-P0E-IDENTITY.md` (E5: dos `termux-tools` del mismo `.deb`
  difieren solo en `termux-deps` hacia dos Curl; origen exacto de los dos
  paths Curl INCIERTO sin store/snapshots). Sin rediseño de identidad en
  hotfix.
- **Release bootstrap:** `.github/workflows/bootstrap.yml` añade
  `release_kind` (`candidate`=prerelease/latest=false | `stable` con guardas);
  un tag existente solo admite assets byte-idénticos (o alta de nueva
  arquitectura) y un tag candidato no puede publicarse stable.
- **Pruebas locales:** suites focalizadas nuevas/modificadas OK:
  `test_closure_plan` (9), `test_repo_config_tx` (4), `test_maint_parity` (7),
  `test_recipe_v3` (5), `test_p0_fresh_gate` (6), `test_audit_fanout` (2),
  `test_m13_profile` y `test_activation`; `test_bootstrap_switch` 41 OK tras
  fixture con store real; 198 tests focalizados OK; `py_compile`, `bash -n`,
  YAML parse y ShellCheck 0.10 sobre `nix-bootstrap-init`, `termux-nix`,
  `termux-nix-activate`, `build-cache.sh` (solo avisos SC2015 info
  preexistentes) OK. Suite completa previa: 1067 tests, 1 fallo de fixture
  (`test_second_install_upgrades_by_delta`) corregido y revalidado focalizado.
- **Documentación:** ADR-0010/0011/0012, `docs/M22-P0-AUDIT.md`,
  `docs/M22-P0E-IDENTITY.md`, `docs/M22-ROADMAP.md`.
- **Estado:** sin commit/push ni CI nueva al corte de esta entrada; no se
  publicó `v0.3.1-m21` ni se promovió stable; sin tocar teléfono físico.

### M22 P0 gate fresco (sesión 33, 2026-12-22): primera ejecución real y fallos encontrados

- **Candidato `v0.3.1-m21` (pre-release, latest sigue `v0.3.0-m21`):**
  bootstraps x86_64 `979b2334…f6035` (113937602 B) y aarch64
  `19744323…229f` (112196132 B), manifiestos firmados verificados localmente.
  La ejecución x86 del workflow `bootstrap.yml` falló al publicar por
  `isLatest` inexistente en `gh release view`; se corrigió el workflow y se
  subió el artefacto x86 ya validado del artifact `51000232335`. aarch64 se
  publicó en `51000237785`.
- **`termux-glibc` receta v3 selectiva:** `repo-pilot` x86_64
  `51004343639` success (construyó 6 paquetes v3, 11 paths nuevos, publicó
  catálogo/flake/NAR y Pages/verify); aarch64 `51006162720` success. En
  Pages, `glibc-runner` y `binutils-glibc` tienen nuevos outPaths y NAR
  firmados; `glibc/bin/ld.bfd` y enlaces relativos normalizados.
- **Gate P0.4 `p0-fresh-gate.yml` `51006484743` (commit `1a6edda`):**
  - MicroVM aarch64 falló en checkout de `proot-termux` por URL completa en
    `actions/checkout` (`Invalid repository ... Expected {owner}/{repo}`);
    corregido en `.github/workflows/p0-fresh-gate.yml` (además faltaba
    `build-native.sh` y shim bionic; añadido job `ndk-shims`).
  - AVD x86_64 4 KiB: `RESULTADO: FAILS=43 (PASS=49)`. La mayoría cascada de
    tres bugs reales detectados:
    1. `termux-nix-maint-compat.py py3compile` rechazaba `.pyc` destino si un
       `.pyc`/directorio del prefijo era symlink al store (Python trae
       `__pycache__` enlazado al NAR). Corregido: comprobación lógica del
       destino y desenlace del `.pyc` symlink antes de escribir bytecode real
       en `$PREFIX`, sin mutar el store. Test de regresión añadido.
    2. `repo_sync_validate_source` exigía claves de `catalog.json` iguales al
       catálogo; `catalog.json` indexa por attr Nix (`.`→`_`) y conserva
       `aptName`. Validación corregida por `aptName` exacto; `pkg update`
       con las 9 fuentes ya no rechaza `termux-x11` y valida el resto.
    3. `termux-nix-bootstrap cleanup` no podía borrar directorios 0555 del
       store en `$PREFIX-n` (respaldo tras rollback). Corregido: `chmod u+w`
       solo sobre el destino inactivo validado (tras todas las protecciones)
       antes de `rm -rf`. Test de regresión con dir 0555/fichero 0444.
    4. Fixtures sintéticos del gate: el traceback rc=0 se probaba en upgrade
       (mantenimiento opcional pending por diseño P0.1) en vez de instalación
       fresca obligatoria; `py3clean` rollback no tenía prerm en el fixture;
       y `termux#fish` no está expuesto por el flake congelado de Pages
       (el catálogo sí lo tiene), así que el alta nativa usa el store path
       del catálogo. Corregidos los fixtures; se añadió prueba de pending
       opcional con reintento idempotente.
  - Verificado en el mismo log: HOME/sentinelas, `nix config show`/registry
    inicial, `nix shell`/`nix run`, primera operación, bootstrap rollback a
    APT real y sentinelas HOME/APT pasan; las operaciones dependientes de
    Python/cierre fallaban en cascada hasta corregir (1).
- **Siguiente:** publicar nuevo candidato **`v0.3.1-m21-rc2`** (no se reutiliza
  bytes del tag `v0.3.1-m21`) desde `bf6a115` y repetir AVD+MicroVM; corregir
  lo que reste y registrar evidencia.

### M22.2–M22.7 (sesión 34, 2026-12-22/23): S2 multiarch, declarativos, candidato y gates

- **Objetivo:** completar S2 (12 paquetes, bindings x86_64/aarch64), P1 AVD
  x86_64 y MicroVM aarch64 4 KiB, M22.3/M22.4 declarativos, benchmark,
  retención, Pacman/16 KiB, y publicar candidato `v0.4.0-m22-rc1` sin tocar
  `latest` (`v0.3.0-m21`).
- **Comandos/evidencia (runs):** `s2-package` `51113679923`/`51197826270`;
  P1 pre3 `51173980232` (113 PASS ambas arch, evidencia
  `docs/evidence/m22/pre3/`); fixture legacy zlib `51065099055`; Pacman
  `51067615941`; benchmark baseline `51074595862` y candidato `51202273947`;
  publicaciones finales `51211713464` (x86_64) y `51211718794` (aarch64);
  retención `51213566263`; `remote-flake` `51213561459`; candidato
  `51213877587` (manifiesto/pin verificados localmente); gates AVD
  `51202258208` (P0 fresco 95 PASS/0 SKIP; migración 31 PASS/1 SKIP honesto
  de baseline E1), `51202263907` (P1 x86_64 113 PASS/0 SKIP),
  `51218186993` (declarativo x86_64 locks finales 63 PASS/0 SKIP).
- **Fallos/causa raíz:** corridas MicroVM aarch64 iniciales fallaron por
  (1) OOM `signal 9` de `termuxpkgs-sysroot` con 1 GiB (corregido con 2 GiB
  en `6cb9201`, luego 4 GiB en jobs nuevos); (2) timeouts de red de 10 s del
  `nix.conf` del bootstrap y `nix profile add` con timeout 300 s bajo TCG en
  declarativo; (3) cuello de botella real `check_links()` del bootstrap con
  un `readlink` externo por enlace (~2 500 s en `prepare` y ~2 400 s en
  `install` por gate; P0 lo hacía dos veces). Evidencia de fallos y logs en
  `docs/evidence/m22/` y en este diario; `RESULTADO`/exit code siempre
  fail-closed, nunca convertidos en SKIP.
- **AVD/benchmark/límites:** migración conserva 1 SKIP honesto (el baseline
  M21 no reprodujo E1 en ese AVD); benchmark 22 ops comparables con
  activación ~90% más rápida pero 18/22 ops >15% de regresión (pkg/profile
  +17–66%, documentado sin ocultarlo, objetivo de no regresión no cumplido);
  fixtures upgrade/rollback omitidos igual en baseline y candidato; Pacman
  `wireshark-qt` BLOQUEADO por coste; 16 KiB NO VERIFICADO (BUG kernel
  emulado / APK oficial); retención dry-run 48 snapshots, 12 957 NAR, 0
  faltantes, 7 799 huérfanos candidatos, `deleted=0`; B6 teléfono físico
  desconectado.
- **MicroVM finales al cierre de esta entrada:** P0/P1/declarativo aarch64
  reruns `51202258208` / `51222877465` / `51222881673` seguían en curso;
  resultados archivados al cierre en `docs/evidence/m22/final/` y
  resultados rc2 finales: AVD P0 `51310237420` 95/0 y migración 31/1; AVD
  P1 `51326886033` 113/0; MicroVM P1 `51326886033` 109/0 (1 reintento #2176);
  AVD declarativo `51326194694` 63/0 (2 reintentos #2176); MicroVM
  declarativo `51326208447` 59/0 (4 reintentos #2176); MicroVM P0
  `51310237420` **FAIL 7/87 PASS** por timeout NAR 10 s y `dl_opts`
  hardcodeados (ver sesión 38).

### M22 optimización de orquestación y MicroVM (sesión 35, 2026-12-23)

- **Objetivo:** reducir tiempo de iteración siguiendo el mandato
  complementario: espera asíncrona (`gh run watch` en background), análisis
  adversarial y del cuello de botella, y optimizaciones fail-closed.
- **Análisis:** subagentes DeepSeek revisaron docs/evidencia, cambios
  `fad5920..6cb9201`, y midieron fases MicroVM: `boot_ms` 5.4–5.5 s,
  `prep_ms` 42–50 ms, `prepare` 2 446–2 505 s, `install` 2 238–2 422 s,
  RSS QEMU 2.36–2.40 GB, timeouts NAR 10 s, OOM sysroot con 1 GiB. Causa
  dominante: `check_links()` con un `readlink` por enlace. Microbenchmark
  local 10 000 enlaces: loop old 12.46 s → `find -lname` 0.35 s (~35×).
- **Cambios (commits en main, posteriores a rc1):**
  - `120801e` `perf(ci)`: `scripts/termux-nix-bootstrap` batching
    `find -lname` con fallback portable; `ci/android-full.sh` evita doble
    descarga y pasa `--sha256`; `ci/run-microvm-ci.py` RAM configurable y
    control de `-m`.
  - `829bb51` `perf(microvm)`: prefetch fail-closed del bootstrap firmado en
    `/system/etc/trvm-prefetch/` para jobs MicroVM, copia local en HOME
    (P0), propagación `NIX_CONFIG` en `env -i`; `TERMUX_MICROVM_RAM=4096M`
    en jobs M22, default harness 2 GiB; default declarativo corregido.
  - `256fc2d` `fix(m22)`: `.sha256` vacío fail-closed, `PREFETCH_ENABLED`
    explícito, `copy_local_file` tolera mismo inodo, `gen-flake` hiddenDrvs
    encadenados/fail-closed para catálogo publicado y mapping por attr,
    `candidate-manifest` content_rev sobre todos los payloads y verificación
    de coherencia entre roles.
- **Validación:** YAML parse OK, `bash -n`, `py_compile`, tests focalizados
  (`test_bootstrap_prefix`, `test_p0_fresh_gate`, `test_m22_declarative`,
  `test_candidate_manifest`, `test_gen_flake`, `test_m13_profile`) OK;
  manifiesto rc1 sigue verificando con el validador nuevo; `lint`
  `51234497878` (`120801e`) y `51236055034` (`829bb51`) success;
  `256fc2d` lint `51237903822` en curso; suite completa en background y
  `unittest` focalizado sin fallos.
- **Límites/pendiente:** las optimizaciones son posteriores a los bytes
  validados de `v0.4.0-m22-rc1` y no se declaran validadas en rc1; no se
  implementó proxy NAR en host ni runner ARM con KVM (no disponible en
  `ubuntu-24.04-arm` hosted); `rc1` sigue siendo el candidato y `latest`
  `v0.3.0-m21`. Próximo paso: cerrar y archivar resultados de los reruns
  MicroVM, completar placeholders del informe y decidir si se corta una rc2
  desde HEAD (requiere reconstruir bootstrap y repetir gates).

### Resultados intermedios finales MicroVM y reintento declarativo (sesión 35, 2026-12-23)

- **P1 S2 aarch64 `51222877465`: SUCCESS.** `RESULTADO: FAILS=0`, 113 PASS,
  0 SKIP, JSON `selinux_enforcing_verified=true`, `exit_code=0`,
  `max_rss_kb=2855928`, `boot_ms=5605`. Evidencia:
  `docs/evidence/m22/final/s2-p1-aarch64-51222877465.{log,json}`.
- **Declarativo aarch64 `51222881673`: FAIL (8 FAIL), evidencia conservada.**
  Log/JSON en `docs/evidence/m22/final/m22decl-aarch64-51222881673-FAIL.{log,json}`.
  Causas: (1) con `TERMUX_MICROVM_RAM=2048M` `termuxpkgs-sysroot` muere por
  `signal 9` (OOM; `max_rss_kb=3028568` host) y arrastra A/B/CJSON demo,
  `nix run`, `nix develop`, `print-dev-env` y `env show` (paths vacío por
  `demo_a_out` fallido); (2) `nix profile rollback` del perfil compartido
  excede el timeout de 1200 s bajo TCG: la activación reintenta el postinst
  pendiente de `termux-python` (wrapper interno de 600 s) y no completa;
  plantillas cxx/python sí pasaron al final. No se convirtió en SKIP.
- **Hipótesis y reintento `51246393723` (commit `1248a42`):** 4 GiB de RAM
  elimina el OOM del sysroot y reduce presión de memoria; timeout acotado de
  rollback 1200→3000 s permite terminar la activación TCG (mantenimiento
  interno sigue limitado a 600 s). Workflow main incluye prefetch `/system`,
  copia local y 4 GiB; se monitoriza en background. Pendiente P0
  `51202258208`.
- **Suite completa local:** `python3 -m unittest discover -s tests -q`
  terminó `RC=0` (en background) sobre `256fc2d`; lint `51237903822` success.

### P0 MicroVM `51202258208`: FAIL y reintento focalizado (sesión 35, 2026-12-23)

- **Resultado:** FAIL (24 FAIL / 70 PASS / 0 SKIP; `exit_code=24`,
  `max_rss_kb=2403400` con guest 1 GiB y commit `639004d`). Evidencia de
  fallo conservada: `docs/evidence/m22/final/p0-microvm-aarch64-51202258208-FAIL.{log,json}`.
- **Análisis de causa raíz:** el primer `nix profile upgrade --all` (timeout
  300 s) fue interrumpido durante el hook/activación bajo TCG y dejó el
  estado de perfil/activación incoherente; esto arrastró `pkg install
  ripgrep`, rollback/E2, `pkg remove`, `profile add` y E6/glibc. Además
  `nix profile add termux-glibc` agotó 1800 s durante activación (mantenimiento
  Python + snapshot/diff/delta-plan) y la reinstalación fresca usó un timeout
  fijo de 1800 s para `install --swap` bajo TCG (el `prepare` sí terminó).
  No es debilidad criptográfica ni FAIL funcional de AVD (AVD x86_64 pasó
  95 PASS/0 SKIP en el mismo run).
- **Corrección de harness (commit `31b9968`, sin tocar artefacto rc1):**
  timeouts acotados para TCG en `ci/android-fresh-p0.sh`: `upgrade --all`
  300→1800 s, instalaciones/rollbacks/profile add 300–1800→1200–3600 s,
  reinstalación usa `P0_PREPARE_TIMEOUT`/`P0_INSTALL_TIMEOUT` (5400/7200 s);
  entrada `skip_avd` para reintentar solo MicroVM sin duplicar AVD ya
  validado (disciplina de CI). Tests `test_p0_fresh_gate`/`test_ci_plan`
  39 OK; YAML parse OK.
- **Reintento focalizado `51250276023`** (commit `31b9968`, `skip_avd=true`,
  release_tag `v0.4.0-m22-rc1`, 4 GiB + prefetch + timeouts acotados),
  monitorizado en background. Pendiente confirmar si 4 GiB elimina el OOM y
  si los timeouts acotados permiten P0 MicroVM bajo TCG sin aumentar el
  presupuesto global del job (350 min).

### Declarativo MicroVM reintento `51246393723`: FAIL 3 y diagnóstico de memoria (sesión 35)

- **Resultado:** FAIL (3 FAIL, `exit_code=3`, `max_rss_kb=3161836`, guest
  4 GiB, `selinux_enforcing_verified=true`); log/JSON en
  `docs/evidence/m22/final/m22decl-aarch64-51246393723-FAIL.{log,json}`.
- **Mejorado vs `51222881673`:** el rollback del perfil compartido ya pasó
  (timeout 3000 s y 4 GiB), B-demo/CJSON-demo, tests C y plantilla Python
  pasaron; A-demo falló al inicio por `signal 9` en el builder trivial
  `termuxpkgs-resource-dir.drv`, y `plantilla cxx` por `signal 9` en
  `termuxpkgs-sysroot.drv`; `env show` falló en cascada porque `demo_a_out`
  quedó vacío. No hay timeout de mantenimiento ya.
- **Hipótesis pendiente de comprobar:** los derivaciones triviales de
  toolchain (solo `ln -s`) mueren por OOM/kill del guest de forma
  intermitente (B-demo sí pudo construirlas después), compatible con RAM real
  del guest no efectiva o presión de memoria de Nix bajo TCG. Se lanzó sonda
  diagnóstica de `MemTotal`/cgroup en MicroVM 4096M (`m22-swap-smoke.yml`
  run `51271120530`, commit `c724032`) antes de repetir el gate.

### Sonda de memoria 4096M y ajuste a 8 GiB (sesión 35, 2026-12-23 07:05 UTC)

- **Sonda `51271120530` (m22-swap-smoke, 4096M):** `SUCCESS`, evidencia
  `docs/evidence/m22/smoke/swap-51271120530-4096M.{log,json}`:
  `MEMINFO: MemTotal:=3998464kB MemAvailable:=3874424kB SwapTotal:=0kB`,
  cgroup `n/a`, `max_rss_kb=912448`, swap 0. Confirma que el guest ve los
  4 GiB solicitados (no hay truncamiento de QEMU); por tanto los `signal 9`
  intermitentes en `resource-dir`/`sysroot` son presión real de memoria del
  guest durante evaluación/build Nix (pico >4 GiB, agravado por page cache),
  no un fallo de inyección de RAM. **(Corrección sesión 37: la hipótesis de
  presión/OOM para los `signal 9` con 4–8 GiB quedó refutada; la causa real
  es NixOS/nix#2176, ver más abajo.)**
- **Ajuste:** `52a2610` sube `TERMUX_MICROVM_RAM=8192M` en los tres jobs M22
  (runner público `ubuntu-24.04-arm`: 4 vCPU/16 GB), añade sonda
  `/proc/meminfo` y línea `run-microvm-ci: RAM configurada=...`. Reintento
  declarativo rc1 `51272491438` (commit `52a2610`, `skip_avd=true`, 8 GiB);
  P0 rc1 `51250276023` seguía en ejecución con 4 GiB/timeouts acotados.

### Declarativo MicroVM `51272491438` GREEN con 8 GiB (sesión 35, 2026-12-23 09:15 UTC)

- **Resultado:** SUCCESS/`completed`; `RESULTADO: FAILS=0` (59 PASS, 0 FAIL,
  0 SKIP; AVD equivalente 63 por 4 checks extra de descarga remota vs
  prefetch local), JSON `ok=true`, `exit_code=0`, `signal=0`, `timed_out=false`,
  `selinux_enforcing_verified=true`, `enforce/enforce_boot=1`,
  `max_rss_kb=3280836`, `boot_ms=4185.8`, `prep_ms=30.9`; sonda guest
  `MemTotal:=8112884kB MemAvailable:=7860148kB SwapTotal:=0kB` (8 GiB
  efectivos). Evidencia:
  `docs/evidence/m22/final/m22decl-aarch64-51272491438.{log,json}`.
- **Causa raíz (hipótesis de entonces, corregida en sesión 37):** con 4 GiB
  los builders triviales de toolchain
  morían por `signal 9` intermitente al evaluar/construir bajo Nix+TCG;
  elevar a 8 GiB (commit `52a2610`, runner arm64 16 GB) coincidió con un
  pase completo, pero la causa real era `NixOS/nix#2176` (corrida
  diagnóstica `51323546503`, ver sesión 37); verificar que el run completo
  pasa, incluidas plantillas cxx/python, A/B/CJSON, lock selectivo,
  `termux-nix env` y rollback del perfil compartido. Tiempo: bootstrap rc1
  con `check_links` antiguo 1593+1506 s (~52 min); resto de pruebas ~? hasta
  completar. Evidencia de fallos previos conservada (`-FAIL.*`).
- **Pendiente:** P0 MicroVM rc1 `51250276023` (4 GiB, timeouts acotados,
  `skip_avd=true`) seguía en ejecución a las 09:16 UTC; monitor
  `gh run watch` reanudado tras reinicio de cuota API.

### P0 rc1 `51250276023` agotó 19800 s (timeout) y decisión de publicar rc2

- **Resultado:** FAIL por `timed_out=true` a los 19 800 s (5.5 h) con
  `exit_code=-1`, `max_rss_kb=3902928`, 4 GiB (sin OOM en este run). Evidencia
  `docs/evidence/m22/final/p0-microvm-aarch64-51250276023-FAIL.{log,json}`.
  Avanzó mucho respecto al primer intento: pasaron `nix profile upgrade --all`,
  E6/glibc (`grun`/`ld.bfd`/`gencat`), GC, fixtures de fallo y rollback/cleanup.
- **FAIL restantes antes del timeout:** `pkg install vim neovim git ripgrep`
  falló con `nix build` silenciando stderr (`no se pudo resolver/descargar`;
  narinfos aarch64 200 verificados, probable timeout de red 10/60 s del
  `nix.conf` bajo slirp); cascada en `vim/nvim/git/rg`, `pkg remove vim` y
  coexistencia Bionic; fixture `py3compile` excedió `run_engine` 180 s
  (`compact` terminado) aunque la activación se registró. El timeout de 5.5 h
  llegó durante la reinstalación fresca (el bootstrap rc1 antiguo cuesta
  ~81 min por ciclo ×2 y los tests TCG ~4 h; CI GitHub tiene máximo 6 h por
  job), por lo que rc1 no puede cerrar P0 MicroVM en el presupuesto de CI.
- **Correcciones de harness (commit `c9fab97`):** `termux-nix` imprime las
  últimas líneas de stderr del `nix build` fallido (producto, diagnóstico
  fail-closed sin cambiar aceptación); P0 `NIX_CONFIG` con
  `connect-timeout=60`, `stalled-download-timeout=300`, reintentos 5 (sin
  tocar `max-jobs` que exige el test de config de usuario); `run_engine`
  180→600 s; MicroVM P0 job 360 min y guest 20 700 s. Tests focalizados OK.
- **Decisión:** publicar **`v0.4.0-m22-rc2`** desde `c9fab97` (pre-release,
  sin tocar `v0.3.0-m21` ni reutilizar rc1) con el bootstrap optimizado
  (`check_links` sin fork, `termux-nix` diagnóstico) y validar la matriz
  completa sobre sus bytes exactos; rc1 queda histórico con evidencia de
  fallos honesta. Bootstraps rc2 lanzados
  `51309020712` (x86_64) y `51309025825` (aarch64), monitores asíncronos.

### Candidato `v0.4.0-m22-rc2` y matriz de gates (sesión 36, 2026-12-23 10:31 UTC)

- **Bootstraps rc2 (desde `c9fab97`, pre-release, `latest` sigue
  `v0.3.0-m21`):**
  - x86_64 `9df00a22edf5b004412b99327b3a04d5850854d9d446686c7c09d92e54bc4202`
    (114457718 B), run `51309020712` SUCCESS.
  - aarch64 `6ead1ff8fb851213e8c4a846703db1d48dcb2690cb59a8e718733fe54ca8f8c3`
    (112480129 B), run `51309025825` SUCCESS.
  - firmas `.json.sig` verificadas con `keys/catalog-metadata.pub.pem`;
    `termux-nix-bootstrap` coincide con `scripts/termux-nix-bootstrap`
    (`f692db9d…09aa`); release rc2 solo tiene assets bootstrap/keys/script
    (prerelease).
- **Candidato/manifiesto:** primer `candidate.yml` `51309708540` falló al
  publicar porque `catalog-snapshots` alcanzó el tope de 1000 assets de
  GitHub Releases (`file_count limited to 1000 assets per release`; B13/B14)
  al intentar subir copias inmutables con names nuevos; rc1 ya había llenado
  el cupo con las copias del snapshot `95c626f` (misma revisión de contenido).
  Corregido: `candidate-manifest.py` conserva `content_rev` legado basado en
  `catalog.tsv` para reutilizar assets idénticos sin subirlos (verify exige
  coherencia entre roles), y `candidate.yml` publica los 4 metadatos
  (manifiesto/pin/firmas) en el Release del tag si `catalog-snapshots` está
  lleno. Commit `1ad7d69`; rerun `51310187220` en curso.
- **Gates rc2 lanzados sobre bytes exactos** (commit workflow `1ad7d69`):
  `p0-fresh-gate` `51310237420` (AVD+migration+MicroVM), `m22-s2-p1`
  `51310243289` (AVD+MicroVM), `m22-declarative` `51310249430`
  (AVD+MicroVM); monitores asíncronos.
- **Nota:** P0 MicroVM con bootstrap rc2 rápido debe ahora caber en
  `--timeout 20700`/job 360 min; `NIX_CONFIG` de P0 con timeouts 60/300 y
  diagnóstico de stderr de `nix build`; 8 GiB en todos los jobs M22.

- **Candidato rc2 publicado y verificado (2026-12-23 10:35 UTC):**
  `candidate.yml` `51310187220` SUCCESS; manifiesto
  `candidate-v0.4.0-m22-rc2.json` y pin
  `pin-termux-nix-v0.4.0-m22-rc2.json` (ycopias `.sig`) descargados del
  Release rc2 y verificados con `candidate-manifest.py verify` y
  `openssl pkeyutl` (`ok:true`, 10 fuentes, snapshots `a855aa85…` y
  `8f68ad80…`); `releases/latest` sigue `v0.3.0-m21`.

### Avance rc2 (2026-12-23 10:48 UTC)

- **Benchmark rc2 `51310382598` SUCCESS:** `RESULTADO: BENCH FAILS=0`;
  4 intentos válidos, 3 seleccionados; 22 ops comparables; vs baseline M21
  `51074595862`: activación -92.7..-92.8%, `nix_store_gc` -12.1%,
  `nix_profile_add_ripgrep` -4.7%, resto entre -3.8% y +2.6%;
  **0/22 ops con regresión >15%** (mejora clara frente al run rc1
  `51202273947` que sufrió ruido/regresiones; ambos conservados). Fixtures
  `pkg_rollback_fixture`/`pkg_upgrade_real_fixture` siguen omitidos
  honestamente (misma causa baseline). Evidencia:
  `docs/evidence/m22/candidate-bench-rc2-51310382598.{log,json}`.
- **P0 AVD rc2 `51310237420`: PASS.** AVD fresco 95 PASS/0 SKIP
  (`final/p0-fresh-x86_64-51310237420.log`, `RESULTADO: FAILS=0 PASS=95
  SKIP=0`; guest 3 GiB+swap) y migración 31 PASS/1 SKIP honesto
  (`final/p0-migrate-x86_64-51310237420.log`). MicroVM rc2 seguía en curso.
- **AVD P1/decl rc2 primera pasada (`51310243289`/`51310249430`):**
  P1 AVD falló antes del gate en instalación inicial de Termux
  (`TermuxInstaller`: `dpkg: command not found` en bootstrap second stage,
  fallo transitorio del AVD); decl AVD falló con `signal 9` en builders
  `resource-dir`/`sysroot` con 3072 MB (se atribuyó entonces a OOM
  intermitente; causa real NixOS/nix#2176, sesión 37).
  Corregido harness `624635e`: memoria AVD 6144 MB para modos M22
  (`freshp0|p0migrate|s2m22|m22decl|m22bench`); relanzados solo AVD
  `51313255417` (s2m22) y `51313261170` (m22decl) sobre rc2. Los MicroVM
  rc2 originales siguen en curso.

### rc2 AVD: fallos de entorno y aislamiento de NIX_CONFIG (2026-12-23 11:00 UTC)

- **P1 AVD `51313255417`:** falló ANTES del gate Nix por bootstrap inicial
  de la APK Termux en AVD (`TermuxInstaller`: staging `usr-staging` no
  borrable y `symlink failed: ENOENT`); no es fallo de Nix/Termux Nix.
  Relanzado `51315350029` sobre `57391ff`.
- **Declarativo AVD `51313261170` (6 GiB):** 6 FAIL; `resource-dir`/`sysroot`
  mueren por `signal 9` igual que en MicroVM 4 GiB. Diferencia clave vs AVD
  rc1 verde (`51218186993`): `ci/android-m22-declarative.sh` fijaba
  `NIX_CONFIG` con `max-jobs=1` para todos los entornos; se confinó el
  override TCG a MicroVM (`M22_TCG_NIX_CONFIG=1` desde workflow; AVD usa
  `nix.conf` nativo con `max-jobs=2`, commit `57391ff`). Relanzado AVD
  declarativo `51314887457`. Si persiste sin `NIX_CONFIG`, se investigará
  como interacción del bootstrap rc2/entorno Android, no se ocultará.

- **P1 AVD rc2 `51315350029` SUCCESS:** `RESULTADO: FAILS=0`, 113 PASS,
  0 SKIP; evidencia `final/s2-p1-x86_64-51315350029.log` (AVD 6 GiB).
- **Declarativo AVD rc2 sin NIX_CONFIG `51314887457`: FAIL 9** con 6 GiB;
  `resource-dir`/`sysroot` siguen muriendo por `signal 9`; por tanto no era
  `NIX_CONFIG` el desencadenante. P1 AVD sí construyó sus tests C en el mismo
  bootstrap/harness, pero atribuirlo a memoria fue incorrecto: la causa real
  es NixOS/nix#2176 (sesión 37). Subido AVD `m22decl` a 8 GiB (`3af28b5`),
  reintento `51316802404`; luego `51318771300` (control rc1) y
  `51320846865` (53e65fe) siguieron fallando, lo que llevó al diagnóstico.

### Causa raíz de `signal 9` en builders triviales: NixOS/nix#2176 (sesión 37, 2026-12-23 11:40–12:00 UTC)

- **Corrección de la hipótesis OOM:** los `signal 9` con 4/6/8 GiB y
  `MemAvailable` 5,6–7,9 GB no eran OOM. La corrida diagnóstica
  **`51323546503`** (commit `50e38ff`, AVD x86_64 8 GiB, log
  `docs/evidence/m22/final/nix2176-diag-x86_64-51323546503.log`) mostró con
  `nix build -vvvv`: `ulimit -t` ilimitado, `nix.conf` de `$PREFIX/nix/etc` y
  `$PREFIX/etc/nix/nix.conf` idénticos, sin config de usuario, `timeout=0`,
  `max-silent-time=0`, `max-build-log-size=0`, `max-jobs=1`,
  `sandbox=false`, `filter-syscalls=false`; el primer build directo murió en
  17,38 s con `building termuxpkgs-resource-dir.drv: got EOF` →
  `killing process 7741` → `builder failed due to signal 9 (Killed)`.
  Inmediatamente después, el mismo build y tres derivaciones triviales
  pasaron; no hubo OOM/lmkd en `logcat-kernel`/`dmesg`.
- **Mecanismo:** `NixOS/nix#2176` (upstream Nix 2.36). Los builders
  `mkToolchainDerivation` usan `bash -c '...; ln -s ...'`; bash reemplaza su
  proceso por el último coreutils, que cierra stdout/stderr en su `atexit`
  (`close_stdout`) antes de salir. Nix recibe EOF del log y manda `SIGKILL`
  al grupo antes de que el proceso termine; bajo contención (AVD/TCG) el
  `waitpid` ve `signal 9`. Es probabilístico y afecta a
  `termuxpkgs-sysroot`/`resource-dir`/`cc-wrapper` (de ahí fallos iniciales y
  éxitos posteriores en la misma corrida).
- **Fix de producto (fuera de rc2):** `4541fc1` añade `exit $?` final en
  `mkToolchainDerivation` (`nix/termuxpkgs/default.nix`) y test estático en
  `tests/test_termuxpkgs.py`; el snapshot `95c626f`/bootstrap rc2 son
  inmutables, así que hace falta nuevo snapshot/rc3 para validarlo como
  producto. No se declara corregido en rc2.
- **Mitigación de harness:** `1d0752d` añade en `ci/android-m22-declarative.sh`
  y `ci/android-s2-p1-m22.sh` un wrapper de `nix` en PATH que reintenta
  (máx. 5) solo si stderr tiene `builder failed due to signal 9 (Killed)` y
  el drv es `termuxpkgs-(sysroot|resource-dir|cc-wrapper)`, registrando
  `AVISO: NixOS/nix#2176 ...` y `AVISO-NIX2176` en `finish()`. No toca
  assertions/firmas ni convierte FAIL/SKIP en PASS; se retiró el DIAG
  temporal y las opciones `--option timeout 0` (no eran la causa). Workflow
  AVD guarda `logcat-kernel.txt`.
- **Pruebas locales:** `python3 -m unittest tests.test_m22_declarative
  tests.test_termuxpkgs -q` OK (28 tests, 1 skip); wrapper probado con nix
  falso (reintenta solo el drv/patrón exacto, conserva rc y registra log);
  suite completa `python3 -m unittest discover -s tests -q` **RC=0** sobre
  `1d0752d`; `bash -n`/YAML OK.
- **Gates rc2 y corrección de hash:** AVD declarativo limpio `51324890890`
  sobre `1d0752d` terminó **FAIL 1** (`62 PASS`, 2 reintentos
  `AVISO-NIX2176` correctos, todos los checks funcionales PASS) porque el
  workflow calcula `M22_EXPECT_TERMUXPKGS_SHA256` del checkout y `4541fc1`
  cambió el hash de `nix/termuxpkgs` a `523ae931…` frente al snapshot rc2
  publicado `ecf36329…`. Evidencia conservada en
  `final/m22decl-x86_64-51324890890-FAIL.log`; MicroVM declarativo
  `51325072999` (mismo commit) se canceló por estar condenado al mismo
  mismatch. `c743323` revierte `nix/termuxpkgs` al snapshot rc2 y guarda el
  diff del fix en `docs/patches/nix2176-mktoolchain-exit.patch` (para rc3).
  Relanzados sobre `c743323`: AVD declarativo `51326194694`, MicroVM
  declarativo `51326208447` (skip_avd). MicroVM P1 `51325088726` y AVD P1
  `51325661911` (s2m22) no comparan el hash del repo y siguen en curso sobre
  `1d0752d`; P0 MicroVM rc2 `51310237420` sigue en curso (sin wrapper, job
  iniciado 10:32). Resultados se archivan al cerrar.
- **Fallo P1 por orden de stderr con wrapper:** AVD P1 `51325661911`
  (`1d0752d`) falló 13 FAIL porque `ci/android-s2-p1-m22.sh` fusionaba
  `nix build ... > log 2>&1` y tomaba `tail -n1`; al reproducir stderr
  después de stdout, la última línea era `copying path ...`. Log conservado
  en `final/s2-p1-x86_64-51325661911-FAIL.log`. Se anclaron ambos parsers
  (`built=` y bin de tests C) a rutas absolutas al inicio de línea en
  `426b33f`, y se canceló P1 MicroVM `51325088726` (mismo fallo). Relanzado
  P1 completo AVD+MicroVM `51326886033` sobre `426b33f`. Los runs
  declarativos `51326194694` (AVD) y `51326208447` (MicroVM) no usan parsing
  fusionado de `nix build` y siguen en curso sobre `c743323`.

### Cierre rc2: gates finales y P0 MicroVM FAIL por timeouts NAR 10 s (sesión 38, 2026-12-23 12:45–13:40 UTC)

- **Independientes/locales:** suite completa `python3 -m unittest discover -s
  tests -q` **RC=0** sobre `426b33f` (logs en `/tmp/opencode/full-tests-*.log`);
  lint `51326866571` success sobre `426b33f`; `bash -n` y YAML OK.
- **Decisión de parche #2176:** el workflow declarativo compara
  `termuxpkgs-hash.py nix/termuxpkgs` con el snapshot rc2 `ecf36329…`; el fix
  `4541fc1` cambiaba el hash a `523ae931…` y hacía fallar el gate
  (`51324890890`: 62 PASS funcionales, 2 reintentos #2176, 1 FAIL solo por
  hash; log conservado `final/m22decl-x86_64-51324890890-FAIL.log`). `c743323`
  revierte `nix/termuxpkgs` al snapshot y guarda el diff en
  `docs/patches/nix2176-mktoolchain-exit.patch` (aplicar en snapshot/rc3).
- **P1 parser fix:** `51325661911` (`1d0752d`) falló 13 por el orden
  stderr/stdout del wrapper en `nix build ... 2>&1` (log
  `final/s2-p1-x86_64-51325661911-FAIL.log`); `426b33f` ancla ambos parsers a
  `^/...nix/store/...`; P1 MicroVM bg `51325088726` se canceló por el mismo
  motivo (config condenada).
- **Gates rc2 verdes finales:**
  - AVD x86_64 4 KiB: P0 fresco/migración `51310237420` (95 PASS/0 SKIP;
    31 PASS/1 SKIP honesto); P1 `51326886033` 113 PASS/0 SKIP/0 FAIL
    (`final/s2-p1-x86_64-51326886033.log`); declarativo `51326194694` 63
    PASS/0 SKIP/0 FAIL (2 reintentos `AVISO-NIX2176`; hash `ecf36329…` OK;
    `final/m22decl-x86_64-51326194694.log`).
  - MicroVM aarch64 4 KiB SELinux enforcing: P1 `51326886033` 109 PASS/0
    SKIP/0 FAIL (`exit_code=0`, 1 reintento #2176; evidencia
    `final/s2-p1-aarch64-51326886033.{log,json}`); declarativo `51326208447`
    59 PASS/0 SKIP/0 FAIL (`exit_code=0`, 4 reintentos #2176; evidencia
    `final/m22decl-aarch64-51326208447.{log,json}`). Diferencia 109 vs 113:
    checks de descarga/instalación del harness AVD (mismos checks S2/P1).
- **P0 MicroVM rc2 `51310237420`: FAIL 7 (87 PASS, 0 SKIP, `exit_code=7`,
  sin timeout, SELinux enforcing, `max_rss_kb=3947724`, 2 h 58 min):**
  evidencia `final/p0-microvm-aarch64-51310237420-FAIL.{log,json}`.
  `pkg install vim neovim git ripgrep` falló porque el NAR
  `termux-tree-sitter-0.27.3-aarch64` (`nar-aarch64-36/0yzghygl….nar.xz`) dio
  `Operation timed out after 10049 milliseconds with 0 bytes received`; la
  caché se deshabilitó 60 s y no pudo materializarse `termux-neovim`; la
  transacción cayó completa (4 binarios ausentes), `pkg remove vim` dio `no
  instalado: vim` y `coexistencia Bionic` falló en cascada (7 FAIL).
  **Causa raíz:** `scripts/termux-nix` fija en `NIX_PROFILE_DL_OPTS`
  `--option stalled-download-timeout 60 --option connect-timeout 10
  --option filetransfer-retry-attempts 3` (líneas 2534–2536) para
  `pkg install` moderno; CLI de Nix vence a `NIX_CONFIG=60/300` del harness,
  así que el NAR murió a los 10 s; bajo slirp/TCG es esperable. No es
  `NixOS/nix#2176` (no hay `signal 9`). Mismo patrón que rc1
  `51250276023`. No corregido en rc2 inmutable: para rc3 hacer configurables
  esos timeouts en `scripts/termux-nix` (60/300/5 o respetar `NIX_CONFIG`) +
  test; P0 MicroVM rc2 queda **FAIL 7** honesto (AVD P0 PASS 95/0).
- **Estado final:** `v0.3.0-m21` sigue `releases/latest` y pin intacto;
  `v0.4.0-m22-rc2` pre-release con gates AVD completos, P1/declarativo
  MicroVM verdes y P0 MicroVM FAIL 7 documentado; no se promueve estable.
  Placeholders del informe completados; documentación y evidencia pendientes
  de commit final con `git add -f`.

### Sesión 39 — RC3: política de descargas, NixOS/nix#2176 y metadatos (2026-12-23 17:30–18:40 UTC)

- **Commits:** `625e600` (política de descargas, parche #2176 integrado,
  soporte `catalog-snapshots-2`, bootstrap `export_own_cache`), `0580ff4`
  (hallazgos de auditoría: defaults validados en P0/M15, `reconcile`,
  `verify_manifest` fail-closed, `prune-snapshots` rc=3 valida pins,
  clasificador, benchmark `RELEASE_TAG`), `78403d9` (locks declarativos al
  snapshot S1 `b1a4446e…`/`92561eeb…`, agregador `3d0de8e2…`, defaults de
  gates rc3, fixture E5 en P0).
- **Auditorías adversariales (3 subagentes DeepSeek solo lectura):**
  detectaron y se corrigieron antes de publicar RC3: test existente
  `test_pkg_frontend` roto por defaults nuevos; M15 esperando 10/60/3;
  `verify_manifest` con bloque de validación de fuentes opt-in como código
  muerto; P0 sin validar defaults del bootstrap; solapamiento de categorías
  en el clasificador (DNS/timeout de conexión); falta de fixture E5 de dos
  store paths del mismo paquete en P0; `prune` rc=3 sin validar pins;
  `candidate.yml` sin release de inmutables para `catalog-snapshots-2`.
  `docs/patches/nix2176-mktoolchain-exit.patch` aplicado en
  `nix/termuxpkgs/default.nix`; hash nuevo
  `523ae9313db79e27bcb700039fcb853442134a2c59a34b84f6103b203e8b502e`.
- **Descargas:** `NIX_PROFILE_DL_OPTS=()` y hook sin `--option` de red;
  defaults 60/300/5/0 + http2=false/http-connections=2 escritos por
  bootstrap/`nix-bootstrap-init`/`ensure_flake_conf` solo si faltan;
  `NIX_CONFIG`/CLI/usuario tienen precedencia; clasificación
  signature/HTTP/temporal/stalled/connection; rollback conservado.
  `tests/test_download_policy.py` (6 tests) y suite focalizada 148 OK.
- **Metadatos B13/B14:** creado Release `catalog-snapshots-2` (pre-release,
  `latest` intacto) y copiado pin rc2 para retention. Secuencia de
  publicación:
  - prep bootstraps (commit `625e600`) runs `51399389821` x86_64/
    `51399397507` aarch64 con `export_own_cache=true` (sin release),
    own-cache tars en `catalog-cache`.
  - publish S1 (`catalog-snapshots-2`, `base_flake_url` rc2):
    `51400294862` x86_64 y `51400303231` aarch64 success en `publish`;
    snapshots `b1a4446e…`/`92561eeb…`, agregador `3d0de8e2…`; pages jobs
    compitieron por `group: pages` (aarch64 pages cancelado, x86 pages
    desplegó y verificó). `termuxpkgs=523ae931…` correcto.
  - `examples/m22` actualizado a S1 en `78403d9`; bootstraps finales rc3
    (commit `78403d9`) runs `51402170090` x86_64 (`e4ac1178…6de`,
    114449728 B) y `51402179689` aarch64 (`43e5c4f8…8a33`,
    112551590 B), ambos success, firmas verificadas, `termux-nix`
    `803.78403d953b1a`; Release `v0.4.0-m22-rc3` pre-release.
  - publish S2 (`deploy_pages=false`, `verify=false`, `max_tars=5`,
    `base_flake_url` S1): `51403900674` x86_64 y `51406459060` aarch64
    success; snapshots finales `faec40c8…`/`9967d7e2…`, agregador
    `2ddc4c83…`; catálogo S2 con `termux-nix 803.78403d953b1a` y flake con
    `termuxpkgs=523ae931…`. Retención retiró 22 assets de 2 snapshots
    antiguos no pinneados fuera de ventana (rc2/M21 protegidos por pins).
  - Pages `51407677781` success sirve ambos snapshots S2 y
    `latest.json` `2ddc4c83…`; `candidate.yml` `51407683797` success
    publicó `candidate-v0.4.0-m22-rc3.json` y
    `pin-termux-nix-v0.4.0-m22-rc3.json` (+ firmas) en `catalog-snapshots`
    (10 fuentes, `not_stable=true`, `latest=v0.3.0-m21`); verificación
    local con `candidate-manifest.py verify`/openssl OK y HEAD 200 en los
    22 artefactos de main/agregador. Evidencia en
    `docs/evidence/m22/final/rc3-bootstrap/`, `rc3-snapshot/` y
    `candidate-v0.4.0-m22-rc3.*`.
- **Bug de API local:** el `gh run watch` masivo de 6 gates agotó el cupo
  de la API REST del usuario (5000/h, reset ~19:20 UTC), haciendo que los
  watchers salieran con rc=1 sin que los jobs fallasen. Se relanzó
  monitorización en segundo plano con `sleep` largo y consultas cada 300 s
  para no repetir el bucle de alta frecuencia.


### Sesión 40 — primera matriz RC3: PASS AVD/P1/bench, fallos de harness en P0 MicroVM y declarativos (2026-12-23 18:41–21:48 UTC)

- **Gates lanzados sobre bytes rc3 (`78403d9`):** P0 `51409466724`, S2 P1
  `51409483154`, declarativo `51409492938`, benchmark `51409500793`;
  flake remoto `51409507489` y retención `51409519369` success.
- **PASS reales rc3:**
  - P0 AVD x86_64 `51409466724`: fresco **97 PASS / 0 SKIP**
    (`p0-fresh-x86_64-51409466724.log`; valida defaults 60/300/5/0 +
    http2/2 sin NIX_CONFIG, E5 fixture, E2, glibc/grun, GC, SIGKILL,
    rollback/cleanup/reinstalación); migración **31 PASS / 1 SKIP honesto**
    (`p0-migrate-x86_64-51409466724.log`).
  - S2 P1 AVD `51409483154` **113 PASS / 0 SKIP / 0 FAIL**
    (`s2-p1-x86_64-51409483154.log`); MicroVM aarch64 4 KiB **109 PASS / 0
    SKIP / 0 FAIL**, `exit_code=0`, SELinux enforcing
    (`s2-p1-aarch64-51409483154.{log,json}`; sin reintentos #2176).
  - Benchmark `51409500793` **SUCCESS** `RESULTADO: BENCH FAILS=0`, 4
    intentos válidos, seleccionados 3, 22 ops comparables, **0/22
    regresiones >15%** vs baseline M21 (activación −92.9..−93.6%,
    `nix_profile_add_ripgrep` −16.4%, `nix_store_gc` −22.7%,
    `s2_ripgrep_build_run` +11.0%; fixtures upgrade/rollback omitidos
    honestamente igual que baseline). Evidencia
    `candidate-bench-rc3-51409500793.{log,json}`.
  - Retención `51409519369` `deleted=0` y flake remoto `51409507489`
    `FAILS=0 SKIPS=0` (ver sesión 39); `candidate.yml` `51407683797` y
    Pages `51407677781` success.
- **Fallo P0 MicroVM rc3 `51409466724`: FAIL 7 / 89 PASS / 0 SKIP** —
  **harness, no producto**: la descarga NAR ya pasó con los defaults rc3
  (sin timeout; E2 resolvió hasta `nix build`), pero `p0-fresh-gate.yml` no
  lanzaba `run-microvm-ci.py --pty`, y Nix 2.36 abortó con `error: opening
  pseudoterminal master: No such file or directory`; cascada E2 (vim,
  nvim, git, rg, `pkg remove vim`, coexistencia Bionic) y PASS de E5. Log
  conservado en `p0-microvm-aarch64-51409466724-FAIL.{log,json}`. Fix de
  harness `7062dd5`: `--pty` + normalización `tr -d '\r'`; AVD/migración ya
  PASS se conservan (`skip_avd=true` en reintento focalizado).
- **Fallo declarativo rc3 `51409492938`: AVD 6 FAIL / MicroVM 3 FAIL** —
  **harness/ejemplos, no producto**: `examples/m22/*/flake.lock` se
  actualizó al agregador S1, pero `flake.nix` seguía con
  `termux.url = tarball+.../catalog-snapshots/termux-multiarch-95c626f9...`
  (rc2); Nix usó el flake viejo sin `exit $?`, produciendo `signal 9` en
  `termuxpkgs-sysroot` (AVD 3 demos; MicroVM A/B) y cascada en
  `demo_a_out` vacío (`env show` con `paths != ['']`), B `verify`, etc.
  Logs conservados `m22decl-x86_64-51409492938-FAIL.log`,
  `m22decl-aarch64-51409492938-FAIL.{log,json}`. Fix `7062dd5`: `flake.nix`
  y lock fijan agregador S2 `2ddc4c83…`/snapshots `faec40c8…`/`9967d7e2…`
  (con fix #2176), test anti-deriva en `test_m22_declarative.py`; reintento
  `51445981195` sobre `7062dd5`.
- **Reintentos focalizados:** P0 MicroVM `51445974855` (`7062dd5`,
  `skip_avd=true`) y declarativo `51445981195` (`7062dd5`), monitor de baja
  frecuencia en segundo plano. Resultados finales al cierre.

### Sesión 41 — rc3 P0 MicroVM: --pty, rootfs y gencat bajo PTY (2026-12-24 00:00–04:10 UTC)

- Reintento P0 MicroVM `51445974855` (commit `7062dd5`, `--pty`): **FAIL 3
  / 94 PASS / 0 SKIP**, `exit_code=3`; E2/E5/glibc-runner pasaron y el
  rootfs 3072 MB se llenó en `nix profile upgrade --all` (`No space left on
  device`), con `gencat` fallando en ese estado. Evidencia
  `p0-microvm-aarch64-51445974855-FAIL.{log,json}`. Fix `3a208c3`:
  `--size-mb 6144` para P0 MicroVM.
- Declarativo `51445981195` (`7062dd5`, examples lock+flake.nix S2): **PASS
  AVD 63/0 SKIP/0 FAIL y MicroVM 59/0 SKIP/0 FAIL**, `exit_code=0`, SELinux
  enforcing, sin reintentos #2176; evidencia `m22decl-*-51445981195.*`.
- Reintento P0 MicroVM `51468742631` (`3a208c3`, rootfs 6 GiB): **FAIL 1 /
  96 PASS / 0 SKIP** (`exit_code=1`), solo `glibc/bin/gencat no ejecuta`.
  Diagnóstico: con `--pty`, stdin es PTY; `gencat` sin argumentos lee stdin
  y agota `timeout 60` dos veces. Bajo host y `qemu-aarch64` con stdin EOF
  el binario devuelve rc=0 y 36 bytes de catálogo; no es fallo de producto
  ni de loader (grun/ld.bfd pasan). Evidencia
  `p0-microvm-aarch64-51468742631-FAIL.{log,json}`. Fix `0f6be35`:
  `</dev/null` en ambas invocaciones de `gencat`; test estático.
- Reintento final focalizado P0 MicroVM `51504552199` (`0f6be35`,
  `skip_avd=true`; AVD fresco/migración rc3 `51409466724` se conservan:
  mismo release/artefacto y `ci/android-fresh-p0.sh` sin cambios AVD):
  **SUCCESS**, **97 PASS / 0 SKIP / 0 FAIL**, `exit_code=0`,
  `RESULTADO: FAILS=0 (PASS=97 SKIP=0)`, `pty=true`, `boot_ms=5763.1`,
  `max_rss_kb=4491420`, `selinux_enforcing_verified=true`, sin timeout ni
  reintentos #2176; evidencia `docs/evidence/m22/final/p0-microvm-aarch64-51504552199.{log,json}`.
  Con esto todos los gates alcanzables rc3 quedan verdes; límites B6/B22/
  Pacman/B13-B14/B2 se conservan documentados.

### Sesión 42 — auditoría final M22 release readiness y eficiencia (2026-12-24 08:26–08:44 UTC)

- **Objetivo:** cerrar M22 con auditoría independiente de estado real, UX,
  regresiones históricas, distribución, compatibilidad Android y eficiencia;
  sin lanzar campañas pesadas ni tocar bytes rc3.
- **Reconstrucción de estado (comandos):** `git status/log` (HEAD `c94def6`,
  árbol limpio al inicio), `gh api releases/latest` (`v0.3.0-m21`), `gh
  release view v0.4.0-m22-rc3` (`isPrerelease=true`, 11 assets, 2 bootstraps
  inmutables), `gh run list`/`gh api actions/runs` (298 runs M22 previos a
  RC3: 200 success/80 failure/18 cancelled; 39 runs RC3: 30/6/3).
- **Verificación local reutilizando evidencia:** `openssl pkeyutl -verify` OK
  para manifiestos bootstrap rc3, candidate/pin rc3 y
  `termux-multiarch-latest.json`; sha256 de bootstraps coincide con `.sha256`;
  script bootstrap archivado == `scripts/termux-nix-bootstrap`;
  `candidate-manifest.py verify --manifest ... --sig ... --pin ...` →
  `ok:true`, 10 fuentes, main `faec40c8…`/`9967d7e2…`; `curl` Pages snapshot
  x86/aarch64 y agregador coinciden; HTTP 200/206 en Pages/Release. Sin
  rebuild ni descarga de bootstraps.
- **Suite focalizada local:** `python3 -m unittest tests.test_download_policy
  tests.test_cache_reachability tests.test_retention_audit
  tests.test_remote_flake tests.test_native_ux -q` → **67 tests OK**
  (suite completa previa en `c94def6`: RC=0; lint `51537772578` success).
- **UX M20/M21:** evidencia existente cotejada: rc3 declarativo AVD/MicroVM
  (`nix flake init/new`, `nix develop/run/shell`, env, rollback, GC),
  M20 `uxmigration` `50466827062` (`doctor`/`reconcile`, alternatives
  reparadas, config/HOME/modos preservados, Vim), m19 `full` `50247576991`
  (`nix profile remove/rollback`, conffile), tests locales verdes. Huecos
  honestos: matriz completa M15 de 10 plantillas sin relanzar en rc3
  (histórica m19 + rc3 cxx/python/S2 P1 verdes); `pkg search` y
  `nix profile remove` sin línea rc3 propia; fixtures benchmark omitidos.
- **Regresiones históricas:** no hay evidencia en repo de incidente
  `pacman -Syu` openssl/coreutils (Pacman nunca se ejecutó en dispositivo;
  `sync=false`/`usable_on_device=false`); `wireshark-qt` independiente
  (26 deps directas sin openssl/coreutils; importación metadata OK,
  build/instalación BLOQUEADO); `known_bad` openssl 1:3.5.2 aarch64 es TUR
  APT. Motor de activación/rollback revisado: `os.replace` atómico en helper
  Python, journal write-ahead, backups `cp -a`/`mv`, colisiones
  fail/keep/replace, rutas protegidas, materialización reversible; sin
  defecto probado de permisos/propiedad (integración Pacman real no probada,
  B6). `pkg_install_legacy` sin rollback explícito queda POST-RELEASE.
- **Hallazgo nuevo POST-RELEASE:** `repo-sync` programado `51324933075`
  (`event=schedule`, 2026-12-23T11:49:35Z, commit `1d0752d`) **failure** en
  job `plan` del gate `tur-on-device`: `termux-tur: paquete
  'libllvm-classic-flang' broken: dependencia ausente en repos permitidos`.
  Causa: `--partial` en `scripts/repo-pilot.py` solo aísla broken/cierre
  inverso de la fuente objetivo, no de fuentes cruzadas (`repo_deps` en
  `termux-tur`); script sin cambios hasta `c94def6`, riesgo persiste en el
  próximo schedule. No se relanzó; no afecta bytes rc3 ni instalación.
- **Eficiencia (timestamps reales):** M22 total 2026-12-22T04:25:29Z →
  2026-12-24T07:44:13Z = **51h18m44s**; cierre RC3 2026-12-23T13:35:57Z →
  2026-12-24T07:44:13Z = **18h08m16s** (desde primer push `625e600`
  17:51:24Z = 13h52m49s). Fases RC3: implementación+auditoría 4h15m27s,
  publicación 49m07s, gates 12h53m13s, docs/lint final 10m12s. P0 MicroVM
  intentos 2h59m26s (FAIL7 `--pty`), 2h09m42s (FAIL3 rootfs 3072MB),
  3h46m26s (FAIL1 `gencat` PTY), 3h38m37s (PASS97) = **12h34m11s**, con
  **8h55m34s** en 3 fallos de prerrequisitos de harness; turnarounds de fix
  ~8/2/9 min. Declarativo `51409492938` falló 81m por `flake.nix` rc2; retry
  77m solapado con P0. Límite API por `gh run watch` masivo ~19:20 UTC.
- **Limitaciones honestas:** B6 físico no validado rc3; B22 16 KiB NO
  VERIFICADO; Pacman `wireshark-qt` BLOQUEADO; B13/B14 sin hosting
  propio/GC física; B2 sandbox off; canal Pages `snapshot.json` es rolling
  (sirve rc3 mientras release estable sigue M21, validado por migración
  `51409466724`; no es promoción de tag).
- **Documentos:** nuevo `docs/M22-RELEASE-READINESS-AUDIT.md`; punteros en
  `README.md`, `HANDOFF.md`, `BLOCKERS.md`, `docs/M22-RC3-REPORT.md`,
  `docs/evidence/m22/README.md`. Sin cambios de código ni de artefactos
  inmutables; `releases/latest` sigue `v0.3.0-m21`. Commit `45f9b7f`;
  lint `51547014764` success (5m31s).
- **Siguiente:** solo con autorización explícita, promover `v0.4.0-m22` con
  bytes rc3 verificados; POST-RELEASE: corregir `--partial` cross-source en
  `repo-pilot.py` con test/fixture, hardening menor, reconectar B6, 16 KiB,
  Pacman slice, hosting NAR.

### Sesión 43 — promoción estable `v0.4.0-m22` (2026-12-24 08:58–09:10 UTC)

- **Autorización:** explícita del autor para promover `v0.4.0-m22-rc3` a
  estable `v0.4.0-m22` dentro del alcance 4 KiB, sin rebuild ni cambios de
  código de producto.
- **Fix de tooling de promoción:** `promote-release.yml` comparaba
  `target_commitish` del release origen, que en rc3 es `"main"` (aunque el
  tag `v0.4.0-m22-rc3` apunta a `78403d953b1a...`); se corrigió en `198eecd`
  para resolver el commit del tag origen y verificar también el commit del
  tag destino.
- **Intento 1 `51550795899`:** falló en `gh release create` con
  `HTTP 403: Resource not accessible by integration` al crear releases con
  `GITHUB_TOKEN`. Validación de origen, descarga y verificación de assets OK.
  Diagnóstico y solución prevista por el propio workflow: crear release
  destino vacío con el token de usuario (`gh release create v0.4.0-m22
  --target 78403d953b1a... --latest=true --notes-file
  docs/releases/v0.4.0-m22.md`, publicado 2026-12-24T09:00:31Z) y reintentar.
- **Intento 2 `51550949781`:** **success** en 17 s: 11 assets copiados byte a
  byte desde rc3, verificados nombres/tamaños/digests y publicados;
  `releases/latest=v0.4.0-m22`, `isPrerelease=false`, `draft=false`,
  `target_commitish=78403d953b1a20b06ea525e30a0d3341fcde69b3`; tag
  `v0.4.0-m22` en `78403d9`; `v0.4.0-m22-rc3` sigue prerelease y
  `v0.3.0-m21` intacta.
- **Verificación ligera local:** API compara 11 assets estables vs rc3
  (nombres/tamaños/digests idénticos, digest sha256 presente en todos);
  descarga de `.json`, `.json.sig`, `.sha256`, claves y bootstrap script
  estables: firmas Ed25519 x86_64/aarch64
  `Signature Verified Successfully`; `sha256` estables
  `e4ac1178…6de`/`43e5c4f8…33`; script bootstrap y claves coinciden con
  repo; URLs de bootstrap/manifiesto HTTP 206.
- **Metadata estable nueva:** `pins/termux-nix-v0.4.0-m22.json` generado con
  `gen-remote-flake.py pin --aggregator-file
  docs/evidence/m22/final/rc3-snapshot/termux-multiarch-latest.json` (pin
  `termux-nix-v0.4.0-m22`, created 2026-12-24T09:00:31Z, expires 2027-12-24,
  snapshots `faec40c8…`/`9967d7e2…`, agregador `2ddc4c83…`) y validado con
  `remote_flake_lib.load_pins`; `candidate-v0.4.0-m22-rc3.json`
  (`not_stable=true`) no se reutiliza como metadata estable.
- **Notas/sitio:** nuevo `docs/releases/v0.4.0-m22.md` (instalación,
  actualización, rollback, smoke físico y límites); `scripts/site-data.py
  --out site/data.json` genera release `v0.4.0-m22`, `previous_release
  v0.3.0-m21`, bootstraps/sha/sizes estables y pin; `site/index.html`
  actualizado (M22 estable incluye `termux-nix env`, sin texto de candidato).
  Evidencia `docs/evidence/m22/final/stable-v0.4.0-m22.json`.
- **Documentación:** README/HANDOFF/REPORT/BLOCKERS/COMPATIBILITY/ROADMAP/
  M22-RC3-REPORT/audit/evidence README actualizados al estado estable;
  límites B6 (teléfono no validado M22), B22 16 KiB NO VERIFICADO, Pacman
  `wireshark-qt` BLOQUEADO, B13/B14 y B2 sin cambios.
- **Lecciones:** sección de prerrequisitos/retries/monitorización añadida a
  `AGENTS.md` a partir del informe de eficiencia M22.
- **Cierre:** pin+docs+site committed and pushed (`e6244aa`); Pages
  `51551409346` **success** publica `data.json` con release `v0.4.0-m22`,
  `previous_release=v0.3.0-m21` y URLs/hashes estables; lint `51551409197`
  **success**; `releases/latest=v0.4.0-m22`; rc3 sigue prerelease con 11
  assets y M21 intacta; árbol limpio.

### Sprint M22 (sesión 32, 2026-12-24): Neovim/OpenSSL, activación incremental, gate y P2

- **Objetivo**: corregir regresión Neovim/Vim, mapear app OpenSSL a `openssl-tool`, optimizar activación/journal incremental, cubrir P2 (`pkg ins`, rutas protegidas, zstd, alias LLVM), añadir gate ligero y validar en dispositivo sin rebuild de paquetes.
- **Implementación**:
  - `e543afc`: `scripts/gen-flake.py` con `REPAIR_REQUIREMENTS`, `APP_OVERRIDES`, `appOverrides` en catálogo y wrapper/repair genérico; nuevo `nix/termuxpkgs/repair-runtime.sh`; `scripts/build-candidate-flake.py` y tests.
  - `6440f52`: `scripts/compat-gate.py`, `tests/test_compat_gate.py`, `scripts/device-candidate-install.sh`, `scripts/device-validate-candidate.fish`, `bash -n` en lint.
  - `dba1153`: alias `pkg ins` y `--protect "$PREFIX/etc/nix"` en `scripts/termux-nix`; `tests/test_pkg_frontend.py`, `tests/test_p2_compat.py`.
  - `9a6b8eb`: delta incremental canónico y journal mínimo en `scripts/termux-nix-activate`; `tests/test_activation.py`, `tests/test_activation_perf.py` (15k).
- **Comandos y resultados**:
  - `python3 -m unittest tests.test_gen_flake tests.test_native_ux tests.test_repair_package tests.test_pkg_frontend tests.test_p2_compat tests.test_compat_gate tests.test_build_candidate_flake -q` → `Ran 84 tests ... OK` (14.06s).
  - `python3 -m unittest tests.test_activation tests.test_activation_perf -q` → `Ran 115 tests ... OK` (217.53s; log `/tmp/opencode/activation-tests.log`).
  - Sintaxis: `py_compile`, `bash -n`, `fish -n`, `git diff --check` OK.
- **Benchmark sintético 15k** (motor viejo HEAD vs nuevo): delta add `5.74s` + 15.000 relinks + compact → `1.81s`, 0 links tocados, +2 líneas journal; no-op canónico `4.05s` → `0.57s`. Limitación: primer delta sobre instalación vieja paga una vez `maint_migrate_legacy` (~32s en 15k).
- **Validación dispositivo (previa a cambios finales de repair-runtime/activación)**: SM-G781U `ANON-DEVICE-01`, flake candidato `$HOME/tn-candidate-flake`: Neovim v0.13.0/LuaJIT ok (`--version`, clean env, `nix run`, `nix shell`), Lua 5.1+LPeg, parsers tree-sitter C/Lua parse real (`translation_unit`/`chunk`), Vim edición `vim-ok`, OpenSSL 4.1.1 + SHA-256 `abc` correcto. Evidencia/logs en conversación/dispositivo; no copiados al repo.
- **Fallos/causas raíz**: Neovim wrapper upstream apuntaba a `$PREFIX/lib/libluajit.so` y `$PREFIX/libexec/nvim/nvim`, faltaba `libc++` en cierre y parsers/Lua no descubiertos; solucionado con wrapper autocontenido desde base. OpenSSL CLI vive en `openssl-tool`; corregido override de app sin tocar paquete biblioteca. Activación relinkaba miles de enlaces de generación antiguos equivalentes y compactaba journal en cada delta; corregido por identidad real de fichero y delta mínimo.
- **Limitaciones**: teléfono desconectado al cierre (`adb devices` vacío): pendiente validación física de activación candidata y gate en dispositivo con `scripts/device-validate-candidate.fish` (restaura instalación estable). zstd warning aceptado (Nix libarchive sin libzstd, fallback externo; requiere rebuild de Nix). Alias LLVM base sin colgantes en `$PREFIX/bin`; no se cambió nada. Candidato no promovido a estable; `v0.4.0-m22` intacto.
- **Siguiente**: cuando vuelva el dispositivo, ejecutar instalación/validación candidata y `compat-gate.py`; registrar tiempos/journal y restaurar; después decidir promoción solo con autorización.

### Sprint M22 continuación (2026-12-25): validación física final y fix de re-activación

- **Objetivo**: retomar validación física tras reconexión del teléfono, verificar restauración tras desconexión previa, medir activación candidata sin artefactos y corregir la doble activación observada.
- **Commits**: `187aa33` filtro `builtins.pathExists` en dirs de cierre; `8efb664` `stale_store_links_exist` con equivalencia real (Python + fallback Bash) y test en `tests/test_pkg_frontend.py`; `09e6c87` smoke seguro `pkg ins` sin argumentos en `scripts/device-validate-candidate.fish`.
- **Causa raíz de la doble activación**: en el staging candidato `sync_own_tools` restaura el motor estable tras cada cambio de perfil; si `engine_sha` cambia y `stale_store_links_exist` veía enlaces legacy a la generación anterior como texto distinto, re-activaba con el motor viejo (147 s/86 s y compactación 30k→15k). Comparar por fichero real evita ese falso positivo.
- **Validación física** (`ANON-DEVICE-01`, flake candidato, backup `termux-nix-candidate-backup-20261225T062441Z`, logs `$HOME/termux-nix-validation-20261225T062449Z`):
  - `RESULT: OK`: editores Neovim/Vim, OpenSSL, `pkg_ins_alias` rc=1 sin tocar perfil, perfil independiente add/list/remove/rollback, `main_remove_hello`, `main_rollback_hello`, `main_noop`, proyecto C existente, `profile_restored`, `candidate_restored`.
  - `main_remove_hello` 66.446 s rc=0 (antes 147.760 s); `main_rollback_hello` 33.717 s rc=0 (antes 86.851 s); `main_noop` 5.118 s rc=0 (estable previo 30–45 s). Journal 15.770 → 15.785 (+15 remove) → 15.800 (+15 rollback) → 15.800 (0 noop); 5.135.441 bytes. Una sola activación por operación, sin `re-activando`.
  - Medición aislada hook+motor candidato: `nix profile remove` 97.632 s, `nix profile rollback` 30.254 s, motor remove 37.931 s (plan 13.927/delta_scan 13.963/unlink 1.853/link 17.669/compact 1.659), motor rollback 29.220 s, no-op 4.982 s.
  - Gate previo en dispositivo: `compat-gate: OK (5 checks)` con outputs repair nuevos; fallo anterior del output neovim sin `$out/lib` corregido en `187aa33`/`repair-runtime.sh`.
  - Estado final: `activation.current == profile` = `4f8235pvz8x5zvjvbxxy6iwsx82lm31n-profile`, 157 elementos con `hello`, motor estable `a4caf51a…` restaurado, sin procesos colgantes.
- **Pruebas locales**: `python3 -m unittest tests.test_native_ux tests.test_pkg_frontend tests.test_p2_compat tests.test_compat_gate -q` → **49 OK** (18.54 s); `bash -n scripts/termux-nix`, `fish -n scripts/device-validate-candidate.fish`, `git diff --check` OK. Suite completa de activación 115 OK y repair/gate/build 84 OK ejecutadas antes de `8efb664`; motor `termux-nix-activate` no cambió después.
- **Limitaciones**: staging candidato no reconstruye payload del store, así que `sync_own_tools` revierte scripts y el script de dispositivo re-sincroniza antes de cada `pkg`; un release debe llevar scripts nuevos en el payload. Escaneo de ~15k ficheros en dispositivo sigue ~14 s por fase (plan/delta_scan) y ~18 s link; no-op ~5 s. zstd/LLVM sin rebuild. Candidato no promovido; `v0.4.0-m22` y `pins/` intactos.

### Sprint 2 (sesión 44, 2026-12-25): payload único permanente, rendimiento y gate

- **Objetivo**: integrar de forma permanente el payload reparado en el producto real, optimizar activación 15k sin romper rollback/protección, ampliar gate y validar en teléfono; sin reconstruir Nix/LLVM/Neovim/OpenSSL/bootstrap/catálogo ni tocar estable.
- **Commits de código**: `3b11542` (`scripts/tools-payload.py` fuente única; bootstrap y candidato lo consumen; candidato instala store path real con `pkg install` y restaura con flake+`pkg rollback`); `b921fd8` (`pkg_install_modern` limpia generación intermedia `remove+add` + `PayloadIntegrationTests` sobre fake pkg/S1/sync/rollback); `e495eb2` (gate de editores, apps, activación y packaging); `942f3e5` (caché de rutas/destinos y readlink directo en `termux-nix-activate`, no-op sin sondeo Python extra, `rollback-simple` Python con fallback completo). Bloque documental y evidencia `docs/evidence/m22/sprint2-2026-12-25.md` en el commit siguiente.
- **Fallos/causas raíz**: (1) el candidato anterior solo copiaba scripts fuera del perfil, por lo que `sync_own_tools` revertía al payload viejo; resuelto con store path real instalado por `pkg install`. (2) Un install con reemplazo S1 dejaba generación intermedia y `rollback` volvía a un perfil vacío; resuelto limpiando la generación intermedia. (3) El fixture local destapó ambos antes del teléfono.
- **Rendimiento local 15k** (`tests.test_activation_perf`, 2+ ejecuciones): no-op legacy 0.409→0.292 s, delta add 1.683→1.066 s, delta remove 1.690→1.053 s, rollback 3.695→0.311 s, no-op canónico 0.410→0.294 s. Delta add +200 B journal (`symlink`), remove +199 B (`unlink`), no-op 0 B y no reescribe las ~15k filas `present`; rollback borra el journal. Syscalls no-op 45.005 `readlink`/228 `newfstatat`/3 `execve`; delta add 105.026/2.722; RSS hijo ~50 MB.
- **Pruebas locales**: `python3 -m unittest tests.test_activation -q` → 114 OK (219.8 s); `tests.test_activation_perf` 1 OK; `tests.test_compat_gate` 9 OK; `tests.test_m13_profile` 46 OK; `tests.test_tools_payload tests.test_pkg_frontend tests.test_native_ux tests.test_p2_compat tests.test_build_candidate_flake tests.test_android_update_flow` 62 OK; `bash -n`, `fish -n`, `py_compile`, `git diff --check` OK.
- **Dispositivo físico** (SM-G781U `ANON-DEVICE-01`, backup `termux-nix-candidate-backup-20261225T071632Z`, logs completos `$HOME/termux-nix-validation-20261225T071853Z`, resumen `$HOME/tn-sprint-validation-4.out`): instalación candidata real exit 0 con payload `1qrncmia…-termux-nix-803.78403d953b1a.candidate.20261225T071632Z`; `fish device-validate-candidate.fish` exit 0 `RESULT: OK`: Neovim run/shell/functional/develop, Vim edit, OpenSSL 4.1.1+SHA-256, `pkg_ins_alias` rc=1, perfil independiente, `own_tools_payload`, `profile_restored`, `existing_c_project`, `candidate_restored`. Principal: remove **9.610 s** rc=0, rollback **5.797 s** rc=0, no-op **644 ms** rc=0 (antes 66.446/33.717 s y 5.118 s); journal 15.722→15.737→15.752→15.752 (+15/+15/0), 5.121.989→5.124.604→5.127.311 B. Gate en dispositivo con catálogo del flake candidato y scripts nuevos: `compat-gate: OK (6 checks)` exit 0. Final: `activation.current == profile == 4f8235pvz8x5zvjvbxxy6iwsx82lm31n-profile`, 157 elementos con `hello`, motor estable `a4caf51a…`.
- **Limitaciones**: objetivos <2 s remove/rollback y <500 ms no-op no alcanzados en dispositivo (9.6 s/5.8 s/644 ms); queda el coste de ~45k–105k `readlink` para resolver ~15k entradas. Warning zstd (libarchive sin libzstd) y aliases LLVM colgantes de generación temporal siguen aceptados sin rebuild. No se tocó `v0.4.0-m22`, `pins/` ni se promovió candidato.
- **Siguiente**: optimizar resolución masiva de enlaces (índice/cache persistente o poda de equivalentes) si se quiere acercar a los objetivos, sin debilitar rollback; luego validar y, solo con autorización, promover.

### Sprint 3 (sesión 45, 2026-12-25): activación proporcional al delta

- **Objetivo**: escalar la activación con el delta real de paquetes en lugar de resolver ~15.000 enlaces sin cambios, manteniendo rollback, recuperación, seguridad y datos del usuario.
- **Commits de código**: `36703a9` (motor `scripts/termux-nix-activate`: caché derivada `activate-cache` con `meta.json`+`index.bin` no autoritativa, validación de generación/journal/manifiesto/firmas lstat de directorios/índice/`protected_sig`, `try_cache_noop`, `_fast_delta_plan` por `manifest.json`, sidecars incrementales, `.unsafe` ante cambios externos, invalidación en rollback/fallo, rollback Python con fallback Bash; `tests/test_activation_cache.py` 11 pruebas y `tests/test_activation_rollback_safety.py` 13 pruebas) y `5c90e2e` (gate `activation_selftest` con no-op cacheado, caché ausente/corrupta/obsoleta, delta, rollback pequeño y multi-generación, fault + recuperación, ruta protegida y enlace externo aislado; `tests/test_compat_gate.py` añade prueba de detección). Evidencia en `docs/evidence/m22/sprint3-2026-12-25.md`.
- **Fallos/causas raíz**: (1) la recuperación de un delta interrumpido no registraba retiradas ya consumadas y dejaba la caché insegura; se registra `unlink` en ambos backends. (2) El primer delta sobre un journal de 15k rutas pagaba ~30 s en `maint_migrate_legacy` por un `readlink -f` por línea; ahora resuelve un solo paquete por journal. (3) El gate y la política documentada de `present` para enlaces nuevos tras SIGKILL se alinearon separando recuperación de rollback multi-generación.
- **Pruebas locales** (`TMPDIR=/var/tmp`, `/tmp` tmpfs sin cuota): `tests.test_activation tests.test_activation_perf tests.test_activation_rollback_safety tests.test_activation_cache tests.test_compat_gate` → **149 OK** (289.3 s); `tests.test_m13_profile tests.test_tools_payload tests.test_pkg_frontend tests.test_native_ux tests.test_p2_compat tests.test_build_candidate_flake tests.test_android_update_flow` → **108 OK** (53.0 s); `bash -n`, `py_compile`, `git diff --check` OK.
- **Rendimiento local sintético 15k** (prefijo con `manifest.json` real en `/var/tmp` overlay, no comparable con tmpfs/dispositivo): fresca A 3.920 s pared/3.774 s total; no-op cacheado 0.053 s (`noop_check` 0.039 s); delta add 2.975 s pared/1.834 s total (incluye marcador de migración M21); no-op B 0.051 s; delta remove 1.851 s/1.528 s (plan/delta_scan 0.465, unlink 0.105, link 0.315, compact 0.081); rollback 0.809 s, sin journal ni `activate-cache/meta.json` residual.
- **Limitaciones**: sin validación en dispositivo físico en esta sesión (`adb devices` vacío; SM-G781U desconectado a propósito); los objetivos <500 ms no-op y <2 s remove/rollback solo tienen cota local sintética, falta medir en teléfono y restaurar estado. Los enlaces nuevos creados antes de un SIGKILL en `after-link` se conservan en rollback como preexistentes (política documentada); se preservan cambios externos del usuario. No se tocó `v0.4.0-m22`, `pins/` ni se promovió candidato; sin rebuild de artefactos.
- **Siguiente**: al reconectar el teléfono, validación física mínima y agrupada (un no-op, add/remove, rollback, enlace externo si hace falta) con logs en disco y restauración; registrar tiempos reales. Después, solo con autorización explícita, evaluar promoción.

### Sprint 4 (sesión 46, 2026-12-25): la caché derivada no compromete corrección

- **Objetivo**: demostrar independientemente que la caché `activate-cache` de Sprint 3 nunca compromete corrección, rollback, recuperación de crash ni upgrades; no es campaña de rendimiento. Sin tocar `v0.4.0-m22`, `pins/` ni reconstruir Nix/LLVM/Neovim/OpenSSL/bootstrap/catálogo.
- **Commits de código**: `95348cd` (motor `scripts/termux-nix-activate` y `scripts/termux-nix`: validación completa de índice/sha/count/dirs/firmas en `_validate_cache`/`try_cache_noop`, lock `$ACT_STATE_DIR/activate.lock` con `flock -w` y timeout `TERMUX_NIX_ACTIVATE_LOCK_TIMEOUT`, `early_noop_attempt` exige `maintenance.migrated` y sin filas pendientes, activación fresca marca `maintenance.migrated`, parseo TSV de `maintenance-pending.tsv` preserva versión vacía, recuperación `conffile-replaced` en crash antes de anexar delta, `maint_migrate_legacy` usa `manifest.json` una vez por generación, `sync_own_tools` elige versión más reciente; tests nuevos `tests/test_activation_fault_recovery.py` 9, `tests/test_activation_lifecycle.py` 11, `tests/test_activation_cache_integrity.py` 4 y ajustes en `tests/test_activation.py`) y `2682317` (gate `activation_selftest` añade migración M21, rollback interrumpido, lock y chequeo `sync_own_tools`; `tests/test_compat_gate.py` ajustado).
- **Fallos/causas raíz**: (1) `maintenance-pending.tsv` se leía con `IFS=$TAB read` y los tabs consecutivos colapsaban la versión vacía, desplazando el sha y descartando el reintento; resuelto con `maint_split6`. (2) la activación fresca no marcaba `maintenance.migrated`, haciendo que el primer delta pagara la migración legacy; ahora la marca. (3) metadata con `dirs` omitidos/índice truncado podían suprimir reparación; validación cerrada. (4) fixture de `test_engine_survives_replacing_its_own_tools` no incluía `flock` y la prueba de paridad legacy no tenía marcador migrado; actualizados para la nueva semántica. (5) gate aislaba mal rollback interrumpido tras un enlace externo; reubicado en estado limpio.
- **Auditoría**: sin GC-root de caché; rollback no consulta caché y la invalida antes de mutar; corrupción JSON/OSError cae al camino completo; firmas de directorios no detectan cambios in-place de contenido (semántica equivalente al early-noop de conffiles); amenaza de mismo usuario forjando JSON fuera de modelo.
- **Pruebas locales** (`TMPDIR=/var/tmp`, `/tmp` tmpfs sin cuota): focalizadas Sprint 4 (`test_activation_cache_integrity`, `fault_recovery`, `lifecycle`, `cache`, `rollback_safety`) → **49 OK**; suite principal + gate + empaquetado (15 módulos) → **282 OK** (log `/var/tmp/sprint4_full_tests.log`); `bash -n`, `fish -n scripts/device-sprint4-check.fish`, `py_compile tests/*.py scripts/compat-gate.py`, `git diff --check` OK.
- **Benchmark sintético separado 15k** (overlay `/var/tmp`, no comparable con tmpfs/Android físico; crudo `docs/evidence/m22/sprint4-bench-2026-12-25.json`): fresco A 4.492 s pared/4.336 s total; no-op hit 0.116/0.102 (`noop_check` 0.102); delta B add caliente 1.826/1.585; no-op B 0.116/0.097; delta C remove 1.796/1.641; fallback reconciliación sin caché 1.061/0.342; rollback 0.826 (journal 0, enlaces 0). Legacy M21: migración fría+caché ausente 3.870/3.086 (delta_scan 1.932); no-op 0.115/0.098; delta add 1.899/1.736; delta remove 1.887/1.730; rollback 0.472 (conserva enlaces `present` legacy). Corregida la evidencia Sprint 3: `2.975 s / 1.834 s` eran pared/`timing: total` de un delta en estado Sprint 3, no dos operaciones.
- **Limitaciones**: SM-G781U `ANON-DEVICE-01` desconectado (`adb devices` vacío): sin validación física ni tiempos reales; preparado `scripts/device-sprint4-check.fish` y secuencia `adb push` en `docs/evidence/m22/sprint4-2026-12-25.md`, no ejecutado. Caché sin fsync (dos `os.replace`, falla cerrado); no se tocó `v0.4.0-m22`/`pins/` ni se promovió candidato.
- **Siguiente**: cuando reconecte el teléfono, ejecutar el script compacto (~5 min, sin resetear Termux ni borrar Store/datos) y registrar `RESULT: OK`, `perf.tsv` y preservación del perfil; después evaluar fsync/limpieza de temporales o pasar a rendimiento, solo con autorización explícita para promoción/artefactos.

### Sprint 5 (sesión 47, 2026-12-25/26): validación física de Sprint 3/4, fix de caché y restauración

- **Objetivo**: cualificar en hardware real la caché derivada `activate-cache` (corrección, rollback, recuperación de crash, upgrades) sin optimizar ni reconstruir; demostrar restauración con evidencia.
- **Identidad**: Samsung SM-G781U `ANON-DEVICE-01`, Android 13 (SDK 33), `arm64-v8a`, `com.termux 0.119.0-beta.3` (1022), prefijo `/data/data/com.termux/files/usr`; `nix 2.36.0`; base Git `origin/main` = `7019039` (docs Sprint 4).
- **Estado inicial**: perfil `default -> default-9-link -> …/4f8235pvz8x5zvjvbxxy6iwsx82lm31n-profile` (157 elementos, `profile_json_sha` `34990197…`); journal 15.722 líneas, sha `1142600a…`; `maintenance.migrated` presente, `maintenance-pending.tsv` solo cabecera; sin `activate-cache`; `activate.lock` libre; motor estable `a4caf51a…`, `pkg` `a1e8a720…`.
- **Fallo real y causa raíz**: primera ejecución de `scripts/device-sprint4-check.fish` (logs `$HOME/termux-nix-sprint4-20261226T051452Z`): 8/8 escenarios sintéticos PASS, pero `real_first_or_migration`, `real_noop_hit`, `real_corrupt_index_reconcile` FAIL; el motor tomaba `early_noop` (rc=2) y `write_activation_cache` fallaba silenciosamente. Debug de `_build_cache_snapshot`: el perfil real enlaza directorios de paquete (`etc/termux -> generación -> store`, `etc/tls-3`, `glibc/var/krb5kdc` y derivados con conffiles anidados); `_cache_dir_dirs`/`cache_expected_dirs` sellaban rutas que atraviesan symlinks y `_dir_ok_no_symlink` las rechazaba (`snapshot None`). El script de validación era correcto.
- **Fix `83a0d9d`**: `scripts/termux-nix-activate` (helper y Python de `early_noop_attempt`) sella solo directorios reales del prefijo sin componentes symlink; el padre real sigue detectando reemplazos del enlace. Regresiones en `tests/test_activation_cache_integrity.py`: (1) directorio de paquete enlazado con conffiles anidados construye caché y se invalida al reemplazar el enlace; (2) interrupción entre los dos `os.replace` de `_publish_cache` (índice nuevo+meta viejo y meta nuevo+índice viejo, incluso con enlace ausente) se rechaza sin falso hit, journal/perfil intactos, reconstruye caché y rollback limpia. No había test explícito de esa frontera; sin defecto real que exija `fsync`, no se añadió.
- **Pruebas locales** (`TMPDIR=/var/tmp`): `tests.test_activation_cache_integrity tests.test_activation_cache tests.test_activation_lifecycle tests.test_activation_fault_recovery` → **38 OK** (64.928 s); `bash -n scripts/termux-nix-activate`, `git diff --check` OK. No se repitió la suite completa de 282 tests.
- **Ejecución física post-fix** (script sin modificar; logs `$HOME/termux-nix-sprint4-20261226T052208Z`; pared 2m22.909s): **RESULT: OK** (12/12 PASS). Pared ms: `fx_fresh_A` 10644 (`total` 8.933 s), `fx_noop_A` 1180 (`noop_check` 0.974), `fx_corrupt` 4305, `fx_absent` 4318, `fx_delta_B` 10038, `fx_delta_C` 10048, `fx_rollback_fault` 4756 (`rc=137`), `fx_rollback_resume` 6567, `real_migrate_cache` 29753 (`noop_check` 16.040 s; journal 15.722→15.722), `real_noop` 5306 (`noop_check` 5.089), `real_corrupt` 16120 (`noop_check` 3.803 + reconstrucción), `real_profile_unchanged` PASS.
- **Restauración comparada con `/var/tmp/sprint5-baseline.json`**: cadena de perfil, 157 elementos y `profile_json_sha` idénticos; journal 15.722 líneas y sha `1142600a…` idéntico; `activation.current`, `maintenance.migrated`, `maintenance-pending.tsv` (0 filas), `maintenance.log.tsv` con hashes idénticos; protegidos (`bin/pkg`, `etc/nix/nix.conf`, `alternatives.tsv`) idénticos; **15.691 entradas del journal verificadas, 0 discrepancias** (14.439 `relink`, 4 `symlink`, 1.238 `maint-created`, 10 `conffile-new`, resto `dir`/`collision`/`altsnap`); caché válida (`noop_safe=true`, `count=14474`) sin `.tmp.*` ni `.termux-nix-tools.*`; `activate.lock` libre, sin procesos, sin transacción incompleta; motor estable `a4caf51a…`/`pkg` `a1e8a720…` sin cambios; `nix 2.36.0` y `nix profile list` operativos. Anomalía documentada: el conteo/sha amplio de symlinks del snapshot preliminar difiere (48.599→14.453; `links_sha` `e7a679f6…`→`9db29755…`); únicos directorios fuera de `nix` con mtime cambiado: `bin` (4 shims maint-compat) y `tmp` (efímero, vacío, excluido por el motor); la métrica amplia incluyó entradas no gestionadas y no se usa como prueba de restauración.
- **Limitaciones**: objetivos de referencia <500 ms no-op, <2 s remove/rollback no alcanzados en físico (5.306 s / 10.048 s / 6.567 s); no se optimizó. Fix no instalado en el store del dispositivo (validación con motor candidato en `~/tn-sprint5-src`, como Sprint 4); sin promoción de candidato; `pins/`, `v0.4.0-m22` y releases intactos. Evidencia en `docs/evidence/m22/sprint5-2026-12-25.md` y `.json`.
- **Siguiente**: si el usuario autoriza, llevar el fix al payload/release y evaluar optimización del escaneo del perfil real; no promover sin autorización.

### Sprint 6 (sesión 48, 2026-12-25/26): fix en payload de producción, instalado con pkg y ejecutado en dispositivo

- **Objetivo**: cerrar el hueco de Sprint 5 llevando el fix de directorios enlazados al payload que genera `scripts/tools-payload.py`, instalarlo por el ciclo normal (`pkg install`), ejecutar en el SM-G781U el motor realmente instalado en `$PREFIX/nix/bin/termux-nix-activate` y verificar restauración contra línea base.
- **Cambios de host (commit `3e7d520`)**: `scripts/tools-payload.py` escribe `nix-support/payload-sha256` determinista (sha256+ruta ordenados, modo 0644, cubre `nix/bin/*`, `nix/etc/*`, `nix-support/termux-meta`, se excluye a sí mismo); tests nuevos en `tests/test_tools_payload.py` (manifiesto reproducible, hash del motor coincide con `scripts/termux-nix-activate` y fix presente; `sync_own_tools` prefiere `<base>.candidate.<ts>` sobre base en ambos órdenes y conserva el motor con fix); nuevo `scripts/device-sprint6-check.fish` (ejecuta solo el motor instalado, exige identidad con store candidato/manifiesto/fix y comprueba sha antes/después).
- **Pruebas locales** (`TMPDIR=/var/tmp`): `tests.test_tools_payload tests.test_activation_cache_integrity tests.test_activation_lifecycle tests.test_activation_fault_recovery tests.test_compat_gate` → **44 OK** (152.708 s); solo payload **7 OK** (1.057 s). `bash -n scripts/termux-nix-activate`, `py_compile scripts/tools-payload.py`, `fish -n scripts/device-sprint6-check.fish`, `git diff --check` OK.
- **Procedencia (cuatro capas)**: (1) fuente: commit `3e7d5202291da900bd5daf3a4050b130d3610797`, `scripts/termux-nix-activate` sha `35e0a1d3…`, fix `_dir_ok_no_symlink`=3 / `real_dir_no_symlink`=2; copia en `$HOME/tn-sprint6-src` idéntica nunca usada como motor. (2) Payload de producción: `tools-payload.py` (sha `7906b1e5…`) → `nix-store --add-fixed --recursive sha256` → `kpdls333…-termux-nix-803.78403d953b1a.candidate.20261226T054715Z`; manifiesto `b2c80673…` contiene `35e0a1d3…  nix/bin/termux-nix-activate`; meta versión candidata `aarch64`. (3) Instalado con `device-candidate-install.sh` por `pkg install` (pared 147 s): perfil `qn1d9w…-profile` (`default-15-link`), 157 elementos, elemento `termux-nix` = store candidato; `sync_own_tools` dejó el motor candidato en `$PREFIX/nix/bin` y lo conserva en llamada extra. (4) Ejecutado en dispositivo por `device-sprint6-check.fish` (sha `ef9daf6c…` repo/dispositivo) usando `$PREFIX/nix/bin/termux-nix-activate` sha `35e0a1d3…`; sha sin cambios tras las pruebas.
- **Ejecución física** (logs `$HOME/termux-nix-sprint6-20261226T055018Z`; pared 154 s): **RESULT: OK, 19/19 PASS**. Fixture con directorio enlazado y conffiles anidados: fresco 11121 ms (`total` 8.660 s), no-op 1242 ms (1.022 s), índice corrupto 5098 ms, caché ausente 5207 ms, delta add/remove 11128/10892 ms, fault `before-rollback` rc=137 5965 ms, reanudación 7670 ms. Perfil real (5 symlinks de paquete: `etc/termux`, `etc/tls-3`, `etc/apt`, `etc/fish`, `glibc/var/krb5kdc`): primera caché 31835 ms (`noop_check` 16.189 s, journal 15722→15722), no-op 5411 ms (5.108 s), índice corrupto 16388 ms, caché ausente 16196 ms; `dirs` solo reales sin rutas a través de symlink; `profile-before/after.json` idénticos (sha `92092057…`) y journal `f3a49076…` sin cambios durante pruebas reales.
- **Restauración**: `device-candidate-install.sh --restore $HOME/termux-nix-candidate-backup-20261226T054715Z` (pared 238 s, rc=0) devolvió perfil `4f8235…`, motor `a4caf51a…`, manager `d7872c68…`, flake `140023b1…`, marcadores previos; el rollback reescribió filas `relink` del journal (`61b43952…` intermedio) y se restauraron byte a byte journal (`1142600a…`, 15.722 líneas) y caché (`98f47e67…`/`425d95bf…`) desde copias previas verificadas. Comparación programática final vs `/var/tmp/sprint6-baseline.json`: iguales perfil/157 elementos/`profile_json_sha` `34990197…`/elemento `mf59r4…`, ficheros de estado, caché, motor/manager/`pkg`, flake, protegidos, lock libre y marcadores; únicas diferencias: nuevo store path candidato `kpdls333…` residual en Store (no se borró) y sha del script transferido corregido a `ef9daf6c…`. Journal gestionado: 15.691 entradas, 0 discrepancias; 0 procesos, `nix 2.36.0` operativo, caché válida.
- **Limitaciones**: tiempos observados (no bloqueantes): real_first_cache 31.8 s, no-op 5.4 s, corrupto 16.4 s, ausente 16.2 s; no se optimizó. La transferencia inicial del script por `tx` se truncó y se reenvió en base64 verificando sha antes de validar. `pins/`, `v0.4.0-m22` y releases intactos; candidato NO promovido. Evidencia en `docs/evidence/m22/sprint6-2026-12-25.md` y `.json`.
- **Siguiente**: solo con autorización explícita, evaluar promoción/release del payload y optimización del escaneo del perfil real; no tocar estable, `pins/` ni releases sin pedirla.

### Sprint 7 (sesión 49, 2026-12-26): ciclo de actualización M21→M22, rollback y fallos deterministas

- **Objetivo**: cualificar en fixture aislado el ciclo completo M21 (`v0.3.0-m21`) → candidato M22 usando los scripts reales de producción (`device-candidate-install.sh`, `pkg install`, payload generado), migración de mantenimiento legacy, operación normal/idempotencia, rollback/`--restore` y fallos deterministas en las fronteras; sin tocar dispositivo, `pins/`, `v0.4.0-m22`, releases, ni reconstruir artefactos.
- **Commits de código**: `2f6fe56` (`scripts/device-candidate-install.sh`, `scripts/termux-nix`, `scripts/termux-nix-activate`, ajustes de tests de payload/ciclo/profile y nuevo `tests/test_m21_m22_upgrade.py`; `docs/TESTING-MATRIX.md` actualizado a 14 puntos). Este bloque documental/evidencia `docs/evidence/m22/sprint7-2026-12-26.md` y `.json` es el commit siguiente.
- **Cambios/causas raíz**: (1) Nix real falla al añadir otro store path con ficheros en conflicto (comprobado en perfil temporal aislado); el gestor M21 legacy no tiene plan S1/`plan_remove`, así que el instalador detecta ausencia de `s1_plan_run`, hace `pkg remove --force termux-nix` antes de `pkg install`, poda la generación intermedia y verifica el payload completo contra `payload-sha256`. (2) Tras instalar M22 con gestor M21, el motor M21 no migra mantenimiento ni reconstruye caché; el instalador ejecuta la activación M22 con el gestor/motor nuevos. (3) `sync_own_tools` valida manifiesto (falla cerrando; M21 sin manifiesto compatible) y elimina helpers obsoletos; `after_profile_change` falla cerrando ante payload inválido. (4) Nuevo punto de fallo `TERMUX_NIX_FAULT_AT=before-maint-migrate` para separar "antes de migración" de "durante migración". (5) `--restore` restaura también estado de activación/mantenimiento y `nix/etc` del backup.
- **Fixture y resultados**: `tests/test_m21_m22_upgrade.py` usa prefijo temporal, payload M21 real del tag (sin manifiesto), fake Nix/nix-store/pkg modelando conflicto real y hashing de store, perfil moderno, journal legacy, paquete legacy con conffile/postinst, ficheros de usuario/protegidos y scripts de producción adaptados solo en shebang. Verifica candidato seleccionado y presente en manifiesto/fuente, helpers M22 instalados, `maintenance.migrated`/log/postinst una vez/pendientes vacío, caché válida, preservación de usuario/protegidos/conffile `v1-user`, activación normal idempotente (journal byte a byte), segunda instalación vía S1 sin duplicados ni helper obsoleto, `pkg rollback` a generación M21 funcional y `--restore` exacto. Fallos probados: antes de payload (sin mutación), tras payload antes de migración (`before-maint-migrate`), durante migración (`before-maint-script`, fila pendiente reintentada una vez), durante activación (`after-unlink`) y tras activar antes de metadatos (`after-link`); todos recuperan con `termux-nix activate` conservando perfil/usuario/payload.
- **Pruebas locales** (`TMPDIR=/var/tmp`): `tests.test_m21_m22_upgrade -v` → **8 OK** (29.663 s); battery enfocada upgrade + payload + activation_lifecycle + fault_recovery + `PayloadIntegrationTests` → **37 OK** (74.139 s); `bash -n`, `py_compile`, `git diff --check` OK.
- **`kpdls333…` solo lectura**: en SM-G781U `ANON-DEVICE-01`, `default-15-link -> qn1d9w…-profile` contiene `kpdls333…` como elemento `termux-nix`; sin GC-root directo en `var/nix/gcroots`, pero los enlaces de generación del perfil son roots, así que no es huérfano obsoleto demostrado. No se borró ni se ejecutó GC.
- **Limitaciones**: dispositivo ADB conectado pero su estado vivo no es línea base M21 limpia (gestor/metadatos M22 estables y `maintenance.migrated` presentes); validación física del ciclo M21→M22 **pendiente**, no se alteró el perfil estable. Sprint 6 cubre validación física de payload/activación, no del upgrade M21→M22. Candidato no promovido; `pins/`, `v0.4.0-m22` y releases intactos.
- **Siguiente**: con autorización explícita, cualificar M21→M22 en dispositivo sobre línea base M21 aislada/segura y restaurar; después evaluar promoción/release; limpieza de `kpdls333…` solo por ciclo normal Nix.

### Sprint 8 (sesión 50, 2026-12-26): cualificación física M21→M22 — BLOQUEADA sin línea base M21 segura

- **Objetivo**: completar en Android físico el ciclo genuino M21→M22 (upgrade por ruta de producción, conflicto legacy, migración/activación, operación normal, rollback y restauración) sin sacrificar la instalación estable existente.
- **Estado Git**: HEAD y `origin/main` = `b335d2adb15d99a95e2f554ea75e198651d8c9fe` (Sprint 7 `2f6fe56` + `b335d2a` intactos). Sin cambios de código de producción; solo `docs/evidence/m22/sprint8-2026-12-26.{md,json}` y actualización de `HANDOFF.md`/`PROGRESS.md`. `pins/`, `v0.4.0-m22`, tags y releases intactos; candidato no promovido; sin rebuilds; no se repitieron la batería de 37 ni los 8 tests del fixture; no se tocó `kpdls333…` ni se ejecutó GC.
- **Resultado**: **BLOQUEADO** por ausencia de línea base M21 física segura. No se ejecutó upgrade, rollback ni restauración en el dispositivo; no se mutó el estado estable (solo inspección de solo lectura mediante `adb`/`tx`).
- **Dispositivo y entorno (solo lectura)**: SM-G781U `ANON-DEVICE-01`, Android 13 (SDK 33), `arm64-v8a`, `com.termux 0.119.0-beta.3` (`versionCode=1022`, `userId=10780`), Nix 2.36.0, prefijo `/data/data/com.termux/files/usr`. Usuarios Android 0 y 150 (Secure Folder); solo `com.termux` en usuario 0; `run-as` falla (`package not debuggable`); usuario 150 inaccesible para shell (`SecurityException`). La instalación estable es **M22**: perfil `default -> default-9-link -> 4f8235…-profile` (157 elementos), `termux-nix` `mf59r43…-termux-nix-803.78403d953b1a`, motor `a4caf51a…`, manager `d7872c68…` (`s1_plan_run`=3), `pkg` `a1e8a720…`, `maintenance.migrated` presente; Store solo con paths M22 (`mf59r43…`, `1qrncmia…` candidato, `kpdls333…` candidato), sin M21. `usr-n` es antiguo prefijo APT sin `nix/` (swap del bootstrap M22 `43e5c4f8…`). Almacenamiento al **97%**: 3.624.500 KiB libres; `du -sk`: `usr` 2.158.001 KiB, `usr-n` 180.268 KiB, `home` 400.790 KiB.
- **Procedencia M21 esperada (no instanciada)**: tag `v0.3.0-m21` → commit `d1d9f824ea4c56f2227a29b3d15458b072034f9e`; `bootstrap-aarch64.tar.gz` sha256 `d39274cfead2f6ebcd7bcb247138eb8a010945aa9bf5baa3dcf793c1ce9b6c12` (112.136.160 B); manifiesto `bootstrap-aarch64.tar.gz.json` sha256 `0c2af439…` y firma verificada OK con `keys/catalog-metadata.pub.pem`; `termux-nix` `671.d1d9f824ea4c` store `lj67bmpzxl26whxyp685i3cyzsgzzxqi-termux-nix-671.d1d9f824ea4c`, generación `7hhnsb48cr1n8hpwcnf2r8rjjrv6yvr7-user-environment`, Nix 2.36.0-3 `wg4apz…`, libblake3 1.8.9-1 `qd5q06…`; `store_dir` absoluto al prefijo vivo; M21 sin `nix-support/payload-sha256` (introducido en M22/Sprint 6).
- **Opciones P0 evaluadas**:
  - **A (sandbox Termux separado)**: no viable; no existe otro Termux accesible verificado; Secure Folder inaccesible; no se instalan APKs no verificados ni se altera identidad/datos.
  - **B (prefijo aislado reubicado)**: no viable; el `pkg` shim de producción hardcodea `PREFIX=/data/data/com.termux/files/usr` y `TN=$PREFIX/nix/bin/termux-nix`; el manifiesto firmado M21 y el perfil usan `store_dir`, generación y store paths absolutos; el bootstrap `prepare --dest` solo prepara el swap con `$PREFIX` (`check_links` rechaza enlaces al staging) y no tiene modo de prefijo reubicado; `termux-nix`, `termux-nix-reconcile.py`, `gen-flake.py`, `termux-nix-profile-hook` y `build-cache.sh` hardcodean el prefijo vivo; `device-candidate-install.sh` invoca `$PREFIX/bin/pkg`. No se puede demostrar aislamiento total de escrituras.
  - **C (backup/restauración completo del prefijo vivo)**: no autorizado/viable; la instalación viva ya es M22 y reemplazarla por M21 degradaría el estable solo para crear la línea base (prohibido); almacenamiento al 97% insuficiente/inseguro; restauración no demostrada independientemente y sin sandbox desechable donde probarla; el swap/rescue depende del bash del prefijo y del puente de Termux, y `run-as` no permite recuperación por ADB.
- **Criterios de aceptación**: ninguno físico completado; línea base M21 bloqueada y resto no ejecutado. Instalación estable intacta (solo lectura).
- **Evidencia**: `docs/evidence/m22/sprint8-2026-12-26.md` y `.json`. **Limitación exacta**: falta un entorno Android físico desechable con Termux verificado y espacio suficiente, o un procedimiento autorizado de backup/restauración con restauración demostrada independientemente y almacenamiento suficiente. No se reclama cualificación física; Sprint 7 sigue siendo evidencia host en fixture y Sprint 6 evidencia física de payload/activación.
- **Siguiente**: obtener/authorizar una de las condiciones anteriores antes de reintentar la línea base M21 y el ciclo físico M21→M22.

### Sprint 8 físico (sesión 51, 2026-12-26): M21→M22 cualificado en Android físico

- **Objetivo**: completar en Android físico el ciclo genuino M21→candidato M22 desde una línea base M21 limpia (autorizada a crear borrando Termux con `pm clear`), con verificación de artefactos, payload, migración, idempotencia, operación real de paquetes, rollback y `--restore`; preservar evidencia previa y el registro Sprint 8 bloqueado (`07314f5`), sin promover M22 ni tocar `pins/`, tags, releases o `v0.4.0-m22`.
- **Evidencia preservada**: copiados 96 ficheros (688 KiB) de diagnósticos del dispositivo a `docs/evidence/m22/sprint8-device-preserved/` antes del borrado (validaciones Sprint 4/5/6 y candidatas). Registro bloqueado `docs/evidence/m22/sprint8-2026-12-26.{md,json}` intacto. Nueva evidencia física: `docs/evidence/m22/sprint8-physical-2026-12-26.{md,json}` + directorio con logs/JSON `s8c-*`/`s8d-*`.
- **Fixes de producción**:
  - `scripts/termux-nix-maint-compat.py`: `ensure_prefix_dir` registra `materialized` en `activation.tsv` al convertir un symlink en directorio real.
  - `scripts/termux-nix-activate`: en misma generación `materialized` es no-op seguro (delta y caché); compactación conserva `materialized-diverted`; registros de enlace limpian backups obsoletos; reconciliación `materialized`→`materialized-diverted`→`relink` verificada en dispositivo (defecto real: `lib/python3.14` materializado por `__pycache__` re-generaba colisiones/caché no segura).
  - `scripts/device-candidate-install.sh`: respalda en `prefix-shims/` el estado exacto de `py3compile`, `py3clean`, `dpkg`, `dpkg-query`, `update-alternatives` y `.pre-termux-nix`; `--restore` los restituye o retira; fallback conservador para backups antiguos. Antes dejaba shims apuntando a un adaptador inexistente tras restaurar M21.
  - Tests nuevos/ajustados en `tests/test_activation.py`, `tests/test_maint_parity.py`, `tests/test_m21_m22_upgrade.py`.
- **Pruebas locales**: `TMPDIR=/var/tmp python3 -m unittest tests.test_m21_m22_upgrade tests.test_maint_parity tests.test_activation -v` → **136 tests OK** (293.704 s); `bash -n`, `py_compile`, `git diff --check` OK.
- **Procedencia y línea base**: SM-G781U `ANON-DEVICE-01`, Android 13 SDK 33, `arm64-v8a`, Termux oficial `0.119.0-beta.3` (1022), prefijo `/data/data/com.termux/files/usr`. Descargada release `v0.3.0-m21`; `bootstrap-aarch64.tar.gz` sha `d39274cf…`, manifiesto `0c2af439…` con firma verificada OK (`keys/catalog-metadata.pub.pem`). `pm clear com.termux` + reinstalación `openssl-tool python libsqlite` + bootstrap `prepare`/`install --swap --yes` rc=0. Línea base M21: `default-1-link -> 7hhnsb48…-user-environment` (109 elementos, `profile_json_sha256` `bba31da1…`), `termux-nix` `lj67bmpz…`, sin journal/caché/`maintenance.migrated`/`payload-sha256`; hashes M21 `b5ca4126…`/`b6df36f3…`, `pkg` `a1e8a720…`.
- **Ciclo físico (pasada final `s8c`/`s8d`)**:
  - Upgrade producción (`device-candidate-install.sh $HOME/tn-s8-final`) rc=0: backup `…20261226T075552Z`, payload candidato `nk50sd34…candidate.20261226T075552Z`, perfil `default-3-link -> xyqjfh…-profile`, manifiesto 12 entradas `e3f83701…`, `nix/bin` vivo coincide con fuente fijada (`a3c9c2f3…`/`b5abecfe…`/`060c257e…`); workaround legacy `pkg remove --force` + `pkg install` registrado; `maintenance.migrated` presente, postinst `python`/`termux-exec` `ok`, pendientes solo cabecera; cache `noop_safe=true`; `problems=[]`.
  - Journal 3805 líneas/sha `d3e7464a…`; reconciliación `materialized` + `materialized-diverted` + `relink`; dos activaciones consecutivas rc=0 con journal/perfil sin cambios.
  - `python3` (`ssl/ctypes/sqlite3`) y `pkg run python3` OK; `pkg rollback` rc=0 a perfil M21 `7hhnsb48…`, hashes M21 restaurados y `activate` M21 rc=0 (compactación 7597→3795).
  - `--restore` del backup `…075552Z` rc=0 con `shims del prefijo restaurados desde backup`; comparación contra línea base: igual salvo locks esperados y `lib/python3.14` canónico directo al mismo store real.
  - Segunda pasada `s8d` (backup `…075741Z`, candidato `mzs8x32i…candidate.20261226T075741Z`, manifiesto `6609215f…`, perfil `default-5-link`, `problems=[]`): `pkg install cowsay` rc=0 y salida correcta (perfil `default-6-link`); `pkg remove cowsay` rc=0 (`removed 1 packages, kept 111`), perfil `default-7-link`; dos activaciones posteriores rc=0 con journal 4817 líneas/sha `703d0cb0…` sin cambios; caché `noop_safe=true`.
  - Restauración final rc=0: perfil `default-1-link -> 7hhnsb48…` (109 elementos/`bba31da1…`), hashes M21, shims previos (`py3compile`/`py3clean` symlinks, `update-alternatives` real, sin `.pre-termux-nix`), sin journal/caché/`maintenance.migrated`/helper, `python3` M21 OK, ~5.2 GiB libres; `lib/python3.14` symlink directo al mismo `realpath` del store (equivalencia canónica, no byte-idéntico como texto).
- **Limitaciones**: candidato validado desde árbol de trabajo fijado, no release publicado; el teléfono queda restaurado a línea base M21 limpia (se sacrificó la instalación M22 estable anterior con autorización); quedan store paths candidatos y backups en `$HOME` sin GC/borrado manual; `pins/`, `v0.4.0-m22`, tags y releases intactos.
- **Siguiente**: solo con autorización explícita, evaluar promoción/release del candidato y limpieza ordenada por ciclo Nix; no tocar estable/pins/releases sin pedirla.

### Auditoría técnica final M22 (sesión 52, 2026-12-26): compactación, restore y fallos de pkg

- **Objetivo**: auditar el candidato M22 de Sprint 8 (`main` base `201bd6d`, árbol limpio) sobre `termux-nix-activate`, `termux-nix-maint-compat.py`, `device-candidate-install.sh`, payload/manifiestos, idempotencia de materializados, shims, caché y rollback/restore; corregir solo defectos reproducidos y añadir regresiones; no tocar teléfono físico, pins, tags, releases, estable M21, store paths ni backups.
- **Hallazgo 1 (alto, corregido)**: `compact_journal`/`mode_compact` conservaban solo la última entrada por path; en journal >5000 líneas una cadena `symlink`→`relink` perdía el `symlink` y `--rollback`/`deactivate` dejaba los enlaces restaurados a la generación anterior (2.600/2.600 huérfanos en la reproducción) en lugar de retirarlos; `replaced`+`relink` perdía el backup original. Corrección en `scripts/termux-nix-activate` (helper Python y fallback Bash): colapsar cadenas simples de enlaces conservando estado inicial y final, conservar `present` final si cambia source, mantener íntegros tipos complejos/colisiones. Tests nuevos `tests/test_activation.py`: `test_compact_journal_conserva_rollback_completo` (fast/slow), `test_compact_journal_replaced_relink_restaura_backup`.
- **Hallazgo 2 (alto, corregido)**: `--restore` no limpiaba ni restauraba el estado si el backup no tenía `state/` (prefijo sin `var/lib/termux-nix` al respaldar), dejando journal/caché/marcadores del candidato. `scripts/device-candidate-install.sh` crea siempre `backup/state` y `--restore` limpia/restaura el estado conservando locks vivos. Test `tests/test_m21_m22_upgrade.py`: `test_restore_limpia_estado_candidato_sin_state_previo`.
- **Hallazgo 3 (medio, corregido)**: el rollback automático ante fallo de `pkg remove`/`pkg install`/verificación solo restauraba perfil y flake, dejando estado parcial (`.termux-nix-tools.*`, `activation.tsv.delta.*`), `update-alternatives` shim del candidato y `.pre-termux-nix`. Se factorizan `restore_state_from_backup` y `restore_payload_files_from_backup` y `recover_after_failed_install` aplica perfil/flake/estado/shims/scripts como `--restore`. Tests: `test_fallo_en_pkg_restaura_estado_y_shims_automaticamente`, `test_restore_recupera_tras_fallo_de_instalacion`.
- **Otros puntos auditados sin defecto confirmado**: idempotencia de `lib/python3.14`/`__pycache__` (`materialized`), conservación de `materialized-diverted` y cabeceras repetidas al compactar, backup/restore de shims y fallback legacy, generación determinista de `payload-sha256` y verificación viva de payload, seguridad de caché derivada.
- **Pruebas locales**: `TMPDIR=/var/tmp python3 -m unittest tests.test_m21_m22_upgrade tests.test_maint_parity tests.test_activation tests.test_activation_rollback_safety tests.test_activation_cache tests.test_activation_cache_integrity tests.test_activation_fault_recovery tests.test_activation_lifecycle tests.test_tools_payload -v` → **200 tests OK** (428.630 s), `rc=0`. `tests.test_activation_perf -v` aislado → **1 test OK** (32.054 s); en la corrida combinada de 10 módulos hubo 200/201 OK y solo falló el umbral de tiempo `wall_noop=5.142s < 5.0s` por carga concurrente del host (load average ≈2). `bash -n`, `python3 -m py_compile` y `git diff --check` OK. Nota: `/tmp` (tmpfs con cuota) estaba lleno, se usó `TMPDIR=/var/tmp` y se limpiaron los temporales de la auditoría.
- **Hashes**: `scripts/termux-nix-activate` `352fcf64…` (antes `b5abecfe…`); `scripts/device-candidate-install.sh` `8238ef64…` (antes `09517ea9…`); `scripts/termux-nix` `a3c9c2f3…` y `scripts/termux-nix-maint-compat.py` `060c257e…` sin cambios. Payload temporal de verificación: `payload-sha256` `62574e51…` (no añadido al store).
- **Estado y límites**: evidencia Sprint 8 física intacta (hashes previos); `pins/`, `v0.4.0-m22`, tags, releases y M21 estable sin cambios; candidato no promovido; sin dispositivo físico, rebuilds, GC ni borrado de store/backups. Los dos scripts modificados requieren revalidación CI/AVD o física de sus hashes nuevos si la política de release la exige; recomendación: no listo para promoción automática, auditado para decisión separada de release tras esa validación. Evidencia: `docs/evidence/m22/audit-2026-12-26.md`.

### Cualificación final M22 (sesión 53, 2026-12-26): ciclo real completo M21→M22→rollback→restore en Android físico — PASS

- **Objetivo**: cerrar la brecha de cualificación ejecutando el ciclo real completo de producción con el árbol exacto de `ccf5ee5` (contenido en `bed489f`) y Nix real en SM-G781U `ANON-DEVICE-01`, sin promover M22 ni tocar `pins/`, tags/releases/M21 estable.
- **Commits y staging**: `HEAD == origin/main == bed489f344f800e89d22fdb13d1b59248305b4bc`; `bed489f` solo añade evidencia sobre `ccf5ee5`; hashes de producción idénticos (`termux-nix a3c9c2f3…`, `activate 352fcf64…`, `maint-compat 060c257e…`, `install c34c355a…`, `tools-payload 7906b1e5…`, `gen-flake 3703bb09…`, `build-candidate-flake eefb9bee…`). `git archive bed489f scripts nix keys` → sha `d9b7afb8…`; 230/230 hashes verificados en `$HOME/tn-final-src` (`STAGE_MANIFEST_OK`).
- **Procedencia M21**: release `v0.3.0-m21` (`d1d9f824…`); `bootstrap-aarch64.tar.gz` sha `d39274cf…`; manifiesto `0c2af439…` firma `4585434a…` verificada OK con `keys/catalog-metadata.pub.pem`; `termux-nix-bootstrap` `1056b161…`.
- **Línea base**: `pm clear com.termux` autorizado + `TermuxActivity` (puente `tx` vivo) + `pkg install openssl-tool python libsqlite`; `termux-nix-bootstrap prepare`/`install --swap --yes` rc=0. Base M21: `default-1-link -> 7hhnsb48…` (109 elementos, raw profile sha `bba31da1…`), `termux-nix lj67bmpz…`, sin journal/caché/`maintenance.migrated`/payload; hashes M21 `b5ca4126…`/`b6df36f3…`; `pkg a1e8a720…`; shims `py3compile/py3clean` symlinks y `update-alternatives dbe1664e…`; sin `dpkg*`.
- **Upgrade M21→M22**: `device-candidate-install.sh $HOME/tn-final-src` rc=0; backup `…20261226T101118Z`; candidato `k9bidmx3w72v9kb4rk62llvwnxg3rbad-termux-nix-671.d1d9f824ea4c.candidate.20261226T101118Z`; perfil `default-3-link -> hm0s0smy…-profile`; payload 12 entradas sha `16fc521d…` reproducible en host, 12/12 store/vivo/fuente OK; `nix/bin` = hashes M22 exactos. Mantenimiento: `maintenance.migrated`, log 537 B; primer `py3compile` falló no fatal (`FileNotFoundError dpkg`), reintento compat dejó `python`/`termux-exec` `ok`, pendientes solo cabecera. Journal 3805 líneas sha `9e3a10b7…`; reconciliación `relink→materialized→materialized-diverted→relink`; caché `noop_safe=true` (`count=3798`).
- **Smoke/operación**: `nix --version` 2.36.0; `nix eval` real `nix-ok`; Python `ssl/ctypes/sqlite3` `py-ok`; `pkg run python3` `pkg-py-ok`; `pkg list`; `pkg install cowsay` rc=0 + ejecución correcta (`termux-nix-m22`); `pkg remove cowsay` rc=0 (`kept 111`), `cowsay` ausente; perfil `default-5-link` (111 elementos).
- **Idempotencia**: 2× `termux-nix activate --on-collision keep` rc=0; journal 4825 líneas sha `b6db25fe…` sin cambios; perfil y caché (`noop_safe=true`, `count=4792`) iguales; payload `all_ok=true`.
- **Rollback**: 3× `pkg rollback` rc=0 (`default-5→4→3→1-link`), perfil M21 `7hhnsb48…`, hashes M21 restaurados.
- **`--restore` y verificación independiente**: rc=0; perfil `default-1-link` 109 elementos/raw sha `bba31da1…`; `nix/bin`, `pkg`, protegidos y shims idénticos a la base; sin journal/caché/`maintenance.migrated`/adaptadores M22; locks vacíos `activate.lock`/`lock.flock` añadidos; generaciones históricas `default-3/4/5-link` permanecen como en Sprint 8; única equivalencia `lib/python3.14` symlink directo al mismo `realpath` del store. Tras restaurar: `nix eval` `restored-nix-ok`, `python3` `py-ok`, `pkg run python3` OK, `pkg list`/`pkg help` OK, `nix profile list` raw sha `bba31da1…`.
- **Limitaciones**: evidencia física; no se ejecutó CI/AVD (cobertura faltante ya cubierta en dispositivo); quedan store candidato/backups/generaciones históricas sin GC; traceback inicial no fatal de `py3compile` resuelto por reintento. **Siguiente**: decisión separada de release/promoción solo con autorización explícita.
- **Evidencia**: `docs/evidence/m22/final-qualification-2026-12-26/` (`README.md`, `summary.json`, logs `final-*.log`, `m22-smoke.log`, `m22-final-*.log`, `*verify.json`, `restored-post-check.log`, `staged-SHA256SUMS.txt`, `device-info.txt`).

### Corrección handoff M21→M22 sin traceback (sesión 54, 2026-12-26)

- **Objetivo**: eliminar el traceback `FileNotFoundError: .../usr/bin/dpkg` de la primera pasada de mantenimiento del upgrade M21→M22, sin repetir el ciclo físico completo ni tocar el teléfono (línea base M21 restaurada intacta), pins, tags, releases, Store o backups; sin promover M22.
- **Causa raíz**: defecto de orden de handoff. El `pkg remove --force termux-nix` del gestor M21 ejecuta su activación de retirada con el motor M21 (sin `write_maint_shims` ni adaptador P0.1); el `postinst` de Python invoca `py3compile` real y falla sin `dpkg`. El motor M22 posterior reintenta con el adaptador, pero el traceback inicial es un error no gestionado.
- **Cambios**:
  - `scripts/device-candidate-install.sh`: precarga atómica de `termux-nix-activate` y `termux-nix-maint-compat.py` del payload en `$NIX_ROOT/bin` antes del `pkg remove` legacy; `TERMUX_NIX_M21_HANDOFF=1` en `pkg remove`/`pkg install` de esa ruta; `restore_payload_files_from_backup` retira helpers del candidato que no existían en el backup.
  - `scripts/termux-nix-activate`: con `TERMUX_NIX_M21_HANDOFF=1` se instalan shims y se ejecuta mantenimiento durante las activaciones del gestor M21, difiriendo migración M21, `early_noop` y caché derivada a la primera activación M22 normal.
  - `tests/test_m21_m22_upgrade.py`: fixture mejorado (`legacy_postinst`, `legacy_files`, `keep_journal`) y regresión `test_m21_limpio_upgrade_sin_traceback_py3compile_sin_dpkg`, que reproducía el traceback exacto antes del fix.
- **Pruebas locales**: `TMPDIR=/home/leonisauro/.cache/termux-nix-tests python3 -m unittest tests.test_m21_m22_upgrade -v` → **14 tests OK** (85.974 s); `tests.test_maint_parity tests.test_activation_cache_integrity tests.test_p0_fresh_gate` → **25 tests OK** (14.909 s); `bash -n`, `python3 -m py_compile`, `git diff --check` OK. Logs en `docs/evidence/m22/m21-handoff-traceback-2026-12-26/`.
- **Hashes**: `termux-nix-activate` `c03270e44bb9f80e4349b9088de50a51a60c93fdecfff3dca7f49b70a5b864b2`; `device-candidate-install.sh` `d979d2b94e32489c2fef600c9cc17def620e6866b5ea3fbc8b1256f1b08f4cb7`; `termux-nix` `a3c9c2f3…` y `termux-nix-maint-compat.py` `060c257e…` sin cambios. Payload temporal verificado: 12 entradas, `payload-sha256` `b9d2fd1a16b5e992304a82be016c784bd4a87b81c158004c667a5e9465e98fdd`.
- **Estado/límites**: evidencia en `docs/evidence/m22/m21-handoff-traceback-2026-12-26/` (`README.md`, logs, `payload-sha256`, `hashes.txt`). No se repitió el ciclo físico ni se modificó el teléfono; el delta no tiene nueva ejecución física exact-hash. `pins/`, tags, releases, M21 estable, Store y backups intactos; M22 no promovido.
- **Conclusión**: **READY FOR SEPARATE RELEASE DECISION**; decisión separada de release/promoción solo con autorización explícita y considerando la validación local del delta.

### Verificación física final del handoff M21→M22 en bb7223d (sesión 55, 2026-12-26)

- **Objetivo**: validar en teléfono físico SM-G781U la corrección de handoff de `bb7223d` sin repetir el ciclo completo ni el smoke, sin GC/borrado de backups o Store, sin tocar M21 estable, `pins/`, tags, releases y sin promover M22.
- **Previo**: `HEAD == origin/main == bb7223d`, árbol limpio. `before-state.json` idéntico a `restored-m21-verify.json` (perfil `default-1-link`, 109 elementos, hashes M21, shims sin `dpkg`, sin journal/caché/payload, backup `20261226T101118Z`). Staging `git archive bb7223d scripts nix keys` sha256 `02e991d5…`, manifiesto 230 ficheros `9cef4ea9…` → `STAGE_MANIFEST_OK` en `$HOME/tn-handoff-src`.
- **Instalación física de producción**: `bash $HOME/tn-handoff-src/scripts/device-candidate-install.sh $HOME/tn-handoff-src` → **rc=0**, backup `termux-nix-candidate-backup-20261226T191150Z`, payload `6swsx98rpalas5f7fp7wp1pi37cglmv7-termux-nix-671.d1d9f824ea4c.candidate.20261226T191150Z`. Manifiesto 12 entradas `9ee0fae5…` idéntico a regeneración host con `tools-payload.py`; `all_ok=true`.
  - `pkg remove` legacy: `removed 1 packages, kept 108 packages`, rc=0 (la ruta de producción aborta si falla y terminó rc=0). Shims (`py3compile`/`py3clean` previos conservados) y adaptador `060c257e…` (13:12:04) disponibles antes de los postinst; Python `ok` a las `19:12:49Z`; **sin traceback ni `FileNotFoundError`**; `maintenance.log.tsv` 8/8 `ok` (sha256 `d71cd5a5…`); sin `maintenance-pending.tsv`; `maintenance.migrated` 0 B.
  - Handoff: base M21 limpia sin journal legacy, retirada fresca ejecutó postinst con shims y marcó `maintenance.migrated` (sin migración pendiente); `activate-cache` ausente durante handoff y creada en la primera activación normal M22 (13:13:30) con `noop_safe=true`, `count=3798`, generación `drsrl77qh…` y `journal_sha256=3cb462e5…` igual al journal (5031 líneas). Perfil `default-7-link`; `nix/bin` M22 exactos; shims `py3compile`/`py3clean`/`dpkg`/`dpkg-query`/`update-alternatives`.
- **Restore físico de producción**: `--restore $HOME/termux-nix-candidate-backup-20261226T191150Z` → **rc=0**. `after-restore.json` idéntico a `before-state.json` en perfil/enlaces/hashes M21/protegidos/flake/`lib_python3_14`/Python/Nix/shims/estado no-lock/journal/payload/marcadores; helpers M22 retirados; sin temporales ni estado candidato. Diferencias esperadas: backup nuevo, generación histórica `default-7-link`, store path candidato nuevo y `df`. Backup previo intacto (`candidate-install.log` sha256 `12c6dd15…`), sin GC.
- **Post-restore**: Nix 2.36.0, eval `handoff-restored-ok`, Python/SSL/SQLite `py-ok 3.14.11`, `pkg run python3` `pkg-py-ok`, `pkg list`/`pkg help` operativos.
- **Alcance**: prueba decisiva en dispositivo físico; en host solo staging, regeneración del manifiesto y comparación de snapshots. No se reejecutaron tests locales ni CI; se reutilizan como apoyo `m21-handoff-traceback-2026-12-26/` (14+25 OK). Evidencia en `docs/evidence/m22/handoff-physical-verification-2026-12-26/`. M22 no promovido; `pins/`, tags, releases y M21 estable intactos.
- **Conclusión**: **PHYSICAL HANDOFF VERIFIED**.

### Release smoke M22 Neovim + OpenSSL (sesión 56, 2026-12-26): PASS en dispositivo físico

- **Objetivo**: comprobación corta de compatibilidad de Neovim y OpenSSL sobre paquetes/wrappers de producción M22 en SM-G781U `ANON-DEVICE-01` antes de la promoción; sin rebuilds de Nix/LLVM/Neovim/OpenSSL, sin CI, sin tocar paquetes/configuración ajena.
- **Método**: instalado candidato M22 con `bash $HOME/tn-handoff-src/scripts/device-candidate-install.sh $HOME/tn-handoff-src` (rc=0, backup `termux-nix-candidate-backup-20261226T192652Z`, perfil `default` → `vg0z…-profile`, `termux-nix-activate` `c03270e4…`) y `pkg install neovim` (descargó `termux-neovim-0.13.0-1-aarch64-termux-repair` + `termux-lua51-5.1.5-10-aarch64` y resto del cierre). Pruebas con `env -u LD_LIBRARY_PATH -u LD_PRELOAD -u VIMRUNTIME -u LUA_PATH -u LUA_CPATH`.
- **Neovim — PASS**: `nvim --version` rc=0 `NVIM v0.13.0` (LuaJIT `2.1.1795877850`); headless `-u NONE` rc=0 con `lua_expr=2`, `require("lpeg")` OK y tree-sitter `c`/`lua` cargados; edición headless de fichero temporal (`setline`/`append`/`wq`) rc=0 y contenido guardado verificado (`m22-smoke-line` / `second-line`). Wrapper `$PREFIX/bin/nvim` → store `termux-neovim-…-termux-repair/bin/nvim`, `LD_LIBRARY_PATH`/`LD_PRELOAD`/`VIMRUNTIME`/`LUA_PATH`/`LUA_CPATH` y ficheros de runtime (`parser/c.so`, `parser/lua.so`, `lua/vim/_init_packages.lua`, `lpeg.so`) existen; `load` ELF de `libexec/nvim/nvim`: todas las `DT_NEEDED` (`libluv`, `libtree-sitter`, `libunibilium`, `libuv`, `libluajit-5.1`, etc.) resuelven por el wrapper sin variables manuales.
- **OpenSSL — PASS**: `openssl version` rc=0 `OpenSSL 4.1.1 1 Dec 2026`; `genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048` rc=0; `pkey -check -noout` → `Key is valid`; `dgst -sha256 -sign` + `dgst -sha256 -verify` → `Verified OK`; proveedor `default` activo (`openssl list -providers`). `$PREFIX/bin/openssl` y `default/bin/openssl` resuelven a `termux-openssl-tool-1_4.1.1-aarch64/bin/openssl`; ELF `DT_NEEDED` `libssl.so.4`/`libcrypto.so.4`/`libc.so` resuelven por profile lib/runpath. `pkg list` contiene una sola entrada de `openssl`, `openssl-tool` y `openssl3`, sin conflictos; único binario `openssl` en `$PREFIX/bin`.
- **Limitación observada (no defecto funcional)**: `$PREFIX/bin/openssl` (y otros enlaces vivos) resuelven a través de una generación histórica `hm0s…-profile`, pero `readlink -f` coincide con el store path actual `g5nh…-termux-openssl-tool/bin/openssl` y funciona sin workarounds; limpieza de generaciones históricas fuera de alcance.
- **Limpieza**: restaurado backup M21 `bash $HOME/.termux-nix-candidate/device-candidate-install.sh --restore $HOME/termux-nix-candidate-backup-20261226T192652Z` rc=0; perfil `default-1-link -> 7hhnsb48…`, hashes M21 `b5ca4126…`/`b6df36f3…`, sin `nvim` ni temporales `$HOME/.m22-smoke.*`; `openssl` M21 operativo.
- **Conclusión**: **Neovim y OpenSSL PASS; listos para release M22**. Sin defectos de integración/wrapper/payload que corregir; sin cambios de código ni tests de regresión nuevos. `pins/`, tags, releases y configuración de usuario intactos.

### Release estable correctiva M22 `v0.4.1-m22` (sesión 57, 2026-12-26)

- **Objetivo**: publicar como estable el commit cualificado `33d49fc` (handoff M21→M22 sin traceback + smoke Neovim/OpenSSL), tras comprobar que la release estable existente `v0.4.0-m22` (2026-12-24) apuntaba a `78403d9` con bootstraps que no contenían las correcciones posteriores. Convención aplicada: correctiva de milestone `v0.4.1-m22` promovida desde prerelease `v0.4.1-m22-rc1`; `v0.4.0-m22` y `v0.3.0-m21` intactas.
- **Artefactos**: prerrequisito tag `v0.4.1-m22-rc1` en `33d49fcb05c27c9d733a38d2ff8846683b137088`; bootstraps reconstruidos con `bootstrap.yml` (`release_kind=candidate`) runs `51998618950` (x86_64) y `51998622211` (aarch64), ambos success; descarga local y verificación: sha256 `.sha256` coincide, firma Ed25519 `.json.sig` verificada con `keys/catalog-metadata.pub.pem`, tamaño/manifiesto/provenance `own_packages.termux-nix=849.33d49fcb05c2`, `termux-nix-bootstrap` y claves idénticos al repo. Hashes: x86_64 `0e558a8b2f9eed562224f227ba5d8f44ae832c2a04d101f23ad81ef097f6c5f3` (114848675 B); aarch64 `1847772bd118bd324f4a61d4bc42748caad489c5d8c4617edda96d586161a00d` (112868885 B).
- **Promoción**: notas `docs/releases/v0.4.1-m22.md` y `v0.4.1-m22-rc1.md` (commit `c7e0428`); `promote-release.yml` run `51999332197` success copiando los 11 assets byte a byte. `v0.4.1-m22` publicado como `isPrerelease=false`, `targetCommitish=33d49fcb05c27c9d733a38d2ff8846683b137088`; tag remoto verificado; `releases/latest=v0.4.1-m22`.
- **Metadata**: `pins/termux-nix-v0.4.1-m22.json` (mismos snapshots/agregador que `v0.4.0-m22`, expira 2027-12-26), `site/data.json` regenerado con `site-data.py` (`release.tag=v0.4.1-m22`, `previous_release=v0.4.0-m22`), evidencia `docs/evidence/m22/final/stable-v0.4.1-m22.json`, README/COMPATIBILITY/HANDOFF actualizados.
- **Alcance/límites**: no se repitió cualificación física ni CI amplia; se reutilizan evidencia física y gates rc3. La matriz AVD/MicroVM rc3 no se relanzó para los nuevos bytes de bootstrap; B22 16 KiB NO VERIFICADO, Pacman `wireshark-qt` BLOQUEADO, B13/B14 y B2 abiertos. Sin cambios en código de producto desde `33d49fc`; solo docs/pin/site/evidencia. Sin rebuild de Nix/LLVM/Neovim/OpenSSL. `v0.4.0-m22`, `v0.3.0-m21`, tags históricos y releases previas intactos.
- **Siguiente**: tareas POST-RELEASE del audit (repo-sync parcial cross-source) y limpieza ordenada de generaciones/backups del dispositivo; no reabrir artefactos inmutables.

### Corrección `dpkg --compare-versions` y lint ShellCheck (sesión 58, 2026-12-26)

- **Objetivo**: corregir el rechazo de la fachada `dpkg` a `--compare-versions` (caso real de `termux-tools` `bin/login`: `dpkg --compare-versions "$TERMUX_VERSION" lt 0.119.0`, con `TERMUX_VERSION=0.119.0-beta.3`), añadir regresiones, corregir SC2034/SC2295 de `scripts/termux-nix-activate` y preparar parche correctivo sin modificar `v0.4.1-m22`.
- **Causa raíz**: `scripts/termux-nix-maint-compat.py` no implementaba la operación `--compare-versions`; al empezar por `-`, `cmd_dpkg` la enviaba a la rama de operación no soportada (o al backup) y fallaba con código 2. La invocación está en el script `bin/login` del paquete `termux-tools` (no en un script de mantenimiento); `debpython/files.py` solo referencia la ruta de `dpkg` para su detección de gestor. Otras operaciones de mantenimiento del camino limpio (`preinst`/`postinst` de `termux-tools`, Python, util-linux, etc.) usan `dpkg -L/-S/-s/-W/-l` ya cubiertas por la fachada.
- **Cambios**:
  - `scripts/termux-nix-maint-compat.py`: parser Debian estricto (epoch, upstream, revisión, espacios, caracteres permitidos), comparador `verrevcmp` con orden `~`/alfabético/numérico, tabla completa de operadores (`lt le eq ne ge gt`, `lt-nl le-nl ge-nl gt-nl`, `< << <= = >= >> >`), versión vacía/`<unknown>` con semántica normal y `-nl`, validación de 3 argumentos y relación inválida con salida 2. Es nativo y de solo lectura; las operaciones no soportadas siguen delegando en `dpkg.pre-termux-nix`.
  - `scripts/termux-nix-activate`: comillas en `"$TAB"` dentro de expansiones `${...}` (SC2295) y eliminación de arrays locales no usados `kinds/sources/shas/backups` (SC2034) sin cambiar comportamiento.
  - `tests/test_maint_parity.py` y `tests/test_activation.py`: regresiones de la invocación real, operadores, orden Debian (epochs, tilde, revisiones, ceros/números, vacíos), errores de uso/sintaxis, no creación de base dpkg, delegación al backup y ejecución dentro de un `postinst`.
- **Pruebas locales**: `TMPDIR=/home/leonisauro/Develop/.tmp/opencode-tests python3 -m unittest tests.test_maint_parity` → 13 OK; pruebas focalizadas de `test_activation` (fachada, error enmascarado, compactación journal fast/fallback/replaced/rollback), `test_activation_lifecycle` rollback/caché, `test_m21_m22_upgrade` M21 limpio y `test_p0_fresh_gate` → OK; `py_compile`, `bash -n`, `git diff --check` OK. ShellCheck local no disponible; se valida en el workflow de lint tras push.
- **Dispositivo físico (SM-G781U `ANON-DEVICE-01`, Android/Termux Python 3.14.11)**: comprobación estrecha sin mutar perfil, shims ni estado: helper nuevo copiado a `$HOME/.tn-maint-compat-fix.py` y retirado; `0.119.0-beta.3 lt 0.119.0` → 1, `0.118.0 lt 0.119.0` → 0, `1:1.0 gt 2.0` → 0, `1.0~rc1 lt 1.0` → 0, `1.0 le 1.0` → 0, operador inválido/argc incorrecto → 2; `nvim --version` → `NVIM v0.13.0` rc=0. El helper viejo desplegado sigue fallando (evidencia de que el dispositivo no se modificó).
- **Hashes**: `scripts/termux-nix-maint-compat.py` `7af8df8a5776160a29f6bb02cfc3b5764b7cfa472f8d11ace2d7b20727ccc294`; `scripts/termux-nix-activate` `cf00c4b6c3f6279bfc78f1a1a18688373bac79121d7e5b8955bfee8a77a7fa26`.
- **Límites/siguiente**: no se repitió la cualificación M22 ni se reconstruyeron bootstraps; no se ejecutó `nix profile add termux#neovim` en el dispositivo para no mutar su estado activo (Neovim ya está instalado y arranca). `v0.4.1-m22` y sus assets quedan intactos; este parche requiere una **nueva release correctiva** (p. ej. `v0.4.2-m22`) reconstruida y firmada desde el commit con este fix si se quiere distribuir por bootstrap.

### Release estable correctiva M22 `v0.4.2-m22` e instalación limpia física (sesión 59, 2026-12-26)

- **Objetivo**: publicar como estable el commit cualificado `5088563917c1ede8b7ed6cf00436c108faf3fb50` (fix `dpkg --compare-versions` + ShellCheck SC2295/SC2034) sin tocar `v0.4.1-m22`, y validar la instalación fresca focalizada en el teléfono físico con el bootstrap nuevo (el usuario autorizó borrar la instalación anterior del teléfono).
- **Candidato y artefactos**: `v0.4.2-m22-rc1` publicado como prerelease con bootstraps reconstruidos por `bootstrap.yml` runs `52004088987` (x86_64) y `52004092271` (aarch64), ambos success. Verificación local de los 11 assets: sha256/tamaño/manifiesto/provenance `own_packages.termux-nix=852.5088563917c1`, firma Ed25519 `.json.sig` con `keys/catalog-metadata.pub.pem`, `termux-nix-bootstrap` y claves idénticos al repo; helper embarcado `7af8df8a5776160a29f6bb02cfc3b5764b7cfa472f8d11ace2d7b20727ccc294` y activador `cf00c4b6c3f6279bfc78f1a1a18688373bac79121d7e5b8955bfee8a77a7fa26` en ambos tarballs. Hashes: x86_64 `7f5846898258bfa51b0813135916d7fb1c4d0716a5f7bbae1d3cb9abb046409c` (114934862 B); aarch64 `d253e93fde955f6b8dd4c6e59de099eca6701602ae9546f8f960593938ac4cbc` (112885152 B).
- **Gate fresco CI**: se añadieron comprobaciones focalizadas al harness (`ci/android-fresh-p0.sh` y `tests/test_p0_fresh_gate.py`, commits `eeeec78` y `1ed98b5`, lint run `52004926553` success; 7/7 tests). El gate MicroVM aarch64 en CI quedó descartado por TCG (sin `/dev/kvm` en `ubuntu-24.04-arm`; runs `52004931562` fallido por bug del script ya corregido y `52007536356` cancelado tras >1,5 h). Decisión: validar en teléfono físico con el puente `tx`, evitando relanzar la matriz completa.
- **Instalación limpia física — PASS** (SM-G781U `ANON-DEVICE-01`, Android 13 SDK 33, arm64-v8a, 4 KiB, Seccomp 2, SELinux enforcing, Termux `0.119.0-beta.3`, APK versionCode 1022 con puente `tx`): `pm clear com.termux` (autorizado y con precedente), apertura de `TermuxActivity`, `pkg update` e instalación de prerrequisitos (`openssl-tool python libsqlite curl`; OpenSSL 4.1.1, Python 3.14.11). `prepare` con el bootstrap aarch64 `rc1` → rc=0, sha256/firma/manifiesto verificados; `install --swap --yes` → rc=0 (`bash-ok`, `nix (Nix) 2.36.0`, perfil por defecto enlazado).
- **Comprobaciones focalizadas — PASS**:
  - Helper: `$PREFIX/nix/bin/termux-nix-maint-compat.py` y copia de estado `7af8df8a…c294`; `termux-nix-activate` `cf00c4b6…fa26`.
  - Fachada instalada: `TERMUX_VERSION=0.119.0-beta.3 $PREFIX/bin/dpkg --compare-versions "$TERMUX_VERSION" lt 0.119.0` → rc=1 sin stdout/stderr; `0.118.0 lt 0.119.0` → rc=0; epoch/tilde OK; argumentos inválidos → rc=2 con mensaje esperado.
  - Mantenimiento real: `pkg update` y `pkg install hello` rc=0, `hello` → `Hello, world!`; activación completa (5208 líneas de journal) y 10 eventos `ok` en `maintenance.log.tsv` (sha256 `fa67fd64541892c3d4d68b2087076dba7ea5fdaf7057e3533587afed7e3f6b56`), 0 fallos `failed/failed-masked`, 0 coincidencias de `operación no soportada`/`compare-versions` en logs y maintenance.
  - `nix profile add termux#neovim` → rc=0 en 21 s (20 paths desde caché firmada); `NVIM v0.13.0`, LuaJIT 2.1.1795877850; arranque/edición headless real (`initial` → `nvim-ok`, rc=0) y Lua/LPeg OK (`lua-ok`, `true`); mantenimiento posterior `lua51`/`neovim` `ok`.
- **Evidencia**: `docs/evidence/m22/final/clean-install-v0.4.2-2026-12-26/` (`README.md`, `summary.json`, `prepare.log`, `install.log`, `helper-check.log`, `dpkg-facade.log`, `maintenance.log`, `maintenance.log.tsv`, `maintenance-check.txt`, `nix-profile-add-neovim.log`, `neovim-check.txt`, `device-info.txt`, `selinux-enforce.txt`), notas `docs/releases/v0.4.2-m22.md` y `v0.4.2-m22-rc1.md` (commits `3a0ae47`, `d090c82`).
- **Promoción**: `promote-release.yml` run `52023341632` success con `source_tag=v0.4.2-m22-rc1`, `target_tag=v0.4.2-m22`, `target_commit=5088563917c1ede8b7ed6cf00436c108faf3fb50`, `body_file=docs/releases/v0.4.2-m22.md`. 11 assets byte a byte idénticos a `rc1`; `v0.4.2-m22` no draft/no prerelease, `releases/latest=v0.4.2-m22`, tag remoto en `5088563917c1`; `v0.4.1-m22` y `v0.3.0-m21` intactas (assets/tags/versiones coinciden con evidencia previa).
- **Metadata/docs**: `pins/termux-nix-v0.4.2-m22.json` (snapshots/agregador reutilizados, expira 2027-12-26), `site/data.json` regenerado (`release.tag=v0.4.2-m22`, `previous_release=v0.4.1-m22`), `docs/evidence/m22/final/stable-v0.4.2-m22.json`, `README.md`, `docs/COMPATIBILITY.md`, `HANDOFF.md` actualizados.
- **Alcance/límites**: correctiva focalizada; no se repitió la campaña M22 completa ni la matriz AVD/MicroVM. El teléfono queda con la instalación limpia de `v0.4.2-m22-rc1` (bytes idénticos a la estable), sin GC ni limpieza manual de backups/generaciones. El Termux del teléfono es la APK de investigación con puente `tx` y bootstrap base pacman; prerrequisitos instalados con `pkg install`. B22 16 KiB NO VERIFICADO, Pacman `wireshark-qt` BLOQUEADO, B13/B14 y B2 sin cambios. Sin cambios de código de producto desde `5088563`; solo docs/pin/site/evidencia tras la promoción.

### Migración de perfil legacy y candidato bootstrap cualificado en dispositivo (sesión 60, 2026-12-27)

- **Objetivo**: migrar el perfil legacy real de 130 elementos a identidad canónica de flake, generar un candidato bootstrap/biblioteca firmado equivalente a producción solo en CI, instalar limpio en SM-G781U `ANON-DEVICE-01` y dejar el dispositivo con el candidato completamente cualificado, sin fusionar a `main` ni publicar releases.
- **Estado Git**: rama `fix/bootstrap-catalog-derivation-parity`, HEAD de código `923f3da12f0158bf7821b6fa1b9c9bd95b6b0405`; commits `053dfeb` (migración + workflow candidato), `7d6a59f` (disparador push), `d687f09` (semillas del cierre), `81697af` (fixture compat-gate), `923f3da` (ShellCheck en `cmd_migrate_profile`). `main`, tags y releases públicas intactas.
- **Cambios**:
  - `scripts/termux-nix-migrate-profile.py` (`plan`/`verify`) y `termux-nix migrate-profile [--dry-run] [--json]` con lock, respaldo, rollback, sincronización y activación reutilizados; tests en `tests/test_profile_migration.py` (5 OK).
  - `scripts/build-bootstrap.sh`: `CONFIG_CACHE_URL` opcional para substituters finales del manifiesto/`nix.conf` sin cambiar la URL de fetch/proxy.
  - `.github/workflows/candidate-bootstrap.yml`: descarga snapshot público firmado, deriva procedencia y firma snapshot/flake/catalog con secreto de producción, ensambla bootstrap contra proxy local y solo sube artefacto de CI (sin releases/Pages/metadatos públicos).
  - `scripts/system-seeds.txt`: 101 → 106 semillas añadiendo proveedores del cierre separados en el catálogo actual (`gdbm`, `libcrypt`, `libexpat`, `ncurses-ui-libs`, `openssl3`) para que el perfil sembrado sea completo y la primera adición repetida de fish no mute el perfil.
- **Migración legacy real (PASS)**: dry-run planificó 125 legacy→flake y 0 errores; apply retiró 125 y añadió 125 canónicos, conservó 3 propios y `hello`/`neovim` (130 elementos, 125 attrs de flake); 6 outPaths obsoletos actualizados; `libgit2`/`liblz4` obtenidos de caché pública; `fish`/`bc`/`flex`/`hello`/`nvim` ejecutaron. `nix profile rollback` restauró el manifiesto previo `b89da315…`; reaplicar produjo `cb0d53f1…`; dry-run posterior «perfil ya canónico»; `add fish` repetido sin nueva generación. Evidencia en `docs/evidence/profile-migration-candidate-2026-12-27/` (`manifest.before/after.json`, `migrate-run.log`, `rollback-check.txt`).
- **CI y candidato final**: primer candidato (`52065378328`, `7d6a59f`) falló la cualificación limpia porque la primera adición de fish completaba 5 dependencias ausentes del perfil; corregido con `d687f09` (candidato `52066464053` y cualificación física limpia con 109 elementos) y cerrado con `81697af`+`923f3da`. Runs finales sobre `923f3da`: `candidate-bootstrap` `52067866535` success, `bootstrap-parity-qual` `52067866618` success (x86_64, 17 comprobaciones), `lint` `52067866574` success. Artefacto final aarch64: `bootstrap-aarch64.tar.gz` sha256 `d5021a422bee0e2501361ae8aeabfdb76e954f5bee62417dad896bdbb8f17ef1`; `termux-nix-bootstrap` `f692db9d04bac24a04c87655cd0c783c1adef8efdafea6436c256f924ded09aa`; snapshot `ae2c5672adc83bbfb27067f363d4a7d96223e96e27047b11eb2f71e902a0436c` (`2026-12-27T06:19:57Z`), 2928 paquetes, 106 semillas + 3 propios, `catalogId=2aceed19…`; hashes y firmas Ed25519 verificados con `keys/catalog-metadata.pub.pem`.
- **Instalación limpia física final (PASS)** (`final-923f3da/`): `pm clear com.termux`, prerrequisitos, `prepare`/`install --swap --yes` rc=0; cualificador `QUALIFY OK: 17 comprobaciones (mode=bootstrap, arch=aarch64)` con perfil 106 semillas + 3 propios. Vim 9.2.1550 instala/ejecuta/edita y su cierre incluye `termux-libsodium-1.0.23-aarch64`; `pkg install neovim hello bsdtar` rc=0 y ejecución real (`Hello, world!`, `NVIM v0.13.0`, `bsdtar 3.8.11`, `fish 4.10.0`, `bc`, `flex`); `pkg upgrade` no-op y `pkg rollback` revierte y permite reinstalar; identidades canónicas, 0 proveedores binarios duplicados, 0 duplicados de attrPath, 455 symlinks de `bin` sin roturas, 0 shebangs sin intérprete; persistencia tras force-stop/reapertura de Termux. Estado final: 133 elementos, `default-8-link`, manifiesto `d60193be3e097aabf517a41afcfbb0356d6033638b3b1449e2471477aeeee7cf`, `activation.current` en `b5zwbjxbdnzjhcw9lsac0hk3k4nyr888-profile`; infraestructura temporal (HTTP local, `adb reverse`, temporales) retirada.
- **Límites/siguiente**: candidato **no publicado ni fusionado**; no se tocaron `v0.4.2-m22`, tags, assets ni Pages. Publicación/promoción requiere autorización explícita del usuario. B22 16 KiB, Pacman `wireshark-qt`, B13/B14 y B2 sin cambios.

### Estabilización baseline: resolución de Release del snapshot en flake-eval (sesión 61, 2026-12-27)

- **Objetivo**: investigar y corregir el fallo de `flake-eval` en el run `52076687277` sobre baseline `0e6b689d757985cc84cf03f33d6fa2ef6a730006`, sin publicar ni tocar releases/Pages.
- **Causa raíz confirmada**: el paso «Generar flake desde el snapshot publicado» falla con `curl: (22) ... 404` al construir `FLAKE_URL` con el tag fijo `catalog-snapshots`. El `snapshot.json` firmado de Pages apunta a x86_64 `faec40c860b9869f2626542a96d5c270f0a74ae3c8e0bc36ef2054ab4c46dade` y aarch64 `9967d7e238e8789ace986f6afec10c1ac28bffcd649942cd28e99818108a7dd8`; ambos assets existen en el Release `catalog-snapshots-2` y `snapshots-x86_64.json`/`snapshots-aarch64.json` (índice mutable en `catalog-snapshots`) registran `release=catalog-snapshots-2` por entrada. El flake tarball y su `.sig` responden HTTP 200 en `catalog-snapshots-2`. No hay assets ausentes ni metadata pública incoherente: el defecto es que `flake-eval.yml` (desde `d1d9f82`, 2026-12-21) no adoptó el contrato de `release` por snapshot introducido con `catalog-snapshots-2` en `625e600` (2026-12-23). El fallo es previo a la integración del baseline y se hizo visible al dispararse `flake-eval` por el merge.
- **Solapa con auditoría**: sí, con el hallazgo B13/B14 de límite de 1000 assets de `catalog-snapshots` y el segundo Release de metadatos `catalog-snapshots-2`; `publish-cache.sh`, `prune-snapshots.py`, `candidate-manifest.py`, `ci/flake-remote-official.sh`, `ci/audit-retention-download.sh` y el workflow de retención ya resolvían `release` por entrada, pero `flake-eval.yml` quedó fuera.
- **Cambios** (rama `fix/flake-eval-snapshot-release-resolution`, sin fusionar a `main`):
  - `scripts/resolve-snapshot-asset.py`: localizador fail-closed que lee `snapshots-<arch>.json`, exige snapshot único en la arquitectura, valida `release` y obtiene `assets['termux-flake.tar.gz']` y su `.sig`.
  - `.github/workflows/flake-eval.yml`: descarga el índice mutable firmado/versionado de `catalog-snapshots`, resuelve Release y asset, construye la URL con ese Release y conserva las verificaciones Ed25519 de `snapshot.json`/flake y sha256/tamaño contra `snapshot.json` firmado. Se preserva la validación del flake y la disponibilidad del artefacto; no se silencia ningún fallo.
  - `scripts/impact.py`, `scripts/ci-plan.py`: el nuevo script dispara `flake-eval` (estático/eval, sin build).
  - `tests/test_snapshot_asset_resolution.py`: regresión unitaria del resolvedor (release secundario/default, snapshot ausente/duplicado/arch incorrecta, release/asset inválido, falta de `.sig`/assets) y aserción estática del workflow (sin tag fijo, conserva firmas/sha256).
  - `docs/CI-PIPELINE.md`: documenta la resolución por `release` del índice.
- **Pruebas locales**: `python3 -m unittest tests.test_snapshot_asset_resolution tests.test_ci_plan tests.test_impact tests.test_remote_flake tests.test_retention_audit` → OK (todos); `py_compile`, `bash -n`, `git diff --check` OK; resolvedor real sobre índices descargados devuelve `catalog-snapshots-2` y URL del flake `.tar.gz`/`.sig` HTTP 200 en x86_64.
- **Límites/siguiente**: no se publicó nada, no se modificaron assets/tags/Pages ni `v0.4.2-m22`; no se requiere autorización de publicación para esta corrección (solo código y lectura). Validación pesada (flake-eval real) queda a cargo de GitHub Actions al empujar la rama; no se ejecutaron Docker/QEMU/AVD ni bootstrap físico.

### Estabilización baseline: wrapper repair sin `pathExists` en evaluación (sesión 62, 2026-12-27)

- **Objetivo**: tras `4f1c7e8` y run `52079285721`, `flake-eval` ya genera el flake y pasa el probe, pero falla `ci/flake-commands.sh` con `FAILS=3` (pre-eval de `neovim`/`vim` y `nix flake check --no-build`) por dependencias `.deb` ausentes de `.drv` base en el store offline del runner.
- **Segunda causa raíz**: `187aa33` añadió `builtins.pathExists "${basePackages.${item.key}.outPath}/lib"` en `libDirsFor` (dentro del `flake.nix` generado). Evaluar el wrapper force la realización/validación de outputs base en tiempo de evaluación; en offline, los `inputSrcs` `.deb` referenciados por derivaciones base (p. ej. `termux-libc++-30`, `termux-attr`) no existen y la evaluación falla. El run verde previo `51237903860` (`256fc2d`) es anterior a `187aa33`; el fallo quedó oculto tras el 404 del snapshot.
- **Corrección**: se elimina `libDirsFor`/`builtins.pathExists` de la evaluación; el wrapper generado lleva el marcador `__TERMUX_REPAIR_LIBS__` y `repair-runtime.sh` (tiempo de build, con outputs ya presentes) filtra en `$deps` solo los directorios `lib/` existentes y sustituye el marcador. Se conserva el comportamiento en dispositivo del fix previo (no incluir `lib/` inexistentes como `tree-sitter-parsers`) y no se suprime ninguna comprobación del workflow.
- **Regresión**: `tests/test_gen_flake.py` exige ausencia de `builtins.pathExists` y presencia del marcador/helper; `tests/test_repair_package.py` ejecuta `repairScript` con un cierre con y sin `lib/` y verifica el filtrado.
- **Pruebas locales**: `py_compile`, `bash -n`, `git diff --check` y `python3 -m unittest tests.test_gen_flake tests.test_repair_package tests.test_native_ux tests.test_build_candidate_flake tests.test_compat_gate tests.test_snapshot_asset_resolution tests.test_ci_plan tests.test_impact` → **114 OK** (148.99s). Generación de flake desde snapshot rc3 confirma 0 `builtins.pathExists` y el marcador.
- **Límites/siguiente**: validación pesada de `flake-eval` pendiente en GitHub Actions al empujar el commit; sin publicación, sin fusión a `main`, sin tocar releases/tags/Pages/`v0.4.2-m22`.


### Workstream F1 — candidatos privados coherentes, procedencia y S2 v2 privado (sesión 63, 2026-12-30)

- **Objetivo**: entregar candidatos privados firmados e inmutables coherentes B+D (aarch64/x86_64), resolver el desajuste de pin `termuxpkgs` y la deriva de generación en `repair-package`/candidato, corregir GEN-004/GEN-005, sentar procedencia de candidato (CI-001/CI-003/CI-012) y cualificar en privado `s2-adapt-v2.py` sin publicar ni fusionar a `main`.
- **Estado Git**: rama `fix/audit-snapshot-candidate-integrity`, worktree `/home/leonisauro/Develop/Termux/wt-f1-snapshot`; código `d53c63774b11162c75bede5f7ea31f84a0ba461e` + `bfde358f094189c2f483f0ae4725635898b75c66`; PR #11 (<https://github.com/Leonisaurov/termux-nix/pull/11>) abierto contra `integration/audit-dependency-native-runtime`, sin fusionar. `main` `071dcca5…`, integración `279bf4f3…` y tag `v0.4.2-m22` `5088563917c1ede8b7ed6cf00436c108faf3fb50` sin cambios; sin tocar snapshots/caché/bindings/Pages públicos.
- **Cambios**:
  - `scripts/candidate-provenance.py` y `ci/build-candidate-fixture.py`: metadato separado `candidate-info.json(.sig)` (no altera el manifiesto bootstrap schema 1), pin `termuxpkgs` del source commit, snapshot/flake/catálogo coherentes, paridad estricta y firmas de producción.
  - `ci/prepare-frozen-catalog.py`: deriva el `catalog.tsv` canónico del flake base publicado y filtra `packages.json` vivo a ese inventario; usado por fixture candidata, `repair-package.yml` y `s2-candidate-v2.yml` para evitar filas fantasma y altas vivas no publicadas sin recortar el inventario expuesto (`skipped=0`).
  - `scripts/qualification-pin.py` + `m22-declarative.yml`/`android-emulator.yml`: el pin `termuxpkgs` se resuelve desde la fuente del tag de release, no comparando el checkout con el snapshot instalado.
  - GEN-004: `scripts/prune-snapshots.py` ejecuta `--verify-nars` también en el retorno temprano rc=3 (re-run idempotente), preservando rc 0/2/3/4/5. GEN-005: rechaza retención negativa antes de mutar, conservando la semántica de retención cero; regresiones en `tests/test_remote_flake.py`.
  - S2 v2 privado: `--candidate-adapter-v2` en `scripts/s2-package.py`/`scripts/gen-flake.py`, `scripts/s2-verify.py --require-adapter-version 2`, `ci/s2-candidate-v2-recipe.py`, `scripts/s2-candidate-v2-bindings.py` y workflow reusable/dispatchable `s2-candidate-v2.yml` invocado vía `candidate-bootstrap.yml` (`mode=s2-candidate-v2`). Solo artefactos privados de Actions; v1 pública intacta (`s2/packages.json` sha256 `5e6e97b4…`, `scripts/s2-adapt.py` sha256 `c3345721…`; bindings públicos no modificados).
- **Fallos en `d53c637` y causa raíz**: los candidatos/repair fallaron porque el snapshot público tiene un `catalog.tsv` arm con 144 filas que su flake no expone y el índice APT vivo añade paquetes nuevos no publicados; `gen-flake --reuse-flake-tar` falla cerrado ante cualquier `skipped`. Corregido en `bfde358` con `prepare-frozen-catalog.py`; no se debilitó la validación ni se redujo el inventario expuesto del flake (arm 2928, x86 3064).
- **CI pesada sobre `bfde358` (todos success)**:
  - `lint` push `52735276569` y PR `52735286261` success.
  - `candidate-bootstrap` x86_64 `52735352023` y aarch64 `52735356865`: artefactos `candidate-bootstrap-x86_64-52735352023` (75 490 885 B, digest `sha256:0dfb93f1…`) y `candidate-bootstrap-aarch64-52735356865` (74 940 899 B, digest `sha256:2ee46a4c…`). Snapshots `136746d7…` / `d24fd231…`, `catalogId` `eea92db0…` / `4b359b50…`, bootstraps sha256 `bce927fc6699a05f87599073f6d2c07732e765ce85f767c0e04cf5939c566213` / `a08d00ee1d792459981f4ef091566ff9ba0fda0c3d6e127403b48c3d78cfc6f5`; `candidate-info.json` y `snapshot.json` firmados y verificados con `keys/catalog-metadata.pub.pem`; `SHA256SUMS` completo OK en ambos bundles.
  - `repair-package` `52735361266` (`arch=both`, `publish=false`) success: inventario 2928/3064, `skipped=0`, reparaciones `vim` reproducibles en dos builds independientes (`aarch64` narHash `sha256:1jz74wdv…`, `x86_64` narHash `sha256:1jxpr85k…`), sin referencias directas a S1 ni symlinks rotos/absolutos.
  - S2 v2 privado `52735366063` (aarch64) y `52735370187` (x86_64) success: `adapterVersion=2`, 12 paquetes, `s2Skipped=0`, dos builds reproducibles con store/estado frescos y sustituto desactivado, `privateOnly=true`, `published=false`, `notStable=true`, `stableRelease=false`, `publicBindingsModified=false`, `candidateAdapterSha256=13cb105cb06a68f44a6cacf1241ebf5a506f5feed6843df5c0ee83698e2029e8`. Bindings firmados: aarch64 sha256 `7c01d6490fe673bf9e5599a836a5b8be67c0a734990b54e74a0dbcf0555e9c72`, x86_64 `d7c9885c949dd7027bf4d2474a59aba96ee061407ca4260ca430753b67a24ded`; firmas Ed25519 verificadas OK.
- **Pruebas locales**: suite completa `python3 -m unittest discover -s tests` → **1410 OK (skipped=1)**; focalizadas de provenance/repair/S2/pin/declarative (32 OK y 60 OK en cortes previos); `py_compile`, `git diff --check`, YAML y `bash -n` de pasos modificados OK; reproducción local de generación congelada con `skipped=0` y S2 v2 12 paquetes en ambas arquitecturas.
- **Límites**: sin cambios de dispositivo físico en F1; sin Docker/QEMU/MicroVM/emulador local; no se relanzó la matriz pesada AVD/declarativa (el pin se cubrió con tests unitarios/estáticos); NPS-006 sigue STAGED; hueco 16 KiB abierto; S2 v2 solo privado sin publicar; no se declara readiness de release estable. **Siguiente**: revisión del propietario en PR #11 y, solo con autorización explícita, promoción/publicación.

### Workstream F2 — gobernanza de release y promoción cualificada (sesión 64, 2026-12-30)

- **Objetivo**: cerrar CI-001..CI-012 con política de release unificada, promoción cualificada, salvaguardas de publicación, contrato S2 v2 sin publicar y regresiones de comportamiento, preservando F1 y sin publicar ni fusionar.
- **Estado Git**: rama `fix/audit-snapshot-candidate-integrity` (PR #11 abierto, sin fusionar); implementación `0d414b7d6bc70fcc1c4e81ca7cb72ccfb8adf68d`; este bloque documental es el commit siguiente. `main` `071dcca5…`, integración `279bf4f3…`, F1 `7c35f1c2…`/`bfde358f…` y `v0.4.2-m22` intactos.
- **Cambios**:
  - `scripts/release-policy.py`: módulo central con inventario versionado (CI-011), modelo de estados y transiciones, `evaluate` firmado ligado a commit/digests/arch/generación/política (CI-003/005/008/011), `source-binding` (CI-001), `publication-decision` (CI-002/004), `classify_release_lookup`, `immutability`, `draft-state` (CI-006/004) y contrato `s2-v2-promotion` (sección 5).
  - `scripts/gh-release-state.py`: lookup fail-closed (solo 404+`Not Found` confirma ausencia).
  - `ci/android-neovim-functional-gate.sh` (integrado en `ci/android-fresh-p0.sh` y `p0-fresh-gate.yml`): gate funcional Neovim finito (CI-010).
  - Workflows: `promote-release.yml` reescrito (draft-first, firmas, binding, elegibilidad, inmutabilidad, lookup fail-closed); `pages.yml` sin trigger push y con `publish`+`publication_completed`+política; `publish.yml`/`build.yml`/`candidate.yml`/`repair-package.yml`/`s2-package.yml` con `publish` default false, dispatch explícito y política; `catalog.yml` dispatch con `publish=true`; `m22-declarative.yml`/`m22-s2-p1.yml`/`p0-fresh-gate.yml` sin default obsoleto (CI-007); `android-emulator.yml` clasifica PAGE_SIZE real y emite `environment-evidence.json` (CI-008); `s2-candidate-v2.yml` verifica contrato de promoción sin publicar.
  - `scripts/publish-cache.sh`/`scripts/publish-s2.sh`: `ensure_release` fail-closed, NAR S2 sin clobber y firmas de producción obligatorias fuera de política local aislada.
  - `scripts/candidate-provenance.py` (commit 40 hex exacto) y `scripts/candidate-manifest.py` (schema 2 con `source_commit`/`release_tag`, verify compatible con schema 1 histórico) (CI-012).
  - `tests/test_release_policy.py`: regresiones de comportamiento con fixture firmado real para todos los supuestos de la sección 7; `tests/test_candidate_manifest.py` y `tests/test_repair_package.py` actualizados.
- **Pruebas locales**: focalizadas `test_release_policy`, `test_repair_package`, `test_candidate_manifest`, `test_candidate_provenance`, `test_s2_candidate_v2`, `test_s2_packages`, `test_qualification_pin` → **83 OK**; `py_compile`, YAML, `bash -n` y `git diff --check` OK; suite completa ejecutada por lint de CI. Compatibilidad F1 verificada sin rebuild: `candidate-provenance.py verify` OK en `candidate-info.json` F1 x86_64/aarch64 (`bfde358f…`); `s2-v2-promotion` sobre bindings F1 aarch64 (`52735366063`) con evidencia nativa `unavailable` → rc=2, `constructed_private`, `promotionReady=false`, `publicationPerformed=false`, `publicBindingsModified=false`, `s2/packages.json` y `s2-adapt.py` sha256 intactos.
- **CI no publicante sobre `0d414b7`**: `lint` push `52824062991` success; `catalog` push `52824063011` success; `publish` dispatch `52825255240` (`publish=false`) validate success y jobs `publish/pages/verify` skipped; `pages` dispatch `52825250015` (`publish=false`) deploy skipped; `promote-release` dispatch `52825260738` (`publish=false`) promote skipped.
- **Evidencia**: `docs/evidence/workstream-f2-2026-12-30.md` (matriz CI-001..CI-012, modelo de estados, contrato S2 v2, salvaguardas, run IDs y límites).
- **Límites/siguiente**: sin merge a main, sin publicar releases/tags/assets/snapshots/bindings/Pages/caché, sin secretos exportados, sin dispositivo físico tocado. NPS-006 sigue STAGED; hueco 16 KiB abierto y requiere confirmación física; B13/B14/B2/Pacman sin cambios. Siguiente: revisión del propietario en PR #11 y solo con autorización explícita una promoción/publicación que aporte evidencia firmada completa.

### Workstream F3 — cualificación privada finita, transporte S2 v2 y política sobre candidatos reales (sesión 65, 2026-12-30)

- **Objetivo**: cerrar lo posible de la cualificación privada B+D+F, verificar aplicabilidad F1/F2, generar candidato schema 2 mínimo por la ruta firmada cambiada, habilitar transporte privado de NARs S2 v2 y evaluar política de release sobre candidatos reales, sin publicar ni fusionar.
- **Estado Git**: rama `fix/audit-snapshot-candidate-integrity`, base de producción `9871402939248a3d145312fab856a7e96c24b154` (workflow `s2-candidate-v2.yml` + test `test_s2_candidate_v2.py`), más este commit documental. `main` `071dcca5…`, integración `279bf4f3…`, tag `v0.4.2-m22` `5088563917c1` y PR #10/#11 intactos; nada fusionado ni publicado.
- **Aplicabilidad F1/F2**: delta F2 `0d414b7` afecta manifiesto/provenance schema 2, política y salvaguardas de publicación; generación de bootstrap/repair/S2 v2 sin cambios. Reutilizados candidatos bootstrap F1 (`52735352023`/`52735356865`), repair (`52735361266`) y bindings S2 v2 F1; verificados localmente `SHA256SUMS`, firmas Ed25519 de todos los componentes, `candidate-provenance.py verify` y `catalog.json` con `libandroid-spawn.runtimeDeps=["libc++"]`.
- **Schema 2 privado**: dispatch `candidate.yml` run `52830544884` (`347eab7`, tag `v0.4.3-m22-f3-schema2-20261230`) y run `52832010589` (`9871402`, tag `v0.4.3-m22-f3-final-20261230`, `publish=false`): schema 2, `source_commit=9871402939248a3d145312fab856a7e96c24b154`, `release_tag=tag`, `stable_release=v0.4.2-m22`, 10 fuentes; `candidate-manifest.py verify --pin --sig --repo` y firmas manifiesto/pin OK; publicación omitida. Manifiesto final sha256 `9521ba87…`, pin `f95233d9…`.
- **S2 v2 NAR privado**: añadido paso `nix-store --export` + índice `packages-<arch>.json` y upload privado en `s2-candidate-v2.yml` (sin `publish-s2.sh`), test actualizado; run aarch64 `52832005764` success con `adapterVersion=2`, 12 paquetes, reproducibilidad `ok=true`, bindings firmados sha256 `66e0dda7…` y export sha256 `879dfbdf…` (`SHA256SUMS` OK). 12/12 `outPath`/`drvPath` coinciden con bindings F1; bindings públicos v1 intactos. `s2-v2-promotion` rc=2 `constructed_private`, `nativeExecutionQualified=false`.
- **Política real**: `release-policy.py evaluate` con candidate-info F1 reales y evidencia limitada a casos observados en host (`--allow-local-dev`) → aarch64/x86_64 `qualification_incomplete`, `promotionEligible=false`, `stableReleaseReady=false`, motivos de casos Android obligatorios `unavailable`; `publication-decision` deniega push/no explícito/incompleto y `source-binding` verifica `v0.4.2-m22` contra `5088563917c1`.
- **Sesión física ejecutada (SM-G781U `ANON-DEVICE-01`, Android 13 aarch64, PAGE_SIZE 4096, SELinux enforcing, sin root/`pm clear`)**: firmas Ed25519 y `SHA256SUMS` del bundle F1 y export S2 v2 verificados en dispositivo; `termux-nix-bootstrap prepare --dest /data/data/com.termux/files/usr-f3` (firma production, sha `a08d00ee…`, frescura upgrade) e `install --swap --yes` rc=0 preservando B+D en `usr-f3`; procedencia `a08d00ee…`/`v0.4.2-m22-66-gbfde358`, flake embebido idéntico (`catalog.json` sha `83d23376…`, 2928 paquetes, `libandroid-spawn.runtimeDeps=["libc++"]`, `vim`/`neovim` repair en metadata; outPaths repair no realizados, sin ejecución funcional de editores). `nix-store --import` del export privado (26 paths); 12/12 `outPath` con `nix-store --verify-path` OK; matriz nativa 12/12 sin fallos/advertencias: intérprete `/system/bin/linker64`, `DT_RUNPATH` Android/store con dependencias presentes, sin glibc, sin wrappers shell, symlinks internos correctos; brotli/dos2unix/pigz/ripgrep/sl/zip OK y `dlopen` OK en las 6 librerías; `matrix.json` sha `054adae1…`. Rollback rc=0 al B+D (`01600cbd…`, `v0.4.2-m22-62-g20df428`), `$PREFIX-n`/`bd-flake`/`tn-bd-src` intactos, limpieza de `usr-f3` y `$HOME/f3-qual`, ~1.3G libres. Logs en `docs/evidence/workstream-f3-2026-12-30-physical/`.
- **Pruebas locales**: `test_s2_candidate_v2` 8 OK; `py_compile`, YAML y `git diff --check` OK; verificación de firmas/hashes/procedencia descrita arriba.
- **Evidencia**: `docs/evidence/workstream-f3-2026-12-30.md` y logs crudos en `docs/evidence/workstream-f3-2026-12-30-physical/`. Límites: NPS-006 STAGED; 16 KiB BLOCKED; sin evidencia firmada de producción completa; casos no ejercitados (Neovim funcional, emulador 4 KiB, fresh-install/migration/S2 v1 compat, x86_64 nativo) siguen sin acreditar; `nativeExecutionQualified=false`; no readiness de promoción estable ni publicación.

### Integración final B+D+F en `main` (sesión 66, 2026-12-30)

- **Objetivo**: integrar en `main` el código B+D+F revisado (PR #11 y PR #10) con merges normales, salvaguardar publicación en push/PR, sincronizar `main`, verificar CI no publicadora y registrar SHA/evidencia final sin promover release estable ni tocar distribución pública.
- **Estado Git final**: `main` = `d4f138198f830d2884672afdf78d2a692289ec4e` (local y remoto tras este bloque documental, que será el commit siguiente). PR #11: merge commit `b1ac7f9c3bacc8bda3d48699f8e3ac8302182f91` en `integration/audit-dependency-native-runtime` (padres `279bf4f372318da69ec107eb90cd21b3c0a0f0c5` + `7f638c555e4ef8595402b2ff6884314b408adb99`). PR #10: merge commit `d4f13819…` en `main` (padres `071dcca5b8df755ff1d1cbbe398d38aca4c5e46e` + `b1ac7f9c…`). Historia B+D+F preservada; ramas de desarrollo intactas; sin squash/rebase/force-push. PRs #8/#9 abiertos, integrados vía PR #10.
- **Verificación**: árbol `b1ac7f9c…^{tree}` = `7f638c5^{tree}` = `93712d108262282237c29d88879f67d60f336324`; ancestros B+D (`279bf4f3…`), F (`7f638c5`) y F3 producción (`98714029…`) presentes en integración y en `main`.
- **Salvaguarda añadida**: `.github/workflows/catalog.yml` job `release` condicionado a `workflow_dispatch` o `schedule` (nunca `push`/`pull_request`), con test en `tests/test_ci_plan.py` (commit `7f638c5`). Preflight de todos los workflows: `build.yml`/`s2-package.yml`/`publish.yml`/`pages.yml`/`promote-release.yml` mantienen dispatch explícito y `publish=true`; en runs push los jobs de mutación quedan skipped.
- **CI pre-merge `7f638c5`**: `lint` push `52847242730` success, lint PR `52847249922` success; `catalog` push `52847242841` success (`catalog`/`release` skipped); `flake-eval` push `52847242752` success.
- **CI post-merge `d4f1381`**: `lint` `52848525673` success; `catalog` `52848525722` success (`validate`/`check` OK, `catalog`/`release` skipped); `flake-eval` `52848525671` success (x86_64/aarch64); `s2-package` `52848526042` success (`validate` + `build x86_64/aarch64`, `pages` skipped).
- **Pruebas locales**: `test_release_policy test_candidate_manifest test_candidate_provenance test_s2_candidate_v2 test_ci_plan test_p0_fresh_gate test_android_update_flow` → **90 OK**; `git diff --check` OK. No se ejecutó cualificación pesada nueva ni Docker/QEMU/MicroVM/emulador local; no se modificó el dispositivo.
- **Distribución pública**: `v0.4.2-m22` = `5088563917c1ede8b7ed6cf00436c108faf3fb50` y sus 11 assets (2026-12-26) intactos; sin releases/tags/assets/snapshots/bindings/Pages nuevos o reemplazados; sin secretos exportados. `main` remoto `d4f1381`; integración `b1ac7f9c…`; F `7f638c5`.
- **Límites/siguiente**: NPS-006 STAGED/Recipe v4 pendiente; B22 16 KiB pendiente/BLOCKED; PERF-005 diferido a Workstream E; Workstream E y G no iniciados; S2 v2 privado (aarch64 físico 12/12) sin promoción pública; casos no ejercitados (Vim/Neovim funcional, emulador 4 KiB, fresh-install/migration/S2 v1 compat, x86_64 nativo) y firma de producción de evidencia siguen pendientes; `qualification_incomplete`, `promotionEligible=false`, `stableReleaseReady=false`. **No se concedió elegibilidad de release estable.** Evidencia detallada en `docs/evidence/integration-audit-bd-2026-12-29.md` §10.

### Workstream E — rendimiento y eficiencia (sesión 67, 2026-12-30)

- **Objetivo**: implementar y cualificar los cuatro hallazgos restantes de rendimiento — PERF-001, PERF-002, PERF-004 y PERF-005 — preservando los contratos A+B+C+D+F, sin publicar ni fusionar.
- **Estado Git**: rama `fix/audit-profile-performance`, worktree `/home/leonisauro/Develop/Termux/wt-workstream-e`, commit de producción `8f2e2d508d8af1239032eec7dc92987a69ea5e5f`; PR #12 (<https://github.com/Leonisaurov/termux-nix/pull/12>) abierto y sin fusionar. `main` remoto `1455ce0b432e95450f163e7e660fa8e2592c32fc`; `v0.4.2-m22` `5088563917c1ede8b7ed6cf00436c108faf3fb50`. Sin merge/push a `main`, sin release/tag/assets/snapshots/bindings/Pages nuevos o modificados, sin Docker/QEMU/MicroVM/emulador local y sin tocar el teléfono físico.
- **PERF-001 (FIXED source)**: `scripts/termux-nix-closure.py` añade el subcomando `closure` con caché por hash de `(schema, store real, sha256 catalog.tsv, conjunto exacto de raíces)`, payload con checksum, huella de raíces y validación de existencia de rutas. `run_closure_plan` en `scripts/termux-nix-profile-hook` reutiliza la caché exacta; una adición pura reutiliza el cierre previo y consulta solo las raíces añadidas; retiradas, reemplazos, altas/bajas mezcladas, caché ausente/corrupta/incompleta o catálogo distinto hacen fallback al cierre completo. Las consultas se trocean en chunks (≤512 raíces, ≤65536 B). El planificador B (proveedores virtuales/búsqueda acotada) y las referencias inmutables D se ejecutan igual; el plan no se cachea.
- **PERF-002 (FIXED source)**: el shim embebido `write_alternatives_shim` en `scripts/termux-nix-activate` mantiene la ruta `$PREFIX/bin/update-alternatives`, el marcador y el formato `alternatives.{tsv,current}`; ahora localiza Python3 y ejecuta una implementación única que parsea el registro una vez por invocación y construye índices por maestro/esclavo. `refresh()` y `cleanup_orphan_slaves()` son lineales y preservan prioridades, desempate, selección manual/auto, esclavos compartidos, huérfanos, entradas de usuario, lock por PID, ficheros atómicos y rollback. Paridad old/new en 28 operaciones consecutivas (`EQUIVALENT`).
- **PERF-004 (FIXED source)**: `run_maint()` usa captura en streaming con presupuesto de bytes (default 65536; `TERMUX_NIX_MAINT_OUTPUT_BUDGET`), retención acotada cabecera+cola, marcador explícito `salida de mantenimiento truncada…`, detección de errores enmascarados sobre todo el flujo, `PIPESTATUS[0]` para el rc real, fallo cerrado si el filtro falla, y limpieza de temporales. Implementado en `maint_invoke` + `mode_capture` del helper embebido `_nix_activate.py`, con fallback awk equivalente cuando `TERMUX_NIX_ACTIVATE_PYTHON=0`. No bloquea tuberías; preserva timeout, señales, rollback y estados `failed`/`failed-masked`.
- **PERF-005 (FIXED mechanism; native rebuilt in CI)**: el parche `packages/nix/0008-termux-profile-hook.patch` añade al `CmdProfileAdd` nativo el flag repetible `--remove-element <nombre-o-store-path>` que retira elementos del `ProfileManifest` antes de añadir, todo con un único `updateProfile()` y una sola generación (se conservan lock, activación y corrección H-001 del rollback). `termux-nix-profile-hook` (`run_closure_plan`) y `termux-nix` (`pkg_install_modern`, `pkg_upgrade_modern`, `pkg_reinstall_modern`) lo usan cuando hay retiradas+altas del plan; si solo hay una parte mantienen la operación simple. `packages/nix/build.sh` pasa a `TERMUX_PKG_REVISION=4` y marcador `termux-nix-build m13 revision 4`. `docs/PATCHES.md` actualizado.
- **Benchmark emparejado**: `python3 tests/bench_workstream_e.py --root <checkout> --out <json> --sizes 10,50,100,250,500`; evidencia en `docs/evidence/workstream-e-2026-12-30/bench-baseline.json` (git_head `1455ce0…`) y `bench-candidate.json` (git_head `8f2e2d5…`).
  - PERF-001: 501 raíces → 1 raíz consultada en adición pequeña; no-op 1 → 0 consultas; (wall sintético no mejora por coste fijo del harness, se reporta sin afirmar mejora de tiempo).
  - PERF-002: aperturas del registro 2001 → 1 (500 maestros, 286.99 s → 0.25 s); 505 → 1 (500 esclavos/candidato, 75.27 s → 0.22 s); 10/50/100/250 también mostrados en la evidencia.
  - PERF-004: 1 MiB / budget 4096: replay 1 049 191 B → 4 919 B, pico temporal 1 048 516 B → 4 364 B, truncado explícito, error tardío sigue `failed-masked`; `exit 7` sigue `failed`.
  - PERF-005: 2 mutaciones/2 generaciones → 1 mutación/1 generación en todos los tamaños; resultado final con `new_dep`/`new_app` y sin `old_dep`.
- **Pruebas locales**: `python3 -m unittest discover -s tests -v` → **Ran 1450 tests in 621.722s, OK (skipped=1)**. Focalizadas: `test_closure_plan` 32 OK (incl. 7 de caché de cierre), `test_m13_profile` 64 OK, `test_activation`+`test_maint_parity` 140 OK, `test_m21_m22_upgrade`+vida/integridad/rollback/fault 54 OK, `test_activation_perf`+native_ux+compat_gate+tools_payload 31 OK. `py_compile`, `bash -n`, `sh -n` del shim, `git diff --check` OK.
- **CI no publicadora sobre `8f2e2d5`**: `lint` push `52860593770` success; `lint` PR `52860768103` success; `build` push `52860593766` success; `build` PR `52860767972` success (x86_64/aarch64, Validate ELF OK); `bootstrap-parity-qual` dispatch `52862277856` success (x86_64/aarch64). Artefactos `nix_2.36.0-4_{x86_64,aarch64}.deb` descargados y verificados: `strings` de `usr/bin/nix` contiene `remove-element` y la descripción del flag; sha256 `a108206f6c9c8a86366122fd39a9690dc3e752964fa25636ca1bda7e0289bebf` (x86_64) y `5edd58fc0860460a18edf46978cd6af22e49d815bd660c823ffabdf133617810` (aarch64).
- **Evidencia y límites**: `docs/evidence/workstream-e-2026-12-30.md` (disposición, causas raíz, mediciones, CI, plan físico). No se ejecutó la validación física del binario Nix revisión 4 en el teléfono; queda planificada y requiere autorización separada. NPS-006 sigue STAGED/Recipe v4; limitación 16 KiB sin cambios. PR #12 abierto para revisión; sin merge ni promoción automática.

### Workstream E — cualificación física nativa y fusión en `main` (sesión 68, 2026-12-31)

- **Objetivo**: completar la sesión física finita sobre SM-G781U con el artefacto Nix revisión 4 reconstruido en CI, verificar PERF-001/002/004/005 en entorno real, restaurar el entorno previo y fusionar condicionalmente PR #12 con un merge commit normal.
- **Estado Git**: PR #12 (`fix/audit-profile-performance`, head `bfacbd5d8ef5436adcb5d4d1f7f234f0f3942cf0`) fusionado en `main` con merge commit `3caaefa562c0168f6daefa0cae220287dbc6178d` (padres `1455ce0b432e95450f163e7e660fa8e2592c32fc` + `bfacbd5d…`); rama conservada; sin squash/rebase/force-push. Producción de Workstream E `8f2e2d508d8af1239032eec7dc92987a69ea5e5f`; evidencia física `e967c5edbfcbcb25a269517b678929fb59fe8065` y `bfacbd5d8ef5436adcb5d4d1f7f234f0f3942cf0`. `v0.4.2-m22` permanece en `5088563917c1ede8b7ed6cf00436c108faf3fb50` (11 assets, 2026-12-26).
- **Artefacto verificado**: `nix_2.36.0-4_aarch64.deb` del run CI `52860767972` (`headSha=8f2e2d5`), sha256 `5edd58fc0860460a18edf46978cd6af22e49d815bd660c823ffabdf133617810`; `usr/bin/nix` ELF aarch64 Android 24 sha256 `9d8af7e19d6a1961487a16a8bce3d41e34756c619c94f34ad763e7a826b4e7b6`; `strings` contiene `remove-element` y su descripción; registrado en el store real como `qyzyf6gqv2l37lvjafl4xir3pgg843b0-nix-2.36.0-termux` (`pkg=nix`, `version=2.36.0-4`, `arch=aarch64`, `nix-store --verify-path` rc=0). `nix profile add --help` en el dispositivo mostró `· --remove-element element`.
- **Scripts desplegados (hashes verificados)**: `termux-nix f78e6252e7899a2dcd89c717bc03a61a336a8f582162ca093c5a06d475ab6e2b`, `termux-nix-activate 00758221d4f8b153dcf2490c22d1314407c90d888a9874a893f69744a9a81813`, `termux-nix-closure.py 680fdcb1f1cd925072ee022853eb36d8c067d39b8418aa34130c2de0e61855a9`, `termux-nix-profile-hook c269919c18a47c15acb02ff459535e8d8b6ade08fcd3219f1bf9540184deaf21`.
- **Dispositivo y aislamiento**: SM-G781U `ANON-DEVICE-01`, Android 13 SDK 33, `arm64-v8a`, `PAGE_SIZE=4096`, kernel `4.19.113` aarch64, uid `u0_a780`, vía ADB + Termux Bridge. Se usó el prefijo/perfil controlados `$HOME/we-qual/sandbox/usr` sobre el store real y el binario nativo real; el perfil real de 109 elementos y el prefijo real no se mutaron durante las pruebas. Respaldo previo en `$HOME/we-qual/backup`.
- **Resultados físicos**:
  - **PERF-001**: calentamiento full `roots_total=22`, `roots_submitted=22`, `query_invocations=1`; adición pequeña `newroot` → `mode=incremental-add`, `roots_total=23`, `roots_submitted=1`, `query_invocations=1`, `cache_hit=true`, `duration_s=0.132957`, `default-5-link` nuevo y fichero activado; no-op → `mode=cache`, `query_invocations=0`, `roots_submitted=0`, `duration_s=0.007775`, sin nuevos `default-*-link`; borrado de `closure-cache` → `mode=full`, `roots_submitted=23`, `query_invocations=1`, sin generación nueva; reemplazo `newroot`→`replacement` → `mode=full`, `roots_submitted=23`, `query_invocations=1`, manifiesto correcto (`newroot_present=false`, `replacement_present=true`, `dep1_present=true`). Tiempos de pared de los comandos (incluyendo activación real): adición `28.597971865 s` (`timing: total 10.212 s` del motor), no-op `20.411652024 s` (`timing: noop_check 0.960 s`), invalidación `21.114161607 s`, reemplazo `29.025258791 s`.
  - **PERF-005**: añadido `weperf-app` con referencia NAR a `weperf-dep 2.0` y `control/depends: weperf-dep (>= 2.0)`, estando activo `weperf-dep 1.0` como dependencia automática. El wrapper nativo registró la llamada padre `profile add … app` y exactamente una llamada reconciliadora `profile add … --remove-element <dep1> -- <dep2>` (0 `profile remove`), salida nativa `removing 'termux-weperf-dep'`, hook `plan S1: reconciliando 1 retiradas y 1 altas en una generación`, `default-5-link` → `default-7-link` (intermedia `default-6-link` retirada), 24 elementos finales con `app` y `dep2`, sin `dep1`, 20 bases y `zlib` canónico preservados, `app-dep-ref.txt` apuntando a `dep2`, `activation.current` coincidente con el perfil. Rollback nativo `nix profile rollback` rc=0 en `15.095538215 s`, `switching profile from version 7 to 5`, perfil y `activation.current` en `bqvrv3v1fnsmiy00vwpxck0lj0mpjv3g-profile`, manifiesto de 23 elementos con `dep1` y `newroot` y sin `app`/`dep2`. Locks libre (`flock -n`) y sin deadlock.
  - **PERF-002**: shim Python nuevo en `$HOME/we-qual/sandbox/usr/bin/update-alternatives` sha256 `94655021170fdabd37246e497b439f797dcb921fe939db0c4dc5efaf78464af1`; secuencia `--install` de dos candidatos/prioridades 10/20, `--set`, `--auto`, `--query`, `--remove` del activo (fallback y esclavo), `--remove` final (maestro/público/esclavo huérfano limpios) y fichero regular de usuario preservado (`PERF2_OK`).
  - **PERF-004**: fixtures controlados con línea de 8200 B sin newline final: caso con `Traceback` → rc=1, `failed-masked`, stderr `1819` B, `8235` B totales con presupuesto `1024`, marcador de truncado, 0 temporales; caso exitoso → `ok`, stderr `1501` B, truncado, `MASKED=0`, fichero activado; captura directa de 8192 B → salida `1167` B (1024 B de payload = 512+512, más 143 B de marcador) y estado `83` B.
- **Restauración y estado final**: enlaces `bin/nix*` y `lib/libnix*.so` devueltos a `n2fr2xq364bch8i36vb26dyv5zlfyhjc-nix-2.36.0-termux` (Nix 2.36.0-3); scripts restaurados a hashes iniciales (`6ce3c45a…`, `3321582b…`, `82c2884f…`, `484a579d…`); `update-alternatives` original `dbe1664e…`; perfil real `default-2-link` → `hqkqci173m2sxkiqb05687k6jkmpd80v-profile`, 109 elementos, `activation.current` vacío, sin `closure-cache`; paths rev4 y sintéticos eliminados del store (`31.4 MiB` liberados), temporales `/data/local/tmp/we-*` retirados. Quedan solo `$HOME/we-qual/{backup,logs}` (1.7 MiB).
- **Incidencias durante la sesión y resolución**:
  - Algunas invocaciones largas de `tx exec` agotaron su timeout aunque la operación remota sí terminó (p. ej. adición y reemplazo del perfil controlado); se verificó por logs/estado en el dispositivo y se repitieron las lecturas con comandos separados. No afectó al perfil real ni al resultado de las operaciones.
  - El primer intento de añadir `weperf-app` con `nix-store --add-fixed` no registró la referencia NAR a `dep2`; se corrigió construyendo el paquete con una derivación Nix real (`nix-build`), verificando `nix-store --query --requisites` incluyera `dep2` antes de usarlo.
  - La primera invocación directa del helper `capture` sin redirección de stdin quedó esperando EOF del puente; se ejecutó con `< input.txt`, obteniendo la medición determinista.
- **CI no publicante**: pré-merge producción `8f2e2d5`: lint push `52860593770` success, lint PR `52860768103` success, build push `52860593766` success, build PR `52860767972` success, bootstrap-parity-qual `52862277856` success; head final rama `bfacbd5`: lint push `52881854509` success, lint PR `52881860906` success, build PR `52881860859` success; post-merge `3caaefa`: lint push `52884337707` success, build push `52884337630` success. Todos no publicantes; sin cambios en releases, snapshots, bindings, tags, Pages o caché públicos.
- **Evidencia**: `docs/evidence/workstream-e-2026-12-30.md` y `docs/evidence/workstream-e-physical-2026-12-31/` (27 ficheros de logs crudos). Límites preservados: NPS-006 STAGED/Recipe v4, hueco 16 KiB Android, elegibilidad de release estable no concedida. Baseline de código para Workstream G en `main`: `3caaefa562c0168f6daefa0cae220287dbc6178d` (más este bloque documental).

### Workstream G — robustez general y manejo de errores (sesión 69, 2026-12-30)

- **Objetivo**: cerrar los tres hallazgos restantes de la auditoría consolidada
  (TN-002 JSON malformado/entrada inválida, TN-004 propagación de errores de
  filesystem, GEN-001 expansión no intencional de pathname en PATH) sin
  reabrir workstreams A-F, NPS-006, H-006 ni el hueco 16 KiB.
- **Estado Git**: rama `fix/audit-general-robustness`, worktree
  `/home/leonisauro/Develop/Termux/wt-workstream-g`; código
  `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`; PR #13
  (<https://github.com/Leonisaurov/termux-nix/pull/13>) abierto sin fusionar.
  Baseline remoto `main`
  `8f922218c86af3a87806e5967f984dadd5adbe44`; `v0.4.2-m22`
  `5088563917c1ede8b7ed6cf00436c108faf3fb50` intactos.
- **Fallos y causa raíz**:
  - `scripts/termux-nix` `profile_load` ejecutaba el parser JSON en sustitución
    de proceso (se perdía su rc) y hacía `except Exception: data = {}`; los
    llamadores usaban `profile_load || true`. JSON inválido equivalía a perfil
    vacío, podía saltar el guard `Essential` y hacer creer que no había paquetes
    instalados.
  - `scripts/termux-nix-closure.py` `snapshot_manifest` capturaba toda excepción
    y escribía un snapshot vacío con rc 0; las lecturas/walks de snapshot y
    metadata podían ocultar errores, y `_closure_catalog_fingerprint` usaba el
    literal `"unreadable"` como huella de caché.
  - `scripts/termux-nix-env.py`: `_read_json_snapshot` devolvía `None`,
    `_recover_transaction` borraba un `tx.json` corrupto, `cmd_show` lo
    presentaba como `(sin spec)` y `cmd_list` como lista vacía; el spec no
    rechazaba UTF-8 inválido, claves duplicadas ni `schema: true`.
  - `scripts/termux-nix-bootstrap` `freshness_classify` clasificaba un
    `bootstrap-artifact.json` instalado corrupto como `initial`, y
    `cmd_prepare` hacía `2>/dev/null || printf 'initial'`, pudiendo autorizar un
    downgrade.
  - `scripts/termux-nix-migrate-profile.py` asumía objeto JSON sin comprobarlo
    y fallaba con `AttributeError` en elementos no-dict; `termux-nix-maint-compat.py`
    caía al journal ante manifest malformado; `termux-nix-reconcile.py`,
    `termux-nix-profile-hook`, `termux-link.py` y los lectores de metadata
    (`repo-sources.py`, `repo-sync.py`, `candidate-provenance.py`,
    `candidate-manifest.py`, `release-policy.py`, `catalog-checkpoint.py`,
    `pilot-checkpoint.py`, `site-data.py`, `validate-pages-cache.py`,
    `prune-snapshots.py`, `gen-remote-flake.py`) tenían lecturas JSON/UTF-8
    sin diagnóstico controlado o fallbacks silenciosos.
  - `termux-nix-activate` `_iter_find` ignoraba el rc de `find`; `_load_manifest_map`
    devolvía `{}` ante `OSError`; `iter_gen_files` ignoraba `OSError`; el shim
    de alternativas trataba un registro ilegible como vacío.
  - `termux-nix-bootstrap` `check_links`/tipos especiales/setuid usaban
    `2>/dev/null`/`|| true`; `profile_current_path` y `resolve_link` del hook
    no acotaban la cadena de enlaces.
  - `scripts/profile-d-zz-termux-nix.sh` hacía `IFS=:; for _d in ${PATH-}`: la
    expansión de pathname seguía activa y expandía `*`, `?`, `[...]` literales
    de PATH contra el filesystem.
- **Cambios**:
  - TN-002: JSON estricto local (sin claves duplicadas ni NaN/Infinity) y
    validación de tipo/estructura en los lectores indicados; `profile_load`
    valida `nix profile list --json` y `profile_load_or_empty` solo permite
    perfil vacío si el fichero de perfil no existe; los caminos post-mutación
    revierten el perfil si la relectura falla. `termux-nix-bootstrap` distingue
    `missing`/`corrupt`/`unknown` y rechaza `corrupt` incluso con
    `--allow-downgrade`. `termux-nix-env` conserva `tx.json`, valida
    spec/historial antes de mutar y hace visibles los errores en `show`/`list`.
    Se preservan el manifiesto firmado A, la validación de fuentes B/GEN-006 y
    los schemas de procedencia/cualificación F.
  - TN-004: `os.walk(..., onerror=...)` fail-closed en closure, maint-compat,
    reconcile y validate-pages-cache; `_iter_find` y `find` bash de activación
    fallan ante error de recorrido; bootstrap falla si `find` falla; lecturas de
    metadata/control/journal/registro de alternativas fallan con diagnóstico;
    escrituras atómicas/comprobadas en snapshot de cierre, registry, reconcile
    y site-data; fallos de restauración/limpieza conservan evidencia de
    transacción. `closure_query` desactiva lectura/escritura de caché si la
    inspección del catálogo falla (`None`), y mantiene como best-effort
    explícito las cachés derivadas no autoritativas. Resolución de enlaces
    acotada a 40 saltos.
  - GEN-001: bucle con parameter expansion (`_rest=${PATH-}`, `%%:*`, `#*:`)
    sin globbing, sin modificar `IFS` ni opciones, sin procesos externos;
    preserva orden, filtros, espacios, duplicados, comodines literales, PATH
    ausente y descarte de entradas vacías.
- **Pruebas locales**:
  - Suite completa:
    `TMPDIR=/home/leonisauro/Develop/.tmp/wt-workstream-g-tests tcr -r 128M -c 4 -m 3G python3 -m unittest discover -s tests -q`
    → **Ran 1493 tests in 923.311s, OK (skipped=1)**.
  - Batería focalizada G (65 tests: PATH, closure malformed/unreadable, env,
    hook, maint, reconcile, link, repo-sources, pages-cache, activación):
    **Ran 65 tests in 29.139s, OK**.
  - `python3 -m py_compile scripts/*.py tests/*.py`, `bash -n` de scripts
    shell modificados, `sh -n scripts/profile-d-zz-termux-nix.sh` y
    `git diff --check`: OK.
  - Nota: con `TMPDIR` en el tmpfs `/tmp` del host, una ejecución previa falló
    solo por `OSError: [Errno 122] Disk quota exceeded` en el fixture de
    15 000 ficheros de `test_activation_perf`; repetida en disco pasó completa.
    En una ejecución competitiva de 2 hilos el umbral de tiempo de ese test
    tampoco se cumplió; aislado pasó (`Ran 1 test in 23.705s OK`) y la suite
    final con 4 hilos pasó.
- **CI no publicante sobre `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`**:
  - `lint` push `52903519311`: **success**.
  - `lint` pull_request `52903567096`: **success**.
  - `catalog` push `52903519380`: **success** (`validate`/`check` success,
    `catalog`/`release` skipped; sin publicación).
  - `bootstrap-parity-qual` dispatch `52905361830`: **success** (qualify
    x86_64 y aarch64).
- **Validación física acotada (2026-12-31)**: con el teléfono físico conectado
  y autorizado por el usuario, se extrajeron los scripts de `be97432` en
  `$HOME/wg-qual/scripts` y se ejecutaron 28 + 3 comprobaciones remotas vía
  `tx exec` en SM-G781U `ANON-DEVICE-01` (Android 13, aarch64, Python 3.14.11,
  bash 5.3.20): **31 PASS / 0 FAIL**. Cubrió GEN-001 en bash/sh, rechazo de
  JSON inválido de `termux-nix`/closure/env/bootstrap, recorrido ilegible y
  catálogo ilegible en closure, manifiestos corruptos en maint-compat/reconcile,
  journal malformado de termux-link, generación ilegible en `termux-nix-activate`
  y registro ilegible del shim `update-alternatives`, con conservación del
  registro/journal. Los directorios temporales se limpiaron; el prefijo y perfil
  reales quedaron sin cambios (`default-2-link`, mismos `stat` antes/después).
  Logs y scripts en `docs/evidence/workstream-g-physical-2026-12-31/`.
- **Límites**: no se ejecutaron Docker/QEMU/MicroVM/AVD/emulador local; no se
  requirió rebuild nativo de Nix (sin cambios en `packages/nix` ni parches C++).
  NPS-006 sigue STAGED/Recipe v4; hueco 16 KiB abierto; no se concedió
  elegibilidad de release estable. PR #13 abierto para revisión del propietario,
  sin merge ni promoción automática.
- **Evidencia**: `docs/evidence/workstream-g-general-robustness-2026-12-30.md`
  (§10) y `docs/evidence/workstream-g-physical-2026-12-31/` (logs crudos).

### Integración final de Workstream G y cierre consolidado A–G (sesión 70, 2026-12-31)

- **Objetivo**: verificar las referencias remotas, hacer el preflight de publicación,
  fusionar condicionalmente PR #13 con merge commit normal, sincronizar `main`,
  monitorizar CI post-merge no publicante y registrar el cierre acumulado A–G sin
  iniciar Recipe v4 ni mutar la distribución pública.
- **Referencias verificadas antes del merge**:
  - `main` remoto `8f922218c86af3a87806e5967f984dadd5adbe44`.
  - Rama `fix/audit-general-robustness` `f8ec3a1c4bfa8080717f14005c996051c7a596d2`;
    PR #13 `OPEN`, `MERGEABLE`, `CLEAN`, base `8f92221…`, head `f8ec3a1…`.
  - Producción G `be97432c5388e6f13ca9d6d7f3d2818f2c53fa6d`; checkpoints
    documentales `8b8458094242d5066fc781ada75ff21e9bfdd67e` y `f8ec3a1c4bfa8080717f14005c996051c7a596d2`.
  - `git log --stat be97432..f8ec3a1` confirmó que los dos commits posteriores
    a producción solo tocan `HANDOFF.md`, `PROGRESS.md` y
    `docs/evidence/workstream-g-*` (6 ficheros documentales/evidencia).
  - `v0.4.2-m22` en `5088563917c1ede8b7ed6cf00436c108faf3fb50`.
- **Preflight de workflows** (`scripts/ci-plan.py --git-range
  8f92221..f8ec3a1 --format summary` + inspección de `.github/workflows/*.yml`):
  - `build: False`, `catalog: allow_build=False`, `cache auto: False`; el diff
    de G son 48 ficheros (22 scripts, 20 tests, 4 de evidencia, 2 documentos).
  - Únicos workflows con trigger `push` coincidente: `lint.yml` (todo push) y
    `catalog.yml` (paths `scripts/catalog-checkpoint.py`,
    `tests/test_catalog_checkpoint.py`).
  - `catalog.yml` en `push` ejecuta solo `validate` y `check` con permisos
    `contents: read`; `catalog`/`release` no pueden ejecutarse en push
    (`allow_catalog_build=false`; `release` exige `workflow_dispatch` o
    `schedule`). `publish.yml`, `pages.yml`, `promote-release.yml`,
    `build.yml`, `s2-package.yml` y `catalog.yml` exigen dispatch explícito y
    `publish=true` (más política de elegibilidad en promoción).
  - `build.yml`, `flake-eval.yml` y `s2-package.yml` no coinciden con ningún
    path cambiado; `bootstrap-parity-qual.yml` y `candidate-bootstrap.yml` solo
    disparan en push a `fix/bootstrap-catalog-derivation-parity`; el resto son
    `workflow_dispatch`/`workflow_call`. Los schedules preexistentes (`catalog`
    03:17 UTC y `repo-sync` 04:43 UTC) no se disparan por push y no se tocaron.
  - No se ejecutó ninguna mutación pública para probar salvaguardas.
- **Verificación local ligera antes del merge** (worktree G, árbol idéntico al
  head del PR):
  - `python3 -m unittest tests.test_profile_path
    tests.test_closure_plan.ClosureInputRobustnessTests
    tests.test_closure_plan.ClosureQueryCacheTests.test_unreadable_catalog_disables_closure_cache
    tests.test_m22_env tests.test_m13_profile.ProfileJsonRobustnessTests
    tests.test_m13_profile.HookTests.test_hook_rechaza_json_invalido_de_profile_list_y_revierte
    tests.test_termux_link tests.test_repo_sources.MetadataRobustnessTests
    tests.test_pages_cache tests.test_activation_cache_integrity
    tests.test_ci_plan tests.test_release_policy -q`
    → **`Ran 122 tests in 23.908s` / `OK`**.
  - `SHA256SUMS` de la evidencia física G verificado: los cuatro ficheros
    (`device-check.log`, `device-check-activate.log`, `device-check.sh`,
    `device-check-activate.sh`) devuelven `OK`. Los dos `.log` estaban en el
    worktree G pero ignorados por `.gitignore` (`*.log`); se incorporaron al
    checkout canónico para que la evidencia referenciada por `SHA256SUMS` esté
    presente en `main`.
- **Merge ejecutado**:
  - `gh pr merge 13 --repo Leonisaurov/termux-nix --merge` → exit 0.
  - Merge commit `2e107550d8b1dc26a54e2115af12a1ccba881f7e`, padres
    `8f922218c86af3a87806e5967f984dadd5adbe44` +
    `f8ec3a1c4bfa8080717f14005c996051c7a596d2`; `mergedAt=2026-12-31T06:50:41Z`;
    estado PR `MERGED`. Sin squash, rebase ni force-push; rama original
    preservada en `f8ec3a1…`.
  - `git fetch origin --prune` + `git merge --ff-only origin/main` → `main` local
    en `2e10755…`, sincronizado con `origin/main`; árbol idéntico a
    `f8ec3a1…` (`2fd5881ce235be2c22d8c7a2b9b9b203dcca4467`).
- **CI post-merge no publicante sobre `2e107550…`**:
  - `lint` push `52918809871`: **success** (job `shell` 10m30s; syntax check,
    unit tests y ShellCheck OK).
  - `catalog` push `52918809903`:
    - Intento 1: **failure** en el job `check`, paso «Comparar índice remoto con
      el estado publicado», salida literal:
      `verify-termux-index: SHA256 de Packages (7d7c8166d062db13ba04a549725c50fc08d9187eca837cdc6bb53191d66f67d4) != el del InRelease firmado (64e8f9ae6e13124a53df77b58d751a9b5bc7ae8b5238b68e71729185fb97acf5)`.
      Causa: desajuste transitorio del índice upstream de Termux
      (`packages-cf.termux.dev`); `scripts/verify-termux-index.sh` y
      `scripts/termux-apt-to-nix.py` no cambiaron en G y no hubo cambio de
      código entre intentos. `validate` sí había pasado; `catalog` y `release`
      quedaron skipped.
    - Intento 2 (`gh run rerun 52918809903 --failed`): **success**; jobs
      `validate` y `check` success, `catalog` y `release` **skipped**. Sin
      publicación ni mutación pública.
- **Distribución pública verificada**: `v0.4.2-m22` sigue en
  `5088563917c1ede8b7ed6cf00436c108faf3fb50`, con 11 assets y fecha de
  publicación `2026-12-26T23:14:26Z`; sin releases/tags/snapshots/bindings/
  cachés públicos/Pages nuevos o reemplazados por la integración. No se
  ejecutaron Docker/QEMU/MicroVM/AVD/emulador local ni se tocó el teléfono
  físico.
- **Cierre consolidado A–G (registrado en `HANDOFF.md`)**: 76 entradas de
  disposición en las matrices A–G = **75 IDs únicos** (PERF-005 en C y E) más
  **H-006 refutado** aparte. Se preservan:
  - Correcciones de fuente integradas: A (11), B (17), C (10), D (17), E (4),
    F (14: GEN-004/005 + CI-001..012), G (3: TN-002/TN-004/GEN-001).
  - Entornos cualificados: Ubuntu/GitHub Actions y SM-G781U `ANON-DEVICE-01`
    (Android 13, aarch64, 4 KiB) en las sesiones específicas A, A+C, B+D, F3,
    E y G; no todas las rutas tienen ejecución física.
  - Limitaciones condicionales: **NPS-006 STAGED** (Recipe v4 e inputs
    inmutables del S1 builder; `pinned=false`, `parity-locked-s1`);
    resolvedores B acotados al universo modelado y presupuesto; AND-009
    estático; best-effort solo para cachés derivadas no autoritativas,
    diagnósticos y limpieza temporal no bloqueante.
  - No disponible: **B22 16 KiB Android real** (emulador x86_64 con bugs de
    kernel, APK oficial v0.118.3 incompatible, sin hardware aarch64 16 KiB;
    `android-16k` `claimable=false`); evidencia obligatoria de release (7 casos
    por arquitectura; 4 casos Android `unavailable` por arquitectura y falta
    firma de producción); x86_64 nativo de S2 v2; Neovim funcional en el
    candidato bootstrap.
  - **S2 v2 privado, no promoción pública**: 12/12 paquetes en aarch64 físico
    4 KiB, bindings privados firmados con `privateOnly=true`,
    `published=false`, `notStable=true`, `stableRelease=false`,
    `publicBindingsModified=false`; `s2-v2-promotion` rc=2
    `state=constructed_private`, `nativeExecutionQualified=false`. `s2-adapt.py`
    y `s2/packages.json` v1 públicos intactos.
  - Refutados: H-006 (no reabierto; sin cambios de caché). Duplicados/
    solapamientos históricos: PERF-005 (C→E), PERF-003/TN-003 (A), NPS-013/
    NPS-015 (B×D), NPS-007 (resuelto por PR #3 y preservado). No se cuentan
    como 76 defectos independientes.
  - **Política vigente**: `qualification_incomplete`,
    **`promotionEligible=false`**, **`stableReleaseReady=false`**. No se
    concede elegibilidad de release estable.
- **Siguiente**: base autoritativa `main`
  `2e107550d8b1dc26a54e2115af12a1ccba881f7e` (más el commit documental de
  cierre); Recipe v4 / NPS-006 queda como siguiente workstream autorizado, sin
  iniciarse en esta sesión. No publicar ni promover releases.

### Recipe v4 RV4-1 y correcciones base de locks/Python (sesión 71, 2026-12-31)

- **Objetivo**: implementar el piloto Recipe v4 con toolchain inmutable para
  NPS-006, adaptar la cualificación a Termux Runtime Fast/PRoot (con SELinux
  simulado) y reservar MicroVM SELinux enforcing para el cierre, y corregir
  dos regresiones base (locks de perfil PathLocks y resolución de módulos
  Python del perfil activo) en la misma rama sin expandir el alcance.
- **Baseline**: `main` `d6da47d036c7f2aba3d172e36583dd76f9e070ac`;
  `v0.4.2-m22` permanece en `5088563917c1ede8b7ed6cf00436c108faf3fb50`.
  Rama `feat/recipe-v4-immutable-builders`.
- **Recipe v4**:
  - `scripts/termux-recipe-v4.py` (fuente única de script/ATerm/default.nix),
    `toolchains/recipe-v4/{x86_64,aarch64}.json` (54 componentes, S1 v1 como
    bootstrap boundary), `pilot/recipe-v4/Packages-*` congelados y verificados
    contra el índice APT firmado.
  - `scripts/termux-apt-to-nix.py --recipe-version 4 --toolchain-manifest`,
    `scripts/gen-flake.py --recipe-v4-toolchain`,
    `scripts/build-catalog.sh`, `scripts/catalog-checkpoint.py`;
    `scripts/recipe-v4-toolchain.py`, `scripts/recipe-v4-toolchain-build.py`,
    `scripts/verify-recipe-v4-parity.py`.
  - Paridad real Nix 2.36.0: 7/7 x86_64 y 7/7 aarch64 PASS
    (`RESULTADO: PASS (paquetes=7, fallos=0)`).
  - Termux Runtime Fast/PRoot/SELinux simulado: run `52954074247`, los tres
    backends + comparación success, NAR hashes idénticos entre backends y
    coincidentes con host; `mutableBashRejected`, `wrongToolchainDigest` y
    `missingBuilder` PASS en los tres.
  - MicroVM aarch64 SELinux enforcing (job `163953365340`, run `52954074247`):
    **success**; `RESULTADO: PASS microVM aarch64 SELinux enforcing Recipe v4;
    paquetes= 7`; `selinux_enforcing_verified=true`, `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`,
    `enforce=1`, `pty=true`, `accel=tcg`.
- **Locks de perfil**:
  - Causa raíz confirmada contra Nix 2.36.0 `PathLocks`: el lock válido debe
    tener size 0; los cuatro helpers escribían el PID, y el parche 0008 fijaba
    `TERMUX_NIX_PROFILE_LOCKED=1` antes de `termuxLockProfile` en rollback.
  - Corregidos `scripts/termux-nix`, `scripts/termux-nix-profile-hook`,
    `scripts/nix-bootstrap-init`, `scripts/termux-nix-bootstrap` y
    `packages/nix/0008-termux-profile-hook.patch`; flags ligados a
    `TERMUX_NIX_PROFILE_LOCKED_PATH=<profile>` y verificación de inodo; tests
    `tests/test_profile_lock_contract.py`, `test_m13_profile.py`,
    `test_bootstrap_prefix.py`, `test_bootstrap_switch.py`.
- **Python del perfil**:
  - Reproducción baseline run `52936420291`: `reproduced: true`;
    `sys.prefix` en el store `lcq2fzhb…-termux-python-3.14.11-x86_64`,
    `python-msgpack` presente en output y perfil pero `import msgpack` falla
    `ModuleNotFoundError`; `pkg install python-yt-dlp` rc=1 por `python-pip`
    (`No module named 'pip'`).
  - Corrección en `scripts/termux-nix-activate`: wrapper gestionado
    `PYTHONHOME=$PREFIX` + `exec -a "$0"` + `sitecustomize.py` que limpia
    entorno y fija `sys._base_executable`; reparación post-mantenimiento de
    `lib/python*/site-packages/*` ausentes y manejo de directorios
    `materialized` ausentes; tests `PythonProfileWrapperTests` y
    mantenimiento en `tests/test_activation.py`.
  - Cualificación runtime final ligera: run `52971832322`, proot/fast/fast-selinux-sim
    **59/59 PASS** cada uno (pip/yt-dlp/módulos/extensiones/.pth/venv/rollback/
    concurrencia/locks; también verde en `52954122748`/`52952253696`).
  - MicroVM aarch64 SELinux enforcing (job `164013668469`, run `52971832322`):
    **success**; `RESULTADO: PASS baseline MicroVM aarch64 SELinux enforcing`;
    `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"microvm-aarch64-selinux-enforcing","failed":[],"ok":true,"passed":26,"total":26}`;
    `selinux_enforcing_verified=true`, `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`,
    `enforce=1`, `enforce_boot=1`, `pty=true`, `accel=tcg`.
- **Verificación local**: tests focalizados `tests.test_recipe_v4`,
  `tests.test_activation` (incl. wrapper y mantenimiento),
  `tests.test_profile_lock_contract`, `tests.test_m13_profile`,
  `tests.test_bootstrap_prefix/switch`: OK; suite completa local 1523 tests
  con un fallo ajeno de entorno (`neovim-functional-gate: Lua/LPeg no
  disponible`); lint CI `52956406049` **success** con **1523 tests OK
  (skipped=15)** y ShellCheck OK.
- **Límites**: NPS-006 sigue STAGED; migración de catálogo/caché/bootstrap es
  RV4-2 (`docs/RECIPE-V4.md` §8); MicroVM aarch64 se cualifica en los jobs
  finales; la brecha 16 KiB Android sigue abierta; no se tocó el teléfono
  físico ni la distribución pública.
- **Evidencia**: `docs/RECIPE-V4.md`, `docs/PROFILE-LOCKS-AND-PYTHON.md`,
  `docs/evidence/recipe-v4-2026-12-31.md`,
  `docs/adr/0013-recipe-v4-immutable-builder-toolchain.md`.

### Cierre de gaps de cualificación RV4-1 (sesión 71 continuación, 2026-12-31)

- **Objetivo**: cerrar los gaps señalados en revisión antes de RV4-2:
  locking nativo con el binario reconstruido real, herencia de locks
  verificada, orden `EXT_LOCK`->perfil, wrapper Python para flags agrupadas y
  opciones con argumento, subprocesos aislados, distinción perfil activo vs
  `nix run`, y privacidad del serial físico.
- **Commits** en `feat/recipe-v4-immutable-builders` (PR #14 draft, sin
  merge): `5311025`, `bbeb0df`, `c18b504`, `9655226`, `6408b6c`, `3e1b87c`,
  `b33bc88`, `e9b40d4`. `main` local: `e54a0e1` (solo redacción documental,
  sin push).
- **Nix reconstruido (revisión 5)**:
  - `packages/nix/build.sh`: `TERMUX_PKG_REVISION=5` y marcador
    `termux-nix-build m13 revision 5 patch0008-lock-fd`.
  - `packages/nix/0008-termux-profile-hook.patch`: adquiere `EXT_LOCK` antes
    de `<profile>.lock`; verifica fds heredados (`fstat`/`stat` dev+ino y
    `flock(LOCK_EX|LOCK_NB)` real); `PathLocks::getDescriptor`; el hook y los
    `nix profile` anidados reciben los locks mediante `spawnProgram` +
    `FdRedirection`; `lockProfile` verifica el fd heredado en rollback.
  - Build CI run `53037473158` (`build` push sobre `b33bc88`): **success**
    x86_64 y aarch64, `Validate ELF` → `RESULTADO: PASS` (14 ELF).
    `nix_2.36.0-5_x86_64.deb` sha256
    `45bab07bf0ba363b18a83196e8e1cf4794784e91d1ca84ff0337469cf3396e66`;
    `nix_2.36.0-5_aarch64.deb` sha256
    `32c533545d77f0e280ebd856b6c5b9c169cd35f77018c890f4c74408c7023c4f`.
- **Locks nativos (shell + Nix)**:
  - `scripts/termux-nix` exporta `TERMUX_NIX_BOOTSTRAP_LOCKED_FD=7` y
    `TERMUX_NIX_PROFILE_LOCKED_FD=8`; el hook solo acepta locks heredados si el
    descriptor sujeta el inodo vigente con flock exclusivo. Flag/path sin fd
    válido falla cerrado.
  - Run CI `53058542659` (`workflow_dispatch` sobre `d3dfb80` con
    `nix_build_run_id=53037473158`):
    `Termux Runtime fast` `164240020070`,
    `fast-selinux-sim` `164240020047`, `proot` `164240020096`:
    **3 × 94 PASS / 0 FAIL** (`RESULTADO: FAILS=0 PASS=94`,
    `BASELINE_REGRESSION_SUMMARY_JSON` con `ok:true`, `total:94`). Identidad
    común: store x86_64
    `fqa99r8inm2inpr1wypvj6l6j00y0pqk-nix-2.36.0-termux`, `bin/nix` sha256
    `7da81cd34f65ee6bc6e42a811a0493ca347a301fb9f21259db0e312271780c18`,
    distinto del Nix revisión 4 del bootstrap público
    `sz8hwmx6w1g4d4c2q5mhbyd1yw0hfn0b-nix-2.36.0-termux`.
  - Comprobaciones nuevas: mismo perfil default `pkg install hello` -> bare
    `nix profile remove hello` -> `pkg install hello` -> bare
    `nix profile rollback` -> `pkg install hello`, con activación/desactivación
    del hook; `native_waits_for_external_bootstrap_lock_before_mutation`;
    `native_takes_ext_lock_before_profile_lock`;
    `native_rejects_unverified_bootstrap_flag`;
    `native_rejects_unverified_inherited_flags`;
    `native_accepts_verified_inherited_profile_fd`.
  - MicroVM aarch64 SELinux enforcing: job `164304988205`, **success**;
    `RESULTADO: FAILS=0 PASS=44`;
    `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"microvm-aarch64-selinux-enforcing","failed":[],"ok":true,"passed":44,"total":44}`;
    `NIX_TEST_IDENTITY` con store
    `88sngsryma9xxfaivzabb57fjls4rar6-nix-2.36.0-termux` y `bin/nix` sha256
    `a36ba672144207074181c325325b4dc53aa01d76578c3006c99d063e83d09ef6`;
    `selinux_enforcing_verified=true`, `enforce=1`, `enforce_boot=1`,
    `pty=true`, `accel=tcg`, `timed_out=false`. El primer intento de MicroVM
    (`53040412529`) falló por inyectar el payload en `$HOME` efímero y el
    segundo (`53052417350`) por timeout TCG de 20 min; corregidos en
    `86f85eb`/`d3dfb80`.
- **Python**:
  - `scripts/termux-nix-activate`: analizador de flags del wrapper con flags
    agrupadas (`-BS`), `-I*|-E*|-S*`, opciones con argumento (`-W`, `-X`,
    `--check-hash-based-pycs`) antes de `-I/-E/-S`, y parada en `-c`/`-m`/`--`/
    primer no-opción; fast path y fallback bash equivalentes.
  - Tests nuevos en `tests/test_activation.py` y runtime:
    `python_grouped_BS_isolated`, `python_option_arg_then_I_isolated`,
    `python_option_arg_then_E_isolated`, `python_grouped_Wattach_S_isolated`,
    `python_option_arg_then_c_profile_compat`,
    `python_subprocess_isolated_no_inherit`,
    `python_subprocess_shell_env_clean`, `nix_run_python_standalone`,
    `nix_run_python_isolated_from_profile`: PASS en los tres backends.
  - **Distinción**: el perfil activo (`$PREFIX/bin/python*`) obtiene la
    fusión (`sys.prefix=$PREFIX`, módulos del perfil); `nix run
    termux#python` usa el intérprete inmutable del store (`sys.prefix` en
    `nix/store`, sin `yt_dlp` del perfil, sin `PYTHONHOME`/`PYTHONPATH`).
    **Limitación restante**: ejecutar el binario del store directamente no
    pasa por el wrapper y por tanto no obtiene la fusión del perfil; el
    wrapper solo actúa en los enlaces públicos `$PREFIX/bin/python*`.
- **Privacidad**:
  - Serial físico sustituido por `ANON-DEVICE-01` en 41 ficheros rastreados
    (83 ocurrencias) de documentación y evidencia, conservando modelo
    SM-G781U, Android 13 (SDK 33), arm64-v8a/aarch64, PAGE_SIZE 4096,
    kernel 4.19.113, Seccomp 2 y SELinux enforcing.
  - Búsqueda de los SHA256 previos de los 41 ficheros en el árbol rastreado:
    0 referencias; los ficheros `SHA256SUMS`/`staged-SHA256SUMS` no cubren los
    documentos redactados y los existentes siguen verificando
    (`sha256sum -c SHA256SUMS` OK en `workstream-g-physical-2026-12-31`).
  - `main` local: commit `e54a0e1` con idéntico reemplazo exacto
    (documentación/evidencia, sin push); no se reescribió historia ni se
    tocaron tags.
- **Pruebas locales y CI**:
  - Local: `tests.test_activation` + `tests.test_m13_profile` +
    `tests.test_profile_lock_contract` → **210 tests OK**;
    `tests.test_m21_m22_upgrade` + `test_bootstrap_prefix` +
    `test_bootstrap_switch` → **116 tests OK**; `tests.test_recipe_v4` +
    `test_gen_flake` + `test_converter` → **69 tests OK**;
    `tests.test_docs_commands` + `test_tools_payload` → **14 tests OK**.
    Smoke local en Termux Runtime PRoot (`rv4-local2`) con el Nix revisión 5:
    **94/94 PASS** (`RESULTADO: FAILS=0 PASS=94`,
    `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"local-proot","failed":[],"ok":true,"passed":94,"total":94}`).
  - Lint CI push `53037626832` sobre `e9b40d4` (job `164229035936`):
    **success**; `Ran 1528 tests in 556.518s` / `OK (skipped=15)`;
    ShellCheck OK.
- **Límites/siguiente**: MicroVM final confirmado (44/44 PASS); NPS-006 sigue
  STAGED; la brecha 16 KiB sigue abierta; no se tocó el teléfono físico ni se
  publicó ningún artefacto; PR #14 queda sin fusionar. Restricción Python
  restante: el wrapper solo cubre `$PREFIX/bin/python*`; `nix run` usa el store
  inmutable y no fusiona el perfil.
- **Evidencia**: `docs/evidence/recipe-v4-2026-12-31.md` §5–§6,
  `docs/PROFILE-LOCKS-AND-PYTHON.md`, `docs/PATCHES.md`.

### Recipe v4 RV4-2 — catálogo privado completo, seed firmado y locks nativos (sesión 72, 2026-12-31)

- **Objetivo**: cerrar los dos edge cases restantes de locks RV4-2 y extender
  Recipe v4 al catálogo privado completo con coexistencia v1/v2/v3/v4,
  bootstrap/seed autenticado, procedencia schema 2 y migración/rollback mixta.
- **Estado Git**: rama `feat/recipe-v4-immutable-builders`, PR #14 draft sin
  merge. Base `d6da47d036c7f2aba3d172e36583dd76f9e070ac`; head previo
  `b8f7ca63723d4eae486da6e34da49fdbc47b7f36`; producción RV4-2
  `72bbda8a6fd94897e9374601f51f021a4e98d990`; corrección CI de workflow
  `f8240d4` (mismo código de producción). Sin cambios en `main`, tags, Releases,
  Pages, bindings S2 o cachés públicas.
- **Locks nativos (revisión 6)**:
  - `packages/nix/0008-termux-profile-hook.patch`: nueva
    `PathLocks::lockPathsRecoveringStaleContent()` usada por `lockProfile()`:
    flock exclusivo primero, verificación `fstat`/`stat` (`dev+ino`) del
    pathname vigente, `ftruncate(fd, 0)` solo bajo el flock, reintento ante
    inodo obsoleto; nunca trunca/desenlaza el lock activo de otro proceso.
    `TermuxProfileLocks` declara `extLock` antes de `profileLock` y su destructor
    resetea `profileLock` para liberar/borrar el perfil antes de `EXT_LOCK`
    (también por excepción). `lockFile()` se comprueba en bucles de reintento.
  - `packages/nix/build.sh`: `TERMUX_PKG_REVISION=6`, marcador
    `termux-nix-build m13 revision 6 patch0008-native-lock-recovery`.
  - Runtime tests añadidos: `default.lock` con PID legacy + `nix profile
    add/remove/rollback` directos sin `pkg`,
    `native_does_not_truncate_active_lock`,
    `native_contention_alternate_profiles_and_bootstrap`,
    `native_releases_profile_lock_before_ext_lock`.
  - Tests estáticos en `tests/test_profile_lock_contract.py`.
- **Catálogo privado Recipe v4 completo**:
  - `gen-flake.py` (directo/reuse/snapshot), `gen-batch-nix.py`,
    `catalog-checkpoint.py`, `build-catalog.sh`, `repo-pilot.py`,
    `multirepo-catalog.py`, `publish-cache.sh` admiten y propagan v4.
  - Selección explícita por paquete; al coexistir con v4 todos los paquetes
    llevan `recipeVersion`, v4 añade `toolchainId`/`toolchainDigest`,
    `recipeSelection`, `recipeV4Contract`, 54 `hiddenDrvs` y `catalogId` de
    procedencia; sin v4 los bytes y `catalogId` históricos no cambian.
  - `ci/recipe-v4-full-catalog.sh` y `ci/recipe-v4-catalog.yml` generan y
    firman el catálogo privado completo por arquitectura; solo artefactos de
    Actions, sin publicar.
- **Bootstrap y cache privada**: `recipe-v4-toolchain-seed.py` verifica
  manifiesto/descriptor/export NAR/firmas Ed25519 e importa con
  `nix-store --import` + verificación de 108 paths; `build-bootstrap.sh` lo
  integra con `RECIPE_V4_TOOLCHAIN_{SEED,MANIFEST,EXPORT}` y fallo cerrado.
  `candidate-provenance.py` pasa a schema 2 con bloque `toolchain`; release
  policy conserva gates sin rebajar.
- **Migración mixta/reversible**: `termux-nix-migrate-profile.py` valida
  generación/toolchain/cierre lógico y los proyecta en plan/verify;
  `termux-nix migrate-profile` respalda perfil/activación/catálogo/firma/caché,
  usa `--remove-element` atómico si está soportado, y `--rollback DIR` restaura
  y reactiva todo el estado previo.
- **Catálogo completo local (sin publicar)**:
  - x86_64: 3077 stanzas → 3071 paquetes expuestos/reconstruidos, 0
    exclusiones, 54 hiddenDrvs,
    `catalogId=6aedf2898d06064a3291c6a65d230d23a5f5037efb113909feef0f735e319724`,
    `toolchainId=termux-recipe-v4-x86_64-819b0a64f585ce60`.
  - aarch64: 3082 stanzas → 3076 expuestos/reconstruidos, 0 exclusiones, 54
    hiddenDrvs,
    `catalogId=05ead7a5e52dd72d2624d5684ad2bcdcc70ec14f3b7e5d5eef620eeb29bce57c`,
    `toolchainId=termux-recipe-v4-aarch64-03cf65b9d0e641d5`.
  - Motivos explícitos: `unresolved=[]`, `missing_dependencies=[]`,
    `version_violations=1` (`tsduck-plugins` → `libtsduck = 3.45.4798-2`,
    índice `3.46.5001`), `closure_conflicts=49`, ciclos 0; `gen-flake
    skipped=0`. No se redujo cobertura.
- **Pruebas locales**: batería focalizada de 12 módulos → **Ran 250 tests in
  29.015s, OK**; suite completa con `tcr` → **Ran 1549 tests in 911.126s, OK
  (skipped=1)** (log en `docs/evidence/recipe-v4-rv4-2/full-suite-4830569.log`).
- **CI**: `recipe-v4-catalog` push `53078080760` sobre `f8240d4` **success**:
  `unit` `164361059049`, `full-catalog (x86_64)` `164361193691` y
  `full-catalog (aarch64)` `164361193661`, con artefactos privados
  `recipe-v4-full-catalog-{x86_64,aarch64}-53078080760` y firmas verificadas
  con `keys/catalog-metadata.pub.pem`; primer intento `53077874592` falló en
  `unit` por invocar `py_compile` sobre un `.sh` (corregido en `f8240d4`).
  `recipe-v4-pilot` push `53077874424` **success** (host x86_64/aarch64,
  paridad 7/7). `build` push `53080009175` sobre `dfeedcc` **success**:
  `nix_2.36.0-6_x86_64.deb` sha256
  `51e2853e405b77ac55004a9fcb62c07a33be76fcb7b5b2405d0856c6eb5f131c` y
  `nix_2.36.0-6_aarch64.deb` sha256
  `d76486a36a1f6065ae2d9e136eecc376c59e5c85791d31f7338e94baf57af598`,
  ELF PASS. `baseline-regressions` dispatch `53083323341` sobre `d59eca5`
  con `nix_build_run_id=53080009175` **success**: PRoot 113/113, Fast 113/113,
  Fast-SELinux-sim 113/113 y MicroVM aarch64 SELinux enforcing 53/53; todas
  las regresiones nuevas de locks PASS. `lint` push `53080177572` success.
  Detalle y SHAs en `docs/evidence/recipe-v4-rv4-2-2026-12-31.md`.
- **Límites**: NPS-006 sigue STAGED; 16 KiB sigue abierto; no se ejecutó
  teléfono físico ni Docker/QEMU/MicroVM/AVD local; no se publicó nada.
- **Evidencia**: `docs/evidence/recipe-v4-rv4-2-2026-12-31.md`,
  `docs/evidence/recipe-v4-rv4-2/`, `docs/RECIPE-V4.md`,
  `docs/PROFILE-LOCKS-AND-PYTHON.md`, `docs/PATCHES.md`.
