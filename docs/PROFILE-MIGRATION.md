# Unificación de `pkg` con `nix profile` (M13) — diseño

Estado: **implementado** en M13 (backend moderno en `scripts/termux-nix`, hook + parche 0008, migración y snapshot transaccional); matriz funcional en AVD en `ci/android-full.sh`.

## Estado actual (auditado)

- `pkg` (`scripts/termux-nix`) opera sobre el perfil
  `$PREFIX/nix/var/nix/profiles/default` con `nix-env`:
  `-i`, `-e`, `-q`, `--set`, `--rollback`.
- El perfil por defecto de Nix 2.36 en este port es **el mismo** path:
  `localstatedir = $PREFIX/nix/var`, perfil `nix/var/nix/profiles/default`.
- `nix profile` (Nix 2.36) acepta un perfil con `manifest.nix` legacy: lo
  lista y, en la primera escritura (`add`/`remove`/`rollback`), lo convierte
  a `manifest.json` (formato moderno v3) conservando los store paths.
- `pkg` añade el cierre completo de dependencias al perfil
  (`install_missing_closure`): la activación S1 materializa `$PREFIX` desde
  el árbol de la generación del perfil, y los ELF del catálogo resuelven por
  `RUNPATH=$PREFIX/lib`.
- La activación (`scripts/termux-nix-activate`) materializa el árbol de la
  generación en `$PREFIX` (excepto `nix/`, `var`, protección de `bin/pkg` y
  `var`), con journal, conffiles y rollback.
- `pkg update` verifica `catalog.tsv` y `termux-flake.tar.gz` con la clave
  ed25519 de metadatos; instala el flake local y el registro `termux`.

## Objetivo

Un único perfil por defecto gestionado por `nix profile` y visible desde
`pkg`:

```bash
pkg install vim && nix profile list     # vim aparece
nix profile add termux#ripgrep && pkg list-installed  # ripgrep aparece
```

Sin wrappers que sustituyan la CLI de Nix: se usan los comandos nativos de
`nix profile` sobre el mismo perfil, ampliando `pkg` como frontend.

## Fases propuestas

1. **Auditoría ejecutable en CI (emulador AVD)**
   - Perfil legacy real creado con `nix-env -i` (bootstrap M11/M12).
   - `nix profile list --json`: comprobar que lista todos los store paths.
   - Primera escritura (`nix profile add <path>`): verificar `manifest.json`,
     que los store paths previos siguen y que la generación anterior es
     enlazada (`-N-link`) para rollback.
   - Fixtures de prueba sin Nix para `pkg` (parseo de JSON, selección de
     nombres, errores).
2. **Lectura compartida**
   - `pkg list-installed`, `info`, `files`, `upgrade` leen el perfil con
     `nix profile list --json` (fallback mínimo a `nix-env -q` para prefijos
     antiguos sin `nix` reciente).
   - Se conserva el mapeo store path→paquete (`termux-meta`/catálogo).
3. **Escritura con `nix profile`**
   - `add`, `remove`, `rollback`: `nix profile add/remove/rollback --profile`.
   - `add` recibe el store path del catálogo (o la ref `termux#pkg` si se
     quiere validar el flake); se conserva la verificación transaccional
     (`verify_transaction`) antes de tocar el perfil: se puede construir un
     perfil temporal con `nix profile --profile $tmp` y luego aplicar el
     cambio al perfil real, o validar candidatos con el snapshot actual.
   - `upgrade`: construir el conjunto deseado en un perfil temporal y
     aplicar; si se encadena `remove`+`add` en el perfil real, documentar
     las generaciones intermedias o usar una sola generación con
     `manifest.json` generado y `nix profile` sobre ella (sin reimplementar
     la CLI).
   - `install_missing_closure` debe seguir añadiendo el cierre mientras S1
     sea la estrategia de runtime; al migrar a S2 (M14) los paquetes
     autónomos dejarán de necesitar el cierre en el perfil.
4. **Activación tras cambios directos de `nix profile`**
   - Mientras S1 dependa de `$PREFIX`, un `nix profile add` directo no
     ejecuta el motor de activación. Opciones a evaluar:
     a) materializar `$PREFIX` desde la generación del perfil en un hook de
        shell (`etc/profile.d`) y en el siguiente `pkg` (barato con las
        optimizaciones de activación);
     b) una extensión pequeña y documentada del port (hook/aviso) si el
        usuario ejecuta `nix profile` interactivamente;
     c) S2: los paquetes autónomos van directos al perfil y no requieren
        activación en `$PREFIX`; los S1 se detectan y activan con `pkg`.
   - Nunca sustituir la CLI de `nix` por un wrapper que reenvíe a `pkg`.
5. **PATH y shells**
   - `$PREFIX/bin` primero (shim de `pkg`), después los perfiles de Nix para
     herramientas que no están materializadas en `$PREFIX`, y `nix shell` /
     `nix develop` con su precedencia habitual. `profile-d-zz-termux-nix.sh`
     ya evita que un `termux-tools` del perfil tape el shim.
   - Probar `bash`, `sh` (dash), `fish` y zsh del catálogo.

## Riesgos y criterios de aceptación

- **Colisiones entre elementos del perfil**: `nix profile` usa prioridades y
  lanza conflicto si dos elementos aportan el mismo archivo. La activación
  S1 aplica `--on-collision keep` al prefijo; hay que clasificar colisiones
  del perfil (mismo fichero en dos paquetes) y fijar prioridades explícitas
  o resolverlas en la conversión.
- **Rollback**: una transacción debe ser una generación del perfil; no se
  aceptan generaciones intermedias visibles que rompan el rollback.
- **Datos del usuario**: `manifest.nix` y configuraciones previas se
  conservan; la migración es reversible (backup del `manifest.nix`/enlaces
  de generación) y probada con interrupciones.
- **Rendimiento**: medir antes/después con `TERMUX_NIX_TIMING=1` en el AVD y
  en dispositivo; `nix profile add` usa `buildProfile` en C++ frente al
  `buildEnv` de `nix-env` (candidato principal a reducir los 500-600 s).
- **Pruebas**: CI en emulador con bootstrap real: instalación nueva,
  actualización desde perfil legacy, instalación/eliminación/rollback desde
  ambas interfaces, perfiles adicionales (`--profile`), `nix shell`,
  interrupción SIGKILL y recuperación, y comprobación de que el usuario
  puede seguir usando `nix profile` sin perder paquetes.

## Implementación M13 (estado real)

- **Perfil único**: `pkg` usa `nix profile list/add/remove/upgrade/rollback`
  sobre `$PREFIX/nix/var/nix/profiles/default` cuando existe el binario `nix`
  (backend moderno). Si no existe (fixtures/legado extremo), conserva el
  backend `nix-env` como fallback. El bootstrap crea `$HOME/.nix-profile`
  como enlace a ese perfil, de modo que `nix profile ...` sin `--profile`
  resuelve el **mismo** perfil.
- **Lectura**: `pkg list-installed/info/files/upgrade` leen
  `nix profile list --json` (formato v3); la caché por transacción evita
  invocar Nix repetidamente. `pkg` mapea path→paquete por `termux-meta`,
  catálogo e índice `packages.tsv` del flake.
- **Escritura**: `pkg install` resuelve el flake local (`termux#<attr>`) si el
  paquete está expuesto con el mismo store path que el catálogo (conserva
  `originalUrl`/`attrPath` para `nix profile upgrade`/listado); si no, usa el
  store path firmado. Prepara/realiza las salidas con `nix build --no-link`,
  calcula el cierre con `nix-store -qR` y hace **una sola** invocación de
  `nix profile add` con los paquetes + el cierre faltante. `pkg remove` mapea
  nombres/rutas a elementos y usa `nix profile remove`; `pkg upgrade` y
  `pkg reinstall` reemplazan elementos con `remove`+`add` y retiran los
  enlaces de generaciones intermedias para dejar una única generación visible
  (rollback vuelve a la transacción anterior, no a un estado intermedio).
- **Procedencia**: los elementos instalados vía flake conservan `attrPath`,
  `originalUrl`, `url` y `storePaths` en `manifest.json`; `nix profile upgrade
  --all` y `nix profile list` los reconocen. Los paquetes no expuestos en el
  flake (o cadenas de dependencias S1) usan store paths y se actualizan con
  `pkg upgrade`; se documenta como limitación de S1 (S2 eliminará el cierre en
  el perfil).
- **Activación inmediata**: parche 0008 + hook `termux-nix-profile-hook`.
  Tras `nix profile add/remove/upgrade/rollback` sobre el perfil por defecto,
  el hook completa el cierre (S1), activa la generación en `$PREFIX` con el
  motor (journal/delta/conffiles/rollback), actualiza
  `$PREFIX/nix/var/lib/termux-nix/activation.current` y revierte el enlace si
  la activación falla. `pkg` exporta `TERMUX_NIX_NO_ACTIVATE=1` para dirigir su
  propia transacción (lock, verificación, activación, rollback). Perfiles
  adicionales (`nix profile --profile ...`) no se activan en `$PREFIX`.
- **Concurrencia**: `pkg` adquiere `flock($PROFILE.lock)` y después
  `flock($STATE_DIR/lock.flock)` (orden fijo perfil→estado) con verificación
  de inodo para el borrado del lock por Nix; el parche 0008 hace que
  `nix profile` adquiera el mismo lock y el hook el de estado. Un SIGKILL
  libera ambos `flock`; no quedan locks de directorio huérfanos.
- **Migración legacy**: la primera escritura de `nix profile` convierte
  `manifest.nix` a `manifest.json` conservando los store paths; las
  generaciones antiguas permanecen. El hook/pkg permiten `rollback` a la
  generación legacy. En CI AVD se prueba instalación nueva y perfil legacy.
- **Pruebas**: `tests/test_m13_profile.py` (backend moderno simulado, hook,
  generación única, procedencia, remove/rollback cruzados, essential,
  fallback store path, aserciones estáticas de la fase D y lógica de
  generación única), `tests/test_snapshot_update.py` (actualización
  transaccional), `ci/android-full.sh` (matriz real en AVD; fase C con
  aserciones legacy y fase D de consolidación; evidencia de run pendiente).

## Consolidación M13 — matriz AVD (fase D, implementado; run pendiente)

`ci/android-full.sh` añade en la fase C (antes de la primera escritura de
`nix profile`) y en una fase D tras la matriz existente:

- **Migración legacy explícita (P0-01)**: antes de `pkg install hello` se
  captura la generación previa del bootstrap (`manifest.nix` de `nix-env`),
  sus enlaces `default-*-link` y sus store paths (`nix profile list --json`,
  con fallback a `nix-env`). Tras `pkg install hello` se exige
  `manifest.json` v3, que todos los store paths previos sigan en el
  manifiesto, que la generación anterior siga enlazada y con su
  `manifest.nix`, y que exista una generación nueva. Si el bootstrap cambiase
  a `manifest.json`, el paso falla con motivo explícito (no hay PASS falso).
- **Fixture real de dos versiones (P0-05)**: en la fase D se crea un flake
  local mínimo con `builtins.derivation` (`builder` = bash del store,
  `PATH` = coreutils del store; sin `/bin/sh` del host) que expone `foo`
  1.0 (`foo-1`) y un segundo snapshot con `foo` 2.0 (`foo-2`); cada snapshot
  incluye su `catalog.tsv` (copia del catálogo del AVD + fila `foo`) y
  `termux-flake/packages.tsv` (procedencia `termux#foo`). Se conmuta
  atómicamente el enlace `$PREFIX/nix/etc/current` entre snapshots y se
  restaura siempre al final. `pkg update` no puede ingerir un catálogo local
  sin firma (`verify_catalog_signature`, `scripts/termux-nix:1594-1597`), por
  lo que el fixture no inventa un override en el frontend: sustituye el
  snapshot activo solo como preparación de test. Si se quiere probar `pkg
  update` con un mirror local firmado haría falta publicar un snapshot con la
  clave de metadatos del CI (no existe clave privada en el repo).
  - `pkg install foo` (v1) → `pkg upgrade` (v1→v2) por `pkg_upgrade_modern`
    (`scripts/termux-nix:2081`): `foo` imprime `foo-2`; `nix profile list
    --json` y `pkg list-installed`/`pkg info` coinciden con el path v2;
    exactamente un `default-*-link` nuevo y ninguna generación previa
    retirada; `pkg rollback` vuelve a `foo-1` y restaura la generación v1.
  - `nix profile upgrade --all` sobre un perfil adicional con historial
    limpio v1→v2 (procedencia `flake:termux`): imprime `foo-2`, una sola
    generación nueva visible, no altera `$PREFIX`; `nix profile rollback
    --profile …` vuelve a `foo-1`.
- **Procedencia y `nix profile upgrade` (Nix 2.36)**: `CmdProfileUpgrade`
  (`src/nix/profile.cc` 761-860) exige `element.source` (instalado desde
  flake) y que `originalRef.input.isLocked()` sea falso (`src/nix/profile.cc`
  790). `flake:termux` (registro indirecto a `current/termux-flake`) es
  unlocked; al re-evaluar el `path:` apunta al snapshot activo y su
  `lockedRef` cambia de `narHash` cuando cambia el flake (`src/libfetchers/
  path.cc:127`), por lo que `upgrade` lo detecta y actualiza. Un flake
  fijado con `narHash`/`rev` (o `path:…?narHash=…`) no se puede actualizar
  con `nix profile upgrade`; para eso está `pkg upgrade`. `fetchSettings.
  tarballTtl = 0` fuerza re-evaluación del flake.
- **Concurrencia (flock perfil/estado)**: en paralelo `pkg install ripgrep`
  (default) + `nix profile remove nano` (default) y, después, `pkg install
  nano` (default) + `nix profile add --profile <alt> termux#ripgrep`
  (perfil adicional). Ambos terminan (timeouts explícitos de 900 s), el
  manifiesto JSON y `pkg list-installed` son legibles/coherentes, el perfil
  adicional no corrompe el principal y `flock -n` sobre `<perfil>.lock` y
  `$STATE_DIR/lock.flock` confirma que no quedan locks retenidos. El
  solapamiento observado se registra en el PASS.
- **GC de generaciones y cierres**: tras el fixture y con `current` ya
  restaurado, `nix store gc` (no `nix-collect-garbage -d`, que borraría
  generaciones) debe conservar: `foo` v1 activo y ejecutable; el path de la
  generación antigua v2 enlazada (`default-*-link`) y ejecutable; el cierre
  completo de los paths activos del perfil; `hello`/`nano`/`git`; el perfil
  adicional de la fase C (`$HOME/alt-profile`) y las generaciones del perfil
  adicional `foo` (v1 activa y v2 histórica). Límite documentado: las
  generaciones de perfiles adicionales son roots si están registradas por
  `createGeneration`/`addPermRoot` (en Nix, enlaces en `gcroots/auto`); los
  paths fuera de todo root (p. ej. borrando enlaces con
  `nix-collect-garbage -d` o `nix profile wipe-history`) sí son recolectables.
- **Datos del usuario / conffile**: el fixture `foo` incluye
  `nix-support/control/conffiles` con `$PREFIX/etc/foo.conf`. El script
  exige que quede como fichero regular (falla si es un enlace al store),
  aplica una modificación del usuario y comprueba que sobrevive a `pkg
  upgrade` v1→v2 y a `pkg rollback` v2→v1. `nix profile` construye la
  generación con `buildEnv` (`src/libstore/builtins/buildenv.cc:70`), que
  omite `nix-support/`; `scripts/termux-nix-activate` ya calcula la unión de
  conffiles desde los paquetes de la generación (además del fichero
  `$GENERATION/nix-support/control/conffiles` si existe) en activación
  fresca/delta y en `link-fresh`/`link-delta` (commit `5488c45`, tests en
  `tests/test_activation.py::test_package_conffiles_without_generation_nix_support`
  con fast y fallback).
- **Tests locales**: `tests/test_m13_profile.py` verifica `bash -n`, la
  presencia de todas las aserciones anteriores y ejecuta con casos simulados
  el bloque Python de `check_single_new_generation` (1 nueva/0 retiradas,
  >1 nueva, retirada, current fuera de las nuevas).

Estado de evidencia: **implementado** en `ci/android-full.sh` y
`tests/test_m13_profile.py`; **pendiente de run AVD** (no se inventan IDs de
run). Riesgo de tiempo: dos builds triviales de `foo` (sin compilador) y
operaciones de perfil pequeñas con timeouts de 900–1200 s; el total añadido
esperado es de minutos, no de horas.

## Fase E — perfil compartido por defecto con `nix profile upgrade --all`

`ci/android-full.sh` añade la fase E tras la D (misma sesión de login),
reutilizando los fixtures `foo` v1/v2 y sus `foo_v1`/`foo_v2`/`dep` ya
construidos en D, sin reconstruirlos:

- **Fixture y catálogo base**: `foo` v1 y v2 comparten la dependencia real
  `foo-dep` 1.0 (referenciada en `$foo_vN/etc/foo.dep`, por lo que
  `nix-store --query --requisites` la incluye y GC la conserva). El
  `flake.nix` de cada snapshot envuelve el flake original del snapshot base
  como input `path:` (`inputs.orig.url`) y expone `packages.<system> =
  orig.packages.<system> // { foo; foo-dep; }`, de modo que el upgrade
  nativo reevalúa también `hello`/`nano`/`git`/`ripgrep` sin fallar por un
  atributo ausente. Los snapshots añaden además las filas `foo`/`foo-dep` a
  `catalog.tsv` y `packages.tsv`; `current` se conmuta atómicamente igual que
  en D.
- **Preflight obligatorio**: antes de mutar nada se exige que
  `$HOME/.nix-profile` sea un enlace que resuelva exactamente al mismo
  target de generación que `$PREFIX/nix/var/nix/profiles/default`, que
  `nix profile list --json` (sin `--profile`) coincida con
  `--profile <default>`, que el hook del port esté presente y que no haya
  `TERMUX_NIX_ACTIVATED_PROFILE`/`TERMUX_NIX_NO_ACTIVATE`/
  `TERMUX_NIX_PROFILE_LOCKED` que desvíen la activación o el lock. Falla con
  mensaje explícito si no se cumple.
- **Estado inicial/final (restauración en trap)**: la fase parte del perfil
  default que dejó D (`foo` v1 instalado con `pkg install foo`, conffile y
  `activation.current`/journal coherentes) y guarda en `$HOME` una copia del
  enlace `default`, target de generación, lista de enlaces `default-*-link`,
  `activation.current`, `activation.tsv`, `$PREFIX/etc/foo.conf` y su
  `.dpkg-new`, y el enlace `current` del catálogo. Al terminar —o ante salida
  por `trap phase_e_restore EXIT`— restaura el enlace `current`, el perfil
  default a su generación inicial, reactiva `$PREFIX` a esa generación con
  `termux-nix-activate --upgrade-from` si estaba en otra, repone
  `activation.current`/journal/conffiles, retira las generaciones creadas
  durante la fase y verifica que `foo` v1 y `foo-dep` vuelven a ejecutar y
  que los enlaces de generación coinciden con los iniciales.
- **Qué verifica** (todo en la misma sesión de login):
  1. `nix profile upgrade --all` **sin `--profile`** sobre el perfil default
     compartido (snapshot v2 en `current`): `foo` imprime `foo-2`
     inmediatamente sin reiniciar shell, `command -v foo` y
     `$PREFIX/bin/foo` enlazan al store v2 y `PATH` sigue empezando por
     `$PREFIX/bin`.
  2. Visibilidad en `pkg`: `pkg list-installed` muestra `foo` una sola vez,
     `pkg info foo` refleja el path v2 y el manifiesto JSON tiene una única
     entrada `foo` v2 con procedencia `flake:termux`.
  3. Una sola generación nueva visible del perfil default
     (`check_single_new_generation`: exactamente 1 nueva, 0 retiradas), con
     `current` apuntando a ella; `pkg upgrade`/rollback también pasan por la
     comprobación.
  4. Conffile del usuario: `foo.conf` se instala regular en v1, se marca
     `usuario-fase-e`; tras `nix profile upgrade --all` sobrevive con el
     contenido del usuario y el merge de 3 vías crea `foo.conf.dpkg-new` con
     el default v2; sobrevive también a ambos rollbacks cruzados.
  5. Rollback cruzado: `pkg rollback` tras `nix profile upgrade --all` vuelve
     a v1 (perfil, `pkg list-installed/info`, enlace de `foo` y dependencia);
     tras limpiar la generación v2 aislada del escenario 1, `pkg upgrade`
     seguido de `nix profile rollback` (sin `--profile`) vuelve a la
     generación v1 conservando el enlace v2 y verificando las tres vistas.
  6. Cierre y dependencias: tras upgrade/rollback `foo_v1`/`foo_v2`
     referencian `foo-dep`, `nix-store --query --requisites` la incluye,
     `$PREFIX/bin/foo-dep` ejecuta, y un `nix store gc` posterior conserva
     `foo` v1 activo, `foo-dep`, el cierre completo del perfil activo y los
     paths v2 históricos referenciados.
  7. Interrupción: patrón de la fase C (`setsid` + `SIGKILL` tras
     `INTERRUPT_DELAY`, grupo de procesos con `kill -9 -- -$pid`, log en
     disco) durante `nix profile upgrade --all`; se comprueba que no quedan
     locks huérfanos (`locks_free` sobre `<perfil>.lock` y
     `lock.flock`), que `nix profile list --json` no se bloquea y es legible,
     que la generación activa y `foo`/conffile quedan coherentes, y que el
     reintento converge a una única generación v2 íntegra con perfil, pkg,
     conffile y cierre coherentes. Si el comando termina antes del kill, se
     registra `SKIP` honesto con el motivo (igual que en la fase C).
- **Regresiones permanentes**: las aserciones de migración legacy (fase C),
  el fixture v1/v2, conffiles, GC y concurrencia de la fase D se conservan
  intactas; `tests/test_m13_profile.py` añade aserciones estáticas de la fase
  E (preflight del perfil default, invocación sin `--profile`, dependencia
  `foo-dep`, wrapper con catálogo base, rollback cruzado, comprobación de
  generación única, interrupción y `trap` de restauración).
- **No se editan** `scripts/termux-nix` ni `scripts/termux-nix-activate` en
  este frente (los modifica el frente de rendimiento); si la ejecución AVD
  expone un defecto en esos scripts o en el hook, se reporta con evidencia y
  limitación. Riesgo de tiempo: la fase añade ~5 transacciones pequeñas
  (`nix profile upgrade --all`, `pkg rollback`, `pkg upgrade`,
  `nix profile rollback`, reintento de interrupción), un `nix store gc`, una
  activación de restauración y reevaluaciones de flake con el catálogo base
  envuelto; timeouts explícitos de 900–1200 s por operación y presupuesto
  total esperado muy por debajo de 7200 s. Estado: **implementado; run AVD
  pendiente**.
