# ADR 0013 — Recipe v4: builder S1 inmutable del store y bootstrap sin ciclo

- **Fecha:** 2026-12-31
- **Estado:** aceptada para piloto privado (NPS-006; no es el default global)
- **Contexto:** NPS-006 (STAGED): las derivaciones S1 v1/v2/v3 usan
  `$PREFIX/bin/bash` como builder y `$PREFIX/bin` como PATH, con herramientas
  mutables de Termux (`bash`, `coreutils`, `findutils`, `dpkg`, además de
  `sed` en v3). El `.drv`/`outPath` histórico está fijado por la cache firmada:
  cambiar esas derivaciones invalida su identidad canónica.

## Decisión

1. **Coexistencia versionada.** Recipe v4 es un `recipe_version: 4` explícito
   y opt-in. v1/v2/v3 no se modifican; su texto de builder, ATerm, `drvPath` y
   `outPath` permanecen byte a byte iguales. Recipe v4 no es el default ni se
   selecciona automáticamente para catálogos históricos.
2. **Toolchain inmutable.** Cada derivación v4 declara en su propio grafo a
   todos los componentes de su toolchain (54 packages): `bash`, `dpkg`
   (`dpkg-deb`), `coreutils`, `findutils`, `sed` y el cierre de dependencias
   de runtime declaradas por esos paquetes en el índice APT de Termux. El
   builder es el `bash` del store; `PATH` y `LD_LIBRARY_PATH` contienen solo
   directorios de esos outputs; `inputDrvs` incluye los 54 `.drv` del
   toolchain además de los `.drv` de dependencias del paquete; `inputSrcs`
   incluye el `.deb` fijado por URL+sha256.
3. **Bootstrap boundary sin ciclo.** El toolchain son outputs S1 construidos
  con la receta histórica v1 (identidad derivada de `.deb` URL+sha256 +
  receta v1), no con Recipe v4. Recipe v4 consume esos outputs como inputs
  inmutables; nunca los construye. Por tanto v4 no se necesita para construir
  su propio toolchain.
4. **Identidad explícita.** `toolchains/recipe-v4/<arch>.json` fija
   `toolchainDigest` (sha256 canónico de todos los componentes, versiones,
   `debSha256`, `outPath`, `drvPath`, `hashInput` y `drvContent`),
   `toolchainId` (`termux-recipe-v4-<arch>-<16 hex>`), `arch`, `system`,
   `storeDir`, el mapa de herramientas requeridas y la frontera de bootstrap.
   Un `recipe_version: 4` sin manifiesto, con arquitectura distinta o con
   `toolchainDigest` ajeno falla cerrado.
5. **Implementación única.** `scripts/termux-recipe-v4.py` es la única fuente del
   script del builder, de la serialización de entradas y de la plantilla
   `default.nix`. `scripts/termux-apt-to-nix.py` la usa para emitir
   `DEFAULT_NIX_V4`; `scripts/gen-flake.py` la usa para reconstruir el ATerm v4.
   Las recetas v1/v2/v3 conservan sus funciones históricas.
6. **Normalización preservada.** v4 conserva la extracción v2 (`mv`) y el bloque
   de normalización determinista de symlinks de v3 (reglas A–D), más
   `termux-meta`, `termux-deps` y `nix-support/control`.

## Alternativas evaluadas

- **Reescribir las derivaciones S1 existentes**: rechazada; invalida los
  `drvPath`/`outPath` firmados y la cache pública (NPS-006 lo prohíbe).
- **Toolchain compilado con Recipe v4**: circular; rechazada.
- **Minimal closure solo ELF NEEDED de los 5 paquetes**: viable pero exigía un
  resolvedor de sonames propietario en el manifiesto y podía omitir utilidades
  invocadas dinámicamente. Se eligió el cierre conservador de
  `Depends`/`Pre-Depends` de los 5 paquetes (54 componentes), verificable con
  el manifiesto APT y sin heurística ELF propia.
- **Builder bash de `$PREFIX/bin`**: rechazada; es precisamente NPS-006.

## Consecuencias

- Las nuevas derivaciones v4 tienen identidad distinta (builder, PATH,
  `LD_LIBRARY_PATH`, `inputDrvs` distintos) y no sustituyen a las históricas.
- El piloto no demuestra que NPS-006 esté resuelto para todo el catálogo: la
  migración completa del catálogo/cache/firmas y del bootstrap es RV4-2.
- En host Linux (sin runtime Android/Bionic) se puede instanciar y verificar la
  derivación con Nix 2.36 y construir el toolchain S1 (extracción de `.deb`);
  la ejecución real del builder del store requiere Android/Termux, cualificada
  en AVD x86_64. aarch64 nativo queda pendiente de dispositivo/emulador arm64.
