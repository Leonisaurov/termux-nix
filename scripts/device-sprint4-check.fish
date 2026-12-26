#!/data/data/com.termux/files/usr/bin/fish
# Validación física compacta y determinista de Sprint 4 (SM-G781U, Termux).
#
# Ejecutar desde Termux/fish con los scripts nuevos en ~/tn-sprint4-src:
#   fish ~/device-sprint4-check.fish [SRC_DIR]
#
# No resetea Termux, no reinstala el bootstrap, no borra el Store ni limpia
# datos. Hace dos bloques (objetivo < 5 min en el teléfono):
#   1) fixture sintético propio en el directorio de logs (no toca el perfil):
#      fresca, no-op cacheado, índice corrupto, caché ausente, delta add/remove,
#      rollback interrumpido y reanudación;
#   2) perfil real: una activación directa con el motor nuevo sobre la
#      generación ya activa (crea/migra la caché), no-op cacheado e índice
#      corrupto reconciliado; guarda respaldo de los ficheros de estado en el
#      log y deja el journal/caché válidos (nunca borra enlaces del usuario ni
#      el Store). Ante fallo, no restaura a ciegas: conserva logs y respaldo.
set -g prefix $PREFIX
test -n "$prefix"; or set prefix /data/data/com.termux/files/usr
set -gx PREFIX $prefix
set -g stamp (date -u +%Y%m%dT%H%M%SZ)
set -g LOGDIR $HOME/termux-nix-sprint4-$stamp
mkdir -p $LOGDIR
set -g FAILS 0
set -g RUN_FAULT ''
set -g src $argv[1]
test -n "$src"; or set src $HOME/tn-sprint4-src
set -g engine $src/scripts/termux-nix-activate
printf 'logs: %s\n' $LOGDIR
if not test -f $engine
    printf 'FAIL: falta motor nuevo en %s\n' $engine
    exit 2
end
if not command -q timeout; or not command -q flock
    printf 'FAIL: faltan timeout/flock en PATH\n'
    exit 2
end

function _ms --argument-names t0 t1
    math --scale=0 "($t1 - $t0) / 1000000"
end

function _timed_engine --argument-names name logfile runprefix
    set -l args $argv[4..-1]
    set -l t0 (date +%s%N)
    if test -n "$RUN_FAULT"
        env PREFIX=$runprefix TERMUX_NIX_TIMING=1 TERMUX_NIX_FAULT_AT=$RUN_FAULT timeout 300 bash $engine $args >$logfile 2>&1
    else
        env PREFIX=$runprefix TERMUX_NIX_TIMING=1 timeout 300 bash $engine $args >$logfile 2>&1
    end
    set -l rc $status
    set -l ms (_ms $t0 (date +%s%N))
    printf '%s\t%s\t%s\n' $name $rc $ms >> $LOGDIR/perf.tsv
    set -g _last_rc $rc
    set -g _last_ms $ms
end

function _pass_fail --argument-names name ok detail
    if test $ok -eq 1
        printf 'PASS %s (%s)\n' $name "$detail"
    else
        set -g FAILS (math $FAILS + 1)
        printf 'FAIL %s (%s)\n' $name "$detail"
    end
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
set N 400
mkdir -p $big/bin $extra/bin
for i in (seq 1 $N)
    set n (printf 'f%05d' $i)
    printf x > $big/bin/$n
end
printf n > $extra/bin/newtool
for gen in $ga $gb $gc
    mkdir -p $gen/bin
    for i in (seq 1 $N)
        set n (printf 'f%05d' $i)
        ln -s $big/bin/$n $gen/bin/$n
    end
end
ln -s $extra/bin/newtool $gb/bin/newtool
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big > $ga/manifest.json
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5},"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big (basename $extra) $extra > $gb/manifest.json
printf '{"version":3,"elements":{"%s":{"active":true,"storePaths":["%s"],"priority":5}}}\n' (basename $big) $big > $gc/manifest.json

_timed_engine fx_fresh_A $LOGDIR/fx-fresh.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --on-collision keep
set ok 0; test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and set ok 1
_pass_fail fx_fresh_A_cache $ok "rc=$_last_rc ms=$_last_ms"
set jsha (sha256sum $fxjournal | cut -d' ' -f1)

_timed_engine fx_noop_A $LOGDIR/fx-noop.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and grep -q 'timing: noop_check' $LOGDIR/fx-noop.log; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and set ok 1
_pass_fail fx_noop_hit $ok "rc=$_last_rc ms=$_last_ms"

printf corrupto > $fxcache/index.bin
_timed_engine fx_corrupt_reconcile $LOGDIR/fx-corrupt.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0
test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and set ok 1
_pass_fail fx_corrupt_index_reconcile $ok "rc=$_last_rc ms=$_last_ms"

rm -rf $fxcache
_timed_engine fx_cache_absent $LOGDIR/fx-absent.log $fxprefix --prefix $fxprefix --journal $fxjournal --generation $ga --upgrade-from $ga --on-collision keep
set ok 0; test $_last_rc -eq 0; and _cache_ok $fxcache $ga; and test "$jsha" = (sha256sum $fxjournal | cut -d' ' -f1); and set ok 1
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
if not test -f $src/scripts/termux-nix; or not test -f $src/scripts/tools-payload.py
    printf 'FAIL: faltan scripts nuevos en %s\n' $src
    set FAILS (math $FAILS + 1)
else
    set prof $prefix/nix/var/nix/profiles/default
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
        printf 'FAIL: perfil/journal reales no encontrados (%s, %s)\n' $prof $journal
        set FAILS (math $FAILS + 1)
    else if test $lock_busy -eq 1
        printf 'FAIL: hay otro proceso operando en %s; reintentar\n' $state/activate.lock
        set FAILS (math $FAILS + 1)
    else
        mkdir -p $LOGDIR/state-backup
        for f in activation.tsv activation.current maintenance.migrated maintenance-pending.tsv maintenance.log.tsv
            if test -f $state/$f
                cp -a $state/$f $LOGDIR/state-backup/$f
            end
        end
        if test -d $cache
            cp -a $cache $LOGDIR/state-backup/activate-cache
        end
        set gen (readlink -f $prof)
        set protect --protect $prefix/var --protect $prefix/nix --protect $prefix/etc/nix --protect $prefix/bin/pkg
        nix profile list --profile $prof --json > $LOGDIR/profile-before.json 2>/dev/null
        python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-before.json > $LOGDIR/profile-before.names 2>/dev/null
        set jlines_before (wc -l < $journal)

        _timed_engine real_migrate_cache $LOGDIR/real-first.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
        set ok 0
        test $_last_rc -eq 0; and test -f $state/maintenance.migrated; and _cache_ok $cache $gen; and set ok 1
        _pass_fail real_first_or_migration $ok "rc=$_last_rc ms=$_last_ms journal_lines=$jlines_before->"(wc -l < $journal)
        set rsha (sha256sum $journal | cut -d' ' -f1)

        _timed_engine real_noop $LOGDIR/real-noop.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
        set ok 0
        test $_last_rc -eq 0; and grep -q 'timing: noop_check' $LOGDIR/real-noop.log; and test "$rsha" = (sha256sum $journal | cut -d' ' -f1); and _cache_ok $cache $gen; and set ok 1
        _pass_fail real_noop_hit $ok "rc=$_last_rc ms=$_last_ms"

        printf corrupto > $cache/index.bin
        _timed_engine real_corrupt $LOGDIR/real-corrupt.log $prefix --prefix $prefix --journal $journal --generation $gen --upgrade-from $gen --on-collision keep $protect
        set ok 0
        test $_last_rc -eq 0; and test "$rsha" = (sha256sum $journal | cut -d' ' -f1); and _cache_ok $cache $gen; and set ok 1
        _pass_fail real_corrupt_index_reconcile $ok "rc=$_last_rc ms=$_last_ms"

        nix profile list --profile $prof --json > $LOGDIR/profile-after.json 2>/dev/null
        python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(sorted(d["elements"].keys())))' $LOGDIR/profile-after.json > $LOGDIR/profile-after.names 2>/dev/null
        if diff -q $LOGDIR/profile-before.names $LOGDIR/profile-after.names >/dev/null
            printf 'PASS real_profile_unchanged\n'
        else
            set FAILS (math $FAILS + 1)
            printf 'FAIL real_profile_unchanged logs=%s/state-backup\n' $LOGDIR
        end
        printf 'STATE backup=%s/state-backup journal_lines=%s\n' $LOGDIR (wc -l < $journal)
    end
end

if test $FAILS -eq 0
    printf 'RESULT: OK (logs=%s)\n' $LOGDIR
    exit 0
else
    printf 'RESULT: FAILS=%s (logs=%s)\n' $FAILS $LOGDIR
    exit 1
end
