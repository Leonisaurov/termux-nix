# Evidencia M20 — corte 2026-12-18 (resultados parciales, sin declarar PASS pendiente)

Corte de trabajo M20 sobre `main` `789c24c`. Esta carpeta guarda evidencia
verificable de validación estática/catálogo/alcanzabilidad y resultados de
CI disponibles **al corte**. Los runs aún en curso (`lint` `50363543873`,
experimento 16 KiB `50363603389`) **no se declaran PASS**: sus resultados se
anotarán cuando existan logs; este README deja la estructura preparada.

## Ficheros de evidencia

| Fichero | Tamaño (B) | sha256 | Origen / estado |
| --- | ---: | --- | --- |
| `validate-catalog-canaries-x86_64.json` | 50542 | `301d2a8699b7b711fe3a722fbf47b0d23b017fa596e8121aba6a6dfcede6a00f` | Informe focalizado real del validador M20 sobre catálogo publicado x86_64 (copia exacta de `report-canaries-x86_64.json`) |
| `validate-catalog-canaries-aarch64.json` | 48985 | `b7ff4d4bb52d34cc7b1e2a2798dc3fac92c697dea170e42db194b54c8841e810` | Informe focalizado real sobre catálogo publicado aarch64 (copia exacta de `report-canaries-aarch64.json`) |
| `validate-catalog-full-x86_64-summary.json` | 8748 | `a913b2a12975f9a3e0ef05ba987b84d5c1b4ec77a455b24ffb1bb34c856e6e12` | Resumen compacto de la corrida completa x86_64; el informe original de 4,602,782 B (sha256 `03fb330478bedec5c4583bd11d3d69d613337c1ceb2524936a3aeab38f9c44a5`) no se versiona |
| `cache-reachability-dry-run.json` | 4673 | `a6438ca53705dcff1c81c7fce14bc21ae3a08c341cb5ea0455e5fbe27840263c` | Resumen compacto del análisis real de alcanzabilidad dry-run; el informe original de 22,950,720 B (sha256 de fichero `5e30ad57fed0ecda8b44465df54a39f870727e2cc588a6b316ae41df99971b62`, campo interno `hashes.report_sha256` `c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5`) no se versiona |

## 1. Validador incremental de catálogo (`scripts/validate-catalog.py`)

Entradas reales: `catalog-done-<arch>.tsv`, `narinfo-index-<arch>.tar.gz`
(índices publicados de la release `catalog-cache`), `catalog.tsv` publicado,
`catalog/canaries.json`, `catalog/known-issues.json` y `s2/packages.json`.

### Corrida focalizada de canarios (`--only` 29 canarios, 8 familias)

| Arch | rc | `ok` | `selected` | `errors` | `contradictions` | `by_state` | Informe |
| --- | ---: | --- | ---: | ---: | ---: | --- | --- |
| x86_64 | 0 | `true` | 29 | 0 | 0 | 27 `installable` + 2 `autonomous-verified` (`ripgrep`, `zlib`) | `validate-catalog-canaries-x86_64.json` |
| aarch64 | 0 | `true` | 29 | 0 | 0 | 27 `installable` + 2 `published` (`golang`, `jq`); 0 `autonomous-verified` | `validate-catalog-canaries-aarch64.json` |

Coherente con S2: los únicos `verified-s2` vigentes (`s2-ripgrep`,
`s2-zlib`) son x86_64 4 KiB; en aarch64 no se declara `autonomous-verified`.
El registro `catalog/canaries.json` tiene 8 familias y 29 canarios únicos
(`openssh` incluido tras la corrección de `catalog-tsv`).

### Corrida completa x86_64 (`--checkpoint` 3064)

Resultado **fail-closed honesto `rc=1`, `ok=false`**, `contradictions=0`:
`errors=17` de tipo `cierre-no-verificable` por dependencias de entradas
legacy de 3 columnas sin metadatos suficientes (p. ej. `abduco` →
`dvtm-0.15-4-x86_64`; `aidl` → `googletest`; `transmission` → `natpmpc` y
`miniupnpc`). Las 17 se listan en
`validate-catalog-full-x86_64-summary.json` (`errors_by_package`).

| Métrica | Valor |
| --- | ---: |
| `selected` / `total` | 3064 / 3064 |
| `installable` | 1744 |
| `published` | 1317 |
| `autonomous-verified` | 2 |
| `incompatible` | 1 (`octomap-static`, known-issue verificado) |
| `absent` / `invalid` / `partial` / `executable` / `functional` | 0 / 0 / 0 / 0 / 0 |
| `errors` | 17 (`cierre-no-verificable` legacy) |
| `contradictions` | 0 |

`inputs`: `catalog_tsv_entries=3067`, `checkpoint_entries=3064`,
`narinfos=4963`, `known_issues=1`, `s2_packages=2`, `evidence_manifests=0`,
`families=8`. Límites declarados por el propio validador (`validation_limits`):
`recipeHash`/`transformHash` no se recalculan offline; `binding.scripts` solo
se recomputa contra `--scripts-dir`; `binding.tools` no se ejecuta; sin
`--base-url` no hay red; `catalog-tsv` solo resuelve versiones y contraste de
conflictos (las dependencias/cierre salen del checkpoint). No se inventan
estados `executable`/`functional` ni se cierran los 17 legacy sin metadatos.

## 2. Alcanzabilidad de cache (`scripts/cache-reachability.py`, dry-run)

Entradas reales: 3 índices narinfo (`x86_64` snapshot
`9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`; `aarch64`
actual `25065588a63a99d21302555829c1f5f6f022e2b371a9ecf08b8834c9b3f970ed`;
`aarch64` histórico del pin m19
`1773173c4ca720a542a8ab6d86d327e6fc1764b2b0c7ecbc92febd711b06c40a`),
inventario completo de 9971 assets, pin
`pins/termux-nix-v0.2.1-m19.json`, agregador `latest.json` y snapshots
actuales x86_64/aarch64. El índice `own-catalog.tsv` de cada tar se ignora y
se reporta (`ignored_entries`, 3).

| Métrica | Valor |
| --- | ---: |
| rc / `ok` / `dry_run` / `delete_capable` | 0 / `true` / `true` / `false` |
| `indexes` / `roots_total` | 3 / 6 |
| `store_paths_total` / `protected` / `reachable` / `unreachable` | 9966 / 9966 / 0 / 0 |
| `nars_total` / `reachable` / `protected` / `unreachable` | 9971 / 9966 / 5 / 0 |
| `nars_candidate_orphans` / `candidates_total` | 0 / 0 |
| `hashes.candidates_sha256` | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` |
| `hashes.report_sha256` (campo del informe) | `c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5` |

Límite: es un **análisis dry-run**, no un GC ni una orden de borrado; no hay
borrado físico implementado (`delete_capable=false`), y la salida depende de
que el inventario de assets sea completo (fail-closed).

## 3. Tests locales ejecutados al corte

- En este worktree (`789c24c`), comando literal:
  `python3 -m unittest tests.test_validate_catalog tests.test_compat_audit tests.test_s2_plan tests.test_s2_align tests.test_cache_reachability`
  → `Ran 93 tests in 24.935s` / `OK` (32+23+9+11+18).
- Registrado en la sesión M20: 139 tests de los módulos nuevos +
  `FaultInjectionTests` OK en 57.7s; `tests/test_activation.py` 126 tests
  (incluye 8 fallos Bash preexistentes de `NoopFastPathTests` comparados con
  baseline `73afef8`). No se ocultan esos 8 fallos Bash preexistentes.
- `scripts/compat-audit.py`: solo tests locales Python stdlib; en este host
  no hay `nix` instalado, no se ejecutó `nix derivation show`, ni build real,
  ni AVD/teléfono. Validación con Nix real/AVD pendiente de CI
  (`docs/EXTERNAL-COMPATIBILITY.md`).

## 4. Estado de CI al corte (no cerrar sin logs)

| Workflow / run | Commit | Estado al corte |
| --- | --- | --- |
| `lint` `50363543873` | `789c24c` | **en curso** al corte; resultado pendiente |
| `lint` `50358528481` | `013f9b6` (previo) | success |
| `flake-eval` `50358528527` | `013f9b6` (previo) | success |
| `s2-package` `50358528528` | `013f9b6` (previo) | success |
| `pages` `50358528686` | `013f9b6` (previo) | success |
| `android-emulator` `50363603389` (`mode=full`, `api_level=36.1`, `page_size=16k`, `termux_apk_source=master`, commit app `e2b18af…`, `release_tag=m19`) | experimento 16 KiB | **en curso** al corte; no se declara PASS del full 16 KiB |
| `android-emulator` `50363572856` | dispatch accidental con `release_tag` erróneo (`m20exp`) | cancelado; no cuenta como evidencia |

Los runs de `013f9b6` son del estado previo al corte y no sustituyen la
validación de los commits M20 (`36759b1`, `18df88e`, `4e4747b`, `91fd57e`,
`4cb7c65`, `0ae7c9e`, `e5fb2f9`, `210f249`, `789c24c`) ni del propio
rediseño de sitio (`013f9b6`). El
`mode=full` 16 KiB con `api_level=36.1` sigue criterios de aceptación en
`docs/16K-EMULATOR.md`; `mm/internal.h:1340` en la emulación 6.6 no se
considera PASS. Ver `docs/M20-ECOSYSTEM.md` y `BLOCKERS.md` B22 para límites.
