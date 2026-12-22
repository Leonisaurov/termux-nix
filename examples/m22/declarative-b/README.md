# M22.3 proyecto declarativo B

Proyecto de usuario con `flake.lock` portable que consume una version anterior
del mismo paquete S2 (`s2-zlib-legacy` 1.3.2, fixture S2 reproducible publicado
en `m22-fixtures` con NAR firmados en la cache existente) y construye el mismo
binario C con `termuxpkgs`. Su lock es independiente del proyecto A.
