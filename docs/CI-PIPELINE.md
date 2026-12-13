# CI-PIPELINE.md

Estado 2026-12-13: workflows `lint`, `build`, `cache`, `catalog`, `publish`,
`bootstrap` y `pages`. El producto está publicado (Release estable `m10.1`
y `bootstrap`, cache plana en Pages); la sync diaria, la publicación
incremental con reintentos y la verificación del índice APT firmado corren
sin intervención manual (ver `HANDOFF.md`).

## `lint.yml`

En cada push/PR:

1. `bash -n` de harness, recetas, scripts y el E2E de bootstrap; `sh -n` de
   los shims legacy.
2. `python3 -m py_compile` de `scripts/*.py`.
3. Tests unitarios: `python3 -m unittest discover -s tests`.
4. `shellcheck` de los scripts seleccionados.

## `build.yml`

Matriz `aarch64` + `x86_64`:

1. Clona `termux/termux-packages` y materializa el overlay (`packages/*`).
2. Construye en el contenedor oficial `ghcr.io/termux/package-builder`:
   `libgc` → `libblake3` → `nix` (secuencial, mismo contenedor).
3. Valida el `.deb` de `nix` con `scripts/validate-deb.sh`.
4. Publica el `.deb` como artifact y en el Release `nix-debs` (lo consume el
   bootstrap independiente).

## `cache.yml`

Matriz `aarch64` + `x86_64`: tarball oficial de Nix 2.36.0, prefijo Termux
falso para el builder, índice APT de Termux y `scripts/build-cache.sh`.
Genera la binary cache firmada, el perfil por defecto (`--profile`),
`catalog.tsv` (`--catalog`), `bootstrap.env` y `manifest.json`; con
`release_tag` los publica. Usa la clave de producción si existe el secret
`TERMUX_CACHE_SECRET_KEY`.

## `catalog.yml` (conversión del catálogo completo)

Disparadores: manual y `schedule` diario.

1. `check`: convierte el índice APT de cada arquitectura y ejecuta la misma
   selección por huella que el build (`catalog-checkpoint.py select`). Si no
   hay pendientes, ni el índice ni el conversor cambiaron, los jobs de
   construcción se saltan (`changed=false`).
2. `catalog` (matriz x86_64/aarch64): convierte y construye como mucho
   `max_batches` lotes de `batch_size` paquetes con `build-catalog.sh`,
   reintentando cada lote hasta 3 veces. Reanuda del checkpoint del Release
   (`download_cache=false`: no descarga la cache acumulada).
3. `release`: empaqueta la cache del lote + checkpoint + estado + claves, trocea
   a <2 GiB y la publica en `catalog-cache`; después dispara `publish` para
   ambas arquitecturas.

## `publish.yml` (binary cache HTTP plana)

1. `validate`: tests del índice y sintaxis.
2. `publish`: `scripts/publish-cache.sh` procesa hasta `max_tars` tars del
   catálogo:
   - firma los narinfos con la clave de producción (`nix store sign`) y
     verifica firmas y contenido (`nix store verify`);
   - `cache-index.py` verifica FileHash/FileSize/NarHash/NarSize, comprueba la
     estructura, reescribe `URL:` a la URL absoluta del NAR y reparte los NAR
     nuevos en shards de 900 assets;
   - sube los NAR a Releases (`nar-<arch>-<shard>`) en paralelo por la API de
     uploads;
   - actualiza `narinfo-index-<arch>.tar.gz` y el estado solo tras la subida;
   - espera al reset del límite de API si hace falta.
3. `pages`: despliega el sitio + los índices de ambas arquitecturas.
4. `verify`: en un store limpio consulta el narinfo por HTTPS y realiza un path
   con cierre completo con `require-sigs true`, comprobando que lo
   materializado coincide con el cierre.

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
