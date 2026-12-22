# ADR 0011 — Registro flake y nix.conf unificados; sync de fuentes transaccional

- **Fecha:** 2026-12-22
- **Estado:** aceptada (P0.B)
- **Contexto:** E3 (`write_flake_registry` borraba todo `termux-*`;
  `write_source_flake_registry` borraba termux/templates y el resto de
  fuentes; el último escritor ganaba) y E4 (`repo_conf_upsert_substituter`
  solo escribía `$NIX_ROOT/etc/nix.conf`, mientras `nix` nativo sin
  `NIX_CONF_DIR` lee `$PREFIX/etc/nix/nix.conf`). Además `pkg update`
  instalaba catálogo/flake por fuente directamente sobre el estado vivo antes
  de verificar el flake y ocultaba fallos con `|| true`.

## Decisión

1. `_flake_registry_write` reconstruye atómicamente el registro global desde
   el estado: siempre `termux`/`templates`, todas las fuentes habilitadas con
   snapshot/flake local válido y todas las entradas ajenas (por ID exacto,
   nunca por prefijo `termux-`). Un registro ilegible no se sobrescribe.
   `write_flake_registry`/`write_source_flake_registry` son vistas del mismo
   escritor; al escribir un temporal en `pkg_update` se lee el registro
   canónico previo.
2. `_repo_conf_render` calcula la unión deduplicada de substituters del cierre
   de fuentes activas y escribe un único bloque gestionado en **ambos**
   `nix.conf` (`$NIX_ROOT/etc/nix.conf` y `$PREFIX/etc/nix/nix.conf`),
   preservando líneas/opciones ajenas, `substituters`, `trusted-public-keys` y
   `require-sigs=true`. Nunca sustituye main por una fuente opt-in. Es
   idempotente byte a byte tras `ensure_flake_conf`.
3. `pkg update` ejecuta un stage completo de todas las fuentes habilitadas
   (`catalog`+firma, flake tarball+firma, tar seguro, `flake.lock` sin inputs,
   correspondencia exacta `packages.tsv` ↔ `catalog-<arch>.tsv` ↔
   `catalog.json`) **antes** de commitear main. Cualquier fallo aborta la
   actualización y conserva el estado anterior de main, fuentes, registro y
   ambos nix.conf.
4. El commit de fuentes copia al estado vivo con backup y journal
   `.reposync.tx`; `repo_sync_recover` restaura repos/registro/configs si una
   ejecución se interrumpe. `repo_enable` restaura registro/substituter desde
   el snapshot local sin update; `repo_disable` retira solo su ID.
5. El alias temporal de usuario de `nix registry add` (p. ej.
   `nix registry add termux path:...`) vive en el registro user, no en el
   global; no se toca ni se confunde con una entrada global. Se puede retirar
   solo ese alias con `nix registry remove termux` cuando el global ya
   resuelve `termux`/`templates`.
