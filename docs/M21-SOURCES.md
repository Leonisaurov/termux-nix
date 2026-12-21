# M21-SOURCES.md — fuentes, estabilidad y publicación por origen

Estado a 2026-12-21: **la release estable sigue siendo `v0.2.2-m20`**.
M21 añade canales opt-in por fuente; ninguno reemplaza a `termux-main` ni
se promueve a estable sin el gate Android/aarch64 real del teléfono (B6).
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
| `termux-tur` | 487 | 377 | Publicado (parcial operable); quedan filas resolubles nuevas |
| `termux-tur-continuous` | 1 | 1 | Gate publicado y verificado |
| `termux-tur-multilib` | 9 | 9 | Gate publicado y verificado |
| `termux-tur-nightly` | 1 | 1 | Gate publicado y verificado |
| `termux-tur-on-device` | 3 | 3 | Gate publicado; cierre cruzado con `termux-tur/moarvm` |
| `termux-tur-hacking` | 2 | 2 | Gate publicado; cierre cruzado con `termux-root` y `termux-tur` |
| `termux-pacman-*` | — | — | No publicado como canal; comparación/importación selectiva |

Los conteos son filas de catálogo firmado, no una afirmación de que cada
paquete se haya ejecutado individualmente en Android. La validación
funcional en Android del cierre cruzado (`termux-tur-on-device#nqp` y
`termux-tur-hacking#aircrack-ng`) se ejecuta en el AVD de CI (`mode=repofull`);
la evidencia y los límites se registran en
`docs/CONTINUATION-M20-M21.md`.

## Estabilidad y promoción

- `v0.2.2-m20` y `v0.2.1-m19` (y sus pins, NAR e inventarios) se conservan
  intactos; nada en M21 los sobrescribe ni los sustituye.
- Un candidato M21 verificable se genera sin reemplazar la release estable
  solo cuando todas las fuentes/gates tengan evidencia de publicación y
  validación; la validación física aarch64 (B6) sigue siendo requisito para
  promover M21 a estable.
- TUR estable tiene 156 (x86_64) y 274 (aarch64) filas resolubles nuevas
  frente a lo publicado, incluyendo paquetes grandes (`chromium`, `brave`,
  `electron`, `0ad`): se construirán en lotes acotados con presupuesto,
  sin duplicar repos completos ni tocar lo ya publicado.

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
