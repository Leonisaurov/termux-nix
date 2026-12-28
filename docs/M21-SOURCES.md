# M21-SOURCES.md — fuentes, estabilidad y publicación por origen

Estado a 2026-12-22: **la release estable es `v0.3.0-m21`** (promovida
desde RC2 sobre la matriz equivalente `50933022941` con autorización del
usuario; `v0.2.2-m20`/`v0.2.1-m19` intactas). M21 añade canales opt-in por
fuente; ninguno reemplaza a `termux-main`. El teléfono físico aarch64 (B6)
sigue pendiente para validación física y diferencias de
kernel/vendor-policy.
La fuente de verdad de la política es `sources/repos.json`; este documento
la resume y registra qué está realmente publicado y verificado en Pages.

## Fuentes declaradas (`sources/repos.json`)

| Fuente | Formato | Estabilidad | `sync` | Prioridad | Dependencias permitidas |
| --- | --- | --- | --- | --- | --- |
| `termux-main` | Debian APT | stable | true | 100 | `termux-main` |
| `termux-x11` | Debian APT | stable | true | 90 | `termux-main`, `termux-x11` |
| `termux-glibc` | Debian APT | stable | true | 85 | `termux-glibc`, `termux-main` |
| `termux-root` | Debian APT | stable | true | 80 | `termux-main`, `termux-x11`, `termux-root` |
| `termux-tur` | Debian APT | community | true | 70 | `termux-main`, `termux-x11`, `termux-tur`, `termux-tur-on-device` |
| `termux-tur-on-device` | Debian APT | community | true | 68 | `termux-main`, `termux-x11`, `termux-tur`, `termux-tur-on-device` |
| `termux-tur-continuous` | Debian APT | experimental | true | 66 | `termux-main`, `termux-tur-continuous` |
| `termux-tur-multilib` | Debian APT | experimental | true | 65 | `termux-main`, `termux-tur-multilib` |
| `termux-tur-hacking` | Debian APT | experimental | true | 64 | `termux-main`, `termux-root`, `termux-tur`, `termux-tur-hacking` |
| `termux-tur-nightly` | Debian APT | experimental | true | 63 | `termux-main`, `termux-tur-nightly` |
| `termux-pacman-*` (7 fuentes) | Pacman `.db` | mirror / experimental | **false** | 40–55 | cierre Pacman; solo inventariadas/comparadas, no canal de producción |

Solo `termux-main` está habilitado por defecto (`default_enabled=true`).
Las fuentes opt-in se activan explícitamente con `pkg repo enable <id>`; el
gestor resuelve y añade como substituters el cierre transitivo de
`allowed_dependencies` (ver `scripts/repo-source-closure.py` y
`scripts/termux-nix`). Pacman tiene `sync=false` (`usable_on_device=false`
en CGCT): su utilidad actual es la comparación APT vs Pacman y la
importación selectiva de paquetes ausentes, nunca sustituir APT en masa.

## Estado publicado y verificado en Pages (2026-12-21)

Cada catálogo se sirve firmado en
`https://leonisaurov.github.io/termux-nix/cache/repos/<fuente>/<arch>/`
(`catalog-<arch>.tsv`, `.sig`, `inventory.json`, narinfos) y solo se
publica si la firma ed25519 verifica y la validación fail-closed de página
comprueba narinfo 200 + NAR 206 de todo su cierre. La fuente principal
`termux-main` sigue en `cache/<arch>/`.

| Fuente | x86_64 (filas) | aarch64 (filas) | Estado |
| --- | --- | --- | --- |
| `termux-x11` | 1198 | 1204 | Publicado; cierre completo |
| `termux-root` | 96 | 96 | Publicado; cierre completo |
| `termux-glibc` | 407 | 408 | Publicado; cierre completo |
| `termux-tur` | 644 | 647 | Cierre completo en ambas arquitecturas: x86_64 `sync_complete=true`, 741 paths; aarch64 `sync_complete=true`, 702 paths (zlib/zlib-static y openssl/static/tool aislados por `known_bad` upstream 404) |
| `termux-tur-continuous` | 1 | 1 | Gate publicado y verificado |
| `termux-tur-multilib` | 9 | 9 | Gate publicado y verificado |
| `termux-tur-nightly` | 1 | 1 | Gate publicado y verificado |
| `termux-tur-on-device` | 3 | 3 | Gate publicado; cierre cruzado con `termux-tur/moarvm` |
| `termux-tur-hacking` | 2 | 2 | Gate publicado; cierre cruzado con `termux-root` y `termux-tur` |
| `termux-pacman-*` | — | — | No publicado como canal; comparación y uso selectivo futuro |

La comparación firmada del 2026-12-28 (`m22-pacman`, run `52211616271`)
no encontró nombres exclusivos de Pacman en la unión. `v4l-utils` aparece
como APT root y Pacman main, por lo que cruza componentes; `wireshark-qt`
ya no es exclusivo. Quedaron 148 nombres APT-only en x86_64 y 147 en
aarch64. Son conteos de índices, no de paquetes instalados o ejecutados.
Se conserva `sync=false` y la configuración actual de las fuentes Pacman.

Los conteos son filas de catálogo firmado, no una afirmación de que cada
paquete se haya ejecutado individualmente en Android. La validación
funcional en Android del cierre cruzado (`termux-tur-on-device#nqp`,
`termux-tur-hacking#aircrack-ng` y las tres fuentes base) se ejecutó en el
AVD de CI (`mode=repofull`, run `50739866518`, `FAILS=0`), y la migración no
destructiva M20→M21 en `mode=m21migration` (run `50743837558`, `FAILS=0`);
evidencia en `docs/evidence/m21-android-2026-12-21/`. Revalidación RC2:
`m21migration` `50889179525` success `FAILS=0` y `repofull`
`50894757471` success `FAILS=0` con bootstrap `v0.3.0-m21-rc2`; el
candidato referencia los snapshots inmutables de las 10 fuentes en
`candidate-v0.3.0-m21-rc2.json` (firmado) y `catalog-snapshots`; evidencia
en `docs/evidence/m21-rc2-2026-12-21.json`. Matriz final equivalente
`50933022941` **success** (NDK, AVD `repofull`, Termux Runtime Fast+sim y
MicroVM aarch64+Nix) y promoción `v0.3.0-m21`; evidencia
`docs/evidence/m21-final-2026-12-21.{json,md}`. La validación física
aarch64 real (B6) sigue pendiente: M21 no se declara validado en teléfono;
diferencias de kernel/política del fabricante documentadas en la evidencia.

## Política de fallos y recuperación acotada

- `scripts/failure-policy.py` persiste fallos en TSV de 7 columnas
  (`name`, `first_failed_at`, `arch`, `error_class`, `attempts`,
  `next_retry_at`, `reason`). Los errores `transient:*` (HTTP 403/408/425/
  429/5xx, timeout, red) se reintentan con backoff exponencial (300 s →
  86400 s); los `permanent:*` (404/410, hash/storePath) no se reintentan
  automáticamente. Nunca se edita un hash ni se usa `require-sigs=false`.
- `repo-sync.py compare` solo reintenta fallos recuperables vencidos
  (`retry_due`); distingue así un fallo transitorio de una incompatibilidad
  permanente. `sync_complete=true` exige `pending_active=0`, ningún fallo
  recuperable pendiente y ningún fallo permanente activo.
- Los lotes publicados van en serie: tras cada `publish=true` se despliega
  Pages y se verifica narinfo 200 + NAR 206 (con cache-buster en assets
  reemplazados) antes del siguiente lote. Un 429/503 aislado de Pages
  durante la verificación se reintenta; el estado final debe quedar en
  200/206 para no dar por bueno un lote con fallos recuperables.
- Estado TUR x86_64 tras el run `50744948011` (20 paquetes grandes,
  publish `success`, Pages `50747242609` `success`): 488 filas firmadas,
  inventario 565 paths, 80 fallos transitorios recuperables (429 de Pages,
  backoff vencido) y 75 pendientes; verificación completa 565/565 narinfo
  200 + NAR 206 OK.
- Estado TUR x86_64 tras el lote de recuperación `50750982573` (commit
  `8fe0fa7`, `max_packages=20`, `max_seconds=1500`, `publish=true`):
  detect/plan/build/publish/pages/verify **success**; catálogo **506
  filas**, inventario **584 paths** (+19: electron 21-26/jumbo y
  host-tools, dbgate, deckcraft, davegnukem, dillo, efte, libsearpc,
  dosemu2, effectcraft, edex-ui), `done_closure=506`,
  `failed_recoverable=62` (transitorios en backoff, `next_retry_at`
  `2026-12-21T07:44:50Z`), `pending_active=75`, `failed_permanent=0`,
  `sync_complete=false`; catálogo, inventario y checkpoint-state firmados
  verificados (ed25519 OK) y los 19 paths nuevos verificados 19/19
  narinfo 200 + NAR 206.
- Estado TUR x86_64 tras el lote #2 `50754138110` (misma política):
  **success**, catálogo **526 filas**, inventario **604 paths** (+20),
  `done_closure=526`, `failed_recoverable=44` (todos vencidos,
  `next_retry_at=""`), `pending_active=73`, `failed_permanent=0`,
  `sync_complete=false`; firmas OK y 20/20 paths nuevos narinfo 200 +
  NAR 206.
- Estado TUR x86_64 tras el lote #3 `50756435404` (misma política;
  upstream snapshot `1921cdae…`, `plan_closure=644`): **success**,
  catálogo **545 filas**, inventario **626 paths** (+22), `done_closure=545`,
  `failed_recoverable=25` (vencidos, `next_retry_at=""`),
  `pending_active=74`, `failed_permanent=0`, `sync_complete=false`;
  firmas OK y 22/22 paths nuevos narinfo 200 + NAR 206.
- Estado TUR x86_64 tras el lote #4 `50759358216` (misma política):
  **success**, catálogo **563 filas**, inventario **646 paths** (+20),
  `done_closure=563`, `failed_recoverable=9` (`retry_due=7`,
  `next_retry_at=2026-12-21T08:33:31Z`), `pending_active=72`,
  `failed_permanent=0`, `sync_complete=false`; firmas OK y 20/20 paths
  nuevos narinfo 200 + NAR 206.
- Estado TUR x86_64 tras el lote #5 `50760909407` (misma política):
  **success**, catálogo **584 filas**, inventario **668 paths** (+22),
  `done_closure=584`, `failed_recoverable=8` (`retry_due=8`),
  `pending_active=52`, `failed_permanent=0`, `sync_complete=false`;
  firmas OK y 22/22 paths nuevos narinfo 200 + NAR 206.
- Estado TUR x86_64 tras el lote #6 `50762234088` (`retry_failed=true`):
  **success**, catálogo **604 filas**, inventario **692 paths** (+24),
  `done_closure=604`, `failed_active=0`, `failed_permanent=0`
  (`checkpoint-failed` = `# sin fallidos`), `pending_active=40`,
  `sync_complete=false`; firmas OK y 24/24 paths nuevos narinfo 200 +
  NAR 206.
- Estado TUR x86_64 tras el lote #7 `50764055255` (misma política):
  **success**, catálogo **624 filas**, inventario **721 paths** (+29),
  `done_closure=624`, `failed_active=0`, `pending_active=20`,
  `sync_complete=false`; firmas OK y 29/29 paths nuevos narinfo 200 +
  NAR 206.
- Estado TUR x86_64 tras el lote #8 `50765345676` (cierre): **success**,
  catálogo **644 filas** (= `plan_closure`), inventario **741 paths**
  (+20), `done_closure=644`, `failed_active=0`, `failed_permanent=0`,
  `pending_active=0`, **`sync_complete=true`**; firmas OK y 20/20 paths
  nuevos narinfo 200 + NAR 206. Todos los paths publicados (565 de la
  verificación completa + 176 nuevos por lote) quedaron verificados con
  narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #1 `50767731386` (misma política):
  **success**, snapshot `d9c7057b…`, `plan_closure=650`, catálogo
  **382 filas**, inventario **413 paths** (25 nuevos respecto a
  `turpub3`), `done_closure=382`, `failed_active=0`,
  `pending_active=268`, `sync_complete=false`; firmas OK y 25/25 paths
  nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #2 `50769849523`: **success**, catálogo
  **402 filas**, inventario **433 paths** (+20), `done_closure=402`,
  `failed_active=0`, `pending_active=248`, `sync_complete=false`; firmas
  OK y 20/20 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #3 `50771272911`: **success**, catálogo
  **422 filas**, inventario **453 paths** (+20), `done_closure=422`,
  `failed_active=0`, `pending_active=228`, `sync_complete=false`; firmas
  OK y 20/20 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #4 `50773086465`: **success**, catálogo
  **442 filas**, inventario **478 paths** (+25), `done_closure=442`,
  `failed_active=0`, `pending_active=208`, `sync_complete=false`; firmas
  OK y 25/25 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #5 `50774733856`: **success**, catálogo
  **462 filas**, inventario **498 paths** (+20), `done_closure=462`,
  `failed_active=0`, `pending_active=188`, `sync_complete=false`; firmas
  OK y 20/20 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #6 `50777080839`: **success**, catálogo
  **482 filas**, inventario **520 paths** (+22), `done_closure=482`,
  `failed_active=0`, `pending_active=168`, `sync_complete=false`; firmas
  OK y 22/22 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #7 `50778538997`: **success**, catálogo
  **499 filas**, inventario **539 paths** (+19), `done_closure=499`,
  `failed_active=3` (transitorios, `next_retry_at=2026-12-21T10:23:00Z`),
  `pending_active=148`, `sync_complete=false`; firmas OK y 19/19 paths
  nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #8 `50779967695` (`retry_failed=true`,
  verify falló por propagación transitoria de Pages y **rerun `--failed`
  success**): **success**, catálogo **516 filas**, inventario **557
  paths** (+18), `done_closure=516`, `failed_active=3` (openssl/
  openssl-static/openssl-tool `prefetch-failed`, intento 2), `pending_active=131`,
  `sync_complete=false`; firmas OK y 18/18 paths nuevos narinfo 200 +
  NAR 206 verificados externamente.
- Estado TUR aarch64 tras el lote #9 `50782503739` (`retry_failed=true`):
  **success**, catálogo **530 filas**, inventario **571 paths** (+14),
  `done_closure=530`, `failed_active=6` (openssl/openssl-static/
  openssl-tool intento 3 `prefetch-failed`; astrometry.net/-static
  `dep-blocked` por python-fitsio; python-fitsio `prefetch-failed`
  intento 1), `pending_active=114`, `sync_complete=false`; firmas OK y
  14/14 paths nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #10 `50784152172` (`retry_failed=true`):
  **success**, catálogo **550 filas**, inventario **592 paths** (+21),
  `done_closure=550`, `failed_active=3` (openssl/openssl-static/
  openssl-tool intento 3 `prefetch-failed`, `next_retry_at=2026-12-21T11:02:04Z`),
  `pending_active=97`, `sync_complete=false`; firmas OK y 21/21 paths
  nuevos narinfo 200 + NAR 206.
- Estado TUR aarch64 tras el lote #11 `50786494712` (`retry_failed=true`):
  **success**, catálogo **567 filas**, inventario **609 paths** (+17),
  `done_closure=567`, `failed_active=3` (openssl/openssl-static/
  openssl-tool intento 4 `prefetch-failed`, `next_retry_at=2026-12-21T11:49:37Z`),
  `pending_active=80`, `sync_complete=false`; firmas OK y 17/17 paths
  nuevos narinfo 200 + NAR 206.
- **Run `50788647210` (lote #12 TUR aarch64)**: **success** completo,
  catálogo **587 filas**, inventario **629 paths** (+20), `done_closure=587`,
  `pending_active=60`, `sync_complete=false`; firmas OK y 20/20 paths
  nuevos narinfo 200 + NAR 206.
- **Fix `ced631e`**: `build-catalog.sh` propaga `--prefetch-metrics` a
  `isolate-prefetch-failures.py` para conservar `error_class` real
  (`permanent:http-404`); `sources/pilots.json` aísla por hash exacto
  `openssl`, `openssl-static` y `openssl-tool` de TUR aarch64 (404
  upstream verificado), mismo criterio caducable que zlib. Cierre aarch64
  de 650 a 647; no se modifica ningún hash ni versión.
- **Run `50790285962` (lote #13 TUR aarch64)**: **success** final tras
  resolver un fallo transitorio de Pages (artefactos `github-pages`
  duplicados en rerun; se borraron los efímeros y se relanzó). Catálogo
  **607 filas**, inventario **653 paths** (+24), `plan_closure=647`,
  `done_closure=607`, `failed_active=0`, `pending_active=40`,
  `sync_complete=false`; firmas OK y 24/24 paths nuevos narinfo 200 +
  NAR 206.
- **Run `50795666275` (lote #14 TUR aarch64)**: **success** completo,
  catálogo **619 filas**, inventario **673 paths** (+20),
  `done_closure=619`, `failed_active=8` (`permanent:http-404`:
  searchandrescue, simutrans, streamtube, surreal, termux-install,
  trigger-rally, turbowarp, ufoai), `pending_active=20`,
  `sync_complete=false`; firmas OK y 20/20 paths nuevos narinfo 200 +
  NAR 206. Los 8 `.deb` responden 206 al verificarse minutos después, así
  que se tratan como 404 transitorios y se reintentan con
  `retry_permanent=true` (no entran en `known_bad`).
- **Run `50799087014` (lote #15 TUR aarch64, `retry_permanent=true`)**:
  **success** completo, catálogo **639 filas**, inventario **694 paths**
  (+21), `done_closure=639`, `failed_active=0`, `pending_active=8`,
  `sync_complete=false`; firmas OK y 21/21 paths nuevos narinfo 200 +
  NAR 206. Los 8 `permanent:http-404` del lote #14 se construyeron al
  reintentarlos (eran 404 transitorios upstream), sin tocar `known_bad`.
- **Run `50803392074` (lote #16 TUR aarch64)**: **success** completo,
  catálogo **647 filas** (= `plan_closure`), inventario **702 paths**
  (+8), `done_closure=647`, `failed_active=0`, `pending_active=0`,
  **`sync_complete=true`**; firmas OK y 8/8 paths nuevos narinfo 200 +
  NAR 206.
- **Verificación final TUR** (`m21-verify-pages.py --repo
  Leonisaurov/termux-nix --source termux-tur --arch both --check-nars
  --release-assets`, RC=0; evidencia
  `docs/evidence/m21-tur-final-2026-12-21.json`): x86_64 644 filas /
  741 paths con 741/741 narinfo 200 + NAR 206; aarch64 647 filas / 702
  paths con 702/702 narinfo 200 + NAR 206; firmas de catálogo,
  inventario y checkpoint-state Release OK; `sync_complete=true` en
  ambas.

## Estabilidad y promoción

- `v0.3.0-m21` es la release estable (`releases/latest`) desde 2026-12-22,
  con pin `pins/termux-nix-v0.3.0-m21.json`; `v0.2.2-m20`, `v0.2.1-m19`, sus
  pins/NAR/inventarios/firmas y `v0.3.0-m21-rc2` se conservan intactos.
- La promoción se autorizó con la matriz equivalente satisfactoria (AVD,
  Termux Runtime Fast+sim, MicroVM aarch64+Nix; run `50933022941`),
  manteniendo documentadas las diferencias con el teléfono físico (B6
  pendiente) y sin usar Termux Runtime/DroidLoom como sustituto de la
  validación física.
- TUR estable quedó completo en ambas arquitecturas: x86_64 644/644
  filas / 741 paths y aarch64 647/647 filas / 702 paths, ambos con
  `sync_complete=true`, firmas OK y verificación completa narinfo 200 +
  NAR 206 (evidencia
  `docs/evidence/m21-tur-final-2026-12-21.json`). `openssl`,
  `openssl-static`, `openssl-tool`, `zlib` y `zlib-static` de TUR aarch64
  permanecen aislados por `known_bad` ligado a hash/versión del índice
  (404 upstream verificado; caduca si upstream corrige). Se construyó en
  16 lotes acotados con presupuesto, sin duplicar repos completos ni
  tocar lo ya publicado.

## Sincronización incremental (detección y lote acotado)

- `.github/workflows/repo-sync.yml` corre a diario (`43 4 * * *`) en modo
  **solo detección**: descarga los índices firmados de las 9 fuentes Debian
  opt-in con `sync=true`, descarga los estados firmados
  `checkpoint-state-<fuente>-<arch>.json` del Release `repo-pilots` (si
  existe) y compara snapshot, `index_sha256` y `pending_active`. Nunca
  construye ni publica por sí solo; publica el artefacto `repo-sync-report`
  y un resumen en la ejecución.
- `.github/workflows/repo-pilot.yml` es reutilizable (`workflow_call`) y
  anota `plan_closure`/`done_closure`/`pending_active`/`failed_active`/
  `sync_complete` en el estado firmado (`scripts/repo-sync.py mark-state`).
- Despacho manual de `repo-sync.yml` con `build=true` selecciona como mucho
  `max_entries=1` entrada cambiada por prioridad (`termux-x11` → … →
  `termux-tur-*`), en una arquitectura o en ambas (matriz `max-parallel: 1`)
  y llama a `repo-pilot.yml` con presupuesto `max_packages`/`max_seconds`/
  `max_bytes`. `publish=true` exige `build=true` y `max_entries=1`;
  `repo-pilot.yml` publica los assets en `repo-pilots` y encadena como
  reusable `pages.yml` (el job `sync` de `repo-sync.yml` concede
  `contents`/`pages`/`id-token: write`), y su job `verify` comprueba narinfo
  200 + NAR 206 antes de dar el run por bueno (con cache-buster en las
  descargas de assets reemplazados). `termux-main` (vía `catalog.yml`) y
  Pacman (`sync=false`) quedan fuera del flujo.
- Fail-closed: índice no verificado o ausente, estado sin firma o con firma
  ed25519 inválida, o estado con `source`/`arch` incoherente abortan la
  comparación con código != 0; nunca se edita un hash ni se usa
  `require-sigs=false`.

## Verificación rápida

```bash
# Fuente firmada y disponible en Pages
curl -fsSL https://leonisaurov.github.io/termux-nix/cache/repos/termux-tur-hacking/x86_64/catalog-x86_64.tsv >/dev/null
curl -fsSL https://leonisaurov.github.io/termux-nix/cache/repos/termux-tur-on-device/aarch64/nix-cache-info

# Política declarada y cierre de dependencias
python3 scripts/repo-sources.py validate
python3 scripts/repo-source-closure.py --gate tur
```
