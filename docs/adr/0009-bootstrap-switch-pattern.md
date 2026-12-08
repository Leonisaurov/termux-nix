# ADR-0009: bootstrap mínimo con pasos de cambio de gestor

- Estado: aceptada
- Fecha: 2026-12-08
- Contexto: pacman-for-termux no reemplaza APT con un wrapper: documenta el
  cambio del bootstrap (reemplazar `$PREFIX` desde una sesión failsafe) y
  ofrece una instalación limitada vía `apt install pacman`. El usuario quiere
  un modelo similar para Nix: pocos pasos, explícitos, reversibles.
- Decisión:
  - Bootstrap **mínimo**: Nix nativo + bash + configuración + script de
    primera ejecución. El store completo se importa/descarga desde la binary
    cache en el primer arranque.
  - Cambio de gestor en dos modalidades:
    - **Coexistencia**: instalar Nix junto a APT y usar `pkg`-Nix sin borrar
      APT; reversible con `--switch-back`.
    - **Principal**: reemplazar el bootstrap (`usr`) desde una sesión
      failsafe de Termux, conservando `$HOME`; rollback restaurando el `usr`
      anterior.
  - Los pasos se documentan y se automatizan en un script con detección de
    dispositivo, backup y confirmación.
- Consecuencias: el zip debe caber en memoria de la app Termux y sus entradas
  `bin/`/`libexec` deben ser ejecutables (ver restricciones medidas en
  `BOOTSTRAP-DESIGN.md`). El store no debe ir dentro del zip como miles de
  archivos: se empaqueta como tar interno o se descarga.
- Evidencia: instrucción del usuario 2026-12-08; `BOOTSTRAP-DESIGN.md`;
  termux-pacman.dev y wiki de Termux "Switching package manager".
