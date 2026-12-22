# M22.3 proyecto declarativo A

Proyecto de usuario con `flake.lock` portable que fija el agregador inmutable
`termux-multiarch` publicado (github Release `catalog-snapshots`), consume el
paquete S2 `s2-zlib` 1.4 y construye un binario real enlazado con zlib con
`termuxpkgs` del catalogo publicado. No contiene rutas locales en el lock.
