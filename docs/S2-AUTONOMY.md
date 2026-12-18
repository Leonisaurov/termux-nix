# S2-AUTONOMY.md — paquetes autónomos desde el store

Estado vigente (2026-12-18, corte final): **`s2-ripgrep` es `verified-s2`
solo en x86_64 4 KiB**, con binding completo y verificado:
`outPath 5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
`narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
`recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, hashes de
scripts y `hostTools.patchelf` 0.19.3 (`artifactSha256 38861b17…1667`,
`binarySha256 3acab15a…ed56`). Evidencia: `s2-package` `50218401752` (dos
builds independientes con sustitución deshabilitada), P1 publicado
`50220527508` (`FAILS=0`: `termux#s2-ripgrep` del flake publicado, eval/build,
`rg` real en `env -i`, referencias/cierre sin `.deb`, firma `nix store verify
--sigs-needed 1`, perfil alterno/rollback/remove, GC con root,
`$PREFIX`/store original intactos; además `termux#s2-zlib` instalado en
perfil alterno gen2), y re-ejecución `s2-package` `50222568419` success
(`autonomy=verified-s2`, `bindingMatches=true`, `bindingMismatches=[]`,
publicado en cache S2: x86_64 4509 narinfos, aarch64 4775). Snapshot x86_64
`01aca19b…` ya expone `verified-s2`. Revisión crítica modo B: APROBAR CON
CONDICIONES; `tests/test_s2_packages.py` actualizado.
`s2-zlib` es también `verified-s2` vigente solo en x86_64 4 KiB desde el
2026-12-18: binding `outPath i1wq6hq6…-termux-s2-zlib-1.4-x86_64`, `narHash
sha256:0fgf8m0gcxmphjy35013ydr75q0p362by308h4d6fd9rl3nx5bi2`, `recipeHash
83c85d74…`, `transformHash 23f1f0de…`, scripts y patchelf 0.19.3
(`38861b17…`/`3acab15a…`); evidencia: build reproducible `50222568419` y P1
funcional publicado **`50240735426` success `FAILS=0`** (eval/build de
`termux#s2-zlib`, test C roundtrip real en `env -i` contra el output
publicado, refs/cierre con origen S1 y sin `.deb`, firma `nix store verify
--sigs-needed 1`, perfil alt/rollback/remove, GC con root y re-ejecución;
log en `docs/evidence/m19/s2-p1-zlib-50240735426.log`), y re-ejecución
`s2-package` `50242401836` success (`autonomy=verified-s2`,
`bindingMatches=true`, `bindingMismatches=[]` en x86_64; aarch64
`static:autonomous`). Histórico: en el P1
`50197791076` (sin patchelf fijado) clasificó `path-adaptable` y el run
`s2-package` `50217416621` falló solo por exigir `path-adaptable` cuando el
adaptado actual clasifica `autonomous` (`lib/libz.so.1.4: elf-dynamic-bionic`);
antes de `50240735426` estaba `verified: false`/`static:autonomous`. Sin
validar en aarch64 ni 16 KiB.
Código y tests: `scripts/classify-autonomy.py`, `scripts/gen-flake.py`,
`ci/s2-classify.sh`, `scripts/s2-adapt.py`, `ci/s2-canaries.sh`,
`ci/android-s2.sh`, `scripts/s2-package.py`, `scripts/s2-build.py`,
`scripts/s2-verify.py`, `.github/workflows/s2-package.yml`,
`s2/packages.json`, `tests/test_classify_autonomy.py`,
`tests/test_s2_adapt.py`, `tests/test_gen_flake.py`,
`tests/test_s2_packages.py`.

Histórico de canarios/P1 (no confundir con el estado vigente):
`ci/s2-canaries.sh` en CI (`flake-eval` run `50139759319`, x86_64 y aarch64)
clasificó 13 canarios reales desde la cache firmada: 0 `autonomous`,
2 `path-adaptable` (`ripgrep`, `zlib`), 6 `rebuild-required`, 5 `special`,
0 `wrapper`; sin `verified-s2`. `ci/android-s2.sh` en AVD x86_64 `mode=s2`
run `50154588355` (commit `abb08f7`, `FAILS=0`, P1 parcial inicial) y run
`50197791076` (x86_64 4 KiB, `FAILS=0`, P1 completo histórico con
`s2-ripgrep` `autonomous` y `s2-zlib` `path-adaptable`; su `verified-s2` fue
invalidado por binding al fijar patchelf 0.19.3 y al cambiar receta/scripts/
herramienta). Esa evidencia histórica no se traslada a artefactos nuevos sin
repetir build reproducible + P1.

## Objetivo

M14 pide una estrategia general para paquetes **autónomos S2**: un store path
que funcione sin depender del `$PREFIX` global ni del cierre de la generación
activa. Debe permitir, como mínimo:

- varias versiones del mismo paquete coexistiendo;
- entornos temporales/aislados que no tocan `$PREFIX`;
- aislamiento razonable de dependencias por paquete;
- conservar store inmutable, hashes, cierres, perfiles, rollback y GC de Nix.

La conversión S1 (ADR-0007) sigue siendo la base del sistema: el prefijo
fusionado no se sustituye en bloque. S2 es una mejora selectiva y declarada
por paquete.

## Taxonomía de clases

Nombres estables emitidos por el clasificador y por el futuro catálogo:

| Clase | Significado | Ejemplos estáticos |
| --- | --- | --- |
| `autonomous` | Ya funciona aislado del prefijo global. | ELF estático; ELF dinámico con `NEEDED` solo de Bionic permitido; `RUNPATH` solo `$ORIGIN/...` o store; script con `#!/system/bin/sh` sin rutas del prefijo; raíz vacía. |
| `path-adaptable` | Compatible con adaptación de rutas en empaquetado, sin recompilar. | ELF con `RUNPATH`/`RPATH` apuntando a `$PREFIX/lib` (reescribible a `$ORIGIN/../lib` o a `lib/` del cierre); shebang `#!$PREFIX/bin/...` reescribible a store; datos de texto bajo `share/` con `$PREFIX`. |
| `wrapper` | Necesita wrapper de entorno reproducible, sin recompilar. | `#!/usr/bin/env ...`; scripts que exportan `LD_LIBRARY_PATH`, `LIBRARY_PATH`, `PYTHONPATH`, `PERL5LIB`, etc. con `$PREFIX`; configuración bajo `etc/` con `$PREFIX`. |
| `rebuild-required` | No se puede demostrar autonomía sin recompilar o revisión manual. | `$PREFIX` embebido en el ELF fuera de `RUNPATH`/`RPATH`; `DT_NEEDED` fuera de Bionic sin `RUNPATH`; `RUNPATH` externo (`/usr/lib`, `/home/build/...`); `PT_INTERP` glibc/prefijo; ELF truncado o inválido; binario no-ELF con `$PREFIX` embebido. |
| `special` | Requiere decisión/entorno especial de Android o del sistema. | setuid/setgid; daemons (`etc/service/`, `etc/init.d/`, `var/service/`); `su`/`sudo`/`run-as`; `bin/su`; `DT_NEEDED` de framework Android (`libgui.so`, `libbinder.so`, ...); `PT_INTERP` de sistema no estándar. |

Cada raíz produce **múltiples hallazgos** (`findings`) con evidencia
(`file`, `type`, `detail`). La clase principal se calcula con una regla de
precedencia determinista:

```
special > rebuild-required > wrapper > path-adaptable > autonomous
```

- `class` = clase de mayor severidad entre todos los `findings`.
- Sin hallazgos ⇒ `autonomous` (fail-closed: cualquier duda produce un
  hallazgo no-autónomo).
- `reasons` enumera los hallazgos ordenados por precedencia; el JSON ordena
  `findings` por `(file, type, class, detail)` y las raíces de `--scan-dir`
  por nombre: la salida es determinista.

### Reglas de detección del analizador

`scripts/classify-autonomy.py` es Python 3 stdlib, offline y puro análisis
estático: **no ejecuta nada dentro del payload** y no invoca `readelf`,
`ldd`, `patchelf` ni builds.

- **ELF**: parser propio ELF32/ELF64, little/big endian; lee `PT_INTERP`,
  `PT_DYNAMIC`, `DT_NEEDED`, `DT_RPATH`, `DT_RUNPATH`, `DT_SONAME`, `e_type`
  (EXEC/DYN/PIE/REL) y `e_machine`. Si está truncado, es inválido o no se
  puede resolver su string table ⇒ `rebuild-required` (nunca excepción).
- **Bionic permitido** (`DT_NEEDED` sonames): `libc.so`, `libm.so`,
  `libdl.so`, `liblog.so`, `libandroid.so`. Cualquier otro soname es
  dependencia de paquete.
- **Store lógico validado**: la única raíz de store aceptada por defecto es
  `$PREFIX/nix/store` (o la indicada explícitamente con `--store-dir`);
  `/nix/store/...` **no** es el store de Termux y se trata como colgante
  (`rebuild-required`) salvo que el store configurado sea realmente
  `/nix/store` (`--store-dir /nix/store`). Aplica a `RUNPATH`/`RPATH`,
  shebangs, `PT_INTERP`, symlinks, texto/scripts y cadenas embebidas ELF.
- **`RUNPATH`/`RPATH`**: entradas `$ORIGIN/...` o store paths configurados
  permitidas; `$PREFIX/...` mutable es `path-adaptable`; `/nix/store/...`
  no configurado o cualquier otra ruta externa es `rebuild-required`.
- **Prefijo embebido en ELF**: las apariciones de `$PREFIX` dentro de las
  cadenas de `DT_RPATH`/`DT_RUNPATH` no se cuentan como embebidas (ya se
  clasifican como RUNPATH). Las referencias `$PREFIX/nix/store/...` son
  referencias Nix válidas; `/nix/store/...` colgante embebido ⇒
  `rebuild-required` (`elf-dangling-store`). El resto de apariciones de
  `$PREFIX` en el binario ⇒ `rebuild-required` (`elf-embedded-prefix`).
- **Shebangs**: `#!/usr/bin/env` ⇒ `wrapper`; `#!$PREFIX/...` o
  `#!/bin/...`/`#!/usr/...` (no existen en Android) ⇒ `path-adaptable` para
  prefijo y `wrapper` para absolutos de sistema; `#!/system/bin/...` o store
  path configurado ⇒ `autonomous`; `#!/nix/store/...` no configurado ⇒
  `rebuild-required` (`shebang-dangling-store`).
- **Scripts y texto**: se leen como texto si no contienen NUL. Una variable
  de entorno de resolución (`PATH`, `LD_LIBRARY_PATH`, `LIBRARY_PATH`,
  `PERL5LIB`, `PYTHONPATH`, `RUBYLIB`, `CLASSPATH`, `PKG_CONFIG_PATH`, ...)
  con `$PREFIX` ⇒ `wrapper`; script con `$PREFIX` literal ⇒ `path-adaptable`;
  texto bajo `etc/` con `$PREFIX` ⇒ `wrapper` (`config-prefix`); otro texto
  con `$PREFIX` ⇒ `path-adaptable`. Texto/script con `/nix/store/...` no
  configurado ⇒ `rebuild-required` (`text|script|config-dangling-store`).
  Comandos privilegiados ⇒ `special`.
- **Binario no-ELF con `$PREFIX`** ⇒ `rebuild-required` (`binary-prefix`).
- **Symlinks** (fail-closed, sin ejecutar ni seguir bucles): relativo interno
  válido (destino existente dentro de la raíz) es normal y no produce
  hallazgo; relativo que escapa de la raíz ⇒ `rebuild-required`
  (`symlink-escapes-root`), relativo colgante ⇒ `rebuild-required`
  (`symlink-dangling`) y ciclo ⇒ `rebuild-required` (`symlink-cycle`);
  absoluto a `$PREFIX/nix/store/...` (o store configurado) existente y a
  `/system/...` ⇒ permitido (`autonomous`,
  `symlink-store`/`symlink-system`); absoluto a `/nix/store/...` no
  configurado ⇒ `rebuild-required` (`symlink-dangling`, fail-closed sin
  depender de si el host tiene `/nix/store`); absoluto al prefijo mutable ⇒
  `path-adaptable` (`symlink-prefix`, reescribible a store o cierre);
  absoluto fuera de store/prefijo/sistema ⇒ `rebuild-required`
  (`symlink-external`).
- **Metadatos**: `nix-support/termux-meta` aporta `pname` (si no se pasa
  `--pname`); `nix-support/termux-deps` se reporta en `meta.declared_deps` y
  sus store paths no se tratan como fuga de prefijo; `nix-support/termux-s2`
  (metadatos deterministas del adaptador: origen/clase/transformaciones) no
  es payload ejecutable y se ignora al clasificar (no cuenta como fuga de
  `$PREFIX`). `nix-support/control/` (scripts dpkg) se ignora para runtime S2:
  pertenece a la capa de activación S1.
- **Especiales**: bits setuid/setgid, daemons, `bin/su`/`bin/sudo`,
  `su`/`sudo`/`run-as` en texto/script, `DT_NEEDED` de framework Android y
  `PT_INTERP` de sistema no estándar.

CLI:

```bash
scripts/classify-autonomy.py --root STORE_PATH [--prefix PREFIX] \
    [--store-dir STORE_DIR] [--pname NOMBRE] [--out FILE] [--json]
scripts/classify-autonomy.py --scan-dir STORE [--store-dir STORE_DIR] \
    [--out FILE]
scripts/classify-autonomy.py --catalog-tsv catalog.tsv \
    --store-dir STORE_DIR [--arch x86_64|aarch64] [--prefix PREFIX] \
    [--out FILE] [--json]
```

- Salida: JSON determinista en stdout y archivo `--out` si se indica; resumen
  humano en stderr (se omite con `--json`).
- Códigos: `0` correcto; `2` error de uso/IO (raíz inexistente, `--pname`
  con varias raíces, sin raíces, `--out` no escribible).
- **Modo catálogo** (`--catalog-tsv` + `--store-dir`, insumo para AVD/CI):
  lee `catalog.tsv` de 3 columnas (nombre, versión, store path lógico) y busca
  cada path como `STORE_DIR/<basename>` en un store ya extraído (sin ejecutar
  el payload). Clasifica cada raíz con la misma lógica y prefijo (`--prefix`,
  por defecto el de Termux), filtra por sufijo de arquitectura si se pasa
  `--arch` (`-x86_64`/`-aarch64`; `-all` siempre pasa), y escribe un JSON
  determinista compatible con `gen-flake.py --autonomy-json`:

  ```json
  {
    "schema": 1,
    "mode": "catalog",
    "arch": "x86_64",
    "prefix": "/data/data/com.termux/files/usr",
    "packages": {
      "hello": {"class": "autonomous", "storePath": "/.../<hash>-termux-hello-..."}
    },
    "omitted": {"pkg": "store path ausente en --store-dir"},
    "summary": {"catalog": 1, "classified": 1, "omitted": 0, "by_class": {}}
  }
  ```

  Lo ausente en el store, de otra arquitectura, inválido o cuyo clasificador
  lance excepción se **omite** y anota en `omitted` con el motivo (fail-closed:
  nunca se marca `autonomous` por error). Claves ordenadas por nombre.
- Importable como módulo: `parse_elf`, `classify_root`, `classify_roots`,
  `load_catalog_tsv`, `generate_catalog_autonomy`, helpers de prefijo,
  constantes de clases y precedencia.

## Técnicas por clase

### `path-adaptable`: reescritura de rutas en empaquetado

- **ELF — RUNPATH/RPATH con patchelf**: sustituir `$PREFIX/lib` por el `lib/`
  del cierre (store paths absolutos) o por `$ORIGIN/../lib` cuando las
  dependencias se coloquen en el mismo output. Preferir `RUNPATH` (comporta-
  miento por defecto de `patchelf --set-rpath`); usar `RPATH`
  (`--force-rpath`) solo si se necesita herencia transitiva. `DT_RUNPATH` solo
  aplica a los `DT_NEEDED` directos: cada ELF del cierre debe resolver sus
  propias dependencias o compartir un `$ORIGIN` bien definido.
- **Shebangs**: reescribir `#!$PREFIX/bin/x` al intérprete del store o a un
  wrapper corto. Cuidar `BINPRM_BUF_SIZE` (límite clásico ~255 bytes; el
  kernel de DroidLoom aceptó 4003 pero no es garantía para teléfonos):
  store dir de 41 chars + nombre puede acercarse al límite; para nombres
  largos usar wrapper en `bin/` con shebang corto `#!/system/bin/sh`.
- **Texto y datos**: sustituir `$PREFIX/...` por el store path cuando el
  mapeo sea inequívoco (`share/`, pkg-config `.pc`, `.cmake`), dejando fuera
  del store lo mutable (`etc/`, `var/`, certificados, estado).
- **Intérpretes ELF**: `PT_INTERP` debe seguir siendo
  `/system/bin/linker64` (o `/system/bin/linker`): no se cambia a un linker
  del store. Un ELF con `PT_INTERP` glibc/musl o bajo `$PREFIX` no es
  `path-adaptable`, es `rebuild-required`.

### `wrapper`: entorno reproducible sin recompilar

- Wrapper generado en el propio store (o en un paquete de wrapper) que fija
  `PATH`, `HOME`/`XDG_*` si aplica y las variables de ecosistema
  (`PYTHONPATH`, `PERL5LIB`, `LIBRARY_PATH`, `PKG_CONFIG_PATH`, `GEM_HOME`,
  ...) a store paths del cierre, y llama al binario real con
  `exec "$@"`.
- Para ELF evitar depender de `LD_LIBRARY_PATH` (el linker Bionic de Android
  tiene reglas propias y namespaces de linker): preferir `RUNPATH` explícito
  por ELF. El wrapper es para scripts/ecosistemas interpretados y para
  configuración que el programa lee en runtime.
- Wrapper determinista: sin timestamps, sin rutas del host, sin escribir en
  el store; el estado mutable se redirige a `$HOME`/`XDG_*`/directorio
  temporal fuera del store.
- `#!/usr/bin/env`: no existe `/usr/bin/env` en Android; el wrapper o el
  shebang reescrito debe usar `/system/bin/sh` o intérprete del store.

### `rebuild-required`: cuándo no hay atajo

- `$PREFIX` embebido en `.rodata`/strings del binario (rutas de configuración,
  `dlopen`, plugins, datos) ⇒ hay que recompilar con el prefijo/cierres
  correctos (S3 o parche de fuente).
- `dt_needed` no-Bionic sin `RUNPATH`/`RPATH`, o `RUNPATH` con rutas de build
  (`/home/...`, `/build/...`) ⇒ no se inventa un cierre: se recompila.
- `dlopen`/plugins con rutas fijas en binario no detectables solo por
  cadenas: el análisis estático marca `$PREFIX` embebido si existe; un plugin
  cargado con ruta construida en runtime queda como riesgo de clasificación
  (ver riesgos) y no se promete `autonomous`.

### `special`: Android/sistema

- setuid/setgid no funciona igual en app data sin privilegios; daemons
  requieren `termux-services`/init propio; `su`/`sudo`/`run-as` dependen del
  dispositivo; bibliotecas de framework Android no son API estable para
  Termux. Estos paquetes quedan fuera de S2 automático y se documentan.

### Almacenamiento y estado mutable

El store es inmutable: `etc/`, `var/`, cachés, certificados, terminfo
generado, bases de datos y plugins de usuario **no** se escriben dentro del
store path. S2 separa:

- payload inmutable en el store;
- configuración mutable y estado en `$HOME`, `$XDG_CONFIG_HOME`,
  `$XDG_DATA_HOME` o un directorio de estado gestionado por la activación;
- conffiles 3 vías y scripts de mantenimiento siguen en la capa S1/activación
  (`docs/ACTIVATION-DESIGN.md`), no en el store inmutable.

## Fases de conversión y clasificación en CI

1. **Fase 0 — clasificación offline (esta entrega).** `ci/s2-classify.sh`
   sobre store paths extraídos o un directorio store. Sin builds, sin red,
   sin ejecutar payload. Emite JSON determinista para publicar como artefacto
   de CI y comparar entre revisiones.
2. **Fase 1 — canarios representativos.** No convertir todo el catálogo.
   Seleccionar un lote pequeño y diverso:
   - estático/simple: `hello`, `ripgrep`;
   - librerías y RUNPATH: `libiconv`, `zlib`, `openssl`;
   - scripts/intérpretes: `bash`, `coreutils`, `python`, `perl` (wrapper);
   - datos/config: `ncurses`/terminfo, `git` (plantillas/config), `ca-certificates`;
   - capa S1 explícita: `termux-tools`, `termux-exec`, paquetes con
     `postinst`/alternatives.
3. **Fase 2 — adaptación empaquetada y verificación en CI.** Solo
   `path-adaptable` y `wrapper` se adaptan (patchelf, shebang, wrappers,
   datos) en derivaciones de prueba; se ejecutan las pruebas P1 en el AVD
   Android (`ci/android-smoke.sh` o job futuro) y se guardan logs/artefactos.
   Un paquete que falle vuelve a `rebuild-required` o S1; no se lo declara
   autónomo por clasificación estática sola.
4. **Fase 3 — declaración honesta del estado (`meta.autonomy`).**
   Implementado en `scripts/gen-flake.py`: cada paquete expuesto en
   `catalog.json` lleva `meta.autonomy` (y el `flake.nix` lo conserva con
   fallback explícito `p.meta.autonomy or "unclassified"`) con estados
   diferenciados:
   - `unclassified` (por defecto; no promete nada; es lo que sale cuando se
     invoca `gen-flake.py` sin `--autonomy-json`, como hace
     `scripts/publish-cache.sh`);
   - `static:<clase>` (resultado del clasificador offline, sin ejecución);
   - `verified-s2` (solo tras pasar P1 en CI/dispositivo, con run y fecha de
     evidencia; `gen-flake.py` solo lo acepta si `verified` es `true` **y**
     trae `evidence`/`run` no vacío).
   Esquema de `--autonomy-json FILE` (el que emite el modo catálogo del
   clasificador):

   ```json
   {"packages": {
     "hello": {"class": "autonomous", "storePath": "/.../nix/store/...",
               "verified": false}
   }}
   ```

   o forma abreviada `{"packages": {"hello": "static:autonomous"}}` (también
   se admite el mapa de paquetes en la raíz sin la clave `packages`).
   Reglas fail-closed del generador:
   - JSON inválido o estructura incorrecta ⇒ error claro y código ≠ 0;
   - clase desconocida en una entrada ⇒ se ignora ⇒ `unclassified` y se anota
     en `report["autonomy"]["ignored"]`;
   - `storePath` presente distinto del `outPath` reconstruido del paquete ⇒
     no se aplica ⇒ `unclassified` y se anota en `ignored`;
   - `verified: true` sin `evidence`/`run` ⇒ degrada a `static:<clase>` y se
     anota en `ignored`; nunca se deduce `verified-s2` de la clase estática.

   El informe (`--report`, y el resumen por stdout) añade la clave
   `autonomy` (`verified`, `static`, `unclassified`, `ignored`) sin alterar
   las claves existentes ni el formato de `catalog.tsv`/`packages.tsv`.

   El flake no debe presentar `static:autonomous` como garantía de runtime:
   `nix search` puede mostrarlo informativo, pero la promesa de aislamiento
   es `verified-s2`. Si el clasificador falla o hay duda, se queda
   `unclassified`/`rebuild-required` (fail-closed). Para el catálogo S2
   (`scripts/s2-package.py`) la allowlist vigente de `verified-s2` es solo
   `autonomous`; `path-adaptable`/`wrapper` quedan como `static:<clase>`
   hasta decisión explícita. No se deriva de `rebuild-required`/`special` ni
   de la clasificación estática sola. Declaración efectiva implementada: la
   receta exige `binding` al artefacto exacto (outPath, NarHash, arch,
   versión, recipeHash, transformHash, scripts y tools, incluido
   `binarySha256`) además de evidencia/run/review; cualquier cambio en esos
   campos o en la herramienta host fijada (patchelf 0.19.3 con artefacto y
   binario por sha256 en `hostTools`) degrada a `static:<clase>`. El
   workflow pre-realiza el cierre S1 y verifica dos builds limpias con el
   mismo `outPath`/`NarHash` y `--option substitute false` para que el builder
   S2 se ejecute de verdad. `verified-s2` vigente requiere repetir P1 sobre
   el artefacto publicado exacto; ver `docs/S2-PACKAGES.md` §3/§5/§7. `s2-zlib`
   adaptado actual clasifica `autonomous` y es `verified-s2` x86_64 4 KiB con
   binding verificado y P1 funcional publicado `50240735426` (`FAILS=0`); en
   aarch64/16 KiB queda `static:autonomous` (sin evidencia). No se declara
   `verified-s2` fuera de x86_64 4 KiB.

## Implementación M14: adaptador, canarios CI y AVD

Archivos nuevos (sin tocar workflows):

- `scripts/s2-adapt.py`: transformación determinista S1 → **nuevo** store
  path S2 sin modificar el origen. Solo Python stdlib (+ `patchelf` externo
  opcional para ELF). Copia el árbol a un staging temporal preservando
  permisos/symlinks; valida la clase estática del origen y rechaza
  `rebuild-required`/`special` (fail-closed); reescribe `RUNPATH`/`RPATH`
  con `$PREFIX` hacia `--closure-lib DIR` (lib/ del cierre) y/o
  `$ORIGIN/../lib` vía `--patchelf PATH`, fallando limpio con la clase
  estática si falta patchelf; reescribe shebangs `#!$PREFIX/bin/...` con
  `--map OLD=NEW` o `--interpreter NAME=STORE_PATH`; genera wrappers
  deterministas `#!/system/bin/sh` + `exec` con `LD_LIBRARY_PATH` de las
  `--closure-lib` (`--wrap REL`, sin timestamps); reescribe texto solo bajo
  `share/`, `lib/pkgconfig/`, `lib/cmake/` con `--text-map OLD=NEW`; conserva
  `nix-support/termux-meta` y añade `nix-support/termux-s2` con
  `reference=<store-path>`; usa la misma validación de store lógico que el
  clasificador (`$PREFIX/nix/store` por defecto; `/nix/store` solo con
  `--store-dir /nix/store`) y rechaza fail-closed si el adaptado sigue
  clasificando `rebuild-required`/`special` (incluido `/nix/store` colgante
  introducido por `--map`/`--interpreter`/`--text-map`). Con `--store-dir`
  añade con `nix-store --add` (`NIX_STORE_DIR`) y **registra las referencias
  del grafo** (cierre usado en RUNPATH, intérpretes y mapas, más
  `--reference`): Nix 2.36 `--add` deja `references=∅`, así que se llama a
  `nix-store --register-validity --reregister` con el formato de
  `decodeValidPathInfo` (path, deriver vacío, nº de referencias y refs) y se
  verifica con `nix-store -q --references` antes de devolver el path; si
  falta una referencia falla sin devolver resultado. Valida por manifiesto
  SHA-256 que el origen no cambia. Comandos exactos:

  ```bash
  python3 scripts/s2-adapt.py --root "$STORE_ROOT" --prefix "$PREFIX" \
      [--closure-lib "<dep-store>/lib" ...] [--rpath-mode auto|origin|closure] \
      [--patchelf "$PATCHELF"] [--map "$PREFIX=<store>" ...] \
      [--interpreter "bash=<store>/bin/bash" ...] \
      [--text-map "$PREFIX=<store>" ...] [--wrap bin/tool ...] \
      [--reference "<store-path>" ...] \
      [--store-dir "$NIX_STORE_DIR"] [--nix-store "$NIX_STORE_BIN"] \
      [--stage-parent DIR] [--keep-stage] [--out FILE] [--json]
  ```

- `ci/s2-canaries.sh`: runner Linux/CI con `nix`, `python3` y `curl`.
  Descarga `catalog.tsv` y `public.key` de la URL de Pages, configura
  `substituters` + `trusted-public-keys` + `require-sigs = true` con
  `NIX_STORE_DIR` configurable, materializa solo los canarios
  `hello ripgrep jq nano curl git neovim python libiconv zlib openssl coreutils bash zstd liblzma xz-utils pcre2 gzip bzip2`
  (19 canarios desde el lote M20) presentes en el catálogo (con `nix copy --from` y
  fallback `nix-store --realise`; los ausentes/fallidos se anotan en `omitted`, nunca
  se inventan), y ejecuta `scripts/classify-autonomy.py --catalog-tsv ...
  --store-dir ... --arch ...`. No ejecuta payload. Emite JSON determinista con
  resumen por clase y evidencia (`arch`, `cacheUrl`, `storeDir`, `run`/`date`
  opcionales); exit≠0 si no se clasificó ningún canario. Invocación:

  ```bash
  ci/s2-canaries.sh --arch x86_64 --store-dir "$RUNNER_TEMP/termux-store" \
      --out "$RUNNER_TEMP/s2-canaries.json" [--run "$GITHUB_RUN_ID"] \
      [--date "$(date -u +%Y-%m-%dT%H:%M:%SZ)"]
  ci/s2-canaries.sh --arch x86_64 --dry-list
  ```

  **Default vigente (M20): 19 canarios** (`hello ripgrep jq nano curl git neovim
  python libiconv zlib openssl coreutils bash` + lote M20 `zstd liblzma
  xz-utils pcre2 gzip bzip2`). `flake-eval` `50401753095` success (x86_64 y
  aarch64): clasificación **19/19 en ambas arquitecturas** — 0 `autonomous`,
  6 `path-adaptable` (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`,
  `bzip2`), 8 `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`,
  `zstd`, `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`,
  `nano`, `neovim`); `verified-s2` existentes intactos, sin recetas ni
  verificaciones nuevas; aarch64 runtime y 16 KiB pendientes. JSON en
  `docs/evidence/m20/s2-canaries-x86_64-50401753095.json` y
  `s2-canaries-aarch64-50401753095.json`.

  El workflow debe crear `--store-dir` (y un `NIX_STATE_DIR` temporal lo crea
  el propio script) y pasar el `nix` del runner; la key se descarga de
  `$catalog-url/public.key` o se aporta con `--public-key FILE`.

- `ci/android-s2.sh`: script para AVD Android dentro de Termux (como
  `ci/android-m15.sh`): instala el bootstrap normal con
  `android-full.sh --install-only` si falta y re-entra en login shell;
  ejecuta `pkg update`, `nix build termux#hello termux#jq termux#patchelf
  termux#ripgrep termux#zlib` (se pueden añadir con
  `ANDROID_S2_EXTRA_ATTRS`), clasifica el store real con
  `classify-autonomy.py --catalog-tsv ... --store-dir "$PREFIX/nix/store"
  --arch x86_64` (valida que `/nix/store` colgante sea `rebuild-required`),
  adapta los canarios reales `ripgrep` y `zlib` con `s2-adapt.py`
  (`patchelf` + cierre del store), valida en cada uno: manifiesto SHA-256 del
  origen sin cambios, `RUNPATH`/shebang/texto sin `$PREFIX` mutable ni
  `/nix/store` colgante, clasificación del adaptado, y **referencias del
  grafo** (`nix-store -q --references` y `nix path-info -R` contienen el
  cierre usado en RUNPATH). Después ejecuta P1:
  - funcional `rg` sobre fixture con `env -i HOME/TMPDIR` temporales y
    `PATH=/system/bin`;
  - zlib: test C (`compress`/`uncompress`, `zlibVersion`) enlazado a la libz
    adaptada y coexistencia con una segunda versión real fijada (zlib 1.3.1
    o 1.2.13, sha256 fijado) construida en el AVD con `termuxpkgs`;
  - perfiles alternos (`nix profile add --profile <alt>`), list separado,
    ejecución, rollback y retirada de una de las dos versiones;
  - `nix shell <adaptado> --command ...` y `nix run path:<app flake>`;
  - GC adversarial: root temporal conserva el adaptado y su cierre
    referenciado; un path sin root se recolecta; el adaptado sigue ejecutando
    tras GC;
  - snapshot y manifiesto de `$PREFIX` sin cambios antes/después.
  Presupuesto de timeouts por defecto: ~6810 s (< 7200 s). Evidencia en
  `$HOME/android-s2-classify.json`, `$HOME/android-s2-adapt-<canario>.json`,
  `$HOME/android-s2-adapt.json` (ripgrep), `$HOME/android-s2-adapted-classify-
  <canario>.json`, `$HOME/android-s2-adapted-classify.json` y logs; **no**
  declara `verified-s2`. El workflow copia `scripts/classify-autonomy.py`,
  `scripts/s2-adapt.py` y el script (o se pasa `S2_CLASSIFY`/`S2_ADAPT`).
  Invocación:

  ```bash
  # dentro de Termux/run-as en el AVD, con HOME/PREFIX de Termux:
  bash "$HOME/android-s2/ci/android-s2.sh"
  ```

Estado honesto de esta entrega inicial M14 (histórico; actualización
2026-12-18 al final):

- **Validado localmente (unitario, sin Nix ni builds)**: `bash -n
  ci/s2-canaries.sh ci/android-s2.sh`, `python3 -m py_compile
  scripts/classify-autonomy.py scripts/s2-adapt.py`,
  `tests.test_s2_adapt` (15 tests) y `tests.test_classify_autonomy` (51
  tests): validación de `/nix/store` colgante en RUNPATH/shebang/symlink/
  texto/ELF/PT_INTERP, paridad `is_store_path`/`is_prefix_path`, registro de
  referencias con stub de `nix-store` (`--register-validity --reregister` y
  `-q --references`) y fallo fail-closed si faltan. Suite completa
  `python3 -m unittest discover -s tests` en verde.
- **CI (verificado)**: `flake-eval` run `50139759319` (x86_64 y aarch64)
  ejecutó `ci/s2-canaries.sh` sobre la cache firmada: 13/13 canarios
  clasificados; resumen `autonomous=0, path-adaptable=2, rebuild-required=6,
  special=5, wrapper=0` en ambas arquitecturas; JSON artifact
  `s2-canaries-<arch>.json`. El clasificador fail-closed de symlinks quedó
  cubierto en `tests/test_classify_autonomy.py`.
- **AVD (verificado antes de este cambio)**: `mode=s2` run `50154588355`
  (x86_64, commit `abb08f7`, `FAILS=0`): clasificación real del store AVD,
  `ripgrep` (`path-adaptable`) adaptado con `patchelf` real a un nuevo store
  path, clasificación del adaptado `autonomous`, ejecución `env -i` con
  salida correcta, `$PREFIX` sin cambios antes/después y `nix store gc`
  conservando el adaptado con root Nix temporal. Esa corrida usó el
  `nix-store --add` antiguo (sin referencias de grafo); **P1 completo con
  referencias registradas, dos versiones zlib y rollback está implementado
  pero pendiente de ejecutar en AVD** (no se declara validado ni
  `verified-s2` hasta tener log/artefacto de la nueva corrida).
- La reescritura ELF con `patchelf` real y la ejecución aislada en dispositivo
  **no** se habían probado localmente en aquella entrega inicial; solo la
  lógica de planificación/verificación con ELF sintético y stub. Entonces
  ningún paquete era `verified-s2`.

Actualización 2026-12-18 (histórico: el `verified-s2` de `s2-ripgrep` quedó
invalidado después por binding al fijar patchelf 0.19.3; estado vigente en la
sección «Pendiente vigente» y §3/§7 de `S2-PACKAGES.md`):

- **AVD `mode=s2` `50197791076`** (`FAILS=0`, bootstrap `m18`, x86_64 4 KiB):
  P1 histórico. `ripgrep` adaptado a `autonomous` con referencias de grafo
  registradas/verificadas (`nix-store --register-validity --reregister` +
  `nix-store -q --references`), `rg` real con `env -i PATH=/system/bin`,
  `zlib` 1.4 adaptada (`path-adaptable` en ese P1) y `zlib` 1.3.1 construida
  en AVD coexistiendo con test C, perfiles alternos/rollback, `nix shell`/`nix
  run`, GC adversarial con root, `$PREFIX`/store original intactos y
  `/nix/store` colgante rechazado.
- **Declaración histórica acotada tras revisión crítica (modo B)**: solo
  `s2-ripgrep` fue `verified-s2` (`class=autonomous`, `verified=true`,
  evidencia/run `50197791076`, `verifiedArches=["x86_64"]`, `review` en
  `s2/packages.json`) sobre el artefacto previo a fijar patchelf 0.19.3.
  Ese binding quedó invalidado (cambian receta/scripts/tool) y en aquel corte
  la receta emitía `static:autonomous`; estado actual: `s2-ripgrep` recuperó
  `verified-s2` con el artefacto/binding nuevos (runs `50218401752`/
  `50220527508`/`50222568419`, snapshot `01aca19b…`, ver arriba). `s2-zlib`
  recuperó `verified-s2` x86_64 4 KiB con binding verificado y P1 funcional
  publicado `50240735426` (`FAILS=0`; log en
  `docs/evidence/m19/s2-p1-zlib-50240735426.log`) y `s2-package`
  `50242401836` success (`bindingMatches=true`, `bindingMismatches=[]`); el
  run `50217416621`
  falló solo porque la receta exigía `path-adaptable` y CI lo promueve a
  `autonomous` (corregido). aarch64/16 KiB en AVD y M15/16 KiB en teléfono
  pendientes (la matriz base M13/m18 del teléfono sí se validó).

## Pruebas de aceptación P1

Cada prueba debe registrar comando literal, salida y, cuando sea de
comportamiento, log del AVD/dispositivo. No se acepta solo el clasificador
estático.

1. **Dos versiones coexisten.** Construir/adaptar `foo-1` y `foo-2` en store
   paths distintos. Con un entorno temporal sin activar `$PREFIX`, ejecutar
   `foo-1 --version` y `foo-2 --version` desde sus store paths; verificar
   salidas y que cada una resuelve sus propias libs (ver prueba 3). Comando
   mínimo: `env -i PATH=... HOME=... <store1>/bin/foo --version` y análogo
   para `<store2>`.
2. **Entorno temporal no toca `$PREFIX`.** Antes/después: snapshot de
   `find "$PREFIX" -maxdepth 3` (o hash de manifiesto) y de timestamps de
   directorios clave; ejecutar el paquete en un `mktemp` con `HOME`, `XDG_*`
   y `PATH` propios; verificar que el snapshot no cambia y que solo se
   crean archivos dentro del tempdir/estado permitido.
3. **El programa usa sus propias dependencias.** Verificar el cierre con
   `nix path-info -R <store>` y, en ejecución, que las librerías cargadas
   pertenecen al cierre/store (p. ej. leer `/proc/<pid>/maps` desde un
   helper o `LD_DEBUG=libs`/`LD_TRACE_LOADED_OBJECTS=1` si el linker Bionic
   del entorno lo soporta; si no, comprobar con `strace -e openat` en AVD o
   instrumentación del payload). Criterio: ninguna librería no-sistema se
   carga desde `$PREFIX/lib` global.
4. **Instalar versión nueva no rompe entorno fijado.** Fijar un entorno
   temporal que referencia `foo-1` (perfil/result/enlace propio). Instalar
   `foo-2` en otro perfil/generación; volver a ejecutar el entorno fijado y
   comprobar que sigue usando `foo-1` y que su cierre no cambió.
5. **GC conserva paths con roots correctos.** Con el path de `foo-1`
   referenciado por un root de Nix (perfil/`result`/`nix-store --add-root`
   o el perfil del entorno temporal), ejecutar
   `nix-collect-garbage -d` / `nix-store --gc`; comprobar
   `nix-store --gc --print-roots` y que el cierre de `foo-1` sigue presente
   y ejecutable. Como control negativo, un path sin root sí se recolecta.
   `termux-deps`/referencias del store deben mantener el cierre en la DB.
6. **Rollback y perfiles adicionales.** `nix profile add` de la versión
   nueva, `nix profile rollback` restaura la generación anterior y `foo-1`
   sigue funcionando; un perfil adicional (p. ej. `$PREFIX/nix/var/nix/
   profiles/<nombre>` o perfil de entorno temporal) no interfiere con el
   perfil por defecto ni con `$PREFIX`.

### Qué sigue dependiendo de S1 (declaración explícita)

No se declaran autónomos S2 y permanecen en S1/activación:

- paquetes con `conffiles` mutables en `$PREFIX/etc`, alternativas
  (`update-alternatives`) y scripts `postinst/prerm/...` (se preservan en
  `nix-support/control/` y los maneja la transacción de activación);
- paquetes con `$PREFIX` embebido en binarios o configuración de runtime no
  reescribible (`rebuild-required`);
- paquetes que comparten archivos o esperan el prefijo fusionado completo
  (núcleo del sistema, `termux-tools`, `termux-exec`, etc.);
- plugins/dlopen con rutas fijas no demostrables estáticamente;
- daemons/servicios y paquetes con requisitos `special`;
- cualquier paquete sin ejecución P1 verificada, aunque el clasificador
  estático diga `autonomous`.

## Riesgos, limitaciones y fail-closed

- **Falsos negativos del análisis estático** (lo más peligroso): rutas de
  plugin construidas en runtime, `dlopen` dinámico, variables de entorno del
  usuario, configuración generada, symlinks fuera de la raíz. El
  clasificador no sigue symlinks y no ejecuta código; ante cualquier hallazgo
  dudoso o parseo incompleto clasifica como `rebuild-required`.
- **ELF truncados/inválidos** y archivos ilegibles ⇒ `rebuild-required`, no
  `autonomous`. Un `autonomous` estático es una hipótesis a confirmar con P1.
- **Límite de shebang** (`BINPRM_BUF_SIZE`): la longitud del store path de
  Termux puede acercarse al límite; se prefieren wrappers cortos y se
  valida en dispositivo.
- **Bionic/Android**: `PT_INTERP` fijo `/system/bin/linker64`; sin glibc;
  páginas de 16 KiB; seccomp de app con syscalls letales; W^X depende de
  targetSdk de Termux; sin hardlinks (EACCES); no se puede asumir `LD_*`
  como en glibc. Todo ELF S2 debe seguir las restricciones de
  `docs/ANDROID-CONSTRAINTS.md`.
- **GC y raíces**: un entorno temporal sin root Nix puede perder sus store
  paths al recolectar; la aceptación exige probar roots y `termux-deps`.
  Referencias a `$PREFIX/nix/store/...` son válidas pero el store lógico
  depende de ADR-0003.
- **No prometer de más**: `autonomy` en catálogo/flake debe distinguir
  clasificación estática de verificación runtime; no convertir en masa ni
  marcar `verified-s2` sin logs P1 en CI/dispositivo.
- **Pendiente vigente (2026-12-18, cierre de sesión)**: `s2-ripgrep` y
  `s2-zlib` son `verified-s2` vigentes en x86_64 4 KiB con binding verificado
  (runs `50218401752`/`50220527508`/`50222568419` para ripgrep;
  `50222568419`/`50240735426` para zlib); más canarios
  `path-adaptable`/`wrapper` y conversión masiva pendientes (declarar solo con
  evidencia P1 real ligada por `binding`); recolección del `--autonomy-json`
  del catálogo completo; aarch64/16 KiB en AVD y M15/16 KiB en teléfono
  pendientes (la matriz base M13/m18 del teléfono sí se validó). La vía rápida S2 implementada (`termux-nix s2 ...`
  con perfiles alternos y `s2Aliases` del flake) no activa `$PREFIX`; la
  omisión de S2 en la activación S1 del perfil default sigue pendiente de
  integrar sin romper S1.

## M20 Fase A (corte 2026-12-18): planificador, alineación 16 KiB y candidatos

Sin cambios en `verified-s2`: `s2-ripgrep` y `s2-zlib` siguen siendo los
únicos `verified-s2` vigentes, solo x86_64 4 KiB; aarch64/
`static:autonomous` y 16 KiB sin evidencia. Se añaden:

- `scripts/s2-plan.py`: planificador determinista por lotes/familias/prioridad,
  cierre transitivo de dependencias, `unresolvedDeps` explícito, sin inventar
  clases ni marcas de verificación (`scripts/s2-plan.py:1-37`).
- `scripts/s2-align.py`: auditoría opt-in de alineación `PT_LOAD` para
  16 KiB/4 KiB, fail-closed en ELF ejecutable sin `PT_LOAD` o ilegible
  (`scripts/s2-align.py:1-22,37-38`).
- `s2/candidates.json` (21 candidatos iniciales: p. ej. `pcre2`, `libiconv`,
  `openssl`, `zstd`, `liblzma`, `xz-utils`, `gzip`, `bzip2`, `tar`, `bash`,
  `coreutils`, `sed`, `grep`, `findutils`, `jq`, `curl`, `git`, `nano`,
  `vim`, `python`, `perl`); `ci/s2-canaries.sh` acepta `--candidates`/
  `--candidates-csv` (`ci/s2-canaries.sh:14,21,78-89,130-165`).
- Tests `tests/test_s2_plan.py`/`tests/test_s2_align.py`; corrida local
  `Ran 77 tests in 12.352s / OK` (ver `docs/M20-ECOSYSTEM.md` y
  `docs/evidence/m20/README.md`).

Pendiente: más canarios `path-adaptable`/`wrapper`, conversión masiva y P1
reales solo con binding; no se declara ningún paquete nuevo `verified-s2`.

- **Lote S2 estático M20 (2026-12-18)**: `ci/s2-canaries.sh` default ampliado a
  19 canarios; `flake-eval` `50401753095` success (x86_64 y aarch64) con
  19/19 clasificados en ambas: 0 `autonomous`, 6 `path-adaptable` (`ripgrep`,
  `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 `rebuild-required`
  (`hello`, `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`,
  `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`, `neovim`). No se añaden
  recetas ni `verified-s2`: los vigentes siguen siendo `s2-ripgrep` y
  `s2-zlib` x86_64 4 KiB; aarch64 runtime y 16 KiB pendientes. JSON en
  `docs/evidence/m20/s2-canaries-*-50401753095.json`.
