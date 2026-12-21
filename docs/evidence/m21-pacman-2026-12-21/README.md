# M21 — comparación APT vs Pacman e importación selectiva (2026-12-21)

Evidencia reproducible para `x86_64` y `aarch64`, sin construir paquetes ni
copiar repositorios Pacman completos. Los índices se descargaron con
`repo-sources.py fetch --include-disabled` y todas las firmas se verificaron
(`InRelease` para APT, `.db.sig` para Pacman): los 10 orígenes de cada
arquitectura quedan con `verified: true` en `compare-<arch>.json`.

## Comandos

```bash
for s in termux-main termux-x11 termux-root termux-glibc termux-tur \
         termux-pacman-main termux-pacman-x11 termux-pacman-root \
         termux-pacman-glibc termux-pacman-tur; do
  python3 scripts/repo-sources.py fetch --source "$s" --arch "$ARCH" \
    --out-dir "$FETCH" --include-disabled
done
python3 scripts/multirepo-catalog.py convert --sources-dir "$FETCH" \
  --arch "$ARCH" \
  --source termux-main,termux-x11,termux-root,termux-glibc,termux-tur \
  --out-dir "$CATALOG_APT"
python3 scripts/pacman-compare.py --sources-dir "$FETCH" --arch "$ARCH" \
  --out compare-<arch>.json --import-out import-missing-<arch>.json \
  --from-catalog "$CATALOG_APT"
```

## Resultados

| Componente | x86_64 APT/Pacman/comunes | aarch64 APT/Pacman/comunes | Brechas reales x86_64 (Pacman más nuevo/viejo) | Brechas reales aarch64 |
| --- | --- | --- | --- | --- |
| main | 3064/3061/3060 | 3069/3066/3065 | 20 (0/20) | 20 (0/20) |
| x11 | 1200/1187/1186 | 1206/1193/1192 | 238 (6/232) | 238 (6/232) |
| root | 99/97/97 | 99/97/97 | 2 (0/2) | 2 (0/2) |
| glibc | 414/409/409 | 415/410/410 | 0 (0/0) | 0 (0/0) |
| tur | 663/436/436 | 670/436/436 | 41 (4/37) | 41 (4/37) |

| Unión | x86_64 | aarch64 |
| --- | --- | --- |
| Solo APT | 132 | 131 |
| Solo Pacman | 1 (`wireshark-qt`) | 1 (`wireshark-qt`) |
| Movidos de componente | 118 | 126 |

La importación selectiva (`--select-missing`) selecciona solo
`termux-pacman-x11/wireshark-qt` en ambas arquitecturas (1 paquete de
5190/5202 del índice), reutiliza 26 referencias del catálogo APT y no
duplica ningún repositorio ni paquete ya cubierto. No se sustituye APT en
masa: las diferencias de versión reales se conservan como evidencia.

## Archivos

- `compare-<arch>.json`: comparación completa, snapshots/índices verificados,
  listas `apt_only`/`pacman_only`, movimientos y `provides_diff`.
- `import-missing-<arch>.json`: metadatos de la importación selectiva
  (semillas, resolución de dependencias, reutilización).
- `summary-<arch>.json`: resumen legible de la ejecución.
