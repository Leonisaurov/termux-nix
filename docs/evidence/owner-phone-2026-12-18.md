# Validación del propietario en teléfono físico (2026-12-18)

Evidencia comunicada por el propietario en el teléfono físico aarch64
(SM-G781U, Termux Nix con bootstrap publicado m19) durante la corrección de
UX nativa. No existe RUN_ID ni log adjunto en esta nota: se registra como
observación del propietario, no como PASS de CI.

## Resultados positivos confirmados por el propietario

Con el input `termux` de la plantilla apuntando a la ruta local activa
(`$PREFIX/nix/etc/current/termux-flake`) y con la red conservadora
(`http2=false`, `http-connections=2`):

- Las dependencias del toolchain se descargaron correctamente.
- `nix develop` entró en el entorno y ejecutó el shellHook
  `termux-mkShell-ok`.
- `clang` estuvo disponible dentro del entorno.
- `nix build` finalizó correctamente.
- `result/bin/tp-c` se ejecutó y devolvió `termux-packages C OK`.
- Neovim se instaló en ~20 s y funciona; Git funciona; `nix shell`,
  `nix run` y flakes manuales con el catálogo remoto funcionan;
  `nix build` de un flake remoto generó `result/bin/hello`.

## Problemas reportados que motivan la rama `fix/m20-native-nix-ux`

- La plantilla antigua fijaba `path:/data/data/com.termux/files/usr/nix/etc/termux-flake`
  y `pkg update` eliminaba ese directorio al migrar a `current/termux-flake`:
  `nix develop`/`nix build` fallaban por ruta inexistente.
- El registro local solo tenía `termux`, no `templates`: `nix flake init`
  fallaba.
- `vim` quedaba registrado pero `vim` no aparecía: el postinst upstream exige
  `$PREFIX/bin/update-alternatives` y el shim solo existía en `$TOOL_DIR`;
  además no procesaba `--slave`.
- Advertencia `error (ignored): cannot find flake 'flake:nixpkgs' in the
  flake registries` en `nix develop` (Nix 2.36 `develop.cc` intenta
  `nixpkgs#bashInteractive`; `installable-flake.cc:nixpkgsFlakeRef` usa el
  input `nixpkgs` del proyecto o el registro).
- Enlaces colgantes en paquetes Termux (`vim/bin/rview`, `rvim`) omitidos por
  `buildenv` (`src/libstore/builtins/buildenv.cc`: `skipping dangling symlink`).

## Correcciones declarativas asociadas (rama)

- `inputs.termux.url = "flake:termux"` + registro local con `termux` y
  `templates` + ruta estable `$PREFIX/nix/etc/termux-flake` como directorio
  real sincronizado desde el snapshot (`current` es el enlace atómico).
- `inputs.nixpkgs.follows = "termux"` y alias
  `legacyPackages.<system>.bashInteractive = bash` en el flake, sin registrar
  `nixpkgs` globalmente; los `nixpkgs` explícitos se respetan.
- Configuración distribuida con `http2 = false`, `http-connections = 2`,
  timeouts y reintentos; migración no invasiva en `pkg update`/`reconcile`.
- Shim completo de `update-alternatives` instalado en `$PREFIX/bin`,
  envoltorio de enlaces reparados en el flake para `vim` y auditoría
  incremental `scripts/audit-symlinks.py`.
- `termux-nix doctor` / `reconcile` para instalaciones existentes (sin
  reinstalar ni tocar store).
