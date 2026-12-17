# CI-PIPELINE.md

Estado 2026-12-16: workflows `lint`, `build`, `cache`, `catalog`, `publish`,
`bootstrap`, `pages`, `flake-eval` y `android-emulator`. El producto está
publicado (cache plana en Pages con flake `termux`); la sync diaria, la
publicación incremental con reintentos y la verificación del índice APT
firmado corren sin intervención manual (ver `HANDOFF.md`).

El análisis de impacto (`scripts/impact.py` + `scripts/ci-plan.py`) es la
fuente de decisión real de los workflows: `build.yml` construye solo los
paquetes/arquitecturas afectados (nunca cae por defecto a
`libgc libblake3 nix` en ambas), `flake-eval.yml` evalúa solo cuando cambia
el flake/generador/conversor, `catalog.yml` solo valida/reevalúa en push y
deja el build masivo para schedule/manual, y `cache.yml` es únicamente manual.
Cambios de documentación/tests/workflows no disparan builds, flake ni cache.

## `lint.yml`

En cada push/PR:

1. `bash -n` de harness, recetas, scripts y el E2E de bootstrap; `sh -n` de
   los shims legacy.
2. `python3 -m py_compile` de `scripts/*.py` (incluido `scripts/impact.py`).
3. Tests unitarios: `python3 -m unittest discover -s tests`.
4. `shellcheck` de los scripts seleccionados.

## `scripts/impact.py`

Grafo de impacto estático de un cambio: `--changed-file F...` o
`--git-range BASE..HEAD` (solo `git diff --name-only`). Emite JSON con los
archivos, los componentes afectados, los niveles recomendados (`estatico`,
`eval`, `cache`, `build_focalizado`, `integracion`, `global`) y targets de CI.
Distingue reevaluar de reconstruir: un cambio del conversor o de metadatos
queda en `eval`; solo una receta concreta pide `build:<pkg>`. Su CLI y sus
claves JSON son estables (compatibilidad cubierta por `tests/test_impact.py`
y `tests/test_ci_plan.py`).

## `scripts/ci-plan.py` (plan consumible por Actions)

Parte del informe de `impact.py`, añade el grafo real de dependencias del
overlay (`TERMUX_PKG_DEPENDS` de `packages/*/build.sh`) y decide:

- **paquetes afectados**: recetas cambiadas + dependientes transitivos del
  overlay (`libgc` → `nix`, `libblake3` → `nix`; un cambio en `nix` no toca
  `libgc`/`libblake3`);
- **arquitecturas justificadas**: un archivo sin marca justifica `x86_64` y
  `aarch64`; un segmento/sufijo `x86_64` o `aarch64` (p. ej.
  `packages/nix/x86_64/extra.patch` o `*.aarch64.patch`) justifica solo esa;
  los dependientes heredan la arquitectura del paquete cambiado; un cambio de
  identidad de toolchain afecta a todo el overlay en ambas;
- **build**: matriz `{"include":[{arch, packages, want_libgc,
  want_libblake3, want_nix, others}]}`. `packages` contiene solo los paquetes
  afectados; si `nix` está en la cadena, los `want_*` incluyen sus deps del
  overlay (`libgc`/`libblake3`) para que el job los restaure/instale antes;
- **flake-eval**: cambio de flake/generador/`ci/flake-eval.sh` o del
  conversor → sí, matriz por arquitectura justificada, sin builds;
- **catálogo**: conversor/checkpoint → `action=check` (reevaluar sin
  reconstruir); `build-catalog.sh` → `validate`; nunca `allow_build=true` en
  push (el build masivo queda para schedule/manual);
- **cache**: siempre `auto=false` (workflow manual);
- **integración/estático**: niveles de `impact.py` (`integracion` para
  frontend/activación; `lint` siempre que haya `estatico`).

Formatos: `--format json` (plan completo), `--format summary` (humano) y
`--format github` (líneas `key=value` para `$GITHUB_OUTPUT`: `has_build`,
`matrix`, `has_flake_eval`, `flake_eval_matrix`, `allow_catalog_build`,
`catalog_action`, `levels`, `targets`, `components`, `files`...). Matrices
JSON en una sola línea. `--manual --arch ... --packages ... --eval-only ...`
genera el plan de `workflow_dispatch` y valida que cada paquete exista en
`packages/`.

## `build.yml`

Un job `plan` (checkout con `fetch-depth: 0`) calcula el plan real:
`workflow_dispatch` usa los inputs; push/PR a `packages/**` o ficheros de
identidad de toolchain usa `--git-range` con el diff real. La matriz del job
`build` es `fromJSON(needs.plan.outputs.matrix)` y el job se salta si
`has_build=false`. Un cambio en una sola receta construye ese paquete (+ sus
dependientes del overlay) solo en las arquitecturas justificadas; no cae por
defecto a `libgc libblake3 nix` en ambas.

`workflow_dispatch` conserva:

- `arch`: `both` (default), `x86_64` o `aarch64`.
- `packages`: lista separada por espacios, default `libgc libblake3 nix`;
  cada nombre debe existir en `packages/`. Si incluye `nix`, se restauran/
  construyen antes `libgc` y `libblake3` (sus `want_*`).
- `eval_only`: solo `bash -n` de las recetas y source de su metadata (eval del
  overlay); no construye ni publica nada.

Pasos del job `build`:

1. Clona `termux/termux-packages` **en la revisión fijada**
   `ci/termux-packages.rev` (`git fetch --depth 1 origin <sha>` + checkout
   detached) y verifica que `HEAD` es exactamente ese SHA y que
   `scripts/properties.sh` fija el NDK/LLVM registrados.
2. Restaura una cache por receta
   (`termux-build-<pkg>-<arch>-<toolchain-id>-hash(packages/<pkg>/**)`) sobre
   `.termux-build/<pkg>`; `nix` incluye además los hashes de `libgc` y
   `libblake3`. La de descargas (`_cache`) usa clave
   `termux-download-<arch>-<toolchain-id>` con `restore-keys` amplio: es
   seguro porque solo contiene tarballs verificados por URL+SHA256.
3. Construye en la imagen oficial `ghcr.io/termux/package-builder` **fijada
   por digest** (`ci/toolchain.conf`, exportada como
   `TERMUX_BUILDER_IMAGE_NAME` que lee `run-docker.sh`) los paquetes pedidos,
   secuenciales y en orden de dependencia: `libgc` → `libblake3` → `nix`
   (con `-I`) → resto. Con cache hit no se fuerza `-f`.
4. Valida el `.deb` de `nix` con `scripts/validate-deb.sh` (salvo `eval_only`).
5. Publica el `.deb` como artifact y, fuera de PR/`eval_only`, en el Release
   `nix-debs` con `SHA256SUMS` firmado (lo consume el bootstrap independiente).

## Identidad de toolchain y cachés

- `ci/termux-packages.rev`: revisión fijada de `termux/termux-packages`
  (`8ea4558af63e66342d427e4d7bcb6af5f81a0c55`, 2026-12-16). Determina el
  motor de recetas y el toolchain completo: NDK 30, clang/LLVM host 21 y
  libc++ de Termux.
- `ci/toolchain.conf`: imagen del builder fijada por digest OCI
  (`ghcr.io/termux/package-builder@sha256:670ab362bcc1...`; GHCR solo publica
  el tag `latest`, que no es inmutable), `TERMUX_NDK_VERSION=30`,
  `TERMUX_HOST_LLVM_MAJOR_VERSION=21` y `NIX_VERSION=2.36.0` (catalog/cache/
  flake-eval usan el tarball oficial 2.36.0). `build.yml` verifica tras el
  checkout que la revisión fijada declara esos NDK/LLVM.
- `scripts/toolchain-id.sh`: identidad determinista
  `tp<rev12>-img<digest12>-ndk30-llvm21` usada en las claves de cache por
  receta. Editar la revisión, la imagen o el toolchain cambia el id y provoca
  **una invalidación inicial única** de las caches de builds (intencional:
  no se mezclan binarios de otro compilador); después vuelven a ser estables
  por receta. La cache de descargas no se invalida entre recetas.
- Las claves de builds **no** usan `hashFiles('packages/**')`; solo la receta
  afectada y, en `nix`, los hashes de sus dependencias del overlay. Editar
  `packages/nix` no invalida la cache de `libgc` ni viceversa.
- `scripts/build-catalog.sh` y `scripts/build-bootstrap.sh` no participan de
  las caches de `build.yml`; su reproducibilidad depende del Nix 2.36.0
  fijado, el índice APT verificado y la revisión de semántica del conversor
  en el checkpoint.

## `cache.yml`

Solo `workflow_dispatch`: editar `scripts/build-cache.sh` cae en validación
estática/integración y no debe disparar un build caro de la cache por un push.
Se lanza a mano con `seeds`, `profile` y `release_tag`.

Matriz `aarch64` + `x86_64`: tarball oficial de Nix 2.36.0, prefijo Termux
falso para el builder, índice APT de Termux y `scripts/build-cache.sh`.
Genera la binary cache firmada, el perfil por defecto (`--profile`),
`catalog.tsv` (`--catalog`), `bootstrap.env` y `manifest.json`; con
`release_tag` los publica. Usa la clave de producción si existe el secret
`TERMUX_CACHE_SECRET_KEY`.

## `catalog.yml` (conversión del catálogo completo)

Disparadores: manual, `schedule` diario y push **acotado** a los archivos del
propio catálogo (`termux-apt-to-nix.py`, `catalog-checkpoint.py`,
`build-catalog.sh`, `verify-termux-index.sh`, `impact.py`, `ci-plan.py`, sus
tests y el workflow). Documentación, frontend y recetas `packages/**` no
entran. `workflow_dispatch` acepta `arch`
(`both`|`x86_64`|`aarch64`, matriz dinámica), `packages` (vacío = lote normal;
si no, canarios concretos), `batch_size`, `max_batches`, `offset`,
`download_cache`, `dry_run`, `force` y `release_tag`.

1. `validate`: sintaxis de `build-catalog.sh`, `py_compile` de
   `impact.py`/`ci-plan.py` y tests (`test_build_catalog`,
   `test_catalog_checkpoint`, `test_impact`, `test_ci_plan`). Además calcula
   el plan de impacto en push y publica `allow_catalog_build`: en push es
   `false` para conversor/checkpoint/scripts (solo reevaluar/validar, sin
   reconstruir paquetes); en schedule/manual es `true`. El job `catalog`
   exige `changed=true && allow_catalog_build=true`, así que un push nunca
   lanza un build masivo.
2. `check`: convierte el índice APT de cada arquitectura y ejecuta la misma
   selección por huella que el build (`catalog-checkpoint.py select`). Si no
   hay pendientes, ni el índice ni el conversor cambiaron, los jobs de
   construcción se saltan (`changed=false`). Con `packages` no se compara:
   se fuerza el build focalizado. Correr `check` en push de conversor/checkpoint
   permite ver la reevaluación sin construir.
   Un cambio de receta `packages/**` **no** dispara el catálogo: el catálogo
   convierte el índice APT oficial de Termux en derivaciones Nix; las recetas
   del overlay son otro producto (`.deb` de `nix-debs`/`libblake3`/`libgc`,
   construidos por `build.yml`). Por eso recetas y catálogo quedan
   desacoplados.
3. `catalog` (matriz x86_64/aarch64 según `arch`): convierte y construye como
   mucho `max_batches` lotes de `batch_size` paquetes con `build-catalog.sh`,
   reintentando cada lote hasta 3 veces. Reanuda del checkpoint del Release
   (`download_cache=false`: no descarga la cache acumulada). Con `packages`
   se pasa `--package`: construye solo esos (aunque el checkpoint los marque
   hechos), reutiliza la cache remota y hace un único lote.
4. `release`: empaqueta la cache del lote + checkpoint + estado + claves, trocea
   a <2 GiB y la publica en `catalog-cache`; después dispara `publish` solo
   para las arquitecturas construidas en el run.

## `publish.yml` (binary cache HTTP plana)

1. `validate`: tests del índice y sintaxis.
2. `publish`: prepara `packages.json` del índice APT verificado y
   `scripts/publish-cache.sh` procesa hasta `max_tars` tars del catálogo:
   - `cache-validate.py` valida cada NAR antes de firmar: descarta duplicados
     ya publicados y NAR corruptos/truncados (B19); si el path no estaba
     publicado, lo retira del checkpoint (y sube el checkpoint corregido) para
     que el próximo run lo reconstruya;
   - firma los narinfos con la clave de producción (`nix store sign`) y
     verifica firmas y contenido (`nix store verify`);
   - `cache-index.py` verifica FileHash/FileSize/NarHash/NarSize, comprueba la
     estructura, reescribe `URL:` a la URL absoluta del NAR y reparte los NAR
     nuevos en shards de 900 assets;
   - genera y firma el flake perezoso (`termux-flake.tar.gz`) desde
     `packages.json` y el `catalog.tsv` final (ver `docs/FLAKE-DESIGN.md`);
   - sube los NAR a Releases (`nar-<arch>-<shard>`) en paralelo por la API de
     uploads;
   - actualiza `narinfo-index-<arch>.tar.gz` y el estado solo tras la subida;
   - espera al reset del límite de API si hace falta.
3. `pages`: despliega el sitio + los índices de ambas arquitecturas (con
   reintento del deploy ante el error transitorio de metadata de Pages).
4. `verify`: en un store limpio consulta el narinfo por HTTPS y realiza un path
   con cierre completo con `require-sigs true`, comprobando que lo
   materializado coincide con el cierre.

## `flake-eval.yml`

Un job `plan` decide en push (checkout `fetch-depth: 0`) con `ci-plan.py` si
toca evaluar el flake: cambios del flake/generador/`ci/flake-eval.sh` salen
con `has_flake_eval=true` en ambas arquitecturas justificadas (sin builds);
cambios del conversor también reevalúan; docs/tests/workflows salen con
`has_flake_eval=false` y el job se salta. En manual, `arch` fija la matriz.
La matriz del job es `fromJSON(needs.plan.outputs.matrix)`. Instala
Nix 2.36 oficial con el store lógico de Termux, genera el flake desde el
índice APT verificado y el `catalog.tsv` publicado, y ejecuta
`ci/flake-eval.sh`: `nix flake show`, `nix search termux hello` (sin `.deb`
ni materializar el catálogo), `nix eval` de metadatos, `nix build
termux#hello` comprobando que devuelve el MISMO store path publicado y añade
solo su cierre, `nix profile add/remove/rollback` con `manifest.json`,
`nix shell` y ausencia total de `.deb` en el store.

## `bootstrap.yml`

Genera el artefacto `usr-n` con `scripts/build-bootstrap.sh` a partir de la
cache plana y los `.deb` de `nix-debs`, y lo publica (`release_tag`) con
sha256 y manifest. `dev/bootstrap-e2e.sh` lo instala y prueba en Termux
Runtime/DroidLoom.

## Reglas

- No se publican releases ni se tocan secretos en un PR.
- Un fallo de infraestructura (red, mirror, Docker, límite de API) se distingue
  de un fallo de compilación o compatibilidad.
- Los workflows deben poder reanudarse: artefactos ya construidos y assets ya
  subidos se reutilizan antes que recompilar o resubir.
