# Evidencia de dispositivo preservada antes del borrado de Termux (Sprint 8)

Copia seleccionada (2026-12-26, 688 KiB / 96 ficheros) de evidencia que solo
existía en `$HOME` del SM-G781U `ANON-DEVICE-01`, tomada mediante `tx` antes de
autorizar el borrado de datos de `com.termux`.

Incluye únicamente ficheros pequeños de valor diagnóstico; se excluyeron
copias masivas de journals (`activation.tsv` de ~5 MB), prefijos temporales,
fixtures completos y copias de repositorio.

Contenido:

- `termux-nix-sprint4-20261226T051452Z/` — primer intento físico (8/8
  escenarios sintéticos PASS, fallo real de caché por directorios de paquete
  enlazados).
- `termux-nix-sprint4-20261226T052208Z/` — repetición física post-fix
  (`RESULT: OK`, 12/12 PASS; logs por escenario, `perf.tsv` y perfiles
  before/after).
- `termux-nix-sprint6-20261226T055018Z/` — validación física focalizada de
  payload/activación (`19/19 PASS`, logs y perfiles).
- `termux-nix-validation-20261224T234118Z/`, `…T234304Z/`,
  `…20261225T062449Z/`, `…T071853Z/` — validaciones candidatas previas
  (Neovim/Vim/OpenSSL, rendimiento y restauración).
- `termux-nix-sprint5-baseline.json` — línea base física de Sprint 5.
- `tn-sprint-validation*.out`, `tn-candidate-install-latest.out`,
  `tn-compat-gate-latest.out`, `tn-act-measure*.sh/out`,
  `tn-engine-measure*.sh/out` — resúmenes y scripts de medición/validación
  temporales.
- `device-sprint6-check.fish`, `device-validate-candidate.fish` y
  `termux-nix-bootstrap` — copias de scripts usados en dispositivo (cotejar
  con `scripts/` del repo; las versiones canónicas del repo son la fuente).

Nota: esta evidencia corresponde a la instalación M22 previa al borrado
autorizado para Sprint 8; no sustituye la evidencia física del ciclo
M21→M22.
