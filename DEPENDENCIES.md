# DEPENDENCIES.md — inventario y grafo de dependencias

Base: **Nix 2.36.0** (`88907193c54fcd5184cf59d14b693188e2875168`), build Meson.
Fuente: `src/*/meson.build`, `src/libstore/meson.options`, y catálogo
`termux-packages` (`cd6999bba3ec079c662ab45640e79b3f15182738`).

## Clasificación

- **OK**: disponible en Termux y compatible sin cambios.
- **ADAPT**: disponible pero requiere opción de build o parche.
- **PORT**: no existe en Termux; hay que empaquetarlo.
- **UPSTREAM**: se sustituye con una opción upstream de Nix.
- **OPT**: opcional / solo tests / solo tooling.
- **BLOQ**: bloqueante sin solución conocida.

| Dependencia | Versión Nix | Termux | Versión Termux | Clase | Nota / evidencia |
| --- | --- | --- | --- | --- | --- |
| C++ compiler/libc++ | C++23 | `clang` 21.1.8 | 21.1.8 | OK | Bionic libc++ |
| meson | >= 1.x | NO empaquetado | — | PORT/UPSTREAM | `pip install meson` (1.12.1) en laboratorio; empaquetar para CI |
| ninja | — | `ninja` | 1.13.2 | OK | |
| bison / flex | parser | `bison` 3.8.2 / `flex` 2.7.17 | OK | |
| libblake3 | >= 1.8.2 | NO | — | **PORT** | Receta propia `packages/libblake3` (BLAKE3 1.8.9). Compilada en laboratorio y validada con el motor real de termux-packages (x86_64, on-device y contenedor Docker) |
| boost (context, coroutine, iostreams, url) | >= 1.87 | `boost` | 1.92.0 | OK | headers + libs presentes |
| openssl / libcrypto | >= 1.1.1 | `openssl` | 3.6.5 | OK | |
| libarchive | >= 3.1.2 | `libarchive` | 3.8.11 | OK | |
| brotli (common/dec/enc) | — | `brotli` | 1.2.1 | OK | |
| zlib | — | `zlib` | — | OK | dependencia base |
| libzstd | >= 1.4 | `zstd` | 1.6.0 | OK | |
| sqlite3 | >= 3.35 | `libsqlite` | 3.54.1 | OK | |
| libcurl | >= 8.17 | `libcurl` | 8.23.0 | OK | |
| nlohmann_json | >= 3.9 | `nlohmann-json` | 3.12.0 | OK | |
| libgit2 | >= 1.9 | `libgit2` | 1.9.7 | OK | |
| lowdown | — | `lowdown` | 3.2.1 | OK | |
| readline | — | `readline` | 8.3.6 | OK | usar `-Dlibcmd:readline-flavor=readline` |
| editline | >= 1.14 | `libedit` | 20260512 | UPSTREAM | no expone `editline.pc`; se evita con readline |
| bdw-gc (Boehm) | — | `libgc` | 8.2.12 | ADAPT | Termux no instala `gc/gc_cpp.h` ni `gc/gc_allocator.h` (interfaz C++ deshabilitada); se copiaron del fuente 8.2.12 para el PoC y la receta propia debe habilitar C++ |
| toml11 | >= 3.7 | `toml11` | 4.4.0 | ADAPT | solo instala config de CMake; en cross build hay que dar `cmake` a Meson vía `--cross-file` (lo genera la receta) |
| libseccomp | sandbox | `libseccomp` | 2.6.2 | OPT | sandbox desactivado en el PoC |
| LLVM | >= 16 | `llvm`/`lld` | 21.1.8 | OPT | solo plugin clang-tidy |
| gtest/gmock | tests | NO instalados | — | OPT | `-Dunit-tests=false` |
| rapidcheck | tests | NO | — | OPT | |
| benchmark | benchmarks | NO | — | OPT | |
| libcpuid | opcional | NO | — | OPT | meson `required : false` |

## Dependencias del sistema en runtime (Android/Termux)

| Requisito | Estado | Nota |
| --- | --- | --- |
| libc Bionic | OK | objetivo del port |
| `/system/bin/linker64` | OK | PT_INTERP de los binarios Termux |
| SQLite (locks, WAL) | OK | se prueba concurrencia |
| `/etc/passwd`, grupos | ADAPT | Termux no tiene `nixbld`; `build-users-group=` vacío |
| user namespaces | PENDIENTE | sandbox de Nix; probar en dispositivo |
| `/nix` en raíz | NO | se sustituye por `$PREFIX/nix` (store-dir de compilación) |
| daemon nix | NO | single-user, sin daemon ni socket Unix largo |
| `glob`/`globfree` | ADAPT | no están en Bionic antiguo; Termux los aporta en `libandroid-glob` (`-landroid-glob`) |

## Bloqueantes conocidos

Ninguno confirmado. Riesgos abiertos: sandbox (userns), copy_file_range,
close_range, y cualquier API Bionic que falte en el build (se documenta por
parche con causa raíz).
