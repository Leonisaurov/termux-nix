# S2-AUTONOMY.md — paquetes autónomos desde el store

Estado: **diseño + clasificador estático + `meta.autonomy` en el flake**
(`scripts/classify-autonomy.py`, `scripts/gen-flake.py`, `ci/s2-classify.sh`,
`tests/test_classify_autonomy.py`, `tests/test_gen_flake.py`). No se ha
convertido ningún paquete del catálogo a S2 todavía y no hay ningún
`verified-s2`; este documento define cómo decidir cuáles pueden serlo, cómo
adaptarlos y cómo verificarlo sin prometer de más.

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
- **`RUNPATH`/`RPATH`**: entradas `$ORIGIN/...` o store paths permitidas;
  `$PREFIX/...` es `path-adaptable`; cualquier ruta externa es
  `rebuild-required`.
- **Prefijo embebido en ELF**: las apariciones de `$PREFIX` dentro de las
  cadenas de `DT_RPATH`/`DT_RUNPATH` no se cuentan como embebidas (ya se
  clasifican como RUNPATH). Las referencias `$PREFIX/nix/store/...` son
  referencias Nix válidas. El resto de apariciones de `$PREFIX` en el
  binario ⇒ `rebuild-required` (`elf-embedded-prefix`).
- **Shebangs**: `#!/usr/bin/env` ⇒ `wrapper`; `#!$PREFIX/...` o
  `#!/bin/...`/`#!/usr/...` (no existen en Android) ⇒ `path-adaptable` para
  prefijo y `wrapper` para absolutos de sistema; `#!/system/bin/...` o store
  path ⇒ `autonomous`.
- **Scripts y texto**: se leen como texto si no contienen NUL. Una variable
  de entorno de resolución (`PATH`, `LD_LIBRARY_PATH`, `LIBRARY_PATH`,
  `PERL5LIB`, `PYTHONPATH`, `RUBYLIB`, `CLASSPATH`, `PKG_CONFIG_PATH`, ...)
  con `$PREFIX` ⇒ `wrapper`; script con `$PREFIX` literal ⇒ `path-adaptable`;
  texto bajo `etc/` con `$PREFIX` ⇒ `wrapper` (`config-prefix`); otro texto
  con `$PREFIX` ⇒ `path-adaptable`. Comandos privilegiados ⇒ `special`.
- **Binario no-ELF con `$PREFIX`** ⇒ `rebuild-required` (`binary-prefix`).
- **Metadatos**: `nix-support/termux-meta` aporta `pname` (si no se pasa
  `--pname`); `nix-support/termux-deps` se reporta en `meta.declared_deps` y
  sus store paths no se tratan como fuga de prefijo. `nix-support/control/`
  (scripts dpkg) se ignora para runtime S2: pertenece a la capa de activación
  S1.
- **Especiales**: bits setuid/setgid, daemons, `bin/su`/`bin/sudo`,
  `su`/`sudo`/`run-as` en texto/script, `DT_NEEDED` de framework Android y
  `PT_INTERP` de sistema no estándar.

CLI:

```bash
scripts/classify-autonomy.py --root STORE_PATH [--prefix PREFIX] \
    [--pname NOMBRE] [--out FILE] [--json]
scripts/classify-autonomy.py --scan-dir STORE [--out FILE]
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
   `unclassified`/`rebuild-required` (fail-closed). Pendiente todavía:
   recolección real del store extraído en AVD para generar el
   `--autonomy-json` del catálogo completo, adaptación real de
   `path-adaptable`/`wrapper` y ejecución P1.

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
- **Pendiente fuera de esta entrega**: recolección real del store extraído
  en AVD y emisión del `--autonomy-json` del catálogo completo; adaptación
  real con patchelf/wrappers en derivaciones (`path-adaptable`/`wrapper`);
  ejecución P1 en AVD/teléfono de canarios y cualquier `verified-s2`;
  workflows y `scripts/termux-nix` (no tocados).
