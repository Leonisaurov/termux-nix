# Flake del catálogo (`termux`)

Estado: implementado en M12 y validación funcional en CI (`flake-eval`); M15
validado en AVD x86_64 desde el flake publicado (2026-12-18; plantillas
Rust/Go/Node/Java validadas en `mode=m15` `50229981149`, `FAILS=0`, snapshot
`01aca19b…`, `termuxpkgsSha256=06b47de1…`) y M16 (flake remoto agregador
multiarch) con **`remote-flake` `50219656058` (`FAILS=0 SKIPS=0`)**:
agregador `4ffa70a3…`, snapshots `88fec2b9…`/`79f753bf…`, ampliaciones
B13/B14 (`audit-retention`, retención en publish, snapshot firmado gateado,
`git+https`, par de versiones históricas `ruff 0.17.7`/`0.17.8`) y auditoría
de retención ejecutados; `50210051238` es histórico previo. Límites: B13/B14
siguen abiertos como infraestructura (sin GC automático de NAR huérfanos);
runner Linux no es Android. Ver `docs/REMOTE-FLAKE.md`. Límites y pendientes
en «Limitaciones y trabajo pendiente» y «Estado».

## Objetivo

Exponer el catálogo Termux-Nix como flake Nix moderno sin:

- duplicar el catálogo ni crear un segundo conjunto de store paths;
- reconstruir paquetes (las salidas ya están en la binary cache firmada);
- descargar `.deb` al evaluar (`nix search`, `nix flake show`).

Sistemas soportados: `x86_64-android` y `aarch64-android` (el mismo
identificador que usan el conversor, las derivaciones y `nix.conf`).

## Por qué `default.nix` no sirve como flake

`build/catalog/default.nix` define cada paquete con
`builtins.fetchurl { url; sha256; name; }`. Es un primitivo de evaluación:
forzar la derivación ejecuta `ensurePath`/descarga del `.deb`. Un flake que
expusiera ese `default.nix` descargaría todos los `.deb` en `nix search` o
`nix flake show` y ni siquiera tendría por qué coincidir con la cache si el
índice APT cambió.

## Mecanismo: derivaciones reconstruidas y `.drv` perezoso

`scripts/gen-flake.py` reconstruye **offline** (Python puro, sin Nix) el
contenido ATerm exacto de la derivación original de cada paquete a partir de
`packages.json` (nombre, versión, arch, url, sha256, depends) y de las reglas
de serialización de Nix 2.36 (`Derivation::unparse`, `makeStorePath`,
`makeOutputPath`, `fixed:out::sha256:...`).

La reconstrucción está verificada contra lo publicado:

- el store path de salida de `hello` coincide con `catalog.tsv`;
- el path de su `.drv` original coincide con el campo `Deriver` de su
  `narinfo` (`981qm0c9…`), que Nix calcula como texto direccionado por
  contenido con referencias;
- 2265/3049 paquetes del fixture de auditoría coinciden exactamente con
  `catalog.tsv` (el resto son paquetes con versiones/dependencias cambiadas
  respecto al snapshot del índice).

Para evitar que la evaluación descargue nada, el flake no usa `fetchurl`:

- `catalog.json` incrusta por paquete `drvContent`, `outPath`, `deps` y
  `meta` (description/homepage/version/mainProgram).
- `flake.nix` expone `packages.<system>` y `legacyPackages.<system>`. Cada
  paquete es un attrset `type = "derivation"` con `outPath`, `name`, `meta`
  y un `drvPath` **perezoso**:
  `builtins.toFile "<name>.drv" drvContent`.
- `nix search` y `nix flake show` solo leen `type`, `name` y `meta`: no
  fuerzan `drvPath`, no materializan el catálogo y no descargan `.deb`.
- Al forzar `drvPath` (build, profile, shell) se materializan antes los
  `.drv` de las dependencias (`builtins.deepSeq`); cada `.drv` se añade al
  store con `builtins.toFile` (hash de texto sin referencias), de modo que
  `checkInvariants` puede leer los `.drv` de los inputs. El contenido es
  idéntico al original salvo las rutas de los `inputDrvs`, que se sustituyen
  por las de los `.drv` materializados; el hash enmascarado que produce el
  store path de salida sustituye cada inputDrv por el `hashInput` de su
  derivación y por tanto **no cambia**: el `outPath` sigue siendo el
  publicado en la cache.
- Nix realiza el `outPath` desde la binary cache firmada (`require-sigs`),
  sin ejecutar el builder ni descargar el `.deb`.

`gen-flake.py --catalog-tsv catalog.tsv` solo expone los paquetes cuya salida
reconstruida coincide con la publicada; los omitidos (catálogo en
sincronización) se listan en el informe `flake-report-<arch>.json`. Esto es
deliberado: un flake nunca debe prometer un store path que la cache no
firmó.

## Publicación y registro local

- `publish-cache.sh` genera el flake al fusionar `catalog.tsv` y lo publica
  como `termux-flake.tar.gz` (firmado con la clave de metadatos ed25519) en
  `cache/<arch>/` de Pages (dentro del índice acumulado). El workflow
  `publish` prepara `packages.json` desde el índice APT verificado.
- `build-bootstrap.sh` descarga y verifica la firma del tarball, lo extrae en
  la ruta estable `$PREFIX/nix/etc/termux-flake` (directorio real) y escribe
  `$PREFIX/nix/etc/flake-registry.json` con las entradas `termux` y
  `templates` → `path:$PREFIX/nix/etc/termux-flake` (`templates` hace que
  `nix flake init` sin `-t` use `templates.default`, el proyecto C
  Android/Bionic). Nix 2.36 rechaza un `path:` cuyo componente final es un
  symlink (`path.cc` hace `canonPath` sin resolver el symlink raíz y falla con
  `is a symlink`), por eso la ruta estable es un directorio real, no un
  enlace. `nix.conf` usa ese registro (`flake-registry`), fija
  `system = <arch>-android` y aplica la red conservadora `http2 = false`,
  `http-connections = 2`, timeouts y reintentos.
- `pkg update` descarga y verifica la firma de `termux-flake.tar.gz` junto al
  catálogo, publica el snapshot, conmuta `current` de forma atómica y
  sincroniza `$PREFIX/nix/etc/termux-flake` como **directorio real** con una
  copia del snapshot (swap por rename con recuperación); `current` sigue
  siendo el enlace atómico a `snapshots/<id>`. Los proyectos antiguos con
  `path:` absoluto siguen funcionando mientras el contenido no cambie o tras
  `nix flake update`. El registro se reescribe conservando entradas
  personalizadas del usuario; `ensure_flake_conf` añade `flake-registry`,
  `system`, `http2=false` y `http-connections=2` solo si faltan, con backup
  `.termux-nix.bak`, y nunca pisa un `flake-registry` o `http2` propio.
- Las plantillas nuevas usan `inputs.termux.url = "flake:termux"` (sin ruta
  absoluta) e `inputs.nixpkgs.follows = "termux"`. El flake expone
  `legacyPackages.<system>.bashInteractive = bash` del catálogo para que
  `nix develop` resuelva el shell interactivo Bionic sin registrar `nixpkgs`
  globalmente ni ignorar un input `nixpkgs` explícito del proyecto. El lock
  local con el registro es cómodo y offline; para portabilidad se usa un
  snapshot remoto inmutable con
  `nix flake lock --override-input termux tarball+<url-inmutable>` sin editar
  la plantilla (el `locked` queda con URL remota y narHash, sin rutas del
  dispositivo).
- `termux-nix doctor` / `termux-nix reconcile` diagnostican y reparan de forma
  idempotente y transaccional registro, enlace estable, snapshot `current`,
  `nix.conf`, plantillas antiguas en `$HOME`, `update-alternatives` y enlaces
  de activación; preservan backup de lo modificado, store, perfil y
  generaciones.
- El registro local funciona sin red y se actualiza con el catálogo. Las
  entradas ajenas (`flake-registry` del usuario/sistema) tienen prioridad de
  Nix; el registro global generado no pisa esas capas.

## Verificación en CI (run `49922571997`)

`flake-eval` ejecutó sobre el Nix 2.36 oficial con el store lógico de Termux
y la cache publicada (reescrita con `system = x86_64-android`):

```
PASS: nix flake show                         (1 s)
PASS: nix search termux hello                (0 s; +1 path, 0 .deb)
PASS: nix eval meta.description hello
PASS: nix build termux#hello                 (1 s; mismo store path k6n3wg…)
PASS: build no descarga el .deb; solo +4 paths del cierre
PASS: nix profile add/list/remove/rollback termux#hello (manifest.json)
PASS: nix shell termux#hello --command /bin/true
RESULTADO: FAILS=0
```

En Android (AVD x86_64) `ci/android-smoke.sh` añade la misma prueba de
`nix search` y `nix build termux#hello` contra el bootstrap que incluya el
flake.

## Uso

```bash
nix search termux vim
nix profile add termux#neovim
nix shell termux#python
nix run termux#hello
nix build termux#ripgrep
nix flake show termux
```

Los nombres con `.` se exponen cambiando `.` por `_` (Nix parte el fragmento
del installable por puntos); el nombre APT original queda en `meta.pname` y
`aptName` en `catalog.json`.

## Limitaciones y trabajo pendiente

- M13/M15: el flake incluye `packages.tsv` (aptName, attr, outPath),
  `termuxpkgs/` (contexto `appendContext`/`inputDrvs` y toolchain
  declarativo), `templates.default` (multiarch), `apps`, `devShells.default`
  condicional y `lib.termuxpkgs`. La evaluación se valida en CI (`50139759319`,
  `50154723369`, `50202187634`, `50203978189`) y el flujo publicado completo
  en AVD (`mode=m15` `50198793747`, `50202722848` y `50209211898`, `FAILS=0`):
  C/C++/Autoconf/CMake/Meson/Ninja reales, plantillas `default/cxx/autotools/
  cmake/meson/python`, `nix develop`/`print-dev-env --json`, reutilización de
  store y wrapper Python por symlink (`readlink`). Plantillas
  Rust/Go/Node/Java y Python validadas en `mode=m15` `50229981149` (snapshot
  `01aca19b…`, `termuxpkgsSha256=06b47de1…`, `FAILS=0`; Rust/Cargo, Go,
  Node.js/base64 y Java/OpenJDK 21 y 17 con ejecución real; `npm` SKIP
  honesto); M15/16 KiB en teléfono y aarch64 en AVD siguen pendientes (la
  matriz base M13/m18 del teléfono aarch64 sí se validó el 2026-12-18,
  `FAILS=0`).
- El flake está pensado para **sustituir** desde la binary cache firmada
  (`require-sigs`): si se desactiva la sustitución, el builder del `.drv`
  fachada necesitaría el `.deb` como input source (no está en la cache y el
  flake no ejecuta `fetchurl` en evaluación). Construir el catálogo desde
  cero no es un caso soportado en el dispositivo; se hace en CI.
- Los paquetes propios del overlay (`nix`, `libblake3`, `termux-nix`) no se
  derivan de `packages.json` y aún no están en el flake.
- Publicación transaccional (M13): cada publicación completa genera un
  `snapshot.json` firmado que ata `catalog.tsv(.sig)`, `termux-flake.tar.gz(.sig)`,
  `manifest.json(.sig)` y `nix-cache-info` mediante sha256 y un id
  content-addressed; `pkg update` verifica firma, hashes, arquitectura y
  pertenencia al mismo snapshot antes de activar el enlace `current`. Los
  snapshots históricos (catálogo, flake y firmas direccionados por id) se
  archivan en el Release `catalog-snapshots` con retención de metadatos de 20
  entradas; los NAR se comparten por store path y no se duplican.
- **M16 (2026-12-18)**: flake remoto agregador multiarch validado en CI Linux
  x86_64 con **`remote-flake` `50219656058` (`FAILS=0 SKIPS=0`)**: agregador
  `4ffa70a3…`, snapshots inmutables `88fec2b9…`/`79f753bf…`, coherencia,
  `git+https://github.com/NixOS/templates`, par histórico expuesto
  `ruff 0.17.7` (histórico `b2f77fbf…`) vs `0.17.8`, snapshot firmado +
  índice archivado, actualización independiente aarch64 y auditoría de
  retención en job aparte. Histórico previo: `50210051238` (`e16c22a3…`,
  snapshots `54c13c4d…`/`79f753bf…`, histórico `64c31ff3…`) junto a
  `50198801351`/`50202849360`/`50204027113`. Detalle y límites en
  `docs/REMOTE-FLAKE.md`. Pendientes: retención física real de NAR (B14,
  abierto como infraestructura; sin borrado automático de huérfanos),
  validación del agregador en AVD/teléfono y lockfiles de proyecto contra
  snapshots en dispositivo. El teléfono m18 resolvió flake remoto
  `tarball+https` con `narHash` y jq firmado (matriz base, no M15).

## Subcomandos de flake: cobertura y decisiones para Nix 2.36

`ci/flake-commands.sh FLAKE_DIR` complementa a `ci/flake-eval.sh` (que no se
modifica) y cubre, sin construir paquetes del catálogo ni descargar `.deb`, con
store lógico de Termux y Nix 2.36 oficial:

1. `nix flake metadata --json "path:$FLAKE_DIR"` y `nix flake metadata` con la
   entrada indirecta `termux` del registro local (JSON y salida humana). Se
   validan `url`, `description`, `resolved`, `locked`, `path` y `locks`.
   **Nota de Nix 2.36** (`src/nix/flake.cc:219-235`): el JSON de `metadata`
   expone `locks` (contenido de `flake.lock`, con `root`/`nodes`) y **no** un
   campo top-level `inputs`; `Inputs` solo aparece en la salida humana
   (`src/nix/flake.cc:252-275`). El script comprueba la estructura real y no
   inventa un campo `inputs` en JSON.
2. `nix flake check --no-build "path:$FLAKE_DIR"`: `--no-build` existe en
   Nix 2.36 (`src/nix/flake.cc:327-330`, `build = false`) y evalúa `checks`,
   `packages`, `apps`, `devShells` y `templates` sin lanzar builds. Se mide el
   tiempo y el delta de paths del store: en el catálogo, `checkDerivation`
   fuerza `drvPath` de cada paquete (`src/nix/flake.cc:414-431`), lo que
   materializa los `.drv` perezosos (`builtins.toFile`) pero **no** sustituye
   ni construye salidas y no debe descargar `.deb`; el script acota el delta y
   falla si aparece un `.deb`. Además crea un flake trivial local con
   `checks.<system>.trivial` (como `ci/android-full.sh:713-725`) y verifica
   `--no-build` y el build real del check trivial con `--print-out-paths`.
3. Fixture de proyecto con inputs `path:`, `git+file://` (repo git local con
   commits) y `tarball+file://` (`.tar.gz` local con `flake.nix`): `nix flake
   lock` crea `flake.lock`, se comprueba `narHash` (`sha256-…`), `rev` de 40
   hex y URLs `file://`; un segundo `lock` y un `eval --offline` no cambian el
   lock. Se prueba `nix flake update <input>`, `nix flake lock
   --update-input <input>` (alias deprecado que en 2.36 avisa pero funciona,
   `src/libcmd/installables.cc:105-127`) y `nix flake update` de todos al
   cambiar path/git/tarball; el lock y la evaluación (`value` y `textPath`
   con `builtins.toFile`) cambian solo tras actualizar.
4. Pin por `rev`/`narHash`: con el lock existente y `--offline` (flag global
   de Nix 2.36, `src/nix/main.cc:133-140`), avanzar el repo git del input no
   altera la evaluación: el `outPath` de `textPath` se reproduce sin red.
   También se ejecuta `nix flake metadata --json --offline` sobre el fixture
   con `flake.lock` y se validan `locks.nodes`: `narHash` de los tres inputs y
   la `rev` vigente de `gitdep`.
5. `nix flake archive --json --to file://$tmp/store` sobre el fixture (espera
   `path` raíz e `inputs.<nombre>.path` y narinfos en el destino, delta acotado
   de store, sin `.deb`) y sobre el flake del catálogo (sin inputs solo copia
   la fuente del flake: un path de store; el script verifica `inputs` vacío si
   no hay `flake.lock` y acota el delta).
6. `nix flake init -t "path:$FLAKE_DIR#default"` en un directorio temporal y
   `nix flake new -t "path:$FLAKE_DIR#default" DIR`: ambos copian todos los
   ficheros de `templates/default` byte a byte (en particular `flake.nix`). La plantilla publicada no se
   modifica; el script comprueba estáticamente que no contiene rutas del host
   (`/home`, `/root`, `/tmp`, `/Users`, `$TMPDIR`/`$RUNNER_TEMP`, ruta del
   repo), `glibc` ni `.deb`. Para evaluar el proyecto generado sin red en CI,
   se fijan los inputs locales con
   `--override-input termux "path:$FLAKE_DIR"` y
   `--override-input termuxpkgs "path:$FLAKE_DIR/termuxpkgs"` (el template
   apunta a la ruta de dispositivo `/data/data/com.termux/...` y a
   `path:../..`); `--override-input` implica no escribir `flake.lock`. Se
   valida `nix eval --offline --apply builtins.attrNames` sobre
   `packages.x86_64-android` y `nix flake show --offline --all-systems
   --no-write-lock-file`.
7. Flake del catálogo sin inputs: si no hay `flake.lock`, el script copia
   `flake.nix` a un temporal y ejecuta `nix flake update --offline`. En Nix
   2.36 no hay entradas que actualizar, así que el comando debe terminar 0;
   si creara un `flake.lock`, el script exige que su nodo raíz tenga `inputs`
   vacío. El comportamiento observado se registra en el log de CI (no se
   afirma sin ejecución).

`ci/flake-remote.sh` prueba el flujo remoto/multiarch con un flake fixture
que combina dos inputs locales en un solo flake:

- `x86dep` (`git+file://` con commit local) expone
  `packages."x86_64-android".fixture` y `armdep` (`tarball+file://` local con
  `flake.nix`) expone `packages."aarch64-android".fixture`; el flake combinado
  reexporta ambos bajo `packages.<system>` y se evalúa en un runner x86_64
  con `system = <arch>-android`, sin `builtins.currentSystem`, sin construir
  ni sustituir paquetes y sin depender de paquetes GNU/Linux del host.
- Se ejecutan `nix flake lock`, `nix flake show --all-systems --json`,
  `nix flake metadata --json`, `nix eval --offline` de ambos sistemas,
  `nix flake update <input>`/`nix flake update` y la reproducción del
  `outPath` pinneado por `rev`/`narHash` tras avanzar el repo git (y el
  tarball antes de actualizar su lock).
- Input `github:` opcional (por defecto `github:NixOS/templates`, sobrescribible
  con `FLAKE_REMOTE_GITHUB_REPO`): si `nix flake lock` resuelve, se exige
  `rev`/`narHash` en el lock; si falla por red o timeout se emite `SKIP`
  honesto con motivo, nunca `FAIL` falso. Si falla por otro error de Nix, es
  `FAIL`. No publica releases ni usa secretos.

Ambos scripts se validan localmente con `bash -n` y tests estáticos en
`tests/test_flake_commands.py`; su ejecución real en CI con Nix 2.36 quedó
registrada en `flake-eval` runs `50139759319` y `50154723369` (x86_64 y
aarch64, `FAILS=0`; ver "Estado" al final).

## Flake remoto multiarch oficial

El flake publicado por arquitectura (`cache/<arch>/termux-flake.tar.gz`)
expone un solo `system` (`<arch>-android`). Para consumir ambas arquitecturas
desde una referencia remota (`github:`, `git+https:`, tarball HTTP o snapshot)
sin duplicar store paths, la forma oficial es un flake **agregador** pequeño
que solo reexporta las salidas de los flakes por arquitectura:

```nix
{
  description = "Nix for Termux: catálogo multiarch (x86_64-android + aarch64-android)";
  inputs = {
    # Referencias inmutables: snapshot firmado por id (tarball+https con
    # narHash en flake.lock) o git/github pinneado por rev+narHash.
    x86_64.url = "tarball+https://.../cache/x86_64/flake-<sid>x86.tar.gz";
    aarch64.url = "tarball+https://.../cache/aarch64/flake-<sid>arm.tar.gz";
  };
  outputs = { self, x86_64, aarch64 }: {
    packages = {
      "x86_64-android" = x86_64.packages."x86_64-android";
      "aarch64-android" = aarch64.packages."aarch64-android";
    };
    legacyPackages = {
      "x86_64-android" = x86_64.legacyPackages."x86_64-android";
      "aarch64-android" = aarch64.legacyPackages."aarch64-android";
    };
    apps = {
      "x86_64-android" = x86_64.apps."x86_64-android";
      "aarch64-android" = aarch64.apps."aarch64-android";
    };
    checks = {
      "x86_64-android" = x86_64.checks."x86_64-android";
      "aarch64-android" = aarch64.checks."aarch64-android";
    };
    templates = x86_64.templates;
    lib = { termuxpkgs = x86_64.lib.termuxpkgs; };
  };
}
```

Reglas de diseño:

- Los nombres de sistema son explícitos (`x86_64-android`, `aarch64-android`);
  nunca `builtins.currentSystem` (en el runner sería un `*-linux` del host) ni
  `nixpkgs`/glibc.
- El agregador no construye ni evalúa derivaciones al despachar: cada
  `packages.<system>` es el attrset del flake de su arquitectura, con el mismo
  `outPath`/`drvPath` publicado y firmado en su cache. En un runner x86_64 se
  puede evaluar y mostrar `--all-systems` sin tener toolchain aarch64; solo se
  sustituye desde la cache de la arquitectura objetivo cuando se construye en
  el dispositivo/CI correspondiente.
- Un `flake.lock` de proyecto contra el agregador fija cada input por `rev`
  (git/github) y/o `narHash` (tarball/path); el propio agregador debe
  publicarse con su `flake.lock` o generarse con URLs de snapshot inmutables
  para que un `nix flake lock` sea reproducible. `nix flake metadata --json`
  (que expone `locks`) y `nix flake archive` son la base para inspeccionar y
  transportar el cierre de fuentes sin red.
- La plantilla (`templates/default`) puede compartirse del flake x86_64 (es
  independiente de la arquitectura), pero sus instrucciones deben usar
  inputs fijables por `flake.lock`/snapshot y documentar el override local de
  CI; no debe incrustar rutas del host ni `glibc`.

## Snapshots inmutables, reproducción y retención

Requisitos para que un lockfile de proyecto sea reproducible:

1. **Inmutabilidad**: el tarball del flake de cada arquitectura se publica con
   nombre direccionado por snapshot (`flake-<arch>-<sid>.tar.gz` y su `.sig`,
   ya archivados en `catalog-snapshots` por `scripts/publish-cache.sh:648-658`)
   y nunca se sobrescribe con contenido distinto. El `snapshot.json` firmado
   ata `catalog.tsv`, `manifest.json` y `termux-flake.tar.gz` por sha256 y
   tamaño (`scripts/publish-cache.sh:520-560`); el `flake.lock` de un proyecto
   añade `narHash`/`rev` del input, de modo que si el artefacto cambia Nix
   falla con `NAR hash mismatch` en lugar de evaluar otra cosa.
2. **Artefactos retenidos**: un lockfile fija el `outPath` (evaluación
   reproducible mientras exista el flake), pero **realizar** ese `outPath` en
   un dispositivo nuevo requiere que sigan disponibles los `narinfo` (en
   Pages/índice) y los NAR referenciados (assets de Releases), además de las
   firmas/`trusted-public-keys`. Un snapshot solo es reproducible si sus
   artefactos referenciados (metadatos, flake, narinfos y NAR de los store
   paths que promete) siguen disponibles.
3. **Retención declarada, no infinita**: `publish-cache.sh` mantiene los
   últimos 20 snapshots por arquitectura en el índice histórico
   `snapshots-<arch>.json` y borra los assets de los retirados
   (`scripts/publish-cache.sh:666-697`); los NAR se comparten por store path
   (no se duplican ni se borran por snapshot). No se debe prometer
   conservación indefinida sin capacidad: la política es una ventana finita
   (20 snapshots de metadatos/flake por arquitectura) más la retención de los
   assets de NAR del Release, que debe auditarse/declararse aparte. Si un
   snapshot sale de la ventana o se poda un NAR, su lockfile seguirá
   evaluando el mismo `outPath` pero la sustitución puede fallar; el cliente
   debe tratar ese fallo como artefacto no retenido, no como corrupción.
4. **Falta coordinar con el frente de publicación** (sin tocar
   `scripts/publish-cache.sh` en este frente):
   - publicar un manifiesto/flake agregador multiarch por snapshot (o por
     commit reproducible) con los ids de snapshot de ambas arquitecturas y su
     `sha256`/`narHash` de flake, firmado y archivado junto a los snapshots;
   - exponer URLs inmutables por snapshot para el flake de cada arquitectura
     (los assets `flake-<arch>-<sid>.tar.gz` ya existen en el Release; falta
     un índice/URL estable que el flake remoto pueda referenciar sin
     depender del `current` mutable de Pages);
   - registrar en `snapshot.json` (o manifiesto asociado) el `narHash` del
     flake ya extraído si se quiere que el lockfile se pueda construir sin
     descargar/recalcular, y declarar la retención explícita de NAR/narinfos
     junto a la ventana de 20 snapshots;
   - documentar la política de poda de assets de NAR para que "snapshot
     retenido" implique un conjunto verificable de store paths disponibles.

## Estado

- **Ejecutado en CI** (`flake-eval` runs `50139759319` y `50154723369`,
  x86_64 y aarch64, `FAILS=0`): `ci/flake-commands.sh` (metadata, check
  `--no-build` del catálogo + check trivial con build, lock/update con
  `path:`/`git+file://`/`tarball+file://`, pin por rev/`narHash`, archive
  `--to file://`, init/new y evaluación offline de la plantilla, update sin
  inputs) y `ci/flake-remote.sh` (fixture multiarch x86_64-android/
  aarch64-android, show `--all-systems`, lock/eval/update/pin, input
  `github:NixOS/templates`).
- El check `github:` es opcional y honesto: un fallo de red o `HTTP error
  403`/`API rate limit exceeded` se reporta como `SKIP` (no `FAIL`); desde
  `a52e715` está cubierto por test. En `50154723369` resolvió con `rev` y
  `narHash` en ambas arquitecturas.
- **Pendiente**: retención física real de NAR (B14, abierto como
  infraestructura: no hay GC/borrado automático de NAR huérfanos) y
  validación del agregador en AVD/teléfono. El agregador remoto multiarch,
  los snapshots inmutables por `sid`, los pins, la retención/auditoría y la
  recuperación histórica están validados en CI Linux x86_64 (`remote-flake`
  `50219656058`, `FAILS=0 SKIPS=0`, agregador `4ffa70a3…`, snapshots
  `88fec2b9…`/`79f753bf…`, `ruff 0.17.7`/`0.17.8`; diseño y límites en
  `docs/REMOTE-FLAKE.md`). La evaluación en runner Linux no es ejecución
  Android (Bionic/SELinux/seccomp).
