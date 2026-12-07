# ADR-0005: sandbox de builds en Android (propuesta)

- Estado: **propuesta**, pendiente de evidencia en dispositivo
- Fecha: 2026-12-07
- Contexto: el sandbox de Nix necesita namespaces de usuario/mount/PID y
  `chroot`; Android restringe user namespaces en muchos dispositivos. Además
  el propio Nix documenta que el sandbox en Linux normalmente requiere correr
  como root (`local-settings.hh`, setting `sandbox`).
- Decisión propuesta: para el PoC, `sandbox = false`; antes de cerrar la
  decisión, ejecutar `unshare(CLONE_NEWUSER|CLONE_NEWNS)` en un Android real.
  Si funciona, evaluar sandbox; si no, documentar las implicaciones:
  builds impuros (pueden leer el host), dependencias no declaradas y
  resultados no reproducibles. La binary cache firmada mitiga, no elimina.
- Consecuencias: no se presentará una ejecución sin sandbox como aislada.
- Evidencia: `RESEARCH.md` §5/§8; `docs/PATCHES.md` 0003.
