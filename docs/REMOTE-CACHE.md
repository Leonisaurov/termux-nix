# Binary cache remota (HTTP plana)

La cache que consume el dispositivo no es un tar: es un árbol HTTP estático
servido por GitHub Pages con los narinfos, y los NAR como assets individuales
de Releases.

```
substituters = https://<owner>.github.io/termux-nix/cache/<arch>
```

## Estructura

- `cache/<arch>/<hash>.narinfo` (GitHub Pages): metadatos del store path.
  Cada `URL:` es **absoluta** y apunta a un NAR concreto de un Release:
  `https://github.com/<owner>/<repo>/releases/download/nar-<arch>-<run>-<shard>/<filehash>.nar.xz`.
  Nix respeta URLs absolutas en el campo `URL` (`parseURLRelative`), así que
  puede descargar un NAR suelto sin descargar el resto de la cache.
- `cache/<arch>/nix-cache-info`: `StoreDir: /data/data/com.termux/files/usr/nix/store`.
- `cache/<arch>/catalog.tsv`: catálogo de `pkg` (`nombre<TAB>versión<TAB>store path`).
- `cache/<arch>/manifest.json`: número de narinfos, filas de catálogo, sha256
  del índice y clave pública con la que está firmado.
- `cache/<arch>/public.key`: clave pública ed25519 de producción
  (`termux-catalog`; la misma que `keys/cache-public.key`).

## Cadena de confianza

Los narinfos se re-firman con la clave de producción durante
`scripts/publish-cache.sh` (`nix store sign`), después de verificar el NAR
(`FileHash`/`FileSize` y `NarHash`/`NarSize`) y antes de reescribir la URL.
Como la URL no forma parte de la huella firmada, reescribirla no invalida la
firma. `require-sigs` sigue activo: un NAR o narinfo sin firma de
`trusted-public-keys` se rechaza en el dispositivo.

## Publicación incremental

`scripts/publish-cache.sh` procesa los tars del Release del catálogo de uno en
uno y guarda estado en `cache-publish-state-<arch>.json`:

1. descarga un tar de cache y extrae sus narinfos y NAR;
2. firma con la clave de producción y verifica firmas y contenido;
3. verifica hashes, tamaños y estructura con `scripts/cache-index.py`;
4. reescribe cada `URL:` a la URL absoluta del NAR y reparte los NAR nuevos en
   shards de 900 assets (`nar-<arch>-<run>-<shard>`);
5. sube los NAR a sus Releases y solo entonces actualiza el índice acumulado
   (`narinfo-index-<arch>.tar.gz`) y el estado;
6. despliega GitHub Pages con el índice.

Un tar ya procesado no se repite; un NAR con el mismo `FileHash` no se sube dos
veces. Al procesar el último tar, el script cruza el checkpoint del catálogo y
las referencias del índice completo: ningún paquete marcado como convertido
puede quedarse sin narinfo y ninguna referencia puede quedar colgando.

## Verificación

El workflow `publish` termina con un job que, en un store lógico limpio:

1. consulta el narinfo por HTTPS (`nix path-info --store <url> <path>`);
2. realiza un path con cierre completo con `require-sigs true` y la clave de
   producción, sin cache local;
3. comprueba que lo materializado coincide exactamente con el cierre (solo se
   descargaron los NAR necesarios).

`scripts/pick-verifiable-path.py` elige el path a verificar cuando el índice
aún es parcial.

## Límites de la infraestructura

- GitHub Pages aloja los narinfos (texto, ~14 MB para 3 000 paths), no el
  store: el límite de 1 GB del sitio no da para los NAR.
- Los NAR son assets individuales de Releases. El `GITHUB_TOKEN` de Actions
  tiene un límite de peticiones por hora que obliga a repartir la publicación
  en varios runs; el workflow espera al reset y reanuda por estado.
- Cada run de `publish` procesa como mucho `max_tars` tars (un tar es la
  unidad de consistencia: si se corta, el índice no se actualiza).
- La subida de NAR va en paralelo por la API de uploads; antes de confirmar el
  índice se comprueba que cada asset prometido existe de verdad en su Release.

