# Nix for Termux

> **Release estable correctiva M22 (`v0.4.2-m22`) publicada el 2026-12-26**
> con autorización explícita del autor, promovida byte a byte desde
> `v0.4.2-m22-rc1`; bootstraps reconstruidos desde el commit cualificado
> `5088563917c1` (fix `dpkg --compare-versions`). Base estable preservada:
> `v0.4.1-m22` (2026-12-26, `33d49fcb05c2`), `v0.4.0-m22` y `v0.3.0-m21`;
> releases históricas conservan bytes/tags/pins. Bootstraps firmados:
> `x86_64` sha256 `7f584689…409c` (114934862 B) y `aarch64` sha256
> `d253e93f…4cbc` (112885152 B), manifiestos `.json.sig` verificados con
> `keys/catalog-metadata.pub.pem`; gestor `termux-nix 852.5088563917c1`;
> pin estable `pins/termux-nix-v0.4.2-m22.json`. Snapshots reutilizados en
> `catalog-snapshots-2`: x86_64 `faec40c8…`, aarch64 `9967d7e2…`, agregador
> `2ddc4c83…`; Pages sirve ambos y el agregador.
> Incluye el handoff M21→M22 sin traceback, activación/caché con rollback,
> wrappers Vim/Neovim y OpenSSL, y la **instalación limpia focalizada PASS**
> en SM-G781U (`RFCNB036HWV`, Android 13, Termux `0.119.0-beta.3`) con el
> bootstrap aarch64 nuevo: helper correcto, fachada `dpkg --compare-versions`,
> mantenimiento sin errores de compatibilidad, `nix profile add termux#neovim`
> y `NVIM v0.13.0` con arranque real; evidencia en
> `docs/evidence/m22/final/clean-install-v0.4.2-2026-12-26/`.
> `releases/latest` es **`v0.4.2-m22`**. **Límites:** 16 KiB (B22) **NO
> VERIFICADO**; B13/B14 de hosting/API
> siguen abiertos; sandbox B2 desactivado. Pacman sigue inventariado para
> comparación y uso selectivo futuro, no como canal de producción. La
> comparación firmada del 2026-12-28 (run `52211616271`) halló cero nombres
> Pacman exclusivos en la unión; `v4l-utils` cruza APT root/Pacman main y
> `wireshark-qt` ya no es exclusivo. Hubo 148/147 nombres APT-only
> (x86_64/aarch64); esto mide índices, no instalación ni ejecución.
> Notas estables:
> `docs/releases/v0.4.2-m22.md`; histórico `docs/releases/v0.4.1-m22.md`,
> `docs/releases/v0.4.0-m22.md`, `docs/M22-RELEASE-READINESS-AUDIT.md`,
> `docs/M22-RC3-REPORT.md` y `docs/evidence/m22/`.

## Uso operativo tras instalar (M21/P0)

- **Instalación fresca:** desde Termux convencional con APT, sigue los pasos
  de Instalación del sitio (`site/index.html#instalacion`): descarga el
  bootstrap del Release, verifica manifiesto `.json` firmado y `.sha256`,
  `termux-nix-bootstrap prepare` y `install --swap --yes`. No ejecutes
  `prepare`/`install --swap` sobre una instalación Nix ya activa.
- **Primera operación y mantenimiento:**

  ```bash
  pkg update
  pkg install hello
  python3 -c 'import ssl, ctypes, sqlite3; print("py-ok")'
  cat "$PREFIX/nix/var/lib/termux-nix/maintenance.log.tsv" 2>/dev/null || true
  ```

  El postinst real de Python/dpkg se ejecuta con el adaptador nativo en
  `$PREFIX` (bytecode en `$PREFIX`, nunca en el store), sin crear una base
  `var/lib/dpkg` ficticia. Un `rc=0` con traceback/error de mantenimiento se
  detecta como fallo enmascarado; los mantenimientos obligatorios revierten y
  los opcionales quedan en `maintenance-pending.tsv` para reintento idempotente.
- **Fuentes opt-in (multirrepo) y verificación efectiva:**

  ```bash
  pkg repo list
  pkg repo enable termux-glibc
  pkg update
  nix registry list
  nix config show | grep -E 'substituters|require-sigs'
  nix search termux-glibc glibc-runner
  ```

  `pkg repo enable/disable` gestiona solo el ID indicado; el registro global
  conserva `termux`, `templates`, fuentes habilitadas con snapshot local válido
  y entradas ajenas por ID exacto (los alias de usuario viven en el registro
  user). `pkg update` verifica firma/coherencia catálogo↔flake↔lock y escribe
  la unión de substituters en ambos `nix.conf` (`$PREFIX/nix/etc/nix.conf` y
  `$PREFIX/etc/nix/nix.conf`) con `require-sigs = true`; si falla una fuente
  no deja estado a medias. Repite el patrón para `termux-x11`, `termux-root`,
  `termux-tur`, `termux-tur-on-device`, `termux-tur-continuous`,
  `termux-tur-multilib`, `termux-tur-hacking` y `termux-tur-nightly`.
- **Rollback, vuelta a APT y limpieza:**

  ```bash
  pkg rollback                 # o nix profile rollback
  termux-nix bootstrap rollback --yes   # devuelve APT a $PREFIX
  termux-nix bootstrap cleanup --dest "$PREFIX-n" --yes
  ```

  No borres `$PREFIX-n` antes de verificar el rollback: es el respaldo del
  prefijo anterior y `cleanup` se niega a borrar el prefijo activo, `$HOME` o
  el respaldo del swap vigente. Conserva `$HOME` y tus configuraciones.
- **Perfiles declarativos (candidato M22):**

  ```bash
  cat > "$HOME/env-dev.json" <<'EOF'
  {"schema":1,"flake":"path:$HOME/mi-proyecto","packages":["hello"],"variables":{"DEV":"1"}}
  EOF
  termux-nix env plan --profile dev --spec "$HOME/env-dev.json"
  termux-nix env apply --profile dev --spec "$HOME/env-dev.json" --yes
  termux-nix env show --profile dev
  termux-nix env run --profile dev -- sh -c 'echo "$DEV"'
  termux-nix env rollback --profile dev --yes
  termux-nix env list
  ```

  Los perfiles viven aislados bajo `$PREFIX/nix/var/nix/profiles/declarative/`
  y no tocan el perfil compartido ni `$PREFIX`; los ejemplos completos
  (dos versiones S2 coexistentes, locks contra snapshot inmutable, proyecto
  externo cJSON) están en `examples/m22/` y se validan en
  `ci/android-m22-declarative.sh`.
- **Alcance real:** el catálogo convierte paquetes S1 de Termux; S2 es
  reproducible y selectivo (12 paquetes `verified-s2` en x86_64 y aarch64
  4 KiB con P1 real y binding exacto; 16 KiB no verificado), y los
  paquetes `glibc` se ofrecen como canal opt-in (`termux-glibc`), separados de
  Bionic salvo el prefijo compartido. No prometas ni esperes que todo
  `nixpkgs` GNU/Linux funcione: sin glibc/PRoot/root, sobre Bionic/Termux.


Port **nativo** de [Nix](https://github.com/NixOS/nix) a **Termux oficial sobre
Android** (Bionic), con el store dentro del directorio escribible de Termux, y
un ecosistema de paquetes basado en el catálogo nativo de Termux.

No es "ejecutar la distro Nix dentro de Termux": es adaptar Nix para que sea el
gestor de paquetes de Termux. Sin glibc, sin PRoot/chroot, sin root, sin
sustituir la app oficial de Termux.

## Estado (corte 2026-12-26; release estable **`v0.4.2-m22`**)

Producto publicado en la **Release estable correctiva `v0.4.2-m22`** (Nix
2.36.0, promovida el 2026-12-26 desde `v0.4.2-m22-rc1` en el commit
`5088563917c1`): bootstraps reconstruidos `x86_64` `7f584689…409c`
(114934862 B) y `aarch64` `d253e93f…4cbc` (112885152 B), gestor
`termux-nix 852.5088563917c1`, pin `pins/termux-nix-v0.4.2-m22.json`,
snapshots main `faec40c8…`/`9967d7e2…` y agregador `2ddc4c83…` reutilizados
de `v0.4.0-m22` en `catalog-snapshots-2`. Corrige el rechazo de
`dpkg --compare-versions` y limpia ShellCheck de `termux-nix-activate`;
instalación limpia focalizada PASS en SM-G781U (bootstrap aarch64 firmado,
helper, fachada, mantenimiento real, `nix profile add termux#neovim`,
`NVIM v0.13.0` y arranque real). Evidencia en
`docs/evidence/m22/final/clean-install-v0.4.2-2026-12-26/` y
`docs/releases/v0.4.2-m22.md`. Límites sin cambios: B22 16 KiB NO
VERIFICADO, B13/B14 y B2. La comparación firmada del 2026-12-28 registró
cero nombres Pacman exclusivos en la unión (148/147 APT-only por
x86_64/aarch64); no afirma cobertura instalada o ejecutada.

La **Release estable `v0.4.1-m22`** (2026-12-26, commit
`33d49fcb05c2`, gestor `849.33d49fcb05c2`, pin
`pins/termux-nix-v0.4.1-m22.json`) y **`v0.4.0-m22`** (2026-12-24, commit
`78403d953b1a`, gestor `803.78403d953b1a`, pin
`pins/termux-nix-v0.4.0-m22.json`) se conservan intactas como históricas.

La **Release estable anterior `v0.3.0-m21`** permanece intacta como
histórica (Nix 2.36.0):
bootstraps M21 `x86_64` sha256 `f7abe9f5…4aa0e9` (113935664 B) y `aarch64`
sha256 `d39274cf…6c12` (112136160 B), assets copiados byte a byte de
`v0.3.0-m21-rc2`, manifiestos `.json` firmados; gestor embebido
`termux-nix-671.d1d9f824ea4c` en el catálogo firmado; snapshots main
x86_64 `018415f7…` y aarch64 `9480d9d5…`; agregador `e7b06647…`; pin
`pins/termux-nix-v0.3.0-m21.json`. `v0.2.2-m20` (y `v0.2.1-m19`) se conservan
intactos como releases anteriores; `v0.3.0-m21-rc2` permanece como
prerelease histórica.

- **M21 (evidencia):** matriz enfocada `m21-proot-matrix.yml`
  **`50933022941` success**: NDK shims; emulador Android x86_64 4 KiB
  (`repofull` RC2, 5 fuentes `FAILS=0`); Termux Runtime Fast + SELinux
  simulado x86_64 (39 PASS, 0 FAIL/SKIP, `ns-fast-selinux-sim` 24 PASS,
  hardlink `VERIFIED_SIMULATION`); MicroVM aarch64 con SELinux enforcing
  desde boot, exec 20/20, Nix `PASS=26 FAIL=0` y corpus con hardlink
  `VERIFIED_KERNEL`. Evidencia en `docs/evidence/m21-final-2026-12-21.json`
  y `.md`. **Límite:** teléfono físico aarch64 (B6) desconectado durante la
  sesión; M21 queda validado funcionalmente en matriz equivalente, no en
  teléfono; diferencias de kernel/política del fabricante documentadas en
  la evidencia y en `docs/releases/v0.3.0-m21.md`.

- **M20 (evidencia):** gate de migración real m19→m20 en AVD x86_64
  `android-emulator` **`50466827062` success `FAILS=0`** (86 PASS, 0 FAIL,
  2 SKIP; log `docs/evidence/m20/uxmigration-50466827062.log`), `lint`
  **`50467944615`** success, `publish` x86_64 **`50468934674`** y aarch64
  **`50468937386`** success completos (validate, publish firmado, Pages y
  `verify` con sustitución real `require-sigs=true`). Incluye B1/B2,
  migración m19→m20 por Pages oficial sin staging, preservación de
  HOME/store/generaciones/lockfile/nix.conf, doctor/reconcile, Vim reparado,
  `pkg remove`/`rollback` y plantillas `nix flake init`.
  Límites: teléfono físico aarch64 desconectado a propósito (B6, sin PASS
  físico m20); 16 KiB emulado x86_64 bloqueado por bug de kernel/emulador
  (B22) y no bloquea la release 4 KiB.

Historial de validación m19/m18 (release `v0.2.1-m19`, bootstraps `m19`
`x86_64` `eeebbea2…825f` / `aarch64` `65e1d4c9…c216`; `m18` validado en
teléfono físico): catálogo completo 3064/3064 y binary cache firmada;
validado de punta a punta en AVD/CI y **teléfono físico aarch64** con
M13–M16 verificados con límites:

- M13 validado en AVD x86_64 con bootstrap m19 (`mode=full` **`50247576991`
  success `FAILS=0`**, 193 PASS, 2 SKIP; log
  `docs/evidence/m19/full-50247576991.log`; el intento previo `50244981877`
  falló 1 aserción de restauración Fase E por una carrera del motor tras
  SIGKILL, corregida en `scripts/termux-nix-activate` con tests; histórico m18
  `50153305530`, `FAILS=0`, fase D v1→v2/conffiles/migración/GC/concurrencia)
  y **en teléfono físico aarch64
  SM-G781U** (Android 13 SDK 33, aarch64, SELinux Enforcing por adb shell,
  Seccomp 2, PAGE_SIZE 4096): bootstrap m18 aarch64 `2d9bb67e…1094` por swap
  firmado (prefijo anterior `usr-n`, home conservado);
  `dev/device-validate-m13.sh --with-interrupt` **`RESULTADO: FAILS=0`** (63
  PASS, 1 SKIP SELinux por permisos de app; log, bench y sonda archivados en
  `docs/evidence/m18/`) con pkg update/install/remove/
  rollback, nix profile add/remove/rollback, pkg rollback ripgrep, upgrade
  no-op, perfil adicional, GC, `nix profile upgrade --all` compartido (rc=0,
  sin actualizaciones pendientes), firmas de caché (`nix store verify
  --sigs-needed 1` hello/ripgrep/jq), flake remoto `tarball+https` con
  `narHash` y jq firmado, SIGKILL de `pkg install git` + recuperación y
  `nix-store --verify --check-contents`; sonda syscall archivada en
  `docs/evidence/m18/syscall-probe.json`. Límite: el upgrade real v1→v2 sobre
  perfil compartido se verificó en AVD (`50153305530`/`50247576991`); en
  teléfono fue `nix profile upgrade --all` no-op.
- Rendimiento AVD x86_64 con bootstrap **m19** (`mode=bench` `50244985688`,
  `BENCH OK`): `pkg_update` 3.847 s, `pkg_install_hello_cold` 7.857 s
  (`maint_pre` 1.454 + `maint_post` 1.371), `pkg_install_ripgrep_cold`
  4.117 s (`plan` 0.505/`delta_scan` 0.509/`link` 0.737/`compact` 0.228),
  `pkg_remove_ripgrep` 3.025 s, `pkg_rollback` 2.322 s,
  `nix_profile_add_ripgrep` 2.447 s, `activation_noop` 0.201 s,
  `pkg_upgrade_noop` 0.347/0.341 s, `nix_store_gc` 0.162 s, perfil grande
  (117 paquetes, neovim 7.579 s) y fixture v1/v2 (4.396/2.416 s); mejora
  frente a m18 (`hello_cold` 8.202→7.857 s, `ripgrep_cold` 6.565→4.117 s,
  `profile add` 4.697→2.447 s, `rollback` 5.235→2.322 s). **Benchmark físico
  m18 `BENCH OK`** (teléfono, scripts del bootstrap m18 sin optimizaciones
  `5731c56`): `pkg_update` 5.119 s, `hello_cold` 27.446 s, `ripgrep_cold`
  25.740 s, `git_deps_cold` 26.050 s, `pkg_upgrade_noop` 2.459/2.434 s,
  `resolve_flake_hello` 0.231 s, `pkg_reinstall_hello` 10.930 s,
  `remove_ripgrep` 25.130 s, `ripgrep_warm` 25.684 s, `remove_hello`
  24.319 s, `pkg_rollback` 21.135 s, `nix_profile_add_ripgrep` 20.657 s,
  `activation_activate/noop` 1.540/1.539 s (`noop_check` 1.001/0.998 s),
  `nix_store_gc` 0.596 s. Benchmark m19 en teléfono BLOQUEADO por dispositivo
  desconectado.
- Histórico M20/M21: `s2-ripgrep` y `s2-zlib` eran `verified-s2` solo en
  x86_64 4 KiB; el estado M22 vigente (12 paquetes y bindings multiarch)
  está en la sección del candidato M22 y en `docs/M22-REPORT.md`. `s2-ripgrep`:
  `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54…`, `recipeHash 0d1642a1…`, `transformHash
  23f1f0de…`; build `50218401752`, P1 `50220527508`, `s2-package`
  `50222568419` success (`bindingMatches=true`). `s2-zlib`:
  `i1wq6hq6…-termux-s2-zlib-1.4-x86_64`, `narHash sha256:0fgf8m0g…`,
  `recipeHash 83c85d74…`, `transformHash 23f1f0de…`; build `50222568419`,
  P1 funcional publicado **`50240735426` `FAILS=0`** (log
  `docs/evidence/m19/s2-p1-zlib-50240735426.log`), `s2-package`
  **`50242401836` success** (`bindingMatches=true`, `bindingMismatches=[]`);
  crítico modo B APROBAR (condiciones aplicadas en `12a0888`). Snapshot
  final x86_64 `9ae1aa95…` expone ambos; `mode=s2` m19 `50244994748`
  `FAILS=0`. Patchelf 0.19.3 `38861b17…`/`3acab15a…`; aarch64/16 KiB sin
  evidencia (`static:autonomous`).
- M15 validado en AVD x86_64 exclusivamente desde el flake publicado
  (`tarball+https`): `50198793747`, `50202722848`/`50209211898` (Python),
  `50229981149` y **m19 `50244989868` success `FAILS=0`** (snapshot final
  `9ae1aa95…`, `termuxpkgsSha256=06b47de1…`; log
  `docs/evidence/m19/m15-50244989868.log`): C/C++/Autotools/CMake/Meson/
  Python y **Rust/Cargo, Go, Node.js y Java/OpenJDK 21 y 17** reales con
  ELF/RUNPATH/wrapper y sin `.deb` nuevos; **`npm` 12.2.3 del flake publicado
  validado** (`--version`, instalación offline `ms 2.1.3` y ejecución con
  node `npm-ms-ok`). M15/16 KiB en teléfono y aarch64 en AVD pendientes
  (teléfono desconectado al cierre).
- M16 flake remoto agregador multiarch: **`remote-flake` `50219656058`
  success `FAILS=0 SKIPS=0`** (agregador `4ffa70a3…`, `git+https`, par
  `ruff 0.17.7`/`0.17.8`, auditoría de retención) y **AVD `mode=remote`
  `50246023583` success `FAILS=0`** con bootstrap m19 y el agregador final
  `50b7fa7e…` (snapshots `9ae1aa95…`/`1773173c…`: latest/tarball sha256,
  metadata/archive/show --all-systems, hello build+ejecución+firma,
  `flake.lock` de proyecto externo; log `docs/evidence/m19/m16-50246023583.log`).
  B13/B14 siguen abiertos como infraestructura (sin GC automático de NAR
  huérfanos).
- Android 15/16 KiB: fallback `run-as` validado (`50205220141`, `FAILS=0`,
  `PAGE_SIZE=16384`, eval local, SKIP de red). APK master `e2b18af…`
  build/verificado `50216747519`; smoke **`50217694942` success `FAILS=0`**
  (APK verificada, `PAGE_SIZE=16384`, `manual=0`, Nix 2.36, prefetch local,
  copy firmado de hello desde cache y ejecución, flake search); `mode=full`
  master **`50241988373`** (6144 MB + asentamiento + `-show-kernel`):
  **69 PASS** Fases A/B/C y luego **kernel BUG** `mm/internal.h:1340` en
  `vma_expand` ← `setup_arg_pages` ← `load_elf_binary` ← `execve` de `bash`
  en `nix flake check local trivial` (kernel emulado 6.6.50-android15
  `page_shift=14`; evidencia `docs/evidence/16k/`; con 3072 MB `50241136261`
  murió por `lmkd`); `50219448508` HTTP 429 Maven Central (externo). APK
  oficial v0.118.3 y aarch64 real 16 KiB pendientes upstream (B22); no se
  declara PASS del full completo ni store inmutable en 16 KiB.
- Catálogo x86_64 (B16): **completo, 3064/3064 expuestos, 0 gaps** (0 lotes;
  `ci/catalog-batches-x86_64.tsv` regenerado en `dfc55c9`, solo cabecera;
  snapshot final x86_64 `9ae1aa95…`, `publish` `50243360464` success,
  `generated 2026-12-18T06:54:37Z`; aarch64 `1773173c…`, `publish`
  `50230012487`). Cola final de lotes focalizados publicada: `50232435481`,
  `50234397855`, `50236453407`, `50239021113`, `50240633849`, `50241902982`
  y `50242999370` (todos `catalog` success; publicaciones `50233745634`…`50243360464`
  success). Histórico: lote 10 `50231006292`/`publish` `50232311147`/`748474fd…`
  dejó 2869/195/5; antes 2549/515/13, 2589/475/12, 2466/598/15 y auditoría
  inicial 2410/654/17. `octomap-static` sigue convertido pero no instalable
  aparte por la restricción de versión de `octomap` (no es gap del flake).
- Teléfono físico aarch64: **validado m18** (ver M13 arriba; evidencia cruda
  en `docs/evidence/m18/`); el usuario lo desconecta a propósito. Al cierre
  `adb devices -l` vacío y `tx: no hay dispositivo adb online` (06:27Z,
  `docs/evidence/m18/phone-unavailable-2026-12-18.log`): B6
  (`scripts/device-validate.sh`), M15/16 KiB y benchmark m19 en teléfono
  quedan **BLOQUEADOS por hardware no disponible** (comando exacto en
  `BLOCKERS.md` B6). Límite: upgrade real v1→v2 sobre perfil compartido
  solo en AVD. La decisión 2026-12-08
  de dejarlo fuera de alcance quedó sustituida por la de 2026-12-13/14
  (prioritario como referencia de SELinux/seccomp, con validación por defecto
  en AVD CI).

Detalle y límites exactos: `HANDOFF.md` («Estado vigente»), `BLOCKERS.md`,
`docs/TESTING-RESULTS.md`, `docs/ANDROID-VALIDATION.md` y
`docs/TESTING-MATRIX.md`. Lo verificado de M10.1 se conserva abajo como base
histórica del producto:

- Nix **2.36.0** compila y enlaza para Bionic; el store vive en
  `$PREFIX/nix/store` (sin `/nix`, sin root). Evaluador, derivaciones,
  perfiles, generaciones, rollback, GC, export/import NAR, binary cache
  firmada y sustitución funcionan en Termux Runtime x86_64.
- Recetas de termux-packages (`libblake3`, `libgc` con C++ y `nix`) verdes en
  CI x86_64 y aarch64; los `.deb` se publican en el Release `nix-debs`.
- Catálogos `main` completos convertidos: x86_64 (3056 paquetes) y aarch64
  (3061), con checkpoint por huella y sincronización periódica.
- Binary cache HTTP plana completa y auditada en ambas arquitecturas:
  narinfos firmados con la clave de producción en GitHub Pages y NAR
  individuales en Releases, consumible con `require-sigs` sin descargar el
  catálogo completo.
- Bootstrap independiente `usr-n` (prefijo completo con Nix, store, perfil,
  configuración, catálogo y `bin/pkg`), instalable con swap atómico y
  rollback; `pkg` nativo con update, upgrade, install, remove, reinstall,
  rollback, search, info, files y clean.
- Activación por generaciones en `$PREFIX` con conffiles a 3 vías, journal y
  rollback, validada en Termux Runtime y DroidLoom x86_64 (Android real
  emulado). Transacciones completas: snapshot y rollback de efectos de
  scripts de mantenimiento y de update-alternatives (incl. interrupción).
- Confianza de extremo a extremo: índice APT verificado contra el
  InRelease firmado, catálogo y manifiestos firmados (verificación
  obligatoria en cliente, sin excepciones), SHA256 fijados en CI.
- El propio Nix, libblake3 y termux-nix están en el catálogo como
  paquetes propios: `pkg upgrade nix` entre builds reales de CI,
  demostrado con rollback. Excepción conocida: `octomap-static` está
  convertido pero no instalable (su dependencia `octomap (= 1.10.1)`
  no existe en el índice actual, que trae 2.0.1; la instalación lo
  rechaza con la violación explícita en vez de degradar).
- Catálogo como flake moderno (`termux`): `nix search termux …`, `nix build
  termux#hello`, `nix profile add termux#…`, `nix shell` y `nix run`
  reutilizan los store paths de la binary cache firmada sin descargar `.deb`
  en evaluación ni reconstruir (M12; `docs/FLAKE-DESIGN.md`). Registro local
  `termux` en el bootstrap; la sincronización del flake va firmada con
  `pkg update`.
- CI focalizada: `build.yml` (arch/packages/eval_only, caches por receta),
  `catalog.yml` (arch/packages canario con `build-catalog.sh --package`),
  `flake-eval.yml`, `scripts/impact.py` + `scripts/ci-plan.py` y toolchain
  fijado por revisión/digest (`ci/termux-packages.rev`, `ci/toolchain.conf`);
  el teléfono y el AVD validan la matriz funcional cuando corresponde
  (`docs/CI-PIPELINE.md`).
- M13 (validado en AVD x86_64, ver arriba; detalle histórico M10.1): `pkg` y
  `nix profile` comparten el perfil por defecto
  (`$HOME/.nix-profile` → `$PREFIX/nix/var/nix/profiles/default`);
  `pkg install/remove/upgrade/rollback` usan la CLI nativa `nix profile`
  conservando procedencia del flake (`termux#...`), el parche 0008 serializa
  con `<profile>.lock` y el hook `termux-nix-profile-hook` activa en `$PREFIX`
  tras un `nix profile` directo. `pkg update` es transaccional: verifica un
  `snapshot.json` firmado que ata catálogo + flake + manifiesto y activa el
  snapshot con un único cambio atómico (`current`), con snapshots históricos
  archivados en el Release `catalog-snapshots` (`docs/PROFILE-MIGRATION.md`,
  `docs/PATCHES.md`).
- M14/M15/M16 (validados con los límites de arriba): clasificador estático y
  S2 reproducible con patchelf fijado, binding y `s2-ripgrep` `verified-s2`
  x86_64 (`scripts/classify-autonomy.py`, `scripts/s2-adapt.py`,
  `s2/packages.json`, `docs/S2-AUTONOMY.md`, `docs/S2-PACKAGES.md`), biblioteca
  `termuxpkgs` (`stdenv`/`mkDerivation`/`mkShell`/overlays/fetchers) en el
  flake publicado (`templates.default/cxx/autotools/cmake/meson/python` y
  Rust/Go/Node/Java validadas en `mode=m15` `50229981149`; `docs/TERMUXPKGS.md`),
  flake remoto agregador multiarch validado `50219656058`
  (`docs/REMOTE-FLAKE.md`), matriz de compatibilidad y de pruebas P0/P1/P2
  (`docs/COMPATIBILITY.md`, `docs/TESTING-MATRIX.md`), y validación Android
  nivel 2 + benchmarks reales (`ci/android-full.sh`, `ci/android-bench.sh`,
  `docs/ANDROID-VALIDATION.md`).

Pendiente real al cierre (2026-12-18): B6 (medición dedicada de shebang/paths
largos) y M15/16 KiB/benchmark m19 en teléfono físico quedan **BLOQUEADOS por
hardware no disponible** (el usuario desconecta el teléfono; evidencia literal
en `docs/evidence/m18/phone-unavailable-2026-12-18.log`, comando de reanudación
en `BLOCKERS.md` B6); Android 15/16 KiB: flujo normal con APK oficial v0.118.3
y aarch64 real pendientes upstream B22 (APK master smoke `50217694942` PASS y
`mode=full` 69 PASS A/B/C con **kernel BUG** `mm/internal.h:1340` en
`vma_expand`/`setup_arg_pages` sobre kernel emulado 6.6.50-android15
`page_shift=14`, evidencia en `docs/evidence/16k/`; no PASS del full completo);
Histórico M20/M21: S2 `verified-s2` solo x86_64 4 KiB (estado M22 en
`docs/M22-REPORT.md`);
aarch64 en AVD y M15/16 KiB en teléfono pendientes; rendimiento de `pkg
install` cold y `nix profile add` (benchmark físico m18 más lento que AVD;
bootstrap m19 mide la mejora en AVD; el teléfono conserva evidencia m18).

## M20 (corte 2026-12-18; evidencia parcial, sin sobreprometer)

Trabajo M20 integrado en `main` `789c24c`, rebasado documentalmente sobre
`main` `3028358` (incluye `6ac84b9`, `69f8dca`, `f20c3e2`, `488e68c`,
`60ddd35`, `69d2f9b`, `df8bf28`, `a16b065`, `b431e14` y
`5192c97`/`2296255`/`86bc1ad`/`6451d7a`/`3def2d1`/`1268064`/`3028358` con
canarios AVD reales y lote S2) y documentado en
[`docs/M20-ECOSYSTEM.md`](docs/M20-ECOSYSTEM.md) y
[`docs/evidence/m20/README.md`](docs/evidence/m20/README.md). Lo verificado y
lo pendiente se separan explícitamente:

- **S2 Fase A**: `scripts/s2-plan.py` (planificador determinista por lotes con
  `unresolvedDeps`, sin inventar `verified-s2` ni escribir la receta),
  `scripts/s2-align.py` (alineación `PT_LOAD` 16 KiB opt-in), `s2/candidates.json`
  (21 candidatos) y opciones `--candidates`/`--candidates-csv` en
  `ci/s2-canaries.sh`; `classify-autonomy.py`, `s2-adapt.py` y `s2-build.py`
  siguen intactos y **no hay `verified-s2` nuevos** (solo `s2-ripgrep` y
  `s2-zlib` x86_64 4 KiB).
- **Lote S2 estático M20**: `ci/s2-canaries.sh` default ampliado a **19
  canarios** (13 base + `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`,
  `bzip2`); `flake-eval` `50401753095` success (x86_64 y aarch64):
  clasificación **19/19** en ambas: 0 `autonomous`, 6 `path-adaptable`
  (`ripgrep`, `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8
  `rebuild-required` (`hello`, `libiconv`, `openssl`, `python`, `zstd`,
  `gzip`, `coreutils`, `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`,
  `neovim`); `verified-s2` existentes intactos, sin recetas/verificaciones
  nuevas; JSON `docs/evidence/m20/s2-canaries-*-50401753095.json`.
- **Canarios AVD `mode=canaries` `50404236566`** (sobre `3028358`, bootstrap
  m19, APK release v0.118.3, AVD x86_64 API33 4 KiB, `release_tag=m19`):
  **success**. `canaries-x86_64-50404236566.log`: **57 PASS, 0 FAIL, 1 SKIP**
  (`RESULTADO: FAILS=0`); `canaries-evidence.json` 22 canarios/8 familias,
  **22/22 executable PASS**, **21/21 functional PASS**, `nano` functional
  SKIP honesto. Carga real de bibliotecas con ctypes/`/proc/self/maps`/
  `LD_DEBUG` (libiconv/openssl/zlib) y operaciones reales por canario; preflight
  de confianza OK y `nix build --max-jobs 0` de outPaths publicados; `pkg
  update` snapshot `9ae1aa95…` 3067 paquetes. Validación local con checkpoint
  recuperado x86, `catalog.tsv`, índice x86 y `--evidence`: rc=0, ok=true,
  errors=0, contradictions=0; `functional=20`, `executable=1` (nano),
  `autonomous-verified=2` (`ripgrep`, `zlib`), `installable=3040`,
  `incompatible=1` (`octomap-static`), `published=0`, total 3064. Evidencia
  `docs/evidence/m20/canaries-x86_64-50404236566.log`,
  `canaries-evidence.json`, `canaries-logs.tar.gz`,
  `validate-canaries-x86_64.json`. Run previo `50401482262` 18 PASS/4 FAIL
  (`libiconv`, `cmake`, `vim`, `neovim`) corregido en `1268064`/`3028358`;
  histórico, no PASS.
- **Validador de catálogo y recovery de deps legacy**: `scripts/validate-catalog.py`
  con capas `published`/`installable`/`executable`/`functional`/
  `autonomous-verified`/`incompatible`/`partial`, `catalog/canaries.json`
  (8 familias, 29 canarios) y `catalog/known-issues.json` (`octomap-static`);
  corrida focalizada real x86_64 (`27 installable + 2 autonomous-verified`,
  rc=0) y aarch64 (`27 installable + 2 published`, rc=0, 0
  autonomous-verified). La completa x86_64 previa dio rc=1 fail-closed con
  `errors=17` legacy. `scripts/recover-catalog-deps.py` + 30 tests OK (crítico
  APROBAR, integrado en `b431e14`) recupera deps con el `catalog.json` de
  `termux-flake.tar.gz` publicado sin rebuild: x86_64 1301 legacy + 3 stale
  (`asciidoc`/`mycli`/`python-ctranslate2`) ⇒ **0 errores, 3061 installable,
  1 incompatible (`octomap-static`), 2 autonomous-verified, 0 published**;
  aarch64 con `--fallback-flake-tar` x86 y `--skip-fallback-conflicts` recupera
  152 (144 legacy + 8 completos) ⇒ **0 errores, 3067 installable, 1
  incompatible, 1 published (`gitea` por conflicto real catalog-tsv 28.5.0 vs
  fallback/checkpoint 28.4.0)**. Sin publicar; método y hashes en
  `docs/CATALOG-SYNC.md`.
- **Compatibilidad externa**: `scripts/compat-audit.py` (auditoría estática
  fail-closed de derivaciones JSON Nix 2.36 y store paths) probado solo con
  tests locales Python (sin Nix real ni build/AVD); no se declara
  compatibilidad verificada de nixpkgs externo. Ver
  `docs/EXTERNAL-COMPATIBILITY.md` (incluye el límite de rutas pegadas a
  bandera como `-I/bin/sh`).
- **B6 / teléfono**: `scripts/device-validate.sh` con sonda `execve` directo
  desde `python3` + control negativo, `SHEBANG_LIMIT`, `SHEBANG_STORE` real o
  simulado y procedimiento TX sin `run-as` (`dev/device-next-steps.md`); **B6
  sigue BLOQUEADO por hardware no disponible** (`tx status` offline), sin
  medición nueva en teléfono.
- **Transacción**: `TERMUX_NIX_FAULT_AT` con 13 puntos de fallo determinista en
  `scripts/termux-nix-activate` y tests Python+Bash (`FaultInjectionTests`);
  8 fallos Bash preexistentes de `NoopFastPathTests` se reportan comparados
  contra baseline `73afef8`, no se ocultan.
- **16 KiB**: workflow con `api_level` decimal 1–99 (p. ej. `36.1`),
  `kernel=`/`fingerprint=` en `pagesize.log`, `Collect evidence` y step
  fail-closed de kernel BUG/panic/lmkd. Runs: `50363603389` failure de
  entorno (`/data` ~800 MB; logcat con 4 líneas de `hasReadColorBufferDma`);
  `50365998007` failure de entorno/emulador por assert
  `mapper.ranchu: Assertion failed: !rcEnc->featureInfo()->hasReadColorBufferDma`
  y `Broken pipe (32)` al instalar; `50368296283` flags de features overridden
  disabled, persiste assert y `AVD_TARGET=unknown` (causa probable
  `cmdline-tools` rev 12.0; fix `488e68c`); `50371149105` cmdline-tools 24.0,
  target `android-36.1` y `/data` 5.8G/4.8G libres pero assert persistente y
  crash-loop de `system_server` (mitigación SystemUI deshabilitada/esperas/
  cache v4 en `69d2f9b`). **`50373734861`** (sobre `69d2f9b`): arrancó con
  `PAGE_SIZE=16384`, kernel `6.12.38`, sdk=36/release=16, cmdline-tools 24.0,
  `AVD_TARGET=target=android-36.1`, sysdir correcto, `/data` 5.8G/4.7G libres,
  `SYSTEMUI_DISABLED=1`, `SYSTEM_STABLE=1`, `SYSCE_AVAILABLE=true`, `adb
  install` intento 1 `Success`, pagesize/Nix 2.36/ELF>=16 KiB PASS; `full.log`
  **69 PASS, 0 FAIL** hasta `nix store gc`/nano/hello y cuelgue en `nix flake
  check local trivial` por WARNING kernel `maple_tree.h:748`
  (`commit_merge`/`vma_shrink`/`expand_downwards`, `execve` de `bash`, PID
  28010), **timeout 124, NO PASS**; `logcat.txt` con 1 assert
  `mapper.ranchu`/`hasReadColorBufferDma` temprano (scan fail-closed rc=1);
  sin kernel BUG/panic; no es fallo de Nix/Termux Nix. **Cierre B22**: la
  emulación x86_64 16 KiB sigue defectuosa en el kernel (BUG/panic 6.6.50
  API35; WARNING `maple_tree.h:748` + timeout 6.12.38 API36.1), **no bloquea
  la release 4 KiB**; APK oficial v0.118.3 y aarch64 físico 16 KiB pendientes
  upstream; no hay PASS 16 KiB. Evidencia: `full-50373734861.log`,
  `pagesize-16k-50373734861.log`, `avd-config-50373734861.log`,
  `termux-install-50373734861.log`, `interim-16k-50373734861.txt` y runs
  previos en `docs/evidence/m20/`.
- **Alcanzabilidad dry-run**: `scripts/cache-reachability.py` (sin borrado:
  `dry_run=true`, `delete_capable=false`, tar anti-DoS, agregador/pins
  protegidos). Corrida real con 3 índices y 9971 assets: 9966 store paths
  protegidos, 0 NAR huérfanos, 0 candidatos; resumen en
  `docs/evidence/m20/cache-reachability-dry-run.json`.
- **CI al corte**: `lint` **`50404227483` success** sobre `3028358`; `lint`
  **`50398577443` success** sobre `b431e14`; `lint` **`50401476137` success**
  sobre `6451d7a`; `lint` **`50401753200` success** sobre `3def2d1`;
  `flake-eval` **`50401753095` success** (x86_64 y aarch64; lote S2 de 19
  canarios); `catalog` `50401475899` success sin builds (catalog skipped);
  `android-emulator` canaries **`50404236566` success**. Histórico: `lint`
  `50363543873` failure solo por umbral RSS (`66992KB` vs `65536KB`),
  corregido en `6ac84b9` (cota 160 MiB, parche `54cfd4e`; `50364392000`
  success); `50365987903` success `69f8dca`; `50368287729` success `f20c3e2`;
  `50373726438` success `69d2f9b`; `50371138721` sin resultado final
  informado; runs `013f9b6` success sin relanzar. Recovery machine-readable
  `docs/evidence/m20/report-x86_64.json` y `report-aarch64-summary.json`.
  **Pendiente**: release consolidada y Native UX pendientes de integrar (no
  declarar); B6 sigue bloqueado (`tx status` offline); B22 16 KiB emulado sin
  PASS (emulación x86_64 defectuosa en kernel; no bloquea release 4 KiB) y
  aarch64 físico/APK oficial pendientes upstream; `verified-s2` sin cambios;
  no se borran ni automatizan NAR.

Los builds lentos (Nix completo, aarch64) corren en **GitHub Actions**
(`.github/workflows/build.yml`, contenedor oficial de termux-packages); en
local solo se hacen pruebas rápidas.

## Documentación

| Documento | Contenido |
| --- | --- |
| [Guía web](https://leonisaurov.github.io/termux-nix/) | qué es el proyecto, estado real y cómo cambiar a Nix |
| [`HANDOFF.md`](HANDOFF.md) | **punto de entrada para retomar**: di «prosigue» |
| [`RESEARCH.md`](RESEARCH.md) | auditoría, referencias fijadas, evidencia del build y del store |
| [`PLAN.md`](PLAN.md) | plan maestro por fases, gates y riesgos |
| [`DEPENDENCIES.md`](DEPENDENCIES.md) | grafo de dependencias y disponibilidad en Termux |
| [`PACKAGE-CONVERSION.md`](PACKAGE-CONVERSION.md) | estrategias Termux `.deb` → Nix store |
| [`BOOTSTRAP-DESIGN.md`](BOOTSTRAP-DESIGN.md) | diseño del bootstrap Nix para Termux |
| [`TESTING.md`](TESTING.md) | matriz de pruebas por niveles de evidencia |
| [`PROGRESS.md`](PROGRESS.md) | bitácora verificable de sesiones |
| [`docs/PATCHES.md`](docs/PATCHES.md) | parches de port y causa raíz |
| [`docs/PROFILE-MIGRATION.md`](docs/PROFILE-MIGRATION.md) | M13: perfil compartido `pkg` ↔ `nix profile`, hook y migración |
| [`docs/FLAKE-DESIGN.md`](docs/FLAKE-DESIGN.md) | flake perezoso, snapshots firmados y `termuxpkgs` |
| [`docs/TERMUXPKGS.md`](docs/TERMUXPKGS.md) | M15: `stdenv`, `mkDerivation`, `mkShell`, overlays y toolchain |
| [`docs/S2-AUTONOMY.md`](docs/S2-AUTONOMY.md) | M14: clasificación y estrategia de paquetes autónomos |
| [`docs/S2-PACKAGES.md`](docs/S2-PACKAGES.md) | S2: derivaciones reproducibles en catálogo y flake |
| [`docs/REMOTE-FLAKE.md`](docs/REMOTE-FLAKE.md) | M16: flake remoto oficial multiarch y pins |
| [`docs/CATALOG-SYNC.md`](docs/CATALOG-SYNC.md) | B16: brecha catálogo→flake y lotes focalizados |
| [`docs/COMPATIBILITY.md`](docs/COMPATIBILITY.md) | M16: auditoría de compatibilidad con Nix 2.36 |
| [`docs/TESTING-MATRIX.md`](docs/TESTING-MATRIX.md) | matriz de pruebas P0/P1/P2 y selección por impacto |
| [`docs/ANDROID-VALIDATION.md`](docs/ANDROID-VALIDATION.md) | validación nivel 2 y benchmarks en AVD |
| [`docs/M20-ECOSYSTEM.md`](docs/M20-ECOSYSTEM.md) | M20: S2 Fase A, validador de catálogo, compat externa, B6 TX, transacción, 16 KiB y dry-run de cache |
| [`docs/evidence/m20/README.md`](docs/evidence/m20/README.md) | evidencia M20: informes de canarios x86_64/aarch64, resumen full y dry-run, estado CI |
| [`docs/adr/`](docs/adr/) | decisiones arquitectónicas |

## Restricciones

Ver [`AGENTS.md`](AGENTS.md). Resumen: plataforma Termux oficial, Nix y
dependencias en Android/Bionic, paquetes del catálogo compatibles con Termux,
sin glibc como sustituto, sin PRoot/chroot/QEMU/Docker/VM en el producto, sin
root, sin app propia, sin wrappers de APT presentados como port, sin nixpkgs
GNU/Linux como sustituto del ecosistema Termux.

Termux Runtime (`dev/`) es solo el laboratorio de desarrollo; el destino es
Android real con Termux oficial.

## Licencia

GPL-3.0-or-later para este proyecto. Nix es LGPL-2.1; cada paquete de Termux
conserva su licencia. Ver [`LICENSE`](LICENSE).
