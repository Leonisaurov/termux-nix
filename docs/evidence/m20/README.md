# Evidencia M20 — corte 2026-12-18 (rebase documental sobre `main` `3028358`)

Corte de trabajo M20 rebasado sobre `main` `3028358` (incluye `6ac84b9`,
`69f8dca`, `f20c3e2`, `488e68c`, `60ddd35`, `69d2f9b`, `df8bf28`, `a16b065`,
`b431e14`, `5192c97`, `2296255`, `86bc1ad`, `6451d7a`, `3def2d1` y `3028358`
con canarios AVD reales y lote S2). Esta carpeta guarda evidencia verificable
de validación estática/catálogo/canarios AVD/alcanzabilidad y resultados de CI
disponibles **al corte**.

- **CI final**:
  - `lint` `50404227483` sobre `3028358`: **success**; `lint`
    `50398577443` sobre `b431e14`: success; `lint` `50401476137` sobre
    `6451d7a`: success; `lint` `50401753200` sobre `3def2d1`: success.
  - `flake-eval` **`50401753095` success** (x86_64 y aarch64; incluye lote S2
    de 19 canarios); `catalog` `50401475899` success sin builds (catalog
    skipped); `android-emulator` canaries **`50404236566` success**.
  - Histórico del corte previo: `lint` `50363543873` failure solo RSS
    (`66992KB` vs `65536KB`) corregido en `6ac84b9` (cota 160 MiB, parche
    `54cfd4e`; `50364392000` success); `50365987903`, `50368287729`,
    `50373726438` success; `50371138721` histórico sin resultado final.
    `flake-eval`/`s2-package`/`pages` previos `013f9b6` success
    (`50358528527`/`50358528528`/`50358528686`) sin relanzar.
- **Canarios AVD `mode=canaries` `50404236566`** (sobre `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
  **success**. `canaries-x86_64-50404236566.log`: **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`); `canaries-evidence.json` id
  `canaries-x86_64-50404236566`, 22 canarios (8 familias), **22/22 executable
  PASS**, **21/21 functional PASS**, `nano` functional **SKIP** honesto (sin
  edición headless). Incluye carga real de bibliotecas con
  ctypes/`/proc/self/maps`/`LD_DEBUG` (libiconv/openssl/zlib) y operaciones
  reales: hello, jq transform, git init/add/commit, clang compila/ejecuta C
  con sysroot del catálogo, cmake configure/build Ninja con
  `ndk-sysroot`+PREFIX, ninja build, vim `libexec/vim/vim` headless, neovim
  `libexec/nvim/nvim`+runtime+libluajit, python zlib roundtrip, node sha256,
  openjdk-21 javac+java, ffmpeg lavfi sine, mpv WAV null, curl/wget HTTP
  loopback, openssh keygen/`ssh -G`, bash/zsh operaciones. Preflight de
  confianza (`require-sigs`, `trusted-public-keys` exacta, `substituters`
  cache publicada) OK, `nix build --max-jobs 0` materializó outPaths
  publicados; `pkg update` snapshot `9ae1aa95…` 3067 paquetes.
  - Validación local con checkpoint recuperado x86
    (`catalog-done-x86_64.recovered.tsv`), `catalog.tsv`, índice x86 y
    `--evidence canaries-evidence.json`: `rc=0`, `ok=true`, `errors=0`,
    `contradictions=0`; `by_state`: `functional=20`, `executable=1` (nano),
    `autonomous-verified=2` (`ripgrep`, `zlib`; `zlib` con evidencia funcional
    y estado S2 verificado), `installable=3040`, `incompatible=1`
    (`octomap-static`), `published=0`, `invalid=0`, `partial=0`, total 3064.
    Resumen en `docs/evidence/m20/validate-canaries-x86_64.json` (no se copia
    el informe original de 4.6 MB).
  - Run previo `50401482262` (primera versión): 18 PASS / 4 FAIL reales
    (`libiconv` símbolo equivocado, `cmake` sin PREFIX, `vim` ruta
    `libexec/vim/vim`, `neovim` wrapper S1), corregido en `1268064`/main
    `3028358`; se conserva como histórico, no como evidencia PASS.
- **Lote S2 estático** (`flake-eval` `50401753095` success, x86_64 y
  aarch64): `ci/s2-canaries.sh` default ampliado a 19 canarios (13 base +
  `zstd liblzma xz-utils pcre2 gzip bzip2`); clasificación **19/19 en ambas
  arquitecturas**: 0 `autonomous`, 6 `path-adaptable` (`ripgrep`, `zlib`,
  `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 `rebuild-required` (`hello`,
  `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`, `curl`), 5
  `special` (`bash`, `git`, `jq`, `nano`, `neovim`); `verified-s2` existentes
  intactos, sin nuevas recetas/verificaciones; aarch64 runtime y 16 KiB
  pendientes. JSON en `docs/evidence/m20/s2-canaries-x86_64-50401753095.json`
  y `s2-canaries-aarch64-50401753095.json`.
- **16 KiB emulado**: sin PASS; ver runs `50363603389`, `50365998007`,
  `50368296283`, `50371149105` y `50373734861` (failure de entorno/emulador;
  último 69 PASS, 0 FAIL y cuelgue en `nix flake check local trivial` por
  WARNING kernel `maple_tree.h:748`, timeout 124; sin kernel BUG/panic).
  **Cierre B22**: emulación x86_64 16 KiB defectuosa en kernel; no bloquea
  release 4 KiB; APK oficial v0.118.3 y aarch64 físico pendientes upstream.
- **Recovery deps legacy** (`b431e14`, `scripts/recover-catalog-deps.py` +
  30 tests OK, crítico APROBAR): x86_64 1301 legacy + 3 stale ⇒ **0 errores,
  3061 installable, 1 incompatible (`octomap-static`), 2 autonomous-verified,
  0 published**; aarch64 con `--fallback-flake-tar` x86 y
  `--skip-fallback-conflicts` 152 (144 legacy+8 completos) ⇒ **0 errores,
  3067 installable, 1 incompatible, 1 published (`gitea` conflicto real
  catalog-tsv 28.5.0 vs fallback/checkpoint 28.4.0)**. Evidencia machine-readable:
  `docs/evidence/m20/report-x86_64.json` y `report-aarch64-summary.json`.
  Método sin rebuild con `catalog.json` de `termux-flake.tar.gz` publicado;
  sin publicar nada.
- **Pendiente**: release consolidada y Native UX pendientes de integrar (no
  declarar); B6 bloqueado (`tx status` offline); `verified-s2` sin cambios;
  no se borran ni automatizan NAR.

## Ficheros de evidencia

| Fichero | Tamaño (B) | sha256 | Origen / estado |
| --- | ---: | --- | --- |
| `validate-catalog-canaries-x86_64.json` | 50542 | `301d2a8699b7b711fe3a722fbf47b0d23b017fa596e8121aba6a6dfcede6a00f` | Informe focalizado real del validador M20 sobre catálogo publicado x86_64 (copia exacta de `report-canaries-x86_64.json`) |
| `validate-catalog-canaries-aarch64.json` | 48985 | `b7ff4d4bb52d34cc7b1e2a2798dc3fac92c697dea170e42db194b54c8841e810` | Informe focalizado real sobre catálogo publicado aarch64 (copia exacta de `report-canaries-aarch64.json`) |
| `validate-catalog-full-x86_64-summary.json` | 8748 | `a913b2a12975f9a3e0ef05ba987b84d5c1b4ec77a455b24ffb1bb34c856e6e12` | Resumen compacto de la corrida completa x86_64; el informe original de 4,602,782 B (sha256 `03fb330478bedec5c4583bd11d3d69d613337c1ceb2524936a3aeab38f9c44a5`) no se versiona |
| `cache-reachability-dry-run.json` | 4673 | `a6438ca53705dcff1c81c7fce14bc21ae3a08c341cb5ea0455e5fbe27840263c` | Resumen compacto del análisis real de alcanzabilidad dry-run; el informe original de 22,950,720 B (sha256 de fichero `5e30ad57fed0ecda8b44465df54a39f870727e2cc588a6b316ae41df99971b62`, campo interno `hashes.report_sha256` `c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5`) no se versiona |
| `pagesize-16k-50363603389.log` | 269 | `382aedb23edaba3f4c572e41c3c405281d970096f39534f02fcf61c3d1f9f2f9` | Copia exacta de `pagesize.log` del run `50363603389`: `PAGE_SIZE=16384`, `kernel=6.12.38-android16-5-gbb9513914902-ab13996879`, `sdk=36`, `release=16`, fingerprint de API 36.1 |
| `interim-16k-50363603389.txt` | 1510 | `42a955320573635b363b45975b1508457800ff8ac8deef6dae064ae01758066b` | Resumen intermedio del run `50363603389`: failure de entorno por `/data` ~800 MB (`Requested internal only, but not enough space`), logcat archivado con 4 líneas de `hasReadColorBufferDma`, scan fail-closed sin kernel BUG/panic; no es PASS |
| `pagesize-16k-50365998007.log` | 389 | `45184d0c3c4bd2c979d231f0cef078330969ebb6bfbcf19ba8348c7eccfbcf70` | Copia exacta de `pagesize.log` del run `50365998007`: `PAGE_SIZE=16384`, kernel `6.12.38`, `sdk=36`, `release=16`, `df -h /data` 3.8G/2.9G libres |
| `interim-16k-50365998007.txt` | 2233 | `a4a1e06a1eee61e8ad0b412cc0f69383b3dbe46df4a6d667bf31d7c3c010ee38` | Resumen intermedio del run `50365998007`: failure de entorno/emulador por assert `hasReadColorBufferDma` (5 líneas en logcat), `Broken pipe (32)` al instalar, sin kernel BUG/panic; workaround en `f20c3e2` y reintento `50368296283` en curso |
| `pagesize-16k-50368296283.log` | 389 | `fa8f492458c4f5d7eb76c5c55ae5568630f7f64599e50c02d67e528bb8024b56` | Copia exacta de `pagesize.log` del run `50368296283`: `PAGE_SIZE=16384`, kernel `6.12.38`, `sdk=36`, `release=16`, `df -h /data` 3.8G/2.9G libres |
| `avd-config-50368296283.log` | 299 | `3fd3a1d3dd97aa228dc49ffbe61029e2b5e0b96ee8c2eec8679595ae6a6c9ea5` | Copia exacta de `avd-config.log` del run `50368296283`: `AVD_TARGET=unknown`, `AVD_IMAGE=system-images;android-36.1;google_apis_ps16k;x86_64`, `requested_api=36.1`, aviso de `cmdline-tools` antiguo |
| `interim-16k-50368296283.txt` | 2611 | `3c35e5dd08804569e621a8fc35bced32d023e89963940c45aa19ed1062c79f88` | Resumen intermedio del run `50368296283`: flags de features overridden disabled (`emulator.log:6-7`), assert `hasReadColorBufferDma` persistente (4 líneas en logcat), `AVD_TARGET=unknown`, scan fail-closed detectó FAIL, sin kernel BUG/panic; fix `488e68c` |
| `full-50373734861.log` | 10104 | `d2cca26efa06dcca398139b81e393294417e620b512688903be9ce8e34421c52` | `full.log` del run `50373734861`: **69 PASS, 0 FAIL** hasta `nix store gc`/nano/hello y termina en `== nix flake check local trivial` |
| `pagesize-16k-50373734861.log` | 1091 | `c789efc17b4e3556d694710a64b70136456222e7bb6b17c073defdacba92ad84` | `pagesize.log` del run `50373734861`: `PAGE_SIZE=16384`, kernel `6.12.38`, sdk=36/release=16, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`, `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, Nix 2.36/ELF PASS |
| `avd-config-50373734861.log` | 423 | `278196c1a7d5cbbf462fa0b94a7ca61e98bb713093237ab5f46a068bc14eef6a` | `avd-config.log` del run `50373734861`: `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, `AVD_IMAGESYSDIR=system-images/android-36.1/google_apis_ps16k/x86_64/` |
| `termux-install-50373734861.log` | 66 | `e415db2dbeba8346e0d2eab179038f5e0a7531b6705e5d43a6045ae8d770e0f5` | `termux-install.log` del run `50373734861`: `adb install -r` intento 1/3 `Success` |
| `interim-16k-50373734861.txt` | 2181 | `aac807fb2691e3180b58fb18bc74d8c92903f3106a7a4ef929d4c2108a4a118a` | Resumen intermedio del run `50373734861`: kernel/WARN `maple_tree.h:748`, 69 PASS, cuelgue en `nix flake check local trivial`, timeout 124, 1 assert `mapper.ranchu`/`hasReadColorBufferDma` (scan rc=1), sin kernel BUG/panic; NO PASS |
| `canaries-x86_64-50404236566.log` | 14513 | `aac84ed325a9af4f4601e7ae626dacfeb86f2ed57d86ce2d3ad38d8c957c2c1b` | `canaries.log` del run AVD `mode=canaries` `50404236566`: **57 PASS, 0 FAIL, 1 SKIP** (`RESULTADO: FAILS=0`) |
| `canaries-evidence.json` | 28683 | `f4506262194628e8f8e68dcd5a6020ba7c05f765d36dcc6a0d361b850ddbe2dd` | Manifiesto de evidencia `canaries-x86_64-50404236566`: 22 canarios/8 familias, 22/22 executable PASS, 21/21 functional PASS, `nano` functional SKIP honesto |
| `canaries-logs.tar.gz` | 8971 | `397ea1e23dfe07aafe8efa9865557c0d66863a2eed056423beb25fca2994ef4a` | Evidencia individual por canario del run `50404236566` (logs `android-canaries-logs/*.log`) |
| `validate-canaries-x86_64.json` | 16086 | `9cbcf3a0014d4d16a5a93c8b8a260d7b37b6a792de6259f31d6e2404dc7c88c2` | Resumen compacto de la validación local con `--evidence canaries-evidence.json` (summary+22 canarios+excepciones; informe original 4.6 MB no versionado) |
| `s2-canaries-x86_64-50401753095.json` | 4304 | `a12b466fab1baa3f7cfebf663a2e7feaf0890c42debd532227c502e402c5cf87` | Clasificación S2 estática x86_64 del lote M20 (19/19; 0 autonomous, 6 path-adaptable, 8 rebuild-required, 5 special) |
| `s2-canaries-aarch64-50401753095.json` | 4325 | `62256240624758bca1be79c78b9578ab9d156085a09e81ded60a7f65b8d6e4ed` | Clasificación S2 estática aarch64 del lote M20 (19/19; mismas clases; sin verified-s2 nuevos) |
| `report-x86_64.json` | 29813 | `f3a5ee5a5497f7becd7ef481a6d9d2afc603a0fc7d978a47905010fa700442d6` | Report de `recover-catalog-deps.py` x86_64 (1301 legacy, 3 stale, 0 errores; copia exacta; <50KB) |
| `report-aarch64-summary.json` | 5128 | `2466cd99f23f1126fd237937d7847d6215d558a8557a724a0d2808d2c83544a1` | Resumen compacto del report aarch64 (original 84784 B no versionado; 152 fallback, 565 legacy, `gitea` conflicto) |
| `.gitattributes` | 53 | `33592edaf143a06d26e7eb9090a5f7080cdf3024cf9a580dd65e3ce067ccc1c1` | Fija `whitespace=cr-at-eol` para conservar byte-exacto `canaries-x86_64-50404236566.log` (CRLF real de CI) sin falsos positivos en `git diff --check` |

## 1. Validador incremental de catálogo (`scripts/validate-catalog.py`)

Entradas reales: `catalog-done-<arch>.tsv`, `narinfo-index-<arch>.tar.gz`
(índices publicados de la release `catalog-cache`), `catalog.tsv` publicado,
`catalog/canaries.json`, `catalog/known-issues.json` y `s2/packages.json`.

### Corrida focalizada de canarios (`--only` 29 canarios, 8 familias)

| Arch | rc | `ok` | `selected` | `errors` | `contradictions` | `by_state` | Informe |
| --- | ---: | --- | ---: | ---: | ---: | --- | --- |
| x86_64 | 0 | `true` | 29 | 0 | 0 | 27 `installable` + 2 `autonomous-verified` (`ripgrep`, `zlib`) | `validate-catalog-canaries-x86_64.json` |
| aarch64 | 0 | `true` | 29 | 0 | 0 | 27 `installable` + 2 `published` (`golang`, `jq`); 0 `autonomous-verified` | `validate-catalog-canaries-aarch64.json` |

Coherente con S2: los únicos `verified-s2` vigentes (`s2-ripgrep`,
`s2-zlib`) son x86_64 4 KiB; en aarch64 no se declara `autonomous-verified`.
El registro `catalog/canaries.json` tiene 8 familias y 29 canarios únicos
(`openssh` incluido tras la corrección de `catalog-tsv`).

### Corrida completa x86_64 (`--checkpoint` 3064)

Resultado **fail-closed honesto `rc=1`, `ok=false`**, `contradictions=0`:
`errors=17` de tipo `cierre-no-verificable` por dependencias de entradas
legacy de 3 columnas sin metadatos suficientes (p. ej. `abduco` →
`dvtm-0.15-4-x86_64`; `aidl` → `googletest`; `transmission` → `natpmpc` y
`miniupnpc`). Las 17 se listan en
`validate-catalog-full-x86_64-summary.json` (`errors_by_package`).

| Métrica | Valor |
| --- | ---: |
| `selected` / `total` | 3064 / 3064 |
| `installable` | 1744 |
| `published` | 1317 |
| `autonomous-verified` | 2 |
| `incompatible` | 1 (`octomap-static`, known-issue verificado) |
| `absent` / `invalid` / `partial` / `executable` / `functional` | 0 / 0 / 0 / 0 / 0 |
| `errors` | 17 (`cierre-no-verificable` legacy) |
| `contradictions` | 0 |

`inputs`: `catalog_tsv_entries=3067`, `checkpoint_entries=3064`,
`narinfos=4963`, `known_issues=1`, `s2_packages=2`, `evidence_manifests=0`,
`families=8`. Límites declarados por el propio validador (`validation_limits`):
`recipeHash`/`transformHash` no se recalculan offline; `binding.scripts` solo
se recomputa contra `--scripts-dir`; `binding.tools` no se ejecuta; sin
`--base-url` no hay red; `catalog-tsv` solo resuelve versiones y contraste de
conflictos (las dependencias/cierre salen del checkpoint). No se inventan
estados `executable`/`functional` ni se cierran los 17 legacy sin metadatos.

## 2. Alcanzabilidad de cache (`scripts/cache-reachability.py`, dry-run)

Entradas reales: 3 índices narinfo (`x86_64` snapshot
`9ae1aa95e777d3037d77ea2f47aeea98b2d796e2f368c6d25f3c8a2cf7307f73`; `aarch64`
actual `25065588a63a99d21302555829c1f5f6f022e2b371a9ecf08b8834c9b3f970ed`;
`aarch64` histórico del pin m19
`1773173c4ca720a542a8ab6d86d327e6fc1764b2b0c7ecbc92febd711b06c40a`),
inventario completo de 9971 assets, pin
`pins/termux-nix-v0.2.1-m19.json`, agregador `latest.json` y snapshots
actuales x86_64/aarch64. El índice `own-catalog.tsv` de cada tar se ignora y
se reporta (`ignored_entries`, 3).

| Métrica | Valor |
| --- | ---: |
| rc / `ok` / `dry_run` / `delete_capable` | 0 / `true` / `true` / `false` |
| `indexes` / `roots_total` | 3 / 6 |
| `store_paths_total` / `protected` / `reachable` / `unreachable` | 9966 / 9966 / 0 / 0 |
| `nars_total` / `reachable` / `protected` / `unreachable` | 9971 / 9966 / 5 / 0 |
| `nars_candidate_orphans` / `candidates_total` | 0 / 0 |
| `hashes.candidates_sha256` | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` |
| `hashes.report_sha256` (campo del informe) | `c29497a88a50e3a50117d0bfe089ae5e85f8ec8493176a53f3e1fee008d68ae5` |

Límite: es un **análisis dry-run**, no un GC ni una orden de borrado; no hay
borrado físico implementado (`delete_capable=false`), y la salida depende de
que el inventario de assets sea completo (fail-closed).

## 3. Tests locales ejecutados al corte

- En este worktree (`789c24c` rebasado a `main` `b431e14`), comando literal:
  `python3 -m unittest tests.test_validate_catalog tests.test_compat_audit tests.test_s2_plan tests.test_s2_align tests.test_cache_reachability`
  → `Ran 93 tests in 24.935s` / `OK` (32+23+9+11+18). Además
  `tests/test_recover_catalog_deps.py` = 30 tests OK (crítico APROBAR; método
  de recuperación de deps legacy documentado en `docs/CATALOG-SYNC.md`).
- Registrado en la sesión M20: 139 tests de los módulos nuevos +
  `FaultInjectionTests` OK en 57.7s; `tests/test_activation.py` 126 tests
  (incluye 8 fallos Bash preexistentes de `NoopFastPathTests` comparados con
  baseline `73afef8`). No se ocultan esos 8 fallos Bash preexistentes.
- `scripts/compat-audit.py`: solo tests locales Python stdlib; en este host
  no hay `nix` instalado, no se ejecutó `nix derivation show`, ni build real,
  ni AVD/teléfono. Validación con Nix real/AVD pendiente de CI
  (`docs/EXTERNAL-COMPATIBILITY.md`).
- **CI `lint` `50363543873` (sobre `789c24c`)**: failure **solo** por el
  umbral RSS del test `test_tar_sparse_s_y_pax_sparse_rechazados`
  (`66992KB` vs `65536KB`), sin fallo funcional del código; corregido en
  `6ac84b9` subiendo la cota anti-amplificación a `160 MiB` (mismo parche que
  `54cfd4e`, baseline de Python del runner 60–70 MiB) y reejecutado `lint`
  **`50364392000` success** sobre `6ac84b9`. Después `lint` **`50365987903`
  success** sobre `69f8dca`, `lint` **`50368287729` success** sobre
  `f20c3e2` y `lint` **`50373726438` success** sobre `69d2f9b`;
  `50371138721` sobre `488e68c` queda histórico sin resultado final en este
  corte; `main` `b431e14` (recovery) pendiente de lanzar lint/CI.

## 4. Estado de CI al corte (no cerrar sin logs)

| Workflow / run | Commit | Estado al corte |
| --- | --- | --- |
| `lint` `50363543873` | `789c24c` | **failure solo por umbral RSS** del test `test_tar_sparse_s_y_pax_sparse_rechazados` (`66992KB` vs `65536KB`); sin fallo funcional; corregido en `6ac84b9` (cota 160 MiB, parche `54cfd4e`) |
| `lint` `50364392000` | `6ac84b9` | **success** |
| `lint` `50365987903` | `69f8dca` | **success** |
| `lint` `50368287729` | `f20c3e2` | **success** |
| `lint` `50373726438` | `69d2f9b` | **success** |
| `lint` `50371138721` | `488e68c` | histórico; sin resultado final informado en este corte |
| `lint` `50358528481` | `013f9b6` (previo) | success; no relanzado en pushes posteriores |
| `flake-eval` `50358528527` | `013f9b6` (previo) | success; no relanzado en pushes posteriores |
| `s2-package` `50358528528` | `013f9b6` (previo) | success; no relanzado en pushes posteriores |
| `pages` `50358528686` | `013f9b6` (previo) | success; no relanzado en pushes posteriores |
| `android-emulator` `50363603389` (`mode=full`, `api_level=36.1`, `page_size=16k`, `termux_apk_source=master`, commit app `e2b18af…`, `release_tag=m19`) | experimento 16 KiB | **failure de entorno, no PASS**: booteó 16 KiB con kernel `6.12.38`/`sdk=36`/`release=16`; `adb install` falló `Requested internal only, but not enough space` por `/data` ~800 MB (`204800 blocks`); el `logcat.txt` archivado ya tenía 4 líneas de `hasReadColorBufferDma`; scan fail-closed sin kernel BUG/panic; fix `7b57129` integrado en `69f8dca` |
| `android-emulator` `50365998007` (`mode=full`, `api_level=36.1`, `page_size=16k`, `release_tag=m19`, userdata 4 GiB/cache v2/`-wipe-data`) | reintento 16 KiB | **failure de entorno/emulador, no PASS**: booteó `PAGE_SIZE=16384`/kernel `6.12.38`, `/data` 3.8G con 2.9G libres; abortó por `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma` en `surfaceflinger`/`RegionSampling` (5 líneas en logcat); `system_server` murió y `adb install` dio `Failure calling service package: Broken pipe (32)`; sin kernel BUG/panic; no es espacio ni kernel 6.12 ni producto |
| `android-emulator` `50368296283` (`mode=full`, `api_level=36.1`, `page_size=16k`, `release_tag=m19`, main `f20c3e2` con workaround `-feature -GLDirectMem -feature -HasSharedSlotsHostMemoryAllocator`, cache v2) | reintento 16 KiB | **failure de entorno/emulador, no PASS**: `PAGE_SIZE=16384`, kernel `6.12.38`, `/data` 3.8G/2.9G libres; flags overridden disabled (`emulator.log:6-7`); persiste assert `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma` en `logcat.txt` (4 líneas `hasReadColorBufferDma`, 2 `mapper.ranchu`), detectado por scan fail-closed; `avd-config.log` con `AVD_TARGET=unknown`; causa probable `cmdline-tools` rev 12.0 con API decimal; sin kernel BUG/panic |
| `android-emulator` `50371149105` (`mode=full`, `api_level=36.1`, `page_size=16k`, `release_tag=m19`, main `488e68c` con `avdmanager` `cmdline-tools` >=23/24 y cache `avd-v3`) | reintento 16 KiB | **failure de entorno/emulador, no PASS**: cmdline-tools 24.0/target=android-36.1/sysdir OK, `/data` 5.8G/4.8G libres; persiste el assert `mapper.ranchu`/`hasReadColorBufferDma` y crash-loop de `system_server`; `Install Termux` falla y scan fail-closed rc=1; mitigación SystemUI deshabilitada + esperas + cache v4 (`69d2f9b`) |
| `android-emulator` `50373734861` (`mode=full`, `api_level=36.1`, `page_size=16k`, `release_tag=m19`, `69d2f9b`, SystemUI deshabilitado, esperas estables, retry install, cmdline-tools 24, `/data` 5.8G) | experimento 16 KiB | **failure final por timeout 124, NO PASS**: arrancó con `PAGE_SIZE=16384`, kernel `6.12.38`, `sdk=36/release=16`, `CMDLINE_TOOLS_REVISION=24.0`, `AVD_TARGET=target=android-36.1`, sysdir OK, `/data` 5.8G/4.7G libres, `SYSTEMUI_DISABLED=1`, `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb install` intento 1 `Success`, pagesize/Nix 2.36/ELF>=16 KiB PASS; `full.log` **69 PASS, 0 FAIL** y cuelgue en `nix flake check local trivial`; `emulator.log` con WARNING kernel `maple_tree.h:748` (`commit_merge`/`vma_shrink`/`expand_downwards`, `execve` de `bash`, PID 28010); `logcat.txt` con 1 assert `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan fail-closed rc=1); sin kernel BUG/panic; no es fallo de Nix/Termux Nix |
| `android-emulator` `50363572856` | dispatch accidental con `release_tag` erróneo (`m20exp`) | cancelado; no cuenta como evidencia |

Evidencia archivable de los runs 16 KiB fallidos:
- `50363603389`: `pagesize-16k-50363603389.log` (269 B) e
  `interim-16k-50363603389.txt`; `emulator.log` (424,522 B) y `logcat.txt`
  (5,986,383 B) no se versionan por tamaño.
- `50365998007`: `pagesize-16k-50365998007.log` (389 B) e
  `interim-16k-50365998007.txt`; `emulator.log` (474,389 B) y `logcat.txt`
  (5,833,596 B) no se versionan por tamaño.
- `50368296283`: `pagesize-16k-50368296283.log` (389 B),
  `avd-config-50368296283.log` (299 B) e `interim-16k-50368296283.txt`;
  `emulator.log` (391,698 B) y `logcat.txt` (6,025,406 B) no se versionan por
  tamaño. `emulator.log:6-7` muestra los flags de features overridden
  disabled; el assert persistió (scan fail-closed detectó FAIL); `avd-config`
  con `AVD_TARGET=unknown`; causa probable `cmdline-tools` rev 12.0 con API
  decimal. Fix `488e68c` (`264d6b5`+`c0676f5`): `avdmanager` de
  `cmdline-tools` >=23/24, cache `avd-v3`, `CMDLINE_TOOLS_REVISION`/
  `AVDMANAGER`/`AVD_IMAGESYSDIR`/`AVD_TARGET` en `avd-config.log`, validación
  sysdir/target; mantiene flags/partición/wipe-data/gpu/show-kernel/memoria/
  accel; API33/4k sin descargas. Run `50371149105` fue failure de
  entorno/emulador (cmdline-tools 24/target OK, `/data` 5.8G/4.8G libres,
  persiste assert y crash-loop `system_server`; mitigación SystemUI/esperas/
  cache v4 en `69d2f9b`).
- `50373734861`: `full-50373734861.log` (10104 B), `pagesize-16k-50373734861.log`
  (1091 B), `avd-config-50373734861.log` (423 B),
  `termux-install-50373734861.log` (66 B) e `interim-16k-50373734861.txt`;
  `emulator.log` (756,753 B) y `logcat.txt` (25,271,016 B) no se versionan por
  tamaño. `full.log` tiene 69 PASS y 0 FAIL; cuelgue en `nix flake check local
  trivial` por WARNING de kernel `maple_tree.h:748` en
  `commit_merge`/`vma_shrink`/`expand_downwards` durante `execve` de `bash`
  (PID 28010; familia de `vma_expand`, emulación x86_64 `page_shift=14`) y
  timeout 124. `logcat.txt` con 1 assert `mapper.ranchu`/`hasReadColorBufferDma`
  temprano; `termux-install.log` intento 1/3 Success. No PASS 16 KiB; cierre
  B22: emulación x86_64 defectuosa en kernel, no bloquea release 4 KiB,
  aarch64 físico pendiente.
El scan fail-closed no reportó kernel BUG/panic en ninguno de los runs
(`grep -Ec 'kernel BUG at|Kernel panic|mm/internal\.h'` = 0 en
`emulator.log`/`logcat.txt`/`dmesg.txt`; `dmesg` = `klogctl: Permission
denied`). El assert `hasReadColorBufferDma` es bug conocido del emulador/gralloc
API 36+ con render software (Google Issue Tracker 546200928 y 557246813);
workaround en `f20c3e2` verificado rc=1 sobre logs reales de los runs
`50365998007`/`50368296283` y rc=0 en limpio, pero no evitó el assert en
`50368296283`/`50373734861` (1 línea temprana) por configuración de AVD con
`cmdline-tools` antiguo y/o bug de gralloc. No se declara PASS del
`mode=full` 16 KiB.

## 5. Canarios AVD `mode=canaries` (`50404236566`)

- **success** sobre `3028358`, bootstrap m19, APK release v0.118.3, AVD
  x86_64 API33 4 KiB, `release_tag=m19`: `canaries-x86_64-50404236566.log`
  57 PASS/0 FAIL/1 SKIP (`RESULTADO: FAILS=0`); `canaries-evidence.json` id
  `canaries-x86_64-50404236566` (22 canarios/8 familias) con 22/22 executable
  PASS y 21/21 functional PASS (`nano` functional SKIP honesto).
- Incluye carga real de bibliotecas con ctypes/`/proc/self/maps`/`LD_DEBUG`
  (libiconv/openssl/zlib), operaciones reales por canario (hello, jq, git,
  clang, cmake+Ninja, ninja, vim, neovim, python zlib, node sha256,
  openjdk-21 javac+java, ffmpeg lavfi, mpv WAV null, curl/wget loopback,
  openssh, bash, zsh), preflight de confianza OK y `nix build --max-jobs 0`
  de outPaths publicados; `pkg update` snapshot `9ae1aa95…` 3067 paquetes.
- Validación local (`validate-catalog.py` con checkpoint recuperado x86,
  `catalog.tsv`, índice x86, `--evidence`): `rc=0`, `ok=true`, `errors=0`,
  `contradictions=0`; `functional=20`, `executable=1`, `autonomous-verified=2`
  (`ripgrep`, `zlib`), `installable=3040`, `incompatible=1`
  (`octomap-static`), `published=0`, total 3064. Resumen
  `validate-canaries-x86_64.json`.
- Run previo `50401482262`: 18 PASS / 4 FAIL reales (libiconv, cmake, vim,
  neovim) corregidos en `1268064`/`3028358`; histórico, no PASS.

## 6. Lote S2 estático (`flake-eval` `50401753095`)

`ci/s2-canaries.sh` default 19 canarios (13 base + `zstd`, `liblzma`,
`xz-utils`, `pcre2`, `gzip`, `bzip2`), clasificados 19/19 en x86_64 y aarch64:
6 `path-adaptable` (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`,
`bzip2`), 8 `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`,
`zstd`, `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`,
`nano`, `neovim`), 0 `autonomous`, 0 `wrapper`; JSON
`s2-canaries-x86_64-50401753095.json` y
`s2-canaries-aarch64-50401753095.json`. No hay recetas ni `verified-s2`
nuevos; aarch64 runtime y 16 KiB pendientes.

Los runs de `013f9b6` son del estado previo al corte y no sustituyen la
validación de los commits M20 (`36759b1`, `18df88e`, `4e4747b`, `91fd57e`,
`4cb7c65`, `0ae7c9e`, `e5fb2f9`, `210f249`, `789c24c`) ni del rediseño de
sitio (`013f9b6`) ni de `6ac84b9`/`69f8dca`/`f20c3e2`/`488e68c`/`69d2f9b`/
`b431e14`. El `mode=full` 16 KiB con `api_level=36.1` sigue criterios de
aceptación en `docs/16K-EMULATOR.md`; `mm/internal.h:1340` en la emulación 6.6
no se considera PASS y el WARNING `maple_tree.h:748` en 6.12.38 tampoco. Ver
`docs/M20-ECOSYSTEM.md` y `BLOCKERS.md` B22 para límites.

## 7. Reparación Vim publicada y reproducible (`repair-package` `50420897348`)

La derivación reparada de Vim (`-termux-repair`) se publica ahora en la cache
firmada (`repair-cache`, NAR `nar-repair-<arch>-N`) para no copiar ~35 MB en
cada dispositivo al usar `pkg install vim` / `nix profile add termux#vim`.

- **Workflow** `.github/workflows/repair-package.yml` (`50420897348`
  **success**, `arch=both`, `publish=true`, commit `a15c37d`): doble build
  independiente en stores/estados Nix limpios con prefijo Termux falso y
  `--option substitute false` para la salida reparada; verifica NarHash
  idéntico, `bin/vim` ejecutable, `rview`/`rvim` resuelven, sin enlaces
  absolutos/colgantes/fuera de `$out` y sin referenciar el Vim base S1.
- **x86_64**: outPath `vcz4j6fnnvcdjskliq6cjchq62yhn7m4-termux-vim-9.2.1509-x86_64-termux-repair`,
  drvPath `zb1nyj28ccms15f8ka25wldgvm43qxz7-termux-vim-9.2.1509-x86_64-termux-repair.drv`,
  NarHash `sha256:1m6v0mag7y3yrpyxxvryxc2vdvjqy855fcqn2ixa37gfmf9c4i1r`.
  `repair-build-x86_64.json` (sha256 `5e0f7a1e…`),
  `repair-reproducibility-x86_64.json` (sha256 `32d384c3…`),
  `repair-references-x86_64.txt` (sha256 `36458193…`).
- **aarch64**: outPath `7zapqbj6qqa8fgc8ppvpffs40xfv031p-termux-vim-9.2.1509-aarch64-termux-repair`,
  drvPath `bjddwy990llv7mllabldffd01i9dhdm4-termux-vim-9.2.1509-aarch64-termux-repair.drv`,
  NarHash `sha256:1yfw7xpf2gw19nn3f7sj7h2pphbix2lyzdjjjy632f3rl3ph1dnv`.
  `repair-build-aarch64.json` (sha256 `a5c09a16…`),
  `repair-reproducibility-aarch64.json` (sha256 `2d1cc9b5…`),
  `repair-references-aarch64.txt` (sha256 `6cf88db5…`).
- **Cache firmada**: Release `repair-cache` contiene
  `repair-manifest-{x86_64,aarch64}.json` + `.sig`; narinfos presentes en
  Pages `cache/x86_64/vcz4j6fn…narinfo` y
  `cache/aarch64/7zapqbj6…narinfo`, firmados con la clave de cache.
- **Determinismo/prefix**: `scripts/gen-flake.py` usa builder/PATH del prefijo
  (`/data/data/com.termux/files/usr/bin/{bash,...}`), `umask 022`, elimina
  absolutos y resuelve relativos con `realpath -m` conservando solo destinos
  existentes dentro de `$out` (ningún enlace depende del prefijo mutable).
  `publish-s2.sh`/`publish-cache.sh` parametrizan manifiesto/fuente
  (`repair-manifest`, `repair-<arch>`), y la auditoría de NAR de
  `publish-cache.sh` reconoce los shards `nar-repair-<arch>-N`.
- **Uso en AVD**: `mode=m15` comprueba `nix build --max-jobs 0 termux#vim`
  (sustitución from cache sin build local) y `pkg install vim` sin enlaces
  colgantes; `mode=uxmigration` prueba coexistencia con Vim base y alternatives.

## 8. Migración real m19→m20 (`mode=uxmigration` `50466827062`, 2026-12-19)

Gate final sobre `main` `c1598e4` (B1+B2): **success**, `RESULTADO: FAILS=0`
(86 PASS, 0 FAIL, 2 SKIP documentados). Log en
`uxmigration-50466827062.log` (sha256 `591f567d…`, 269 líneas).

- Instalación real del bootstrap m19 (`m19` tag) con manifiesto firmado y
  sha256; estado m19 con `hello` ejecutando, proyecto legado con
  `flake.lock` real, HOME 700, entrada personalizada en `nix.conf` y vim
  (el `pkg install vim` bajo m19 falla por bug conocido de m19; se marca
  SKIP y se valida vim tras migrar).
- Actualización real por Pages oficial sin staging:
  `pkg update` (m19 descarga snapshot m20 `dd3c8f0d…`) →
  `pkg upgrade termux-nix` (gestor `termux-nix-412.6f9cd41584fb` →
  `termux-nix-490.ad7bd053a146`, sha `80cc2cf9…` → `4451a59e…`) →
  `pkg update` (ruta estable/registro/plantillas/config).
- Preservación verificada: HOME (hashes y modos), store (338 paths),
  2 generaciones previas (nombre y destino), lockfile, `nix.conf` 644 y
  configuración personalizada, sin substituter de staging.
- `doctor`/`reconcile` idempotentes; plantillas `flake:termux` +
  `inputs.nixpkgs.follows`; proyecto legado construye y ejecuta hello.
- Vim: alternatives reparadas (`view`/`ex`), edición real, coexistencia
  `nix build termux#vim` (`vcz4j6fn…-termux-repair`), `pkg remove` limpia.
- `pkg remove hello` + `pkg rollback` restaura generación, hello,
  `nix.conf`/HOME y conserva 348 paths/5 generaciones.
- `Verify page size...`: `PAGE_SIZE=4096`, ELF64 LOAD ≥16 KiB (56
  segmentos), `nix`/`nix-store` 2.36.0; scan fail-closed sin kernel
  BUG/panic, kill de `com.termux` ni crash `mapper.ranchu`.
- SKIP esperados: `nix develop` del proyecto legado (no define devShells;
  cubierto por M15) y rollback de bootstrap completo (dejaría el AVD en
  m19; el rollback de perfil sí se valida).

## 9. Publicación M20 y release estable (`50468934674` / `50468937386`, 2026-12-19)

- `publish` x86_64 **`50468934674`** y aarch64 **`50468937386`**: **success**
  completos (validate, publish firmado, Pages y `verify` con sustitución real
  y `require-sigs=true`), con `base_flake_url` apuntando al flake publicado de
  cada arquitectura para reutilizar `catalog.json`/S2 ante deriva del índice
  APT (sin inventar entradas). El primer intento x86_64 `50468491929` falló en
  `gen-flake` por esa deriva (377 paquetes) sin `base_flake_url`; el estado
  reanudó idempotente desde `own-cache-x86_64-50467505991.tar.gz`
  (`shard_next=73`).
- Pages sirve el gestor `termux-nix-493.c1598e489087` en ambas
  arquitecturas (`i9mhjnpic…` x86_64, `pn6c1cyf…` aarch64); snapshots
  `148bd83d…` / `9480d9d5…` (4969/5008 narinfos) y agregador
  `1afdb0fa…` (sha256 `7548477a…`, 1260 B).
- Release `v0.2.2-m20`: promovida a estable (`isPrerelease=false`,
  `releases/latest`), notas con hashes `4809bbbf…` / `d34f0331…`, validación
  y límites; `v0.2.1-m19` intacta. Pin `pins/termux-nix-v0.2.2-m20.json`
  creado desde el agregador y `site/data.json` regenerado.
