# BOOTSTRAP-DESIGN.md

Estado: **borrador** (2026-12-07). Depende de los resultados del PoC nativo.

## Estado de implementación (2026-12-08, M7)

Implementado y validado en Termux Runtime x86_64 (nivel 2; cache generada en
el propio Termux):

- Capa 0/1: `scripts/nix-bootstrap-init` crea `$PREFIX/nix/{store,var}`,
  escribe `$PREFIX/nix/etc/nix.conf` (substituters + trusted-public-keys),
  inicializa la DB, importa el perfil firmado desde la cache por HTTP, lo
  activa con `nix-env --set`, importa `catalog.tsv`, instala `termux-nix` y
  registra journal/estado/rollback. Si el perfil no trae `nix`, importa el
  binario de la capa 0 como store path.
- Cambio de gestor: `scripts/termux-nix switch --to nix|apt`,
  `switch --rollback` y frontend `pkg` sobre Nix con escape `pkg --apt`.
- Generación de artefacto: `scripts/build-cache.sh --profile --catalog`
  escribe el perfil firmado, `bootstrap.env` y `catalog.tsv`; `cache.yml` los
  publica en el artefacto.

Verificado antes en Android real x86_64 (Droidloom): Nix del `.deb` de CI,
sustitución desde la cache firmada y `postinst` corregido.

Pendiente: capa 2 (activación de la generación en `$PREFIX`, M8), artefacto de
bootstrap en CI, aarch64/teléfono físico y publicación. Criterios: `HANDOFF.md`.

## Prefijo independiente `usr-n` (M9a, implementado y validado en Termux Runtime)

Flujo objetivo del producto principal, sin APT ni DPKG:

1. Descargar `bootstrap-<arch>.tar.gz` y su `bootstrap-<arch>.tar.gz.json`
   (manifiesto) de Releases.
2. `termux-nix bootstrap prepare --artifact URL --manifest URL` (con URL el
   manifiesto firmado es obligatorio desde M10.1: se verifica la firma
   ed25519 del manifiesto contra la clave embarcada y que el sha256 que
   declara coincide con el artefacto; `--sha256` suelto ya no basta):
   extrae en `$PREFIX-n` conservando modos y symlinks y valida la
   estructura (bash, pkg, nix, DB, perfil, nix.conf) y que ningún enlace
   apunte al prefijo temporal.
3. Abrir una sesión failsafe de Termux.
4. `termux-nix bootstrap install --swap --yes`: intercambio atómico
   `renameat2(RENAME_EXCHANGE)` entre `$PREFIX` y `$PREFIX-n`; el prefijo
   anterior queda en `$PREFIX-n`. Verifica bash, nix y pkg del nuevo y revierte
   solo si falla. Journal y `rescue-swap` quedan en `$PREFIX/nix/var/lib/termux-nix`.
5. Abrir una sesión normal.
6. Recuperación: `termux-nix bootstrap rollback` o
   `$PREFIX/nix/var/lib/termux-nix/rescue-swap` con el bash del prefijo anterior.

Los enlaces del árbol activado apuntan al prefijo FINAL (`$PREFIX`): antes del
swap `usr-n` no es ejecutable por sí solo y no se valida ejecutándolo; la
verificación completa es posterior al intercambio, con rollback automático.
La verificación de firmas del store (`nix store verify`) también es posterior;
antes del swap la autenticación es la firma del manifiesto (M10.1): sin
manifiesto válido no se prepara ningún artefacto remoto.

Limitaciones (actualizado 2026-12-13): el artefacto se publica en la Release
estable `m10.1` (y en `bootstrap`), generado en CI
(`scripts/build-bootstrap.sh` + `bootstrap.yml`) desde la cache plana; el exchange usa python3 (incluido en el bootstrap) y, sin
él, doble `mv` con reversión (no fiable si `/system` depende del prefijo, como
en Termux Runtime; en Android real es independiente). Termux oficial no permite
automatizar la sesión failsafe, así que el swap corre desde una sesión normal
con el prefijo anterior conservado y `rescue-swap` como red de seguridad.

## Uso (laboratorio)

1. Descargar el artefacto de cache (`cache/`, `public.key`, `bootstrap.env`,
   `catalog.tsv`).
2. `nix-bootstrap-init --cache <dir|URL>` (con `--bootstrap-env` y
   `--catalog` si la cache es HTTP).
3. `termux-nix switch --to nix`.
4. `pkg install hello` · `pkg run hello` · `pkg remove hello`.
5. `termux-nix switch --to apt` (o `--rollback`) devuelve `pkg` a APT.

## Problema

Nix es un gestor de paquetes que se instala a sí mismo en su store. Para
arrancar necesita:

1. un binario `nix` ejecutable en Bionic;
2. un store inicializado (`nix-store --init`);
3. una base de datos con los paths válidos de su propio cierre;
4. un shell/bash y utilidades para construir derivaciones;
5. un perfil/generación activable en `$PREFIX`.

En Android no hay `/nix`, no hay usuarios `nixbld` y no hay daemon.

## Estrategia propuesta (bootstrap de dos capas)

### Capa 0 — paquete bootstrap

`termux-packages` produce un paquete `nix-bootstrap` instalado por APT en
`$PREFIX` (como cualquier paquete). Contiene:

- `nix` compilado para Bionic con `store-dir=$PREFIX/nix/store`;
- `nix.conf` mínimo (`build-users-group =`, `sandbox = false`,
  `experimental-features = nix-command flakes`);
- un script de primera ejecución (`nix-bootstrap-init`).

Esta capa es un andamio: no es el producto final y puede convivir con APT.

### Capa 1 — importar el cierre Nix al store

Con el `nix` de la capa 0:

1. `nix-store --init` crea la DB en `$PREFIX/nix/var/nix/db`.
2. Se importa el cierre de Nix (binarios + libs + bash + coreutils mínimo)
   con `nix-store --import` (NAR + firmas) o `nix-store --register-validity`
   + `--load-db` desde un `registration` generado en build (modelo
   nix-on-droid `nix-directory.nix`).
3. Se crea el perfil por defecto:
   `$PREFIX/nix/var/nix/profiles/default` → generación con `nix`, `bash`,
   `coreutils`, CA certs.
4. A partir de aquí, el `nix` del store es el que manda; el de la capa 0 es
   solo un puente.

### Capa 2 — activación del sistema

- Generación `system` = árbol fusionado (S1 de `PACKAGE-CONVERSION.md`) con
  los paquetes esenciales.
- Activación por symlinks de los hijos de `$PREFIX` (excepto `nix/`) hacia la
  generación, con journal de rollback.
- `pkg` se reimplementa sobre Nix (no un wrapper de APT).

## Distribución: el dispositivo no compila (decisión 2026-12-08)

CI construye Nix y el catálogo; el teléfono solo descarga. El bootstrap debe:

1. traer un `nix` nativo y la configuración con `substituters` +
   `trusted-public-keys` de nuestra binary cache;
2. inicializar el store;
3. descargar del cache el perfil por defecto y las utilidades esenciales
   (`nix copy --from ...` o sustitución normal);
4. no intentar builds locales de paquetes del catálogo por defecto.

## Pasos de cambio de gestor (modelo pacman-for-termux)

Coexistencia (reversible, no borra APT):

1. Instalar el paquete `nix` (release/artefacto) con el gestor actual.
2. `nix-bootstrap-init`: crea `$PREFIX/nix/{store,var}`, inicializa la DB y
   descarga el perfil mínimo.
3. `termux-nix switch --to nix`: `pkg` pasa a despachar a Nix (APT queda como
   escape hatch).
4. Para volver: `termux-nix switch --to apt`.

Principal (reemplaza el bootstrap, conserva `$HOME`):

1. Backup/snapshot del `usr` actual.
2. Entrar en sesión failsafe de Termux.
3. Mover el `usr` actual y extraer el bootstrap Nix (zip/tar con
   `SYMLINKS.txt`).
4. Primera ejecución: inicializar store y descargar desde la cache.
5. Si falla, restaurar el `usr` anterior (rollback documentado).

## Conjunto esencial de Termux (medido en el índice main aarch64)

30 paquetes declaran `Essential: yes`: `apt bash bzip2 coreutils curl dash
diffutils dpkg findutils gawk grep gzip less libandroid-support libbz2 libc++
libcurl liblzma libnghttp3 procps psmisc sed tar termux-core termux-exec
termux-keyring termux-licenses termux-tools util-linux xz-utils`. Es el punto
de partida del bootstrap.

Cierre calculado (BFS sobre Depends/Pre-Depends/alternativas del índice
aarch64): **71 paquetes, ~84 MiB instalados** (sin comprimir; no incluye Nix ni
su propio store). Es una estimación de tamaño para el bootstrap, no un build.

## Circularidades y su resolución

| Circularidad | Resolución |
| --- | --- |
| Nix necesita bash en el store para construir | bash se importa del .deb oficial en la capa 1, antes de construir nada |
| Nix se instala a sí mismo | import del propio cierre (no build) en el bootstrap |
| `$PREFIX` lo administran APT y Nix | capa 0 convive; la capa 2 solo se activa tras validar el perfil |
| El perfil necesita CA certs para descargar | CA bundle de Termux (`$PREFIX/etc/tls/cert.pem`) como sandbox path/impure o paquete importado |
| Sin sandbox, builds impuros | se documenta; binary cache mitiga |

## Restricciones reales de la app Termux (verificadas)

Fuente: `termux-app/app/src/main/java/com/termux/app/TermuxInstaller.java`
(commit del clon en `RESEARCH.md`).

- El zip se carga **entero en memoria** (`loadZipBytes`): el bootstrap debe ser
  compacto. Un store Nix completo en el zip puede ser demasiado.
- El zip contiene rutas **relativas a `$PREFIX`** y un `SYMLINKS.txt` con
  líneas `destino←enlace` (separador `←`).
- La app solo hace `chmod 0700` a entradas que empiezan por `bin/`,
  `libexec`, `lib/apt/apt-helper` o `lib/apt/methods`. Un store dentro de
  `nix/store/...` **no** recibe el bit exec automáticamente.
- La extracción no conserva permisos arbitrarios; `SYMLINKS.txt` es
  obligatorio (si está vacío, falla).

Consecuencia de diseño: el bootstrap conviene que sea pequeño (Nix + bash +
script de primera ejecución) y que descargue/importe el store desde la binary
cache en el primer arranque, o que empaquete el store como un tar interno que
un script (con bit exec en `bin/`) extrae preservando modos. Ambas variantes
deben probarse en modo desechable.

## Recuperación

- Antes de activar: snapshot/backup de los symlinks y del estado.
- `nix-env --rollback` / generaciones del perfil.
- Script `termux-nix rollback` que restaura la generación anterior.
- Modo failsafe: si la activación falla, restaurar el journal.

## Criterios de aceptación

- En entorno desechable: arrancar con el bootstrap, instalar un paquete,
  actualizar, revertir y recuperar tras un fallo simulado.
- En dispositivo real: mismas pruebas, documentadas con logs.
