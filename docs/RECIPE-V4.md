# Recipe v4 — S1 builder inmutable del store (piloto privado RV4-1 / NPS-006)

Recipe v4 es una receta **opt-in y versionada** para las derivaciones S1 de
Termux-Nix. Sustituye el builder mutable
`/data/data/com.termux/files/usr/bin/bash` y `PATH=/data/data/com.termux/files/usr/bin`
de v1/v2/v3 por un **toolchain inmutable de store** fijado por identidad,
sin cambiar ninguna derivación histórica.

- **No es el default global**: el conversor solo emite v4 con
  `--recipe-version 4 --toolchain-manifest FILE`.
- **v1/v2/v3 no se modifican**: su script, ATerm, `drvPath` y `outPath`
  permanecen idénticos; las pruebas golden de `tests/test_recipe_v4.py` y
  `tests/test_gen_flake.py` lo verifican.
- **NPS-006 sigue STAGED**: una vez cualificado este piloto no se declara
  resuelto para todo el catálogo de producción hasta RV4-2.

## 1. Toolchain inmutable

Manifiestos versionados:

- `toolchains/recipe-v4/x86_64.json`
- `toolchains/recipe-v4/aarch64.json`

Cada manifiesto (`schema: 1`, `recipeVersion: 4`) fija:

- `arch`, `system` (`<arch>-android`) y `storeDir`
  (`/data/data/com.termux/files/usr/nix/store`);
- `tools`: mapa explícito `bash -> bash`, `dpkg-deb -> dpkg`,
  `coreutils -> coreutils`, `findutils -> findutils`, `sed -> sed`;
- `components`: **54** outputs S1 inmutables, cada uno con `package`,
  `version`, `arch`, `url`, `debSha256`, `depends`, `outPath`, `drvPath`,
  `facadeDrvPath`, `hashInput` y `drvContent`;
- `bootstrapBoundary`: método `historical-s1-recipe-v1`, SHA256 del índice APT
  de origen y declaración explícita `independentOfRecipeV4: true`;
- `toolchainDigest`: `sha256:<hex>` del JSON canónico del cuerpo del
  manifiesto (todos los componentes incluidos);
- `toolchainId`: `termux-recipe-v4-<arch>-<16 hex del digest>`.

La metadata de origen del piloto se congela en
`pilot/recipe-v4/Packages-<arch>` con `provenance-<arch>.json` (SHA256 del
índice APT original y por paquete). El workflow descarga y verifica el índice
APT vivo con `scripts/verify-termux-index.sh` (InRelease firmado) y comprueba
que las entradas congeladas coinciden en versión y SHA256 con el índice vivo
(`scripts/recipe-v4-toolchain.py verify-pilot-index`); así la conversión del
piloto es reproducible y a la vez consume metadata autenticada, sin romper
cuando cambian paquetes ajenos del índice rodante.

Componentes actuales (índice APT de Termux del 2026-12-31):

- paquetes núcleo: `bash 5.3.20`, `dpkg 1.22.6-5` (`dpkg-deb`),
  `coreutils 9.13`, `findutils 4.11.0`, `sed 4.10`;
- cierre de `Depends`/`Pre-Depends` de esos cinco paquetes en el índice APT
  (54 componentes totales por arquitectura), incluido el runtime de las
  herramientas y helpers declarados. El cierre es conservador y se deriva del
  propio índice, no de una lista ELF heurística escrita a mano.

El script `scripts/termux-recipe-v4.py` valida el manifiesto de forma
fail-closed: schema/recipeVersion/arquitectura/system/storeDir, duplicados,
formato de `outPath`/`drvPath`/`hashInput`/`debSha256`, componentes requeridos,
`tools` exactos, digest e id. Cualquier incoherencia aborta conversión y
reconstrucción.

## 2. Frontera de bootstrap (sin dependencia circular)

El toolchain **no se construye con Recipe v4**. Se construye con la receta S1
histórica v1 (`scripts/termux-apt-to-nix.py --recipe-version 1` sobre los
mismos `.deb` URL+sha256), cuyos outputs quedan fijados por `outPath`/`drvPath`
en el manifiesto. Recipe v4 los consume como `inputDrvs` y nunca los genera.
Por tanto no existe el ciclo «v4 necesita un toolchain que solo v4 construye».

La construcción del toolchain en CI se hace en Ubuntu con el prefijo Termux
falso y `dpkg-deb` del host (extracción de `.deb`, igual que el catálogo S1
histórico); no ejecuta binarios Termux en el host. La ejecución real del
builder inmutable se cualifica en un AVD Android x86_64 con Termux real.

## 3. Receta v4 implementada

`scripts/termux-recipe-v4.py` es la única fuente de:

- `builder_script(pkg, deb_path, dep_paths, toolchain)`: script bash de v4;
- `default_nix_v4(toolchain)`: plantilla `default.nix` del conversor;
- `recipe_contract(toolchain)`: contrato expuesto en `catalog.json`;
- `component_names`, `bash_path`, `path_env`, `lib_path_env`,
  `toolchain_input_drvs`, `toolchain_hash_inputs`, `hidden_toolchain_drvs`.

El script de v4:

1. exporta `PATH` y `LD_LIBRARY_PATH` **solo** con directorios `/bin` y `/lib`
   de los 54 componentes del store declarados;
2. verifica que el `bash` en ejecución (`$BASH`), la arquitectura (`uname -m`
   igual a la del manifiesto) y todas las herramientas requeridas (`bash`,
   `dpkg-deb`, `uname`, `mkdir`, `mv`, `find`, `head`, `sed`, `readlink`,
   `realpath`, `sort`, `ln`, `dirname`) se resuelven dentro de `storeDir`; si
   falta cualquiera sale con error (nunca vuelve a `$PREFIX/bin`);
3. ejecuta `dpkg-deb -x`/`-e` con el `dpkg-deb` resuelto en ese PATH inmutable;
4. preserva la extracción v2 (`mv` en vez de `cp -a`), la normalización
   determinista de symlinks de v3 (reglas A–D, bloque importado de
   `scripts/termux-recipe-v3.py`) y los metadatos `nix-support/termux-meta`,
   `nix-support/termux-deps` y `nix-support/control`.

La derivación v4 declara:

- `builder` = `<bash-store-path>/bin/bash`;
- `PATH` y `LD_LIBRARY_PATH` = listas deterministas de los componentes;
- `args = ["--noprofile" "--norc" "-e" "-o" "pipefail" "-c", script]`;
- `inputDrvs` = `publishedDrvPath` de las dependencias del paquete **más** los
  54 `drvPath` del toolchain (deduplicados y ordenados);
- `inputSrcs` = `.deb` fijado por URL+sha256.

Las dependencias del builder (toolchain) se distinguen así de las dependencias
de runtime del paquete instalado (`depends` / `nixInputDepends`, que alimentan
`inputDrvs` del paquete y `nix-support/termux-deps`). El corte determinista de
ciclos runtime (`nixInputDepends`) se mantiene.

## 4. Integración en rutas de producción

- `scripts/termux-apt-to-nix.py`: `--recipe-version 4 --toolchain-manifest`
  (obligatorio con 4), escribe `recipe_version: 4`, `toolchainId` y
  `toolchainDigest` por paquete, copia `recipe-v4-toolchain.json`, y emite
  `DEFAULT_NIX_V4` desde el módulo compartido. `--recipe-version 1|2|3`
  conserva byte a byte su default.nix y manifiesto. `mixed_default_nix` admite
  v4 opt-in si se le entrega el toolchain.
- `scripts/gen-flake.py`: `derivation_script(..., toolchain=...)`,
  `aterm_drv(..., builder=, path_env=, extra_env=)`,
  `reconstruct(..., toolchain=...)`, `generate(...,
  recipe_v4_toolchain=...)` y CLI `--recipe-v4-toolchain`. El ATerm v4
  serializa builder/PATH/LD_LIBRARY_PATH del store, y los `inputDrvs` del
  toolchain. `catalog.json` de una generación v4 añade `recipeV4Contract`, el
  toolchain en `hiddenDrvs`, y campos `recipeVersion/toolchainId/toolchainDigest`
  en los paquetes v4; `catalog_provenance` incluye esos campos en
  `derivationRev` (los catálogos históricos no cambian).
- `scripts/gen-flake.py` (RV4-2): `generate`, `reuse` y `snapshot` admiten v4 y
  mezcla explícita v1/v2/v3/v4; un catálogo con v4 anota `recipeVersion` en
  todos los paquetes, `toolchainId/toolchainDigest` en los v4, `recipeSelection`
  y `recipeV4Contract`, y ata `recipeV4Contract`/`recipeSelection` a
  `provenance.catalogId`. Los catálogos solo v1/v2/v3 conservan sus bytes,
  `catalogId` y `drvPath`/`outPath` sin cambios. El flake expone `catalogId`,
  `recipeV4Contract` y `meta.recipeVersion/toolchainDigest` solo cuando el
  paquete los declara.
- `scripts/build-catalog.sh` y `scripts/catalog-checkpoint.py`: aceptan
  `--recipe-version 4 --toolchain-manifest FILE`, propagan la identidad v4 al
  checkpoint (`metadata_rev`, `toolchain_digest`), al híbrido de lotes y a la
  verificación de salidas.
- `scripts/gen-batch-nix.py`: híbrido v4 (`importDebV4` exacto del default.nix
  v4, `hidden-drvs.json` y `hiddenInputs` del toolchain en las fachadas);
  también soporta mezcla v1–v4.
- `scripts/repo-pilot.py` y `scripts/multirepo-catalog.py`: aceptan
  `--recipe-version 4 --toolchain-manifest`, emiten `recipe-v4-toolchain.json`
  y propagan la identidad v4 en `manifest`/`export-catalog`/`convert`.
- `scripts/publish-cache.sh`: pasa `--recipe-v4-toolchain` cuando el estado es
  receta 4 (sin cambiar la rama histórica v1).
- `scripts/recipe-v4-toolchain.py`: genera/verifica manifiestos y escribe la
  expresión S1 v1 para construir el toolchain.
- `scripts/recipe-v4-toolchain-build.py`: construye el toolchain con Nix real,
  verifica drvPath/outPath, calcula NAR hashes y exporta el cierre `.nar` y su
  descriptor `recipe-v4-toolchain-seed.json`.
- `scripts/recipe-v4-toolchain-seed.py`: verifica descriptor/manifiesto/export/
  firmas e importa el cierre en el store (`nix-store --import` + verificación de
  todos los paths). `scripts/build-bootstrap.sh` lo invoca si se le entregan
  `RECIPE_V4_TOOLCHAIN_SEED`, `RECIPE_V4_TOOLCHAIN_MANIFEST` y
  `RECIPE_V4_TOOLCHAIN_EXPORT` (fallo cerrado si falta alguno).
- `scripts/verify-recipe-v4-parity.py`: compara la reconstrucción Python con
  Nix 2.36 real (`nix-instantiate` + `nix derivation show` + `.drv` en store +
  `nix-store --query --references`).
- `ci/recipe-v4-host.sh`: ejecuta host prep completo y produce el bundle AVD.
- `ci/recipe-v4-full-catalog.sh`: convierte y reconstruye el catálogo completo
  privado v4 para una arquitectura, verifica paridad, empaqueta el flake,
  genera `snapshot.json`, resumen de cobertura y firma los artefactos si recibe
  clave. `ci/recipe-v4-catalog.yml` lo ejecuta para x86_64 y aarch64 en GitHub
  Actions y solo sube artefactos privados (nunca publica).
- `ci/android-recipe-v4.sh`: ejecuta el piloto dentro de Termux/AVD.

## 5. Paridad real con Nix 2.36

`scripts/verify-recipe-v4-parity.py` compara por paquete:

- `builder`, `args`, `env` (incluidos `PATH` y `LD_LIBRARY_PATH`), `name`,
  `system`;
- `inputDrvs` (toolchain + dependencias del paquete) e `inputSrcs`;
- contenido ATerm del `.drv` byte a byte, hash SHA256 de la derivación,
  `drvPath`, `outPath`;
- referencias registradas (`nix-store --query --references`).

La interpretación JSON de Nix 2.36 (`{"version":4,"derivations":{...}}`,
`inputs.drvs`/`inputs.srcs`, paths relativos al store) se maneja explícitamente
y se normaliza antes de comparar.

Resultado host (run `52954074247`, 2026-12-31; detalle equivalente en
`52936420400`): **PASS en x86_64 y aarch64**, 7/7 paquetes por arquitectura
(`RESULTADO: PASS (paquetes=7, fallos=0)` en ambos), con `nix (Nix) 2.36.0`.

Identidades del piloto (salida real de la reconstrucción Python verificada
contra Nix):

- x86_64: `toolchainId=termux-recipe-v4-x86_64-819b0a64f585ce60`,
  `toolchainDigest=sha256:819b0a64f585ce603525271ffb360c1ffc17526a8fdf497d3b350cea70ded416`
- aarch64: `toolchainId=termux-recipe-v4-aarch64-03cf65b9d0e641d5`,
  `toolchainDigest=sha256:03cf65b9d0e641d592496b9aee983225cd6b4238431a4b67f917eb1b95fbdc55`

## 6. Piloto privado

Selección deliberadamente pequeña (`--seed hello --seed bzip2 --seed readline`,
cierre resultante de 7 paquetes por arquitectura):

| Paquete | Rol en el piloto |
|---|---|
| `hello` | ejecutable simple + symlink colgante a `$PREFIX/share/LICENSES` (normalización regla C) |
| `libiconv` | librería nativa, dependencia de `hello` |
| `readline` | librería nativa con dependencias (`libandroid-support`, `ncurses`) |
| `ncurses` | árbol grande con muchos symlinks y script `ncursesw6-config` |
| `libandroid-support` | librería base del cierre |
| `bzip2` | scripts (`bin/bzgrep`, `bin/bzmore`, `bin/bzdiff`) + symlinks + cadena a `libbz2` |
| `libbz2` | librería nativa, dependencia de `bzip2` |

Identidades x86_64 (aarch64 y log completo en el artefacto de CI
`recipe-v4-host-<arch>-<run_id>`):

| Paquete | Versión | `outPath` | `drvPath` | sha256 `.deb` |
|---|---|---|---|---|
| hello | 2.12.3-1 | `…/xhnn0mlkrlp8h3f0803ilxfrm0v3bz6z-termux-hello-2.12.3-1-x86_64` | `…/n952yl7wlf5r69hgdyzckmqzqyal5pvq-termux-hello-2.12.3-1-x86_64.drv` | `9d791f5c…` |
| libiconv | 1.19.1 | `…/q7dgppw7q80dbzmbbib7f8c6d7zb21g5-termux-libiconv-1.19.1-x86_64` | `…/h3nb23abhsvdalampidc2g8psqwrdc77-termux-libiconv-1.19.1-x86_64.drv` | `3eb0c454…` |
| readline | 8.3.6 | `…/2639lay13dn62aqk7fn98parl6nrp7rd-termux-readline-8.3.6-x86_64` | `…/vsqgxdh2i503k3bxsh12mqx6c6xmjbbg-termux-readline-8.3.6-x86_64.drv` | `e9684798…` |
| ncurses | 6.6.20260307+really6.5.20250830-1 | `…/k8m6hk6caki0728c87pq22l3ad6fadhv-termux-ncurses-6.6.20260307+really6.5.20250830-1-x86_64` | `…/mjggq9k8iwai1fq9ly24xhc3vfdl1l94-termux-ncurses-6.6.20260307+really6.5.20250830-1-x86_64.drv` | `2e7c0d53…` |
| libandroid-support | 29-1 | `…/12fhwvml5q4cp613wgmx6i2bj33qc4zl-termux-libandroid-support-29-1-x86_64` | `…/b89k8plci013fw2z7irmw0q513rhd7l6-termux-libandroid-support-29-1-x86_64.drv` | `66590076…` |
| bzip2 | 1.0.8-8 | `…/fsbb16rz33jik57ynab8phx1z8qjmn54-termux-bzip2-1.0.8-8-x86_64` | `…/j183cz3slwn67b8ac6rwmlfsaw7bzlqs-termux-bzip2-1.0.8-8-x86_64.drv` | `1a44821b…` |
| libbz2 | 1.0.8-8 | `…/szi7s7bh8l1z11n1d40khvvnxj7q8gzr-termux-libbz2-1.0.8-8-x86_64` | `…/5f4g99b61hdfj0x9fifg2wb7gawq2bxs-termux-libbz2-1.0.8-8-x86_64.drv` | `f6f81d38…` |

(`…` = `/data/data/com.termux/files/usr/nix/store`)

La construcción nativa Android (artefactos reales, NAR hashes, segundo build
independiente con `$PREFIX/bin/dpkg-deb` mutable oculto y fallos cerrados) se
ejecuta con **Termux Runtime Fast/PRoot** en GitHub Actions
(`.github/workflows/recipe-v4-pilot.yml`, job `runtime`), adaptando la
infraestructura de `m21-proot-matrix.yml` y `proot-termux/termux-runtime`.
La cualificación final con SELinux enforcing real usa el MicroVM aarch64 del
mismo workflow tras pasar los tests ligeros. El AVD Android completo se reserva
para lo que exige framework/aplicación Android.

Resultado de runtime en el run `52954074247` (commit `3bd9084`): los tres
backends (`Termux Runtime proot`, `fast`, `fast-selinux-sim`) **success**; el
job `Compare Recipe v4 runtime backends (reproducibility)` **success** con
`ok=true`. Los tres producen los mismos `drvPath`, `outPath`, NAR hashes y
referencias registradas, y coinciden con la reconstrucción Python/host. El
NAR hash de cada paquete fue idéntico en los tres backends:
`bzip2=f09c5e1d…`, `hello=872cc49c…`, `libandroid-support=3df0e5d4…`,
`libbz2=21a7fd4f…`, `libiconv=42af0feb…`, `ncurses=ac2698d5…`,
`readline=28ff0214…` (valores completos en el artefacto
`recipe-v4-runtime-comparison-52954074247`). Las pruebas negativas
(`mutableBashRejected`, `wrongToolchainDigest`, `missingBuilder`) pasan en
los tres backends. El MicroVM aarch64 con SELinux enforcing se ejecuta con
`--pty` (Nix necesita `/dev/ptmx` + devpts para abrir el PTY del builder) y en
el run `52954074247` terminó **success** (job `163953365340`, TCG funcional,
`RESULTADO: PASS microVM aarch64 SELinux enforcing Recipe v4; paquetes= 7`),
con NAR hashes aarch64 idénticos entre intentos y `drvPath`/`outPath`
coincidentes con el host aarch64.

### Separación de planos

- **Host Linux (Ubuntu)**: construcción del toolchain S1 v1 por extracción de
  `.deb`; instanciación y paridad de derivaciones con Nix 2.36 para x86_64 y
  aarch64; evaluación offline del flake; generación de artefactos que se
  reutilizan en los jobs de runtime.
- **Termux Runtime Fast/PRoot (x86_64)**: ejecución real del builder inmutable
  del store, construcción de los 7 paquetes, verificación de payload/metadata/
  symlinks, segundo build independiente con `$PREFIX/bin/dpkg-deb` oculto,
  fallos cerrados y comparación cross-backend de `drvPath`/`outPath`/NAR hash/
  referencias. `--selinux simulated` se registra explícitamente como
  simulación, nunca como enforcement del kernel.
- **Termux Runtime MicroVM (aarch64, SELinux enforcing)**: cualificación final
  con policy AOSP aplicada por el kernel y seccomp del guest.
- **AVD Android completo**: solo para comportamiento de framework/APK/Termux
  app; no se usa para la iteración de Recipe v4.
- **Runtime del payload**: distinto de la construcción. RV4-1 cualifica
  construcción y estructura; la ejecución funcional del payload en Android no
  es un gate de esta tarea y se reporta aparte.

## 7. Compatibilidad histórica y controles

- Catálogo público, snapshot firmado, `catalog.tsv`, metadata firmada y cache
  binaria: **sin cambios**; no se regeneró ni publicó nada.
- `v1`, `v2`, `v3`: mismos scripts y mismas identidades; `s1BuilderContract`
  conserva `schema=1`, `stage=parity-locked-s1`, `pinned=false`.
- Un paquete histórico no lleva campos v4; un paquete v4 lleva
  `recipe_version=4`, `toolchainId`, `toolchainDigest` y el catálogo v4 lleva
  `recipeV4Contract` con `enabledByDefault=false`.
- Fallos cerrados comprobados: `--recipe-version 4` sin manifiesto; manifiesto
  de otra arquitectura/alterado; `toolchainDigest` ajeno en el paquete; ausencia
  de toolchain en `reconstruct`/`generate`/`reuse`/`snapshot`/híbrido; paquete
  v4 sin `toolchainId`/`toolchainDigest`; paquete v1–v3 con campos de toolchain
  v4; `recipe_version` desconocido; en el AVD: bash mutable rechazado, digest
  incorrecto rechazado, builder inmutable ausente falla sin fallback a
  `$PREFIX/bin/bash`.

## 8. Integración RV4-2 implementada

1. **Selección explícita v1/v2/v3/v4**: cada paquete declara
   `recipe_version` (manifiesto) y el catálogo expone `recipeVersion`. Los
   paquetes v4 exigen además `toolchainId` y `toolchainDigest` coincidentes con
   el manifiesto activo; los paquetes v1–v3 no pueden llevar campos de
   toolchain v4. Al coexistir con v4, el catálogo anota `recipeSelection`
   (`mode=explicit-per-package`, `supported=[1,2,3,4]`, conteos, identidad del
   toolchain) y todos los paquetes llevan `recipeVersion`; sin v4 los catálogos
   históricos quedan byte a byte como antes.
2. **Flake canónico y procedencia**: `gen-flake.py` reconstruye el `.drv` v4 con
   `inputDrvs` del paquete + 54 `drvPath` del toolchain y `inputSrcs` al `.deb`
   fijado, materializa el toolchain en `hiddenDrvs` y expone `catalogId`,
   `recipeV4Contract`, `meta.recipeVersion`/`meta.toolchainDigest`. La
   `provenance.catalogId` incluye `recipeV4Contract` y `recipeSelection`.
3. **Seed del toolchain en bootstrap**: `recipe-v4-toolchain-seed.py` verifica
   manifiesto + descriptor + export NAR + firmas Ed25519 con la clave pública de
   metadatos e importa el cierre con `nix-store --import`. `build-bootstrap.sh`
   lo ejecuta antes de resolver semillas si se le pasan
   `RECIPE_V4_TOOLCHAIN_SEED/MANIFEST/EXPORT`; la frontera
   `bootstrapBoundary.independentOfRecipeV4=true` evita ciclos. El descriptor
   declara `initialTrust`, `importMechanism`, `privateOnly=true` y
   `published=false`.
4. **Candidatos schema 2**: `candidate-provenance.py` emite `schema=2` con un
   bloque `toolchain` firmado (hashes de manifiesto/export, identidad, frontera,
   confianza inicial). `release-policy.py` sigue usando la misma maquinaria de
   política; ningún gate de release se rebajó y NPS-006 sigue STAGED.
5. **Migración mixta y rollback**: `termux-nix-migrate-profile.py` valida
   `recipeVersion`/`toolchainDigest`, el cierre lógico mixto y registra la
   generación en el plan/verificación. `termux-nix migrate-profile` respalda
   perfil, `activation.current`, catálogo firmado (`catalog.tsv` y `.sig`),
   `snapshot.json(.sig)`, flake firmado y configuración de caché; usa
   `nix profile add --remove-element` (una sola generación) cuando el Nix lo
   soporta y expone `--rollback DIR` para restaurar todo el estado previo.
6. **Cobertura completa privada**: `ci/recipe-v4-full-catalog.sh` (workflow
   `recipe-v4-catalog.yml`, artefactos privados) generó el 2026-12-31 con los
   índices APT de Termux:
   - `x86_64`: 3077 stanzas / 3071 paquetes expuestos y reconstruidos con éxito,
     0 exclusiones, 54 hiddenDrvs; `catalogId=6aedf2898d06064a3291c6a65d230d23a5f5037efb113909feef0f735e319724`;
     `toolchainId=termux-recipe-v4-x86_64-819b0a64f585ce60`.
   - `aarch64`: 3082 stanzas / 3076 paquetes expuestos y reconstruidos con
     éxito, 0 exclusiones, 54 hiddenDrvs;
     `catalogId=05ead7a5e52dd72d2624d5684ad2bcdcc70ec14f3b7e5d5eef620eeb29bce57c`;
     `toolchainId=termux-recipe-v4-aarch64-03cf65b9d0e641d5`.
   - Fallos/motivos explícitos del conversor en ambos: `unresolved=[]`,
     `missing_dependencies=[]`, `version_violations=1` (`tsduck-plugins`
     requiere `libtsduck = 3.45.4798-2`, índice ofrece `3.46.5001`),
     `closure_conflicts=49`, `cycles=0`, `build_cycles=0`; `gen-flake`
     `skipped=0`. No se redujo cobertura para ocultarlos.
   - `termux-catalog-parity.py verify --strict-catalog --require-provenance`
     pasó con 3071/3076 filas y las firmas privadas se verifican si se firma
     con la clave de metadatos.

## 9. Comandos de reproducción

```bash
# Unitarios
TMPDIR=/home/leonisauro/Develop/.tmp/rv4-tests python3 -m unittest tests.test_recipe_v4 -v

# Verificar manifiesto
python3 scripts/recipe-v4-toolchain.py verify \
  --manifest toolchains/recipe-v4/x86_64.json --arch x86_64

# Preparación host + paridad Nix (requiere Nix 2.36 y /data/data escribible)
bash ci/recipe-v4-host.sh --arch x86_64 \
  --index pilot/recipe-v4/Packages-x86_64 --live-index Packages \
  --out-dir /path/out

# Cualificación completa Recipe v4 en CI (host x86_64/aarch64 + Fast/PRoot +
# SELinux simulado + MicroVM aarch64 final; sin publicación)
gh workflow run recipe-v4-pilot.yml --repo Leonisaurov/termux-nix \
  --ref feat/recipe-v4-immutable-builders -f run_microvm=true

# Cualificación de locks/Python con el Nix 2.36.0 revisión 6 reconstruido
# (usar el run_id de build.yml con debs-x86_64/debs-aarch64; sin publicación)
gh workflow run baseline-regressions.yml --repo Leonisaurov/termux-nix \
  --ref feat/recipe-v4-immutable-builders -f nix_build_run_id=<RUN_ID>

# Catálogo privado Recipe v4 completo para una arquitectura (sin publicar)
bash ci/recipe-v4-full-catalog.sh --arch x86_64 \
  --index Packages-x86_64 --out-dir /path/full-x86_64

# Workflow privado de catálogo completo firmado (solo artefacto de Actions)
gh workflow run recipe-v4-catalog.yml --repo Leonisaurov/termux-nix \
  --ref feat/recipe-v4-immutable-builders -f arch=both
```

## 10. Cierre de integración RV4-3 (2027-01-01)

### 10.1 Snapshot consumible y procedencia (RV4-GAP-001)

- `scripts/recipe-v4-private-catalog.py` es el cierre firmado único:
  1. firma `catalog.tsv`, `termux-flake.tar.gz`, manifiesto/export/descriptor
     del toolchain con la clave Ed25519 de metadatos;
  2. construye `snapshot.json` con el conjunto completo de componentes
     obligatorios (`catalog.tsv`, `catalog.tsv.sig`, `termux-flake.tar.gz`,
     `termux-flake.tar.gz.sig`), calcula el id canónico con la misma fórmula
     que `snapshot_check()` de `scripts/termux-nix` y firma el snapshot ya
     completado;
  3. ata el seed autenticado y la identidad del toolchain a la misma
     generación;
  4. genera y firma `candidate-info.json` schema 2;
  5. verifica el artefacto con los consumidores reales:
     `snapshot_check()` de `scripts/termux-nix`, `candidate-provenance.py` y
     `recipe-v4-toolchain-seed.py`.
- `ci/recipe-v4-full-catalog.sh` usa ese cierre con `--key-file` obligatorio y
  `--pubkey`; `ci/recipe-v4-catalog.yml` pasa clave pública, commit/ref fuente
  y `--nix-parity`. Casos negativos cubiertos en
  `tests/test_recipe_v4_private_catalog.py`: firma incorrecta/ausente,
  arquitectura incorrecta, toolchain incorrecto, componente alterado,
  metadata v4 obligatoria ausente y seed ausente.

### 10.2 Migración real entre generaciones (RV4-GAP-002)

- `scripts/termux-nix-migrate-profile.py` migra elementos planos legacy **y**
  elementos canónicos de generaciones anteriores cuyo `outPath` no coincide con
  el catálogo objetivo. Política `all-termux-catalog` o selección explícita
  `--package NAME`; `--target-recipe-version N` restringe la generación
  objetivo. Un paquete no seleccionado se preserva sin tocar; prioridades y
  elementos inactivos se conservan.
- El plan registra `source` (hashes del manifiesto, catálogo, flake y
  `catalogId`/generaciones/toolchain) y, por paquete, `oldElements` (elemento,
  tipo, storePaths, prioridad, estado) y `target` (outPath, drvPath,
  publishedDrvPath, toolchain, receta).
- `termux-nix migrate-profile` adquiere `EXT_LOCK` → `$PROFILE.lock` →
  `$STATE_DIR/lock.flock` **antes** de leer o fijar el perfil, el flake y el
  catálogo. Antes de mutar revalida el pin exacto con el subcomando
  `verify-source` (rechaza plan obsoleto o mutación competidora). Admite
  `--plan-out FILE`, `--apply-plan FILE` y `--recover`; la aplicación sigue
  usando `nix profile add --remove-element` atómico cuando el Nix lo soporta.

### 10.3 Rollback transaccional del catálogo (RV4-GAP-003)

- El respaldo de migración conserva: `$CONF_DIR/current` (puntero al snapshot
  content-addressed), `catalog.tsv(.sig)`, la vista estable
  `$CONF_DIR/termux-flake` (por `dir-sync` desde el snapshot cuando coincide),
  `flake-registry.json`, manifiesto/seed del toolchain (y firmas),
  `nix.conf` de `$CONF_DIR` y `$PREFIX/etc/nix`, `activation.current` y
  `activation.tsv`.
- **Nunca** se sobrescriben ficheros dentro de `$CONF_DIR/snapshots/<sid>`: el
  rollback solo restaura el enlace `current` y materializa la vista estable
  desde el snapshot inmutable correspondiente.
- Transacción durable en `$STATE_DIR/.profile-migrate.tx` con fases
  (`prepared`, `mutating`, `mutated`, `activating`, `committed`,
  `rolled-back`) y registro en `<backup>/phases.tsv`. Cualquier operación con
  tx pendiente falla cerrado; `migrate-profile` la recupera antes de continuar
  (`--recover` explícito también). La recuperación y el rollback son
  idempotentes.
- Tests en `tests/test_profile_migration.py`: migración canónica v1→v4 y mixta,
  selección explícita, plan obsoleto/mutación de perfil y catálogo, espera de
  locks antes de leer el perfil, rollback completo con dos snapshots
  content-addressed intactos y rollback repetido, recuperación de tx tras
  interrupción y fallo en activación.

### 10.4 Paridad Nix del catálogo completo

- `scripts/verify-recipe-v4-full-parity.py` evalúa con Nix 2.36 el attrset
  completo `packages.<system>` (y `checks.<system>` para los dos wrappers de
  reparación `vim`/`neovim`) con 2 procesos Nix por arquitectura, compara
  `drvPath`/`outPath` con `catalog.json`, verifica el contenido materializado
  de cada `.drv` y reconcilia stanzas APT crudas contra paquetes únicos
  seleccionados. Conserva `versionViolations`/`closureConflicts` y marca
  explícitamente `installabilityClaimed=false`.

### 10.5 Bootstrap, cache y cualificación integrada

- `.github/workflows/recipe-v4-integrated.yml` construye para x86_64 y aarch64:
  toolchain S1 v1, catálogo privado v4 completo firmado (snapshot + schema 2),
  cache binaria privada firmada con derivaciones v4 reales construidas en
  Termux Runtime, y bootstrap privado con Nix revisión 6, scripts actuales,
  seed autenticado y perfil sembrado.
- `scripts/build-bootstrap.sh` exige seed autenticado cuando el catálogo declara
  Recipe v4, rechaza desajustes catálogo/toolchain y sin autenticación, y crea
  raíces GC para los 108 inputs inmutables (54 outputs + 54 `.drv`).
- `ci/recipe-v4-integrated-runtime.sh` cualifica en Termux Runtime (sin Nix
  simulado): identidad Nix revisión 6, bootstrap/snapshot/toolchain firmados,
  perfil fresco v4, Python/python-pip/python-yt-dlp, git/ripgrep, Vim/Neovim
  funcionales, sustitución autenticada desde la cache privada, rechazo de
  narinfo sin firma, ejecución real de `figlet` v4 desde su `.deb` en la cache,
  `pkg`/`nix profile` interop, reinstalación, GC y persistencia entre sesiones.
- `ci/recipe-v4-migration-runtime.sh` crea con Nix real un perfil canónico v1
  + v4, ejecuta la migración a v4 y el rollback.

### 10.6 Resultados verificados RV4-3

- **Catálogo completo + paridad Nix** (`recipe-v4-catalog` run `53233683048`,
  head `bee9ccb`, **success**):
  - x86_64: 3081 stanzas → 3073 paquetes únicos expuestos/reconstruidos, 0
    excluidos, 54 `hiddenDrvs`,
    `catalogId=d73591eb385f6e12d16d64d1703bdab8d3c6c4555b409763af369d227d2f014a`;
    paridad Nix 3073/3073 `drvPath`/`outPath`, 3073 `.drv` verificados, 2
    procesos Nix.
  - aarch64: 3086 stanzas → 3078 paquetes, 0 excluidos, 54 `hiddenDrvs`,
    `catalogId=df40ab8729c538077ea03dc32cc2e76955616d5816b7d5ea5b12cf44b93f74da`;
    paridad Nix 3078/3078, 3078 `.drv` verificados, 2 procesos Nix.
  - Motivos explícitos en ambas: `versionViolations=1` (`tsduck-plugins` →
    `libtsduck = 3.45.4798-2`, índice `3.46.5001`), `closureConflicts=49`,
    `converterUnresolved=0`, `missingDependencies=0`, `cycles=0`,
    `buildCycles=0`, `genFlakeSkipped=0`; `installabilityClaimed=false`.
- **Candidato privado y cualificación integrada** (run `53241292058`, código
  `c178f88`, **success**):
  - bootstrap x86_64 sha256
    `97c2a04c43e9b307242c5c2936ea754fbc3bfcfe020d0c8b3c7ece11414dde8a`;
    aarch64 `5976ba6a69ab15f06614302a91db2bbfc1cfe360e31f6013fcb3008e2f2b8bc1`;
  - cache privada firmada: cierre de 142 paquetes, 285 narinfos/NAR por
    arquitectura (163 602 165 B x86_64; 157 656 788 B aarch64);
  - `Termux Runtime fast (x86_64)`: **52/52 PASS**;
  - `Termux Runtime fast-selinux-sim (x86_64)`: **52/52 PASS**;
  - `Termux Runtime proot (x86_64)`: **46 PASS / 0 FAIL / 6 SKIP** (PRoot no
    permite el socket GC local de Nix);
  - migración real desde perfil canónico pre-v4 (v1 `fortune` + v4
    `python`/`sl` + semillas): **18/18 PASS** en los tres backends x86_64;
  - MicroVM aarch64 SELinux enforcing (modo low-memory, `-m 256M`): **31
    PASS / 0 FAIL / 21 SKIP**; `selinux_enforcing_verified=true`,
    `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`, Nix revisión 6 y 108
    raíces GC verificadas; los 21 SKIP son las pruebas que requieren servidor
    local/evaluación del flake completo y están cubiertas en los backends
    x86_64 anteriores.
- Evidencia detallada:
  `docs/evidence/recipe-v4-rv4-3-2027-01-01.md` y
  `docs/evidence/recipe-v4-rv4-3-2027-01-01/`.
