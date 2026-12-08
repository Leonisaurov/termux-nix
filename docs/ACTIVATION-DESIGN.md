# ACTIVATION-DESIGN.md

Diseño de la capa de activación que materializa generaciones de Nix en
`$PREFIX` y maneja conffiles y scripts de mantenimiento de los `.deb` de
Termux. Estado: **diseño**; implementado solo el prototipo de enlaces y
conffiles conservadores (`scripts/termux-link.py`).

## Objetivo

Que Nix administre el prefijo como una secuencia de generaciones inmutables y
que, aun así, los paquetes Termux se comporten como esperan (configuración
mutable, scripts de instalación), sin hacer trabajo manual paquete por paquete.

## Modelo de capas

```
$PREFIX
├── nix/                  store + estado (excluido de la activación)
├── <generación activa>/   symlinks a store paths (inmutable)
├── <estado mutable>/     conffiles y ficheros creados por scripts (persistente)
└── .termux-nix/          journals, manifiestos, lock, backups
```

- Una generación es el perfil de Nix (árbol fusionado de paquetes).
- El estado mutable (conffiles y salidas de scripts) sobrevive a las
  generaciones y se versiona con el journal.
- Activación = cambiar los symlinks de `$PREFIX` a la nueva generación +
  aplicar el estado mutable, con journal para rollback.

## Conffiles (automático, sin revisión manual)

Un `.deb` trae `control/conffiles` y `control/md5sums`. Al importar guardamos
ambos. En una transacción de `paquete_viejo → paquete_nuevo`:

| Caso | Acción |
| --- | --- |
| no existe en el prefijo | copiar el nuevo |
| usuario == versión vieja del paquete | reemplazar por el nuevo |
| usuario != versión vieja y nuevo == viejo | conservar el del usuario |
| usuario != viejo y nuevo != viejo | conservar el usuario y escribir `*.dpkg-new` (y `*.dpkg-dist` si se quiere el nuevo) |

Se calcula con hashes, sin intervención. El journal registra la decisión.
Política no interactiva por defecto; un flag `--interactive` podría preguntar
en el cuarto caso.

## Scripts de mantenimiento (genérico, sin revisarlos uno a uno)

En vez de traducir cada `postinst` a mano, se ejecutan como en dpkg pero dentro
de una **transacción sobre un prefijo de staging**:

1. Construir `staging` = nueva generación + estado mutable + los paquetes que
   aún se necesitan durante la transacción.
2. Ejecutar, con variables dpkg estándar (`DPKG_MAINTSCRIPT_PACKAGE`,
   `DPKG_ROOT`, `$1` = `install`/`upgrade`/`remove`, …):
   `prerm` del viejo → `preinst` del nuevo → aplicar archivos →
   `postinst` del nuevo → `postrm` del viejo.
3. Capturar el diff del staging (altas, bajas, cambios de contenido): lo que
   haga un script queda registrado.
4. Clasificar el diff: dentro de `$PREFIX` → estado mutable; fuera → se
   rechaza y se revierte (a menos que un hook explícito lo permita).
5. Si todo va bien, activar la generación y el nuevo estado atómicamente
   (rename de directorios + symlinks). Si falla, descartar staging y dejar el
   prefijo vivo intacto.
6. El journal contiene el plan completo para rollback.

Esto es genérico: corre cualquier script, sin mapeos manuales. Los fracasos se
reportan con el script y el log; no se ocultan.

### Comandos que esperan los scripts

En vez de dejar que toquen el sistema, se pone un PATH de staging con shims
declarativos que registran la intención: `update-alternatives`,
`ldconfig`, `update-ca-certificates`, `gtk-update-icon-cache`,
`update-desktop-database`, `update-mime-database`, `man-db`, `fontconfig`,
`systemctl` (no-op con aviso), `useradd/groupadd` (falla con aviso claro).
Es un conjunto acotado, no un caso por paquete.

### Contención

- `direct`: los scripts corren con `$PREFIX` apuntando al staging. Si un script
  escribe en una ruta absoluta fuera del staging, el paso 4 lo detecta y
  revierte.
- `proot` (experimental, opcional): el staging se presenta como raíz para que
  las rutas absolutas caigan dentro. No es un sandbox de seguridad del kernel;
  es contención de rutas y muy lento. Choca con la restricción 5 del encargo:
  pendiente de autorización como modo no-default.

## Qué se preserva de Nix

Store inmutable, hashes, cierres, perfiles, generaciones, GC y rollback. Lo
mutable queda fuera del store y versionado por el journal. Los scripts no
modifican store paths.

## Entregables

| Pieza | Estado |
| --- | --- |
| Enlaces por archivo con colisión, journal y rollback | OK en bash (`scripts/termux-nix-activate`, validado en `recipe-test` y Droidloom) |
| Conffiles conservadores (no pisar) | OK en bash |
| Conffiles 3 vías (con `--upgrade-from`, hashes y `.dpkg-new`) | OK en bash |
| Extracción de `control/` al store | prototipo OK |
| `termux-nix activate/deactivate` | OK; `pkg` ya activa en transacción |
| Upgrade Nix→Nix por delta de generaciones | OK en bash (journal consolidado) |
| Auto-rollback de una activación fallida | OK en bash (trap `EXIT`) |
| Transacción `pkg install/remove` + activación | OK; revierte el perfil si falla |
| Scripts `postinst/prerm` en la transacción | primer tramo OK (por paquete, sin shims) |
| Shims declarativos | diseño |
| Backend proot de contención | diseño, pendiente autorización |
| Activación atómica de generación | diseño (hoy journal + rollback) |
| Activación del prefijo completo (modo principal) | mecanismo OK (failsafe+rescue); bloqueado por cierre incompleto |

## Criterios de aceptación futuros

- Instalar/actualizar/desinstalar `bash`, `git`, `python` en un entorno
  desechable sin tocar sus configuraciones existentes.
- Un `postinst` con error revierte los enlaces aplicados y conserva el
  journal del intento para auditar los efectos del script; la contención de
  sus escrituras (fuera del journal) sigue pendiente.
- Rollback restaura la generación y el estado mutable exacto.
- Un script que intente escribir fuera de `$PREFIX` se rechaza y revierte.
