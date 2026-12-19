# Evidencia M21 multirrepo — fuentes reales (2026-12-19)

Validación de fase D del catálogo multirrepositorio contra los índices reales
de Termux, TUR y Termux-Pacman, sin builds pesados ni publicación. Todo se
ejecutó en local con Python (`scripts/repo-sources.py`,
`scripts/multirepo-catalog.py`) y red de solo lectura hacia los índices
oficiales; las firmas se verificaron con `gpg` y las claves embarcadas en
`keys/` (nunca descargadas al vuelo).

## Configuración declarativa

`sources/repos.json` (18 fuentes):

- 10 Debian con `sync=true`: `termux-main` (prioridad 100, requerida),
  `termux-x11` (90), `termux-root` (80), `termux-glibc` (85),
  `termux-tur` (70) y 5 componentes TUR (`tur-continuous`, `tur-multilib`,
  `tur-on-device`, `tur-hacking`, `tur-nightly`);
- 8 Pacman con `sync=false`: `termux-pacman-{main,x11,root,glibc,tur,tur-continuous,tur-multilib,cgct}`
  (`cgct` con ABI `linux-host`, nunca runtime Android).

`python3 scripts/repo-sources.py validate` valida esquema, arquitecturas
(`x86_64`/`aarch64`), `allowed_dependencies`, ABI y que el fingerprint
declarado coincide con la clave en `keys/` (Termux `CC72CF8B…E57CF20C`,
TUR `43EEC3A2…C260667D1`, Pacman `998DE273…73DFCA`).

## Descarga y verificación real

- `repo-sources.py fetch` de `termux-main`, `termux-x11` y `termux-tur`
  (x86_64): `verified: true`, InRelease firmado verificado y SHA256 de
  `Packages` comprobado.
- `fetch-all --arch x86_64` (10 fuentes Debian `sync=true`): todas **OK**.

  | Fuente | Paquetes | Snapshot (prefijo) |
  |---|---:|---|
  | `termux-main` | 3069 | `29b0ec03318d…` |
  | `termux-x11` | 1202 | `a0d4dca9e133…` |
  | `termux-root` | 100 | `9a58f20a6a6f…` |
  | `termux-glibc` | 415 | `9beaebc738b3…` |
  | `termux-tur` | 657 | `c6520e47f8d6…` |
  | `termux-tur-continuous` | 1 | `8c139d2c4dd5…` |
  | `termux-tur-multilib` | 11 | `6b83ae2c9b22…` |
  | `termux-tur-on-device` | 48 | `abb6c5d4d770…` |
  | `termux-tur-hacking` | 18 | `6ae5e2a12126…` |
  | `termux-tur-nightly` | 16 | `d417713d39e7…` |

  Total: **5599 paquetes**; snapshots derivados del contenido verificado
  (no del timestamp), deterministas.
- `fetch-all --all --arch x86_64` (18 fuentes, incluye Pacman): todas **OK**
  siguiendo la redirección 301 a la URL final del `.db`; verificación
  `db-sig` (`.db.sig` desprendido + clave Pacman). Tamaños de índice:
  pacman-main 3061 paquetes (`main.db` 1965263 B), x11 1187, root 97,
  glibc 409, tur 436, tur-multilib 11, cgct 4, tur-continuous 0.

## Conversión y resolución sobre datos reales (x86_64)

- `multirepo-catalog.py validate --sources-dir fetch --arch x86_64` → **rc=0**.
- `multirepo-catalog.py convert` (10 fuentes Debian):
  - **5528 paquetes** seleccionados en 10 repos, 15 aristas cruzadas, 1
    dependencia rechazada por política ABI, 21 paquetes marcados `broken`,
    0 ciclos;
  - verificación puntual de `broken`: son inconsistencias reales del índice
    upstream, no del resolvedor — `octomap-static 1.10.1` declara
    `Depends: octomap (= 1.10.1)` pero el repo publica `octomap 2.0.1`;
    `tsduck-plugins 3.45.4798-2` exige `libtsduck (= 3.45.4798-2)` y upstream
    publica `libtsduck 3.46.5001`;
  - por repo se generan `packages.json`, `repo.json` y `report.json`; el
    `catalog.json` agregado no concatena listas (solo metadatos, conteos y
    aristas).
- `multirepo-catalog.py convert --include-disabled` (18 fuentes):
  - **10733 paquetes**, 18 repos, 9 dependencias denegadas por ABI
    (`cgct`/glibc aislados), 13 grupos no resueltos, 29 `broken`, 0 ciclos;
  - `termux-pacman-cgct` se cataloga en su propio namespace sin mezclarse con
    Bionic.

## Reproducción

```bash
python3 scripts/repo-sources.py validate
python3 scripts/repo-sources.py fetch-all --arch x86_64 \
  --out-dir /tmp/fetch-debian --inventory-out /tmp/fetch-debian/inventory.json
python3 scripts/multirepo-catalog.py validate \
  --sources-dir /tmp/fetch-debian --arch x86_64
python3 scripts/multirepo-catalog.py convert \
  --sources-dir /tmp/fetch-debian --arch x86_64 --out-dir /tmp/multirepo-out

# inventario completo con fuentes Pacman (sync=false)
python3 scripts/repo-sources.py fetch-all --arch x86_64 --all \
  --out-dir /tmp/fetch-all
python3 scripts/multirepo-catalog.py convert \
  --sources-dir /tmp/fetch-all --arch x86_64 --include-disabled \
  --out-dir /tmp/multirepo-all
```

## Límites

- Solo se validó `x86_64` con datos reales; `aarch64` está cubierto por tests
  y por el mismo código de verificación.
- No se conectó aún el catálogo multirrepo al pipeline de publicación ni a la
  UX `pkg` por fuente (opt-in); `multirepo-catalog.py` es herramienta de
  análisis/catálogo, no modifica el catálogo publicado de `main`.
- Los `broken` de upstream no se corrigen ni se ocultan: se reportan por repo
  para que cada fuente decida.
