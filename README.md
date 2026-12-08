# Nix for Termux

Port **nativo** de [Nix](https://github.com/NixOS/nix) a **Termux oficial sobre
Android** (Bionic), con el store dentro del directorio escribible de Termux, y
un ecosistema de paquetes basado en el catálogo nativo de Termux.

No es "ejecutar la distro Nix dentro de Termux": es adaptar Nix para que sea el
gestor de paquetes de Termux. Sin glibc, sin PRoot/chroot, sin root, sin
sustituir la app oficial de Termux.

## Estado

Fase 0 completada y primera validación técnica conseguida (2026-12-07):

- Nix **2.36.0** compila y enlaza para Bionic en Termux Runtime.
- Store propio en `$PREFIX/nix/store` (sin `/nix`, sin root): `nix eval`,
  derivaciones, perfiles, generaciones, rollback, GC, export/import de NAR,
  binary cache firmada y sustitución verificada.
- Importación inicial de `.deb` oficiales de Termux al store con cierre
  declarado.
- Suite funcional de Nix: **109 PASS / 8 FAIL / 21 SKIP** en x86_64 Termux
  Runtime; los fallos están clasificados como artefactos del entorno de test
  (root, daemon, chroot store, nixpkgs sin sistema Android), no como fallos del
  port (ver `PROGRESS.md`).
- Recetas para termux-packages (`libblake3`, `libgc` con C++ y `nix`):
  workflow `build` **verde** en x86_64 y aarch64; `.deb` de Nix instalado y
  probado en Termux Runtime x86_64 y aarch64 (QEMU).
- Bootstrap mínimo y switch de gestor en coexistencia: `nix-bootstrap-init`
  importa el perfil firmado y `termux-nix switch --to nix|apt` cambia `pkg`
  de forma reversible, con frontend `pkg` sobre Nix (M7, Termux Runtime
  x86_64; falta la activación por generaciones en `$PREFIX`).

Nada de esto está validado todavía en un teléfono Android real. Ver
`PROGRESS.md` para el detalle y `PLAN.md` para la hoja de ruta.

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
