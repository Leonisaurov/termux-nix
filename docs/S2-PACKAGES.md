# S2-PACKAGES.md — derivaciones S2 reproducibles en catálogo y flake

> **Estado M22.2 (2026-12-22):** **12 paquetes `verified-s2` en x86_64 y
> aarch64 4 KiB** (`brotli`, `dos2unix`, `libandroid-support`, `libbz2`,
> `libexpat`, `libffi`, `liblzma`, `pigz`, `ripgrep`, `sl`, `zip`, `zlib`),
> con `bindings` por arquitectura en `s2/packages.json` verificados contra los
> manifiestos `s2-cache` y P1 real rc2: AVD x86_64 `51326886033` (113 PASS/0
> SKIP) y MicroVM aarch64 4 KiB `51326886033` (109 PASS/0 SKIP, SELinux
> enforcing; 1 reintento `AVISO-NIX2176`; evidencia
> `docs/evidence/m22/final/s2-p1-x86_64-51326886033.log`,
> `docs/evidence/m22/final/s2-p1-aarch64-51326886033.{log,json}`), con
> histórico rc1 `51202263907`/`51222877465` (113 PASS ambos) y pre3
> `51173980232` como base. El agregador final `termux-multiarch-95c626f9…`
> publica ambos flakes con `verified-s2` y `binding` por arquitectura;
> evidencia detallada en `docs/M22-REPORT.md` y `docs/evidence/m22/`. El
> histórico inferior se conserva como corte de M20/M21 (solo x86_64 en aquel
> momento).


Estado vigente (2026-12-18; base técnica de `1b34ddd`/`3d47a44`):
**implementado en código y validado con tests locales de generación, builder,
binding y estática** (`scripts/s2-package.py`, `scripts/s2-build.py`,
`scripts/s2-verify.py`, `scripts/publish-s2.sh`, `s2/packages.json`,
`scripts/gen-flake.py --s2-packages`, `.github/workflows/s2-package.yml`,
`tests/test_s2_packages.py`).

- El builder S2 usa **patchelf 0.19.3 binario estático x86_64 fijado por
  sha256** en `hostTools` (`s2/packages.json`: `artifactSha256`
  `38861b17…1667` de la tarball y `binarySha256` `3acab15a…ed56` del
  binario), materializado en el `.drv` como `inputSrc`
  (`host-tool-patchelf.pin`) y ejecutado por ruta absoluta
  `/data/data/com.termux/files/usr/host-tools/patchelf-0.19.3/bin/patchelf`.
  Ya no existe `--patchelf auto` ni resolución por `PATH`; el builder valida
  el sha256 del binario y la versión antes de usarlo, y registra la identidad
  en metadata/report. Si el binario no coincide con `binarySha256`, el build
  falla.
- El workflow `s2-package` **pre-realiza solo el cierre S1** (origen/deps/
  herramientas) con substituters permitidos y ejecuta cada construcción S2
  con `--option substitute false --option substituters ''` en un store/estado
  limpio, comprobando que el `outPath` S2 no existía antes; así el builder S2
  se ejecuta de verdad en las **dos builds independientes** y falla si
  difieren `outPath`/`NarHash`/clase. El JSON de build emite `narHash`,
  hashes de receta/transform/scripts, identidad de herramientas y el bloque
  `reproducibility` con la garantía de no sustitución.
- **`verified-s2` está ligado al artefacto exacto** (`binding` con outPath,
  NarHash, arch, versión, recipeHash, transformHash, scripts y tools): si
  cambia cualquiera, `meta.autonomy` degrada automáticamente a
  `static:<clase>`/`unclassified` y `s2-verify.py`/`publish-s2.sh` rechazan
  publicar un `verified-s2` cuyo binding no coincida con el NarHash real.
- **`s2-ripgrep` es `verified-s2` vigente (x86_64 4 KiB)**: binding completo
  verificado contra el artefacto publicado:
  `outPath /data/data/com.termux/files/usr/nix/store/5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1107fcf45b75f95b1d0bd342f342b587ddc76582d63611bb3cc8e161f`,
  `transformHash 23f1f0deb21140e1f801214df1e7de166b68bb44cd18be1a091d16670161edde`,
  hashes de scripts (`classify-autonomy.py 46a5a2fd…`, `s2-adapt.py
  c3345721…`, `s2-build.py a5cf2900…`) y `hostTools.patchelf` 0.19.3
  (`artifactSha256 38861b17…1667`, `binarySha256 3acab15a…ed56`). Evidencia:
  build reproducible `50218401752` (dos builds independientes con
  sustitución deshabilitada), P1 publicado `50220527508` (`FAILS=0`: eval/
  build de `termux#s2-ripgrep`, `rg` real en `env -i`, referencias/cierre sin
  `.deb`, firma `nix store verify --sigs-needed 1`, perfil alterno/
  rollback/remove, GC con root, `$PREFIX`/store original intactos; además
  `termux#s2-zlib` instalado en perfil alterno gen2), y re-ejecución
  `s2-package` `50222568419` **success** (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`, publicado en cache S2:
  x86_64 4509 narinfos, aarch64 4775). El snapshot x86_64 `01aca19b…` ya
  incluye `verified-s2`; revisión crítica modo B (APROBAR CON CONDICIONES) y
  tests actualizados.
- **`s2-zlib` es `verified-s2` vigente solo en x86_64 4 KiB** desde
  2026-12-18: binding completo verificado contra el artefacto publicado:
  `outPath /data/data/com.termux/files/usr/nix/store/i1wq6hq67v6k9993j9z21zhcq1gyyi37-termux-s2-zlib-1.4-x86_64`,
  `narHash sha256:0fgf8m0gcxmphjy35013ydr75q0p362by308h4d6fd9rl3nx5bi2`,
  `recipeHash 83c85d749caab8d166779929e18187e9a2dbab502c61fac1178aa400ec01b11c`,
  `transformHash 23f1f0deb21140e1f801214df1e7de166b68bb44cd18be1a091d16670161edde`,
  hashes de scripts y `hostTools.patchelf` 0.19.3 (`artifactSha256
  38861b17…1667`, `binarySha256 3acab15a…ed56`). Evidencia: build
  reproducible `50222568419` (dos builds independientes con sustitución
  deshabilitada, que incluye `s2-zlib` y `s2-ripgrep`) y P1 funcional
  publicado **`50240735426` success `FAILS=0`** (bootstrap m18, AVD x86_64
  4 KiB; log archivado en `docs/evidence/m19/s2-p1-zlib-50240735426.log`):
  `nix eval`/`nix build` de `termux#s2-zlib` coincide con
  `s2-packages.json`, `lib/libz.so.1.4`, test C `compress`/`uncompress` real
  contra el output publicado en `env -i PATH=/system/bin` (`zlib-version=1.4`),
  referencias/cierre incluyen el origen S1 y sin `.deb`, firma de caché
  `nix store verify --sigs-needed 1`, perfil alterno add/rollback/remove y
  GC con root conserva el output y el test C sigue ejecutando tras GC;
  `$PREFIX`/store intactos. Re-ejecución `s2-package` **`50242401836`
  success** (`autonomy=verified-s2`, `bindingMatches=true`,
  `bindingMismatches=[]` en x86_64; aarch64 `static:autonomous`). Histórico: se adaptó como `path-adaptable` en el
  P1 `50197791076` (sin patchelf fijado); con patchelf 0.19.3 fijado el
  adaptado actual clasifica `autonomous` (`lib/libz.so.1.4:
  elf-dynamic-bionic`) y el run CI `s2-package` `50217416621` falló solo
  porque la receta esperaba `path-adaptable` (corregido). Antes de esta
  evidencia quedaba `verified: false`/`static:autonomous`. Solo x86_64
  4 KiB; no validado en aarch64 ni 16 KiB.

Histórico: el workflow `s2-package` se ejecutó (`50199845957`,
`50202187561`) y `s2-ripgrep` fue `verified-s2` en el snapshot `04bc74fc…`
con la evidencia P1 `50197791076` en AVD x86_64 4 KiB y revisión crítica modo
B; esa declaración histórica aplica solo al artefacto publicado entonces y
quedó invalidada al fijar patchelf 0.19.3 / cambiar receta/scripts/
herramienta; no se traslada al artefacto nuevo sin repetir build reproducible
+ P1. La entrega inicial (2026-12-17) no tenía ningún `verified-s2` y las
recetas iniciales estaban `unclassified`; los párrafos que describen ese
estado inicial se conservan etiquetados.

## 1. Objetivo y alcance

Convertir paquetes S2 seleccionados del catálogo en **derivaciones Nix
input-addressed reproducibles**, construibles desde el flake publicado en un
runner Linux sin compilar paquetes Termux:

- el cierre S1 (paquete origen, dependencias del cierre y herramientas del
  catálogo) se **sustituye** desde la cache binaria firmada
  (`require-sigs = true`);
- el builder ejecuta la adaptación determinista S1 → S2 con el prefijo Termux
  falso, `python3` del host y **patchelf 0.19.3 fijado** (`hostTools`, ruta
  exacta, pin como `inputSrc`), **sin ejecutar binarios Termux**;
- la salida tiene un `outPath` calculable offline y un `.drv` cuyo grafo
  declara todas las entradas (`inputDrvs` + `inputSrcs`);
- los paquetes S2 conviven con S1: el catálogo `pkg`/`catalog.tsv` y los
  atributos S1 (`ripgrep`, `zlib`, …) **no se tocan**; los S2 se exponen con
  atributo propio `s2-<nombre>` (`s2-ripgrep`, `s2-zlib`);
- `verified-s2` solo se declara con evidencia P1 completa y revisión en la
  receta; hasta entonces queda `unclassified`/`static:<clase>`.

El adaptador y la evidencia P1 runtime pertenecen al frente `s2p1`
(`scripts/classify-autonomy.py`, `scripts/s2-adapt.py`,
`ci/android-s2.sh`); este frente los usa sin modificarlos.

## 2. Derivación reproducible S2

`scripts/s2-package.py` reconstruye la derivación con las mismas reglas de
serialización de Nix 2.36 que `scripts/gen-flake.py` (`Derive(...)`,
`makeStorePath`, `makeOutputPath`, `hashDerivationModulo` enmascarado):

- **nombre**: `termux-s2-<pname>-<versión-saneada>-<arch>` (p.ej.
  `termux-s2-ripgrep-16.0.0-x86_64`), `system = <arch>-android`,
  `builder = $PREFIX/bin/bash`, `PATH = $PREFIX/bin` (prefijo falso en CI).
- **args**: `["-c", script]` donde el script ejecuta
  `python3 <store>/s2-build.py --origin <origin-out> --out "$out" ...` con
  las transformaciones de la receta. No hay código de Termux en el builder.
- **`inputDrvs`** (fachada materializada con `builtins.toFile`):
  - el `.drv` del **paquete origen** S1 (fachada del catálogo, mismo
    `outPath` firmado);
  - los `.drv` de las **dependencias del cierre** (`closureDeps` de la
    receta, p.ej. `pcre2` para `ripgrep`), cuyos `lib/` se pasan como
    `--closure-lib`;
  - los `.drv` de las **herramientas de catálogo** declaradas en `tools`
    (no es el caso de `patchelf`, que ya no se declara ahí).
- **`inputSrcs`**: los scripts versionados materializados como texto
  (`builtins.toFile` con su SHA-256 y store path de texto calculado offline):
  `scripts/s2-build.py`, `scripts/s2-adapt.py` y
  `scripts/classify-autonomy.py`, **más un pin de texto por cada hostTool**
  (`host-tool-patchelf.pin`) con `version=0.19.3`, `artifactUrl` de la
  tarball binaria x86_64,
  `artifactSha256=38861b171079e440b25ac86483284f690d0ee7921dba98b0c8fe04a9b0a11667`,
  `binarySha256=3acab15a88e5150b394a051fa573a0bc4faf354decfa8710c901bfa1a051ed56`
  y `path` absoluto. El `.drv` embebe los store paths de scripts y pins, de
  modo que cambiar la herramienta/versión/fuente/binario cambia el `.drv` y
  el `outPath`; el builder recibe `--patchelf <ruta exacta>`,
  `--patchelf-version 0.19.3`, `--patchelf-artifact-sha256 <sha>`,
  `--patchelf-binary-sha256 <sha>` y `--host-tool-pin <store-path>` (nunca
  `auto` ni `PATH`).
- **`outPath`**: `makeOutputPath(hash(fully masked drv), drv_name)`, igual que
  el catálogo S1; el `.drv` de la fachada es
  `make_store_path("text", sha256(full_drv), drv_name + ".drv")` y se
  materializa perezosamente en el flake con `builtins.toFile`.

El builder `scripts/s2-build.py`:

1. copia el origen a un staging temporal y ejecuta el adaptador versionado
   (`s2-adapt.py` con `classify-autonomy.py` copiados a un directorio
   temporal con el layout que espera; `--stage-parent` dentro del temporal);
   si usa `patchelf`, exige `--host-tool-pin`, verifica que el binario
   existe/es ejecutable, que su sha256 coincide con `binarySha256` del pin
   (antes de ejecutarlo), que `patchelf --version` coincide exactamente con
   `patchelf <version>` y que la ruta pedida es la del pin; rechaza
   `--patchelf auto` y rutas relativas; registra el sha256 del binario en
   metadata (`host_tool.patchelf.binary_sha256`) y en el log/report;
2. en `--text-map`/`--map`/`--interpreter`, el token `@OUT@` se sustituye por
   el store path de salida (`$out`), permitiendo que una receta reescriba
   `$PREFIX` a su propio output sin conocer el hash;
3. copia el resultado a `$out` con normalización determinista: directorios
   `0555`, ficheros `0444` o `0555` si eran ejecutables, symlinks tal cual,
   recorrido ordenado por nombre, `mtime`/`atime` fijos (1 s tras epoch),
   sin timestamps en metadatos;
4. conserva `nix-support/termux-meta` y `nix-support/termux-s2` (añade
   `builder=s2-package-v1`, `recipe_attr=...`, `recipe_origin=...`,
   `result_class=...` y `host_tool.<name>.{version,artifact_url,artifact_sha256,binary_sha256,path,pin_sha256}`
   a las líneas deterministas del adaptador);
5. el origen no se modifica: `s2-adapt.py` verifica el manifiesto SHA-256
   antes/después y falla si cambia.

`scripts/s2-package.py` también calcula el `outPath`/`drvPath` esperados y
emite el JSON de derivaciones (`s2-packages.json`) sin Nix; sus tests son
Python puro.

## 3. Receta declarativa (`s2/packages.json`)

```json
{
  "schema": 1,
  "hostTools": {
    "patchelf": {
      "version": "0.19.3",
      "artifactUrl": "https://github.com/NixOS/patchelf/releases/download/0.19.3/patchelf-0.19.3-x86_64.tar.gz",
      "artifactSha256": "38861b171079e440b25ac86483284f690d0ee7921dba98b0c8fe04a9b0a11667",
      "binarySha256": "3acab15a88e5150b394a051fa573a0bc4faf354decfa8710c901bfa1a051ed56",
      "path": "/data/data/com.termux/files/usr/host-tools/patchelf-0.19.3/bin/patchelf"
    }
  },
  "packages": {
    "ripgrep": {
      "attr": "s2-ripgrep",
      "origin": "ripgrep",
      "closureDeps": ["pcre2"],
      "tools": [],
      "hostTools": ["patchelf"],
      "transform": {
        "rpathMode": "auto",
        "textMaps": ["/data/data/com.termux/files/usr=@OUT@"],
        "wraps": []
      },
      "originClass": "path-adaptable",
      "class": "autonomous",
      "verified": true,
      "verifiedArches": ["x86_64"],
      "evidence": "...",
      "run": "50197791076",
      "review": "...",
      "binding": {
        "outPath": "...", "narHash": "sha256:...", "arch": "x86_64",
        "version": "16.0.0", "recipeHash": "...", "transformHash": "...",
        "scripts": {"s2-build.py": "...", "s2-adapt.py": "...", "classify-autonomy.py": "..."},
        "tools": {"patchelf": {"version": "0.19.3", "artifactUrl": "...", "artifactSha256": "...", "binarySha256": "...", "path": "..."}}
      },
      "pending": "..."
    },
    "zlib": {
      "attr": "s2-zlib", "origin": "zlib",
      "closureDeps": [], "tools": [], "hostTools": ["patchelf"],
      "transform": {"rpathMode": "auto",
        "textMaps": ["/data/data/com.termux/files/usr=@OUT@"], "wraps": []},
      "originClass": "path-adaptable", "class": "autonomous",
      "verified": false, "evidence": "", "run": "", "review": "",
      "pending": "Falta P1 funcional específico de zlib publicado y binding/review reales; el run 50217416621 falló solo por exigir path-adaptable (el adaptado actual clasifica autonomous)"
    }
  }
}
```
(El bloque anterior es esquema ilustrativo de los campos; los valores efectivos vigentes están en `s2/packages.json`.)

Campos por paquete:

- `attr` (por defecto `s2-<origin>`): atributo Nix en el flake; no puede
  colisionar con un attr S1 (si colisiona, el paquete S2 se omite y se anota).
- `origin` (por defecto la clave): nombre APT en `packages.json` que debe
  estar expuesto por el flake S1 (mismo `outPath` que `catalog.tsv`).
- `closureDeps`: nombres APT de dependencias cuyo `<outPath>/lib` se pasa al
  adaptador como `--closure-lib` y cuyos `.drv` entran en `inputDrvs`.
- `tools`: nombres APT de herramientas del catálogo que entran en
  `inputDrvs`; **no** se ejecutan en el builder. `patchelf` queda prohibido
  aquí para eliminar la ambigüedad anterior: se declara en `hostTools`.
- `hostTools`: lista de nombres referenciados al objeto raíz `hostTools`
  (`version`, `artifactUrl`, `artifactSha256`, `binarySha256`, `path`
  absoluto). El pin se mete como `inputSrc` en el `.drv`; el builder exige la
  ruta exacta, verifica el sha256 del binario y la versión al ejecutar. El
  workflow `s2-package` descarga la tarball binaria estática x86_64 de
  patchelf 0.19.3, verifica `artifactSha256` y `binarySha256` y la instala en
  `path` (nunca `apt` ni `PATH`); si el binario no coincide con
  `binarySha256`, el paso/build falla. Cómo actualizar: cambiar versión,
  `artifactUrl`, `artifactSha256` y `binarySha256` en `hostTools` y las
  constantes equivalentes del workflow, re-ejecutar `s2-package` y P1, y
  actualizar el `binding` de los `verified-s2` (cualquier cambio invalida el
  binding y cambia `outPath`). La identidad exacta (versión, URL, sha256 de
  artefacto y binario, ruta) queda en el `.drv` y en el JSON/reporte de build.
- `transform`: `prefix` (default prefijo Termux), `rpathMode`
  (`auto|origin|closure`), `maps` (`OLD=NEW`, NEW absoluto o `@OUT@`),
  `interpreters` (`NAME=STORE`), `textMaps` (`OLD=NEW`, NEW puede ser
  `@OUT@`), `wraps` (rutas relativas) y `shebangMax` (32..4096, default 255).
  Las claves desconocidas son error de receta.
- `originClass`: clase estática conocida del origen (informativa, validada
  contra las clases de `docs/S2-AUTONOMY.md`).
- `class`: clase esperada del **output adaptado** (`autonomous`…). Si está
  vacía o es inválida, `meta.autonomy` es `unclassified`.
- `verified`: booleano JSON (no se acepta `"true"` cadena).
- `evidence` / `run`: texto no vacío con la evidencia P1 real (run, fecha,
  log/artefacto). `review`: texto no vacío de la revisión (p.ej. crítico
  modo B). `verifiedArches` (opcional): lista de arquitecturas cubiertas por
  la evidencia; si se declara y la arquitectura no está, degrada.
- `binding` (obligatorio para `verified-s2`): liga la evidencia al artefacto
  exacto con `outPath`, `narHash`, `arch`, `version`, `recipeHash`,
  `transformHash`, `scripts` (sha256 por script) y `tools` (identidad de cada
  hostTool, incluido `binarySha256`). Cualquier cambio en receta, transform,
  scripts, herramienta (artefacto o binario), versión, arch o outPath
  invalida el binding; `s2-package.py` degrada a `static:<clase>` y anota el
  motivo en `report.autonomy.ignored`. `s2-verify.py` recalcula
  `transformHash`, `recipeHash`, hashes/store paths de scripts y comprueba
  `binarySha256` del binario real antes de aceptar el binding.
- `pending`: texto opcional con lo que falta para (re)verificar; no concede
  autonomía.

`meta.autonomy` fail-closed (`resolve_s2_autonomy`):

| Condición | `meta.autonomy` |
| --- | --- |
| `verified != true` y `class` válida | `static:<class>` |
| `verified != true` y `class` vacía/inválida | `unclassified` |
| `verified == true`, falta `class`/`evidence`-`run`/`review`/`verifiedArches` o clase no verificable | degrada a `static:<class>` o `unclassified` y anota motivo en `s2.autonomy.ignored` |
| `verified == true`, `class == autonomous`, evidencia/revisión y `binding` completo que coincide con outPath/recipeHash/transformHash/scripts/tools/arch/version (y `narHash` con formato/real) | `verified-s2` |
| cualquier campo del `binding` ausente o distinto (outPath, NarHash, arch, versión, receta, transform, scripts, herramienta) | degrada a `static:autonomous` y anota `verified-s2 invalidado por binding: ...` |

Solo `autonomous` está en la allowlist de `verified-s2` (misma política que
`gen-flake.py --autonomy-json`). Nunca se deduce `verified-s2` de la clase
estática ni se aceptan booleanos/números como evidencia. El `narHash` no se
puede recalcular offline: `s2-package.py` exige que el binding lo declare y
`s2-verify.py`/`publish-s2.sh` comparan el `NarHash` real (`nix-store -q
--hash` / narinfo) con el binding y fallan si difiere.

Estado vigente de recetas (2026-12-18, corte final):

- `s2-ripgrep`: `class: autonomous`, `verified: true`, `verifiedArches:
  ["x86_64"]`, `run: 50220527508`, responsabilidad/review crítico modo B
  (APROBAR CON CONDICIONES) y binding completo verificado al artefacto
  publicado `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`
  (`narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`, hashes de
  scripts y `hostTools.patchelf` 0.19.3 `38861b17…`/`3acab15a…`). Evidencia:
  build reproducible `50218401752`, P1 publicado `50220527508` (`FAILS=0`) y
  `s2-package` `50222568419` success (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`; cache S2 x86_64 4509
  narinfos / aarch64 4775). El snapshot x86_64 `01aca19b…` expone el
  `verified-s2`. El `verified-s2` histórico de `50197791076` (`b3azjls8…`,
  `sha256:05np6ppl…`) quedó invalidado al fijar patchelf 0.19.3 y no se
  traslada.
- `s2-zlib`: `originClass: path-adaptable`, `class: autonomous` (adaptado
  observado con patchelf 0.19.3 fijado; el run CI `50217416621` falló solo
  porque la receta exigía `path-adaptable`), **`verified: true`** solo
  x86_64 4 KiB con `verifiedArches: ["x86_64"]`, `run: 50240735426`, binding
  completo al artefacto `i1wq6hq6…-termux-s2-zlib-1.4-x86_64`
  (`narHash sha256:0fgf8m0g…`, `recipeHash 83c85d74…`, `transformHash
  23f1f0de…`, scripts y `hostTools.patchelf`), evidence y review; `pending`
  vacío. Evidencia: build reproducible `50222568419` y P1 funcional
  publicado `50240735426` (`FAILS=0`: eval/build, test C roundtrip en
  `env -i`, refs/cierre sin `.deb`, firma `--sigs-needed 1`, perfil
  alterno/rollback/remove, GC con root y re-ejecución). El P1 histórico
  `50197791076` se adaptó sin patchelf fijado como `path-adaptable`; antes
  de este run el estado era `verified: false`/`static:autonomous`. No
  validado en aarch64 ni 16 KiB (en esas arquitecturas degrada a
  `static:autonomous`).
- La evidencia P1 de `ci/android-s2.sh` (artefacto/log del run AVD) fue la
  fuente para `50220527508`; la fase **P1-publicado** ejecutó el
  `termux#s2-ripgrep` del flake publicado/cache firmada (eval/build, `env
  -i`, referencias/cierre sin `.deb`, `nix store verify --sigs-needed 1`,
  perfil alterno/rollback/remove y GC con root), sin que el script declare
  `verified-s2` por sí solo; la declaración vigente de `s2-ripgrep` se
  sustenta en la receta/binding, la revisión crítica y los runs citados.

## 4. Flake y catálogo: convivencia S1/S2

`gen-flake.py` añade el flag opcional `--s2-packages FILE`:

- los paquetes S1 se generan y filtran contra `catalog.tsv` **como siempre**;
  `catalog.json`, `packages.tsv`, `catalog.tsv` y el attr S1 no cambian;
- con receta, `scripts/s2-package.py` construye `s2-packages.json` (datos de
  cada derivación S2, scripts versionados embebidos con su contenido, paths
  esperados e `inputDrvPaths`) y `s2-packages.tsv` (`attr<TAB>origen<TAB>outPath`);
  sin receta se escriben vacíos y el flake evalúa igual;
- `flake.nix` carga `./s2-packages.json`, materializa los scripts con
  `builtins.toFile` y los pins de `hostTools` (`s2HostTools`), y define
  `mkS2Pkg` perezoso: fuerza los `.drv` de los `inputDrvAttrs` S1, los
  scripts y los pins host antes de `builtins.toFile` del `.drv` S2, y añade
  el contexto `{ "<drvPath>" = { outputs = [ "out" ]; }; }` al `outPath` para
  que usarlo en otra derivación declare el `inputDrv` correcto;
- `packages.${system}` es `s1Packages // s2Packages`; los S2 se acceden como
  `termux#s2-ripgrep` / `termux#s2-zlib`, sin pisar `termux#ripgrep` ni
  `termux#zlib`. Se añaden salidas opt-in separadas `s2Packages.${system}`
  (solo S2) y `s2Aliases.${system}` (alias por nombre habitual, p.ej.
  `s2Aliases.x86_64-android.ripgrep -> s2Packages.s2-ripgrep`) para usar S2
  sin fragmentar ni pisar el catálogo S1. `packages.tsv` sigue siendo el
  índice S1 para `pkg` (un `aptName` S1 no se duplica con S2; para S2 está
  `s2-packages.tsv`).
- Si el origen, una dependencia de cierre o una herramienta no está expuesta
  por el flake S1 (catálogo desincronizado), el paquete S2 se **omite** y se
  registra en `report["s2"]["skipped_detail"]`; nunca se emite un attr S2 que
  apunte a un path no publicado del origen.
- `publish-cache.sh` acepta `S2_PACKAGES` (por defecto la receta del repo
  `s2/packages.json` si existe) y la pasa a `gen-flake.py`, de modo que el
  flake publicado y los snapshots pueden exponer los S2 sin cambiar
  `catalog.tsv` ni el índice `pkg`. El orden recomendado es ejecutar
  `s2-package` (publica los narinfos/NAR S2) antes de la siguiente
  publicación de catálogo que regenere flake/manifest/snapshot; así el flake
  publicado solo promete paths ya firmados en la cache.

## 5. Workflow `s2-package.yml` y publicación

`.github/workflows/s2-package.yml` (único workflow nuevo; no edita los demás):

- disparadores: `workflow_dispatch` (`arch`: `both|x86_64|aarch64`,
  `packages`: attrs S2 separados por espacios, `publish`: booleano default
  `true`) y `push` de `s2/**`, `scripts/s2-package.py`, `scripts/s2-build.py`,
  `scripts/s2-verify.py`, `scripts/publish-s2.sh`, `scripts/gen-flake.py`,
  tests y el propio workflow.
- job `validate`: `bash -n scripts/publish-s2.sh`, `py_compile` y
  `unittest tests.test_s2_packages tests.test_s2_adapt tests.test_gen_flake`;
  valida YAML si PyYAML está disponible.
- job `build` (matriz por arquitectura, concurrencia `publish-<arch>`):
  1. instala Nix 2.36.0 oficial; crea el prefijo Termux falso con enlaces a
     herramientas del host (bash/python3/coreutils, **sin patchelf**) y
     descarga la tarball binaria estática x86_64
     `patchelf-0.19.3-x86_64.tar.gz` verificando `artifactSha256`
     (`38861b17…1667`) y `binarySha256` (`3acab15a…ed56`) de
     `bin/patchelf`, la instala en
     `$PREFIX/host-tools/patchelf-0.19.3/bin/patchelf` y comprueba
     `patchelf --version` exacto; se usa por ruta absoluta (no `apt`, no
     `PATH`);
  2. store lógico `$PREFIX/nix/store`, `nix.conf` con `substituters` de Pages,
     `trusted-public-keys` de `keys/cache-public.key`, `require-sigs = true`,
     `system = <arch>-android`, `sandbox = false`;
  3. verifica el índice APT de Termux y la firma de `catalog.tsv` publicado,
     genera `packages.json` y el flake con
     `gen-flake.py --s2-packages s2/packages.json`; valida que
     `hostTools.patchelf.path`/`artifactSha256`/`binarySha256` del flake
     coinciden con el binario/artefacto fijados por el workflow y que el
     sha256 real del binario coincide;
  4. pre-realiza solo el cierre S1 (`inputDrvAttrs`: origen/deps/
     herramientas) con substituters permitidos y construye cada attr S2 con
     `nix build --no-link --print-out-paths --option substitute false
     --option substituters ''`: Nix no puede sustituir el output S2 desde la
     cache publicada y debe ejecutar el builder S2 (adaptación) en el runner;
     nunca compila Termux; comprueba que el `outPath` S2 esperado no existía
     antes del build;
  5. verifica con `scripts/s2-verify.py`: `outPath`/`drvPath` esperados,
     `.drv` byte a byte igual a `drvContent`, `inputDrvPaths`, scripts y
     `hostToolStorePaths` en el `.drv`, referencias reales con
     `nix-store -q --references` (salida y `.drv`) dentro del store lógico y
     sin `.deb`, `nix-support/termux-s2` (`builder`, `recipe_attr`,
     `result_class` y `host_tool.*` con pin/versión/fuente), clasificación
     estática del resultado (`--require-class` = `expectedClass` de la
     receta, `autonomous` por defecto), `NarHash` real
     (`nix-store -q --hash`) y binding de `verified-s2` si aplica;
  6. **reproducibilidad**: mueve el store del primer build a
     `$PREFIX/nix/store-run1`, crea un store lógico vacío y un
     `NIX_STATE_DIR`/`NIX_LOG_DIR` nuevos, pre-realiza de nuevo el cierre S1
     y repite build S2 con `--option substitute false --option substituters
     ''` (comprobando otra vez que el `outPath` no existía) + verify para
     cada attr; compara `outPath`, `drvPath`, `NarHash`, clase, referencias,
     hashes de receta/transform/scripts y hostTools; si difieren el job
     falla; publica `s2-reproducibility-<arch>.json` con
     `s2SubstituteDisabled`, `s2BuilderExecutedInBothBuilds`,
     `s1PreRealizedInEachCleanStore` y `preExistingOutPathChecked`;
  7. publica el artefacto `s2-build-<arch>-<run>` (informe con run, fecha,
     commit, versiones de Nix, bloque `hostTool.patchelf` con versión/ruta/
     sha256 de fuente y de binario, `reproducibility`, y por paquete outPath,
     NarHash, arch, versión, recipeHash, transformHash, scriptSha256,
     hostTools, binding, referencias y clase) siempre;
  8. si corresponde (`push` o `publish=true`): firma los outputs con
     `TERMUX_CACHE_SECRET_KEY`, los copia de forma recursiva con
     `nix copy --to "file://$cache_dir" "${outs[@]}"` (el backend `file://`
     exige que las referencias del cierre S1 tengan narinfo en destino) y
     después poda la cache local a solo los narinfos/NAR de los outputs S2;
     ejecuta `scripts/publish-s2.sh`.
- job `pages`: tras publicar, construye el árbol de Pages con
  `scripts/build-pages-tree.sh` (extrae el índice actualizado de
  `catalog-cache`) y despliega con `actions/deploy-pages`, en el mismo grupo
  de concurrencia `pages` que `pages.yml`/`publish.yml`.

**P1-publicado en `ci/android-s2.sh` (`mode=s2`):** además de la adaptación
local de canarios, el script comprueba si el flake publicado
(`$PREFIX/nix/etc/current/termux-flake` o `termux-flake`) expone
`termux#s2-ripgrep` en `s2-packages.json`/`s2-packages.tsv`:

- si no está expuesto (snapshot antiguo o S2 sin publicar) emite **SKIP**
  honesto del bloque completo;
- si está: `nix eval --raw termux#s2-ripgrep.outPath` y `nix build --no-link
  --print-out-paths termux#s2-ripgrep` con timeout, comparando con el
  `outPath` del flake y comprobando que está en `$PREFIX/nix/store`;
  ejecución real de `rg`/`ripgrep` en `env -i PATH=/system/bin` sobre fixture
  con búsqueda comprobada; `check_adapted` sobre el output publicado
  (RUNPATH/shebang/texto sin `$PREFIX` ni `/nix/store` colgante);
  comprobación de `nix-store -q --references` y `nix path-info -R` (incluye el
  cierre usado de `closureLibs`, p. ej. `pcre2`, y sin `.deb`);
  `nix store verify --sigs-needed 1 <out>` (PASS/FAIL; SKIP solo si el
  comando no existe en ese Nix/AVD); perfil alterno
  `nix profile add --profile <alt> termux#s2-ripgrep`, ejecución,
  gen2+rollback si hay otro attr S2 publicado y remove; root temporal
  `nix-store --add-root` y comprobación en la fase GC existente de que el
  output publicado sobrevive y ejecuta tras GC. Si está expuesto y falla
  cualquier paso, es **FAIL**. Solo es evidencia de ejecución del artefacto
  publicado; **no** declara `verified-s2` por sí solo (sigue haciendo falta
  P1 real y binding/review actualizados).

`scripts/publish-s2.sh` (reutiliza `cache-index.py` y `sign-metadata.sh`):

1. firma los narinfos de la cache S2 local con la clave de producción y
   verifica firmas/contenido (`nix store sign`/`nix store verify`);
2. descarga `narinfo-index-<arch>.tar.gz` del Release `catalog-cache` (si
   existe) y fusiona con `cache-index.py --require-complete`: valida
   `FileHash`/`FileSize`/`NarHash`/`NarSize`, referencias (falla si falta
   algún narinfo referenciado) y reparte los NAR nuevos en shards;
3. sube primero los NAR nuevos a Releases `nar-s2-<arch>-<shard>` (URLs
   absolutas en los narinfos) y verifica que cada asset existe de verdad antes
   de tocar el índice;
4. re-empaqueta el índice de forma determinista (`--sort=name --mtime=@0
   --owner=0 --group=0`), lo sube con `--clobber` solo si cambió y verifica su
   presencia; no toca `catalog.tsv`, `manifest.json` ni `snapshot.json`
   (el flujo de `publish-cache.sh` los regenera en la siguiente publicación);
5. genera `s2-manifest-<arch>.json` con store paths, referencias, URL del
   narinfo, attr/origen/versión/autonomía, `recipeHash`, `transformHash`,
   `scriptSha256`, `hostTools`, `binding`, `evidence`/`run` (desde
   `s2-packages.json`); rechaza publicar un `verified-s2` cuyo
   `binding.outPath`/`binding.narHash` no coincida con el store path y
   NarHash reales del narinfo; lo firma con `sign-metadata.sh` si hay
   `METADATA_KEY_FILE` y lo publica en el Release `s2-cache`; `LOCAL_ONLY=1`
   permite validar sin `gh`.

Integración necesaria al fusionar: ejecutar el workflow `s2-package` con
`arch=both` (o una arquitectura) tras actualizar la receta; el siguiente run
de `publish`/`publish-cache.sh` archivará manifest/snapshot/flake coherentes
con los narinfos S2 ya presentes en el índice. Si se quiere que la publicación
del flake sea simultánea, `publish-cache.sh` ya acepta `S2_PACKAGES` y toma la
receta del repo por defecto.

## 6. Transición gradual: activación S1 y S2

Auditoría (sin editar los scripts que pertenecen a otros frentes):

- `scripts/termux-nix-activate` recorre la generación y enlaza cada fichero
  real en `$PREFIX` excepto `nix-support/**` (`gen_target_lines` y
  `generation_targets_loop` líneas ~647 y ~1386; helper Python `mode_targets`
  ~236; `iter_gen_files` ~609) y copia conffiles/ejecuta mantenimiento de
  `nix-support/control/` (~726, ~1303, ~1706).
- `scripts/termux-nix-profile-hook` (`complete_closure` líneas ~187-290)
  expande el perfil con el cierre de **todos** los elementos del perfil y
  activa la generación; `list_profile_paths` (~171) no distingue S1/S2.
- `scripts/termux-nix` (`pkg_install_modern`, ~1870-1980) añade también el
  cierre de cada output realizado como elementos del perfil.

Hoy un store path S2 añadido con `nix profile add termux#s2-ripgrep` sería
tratado como S1: su cierre se añade al perfil y `termux-nix-activate`
fusionaría sus ficheros en `$PREFIX`, perdiendo coexistencia de versiones y
aislamiento. El metadato `nix-support/termux-s2` ya lo identifica (el
clasificador lo ignora y es un fichero pequeño de texto).

**Vía rápida implementada (sin activación global):**

- `scripts/termux-nix s2 <run|build|shell|install|remove|list>` (en
  `scripts/termux-nix`, `cmd_s2`) consume `termux#s2-<nombre>` directamente:
  `run` usa `nix run`; `shell` usa `nix shell`; `build` imprime el outPath;
  `install` añade el paquete a un **perfil alterno**
  `$PREFIX/nix/var/nix/profiles/s2/<nombre>` con
  `nix profile add --profile <alt> termux#s2-<nombre>`. El hook
  `termux-nix-profile-hook` sale antes de activar para perfiles distintos del
  default, así que no toca `$PREFIX` ni completa el cierre en el perfil
  compartido; `remove`/`list` gestionan esos perfiles alternos. Es un perfil
  Nix normal (rollback/GC disponibles) y no sustituye al flujo `pkg` S1.
- En el flake, `s2Aliases.${system}` es un namespace opt-in que mapea el
  nombre habitual al attr S2 (`ripgrep -> s2Packages.s2-ripgrep`), sin
  modificar `packages.<nombre>` S1 ni `catalog.tsv`/`packages.tsv`. Uso:
  `nix build termux#s2Aliases.x86_64-android.ripgrep` o
  `nix run termux#s2-ripgrep -- --version`; `packages.${system}` conserva
  `s1Packages // s2Packages` y los atributos S1 intactos.

**Propuesta pendiente para el default profile (no aplicada aquí; conserva S1
intacto):**

1. **Predicado común** `is_s2_package(pdir)` = existe
   `<pdir>/nix-support/termux-s2`. Aplicarlo solo cuando `pdir` es un store
   path de paquete (no la generación en sí).
2. **`termux-nix-activate`**: en `mode_targets`, `gen_target_lines`,
   `generation_targets_loop`, `iter_gen_files` y los bucles de
   conffiles/mantenimiento/delta, omitir los targets cuyo `package_dir` cumpla
   `is_s2_package`. Resultado: la activación S1 **no enlaza** ningún fichero
   del paquete S2 en `$PREFIX` (ni conffiles ni scripts); los paquetes S1 sin
   marcador se comportan exactamente igual (S1 intacto). Opcionalmente contar
   y reportar `s2_skipped` en `--dry-run`. Si se quisiera una exposición
   mínima futura, sería un enlace explícito y avisado a `bin/<mainProgram>`
   (con detección de colisión), nunca el payload completo, y quedaría fuera
   de esta transición.
3. **`termux-nix-profile-hook`**: en `complete_closure`, filtrar los paths
   raíz que cumplan `is_s2_package` antes de calcular `missing` para no añadir
   sus dependencias como elementos separados del perfil; mantener el path S2
   en la generación del perfil (sirve de root de GC y para `nix profile
   list/rollback`), sin activarlo en `$PREFIX`. `nix profile add` ya realiza
   el cierre necesario en el store al resolver el flake/attr.
4. **`scripts/termux-nix` (`pkg_install_modern`)**: al construir `missing`
   desde el cierre de los outputs realizados, no expandir el cierre de un
   output S2 hacia el perfil (sus dependencias siguen referenciadas en el
   store por el propio output y se conservan por GC); el `pkg` S1 sigue
   usando `catalog.tsv`/`packages.tsv` sin cambios. S2 se consume vía
   `nix profile add termux#s2-ripgrep` / `nix shell termux#s2-ripgrep` o
   ejecutando `<out>/bin/rg` directamente desde el store, con `PATH`
   temporal/aislado; el perfil alternativo y el rollback de Nix funcionan sin
   tocar `$PREFIX`.

Con esto la activación S1 ignora los S2, los S2 funcionan directos desde su
store path y la convivencia S1/S2 es gradual y reversible (quitar el marcador
o volver a una generación S1 no cambia el comportamiento S1).

## 7. Evidencia y honestidad

- **Estado vigente (2026-12-18, cierre de sesión): `s2-ripgrep` y
  `s2-zlib` son `verified-s2` solo en x86_64 4 KiB**, con binding completo
  verificado. `s2-ripgrep`: `5l6kwj5i2p3cld5q4k77czv4ynkwnpwa-termux-s2-ripgrep-16.0.0-x86_64`,
  `narHash sha256:0hkknm54krn6bda20341hzsv6hddxh137vs17bvh7by55i4bwgw0`,
  `recipeHash 0d1642a1…e161f`, `transformHash 23f1f0de…edde`; evidencia:
  build reproducible `50218401752`, P1 publicado `50220527508` (`FAILS=0`)
  y `s2-package` `50222568419` success (`autonomy=verified-s2`,
  `bindingMatches=true`, `bindingMismatches=[]`). `s2-zlib`:
  `i1wq6hq67v6k9993j9z21zhcq1gyyi37-termux-s2-zlib-1.4-x86_64`,
  `narHash sha256:0fgf8m0gcxmphjy35013ydr75q0p362by308h4d6fd9rl3nx5bi2`,
  `recipeHash 83c85d74…`, `transformHash 23f1f0de…`; evidencia: build
  reproducible `50222568419` y P1 funcional publicado `50240735426`
  (`FAILS=0`: eval/build `termux#s2-zlib`, test C roundtrip en `env -i`,
  refs/cierre con origen S1 y sin `.deb`, firma `--sigs-needed 1`, perfil
  alt/rollback/remove, GC con root y re-ejecución), más `s2-package`
  `50242401836` success (`bindingMatches=true`, `bindingMismatches=[]`,
  `autonomy=verified-s2` en x86_64 y `static:autonomous` en aarch64). Ambos
  con scripts y patchelf `38861b17…`/`3acab15a…`, y snapshot x86_64 que los expone con
  `verified-s2`; `s2-verify.py` valida build, binding y clasificación
  estática en runner Linux, pero **no sustituye** la prueba P1 en
  dispositivo/AVD. Histórico: `s2-zlib` quedó `verified:false`
  (`static:autonomous`) hasta este run; su P1 `50197791076` (sin patchelf
  fijado) clasificó `path-adaptable` y `50217416621` falló solo porque la
  receta exigía `path-adaptable` (corregido). Ninguno de los dos está
  verificado en aarch64 ni 16 KiB.
- **Histórico**: `s2-ripgrep` fue `verified-s2` sobre el artefacto
  `b3azjls8…-termux-s2-ripgrep-16.0.0-x86_64` (`NarHash
  sha256:05np6ppl…`, run P1 `50197791076`, publicado por `50202187561`) con
  revisión crítica modo B. Ese artefacto se construyó antes de fijar
  `hostTools.patchelf` (host 0.18.0 por `PATH` vs `inputDrv` 0.19.3). Al
  cambiar la receta/scripts/herramienta, su `outPath` cambia y el binding
  histórico queda invalidado: la receta conserva `verified: true`, `run`,
  `evidence`/`review` y el `binding` publicado como histórico, pero
  `s2-package.py` emite `static:autonomous` con motivo en
  `report.autonomy.ignored` (`verified-s2 invalidado por binding`). Para
  volver a `verified-s2` hay que re-ejecutar `s2-package` (dos builds
  reproducibles + NarHash) y P1 AVD x86_64 sobre el nuevo outPath, actualizar
- **`s2-zlib`**: en P1 `50197791076` (sin patchelf fijado) el adaptado
  clasificó `path-adaptable`; con patchelf 0.19.3 fijado el adaptado actual
  clasifica `autonomous` (`lib/libz.so.1.4: elf-dynamic-bionic`, motivo por
  el que falló el run CI `s2-package` `50217416621` al exigir
  `path-adaptable`; corregido en la receta a `class: autonomous`, pendiente de
  nuevo run/P1). La receta queda con `originClass: path-adaptable`,
  `class: autonomous`, `verified: false`, `evidence`/`run`/`review` vacíos y
  `pending` con lo que falta. Sigue `static:autonomous`; no marcarla
  `verified-s2` sin P1 real sobre el output publicado nuevo y binding/review
  actualizados. En la entrega inicial (2026-12-17) no había ningún
  `verified-s2`; se conserva la etiqueta histórica.
- El workflow `s2-package` publica artefactos de build/prueba del runner
  (no de dispositivo) y el JSON de build incluye `reproducibility`,
  `hostTool.patchelf` y por paquete `outPath`/`NarHash`/hashes/binding; no se
  presentan como P1. Los runs nuevos no se inventan: quedan pendientes de
  lanzar en CI (y P1 en AVD) tras este cambio.

## 8. Riesgos y límites

- **Reproducibilidad de patchelf**: el builder ya no usa `auto`/`PATH`; usa
  patchelf 0.19.3 binario estático x86_64 fijado por `artifactSha256` y
  `binarySha256` en `s2/packages.json` `hostTools`, en ruta absoluta fijada y
  con pin materializado como `inputSrc` del `.drv`; verifica el sha256 del
  binario y la versión antes de ejecutar y registra la identidad en
  metadata/reporte. Si el binario no coincide con `binarySha256`, el build
  falla. El workflow pre-realiza S1 y ejecuta las dos builds S2 con
  `--option substitute false` en stores/estados limpios, comprobando que el
  `outPath` S2 no existía, de modo que la reproducibilidad no puede pasar por
  sustitución desde la cache publicada; compara `outPath`/`NarHash`.
- **Cobertura de la adaptación**: `--require-class` usa `expectedClass` de la
  receta; `ripgrep` es `autonomous` y `zlib` también `autonomous` tras el
  cambio con patchelf 0.19.3 fijado (el run `50217416621` falló al exigir
  `path-adaptable`; corrección aplicada; P1 funcional específico de zlib
  pendiente, sin PASS nuevo; no se fuerza `verified-s2`). Si el resultado
  difiere de la clase esperada, el workflow falla y se ajusta la receta/clase
  o se declara `rebuild-required`/S1.
- **Dependencia de la cache publicada**: el build S2 necesita que el origen y
  el cierre estén en la cache firmada del catálogo (el flake no ejecuta
  `fetchurl`); si falta un narinfo, el build falla en vez de compilar Termux,
  que es el comportamiento deseado.
- **Publicación concurrente**: `publish-s2.sh` actualiza
  `narinfo-index-<arch>.tar.gz` en el Release compartido; el workflow usa el
  grupo de concurrencia `publish-<arch>` y el despliegue Pages comparte el
  grupo `pages`. No modifica snapshot/manifest de catálogo; si se necesita
  consistencia de snapshot inmediata, ejecutar `publish` después de
  `s2-package` (o extender publish-cache con los mismos pasos).
- **Activar S2 en el default profile**: la vía rápida implementada usa
  perfiles alternos/`nix run`/`nix shell` y no activa nada en `$PREFIX`;
  mientras no se integre la propuesta de §6 (`is_s2_package` en
  `termux-nix-activate`/`termux-nix-profile-hook`), añadir un S2 al perfil
  compartido `default` lo fusionaría vía hook S1. No se modifica esa
  activación aquí para no romper S1.
- **Límite de shebang y Bionic**: se mantiene `PT_INTERP`
  `/system/bin/linker64`; se prefieren wrappers cortos (`shebangMax` 255) y
  se valida en dispositivo antes de ampliar S2.

## M20 Fase A (corte 2026-12-18): planificador por lotes y alineación 16 KiB

Sin cambios en los `verified-s2` vigentes (`s2-ripgrep` y `s2-zlib`, solo
x86_64 4 KiB): los bindings y `s2/packages.json` no se tocan en este slice.
Se añaden:

- `scripts/s2-plan.py`: planificador determinista por lotes sobre
  `catalog.tsv` + `packages.json`, con cierre de dependencias real,
  `unresolvedDeps` explícito, `--candidates`/`--candidates-csv`,
  `--max-batch`, `--recipe`, `--autonomy-json` y salida JSON/TSV. No inventa
  `verified-s2`: la clase sale de `--autonomy-json` o es `unknown`; el
  fragmento de receta no incluye `verified`/`evidence`/`binding`
  (`scripts/s2-plan.py:1-37,752-774`).
- `scripts/s2-align.py`: comprobación opt-in de alineación `PT_LOAD` para
  16 KiB (o 4 KiB) (`--page-size`, default 16384; `scripts/s2-align.py:1-22,37-38`).
- `s2/candidates.json` (21 candidatos iniciales) y opciones nuevas de
  `ci/s2-canaries.sh` (`--candidates`, `--candidates-csv`; `:14,21,78-89`).
- Tests: `tests/test_s2_plan.py` y `tests/test_s2_align.py`. Corrida local
  del worktree: `python3 -m unittest tests.test_s2_packages
  tests.test_s2_adapt tests.test_gen_flake tests.test_s2_plan
  tests.test_s2_align` → `Ran 77 tests in 12.352s / OK` (`Ran 93 tests in
  24.935s / OK` incluyendo otros módulos M20); la sesión M20 registra 111
  tests S2 en el worktree y crítica modo B APROBAR.

Límites: el planificador no mide autonomía real ni genera derivaciones; la
alineación 16 KiB es estática y no ejecuta el payload; no hay conversión
masiva S1→S2 ni evidencia aarch64/16 KiB para `verified-s2`.
- **Lote S2 estático M20** (`flake-eval` `50401753095` success, x86_64 y
  aarch64): `ci/s2-canaries.sh` default ampliado a 19 canarios (13 base +
  `zstd`, `liblzma`, `xz-utils`, `pcre2`, `gzip`, `bzip2`), clasificación
  19/19 en ambas arquitecturas: 0 `autonomous`, 6 `path-adaptable` (`ripgrep`,
  `zlib`, `liblzma`, `xz-utils`, `pcre2`, `bzip2`), 8 `rebuild-required`
  (`hello`, `libiconv`, `openssl`, `python`, `zstd`, `gzip`, `coreutils`,
  `curl`), 5 `special` (`bash`, `git`, `jq`, `nano`, `neovim`); `verified-s2`
  sin cambios, sin recetas/verificaciones nuevas; aarch64 runtime y 16 KiB
  pendientes. JSON en `docs/evidence/m20/s2-canaries-*-50401753095.json`.
