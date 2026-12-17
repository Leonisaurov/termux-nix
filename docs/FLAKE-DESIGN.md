# Flake del catálogo (`termux`)

Estado: implementado en M12; validación funcional en CI (`flake-eval`).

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
  `$PREFIX/nix/etc/termux-flake` y escribe
  `$PREFIX/nix/etc/flake-registry.json` con la entrada `termux` →
  `path:$PREFIX/nix/etc/termux-flake`; `nix.conf` usa ese registro
  (`flake-registry`) y fija `system = <arch>-android`.
- `pkg update` descarga y verifica la firma de `termux-flake.tar.gz` junto al
  catálogo, sustituye el flake local, escribe el registro y añade
  `flake-registry`/`system` a `nix.conf` (con backup `.termux-nix.bak`) si
  faltan en prefijos antiguos.
- El registro local funciona sin red y se actualiza con el catálogo.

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

- M13/M15: el flake incluye `packages.tsv` (aptName, attr, outPath) para que
  `pkg` sepa qué paquetes tienen procedencia de flake, la biblioteca
  `termuxpkgs/` (copiada por `gen-flake.py`), `templates.default`, `apps`
  para paquetes con `meta.mainProgram`, `devShells.default` cuando el catálogo
  expone el toolchain completo, y `lib.termuxpkgs`. El stdenv/mkDerivation
  nativo se valida por evaluación en `flake-eval`; el build real en AVD y la
  exposición de apps/devShells completos siguen en progreso (M15).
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
- Queda pendiente un flake remoto único que combine `x86_64-android` y
  `aarch64-android` bajo referencias `github:`/tarball, y lockfiles de
  proyecto contra snapshots concretos (base ya disponible: ids de snapshot).
