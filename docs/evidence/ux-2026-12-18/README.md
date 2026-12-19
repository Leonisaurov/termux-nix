# Validación UX nativa M20 — rama `fix/m20-native-nix-ux` (2026-12-18)

Commit validado: `b9f553e` (base `69d2f9b`). Solo se publicaron releases
**prerelease** de staging (`staging-ux-<run_id>`); no se tocó ningún canal
estable, Pages ni `catalog-cache`, y no se fusionó el PR
https://github.com/Leonisaurov/termux-nix/pull/1.

## Staging y CI

| Run | Workflow / arch | Resultado | Tiempo | Artefacto |
| --- | --- | --- | --- | --- |
| `50411895203` | `staging-ux` x86_64 | **success** | 3m21s | release `staging-ux-50411895203`: 3064 paquetes, `termuxpkgs=ecf36329eff738567058ae00c3eec61a185132a1102da175afe442999479b8d4`, snapshot `8cfe25d832fc32d37911e0262942c3746d2af6efe4009dc06da127decd8f1624` |
| `50412414745` | `staging-ux` aarch64 (`workflow_dispatch`) | **success** | 3m31s | release `staging-ux-50412414745`: 2916 paquetes, mismo `termuxpkgs`, snapshot `4f54a7b63e3a2b83d790acdd3c969800e4e19428ecd708d30b8286ff8a9093e5` |
| `50411895134` | `lint` | **success** | 2m32s | `test_activation`, `test_native_ux`, estáticos |
| `50413700924` | `flake-eval` aarch64 | **success** | 55s | eval/subcomandos/CLI/canarios S2 sobre `b9f553e` |
| `50414576932` | `flake-eval` x86_64 | **success** | 54s | eval/subcomandos/CLI/canarios S2 sobre `b9f553e` |
| `50412372296` | `android-emulator` `mode=m15` x86_64 | **success `FAILS=0`** (100 PASS, 0 FAIL) | 9m39s | `m15-50412372296.log` |
| `50413692897` | `android-emulator` `mode=uxmigration` x86_64 | **success `FAILS=0`** | 6m24s | `uxmigration-50413692897.log` |

Staging: build del flake/bootstrap desde el catálogo ya publicado firmado
(3064/2916 paquetes conservados), sin recompilar paquetes ni publicar en
canales estables. Bootstrap x86_64 verificado en M15:
`f46d8d65aabc2c7f27e672f44dec27b68f37d52c52c8680c564a2accdf9de874`.

## M15 publicado en AVD x86_64 (`50412372296`)

Verificado de extremo a extremo usando exclusivamente el flake publicado
(`tarball+https` de `staging-ux-50411895203`) y el bootstrap staging:

- `pkg update` y configuración distribuida (`http2=false`,
  `http-connections=2`, timeouts 10/60/3, `require-sigs`).
- Plantillas `nix flake init` sin argumentos y `-t termux#default`/`cxx`;
  build/run real de C/C++, Autotools, CMake, Meson, Python, Rust, Go,
  Node.js y Java 21/17; `nix flake check`, `nix run #hello`.
- `nix develop` no interactivo con `SHELL` en el store y **sin** aviso
  `flake:nixpkgs`; `print-dev-env --json` (68 variables, 0 funciones) y
  reutilización del store.
- `pkg update` idempotente y conservación de proyectos y locks.
- **Vim**: `pkg install vim` ejecuta `vim --version`, edita un archivo real
  y crea alternatives maestros/secundarios (`vim/ex/view/vimdiff/vimtutor/
  editor/vi`, esclavos de man). Rotura de `view`/`ex`: `doctor` informa
  `alternatives-enlaces` y devuelve diagnóstico con error (exit 1);
  `reconcile` repara, es idempotente y restaura la ejecución. `pkg rollback`
  retira Vim y limpia enlaces/alternatives; `pkg install vim` tras rollback
  reinstala; `pkg remove vim` limpia enlaces/alternatives.
- `nix profile add termux#vim` activa Vim **sin avisos de enlace colgante**;
  `nix run termux#vim -- --version` y `nix shell termux#vim --command vim
  --version` ejecutan Vim 9.2.
- Sin `.deb` nuevos en el store durante el flujo publicado.

### Diferencia del envoltorio Vim (avisos de enlaces colgantes)

- El `nix profile add termux#vim` original (paquete S1 tal cual) hacía que
  `buildenv` omitiera `bin/rview -> vim` y `bin/rvim -> vim` con
  `warning: skipping dangling symlink`; Vim podía no quedar ejecutable en
  el perfil.
- El primer envoltorio de la rama enlazaba el paquete base y añadía
  `bin/vim`; pero `libDirsFor` incluía el propio paquete base en
  `LD_LIBRARY_PATH`, así que el NAR derivado lo referenciaba, el cierre S1
  lo añadía al perfil junto al envoltorio y colisionaba en `buildEnv`
  (`An existing package already provides .../libexec/vim/ex`), persiguiendo
  además los avisos del paquete base.
- Corrección final (`scripts/gen-flake.py`): derivación `-termux-repair`
  **autocontenida** (copia real del árbol S1 sin symlinks absolutos al
  paquete base, excluye `name` de `libDirsFor`, añade `bin/vim` y elimina
  solo colgantes ajenos como la licencia). Queda trazabilidad al paquete
  base/dependencias en los inputs de la derivación, sin modificar el store
  ni NAR históricos. Resultado verificado en `50412372296`: el perfil no
  colisiona y `nix profile add termux#vim` no muestra `dangling symlink`.
  Límite: el artefacto derivado copia el contenido de Vim (~35 MB) en un
  path de store nuevo por dispositivo al construir el envoltorio.

## Migración m19 → rama en AVD x86_64 (`50413692897`)

Parte de una instalación m19 real con perfil (`generaciones=20`,
`store=330` paths), instala `hello`, crea proyecto legado con lock real,
marcador/config personalizada y despliega los scripts de la rama (simula
`pkg upgrade termux-nix`), luego ejecuta `pkg update` contra el snapshot de
la rama:

- `snapshot current` activo `8cfe25d8…`; ruta estable `termux-flake` es
  directorio real sincronizado con `current/termux-flake`; registro conserva
  `termux` y `templates`.
- Config personalizada (`# marcador-usuario-ux`, `max-jobs = 2`) preservada;
  se añade red conservadora `http2=false`/`http-connections=2`.
- Perfil, generaciones y store intactos (`330 → 330`); proyecto legado,
  `flake.lock` y archivos de `HOME` conservados; `hello` sigue ejecutando.
- `doctor` detecta proyecto legado; `reconcile` migra con backup
  `.termux-nix.bak`, conserva lock histórico y actualiza `flake.nix`;
  segunda pasada **idempotente**; `nix flake init` (sin args y
  `-t termux#default`) y lock `flake:termux` funcionan; el proyecto migrado
  construye y ejecuta `hello`.

Fallos ambientales observados (no de código, reintentados): carrera de
`TermuxInstaller` al extraer `usr-staging` (`50404818448`,
`50406386675`), y descarga corrupta de imagen del emulador en
`50412380954` (`Error on ZipFile unknown archive`).

## Límites

- AVD disponible solo **x86_64** (imagen `google_apis;x86_64` del workflow).
  **aarch64**: staging y `flake-eval` aarch64 PASS; no hay ejecución
  funcional aarch64 en AVD ni se relanzó el teléfono físico.
- El teléfono físico del propietario (aarch64) sigue siendo **observación
  del propietario**, no PASS de CI (`owner-phone-2026-12-18.md`).
- `mode=m15` no valida un `pkg upgrade` real v1→v2 de paquete del catálogo
  (eso lo cubre `mode=full` histórico sobre m19 y sus tests).
- La release conjunta con M20 permanece pendiente de coordinación; este PR
  queda como borrador sin fusionar.

## Procedimiento de actualización que preserva el estado

Para una instalación m19 publicada, el camino validado en `50413692897`
equivale a actualizar el gestor y luego el catálogo, sin reinstalar el
bootstrap ni borrar datos:

```sh
# 1. Actualizar las herramientas del gestor termux-nix al build nuevo
#    (despliegue de $PREFIX/nix/bin/termux-nix*; los archivos
#    $PREFIX/nix/bin/*.bak/backups de HOME se conservan).
pkg upgrade termux-nix
# 2. Refrescar snapshot firmado, ruta estable del flake y registro local.
pkg update
# 3. Diagnóstico/migración no destructiva de proyectos y alternativas.
termux-nix doctor
termux-nix reconcile
# 4. Verificar y, solo si hace falta, revertir.
termux-nix doctor
pkg list-installed
pkg rollback
```

`pkg update` no cambia generaciones del perfil; `HOME`, store, perfiles,
generaciones, `sources.list`, `nix.conf` propio y configuraciones del usuario
se conservan. `reconcile` crea `.termux-nix.bak` antes de tocar `flake.nix`
de proyectos o `nix.conf` y es idempotente. Si el estado queda roto,
`pkg rollback` revierte la generación del perfil y la activación restaura
alternatives y enlaces; para restaurar el bootstrap anterior queda
`termux-nix-bootstrap rollback`.

## Integración en `main` y cierre M20 (2026-12-19)

La rama se integró en `main` (`232b6f5`, con conflictos resueltos preservando
Native UX + canarios/S2; `ee8353e` se incorporó como `97ece81`) y el workflow
temporal `staging-ux` se retiró en `3cb9cf8`. La evidencia final de la
publicación consolidada, la actualización real m19→m20 desde Pages oficial,
la reparación Vim publicada en cache firmada y las validaciones AVD definitivas
se archiva en `docs/evidence/m20/`, `docs/M20-ECOSYSTEM.md`, `HANDOFF.md` y
`PROGRESS.md`. Este documento conserva el registro histórico de la validación
de la rama sobre `b9f553e` (prerelease staging); no es la evidencia de la
release consolidada.

Logs de los runs de rama archivados junto a este README:
`m15-50412372296.log` (sha256 `8d3bf652…`) y
`uxmigration-50413692897.log` (sha256 `261838e5…`).
