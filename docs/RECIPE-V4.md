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
  solo en los paquetes v4; `catalog_provenance` incluye esos campos en
  `derivationRev` (los catálogos históricos no cambian). La integración
  `reuse`/`checkpoint` de catálogo rechaza v4 explícitamente (es RV4-2).
- `scripts/build-catalog.sh` y `scripts/catalog-checkpoint.py`: aceptan
  `--recipe-version 4 --toolchain-manifest FILE` y lo pasan al conversor y a la
  verificación de salidas.
- `scripts/recipe-v4-toolchain.py`: genera/verifica manifiestos y escribe la
  expresión S1 v1 para construir el toolchain.
- `scripts/recipe-v4-toolchain-build.py`: construye el toolchain con Nix real,
  verifica drvPath/outPath, calcula NAR hashes y exporta el cierre `.nar`.
- `scripts/verify-recipe-v4-parity.py`: compara la reconstrucción Python con
  Nix 2.36 real (`nix-instantiate` + `nix derivation show` + `.drv` en store +
  `nix-store --query --references`).
- `ci/recipe-v4-host.sh`: ejecuta host prep completo y produce el bundle AVD.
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
  de toolchain en `reconstruct`/`generate`; reuse/checkpoint con v4; en el AVD:
  bash mutable rechazado, digest incorrecto rechazado, builder inmutable
  ausente falla sin fallback a `$PREFIX/bin/bash`.

## 8. Contrato de integración RV4-2 (pendiente)

RV4-1 **no** implementa el catálogo completo ni la migración de perfiles. RV4-2
debe cubrir, como mínimo:

1. **Selección del catálogo**: generación de un catálogo privado v4 completo y
   decidir el mecanismo de coexistencia v1/v2/v3/v4 (por paquete o generación),
   con `recipeVersion` y `toolchainDigest` obligatorios y sin reinterpretación
   ambigua.
2. **Exposición canónica en el flake**: `FLAKE_NIX`/`gen-flake` con hidden drvs
   del toolchain, `catalogId` v4 y pin del manifiesto; conservar el flake
   público actual.
3. **Bootstrap seeds**: fijar el toolchain base en el bootstrap (o bootstrap de
   seed que lo importe), documentar la confianza inicial y evitar ciclos.
4. **Generación de binary cache**: construir, firmar y publicar narinfos v4
   solo tras autorización; los `.drv` v4 llevan `inputDrvs` al toolchain y
   `inputSrcs` al `.deb` fijado, y Nix debe poder sustituir toolchain/salidas
   sin usar el prefijo mutable.
5. **Compatibilidad mixta**: perfiles con paquetes v1/v2/v3 y v4; el
   `catalog.tsv`, snapshot y metadata firmados deben declarar la generación; no
   mezclar clave de firma/metadata con la generación pública sin versionado.
6. **Migración de perfiles existentes**: plan reversible (perfil de usuario
   intacto hasta autorización), verificación de referencias lógicas y de
   runtime, rollback a la generación anterior.
7. **Rollback**: restaurar metadata/firma/cache pública y perfil anterior sin
   tocar artefactos inmutables publicados.
8. **Transición de distribución pública**: nueva generación firmada, política
   de release sin rebajar gates (`qualification_incomplete` /
   `promotionEligible=false` mientras falte evidencia), preservación de
   `v0.4.2-m22` y de la brecha 16 KiB; NPS-006 solo se cerrará cuando la
   migración completa esté cualificada.
9. **Integración en `reuse`/`snapshot`** de `gen-flake` (hoy rechaza v4 de
   forma explícita) y en `gen-batch-nix.py`/`repo-pilot.py`/`multirepo-catalog.py`
   si el despliegue v4 los usa.
10. **Requisitos de cualificación nativa**: repetir el piloto en aarch64
    Android real (dispositivo o emulador arm64) y completar la ejecución de
    payloads; hasta entonces aarch64 solo tiene construcción de toolchain S1 y
    paridad de derivaciones en host.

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

# Cualificación de locks/Python con el Nix 2.36.0 revisión 5 reconstruido
# (usar el run_id de build.yml con debs-x86_64/debs-aarch64; sin publicación)
gh workflow run baseline-regressions.yml --repo Leonisaurov/termux-nix \
  --ref feat/recipe-v4-immutable-builders -f nix_build_run_id=<RUN_ID>
```
