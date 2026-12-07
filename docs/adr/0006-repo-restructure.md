# ADR-0006: reestructuración del repo y qué se conserva del intento anterior

- Estado: aceptada
- Fecha: 2026-12-07
- Contexto: el repo contiene la implementación glibc/`/nix`/proot descartada.
  Hay trabajo útil (harness de Termux Runtime, smoke test, pitfalls
  documentados) y trabajo obsoleto (instalador de tarball oficial, shims
  pkg→nixpkgs).
- Decisión:
  - **Conservar y adaptar**: `dev/termux-runtime-harness`, `dev/smoke.sh`,
    `LICENSE`, y los pitfalls verificables de `docs/ARCHITECTURE.md`
    (migrados a la documentación nueva como observaciones de Termux Runtime).
  - **Archivar como histórico** (sin borrar): `install.sh`, `bin/`,
    `share/`, `lib/nix-release.sh`, `docs/ARCHITECTURE.md`,
    `docs/TESTING.md`, `docs/RESTART.md`, `README.md` antiguo, bajo
    `legacy/glibc-attempt/` cuando la nueva implementación tome el relevo.
  - **No reescribir el historial de git**.
- Consecuencias: la raíz del repo queda para el producto nuevo (docs, `packages/`,
  `scripts/`, tests); lo viejo queda accesible y claramente marcado.
- Evidencia: `RESEARCH.md` §2; `PROGRESS.md` sesión 1.
