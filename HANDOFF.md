# HANDOFF.md

**Para retomar en otra sesión: di «prosigue».** Este documento es el punto de
entrada: estado, decisiones que no se reabren, y el siguiente hito con pasos y
criterios de aceptación.

Última actualización: 2026-12-08. Último commit de producto: `d0573eb`.
CI `build` verde (último run `47986769477`, con el `postinst` corregido):
`nix` compilado para x86_64 y aarch64.
CI `cache` verde (run `47983026154`): cache firmada x86_64 y aarch64; el
artefacto x86_64 se sustituyó en `recipe-test` sin builds. M6 validado además
en Android real x86_64 (Droidloom): hello sustituido desde la cache de CI y
ejecutado; corregido el `postinst` que no creaba `var/nix`. Falta aarch64,
teléfono físico y publicación.

## Estado en una frase

Nix 2.36.0 ya es un binario Bionic nativo que funciona con store en
`$PREFIX/nix/store`; las recetas de termux-packages construyen el `.deb` en
GitHub Actions y se ha validado en Termux Runtime x86_64 y aarch64 (QEMU) y
en Android real x86_64 (Droidloom). La binary cache firmada se genera en CI
con paridad de store paths verificada y ya se consume en el dispositivo; falta
publicarla, aarch64/teléfono físico, la activación por generaciones y el
bootstrap.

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

Validado en Android real x86_64: Droidloom (emulador AOSP, Android 17,
SELinux deshabilitado). No validado: **teléfono físico** ni aarch64.

## Siguiente hito: M7 — bootstrap mínimo y cambio de gestor (coexistencia)

Objetivo: que un Termux limpio instale el puente Nix, inicialice su store y
perfil desde la binary cache firmada, y pueda cambiar `pkg` de APT a Nix y
volver, **sin reemplazar `usr/`** (ADR-0009, modo coexistencia). Es el paso
previo a convertir Nix en el gestor principal.

Criterio de aceptación:

1. `scripts/nix-bootstrap-init` (nuevo) crea
   `$PREFIX/nix/{store,var/nix,var/log/nix}`, inicializa la DB
   (`nix-store --init`) e importa el perfil por defecto (`nix`, `bash`,
   `coreutils`, CA certs) desde la cache firmada, sin compilar.
2. `$PREFIX/nix/var/nix/profiles/default` apunta a una generación utilizable y
   el `nix` del store funciona sin el puente de la capa 0.
3. `termux-nix switch --to nix` hace que `pkg` despache a Nix conservando APT
   como escape hatch; `--to apt` revierte. Journal y estado en `$PREFIX/nix`.
4. En un entorno limpio (`recipe-test`) y en Droidloom: instalar con Nix un
   paquete pequeño del catálogo, ejecutarlo, y comprobar que APT sigue vivo.
5. Nada fuera de `$PREFIX/nix/` y del shim de `pkg` se modifica; rollback
   probado.
6. Reproducible solo con artefactos de CI (o Release si se autoriza).

### Primeros pasos

1. Decidir la fuente de artefactos: artifacts de CI (hoy) o Release público
   (requiere autorización; ADR-0008).
2. Implementar `scripts/nix-bootstrap-init` y `scripts/termux-nix` (switch)
   con tests.
3. Fijar el perfil por defecto y producirlo/exportarlo con `cache.yml` o
   importando el cierre NAR.
4. Validar en `recipe-test` y Droidloom; documentar el journal.
5. Después de M7: activación S1 por generaciones y `pkg` nativo sobre Nix;
   luego el bootstrap principal en failsafe.

### Riesgos del M7

- El perfil necesita `bash`/`coreutils` del store antes de poder descargar:
  resolver con import NAR y CA certs.
- `pkg` es un script de `termux-tools`; el shim debe ser reversible y no
  romper `apt` ni `termux-change-repo`.
- Tamaño del bootstrap: la app Termux carga el zip entero en memoria
  (`BOOTSTRAP-DESIGN.md`), así que el bootstrap principal debe ser pequeño.

## M6 (cerrado) — binary cache firmada del catálogo

Cerrado para x86_64; los pendientes están al final. Detalle: `PROGRESS.md`.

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

### Cómo generar los objetos de la cache en CI (resuelto: A′)

En Nix 2.36 el store-dir es un **setting de runtime** (`store`, cuyo default
sale de `NIX_STORE_DIR`/`NIX_STORE`), no una constante de compilación. Por eso
no hay que recompilar Nix para Ubuntu: el runner usa el tarball oficial
2.36.0 con `NIX_STORE_DIR=$PREFIX/nix/store`, `NIX_STATE_DIR`, `NIX_LOG_DIR` y
`NIX_CONF_DIR` propios, más un prefijo Termux falso
(`/data/data/com.termux/files/usr/bin/{bash,dpkg-deb,...}` → herramientas del
host, creado con `sudo`). Las derivaciones llevan `system = $arch-android`
(setting `system`) y el payload del `.deb` nunca se ejecuta: solo se
desempaqueta con `dpkg-deb -x`, así que un runner x86_64 sirve también para
aarch64.

Paridad verificada en x86_64 (Nix oficial de Ubuntu ↔ `recipe-test`): los
`.drv` y las salidas de hello/libiconv coinciden exactamente en el path.
Detalle y comandos: `PROGRESS.md`, sesión M6.

### Estado de M6

Hecho y verificado:

- `scripts/build-cache.sh`: catálogo → build → firma ed25519 → `nix copy
  --to file://…` + verificación de la cache exportada; `nix-cache-info` con
  el `StoreDir` de Termux.
- `.github/workflows/cache.yml`: matriz x86_64/aarch64, tarball oficial,
  prefijo falso, índice APT, artefacto con cache + clave pública + manifest.
  Run `47983026154` **verde** en ambos arches.
- Sustitución real en `recipe-test` por HTTP: sin builds, tanto con una
  cache local como con el artefacto descargado del run de CI; clave
  desconocida y NAR corrupto rechazados.
- Android real (Droidloom x86_64, Android 17): Nix 2.36.0 instalado desde el
  `.deb` de CI + `libblake3` del overlay; hello y libiconv sustituidos desde
  la cache de CI por HTTP (`adb reverse`) con los mismos store paths, sin
  builds, y `hello` ejecuta `Hello, world!`. Clave desconocida rechazada para
  un output (`lacks a signature by a trusted key`).
- Defecto corregido: el `postinst` no creaba `${PREFIX}/nix/var/nix` y Nix caía
  a un chroot store en `~/.local/share/nix/root`; ahora crea `var/nix` y
  `var/log/nix` (`packages/nix/build.sh`), verificado reinstalando el `.deb`
  del run `47986769477` en Droidloom.

Pendiente:

1. aarch64 en dispositivo real y teléfono físico (SELinux activo).
2. `nix profile install` desde la cache.
3. Publicación, claves reales en secrets y `substituters` en `nix.conf`
   (solo con autorización).

## Entorno de laboratorio

- `termux-runtime` (repo local `~/Develop/C/proot-termux/termux-runtime`,
  versión 0.1.0). Envs: `nix-port` (x86_64, ns), `recipe-test` (x86_64,
  instalación limpia del .deb), `nix-port-aarch64` (QEMU), `recipe-final`.
- Contenedor Docker `termux-nix-builder` (parado) con termux-packages y el
  overlay ya inyectado; se recrea con `scripts/run-docker.sh`.
- Artefactos de CI descargados en `~/Develop/.tmp/termux-nix-build/artifacts-*`
  (temporales, no forman parte del repo).
- Dispositivo real: Droidloom está disponible en este host para
  comprobaciones puntuales (skill `droidloom-launch`); el trabajo normal va
  contra Termux Runtime.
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
`docs/TERMUX-PACKAGES-NOTES.md` · guía web: `site/index.html`
(https://leonisaurov.github.io/termux-nix/).
