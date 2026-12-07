# ADR-0002: fijar Nix 2.36.0

- Estado: aceptada
- Fecha: 2026-12-07
- Contexto: Nix está en desarrollo activo; la rama master cambia. Se necesita
  una base reproducible y comparable con el intento anterior.
- Decisión: Nix **2.36.0**, tag `88907193c54fcd5184cf59d14b693188e2875168`
  (2026-11-19), build Meson.
- Consecuencias: `libblake3 >= 1.8.2` entra como dependencia nueva; el resto
  de dependencias están en Termux (ver `DEPENDENCIES.md`). Subir de versión es
  un hito aparte con su propio gate.
