# EXTERNAL-COMPATIBILITY.md — compatibilidad con el ecosistema Nix externo (M20 §4)

Estado honesto (2026-12-18): **implementado y probado solo con tests locales
de Python stdlib** (`scripts/compat-audit.py` + `tests/test_compat_audit.py`).
En este entorno **Nix no está instalado** (`which nix` vacío): no se ejecutó
`nix derivation show`, ni evaluación/build real, ni AVD Android, ni teléfono.
La validación con Nix real y AVD queda **pendiente de CI**. Este documento no
declara compatibilidad verificada de ningún paquete nixpkgs externo; la
auditoría es estática y fail-closed, y no sustituye a la validación funcional
en Android.

Alcance del slice: solo se añaden `scripts/compat-audit.py`,
`tests/test_compat_audit.py` y este documento. No se modifica
`nix/termuxpkgs/`, ni snapshots publicados, ni flake/workflows/scripts/docs
existentes, ni se afirma compatibilidad no medida.

## Estrategia por capas

La compatibilidad con recetas/artefactos del ecosistema Nix externo se aborda
en tres capas; cada una da una garantía distinta y **ninguna** se confunde con
la siguiente:

1. **Evaluables/auditables sin construir (contrato estático).**
   `scripts/compat-audit.py derivations` lee un JSON estilo
   `nix derivation show` en sus tres formas soportadas: mapa `drvPath` →
   derivación, un único objeto derivación, o el documento de Nix 2.36
   `{"derivations": {drvPath: derivación}, "version": n}`. Comprueba el
   contrato mínimo de Termux sin evaluar ni construir:
   - `system` exactamente `<arch>-android` (`x86_64-android` o
     `aarch64-android` según `--arch`; se rechaza `*-linux` y la arquitectura
     cruzada);
   - coherencia de `drvPath`, `outputs`, `inputDrvs`/`inputSrcs` y del formato
     nuevo `inputs.drvs`/`inputs.srcs` con el store configurado
     (`$PREFIX/nix/store` por defecto): cada ruta debe ser hija directa
     normalizada del store (basename no vacío, distinto de `.`/`..`,
     `normpath(valor) == valor`), sin `..` ni rutas ajenas;
   - `builder`, `args` y `env` sin `/nix/store` ajeno al store configurado, sin
     `/usr/bin`, sin `/bin/bash`/`/bin/sh` de Linux, sin rutas glibc típicas
     (`/lib64/ld-linux`, `ld-musl`, `libc.so.6`) ni
     `extra-platforms = ...linux`; **todos** los tokens de ruta absolutos se
     normalizan con `posixpath.normpath` antes de escanear (colapsando `//`
     inicial, `.` y `..`, de modo que `//bin/sh`, `/./bin/sh`, `/bin/./sh` y
     `//usr/bin/env` se rechazan) y cualquier componente `..` en
     `builder`/`args`/`env`/rutas se rechaza explícitamente
     (`drv-path-traversal`). Las rutas legítimas normalizadas
     (`$PREFIX/bin//bash`, `$PREFIX/bin/./bash`, `$STORE/./...` en
     builder/args/env, `/system/bin//sh`) siguen siendo compatibles; en
     `outputs`/inputs se exige además `normpath(valor)==valor`;
   - builder dentro de la allowlist documentada abajo;
   - whitelist fail-closed de claves: documento
     `{"derivations", "version"}`; objeto derivación
     `{"name", "system", "builder", "args", "env", "outputs", "inputDrvs",
     "inputSrcs", "inputs", "drvPath"}` (`name` es opcional; si aparece, debe
     ser string); `inputs` solo `{"drvs", "srcs"}`; cada entrada de
     `inputs.drvs` acepta lista de outputs o `{"outputs", "dynamicOutputs"}`.
     No se mezclan `inputs` con `inputDrvs`/`inputSrcs`; cualquier otra clave
     o tipo inesperado es error de entrada controlado (código 2).
   Esta capa **no construye ni ejecuta nada**: un `.drv` que pasa la auditoría
   solo cumple el contrato estático auditado; no demuestra que el build o el
   binario funcionen en Android.

2. **Recetas con shim/overlay hacia `termuxpkgs` (adaptación de receta).**
   Cuando una receta externa asume nixpkgs/FHS/glibc, la vía es portarla o
   envolverla sobre la API propia de `docs/TERMUXPKGS.md`: `mkDerivation`,
   `stdenv` mínimo, `overrides`/`overlays`, fachadas del catálogo Termux y
   plantillas publicadas. Es una vía **de construcción/adaptación**, no algo
   que haga este script. Cualquier cambio en `nix/termuxpkgs/` cambia el hash
   determinista (`termuxpkgs.sha256`, `scripts/termuxpkgs-hash.py`) y
   **invalida los snapshots publicados** hasta publicar uno nuevo
   (`docs/TERMUXPKGS.md`); requiere además evaluación y build real en CI/AVD.
   `autoPatchelfHook`, parches FHS o `proot` no son sustitutos válidos de esta
   capa para el producto (ver riesgos).

3. **Recetas portables o S2 (autonomía de store path).**
   - Recetas portables que compilan con el toolchain/sysroot de Termux
     (`termuxpkgs` + catálogo) sin asumir glibc ni rutas FHS.
   - Store paths ya existentes que se clasifican con
     `scripts/classify-autonomy.py` y, si son `path-adaptable`, pueden
     convertirse en S2 mediante el flujo `scripts/s2-adapt.py` /
     `scripts/s2-package.py` (`docs/S2-PACKAGES.md`, `docs/S2-AUTONOMY.md`).
     El estado vigente solo tiene `s2-ripgrep` y `s2-zlib` como
     `verified-s2` en **x86_64 4 KiB**; aarch64 y 16 KiB siguen sin evidencia.
   - `scripts/compat-audit.py store-paths` audita raíces extraídas de store
     paths externos reutilizando `classify-autonomy.py` (importado, sin
     duplicar reglas). Acepta `autonomous`; `path-adaptable` solo con
     `--allow-adaptable` (se reporta como warning); rechaza `wrapper`,
     `rebuild-required`, `special`, glibc explícita (`PT_INTERP`/`DT_NEEDED`),
     `e_machine` distinto si `--arch` aplica y raíces sin ningún ELF/script
     reconocible. **Nunca ejecuta el payload** y no convierte nada a S2.

## Diferencias duras con el ecosistema Nix GNU/Linux

Datos verificados en la documentación del repo (sin citas externas no
comprobadas):

| Aspecto | Termux/Bionic (producto) | nixpkgs GNU/Linux típico | Referencia |
| --- | --- | --- | --- |
| Store | `$PREFIX/nix/store`, `PREFIX=/data/data/com.termux/files/usr` | `/nix/store` | `docs/adr/0003-store-location.md` |
| Copia entre stores | Nix no copia objetos a un store con store dir distinto | cache.nixos.org asume `/nix/store` | `docs/adr/0003-store-location.md` (cita del manual de Nix) |
| Sistemas Nix | `x86_64-android` / `aarch64-android` | `x86_64-linux` / `aarch64-linux` | `scripts/compat-audit.py`, `docs/TERMUXPKGS.md` |
| ABI/ELF | Bionic: `PT_INTERP=/system/bin/linker64` (o `linker`); `DT_NEEDED` Bionic permitidos `libc.so`, `libm.so`, `libdl.so`, `liblog.so`, `libandroid.so` | glibc: `/lib/ld-linux...`, `/lib64/ld-linux`, `libc.so.6`, etc. | `scripts/classify-autonomy.py`, `docs/S2-AUTONOMY.md` |
| Stdenv | `termuxpkgs` propio y mínimo sobre catálogo Termux; sin `<nixpkgs>` | `stdenv` de nixpkgs (glibc/FHS) | `docs/TERMUXPKGS.md` |
| Herramientas de parcheo | no `autoPatchelfHook`; `patchelf` solo donde el flujo S2 lo aplica y verifica | asume ELF/FHS/glibc | `docs/S2-AUTONOMY.md`, `docs/TERMUXPKGS.md` |
| Sandbox | `sandbox = false` por defecto/detección runtime; modos ADR-0005 | sandbox de Nix habitual | `docs/adr/0005-sandbox.md` |
| Usuario/daemon | single-user, sin daemon | multiusuario/daemon | `docs/adr/0004-single-user-no-daemon.md` |
| Hardlinks | **no asumidos** (`link(2)` denegado por SELinux en app data; `auto-optimise-store = false`) | optimise-store/hardlinks normales | `docs/ANDROID-CONSTRAINTS.md`, `AGENTS.md` |
| Syscalls | seccomp de app de Android mata `openat2`/`fchmodat2`/`clone3`/… (parche Nix 0007; `SIGSYS`) | syscalls Linux normales | `docs/PATCHES.md`, `HANDOFF.md` (M11) |
| Rutas del sistema | `/system/bin`, `/system/lib...`; no FHS `/bin`, `/usr/bin`, `/lib` | `/bin`, `/usr/bin`, `/lib`, `/usr/lib` | `docs/S2-AUTONOMY.md`, `scripts/classify-autonomy.py` |

Consecuencias duras:

- **`extra-platforms` no habilita Linux/glibc.** Añadir `x86_64-linux` o
  `aarch64-linux` a `extra-platforms` no vuelve ejecutables los paquetes
  glibc, no cambia el store dir y no convierte la derivación en compatible;
  el script lo rechaza explícitamente (`drv-extra-platforms-linux`).
- **`autoPatchelfHook`, FHS y `proot` no aplican.** No hay `/lib`, `/usr/bin`
  ni glibc que `autoPatchelfHook` espere; reescribir ELF a ciegas no sustituye
  recompilar/adaptar con el toolchain de Termux. `proot` es un modo
  experimental de builders (ADR-0005), no una dependencia del producto ni un
  sandbox equivalente, y no hace compatible un binario glibc.
- **Restricciones de runtime Nix en Android**: `sandbox = false`, single-user
  sin daemon, sin hardlinks asumidos y con seccomp de app que mata syscalls
  concretas. Una derivación externa que asume sandbox, hardlinks, daemon o
  syscalls Linux no es compatible por “evaluar”.
- **El `stdenv` Android de nixpkgs no es un bootstrap Bionic utilizable**:
  no se usa como sustituto; el camino es `termuxpkgs` + catálogo Termux. La
  restricción de `AGENTS.md` prohíbe usar nixpkgs GNU/Linux como sustituto del
  ecosistema Termux.
- **Evaluación ≠ ejecución Android.** Un `.drv` evaluado/auditado no prueba
  que el binario arranque, enlace con Bionic, respete seccomp/SELinux ni
  funcione en aarch64 o 16 KiB. La evidencia válida es build + AVD/CI
  (y teléfono para SELinux/seccomp reales), no el JSON de auditoría.

## Política de allowlist del auditor

`scripts/compat-audit.py derivations` no rechaza el builder propio legítimo
`$PREFIX/bin/bash` ni un `PATH` que incluya `$PREFIX/bin`. La allowlist de
`builder` es:

- `$PREFIX/bin/...` (incluido `$PREFIX/bin/bash`), y
- el store configurado (`$PREFIX/nix/store/...` por defecto; p. ej. un `bash`
  del catálogo), y
- `/system/bin/...`.

`builder` fuera de esa allowlist es error (`drv-builder-outside-allowlist`).
En `builder`, `args` y `env` se rechazan referencias a `/nix/store` cuando el
store configurado no es `/nix/store` (`drv-foreign-store-ref`), `/usr/bin` y
`/bin/bash`/`/bin/sh` de Linux (`drv-linux-binary-path`), cargadores/rutas
glibc típicas (`drv-glibc-ref`), `extra-platforms` con `linux`
(`drv-extra-platforms-linux`) y cualquier componente `..`
(`drv-path-traversal`). Antes del escaneo, los tokens de ruta absolutos se
normalizan con `posixpath.normpath` y la allowlist también exige la ruta
normalizada sin `..`: así `$PREFIX/bin/../../../../../../bin/sh` o
`$STORE/../../…/nix/store/...` se rechazan en vez de burlar el lookbehind de
las expresiones (que sigue evitando confundir `…/files/usr/bin/bash` o
`…/store/…-bash/bin/bash` con `/usr/bin` o `/bin/bash` de Linux).

`--store-dir` permite auditar explícitamente otro store lógico, pero su
default es el de Termux (`$PREFIX/nix/store`); usar `--store-dir /nix/store`
no hace Android-compatible una derivación GNU/Linux y el auditor sigue
comprobando `system`, glibc y arquitectura. En store paths, aunque el store
configurado sea `/nix/store`, un `PT_INTERP` glibc o `DT_NEEDED` `libc.so.6`
se rechaza explícitamente (fail-closed: no se cuela como `autonomous` por
apuntar al store configurado).

## Qué implementa el script y qué NO

Implementa (`scripts/compat-audit.py`, Python stdlib, offline, sin red):

- `compat-audit.py derivations [--arch x86_64|aarch64] [--prefix PREFIX]
  [--store-dir DIR] [--out FILE] [--json] [JSON|-]`: auditoría estricta de
  JSON de derivaciones (formato antiguo y Nix 2.36 con
  `inputs.drvs`/`inputs.srcs`); estructura inválida/corrupta, claves
  desconocidas, `drvPath` vacío, no-UTF8, JSON demasiado profundo
  (`RecursionError`), archivo ilegible/inexistente o mayor de 64 MiB ⇒ error
  de entrada controlado con **código 2 y `compatible: false`**, sin traceback
  (nunca PASS).
- `compat-audit.py store-paths --store-path PATH [--store-path ...]
  [--allow-adaptable] [--arch ...] [--store-dir ...] [--out FILE] [--json]`:
  clasifica cada raíz extraída con `classify-autonomy.py` importado y añade
  detección explícita de glibc, arquitectura (`e_machine`) y payload
  ELF/script reconocible. `--allow-adaptable` solo acepta `path-adaptable`
  reportándolo como warning; nunca ejecuta el payload.
- Salida JSON determinista byte a byte (`sort_keys`, entradas ordenadas por
  id, hallazgos ordenados por severidad/código/entrada/campo/detalle) con
  `schema`, `mode`, `arch`, `prefix`, `storeDir`, `allowAdaptable`,
  `compatible`, `entries`, `findings` y `summary`.
- Códigos de salida: `0` todo compatible; `1` incompatibilidades; `2`
  uso/entrada inválida. `--out` escribe el mismo JSON que stdout; `--json`
  omite el resumen humano en stderr.
- Ejemplo de documento (forma real emitida):

  ```json
  {
    "allowAdaptable": false,
    "arch": "x86_64",
    "compatible": true,
    "entries": [
      {
        "builder": "/data/data/com.termux/files/usr/bin/bash",
        "compatible": true,
        "id": "/data/data/com.termux/files/usr/nix/store/<hash>-hello.drv",
        "kind": "derivation",
        "name": "hello",
        "outputs": {
          "out": "/data/data/com.termux/files/usr/nix/store/<hash>-hello"
        },
        "system": "x86_64-android"
      }
    ],
    "findings": [],
    "mode": "derivations",
    "prefix": "/data/data/com.termux/files/usr",
    "schema": 1,
    "storeDir": "/data/data/com.termux/files/usr/nix/store",
    "summary": {
      "compatible": 1,
      "errors": 0,
      "incompatible": 0,
      "total": 1,
      "warnings": 0
    }
  }
  ```

**NO** implementa ni pretende:

- **no es un port de nixpkgs** ni un conversor de recetas ni de store paths
  a S2 (`s2-adapt.py`/`s2-package.py` son otro flujo);
- **no ejecuta ni compila** nada, no invoca `nix`, `readelf`, `ldd`,
  `patchelf` ni binarios del payload, y no usa red;
- no evalúa expresiones Nix (`flake.nix`, `default.nix`), no resuelve
  `inputDrvs`/`inputs` más allá del JSON recibido, no verifica firmas, hashes
  ni NARs;
- no demuestra funcionamiento en Android/Bionic, aarch64 ni 16 KiB: solo
  análisis estático; la evaluación/auditoría **no es** ejecución en Android;
- no detecta glibc estático sin `PT_INTERP`/`DT_NEEDED` glibc (límite del
  análisis estático), ni comportamiento dinámico (`dlopen` de plugins, red,
  daemons) más allá de las reglas de `classify-autonomy.py`;
- no muta `nix/termuxpkgs/`, snapshots ni artefactos publicados, y no
  arregla automáticamente hallazgos.

## Riesgos y límites

- **`extra-platforms`**: habilitar plataformas `*-linux`/glibc no es una vía
  de compatibilidad; se rechaza. Tampoco sustituye una binary cache propia ni
  un store dir compatible.
- **`autoPatchelfHook`/FHS/proot**: no aplican al producto; parchear ELF a
  ciegas o envolver con `proot` no convierte glibc/FHS en Bionic/Android, y
  `proot` no es sandbox equivalente (ADR-0005).
- **Nix en Android**: `sandbox = false` (modo sin aislamiento), single-user
  sin daemon, **sin hardlinks asumidos** (SELinux deniega `link(2)` en app
  data; `auto-optimise-store = false`) y **seccomp de app** que mata syscalls
  (`openat2`, `fchmodat2`, `clone3`, `open_tree`, `move_mount`, landlock,
  `epoll_pwait2`, `io_uring_setup`, `rseq`, `futex_waitv`; parche 0007). Un
  paquete externo que asuma cualquiera de esas capacidades no es compatible.
- **`nixpkgs` Android `stdenv` no es bootstrap Bionic utilizable**: no se usa
  como sustituto; `termuxpkgs` es propio y mínimo.
- **Invalidación de snapshots**: tocar `nix/termuxpkgs/` cambia
  `termuxpkgs.sha256` y el bundle publicado; los snapshots anteriores quedan
  desalineados y `mode=m15` falla hasta publicar uno nuevo. Este slice no
  toca `nix/termuxpkgs/` ni snapshots.
- **Shebangs/rutas largas**: el límite clásico de intérprete de kernel
  (`BINPRM_BUF_SIZE` ~255 B, aunque algún kernel de emulador acepte más) sigue
  siendo riesgo abierto (B6) con store dir largo; usar wrappers cortos con
  `#!/system/bin/sh` cuando aplique.
- **aarch64 y 16 KiB**: `verified-s2` y buena parte de la evidencia AVD es
  x86_64 4 KiB; el APK oficial v0.118.3 y el aarch64 real 16 KiB están
  pendientes upstream (B22), y la emulación 16 KiB x86_64 mostró un BUG de
  kernel (`vma_expand`). No se extrapola compatibilidad a aarch64/16 KiB sin
  evidencia.
- **Evaluación ≠ ejecución**: pasar la auditoría no sustituye build real,
  sustitución firmada, `env -i` ni validación en AVD/teléfono.
- **Límite del análisis estático**: `classify-autonomy.py` y este script leen
  bytes; no ejecutan el payload, no siguen symlinks y no demuestran
  comportamiento. Un binario glibc estático sin marcas ELF reconocibles o un
  script que invoque herramientas glibc por nombre relativo pueden requerir
  revisión humana/validación real. Además, una ruta absoluta pegada a una
  bandera sin separador (p. ej. `-I/bin/sh`, `-L/usr/lib`) no forma un token
  de ruta absoluto para el lookbehind del analizador
  (`scripts/compat-audit.py:65-66`), por lo que ese caso queda fuera de la
  detección automática y exige revisión humana; la validación con Nix real y
  AVD sigue pendiente de CI (no se declara compatibilidad verificada).
- **`--store-dir /nix/store`**: es una configuración lógica explícita para
  auditar ese store; no implica compatibilidad Termux/Android.

## Validación y comandos

Validación local de este slice (sin Nix ni compilador):

```bash
python3 -m unittest tests.test_compat_audit
python3 -m py_compile scripts/compat-audit.py
git diff --check
```

Uso típico de la auditoría (los fixtures de tests son JSON/ELF sintéticos en
tempdir; contra Nix real hay que generar el JSON con `nix derivation show` en
CI/AVD, pendiente):

```bash
# Derivaciones (JSON estilo nix derivation show; arch/store Termux por defecto)
scripts/compat-audit.py derivations --json --arch x86_64 drv.json

# Store paths externos ya extraídos (repetible --store-path)
scripts/compat-audit.py store-paths --json --arch x86_64 \
    --store-path /ruta/store-path-extraido

# Aceptar explícitamente path-adaptable (se reporta como warning)
scripts/compat-audit.py store-paths --json --arch aarch64 \
    --allow-adaptable --store-path /ruta/store-path-extraido
```

Estado de evidencias: **solo tests locales Python** (fixtures deterministas,
sin Nix ni compilador). Queda pendiente en CI la ejecución con Nix real
(`nix derivation show`) y la validación en AVD x86_64/aarch64 4 KiB/16 KiB y
teléfono; hasta entonces no se declara compatibilidad verificada de ningún
paquete o derivación externa.
