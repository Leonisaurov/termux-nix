# CI-PIPELINE.md

Estado 2026-12-16: workflows `lint`, `build`, `cache`, `catalog`, `publish`,
`bootstrap`, `pages`, `flake-eval` y `android-emulator`. El producto está
publicado (cache plana en Pages con flake `termux`); la sync diaria, la
publicación incremental con reintentos y la verificación del índice APT
firmado corren sin intervención manual (ver `HANDOFF.md`).
`build.yml` solo se dispara por `packages/**` y `cache.yml` por
`scripts/build-cache.sh`: editar un workflow o metadatos del conversor no
lanza builds pesados.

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
queda en `eval`; solo una receta concreta pide `build:<pkg>`.

## `build.yml`

Matriz `aarch64` + `x86_64` (dinámica: el input `arch` la reduce a una).

`workflow_dispatch` acepta:

- `arch`: `both` (default), `x86_64` o `aarch64`.
- `packages`: lista separada por espacios, default `libgc libblake3 nix`;
  cada nombre debe existir en `packages/`. Si incluye `nix`, se construyen
  antes `libgc` y `libblake3`.
- `eval_only`: solo `bash -n` de las recetas y source de su metadata (eval del
  overlay); no construye ni publica nada.

Pasos:

1. Clona `termux/termux-packages` y materializa el overlay (`packages/*`).
2. Restaura una cache por receta (`termux-build-<pkg>-<arch>-hash(packages/<pkg>/**)`)
   sobre `.termux-build/<pkg>`, más la de descargas (`_cache`) con
   `restore-keys`: un cambio en `nix` no invalida la de `libgc`.
3. Construye en el contenedor oficial `ghcr.io/termux/package-builder` los
   paquetes pedidos, secuenciales y en orden de dependencia: `libgc` →
   `libblake3` → `nix` (con `-I`) → resto. Con cache hit no se fuerza `-f`.
4. Valida el `.deb` de `nix` con `scripts/validate-deb.sh` (salvo `eval_only`).
5. Publica el `.deb` como artifact y, fuera de PR/`eval_only`, en el Release
   `nix-debs` con `SHA256SUMS` firmado (lo consume el bootstrap independiente).

## `cache.yml`

Matriz `aarch64` + `x86_64`: tarball oficial de Nix 2.36.0, prefijo Termux
falso para el builder, índice APT de Termux y `scripts/build-cache.sh`.
Genera la binary cache firmada, el perfil por defecto (`--profile`),
`catalog.tsv` (`--catalog`), `bootstrap.env` y `manifest.json`; con
`release_tag` los publica. Usa la clave de producción si existe el secret
`TERMUX_CACHE_SECRET_KEY`.

## `catalog.yml` (conversión del catálogo completo)

Disparadores: manual y `schedule` diario. `workflow_dispatch` acepta `arch`
(`both`|`x86_64`|`aarch64`, matriz dinámica), `packages` (vacío = lote normal;
si no, canarios concretos), `batch_size`, `max_batches`, `offset`,
`download_cache`, `dry_run`, `force` y `release_tag`.

1. `validate`: sintaxis de `build-catalog.sh` y tests (`test_build_catalog`,
   `test_catalog_checkpoint`, `test_impact`).
2. `check`: convierte el índice APT de cada arquitectura y ejecuta la misma
   selección por huella que el build (`catalog-checkpoint.py select`). Si no
   hay pendientes, ni el índice ni el conversor cambiaron, los jobs de
   construcción se saltan (`changed=false`). Con `packages` no se compara:
   se fuerza el build focalizado.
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

En push de cambios del flake/generador/conversor o manual (`arch`): instala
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
