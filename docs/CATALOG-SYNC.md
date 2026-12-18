# CATALOG-SYNC.md — brecha catálogo→flake y lotes focalizados (B16)

Estado 2026-12-18: `scripts/catalog-flake-gap.py` implementado (Python puro,
sin Nix ni red) y probado contra el snapshot x86_64 publicado. El catálogo
publicado tiene 3064 paquetes APT (3067 filas en `catalog.tsv` con 3 propios);
tras los lotes 1 y parcial 2 el flake expone **2466** y faltan **598** gaps
(**595 mismatch + 3 dep**) en **15 lotes** (`ci/catalog-batches-x86_64.tsv`,
snapshot `aa5b28c3…`). Auditoría inicial (2026-12-17, histórico): 2410
expuestos y 654 gaps (647 mismatch + 7 dep; 17 lotes); el checkpoint tenía
1964 entradas legacy de 3 columnas y por eso `select` clásico solo veía 107
pendientes (B16 a medias). Las cifras vigentes se regeneran tras cada
publicación.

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
de la sección de estado (598 gaps tras los lotes publicados). Requiere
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
y los lotes regenerados están en las secciones «Resultado del lote 1
(2026-12-18)» y «Regeneración tras el lote parcial 2». Comando histórico para
el orquestador:

```bash
gh workflow run catalog.yml -f arch=x86_64 -f packages="emacs nano libjpeg-turbo openjdk-21 openjdk-17 libtiff libwebp python-numpy libslirp libusbredir qemu-common gdk-pixbuf librsvg libheif gst-plugins-base libspice-server libjxl leptonica libjasper proj ghostscript graphicsmagick libmicrohttpd poppler libavif libgd graphviz libgsf libraptor2 opengl djvulibre imlib2 libcaca libraw imagemagick tesseract mupdf libv4l ffmpeg"
```

Para el resto de lotes, regenerar `--print-batches` con el snapshot
actualizado tras cada publicación (los paquetes ya hechos salen solos) o pasar
la línea correspondiente de `ci/catalog-batches-x86_64.tsv` al input
`packages`/`packages_file`. Tras el lote 1 y el parcial 2 quedan **598 gaps
(595 mismatch + 3 dep) en 15 lotes**; los 3 `dep` vigentes son `asciidoc`
(lote 3), `mycli` (lote 9) y `python-yt-dlp` (lote 3). `python-numpy` se
publicó en el lote 1 y `libtatsu` en el parcial 2, así que ya no son gap.
Regenerar el TSV y la lista de `dep` tras cada publicación.

### Resultado del lote 1 (2026-12-18)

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

Regeneración tras el lote parcial 2 (índice APT x86_64 verificado + snapshot
`aa5b28c3…`, 2026-12-18): `catalogo=3064 expuestos=2466 gaps=598
(mismatch=595 dep=3)`, **15 lotes** (≤40). El lote 1 actual es:
`python-torch mpv chafa gpac librttopo libspatialite gdal libsecret libvips
libwv mono mpd notcurses oathtool openjdk-21-x panda3d pcaudiolib espeak
python-bcrypt python-brotli python-greenlet python-pycryptodomex python-pynacl
vamp-plugin-sdk android-tools aubio bc bdsup2sub bitcoin dar dcmtk
docbook-xsl dpkg-perl harfbuzz-icu texlive-bin libdebuginfod elfutils
libdwarf libtool check` (actualizado en `ci/catalog-batches-x86_64.tsv`).
