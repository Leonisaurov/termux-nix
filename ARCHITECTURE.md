# ARCHITECTURE.md

Arquitectura **real** del proyecto (lo implementado y lo decidido). Lo que aún
no existe se marca como planificado. Decisiones puntuales: `docs/adr/`.

## Principio

Nix se adapta a Termux/Android, no al revés:

- binarios Bionic nativos (no glibc, no proot);
- store dentro del directorio escribible de Termux;
- catálogo basado en paquetes nativos de Termux;
- sin root ni daemon.

## Componentes

```
┌─────────────────────────────── Android / Termux oficial ───────────────────────────────┐
│ $PREFIX = /data/data/com.termux/files/usr                                                │
│                                                                                        │
│  bin/nix ──► libnix*.so (Bionic, RUNPATH $PREFIX/lib)                                    │
│     │                                                                                  │
│     ├── store  $PREFIX/nix/store            (inmutable, paths con hash)                   │
│     ├── estado $PREFIX/nix/var/nix          (SQLite, perfiles, gcroots, logs)             │
│     └── config $PREFIX/etc/nix/nix.conf     (single-user, sandbox=false)                  │
│                                                                                        │
│  generación del sistema ──► symlinks de $PREFIX (excepto nix/) ──► store paths          │
│  bin/pkg (frontend propio) ──► nix profile / catálogo Termux                             │
└────────────────────────────────────────────────────────────────────────────────────────┘
        ▲
        │ binary cache propia (NAR + narinfo firmados ed25519)
        │ catálogo Termux (índice APT firmado → .deb → store paths)
        │
   CI / repositorio publicado
```

## Piezas del repo

| Pieza | Ruta | Estado |
| --- | --- | --- |
| Overlay de recetas Termux | `packages/` | recetas escritas; CI de termux-packages pendiente |
| Parches de port | `packages/nix/*.patch`, `docs/PATCHES.md` | aplicados y verificados en build manual |
| Conversor APT→Nix | `scripts/termux-apt-to-nix.py` | prototipo funcional (hello, ripgrep, git, python) |
| Banco de pruebas | `dev/termux-runtime-harness` | heredado; adaptar al producto |
| Documentación | raíz + `docs/` | viva |

## Store y estado

- `store-dir`: `$PREFIX/nix/store` (ADR-0003, propuesta validada en laboratorio).
- `localstatedir`: `$PREFIX/nix/var`; `sysconfdir`: `$PREFIX/etc`.
- `allow-symlinked-store = true` porque `/data/data/com.termux` es un symlink.
- Sin daemon: single-user (ADR-0004).
- Sandbox: `false` por ahora (ADR-0005); se documenta la pérdida de aislamiento.

## Modelo de paquetes (S1, prefijo fusionado)

1. El `.deb` oficial se verifica (SHA256 del índice APT firmado) y se
   descomprime en un store path.
2. La derivación declara sus dependencias Termux en
   `nix-support/termux-deps`, de modo que Nix registra el cierre real.
3. Una generación de perfil materializa los archivos en `$PREFIX` mediante
   symlinks (excepto el propio `nix/`).
4. Los ELF siguen resolviendo por `RUNPATH=$PREFIX/lib`, como en Termux.
5. Rollback = cambiar de generación y re-materializar.

Limitaciones conocidas: sin aislamiento por paquete en runtime, conffiles
mutables y scripts de mantenimiento necesitan una capa propia
(`PACKAGE-CONVERSION.md`).

## Distribución: CI construye, el dispositivo sustituye

GitHub Actions (contenedor oficial de termux-packages) compila Nix y el
catálogo. Los teléfonos **no compilan**: descargan NARs y narinfo firmados de
nuestra binary cache (GitHub Releases para NARs grandes y Pages para metadata).
El `nix` del dispositivo se configura con `substituters` y
`trusted-public-keys`; los builds locales quedan para desarrollo explícito.
Consecuencia: CI y dispositivo deben compartir exactamente el mismo
`store-dir` e inputs, porque el store path es la identidad del artefacto
(ADR-0008).

## Sandbox

Tres modos planificados, prioridad al más simple (ADR-0005):

- `none` (default): `sandbox = false`, documentado.
- `nix`: sandbox original, solo si la sonda de namespaces en runtime lo permite.
- `proot`: experimental autorizado; envuelve **solo al builder** con proot
  (Nix sigue nativo). No es un sandbox de seguridad equivalente.

## Bootstrap

Dos capas (detalle en `BOOTSTRAP-DESIGN.md`): paquete puente instalado por APT
y, después, importación del cierre de Nix al store y activación por
generaciones. Implementado (M7, Termux Runtime): `nix-bootstrap-init`
(stores, perfil firmado, catálogo, journal) y `termux-nix switch` para
coexistencia reversible con APT. Pendiente: activación de la generación en
`$PREFIX` (capa 2).

## Flujo de datos del catálogo

```
Packages index firmado (Termux APT)
   │  SHA256 por .deb
   ▼
conversor ──► packages.json ──► derivaciones ──► store paths
   │                                              │
   │                                              ▼
   └────────── informe de cobertura        binary cache firmada
                                                 │
                                                 ▼
                                         nix profile / sistema
```

## Flake del catálogo (`termux`)

`scripts/gen-flake.py` reconstruye offline el `.drv` (ATerm exacto) de cada
paquete desde `packages.json` y emite un flake con `packages.<sistema>` y
`legacyPackages.<sistema>` (`x86_64-android` / `aarch64-android`). El
`drvPath` es perezoso (`builtins.toFile`): `nix search`/`nix flake show` no
descargan `.deb` ni materializan el catálogo; `nix build`/`profile`/`shell`
realizan el **mismo store path** de la cache firmada sin compilar. Se
publica firmado como `termux-flake.tar.gz` en Pages y el bootstrap instala un
registro local `termux` (`path:$PREFIX/nix/etc/termux-flake`). Detalle y
limitaciones en `docs/FLAKE-DESIGN.md`.

## CI focalizada

`workflow_dispatch` permite elegir arquitectura, paquetes y `eval_only` en
`build.yml`, y arquitectura/paquetes canario en `catalog.yml`
(`build-catalog.sh --package`). Las caches de termux-packages se separan por
receta; `scripts/impact.py` clasifica un cambio en niveles (estático, eval,
cache, build focalizado, integración, global) distinguiendo reevaluar de
reconstruir. `flake-eval.yml` valida el flake contra Nix 2.36 sin construir
paquetes.

## Modos de uso

- **A. Coexistencia**: APT sigue administrando `$PREFIX`; Nix vive en
  `$PREFIX/nix` y expone herramientas propias. No debe pisar archivos de APT.
- **B. Gestor principal**: Nix administra el árbol de `$PREFIX` por
  generaciones; APT deja de ser operativo tras el bootstrap.

## Estado de madurez

| Aspecto | Estado |
| --- | --- |
| Nix compila en Bionic | probado (Termux Runtime x86_64) |
| Nix ejecuta y administra store | probado (nivel 2) |
| aarch64 | build CI OK; ejecución QEMU; dispositivo pendiente |
| Android real | emulado (Droidloom x86_64); teléfono físico **no validado** |
| Catálogo completo | completo y auditado en ambas arquitecturas (salvo `octomap-static`, no instalable por violación upstream) |
| Bootstrap/switch de coexistencia | implementado y validado en Termux Runtime (M7) |
| Nix como gestor principal | bootstrap publicado y validado (Release `m10.1`) |
