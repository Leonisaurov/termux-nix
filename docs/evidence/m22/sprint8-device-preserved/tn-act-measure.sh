#!/data/data/com.termux/files/usr/bin/bash
set -u
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
CAND=$HOME/.termux-nix-candidate/scripts
D=$HOME/tn-act-measure
rm -rf "$D"; mkdir -p "$D"
prof=$PREFIX/nix/var/nix/profiles/default
state=$PREFIX/nix/var/lib/termux-nix
restore_candidate() {
  local backup
  backup=$(cat "$HOME/.termux-nix-candidate-backup" 2>/dev/null || true)
  if [ -n "$backup" ] && [ -d "$backup" ]; then
    bash "$HOME/.termux-nix-candidate/device-candidate-install.sh" --restore "$backup" >"$D/restore.log" 2>&1
    echo "restore_rc=$?" >> "$D/summary"
  fi
}
trap restore_candidate EXIT
resync() {
  local f
  for f in "$CAND"/*; do
    [ -f "$f" ] || continue
    cp -p "$f" "$PREFIX/nix/bin/$(basename "$f")"
  done
}
names() {
  nix profile list --profile "$prof" --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print("\n".join(sorted(d["elements"].keys())))'
}
names > "$D/before.names"
cp "$state/activation.tsv" "$D/journal-before.tsv" 2>/dev/null || true
readlink -f "$prof" > "$D/profile-before"
cat "$state/activation.current" > "$D/current-before" 2>/dev/null || true
measure() {
  local name=$1; shift
  resync
  local t0 t1 rc ms
  t0=$(date +%s%N)
  timeout 180 "$@" >"$D/$name.out" 2>&1
  rc=$?
  t1=$(date +%s%N)
  ms=$(( (t1 - t0) / 1000000 ))
  printf '%s\trc=%s\t%sms\n' "$name" "$rc" "$ms" | tee -a "$D/perf.tsv"
  {
    echo "journal: $(wc -l < "$state/activation.tsv" 2>/dev/null) lines, $(wc -c < "$state/activation.tsv" 2>/dev/null) bytes"
    echo "current: $(cat "$state/activation.current" 2>/dev/null)"
    echo "profile: $(readlink -f "$prof" 2>/dev/null)"
  } >> "$D/$name.state"
}
measure remove_hello "$PREFIX/bin/pkg" remove hello
measure rollback_hello "$PREFIX/bin/pkg" rollback
measure noop "$PREFIX/nix/bin/termux-nix" activate
names > "$D/after.names"
if ! diff -q "$D/before.names" "$D/after.names" >/dev/null; then
  if grep -qx hello "$D/before.names" && ! grep -qx hello "$D/after.names"; then
    resync
    timeout 120 "$PREFIX/bin/pkg" ins hello >>"$D/repair-profile.log" 2>&1
  elif ! grep -qx hello "$D/before.names" && grep -qx hello "$D/after.names"; then
    resync
    timeout 120 "$PREFIX/bin/pkg" remove hello >>"$D/repair-profile.log" 2>&1
  fi
  names > "$D/after2.names"
else
  cp "$D/after.names" "$D/after2.names"
fi
if diff -q "$D/before.names" "$D/after2.names" >/dev/null; then
  echo "profile_restored=OK" >> "$D/summary"
else
  echo "profile_restored=FAIL" >> "$D/summary"
fi
printf 'journal_before_lines=%s journal_after_lines=%s\n' \
  "$(wc -l < "$D/journal-before.tsv" 2>/dev/null)" \
  "$(wc -l < "$state/activation.tsv" 2>/dev/null)" >> "$D/summary"
restore_candidate
trap - EXIT
echo "DONE" >> "$D/summary"
