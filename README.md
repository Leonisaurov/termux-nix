# Nix for Termux

Port **nativo** de [Nix](https://github.com/NixOS/nix) a **Termux oficial sobre
Android** (Bionic), con el store dentro del directorio escribible de Termux, y
un ecosistema de paquetes basado en el catálogo nativo de Termux.

No es "ejecutar la distro Nix dentro de Termux": es adaptar Nix para que sea el
gestor de paquetes de Termux. Sin glibc, sin PRoot/chroot, sin root, sin
sustituir la app oficial de Termux.

## Estado

Producto publicado y validado de punta a punta (M10.1, 2026-12-13; Release
estable `m10.1`). Lo verificado:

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
  `flake-eval.yml` y `scripts/impact.py`; el teléfono y el AVD validan la
  matriz funcional cuando corresponde (`docs/CI-PIPELINE.md`).

Fuera de alcance por ahora: teléfono físico y aarch64 en dispositivo (decisión
del usuario, 2026-12-08). Detalle y pendientes exactos: `HANDOFF.md` y
`PROGRESS.md`; matriz de evidencia: `TESTING.md`.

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
