# Intento anterior: Nix glibc sobre `/nix` (descartado)

Contenido histórico del enfoque que descargaba el tarball oficial de Nix para
GNU/Linux (glibc) y lo ejecutaba en Termux, requiriendo `/nix` en la raíz
(root/su) o proot. **No es el producto actual.**

Por qué se descartó (ver `RESEARCH.md` §2):

1. Nix no estaba portado: eran binarios GNU/Linux precompilados.
2. Dependía de `/nix` en la raíz, root o proot.
3. `pkg` era un wrapper de `nix profile`, no un gestor integrado con Termux.
4. Usaba el catálogo nixpkgs (glibc), no paquetes nativos de Termux.

Qué se conservó: el harness de Termux Runtime (`dev/termux-runtime-harness`) y
los pitfalls documentados en `ARCHITECTURE.md` (preload Bionic, grupo nixbld,
ownership de tar, seccomp/QEMU, store 0555). El smoke test antiguo
(`smoke.sh`) se archiva aquí porque ejercitaba el flujo glibc; el nuevo smoke
nativo se escribirá contra el producto actual. Estos archivos quedan como
referencia histórica; no se instalan.
