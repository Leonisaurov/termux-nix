# CATALOG-SYNC.md — brecha catálogo→flake y lotes focalizados (B16)

Estado vigente (2026-12-18, cierre de sesión `dfc55c9`): `scripts/catalog-flake-gap.py`
implementado (Python puro, sin Nix ni red) y probado contra el snapshot x86_64
publicado. El catálogo publicado tiene 3064 paquetes APT (3067 filas en
`catalog.tsv` con 3 propios); tras completar la **cola de lotes focalizados**
(último lote `50242999370` `atuin`, `publish` `50243360464` success,
snapshot x86_64 `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`,
`generated 2026-12-18T06:54:37Z`) el flake x86_64 expone **3064/3064** y
faltan **0 gaps** (**0 lotes**; `ci/catalog-batches-x86_64.tsv` regenerado en
`dfc55c9`, solo cabecera). Snapshot aarch64
`1773173c4ca720a542a8ab6d86d327e6fc1764b2b0c7ecbc92febd711b06c40a`
(`publish` `50230012487`). `octomap-static` sigue convertido pero no
instalable aparte por la restricción de versión de `octomap` (no es gap del
flake). Histórico: lote 10 `50231006292`/`publish` `50232311147`/`748474fd…`
dejó 2869 expuestos y 195 gaps/5 lotes; cortes previos 2549/515/13,
2589/475/12, 2466/598/15 y 2410/654/17. Los lotes focalizados posteriores
fueron `50232435481`, `50234397855`, `50236453407`, `50239021113`
(`947088fe…`), `50240633849`, `50241902982` (`487da0d0…`) y `50242999370`
(`9ae1aa95…`).


Histórico (no confundir con lo vigente):
- Auditoría inicial (2026-12-17): 2410 expuestos, 654 gaps (647 mismatch +
  7 dep; 17 lotes); el checkpoint tenía 1964 entradas legacy de 3 columnas y
  por eso `select` clásico solo veía 107 pendientes (B16 a medias).
- Primera tanda (2026-12-18): lotes `50201995056` (39/39) y `50204757651`
  (11/11) dejaron **2466 expuestos, 598 gaps (595 mismatch + 3 dep) en 15
  lotes** (snapshot `aa5b28c3…`).
- Segunda tanda: corte lotes 1+2 **2549 expuestos, 515 gaps (todos mismatch),
  13 lotes** (`5faa98d4…`/`fc891af4…`); corte lote 3 `50216959137` →
  `2589/475/12` (`88fec2b9…`).
Las cifras vigentes se regeneran tras cada publicación.

## Algoritmo (`scripts/catalog-flake-gap.py`)

Entrada: `--packages-json`, `--catalog-tsv`, opcional `--report` (informe JSON
de `gen-flake.py`, evita reconstruir) y `--done-file` (anota entradas
legacy/faltantes). Sin `--report` replica el filtrado de `gen-flake.py` con su
`reconstruct`, así que el resultado es determinista e idéntico al del flake.

1. **Categorías de gap**: `mismatch` (la salida reconstruida no coincide con
   `catalog.tsv`), `dep` (dependencia no expuesta, propagada en punto fijo),
   `absent` (sin fila publicada) y `collision` (colisión de atributo).
2. **Cierre de dependencias**: para cada gap calcula el cierre transitivo
   (`depends` de `packages.json`) y lo desglosa en `gap_deps` (también gaps),
   `published_deps` (ya expuestas) y `unknown_deps`.
3. **Lotes focalizados** (`--max-batch`, 40 por defecto): semilla por
   prioridad, añade su cierre pendiente en orden topológico (dependencias
   antes que dependientes) y rellena con otros paquetes cuyo cierre compartido
   quepa, reutilizando el cierre ya incluido. Si un cierre supera el lote, el
   lote se llena con su prefijo topológico y la semilla espera al siguiente.
   Orden por defecto: popularidad (número de dependientes directos) y nombre.
   Con `--priority`: `cmake`, `ninja`, `neovim`, compiladores/intérpretes
   (`clang`, `rust`, `python`, `nodejs`, `openjdk-21`, `openjdk-17`), `git` y
   utilidades populares (`ripgrep`, `jq`, `tmux`, `vim`, `emacs`, `nano`,
   `curl`, `wget`, `openssh`, `make`, `pkg-config`, `tar`, `gzip`, `xz-utils`,
   `unzip`, `zip`, `tree`, `htop`, `fzf`, `fd`, `lsof`, `strace`, `less`,
   `man`, `bash`, `coreutils`, `findutils`, `sed`, `grep`, `gawk`, `openssl`),
   luego el resto por dependientes/nombre.
4. **Verificación explícita (`probes`)**: estado de `cmake`, `ninja` y
   `neovim` (`exposed`/`mismatch`/`dep`/`absent`) y de `meson`, `cargo` y `go`.
   Estos tres últimos no existen como paquetes sueltos en termux-main APT
   (`no-apt`), se listan en `unavailable` y nunca entran en un lote.

Salidas: resumen humano; `--out-json FILE` (gaps_detail, closures, batches,
probes); `--out-tsv FILE` (una fila por gap con lote, orden, categoría y
tamaños de cierre); `--print-batches` (una línea
`gh workflow run catalog.yml -f arch=x86_64 -f packages="..."` por lote);
`--batch N` (imprime solo los paquetes del lote N).

```bash
python3 scripts/catalog-flake-gap.py \
  --packages-json packages.json --arch x86_64 \
  --catalog-tsv catalog.tsv --done-file catalog-done-x86_64.tsv \
  --priority --max-batch 40 \
  --out-json gap.json --out-tsv ci/catalog-batches-x86_64.tsv
python3 scripts/catalog-flake-gap.py ... --print-batches
python3 scripts/catalog-flake-gap.py ... --batch 1
```

## `catalog-checkpoint.py --verify-outputs`

Sin la opción, `select` conserva la semántica por huella/versión (las pruebas
existentes no cambian). Con `--verify-outputs` reconstruye el `outPath` esperado
con `gen-flake.py` y marca pendientes con motivo `output-mismatch` los paquetes
cuyo store path registrado difiere del actual, incluidas las entradas legacy
de 3 columnas que antes se aceptaban por versión. En la auditoría inicial
(2026-12-17, snapshot x86_64 de entonces), `--verify-outputs` convertía los
107 pendientes en 654 (la brecha de aquel snapshot); la brecha vigente es la
de la sección de estado (**0 gaps** tras el cierre `9ae1aa95`/`dfc55c9`;
los cortes 195, 475, 515 y 598 son históricos). Requiere
`packages.json` del catálogo encendido; es opcional y no se activa por
defecto.

```bash
python3 scripts/catalog-checkpoint.py select --packages-json packages.json \
  --done-file catalog-done-x86_64.tsv --arch x86_64 --state-file state.json \
  --converter-rev apt-semantics-2 \
  --store-dir /data/data/com.termux/files/usr/nix/store \
  --max-packages 40 --verify-outputs \
  --pending-out pending.txt --batch-out batch.txt --reasons-out reasons.tsv
```

`scripts/build-catalog.sh --verify-outputs` pasa la opción a `select`. En
`.github/workflows/catalog.yml` el input booleano `verify_outputs` (default
`false`) la activa tanto en `check` como en `catalog`; el comportamiento por
defecto y el schedule no cambian.

## Workflow `catalog.yml`: `packages_file`

Nuevo input opcional `packages_file`: lista de paquetes separada por espacios,
líneas, tabs o comas (alternativa a `packages`). Se normaliza reemplazando
separadores por espacios; si `packages` no está vacío, manda `packages`. En
`check` cualquiera de los dos fuerza el build focalizado sin comparar el
catálogo global; en `catalog` se pasa como `--package` a `build-catalog.sh`
(un solo lote explícito, reutilizando la cache remota). `validate` compila
`scripts/catalog-flake-gap.py` y ejecuta `tests.test_catalog_flake_gap`.

## Plan de lotes x86_64 y ejecución

**Histórico (auditoría inicial 2026-12-17)**: `ci/catalog-batches-x86_64.tsv`
contenía 17 lotes (≤40) sobre 654 gaps (2410 expuestos). El primer lote
histórico era:

```
cmake emacs nano libjpeg-turbo openjdk-21 openjdk-17 libtiff libwebp \
python-numpy libslirp libusbredir qemu-common gdk-pixbuf librsvg libheif \
gst-plugins-base libspice-server libjxl leptonica libjasper proj ghostscript \
graphicsmagick libmicrohttpd poppler libavif libgd graphviz libgsf \
libraptor2 opengl djvulibre imlib2 libcaca libraw imagemagick tesseract \
mupdf libv4l ffmpeg
```

`cmake` (y `cmake-curses-gui`) se construyó antes en `50164235930`
(`--package "cmake cmake-curses-gui"`: drv `89gp2gp0…` → out `ldi561mz…`,
coincide con la reconstrucción actual), y el resto del lote histórico se
construyó en `50201995056` (39 paquetes, 37 paths nuevos). El estado vigente
Estado vigente y lotes regenerados: secciones «Resultados 2026-12-18
(segunda tanda, lotes 1..10)» y «Regeneración tras cada publicación». Comando
histórico para el orquestador:

```bash
gh workflow run catalog.yml -f arch=x86_64 -f packages="emacs nano libjpeg-turbo openjdk-21 openjdk-17 libtiff libwebp python-numpy libslirp libusbredir qemu-common gdk-pixbuf librsvg libheif gst-plugins-base libspice-server libjxl leptonica libjasper proj ghostscript graphicsmagick libmicrohttpd poppler libavif libgd graphviz libgsf libraptor2 opengl djvulibre imlib2 libcaca libraw imagemagick tesseract mupdf libv4l ffmpeg"
```

Para el resto de lotes, regenerar `--print-batches` con el snapshot
actualizado tras cada publicación (los paquetes ya hechos salen solos) o pasar
la línea correspondiente de `ci/catalog-batches-x86_64.tsv` al input
`packages`/`packages_file`. **Histórico de la primera tanda**: tras sus lotes
`50201995056` y `50204757651` quedaron 598 gaps (595 mismatch + 3 dep) en 15
lotes (`python-numpy` salió en el lote 1 y `libtatsu` en el parcial 2; 3
`dep`: `asciidoc`, `mycli`, `python-yt-dlp`). La tanda vigente se detalla
abajo. Regenerar el TSV y la lista de `dep` tras cada publicación.

### Resultados 2026-12-18 (segunda tanda, lotes 1..10)

Resumen: **10 lotes publicados, 40/40 cada uno (lote 1: 34 paths nuevos;
lotes 2..10: 40 paths nuevos cada uno)**. Tras el lote 10 (`748474fd`,
`ci/catalog-batches-x86_64.tsv` regenerado): **2869 expuestos, 195 gaps
(todos mismatch, 0 dep), 5 lotes**.

| Lote | Run `catalog` | Resultado | Snapshot x86_64 | Exposición |
| --- | --- | --- | --- | --- |
| 1 | `50213437952` | 40/40, 34 paths nuevos; `publish` `50214777980` | `97b47953…` (agregador `b08c04b4…`) | 2509 |
| 2 | `50215390219` | 40/40, 40 paths nuevos; `publish` `50216265744` | `5faa98d4…` (agregador `fc891af4…`) | 2549 |
| 3 | `50216959137` | 40/40, 40 paths nuevos | `88fec2b9…` | 2589 |
| 4 | `50218871516` | 40/40, 40 paths nuevos | `3d749964…` | 2629 |
| 5 | `50221739143` | 40/40, 40 paths nuevos | `b0a13160…` | 2669 |
| 6 | `50223496520` | 40/40, 40 paths nuevos | `f03a687d…` | 2709 |
| 7 | `50225721953` | 40/40, 40 paths nuevos | `50288166…` | 2749 |
| 8 | `50227349098` | 40/40, 40 paths nuevos | `79af581e…` | 2789 |
| 9 | `50229080290` | 40/40, 40 paths nuevos | `709453f2…` | 2829 |
| 10 | `50231006292` | 40/40, 40 paths nuevos; `publish` `50232311147` | `748474fd…` | **2869** |

Brecha histórica tras lote 10 (`50231006292`, publish `50232311147`, snapshot
`748474fd…`): 195 gaps mismatch, 0 dep, 5 lotes. Snapshot aarch64 actualizado
`1773173c…` (`publish` `50230012487`) con nuevas plantillas/S2. Histórico
previo: corte lotes 1+2 `2e7ba02` 2549/515/13; lote 3 anterior en el encargo
`9296662` 2589/475/12 (sin log de run adjunto).

### Resultados 2026-12-18 (cierre de sesión): cola final y lote `atuin`

Tras lotes 1..10 la cola heredada y los lotes focalizados restantes
completaron el catálogo x86_64:

- `50232435481` (cola heredada) y `50234397855`, `50236453407`,
  `50239021113` → snapshot `947088fe…`: 3047 expuestos, 17 gaps (todos
  mismatch, 0 dep); `50240633849` reconstruyó 35 paquetes ya expuestos sin
  cambiar el snapshot (publicación idempotente `50241299372`).
- `50241902982` (17 gaps: `php-apache`, `composer`, `php-*`, `phpmyadmin`,
  `pkgfile`) → publish `50242415340`, snapshot `487da0d0…`: 3063 expuestos,
  1 gap.
- `50242999370` (`atuin`, actualizado a `18.29.0` en el índice APT durante la
  sesión; el catálogo tenía `18.28.0-1`) → publish `50243360464`, snapshot
  final `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`
  (`generated 2026-12-18T06:54:37Z`): **3064 expuestos, 0 gaps (mismatch 0,
  dep 0), 0 lotes**. `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9`
  (solo cabecera) con índice APT verificado y `catalog-done-x86_64.tsv`
  publicado. `octomap-static` sigue convertido pero no instalable aparte por
  la restricción de versión de `octomap` (no es gap del flake). Snapshot
  aarch64 `1773173c…` (`publish` `50230012487`).

### Histórico: primera tanda (2026-12-18) — lote 1

`catalog` `50201995056` (x86_64, 39 paquetes sin `cmake`/`cmake-curses-gui`
ya construidos) **success**: `== construir lote (39 paquetes, max-jobs 2)`,
`construidos 39/39 (fallidos 0)`, `lote listo: 39 paquetes, 37 paths nuevos`;
tar `catalog-cache-x86_64-133.tar.gz` (373.550.458 B) subido al Release
`catalog-cache` y `publish` `50203067239` success (snapshot x86_64
`1c80bd8e…`). El flake publicado pasa de 2412 a **2453 paquetes expuestos**
y ya incluye `emacs`, `nano`, `ffmpeg`, `openjdk-17`, `openjdk-21`,
`libjpeg-turbo`, `python-numpy`, etc. El lote 2 y los siguientes se regeneran
con el índice APT actual y el snapshot `1c80bd8e…` usando el mismo comando
`catalog-flake-gap.py --priority --max-batch 40` (el TSV versionado se
actualiza tras cada publicación).

Lote parcial 2 (`catalog` `50204757651`, 11 paquetes de ese lote:
`python-pillow cups flex librasqal libsixel python-psutil valac e2fsprogs
libapt-pkg-perl libgee libtatsu`): **11/11 construidos, 0 fallidos, 9 paths
nuevos**; `publish` `50205254288` success, snapshot x86_64 `aa5b28c3…`,
flake con **2466 paquetes expuestos**.

Regeneración tras la primera tanda (índice APT x86_64 + snapshot
`aa5b28c3…`, 2026-12-18, **histórico**): `catalogo=3064 expuestos=2466
gaps=598 (mismatch=595 dep=3)`, **15 lotes** (≤40). El lote 1 de entonces
era: `python-torch mpv chafa gpac librttopo libspatialite gdal libsecret
libvips libwv mono mpd notcurses oathtool openjdk-21-x panda3d pcaudiolib
espeak python-bcrypt python-brotli python-greenlet python-pycryptodomex
python-pynacl vamp-plugin-sdk android-tools aubio bc bdsup2sub bitcoin dar
dcmtk docbook-xsl dpkg-perl harfbuzz-icu texlive-bin libdebuginfod elfutils
libdwarf libtool check` (histórico; sustituido por el TSV vigente de 6
lotes tras el lote 9).

## M20: validador incremental del catálogo publicado (corte 2026-12-18)

`scripts/validate-catalog.py` (docstring 1-89) valida el catálogo ya
publicado sin reconstruirlo, por capas fail-closed (`published`/
`installable`/`executable`/`functional`/`autonomous-verified`/`incompatible`/
`partial`), con cierre transitivo, binding S2 contrastado con
narinfo/checkpoint/scripts/hostTools, `--catalog-tsv` (resuelve versiones
legacy y `openssh`), `--only`/`--family`/`--changed-from`, y known-issues
verificables. Registros: `catalog/canaries.json` (8 familias, 29 canarios
únicos) y `catalog/known-issues.json` (`octomap-static`). Tests:
`tests/test_validate_catalog.py` (32 tests).

Evidencia real con el catálogo publicado x86_64/aarch64 (`catalog-done-*.tsv`,
`narinfo-index-*.tar.gz` de la release `catalog-cache` y `catalog.tsv`):

| Corrida | rc / ok | selected | errors | contradictions | by_state | Informe |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Canarios x86_64 (`--only` 29) | 0 / true | 29 | 0 | 0 | 27 `installable` + 2 `autonomous-verified` (`ripgrep`, `zlib`) | `docs/evidence/m20/validate-catalog-canaries-x86_64.json` (sha256 `301d2a86…6a00f`) |
| Canarios aarch64 (`--only` 29) | 0 / true | 29 | 0 | 0 | 27 `installable` + 2 `published` (`golang`, `jq`); 0 `autonomous-verified` | `docs/evidence/m20/validate-catalog-canaries-aarch64.json` (sha256 `b7ff4d4b…1e810`) |
| Completa x86_64 | 1 / false (fail-closed) | 3064 | 17 | 0 | `installable=1744`, `published=1317`, `autonomous-verified=2`, `incompatible=1` (`octomap-static`) | `docs/evidence/m20/validate-catalog-full-x86_64-summary.json` (informe original 4.6 MB no versionado) |

La corrida completa falla cerrada por 17 errores `cierre-no-verificable` de
dependencias de entradas legacy de 3 columnas sin metadatos (p. ej. `abduco`
→ `dvtm-0.15-4-x86_64`; `aidl` → `googletest`; `transmission` →
`natpmpc`/`miniupnpc`), no por contradicciones (0) ni por gaps nuevos del
flake. Límites declarados por el propio validador (`validation_limits`):
`recipeHash`/`transformHash` no se recalculan offline; `binding.scripts`
solo con `--scripts-dir`; `binding.tools` no se ejecuta; sin `--base-url` no
hay red; `catalog-tsv` solo resuelve versiones/conflictos, no aporta
dependencias. No se declara `executable`/`functional` para 29 canarios (solo
`installable`/`published`/`autonomous-verified` según evidencia) ni se
inventa ningún `verified-s2` nuevo. Resultados completos y hashes en
`docs/evidence/m20/README.md`. **Los 17 errores legacy quedaron resueltos
después por `scripts/recover-catalog-deps.py` (integrante de `main` `b431e14`);
ver sección siguiente.**

## M20: recuperación de deps legacy (`scripts/recover-catalog-deps.py`, main `b431e14`)

Herramienta nueva (commits `df8bf28`, `a16b065`, `b431e14`; crítico APROBAR;
`tests/test_recover_catalog_deps.py` **30 tests OK**). Recupera metadatos de
dependencias desde el `catalog.json` ya publicado dentro de
`termux-flake.tar.gz` (o suelto), **sin reconstruir paquetes ni modificar el
catálogo publicado**.

- **Método**: valida checkpoint (3 legacy o 7 columnas) y `catalog.json`
  (arch coincidente, emparejado por clave/aptName/name/normalización,
  fail-closed en ambigüedad/versión/outPath); resuelve `deps` a store paths
  del checkpoint en el orden de `catalog.json`; entradas legacy pasan a 7
  columnas con `version` existente o de `catalog.json`/`--catalog-tsv`,
  `sha256` vacío (no se inventa), `conv=deps-recovered-catalog-json` y `deps`
  resueltas; entradas completas con deps obsoletas se reparan como `stale`;
  entradas ausentes de `catalog.json` no se inventan. `--fallback-flake-tar`/
  `--fallback-catalog-json` usan nombres/deps/versiones de otra arquitectura
  (nunca sus outPaths; versión debe coincidir); `--skip-fallback-conflicts`
  deja explícitamente el paquete sin recuperar y lo reporta. `--report` no
  puede coincidir con una entrada (rc 2) y falla cerrado si el catálogo
  primario no declara `arch`. Nunca modifica la entrada (`--out` distinto).
- **Causa exacta de los 17 errores**: 14 paquetes dependían de 11 entradas
  legacy sin deps (`googletest`, `dvtm`, `docbook-xsl`, `miniupnpc`,
  `librevenge`, `libclc`, `python-pycryptodomex`, `python-numpy`, `natpmpc`,
  `libdvbcsa`, `libasio`) y 3 tenían deps stale (`asciidoc`→`docbook-xsl`,
  `mycli`→`python-pycryptodomex`, `python-ctranslate2`→`python-numpy`).
  `affected_roots` x86_64 = 17: `abduco`, `aidl`, `asciidoc`, `i2pd`,
  `i2pd-static`, `libcdr`, `libcdr-static`, `libzmf`, `libzmf-static`,
  `mesa-opencl-icd-rusticl`, `mycli`, `python-ctranslate2`, `ravencoin`,
  `ravencoin-static`, `transmission`, `tvheadend`, `websocketpp`.
- **x86_64** (insumos: checkpoint `catalog-done-x86_64.tsv` 3064 entradas,
  `termux-flake.tar.gz` sha256 `88a37fef…89d39fd` member `catalog.json`
  `17d83d6a…c132991ac`, `catalog-tsv` sha256 `53b5b04e…0afe54`):
  recupera **1301 legacy** y **3 stale** (`asciidoc`, `mycli`,
  `python-ctranslate2`), 1760 sin cambios, 0 no recuperables. Salida
  `catalog-done-x86_64.recovered.tsv` (1292549 B, sha256
  `ec1e974a38d43ab36cd088e5ecf9d7581a62f755a20909b8987c9b560d8e17da`);
  report `docs/evidence/m20/report-x86_64.json` (29813 B, sha256
  `f3a5ee5a5497f7becd7ef481a6d9d2afc603a0fc7d978a47905010fa700442d6`) y
  validación `validate-x86_64.json` (4648591 B, sha256
  `b6003e7ef1c68384bd95cd38cbf3651fa147bfb939e7389e949eb19cbfc48388`):
  **0 errores, 3061 installable, 1 incompatible (`octomap-static`),
  2 autonomous-verified, 0 published**, ok=true, 3064 seleccionados,
  0 contradicciones.
- **aarch64** con `--fallback-flake-tar` x86 y `--skip-fallback-conflicts`
  (checkpoint `catalog-done-aarch64.tsv` 3069 entradas; primario
  `termux-flake-aarch64.tar.gz` 1410665 B sha256 `cfab3c78…fb5c32d`; fallback
  x86 sha256 `88a37fef…89d39fd`): recupera **152 por fallback** (144 legacy +
  8 completos; 565 legacy recuperadas en total, 2503 sin cambios),
  `fallback_conflicts` = 1 (`gitea`, conflicto real `catalog-tsv=28.5.0` vs
  fallback/checkpoint `28.4.0`, queda `published`), `legacy_unrecoverable`
  `gitea`. Salida `catalog-done-aarch64.recovered.tsv` (1347179 B, sha256
  `f43922706659c3cc613b03266d54ff1526753bf584373666190252f130adadba`);
  report `report-aarch64.json` (84784 B, sha256
  `238da472d91542f41fa9edcf0e32fa426a0c10316321fbf35d625a2488848f8f`);
  resumen versionado en `docs/evidence/m20/report-aarch64-summary.json`
  (5128 B, sha256
  `2466cd99f23f1126fd237937d7847d6215d558a8557a724a0d2808d2c83544a1`) y
  validación `validate-aarch64.json` (4662969 B, sha256
  `497c8b1f316238d68f6a6839f038b251bb7bc5825068b021490b9cdfd298397c`):
  **0 errores, 3067 installable, 1 incompatible (`octomap-static`),
  1 published (`gitea`)**; ok=true, 3069 seleccionados, 0 contradicciones.
  Base histórica sin recovery: x86 `errors=17` y aarch64 `errors=38`.
- **Sin publicación**: solo se generan checkpoint recuperado/report validados
  offline en `~/Develop/.tmp/m20-catalog-recovery/`; no se sube ni reemplaza
  nada en Releases/Pages.

## M20 cierre: canarios AVD `mode=canaries` y validación local con evidencia

Run AVD **`50404236566`** sobre `main` `3028358` (bootstrap m19, APK release
v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`): **success**.
`canaries-x86_64-50404236566.log`: **57 PASS, 0 FAIL, 1 SKIP**
(`RESULTADO: FAILS=0`); `canaries-evidence.json` id
`canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22 executable
PASS**, **21/21 functional PASS**, `nano` functional **SKIP** honesto (sin
edición headless). Incluye carga real de bibliotecas con
ctypes/`/proc/self/maps`/`LD_DEBUG` (libiconv/openssl/zlib) y operaciones
reales por canario (hello, jq, git, clang con sysroot, cmake+Ninja con
`ndk-sysroot`+PREFIX, ninja, vim/neovim headless, python zlib, node sha256,
openjdk-21, ffmpeg lavfi, mpv WAV null, curl/wget HTTP loopback, openssh,
bash, zsh); preflight de confianza (`require-sigs`, `trusted-public-keys`
exacta, `substituters` cache publicada) OK y `nix build --max-jobs 0`
materializó outPaths publicados; `pkg update` snapshot `9ae1aa95…` 3067
paquetes.

Validación local con checkpoint recuperado x86
(`catalog-done-x86_64.recovered.tsv`), `catalog.tsv`, índice x86 y
`--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
`contradictions=0`; `by_state`: `functional=20`, `executable=1` (nano),
`autonomous-verified=2` (`ripgrep`, `zlib`; `zlib` con evidencia funcional y
estado S2 verificado), `installable=3040`, `incompatible=1`
(`octomap-static`), `published=0`, `invalid=0`, `partial=0`, total 3064.
Resumen compacto versionado en
`docs/evidence/m20/validate-canaries-x86_64.json` (16086 B, sha256
`9cbcf3a0014d4d16a5a93c8b8a260d7b37b6a792de6259f31d6e2404dc7c88c2`; el
informe original `validate-x86_64.json` de 4,656,331 B no se versiona).
Evidencia del run en `docs/evidence/m20/`: `canaries-x86_64-50404236566.log`
(14513 B, sha256 `aac84ed3…57c2c1b`), `canaries-evidence.json` (28683 B,
sha256 `f4506262…ddbe2dd`) y `canaries-logs.tar.gz` (8971 B, sha256
`397ea1e2…994ef4a`). Run previo `50401482262`: 18 PASS / 4 FAIL reales
(`libiconv`, `cmake`, `vim`, `neovim`) corregidos en `1268064`/`3028358`;
histórico, no PASS.
