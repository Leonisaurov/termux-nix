# S2-PACKAGES.md — derivaciones S2 reproducibles en catálogo y flake

Estado: **implementado en código y validado con tests locales de generación,
builder y estática** (`scripts/s2-package.py`, `scripts/s2-build.py`,
`scripts/s2-verify.py`, `scripts/publish-s2.sh`, `s2/packages.json`,
`scripts/gen-flake.py --s2-packages`, `.github/workflows/s2-package.yml`,
`tests/test_s2_packages.py`). La ejecución real en CI del workflow
`s2-package` (Nix 2.36 + cache firmada) queda pendiente de lanzarse; **no hay
ningún `verified-s2`** todavía. Las recetas iniciales de `ripgrep` y `zlib`
tienen `verified: false`, `evidence`/`run`/`review` vacíos y `class` vacía:
el flake les asigna `meta.autonomy = "unclassified"` (fail-closed).

## 1. Objetivo y alcance

Convertir paquetes S2 seleccionados del catálogo en **derivaciones Nix
input-addressed reproducibles**, construibles desde el flake publicado en un
runner Linux sin compilar paquetes Termux:

- el cierre S1 (paquete origen, dependencias del cierre y herramientas) se
  **sustituye** desde la cache binaria firmada (`require-sigs = true`);
- el builder ejecuta la adaptación determinista S1 → S2 con el prefijo Termux
  falso y herramientas del host (`python3`, `patchelf`), **sin ejecutar
  binarios Termux**;
- la salida tiene un `outPath` calculable offline y un `.drv` cuyo grafo
  declara todas las entradas (`inputDrvs` + `inputSrcs`);
- los paquetes S2 conviven con S1: el catálogo `pkg`/`catalog.tsv` y los
  atributos S1 (`ripgrep`, `zlib`, …) **no se tocan**; los S2 se exponen con
  atributo propio `s2-<nombre>` (`s2-ripgrep`, `s2-zlib`);
- `verified-s2` solo se declara con evidencia P1 completa y revisión en la
  receta; hasta entonces queda `unclassified`/`static:<clase>`.

El adaptador y la evidencia P1 runtime pertenecen al frente `s2p1`
(`scripts/classify-autonomy.py`, `scripts/s2-adapt.py`,
`ci/android-s2.sh`); este frente los usa sin modificarlos.

## 2. Derivación reproducible S2

`scripts/s2-package.py` reconstruye la derivación con las mismas reglas de
serialización de Nix 2.36 que `scripts/gen-flake.py` (`Derive(...)`,
`makeStorePath`, `makeOutputPath`, `hashDerivationModulo` enmascarado):

- **nombre**: `termux-s2-<pname>-<versión-saneada>-<arch>` (p.ej.
  `termux-s2-ripgrep-16.0.0-x86_64`), `system = <arch>-android`,
  `builder = $PREFIX/bin/bash`, `PATH = $PREFIX/bin` (prefijo falso en CI).
- **args**: `["-c", script]` donde el script ejecuta
  `python3 <store>/s2-build.py --origin <origin-out> --out "$out" ...` con
  las transformaciones de la receta. No hay código de Termux en el builder.
- **`inputDrvs`** (fachada materializada con `builtins.toFile`):
  - el `.drv` del **paquete origen** S1 (fachada del catálogo, mismo
    `outPath` firmado);
  - los `.drv` de las **dependencias del cierre** (`closureDeps` de la
    receta, p.ej. `pcre2` para `ripgrep`), cuyos `lib/` se pasan como
    `--closure-lib`;
  - los `.drv` de las **herramientas** declaradas (`tools`, p.ej.
    `patchelf`), de modo que la versión de la herramienta queda en el grafo
    y en la cache; en el runner Linux la adaptación usa el `patchelf` del
    host (el binario Termux de patchelf no se ejecuta).
- **`inputSrcs`**: los scripts versionados materializados como texto
  (`builtins.toFile` con su SHA-256 y store path de texto calculado offline):
  `scripts/s2-build.py`, `scripts/s2-adapt.py` y
  `scripts/classify-autonomy.py`. El `.drv` embebe sus store paths, así que
  las referencias al script/herramientas quedan en el grafo Nix.
- **`outPath`**: `makeOutputPath(hash(fully masked drv), drv_name)`, igual que
  el catálogo S1; el `.drv` de la fachada es
  `make_store_path("text", sha256(full_drv), drv_name + ".drv")` y se
  materializa perezosamente en el flake con `builtins.toFile`.

El builder `scripts/s2-build.py`:

1. copia el origen a un staging temporal y ejecuta el adaptador versionado
   (`s2-adapt.py` con `classify-autonomy.py` copiados a un directorio
   temporal con el layout que espera; `--stage-parent` dentro del temporal);
2. en `--text-map`/`--map`/`--interpreter`, el token `@OUT@` se sustituye por
   el store path de salida (`$out`), permitiendo que una receta reescriba
   `$PREFIX` a su propio output sin conocer el hash;
3. copia el resultado a `$out` con normalización determinista: directorios
   `0555`, ficheros `0444` o `0555` si eran ejecutables, symlinks tal cual,
   recorrido ordenado por nombre, `mtime`/`atime` fijos (1 s tras epoch),
   sin timestamps en metadatos;
4. conserva `nix-support/termux-meta` y `nix-support/termux-s2` (añade
   `builder=s2-package-v1`, `recipe_attr=...`, `recipe_origin=...`,
   `result_class=...` a las líneas deterministas del adaptador);
5. el origen no se modifica: `s2-adapt.py` verifica el manifiesto SHA-256
   antes/después y falla si cambia.

`scripts/s2-package.py` también calcula el `outPath`/`drvPath` esperados y
emite el JSON de derivaciones (`s2-packages.json`) sin Nix; sus tests son
Python puro.

## 3. Receta declarativa (`s2/packages.json`)

```json
{
  "schema": 1,
  "packages": {
    "ripgrep": {
      "attr": "s2-ripgrep",
      "origin": "ripgrep",
      "closureDeps": ["pcre2"],
      "tools": ["patchelf"],
      "transform": {
        "rpathMode": "auto",
        "textMaps": ["/data/data/com.termux/files/usr=@OUT@"],
        "wraps": []
      },
      "originClass": "path-adaptable",
      "class": "",
      "verified": false,
      "evidence": "",
      "run": "",
      "review": ""
    },
    "zlib": { "...": "misma forma; closureDeps vacío" }
  }
}
```

Campos por paquete:

- `attr` (por defecto `s2-<origin>`): atributo Nix en el flake; no puede
  colisionar con un attr S1 (si colisiona, el paquete S2 se omite y se anota).
- `origin` (por defecto la clave): nombre APT en `packages.json` que debe
  estar expuesto por el flake S1 (mismo `outPath` que `catalog.tsv`).
- `closureDeps`: nombres APT de dependencias cuyo `<outPath>/lib` se pasa al
  adaptador como `--closure-lib` y cuyos `.drv` entran en `inputDrvs`.
- `tools`: nombres APT de herramientas que entran en `inputDrvs` (hoy
  `patchelf`; su presencia activa `--patchelf auto` en el builder, que
  resuelve el `patchelf` del host en PATH).
- `transform`: `prefix` (default prefijo Termux), `rpathMode`
  (`auto|origin|closure`), `maps` (`OLD=NEW`, NEW absoluto o `@OUT@`),
  `interpreters` (`NAME=STORE`), `textMaps` (`OLD=NEW`, NEW puede ser
  `@OUT@`), `wraps` (rutas relativas) y `shebangMax` (32..4096, default 255).
  Las claves desconocidas son error de receta.
- `originClass`: clase estática conocida del origen (informativa, validada
  contra las clases de `docs/S2-AUTONOMY.md`).
- `class`: clase esperada del **output adaptado** (`autonomous`…). Si está
  vacía o es inválida, `meta.autonomy` es `unclassified`.
- `verified`: booleano JSON (no se acepta `"true"` cadena).
- `evidence` / `run`: texto no vacío con la evidencia P1 real (run, fecha,
  log/artefacto). `review`: texto no vacío de la revisión (p.ej. crítico
  modo B). `verifiedArches` (opcional): lista de arquitecturas cubiertas por
  la evidencia; si se declara y la arquitectura no está, degrada.

`meta.autonomy` fail-closed (`resolve_s2_autonomy`):

| Condición | `meta.autonomy` |
| --- | --- |
| `verified != true` y `class` válida | `static:<class>` |
| `verified != true` y `class` vacía/inválida | `unclassified` |
| `verified == true`, falta `class`/`evidence`-`run`/`review`/`verifiedArches` o clase no verificable | degrada a `static:<class>` o `unclassified` y anota motivo en `s2.autonomy.ignored` |
| `verified == true`, `class == autonomous`, `evidence` o `run` no vacío, `review` no vacío (y `verifiedArches` incluye la arquitectura si existe) | `verified-s2` |

Solo `autonomous` está en la allowlist de `verified-s2` (misma política que
`gen-flake.py --autonomy-json`). Nunca se deduce `verified-s2` de la clase
estática ni se aceptan booleanos/números como evidencia.

`ripgrep` y `zlib` quedan en `unclassified` hasta que exista P1 real del
frente `s2p1` y se actualice la receta con evidencia/run/revisión; no se
inventan runs. La evidencia P1 de `ci/android-s2.sh` (artefacto/log del run
AVD) es la fuente esperada.

## 4. Flake y catálogo: convivencia S1/S2

`gen-flake.py` añade el flag opcional `--s2-packages FILE`:

- los paquetes S1 se generan y filtran contra `catalog.tsv` **como siempre**;
  `catalog.json`, `packages.tsv`, `catalog.tsv` y el attr S1 no cambian;
- con receta, `scripts/s2-package.py` construye `s2-packages.json` (datos de
  cada derivación S2, scripts versionados embebidos con su contenido, paths
  esperados e `inputDrvPaths`) y `s2-packages.tsv` (`attr<TAB>origen<TAB>outPath`);
  sin receta se escriben vacíos y el flake evalúa igual;
- `flake.nix` carga `./s2-packages.json`, materializa los scripts con
  `builtins.toFile`, y define `mkS2Pkg` perezoso: fuerza los `.drv` de los
  `inputDrvAttrs` S1 y los scripts antes de `builtins.toFile` del `.drv` S2,
  y añade el contexto `{ "<drvPath>" = { outputs = [ "out" ]; }; }` al
  `outPath` para que usarlo en otra derivación declare el `inputDrv` correcto;
- `packages.${system}` es `s1Packages // s2Packages`; los S2 se acceden como
  `termux#s2-ripgrep` / `termux#s2-zlib`, sin pisar `termux#ripgrep` ni
  `termux#zlib`. `packages.tsv` sigue siendo el índice S1 para `pkg` (un
  `aptName` S1 no se duplica con S2; para S2 está `s2-packages.tsv`).
- Si el origen, una dependencia de cierre o una herramienta no está expuesta
  por el flake S1 (catálogo desincronizado), el paquete S2 se **omite** y se
  registra en `report["s2"]["skipped_detail"]`; nunca se emite un attr S2 que
  apunte a un path no publicado del origen.
- `publish-cache.sh` acepta `S2_PACKAGES` (por defecto la receta del repo
  `s2/packages.json` si existe) y la pasa a `gen-flake.py`, de modo que el
  flake publicado y los snapshots pueden exponer los S2 sin cambiar
  `catalog.tsv` ni el índice `pkg`. El orden recomendado es ejecutar
  `s2-package` (publica los narinfos/NAR S2) antes de la siguiente
  publicación de catálogo que regenere flake/manifest/snapshot; así el flake
  publicado solo promete paths ya firmados en la cache.

## 5. Workflow `s2-package.yml` y publicación

`.github/workflows/s2-package.yml` (único workflow nuevo; no edita los demás):

- disparadores: `workflow_dispatch` (`arch`: `both|x86_64|aarch64`,
  `packages`: attrs S2 separados por espacios, `publish`: booleano default
  `true`) y `push` de `s2/**`, `scripts/s2-package.py`, `scripts/s2-build.py`,
  `scripts/s2-verify.py`, `scripts/publish-s2.sh`, `scripts/gen-flake.py`,
  tests y el propio workflow.
- job `validate`: `bash -n scripts/publish-s2.sh`, `py_compile` y
  `unittest tests.test_s2_packages tests.test_gen_flake`; valida YAML si
  PyYAML está disponible.
- job `build` (matriz por arquitectura, concurrencia `publish-<arch>`):
  1. instala Nix 2.36.0 oficial y crea el prefijo Termux falso con enlaces a
     herramientas del host: `bash`, `python3`, `patchelf`, coreutils, etc.;
  2. store lógico `$PREFIX/nix/store`, `nix.conf` con `substituters` de Pages,
     `trusted-public-keys` de `keys/cache-public.key`, `require-sigs = true`,
     `system = <arch>-android`, `sandbox = false`;
  3. verifica el índice APT de Termux y la firma de `catalog.tsv` publicado,
     genera `packages.json` y el flake con
     `gen-flake.py --s2-packages s2/packages.json`;
  4. construye cada attr S2 con `nix build --no-link --print-out-paths`:
     Nix sustituye origen/cierre/herramientas desde la cache firmada y solo
     ejecuta el builder S2 (adaptación) en el runner; nunca compila Termux;
  5. verifica con `scripts/s2-verify.py`: `outPath`/`drvPath` esperados,
     `.drv` byte a byte igual a `drvContent`, `inputDrvPaths` y scripts en el
     `.drv`, referencias reales con `nix-store -q --references` (salida y
     `.drv`) dentro del store lógico y sin `.deb`, `nix-support/termux-s2`
     (`builder`, `recipe_attr`, `result_class`) y clasificación estática del
     resultado (`--require-class autonomous`);
  6. publica el artefacto `s2-build-<arch>-<run>` (informe con run, fecha,
     commit, versiones de Nix/patchelf, outPath, referencias y clase) siempre;
  7. si corresponde (`push` o `publish=true`): firma los outputs con
     `TERMUX_CACHE_SECRET_KEY`, los copia con `nix copy --no-recursive --to
     file://...` y ejecuta `scripts/publish-s2.sh`.
- job `pages`: tras publicar, construye el árbol de Pages con
  `scripts/build-pages-tree.sh` (extrae el índice actualizado de
  `catalog-cache`) y despliega con `actions/deploy-pages`, en el mismo grupo
  de concurrencia `pages` que `pages.yml`/`publish.yml`.

`scripts/publish-s2.sh` (reutiliza `cache-index.py` y `sign-metadata.sh`):

1. firma los narinfos de la cache S2 local con la clave de producción y
   verifica firmas/contenido (`nix store sign`/`nix store verify`);
2. descarga `narinfo-index-<arch>.tar.gz` del Release `catalog-cache` (si
   existe) y fusiona con `cache-index.py --require-complete`: valida
   `FileHash`/`FileSize`/`NarHash`/`NarSize`, referencias (falla si falta
   algún narinfo referenciado) y reparte los NAR nuevos en shards;
3. sube primero los NAR nuevos a Releases `nar-s2-<arch>-<shard>` (URLs
   absolutas en los narinfos) y verifica que cada asset existe de verdad antes
   de tocar el índice;
4. re-empaqueta el índice de forma determinista (`--sort=name --mtime=@0
   --owner=0 --group=0`), lo sube con `--clobber` solo si cambió y verifica su
   presencia; no toca `catalog.tsv`, `manifest.json` ni `snapshot.json`
   (el flujo de `publish-cache.sh` los regenera en la siguiente publicación);
5. genera `s2-manifest-<arch>.json` con store paths, referencias, URL del
   narinfo, attr/origen/autonomía (desde `s2-packages.json`), lo firma con
   `sign-metadata.sh` si hay `METADATA_KEY_FILE` y lo publica en el Release
   `s2-cache`; `LOCAL_ONLY=1` permite validar sin `gh`.

Integración necesaria al fusionar: ejecutar el workflow `s2-package` con
`arch=both` (o una arquitectura) tras actualizar la receta; el siguiente run
de `publish`/`publish-cache.sh` archivará manifest/snapshot/flake coherentes
con los narinfos S2 ya presentes en el índice. Si se quiere que la publicación
del flake sea simultánea, `publish-cache.sh` ya acepta `S2_PACKAGES` y toma la
receta del repo por defecto.

## 6. Transición gradual: activación S1 y S2

Auditoría (sin editar los scripts que pertenecen a otros frentes):

- `scripts/termux-nix-activate` recorre la generación y enlaza cada fichero
  real en `$PREFIX` excepto `nix-support/**` (`gen_target_lines` y
  `generation_targets_loop` líneas ~647 y ~1386; helper Python `mode_targets`
  ~236; `iter_gen_files` ~609) y copia conffiles/ejecuta mantenimiento de
  `nix-support/control/` (~726, ~1303, ~1706).
- `scripts/termux-nix-profile-hook` (`complete_closure` líneas ~187-290)
  expande el perfil con el cierre de **todos** los elementos del perfil y
  activa la generación; `list_profile_paths` (~171) no distingue S1/S2.
- `scripts/termux-nix` (`pkg_install_modern`, ~1870-1980) añade también el
  cierre de cada output realizado como elementos del perfil.

Hoy un store path S2 añadido con `nix profile add termux#s2-ripgrep` sería
tratado como S1: su cierre se añade al perfil y `termux-nix-activate`
fusionaría sus ficheros en `$PREFIX`, perdiendo coexistencia de versiones y
aislamiento. El metadato `nix-support/termux-s2` ya lo identifica (el
clasificador lo ignora y es un fichero pequeño de texto).

**Propuesta concreta para el orquestador (no aplicada aquí; conserva S1
intacto):**

1. **Predicado común** `is_s2_package(pdir)` = existe
   `<pdir>/nix-support/termux-s2`. Aplicarlo solo cuando `pdir` es un store
   path de paquete (no la generación en sí).
2. **`termux-nix-activate`**: en `mode_targets`, `gen_target_lines`,
   `generation_targets_loop`, `iter_gen_files` y los bucles de
   conffiles/mantenimiento/delta, omitir los targets cuyo `package_dir` cumpla
   `is_s2_package`. Resultado: la activación S1 **no enlaza** ningún fichero
   del paquete S2 en `$PREFIX` (ni conffiles ni scripts); los paquetes S1 sin
   marcador se comportan exactamente igual (S1 intacto). Opcionalmente contar
   y reportar `s2_skipped` en `--dry-run`. Si se quisiera una exposición
   mínima futura, sería un enlace explícito y avisado a `bin/<mainProgram>`
   (con detección de colisión), nunca el payload completo, y quedaría fuera
   de esta transición.
3. **`termux-nix-profile-hook`**: en `complete_closure`, filtrar los paths
   raíz que cumplan `is_s2_package` antes de calcular `missing` para no añadir
   sus dependencias como elementos separados del perfil; mantener el path S2
   en la generación del perfil (sirve de root de GC y para `nix profile
   list/rollback`), sin activarlo en `$PREFIX`. `nix profile add` ya realiza
   el cierre necesario en el store al resolver el flake/attr.
4. **`scripts/termux-nix` (`pkg_install_modern`)**: al construir `missing`
   desde el cierre de los outputs realizados, no expandir el cierre de un
   output S2 hacia el perfil (sus dependencias siguen referenciadas en el
   store por el propio output y se conservan por GC); el `pkg` S1 sigue
   usando `catalog.tsv`/`packages.tsv` sin cambios. S2 se consume vía
   `nix profile add termux#s2-ripgrep` / `nix shell termux#s2-ripgrep` o
   ejecutando `<out>/bin/rg` directamente desde el store, con `PATH`
   temporal/aislado; el perfil alternativo y el rollback de Nix funcionan sin
   tocar `$PREFIX`.

Con esto la activación S1 ignora los S2, los S2 funcionan directos desde su
store path y la convivencia S1/S2 es gradual y reversible (quitar el marcador
o volver a una generación S1 no cambia el comportamiento S1).

## 7. Evidencia y honestidad

- No se declara `verified-s2` en esta entrega. `s2-verify.py` valida el build
  y la clasificación estática en runner Linux, pero **no sustituye** la
  prueba P1 en dispositivo/AVD (dos versiones, entorno aislado, `env -i`,
  dependencias propias, `$PREFIX` sin cambios, GC con roots, rollback).
- Cuando `ci/android-s2.sh` (frente `s2p1`) aporte evidencia P1 real (run y
  logs/artefacto), se actualiza la receta de ese paquete con
  `"verified": true`, `"class": "autonomous"`, `"evidence"`/`"run"`,
  `"review"` y, si aplica, `"verifiedArches": ["x86_64"]`; solo entonces
  `gen-flake.py --s2-packages` emitirá `verified-s2`. Los tests cubren la
  degradación fail-closed si falta cualquiera de esos campos.
- El workflow `s2-package` publica artefactos de build/prueba del runner
  (no de dispositivo); no se presentan como P1.

## 8. Riesgos y límites

- **Reproducibilidad de patchelf**: el builder usa `patchelf` del host porque
  el binario Termux no se puede ejecutar en Linux; el workflow fija la
  instalación en Ubuntu 24.04 y registra la versión en el informe, pero un
  cambio de versión de patchelf puede cambiar bytes del ELF y provocar
  `input-addressed` con contenido distinto en otra cache. Mitigación: fijar
  la versión de patchelf en CI (o empaquetar un patchelf host versionado) y
  verificar el byte a byte del output en dos builds antes de confiar en una
  cache reproducible.
- **Cobertura de la adaptación**: `--require-class autonomous` en el workflow
  falla si `ripgrep`/`zlib` aún conservan `$PREFIX` tras la receta (p.ej. una
  ruta `dlopen`, un texto fuera de `share/`/`lib/pkgconfig`/`lib/cmake`); en
  ese caso se ajusta la receta o se declara `rebuild-required`/S1, no se
  fuerza `verified-s2`.
- **Dependencia de la cache publicada**: el build S2 necesita que el origen,
  el cierre y las herramientas estén en la cache firmada del catálogo (el
  flake no ejecuta `fetchurl`); si falta un narinfo, el build falla en vez de
  compilar Termux, que es el comportamiento deseado.
- **Publicación concurrente**: `publish-s2.sh` actualiza
  `narinfo-index-<arch>.tar.gz` en el Release compartido; el workflow usa el
  grupo de concurrencia `publish-<arch>` y el despliegue Pages comparte el
  grupo `pages`. No modifica snapshot/manifest de catálogo; si se necesita
  consistencia de snapshot inmediata, ejecutar `publish` después de
  `s2-package` (o extender publish-cache con los mismos pasos).
- **Activar S2 sin el cambio de activación**: mientras no se integre la
  propuesta de §6, un S2 añadido al perfil por defecto se fusionaría en
  `$PREFIX` vía hook S1. Hasta entonces, consumir S2 con `<out>/bin/...`,
  `nix shell`/perfil alternativo no activado o `build`/`nix run` aislado.
- **Límite de shebang y Bionic**: se mantiene `PT_INTERP`
  `/system/bin/linker64`; se prefieren wrappers cortos (`shebangMax` 255) y
  se valida en dispositivo antes de ampliar S2.
