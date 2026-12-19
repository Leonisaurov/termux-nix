# Evidencia M21/perf — optimización del pipeline de catálogo (corte 2026-12-19)

Rama `feat/m21-multirepo` (worktree aislado), sin tocar `main`, la publicación
estable ni los artefactos de M20. Todo se midió en GitHub Actions (sin builds
locales), con Nix 2.36.0 oficial en `ubuntu-24.04` (`x86_64`).

## Objetivo y cambios medidos

Amplificación de exportación histórica: cada lote de 5 paquetes nuevos
convertía/exportaba también su cierre ya publicado (59 paths para 5 outputs
nuevos, 54 duplicados) y recomprimía NAR históricos. Las mejoras son:

| Commit | Cambio |
|---|---|
| `1955836` | Dedupe pre-exportación con inventario remoto firmado (`cache-inventory.py`), prefetch paralelo de `.deb` (`prefetch-debs.py`), instanciación híbrida con fachadas perezosas (`gen-batch-nix.py`), métricas por fase y benchmark paired (`catalog-bench.yml`) |
| `ec474f4` | Trigger manual del benchmark y memoización de fachadas |
| `ffb0778` | Fixture de índice versionado (versiones `.bench1`, mismo `.deb`/SHA256 real) y sin `compression` global en `nix.conf` |
| `02b1a63` | Limpieza de store con `sudo` entre baseline y actual |
| `0081260` | Clave pública de producción confiable en el harness y verificación de métricas del run |
| `2d5197c` | Sembrar en la cache local solo referencias directas de los paths nuevos y limpieza `O(lote)` |
| `58c27bf` | Bugfix: fachadas solo para dependencias publicadas (`facadeNames`); default de exportación `zstd` nivel 3 + `parallel-compression=true` en `catalog.yml` |

## Metodología del benchmark (`catalog-bench.yml`)

- Mismo índice fixture (`Packages-bench` con `jq ripgrep htop fzf tmux` en
  versión `.bench1`, mismo `Filename`/`SHA256` real), mismo lote, misma
  arquitectura (`x86_64`), mismo runner.
- **Baseline** = código `a15c37d` (`main`), sin inventario ni prefetch, con el
  dedupe histórico por `GET narinfo` y `nix copy` recursivo.
- **Actual** = rama `feat/m21-multirepo` con inventario remoto firmado
  (descargado una vez: 4967 narinfos del Release, `index_sha256=b6fb2822…c31a1`,
  4 peticiones HTTP; fallback mientras no exista `inventory-<arch>.json`
  publicado en Pages: `manifest.json` firmado + `narinfo-index`),
  `nix copy --no-recursive`, prefetch de `.deb` (`jobs=4`) y fachadas.
- Verificación de la cache exportada con `nix store verify --all --sigs-needed 1`
  (solo paths nuevos, clave efímera del run).

### Resultado paired — lote de 5 paquetes

Run **`50428171610`** (`a15c37d` baseline vs `2d5197c` actual), xz default:

| Métrica | Baseline (`a15c37d`) | Actual (`2d5197c`) | Mejora |
|---|---:|---:|---:|
| Tiempo total | 29.144 s | 4.400 s | **6.62x** |
| Instanciación | 10.266 s | 0.109 s (+0.286 s prefetch = 0.395 s) | **26.0x** (prefetch+instantiate) |
| Exportación/firma | 12.636 s | 1.936 s (xz) / 0.253 s (zstd 3) | **6.5x** / **50x** |
| Realización (`nix-store --realise` lote) | 4.865 s | 1.398 s | 3.5x |
| Paths exportados | **59** | **5** | **11.8x menos** |
| Duplicados evitados | 0 | 54 | — |
| `new_paths` | 5 | 5 | iguales |
| NAR exportado | — | 4,140,064 B (xz) | — |
| RSS máx. | 457,812 KB | 284,772 KB | 1.6x menos |

`verify` de la cache exportada: 0.105 s, sin errores. El inventario remoto se
construyó con 4 peticiones HTTP; los narinfos publicados sembrados para
validar referencias se limpiaron tras el `nix copy` (quedan solo los 5 nuevos).

## Matriz de compresión (NAR nuevos, `x86_64`)

Lotes y runs en la misma rama (`2d5197c`). `sign-export` es firma + exportación
(`nix copy` con compresión); `verify` descomprime y verifica; RSS del proceso.

### Lote pequeño (`jq ripgrep htop fzf tmux`, 5 paths, 5.31/4.14 MB NAR)

| Config | Run | NAR bytes | vs xz | sign-export | verify | RSS máx. | Total |
|---|---|---:|---:|---:|---:|---:|---:|
| xz default | `50428171610` | 4,140,064 | — | 1,936 ms | 105 ms | 284,772 KB | 4.400 s |
| zstd 3 parallel | `50428432856` | 5,310,292 | +28.3 % | **253 ms** | 43 ms | 133,192 KB | 5.537 s* |
| zstd 9 parallel | `50428557317` | 4,978,613 | +20.3 % | 493 ms | 62 ms | 169,836 KB | 6.106 s* |

\* Diferencia de total por varianza de `realise` (1.4 s vs 4.3 s / 3.5 s en el
runner); la fase comparable es `sign-export`.

### Paquete grande (`libllvm-static`, 1 path, NAR ~92 MB xz)

| Config | Run | NAR bytes | vs xz | sign-export | verify | RSS máx. | Total |
|---|---|---:|---:|---:|---:|---:|---:|
| xz default | `50428650121` | 91,834,000 | — | 209,370 ms | 4,029 ms | 247,320 KB | 220.669 s |
| xz parallel=true | `50452127473` | 93,583,400 | +1.9 % | 64,322 ms | 3,491 ms | 591,708 KB | 75.222 s |
| zstd 3 parallel | `50451954799` | 143,777,919 | +56.6 % | **1,973 ms** | 1,169 ms | 247,728 KB | 10.816 s |
| zstd 9 parallel | `50452318349` | 120,252,154 | +30.9 % | 9,219 ms | 1,092 ms | 247,696 KB | 17.482 s |

Conclusiones:

- xz sobre NAR grandes es inviable en el runner (~2.3 MB/s, 209 s para 92 MB);
  `parallel-compression=true` lo acelera 3.3x pero sigue 33x por detrás de
  zstd 3 y añade ~2.4x RSS.
- zstd 3 es **106x más rápido** que xz en exportación sobre el caso grande y
  **3.4x** en verificación, a cambio de +28 % (lote pequeño) / +57 % (NAR
  grande) de tamaño. zstd 9 reduce el sobrecoste a +20 % / +31 % pero cuesta
  4.7x más tiempo de exportación que zstd 3.
- Decisión: default de `catalog.yml` = `zstd`, nivel `3`,
  `parallel-compression=true` (los NAR históricos publicados en xz no se
  recomprimen; el `Compression` de cada narinfo sigue siendo explícito y los
  clientes Nix mezclan ambas compresiones). xz queda seleccionable por input.

## Receta v2: hallazgo y corrección (`58c27bf`)

El intento de benchmark con `recipe_version=2` (run **`50452527141`**) falló:
`facades=0, actual=59` porque la receta v2 cambia el hash de todas las
derivaciones, de modo que **ningún** path del cierre v1 publicado coincide en el
inventario; la receta v2 solo sirve para catálogos nuevos completos y **no**
debe activarse sobre el catálogo actual.

Además destapó un bug en `gen-batch-nix.py`: la expresión Nix usaba fachada
para toda dependencia presente en `facades.json` aunque no estuviera publicada
(`builtins.hasAttr name facadePkgs`), ignorando la lista filtrada
`facade_names`. Con dependencias no publicadas (v2, o un paquete nuevo del que
dependa el lote) las fachadas no son realizables y el `nix-store --realise`
falla en cascada. Corregido en `58c27bf`: la expresión recibe `facadeNames`
(solo publicadas y con cierre de fachadas) y el resto cae a `importDeb` real;
tests `tests/test_gen_batch_nix.py` (30 tests del módulo OK).

## Limitaciones y pendientes

- Evidencia funcional de rendimiento solo `x86_64` (la CI no tiene imagen
  `aarch64`); `aarch64` queda cubierto por staging/tests de evaluación, no por
  ejecución real en AVD.
- El benchmark no mide subida real a Releases/Pages ni descarga desde el
  dispositivo; mide bytes de NAR, compresión local, `verify` y tiempos del
  pipeline. La publicación real con `zstd` + `inventory-<arch>.json` firmado
  debe validarse en el primer run de `catalog` de la rama al desplegar.
- Los `.deb` del fixture son los reales del índice, pero las versiones
  `.bench1` no se publican; el inventario remoto usado es el de producción
  (v1) con fallback verificado por manifest firmado.
- Nada de esto se ha ejecutado aún en teléfono físico ni en Termux real; no se
  declara validado en dispositivo.
- No se recomprime ningún NAR histórico publicado ni se modifica el store de
  `main`; la rebaja de tamaño de futuros NAR con zstd 9/xz queda como opción
  de configuración si el ancho de banda pesa más que el tiempo de CI.
