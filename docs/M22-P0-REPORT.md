# M22 P0 — Informe de implementación, revisión adversarial y gate

Corte inicial: 2026-12-22. Este informe separa hechos verificados localmente,
publicaciones de candidato y validación CI. La promoción estable no se declara
hasta disponer de evidencia del gate P0.4 sobre los artefactos exactos.

## 1. Correcciones implementadas (commits `b29e17d`, `6f5903d`, `19e3619`, `0d3aa69`, `4e71118`, `1a6edda`)

| P0 | Cambio principal | Pruebas locales |
|---|---|---|
| P0.A (E2/E5) | `termux-nix-closure.py plan` como planificador S1 común: equivalencia por payload ignorando `nix-support/termux-deps`, proveedores del cierre, `Depends/Provides/Conflicts/Breaks`, versión/canal/ABI, colisiones reales; hook de perfil y `pkg` moderno/legado; sin mutar perfil ante plan fallido. Ajustes tras revisión: `FILENAME==ARGV[1]` en awk con snapshot previo vacío, `--flags` en snapshot previo, restauración del perfil si faltan herramientas, no borrar enlace visible cuando no hay generación previa, rechazo de candidatos no equivalentes de misma versión, preferencia por versión mayor y comprobación de conflictos de candidatos. | `test_closure_plan` (11), `test_m13_profile` (plan E2/E5, hook, pkg), `test_bootstrap_switch` (41) |
| P0.B (E3/E4) | `_flake_registry_write` atómico desde estado (termux/templates, fuentes habilitadas con snapshot/flake válido, entradas ajenas por ID exacto); `_repo_conf_render` unión deduplicada de substituters en `$NIX_ROOT/etc/nix.conf` y `$PREFIX/etc/nix/nix.conf` con `require-sigs=true`, idempotente; stage firmado catálogo↔flake↔lock antes de main; commit con backup/journal y recuperación fail-closed sin borrar backup si falla; validación Tar de nombres, symlinks y hardlinks antes de extraer. | `test_repo_config_tx` (4), `test_repo_sync`, `test_repo_ux`, `test_pkg_frontend`, `test_snapshot_update` |
| P0.C (E1/E6) | Adaptador nativo Python/dpkg: errores uniformes `termux-nix maint error:`, detección de fallos enmascarados, `py3compile -V/-p/-f`, rangos abiertos, bytecode optimizado `.opt-N.pyc`, `py3clean -V` con optimizados, directorios/symlinks-a-dir, `dpkg -S` relativo/glob y error sin argumentos; shims protegidos y restaurados en rollback/deactivate; PATH de mantenimiento con `$TOOL_DIR` primero. Receta v3 opt-in (`termux-recipe-v3.py`) normaliza symlinks internos/externos en artefactos nuevos con `realpath -ms` sin seguir symlinks; no toca NAR v1/v2. `gen-batch-nix` híbrido admite recetas mixtas definiendo `importDebV1/V2/V3`; `multirepo-catalog` y `repo-pilot` admiten `recipe_v3_packages` selectivos y `default.nix` mixto. | `test_maint_parity` (9), `test_recipe_v3` (6), `test_gen_batch_nix`, `test_activation`, `test_bootstrap_switch` |
| P0.D (E7/P0.4) | `ci/android-fresh-p0.sh`: HOME aislado y sentinelas, instalación bootstrap firmada real, `nix config show`/`registry list` en login sin `NIX_CONF_DIR`, primera operación `pkg install hello`, mantenimiento Python/logs sin base dpkg ficticia, `pkg update/upgrade`, `nix profile upgrade --all`, E2 Vim/Fish/Neovim/Git/ripgrep con altas nativas, E3/E4 registro/config unificados con alias user separado, disable/reenable, E5/E6 glibc/glibc-runner/binutils con `grun`, `ld.bfd` y `gencat`, `nix shell`/`nix run`, fuentes X11/root/TUR, idempotencia/GC, rollback APT/cleanup/reinstalación, fixtures negativos de mantenimiento/shims/SIGKILL y preparación con manifiesto alterado (rechazo fail-closed). Workflow `p0-fresh-gate.yml` (AVD x86_64 4 KiB + MicroVM aarch64 4 KiB con Termux base real y SELinux enforcing); retry de Pages en `pages.yml`. | `test_p0_fresh_gate` (6), `test_activation`, `test_bootstrap_prefix`, `test_repo_config_tx`; `bash -n`, `py_compile`, YAML |
| P0.E | `scripts/audit-fanout.py`, `docs/M22-P0E-IDENTITY.md`, `docs/M22-P0-AUDIT.md`; sin rediseño de identidad en hotfix. | `test_audit_fanout` (2) |
| Hotfix bootstrap | `.github/workflows/bootstrap.yml`: `release_kind` candidate/stable con guardas de inmutabilidad; comprobación de prerelease/latest vía `releases/latest` (CLI `gh release view` no expone `isLatest`). `nix-bootstrap-init`: backups únicos por ejecución, restauración/eliminación de configs creadas, escritura coordinada main/sys. | `test_bootstrap_switch` (41), `test_p0_fresh_gate` |

## 2. Revisión adversarial independiente

Dos subagentes `general` (DeepSeek free) auditaron el diff `e0b94b1..b29e17d`
sin modificar archivos. Hallazgos confirmados y disposición:

- **Corregidos**: `p0-custom` comprobado por error en registro global (es user); `profile_json` fallido ocultaba salto de prueba; `repo_sync_recover` borraba backup pese a fallo de copia; tar sin validar enlaces; receta v3 seguía symlinks existentes con `realpath -m`; default de `p0-fresh-gate` apuntaba a M21 viejo; `bootstrap.yml` usaba campo `isLatest` inexistente; `awk NR==FNR` fallaba con snapshot previo vacío; snapshot previo del hook sin `--flags`; fallo de cierre por herramientas ausentes sin rollback; limpieza en fallo sin generación previa podía dejar perfil colgante; planificador elegía candidato por path sin validar versión/identidad; conflicto de candidato con precedencia `and/or`; `parse_vrange` rechazaba rangos abiertos; `_cfile_for` ignoraba optimización; `py3clean -V` no borraba `.opt-N.pyc`; helper ausente dejaba shims sin proteger; `dpkg -S` perdía coincidencia relativa y `-S` sin args; backups fijos del bootstrap se pisaban.
- **Limitaciones aceptadas/documentadas**: interrupción SIGKILL entre las dos mutaciones internas del hook (remove/add del plan) no tiene journal propio (los fallos controlados sí revierten); si `repo_sync_recover` falla se conserva journal y backup y `pkg update` falla cerrado; el perfil S1 añade cierres completos (rendimiento a vigilar con perfiles grandes); auditar E6 en todo el catálogo no se hace localmente.

## 3. Publicación del candidato correctivo

- Release **`v0.3.1-m21`** creada como **Pre-release** (`latest` sigue
  `v0.3.0-m21`), assets firmados:
  - `bootstrap-x86_64.tar.gz` sha256
    `979b2334dd3a9c6579e925d56ec8cf18547701a0a18d41ea669e28d10f8c6035`
    (113937602 B);
  - `bootstrap-aarch64.tar.gz` sha256
    `19744323dd78ecc90f282372eb9a4eec9c51556bb0bef28b9f5bff6d9962229f`
    (112196132 B);
  - manifiestos `.json` + `.json.sig` verificados localmente con
    `keys/catalog-metadata.pub.pem` (ambos `Signature Verified Successfully`),
    `.sha256`, `termux-nix-bootstrap`, claves públicas.
  - Nota operativa: la ejecución x86_64 del workflow falló al publicar por el
    campo `isLatest` inexistente en `gh release view`; se corrigió el workflow
    y se subió el artefacto x86_64 ya validado por los pasos previos del
    propio run (`51000232335`, artifact `bootstrap-x86_64`), manteniendo la
    inmutabilidad del tag. aarch64 se publicó en `51000237785`.
- `repo-pilot` selectivo de receta v3 para `termux-glibc` (6 paquetes:
  `binutils-glibc`, `glibc-runner`, `gcc-glibc`, `clang-glibc`,
  `mangohud-glibc`, `python-pip-glibc`): publicado y verificado en Pages
  para x86_64 (`51004343639` success, 6/6 construidos, 11 paths nuevos,
  `glibc-runner` `akbj80is…` / `binutils-glibc` `p3kxi6in…`) y aarch64
  (`51006162720` success, `glibc-runner` `mxjakaam…` / `binutils-glibc`
  `x2i6ji4i…`).
  Los primeros intentos fallaron por `ln` ausente en el prefijo falso del
  runner (v3 normaliza con `ln -sfn`) y por definición incompleta de
  builders V1/V2/V3 en híbrido mixto; ambos corregidos.
- **Segundo candidato `v0.3.1-m21-rc2`** (pre-release; `latest` sigue
  `v0.3.0-m21`), commit `bf6a115`, creado tras el primer gate real que
  detectó tres bugs de producto (ver §4):
  - `bootstrap-x86_64.tar.gz` sha256
    `233bf82bc3ea7837434be05755c2e575223eee103eac2e8158b4ce9057087d2d`
    (114012166 B);
  - `bootstrap-aarch64.tar.gz` sha256
    `8679ced7df77cfc57eb72767566e0ba6b6b386437806573b138c06f4aee390b5`
    (112203252 B);
  - firmas `.json.sig` verificadas localmente con
    `keys/catalog-metadata.pub.pem` (ambas OK).
  El tag `v0.3.1-m21` no se reutiliza para bytes distintos y se conserva
  como pre-release histórica del primer candidato.
- No se ha tocado `v0.3.0-m21`, `v0.3.0-m21-rc2`, pins, snapshots ni teléfono
  físico.

## 4. Gate P0.4 y bugs encontrados en ejecución real

- Primera ejecución `p0-fresh-gate.yml` `51006484743` contra candidato
  `v0.3.1-m21`: MicroVM falló en checkout de `proot-termux` por URL completa
  (corregido a `owner/repo`, añadido job `ndk-shims` y `build-native.sh`).
  AVD x86_64 4 KiB: `RESULTADO: FAILS=43 (PASS=49)`; la cascada provino de:
  1. `py3compile` rechazaba destinos si un `.pyc` del prefijo era symlink al
     NAR del store; corregido con comprobación lógica y desenlace del symlink
     antes de escribir bytecode real en `$PREFIX` (sin mutar el store).
  2. El validador de fuentes exigía claves de `catalog.json` iguales al
     catálogo, pero `catalog.json` indexa por attr Nix (`.`→`_`) y conserva
     `aptName`; corregido por correspondencia exacta de `aptName`. Sin esto
     `termux-x11` (y fuentes con nombres con punto) bloqueaban `pkg update`.
  3. `bootstrap cleanup` no podía borrar directorios 0555 del store en el
     prefijo inactivo; corregido con `chmod u+w` solo sobre el destino
     inactivo ya validado antes de `rm -rf`.
  4. Fixtures del gate: el traceback rc=0 debe probarse como obligatorio en
     instalación fresca (en upgrade es opcional/pending por diseño P0.1);
     el fixture de rollback debía declarar prerm `py3clean`; el alta nativa
     de Fish usa su store path del catálogo porque el flake congelado de
     Pages no lo expone (el catálogo sí); se añadió prueba de pending
     opcional con reintento idempotente.
  5. Falso PASS detectado en el job MicroVM: los fallos de Fase 0 no
     incrementaban `P0_FAIL` y salían 0 con `RESULTADO: FAILS=0`; corregido
     (`bad`+`finish`, `exit` no cero) y el workflow exige
     `RESULTADO: FAILS=0 (PASS>0 SKIP=...)`.
- Validaciones positivas observadas en el mismo log del gate: HOME y
  sentinelas, `nix config show`/`registry list`, `nix shell`/`nix run`,
  bootstrap rollback real a APT y preservación de sentinelas HOME/APT.
- **Siguiente:** ejecutar `p0-fresh-gate.yml` contra `v0.3.1-m21-rc2` con el
  gate corregido (AVD x86_64 4 KiB y MicroVM aarch64 4 KiB); añadir prueba de
  migración M21 existente por canal candidato y baseline M21 con fixtures
  fijados; registrar `PASS/FAIL/SKIP` y logs.
- Añadir/ejecutar migración de una instalación M21 real por canal candidato y
  fixtures de baseline M21 fallidos según mandato consolidado §6.
- Después: M22.2 P1 S2 real x86_64/aarch64; M22.3–M22.7 y candidato
  `v0.4.0-m22-rc1` solo con gates y autorización.
