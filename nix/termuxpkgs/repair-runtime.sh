#!/data/data/com.termux/files/usr/bin/bash
# repair-runtime.sh: normaliza el árbol copiado por termux-repair y expone
# recursos del cierre sin depender de $PREFIX mutable ni de paquetes globales.
# Uso:
#   repair-runtime.sh OUT CLOSURE_PATHS PARSER_DIR LUA_ROOT LUA_VERSION PRUNE_PATHS [WRAPPER]
# CLOSURE_PATHS y PRUNE_PATHS son listas separadas por espacios (los store
# paths de Nix no tienen espacios). Debe ejecutarse con bash -e.
# WRAPPER (opcional): script del wrapper donde sustituir __TERMUX_REPAIR_LIBS__
# por los directorios lib/ existentes del cierre. Se filtra aquí, en build,
# para no forzar outputs base durante la evaluación offline del flake.
set -euo pipefail

out=${1:?out}
closure_paths=${2:-}
parser_dir=${3:-}
lua_root=${4:-}
lua_ver=${5:-}
prune_paths=${6:-}
wrapper_path=${7:-}
prefix=/data/data/com.termux/files/usr

# El wrapper siempre exporta LD_LIBRARY_PATH="$out/lib:...": garantizar que
# exista aunque el output base no traiga directorio lib/.
mkdir -p -- "$out/lib"

deps=()
if [ -n "$closure_paths" ]; then
  # shellcheck disable=SC2206
  deps=($closure_paths)
fi
if [ "${#deps[@]}" -gt 0 ]; then
  mapfile -t deps < <(printf '%s\n' "${deps[@]}" | LC_ALL=C sort -u)
fi

if [ -n "$wrapper_path" ] && [ -f "$wrapper_path" ]; then
  lib_export=""
  for dep in "${deps[@]}"; do
    [ -d "$dep/lib" ] || continue
    lib_export="$lib_export:$dep/lib"
  done
  IFS= read -r -d '' wrapper_content < "$wrapper_path" || true
  wrapper_content=${wrapper_content//__TERMUX_REPAIR_LIBS__/$lib_export}
  printf '%s' "$wrapper_content" > "$wrapper_path"
  chmod 0755 "$wrapper_path"
fi

is_under() { # path root
  case "$1" in
    "$2"|"$2"/*) return 0 ;;
  esac
  return 1
}

allowed_target() { # path
  local target=$1 dep
  [ -e "$target" ] || return 1
  is_under "$target" "$out" && return 0
  for dep in "${deps[@]}"; do
    is_under "$target" "$dep" && return 0
  done
  return 1
}

# 1. Enlaces absolutos al prefijo mutable: si el fichero está en el propio
#    paquete o en algún paquete del cierre, se reescribe al destino real
#    (relativo al propio árbol o absoluto al store del cierre). Los que no
#    se pueden resolver se eliminan en la limpieza.
if [ -d "$out" ]; then
  while IFS= read -r -d '' link; do
    target=$(readlink -- "$link") || continue
    case "$target" in
      "$prefix"/*)
        rel=${target#"$prefix"/}
        if [ -f "$out/$rel" ]; then
          resolved=$(realpath --relative-to="$(dirname -- "$link")" "$out/$rel")
          ln -sfn -- "$resolved" "$link"
          continue
        fi
        for dep in "${deps[@]}"; do
          if [ -f "$dep/$rel" ]; then
            resolved=$(realpath -e -- "$dep/$rel" 2>/dev/null || true)
            [ -n "$resolved" ] || resolved="$dep/$rel"
            ln -sfn -- "$resolved" "$link"
            break
          fi
        done
        ;;
    esac
  done < <(find "$out" -type l -print0 2>/dev/null)
fi

# 2. Elimina colgantes, absolutos fuera del store permitido y relativos que
#    escapan de $out/cierre. Itera hasta estabilizar las cadenas de enlaces.
if [ -d "$out" ]; then
  while :; do
    changed=0
    while IFS= read -r -d '' link; do
      target=$(readlink -- "$link") || continue
      if [[ "$target" = /* ]]; then
        if allowed_target "$target"; then
          continue
        fi
        rm -f -- "$link"
        changed=1
        continue
      fi
      resolved=$(realpath -m -- "$link")
      if allowed_target "$resolved"; then
        continue
      fi
      rm -f -- "$link"
      changed=1
    done < <(find "$out" -type l -print0 2>/dev/null)
    [ "$changed" -eq 0 ] && break
  done
fi

# 3. Poda de alias colgantes conocidos de paquetes divididos (p. ej. llvm).
if [ -n "$prune_paths" ]; then
  # shellcheck disable=SC2206
  prunes=($prune_paths)
  for rel in "${prunes[@]}"; do
    rm -f -- "$out/$rel"
  done
fi

# 4. Parsers Tree-sitter del cierre en runtime/parser/<lang>.so para que
#    vim.treesitter.language.add() los descubra automáticamente sin rutas
#    manuales (Neovim busca parser/<lang>.* en runtimepath).
if [ -n "$parser_dir" ]; then
  rm -rf -- "$out/$parser_dir"
  mkdir -p -- "$out/$parser_dir"
  shopt -s nullglob
  for dep in "${deps[@]}"; do
    [ -d "$dep/lib/tree_sitter" ] || continue
    for so in "$dep"/lib/tree_sitter/*.so; do
      [ -e "$so" ] || continue
      base=$(basename -- "$so")
      if [ -e "$out/$parser_dir/$base" ] || [ -L "$out/$parser_dir/$base" ]; then
        continue
      fi
      resolved=$(realpath -e -- "$so" 2>/dev/null || true)
      if [ -n "$resolved" ] && [ -f "$resolved" ]; then
        ln -s -- "$resolved" "$out/$parser_dir/$base"
      fi
    done
  done
fi

# 5. Módulos Lua del cierre (p. ej. lpeg.so/re.lua) en un árbol privado del
#    paquete; el wrapper añade LUA_CPATH/LUA_PATH apuntando ahí. Se resuelven
#    los symlinks que los paquetes Termux dejan apuntando a $PREFIX.
if [ -n "$lua_root" ] && [ -n "$lua_ver" ]; then
  lroot="$out/$lua_root"
  mkdir -p -- "$lroot/share/lua/$lua_ver" "$lroot/lib/lua/$lua_ver"
  for dep in "${deps[@]}"; do
    for sub in lib/lua share/lua; do
      [ -d "$dep/$sub" ] || continue
      while IFS= read -r -d '' src; do
        rel=${src#"$dep"/}
        dest="$lroot/$rel"
        if [ -e "$dest" ] || [ -L "$dest" ]; then
          continue
        fi
        resolved=""
        if [ -L "$src" ]; then
          target=$(readlink -- "$src")
          case "$target" in
            "$prefix"/*)
              rel2=${target#"$prefix"/}
              if [ -f "$dep/$rel2" ]; then
                resolved=$(realpath -e -- "$dep/$rel2" 2>/dev/null || true)
              else
                for cand in "${deps[@]}"; do
                  if [ -f "$cand/$rel2" ]; then
                    resolved=$(realpath -e -- "$cand/$rel2" 2>/dev/null || true)
                    break
                  fi
                done
              fi
              ;;
            *)
              resolved=$(realpath -e -- "$src" 2>/dev/null || true)
              ;;
          esac
        else
          resolved=$(realpath -e -- "$src" 2>/dev/null || true)
        fi
        if [ -n "$resolved" ] && [ -f "$resolved" ]; then
          mkdir -p -- "$(dirname -- "$dest")"
          ln -s -- "$resolved" "$dest"
        fi
      done < <(find "$dep/$sub" \( -type f -o -type l \) -print0 2>/dev/null | LC_ALL=C sort -z)
    done
  done
fi
