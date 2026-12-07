# ADR-0003: store de Nix dentro de Termux

- Estado: **propuesta** (pendiente de validación)
- Fecha: 2026-12-07
- Contexto: Android sin root no permite crear `/nix`. Termux tiene un
  directorio privado escribible: `$PREFIX` = `/data/data/com.termux/files/usr`.
  Nix 2.36 permite fijar `store-dir`, `localstatedir` y `sysconfdir` en build.
- Decisión propuesta: `store-dir=$PREFIX/nix/store`,
  `localstatedir=$PREFIX/nix/var`, `log-dir=$PREFIX/nix/var/log/nix`,
  `sysconfdir=$PREFIX/etc`.
- Alternativas consideradas:
  - `$PREFIX/../nix` (`/data/data/com.termux/files/nix`): fuera del árbol que
    administraría una generación de `$PREFIX`, evita la autorreferencia y es 5
    caracteres más corto. Ventaja para el modo B (el store no se toca al
    activar una generación). Pendiente de comparar con la instalación real.
  - `$HOME/.nix`: mezcla el store con datos de usuario; menos limpio.
- Consecuencias: store paths distintos de `/nix/store` → no se pueden copiar
  objetos desde cache.nixos.org (documentado en Nix: "One cannot copy a store
  object to a store with a different store directory"); hace falta binary
  cache propia. Los paquetes existentes de Termux que asumen `$PREFIX` fijo
  son otro problema distinto (ver `PACKAGE-CONVERSION.md`).
- Evidencia: `RESEARCH.md` §6; configuración Meson verificada en §5.
