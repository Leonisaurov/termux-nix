# RESEARCH — Nix for Termux

Registro de investigación, fuentes y experimentos. Cada afirmación lleva su
evidencia (comando, salida o commit). Lo que no está verificado se marca
`PENDIENTE`, no se da por cierto.

## 1. Repositorios de referencia (clonados y fijados)

Clonados el 2026-12-07 en `~/Develop/.tmp/termux-nix-refs/` (solo desarrollo;
no forman parte del producto). Commits `HEAD` en el momento de la investigación:

| Repo | Commit | Fecha | Uso |
| --- | --- | --- | --- |
| `Leonisaurov/dnf-for-termux` | `624e7a53fd3702771a3a4e3e4e81648cd8effdb3` | 2026-12-03 | metodología: overlay, conversión .deb→RPM, catálogo, bootstrap |
| `termux-pacman/pacman-for-termux` | `acb532f4c9e88bf54fcf05ff2d37360288b1075a` | 2023-10-16 | historia de pacman en Termux (hoy vive en termux-packages) |
| `termux/termux-packages` | `cd6999bba3ec079c662ab45640e79b3f15182738` | 2026-12-07 | plataforma objetivo: recetas, parches, toolchain, catálogo |
| `termux-pacman/termux-packages` | `6032ac5ffe451e31b44aa439e87cbb3562a01b3b` | 2026-12-03 | infraestructura alternativa de pacman |
| `Leonisaurov/termux-packages` | `c1db00f3b5f7867404f66c198128bed5faf1e5a5` | 2026-08-03 | fork del usuario, usar si el proyecto necesita recetas propias |
| `termux/termux-tools` | `5142f8da4e58ca7271b3b4cb8ce15f15c29ddf39` | 2026-12-01 | `pkg`, `termux-change-repo`, bootstrap scripts |
| `NixOS/nix` | `88907193c54fcd5184cf59d14b693188e2875168` (tag `2.36.0`) | 2026-11-19 | código a portar |
| `nix-community/nix-on-droid` | `3264519d7df25f82e716e83607acf5e61f89b1ea` | 2026-10-26 | referencia: Nix bajo proot, no nativo |
| `t184256/nix-in-termux` | `da51335be9332dc83e036340e3562af3ddbe1bd2` | 2019-03-12 | referencia histórica: proot + hacks |
| `BLAKE3-team/BLAKE3` | tag `1.8.9` | 2025 | dependencia nueva de Nix 2.36 (no empaquetada en Termux) |

## 2. Auditoría del intento anterior (este repo, antes de esta sesión)

Estado: `d76830e` (`Restructure: standalone Termux-first repo, termux-runtime
only in dev/`). Lo documentado en `README.md`/`docs/ARCHITECTURE.md` y lo que
realmente hace `install.sh`:

- Descarga el **tarball oficial de Nix 2.36.0** (`lib/nix-release.sh`) para
  x86_64/aarch64 y lo instala con el instalador upstream. Son ELF **glibc**.
- Requiere `/nix` escribible: en un teléfono sin root solo existe vía
  `su`/Magisk o proot. El propio README lo reconoce.
- `pkg`/`apt` son shims de shell que despachan a `nix profile` o al apt real.
- `LD_PRELOAD` se limpia para los procesos Nix porque el preload Bionic rompe
  binarios glibc.

Por qué no satisface la misión (restricciones 4, 5, 8, 9 y 12):

1. Nix no está portado: se ejecuta un binario GNU/Linux precompilado.
2. Depende de `/nix` en la raíz (root) o de proot/chroot.
3. `pkg install` → `nix profile add nixpkgs#...` es un wrapper, no un gestor
   adaptado al ecosistema Termux.
4. Usa el catálogo convencional de nixpkgs (paquetes glibc), no paquetes
   nativos de Termux.
5. Las pruebas del `docs/TESTING.md` se hicieron en Termux Runtime, donde
   `/` es escribible y el usuario es root: no representan un teléfono.

**Qué se conserva** (sí es útil):

- `dev/termux-runtime-harness` y `dev/smoke.sh`: banco de pruebas basado en
  Termux Runtime (habrá que adaptarlos al nuevo producto).
- Los *pitfalls* documentados en `docs/ARCHITECTURE.md` §"Pitfalls solved"
  (preload Bionic, grupo `nixbld`, tar ownership, seccomp/QEMU, store 0555).
  Son observaciones reales de Termux Runtime; se migran a `docs/`.
- La semántica de convivencia `--switch/--apt/--restore` como referencia de
  UX para la modalidad A (coexistencia), no la implementación con glibc.

**Qué se descarta**: el instalador de tarballs oficiales, la dependencia de
`/nix`, el limpiado de `LD_PRELOAD`, los shims pkg→nixpkgs y toda la narrativa
"nix nunca corre sobre Bionic".

## 3. Versión de Nix seleccionada

- `Nix 2.36.0` (tag `88907193c54fcd5184cf59d14b693188e2875168`,
  2026-11-19), la última release estable en la fecha de la investigación
  (`git ls-remote --tags` muestra 2.36.0 como último tag semver).
- Build system: **Meson** (1.12.1 disponible vía pip en Termux; ninja 1.13.2).
- C++23, compilador Termux clang 21.1.8, libc++ (Bionic).

## 4. Dependencias de Nix 2.36.0 y disponibilidad en Termux

Extraídas de los `meson.build` de `src/*` y de `src/libstore/meson.options`.
Estado en Termux oficial (`termux-packages` cd6999b):

| Dependencia | Requerida por | Termux | Estado |
| --- | --- | --- | --- |
| libblake3 >= 1.8.2 | libutil | NO | **portar** (compilada en el PoC desde BLAKE3 1.8.9) |
| boost >= 1.87 (context, coroutine, iostreams, url) | libutil/libexpr | `boost` 1.92 | disponible |
| openssl/libcrypto | libutil/libstore | `openssl` | disponible |
| libarchive >= 3.1.2 | libutil/libstore | `libarchive` | disponible |
| brotli (common/dec/enc) | libutil | `brotli` | disponible |
| zlib | libutil | `zlib` | disponible |
| libzstd >= 1.4 | libutil | `zstd` | disponible |
| sqlite3 >= 3.35 | libstore/libexpr | `libsqlite` | disponible |
| libcurl >= 8.17 | libstore/libfetchers | `libcurl` | disponible (verificar versión) |
| nlohmann_json >= 3.9 | libstore/libexpr | `nlohmann-json` | disponible |
| libgit2 >= 1.9 | libfetchers | `libgit2` | disponible |
| lowdown | libcmd | `lowdown` | disponible |
| readline (o editline) | libcmd | `readline` + `libedit` | disponible; usar `-Dlibcmd:readline-flavor=readline` (editline no tiene .pc `editline`) |
| bdw-gc (Boehm) | libexpr | `libgc` | disponible |
| toml11 | libexpr | `toml11` | disponible |
| libseccomp | libstore (sandbox) | `libseccomp` | disponible; sandbox desactivable |
| bison/flex | parser | `bison`, `flex` | disponible |
| LLVM >= 16 | solo plugin clang-tidy (`src/clang-tidy-plugin`) | `llvm`/`lld` | no necesario para el binario |
| gtest/gmock/rapidcheck/benchmark | tests | NO instalados | `-Dunit-tests=false` |
| libcpuid | libexpr (detección CPU opcional) | no encontrado | opcional (meson: required false) |

## 5. Evidencia de build en Bionic (Termux Runtime x86_64, PoC)

Entorno: `termux-runtime env create nix-port --arch x86_64`, backend `ns`.
Termux Runtime `0.1.0` (commit del repo local `~/Develop/C/proot-termux`).
Rootfs Termux oficial x86_64; `PREFIX=/data/data/com.termux/files/usr`.

Configuración usada (nativo, no daemon):

```
meson setup build-t4 \
  -Dlibstore:store-dir=$PREFIX/nix/store \
  -Dlocalstatedir=$PREFIX/nix/var \
  -Dlibstore:log-dir=$PREFIX/nix/var/log/nix \
  -Dsysconfdir=$PREFIX/etc \
  -Dlibstore:seccomp-sandboxing=disabled \
  -Dlibcmd:readline-flavor=readline \
  -Dunit-tests=false -Dfunctional-tests=false -Ddoc-gen=false -Djson-schema-checks=false
```

Hallazgos hasta ahora:

1. `-Dstore-dir` es opción del subproyecto: hay que pasarla como
   `-Dlibstore:store-dir=...`. Meson confirma la configuración.
2. `host_machine.system()` en Termux es **`android`**, no `linux`. Nix gatea
   `subdir('linux')` (cgroup, namespaces) en `== 'linux'`, pero el código usa
   `#ifdef __linux__`. Primer parche necesario: tratar `android` como `linux`
   en esos checks de Meson.
3. `libblake3` no existe en Termux; se compiló BLAKE3 1.8.9 (CMake, estático)
   e instaló en `$PREFIX` del entorno. Debe convertirse en receta del proyecto.
4. `editline` no expone `editline.pc` en Termux; `readline` sí. Opción upstream
   `readline-flavor=readline` evita el parche.
5. `meson` no está empaquetado en Termux (apt-cache vacío): se instaló con
   `pip install meson`.
6. El build nativo avanza con clang 21/libc++ una vez aplicado el parche (2).

(Resultado del enlace/ejecución: ver `PROGRESS.md`, se actualiza al terminar.)

## 6. Diseño del store

Hecho verificado en el código de Nix 2.36.0:

- `NIX_STORE_DIR` es una constante de compilación (`src/libstore/meson.build`
  `configdata_priv.set_quoted('NIX_STORE_DIR', store_dir)`), configurable con
  `-Dlibstore:store-dir`.
- `NIX_STATE_DIR` = `localstatedir/nix`, `NIX_CONF_DIR` = `sysconfdir/nix`
  (también configurables).
- El store path completo entra en el hash de las derivaciones y de los
  artefactos: una binary cache de `/nix/store` **no es reutilizable** con otro
  store dir. Consecuencia: hace falta binary cache propia para Termux.

Ruta propuesta para el PoC (no decidida aún como definitiva):
`$PREFIX/nix/store` (= `/data/data/com.termux/files/usr/nix/store`),
`$PREFIX/nix/var` para estado, `$PREFIX/etc/nix/nix.conf`.

Evidencia de la incompatibilidad con caches convencionales: el manual de Nix
(`doc/manual/source/store/store-path.md:141`) dice literalmente
"One cannot copy a store object to a store with a different store directory."
Por tanto `cache.nixos.org` no sirve para este store; se necesita binary cache
propia (fase 6).

### Catálogo Termux main (aarch64)

Índice APT oficial (`Packages`, aarch64) analizado el 2026-12-07:

- 3046 paquetes (2776 aarch64 + 270 all), ~48 GiB instalados en total.
- 2224 con `Depends`; 6655 aristas de dependencia; 997 nombres distintos.
- 33 con `Provides`, 102 `Conflicts`, 386 `Breaks`, 413 `Replaces`,
  87 `Recommends`, 82 `Suggests`.
- Top dependencias: `libc++` (470), `zlib` (334), `openssl` (222),
  `ncurses` (199), `libiconv` (149), `glib` (128), `python` (125).
- `Pre-Depends`: 0.

Esto dimensiona el catálogo y confirma que el grafo de dependencias es real y
denso: no se puede importar un paquete aislado sin su cierre.

## 7. nix-on-droid y nix-in-termux: qué son y qué no

- `nix-in-termux` (2019): instalador que ejecuta Nix bajo **proot**; su autor
  lo abandonó y recomienda nix-on-droid.
- `nix-on-droid`: app propia + **proot**. Su `pkgs/nix-directory.nix` descarga
  el tarball oficial de Nix para `aarch64-linux` (glibc) y lo ejecuta bajo
  proot; el `crossSystem` Bionic del repo se usa para proot-termux y
  utilidades Android, no para Nix. No es evidencia de Nix nativo en Bionic.

## 8. Store no estándar: hallazgos del código y tests

Investigación sobre Nix 2.36.0 (evidencia en archivos fuente, sin ejecutar):

- El suite funcional ya corre con store no estándar: `tests/functional/common/vars.sh`
  fija `NIX_STORE_DIR=$TEST_ROOT/store` y `NIX_LOCALSTATE_DIR=$TEST_ROOT/var`;
  `common/init.sh` escribe `sandbox = false`, `substituters =`,
  `build-users-group =` y ejecuta `nix-store --init`. Salvo la rama NixOS, no
  asume `/nix/store`.
- El store dir entra en el digest de cada store path; no se pueden copiar
  objetos entre stores de distinto store dir (ver §6). Un store con
  `root=`/`real != store` exige sandbox/userns en Linux; **usar store directo**
  (`storeDir == realStoreDir`) evita esa dependencia.
- `allow-symlinked-store` (o `NIX_IGNORE_SYMLINK_STORE=1`) es necesario si
  `$PREFIX` contiene symlinks (p. ej. `/data/data` → `/data/user/0`).
- Hardcodes reales en runtime:
  - fallback de CA en `src/libstore/filetransfer.cc:95`:
    `/nix/var/nix/profiles/default/etc/ssl/certs/ca-bundle.crt`; en Termux hay
    que fijar `ssl-cert-file` (bundle en `$PREFIX/etc/tls/cert.pem`).
  - scripts de perfil (`src/nix/scripts/nix-profile.sh.in:42-44` y variantes)
    ponen `/nix/var/.../share` en `XDG_DATA_DIRS`; revisar/parchear.
- `MaxNameLen = 211` está fijado asumiendo `/nix/store` (255 total). Con un
  store dir de 41 chars, los paths y shebangs son ~31 chars más largos: es un
  riesgo real en Android (límite de shebang) que hay que medir.

## 9. Metodología de catálogo y cache (DNF for Termux → Nix)

Extraído de `dnf-for-termux` (script de conversión, workflows, docs):

- Cadena de confianza de origen: fingerprint Termux fijado, `gpg --verify
  Release.gpg Release`, `Packages.gz` contrastado con tamaño/SHA256 del
  `Release` firmado; descarga con espejo alternativo y reintentos.
- Incrementalidad: cada `.deb` se reutiliza solo si su SHA256 coincide con el
  índice firmado; checkpoint por paquete `{source_sha256, rpm_filename,
  rpm_sha256}`; un cambio en el hash del conversor invalida todo el catálogo.
- Reanudación: assets de Release con nombre determinista; se reutilizan solo
  si el digest de GitHub coincide. Publicación atómica (staging → release) y
  poda por retención.
- Separación de fallos: descarga ≠ conversión ≠ publicación; un fallo de
  publicación deja intacto el catálogo anterior.
- Cobertura honesta: categorías disjuntas, nunca un único porcentaje.

Equivalencia en Nix:

| DNF/RPM | Nix |
| --- | --- |
| `Release.gpg` + SHA256 índice | firma ed25519 por `narinfo` + `NarHash` |
| SHA256 `.deb` | `NarHash` (NAR) / `FileHash` (comprimido) |
| cierre BFS de `Depends` | evaluación del flake + `nix-store -qR` (o referencias declaradas en S1) |
| marker de conversión | `deb_sha256 → store path` + presencia de `narinfo` |
| `repomd.xml.asc` | `Sig:` en cada narinfo + `trusted-public-keys` |
| asset RPM | NAR comprimido inmutable |
| poda 14 días | GC roots/perfiles; la cache no poda objetos referenciados |

Lo que **no** se traslada: APT resuelve rangos/alternativas/Provides en el
momento; Nix fija store paths exactos. La cache Nix es inmutable y acumulativa;
"actualizar" = publicar un path nuevo y mover el catálogo. Los scripts
`postinst`/conffiles no tienen equivalente directo. Y en S1 el escáner de
referencias no ve `$PREFIX`: el cierre debe declararse explícitamente.

Fases recomendadas: F0 congelar store-dir/sistema/URL/clave; F1 importación
S1; F2 cache firmada; F3 sincronización incremental; F4 CI con publicación
atómica; F5 S2/S3 donde S1 falle.

## 10. Preguntas abiertas (con su experimento)

- ¿Nix enlaza y ejecuta en Bionic sin más parches que el de Meson? → build
  x86_64 en Termux Runtime.
- ¿Funciona el sandbox de builds en Android? → probar `unshare(CLONE_NEWUSER)`
  en dispositivo/entorno; si no, `sandbox = false` documentado.
- ¿Cómo importar .deb de Termux al store? → comparar las estrategias en
  `PACKAGE-CONVERSION.md`.
- ¿Cómo se comporta SQLite con locks en Android? → test de concurrencia.
- ¿Cómo crear procesos/builders en Android sin `nixbld`? → `build-users-group=`
  vacío y `sandbox=false`.
