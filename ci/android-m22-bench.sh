#!/data/data/com.termux/files/usr/bin/bash
# M22.5: benchmark funcional en Android (AVD x86_64) con 3 repeticiones en el
# mismo entorno y bootstrap del Release indicado. Ejecuta el benchmark real
# existente (android-bench.sh) tres veces y agrega median/min/max por operación
# en JSON + TSV. Sirve para comparar baseline M21 (v0.3.0-m21) y candidato M22.
set -uo pipefail

SELF=${BASH_SOURCE[0]:-$0}
case "$SELF" in /*) ;; *) SELF="$(pwd)/$SELF" ;; esac
TERMUX_HOME=${TERMUX_HOME:-${HOME:-/data/data/com.termux/files/home}}
PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
export HOME="$TERMUX_HOME" PREFIX

if [ "${M22B_IN_LOGIN:-0}" != 1 ]; then
    export PATH="$PREFIX/bin:/system/bin:/system/xbin"
    export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
    mkdir -p "$HOME" "$TMPDIR" 2>/dev/null || true
    if [ ! -e "$PREFIX/nix/var/nix/profiles/default" ] \
            && [ ! -L "$PREFIX/nix/var/nix/profiles/default" ]; then
        full=""
        for cand in "$HOME/android-full.sh" "$PREFIX/bin/android-full.sh"; do
            [ -f "$cand" ] && { full=$cand; break; }
        done
        [ -n "$full" ] || {
            echo "FAIL: falta android-full.sh"; echo "RESULTADO: BENCH FAILS=1"; exit 1; }
        if ! timeout -k 20 14400 "$PREFIX/bin/bash" "$full" --install-only; then
            echo "FAIL: instalación bootstrap falló"
            echo "RESULTADO: BENCH FAILS=1"; exit 1
        fi
    fi
    exec env -i HOME="$HOME" PREFIX="$PREFIX" TERM="${TERM:-xterm-256color}" \
        TMPDIR="$PREFIX/tmp" LANG="${LANG:-C.UTF-8}" \
        PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        RELEASE_TAG="${RELEASE_TAG:-}" RELEASE_REPO="${RELEASE_REPO:-}" \
        BOOTSTRAP_URL="${BOOTSTRAP_URL:-}" BOOTSTRAP_MANIFEST="${BOOTSTRAP_MANIFEST:-}" \
        BOOTSTRAP_SHA256="${BOOTSTRAP_SHA256:-}" \
        M22B_IN_LOGIN=1 \
        "$PREFIX/bin/bash" -l "$SELF"
fi

FAIL=0
finish() { printf 'RESULTADO: BENCH FAILS=%s\n' "$FAIL"; exit "$FAIL"; }

work="$HOME/android-m22-bench"
rm -rf "$work"; mkdir -p "$work"
bench_src="$HOME/android-bench.sh"
[ -f "$bench_src" ] || { echo "FAIL: falta $bench_src"; FAIL=1; finish; }
echo "== M22.5 benchmark 3 reps: arch=$(uname -m) release=${RELEASE_TAG:-}"

# Red y config vienen del bootstrap distribuido; se fija mirror oficial solo
# para pkg update igual que el resto de gates.
mkdir -p "$PREFIX/etc/apt" 2>/dev/null || true
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' \
    > "$PREFIX/etc/apt/sources.list" 2>/dev/null || true
export TERMUX_PKG_NO_MIRROR_SELECT=1

for rep in 1 2 3; do
    tsv="$work/rep$rep.tsv"
    log="$work/rep$rep.log"
    echo "== repetición $rep"
    : > "$tsv"
    rc=0
    timeout -k 15 3600 env -i HOME="$HOME" PREFIX="$PREFIX" \
        TERM="${TERM:-xterm-256color}" TMPDIR="$PREFIX/tmp" \
        LANG="${LANG:-C.UTF-8}" PATH="$PREFIX/bin:/system/bin:/system/xbin" \
        BENCH_IN_LOGIN=1 BENCH_TSV="$tsv" REP=$rep \
        "$PREFIX/bin/bash" -l "$bench_src" > "$log" 2>&1 || rc=$?
    if [ "$rc" -eq 0 ] && grep -q '^RESULTADO: BENCH OK$' "$log" \
            && [ -s "$tsv" ]; then
        echo "PASS: repetición $rep BENCH OK ($(grep -c $'^[^\t]*\t[^\t]*\t' "$tsv" || true) operaciones)"
    else
        echo "FAIL: repetición $rep rc=$rc sin BENCH OK"
        tail -n 200 "$log"
        FAIL=$((FAIL + 1))
    fi
    echo "--- TSV rep$rep ---"
    cat "$tsv" 2>/dev/null || true
    echo "--- fin TSV rep$rep ---"
done

if python3 - "$work" "$HOME/android-m22-bench-summary.json" <<'PY'
import json, os, platform, statistics, sys
from pathlib import Path
work = Path(sys.argv[1])
summary_path = Path(sys.argv[2])
reps = []
for i in (1, 2, 3):
    tsv = work / f"rep{i}.tsv"
    if not tsv.is_file():
        raise SystemExit(f"falta {tsv}")
    data = {}
    for line in tsv.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name = parts[0]
        try:
            secs = float(parts[1])
        except ValueError:
            continue
        data[name] = {"seconds": secs, "notes": parts[2] if len(parts) > 2 else ""}
    if not data:
        raise SystemExit(f"TSV vacío: {tsv}")
    reps.append(data)
common = set(reps[0])
for data in reps[1:]:
    common &= set(data)
stats = {}
skips = {}
for name in sorted(common):
    vals = [data[name]["seconds"] for data in reps]
    notes = [data[name]["notes"] for data in reps]
    if any(n.startswith("SKIP:") for n in notes):
        skips[name] = notes
        continue
    stats[name] = {
        "median": round(statistics.median(vals), 3),
        "min": round(min(vals), 3),
        "max": round(max(vals), 3),
        "values": vals,
    }
doc = {
    "schema": 1,
    "mode": "m22-bench-3reps",
    "env": {
        "release_tag": os.environ.get("RELEASE_TAG", ""),
        "arch": platform.machine(),
    },
    "reps": 3,
    "operations": stats,
    "skipped_operations": skips,
}
summary_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("== resumen M22.5 (mediana s / min..max) ==")
for name, st in sorted(stats.items()):
    print(f"{name}\t{st['median']}\t{st['min']}..{st['max']}")
if skips:
    print("operaciones SKIP: " + ",".join(sorted(skips)))
PY
then
    echo "PASS: resumen JSON generado en $HOME/android-m22-bench-summary.json"
else
    echo "FAIL: no se pudo agregar resumen JSON de benchmarks"
    FAIL=$((FAIL + 1))
fi
cat "$HOME/android-m22-bench-summary.json" 2>/dev/null || true
finish
