# Evidencia AVD x86_64 — bootstrap m19 (2026-12-18, cierre de sesión)

Bootstrap **m19** (commit `6f9cd41`; `termux-nix 412.6f9cd41584fb`; incluye
las optimizaciones de gestor/activación `5731c56`/`2e08b70` y los arreglos
M15/M16), construido en GitHub Actions:

| Arch | Run `bootstrap` | sha256 | Tamaño |
| --- | --- | --- | --- |
| x86_64 | `50243925389` success | `eeebbea2100a4d66fc694c2706c1aa5b2c4a0e6d03c01d48405da10ca774825f` | 113,939,258 B |
| aarch64 | `50244317067` success | `65e1d4c91f6d1b57a414b617c015c823699b5b9e325c9be6655a0f065ec6c216` | 111,909,394 B |

Manifiestos `.json` firmados verificados con `catalog-metadata.pub.pem`
(x86_64 y aarch64). Snapshot final del catálogo x86_64
`9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`
(3064/3064 expuestos, 0 gaps); aarch64
`1773173c4ca720a542a8ab6d86d327e6fc1764b2b0c7ecbc92febd711b06c40a`;
agregador `50b7fa7e92f2cd609cff8652e47b566a33e2c550b65261239d44c9244bcf12fb`.

## Evidencia por run (AVD x86_64 API 33, Termux APK debug, bootstrap m19)

| Fichero | Run | Resultado |
| --- | --- | --- |
| `bench-50244985688.log` / `.tsv` | `mode=bench` `50244985688` | **success `RESULTADO: BENCH OK`** (23 operaciones; TSV en el `.tsv`; `pkg_install_hello_cold` 7.857 s, `pkg_install_ripgrep_cold` 4.117 s, `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s, `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s) |
| `m15-50244989868.log` | `mode=m15` `50244989868` | **success `FAILS=0`** (snapshot `9ae1aa95…`; C/C++/Autotools/CMake/Meson(`recipes.meson`)/Python, Rust, Go, Node, Java 21/17; `npm 12.2.3` del flake publicado: `--version`, `npm install --offline ms 2.1.3` y ejecución con node `npm-ms-ok`) |
| `s2-50244994748.log` | `mode=s2` `50244994748` | **success `FAILS=0`** (P1 y P1-publicado de `s2-ripgrep` y `s2-zlib`, GC con root, perfil alt y `$PREFIX`/store intactos) |
| `s2-p1-zlib-50240735426.log` | `mode=s2` `50240735426` (m18) | **success `FAILS=0`** (P1 funcional original de zlib sobre el artefacto publicado: eval/build, test C roundtrip en `env -i`, refs con origen S1 sin `.deb`, firma, perfil alt/rollback/remove y GC con re-ejecución) |
| `m16-50246023583.log` | `mode=remote` `50246023583` | **success `FAILS=0`** (agregador `50b7fa7e…`, latest/tarball sha256, metadata/archive/show --all-systems, hello build+ejecución+firma, `flake.lock` de proyecto externo con 3 `narHash`) |
| `full-50247576991.log` | `mode=full` `50247576991` | **success `FAILS=0`** (193 PASS, 2 SKIP; fases A–F con restauración Fase E incluida; sha256 `fab28606d0546c66cb529ec54d4bf83df0c4942927ddb34099888fe3357faa23`) |

`mode=full` m19: el primer intento `50244981877` terminó con 1 FAIL en la
restauración de Fase E (`$PREFIX/bin/foo` quedó en v2 en vez de v1). Causa:
si un SIGKILL interrumpe el delta después de cambiar el enlace y antes de
anexarlo al journal, el journal queda en A y el enlace en B; los atajos
`old == source`/`cur == source` del motor (Python y bash) dejaban el prefijo
desincronizado. Corregido en `scripts/termux-nix-activate` (sana el journal
y repara enlaces divergentes) con tests de regresión; la restauración del
guion usa la generación real del perfil. La re-ejecución `50247576991`
(mismo bootstrap m19) terminó **success `FAILS=0`**; el log está en
`full-50247576991.log`. Otros run históricos: `mode=remote` `50244999497` falló solo
por exigir `legacyPackages` en `nix flake show --json` (corregido en
`ca181e0`, verde en `50246023583`); `mode=m15` `50242018101` falló solo el
bloque npm por faltar el cierre de `node` en `LD_LIBRARY_PATH` (`libcares.so`,
corregido en `2a308b1`/`6f9cd41`).
