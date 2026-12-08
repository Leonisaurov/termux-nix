# ADR-0005: sandbox de builds en Android

- Estado: **propuesta** (preferencia del usuario registrada 2026-12-07;
  conflicto con la restricción 5 pendiente de confirmar)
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
- **Conflicto a resolver:** la restricción 5 del encargo prohíbe depender de
  PRoot para ejecutar Nix en el producto. Una modalidad opcional de sandbox
  con proot la contradice parcialmente. Se pregunta al usuario si se autoriza
  como modo experimental (no default) o si se descarta.
- Evidencia: `RESEARCH.md` §5/§8; `docs/PATCHES.md` 0003;
  `docs/ANDROID-CONSTRAINTS.md`.
- Medición 2026-12-08 en Droidloom (SELinux Disabled, kernel del host): una
  app targetSdk 28 puede `unshare(CLONE_NEWUSER|CLONE_NEWNS)`, mapear uid/gid y
  crear el mount namespace. Es decir, la política seccomp de Android no lo
  bloquea por sí sola; la disponibilidad final depende del kernel/sysctl de
  cada teléfono. Refuerza la decisión de sondear en runtime y ofrecer opción.
