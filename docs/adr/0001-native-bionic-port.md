# ADR-0001: port nativo de Nix a Bionic, sin glibc ni proot

- Estado: aceptada (restricción del proyecto)
- Fecha: 2026-12-07
- Contexto: el intento anterior ejecutaba el tarball oficial glibc de Nix y
  requería `/nix` en la raíz (root) o proot.
- Decisión: Nix y sus dependencias se compilan para Android/Bionic con el
  toolchain de Termux. El producto no depende de glibc, PRoot, chroot, QEMU,
  Docker ni una VM en el dispositivo.
- Consecuencias: hay que portar dependencias (libblake3) y parchear Nix donde
  Bionic difiera de glibc; las binary caches de `/nix/store` no sirven
  (el store dir cambia) y hace falta cache propia.
- Evidencia: `RESEARCH.md` §2, §4, §5.
