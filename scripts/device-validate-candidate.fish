#!/data/data/com.termux/files/usr/bin/fish
# Validación física compacta de candidato termux-nix (Samsung SM-G781U).
# Ejecutar desde Termux/fish:  fish ~/device-validate-candidate.fish
# Guarda logs completos en ~/termux-nix-validation-<UTC>/ y solo imprime
# líneas PASS/FAIL concisas + resumen de tiempos. Preserva el perfil: mide
# remove/rollback de hello y alias pkg ins; verifica que el estado final
# contiene los mismos paquetes que al inicio.
set -g prefix $PREFIX
test -n "$prefix"; or set prefix /data/data/com.termux/files/usr
set -gx PREFIX $prefix
set -g stamp (date -u +%Y%m%dT%H%M%SZ)
set -g LOGDIR $HOME/termux-nix-validation-$stamp
mkdir -p $LOGDIR
set -g FAILS 0
printf 'logs: %s\n' $LOGDIR
set -g cand_store ''
if test -f $HOME/.termux-nix-candidate-store
    set cand_store (string trim -- (cat $HOME/.termux-nix-candidate-store))
end
if test -z "$cand_store"; or not test -d "$cand_store/nix/bin"
    printf 'FAIL: ejecuta antes device-candidate-install.sh SRC_DIR\n'
    exit 2
end

function _ms --argument-names t0 t1
    math --scale=0 "($t1 - $t0) / 1000000"
end

function _check --argument-names name pattern
    set -l cmd $argv[3..-1]
    set -l log $LOGDIR/$name.log
    set -l t0 (date +%s%N)
    timeout 120 $cmd >$log 2>&1
    set -l rc $status
    set -l ms (_ms $t0 (date +%s%N))
    set -l matched 1
    if test -n "$pattern"
        grep -q -- "$pattern" $log; or set matched 0
    end
    if test $rc -eq 0 -a $matched -eq 1
        printf 'PASS %s (%sms)\n' $name $ms
    else
        set FAILS (math $FAILS + 1)
        printf 'FAIL %s rc=%s match=%s (%sms) log=%s\n' $name $rc $matched $ms $log
    end
end

function _timed --argument-names name
    set -l cmd $argv[2..-1]
    set -l log $LOGDIR/$name.log
    set -l t0 (date +%s%N)
    timeout 180 $cmd >$log 2>&1
    set -l rc $status
    set -l ms (_ms $t0 (date +%s%N))
    printf '%s\t%s\t%s\n' $name $rc $ms >> $LOGDIR/perf.tsv
    if test $rc -eq 0
        printf 'PASS %s (%sms)\n' $name $ms
    else
        set FAILS (math $FAILS + 1)
        printf 'FAIL %s rc=%s (%sms) log=%s\n' $name $rc $ms $log
    end
end

# --- Neovim/Vim ---
_check nvim_run_version "NVIM v0.13.0" nix run termux#neovim -- --version
_check nvim_shell_version "NVIM v0.13.0" nix shell termux#neovim --command nvim --version

set lua_script $LOGDIR/neovim-functional.lua
printf '%s\n' \
  'local function main()' \
  '  print("lua_ok", _VERSION)' \
  '  local ok, lpeg = pcall(require, "lpeg")' \
  '  assert(ok and type(lpeg) == "table", "lpeg no carga")' \
  '  print("lpeg_ok")' \
  '  assert(vim.treesitter.language.add("c"), "ts_c")' \
  '  assert(vim.treesitter.language.add("lua"), "ts_lua")' \
  '  print("ts_ok")' \
  '  local bc = vim.api.nvim_create_buf(false, true)' \
  '  vim.api.nvim_buf_set_lines(bc, 0, -1, false, { "int main(void){return 0;}" })' \
  '  local rootc = vim.treesitter.get_parser(bc, "c"):parse()[1]:root():type()' \
  '  assert(rootc == "translation_unit", "root_c=" .. tostring(rootc))' \
  '  print("root_c", rootc)' \
  '  local bl = vim.api.nvim_create_buf(false, true)' \
  '  vim.api.nvim_buf_set_lines(bl, 0, -1, false, { "local x = 1" })' \
  '  local rootl = vim.treesitter.get_parser(bl, "lua"):parse()[1]:root():type()' \
  '  assert(rootl == "chunk", "root_lua=" .. tostring(rootl))' \
  '  print("root_lua", rootl)' \
  '  print("functional-ok")' \
  'end' \
  'local ok, err = pcall(main)' \
  'if not ok then io.stderr:write(tostring(err) .. "\n"); os.exit(1) end' \
  > $lua_script
_check nvim_functional "functional-ok" nix run termux#neovim -- --headless -u NONE -c "lua dofile('$lua_script')" -c qa

set dev_dir $LOGDIR/nvim-dev
mkdir -p $dev_dir
printf '%s\n' \
  '{' \
  '  inputs.termux.url = "flake:termux";' \
  '  inputs.nixpkgs.follows = "termux";' \
  '  outputs = { self, termux, nixpkgs }:' \
  '    let tp = termux.lib.termuxpkgs; s = tp.system; p = termux.packages.${s}; in {' \
  '      devShells.${s}.default = tp.mkShell {' \
  '        name = "nvim-validation-shell";' \
  '        packages = [ p.neovim p.bash ];' \
  '      };' \
  '    };' \
  '}' > $dev_dir/flake.nix
_check nvim_develop "NVIM v0.13.0" nix develop path:$dev_dir --command nvim --version

set vim_file $LOGDIR/vim-edit.txt
_check vim_start "" nix run termux#vim -- --version
timeout 60 nix run termux#vim -- -Nu NONE -n -es -c 'call setline(1, "vim-ok")' -c "w! $vim_file" -c 'qa!' >$LOGDIR/vim-edit.log 2>&1
set vrc $status
set vcontent (string trim -- (cat $vim_file 2>/dev/null))
if test $vrc -eq 0 -a "$vcontent" = "vim-ok"
    printf 'PASS vim_edit (edit+wq)\n'
else
    set FAILS (math $FAILS + 1)
    printf 'FAIL vim_edit rc=%s log=%s\n' $vrc $LOGDIR/vim-edit.log
end

# --- OpenSSL ---
_check openssl_version "OpenSSL 4.1.1" nix run termux#openssl -- version
_check openssl_sha256 "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" sh -c 'printf abc | nix run termux#openssl -- dgst -sha256'

# --- pkg ins alias (sin argumentos: no instala ni toca el perfil) ---
set alias_log $LOGDIR/pkg_ins_alias.log
timeout 20 $prefix/bin/pkg ins >$alias_log 2>&1
set arc $status
if grep -q 'nada que instalar' $alias_log; and not grep -q 'comando pkg desconocido: ins' $alias_log
    printf 'PASS pkg_ins_alias (rc=%s)\n' $arc
else
    set FAILS (math $FAILS + 1)
    printf 'FAIL pkg_ins_alias rc=%s log=%s\n' $arc $alias_log
end

# --- Activación: perfil independiente (control) y principal ---
set prof $prefix/nix/var/nix/profiles/default
set state $prefix/nix/var/lib/termux-nix
cp $state/activation.tsv $LOGDIR/journal-before.tsv
nix profile list --profile $prof --json > $LOGDIR/profile-before.json 2>/dev/null
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-before.json > $LOGDIR/profile-before.names

set indep $LOGDIR/indep-profile
_timed indep_add nix profile add --profile $indep termux#hello
_timed indep_list nix profile list --profile $indep
_timed indep_remove nix profile remove --profile $indep hello
_timed indep_rollback nix profile rollback --profile $indep
rm -rf $indep $indep-*-link $indep.lock

_timed main_remove_hello $prefix/bin/pkg remove hello
cp $state/activation.tsv $LOGDIR/journal-after-remove.tsv
_timed main_rollback_hello $prefix/bin/pkg rollback
cp $state/activation.tsv $LOGDIR/journal-after-rollback.tsv
_timed main_noop $prefix/nix/bin/termux-nix activate
cp $state/activation.tsv $LOGDIR/journal-after-noop.tsv

# --- Journal stats (log completo; resumen en pantalla) ---
begin
  echo "== before =="; wc -l -c $LOGDIR/journal-before.tsv
  echo "== after remove =="; wc -l -c $LOGDIR/journal-after-remove.tsv
  echo "== after rollback =="; wc -l -c $LOGDIR/journal-after-rollback.tsv
  echo "== after noop =="; wc -l -c $LOGDIR/journal-after-noop.tsv
  for f in before after-remove after-rollback after-noop
    echo "-- kinds $f --"
    cut -f1 $LOGDIR/journal-$f.tsv | sort | uniq -c | sort -nr
  end
end > $LOGDIR/journal-stats.log 2>&1
wc -l $LOGDIR/journal-before.tsv $LOGDIR/journal-after-remove.tsv $LOGDIR/journal-after-rollback.tsv $LOGDIR/journal-after-noop.tsv > $LOGDIR/journal-delta.log 2>&1
printf 'JOURNAL %s\n' (tr '\n' ';' < $LOGDIR/journal-delta.log)

# --- Verificar que sync_own_tools conserva el payload del candidato ---
if test -f "$cand_store/nix/bin/termux-nix-activate"; and cmp -s $prefix/nix/bin/termux-nix-activate $cand_store/nix/bin/termux-nix-activate; and cmp -s $prefix/nix/bin/termux-nix $cand_store/nix/bin/termux-nix
    printf 'PASS own_tools_payload\n'
else
    set FAILS (math $FAILS + 1)
    printf 'FAIL own_tools_payload cand=%s\n' "$cand_store"
end

# --- Restaurar/verificar estado del perfil principal ---
nix profile list --profile $prof --json > $LOGDIR/profile-after.json 2>/dev/null
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-after.json > $LOGDIR/profile-after.names
if grep -qx 'hello' $LOGDIR/profile-before.names
    if not grep -qx 'hello' $LOGDIR/profile-after.names
        timeout 120 $prefix/bin/pkg ins hello >>$LOGDIR/restore.log 2>&1
    end
else
    if grep -qx 'hello' $LOGDIR/profile-after.names
        timeout 120 $prefix/bin/pkg remove hello >>$LOGDIR/restore.log 2>&1
    end
end
nix profile list --profile $prof --json > $LOGDIR/profile-after.json 2>/dev/null
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-after.json > $LOGDIR/profile-after.names
if diff -q $LOGDIR/profile-before.names $LOGDIR/profile-after.names >/dev/null
    printf 'PASS profile_restored\n'
else
    set FAILS (math $FAILS + 1)
    printf 'FAIL profile_restored diff=%s/%s\n' $LOGDIR/profile-before.names $LOGDIR/profile-after.names
end

# --- Smoke existente (proyecto C ya construido) ---
_check existing_c_project "termuxpkgs-c-ok" $HOME/termux-nix-c-test/result/bin/tp-c

# Dejar la instalación estable como estaba (flake y scripts originales).
if test -f $HOME/.termux-nix-candidate-backup
    set backup (cat $HOME/.termux-nix-candidate-backup)
    if test -d "$backup"
        if bash $HOME/.termux-nix-candidate/device-candidate-install.sh --restore "$backup" >>$LOGDIR/candidate-restore.log 2>&1
            printf 'PASS candidate_restored\n'
        else
            set FAILS (math $FAILS + 1)
            printf 'FAIL candidate_restored backup=%s log=%s\n' "$backup" $LOGDIR/candidate-restore.log
        end
    end
end

if test $FAILS -eq 0
    printf 'RESULT: OK (logs=%s)\n' $LOGDIR
    exit 0
else
    printf 'RESULT: FAILS=%s (logs=%s)\n' $FAILS $LOGDIR
    exit 1
end
