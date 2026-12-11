# BLOCKERS.md

Impedimentos técnicos y riesgos abiertos con su evidencia. Un bloqueo no se
cierra con una suposición: se cierra con un experimento o se declara abierto.

| # | Tema | Estado | Evidencia / siguiente paso |
| - | ---- | ------ | -------------------------- |
| B1 | Validación en Android real | **ABIERTO (fuera de alcance por ahora)** | Validado x86_64 en DroidLoom (emulador). Teléfono físico pendiente por decisión del usuario (2026-12-08); se retoma solo si lo pide. |
| B2 | Sandbox de Nix (user namespaces) | **ABIERTO** | `unshare(CLONE_NEWUSER\|CLONE_NEWNS)` → EPERM en Termux Runtime; en DroidLoom (SELinux off) funciona. En dispositivo real se asume denegado. Mientras: `sandbox=false` (ADR-0005). |
| B3 | Build aarch64 | **CERRADO (nivel 2)** | Cross-build en GitHub Actions PASS; `.deb` aarch64 instalado y `nix --version`/`nix eval` bajo QEMU en Termux Runtime. Falta dispositivo físico (B1). |
| B4 | Defecto Termux Runtime TR-001 | **DOCUMENTADO** | `libuidshim.so` x86_64 en guest aarch64. Workaround local con el shim aarch64; fix independiente propuesto en `docs/TERMUX-RUNTIME-FINDINGS.md`. |
| B5 | Conffiles, scripts `postinst/prerm`, alternativas | **PARCIAL** | El motor de activación ejecuta scripts de mantenimiento con orden dpkg, timeout y stdin cerrado, y hace merge de conffiles a 3 vías. Alternativas (`update-alternatives`) aún no. |
| B6 | Longitud de store paths / shebang | **RIESGO** | Store dir de 41 chars vs `/nix/store` de 10: +31 chars. `MaxNameLen=211` fijo. Medir límites reales en Android. |
| B7 | Tamaño y permisos del bootstrap | **MITIGADO** | El artefacto usr-n (106 MB x86_64, 104 MB aarch64) se instala con `termux-nix bootstrap`, no con el zip de la app: el límite del zip no aplica a este camino. Permisos conservados por tar -p; sin hardlinks (`--hard-dereference`). |
| B8 | Recetas sin validar con termux-packages | **CERRADO** | `libblake3`, `libgc` y `nix` construidos con el motor real; workflow `build` verde en x86_64 y aarch64; `.deb` instalado y probado. |
| B9 | `libgc` con C++ en overlay | **ACEPTADO CON RIESGO** | En runtime el bootstrap usa el `libgc` oficial del catálogo; el overlay con C++ sigue siendo necesario para enlazar Nix. Mantener la receta. |
| B10 | Test `user-envs` de la suite | **ABIERTO** | Falla al abrir `test.lock`; perfil manual funciona. Sin causa raíz confirmada. |
| B11 | Decisión final del store dir | **CERRADA** | ADR-0003 aceptada: `$PREFIX/nix/store`. Cambiarla invalidaría todos los hashes. |
| B12 | Estrategia aarch64 de producto | **CERRADO (nivel 2)** | Cross-build en CI, catálogo aarch64 completo (3061) publicado en la cache plana y bootstrap aarch64 en Releases. Ejecución en dispositivo aarch64 fuera de alcance (B1). |
| B13 | Límite de la API de GitHub para `GITHUB_TOKEN` | **ABIERTO (infraestructura)** | 403 `API rate limit exceeded for installation` (2026-12-10 00:10 UTC, request ID 8930:45056:...) al subir assets con varios workflows concurrentes. La publicación inicial completa ya se hizo con reanudación por estado, reintentos y espera al reset; el límite sigue aplicando a futuras actualizaciones grandes. |
| B14 | Hosting de NAR individuales | **ABIERTO (infraestructura)** | GitHub Pages (1 GB) no puede alojar el store completo: los NAR van como assets de Releases y los narinfos en Pages. Requiere un servidor propio para un mirror completo en una sola URL. |
