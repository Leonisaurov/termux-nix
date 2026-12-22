# M22 P0.E — Auditoría de identidad y fan-out del conversor S1

Fecha: 2026-12-22. Datos de entrada: mandato consolidado (§7/E5), cierre
`v0.3.0-m21` publicado y checkout `e0b94b1`. No se reconstruyó ni modificó
ningún NAR histórico.

## 1. Evidencia observada (E5)

- `termux-tools` 1.46.0+really1.45.0-1 aarch64 tiene dos store paths activos
  en el caso físico:
  `cd9yjj5874i6w5c22l8xk2pgcg5p2xs5-…` y
  `id4r6ia90iyqzmr1l7a0q44pf1jn7n1w-…`.
- Ambos `nix-support/termux-meta` son idénticos: `pkg=termux-tools`,
  `version=1.46.0+really1.45.0-1`, `arch=aarch64`, misma URL de
  `termux-main`, mismo `sha256=970fb05a…e98e1`; `bin/chsh` idéntico
  (`d68de8e6…ba437e30`).
- Sus NAR hash difieren. `diff -qr --no-dereference` solo difiere en
  `nix-support/termux-deps`: un path referencia
  `m846pq3a…-termux-curl-8.24.0-1-aarch64` y el otro
  `p7hra35m…-termux-curl-8.24.0-1-aarch64` (20 de 21 referencias directas
  coinciden).
- **CONFIRMADO:** la causa inmediata del choque E5 es que el cierre del store
  contiene dos representaciones del mismo `.deb` lógico con distinto
  `termux-deps`; el planner P0.A las trata como equivalentes para la
  activación (mismo nombre/versión/arch/sha/canal y payload sin metadata de
  grafo) y conserva una sola.
- **INCIERTO (origen exacto de Curl):** los dos paths de Curl no figuran en
  los snapshots/catálogos ni evidencias archivadas en este checkout
  (`docs/evidence/` conserva los Curl de M20/M21 publicados, no esos dos
  identificadores); habrían requerido el store/NAR físico del teléfono o
  snapshots intermedios ya no referenciados. No se afirma su receta/inputs
  sin esa evidencia. Por el diseño de `DEFAULT_NIX` (ver §2), dos paths de
  Curl distintos implican distinta derivación (p. ej. distinto cierre/dep de
  `libcurl`/`openssl`, receta v1/v2 o distinto lock/checkpoint), no un simple
  renombrado.

## 2. Mecanismo de amplificación (CONFIRMADO en código)

`DEFAULT_NIX` (v1/v2) construye cada derivación con:
- script builder que imprime `deps` (los store paths exactos de `depends`) en
  `nix-support/termux-deps`;
- `inputDrvs` con los outputs exactos de todas las dependencias;
- `fetchurl` del `.deb` por sha256.

Por tanto:
- cambiar el **payload** de un `.deb` cambia su `sha256`/fetchurl y su output;
- cambiar **una dependencia** (aunque su payload sea idéntico, como E5) cambia
  el texto del builder y `inputDrvs` del dependiente ⇒ nuevo `.drv`/outPath y
  cascada transitiva por todo el grafo;
- cambiar **política/receta** (`recipe_version`, `dependency_resolution`,
  fuentes/ABI) cambia igualmente la identidad del output;
- esto explica la amplificación observada Curl → termux-tools → glibc-runner:
  un cambio en Curl puede arrastrar a todos sus dependientes aunque el `.deb`
  no haya cambiado.

### Cuantificación reproducible

`scripts/audit-fanout.py` calcula sobre un `packages.json` + `catalog.tsv`:
fan-out directo/transitivo por paquete, cierre afectado por `--changed` y
grupos de mismo `(pname,version,sha256)` con distinto path/identidad. El test
`tests/test_audit_fanout.py` fija un grafo Curl → {tools-a, tools-b} →
glibc-runner → app: un cambio en Curl afecta 4 dependientes transitivos y
detecta las dos instancias de termux-tools del mismo `.deb`. En el catálogo
publicado, el fan-out de cada paquete se puede obtener en CI focalizada con
ese script (sin Nix ni descargas).

## 3. Opciones evaluadas y decisión

| Opción | Riesgo | Decisión |
|---|---|---|
| Reescribir NAR/derivaciones históricas para deduplicar Curl | rompe hashes, firmas, locks/pins | rechazada |
| Sustituir paths exactos en `termux-deps`/NAR | falsifica referencias y rompe reproducibilidad | rechazada |
| Cambiar el builder v1 por defecto para quitar deps del texto/hash | cambia todos los outPaths publicados | rechazada para hotfix |
| Planificador de activación que deduplica proveedores equivalentes | conserva NAR/firmas; resuelve E2/E5 | **aceptada (P0.A, ADR-0010)** |
| Receta v3 opt-in para symlinks | solo artefactos nuevos; no toca v1/v2 | **aceptada (ADR-0012)** |
| Separar payload de metadata de grafo/reutilizar conversión por inputs idénticos | rediseño de identidad; requiere migración incremental y nueva evidencia de rendimiento | **futura, no bloquea hotfix** |

Regla operativa: no cambiar el output de una derivación histórica sin cambiar
su identidad; cualquier optimización futura de identidad debe ser opt-in,
validada con fixtures comparables y no invalidar locks/pins publicados.
