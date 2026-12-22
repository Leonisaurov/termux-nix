#!/usr/bin/env python3
"""Receta v3 (opt-in) del conversor S1: normalización determinista de symlinks.

No se importa como paquete: los scripts que la usan la cargan con
importlib.util desde este archivo (mismo patrón que s2-*.py). El bloque bash
devuelto se inserta, con la misma indentación, en el builder de default.nix
(v3), en derivation_script_v3 (gen-flake.py) y en hybrid.nix (gen-batch-nix):
así el .drv/outPath reconstruido coincide byte a byte con el construido.

Reglas (solo afectan a artefactos NUEVOS v3; NAR/store históricos intactos):
  A. symlink absoluto a $PREFIX cuyo destino existe en el mismo $out ->
     symlink relativo interno (grun, glibc/bin/grun, ld.bfd, bashrc);
  B. absoluto a $PREFIX sin destino en $out -> se conserva (entre paquetes);
  C. relativo cuyo destino normalizado cae dentro de $out pero no existe ->
     absoluto al $PREFIX lógico (p. ej. LICENSE -> share/LICENSES/...);
  D. relativo interno existente y absoluto fuera de $PREFIX -> intactos.
"""
from __future__ import annotations

PREFIX_DEFAULT = "/data/data/com.termux/files/usr"

_NORM_LINES = """\
# Receta v3 (opt-in): normalización determinista de symlinks del payload.
#  - absoluto a PREFIX con destino dentro de $out -> relativo interno;
#  - absoluto a PREFIX sin destino en $out -> se conserva (entre paquetes);
#  - relativo que normaliza dentro de $out pero no existe -> absoluto a PREFIX;
#  - relativo interno existente y absolutos fuera de PREFIX -> intactos.
find "$out" -path "$out/nix-support" -prune -o -type l -print \\
  | LC_ALL=C sort | while IFS= read -r link; do
  target=$(readlink -- "$link")
  case "$target" in
    __PREFIX__/*)
      trel=$(printf '%s' "$target" | sed "s|^__PREFIX__/||")
      if [ -e "$out/$trel" ] || [ -L "$out/$trel" ]; then
        new=$(realpath -ms --relative-to="$(dirname "$link")" "$out/$trel") || exit 1
        tmp="$link.termux-norm.$$"
        ln -sfn -- "$new" "$tmp" && mv -Tf -- "$tmp" "$link" || exit 1
      fi
      ;;
    /*)
      ;;
    *)
      norm=$(realpath -ms --relative-to="$out" "$(dirname "$link")/$target") || exit 1
      case "$norm" in
        /*|..|../*)
          ;;
        *)
          if [ ! -e "$out/$norm" ] && [ ! -L "$out/$norm" ]; then
            tmp="$link.termux-norm.$$"
            ln -sfn -- "__PREFIX__/$norm" "$tmp" && mv -Tf -- "$tmp" "$link" || exit 1
          fi
          ;;
      esac
      ;;
  esac
done
"""


def normalization_block(prefix: str | None = None, indent: int = 0) -> str:
    """Devuelve el bloque bash normalizado (sin salto final) e indentado."""
    pfx = (prefix or PREFIX_DEFAULT).rstrip("/")
    text = _NORM_LINES.replace("__PREFIX__", pfx).rstrip("\n")
    pad = " " * max(0, int(indent))
    return "\n".join((pad + line) if line else "" for line in text.split("\n"))
