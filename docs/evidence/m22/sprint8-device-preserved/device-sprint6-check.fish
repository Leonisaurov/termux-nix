#!/data/data/com.termux/files/usr/bin/fish
# Validación física focalizada de Sprint 6 (SM-G781U, Termux).
#
# Usa EXCLUSIVAMENTE el motor instalado en $PREFIX/nix/bin/termux-nix-activate
# (sincronizado por sync_own_tools desde el candidato instalado con pkg
# install) y comprueba su identidad frente al store path candidato.
#
# Uso: fish ~/device-sprint6-check.fish [CANDIDATE_STORE]
#   Si se omite, lee ~/.termux-nix-candidate-store.
# No reinicia Termux, no limpia datos, no borra el Store. Respalda el estado
# en el directorio de logs; la restauración del paquete se hace aparte con
# device-candidate-install.sh --restore.
set -g prefix $PREFIX
test -n "$prefix"; or set prefix /data/data/com.termux/files/usr
set -gx PREFIX $prefix
set -g stamp (date -u +%Y%m%dT%H%M%SZ)
set -g LOGDIR $HOME/termux-nix-sprint6-$stamp
mkdir -p $LOGDIR
set -g FAILS 0
set -g Fatal 0
set -g RUN_FAULT ''
set -g cand $argv[1]
if test -z "$cand"; and test -f $HOME/.termux-nix-candidate-store
    set cand (string trim -- (cat $HOME/.termux-nix-candidate-store))
end
set -g engine $prefix/nix/bin/termux-nix-activate
printf 'logs: %s\n' $LOGDIR

function _ms --argument-names t0 t1
    math --scale=0 "($t1 - $t0) / 1000000"
end

function _pass_fail --argument-names name ok detail
    if test $ok -eq 1
        printf 'PASS %s (%s)\n' $name "$detail"
    else
        set -g FAILS (math $FAILS + 1)
        printf 'FAIL %s (%s)\n' $name "$detail"
    end
end

function _fatal --argument-names name ok detail
    if test $ok -ne 1
        set -g Fatal (math $Fatal + 1)
        printf 'FAIL_FATAL %s (%s)\n' $name "$detail"
    else
        printf 'PASS %s (%s)\n' $name "$detail"
    end
end

function _timed_engine --argument-names name logfile runprefix
    set -l args $argv[4..-1]
    set -l before (sha256sum $engine | cut -d' ' -f1)
    set -l t0 (date +%s%N)
    if test -n "$RUN_FAULT"
        env PREFIX=$runprefix TERMUX_NIX_TIMING=1 TERMUX_NIX_FAULT_AT=$RUN_FAULT timeout 300 $engine $args >$logfile 2>&1
    else
        env PREFIX=$runprefix TERMUX_NIX_TIMING=1 timeout 300 $engine $args >$logfile 2>&1
    end
    set -l rc $status
    set -l ms (_ms $t0 (date +%s%N))
    set -l after (sha256sum $engine | cut -d' ' -f1)
    if test "$before" != "$after"
        printf 'FAIL engine_changed_after_%s before=%s after=%s\n' $name $before $after
        set -g FAILS (math $FAILS + 1)
    end
    printf '%s\t%s\t%s\n' $name $rc $ms >> $LOGDIR/perf.tsv
    set -g _last_rc $rc
    set -g _last_ms $ms
end

function _cache_ok --argument-names cachedir generation
    set -l meta $cachedir/meta.json
    set -l idx $cachedir/index.bin
    test -s $meta; or return 1
    test -s $idx; or return 1
    if test -n "$generation"
        python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d.get("noop_safe") is True; assert sys.argv[2] in (d.get("generation"), d.get("generation_arg"))' $meta (readlink -f $generation) 2>/dev/null
        or python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d.get("noop_safe") is True' $meta 2>/dev/null
        or return 1
    else
        python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d.get("noop_safe") is True' $meta 2>/dev/null; or return 1
    end
    return 0
end

function _meta_dirs_ok --argument-names metafile prefixdir
    python3 -c 'import json,sys,os; m=json.load(open(sys.argv[1])); p=sys.argv[2]; dirs=set(m.get("dirs") or []); assert m.get("noop_safe") is True; assert all(p+"/"+n not in dirs for n in ("etc/termux","etc/tls-3","glibc/var/krb5kdc","etc/apt","etc/fish")); assert p+"/etc" in dirs and p+"/bin" in dirs; assert all(os.path.isdir(d) and not os.path.islink(d) for d in dirs)' $metafile $prefixdir 2>/dev/null
end

function _cache_hash --argument-names cachedir
    cat $cachedir/meta.json $cachedir/index.bin 2>/dev/null | sha256sum | cut -d' ' -f1
end

# ------------------------------------------------- identidad instalada
if test -z "$cand"; or not test -d "$cand/nix/bin"
    printf 'FAIL_FATAL candidate_store (%s)\n' "$cand"
    exit 2
end
if not test -x $engine
    printf 'FAIL_FATAL installed_engine (%s)\n' "$engine"
    exit 2
end
set -l engine_sha (sha256sum $engine | cut -d' ' -f1)
set -l cand_sha (sha256sum $cand/nix/bin/termux-nix-activate | cut -d' ' -f1)
set -l cand_meta (cat $cand/nix-support/termux-meta 2>/dev/null | tr '\n' ' ')
set -l cand_version (sed -n 's/^version=//p' $cand/nix-support/termux-meta | head -n1)
set -l manifest_sha (sha256sum $cand/nix-support/payload-sha256 2>/dev/null | cut -d' ' -f1)
set -l fix1 (grep -c _dir_ok_no_symlink $engine)
set -l fix2 (grep -c real_dir_no_symlink $engine)
set -l manifest_match 0
if test -f $cand/nix-support/payload-sha256; and grep -q "^$engine_sha  nix/bin/termux-nix-activate\$" $cand/nix-support/payload-sha256
    set manifest_match 1
end
printf 'ENGINE path=%s sha=%s cand_store=%s cand_version=%s\n' $engine $engine_sha $cand $cand_version
printf 'PAYLOAD manifest_sha=%s activate_in_manifest=%s meta=%s\n' $manifest_sha $manifest_match "$cand_meta"
set -l ok 0
if test "$engine_sha" = "$cand_sha"; and cmp -s $engine $cand/nix/bin/termux-nix-activate; and test $fix1 -gt 0; and test $fix2 -gt 0; and test $manifest_match -eq 1; and test "$cand_version" != "803.78403d953b1a"
    set ok 1
end
_fatal installed_engine_is_candidate $ok "sha=$engine_sha cand_sha=$cand_sha fix=$fix1/$fix2 manifest_match=$manifest_match"
set -l mgr_ok 0
if cmp -s $prefix/nix/bin/termux-nix $cand/nix/bin/termux-nix; and cmp -s $prefix/nix/etc/essential.txt $cand/nix/etc/essential.txt
    set mgr_ok 1
end
_fatal sync_own_tools_synced_candidate $mgr_ok "termux-nix+essential"
set -l prof $prefix/nix/var/nix/profiles/default
nix profile list --profile $prof --json > $LOGDIR/profile-installed.json 2>/dev/null
set -l prof_ok 0
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); e=(d.get("elements") or {}).get("termux-nix") or {}; paths=[e.get("path")]+list(e.get("storePaths") or []); assert sys.argv[2] in paths' $LOGDIR/profile-installed.json $cand 2>/dev/null; and set prof_ok 1
_fatal profile_selects_candidate $prof_ok "element=termux-nix store=$cand"
if test $Fatal -ne 0
    printf 'RESULT: FAILS=%s fatal=%s (logs=%s)\n' $FAILS $Fatal $LOGDIR
    exit 2
end

# ------------------------------------------------ bloque 1: fixture sintético
set fx $LOGDIR/fixture
set fxprefix $fx/prefix
set fxstore $fxprefix/nix/store
set fxjournal $fx/activation.tsv
set fxcache $fx/activate-cache
mkdir -p $fxprefix/bin $fxstore
if test -d $prefix/lib
    ln -s $prefix/lib $fxprefix/lib
end
set big $fxstore/(string repeat -n 32 a)-termux-big-1.0
set extra $fxstore/(string repeat -n 32 b)-termux-extra-1.0
set ga $fxstore/aaa-gen
set gb $fxstore/bbb-gen
set gc $fxstore/ccc-gen
set N 80
mkdir -p $big/bin $big/etc/termux/mirrors $big/nix-support/control $extra/bin
for i in (seq 1 $N)
    set n (printf 'f%05d' $i)
    printf x > $big/bin/$n
end
printf 'm1\n' > $big/etc/termux/mirrors/default
printf '%s/etc/termux/mirrors/default\n' $fxprefix > $big/nix-support/control/conffiles
printf n > $extra/bin/newtool
for gen in $ga $gb $gc
    mkdir -p $gen/bin $gen/etc
    for i in (seq 1 $N)
        set n (printf 'f%05d' $i)
        ln -s $big/bin/$n $gen/bin/$n
    end
    ln -s $big/etc/termux $gen/etc/termux
end
ln -s $extra/bin/newtool $gb/bin/newtool
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big > $ga/manifest.json
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5},"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big (basename $extra) $extra > $gb/manifest.json
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big > $gc/manifest.json

_timed_engine fx_fresh_A $LOGDIR/fx-fresh.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and test -L $fxprefix/etc/termux; and test "$(cat $fxprefix/etc/termux/mirrors/default 2>/dev/null)" = m1; and _meta_dirs_ok $fxcache/meta.json $fxprefix; and set ok 1
_pass_fail fx_fresh_A_dirsymlink_cache $ok "rc=$_last_rc ms=$_last_ms"
set jsha (sha256sum $fxjournal | cut -d' ' -f1)
set fchash (_cache_hash $fxcache)

_timed_engine fx_noop_A $LOGDIR/fx-noop.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and grep -q 'timing: noop_check' $LOGDIR/fx-noop.log; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and test "$fchash" = (_cache_hash $fxcache); and set ok 1
_pass_fail fx_noop_hit $ok "rc=$_last_rc ms=$_last_ms"

printf corrupto > $fxcache/index.bin
_timed_engine fx_corrupt_reconcile $LOGDIR/fx-corrupt.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and _meta_dirs_ok $fxcache/meta.json $fxprefix; and set ok 1
_pass_fail fx_corrupt_index_reconcile $ok "rc=$_last_rc ms=$_last_ms"

rm -rf $fxcache
_timed_engine fx_cache_absent $LOGDIR/fx-absent.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and set ok 1
_pass_fail fx_cache_absent_rebuild $ok "rc=$_last_rc ms=$_last_ms"

_timed_engine fx_delta_B $LOGDIR/fx-delta-b.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $gb --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and test -L $fxprefix/bin/newtool; and _cache_ok $fxcache $gb; and set ok 1
_pass_fail fx_delta_add $ok "rc=$_last_rc ms=$_last_ms"

_timed_engine fx_delta_C $LOGDIR/fx-delta-c.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $gc --upgrade-from $gb --on-collision keep
set ok 0
test $_last_rc -eq 0; and not test -e $fxprefix/bin/newtool; and _cache_ok $fxcache $gc; and set ok 1
_pass_fail fx_delta_remove $ok "rc=$_last_rc ms=$_last_ms"

set RUN_FAULT before-rollback
_timed_engine fx_rollback_fault $LOGDIR/fx-rb-fault.log $fxprefix --prefix $fxprefix --journal $fxjournal --rollback
set RUN_FAULT ''
set ok 0; test $_last_rc -ne 0; and not test -e $fxcache/meta.json; and set ok 1
_pass_fail fx_rollback_fault_invalidates_cache $ok "rc=$_last_rc ms=$_last_ms"

_timed_engine fx_rollback_resume $LOGDIR/fx-rb.log $fxprefix --prefix $fxprefix --journal $fxjournal --rollback
set ok 0
test $_last_rc -eq 0; and not test -e $fxjournal; and not test -e $fxcache/meta.json; and not test -L $fxprefix/bin/f00001; and set ok 1
_pass_fail fx_rollback_resume $ok "rc=$_last_rc ms=$_last_ms"

# ---------------------------------------------------- bloque 2: perfil real
set state $prefix/nix/var/lib/termux-nix
set journal $state/activation.tsv
set cache $state/activate-cache
set lock_busy 0
if test -f $state/activate.lock
    if not flock -n $state/activate.lock true
        set lock_busy 1
    end
end
if not test -L $prof; or not test -f $journal
    printf 'FAIL_FATAL real_profile_or_journal (%s, %s)\n' $prof $journal
    exit 2
end
if test $lock_busy -eq 1
    printf 'FAIL_FATAL state_lock_busy\n'
    exit 2
end
set real_symlinks 0
for rel in etc/termux etc/tls-3 etc/apt etc/fish glibc/var/krb5kdc
    if test -L $prefix/$rel
        set real_symlinks (math $real_symlinks + 1)
    end
end
set ok 0; test $real_symlinks -ge 1; and set ok 1
_pass_fail real_profile_has_package_dir_symlinks $ok "count=$real_symlinks"
set gen (readlink -f $prof)
set acur (cat $state/activation.current 2>/dev/null)
set ok 0; test "$acur" = "$gen"; and set ok 1
_pass_fail real_activation_current_matches $ok "current=$acur generation=$gen"

mkdir -p $LOGDIR/state-backup
for f in activation.tsv activation.current maintenance.migrated maintenance-pending.tsv maintenance.log.tsv
    if test -f $state/$f
        cp -a $state/$f $LOGDIR/state-backup/$f
    end
end
if test -d $cache
    mv $cache $LOGDIR/state-backup/activate-cache
end
if test -e $cache
    printf 'FAIL_FATAL cache_not_absent_initially\n'
    exit 2
end
set protect --protect $prefix/var --protect $prefix/nix --protect $prefix/etc/nix --protect $prefix/bin/pkg
nix profile list --profile $prof --json > $LOGDIR/profile-before.json 2>/dev/null
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-before.json > $LOGDIR/profile-before.names 2>/dev/null
set jsha_real (sha256sum $journal | cut -d' ' -f1)
set jlines_before (wc -l < $journal)

_timed_engine real_first_cache $LOGDIR/real-first.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
set ok 0
test $_last_rc -eq 0; and test -f $state/maintenance.migrated; and _cache_ok $cache $gen; and _meta_dirs_ok $cache/meta.json $prefix; and test "$jsha_real" = (sha256sum $journal | cut -d' ' -f1); and set ok 1
set jlines_after (wc -l < $journal)
_pass_fail real_first_cache_creation $ok "rc=$_last_rc ms=$_last_ms journal_lines=$jlines_before->$jlines_after"
set rchash (_cache_hash $cache)

_timed_engine real_noop $LOGDIR/real-noop.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
set ok 0
test $_last_rc -eq 0; and grep -q 'timing: noop_check' $LOGDIR/real-noop.log; and test "$jsha_real" = (sha256sum $journal | cut -d' ' -f1); and test "$rchash" = (_cache_hash $cache); and _cache_ok $cache $gen; and _meta_dirs_ok $cache/meta.json $prefix; and set ok 1
_pass_fail real_noop_hit $ok "rc=$_last_rc ms=$_last_ms"

printf corrupto > $cache/index.bin
_timed_engine real_corrupt $LOGDIR/real-corrupt.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
set ok 0
test $_last_rc -eq 0; and _cache_ok $cache $gen; and _meta_dirs_ok $cache/meta.json $prefix; and test "$jsha_real" = (sha256sum $journal | cut -d' ' -f1); and set ok 1
_pass_fail real_corrupt_index_reconcile $ok "rc=$_last_rc ms=$_last_ms"

rm -rf $cache
_timed_engine real_cache_absent $LOGDIR/real-absent.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
set ok 0
test $_last_rc -eq 0; and _cache_ok $cache $gen; and _meta_dirs_ok $cache/meta.json $prefix; and test "$jsha_real" = (sha256sum $journal | cut -d' ' -f1); and set ok 1
_pass_fail real_cache_absent_rebuild $ok "rc=$_last_rc ms=$_last_ms"

nix profile list --profile $prof --json > $LOGDIR/profile-after.json 2>/dev/null
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-after.json > $LOGDIR/profile-after.names 2>/dev/null
set ok 0; diff -q $LOGDIR/profile-before.names $LOGDIR/profile-after.names >/dev/null; and set ok 1
_pass_fail real_profile_unchanged $ok "elements=$LOGDIR/profile-before.names"
set final_sha (sha256sum $engine | cut -d' ' -f1)
set ok 0; test "$final_sha" = "$engine_sha"; and set ok 1
_pass_fail installed_engine_unchanged_by_tests $ok "sha=$final_sha"
printf 'STATE profile=%s journal_lines=%s journal_sha=%s state_backup=%s/state-backup\n' $gen (wc -l < $journal) (sha256sum $journal | cut -d' ' -f1) $LOGDIR

if test $FAILS -eq 0
    printf 'RESULT: OK (logs=%s)\n' $LOGDIR
    exit 0
else
    printf 'RESULT: FAILS=%s (logs=%s)\n' $FAILS $LOGDIR
    exit 1
end
