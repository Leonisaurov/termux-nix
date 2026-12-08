# ADR-0008: los builds se hacen en CI; el dispositivo solo descarga

- Estado: aceptada
- Fecha: 2026-12-08
- Contexto: un teléfono Android no es una plataforma de compilación viable
  para el catálogo completo (CPU, memoria, tiempo, cuotas de procesos). Ya se
  comprobó que el binario de Nix se puede construir en Termux Runtime y en el
  contenedor de termux-packages, pero el producto no debe compilar paquetes en
  el dispositivo.
- Decisión:
  - GitHub Actions (contenedor oficial de termux-packages) es el único
    constructor del catálogo y del propio Nix.
  - Los artefactos se publican como assets de GitHub Releases (NARs y `.deb`)
    y metadata firmada en GitHub Pages.
  - El Nix del dispositivo se configura con nuestro `substituters` y
    `trusted-public-keys`; instala descargando, no construyendo.
  - Los builds locales en el teléfono son solo para desarrollo explícito, no
    para instalar paquetes del catálogo.
- Consecuencias:
  - La binary cache propia es el canal de distribución, no un extra.
  - CI y dispositivo deben usar exactamente el mismo `store-dir` y los mismos
    inputs: el store path es la identidad del artefacto.
  - El bootstrap mínimo no necesita traer todo el store: puede descargarlo en
    el primer arranque desde la cache (con el zip de Termux como entrega
    inicial).
- Evidencia: instrucción del usuario 2026-12-08; `RESEARCH.md` §6 y §9;
  `docs/CI-PIPELINE.md`.
