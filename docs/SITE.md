# Sitio oficial (`site/`) y sus datos

La página pública es `site/index.html`; se publica en GitHub Pages junto con
la binary cache plana y el flake remoto (`scripts/build-pages-tree.sh`). No es
solo un sitio estático: el mismo despliegue sirve `cache/<arch>` y
`cache/termux-multiarch`, así que **nunca** debe subirse únicamente `site/`
sin reconstruir el árbol completo.

## Fuente central de datos

`site/data.json` evita duplicar a mano en el HTML la versión estable, los
bootstrap, la versión de Nix, las cantidades del catálogo, las plantillas, los
S2 verificados y el estado de compatibilidad. Lo genera
`scripts/site-data.py` a partir de:

- `pins/*.json` (el pin más reciente por `created` da la release estable);
- los manifiestos `bootstrap-<arch>.tar.gz.json` y `.sha256` de esa release
  (se comprueba que ambos coincidan);
- `cache/<arch>/` ya montado en `build-pages-tree.sh` (`manifest.json`,
  `catalog.tsv`, `snapshot.json` y `termux-flake.tar.gz`);
- `cache/termux-multiarch/latest.json` (o su copia publicada);
- `s2/packages.json` y `nix/termuxpkgs/templates/`.

En cada publicación, `scripts/build-pages-tree.sh` ejecuta el generador sobre
el árbol `DEST/cache` recién montado y reemplaza `DEST/data.json`. Si la
generación falla (por ejemplo, un corte de red al leer el manifiesto de la
release), se conserva el `site/data.json` versionado y el despliegue continúa.

El HTML solo contiene marcadores `data-site="ruta.del.json"` /
`data-site-href="ruta.del.json"` y un script pequeño que los rellena al cargar
`data.json`; no hay versiones repetidas en el HTML.

## Regenerar y previsualizar en local

Con red (consulta la release, la caché publicada y el agregador vigente):

```bash
python3 scripts/site-data.py --out site/data.json
python3 -m http.server 8080 --directory site
# abrir http://localhost:8080/ (no file://: fetch y el portapapeles necesitan HTTP)
```

Pruebas sin red ni builds:

```bash
python3 -m unittest tests.test_site -v
```

El workflow `pages.yml` ejecuta `tests.test_site` antes de montar el árbol y
`publish.yml` publica el sitio en su job `pages` junto al índice de la caché.

## Validación manual recomendada tras editar el sitio

1. Revisar la página en escritorio y móvil (sin desbordamiento horizontal).
2. Probar enlaces internos/externos y botones de copiar.
3. Confirmar en el despliegue que siguen existiendo
   `cache/<arch>/nix-cache-info`, `catalog.tsv`, `termux-flake.tar.gz`,
   `cache/termux-multiarch/latest.json` y `cache/termux-multiarch/flake/`.
4. Comprobar que el sitio público sirve el `data.json` actualizado y la
   versión estable coincide con el último pin/release.
