# M22.6 — Cobertura Pacman y Android 16 KiB (informe acotado)

Corte: 2026-12-22. Este informe separa la comparación verificada de índices
Pacman/APT de la validación funcional de un slice importado y del estado real
de 16 KiB. No declara soporte completo de Pacman ni de páginas de 16 KiB.

## 1. Comparación APT vs Pacman (fresca, firmada)

Workflow `m22-pacman.yml`, run **`51067615941`** (success, ambas
arquitecturas). Diez orígenes descargados y verificados por índice firmado
(`InRelease` APT, `.db.sig` Pacman): `termux-main`, `x11`, `root`, `glibc`,
`tur` y sus cinco espejos Pacman. Evidencia JSON en
`docs/evidence/m22/pacman-51067615941/`.

| Componente | x86_64 APT/Pacman/comunes | aarch64 APT/Pacman/comunes | Diferencias reales x86_64 | Diferencias reales aarch64 |
|---|---|---|---|---|
| main | 3064/3061/3060 | 3069/3066/3065 | 80 (0 Pacman más nuevo / 80 más viejo) | 81 (0/81) |
| x11 | 1206/1187/1186 | 1212/1193/1192 | 246 (6/240) | 246 (6/240) |
| root | 99/97/97 | 99/97/97 | 2 (0/2) | 2 (0/2) |
| glibc | 414/409/409 | 415/410/410 | 0 (0/0) | 0 (0/0) |
| tur | 668/436/436 | 675/436/436 | 45 (4/41) | 45 (4/41) |

Unión: `apt_only` 143 x86_64 / 142 aarch64; `pacman_only` **1 paquete**
(`wireshark-qt`) en ambas arquitecturas. La importación selectiva
(`termux-pacman-x11/wireshark-qt`) reutiliza 26 referencias del catálogo APT
(21 en aarch64/x86_64 según `reused_catalog_refs`) y no duplica ningún
repositorio.

### Slice funcional: límite honesto

`wireshark-qt` es el único paquete genuinamente ausente en la unión actual.
No se ha construido/instalado en Android en este corte: es un paquete Qt/X11
pesado, con cadena de compilación/closure grande, y el mandato exige no
lanzar builds masivos ni forzar duplicación. Estado: **importación selectiva
y resolución de dependencias/firma verificadas en metadatos; build funcional,
instalación, actualización/rollback en Android: BLOQUEADO por tamaño/coste
del candidato y falta de un slice Pacman exclusivo pequeño**. Si upstream
publica un exclusivo pequeño o se autoriza un presupuesto de build para
`wireshark-qt`, el flujo `multirepo-catalog.py pacman-import`/`repo-pilot`
es la vía; no se declara validado.

## 2. Android 16 KiB — estado y límites

Evidencia propia archivada en `docs/evidence/16k/` y `docs/16K-EMULATOR.md`:

- `50217694942` (`mode=smoke`, API 35 `google_apis_ps16k`, APK Termux master
  pineado): **success `FAILS=0`**, `PAGE_SIZE=16384`, Nix 2.36 ejecuta.
- `50241988373` (`mode=full`, API 35 16 KiB, APK master): 69 PASS antes de
  **kernel BUG** `mm/internal.h` / `vma_expand` en emulación x86_64
  `page_shift=14` (bug del kernel emulado, no del producto).
- `50241136261` falló antes por OOM (`-memory 3072`); con 6144 MB se alcanza
  el BUG de kernel.
- API 36.1 emulado (`50363603389`, `50365998007`, `50368296283`,
  `50371149105`, `50373734861`): problemas de userdata de 800 MB, assert de
  `mapper.ranchu/hasReadColorBufferDma` con render software y, tras corregir
  espacio/cmdline-tools, el BUG de kernel `mm/internal.h` al ejecutar
  `bash`/`nix flake`; no hay PASS de matriz completa.
- La APK oficial v0.118.3 y el aarch64 real 16 KiB siguen pendientes upstream
  (B22); no hay hardware aarch64 16 KiB en este entorno.

Conclusión honesta: 16 KiB **no está verificado** para la matriz M22 ni para
S2. La alineación ELF/APK estática existe como comprobación auxiliar
(`ci/verify-apk-16k.sh` y tests), pero **no es PASS operativo**. La línea
estable de 4 KiB no se bloquea por este defecto de emulación; no se ha
debilitado ningún invariante ni se ha declarado 16 KiB compatible.
