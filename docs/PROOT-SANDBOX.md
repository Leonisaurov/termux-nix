# PROOT-SANDBOX.md

Diseño del modo de sandbox experimental con proot (autorizado 2026-12-08,
ADR-0005). Estado: **diseño**; no implementado.

## Qué es y qué no es

- Nix corre nativo en Termux. **Nunca** se ejecuta Nix dentro de proot.
- Solo el proceso **builder** de una derivación se lanza dentro de proot.
- No es equivalente al sandbox de Nix: proot traduce rutas con `ptrace`, no
  crea un límite de seguridad del kernel. Da contención de la vista de
  filesystem, no aislamiento de identidad, red ni kernel.
- Es lento (cada syscall se intercepta).

## Modos

| Modo | `sandbox` | Mecanismo |
| --- | --- | --- |
| `none` (default) | `false` | builder directo |
| `nix` | `true` | sandbox original: namespaces + chroot |
| `proot` | `false` + backend | proot alrededor del builder |

La sonda en runtime decide qué está disponible; si el usuario pide `nix` y no
se puede, se avisa y se ofrece `proot` o `none`.

## Integración propuesta (opción A: parche en Nix)

Punto de entrada: `UnixDerivationBuilder` / `LinuxDerivationBuilder`, en el
fork/exec del builder. Con `sandbox-backend = proot`:

1. Construir la raíz de vista:
   - `/system`, `/vendor`, `/apex` read-only (linker y libc de Android);
   - `$PREFIX` read-only (bash, libs, configuración);
   - `$PREFIX/nix/store` read-only (inputs del cierre);
   - build dir de Nix read-write;
   - `/dev`, `/proc`, `/sys` mínimos, `/tmp` del build.
2. Ejecutar:
   `proot --kill-on-exit -r / -b <bind:bind>... -w <builddir> -- <builder> <args>`
   (proot nativo de Termux, no un rootfs Linux).
3. Esperar el proceso y devolver el mismo status/errores que el builder
   normal.
4. El resto de la semántica de Nix (outputs, logs, hashes) no cambia.

Riesgos técnicos:

- proot no permite bind mounts read-only reales; "read-only" es convención,
  no garantía.
- Red no aislada.
- Señales, procesos hijos y `wait` a través de proot.
- Coste de rendimiento en builds grandes.
- Un binario proot de Termux debe estar en el store/prefix y su propio
  cierre.

## Alternativa B: build hook

Nix permite un `build-hook` (el que usa `build-remote`). Un hook propio podría
recibir la derivación y ejecutarla bajo proot sin parchear el core. El
protocolo es interno y no está documentado como API estable; requeriría
implementarlo y mantenerlo. Se evalúa si A resulta demasiado invasiva.

## Plan mínimo de validación

1. ✅ **PoC manual (2026-12-08, Termux Runtime x86_64, proot 5.1.107.104)**:
   con `-r root -b /system -b /dev -b /proc -b $PREFIX -b work:/work`,
   el proceso ve `$PREFIX` y `/system`, **no** ve `$HOME/secret-file`
   (`HOME-OCULTO`) y escribe en el build dir. Confirma la contención de rutas;
   no confirma read-only real ni aislamiento de red.
2. Medir tiempo frente a `none` y `nix`.
3. Parche A con setting `sandbox-backend`, tests funcionales de Nix
   (`sandbox` off sigue pasando).
4. Probar en Termux Runtime x86_64 y en dispositivo.
5. Documentar claramente en la UI (`termux-nix sandbox`) qué modo está activo
   y qué garantiza cada uno.
