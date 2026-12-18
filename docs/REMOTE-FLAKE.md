# Flake remoto oficial multiarch (`termux-multiarch`)

Estado vigente (2026-12-18, cierre de sesión): **implementado y validado en
CI Linux x86_64 con `remote-flake` `50219656058` success `FAILS=0 SKIPS=0`**
(agregador `4ffa70a3…` con snapshots `88fec2b9…`/`79f753bf…`; cobertura
histórica `ruff 0.17.7` `b2f77fbf…` frente a `0.17.8`, `git+https`, retención)
y **validado en Android con `mode=remote` `50246023583` success `FAILS=0`**
(bootstrap m19; log en `docs/evidence/m19/m16-50246023583.log`): agregador
final **`50b7fa7e92f2cd609cff8652e47b566a33e2c550b65261239d44c9244bcf12fb`**
con snapshots x86_64 `9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`
(catálogo B16 completo 3064/3064) y aarch64
`1773173c4ca720a542a8ab6d86d327e6fc1764b2b0c7ecbc92febd711b06c40a`;
`latest.json`/tarball sha256 verificados, `flake metadata`/`archive`/`show
--all-systems` con registro vacío, eval/build/ejecución de
`packages.x86_64-android.hello` desde cache firmada (`nix store verify
--sigs-needed 1`) y `flake.lock` de proyecto externo con 3 nodos `narHash`
fijando agregador y snapshots. Coherencia del agregador vigente, lock remoto
con `narHash`, flake show/check, plantillas, hello histórico, **par histórico
con versión distinta expuesto en ambos flakes: `ruff 0.17.7` (snapshot
`b2f77fbf…`) vs `0.17.8` vigente (`88fec2b9…`)**, bloqueo con `flake.lock`
(URL inmutable + `narHash=NAR`), snapshot antiguo firmado, índice narinfo
archivado con el cierre, evaluación exacta y materialización desde store
limpio con cache firmada; `git+https://github.com/NixOS/templates` con lock
`rev`/`narHash`; actualización independiente aarch64; y auditoría de retención
en job aparte (pins/agregador/índices; `allow-missing-indices` para la ventana
no pinneada). Histórico: run `50210051238` (`FAILS=0 SKIPS=0`, agregador
`e16c22a3…`, snapshots `54c13c4d…`/`79f753bf…`, histórico `64c31ff3…`) fue
el estado previo; previos `50198801351`, `50202849360`, `50204027113`.
Primer `mode=remote` en AVD `50244999497` falló solo por una aserción del
script que exigía `legacyPackages` en `nix flake show --json` (Nix no lo
lista; el resto pasó); corregido en `ca181e0` y verde en `50246023583`.
Límites honestos: runner Linux x86_64 (no Bionic/SELinux/seccomp Android);
`git+https://` y auditoría de retención aplicados a `NixOS/templates` y al
agregador/índices, no borran físicamente NAR huérfanos (sin GC automático);
B13/B14 siguen abiertos como infraestructura; validación del agregador en
AVD/teléfono pendiente. Texto inicial de M16 (histórico): «la ejecución real
en CI contra el agregador publicado queda pendiente de lanzar
`remote-flake.yml` tras fusionar»; ese run existe desde `50198801351` y el
corte final es `50219656058`.

## Forma del flake agregador

El flake publicado por arquitectura (`flake-<arch>-<sid>.tar.gz`) expone un
solo `system`. El agregador `termux-multiarch` reexporta los dos sin duplicar
store paths ni evaluar derivaciones al despachar:

```nix
{
  description = "Nix for Termux: catálogo multiarch (x86_64-android + aarch64-android)";
  inputs = {
    x86_64.url = "https://github.com/<owner>/<repo>/releases/download/catalog-snapshots/flake-x86_64-<sid-x86>.tar.gz";
    aarch64.url = "https://github.com/<owner>/<repo>/releases/download/catalog-snapshots/flake-aarch64-<sid-arm>.tar.gz";
  };
  outputs = { self, x86_64, aarch64 }: {
    packages = {
      "x86_64-android" = x86_64.packages."x86_64-android";
      "aarch64-android" = aarch64.packages."aarch64-android";
    };
    legacyPackages = {
      "x86_64-android" = x86_64.legacyPackages."x86_64-android";
      "aarch64-android" = aarch64.legacyPackages."aarch64-android";
    };
    apps = {
      "x86_64-android" = x86_64.apps."x86_64-android";
      "aarch64-android" = aarch64.apps."aarch64-android";
    };
    checks = {
      "x86_64-android" = x86_64.checks."x86_64-android";
      "aarch64-android" = aarch64.checks."aarch64-android";
    };
    devShells = {
      "x86_64-android" = x86_64.devShells."x86_64-android";
      "aarch64-android" = aarch64.devShells."aarch64-android";
    };
    templates = x86_64.templates;        # templates.default de la plantilla
    lib = { termuxpkgs = x86_64.lib.termuxpkgs; };
  };
}
```

Generado por `scripts/gen-remote-flake.py` (`scripts/remote_flake_lib.py`):

- `generate --x86-state FILE --aarch-state FILE --out-dir DIR` escribe
  `flake.nix`, `flake.lock` y `remote-flake.json` (metadatos con id e inputs).
- `flake.lock` usa `version = 7`; cada nodo input es
  `locked = { type = "tarball"; url = "..."; narHash = "sha256-..."; }` con
  `original = { type = "tarball"; url = "..."; }`. El `narHash` se calcula en
  Python puro (serialización NAR) desde el tarball del snapshot y se verifica
  contra Nix en CI (`nix flake lock`/`metadata`).
- Las URLs de los inputs son **inmutables por sid**: el nombre incluye
  `flake-<arch>-<sid>.tar.gz` y nunca se sobrescribe con contenido distinto
  (el publicador solo escribe una vez por sid; GitHub permite `--clobber` pero
  el contrato es no hacerlo sobre artefactos inmutables). Un proyecto externo
  bloquea además `narHash`: si el bytes cambia, Nix falla con
  `NAR hash mismatch`.
- `update --dir DIR --arch A --state FILE` actualiza **solo** la arquitectura
  indicada (`x86_64` o `aarch64`) y conserva la otra; los tests verifican que
  solo cambia el nodo correspondiente del `flake.lock`.
- No usa `builtins.currentSystem`, ni `nixpkgs`, ni glibc. Los nombres de
  sistema son explícitos (`x86_64-android`, `aarch64-android`).
- `templates = x86_64.templates` (no `templates = x86_64.templates.default`,
  que produciría un attrset sin la clave `default` exigida por el esquema de
  plantillas); la plantilla es independiente de la arquitectura.
- `lib.termuxpkgs` se toma del flake x86_64 (la librería no dependen de la
  arquitectura; el flake de cada arquitectura la publica con su `system`).

### URLs publicadas

- Flake inmutable por arquitectura (Release `catalog-snapshots`):
  `https://github.com/<owner>/<repo>/releases/download/catalog-snapshots/flake-<arch>-<sid>.tar.gz`
  (+ `.sig`).
- Estado por arquitectura (Release `catalog-snapshots`):
  `remote-state-<arch>.json` con `sid`, `sha256`, `size`, `narHash` y `url`.
- Agregador inmutable por id (Release `catalog-snapshots`):
  `https://github.com/<owner>/<repo>/releases/download/catalog-snapshots/termux-multiarch-<id>.tar.gz`
  (+ `.sig`), con `id = sha256(flake.nix + \\0 + flake.lock canónico)`.
- Índice vigente del agregador (Release `catalog-snapshots`):
  `termux-multiarch-latest.json` (+ `.sig`) con `id`, URL/sha256/tamaño/narHash
  del tarball y los estados de ambas arquitecturas.
- Pages (`https://<owner>.github.io/<repo>/cache/termux-multiarch/`):
  `latest.json` (+ `.sig`), `termux-multiarch.tar.gz` (+ `.sig`), y
  `flake/{flake.nix,flake.lock,remote-flake.json}` extraídos del vigente.

### Uso desde un proyecto externo

Sin registro local `termux` (entorno limpio):

```nix
# flake.nix
{
  inputs.termux.url = "tarball+https://github.com/<owner>/<repo>/releases/download/catalog-snapshots/termux-multiarch-<id>.tar.gz";
  outputs = { self, termux }: {
    packages."x86_64-android".hello = termux.packages."x86_64-android".hello;
    packages."aarch64-android".hello = termux.packages."aarch64-android".hello;
  };
}
```

```bash
nix flake lock        # escribe flake.lock con type=tarball, url y narHash
nix flake show --all-systems
nix build .#packages.x86_64-android.hello   # sustituye desde la cache firmada
```

Para diseño del flake por arquitectura (perezoso, sin `.deb` en evaluación),
ver `docs/FLAKE-DESIGN.md`.

## Publicación y validación en CI

1. `scripts/publish-cache.sh` (workflow `publish.yml`, por arquitectura):
   - tras archivar el snapshot histórico, calcula `remote-state-<arch>.json`
     (`gen-remote-flake.py state`) con `narHash` del tarball del flake y lo
     sube verificado a `catalog-snapshots`;
   - descarga ambos `remote-state-*.json`; cuando existen los dos, ejecuta
     `gen-remote-flake.py generate`, empaqueta deterministamente
     (`tar --sort=name --mtime=@0 ...`) `termux-multiarch-<id>.tar.gz`,
     genera `termux-multiarch-latest.json` (`gen-remote-flake.py latest`), los
     firma con la clave de metadatos (`sign-metadata.sh`) si está configurada
     y los sube verificados. El id es determinista: un re-run sin cambios
     produce el mismo tarball y no crea churn.
   - `REMOTE_FLAKE_URL_TEMPLATE` permite apuntar las URLs de los flakes de
     arquitectura a un mirror (debe contener `{arch}` y `{sid}`);
     `REMOTE_FLAKE_ASSET_URL_TEMPLATE` hace lo mismo con la URL del agregador
     (debe contener `{id}`). Son los ganchos de mirror de B14 (no se ha
     configurado ninguna infraestructura nueva).
2. `scripts/build-pages-tree.sh` (jobs `pages`/`publish`) copia el vigente
   `termux-multiarch-latest.json` y el tarball/extracto a
   `cache/termux-multiarch/`.
3. `scripts/gen-remote-flake.py`/`remote_flake_lib.py` son Python puro, con
   tests offline en `tests/test_remote_flake.py`.
4. Validación real: `ci/flake-remote-official.sh`, lanzada por el workflow
   dispatch `.github/workflows/remote-flake.yml` (`gh workflow run
   remote-flake.yml`; sin inputs; usa `github.repository` y `github.token`),
   **ejecutada en CI** (corte final `50219656058` `FAILS=0 SKIPS=0`,
   agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`; anteriores
   `50198801351`, `50202849360`, `50204027113` y `50210051238`).
   Comprueba, con Nix 2.36 oficial y store lógico de Termux en runner
   Linux x86_64:
   - que un `flake-registry` vacío no resuelve `termux` (sin registro local);
   - que `termux-multiarch-latest.json` está firmado con la clave de
     metadatos, su estructura y URLs son inmutables por sid y el tarball
     coincide en sha256/tamaño;
   - que un proyecto externo con input `tarball+https://...` hace
     `nix flake lock` real y el lock fija `url` + `narHash` (comparado con el
     del tarball y con el NAR calculado en Python);
   - `nix flake show --all-systems` (packages/legacyPackages/apps/checks en
     ambos sistemas), `nix flake check --no-build --all-systems`, evaluación de
     `devShells` y `templates`, `nix flake init -t <agregador>#default`;
   - build real x86_64 (`hello` o `ripgrep`) desde la cache firmada de Pages
     con el mismo store path y sin `.deb`;
   - recuperación histórica: si hay un snapshot anterior en
     `snapshots-x86_64.json`, se bloquea su flake inmutable por HTTPS, se
     verifica su `narHash` contra el NAR calculado y se materializa `hello`
     desde el store limpio usando el índice vigente; si su narinfo/NAR ya no
     está en la cache vigente se reporta `SKIP` honesto (límite de retención);
   - actualización independiente: se genera un agregador con solo `aarch64`
     cambiado a un snapshot histórico, se verifica que solo cambia ese nodo
     del `flake.lock`, `nix flake metadata` lo acepta y el `outPath` de
     `x86_64-android` no cambia.
   El único `SKIP` por ausencia es el estado inicial "agregador aún no
   publicado" (`termux-multiarch-latest.json` 404/red). Cualquier 404/410 de
   un artefacto esperado de un snapshot/agregador ya existente es `FAIL`;
   timeout/red/rate limit es `SKIP` honesto, nunca `PASS`.

Límites de esa validación: corre en runner Linux x86_64 (no es Android real:
no ejercita Bionic/SELinux/seccomp); `aarch64-android` se evalúa en metadata y
solo se construye x86_64 contra el store lógico; el build depende de que la
cache firmada esté poblada y de `trusted-public-keys`.

Ampliaciones de `ci/flake-remote-official.sh` y tests estáticos (ejecutadas y
verdes en `remote-flake` `50219656058`, `FAILS=0 SKIPS=0`; históricas de
diagnóstico las anteriores):

- **Coherencia del agregador vigente**: compara cada input de
  `termux-multiarch-latest.json` con `remote-state-<arch>.json` (snapshot,
  sha256, tamaño, narHash y URL), exige que el snapshot siga retenido en
  `snapshots-<arch>.json`, verifica la firma `.sig` del tarball del agregador
  y valida el agregador extraído con `gen-remote-flake.py validate`
  (`id` determinista, `flake.nix`/`flake.lock`/`remote-flake.json` y narHash
  por input coherentes). Una referencia ausente o incoherente es `FAIL`; no
  poder descargar metadatos es `SKIP` honesto.
- **Histórico de versión distinta**: descarga el flake vigente
  (`flake-x86_64-<sid_x86>.tar.gz`) y recorre **todos** los snapshots
  retenidos (sin tope de 12, reutilizando el flake ya bajado en la sección 4
  cuando coincide) comparando solo los paquetes **expuestos** en el
  `catalog.json` de ambos flakes (`packages` del tarball raíz, no el
  `catalog-x86_64-<sid>.tsv` APT que incluye paquetes mismatch no expuestos).
  Elige un paquete expuesto en ambos con versión y store path distintos y path
  antiguo ausente del store. Bloquea el snapshot antiguo en un `flake.lock`
  (URL inmutable + `narHash=NAR`), verifica el snapshot firmado y que el índice
  narinfo archivado contiene el path histórico, y evalúa/realiza las packages
  exactas desde store limpio con la cache firmada, comprobando que la versión
  nueva no sustituye a la antigua. Si no existe par expuesto con versiones
  distintas, o falta el NAR/narinfo, se reporta `SKIP` honesto (no PASS falso).
  Corrige el falso candidato `acr` del run `50219024986` (no expuesto en el
  flake antiguo; el par real es `ruff 0.17.7` del snapshot retenido más
  antiguo `b2f77fbf7d4d` frente a `ruff 0.17.8` vigente).
- **Input `git+https://` explícito**: proyecto externo con input
  `git+https://github.com/NixOS/templates` (sobrescribible con
  `FLAKE_REMOTE_GIT_HTTPS_REPO`); `nix flake lock` debe fijar `type=git`,
  `rev` de 40 hex y `narHash` SRI. Error de red/rate limit o timeout es
  `SKIP` honesto; un lock sin esos campos es `FAIL`.
- **Publicación/orden independiente**: los tests unitarios
  (`tests/test_retention_audit.py`) simulan dos actualizaciones independientes
  (x86_64/aarch64) en órdenes distintos: el `flake.lock` y el `id` finales son
  idénticos e independientes del orden (update conmuta), y un `flake.lock`
  manipulado es rechazado por `validate`. La actualización real de una sola
  arquitectura sigue en la sección 6 del script.
- **404/esperado ausente vs red (FAIL vs SKIP honesto)**: los checks clave
  usan descarga con código HTTP: un asset esperado ausente (404/410) en
  coherencia, snapshot/catálogo/narinfo-index/flake retenidos o cache de Pages
  de un snapshot conservado es `FAIL`; solo timeout/red/rate limit (sin 404)
  se reportan como `SKIP`. La coherencia del agregador exige los cuatro
  artefactos (`remote-state` + `snapshots` de ambas arquitecturas); si falta
  uno no hay PASS parcial.
- **Snapshot histórico firmado**: además del NAR calculado del tarball y el
  `narHash` del lock, la sección 4b verifica la firma de
  `snapshot-x86_64-<sid>.json` con la clave de metadatos y exige que
  `arch`/`snapshot` y `components['termux-flake.tar.gz']` (sha256/tamaño)
  coincidan con el flake descargado. Si la firma/contenido no verifican es
  `FAIL`; si la descarga del snapshot firmado falla por red/rate limit la
  sección 4/4b completa se reporta como `SKIP` sin emitir PASS de recuperación
  (no hay PASS parcial sin la cota firmada).

## Pins y retención (B13/B14 y ventana de 20)

### Mecanismo de pins

- `pins/<nombre>.json` versionado en el repo (o asset `pin-<nombre>.json` en
  `catalog-snapshots`; el publicador combina ambos, `PINS_DIR` permite otra
  ruta local) fija por arquitectura `snapshot`, `sha256`, `size`, `narHash` y
  `url` inmutable del flake, con `created`, `description` y `expires`
  (`YYYY-MM-DD` o `null`). Esquema y CLI en `scripts/remote_flake_lib.py` /
  `scripts/gen-remote-flake.py pin` y `pins/README.md`.
- `scripts/prune-snapshots.py` sustituye la poda inline: conserva los últimos
  20 snapshots **no pinneados** por arquitectura y además todos los snapshots
  referenciados por pins vigentes (los pins no consumen la ventana). Un pin
  caducado (`expires` pasado) deja de proteger. Fail-closed: si un pin vigente
  referencia un snapshot ausente del índice, la publicación aborta con rc=4
  (no se ignora una protección rota); un índice ilegible aborta rc=2; un
  snapshot ya presente devuelve rc=3 sin reescribir.
- La poda de metadatos borra solo los assets de los snapshots retirados;
  nunca borra NAR compartidos (los NAR siguen siendo assets inmutables por
  `FileHash` en shards `nar-<arch>-<run>-<shard>`). El índice histórico
  `snapshots-<arch>.json` lista los conservados y ahora incluye el campo
  `pins`.
- Verificación de NAR referenciados:
  - `scripts/prune-snapshots.py --verify-nars --narinfo-index-dir DIR
    --assets-file FILE` comprueba, para cada snapshot pinneado conservado, que
    todas las URLs `URL:` de su `narinfo-index-<arch>-<sid>.tar.gz` existen en
    la lista de assets publicados (`tag/name`);
  - `scripts/verify-pins.py` hace la misma comprobación en modo standalone
    (pins + índices de narinfos descargados + lista de assets), reportando
    `PASS`/`SKIP` caducado/`FAIL` NAR ausente.

### Auditoría de referencias y retención (agregadores, snapshots, narinfos, NAR)

Política aplicada por scripts y publicación:

- **Pins de agregador**: `gen-remote-flake.py pin --aggregator-file
  termux-multiarch-latest.json` añade al pin el bloque `aggregator`
  (`id`, `sha256`, `size`, `narHash`, `url`) y deriva los snapshots de sus
  inputs; un pin de agregador protege también los snapshots de sus inputs.
- **`prune-snapshots.py`**: conserva los snapshots de la ventana de 20,
  los de pins vigentes y los inputs de agregadores retenidos
  (`--aggregator-file`, p. ej. el `termux-multiarch-latest.json` vigente que
  `scripts/publish-cache.sh` descarga antes de podar). Si un pin o agregador
  vigente referencia un snapshot ausente del índice, aborta rc=4
  (fail-closed); nunca borra un snapshot alcanzable por un agregador retenido.
- **`prune-index.py`**: además del checkpoint, protege el cierre de
  referencias de los snapshots retenidos/pinneados que se pasen como
  `--protected-narinfo-index narinfo-index-<arch>-<sid>.tar.gz`; solo elimina
  narinfos históricos con referencias colgantes que no sean alcanzables por
  ninguna raíz protegida. Un cierre protegido roto es error; una raíz de
  `--protected-narinfo-index` ausente del índice actual devuelve rc=2 **antes
  de cualquier unlink** (el índice queda intacto; solo
  `--allow-absent-protected` explícito la degrada a aviso).
- **`audit-retention.py`**: calcula el cierre de referencias de snapshots y
  agregadores retenidos sobre `narinfo-index-<arch>-<sid>.tar.gz`, exige
  coherencia pin/agregador/snapshot retenido (`missing_aggregator_pins`
  incluido en `ok`) y con `--assets-file` separa NAR requeridos, compartidos
  y huérfanos. Un índice de snapshot retenido ausente es error por defecto;
  con `--allow-missing-indices` solo se permiten índices ausentes de
  snapshots no pinneados/no-agregador, los de pin/agregador siguen siendo
  error, y **nunca** se emite `--orphans-out` ni se clasifican huérfanos si
  falta algún índice (el plan de poda exige `orphans_complete`). Si la
  auditoría no está OK no escribe `--orphans-out` ni imprime `PASS`.
  Un NAR compartido por un snapshot pinneado nunca entra en el plan de poda.
- **Publicación**: `publish-cache.sh` protege el agregador vigente al podar
  snapshots; además, antes de `prune-index.py` descarga los
  `narinfo-index-<arch>-<sid>.tar.gz` archivados de los snapshots fijados por
  pins vigentes y de los inputs del agregador vigente, y los pasa como
  `--protected-narinfo-index`. Si falta el índice archivado de un snapshot
  protegido, la publicación aborta (fail-closed). Límite explícito: no
  descarga los índices de los 20 snapshots de la ventana no pinneados (coste
  de red/API); esos siguen dependiendo de la retención y del `--verify-nars`
  opcional. La poda real de NAR huérfanos de Releases no es automática en
  GitHub Actions (los shards se conservan); si se aplica, debe hacerse solo con
  la lista `--orphans-out` de una auditoría completa y nunca sobre NAR
  compartidos.
- **Workflow remoto**: `.github/workflows/remote-flake.yml` invoca
  `ci/audit-retention-download.sh` y `scripts/audit-retention.py` sobre el
  agregador vigente, `snapshots-*.json`, pins del repo/assets `pin-*.json` y
  los índices narinfo de pins + inputs del agregador (`--allow-missing-indices`
  para la ventana no descargada). Si el agregador aún no está publicado o hay
  red/rate limit el paso reporta `SKIP` honesto; un 404/410 de un artefacto
  esperado es `FAIL`. Al listar pins remotos `pin-*.json`, el script distingue
  una lista vacía legítima de un fallo de la API: 404 = `FAIL`, red/rate limit
  = `SKIP` honesto (nunca asume "0 pins" con rc=0).
- Tests offline (`tests/test_retention_audit.py`): fixtures demuestran que un
  NAR compartido por un snapshot fijado no se borra y un huérfano sí se puede
  podar; índices ausentes son fail-closed y bloquean `--orphans-out`; una raíz
  protegida ausente en `prune-index` es error; `missing_aggregator_pins` y
  `--aggregator-file` inexistente fallan; `prune-index` conserva el cierre de
  un snapshot retenido y poda un histórico colgante.
- Límites honestos: **el pin no promete reproducibilidad indefinida**. Protege
  los artefactos de metadatos/flake de la ventana de 20 snapshots, pero:
  - los NAR viven en Releases `nar-<arch>-<run>-<shard>`; no hay GC/borrado
    automático de NAR en el publicador, pero GitHub Releases no es
    almacenamiento de archivo garantizado: borrar un release/asset/cuenta,
    cuotas o cambios de GitHub rompen el pin aunque sus metadatos sigan
    retenidos;
  - el índice de Pages vigente es mutable y puede podar narinfos históricos
    con referencias colgantes; el índice archivado por sid es el estado de ese
    snapshot;
  - un lockfile seguirá evaluando el mismo `outPath` mientras exista el flake
    (URL inmutable + narHash), pero *realizar* los store paths requiere que
    narinfos y NAR sigan disponibles y firmados; un fallo de sustitución debe
    tratarse como artefacto no retenido, no como corrupción;
  - para conservación a largo plazo, exporta el cierre (`nix-store --query
    --requisites` + `nix copy --to`) o los assets del snapshot fuera de
    GitHub (mirror/almacenamiento propio).
  - los pins de una arquitectura no crean snapshots ni NAR; si un NAR ya se
    perdió, la verificación fail-closed lo detecta y la publicación se detiene
    (hay que repararlo/exportarlo o retirar el pin caducado).

## B13 — Límite de la API de GitHub (`GITHUB_TOKEN`)

Estado actual (2026-12-18): abierto como límite de infraestructura, con
auditoría de retención implementada y ejecutada (job aparte de
`remote-flake` `50219656058`) sobre pins/agregador/índices con
`--allow-missing-indices` para la ventana no pinneada. `GITHUB_TOKEN` de
Actions tiene una
cuota por hora (observado `403 API rate limit exceeded` con
varios runs concurrentes al subir assets, `BLOCKERS.md` B13). Mitigaciones ya
implementadas en el publicador: `concurrency` por arquitectura (serializa
publicaciones de la misma arch), `wait_for_rate_limit()` espera al reset,
estado reanudable en el Release, tarballs troceados en shards de 900 assets,
subida directa con `curl` al endpoint de uploads con reintentos y rc=75
transitorio que el workflow reintenta una vez. El agregador añade pocas
llamadas (estado por arch + 2–4 assets por publicación) y reutiliza el mismo
patrón de subida/verificación. `audit-retention.py` y la retención cableada
en `publish-cache.sh` (con snapshot firmado gateado y 404 vs red) están
implementados, cubiertos por tests offline y ejecutados en `50219656058`.

Alternativas evaluadas (costos aproximados de referencia; verificar precios
vigentes, no se ha contratado ni implementado infraestructura nueva):

| Alternativa | Límite/coste | Viabilidad y cambios necesarios |
| --- | --- | --- |
| GitHub Releases + Pages (actual) | Gratis; cuota de API por hora y límites de tamaño/número de assets de Releases; sin garantía de archivo | Ya funciona; suficiente para catálogo incremental con shards y reintentos. Es la opción por defecto. |
| GitHub App token / PAT con más cuota | App: ~5.000 req/h por instalación (vs ~1.000/h del `GITHUB_TOKEN` en repo); PAT clásico ~5.000/h | Solo mitiga la cuota, no el número ilimitado de assets ni la permanencia. Requiere crear App y guardar credenciales: no hecho. |
| Mirror HTTP propio (VPS/nginx) | VPS ~5–20 €/mes + tráfico; sin límite de API; control de retención | Viable: `NAR_URL_TEMPLATE` puede apuntar a una base propia y `REMOTE_FLAKE_URL_TEMPLATE`/`REMOTE_FLAKE_ASSET_URL_TEMPLATE` reescriben URLs del flake; falta subir NAR a ese host (script de sync) y servir `nix-cache-info`/narinfos. No hay servidor en el proyecto. |
| Cloudflare R2 | 10 GB-mes gratis, egreso gratis, después ~0,015 $/GB-mes; API S3 | Buen coste/egreso; requiere cuenta/credenciales y adaptar la subida (S3 API) y las URLs de narinfos; no implementado. `NAR_URL_TEMPLATE`/plantillas de mirror ya son gancho. |
| Backblaze B2 | 10 GB gratis; egreso gratis vía Cloudflare o con tope diario 3× almacenamiento | Similar a R2; requiere cuenta y adaptador de subida; no implementado. |
| AWS S3 (+CloudFront) | ~0,023 $/GB-mes + egreso ~0,09 $/GB; pago | Coste mayor para un mirror de varios GB actualizado a menudo; viable con adaptador S3; no implementado. |
| OCI registry (p. ej. GHCR) | Almacenamiento gratis con cuota; blobs por digest | Nix moderno tiene soporte de binary cache OCI, pero requiere verificar la versión 2.36 en dispositivo y capa de publicación; no implementado. |

Decisión: mantener GitHub Releases/Pages con las mitigaciones actuales y dejar
las URLs de flake configurables para un mirror futuro; no se promete que el
límite de API desaparezca.

## B14 — Hosting de NAR individuales

Estado actual (2026-12-18): abierto como límite de infraestructura, con
auditoría/retención implementada y ejecutada en `50219656058` (pins,
agregador e índices; sin borrado físico automático de NAR huérfanos). Pages
(1 GB de sitio)
no puede alojar el store completo: los narinfos (~14 MB de texto) y metadatos
van en Pages; los NAR son assets individuales de Releases (`nar-<arch>-<run>-<shard>`),
con URLs absolutas en el campo `URL:` de cada narinfo. El flake agregador no
cambia esto: sus inputs son tarballs de flake pequeños también en
`catalog-snapshots`. `audit-retention.py`, `prune-snapshots.py`,
`prune-index.py` y la retención cableada en `publish-cache.sh` auditan y
protegen referencias/NAR retenidos (con `--orphans-out` solo desde auditoría
completa), pero no añaden almacenamiento nuevo; el mirror propio sigue sin
contratarse.

Alternativas concretas:

- **Mirror estático propio / objeto (R2, B2, S3, VPS)**: publicar NAR y
  narinfos en una base HTTP plana y reescribir `URL:` o servir un índice
  paralelo. Ganchos ya existentes: `NAR_URL_TEMPLATE` en
  `scripts/publish-cache.sh` para las URLs de NAR, `CACHE_URL` en bootstrap y
  scripts cliente, `REMOTE_FLAKE_URL_TEMPLATE` y
  `REMOTE_FLAKE_ASSET_URL_TEMPLATE` para los flakes. Lo que falta es un
  adaptador de subida al proveedor y la verificación de assets; sin
  credenciales/cuenta no se implementa aquí.
- **Paquete único (bundle) de cache**: empaquetar un subconjunto de store en
  tarballs (p. ej. por snapshot/pin) en Releases para descarga masiva; reduce
  el número de assets/llamadas API pero no da hosting permanente ni sustituye
  a Nix HTTP binaria para instalaciones individuales.
- **Hosting del store completo**: requiere servidor/objeto con cuota de
  varios GB y egreso; coste estimado según tabla B13. No se inventa
  infraestructura ni se afirma disponibilidad.
- **Retención**: no hay GC automático de NAR; los shards crecen con el
  catálogo. Un pin protege metadatos y permite auditar NAR (`verify-pins.py`),
  pero la permanencia real depende del propietario de GitHub y de exportar
  copias fuera.

## Limitaciones conocidas del flake remoto

- El agregador reexporta el flake por arquitectura; los paquetes propios del
  overlay (`nix`, `libblake3`, `termux-nix`) siguen fuera del flake (igual que
  en el flake por arquitectura).
- Evaluar/buildar requiere la cache firmada publicada y `require-sigs`; no
  ejecuta `fetchurl` de `.deb` al evaluar. Construir el catálogo desde cero no
  es un caso soportado en dispositivo.
- `latest.json`/tarball vigente en Pages se actualizan de forma concurrente por
  las dos arquitecturas; el id del tarball es determinista y los estados por
  arquitectura se escriben cada uno en su asset. Una carrera entre runs de
  x86_64 y aarch64 puede dejar `latest` apuntando a un agregado que combine un
  snapshot nuevo con el anterior hasta la siguiente publicación; es un
  agregado válido con snapshots inmutables (no corrupción) y los pins/locks
  siguen apuntando a ids/sid inmutables. No hay bloqueo distribuido entre
  arquitecturas.
- La validación `ci/flake-remote-official.sh` es de runner Linux x86_64; no
  sustituye la validación en AVD/teléfono Android real (Bionic/SELinux/
  seccomp). El build real de `aarch64-android` no se ejecuta en runner x86_64:
  solo se evalúa su metadata y se construye x86_64 desde la cache.
- `narHash` se calcula en Python puro; el script de CI lo contrasta contra el
  `narHash` que produce Nix 2.36 al bloquear/conocer los tarballs publicados.
  `50210051238`, y corte final `50219656058` con agregador `4ffa70a3…`,
  snapshots `88fec2b9…`/`79f753bf…` y `ruff 0.17.7`/`0.17.8`; `git+https://
  github.com/NixOS/templates` y auditoría de retención ejecutados en el job
  aparte. No borra físicamente NAR huérfanos (sin GC automático) y sigue
  siendo validación de runner Linux x86_64, no Android real.
