# CI-PIPELINE.md

Estado 2026-12-08: workflows `lint`, `build`, `cache` y `pages`
implementados; el bootstrap mínimo y el switch de coexistencia están
implementados y validados en Termux Runtime, pero el artefacto de bootstrap
de CI aún no se ha lanzado.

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
local quedan solo pruebas rápidas.

Recursos en Actions: los runners estándar de ubuntu-24.04 tienen 4 vCPU y
16 GiB de RAM, suficientes para compilar Nix; el recurso escaso es el disco,
así que el workflow libera Android SDK/.NET/GHC/CodeQL antes de empezar y
reutiliza `.termux-build` con `actions/cache`. zram/swap no aporta aquí (es
RAM comprimida, y el problema no es RAM); si se usara un runner self-hosted
con poca RAM, ahí sí tendría sentido añadir swap/zram.

## `cache.yml` (implementado y ejecutado)

Matriz `aarch64` + `x86_64`: tarball oficial de Nix 2.36.0, prefijo Termux
falso para el builder, índice APT de Termux y `scripts/build-cache.sh`.
Genera la binary cache firmada (clave efímera de prueba), el perfil por
defecto (`--profile`), `catalog.tsv` (`--catalog`), `bootstrap.env` y
`manifest.json`. Los `.drv` y las fuentes fixed-output no exigen firma; las
salidas del perfil sí y se exportan firmadas.

## Planificado

- **Catálogo**: sincronización desde el índice APT firmado, conversión
  incremental, informe de cobertura (`RESEARCH.md` §9).
- **Bootstrap en CI**: lanzar `cache` con las semillas del perfil mínimo
  (`bash coreutils ca-certificates hello`) e incluir `nix` en el perfil.
- **Bootstrap de la app**: generación del zip para la app Termux y validación
  en dispositivo.
- **Publicación**: releases de GitHub para NARs grandes, Pages para metadata.
  No se publica nada sin autorización explícita.

## Reglas

- No se publican releases ni se tocan secretos en un PR.
- Un fallo de infraestructura (red, mirror, Docker) se distingue de un fallo de
  compilación o compatibilidad.
- Los workflows deben poder reanudarse: artefactos ya construidos se reutilizan
  antes que recompilar.
