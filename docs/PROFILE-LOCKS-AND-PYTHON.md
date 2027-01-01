# Locks de perfil y resolución de módulos Python del perfil activo

Correcciones base independientes de Recipe v4 (mismo branch de integración,
commits separados) que evitaban cualificar Recipe v4 en Termux real.

## 1. Locks de perfil compatibles con PathLocks de Nix 2.36.0

### Mecanismo upstream (Nix 2.36.0)

`src/libstore/unix/pathlocks.cc`:

- `PathLocks::lockPaths(paths)` abre `<path>.lock` con `O_CREAT` y toma
  `flock(LOCK_EX)`.
- Tras adquirirlo hace `fstat(fd)` y solo acepta el lock si
  `st_size == 0`. Si el tamaño no es cero registra `has become stale` y
  reintenta en bucle sobre el path.
- `PathLocks::unlock()` con `setDeletion(true)` desenlaza el path y escribe
  `"d"` en el inodo viejo.

### Causa raíz verificada

Los cuatro helpers de shell escribían `"$$"` en `<profile>.lock`:

- `scripts/termux-nix` (`lock_acquire`)
- `scripts/termux-nix-profile-hook` (rama `rollback`)
- `scripts/nix-bootstrap-init` (`init_lock_acquire`)
- `scripts/termux-nix-bootstrap` (`bootstrap_lock_acquire`)

Un `nix` nativo posterior abría ese fichero no vacío y quedaba reintentando
indefinidamente esperando `st_size == 0`. Además, el parche
`packages/nix/0008-termux-profile-hook.patch` fijaba
`TERMUX_NIX_PROFILE_LOCKED=1` **antes** de llamar a
`termuxLockProfile(...)` en `CmdProfileRollback`, por lo que `lockProfile` se
saltaba la adquisición real del lock.

### Corrección

- Ningún helper escribe contenido en el lock del perfil: el fichero queda con
  tamaño 0 mientras se sujeta.
- Tras `flock`, se verifica que el descriptor abierto sigue enlazado al path
  vigente (`/proc/self/fd/N -ef <lock>`), reintentando si Nix desenlazó el
  inodo (`setDeletion`).
- Si el inodo vigente está contaminado por versiones anteriores (`size > 0`),
  se trunca **por el descriptor** (`: > /proc/self/fd/N`) manteniendo el flock
  exclusivo ya adquirido y volviendo a verificar tamaño/inodo. Nunca se borra
  un lock activo.
- El parche 0008 (revisión 5) adquiere la misma jerarquía que los helpers:
  primero `EXT_LOCK` (`.<basename(PREFIX)>.bootstrap.lock`) y después
  `<profile>.lock`; la mutación nativa no toca el perfil antes de obtener
  ambos locks. `PathLocks` expone el descriptor del lock y el parche inyecta
  en el hook ambos descriptores (`TERMUX_NIX_BOOTSTRAP_LOCKED_FD`,
  `TERMUX_NIX_PROFILE_LOCKED_FD`) con `FD_CLOEXEC` retirado, restaurando el
  entorno previo al salir.
- La herencia no se acepta por flag/path: `termux-nix`, el hook y las dos
  rutas del parche (`termuxLockProfile`/`lockProfile`) verifican que el
  descriptor abierto apunta al inodo vigente (`fstat`/`stat` dev+ino) y que
  `flock(LOCK_EX|LOCK_NB)` real funciona. Un flag sin descriptor válido se
  rechaza explícitamente en vez de omitir la adquisición. El hook valida la
  posesión real antes de omitir su lock de rollback y la reutiliza para los
  `nix profile` anidados del plan S1.
- Orden de adquisición consistente en los cuatro helpers, Nix nativo y la
  activación: `EXT_LOCK` -> `<profile>.lock` -> `lock.flock` ->
  `activate.lock`.
- **Revisión 6 (RV4-2)**: `lockProfile()` nativo usa
  `PathLocks::lockPathsRecoveringStaleContent()` para recuperar
  `<profile>.lock` contaminado solo tras obtener el `flock` exclusivo y
  verificar `dev+ino` del pathname vigente (truncado por descriptor con
  `ftruncate`; nunca toca el lock activo de otro proceso). Los retornos de
  `lockFile()` se reintentan hasta obtener el lock real. `TermuxProfileLocks`
  declara `extLock` antes que `profileLock` y su destructor resetea
  `profileLock` primero, de modo que `<profile>.lock` se libera y borra antes
  de soltar `EXT_LOCK` tanto en salida normal como por excepción. La
  verificación runtime incluye `native_default_contaminated_lock_{add,remove,rollback}_direct`
  sin `pkg`, `native_does_not_truncate_active_lock`,
  `native_contention_alternate_profiles_and_bootstrap` y
  `native_releases_profile_lock_before_ext_lock`.
- Tests corregidos: `tests/test_m13_profile.py` ya no espera un PID dentro de
  `default.lock`; se añaden `tests/test_profile_lock_contract.py` (incluida la
  herencia verificada y el rechazo de flags sin fd) y casos en
  `tests/test_bootstrap_prefix.py` / `tests/test_bootstrap_switch.py`.

## 2. Módulos Python del perfil activo

### Reproducción verificada

En Termux Runtime con bootstrap público v0.4.2-m22 (`ci/baseline-python-repro.sh`):

- `pkg install python-yt-dlp` falla (rc=1) en el postinst de `python-pip` con
  `ModuleNotFoundError: No module named 'pip'` (el fichero pip sí está en el
  output del paquete y en el perfil, pero el intérprete no lo busca ahí).
- `pkg install python-msgpack` termina con rc=0; el módulo existe en el output
  del paquete (`…/nix/store/sbh76…-termux-python-msgpack-…/lib/python3.14/site-packages/msgpack/__init__.py`)
  y en el perfil activo
  (`/data/data/com.termux/files/usr/lib/python3.14/site-packages/msgpack/__init__.py`),
  pero `python3 -c 'import msgpack'` falla con
  `ModuleNotFoundError: No module named 'msgpack'`.
- Diagnóstico: `sys.executable` es el enlace del perfil, pero `sys.prefix`,
  `sys.base_prefix` y `sys.exec_prefix` son el store inmutable:
  `/data/data/com.termux/files/usr/nix/store/lcq2fzhb17mfkda5jl517pqj9d9da1n0-termux-python-3.14.11-x86_64`.
  `sys.path` apunta a `…/lib/python3.14/site-packages` del store, no al
  `$PREFIX/lib/python3.14/site-packages` fusionado del perfil.

### Corrección general

`scripts/termux-nix-activate` (fast path Python y fallback bash, fresh y delta)
intercepta los intérpretes Python del perfil (`bin/python`, `bin/python3`,
`bin/python3.<minor>`):

- Se genera un wrapper gestionado en estado de termux-nix
  (`$PREFIX/nix/var/lib/termux-nix/python-wrappers/<store-python-path>/<intérprete>`),
  con un path distinto por store path real del intérprete para que una
  actualización no sobrescriba el wrapper de la generación anterior.
- El wrapper fija `PYTHONHOME=$PREFIX` solo si no estaba definido y hace
  `exec -a "$0"` del intérprete real del store, conservando el argv0 público
  (necesario para que `venv` encuentre `pyvenv.cfg` y para el flake
  registry de Python). Un `sitecustomize.py` privado en el directorio del
  wrapper retira `PYTHONHOME` y la entrada propia de `PYTHONPATH` de
  `os.environ` tras arrancar, para que subprocesos (`venv`/`ensurepip`, `pip`,
  backends) no hereden el contexto del perfil, y ajusta
  `sys._base_executable` a `$PREFIX/bin/<intérprete>` para que los entornos
  virtuales usen el prefijo fusionado (incluido `ensurepip` de
  `python-ensurepip-wheels`).
- `-I`, `-E` y `-S` se ejecutan sin inyectar variables (semántica aislada de
  Nix y de entornos virtuales), conservando también el argv0. El analizador
  de argumentos del wrapper entiende flags agrupadas (`-BS`, `-sE`, …) y
  opciones con argumento (`-W arg`/`-Warg`, `-X arg`/`-Xarg`,
  `--check-hash-based-pycs arg`) antes de `-I`/`-E`/`-S`; `-c`/`-m`, `--` y
  el primer argumento no-opción terminan el análisis. Un subproceso aislado
  lanzado desde Python del perfil no hereda `PYTHONHOME`/`PYTHONPATH` inyectados
  (el `sitecustomize` ya los retiró del entorno del proceso).
- El enlace público `$PREFIX/bin/python*` apunta al wrapper; así
  `sys.prefix` es el prefijo fusionado del perfil y `sys.path` incluye
  `$PREFIX/lib/pythonX.Y/site-packages`, con stdlib y extensiones nativas
  resueltas desde los symlinks ya activados.
- Rollback de perfil: el journal de activación guarda el enlace al wrapper
  (o el `relink` anterior) y restaura/retira exactamente igual que cualquier
  enlace gestionado. Install/remove/upgrade/rollback y cambios de versión de
  Python se cubren en `tests/test_activation.py`
  (`PythonProfileWrapperTests`).
- No se usa `pip` para instalar módulos ausentes ni se inyecta un
  `PYTHONPATH` global en builds Nix aislados.
- **Distinción de alcance**: esto es compatibilidad del perfil activo
  (`$PREFIX/bin/python*` → wrapper). La ejecución autónoma `nix run
  termux#python` usa directamente el intérprete inmutable del store:
  `sys.prefix` queda bajo `nix/store`, no ve los módulos del perfil y no
  hereda `PYTHONHOME`/`PYTHONPATH`. Es la semántica Nix esperada, no un fallo
  del wrapper. **Limitación restante**: ejecutar el binario del store por ruta
  directa (o `nix run`/`nix shell`) no obtiene la fusión del perfil; el
  wrapper solo actúa al invocar los enlaces públicos `$PREFIX/bin/python*`
  (y no puede aislar a un subproceso que ejecute el store path directo).

### Migración de perfiles mixtos v1/v2/v3/v4 y rollback (RV4-2)

`scripts/termux-nix-migrate-profile.py` valida `recipeVersion`,
`toolchainId`/`toolchainDigest` y el cierre lógico del catálogo mixto, y
registra `recipeGenerations`, `toolchain` y `catalogId` en el plan y en la
verificación. `termux-nix migrate-profile` respalda antes de mutar el perfil,
`activation.current`, `catalog.tsv(.sig)`, `snapshot.json(.sig)`, el flake
firmado y `nix.conf`; cuando el Nix soporta `--remove-element` retira y añade en
una única generación nativa, y `termux-nix migrate-profile --rollback DIR`
restaura perfil, estado de activación, catálogo, metadatos firmados y caché
(cobertura en `tests/test_profile_migration.py`).

### Evidencia CI (Termux Runtime Fast/PRoot/SELinux simulado + MicroVM enforcing)

- Run `53058542659` (commit `d3dfb80`, workflow `baseline-regressions`,
  `nix_build_run_id=53037473158` con Nix reconstruido revisión 5):
  `Termux Runtime proot`, `fast` y `fast-selinux-sim` terminaron **success**
  con **94/94** comprobaciones cada uno (`ok: true`). Entre ellas:
  - `install_test_nix`, `nix_rebuilt_binary_identity` (store
    `fqa99r8inm2inpr1wypvj6l6j00y0pqk-nix-2.36.0-termux`, marcador
    `termux-nix-build m13 revision 5 patch0008-lock-fd`, distinto del Nix
    revisión 4 del bootstrap público).
  - Perfil default activado: `native_default_remove_hello`,
    `native_default_remove_deactivated`, `pkg_install_hello_after_native`,
    `native_default_rollback`, `native_default_rollback_deactivated`,
    `pkg_install_hello_after_native_rollback`.
  - Coordinación externa y herencia:
    `native_waits_for_external_bootstrap_lock_before_mutation`,
    `native_takes_ext_lock_before_profile_lock`,
    `native_rejects_unverified_bootstrap_flag`,
    `native_rejects_unverified_inherited_flags`,
    `native_accepts_verified_inherited_profile_fd`.
  - Python: `python_grouped_BS_isolated`,
    `python_option_arg_then_I_isolated`, `python_option_arg_then_E_isolated`,
    `python_grouped_Wattach_S_isolated`,
    `python_option_arg_then_c_profile_compat`,
    `python_subprocess_isolated_no_inherit`,
    `python_subprocess_shell_env_clean`, `nix_run_python_standalone`,
    `nix_run_python_isolated_from_profile`.
  - `pkg_install_hello_contaminated` + `lock_recovered_message`,
    `native_add_after_pkg`, `native_upgrade_all`, `native_remove`,
    `native_rollback`, `native_concurrent_same_profile`,
    `pkg_install_python_ytdlp`, `python_pip_profile`, `python_import_yt_dlp`,
    `ytdlp_cli`, `python_compiled_extensions`, `python_pth_handling`,
    `venv_create`, `venv_python_prefix`, `venv_pip`,
    `venv_isolated_from_profile`, `store_python_isolated_from_profile`,
    `pkg_remove_python_ytdlp`, `pkg_rollback_restores_python`,
    `python_pip_after_rollback`, `pkg_concurrent_same_profile`,
    `external_bootstrap_lock_fails_closed` y todos los `sim_lock_*`.
- MicroVM final aarch64 SELinux enforcing (run `53058542659`, job
  `164304988205`): **success**; `RESULTADO: FAILS=0 PASS=44`;
  `BASELINE_REGRESSION_SUMMARY_JSON={"backend":"microvm-aarch64-selinux-enforcing","failed":[],"ok":true,"passed":44,"total":44}`;
  `selinux_enforcing_verified=true`, `context=u:r:untrusted_app_27:s0:c1,c256,c512,c768`,
  `enforce=1`, `enforce_boot=1`, `pty=true`, `accel=tcg`.
- `python_info` idéntico en los tres backends:
  `executable=/data/data/com.termux/files/usr/bin/python3`,
  `prefix=/data/data/com.termux/files/usr`,
  `base_prefix=/data/data/com.termux/files/usr`, con
  `/data/data/com.termux/files/usr/lib/python3.14/site-packages` en
  `sys.path`.
- Reproducción baseline previa (run `52936420291`, bootstrap público
  v0.4.2-m22): `reproduced: true`, `sys.prefix` en el store,
  `python-msgpack` presente en output y perfil pero `import msgpack` con
  `ModuleNotFoundError`; `pkg install python-yt-dlp` falló en el postinst de
  `python-pip` con `ModuleNotFoundError: No module named 'pip'`.
- Evidencia detallada (incluido MicroVM final) en
  `docs/evidence/recipe-v4-2026-12-31.md`.

### Interacción con el postinst de Python y directorios materializados

- El postinst de `python` de Termux borra
  `$PREFIX/lib/python3.14/site-packages/pip` si no detecta el estado de `dpkg`
  de `python-pip`. En un perfil Nix fusionado, `python-pip` es otro elemento
  activo: tras `maint_post`, `termux-nix-activate` restaura únicamente enlaces
  ausentes de `lib/python*/site-packages/*` que siguen perteneciendo a la
  generación activa (`restore_missing_generation_links`), sin resucitar otros
  efectos de maintenance (p. ej. enlaces gestionados por
  `update-alternatives`).
- Si un directorio registrado como `materialized` fue borrado por un script de
  mantenimiento, la activación/delta lo recrea como enlace en vez de fallar
  al desviar un directorio inexistente (corregido en fast path Python y
  fallback bash, y en `unlink-delta`).
