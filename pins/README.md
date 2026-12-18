# Pins de snapshots (`pins/*.json`)

Un pin fija uno o dos snapshots del catálogo (por arquitectura) y marca sus
snapshots para que la poda de retención de `catalog-snapshots` no los elimine.
El esquema lo valida `scripts/remote_flake_lib.py`:

```json
{
  "schema": 1,
  "pin": "mi-release",
  "description": "Snapshot usado por el release X",
  "created": "2026-12-17T00:00:00Z",
  "expires": "2027-12-17",
  "snapshots": {
    "x86_64": {
      "snapshot": "<sid 64 hex>",
      "flake": {
        "sha256": "<sha256 del termux-flake.tar.gz>",
        "size": 12345,
        "narHash": "sha256-...",
        "url": "https://github.com/.../releases/download/catalog-snapshots/flake-x86_64-<sid>.tar.gz"
      }
    },
    "aarch64": { "...": "..." }
  }
}
```

- Los ficheros `pins/*.json` versionados en el repo y los assets
  `pin-<nombre>.json` del Release `catalog-snapshots` se combinan al publicar.
- La poda conserva los snapshots pinneados además de la ventana de 20
  entradas; si un pin vigente apunta a un snapshot ausente, la publicación
  falla (fail-closed).
- `expires` (fecha `YYYY-MM-DD` o `null`): un pin caducado deja de proteger y
  se reporta como `SKIP` en `scripts/verify-pins.py`.
- Proteger metadatos **no** duplica NAR: `scripts/verify-pins.py` comprueba que
  los NAR referenciados por el índice de narinfos pinneado siguen publicados.
  GitHub Releases no es archivo garantizado; para conservación a largo plazo
  exporta el cierre de store fuera de GitHub (ver `docs/REMOTE-FLAKE.md`).
- Un pin también puede fijar un **agregador** inmutable:
  `python3 scripts/gen-remote-flake.py pin --name mi-release
  --aggregator-file termux-multiarch-latest.json --out pins/mi-release.json`
  (guarda `aggregator.id/sha256/narHash/url` y deriva los snapshots de sus
  inputs). `prune-snapshots.py --aggregator-file` y
  `scripts/audit-retention.py` protegen/auditan los snapshots y NAR
  alcanzables; `--orphans-out` solo lista huérfanos no alcanzables.

Crear un pin con los estados publicados (`remote-state-<arch>.json` o
`gen-remote-flake.py state`):

```bash
python3 scripts/gen-remote-flake.py pin --name mi-release \
  --x86-state x86.json --aarch-state arm.json --out pins/mi-release.json
```

No dejes ficheros `*.json.example` dentro de `pins/` como `.json`: la
publicación los leería como pins reales.
