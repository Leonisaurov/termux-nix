#!/data/data/com.termux/files/usr/bin/bash
set -u
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
BIN=$PREFIX/nix/bin
CAND=$HOME/.termux-nix-candidate/scripts
BACKUP_MARK=$HOME/.termux-nix-candidate-backup
D=$HOME/tn-engine-measure
rm -rf "$D"; mkdir -p "$D"
prof=$PREFIX/nix/var/nix/profiles/default
state=$PREFIX/nix/var/lib/termux-nix
journal=$state/activation.tsv
engine=$BIN/termux-nix-activate
resync() {
  local f
  for f in "$CAND"/*; do
    [ -f "$f" ] || continue
    cp -p "$f" "$BIN/$(basename "$f")"
  done
}
restore_stable() {
  local backup
  backup=$(cat "$BACKUP_MARK" 2>/dev/null || true)
  if [ -n "$backup" ] && [ -d "$backup" ]; then
    bash "$HOME/.termux-nix-candidate/device-candidate-install.sh" --restore "$backup" >"$D/restore.log" 2>&1
    echo "restore_rc=$?" >> "$D/summary"
  fi
}
on_exit() {
  local pcur
  pcur=$(readlink -f "$prof" 2>/dev/null || true)
  echo "exit_profile=$pcur" >> "$D/summary"
  echo "exit_current=$(cat "$state/activation.current" 2>/dev/null || true)" >> "$D/summary"
  restore_stable
}
trap on_exit EXIT
names() {
  nix profile list --profile "$prof" --json 2>/dev/null \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print("\n".join(sorted(d["elements"].keys())))'
}
names > "$D/before.names"
old=$(readlink -f "$prof"); echo "old=$old" >> "$D/summary"
cat "$state/activation.current" > "$D/current-before"
cp "$journal" "$D/journal-before.tsv"
run_nix() {
  local name=$1; shift
  local t0 t1 rc ms
  t0=$(date +%s%N)
  timeout 240 "$@" >"$D/$name.out" 2>&1
  rc=$?
  t1=$(date +%s%N); ms=$(( (t1-t0)/1000000 ))
  printf '%s\trc=%s\t%sms\n' "$name" "$rc" "$ms" | tee -a "$D/perf.tsv"
  return $rc
}
run_eng() {
  local name=$1 from=$2 gen=$3
  local t0 t1 rc ms
  t0=$(date +%s%N)
  TERMUX_NIX_TIMING=1 timeout 180 "$engine" --prefix "$PREFIX" --generation "$gen" \
    --journal "$journal" --upgrade-from "$from" --on-collision keep \
    --protect "$PREFIX/bin/pkg" --protect "$PREFIX/var" \
    --protect "$PREFIX/nix" --protect "$PREFIX/etc/nix" >"$D/$name.out" 2>&1
  rc=$?
  t1=$(date +%s%N); ms=$(( (t1-t0)/1000000 ))
  printf '%s\trc=%s\t%sms\n' "$name" "$rc" "$ms" | tee -a "$D/perf.tsv"
  if [ "$rc" -eq 0 ] && [ "$gen" != "$from" ]; then
    printf '%s\n' "$gen" > "$state/activation.current"
  fi
  {
    echo "journal: $(wc -l < "$journal") lines, $(wc -c < "$journal") bytes"
    echo "current: $(cat "$state/activation.current")"
    echo "profile: $(readlink -f "$prof")"
  } >> "$D/$name.state"
  return $rc
}
resync
run_nix nix_remove nix profile remove --profile "$prof" hello
new=$(readlink -f "$prof")
echo "new=$new" >> "$D/summary"
if [ "$new" = "$old" ]; then
  echo "remove did not change profile" >> "$D/summary"
else
  run_eng engine_remove "$old" "$new"
fi
resync
run_nix nix_rollback nix profile rollback --profile "$prof"
back=$(readlink -f "$prof")
echo "back=$back" >> "$D/summary"
if [ "$back" != "$new" ]; then
  resync
  run_eng engine_rollback "$new" "$back"
fi
resync
cur=$(readlink -f "$prof")
run_eng engine_noop "$cur" "$cur"
names > "$D/after.names"
if diff -q "$D/before.names" "$D/after.names" >/dev/null; then
  echo "profile_restored=OK" >> "$D/summary"
else
  echo "profile_restored=FAIL" >> "$D/summary"
fi
echo "final_profile=$(readlink -f "$prof")" >> "$D/summary"
echo "final_current=$(cat "$state/activation.current")" >> "$D/summary"
echo "journal_final: $(wc -l < "$journal") lines, $(wc -c < "$journal") bytes" >> "$D/summary"
restore_stable
trap - EXIT
echo "DONE" >> "$D/summary"
