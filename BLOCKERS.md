# BLOCKERS.md

Impedimentos técnicos y riesgos abiertos con su evidencia. Un bloqueo no se
cierra con una suposición: se cierra con un experimento o se declara abierto.

| # | Tema | Estado | Evidencia / siguiente paso |
| - | ---- | ------ | -------------------------- |
| B1 | Validación en Android real | **ABIERTO** | Todo el trabajo está en Termux Runtime. Script de validación para dispositivo pendiente. |
| B2 | Sandbox de Nix (user namespaces) | **ABIERTO** | `unshare(CLONE_NEWUSER\|CLONE_NEWNS)` → EPERM en Termux Runtime (`userns-test.c`). Probar en dispositivo. Mientras: `sandbox=false` (ADR-0005). |
| B3 | Build aarch64 | **CERRADO (nivel 2)** | Cross-build en GitHub Actions PASS; `.deb` aarch64 instalado y `nix --version`/`nix eval` ejecutan bajo QEMU en Termux Runtime. Falta dispositivo físico (B1). |
| B4 | Defecto Termux Runtime TR-001 | **DOCUMENTADO** | `libuidshim.so` x86_64 en guest aarch64. Workaround local con el shim aarch64; fix independiente propuesto en `docs/TERMUX-RUNTIME-FINDINGS.md`. |
| B5 | Conffiles, scripts `postinst/prerm`, alternativas | **ABIERTO** | El prototipo no los maneja. Ver `PACKAGE-CONVERSION.md`. |
| B6 | Longitud de store paths / shebang | **RIESGO** | Store dir de 41 chars vs `/nix/store` de 10: +31 chars. `MaxNameLen=211` fijo. Medir límites reales en Android. |
| B7 | Tamaño y permisos del bootstrap | **RIESGO** | La app Termux carga el zip en memoria y solo da exec a `bin/`/`libexec` (`BOOTSTRAP-DESIGN.md`). |
| B8 | Recetas sin validar con termux-packages | **CERRADO** | `libblake3`, `libgc` y `nix` construidos con el motor real; workflow `build` verde en x86_64 y aarch64; `.deb` instalado y probado. |
| B9 | `libgc` con C++ en overlay | **ACEPTADO CON RIESGO** | Mantener una receta core adaptada; hay que seguir sus versiones. Alternativa: `-Dlibexpr:gc=disabled`. |
| B10 | Test `user-envs` de la suite | **ABIERTO** | Falla al abrir `test.lock`; perfil manual funciona. Sin causa raíz confirmada. |
| B11 | Decisión final del store dir | **PENDIENTE** | ADR-0003 es propuesta; cambiarla invalida todos los hashes. |
| B12 | Estrategia aarch64 de producto | **ABIERTO** | QEMU es solo laboratorio; el producto debe salir de termux-packages cross/CI. |
