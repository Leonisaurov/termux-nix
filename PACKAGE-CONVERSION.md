# PACKAGE-CONVERSION.md — paquetes Termux → Nix

Estado: **borrador de investigación** (2026-12-07). No hay decisión final.
Cada estrategia se evalúa con evidencia; la decisión se registrará en
`docs/adr/`.

## Problema

Un paquete oficial de Termux (`.deb`) está construido para un prefijo
**mutable** y fijo:

- payload con rutas `data/data/com.termux/files/usr/...`;
- ELF con `RUNPATH=/data/data/com.termux/files/usr/lib` (verificado con
  `readelf -d` en `libgit2` 1.9.7);
- `DT_NEEDED` por soname (`libssl.so.3`, `libpcre2-8.so`, ...), resueltas por
  ese RUNPATH;
- scripts de mantenimiento, conffiles, dependencias declaradas en `Depends`,
  `Pre-Depends`, `Provides`, `Conflicts`, etc.

Nix, en cambio, modela cada paquete como un **store path inmutable** con un
cierre de dependencias explícito. La incompatibilidad semántica central es:
¿quién resuelve las rutas en tiempo de ejecución, `$PREFIX` o el store?

## Estrategias comparadas

### S1. Importación preservando `$PREFIX` (modelo "prefijo fusionado")

El `.deb` se descomprime en un store path (payload intacto), y una
**generación** del perfil materializa symlinks en `$PREFIX` (bin, lib, share,
etc.). El programa sigue resolviendo contra `$PREFIX/lib` como hoy.

- Ventajas: máxima reutilización; no hay que reescribir ELF ni datos; los
  paquetes se comportan como upstream espera; los scripts de mantenimiento
  pueden ejecutarse contra `$PREFIX`.
- Inconvenientes: el aislamiento por paquete no existe en runtime (una
  librería del prefijo puede satisfacer a otro paquete); colisiones si dos
  paquetes proveen el mismo path; la generación es la unidad de consistencia.
- Propiedades Nix conservadas: store inmutable, hashes, cierre declarado,
  perfiles, generaciones, rollback, GC.
- Requisito: en modo coexistencia (A) hay que evitar pisar archivos de APT.

**Refinamiento verificado (Nix 2.36.0):** el cierre puede conservarse aunque
los archivos sigan apuntando a `$PREFIX`. `nix-store --register-validity
--hash-given` decodifica un registration con `references`
(`src/nix/nix-store/nix-store.cc:573-608`), y la binary cache transporta
`References` en el narinfo. Además, si la derivación escribe un archivo
`$out/nix-support/termux-deps` con los store paths de sus dependencias, el
escaneo normal de referencias de Nix las detecta y el cierre queda en la DB
sin reescribir binarios. Esto permite S1 con cierres reales, GC correcto y
rollback, aceptando que la resolución en runtime sea vía `$PREFIX`.

Puntos abiertos de S1: colisiones de archivos entre paquetes, conffiles
mutables (política tipo dpkg de 3 vías), scripts `postinst/prerm`, y
alternativas (`update-alternatives`).

### S2. Reescritura de prefijo (aislamiento por store path)

Cada paquete se reempaqueta con referencias reescritas al store:

- ELF: `patchelf --set-rpath` con los `lib/` del cierre; shebangs reescritos.
- Texto: sustituir `$PREFIX/...` por store paths cuando el mapeo sea inequívoco.
- Datos: conffiles y rutas mutables son el punto difícil (`$PREFIX/etc`,
  `$PREFIX/var`, certificados, terminfo...).

- Ventajas: cierres reales por paquete, coexistencia limpia.
- Inconvenientes: la reescritura masiva puede romper paquetes de formas
  sutiles; requiere resolver `soname → paquete` y `$PREFIX/foo → paquete`;
  los paquetes con rutas absolutas incrustadas en binarios (no solo ELF)
  necesitan heurísticas; mantenimiento alto.

### S3. Recompilar desde `termux-packages` bajo Nix

Convertir las recetas `build.sh` en derivaciones Nix que compilen con
`TERMUX_PREFIX` apuntando a `$out` (o a un prefijo de store).

- Ventajas: la solución más "Nix-native"; dependencias reales de build;
  reproducible desde fuente.
- Inconvenientes: es portar el sistema de compilación de Termux entero
  (toolchain NDK, `termux_step_*`, parches, subpaquetes); coste enorme antes
  de tener un paquete útil; los scripts asumen un prefijo mutable y
  herramientas ya instaladas en `$PREFIX`.
- Posible uso futuro: solo para paquetes que S1/S2 no puedan manejar.

### S4. Híbrido por capas

- Núcleo del sistema (bash, coreutils, libc++, libs esenciales) con S1
  (prefijo fusionado) para arrancar.
- Paquetes que puedan aislarse con S2, con tests.
- S3 solo donde haga falta reproducibilidad desde fuente.

## Modos de uso y estrategia (propuesta)

- **Modo A (coexistencia con APT)**: S1 mezclaría el `$PREFIX/lib` de Nix con
  el de APT en runtime; dos paquetes podrían resolver una librería de versión
  distinta. Para coexistencia segura la opción es S2 (RUNPATH por cierre) o
  limitarse a paquetes autocontenidos. Queda abierto.
- **Modo B (gestor principal)**: S1 con generaciones de `$PREFIX` es el modelo
  natural: una generación es el prefijo completo y el rollback es atómico a
  nivel de generación.

## Evidencia recogida

Muestra de 20 .debs oficiales aarch64 (hello, libiconv, readline,
libandroid-support, coreutils, grep, sed, tar, curl, openssl, git, python,
bash, termux-tools, libc++, zlib, ncurses, libcurl, libsqlite, ripgrep),
extraídos y analizados con `readelf -d`:

- **440 ELF**, de los cuales **438 tienen RUNPATH**, siempre apuntando a
  `/data/data/com.termux/files/usr/lib` (349 con una entrada, 87 duplicada,
  y algunos con 3-4 entradas repetidas).
- **438 ELF contienen la cadena `$PREFIX`** en el binario; **125 archivos de
  texto** también.
- 2152 entradas `DT_NEEDED` (sonames, no rutas).
- `libgit2` 1.9.7: NEEDED `libssl.so.3 libcrypto.so.3 libpcre2-8.so
  libssh2.so libz.so.1 libc.so`; `Depends: libssh2, openssl, pcre2, zlib`.
- Payload del `.deb`: prefijo completo `./data/data/com.termux/files/usr/`.
- `Depends` de Termux no incluye `libc++` explícitamente en muchos paquetes
  C++ (se asume del sistema): hay dependencias implícitas que el grafo Nix
  debe modelar o el perfil debe garantizar.

Conclusión provisional: S2 (reescritura total) implicaría reescribir cientos
de ELF y textos por cada decena de paquetes; S1 (prefijo fusionado) es la
estrategia realista para el núcleo, dejando S2 como mejora selectiva.

En el cierre de `bash` (48 paquetes) solo 5 traen scripts de mantenimiento
(`util-linux`, `termux-exec`, `coreutils`, `less`, `termux-tools` con
`postinst`/`prerm`/`preinst`). Los scripts se preservan en
`nix-support/control/` pero **no se ejecutan**: es una brecha explícita que la
capa de activación deberá resolver o declarar.

## Prototipo implementado (2026-12-07)

`scripts/termux-apt-to-nix.py`: parsea el índice APT, resuelve un cierre BFS
desde semillas (`Depends`/`Pre-Depends`, `Provides`, alternativas), y genera
`packages.json`, `default.nix` y `report.json`. Cada paquete se convierte en
una derivación Nix que descomprime el `.deb` con `dpkg-deb -x`, escribe
metadata y declara sus dependencias Termux en `nix-support/termux-deps` (así
el cierre queda en la DB de Nix).

La metadata del paquete guarda URL y SHA256 del `.deb`, no su store path: así
el `.deb` no queda atrapado en el cierre del paquete instalado (verificado:
`hello` solo referencia `libiconv`).

El payload del `.deb` se extrae y se reubica de
`data/data/com.termux/files/usr/...` a la raíz del store path (`bin/`,
`lib/`, ...), conservando las referencias internas a `$PREFIX`. Así el perfil
de Nix y la activación son 1:1 con el prefijo.

Probado en Termux Runtime x86_64 con Nix 2.36.0 nativo:

| Semilla | Paquetes | Resultado |
| --- | --- | --- |
| `hello` | 2 | build PASS, `hello` ejecuta (`Hello, world!`) |
| `ripgrep` | 2 | build PASS |
| `git` | 14 | build PASS, `git --version` desde store, 8 referencias directas |
| `python` | 17 | build PASS, `python3 -c 'print(6*7)'` → `42` desde store |
| `bash` | 48 | build PASS, `bash --version` desde store, 5 referencias, `conffiles` preservados en `nix-support/control/` |

Dry-run sobre el catálogo completo `main` aarch64 (solo resolución, sin
construir): 3041 paquetes seleccionados de 3046 entradas, **sin ciclos**, y
1 dependencia sin resolver (`valkey`). No es una medida de compatibilidad de
build, solo del grafo de dependencias.

Problemas reales encontrados y corregidos en el prototipo:

1. Versiones Termux con epoch (`openssl 1:3.6.5`): `:` es ilegal en nombres de
   store path. Se sanea en el nombre de la derivación (`:` → `_`).
2. `builtins.fetchurl` deriva el nombre del basename de la URL, que también
   lleva `:`. Se pasa `name` explícito saneado.

Pendiente del prototipo: scripts de mantenimiento, conffiles, alternativas,
colisiones, ciclos de dependencias, arquitecturas `all`, y `Recommends`.

Actualización 2026-12-13 (cierre M10.1): todo lo anterior está implementado
y en producción — scripts de mantenimiento con snapshot/rollback transaccional,
conffiles a 3 vías y obsoletos resueltos, update-alternatives declarativo con
rollback del registro, colisiones con journal, catálogos completos en ambas
arquitecturas. Resumen vigente: `HANDOFF.md` y `REPORT.md`.

## Preguntas a resolver antes de decidir

1. ¿Cuántos paquetes del `main` tienen ELF sin RUNPATH o con rutas distintas?
2. ¿Qué proporción de archivos de datos contiene `$PREFIX` incrustado?
3. ¿Los scripts `postinst/prerm` son imprescindibles o se pueden mapear a
   acciones Nix declarativas?
4. ¿Cómo se comporta un paquete S1 si una dependencia se actualiza en otra
   generación? (riesgo de mezcla de versiones)
5. ¿Qué coste tiene S2 medido en un lote de 20 paquetes representativos?
