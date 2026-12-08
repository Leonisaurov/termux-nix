# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-08. Último commit de producto: `326d2fa`.
CI `build` verde (run `47975931947`): `nix` compilado para x86_64 y aarch64.

## Estado en una frase

Nix 2.36.0 ya es un binario Bionic nativo que funciona con store en
`$PREFIX/nix/store`; las recetas de termux-packages construyen el `.deb` en
GitHub Actions y se ha validado en Termux Runtime x86_64 y aarch64 (QEMU).
Falta convertir CI en la fuente de paquetes precompilados para el teléfono
(binary cache firmada), la activación por generaciones y el bootstrap.

## Lo que NO hay que repetir

- No re-auditar el intento anterior: está en `legacy/glibc-attempt/` y
  auditado en `RESEARCH.md` §2.
- No volver a portar Nix a Bionic desde cero: los parches están en
  `packages/nix/*.patch` y documentados en `docs/PATCHES.md`.
- No cambiar `store-dir`: `$PREFIX/nix/store` está decidido (ADR-0003) y
  cambiarlo invalida todos los hashes.
- No ejecutar builds lentos en local (QEMU/Docker): la política es CI.
- No asumir hardlinks en Termux (SELinux deniega `link(2)`, corrección del
  usuario). `auto-optimise-store = false`.
- No asumir que el sandbox de Nix funciona: se sondea en runtime. El modo
  proot está autorizado como experimental y Nix nunca corre bajo proot.

## Verificado (nivel 2, Termux Runtime)

- Nix nativo: eval, store SQLite, derivaciones, perfiles, generaciones,
  rollback, GC, export/import NAR, binary cache firmada, sustitución,
  rechazo de artefacto corrupto y recuperación tras interrupción.
- `LD_PRELOAD=libtermux-exec.so`, `TMPDIR=$PREFIX/tmp` y perfil
  `$HOME/.nix-profile` funcionan.
- Suite funcional: 109 PASS / 8 FAIL / 21 SKIP; fallos clasificados en
  `docs/TESTING-RESULTS.md`.
- Recetas `libblake3`, `libgc` (C++) y `nix` con el motor real de
  termux-packages; `.deb` de Nix instalado y ejecutado en x86_64 y aarch64.
- Conversor `scripts/termux-apt-to-nix.py`: cierres de `hello`, `ripgrep`,
  `git`, `python`, `bash` construidos y ejecutados; catálogo completo resuelto
  (3041/3046, sin ciclos, `valkey` sin resolver).
- Activación S1: `scripts/termux-link.py` con colisiones, journal, rollback y
  merge de conffiles de 3 vías.

No validado: **dispositivo Android físico** (nivel 4).

## Siguiente hito: M6 — binary cache firmada del catálogo

Objetivo: que un Termux limpio instale paquetes del catálogo **descargando**
desde nuestra cache, sin compilar (ADR-0008).

Criterio de aceptación:

1. CI genera objetos del store (NAR + narinfo) para un catálogo pequeño
   (`hello`, `ripgrep`, `git`) con el **mismo store path** que produciría el
   Nix del dispositivo.
2. `narinfo` firmados (ed25519) y `nix-cache-info` con
   `StoreDir: /data/data/com.termux/files/usr/nix/store`.
3. En un Termux limpio, con `substituters` y `trusted-public-keys` apuntando
   a la cache, `nix copy --from` / `nix profile install` descarga y ejecuta
   sin builds locales.
4. Un artefacto corrupto o firmado con clave desconocida se rechaza.
5. Publicación en GitHub Releases/Pages **solo con autorización**; en la
   sesión de desarrollo se usan artifacts y una clave efímera.

### Cómo generar los objetos de la cache en CI (decisión de diseño abierta)

Se necesita un Nix que corra en el runner (Ubuntu x86_64) **con nuestro
store-dir** para que los store paths coincidan con los del teléfono.
Opciones investigadas hasta ahora:

- **A. Construir Nix nativo para Ubuntu en CI** (mismo fuente y parches; los
  parches Android son condicionales o inocuos en glibc) con
  `-Dlibstore:store-dir=$PREFIX/nix/store`, y hacer que exista un prefijo
  Termux falso en el runner (`/data/data/com.termux/files/usr/bin/{bash,dpkg-deb,...}`
  como symlinks a herramientas del host, con `sudo`). Las derivaciones usan
  exactamente los mismos strings que en el dispositivo, así que los store
  paths coinciden; el payload sale del `.deb` con SHA256 fijado.
  - Pro: reutiliza el conversor tal cual; validable comparando paths con el
    dispositivo.
  - Contra: prefijo falso; dpkg-deb del host vs Termux (solo importa el
    contenido NAR, que es el mismo .deb).
- **B. Ejecutar el Nix x86_64 de Android dentro de Termux Runtime (proot) en
  el runner.**
  - Pro: entorno idéntico al dispositivo.
  - Contra: descargar rootfs + proot en cada job; más lento y más piezas.
- **C. Generar NAR/narinfo/store paths en Python**, sin Nix en el runner.
  - Pro: ligero.
  - Contra: reimplementar el algoritmo de store paths de Nix (riesgo alto de
    divergencia). Solo aceptable si A/B fallan.

Recomendación para empezar: **A**, con una comprobación cruzada contra el
dispositivo (Termux Runtime x86_64) de que `hello`/`git` producen los mismos
store paths. Si no coinciden, pasar a B.

### Primeros pasos concretos de la próxima sesión

1. Crear un job/workflow `cache.yml` que construya Nix para Ubuntu (opción A).
2. Ejecutar el conversor sobre `hello` y comprobar que el store path coincide
   con el que produce el Nix Android en Termux Runtime.
3. Exportar el cierre con `nix copy --to file://...`, firmar con
   `nix key generate-secret` (clave efímera de test) y publicar como artifact.
4. Probar en `recipe-test` (Termux Runtime) con
   `nix copy --from file://... --option trusted-public-keys ...`.
5. Solo después: workflow de publicación, claves reales en secrets,
   `substituters` en `nix.conf`.

## Entorno de laboratorio

- `termux-runtime` (repo local `~/Develop/C/proot-termux/termux-runtime`,
  versión 0.1.0). Envs: `nix-port` (x86_64, ns), `recipe-test` (x86_64,
  instalación limpia del .deb), `nix-port-aarch64` (QEMU), `recipe-final`.
- Contenedor Docker `termux-nix-builder` (parado) con termux-packages y el
  overlay ya inyectado; se recrea con `scripts/run-docker.sh`.
- Artefactos de CI descargados en `~/Develop/.tmp/termux-nix-build/artifacts-*`
  (temporales, no forman parte del repo).
- Comandos de laboratorio: `dev/README.md`.

## Decisiones cerradas

| Decisión | ADR |
| --- | --- |
| Port nativo Bionic, sin glibc/proot para Nix | 0001 |
| Nix 2.36.0 | 0002 |
| Store `$PREFIX/nix/store` | 0003 |
| Single-user, sin daemon | 0004 |
| Sandbox: none default, nix si se puede, proot experimental autorizado | 0005 |
| Restructura del repo y legacy | 0006 |
| Conversión S1 base + S2 selectiva | 0007 |
| CI construye, dispositivo descarga | 0008 |
| Bootstrap mínimo con pasos de cambio de gestor | 0009 |

## Riesgos abiertos

- Dispositivo físico: permisos, SELinux, userns, W^X, espacio.
- Límite de shebang/path con store largo en kernels Android antiguos.
- Conffiles/scripts de mantenimiento y colisiones en la activación completa.
- Tamaño del bootstrap y restricciones de la app Termux.
- Mantenimiento del overlay `libgc`.

## Mapa de documentación

`RESEARCH.md` (evidencia) · `PLAN.md` (fases) · `ARCHITECTURE.md` (diseño
real) · `DEPENDENCIES.md` · `PACKAGE-CONVERSION.md` · `BOOTSTRAP-DESIGN.md` ·
`TESTING.md` + `docs/TESTING-RESULTS.md` · `PROGRESS.md` (bitácora) ·
`BLOCKERS.md` · `REPORT.md` · `docs/adr/` · `docs/ANDROID-CONSTRAINTS.md` ·
`docs/PROOT-SANDBOX.md` · `docs/TERMUX-RUNTIME-FINDINGS.md` ·
`docs/TERMUX-PACKAGES-NOTES.md`.
