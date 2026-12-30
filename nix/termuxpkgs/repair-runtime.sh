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

deps=()
if [ -n "$closure_paths" ]; then
  # shellcheck disable=SC2206
  deps=($closure_paths)
fi
if [ "${#deps[@]}" -gt 0 ]; then
  mapfile -t deps < <(printf '%s\n' "${deps[@]}" | LC_ALL=C sort -u)
fi

out_real=$(realpath -m -- "$out")
deps_real=()
for dep in "${deps[@]}"; do
  deps_real+=("$(realpath -m -- "$dep")")
done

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

is_under() { # canonical_path canonical_root
  [ "$1" = "$2" ] && return 0
  case "$1" in
    "$2"/*) return 0 ;;
  esac
  return 1
}

allowed_canonical() { # canonical_existing_path
  local canon=$1 dep_real
  is_under "$canon" "$out_real" && return 0
  for dep_real in "${deps_real[@]}"; do
    is_under "$canon" "$dep_real" && return 0
  done
  return 1
}

allowed_target() { # path (resuelve symlinks antes de comprobar contención)
  local target=$1 canon
  [ -e "$target" ] || return 1
  canon=$(realpath -e -- "$target" 2>/dev/null || true)
  [ -n "$canon" ] || return 1
  allowed_canonical "$canon"
}

path_under_out() { # ruta candidata (puede no existir; sin escapar por ..)
  local candidate
  candidate=$(realpath -m -- "$1" 2>/dev/null || true)
  [ -n "$candidate" ] || return 1
  is_under "$candidate" "$out_real"
}

safe_rel_path() { # ruta relativa de salida (rechaza absolutas/..)
  local p=$1
  [ -n "$p" ] || return 1
  case "$p" in
    /*) return 1 ;;
  esac
  case "/$p/" in
    */../*|*/./*) return 1 ;;
  esac
  return 0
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
          resolved=$(realpath -e -- "$out/$rel" 2>/dev/null || true)
          if [ -n "$resolved" ] && allowed_canonical "$resolved"; then
            rel_link=$(realpath -m --relative-to="$(dirname -- "$link")" "$resolved")
            ln -sfn -- "$rel_link" "$link"
            continue
          fi
        fi
        for dep in "${deps[@]}"; do
          if [ -f "$dep/$rel" ]; then
            resolved=$(realpath -e -- "$dep/$rel" 2>/dev/null || true)
            if [ -n "$resolved" ] && allowed_canonical "$resolved"; then
              ln -sfn -- "$resolved" "$link"
              break
            fi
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
      resolved=$(realpath -m -- "$link" 2>/dev/null || true)
      if [ -n "$resolved" ] && allowed_target "$resolved"; then
        continue
      fi
      rm -f -- "$link"
      changed=1
    done < <(find "$out" -type l -print0 2>/dev/null)
    [ "$changed" -eq 0 ] && break
  done
  # El wrapper siempre exporta LD_LIBRARY_PATH="$out/lib:...": garantizar
  # ese directorio tras la limpieza, sin crear a través de un symlink.
  if [ ! -L "$out/lib" ]; then
    mkdir -p -- "$out/lib"
  fi
fi

# 3. Poda de alias colgantes conocidos de paquetes divididos (p. ej. llvm).
if [ -n "$prune_paths" ]; then
  # shellcheck disable=SC2206
  prunes=($prune_paths)
  for rel in "${prunes[@]}"; do
    if ! safe_rel_path "$rel" || ! path_under_out "$out/$rel"; then
      echo "repair-runtime: error: ruta de poda fuera de \$out: $rel" >&2
      exit 1
    fi
    rm -f -- "$out/$rel"
  done
fi

# 4. Parsers Tree-sitter del cierre en runtime/parser/<lang>.so para que
#    vim.treesitter.language.add() los descubra automáticamente sin rutas
#    manuales (Neovim busca parser/<lang>.* en runtimepath).
if [ -n "$parser_dir" ]; then
  if ! safe_rel_path "$parser_dir" || ! path_under_out "$out/$parser_dir"; then
    echo "repair-runtime: error: parser_dir fuera de \$out: $parser_dir" >&2
    exit 1
  fi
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
      if [ -n "$resolved" ] && [ -f "$resolved" ] &&
         allowed_canonical "$resolved"; then
        ln -s -- "$resolved" "$out/$parser_dir/$base"
      else
        echo "repair-runtime: aviso: parser fuera del cierre ignorado: $so" >&2
      fi
    done
  done
fi

# 5. Módulos Lua del cierre (p. ej. lpeg.so/re.lua) en un árbol privado del
#    paquete; el wrapper añade LUA_CPATH/LUA_PATH apuntando ahí. Se resuelven
#    los symlinks que los paquetes Termux dejan apuntando a $PREFIX.
if [ -n "$lua_root" ] && [ -n "$lua_ver" ]; then
  if ! safe_rel_path "$lua_root" || ! path_under_out "$out/$lua_root"; then
    echo "repair-runtime: error: lua_root fuera de \$out: $lua_root" >&2
    exit 1
  fi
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
        if [ -n "$resolved" ] && [ -f "$resolved" ] &&
           allowed_canonical "$resolved"; then
          mkdir -p -- "$(dirname -- "$dest")"
          ln -s -- "$resolved" "$dest"
        else
          echo "repair-runtime: aviso: módulo Lua fuera del cierre ignorado: $src" >&2
        fi
      done < <(find "$dep/$sub" \( -type f -o -type l \) -print0 2>/dev/null | LC_ALL=C sort -z)
    done
  done
fi
