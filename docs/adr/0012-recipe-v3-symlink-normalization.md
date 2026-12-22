# ADR 0012 — Receta v3 opt-in: normalización determinista de symlinks

- **Fecha:** 2026-12-22
- **Estado:** aceptada (P0.C / E6)
- **Contexto:** los `.deb` de Termux usan symlinks absolutos a
  `/data/data/com.termux/files/usr/...` y relativos que cruzan de paquete
  (p. ej. `glibc-runner`: `bin/grun`, `glibc/bin/grun`,
  `glibc/etc/glibc-runner.bashrc`; `glibc-runner/LICENSE` →
  `../../../../share/LICENSES/GPL-3.0.txt`; `binutils-glibc`:
  `glibc/bin/ld.bfd`). Al extraer con `dpkg-deb -x` y copiar/mover dentro del
  store path, un absoluto a `$PREFIX` deja de existir en el store aislado y un
  relativo se resuelve dentro del store path; Nix `buildEnv` omite enlaces
  colgantes (`skipping dangling symlink`) y `nix shell`/perfil pierden alias.

## Decisión

- Se añade `--recipe-version 3` (opt-in, default sigue 1) en
  `scripts/termux-apt-to-nix.py`, `gen-flake.py`, `gen-batch-nix.py`,
  `build-catalog.sh`, `multirepo-catalog.py --recipe-version` y el manifiesto
  combinado de `repo-pilot.py`; el bloque vive en
  `scripts/termux-recipe-v3.py` para que `default.nix`, `derivation_script_v3`
  e `hybrid.nix` generen el mismo script y por tanto el mismo `outPath`.
- Reglas en el builder, solo en artefactos nuevos:
  1. absoluto a `$PREFIX` con destino dentro del mismo `$out` → symlink
     relativo interno (`grun`→`glibc-runner`, `ld.bfd`→`ld`, bashrc→
     `../../etc/glibc-runner.bashrc`);
  2. absoluto a `$PREFIX` sin destino en `$out` → se conserva (referencia
     entre paquetes que puede existir al activar);
  3. relativo cuyo destino normalizado cae dentro de `$out` pero no existe →
     absoluto al `$PREFIX` lógico (conserva `LICENSE` como referencia de
     prefijo, sin inventar otro store path);
  4. relativo interno existente y absolutos fuera de `$PREFIX` → intactos.
- Nunca se reescribe ningún NAR/store path histórico v1/v2 (el texto del
  builder cambia ⇒ nuevo `outPath` trazable). `glibc-runner/LICENSE` seguirá
  siendo una referencia al prefijo si `termux-licenses` no está en el perfil;
  el gate lo clasifica, no lo oculta.
