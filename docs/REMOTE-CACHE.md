# Binary cache remota (HTTP plana)

La cache que consume el dispositivo no es un tar: es un árbol HTTP estático
servido por GitHub Pages con los narinfos, y los NAR como assets individuales
de Releases.

```
substituters = https://<owner>.github.io/termux-nix/cache/<arch>
```

## Estructura

- `cache/<arch>/<hash>.narinfo` (GitHub Pages): metadatos del store path.
  Cada `URL:` es **absoluta** y apunta a un NAR concreto de un Release:
  `https://github.com/<owner>/<repo>/releases/download/nar-<arch>-<run>-<shard>/<filehash>.nar.xz`.
  Nix respeta URLs absolutas en el campo `URL` (`parseURLRelative`), así que
  puede descargar un NAR suelto sin descargar el resto de la cache.
- `cache/<arch>/nix-cache-info`: `StoreDir: /data/data/com.termux/files/usr/nix/store`.
- `cache/<arch>/catalog.tsv`: catálogo de `pkg` (`nombre<TAB>versión<TAB>store path`).
- `cache/<arch>/manifest.json`: número de narinfos, filas de catálogo, sha256
  del índice y clave pública con la que está firmado.
- `cache/<arch>/public.key`: clave pública ed25519 de producción
  (`termux-catalog`; la misma que `keys/cache-public.key`).

## Cadena de confianza

Los narinfos se re-firman con la clave de producción durante
`scripts/publish-cache.sh` (`nix store sign`), después de verificar el NAR
(`FileHash`/`FileSize` y `NarHash`/`NarSize`) y antes de reescribir la URL.
Como la URL no forma parte de la huella firmada, reescribirla no invalida la
firma. `require-sigs` sigue activo: un NAR o narinfo sin firma de
`trusted-public-keys` se rechaza en el dispositivo.

## Publicación incremental

`scripts/publish-cache.sh` procesa los tars del Release del catálogo de uno en
uno y guarda estado en `cache-publish-state-<arch>.json`:

1. descarga un tar de cache y extrae sus narinfos y NAR;
2. firma con la clave de producción y verifica firmas y contenido;
3. verifica hashes, tamaños y estructura con `scripts/cache-index.py`;
4. reescribe cada `URL:` a la URL absoluta del NAR y reparte los NAR nuevos en
   shards de 900 assets (`nar-<arch>-<run>-<shard>`);
5. sube los NAR a sus Releases y solo entonces actualiza el índice acumulado
   (`narinfo-index-<arch>.tar.gz`) y el estado;
6. despliega GitHub Pages con el índice.

Un tar ya procesado no se repite; un NAR con el mismo `FileHash` no se sube dos
veces. Al procesar el último tar, el script cruza el checkpoint del catálogo y
las referencias del índice completo: ningún paquete marcado como convertido
puede quedarse sin narinfo y ninguna referencia puede quedar colgando.

## Verificación

El workflow `publish` termina con un job que, en un store lógico limpio:

1. consulta el narinfo por HTTPS (`nix path-info --store <url> <path>`);
2. realiza un path con cierre completo con `require-sigs true` y la clave de
   producción, sin cache local;
3. comprueba que lo materializado coincide exactamente con el cierre (solo se
   descargaron los NAR necesarios).

`scripts/pick-verifiable-path.py` elige el path a verificar cuando el índice
aún es parcial.

## Límites de la infraestructura

- GitHub Pages aloja los narinfos (texto, ~14 MB para 3 000 paths), no el
  store: el límite de 1 GB del sitio no da para los NAR.
- Los NAR son assets individuales de Releases. El `GITHUB_TOKEN` de Actions
  tiene un límite de peticiones por hora que obliga a repartir la publicación
  en varios runs; el workflow espera al reset y reanuda por estado.
- Cada run de `publish` procesa como mucho `max_tars` tars (un tar es la
  unidad de consistencia: si se corta, el índice no se actualiza).
- La subida de NAR va en paralelo por la API de uploads; antes de confirmar el
  índice se comprueba que cada asset prometido existe de verdad en su Release.

## Retención y reproducibilidad (honesto)

`scripts/publish-cache.sh` publica el snapshot firmado (`snapshot.json` +
`snapshot.json.sig`) y lo archiva direccionado por su id en el Release
`catalog-snapshots`. Política real de conservación:

- **Assets de la raíz de `catalog-cache` (mutables).** `catalog-<arch>.tsv(.sig)`,
  `snapshot-<arch>.json(.sig)`, `manifest.json`/`publish-manifest-<arch>.json`
  y `narinfo-index-<arch>.tar.gz` se sobrescriben con `--clobber` en cada
  publicación. Son la vista vigente, no un pin estable; `snapshot.json` ata
  los componentes por `sha256`/tamaño y su id, pero no apunta por sí solo a
  URLs inmutables.
- **Histórico `catalog-snapshots` (direccionado por id).** Por cada snapshot
  y arquitectura se archivan, con el id `sid` en el nombre:
  `snapshot-<arch>-<sid>.json(.sig)`, `catalog-<arch>-<sid>.tsv(.sig)`,
  `flake-<arch>-<sid>.tar.gz(.sig)` (el flake perezoso **sí** se archiva por
  id), `manifest-<arch>-<sid>.json(.sig)`, `nix-cache-info-<arch>-<sid>.txt`
  y `narinfo-index-<arch>-<sid>.tar.gz`. El índice `snapshots-<arch>.json`
  lista los snapshots (los assets se verifican antes de publicar el índice
  que los declara).
- **Retención del histórico: últimos 20 snapshots por arquitectura.** Se
  ordena por `generated`/id y, al superar 20, los assets de los snapshots
  retirados se borran de `catalog-snapshots` (el índice deja de listarlos),
  salvo los protegidos por pins vigentes o por inputs de agregadores
  retenidos (`prune-snapshots.py --aggregator-file`; el publicador pasa el
  `termux-multiarch-latest.json` vigente). La poda de narinfos históricos
  (`prune-index.py --protected-narinfo-index`) preserva el cierre de los
  snapshots fijados por pins y de los inputs del agregador vigente (el
  publicador descarga sus índices archivados y aborta si falta alguno); no
  descarga los índices de la ventana no pinneada. `scripts/audit-retention.py`
  audita los cierres y solo con índices completos (`orphans_complete`) emite
  `--orphans-out` como plan de huérfanos sin tocar NAR compartidos; con
  índices ausentes falla por defecto y nunca emite plan de poda. No hay
  promesa de conservación indefinida: un pin con `sid` fuera de esa ventana no
  se puede recuperar del Release (si es permanente, hay que exportar los
  ficheros fuera de GitHub Releases).
- **Sin churn en no-op.** El id del snapshot hashea `arch` + `sha256`/tamaño
  de sus componentes (la fórmula que verifica `snapshot_check` en
  `scripts/termux-nix`); `generated` no entra en el id. El publicador
  reutiliza el `generated` del `manifest.json` y del flake previos cuando el
  contenido funcional no cambia, y conserva `snapshot.json`/firma existentes
  si el id y los componentes son idénticos. Un re-run sin cambios no crea un
  snapshot nuevo ni consume retención; un cambio real sí genera id nuevo.
- **NAR compartidos (no por snapshot).** Los NAR se publican una vez como
  assets individuales en Releases `nar-<arch>-<run>-<shard>` (una URL por
  `FileHash`); no se duplican por snapshot y **la rotación de 20 snapshots no
  borra NAR ni releases de NAR**. Tampoco existe un GC automático de NAR: un
  NAR sigue referenciado por el `URL:` de narinfos históricos mientras el
  índice de Pages los conserve (`prune-index.py` solo retira narinfos
  históricos con referencias colgantes, no borra assets).
- **Reproducibilidad con un lock/pin contra un snapshot.** Mientras el
  snapshot esté dentro de la retención de 20 por arquitectura, un pin a su
  `sid` puede recuperar del histórico su flake, catálogo, manifest, firmas y
  el índice de narinfos de ese momento aunque el flake/catálogo vigente en la
  raíz cambie. Para sustituir los store paths necesita además los NAR: están
  en los Releases `nar-<arch>-<run>-<shard>` referenciados por esos
  narinfos, que no se borran al rotar snapshots, pero su permanencia depende
  de que el propietario/repositorio conserve esos Releases (GitHub Releases
  no es almacenamiento de archivo garantizado: borrar un release, un asset o
  la cuenta, o límites/cuotas de GitHub, rompen el pin). El índice de Pages
  vigente es mutable y puede podar narinfos históricos; el índice archivado
  por `sid` permite servir el estado de ese snapshot.
- **Integridad**: la retención y la idempotencia no debilitan la verificación:
  `snapshot.json` y cada componente siguen firmados/atados por sha256 y el
  cliente rechaza firmas, hashes o mezclas incoherentes antes de activar
  `current`. La descarga de assets en el publicador verifica tamaño (y
  sha256 si la API lo expone) y la validez del tar antes de procesar.

## Alcanzabilidad de la cache: análisis dry-run (M20)

`scripts/cache-reachability.py` (docstring 1-63) calcula el cierre transitivo
de `References:`/`References` desde raíces protegidas explícitas y clasifica
store paths y NAR del inventario de assets. **Solo hace dry-run**:
`dry_run=true`, `delete_capable=false`, sin APIs de borrado ni flags de
eliminación (`scripts/cache-reachability.py:1382-1383`); cualquier raíz
protegida ausente del inventario o índice es fail-closed.

- **Protección**: `--pin`, `--snapshot`, `--lockfile`, `--release-manifest`,
  `--aggregator` y `--root`; un agregador protege `tarball.url`,
  `inputs.<arch>.flake.url` y sus assets, y acepta `latest.json` /
  `remote-flake.json` sin tarball (`scripts/cache-reachability.py` docstring
  1-63; commit `789c24c`). El inventario `--assets` debe incluir metadata
  (`catalog-snapshots/...`) y no solo NARs.
- **Anti-DoS en tar**: límites de miembros/tamaño y validación de cabeceras
  PAX/GNU antes de leer (`MAX_MEMBER_BYTES` 16 MiB, `MAX_TOTAL_BYTES`/
  `MAX_DECOMPRESSED_BYTES` 512 MiB, cabecera especial ≤64 KiB, records PAX
  ≤512 con clave ≤128 B y valor ≤16 KiB, sparse GNU `S`/`GNU.sparse.*`
  rechazados; `scripts/cache-reachability.py:139-148,299-406,698-728`).
- **Evidencia real** (`docs/evidence/m20/cache-reachability-dry-run.json`):
  3 índices narinfo (`x86_64` `9ae1aa95…`, `aarch64` actual `25065588…`,
  `aarch64` histórico del pin m19 `1773173c…`), inventario de 9971 assets,
  pin `pins/termux-nix-v0.2.1-m19.json`, agregador `latest.json` y snapshots
  actuales: `rc=0`, `ok=true`, `store_paths_total=9966`,
  `store_paths_protected=9966`, `store_paths_unreachable=0`,
  `nars_total=9971`, `nars_reachable=9966`, `nars_protected=5`,
  `nars_unreachable=0`, `nars_candidate_orphans=0`, `candidates_total=0`.
  Hashes: `candidates_sha256=4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`,
  campo `report_sha256=c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5`
  (sha256 del fichero original `report.json`: `5e30ad57…71b62`; el original
  de 22.9 MB no se versiona).
- **Límite**: no borra nada ni sustituye la retención/GC; los huérfanos
  dependen del inventario completo y no hay GC físico automático de NAR
  (B13/B14 abiertos). Tests: `tests/test_cache_reachability.py` (18 tests,
  incluidos en `Ran 93 tests in 24.935s / OK` del corte).

