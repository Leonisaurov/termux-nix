# ADR 0010 — Planificador común de proveedores S1 antes de mutar el perfil

- **Fecha:** 2026-12-22
- **Estado:** aceptada (P0.A)
- **Contexto:** E2 (libsodium/flex con dos versiones en el mismo cierre) y E5
  (dos instancias de `termux-tools` procedentes del mismo `.deb` con distinto
  `nix-support/termux-deps`) hacían fallar `complete_closure()`/`pkg` al
  intentar añadir todos los paths del cierre como elementos del perfil. Nix
  `buildEnv` detecta el choque de ficheros antes de llegar al verificador
  `termux-nix-closure.py verify`, y el perfil queda revertido con un error que
  no explica la causa ni resuelve el caso legítimo.

## Decisión

1. `scripts/termux-nix-closure.py plan` es el único planificador S1. Recibe:
   snapshot previo (con flag `explicit`), raíces solicitadas, cierre exacto
   del store y catálogo; devuelve JSON determinista `add`, `remove`,
   `selected`, `skipped`, `errors`.
2. El planificador separa **cierre del store** (referencias exactas para
   trazabilidad/reproducibilidad) de **proveedores que se materializan en
   `$PREFIX`**. Para cada nombre lógico elige una única representación activa:
   - Mismo nombre, versión, arch, canal/ABI y sha256 + payload materializable
     idéntico salvo `nix-support/termux-deps`/metadata de grafo => una sola
     instancia (se conserva la activa; se omite la candidata). Nunca se
     sustituye una referencia exacta dentro de un NAR.
   - Versiones distintas: se evalúan `Depends`/`Pre-Depends`, `Provides`
     versionado, `Conflicts`/`Breaks`, canal/ABI y consumidores. Un proveedor
     activo más nuevo que satisface las restricciones evita meter el viejo.
     Un explícito no se cambia en silencio; una dependencia automática
     (`explicit=0`) solo puede subir en el mismo canal/ABI, nunca bajar ni
     cambiar de canal. Incompatibilidad exacta se rechaza con la cadena.
   - `Conflicts`/`Breaks` y colisiones reales de ficheros/symlinks-a-dir se
     verifican sobre el conjunto final antes de mutar nada.
3. El hook del perfil (`termux-nix-profile-hook`) lo usa antes de su único
   `nix profile add` de cierre; las mutaciones anidadas de reemplazo se
   ejecutan con `TERMUX_NIX_NO_ACTIVATE=1`/lock ya sujeto y la limpieza
   conserva una única generación visible. `pkg` de backend moderno (install,
   upgrade, reinstall) y legacy usan el mismo plan con preflight; el perfil no
   se toca si el plan falla.
4. S2 sigue fuera del universo S1: sus roots se conservan pero no se
   materializan ni entran en el cierre S1.

## Consecuencias

- E2/E5 se resuelven sin ocultar colisiones ni reconstruir Nix: no hace falta
  parchear `buildEnv` ni recompilar el port.
- Los errores de lectura/plan son fail-closed (exit != 0), nunca no-op.
- Limitación conocida: la decisión de payload equivalente recorre el árbol de
  los duplicados candidatos; en el catálogo real solo ocurre en colisiones de
  nombre, no en cada paquete. El cierre plano puede añadir una dependencia de
  un candidato descartado; el verificador y futuras mejoras de grafo por
  paquete podrán refinarlo sin cambiar esta interfaz.
