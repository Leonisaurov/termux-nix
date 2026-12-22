# Evidencia M22 (corte 2026-12-22)

Logs y JSON de CI utilizados por `docs/M22-REPORT.md`, `docs/M22-ROADMAP.md`,
`PROGRESS.md` y `HANDOFF.md`. Los `.log` se versionan con `git add -f` por la
regla general de `.gitignore`. No incluye credenciales ni datos personales.

| Archivo / directorio | Run | Contenido |
|---|---|---|
| `legacy-zlib-51065099055/` | `51065099055` | bundles reproducibles x86_64/aarch64 del fixture S2 zlib 1.3.2, verificación dos builds, outPaths y NAR |
| `pacman-51067615941/` | `51067615941` | comparación APT/Pacman firmada e importación selectiva, ambas arquitecturas |
| `bench-baseline-m21-51074595862.{log,json}` | `51074595862` | benchmark baseline M21 (3 reps válidas, 22 ops, fixtures omitidos) |
| `m22decl-x86_64-pre3-51091156902.log` | `51091156902` | gate M22.3/M22.4 AVD x86_64 pre3: 63 PASS, FAILS=0 |
| `smoke/` | `51156613585` (y previos) | smoke MicroVM de swap portable, HOME y `/dev/ptmx` con `--pty` |
| `pre3/` | `51156341636` | P1 pre3 aarch64/x86 (intermedio de binding; ver informe) |
| `final/` | `{{FINAL_RUNS}}` | gates finales sobre `v0.4.0-m22-rc1`: P0 AVD/MicroVM/migración, P1 AVD/MicroVM, declarativo AVD/MicroVM, benchmark candidato, retención, publicación Pages, flake remoto, candidato/pin |

Límites: el teléfono físico aarch64 B6 estaba desconectado; 16 KiB no tiene
PASS operativo (BUG de emulación/APK upstream); el slice funcional Pacman
`wireshark-qt` no se construyó por coste/tamaño y se documenta como BLOQUEADO
en `docs/M22-PACMAN-16K-REPORT.md`.
