# ADR-0005: sandbox de builds en Android

- Estado: **aceptada** (usuario, 2026-12-08): tres modos, prioridad sin
  sandbox; el modo proot está autorizado como experimental
- Fecha: 2026-12-07
- Contexto: el sandbox de Nix necesita namespaces de usuario/mount/PID y
  `chroot`; Android restringe user namespaces en muchos dispositivos. Nix
  documenta que el sandbox en Linux normalmente requiere correr como root
  (`local-settings.hh`, setting `sandbox`). Evidencia de campo: nix-on-droid
  usa `sandbox = false`; el sandbox de Nix solo se ha reportado con kernels
  propios que habilitan `CONFIG_USER_NS` (blog.msdqn.dev, nix-on-droid#252).
- Preferencia del usuario: que el sistema **detecte** lo disponible y ofrezca
  al usuario elegir entre sandbox normal, sandbox con proot o sin sandbox,
  avisando claramente cuando no se pueda el sandbox normal.
- Decisión propuesta:
  - Opción de configuración `termux-nix sandbox auto|none|proot`.
  - `auto` (default): sonda `unshare` en runtime. Si el sandbox de Nix
    funciona → `sandbox = true`. Si no → aviso explícito y elección
    (proot experimental o `sandbox = false`).
  - `none`: `sandbox = false` documentado.
  - `proot`: experimental, lento, **no equivalente** al sandbox de Nix: PRoot
    traduce rutas, no es un límite de seguridad del kernel; ofrece aislamiento
    de vista de filesystem, no de identidad ni de red.
- Consecuencias: nunca se presentará una ejecución sin sandbox como aislada.
  Con `sandbox = false` los builds son impuros (pueden leer el host) y menos
  reproducibles; la binary cache firmada mitiga, no elimina.
- **Decisión (usuario, 2026-12-08): se autoriza el modo proot experimental.**
- **Aclaración (usuario, 2026-12-08):**
  - Nix corre siempre nativo en Termux; **nunca** se ejecuta Nix completo bajo
    proot.
  - El "sandbox" es una forma de ejecutar los *builders* de derivaciones, no
    una forma de ejecutar Nix.
  - Modos propuestos para nuestro fork: (1) sin sandbox, (2) sandbox original
    de Nix si el kernel lo permite, (3) sandbox adaptado con proot envolviendo
    al builder para tener contención en la mayoría de Android.
  - Prioridad actual: **modo sin sandbox**. El modo proot queda autorizado
    como experimental, nunca default, y no es equivalente a un sandbox de
    seguridad.
- **Conflicto:** la restricción 5 prohíbe depender de PRoot para ejecutar Nix.
  Envolver solo a los builders en proot no ejecuta Nix bajo proot, pero sí
  introduce una dependencia opcional de ese modo. Se mantiene documentado y
  fuera del default.
- Evidencia: `RESEARCH.md` §5/§8; `docs/PATCHES.md` 0003;
  `docs/ANDROID-CONSTRAINTS.md`.
- Medición 2026-12-08 en Droidloom (SELinux Disabled, kernel del host): una
  app targetSdk 28 puede `unshare(CLONE_NEWUSER|CLONE_NEWNS)`, mapear uid/gid y
  crear el mount namespace. Es decir, la política seccomp de Android no lo
  bloquea por sí sola; la disponibilidad final depende del kernel/sysctl de
  cada teléfono. Refuerza la decisión de sondear en runtime y ofrecer opción.
