# M22 P0 — Auditoría de regresiones físicas E1–E7 y estado implementado

Corte 2026-12-22, base `e0b94b15dc5f471952367f76d9eb781c7dd4839d`. Este
documento separa observación física (logs del propietario), diagnóstico,
implementación local y validación CI/dispositivo (no se declara validado en
teléfono físico).

| Caso | Diagnóstico | Implementación | Pruebas locales | CI/dispositivo |
|---|---|---|---|---|
| E1 Python/dpkg | postinst real invocaba py3compile→debpython→`$PREFIX/bin/dpkg` inexistente; shims P0.1 no detectaban `dpkg-query:`/errores de argumentos, no filtraban público/`-V` y rollback no restauraba shims | `termux-nix-maint-compat.py` uniforme + paridad py3compile/py3clean/dpkg; `termux-nix-activate` patrón de error ampliado, PATH shims primero, restauración en rollback; `cmd_deactivate` defensivo | `test_maint_parity.py`, `test_activation.py` (masked, dpkg-query, shims, py3 public/private) | pendiente gate fresco CI |
| E2 Vim/Fish | `complete_closure` añadía todos los paths del store (libsodium/flex viejos) antes de verificar, chocando en buildEnv | planner P0.A omite proveedores equivalentes/antiguos satisfechos; conserva activos; rechazo explícito de incompatibles | `test_closure_plan.py`, `test_m13_profile.py` E2 hook/pkg | pendiente gate fresco CI |
| E3 registro | `write_flake_registry`/`write_source_flake_registry` se pisaban y borraban `termux-*`/propias | escritor único atómico desde estado, preserva fuentes habilitadas y ajenas por ID exacto; disable/re-enable conserva snapshot | `test_repo_config_tx.py`, `test_repo_ux.py`, `test_pkg_frontend.py` | pendiente gate fresco CI |
| E4 config/caché | upsert escribía solo `$NIX_ROOT/etc/nix.conf`; nix nativo lee `$PREFIX/etc/nix/nix.conf`; sync de fuentes no atómico y con `|| true` | render unión deduplicada en ambos nix.conf; stage/commit/recover transaccional; correspondencia catálogo↔flake↔lock; `pkg update` falla cerrado | `test_repo_config_tx.py`, `test_snapshot_update.py` | pendiente gate fresco CI |
| E5 termux-tools duplicado | mismo `.deb`/versión/sha con `termux-deps` hacia dos Curl distintos ⇒ dos paths NAR; buildEnv choca en `bin/chsh` | planner P0.A trata payload equivalente salvo metadata de grafo y elige representación activa determinista; auditoría fan-out en docs P0E | `test_closure_plan.py`, `test_m13_profile.py`, `test_audit_fanout.py` | pendiente gate fresco CI + release candidato |
| E6 symlinks glibc | absolutos a `$PREFIX` y relativos internos quedan colgantes en store; buildEnv omite enlaces | receta v3 opt-in normaliza deterministamente en artefactos nuevos (reglas A–D); no altera NAR históricos | `test_recipe_v3.py` (normalización + gen-flake + batch + repo-pilot) | pendiente publicar artefactos v3 y gate |
| E7 bootstrap | limpieza/espacio/swap/journal P0.3; E7 sin stderr exacto; protecciones cleanup/rollback a validar en producto | revisados P0.3 + documentación; gate P0.4 incluye cleanup negativo, rollback APT, reinstall con mismo artifact/manifiesto y sentinelas | `test_bootstrap_prefix.py`, `test_bootstrap_switch.py`, `test_p0_fresh_gate.py` | pendiente gate fresco CI |

## Límites honestos

- La validación de producto (gate `p0-fresh-gate.yml` sobre bootstrap
  firmado real) debe ejecutarse en CI; sin autorización/secret no se publica
  `v0.3.1-m21` ni se promueve latest.
- Las pruebas de mantenimiento físico del propietario no se reproducen en un
  teléfono compartido por defecto; el gate fresco corre en AVD x86_64 y
  MicroVM aarch64 con Termux base real.
- `glibc-runner`/`gencat` requieren que el candidato publicado incluya los
  artefactos receta v3 o, mientras el público siga en v1, el gate detectará
  los enlaces E6 como FAIL (no PASS falso).
