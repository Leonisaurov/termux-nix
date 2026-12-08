# CI-PIPELINE.md

Estado 2026-12-07: workflows `lint` y `build` implementados; catálogo,
binary cache, firmas y bootstrap son **planificados** (no implementados).

## `lint.yml` (implementado)

En cada push/PR:

1. `bash -n` de harness, recetas y scripts legacy; `sh -n` de los shims.
2. `python3 -m py_compile` de `scripts/*.py`.
3. Tests unitarios: `python3 -m unittest discover -s tests`.
4. `shellcheck` de los scripts seleccionados.

## `build.yml` (implementado, no ejecutado aún en GitHub)

Matriz `aarch64` + `x86_64`:

1. Clona `termux/termux-packages` y materializa el overlay (`packages/*`).
2. Construye en el contenedor oficial `ghcr.io/termux/package-builder`:
   `libgc` → `libblake3` → `nix` (secuencial, mismo contenedor).
3. Valida el `.deb` de `nix` con `scripts/validate-deb.sh` (ELF, interp
   Android, sin glibc, RPATH/RUNPATH).
4. Publica el `.deb` como artifact.

Caché: `actions/cache` sobre `.termux-build` (montado en el contenedor),
con clave por arquitectura + hash de `packages/**` y `restore-keys` por
arquitectura. Las dependencias de Nix se descargan con `-i` en vez de
recompilarse.

Política de recursos (decisión del usuario, 2026-12-07): los builds lentos
(aarch64, Nix completo) se hacen en Actions, no en local con QEMU/Docker. En
local quedan solo pruebas rápidas. Los runners de GitHub ya tienen RAM y swap
suficientes; si se usara un runner más pequeño o self-hosted, habría que añadir
swap/zram antes que reducir paralelismo.

## Planificado

- **Catálogo**: sincronización desde el índice APT firmado, conversión
  incremental, informe de cobertura (`RESEARCH.md` §9).
- **Binary cache**: NAR + narinfo firmados ed25519, clave privada solo en
  secrets del CI, nunca en el repo.
- **Bootstrap**: generación del zip para la app Termux y validación en
  dispositivo.
- **Publicación**: releases de GitHub para NARs grandes, Pages para metadata.
  No se publica nada sin autorización explícita.

## Reglas

- No se publican releases ni se tocan secretos en un PR.
- Un fallo de infraestructura (red, mirror, Docker) se distingue de un fallo de
  compilación o compatibilidad.
- Los workflows deben poder reanudarse: artefactos ya construidos se reutilizan
  antes que recompilar.
