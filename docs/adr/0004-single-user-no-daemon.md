# ADR-0004: instalación single-user sin daemon

- Estado: aceptada
- Fecha: 2026-12-07
- Contexto: Android no tiene usuarios `nixbld`; Termux corre como un uid de
  app sin root. El daemon multi-usuario de Nix requiere un socket, un usuario
  privilegiado y permisos que Android no ofrece.
- Decisión: Nix funciona en modo single-user, sin `nix-daemon`:
  `build-users-group =` (vacío) y builds con el uid de Termux.
  Android es un sistema de un solo usuario de confianza para la app (el
  aislamiento entre apps lo da el kernel/SEAndroid, no Nix).
- Consecuencias: no hay aislamiento entre builds; se documenta. Los paths del
  store son propiedad del uid de Termux. Se evita la ruta de socket Unix largo
  (límite 108 chars) que un store en `$PREFIX/nix/store` haría problemática.
- Evidencia: `RESEARCH.md` §8; `local-settings.hh` build-users-group.
